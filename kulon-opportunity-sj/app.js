/* KULON 商机管理 · 新版前端（三角色 / 五阶段 / 商机监控） */
(function () {
  'use strict';

  var users = [];
  var stages = window.KULON_STAGES;
  var tiers = window.KULON_TIERS;
  var REGIONS = ['南美洲', '北美区', '东澳区', '中非区', '欧洲区', '亚洲区', '全区域'];
  var DEPARTMENTS = ['国际商务部', '市场部', '采购部', '未分配'];

  var state = {
    userId: '',
    page: 'customers',
    followView: 'team',
    member: '',
    tab: 'main',
    source: '',
    region: '',
    time: '',
    statusFilter: '',
    q: '',
    stageView: null,
    detail: null,
    detailOpp: '',
    detailReadonly: false,
    evOpen: {},
    booted: false,
    fatal: '',
    needLogin: false,
    adminPool: { stock: [], items: [], total: 0, page: 1, pageSize: 50 },
    poolRegion: '',
    poolQ: '',
    poolPage: 1,
    adminUsers: [],
    adminTeams: [],
    adminStaff: [],
    adminStaffSelected: null,
    adminSelected: null,
    monitorView: 'wa',
    wa: {},
    mailOpen: {},
    mails: {},
    merges: {},
    mergeMode: false,
    mergeSel: [],
    order: {},
    orderOpen: true,
    actions: {},
    automation: [],
    automationLoaded: false,
    automationConfig: {},
    history: {},
    adminOwner: '',
    teamGroup: '',
    teamStatus: '',
    teamView: 'team',
    rankMonth: '',
    rankSort: 'rate',
    rankReturn: false,
    ranking: null,
    period: '90',
    adminBugs: [],
    bugOpenCount: 0,
    bugFilter: ''
  };

  var store = { customers: [] };

  /* ---------- 长字段悬浮提示（移开后保持 6 秒，可选中复制） ---------- */
  var _tipEl = null;
  var _tipTimer = null;

  function _ensureTip() {
    if (!_tipEl) {
      _tipEl = document.createElement('div');
      _tipEl.id = 'tipLayer';
      document.body.appendChild(_tipEl);
      _tipEl.addEventListener('mouseenter', function () {
        clearTimeout(_tipTimer);
      });
      _tipEl.addEventListener('mouseleave', function () {
        _hideTipSoon();
      });
    }
    return _tipEl;
  }

  function _hideTipSoon() {
    clearTimeout(_tipTimer);
    _tipTimer = setTimeout(function () {
      if (_tipEl) _tipEl.style.display = 'none';
    }, 6000);
  }

  document.addEventListener('change', function (e) {
    var sel = e.target.closest && e.target.closest('[data-act="wa-number"]');
    if (!sel) return;
    var c = find(state.detail);
    if (c) loadWa(c, false, sel.value);
  });

  document.addEventListener('mouseover', function (e) {
    var t = e.target.closest && e.target.closest('[data-tip]');
    if (!t) return;
    var el = _ensureTip();
    clearTimeout(_tipTimer);
    el.textContent = t.getAttribute('data-tip');
    el.style.display = 'block';
    var r = t.getBoundingClientRect();
    var top = r.bottom + 8;
    if (top + 70 > window.innerHeight) top = Math.max(8, r.top - 8 - el.offsetHeight);
    var left = Math.max(8, Math.min(r.left, window.innerWidth - 400));
    el.style.top = top + 'px';
    el.style.left = left + 'px';
  });

  document.addEventListener('mouseout', function (e) {
    var t = e.target.closest && e.target.closest('[data-tip]');
    if (t) _hideTipSoon();
  });

  function fail(err) {
    toast((err && err.message) || '操作失败，请稍后重试');
  }

  async function reload() {
    var tasks = [
      window.KULON_API.customers(),
      window.KULON_API.opportunities(isAdmin() ? 'team' : 'mine')
    ];
    if (isLeader()) tasks.push(window.KULON_API.opportunities('team'));
    var lists = await Promise.all(tasks);
    var map = {};
    lists.forEach(function (list) {
      (list || []).forEach(function (c) {
        // 同一客户可以有多张商机卡（旧成交卡 + 新周期卡），按商机维度去重
        map[c.opportunityId ? 'o' + c.opportunityId : 'c' + c.id] = c;
      });
    });
    store.customers = Object.keys(map).map(function (k) { return map[k]; });
    if (isAdmin()) {
      var data = await window.KULON_API.users();
      state.adminUsers = data.users || [];
      state.adminTeams = data.teams || [];
      try {
        var sd = await window.KULON_API.request('/api/staff');
        state.adminStaff = sd.staff || [];
      } catch (e) { state.adminStaff = []; }
      await loadAdminPool();
    }
  }

  async function loadAdminPool(region, q, page) {
    if (region !== undefined) state.poolRegion = region;
    if (q !== undefined) state.poolQ = q;
    if (page !== undefined) state.poolPage = page;
    var url = '/api/admin/pool?pageSize=50&page=' + state.poolPage;
    if (state.poolRegion) url += '&region=' + encodeURIComponent(state.poolRegion);
    if (state.poolQ) url += '&q=' + encodeURIComponent(state.poolQ);
    try {
      var d = await window.KULON_API.request(url);
      state.adminPool = {
        stock: d.stock || [],
        items: d.items || [],
        total: d.total || 0,
        page: d.page || 1,
        pageSize: d.pageSize || 50
      };
      state.poolPage = d.page || 1;
    } catch (e) {
      state.adminPool = { stock: [], items: [], total: 0, page: 1, pageSize: 50 };
    }
  }

  function mergeContext(ctx) {
    users = (ctx.users || []).slice();
    var self = ctx.user;
    if (!users.some(function (u) { return u.id === self.id; })) users.unshift(self);
    state.userId = self.id;
  }

  async function boot() {
    try {
      var ctx = await window.KULON_API.context();
      mergeContext(ctx);
      // 关键：pathname 是 URL 编码后的（中文会变成 %E5%AE%A2...），必须先解码再匹配，
      // 否则「/客户管理」「/商机跟进」两个入口都会匹配不到、落到同一个默认页面。
      var path = decodeURIComponent(location.pathname);
      var page = /[?&]page=([^&]*)/.exec(location.search);
      var wanted = page ? decodeURIComponent(page[1]) : '';
      var isUsersPath = /\/users(\/|$)/.test(path) || path.indexOf('用户') >= 0;
      var isFollowPath = /\/follow(\/|$)/.test(path) || path.indexOf('商机') >= 0;
      var isCustomersPath = /\/customers(\/|$)/.test(path) || path.indexOf('客户') >= 0;
      // URL 路径锁定嵌入视图模块；?page= 参数可覆盖（独立测试用）
      if (wanted === 'users' || (isUsersPath && !wanted)) state.page = 'users';
      else if (wanted === 'follow' || (isFollowPath && !wanted)) state.page = (isLeader() || isAdmin()) ? 'team' : 'mine';
      else if (wanted === 'mine') state.page = 'mine';
      else if (wanted === 'team') state.page = (isLeader() || isAdmin()) ? 'team' : 'mine';
      else if (wanted === 'customers' || (isCustomersPath && !wanted)) state.page = 'customers';
      else state.page = 'customers';
      state._embedded = !isUsersPath; // 嵌入 KulonTool 时隐藏顶部导航
      document.body.classList.toggle('embedded', !!state._embedded);
      if (state.page === 'users' && !isAdmin()) state.page = 'customers';
      if (state.page === 'team' && !(isLeader() || isAdmin())) state.page = 'mine';
      await reload();
      state.booted = true;
      render();
    } catch (err) {
      var isUsersPage = state.page === 'users' || location.pathname.indexOf('/users') >= 0 ||
        /[?&]page=users/.test(location.search);
      if (isUsersPage && err && err.status === 401) {
        state.page = 'users';
        state.needLogin = true;
        state.booted = true;
        render();
        return;
      }
      state.fatal = (err && err.message) || '身份校验失败';
      state.booted = true;
      render();
    }
  }

  function viewAdminLogin() {
    return '<div class="empty" style="margin-top:60px;max-width:400px;margin-left:auto;margin-right:auto">' +
      '<b>管理员后台登录</b>' +
      '<p class="fmeta" style="margin:8px 0 16px">用户与权限为独立后台，不通过 KulonTool 内嵌，请使用管理员账号登录。</p>' +
      '<div class="form-row"><label>账号</label><input id="admUser" value="admin" autocomplete="username"></div>' +
      '<div class="form-row"><label>密码</label><input id="admPass" type="password" autocomplete="current-password"></div>' +
      '<div class="form-error" id="mErr"></div>' +
      '<button class="btn primary" id="admLogin" style="margin-top:12px">登录</button></div>';
  }

  function bindAdminLogin() {
    var btn = document.getElementById('admLogin');
    if (!btn) return;
    var input = document.getElementById('admPass');
    if (input) input.onkeydown = function (e) { if (e.key === 'Enter') btn.click(); };
    btn.onclick = async function () {
      var err = document.getElementById('mErr');
      err.classList.remove('on');
      btn.disabled = true;
      try {
        await window.KULON_API.request('/api/auth/admin-login', {
          method: 'POST',
          body: {
            username: (document.getElementById('admUser').value || '').trim(),
            password: document.getElementById('admPass').value || ''
          }
        });
        state.needLogin = false;
        state.booted = false;
        render();
        boot();
      } catch (e) {
        err.textContent = e.message;
        err.classList.add('on');
        btn.disabled = false;
      }
    };
  }

  /* ---------- helpers ---------- */
  function U(id) {
    return users.filter(function (u) { return u.id === id; })[0] || { name: '未分配', short: '—', role: 'member' };
  }
  function me() { return U(state.userId); }
  function myRole() { return me().role; }
  function isAdmin() { return myRole() === 'admin'; }
  function isLeader() { return myRole() === 'leader'; }
  function isMember() { return myRole() === 'member'; }
  function fmtFull(iso) {
    if (!iso) return '—';
    var d = new Date(iso);
    if (isNaN(d)) return '—';
    return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  }
  function fmtTime(iso) {
    if (!iso) return '—';
    var d = new Date(iso);
    if (isNaN(d)) return '—';
    return fmtFull(iso) + ' ' + String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
  }
  function daysSince(iso) {
    if (!iso) return 0;
    var ms = Date.now() - new Date(iso).getTime();
    return Math.max(0, Math.floor(ms / 86400000));
  }
  function lifeOf(c) {
    var tier = c.tier || 0;
    // 已进入客户付款（赢单）即停止计时：只统计从开始到完成所用的天数
    var doneAt = (c.status === 'won' || c.stage === '客户付款') ? (c.wonAt || c.stageAt || '') : '';
    var day = 0;
    if (c.lifecycleStart) {
      if (doneAt) {
        day = Math.max(1, Math.floor((new Date(doneAt).getTime() - new Date(c.lifecycleStart).getTime()) / 86400000) + 1);
      } else {
        day = daysSince(c.lifecycleStart) + 1;
      }
    }
    return { day: day, tier: tier, over: tier ? Math.max(0, day - tier) : 0, done: !!doneAt };
  }
  function esc(s) {
    return String(s === undefined || s === null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }
  function nextStage(s) {
    var i = stages.indexOf(s);
    return i >= 0 && i < stages.length - 1 ? stages[i + 1] : s;
  }
  function sourceTag(src) {
    var text = src || '';
    if (text.indexOf('孚盟') >= 0) {
      return '<span class="tag dark"><span class="dot"></span>孚盟</span>';
    }
    return '<span class="tag gray">孚盟</span>';
  }
  function displayStatus(c) {
    if (c.status === 'pool') return '丢单中';
    if (c.status === 'won') return '赢单';
    if (c.status === 'opp' && c.overdueFlag) return '已逾期';
    return '商机跟进中';
  }
  function statusTag(c) {
    var s = displayStatus(c);
    var cls = s === '已逾期' ? 'red' : s === '丢单中' ? 'amber' : s === '赢单' ? 'green' : 'green';
    var lv = (c.rating ? ' <span class="rating-badge ' + c.rating + '">' + c.rating + '</span>' : '');
    return '<span class="tag ' + cls + '">' + s + '</span>' + lv;
  }
  function archiveTag(c) {
    if (c.archiveStatus === 'archived') return '<span class="tag green">已建档</span>';
    return '<span class="tag amber">待建档</span>';
  }
  function kindText(c) {
    if (c.customerKind === 'old') return '老客户';
    if (c.customerKind === 'new') return '新客户';
    return '—';
  }
  function kindTag(c) {
    if (c.customerKind === 'old') return '<span class="tag red">老客户</span>';
    if (c.customerKind === 'new') return '<span class="tag green">新客户</span>';
    return '';
  }
  function tip(text) {
    var s = String(text === undefined || text === null || text === '' ? '—' : text);
    return '<span class="full-tip" data-tip="' + esc(s) + '">' + esc(s) + '</span>';
  }
  function periodSelect() {
    return '<select id="periodFilter">' +
      '<option value="90"' + (state.period === '90' ? ' selected' : '') + '>近三个月</option>' +
      '<option value="all"' + (state.period === 'all' ? ' selected' : '') + '>全部历史</option>' +
      '</select>';
  }
  function inPeriod(c) {
    if (state.period === 'all') return true;
    var t = c.lastActiveAt || c.lastWaAt || c.lastMailAt || '';
    if (!t) return false;
    var d = new Date(t);
    if (isNaN(d)) return false;
    return (Date.now() - d.getTime()) <= 90 * 86400000;
  }
  function matchStatus(c, sf) {    if (!sf) return true;
    if (sf === 'overdue') return c.status === 'opp' && !!c.overdueFlag;
    if (sf === 'opp') return c.status === 'opp' && !c.overdueFlag;
    if (sf === 'won') return c.status === 'won';
    if (sf === 'pool') return c.status === 'pool';
    return true;
  }
  function hasAmount(c) { return Number(c && c.amount || 0) > 0; }
  function fmtAmount(c) {
    var v = Number(c && c.amount || 0);
    if (!(v > 0)) return '未填写商机金额';
    return '¥ ' + v.toLocaleString('en-US', { maximumFractionDigits: 2 });
  }
  function amountHtml(c, cls) {
    return '<span class="opp-amount' + (hasAmount(c) ? '' : ' empty') +
      (cls ? ' ' + cls : '') + '">' + esc(fmtAmount(c)) + '</span>';
  }
  // 付款状态：已付款为只读标记；未付款可点击确认（团队视图只读）
  function payChip(c, readonly) {
    if (c.paymentStatus === 'paid') return '<span class="pay-chip paid">已付款</span>';
    if (readonly) return '<span class="pay-chip unpaid">未付款</span>';
    return '<button class="pay-chip unpaid" data-act="payment" data-id="' + c.id +
      '" title="点击确认付款状态">未付款</button>';
  }
  function ownerLabel(id) {
    var u = U(id);
    var t = u.groupShort || u.group || u.teamRegion || ((u.team && u.team !== '—') ? u.team : '');
    return t ? t + ' · ' + u.name : u.name;
  }
  // 卡片上的「区域 · 负责业务员」：以孚盟档案负责人为准，历史成交人只在成交标签里显示
  function creditLabel(c) {
    var owner = U(c.ownerId);
    var name = owner.name && owner.name !== '未分配' ? owner.name : (c.creditStaffName || '—');
    var region = (owner.region || c.creditRegion || '');
    return region ? region + ' · ' + name : name;
  }
  function custInfoHtml(c, opts) {
    opts = opts || {};
    var rows = [
      ['公司名称', tip(c.company)],
      ['客户编号', esc(c.custCode || '—')],
      ['客户简码', esc(c.custShort || '—')],
      ['国家', esc(c.country || '—')],
      ['行业', esc(industryOf(c))],
      ['区域', esc(c.area || '—')],
      ['联系人', esc(c.contact || '—')],
      ['邮箱', tip(c.email || '—')],
      ['WhatsApp', esc(c.whatsapp || '—')],
      ['电话', esc(c.phone || '—')],
      ['公司官网', siteLink(c)],
      ['地址', tip(c.custAddr || '—')],
      ['客户来源', sourceTag(c.source)],
      ['负责业务员', esc(creditLabel(c))],
      ['建档状态', archiveTag(c)],
      ['客户状态', kindTag(c)],
      ['创建时间', fmtFull(c.createdAt)]
    ];
    return rows.map(function (r) {
      return '<dt>' + r[0] + '</dt><dd>' + r[1] + '</dd>';
    }).join('');
  }
  function find(id) {
    if (id === null || id === undefined) return undefined;
    var key = String(id);
    if (state.detailOpp && String(state.detail) === key) {
      var hit = store.customers.filter(function (c) {
        return String(c.opportunityId) === String(state.detailOpp);
      })[0];
      if (hit) return hit;
    }
    return store.customers.filter(function (c) { return String(c.id) === key; })[0];
  }
  function active() { return store.customers.filter(function (c) { return !c.deleted; }); }
  function siteOf(c) {
    var domain = String(c.email || '').split('@')[1] || '';
    return c.website || (domain ? 'https://www.' + domain : '—');
  }
  function siteLink(c) {
    var site = siteOf(c);
    if (!site || site === '—') return '—';
    var href = /^https?:\/\//i.test(site) ? site : 'https://' + site;
    return '<a class="site-link full-tip" data-tip="' + esc(site) + '" href="' + esc(href) +
      '" target="_blank" rel="noopener noreferrer">' + esc(site) + '</a>';
  }
  function industryOf(c) {
    if (/[\u4e00-\u9fa5]/.test(c.industry || '')) return c.industry;
    return c.industryProfile || c.industry || '—';
  }
  function ownerName(id) { return id ? U(id).name : '—'; }

  /* ---------- shell ---------- */
  function counts() {
    var list = active();
    if (isAdmin()) {
      return { customers: list.length };
    }
    if (isLeader()) {
      return { customers: list.filter(function (c) { return c.ownerId === state.userId; }).length };
    }
    return { customers: list.filter(function (c) { return c.ownerId === state.userId; }).length };
  }

  function renderModules() {
    var ms = document.getElementById('moduleSwitch');
    if (!ms) return;
    // 嵌入 KulonTool 时隐藏模块切换条——URL 路径已锁定视图
    if (state._embedded) { ms.innerHTML = ''; return; }
    var n = counts();
    var mods = [
      { id: 'customers', label: '客户管理', count: n.customers },
      { id: 'follow', label: '商机跟进' }
    ];
    if (isAdmin()) {
      mods.push({ id: 'users', label: '用户与权限' });
      mods.push({ id: 'automation', label: '自动设置' });
      mods.push({ id: 'bugs', label: 'BUG池', count: state.bugOpenCount || 0 });
    }
    var inFollow = state.page === 'team' || state.page === 'mine';
    var inUsers = state.page === 'users';
    var inAuto = state.page === 'automation';
    var inBugs = state.page === 'bugs';
    ms.innerHTML = mods.map(function (it) {
      var on = it.id === 'customers' ? (state.page === 'customers') :
        it.id === 'users' ? inUsers :
          it.id === 'automation' ? inAuto :
            it.id === 'bugs' ? inBugs : inFollow;
      return '<button class="tm' + (on ? ' on' : '') + '" data-module="' + it.id + '">' +
        it.label + (it.count ? '<em>' + it.count + '</em>' : '') + '</button>';
    }).join('');
    Array.prototype.forEach.call(ms.querySelectorAll('[data-module]'), function (b) {
      b.onclick = function () {
        var m = b.getAttribute('data-module');
        state.detail = null;
        state.stageView = null;
        state.tab = 'main';
        if (m === 'customers') state.page = 'customers';
        else if (m === 'users') state.page = 'users';
        else if (m === 'automation') { state.page = 'automation'; loadAutomation(); }
        else if (m === 'bugs') { state.page = 'bugs'; loadBugs(); }
        else state.page = (isLeader() || isAdmin()) ? 'team' : 'mine';
        render();
      };
    });
  }

  function meta() {
    if (state.detail) return ['商机详情', '客户信息 · 商机信息 · 商机监控'];
    if (state.stageView) return [state.stageView, '该阶段全部商机'];
    if (state.page === 'customers') {
      if (isAdmin()) return ['客户管理', '管理员只读视图；客户来自孚盟邮件与 WhatsApp 自动识别'];
      return ['客户管理', '只有存在商机的客户才展示；未建档客户请先在孚盟建档'];
    }
    if (state.page === 'users') return ['用户与权限', '管理员后台：账号、角色与页面权限'];
    if (state.page === 'automation') return ['自动设置', '查看所有定时任务、接口与运行状态，可启停或立即运行'];
    if (state.page === 'bugs') return ['BUG池', '业务员提交的系统问题与建议，可查看截图并标记修复'];
    if (state.page === 'team') {
      if (isAdmin() && state.teamView === 'rank') {
        return ['商机跟进 · 商机战力榜', '按业务员统计商机转化率与商机总金额排名'];
      }
      return isAdmin()
        ? ['商机跟进 · 团队商机', '全公司业务数据只读汇总']
        : ['商机跟进 · 团队商机', '全组业务员汇总视图，可按业务员筛选'];
    }
    return ['商机跟进 · 个人商机', '阶段由 AI 根据 WhatsApp 聊天自动推进，可人工修正'];
  }

  function render() {
    var view = document.getElementById('view');
    if (!state.booted) {
      view.innerHTML = '<div class="empty" style="margin-top:60px"><b>正在加载商机数据…</b>正在校验 KulonTool 身份</div>';
      return;
    }
    if (state.needLogin) {
      view.innerHTML = viewAdminLogin();
      bindAdminLogin();
      return;
    }
    if (state.fatal) {
      view.innerHTML = '<div class="empty" style="margin-top:60px"><b>' + esc(state.fatal) + '</b>' +
        '请从 KulonTool 重新打开「客户管理 / 商机跟进」，或联系管理员分配商机权限。<br><br>' +
        '<button class="btn primary sm" id="retryBoot">重新校验</button></div>';
      var rb = document.getElementById('retryBoot');
      if (rb) rb.onclick = function () { state.fatal = ''; state.booted = false; render(); boot(); };
      return;
    }
    renderModules();
    if (state.page === 'users' && !isAdmin()) state.page = 'customers';
    if (state.page === 'automation' && !isAdmin()) state.page = 'customers';
    if (state.page === 'bugs' && !isAdmin()) state.page = 'customers';
    if (state.page === 'pool' && !isAdmin()) state.page = 'customers';
    if (state.page === 'team' && !(isLeader() || isAdmin())) state.page = 'mine';
    var m = meta();
    document.getElementById('pageTitle').textContent = m[0];
    document.getElementById('pageSub').textContent = m[1];
    document.getElementById('avatar').textContent = me().short;
    var badge = isAdmin() ? '管理员 · 只读' : isLeader()
      ? (state.page === 'customers' ? '组长 · 客户分配' : state.page === 'team' ? '组长 · 团队商机' : '组长 · 个人商机')
      : '组员 · 个人商机';
    document.getElementById('roleBadge').textContent = badge;
    if (state.detail && !find(state.detail)) state.detail = null;
    // 同一页面内重绘（如选中账号、切换状态）保留滚动位置，避免跳回顶部
    var sameView = state._lastPage === state.page && state._lastDetail === state.detail &&
      state._lastStage === state.stageView;
    var prevTop = view.scrollTop;
    if (!sameView) view.scrollTop = 0;
    if (state.detail) view.innerHTML = viewDetail();
    else if (state.stageView) view.innerHTML = viewStage();
    else if (state.page === 'customers') view.innerHTML = viewCustomers();
    else if (state.page === 'users') view.innerHTML = viewUsers();
    else if (state.page === 'automation') view.innerHTML = viewAutomation();
    else if (state.page === 'bugs') view.innerHTML = viewBugs();
    else if (state.page === 'pool') view.innerHTML = viewPool();
    else if (state.page === 'team') view.innerHTML = viewTeam();
    else view.innerHTML = viewMine();
    state._lastPage = state.page;
    state._lastDetail = state.detail;
    state._lastStage = state.stageView;
    if (sameView) view.scrollTop = prevTop;
    bindView();
  }

  /* ---------- customer cards ---------- */
  function custCard(c, opts) {
    opts = opts || {};
    var check = opts.select
      ? '<label class="ucard-check"><input type="checkbox" class="row-check" data-id="' + c.id + '"></label>'
      : '';
    var ops = '';
    if (opts.state) ops += '<span class="ucard-state">' + esc(displayStatus(c)) + '</span>';
    if (c.archiveStatus === 'pending') ops += '<span class="tag amber">待建档</span>';
    if (opts.edit) ops += '<button class="link-btn muted" data-act="edit" data-id="' + c.id + '">编辑</button>';
    if (opts.del) ops += '<button class="link-btn danger" data-act="delete" data-id="' + c.id + '">删除</button>';
    if (opts.delOpp) ops += '<button class="link-btn danger" data-act="delete-opp" data-id="' + c.id + '">删除</button>';
    return '<div class="ucard' + (opts.select ? '' : ' no-check') + '">' +
      (c.rating ? '<span class="ucard-rating rating-badge ' + c.rating + '">' + c.rating + '</span>' : '') +
      '<span class="ucard-kind">' + kindTag(c) + '</span>' + check +
      '<div class="ucard-body" data-open="' + c.id + '">' +
      '<div class="ucard-company">' + esc(c.company) +
      (isAdmin() ? ' <em class="owner-inline">' + esc(creditLabel(c)) + '</em>' : '') + '</div>' +
      '<div class="ucard-row">' + esc(c.country || '—') + ' · ' + esc(c.custCode || '未建档') + '</div>' +
      '<div class="ucard-row">联系人：' + esc(c.contact || '—') + '</div>' +
      '<div class="ucard-row muted">' + esc(c.email || c.whatsapp || '—') + '</div>' +
      '<div class="ucard-row muted">创建时间：' + fmtFull(c.createdAt) + '</div>' +
      '</div>' +
      '<div class="ucard-ops"><span class="ucard-group">' + esc(creditLabel(c)) + '</span>' + ops + '</div></div>';
  }

  /* ---------- 客户管理 ---------- */
  function customerList() {
    var seen = {};
    return active().filter(function (c) {
      if (c.status !== 'opp' && c.status !== 'won' && c.status !== 'pool') return false;  // 只有存在商机的客户才展示
      if (isAdmin()) {
        // 管理员：全部客户只读，可按业务员筛选
        if (state.adminOwner && String(c.ownerId) !== String(state.adminOwner)) return false;
      } else if (isLeader()) {
        if (c.ownerId !== state.userId) return false;
      } else if (c.ownerId !== state.userId) {
        return false;
      }
      if (state.source && c.source !== state.source) return false;
      if (state.region && (c.area || '') !== state.region) return false;
      if (!inPeriod(c)) return false;
      if (state.statusFilter && !matchStatus(c, state.statusFilter)) return false;
      if (state.time === 'today' && daysSince(c.createdAt) >= 1) return false;
      if (state.time === '7' && daysSince(c.createdAt) > 7) return false;
      if (state.time === '30' && daysSince(c.createdAt) > 30) return false;
      var q = state.q.trim().toLowerCase();
      if (q && (c.company + ' ' + c.contact + ' ' + c.email).toLowerCase().indexOf(q) < 0) return false;
      return true;
    }).filter(function (c) {
      // 客户列表按客户去重（同一客户可能同时存在旧成交卡和新周期卡）
      var key = String(c.id);
      if (seen[key]) return false;
      seen[key] = 1;
      return true;
    });
  }

  function viewCustomers() {
    var list = customerList();
    var srcs = [{ v: '', n: '全部来源' }, { v: '孚盟', n: '孚盟' }];
    var regions = [];
    active().forEach(function (c) {
      if (c.area && regions.indexOf(c.area) < 0) regions.push(c.area);
    });
    users.forEach(function (u) {
      if (u.region && regions.indexOf(u.region) < 0) regions.push(u.region);
    });
    regions.sort(function (a, b) {
      var ia = REGIONS.indexOf(a), ib = REGIONS.indexOf(b);
      return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
    });
    return '<div class="page-head"><div class="desc">' +
      (isAdmin()
        ? '管理员只读视图：客户来自孚盟邮件与 WhatsApp 自动识别，只有存在商机的客户才展示'
        : '只有存在商机的客户才展示；未建档客户请先到孚盟建客户档案，系统会自动补全信息') +
      '</div><div class="page-actions">' +
      '<span class="tag gray">' + list.length + ' 个客户</span></div></div>' +
      '<div class="un-filters">' +
      '<input class="un-search" id="unSearch" placeholder="搜索公司 / 联系人 / 邮箱" value="' + esc(state.q) + '">' +
      '<select id="unSource">' + srcs.map(function (s) {
        return '<option value="' + s.v + '" ' + (state.source === s.v ? 'selected' : '') + '>' + s.n + '</option>';
      }).join('') + '</select>' + periodSelect() +
      (isAdmin() ? '<select id="unOwner"><option value="">全部业务员</option>' +
        users.filter(function (u) { return u.role !== 'admin' && u.status !== 'disabled'; }).map(function (u) {
          return '<option value="' + u.id + '" ' + (String(state.adminOwner) === String(u.id) ? 'selected' : '') + '>' +
            esc(u.name) + '</option>';
        }).join('') + '</select>' : '') +
      '<select id="unRegion"><option value="">全部区域</option>' + regions.map(function (r) {
        return '<option value="' + esc(r) + '" ' + (state.region === r ? 'selected' : '') + '>' + esc(r) + '</option>';
      }).join('') + '</select>' +
      '<select id="unTime"><option value="">全部时间</option>' +
      '<option value="today" ' + (state.time === 'today' ? 'selected' : '') + '>今天</option>' +
      '<option value="7" ' + (state.time === '7' ? 'selected' : '') + '>近 7 天</option>' +
      '<option value="30" ' + (state.time === '30' ? 'selected' : '') + '>近 30 天</option></select>' +
      '<select id="unStatus"><option value="">全部状态</option>' +
      '<option value="opp" ' + (state.statusFilter === 'opp' ? 'selected' : '') + '>商机跟进中</option>' +
      '<option value="overdue" ' + (state.statusFilter === 'overdue' ? 'selected' : '') + '>已逾期</option>' +
      '<option value="won" ' + (state.statusFilter === 'won' ? 'selected' : '') + '>赢单</option>' +
      '<option value="pool" ' + (state.statusFilter === 'pool' ? 'selected' : '') + '>丢单中</option></select>' +
      '</div>' +
      '<div class="ucards">' + (list.length ? list.map(function (c) {
        if (isAdmin()) return custCard(c, { state: true });
        return custCard(c, { state: true, edit: true });
      }).join('') :
        '<div class="empty" style="grid-column:1/-1">' + (state.q ? '<b>没有匹配的客户</b>换个公司、联系人或邮箱试试' :
          '<b>暂无可展示的商机客户</b>AI 从孚盟邮件与 WhatsApp 识别到商机后会自动出现在这里') + '</div>') + '</div>';
  }

  /* ---------- follow lists ---------- */
  function followOwnerIds() {
    if (isAdmin()) return users.filter(function (u) { return u.role !== 'admin'; }).map(function (u) { return u.id; });
    var tid = me().teamId;
    // 组长：本组组员 + 自己（组长本人也是业务员，不能因身份看不到自己的客户）
    return users.filter(function (u) {
      if (u.role === 'admin') return false;
      if (u.id === state.userId) return true;
      return u.role === 'member' && tid && u.teamId === tid;
    }).map(function (u) { return u.id; });
  }

  function teamList() {
    var ids = followOwnerIds();
    return active().filter(function (c) {
      if (ids.indexOf(c.ownerId) < 0) return false;
      if (state.member && c.ownerId !== state.member) return false;
      if (!inPeriod(c)) return false;
      if (isAdmin() && state.teamGroup) {
        var u = U(c.ownerId);
        var g = u.group || u.teamRegion || ((u.team && u.team !== '—') ? u.team : '—');
        if (g !== state.teamGroup) return false;
      }
      if (isAdmin() && state.teamStatus && !matchStatus(c, state.teamStatus)) return false;
      return c.status === 'opp' || c.status === 'won' || c.status === 'pool' || c.status === 'pending';
    });
  }
  function mineList() {
    return active().filter(function (c) {
      if (!inPeriod(c)) return false;
      return c.ownerId === state.userId && (c.status === 'opp' || c.status === 'won' || c.status === 'pool');
    });
  }

  function ringSvg(day, tier, final) {
    var p = final ? 100 : (tier ? Math.min(100, Math.round(day / tier * 100)) : 0);
    var r = 22, cir = 2 * Math.PI * r, off = cir * (1 - p / 100);
    return '<div class="oring"><svg viewBox="0 0 56 56" aria-hidden="true">' +
      '<circle cx="28" cy="28" r="22" fill="none" stroke="#E6EEEA" stroke-width="5"/>' +
      '<circle cx="28" cy="28" r="22" fill="none" stroke="#0E7A5F" stroke-width="5" stroke-linecap="round" ' +
      'stroke-dasharray="' + cir.toFixed(1) + '" stroke-dashoffset="' + off.toFixed(1) + '" transform="rotate(-90 28 28)"/>' +
      '</svg><div class="oring-txt">' + (final
        ? '<b class="check">✓</b><span>赢单</span>'
        : '<b>' + day + '</b><span>/' + tier + '天</span>') + '</div></div>';
  }

  function snailBtn(oid) {
    return '<button class="snail-btn" data-quality="' + oid + '" title="AI 沟通质量分析（仅管理员）" aria-label="AI 沟通质量分析">' +
      '<svg viewBox="0 0 30 30" aria-hidden="true">' +
      '<g fill="none" stroke="#0B5341" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round">' +
      '<circle cx="12" cy="16.5" r="6.6"/>' +
      '<path d="M12 16.5a3.1 3.1 0 1 0 3.1-3.1"/>' +
      '<path d="M4.5 25.5h13.2c3.1 0 5.6-2.3 5.6-5.2v-1.6"/>' +
      '<path d="M23.3 18.7 26.6 12.4"/>' +
      '<path d="M23.3 18.7 28.4 15.6"/>' +
      '</g><circle cx="26.6" cy="12.4" r="1.5" fill="#0B5341"/>' +
      '<circle cx="28.4" cy="15.6" r="1.5" fill="#0B5341"/></svg></button>';
  }

  function oppCard(c, opts) {
    opts = opts || {};
    var l = lifeOf(c);
    var won = c.status === 'won';
    var over = won ? '' : (l.over > 0
      ? '<span class="odays">逾期 ' + l.over + ' 天</span>'
      : '<span class="odays ok">未逾期</span>');
    var upd = won ? (c.wonAt || c.stageAt || c.updatedAt) : (c.stageAt || c.updatedAt);
    var picked = state.mergeSel.indexOf(String(c.opportunityId)) >= 0;
    return '<div class="fitem' + (opts.team ? ' readonly' : '') + (opts.merge ? ' merging' : '') +
      '" data-open="' + c.id + '" data-opp="' + (c.opportunityId || '') + '" data-readonly="' + (opts.team ? '1' : '') + '">' +
      (opts.merge && c.opportunityId
        ? '<span class="mpick' + (picked ? ' on' : '') + '"></span>' : '') +
      (isAdmin() && c.opportunityId ? snailBtn(c.opportunityId) : '') +
      '<div class="fitem-main">' +
      '<div class="fitem-left">' +
      '<div class="fitem-title"><b>' + esc(c.company) + '</b> ' + kindTag(c) +
      (c.isHistorical
        ? '<span class="tag gray hist-tag">历史成交 · ' + esc(c.creditStaffName || '—') + '</span>' : '') +
      (c.stage === '客户付款' && !c.fumengBillCode
        ? '<span class="tag amber noorder-tag">未登记订单</span>' : '') +
      (opts.team ? '<em class="owner-inline">' + esc(creditLabel(c)) + '</em>' : '') + '</div>' +
      '<div class="fmeta">联系人：' + esc(c.contact || '—') + '</div>' +
      '<div class="fmeta">' + (won ? '成交：' : '更新：') + fmtFull(upd) + '（' + esc(c.stage || '—') + '阶段）</div>' +
      over +
      '</div>' +
      '<div class="fitem-right">' +
      (c.rating ? '<span class="rating-badge ' + c.rating + '">' + c.rating + '</span>' : '') +
      ringSvg(l.day, l.tier, won) + '</div></div>' +
      '<div class="opp-foot">' + (opts.ops || '') +
      '<span class="opp-right">' +
      (c.stage === '客户付款' ? amountHtml(c, 'card') : '') + payChip(c, opts.team) +
      '</span></div>' +
      '</div>';
  }

  function poolCard(c, opts) {
    opts = opts || {};
    var ops = opts.ops || '';
    var poolPicked = state.mergeSel.indexOf(String(c.opportunityId)) >= 0;
    return '<div class="fitem' + (opts.merge ? ' merging disabled' : '') + '" data-open="' + c.id + '" data-opp="' + (c.opportunityId || '') + '" data-readonly="' + (opts.team ? '1' : '') + '">' +
      (opts.merge ? '<span class="mpick disabled' + (poolPicked ? ' on' : '') + '" title="丢单池商机不可合并"></span>' : '') +
      '<div class="fitem-main"><div class="fitem-left">' +
      '<div class="fitem-title"><b>' + esc(c.company) + '</b>' +
      (opts.team ? '<em class="owner-inline">' + esc(creditLabel(c)) + '</em>' : '') + '</div>' +
      '<div class="fmeta">联系人：' + esc(c.contact || '—') + '</div>' +
      '<div class="fmeta">丢单原因：' + esc(c.poolReason || '—') + '</div>' +
      '<div class="fmeta">转入丢单池：' + fmtFull(c.poolAt) + '</div>' +
      '</div><div class="fitem-right">' +
      (c.rating ? '<span class="rating-badge ' + c.rating + '">' + c.rating + '</span>' : '') +
      '<span class="tag amber">丢单池</span></div></div>' +
      '<div class="opp-foot">' + ops + '</div></div>';
  }

  // 审批流程已取消：历史 pending 数据也不再拦截
  function isPending() { return false; }

  function stageRows(list, s) {
    if (s === '客户付款') {
      return list.filter(function (c) {
        return c.stage === '客户付款' || c.status === 'won';
      });
    }
    return list.filter(function (c) { return c.status === 'opp' && !isPending(c) && c.stage === s; });
  }

  function flow(list, opts) {
    opts = opts || {};
    return '<div class="flow">' + stages.map(function (s) {
      var rows = stageRows(list, s);
      return '<div class="flow-col" data-stage="' + s + '"><button class="flow-head" data-open-stage="' + s + '" title="查看该阶段全部商机">' +
        '<i class="fdot"></i><b>' + s + '</b><em>' + rows.length + '</em><span class="flow-more">全部 ›</span></button>' +
        '<div class="flow-items">' + (rows.length ? rows.map(function (c) {
          return oppCard(c, { team: opts.team, merge: opts.merge, ops: opts.team ? '' : opsFor(c, opts) });
        }).join('') : '<div class="fempty">暂无商机</div>') + '</div></div>';
    }).join('') + '</div>';
  }

  function summaryBar(list) {
    var pending = list.filter(isPending).length;
    var opp = list.filter(function (c) { return c.status === 'opp' && !isPending(c); }).length;
    var won = list.filter(function (c) { return c.status === 'won'; }).length;
    var pool = list.filter(function (c) { return c.status === 'pool'; }).length;
    var noOrder = list.filter(function (c) {
      return c.stage === '客户付款' && !c.fumengBillCode;
    }).length;
    var od = list.filter(function (c) { return c.status === 'opp' && !isPending(c) && c.overdueFlag && !c.alertClosed; }).length;
    return '<div class="summary">' +
      '<span><b>' + list.length + '</b>商机</span>' +
      '<span><b>' + opp + '</b>推进中</span>' +
      '<span><b>' + won + '</b>赢单</span>' +
      '<span><b class="' + (od ? 'red' : '') + '">' + od + '</b>逾期预警</span>' +
      '<span><b class="' + (noOrder ? 'amber' : '') + '">' + noOrder + '</b>未登记订单</span>' +
      '<span><b>' + pool + '</b>丢单池</span>' +
      '</div>';
  }

  function subSwitch(list) {
    var poolN = list.filter(function (c) { return c.status === 'pool'; }).length;
    var odN = list.filter(function (c) { return c.status === 'opp' && !isPending(c) && c.overdueFlag && !c.alertClosed; }).length;
    return '<div class="subswitch">' +
      '<button class="ss' + (state.tab === 'main' ? ' on' : '') + '" data-tab="main">商机推进</button>' +
      '<button class="ss' + (state.tab === 'pool' ? ' on' : '') + '" data-tab="pool">丢单池 ' + poolN + '</button>' +
      '<button class="ss' + (state.tab === 'overdue' ? ' on' : '') + '" data-tab="overdue">逾期预警 ' + odN + '</button>' +
      '</div>';
  }

  function followSwitch() {
    if (!isLeader()) return '';
    return '<div class="subswitch">' +
      '<button class="ss' + (state.followView === 'team' ? ' on' : '') + '" data-follow="team">团队商机</button>' +
      '<button class="ss' + (state.followView === 'mine' ? ' on' : '') + '" data-follow="mine">个人商机</button>' +
      '</div>';
  }

  function opsFor(c, opts) {
    if (opts.team) return '';
    if (state.tab === 'overdue') {
      return '<div class="fops"><button class="btn xs" data-act="reopen" data-id="' + c.id + '">重新激活</button>' +
        '<button class="link-btn warn" data-act="to-pool" data-id="' + c.id + '">转丢单池</button></div>';
    }
    if (state.tab === 'pool') {
      return '<div class="fops"><button class="btn xs" data-act="reopen" data-id="' + c.id + '">重新激活</button></div>';
    }
    return '<div class="fops">' +
      (Number(c.lifecycleLeft) > 0 && c.status === 'opp' && c.stage !== '客户付款'
        ? '<button class="link-btn" data-act="lifecycle" data-id="' + c.id + '">修改成交周期</button>' : '') +
      (c.stage === '客户付款'
        ? '<button class="link-btn strong" data-act="set-amount" data-id="' +
          c.opportunityId + '">' + (hasAmount(c) ? '修改商机金额' : '添加商机金额') + '</button>'
        : '') +
      '<button class="link-btn warn" data-act="to-pool" data-id="' + c.id + '">转丢单池</button></div>';
  }

  function listBlock(list, opts) {
    var rows = state.tab === 'pool'
      ? list.filter(function (c) { return c.status === 'pool'; })
      : list.filter(function (c) { return c.status === 'opp' && c.overdueFlag && !c.alertClosed; });
    var html = rows.map(function (c) {
      return state.tab === 'pool'
        ? poolCard(c, { team: opts.team, merge: opts.merge, ops: opsFor(c, opts) })
        : oppCard(c, { team: opts.team, merge: opts.merge, ops: opsFor(c, opts) });
    }).join('');
    return '<div class="clist">' + (rows.length ? html :
      '<div class="empty">' + (state.tab === 'pool' ? '丢单池暂无商机' : '暂无逾期商机') + '</div>') + '</div>';
  }

  function teamViewSwitch() {
    if (!isAdmin()) return '';
    return '<div class="subswitch">' +
      '<button class="ss' + (state.teamView !== 'rank' ? ' on' : '') + '" data-teamview="team">团队商机</button>' +
      '<button class="ss' + (state.teamView === 'rank' ? ' on' : '') + '" data-teamview="rank">商机战力榜</button></div>';
  }

  function moneyText(v) {
    v = Number(v || 0);
    if (!(v > 0)) return '¥ 0';
    return '¥ ' + v.toLocaleString('en-US', { maximumFractionDigits: 2 });
  }

  function monthLabel(m) {
    if (!m || m.length < 7) return m || '';
    return m.slice(0, 4) + '年' + Number(m.slice(5, 7)) + '月';
  }

  function monthSelect() {
    var cur = state.rankMonth || '';
    var months = (state.ranking && state.ranking.months) || [];
    if (cur && months.indexOf(cur) < 0) months = [cur].concat(months);
    return '<select id="rankMonth">' + months.map(function (m) {
      return '<option value="' + esc(m) + '"' + (m === cur ? ' selected' : '') + '>' +
        monthLabel(m) + '</option>';
    }).join('') + '</select>';
  }

  async function loadRanking(refresh) {
    state.ranking = { loading: true, month: state.rankMonth };
    render();
    try {
      var qs = '?month=' + encodeURIComponent(state.rankMonth || '');
      var d = refresh
        ? await window.KULON_API.request('/api/admin/ranking/refresh' + qs, { method: 'POST' })
        : await window.KULON_API.request('/api/admin/ranking' + qs);
      state.rankMonth = d.month || state.rankMonth;
      state.ranking = d;
    } catch (e) {
      state.ranking = { error: (e && e.message) || '读取商机战力榜失败', month: state.rankMonth };
    }
    render();
  }

  var RANK_TITLES = {
    rate: '商机转化率排名',
    amount: '商机总金额排名',
    score: '商机总分排名'
  };

  function rankSortRows(rows, sortKey) {
    return (rows || []).slice().sort(function (a, b) {
      if (sortKey === 'amount') return (b.amount - a.amount) || (b.won - a.won);
      if (sortKey === 'score') return (b.score - a.score) || (b.rate - a.rate) || (b.amount - a.amount);
      return (b.rate - a.rate) || (b.won - a.won) || (b.amount - a.amount);
    });
  }

  function rankTable(rows, sortKey) {
    if (!rows || !rows.length) return '<div class="fempty">暂无数据</div>';
    var list = rankSortRows(rows, sortKey);
    var body = list.map(function (r, i) {
      var medal = i === 0 ? ' rank-top1' : i === 1 ? ' rank-top2' : i === 2 ? ' rank-top3' : '';
      var teamText = r.region || '未分组';
      return '<tr>' +
        '<td><em class="rank-no' + medal + '">' + (i + 1) + '</em></td>' +
        '<td><b>' + esc(r.name) + '</b></td>' +
        '<td>' + esc(teamText) + '</td>' +
        '<td class="num"><button class="link-btn rank-link" data-rank-user="' + esc(r.account) + '">' + r.total + '</button></td>' +
        '<td class="num">' + r.won + '</td>' +
        '<td class="num' + (sortKey === 'rate' ? ' hi' : '') + '">' + Number(r.rate || 0).toFixed(1) + '%</td>' +
        '<td class="num' + (sortKey === 'amount' ? ' hi' : '') + '">' + moneyText(r.amount) + '</td>' +
        '<td class="num' + (sortKey === 'score' ? ' hi' : '') + '">' + (r.score || 0) + '</td>' +
        '<td class="num' + (r.missing ? ' warn' : '') + '">' + r.missing + '</td>' +
        '</tr>';
    }).join('');
    return '<div class="rank-wrap"><table class="rank-table"><thead><tr>' +
      '<th>排名</th><th>业务员</th><th>区域</th><th class="num">商机总数</th><th class="num">客户付款</th>' +
      '<th class="num">转化率</th><th class="num">商机总金额</th><th class="num">商机总分</th><th class="num">未填金额</th>' +
      '</tr></thead><tbody>' + body + '</tbody></table></div>';
  }

  function viewRanking() {
    var d = state.ranking;
    var sortKey = state.rankSort || 'rate';
    var sortSwitch = '<div class="subswitch">' +
      '<button class="ss' + (sortKey === 'rate' ? ' on' : '') + '" data-ranksort="rate">按转化率</button>' +
      '<button class="ss' + (sortKey === 'amount' ? ' on' : '') + '" data-ranksort="amount">按商机金额</button>' +
      '<button class="ss' + (sortKey === 'score' ? ' on' : '') + '" data-ranksort="score">按商机总分</button></div>';
    var updated = d && d.updatedAt ? ' · 更新于 ' + esc(d.updatedAt) : '';
    var head = '<div class="rank-page"><div class="page-head"><div class="desc">按自然月统计：商机转化率 = 当月处于「客户付款」阶段的商机数 ÷ 30（分母固定 30）；商机金额按业务员实际填写金额的月份统计，同一笔只算一次；商机总分 = 需求讨论 1 分 + 报价方案 2 分 + PI制作 3 分 + 客户付款 4 分，逐商机累加。数据每晚 00:00 自动更新' + updated + '，也可手动刷新</div>' +
      '<div class="page-actions">' + teamViewSwitch() + monthSelect() +
      '<button class="btn sm" data-act="rank-refresh">刷新战力榜数据</button></div></div>';
    if (!d || d.loading) return head + '<div class="empty">正在统计 ' + esc(monthLabel(state.rankMonth)) + ' 数据…</div></div>';
    if (d.error) return head + '<div class="empty">' + esc(d.error) + '</div></div>';
    var people = (d.items || []).length;
    var overall = people ? ((d.won || 0) * 100 / (30 * people)) : 0;
    var stats = '<div class="summary">' +
      '<span><b>' + esc(monthLabel(d.month)) + '</b>统计月份</span>' +
      '<span><b>' + (d.total || 0) + '</b>商机总数</span>' +
      '<span><b>' + (d.won || 0) + '</b>赢单</span>' +
      '<span><b>' + overall.toFixed(1) + '%</b>整体转化率</span>' +
      '<span><b>' + moneyText(d.amount) + '</b>商机总金额</span>' +
      '<span><b>' + (d.score || 0) + '</b>商机总分</span>' +
      '<span><b class="red">' + (d.missing || 0) + '</b>未填金额</span></div>';
    var list = rankSortRows(d.items || [], sortKey);
    return head + stats +
      '<div class="rank-sort">' + sortSwitch + '</div>' +
      '<div class="detail-card rank-card"><h4>' + (RANK_TITLES[sortKey] || RANK_TITLES.rate) + '</h4>' +
      rankTable(list, sortKey) + '</div></div>';
  }

  function viewTeam() {
    if (isAdmin() && state.teamView === 'rank') return viewRanking();
    var list = teamList();
    var members = users.filter(function (u) {
      if (u.status === 'disabled') return false;
      if (isAdmin()) {
        if (u.role === 'admin') return false;
        if (state.teamGroup && (u.team || '—') !== state.teamGroup) return false;
        return true;
      }
      if (u.id === state.userId) return true;
      return u.role === 'member' && me().teamId && u.teamId === me().teamId;
    });
    if (state.member && !members.some(function (u) { return u.id === state.member; })) state.member = '';
    var memberSel = '<select id="teamMember"><option value="">全部业务员</option>' + members.map(function (u) {
      return '<option value="' + u.id + '" ' + (state.member === u.id ? 'selected' : '') + '>' + u.name + '</option>';
    }).join('') + '</select>';
    var groups = [];
    users.forEach(function (u) {
      var g = u.group || u.teamRegion || ((u.team && u.team !== '—') ? u.team : '');
      if (u.role !== 'admin' && g && groups.indexOf(g) < 0) groups.push(g);
    });
    var groupSel = isAdmin() ? '<select id="teamGroup"><option value="">全部组</option>' + groups.map(function (g) {
      return '<option value="' + esc(g) + '" ' + (state.teamGroup === g ? 'selected' : '') + '>' + esc(g) + '</option>';
    }).join('') + '</select>' : '';
    var adminStatus = isAdmin() ? '<select id="teamStatus"><option value="">全部状态</option>' +
      '<option value="opp" ' + (state.teamStatus === 'opp' ? 'selected' : '') + '>商机跟进中</option>' +
      '<option value="overdue" ' + (state.teamStatus === 'overdue' ? 'selected' : '') + '>已逾期</option>' +
      '<option value="won" ' + (state.teamStatus === 'won' ? 'selected' : '') + '>赢单</option>' +
      '<option value="pool" ' + (state.teamStatus === 'pool' ? 'selected' : '') + '>丢单中</option></select>' : '';
    var backBar = isAdmin() && state.rankReturn
      ? '<div class="rank-back-bar"><button class="btn primary sm" data-act="rank-back">← 返回战力榜</button><span class="hint">当前查看：' +
        esc((users.filter(function (x) { return x.id === state.member; })[0] || {}).name || '业务员') + ' 的个人商机</span></div>'
      : '';
    var html = '<div class="page-head"><div class="desc">' +
      (isAdmin() ? '管理员只读：默认展示全部业务员的商机，可按组别、业务员、状态筛选' : '团队商机：汇总本组组员的各阶段商机，不按业务员视角展示') +
      '</div><div class="page-actions">' + '<button class="btn sm" data-act="bug-open">提交商机BUG</button>' + teamViewSwitch() + followSwitch() + periodSelect() + groupSel + memberSel + (isAdmin() ? adminStatus : subSwitch(list)) + '</div></div>' +
      summaryBar(list) +
      (state.tab === 'main' ? flow(list, { team: true }) : listBlock(list, { team: true }));
    return backBar + (isAdmin() ? '<div class="admin-follow">' + html + '</div>' : html);
  }

  function viewMine() {
    var list = mineList();
    return '<div class="page-head"><div class="desc">创建商机后自动开始成交周期；上传本阶段图片证据后可进入下一阶段</div>' +
      '<div class="page-actions">' +
      (!isAdmin() ? '<button class="btn sm' + (state.mergeMode ? ' primary' : '') +
        '" data-act="merge-mode">' + (state.mergeMode ? '退出合并' : '合并商机') + '</button>' : '') +
      '<button class="btn sm" data-act="bug-open">提交商机BUG</button>' + followSwitch() + periodSelect() + subSwitch(list) +
      '<button class="btn primary sm" data-act="create-opp">+ 新建商机</button></div></div>' +
      summaryBar(list) +
      (state.tab === 'main' ? flow(list, { team: false, merge: state.mergeMode })
        : listBlock(list, { team: false, merge: state.mergeMode })) +
      mergeBar();
  }

  function viewStage() {
    var list = state.page === 'team' ? teamList() : mineList();
    var team = state.page === 'team';
    var rows = state.stageView === '丢单池' ? list.filter(function (c) { return c.status === 'pool'; }) : stageRows(list, state.stageView);
    var cards = rows.map(function (c) {
      return c.status === 'pool'
        ? poolCard(c, { team: team, ops: team ? '' : opsFor(c, { team: false }) })
        : oppCard(c, { team: team, ops: team ? '' : opsFor(c, { team: false }) });
    }).join('');
    var stageAttr = state.stageView && state.stageView !== '丢单池' ? state.stageView : '';
    return '<div class="stage-bar"><button class="btn sm" data-stage-back="1">← 返回商机推进</button>' +
      '<h2>' + esc(state.stageView) + '</h2><span class="tag gray">' + rows.length + ' 个商机</span></div>' +
      '<div class="clist" data-stage="' + esc(stageAttr) + '">' + (rows.length ? cards : '<div class="empty">该阶段暂无商机</div>') + '</div>';
  }

  /* ---------- 商机详情 ---------- */
  function logLabel(t) {
    return t === 'transfer' ? '转入商机' : t === 'advance' ? '阶段推进' : t === 'won' ? '成交' :
      t === 'evidence' ? '上传证据' : t === 'pool' ? '转入丢单池' : t === 'reopen' ? '重新激活' :
      t === 'merge' ? '合并商机' : '操作';
  }

  function logList(c) {
    if (!c.log || !c.log.length) return '<div class="fempty">暂无操作留痕</div>';
    return '<div class="log">' + c.log.slice().reverse().map(function (x) {
      return '<div class="log-item"><b>' + logLabel(x.type) + '</b> ' + esc(x.text) +
        '<span class="log-time">' + fmtTime(x.at) + ' · ' + esc(ownerName(x.by)) + '</span></div>';
    }).join('') + '</div>';
  }

  function evGroups(c) {
    var editable = !state.detailReadonly && (c.status === 'opp' || c.status === 'won');
    var order = stages.slice();
    var groups = order.map(function (s) {
      var evs = (c.evidence || []).filter(function (e) { return e.stage === s; });
      if (!evs.length && !(editable && s === c.stage)) return '';
      var open = state.evOpen[s] !== false;
      var imgs = evs.map(function (e) {
        return '<div class="ev-cell">' +
          '<button class="ev-thumb" data-ev-open="' + e.id + '" title="' + esc(e.name) + '">' +
          '<img src="' + e.dataUrl + '" alt="' + esc(e.name) + '">' +
          '<span>' + esc(e.name) + '</span></button>' +
          (editable ? '<button class="link-btn ev-note-btn" data-ev-note="' + e.id + '">商机说明</button>' : '') +
          '<div class="ev-note' + (e.note ? '' : ' empty') + '">' +
          (e.note ? esc(e.note) : '未添加说明') + '</div>' +
          '</div>';
      }).join('');
      return '<div class="ev-group"><div class="ev-head"><b>' + esc(s) + '</b>' +
        '<span class="tag gray">' + evs.length + ' 张</span>' +
        '<em class="ev-at">' + (evs.length ? fmtFull(evs[evs.length - 1].at) : '本阶段') + '</em>' +
        '<button class="link-btn" data-ev-toggle="' + s + '">' + (open ? '隐藏' : '显示') + '</button></div>' +
        '<div class="ev-grid" style="display:' + (open ? 'grid' : 'none') + '">' +
        (imgs || '<div class="fempty">本阶段暂无证据，请上传图片</div>') + '</div></div>';
    }).join('');
    return groups || '<div class="fempty">暂无证据</div>';
  }

  function monitorTabs(c, view) {
    var mailCache = state.mails[String(c.opportunityId)];
    var waCache = state.wa[String(c.opportunityId)];
    var historyCache = state.history[String(c.opportunityId)];
    var tabs = [
      { id: 'wa', label: 'WhatsApp聊天内容', n: waCache && waCache.loaded ? (waCache.items || []).length : null },
      { id: 'mail', label: '邮件内容', n: mailCache && mailCache.loaded ? (mailCache.items || []).length : null },
      { id: 'history', label: '历史订单', n: historyCache && historyCache.loaded ? historyCache.total : null }
    ];
    return '<div class="seg">' + tabs.map(function (t) {
      return '<button class="' + (view === t.id ? 'on' : '') + '" data-act="monitor-view" data-view="' + t.id + '">' +
        t.label + (t.n === null || t.n === undefined ? '' : '<em>' + t.n + '</em>') + '</button>';
    }).join('') + '</div>';
  }

  function waPane(c) {
    var cache = state.wa[String(c.opportunityId)];
    if (!cache || cache.loading) return '<div class="fempty">正在读取 WhatsApp 聊天记录…</div>';
    if (cache.error) return '<div class="fempty">' + esc(cache.error) + '</div>';
    var items = cache.items || [];
    var nums = cache.waNumbers || [];
    var cur = cache.number || '';
    var sel = nums.length > 1 ? '<select class="wa-num" data-act="wa-number">' +
      '<option value="">全部号码</option>' +
      nums.map(function (x) {
        var val = x.full || x.tail || '';
        var on = cur && (cur === val || cur === x.tail) ? ' selected' : '';
        return '<option value="' + esc(val) + '"' + on + '>' + esc(val) +
          (x.name ? ' · ' + esc(x.name) : '') + '</option>';
      }).join('') + '</select>' : '';
    var bar = '<div class="wa-bar">' + sel +
      '<span>负责人：<b>' + esc(cache.creditStaffName || cache.ownerName || '—') + '</b></span>' +
      '<span>聊天账号：<b>' + esc(cache.account || '—') + '</b></span>' +
      '<span class="muted">共 ' + items.length + ' 条</span>' +
      (cache.demo ? '<span class="tag amber">演示数据</span>' : '') +
      '<button class="btn sm" data-act="wa-refresh">刷新</button></div>';
    if (!items.length) {
      return bar + '<div class="fempty">' + esc(cache.hint || '暂无 WhatsApp 聊天记录（同步中，稍后刷新）') + '</div>';
    }
    var rows = items.map(function (m) {
      var side = m.side === 'out' ? 'out' : 'in';
      return '<div class="wa-row ' + side + '">' +
        '<div class="wa-meta"><b>' + esc(m.name) + '</b><em>' + esc(m.time) + '</em></div>' +
        '<div class="wa-bubble">' + esc(m.text || '').replace(/\n/g, '<br>') + '</div></div>';
    }).join('');
    var hint = cache.hint ? '<div class="wa-hint">' + esc(cache.hint) + '</div>' : '';
    return bar + hint + '<div class="wa-chat" id="waChat">' + rows + '</div>';
  }

  async function loadWa(c, silent, number) {
    if (!c || !c.opportunityId) return;
    var key = String(c.opportunityId);
    var prev0 = state.wa[key] || {};
    var num = number === undefined ? (prev0.number || '') : (number || '');
    if (!silent) {
      state.wa[key] = { loading: true, items: [], number: num, waNumbers: prev0.waNumbers || [] };
      render();
    }
    try {
      var url = '/api/opportunities/' + c.opportunityId + '/whatsapp' +
        (num ? '?number=' + encodeURIComponent(num) : '');
      var d = await window.KULON_API.request(url);
      var prev = state.wa[key] || {};
      var next = {
        items: d.items || [], loaded: true, hint: d.hint || '',
        account: d.ownerAccount || '', ownerName: d.ownerName || '',
        waNumbers: d.waNumbers || [], number: d.number || '',
        matchBy: d.matchBy || '', demo: !!d.demo, error: ''
      };
      var changed = !prev.loaded || JSON.stringify(prev.items || []) !== JSON.stringify(next.items) ||
        prev.account !== next.account || prev.ownerName !== next.ownerName || prev.hint !== next.hint ||
        prev.number !== next.number || prev.matchBy !== next.matchBy || prev.demo !== next.demo;
      state.wa[key] = next;
      if (!silent || changed) render();
      var box = document.getElementById('waChat');
      if (box) box.scrollTop = box.scrollHeight;
    } catch (err) {
      if (!silent) {
        state.wa[key] = { items: [], loaded: true, error: (err && err.message) || '读取 WhatsApp 记录失败' };
        render();
      }
    }
  }

  function mailPane(c) {
    var cache = state.mails[String(c.opportunityId)];
    if (!cache || cache.loading) return '<div class="fempty">正在读取客户回复邮件…</div>';
    if (cache.error) return '<div class="fempty">' + esc(cache.error) + '</div>';
    var items = cache.items || [];
    if (!items.length) return '<div class="fempty">该客户暂无抓取到的往来邮件</div>';
    var inItems = items.filter(function (m) { return m.direction !== 'out'; });
    var head = inItems[0] || items[0];
    var meta = '<div class="mail-meta-bar">' +
      '<span class="mchip">' + esc(head.name) + '</span>' +
      '<span class="mchip blue">' + esc(head.email) + '</span>' +
      '<span class="mail-count">客户来信 <b>' + inItems.length + '</b> 封 · 我方回复 <b>' +
      (items.length - inItems.length) + '</b> 封</span></div>';
    var list = items.map(function (m, i) {
      var open = i === 0 ? state.mailOpen[m.id] !== false : !!state.mailOpen[m.id];
      var out = m.direction === 'out';
      return '<div class="mail-item' + (open ? ' open' : '') + '">' +
        '<button class="mail-head" data-act="mail-toggle" data-id="' + esc(m.id) + '">' +
        (out ? '<span class="mchip out">我方发出</span>' : '') +
        '<b>' + esc(m.name) + '</b>' +
        '<span class="mchip blue">' + esc(m.email) + '</span>' +
        '<em class="mail-time">' + esc(m.sentAt) + '</em>' +
        '<span class="m-caret"></span></button>' +
        '<div class="mail-body">' + esc(m.body) + '</div></div>';
    }).join('');
    return meta + '<div class="mail-list">' + list + '</div>';
  }

  function snapshotHtml(snap) {
    var h = snap.header || {};
    var grid = Object.keys(h).map(function (k) {
      return '<div class="og-item"><span>' + esc(k) + '</span><b>' + esc(h[k] === '' || h[k] === null ? '—' : h[k]) + '</b></div>';
    }).join('');
    var rows = (snap.items || []).map(function (it) {
      return '<tr><td>' + it.no + '</td><td>' + esc(it.spuCode) + '</td>' +
        '<td>' + esc(it.productName || it.spuName) + '</td>' +
        '<td>' + esc(it.brand || '—') + '</td>' +
        '<td>' + esc(it.spuSpec || it.spuName || '—') + '</td>' +
        '<td>' + esc(it.qty) + '</td><td>' + esc(it.unit || '—') + '</td>' +
        '<td>' + esc(it.price) + '</td><td>' + esc(it.amount) + '</td>' +
        '<td>' + esc(it.hsCode || '—') + '</td>' +
        '<td>' + esc(it.gw === '' ? '—' : it.gw) + '</td>' +
        '<td>' + esc(it.volume === '' ? '—' : it.volume) + '</td>' +
        '<td>' + esc(it.boxQty === '' ? '—' : it.boxQty) + '</td>' +
        '<td>' + esc(it.unitVol === '' ? '—' : it.unitVol) + '</td></tr>';
    }).join('');
    return '<div class="order-grid">' + grid + '</div>' +
      '<div class="table-wrap mini order-items"><table><thead><tr>' +
      '<th>#</th><th>商品编号</th><th>产品名称</th><th>产品品牌</th><th>产品型号</th>' +
      '<th>数量</th><th>计量单位</th><th>销售单价</th><th>销售金额</th><th>HS Code</th>' +
      '<th>毛重</th><th>体积</th><th>箱数</th><th>单个体积</th>' +
      '</tr></thead><tbody>' + (rows || '<tr><td colspan="14">无商品明细</td></tr>') + '</tbody></table></div>';
  }

  function latestOrderHtml(c, key) {
    var cache = state.order[key];
    if (!cache) return '';
    if (cache.loading) return '<div class="latest-order"><div class="fempty">正在读取最新销售订单…</div></div>';
    if (cache.error) return '<div class="latest-order"><div class="fempty">' + esc(cache.error) + '</div></div>';
    var snap = cache.snapshot;
    if (!snap) return '';
    var open = state.orderOpen !== false;
    return '<div class="latest-order">' +
      '<button class="latest-head" data-act="latest-toggle">' +
      '<span class="tag dark">最新销售订单</span>' +
      (c.fumengBillCode ? '' : '<span class="tag amber">孚盟直建</span>') +
      '<b>' + esc(snap.billCode || c.fumengBillCode || '—') + '</b>' +
      '<em>' + esc(snap.fetchedAt || '') + '</em>' +
      '<span class="m-caret' + (open ? ' open' : '') + '"></span></button>' +
      '<div class="latest-body" style="display:' + (open ? 'block' : 'none') + '">' +
      snapshotHtml(snap) +
      '<div class="latest-foot"><button class="btn sm" data-act="order-refresh">从孚盟刷新</button></div>' +
      '</div></div>';
  }

  function historyPane(c) {
    var key = String(c.opportunityId);
    var latest = latestOrderHtml(c, key);
    var cache = state.history[key];
    if (!cache || cache.loading) return latest + '<div class="fempty">正在查询孚盟历史订单…</div>';
    if (cache.error) return latest + '<div class="fempty">' + esc(cache.error) + '</div>';
    var isOld = cache.kind === 'old';
    var bar = '<div class="wa-bar">' +
      '<span>客户状态：<b>' + (isOld ? '老客户' : '新客户') + '</b></span>' +
      '<span class="muted">历史订单 ' + (cache.total || 0) + ' 笔</span>' +
      '<button class="btn sm" data-act="history-refresh">刷新</button></div>';
    if (!cache.total) {
      return latest + bar + '<div class="fempty">未查询到该客户的孚盟历史订单，因此判定为新客户</div>';
    }
    var rows = (cache.orders || []).map(function (o) {
      return '<tr><td class="mono">' + esc(o.billCode || '—') + '</td>' +
        '<td>' + esc(o.orderDate || '—') + '</td>' +
        '<td>' + esc(o.amount || '—') + '</td>' +
        '<td>' + esc(o.goods || '—') + '</td></tr>';
    }).join('');
    return latest + bar + '<div class="table-wrap mini order-items"><table><thead><tr>' +
      '<th>订单编号</th><th>订单日期</th><th>金额</th><th>产品摘要</th>' +
      '</tr></thead><tbody>' + rows + '</tbody></table></div>';
  }

  async function loadHistory(c) {
    if (!c || !c.opportunityId) return;
    var key = String(c.opportunityId);
    state.history[key] = { loading: true, orders: [], total: 0, kind: '' };
    render();
    try {
      var d = await window.KULON_API.request('/api/opportunities/' + c.opportunityId + '/history-orders');
      state.history[key] = {
        loaded: true, orders: d.orders || [], total: d.total || 0, kind: d.kind || '',
        error: ''
      };
    } catch (err) {
      state.history[key] = { loaded: true, orders: [], total: 0, kind: '',
                             error: (err && err.message) || '读取历史订单失败' };
    }
    render();
  }

  function monitorCard(c) {
    var readonly = state.detailReadonly || (c.status !== 'opp' && c.status !== 'won');
    var view = state.monitorView || 'wa';
    if (view === 'order') view = 'history';

    var foot = '';
    if (c.status === 'opp' || c.status === 'won') {
      if (readonly) {
        foot = '<div class="monitor-foot"><span class="fmeta">只读视图</span></div>';
      } else if (c.stage === '客户付款') {
        foot = '<div class="monitor-foot"><span class="fmeta">' +
          (c.fumengBillCode ? '已登记孚盟订单：' + esc(c.fumengBillCode)
            : '客户付款阶段 = 已赢单，如已在孚盟下单请登记订单') +
          '</span><button class="btn primary" data-act="advance" data-id="' + c.id + '">' +
          (c.fumengBillCode ? '重新登记订单' : '登记孚盟订单') + ' &gt;&gt;&gt;</button></div>';
      } else {
        var aiTip = c.aiStageAt
          ? '最近 AI 判定：' + esc(c.stage) + '（置信度 ' + esc(c.aiStageConfidence || '—') + '）'
          : '阶段由 AI 根据 WhatsApp 聊天自动推进，判错时可人工修正';
        foot = '<div class="monitor-foot"><span class="fmeta">' + aiTip + '</span>' +
          '<button class="btn" data-act="stage-correct" data-id="' + c.id + '">修正阶段</button></div>';
      }
    }

    var body;
    if (view === 'mail') body = mailPane(c);
    else if (view === 'history') body = historyPane(c);
    else body = waPane(c);
    body += foot;

    return '<div class="detail-card monitor-card">' +
      '<div class="monitor-head"><div><h4>商机监控</h4>' +
      '<p>WhatsApp 聊天内容 / 客户回复邮件 / 历史订单</p></div>' +
      '<div class="monitor-tools">' + monitorTabs(c, view) +
      '</div></div>' + body + '</div>';
  }

  async function loadMails(c) {    if (!c || !c.opportunityId) return;
    var key = String(c.opportunityId);
    state.mails[key] = { loading: true, items: [] };
    state.mailOpen = {};
    render();
    try {
      var d = await window.KULON_API.request('/api/opportunities/' + c.opportunityId + '/mails');
      state.mails[key] = { items: d.items || [], loaded: true, error: d.error || '' };
    } catch (err) {
      state.mails[key] = { items: [], loaded: true, error: (err && err.message) || '读取邮件失败' };
    }
    render();
  }

  async function loadOrder(c, refresh) {
    if (!c || !c.opportunityId) return;
    var key = String(c.opportunityId);
    state.order[key] = { loading: true, snapshot: state.order[key] ? state.order[key].snapshot : null };
    render();
    try {
      var url = '/api/opportunities/' + c.opportunityId + '/fumeng-order' + (refresh ? '/refresh' : '');
      var d = await window.KULON_API.request(url, refresh ? { method: 'POST' } : {});
      state.order[key] = { snapshot: d.snapshot || null, error: '' };
    } catch (err) {
      state.order[key] = { snapshot: null, error: (err && err.message) || '读取孚盟订单失败' };
    }
    render();
  }

  const MATCH_LABEL = { bill_code: '编号精确', customer_id: 'UUID 精确', company_name: '公司名相似' };

  function actionChip(label, rec) {
    if (!rec) return '<span class="tag gray">' + label + '：无</span>';
    return '<span class="tag green">' + label + '：有</span>' +
      '<span class="fmeta">' + esc(rec.docNo || '—') + ' · ' + esc(rec.date || '—') +
      ' · ' + esc(rec.employee || '—') + ' · ' + (MATCH_LABEL[rec.match] || rec.match || '') + '</span>';
  }

  function actionCheckHtml(c) {
    if (!c.opportunityId) return '';
    var d = state.actions[String(c.opportunityId)];
    var head = '<div class="ac-head"><b>KulonTool 动作核对</b>' +
      '<button class="link-btn" data-act="actions-refresh">重新核对</button></div>';
    if (!d) return '<div class="action-check">' + head + '<div class="fmeta">正在核对报价 / PI 动作…</div></div>';
    if (d.error) return '<div class="action-check">' + head + '<div class="fmeta">' + esc(d.error) + '</div></div>';
    var html = '<div class="action-check">' + head +
      '<div class="ac-line">' + actionChip('报价单', d.quote) + '</div>' +
      '<div class="ac-line">' + actionChip('PI', d.pi) + '</div>';
    if (d.warn) html += '<div class="ac-warn">' + esc(d.warn) + '</div>';
    else if (d.advice) html += '<div class="ac-advice">' + esc(d.advice) + '</div>';
    return html + '</div>';
  }

  async function loadActions(c) {
    if (!c || !c.opportunityId) return;
    var key = String(c.opportunityId);
    try {
      state.actions[key] = await window.KULON_API.request('/api/opportunities/' + c.opportunityId + '/actions');
    } catch (err) {
      state.actions[key] = { error: (err && err.message) || '读取动作记录失败' };
    }
    render();
  }

  /* ---------- 手动合并商机 ---------- */
  var MERGE_FREEMAIL = ['gmail.com', 'yahoo.com', 'hotmail.com', 'outlook.com', 'qq.com',
    '163.com', '126.com', 'aol.com', 'icloud.com', 'mail.ru', 'yandex.com',
    'protonmail.com', 'gmx.com', 'web.de', 'live.com'];

  function mailDomainOf(email) {
    var parts = String(email || '').trim().toLowerCase().split('@');
    if (parts.length < 2) return '';
    return MERGE_FREEMAIL.indexOf(parts[1]) >= 0 ? '' : parts[1];
  }

  function mergeSelectedCards() {
    var out = [];
    state.mergeSel.forEach(function (oid) {
      var hit = active().filter(function (x) { return String(x.opportunityId) === String(oid); })[0];
      if (hit) out.push(hit);
    });
    // 阶段越靠后越适合当主卡
    out.sort(function (a, b) { return stages.indexOf(b.stage) - stages.indexOf(a.stage); });
    return out;
  }

  function mergeBar() {
    if (!state.mergeMode) return '';
    var n = state.mergeSel.length;
    return '<div class="merge-bar"><span>已选 <b>' + n + '</b> 张 · 勾选同一公司的卡片后点合并</span>' +
      '<button class="btn sm" data-act="merge-cancel">取消</button>' +
      '<button class="btn primary sm" data-act="merge-go"' + (n >= 2 ? '' : ' disabled') + '>合并</button></div>';
  }

  function openMergeConfirm() {
    var cards = mergeSelectedCards();
    if (cards.length < 2) { toast('请至少勾选 2 张商机卡'); return; }
    if (cards.some(function (x) { return x.ownerId !== state.userId; })) {
      toast('只能合并你自己名下的商机卡');
      return;
    }
    if (cards.some(function (x) { return x.status === 'pool'; })) {
      toast('丢单池的商机不能合并');
      return;
    }
    var main = cards[0];
    var dom = mailDomainOf(main.email);
    var bad = cards.filter(function (x) {
      if (x.company && main.company &&
        x.company.trim().toLowerCase() === main.company.trim().toLowerCase()) return false;
      if (main.externalId && x.externalId && String(main.externalId) === String(x.externalId)) return false;
      return !(dom && dom === mailDomainOf(x.email));
    });
    if (bad.length) {
      toast('「' + (bad[0].company || '未命名') + '」与主卡不是同一公司/域名，不能合并');
      return;
    }
    var rows = cards.map(function (x, i) {
      return '<label class="merge-item"><input type="radio" name="mainCard" value="' + x.opportunityId + '"' +
        (i === 0 ? ' checked' : '') + '>' +
        '<span class="merge-main"><b>' + esc(x.company || '—') + '</b>' +
        '<em>#' + esc(x.opportunityId) + ' · ' + esc(x.stage || x.status) +
        (x.contact ? ' · ' + esc(x.contact) : '') +
        (x.whatsapp ? ' · WA ' + esc(x.whatsapp) : '') + '</em></span></label>';
    }).join('');
    var body = '<div class="merge-hint">选择保留哪张作为主卡（默认阶段最靠后的那张），其余卡并入主卡：' +
      '号码并入同一张卡、聊天仍可按号码切换、操作留痕一并并入；30 天内可在卡片详情撤销。</div>' +
      '<div class="merge-list">' + rows + '</div><div class="form-error" id="mErr"></div>';
    var m = openSheet({
      title: '合并商机',
      sub: '已选 ' + cards.length + ' 张卡',
      body: body,
      foot: '<button class="btn" id="mCancel">取消</button>' +
        '<button class="btn primary" id="mergeOk">确认合并</button>'
    });
    var ok = m.foot.querySelector('#mergeOk');
    ok.onclick = async function () {
      var picked = m.body.querySelector('input[name="mainCard"]:checked');
      var target = picked ? Number(picked.value) : Number(cards[0].opportunityId);
      var ids = cards.map(function (x) { return Number(x.opportunityId); })
        .filter(function (x) { return x !== target; });
      ok.disabled = true;
      try {
        await window.KULON_API.request('/api/opportunities/' + target + '/merge',
          { method: 'POST', body: { ids: ids } });
        closeSheet();
        state.mergeMode = false;
        state.mergeSel = [];
        toast('已合并 ' + ids.length + ' 张商机卡');
        await reload();
        render();
      } catch (err) {
        ok.disabled = false;
        m.err((err && err.message) || '合并失败');
      }
    };
  }

  async function loadMerges(c) {
    if (!c || !c.opportunityId) return;
    var key = String(c.opportunityId);
    try {
      var d = await window.KULON_API.request('/api/opportunities/' + c.opportunityId + '/merges');
      state.merges[key] = d.merges || [];
    } catch (e) {
      state.merges[key] = [];
    }
    if (state.detail) render();
  }

  function mergeHistoryHtml(c) {
    var rows = state.merges[String(c.opportunityId)];
    if (!rows || !rows.length) return '';
    var latest = null;
    for (var i = 0; i < rows.length; i++) {
      if (!rows[i].undone) { latest = rows[i]; break; }
    }
    if (!latest) return '';
    var names = (latest.sources || []).map(function (s) { return '#' + s.oppId; }).join('、');
    var canUndo = latest.canUndo && !state.detailReadonly && !isAdmin() &&
      c.ownerId === state.userId;
    return '<dt>合并记录</dt><dd>已合并 ' + esc(names || '—') + '（' + fmtTime(latest.at) + '）' +
      (canUndo
        ? ' <button class="link-btn" data-act="merge-undo" data-id="' + latest.id +
          '" data-oid="' + c.opportunityId + '">撤销合并</button>'
        : (latest.canUndo ? '' : ' <span class="fmeta">已超 30 天</span>')) + '</dd>';
  }

  function actMergeUndo(mergeId, oppId) {
    confirmSheet('撤销合并',
      '撤销后，被合并的商机卡与客户卡会恢复成合并前的状态（聊天号码、操作留痕、证据一并还原）。确认撤销？',
      '确认撤销', async function () {
        try {
          await window.KULON_API.request('/api/opportunities/' + oppId + '/merge/undo',
            { method: 'POST', body: { mergeId: Number(mergeId) } });
          toast('已撤销合并');
        } catch (e) {
          fail(e);
        }
        await reload();
        state.merges = {};
        var fresh = find(state.detail);
        if (fresh) loadMerges(fresh);
      });
  }

  function viewDetail() {
    var c = find(state.detail);
    if (!c) { state.detail = null; return viewCustomers(); }
    var readonly = !!state.detailReadonly;
    var l = lifeOf(c);
    var isFollow = c.status === 'opp' || c.status === 'won' || c.status === 'pool';
    var showOwner = readonly || isAdmin() || state.page === 'team';

    var header = '<div class="detail-top"><button class="btn sm" data-back="1">← 返回</button>' +
      '<div class="detail-title"><div class="dt-title-row"><h2>' + esc(c.company) + '</h2>' +
      (showOwner ? '<em class="dt-owner">' + esc(creditLabel(c)) + '</em>' : '') +
      '<span class="dt-src">' + sourceTag(c.source) + '</span>' +
      (isFollow ? amountHtml(c, 'dt') : '') + '</div>' +
      '<div class="u-sub">' + (isFollow ? esc(c.stage || '丢单池') + ' · 更新 ' + fmtFull(c.stageAt || c.updatedAt) : '客户档案') + '</div></div>' +
      '<div class="detail-tags">' + statusTag(c) + '</div></div>';

    var info = '<div class="detail-card customer-info"><h4>客户信息</h4><dl class="kv">' +
      custInfoHtml(c) +
      '</dl>' +
      (c.archiveStatus === 'pending'
        ? '<div class="wa-hint">该客户尚未在孚盟建档，当前信息来自邮件/WhatsApp；请到孚盟建客户档案，建档后系统会自动补全。</div>'
        : '') +
      actionCheckHtml(c) +
      '</div>';

    var oppInfo = '';
    if (isFollow) {
      oppInfo = '<div class="detail-card"><h4>商机信息</h4><dl class="kv">' +
        '<dt>当前阶段</dt><dd>' + esc(c.stage || '—') + '</dd>' +
        '<dt>成交周期</dt><dd>' + (c.tier
          ? '第 ' + l.day + ' / ' + l.tier + ' 天' +
            (l.done ? ' <span class="fmeta">（已完成客户付款，计时停止）</span>'
              : (l.over > 0 ? ' <span class="odays">逾期 ' + l.over + ' 天</span>' : ''))
          : '—') +
          (!readonly && c.status === 'opp' && c.stage !== '客户付款' && Number(c.lifecycleLeft) > 0
            ? ' <button class="link-btn" data-act="lifecycle" data-id="' + c.id + '">修改成交周期</button>' : '') +
          (Number(c.lifecycleChanges) > 0 && c.status !== 'pool'
            ? ' <span class="fmeta">（已修改 ' + Number(c.lifecycleChanges) + '/4 次）</span>' : '') +
        '</dd>' +
        '<dt>行业匹配度</dt><dd>' + (c.match ? '<b class="score">' + c.match + '</b> / 100' : '—') + '</dd>' +
        '<dt>商机评级</dt><dd>' + (c.rating ? '<span class="rating-badge ' + c.rating + '">' + c.rating + '</span>' : '—') + '</dd>' +
        '<dt>商机金额</dt><dd>' + amountHtml(c) +
          (!readonly && c.stage === '客户付款' && c.opportunityId
            ? ' <button class="link-btn" data-act="set-amount" data-id="' + c.opportunityId + '">' +
              (hasAmount(c) ? '修改' : '填写') + '</button>'
            : '<span class="fmeta">（客户付款阶段可填写）</span>') + '</dd>' +
        (hasAmount(c)
          ? '<dt>填写金额时间</dt><dd>' +
            (c.amountAt ? fmtTime(c.amountAt) : '<span class="fmeta">未记录（升级前填写）</span>') + '</dd>'
          : '') +
        '<dt>商机说明</dt><dd>' + esc(c.oppNote || c.transferReason || '—') + '</dd>' +
        (c.aiStageAt ? '<dt>AI 阶段判定</dt><dd>' + esc(c.aiStageReason || '—') +
          '（置信度 ' + esc(c.aiStageConfidence || '—') + '，' + fmtFull(c.aiStageAt) + '）</dd>' : '') +
        '<dt>成交周期原因</dt><dd>' + esc(c.lifecycleReason || '—') + '</dd>' +
        (c.wonAt ? '<dt>成交时间</dt><dd>' + fmtFull(c.wonAt) +
          (!readonly && c.opportunityId
            ? ' <button class="link-btn" data-act="won-edit" data-id="' + c.opportunityId + '">修改</button>'
            : '') + '</dd>' : '') +
        mergeHistoryHtml(c) +
        '</dl>' +
        '<div class="log-wrap"><div class="log-title">操作留痕</div>' + logList(c) + '</div>' +
        (readonly || c.status !== 'opp' ? '' :
          '<div class="detail-ops">' +
          '<button class="btn sm warn" data-act="to-pool" data-id="' + c.id + '">转入丢单池</button></div>') +
        '</div>';
    } else if (c.status === 'pool') {
      oppInfo = '<div class="detail-card"><h4>丢单信息</h4><div class="note-box">丢单原因：' + esc(c.poolReason || '—') +
        '<br>转入丢单池时间：' + fmtFull(c.poolAt) + '</div>' +
        (readonly ? '' : '<div class="detail-ops"><button class="btn sm" data-act="reopen" data-id="' + c.id + '">重新激活</button></div>') +
        '<div class="log-wrap"><div class="log-title">操作留痕</div>' + logList(c) + '</div></div>';
    }

    // 阶段推进待审批：商机状态仍为推进中，但 owner 已提交推进申请，组长可在此审批
    var right = isFollow && c.status !== 'pool' ? monitorCard(c) :
      '<div class="detail-card"><h4>商机监控</h4><div class="note-box">' +
      (c.status === 'pool' ? '丢单池中的商机不展示监控记录，重新激活后将重新开始。'
        : '商机监控会在 AI 识别后自动开启。') +
      '</div></div>';

    return header + '<div class="detail-grid"><div class="detail-left">' + info + oppInfo +
      '</div><div class="detail-right">' + right + '</div></div>';
  }

  /* ---------- 用户与权限 ---------- */
  function roleName(r) {
    return r === 'admin' ? '管理员' : r === 'leader' ? '组长' : '组员';
  }

  function userScope(u) {
    if (u.role === 'admin') return '全公司（只读）';
    var regions = (u.region || '').split(/[,，、;；\s]+/).filter(function (v) { return !!v; });
    if (!regions.length) return '未设置区域';
    if (regions.indexOf('全区域') >= 0) return '全区域（所有区域）';
    return regions.join('、') + (u.role === 'leader' ? '（含待分配）' : '');
  }

  function deptOptions(current) {
    var names = DEPARTMENTS.slice();
    state.adminUsers.forEach(function (u) {
      if (u.department && names.indexOf(u.department) < 0) names.push(u.department);
    });
    return names.map(function (d) {
      return '<option value="' + esc(d) + '"' + (d === current ? ' selected' : '') + '></option>';
    }).join('');
  }

  /* ---------- 自动设置 ---------- */
  async function loadAutomation() {
    state.automationLoaded = true;
    try {
      var d = await window.KULON_API.request('/api/admin/automation');
      state.automation = d.jobs || [];
      state.automationConfig = d.config || {};
    } catch (err) {
      state.automation = [];
      toast((err && err.message) || '读取自动设置失败');
    }
    if (state.page === 'automation') render();
  }

  function autoStatus(s) {
    var map = {
      running: ['green', '运行中'], stopped: ['gray', '已停止'], paused: ['gray', '已暂停'],
      done: ['green', '已完成'],
      error: ['red', '异常'], warning: ['amber', '注意'],
      disabled: ['gray', '已停用'], not_logged_in: ['amber', '未登录'],
      by_request: ['blue', '按需调用']
    };
    var v = map[s] || ['gray', s || '—'];
    return '<span class="tag ' + v[0] + '">' + esc(v[1]) + '</span>';
  }

  var CFG_SEC_NAMES = {
    wa: 'WhatsApp 聊天采集', mail: '邮件采集 / 正文补抓', fumeng_sync: '孚盟档案同步',
    archive_status: '建档状态检查', ai: 'AI 识别 / 阶段推进 / 四维分析'
  };

  function renderConfig() {
    var cfg = state.automationConfig || {};
    var rows = Object.keys(cfg).map(function (section) {
      var fields = cfg[section] || {};
      var inputs = Object.keys(fields).map(function (k) {
        var f = fields[k];
        return '<label class="cfg-field"><span>' + esc(f.label) + '</span>' +
          '<input type="number" min="0" step="any" data-cfg="' + esc(section) + '.' + esc(k) +
          '" value="' + esc(f.value) + '"></label>';
      }).join('');
      return '<div class="cfg-section"><b>' + esc(CFG_SEC_NAMES[section] || section) + '</b>' +
        '<div class="cfg-fields">' + inputs + '</div></div>';
    }).join('');
    return '<div class="detail-card config-card"><h4>可调参数</h4>' +
      '<p class="fmeta" style="margin:4px 0 12px">修改后点「保存参数」，下一轮循环即生效；邮件采集/正文补抓的间隔与上限保存后会自动重启采集进程。</p>' +
      '<div class="cfg-sections">' + rows + '</div>' +
      '<button class="btn primary sm" data-act="config-save" style="margin-top:12px">保存参数</button></div>';
  }

  function viewAutomation() {
    var jobs = state.automation || [];
    if (!state.automationLoaded) { loadAutomation(); return '<div class="fempty">正在读取自动设置…</div>'; }
    if (!jobs.length) return '<div class="fempty">暂无自动化任务</div>';
    var cards = jobs.map(function (j) {
      var detail = j.detail || {};
      var chips = Object.keys(detail).map(function (k) {
        return '<span class="auto-chip">' + esc(k) + '：<b>' + esc(detail[k] === null || detail[k] === '' ? '—' : detail[k]) + '</b></span>';
      }).join('');
      var actions = '';
      if (j.canToggle) {
        actions += '<label class="switch"><input type="checkbox" data-act="auto-toggle" data-key="' +
          esc(j.key) + '"' + (j.enabled ? ' checked' : '') + '><span class="slider"></span></label>';
      }
      if (j.canRun) {
        actions += '<button class="btn sm" data-act="auto-run" data-key="' + esc(j.key) + '">立即运行</button>';
      }
      if ((j.key === 'mail' || j.key === 'mail_body') &&
          j.detail && j.detail['登录状态'] !== '已登录') {
        actions = '<button class="btn sm primary" data-act="auto-login">打开登录窗口</button>' + actions;
      }
      return '<div class="auto-card">' +
        '<div class="auto-head"><div><b>' + esc(j.name) + '</b> ' + autoStatus(j.status) + '</div>' +
        '<div class="auto-meta">' + (j.interval ? '每 ' + j.interval + ' 秒' : '按需') +
        ' · 上次 ' + esc(j.lastRun || '—') + '</div></div>' +
        '<p class="auto-desc">' + esc(j.description || '') + '</p>' +
        '<div class="auto-line">接口：<code>' + esc(j.endpoint || '—') + '</code></div>' +
        '<div class="auto-line">返回内容：<code>' + esc(j.returnSample || '—') + '</code></div>' +
        (chips ? '<div class="auto-chips">' + chips + '</div>' : '') +
        '<div class="auto-msg">' + esc(j.lastMessage || '') + '</div>' +
        (actions ? '<div class="auto-ops">' + actions + '</div>' : '') +
        '</div>';
    }).join('');
    return renderConfig() + '<div class="auto-grid">' + cards + '</div>';
  }

  async function loadBugs() {
    try {
      var d = await window.KULON_API.request('/api/bugs');
      state.adminBugs = d.items || [];
      state.bugOpenCount = d.openCount || 0;
    } catch (e) {
      state.adminBugs = [];
      toast((e && e.message) || 'BUG 列表加载失败');
    }
    render();
  }

  function viewBugs() {
    var list = state.adminBugs || [];
    var filtered = state.bugFilter
      ? list.filter(function (b) { return b.status === state.bugFilter; })
      : list;
    var head = '<div class="page-head"><div class="desc">业务员提交的系统问题与建议：共 ' +
      list.length + ' 条，待处理 ' + (state.bugOpenCount || 0) + ' 条</div>' +
      '<div class="page-actions"><select id="bugFilter">' +
      '<option value=""' + (!state.bugFilter ? ' selected' : '') + '>全部</option>' +
      '<option value="open"' + (state.bugFilter === 'open' ? ' selected' : '') + '>待处理</option>' +
      '<option value="fixed"' + (state.bugFilter === 'fixed' ? ' selected' : '') + '>已修复</option>' +
      '</select><button class="btn sm" data-act="bug-reload">刷新</button></div></div>';
    if (!filtered.length) {
      return head + '<div class="fempty">暂无 BUG 反馈</div>';
    }
    var cards = filtered.map(function (b) {
      var imgs = (b.images || []).map(function (src) {
        return '<a class="bug-img-link" href="' + esc(src) + '" target="_blank" rel="noopener">' +
          '<img class="bug-img" src="' + esc(src) + '" alt="BUG截图" loading="lazy"></a>';
      }).join('');
      return '<div class="bug-card' + (b.status === 'fixed' ? ' is-fixed' : '') + '">' +
        '<div class="bug-head"><b>' + esc(b.userName) + '</b>' +
        '<span class="fmeta">' + fmtTime(b.createdAt) + '</span>' +
        (b.status === 'fixed'
          ? '<span class="tag green">已修复</span>'
          : '<span class="tag red">待处理</span>') + '</div>' +
        '<div class="bug-content">' + esc(b.content || '（未填写描述）').replace(/\n/g, '<br>') + '</div>' +
        (imgs ? '<div class="bug-imgs">' + imgs + '</div>' : '') +
        (b.reply ? '<div class="bug-reply-view"><b>处理说明：</b>' + esc(b.reply) + '</div>' : '') +
        '<div class="bug-actions"><input class="bug-reply" placeholder="处理说明（选填）" value="' +
        esc(b.reply || '') + '">' +
        (b.status === 'fixed'
          ? '<button class="btn sm" data-act="bug-status" data-id="' + b.id + '" data-status="open">重新打开</button>'
          : '<button class="btn primary sm" data-act="bug-status" data-id="' + b.id + '" data-status="fixed">标记已修复</button>') +
        '</div></div>';
    }).join('');
    return head + '<div class="bug-list">' + cards + '</div>';
  }

  function openBugSheet() {
    var m = openSheet({
      title: '提交商机BUG',
      sub: '描述你遇到的问题，可上传截图；提交后管理员会在「BUG池」处理',
      body: '<div class="form-row"><label>问题描述</label>' +
        '<textarea id="bugText" rows="5" placeholder="例如：点登记孚盟订单没反应；或某字段显示不对"></textarea></div>' +
        '<div class="form-row"><label>截图（最多 6 张）</label>' +
        '<input id="bugFiles" type="file" accept="image/*" multiple></div>' +
        '<div class="form-error" id="mErr"></div>',
      foot: '<button class="btn" id="mCancel">取消</button>' +
        '<button class="btn primary" id="bugOk">提交</button>'
    });
    m.foot.querySelector('#bugOk').onclick = async function () {
      var text = (m.body.querySelector('#bugText').value || '').trim();
      var input = m.body.querySelector('#bugFiles');
      var files = Array.prototype.slice.call(input.files || []);
      var btn = m.foot.querySelector('#bugOk');
      var err = m.body.querySelector('#mErr');
      err.classList.remove('on');
      if (!text && !files.length) {
        err.textContent = '请填写问题描述或上传截图';
        err.classList.add('on');
        return;
      }
      if (files.length > 6) {
        err.textContent = '最多上传 6 张截图';
        err.classList.add('on');
        return;
      }
      var fd = new FormData();
      fd.append('content', text);
      files.forEach(function (f) { fd.append('files', f); });
      btn.disabled = true;
      try {
        await window.KULON_API.request('/api/bugs', { method: 'POST', body: fd });
        closeSheet();
        toast('BUG 已提交，感谢反馈');
      } catch (e) {
        btn.disabled = false;
        err.textContent = (e && e.message) || '提交失败';
        err.classList.add('on');
      }
    };
  }

  function viewUsers() {
    var sopCard = '<div class="detail-card api-card" style="margin-bottom:12px">' +
      '<h4>📌 管理员 SOP · 人员变更标准操作</h4>' +
      '<p class="api-desc" style="line-height:1.8">' +
      '<b>换人（同一 KulonTool 账号）：</b>只改「显示名」，其他不动——界面/权限/组/区域全部不变<br>' +
      '<b>换岗：</b>改 role（member↔leader）、team、region 三个字段即可<br>' +
      '<b>新员工新账号：</b>新增用户 → 配 role/team/region → KulonTool 那边签发新 sub 票据<br>' +
      '<b>旧账号停用：</b>status 设为 disabled → KulonTool 打开时显示壳子无真实数据<br>' +
      '<span style="color:#16A06A"><b>核心原则：</b>KulonTool 账号（sub）是唯一身份锚点，显示名可改，数据库内部主键不变</span>' +
      '</p></div>';
    var list = state.adminUsers.length ? state.adminUsers : users;
    var selected = list.filter(function (u) { return String(u.id) === String(state.adminSelected); })[0];
    var rows = list.map(function (u) {
      return '<tr class="user-row' + (String(u.id) === String(state.adminSelected) ? ' selected' : '') + '" data-act="select-user" data-id="' + esc(u.id) + '">' +
        '<td class="mono">' + esc(u.account) + '</td>' +
        '<td><div class="member-name"><span class="member-avatar">' + esc(u.short) + '</span>' + esc(u.name) + '</div></td>' +
        '<td>' + (u.englishName ? esc(u.englishName) : '<span class="muted">—</span>') + '</td>' +
        '<td class="email-cell" title="' + esc(u.email || '') + '">' + (u.email ? esc(u.email) : '<span class="muted">—</span>') + '</td>' +
        '<td>' + roleName(u.role) + '</td>' +
        '<td>' + (u.status === 'active' ? '<span class="tag green">启用</span>' : '<span class="tag gray">停用</span>') + '</td>' +
        '<td>' + esc(userScope(u)) + '</td>' +
        '<td>' + esc(u.department || '未分配') + '</td>' +
        '<td>' + esc(u.team || '—') + '</td>' +
        '<td>' + esc(u.group || u.team || '—') + '</td>' +
        '<td class="mono" title="孚盟部门Key：' + esc(u.fumengDeptKey || '—') + '">' + (u.fumengCtId
          ? esc(u.fumengCtId)
          : '<span class="muted">未绑定</span>') + '</td></tr>';
    }).join('');
    var teamRows = state.adminTeams.map(function (t) {
      return '<tr><td>' + esc(t.name) + '</td>' +
        '<td>' + esc(t.leaderName || '—') + '</td>' +
        '<td>' + (t.status === 'active' ? '<span class="tag green">启用</span>' : '<span class="tag gray">停用</span>') + '</td>' +
        '<td><button class="link-btn" data-act="edit-team" data-id="' + t.id + '">编辑</button></td></tr>';
    }).join('');
    var staffList = state.adminStaff || [];
    var staffSel = staffList.filter(function (s) { return String(s.id) === String(state.adminStaffSelected); })[0];
    var staffRows = staffList.map(function (s) {
      var left = !!s.leftAt;
      var stateTag = left ? '<span class="tag gray">已离职</span>' : '<span class="tag green">在职</span>';
      return '<tr class="user-row' + (String(s.id) === String(state.adminStaffSelected) ? ' selected' : '') +
        '" data-act="select-staff" data-id="' + esc(s.id) + '">' +
        '<td><b>' + esc(s.name) + '</b></td>' +
        '<td class="mono">' + esc(s.account) + '</td>' +
        '<td>' + esc(s.region || '—') + '</td>' +
        '<td>' + (s.joinedAt ? esc(s.joinedAt) : '<span class="muted">—</span>') + '</td>' +
        '<td>' + (s.leftAt ? esc(s.leftAt) : '<span class="muted">—</span>') + '</td>' +
        '<td>' + stateTag + '</td></tr>';
    }).join('');
    return '<div class="page-head"><div><div class="desc">管理员后台（独立登录，不内嵌 KulonTool）</div>' +
      '<h2 class="admin-title">服务器用户账号</h2>' +
      '<div class="hint">账号统一保存在服务器；新增员工后请分配部门、业务组与负责区域。</div></div>' +
      '<div class="page-actions">' +
      '<span class="tag gray">共 ' + list.length + ' 个账号</span></div></div>' +
      sopCard +
      '<div class="panel"><div class="panel-head"><h3>账号列表</h3><span class="hint">点击一行选中（高亮），再用下方按钮操作</span></div>' +
      '<div class="table-wrap user-table"><table><thead><tr><th>用户名</th><th>显示名</th><th>英文名</th><th>邮箱</th><th>角色</th><th>状态</th><th>客户可见范围</th><th>部门</th><th>组名</th><th>区域分组</th><th>孚盟账号</th></tr></thead>' +
      '<tbody>' + (rows || '<tr><td colspan="11">暂无账号，点击「新增用户」开始配置。</td></tr>') + '</tbody></table></div>' +
      '<div class="user-actions">' +
      '<button class="btn sm" data-act="new-user">新增用户</button>' +
      '<button class="btn sm" data-act="dept-manage">部门与权限</button>' +
      '<button class="btn sm" data-act="edit-selected"' + (selected ? '' : ' disabled') + '>编辑用户</button>' +
      '<button class="btn sm" data-act="new-team">业务组别/所属人</button>' +
      '<button class="btn sm" data-act="toggle-selected"' + (selected ? '' : ' disabled') + '>启用/停用</button>' +
      '<button class="btn sm danger" data-act="delete-selected"' + (selected ? '' : ' disabled') + '>删除账号</button>' +
      '<button class="btn sm" data-act="sync-fumeng-users">同步孚盟业务员ID</button>' +
      '<button class="btn sm" data-act="reset-lifecycle">刷新全部成交周期</button>' +
      '<span class="hint" id="selHint">' + (selected ? '已选中：' + esc(selected.name) + '（' + esc(selected.account) + '）' : '未选中账号') + '</span>' +
      '</div></div>' +
      '<div class="user-grid" style="margin-top:14px">' +
      '<div class="panel"><div class="panel-head"><h3>分组</h3><span class="hint">组名与组长解耦</span></div>' +
      '<div class="table-wrap mini"><table><thead><tr><th>组名</th><th>组长</th><th>状态</th><th>操作</th></tr></thead>' +
      '<tbody>' + (teamRows || '<tr><td colspan="4">暂无分组</td></tr>') + '</tbody></table></div></div>' +
      '</div>' +
      '<div class="panel" style="margin-top:14px"><div class="panel-head"><h3>业务员档案（在职 / 离职）</h3>' +
      '<span class="hint">人员档案独立于账号映射；账号可复用（离职 → 新员工继承），业绩按入职/离职时间段归属</span></div>' +
      '<div class="table-wrap mini"><table><thead><tr><th>姓名</th><th>账号</th><th>区域分组</th>' +
      '<th>入职日期</th><th>离职日期</th><th>状态</th></tr></thead><tbody>' +
      (staffRows || '<tr><td colspan="6">暂无人员档案</td></tr>') + '</tbody></table></div>' +
      '<div class="user-actions">' +
      '<button class="btn sm" data-act="new-staff">新增人员</button>' +
      '<button class="btn sm" data-act="edit-staff"' + (staffSel ? '' : ' disabled') + '>编辑人员</button>' +
      '<span class="hint" id="staffHint">' + (staffSel ? '已选中：' + esc(staffSel.name) + '（' + esc(staffSel.account) + '）' : '点击一行选中') + '</span>' +
      '</div></div>' +
      '<div class="detail-card api-card"><h4>KulonTool 内嵌与身份接口（已实施）</h4>' +
      '<p class="api-desc">KulonTool 打开内嵌页时携带一次性票据，本系统验签后只取账号，再查本系统 users 表决定角色、分组与数据范围。</p>' +
      '<pre class="code">GET /客户管理?ticket=&lt;JWT&gt;\n{\n  "iss": "kulontool", "aud": "opportunity",\n  "sub": "brown", "name": "Brown", "region": "亚洲区",\n  "iat": 1763860000, "exp": 1763860300, "jti": "…"\n}\n\nPOST /api/auth/context  →  验签 / 校验 exp / 防重放 / 查 users 表\n→ 返回 user(role, teamId) + permissions + menus + 可见用户</pre>' +
      '<div class="form-hint">票据 5 分钟有效、一次性；账号停用或未映射时提示「请联系管理员分配商机权限」。管理员后台不内嵌 KulonTool，使用独立账号密码登录。</div></div>';
  }

  function viewPool() {
    var pool = state.adminPool || { stock: [], items: [], total: 0, page: 1, pageSize: 50 };
    var poolStock = (pool.stock || []).map(function (s) {
      return '<span class="tag ' + (s.region === '未分区' ? 'gray' : 'green') + '">' +
        esc(s.region) + ' ' + s.available + '</span>';
    }).join(' ') || '<span class="tag gray">暂无库存</span>';
    var stockTotal = (pool.stock || []).reduce(function (a, s) { return a + (s.available || 0); }, 0);
    var poolRows = (pool.items || []).map(function (c) {
      return '<tr><td><b>' + esc(c.company) + '</b></td><td>' + esc(c.contact || '—') + '</td>' +
        '<td>' + esc(c.email) + '</td><td>' + esc(c.country || '—') + '</td>' +
        '<td>' + esc(c.website || '—') + '</td><td>' + esc(c.phone || '—') + '</td>' +
        '<td>' + esc(c.region) + '</td><td>' + esc(c.source || '—') + '</td>' +
        '<td><button class="link-btn" data-act="edit-pool" data-id="' + c.id + '">编辑</button></td></tr>';
    }).join('');
    var poolTotal = pool.total || 0;
    var poolPage = pool.page || 1;
    var poolSize = pool.pageSize || 50;
    var poolPages = Math.max(1, Math.ceil(poolTotal / poolSize));
    var poolPager = '<div class="un-filters" style="justify-content:flex-end">' +
      '<span class="form-hint">共 ' + poolTotal + ' 条 · 第 ' + poolPage + '/' + poolPages + ' 页</span>' +
      '<button class="btn sm" data-act="pool-prev"' + (poolPage <= 1 ? ' disabled' : '') + '>上一页</button>' +
      '<button class="btn sm" data-act="pool-next"' + (poolPage >= poolPages ? ' disabled' : '') + '>下一页</button>' +
      '</div>';
    var poolRegionOpts = ['未分区'].concat(REGIONS).map(function (r) {
      return '<option value="' + r + '"' + (state.poolRegion === r ? ' selected' : '') + '>' + r + '</option>';
    }).join('');
    return '<div class="page-head"><div><div class="desc">管理员后台 · n8n 推送入库的待领取客户</div>' +
      '<h2 class="admin-title">可开发客户池</h2>' +
      '<div class="hint">组长按本组区域从这里领取；仅有库存的「待领取」客户可编辑资料与大区。</div></div>' +
      '<div class="page-actions">' +
      '<button class="btn sm" data-act="push-status">推送接收记录</button>' +
      '<span class="tag gray">待领取 ' + stockTotal + ' 条</span></div></div>' +
      '<div class="panel"><div class="panel-head"><h3>待领取客户</h3>' +
      '<span class="hint">n8n 推送入库；仅「待领取」客户可编辑</span></div>' +
      '<div class="un-filters">' +
      '<input class="un-search" id="poolQ" placeholder="搜索公司 / 邮箱" value="' + esc(state.poolQ) + '">' +
      '<select id="poolRegion"><option value="">全部区域</option>' + poolRegionOpts + '</select>' +
      '<button class="btn sm" data-act="pool-reload">刷新</button>' +
      '</div>' +
      '<div class="form-hint" style="margin-bottom:8px">当前库存：' + poolStock + '</div>' +
      '<div class="table-wrap mini"><table><thead><tr><th>公司</th><th>联系人</th><th>邮箱</th>' +
      '<th>国家</th><th>官网</th><th>电话</th><th>大区</th><th>客户来源</th><th>操作</th></tr></thead><tbody>' +
      (poolRows || '<tr><td colspan="9">暂无待领取客户，等待 n8n 推送。</td></tr>') +
      '</tbody></table></div>' +
      poolPager +
      '<div class="form-hint">未分区客户不参与组长领取；管理员可在此修正区域后立即进入对应区域库存。</div></div>' +
      '<div class="detail-card api-card"><h4>可开发客户推送（n8n → 本系统）</h4>' +
      '<p class="api-desc">n8n 每天把可开发客户全量推送到本系统，形成上述客户池；组长领取时从本系统读取，不访问 n8n。</p>' +
      '<pre class="code">POST /api/public/developable-customers\nContent-Type: application/json\n\n{\n  "batchId": "20261201T010000-001",\n  "pushedAt": "2026-12-01T01:00:00Z",\n  "mode": "full | incremental",\n  "total": 1517,\n  "customers": [ { email, companyName, contactName, country, website,\n                   industryKey, industryLabel, phone, linkedin,\n                   openCount, clickCount, lastInteractionAt,\n                   customerId, customerSource, ownerName, deptName, area } ]\n}\n\n→ 200 {"ok":true,"received":1517,"created":300,"updated":1200,\n       "skipped":17,"expired":0,"stock":[...]}</pre>' +
      '<div class="form-hint">区域只接受：南美洲 / 北美区 / 东澳区 / 中非区 / 欧洲区 / 亚洲区 / 全区域 / 未分区。' +
      '同一 batchId 幂等；已领取客户不会被重新推回池子。</div></div>';
  }

  function applyUserSelection() {
    var view = document.getElementById('view');
    if (!view) return;
    var list = state.adminUsers.length ? state.adminUsers : users;
    var u = list.filter(function (x) { return String(x.id) === String(state.adminSelected); })[0];
    Array.prototype.forEach.call(view.querySelectorAll('.user-row'), function (tr) {
      if (String(tr.getAttribute('data-id')) === String(state.adminSelected)) tr.classList.add('selected');
      else tr.classList.remove('selected');
    });
    var hint = view.querySelector('#selHint');
    if (hint) hint.textContent = u ? '已选中：' + u.name + '（' + u.account + '）' : '未选中账号';
    var be = view.querySelector('[data-act="edit-selected"]');
    var bt = view.querySelector('[data-act="toggle-selected"]');
    var bd = view.querySelector('[data-act="delete-selected"]');
    if (be) be.disabled = !u;
    if (bt) bt.disabled = !u;
    if (bd) bd.disabled = !u;
  }

  function actEditUser(uid) {
    var u = state.adminUsers.filter(function (x) { return String(x.id) === String(uid); })[0];
    if (!u) return;
    var teams = state.adminTeams.map(function (t) {
      return '<option value="' + t.id + '"' + (t.id === u.teamId ? ' selected' : '') + '>' + esc(t.name) + '</option>';
    }).join('');
    var m = openSheet({
      title: '编辑账号映射', sub: u.name + '（' + u.account + '）',
      body: formRow('账号（可修改）', '<input id="uAccount" value="' + esc(u.username || u.account) + '">') +
        '<div class="form-hint">改账号等于换人：KulonTool 那边的登录账号也必须是这个，否则票据对不上、打不开真实数据。</div>' +
        formRow('显示名', '<input id="uName" value="' + esc(u.name) + '">') +
        formRow('英文名', '<input id="uEn" value="' + esc(u.englishName || '') + '" placeholder="如 Eric">') +
        formRow('邮箱', '<input id="uMail" value="' + esc(u.email || '') + '" placeholder="如 eric@kulon.com">') +
        formRow('孚盟所属人ID', '<input id="uCt" value="' + esc(u.fumengCtId || '') + '" placeholder="点「同步孚盟业务员ID」自动填">') +
        formRow('孚盟部门Key', '<input id="uDeptKey" value="' + esc(u.fumengDeptKey || '') + '" placeholder="点「同步孚盟业务员ID」自动填">') +
        formRow('角色', '<select id="uRole">' + ['admin', 'leader', 'member'].map(function (r) {
          return '<option value="' + r + '"' + (u.role === r ? ' selected' : '') + '>' + roleName(r) + '</option>';
        }).join('') + '</select>') +
        formRow('部门', '<input id="uDept" list="uDeptList" value="' + esc(u.department || '未分配') + '"><datalist id="uDeptList">' + deptOptions(u.department) + '</datalist>') +
        formRow('所属组', '<select id="uTeam"><option value="">不分组</option>' + teams + '</select>') +
        formRow('负责区域（可多选）', '<div class="chk-group">' + REGIONS.map(function (r) {
          var on = (u.region || '').split(/[,，、;；\s]+/).indexOf(r) >= 0;
          return '<label class="chk"><input type="checkbox" name="uRegion" value="' + r + '"' + (on ? ' checked' : '') + '>' + r + '</label>';
        }).join('') + '</div>') +
        formRow('区域分组', '<input id="uGroup" value="' + esc(u.group || '') + '" placeholder="如：南美组（留空按负责区域自动生成）">') +
        formRow('状态', '<select id="uStatus">' +
          '<option value="active"' + (u.status === 'active' ? ' selected' : '') + '>启用</option>' +
          '<option value="disabled"' + (u.status === 'disabled' ? ' selected' : '') + '>停用</option></select>') +
        formRow('入职日期', '<input id="uJoined" type="date" value="' + esc(u.joinedAt || '') + '">') +
        formRow('离职日期', '<input id="uLeft" type="date" value="' + esc(u.leftAt || '') + '">') +
        '<div class="form-hint">入职/离职日期用于业绩归属起算：离职后账号可复用给新业务员，历史业绩仍记在原业务员名下。</div>' +
        '<div class="form-error" id="mErr"></div>',
      foot: '<button class="btn" id="mCancel">取消</button><button class="btn primary" id="uOk">保存</button>'
    });
    m.foot.querySelector('#uOk').onclick = async function () {
      var tid = m.body.querySelector('#uTeam').value;
      var regions = Array.prototype.map.call(
        m.body.querySelectorAll('input[name="uRegion"]:checked'),
        function (cb) { return cb.value; }
      );
      try {
        await window.KULON_API.request('/api/users/' + u.id, {
          method: 'PUT',
          body: {
            username: m.body.querySelector('#uAccount').value.trim(),
            name: m.body.querySelector('#uName').value.trim(),
            englishName: m.body.querySelector('#uEn').value.trim(),
            email: m.body.querySelector('#uMail').value.trim(),
            fumengCtId: m.body.querySelector('#uCt').value.trim(),
            fumengDeptKey: m.body.querySelector('#uDeptKey').value.trim(),
            role: m.body.querySelector('#uRole').value,
            department: m.body.querySelector('#uDept').value.trim() || '未分配',
            region: regions.join(','),
            groupName: (m.body.querySelector('#uGroup') || {}).value ? m.body.querySelector('#uGroup').value.trim() : '',
            teamId: tid ? Number(tid) : null,
            status: m.body.querySelector('#uStatus').value,
            joinedAt: m.body.querySelector('#uJoined').value,
            leftAt: m.body.querySelector('#uLeft').value
          }
        });
        closeSheet();
        await reload();
        render();
        toast('账号映射已更新');
      } catch (err) { m.err(err.message); }
    };
  }

  function actNewUser() {
    var teams = state.adminTeams.map(function (t) {
      return '<option value="' + t.id + '">' + esc(t.name) + '</option>';
    }).join('');
    var m = openSheet({
      title: '新增账号映射', sub: '账号必须是 KulonTool 中已存在的登录账号',
      body: formRow('KulonTool 账号 <em>*</em>', '<input id="nUser" placeholder="小写账号，如 brown">') +
        formRow('显示名 <em>*</em>', '<input id="nName" placeholder="业务员姓名">') +
        formRow('英文名', '<input id="nEn" placeholder="如 Eric">') +
        formRow('邮箱', '<input id="nMail" placeholder="如 eric@kulon.com（用于匹配邮件）">') +
        formRow('角色', '<select id="nRole"><option value="member">组员</option><option value="leader">组长</option><option value="admin">管理员</option></select>') +
        formRow('部门', '<input id="nDept" list="nDeptList" value="国际商务部"><datalist id="nDeptList">' + deptOptions('国际商务部') + '</datalist>') +
        formRow('所属组', '<select id="nTeam"><option value="">不分组</option>' + teams + '</select>') +
        formRow('负责区域（可多选）', '<div class="chk-group">' + REGIONS.map(function (r) {
          return '<label class="chk"><input type="checkbox" name="nRegion" value="' + r + '">' + r + '</label>';
        }).join('') + '</div>') +
        formRow('入职日期', '<input id="nJoined" type="date">') +
        '<div class="form-hint">区域用于组长领取可开发客户时确定读取范围；保存后该账号下次打开内嵌页即按新角色渲染。</div>' +
        '<div class="form-error" id="mErr"></div>',
      foot: '<button class="btn" id="mCancel">取消</button><button class="btn primary" id="nOk">创建映射</button>'
    });
    m.foot.querySelector('#nOk').onclick = async function () {
      var tid = m.body.querySelector('#nTeam').value;
      var regions = Array.prototype.map.call(
        m.body.querySelectorAll('input[name="nRegion"]:checked'),
        function (cb) { return cb.value; }
      );
      try {
        await window.KULON_API.request('/api/users', {
          method: 'POST',
          body: {
            username: m.body.querySelector('#nUser').value.trim(),
            name: m.body.querySelector('#nName').value.trim(),
            englishName: m.body.querySelector('#nEn').value.trim(),
            email: m.body.querySelector('#nMail').value.trim(),
            role: m.body.querySelector('#nRole').value,
            department: m.body.querySelector('#nDept').value.trim() || '未分配',
            region: regions.join(','),
            teamId: tid ? Number(tid) : null,
            status: 'active',
            joinedAt: m.body.querySelector('#nJoined').value
          }
        });
        closeSheet();
        await reload();
        render();
        toast('账号映射已创建');
      } catch (err) { m.err(err.message); }
    };
  }

  function actNewStaff() {
    var m = openSheet({
      title: '新增人员档案', sub: '人员档案独立于账号映射；同一账号可被多任先后使用',
      body: formRow('姓名 <em>*</em>', '<input id="sName" placeholder="业务员姓名">') +
        formRow('账号 <em>*</em>', '<input id="sAccount" placeholder="KulonTool/孚盟账号，如 eud1">') +
        formRow('区域分组', '<input id="sRegion" placeholder="如：欧洲 / 北美 / 南美">') +
        formRow('入职日期', '<input id="sJoined" type="date">') +
        formRow('离职日期', '<input id="sLeft" type="date" placeholder="留空=在职">') +
        '<div class="form-error" id="mErr"></div>',
      foot: '<button class="btn" id="mCancel">取消</button><button class="btn primary" id="sOk">保存</button>'
    });
    m.foot.querySelector('#sOk').onclick = async function () {
      try {
        await window.KULON_API.request('/api/staff', {
          method: 'POST',
          body: {
            name: m.body.querySelector('#sName').value.trim(),
            account: m.body.querySelector('#sAccount').value.trim(),
            region: m.body.querySelector('#sRegion').value.trim(),
            joinedAt: m.body.querySelector('#sJoined').value,
            leftAt: m.body.querySelector('#sLeft').value
          }
        });
        closeSheet();
        await reload();
        render();
        toast('人员档案已新增');
      } catch (err) { m.err(err.message); }
    };
  }

  function actEditStaff() {
    var s = state.adminStaff.filter(function (x) { return String(x.id) === String(state.adminStaffSelected); })[0];
    if (!s) return toast('请先选中一名人员');
    var m = openSheet({
      title: '编辑人员档案', sub: s.name + '（' + s.account + '）',
      body: formRow('姓名', '<input id="sName" value="' + esc(s.name) + '">') +
        formRow('账号', '<input id="sAccount" value="' + esc(s.account) + '">') +
        formRow('区域分组', '<input id="sRegion" value="' + esc(s.region || '') + '">') +
        formRow('入职日期', '<input id="sJoined" type="date" value="' + esc(s.joinedAt || '') + '">') +
        formRow('离职日期', '<input id="sLeft" type="date" value="' + esc(s.leftAt || '') + '" placeholder="留空=在职">') +
        '<div class="form-error" id="mErr"></div>',
      foot: '<button class="btn" id="mCancel">取消</button><button class="btn primary" id="sOk">保存</button>'
    });
    m.foot.querySelector('#sOk').onclick = async function () {
      try {
        await window.KULON_API.request('/api/staff/' + s.id, {
          method: 'PUT',
          body: {
            name: m.body.querySelector('#sName').value.trim(),
            account: m.body.querySelector('#sAccount').value.trim(),
            region: m.body.querySelector('#sRegion').value.trim(),
            joinedAt: m.body.querySelector('#sJoined').value,
            leftAt: m.body.querySelector('#sLeft').value
          }
        });
        closeSheet();
        await reload();
        render();
        toast('人员档案已更新');
      } catch (err) { m.err(err.message); }
    };
  }

  function actNewTeam() {
    var leaders = state.adminUsers.filter(function (u) { return u.role === 'leader'; });
    var teamRows = state.adminTeams.map(function (t) {
      var members = state.adminUsers.filter(function (u) {
        return String(u.teamId) === String(t.id) && u.role !== 'leader';
      }).map(function (u) { return u.name; }).join('、');
      return '<tr><td><b>' + esc(t.name) + '</b></td><td>' + esc(t.leaderName || '—') + '</td>' +
        '<td>' + (members ? esc(members) : '<span class="hint">暂无组员</span>') + '</td></tr>';
    }).join('');
    var m = openSheet({
      title: '业务组别 / 所属人',
      sub: '组名以组长命名；组员归属由「编辑用户 → 业务组」调整',
      wide: true,
      body: '<div class="sheet-block"><h4>现有分组（' + state.adminTeams.length + ' 个）</h4>' +
        '<div class="table-wrap mini"><table><thead><tr><th>组名</th><th>组长</th><th>组员</th></tr></thead><tbody>' +
        (teamRows || '<tr><td colspan="3">暂无分组，请在下方新建。</td></tr>') + '</tbody></table></div></div>' +
        '<div class="sheet-block"><h4>新建分组</h4>' +
        formRow('组名 <em>*</em>', '<input id="tName" placeholder="如：欧洲组">') +
        formRow('组长', '<select id="tLeader"><option value="">暂不指定</option>' + leaders.map(function (u) {
          return '<option value="' + u.id + '">' + esc(u.name) + '（' + esc(u.account) + '）</option>';
        }).join('') + '</select>') +
        '<div class="form-error" id="mErr"></div></div>',
      foot: '<button class="btn" id="mCancel">取消</button><button class="btn primary" id="tOk">创建</button>'
    });
    m.foot.querySelector('#tOk').onclick = async function () {
      try {
        await window.KULON_API.request('/api/teams', {
          method: 'POST',
          body: {
            name: m.body.querySelector('#tName').value.trim(),
            leaderUsername: m.body.querySelector('#tLeader').value || null
          }
        });
        closeSheet();
        await reload();
        render();
        toast('分组已创建');
      } catch (err) { m.err(err.message); }
    };
  }

  function actSelectedUser() {
    if (!state.adminSelected) return toast('请先选择一个账号');
    actEditUser(state.adminSelected);
  }

  async function actToggleSelected() {
    var u = state.adminUsers.filter(function (x) { return String(x.id) === String(state.adminSelected); })[0];
    if (!u) return toast('请先选择一个账号');
    if (u.account === 'admin') return toast('admin 账号不能停用');
    try {
      await window.KULON_API.request('/api/users/' + u.id, {
        method: 'PUT',
        body: { status: u.status === 'active' ? 'disabled' : 'active' }
      });
      await reload();
      render();
      toast(u.status === 'active' ? '账号已停用' : '账号已启用');
    } catch (err) { fail(err); }
  }

  function actDeleteSelected() {
    var u = state.adminUsers.filter(function (x) { return String(x.id) === String(state.adminSelected); })[0];
    if (!u) return toast('请先选择一个账号');
    var others = state.adminUsers.filter(function (x) {
      return String(x.id) !== String(u.id) && x.status === 'active';
    });
    var m = openSheet({
      title: '删除账号',
      sub: u.name + '（' + u.account + '）',
      body: '<p style="font-size:12px;line-height:1.8;color:#5E7A70">' +
        '测试账号名下有客户/商机时也能删除，但必须先选择接收人；正式业务员离职请用「编辑用户」改名，' +
        '或先在此把归属转移给接手人再删除。</p>' +
        formRow('接收人（名下有客户/商机时必选）',
          '<select id="delTransfer"><option value="">不转移（仅测试账号可用）</option>' +
          others.map(function (x) {
            return '<option value="' + x.id + '">' + esc(x.name) + '（' + esc(x.account) + '）</option>';
          }).join('') + '</select>') +
        '<div class="form-error" id="mErr"></div>',
      foot: '<button class="btn" id="mCancel">取消</button>' +
        '<button class="btn danger" id="delOk">确认删除</button>'
    });
    m.foot.querySelector('#delOk').onclick = async function () {
      var tid = m.body.querySelector('#delTransfer').value;
      try {
        var res = await window.KULON_API.request('/api/users/' + u.id +
          (tid ? '?transferTo=' + tid : ''), { method: 'DELETE' });
        closeSheet();
        state.adminSelected = null;
        await reload();
        render();
        var tr = res && res.transferred;
        toast(tr && (tr.customers || tr.opportunities)
          ? '账号已删除，转移 ' + tr.customers + ' 个客户、' + tr.opportunities + ' 个商机'
          : '账号已删除');
      } catch (err) { m.err(err.message); }
    };
  }

  function actEditTeam(tid) {
    var t = state.adminTeams.filter(function (x) { return String(x.id) === String(tid); })[0];
    if (!t) return;
    var leaders = state.adminUsers.filter(function (u) { return u.role === 'leader'; });
    var m = openSheet({
      title: '编辑分组',
      sub: '组名与组长解耦，组长换人不用改组名',
      body: formRow('组名', '<input id="etName" value="' + esc(t.name) + '">') +
        formRow('组长', '<select id="etLeader"><option value="">暂不指定</option>' +
          leaders.map(function (u) {
            return '<option value="' + esc(u.account) + '"' +
              (t.leaderId && String(t.leaderId) === String(u.id) ? ' selected' : '') + '>' +
              esc(u.name) + '（' + esc(u.account) + '）</option>';
          }).join('') + '</select>') +
        '<div class="form-error" id="mErr"></div>',
      foot: '<button class="btn" id="mCancel">取消</button><button class="btn primary" id="etOk">保存</button>'
    });
    m.foot.querySelector('#etOk').onclick = async function () {
      try {
        await window.KULON_API.request('/api/teams/' + t.id, {
          method: 'PUT',
          body: {
            name: m.body.querySelector('#etName').value.trim(),
            leaderUsername: m.body.querySelector('#etLeader').value || ''
          }
        });
        closeSheet();
        await reload();
        render();
        toast('分组已更新');
      } catch (err) { m.err(err.message); }
    };
  }

  async function actSyncFumengUsers() {    if (!isAdmin()) return toast('仅管理员可同步');
    toast('正在从孚盟读取业务员ID，请稍候…');
    try {
      var d = await window.KULON_API.request('/api/admin/fumeng/sync-people', { method: 'POST' });
      await reload();
      render();
      var names = (d.matched || []).map(function (m) { return m.name; }).join('、');
      toast('已绑定 ' + (d.matched || []).length + ' 人' + (names ? '：' + names : '') +
        (d.unmatched && d.unmatched.length ? '；未匹配：' + d.unmatched.join('、') : ''));
    } catch (err) { fail(err); }
  }

  function actDepartments() {
    var counts = {};
    state.adminUsers.forEach(function (u) {
      var d = u.department || '未分配';
      counts[d] = (counts[d] || 0) + 1;
    });
    var names = DEPARTMENTS.slice();
    Object.keys(counts).forEach(function (d) { if (names.indexOf(d) < 0) names.push(d); });
    var rows = names.map(function (d) {
      var members = state.adminUsers.filter(function (u) { return (u.department || '未分配') === d; });
      return '<tr><td><b>' + esc(d) + '</b></td><td>' + members.length + '</td><td>' +
        esc(members.map(function (u) { return u.name; }).join('、') || '—') + '</td></tr>';
    }).join('');
    openSheet({
      title: '部门与权限',
      sub: '部门仅用于归属展示；功能权限由角色决定',
      body: '<div class="table-wrap mini"><table><thead><tr><th>部门</th><th>人数</th><th>成员</th></tr></thead><tbody>' + rows + '</tbody></table></div>' +
        '<div class="form-hint">新增部门：在「新增用户」或「编辑用户」的部门输入框中直接填写，例如「人事部」，保存后自动出现在下拉候选。</div>' +
        '<div class="form-hint">权限规则：管理员只读全部；组长管理本组客户与团队商机；组员仅本人客户与个人商机。</div>',
      foot: '<button class="btn" id="mCancel">关闭</button>'
    });
  }

  function actEditPool(id) {
    var c = (state.adminPool.items || []).filter(function (x) { return x.id === id; })[0];
    if (!c) { toast('该客户不在当前列表'); return; }
    var m = openSheet({
      title: '编辑可开发客户',
      sub: '仅待领取客户可修正；修改区域后立即进入对应区域库存',
      body: '<div class="form-grid">' +
        formRow('公司名称', '<input id="pCompany" value="' + esc(c.company) + '">') +
        formRow('联系人', '<input id="pContact" value="' + esc(c.contact) + '">') +
        formRow('邮箱', '<input id="pEmail" value="' + esc(c.email) + '">') +
        formRow('公司官网', '<input id="pWebsite" value="' + esc(c.website) + '">') +
        formRow('国家', '<input id="pCountry" value="' + esc(c.country) + '">') +
        formRow('区域', '<select id="pRegion">' + ['未分区'].concat(REGIONS).map(function (r) {
          return '<option value="' + r + '"' + (c.region === r ? ' selected' : '') + '>' + r + '</option>';
        }).join('') + '</select>') +
        '</div><div class="form-error" id="mErr"></div>',
      foot: '<button class="btn" id="mCancel">取消</button><button class="btn primary" id="pOk">保存</button>'
    });
    m.foot.querySelector('#pOk').onclick = async function () {
      var btn = m.foot.querySelector('#pOk');
      btn.disabled = true;
      try {
        await window.KULON_API.request('/api/admin/pool/' + c.id, {
          method: 'PATCH',
          body: {
            company: m.body.querySelector('#pCompany').value.trim(),
            contact: m.body.querySelector('#pContact').value.trim(),
            email: m.body.querySelector('#pEmail').value.trim(),
            website: m.body.querySelector('#pWebsite').value.trim(),
            country: m.body.querySelector('#pCountry').value.trim(),
            area: m.body.querySelector('#pRegion').value
          }
        });
        closeSheet();
        await reload();
        render();
        toast('客户资料已更新');
      } catch (err) {
        btn.disabled = false;
        m.err(err.message);
      }
    };
  }

  function actPushStatus() {
    window.KULON_API.request('/api/sync/status').then(function (s) {
      var rows = (s.batches || []).map(function (b) {
        return '<tr><td>' + esc(b.batchId) + '</td><td>' + esc(b.mode || '—') + '</td>' +
          '<td>' + b.received + '</td><td>' + b.created + '</td><td>' + b.updated + '</td>' +
          '<td>' + (b.expired || 0) + '</td>' +
          '<td>' + esc((b.receivedAt || '').replace('T', ' ').replace('Z', '')) + '</td>' +
          '<td>' + esc(b.sourceIp || '—') + '</td></tr>';
      }).join('');
      var stock = (s.stock || []).map(function (x) {
        return '<span class="tag ' + (x.region === '未分区' ? 'gray' : 'green') + '">' +
          esc(x.region) + ' ' + x.available + '</span>';
      }).join(' ');
      openSheet({
        title: '推送接收记录',
        sub: '共 ' + s.totalBatches + ' 个批次 · 累计 ' + s.totalReceived + ' 条',
        wide: true,
        body: '<div class="form-hint" style="margin-bottom:8px">当前库存：' + (stock || '暂无') + '</div>' +
          '<div class="table-wrap mini"><table><thead><tr><th>batchId</th><th>模式</th><th>收到</th>' +
          '<th>新增</th><th>更新</th><th>过期</th><th>接收时间</th><th>来源 IP</th></tr></thead><tbody>' +
          (rows || '<tr><td colspan="8">暂无推送记录。对方首次推送后将在此显示。</td></tr>') +
          '</tbody></table></div>' +
          '<div class="form-hint">接收地址：<code>POST /api/public/developable-customers</code>；' +
          '同一批次重复推送不会重复入库。</div>',
        foot: '<button class="btn" id="mCancel">关闭</button>'
      });
    }).catch(fail);
  }

  /* ---------- drawer ---------- */
  function openDrawer(id) {
    var c = find(id);
    if (!c) return;
    var d = document.getElementById('drawer');
    d.innerHTML = '<div class="drawer-head"><div class="drawer-title"><h3>' + esc(c.company) + '</h3>' +
      '<span class="drawer-src">' + sourceTag(c.source) + '</span></div>' +
      '<button class="close-x" id="drawerClose">×</button></div>' +
      '<div class="drawer-body"><dl class="kv">' +
      custInfoHtml(c) +
      '</dl>' +
      (c.archiveStatus === 'pending'
        ? '<div class="drawer-ops"><span class="fmeta amber">该客户尚未在孚盟建档，请到孚盟建客户档案；建档后系统自动补全信息。</span></div>'
        : '<div class="drawer-ops"><span class="fmeta">该客户已在商机跟进中，请在「商机跟进」查看与推进。</span></div>') +
      '</div>';
    d.classList.add('on');
    document.getElementById('mask').classList.add('on');
    document.getElementById('drawerClose').onclick = closeDrawer;
  }
  function closeDrawer() {
    document.getElementById('drawer').classList.remove('on');
    document.getElementById('mask').classList.remove('on');
  }

  /* ---------- modal / toast ---------- */
  function openSheet(opt) {
    var root = document.getElementById('modalRoot');
    root.classList.add('on');
    root.innerHTML = '<div class="modal-mask" id="mMask"><div class="modal' + (opt.wide ? ' wide' : '') + '">' +
      '<div class="modal-head"><div><h3>' + opt.title + '</h3>' + (opt.sub ? '<p>' + opt.sub + '</p>' : '') + '</div>' +
      '<button class="close-x" id="mClose">×</button></div>' +
      '<div class="modal-body" id="mBody">' + (opt.body || '') + '</div>' +
      (opt.foot === null ? '' : '<div class="modal-foot" id="mFoot">' + (opt.foot || '') + '</div>') +
      '</div></div>';
    var m = root.querySelector('.modal');
    m.body = root.querySelector('#mBody');
    m.foot = root.querySelector('#mFoot');
    m.err = function (msg) {
      var el = m.body.querySelector('#mErr');
      if (el) { el.textContent = msg || ''; el.classList.toggle('on', !!msg); }
      else if (msg) toast(msg);
    };
    root.querySelector('#mClose').onclick = closeSheet;
    root.querySelector('#mMask').onclick = function (e) { if (e.target.id === 'mMask') closeSheet(); };
    var cancel = m.foot ? m.foot.querySelector('#mCancel') : null;
    if (cancel) cancel.onclick = closeSheet;
    return m;
  }
  function closeSheet() {
    var root = document.getElementById('modalRoot');
    root.innerHTML = '';
    root.classList.remove('on');
  }

  /* ---------- 管理员四维 AI 沟通质量分析（当前阶段对应流程，不打分） ---------- */
  function qualityHtml(d) {
    if (!d.available) {
      return '<div class="q-empty">' + esc(d.reason || '该流程暂无可分析内容') + '</div>';
    }
    var icons = { professional: '🎯', friendly: '🤝', timely: '⏱️', feedback: '💬' };
    var dims = (d.dimensions || []).map(function (x) {
      var ev = (x.evidence || []).map(function (q) {
        return '<div class="q-quote"><em>' + esc((q.who || '') + ' ' + (q.time || '')) + '</em>' +
          esc(q.quote || '') + '</div>';
      }).join('');
      var tips = (x.suggestions || []).map(function (s) { return '<li>' + esc(s) + '</li>'; }).join('');
      return '<div class="q-dim"><div class="q-dim-head"><span class="q-ico">' + (icons[x.key] || '•') + '</span>' +
        '<h4>' + esc(x.name) + '</h4></div>' +
        '<p>' + esc(x.summary || '暂无观察结论') + '</p>' +
        (ev ? '<div class="q-label">原文证据</div>' + ev : '') +
        (tips ? '<div class="q-label">改进建议</div><ul class="q-tips">' + tips + '</ul>' : '') +
        '</div>';
    }).join('');
    var pri = (d.priority || []).map(function (p) { return '<li>' + esc(p) + '</li>'; }).join('');
    return '<div class="q-meta">分析流程：<b>' + esc(d.flowLabel || '') + '</b>' +
      ' · 客户：<b>' + esc(d.company || '') + '</b>' +
      ' · 负责人：<b>' + esc(d.owner || '—') + '</b>' +
      (d.from ? ' · 范围 <b>' + esc(d.from) + '</b> ~ <b>' + esc(d.to) + '</b>' : '') +
      ' · 消息 ' + ((d.scope && d.scope.messages) || 0) + ' 条' +
      ' · 客户邮件 ' + ((d.scope && d.scope.mails) || 0) + ' 封' +
      (d.generatedAt ? ' · 生成时间：<b>' + esc(d.generatedAt) + '</b>' : '') +
      (d.cached ? ' <span class="q-cache">缓存</span>' : '') + '</div>' +
      (d.note ? '<div class="q-note-line">' + esc(d.note) + '</div>' : '') + dims +
      '<div class="q-summary"><h4>综合结论</h4><p>' + esc(d.conclusion || '暂无综合结论') + '</p></div>' +
      (pri ? '<div class="q-priority"><h4>优先改进项</h4><ol>' + pri + '</ol></div>' : '');
  }

  async function loadQuality(oid, m, refresh) {
    var panel = m.body.querySelector('#qPanel');
    panel.innerHTML = '<div class="q-loading">' + (refresh ? '重新分析中…' : 'AI 分析中，请稍候…') + '</div>';
    try {
      var d = await window.KULON_API.request('/api/opportunities/' + oid +
        '/quality-analysis' + (refresh ? '?refresh=1' : ''));
      panel.innerHTML = qualityHtml(d);
    } catch (e) {
      panel.innerHTML = '<div class="q-error">' + esc((e && e.message) || '分析失败') + '</div>';
    }
  }

  function openQuality(oid) {
    var m = openSheet({
      title: 'AI 沟通质量分析 <span class="q-badge">仅管理员可见</span>',
      sub: '按商机当前所处阶段对应的流程分析（报价方案 / PI制作 / 客户付款） · 不打分，仅作管理参考',
      wide: true,
      body: '<div class="q-panel" id="qPanel"><div class="q-loading">AI 分析中，请稍候…</div></div>',
      foot: '<span class="q-note">24 小时内复用结果 · 仅供参考，不作为考核唯一依据</span>' +
        '<span style="flex:1"></span><button class="btn" id="mCancel">关闭</button>' +
        '<button class="btn primary" id="qReload">重新分析</button>'
    });
    m.foot.querySelector('#qReload').onclick = function () {
      var btn = this;
      btn.disabled = true;
      btn.textContent = '分析中…';
      loadQuality(oid, m, true).then(function () {
        btn.disabled = false;
        btn.textContent = '重新分析';
      });
    };
    loadQuality(oid, m, false);
  }
  function toast(msg) {
    var el = document.getElementById('toast');
    el.textContent = msg;
    el.classList.add('on');
    clearTimeout(el._t);
    el._t = setTimeout(function () { el.classList.remove('on'); }, 2400);
  }
  function confirmSheet(title, html, okText, cb) {
    var m = openSheet({
      title: title,
      body: '<div class="note-box">' + html + '</div>',
      foot: '<button class="btn" id="mCancel">取消</button><button class="btn primary" id="okBtn">' + (okText || '确认') + '</button>'
    });
    m.foot.querySelector('#okBtn').onclick = function () {
      var result = cb();
      closeSheet();
      if (result && result.then) result.then(function () { render(); }).catch(function () {});
      else render();
    };
  }

  function formRow(label, inner) {
    return '<div class="form-row"><label>' + label + '</label>' + inner + '</div>';
  }
  function input(name, val, placeholder) {
    return '<input name="' + name + '" value="' + esc(val || '') + '" placeholder="' + esc(placeholder || '') + '">';
  }

  /* ---------- AI 分析 ---------- */
  function aiResultHtml(r, actionText, confirmNote) {
    return '<div class="ai-result-card">' +
      '<div class="ai-score-row">' +
      '<div class="ai-score"><b>' + r.match + '</b><span>行业匹配度</span></div>' +
      '<div class="ai-rating"><span class="rating-badge ' + r.rating + '">' + r.rating + '</span><em>客户评级</em></div>' +
      '<div class="ai-verdict">' + esc(r.ratingText) + '</div>' +
      '</div>' +
      '<div class="ai-metrics">' +
      '<div><span>行业匹配</span><b>' + r.ind + '%</b></div>' +
      '<div><span>采购能力</span><b>' + r.scale + '</b></div>' +
      '<div><span>客户质量</span><b>' + r.quality + '</b></div>' +
      '</div>' +
      '<div class="ai-panel"><div class="ai-title">AI 分析说明 <span class="tag green">AI</span></div>' +
      r.lines.map(function (l) { return '<div class="ai-line">' + l + '</div>'; }).join('') + '</div>' +
      '<div class="ai-confirm"><b>是否确认' + actionText + '？</b>' +
      '<p>' + (confirmNote || '确认后，行业匹配度与客户评级将写入「商机信息」，并开始成交周期计时。') + '</p></div>' +
      '</div>';
  }

  function aiLoadingHtml(tip) {
    return '<div class="ai-analyzing"><div class="ai-spinner"></div>' +
      '<b>AI 正在分析客户质量与行业匹配度…</b>' +
      '<div class="ai-steps"><span>读取客户档案</span><span>匹配行业与产品线</span><span>评估采购能力</span><span>生成评级建议</span></div>' +
      '<div class="form-hint">' + (tip || '') + '</div></div>';
  }

  /* ---------- 转入商机 ---------- */
  var LIFE_REASONS = [
    '新客户首次询盘，需在短期内确认需求范围',
    '项目预算已确认，给予充足报价周期',
    '客户采购周期较长，按年度框架跟进',
    '客户确认试单，需快速完成 PI 与付款',
    '其他（在商机说明中说明）'
  ];

  function actTransfer(id) {
    var c = find(id);
    if (!c || (c.status !== 'customer' && c.status !== 'unassigned')) {
      toast('该客户当前不可转入商机');
      return;
    }
    var formBody = formRow('成交周期 <em>*</em>', '<select id="tTier">' + tiers.map(function (t) {
      return '<option value="' + t + '"' + (t === 7 ? ' selected' : '') + '>' + t + ' 天</option>';
    }).join('') + '</select>') +
      formRow('选择该成交周期原因 <em>*</em>', '<select id="tLifeReason">' + LIFE_REASONS.map(function (r) {
        return '<option>' + r + '</option>';
      }).join('') + '</select>') +
      formRow('商机说明 <em>*</em>', '<textarea id="tReason" placeholder="例如：客户已回复邮件，确认 500 台明纬电源采购需求"></textarea>') +
      formRow('转入商机阶段 <em>*</em>', '<select id="tStage">' + stages.map(function (s) {
        return '<option value="' + s + '">' + s + '</option>';
      }).join('') + '</select>') +
      '<div class="form-hint">填写完成后点击「AI 分析」：系统按目标行业、产品线、企业类型、应用场景评分并给出客户评级，分析完成后需二次确认才会正式转入商机。</div>' +
      '<div class="form-error" id="mErr"></div>';

    var m = openSheet({
      title: '转入商机',
      sub: esc(c.company) + ' · ' + esc(c.country),
      body: formBody,
      foot: '<button class="btn" id="mCancel">取消</button><button class="btn primary" id="aiBtn">AI 分析并生成评估</button>',
      wide: true
    });

    var cfg = null;
    function renderForm() {
      m.body.innerHTML = formBody;
      m.foot.innerHTML = '<button class="btn" id="mCancel">取消</button><button class="btn primary" id="aiBtn">AI 分析并生成评估</button>';
      m.foot.querySelector('#mCancel').onclick = closeSheet;
      m.foot.querySelector('#aiBtn').onclick = runAi;
      if (cfg) {
        m.body.querySelector('#tTier').value = String(cfg.tier);
        m.body.querySelector('#tLifeReason').value = cfg.lifeReason;
        m.body.querySelector('#tReason').value = cfg.reason;
        m.body.querySelector('#tStage').value = cfg.stage;
      }
    }

    async function runAi() {
      var tier = Number(m.body.querySelector('#tTier').value);
      var lifeReason = m.body.querySelector('#tLifeReason').value;
      var reason = m.body.querySelector('#tReason').value.trim();
      var stage = m.body.querySelector('#tStage').value;
      if (!reason) { m.err('请填写商机说明'); return; }
      cfg = { tier: tier, lifeReason: lifeReason, reason: reason, stage: stage };
      m.foot.innerHTML = '';
      m.body.innerHTML = aiLoadingHtml('评估结果仅用于辅助判断，确认前可返回修改。');
      var r;
      try {
        r = await window.KULON_API.analyze({ customerId: c.id });
      } catch (err) {
        fail(err);
        renderForm();
        return;
      }
      m.body.innerHTML = aiResultHtml(r, '将该客户转入商机',
        '确认后，行业匹配度与商机评级将写入「商机信息」，并开始成交周期计时。');
      m.foot.innerHTML = '<button class="btn" id="backEdit">返回修改</button>' +
        '<button class="btn primary" id="confirmBtn">确认转入商机</button>';
      m.foot.querySelector('#backEdit').onclick = renderForm;
      m.foot.querySelector('#confirmBtn').onclick = async function () {
        var btn = m.foot.querySelector('#confirmBtn');
        btn.disabled = true;
        btn.textContent = '正在转入…';
        try {
          await window.KULON_API.request('/api/customers/' + c.id + '/transfer', {
            method: 'POST',
            body: {
              tier: cfg.tier,
              lifecycleReason: cfg.lifeReason,
              oppNote: cfg.reason,
              stage: cfg.stage,
              match: r.match,
              rating: r.rating,
              confirm: true
            }
          });
          closeSheet();
          await reload();
          render();
          toast('已转入商机：' + cfg.stage + ' · AI 评级 ' + r.rating);
        } catch (err) {
          btn.disabled = false;
          btn.textContent = '确认转入商机';
          fail(err);
        }
      };
    }

    m.foot.querySelector('#aiBtn').onclick = runAi;
    if (c.status === 'customer' && c.oppNote) {
      m.body.querySelector('#tReason').value = c.oppNote;
    }
  }

  /* ---------- 新建商机 ---------- */
  function actCreateOpp() {
    var eligible = active().filter(function (c) {
      return c.ownerId === state.userId && c.status === 'customer';
    });
    var options = eligible.map(function (c) {
      return '<option value="' + c.id + '">' + esc(c.company) + ' · ' + esc(c.contact) + '</option>';
    }).join('');
    if (eligible.length) options += '<option value="__manual__">＋ 手动添加新客户</option>';

    var body = '<div class="form-row"><label>客户来源 <em>*</em></label>' +
      (eligible.length
        ? '<select id="oppCustomer">' + options + '</select>'
        : '<input type="hidden" id="oppCustomer" value="__manual__"><div class="form-hint" style="margin-top:0">客户管理中暂无可创建商机的客户，请手动添加。</div>') +
      '</div>' +
      '<div id="manualFields"><div class="form-grid">' +
      '<div class="form-row"><label>公司名称 <em>*</em></label><input id="fCompany" placeholder="客户公司名称"></div>' +
      '<div class="form-row"><label>国家</label><input id="fCountry" placeholder="如：德国"></div>' +
      '<div class="form-row"><label>行业</label><input id="fIndustry" placeholder="如：工业自动化 · 低压成套"></div>' +
      '<div class="form-row"><label>联系人</label><input id="fContact" placeholder="联系人姓名"></div>' +
      '<div class="form-row"><label>邮箱</label><input id="fEmail" placeholder="name@company.com"></div>' +
      '<div class="form-row"><label>公司官网</label><input id="fWebsite" placeholder="https://www.example.com"></div>' +
      '</div><div class="form-row"><label>客户来源</label><select id="fSource"><option>AI获客</option><option>孚盟</option></select></div></div>' +
      '<div class="form-row"><label>初始阶段 <em>*</em></label><select id="cStage">' + stages.map(function (s) {
        return '<option value="' + s + '">' + s + '</option>';
      }).join('') + '</select></div>' +
      '<div class="form-row"><label>成交周期 <em>*</em></label><select id="cTier">' + tiers.map(function (t) {
        return '<option value="' + t + '"' + (t === 7 ? ' selected' : '') + '>' + t + ' 天</option>';
      }).join('') + '</select></div>' +
      '<div class="form-row"><label>商机说明 <em>*</em></label>' +
      '<textarea id="cNote" placeholder="请一并写清楚两件事：① 该客户转入商机的原因（采购需求、产品型号、数量、交期等）；② 选择该成交周期天数的原因"></textarea></div>' +
      '<div class="form-hint">新建商机与「转入商机」流程一致：AI 分析客户质量、行业匹配度与评级后，需二次确认才会创建。</div>' +
      '<div class="form-error" id="mErr"></div>';

    var m = openSheet({
      title: '新建商机',
      sub: '商机代表客户已有真实采购需求',
      body: body,
      foot: '<button class="btn" id="mCancel">取消</button><button class="btn primary" id="aiBtn">AI 分析并生成评估</button>',
      wide: true
    });

    var sel = m.body.querySelector('#oppCustomer');
    var mf = m.body.querySelector('#manualFields');
    function syncManual() {
      mf.style.display = !sel || sel.value === '__manual__' ? 'block' : 'none';
    }
    if (sel) sel.onchange = syncManual;
    syncManual();

    var cfg = null;
    m.foot.querySelector('#mCancel').onclick = closeSheet;
    m.foot.querySelector('#aiBtn').onclick = runAi;

    async function runAi() {
      var cid = sel ? sel.value : '__manual__';
      var payload, company, country, industry, contact, email, website, source;
      if (cid === '__manual__') {
        company = (m.body.querySelector('#fCompany').value || '').trim();
        country = (m.body.querySelector('#fCountry').value || '').trim();
        industry = (m.body.querySelector('#fIndustry').value || '').trim() || '工业自动化 · 低压成套';
        contact = (m.body.querySelector('#fContact').value || '').trim();
        email = (m.body.querySelector('#fEmail').value || '').trim();
        website = (m.body.querySelector('#fWebsite').value || '').trim();
        source = m.body.querySelector('#fSource').value;
        if (!company) { m.err('请填写公司名称'); return; }
        payload = {
          company: company, country: country, industry: industry, contact: contact,
          email: email, website: website, source: source
        };
      } else {
        var c0 = find(cid);
        if (!c0) { m.err('客户不存在'); return; }
        company = c0.company; country = c0.country; industry = c0.industry;
        contact = c0.contact; email = c0.email; website = c0.website; source = c0.source;
        payload = { customerId: Number(cid) };
      }
      var stage = m.body.querySelector('#cStage').value;
      var tier = Number(m.body.querySelector('#cTier').value);
      var note = (m.body.querySelector('#cNote').value || '').trim();
      if (!note) { m.err('请填写商机说明'); return; }
      cfg = {
        cid: cid, company: company, country: country, industry: industry, contact: contact,
        email: email, website: website, source: source, stage: stage, tier: tier, note: note
      };
      m.foot.innerHTML = '';
      m.body.innerHTML = aiLoadingHtml('新客户将在确认后同时写入客户管理与商机跟进。');
      var r;
      try {
        r = await window.KULON_API.analyze(payload);
      } catch (err) {
        fail(err);
        m.body.innerHTML = body;
        m.foot.innerHTML = '<button class="btn" id="mCancel">取消</button><button class="btn primary" id="aiBtn">AI 分析并生成评估</button>';
        m.foot.querySelector('#mCancel').onclick = closeSheet;
        m.foot.querySelector('#aiBtn').onclick = runAi;
        return;
      }
      m.body.innerHTML = aiResultHtml(r, '创建该商机',
        '确认后创建商机，行业匹配度与商机评级写入「商机信息」，并开始成交周期计时。');
      m.foot.innerHTML = '<button class="btn" id="backEdit">返回修改</button>' +
        '<button class="btn primary" id="confirmBtn">确认创建商机</button>';
      m.foot.querySelector('#backEdit').onclick = function () {
        m.body.innerHTML = body;
        m.foot.innerHTML = '<button class="btn" id="mCancel">取消</button><button class="btn primary" id="aiBtn">AI 分析并生成评估</button>';
        m.foot.querySelector('#mCancel').onclick = closeSheet;
        m.foot.querySelector('#aiBtn').onclick = runAi;
        var s2 = m.body.querySelector('#oppCustomer');
        var mf2 = m.body.querySelector('#manualFields');
        if (s2) s2.onchange = function () { mf2.style.display = s2.value === '__manual__' ? 'block' : 'none'; };
        if (mf2) mf2.style.display = !s2 || s2.value === '__manual__' ? 'block' : 'none';
      };
      m.foot.querySelector('#confirmBtn').onclick = function () { createOpp(cfg, r); };
    }
  }

  async function createOpp(cfg, r) {
    var btn = document.querySelector('#confirmBtn');
    if (btn) { btn.disabled = true; btn.textContent = '正在创建…'; }
    try {
      var created = await window.KULON_API.request('/api/opportunities', {
        method: 'POST',
        body: {
          customerId: cfg.cid === '__manual__' ? null : Number(cfg.cid),
          company: cfg.company,
          country: cfg.country,
          industry: cfg.industry,
          contact: cfg.contact,
          email: cfg.email,
          website: cfg.website,
          source: cfg.source,
          stage: cfg.stage,
          tier: cfg.tier || 7,
          lifecycleReason: cfg.note,
          oppNote: cfg.note,
          match: r.match,
          rating: r.rating,
          confirm: true
        }
      });
      closeSheet();
      await reload();
      render();
      toast('商机已创建：' + cfg.stage + ' · AI 评级 ' + r.rating);
    } catch (err) {
      if (btn) { btn.disabled = false; btn.textContent = '确认创建商机'; }
      fail(err);
    }
  }

  /* ---------- 商机监控 / 阶段推进 ---------- */
  async function addEvidence(files, c) {
    var arr = Array.prototype.slice.call(files).filter(function (f) { return /^image\//.test(f.type); });
    if (!arr.length) { toast('请选择图片文件'); return; }
    var added = 0;
    try {
      for (var i = 0; i < arr.length; i++) {
        await window.KULON_API.uploadEvidence(c.opportunityId, arr[i], c.stage);
        added++;
      }
      state.evOpen[c.stage] = true;
      await reload();
      render();
      toast('已上传 ' + added + ' 张证据，可进入下一阶段');
    } catch (err) {
      fail(err);
      if (added) { await reload(); render(); }
    }
  }

  function actStageCorrect(id) {
    var c = find(id);
    if (!c || !c.opportunityId) return;
    var stages = ['需求讨论', '报价方案', 'PI制作', '客户付款'];
    var opts = stages.map(function (s) {
      return '<option value="' + s + '"' + (s === c.stage ? ' selected' : '') + '>' + s + '</option>';
    }).join('');
    var m = openSheet({
      title: '修正商机阶段',
      sub: esc(c.company) + ' · 当前「' + esc(c.stage) + '」',
      body: '<div class="form-row"><label>修正为</label><select id="scStage">' + opts + '</select></div>' +
        '<div class="form-row"><label>修正原因 <em>*</em></label>' +
        '<textarea id="scReason" placeholder="AI 判定有误时，请说明真实阶段与依据"></textarea></div>' +
        '<div class="form-hint">修正后 AI 会从新阶段继续按聊天内容判定，不再回看修正前的历史消息。</div>' +
        '<div class="form-error" id="mErr"></div>',
      foot: '<button class="btn" id="mCancel">取消</button><button class="btn primary" id="scOk">确认修正</button>',
      wide: true
    });
    m.foot.querySelector('#scOk').onclick = async function () {
      var stage = m.body.querySelector('#scStage').value;
      var reason = (m.body.querySelector('#scReason').value || '').trim();
      if (!reason) { m.err('请填写修正原因'); return; }
      var btn = m.foot.querySelector('#scOk');
      btn.disabled = true;
      btn.textContent = '提交中…';
      try {
        await window.KULON_API.request('/api/opportunities/' + c.opportunityId + '/stage', {
          method: 'POST', body: { stage: stage, reason: reason }
        });
        closeSheet();
        await reload();
        render();
        toast('已修正为「' + stage + '」');
      } catch (err) {
        btn.disabled = false;
        btn.textContent = '确认修正';
        fail(err);
      }
    };
  }

  function actLifecycle(id) {
    var c = find(id);
    if (!c || !c.opportunityId) return;
    var opts = tiers.map(function (t) {
      return '<option value="' + t + '"' + (Number(c.tier) === t ? ' selected' : '') + '>' + t + ' 天</option>';
    }).join('');
    var m = openSheet({
      title: '修改成交周期',
      sub: esc(c.company) + ' · 最多可修改 4 次，已用 ' + Number(c.lifecycleChanges || 0) + ' 次',
      body: '<div class="form-row"><label>成交周期</label><select id="lcTier">' + opts + '</select></div>' +
        '<div class="form-row"><label>修改原因</label><input id="lcReason" placeholder="选填"></div>' +
        '<div class="form-error" id="mErr"></div>',
      foot: '<button class="btn" id="mCancel">取消</button><button class="btn primary" id="lcOk">保存</button>'
    });
    m.foot.querySelector('#lcOk').onclick = async function () {
      try {
        await window.KULON_API.request('/api/opportunities/' + c.opportunityId + '/lifecycle', {
          method: 'POST',
          body: { tier: Number(m.body.querySelector('#lcTier').value),
                  reason: (m.body.querySelector('#lcReason').value || '').trim() }
        });
        closeSheet();
        await reload();
        render();
        toast('成交周期已更新');
      } catch (err) { fail(err); }
    };
  }

  function actSetAmount(oid) {
    var c = null;
    store.customers.forEach(function (x) {
      if (String(x.opportunityId) === String(oid)) c = x;
    });
    var cur = c && Number(c.amount) > 0 ? c.amount : '';
    var m = openSheet({
      title: '填写商机金额',
      sub: c ? esc(c.company) : '',
      body: '<div class="form-row"><label>商机金额（RMB）</label>' +
        '<input id="amtInput" type="number" min="0" step="0.01" value="' + cur + '" placeholder="如 12000"></div>' +
        '<div class="form-hint">只有「客户付款」阶段才能填写商机金额；保存时会记录填写时间，战力榜按填写金额所在月份统计。</div>' +
        '<div class="form-error" id="mErr"></div>',
      foot: '<button class="btn" id="mCancel">取消</button><button class="btn primary" id="amtOk">保存</button>'
    });
    m.foot.querySelector('#amtOk').onclick = async function () {
      var val = Number(m.body.querySelector('#amtInput').value || 0);
      if (!(val >= 0)) { m.err('请输入正确的金额'); return; }
      try {
        await window.KULON_API.request('/api/opportunities/' + oid + '/amount', {
          method: 'POST', body: { amount: val }
        });
        closeSheet();
        await reload();
        render();
        toast(val > 0 ? '商机金额已保存' : '已清除商机金额');
      } catch (err) { fail(err); }
    };
  }

  function actWonEdit(oid) {
    var c = null;
    store.customers.forEach(function (x) {
      if (String(x.opportunityId) === String(oid)) c = x;
    });
    var cur = c && c.wonAt ? fmtFull(c.wonAt) : '';
    var m = openSheet({
      title: '修改成交时间',
      sub: c ? esc(c.company) : '',
      body: '<div class="form-row"><label>成交时间</label>' +
        '<input id="wonInput" type="date" value="' + cur + '"></div>' +
        '<div class="form-row"><label>修改原因</label>' +
        '<input id="wonReason" placeholder="选填，如：按客户实际付款日期修正"></div>' +
        '<div class="form-hint">成交时间不得晚于今天；保存后会写入操作留痕。</div>' +
        '<div class="form-error" id="mErr"></div>',
      foot: '<button class="btn" id="mCancel">取消</button><button class="btn primary" id="wonOk">保存</button>'
    });
    m.foot.querySelector('#wonOk').onclick = async function () {
      var val = (m.body.querySelector('#wonInput').value || '').trim();
      if (!val) { m.err('请选择成交时间'); return; }
      try {
        await window.KULON_API.request('/api/opportunities/' + oid + '/won-at', {
          method: 'POST',
          body: { wonAt: val, reason: (m.body.querySelector('#wonReason').value || '').trim() }
        });
        closeSheet();
        await reload();
        render();
        toast('成交时间已修改');
      } catch (err) { fail(err); }
    };
  }

  function actPayment(id) {
    var c = find(id);
    if (!c) return;
    var m = openSheet({
      title: '确认付款状态',
      sub: esc(c.company || '') + ' · 当前：' + esc(c.stage || '—'),
      body: '<div class="note-box">标记「已付款」后，系统会立即把商机推进到「客户付款」阶段，并记录成交时间；' +
        '已付款不可直接撤回，如确需退回请使用「修正阶段」。</div>' +
        '<div class="form-row"><label>付款状态</label><select id="paySel">' +
        '<option value="unpaid">未付款</option>' +
        '<option value="paid">已付款</option></select></div>' +
        '<div class="form-row"><label>说明</label><input id="payReason" placeholder="选填，如：客户已转账，水单已收到"></div>' +
        '<div class="form-error" id="mErr"></div>',
      foot: '<button class="btn" id="mCancel">取消</button><button class="btn primary" id="payOk">确认更新</button>'
    });
    m.foot.querySelector('#payOk').onclick = async function () {
      var paid = m.body.querySelector('#paySel').value === 'paid';
      var btn = m.foot.querySelector('#payOk');
      btn.disabled = true;
      try {
        await window.KULON_API.request('/api/opportunities/' + c.opportunityId + '/payment-status', {
          method: 'POST',
          body: { paid: paid, reason: (m.body.querySelector('#payReason').value || '').trim() }
        });
        closeSheet();
        await reload();
        render();
        toast(paid ? '已标记已付款，商机进入客户付款阶段' : '已标记未付款');
      } catch (err) { btn.disabled = false; fail(err); }
    };
  }

  function actAdvance(id) {
    var c = find(id);
    if (!c) return;
    // 客户付款=最终阶段，按钮用于登记孚盟订单；必须先于「已进入最终阶段」判断
    if (c.stage === '客户付款') { actOrderSheet(c); return; }
    if (c.status !== 'opp') return;
    var cur = c.stage, next = nextStage(cur);
    if (next === cur) { toast('已进入最终阶段'); return; }
    var m = openSheet({
      title: '进入下一阶段',
      sub: esc(c.company) + ' · ' + cur + ' &gt;&gt;&gt; ' + next,
      body: '<div class="form-row"><label>进入下一阶段的原因 <em>*</em></label>' +
        '<textarea id="advReason" placeholder="请填写本阶段完成情况与进入下一阶段的依据"></textarea></div>' +
        '<div class="form-hint">提交后将推进至「' + next + '」。本阶段上传的图片与说明会保留在商机监控中，形成可查审的操作留痕。</div>' +
        '<div class="form-error" id="mErr"></div>',
      foot: '<button class="btn" id="mCancel">取消</button><button class="btn primary" id="advOk">确认进入「' + next + '」</button>',
      wide: true
    });
    m.foot.querySelector('#advOk').onclick = async function () {
      var reason = (m.body.querySelector('#advReason').value || '').trim();
      if (!reason) { m.err('请填写进入下一阶段的原因'); return; }
      var btn = m.foot.querySelector('#advOk');
      btn.disabled = true;
      btn.textContent = '正在推进…';
      try {
        var res = await window.KULON_API.request('/api/opportunities/' + c.opportunityId + '/advance', {
          method: 'POST',
          body: { reason: reason }
        });
        closeSheet();
        await reload();
        render();
        toast('已进入「' + next + '」');
      } catch (err) {
        btn.disabled = false;
        btn.textContent = '确认进入「' + next + '」';
        fail(err);
      }
    };
  }

  /* ---------- 客户付款阶段：登记孚盟订单（孚盟下单） ---------- */
  function todayStr(offset) {
    var d = new Date();
    if (offset) d.setDate(d.getDate() + offset);
    return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' +
      String(d.getDate()).padStart(2, '0');
  }

  function dictOptionHtml(rows, def) {
    if (!rows || !rows.length) return '<option value="">未收录</option>';
    return rows.map(function (r) {
      return '<option value="' + esc(r.code) + '"' + (String(r.code) === String(def) ? ' selected' : '') + '>' +
        esc(r.label || r.code) + '</option>';
    }).join('');
  }

  async function fetchFumeng(path) {
    try {
      return await window.KULON_API.request(path);
    } catch (err) {
      return [];
    }
  }

  async function actOrderSheet(c) {
    // 兜底：表单里任何一步异常都只提示，不再整层闪退
    try {
      await actOrderSheetInner(c);
    } catch (err) {
      fail(err);
    }
  }

  async function actOrderSheetInner(c) {
    var m = openSheet({
      title: '登记孚盟订单',
      sub: esc(c.company) + ' · 客户付款阶段 · 登记孚盟订单',
      wide: true,
      body: '<div class="fempty">正在加载孚盟商品与字段字典…</div>',
      foot: '<button class="btn" id="mCancel">取消</button>' +
        '<button class="btn primary" id="advOk" disabled>确认登记订单</button>'
    });

    // 表单所需数据全部并行获取：字典/汇率/客户/商品都走本地缓存接口
    var dictP = Promise.all([
      fetchFumeng('/api/fumeng/dict?kind=tradeMode'),
      fetchFumeng('/api/fumeng/dict?kind=transMode'),
      fetchFumeng('/api/fumeng/dict?kind=payTerms'),
      fetchFumeng('/api/fumeng/dict?kind=cur'),
      fetchFumeng('/api/fumeng/dict?kind=brand'),
      fetchFumeng('/api/fumeng/dict?kind=country')
    ]);
    var ratesP = fetchFumeng('/api/fumeng/rates');
    var custP = c.externalId
      ? fetchFumeng('/api/fumeng/customer?custId=' + encodeURIComponent(c.externalId))
      : Promise.resolve({});
    var prodP = fetchFumeng('/api/fumeng/products?limit=30');

    var dict = await dictP;
    var rates = await ratesP;
    if (!rates || Array.isArray(rates)) rates = {};
    if (dict[5] && dict[5].length) {
      dict[5] = dict[5].slice().sort(function (a, b) {
        return String(a.label).localeCompare(String(b.label), 'zh');
      });
    }
    var custProfile = await custP;
    if (Array.isArray(custProfile)) custProfile = {};
    var countryDefault = custProfile.countryId || '';
    if (!countryDefault && c.country) {
      var countryHit = (dict[5] || []).filter(function (x) { return x.label === c.country; })[0];
      if (countryHit) countryDefault = countryHit.code;
    }
    var products = await prodP;
    if (!products || !products.length) {
      m.body.innerHTML = '<div class="fempty">本地还没有孚盟商品数据，请管理员在「用户与权限」点「同步孚盟业务员ID」后再试，或先同步商品档案。</div>';
      return;
    }
    var byCode = {};
    products.forEach(function (p) { byCode[p.spuCode] = p; });

    m.body.innerHTML =
      '<div class="form-row"><label>进入下一阶段的原因 <em>*</em></label>' +
      '<textarea id="advReason" placeholder="请填写本阶段完成情况与进入下一阶段的依据（客户已付款等）"></textarea></div>' +
      '<div class="order-form"><h4>客户信息（孚盟下单必填）</h4>' +
      '<div class="of-grid">' +
      '<div class="form-row"><label>客户名称 <em>*</em></label>' +
        '<div class="oi-pick"><input id="ofCustName" value="' +
          esc(custProfile.custName || c.company || '') + '" placeholder="输入客户名称，从孚盟客户档案中选择">' +
        '<div class="oi-drop" id="custDrop" style="display:none"></div></div></div>' +
      '<div class="form-row"><label>客户代码 <em>*</em></label><input id="ofCustCode" value="' +
        esc(custProfile.custCode || '') + '" placeholder="选择客户后自动带出"></div>' +
      '<div class="form-row"><label>国家 <em>*</em></label><select id="ofCountry">' +
        '<option value="">请选择国家</option>' + dictOptionHtml(dict[5], countryDefault) + '</select></div>' +
      '</div></div>' +
      '<div class="order-form"><h4>孚盟订单信息</h4>' +
      '<div class="of-grid">' +
      '<div class="form-row"><label>客户 PO</label><input id="ofPo" placeholder="客户回传的 PO 号，建议填"></div>' +
      '<div class="form-row"><label>合同日期 <em>*</em></label><input id="ofDate" type="date" value="' + todayStr() + '"></div>' +
      '<div class="form-row"><label>约定交货期</label><input id="ofDelivery" type="date" value="' + todayStr(30) + '"></div>' +
      '<div class="form-row"><label>交易条款</label><select id="ofTrade">' + dictOptionHtml(dict[0], '1') + '</select></div>' +
      '<div class="form-row"><label>结算币种</label><select id="ofCur">' + dictOptionHtml(dict[3], 'USD') + '</select></div>' +
      '<div class="form-row"><label>运输方式</label><select id="ofTrans">' + dictOptionHtml(dict[1], '1') + '</select></div>' +
      '<div class="form-row"><label>收款约定</label><select id="ofPay">' + dictOptionHtml(dict[2], '10661') + '</select></div>' +
      '<div class="form-row"><label>美元汇率</label><input id="ofUsd" type="number" step="0.0001" value="' +
        (rates.usdExRate || 1) + '"></div>' +
      '<div class="form-row"><label>本币汇率</label><input id="ofCny" type="number" step="0.0001" value="' +
        (rates.cnyExRate || 6.6) + '"></div>' +
      '<div class="form-row"><label>起运港</label><input id="ofStart" placeholder="如 CHINA MAIN PORT（可留空）"></div>' +
      '<div class="form-row"><label>目的港</label><input id="ofArrive" placeholder="客户目的港（可留空）"></div>' +
      '</div>' +
      '<div class="form-row"><label>客户特殊要求</label><textarea id="ofRemarks" placeholder="唛头、包装、单据要求等"></textarea></div>' +
      '<div class="oi-head"><h4>商品明细</h4><button class="btn sm" id="oiAdd">＋ 添加一行</button></div>' +
      '<div class="oi-list" id="oiList"></div>' +
      '<div class="oi-total">合计金额：<b id="ofTotal">0.00</b></div>' +
      '</div>' +
      '<div class="form-hint">提交后由系统调用孚盟「新增销售订单」接口，下单成功后商机自动完成客户付款并赢单。</div>' +
      '<div class="form-error" id="mErr"></div>';

    var brandOptions = (dict[4] || []).map(function (b) {
      return '<option value="' + esc(b.code) + '">' + esc(b.label) + '</option>';
    }).join('') || '<option value="1">明纬</option>';

    /* ---------- 客户名称搜索（孚盟客户档案） ---------- */
    var pickedCustId = custProfile.custId || c.externalId || '';
    var custInput = m.body.querySelector('#ofCustName');
    var custDrop = m.body.querySelector('#custDrop');
    var custTimer = null;
    function renderCustDrop(list) {
      custDrop.innerHTML = '<div class="oi-drop-head">显示前 ' + list.length + ' 条 · 输入关键字搜索全部孚盟客户</div>' +
        list.map(function (x) {
          return '<div class="oi-drop-it" data-cid="' + esc(x.custId) + '"><b>' + esc(x.custName) + '</b>' +
            '<span>' + esc(x.custCode || '') + '</span><em>' + esc(x.countryName || '') + '</em></div>';
        }).join('');
      custDrop._list = list;
      custDrop.style.display = '';
    }
    function searchCust(kw) {
      window.KULON_API.request('/api/fumeng/customers/search?size=30&kw=' + encodeURIComponent(kw || ''))
        .then(function (list) { renderCustDrop(list || []); }).catch(function () {});
    }
    custInput.addEventListener('focus', function () { searchCust(''); });
    custInput.addEventListener('input', function (e) {
      clearTimeout(custTimer);
      var q = e.target.value.trim();
      custTimer = setTimeout(function () { searchCust(q); }, 250);
    });
    custInput.addEventListener('blur', function () {
      setTimeout(function () { custDrop.style.display = 'none'; }, 180);
    });
    custDrop.addEventListener('click', function (e) {
      var it = e.target.closest ? e.target.closest('.oi-drop-it') : null;
      if (!it) return;
      var cid = it.getAttribute('data-cid');
      var pick = (custDrop._list || []).filter(function (x) { return x.custId === cid; })[0];
      if (!pick) return;
      pickedCustId = pick.custId;
      custInput.value = pick.custName;
      m.body.querySelector('#ofCustCode').value = pick.custCode || '';
      if (pick.countryId) m.body.querySelector('#ofCountry').value = String(pick.countryId);
      custDrop.style.display = 'none';
    });

    var activeDrop = null;
    function hideDrop() {
      if (activeDrop) {
        activeDrop.panel.style.display = 'none';
        activeDrop = null;
      }
    }
    function dropHtml(data) {
      var html = '<div class="oi-drop-head">共 ' + data.total + ' 条商品，点选后自动带出参数</div>';
      html += (data.items || []).map(function (p, idx) {
        return '<div class="oi-drop-it" data-i="' + idx + '"><b>' + esc(p.spuCode) + '</b>' +
          '<span>' + esc(p.spuName) + '</span><em>' + esc(p.hsCode || '') + '</em></div>';
      }).join('');
      return html;
    }
    function openSearch(row, q, offset) {
      var panel = row.querySelector('.oi-drop');
      window.KULON_API.request('/api/fumeng/products/search?limit=50&offset=' + (offset || 0) +
        '&q=' + encodeURIComponent(q || ''))
        .then(function (data) {
          (data.items || []).forEach(function (p) { byCode[p.spuCode] = p; });
          if (!offset) {
            panel.innerHTML = dropHtml(data);
            panel._items = (data.items || []).slice();
          } else {
            var more = panel.querySelector('.oi-drop-more');
            if (more) more.remove();
            var div = document.createElement('div');
            div.innerHTML = (data.items || []).map(function (p, idx) {
              return '<div class="oi-drop-it" data-i="' + (panel._items.length + idx) + '"><b>' +
                esc(p.spuCode) + '</b><span>' + esc(p.spuName) + '</span><em>' +
                esc(p.hsCode || '') + '</em></div>';
            }).join('');
            panel.appendChild(div);
            panel._items = panel._items.concat(data.items || []);
          }
          panel._total = data.total || 0;
          panel._offset = (offset || 0) + (data.items || []).length;
          if (panel._offset < panel._total) {
            var moreBtn = document.createElement('div');
            moreBtn.className = 'oi-drop-more';
            moreBtn.textContent = '加载更多…';
            panel.appendChild(moreBtn);
          }
          panel.style.display = '';
          activeDrop = { row: row, panel: panel };
        }).catch(function () {});
    }

    var listEl = m.body.querySelector('#oiList');
    function num(el, dft) {
      var v = Number(el.value);
      return isNaN(v) ? (dft || 0) : v;
    }
    function rowCalc(row) {
      var qty = num(row.querySelector('.oi-qty'));
      var priceEl = row.querySelector('.oi-price');
      // 数量决定后续字段是否有值：填了数量才从商品档案带出销售单价
      if (qty > 0 && !priceEl.value && row._p && row._p.salePrice) {
        priceEl.value = row._p.salePrice;
      }
      var price = num(priceEl);
      var ugw = num(row.querySelector('.oi-ugw'));
      var uvol = num(row.querySelector('.oi-uvol'));
      var uqty = num(row.querySelector('.oi-uqty'));
      var boxqEl = row.querySelector('.oi-boxq');
      var boxAuto = uqty > 0 && qty > 0 ? Math.ceil(qty / uqty) : 0;
      if (qty > 0 && !boxqEl.value) boxqEl.value = boxAuto;
      var box = Number(boxqEl.value || 0) || boxAuto;
      var base = box || qty;
      var gw = ugw * base;
      var vol = uvol * base;
      var gwpEl = row.querySelector('.oi-gwp');
      var vpEl = row.querySelector('.oi-vp');
      if (!gwpEl.value && uqty > 0) gwpEl.value = (ugw / uqty).toFixed(3);
      if (!vpEl.value && uqty > 0) vpEl.value = (uvol / uqty).toFixed(6);
      var hasQty = qty > 0;
      row.querySelector('.oi-amt').textContent = hasQty ? (qty * price).toFixed(2) : '—';
      row.querySelector('.oi-gw').textContent = hasQty ? gw.toFixed(2) : '—';
      row.querySelector('.oi-vol').textContent = hasQty ? vol.toFixed(3) : '—';
      return { qty: qty, price: price, gw: gw, vol: vol, box: box };
    }
    function recalc() {
      var total = 0;
      Array.prototype.forEach.call(listEl.querySelectorAll('.oi-row'), function (row) {
        var r = rowCalc(row);
        total += r.qty * r.price;
      });
      m.body.querySelector('#ofTotal').textContent = total.toFixed(2);
    }
    function setProduct(row, p) {
      row._p = p;
      row.querySelector('.oi-ugw').value = p.unitGW || '';
      row.querySelector('.oi-uvol').value = p.unitVol || '';
      row.querySelector('.oi-uqty').value = p.unitQty || '';
      row.querySelector('.oi-gwp').value = p.grossPer || '';
      row.querySelector('.oi-vp').value = p.volumePer || '';
      row.querySelector('.oi-name').textContent = p.productName || p.spuName || '—';
      row.querySelector('.oi-spec').textContent = p.spec || p.spuName || '—';
      row.querySelector('.oi-unit').textContent = p.unitName || '个(pc)';
      row.querySelector('.oi-hs').textContent = p.hsCode || '—';
      var note = row.querySelector('.oi-note');
      if (note) {
        note.textContent = (!p.unitGW && !p.unitVol && !p.unitQty)
          ? '孚盟商品档案未维护箱规/重量，可手工填写，或回商品档案补充' : '';
      }
      row.querySelector('.oi-detail').style.display = '';
      recalc();
    }
    function addRow() {
      var row = document.createElement('div');
      row.className = 'oi-row';
      row.innerHTML =
        '<div class="oi-main">' +
          '<div class="oi-pick">' +
            '<input class="oi-prod" placeholder="点击选择商品，或输入编号 / 型号 / 英文名搜索">' +
            '<div class="oi-drop" style="display:none"></div>' +
          '</div>' +
          '<input class="oi-qty" type="number" min="0" step="1" placeholder="数量">' +
          '<input class="oi-price" type="number" min="0" step="0.01" placeholder="销售单价">' +
          '<span class="oi-amt">0.00</span>' +
          '<button class="link-btn danger oi-del" type="button">删除</button>' +
        '</div>' +
        '<div class="oi-detail" style="display:none">' +
          '<div class="oi-chips">' +
            '<span>产品名称 <b class="oi-name">—</b></span>' +
            '<span>型号 <b class="oi-spec">—</b></span>' +
            '<span>单位 <b class="oi-unit">—</b></span>' +
            '<span>HS Code <b class="oi-hs">—</b></span>' +
            '<span>品牌 <select class="oi-brand">' + brandOptions + '</select></span>' +
            '<span class="oi-note"></span>' +
          '</div>' +
          '<div class="oi-nums">' +
            '<label>单箱毛重<input class="oi-ugw" type="number" step="0.01"></label>' +
            '<label>单箱体积<input class="oi-uvol" type="number" step="0.001"></label>' +
            '<label>单箱数量<input class="oi-uqty" type="number" step="1"></label>' +
            '<label>单个毛重<input class="oi-gwp" type="number" step="0.001"></label>' +
            '<label>单个体积<input class="oi-vp" type="number" step="0.000001"></label>' +
            '<span class="oi-out">毛重 <b class="oi-gw">—</b></span>' +
            '<span class="oi-out">体积 <b class="oi-vol">—</b></span>' +
            '<label>箱数<input class="oi-boxq" type="number" step="1" min="0"></label>' +
          '</div>' +
        '</div>';
      listEl.appendChild(row);
      var prodInput = row.querySelector('.oi-prod');
      var dropPanel = row.querySelector('.oi-drop');
      var searchTimer = null;
      var picked = '';
      prodInput.addEventListener('focus', function () {
        if (prodInput.value && prodInput.value === picked) return;
        openSearch(row, prodInput.value.split('·')[0].trim(), 0);
      });
      prodInput.addEventListener('input', function (e) {
        clearTimeout(searchTimer);
        var q = e.target.value.split('·')[0].trim();
        searchTimer = setTimeout(function () { openSearch(row, q, 0); }, 250);
      });
      prodInput.addEventListener('blur', function () {
        setTimeout(hideDrop, 180);
      });
      dropPanel.addEventListener('click', function (e) {
        var more = e.target.closest ? e.target.closest('.oi-drop-more') : null;
        if (more) {
          openSearch(row, prodInput.value.split('·')[0].trim(), dropPanel._offset || 50);
          return;
        }
        var item = e.target.closest ? e.target.closest('.oi-drop-it') : null;
        if (!item) return;
        var p = (dropPanel._items || [])[Number(item.getAttribute('data-i'))];
        if (!p) return;
        prodInput.value = p.spuCode + ' · ' + p.spuName;
        picked = prodInput.value;
        setProduct(row, p);
        hideDrop();
      });
      prodInput.addEventListener('change', function (e) {
        var code = e.target.value.split('·')[0].trim();
        var p = byCode[code];
        if (p) {
          e.target.value = p.spuCode + ' · ' + p.spuName;
          picked = e.target.value;
          setProduct(row, p);
        }
        recalc();
      });
      row.querySelector('.oi-qty').addEventListener('input', function () {
        row.querySelector('.oi-boxq').value = '';
        recalc();
      });
      row.querySelector('.oi-boxq').addEventListener('input', recalc);
      row.querySelector('.oi-price').addEventListener('input', recalc);
      ['.oi-ugw', '.oi-uvol', '.oi-uqty'].forEach(function (sel) {
        row.querySelector(sel).addEventListener('input', function () {
          // 箱规变了，单个毛重/单个体积自动重算
          row.querySelector('.oi-gwp').value = '';
          row.querySelector('.oi-vp').value = '';
          recalc();
        });
      });
      row.querySelector('.oi-gwp').addEventListener('input', recalc);
      row.querySelector('.oi-vp').addEventListener('input', recalc);
      row.querySelector('.oi-del').onclick = function () {
        if (listEl.children.length > 1) row.remove(); else toast('至少保留一行商品');
        recalc();
      };
      recalc();
    }
    m.body.querySelector('#oiAdd').onclick = addRow;
    addRow();

    var okBtn = m.foot.querySelector('#advOk');
    okBtn.disabled = false;
    okBtn.onclick = async function () {
      var reason = (m.body.querySelector('#advReason').value || '').trim();
      if (!reason) { m.err('请填写登记订单的原因'); return; }
      var orderDate = m.body.querySelector('#ofDate').value;
      if (!orderDate) { m.err('请填写合同日期'); return; }
      var custName = (m.body.querySelector('#ofCustName').value || '').trim();
      var custCode = (m.body.querySelector('#ofCustCode').value || '').trim();
      var countryId = m.body.querySelector('#ofCountry').value;
      if (!custName) { m.err('请填写客户名称'); return; }
      if (!custCode) { m.err('请填写客户代码（孚盟客户档案里的客户编号，如 LT250220001）'); return; }
      if (!countryId) { m.err('请选择国家'); return; }

      var items = [];
      var rows = Array.prototype.slice.call(listEl.querySelectorAll('.oi-row'));
      for (var i = 0; i < rows.length; i++) {
        var code = (rows[i].querySelector('.oi-prod').value || '').split('·')[0].trim();
        var p = byCode[code];
        if (!p) { m.err('第 ' + (i + 1) + ' 行商品未匹配到商品档案，请从下拉中选择'); return; }
        var qty = Number(rows[i].querySelector('.oi-qty').value || 0);
        var price = Number(rows[i].querySelector('.oi-price').value || 0);
        if (!qty || qty <= 0) { m.err('第 ' + (i + 1) + ' 行数量必须大于 0'); return; }
        var numv = function (sel) {
          var v = Number(rows[i].querySelector(sel).value);
          return isNaN(v) ? 0 : v;
        };
        items.push({
          spuId: p.spuId, spuCode: p.spuCode, spuName: p.spuName,
          spuSpec: p.spec || p.spuName || '', unit: p.unit || '17',
          brandId: rows[i].querySelector('.oi-brand').value || '1',
          unitGW: numv('.oi-ugw'), unitVol: numv('.oi-uvol'), unitQty: numv('.oi-uqty'),
          grossPer: numv('.oi-gwp'), volumePer: numv('.oi-vp'), boxQty: numv('.oi-boxq'),
          saleQty: qty, salePrice: price, remarks: ''
        });
      }
      if (!items.length) { m.err('请至少填写一行商品'); return; }
      var total = items.reduce(function (a, it) { return a + it.saleQty * it.salePrice; }, 0);
      if (total <= 0) { m.err('订单金额为 0，请检查单价'); return; }

      okBtn.disabled = true;
      okBtn.textContent = '正在提交孚盟…';
      try {
        var res = await window.KULON_API.request('/api/opportunities/' + c.opportunityId + '/order', {
          method: 'POST',
          body: {
            reason: reason,
            bill: {
              billTitle: c.company + ' ' + todayStr(),
              custId: pickedCustId,
              custName: custName,
              custCode: custCode,
              countryid: countryId,
              custOrderCode: (m.body.querySelector('#ofPo').value || '').trim(),
              orderDate: orderDate,
              deliveryDate: m.body.querySelector('#ofDelivery').value,
              tradeMode: m.body.querySelector('#ofTrade').value,
              cur: m.body.querySelector('#ofCur').value,
              transMode: m.body.querySelector('#ofTrans').value,
              payTerms: m.body.querySelector('#ofPay').value,
              startPort: (m.body.querySelector('#ofStart').value || '').trim(),
              arrivePort: (m.body.querySelector('#ofArrive').value || '').trim(),
              usdExRate: m.body.querySelector('#ofUsd').value,
              cnyExRate: m.body.querySelector('#ofCny').value,
              remarks: (m.body.querySelector('#ofRemarks').value || '').trim()
            },
            items: items
          }
        });
        closeSheet();
        state.mails = {};
        state.order = {};
        state.history = {};
        await reload();
        state.monitorView = 'history';
        render();
        var created = find(state.detail);
        if (created) {
          loadOrder(created);
          loadHistory(created);
        }
        toast('孚盟订单已创建：' + ((res.order && res.order.billCode) || '成功'));
      } catch (err) {
        okBtn.disabled = false;
        okBtn.textContent = '确认登记订单';
        m.err((err && err.message) || '下单失败');
      }
    };
  }

  /* ---------- 其它动作 ---------- */
  function actDispatch(id, ids) {
    var list = ids && ids.length ? ids.map(find).filter(Boolean) : [find(id)].filter(Boolean);
    if (!list.length) return;
    var members = users.filter(function (u) { return u.role === 'member' && u.status === 'active'; });
    var opts = members.map(function (u) {
      return '<option value="' + esc(u.username || u.account) + '">' + esc(u.name) + '（' + esc(u.account) + '）</option>';
    }).join('') || '<option value="">当前没有可派发的组员</option>';
    var m = openSheet({
      title: list.length > 1 ? '批量派发客户' : '派发客户',
      sub: list.length > 1 ? '已选 ' + list.length + ' 个客户' : esc(list[0].company),
      body: formRow('选择业务员 <em>*</em>', '<select id="dOwner">' + opts + '</select>') +
        '<div class="form-hint">派发后客户从组长界面移除，进入该业务员的「客户管理」；客户不会自动进入商机跟进。</div>',
      foot: '<button class="btn" id="mCancel">取消</button><button class="btn primary" id="dOk">确认派发</button>'
    });
    m.foot.querySelector('#dOk').onclick = async function () {
      var owner = m.body.querySelector('#dOwner').value;
      if (!owner) { m.err('请选择业务员'); return; }
      var btn = m.foot.querySelector('#dOk');
      btn.disabled = true;
      try {
        if (list.length > 1) {
          await window.KULON_API.request('/api/customers/batch-dispatch', {
            method: 'POST',
            body: { ids: list.map(function (c) { return Number(c.id); }), ownerUsername: owner }
          });
        } else {
          await window.KULON_API.request('/api/customers/' + list[0].id + '/dispatch', {
            method: 'POST',
            body: { ownerUsername: owner }
          });
        }
        closeSheet();
        await reload();
        render();
        var ownerUser = users.filter(function (x) { return (x.account || x.username) === owner; })[0];
        toast('已派发 ' + list.length + ' 个客户给 ' + (ownerUser ? ownerUser.name : owner));
      } catch (err) {
        btn.disabled = false;
        fail(err);
      }
    };
  }

  function actNewCustomer() {
    var regionOpts = ['<option value="">未分区</option>'].concat(REGIONS.map(function (r) {
      return '<option value="' + r + '">' + r + '</option>';
    })).join('');
    var m = openSheet({
      title: '新增客户',
      sub: '手动录入的客户归属当前业务员，邮箱必填；创建时间由系统自动生成',
      body: '<div class="form-row"><label>公司名称 <em>*</em></label><input id="ncCompany" placeholder="如：ABC Trading Co."></div>' +
        '<div class="form-row"><label>国家</label><input id="ncCountry" placeholder="如：美国"></div>' +
        '<div class="form-row"><label>行业</label><input id="ncIndustry" placeholder="如：食品加工"></div>' +
        '<div class="form-row"><label>区域</label><select id="ncArea">' + regionOpts + '</select></div>' +
        '<div class="form-row"><label>联系人</label><input id="ncContact" placeholder="如：张三"></div>' +
        '<div class="form-row"><label>邮箱 <em>*</em></label><input id="ncEmail" placeholder="如：contact@company.com"></div>' +
        '<div class="form-row"><label>公司官网</label><input id="ncWebsite" placeholder="如：https://company.com"></div>' +
        '<div class="form-row"><label>联系方式</label><input id="ncPhone" placeholder="如：+1 234 567 8900"></div>' +
        '<div class="form-error" id="mErr"></div>',
      foot: '<button class="btn" id="mCancel">取消</button><button class="btn primary" id="ncOk">创建</button>'
    });
    m.foot.querySelector('#mCancel').onclick = closeSheet;
    m.foot.querySelector('#ncOk').onclick = async function () {
      var body = {
        company: (m.body.querySelector('#ncCompany').value || '').trim(),
        country: (m.body.querySelector('#ncCountry').value || '').trim(),
        industry: (m.body.querySelector('#ncIndustry').value || '').trim(),
        area: (m.body.querySelector('#ncArea').value || '').trim(),
        contact: (m.body.querySelector('#ncContact').value || '').trim(),
        email: (m.body.querySelector('#ncEmail').value || '').trim(),
        website: (m.body.querySelector('#ncWebsite').value || '').trim(),
        phone: (m.body.querySelector('#ncPhone').value || '').trim()
      };
      if (!body.company) { m.err('公司名称不能为空'); return; }
      if (!body.email) { m.err('邮箱为必填项'); return; }
      var btn = m.foot.querySelector('#ncOk');
      btn.disabled = true; btn.textContent = '创建中…';
      try {
        await window.KULON_API.request('/api/customers', { method: 'POST', body: body });
        closeSheet();
        await reload(); render();
        toast('已新增客户：' + body.company);
      } catch (err) {
        btn.disabled = false; btn.textContent = '创建';
        fail(err, m);
      }
    };
  }

  function actFetchFulmeng() {
    var m = openSheet({
      title: '获取客户',
      sub: '从可开发客户池按本组区域领取，领取后进入本组待分配池',
      body: '<div class="ai-analyzing"><div class="ai-spinner"></div><b>正在读取客户池区域余量…</b></div>',
      foot: '<button class="btn" id="mCancel">取消</button>',
      wide: true
    });
    window.KULON_API.request('/api/fulmeng/overview').then(function (ov) {
      if (!ov.regions || !ov.regions.length) {
        m.body.innerHTML = '<div class="note-box">本组尚未配置区域，请管理员在「用户与权限」为组长和组员配置区域。</div>';
        return;
      }
      var rows = ov.regions.map(function (r, i) {
        var empty = !r.available;
        return '<tr><td><b>' + esc(r.region) + '</b></td>' +
          '<td>' + (empty ? '<span class="tag gray">暂无客户</span>' : '<b>' + r.available + '</b> 条') + '</td>' +
          '<td><input id="fm' + i + '" type="number" min="0" max="' + r.available + '" value="' +
          (empty ? 0 : Math.min(ov.defaultPerRegion, r.available)) + '"' + (empty ? ' disabled' : '') +
          ' style="width:90px"></td></tr>';
      }).join('');
      m.body.innerHTML =
        '<div class="table-wrap mini"><table><thead><tr><th>区域</th><th>可领取余量</th><th>本次数量</th></tr></thead><tbody>' +
        rows + '</tbody></table></div>' +
        '<div class="form-hint">默认每个区域 ' + ov.defaultPerRegion + ' 条，可按余量调整；余量为 0 的区域不可领取。' +
        '系统会按邮箱、企业名称、公司官网做全库去重，重复的客户自动跳过并补足数量。</div>' +
        '<div class="form-row"><label>本次合计</label><b id="fmTotal">0</b></div>' +
        '<div class="form-error" id="mErr"></div>';
      function total() {
        var n = 0;
        ov.regions.forEach(function (r, i) {
          var el = m.body.querySelector('#fm' + i);
          n += el ? (Number(el.value) || 0) : 0;
        });
        var t = m.body.querySelector('#fmTotal');
        if (t) t.textContent = n;
        return n;
      }
      ov.regions.forEach(function (r, i) {
        var el = m.body.querySelector('#fm' + i);
        if (el) el.oninput = total;
      });
      total();
      m.foot.innerHTML = '<button class="btn" id="mCancel">取消</button>' +
        '<button class="btn primary" id="fmOk">确认领取</button>';
      m.foot.querySelector('#mCancel').onclick = closeSheet;
      m.foot.querySelector('#fmOk').onclick = async function () {
        var counts = {};
        ov.regions.forEach(function (r, i) {
          var el = m.body.querySelector('#fm' + i);
          var n = el ? Math.max(0, Number(el.value) || 0) : 0;
          if (n > 0) counts[r.region] = n;
        });
        if (!Object.keys(counts).length) { m.err('请至少为一个区域设置领取数量'); return; }
        var btn = m.foot.querySelector('#fmOk');
        btn.disabled = true;
        btn.textContent = '正在领取…';
        try {
          var res = await window.KULON_API.request('/api/fulmeng/fetch', {
            method: 'POST', body: { counts: counts }
          });
          closeSheet();
          await reload();
          render();
          var left = (res.stock || []).map(function (s) { return s.region + ' 剩 ' + s.available; }).join(' / ');
          var short = (res.detail || []).filter(function (d) { return d.shortfall > 0; })
            .map(function (d) { return d.region + ' 缺 ' + d.shortfall; }).join('，');
          toast('已领取 ' + res.claimed + ' 条' + (short ? '；库存不足：' + short : '') +
            (left ? '；' + left : ''));
        } catch (err) {
          btn.disabled = false;
          btn.textContent = '确认领取';
          m.err(err.message);
        }
      };
    }).catch(function (err) {
      m.body.innerHTML = '<div class="note-box">' + esc(err.message) + '</div>';
    });
  }

  function actEdit(id) {
    var c = find(id);
    if (!c) return;
    var body = '<div class="form-grid">' +
      '<div class="form-row"><label>公司名称</label><input id="eCompany" value="' + esc(c.company) + '"></div>' +
      '<div class="form-row"><label>客户编号</label><input id="eCustCode" value="' + esc(c.custCode || '') + '"></div>' +
      '<div class="form-row"><label>国家</label><input id="eCountry" value="' + esc(c.country) + '"></div>' +
      '<div class="form-row"><label>联系人</label><input id="eContact" value="' + esc(c.contact) + '"></div>' +
      '<div class="form-row"><label>邮箱</label><input id="eEmail" value="' + esc(c.email) + '"></div>' +
      '<div class="form-row"><label>WhatsApp</label><input id="eWhatsapp" value="' + esc(c.whatsapp || '') + '"></div>' +
      '<div class="form-row"><label>公司官网</label><input id="eWebsite" value="' + esc(siteOf(c)) + '"></div>' +
      '<div class="form-row"><label>行业</label><input id="eIndustry" value="' + esc(c.industry) + '"></div>' +
      '<div class="form-row"><label>电话</label><input id="ePhone" value="' + esc(c.phone) + '"></div>' +
      '<div class="form-row"><label>地址</label><input id="eAddr" value="' + esc(c.custAddr || '') + '"></div>' +
      '</div><div class="form-error" id="mErr"></div>';
    var m = openSheet({
      title: '编辑客户', sub: esc(c.company), body: body,
      foot: '<button class="btn" id="mCancel">取消</button><button class="btn primary" id="eOk">保存</button>'
    });
    m.foot.querySelector('#eOk').onclick = async function () {
      function v(id) { return (m.body.querySelector('#' + id).value || '').trim(); }
      if (!v('eCompany')) { m.err('公司名称不能为空'); return; }
      var btn = m.foot.querySelector('#eOk');
      btn.disabled = true;
      try {
        await window.KULON_API.request('/api/customers/' + c.id, {
          method: 'PUT',
          body: {
            company: v('eCompany'), country: v('eCountry'), contact: v('eContact'),
            email: v('eEmail'), website: v('eWebsite'), industry: v('eIndustry'),
            phone: v('ePhone'), whatsapp: v('eWhatsapp'), custCode: v('eCustCode'),
            custAddr: v('eAddr')
          }
        });
        closeSheet();
        await reload();
        render();
        toast('客户信息已更新');
      } catch (err) {
        btn.disabled = false;
        fail(err);
      }
    };
  }

  function actDelete(id) {
    var c = find(id);
    if (!c) return;
    confirmSheet('删除客户', '确认删除「' + esc(c.company) + '」？删除后接口重新同步前不再显示。', '确认删除', async function () {
      try {
        await window.KULON_API.request('/api/customers/' + c.id, { method: 'DELETE' });
        await reload();
        render();
        toast('已删除');
      } catch (err) { fail(err); }
    });
  }

  function actToPool(id) {
    var c = find(id);
    if (!c) return;
    var reasons = [
      '无采购需求但可持续开发',
      '无采购需求且不再持续开发',
      '伪采购需求但可持续开发',
      '伪采购需求且不再持续开发',
      '其他'
    ];
    var m = openSheet({
      title: '转入丢单池', sub: esc(c.company),
      body: formRow('转入丢单池原因 <em>*</em>', '<select id="pReason">' + reasons.map(function (r) {
        return '<option>' + r + '</option>';
      }).join('') + '</select>') +
        '<div class="form-row" id="pOtherRow" style="display:none"><label>具体原因 <em>*</em></label><input id="pOther" placeholder="请填写具体原因"></div>' +
        '<div class="form-hint">转入后商机离开阶段看板，可在丢单池重新激活或删除。</div><div class="form-error" id="mErr"></div>',
      foot: '<button class="btn" id="mCancel">取消</button><button class="btn primary" id="pOk">确认转入丢单池</button>'
    });
    var sel = m.body.querySelector('#pReason');
    sel.onchange = function () {
      m.body.querySelector('#pOtherRow').style.display = sel.value === '其他' ? 'block' : 'none';
    };
    m.foot.querySelector('#pOk').onclick = async function () {
      var reason = sel.value;
      if (reason === '其他') {
        var other = (m.body.querySelector('#pOther').value || '').trim();
        if (!other) { m.err('请填写具体原因'); return; }
        reason = '其他：' + other;
      }
      var btn = m.foot.querySelector('#pOk');
      btn.disabled = true;
      try {
        await window.KULON_API.request('/api/opportunities/' + c.opportunityId + '/pool', {
          method: 'POST',
          body: { reason: reason }
        });
        closeSheet();
        await reload();
        state.detail = null;
        render();
        toast('已转入丢单池');
      } catch (err) {
        btn.disabled = false;
        fail(err);
      }
    };
  }

  function actReopen(id) {
    var c = find(id);
    if (!c) return;
    var m = openSheet({
      title: '重新激活商机',
      sub: esc(c.company),
      body: formRow('选择阶段 <em>*</em>', '<select id="rpStage">' + stages.map(function (s) {
          return '<option value="' + s + '">' + s + '</option>';
        }).join('') + '</select>') +
        formRow('成交周期', '<select id="rpTier">' + tiers.map(function (t) {
          return '<option value="' + t + '">' + t + ' 天</option>';
        }).join('') + '</select>') +
        formRow('商机说明 <em>*</em>', '<textarea id="rpNote" placeholder="AI 正在根据邮件与聊天生成商机说明…"></textarea>') +
        '<div class="form-hint">商机说明由 AI 生成，可自行修改；重新激活后从所选阶段重新开始。</div>' +
        '<div class="form-error" id="mErr"></div>',
      foot: '<button class="btn" id="mCancel">取消</button><button class="btn primary" id="rpOk">确认重新激活</button>'
    });
    window.KULON_API.request('/api/opportunities/' + c.opportunityId + '/ai-note')
      .then(function (d) {
        var ta = m.body.querySelector('#rpNote');
        if (ta && d && d.note) ta.value = d.note;
      }).catch(function () {
        var ta = m.body.querySelector('#rpNote');
        if (ta && !ta.value) ta.placeholder = 'AI 生成失败，请手动填写商机说明';
      });
    m.foot.querySelector('#mCancel').onclick = closeSheet;
    m.foot.querySelector('#rpOk').onclick = async function () {
      var stage = m.body.querySelector('#rpStage').value;
      var tier = Number(m.body.querySelector('#rpTier').value);
      var note = (m.body.querySelector('#rpNote').value || '').trim();
      if (!note) { m.err('请填写商机说明'); return; }
      try {
        await window.KULON_API.request('/api/opportunities/' + c.opportunityId + '/reopen', {
          method: 'POST',
          body: { tier: tier, lifecycleReason: '重新激活', stage: stage, oppNote: note }
        });
        closeSheet();
        await reload();
        state.tab = 'main';
        state.detail = null;
        render();
        toast('已重新激活，进入「' + stage + '」');
      } catch (err) { m.err(err.message); }
    };
  }

  function actCloseAlert(id) {
    var c = find(id);
    if (!c) return;
    window.KULON_API.request('/api/opportunities/' + c.opportunityId + '/alert-close', { method: 'POST' })
      .then(function () { return reload(); })
      .then(function () { render(); toast('已关闭本次逾期提示'); })
      .catch(fail);
  }

  function actEvidenceNote(eid) {
    var ev = null;
    store.customers.forEach(function (c) {
      (c.evidence || []).forEach(function (e) { if (String(e.id) === String(eid)) ev = e; });
    });
    if (!ev) { toast('证据不存在'); return; }
    var m = openSheet({
      title: '商机说明',
      sub: esc(ev.name),
      body: formRow('说明内容', '<textarea id="evNote" placeholder="说明这张图片的内容，例如：客户确认的报价单截图 / 会议纪要 / 付款凭证等">' +
        esc(ev.note || '') + '</textarea>') +
        '<div class="form-hint">说明会展示在该图片下方，便于组长查看与查审。</div>' +
        '<div class="form-error" id="mErr"></div>',
      foot: '<button class="btn" id="mCancel">取消</button><button class="btn primary" id="evNoteOk">保存</button>'
    });
    m.foot.querySelector('#mCancel').onclick = closeSheet;
    m.foot.querySelector('#evNoteOk').onclick = async function () {
      var note = (m.body.querySelector('#evNote').value || '').trim();
      var btn = m.foot.querySelector('#evNoteOk');
      btn.disabled = true; btn.textContent = '保存中…';
      try {
        await window.KULON_API.request('/api/evidence/' + eid + '/note', {
          method: 'PUT', body: { note: note }
        });
        closeSheet();
        await reload();
        render();
        toast('已保存商机说明');
      } catch (err) {
        btn.disabled = false; btn.textContent = '保存';
        m.err(err.message);
      }
    };
  }

  function actDeleteOpp(id) {
    var c = find(id);
    if (!c) return;
    confirmSheet('删除商机', '确认删除「' + esc(c.company) + '」的商机？删除后商机从商机跟进移除，客户仍保留在客户管理中。', '确认删除', async function () {
      try {
        await window.KULON_API.request('/api/opportunities/' + c.opportunityId, { method: 'DELETE' });
        await reload();
        if (String(state.detail) === String(c.id)) state.detail = null;
        render();
        toast('商机已删除，客户仍在客户管理中');
      } catch (err) { fail(err); }
    });
  }

  function openEvidence(id) {
    var ev = null;
    store.customers.forEach(function (c) {
      (c.evidence || []).forEach(function (e) { if (String(e.id) === String(id)) ev = { e: e, c: c }; });
    });
    if (!ev) return;
    openSheet({
      title: ev.e.name,
      sub: esc(ev.c.company) + ' · ' + esc(ev.e.stage) + ' · ' + fmtTime(ev.e.at),
      body: '<img class="ev-preview" src="' + ev.e.dataUrl + '" alt="' + esc(ev.e.name) + '">',
      foot: '<button class="btn" id="mCancel">关闭</button>'
    });
  }

  /* ---------- bindings ---------- */
  function bindView() {
    var view = document.getElementById('view');

    view.onclick = function (e) {
      var sp = e.target.closest('[data-stage-back]');
      if (sp) { state.stageView = null; render(); return; }
      var back = e.target.closest('[data-back]');
      if (back) { state.detail = null; render(); return; }

      // 合并模式：点卡片＝勾选/取消勾选，不进入详情
      if (state.mergeMode && !e.target.closest('[data-act^="merge-"]')) {
        var mcard = e.target.closest('[data-opp]');
        if (mcard) {
          var moid = mcard.getAttribute('data-opp');
          var mdata = active().filter(function (x) { return String(x.opportunityId) === String(moid); })[0];
          if (moid && mdata && mdata.status !== 'pool') {
            var mi = state.mergeSel.indexOf(String(moid));
            if (mi >= 0) state.mergeSel.splice(mi, 1);
            else state.mergeSel.push(String(moid));
            render();
          }
          return;
        }
      }

      var act = e.target.closest('[data-act]');
      if (act) {
        e.stopPropagation();
        var id = act.getAttribute('data-id');
        var a = act.getAttribute('data-act');
        if (a === 'dispatch') actDispatch(id);
        else if (a === 'edit') actEdit(id);
        else if (a === 'delete') actDelete(id);
        else if (a === 'delete-opp') actDeleteOpp(id);
        else if (a === 'transfer') actTransfer(id);
        else if (a === 'create-opp') actCreateOpp();
        else if (a === 'rank-refresh') loadRanking(true);
        else if (a === 'rank-back') {
          state.rankReturn = false;
          state.member = '';
          state.teamView = 'rank';
          if (state.ranking && !state.ranking.loading && !state.ranking.error) render();
          else loadRanking();
        }
        else if (a === 'fetch-fulmeng') actFetchFulmeng();
        else if (a === 'new-customer') actNewCustomer();
        else if (a === 'edit-pool') actEditPool(Number(id));
        else if (a === 'pool-reload') loadAdminPool().then(render);
        else if (a === 'pool-prev') loadAdminPool(undefined, undefined, state.poolPage - 1).then(render);
        else if (a === 'pool-next') loadAdminPool(undefined, undefined, state.poolPage + 1).then(render);
        else if (a === 'advance') actAdvance(id);
        else if (a === 'stage-correct') actStageCorrect(id);
        else if (a === 'set-amount') actSetAmount(id);
        else if (a === 'won-edit') actWonEdit(id);
        else if (a === 'merge-mode') {
          state.mergeMode = !state.mergeMode;
          state.mergeSel = [];
          state.detail = null;
          render();
        }
        else if (a === 'merge-cancel') { state.mergeMode = false; state.mergeSel = []; render(); }
        else if (a === 'merge-go') openMergeConfirm();
        else if (a === 'merge-undo') actMergeUndo(id, act.getAttribute('data-oid'));
        else if (a === 'payment') actPayment(id);
        else if (a === 'bug-open') openBugSheet();
        else if (a === 'bug-reload') loadBugs();
        else if (a === 'bug-status') {
          var card = act.closest('.bug-card');
          var replyEl = card ? card.querySelector('.bug-reply') : null;
          window.KULON_API.request('/api/bugs/' + id + '/status', {
            method: 'POST',
            body: { status: act.getAttribute('data-status'), reply: replyEl ? replyEl.value : '' }
          }).then(loadBugs).catch(fail);
        }
        else if (a === 'lifecycle') actLifecycle(id);
        else if (a === 'reopen') actReopen(id);
        else if (a === 'close-alert') actCloseAlert(id);
        else if (a === 'to-pool') actToPool(id);
        else if (a === 'release') actDeleteOpp(id);
        else if (a === 'delete-pool') actDeleteOpp(id);
        else if (a === 'edit-user') actEditUser(id);
        else if (a === 'select-user') { state.adminSelected = Number(id); applyUserSelection(); }
        else if (a === 'select-staff') { state.adminStaffSelected = id; render(); }
        else if (a === 'new-staff') actNewStaff();
        else if (a === 'edit-staff') actEditStaff();
        else if (a === 'edit-selected') actSelectedUser();
        else if (a === 'toggle-selected') actToggleSelected();
        else if (a === 'delete-selected') actDeleteSelected();
        else if (a === 'edit-team') actEditTeam(id);
        else if (a === 'reset-lifecycle') {
          confirmSheet('刷新全部成交周期',
            '将把所有「进行中」商机的成交周期重置为第 1 天、周期 3 天。已赢单/丢单的商机不受影响。确认执行？',
            '确认刷新', async function () {
              try {
                var d = await window.KULON_API.request('/api/admin/automation/opportunities/reset-lifecycle', { method: 'POST' });
                await reload();
                render();
                toast('已刷新 ' + (d.count || 0) + ' 个商机的成交周期');
              } catch (err) { fail(err); }
            });
        }
        else if (a === 'dept-manage') actDepartments();
        else if (a === 'new-user') actNewUser();
        else if (a === 'new-team') actNewTeam();
        else if (a === 'sync-customers') actPushStatus();
        else if (a === 'sync-fumeng-users') actSyncFumengUsers();
        else if (a === 'monitor-view') {
          var nextView = act.getAttribute('data-view');
          state.monitorView = nextView;
          var mc = find(state.detail);
          render();
          if (mc && nextView === 'mail' && !state.mails[String(mc.opportunityId)]) loadMails(mc);
          if (mc && nextView === 'wa' && !state.wa[String(mc.opportunityId)]) loadWa(mc);
          if (mc && nextView === 'history') {
            if (!state.order[String(mc.opportunityId)]) loadOrder(mc);
            if (!state.history[String(mc.opportunityId)]) loadHistory(mc);
          }
        }
        else if (a === 'latest-toggle') { state.orderOpen = !(state.orderOpen !== false); render(); }
        else if (a === 'actions-refresh') { var ac = find(state.detail); if (ac) loadActions(ac); }
        else if (a === 'history-refresh') { var hc = find(state.detail); if (hc) loadHistory(hc); }
        else if (a === 'mail-toggle') {
          state.mailOpen[id] = !(state.mailOpen[id] !== undefined ? state.mailOpen[id] : true);
          render();
        }
        else if (a === 'order-refresh') { var oc = find(state.detail); if (oc) loadOrder(oc, true); }
        else if (a === 'wa-refresh') { var wc = find(state.detail); if (wc) loadWa(wc, true); }
        else if (a === 'auto-login') {
          act.disabled = true;
          window.KULON_API.request('/api/admin/automation/mail/login', {
            method: 'POST', body: {}
          }).then(function (d) {
            toast((d && d.message) || '已打开登录窗口');
            setTimeout(loadAutomation, 3000);
          }).catch(fail);
        }
        else if (a === 'auto-toggle') {
          var key = act.getAttribute('data-key');
          var on = !!act.checked;
          act.disabled = true;
          window.KULON_API.request('/api/admin/automation/' + encodeURIComponent(key) + '/toggle', {
            method: 'POST', body: { enabled: on }
          }).then(function () {
            toast(on ? '已启用' : '已暂停');
            loadAutomation();
          }).catch(fail);
        }
        else if (a === 'auto-run') {
          var key2 = act.getAttribute('data-key');
          act.disabled = true;
          window.KULON_API.request('/api/admin/automation/' + encodeURIComponent(key2) + '/run', {
            method: 'POST', body: {}
          }).then(function (d) {
            toast((d && d.message) || '已开始运行');
            setTimeout(loadAutomation, 1500);
          }).catch(fail);
        }
        else if (a === 'config-save') {
          var inputs = document.querySelectorAll('[data-cfg]');
          var body = {};
          Array.prototype.forEach.call(inputs, function (inp) {
            var parts = inp.getAttribute('data-cfg').split('.');
            var section = parts[0], key = parts[1];
            if (!body[section]) body[section] = {};
            body[section][key] = parseInt(inp.value, 10) || 0;
          });
          act.disabled = true;
          window.KULON_API.request('/api/admin/automation/config', {
            method: 'POST', body: body
          }).then(function () {
            toast('参数已保存');
            loadAutomation();
          }).catch(fail);
        }
        else if (a === 'toggle-pending') { render(); }
        else if (a === 'push-status') actPushStatus();
        return;
      }

      var evt = e.target.closest('[data-ev-toggle]');
      if (evt) {
        var st = evt.getAttribute('data-ev-toggle');
        state.evOpen[st] = state.evOpen[st] === false;
        render();
        return;
      }
      var evo = e.target.closest('[data-ev-open]');
      if (evo) { openEvidence(evo.getAttribute('data-ev-open')); return; }
      var evn = e.target.closest('[data-ev-note]');
      if (evn) { actEvidenceNote(evn.getAttribute('data-ev-note')); return; }

      var rs = e.target.closest('[data-ranksort]');
      if (rs) { state.rankSort = rs.getAttribute('data-ranksort'); render(); return; }
      var ru = e.target.closest('[data-rank-user]');
      if (ru) {
        // 点「商机总数」→ 按账号跳到该业务员的个人商机（账号可复用，取当前账号对应的用户）
        var acc = ru.getAttribute('data-rank-user');
        var ruUser = users.filter(function (x) { return x.account === acc || x.username === acc; })[0];
        state.page = 'team';
        state.teamView = 'team';
        state.member = ruUser ? ruUser.id : '';
        state.teamGroup = '';
        state.teamStatus = '';
        state.stageView = null;
        state.tab = 'main';
        state.detail = null;
        state.rankReturn = true;
        render();
        return;
      }
      var tv = e.target.closest('[data-teamview]');
      if (tv) {
        state.teamView = tv.getAttribute('data-teamview');
        state.stageView = null;
        if (state.teamView === 'rank') { loadRanking(); return; }
        render();
        return;
      }
      var fw = e.target.closest('[data-follow]');
      if (fw) {
        state.followView = fw.getAttribute('data-follow');
        state.page = state.followView;
        state.stageView = null;
        state.tab = 'main';
        state.detail = null;
        render();
        return;
      }
      var stgo = e.target.closest('[data-open-stage]');
      if (stgo) {
        state.stageView = stgo.getAttribute('data-open-stage');
        state.tab = 'main';
        state.detail = null;
        render();
        return;
      }
      var tab = e.target.closest('[data-tab]');
      if (tab) { state.tab = tab.getAttribute('data-tab'); state.stageView = null; render(); return; }

      var qy = e.target.closest('[data-quality]');
      if (qy) {
        e.stopPropagation();
        openQuality(qy.getAttribute('data-quality'));
        return;
      }
      var op = e.target.closest('[data-open]');
      if (op) {
        var oid = op.getAttribute('data-open');
        var ro = op.getAttribute('data-readonly') === '1';
        if (state.page === 'customers') { openDrawer(oid); return; }
        state.detail = oid;
        state.detailOpp = op.getAttribute('data-opp') || '';
        var opened = find(oid);
        state.detailReadonly = ro || state.page === 'team' || isAdmin() ||
          !!(opened && opened.isHistorical);
        state.evOpen = {};
        state.monitorView = 'wa';
        state.orderOpen = true;
        state.mailOpen = {};
        state.mails = {};
        state.merges = {};
        state.order = {};
        state.wa = {};
        state.history = {};
        if (opened && opened.stage === '客户付款') state.monitorView = 'history';
        render();
        if (opened && opened.opportunityId) {
          if (state.monitorView === 'history') {
            loadOrder(opened);
            loadHistory(opened);
          } else loadWa(opened);
          loadActions(opened);
          loadMerges(opened);
        }
      }
    };

    view.onchange = function (e) {
      if (e.target.id === 'unTime') { state.time = e.target.value; render(); }
      if (e.target.id === 'unSource') { state.source = e.target.value; render(); }
      if (e.target.id === 'unRegion') { state.region = e.target.value; render(); }
      if (e.target.id === 'unStatus') { state.statusFilter = e.target.value; render(); }
      if (e.target.id === 'unOwner') { state.adminOwner = e.target.value; render(); }
      if (e.target.id === 'periodFilter') { state.period = e.target.value; render(); }
      if (e.target.id === 'bugFilter') { state.bugFilter = e.target.value; render(); }
      if (e.target.id === 'rankMonth') { state.rankMonth = e.target.value; loadRanking(); return; }
      if (e.target.id === 'teamGroup') { state.teamGroup = e.target.value; state.member = ''; render(); }
      if (e.target.id === 'teamStatus') { state.teamStatus = e.target.value; render(); }
      if (e.target.id === 'poolRegion') {
        loadAdminPool(e.target.value, state.poolQ, 1).then(render);
      }
      if (e.target.id === 'teamMember') { state.member = e.target.value ? Number(e.target.value) : ''; state.stageView = null; render(); }
      if (e.target.id === 'evInput' && state.detail) {
        var c = find(state.detail);
        if (c) addEvidence(e.target.files, c);
      }
      if (e.target.classList.contains('row-check')) syncBatch();
      if (e.target.id === 'checkAll') {
        Array.prototype.forEach.call(document.querySelectorAll('.row-check'), function (cb) {
          cb.checked = e.target.checked;
        });
        syncBatch();
      }
    };

    view.oninput = function (e) {
      if (e.target.id === 'poolQ') {
        clearTimeout(state.poolTimer);
        state.poolTimer = setTimeout(function () {
          loadAdminPool(state.poolRegion, e.target.value, 1).then(render);
        }, 300);
        return;
      }
      if (e.target.id !== 'unSearch') return;
      state.q = e.target.value;
      render();
      var el = document.getElementById('unSearch');
      if (el) {
        el.focus();
        try { el.setSelectionRange(el.value.length, el.value.length); } catch (err) {}
      }
    };

    syncBatch();
    var bd = document.getElementById('batchDispatch');
    if (bd) bd.onclick = function () {
      var ids = selectedIds();
      if (ids.length) actDispatch(null, ids);
    };
    var bdel = document.getElementById('batchDelete');
    if (bdel) bdel.onclick = function () {
      var ids = selectedIds();
      if (!ids.length) return;
      confirmSheet('批量删除客户', '将删除已选 <b>' + ids.length + '</b> 个客户（软删除），确认继续？', '确认删除', async function () {
        try {
          for (var i = 0; i < ids.length; i++) {
            await window.KULON_API.request('/api/customers/' + ids[i], { method: 'DELETE' });
          }
          await reload();
          render();
          toast('已删除 ' + ids.length + ' 个客户');
        } catch (err) { fail(err); }
      });
    };
  }

  function selectedIds() {
    return Array.prototype.slice.call(document.querySelectorAll('.row-check'))
      .filter(function (cb) { return cb.checked; })
      .map(function (cb) { return cb.getAttribute('data-id'); });
  }
  function syncBatch() {
    var checks = Array.prototype.slice.call(document.querySelectorAll('.row-check'));
    var n = checks.filter(function (cb) { return cb.checked; }).length;
    var bd = document.getElementById('batchDispatch');
    var bdel = document.getElementById('batchDelete');
    if (bd) { bd.disabled = !n; bd.textContent = n ? '批量派发（' + n + '）' : '批量派发'; }
    if (bdel) bdel.disabled = !n;
    var cnt = document.getElementById('selCount');
    if (cnt) cnt.textContent = '已选 ' + n;
    var all = document.getElementById('checkAll');
    if (all) all.checked = checks.length > 0 && n === checks.length;
  }

  /* ---------- init ---------- */
  document.getElementById('mask').onclick = closeDrawer;
  var refreshBtn = document.getElementById('refreshBtn');
  if (refreshBtn) refreshBtn.onclick = function () {
    refreshBtn.disabled = true;
    reload().then(function () {
      refreshBtn.disabled = false;
      render();
      toast('数据已刷新');
    }).catch(function (err) {
      refreshBtn.disabled = false;
      fail(err);
    });
  };

  boot();
})();

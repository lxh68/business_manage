/* KULON 商机管理原型 - 核心逻辑 */
(function () {
  'use strict';

  var LS_KEY = 'kulon_opp_demo_v8';
  var users = window.KULON_USERS;
  var stages = window.KULON_STAGES;
  var tiers = window.KULON_TIERS;

  var state = {
    role: 'leader',
    userId: 'u1',
    page: 'team',
    scope: 'team',
    teamOpen: true,
    search: '',
    source: '',
    owner: '',
    stage: '',
    pool: 'all',
    oppFilter: ''
  };

  var store = load();

  function load() {
    try {
      var raw = localStorage.getItem(LS_KEY);
      if (raw) {
        var d = JSON.parse(raw);
        if (d && d.customers && d.customers.length) return d;
      }
    } catch (e) {}
    return {
      customers: JSON.parse(JSON.stringify(window.KULON_SEED)),
      logs: JSON.parse(JSON.stringify(window.KULON_SEED_LOGS))
    };
  }
  function save() {
    try { localStorage.setItem(LS_KEY, JSON.stringify(store)); } catch (e) {}
  }

  /* ---------- helpers ---------- */
  function U(id) { return users.filter(function (u) { return u.id === id; })[0] || { name: '未分配', short: '—' }; }
  function isLeader() { return state.role === 'leader'; }
  function me() { return U(state.userId); }
  function nowISO() { return new Date().toISOString(); }
  function fmt(iso) {
    if (!iso) return '—';
    var d = new Date(iso);
    if (isNaN(d)) return '—';
    return (d.getMonth() + 1) + '-' + String(d.getDate()).padStart(2, '0');
  }
  function fmtFull(iso) {
    if (!iso) return '—';
    var d = new Date(iso);
    if (isNaN(d)) return '—';
    return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  }
  function daysSince(iso) {
    if (!iso) return 0;
    var ms = Date.now() - new Date(iso).getTime();
    return Math.max(0, Math.floor(ms / 86400000));
  }
  function elapsed(c) {
    if (!c.lifecycleStart) return 0;
    return daysSince(c.lifecycleStart) + 1;
  }
  function isOverdue(c) {
    return c.status === 'opp' && !!c.lifecycleStart && elapsed(c) > c.tier;
  }
  function band(day) {
    if (day <= 3) return 'blue';
    if (day <= 7) return 'green';
    if (day <= 15) return 'yellow';
    if (day <= 30) return 'orange';
    return 'red';
  }
  function esc(s) {
    return String(s === undefined || s === null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }
  function pct(c) {
    if (!c.tier) return 0;
    return Math.min(100, Math.round(elapsed(c) / c.tier * 100));
  }
  function lifeCell(c) {
    if (c.status !== 'opp') return '<span class="muted">—</span>';
    var d = elapsed(c), b = band(d), over = isOverdue(c);
    return '<div class="life ' + b + '">' +
      '<div class="life-top"><span>第 ' + d + ' 天 / ' + c.tier + '</span>' +
      (over ? '<span class="tag red" style="padding:0 5px">逾期</span>' : '') +
      '</div><div class="life-track"><i style="width:' + pct(c) + '%"></i></div></div>';
  }
  function sourceTag(src) {
    return src === '孚盟老客户'
      ? '<span class="tag dark"><span class="dot"></span>孚盟老客户</span>'
      : '<span class="tag blue"><span class="dot"></span>AI获客</span>';
  }
  function statusTag(c) {
    if (c.status === 'unassigned') return '<span class="tag amber">待分派</span>';
    if (c.status === 'won') return '<span class="tag green">已成交</span>';
    if (c.status === 'archived') return '<span class="tag gray">已归档</span>';
    if (c.status === 'pool') return '<span class="tag amber">维护池</span>';
    if (isOverdue(c)) return '<span class="tag red">逾期预警</span>';
    if (c.status === 'opp') return '<span class="tag green">有效商机</span>';
    return '<span class="tag blue">客户管理</span>';
  }
  function ratingTag(r) {
    if (!r) return '<span class="muted">—</span>';
    var cls = r === 'A' ? 'green' : r === 'B' ? 'blue' : 'gray';
    return '<span class="tag ' + cls + '">' + r + ' 级</span>';
  }
  function matchCell(c) {
    if (c.status !== 'opp' && c.status !== 'won') return '<span class="muted">—</span>';
    var color = c.match >= 80 ? 'var(--green-2)' : c.match >= 60 ? 'var(--amber)' : 'var(--red)';
    return '<b style="color:' + color + '">' + c.match + '</b><span style="font-size:10px;color:#9AA7A1"> /100</span>';
  }
  function filteredCustomers() {
    return store.customers.filter(function (c) {
      if (c.deleted) return false;
      if (state.scope !== 'team' && c.ownerId !== state.userId) return false;
      if (state.search) {
        var q = state.search.toLowerCase();
        var hay = [c.company, c.contact, c.email, c.country, c.industry].join(' ').toLowerCase();
        if (hay.indexOf(q) < 0) return false;
      }
      if (state.source && c.source !== state.source) return false;
      if (state.owner && c.ownerId !== state.owner) return false;
      if (state.stage && c.stage !== state.stage) return false;
      return true;
    });
  }
  function byPage(status) {
    return filteredCustomers().filter(function (c) { return c.status === status; });
  }
  function addLog(cid, text) {
    store.logs.unshift({ id: 'l' + Date.now() + Math.random().toString(16).slice(2, 5), customerId: cid, at: nowISO(), who: me().name, text: text });
    save();
  }
  function touch(c) { c.updatedAt = nowISO(); }

  function toast(msg) {
    var el = document.getElementById('toast');
    el.textContent = msg;
    el.classList.add('on');
    clearTimeout(el._t);
    el._t = setTimeout(function () { el.classList.remove('on'); }, 2200);
  }

  /* ---------- icons ---------- */
  function ico(name) {
    var p = {
      team: '<path d="M3 20v-2a4 4 0 0 1 4-4h4a4 4 0 0 1 4 4v2"/><circle cx="9" cy="7" r="3.2"/><path d="M17 4.5a3 3 0 0 1 0 5.8"/><path d="M18 14c2 .6 3 2.2 3 4v2"/>',
      users: '<circle cx="9" cy="8" r="3.2"/><path d="M3 20v-1.5A4.5 4.5 0 0 1 7.5 14h3A4.5 4.5 0 0 1 15 18.5V20"/><path d="M17 8h4M19 6v4"/>',
      target: '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="4"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3"/>',
      pool: '<path d="M4 8h16v11H4z"/><path d="M4 8l2-4h12l2 4M9 12h6"/>',
      alert: '<path d="M12 3l9 16H3z"/><path d="M12 9v4M12 16.5v.5"/>',
      won: '<circle cx="12" cy="12" r="8"/><path d="M8 12l2.5 2.5L16 9"/>',
      archive: '<path d="M4 7h16v13H4z"/><path d="M4 7V4h16v3M9 12h6"/>',
      list: '<path d="M5 6h14M5 12h14M5 18h9"/>',
      inbox: '<path d="M3 13l2-7h14l2 7v6H3z"/><path d="M3 13h5l1 2h6l1-2h5"/>',
      grid: '<rect x="3" y="3" width="7" height="18" rx="1.5"/><rect x="14" y="3" width="7" height="10" rx="1.5"/>'
    }[name] || '';
    return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">' + p + '</svg>';
  }

  /* ---------- shell ---------- */
  function counts(scope) {
    var prev = state.scope;
    if (scope) state.scope = scope;
    var list = filteredCustomers();
    state.scope = prev;
    return {
      unassigned: list.filter(function (c) { return c.status === 'unassigned'; }).length,
      customers: list.filter(function (c) { return c.status === 'customer'; }).length,
      opps: list.filter(function (c) { return c.status === 'opp'; }).length,
      pool: list.filter(function (c) { return c.status === 'pool'; }).length,
      overdue: list.filter(function (c) { return isOverdue(c) && !c.alertClosed; }).length,
      won: list.filter(function (c) { return c.status === 'won'; }).length,
      archive: list.filter(function (c) { return c.status === 'archived'; }).length
    };
  }

  function navItem(it) {
    var active = state.page === it.id && state.scope === it.scope;
    return '<a href="#" data-page="' + it.id + '" data-scope="' + it.scope + '" class="' + (active ? 'active' : '') + '">' +
      ico(it.icon) + '<span>' + it.label + '</span>' +
      (it.count !== undefined ? '<em class="count ' + (it.hot && it.count ? 'hot' : '') + '">' + it.count + '</em>' : '') +
      '</a>';
  }

  function renderNav() {
    var team = counts('team');
    var mine = counts('mine');
    var html = '';

    if (isLeader()) {
      html += '<div class="nav-group' + (state.teamOpen ? '' : ' collapsed') + '">' +
        '<span class="nav-group-title toggle" data-toggle="team"><span class="ngt-left">团队跟进<em>全组</em></span><i class="caret"></i></span>' +
        navItem({ id: 'team', scope: 'team', label: '团队看板', icon: 'team' }) +
        navItem({ id: 'unassigned', scope: 'team', label: '待分派客户', icon: 'inbox', count: team.unassigned, hot: team.unassigned > 0 }) +
        navItem({ id: 'customers', scope: 'team', label: '客户管理', icon: 'users', count: team.customers }) +
        navItem({ id: 'opps', scope: 'team', label: '有效商机', icon: 'target', count: team.opps }) +
        navItem({ id: 'pool', scope: 'team', label: '维护池', icon: 'pool', count: team.pool }) +
        navItem({ id: 'overdue', scope: 'team', label: '逾期预警', icon: 'alert', count: team.overdue, hot: true }) +
        navItem({ id: 'won', scope: 'team', label: '已成交客户', icon: 'won', count: team.won }) +
        navItem({ id: 'archive', scope: 'team', label: '客户归档', icon: 'archive', count: team.archive }) +
        navItem({ id: 'kimmo', scope: 'team', label: '商机管道', icon: 'grid' }) +
        '</div>' +
        '<div class="nav-group"><span class="nav-group-title">我的工作台<em>本人</em></span>' +
        navItem({ id: 'customers', scope: 'mine', label: '客户管理', icon: 'users', count: mine.customers }) +
        navItem({ id: 'opps', scope: 'mine', label: '有效商机', icon: 'target', count: mine.opps }) +
        navItem({ id: 'pool', scope: 'mine', label: '维护池', icon: 'pool', count: mine.pool }) +
        navItem({ id: 'overdue', scope: 'mine', label: '逾期预警', icon: 'alert', count: mine.overdue, hot: true }) +
        navItem({ id: 'won', scope: 'mine', label: '已成交客户', icon: 'won', count: mine.won }) +
        navItem({ id: 'archive', scope: 'mine', label: '客户归档', icon: 'archive', count: mine.archive }) +
        navItem({ id: 'kimmo', scope: 'mine', label: '商机管道', icon: 'grid' }) +
        '</div>';
    } else {
      html += '<div class="nav-group"><span class="nav-group-title">我的工作台<em>本人</em></span>' +
        navItem({ id: 'customers', scope: 'mine', label: '客户管理', icon: 'users', count: mine.customers }) +
        navItem({ id: 'opps', scope: 'mine', label: '有效商机', icon: 'target', count: mine.opps }) +
        navItem({ id: 'pool', scope: 'mine', label: '维护池', icon: 'pool', count: mine.pool }) +
        navItem({ id: 'overdue', scope: 'mine', label: '逾期预警', icon: 'alert', count: mine.overdue, hot: true }) +
        navItem({ id: 'won', scope: 'mine', label: '已成交客户', icon: 'won', count: mine.won }) +
        navItem({ id: 'archive', scope: 'mine', label: '客户归档', icon: 'archive', count: mine.archive }) +
        navItem({ id: 'kimmo', scope: 'mine', label: '商机管道', icon: 'grid' }) +
        '</div>';
    }

    document.getElementById('nav').innerHTML = html;
    var toggle = document.querySelector('#nav [data-toggle="team"]');
    if (toggle) toggle.onclick = function () {
      state.teamOpen = !state.teamOpen;
      renderNav();
    };
    Array.prototype.forEach.call(document.querySelectorAll('#nav a'), function (a) {
      a.onclick = function (e) {
        e.preventDefault();
        state.page = a.getAttribute('data-page');
        state.scope = a.getAttribute('data-scope');
        state.search = '';
        document.getElementById('globalSearch').value = '';
        render();
      };
    });
  }

  function pageMeta() {
    var team = state.scope === 'team';
    var meta = {
      team: ['团队看板', '全组客户与商机概况，数据平铺展示'],
      unassigned: ['待分派客户', 'AI 获客 / 孚盟老客户接口同步的线索，由组长派发给组员或自领'],
      customers: ['客户管理', team ? '全组已派发客户，生命周期由组长设定' : '我负责的客户，生命周期由组长设定'],
      opps: ['有效商机', team ? '全组商机的生命周期、阶段与处置' : '我的商机生命周期、阶段与处置'],
      pool: ['维护池', team ? '全组暂无意向客户，可激活或删除' : '我维护的暂无意向客户'],
      overdue: ['逾期预警', team ? '全组逾期商机，组长直接处置' : '我的逾期商机'],
      won: ['已成交客户', team ? '全组成交客户沉淀' : '我的成交客户'],
      archive: ['客户归档', team ? '全组归档客户，可重新激活' : '我归档的客户'],
      kimmo: ['商机管道', team ? '查看全组或指定组员的商机管道，可直接拖拽管理' : '拖拽推进我的商机，点击卡片查看完整信息与 AI 研判']
    }[state.page] || ['', ''];
    return meta;
  }

  function render() {
    if (!isLeader() && (state.page === 'team' || state.page === 'unassigned')) {
      state.page = 'customers';
      state.scope = 'mine';
    }
    if (isLeader() && state.page === 'team') state.scope = 'team';
    if (state.page === 'kimmo' && !isLeader()) state.scope = 'mine';
    if (!isLeader()) state.scope = 'mine';
    renderNav();
    var meta = pageMeta();
    document.getElementById('pageTitle').textContent = meta[0];
    document.getElementById('pageSub').textContent = meta[1];
    var u = me();
    document.getElementById('avatar').textContent = u.short;
    document.getElementById('roleBadge').textContent = !isLeader()
      ? '组员 · 本人'
      : (state.scope === 'team' ? '组长 · 全组' : '组长 · 我的工作台');
    if (location.hash !== '#' + state.page) history.replaceState(null, '', '#' + state.page);
    var view = document.getElementById('view');
    view.scrollTop = 0;
    if (state.page === 'team' && isLeader()) view.innerHTML = viewTeam();
    else if (state.page === 'unassigned') view.innerHTML = viewUnassigned();
    else if (state.page === 'customers') view.innerHTML = viewCustomers();
    else if (state.page === 'opps') view.innerHTML = window.KULON_VIEWS.viewOpps();
    else if (state.page === 'pool') view.innerHTML = window.KULON_VIEWS.viewPool();
    else if (state.page === 'overdue') view.innerHTML = window.KULON_VIEWS.viewOverdue();
    else if (state.page === 'won') view.innerHTML = window.KULON_VIEWS.viewWon();
    else if (state.page === 'archive') view.innerHTML = window.KULON_VIEWS.viewArchive();
    else if (state.page === 'kimmo') view.innerHTML = window.KULON_VIEWS.viewKimmo();
    else view.innerHTML = '<div class="empty"><b>暂无权限</b>该模块仅组长可见</div>';
    bindPage();
  }

  function kpi(label, val, cls, page, unit, scope) {
    return '<div class="kpi ' + (cls || '') + '" data-jump="' + (page || '') + '" data-scope="' + (scope || state.scope) + '">' +
      '<div class="label">' + label + '</div><b>' + val + (unit ? '<span class="unit">' + unit + '</span>' : '') + '</b></div>';
  }

  /* ---------- team ---------- */
  function viewTeam() {
    var n = counts('team');
    var list = store.customers.filter(function (c) { return !c.deleted; });
    var opps = list.filter(function (c) { return c.status === 'opp'; })
      .sort(function (a, b) { return (isOverdue(b) ? 1 : 0) - (isOverdue(a) ? 1 : 0); });
    var members = users.filter(function (u) { return u.role === 'member'; });
    var owners = [U(state.userId)].concat(members);

    return '<div class="page-head"><div class="desc">组长视角 · 全组 ' + (members.length + 1) + ' 个账号（含组长本人），团队看板始终平铺全组数据</div>' +
      '<div class="page-actions"><button class="btn" data-act="export">导出周报</button>' +
      '<button class="btn primary" data-jump="unassigned" data-scope="team">去分派客户</button></div></div>' +
      '<div class="kpi-grid">' +
      kpi('待分派客户', n.unassigned, 'warn', 'unassigned', '', 'team') +
      kpi('客户管理总量', n.customers, '', 'customers', '', 'team') +
      kpi('有效商机总量', n.opps, 'gold', 'opps', '', 'team') +
      kpi('逾期预警', n.overdue, 'warn', 'overdue', '', 'team') +
      kpi('维护池', n.pool, '', 'pool', '', 'team') +
      kpi('已成交客户', n.won, '', 'won', '', 'team') +
      '</div>' +
      '<div class="panel" style="margin-bottom:14px"><div class="panel-head"><h3>有效商机明细</h3><span class="hint">全部组员 · ' + opps.length + ' 条 · 按逾期优先</span></div>' +
      '<div class="panel-body" style="padding:0"><table style="min-width:0"><thead><tr>' +
      '<th>业务员</th><th>公司名称</th><th>国家</th><th>当前阶段</th><th>生命周期</th><th>状态</th></tr></thead><tbody>' +
      (opps.length ? opps.map(function (c) {
        return '<tr><td>' + esc(U(c.ownerId).name) + (c.ownerId === state.userId ? '（我）' : '') + '</td>' +
          '<td><span class="company" data-open="' + c.id + '">' + esc(c.company) + '</span></td>' +
          '<td>' + esc(c.country) + '</td><td>' + c.stage + '</td>' +
          '<td>' + lifeCell(c) + '</td><td>' + statusTag(c) + '</td></tr>';
      }).join('') : '<tr><td colspan="6"><div class="empty"><b>暂无有效商机</b>从客户管理转入后显示在这里</div></td></tr>') +
      '</tbody></table></div></div>' +
      '<div class="panel"><div class="panel-head"><h3>组员数据</h3><span class="hint">含组长本人 · 实时汇总</span></div>' +
      '<div class="panel-body" style="padding:0"><table class="member-table" style="min-width:0"><thead><tr>' +
      '<th>账号</th><th>客户管理</th><th>有效商机</th><th>逾期</th><th>维护池</th><th>已成交</th></tr></thead><tbody>' +
      owners.map(function (m) {
        var mine = list.filter(function (c) { return c.ownerId === m.id; });
        function cnt(s) { return mine.filter(function (c) { return c.status === s; }).length; }
        var ov = mine.filter(function (c) { return isOverdue(c) && !c.alertClosed; }).length;
        return '<tr><td><div class="member-name"><span class="member-avatar">' + m.short + '</span>' + m.name +
          (m.id === state.userId ? '<span class="tag gray">我</span>' : '') +
          '<span class="tag ' + (m.role === 'leader' ? 'green' : 'gray') + '">' + (m.role === 'leader' ? '组长' : '组员') + '</span></div></td>' +
          '<td class="num-cell ' + (cnt('customer') ? '' : 'zero') + '">' + cnt('customer') + '</td>' +
          '<td class="num-cell ' + (cnt('opp') ? '' : 'zero') + '">' + cnt('opp') + '</td>' +
          '<td class="num-cell ' + (ov ? '' : 'zero') + '" style="' + (ov ? 'color:var(--red)' : '') + '">' + ov + '</td>' +
          '<td class="num-cell ' + (cnt('pool') ? '' : 'zero') + '">' + cnt('pool') + '</td>' +
          '<td class="num-cell ' + (cnt('won') ? '' : 'zero') + '">' + cnt('won') + '</td></tr>';
      }).join('') + '</tbody></table></div></div>';
  }

  /* ---------- customers ---------- */
  function filterBar(extra) {
    return '<div class="filters">' +
      '<input id="fSearch" placeholder="搜索公司 / 联系人 / 邮箱" value="' + esc(state.search) + '">' +
      '<select id="fSource"><option value="">全部来源</option>' +
      ['孚盟老客户', 'AI获客'].map(function (s) { return '<option ' + (state.source === s ? 'selected' : '') + '>' + s + '</option>'; }).join('') +
      '</select>' +
      (isLeader() && state.scope === 'team' ? '<select id="fOwner"><option value="">全部业务员</option>' +
        users.map(function (u) { return '<option value="' + u.id + '" ' + (state.owner === u.id ? 'selected' : '') + '>' + u.name + (u.role === 'leader' ? '（组长）' : '') + '</option>'; }).join('') + '</select>' : '') +
      (extra || '') +
      '<div class="spacer"></div><span class="result" id="fCount"></span></div>';
  }

  function bindFilters() {
    var s = document.getElementById('fSearch');
    if (s) s.oninput = function () { state.search = s.value; render(); document.getElementById('fSearch').focus(); };
    var so = document.getElementById('fSource');
    if (so) so.onchange = function () { state.source = so.value; render(); };
    var ow = document.getElementById('fOwner');
    if (ow) ow.onchange = function () { state.owner = ow.value; render(); };
    var st = document.getElementById('fStage');
    if (st) st.onchange = function () { state.stage = st.value; render(); };
  }

  function viewCustomers() {
    var list = byPage('customer');
    var team = state.scope === 'team';
    return '<div class="page-head"><div class="desc">' +
      (team ? '全组已派发客户，按业务员查看；生命周期由组长在派发时设定，转入商机由 AI 分析评级' : '我负责的客户；生命周期由组长设定，转入商机时由 AI 分析匹配度与评级') +
      '</div>' +
      '<div class="page-actions"><button class="btn" data-act="export">导出</button></div></div>' +
      filterBar() +
      '<div class="table-wrap"><table style="min-width:1250px"><thead><tr>' +
      '<th>公司名称</th><th class="life-col">生命周期</th><th>国家</th><th>联系人</th><th>邮箱</th><th>行业</th><th>电话</th><th>WhatsApp</th><th>LinkedIn</th>' +
      '<th>客户来源</th><th>业务员</th><th>操作</th></tr></thead><tbody>' +
      (list.length ? list.map(function (c) {
        return '<tr><td><span class="company" data-open="' + c.id + '">' + esc(c.company) + '</span>' +
          '<span class="sub">' + statusTag(c) + '</span>' +
          '<span class="sub">发现 ' + fmt(c.discoveredAt) + ' · 更新 ' + fmt(c.updatedAt) + '</span></td>' +
          '<td class="life-col">' + (c.tier ? '<span class="tag gray">' + c.tier + ' 天档</span>' : '<span class="muted">—</span>') + '</td>' +
          '<td>' + esc(c.country) + '</td><td>' + esc(c.contact) + '</td><td class="muted email-cell">' + esc(c.email) + '</td>' +
          '<td>' + esc(c.industry) + '</td><td>' + esc(c.phone) + '</td>' +
          '<td>' + esc(c.whatsapp || '—') + '</td>' +
          '<td class="muted" style="max-width:140px;overflow:hidden;text-overflow:ellipsis">' + esc(c.linkedin) + '</td>' +
          '<td>' + sourceTag(c.source) + '</td><td>' + esc(U(c.ownerId).name) + (c.ownerId === state.userId ? '（我）' : '') + '</td>' +
          '<td><div class="ops">' +
          '<button class="link-btn" data-act="to-opp" data-id="' + c.id + '">转入商机</button>' +
          '<button class="link-btn warn" data-act="to-pool" data-id="' + c.id + '">转维护</button>' +
          '<button class="link-btn muted" data-act="edit" data-id="' + c.id + '">编辑</button>' +
          '<button class="link-btn danger" data-act="delete" data-id="' + c.id + '">删除</button>' +
          '</div></td></tr>';
      }).join('') : '<tr><td colspan="12"><div class="empty"><b>暂无客户</b>派发后的客户会出现在这里</div></td></tr>') +
      '</tbody></table></div>';
  }

  /* ---------- unassigned ---------- */
  function viewUnassigned() {
    var list = byPage('unassigned');
    return '<div class="page-head"><div class="desc">来自「AI 获客系统」与「孚盟老客户」两个接口，尚未分配负责人；支持勾选批量派发，生命周期由组长设定</div>' +
      '<div class="page-actions"><span class="tag amber">' + list.length + ' 条待分派</span>' +
      '<button class="btn primary" id="batchDispatch" disabled>批量派发</button></div></div>' +
      filterBar() +
      '<div class="table-wrap"><table style="min-width:1300px"><thead><tr>' +
      '<th class="check-col"><input type="checkbox" id="checkAll"></th>' +
      '<th>公司名称</th><th>国家</th><th>联系人</th><th>邮箱</th><th>行业</th><th>电话</th><th>WhatsApp</th><th>LinkedIn</th>' +
      '<th>客户来源</th><th>发现时间</th><th>操作</th></tr></thead><tbody>' +
      (list.length ? list.map(function (c) {
        return '<tr><td class="check-col"><input type="checkbox" class="row-check" data-id="' + c.id + '"></td>' +
          '<td><span class="company" data-open="' + c.id + '">' + esc(c.company) + '</span>' +
          '<span class="sub">' + statusTag(c) + '</span></td>' +
          '<td>' + esc(c.country) + '</td><td>' + esc(c.contact) + '</td><td class="muted email-cell">' + esc(c.email) + '</td>' +
          '<td>' + esc(c.industry) + '</td><td>' + esc(c.phone) + '</td>' +
          '<td>' + esc(c.whatsapp || '—') + '</td>' +
          '<td class="muted" style="max-width:150px;overflow:hidden;text-overflow:ellipsis">' + esc(c.linkedin) + '</td>' +
          '<td>' + sourceTag(c.source) + '</td>' +
          '<td class="muted">' + fmt(c.discoveredAt) + '</td>' +
          '<td><div class="ops">' +
          '<button class="link-btn" data-act="dispatch" data-id="' + c.id + '">派发</button>' +
          '<button class="link-btn muted" data-act="edit" data-id="' + c.id + '">编辑</button>' +
          '<button class="link-btn danger" data-act="delete" data-id="' + c.id + '">删除</button>' +
          '</div></td></tr>';
      }).join('') : '<tr><td colspan="12"><div class="empty"><b>暂无待分派客户</b>AI 获客与孚盟老客户接口同步后会出现在这里</div></td></tr>') +
      '</tbody></table></div>';
  }

  /* ---------- modal ---------- */
  var modalOnSubmit = null;

  function openModal(o) {
    var root = document.getElementById('modalRoot');
    modalOnSubmit = o.onSubmit || null;
    root.innerHTML = '<div class="modal-mask" data-close="1"></div>' +
      '<div class="modal"><div class="modal-head"><div><h3>' + o.title + '</h3>' +
      (o.sub ? '<p>' + o.sub + '</p>' : '') + '</div><button class="close-x" data-close="1">×</button></div>' +
      '<div class="modal-body"><form id="modalForm">' + o.body + '<div class="err" id="modalErr"></div></form></div>' +
      '<div class="modal-foot"><button class="btn" data-close="1">取消</button>' +
      '<button class="btn ' + (o.danger ? 'danger' : 'primary') + '" id="modalOk">' + (o.confirmText || '确定') + '</button></div></div>';
    root.classList.add('on');
    Array.prototype.forEach.call(root.querySelectorAll('[data-close]'), function (el) {
      el.onclick = closeModal;
    });
    document.getElementById('modalOk').onclick = function () {
      if (!modalOnSubmit) { closeModal(); return; }
      var err = document.getElementById('modalErr');
      err.classList.remove('on');
      var res = modalOnSubmit(document.getElementById('modalForm'));
      if (res === true) closeModal();
      else if (typeof res === 'string') { err.textContent = res; err.classList.add('on'); }
    };
  }
  function showPermissions() {
    openModal({
      title: '角色权限说明',
      sub: '组长既是管理者，也是业务员；账号可同时拥有"团队视角"和"个人视角"',
      body: '<div class="table-wrap" style="max-height:420px;margin:0"><table style="min-width:0"><thead><tr><th>能力</th><th>组员</th><th>组长</th></tr></thead><tbody>' +
        '<tr><td>团队跟进（团队看板 + 全组各模块）</td><td><span class="no">不可见</span></td><td><span class="yes">可</span></td></tr>' +
        '<tr><td>待分派客户模块</td><td><span class="no">不可见</span></td><td><span class="yes">可</span></td></tr>' +
        '<tr><td>派发客户（含派给自己、批量派发、设定生命周期）</td><td><span class="no">不可</span></td><td><span class="yes">可</span></td></tr>' +
        '<tr><td>查看本人客户 / 商机 / 维护 / 成交</td><td><span class="yes">可</span></td><td><span class="yes">可（我的工作台）</span></td></tr>' +
        '<tr><td>修改生命周期档位</td><td><span class="no">不可</span></td><td><span class="yes">可（派发 / 延期下档）</span></td></tr>' +
        '<tr><td>转入商机（AI 分析匹配度与评级）</td><td><span class="yes">可（本人）</span></td><td><span class="yes">可（全组）</span></td></tr>' +
        '<tr><td>修改跟进阶段（二次确认 + 下一步动作）</td><td><span class="yes">可（本人）</span></td><td><span class="yes">可（全组）</span></td></tr>' +
        '<tr><td>成交</td><td><span class="yes">可</span></td><td><span class="yes">可</span></td></tr>' +
        '<tr><td>重新分配 / 延期下档 / 客户归档</td><td><span class="no">不可</span></td><td><span class="yes">可</span></td></tr>' +
        '<tr><td>逾期商机操作</td><td><span class="no">只读（可关闭提示）</span></td><td><span class="yes">可处置</span></td></tr>' +
        '<tr><td>关闭逾期提示</td><td><span class="yes">可（仅本人）</span></td><td><span class="yes">可（全组）</span></td></tr>' +
        '<tr><td>归档客户重新激活</td><td><span class="no">不可</span></td><td><span class="yes">可</span></td></tr>' +
        '</tbody></table></div>' +
        '<div class="note-box" style="margin-top:14px"><b>导航说明：</b>组长拥有「团队跟进」和「我的工作台」两套入口——团队跟进下是团队看板 + 待分派客户 + 全组各模块；我的工作台与组员完全一致，只显示本人数据。组长在待分派客户中把线索派给自己，即可在「我的工作台」里跟进。</div>',
      confirmText: '知道了',
      onSubmit: function () { return true; }
    });
  }
  function closeModal() {
    var root = document.getElementById('modalRoot');
    root.classList.remove('on');
    root.innerHTML = '';
    modalOnSubmit = null;
  }
  function confirmBox(title, text, okText, onOk) {
    openModal({
      title: title,
      sub: '',
      body: '<div class="note-box">' + text + '</div>',
      confirmText: okText || '确认',
      onSubmit: function () { onOk(); return true; }
    });
  }

  /* ---------- actions ---------- */
  function find(id) { return store.customers.filter(function (c) { return c.id === id; })[0]; }

  function actDispatch(id) {
    if (!isLeader()) { toast('仅组长可派发客户'); return; }
    var c = find(id);
    if (c.status !== 'unassigned') { toast('该客户已派发，可到客户管理中查看'); return; }
    openDispatch([c], false);
  }

  function openDispatch(list, isBatch) {
    var members = users.filter(function (u) { return u.role === 'member' || u.id === state.userId; });
    var first = list[0];
    openModal({
      title: isBatch ? '批量派发客户' : '派发客户',
      sub: isBatch
        ? '已选 ' + list.length + ' 个客户 · 统一负责人与生命周期；生命周期由组长设定，组员不可修改'
        : esc(first.company) + ' · 可派给组员，也可由组长本人自领；生命周期由组长在此设定',
      body: '<div class="form-row"><label>选择负责人<em>*</em></label><select name="owner">' +
        members.map(function (m) {
          var label = m.name + (m.id === state.userId ? '（本人 · 组长自领）' : '') + ' · 当前 ' +
            store.customers.filter(function (x) { return x.ownerId === m.id && x.status === 'opp' && !x.deleted; }).length + ' 个商机';
          return '<option value="' + m.id + '">' + label + '</option>';
        }).join('') +
        '</select></div>' +
        '<div class="form-grid"><div class="form-row"><label>生命周期（天）<em>*</em></label><select name="tier">' +
        tiers.map(function (t) { return '<option value="' + t + '" ' + (t === (first.tier || 7) ? 'selected' : '') + '>' + t + ' 天档</option>'; }).join('') +
        '</select></div>' +
        '<div class="form-row"><label>派发备注</label><input name="note" placeholder="如：重点客户，优先联系采购负责人"></div></div>' +
        '<div class="form-hint">生命周期在客户转入有效商机后开始计时，组员不能自行修改档位。</div>',
      confirmText: isBatch ? '确认批量派发' : '确认派发',
      onSubmit: function (f) {
        var owner = f.owner.value;
        var tier = parseInt(f.tier.value, 10);
        var note = f.note.value.trim();
        if (!owner) return '请选择负责人';
        if (!tier) return '请选择生命周期';
        list.forEach(function (c) {
          c.ownerId = owner;
          c.tier = tier;
          c.dispatchedAt = nowISO();
          c.dispatchNote = note;
          c.stage = '背调';
          c.status = 'customer';
          touch(c);
          addLog(c.id, '客户派发给 ' + U(owner).name + (owner === state.userId ? '（组长自领）' : '') +
            '，生命周期 ' + tier + ' 天档' + (note ? '，备注：' + note : ''));
        });
        save();
        state.search = '';
        render();
        toast(isBatch ? '已批量派发 ' + list.length + ' 个客户' : '已派发给 ' + U(owner).name);
        return true;
      }
    });
  }

  function actBatchDispatch(ids) {
    if (!isLeader()) { toast('仅组长可派发客户'); return; }
    var list = ids.map(find).filter(function (c) { return c && c.status === 'unassigned'; });
    if (!list.length) { toast('请先勾选待派发客户'); return; }
    openDispatch(list, list.length > 1);
  }

  function actKimmoMove(id, stage) {
    var c = find(id);
    if (!c) return;
    if (c.status === 'pool' || c.status === 'won') { toast('该客户需在对应模块处理'); return; }
    if (!isLeader() && (c.ownerId !== state.userId || isOverdue(c))) {
      toast(isOverdue(c) ? '逾期客户仅组长可拖拽，请联系组长' : '只能操作本人客户');
      return;
    }
    if (stage && c.stage === stage) return;
    var targets = stages.slice(0, 5);
    var curIdx = targets.indexOf(c.stage);
    var defIdx = curIdx >= 0 ? Math.min(curIdx + 1, targets.length - 1) : 0;
    var stageField = stage ? '' :
      '<div class="form-row"><label>目标阶段<em>*</em></label><select name="stage">' +
      targets.map(function (s, i) { return '<option ' + (i === defIdx ? 'selected' : '') + '>' + s + '</option>'; }).join('') +
      '</select></div>';
    openModal({
      title: '调整跟进阶段',
      sub: esc(c.company) + ' · ' + (c.stage || '背调') + ' → ' + (stage || '选择阶段'),
      body: stageField +
        '<div class="form-row"><label>下一步动作<em>*</em></label><textarea name="next" placeholder="如：周五前发送选型建议，并确认技术负责人"></textarea></div>' +
        '<div class="form-hint">拖拽视为阶段变更，需二次确认并填写下一步动作；下一步动作会写回客户档案。</div>',
      confirmText: '确认变更',
      onSubmit: function (f) {
        var target = stage || f.stage.value;
        var next = f.next.value.trim();
        if (!target) return '请选择目标阶段';
        if (!next) return '请填写下一步动作';
        var now = nowISO();
        c.stage = target;
        c.nextAction = next;
        if (target === '已成交') {
          c.status = 'won';
          c.wonAt = now;
          c.alertClosed = true;
        } else if (target === '背调') {
          c.status = 'customer';
        } else {
          c.status = 'opp';
          if (!c.lifecycleStart) c.lifecycleStart = now;
          c.alertClosed = false;
        }
        touch(c);
        addLog(id, '商机管道拖拽：阶段调整为「' + target + '」，下一步动作：' + next);
        save(); render(); toast('已移动到「' + target + '」');
        return true;
      }
    });
  }

  function actToOpp(id) {
    var c = find(id);
    if (!c.tier) { toast('该客户尚未设置生命周期，请先在派发时由组长设定'); return; }
    var analysis = null;
    openModal({
      title: '转入有效商机',
      sub: '需先完成背调并确认有真实采购意向；点击 AI 分析生成匹配度与评级后转入',
      body: '<div class="form-grid"><div class="form-row"><label>生命周期档位（组长设定）</label><input value="' + (c.tier ? c.tier + ' 天档' : '—') + '" readonly></div>' +
        '<div class="form-row"><label>当前负责人</label><input value="' + esc(U(c.ownerId).name) + '" readonly></div></div>' +
        '<div class="form-row"><label>转入原因<em>*</em></label><textarea name="reason" placeholder="如：已确认采购规格、用量与时间节点，客户要求本周内报价"></textarea></div>' +
        '<div class="ai-box"><div class="ai-line"><button type="button" class="btn sm" id="aiBtn">AI 分析客户资料</button>' +
        '<span class="ai-status" id="aiStatus">点击后自动生成：行业匹配度、客户评级、初始跟进阶段</span></div>' +
        '<div class="ai-result" id="aiResult"></div></div>' +
        '<div class="form-hint">生命周期由组长在派发时设定，组员不可修改；AI 结果仅作参考。</div>',
      confirmText: '确认转入',
      onSubmit: function (f) {
        var reason = f.reason.value.trim();
        if (!reason) return '请填写转入商机的原因';
        if (!analysis) return '请先点击「AI 分析客户资料」，生成匹配度与评级';
        c.status = 'opp';
        c.stage = analysis.stage;
        c.match = analysis.match;
        c.rating = analysis.rating;
        c.transferReason = reason;
        c.lifecycleStart = nowISO();
        c.alertClosed = false;
        touch(c);
        addLog(id, '转入有效商机（' + c.tier + ' 天档 · AI 评级 ' + analysis.rating + '），原因：' + reason);
        save(); render(); toast('已转入有效商机，生命周期开始计时');
        return true;
      }
    });

    var btn = document.getElementById('aiBtn');
    btn.onclick = function () {
      btn.disabled = true;
      var st = document.getElementById('aiStatus');
      st.textContent = 'AI 正在分析官网、领英与历史邮件…';
      st.classList.add('busy');
      document.getElementById('aiResult').classList.remove('on');
      setTimeout(function () {
        var h = 0;
        String(c.company).split('').forEach(function (ch) { h = (h * 31 + ch.charCodeAt(0)) % 997; });
        var match = 62 + (h % 33);
        var rating = match >= 85 ? 'A' : match >= 72 ? 'B' : 'C';
        analysis = { match: match, rating: rating, stage: '讨论需求' };
        st.textContent = '分析完成：已结合行业、来源与历史沟通生成建议';
        st.classList.remove('busy');
        var res = document.getElementById('aiResult');
        res.innerHTML = '<div class="ai-result-head">AI 分析结果<span class="tag green">已完成</span></div>' +
          '<div class="ai-metrics">' +
          '<div><span>行业匹配度</span><b>' + match + '<em>/100</em></b></div>' +
          '<div><span>客户评级</span><b>' + rating + ' 级</b></div>' +
          '<div><span>建议初始阶段</span><b>' + analysis.stage + '</b></div>' +
          '</div>' +
          '<div class="ai-note">分析依据：官网产品线、来源渠道（' + esc(c.source) + '）、历史邮件与联系人职位</div>';
        res.classList.add('on');
        btn.textContent = '重新分析';
        btn.disabled = false;
      }, 1400);
    };
  }

  function actToPool(id) {
    var c = find(id);
    openModal({
      title: '转入维护池',
      sub: esc(c.company),
      body: '<div class="form-row"><label>维护原因<em>*</em></label><textarea name="reason" placeholder="如：客户暂无采购计划，约定季度末再次触达"></textarea></div>' +
        '<div class="form-row"><label>回流触发条件</label><input name="trigger" placeholder="如：季度末 / 新项目启动 / 现有供应商合同到期"></div>',
      confirmText: '确认转入',
      onSubmit: function (f) {
        var reason = f.reason.value.trim();
        if (!reason) return '请填写维护原因';
        c.status = 'pool';
        c.poolReason = reason;
        c.poolTrigger = f.trigger.value.trim();
        c.poolAt = nowISO();
        c.alertClosed = true;
        touch(c);
        addLog(id, '转入维护池，原因：' + reason);
        save(); render(); toast('已转入维护池');
        return true;
      }
    });
  }

  function actEdit(id) {
    var c = find(id);
    openModal({
      title: '编辑客户信息',
      sub: esc(c.company),
      body: '<div class="form-grid"><div class="form-row"><label>公司名称</label><input name="company" value="' + esc(c.company) + '"></div>' +
        '<div class="form-row"><label>国家</label><input name="country" value="' + esc(c.country) + '"></div></div>' +
        '<div class="form-grid"><div class="form-row"><label>联系人</label><input name="contact" value="' + esc(c.contact) + '"></div>' +
        '<div class="form-row"><label>行业</label><input name="industry" value="' + esc(c.industry) + '"></div></div>' +
        '<div class="form-row"><label>邮箱</label><input name="email" value="' + esc(c.email) + '"></div>' +
        '<div class="form-grid"><div class="form-row"><label>电话</label><input name="phone" value="' + esc(c.phone) + '"></div>' +
        '<div class="form-row"><label>WhatsApp</label><input name="whatsapp" value="' + esc(c.whatsapp) + '"></div></div>' +
        '<div class="form-row"><label>LinkedIn</label><input name="linkedin" value="' + esc(c.linkedin) + '"></div>',
      confirmText: '保存',
      onSubmit: function (f) {
        if (!f.company.value.trim()) return '公司名称不能为空';
        ['company', 'country', 'contact', 'industry', 'email', 'phone', 'whatsapp', 'linkedin'].forEach(function (k) { c[k] = f[k].value.trim(); });
        touch(c);
        addLog(id, '更新客户信息');
        save(); render(); toast('客户信息已保存');
        return true;
      }
    });
  }

  function actDelete(id) {
    var c = find(id);
    confirmBox('删除客户', '将从当前模块移除 <b>' + esc(c.company) + '</b>（软删除），其他模块中的历史信息与操作日志保留。', '确认删除', function () {
      c.deleted = true;
      addLog(id, '在该模块删除客户（软删除）');
      save(); render(); toast('已从当前模块删除');
    });
  }

  function actExport() { toast('已生成导出文件（演示环境不下载）'); }

  /* ---------- bind ---------- */
  function bindPage() {
    bindFilters();
    var batchBtn = document.getElementById('batchDispatch');
    var checks = Array.prototype.slice.call(document.querySelectorAll('.row-check'));
    function syncBatch() {
      var n = checks.filter(function (cb) { return cb.checked; }).length;
      if (batchBtn) {
        batchBtn.disabled = !n;
        batchBtn.textContent = n ? '批量派发（' + n + '）' : '批量派发';
      }
      var all = document.getElementById('checkAll');
      if (all) all.checked = checks.length > 0 && n === checks.length;
    }
    checks.forEach(function (cb) { cb.onchange = syncBatch; });
    var checkAll = document.getElementById('checkAll');
    if (checkAll) checkAll.onchange = function () {
      checks.forEach(function (cb) { cb.checked = checkAll.checked; });
      syncBatch();
    };
    if (batchBtn) batchBtn.onclick = function () {
      var ids = checks.filter(function (cb) { return cb.checked; }).map(function (cb) { return cb.getAttribute('data-id'); });
      actBatchDispatch(ids);
    };
    Array.prototype.forEach.call(document.querySelectorAll('[data-jump]'), function (el) {
      el.onclick = function () {
        var p = el.getAttribute('data-jump');
        if (p) {
          state.page = p;
          state.scope = el.getAttribute('data-scope') || state.scope;
          if (p === 'team') state.scope = 'team';
          render();
        }
      };
    });
    Array.prototype.forEach.call(document.querySelectorAll('[data-open]'), function (el) {
      el.onclick = function () {
        if (el._dragging) return;
        openCustomer(el.getAttribute('data-open'), el.getAttribute('data-ai') === '1');
      };
    });
    Array.prototype.forEach.call(document.querySelectorAll('.kcard'), function (card) {
      card.ondragstart = function (e) {
        if (card.getAttribute('draggable') !== 'true') { e.preventDefault(); return; }
        e.dataTransfer.setData('text/plain', card.getAttribute('data-id'));
        e.dataTransfer.effectAllowed = 'move';
        card._dragging = true;
        card.classList.add('dragging');
      };
      card.ondragend = function () {
        card.classList.remove('dragging');
        setTimeout(function () { card._dragging = false; }, 160);
      };
    });
    Array.prototype.forEach.call(document.querySelectorAll('[data-stage]'), function (col) {
      col.ondragover = function (e) { e.preventDefault(); col.classList.add('over'); };
      col.ondragleave = function () { col.classList.remove('over'); };
      col.ondrop = function (e) {
        e.preventDefault();
        col.classList.remove('over');
        var id = e.dataTransfer.getData('text/plain');
        if (id) actKimmoMove(id, col.getAttribute('data-stage') === '__opp__' ? null : col.getAttribute('data-stage'));
      };
    });
    var pipeOwner = document.getElementById('pipeOwner');
    if (pipeOwner) pipeOwner.onchange = function () {
      state.owner = pipeOwner.value;
      render();
    };
    var oppFilter = document.getElementById('oppStageFilter');
    if (oppFilter) oppFilter.onchange = function () {
      state.oppFilter = oppFilter.value;
      render();
    };
    var map = {
      'dispatch': actDispatch,
      'to-opp': actToOpp,
      'to-pool': actToPool,
      'edit': actEdit,
      'delete': actDelete,
      'export': actExport
    };
    Array.prototype.forEach.call(document.querySelectorAll('[data-act]'), function (el) {
      var a = el.getAttribute('data-act');
      var fn = map[a] || window.KULON_ACTIONS && window.KULON_ACTIONS[a];
      if (!fn) return;
      el.onclick = function () {
        var id = el.getAttribute('data-id');
        fn(id, el);
      };
    });
    // page-level counts
    var n = document.getElementById('fCount');
    if (n) n.textContent = '共 ' + document.querySelectorAll('tbody tr').length + ' 条';
  }

  /* ---------- init ---------- */
  function init() {
    var opts = users.map(function (u) {
      return '<option value="' + u.id + '">' + (u.role === 'leader' ? '组长' : '组员') + ' · ' + u.name + '</option>';
    }).join('');
    var sel = document.getElementById('roleSelect');
    sel.innerHTML = opts;
    sel.value = state.userId;
    sel.onchange = function () {
      var u = U(sel.value);
      state.userId = u.id;
      state.role = u.role;
      state.scope = u.role === 'leader' ? 'team' : 'mine';
      state.page = u.role === 'leader' ? 'team' : 'customers';
      state.search = '';
      document.getElementById('globalSearch').value = '';
      render();
    };
    document.getElementById('globalSearch').oninput = function (e) {
      state.search = e.target.value.trim();
      render();
      var s = document.getElementById('fSearch');
      if (s) s.value = state.search;
    };
    document.getElementById('resetDemo').onclick = function () {
      localStorage.removeItem(LS_KEY);
      store = load();
      window.KULON.store = store;
      state.page = isLeader() ? 'team' : 'customers';
      state.scope = isLeader() ? 'team' : 'mine';
      render();
      toast('演示数据已重置');
    };
    document.getElementById('permBtn').onclick = showPermissions;
    document.getElementById('mask').onclick = closeDrawer;
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape') { closeModal(); closeDrawer(); } });
    var hash = (location.hash || '').replace('#', '');
    if (hash) {
      var pages = ['team', 'unassigned', 'customers', 'opps', 'pool', 'overdue', 'won', 'archive', 'kimmo'];
      if (pages.indexOf(hash) >= 0) state.page = hash;
    }
    render();
  }

  /* expose */
  window.KULON = {
    state: state, store: store, users: users, stages: stages, tiers: tiers,
    U: U, me: me, isLeader: isLeader, esc: esc, fmt: fmt, fmtFull: fmtFull,
    elapsed: elapsed, isOverdue: isOverdue, band: band, pct: pct, lifeCell: lifeCell,
    sourceTag: sourceTag, statusTag: statusTag, ratingTag: ratingTag, matchCell: matchCell,
    byPage: byPage, filteredCustomers: filteredCustomers, find: find, addLog: addLog, save: save,
    touch: touch, toast: toast, render: render, renderNav: renderNav, counts: counts,
    openModal: openModal, closeModal: closeModal, confirmBox: confirmBox, filterBar: filterBar,
    bindFilters: bindFilters, openCustomer: function (id) { openCustomer(id); }
  };

  window.addEventListener('DOMContentLoaded', init);
})();

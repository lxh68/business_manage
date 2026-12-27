/* KULON 商机管理原型 - 业务页面与详情 */
(function () {
  'use strict';
  var K = window.KULON;
  var W = window.KULON_ACTIONS = {};

  /* ================= 有效商机 ================= */
  function viewOpps() {
    var list = K.byPage('opp').sort(function (a, b) {
      return (K.isOverdue(b) ? 1 : 0) - (K.isOverdue(a) ? 1 : 0);
    });
    var stageOpt = '<select id="fStage"><option value="">全部阶段</option>' +
      K.stages.slice(0, 5).map(function (s) { return '<option ' + (K.state.stage === s ? 'selected' : '') + '>' + s + '</option>'; }).join('') + '</select>';
    return '<div class="page-head"><div class="desc">生命周期从转入商机当日起按自然日累计；阶段由业务员手动修改并二次确认，逾期后组员只读</div>' +
      '<div class="page-actions"><button class="btn" data-act="export">导出</button></div></div>' +
      K.filterBar(stageOpt) +
      '<div class="table-wrap"><table style="min-width:1120px"><thead><tr>' +
      '<th>公司名称</th><th>联系人 / 邮箱</th><th>匹配度 / 评级</th><th>生命周期</th>' +
      '<th>派发 / 更新</th><th>跟进阶段</th><th>转入商机原因</th><th>业务员</th><th>操作</th></tr></thead><tbody>' +
      (list.length ? list.map(function (c) {
        var ov = K.isOverdue(c);
        return '<tr><td><span class="company" data-open="' + c.id + '">' + c.company + '</span>' +
          '<span class="sub">' + c.country + ' · ' + K.statusTag(c) + (ov ? ' <span class="tag gray">组员只读</span>' : '') + '</span></td>' +
          '<td>' + c.contact + '<span class="sub">' + c.email + '</span></td>' +
          '<td>' + K.matchCell(c) + '<span class="sub">' + K.ratingTag(c.rating) + '</span></td>' +
          '<td>' + K.lifeCell(c) + '</td>' +
          '<td class="muted">' + K.fmt(c.dispatchedAt) + '<span class="sub">更新 ' + K.fmt(c.updatedAt) + '</span></td>' +
          '<td><span class="tag ' + (c.stage === '商务推进' ? 'amber' : 'green') + '">' + c.stage + '</span></td>' +
          '<td class="muted" style="max-width:180px;white-space:normal;line-height:1.5">' + K.esc(c.transferReason || '—') + '</td>' +
          '<td>' + K.U(c.ownerId).name + '</td>' +
          '<td><div class="ops">' +
          '<button class="link-btn" data-act="change-stage" data-id="' + c.id + '" ' + (ov && !K.isLeader() ? 'disabled' : '') + '>改阶段</button>' +
          (K.isLeader() ? '<button class="link-btn muted" data-act="reassign" data-id="' + c.id + '">重新分配</button>' +
            '<button class="link-btn muted" data-act="extend" data-id="' + c.id + '">延期下档</button>' +
            '<button class="link-btn warn" data-act="archive" data-id="' + c.id + '">客户归档</button>' : '') +
          '<button class="link-btn warn" data-act="pool-from-opp" data-id="' + c.id + '" ' + (ov && !K.isLeader() ? 'disabled' : '') + '>转维护</button>' +
          '<button class="link-btn" data-act="deal" data-id="' + c.id + '" ' + (ov && !K.isLeader() ? 'disabled' : '') + '>成交</button>' +
          '</div></td></tr>';
      }).join('') : '<tr><td colspan="9"><div class="empty"><b>暂无有效商机</b>从客户管理完成背调后转入</div></td></tr>') +
      '</tbody></table></div>';
  }

  /* ================= 维护池 ================= */
  function viewPool() {
    var list = K.byPage('pool');
    return '<div class="page-head"><div class="desc">维护池客户不计入商机；激活后重新进入有效商机并重新计时</div>' +
      '<div class="page-actions"><button class="btn" data-act="export">导出</button></div></div>' +
      K.filterBar() +
      '<div class="table-wrap"><table style="min-width:1000px"><thead><tr>' +
      '<th>公司名称</th><th>国家</th><th>联系人 / 邮箱</th><th>跟进阶段</th><th>维护原因</th><th>维护时间</th><th>业务员</th><th>操作</th></tr></thead><tbody>' +
      (list.length ? list.map(function (c) {
        return '<tr><td><span class="company" data-open="' + c.id + '">' + c.company + '</span><span class="sub">' + K.sourceTag(c.source) + '</span></td>' +
          '<td>' + c.country + '</td><td>' + c.contact + '<span class="sub">' + c.email + '</span></td>' +
          '<td>' + c.stage + '</td>' +
          '<td class="muted" style="max-width:260px;white-space:normal;line-height:1.5">' + K.esc(c.poolReason || '—') + '</td>' +
          '<td class="muted">' + K.fmt(c.poolAt || c.updatedAt) + '</td><td>' + K.U(c.ownerId).name + '</td>' +
          '<td><div class="ops"><button class="link-btn" data-act="activate" data-id="' + c.id + '">激活商机</button>' +
          '<button class="link-btn danger" data-act="delete" data-id="' + c.id + '">删除</button></div></td></tr>';
      }).join('') : '<tr><td colspan="8"><div class="empty"><b>维护池为空</b>暂无意向的客户会进入这里</div></td></tr>') +
      '</tbody></table></div>';
  }

  /* ================= 逾期预警 ================= */
  function viewOverdue() {
    var list = K.filteredCustomers().filter(function (c) { return K.isOverdue(c) && !c.alertClosed; });
    var cards = list.map(function (c) {
      var d = K.elapsed(c);
      var act = K.isLeader()
        ? '<button class="btn sm" data-act="extend" data-id="' + c.id + '">延期下档</button>' +
          '<button class="btn sm" data-act="reassign" data-id="' + c.id + '">重新分配</button>' +
          '<button class="btn sm ghost" data-act="archive" data-id="' + c.id + '">客户归档</button>' +
          '<button class="btn sm ghost" data-act="pool-from-opp" data-id="' + c.id + '">转维护</button>' +
          '<button class="btn sm ghost" data-act="deal" data-id="' + c.id + '">成交</button>' +
          '<button class="btn sm ghost" data-act="close-alert" data-id="' + c.id + '">关闭提示</button>'
        : '<button class="btn sm" data-act="close-alert" data-id="' + c.id + '">关闭提示</button>';
      return '<div class="warn-card over"><h4>' + c.company + '<span class="tag red">已逾期 ' + (d - c.tier) + ' 天</span></h4>' +
        '<div class="warn-meta">' +
        '国家：' + c.country + ' · 联系人：' + c.contact + '<br>' +
        '邮箱：' + c.email + '<br>' +
        '跟进阶段：' + c.stage + ' · 业务员：' + K.U(c.ownerId).name + '<br>' +
        '生命周期：第 ' + d + ' 天 / ' + c.tier + ' 天</div>' +
        '<div class="warn-ops">' + act + '</div></div>';
    }).join('');
    return '<div class="page-head"><div class="desc">组长可直接在卡片上处置；组员只读，可关闭本人提示。关闭提示不改变商机状态</div>' +
      '<div class="page-actions"><span class="tag red">' + list.length + ' 条待处理</span></div></div>' +
      (list.length ? '<div class="warn-grid">' + cards + '</div>' :
        '<div class="panel"><div class="empty"><b>暂无逾期商机</b>所有商机都在生命周期内正常推进</div></div>');
  }

  /* ================= 已成交 ================= */
  function viewWon() {
    var list = K.byPage('won');
    return '<div class="page-head"><div class="desc">有效商机点击「成交」后进入本模块，同步生成孚盟正式订单号</div>' +
      '<div class="page-actions"><button class="btn" data-act="export">导出</button></div></div>' +
      K.filterBar() +
      '<div class="table-wrap"><table style="min-width:1180px"><thead><tr>' +
      '<th>公司名称</th><th>国家</th><th>联系人</th><th>邮箱</th><th>行业</th><th>电话</th><th>WhatsApp</th><th>LinkedIn</th>' +
      '<th>客户来源</th><th>业务员</th><th>成交时间</th></tr></thead><tbody>' +
      (list.length ? list.map(function (c) {
        return '<tr><td><span class="company" data-open="' + c.id + '">' + c.company + '</span><span class="sub">' + K.statusTag(c) + '</span></td>' +
          '<td>' + c.country + '</td><td>' + c.contact + '</td><td class="muted">' + c.email + '</td><td>' + c.industry + '</td>' +
          '<td>' + c.phone + '</td><td>' + K.esc(c.whatsapp || '—') + '</td>' +
          '<td class="muted" style="max-width:150px;overflow:hidden;text-overflow:ellipsis">' + K.esc(c.linkedin) + '</td>' +
          '<td>' + K.sourceTag(c.source) + '</td><td>' + K.U(c.ownerId).name + '</td>' +
          '<td class="muted">' + K.fmtFull(c.wonAt) + '</td></tr>';
      }).join('') : '<tr><td colspan="11"><div class="empty"><b>暂无成交</b>商机成交后沉淀到这里</div></td></tr>') +
      '</tbody></table></div>';
  }

  /* ================= 归档 ================= */
  function viewArchive() {
    var list = K.byPage('archived');
    return '<div class="page-head"><div class="desc">丢单或关闭的商机统一归档，保留原因用于丢单分析</div>' +
      '<div class="page-actions"><button class="btn" data-act="export">导出</button></div></div>' +
      K.filterBar() +
      '<div class="table-wrap"><table style="min-width:1440px"><thead><tr>' +
      '<th>公司名称</th><th>国家</th><th>联系人</th><th>邮箱</th><th>行业</th><th>电话</th><th>WhatsApp</th><th>LinkedIn</th>' +
      '<th>客户来源</th><th>业务员</th><th>归档时间</th><th>操作</th></tr></thead><tbody>' +
      (list.length ? list.map(function (c) {
        return '<tr><td><span class="company" data-open="' + c.id + '">' + c.company + '</span>' +
          '<span class="sub">' + K.statusTag(c) + ' · ' + K.esc(c.archiveReason || '—') + '</span></td>' +
          '<td>' + c.country + '</td><td>' + c.contact + '</td><td class="muted">' + c.email + '</td>' +
          '<td>' + c.industry + '</td><td>' + c.phone + '</td>' +
          '<td>' + K.esc(c.whatsapp || '—') + '</td>' +
          '<td class="muted" style="max-width:150px;overflow:hidden;text-overflow:ellipsis">' + K.esc(c.linkedin) + '</td>' +
          '<td>' + K.sourceTag(c.source) + '</td><td>' + K.U(c.ownerId).name + '</td>' +
          '<td class="muted">' + K.fmtFull(c.archivedAt) + '</td>' +
          '<td>' + (K.isLeader()
            ? '<button class="link-btn" data-act="reactivate" data-id="' + c.id + '">重新激活</button>'
            : '<span class="muted">—</span>') + '</td></tr>';
      }).join('') : '<tr><td colspan="12"><div class="empty"><b>暂无归档</b>归档的商机会出现在这里</div></td></tr>') +
      '</tbody></table></div>';
  }

  /* ================= 详情抽屉 ================= */
  function chatBlock(c) {
    var h = 0;
    String(c.company).split('').forEach(function (ch) { h = (h * 31 + ch.charCodeAt(0)) % 997; });
    var score = 70 + (h % 24);
    var msgs = [
      { side: 'them', time: '09:12', text: 'Good morning, we saw your low-voltage switchgear catalog on your website.' },
      { side: 'me', time: '09:18', text: 'Good morning ' + c.contact + ', thanks for reaching out. Which project is this for?' },
      { side: 'them', time: '09:21', text: 'A new production line in ' + c.country + '. We need 12 panels and IEC certification.' },
      { side: 'me', time: '09:26', text: 'Understood. I will send the datasheet and certification list today.' },
      { side: 'them', time: '09:28', text: 'Great, please also confirm the lead time.' },
      { side: 'me', time: '09:31', text: 'Will confirm lead time by Friday and propose a 15-minute call.' }
    ];
    return '<div class="chat-head"><span class="tag green">WhatsApp Business API · 模拟会话</span>' +
      '<span class="chat-phone">' + K.esc(c.whatsapp || c.phone) + '</span></div>' +
      '<div class="chat-box">' + msgs.map(function (m) {
        return '<div class="msg ' + m.side + '"><div class="bubble">' + K.esc(m.text) + '</div>' +
          '<div class="msg-time">' + K.esc(m.side === 'me' ? K.U(c.ownerId).name : c.contact) + ' · ' + m.time + '</div></div>';
      }).join('') + '</div>' +
      '<div class="chat-ai">' +
      '<div class="chat-score"><div><b>' + score + '</b><span>会话质量</span></div>' +
      '<span class="tag ' + (score >= 85 ? 'green' : score >= 75 ? 'amber' : 'gray') + '">' +
      (score >= 85 ? '意向明确' : score >= 75 ? '待推进' : '需跟进') + '</span></div>' +
      '<div class="chat-metrics">' +
      '<div><span>意向度</span><b>' + (score >= 80 ? '高' : '中') + '</b></div>' +
      '<div><span>响应速度</span><b>' + (score >= 82 ? '快' : '一般') + '</b></div>' +
      '<div><span>关键信号</span><b>3 个</b></div>' +
      '</div>' +
      '<div class="chat-evidence"><b>关键信号：</b>主动询价 · 明确数量（12 台）· 要求 IEC 认证<br>' +
      '<b>风险：</b>尚未确认预算区间与最终决策人<br>' +
      '<b>建议下一步：</b>今天发送 datasheet 与认证清单，周五前确认交期并约 15 分钟电话</div>' +
      '</div>';
  }

  function openCustomer(id, withAI) {
    var c = K.find(id);
    if (!c) return;
    var step = c.status === 'unassigned' ? -1 : (c.status === 'won' ? 2 : (c.status === 'opp' ? 1 : (c.status === 'customer' ? 0 : 1)));
    var logs = K.store.logs.filter(function (l) { return l.customerId === c.id; }).slice(0, 8);
    var reasonBox = '';
    if (c.poolReason) reasonBox = '<div class="dl"><h5>维护信息</h5><div class="note-box">维护原因：' + K.esc(c.poolReason) + (c.poolTrigger ? '<br>回流条件：' + K.esc(c.poolTrigger) : '') + '</div></div>';
    if (c.archiveReason) reasonBox = '<div class="dl"><h5>归档信息</h5><div class="note-box">归档原因：' + K.esc(c.archiveReason) + '</div></div>';
    var aiBox = '';
    if (withAI) {
      var advice = {
        '背调': '优先补齐决策人、采购清单与项目时间表，再判断是否转入商机',
        '讨论需求': '本周内确认采购清单、用量与决策链，约定下一次沟通时间',
        '售前询价': '3 天内给出选型建议与初步价格区间，确认技术对接人',
        '确定方案': '推动技术确认，锁定柜体规格、并柜方式与认证要求',
        '报价': '报价后 48 小时跟进，确认比价对象与预算区间',
        '商务推进': '确认付款方式、交期与合同条款，推动签约',
        '已成交': '进入交付跟进，确认安装排期并挖掘复购机会'
      }[c.stage] || '先明确客户当前诉求与下一步时间节点';
      var risk = c.status === 'opp' && K.isOverdue(c)
        ? '已超过 ' + c.tier + ' 天档，建议延期、重新分配或归档'
        : (c.status === 'opp' && K.pct(c) >= 70 ? '生命周期已用 ' + K.pct(c) + '%，存在逾期风险' : '跟进节奏正常');
      aiBox = '<div class="note-box">' +
        (c.match ? '行业匹配度 <b>' + c.match + '</b> / 100 · 客户评级 <b>' + c.rating + '</b> 级<br>' : '') +
        '<b>建议动作：</b>' + advice + '<br><b>风险提示：</b>' + risk + '</div>';
    }

    var entBody = '<dl class="kv">' +
      '<dt>公司名称</dt><dd>' + K.esc(c.company) + '</dd>' +
      '<dt>国家</dt><dd>' + K.esc(c.country) + '</dd>' +
      '<dt>行业</dt><dd>' + K.esc(c.industry) + '</dd>' +
      '<dt>客户来源</dt><dd>' + K.esc(c.source) + '</dd>' +
      '<dt>业务员</dt><dd>' + (c.ownerId ? K.U(c.ownerId).name : '<span class="muted">待分派</span>') + '</dd>' +
      (c.status !== 'unassigned' ? '<dt>生命周期档位</dt><dd>' + (c.tier ? c.tier + ' 天档（组长设定）' : '—') +
        (c.dispatchedAt ? ' · 派发于 ' + K.fmtFull(c.dispatchedAt) : '') + '</dd>' : '') +
      '<dt>发现时间</dt><dd>' + K.fmtFull(c.discoveredAt) + '</dd>' +
      '<dt>更新时间</dt><dd>' + K.fmtFull(c.updatedAt) + '</dd>' +
      '</dl>';
    var contactBody = '<dl class="kv">' +
      '<dt>联系人</dt><dd>' + K.esc(c.contact) + '</dd>' +
      '<dt>邮箱</dt><dd>' + K.esc(c.email) + '</dd>' +
      '<dt>电话</dt><dd>' + K.esc(c.phone) + '</dd>' +
      '<dt>WhatsApp</dt><dd>' + K.esc(c.whatsapp || '—') + '</dd>' +
      '<dt>LinkedIn</dt><dd>' + K.esc(c.linkedin || '—') + '</dd>' +
      '</dl>';
    var oppBody = '';
    if (c.status === 'opp' || c.status === 'won') {
      oppBody = '<dl class="kv">' +
        '<dt>跟进阶段</dt><dd>' + c.stage + '</dd>' +
        '<dt>生命周期</dt><dd>' + (c.lifecycleStart ? ('第 ' + K.elapsed(c) + ' 天 / ' + c.tier + ' 天 · 起始 ' + K.fmtFull(c.lifecycleStart)) : '—') + '</dd>' +
        '<dt>行业匹配度</dt><dd>' + c.match + ' / 100 · ' + c.rating + ' 级</dd>' +
        '<dt>转入原因</dt><dd>' + K.esc(c.transferReason || '—') + '</dd>' +
        (c.status === 'won' ? '<dt>成交信息</dt><dd>' + K.esc(c.amount || '—') + ' · ' + K.esc(c.orderNo || '—') + ' · ' + K.fmtFull(c.wonAt) + '</dd>' : '') +
        '</dl>';
    }

    var tab = function (id, title, body, active) {
      return { id: id, title: title, body: body, active: active };
    };
    var tabs = [
      tab('ent', '企业信息', entBody, true),
      tab('contact', '联系方式', contactBody, false)
    ];
    if (oppBody) tabs.push(tab('opp', '商机信息', oppBody, false));
    if (withAI) {
      tabs.push(tab('ai', 'AI 客户研判', aiBox, false));
      tabs.push(tab('chat', 'WhatsApp 聊天', chatBlock(c), false));
    }

    var html = '<div class="drawer-head"><div><h3>' + K.esc(c.company) + '</h3>' +
      '<div class="sub">' + K.esc(c.country) + ' · ' + K.esc(c.industry) + '</div>' +
      '<div style="margin-top:7px;display:flex;gap:6px;flex-wrap:wrap">' + K.statusTag(c) + K.sourceTag(c.source) + (c.status === 'opp' ? '<span class="tag gray">' + c.stage + '</span>' : '') + '</div></div>' +
      '<button class="close-x" id="drawerClose">×</button></div>' +
      '<div class="drawer-body">' +
      '<div class="steps">' +
      '<div class="step ' + (step >= 0 ? 'done' : '') + '">背调</div>' +
      '<div class="step ' + (step === 1 ? 'now' : step > 1 ? 'done' : '') + '">商机推进</div>' +
      '<div class="step ' + (step === 2 ? 'now' : '') + '">已成交</div>' +
      '</div>' +
      '<div class="dtabs">' + tabs.map(function (t) {
        return '<button type="button" class="dtab' + (t.active ? ' active' : '') + '" data-tab="' + t.id + '">' + t.title + '</button>';
      }).join('') + '</div>' +
      '<div class="dpanes">' + tabs.map(function (t) {
        return '<div class="dpane' + (t.active ? ' on' : '') + '" data-pane="' + t.id + '">' + t.body + '</div>';
      }).join('') + '</div>' +
      reasonBox +
      '<div class="dl"><h5>最近跟进</h5><div class="note-box">最近联系：' + (c.lastContact ? K.fmtFull(c.lastContact) : '暂无') +
      '<br>下一步动作：' + K.esc(c.nextAction || '—') + '</div></div>' +
      '<div class="dl"><h5>操作与跟进记录</h5><div class="log">' +
      (logs.length ? logs.map(function (l) {
        return '<div class="log-item"><b>' + K.esc(l.who) + '</b> · ' + K.fmt(l.at) + '<br>' + K.esc(l.text) + '</div>';
      }).join('') : '<div class="log-item">暂无记录</div>') +
      '</div></div></div>';

    var d = document.getElementById('drawer');
    d.innerHTML = html;
    d.classList.add('on');
    document.getElementById('mask').classList.add('on');
    document.getElementById('drawerClose').onclick = closeDrawer;
    Array.prototype.forEach.call(d.querySelectorAll('.dtab'), function (t) {
      t.onclick = function () {
        Array.prototype.forEach.call(d.querySelectorAll('.dtab'), function (x) { x.classList.remove('active'); });
        Array.prototype.forEach.call(d.querySelectorAll('.dpane'), function (x) { x.classList.remove('on'); });
        t.classList.add('active');
        var pane = d.querySelector('.dpane[data-pane="' + t.getAttribute('data-tab') + '"]');
        if (pane) pane.classList.add('on');
      };
    });
  }
  function closeDrawer() {
    document.getElementById('drawer').classList.remove('on');
    document.getElementById('mask').classList.remove('on');
  }
  window.closeDrawer = closeDrawer;

  /* ================= 商机操作 ================= */
  W['change-stage'] = function (id) {
    var c = K.find(id);
    if (K.isOverdue(c) && !K.isLeader()) { K.toast('商机已逾期，组员只读，请联系组长'); return; }
    var opts = K.stages.slice(0, 5).map(function (s) {
      return '<option ' + (s === c.stage ? 'selected' : '') + '>' + s + '</option>';
    }).join('');
    K.openModal({
      title: '修改跟进阶段',
      sub: c.company + ' · 当前阶段：' + c.stage,
      body: '<div class="form-row"><label>目标阶段<em>*</em></label><select name="stage">' + opts + '</select></div>' +
        '<div class="form-row"><label>下一步动作<em>*</em></label><textarea name="next" placeholder="如：周五前把正式报价单发给采购，并确认交期"></textarea></div>' +
        '<div class="form-hint">阶段变更需二次确认；下一步动作会写回客户档案，作为下次跟进检查项。</div>',
      confirmText: '下一步',
      onSubmit: function (f) {
        var target = f.stage.value;
        var next = f.next.value.trim();
        if (target === c.stage) return '请选择新的阶段';
        if (!next) return '请填写下一步动作，避免阶段变更没有后续动作';
        setTimeout(function () {
          K.confirmBox('二次确认', '确认将 <b>' + K.esc(c.company) + '</b> 的阶段从「' + c.stage + '」修改为「' + target + '」？<br>下一步动作：' + K.esc(next), '确认变更', function () {
            c.stage = target;
            c.nextAction = next;
            K.touch(c);
            K.addLog(id, '跟进阶段更新为「' + target + '」，下一步：' + next);
            K.save(); K.render(); K.toast('阶段已更新为 ' + target);
          });
        }, 120);
        return true;
      }
    });
  };

  W['reassign'] = function (id) {
    if (!K.isLeader()) { K.toast('仅组长可重新分配'); return; }
    var c = K.find(id);
    var members = K.users.filter(function (u) { return u.role === 'member'; });
    K.openModal({
      title: '重新分配商机',
      sub: c.company + ' · 重新分配不改变生命周期计时',
      body: '<div class="form-row"><label>新负责人<em>*</em></label><select name="owner">' +
        members.map(function (m) { return '<option value="' + m.id + '" ' + (c.ownerId === m.id ? 'selected' : '') + '>' + m.name + '</option>'; }).join('') +
        '</select></div><div class="form-hint">如需退回客户池重新派发，请使用「客户归档」或联系管理员。</div>',
      confirmText: '确认分配',
      onSubmit: function (f) {
        var o = f.owner.value;
        if (o === c.ownerId) return '请选择新的负责人';
        c.ownerId = o; K.touch(c);
        K.addLog(id, '商机重新分配给 ' + K.U(o).name);
        K.save(); K.render(); K.toast('已重新分配给 ' + K.U(o).name);
        return true;
      }
    });
  };

  W['extend'] = function (id) {
    if (!K.isLeader()) { K.toast('仅组长可延期下档'); return; }
    var c = K.find(id);
    var next = K.tiers.filter(function (t) { return t > c.tier; });
    K.openModal({
      title: '延期下档',
      sub: c.company + ' · 当前 ' + c.tier + ' 天档，已用 ' + K.elapsed(c) + ' 天',
      body: (next.length
        ? '<div class="form-row"><label>延期至<em>*</em></label><select name="tier">' +
          next.map(function (t) { return '<option value="' + t + '">' + t + ' 天档</option>'; }).join('') + '</select></div>'
        : '<div class="form-row"><label>延期至<em>*</em></label><select name="tier"><option value="' + c.tier + '">保持 ' + c.tier + ' 天档（重新计时）</option></select></div>') +
        '<div class="form-row"><label>延期依据</label><textarea name="note" placeholder="如：客户内部审批延后，已确认下月启动"></textarea></div>' +
        '<div class="form-hint">延期后生命周期从今天重新计时，无需填写必填原因。</div>',
      confirmText: '确认延期',
      onSubmit: function (f) {
        var t = parseInt(f.tier.value, 10);
        var note = f.note.value.trim();
        c.tier = t;
        c.lifecycleStart = new Date().toISOString();
        c.alertClosed = false;
        K.touch(c);
        K.addLog(id, '延期至 ' + t + ' 天档，生命周期重新计时' + (note ? '：' + note : ''));
        K.save(); K.render(); K.toast('已延期至 ' + t + ' 天档');
        return true;
      }
    });
  };

  W['archive'] = function (id) {
    if (!K.isLeader()) { K.toast('仅组长可归档'); return; }
    var c = K.find(id);
    K.openModal({
      title: '客户归档',
      sub: c.company + ' · 归档后进入客户归档模块，可做丢单分析',
      body: '<div class="form-row"><label>归档原因<em>*</em></label><textarea name="reason" placeholder="请填写丢单或关闭原因"></textarea></div>' +
        '<div class="form-row"><label>原因分类</label><select name="cat">' +
        ['价格不匹配', '交期不满足', '认证/品质不达标', '客户选择竞品', '项目取消', '客户失联', '其他'].map(function (s) { return '<option>' + s + '</option>'; }).join('') + '</select></div>',
      confirmText: '确认归档',
      danger: true,
      onSubmit: function (f) {
        var r = f.reason.value.trim();
        if (!r) return '请填写归档原因';
        c.status = 'archived';
        c.archiveReason = f.cat.value + '：' + r;
        c.archivedAt = new Date().toISOString();
        c.alertClosed = true;
        K.touch(c);
        K.addLog(id, '客户归档（' + f.cat.value + '）：' + r);
        K.save(); K.render(); K.toast('已归档');
        return true;
      }
    });
  };

  W['pool-from-opp'] = function (id) {
    var c = K.find(id);
    if (K.isOverdue(c) && !K.isLeader()) { K.toast('商机已逾期，组员只读，请联系组长处置'); return; }
    K.openModal({
      title: '转入维护池',
      sub: c.company + ' · 转入后退出有效商机统计',
      body: '<div class="form-row"><label>维护原因<em>*</em></label><textarea name="reason" placeholder="如：客户暂无采购计划，约定季度末再次触达"></textarea></div>' +
        '<div class="form-row"><label>回流触发条件</label><input name="trigger" placeholder="如：季度末 / 新项目启动"></div>',
      confirmText: '确认转入',
      onSubmit: function (f) {
        var r = f.reason.value.trim();
        if (!r) return '请填写维护原因';
        c.status = 'pool';
        c.poolReason = r;
        c.poolTrigger = f.trigger.value.trim();
        c.poolAt = new Date().toISOString();
        c.alertClosed = true;
        K.touch(c);
        K.addLog(id, '转入维护池，原因：' + r);
        K.save(); K.render(); K.toast('已转入维护池');
        return true;
      }
    });
  };

  W['deal'] = function (id) {
    if (K.isOverdue(K.find(id)) && !K.isLeader()) { K.toast('商机已逾期，请联系组长处置'); return; }
    var c = K.find(id);
    K.openModal({
      title: '确认成交',
      sub: c.company + ' · 成交后进入已成交客户模块，并同步孚盟订单',
      body: '<div class="form-grid"><div class="form-row"><label>成交金额</label><input name="amount" placeholder="如：€ 42,900"></div>' +
        '<div class="form-row"><label>孚盟订单号</label><input name="orderNo" placeholder="如：SO-2026-1183"></div></div>' +
        '<div class="form-hint">提交后商机阶段自动变为「已成交」，生命周期停止计时。</div>',
      confirmText: '确认成交',
      onSubmit: function (f) {
        c.status = 'won';
        c.stage = '已成交';
        c.wonAt = new Date().toISOString();
        c.amount = f.amount.value.trim();
        c.orderNo = f.orderNo.value.trim();
        K.touch(c);
        K.addLog(id, '商机成交' + (c.amount ? '，金额 ' + c.amount : ''));
        K.save(); K.render(); K.toast('已标记成交');
        return true;
      }
    });
  };

  W['activate'] = function (id) {
    var c = K.find(id);
    K.confirmBox('激活商机', '将 <b>' + K.esc(c.company) + '</b> 重新转入有效商机，生命周期从今天重新计时。', '确认激活', function () {
      c.status = 'opp';
      c.lifecycleStart = new Date().toISOString();
      c.tier = c.tier || 7;
      c.alertClosed = false;
      K.touch(c);
      K.addLog(id, '从维护池激活商机，生命周期重新计时');
      K.save(); K.render(); K.toast('已激活商机');
    });
  };

  W['reactivate'] = function (id) {
    if (!K.isLeader()) { K.toast('仅组长可重新激活归档客户'); return; }
    var c = K.find(id);
    K.confirmBox('重新激活商机', '将 <b>' + K.esc(c.company) + '</b> 重新转入有效商机，生命周期从今天重新计时。', '确认激活', function () {
      c.status = 'opp';
      c.lifecycleStart = new Date().toISOString();
      c.tier = c.tier || 7;
      c.alertClosed = false;
      c.archiveReason = '';
      c.archivedAt = '';
      K.touch(c);
      K.addLog(id, '从客户归档重新激活为有效商机，生命周期重新计时');
      K.save(); K.render(); K.toast('已重新激活为有效商机');
    });
  };

  W['close-alert'] = function (id) {
    var c = K.find(id);
    c.alertClosed = true;
    K.save(); K.render(); K.toast('已关闭该条逾期提示');
  };

  /* ---------- 商机管道 ---------- */
  function pipeCustomers() {
    var st = K.state;
    return K.store.customers.filter(function (c) {
      if (c.deleted || c.status === 'unassigned') return false;
      if (st.scope !== 'team' && c.ownerId !== st.userId) return false;
      if (st.scope === 'team' && st.owner && c.ownerId !== st.owner) return false;
      return true;
    });
  }

  function canDrag(c) {
    if (c.status === 'pool' || c.status === 'won') return false;
    if (K.isLeader()) return true;
    if (c.ownerId !== K.state.userId) return false;
    if (c.status === 'opp' && K.isOverdue(c)) return false;
    return true;
  }

  function kcard(c, showStage) {
    var team = K.state.scope === 'team';
    var life = '';
    if (c.status === 'opp' && c.lifecycleStart) {
      life = '<div class="klife ' + K.band(K.elapsed(c)) + '"><i style="width:' + K.pct(c) + '%"></i></div>' +
        '<div class="k-days">第 ' + K.elapsed(c) + ' / ' + c.tier + ' 天' + (K.isOverdue(c) ? ' · 逾期' : '') + '</div>';
    } else if (c.status === 'won') {
      life = '<div class="k-days">成交 ' + K.fmt(c.wonAt) + '</div>';
    }
    var stageTag = showStage && c.stage ? '<span class="tag blue">' + c.stage + '</span>' : '';
    var ownerTag = team ? '<span class="tag gray">' + K.esc(K.U(c.ownerId).name) + '</span>' : '';
    return '<div class="kcard' + (canDrag(c) ? '' : ' locked') + '"' +
      (canDrag(c) ? ' draggable="true"' : '') +
      ' data-id="' + c.id + '" data-ai="1" data-open="' + c.id + '">' +
      '<div class="k-company">' + K.esc(c.company) + '</div>' +
      '<div class="k-meta">' + K.esc(c.country) + ' · ' + K.esc(c.contact) + '</div>' +
      '<div class="k-tags">' + stageTag + K.sourceTag(c.source) + (c.rating ? K.ratingTag(c.rating) : '') +
      (c.tier ? '<span class="tag gray">' + c.tier + ' 天档</span>' : '') + ownerTag + '</div>' +
      (c.poolReason ? '<div class="k-reason">维护原因：' + K.esc(c.poolReason) + '</div>' : '') +
      life +
      '<div class="k-foot"><span>' + (c.match ? '匹配 ' + c.match : (c.wonAt ? '已成交' : (c.status === 'pool' ? '维护中' : '待背调'))) + '</span>' +
      '<span class="k-open">详情 →</span></div>' +
      (c.status === 'opp' && K.isOverdue(c) && !K.isLeader() ? '<div class="k-lock">逾期客户 · 仅组长可拖拽</div>' : '') +
      '</div>';
  }

  function pipeCol(title, list, opts) {
    opts = opts || {};
    return '<div class="kanban-col' + (opts.wide ? ' wide' : '') + '"' + (opts.stage ? ' data-stage="' + opts.stage + '"' : '') + '>' +
      '<div class="kanban-head"><span>' + title + '</span><em>' + list.length + '</em></div>' +
      (opts.filter || '') +
      '<div class="kanban-body">' +
      (list.length ? list.map(function (c) { return kcard(c, opts.showStage); }).join('') :
        '<div class="kanban-empty">' + (opts.empty || '拖拽客户到此阶段') + '</div>') +
      '</div></div>';
  }

  function viewKimmo() {
    var st = K.state;
    var leader = K.isLeader();
    var team = st.scope === 'team';
    var all = pipeCustomers();
    var customers = all.filter(function (c) { return c.status === 'customer'; });
    var opps = all.filter(function (c) { return c.status === 'opp' && !K.isOverdue(c); });
    var overdue = all.filter(function (c) { return c.status === 'opp' && K.isOverdue(c); });
    var pool = all.filter(function (c) { return c.status === 'pool'; });
    var won = all.filter(function (c) { return c.status === 'won'; });

    var shownOpps = st.oppFilter ? opps.filter(function (c) { return c.stage === st.oppFilter; }) : opps;
    var oppFilterHtml = '<div class="pipe-filter"><select id="oppStageFilter"><option value="">全部商机阶段</option>' +
      K.stages.slice(0, 5).map(function (s) {
        return '<option value="' + s + '" ' + (st.oppFilter === s ? 'selected' : '') + '>' + s + '</option>';
      }).join('') + '</select></div>';

    var ownerHtml = '';
    if (leader && team) {
      ownerHtml = '<select id="pipeOwner"><option value="">全部业务员</option>' +
        K.users.map(function (u) {
          return '<option value="' + u.id + '" ' + (st.owner === u.id ? 'selected' : '') + '>' +
            u.name + (u.role === 'leader' ? '（组长）' : '') + '</option>';
        }).join('') + '</select>';
    }

    return '<div class="page-head"><div class="desc">' +
      (team ? '团队管道：可切换业务员查看其管道并直接拖拽管理；逾期列仅组长可拖拽' :
        '我的商机管道：拖拽推进阶段，点击卡片查看完整信息与 AI 研判') +
      '</div><div class="page-actions">' + ownerHtml +
      '<span class="tag gray">' + (all.length) + ' 个客户</span></div></div>' +
      '<div class="kanban">' +
      pipeCol('背调', customers, { stage: '背调', empty: '暂无背调客户' }) +
      pipeCol('商机阶段', shownOpps, {
        stage: '__opp__', wide: true, showStage: !st.oppFilter,
        filter: oppFilterHtml,
        empty: st.oppFilter ? '该阶段暂无客户' : '拖拽客户到此推进商机'
      }) +
      pipeCol('维护池', pool, { empty: '维护池暂无客户' }) +
      pipeCol('逾期预警', overdue, { empty: '暂无逾期客户' }) +
      pipeCol('已成交', won, { stage: '已成交', empty: '暂无成交客户' }) +
      '</div>';
  }

  /* expose views */
  window.KULON_VIEWS = { viewOpps: viewOpps, viewPool: viewPool, viewOverdue: viewOverdue, viewWon: viewWon, viewArchive: viewArchive, viewKimmo: viewKimmo };
  window.openCustomer = openCustomer;
})();

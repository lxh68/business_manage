/* KULON 商机管理原型 - 演示数据 */
window.KULON_USERS = [
  { id: 'u1', name: '陈志强', role: 'leader', short: '陈', title: '组长' },
  { id: 'u2', name: '林小雨', role: 'member', short: '林', title: '组员' },
  { id: 'u3', name: '周凯', role: 'member', short: '周', title: '组员' },
  { id: 'u4', name: '王敏', role: 'member', short: '王', title: '组员' }
];

window.KULON_STAGES = ['讨论需求', '售前询价', '确定方案', '报价', '商务推进', '已成交'];
window.KULON_TIERS = [3, 7, 15, 30, 60];

function kd(days, hour) {
  var d = new Date();
  d.setDate(d.getDate() - days);
  if (hour !== undefined) d.setHours(hour, 20, 0, 0);
  return d.toISOString();
}

window.KULON_SEED = [
  {
    id: 'c01', company: 'Schaltschrankbau GmbH', country: '德国', contact: 'M. Hoffmann',
    email: 'info@schaltschrankbau.de', industry: '工业自动化 / 控制柜', phone: '+49 521 304 1180',
    whatsapp: '+49 151 2233 8801', linkedin: 'linkedin.com/company/schaltschrankbau',
    source: '孚盟老客户', ownerId: 'u2', status: 'opp', stage: '报价', tier: 15,
    match: 86, rating: 'A', transferReason: '已有明确项目，确认采购规格与预算',
    discoveredAt: kd(21), updatedAt: kd(0, 10), dispatchedAt: kd(21), lifecycleStart: kd(12),
    lastContact: kd(0, 9), nextAction: '客户比价中，周五前确认目标价', amount: ''
  },
  {
    id: 'c02', company: 'SIMPEX EGA GmbH', country: '德国', contact: 'F. Wagner',
    email: 'f.wagner@simpex-ega.de', industry: '电力设备贸易', phone: '+49 611 882 340',
    whatsapp: '+49 160 774 5210', linkedin: 'linkedin.com/company/simpex-ega',
    source: 'AI获客', ownerId: 'u2', status: 'opp', stage: '讨论需求', tier: 7,
    match: 78, rating: 'B', transferReason: '回复邮件明确询问交期与最小起订量',
    discoveredAt: kd(9), updatedAt: kd(1, 16), dispatchedAt: kd(8), lifecycleStart: kd(5),
    lastContact: kd(1, 15), nextAction: '补齐年用量与认证要求', amount: ''
  },
  {
    id: 'c03', company: 'Wied Industrieautomation', country: '德国', contact: 'A. Braun',
    email: 'braun@wied-ia.de', industry: '工业自动化', phone: '+49 231 556 778',
    whatsapp: '+49 171 998 4420', linkedin: 'linkedin.com/company/wied-ia',
    source: '孚盟老客户', ownerId: 'u3', status: 'opp', stage: '商务推进', tier: 30,
    match: 91, rating: 'A', transferReason: '老客户新产线，预算已批复',
    discoveredAt: kd(34), updatedAt: kd(0, 11), dispatchedAt: kd(34), lifecycleStart: kd(24),
    lastContact: kd(0, 10), nextAction: '付款方式 30% 预付待财务确认', amount: ''
  },
  {
    id: 'c04', company: 'Trune Electronic', country: '美国', contact: 'J. Miller',
    email: 'j.miller@trune-electronic.com', industry: '电子制造服务', phone: '+1 408 552 7710',
    whatsapp: '+1 408 220 9981', linkedin: 'linkedin.com/company/trune',
    source: 'AI获客', ownerId: 'u3', status: 'opp', stage: '售前询价', tier: 3,
    match: 72, rating: 'B', transferReason: '官网询盘，已提供规格书',
    discoveredAt: kd(7), updatedAt: kd(2, 14), dispatchedAt: kd(7), lifecycleStart: kd(4),
    lastContact: kd(2, 13), nextAction: '等待工厂回复交期', amount: '', alertClosed: false
  },
  {
    id: 'c05', company: 'Aanvi Support', country: '印度', contact: 'R. Sharma',
    email: 'r.sharma@aanvisupport.in', industry: '电气分销', phone: '+91 22 4890 3320',
    whatsapp: '+91 982 771 0944', linkedin: 'linkedin.com/company/aanvi',
    source: 'AI获客', ownerId: 'u2', status: 'opp', stage: '确定方案', tier: 7,
    match: 65, rating: 'C', transferReason: '询盘明确，但目标价偏低',
    discoveredAt: kd(12), updatedAt: kd(3, 12), dispatchedAt: kd(11), lifecycleStart: kd(8),
    lastContact: kd(3, 11), nextAction: '物流方案对比，确认是否接受拼柜', amount: '', alertClosed: false
  },
  {
    id: 'c06', company: 'Lumina Lighting', country: '波兰', contact: 'K. Nowak',
    email: 'k.nowak@lumina.pl', industry: '照明设备', phone: '+48 22 334 8890',
    whatsapp: '+48 512 660 781', linkedin: 'linkedin.com/company/lumina-lighting',
    source: '孚盟老客户', ownerId: 'u4', status: 'customer', stage: '背调',
    match: 0, rating: '', tier: 7, transferReason: '', discoveredAt: kd(2), updatedAt: kd(0, 9),
    dispatchedAt: kd(2), lifecycleStart: '', lastContact: kd(0, 8), nextAction: '完成背调表，联系采购负责人', amount: ''
  },
  {
    id: 'c07', company: 'Nordic Panel AB', country: '瑞典', contact: 'E. Lindqvist',
    email: 'erik@nordicpanel.se', industry: '配电柜制造', phone: '+46 8 556 7710',
    whatsapp: '+46 70 442 3318', linkedin: 'linkedin.com/company/nordic-panel',
    source: 'AI获客', ownerId: 'u4', status: 'customer', stage: '背调',
    match: 0, rating: '', tier: 15, transferReason: '', discoveredAt: kd(1), updatedAt: kd(0, 10),
    dispatchedAt: kd(1), lifecycleStart: '', lastContact: '', nextAction: '首次联系，确认采购品类', amount: ''
  },
  {
    id: 'c08', company: 'PT Sinar Elektrik', country: '印尼', contact: 'D. Santoso',
    email: 'd.santoso@sinarelektrik.co.id', industry: '电气工程', phone: '+62 21 5567 2210',
    whatsapp: '+62 811 887 442', linkedin: 'linkedin.com/company/sinar-elektrik',
    source: '孚盟老客户', ownerId: 'u2', status: 'pool', stage: '讨论需求',
    match: 69, rating: 'C', transferReason: '', poolReason: '暂无采购计划，约定季度末再次触达',
    discoveredAt: kd(40), updatedAt: kd(15), dispatchedAt: kd(40), lifecycleStart: kd(30),
    lastContact: kd(15), nextAction: '季度末回访', amount: ''
  },
  {
    id: 'c09', company: 'Helios Automation', country: '西班牙', contact: 'P. García',
    email: 'p.garcia@helios-auto.es', industry: '工业自动化', phone: '+34 91 556 2201',
    whatsapp: '+34 622 118 993', linkedin: 'linkedin.com/company/helios-automation',
    source: 'AI获客', ownerId: 'u2', status: 'pool', stage: '售前询价',
    match: 58, rating: 'C', transferReason: '', poolReason: '客户项目推迟至明年，先保持触达',
    discoveredAt: kd(28), updatedAt: kd(9), dispatchedAt: kd(28), lifecycleStart: kd(20),
    lastContact: kd(9), nextAction: '发送新品资料', amount: ''
  },
  {
    id: 'c10', company: 'Volt Haus GmbH', country: '德国', contact: 'T. Neumann',
    email: 't.neumann@volthaus.de', industry: '电气批发', phone: '+49 40 556 7781',
    whatsapp: '+49 162 447 2290', linkedin: 'linkedin.com/company/volt-haus',
    source: 'AI获客', ownerId: 'u3', status: 'won', stage: '已成交',
    match: 88, rating: 'A', tier: 30, transferReason: '需求明确，已确认年度框架',
    discoveredAt: kd(45), updatedAt: kd(6), dispatchedAt: kd(45), lifecycleStart: kd(36),
    lastContact: kd(6), nextAction: '', amount: '€ 86,400', wonAt: kd(6), orderNo: 'SO-2026-1183'
  },
  {
    id: 'c11', company: 'Brightline GmbH', country: '德国', contact: 'S. Keller',
    email: 'keller@brightline-gmbh.de', industry: '照明工程', phone: '+49 711 229 8830',
    whatsapp: '+49 176 552 9910', linkedin: 'linkedin.com/company/brightline',
    source: '孚盟老客户', ownerId: 'u3', status: 'won', stage: '已成交',
    match: 82, rating: 'A', tier: 30, transferReason: '老客户复购，已签合同',
    discoveredAt: kd(52), updatedAt: kd(11), dispatchedAt: kd(52), lifecycleStart: kd(40),
    lastContact: kd(11), nextAction: '', amount: '€ 42,900', wonAt: kd(11), orderNo: 'SO-2026-1106'
  },
  {
    id: 'c12', company: 'Meridian Switchgear', country: '英国', contact: 'D. Whitfield',
    email: 'd.whitfield@meridianswitch.co.uk', industry: '开关设备', phone: '+44 20 7946 2210',
    whatsapp: '+44 7700 118 442', linkedin: 'linkedin.com/company/meridian-switchgear',
    source: '孚盟老客户', ownerId: 'u4', status: 'archived', stage: '报价',
    match: 74, rating: 'B', tier: 30, transferReason: '老客户扩产项目',
    archiveReason: '价格高于目标 12%，客户选择本地供应商',
    discoveredAt: kd(38), updatedAt: kd(13), dispatchedAt: kd(38), lifecycleStart: kd(30),
    lastContact: kd(14), nextAction: '', amount: '', archivedAt: kd(13)
  },
  {
    id: 'c13', company: 'Kanto Denki', country: '日本', contact: 'H. Sato',
    email: 'sato@kanto-denki.co.jp', industry: '电子元件', phone: '+81 3 5567 8890',
    whatsapp: '', linkedin: 'linkedin.com/company/kanto-denki',
    source: 'AI获客', ownerId: 'u4', status: 'archived', stage: '讨论需求',
    match: 52, rating: 'C', tier: 7, transferReason: '官网询盘',
    archiveReason: '认证要求无法满足，项目取消',
    discoveredAt: kd(26), updatedAt: kd(18), dispatchedAt: kd(26), lifecycleStart: kd(22),
    lastContact: kd(19), nextAction: '', amount: '', archivedAt: kd(18)
  },
  {
    id: 'c14', company: 'Delta Panel FZE', country: '阿联酋', contact: 'A. Rahman',
    email: 'a.rahman@deltapanel.ae', industry: '配电柜', phone: '+971 4 556 7721',
    whatsapp: '+971 50 442 1180', linkedin: 'linkedin.com/company/delta-panel',
    source: '孚盟老客户', ownerId: 'u4', status: 'customer', stage: '背调',
    match: 0, rating: '', tier: 30, transferReason: '', discoveredAt: kd(0, 9), updatedAt: kd(0, 9),
    dispatchedAt: kd(0, 9), lifecycleStart: '', lastContact: '', nextAction: '新派发，3 个工作日内完成首次联系', amount: ''
  },
  {
    id: 'c15', company: 'EcoPower Solutions', country: '意大利', contact: 'L. Bianchi',
    email: 'l.bianchi@ecopower.it', industry: '新能源电气', phone: '+39 02 5567 3310',
    whatsapp: '+39 340 778 1192', linkedin: 'linkedin.com/company/ecopower',
    source: 'AI获客', ownerId: 'u2', status: 'customer', stage: '背调',
    match: 0, rating: '', tier: 7, transferReason: '', discoveredAt: kd(3), updatedAt: kd(1),
    dispatchedAt: kd(3), lifecycleStart: '', lastContact: kd(1), nextAction: '等待客户回复采购清单', amount: ''
  },
  {
    id: 'c16', company: 'Apex Industrial', country: '美国', contact: 'B. Carter',
    email: 'b.carter@apexind.com', industry: '工业设备', phone: '+1 312 445 8890',
    whatsapp: '+1 312 665 2210', linkedin: 'linkedin.com/company/apex-industrial',
    source: '孚盟老客户', ownerId: 'u3', status: 'customer', stage: '背调',
    match: 0, rating: '', tier: 15, transferReason: '', discoveredAt: kd(5), updatedAt: kd(2),
    dispatchedAt: kd(5), lifecycleStart: '', lastContact: kd(2), nextAction: '背调完成，准备判定意向', amount: ''
  },
  {
    id: 'c17', company: 'Rittal Partner Nord', country: '德国', contact: 'M. Peters',
    email: 'm.peters@rittal-partner.de', industry: '控制柜系统', phone: '+49 421 778 220',
    whatsapp: '+49 172 664 1180', linkedin: 'linkedin.com/company/rittal-partner-nord',
    source: '孚盟老客户', ownerId: 'u1', status: 'opp', stage: '讨论需求', tier: 7,
    match: 84, rating: 'A', transferReason: '老客户新增产线，采购负责人已确认需求',
    discoveredAt: kd(10), updatedAt: kd(0, 9), dispatchedAt: kd(10), lifecycleStart: kd(3),
    lastContact: kd(0, 8), nextAction: '确认年用量与首批交期', amount: ''
  },
  {
    id: 'c18', company: 'Elektro Müller', country: '奥地利', contact: 'H. Müller',
    email: 'office@elektro-mueller.at', industry: '电气安装', phone: '+43 1 556 7720',
    whatsapp: '+43 664 118 9920', linkedin: 'linkedin.com/company/elektro-mueller',
    source: 'AI获客', ownerId: 'u1', status: 'customer', stage: '背调',
    match: 0, rating: '', tier: 7, transferReason: '', discoveredAt: kd(4), updatedAt: kd(1),
    dispatchedAt: kd(4), lifecycleStart: '', lastContact: kd(1), nextAction: '组长自领，完成背调后判定意向', amount: ''
  },
  {
    id: 'c19', company: 'Nordlicht Automatisierung', country: '德国', contact: 'J. Winter',
    email: 'j.winter@nordlicht-auto.de', industry: '自动化设备', phone: '+49 40 338 7712',
    whatsapp: '+49 151 228 7740', linkedin: 'linkedin.com/company/nordlicht-automatisierung',
    source: 'AI获客', ownerId: '', status: 'unassigned', stage: '',
    match: 0, rating: '', transferReason: '', discoveredAt: kd(0, 10), updatedAt: kd(0, 10),
    dispatchedAt: '', lifecycleStart: '', lastContact: '', nextAction: '', amount: ''
  },
  {
    id: 'c20', company: 'Svenska Elteknik AB', country: '瑞典', contact: 'A. Lindberg',
    email: 'a.lindberg@svenska-elteknik.se', industry: '电气工程', phone: '+46 8 556 7820',
    whatsapp: '+46 70 442 1190', linkedin: 'linkedin.com/company/svenska-elteknik',
    source: 'AI获客', ownerId: '', status: 'unassigned', stage: '',
    match: 0, rating: '', transferReason: '', discoveredAt: kd(1, 14), updatedAt: kd(1, 14),
    dispatchedAt: '', lifecycleStart: '', lastContact: '', nextAction: '', amount: ''
  },
  {
    id: 'c21', company: 'Bayern Schaltsysteme', country: '德国', contact: 'T. Bauer',
    email: 't.bauer@bayern-schalt.de', industry: '配电柜', phone: '+49 89 442 7710',
    whatsapp: '+49 160 778 2201', linkedin: 'linkedin.com/company/bayern-schaltsysteme',
    source: '孚盟老客户', ownerId: '', status: 'unassigned', stage: '',
    match: 0, rating: '', transferReason: '', discoveredAt: kd(3), updatedAt: kd(3),
    dispatchedAt: '', lifecycleStart: '', lastContact: '', nextAction: '', amount: ''
  },
  {
    id: 'c22', company: 'Hansa Schaltanlagen', country: '德国', contact: 'P. Neumann',
    email: 'p.neumann@hansa-schalt.de', industry: '配电柜', phone: '+49 40 556 8821',
    whatsapp: '+49 152 338 7712', linkedin: 'linkedin.com/company/hansa-schaltanlagen',
    source: '孚盟老客户', ownerId: 'u1', status: 'opp', stage: '售前询价', tier: 15,
    match: 78, rating: 'B', transferReason: '老客户新厂区配电改造，已提供初步清单',
    discoveredAt: kd(12), updatedAt: kd(0, 9), dispatchedAt: kd(12), lifecycleStart: kd(4),
    lastContact: kd(0, 8), nextAction: '整理选型建议与初步价格区间', amount: ''
  },
  {
    id: 'c23', company: 'Alpine Power Systems', country: '瑞士', contact: 'M. Keller',
    email: 'm.keller@alpinepower.ch', industry: '电力系统', phone: '+41 44 556 7720',
    whatsapp: '+41 79 442 1180', linkedin: 'linkedin.com/company/alpine-power',
    source: 'AI获客', ownerId: 'u1', status: 'opp', stage: '确定方案', tier: 30,
    match: 85, rating: 'A', transferReason: '新建数据中心项目，技术方案已进入确认',
    discoveredAt: kd(16), updatedAt: kd(0, 10), dispatchedAt: kd(16), lifecycleStart: kd(8),
    lastContact: kd(0, 9), nextAction: '锁定柜体规格与并柜方案', amount: ''
  },
  {
    id: 'c24', company: 'Copenhagen Elektro', country: '丹麦', contact: 'S. Larsen',
    email: 's.larsen@cph-elektro.dk', industry: '电气安装', phone: '+45 33 556 7710',
    whatsapp: '+45 27 338 9910', linkedin: 'linkedin.com/company/copenhagen-elektro',
    source: '孚盟老客户', ownerId: 'u1', status: 'opp', stage: '报价', tier: 15,
    match: 80, rating: 'A', transferReason: '方案确认完成，客户要求正式报价',
    discoveredAt: kd(20), updatedAt: kd(0, 9), dispatchedAt: kd(20), lifecycleStart: kd(10),
    lastContact: kd(0, 8), nextAction: '48 小时内跟进报价反馈与比价对象', amount: ''
  },
  {
    id: 'c25', company: 'Rotterdam Controls', country: '荷兰', contact: 'J. van Dijk',
    email: 'j.vandijk@rotterdam-controls.nl', industry: '工业控制', phone: '+31 10 556 7720',
    whatsapp: '+31 6 442 1180', linkedin: 'linkedin.com/company/rotterdam-controls',
    source: 'AI获客', ownerId: 'u1', status: 'opp', stage: '商务推进', tier: 30,
    match: 90, rating: 'A', transferReason: '价格与交期已确认，进入合同条款谈判',
    discoveredAt: kd(24), updatedAt: kd(0, 9), dispatchedAt: kd(24), lifecycleStart: kd(14),
    lastContact: kd(0, 8), nextAction: '确认付款方式与首批交期', amount: ''
  },
  {
    id: 'c26', company: 'Vienna Automation', country: '奥地利', contact: 'F. Gruber',
    email: 'f.gruber@vienna-auto.at', industry: '自动化设备', phone: '+43 1 556 8830',
    whatsapp: '+43 664 338 7720', linkedin: 'linkedin.com/company/vienna-automation',
    source: '孚盟老客户', ownerId: 'u1', status: 'won', stage: '已成交', tier: 30,
    match: 88, rating: 'A', transferReason: '框架协议签订，首批订单已确认',
    discoveredAt: kd(30), updatedAt: kd(2), dispatchedAt: kd(30), lifecycleStart: kd(26),
    lastContact: kd(2), nextAction: '交付跟进，确认安装排期', amount: '€ 86,400', wonAt: kd(2)
  }
];

window.KULON_SEED_LOGS = [
  { id: 'l1', customerId: 'c01', at: kd(0, 10), who: '林小雨', text: '跟进阶段更新为「报价」，已发送正式报价单' },
  { id: 'l2', customerId: 'c01', at: kd(2, 15), who: '陈志强', text: '组长陪访，确认客户决策人为采购总监' },
  { id: 'l3', customerId: 'c02', at: kd(1, 16), who: '林小雨', text: '首次沟通完成，客户询问交期与 MOQ' },
  { id: 'l4', customerId: 'c03', at: kd(0, 11), who: '周凯', text: '商务推进：付款方式进入财务确认' },
  { id: 'l5', customerId: 'c04', at: kd(2, 14), who: '周凯', text: '售前询价：等待工厂回复交期' },
  { id: 'l6', customerId: 'c05', at: kd(3, 12), who: '林小雨', text: '确定方案：对比整柜与拼柜物流成本' }
];

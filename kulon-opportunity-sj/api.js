/* KULON 商机管理 · 后端接口与身份上下文 */
(function () {
  'use strict';

  var BASE = '';

  function query(name) {
    var m = new RegExp('[?&]' + name + '=([^&]*)').exec(location.search);
    return m ? decodeURIComponent(m[1]) : '';
  }

  function cleanTicketFromUrl() {
    if (location.search.indexOf('ticket=') < 0) return;
    var q = location.search
      .replace(/([?&])ticket=[^&]*&?/, '$1')
      .replace(/[?&]$/, '');
    if (q === '?' || q === '&') q = '';
    history.replaceState(null, '', location.pathname + q + location.hash);
  }

  async function request(path, options) {
    options = options || {};
    var isForm = options.body instanceof FormData;
    var res = await fetch(BASE + path, {
      method: options.method || 'GET',
      credentials: 'same-origin',
      headers: isForm ? {} : { 'Content-Type': 'application/json' },
      body: isForm ? options.body : (options.body ? JSON.stringify(options.body) : undefined)
    });
    var text = await res.text();
    var data = null;
    try { data = text ? JSON.parse(text) : null; } catch (e) { data = text; }
    if (!res.ok) {
      var msg;
      if (data && typeof data.detail === 'string') {
        msg = data.detail;
      } else if (data && Array.isArray(data.detail) && data.detail[0]) {
        msg = data.detail[0].msg || data.detail[0].message || '请求参数有误';
      } else {
        msg = (data && data.message) || ('请求失败 HTTP ' + res.status);
      }
      var err = new Error(msg);
      err.status = res.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  async function context() {
    var params = [];
    var ticket = query('ticket');
    if (ticket) params.push('ticket=' + encodeURIComponent(ticket));
    else {
      var dev = query('dev_user');
      if (dev) params.push('dev_user=' + encodeURIComponent(dev));
    }
    var ctx = await request('/api/auth/context' + (params.length ? '?' + params.join('&') : ''));
    if (ticket) cleanTicketFromUrl();
    return ctx;
  }

  window.KULON_API = {
    context: context,
    request: request,
    customers: function () { return request('/api/customers'); },
    opportunities: function (scope) {
      return request('/api/opportunities?scope=' + encodeURIComponent(scope || 'mine'));
    },
    users: function () { return request('/api/users'); },
    analyze: function (payload) {
      return request('/api/ai/customer-analysis', { method: 'POST', body: payload });
    },
    uploadEvidence: function (oppId, file, stage) {
      var fd = new FormData();
      fd.append('file', file);
      if (stage) fd.append('stage', stage);
      return request('/api/opportunities/' + oppId + '/evidence', { method: 'POST', body: fd });
    },
    logout: function () { return request('/api/auth/logout', { method: 'POST' }); }
  };
})();

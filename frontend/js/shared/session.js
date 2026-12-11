// Session guard for every logged-in page: window.QA.session
// - asks the backend who is logged in (GET /auth/me) before showing the page
// - sends visitors without a valid session to the login page
// - fills the sidebar profile, handles logout and expired sessions
// - keeps the "Not connected / Connected" status pill in the top bar up to date
(function () {
  'use strict';

  var SEEN_KEY = 'qa_session_seen';       // sessionStorage flag, only used to say "expired" vs "please log in"
  var COMPANY_KEY = 'qa_active_company';  // id of the company the user is working with (not a secret)

  var root = document.documentElement;
  var api = window.QA && window.QA.api;
  var state = { user: null, companies: null };
  var resolveReady;
  var ready = new Promise(function (resolve) { resolveReady = resolve; });
  var redirecting = false;

  // Hide the page until the backend has confirmed the session (no flash of protected content)
  root.classList.add('qa-auth-pending');
  var style = document.createElement('style');
  style.textContent =
    'html.qa-auth-pending body{visibility:hidden}' +
    '.qa-server-down{position:fixed;inset:0;z-index:9999;display:flex;align-items:center;justify-content:center;' +
    'background:var(--qa-page,#F8FAFC);font-family:inherit;padding:24px}' +
    '.qa-server-down__box{max-width:440px;text-align:center;background:var(--qa-white,#fff);border:1px solid var(--qa-border,#E2E8F0);' +
    'border-radius:16px;padding:32px;box-shadow:0 18px 44px rgba(15,23,42,.10)}' +
    '.qa-server-down h2{font-size:18px;margin-bottom:8px;color:var(--qa-text-strong,#111827)}' +
    '.qa-server-down p{font-size:14px;color:var(--qa-text-muted,#64748B);margin-bottom:20px;line-height:1.5}';
  document.head.appendChild(style);

  function onDomReady(fn) {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', fn);
    else fn();
  }

  function currentPage() {
    var file = window.location.pathname.split('/').pop() || '';
    return /^[a-z0-9-]+\.html$/i.test(file) ? file : '';
  }

  function redirectToLogin(reason) {
    if (redirecting) return;
    redirecting = true;
    var next = currentPage();
    var url = 'login.html?reason=' + encodeURIComponent(reason) +
      (next && next !== 'login.html' ? '&next=' + encodeURIComponent(next) : '');
    window.location.replace(url);
  }

  function wasLoggedIn() {
    try { return sessionStorage.getItem(SEEN_KEY) === '1'; } catch (e) { return false; }
  }

  function rememberLogin(on) {
    try {
      if (on) sessionStorage.setItem(SEEN_KEY, '1');
      else sessionStorage.removeItem(SEEN_KEY);
    } catch (e) { /* storage unavailable */ }
  }

  // ---------- profile ----------
  function fillProfile(user) {
    var name = document.getElementById('sidebar-profile-name');
    var email = document.getElementById('sidebar-profile-email');
    if (name) name.textContent = user.full_name;
    if (email) email.textContent = user.email;
  }

  // ---------- companies / active company ----------
  function getActiveCompanyId() {
    try { return localStorage.getItem(COMPANY_KEY) || ''; } catch (e) { return ''; }
  }

  function setActiveCompanyId(id) {
    try {
      if (id) localStorage.setItem(COMPANY_KEY, id);
      else localStorage.removeItem(COMPANY_KEY);
    } catch (e) { /* storage unavailable */ }
  }

  function loadCompanies(force) {
    if (state.companies && !force) return Promise.resolve(state.companies);
    return api.get('/companies/').then(function (list) {
      state.companies = list || [];
      return state.companies;
    });
  }

  function pickActiveCompany(companies) {
    if (!companies.length) { setActiveCompanyId(''); return null; }
    var saved = getActiveCompanyId();
    for (var i = 0; i < companies.length; i++) {
      if (companies[i].id === saved) return companies[i];
    }
    setActiveCompanyId(companies[0].id);
    return companies[0];
  }

  // ---------- status pill ----------
  function setStatusPill(connected, text) {
    var pill = document.getElementById('connection-status');
    if (!pill) return;
    var dot = pill.querySelector('.status-indicator');
    var label = pill.querySelector('.status-text');
    var link = pill.querySelector('.status-link');
    if (dot) {
      dot.classList.toggle('status-indicator--connected', !!connected);
      dot.classList.toggle('status-indicator--disconnected', !connected);
    }
    if (label) label.textContent = text || (connected ? 'Connected' : 'Not connected');
    if (link) link.style.display = connected ? 'none' : '';
  }

  function loadStatusPill() {
    return loadCompanies().then(function (companies) {
      var company = pickActiveCompany(companies);
      if (!company) { setStatusPill(false, 'Not connected'); return; }
      return api.get('/companies/' + encodeURIComponent(company.id) + '/database', { skipAuthRedirect: false })
        .then(function () { setStatusPill(true, 'Connected: ' + company.name); })
        .catch(function (err) {
          if (err.status === 404) setStatusPill(false, 'Not connected');
        });
    }).catch(function () { /* the pill keeps its default text */ });
  }

  // ---------- server unreachable ----------
  function showServerDown(err) {
    root.classList.remove('qa-auth-pending');
    onDomReady(function () {
      var box = document.createElement('div');
      box.className = 'qa-server-down';
      box.innerHTML =
        '<div class="qa-server-down__box" role="alert">' +
        '<h2>Cannot reach the QueryAgent server</h2>' +
        '<p></p>' +
        '<button type="button" class="btn btn-primary">Try again</button></div>';
      box.querySelector('p').textContent =
        (err && err.message ? err.message : 'The server did not answer.') +
        ' (API: ' + api.base() + ')';
      box.querySelector('button').addEventListener('click', function () { window.location.reload(); });
      document.body.appendChild(box);
    });
  }

  // ---------- public API ----------
  function logout() {
    return api.post('/auth/logout', {}, { skipAuthRedirect: true })
      .catch(function () { /* leave anyway */ })
      .then(function () {
        rememberLogin(false);
        setActiveCompanyId('');
        window.location.replace('login.html?reason=loggedout');
      });
  }

  function handleUnauthorized() {
    var expired = wasLoggedIn() || !!state.user;
    rememberLogin(false);
    redirectToLogin(expired ? 'expired' : 'required');
  }

  window.QA = window.QA || {};
  window.QA.session = {
    whenReady: function () { return ready; },
    get user() { return state.user; },
    logout: logout,
    handleUnauthorized: handleUnauthorized,
    markLoggedIn: function () { rememberLogin(true); },
    loadCompanies: loadCompanies,
    getActiveCompanyId: getActiveCompanyId,
    setActiveCompanyId: setActiveCompanyId,
    pickActiveCompany: pickActiveCompany,
    setStatusPill: setStatusPill,
    updateUser: function (user) { state.user = user; fillProfile(user); }
  };

  // ---------- start ----------
  api.get('/auth/me', { skipAuthRedirect: true }).then(function (user) {
    state.user = user;
    rememberLogin(true);
    root.classList.remove('qa-auth-pending');
    onDomReady(function () {
      fillProfile(user);
      var manual = document.querySelector('meta[name="qa-status-pill"][content="manual"]');
      if (!manual) loadStatusPill();
    });
    resolveReady(user);
  }, function (err) {
    if (err.status === 401) {
      redirectToLogin(wasLoggedIn() ? 'expired' : 'required');
    } else {
      showServerDown(err);
    }
  });
})();

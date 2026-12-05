(function () {
  'use strict';

  // Shared toast: window.QA.toast(message, type) where type = info | success | error | warning.
  // Self-contained (injects its own styles) so it works on every page, including login/signup.

  var STYLE_ID = 'qa-toast-style';

  function injectStyles() {
    if (document.getElementById(STYLE_ID)) return;
    var style = document.createElement('style');
    style.id = STYLE_ID;
    style.textContent = [
      '.qa-toast-container{position:fixed;bottom:24px;right:24px;z-index:1000;display:flex;flex-direction:column;gap:8px;pointer-events:none;max-width:calc(100vw - 32px)}',
      '.qa-toast{display:flex;align-items:center;justify-content:space-between;gap:12px;min-width:260px;max-width:420px;padding:12px 16px;border-radius:var(--qa-radius,8px);background:var(--qa-white,#fff);color:var(--qa-text,#374151);box-shadow:0 8px 24px rgba(17,24,39,.16);border-left:4px solid var(--qa-primary,#1E3A8A);transform:translateX(120%);opacity:0;transition:transform .2s ease,opacity .2s ease;pointer-events:auto;font-size:14px;line-height:1.4}',
      '.qa-toast--visible{transform:translateX(0);opacity:1}',
      '.qa-toast--success{border-left-color:var(--qa-success,#16A34A)}',
      '.qa-toast--error{border-left-color:var(--qa-danger,#DC2626)}',
      '.qa-toast--warning{border-left-color:#F59E0B}',
      '.qa-toast__close{flex-shrink:0;width:24px;height:24px;border-radius:6px;font-size:18px;line-height:1;color:var(--qa-text-muted,#6B7280);background:none;border:0;cursor:pointer}',
      '.qa-toast__close:hover{background:rgba(0,0,0,.06)}',
      '@media (max-width:480px){.qa-toast-container{left:16px;right:16px;bottom:16px}.qa-toast{min-width:0;max-width:none}}',
      '@media (prefers-reduced-motion:reduce){.qa-toast{transition:none}}'
    ].join('\n');
    document.head.appendChild(style);
  }

  function getContainer() {
    var c = document.getElementById('qa-toast-container');
    if (!c) {
      c = document.createElement('div');
      c.id = 'qa-toast-container';
      c.className = 'qa-toast-container';
      document.body.appendChild(c);
    }
    return c;
  }

  function toast(message, type) {
    injectStyles();
    var el = document.createElement('div');
    el.className = 'qa-toast qa-toast--' + (type || 'info');
    el.setAttribute('role', type === 'error' ? 'alert' : 'status');

    var text = document.createElement('span');
    text.textContent = message;

    var close = document.createElement('button');
    close.type = 'button';
    close.className = 'qa-toast__close';
    close.setAttribute('aria-label', 'Dismiss');
    close.innerHTML = '&times;';

    el.appendChild(text);
    el.appendChild(close);
    getContainer().appendChild(el);
    requestAnimationFrame(function () { el.classList.add('qa-toast--visible'); });

    function remove() {
      el.classList.remove('qa-toast--visible');
      setTimeout(function () { el.remove(); }, 200);
    }
    close.addEventListener('click', remove);
    setTimeout(remove, 5000);
  }

  window.QA = window.QA || {};
  window.QA.toast = toast;
})();
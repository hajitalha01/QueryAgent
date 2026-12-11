// Light that follows the mouse on cards (CSS reads --mx / --my).
(function () {
  'use strict';
  var SELECTOR = '.card, .template-card, .privacy-card, .st-card, .suggestion-card, .info-card, .empty-card, .dashboard-card, .stat-card';
  document.addEventListener('pointermove', function (e) {
    var el = e.target.closest && e.target.closest(SELECTOR);
    if (!el) return;
    var r = el.getBoundingClientRect();
    el.style.setProperty('--mx', (e.clientX - r.left) + 'px');
    el.style.setProperty('--my', (e.clientY - r.top) + 'px');
  });
})();

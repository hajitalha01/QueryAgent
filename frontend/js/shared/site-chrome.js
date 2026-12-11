(function () {
  'use strict';
  var header = document.getElementById('siteHeader');
  var toggle = document.getElementById('siteToggle');
  if (header && toggle) {
    toggle.addEventListener('click', function () {
      var open = header.classList.toggle('is-open');
      toggle.setAttribute('aria-expanded', String(open));
    });
  }
})();

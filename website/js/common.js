(function () {
  'use strict';
  var reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var nav = document.getElementById('nav');
  var toggle = document.getElementById('navToggle');
  var progress = document.getElementById('progress');

  // Mobile menu
  if (toggle) {
    toggle.addEventListener('click', function () {
      var open = nav.classList.toggle('is-open');
      toggle.setAttribute('aria-expanded', String(open));
    });
  }

  // Footer year
  var year = document.getElementById('year');
  if (year) year.textContent = new Date().getFullYear();

  // Navbar shadow + scroll progress bar
  function onScroll() {
    if (nav) nav.classList.toggle('is-scrolled', window.scrollY > 8);
    if (progress) {
      var max = document.documentElement.scrollHeight - window.innerHeight;
      progress.style.width = (max > 0 ? (window.scrollY / max) * 100 : 0) + '%';
    }
  }
  window.addEventListener('scroll', onScroll, { passive: true });
  onScroll();

  // Scroll reveal with a small stagger
  var targets = [];
  function add(selector, fn) {
    document.querySelectorAll(selector).forEach(function (el, i) {
      if (targets.indexOf(el) !== -1) return;
      targets.push(el);
      el.classList.add('reveal');
      if (fn) fn(el, i);
      if (!el.style.getPropertyValue('--d')) {
        var idx = Array.prototype.indexOf.call(el.parentElement.children, el);
        el.style.setProperty('--d', Math.min(idx, 5) * 90 + 'ms');
      }
    });
  }
  add('.hero__text > *');
  add('.page-head .container > *');
  add('.section-head');
  add('.grid > .card');
  add('.grid > .win');
  add('.grid > .layer');
  add('.frow__text', function (el) {
    el.classList.add(el.parentElement.classList.contains('frow--rev') ? 'from-right' : 'from-left');
  });
  add('.frow__visual', function (el) {
    el.classList.add(el.parentElement.classList.contains('frow--rev') ? 'from-left' : 'from-right');
  });
  add('.tl__item, .layer, .faq, .cta, .trust__grid > *, .about__mission > *, .contact > *');

  if (reduce || !('IntersectionObserver' in window)) {
    targets.forEach(function (el) { el.classList.remove('reveal'); });
  } else {
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) {
        if (!e.isIntersecting) return;
        var el = e.target;
        io.unobserve(el);
        el.classList.add('is-in');
        // Drop the reveal classes afterwards so hover transitions stay fast
        var wait = parseInt(el.style.getPropertyValue('--d'), 10) || 0;
        setTimeout(function () {
          el.classList.remove('reveal', 'is-in', 'from-left', 'from-right');
          el.style.removeProperty('--d');
        }, wait + 900);
      });
    }, { threshold: 0.12, rootMargin: '0px 0px -40px 0px' });
    targets.forEach(function (el) { io.observe(el); });
  }

  // "In view" flag: bar charts grow and the timeline draws
  document.querySelectorAll('.bars i').forEach(function (b, i) { b.style.setProperty('--i', i % 8); });
  var watch = document.querySelectorAll('.win, .tl__item');
  if ('IntersectionObserver' in window) {
    var io2 = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) {
        if (!e.isIntersecting) return;
        io2.unobserve(e.target);
        e.target.classList.add('is-in-view');
      });
    }, { threshold: 0.35 });
    watch.forEach(function (el) { io2.observe(el); });
  } else {
    watch.forEach(function (el) { el.classList.add('is-in-view'); });
  }

  // Light that follows the mouse on cards
  document.addEventListener('pointermove', function (e) {
    var card = e.target.closest && e.target.closest('.card');
    if (!card) return;
    var r = card.getBoundingClientRect();
    card.style.setProperty('--mx', (e.clientX - r.left) + 'px');
    card.style.setProperty('--my', (e.clientY - r.top) + 'px');
  });

  // Gentle 3D tilt on the product previews
  if (!reduce) {
    document.querySelectorAll('.win').forEach(function (w) {
      w.addEventListener('pointermove', function (e) {
        if (e.pointerType === 'touch') return;
        var r = w.getBoundingClientRect();
        var x = (e.clientX - r.left) / r.width - 0.5;
        var y = (e.clientY - r.top) / r.height - 0.5;
        w.style.transform = 'perspective(900px) rotateY(' + (x * 6) + 'deg) rotateX(' + (-y * 6) + 'deg) translateY(-4px)';
      });
      w.addEventListener('pointerleave', function () { w.style.transform = ''; });
    });
  }
})();

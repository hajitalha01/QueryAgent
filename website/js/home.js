// Home: rotating headline word + typing chat preview.
(function () {
  'use strict';
  var reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  // Rotating word in the headline
  var words = document.querySelectorAll('.rotator span');
  var box = document.querySelector('.rotator');
  function fit(w) { if (box) box.style.width = w.getBoundingClientRect().width + 'px'; }
  if (words.length > 1 && !reduce) {
    var cur = 0;
    words[0].classList.add('is-on');
    fit(words[0]);
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(function () { fit(words[cur]); });
    window.addEventListener('resize', function () { fit(words[cur]); });
    setInterval(function () {
      var prev = words[cur];
      cur = (cur + 1) % words.length;
      prev.classList.remove('is-on');
      prev.classList.add('is-out');
      words[cur].classList.add('is-on');
      fit(words[cur]);
      setTimeout(function () { prev.classList.remove('is-out'); }, 600);
    }, 2400);
  } else if (words.length) {
    words[0].classList.add('is-on');
    fit(words[0]);
  }

  // Chat preview
  var samples = [
    { q: 'Which city had the highest sales this month?', a: 'Lahore had the highest sales this month at Rs. 4.2M, up 12% from last month.' },
    { q: 'How many new customers joined this month?', a: '356 new customers joined this month, 8% more than last month.' },
    { q: 'Which product sold the most?', a: 'Basmati Rice 5kg sold the most, with 820 units and Rs. 1.2M in revenue.' }
  ];
  var q = document.getElementById('q');
  var a = document.getElementById('a');
  var chips = document.querySelectorAll('.chip');
  if (!q || !a) return;
  var run = 0, timers = [];

  function later(fn, ms) { var t = setTimeout(fn, ms); timers.push(t); }

  function play(i) {
    var id = ++run;
    timers.forEach(clearTimeout); timers = [];
    var s = samples[i];
    if (reduce) {
      q.textContent = s.q;
      a.className = 'msg msg--ai';
      a.innerHTML = s.a + '<a>See Data</a>';
      return;
    }
    q.textContent = s.q;
    q.style.animation = 'fadeUp .4s ease both';
    a.className = 'msg msg--ai is-typing';
    a.innerHTML = '<i></i><i></i><i></i>';
    later(function () {
      if (id !== run) return;
      a.className = 'msg msg--ai caret';
      a.textContent = '';
      var n = 0;
      (function tick() {
        if (id !== run) return;
        n += 1;
        a.textContent = s.a.slice(0, n);
        if (n < s.a.length) { later(tick, 18); }
        else {
          a.className = 'msg msg--ai';
          a.innerHTML = s.a + '<a class="fade-in">See Data</a>';
        }
      })();
    }, 900);
  }

  chips.forEach(function (chip) {
    chip.addEventListener('click', function () {
      chips.forEach(function (c) { c.classList.remove('is-active'); });
      chip.classList.add('is-active');
      q.style.animation = 'none';
      void q.offsetWidth;
      play(Number(chip.dataset.i));
    });
  });

  later(function () { play(0); }, 700);
})();

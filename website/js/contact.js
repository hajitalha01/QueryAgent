// Contact form: validate, then open the visitor's email app with the message filled in.
(function () {
  var form = document.getElementById('contactForm');
  if (!form) return;
  var TO = 'queryagent.fyp@gmail.com';
  var rules = {
    name: function (v) { return v.trim() ? '' : 'Enter your name.'; },
    email: function (v) { return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v) ? '' : 'Enter a valid email address.'; },
    subject: function (v) { return v.trim() ? '' : 'Enter a subject.'; },
    message: function (v) { return v.trim().length >= 10 ? '' : 'Write at least 10 characters.'; }
  };
  function check(input) {
    var msg = rules[input.name](input.value);
    var field = input.closest('.field');
    field.classList.toggle('has-error', !!msg);
    field.querySelector('.err').textContent = msg;
    return !msg;
  }
  form.querySelectorAll('input,textarea').forEach(function (el) {
    el.addEventListener('blur', function () { check(el); });
  });
  form.addEventListener('submit', function (e) {
    e.preventDefault();
    var ok = true;
    form.querySelectorAll('input,textarea').forEach(function (el) { if (!check(el)) ok = false; });
    if (!ok) return;
    var d = new FormData(form);
    var body = d.get('message') + '\n\nFrom: ' + d.get('name') + ' (' + d.get('email') + ')';
    document.getElementById('formOk').hidden = false;
    window.location.href = 'mailto:' + TO + '?subject=' + encodeURIComponent(d.get('subject')) + '&body=' + encodeURIComponent(body);
    form.reset();
  });
})();

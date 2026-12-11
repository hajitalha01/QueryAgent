// FAQ accordion (opens with a smooth height animation)
document.querySelectorAll('.faq__q').forEach(function (btn) {
  btn.addEventListener('click', function () {
    var item = btn.parentElement;
    var open = item.classList.toggle('is-open');
    btn.setAttribute('aria-expanded', String(open));
  });
});

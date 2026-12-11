(function () {
  'use strict';

  function notify(message, type) {
    if (window.QA && window.QA.toast) window.QA.toast(message, type);
  }

  const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;

  const form = document.getElementById('login-form');
  const emailInput = document.getElementById('email');
  const passwordInput = document.getElementById('password');
  const passwordToggle = document.getElementById('password-toggle');
  const submitButton = form.querySelector('button[type="submit"]');
  const NEXT_PATTERN = /^[a-z0-9-]+\.html$/i;

  const fields = {
    email: {
      element: document.getElementById('email-field'),
      input: emailInput,
      error: document.getElementById('email-error'),
      validate: function (value) {
        if (!value.trim()) return 'Please enter your email address.';
        if (!EMAIL_PATTERN.test(value.trim())) return 'Please enter a valid email address.';
        return '';
      }
    },
    password: {
      element: document.getElementById('password-field'),
      input: passwordInput,
      error: document.getElementById('password-error'),
      validate: function (value) {
        if (!value) return 'Please enter your password.';
        return '';
      }
    }
  };

  function setFieldState(field, message) {
    if (message) {
      field.element.classList.add('is-invalid');
      field.input.setAttribute('aria-invalid', 'true');
      field.error.textContent = message;
    } else {
      field.element.classList.remove('is-invalid');
      field.input.removeAttribute('aria-invalid');
      field.error.textContent = '';
    }
  }

  function validateField(field) {
    const message = field.validate(field.input.value);
    setFieldState(field, message);
    return !message;
  }

  function validateForm() {
    let firstInvalid = null;

    Object.keys(fields).forEach(function (key) {
      const field = fields[key];
      if (!validateField(field) && !firstInvalid) {
        firstInvalid = field;
      }
    });

    if (firstInvalid) {
      firstInvalid.input.focus();
    }

    return !firstInvalid;
  }

  Object.keys(fields).forEach(function (key) {
    const field = fields[key];

    field.input.addEventListener('blur', function () {
      if (field.input.value || field.element.classList.contains('is-invalid')) {
        validateField(field);
      }
    });

    field.input.addEventListener('input', function () {
      if (field.element.classList.contains('is-invalid')) {
        setFieldState(field, field.validate(field.input.value));
      }
    });
  });

  passwordToggle.addEventListener('click', function () {
    const isVisible = passwordInput.type === 'text';

    passwordInput.type = isVisible ? 'password' : 'text';
    passwordToggle.setAttribute('aria-pressed', String(!isVisible));
    passwordToggle.setAttribute('aria-label', isVisible ? 'Show password' : 'Hide password');
    passwordInput.focus();
  });

  function setLoading(isLoading) {
    submitButton.disabled = isLoading;
    submitButton.textContent = isLoading ? 'Logging in...' : 'Log in';
  }

  function destination() {
    const next = new URLSearchParams(window.location.search).get('next');
    return next && NEXT_PATTERN.test(next) && next !== 'login.html' ? next : 'chat.html';
  }

  function showNoticeFromUrl() {
    const reason = new URLSearchParams(window.location.search).get('reason');
    const notices = {
      expired: ['Your session has expired. Please log in again.', 'warning'],
      required: ['Please log in to continue.', 'info'],
      loggedout: ['You have been logged out.', 'success'],
      registered: ['Account created. Please log in.', 'success'],
      reset: ['Password reset. Log in with your new password.', 'success']
    };
    if (notices[reason]) setTimeout(function () { notify(notices[reason][0], notices[reason][1]); }, 300);
  }

  form.addEventListener('submit', function (event) {
    event.preventDefault();

    if (!validateForm()) return;

    setLoading(true);

    window.QA.api.post('/auth/login', {
      email: emailInput.value.trim(),
      password: passwordInput.value,
      remember: document.getElementById('remember').checked
    }, { skipAuthRedirect: true }).then(function () {
      window.location.replace(destination());
    }).catch(function (error) {
      setLoading(false);

      if (error.status === 401) {
        setFieldState(fields.password, 'Incorrect email or password.');
        passwordInput.focus();
      } else if (error.status === 422 && (error.fields.email || error.fields.password)) {
        if (error.fields.email) setFieldState(fields.email, error.fields.email);
        if (error.fields.password) setFieldState(fields.password, error.fields.password);
      } else {
        notify(error.message, 'error');
      }
    });
  });

  showNoticeFromUrl();
})();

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
  const forgotPassword = document.getElementById('forgot-password');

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

  form.addEventListener('submit', function (event) {
    event.preventDefault();

    if (!validateForm()) return;

    // Authentication is not wired yet. The validated credentials are kept for the
    // future FastAPI login endpoint; nothing is sent and no success state is faked.
    const credentials = {
      email: emailInput.value.trim(),
      password: passwordInput.value,
      remember: document.getElementById('remember').checked
    };

    void credentials;

    notify('Login is not available yet. The backend is not connected.', 'info');
  });

  forgotPassword.addEventListener('click', function () {
    // Password reset flow will be connected once the backend endpoint exists.
    notify('Password reset is not available yet.', 'info');
  });
})();
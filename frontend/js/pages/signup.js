(function () {
  'use strict';

  const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;

  const form = document.getElementById('signup-form');
  const fullnameInput = document.getElementById('fullname');
  const emailInput = document.getElementById('email');
  const usernameInput = document.getElementById('username');
  const passwordInput = document.getElementById('password');
  const confirmPasswordInput = document.getElementById('confirm-password');
  const passwordToggle = document.getElementById('password-toggle');
  const confirmPasswordToggle = document.getElementById('confirm-password-toggle');

  const fields = {
    fullname: {
      element: document.getElementById('fullname-field'),
      input: fullnameInput,
      error: document.getElementById('fullname-error'),
      validate: function (value) {
        if (!value.trim()) return 'Please enter your full name.';
        if (value.trim().length < 2) return 'Full name must be at least 2 characters.';
        return '';
      }
    },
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
    username: {
      element: document.getElementById('username-field'),
      input: usernameInput,
      error: document.getElementById('username-error'),
      validate: function (value) {
        if (!value.trim()) return 'Please choose a username.';
        if (value.trim().length < 3) return 'Username must be at least 3 characters.';
        if (value.trim().length > 30) return 'Username must be at most 30 characters.';
        if (!/^[a-zA-Z0-9_]+$/.test(value.trim())) return 'Username can only contain letters, numbers, and underscores.';
        return '';
      }
    },
    password: {
      element: document.getElementById('password-field'),
      input: passwordInput,
      error: document.getElementById('password-error'),
      validate: function (value) {
        if (!value) return 'Please create a password.';
        if (value.length < 8) return 'Password must be at least 8 characters.';
        return '';
      }
    },
    confirmPassword: {
      element: document.getElementById('confirm-password-field'),
      input: confirmPasswordInput,
      error: document.getElementById('confirm-password-error'),
      validate: function (value) {
        if (!value) return 'Please re-enter your password.';
        if (value !== passwordInput.value) return 'Passwords do not match.';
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
      if (key === 'password' && confirmPasswordInput.value) {
        validateField(fields.confirmPassword);
      }
    });
  });

  function setupPasswordToggle(toggleBtn, passwordInput) {
    toggleBtn.addEventListener('click', function () {
      const isVisible = passwordInput.type === 'text';

      passwordInput.type = isVisible ? 'password' : 'text';
      toggleBtn.setAttribute('aria-pressed', String(!isVisible));
      toggleBtn.setAttribute('aria-label', isVisible ? 'Show password' : 'Hide password');
      passwordInput.focus();
    });
  }

  setupPasswordToggle(passwordToggle, passwordInput);
  setupPasswordToggle(confirmPasswordToggle, confirmPasswordInput);

  const submitButton = form.querySelector('button[type="submit"]');
  const submitLabel = submitButton.textContent;

  function setLoading(isLoading) {
    submitButton.disabled = isLoading;
    submitButton.textContent = isLoading ? 'Creating account...' : submitLabel;
  }

  form.addEventListener('submit', function (event) {
    event.preventDefault();

    if (!validateForm()) return;

    setLoading(true);

    window.QA.api.post('/auth/signup', {
      full_name: fullnameInput.value.trim(),
      email: emailInput.value.trim(),
      username: usernameInput.value.trim().toLowerCase(),
      password: passwordInput.value
    }, { skipAuthRedirect: true }).then(function () {
      window.location.replace('login.html?reason=registered');
    }).catch(function (error) {
      setLoading(false);

      // Map server messages back onto the matching form fields
      const serverFields = {
        full_name: fields.fullname,
        email: fields.email,
        username: fields.username,
        password: fields.password
      };
      let shown = false;

      Object.keys(error.fields || {}).forEach(function (name) {
        if (serverFields[name]) {
          setFieldState(serverFields[name], error.fields[name]);
          shown = true;
        }
      });

      if (!shown && error.status === 409) {
        const target = /username/i.test(error.message) ? fields.username : fields.email;
        setFieldState(target, error.message);
        target.input.focus();
        shown = true;
      }

      if (!shown && window.QA.toast) window.QA.toast(error.message, 'error');
    });
  });
})();

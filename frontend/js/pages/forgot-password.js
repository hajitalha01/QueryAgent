(function () {
  'use strict';

  var COOLDOWN_SECONDS = 60;   // matches the backend default OTP_RESEND_COOLDOWN_SECONDS
  var OTP_LENGTH = 6;          // matches the backend default OTP_LENGTH

  var api = window.QA.api;
  function notify(message, type) {
    if (window.QA && window.QA.toast) window.QA.toast(message, type);
  }

  // Kept in memory only (never in storage). The reset token is a one-time secret.
  var state = { identifier: '', resetToken: '' };
  var cooldownTimer = null;

  var steps = {
    identify: document.getElementById('step-identify'),
    otp: document.getElementById('step-otp'),
    password: document.getElementById('step-password'),
    done: document.getElementById('step-done')
  };

  function show(name) {
    Object.keys(steps).forEach(function (key) { steps[key].hidden = key !== name; });
  }

  function setError(fieldId, message) {
    var field = document.getElementById(fieldId + '-field');
    var error = document.getElementById(fieldId + '-error');
    if (field) field.classList.toggle('is-invalid', !!message);
    if (error) error.textContent = message || '';
  }

  function setBusy(button, busy, busyText, idleText) {
    button.disabled = busy;
    button.textContent = busy ? busyText : idleText;
  }

  // ---------- Step 1: identify ----------
  var identifyForm = document.getElementById('identify-form');
  var identifierInput = document.getElementById('identifier');
  var identifySubmit = document.getElementById('identify-submit');

  function requestCode() {
    return api.post('/auth/forgot-password', { identifier: state.identifier }, { skipAuthRedirect: true });
  }

  identifyForm.addEventListener('submit', function (event) {
    event.preventDefault();
    var value = identifierInput.value.trim().toLowerCase();
    setError('identifier', '');

    if (value.length < 3) {
      setError('identifier', 'Enter your email address or username.');
      identifierInput.focus();
      return;
    }

    state.identifier = value;
    setBusy(identifySubmit, true, 'Sending...', 'Send code');

    requestCode().then(function () {
      setBusy(identifySubmit, false, '', 'Send code');
      show('otp');
      startCooldown();
      focusOtp(0);
    }).catch(function (error) {
      setBusy(identifySubmit, false, '', 'Send code');
      if (error.fields && error.fields.identifier) setError('identifier', error.fields.identifier);
      else notify(error.message, 'error');
    });
  });

  // ---------- Step 2: OTP ----------
  var otpForm = document.getElementById('otp-form');
  var otpSubmit = document.getElementById('otp-submit');
  var otpBoxes = Array.prototype.slice.call(document.querySelectorAll('.otp__input'));
  var resendBtn = document.getElementById('resend-btn');
  var resendText = document.getElementById('resend-text');

  function otpValue() {
    return otpBoxes.map(function (box) { return box.value; }).join('');
  }

  function focusOtp(index) {
    var box = otpBoxes[Math.max(0, Math.min(index, otpBoxes.length - 1))];
    if (box) { box.focus(); box.select(); }
  }

  function clearOtp() {
    otpBoxes.forEach(function (box) { box.value = ''; box.classList.remove('is-filled'); });
  }

  otpBoxes.forEach(function (box, index) {
    box.addEventListener('input', function () {
      var digits = box.value.replace(/\D/g, '');
      box.value = digits.slice(-1);
      box.classList.toggle('is-filled', !!box.value);
      setError('otp', '');
      if (box.value && index < otpBoxes.length - 1) focusOtp(index + 1);
    });

    box.addEventListener('keydown', function (event) {
      if (event.key === 'Backspace' && !box.value && index > 0) {
        focusOtp(index - 1);
      } else if (event.key === 'ArrowLeft') {
        focusOtp(index - 1);
      } else if (event.key === 'ArrowRight') {
        focusOtp(index + 1);
      }
    });

    box.addEventListener('paste', function (event) {
      var text = (event.clipboardData || window.clipboardData).getData('text').replace(/\D/g, '');
      if (!text) return;
      event.preventDefault();
      text.slice(0, OTP_LENGTH).split('').forEach(function (digit, i) {
        if (otpBoxes[i]) { otpBoxes[i].value = digit; otpBoxes[i].classList.add('is-filled'); }
      });
      focusOtp(Math.min(text.length, OTP_LENGTH - 1));
    });
  });

  otpForm.addEventListener('submit', function (event) {
    event.preventDefault();
    var code = otpValue();

    if (code.length !== OTP_LENGTH) {
      setError('otp', 'Enter the ' + OTP_LENGTH + '-digit code from your email.');
      return;
    }

    setBusy(otpSubmit, true, 'Verifying...', 'Verify code');

    api.post('/auth/verify-otp', { identifier: state.identifier, otp: code }, { skipAuthRedirect: true })
      .then(function (data) {
        state.resetToken = data.reset_token;
        setBusy(otpSubmit, false, '', 'Verify code');
        stopCooldown();
        show('password');
        document.getElementById('new-password').focus();
      })
      .catch(function (error) {
        setBusy(otpSubmit, false, '', 'Verify code');
        clearOtp();
        focusOtp(0);
        setError('otp', error.status === 400
          ? 'The verification code is invalid or has expired. Check the code or request a new one.'
          : error.message);
      });
  });

  function startCooldown() {
    var remaining = COOLDOWN_SECONDS;
    stopCooldown();
    resendBtn.disabled = true;
    resendText.textContent = 'You can request a new code in ' + remaining + 's.';

    cooldownTimer = setInterval(function () {
      remaining -= 1;
      if (remaining <= 0) {
        stopCooldown();
        resendBtn.disabled = false;
        resendText.textContent = "Didn't get the code?";
      } else {
        resendText.textContent = 'You can request a new code in ' + remaining + 's.';
      }
    }, 1000);
  }

  function stopCooldown() {
    if (cooldownTimer) { clearInterval(cooldownTimer); cooldownTimer = null; }
  }

  resendBtn.addEventListener('click', function () {
    resendBtn.disabled = true;
    requestCode().then(function () {
      clearOtp();
      setError('otp', '');
      focusOtp(0);
      startCooldown();
      notify('If an account matches, a new code has been sent.', 'info');
    }).catch(function (error) {
      resendBtn.disabled = false;
      notify(error.message, 'error');
    });
  });

  document.getElementById('change-account').addEventListener('click', function () {
    stopCooldown();
    clearOtp();
    setError('otp', '');
    state.identifier = '';
    show('identify');
    identifierInput.focus();
  });

  // ---------- Step 3: new password ----------
  var passwordForm = document.getElementById('password-form');
  var passwordSubmit = document.getElementById('password-submit');
  var newPassword = document.getElementById('new-password');
  var confirmPassword = document.getElementById('confirm-password');

  function setupToggle(toggleId, input) {
    var toggle = document.getElementById(toggleId);
    toggle.addEventListener('click', function () {
      var visible = input.type === 'text';
      input.type = visible ? 'password' : 'text';
      toggle.setAttribute('aria-pressed', String(!visible));
      toggle.setAttribute('aria-label', visible ? 'Show password' : 'Hide password');
      input.focus();
    });
  }
  setupToggle('new-password-toggle', newPassword);
  setupToggle('confirm-password-toggle', confirmPassword);

  passwordForm.addEventListener('submit', function (event) {
    event.preventDefault();
    setError('new-password', '');
    setError('confirm-password', '');

    if (newPassword.value.length < 8) {
      setError('new-password', 'Password must be at least 8 characters.');
      newPassword.focus();
      return;
    }

    if (newPassword.value !== confirmPassword.value) {
      setError('confirm-password', 'Passwords do not match.');
      confirmPassword.focus();
      return;
    }

    setBusy(passwordSubmit, true, 'Resetting...', 'Reset password');

    api.post('/auth/reset-password', {
      identifier: state.identifier,
      reset_token: state.resetToken,
      new_password: newPassword.value
    }, { skipAuthRedirect: true }).then(function () {
      state.resetToken = '';
      newPassword.value = '';
      confirmPassword.value = '';
      show('done');
    }).catch(function (error) {
      setBusy(passwordSubmit, false, '', 'Reset password');

      if (error.fields && error.fields.new_password) {
        setError('new-password', error.fields.new_password);
      } else if (error.status === 400) {
        // The reset window ended: the user has to start again
        state.resetToken = '';
        notify(error.message, 'error');
        show('identify');
      } else {
        notify(error.message, 'error');
      }
    });
  });
})();

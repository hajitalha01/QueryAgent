(function () {
  'use strict';

  const sidebar = document.getElementById('sidebar');
  const sidebarOverlay = document.getElementById('sidebar-overlay');
  const profileTrigger = document.getElementById('profile-trigger');
  const profileDropdown = document.getElementById('profile-dropdown');
  const recentChatsList = document.getElementById('recent-chats-list');
  const newChatBtn = document.getElementById('new-chat-btn');

  const connectionStatus = document.getElementById('connection-status');
  const statusIndicator = connectionStatus.querySelector('.status-indicator');
  const statusText = connectionStatus.querySelector('.status-text');

  const accountForm = document.getElementById('account-form');
  const fullNameInput = document.getElementById('full-name');
  const emailInput = document.getElementById('email');
  const usernameInput = document.getElementById('username');
  const saveAccountBtn = document.getElementById('save-account-btn');
  const changePhotoBtn = document.getElementById('change-photo-btn');
  const removePhotoBtn = document.getElementById('remove-photo-btn');

  const logoutBtn = document.getElementById('logout-btn');
  const lastPasswordChange = document.getElementById('last-password-change');

  const manageConnectionsBtn = document.getElementById('manage-connections-btn');
  const autoReconnectToggle = document.getElementById('auto-reconnect');
  const readonlyQueriesToggle = document.getElementById('readonly-queries');

  const saveChatHistoryToggle = document.getElementById('save-chat-history');
  const showSqlDefaultToggle = document.getElementById('show-sql-default');
  const historyRetentionSelect = document.getElementById('history-retention');

  const defaultChartTypeSelect = document.getElementById('default-chart-type');
  const showDataLabelsToggle = document.getElementById('show-data-labels');
  const colorThemeSelect = document.getElementById('color-theme');

  const themeCards = document.querySelectorAll('.theme-card');

  const rawDataViewingToggle = document.getElementById('raw-data-viewing');
  const seeDataOptionToggle = document.getElementById('see-data-option');
  const dataDownloadToggle = document.getElementById('data-download');
  const managePermissionsBtn = document.getElementById('manage-permissions-btn');
  const deleteHistoryBtn = document.getElementById('delete-history-btn');

  const modalOverlay = document.getElementById('modal-overlay');
  const changePasswordForm = document.getElementById('change-password-form');
  const modalSubmit = document.getElementById('modal-submit');
  const currentPasswordToggle = document.getElementById('current-password-toggle');
  const newPasswordToggle = document.getElementById('new-password-toggle');
  const confirmPasswordToggle = document.getElementById('confirm-password-toggle');
  const currentPasswordInput = document.getElementById('current-password');
  const newPasswordInput = document.getElementById('new-password');
  const confirmPasswordInput = document.getElementById('confirm-password');

  const deleteHistoryModal = document.getElementById('delete-history-modal');
  const deleteModalClose = document.getElementById('delete-modal-close');
  const deleteModalCancel = document.getElementById('delete-modal-cancel');
  const deleteModalConfirm = document.getElementById('delete-modal-confirm');

  var settingsTabs = Array.prototype.slice.call(document.querySelectorAll('.settings-tab'));
  var settingsPanels = Array.prototype.slice.call(document.querySelectorAll('.settings-panel'));
  var validTabs = ['account', 'security', 'database', 'chats', 'dashboard', 'appearance', 'privacy'];

  function activateTab(name, updateHash) {
    if (validTabs.indexOf(name) === -1) name = 'account';

    settingsTabs.forEach(function (tab) {
      var isActive = tab.getAttribute('data-tab') === name;
      tab.classList.toggle('settings-tab--active', isActive);
      tab.setAttribute('aria-selected', String(isActive));
      tab.setAttribute('tabindex', isActive ? '0' : '-1');
    });

    settingsPanels.forEach(function (panel) {
      panel.hidden = panel.getAttribute('data-panel') !== name;
    });

    try {
      localStorage.setItem('qa_settings_tab', name);
    } catch (e) {
      /* storage unavailable */
    }

    if (updateHash !== false && window.location.hash !== '#' + name) {
      window.location.hash = name;
    }
  }

  function getTabFromHash() {
    var hash = (window.location.hash || '').replace(/^#/, '');
    return validTabs.indexOf(hash) !== -1 ? hash : null;
  }

  function initSettingsTabs() {
    if (!settingsTabs.length) return;

    settingsTabs.forEach(function (tab) {
      tab.addEventListener('click', function () {
        activateTab(tab.getAttribute('data-tab'));
      });

      tab.addEventListener('keydown', function (e) {
        var index = settingsTabs.indexOf(tab);
        var next = null;
        if (e.key === 'ArrowDown' || e.key === 'ArrowRight') next = (index + 1) % settingsTabs.length;
        else if (e.key === 'ArrowUp' || e.key === 'ArrowLeft') next = (index - 1 + settingsTabs.length) % settingsTabs.length;
        else if (e.key === 'Home') next = 0;
        else if (e.key === 'End') next = settingsTabs.length - 1;
        if (next === null) return;
        e.preventDefault();
        settingsTabs[next].focus();
        activateTab(settingsTabs[next].getAttribute('data-tab'));
      });
    });

    window.addEventListener('hashchange', function () {
      var fromHash = getTabFromHash();
      activateTab(fromHash || 'account', false);
    });

    var initial = getTabFromHash();
    if (!initial) {
      try {
        initial = localStorage.getItem('qa_settings_tab');
      } catch (e) {
        initial = null;
      }
    }
    activateTab(initial || 'account', false);
  }

  function init() {
    loadPreferences();
    setupEventListeners();
    initSettingsTabs();
    updateConnectionStatus();
    if (window.QueryAgentTheme) {
      window.QueryAgentTheme.init();
    }
  }

  function loadPreferences() {
    try {
      const savedAutoReconnect = localStorage.getItem('qa_auto_reconnect');
      if (savedAutoReconnect !== null) {
        autoReconnectToggle.checked = savedAutoReconnect === 'true';
      }

      const savedReadonly = localStorage.getItem('qa_readonly_queries');
      if (savedReadonly !== null) {
        readonlyQueriesToggle.checked = savedReadonly === 'true';
      }

      const savedChatHistory = localStorage.getItem('qa_save_chat_history');
      if (savedChatHistory !== null) {
        saveChatHistoryToggle.checked = savedChatHistory === 'true';
      }

      const savedShowSql = localStorage.getItem('qa_show_sql_default');
      if (savedShowSql !== null) {
        showSqlDefaultToggle.checked = savedShowSql === 'true';
      }

      const savedRetention = localStorage.getItem('qa_history_retention');
      if (savedRetention) {
        historyRetentionSelect.value = savedRetention;
      }

      const savedChartType = localStorage.getItem('qa_default_chart_type');
      if (savedChartType) {
        defaultChartTypeSelect.value = savedChartType;
      }

      const savedDataLabels = localStorage.getItem('qa_show_data_labels');
      if (savedDataLabels !== null) {
        showDataLabelsToggle.checked = savedDataLabels === 'true';
      }

      const savedColorTheme = localStorage.getItem('qa_color_theme');
      if (savedColorTheme) {
        colorThemeSelect.value = savedColorTheme;
      }

      const savedRawDataViewing = localStorage.getItem('qa_raw_data_viewing');
      if (savedRawDataViewing !== null) {
        rawDataViewingToggle.checked = savedRawDataViewing === 'true';
      }

      const savedSeeDataOption = localStorage.getItem('qa_see_data_option');
      if (savedSeeDataOption !== null) {
        seeDataOptionToggle.checked = savedSeeDataOption === 'true';
      }

      const savedDataDownload = localStorage.getItem('qa_data_download');
      if (savedDataDownload !== null) {
        dataDownloadToggle.checked = savedDataDownload === 'true';
      }

      updateAppearanceSelection();
    } catch (e) {
      console.warn('Failed to load preferences from localStorage:', e);
    }
  }

  function setupEventListeners() {
    if (accountForm) {
      accountForm.addEventListener('submit', handleAccountSubmit);
    }

    if (changePhotoBtn) {
      changePhotoBtn.addEventListener('click', function () {
        alert('Change photo is not available yet. Backend integration is required.');
      });
    }

    if (removePhotoBtn) {
      removePhotoBtn.addEventListener('click', function () {
        alert('Remove photo is not available yet. Backend integration is required.');
      });
    }

    if (logoutBtn) {
      logoutBtn.addEventListener('click', handleLogout);
    }

    if (manageConnectionsBtn) {
      manageConnectionsBtn.addEventListener('click', function () {
        window.location.href = 'database.html';
      });
    }

    if (autoReconnectToggle) {
      autoReconnectToggle.addEventListener('change', function () {
        try {
          localStorage.setItem('qa_auto_reconnect', this.checked);
        } catch (e) {
          console.warn('Failed to save preference:', e);
        }
      });
    }

    if (readonlyQueriesToggle) {
      readonlyQueriesToggle.addEventListener('change', function () {
        try {
          localStorage.setItem('qa_readonly_queries', this.checked);
        } catch (e) {
          console.warn('Failed to save preference:', e);
        }
      });
    }

    if (saveChatHistoryToggle) {
      saveChatHistoryToggle.addEventListener('change', function () {
        try {
          localStorage.setItem('qa_save_chat_history', this.checked);
        } catch (e) {
          console.warn('Failed to save preference:', e);
        }
      });
    }

    if (showSqlDefaultToggle) {
      showSqlDefaultToggle.addEventListener('change', function () {
        try {
          localStorage.setItem('qa_show_sql_default', this.checked);
        } catch (e) {
          console.warn('Failed to save preference:', e);
        }
      });
    }

    if (historyRetentionSelect) {
      historyRetentionSelect.addEventListener('change', function () {
        try {
          localStorage.setItem('qa_history_retention', this.value);
        } catch (e) {
          console.warn('Failed to save preference:', e);
        }
      });
    }

    if (defaultChartTypeSelect) {
      defaultChartTypeSelect.addEventListener('change', function () {
        try {
          localStorage.setItem('qa_default_chart_type', this.value);
        } catch (e) {
          console.warn('Failed to save preference:', e);
        }
      });
    }

    if (showDataLabelsToggle) {
      showDataLabelsToggle.addEventListener('change', function () {
        try {
          localStorage.setItem('qa_show_data_labels', this.checked);
        } catch (e) {
          console.warn('Failed to save preference:', e);
        }
      });
    }

    if (colorThemeSelect) {
      colorThemeSelect.addEventListener('change', function () {
        try {
          localStorage.setItem('qa_color_theme', this.value);
        } catch (e) {
          console.warn('Failed to save preference:', e);
        }
      });
    }

    if (rawDataViewingToggle) {
      rawDataViewingToggle.addEventListener('change', function () {
        try {
          localStorage.setItem('qa_raw_data_viewing', this.checked);
        } catch (e) {
          console.warn('Failed to save preference:', e);
        }
      });
    }

    if (seeDataOptionToggle) {
      seeDataOptionToggle.addEventListener('change', function () {
        try {
          localStorage.setItem('qa_see_data_option', this.checked);
        } catch (e) {
          console.warn('Failed to save preference:', e);
        }
      });
    }

    if (dataDownloadToggle) {
      dataDownloadToggle.addEventListener('change', function () {
        try {
          localStorage.setItem('qa_data_download', this.checked);
        } catch (e) {
          console.warn('Failed to save preference:', e);
        }
      });
    }

    themeCards.forEach(card => {
      card.addEventListener('click', function () {
        const theme = this.dataset.theme;
        if (window.QueryAgentTheme) {
          window.QueryAgentTheme.setTheme(theme);
        }
        updateAppearanceSelection();
      });

      card.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          this.click();
        }
      });
    });

    if (managePermissionsBtn) {
      managePermissionsBtn.addEventListener('click', function () {
        window.location.href = 'privacy-permissions.html';
      });
    }

    if (deleteHistoryBtn) {
      deleteHistoryBtn.addEventListener('click', openDeleteHistoryModal);
    }

    if (modalOverlay) {
      modalOverlay.addEventListener('click', function (e) {
        if (e.target === modalOverlay) {
          closeDeleteHistoryModal();
        }
      });
    }

    if (changePasswordForm) {
      changePasswordForm.addEventListener('submit', handleChangePasswordSubmit);
    }

    if (currentPasswordToggle) {
      currentPasswordToggle.addEventListener('click', function () {
        togglePasswordVisibility(currentPasswordInput, this);
      });
    }

    if (newPasswordToggle) {
      newPasswordToggle.addEventListener('click', function () {
        togglePasswordVisibility(newPasswordInput, this);
      });
    }

    if (confirmPasswordToggle) {
      confirmPasswordToggle.addEventListener('click', function () {
        togglePasswordVisibility(confirmPasswordInput, this);
      });
    }

    if (deleteModalClose) {
      deleteModalClose.addEventListener('click', closeDeleteHistoryModal);
    }

    if (deleteModalCancel) {
      deleteModalCancel.addEventListener('click', closeDeleteHistoryModal);
    }

    if (deleteModalConfirm) {
      deleteModalConfirm.addEventListener('click', handleDeleteHistoryConfirm);
    }

    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') {
        closeDeleteHistoryModal();
        closeSidebar();
        closeProfileDropdown();
      }
    });
  }

  function showToast(message, type) {
    if (window.QA && window.QA.toast) window.QA.toast(message, type);
  }

  function handleAccountSubmit(event) {
    event.preventDefault();

    if (!validateAccountForm()) return;

    saveAccountBtn.disabled = true;
    saveAccountBtn.querySelector('.btn-text').textContent = 'Saving...';

    window.QA.api.patch('/auth/me', {
      full_name: fullNameInput.value.trim(),
      username: usernameInput.value.trim().toLowerCase()
    }).then(function (user) {
      window.QA.session.updateUser(user);
      fillAccountForm(user);
      showToast('Your account has been updated.', 'success');
    }).catch(function (error) {
      if (error.fields && error.fields.username) setFieldError('username', error.fields.username);
      else if (error.fields && error.fields.full_name) setFieldError('full-name', error.fields.full_name);
      else if (error.status === 409) setFieldError('username', error.message);
      else showToast(error.message, 'error');
    }).then(function () {
      saveAccountBtn.disabled = false;
      saveAccountBtn.querySelector('.btn-text').textContent = 'Save Changes';
    });
  }

  function fillAccountForm(user) {
    fullNameInput.value = user.full_name || '';
    usernameInput.value = user.username || '';
    emailInput.value = user.email || '';
  }

  function validateAccountForm() {
    let isValid = true;

    clearFieldError('full-name');
    clearFieldError('email');
    clearFieldError('username');

    if (!fullNameInput.value.trim()) {
      setFieldError('full-name', 'Please enter your full name.');
      isValid = false;
    }

    if (!usernameInput.value.trim()) {
      setFieldError('username', 'Please enter your username.');
      isValid = false;
    }

    if (!emailInput.value.trim()) {
      setFieldError('email', 'Please enter your email address.');
      isValid = false;
    } else if (!isValidEmail(emailInput.value.trim())) {
      setFieldError('email', 'Please enter a valid email address.');
      isValid = false;
    }

    return isValid;
  }

  function isValidEmail(email) {
    return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email);
  }

  function setFieldError(fieldId, message) {
    const field = document.getElementById(fieldId).closest('.field');
    const error = document.getElementById(fieldId + '-error');
    const input = field.querySelector('input');
    if (input) {
      input.setAttribute('aria-invalid', 'true');
    }
    field.classList.add('is-invalid');
    if (error) error.textContent = message;
  }

  function clearFieldError(fieldId) {
    const field = document.getElementById(fieldId).closest('.field');
    const error = document.getElementById(fieldId + '-error');
    const input = field.querySelector('input');
    if (input) {
      input.removeAttribute('aria-invalid');
    }
    field.classList.remove('is-invalid');
    if (error) error.textContent = '';
  }

  function clearAllPasswordErrors() {
    clearFieldError('current-password');
    clearFieldError('new-password');
    clearFieldError('confirm-password');
  }

  function handleChangePasswordSubmit(event) {
    event.preventDefault();

    if (!validateChangePasswordForm()) return;

    modalSubmit.disabled = true;
    modalSubmit.querySelector('.btn-text').textContent = 'Changing...';
    modalSubmit.querySelector('.btn-spinner').hidden = false;

    window.QA.api.post('/auth/change-password', {
      current_password: currentPasswordInput.value,
      new_password: newPasswordInput.value
    }).then(function () {
      changePasswordForm.reset();
      clearAllPasswordErrors();
      showToast('Your password has been changed.', 'success');
    }).catch(function (error) {
      if (error.fields && error.fields.new_password) {
        setFieldError('new-password', error.fields.new_password);
      } else if (error.status === 400) {
        setFieldError('current-password', error.message);
      } else {
        showToast(error.message, 'error');
      }
    }).then(function () {
      modalSubmit.disabled = false;
      modalSubmit.querySelector('.btn-text').textContent = 'Change Password';
      modalSubmit.querySelector('.btn-spinner').hidden = true;
    });
  }

  function validateChangePasswordForm() {
    let isValid = true;

    clearAllPasswordErrors();

    if (!currentPasswordInput.value) {
      setFieldError('current-password', 'Please enter your current password.');
      isValid = false;
    }

    if (!newPasswordInput.value) {
      setFieldError('new-password', 'Please enter a new password.');
      isValid = false;
    } else if (newPasswordInput.value.length < 8) {
      setFieldError('new-password', 'Password must be at least 8 characters.');
      isValid = false;
    }

    if (!confirmPasswordInput.value) {
      setFieldError('confirm-password', 'Please confirm your new password.');
      isValid = false;
    } else if (newPasswordInput.value !== confirmPasswordInput.value) {
      setFieldError('confirm-password', 'Passwords do not match.');
      isValid = false;
    }

    return isValid;
  }

  function togglePasswordVisibility(input, toggle) {
    const isVisible = input.type === 'text';
    input.type = isVisible ? 'password' : 'text';
    toggle.setAttribute('aria-pressed', String(!isVisible));
    toggle.setAttribute('aria-label', isVisible ? 'Show password' : 'Hide password');
    toggle.querySelector('.icon-eye').style.display = isVisible ? 'block' : 'none';
    toggle.querySelector('.icon-eye-off').style.display = isVisible ? 'none' : 'block';
    input.focus();
  }

  function handleLogout() {
    const confirmed = window.confirm('Log out of QueryAgent?');
    if (!confirmed) return;

    logoutBtn.disabled = true;
    logoutBtn.innerHTML = `
      <svg class="btn-icon" style="animation: spin 1s linear infinite;" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="M23 4v6h-6"/>
        <path d="M1 20v-6h6"/>
        <path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"/>
      </svg>
      <span>Logging out...</span>
    `;

    window.QA.session.logout();
  }

  function openDeleteHistoryModal() {
    deleteHistoryModal.hidden = false;
    modalOverlay.setAttribute('aria-hidden', 'false');
    deleteHistoryModal.setAttribute('aria-hidden', 'false');
    document.body.style.overflow = 'hidden';
    setTimeout(function () {
      deleteModalCancel.focus();
    }, 100);
  }

  function closeDeleteHistoryModal() {
    deleteHistoryModal.hidden = true;
    modalOverlay.setAttribute('aria-hidden', 'true');
    deleteHistoryModal.setAttribute('aria-hidden', 'true');
    document.body.style.overflow = '';
  }

  function handleDeleteHistoryConfirm() {
    deleteModalConfirm.disabled = true;
    deleteModalConfirm.innerHTML = `
      <svg class="btn-icon" style="animation: spin 1s linear infinite;" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="M3 6h18"/>
        <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/>
        <path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>
      </svg>
      <span>Deleting...</span>
    `;

    setTimeout(function () {
      deleteModalConfirm.disabled = false;
      deleteModalConfirm.innerHTML = `
        <svg class="btn-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M3 6h18"/>
          <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/>
          <path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>
        </svg>
        <span>Delete History</span>
      `;
      closeDeleteHistoryModal();
      alert('Delete chat history is not available yet. Backend integration is required.');
    }, 1000);
  }

  function setTheme(theme) {
    if (!['light', 'dark', 'system'].includes(theme)) return;

    if (window.QueryAgentTheme) {
      window.QueryAgentTheme.setTheme(theme);
    }
    updateAppearanceSelection();
  }

  function applyTheme(theme) {
    if (window.QueryAgentTheme) {
      window.QueryAgentTheme.init();
    }
  }

  function updateAppearanceSelection() {
    const effective = window.QueryAgentTheme ? window.QueryAgentTheme.getEffectiveTheme() : 'light';
    const stored = window.QueryAgentTheme ? window.QueryAgentTheme.getStoredTheme() : 'system';

    themeCards.forEach(card => {
      const cardTheme = card.dataset.theme;
      const isActive = cardTheme === stored;
      const isEffective = cardTheme === effective;

      card.classList.toggle('theme-card--active', isActive);
      card.setAttribute('aria-checked', String(isActive));

      const checkIcon = card.querySelector('.theme-check');
      if (checkIcon) {
        checkIcon.style.display = isActive ? 'block' : 'none';
      }
    });
  }

  function updateConnectionStatus() {
    if (!window.QueryAgentDatabase) return;

    const isConnected = window.QueryAgentDatabase.isConnected();
    const config = window.QueryAgentDatabase.getCurrentConfig();

    if (isConnected && config) {
      statusIndicator.className = 'status-indicator status-indicator--connected';
      statusText.textContent = `Connected: ${config.name || config.database || 'PostgreSQL'}`;
      const statusLink = connectionStatus.querySelector('.status-link');
      if (statusLink) statusLink.hidden = true;
    } else {
      statusIndicator.className = 'status-indicator status-indicator--disconnected';
      statusText.textContent = 'Not connected';
      const statusLink = connectionStatus.querySelector('.status-link');
      if (statusLink) statusLink.hidden = false;
    }
  }

  function closeSidebar() {
    sidebar.setAttribute('aria-hidden', 'true');
    sidebarOverlay.setAttribute('aria-hidden', 'true');
  }

  function toggleProfileDropdown() {
    const isOpen = profileTrigger.getAttribute('aria-expanded') === 'true';
    profileTrigger.setAttribute('aria-expanded', String(!isOpen));
    profileDropdown.hidden = isOpen;
  }

  function closeProfileDropdown() {
    profileTrigger.setAttribute('aria-expanded', 'false');
    profileDropdown.hidden = true;
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }

  // Account details come from the backend (GET /auth/me), not from the browser
  window.QA.session.whenReady().then(function (user) {
    fillAccountForm(user);
    emailInput.readOnly = true;
    emailInput.title = 'Your email address cannot be changed here.';
  });

  window.QueryAgentSettings = {
    setTheme,
    getTheme: () => currentTheme,
    loadPreferences
  };
})();

(function () {
  'use strict';

  const sidebar = document.getElementById('sidebar');
  const sidebarOverlay = document.getElementById('sidebar-overlay');
  const profileTrigger = document.getElementById('profile-trigger');
  const profileDropdown = document.getElementById('profile-dropdown');
  const recentChatsList = document.getElementById('recent-chats-list');
  const connectDbBtn = document.getElementById('connect-db-btn');
  const disconnectDbBtn = document.getElementById('disconnect-db-btn');
  const refreshSchemaBtn = document.getElementById('refresh-schema-btn');
  const databaseCard = document.getElementById('database-card');
  const databaseConnected = document.getElementById('database-connected');
  const connectedDbName = document.getElementById('connected-db-name');
  const connectedDbDetails = document.getElementById('connected-db-details');
  const connectionStatus = document.getElementById('connection-status');
  const statusIndicator = connectionStatus.querySelector('.status-indicator');
  const statusText = connectionStatus.querySelector('.status-text');
  const newChatBtn = document.getElementById('new-chat-btn');

  const successBanner = document.getElementById('success-banner');
  const successBannerDescription = document.getElementById('success-banner-description');
  const statTables = document.getElementById('stat-tables');
  const statColumns = document.getElementById('stat-columns');
  const statLastConnected = document.getElementById('stat-last-connected');
  const statSchemaVersion = document.getElementById('stat-schema-version');
  const tablesTbody = document.getElementById('tables-tbody');
  const tablesEmpty = document.getElementById('tables-empty');
  const schemaTbody = document.getElementById('schema-tbody');
  const schemaEmpty = document.getElementById('schema-empty');
  const detailConnName = document.getElementById('detail-conn-name');
  const detailDbType = document.getElementById('detail-db-type');
  const detailHost = document.getElementById('detail-host');
  const detailPort = document.getElementById('detail-port');
  const detailDbName = document.getElementById('detail-db-name');
  const detailUsername = document.getElementById('detail-username');
  const detailSsl = document.getElementById('detail-ssl');

  const modalOverlay = document.getElementById('modal-overlay');
  const connectModal = document.getElementById('connect-db-modal');
  const modalClose = document.getElementById('modal-close');
  const modalCancel = document.getElementById('modal-cancel');
  const modalCancelSubmitting = document.getElementById('modal-cancel-submitting');
  const modalForm = document.getElementById('connect-db-form');
  const modalSubmit = document.getElementById('modal-submit');
  const modalTestAgain = document.getElementById('modal-test-again');
  const modalRetry = document.getElementById('modal-retry');
  const modalProgress = document.getElementById('modal-progress');
  const progressCancel = document.getElementById('progress-cancel');
  const progressSteps = document.getElementById('progress-steps');
  const progressBarFill = document.getElementById('progress-bar-fill');
  const progressStatus = document.getElementById('progress-status');
  const dbPasswordToggle = document.getElementById('db-password-toggle');
  const dbPasswordInput = document.getElementById('db-password');
  const modalError = document.getElementById('modal-error');
  const errorAlertDetail = document.getElementById('error-alert-detail');
  const modalFooter = document.getElementById('modal-footer');
  const modalFooterSubmitting = document.getElementById('modal-footer-submitting');
  const dbHostField = document.getElementById('db-host-field');

  let isConnected = false;
  let currentDbConfig = null;

  function showDisconnectedState() {
    isConnected = false;
    currentDbConfig = null;
    databaseCard.hidden = false;
    databaseConnected.hidden = true;
    statusIndicator.className = 'status-indicator status-indicator--disconnected';
    statusText.textContent = 'No database connected';
    clearConnectedStateData();
  }

  function clearConnectedStateData() {
    if (statTables) statTables.textContent = '—';
    if (statColumns) statColumns.textContent = '—';
    if (statLastConnected) statLastConnected.textContent = '—';
    if (statSchemaVersion) statSchemaVersion.textContent = '—';
    if (tablesTbody) tablesTbody.innerHTML = '';
    if (schemaTbody) schemaTbody.innerHTML = '';
    if (tablesEmpty) tablesEmpty.hidden = false;
    if (schemaEmpty) schemaEmpty.hidden = false;
    if (detailConnName) detailConnName.textContent = '—';
    if (detailDbType) detailDbType.textContent = '—';
    if (detailHost) detailHost.textContent = '—';
    if (detailPort) detailPort.textContent = '—';
    if (detailDbName) detailDbName.textContent = '—';
    if (detailUsername) detailUsername.textContent = '—';
    if (detailSsl) detailSsl.textContent = '—';
  }

  function showConnectedState(config, schemaData) {
    isConnected = true;
    currentDbConfig = config;
    databaseCard.hidden = true;
    databaseConnected.hidden = false;

    statusIndicator.className = 'status-indicator status-indicator--connected';
    statusText.textContent = 'Connected';

    connectedDbName.textContent = config.name || 'PostgreSQL Database';
    connectedDbDetails.textContent = `${config.host || 'localhost'}:${config.port || '5432'} • ${config.database || 'public'}`;

    if (successBanner) {
      successBanner.hidden = false;
      if (successBannerDescription) {
        successBannerDescription.textContent = `Connected to ${config.database || 'PostgreSQL'} database`;
      }
    }

    populateStatistics(schemaData);
    populateTables(schemaData);
    populateSchema(schemaData);
    populateConnectionDetails(config);
  }

  function populateStatistics(schemaData) {
    if (!schemaData) return;

    if (statTables) statTables.textContent = schemaData.tableCount !== undefined ? String(schemaData.tableCount) : '—';
    if (statColumns) statColumns.textContent = schemaData.columnCount !== undefined ? String(schemaData.columnCount) : '—';
    if (statLastConnected) statLastConnected.textContent = schemaData.lastConnected ? formatTimestamp(schemaData.lastConnected) : '—';
    if (statSchemaVersion) statSchemaVersion.textContent = schemaData.schemaVersion || '—';
  }

  function populateTables(schemaData) {
    if (!tablesTbody || !tablesEmpty) return;

    if (!schemaData || !schemaData.tables || schemaData.tables.length === 0) {
      tablesTbody.innerHTML = '';
      tablesEmpty.hidden = false;
      return;
    }

    tablesEmpty.hidden = true;
    tablesTbody.innerHTML = schemaData.tables.map(function (table) {
      const rows = table.rowCount !== undefined ? formatNumber(table.rowCount) : '—';
      const cols = table.columnCount !== undefined ? String(table.columnCount) : '—';
      const desc = table.description ? escapeHtml(table.description) : '<span class="cell-muted">—</span>';
      return `<tr>
        <td>${escapeHtml(table.name)}</td>
        <td>${rows}</td>
        <td>${cols}</td>
        <td>${desc}</td>
      </tr>`;
    }).join('');
  }

  function populateSchema(schemaData) {
    if (!schemaTbody || !schemaEmpty) return;

    if (!schemaData || !schemaData.columns || schemaData.columns.length === 0) {
      schemaTbody.innerHTML = '';
      schemaEmpty.hidden = false;
      return;
    }

    schemaEmpty.hidden = true;
    schemaTbody.innerHTML = schemaData.columns.map(function (col) {
      const pkBadge = col.isPrimaryKey ? '<span class="badge badge--pk">PK</span>' : '<span class="cell-muted">—</span>';
      const fkBadge = col.isForeignKey ? '<span class="badge badge--fk">FK</span>' : '<span class="cell-muted">—</span>';
      const nullableBadge = col.isNullable ? '<span class="badge badge--yes">Yes</span>' : '<span class="badge badge--no">No</span>';
      return `<tr>
        <td>${escapeHtml(col.tableName)}</td>
        <td>${escapeHtml(col.columnName)}</td>
        <td><code>${escapeHtml(col.dataType)}</code></td>
        <td>${pkBadge}</td>
        <td>${fkBadge}</td>
        <td>${nullableBadge}</td>
      </tr>`;
    }).join('');
  }

  function populateConnectionDetails(config) {
    if (!config) return;

    if (detailConnName) detailConnName.textContent = config.name || '—';
    if (detailDbType) detailDbType.textContent = (config.type || 'postgresql').toUpperCase();
    if (detailHost) detailHost.textContent = config.host || '—';
    if (detailPort) detailPort.textContent = config.port ? String(config.port) : '—';
    if (detailDbName) detailDbName.textContent = config.database || '—';
    if (detailUsername) detailUsername.textContent = config.username || '—';
    if (detailSsl) detailSsl.textContent = config.ssl ? 'Enabled' : 'Disabled';
  }

  function formatTimestamp(timestamp) {
    if (!timestamp) return '—';
    const date = new Date(timestamp);
    if (isNaN(date.getTime())) return '—';
    return date.toLocaleString(undefined, {
      year: 'numeric',
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit'
    });
  }

  function formatNumber(num) {
    if (num === undefined || num === null) return '—';
    return num.toLocaleString();
  }

  function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
  }

  function openModal() {
    connectModal.hidden = false;
    modalOverlay.setAttribute('aria-hidden', 'false');
    connectModal.setAttribute('aria-hidden', 'false');
    document.body.style.overflow = 'hidden';
    setTimeout(function () {
      const firstInput = connectModal.querySelector('input, select');
      if (firstInput) firstInput.focus();
    }, 100);
  }

  function closeModal() {
    connectModal.hidden = true;
    modalOverlay.setAttribute('aria-hidden', 'true');
    connectModal.setAttribute('aria-hidden', 'true');
    document.body.style.overflow = '';
    resetModal();
  }

  function resetModal() {
    modalForm.hidden = false;
    modalProgress.hidden = true;
    modalFooter.hidden = false;
    modalFooterSubmitting.hidden = true;
    modalError.hidden = true;
    errorAlertDetail.textContent = '';
    if (dbHostField) dbHostField.classList.remove('is-failed');
    modalForm.reset();
    clearAllErrors();
    dbPasswordInput.type = 'password';
    dbPasswordToggle.setAttribute('aria-pressed', 'false');
    dbPasswordToggle.setAttribute('aria-label', 'Show password');
    dbPasswordToggle.querySelector('.icon-eye').style.display = 'block';
    dbPasswordToggle.querySelector('.icon-eye-off').style.display = 'none';
    modalSubmit.disabled = false;
    modalSubmit.querySelector('.btn-text').textContent = 'Connect Database';
    modalSubmit.querySelector('.btn-spinner').hidden = true;
    progressSteps.querySelectorAll('.progress-step').forEach(function (step) {
      step.classList.remove('progress-step--active', 'progress-step--complete');
    });
    progressBarFill.style.width = '0%';
    progressStatus.textContent = 'Initializing...';
  }

  function clearAllErrors() {
    connectModal.querySelectorAll('.field').forEach(function (field) {
      field.classList.remove('is-invalid', 'is-failed');
    });
    connectModal.querySelectorAll('.field__error').forEach(function (error) {
      error.textContent = '';
    });
    connectModal.querySelectorAll('input, select').forEach(function (input) {
      input.removeAttribute('aria-invalid');
    });
  }

  function setFieldError(fieldId, message, isFailed) {
    const field = document.getElementById(fieldId);
    const error = document.getElementById(fieldId + '-error');
    const input = field.querySelector('input, select');
    if (input) {
      input.setAttribute('aria-invalid', 'true');
    }
    field.classList.add('is-invalid');
    if (isFailed) {
      field.classList.add('is-failed');
    }
    if (error) error.textContent = message;
  }

  function clearFieldError(fieldId) {
    const field = document.getElementById(fieldId);
    const error = document.getElementById(fieldId + '-error');
    const input = field.querySelector('input, select');
    if (input) {
      input.removeAttribute('aria-invalid');
    }
    field.classList.remove('is-invalid', 'is-failed');
    if (error) error.textContent = '';
  }

  function validateForm() {
    let isValid = true;
    let firstInvalid = null;

    const connName = document.getElementById('conn-name').value.trim();
    if (!connName) {
      setFieldError('conn-name', 'Please enter a connection name.');
      isValid = false;
      firstInvalid = firstInvalid || 'conn-name';
    } else {
      clearFieldError('conn-name');
    }

    const dbType = document.getElementById('db-type').value;
    if (!dbType) {
      setFieldError('db-type', 'Please select a database type.');
      isValid = false;
      firstInvalid = firstInvalid || 'db-type';
    } else {
      clearFieldError('db-type');
    }

    const host = document.getElementById('db-host').value.trim();
    if (!host) {
      setFieldError('db-host', 'Please enter a database host.');
      isValid = false;
      firstInvalid = firstInvalid || 'db-host';
    } else {
      clearFieldError('db-host');
    }

    const portInput = document.getElementById('db-port');
    const port = parseInt(portInput.value, 10);
    if (!portInput.value.trim()) {
      setFieldError('db-port', 'Please enter a port number.');
      isValid = false;
      firstInvalid = firstInvalid || 'db-port';
    } else if (isNaN(port) || port < 1 || port > 65535) {
      setFieldError('db-port', 'Port must be between 1 and 65535.');
      isValid = false;
      firstInvalid = firstInvalid || 'db-port';
    } else {
      clearFieldError('db-port');
    }

    const dbName = document.getElementById('db-name').value.trim();
    if (!dbName) {
      setFieldError('db-name', 'Please enter a database name.');
      isValid = false;
      firstInvalid = firstInvalid || 'db-name';
    } else {
      clearFieldError('db-name');
    }

    const username = document.getElementById('db-username').value.trim();
    if (!username) {
      setFieldError('db-username', 'Please enter a username.');
      isValid = false;
      firstInvalid = firstInvalid || 'db-username';
    } else {
      clearFieldError('db-username');
    }

    const password = document.getElementById('db-password').value;
    if (!password) {
      setFieldError('db-password', 'Please enter a password.');
      isValid = false;
      firstInvalid = firstInvalid || 'db-password';
    } else {
      clearFieldError('db-password');
    }

    if (firstInvalid) {
      const firstInput = document.getElementById(firstInvalid);
      if (firstInput) firstInput.focus();
    }

    return isValid;
  }

  function showConnectionError(errorMessage, failedFieldId) {
    modalError.hidden = false;
    modalFooter.hidden = true;
    modalFooterSubmitting.hidden = true;
    if (errorAlertDetail) errorAlertDetail.textContent = errorMessage || 'Unknown connection error.';
    if (failedFieldId && dbHostField) {
      dbHostField.classList.add('is-failed');
    }
  }

  function hideConnectionError() {
    modalError.hidden = true;
    modalFooter.hidden = false;
    errorAlertDetail.textContent = '';
    if (dbHostField) dbHostField.classList.remove('is-failed');
  }

  function togglePasswordVisibility() {
    const isVisible = dbPasswordInput.type === 'text';
    dbPasswordInput.type = isVisible ? 'password' : 'text';
    dbPasswordToggle.setAttribute('aria-pressed', String(!isVisible));
    dbPasswordToggle.setAttribute('aria-label', isVisible ? 'Show password' : 'Hide password');
    dbPasswordToggle.querySelector('.icon-eye').style.display = isVisible ? 'block' : 'none';
    dbPasswordToggle.querySelector('.icon-eye-off').style.display = isVisible ? 'none' : 'block';
    dbPasswordInput.focus();
  }

  function handleModalSubmit(event) {
    event.preventDefault();

    if (!validateForm()) return;

    hideConnectionError();

    modalForm.hidden = true;
    modalFooter.hidden = true;
    modalFooterSubmitting.hidden = false;
    modalProgress.hidden = false;

    setTimeout(function () {
      modalProgress.hidden = true;
      modalFooterSubmitting.hidden = true;
      modalFooter.hidden = false;
      modalForm.hidden = false;

      var previewConfig = {
        name: document.getElementById('conn-name').value.trim(),
        type: document.getElementById('db-type').value,
        host: document.getElementById('db-host').value.trim(),
        port: document.getElementById('db-port').value.trim(),
        database: document.getElementById('db-name').value.trim(),
        username: document.getElementById('db-username').value.trim(),
        ssl: document.getElementById('db-ssl').checked
      };

      showConnectedState(previewConfig, { tables: [], columns: [] });
      closeModal();
    }, 1000);
  }

  function handleTestAgain() {
    alert('Connection testing is not available yet. Backend integration is required.');
  }

  function handleRetryConnection() {
    alert('Retry connection is not available yet. Backend integration is required.');
  }

  function handleDisconnectClick() {
    if (!isConnected) return;

    const confirmed = window.confirm('Disconnect from the database? This action cannot be undone.');
    if (!confirmed) return;

    const originalHTML = disconnectDbBtn.innerHTML;
    disconnectDbBtn.disabled = true;
    disconnectDbBtn.innerHTML = `
      <svg class="btn-icon" style="animation: spin 1s linear infinite;" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="M23 4v6h-6"/>
        <path d="M1 20v-6h6"/>
        <path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"/>
      </svg>
      <span>Disconnecting...</span>
    `;

    setTimeout(function () {
      disconnectDbBtn.innerHTML = originalHTML;
      disconnectDbBtn.disabled = false;
      alert('Disconnect is not available yet. Backend integration is required.');
    }, 1000);
  }

  function handleRefreshSchemaClick() {
    if (!isConnected) return;

    const originalHTML = refreshSchemaBtn.innerHTML;
    refreshSchemaBtn.disabled = true;
    refreshSchemaBtn.innerHTML = `
      <svg class="btn-icon" style="animation: spin 1s linear infinite;" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="M23 4v6h-6"/>
        <path d="M1 20v-6h6"/>
        <path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"/>
      </svg>
      <span>Refreshing...</span>
    `;

    setTimeout(function () {
      refreshSchemaBtn.innerHTML = originalHTML;
      refreshSchemaBtn.disabled = false;
      alert('Schema refresh is not available yet. Backend integration is required.');
    }, 1500);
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

  function handleProfileAction(event) {
    const item = event.target.closest('[data-action]');
    if (!item) return;
    const action = item.dataset.action;
    if (action === 'account') {
      event.preventDefault();
    } else if (action === 'logout') {
      event.preventDefault();
    }
    closeProfileDropdown();
  }

  function handleClickOutside(event) {
    if (!profileDropdown.hidden && !profileTrigger.contains(event.target) && !profileDropdown.contains(event.target)) {
      closeProfileDropdown();
    }
  }

  function handleKeydownGlobal(event) {
    if (event.key === 'Escape') {
      closeSidebar();
      closeProfileDropdown();
      if (!connectModal.hidden) closeModal();
    }
  }

  function updateRecentChats() {
    if (window.QAStore) {
      QAStore.renderRecent();
      return;
    }
    if (!recentChatsList) return;
    recentChatsList.innerHTML = '';
    const emptyState = document.createElement('li');
    emptyState.className = 'empty-recent';
    emptyState.textContent = 'No recent chats';
    recentChatsList.appendChild(emptyState);
  }

  function init() {
    connectDbBtn.addEventListener('click', openModal);
    modalClose.addEventListener('click', closeModal);
    modalCancel.addEventListener('click', closeModal);
    if (modalCancelSubmitting) modalCancelSubmitting.addEventListener('click', closeModal);
    modalOverlay.addEventListener('click', closeModal);
    modalForm.addEventListener('submit', handleModalSubmit);
    modalTestAgain.addEventListener('click', handleTestAgain);
    modalRetry.addEventListener('click', handleRetryConnection);
    progressCancel.addEventListener('click', closeModal);
    dbPasswordToggle.addEventListener('click', togglePasswordVisibility);

    connectModal.querySelectorAll('input, select').forEach(function (input) {
      input.addEventListener('input', function () {
        const field = input.closest('.field');
        if (field && (field.classList.contains('is-invalid') || field.classList.contains('is-failed'))) {
          const fieldId = field.id;
          if (fieldId) {
            const value = input.value;
            if (input.type === 'number') {
              const port = parseInt(value, 10);
              if (value.trim() && (!isNaN(port) && port >= 1 && port <= 65535)) {
                clearFieldError(fieldId);
              }
            } else if (value.trim()) {
              clearFieldError(fieldId);
            }
          }
        }
      });

      input.addEventListener('blur', function () {
        if (input.value.trim() || input.closest('.field').classList.contains('is-invalid')) {
          validateForm();
        }
      });
    });

    disconnectDbBtn.addEventListener('click', handleDisconnectClick);
    refreshSchemaBtn.addEventListener('click', handleRefreshSchemaClick);

    profileDropdown.addEventListener('click', handleProfileAction);

    document.addEventListener('click', handleClickOutside);

    document.addEventListener('keydown', handleKeydownGlobal);

    sidebarOverlay.addEventListener('click', closeSidebar);

    document.querySelectorAll('[data-nav]').forEach(function (link) {
      link.addEventListener('click', function () {
        if (window.innerWidth <= 768) {
          closeSidebar();
        }
      });
    });

    updateRecentChats();
    showDisconnectedState();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }

  window.QueryAgentDatabase = {
    showConnectedState: showConnectedState,
    showDisconnectedState: showDisconnectedState,
    isConnected: function () { return isConnected; },
    getCurrentConfig: function () { return currentDbConfig; }
  };
})();
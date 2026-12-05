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

  const roleBadge = document.getElementById('role-badge');
  const cancelBtn = document.getElementById('cancel-btn');
  const saveChangesBtn = document.getElementById('save-changes-btn');

  const rawDataOptions = document.getElementById('raw-data-options');
  const seeDataToggle = document.getElementById('see-data-toggle');
  const downloadOptions = document.getElementById('download-options');

  const columnTbody = document.getElementById('column-tbody');
  const columnEmpty = document.getElementById('column-empty');
  const columnTableWrapper = document.getElementById('column-table-wrapper');

  const accessTbody = document.getElementById('access-tbody');
  const accessEmpty = document.getElementById('access-empty');
  const accessTableWrapper = document.getElementById('access-table-wrapper');

  let rawDataValue = 'allow';
  let downloadValue = 'allow';
  let isAdmin = false;

  function init() {
    setupEventListeners();
    updateConnectionStatus();
    updateSeeDataToggleState();
  }

  function setupEventListeners() {
    if (rawDataOptions) {
      rawDataOptions.addEventListener('click', function (e) {
        const option = e.target.closest('.permission-option');
        if (!option) return;

        const value = option.dataset.value;
        if (value === rawDataValue) return;

        rawDataValue = value;
        updateRawDataSelection();
        updateSeeDataToggleState();
      });

      rawDataOptions.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' || e.key === ' ') {
          const option = e.target.closest('.permission-option');
          if (option) {
            e.preventDefault();
            const value = option.dataset.value;
            rawDataValue = value;
            updateRawDataSelection();
            updateSeeDataToggleState();
          }
        }
      });
    }

    if (downloadOptions) {
      downloadOptions.addEventListener('click', function (e) {
        const option = e.target.closest('.permission-option');
        if (!option) return;

        const value = option.dataset.value;
        if (value === downloadValue) return;

        downloadValue = value;
        updateDownloadSelection();
      });

      downloadOptions.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' || e.key === ' ') {
          const option = e.target.closest('.permission-option');
          if (option) {
            e.preventDefault();
            const value = option.dataset.value;
            downloadValue = value;
            updateDownloadSelection();
          }
        }
      });
    }

    if (seeDataToggle) {
      seeDataToggle.addEventListener('change', function () {
        if (!this.disabled) {
          // Toggle changed - in real implementation would save to backend
        }
      });
    }

    if (cancelBtn) {
      cancelBtn.addEventListener('click', function () {
        resetForm();
      });
    }

    if (saveChangesBtn) {
      saveChangesBtn.addEventListener('click', function () {
        alert('Saving permissions is not available yet. Backend integration is required.');
      });
    }
  }

  function updateRawDataSelection() {
    if (!rawDataOptions) return;

    rawDataOptions.querySelectorAll('.permission-option').forEach(option => {
      const isActive = option.dataset.value === rawDataValue;
      option.classList.toggle('permission-option--active', isActive);
      option.setAttribute('aria-checked', String(isActive));
    });
  }

  function updateDownloadSelection() {
    if (!downloadOptions) return;

    downloadOptions.querySelectorAll('.permission-option').forEach(option => {
      const isActive = option.dataset.value === downloadValue;
      option.classList.toggle('permission-option--active', isActive);
      option.setAttribute('aria-checked', String(isActive));
    });
  }

  function updateSeeDataToggleState() {
    if (!seeDataToggle) return;

    const rawDataAllowed = rawDataValue === 'allow';

    if (rawDataAllowed) {
      seeDataToggle.disabled = false;
      seeDataToggle.parentElement.style.opacity = '1';
    } else {
      seeDataToggle.disabled = true;
      seeDataToggle.checked = false;
      seeDataToggle.parentElement.style.opacity = '0.5';
    }
  }

  function resetForm() {
    rawDataValue = 'allow';
    downloadValue = 'allow';
    if (seeDataToggle) {
      seeDataToggle.checked = false;
    }
    updateRawDataSelection();
    updateDownloadSelection();
    updateSeeDataToggleState();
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

  // ---- Public API for future backend integration ----

  /**
   * Set administrator status
   * @param {boolean} admin - Whether current user is administrator
   */
  function setAdminStatus(admin) {
    isAdmin = admin;
    if (roleBadge) {
      roleBadge.hidden = !admin;
    }
    if (saveChangesBtn) {
      saveChangesBtn.disabled = !admin;
    }
    if (cancelBtn) {
      cancelBtn.disabled = !admin;
    }
    // Enable/disable all permission controls based on admin status
    const controls = document.querySelectorAll(
      '.permission-option, .toggle input, #see-data-toggle'
    );
    controls.forEach(control => {
      if (control.tagName === 'INPUT') {
        control.disabled = !admin || control.disabled;
      } else {
        control.style.pointerEvents = admin ? 'auto' : 'none';
        control.style.opacity = admin ? '1' : '0.5';
      }
    });
  }

  /**
   * Load raw data visibility setting
   * @param {string} value - 'allow' | 'disable'
   */
  function setRawDataVisibility(value) {
    if (value === 'allow' || value === 'disable') {
      rawDataValue = value;
      updateRawDataSelection();
      updateSeeDataToggleState();
    }
  }

  /**
   * Load see data toggle state
   * @param {boolean} enabled
   */
  function setSeeDataEnabled(enabled) {
    if (seeDataToggle) {
      seeDataToggle.checked = enabled;
    }
  }

  /**
   * Load download data permission
   * @param {string} value - 'allow' | 'disable'
   */
  function setDownloadPermission(value) {
    if (value === 'allow' || value === 'disable') {
      downloadValue = value;
      updateDownloadSelection();
    }
  }

  /**
   * Render column-level permissions from backend data
   * @param {Array} columns - Array of { table, column, visibility: 'visible' | 'hidden' }
   */
  function renderColumnPermissions(columns) {
    if (!columnTbody || !columnEmpty || !columnTableWrapper) return;

    if (!columns || columns.length === 0) {
      columnTbody.innerHTML = '';
      columnEmpty.hidden = false;
      columnTableWrapper.hidden = true;
      return;
    }

    columnEmpty.hidden = true;
    columnTableWrapper.hidden = false;
    columnTbody.innerHTML = columns.map(col => `
      <tr>
        <td>${escapeHtml(col.table)}</td>
        <td>${escapeHtml(col.column)}</td>
        <td>
          <span class="permission-badge permission-badge--${col.visibility === 'visible' ? 'visible' : 'hidden'}">
            ${col.visibility === 'visible' ? 'Visible' : 'Hidden'}
          </span>
        </td>
      </tr>
    `).join('');
  }

  /**
   * Render user access levels from backend data
   * @param {Array} roles - Array of { role, rawData, seeData, download }
   */
  function renderUserAccessLevels(roles) {
    if (!accessTbody || !accessEmpty || !accessTableWrapper) return;

    if (!roles || roles.length === 0) {
      accessTbody.innerHTML = '';
      accessEmpty.hidden = false;
      accessTableWrapper.hidden = true;
      return;
    }

    accessEmpty.hidden = true;
    accessTableWrapper.hidden = false;
    accessTbody.innerHTML = roles.map(r => `
      <tr>
        <td>${escapeHtml(r.role)}</td>
        <td><span class="permission-indicator ${r.rawData ? 'granted' : 'denied'}">${r.rawData ? 'Allowed' : 'Disabled'}</span></td>
        <td><span class="permission-indicator ${r.seeData ? 'granted' : 'denied'}">${r.seeData ? 'Enabled' : 'Disabled'}</span></td>
        <td><span class="permission-indicator ${r.download ? 'granted' : 'denied'}">${r.download ? 'Allowed' : 'Disabled'}</span></td>
      </tr>
    `).join('');
  }

  function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
  }

  window.QueryAgentPrivacyPermissions = {
    setAdminStatus,
    setRawDataVisibility,
    setSeeDataEnabled,
    setDownloadPermission,
    renderColumnPermissions,
    renderUserAccessLevels,
    getCurrentRawDataValue: () => rawDataValue,
    getCurrentDownloadValue: () => downloadValue,
    isAdmin: () => isAdmin
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
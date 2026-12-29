(function () {
  'use strict';

  const sidebar = document.getElementById('sidebar');
  const sidebarOverlay = document.getElementById('sidebar-overlay');
  const profileTrigger = document.getElementById('profile-trigger');
  const profileDropdown = document.getElementById('profile-dropdown');
  const recentChatsList = document.getElementById('recent-chats-list');
  const connectDbBtn = document.getElementById('connect-db-btn');
  const disconnectDbBtn = document.getElementById('disconnect-db-btn');
  const fetchSchemaBtn = document.getElementById('fetch-schema-btn');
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
  const schemaStatus = document.getElementById('schema-status');
  const schemaNames = document.getElementById('schema-names');
  const schemaLastRefreshed = document.getElementById('schema-last-refreshed');
  const schemaPreviewBadge = document.getElementById('schema-preview-notice');
  const tablesGrid = document.getElementById('tables-grid');
  const statTablesSub = document.getElementById('stat-tables-sub');
  const statColumnsSub = document.getElementById('stat-columns-sub');
  const statLastConnectedSub = document.getElementById('stat-last-connected-sub');
  const statSchemaSub = document.getElementById('stat-schema-sub');
  const countTables = document.getElementById('count-tables');
  const countColumns = document.getElementById('count-columns');
  const countRelationships = document.getElementById('count-relationships');
  const columnSearch = document.getElementById('column-search');
  const columnTableFilter = document.getElementById('column-table-filter');
  const columnCountNote = document.getElementById('column-count-note');
  const detailSchemas = document.getElementById('detail-schemas');
  const tablesEmpty = document.getElementById('tables-empty');
  const schemaTbody = document.getElementById('schema-tbody');
  const schemaEmpty = document.getElementById('schema-empty');
  const relationshipsTbody = document.getElementById('relationships-tbody');
  const relationshipsEmpty = document.getElementById('relationships-empty');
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
  const sslCheckbox = document.getElementById('db-ssl');
  const modalTitle = document.getElementById('modal-title');
  const modalSubtitle = document.getElementById('modal-subtitle');
  const modalTestAgainLabel = modalTestAgain.querySelector('span');
  const editDbBtn = document.getElementById('edit-db-btn');
  const testDbBtn = document.getElementById('test-db-btn');

  const companyBar = document.getElementById('company-bar');
  const companySelect = document.getElementById('company-select');
  const companyHint = document.getElementById('company-hint');
  const companyNewBtn = document.getElementById('company-new-btn');
  const companyRenameBtn = document.getElementById('company-rename-btn');
  const companyDeleteBtn = document.getElementById('company-delete-btn');
  const companyModal = document.getElementById('company-modal');
  const companyModalTitle = document.getElementById('company-modal-title');
  const companyModalClose = document.getElementById('company-modal-close');
  const companyModalCancel = document.getElementById('company-modal-cancel');
  const companyModalSubmit = document.getElementById('company-modal-submit');
  const companyForm = document.getElementById('company-form');
  const companyNameInput = document.getElementById('company-name');

  const api = window.QA.api;
  const session = window.QA.session;

  // Server field names -> ids of the form fields in the connect modal
  const SERVER_FIELD_IDS = {
    name: 'conn-name',
    host: 'db-host',
    port: 'db-port',
    database_name: 'db-name',
    username: 'db-username',
    password: 'db-password'
  };

  let isConnected = false;
  let currentDbConfig = null;
  let companies = [];
  let activeCompany = null;
  let currentConnection = null;
  let modalMode = 'create';
  let companyModalMode = 'create';
  let submitToken = 0;
  let schemaRequestToken = 0;
  let schemaBusy = false;
  let columnRows = [];

  function notify(message, type) {
    if (window.QA && window.QA.toast) window.QA.toast(message, type);
  }

  function showDisconnectedState() {
    schemaRequestToken += 1;
    isConnected = false;
    currentDbConfig = null;
    databaseCard.hidden = false;
    databaseConnected.hidden = true;
    statusIndicator.className = 'status-indicator status-indicator--disconnected';
    statusText.textContent = 'No database connected';
    clearConnectedStateData();
    setSchemaBusy(false);
  }

  function clearConnectedStateData() {
    resetSchemaDisplay();
    if (statLastConnected) statLastConnected.textContent = '—';
    if (statLastConnectedSub) statLastConnectedSub.textContent = '';
    if (detailSchemas) detailSchemas.textContent = '—';
    if (detailConnName) detailConnName.textContent = '—';
    if (detailDbType) detailDbType.textContent = '—';
    if (detailHost) detailHost.textContent = '—';
    if (detailPort) detailPort.textContent = '—';
    if (detailDbName) detailDbName.textContent = '—';
    if (detailUsername) detailUsername.textContent = '—';
    if (detailSsl) detailSsl.textContent = '—';
  }

  function resetSchemaDisplay(tableMessage) {
    if (statTables) statTables.textContent = '—';
    if (statColumns) statColumns.textContent = '—';
    if (statSchemaVersion) statSchemaVersion.textContent = '—';
    if (statTablesSub) statTablesSub.textContent = '';
    if (statColumnsSub) statColumnsSub.textContent = '';
    if (statSchemaSub) statSchemaSub.textContent = '';
    if (schemaNames) schemaNames.textContent = '—';
    if (detailSchemas) detailSchemas.textContent = '—';
    if (schemaLastRefreshed) schemaLastRefreshed.textContent = '—';
    if (schemaPreviewBadge) schemaPreviewBadge.hidden = true;
    if (tablesGrid) tablesGrid.innerHTML = '';
    if (schemaTbody) schemaTbody.innerHTML = '';
    if (relationshipsTbody) relationshipsTbody.innerHTML = '';
    columnRows = [];
    if (countTables) countTables.textContent = '0';
    if (countColumns) countColumns.textContent = '0';
    if (countRelationships) countRelationships.textContent = '0';
    if (columnCountNote) columnCountNote.textContent = '0 columns';
    if (columnSearch) columnSearch.value = '';
    if (columnTableFilter) columnTableFilter.innerHTML = '<option value="">All tables</option>';
    if (tablesEmpty) {
      tablesEmpty.hidden = false;
      tablesEmpty.textContent = tableMessage || 'No table metadata loaded yet. Use Fetch Schema to inspect the database.';
    }
    if (schemaEmpty) {
      schemaEmpty.hidden = false;
      schemaEmpty.textContent = tableMessage || 'No column metadata loaded yet. Use Fetch Schema to inspect the database.';
    }
    if (relationshipsEmpty) {
      relationshipsEmpty.hidden = false;
      relationshipsEmpty.textContent = tableMessage || 'No foreign-key relationships found.';
    }
    setSchemaStatus('', '');
  }

  function showConnectedState(config) {
    isConnected = true;
    currentDbConfig = config;
    databaseCard.hidden = true;
    databaseConnected.hidden = false;

    statusIndicator.className = 'status-indicator status-indicator--connected';
    statusText.textContent = activeCompany ? 'Connected: ' + activeCompany.name : 'Connected';

    connectedDbName.textContent = config.name || 'PostgreSQL Database';
    connectedDbDetails.textContent = `${config.host || 'localhost'}:${config.port || '5432'} · ${config.database || 'public'} · ${typeLabel(config.type)}`;

    if (successBanner) {
      successBanner.hidden = false;
      if (successBannerDescription) {
        successBannerDescription.textContent = `Connected to ${config.database || 'PostgreSQL'} database`;
      }
    }

    resetSchemaDisplay();
    setLastConnected(config.lastTestedAt);
    populateConnectionDetails(config);
  }

  function setSchemaStatus(message, type) {
    if (!schemaStatus) return;
    if (!message) {
      schemaStatus.hidden = true;
      schemaStatus.textContent = '';
      schemaStatus.className = 'schema-status';
      return;
    }
    schemaStatus.hidden = false;
    schemaStatus.textContent = message;
    schemaStatus.className = 'schema-status schema-status--' + (type || 'info');
  }

  function setSchemaBusy(busy, action) {
    schemaBusy = !!busy;
    if (fetchSchemaBtn) {
      fetchSchemaBtn.disabled = !!busy || !isConnected;
      const label = fetchSchemaBtn.querySelector('span');
      if (label) label.textContent = busy && action === 'fetch' ? 'Fetching...' : 'Fetch Schema';
    }
    if (refreshSchemaBtn) {
      refreshSchemaBtn.disabled = !!busy || !isConnected;
      const label = refreshSchemaBtn.querySelector('span');
      if (label) label.textContent = busy && action === 'refresh' ? 'Refreshing...' : 'Refresh Schema';
    }
  }

  function plural(count, word) {
    return count + ' ' + word + (count === 1 ? '' : 's');
  }

  function typeLabel(type) {
    const value = (type || 'postgresql').toLowerCase();
    return value === 'postgresql' ? 'PostgreSQL' : value.toUpperCase();
  }

  function setLastConnected(timestamp) {
    if (!statLastConnected) return;
    const date = timestamp ? new Date(timestamp) : null;
    if (!date || isNaN(date.getTime())) {
      statLastConnected.textContent = '—';
      if (statLastConnectedSub) statLastConnectedSub.textContent = '';
      return;
    }
    statLastConnected.textContent = date.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
    if (statLastConnectedSub) {
      statLastConnectedSub.textContent = date.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
    }
  }

  function updateSchemaStatistics(summary, schemaVersion, schemaCount) {
    const tableCount = summary && summary.table_count !== undefined ? Number(summary.table_count) : null;
    const columnCount = summary && summary.column_count !== undefined ? Number(summary.column_count) : null;

    if (statTables) statTables.textContent = tableCount !== null ? String(tableCount) : '—';
    if (statColumns) statColumns.textContent = columnCount !== null ? String(columnCount) : '—';
    if (statTablesSub) statTablesSub.textContent = schemaCount ? 'in ' + plural(schemaCount, 'schema') : '';
    if (statColumnsSub) statColumnsSub.textContent = tableCount !== null ? 'across ' + plural(tableCount, 'table') : '';

    if (statSchemaVersion) {
      const hasVersion = schemaVersion !== undefined && schemaVersion !== null && schemaVersion !== '';
      if (hasVersion) {
        statSchemaVersion.innerHTML = '<span class="dbx-badge dbx-badge--green">Saved</span>';
        if (statSchemaSub) statSchemaSub.textContent = 'Version ' + schemaVersion;
      } else {
        statSchemaVersion.innerHTML = '<span class="dbx-badge dbx-badge--orange">Not saved</span>';
        if (statSchemaSub) statSchemaSub.textContent = 'Preview only';
      }
    }
  }

  function renderSchema(schemaDocument, options) {
    const mode = options && options.mode ? options.mode : 'stored';
    const stored = mode === 'stored';
    const summary = schemaDocument && schemaDocument.summary ? schemaDocument.summary : {};
    const schemas = schemaDocument && schemaDocument.schemas ? schemaDocument.schemas : [];
    const names = summary.schema_names && summary.schema_names.length
      ? summary.schema_names
      : schemas.map(function (schema) { return schema.name; }).filter(Boolean);

    if (schemaNames) schemaNames.textContent = names.length ? names.join(', ') : '—';
    if (detailSchemas) detailSchemas.textContent = names.length ? names.join(', ') : '—';
    if (schemaLastRefreshed) {
      schemaLastRefreshed.textContent = stored ? formatTimestamp(schemaDocument.last_introspected_at) : 'Not saved yet';
    }
    if (schemaPreviewBadge) schemaPreviewBadge.hidden = stored;

    updateSchemaStatistics(summary, stored ? schemaDocument.schema_version : null, names.length);
    populateTables(schemaDocument);
    populateSchema(schemaDocument);
    populateRelationships(schemaDocument);
  }

  function schemaTables(schemaDocument) {
    const result = [];
    const schemas = schemaDocument && schemaDocument.schemas ? schemaDocument.schemas : [];

    schemas.forEach(function (schema) {
      const tables = schema.tables || [];
      tables.forEach(function (table) {
        result.push({
          schemaName: table.schema || schema.name || '',
          table: table
        });
      });
    });

    return result;
  }

  function htmlNames(values) {
    if (!Array.isArray(values) || values.length === 0) {
      return '<span class="cell-muted">—</span>';
    }
    return values.map(function (value) { return escapeHtml(value); }).join(', ');
  }

  const TABLE_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 10h18M9 4v16"/></svg>';
  const MAX_CHIPS = 8;

  function populateTables(schemaDocument) {
    if (!tablesGrid || !tablesEmpty) return;

    const tables = schemaTables(schemaDocument);
    if (countTables) countTables.textContent = String(tables.length);

    if (tables.length === 0) {
      tablesGrid.innerHTML = '';
      tablesEmpty.hidden = false;
      tablesEmpty.textContent = 'No tables were found in the inspected schemas.';
      return;
    }

    tablesEmpty.hidden = true;
    tablesGrid.innerHTML = tables.map(function (entry) {
      const table = entry.table;
      const columns = table.columns || [];
      const primaryKey = table.primary_key && table.primary_key.columns ? table.primary_key.columns : [];
      const isView = (table.type || 'table') === 'view';

      const meta = plural(columns.length, 'column') +
        (primaryKey.length ? ' · PK ' + primaryKey.join(', ') : '');

      const shown = columns.slice(0, MAX_CHIPS).map(function (column) {
        return '<span class="dbx-chip">' + escapeHtml(column.name || '') + '</span>';
      }).join('');
      const extra = columns.length > MAX_CHIPS
        ? '<span class="dbx-chip dbx-chip--more">+' + (columns.length - MAX_CHIPS) + ' more</span>'
        : '';

      return `<article class="dbx-tcard">
        <div class="dbx-tcard__top">
          <div class="dbx-tcard__name">
            ${TABLE_ICON}
            <h3 title="${escapeHtml(table.name || '')}">${escapeHtml(table.name || '—')}</h3>
          </div>
          <span class="dbx-badge dbx-badge--gray">${escapeHtml(entry.schemaName || '—')}${isView ? ' · view' : ''}</span>
        </div>
        <span class="dbx-tcard__meta">${escapeHtml(meta)}</span>
        <div class="dbx-chips">${shown}${extra}</div>
      </article>`;
    }).join('');
  }

  function populateSchema(schemaDocument) {
    if (!schemaTbody || !schemaEmpty) return;

    const rows = [];
    const schemas = schemaDocument && schemaDocument.schemas ? schemaDocument.schemas : [];

    schemas.forEach(function (schema) {
      (schema.tables || []).forEach(function (table) {
        const schemaName = table.schema || schema.name || '';
        const foreignKeyColumns = [];
        (table.foreign_keys || []).forEach(function (foreignKey) {
          (foreignKey.constrained_columns || []).forEach(function (column) {
            if (foreignKeyColumns.indexOf(column) === -1) foreignKeyColumns.push(column);
          });
        });

        (table.columns || []).forEach(function (column) {
          rows.push({
            schema: schemaName,
            table: table.name || '',
            column: column,
            isForeignKey: foreignKeyColumns.indexOf(column.name) !== -1
          });
        });
      });
    });

    columnRows = rows;
    if (countColumns) countColumns.textContent = String(rows.length);

    // table filter options (schema.table, so equal names in two schemas stay apart)
    if (columnTableFilter) {
      const seen = [];
      rows.forEach(function (row) {
        const key = row.schema + '.' + row.table;
        if (seen.indexOf(key) === -1) seen.push(key);
      });
      columnTableFilter.innerHTML = '<option value="">All tables</option>' + seen.map(function (key) {
        return '<option value="' + escapeHtml(key) + '">' + escapeHtml(key.replace(/^\./, '')) + '</option>';
      }).join('');
    }

    renderColumnRows();
  }

  function renderColumnRows() {
    if (!schemaTbody || !schemaEmpty) return;

    const query = columnSearch ? columnSearch.value.trim().toLowerCase() : '';
    const tableKey = columnTableFilter ? columnTableFilter.value : '';

    const visible = columnRows.filter(function (row) {
      if (tableKey && (row.schema + '.' + row.table) !== tableKey) return false;
      if (!query) return true;
      return String(row.column.name || '').toLowerCase().indexOf(query) !== -1 ||
        String(row.table || '').toLowerCase().indexOf(query) !== -1 ||
        String(row.column.data_type || '').toLowerCase().indexOf(query) !== -1;
    });

    if (columnCountNote) {
      columnCountNote.textContent = visible.length === columnRows.length
        ? plural(columnRows.length, 'column') + ' · scroll to see all'
        : visible.length + ' of ' + plural(columnRows.length, 'column');
    }

    if (visible.length === 0) {
      schemaTbody.innerHTML = '';
      schemaEmpty.hidden = false;
      schemaEmpty.textContent = columnRows.length === 0
        ? 'No columns were found in the inspected schemas.'
        : 'No columns match your search.';
      return;
    }

    schemaEmpty.hidden = true;
    let previousKey = null;
    schemaTbody.innerHTML = visible.map(function (entry) {
      const column = entry.column;
      const key = entry.schema + '.' + entry.table;
      const firstOfTable = key !== previousKey;
      previousKey = key;

      const tableCell = firstOfTable
        ? '<td class="dbx-tn">' + escapeHtml(entry.table || '—') +
          (entry.schema ? '<small>' + escapeHtml(entry.schema) + '</small>' : '') + '</td>'
        : '<td></td>';

      let keys = '';
      if (column.primary_key) keys += '<span class="dbx-key dbx-key--pk">PK</span>';
      if (entry.isForeignKey) keys += '<span class="dbx-key dbx-key--fk">FK</span>';
      if (!keys) keys = '<span class="dbx-none">—</span>';

      return `<tr>
        ${tableCell}
        <td class="dbx-mono">${escapeHtml(column.name || '—')}</td>
        <td><span class="dbx-type">${escapeHtml(column.data_type || '—')}</span></td>
        <td>${keys}</td>
      </tr>`;
    }).join('');
  }

  function relationshipEnd(schemaName, tableName, columns) {
    const parts = [];
    if (schemaName) parts.push(schemaName);
    parts.push(tableName || '—');
    const base = parts.join('.');
    return Array.isArray(columns) && columns.length ? base + '.' + columns.join(', ') : base;
  }

  function populateRelationships(schemaDocument) {
    if (!relationshipsTbody || !relationshipsEmpty) return;

    const relationships = schemaDocument && schemaDocument.relationships ? schemaDocument.relationships : [];
    if (countRelationships) countRelationships.textContent = String(relationships.length);

    if (relationships.length === 0) {
      relationshipsTbody.innerHTML = '';
      relationshipsEmpty.hidden = false;
      relationshipsEmpty.textContent = 'No foreign-key relationships found.';
      return;
    }

    relationshipsEmpty.hidden = true;
    relationshipsTbody.innerHTML = relationships.map(function (relationship) {
      const from = relationshipEnd(relationship.source_schema, relationship.source_table, relationship.source_columns);
      const to = relationshipEnd(relationship.target_schema, relationship.target_table, relationship.target_columns);
      const title = relationship.name ? ' title="' + escapeHtml(relationship.name) + '"' : '';

      return `<tr${title}>
        <td class="dbx-mono">${escapeHtml(from)}</td>
        <td class="dbx-mono">${escapeHtml(to)}</td>
        <td><span class="dbx-badge dbx-badge--gray">Many to one</span></td>
      </tr>`;
    }).join('');
  }

  function populateConnectionDetails(config) {
    if (!config) return;

    if (detailConnName) detailConnName.textContent = config.name || '—';
    if (detailDbType) detailDbType.textContent = typeLabel(config.type);
    if (detailHost) detailHost.textContent = config.host || '—';
    if (detailPort) detailPort.textContent = config.port ? String(config.port) : '—';
    if (detailDbName) detailDbName.textContent = config.database || '—';
    if (detailUsername) detailUsername.textContent = config.username || '—';
    if (detailSsl) detailSsl.textContent = sslModeLabel(config.sslMode, config.ssl);
  }

  function sslModeLabel(mode, enabled) {
    if (!mode) return enabled ? 'Enabled' : 'Disabled';
    if (mode === 'disable') return 'Disabled (disable)';
    return 'Enabled (' + mode + ')';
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

  function sslEnabled(mode) {
    return mode !== 'disable' && mode !== 'allow';
  }

  function openModal(mode) {
    modalMode = mode === 'edit' && currentConnection ? 'edit' : 'create';
    resetModal();

    if (modalMode === 'edit') {
      modalTitle.textContent = 'Edit Connection';
      modalSubtitle.textContent = 'Change the connection details. Leave the password empty to keep the saved one.';
      dbPasswordInput.placeholder = 'Leave empty to keep the saved password';
      document.getElementById('conn-name').value = currentConnection.name;
      document.getElementById('db-host').value = currentConnection.host;
      document.getElementById('db-port').value = currentConnection.port;
      document.getElementById('db-name').value = currentConnection.database_name;
      document.getElementById('db-username').value = currentConnection.username;
      sslCheckbox.checked = sslEnabled(currentConnection.ssl_mode);
    }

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
    submitToken += 1;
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
    modalTitle.textContent = 'Connect Database';
    modalSubtitle.textContent = 'Enter your PostgreSQL details. The connection is tested before it is saved, and the password is stored encrypted.';
    dbPasswordInput.placeholder = 'Enter database password';
    modalTestAgain.disabled = false;
    modalTestAgainLabel.textContent = 'Test Connection';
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
    if (!password && modalMode !== 'edit') {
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
    modalFooter.hidden = false;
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

  function toConfig(connection) {
    return {
      name: connection.name,
      type: connection.db_type,
      host: connection.host,
      port: connection.port,
      database: connection.database_name,
      username: connection.username,
      ssl: sslEnabled(connection.ssl_mode),
      sslMode: connection.ssl_mode,
      lastTestedAt: connection.last_tested_at
    };
  }

  function showConnection(connection) {
    currentConnection = connection;
    showConnectedState(toConfig(connection));
  }

  function sslModeFromForm() {
    const checked = sslCheckbox.checked;
    // Keep an advanced mode (for example verify-full) unless the checkbox was changed
    if (modalMode === 'edit' && currentConnection && sslEnabled(currentConnection.ssl_mode) === checked) {
      return currentConnection.ssl_mode;
    }
    return checked ? 'require' : 'disable';
  }

  function formDetails() {
    const details = {
      host: document.getElementById('db-host').value.trim(),
      port: parseInt(document.getElementById('db-port').value, 10),
      database_name: document.getElementById('db-name').value.trim(),
      username: document.getElementById('db-username').value.trim(),
      ssl_mode: sslModeFromForm()
    };
    const password = dbPasswordInput.value;
    if (password) details.password = password;
    return details;
  }

  function setProgress(step, finished) {
    progressSteps.querySelectorAll('.progress-step').forEach(function (element) {
      const number = Number(element.dataset.step);
      element.classList.toggle('progress-step--complete', finished ? number <= 2 : number < step);
      element.classList.toggle('progress-step--active', !finished && number === step);
    });
    const width = finished ? 100 : step === 1 ? 45 : 80;
    progressBarFill.style.width = width + '%';
    progressBarFill.parentElement.setAttribute('aria-valuenow', String(width));
    progressStatus.textContent = finished ? 'Connected' : step === 1 ? 'Testing the connection...' : 'Saving...';
  }

  function showServerFieldErrors(error) {
    let shown = false;
    Object.keys(error.fields || {}).forEach(function (name) {
      if (SERVER_FIELD_IDS[name]) {
        setFieldError(SERVER_FIELD_IDS[name], error.fields[name]);
        shown = true;
      }
    });
    return shown;
  }

  function handleModalSubmit(event) {
    event.preventDefault();

    if (!activeCompany) {
      notify('Create a company first.', 'info');
      return;
    }

    if (!validateForm()) return;

    hideConnectionError();

    const token = ++submitToken;
    const companyId = activeCompany.id;
    const payload = formDetails();
    payload.name = document.getElementById('conn-name').value.trim();
    payload.db_type = document.getElementById('db-type').value;

    modalForm.hidden = true;
    modalFooter.hidden = true;
    modalFooterSubmitting.hidden = false;
    modalProgress.hidden = false;
    setProgress(1);

    api.put('/companies/' + encodeURIComponent(companyId) + '/database', payload).then(function (connection) {
      if (token !== submitToken) {
        // The dialog was closed while saving: just show the saved state
        return loadConnection();
      }
      setProgress(2, true);
      const wasEdit = modalMode === 'edit';
      showConnection(connection);
      closeModal();
      notify(wasEdit ? 'Connection updated.' : 'Database connected.', 'success');
      loadStoredSchema(companyId);
    }).catch(function (error) {
      if (token !== submitToken) return;

      modalProgress.hidden = true;
      modalFooterSubmitting.hidden = true;
      modalFooter.hidden = false;
      modalForm.hidden = false;

      if (!showServerFieldErrors(error)) {
        showConnectionError(error.message, 'db-host');
      }
    });
  }

  function handleTestAgain() {
    if (!activeCompany) return;
    if (!validateForm()) return;

    hideConnectionError();
    modalTestAgain.disabled = true;
    modalTestAgainLabel.textContent = 'Testing...';

    api.post('/companies/' + encodeURIComponent(activeCompany.id) + '/database/test', formDetails()).then(function (result) {
      if (result.success) {
        notify('Connection successful' + (result.server_version ? ' (' + result.server_version.split(' on ')[0] + ')' : '') + '.', 'success');
      } else {
        showConnectionError(result.message, 'db-host');
      }
    }).catch(function (error) {
      if (!showServerFieldErrors(error)) showConnectionError(error.message, 'db-host');
    }).then(function () {
      modalTestAgain.disabled = false;
      modalTestAgainLabel.textContent = 'Test Connection';
    });
  }

  function handleRetryConnection() {
    if (typeof modalForm.requestSubmit === 'function') modalForm.requestSubmit();
    else modalForm.dispatchEvent(new Event('submit', { cancelable: true }));
  }

  function handleEditClick() {
    openModal('edit');
  }

  function handleTestSavedClick() {
    if (!isConnected || !activeCompany) return;

    const label = testDbBtn.querySelector('span');
    testDbBtn.disabled = true;
    label.textContent = 'Testing...';

    api.post('/companies/' + encodeURIComponent(activeCompany.id) + '/database/test', {}).then(function (result) {
      notify(result.success ? 'Connection successful.' : result.message, result.success ? 'success' : 'error');
      return loadConnection();
    }).catch(function (error) {
      notify(error.message, 'error');
    }).then(function () {
      testDbBtn.disabled = false;
      label.textContent = 'Test Connection';
    });
  }

  function handleDisconnectClick() {
    if (!isConnected || !activeCompany) return;

    const confirmed = window.confirm('Remove the saved database connection for "' + activeCompany.name + '"? You can connect again at any time.');
    if (!confirmed) return;

    const label = disconnectDbBtn.querySelector('span');
    disconnectDbBtn.disabled = true;
    label.textContent = 'Disconnecting...';

    api.del('/companies/' + encodeURIComponent(activeCompany.id) + '/database').then(function () {
      currentConnection = null;
      showDisconnectedState();
      notify('Database disconnected.', 'success');
    }).catch(function (error) {
      notify(error.message, 'error');
    }).then(function () {
      disconnectDbBtn.disabled = false;
      label.textContent = 'Disconnect';
    });
  }

  function schemaPath(companyId) {
    return '/companies/' + encodeURIComponent(companyId) + '/database';
  }

  function isSchemaRequestCurrent(token, companyId) {
    return token === schemaRequestToken && isConnected && activeCompany && activeCompany.id === companyId;
  }

  function describeSchemaChanges(changes) {
    if (!changes) return '';
    const parts = [];
    if (changes.tables_added) parts.push(changes.tables_added + ' table' + (changes.tables_added === 1 ? '' : 's') + ' added');
    if (changes.tables_removed) parts.push(changes.tables_removed + ' table' + (changes.tables_removed === 1 ? '' : 's') + ' removed');
    if (changes.tables_changed) parts.push(changes.tables_changed + ' table' + (changes.tables_changed === 1 ? '' : 's') + ' changed');
    if (changes.columns_added) parts.push(changes.columns_added + ' column' + (changes.columns_added === 1 ? '' : 's') + ' added');
    if (changes.columns_removed) parts.push(changes.columns_removed + ' column' + (changes.columns_removed === 1 ? '' : 's') + ' removed');
    if (changes.relationships_added) parts.push(changes.relationships_added + ' relationship' + (changes.relationships_added === 1 ? '' : 's') + ' added');
    if (changes.relationships_removed) parts.push(changes.relationships_removed + ' relationship' + (changes.relationships_removed === 1 ? '' : 's') + ' removed');
    if (changes.indexes_added) parts.push(changes.indexes_added + ' index' + (changes.indexes_added === 1 ? '' : 'es') + ' added');
    if (changes.indexes_removed) parts.push(changes.indexes_removed + ' index' + (changes.indexes_removed === 1 ? '' : 'es') + ' removed');
    return parts.length ? ' ' + parts.join(', ') + '.' : '';
  }

  function showSchemaError(error) {
    if (!error || error.status === 401) return;
    const message = error.message || 'The schema operation failed. Please try again.';
    setSchemaStatus(message, 'error');
    notify(message, 'error');
  }

  function loadStoredSchema(companyId) {
    const token = ++schemaRequestToken;
    setSchemaBusy(true);
    setSchemaStatus('Loading saved schema metadata...', 'loading');

    return api.get(schemaPath(companyId) + '/schema/summary').then(function () {
      if (!isSchemaRequestCurrent(token, companyId)) return null;

      return api.get(schemaPath(companyId) + '/schema').then(function (schemaDocument) {
        if (!isSchemaRequestCurrent(token, companyId)) return;
        renderSchema(schemaDocument, { mode: 'stored' });
        setSchemaStatus('', '');
      });
    }).catch(function (error) {
      if (!isSchemaRequestCurrent(token, companyId)) return;
      if (error.status === 401) return;

      if (error.status === 404) {
        resetSchemaDisplay('No schema metadata has been saved for this connection yet. Use Fetch Schema to inspect it.');
        setSchemaStatus('No schema metadata has been saved yet. Fetch it to explore tables and relationships.', 'info');
        return;
      }

      resetSchemaDisplay('Schema metadata could not be loaded.');
      setSchemaStatus(error.message || 'Schema metadata could not be loaded.', 'error');
    }).then(function () {
      if (token === schemaRequestToken) setSchemaBusy(false);
    });
  }

  function handleFetchSchemaClick() {
    if (!isConnected || !activeCompany || schemaBusy) return;

    const companyId = activeCompany.id;
    const token = ++schemaRequestToken;

    setSchemaBusy(true, 'fetch');
    setSchemaStatus('Fetching schema metadata from the connected database...', 'loading');

    api.post(schemaPath(companyId) + '/schema/introspect').then(function (schemaDocument) {
      if (!isSchemaRequestCurrent(token, companyId)) return;

      renderSchema(schemaDocument, { mode: 'preview' });
      setSchemaStatus('', ''); // the orange "Preview not saved" notice already says this
      notify('Schema fetched. Preview only until you refresh it.', 'success');
    }).catch(function (error) {
      if (!isSchemaRequestCurrent(token, companyId)) return;
      showSchemaError(error);
    }).then(function () {
      if (token === schemaRequestToken) setSchemaBusy(false);
    });
  }

  function handleRefreshSchemaClick() {
    if (!isConnected || !activeCompany || schemaBusy) return;

    const companyId = activeCompany.id;
    const token = ++schemaRequestToken;

    setSchemaBusy(true, 'refresh');
    setSchemaStatus('Refreshing schema metadata from the connected database...', 'loading');

    api.post(schemaPath(companyId) + '/schema/refresh').then(function (result) {
      if (!isSchemaRequestCurrent(token, companyId)) return null;

      return api.get(schemaPath(companyId) + '/schema').then(function (schemaDocument) {
        if (!isSchemaRequestCurrent(token, companyId)) return;

        renderSchema(schemaDocument, { mode: 'stored' });
        const savedMessage = result && result.status === 'unchanged'
          ? 'Schema refreshed. No changes were detected.'
          : 'Schema refreshed and saved.';
        const version = result && result.schema_version ? result.schema_version : schemaDocument.schema_version;
        setSchemaStatus(
          savedMessage + (version ? ' Version ' + version + '.' : '') + describeSchemaChanges(result && result.changes),
          'success'
        );
        notify(savedMessage, 'success');
      });
    }).catch(function (error) {
      if (!isSchemaRequestCurrent(token, companyId)) return;
      showSchemaError(error);
    }).then(function () {
      if (token === schemaRequestToken) setSchemaBusy(false);
    });
  }

  // ---------- companies ----------

  function renderCompanies() {
    companySelect.innerHTML = '';

    companies.forEach(function (company) {
      const option = document.createElement('option');
      option.value = company.id;
      option.textContent = company.name;
      companySelect.appendChild(option);
    });

    const hasCompany = companies.length > 0;

    if (!hasCompany) {
      const option = document.createElement('option');
      option.value = '';
      option.textContent = 'No company yet';
      companySelect.appendChild(option);
    } else {
      companySelect.value = activeCompany.id;
    }

    companySelect.disabled = !hasCompany;
    companyRenameBtn.disabled = !hasCompany;
    companyDeleteBtn.disabled = !hasCompany;
    connectDbBtn.disabled = !hasCompany;
    companyBar.classList.toggle('is-empty', !hasCompany);
    companyHint.textContent = hasCompany
      ? 'Each company has its own database connection.'
      : 'Create your first company, then connect its database.';
  }

  function loadConnection() {
    if (!activeCompany) {
      currentConnection = null;
      showDisconnectedState();
      return Promise.resolve();
    }

    const companyId = activeCompany.id;

    return api.get('/companies/' + encodeURIComponent(companyId) + '/database').then(function (connection) {
      if (!activeCompany || activeCompany.id !== companyId) return;
      showConnection(connection);
      return loadStoredSchema(companyId);
    }).catch(function (error) {
      if (!activeCompany || activeCompany.id !== companyId) return;
      if (error.status === 404) {
        currentConnection = null;
        showDisconnectedState();
      } else {
        notify(error.message, 'error');
      }
    });
  }

  function loadCompanies(preferredId) {
    return session.loadCompanies(true).then(function (list) {
      companies = list;
      if (preferredId) session.setActiveCompanyId(preferredId);
      activeCompany = session.pickActiveCompany(companies);
      if (window.QAStore && window.QAStore.setCompany) {
        window.QAStore.setCompany(activeCompany ? activeCompany.id : null);
      }
      renderCompanies();
      return loadConnection();
    }).catch(function (error) {
      notify(error.message, 'error');
    });
  }

  function openCompanyModal(mode) {
    companyModalMode = mode;
    companyModalTitle.textContent = mode === 'rename' ? 'Rename company' : 'New company';
    companyNameInput.value = mode === 'rename' && activeCompany ? activeCompany.name : '';
    setCompanyError('');
    companyModal.hidden = false;
    companyModal.setAttribute('aria-hidden', 'false');
    modalOverlay.setAttribute('aria-hidden', 'false');
    document.body.style.overflow = 'hidden';
    setTimeout(function () { companyNameInput.focus(); companyNameInput.select(); }, 100);
  }

  function closeCompanyModal() {
    companyModal.hidden = true;
    companyModal.setAttribute('aria-hidden', 'true');
    modalOverlay.setAttribute('aria-hidden', 'true');
    document.body.style.overflow = '';
  }

  function setCompanyError(message) {
    document.getElementById('company-name-field').classList.toggle('is-invalid', !!message);
    document.getElementById('company-name-error').textContent = message || '';
  }

  function handleCompanySubmit(event) {
    event.preventDefault();

    const name = companyNameInput.value.trim();

    if (name.length < 2) {
      setCompanyError('Company name must be at least 2 characters.');
      companyNameInput.focus();
      return;
    }

    setCompanyError('');
    companyModalSubmit.disabled = true;

    const request = companyModalMode === 'rename'
      ? api.put('/companies/' + encodeURIComponent(activeCompany.id), { name: name })
      : api.post('/companies/', { name: name });

    request.then(function (company) {
      closeCompanyModal();
      notify(companyModalMode === 'rename' ? 'Company renamed.' : 'Company created.', 'success');
      return loadCompanies(company.id);
    }).catch(function (error) {
      setCompanyError((error.fields && error.fields.name) || error.message);
    }).then(function () {
      companyModalSubmit.disabled = false;
    });
  }

  function handleCompanyDelete() {
    if (!activeCompany) return;

    const confirmed = window.confirm('Delete the company "' + activeCompany.name + '"? Its saved database connection will be removed too. This cannot be undone.');
    if (!confirmed) return;

    companyDeleteBtn.disabled = true;

    api.del('/companies/' + encodeURIComponent(activeCompany.id)).then(function () {
      session.setActiveCompanyId('');
      notify('Company deleted.', 'success');
      return loadCompanies();
    }).catch(function (error) {
      notify(error.message, 'error');
      companyDeleteBtn.disabled = false;
    });
  }

  function handleCompanyChange() {
    session.setActiveCompanyId(companySelect.value);
    activeCompany = session.pickActiveCompany(companies);
    if (window.QAStore && window.QAStore.setCompany) {
      window.QAStore.setCompany(activeCompany ? activeCompany.id : null);
    }
    currentConnection = null;
    showDisconnectedState();
    loadConnection();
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
      if (!companyModal.hidden) closeCompanyModal();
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
    connectDbBtn.addEventListener('click', function () { openModal('create'); });
    if (columnSearch) columnSearch.addEventListener('input', renderColumnRows);
    if (columnTableFilter) columnTableFilter.addEventListener('change', renderColumnRows);
    modalClose.addEventListener('click', closeModal);
    modalCancel.addEventListener('click', closeModal);
    if (modalCancelSubmitting) modalCancelSubmitting.addEventListener('click', closeModal);
    modalOverlay.addEventListener('click', function () {
      if (!connectModal.hidden) closeModal();
      if (!companyModal.hidden) closeCompanyModal();
    });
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
    editDbBtn.addEventListener('click', handleEditClick);
    testDbBtn.addEventListener('click', handleTestSavedClick);

    companySelect.addEventListener('change', handleCompanyChange);
    companyNewBtn.addEventListener('click', function () { openCompanyModal('create'); });
    companyRenameBtn.addEventListener('click', function () { openCompanyModal('rename'); });
    companyDeleteBtn.addEventListener('click', handleCompanyDelete);
    companyForm.addEventListener('submit', handleCompanySubmit);
    companyModalClose.addEventListener('click', closeCompanyModal);
    companyModalCancel.addEventListener('click', closeCompanyModal);
    fetchSchemaBtn.addEventListener('click', handleFetchSchemaClick);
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
    connectDbBtn.disabled = true;

    // The page is shown only after the session is confirmed; then load real data
    session.whenReady().then(function () { return loadCompanies(); });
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
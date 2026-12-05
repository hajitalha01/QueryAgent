(function () {
  'use strict';

  const tableHeadRow = document.getElementById('data-table-head-row');
  const dataTableBody = document.getElementById('data-table-body');
  const tableEmptyState = document.getElementById('table-empty-state');
  const downloadCsvBtn = document.getElementById('download-csv-btn');

  const newChatBtn = document.getElementById('new-chat-btn');
  const sidebar = document.getElementById('sidebar');
  const sidebarOverlay = document.getElementById('sidebar-overlay');
  const profileTrigger = document.getElementById('profile-trigger');
  const profileDropdown = document.getElementById('profile-dropdown');
  const recentChatsList = document.getElementById('recent-chats-list');

  let currentResult = null;

  function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
  }

  function normalizeResult(result) {
    if (!result || typeof result !== 'object') return null;
    const columns = Array.isArray(result.columns) ? result.columns : [];
    const rows = Array.isArray(result.rows) ? result.rows : [];
    if (!columns.length || !rows.length) return null;
    return {
      id: result.id || null,
      question: result.question || '',
      explanation: result.explanation || '',
      columns: columns,
      rows: rows,
      totalRecords: typeof result.totalRecords === 'number' ? result.totalRecords : rows.length
    };
  }

  function cellValue(value) {
    if (value === null || value === undefined) return '';
    return String(value);
  }

  function renderResult(result) {
    currentResult = result;
    tableHeadRow.innerHTML = '';
    dataTableBody.innerHTML = '';

    result.columns.forEach(function (column) {
      const th = document.createElement('th');
      th.setAttribute('scope', 'col');
      th.setAttribute('role', 'columnheader');
      th.textContent = column && column.name ? column.name : String(column);
      tableHeadRow.appendChild(th);
    });

    result.rows.forEach(function (row) {
      const tr = document.createElement('tr');
      tr.setAttribute('role', 'row');
      result.columns.forEach(function (column, index) {
        const td = document.createElement('td');
        td.setAttribute('role', 'cell');
        const key = column && column.name ? column.name : column;
        const value = row && typeof row === 'object' && !Array.isArray(row) ? row[key] : row[index];
        td.textContent = cellValue(value);
        tr.appendChild(td);
      });
      dataTableBody.appendChild(tr);
    });

    tableEmptyState.hidden = true;
    downloadCsvBtn.disabled = false;
  }

  function showEmptyState() {
    currentResult = null;
    tableHeadRow.innerHTML = '';
    dataTableBody.innerHTML = '';
    tableEmptyState.hidden = false;
    downloadCsvBtn.disabled = true;
  }

  function csvEscape(value) {
    const text = cellValue(value);
    if (/[",\n\r]/.test(text)) {
      return '"' + text.replace(/"/g, '""') + '"';
    }
    return text;
  }

  function handleDownloadCsv() {
    if (!currentResult || !currentResult.rows.length) return;

    const header = currentResult.columns.map(function (column) {
      return csvEscape(column && column.name ? column.name : column);
    }).join(',');

    const lines = currentResult.rows.map(function (row) {
      return currentResult.columns.map(function (column, index) {
        const key = column && column.name ? column.name : column;
        const value = row && typeof row === 'object' && !Array.isArray(row) ? row[key] : row[index];
        return csvEscape(value);
      }).join(',');
    });

    const csvContent = [header].concat(lines).join('\r\n');
    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    const baseName = (currentResult.question || 'query-results')
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-+|-+$/g, '')
      .slice(0, 40) || 'query-results';
    link.download = baseName + '-' + new Date().toISOString().slice(0, 10) + '.csv';
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(link.href);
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

  function loadSelectedResult() {
    let raw = null;
    try {
      raw = sessionStorage.getItem('qa_selected_result');
      sessionStorage.removeItem('qa_selected_result');
    } catch (e) {
      raw = null;
    }
    if (!raw) {
      showEmptyState();
      return;
    }
    let parsed = null;
    try {
      parsed = JSON.parse(raw);
    } catch (e) {
      parsed = null;
    }
    const result = normalizeResult(parsed);
    if (result) {
      renderResult(result);
    } else {
      showEmptyState();
    }
  }

  function init() {
    downloadCsvBtn.addEventListener('click', handleDownloadCsv);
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
    loadSelectedResult();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
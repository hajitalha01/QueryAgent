(function () {
  'use strict';

  const composerForm = document.getElementById('composer-form');
  const composerInput = document.getElementById('composer-input');
  const sendBtn = document.getElementById('send-btn');
  const micBtn = document.getElementById('mic-btn');
  const suggestionsGrid = document.getElementById('suggestions-grid');
  const chatSection = document.getElementById('chat-section');
  const chatMessages = document.getElementById('chat-messages');
  const sidebarOverlay = document.getElementById('sidebar-overlay');
  const profileTrigger = document.getElementById('profile-trigger');
  const profileDropdown = document.getElementById('profile-dropdown');
  const recentChatsList = document.getElementById('recent-chats-list');

  const api = window.QA && window.QA.api;
  const session = window.QA && window.QA.session;

  const ACTIVE_CONVERSATION_KEY = 'qa_active_conversation';
  const NEW_CHAT_FLAG = 'qa_new_chat_pending';
  const LEGACY_STORE_KEYS = ['qa_conversations', 'qa_query_results'];

  let speechRecognition = null;
  let isRecording = false;
  let pendingTranscript = '';
  let lastUserMessage = '';

  let companyId = null;
  let companyConnectionId = null;
  let activeConversationId = null;
  let conversationList = [];
  let isSubmitting = false;
  let submitSequence = 0;

  function initSpeechRecognition() {
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) {
      micBtn.hidden = true;
      return;
    }

    speechRecognition = new SpeechRecognition();
    speechRecognition.continuous = true;
    speechRecognition.interimResults = true;
    speechRecognition.lang = navigator.language || 'en-US';

    speechRecognition.onresult = function (event) {
      let interimTranscript = '';
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const transcript = event.results[i][0].transcript;
        if (event.results[i].isFinal) {
          pendingTranscript += transcript + ' ';
        } else {
          interimTranscript += transcript;
        }
      }
      composerInput.value = (pendingTranscript + interimTranscript).trim();
      composerInput.style.height = 'auto';
      composerInput.style.height = Math.min(composerInput.scrollHeight, 160) + 'px';
      updateSendButton();
    };

    speechRecognition.onerror = function (event) {
      console.warn('Speech recognition error:', event.error);
      stopRecording();
    };

    speechRecognition.onend = function () {
      if (isRecording) {
        speechRecognition.start();
      }
    };
  }

  function startRecording() {
    if (!speechRecognition || isRecording) return;
    try {
      pendingTranscript = '';
      speechRecognition.start();
      isRecording = true;
      micBtn.setAttribute('aria-pressed', 'true');
      micBtn.setAttribute('aria-label', 'Stop voice input');
      composerInput.placeholder = 'Listening...';
    } catch (e) {
      console.warn('Could not start speech recognition:', e);
    }
  }

  function stopRecording() {
    if (!speechRecognition || !isRecording) return;
    try {
      speechRecognition.stop();
    } catch (e) {
      console.warn('Could not stop speech recognition:', e);
    }
    isRecording = false;
    micBtn.setAttribute('aria-pressed', 'false');
    micBtn.setAttribute('aria-label', 'Start voice input');
    composerInput.placeholder = 'Ask QueryAgent about your business data...';
  }

  function toggleRecording() {
    if (isRecording) {
      stopRecording();
    } else {
      startRecording();
    }
  }

  function autoResizeTextarea() {
    composerInput.style.height = 'auto';
    composerInput.style.height = Math.min(composerInput.scrollHeight, 160) + 'px';
  }

  function updateSendButton() {
    const hasContent = composerInput.value.trim().length > 0;
    sendBtn.disabled = isSubmitting || !hasContent;
  }

  function setSubmitting(submitting) {
    isSubmitting = submitting;
    composerInput.setAttribute('aria-busy', String(submitting));
    updateSendButton();
  }

  function clearComposer() {
    composerInput.value = '';
    composerInput.style.height = 'auto';
    pendingTranscript = '';
    updateSendButton();
    composerInput.focus();
  }

  function toast(message, type) {
    if (window.QA && typeof window.QA.toast === 'function') {
      window.QA.toast(message, type || 'info');
    }
  }

  function setWelcomeVisible(visible) {
    const el = document.getElementById('welcomeSection');
    if (!el) return;
    el.classList.toggle('is-hidden', !visible);
  }

  function showChatInterface() {
    setWelcomeVisible(false);
    chatSection.hidden = false;
    composerInput.focus();
  }

  function showWelcomeInterface() {
    chatSection.hidden = true;
    setWelcomeVisible(true);
    chatMessages.innerHTML = '';
    clearComposer();
  }

  function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
  }

  function formatTimeLabel(value) {
    const date = value ? new Date(value) : new Date();
    if (isNaN(date.getTime())) return '';
    return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  }

  const STATUS_LABELS = {
    ready: 'Understood',
    clarification_required: 'Clarification needed',
    unsupported: 'Unsupported'
  };

  const OUTCOME_LABELS = {
    validated: 'Understood',
    generation_failed: 'Generation failed',
    validation_rejected: 'Validation rejected',
    validation_pending: 'Validation pending',
    clarification_required: 'Clarification needed',
    unsupported: 'Unsupported',
    legacy_ready: 'Understood'
  };

  const OUTCOME_CLASSES = {
    generation_failed: 'chat-message--generation-failed',
    validation_rejected: 'chat-message--validation-rejected',
    validation_pending: 'chat-message--validation-pending',
    clarification_required: 'chat-message--clarification',
    unsupported: 'chat-message--unsupported'
  };

  const OUTCOME_STATUS_CLASSES = {
    generation_failed: 'message-status--generation-failed',
    validation_rejected: 'message-status--validation-rejected',
    validation_pending: 'message-status--validation-pending'
  };

  const MAX_RENDERED_VALIDATION_ISSUES = 50;
  const MAX_VALIDATION_ISSUE_CODE_LENGTH = 64;
  const MAX_VALIDATION_ISSUE_MESSAGE_LENGTH = 512;

  function normalizeValidationIssues(value) {
    const issues = [];
    if (!Array.isArray(value)) return issues;
    value.slice(0, MAX_RENDERED_VALIDATION_ISSUES).forEach(function (item) {
      if (!item || typeof item !== 'object') return;
      const rawMessage = typeof item.message === 'string' ? item.message : '';
      if (!rawMessage.trim()) return;
      const code = typeof item.code === 'string'
        ? item.code.trim().slice(0, MAX_VALIDATION_ISSUE_CODE_LENGTH)
        : '';
      issues.push({
        code: code,
        message: rawMessage.slice(0, MAX_VALIDATION_ISSUE_MESSAGE_LENGTH)
      });
    });
    return issues;
  }

  function readOutcomeField(source, metadata, key) {
    if (source && source[key] !== undefined && source[key] !== null) {
      return source[key];
    }
    if (metadata && metadata[key] !== undefined && metadata[key] !== null) {
      return metadata[key];
    }
    return null;
  }

  function extractAssistantOutcome(source, options) {
    const src = source && typeof source === 'object' && !Array.isArray(source)
      ? source
      : {};
    const assistant = src.assistant_message &&
      typeof src.assistant_message === 'object' &&
      !Array.isArray(src.assistant_message)
      ? src.assistant_message
      : null;

    let metadata = {};
    if (assistant && assistant.metadata_json &&
        typeof assistant.metadata_json === 'object' &&
        !Array.isArray(assistant.metadata_json)) {
      metadata = assistant.metadata_json;
    } else if (src.metadata_json &&
               typeof src.metadata_json === 'object' &&
               !Array.isArray(src.metadata_json)) {
      metadata = src.metadata_json;
    }

    const understanding = metadata.question_understanding &&
      typeof metadata.question_understanding === 'object' &&
      !Array.isArray(metadata.question_understanding)
      ? metadata.question_understanding
      : {};

    let understandingStatus = null;
    if (typeof src.understanding_status === 'string' && src.understanding_status) {
      understandingStatus = src.understanding_status;
    } else if (typeof understanding.status === 'string' && understanding.status) {
      understandingStatus = understanding.status;
    }

    const rawGenerationStatus = readOutcomeField(src, metadata, 'generation_status');
    const generationStatus = typeof rawGenerationStatus === 'string' && rawGenerationStatus
      ? rawGenerationStatus
      : null;

    const rawGenerationError = readOutcomeField(src, metadata, 'generation_error');
    const generationError = typeof rawGenerationError === 'string' && rawGenerationError.trim()
      ? rawGenerationError
      : null;

    const rawValidationStatus = readOutcomeField(src, metadata, 'validation_status');
    const validationStatus = typeof rawValidationStatus === 'string' && rawValidationStatus
      ? rawValidationStatus
      : null;

    const validationIssues = normalizeValidationIssues(
      readOutcomeField(src, metadata, 'validation_issues')
    );

    const rawClarificationQuestion = readOutcomeField(src, metadata, 'clarification_question');
    const clarificationQuestion = typeof rawClarificationQuestion === 'string' &&
      rawClarificationQuestion.trim()
      ? rawClarificationQuestion
      : null;

    const rawExplanation = readOutcomeField(src, metadata, 'explanation');
    const explanation = typeof rawExplanation === 'string' && rawExplanation.trim()
      ? rawExplanation
      : null;

    let executionStatus = null;
    let executionError = null;
    let queryResult = null;
    if (options && options.includeExecution === true) {
      if (typeof src.execution_status === 'string' && src.execution_status) {
        executionStatus = src.execution_status;
      }
      if (typeof src.execution_error === 'string' && src.execution_error.trim()) {
        executionError = src.execution_error;
      }
      if (src.query_result && typeof src.query_result === 'object' &&
          !Array.isArray(src.query_result)) {
        queryResult = src.query_result;
      }
    }

    let kind = '';
    if (understandingStatus === 'clarification_required') {
      kind = 'clarification_required';
    } else if (understandingStatus === 'unsupported') {
      kind = 'unsupported';
    } else if (generationStatus === 'failed') {
      kind = 'generation_failed';
    } else if (validationStatus === 'rejected') {
      kind = 'validation_rejected';
    } else if (validationStatus === 'pending') {
      kind = 'validation_pending';
    } else if (validationStatus === 'validated') {
      kind = 'validated';
    } else if (understandingStatus === 'ready') {
      kind = 'legacy_ready';
    }

    return {
      kind: kind,
      label: kind && OUTCOME_LABELS[kind] ? OUTCOME_LABELS[kind] : '',
      understandingStatus: understandingStatus,
      generationStatus: generationStatus,
      generationError: generationError,
      validationStatus: validationStatus,
      validationIssues: validationIssues,
      clarificationQuestion: clarificationQuestion,
      explanation: explanation,
      executionStatus: executionStatus,
      executionError: executionError,
      queryResult: queryResult
    };
  }

  function outcomeDisplayContent(content, outcome) {
    const persistedContent = typeof content === 'string' ? content : '';
    if (!outcome || !outcome.kind) return persistedContent;

    if (outcome.kind === 'clarification_required') {
      return outcome.clarificationQuestion || persistedContent ||
        'Could you clarify what you would like to know?';
    }

    if (outcome.kind === 'unsupported') {
      return outcome.explanation || persistedContent ||
        "I can't answer that question using the available database schema.";
    }

    if (outcome.kind === 'generation_failed' ||
        outcome.kind === 'validation_rejected' ||
        outcome.kind === 'validation_pending') {
      if (persistedContent && !/ready\s+for\s+analysis/i.test(persistedContent)) {
        return persistedContent;
      }
      if (outcome.kind === 'generation_failed') {
        return outcome.generationError
          ? 'SQL generation failed: ' + outcome.generationError
          : 'SQL generation failed.';
      }
      if (outcome.kind === 'validation_rejected') {
        if (outcome.validationIssues && outcome.validationIssues.length) {
          return 'SQL validation rejected the generated query: ' +
            outcome.validationIssues[0].message;
        }
        return 'SQL validation rejected the generated query.';
      }
      return 'SQL validation is pending.';
    }

    return persistedContent;
  }

  function createValidationIssuesElement(issues) {
    const normalized = normalizeValidationIssues(issues);
    if (!normalized.length) return null;

    const wrapper = document.createElement('div');
    wrapper.className = 'message-issues';

    const title = document.createElement('div');
    title.className = 'message-issues__title';
    title.textContent = 'Validation issues';
    wrapper.appendChild(title);

    const list = document.createElement('ul');
    list.className = 'message-issues__list';
    normalized.forEach(function (issue) {
      const item = document.createElement('li');
      item.className = 'message-issues__item';
      item.textContent = issue.message;
      list.appendChild(item);
    });
    wrapper.appendChild(list);
    return wrapper;
  }

  function addMessage(role, content, data) {
    data = data || {};
    showChatInterface();

    const outcome = data.outcome && typeof data.outcome === 'object' ? data.outcome : null;
    const outcomeKind = outcome && outcome.kind ? outcome.kind : '';
    const understandingStatus = data.status ||
      (outcome && outcome.understandingStatus) ||
      undefined;

    let className = 'chat-message' + (role === 'user' ? ' chat-message--user' : '');
    if (data.isError) className += ' chat-message--error';
    if (data.isLoading) className += ' chat-message--loading';
    if (outcomeKind) {
      if (OUTCOME_CLASSES[outcomeKind]) className += ' ' + OUTCOME_CLASSES[outcomeKind];
    } else {
      if (understandingStatus === 'clarification_required') className += ' chat-message--clarification';
      if (understandingStatus === 'unsupported') className += ' chat-message--unsupported';
    }

    const messageDiv = document.createElement('div');
    messageDiv.className = className;
    messageDiv.setAttribute('role', 'listitem');
    if (understandingStatus) {
      messageDiv.setAttribute('data-understanding-status', understandingStatus);
    }
    if (outcomeKind) {
      messageDiv.setAttribute('data-outcome', outcomeKind);
    }

    const avatarSvg = role === 'user'
      ? '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg>'
      : '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><path d="M12 16v-4"/><path d="M12 8h.01"/></svg>';

    const roleLabel = role === 'user' ? 'You' : 'QueryAgent';
    const roleClass = role === 'user' ? 'message-role--user' : 'message-role--assistant';
    const time = formatTimeLabel(data.createdAt);
    const statusLabelText = role === 'assistant'
      ? (outcome && outcome.label
          ? outcome.label
          : (understandingStatus && STATUS_LABELS[understandingStatus]
              ? STATUS_LABELS[understandingStatus]
              : ''))
      : '';

    messageDiv.innerHTML = `
      <div class="message-avatar" aria-hidden="true">
        <span class="avatar" style="background-color: ${role === 'user' ? 'var(--qa-primary)' : 'var(--qa-teal)'};">
          ${avatarSvg}
        </span>
      </div>
      <div class="message-content">
        <div class="message-header">
          <span class="message-role ${roleClass}">${roleLabel}</span>
          <span class="message-time">${escapeHtml(time)}</span>
        </div>
        <div class="message-text">${escapeHtml(content)}</div>`;

    // Render query result table if execution was successful and data is available
    if (role === 'assistant' && data.execution_status === 'success' && data.query_result) {
      const qr = data.query_result;
      const columns = Array.isArray(qr.columns) ? qr.columns : [];
      const rows = Array.isArray(qr.rows) ? qr.rows : [];
      let tableHtml = '';
      
      // Build table only if we have columns and rows
      if (columns.length > 0) {
        // Build table HTML with escapeHtml for all values
        let theadHtml = '<thead><tr>';
        columns.forEach(function (col) {
          theadHtml += '<th>' + escapeHtml(col) + '</th>';
        });
        theadHtml += '</tr></thead>';
        
        let tbodyHtml = '<tbody>';
        rows.forEach(function (row) {
          if (!Array.isArray(row)) return;
          tbodyHtml += '<tr>';
          row.forEach(function (cell) {
            // Escape cell values; handle null/undefined gracefully
            const cellValue = cell !== null && cell !== undefined ? String(cell) : '';
            tbodyHtml += '<td>' + escapeHtml(cellValue) + '</td>';
          });
          tbodyHtml += '</tr>';
        });
        tbodyHtml += '</tbody>';
        
        // Truncation notice
        let truncationNotice = '';
        if (qr.truncated) {
          truncationNotice = '<tr><td colspan="' + escapeHtml(String(columns.length)) + '" class="truncation-notice">' +
            'Note: Results were truncated at ' + escapeHtml(String(qr.row_count)) + ' rows; the query may have returned more rows.' +
            '</td></tr>';
        }
        
        tableHtml = '<table class="query-result-table">' + theadHtml + tbodyHtml + truncationNotice + '</table>';
      }
      
      // Insert table into message content div
      const messageContent = messageDiv.querySelector('.message-content');
      if (messageContent) {
        messageContent.innerHTML += '<div class="query-result-container">' + tableHtml + '</div>';
      }
    }

    // Render validated-safe outcome details with DOM text nodes only.
    if (role === 'assistant' && outcome) {
      const issuesEl = createValidationIssuesElement(outcome.validationIssues);
      if (issuesEl) {
        const messageContent = messageDiv.querySelector('.message-content');
        if (messageContent) messageContent.appendChild(issuesEl);
      }
    }

    if (statusLabelText) {
      const statusEl = document.createElement('div');
      statusEl.className = 'message-status';
      if (outcomeKind && OUTCOME_STATUS_CLASSES[outcomeKind]) {
        statusEl.className += ' ' + OUTCOME_STATUS_CLASSES[outcomeKind];
      }
      statusEl.textContent = statusLabelText;
      messageDiv.appendChild(statusEl);
    }

    chatMessages.appendChild(messageDiv);

    if (role === 'assistant' && data.isError) {
      const retryBtn = document.createElement('button');
      retryBtn.type = 'button';
      retryBtn.className = 'retry-btn';
      retryBtn.textContent = 'Retry';
      retryBtn.title = 'Put your last message back in the composer';
      retryBtn.addEventListener('click', function () {
        // Refill only: the failed request may already have saved the
        // user message server-side, so auto-resubmitting could duplicate it.
        composerInput.value = lastUserMessage;
        autoResizeTextarea();
        updateSendButton();
        composerInput.focus();
      });
      messageDiv.querySelector('.message-content').appendChild(retryBtn);
    }

    chatMessages.scrollTop = chatMessages.scrollHeight;
    return messageDiv;
  }

  function removeLoadingIndicator(el) {
    if (el && el.parentNode) {
      el.parentNode.removeChild(el);
    }
  }

  // ---------- backend conversation handling ----------

  function companyBasePath() {
    return '/companies/' + encodeURIComponent(companyId);
  }

  function setActiveConversationId(id) {
    activeConversationId = id;
    try {
      if (id) {
        sessionStorage.setItem(ACTIVE_CONVERSATION_KEY, id);
      } else {
        sessionStorage.removeItem(ACTIVE_CONVERSATION_KEY);
      }
    } catch (e) { /* storage unavailable */ }
  }

  function clearLegacyDemoStorage() {
    // Remove the old demo-mode local conversation store so it can never
    // be rendered again; conversation data now lives only on the server.
    LEGACY_STORE_KEYS.forEach(function (key) {
      try { localStorage.removeItem(key); } catch (e) { /* ignore */ }
    });
  }

  function renderRecent(list) {
    if (window.QAStore) {
      if (Array.isArray(list)) QAStore.setConversations(list);
      else QAStore.renderRecent();
      return;
    }
    if (!recentChatsList) return;
    recentChatsList.innerHTML = '';
    const emptyState = document.createElement('li');
    emptyState.className = 'empty-recent';
    emptyState.textContent = 'No recent chats';
    recentChatsList.appendChild(emptyState);
  }

  function loadConversationList() {
    if (window.QAStore) {
      return QAStore.reload().then(function (list) {
        conversationList = Array.isArray(list) ? list : [];
        return conversationList;
      });
    }
    return api.get(companyBasePath() + '/conversations?limit=50').then(function (list) {
      conversationList = Array.isArray(list) ? list : [];
      renderRecent(conversationList);
      return conversationList;
    });
  }

  function refreshConversationList() {
    if (!companyId) return Promise.resolve();
    return loadConversationList().catch(function () { /* keep current sidebar */ });
  }

  function loadConversationFromServer(id) {
    setActiveConversationId(id);
    renderRecent();
    return api.get(companyBasePath() + '/conversations/' + encodeURIComponent(id) + '/messages?limit=200')
      .then(function (messages) {
        chatMessages.innerHTML = '';
        (messages || []).forEach(function (m) {
          if (m.role === 'user' || m.role === 'assistant') {
            const outcome = m.role === 'assistant'
              ? extractAssistantOutcome(m)
              : null;
            const content = m.role === 'assistant'
              ? outcomeDisplayContent(m.content, outcome)
              : m.content;
            addMessage(m.role, content, {
              createdAt: m.created_at,
              status: outcome && outcome.understandingStatus
                ? outcome.understandingStatus
                : undefined,
              outcome: outcome || undefined
            });
          }
        });
        if (!messages || !messages.length) {
          showWelcomeInterface();
          return;
        }
        showChatInterface();
      })
      .catch(function (err) {
        setActiveConversationId(null);
        refreshConversationList();
        showWelcomeInterface();
        toast(friendlyLoadError(err), 'error');
      });
  }

  function ensureConversation(message) {
    if (activeConversationId) {
      return Promise.resolve(activeConversationId);
    }
    if (!companyId) {
      return Promise.reject(new Error('No company is available. Create a company first, then start a chat.'));
    }
    const body = { title: message.slice(0, 80) };
    if (companyConnectionId) {
      body.database_connection_id = companyConnectionId;
    }
    return api.post(companyBasePath() + '/conversations', body).then(function (conv) {
      setActiveConversationId(conv.id);
      if (window.QAStore) {
        QAStore.upsert(conv);
      } else {
        conversationList.unshift(conv);
        renderRecent();
      }
      return conv.id;
    });
  }

  function friendlySubmitError(err) {
    const status = err && err.status;
    if (status === 404) {
      return 'This conversation or its database connection could not be found. Start a new chat, or connect your database first.';
    }
    if (status === 409) {
      return (err.message || 'Please connect a database and refresh its schema, then try again.');
    }
    if (status === 422) {
      return 'Please check your message and try again.';
    }
    if (status === 502) {
      return 'The model returned an unreadable response. Please rephrase your question and try again.';
    }
    if (status === 503) {
      return 'The local model is currently unavailable. Please try again later.';
    }
    if (status === 0) {
      return err.message || 'Cannot reach the QueryAgent server.';
    }
    if (!status) {
      return err && err.message ? err.message : 'Something went wrong. Please try again.';
    }
    return 'Something went wrong. Please try again.';
  }

  function friendlyLoadError(err) {
    if (err && err.status === 404) {
      return 'That conversation could not be found. It may have been deleted.';
    }
    return (err && err.message) || 'The conversation could not be loaded.';
  }

  function handleAssistantResponse(data) {
    const assistant = data && data.assistant_message;
    const outcome = extractAssistantOutcome(data, { includeExecution: true });
    const content = outcomeDisplayContent(
      assistant && assistant.content,
      outcome
    );
    if (!assistant || !content) {
      addMessage('assistant', 'QueryAgent could not understand that question. Please try again.', { isError: true });
      return;
    }
    // Pass query result and execution status for potential table display
    addMessage('assistant', content, {
      status: outcome.understandingStatus || undefined,
      outcome: outcome,
      createdAt: assistant.created_at,
      execution_status: outcome.executionStatus,
      execution_error: outcome.executionError,
      query_result: outcome.queryResult
    });
  }

  function handleSubmit(event) {
    event.preventDefault();
    if (isSubmitting) return;
    const message = composerInput.value.trim();
    if (!message) return;
    lastUserMessage = message;

    addMessage('user', message);
    clearComposer();
    setSubmitting(true);
    const mySequence = ++submitSequence;
    const loadingEl = addMessage('assistant', 'Understanding your question...', { isLoading: true });

    ensureConversation(message)
      .then(function (conversationId) {
        return api.post(
          companyBasePath() + '/conversations/' + encodeURIComponent(conversationId) + '/messages',
          { content: message }
        );
      })
      .then(function (data) {
        removeLoadingIndicator(loadingEl);
        if (mySequence !== submitSequence) return null; // user started a new chat meanwhile
        handleAssistantResponse(data);
        return refreshConversationList();
      })
      .catch(function (err) {
        removeLoadingIndicator(loadingEl);
        if (mySequence !== submitSequence) return;
        addMessage('assistant', friendlySubmitError(err), { isError: true });
      })
      .then(function () {
        setSubmitting(false);
        composerInput.focus();
      });
  }

  function resetForNewChat() {
    submitSequence += 1;
    setActiveConversationId(null);
    showWelcomeInterface();
    renderRecent();
  }

  function restoreActiveConversation() {
    let pendingNew = false;
    try {
      pendingNew = sessionStorage.getItem(NEW_CHAT_FLAG) === '1';
      if (pendingNew) sessionStorage.removeItem(NEW_CHAT_FLAG);
    } catch (e) { /* ignore */ }
    if (pendingNew) {
      showWelcomeInterface();
      return;
    }

    let savedId = null;
    try { savedId = sessionStorage.getItem(ACTIVE_CONVERSATION_KEY); } catch (e) { /* ignore */ }
    const stillExists = savedId && conversationList.some(function (conv) { return conv.id === savedId; });
    if (stillExists) {
      loadConversationFromServer(savedId);
    } else {
      if (savedId) setActiveConversationId(null);
      showWelcomeInterface();
    }
  }

  function initBackend() {
    clearLegacyDemoStorage();
    if (!api || !session) {
      renderRecent([]);
      showWelcomeInterface();
      return;
    }

    const storeReady = window.QAStore && window.QAStore.init
      ? window.QAStore.init()
      : session.whenReady().then(function () {
          return session.loadCompanies(true);
        }).then(function (companies) {
          const company = session.pickActiveCompany(companies || []);
          if (window.QAStore) window.QAStore.setCompany(company ? company.id : null);
          return company ? window.QAStore.reload() : [];
        });

    storeReady
      .then(function () {
        companyId = window.QAStore && window.QAStore.getCompanyId
          ? window.QAStore.getCompanyId()
          : null;
        if (!companyId) {
          conversationList = [];
          renderRecent();
          showWelcomeInterface();
          return null;
        }
        return api.get(companyBasePath() + '/database').then(function (connection) {
          companyConnectionId = connection && connection.id ? connection.id : null;
        }, function (err) {
          if (err.status === 404) {
            companyConnectionId = null;
            return;
          }
          throw err;
        });
      })
      .then(function () {
        if (!companyId) return null;
        conversationList = window.QAStore && window.QAStore.list
          ? window.QAStore.list()
          : conversationList;
        restoreActiveConversation();
      })
      .catch(function (err) {
        renderRecent();
        showWelcomeInterface();
        toast((err && err.message) || 'The chat could not be connected to the server.', 'error');
      });
  }

  function handleKeydown(event) {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      if (composerInput.value.trim()) {
        handleSubmit(event);
      }
    }
  }

  function handleSuggestionClick(event) {
    const card = event.target.closest('.suggestion-card');
    if (!card) return;
    const suggestion = card.dataset.suggestion;
    if (suggestion) {
      composerInput.value = suggestion;
      autoResizeTextarea();
      updateSendButton();
      composerInput.focus();
      composerForm.dispatchEvent(new Event('submit', { cancelable: true }));
    }
  }

  function closeSidebar() {
    const sidebar = document.getElementById('sidebar');
    if (sidebar) sidebar.setAttribute('aria-hidden', 'true');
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
      if (isRecording) stopRecording();
    }
  }

  function init() {
    initSpeechRecognition();

    composerInput.addEventListener('input', function () {
      autoResizeTextarea();
      updateSendButton();
    });

    composerInput.addEventListener('keydown', handleKeydown);

    composerForm.addEventListener('submit', handleSubmit);

    sendBtn.addEventListener('click', function (event) {
      handleSubmit(event);
    });

    micBtn.addEventListener('click', toggleRecording);

    if (suggestionsGrid) {
      suggestionsGrid.addEventListener('click', handleSuggestionClick);
    }

    document.addEventListener('qa:newchat', function () {
      try { sessionStorage.removeItem(NEW_CHAT_FLAG); } catch (e) { /* ignore */ }
      resetForNewChat();
    });

    document.addEventListener('qa:loadconversation', function (event) {
      if (event.detail && event.detail.id && companyId) {
        loadConversationFromServer(event.detail.id);
      }
    });

    document.addEventListener('qa:conversationdeleted', function (event) {
      const deletedId = event.detail && event.detail.id;
      if (!deletedId) return;
      conversationList = window.QAStore && window.QAStore.list
        ? window.QAStore.list()
        : conversationList.filter(function (conv) { return conv.id !== deletedId; });
      if (deletedId === activeConversationId) {
        resetForNewChat();
      }
    });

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

    initBackend();
    updateSendButton();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();

(function () {
  'use strict';

  const composerForm = document.getElementById('composer-form');
  const composerInput = document.getElementById('composer-input');
  const sendBtn = document.getElementById('send-btn');
  const micBtn = document.getElementById('mic-btn');
  const suggestionsSection = document.querySelector('.suggestions-section');
  const suggestionsGrid = document.getElementById('suggestions-grid');
  const welcomeSection = document.getElementById('welcome-section');
  const chatSection = document.getElementById('chat-section');
  const chatMessages = document.getElementById('chat-messages');
  const kpiTopProductValue = null;
  const kpiTopProductDesc = null;
  const kpiTopShareValue = null;
  const kpiTopShareDesc = null;
  const kpiTotalSalesValue = null;
  const kpiTotalSalesDesc = null;
  const insightsList = null;
  const followupChips = null;
  const copyAnswerBtn = null;
  const explainMoreBtn = null;
  const createDashboardBtn = null;
  const newChatBtn = document.getElementById('new-chat-btn');
  const sidebar = document.getElementById('sidebar');
  const sidebarOverlay = document.getElementById('sidebar-overlay');
  const profileTrigger = document.getElementById('profile-trigger');
  const profileDropdown = document.getElementById('profile-dropdown');
  const recentChatsList = document.getElementById('recent-chats-list');
  const connectionStatus = document.getElementById('connection-status');

  let speechRecognition = null;
  let isRecording = false;
  let pendingTranscript = '';
  let lastUserMessage = '';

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
    sendBtn.disabled = !hasContent;
  }

  function clearComposer() {
    composerInput.value = '';
    composerInput.style.height = 'auto';
    pendingTranscript = '';
    updateSendButton();
    composerInput.focus();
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
    if (window.QAStore) {
      QAStore.clearActive();
      QAStore.renderRecent();
    }
  }

  function loadConversation(id) {
    if (!window.QAStore) return;
    var conv = QAStore.get(id);
    if (!conv || !conv.messages || !conv.messages.length) {
      showWelcomeInterface();
      return;
    }
    chatMessages.innerHTML = '';
    conv.messages.forEach(function (m) {
      addMessage(m.role, m.content, m);
    });
    QAStore.setActive(id);
    showChatInterface();
    QAStore.renderRecent();
  }

  function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
  }

  function getTemporaryResponse(message) {
    const normalized = message.trim().toLowerCase();
    if (normalized === 'hello') {
      return 'Hello! Welcome to QueryAgent.';
    }
    return 'Server is currently unavailable. Please try again later.';
  }

  // TEMPORARY FRONTEND DEMO HOOK - remove when the backend returns real query results.
  function getDemoQueryResult(message) {
    const normalized = message.trim().toLowerCase();
    if (normalized === 'demo data') {
      return {
        columns: [
          { name: 'Product Name', dataType: 'text' },
          { name: 'Total Sales', dataType: 'numeric' },
          { name: 'Region', dataType: 'text' }
        ],
        rows: [
          { 'Product Name': 'Widget A', 'Total Sales': 1200, 'Region': 'North' },
          { 'Product Name': 'Widget B', 'Total Sales': 950, 'Region': 'South' }
        ],
        totalRecords: 2
      };
    }
    return null;
  }

  function addMessage(role, content, data) {
    showChatInterface();

    const messageDiv = document.createElement('div');
    messageDiv.className = 'chat-message' + (role === 'user' ? ' chat-message--user' : '') + (data && data.isError ? ' chat-message--error' : '');
    messageDiv.setAttribute('role', role === 'user' ? 'listitem' : 'listitem');

    const responseId = data && data.responseId ? data.responseId : null;
    if (responseId) {
      messageDiv.setAttribute('data-response-id', responseId);
    }

    const avatarSvg = role === 'user'
      ? '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg>'
      : '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><path d="M12 16v-4"/><path d="M12 8h.01"/></svg>';

    const roleLabel = role === 'user' ? 'You' : 'QueryAgent';
    const roleClass = role === 'user' ? 'message-role--user' : 'message-role--assistant';
    const time = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });

    const hasQueryData = role === 'assistant' && data && data.hasQueryData && responseId;
    const viewDataBtn = hasQueryData
      ? `<button class="message-action-btn" type="button" data-action="view-data" data-response-id="${escapeHtml(responseId)}" aria-label="View Data" title="View Data">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7z"/>
            <circle cx="12" cy="12" r="3"/>
          </svg>
        </button>`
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
          <span class="message-time">${time}</span>
        </div>
        <div class="message-text">${escapeHtml(content)}</div>
        ${viewDataBtn ? `<div class="message-actions">${viewDataBtn}</div>` : ''}
      </div>
    `;

    chatMessages.appendChild(messageDiv);
    if (role === 'assistant' && data && data.isError) {
      const retryBtn = document.createElement('button');
      retryBtn.type = 'button';
      retryBtn.className = 'retry-btn';
      retryBtn.textContent = 'Retry';
      retryBtn.addEventListener('click', function () {
        if (lastUserMessage) {
          composerInput.value = lastUserMessage;
          autoResizeTextarea();
          updateSendButton();
          handleSubmit(new Event('submit', { cancelable: true }));
        }
      });
      messageDiv.querySelector('.message-content').appendChild(retryBtn);
    }
    chatMessages.scrollTop = chatMessages.scrollHeight;
  }

  function handleSubmit(event) {
    event.preventDefault();
    const message = composerInput.value.trim();
    if (!message) {
      return;
    }
    lastUserMessage = message;

    var convId = window.QAStore ? QAStore.ensureActive() : null;
    if (convId) QAStore.append(convId, 'user', message);

    addMessage('user', message);
    clearComposer();

    setTimeout(function () {
      const response = getTemporaryResponse(message);
      const isError = response.indexOf('unavailable') !== -1;
      const responseId = 'r-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 7);
      let hasQueryData = false;

      // TEMPORARY FRONTEND DEMO HOOK - remove when the backend returns real query results.
      var demoResult = getDemoQueryResult(message);
      if (demoResult) {
        demoResult.id = responseId;
        demoResult.question = message;
        demoResult.explanation = response;
      }

      if (window.QAStore) {
        var queryResult = QAStore.setQueryResult(responseId, demoResult || {
          id: responseId,
          question: message,
          explanation: response,
          columns: [],
          rows: []
        });
        hasQueryData = queryResult === true;
      }

      if (convId) QAStore.append(convId, 'assistant', response, { responseId: responseId, hasQueryData: hasQueryData });
      addMessage('assistant', response, { isError: isError, responseId: responseId, hasQueryData: hasQueryData });
    }, 500);
  }

  function handleViewDataClick(event) {
    const btn = event.target.closest('[data-action="view-data"]');
    if (!btn) return;
    var responseId = btn.getAttribute('data-response-id');
    if (!responseId || !window.QAStore) return;
    var result = QAStore.getQueryResult(responseId);
    if (!result) return;
    try {
      sessionStorage.setItem('qa_selected_result', JSON.stringify(result));
    } catch (e) {
      return;
    }
    window.location.href = 'see-data.html';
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
      if (isRecording) stopRecording();
    }
  }

  function updateRecentChats() {
    if (window.QAStore) {
      QAStore.renderRecent();
      return;
    }
    recentChatsList.innerHTML = '';
    const emptyState = document.createElement('li');
    emptyState.className = 'empty-recent';
    emptyState.textContent = 'No recent chats';
    recentChatsList.appendChild(emptyState);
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

    suggestionsGrid.addEventListener('click', handleSuggestionClick);

    chatMessages.addEventListener('click', handleViewDataClick);

    document.addEventListener('qa:newchat', function () {
      if (window.QAStore) {
        QAStore.consumeNewFlag();
      }
      showWelcomeInterface();
    });

    document.addEventListener('qa:loadconversation', function (event) {
      if (event.detail && event.detail.id) {
        loadConversation(event.detail.id);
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

    if (window.QAStore) {
      if (QAStore.consumeNewFlag()) {
        showWelcomeInterface();
      } else {
        var activeId = QAStore.getActive();
        if (activeId) {
          loadConversation(activeId);
        } else {
          showWelcomeInterface();
        }
      }
    } else {
      updateRecentChats();
    }
    updateSendButton();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
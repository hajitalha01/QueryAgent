(function () {
  'use strict';

  function showToast(message, type) {
    if (window.QA && typeof window.QA.toast === 'function') {
      window.QA.toast(message, type || 'info');
    }
  }

  const API = {
    voiceSupported: 'SpeechRecognition' in window || 'webkitSpeechRecognition' in window,
    synthesisSupported: 'speechSynthesis' in window,
    recognition: null,
    isListening: false,
    voiceRepliesEnabled: false,
    currentMode: 'text',
    pendingReplies: 0
  };

  const elements = {
    conversation: null,
    input: null,
    sendBtn: null,
    micBtn: null,
    attachBtn: null,
    chartBtn: null,
    voiceRepliesToggle: null,
    modeBtns: null,
    suggestionChips: null,
    assistantStatus: null,
    connectionStatus: null
  };

  function initElements() {
    elements.conversation = document.getElementById('assistant-conversation');
    elements.input = document.getElementById('assistant-input');
    elements.sendBtn = document.getElementById('send-btn');
    elements.micBtn = document.getElementById('mic-btn');
    elements.attachBtn = document.getElementById('attach-btn');
    elements.chartBtn = document.getElementById('chart-action-btn');
    elements.voiceRepliesToggle = document.getElementById('voice-replies');
    elements.modeBtns = document.querySelectorAll('.mode-btn');
    elements.suggestionChips = document.querySelectorAll('.suggestion-chip');
    elements.assistantStatus = document.getElementById('assistant-status');
    elements.connectionStatus = document.getElementById('connection-status');
  }

  function initVoiceRecognition() {
    if (!API.voiceSupported) {
      return;
    }

    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    API.recognition = new SpeechRecognition();
    API.recognition.continuous = false;
    API.recognition.interimResults = false;
    API.recognition.lang = navigator.language || 'en-US';

    API.recognition.onstart = () => {
      API.isListening = true;
      updateMicButtonState();
    };

    API.recognition.onresult = (event) => {
      const transcript = event.results[0][0].transcript.trim();
      if (transcript) {
        elements.input.value = transcript;
        autoResizeTextarea(elements.input);
        sendMessage(transcript);
      }
    };

    API.recognition.onerror = (event) => {
      console.error('[HelpAssistant] Speech recognition error:', event.error);
      handleRecognitionError(event.error);
      API.isListening = false;
      updateMicButtonState();
    };

    API.recognition.onend = () => {
      API.isListening = false;
      updateMicButtonState();
    };
  }

  function handleRecognitionError(error) {
    let message = 'Voice input error. ';
    switch (error) {
      case 'not-allowed':
      case 'permission-denied':
        message += 'Microphone permission was denied. Please enable it in your browser settings.';
        break;
      case 'no-speech':
        message += 'No speech detected. Please try again.';
        break;
      case 'network':
        message += 'Network error. Please check your connection.';
        break;
      case 'aborted':
        message = '';
        break;
      default:
        message += 'Please try again or use text input.';
    }
    if (message) {
      showToast(message, 'error');
    }
  }

  function updateMicButtonState() {
    if (!elements.micBtn) return;

    if (!API.voiceSupported) {
      elements.micBtn.hidden = true;
      return;
    }

    elements.micBtn.hidden = false;
    elements.micBtn.setAttribute('aria-pressed', API.isListening.toString());

    if (API.isListening) {
      elements.micBtn.setAttribute('aria-label', 'Stop voice input');
      elements.micBtn.classList.add('listening');
    } else {
      elements.micBtn.setAttribute('aria-label', 'Start voice input');
      elements.micBtn.classList.remove('listening');
    }
  }

  function toggleListening() {
    if (!API.recognition) return;

    if (API.isListening) {
      API.recognition.stop();
    } else {
      try {
        API.recognition.start();
      } catch (e) {
        console.error('[HelpAssistant] Failed to start recognition:', e);
        showToast('Could not start voice input. Please try again.', 'error');
      }
    }
  }

  function initVoiceRepliesToggle() {
    if (!elements.voiceRepliesToggle) return;

    if (!API.synthesisSupported) {
      elements.voiceRepliesToggle.disabled = true;
      elements.voiceRepliesToggle.parentElement.title = 'Speech synthesis not supported in this browser';
      return;
    }

    elements.voiceRepliesToggle.addEventListener('change', () => {
      API.voiceRepliesEnabled = elements.voiceRepliesToggle.checked;
    });
  }

  function initModeSelector() {
    elements.modeBtns.forEach(btn => {
      btn.addEventListener('click', () => {
        const mode = btn.dataset.mode;
        if (mode === API.currentMode) return;

        if (mode === 'voice' && !API.voiceSupported) {
          showToast('Voice input is not supported in this browser', 'error');
          return;
        }

        API.currentMode = mode;
        elements.modeBtns.forEach(b => {
          b.classList.toggle('mode-btn--active', b.dataset.mode === mode);
          b.setAttribute('aria-pressed', b.dataset.mode === mode);
        });

        if (mode === 'voice' && !API.isListening) {
          toggleListening();
        } else if (mode === 'text' && API.isListening) {
          API.recognition.stop();
        }

        elements.input.placeholder = mode === 'voice'
          ? 'Listening... or type your question'
          : 'Ask me about QueryAgent...';
      });
    });
  }

  function initSuggestionChips() {
    elements.suggestionChips.forEach(chip => {
      chip.addEventListener('click', () => {
        const topic = chip.dataset.topic;
        handleSuggestionTopic(topic);
      });
    });
  }

  function initFaq() {
    document.querySelectorAll('.faq-question').forEach((btn) => {
      btn.addEventListener('click', () => {
        const item = btn.closest('.faq-item');
        if (!item) return;
        const isOpen = item.classList.toggle('faq-item--open');
        btn.setAttribute('aria-expanded', String(isOpen));
      });
    });
  }

  function handleSuggestionTopic(topic) {
    const topicMessages = {
      'connect-database': 'How do I connect a database to QueryAgent?',
      'ask-questions': 'How do I ask business questions in QueryAgent?',
      'create-dashboard': 'How do I create a dashboard?',
      'fix-error': 'How do I fix common errors in QueryAgent?'
    };

    const message = topicMessages[topic];
    if (message) {
      sendMessage(message);
    }
  }

  function initComposer() {
    const form = document.getElementById('assistant-composer');
    if (!form) return;

    form.addEventListener('submit', (e) => {
      e.preventDefault();
      submitInput();
    });

    // Enter sends, Shift+Enter inserts a new line (IME composition is left alone)
    elements.input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        submitInput();
      }
    });

    elements.input.addEventListener('input', () => {
      autoResizeTextarea(elements.input);
      updateSendState();
    });

    if (elements.chartBtn) {
      elements.chartBtn.addEventListener('click', () => {
        window.location.href = 'dashboard-templates.html';
      });
    }

    if (elements.micBtn) {
      elements.micBtn.addEventListener('click', toggleListening);
    }

    updateSendState();
  }

  function submitInput() {
    const message = elements.input.value.trim();
    if (message) {
      sendMessage(message);
    }
  }

  function updateSendState() {
    if (!elements.sendBtn) return;
    elements.sendBtn.disabled = !elements.input.value.trim();
  }

  function autoResizeTextarea(textarea) {
    textarea.style.height = 'auto';
    textarea.style.height = Math.min(textarea.scrollHeight, 120) + 'px';
  }

  function sendMessage(text) {
    text = (text || '').trim();
    if (!text) return;

    addMessage(text, 'user');
    elements.input.value = '';
    autoResizeTextarea(elements.input);

    if (API.isListening && API.recognition) {
      API.recognition.stop();
    }

    API.pendingReplies += 1;
    updateSendState();
    const typingEl = showTypingIndicator();

    // Reply is produced by the assistant backend. Until it is connected the
    // existing "unavailable" response is shown, exactly as before.
    setTimeout(() => {
      typingEl.remove();
      addBackendUnavailableResponse();
      API.pendingReplies -= 1;
      updateSendState();
      elements.input.focus();
    }, 700);
  }

  const AVATAR_ICON = '<path d="M12 2l3.09 6.26L22 9.27l-5 4.87 1.18 6.88L12 17.77l-6.18 3.25L7 14.14 2 9.27l6.91-1.01L12 2z"/>';

  function buildMessage(role, innerHtml) {
    const messageEl = document.createElement('article');
    messageEl.className = `message message--${role}`;
    messageEl.dataset.messageId = `msg-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    messageEl.innerHTML = `
      <div class="message-avatar" aria-hidden="true">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${AVATAR_ICON}</svg>
      </div>
      <div class="message-content">
        <div class="message-text">${innerHtml}</div>
      </div>
    `;
    return messageEl;
  }

  function addMessage(text, role) {
    const messageEl = buildMessage(role, escapeHtml(text));
    elements.conversation.appendChild(messageEl);
    scrollToBottom();
    return messageEl;
  }

  function showTypingIndicator() {
    const el = buildMessage('assistant', '<span class="typing-dots" aria-label="Assistant is typing"><span></span><span></span><span></span></span>');
    el.classList.add('message--typing');
    elements.conversation.appendChild(el);
    scrollToBottom();
    return el;
  }

  function addBackendUnavailableResponse() {
    const message = 'Help assistant is currently unavailable. Backend integration is required.';
    addMessage(message, 'assistant');

    if (API.voiceRepliesEnabled && API.synthesisSupported) {
      speakText(message);
    }
  }

  function speakText(text) {
    if (!API.synthesisSupported || !API.voiceRepliesEnabled) return;

    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = navigator.language || 'en-US';
    utterance.rate = 1;
    utterance.pitch = 1;
    utterance.volume = 1;
    window.speechSynthesis.speak(utterance);
  }

  function scrollToBottom() {
    const el = elements.conversation;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
    // Re-run after layout so the newest message is always fully in view
    requestAnimationFrame(() => {
      el.scrollTop = el.scrollHeight;
    });
  }

  function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
  }

  function updateConnectionStatus() {
    if (!elements.connectionStatus) return;

    const isConnected = localStorage.getItem('qa_db_connected') === 'true';
    const indicator = elements.connectionStatus.querySelector('.status-indicator');
    const statusText = elements.connectionStatus.querySelector('.status-text');

    if (isConnected) {
      indicator.classList.remove('status-indicator--disconnected');
      indicator.classList.add('status-indicator--connected');
      statusText.textContent = 'Connected';
    } else {
      indicator.classList.remove('status-indicator--connected');
      indicator.classList.add('status-indicator--disconnected');
      statusText.textContent = 'Not connected';
    }
  }

  function init() {
    initElements();
    initVoiceRecognition();
    initVoiceRepliesToggle();
    initModeSelector();
    initSuggestionChips();
    initFaq();
    initComposer();
    updateConnectionStatus();

    window.addEventListener('storage', updateConnectionStatus);
    document.addEventListener('visibilitychange', updateConnectionStatus);

    scrollToBottom();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
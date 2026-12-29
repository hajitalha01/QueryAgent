(function () {
  'use strict';

  var api = window.QA && window.QA.api;
  var loadingEl = document.getElementById('shared-loading');
  var errorEl = document.getElementById('shared-error');
  var errorTitle = document.getElementById('shared-error-title');
  var errorText = document.getElementById('shared-error-text');
  var conversationEl = document.getElementById('shared-conversation');
  var titleEl = document.getElementById('shared-title');
  var messagesEl = document.getElementById('shared-messages');
  var emptyEl = document.getElementById('shared-empty');

  function getToken() {
    try {
      return new URLSearchParams(window.location.search).get('token') || '';
    } catch (e) {
      return '';
    }
  }

  function formatTime(value) {
    if (!value) return '';
    var date = new Date(value);
    if (isNaN(date.getTime())) return '';
    return date.toLocaleString([], {
      year: 'numeric',
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit'
    });
  }

  function showError(title, text) {
    if (loadingEl) loadingEl.hidden = true;
    if (conversationEl) conversationEl.hidden = true;
    if (errorTitle) errorTitle.textContent = title;
    if (errorText) errorText.textContent = text;
    if (errorEl) errorEl.hidden = false;
  }

  function renderMessage(message) {
    var role = message && (message.role === 'user' || message.role === 'assistant')
      ? message.role
      : null;
    if (!role) return null;

    var item = document.createElement('article');
    item.className = 'shared-message shared-message--' + role;
    item.setAttribute('role', 'listitem');

    var meta = document.createElement('div');
    meta.className = 'shared-message__meta';

    var roleEl = document.createElement('span');
    roleEl.className = 'shared-message__role';
    roleEl.textContent = role === 'user' ? 'You' : 'QueryAgent';

    var timeEl = document.createElement('span');
    timeEl.className = 'shared-message__time';
    timeEl.textContent = formatTime(message.created_at);

    meta.appendChild(roleEl);
    meta.appendChild(timeEl);

    var textEl = document.createElement('div');
    textEl.className = 'shared-message__text';
    textEl.textContent = typeof message.content === 'string' ? message.content : '';

    item.appendChild(meta);
    item.appendChild(textEl);
    return item;
  }

  function renderConversation(data) {
    if (loadingEl) loadingEl.hidden = true;
    if (errorEl) errorEl.hidden = true;
    if (conversationEl) conversationEl.hidden = false;

    var title = data && typeof data.title === 'string' && data.title.trim()
      ? data.title.trim()
      : 'Shared conversation';
    titleEl.textContent = title;
    document.title = title + ' - QueryAgent';

    messagesEl.innerHTML = '';
    var messages = data && Array.isArray(data.messages) ? data.messages : [];
    var rendered = 0;
    messages.forEach(function (message) {
      var node = renderMessage(message);
      if (node) {
        messagesEl.appendChild(node);
        rendered += 1;
      }
    });
    if (emptyEl) emptyEl.hidden = rendered > 0;
  }

  function init() {
    if (!api) {
      showError('This shared chat is unavailable', 'The QueryAgent client could not be loaded.');
      return;
    }

    var token = getToken();
    if (!token) {
      showError(
        'This share link is incomplete',
        'The link does not contain a share token. Ask the owner for a complete link.'
      );
      return;
    }

    api.get('/shared/conversations/' + encodeURIComponent(token), { skipAuthRedirect: true })
      .then(function (data) {
        renderConversation(data);
      })
      .catch(function (err) {
        if (err && err.status === 404) {
          showError(
            'This shared chat is unavailable',
            'The link may be invalid, or the shared conversation may have been deleted.'
          );
          return;
        }
        showError(
          'This shared chat could not be loaded',
          (err && err.message) || 'Please try again in a moment.'
        );
      });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();

(function () {
  'use strict';

  var STORE_KEY = 'qa_conversations';
  var ACTIVE_KEY = 'qa_active_conversation';
  var NEW_FLAG = 'qa_new_chat_pending';

  function readAll() {
    try {
      var raw = localStorage.getItem(STORE_KEY);
      var parsed = raw ? JSON.parse(raw) : [];
      return Array.isArray(parsed) ? parsed : [];
    } catch (e) {
      return [];
    }
  }

  function writeAll(list) {
    try {
      localStorage.setItem(STORE_KEY, JSON.stringify(list));
    } catch (e) {
      /* storage unavailable */
    }
  }

  var RESULT_STORE_KEY = 'qa_query_results';

  function readResults() {
    try {
      var raw = localStorage.getItem(RESULT_STORE_KEY);
      var parsed = raw ? JSON.parse(raw) : {};
      return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : {};
    } catch (e) {
      return {};
    }
  }

  function writeResults(map) {
    try {
      localStorage.setItem(RESULT_STORE_KEY, JSON.stringify(map));
    } catch (e) {
      /* storage unavailable */
    }
  }

  function normalizeResult(result) {
    if (!result || typeof result !== 'object') return null;
    var columns = Array.isArray(result.columns) ? result.columns : [];
    var rows = Array.isArray(result.rows) ? result.rows : [];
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

  function setQueryResult(id, result) {
    if (!id) return false;
    var normalized = normalizeResult(result);
    if (!normalized) return false;
    var map = readResults();
    map[id] = normalized;
    writeResults(map);
    return true;
  }

  function getQueryResult(id) {
    if (!id) return null;
    return normalizeResult(readResults()[id]);
  }

  function uid() {
    return 'c-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 7);
  }

  function escapeHtml(text) {
    var div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
  }

  function formatTime(ts) {
    try {
      return new Date(ts).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    } catch (e) {
      return '';
    }
  }

  var ICON_DOTS = '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="5" cy="12" r="1.8"/><circle cx="12" cy="12" r="1.8"/><circle cx="19" cy="12" r="1.8"/></svg>';
  var ICON_CHAT = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>';
  var ICON_PIN = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 17v5"/><path d="M9 10.8a2 2 0 0 1-1.1 1.8l-1.8.9A2 2 0 0 0 5 15.2V17h14v-1.8a2 2 0 0 0-1.1-1.8l-1.8-.9a2 2 0 0 1-1.1-1.8V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z"/></svg>';
  var ICON_EDIT = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/></svg>';
  var ICON_SHARE = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><path d="M8.6 13.5l6.8 4M15.4 6.5l-6.8 4"/></svg>';
  var ICON_TRASH = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18"/><path d="M8 6V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg>';

  var openMenu = null;

  function closeChatMenu() {
    if (openMenu) {
      openMenu.el.remove();
      openMenu.btn.setAttribute('aria-expanded', 'false');
      openMenu.row.classList.remove('recent-chat-row--menu-open');
      openMenu = null;
    }
  }

  function toast(message, type) {
    if (window.QA && typeof window.QA.toast === 'function') window.QA.toast(message, type || 'info');
  }

  function conversationText(conv) {
    var lines = [conv.title || 'New conversation', ''];
    (conv.messages || []).forEach(function (m) {
      lines.push((m.role === 'user' ? 'You: ' : 'QueryAgent: ') + m.content);
    });
    return lines.join('\n');
  }

  function shareConversation(conv) {
    var text = conversationText(conv);
    if (navigator.share) {
      navigator.share({ title: conv.title || 'QueryAgent chat', text: text }).catch(function () { /* cancelled */ });
      return;
    }
    var done = function () { toast('Conversation copied to clipboard', 'success'); };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done, function () { toast('Could not copy the conversation', 'error'); });
    } else {
      var ta = document.createElement('textarea');
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      try { document.execCommand('copy'); done(); } catch (e) { toast('Could not copy the conversation', 'error'); }
      ta.remove();
    }
  }

  function confirmDelete(conv) {
    closeChatMenu();
    var overlay = document.createElement('div');
    overlay.className = 'qa-dialog-overlay';
    overlay.innerHTML =
      '<div class="qa-dialog" role="alertdialog" aria-modal="true" aria-labelledby="qa-dialog-title">' +
        '<h2 class="qa-dialog__title" id="qa-dialog-title">Delete chat?</h2>' +
        '<p class="qa-dialog__text">“' + escapeHtml(conv.title || 'New conversation') + '” will be permanently deleted.</p>' +
        '<div class="qa-dialog__actions">' +
          '<button type="button" class="btn-secondary" data-dialog="cancel">Cancel</button>' +
          '<button type="button" class="btn-danger" data-dialog="confirm">Delete</button>' +
        '</div>' +
      '</div>';
    document.body.appendChild(overlay);
    var previous = document.activeElement;
    function close() {
      overlay.remove();
      document.removeEventListener('keydown', onKey, true);
      if (previous && previous.focus) previous.focus();
    }
    function onKey(e) { if (e.key === 'Escape') { e.stopPropagation(); close(); } }
    document.addEventListener('keydown', onKey, true);
    overlay.addEventListener('click', function (e) {
      if (e.target === overlay || e.target.closest('[data-dialog="cancel"]')) close();
      if (e.target.closest('[data-dialog="confirm"]')) {
        var wasActive = QAStore.getActive() === conv.id;
        QAStore.remove(conv.id);
        close();
        toast('Chat deleted', 'success');
        if (wasActive && document.getElementById('chat-section')) {
          QAStore.startNew();
          document.dispatchEvent(new CustomEvent('qa:newchat'));
        }
      }
    });
    overlay.querySelector('[data-dialog="confirm"]').focus();
  }

  function startRename(row, conv) {
    var textEl = row.querySelector('.recent-chat-item__text');
    if (!textEl) return;
    var input = document.createElement('input');
    input.type = 'text';
    input.className = 'recent-chat-rename';
    input.value = conv.title || '';
    input.maxLength = 80;
    input.setAttribute('aria-label', 'Rename chat');
    row.classList.add('recent-chat-row--editing');
    textEl.replaceWith(input);
    input.focus();
    input.select();
    var finished = false;
    function finish(save) {
      if (finished) return;
      finished = true;
      var value = input.value.trim();
      if (save && value && value !== conv.title) QAStore.rename(conv.id, value);
      else renderRecent();
    }
    input.addEventListener('keydown', function (e) {
      e.stopPropagation();
      if (e.key === 'Enter') { e.preventDefault(); finish(true); }
      if (e.key === 'Escape') { e.preventDefault(); finish(false); }
    });
    input.addEventListener('click', function (e) { e.preventDefault(); e.stopPropagation(); });
    input.addEventListener('blur', function () { finish(true); });
  }

  function showChatMenu(btn, row, conv) {
    closeChatMenu();
    var menu = document.createElement('div');
    menu.className = 'chat-menu';
    menu.setAttribute('role', 'menu');
    menu.innerHTML =
      '<button type="button" role="menuitem" data-act="pin"><span class="chat-menu__icon">' + ICON_PIN + '</span>' + (conv.pinned ? 'Unpin' : 'Pin') + '</button>' +
      '<button type="button" role="menuitem" data-act="rename"><span class="chat-menu__icon">' + ICON_EDIT + '</span>Rename</button>' +
      '<button type="button" role="menuitem" data-act="share"><span class="chat-menu__icon">' + ICON_SHARE + '</span>Share</button>' +
      '<div class="chat-menu__divider"></div>' +
      '<button type="button" role="menuitem" data-act="delete" class="chat-menu__item--danger"><span class="chat-menu__icon">' + ICON_TRASH + '</span>Delete</button>';
    document.body.appendChild(menu);

    var r = btn.getBoundingClientRect();
    var mw = menu.offsetWidth, mh = menu.offsetHeight;
    var left = Math.min(r.right - 4, window.innerWidth - mw - 8);
    var top = r.bottom + 4;
    if (top + mh > window.innerHeight - 8) top = Math.max(8, r.top - mh - 4);
    menu.style.left = Math.max(8, left) + 'px';
    menu.style.top = top + 'px';

    btn.setAttribute('aria-expanded', 'true');
    row.classList.add('recent-chat-row--menu-open');
    openMenu = { el: menu, btn: btn, row: row };

    menu.addEventListener('click', function (e) {
      var item = e.target.closest('[data-act]');
      if (!item) return;
      var act = item.getAttribute('data-act');
      if (act === 'pin') { closeChatMenu(); QAStore.togglePin(conv.id); }
      else if (act === 'rename') { closeChatMenu(); startRename(row, conv); }
      else if (act === 'share') { closeChatMenu(); shareConversation(conv); }
      else if (act === 'delete') { confirmDelete(conv); }
    });
    menu.querySelector('button').focus();
  }

  function renderRecent() {
    var list = document.getElementById('recent-chats-list');
    if (!list) return;

    closeChatMenu();
    var activeId = QAStore.getActive();
    var items = QAStore.list();
    list.innerHTML = '';

    if (!items.length) {
      var empty = document.createElement('li');
      empty.className = 'empty-recent';
      empty.textContent = 'No recent chats';
      list.appendChild(empty);
      return;
    }

    items.slice(0, 8).forEach(function (conv) {
      var li = document.createElement('li');
      li.className = 'recent-chat-row' + (conv.pinned ? ' recent-chat-row--pinned' : '');

      var link = document.createElement('a');
      link.className = 'recent-chat-item' + (conv.id === activeId ? ' recent-chat-item--active' : '');
      link.href = 'chat.html';
      link.setAttribute('data-conversation-id', conv.id);
      link.innerHTML =
        '<span class="recent-chat-item__icon" aria-hidden="true">' + (conv.pinned ? ICON_PIN : ICON_CHAT) + '</span>' +
        '<span class="recent-chat-item__text">' + escapeHtml(conv.title || 'New conversation') + '</span>' +
        '<span class="recent-chat-item__time">' + formatTime(conv.updatedAt) + '</span>';

      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'recent-chat-menu-btn';
      btn.setAttribute('aria-label', 'Chat options');
      btn.setAttribute('aria-haspopup', 'menu');
      btn.setAttribute('aria-expanded', 'false');
      btn.innerHTML = ICON_DOTS;
      btn.addEventListener('click', function (e) {
        e.preventDefault();
        e.stopPropagation();
        if (openMenu && openMenu.btn === btn) closeChatMenu();
        else showChatMenu(btn, li, conv);
      });

      li.appendChild(link);
      li.appendChild(btn);
      list.appendChild(li);
    });
  }

  document.addEventListener('click', function (e) {
    if (openMenu && !openMenu.el.contains(e.target)) closeChatMenu();
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') closeChatMenu();
  });
  window.addEventListener('resize', closeChatMenu);

  var QAStore = {
    list: function () {
      return readAll().sort(function (a, b) {
        if (!!a.pinned !== !!b.pinned) return a.pinned ? -1 : 1;
        return (b.updatedAt || 0) - (a.updatedAt || 0);
      });
    },
    rename: function (id, title) {
      var all = readAll();
      var conv = all.filter(function (c) { return c.id === id; })[0];
      if (!conv) return;
      conv.title = title;
      writeAll(all);
      this.renderRecent();
    },
    togglePin: function (id) {
      var all = readAll();
      var conv = all.filter(function (c) { return c.id === id; })[0];
      if (!conv) return;
      conv.pinned = !conv.pinned;
      writeAll(all);
      this.renderRecent();
    },
    remove: function (id) {
      writeAll(readAll().filter(function (c) { return c.id !== id; }));
      var results = readResults();
      Object.keys(results).forEach(function (k) {
        if (results[k] && results[k].conversationId === id) delete results[k];
      });
      writeResults(results);
      if (this.getActive() === id) this.clearActive();
      this.renderRecent();
    },
    get: function (id) {
      return readAll().filter(function (c) {
        return c.id === id;
      })[0] || null;
    },
    create: function () {
      var all = readAll();
      var conv = {
        id: uid(),
        title: 'New conversation',
        messages: [],
        createdAt: Date.now(),
        updatedAt: Date.now()
      };
      all.push(conv);
      writeAll(all);
      return conv.id;
    },
    ensureActive: function () {
      var id = this.getActive();
      if (!id || !this.get(id)) {
        id = this.create();
        this.setActive(id);
      }
      return id;
    },
    getActive: function () {
      try {
        return sessionStorage.getItem(ACTIVE_KEY);
      } catch (e) {
        return null;
      }
    },
    setActive: function (id) {
      try {
        sessionStorage.setItem(ACTIVE_KEY, id);
      } catch (e) {
        /* ignore */
      }
    },
    clearActive: function () {
      try {
        sessionStorage.removeItem(ACTIVE_KEY);
      } catch (e) {
        /* ignore */
      }
    },
    append: function (id, role, content, meta) {
      var all = readAll();
      var conv = all.filter(function (c) {
        return c.id === id;
      })[0];
      if (!conv) return;

      var message = { role: role, content: content, ts: Date.now() };
      if (meta && meta.responseId) {
        message.responseId = meta.responseId;
        message.hasQueryData = meta.hasQueryData === true;
      }
      conv.messages.push(message);
      if (role === 'user' && (!conv.title || conv.title === 'New conversation')) {
        conv.title = content.trim().slice(0, 40) || 'New conversation';
      }
      conv.updatedAt = Date.now();
      writeAll(all);
      this.renderRecent();
    },
    startNew: function () {
      this.clearActive();
      try {
        sessionStorage.setItem(NEW_FLAG, '1');
      } catch (e) {
        /* ignore */
      }
    },
    consumeNewFlag: function () {
      var value = null;
      try {
        value = sessionStorage.getItem(NEW_FLAG);
        sessionStorage.removeItem(NEW_FLAG);
      } catch (e) {
        /* ignore */
      }
      return value === '1';
    },
    renderRecent: renderRecent,
    setQueryResult: setQueryResult,
    getQueryResult: getQueryResult
  };

  window.QAStore = QAStore;

  function init() {
    document.querySelectorAll('[data-nav]').forEach(function (link) {
      link.addEventListener('click', function () {
        if (window.innerWidth <= 768) {
          var sidebar = document.getElementById('sidebar');
          var overlay = document.getElementById('sidebar-overlay');
          if (sidebar && overlay) {
            sidebar.setAttribute('aria-hidden', 'true');
            overlay.setAttribute('aria-hidden', 'true');
          }
        }
      });
    });

    document.querySelectorAll('[data-action]').forEach(function (element) {
      element.addEventListener('click', function (e) {
        var action = this.dataset.action;

        if (action === 'logout') {
          e.preventDefault();
          handleLogout();
        } else if (action === 'account') {
          e.preventDefault();
          handleAccount();
        }
      });
    });

    var newChatBtn = document.getElementById('new-chat-btn');
    if (newChatBtn) {
      newChatBtn.addEventListener('click', function (e) {
        e.preventDefault();
        QAStore.startNew();
        if (document.getElementById('chat-section')) {
          document.dispatchEvent(new CustomEvent('qa:newchat'));
        } else {
          window.location.href = 'chat.html';
        }
      });
    }

    document.addEventListener('click', function (e) {
      var link = e.target.closest('[data-conversation-id]');
      if (!link) return;

      e.preventDefault();
      var id = link.getAttribute('data-conversation-id');
      QAStore.setActive(id);

      if (document.getElementById('chat-section')) {
        document.dispatchEvent(new CustomEvent('qa:loadconversation', { detail: { id: id } }));
      } else {
        window.location.href = 'chat.html';
      }
    });

    renderRecent();
  }

  function handleLogout() {
    if (window.QA && window.QA.toast) {
      window.QA.toast('Log out is not available yet. The backend is not connected.', 'info');
    }
  }

  function handleAccount() {
    window.location.href = 'settings.html#account';
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
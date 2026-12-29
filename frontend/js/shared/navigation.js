(function () {
  'use strict';

  var ACTIVE_KEY = 'qa_active_conversation';
  var NEW_FLAG = 'qa_new_chat_pending';

  function hasApi() {
    return !!(window.QA && window.QA.api && window.QA.session);
  }

  function getActive() {
    try {
      return sessionStorage.getItem(ACTIVE_KEY);
    } catch (e) {
      return null;
    }
  }

  function setActive(id) {
    try {
      sessionStorage.setItem(ACTIVE_KEY, id);
    } catch (e) {
      /* ignore */
    }
  }

  function clearActive() {
    try {
      sessionStorage.removeItem(ACTIVE_KEY);
    } catch (e) {
      /* ignore */
    }
  }

  function startNew() {
    clearActive();
    try {
      sessionStorage.setItem(NEW_FLAG, '1');
    } catch (e) {
      /* ignore */
    }
  }

  function consumeNewFlag() {
    var value = null;
    try {
      value = sessionStorage.getItem(NEW_FLAG);
      sessionStorage.removeItem(NEW_FLAG);
    } catch (e) {
      /* ignore */
    }
    return value === '1';
  }

  function escapeHtml(text) {
    var div = document.createElement('div');
    div.textContent = text == null ? '' : String(text);
    return div.innerHTML;
  }

  function formatTime(ts) {
    if (!ts) return '';
    var date = new Date(ts);
    if (isNaN(date.getTime())) return '';
    return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  }

  function toast(message, type) {
    if (window.QA && typeof window.QA.toast === 'function') {
      window.QA.toast(message, type || 'info');
    }
  }

  var ICON_DOTS = '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="5" cy="12" r="1.8"/><circle cx="12" cy="12" r="1.8"/><circle cx="19" cy="12" r="1.8"/></svg>';
  var ICON_CHAT = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>';
  var ICON_PIN = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 17v5"/><path d="M9 10.8a2 2 0 0 1-1.1 1.8l-1.8.9A2 2 0 0 0 5 15.2V17h14v-1.8a2 2 0 0 0-1.1-1.8l-1.8-.9a2 2 0 0 1-1.1-1.8V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z"/></svg>';
  var ICON_EDIT = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/></svg>';
  var ICON_SHARE = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><path d="M8.6 13.5l6.8 4M15.4 6.5l-6.8 4"/></svg>';
  var ICON_TRASH = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18"/><path d="M8 6V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg>';

  var state = {
    companyId: null,
    conversations: [],
    initPromise: null
  };

  var fetchSeq = 0;
  var openMenu = null;

  function sortConversations(list) {
    return (Array.isArray(list) ? list.slice() : []).sort(function (a, b) {
      var ap = a && a.pinned ? 1 : 0;
      var bp = b && b.pinned ? 1 : 0;
      if (ap !== bp) return bp - ap;
      var at = Date.parse((a && (a.updated_at || a.created_at)) || '') || 0;
      var bt = Date.parse((b && (b.updated_at || b.created_at)) || '') || 0;
      return bt - at;
    });
  }

  function findConversation(id) {
    for (var i = 0; i < state.conversations.length; i++) {
      if (state.conversations[i].id === id) return state.conversations[i];
    }
    return null;
  }

  function conversationPath(id) {
    return '/companies/' + encodeURIComponent(state.companyId) +
      '/conversations/' + encodeURIComponent(id);
  }

  function fetchConversations() {
    if (!state.companyId || !hasApi()) {
      fetchSeq += 1;
      state.conversations = [];
      renderRecent();
      return Promise.resolve([]);
    }
    var companyId = state.companyId;
    var seq = ++fetchSeq;
    return window.QA.api.get(
      '/companies/' + encodeURIComponent(companyId) + '/conversations?limit=50'
    ).then(function (list) {
      if (seq !== fetchSeq || companyId !== state.companyId) {
        return sortConversations(state.conversations);
      }
      state.conversations = Array.isArray(list) ? list.slice() : [];
      renderRecent();
      return sortConversations(state.conversations);
    });
  }

  function reload() {
    if (!state.companyId) {
      state.conversations = [];
      renderRecent();
      return Promise.resolve([]);
    }
    return fetchConversations();
  }

  function initStore() {
    if (state.initPromise) return state.initPromise;
    if (!hasApi()) {
      state.initPromise = Promise.resolve([]);
      renderRecent();
      return state.initPromise;
    }

    state.initPromise = window.QA.session.whenReady()
      .then(function () {
        return window.QA.session.loadCompanies(false);
      })
      .then(function (companies) {
        var company = window.QA.session.pickActiveCompany(
          Array.isArray(companies) ? companies : []
        );
        state.companyId = company && company.id ? company.id : null;
        if (!state.companyId) {
          state.conversations = [];
          renderRecent();
          return [];
        }
        return fetchConversations();
      });
    return state.initPromise;
  }

  function setCompany(companyId) {
    var nextId = companyId || null;
    if (state.companyId === nextId && state.initPromise) {
      return state.initPromise;
    }
    state.companyId = nextId;
    if (!nextId) {
      fetchSeq += 1;
      state.conversations = [];
      state.initPromise = Promise.resolve([]);
      renderRecent();
      return state.initPromise;
    }
    state.initPromise = reload();
    return state.initPromise;
  }

  function setConversations(list) {
    state.conversations = Array.isArray(list) ? list.slice() : [];
    renderRecent();
  }

  function upsertConversation(conv) {
    if (!conv || !conv.id) return;
    var found = false;
    state.conversations = state.conversations.map(function (item) {
      if (item.id === conv.id) {
        found = true;
        return Object.assign({}, item, conv);
      }
      return item;
    });
    if (!found) {
      state.conversations.push(Object.assign({}, conv));
    }
    renderRecent();
  }

  function renameConversation(id, title) {
    var conv = findConversation(id);
    if (!conv) return Promise.reject(new Error('Conversation not found.'));
    if (!state.companyId) return Promise.reject(new Error('No company is available.'));
    var oldTitle = conv.title || '';
    var nextTitle = String(title || '').trim();
    if (!nextTitle) return Promise.reject(new Error('Title cannot be empty.'));
    if (nextTitle === oldTitle) return Promise.resolve(conv);

    // Optimistic update; rolled back if the server rejects the change.
    conv.title = nextTitle;
    renderRecent();

    return window.QA.api.patch(conversationPath(id), { title: nextTitle })
      .then(function (updated) {
        upsertConversation(updated || Object.assign({}, conv, { title: nextTitle }));
        return updated || conv;
      })
      .catch(function (err) {
        conv.title = oldTitle;
        renderRecent();
        throw err;
      });
  }

  function togglePinConversation(id) {
    var conv = findConversation(id);
    if (!conv) return Promise.reject(new Error('Conversation not found.'));
    if (!state.companyId) return Promise.reject(new Error('No company is available.'));
    var oldPinned = !!conv.pinned;
    var nextPinned = !oldPinned;

    // Optimistic update; server response is authoritative on success.
    conv.pinned = nextPinned;
    renderRecent();

    return window.QA.api.patch(conversationPath(id), { pinned: nextPinned })
      .then(function (updated) {
        upsertConversation(updated || Object.assign({}, conv, { pinned: nextPinned }));
        return updated || conv;
      })
      .catch(function (err) {
        conv.pinned = oldPinned;
        renderRecent();
        throw err;
      });
  }

  function removeConversation(id) {
    if (!state.companyId) return Promise.reject(new Error('No company is available.'));
    return window.QA.api.del(conversationPath(id)).then(function (result) {
      state.conversations = state.conversations.filter(function (item) {
        return item.id !== id;
      });
      if (getActive() === id) clearActive();
      renderRecent();
      document.dispatchEvent(new CustomEvent('qa:conversationdeleted', { detail: { id: id } }));
      return result;
    });
  }

  function shareConversation(id) {
    if (!state.companyId) return Promise.reject(new Error('No company is available.'));
    return window.QA.api.post(conversationPath(id) + '/share', {}).then(function (result) {
      if (!result || typeof result.token !== 'string' || !result.token) {
        throw new Error('The share link could not be created.');
      }
      return result.token;
    });
  }

  function closeChatMenu(restoreFocus) {
    if (!openMenu) return;
    var current = openMenu;
    openMenu = null;
    current.el.remove();
    current.btn.setAttribute('aria-expanded', 'false');
    current.row.classList.remove('recent-chat-row--menu-open');
    if (restoreFocus && current.btn.focus) current.btn.focus();
  }

  function startRename(row, conv) {
    var textEl = row.querySelector('.recent-chat-item__text');
    if (!textEl) return;
    var input = document.createElement('input');
    input.type = 'text';
    input.className = 'recent-chat-rename';
    input.value = conv.title || '';
    input.maxLength = 255;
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
      var oldTitle = conv.title || '';
      if (!save || value === oldTitle) {
        renderRecent();
        return;
      }
      if (!value) {
        toast('Title cannot be empty.', 'error');
        renderRecent();
        return;
      }
      QAStore.rename(conv.id, value).catch(function (err) {
        toast((err && err.message) || 'Could not rename chat.', 'error');
      });
    }
    input.addEventListener('keydown', function (e) {
      e.stopPropagation();
      if (e.key === 'Enter') { e.preventDefault(); finish(true); }
      if (e.key === 'Escape') { e.preventDefault(); finish(false); }
    });
    input.addEventListener('click', function (e) { e.preventDefault(); e.stopPropagation(); });
    input.addEventListener('mousedown', function (e) { e.stopPropagation(); });
    input.addEventListener('blur', function () { finish(true); });
  }

  function buildShareLink(token) {
    try {
      return new URL('shared-chat.html?token=' + encodeURIComponent(token), window.location.href).href;
    } catch (e) {
      return 'shared-chat.html?token=' + encodeURIComponent(token);
    }
  }

  function legacyCopy(text) {
    return new Promise(function (resolve, reject) {
      var ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', '');
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      var ok = false;
      try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
      ta.remove();
      if (ok) resolve();
      else reject(new Error('Copy failed'));
    });
  }

  function copyText(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text).catch(function () {
        return legacyCopy(text);
      });
    }
    return legacyCopy(text);
  }

  function openShareDialog(conv, link) {
    var overlay = document.createElement('div');
    overlay.className = 'qa-dialog-overlay';
    overlay.innerHTML =
      '<div class="qa-dialog" role="dialog" aria-modal="true" aria-labelledby="qa-share-title">' +
        '<h2 class="qa-dialog__title" id="qa-share-title">Share chat</h2>' +
        '<p class="qa-dialog__text qa-dialog__text--tight">Anyone with this link can view a read-only copy of “' +
          escapeHtml(conv.title || 'New conversation') + '”.</p>' +
        '<input class="recent-chat-share-link" id="qa-share-link" type="text" readonly aria-label="Share link">' +
        '<div class="qa-dialog__actions">' +
          '<button type="button" class="btn-secondary" data-dialog="close">Close</button>' +
          '<button type="button" class="btn-primary" data-dialog="copy">Copy link</button>' +
        '</div>' +
      '</div>';
    document.body.appendChild(overlay);

    var input = overlay.querySelector('#qa-share-link');
    input.value = link;
    input.addEventListener('click', function () { input.select(); });

    var previous = document.activeElement;
    function close() {
      overlay.remove();
      document.removeEventListener('keydown', onKey, true);
      if (previous && previous.focus) previous.focus();
    }
    function onKey(e) {
      if (e.key === 'Escape') { e.stopPropagation(); close(); }
    }
    document.addEventListener('keydown', onKey, true);

    overlay.addEventListener('click', function (e) {
      if (e.target === overlay || e.target.closest('[data-dialog="close"]')) {
        close();
        return;
      }
      if (e.target.closest('[data-dialog="copy"]')) {
        var btn = e.target.closest('[data-dialog="copy"]');
        btn.disabled = true;
        copyText(link).then(function () {
          toast('Link copied to clipboard', 'success');
          btn.textContent = 'Copied';
          btn.disabled = false;
        }, function () {
          input.focus();
          input.select();
          toast('Could not copy the link. Select it and copy manually.', 'error');
          btn.disabled = false;
        });
      }
    });

    var copyBtn = overlay.querySelector('[data-dialog="copy"]');
    if (copyBtn) copyBtn.focus();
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

    var confirmBtn = overlay.querySelector('[data-dialog="confirm"]');
    var cancelBtn = overlay.querySelector('[data-dialog="cancel"]');
    var previous = document.activeElement;
    var deleting = false;

    function close() {
      overlay.remove();
      document.removeEventListener('keydown', onKey, true);
      if (previous && previous.focus) previous.focus();
    }
    function onKey(e) { if (e.key === 'Escape') { e.stopPropagation(); close(); } }
    document.addEventListener('keydown', onKey, true);

    overlay.addEventListener('click', function (e) {
      if (e.target === overlay || e.target.closest('[data-dialog="cancel"]')) {
        close();
        return;
      }
      if (e.target.closest('[data-dialog="confirm"]')) {
        if (deleting) return;
        deleting = true;
        confirmBtn.disabled = true;
        cancelBtn.disabled = true;
        QAStore.remove(conv.id).then(function () {
          close();
          toast('Chat deleted', 'success');
        }, function (err) {
          deleting = false;
          confirmBtn.disabled = false;
          cancelBtn.disabled = false;
          toast((err && err.message) || 'Could not delete chat.', 'error');
        });
      }
    });
    confirmBtn.focus();
  }

  function showChatMenu(btn, row, conv) {
    closeChatMenu();
    var menu = document.createElement('div');
    menu.className = 'chat-menu';
    menu.setAttribute('role', 'menu');
    menu.innerHTML =
      '<button type="button" role="menuitem" data-act="rename"><span class="chat-menu__icon">' + ICON_EDIT + '</span>Rename</button>' +
      '<button type="button" role="menuitem" data-act="share"><span class="chat-menu__icon">' + ICON_SHARE + '</span>Share</button>' +
      '<div class="chat-menu__divider"></div>' +
      '<button type="button" role="menuitem" data-act="delete" class="chat-menu__item--danger"><span class="chat-menu__icon">' + ICON_TRASH + '</span>Delete</button>';
    document.body.appendChild(menu);

    var r = btn.getBoundingClientRect();
    var mw = menu.offsetWidth;
    var mh = menu.offsetHeight;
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
      if (act === 'rename') { closeChatMenu(); startRename(row, conv); }
      else if (act === 'share') { closeChatMenu(); handleShare(conv); }
      else if (act === 'delete') { confirmDelete(conv); }
    });
    menu.addEventListener('keydown', function (e) {
      var items = Array.prototype.slice.call(menu.querySelectorAll('button[role="menuitem"]'));
      if (!items.length) return;
      var index = items.indexOf(document.activeElement);
      if (e.key === 'ArrowDown') {
        e.preventDefault();
        items[(index + 1) % items.length].focus();
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        items[(index - 1 + items.length) % items.length].focus();
      } else if (e.key === 'Home') {
        e.preventDefault();
        items[0].focus();
      } else if (e.key === 'End') {
        e.preventDefault();
        items[items.length - 1].focus();
      } else if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        closeChatMenu(true);
      } else if (e.key === 'Tab') {
        closeChatMenu();
      }
    });
    var firstItem = menu.querySelector('button[role="menuitem"]');
    if (firstItem) firstItem.focus();
  }

  function handleShare(conv) {
    QAStore.share(conv.id).then(function (token) {
      openShareDialog(conv, buildShareLink(token));
    }, function (err) {
      toast((err && err.message) || 'Could not create share link.', 'error');
    });
  }

  function handlePin(conv) {
    QAStore.togglePin(conv.id).catch(function (err) {
      toast((err && err.message) || 'Could not update pin.', 'error');
    });
  }

  function renderRecent() {
    var list = document.getElementById('recent-chats-list');
    if (!list) return;

    closeChatMenu();
    var activeId = QAStore.getActive();
    var items = sortConversations(state.conversations);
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
      link.title = conv.title || 'New conversation';
      if (conv.id === activeId) link.setAttribute('aria-current', 'page');
      link.innerHTML =
        '<span class="recent-chat-item__icon" aria-hidden="true">' + (conv.pinned ? ICON_PIN : ICON_CHAT) + '</span>' +
        '<span class="recent-chat-item__text">' + escapeHtml(conv.title || 'New conversation') + '</span>' +
        '<span class="recent-chat-item__time">' + formatTime(conv.last_message_at || conv.updated_at || conv.created_at) + '</span>';

      var pinBtn = document.createElement('button');
      pinBtn.type = 'button';
      pinBtn.className = 'recent-chat-pin-btn' + (conv.pinned ? ' is-pinned' : '');
      pinBtn.setAttribute('aria-label', conv.pinned ? 'Unpin chat' : 'Pin chat');
      pinBtn.setAttribute('aria-pressed', String(!!conv.pinned));
      pinBtn.title = conv.pinned ? 'Unpin chat' : 'Pin chat';
      pinBtn.innerHTML = ICON_PIN;
      pinBtn.addEventListener('click', function (e) {
        e.preventDefault();
        e.stopPropagation();
        handlePin(conv);
      });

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
      li.appendChild(pinBtn);
      li.appendChild(btn);
      list.appendChild(li);
    });
  }

  document.addEventListener('click', function (e) {
    if (openMenu && !openMenu.el.contains(e.target) && !openMenu.btn.contains(e.target)) {
      closeChatMenu();
    }
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') closeChatMenu(true);
  });
  window.addEventListener('resize', function () { closeChatMenu(); });
  window.addEventListener('scroll', function () { closeChatMenu(); }, true);

  var QAStore = {
    init: initStore,
    reload: reload,
    setCompany: setCompany,
    getCompanyId: function () { return state.companyId; },
    list: function () { return sortConversations(state.conversations); },
    get: function (id) { return findConversation(id); },
    setConversations: setConversations,
    upsert: upsertConversation,
    rename: renameConversation,
    togglePin: togglePinConversation,
    remove: removeConversation,
    share: shareConversation,
    getActive: getActive,
    setActive: setActive,
    clearActive: clearActive,
    startNew: startNew,
    consumeNewFlag: consumeNewFlag,
    renderRecent: renderRecent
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
      renderRecent();

      if (document.getElementById('chat-section')) {
        document.dispatchEvent(new CustomEvent('qa:loadconversation', { detail: { id: id } }));
      } else {
        window.location.href = 'chat.html';
      }
    });

    initStore().catch(function () {
      state.conversations = [];
      renderRecent();
    });
  }

  function handleLogout() {
    if (window.QA && window.QA.session) {
      window.QA.session.logout();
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

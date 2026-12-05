(function () {
  'use strict';

  const sidebar = document.getElementById('sidebar');
  const sidebarOverlay = document.getElementById('sidebar-overlay');
  const profileTrigger = document.getElementById('profile-trigger');
  const profileDropdown = document.getElementById('profile-dropdown');

  const COLLAPSE_KEY = 'qa_sidebar_collapsed';
  const COLLAPSE_ICON =
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/></svg>';

  function isCollapsed() {
    return document.documentElement.classList.contains('sidebar-collapsed');
  }

  function applyCollapsed(collapsed, persist) {
    document.documentElement.classList.toggle('sidebar-collapsed', collapsed);
    const btn = document.getElementById('sidebar-collapse');
    if (btn) {
      btn.setAttribute('aria-expanded', String(!collapsed));
      btn.setAttribute('aria-label', collapsed ? 'Show sidebar' : 'Hide sidebar');
      btn.title = collapsed ? 'Show sidebar' : 'Hide sidebar';
    }
    // Labels are hidden in the icon rail, so expose them as tooltips
    if (sidebar) {
      sidebar.querySelectorAll('.nav-item, .sidebar__new-chat, .profile-trigger').forEach(function (el) {
        if (collapsed) {
          el.title = (el.textContent || '').replace(/\s+/g, ' ').trim();
        } else {
          el.removeAttribute('title');
        }
      });
    }
    if (persist) {
      try { localStorage.setItem(COLLAPSE_KEY, collapsed ? '1' : '0'); } catch (e) { /* ignore */ }
    }
  }

  function initCollapse() {
    const brand = sidebar && sidebar.querySelector('.sidebar__brand');
    if (!brand || document.getElementById('sidebar-collapse')) return;

    const btn = document.createElement('button');
    btn.type = 'button';
    btn.id = 'sidebar-collapse';
    btn.className = 'sidebar__collapse';
    btn.setAttribute('aria-controls', 'sidebar');
    btn.innerHTML = COLLAPSE_ICON;
    btn.addEventListener('click', function () {
      applyCollapsed(!isCollapsed(), true);
    });
    brand.appendChild(btn);

    let stored = null;
    try { stored = localStorage.getItem(COLLAPSE_KEY); } catch (e) { /* ignore */ }
    applyCollapsed(stored === '1', false);
  }

  function init() {
    initCollapse();
    // Set initial sidebar state based on viewport
    if (sidebar && sidebarOverlay) {
      const isMobile = window.innerWidth <= 768;
      sidebar.setAttribute('aria-hidden', isMobile ? 'true' : 'false');
      sidebarOverlay.setAttribute('aria-hidden', isMobile ? 'true' : 'false');
    }

    if (sidebarOverlay) {
      sidebarOverlay.addEventListener('click', closeSidebar);
    }

    if (profileTrigger && profileDropdown) {
      profileTrigger.addEventListener('click', function (e) {
        e.stopPropagation();
        toggleProfileDropdown();
      });

      profileDropdown.addEventListener('click', function (e) {
        var link = e.target.closest('a, button');
        if (link) {
          closeProfileDropdown();
        }
      });
    }

    document.addEventListener('click', function (e) {
      if (profileDropdown && !profileDropdown.hidden && !profileTrigger.contains(e.target) && !profileDropdown.contains(e.target)) {
        closeProfileDropdown();
      }
    });

    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') {
        closeSidebar();
        closeProfileDropdown();
      }
    });

    document.querySelectorAll('[data-nav]').forEach(function (link) {
      link.addEventListener('click', function () {
        if (window.innerWidth <= 768) {
          closeSidebar();
        }
      });
    });

    // Update sidebar state on resize
    window.addEventListener('resize', function () {
      if (sidebar && sidebarOverlay) {
        const isMobile = window.innerWidth <= 768;
        if (isMobile) {
          sidebar.setAttribute('aria-hidden', 'true');
          sidebarOverlay.setAttribute('aria-hidden', 'true');
        } else {
          sidebar.setAttribute('aria-hidden', 'false');
          sidebarOverlay.setAttribute('aria-hidden', 'false');
        }
      }
    });
  }

  function closeSidebar() {
    if (sidebar && sidebarOverlay) {
      sidebar.setAttribute('aria-hidden', 'true');
      sidebarOverlay.setAttribute('aria-hidden', 'true');
    }
    const mobileMenuBtn = document.querySelector('.header__mobile-menu');
    if (mobileMenuBtn) {
      mobileMenuBtn.setAttribute('aria-expanded', 'false');
      mobileMenuBtn.setAttribute('aria-label', 'Open navigation menu');
      const menuIcon = mobileMenuBtn.querySelector('.menu-icon');
      const closeIcon = mobileMenuBtn.querySelector('.close-icon');
      if (menuIcon && closeIcon) {
        menuIcon.style.display = 'block';
        closeIcon.style.display = 'none';
      }
    }
  }

  function toggleProfileDropdown() {
    const isOpen = profileTrigger.getAttribute('aria-expanded') === 'true';
    profileTrigger.setAttribute('aria-expanded', String(!isOpen));
    profileDropdown.hidden = isOpen;
  }

  function closeProfileDropdown() {
    if (profileTrigger) {
      profileTrigger.setAttribute('aria-expanded', 'false');
    }
    if (profileDropdown) {
      profileDropdown.hidden = true;
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
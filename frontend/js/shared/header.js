(function () {
  'use strict';

  const headerUserTrigger = document.querySelector('.header__user-trigger');
  const headerUserDropdown = document.querySelector('.header__user-dropdown');
  const headerNotificationBtn = document.querySelector('.header__notification-btn');
  const mobileMenuBtn = document.querySelector('.header__mobile-menu');

  function createMobileMenuButton() {
    const headerLeft = document.querySelector('.header__left');
    if (!headerLeft || document.querySelector('.header__mobile-menu')) return;

    const btn = document.createElement('button');
    btn.className = 'header__mobile-menu';
    btn.type = 'button';
    btn.setAttribute('aria-label', 'Open navigation menu');
    btn.setAttribute('aria-expanded', 'false');
    btn.setAttribute('aria-controls', 'sidebar');
    btn.setAttribute('data-sidebar-toggle', '');
    btn.innerHTML = `
      <svg class="menu-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="M3 12h18M3 6h18M3 18h18"/>
      </svg>
      <svg class="close-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="display: none;">
        <path d="M18 6L6 18M6 6l12 12"/>
      </svg>
    `;
    headerLeft.insertBefore(btn, headerLeft.firstChild);
    return btn;
  }

  function init() {
    const mobileMenuBtn = createMobileMenuButton() || document.querySelector('.header__mobile-menu');
    const sidebar = document.getElementById('sidebar');
    const sidebarOverlay = document.getElementById('sidebar-overlay');

    function setSidebarOpen(open) {
      if (!sidebar || !sidebarOverlay) return;
      sidebar.setAttribute('aria-hidden', String(!open));
      sidebarOverlay.setAttribute('aria-hidden', String(!open));
      if (mobileMenuBtn) {
        mobileMenuBtn.setAttribute('aria-expanded', String(open));
        mobileMenuBtn.setAttribute('aria-label', open ? 'Close navigation menu' : 'Open navigation menu');
        const menuIcon = mobileMenuBtn.querySelector('.menu-icon');
        const closeIcon = mobileMenuBtn.querySelector('.close-icon');
        if (menuIcon && closeIcon) {
          menuIcon.style.display = open ? 'none' : 'block';
          closeIcon.style.display = open ? 'block' : 'none';
        }
      }
    }

    // The sidebar covers the hamburger when open, so give it its own close button (mobile only, see sidebar.css).
    const sidebarBrand = sidebar && sidebar.querySelector('.sidebar__brand');
    if (sidebarBrand && !sidebarBrand.querySelector('.sidebar__close')) {
      const closeBtn = document.createElement('button');
      closeBtn.type = 'button';
      closeBtn.className = 'sidebar__close';
      closeBtn.setAttribute('aria-label', 'Close navigation menu');
      closeBtn.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 6L6 18M6 6l12 12"/></svg>';
      closeBtn.addEventListener('click', function () { setSidebarOpen(false); });
      sidebarBrand.appendChild(closeBtn);
    }

    if (mobileMenuBtn && sidebar && sidebarOverlay) {
      mobileMenuBtn.addEventListener('click', function () {
        setSidebarOpen(sidebar.getAttribute('aria-hidden') !== 'false' ? true : false);
      });
    }

    if (headerUserTrigger && headerUserDropdown) {
      headerUserTrigger.addEventListener('click', function (e) {
        e.stopPropagation();
        toggleUserDropdown();
      });
    }

    if (headerNotificationBtn) {
      headerNotificationBtn.addEventListener('click', function (e) {
        e.stopPropagation();
      });
    }

    document.addEventListener('click', function (e) {
      if (headerUserDropdown && !headerUserDropdown.hidden && !headerUserTrigger.contains(e.target) && !headerUserDropdown.contains(e.target)) {
        closeUserDropdown();
      }
    });

    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') {
        closeUserDropdown();
        setSidebarOpen(false);
      }
    });
  }

  function toggleUserDropdown() {
    const isOpen = headerUserTrigger.getAttribute('aria-expanded') === 'true';
    headerUserTrigger.setAttribute('aria-expanded', String(!isOpen));
    headerUserDropdown.hidden = isOpen;
  }

  function closeUserDropdown() {
    if (headerUserTrigger) {
      headerUserTrigger.setAttribute('aria-expanded', 'false');
    }
    if (headerUserDropdown) {
      headerUserDropdown.hidden = true;
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
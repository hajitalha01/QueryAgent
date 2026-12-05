(function () {
  'use strict';

  const THEME_KEY = 'qa_theme';
  const VALID_THEMES = ['light', 'dark', 'system'];
  const mediaQuery = window.matchMedia('(prefers-color-scheme: dark)');
  let initialized = false;

  function resolveTheme(stored) {
    if (stored === 'system') {
      return mediaQuery.matches ? 'dark' : 'light';
    }
    return stored;
  }

  function applyTheme(theme) {
    const resolved = resolveTheme(theme);
    document.documentElement.setAttribute('data-theme', resolved);
    document.documentElement.setAttribute('data-theme-mode', theme);
    return resolved;
  }

  function getStoredTheme() {
    try {
      const stored = localStorage.getItem(THEME_KEY);
      return VALID_THEMES.includes(stored) ? stored : 'system';
    } catch (e) {
      return 'system';
    }
  }

  function onSystemChange(e) {
    const stored = getStoredTheme();
    if (stored === 'system') {
      applyTheme('system');
    }
  }

  function onStorageChange(e) {
    if (e.key === THEME_KEY) {
      const stored = getStoredTheme();
      applyTheme(stored);
    }
  }

  function init() {
    if (initialized) return;
    initialized = true;

    const stored = getStoredTheme();
    applyTheme(stored);

    mediaQuery.addEventListener('change', onSystemChange);
    window.addEventListener('storage', onStorageChange);
  }

  function setTheme(theme) {
    if (!VALID_THEMES.includes(theme)) return;
    try {
      localStorage.setItem(THEME_KEY, theme);
    } catch (e) {
      console.warn('Failed to save theme preference:', e);
    }
    applyTheme(theme);
  }

  function getEffectiveTheme() {
    return document.documentElement.getAttribute('data-theme') || 'light';
  }

  window.QueryAgentTheme = {
    init,
    setTheme,
    getStoredTheme,
    getEffectiveTheme,
    resolveTheme
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
/**
 * Sims 4 Viewer - Lazy Script & Header Dropdown Controller
 * Defers heavy optional modules until their modals or features are opened.
 */
(function () {
  'use strict';

  const scriptPromises = new Map();
  let currentMenuTrigger = null;

  function loadScriptOnce(src) {
    const cleanSrc = src.split('?')[0];
    if (scriptPromises.has(cleanSrc)) {
      return scriptPromises.get(cleanSrc);
    }

    const existing = Array.from(document.querySelectorAll('script[src]')).find((el) => {
      const attr = el.getAttribute('src') || '';
      return attr.split('?')[0] === cleanSrc;
    });
    if (existing) {
      const done = Promise.resolve();
      scriptPromises.set(cleanSrc, done);
      return done;
    }

    const promise = new Promise((resolve, reject) => {
      const s = document.createElement('script');
      s.src = src;
      s.onload = () => resolve();
      s.onerror = (err) => {
        scriptPromises.delete(cleanSrc);
        console.error('[LazyLoader] Failed to load script:', src, err);
        reject(err);
      };
      document.body.appendChild(s);
    });

    scriptPromises.set(cleanSrc, promise);
    return promise;
  }

  async function loadScripts(list) {
    for (const src of list) {
      await loadScriptOnce(src);
    }
  }

  function getHeaderMenuElements() {
    return {
      mainMenuBtn: document.getElementById('mainMenuBtn'),
      brandLogoBtn: document.getElementById('brandLogoBtn'),
      headerDropdownMenu: document.getElementById('headerDropdownMenu'),
    };
  }

  function closeAllSubmenus(exceptWrap) {
    const wraps = document.querySelectorAll('#headerDropdownMenu .dropdown-submenu-wrap');
    wraps.forEach((wrap) => {
      if (wrap === exceptWrap) return;
      wrap.classList.remove('is-open');
      const trigger = wrap.querySelector('.dropdown-submenu-trigger');
      if (trigger) trigger.setAttribute('aria-expanded', 'false');
      const arrow = wrap.querySelector('.dropdown-submenu-arrow');
      if (arrow) arrow.textContent = '▸';
      const sub = wrap.querySelector('.dropdown-submenu');
      if (sub) {
        sub.classList.remove('open-left', 'open-right');
        sub.style.top = '';
      }
    });
  }

  function positionSubmenu(wrap) {
    const menu = document.getElementById('headerDropdownMenu');
    const sub = wrap && wrap.querySelector('.dropdown-submenu');
    const trigger = wrap && wrap.querySelector('.dropdown-submenu-trigger');
    const arrow = wrap && wrap.querySelector('.dropdown-submenu-arrow');
    if (!menu || !sub) return;

    sub.classList.remove('open-left', 'open-right');
    sub.style.top = '-6px';
    wrap.classList.add('is-open');
    if (trigger) trigger.setAttribute('aria-expanded', 'true');

    const menuRect = menu.getBoundingClientRect();
    const subRect = sub.getBoundingClientRect();
    const spaceRight = window.innerWidth - menuRect.right;
    const spaceLeft = menuRect.left;
    const needed = (subRect.width || 250) + 14;

    let openLeft = false;
    if (spaceRight >= needed && spaceRight >= spaceLeft) {
      openLeft = false;
    } else if (spaceLeft >= needed && spaceLeft > spaceRight) {
      openLeft = true;
    } else {
      openLeft = spaceLeft > spaceRight;
    }

    sub.classList.add(openLeft ? 'open-left' : 'open-right');
    if (arrow) arrow.textContent = openLeft ? '◂' : '▸';

    const adjustedRect = sub.getBoundingClientRect();
    if (adjustedRect.bottom > window.innerHeight - 10) {
      const cssZoom = parseFloat(getComputedStyle(document.documentElement).zoom) || 1;
      const overflowPx = (adjustedRect.bottom - (window.innerHeight - 10)) / cssZoom;
      sub.style.top = `${Math.round(-6 - overflowPx)}px`;
    }
  }

  function bindHeaderSubmenus(headerDropdownMenu) {
    if (!headerDropdownMenu || headerDropdownMenu._submenusBound) return;
    headerDropdownMenu._submenusBound = true;

    const wraps = headerDropdownMenu.querySelectorAll('.dropdown-submenu-wrap');
    wraps.forEach((wrap) => {
      let closeTimer = null;
      const openSub = () => {
        if (closeTimer) {
          clearTimeout(closeTimer);
          closeTimer = null;
        }
        closeAllSubmenus(wrap);
        positionSubmenu(wrap);
      };
      const scheduleClose = () => {
        if (closeTimer) clearTimeout(closeTimer);
        closeTimer = setTimeout(() => {
          wrap.classList.remove('is-open');
          const trigger = wrap.querySelector('.dropdown-submenu-trigger');
          if (trigger) trigger.setAttribute('aria-expanded', 'false');
          const arrow = wrap.querySelector('.dropdown-submenu-arrow');
          if (arrow) arrow.textContent = '▸';
          closeTimer = null;
        }, 120);
      };

      wrap.addEventListener('mouseenter', openSub);
      wrap.addEventListener('mouseleave', scheduleClose);

      const trigger = wrap.querySelector('.dropdown-submenu-trigger');
      if (trigger) {
        trigger.addEventListener('click', (e) => {
          e.preventDefault();
          e.stopPropagation();
          if (wrap.classList.contains('is-open')) {
            closeAllSubmenus();
          } else {
            openSub();
          }
        });
      }
    });
  }

  function closeDropdownMenu() {
    closeAllSubmenus();
    const { mainMenuBtn, brandLogoBtn, headerDropdownMenu } = getHeaderMenuElements();
    if (headerDropdownMenu) {
      headerDropdownMenu.style.display = 'none';
    }
    if (brandLogoBtn) {
      brandLogoBtn.classList.remove('is-menu-open');
    }
    if (mainMenuBtn) {
      mainMenuBtn.classList.remove('is-active');
    }
    currentMenuTrigger = null;
  }

  function toggleDropdownMenu(e, triggerEl) {
    if (e) e.stopPropagation();
    const { mainMenuBtn, brandLogoBtn, headerDropdownMenu } = getHeaderMenuElements();
    if (!headerDropdownMenu) return;

    if (headerDropdownMenu.parentElement !== document.body) {
      document.body.appendChild(headerDropdownMenu);
    }

    const targetTrigger = triggerEl || (e && e.currentTarget) || mainMenuBtn;
    const isVisible = headerDropdownMenu.style.display !== 'none';

    if (isVisible && currentMenuTrigger === targetTrigger) {
      closeDropdownMenu();
      return;
    }

    currentMenuTrigger = targetTrigger;
    const cssZoom = parseFloat(document.documentElement.style.zoom) || 1;

    if (targetTrigger && (targetTrigger === brandLogoBtn || targetTrigger.closest?.('#brandLogoBtn, .brand'))) {
      const rect = (brandLogoBtn || targetTrigger).getBoundingClientRect();
      headerDropdownMenu.style.position = 'fixed';
      headerDropdownMenu.style.top = `${Math.round((rect.bottom + 2) / cssZoom)}px`;
      headerDropdownMenu.style.left = `${Math.max(8, Math.round(rect.left / cssZoom))}px`;
      headerDropdownMenu.style.right = 'auto';
      if (brandLogoBtn) brandLogoBtn.classList.add('is-menu-open');
      if (mainMenuBtn) mainMenuBtn.classList.remove('is-active');
    } else {
      const rect = mainMenuBtn ? mainMenuBtn.getBoundingClientRect() : null;
      headerDropdownMenu.style.position = 'fixed';
      if (rect) {
        headerDropdownMenu.style.top = `${Math.round((rect.bottom + 6) / cssZoom)}px`;
        headerDropdownMenu.style.right = `${Math.max(8, Math.round((window.innerWidth - rect.right) / cssZoom))}px`;
        headerDropdownMenu.style.left = 'auto';
      } else {
        headerDropdownMenu.style.top = '68px';
        headerDropdownMenu.style.right = '24px';
        headerDropdownMenu.style.left = 'auto';
      }
      if (brandLogoBtn) brandLogoBtn.classList.remove('is-menu-open');
      if (mainMenuBtn) mainMenuBtn.classList.add('is-active');
    }

    closeAllSubmenus();
    headerDropdownMenu.style.display = 'flex';
    headerDropdownMenu.style.flexDirection = 'column';
    headerDropdownMenu.style.zIndex = '10000050';
  }

  function initHeaderMenu() {
    if (window._headerDropdownMenuBound) return;
    const { mainMenuBtn, brandLogoBtn, headerDropdownMenu } = getHeaderMenuElements();
    if (headerDropdownMenu && headerDropdownMenu.parentElement !== document.body) {
      document.body.appendChild(headerDropdownMenu);
    }
    bindHeaderSubmenus(headerDropdownMenu);

    if (mainMenuBtn) {
      mainMenuBtn.addEventListener('click', (e) => toggleDropdownMenu(e, mainMenuBtn));
    }

    if (brandLogoBtn) {
      brandLogoBtn.addEventListener('click', (e) => toggleDropdownMenu(e, brandLogoBtn));
      brandLogoBtn.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          toggleDropdownMenu(e, brandLogoBtn);
        }
      });
    }

    document.addEventListener('click', (e) => {
      if (headerDropdownMenu && headerDropdownMenu.style.display !== 'none') {
        const isClickInsideMenu = headerDropdownMenu.contains(e.target);
        const isClickOnMainMenu = mainMenuBtn && mainMenuBtn.contains(e.target);
        const isClickOnBrand = brandLogoBtn && brandLogoBtn.contains(e.target);
        if (!isClickInsideMenu && !isClickOnMainMenu && !isClickOnBrand) {
          closeDropdownMenu();
        }
      }
    });

    window.addEventListener('resize', () => {
      if (headerDropdownMenu && headerDropdownMenu.style.display !== 'none') {
        closeDropdownMenu();
      }
    });

    window._headerDropdownMenuBound = true;
    window._closeHeaderDropdownMenu = closeDropdownMenu;
    window.closeDropdownMenu = closeDropdownMenu;
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initHeaderMenu);
  } else {
    initHeaderMenu();
  }

  function registerLazyFn(fnName, scripts) {
    async function stub(...args) {
      await loadScripts(scripts);
      if (typeof window[fnName] === 'function' && window[fnName] !== stub) {
        return window[fnName].apply(this, args);
      }
      console.error(`[LazyLoader] Entrypoint "${fnName}" was not registered after loading:`, scripts);
    }
    window[fnName] = stub;
  }

  registerLazyFn('openTattooStudio', [
    'vendor/fabric.min.js',
    'vendor/TransformControls.js',
    'tattoo.js?v=20260907_1355',
  ]);
  registerLazyFn('openModCheckerModal', ['modcheck.js?v=20261214_1773']);
  registerLazyFn('openModCheckDeleteConfirmModal', ['modcheck.js?v=20261214_1773']);
  registerLazyFn('openHighPolyModal', ['polyscan.js?v=20261102_v1350']);
  registerLazyFn('openDefaultOverridesModal', ['overrides.js?v=20261214_1773']);
  registerLazyFn('openMainMenuModal', ['main_menu.js?v=20261215_1784']);
  registerLazyFn('openMainMenuCreatorForMedia', ['main_menu.js?v=20261215_1784']);
  registerLazyFn('openGameConfigModal', ['game_config.js']);
  registerLazyFn('openGameCatalogModal', ['game_catalog.js?v=20261216_1795']);
  registerLazyFn('openSaveDetailsModal', ['saves_genealogy.js?v=20261216_1792', 'saves_manager.js?v=20261216_1792']);
  registerLazyFn('openSaveContextMenu', ['saves_genealogy.js?v=20261216_1792', 'saves_manager.js?v=20261216_1792']);

  // Pre-load lightweight fallbacks (overwritten once the corresponding module loads)
  window.closeSaveModal = function () {};
  window.resetModCheckerCachedState = function () {
    try { localStorage.removeItem('zs_modcheck_last_scan'); } catch (e) {}
  };
  window.resetHighPolyCachedState = function () {
    try { localStorage.removeItem('zs_polyscan_last_scan'); } catch (e) {}
  };
  window.resetOverridesCachedState = function () {
    try { localStorage.removeItem('zs_overrides_last_scan'); } catch (e) {}
  };

  window.lazyLoader = {
    loadScript: loadScriptOnce,
    loadScripts,
  };
})();

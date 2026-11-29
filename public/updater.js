/**
 * ZS SIMS 4 VIEWER - Auto-Updater & GitHub Release Checker Module
 * Handles startup update checks, settings tab update cards, live in-modal checks,
 * version comparison, suppression reset on upgrades, pulsing green header badge,
 * and multi-state update modal (Checking, Up-to-Date, Update Available).
 */

(function () {
  'use strict';

  const STORAGE_KEY_LAST_APP_VER = 'zs_last_known_app_version';
  const STORAGE_KEY_SUPPRESSED_VER = 'zs_suppressed_update_version';
  const STORAGE_KEY_LAST_CHECK_TIME = 'zs_last_update_check_time';

  let currentUpdateInfo = null;
  let latestKnownRelease = null;
  let isCheckingUpdate = false;
  let appBuildInfo = { isPortable: false, edition: 'public', version: '1.262' };

  // Parse semver numbers [major, minor, patch] from version string (e.g. "v1.262", "1.262.0", "1.261 public")
  function parseSemVer(vStr) {
    if (!vStr) return [0, 0, 0];
    const match = String(vStr).match(/(\d+)(?:\.(\d+))?(?:\.(\d+))?/);
    if (!match) return [0, 0, 0];
    return [
      parseInt(match[1] || '0', 10),
      parseInt(match[2] || '0', 10),
      parseInt(match[3] || '0', 10)
    ];
  }

  // Returns: 1 if v1 > v2, -1 if v1 < v2, 0 if equal
  function compareVersions(v1, v2) {
    const p1 = parseSemVer(v1);
    const p2 = parseSemVer(v2);
    for (let i = 0; i < 3; i++) {
      if (p1[i] > p2[i]) return 1;
      if (p1[i] < p2[i]) return -1;
    }
    return 0;
  }

  function formatBytes(bytes) {
    if (!bytes || bytes <= 0) return '-';
    const mb = bytes / (1024 * 1024);
    const isRu = (window.i18n && window.i18n.getCurrentLanguage && window.i18n.getCurrentLanguage() === 'ru');
    return `${mb.toFixed(1)} ${isRu ? 'МБ' : 'MB'}`;
  }

  function formatReleaseDate(isoStr) {
    if (!isoStr) return '-';
    try {
      const d = new Date(isoStr);
      if (isNaN(d.getTime())) return isoStr;
      const isRu = (window.i18n && window.i18n.getCurrentLanguage && window.i18n.getCurrentLanguage() === 'ru');
      return d.toLocaleDateString(isRu ? 'ru-RU' : 'en-US', {
        day: '2-digit',
        month: '2-digit',
        year: 'numeric',
        hour: '2-digit',
        minute: '2-digit'
      });
    } catch (e) {
      return isoStr;
    }
  }

  function formatLastCheckTime(ts) {
    if (!ts) return t('updater.tab_never_checked', {}, 'Еще не проверялось');
    try {
      const d = new Date(parseInt(ts, 10));
      if (isNaN(d.getTime())) return t('updater.tab_never_checked', {}, 'Еще не проверялось');
      const isRu = (window.i18n && window.i18n.getCurrentLanguage && window.i18n.getCurrentLanguage() === 'ru');
      return d.toLocaleDateString(isRu ? 'ru-RU' : 'en-US', {
        day: '2-digit',
        month: '2-digit',
        year: 'numeric',
        hour: '2-digit',
        minute: '2-digit'
      });
    } catch (e) {
      return t('updater.tab_never_checked', {}, 'Еще не проверялось');
    }
  }

  function t(key, params, fallback) {
    if (typeof window.t === 'function') {
      return window.t(key, params, fallback);
    }
    return fallback || key;
  }

  // DOM Elements cache
  let headerUpdateBtn = null;
  let headerUpdateVersion = null;
  let updateAppModal = null;
  let updateModalTitle = null;
  let updateModalSubtitle = null;
  let updateModalIconBadge = null;
  let btnUpdateCloseModal = null;
  let btnUpdateLater = null;
  let btnUpdateOk = null;
  let updateDontShowContainer = null;
  let cbUpdateDontShowAgain = null;

  // Modal States
  let updateModalCheckingState = null;
  let updateModalUpToDateState = null;
  let updateModalAvailableState = null;
  let updateUpToDateVer = null;

  // Details in Available state
  let updateCurrentVersionVal = null;
  let updateNewVersionVal = null;
  let updateSizeVal = null;
  let updateChangelogSection = null;
  let btnToggleUpdateNotes = null;
  let updateChangelogArrow = null;
  let updateChangelogBody = null;
  let updateBranchPortable = null;
  let updateBranchInstalled = null;
  let btnUpdateOpenGitHub = null;
  let btnUpdateInstall = null;
  let btnUpdatePatreon = null;
  let btnUpdateBoosty = null;
  let btnUpdateGitHub = null;
  let updateInstallButtonsRow = null;
  let updateProgressCard = null;
  let updateProgressStatus = null;
  let updateProgressPercent = null;
  let updateProgressBarFill = null;
  let updateProgressBytes = null;
  let updateErrorCard = null;
  let updateErrorText = null;
  let btnUpdateRetry = null;

  let lastExternalOpen = { url: '', time: 0 };
  function openExternalUrl(url) {
    if (!url) return;
    const now = Date.now();
    if (lastExternalOpen.url === url && (now - lastExternalOpen.time) < 1000) {
      return;
    }
    lastExternalOpen = { url, time: now };
    if (window.electronAPI && typeof window.electronAPI.openExternal === 'function') {
      window.electronAPI.openExternal(url);
    } else {
      window.open(url, '_blank', 'noopener,noreferrer');
    }
  }

  // Settings Tab Elements
  let btnCheckUpdateFromTab = null;
  let updateTabCurrentVer = null;
  let updateTabEdition = null;
  let updateTabBuildType = null;
  let updateTabLatestVer = null;
  let updateTabStatusBadge = null;
  let updateTabReleaseDate = null;
  let updateTabLastCheckText = null;

  function initDOMElements() {
    headerUpdateBtn = document.getElementById('headerUpdateBtn');
    headerUpdateVersion = document.getElementById('headerUpdateVersion');
    updateAppModal = document.getElementById('updateAppModal');
    updateModalTitle = document.getElementById('updateModalTitle');
    updateModalSubtitle = document.getElementById('updateModalSubtitle');
    updateModalIconBadge = document.getElementById('updateModalIconBadge');
    btnUpdateCloseModal = document.getElementById('btnUpdateCloseModal');
    btnUpdateLater = document.getElementById('btnUpdateLater');
    btnUpdateOk = document.getElementById('btnUpdateOk');
    updateDontShowContainer = document.getElementById('updateDontShowContainer');
    cbUpdateDontShowAgain = document.getElementById('cbUpdateDontShowAgain');

    updateModalCheckingState = document.getElementById('updateModalCheckingState');
    updateModalUpToDateState = document.getElementById('updateModalUpToDateState');
    updateModalAvailableState = document.getElementById('updateModalAvailableState');
    updateUpToDateVer = document.getElementById('updateUpToDateVer');

    updateCurrentVersionVal = document.getElementById('updateCurrentVersionVal');
    updateNewVersionVal = document.getElementById('updateNewVersionVal');
    updateSizeVal = document.getElementById('updateSizeVal');
    updateChangelogSection = document.getElementById('updateChangelogSection');
    btnToggleUpdateNotes = document.getElementById('btnToggleUpdateNotes');
    updateChangelogArrow = document.getElementById('updateChangelogArrow');
    updateChangelogBody = document.getElementById('updateChangelogBody');
    updateBranchPortable = document.getElementById('updateBranchPortable');
    updateBranchInstalled = document.getElementById('updateBranchInstalled');
    btnUpdateOpenGitHub = document.getElementById('btnUpdateOpenGitHub');
    btnUpdateInstall = document.getElementById('btnUpdateInstall');
    btnUpdatePatreon = document.getElementById('btnUpdatePatreon');
    btnUpdateBoosty = document.getElementById('btnUpdateBoosty');
    btnUpdateGitHub = document.getElementById('btnUpdateGitHub');
    updateInstallButtonsRow = document.getElementById('updateInstallButtonsRow');
    updateProgressCard = document.getElementById('updateProgressCard');
    updateProgressStatus = document.getElementById('updateProgressStatus');
    updateProgressPercent = document.getElementById('updateProgressPercent');
    updateProgressBarFill = document.getElementById('updateProgressBarFill');
    updateProgressBytes = document.getElementById('updateProgressBytes');
    updateErrorCard = document.getElementById('updateErrorCard');
    updateErrorText = document.getElementById('updateErrorText');
    btnUpdateRetry = document.getElementById('btnUpdateRetry');

    btnCheckUpdateFromTab = document.getElementById('btnCheckUpdateFromTab');
    updateTabCurrentVer = document.getElementById('updateTabCurrentVer');
    updateTabEdition = document.getElementById('updateTabEdition');
    updateTabBuildType = document.getElementById('updateTabBuildType');
    updateTabLatestVer = document.getElementById('updateTabLatestVer');
    updateTabStatusBadge = document.getElementById('updateTabStatusBadge');
    updateTabReleaseDate = document.getElementById('updateTabReleaseDate');
    updateTabLastCheckText = document.getElementById('updateTabLastCheckText');

    bindEvents();
    renderUpdateTab();
  }

  // Switch modal display state: 'checking' | 'up-to-date' | 'available'
  function setModalState(state) {
    if (!updateAppModal) return;

    if (state === 'checking') {
      if (updateModalCheckingState) updateModalCheckingState.style.display = 'flex';
      if (updateModalUpToDateState) updateModalUpToDateState.style.display = 'none';
      if (updateModalAvailableState) updateModalAvailableState.style.display = 'none';

      if (updateModalTitle) updateModalTitle.textContent = t('updater.checking_modal', {}, 'Проверка наличия обновлений на GitHub...');
      if (updateModalSubtitle) updateModalSubtitle.textContent = 'github.com/zsofts/Sims4Viewer';

      if (updateModalIconBadge) {
        updateModalIconBadge.innerHTML = `
          <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="#00ff99" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" class="update-spinner" style="width:20px; height:20px; border-width:2.5px;">
          </svg>
        `;
      }

      if (updateDontShowContainer) updateDontShowContainer.style.display = 'none';
      if (btnUpdateLater) btnUpdateLater.style.display = 'none';
      if (btnUpdateOk) btnUpdateOk.style.display = 'none';
    } else if (state === 'up-to-date') {
      if (updateModalCheckingState) updateModalCheckingState.style.display = 'none';
      if (updateModalUpToDateState) updateModalUpToDateState.style.display = 'flex';
      if (updateModalAvailableState) updateModalAvailableState.style.display = 'none';

      if (updateModalTitle) updateModalTitle.textContent = t('updater.uptodate_modal_title', {}, 'Обновлений не найдено');
      if (updateModalSubtitle) updateModalSubtitle.textContent = t('updater.uptodate_title', {}, 'У вас установлена последняя версия!');

      if (updateModalIconBadge) {
        updateModalIconBadge.innerHTML = `
          <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="#00ff99" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
            <polyline points="20 6 9 17 4 12"></polyline>
          </svg>
        `;
      }

      const curVer = (window.ZS_APP_VERSION || appBuildInfo.version || '1.262').trim();
      if (updateUpToDateVer) updateUpToDateVer.textContent = curVer;

      if (updateDontShowContainer) updateDontShowContainer.style.display = 'none';
      if (btnUpdateLater) btnUpdateLater.style.display = 'none';
      if (btnUpdateOk) btnUpdateOk.style.display = 'inline-block';
    } else {
      // 'available'
      if (updateModalCheckingState) updateModalCheckingState.style.display = 'none';
      if (updateModalUpToDateState) updateModalUpToDateState.style.display = 'none';
      if (updateModalAvailableState) updateModalAvailableState.style.display = 'block';

      if (updateModalTitle) updateModalTitle.textContent = t('updater.modal_title', {}, 'Доступно обновление');
      if (updateModalSubtitle) updateModalSubtitle.textContent = t('updater.update_available', {}, 'Найдена новая версия программы!');

      if (updateModalIconBadge) {
        updateModalIconBadge.innerHTML = `
          <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="#00ff99" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
            <path d="M12 2v14m0 0l-4-4m4 4l4-4"/>
            <path d="M4 18v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"/>
          </svg>
        `;
      }

      if (updateDontShowContainer) updateDontShowContainer.style.display = 'inline-flex';
      if (btnUpdateLater) btnUpdateLater.style.display = 'inline-block';
      if (btnUpdateOk) btnUpdateOk.style.display = 'none';
    }
  }

  function showUpdateModal(state = 'available') {
    if (!updateAppModal) return;
    setModalState(state);
    updateAppModal.style.display = 'flex';
    updateAppModal.classList.add('active');

    // Sync "Don't show again" checkbox state
    if (cbUpdateDontShowAgain && currentUpdateInfo) {
      const suppressedVer = localStorage.getItem(STORAGE_KEY_SUPPRESSED_VER);
      cbUpdateDontShowAgain.checked = (suppressedVer && compareVersions(currentUpdateInfo.version, suppressedVer) === 0);
    }
  }

  function hideUpdateModal() {
    if (!updateAppModal) return;
    updateAppModal.style.display = 'none';
    updateAppModal.classList.remove('active');

    // Save suppression preference if checkbox was visible and changed
    if (cbUpdateDontShowAgain && currentUpdateInfo && updateDontShowContainer && updateDontShowContainer.style.display !== 'none') {
      if (cbUpdateDontShowAgain.checked) {
        localStorage.setItem(STORAGE_KEY_SUPPRESSED_VER, currentUpdateInfo.version);
      } else {
        localStorage.removeItem(STORAGE_KEY_SUPPRESSED_VER);
      }
    }

    // Keep pulsing green header button visible if update is available!
    if (currentUpdateInfo && headerUpdateBtn) {
      headerUpdateBtn.style.display = 'inline-flex';
    }
  }

  // Open modal and run a live check right in the modal
  async function openModalWithLiveCheck() {
    showUpdateModal('checking');
    try {
      const hasUpdate = await checkForUpdates(true);
      if (hasUpdate && currentUpdateInfo) {
        setModalState('available');
      } else {
        setModalState('up-to-date');
      }
    } catch (e) {
      console.error('[Updater] In-modal check error:', e);
      setModalState('up-to-date');
    }
    renderUpdateTab();
  }

  // Render information in Settings -> Updates Tab
  function renderUpdateTab() {
    const curVer = (window.ZS_APP_VERSION || appBuildInfo.version || '1.262').trim();
    if (updateTabCurrentVer) updateTabCurrentVer.textContent = curVer;

    const edition = (appBuildInfo && appBuildInfo.edition) ? appBuildInfo.edition : (window.getAppEdition ? window.getAppEdition() : 'public');
    if (updateTabEdition) {
      updateTabEdition.textContent = edition === 'beta' ? 'Beta (Supporter)' : 'Public (Standard)';
      updateTabEdition.className = edition === 'beta' ? 'update-tab-edition-pill badge-edition-beta' : 'update-tab-edition-pill';
    }

    if (updateTabBuildType) {
      const isPort = Boolean(appBuildInfo && appBuildInfo.isPortable);
      updateTabBuildType.textContent = isPort 
        ? t('updater.tab_build_portable', {}, 'Портативная (Portable)')
        : t('updater.tab_build_installed', {}, 'Установленная (Installer)');
    }

    const lastCheckTs = localStorage.getItem(STORAGE_KEY_LAST_CHECK_TIME);
    if (updateTabLastCheckText) {
      updateTabLastCheckText.textContent = formatLastCheckTime(lastCheckTs);
    }

    if (latestKnownRelease) {
      if (updateTabLatestVer) updateTabLatestVer.textContent = latestKnownRelease.tagName || '-';
      if (updateTabReleaseDate) updateTabReleaseDate.textContent = formatReleaseDate(latestKnownRelease.publishedAt);

      if (updateTabStatusBadge) {
        const isNewer = compareVersions(latestKnownRelease.version, curVer) > 0;
        if (isNewer) {
          updateTabStatusBadge.textContent = t('updater.status_update_available', {}, 'Доступно обновление!');
          updateTabStatusBadge.className = 'update-tab-status-pill update-available';
        } else {
          updateTabStatusBadge.textContent = t('updater.status_up_to_date', {}, 'Актуальная версия');
          updateTabStatusBadge.className = 'update-tab-status-pill up-to-date';
        }
      }
    } else {
      if (updateTabLatestVer) updateTabLatestVer.textContent = '-';
      if (updateTabReleaseDate) updateTabReleaseDate.textContent = '-';
      if (updateTabStatusBadge) {
        updateTabStatusBadge.textContent = t('updater.tab_never_checked', {}, 'Еще не проверялось');
        updateTabStatusBadge.className = 'update-tab-status-pill';
      }
    }
  }

  function bindEvents() {
    if (headerUpdateBtn) {
      headerUpdateBtn.addEventListener('click', () => {
        showUpdateModal('available');
      });
    }

    if (btnUpdateCloseModal) {
      btnUpdateCloseModal.addEventListener('click', hideUpdateModal);
    }

    if (btnUpdateLater) {
      btnUpdateLater.addEventListener('click', hideUpdateModal);
    }

    if (btnUpdateOk) {
      btnUpdateOk.addEventListener('click', hideUpdateModal);
    }

    if (btnToggleUpdateNotes && updateChangelogBody) {
      btnToggleUpdateNotes.addEventListener('click', () => {
        const isCollapsed = updateChangelogBody.style.display === 'none';
        updateChangelogBody.style.display = isCollapsed ? 'block' : 'none';
        if (updateChangelogArrow) {
          updateChangelogArrow.textContent = isCollapsed ? '▾' : '▸';
        }
      });
    }

    if (btnUpdatePatreon) {
      btnUpdatePatreon.addEventListener('click', (e) => {
        if (e) {
          e.preventDefault();
          e.stopPropagation();
          e.stopImmediatePropagation();
        }
        openExternalUrl('https://www.patreon.com/s4viewer');
      });
    }

    if (btnUpdateBoosty) {
      btnUpdateBoosty.addEventListener('click', (e) => {
        if (e) {
          e.preventDefault();
          e.stopPropagation();
          e.stopImmediatePropagation();
        }
        openExternalUrl('https://boosty.to/zska');
      });
    }

    if (btnUpdateGitHub) {
      btnUpdateGitHub.addEventListener('click', (e) => {
        if (e) {
          e.preventDefault();
          e.stopPropagation();
          e.stopImmediatePropagation();
        }
        const targetUrl = (currentUpdateInfo && currentUpdateInfo.htmlUrl) 
          ? currentUpdateInfo.htmlUrl 
          : 'https://github.com/zsofts/Sims4Viewer/releases';
        openExternalUrl(targetUrl);
      });
    }

    if (btnUpdateOpenGitHub) {
      btnUpdateOpenGitHub.addEventListener('click', (e) => {
        if (e) {
          e.preventDefault();
          e.stopPropagation();
          e.stopImmediatePropagation();
        }
        const targetUrl = (currentUpdateInfo && currentUpdateInfo.htmlUrl) 
          ? currentUpdateInfo.htmlUrl 
          : 'https://github.com/zsofts/Sims4Viewer/releases';
        openExternalUrl(targetUrl);
      });
    }

    if (btnUpdateInstall) {
      btnUpdateInstall.addEventListener('click', startDownloadAndInstall);
    }

    if (btnUpdateRetry) {
      btnUpdateRetry.addEventListener('click', startDownloadAndInstall);
    }

    // Settings tab Check button
    if (btnCheckUpdateFromTab) {
      btnCheckUpdateFromTab.addEventListener('click', () => {
        openModalWithLiveCheck();
      });
    }

    // Manual check button in About tab
    const btnCheckUpdatesManual = document.getElementById('btnCheckUpdatesManual');
    if (btnCheckUpdatesManual) {
      btnCheckUpdatesManual.addEventListener('click', () => {
        openModalWithLiveCheck();
      });
    }

    // Close modal on click outside box
    if (updateAppModal) {
      updateAppModal.addEventListener('click', (e) => {
        if (e.target === updateAppModal) {
          hideUpdateModal();
        }
      });
    }

    // Re-render update tab when edition changes
    window.addEventListener('app-edition-changed', () => {
      renderUpdateTab();
    });

    // Listen for tab click on Settings Update tab
    const tabUpdateBtn = document.querySelector('.settings-tab-btn[data-tab="tabSettingsUpdate"]');
    if (tabUpdateBtn) {
      tabUpdateBtn.addEventListener('click', () => {
        renderUpdateTab();
      });
    }
  }

  async function startDownloadAndInstall() {
    if (!currentUpdateInfo || !currentUpdateInfo.downloadUrl) return;

    // Reset progress UI
    if (updateInstallButtonsRow) updateInstallButtonsRow.style.display = 'none';
    if (updateErrorCard) updateErrorCard.style.display = 'none';
    if (updateProgressCard) updateProgressCard.style.display = 'flex';
    if (updateProgressBarFill) updateProgressBarFill.style.width = '0%';
    if (updateProgressPercent) updateProgressPercent.textContent = '0%';
    if (updateProgressBytes) updateProgressBytes.textContent = '0 MB / 0 MB';
    if (updateProgressStatus) updateProgressStatus.textContent = t('updater.downloading', {}, 'Загрузка обновления...');

    // Subscribe to progress events from main process
    let unsubscribeProgress = null;
    if (window.electronAPI && typeof window.electronAPI.onDownloadProgress === 'function') {
      unsubscribeProgress = window.electronAPI.onDownloadProgress((data) => {
        const percent = data.percent || 0;
        if (updateProgressBarFill) updateProgressBarFill.style.width = `${percent}%`;
        if (updateProgressPercent) updateProgressPercent.textContent = `${percent}%`;
        if (updateProgressBytes && data.totalBytes) {
          updateProgressBytes.textContent = `${formatBytes(data.receivedBytes)} / ${formatBytes(data.totalBytes)}`;
        }
        if (data.isComplete && updateProgressStatus) {
          updateProgressStatus.textContent = t('updater.launching', {}, 'Запуск установщика, закрытие приложения...');
        }
      });
    }

    try {
      const result = await window.electronAPI.downloadAndInstall(currentUpdateInfo.downloadUrl);
      if (!result || !result.success) {
        throw new Error((result && result.error) || 'Failed to download or launch installer');
      }
    } catch (err) {
      console.error('[Updater] Install error:', err);
      if (unsubscribeProgress) unsubscribeProgress();
      if (updateProgressCard) updateProgressCard.style.display = 'none';
      if (updateErrorCard) {
        updateErrorCard.style.display = 'flex';
        if (updateErrorText) {
          updateErrorText.textContent = `${t('updater.download_error', {}, 'Не удалось скачать обновление.')} (${err.message || ''})`;
        }
      }
      if (updateInstallButtonsRow) updateInstallButtonsRow.style.display = 'flex';
    }
  }

  // Check for app upgrades since last run, and clear suppression if app was updated
  function handleAppUpgradeCheck(currentVersion) {
    const lastKnownVersion = localStorage.getItem(STORAGE_KEY_LAST_APP_VER);
    if (lastKnownVersion && compareVersions(currentVersion, lastKnownVersion) > 0) {
      // User has upgraded the program to a newer build!
      // Requirement: "при каждом обновлении программы (не перезагрузка, а скачал новую версию) галочка должна сниматься, чтобы пользователь не пропустил новую версию"
      localStorage.removeItem(STORAGE_KEY_SUPPRESSED_VER);
      console.log(`[Updater] App upgraded from ${lastKnownVersion} to ${currentVersion}. Reset update suppression.`);
    }
    localStorage.setItem(STORAGE_KEY_LAST_APP_VER, currentVersion);
  }

  // Main check function: returns true if an update is available, false otherwise
  async function checkForUpdates(manualTrigger = false) {
    if (isCheckingUpdate) return false;
    if (!window.electronAPI || typeof window.electronAPI.checkUpdate !== 'function') {
      return false;
    }

    isCheckingUpdate = true;
    try {
      // Record check timestamp
      localStorage.setItem(STORAGE_KEY_LAST_CHECK_TIME, String(Date.now()));

      // 1. Fetch current build info
      if (typeof window.electronAPI.getAppBuildInfo === 'function') {
        const buildInfo = await window.electronAPI.getAppBuildInfo();
        if (buildInfo) appBuildInfo = { ...appBuildInfo, ...buildInfo };
      }

      const currentVersion = (window.ZS_APP_VERSION || appBuildInfo.version || '1.262').trim();
      handleAppUpgradeCheck(currentVersion);

      // 2. Query GitHub Releases API
      const res = await window.electronAPI.checkUpdate();
      if (!res || !res.success) {
        if (manualTrigger) {
          console.warn('[Updater] Release check failed:', res && res.error);
        }
        renderUpdateTab();
        return false;
      }

      const remoteTagName = (res.tagName || '').trim();
      const remoteVersion = remoteTagName.replace(/^v/i, '');

      latestKnownRelease = {
        tagName: remoteTagName,
        version: remoteVersion,
        publishedAt: res.publishedAt || '',
        name: res.name || remoteTagName
      };

      // 3. Compare versions
      const isNewer = compareVersions(remoteVersion, currentVersion) > 0;
      if (!isNewer) {
        // App is up to date
        if (headerUpdateBtn) headerUpdateBtn.style.display = 'none';
        currentUpdateInfo = null;
        renderUpdateTab();
        return false;
      }

      // 4. Determine relevant asset & size
      const isPortable = Boolean(appBuildInfo.isPortable);
      const assets = res.assets || [];
      let selectedAsset = null;

      if (isPortable) {
        selectedAsset = assets.find(a => a.name.toLowerCase().includes('portable')) || assets[0];
      } else {
        selectedAsset = assets.find(a => a.name.toLowerCase().includes('setup')) 
                     || assets.find(a => a.name.toLowerCase().endsWith('.exe') && !a.name.toLowerCase().includes('portable'))
                     || assets[0];
      }

      const fileSize = selectedAsset ? selectedAsset.size : 0;
      const downloadUrl = selectedAsset ? selectedAsset.downloadUrl : '';

      currentUpdateInfo = {
        tagName: remoteTagName,
        version: remoteVersion,
        name: res.name || remoteTagName,
        body: res.body || '',
        htmlUrl: res.htmlUrl || 'https://github.com/zsofts/Sims4Viewer/releases',
        publishedAt: res.publishedAt || '',
        fileSize,
        downloadUrl,
        isPortable
      };

      // 5. Populate UI elements in Available state
      if (headerUpdateVersion) {
        headerUpdateVersion.textContent = remoteTagName.startsWith('v') ? remoteTagName : `v${remoteTagName}`;
      }
      if (updateCurrentVersionVal) {
        updateCurrentVersionVal.textContent = currentVersion;
      }
      if (updateNewVersionVal) {
        updateNewVersionVal.textContent = remoteTagName;
      }
      if (updateSizeVal) {
        updateSizeVal.textContent = formatBytes(fileSize);
      }

      // Release changelog body
      if (updateChangelogSection && updateChangelogBody) {
        if (currentUpdateInfo.body && currentUpdateInfo.body.trim()) {
          updateChangelogBody.textContent = currentUpdateInfo.body.trim();
          updateChangelogSection.style.display = 'block';
        } else {
          updateChangelogSection.style.display = 'none';
        }
      }

      // Update GitHub release URL
      if (btnUpdateGitHub && currentUpdateInfo.htmlUrl) {
        btnUpdateGitHub.href = currentUpdateInfo.htmlUrl;
      }

      // Show appropriate branch if legacy elements exist
      if (updateBranchPortable) updateBranchPortable.style.display = isPortable ? 'block' : 'none';
      if (updateBranchInstalled) updateBranchInstalled.style.display = isPortable ? 'none' : 'block';

      // Always show pulsing green header badge when update is available!
      if (headerUpdateBtn) {
        headerUpdateBtn.style.display = 'inline-flex';
      }

      // 6. Check suppression flag for auto-opening modal on startup
      const suppressedVer = localStorage.getItem(STORAGE_KEY_SUPPRESSED_VER);
      const isSuppressed = (suppressedVer && compareVersions(remoteVersion, suppressedVer) <= 0);

      if (!isSuppressed && !manualTrigger) {
        showUpdateModal('available');
      }

      renderUpdateTab();
      return true;
    } catch (e) {
      console.error('[Updater] Error during check for updates:', e);
      renderUpdateTab();
      return false;
    } finally {
      isCheckingUpdate = false;
    }
  }

  // Initialize once DOM is loaded
  function init() {
    initDOMElements();

    // Check for updates slightly after startup so app initialization isn't delayed
    setTimeout(() => {
      checkForUpdates(false);
    }, 2000);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }

  // Expose global updater API
  window.ZSUpdater = {
    checkForUpdates,
    showUpdateModal,
    hideUpdateModal,
    openModalWithLiveCheck,
    renderUpdateTab,
    getUpdateInfo: () => currentUpdateInfo,
    compareVersions
  };

})();

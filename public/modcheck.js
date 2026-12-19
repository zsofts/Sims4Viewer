/**
 * modcheck.js — Клиентский модуль диагностики и проверки модов
 * 
 * Управляет выпадающим меню в шапке, модальным окном проверки модов,
 * фоновым сканированием, интерактивной таблицей результатов с пагинацией,
 * группировкой дубликатов, коллизиями ID, валидацией мешей/текстур,
 * детекцией мусора и поддержкой объединенных (Merged) паков.
 */

(function () {
  'use strict';

  // DOM Elements
  let mainMenuBtn = null;
  let brandLogoBtn = null;
  let headerDropdownMenu = null;
  let currentMenuTrigger = null;
  let modCheckerModal = null;
  let modCheckerModalTitle = null;
  let modCheckerModalSubtitle = null;
  let btnCloseModCheckModal = null;
  let btnModCheckMaximize = null;
  let btnModCheckStart = null;
  let btnModCheckCancel = null;
  let btnModCheckRescan = null;
  let btnModCheckExport = null;
  let btnModCheckBatchDelete = null;
  let batchDeleteCountBadge = null;
  let modCheckHeaderSummary = null;
  let modCheckLastScanTime = null;
  let modCheckContextMenu = null;
  let currentCtxMod = null;
  let currentCtxRow = null;

  // Delete Confirmation Modal Elements
  let modCheckDeleteConfirmModal = null;
  let closeModCheckDeleteConfirmModalBtn = null;
  let btnCancelModCheckDeleteConfirm = null;
  let btnExecuteModCheckDeleteConfirm = null;
  let btnExecuteModCheckDeleteConfirmText = null;
  let modCheckDeleteConfirmTitle = null;
  let modCheckDeleteConfirmHeading = null;
  let modCheckDeleteConfirmWarning = null;
  let modCheckDeleteConfirmList = null;
  let modCheckDeleteConfirmCount = null;
  let modCheckDeleteConfirmSummaryBadges = null;
  let pendingDeleteItems = [];

  // Help / Warning Modal Elements
  let modCheckHelpModal = null;
  let btnCloseModCheckHelpModal = null;
  let btnModCheckHelpOk = null;
  let cbModCheckHelpDontShowAgain = null;
  let btnModCheckHelp = null;
  let tabBadgeIgnored = null;
  let btnModCheckClearIgnored = null;
  let modCheckClearWhitelistModal = null;
  let btnCloseModCheckClearWhitelistModal = null;
  let btnCancelModCheckClearWhitelist = null;
  let btnConfirmModCheckClearWhitelist = null;
  let cbModCheckBackupBeforeDelete = null;
  let modCheckBackupFolderPath = null;
  let btnChangeModCheckBackupFolder = null;
  let modCheckBackupSpaceStatus = null;
  let backupSpaceCheckToken = 0;
  let backupSpaceDebounceTimer = null;
  let backupSpaceCheckState = { checked: false, enough: true, blocked: false, lastData: null };
  let modCheckDeleteConfigWarning = null;
  let modCheckDeleteCustomFolderWarning = null;
  let modCheckDeleteCustomFolderWarningText = null;
  let modCheckDeleteAllDuplicatesWarning = null;
  let modCheckDeleteAllDupsWarningHeading = null;
  let modCheckDeleteAllDupsWarningList = null;
  let cbModCheckConfirmAllDupsDelete = null;
  let ctxModCheckToggleWhitelist = null;
  let ctxModCheckToggleWhitelistIcon = null;
  let ctxModCheckToggleWhitelistText = null;
  let pendingDeleteCallback = null;
  let pendingDeleteOptions = {};

  // Progress Elements
  let modCheckProgressWrap = null;
  let modCheckProgressFill = null;
  let modCheckProgressStage = null;
  let modCheckProgressFile = null;
  let modCheckProgressFilesCount = null;
  let modCheckProgressPercent = null;

  // Stats Elements
  let statModCheckTotalIssues = null;
  let statModCheckDuplicates = null;
  let statModCheckConflicts = null;
  let statModCheckMissingMesh = null;
  let statModCheckMissingTex = null;
  let statModCheckCorrupt = null;
  let statModCheckNonTs4 = null;
  let statModCheckScripts = null;
  let statModCheckGarbage = null;

  // Filter Elements
  let modCheckSearchInput = null;
  let modCheckerTableWrapper = null;
  let modCheckSubToolbar = null;
  let modCheckSubFilterIcon = null;
  let modCheckSubFilterTitle = null;
  let modCheckSubFilterChips = null;
  let modCheckSubToolbarActions = null;
  let btnModCheckAutoDeleteDuplicates = null;
  let modCheckAutoDedupBadge = null;
  let modCheckAutoDupOptionsCard = null;
  let modCheckAutoDupSummaryText = null;
  let modCheckAutoDupIntraLabel = null;
  let cbModCheckIncludeIntraMergeDups = null;
  let modCheckAutoDupIntraCountBadge = null;
  let cachedAutoDedupState = { key: null, result: null };
  let tabBadgeAll = null;
  let tabBadgeDup = null;
  let tabBadgeConflict = null;
  let tabBadgeMesh = null;
  let tabBadgeTex = null;
  let tabBadgeCorrupt = null;
  let tabBadgeNonTs4 = null;
  let tabBadgeScript = null;
  let tabBadgeGarbage = null;

  // Pagination Elements
  let modCheckPaginationBar = null;
  let modCheckPaginationInfo = null;
  let btnModCheckPagePrev = null;
  let btnModCheckPageNext = null;
  let modCheckPageNumbers = null;
  let modCheckPageSizeSelect = null;

  // State
  let pollInterval = null;
  let activeTab = 'all';
  let duplicateSubFilter = 'all';
  let duplicateTypeFilter = 'all';
  let conflictSubFilter = 'all';

  // Garbage Tab Sub-filters (.txt, .ini, .log, .html, .pdf, .jpg/png/gif, .bak, .zip/rar/7z)
  const DEFAULT_GARBAGE_FILTER = {
    txt: true,
    ini: true,
    log: false,
    html: false,
    pdf: true,
    img: true,
    bak: true,
    archive: true,
  };

  const STORAGE_KEY_GARBAGE_FILTER = 'zs_modcheck_garbage_filter';

  function readStoredGarbageFilter() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY_GARBAGE_FILTER);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed === 'object') {
          const result = Object.assign({}, DEFAULT_GARBAGE_FILTER, parsed);
          // Migration from legacy separate png/jpg filters
          if (parsed.img === undefined && (parsed.png !== undefined || parsed.jpg !== undefined)) {
            result.img = Boolean(parsed.png || parsed.jpg);
          }
          delete result.png;
          delete result.jpg;
          return result;
        }
      }
    } catch (e) {
      // ignore
    }
    return Object.assign({}, DEFAULT_GARBAGE_FILTER);
  }

  let garbageFilter = readStoredGarbageFilter();

  function getGarbageCategory(item) {
    const fn = (item.file_name || item.file_path || '').toLowerCase();
    const ext = fn.includes('.') ? '.' + fn.split('.').pop() : '';
    if (ext === '.txt') return 'txt';
    if (ext === '.ini') return 'ini';
    if (ext === '.log') return 'log';
    if (ext === '.html' || ext === '.htm') return 'html';
    if (ext === '.pdf') return 'pdf';
    if (['.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp', '.tga'].includes(ext)) return 'img';
    if (ext === '.bak') return 'bak';
    if (['.zip', '.rar', '.7z'].includes(ext) || item.resource_type === 'Archive') return 'archive';
    return 'other';
  }

  function isGarbageItemVisible(item) {
    const cat = getGarbageCategory(item);
    if (cat in garbageFilter) {
      return Boolean(garbageFilter[cat]);
    }
    return true;
  }
  let searchQuery = '';
  let sortCol = 'name';
  let sortDir = 'asc';
  let currentPage = 1;
  let pageSize = 50;
  let allModeLimit = 500;
  const ALL_MODE_STEP = 500;
  let currentIssues = [];
  let currentModGroups = [];
  let mergedPackPathsSet = new Set();
  let currentIssuesByModKey = new Map();
  let currentModGroupsByKey = new Map();
  let currentModGroupsByNormKey = new Map();
  let issuesDataVersion = 0;
  let whitelistVersion = 0;
  let cachedDupClustersState = { key: '', clusters: null };
  let cachedTableState = { key: '', groups: null };
  let lastRenderedPageKey = '';
  let lastHoveredDupGroupId = '';
  function invalidateModCheckTableCache() {
    issuesDataVersion++;
    cachedDupClustersState = { key: '', clusters: null };
    cachedTableState = { key: '', groups: null };
    lastRenderedPageKey = '';
  }
  function rebuildIssueIndexes() {
    mergedPackPathsSet.clear();
    currentIssuesByModKey.clear();
    const arr = currentIssues || [];
    for (let i = 0; i < arr.length; i++) {
      const iss = arr[i];
      if (!iss) continue;
      const np = normPath(iss.file_path);
      if (np && (iss.is_merged || iss.submod_name || iss.resource_type === 'Merged Submod')) {
        mergedPackPathsSet.add(np);
      }
      const mk = getModItemKey(iss);
      if (mk) {
        let bucket = currentIssuesByModKey.get(mk);
        if (!bucket) {
          bucket = [];
          currentIssuesByModKey.set(mk, bucket);
        }
        bucket.push(iss);
        const nk = normKey(mk);
        if (nk && nk !== mk) {
          let nBucket = currentIssuesByModKey.get(nk);
          if (!nBucket) {
            nBucket = [];
            currentIssuesByModKey.set(nk, nBucket);
          }
          nBucket.push(iss);
        }
      }
      if (iss.is_merged && iss.submod_name && iss.file_path) {
        const baseMk = `${iss.file_path}:::${iss.submod_name}`;
        if (baseMk !== mk) {
          let bBucket = currentIssuesByModKey.get(baseMk);
          if (!bBucket) {
            bBucket = [];
            currentIssuesByModKey.set(baseMk, bBucket);
          }
          bBucket.push(iss);
        }
      }
    }
  }
  function rebuildModGroupsIndex(groups) {
    currentModGroupsByKey.clear();
    currentModGroupsByNormKey.clear();
    const list = groups || [];
    for (let i = 0; i < list.length; i++) {
      const g = list[i];
      if (!g || !g.key) continue;
      currentModGroupsByKey.set(g.key, g);
      const nk = normKey(g.key);
      if (nk && !currentModGroupsByNormKey.has(nk)) {
        currentModGroupsByNormKey.set(nk, g);
      }
      const np = normPath(g.file_path);
      if (np && !currentModGroupsByNormKey.has(np)) {
        currentModGroupsByNormKey.set(np, g);
      }
    }
  }
  let selectedModKeys = new Set();
  let expandedModKeys = new Set();
  let conflictsWarningConfirmed = false;
  let scriptsWarningConfirmed = false;
  let lastStats = {};
  let hasPastScan = false;
  let hasLoadedResults = false;
  let isLoadingResults = false;
  let loadingProgressTimer = null;
  let loadingProgressValue = 0;
  let lastTotalFiles = 0;
  let lastMergedPkgs = 0;
  let lastMergedSubmods = 0;
  let lastScanFormatted = '';
  let lastScanTimestamp = 0;
  let lastScanDuration = 0;

  const normPath = (p) => (p || '').replace(/\\/g, '/').toLowerCase().trim();
  const normKey = (k) => {
    if (!k) return '';
    const parts = k.split(':::');
    if (parts.length > 1) {
      return normPath(parts[0]) + ':::' + parts[1].toLowerCase().trim();
    }
    return normPath(k);
  };

  const normSubmodSlug = (s) => {
    if (!s) return '';
    return s.trim()
      .replace(/\.package(off)?$/i, '')
      .replace(/[\s_]+package$/i, '')
      .replace(/[{}[\]()]/g, ' ')
      .replace(/[^\w\s+]/g, ' ')
      .replace(/[\s_]+/g, ' ')
      .trim()
      .toLowerCase();
  };

  const deletedModKeys = new Set();
  const deletedModPaths = new Set();
  const modInfoCache = new Map();

  async function getModTypeInfo(filePath) {
    if (!filePath) return { isPose: false, isStbl: false, isMerged: false };
    const nPath = normPath(filePath);
    if (modInfoCache.has(nPath)) {
      return modInfoCache.get(nPath);
    }
    if (typeof window.getCurrentPackages === 'function' || Array.isArray(window.currentPackages)) {
      const pkgs = typeof window.getCurrentPackages === 'function' ? window.getCurrentPackages() : window.currentPackages;
      const found = (pkgs || []).find(p => normPath(p.relPath) === nPath || normPath(p.path) === nPath);
      if (found) {
        const isMerged = Boolean(found.isMerged || (filePath || '').toLowerCase().includes('.merge.package'));
        const isPose = !isMerged && Boolean(found.isPosePack || found.isCasPose || found.modType === 'pose' || found.modType === 'posepack' || found.modType === 'cas_pose');
        const isStbl = !isMerged && Boolean(found.isStbl || found.modType === 'stbl');
        const result = { isPose, isStbl, isMerged, info: found };
        modInfoCache.set(nPath, result);
        return result;
      }
    }
    try {
      const res = await fetch(`/api/package/info?path=${encodeURIComponent(filePath)}`);
      const info = await res.json();
      if (info && !info.error) {
        const isMerged = Boolean(info.isMerged || (filePath || '').toLowerCase().includes('.merge.package'));
        const isPose = !isMerged && Boolean(info.isPosePack || info.isCasPose || info.modType === 'pose' || info.modType === 'posepack' || info.modType === 'cas_pose');
        const isStbl = !isMerged && Boolean(info.isStbl || info.modType === 'stbl');
        const result = { isPose, isStbl, isMerged, info };
        modInfoCache.set(nPath, result);
        return result;
      }
    } catch (e) {
      console.warn('[ModCheck] Failed to fetch mod type info:', e);
    }
    const fallback = { isPose: false, isStbl: false, isMerged: isMergePackFile(filePath) };
    modInfoCache.set(nPath, fallback);
    return fallback;
  }

  function openModInSims4Studio(filePath) {
    if (!filePath) return;
    if (typeof window.openInSims4Studio === 'function') {
      window.openInSims4Studio(filePath);
      return;
    }
    if (window.electronAPI && window.electronAPI.openInS4S) {
      window.electronAPI.openInS4S(filePath)
        .then(res => {
          if (res && res.success) {
            // Opened successfully
          } else if (res && (res.not_found || (res.error && (res.error.includes('не найден') || res.error.includes('not found'))))) {
            if (typeof window.showS4SNotFoundModal === 'function') {
              window.showS4SNotFoundModal();
            } else if (window.showToast) {
              window.showToast(res.error, 'warning');
            }
          } else {
            fallbackHttpS4S(filePath, (res && res.error) || null);
          }
        })
        .catch(err => fallbackHttpS4S(filePath, err.message));
      return;
    }
    fallbackHttpS4S(filePath);
  }

  function fallbackHttpS4S(filePath, previousError = null) {
    fetch('/api/s4s/open', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path: filePath })
    })
      .then(async r => {
        const text = await r.text();
        try {
          return JSON.parse(text);
        } catch (e) {
          throw new Error('Invalid JSON');
        }
      })
      .then(res => {
        if (!res.success) {
          if (res.not_found || (res.error && (res.error.includes('не найден') || res.error.includes('not found')))) {
            if (typeof window.showS4SNotFoundModal === 'function') {
              window.showS4SNotFoundModal();
              return;
            }
          }
          const errMsg = res.error || previousError || (window.t ? window.t('app.toast_error') : 'Неизвестная ошибка');
          if (window.showToast) {
            window.showToast(errMsg, 'error');
          } else if (window.customAlert) {
            window.customAlert(errMsg);
          }
        }
      })
      .catch(err => {
        const errMsg = previousError || err.message;
        if (window.showToast) {
          window.showToast(errMsg, 'error');
        } else if (window.customAlert) {
          window.customAlert(errMsg);
        }
      });
  }

  // Whitelist / Ignored mods state
  let whitelistedModKeys = new Set();
  try {
    const rawWh = localStorage.getItem('modcheck_whitelist_keys');
    if (rawWh) {
      const arr = JSON.parse(rawWh);
      if (Array.isArray(arr)) whitelistedModKeys = new Set(arr);
    }
  } catch (e) {
    whitelistedModKeys = new Set();
  }

  function saveWhitelist() {
    whitelistVersion++;
    invalidateModCheckTableCache();
    try {
      localStorage.setItem('modcheck_whitelist_keys', JSON.stringify(Array.from(whitelistedModKeys)));
    } catch (e) {
      console.warn('[ModCheck] Failed to save whitelist:', e);
    }
  }

  function toggleWhitelistMod(key) {
    if (!key) return;
    if (whitelistedModKeys.has(key)) {
      whitelistedModKeys.delete(key);
      selectedModKeys.delete(key);
      saveWhitelist();
      updateBatchDeleteButton();
      if (window.showToast) {
        window.showToast(t('modcheck.toast_removed_from_whitelist', {}, 'Мод возвращен в список проблем'), 'info');
      }
    } else {
      whitelistedModKeys.add(key);
      selectedModKeys.delete(key);
      saveWhitelist();
      updateBatchDeleteButton();
      if (window.showToast) {
        window.showToast(t('modcheck.toast_added_to_whitelist', {}, 'Мод добавлен в список исключений'), 'success');
      }
    }
    recalculateStatsFromIssues(lastStats);
    renderTable();
  }

  function getWhitelistTargetKeys(targetMod) {
    if (!targetMod) return [];
    if (selectedModKeys.size > 1) {
      return Array.from(selectedModKeys);
    }
    if (selectedModKeys.size === 1 && selectedModKeys.has(targetMod.key)) {
      return Array.from(selectedModKeys);
    }
    return [targetMod.key];
  }

  function setWhitelistForMultipleMods(keys, shouldRemove) {
    if (!keys || keys.length === 0) return;
    if (keys.length === 1) {
      toggleWhitelistMod(keys[0]);
      return;
    }

    if (shouldRemove) {
      keys.forEach(k => {
        whitelistedModKeys.delete(k);
        selectedModKeys.delete(k);
      });
      saveWhitelist();
      updateBatchDeleteButton();
      recalculateStatsFromIssues(lastStats);
      renderTable();
      if (window.showToast) {
        window.showToast(t('modcheck.toast_removed_multiple_from_whitelist', { count: keys.length }, `Возвращено из белого списка: ${keys.length}`), 'info');
      }
    } else {
      keys.forEach(k => {
        whitelistedModKeys.add(k);
        selectedModKeys.delete(k);
      });
      saveWhitelist();
      updateBatchDeleteButton();
      recalculateStatsFromIssues(lastStats);
      renderTable();
      if (window.showToast) {
        window.showToast(t('modcheck.toast_added_multiple_to_whitelist', { count: keys.length }, `Добавлено в белый список: ${keys.length}`), 'success');
      }
    }
  }

  async function chooseBackupFolder() {
    let folder = null;
    try {
      if (window.electronAPI && typeof window.electronAPI.selectFolder === 'function') {
        folder = await window.electronAPI.selectFolder({ title: t('modcheck.prompt_select_backup_folder', {}, 'Выберите папку для сохранения резервных копий') });
      }
    } catch (e) {
      console.warn('[ModCheck] selectFolder failed, fallback to prompt:', e);
    }
    if (!folder && (!window.electronAPI || typeof window.electronAPI.selectFolder !== 'function')) {
      const cur = localStorage.getItem('modcheck_backup_folder') || '';
      folder = prompt(t('modcheck.prompt_select_backup_folder', {}, 'Укажите папку для сохранения резервных копий:'), cur);
    }
    if (folder && folder.trim()) {
      const cleanPath = folder.trim();
      localStorage.setItem('modcheck_backup_folder', cleanPath);
      if (modCheckBackupFolderPath) {
        modCheckBackupFolderPath.textContent = cleanPath;
        modCheckBackupFolderPath.title = cleanPath;
      }
      if (cbModCheckBackupBeforeDelete && cbModCheckBackupBeforeDelete.checked && modCheckDeleteConfirmModal && modCheckDeleteConfirmModal.style.display !== 'none') {
        scheduleBackupDiskSpaceCheck(0, cleanPath);
      }
      return cleanPath;
    }
    return null;
  }

  function renderBackupSpaceStatus(stateClass, text) {
    if (!modCheckBackupSpaceStatus) {
      modCheckBackupSpaceStatus = document.getElementById('modCheckBackupSpaceStatus');
    }
    if (!modCheckBackupSpaceStatus) return;
    modCheckBackupSpaceStatus.className = 'modcheck-backup-space-status';
    if (!stateClass || !text) {
      modCheckBackupSpaceStatus.style.display = 'none';
      modCheckBackupSpaceStatus.textContent = '';
      return;
    }
    modCheckBackupSpaceStatus.classList.add(stateClass);
    modCheckBackupSpaceStatus.textContent = text;
    modCheckBackupSpaceStatus.style.display = 'flex';
  }

  function resetBackupSpaceStatus() {
    backupSpaceCheckState = { checked: false, enough: true, blocked: false, lastData: null };
    renderBackupSpaceStatus('', '');
  }

  function updateDeleteConfirmExecuteButtonState() {
    if (!btnExecuteModCheckDeleteConfirm || isDeleteInProgress) return;
    const totalCount = pendingDeleteItems.length;
    const hasDangerousDups = Array.isArray(lastRenderedDangerousDups) && lastRenderedDangerousDups.length > 0;
    const isAllDupsConfirmed = Boolean(cbModCheckConfirmAllDupsDelete && cbModCheckConfirmAllDupsDelete.checked);
    const backupBlocked = Boolean(
      cbModCheckBackupBeforeDelete &&
      cbModCheckBackupBeforeDelete.checked &&
      backupSpaceCheckState &&
      backupSpaceCheckState.blocked
    );
    btnExecuteModCheckDeleteConfirm.disabled = (
      totalCount === 0 ||
      (hasDangerousDups && !isAllDupsConfirmed) ||
      backupBlocked
    );
  }

  async function checkBackupDiskSpace(overrideFolder = null) {
    const token = ++backupSpaceCheckToken;
    const isBackupEnabled = Boolean(cbModCheckBackupBeforeDelete && cbModCheckBackupBeforeDelete.checked);
    const folder = (overrideFolder !== null && overrideFolder !== undefined)
      ? String(overrideFolder).trim()
      : (localStorage.getItem('modcheck_backup_folder') || '').trim();

    if (!isBackupEnabled || !folder || pendingDeleteItems.length === 0) {
      resetBackupSpaceStatus();
      updateDeleteConfirmExecuteButtonState();
      return null;
    }

    renderBackupSpaceStatus(
      'is-checking',
      t('modcheck.backup_space_checking', {}, '⏳ Проверка свободного места для резервной копии...')
    );

    const payloadItems = pendingDeleteItems.map(i => ({
      file_path: i.file_path,
      is_merged: Boolean(i.is_merged),
      submod_name: i.submod_name || null,
      file_size: Number(i.file_size || 0),
    }));

    try {
      const res = await fetch('/api/mods/checker/check_backup_space', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ backup_dir: folder, items: payloadItems }),
      });
      const data = await res.json();
      if (token !== backupSpaceCheckToken) return null;
      if (!cbModCheckBackupBeforeDelete || !cbModCheckBackupBeforeDelete.checked) {
        resetBackupSpaceStatus();
        updateDeleteConfirmExecuteButtonState();
        return null;
      }

      if (!data || !data.success) {
        const errTxt = (data && data.error) ? data.error : 'Error';
        backupSpaceCheckState = { checked: true, enough: true, blocked: false, lastData: data };
        renderBackupSpaceStatus(
          'is-error',
          t('modcheck.backup_space_error', { error: errTxt }, `⚠️ Не удалось проверить место в папке бэкапа: ${errTxt}`)
        );
        updateDeleteConfirmExecuteButtonState();
        return data;
      }

      if (!data.exists) {
        backupSpaceCheckState = { checked: true, enough: false, blocked: true, lastData: data };
        renderBackupSpaceStatus(
          'is-error',
          t('modcheck.backup_folder_missing', {}, '⚠️ Папка бэкапа не найдена на диске. Выберите существующую папку или снимите галку бэкапа.')
        );
        updateDeleteConfirmExecuteButtonState();
        return data;
      }

      const reqText = formatModFileSize(Number(data.required_bytes || 0));
      const freeText = formatModFileSize(Number(data.free_bytes || 0));
      const driveText = data.drive || folder;

      if (!data.enough) {
        const shortText = formatModFileSize(Number(data.shortfall_bytes || 0));
        backupSpaceCheckState = { checked: true, enough: false, blocked: true, lastData: data };
        renderBackupSpaceStatus(
          'is-error',
          t(
            'modcheck.backup_space_not_enough',
            { drive: driveText, required: reqText, free: freeText, shortfall: shortText },
            `❌ Недостаточно места на ${driveText}: для бэкапа требуется ${reqText}, свободно ${freeText} (не хватает ${shortText}). Выберите другой диск или снимите галку бэкапа.`
          )
        );
      } else {
        backupSpaceCheckState = { checked: true, enough: true, blocked: false, lastData: data };
        renderBackupSpaceStatus(
          'is-ok',
          t(
            'modcheck.backup_space_ok',
            { required: reqText, free: freeText, drive: driveText },
            `✅ Места достаточно: требуется ${reqText} • свободно ${freeText} (${driveText})`
          )
        );
      }
      updateDeleteConfirmExecuteButtonState();
      return data;
    } catch (err) {
      if (token !== backupSpaceCheckToken) return null;
      const errMsg = String(err && err.message ? err.message : err);
      backupSpaceCheckState = { checked: true, enough: true, blocked: false, lastData: null };
      renderBackupSpaceStatus(
        'is-error',
        t('modcheck.backup_space_error', { error: errMsg }, `⚠️ Не удалось проверить место в папке бэкапа: ${errMsg}`)
      );
      updateDeleteConfirmExecuteButtonState();
      return null;
    }
  }

  function scheduleBackupDiskSpaceCheck(delayMs = 80, overrideFolder = null) {
    if (backupSpaceDebounceTimer) {
      clearTimeout(backupSpaceDebounceTimer);
      backupSpaceDebounceTimer = null;
    }
    backupSpaceCheckToken++;
    if (delayMs <= 0) {
      checkBackupDiskSpace(overrideFolder);
    } else {
      backupSpaceDebounceTimer = setTimeout(() => {
        backupSpaceDebounceTimer = null;
        checkBackupDiskSpace(overrideFolder);
      }, delayMs);
    }
  }

  const STORAGE_KEY_LAST_SCAN = 'zs_modcheck_last_scan';

  function readStoredScanSummary() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY_LAST_SCAN);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && (parsed.lastScanTimestamp > 0 || parsed.lastScanFormatted)) {
          return parsed;
        }
      }
    } catch (e) {
      // ignore
    }
    return null;
  }

  function writeStoredScanSummary(summary) {
    try {
      if (summary && (summary.lastScanTimestamp > 0 || summary.lastScanFormatted)) {
        localStorage.setItem(STORAGE_KEY_LAST_SCAN, JSON.stringify(summary));
      }
    } catch (e) {
      // ignore
    }
  }

  // Restore initial scan summary from localStorage immediately on script load
  const initialStoredScan = readStoredScanSummary();
  if (initialStoredScan) {
    hasPastScan = true;
    lastScanTimestamp = initialStoredScan.lastScanTimestamp || 0;
    lastScanFormatted = initialStoredScan.lastScanFormatted || '';
    lastScanDuration = Number(initialStoredScan.lastScanDuration || (initialStoredScan.stats && initialStoredScan.stats.elapsed_time) || 0);
    lastTotalFiles = initialStoredScan.totalFiles || 0;
    lastMergedPkgs = initialStoredScan.mergedPackagesCount || 0;
    lastMergedSubmods = initialStoredScan.mergedSubmodsCount || 0;
    lastStats = initialStoredScan.stats || {};
  }

  function initDOMElements() {
    mainMenuBtn = document.getElementById('mainMenuBtn');
    brandLogoBtn = document.getElementById('brandLogoBtn') || document.querySelector('.brand');
    headerDropdownMenu = document.getElementById('headerDropdownMenu');
    if (headerDropdownMenu && headerDropdownMenu.parentElement !== document.body) {
      document.body.appendChild(headerDropdownMenu);
    }
    modCheckerModal = document.getElementById('modCheckerModal');
    modCheckerModalTitle = document.getElementById('modCheckerModalTitle');
    modCheckerModalSubtitle = document.getElementById('modCheckerModalSubtitle');
    btnCloseModCheckModal = document.getElementById('btnCloseModCheckModal');
    btnModCheckMaximize = document.getElementById('btnModCheckMaximize');
    btnModCheckStart = document.getElementById('btnModCheckStart');
    btnModCheckCancel = document.getElementById('btnModCheckCancel');
    btnModCheckRescan = document.getElementById('btnModCheckRescan');
    btnModCheckExport = document.getElementById('btnModCheckExport');
    btnModCheckBatchDelete = document.getElementById('btnModCheckBatchDelete');
    batchDeleteCountBadge = document.getElementById('batchDeleteCountBadge');

    modCheckDeleteConfirmModal = document.getElementById('modCheckDeleteConfirmModal');
    closeModCheckDeleteConfirmModalBtn = document.getElementById('closeModCheckDeleteConfirmModalBtn');
    btnCancelModCheckDeleteConfirm = document.getElementById('btnCancelModCheckDeleteConfirm');
    btnExecuteModCheckDeleteConfirm = document.getElementById('btnExecuteModCheckDeleteConfirm');
    btnExecuteModCheckDeleteConfirmText = document.getElementById('btnExecuteModCheckDeleteConfirmText');
    modCheckDeleteConfirmTitle = document.getElementById('modCheckDeleteConfirmTitle');
    modCheckDeleteConfirmHeading = document.getElementById('modCheckDeleteConfirmHeading');
    modCheckDeleteConfirmWarning = document.getElementById('modCheckDeleteConfirmWarning');
    modCheckDeleteConfirmList = document.getElementById('modCheckDeleteConfirmList');
    modCheckDeleteConfirmCount = document.getElementById('modCheckDeleteConfirmCount');
    modCheckDeleteConfirmSummaryBadges = document.getElementById('modCheckDeleteConfirmSummaryBadges');

    modCheckHeaderSummary = document.getElementById('modCheckHeaderSummary');
    modCheckLastScanTime = document.getElementById('modCheckLastScanTime');
    btnModCheckHelp = document.getElementById('btnModCheckHelp');
    modCheckHelpModal = document.getElementById('modCheckHelpModal');
    btnCloseModCheckHelpModal = document.getElementById('btnCloseModCheckHelpModal');
    btnModCheckHelpOk = document.getElementById('btnModCheckHelpOk');
    cbModCheckHelpDontShowAgain = document.getElementById('cbModCheckHelpDontShowAgain');
    modCheckContextMenu = document.getElementById('modCheckContextMenu');

    modCheckProgressWrap = document.getElementById('modCheckProgressWrap');
    modCheckProgressFill = document.getElementById('modCheckProgressFill');
    modCheckProgressStage = document.getElementById('modCheckProgressStage');
    modCheckProgressFile = document.getElementById('modCheckProgressFile');
    modCheckProgressFilesCount = document.getElementById('modCheckProgressFilesCount');
    modCheckProgressPercent = document.getElementById('modCheckProgressPercent');

    statModCheckTotalIssues = document.getElementById('statModCheckTotalIssues');
    statModCheckDuplicates = document.getElementById('statModCheckDuplicates');
    statModCheckConflicts = document.getElementById('statModCheckConflicts');
    statModCheckMissingMesh = document.getElementById('statModCheckMissingMesh');
    statModCheckMissingTex = document.getElementById('statModCheckMissingTex');
    statModCheckCorrupt = document.getElementById('statModCheckCorrupt');
    statModCheckNonTs4 = document.getElementById('statModCheckNonTs4');
    statModCheckScripts = document.getElementById('statModCheckScripts');
    statModCheckGarbage = document.getElementById('statModCheckGarbage');

    modCheckSearchInput = document.getElementById('modCheckSearchInput');
    modCheckerTableWrapper = document.getElementById('modCheckerTableWrapper');
    modCheckSubToolbar = document.getElementById('modCheckSubToolbar');
    modCheckSubFilterIcon = document.getElementById('modCheckSubFilterIcon');
    modCheckSubFilterTitle = document.getElementById('modCheckSubFilterTitle');
    modCheckSubFilterChips = document.getElementById('modCheckSubFilterChips');
    modCheckSubToolbarActions = document.getElementById('modCheckSubToolbarActions');
    btnModCheckAutoDeleteDuplicates = document.getElementById('btnModCheckAutoDeleteDuplicates');
    modCheckAutoDedupBadge = document.getElementById('modCheckAutoDedupBadge');
    modCheckAutoDupOptionsCard = document.getElementById('modCheckAutoDupOptionsCard');
    modCheckAutoDupSummaryText = document.getElementById('modCheckAutoDupSummaryText');
    modCheckAutoDupIntraLabel = document.getElementById('modCheckAutoDupIntraLabel');
    cbModCheckIncludeIntraMergeDups = document.getElementById('cbModCheckIncludeIntraMergeDups');
    modCheckAutoDupIntraCountBadge = document.getElementById('modCheckAutoDupIntraCountBadge');

    tabBadgeAll = document.getElementById('tabBadgeAll');
    tabBadgeDup = document.getElementById('tabBadgeDup');
    tabBadgeConflict = document.getElementById('tabBadgeConflict');
    tabBadgeMesh = document.getElementById('tabBadgeMesh');
    tabBadgeTex = document.getElementById('tabBadgeTex');
    tabBadgeCorrupt = document.getElementById('tabBadgeCorrupt');
    tabBadgeNonTs4 = document.getElementById('tabBadgeNonTs4');
    tabBadgeScript = document.getElementById('tabBadgeScript');
    tabBadgeGarbage = document.getElementById('tabBadgeGarbage');
    tabBadgeIgnored = document.getElementById('tabBadgeIgnored');
    btnModCheckClearIgnored = document.getElementById('btnModCheckClearIgnored');
    modCheckClearWhitelistModal = document.getElementById('modCheckClearWhitelistModal');
    btnCloseModCheckClearWhitelistModal = document.getElementById('btnCloseModCheckClearWhitelistModal');
    btnCancelModCheckClearWhitelist = document.getElementById('btnCancelModCheckClearWhitelist');
    btnConfirmModCheckClearWhitelist = document.getElementById('btnConfirmModCheckClearWhitelist');

    cbModCheckBackupBeforeDelete = document.getElementById('cbModCheckBackupBeforeDelete');
    modCheckBackupFolderPath = document.getElementById('modCheckBackupFolderPath');
    btnChangeModCheckBackupFolder = document.getElementById('btnChangeModCheckBackupFolder');
    modCheckBackupSpaceStatus = document.getElementById('modCheckBackupSpaceStatus');
    modCheckDeleteConfigWarning = document.getElementById('modCheckDeleteConfigWarning');
    modCheckDeleteCustomFolderWarning = document.getElementById('modCheckDeleteCustomFolderWarning');
    modCheckDeleteCustomFolderWarningText = document.getElementById('modCheckDeleteCustomFolderWarningText');
    modCheckDeleteAllDuplicatesWarning = document.getElementById('modCheckDeleteAllDuplicatesWarning');
    modCheckDeleteAllDupsWarningHeading = document.getElementById('modCheckDeleteAllDupsWarningHeading');
    modCheckDeleteAllDupsWarningList = document.getElementById('modCheckDeleteAllDupsWarningList');
    cbModCheckConfirmAllDupsDelete = document.getElementById('cbModCheckConfirmAllDupsDelete');

    ctxModCheckToggleWhitelist = document.getElementById('ctxModCheckToggleWhitelist');
    ctxModCheckToggleWhitelistIcon = document.getElementById('ctxModCheckToggleWhitelistIcon');
    ctxModCheckToggleWhitelistText = document.getElementById('ctxModCheckToggleWhitelistText');

    modCheckPaginationBar = document.getElementById('modCheckPaginationBar');
    modCheckPaginationInfo = document.getElementById('modCheckPaginationInfo');
    btnModCheckPagePrev = document.getElementById('btnModCheckPagePrev');
    btnModCheckPageNext = document.getElementById('btnModCheckPageNext');
    modCheckPageNumbers = document.getElementById('modCheckPageNumbers');
    modCheckPageSizeSelect = document.getElementById('modCheckPageSizeSelect');

    // Immediately restore cached scan state if available in storage or memory
    if (hasPastScan && (lastScanTimestamp > 0 || lastScanFormatted)) {
      updateLastScanTime(lastScanFormatted, lastScanTimestamp, lastScanDuration);
      updateHeaderSummary(lastTotalFiles, lastMergedPkgs, lastMergedSubmods);
      if (lastStats) updateHeroStats(lastTotalFiles, lastStats);
      if (btnModCheckStart) {
        btnModCheckStart.innerHTML = '<span>🔄</span> <span data-i18n="modcheck.btn_rescan">' + t('modcheck.btn_rescan', {}, 'Пересканировать') + '</span>';
      }
      if (hasLoadedResults && currentIssues && currentIssues.length > 0) {
        const expectedCacheKey = `${issuesDataVersion}|${activeTab}|${duplicateSubFilter}|${duplicateTypeFilter}|${conflictSubFilter}|${JSON.stringify(garbageFilter)}|${searchQuery}|${sortCol}|${sortDir}`;
        const expectedPageKey = `${expectedCacheKey}|${currentPage}|${pageSize}|${expandedModKeys.size}|${selectedModKeys.size}`;
        if (lastRenderedPageKey !== expectedPageKey || !modCheckerTableWrapper || !modCheckerTableWrapper.querySelector('table')) {
          renderTable();
        }
      } else {
        renderLoadingScreen();
      }
    }
  }

  function t(key, params, fallback) {
    if (window.t) {
      return window.t(key, params, fallback);
    }
    return fallback || key;
  }

  function escapeHtml(str) {
    if (!str) return '';
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  // =========================================================================
  // Header Dropdown Menu
  // =========================================================================

  function toggleDropdownMenu(e, triggerEl) {
    if (e) e.stopPropagation();
    if (!headerDropdownMenu) return;

    const targetTrigger = triggerEl || (e && e.currentTarget) || mainMenuBtn;
    const isVisible = headerDropdownMenu.style.display !== 'none';

    if (isVisible && currentMenuTrigger === targetTrigger) {
      closeDropdownMenu();
      return;
    }

    currentMenuTrigger = targetTrigger;

    if (targetTrigger && (targetTrigger === brandLogoBtn || targetTrigger.closest?.('#brandLogoBtn, .brand'))) {
      const rect = (brandLogoBtn || targetTrigger).getBoundingClientRect();
      headerDropdownMenu.style.position = 'fixed';
      headerDropdownMenu.style.top = `${Math.round(rect.bottom + 2)}px`;
      headerDropdownMenu.style.left = `${Math.max(8, Math.round(rect.left))}px`;
      headerDropdownMenu.style.right = 'auto';
      if (brandLogoBtn) brandLogoBtn.classList.add('is-menu-open');
      if (mainMenuBtn) mainMenuBtn.classList.remove('is-active');
    } else {
      const rect = mainMenuBtn ? mainMenuBtn.getBoundingClientRect() : null;
      headerDropdownMenu.style.position = 'fixed';
      if (rect) {
        headerDropdownMenu.style.top = `${Math.round(rect.bottom + 6)}px`;
        headerDropdownMenu.style.right = `${Math.max(8, Math.round(window.innerWidth - rect.right))}px`;
        headerDropdownMenu.style.left = 'auto';
      } else {
        headerDropdownMenu.style.top = '68px';
        headerDropdownMenu.style.right = '24px';
        headerDropdownMenu.style.left = 'auto';
      }
      if (brandLogoBtn) brandLogoBtn.classList.remove('is-menu-open');
      if (mainMenuBtn) mainMenuBtn.classList.add('is-active');
    }

    headerDropdownMenu.style.display = 'flex';
    headerDropdownMenu.style.flexDirection = 'column';
    headerDropdownMenu.style.zIndex = '10000050';
  }

  function closeDropdownMenu() {
    if (typeof window._closeHeaderDropdownMenu === 'function') {
      window._closeHeaderDropdownMenu();
      return;
    }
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

  // =========================================================================
  // Modal Open / Close / Maximize
  // =========================================================================

  function openModCheckerModal() {
    conflictsWarningConfirmed = false;
    scriptsWarningConfirmed = false;
    closeDropdownMenu();
    initDOMElements();
    if (!modCheckerModal) {
      modCheckerModal = document.getElementById('modCheckerModal');
    }
    if (!modCheckerModal) {
      console.error('[ModChecker] #modCheckerModal element not found in DOM!');
      return;
    }
    updateSubToolbar();
    modCheckerModal.style.display = 'flex';
    modCheckerModal.classList.add('active');

    const isMax = localStorage.getItem('zs_mod_checker_maximized') === 'true';
    setModCheckerMaximized(isMax);

    // Show warning/help modal on entrance if not suppressed by user
    const hideHelp = localStorage.getItem('modcheck_hide_warning_modal') === 'true';
    if (!hideHelp) {
      openModCheckHelpModal();
    }

    // If scan info or cached issues are already in memory or localStorage, display immediately
    if (hasPastScan && (lastScanTimestamp > 0 || lastScanFormatted)) {
      if (btnModCheckStart) {
        btnModCheckStart.innerHTML = '<span>🔄</span> <span data-i18n="modcheck.btn_rescan">' + t('modcheck.btn_rescan', {}, 'Пересканировать') + '</span>';
      }
      updateLastScanTime(lastScanFormatted, lastScanTimestamp, lastScanDuration);
      updateHeaderSummary(lastTotalFiles, lastMergedPkgs, lastMergedSubmods);
      if (lastStats) updateHeroStats(lastTotalFiles, lastStats);
      if (hasLoadedResults && currentIssues && currentIssues.length > 0) {
        const expectedCacheKey = `${issuesDataVersion}|${activeTab}|${duplicateSubFilter}|${duplicateTypeFilter}|${conflictSubFilter}|${JSON.stringify(garbageFilter)}|${searchQuery}|${sortCol}|${sortDir}`;
        const expectedPageKey = `${expectedCacheKey}|${currentPage}|${pageSize}|${expandedModKeys.size}|${selectedModKeys.size}`;
        if (lastRenderedPageKey !== expectedPageKey || !modCheckerTableWrapper || !modCheckerTableWrapper.querySelector('table')) {
          renderTable();
        }
      } else {
        renderLoadingScreen();
      }
    } else {
      updateLastScanTime('', 0);
      renderInitialScreen();
    }

    checkStatusOnOpen();
  }

  function closeModCheckerModal() {
    closeModCheckHelpModal();
    closeModCheckContextMenu();
    const cancelGlobal = document.getElementById('btnCancelGlobalLoading');
    if (cancelGlobal && cancelGlobal.style.display !== 'none') {
      try { cancelGlobal.click(); } catch (e) {}
    }
    const pkgModal = document.getElementById('package3DPreviewModal');
    if (pkgModal && pkgModal.style.display !== 'none') {
      const closeBtn = document.getElementById('btnClosePackage3DPreview');
      if (closeBtn) closeBtn.click();
      else pkgModal.style.display = 'none';
    }
    const isMergeOpen = (typeof window.isMergeModalVisible === 'function') ? window.isMergeModalVisible() : Boolean(document.getElementById('mergeModal') && document.getElementById('mergeModal').style.display && document.getElementById('mergeModal').style.display !== 'none');
    if (isMergeOpen) {
      const closeBtn = document.getElementById('closeMergeModalBtn');
      if (closeBtn) closeBtn.click();
      else {
        const modal = document.getElementById('mergeModal');
        if (modal) modal.style.display = 'none';
      }
    }
    if (!modCheckerModal) {
      modCheckerModal = document.getElementById('modCheckerModal');
    }
    if (!modCheckerModal) return;
    modCheckerModal.style.display = 'none';
    modCheckerModal.classList.remove('active');
    if (pollInterval) {
      clearInterval(pollInterval);
      pollInterval = null;
    }
  }

  function setModCheckerMaximized(isMax) {
    if (!modCheckerModal) return;
    modCheckerModal.classList.toggle('is-maximized', isMax);
    localStorage.setItem('zs_mod_checker_maximized', String(isMax));

    const iconMax = btnModCheckMaximize ? btnModCheckMaximize.querySelector('.icon-maximize') : null;
    const iconRestore = btnModCheckMaximize ? btnModCheckMaximize.querySelector('.icon-restore') : null;
    if (iconMax && iconRestore) {
      iconMax.style.display = isMax ? 'none' : 'block';
      iconRestore.style.display = isMax ? 'block' : 'none';
    }
    if (btnModCheckMaximize) {
      btnModCheckMaximize.title = isMax
        ? t('household.btn_restore', {}, 'Восстановить')
        : t('household.btn_maximize', {}, 'Развернуть');
    }
  }

  function openModCheckHelpModal() {
    initDOMElements();
    if (!modCheckHelpModal) {
      modCheckHelpModal = document.getElementById('modCheckHelpModal');
    }
    if (!modCheckHelpModal) return;
    if (cbModCheckHelpDontShowAgain) {
      cbModCheckHelpDontShowAgain.checked = (localStorage.getItem('modcheck_hide_warning_modal') === 'true');
    }
    modCheckHelpModal.style.display = 'flex';
    modCheckHelpModal.classList.add('active');
  }

  function closeModCheckHelpModal() {
    if (!modCheckHelpModal) {
      modCheckHelpModal = document.getElementById('modCheckHelpModal');
    }
    if (cbModCheckHelpDontShowAgain) {
      localStorage.setItem('modcheck_hide_warning_modal', cbModCheckHelpDontShowAgain.checked ? 'true' : 'false');
    }
    if (modCheckHelpModal) {
      modCheckHelpModal.style.display = 'none';
      modCheckHelpModal.classList.remove('active');
    }
  }

  function openModCheckClearWhitelistModal() {
    initDOMElements();
    if (!modCheckClearWhitelistModal) {
      modCheckClearWhitelistModal = document.getElementById('modCheckClearWhitelistModal');
    }
    if (!modCheckClearWhitelistModal) return;
    modCheckClearWhitelistModal.style.display = 'flex';
    modCheckClearWhitelistModal.classList.add('active');
  }

  function closeModCheckClearWhitelistModal() {
    if (!modCheckClearWhitelistModal) {
      modCheckClearWhitelistModal = document.getElementById('modCheckClearWhitelistModal');
    }
    if (modCheckClearWhitelistModal) {
      modCheckClearWhitelistModal.style.display = 'none';
      modCheckClearWhitelistModal.classList.remove('active');
    }
  }

  // =========================================================================
  // Scanner API Calls & Polling
  // =========================================================================

  async function checkStatusOnOpen() {
    try {
      const res = await fetch('/api/mods/checker/status');
      if (!res.ok) {
        if (hasPastScan) {
          if (!currentIssues || currentIssues.length === 0) renderLoadingScreen();
          await loadResults();
        }
        return;
      }
      const data = await res.json();
      updateUIWithStatus(data);

      if (data.running) {
        startPolling();
      } else if (data.has_past_scan || data.last_scanned || data.status === 'finished' || (data.total_files && data.total_files > 0) || hasPastScan) {
        hasPastScan = true;
        const serverTs = data.last_scanned || 0;
        // If results are already loaded in memory and the scan timestamp hasn't changed, skip redundant re-fetching
        if (hasLoadedResults && currentIssues && currentIssues.length > 0 && serverTs > 0 && serverTs === lastScanTimestamp) {
          return;
        }
        if (!hasLoadedResults || !currentIssues || currentIssues.length === 0) {
          renderLoadingScreen();
        }
        await loadResults();
      } else {
        hasPastScan = false;
        renderInitialScreen();
      }
    } catch (e) {
      console.error('[ModChecker] Error checking initial status:', e);
      if (hasPastScan) {
        if (!currentIssues || currentIssues.length === 0) renderLoadingScreen();
        loadResults().catch(() => { });
      }
    }
  }

  function stopLoadingProgressTimer() {
    if (loadingProgressTimer) {
      clearInterval(loadingProgressTimer);
      loadingProgressTimer = null;
    }
  }

  function updateLoadingScreenProgress(percent, stageText) {
    const pct = Math.max(0, Math.min(100, Math.round(Number(percent) || 0)));
    loadingProgressValue = pct;
    const fillEl = document.getElementById('modCheckLoadingBarFill');
    if (fillEl) fillEl.style.width = `${pct}%`;
    const pctEl = document.getElementById('modCheckLoadingPct');
    if (pctEl) pctEl.textContent = `${pct}%`;
    if (stageText !== undefined && stageText !== null && stageText !== '') {
      const stageEl = document.getElementById('modCheckLoadingStage');
      if (stageEl) stageEl.textContent = stageText;
    }
  }

  function startLoadingProgressCreep(maxPct = 42) {
    stopLoadingProgressTimer();
    loadingProgressTimer = setInterval(() => {
      if (!document.getElementById('modCheckLoadingScreenWrap') || !isLoadingResults) {
        stopLoadingProgressTimer();
        return;
      }
      if (loadingProgressValue < maxPct) {
        const step = loadingProgressValue < 20 ? 3 : (loadingProgressValue < 32 ? 2 : 1);
        updateLoadingScreenProgress(Math.min(maxPct, loadingProgressValue + step));
      } else {
        stopLoadingProgressTimer();
      }
    }, 140);
  }

  function renderLoadingScreen(message, initialPct = 8, stageText = '') {
    if (!modCheckerTableWrapper) return;
    if (modCheckPaginationBar) modCheckPaginationBar.style.display = 'none';
    if (btnModCheckBatchDelete) btnModCheckBatchDelete.style.display = 'none';
    if (modCheckSubToolbar) modCheckSubToolbar.style.display = 'none';

    const pct = Math.max(0, Math.min(100, Math.round(Number(initialPct) || 0)));

    // If loading screen is already rendered and in DOM, update progress smoothly without recreating elements
    const existing = document.getElementById('modCheckLoadingScreenWrap');
    if (existing && !message) {
      const nextPct = pct > loadingProgressValue ? pct : loadingProgressValue;
      updateLoadingScreenProgress(nextPct, stageText);
      return;
    }

    loadingProgressValue = pct;
    const title = message || t('modcheck.loading_cached_results', {}, 'Загрузка результатов проверки...');
    const desc = t('modcheck.loading_cached_desc', {}, 'Чтение данных из базы и подготовка списка модов...');
    const stageLabel = stageText || t('modcheck.loading_stage_fetch', {}, 'Запрос данных из базы...');

    modCheckerTableWrapper.innerHTML = `
      <div class="modcheck-initial-screen modcheck-loading-screen" id="modCheckLoadingScreenWrap" style="padding: 64px 20px; text-align: center; max-width: 580px; margin: 0 auto; color: var(--text-dim);">
        <div style="position: relative; width: 68px; height: 68px; margin: 0 auto 20px; display: flex; align-items: center; justify-content: center;">
          <div style="position: absolute; inset: 0; border-radius: 50%; border: 3px solid rgba(56, 189, 248, 0.16); border-top-color: var(--accent-color, #38bdf8); animation: modCheckSpin 0.85s linear infinite;"></div>
          <span style="font-size: 30px; filter: drop-shadow(0 4px 10px rgba(56, 189, 248, 0.45));">🩺</span>
        </div>
        <div style="font-size: 18px; font-weight: 700; color: var(--text-main); margin-bottom: 8px;" data-i18n="modcheck.loading_cached_results">
          ${escapeHtml(title)}
        </div>
        <div style="font-size: 13px; line-height: 1.6; color: var(--text-muted); max-width: 460px; margin: 0 auto;" data-i18n="modcheck.loading_cached_desc">
          ${escapeHtml(desc)}
        </div>
        <div style="width: 100%; max-width: 420px; margin: 22px auto 8px; background: rgba(255,255,255,0.06); border-radius: 8px; height: 9px; overflow: hidden; border: 1px solid var(--border-glass, rgba(255,255,255,0.12)); box-shadow: inset 0 1px 3px rgba(0,0,0,0.3);">
          <div id="modCheckLoadingBarFill" style="height: 100%; width: ${pct}%; background: linear-gradient(90deg, #0ea5e9, #38bdf8, #22c55e); border-radius: 8px; transition: width 0.2s ease;"></div>
        </div>
        <div style="display: flex; align-items: center; justify-content: space-between; gap: 10px; max-width: 420px; margin: 0 auto; font-size: 12px; color: var(--text-muted);">
          <span id="modCheckLoadingStage" style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">${escapeHtml(stageLabel)}</span>
          <span id="modCheckLoadingPct" style="font-weight: 700; color: var(--text-main); font-family: monospace; flex-shrink: 0;">${pct}%</span>
        </div>
      </div>
    `;
  }

  function renderInitialScreen() {
    if (hasPastScan && (lastScanTimestamp > 0 || lastScanFormatted)) {
      if (hasLoadedResults && currentIssues && currentIssues.length > 0) {
        const expectedCacheKey = `${issuesDataVersion}|${activeTab}|${duplicateSubFilter}|${duplicateTypeFilter}|${conflictSubFilter}|${JSON.stringify(garbageFilter)}|${searchQuery}|${sortCol}|${sortDir}`;
        const expectedPageKey = `${expectedCacheKey}|${currentPage}|${pageSize}|${expandedModKeys.size}|${selectedModKeys.size}`;
        if (lastRenderedPageKey !== expectedPageKey || !modCheckerTableWrapper || !modCheckerTableWrapper.querySelector('table')) {
          renderTable();
        }
      } else {
        renderLoadingScreen();
      }
      return;
    }
    hasLoadedResults = false;
    if (!modCheckerTableWrapper) return;
    if (modCheckPaginationBar) modCheckPaginationBar.style.display = 'none';
    currentIssues = [];
    currentModGroups = [];
    mergedPackPathsSet.clear();
    currentIssuesByModKey.clear();
    currentModGroupsByKey.clear();
    currentModGroupsByNormKey.clear();
    cachedDupClustersState = { key: '', clusters: null };
    lastHoveredDupGroupId = '';
    allModeLimit = ALL_MODE_STEP;
    selectedModKeys.clear();
    updateBatchDeleteButton();
    updateHeroStats(0, {});
    updateHeaderSummary(lastTotalFiles || 0, lastStats.merged_packages_count || 0, lastStats.merged_submods_checked || 0);
    updateLastScanTime('', 0);
    if (btnModCheckStart) {
      btnModCheckStart.innerHTML = '<span>▶</span> <span data-i18n="modcheck.btn_start">' + t('modcheck.btn_start', {}, 'Начать проверку') + '</span>';
    }

    modCheckerTableWrapper.innerHTML = `
      <div class="modcheck-initial-screen" style="padding: 64px 20px; text-align: center; max-width: 580px; margin: 0 auto; color: var(--text-dim);">
        <div style="font-size: 52px; margin-bottom: 16px; filter: drop-shadow(0 4px 12px rgba(0,0,0,0.35));">🩺</div>
        <div style="font-size: 18px; font-weight: 700; color: var(--text-main); margin-bottom: 8px;" data-i18n="modcheck.initial_title">
          ${t('modcheck.initial_title', {}, 'Проверка модов еще не проводилась')}
        </div>
        <div style="font-size: 13px; line-height: 1.6; color: var(--text-muted); margin-bottom: 24px;" data-i18n="modcheck.initial_desc">
          ${t('modcheck.initial_desc', {}, 'Нажмите кнопку ниже для запуска глубокой диагностики: поиск конфликтов между скриптами, отсутствующих мешей и текстур, дубликатов, битых файлов и лишнего мусора.')}
        </div>
        <button type="button" class="btn-primary" id="btnModCheckHeroStart" style="padding: 12px 32px; font-size: 15px; font-weight: 700; border-radius: 8px; box-shadow: 0 4px 20px rgba(34, 197, 94, 0.35); display: inline-flex; align-items: center; gap: 10px; cursor: pointer; transition: transform 0.15s ease;">
          <span style="font-size: 16px;">▶</span>
          <span data-i18n="modcheck.btn_start">${t('modcheck.btn_start', {}, 'Начать проверку')}</span>
        </button>
      </div>
    `;

    const heroBtn = document.getElementById('btnModCheckHeroStart');
    if (heroBtn) {
      heroBtn.addEventListener('click', () => {
        startScan();
      });
    }
  }

  function renderScanningScreen(stageLabel, currentFile, percent, checkedFiles = 0, remainingFiles = 0, totalFiles = 0) {
    if (!modCheckerTableWrapper) return;
    if (modCheckPaginationBar) modCheckPaginationBar.style.display = 'none';

    const pct = Math.max(0, Math.min(100, Math.round(percent || 0)));
    const existing = document.getElementById('modCheckScanningScreenWrap');
    if (existing) {
      const stageEl = document.getElementById('modCheckScanningStage');
      if (stageEl && stageLabel) stageEl.textContent = stageLabel;
      const fileEl = document.getElementById('modCheckScanningFile');
      if (fileEl) fileEl.textContent = currentFile || '';
      const fillEl = document.getElementById('modCheckScanningBarFill');
      if (fillEl) fillEl.style.width = `${pct}%`;
      const pctEl = document.getElementById('modCheckScanningPct');
      if (pctEl) pctEl.textContent = `${pct}%`;
      const filesEl = document.getElementById('modCheckScanningFilesCount');
      if (filesEl) {
        if (totalFiles > 0) {
          filesEl.style.display = 'inline-flex';
          filesEl.innerHTML = `
            <span style="color: var(--text-muted, #94a3b8);">${escapeHtml(t('modcheck.files_checked_label', {}, 'Проверено:'))}</span>
            <b style="color: #38bdf8; font-family: monospace; margin-left: 4px;">${checkedFiles}</b>
            <span style="color: rgba(255,255,255,0.25); margin: 0 6px;">·</span>
            <span style="color: var(--text-muted, #94a3b8);">${escapeHtml(t('modcheck.files_remaining_label', {}, 'Осталось:'))}</span>
            <b style="color: #f59e0b; font-family: monospace; margin-left: 4px;">${remainingFiles}</b>
            <span style="color: rgba(255,255,255,0.25); margin: 0 6px;">·</span>
          `;
        } else {
          filesEl.style.display = 'none';
        }
      }
      return;
    }

    const filesHtml = totalFiles > 0 ? `
      <span id="modCheckScanningFilesCount" style="display: inline-flex; align-items: center; gap: 0;">
        <span style="color: var(--text-muted, #94a3b8);">${escapeHtml(t('modcheck.files_checked_label', {}, 'Проверено:'))}</span>
        <b style="color: #38bdf8; font-family: monospace; margin-left: 4px;">${checkedFiles}</b>
        <span style="color: rgba(255,255,255,0.25); margin: 0 6px;">·</span>
        <span style="color: var(--text-muted, #94a3b8);">${escapeHtml(t('modcheck.files_remaining_label', {}, 'Осталось:'))}</span>
        <b style="color: #f59e0b; font-family: monospace; margin-left: 4px;">${remainingFiles}</b>
        <span style="color: rgba(255,255,255,0.25); margin: 0 6px;">·</span>
      </span>
    ` : `
      <span id="modCheckScanningFilesCount" style="display: none; align-items: center; gap: 0;"></span>
    `;

    modCheckerTableWrapper.innerHTML = `
      <div class="modcheck-initial-screen modcheck-scanning-screen" id="modCheckScanningScreenWrap" style="padding: 56px 20px; text-align: center; max-width: 580px; margin: 0 auto; color: var(--text-dim);">
        <div style="position: relative; width: 72px; height: 72px; margin: 0 auto 20px; display: flex; align-items: center; justify-content: center;">
          <div class="modcheck-scan-radar-pulse" style="position: absolute; inset: 0; border-radius: 50%; border: 2px solid rgba(56, 189, 248, 0.4); animation: modCheckPulse 1.8s infinite ease-out;"></div>
          <div class="modcheck-scan-radar-spin" style="position: absolute; inset: -4px; border-radius: 50%; border: 2px dashed rgba(34, 197, 94, 0.6); animation: modCheckSpin 4s linear infinite;"></div>
          <span style="font-size: 38px; filter: drop-shadow(0 4px 12px rgba(56, 189, 248, 0.5));">🩺</span>
        </div>
        <div style="font-size: 20px; font-weight: 700; color: var(--text-main); margin-bottom: 8px;" id="modCheckScanningTitle" data-i18n="modcheck.scanning_title">
          ${t('modcheck.scanning_title', {}, 'Идет сканирование...')}
        </div>
        <div style="font-size: 14px; font-weight: 600; color: #38bdf8; margin-bottom: 6px;" id="modCheckScanningStage">
          ${escapeHtml(stageLabel || t('modcheck.stage_collecting', {}, 'Сбор файлов...'))}
        </div>
        <div style="font-size: 12px; font-family: monospace; color: var(--text-muted); margin-bottom: 22px; max-width: 520px; margin-left: auto; margin-right: auto; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;" id="modCheckScanningFile">
          ${escapeHtml(currentFile || '')}
        </div>
        <div style="width: 100%; max-width: 440px; margin: 0 auto 10px; background: rgba(255,255,255,0.06); border-radius: 8px; height: 10px; overflow: hidden; border: 1px solid var(--border-glass, rgba(255,255,255,0.12)); box-shadow: inset 0 1px 3px rgba(0,0,0,0.3);">
          <div id="modCheckScanningBarFill" style="height: 100%; width: ${pct}%; background: linear-gradient(90deg, #0ea5e9, #22c55e); border-radius: 8px; transition: width 0.25s ease;"></div>
        </div>
        <div style="display: flex; align-items: center; justify-content: center; gap: 0; font-size: 14px; margin-bottom: 20px;" id="modCheckScanningPctWrap">
          ${filesHtml}
          <span id="modCheckScanningPct" style="font-weight: 700; color: var(--text-main); font-family: monospace;">
            ${pct}%
          </span>
        </div>
        <button type="button" class="btn-secondary" id="btnModCheckHeroCancel" style="padding: 8px 24px; font-size: 13px; font-weight: 600; border-radius: 6px; background: rgba(239, 68, 68, 0.15); border-color: rgba(239, 68, 68, 0.4); color: #f87171; cursor: pointer; display: inline-flex; align-items: center; justify-content: center; gap: 6px; white-space: nowrap; line-height: 1;">
          <svg width="12" height="12" viewBox="0 0 16 16" fill="currentColor" style="display: inline-block; vertical-align: middle; flex-shrink: 0;"><rect x="2.5" y="2.5" width="11" height="11" rx="2"></rect></svg>
          <span data-i18n="modcheck.btn_cancel">${t('modcheck.btn_cancel', {}, 'Остановить')}</span>
        </button>
      </div>
    `;

    const heroCancel = document.getElementById('btnModCheckHeroCancel');
    if (heroCancel) {
      heroCancel.addEventListener('click', () => {
        cancelScan();
      });
    }
  }

  function formatScanDuration(seconds) {
    if (seconds == null || isNaN(seconds) || seconds <= 0) return '';
    const num = Number(seconds);
    if (num < 60) {
      const secVal = (num % 1 !== 0) ? num.toFixed(1) : String(num);
      return t('modcheck.duration_seconds', { sec: secVal }, `${secVal} сек.`);
    }
    const mins = Math.floor(num / 60);
    const remSec = Math.round(num % 60);
    if (remSec === 0) {
      return t('modcheck.duration_minutes_only', { min: mins }, `${mins} мин.`);
    }
    return t('modcheck.duration_minutes_seconds', { min: mins, sec: remSec }, `${mins} мин. ${remSec} сек.`);
  }

  function updateLastScanTime(timeFormatted, timestamp, durationSec) {
    if (!modCheckerModalSubtitle) {
      modCheckerModalSubtitle = document.getElementById('modCheckerModalSubtitle');
    }
    if (!modCheckLastScanTime) {
      modCheckLastScanTime = document.getElementById('modCheckLastScanTime');
    }

    let formatted = timeFormatted;
    let ts = timestamp;

    if (timeFormatted === '' && timestamp === 0) {
      lastScanFormatted = '';
      lastScanTimestamp = 0;
      lastScanDuration = 0;
      formatted = '';
      ts = 0;
    } else {
      if (timeFormatted) lastScanFormatted = timeFormatted;
      if (timestamp) lastScanTimestamp = timestamp;
      if (durationSec != null && !isNaN(durationSec)) {
        lastScanDuration = Number(durationSec);
      }
      formatted = timeFormatted || lastScanFormatted;
      ts = timestamp || lastScanTimestamp;
    }

    const dur = (durationSec != null && !isNaN(durationSec) && durationSec > 0)
      ? Number(durationSec)
      : (lastScanDuration > 0 ? lastScanDuration : 0);

    if (!formatted && ts) {
      try {
        const d = new Date(ts * 1000);
        const day = String(d.getDate()).padStart(2, '0');
        const month = String(d.getMonth() + 1).padStart(2, '0');
        const year = d.getFullYear();
        const hours = String(d.getHours()).padStart(2, '0');
        const minutes = String(d.getMinutes()).padStart(2, '0');
        formatted = `${day}.${month}.${year} ${hours}:${minutes}`;
        lastScanFormatted = formatted;
      } catch (e) {
        formatted = '';
      }
    }

    const prefix = t('modcheck.last_scan_prefix', {}, 'Последнее сканирование:');
    if (modCheckerModalSubtitle) {
      modCheckerModalSubtitle.removeAttribute('data-i18n');
      if (formatted) {
        let durHtml = '';
        const durText = dur > 0 ? formatScanDuration(dur) : '';
        if (durText) {
          durHtml = ` <span class="mod-scan-duration" style="color: var(--text-muted, #94a3b8); font-size: 11.5px; font-weight: normal; margin-left: 4px;">(${escapeHtml(durText)})</span>`;
          modCheckerModalSubtitle.title = t('modcheck.last_checked_title_with_duration', { time: formatted, duration: durText }, `Дата и время последнего сканирования: ${formatted} (затрачено времени: ${durText})`);
        } else {
          modCheckerModalSubtitle.title = t('modcheck.last_checked_title', { time: formatted }, `Дата и время последнего сканирования: ${formatted}`);
        }
        modCheckerModalSubtitle.innerHTML = `<span>${escapeHtml(prefix)}</span> <b style="color: var(--accent-color, #38bdf8); font-family: monospace; font-size: 12px; margin-left: 3px;">${escapeHtml(formatted)}</b>${durHtml}`;
      } else {
        const neverText = t('modcheck.never', {}, 'никогда');
        modCheckerModalSubtitle.innerHTML = `<span>${escapeHtml(prefix)}</span> <span style="color: var(--text-muted, #94a3b8); margin-left: 3px; font-style: italic;">${escapeHtml(neverText)}</span>`;
        modCheckerModalSubtitle.title = '';
      }
    }

    if (modCheckLastScanTime) {
      modCheckLastScanTime.style.display = 'none';
    }
  }

  function updateHeaderSummary(totalFiles, mergePkgs, mergedSubmods) {
    if (!modCheckHeaderSummary) return;
    if (totalFiles != null && totalFiles > 0) lastTotalFiles = totalFiles;
    if (mergePkgs != null) lastMergedPkgs = mergePkgs;
    if (mergedSubmods != null) lastMergedSubmods = mergedSubmods;

    const tf = (totalFiles != null) ? totalFiles : (lastTotalFiles || 0);
    const mp = (mergePkgs != null) ? mergePkgs : (lastMergedPkgs || 0);
    const ms = (mergedSubmods != null) ? mergedSubmods : (lastMergedSubmods || 0);

    modCheckHeaderSummary.innerHTML = `
      <span style="display: inline-flex; align-items: center; gap: 6px;">
        <span>📁</span>
        <span data-i18n="modcheck.header_scanned_label">${escapeHtml(t('modcheck.header_scanned_label', {}, 'Проверено файлов:'))}</span>
        <b style="color: var(--text-main); font-family: monospace;">${tf}</b>
        <span style="color: var(--border-glass, rgba(255,255,255,0.25)); margin: 0 4px;">•</span>
        <span>📦</span>
        <span data-i18n="modcheck.header_merge_label">${escapeHtml(t('modcheck.header_merge_label', {}, 'из них merge паков:'))}</span>
        <b style="color: #38bdf8; font-family: monospace;">${mp}</b>
        <span data-i18n="modcheck.header_merge_and">${escapeHtml(t('modcheck.header_merge_and', {}, 'и'))}</span>
        <b style="color: #38bdf8; font-family: monospace;">${ms}</b>
        <span data-i18n="modcheck.header_submods_label">${escapeHtml(t('modcheck.header_submods_label', {}, 'целых модов в них'))}</span>
      </span>
    `;
    modCheckHeaderSummary.style.display = 'inline-flex';
  }

  async function startScan() {
    conflictsWarningConfirmed = false;
    scriptsWarningConfirmed = false;
    hasLoadedResults = false;
    deletedModKeys.clear();
    deletedModPaths.clear();
    if (btnModCheckStart) btnModCheckStart.disabled = true;
    renderScanningScreen(t('modcheck.stage_collecting', {}, 'Сбор файлов...'), '', 0, 0, 0, 0);
    if (modCheckProgressWrap) modCheckProgressWrap.style.display = 'flex';
    if (btnModCheckStart) btnModCheckStart.style.display = 'none';
    if (btnModCheckCancel) btnModCheckCancel.style.display = 'inline-flex';

    try {
      const res = await fetch('/api/mods/checker/start', { method: 'POST' });
      const data = await res.json();
      if (!data.success) {
        if (window.showToast) window.showToast(data.error || 'Ошибка запуска проверки', 'error');
        if (!hasPastScan) renderInitialScreen();
        return;
      }
      startPolling();
    } catch (e) {
      console.error('[ModChecker] Start scan error:', e);
      if (window.showToast) window.showToast('Ошибка подключения к серверу', 'error');
      if (!hasPastScan) renderInitialScreen();
    } finally {
      if (btnModCheckStart) btnModCheckStart.disabled = false;
    }
  }

  async function cancelScan() {
    try {
      await fetch('/api/mods/checker/cancel', { method: 'POST' });
      if (window.showToast) window.showToast(t('modcheck.btn_cancel', {}, 'Остановлено'), 'info');
    } catch (e) {
      console.error('[ModChecker] Cancel scan error:', e);
    }
  }

  function startPolling() {
    if (pollInterval) clearInterval(pollInterval);
    pollInterval = setInterval(async () => {
      try {
        const res = await fetch('/api/mods/checker/status');
        if (!res.ok) return;
        const data = await res.json();
        updateUIWithStatus(data);

        if (!data.running) {
          clearInterval(pollInterval);
          pollInterval = null;
          loadResults();
        }
      } catch (e) {
        console.error('[ModChecker] Polling error:', e);
      }
    }, 450);
  }

  function updateUIWithStatus(data) {
    const isRunning = Boolean(data.running);
    const hasPast = Boolean(data.has_past_scan || data.last_scanned || data.status === 'finished' || (data.stats && data.stats.total_scanned > 0) || (data.total_files && data.total_files > 0));
    if (hasPast) hasPastScan = true;

    if (data.total_files != null && data.total_files > 0) {
      lastTotalFiles = data.total_files;
    } else if (data.stats && data.stats.total_scanned != null && data.stats.total_scanned > 0) {
      lastTotalFiles = data.stats.total_scanned;
    }
    if (data.merged_packages_count != null) lastMergedPkgs = data.merged_packages_count;
    if (data.merged_submods_count != null) lastMergedSubmods = data.merged_submods_count;
    if (data.last_scanned_formatted) lastScanFormatted = data.last_scanned_formatted;
    if (data.last_scanned) lastScanTimestamp = data.last_scanned;
    if (!isRunning) {
      if (data.elapsed_time != null && Number(data.elapsed_time) > 0) {
        lastScanDuration = Number(data.elapsed_time);
      } else if (data.stats && data.stats.elapsed_time != null && Number(data.stats.elapsed_time) > 0) {
        lastScanDuration = Number(data.stats.elapsed_time);
      }
    }

    if (btnModCheckStart) btnModCheckStart.style.display = isRunning ? 'none' : 'inline-flex';
    if (btnModCheckCancel) btnModCheckCancel.style.display = isRunning ? 'inline-flex' : 'none';
    if (modCheckProgressWrap) modCheckProgressWrap.style.display = isRunning ? 'flex' : 'none';

    // Always update header summary with latest known metrics
    const tf = (data.total_files != null && data.total_files > 0)
      ? data.total_files
      : (data.scanned_files || lastTotalFiles || 0);
    const mp = (data.merged_packages_count != null)
      ? data.merged_packages_count
      : (data.stats && data.stats.merged_packages_count != null ? data.stats.merged_packages_count : lastMergedPkgs);
    const ms = (data.merged_submods_count != null)
      ? data.merged_submods_count
      : (data.stats && data.stats.merged_submods_checked != null ? data.stats.merged_submods_checked : lastMergedSubmods);
    updateHeaderSummary(tf, mp, ms);

    if (isRunning) {
      if (modCheckLastScanTime) modCheckLastScanTime.style.display = 'none';
      const pct = data.percent || 0;
      if (modCheckProgressFill) modCheckProgressFill.style.width = `${pct}%`;
      if (modCheckProgressPercent) modCheckProgressPercent.textContent = `${pct}%`;

      const totalFiles = (data.total_files != null && data.total_files > 0)
        ? data.total_files
        : (lastTotalFiles || 0);

      let checkedFiles = data.checked_files != null
        ? data.checked_files
        : (data.scanned_files != null ? data.scanned_files : 0);
      let remainingFiles = data.remaining_files != null
        ? data.remaining_files
        : Math.max(0, totalFiles - checkedFiles);

      if (totalFiles > 0 && data.checked_files == null) {
        checkedFiles = Math.min(totalFiles, Math.max(0, Math.round((pct / 100) * totalFiles)));
        remainingFiles = Math.max(0, totalFiles - checkedFiles);
      }

      if (modCheckProgressFilesCount) {
        if (totalFiles > 0) {
          modCheckProgressFilesCount.style.display = 'inline-flex';
          modCheckProgressFilesCount.innerHTML = `
            <span style="color: var(--text-muted, #94a3b8);">${escapeHtml(t('modcheck.files_checked_label', {}, 'Проверено:'))}</span>
            <b style="color: #38bdf8; font-family: monospace; margin-left: 3px;">${checkedFiles}</b>
            <span style="color: rgba(255,255,255,0.2); margin: 0 5px;">·</span>
            <span style="color: var(--text-muted, #94a3b8);">${escapeHtml(t('modcheck.files_remaining_label', {}, 'Осталось:'))}</span>
            <b style="color: #f59e0b; font-family: monospace; margin-left: 3px;">${remainingFiles}</b>
          `;
        } else {
          modCheckProgressFilesCount.style.display = 'none';
        }
      }

      let stageLabel = t('modcheck.stage_collecting', {}, 'Сбор файлов...');
      if (data.current_stage === 'analyzing_files') stageLabel = t('modcheck.stage_analyzing', {}, 'Анализ структуры, скриптов и мусора...');
      else if (data.current_stage === 'detecting_duplicates') stageLabel = t('modcheck.stage_duplicates', {}, 'Поиск дубликатов по хешам...');
      else if (data.current_stage === 'inspecting_packages') stageLabel = t('modcheck.stage_packages', {}, 'Кэширование и разбор пакетов...');
      else if (data.current_stage === 'checking_meshes_and_textures') stageLabel = t('modcheck.stage_meshes', {}, 'Проверка мешей и текстур...');

      if (modCheckProgressStage) modCheckProgressStage.textContent = stageLabel;
      if (modCheckProgressFile) modCheckProgressFile.textContent = data.current_file || '';

      renderScanningScreen(stageLabel, data.current_file || '', pct, checkedFiles, remainingFiles, totalFiles);
    } else {
      if (modCheckProgressFilesCount) modCheckProgressFilesCount.style.display = 'none';
      if (hasPast || (hasPastScan && (lastScanTimestamp > 0 || lastScanFormatted))) {
        if (btnModCheckStart) {
          btnModCheckStart.innerHTML = '<span>🔄</span> <span data-i18n="modcheck.btn_rescan">' + t('modcheck.btn_rescan', {}, 'Пересканировать') + '</span>';
        }
        updateLastScanTime(data.last_scanned_formatted || lastScanFormatted, data.last_scanned || lastScanTimestamp, lastScanDuration);
        writeStoredScanSummary({
          lastScanTimestamp: lastScanTimestamp,
          lastScanFormatted: lastScanFormatted,
          lastScanDuration: lastScanDuration,
          totalFiles: lastTotalFiles,
          mergedPackagesCount: lastMergedPkgs,
          mergedSubmodsCount: lastMergedSubmods,
          stats: lastStats
        });
      } else {
        if (btnModCheckStart) {
          btnModCheckStart.innerHTML = '<span>▶</span> <span data-i18n="modcheck.btn_start">' + t('modcheck.btn_start', {}, 'Начать проверку') + '</span>';
        }
        updateLastScanTime('', 0);
      }
    }

    const stats = data.stats || {};
    if (mp != null) stats.merged_packages_count = mp;
    if (ms != null) stats.merged_submods_checked = ms;
    lastStats = stats;
    lastTotalFiles = data.total_files || lastTotalFiles || 0;
    updateHeroStats(lastTotalFiles, stats);
  }

  function updateHeroStats(totalFiles, stats) {
    if (statModCheckTotalIssues) statModCheckTotalIssues.textContent = stats.total_issues || 0;
    if (statModCheckDuplicates) statModCheckDuplicates.textContent = stats.duplicates_count || 0;
    if (statModCheckConflicts) statModCheckConflicts.textContent = stats.conflicts_count || 0;
    if (statModCheckMissingMesh) statModCheckMissingMesh.textContent = stats.missing_mesh_count || 0;
    if (statModCheckMissingTex) statModCheckMissingTex.textContent = stats.missing_tex_count || 0;
    if (statModCheckCorrupt) statModCheckCorrupt.textContent = stats.corrupt_count || 0;
    if (statModCheckScripts) statModCheckScripts.textContent = stats.script_issue_count || 0;
    if (statModCheckGarbage) statModCheckGarbage.textContent = stats.garbage_count || 0;

    if (tabBadgeAll) tabBadgeAll.textContent = stats.total_issues || 0;
    if (tabBadgeDup) tabBadgeDup.textContent = stats.duplicates_count || 0;
    if (tabBadgeConflict) tabBadgeConflict.textContent = stats.conflicts_count || 0;
    if (tabBadgeMesh) tabBadgeMesh.textContent = stats.missing_mesh_count || 0;
    if (tabBadgeTex) tabBadgeTex.textContent = stats.missing_tex_count || 0;
    if (tabBadgeCorrupt) tabBadgeCorrupt.textContent = stats.corrupt_count || 0;
    if (tabBadgeScript) tabBadgeScript.textContent = stats.script_issue_count || 0;
    if (tabBadgeGarbage) tabBadgeGarbage.textContent = stats.garbage_count || 0;
    if (tabBadgeIgnored) tabBadgeIgnored.textContent = whitelistedModKeys.size;

    if (hasPastScan) {
      const mp = (stats && stats.merged_packages_count != null) ? stats.merged_packages_count : lastMergedPkgs;
      const ms = (stats && stats.merged_submods_checked != null) ? stats.merged_submods_checked : lastMergedSubmods;
      updateHeaderSummary(totalFiles, mp, ms);
    }
  }

  function isItemCas(item, clusterKeysSet) {
    if (!item) return false;
    if (clusterKeysSet && clusterKeysSet.has) {
      const modKey = (item.is_merged && item.submod_name) ? `${item.file_path}:::${item.submod_name}` : item.file_path;
      if (clusterKeysSet.has(modKey)) return true;
    }
    if (item.is_cas === true || item.mod_type === 'cas') return true;
    if (item.dup_target_is_cas === true || item.dup_target_mod_type === 'cas') return true;
    const rt = (item.resource_type || '').toUpperCase();
    const tit = (item.title || '').toUpperCase();
    const det = (item.details || '').toUpperCase();
    if (rt.includes('CAS') || tit.includes('CAS') || det.includes('CAS') || rt.includes('0X034AEECB')) return true;
    if (window.currentPackages && item.file_path && window.currentPackages[item.file_path]) {
      const pkg = window.currentPackages[item.file_path];
      if (pkg.category === 'CAS' || pkg.type === 'CAS' || pkg.cas_count > 0) return true;
    }
    return false;
  }

  function isItemBuildBuy(item, clusterKeysSet) {
    if (!item) return false;
    if (clusterKeysSet && clusterKeysSet.has) {
      const modKey = (item.is_merged && item.submod_name) ? `${item.file_path}:::${item.submod_name}` : item.file_path;
      if (clusterKeysSet.has(modKey)) return true;
    }
    if (item.is_buildbuy === true || item.mod_type === 'buildbuy') return true;
    if (item.dup_target_is_buildbuy === true || item.dup_target_mod_type === 'buildbuy') return true;
    const rt = (item.resource_type || '').toUpperCase();
    const tit = (item.title || '').toUpperCase();
    const det = (item.details || '').toUpperCase();
    if (rt.includes('OBJD') || rt.includes('COBJ') || tit.includes('OBJD') || tit.includes('BUILD') || tit.includes('OBJECT') || det.includes('OBJD')) return true;
    if (window.currentPackages && item.file_path && window.currentPackages[item.file_path]) {
      const pkg = window.currentPackages[item.file_path];
      if (pkg.category === 'BuildBuy' || pkg.category === 'Build/Buy' || pkg.type === 'BuildBuy' || pkg.objd_count > 0) return true;
    }
    return false;
  }

  function getDuplicateClusters(issues) {
    const src = issues || [];
    const keyToItems = new Map();
    for (let idx = 0; idx < src.length; idx++) {
      const item = src[idx];
      if (item.type !== 'duplicate' || item.is_collision) continue;
      const modKey = (item.is_merged && item.submod_name)
        ? `${item.file_path}:::${item.submod_name}`
        : item.file_path;
      let bucket = keyToItems.get(modKey);
      if (!bucket) {
        bucket = [];
        keyToItems.set(modKey, bucket);
      }
      bucket.push(item);
    }
    if (keyToItems.size === 0) return [];

    const modKeys = Array.from(keyToItems.keys());
    const keySet = new Set(modKeys);
    const subKeysByFile = new Map();
    for (let i = 0; i < modKeys.length; i++) {
      const mk = modKeys[i];
      const sep = mk.indexOf(':::');
      if (sep > 0) {
        const f = mk.slice(0, sep);
        const sub = mk.slice(sep + 3);
        const normSub = sub.toLowerCase().replace(/\.package(off)?$/, '').replace(/[\s_\-]+/g, '');
        let arr = subKeysByFile.get(f);
        if (!arr) {
          arr = [];
          subKeysByFile.set(f, arr);
        }
        arr.push({ key: mk, sub, normSub });
      }
    }

    const adj = new Map();
    function addEdge(k1, k2) {
      if (!k1 || !k2 || k1 === k2) return;
      if (!keySet.has(k1) || !keySet.has(k2)) return;
      let s1 = adj.get(k1);
      if (!s1) { s1 = new Set(); adj.set(k1, s1); }
      let s2 = adj.get(k2);
      if (!s2) { s2 = new Set(); adj.set(k2, s2); }
      s1.add(k2);
      s2.add(k1);
    }

    // Connect by dup_group_id (O(K) chain instead of O(K^2))
    const dupIdMap = new Map();
    keyToItems.forEach((items, modKey) => {
      for (let i = 0; i < items.length; i++) {
        const gid = items[i].dup_group_id;
        if (gid) {
          let arr = dupIdMap.get(gid);
          if (!arr) { arr = []; dupIdMap.set(gid, arr); }
          arr.push(modKey);
        }
      }
    });

    dupIdMap.forEach(keys => {
      for (let i = 1; i < keys.length; i++) {
        addEdge(keys[0], keys[i]);
      }
    });

    // Connect by direct partner references using O(1) file-level index
    keyToItems.forEach((items, modKey) => {
      for (let i = 0; i < items.length; i++) {
        const item = items[i];
        const tgt = item.dup_target_file;
        if (!tgt) continue;
        if (item.dup_target_is_merged && item.dup_target_submod) {
          const tKey = `${tgt}:::${item.dup_target_submod}`;
          if (keySet.has(tKey)) addEdge(modKey, tKey);
        } else if (!item.dup_target_is_merged) {
          if (keySet.has(tgt)) addEdge(modKey, tgt);
        } else {
          if (keySet.has(tgt)) addEdge(modKey, tgt);
          const subCandidates = subKeysByFile.get(tgt);
          if (subCandidates && subCandidates.length > 0) {
            const baseName = (item.submod_name || item.file_name || '').toLowerCase().replace(/\.package(off)?$/, '').replace(/[\s_\-]+/g, '');
            for (let j = 0; j < subCandidates.length; j++) {
              const cand = subCandidates[j];
              if (cand.normSub === baseName || (item.dup_target_submod && cand.sub === item.dup_target_submod)) {
                addEdge(modKey, cand.key);
              }
            }
          }
        }
      }
    });

    const visited = new Set();
    const clusters = [];

    for (let idx = 0; idx < modKeys.length; idx++) {
      const k = modKeys[idx];
      if (visited.has(k)) continue;
      const component = [];
      const queue = [k];
      let qHead = 0;
      visited.add(k);

      while (qHead < queue.length) {
        const curr = queue[qHead++];
        component.push(curr);
        const neighbors = adj.get(curr);
        if (neighbors) {
          neighbors.forEach(n => {
            if (!visited.has(n)) {
              visited.add(n);
              queue.push(n);
            }
          });
        }
      }

      if (component.length > 1) {
        let isCas = false;
        let isBuildBuy = false;
        let isMerged = false;
        let isStandalone = false;
        for (let ci = 0; ci < component.length; ci++) {
          const compKey = component[ci];
          if (compKey.includes(':::')) isMerged = true;
          else isStandalone = true;
          const items = keyToItems.get(compKey) || [];
          for (let ii = 0; ii < items.length; ii++) {
            const it = items[ii];
            if (!isCas && isItemCas(it)) isCas = true;
            if (!isBuildBuy && isItemBuildBuy(it)) isBuildBuy = true;
            if (isCas && isBuildBuy) break;
          }
        }

        clusters.push({
          keys: component,
          isMerged,
          isStandalone,
          isCas,
          isBuildBuy,
        });
      }
    }

    return clusters;
  }

  function getCachedActiveDuplicateClusters() {
    const cacheKey = `${issuesDataVersion}|${whitelistVersion}`;
    if (cachedDupClustersState.key === cacheKey && Array.isArray(cachedDupClustersState.clusters)) {
      return cachedDupClustersState.clusters;
    }
    const activeDupIssues = (currentIssues || []).filter(item => {
      if (item.type !== 'duplicate' || item.is_collision) return false;
      const modKey = (item.is_merged && item.submod_name)
        ? `${item.file_path}:::${item.submod_name}`
        : item.file_path;
      return !whitelistedModKeys.has(modKey);
    });
    const clusters = getDuplicateClusters(activeDupIssues);
    cachedDupClustersState = { key: cacheKey, clusters };
    return clusters;
  }

  function recalculateStatsFromIssues(backendStats) {
    const conflictModKeys = new Set();
    const meshModKeys = new Set();
    const texModKeys = new Set();
    const corruptModKeys = new Set();
    const scriptModKeys = new Set();
    const garbageModKeys = new Set();

    currentIssues.forEach(item => {
      const modKey = (item.is_merged && item.submod_name)
        ? `${item.file_path}:::${item.submod_name}`
        : item.file_path;

      if (whitelistedModKeys.has(modKey)) {
        return;
      }

      if (item.is_collision) conflictModKeys.add(modKey);
      else if (item.type === 'missing_mesh') meshModKeys.add(modKey);
      else if (item.type === 'missing_texture') texModKeys.add(modKey);
      else if (item.type === 'corrupt') corruptModKeys.add(modKey);
      else if (item.type === 'garbage' || item.type === 'non_ts4' || item.resource_type === 'Non-TS4') {
        if (isGarbageItemVisible(item)) {
          garbageModKeys.add(modKey);
        }
      }
      else if (item.type === 'script_issue') scriptModKeys.add(modKey);
    });

    const dupClusters = getCachedActiveDuplicateClusters();
    const dupCount = dupClusters.length;

    // Distinct problem entities for total_issues (counting 1 for each duplicate group/cluster)
    const problemEntities = new Set([
      ...conflictModKeys,
      ...meshModKeys,
      ...texModKeys,
      ...corruptModKeys,
      ...garbageModKeys,
      ...scriptModKeys
    ]);
    dupClusters.forEach((c, idx) => {
      problemEntities.add(`dup_cluster_${idx}_${c.keys[0]}`);
    });

    const mp = (backendStats && backendStats.merged_packages_count != null)
      ? backendStats.merged_packages_count
      : lastMergedPkgs;
    const ms = (backendStats && backendStats.merged_submods_checked != null)
      ? backendStats.merged_submods_checked
      : (backendStats && backendStats.merged_submods_count != null ? backendStats.merged_submods_count : lastMergedSubmods);

    const stats = {
      total_issues: problemEntities.size,
      duplicates_count: dupCount,
      conflicts_count: conflictModKeys.size,
      missing_mesh_count: meshModKeys.size,
      missing_tex_count: texModKeys.size,
      corrupt_count: corruptModKeys.size,
      non_ts4_count: 0,
      script_issue_count: scriptModKeys.size,
      garbage_count: garbageModKeys.size,
      merged_packages_count: mp,
      merged_submods_checked: ms,
    };

    lastStats = stats;
    updateHeroStats(lastTotalFiles, stats);
  }

  function isMergePackFile(filePath) {
    if (!filePath) return false;
    const lower = filePath.toLowerCase();
    if (lower.includes('.merge.package')) return true;
    return mergedPackPathsSet.has(normPath(filePath));
  }

  function ensureReciprocalDuplicateIssues(issues) {
    if (!Array.isArray(issues) || issues.length === 0) return issues;

    // Filter out issues that belong to deleted files or submods
    const validIssues = issues.filter(iss => {
      const np = normPath(iss.file_path);
      if (deletedModPaths.has(np)) {
        if (!iss.is_merged) return false;
        if (iss.submod_name && deletedModKeys.has(`${np}:::${iss.submod_name.toLowerCase().trim()}`)) return false;
      }
      const k = (iss.is_merged && iss.submod_name)
        ? `${np}:::${iss.submod_name.toLowerCase().trim()}`
        : np;
      if (deletedModKeys.has(k)) return false;
      return true;
    });

    const existingKeys = new Set();
    const mergedPathsSet = new Set();
    validIssues.forEach(iss => {
      const np = normPath(iss.file_path);
      const k = (iss.is_merged && iss.submod_name)
        ? `${np}:::${iss.submod_name.toLowerCase().trim()}`
        : np;
      existingKeys.add(k);
      if (np && (iss.is_merged || iss.submod_name)) {
        mergedPathsSet.add(np);
      }
    });

    const newIssues = [];

    validIssues.forEach(iss => {
      if (iss.type === 'duplicate' && iss.dup_target_file) {
        const targetPathNorm = normPath(iss.dup_target_file);
        // Do NOT create reciprocal issues if target file/path was deleted
        if (deletedModPaths.has(targetPathNorm)) return;

        const targetIsMerged = Boolean(
          iss.dup_target_is_merged ||
          iss.dup_target_submod ||
          (targetPathNorm && mergedPathsSet.has(targetPathNorm)) ||
          isMergePackFile(iss.dup_target_file)
        );
        const targetSubmod = iss.dup_target_submod || (targetIsMerged ? iss.submod_name : null);

        // Case 1: iss is inside a merge-pack, and dup_target_file is a standalone file
        if (iss.is_merged && iss.submod_name && !targetIsMerged && !existingKeys.has(targetPathNorm) && !deletedModKeys.has(targetPathNorm)) {
          const targetName = iss.dup_target_file.split(/[\\/]/).pop();
          existingKeys.add(targetPathNorm);
          newIssues.push({
            type: 'duplicate',
            severity: 'warning',
            file_path: iss.dup_target_file,
            file_name: targetName,
            file_size: 0,
            file_size_formatted: '',
            is_merged: false,
            submod_name: null,
            title: t('modcheck.dup_standalone_title', {}, 'Файл дублируется внутри Merge-пака'),
            details: t('modcheck.dup_standalone_details', { submod: iss.submod_name, pack: iss.file_name || iss.file_path.split(/[\\/]/).pop() },
              `Этот файл уже упакован как подмод «${iss.submod_name}» в пак: ${iss.file_path}`
            ),
            resource_type: 'Package',
            dup_group_id: iss.dup_group_id || `dup_sub_${iss.submod_name}`,
            dup_target_file: iss.file_path,
            dup_target_name: `${iss.submod_name} (${t('modcheck.delete_modal_in_pack', { file: iss.file_name || iss.file_path.split(/[\\/]/).pop() }, `внутри «${iss.file_name || iss.file_path.split(/[\\/]/).pop()}»`)})`,
            dup_target_is_merged: true,
            dup_target_submod: iss.submod_name,
            can_delete_file: true,
            can_disable_file: true,
          });
        }
        // Case 2: iss is a standalone file, and dup_target_file is a merge-pack with dup_target_submod
        else if (!iss.is_merged && targetIsMerged) {
          const submodName = targetSubmod || iss.dup_target_name;
          if (submodName) {
            const subNorm = submodName.toLowerCase().trim();
            const subKey = `${targetPathNorm}:::${subNorm}`;
            if (!existingKeys.has(subKey) && !deletedModKeys.has(subKey)) {
              existingKeys.add(subKey);
              const packName = iss.dup_target_file.split(/[\\/]/).pop();
              newIssues.push({
                type: 'duplicate',
                severity: 'warning',
                file_path: iss.dup_target_file,
                file_name: packName,
                file_size: 0,
                file_size_formatted: '',
                is_merged: true,
                submod_name: submodName,
                merge_parent_path: iss.dup_target_file,
                title: t('modcheck.dup_submod_title', {}, 'Подмод из пака дублирует отдельный файл'),
                details: t('modcheck.dup_submod_details', { submod: submodName, standalone: iss.file_path },
                  `Подмод «${submodName}» из этого пака уже установлен как отдельный файл: ${iss.file_path}`
                ),
                resource_type: 'Merged Submod',
                dup_group_id: iss.dup_group_id || `dup_sub_${subNorm}`,
                dup_target_file: iss.file_path,
                dup_target_name: iss.file_name || iss.file_path.split(/[\\/]/).pop(),
                dup_target_is_merged: false,
                dup_target_submod: null,
                can_delete_submod: true,
              });
            }
          }
        }
        // Case 3: iss is inside a merge-pack, and dup_target_file is another merge-pack (inter-merge duplicate)
        else if (iss.is_merged && iss.submod_name && targetIsMerged) {
          const submodName = targetSubmod || iss.submod_name;
          if (submodName) {
            const subNorm = submodName.toLowerCase().trim();
            const subKey = `${targetPathNorm}:::${subNorm}`;
            if (!existingKeys.has(subKey) && !deletedModKeys.has(subKey)) {
              existingKeys.add(subKey);
              const packName = iss.dup_target_file.split(/[\\/]/).pop();
              newIssues.push({
                type: 'duplicate',
                severity: 'warning',
                file_path: iss.dup_target_file,
                file_name: packName,
                file_size: 0,
                file_size_formatted: '',
                is_merged: true,
                submod_name: submodName,
                merge_parent_path: iss.dup_target_file,
                title: t('modcheck.dup_inter_merge_title', {}, 'Подмод дублируется в другом Merge-паке'),
                details: t('modcheck.dup_inter_merge_details', { submod: submodName, pack: iss.file_name || iss.file_path.split(/[\\/]/).pop() },
                  `Подмод «${submodName}» уже включен в другой объединенный пак: ${iss.file_path}`
                ),
                resource_type: 'Merged Submod',
                dup_group_id: iss.dup_group_id || `dup_sub_${subNorm}`,
                dup_target_file: iss.file_path,
                dup_target_name: `${iss.submod_name} (${t('modcheck.delete_modal_in_pack', { file: iss.file_name || iss.file_path.split(/[\\/]/).pop() }, `внутри «${iss.file_name || iss.file_path.split(/[\\/]/).pop()}»`)})`,
                dup_target_is_merged: true,
                dup_target_submod: iss.submod_name,
                can_delete_submod: true,
              });
            }
          }
        }
      }
    });

    if (newIssues.length > 0) {
      return validIssues.concat(newIssues);
    }
    return validIssues;
  }

  async function loadResults() {
    if (isLoadingResults) return;
    isLoadingResults = true;
    const showLoadingBar = Boolean(
      (hasPastScan && (!currentIssues || currentIssues.length === 0)) ||
      document.getElementById('modCheckLoadingScreenWrap')
    );
    if (showLoadingBar) {
      renderLoadingScreen(null, 8, t('modcheck.loading_stage_fetch', {}, 'Запрос данных из базы...'));
      startLoadingProgressCreep(42);
    }
    try {
      const res = await fetch('/api/mods/checker/results');
      stopLoadingProgressTimer();
      if (!res.ok) {
        isLoadingResults = false;
        hasLoadedResults = true;
        if (!hasPastScan) renderInitialScreen();
        else renderTable();
        return;
      }

      let data;
      if (showLoadingBar && res.body && typeof res.body.getReader === 'function' && typeof TextDecoder === 'function') {
        const contentLen = parseInt((res.headers && res.headers.get && res.headers.get('Content-Length')) || '0', 10) || 0;
        const reader = res.body.getReader();
        const chunks = [];
        let received = 0;
        updateLoadingScreenProgress(Math.max(loadingProgressValue, 45));
        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          if (value && value.byteLength) {
            chunks.push(value);
            received += value.byteLength;
            const loadedMb = (received / (1024 * 1024)).toFixed(1);
            if (contentLen > 0) {
              const totalMb = Math.max(0.1, contentLen / (1024 * 1024)).toFixed(1);
              const pct = 45 + Math.round((Math.min(1, received / contentLen)) * 29);
              updateLoadingScreenProgress(
                pct,
                t('modcheck.loading_stage_download_total', { loaded: loadedMb, total: totalMb }, `Загрузка данных (${loadedMb} / ${totalMb} МБ)...`)
              );
            } else {
              const pseudoPct = Math.min(72, 45 + Math.round(received / (512 * 1024)));
              updateLoadingScreenProgress(
                pseudoPct,
                t('modcheck.loading_stage_download', { loaded: loadedMb }, `Загрузка данных (${loadedMb} МБ)...`)
              );
            }
          }
        }
        const merged = new Uint8Array(received);
        let offset = 0;
        for (let ci = 0; ci < chunks.length; ci++) {
          merged.set(chunks[ci], offset);
          offset += chunks[ci].byteLength;
        }
        data = JSON.parse(new TextDecoder('utf-8').decode(merged));
      } else {
        data = await res.json();
      }

      const rawCount = Array.isArray(data && data.issues) ? data.issues.length : 0;
      if (showLoadingBar && document.getElementById('modCheckLoadingScreenWrap')) {
        updateLoadingScreenProgress(
          78,
          t('modcheck.loading_stage_parse', { count: rawCount }, `Обработка проблем (${rawCount})...`)
        );
        await new Promise(r => setTimeout(r, 0));
      }

      hasPastScan = Boolean(data.has_past_scan || data.last_scanned || data.status === 'finished' || (data.issues && data.issues.length > 0) || (data.total_files && data.total_files > 0));
      if (data.total_files != null && data.total_files > 0) {
        lastTotalFiles = data.total_files;
      } else if (data.stats && data.stats.total_scanned != null && data.stats.total_scanned > 0) {
        lastTotalFiles = data.stats.total_scanned;
      }
      if (data.merged_packages_count != null) lastMergedPkgs = data.merged_packages_count;
      if (data.merged_submods_count != null) lastMergedSubmods = data.merged_submods_count;
      if (data.last_scanned_formatted) lastScanFormatted = data.last_scanned_formatted;
      if (data.last_scanned) lastScanTimestamp = data.last_scanned;
      if (data.stats) {
        lastStats = Object.assign({}, data.stats);
        if (data.merged_packages_count != null) lastStats.merged_packages_count = data.merged_packages_count;
        if (data.merged_submods_count != null) lastStats.merged_submods_checked = data.merged_submods_count;
      }
      if (data.elapsed_time != null && Number(data.elapsed_time) > 0) {
        lastScanDuration = Number(data.elapsed_time);
      } else if (data.stats && data.stats.elapsed_time != null && Number(data.stats.elapsed_time) > 0) {
        lastScanDuration = Number(data.stats.elapsed_time);
      }
      const rawIssues = (data.issues || []).filter(iss => {
        const np = normPath(iss.file_path);
        if (deletedModPaths.has(np)) {
          if (!iss.is_merged) return false;
          if (iss.submod_name && deletedModKeys.has(`${np}:::${iss.submod_name.toLowerCase().trim()}`)) return false;
        }
        const k = (iss.is_merged && iss.submod_name)
          ? `${np}:::${iss.submod_name.toLowerCase().trim()}`
          : np;
        if (deletedModKeys.has(k)) return false;
        return true;
      });
      currentIssues = ensureReciprocalDuplicateIssues(rawIssues);
      rebuildIssueIndexes();
      invalidateModCheckTableCache();
      allModeLimit = ALL_MODE_STEP;
      selectedModKeys.clear();
      updateBatchDeleteButton();
      hasLoadedResults = true;
      isLoadingResults = false;

      if (showLoadingBar && document.getElementById('modCheckLoadingScreenWrap')) {
        updateLoadingScreenProgress(
          92,
          t('modcheck.loading_stage_grouping', {}, 'Подготовка и группировка списка...')
        );
        await new Promise(r => setTimeout(r, 0));
      }

      if (hasPastScan && (lastScanTimestamp > 0 || lastScanFormatted)) {
        if (btnModCheckStart) {
          btnModCheckStart.innerHTML = '<span>🔄</span> <span data-i18n="modcheck.btn_rescan">' + t('modcheck.btn_rescan', {}, 'Пересканировать') + '</span>';
        }
        updateLastScanTime(lastScanFormatted, lastScanTimestamp, lastScanDuration);
        updateHeaderSummary(lastTotalFiles, lastMergedPkgs, lastMergedSubmods);
        writeStoredScanSummary({
          lastScanTimestamp: lastScanTimestamp,
          lastScanFormatted: lastScanFormatted,
          lastScanDuration: lastScanDuration,
          totalFiles: lastTotalFiles,
          mergedPackagesCount: lastMergedPkgs,
          mergedSubmodsCount: lastMergedSubmods,
          stats: lastStats
        });
      } else {
        updateLastScanTime('', 0);
      }

      if (hasPastScan) {
        const backendStatsWithMerge = Object.assign({}, data.stats || {}, {
          merged_packages_count: (data.merged_packages_count != null) ? data.merged_packages_count : lastMergedPkgs,
          merged_submods_checked: (data.merged_submods_count != null) ? data.merged_submods_count : lastMergedSubmods,
        });
        recalculateStatsFromIssues(backendStatsWithMerge);
        currentPage = 1;
        updateSubToolbar();
        updateLoadingScreenProgress(100);
        renderTable();
      } else {
        renderInitialScreen();
      }
    } catch (e) {
      console.error('[ModChecker] Error loading results:', e);
      stopLoadingProgressTimer();
      isLoadingResults = false;
      hasLoadedResults = true;
      if (!currentIssues || currentIssues.length === 0) {
        if (!hasPastScan) renderInitialScreen();
        else renderTable();
      }
    } finally {
      stopLoadingProgressTimer();
      isLoadingResults = false;
    }
  }

  // =========================================================================
  // Sub-filter Toolbar (Point 5: Duplicates & ID Conflicts subcategories)
  // =========================================================================

  function updateSubToolbar() {
    if (!modCheckSubToolbar) {
      modCheckSubToolbar = document.getElementById('modCheckSubToolbar');
      modCheckSubFilterIcon = document.getElementById('modCheckSubFilterIcon');
      modCheckSubFilterTitle = document.getElementById('modCheckSubFilterTitle');
      modCheckSubFilterChips = document.getElementById('modCheckSubFilterChips');
      modCheckSubToolbarActions = document.getElementById('modCheckSubToolbarActions');
      btnModCheckAutoDeleteDuplicates = document.getElementById('btnModCheckAutoDeleteDuplicates');
      modCheckAutoDedupBadge = document.getElementById('modCheckAutoDedupBadge');
    }
    if (!modCheckSubToolbar || !modCheckSubFilterChips) return;

    if (pollInterval) {
      modCheckSubToolbar.style.display = 'none';
      if (modCheckSubToolbarActions) modCheckSubToolbarActions.style.display = 'none';
      return;
    }

    if (!currentIssues || currentIssues.length === 0) {
      if (isLoadingResults || (hasPastScan && !hasLoadedResults)) {
        modCheckSubToolbar.style.display = 'none';
        if (modCheckSubToolbarActions) modCheckSubToolbarActions.style.display = 'none';
        return;
      }
    }

    if (activeTab !== 'duplicate' && activeTab !== 'conflict' && activeTab !== 'garbage') {
      modCheckSubToolbar.style.display = 'none';
      if (modCheckSubToolbarActions) modCheckSubToolbarActions.style.display = 'none';
      return;
    }

    if (activeTab === 'conflict' && !conflictsWarningConfirmed) {
      modCheckSubToolbar.style.display = 'none';
      if (modCheckSubToolbarActions) modCheckSubToolbarActions.style.display = 'none';
      return;
    }

    modCheckSubToolbar.style.display = 'flex';
    if (modCheckSubToolbarActions) {
      if (activeTab === 'duplicate') {
        modCheckSubToolbarActions.style.display = 'flex';
        updateAutoDedupToolbarButton();
      } else {
        modCheckSubToolbarActions.style.display = 'none';
      }
    }

    if (activeTab === 'duplicate') {
      if (modCheckSubFilterIcon) modCheckSubFilterIcon.textContent = '🟠';
      if (modCheckSubFilterTitle) modCheckSubFilterTitle.textContent = t('modcheck.subfilter_label_dup', {}, 'Подфильтр дубликатов:');

      const allClusters = getCachedActiveDuplicateClusters();

      // Base clusters for type chips: filtered by duplicateSubFilter
      const typeBaseClusters = (duplicateSubFilter === 'standalone')
        ? allClusters.filter(c => c.isStandalone)
        : (duplicateSubFilter === 'merged' ? allClusters.filter(c => c.isMerged) : allClusters);
      const casCount = typeBaseClusters.filter(c => c.isCas).length;
      const buildbuyCount = typeBaseClusters.filter(c => c.isBuildBuy).length;

      // Base clusters for sub chips: filtered by duplicateTypeFilter
      const subBaseClusters = (duplicateTypeFilter === 'cas')
        ? allClusters.filter(c => c.isCas)
        : (duplicateTypeFilter === 'buildbuy' ? allClusters.filter(c => c.isBuildBuy) : allClusters);
      const standaloneCount = subBaseClusters.filter(c => c.isStandalone).length;
      const mergedCount = subBaseClusters.filter(c => c.isMerged).length;

      const subChips = [
        { key: 'all', icon: '📦', label: t('modcheck.subfilter_all', {}, 'Все'), count: subBaseClusters.length },
        { key: 'standalone', icon: '📄', label: t('modcheck.subfilter_dup_standalone', {}, 'Точные копии файлов'), count: standaloneCount },
        { key: 'merged', icon: '🗃️', label: t('modcheck.subfilter_dup_merged', {}, 'В Merge-паках'), count: mergedCount }
      ];

      const typeChips = [
        { key: 'all', icon: '✨', label: t('modcheck.subfilter_type_all', {}, 'Все'), count: typeBaseClusters.length },
        { key: 'cas', icon: '👗', label: t('modcheck.subfilter_type_cas', {}, 'CAS'), count: casCount },
        { key: 'buildbuy', icon: '🪑', label: t('modcheck.subfilter_type_buildbuy', {}, 'BuildBuy'), count: buildbuyCount }
      ];

      modCheckSubFilterChips.innerHTML = `
        <div class="mod-subfilter-chips-group" style="display: inline-flex; align-items: center; gap: 6px;">
          ${subChips.map(c => `
            <button type="button" class="mod-subfilter-chip is-dup ${duplicateSubFilter === c.key ? 'active' : ''}" data-subfilter="${c.key}">
              <span>${c.icon}</span>
              <span>${escapeHtml(c.label)}</span>
              <span class="chip-badge">${c.count}</span>
            </button>
          `).join('')}
        </div>
        <div class="mod-subfilter-divider" style="width: 1px; height: 18px; background: rgba(255, 255, 255, 0.15); margin: 0 4px;"></div>
        <div class="mod-subfilter-label" style="margin-left: 2px;">
          <span class="subfilter-icon">🏷️</span>
          <span class="subfilter-title">${escapeHtml(t('modcheck.subfilter_type_label', {}, 'Тип:'))}</span>
        </div>
        <div class="mod-subfilter-chips-group" style="display: inline-flex; align-items: center; gap: 6px;">
          ${typeChips.map(c => `
            <button type="button" class="mod-subfilter-chip is-dup ${duplicateTypeFilter === c.key ? 'active' : ''}" data-type-filter="${c.key}">
              <span>${c.icon}</span>
              <span>${escapeHtml(c.label)}</span>
              <span class="chip-badge">${c.count}</span>
            </button>
          `).join('')}
        </div>
      `;

      modCheckSubFilterChips.querySelectorAll('[data-subfilter]').forEach(btn => {
        btn.addEventListener('click', () => {
          duplicateSubFilter = btn.dataset.subfilter || 'all';
          currentPage = 1;
          allModeLimit = ALL_MODE_STEP;
          updateSubToolbar();
          renderTable();
        });
      });

      modCheckSubFilterChips.querySelectorAll('[data-type-filter]').forEach(btn => {
        btn.addEventListener('click', () => {
          duplicateTypeFilter = btn.dataset.typeFilter || 'all';
          currentPage = 1;
          allModeLimit = ALL_MODE_STEP;
          updateSubToolbar();
          renderTable();
        });
      });

    } else if (activeTab === 'conflict') {
      if (modCheckSubFilterIcon) modCheckSubFilterIcon.textContent = '⚡';
      if (modCheckSubFilterTitle) modCheckSubFilterTitle.textContent = t('modcheck.subfilter_label_conflict', {}, 'Категория конфликта:');

      const allModKeys = new Set();
      const casModKeys = new Set();
      const buildbuyModKeys = new Set();
      const tuningModKeys = new Set();

      currentIssues.forEach(item => {
        if (item.is_collision) {
          const modKey = (item.is_merged && item.submod_name)
            ? `${item.file_path}:::${item.submod_name}`
            : item.file_path;
          if (whitelistedModKeys.has(modKey)) return;
          allModKeys.add(modKey);
          const rt = item.resource_type || '';
          const tit = item.title || '';
          if (rt === 'CAS Part' || tit.includes('CAS Part') || item.cas_part_name) {
            casModKeys.add(modKey);
          } else if (rt.includes('OBJD') || tit.includes('OBJD') || tit.includes('Object')) {
            buildbuyModKeys.add(modKey);
          } else if (rt.includes('Tuning') || tit.includes('Tuning') || tit.includes('XML')) {
            tuningModKeys.add(modKey);
          }
        }
      });

      const chips = [
        { key: 'all', icon: '⚡', label: t('modcheck.subfilter_all', {}, 'Все'), count: allModKeys.size },
        { key: 'cas', icon: '👗', label: t('modcheck.subfilter_conflict_cas', {}, 'Одежда / Внешность (CAS)'), count: casModKeys.size },
        { key: 'buildbuy', icon: '🛋️', label: t('modcheck.subfilter_conflict_buildbuy', {}, 'Мебель / Стройка (OBJD)'), count: buildbuyModKeys.size },
        { key: 'tuning', icon: '📜', label: t('modcheck.subfilter_conflict_tuning', {}, 'Скрипты / Тюнинг (XML)'), count: tuningModKeys.size }
      ];

      modCheckSubFilterChips.innerHTML = chips.map(c => `
        <button type="button" class="mod-subfilter-chip ${conflictSubFilter === c.key ? 'active' : ''}" data-subfilter="${c.key}">
          <span>${c.icon}</span>
          <span>${escapeHtml(c.label)}</span>
          <span class="chip-badge">${c.count}</span>
        </button>
      `).join('');

      modCheckSubFilterChips.querySelectorAll('.mod-subfilter-chip').forEach(btn => {
        btn.addEventListener('click', () => {
          conflictSubFilter = btn.dataset.subfilter || 'all';
          currentPage = 1;
          updateSubToolbar();
          renderTable();
        });
      });

    } else if (activeTab === 'garbage') {
      if (modCheckSubFilterIcon) modCheckSubFilterIcon.textContent = '🗑️';
      if (modCheckSubFilterTitle) modCheckSubFilterTitle.textContent = t('modcheck.subfilter_label_show', {}, 'Показывать:');

      // Count occurrences of each category in currentIssues
      const counts = {
        txt: 0,
        ini: 0,
        log: 0,
        html: 0,
        pdf: 0,
        img: 0,
        bak: 0,
        archive: 0,
      };

      currentIssues.forEach(item => {
        if (item.type === 'garbage' || item.type === 'non_ts4' || item.resource_type === 'Non-TS4') {
          const modKey = (item.is_merged && item.submod_name)
            ? `${item.file_path}:::${item.submod_name}`
            : item.file_path;
          if (whitelistedModKeys.has(modKey)) return;
          const cat = getGarbageCategory(item);
          if (cat in counts) {
            counts[cat]++;
          }
        }
      });

      const options = [
        {
          key: 'txt',
          label: '.txt',
          tooltip: t('modcheck.garbage_tip_txt', {}, 'Текстовые документы (ReadMe, инструкции авторов, описания модов). Обычно не мешают игре, но не нужны в папке Mods.'),
        },
        {
          key: 'ini',
          label: '.ini',
          tooltip: t('modcheck.garbage_tip_ini', {}, 'Файлы конфигурации и настроек (настройки шейдеров ReShade/GShade, системные desktop.ini или конфиги модов).'),
        },
        {
          key: 'log',
          label: '.log',
          tooltip: t('modcheck.garbage_tip_log', {}, 'Файлы журналов и отчётов об ошибках (логи MCCC, UI Cheats, игровые crash-логи). Создаются модами для записи событий.'),
        },
        {
          key: 'html',
          label: '.html',
          tooltip: t('modcheck.garbage_tip_html', {}, 'Веб-страницы, ссылки на сайты авторов, Patreon и HTML-руководства, вложенные в загрузки модов.'),
        },
        {
          key: 'pdf',
          label: '.pdf',
          tooltip: t('modcheck.garbage_tip_pdf', {}, 'Документы и лукбуки в формате PDF (каталоги коллекций одежды, руководства). Игра их не использует.'),
        },
        {
          key: 'img',
          label: '.jpg/png/gif',
          tooltip: t('modcheck.garbage_tip_img', {}, 'Изображения и превью в форматах JPG, JPEG, PNG, GIF (скриншоты, промо-картинки создателей). Игра их не использует.'),
        },
        {
          key: 'bak',
          label: '.bak',
          tooltip: t('modcheck.garbage_tip_bak', {}, 'Резервные копии файлов (.bak), автоматически созданные программами редактирования модов (Sims 4 Studio и др.).'),
        },
        {
          key: 'archive',
          label: '.zip/rar/7z',
          tooltip: t('modcheck.garbage_tip_archive', {}, 'Архивные файлы (.zip, .rar, .7z), оставленные или не распакованные в папке Mods. Игра не может читать упакованные моды напрямую.'),
        },
      ];

      const chipsHtml = options.map(opt => {
        const isChecked = Boolean(garbageFilter[opt.key]);
        const cnt = counts[opt.key] || 0;
        return `
          <label class="mod-subfilter-checkbox ${isChecked ? 'is-checked' : ''}" title="${escapeHtml(opt.tooltip)}">
            <input type="checkbox" data-garbage-ext="${opt.key}" ${isChecked ? 'checked' : ''} />
            <span>${escapeHtml(opt.label)}</span>
            <span class="chip-badge" style="${cnt === 0 ? 'opacity: 0.5;' : ''}">${cnt}</span>
          </label>
        `;
      }).join('');

      const actionsHtml = `
        <div class="mod-subfilter-divider"></div>
        <button type="button" class="btn-subfilter-action" id="btnGarbageSelectAll" title="${escapeHtml(t('modcheck.garbage_btn_select_all_title', {}, 'Пометить все типы файлов в фильтре'))}">
          <span>✓</span>
          <span data-i18n="modcheck.garbage_btn_select_all">${t('modcheck.garbage_btn_select_all', {}, 'Пометить всё')}</span>
        </button>
        <button type="button" class="btn-subfilter-action" id="btnGarbageDeselectAll" title="${escapeHtml(t('modcheck.garbage_btn_deselect_all_title', {}, 'Снять выбор со всех типов файлов в фильтре'))}">
          <span>✕</span>
          <span data-i18n="modcheck.garbage_btn_deselect_all">${t('modcheck.garbage_btn_deselect_all', {}, 'Снять всё')}</span>
        </button>
        <button type="button" class="btn-subfilter-action" id="btnGarbageResetDefault" title="${escapeHtml(t('modcheck.garbage_btn_default_title', {}, 'Восстановить выбор типов файлов по умолчанию (.txt, .ini, .pdf, .jpg/png/gif, .bak, .zip/rar/7z)'))}">
          <span>↺</span>
          <span data-i18n="modcheck.garbage_btn_default">${t('modcheck.garbage_btn_default', {}, 'По дефолту')}</span>
        </button>
      `;

      modCheckSubFilterChips.innerHTML = chipsHtml + actionsHtml;

      modCheckSubFilterChips.querySelectorAll('input[data-garbage-ext]').forEach(cb => {
        cb.addEventListener('change', () => {
          const key = cb.dataset.garbageExt;
          garbageFilter[key] = cb.checked;
          try {
            localStorage.setItem(STORAGE_KEY_GARBAGE_FILTER, JSON.stringify(garbageFilter));
          } catch (e) { }
          currentPage = 1;
          recalculateStatsFromIssues(lastStats);
          updateSubToolbar();
          renderTable();
        });
      });

      const btnSelectAll = modCheckSubFilterChips.querySelector('#btnGarbageSelectAll');
      if (btnSelectAll) {
        btnSelectAll.addEventListener('click', () => {
          options.forEach(opt => {
            garbageFilter[opt.key] = true;
          });
          try {
            localStorage.setItem(STORAGE_KEY_GARBAGE_FILTER, JSON.stringify(garbageFilter));
          } catch (e) { }
          currentPage = 1;
          recalculateStatsFromIssues(lastStats);
          updateSubToolbar();
          renderTable();
        });
      }

      const btnDeselectAll = modCheckSubFilterChips.querySelector('#btnGarbageDeselectAll');
      if (btnDeselectAll) {
        btnDeselectAll.addEventListener('click', () => {
          options.forEach(opt => {
            garbageFilter[opt.key] = false;
          });
          try {
            localStorage.setItem(STORAGE_KEY_GARBAGE_FILTER, JSON.stringify(garbageFilter));
          } catch (e) { }
          currentPage = 1;
          recalculateStatsFromIssues(lastStats);
          updateSubToolbar();
          renderTable();
        });
      }

      const btnResetDefault = modCheckSubFilterChips.querySelector('#btnGarbageResetDefault');
      if (btnResetDefault) {
        btnResetDefault.addEventListener('click', () => {
          garbageFilter = Object.assign({}, DEFAULT_GARBAGE_FILTER);
          try {
            localStorage.setItem(STORAGE_KEY_GARBAGE_FILTER, JSON.stringify(garbageFilter));
          } catch (e) { }
          currentPage = 1;
          recalculateStatsFromIssues(lastStats);
          updateSubToolbar();
          renderTable();
        });
      }
    }
  }

  // =========================================================================
  // Table Rendering & Filtering (Grouped by Mod with Expandable Elements)
  // =========================================================================

  function renderConflictsWarningScreen() {
    if (!modCheckerTableWrapper) return;

    modCheckerTableWrapper.innerHTML = `
      <div class="modcheck-conflicts-warning-screen">
        <div class="modcheck-conflicts-warning-card">
          <div class="modcheck-conflicts-warning-badge">
            <span class="warning-badge-icon">⚠️</span>
            <span class="warning-badge-text" data-i18n="modcheck.conflicts_warning_badge">${t('modcheck.conflicts_warning_badge', {}, 'ВАЖНОЕ ПРЕДУПРЕЖДЕНИЕ')}</span>
          </div>

          <h2 class="modcheck-conflicts-warning-title" data-i18n="modcheck.conflicts_warning_title">
            ${t('modcheck.conflicts_warning_title', {}, 'Конфликт ID — не значит, что мод сломан!')}
          </h2>

          <div class="modcheck-conflicts-warning-banner">
            <span style="font-size: 26px; line-height: 1; flex-shrink: 0;">🛑</span>
            <div data-i18n="modcheck.conflicts_warning_banner">
              ${t('modcheck.conflicts_warning_banner', {}, 'В этом разделе лучше ничего не удалять, если вы не разбираетесь в структуре модов и не уверены в назначении каждого файла!')}
            </div>
          </div>

          <div class="modcheck-conflicts-warning-desc" data-i18n="modcheck.conflicts_warning_desc">
            ${t('modcheck.conflicts_warning_desc', {}, 'Конфликт идентификаторов (ID / Instance TGI) означает лишь то, что два файла содержат ресурс с одинаковым номером. В большинстве случаев это задумано авторами модов и является нормальной частью работы игры.')}
          </div>

          <div class="modcheck-conflicts-examples-grid">
            <!-- Card 1: Default Overrides -->
            <div class="modcheck-conflicts-example-item">
              <div class="example-item-header">
                <span class="example-item-icon">🔄</span>
                <span class="example-item-title" data-i18n="modcheck.conflicts_ex_overrides_title">${t('modcheck.conflicts_ex_overrides_title', {}, 'Дефолтные замены (Overrides)')}</span>
              </div>
              <div class="example-item-text" data-i18n="modcheck.conflicts_ex_overrides_text">
                ${t('modcheck.conflicts_ex_overrides_text', {}, 'Моды, заменяющие стандартную кожу, глаза, брови, дефолтную одежду или меню игры, обязаны использовать одинаковые ID с ресурсами игры EA, чтобы перезаписать их.')}
              </div>
            </div>

            <!-- Card 2: Translations -->
            <div class="modcheck-conflicts-example-item">
              <div class="example-item-header">
                <span class="example-item-icon">🌐</span>
                <span class="example-item-title" data-i18n="modcheck.conflicts_ex_trans_title">${t('modcheck.conflicts_ex_trans_title', {}, 'Отдельные переводы и русификаторы')}</span>
              </div>
              <div class="example-item-text" data-i18n="modcheck.conflicts_ex_trans_text">
                ${t('modcheck.conflicts_ex_trans_text', {}, 'Файлы перевода содержат те же строковые таблицы (STBL), что и оригинальный мод. При их совпадении игра использует перевод, отображая конфликт ID.')}
              </div>
            </div>

            <!-- Card 3: Shared Assets -->
            <div class="modcheck-conflicts-example-item">
              <div class="example-item-header">
                <span class="example-item-icon">🧩</span>
                <span class="example-item-title" data-i18n="modcheck.conflicts_ex_shared_title">${t('modcheck.conflicts_ex_shared_title', {}, 'Общие ресурсы автора')}</span>
              </div>
              <div class="example-item-text" data-i18n="modcheck.conflicts_ex_shared_text">
                ${t('modcheck.conflicts_ex_shared_text', {}, 'Авторы наборов мебели, одежды или анимаций часто дублируют базовые служебные тюнинги во все файлы пака, чтобы каждый предмет мог работать автономно.')}
              </div>
            </div>

            <!-- Card 4: How the game works -->
            <div class="modcheck-conflicts-example-item">
              <div class="example-item-header">
                <span class="example-item-icon">🎮</span>
                <span class="example-item-title" data-i18n="modcheck.conflicts_ex_game_title">${t('modcheck.conflicts_ex_game_title', {}, 'Как игра реагирует на конфликт')}</span>
              </div>
              <div class="example-item-text" data-i18n="modcheck.conflicts_ex_game_text">
                ${t('modcheck.conflicts_ex_game_text', {}, 'При совпадении ID игра не вылетает и не повреждает сохранения — она просто загружает ресурс из мода с более высоким приоритетом загрузки.')}
              </div>
            </div>
          </div>

          <div class="modcheck-conflicts-warning-tip">
            <span>💡</span> <span data-i18n="modcheck.conflicts_warning_tip">${t('modcheck.conflicts_warning_tip', {}, 'Совет: удаляйте файл только в том случае, если это действительно две несовместимые версии одного и того же глобального мода, либо если вы точно хотите избавиться от одного из них.')}</span>
          </div>

          <div class="modcheck-conflicts-warning-actions">
            <button type="button" class="btn-confirm-conflicts-warning" id="btnConfirmConflictsWarning">
              <span data-i18n="modcheck.conflicts_warning_btn_confirm">${t('modcheck.conflicts_warning_btn_confirm', {}, 'Я понимаю, показать список модов')}</span>
            </button>
          </div>
        </div>
      </div>
    `;

    const btnConfirm = modCheckerTableWrapper.querySelector('#btnConfirmConflictsWarning');
    if (btnConfirm) {
      btnConfirm.addEventListener('click', () => {
        conflictsWarningConfirmed = true;
        updateSubToolbar();
        renderTable();
      });
    }
  }

  function renderScriptsWarningScreen() {
    if (!modCheckerTableWrapper) return;

    modCheckerTableWrapper.innerHTML = `
      <div class="modcheck-scripts-warning-screen">
        <div class="modcheck-scripts-warning-card">
          <div class="modcheck-scripts-warning-badge">
            <span class="warning-badge-icon">⚠️</span>
            <span class="warning-badge-text" data-i18n="modcheck.scripts_warning_badge">${t('modcheck.scripts_warning_badge', {}, 'ВАЖНОЕ ПРЕДУПРЕЖДЕНИЕ')}</span>
          </div>

          <h2 class="modcheck-scripts-warning-title" data-i18n="modcheck.scripts_warning_title">
            ${t('modcheck.scripts_warning_title', {}, 'Конфликт скриптов — не значит, что мод сломан!')}
          </h2>

          <div class="modcheck-scripts-warning-banner">
            <span style="font-size: 26px; line-height: 1; flex-shrink: 0;">🛑</span>
            <div data-i18n="modcheck.scripts_warning_banner">
              ${t('modcheck.scripts_warning_banner', {}, 'В этом разделе без знания дела ничего не удалять, если вы не разбираетесь и не уверены!')}
            </div>
          </div>

          <div class="modcheck-scripts-warning-desc" data-i18n="modcheck.scripts_warning_desc">
            ${t('modcheck.scripts_warning_desc', {}, 'Конфликты между .ts4script файлами чаще всего возникают из-за совпадения имён встроенных Python-модулей или обращения к общим библиотекам. В большинстве случаев автор специально так сделал или ссылается на общую библиотеку — это задуманное поведение, а не поломка мода.')}
          </div>

          <div class="modcheck-scripts-examples-grid">
            <!-- Card 1: Shared Libraries -->
            <div class="modcheck-scripts-example-item">
              <div class="example-item-header">
                <span class="example-item-icon">📚</span>
                <span class="example-item-title" data-i18n="modcheck.scripts_ex_shared_title">${t('modcheck.scripts_ex_shared_title', {}, 'Общие библиотеки (Core & Frameworks)')}</span>
              </div>
              <div class="example-item-text" data-i18n="modcheck.scripts_ex_shared_text">
                ${t('modcheck.scripts_ex_shared_text', {}, 'Многие скриптовые моды включают в себя одну и ту же общую библиотеку (например, Script Core, инжекторы или модули XML Injector). Это позволяет модам работать автономно.')}
              </div>
            </div>

            <!-- Card 2: Mod Series / Add-ons -->
            <div class="modcheck-scripts-example-item">
              <div class="example-item-header">
                <span class="example-item-icon">🧩</span>
                <span class="example-item-title" data-i18n="modcheck.scripts_ex_author_title">${t('modcheck.scripts_ex_author_title', {}, 'Серии модов и аддоны (Add-ons)')}</span>
              </div>
              <div class="example-item-text" data-i18n="modcheck.scripts_ex_author_text">
                ${t('modcheck.scripts_ex_author_text', {}, 'Авторы выпускают дополнения к своим крупным модам, которые делят общее пространство имён Python и ссылаются на одинаковые служебные скрипты.')}
              </div>
            </div>

            <!-- Card 3: Hooks & Injections -->
            <div class="modcheck-scripts-example-item">
              <div class="example-item-header">
                <span class="example-item-icon">⚙️</span>
                <span class="example-item-title" data-i18n="modcheck.scripts_ex_patch_title">${t('modcheck.scripts_ex_patch_title', {}, 'Инъекции и перехваты (Hooks & Injections)')}</span>
              </div>
              <div class="example-item-text" data-i18n="modcheck.scripts_ex_patch_text">
                ${t('modcheck.scripts_ex_patch_text', {}, 'Разные моды могут обращаться к одним и тем же функциям игры. Современные методы инъекций позволяют им сосуществовать без ошибок.')}
              </div>
            </div>

            <!-- Card 4: Danger of Deletion -->
            <div class="modcheck-scripts-example-item">
              <div class="example-item-header">
                <span class="example-item-icon">💥</span>
                <span class="example-item-title" data-i18n="modcheck.scripts_ex_danger_title">${t('modcheck.scripts_ex_danger_title', {}, 'Опасность случайного удаления')}</span>
              </div>
              <div class="example-item-text" data-i18n="modcheck.scripts_ex_danger_text">
                ${t('modcheck.scripts_ex_danger_text', {}, 'Если без знания дела удалить «конфликтующий» скрипт, все зависимые от него моды перестанут работать в игре, сломаются меню или возникнут LastException.')}
              </div>
            </div>
          </div>

          <div class="modcheck-scripts-warning-tip">
            <span>💡</span> <span data-i18n="modcheck.scripts_warning_tip">${t('modcheck.scripts_warning_tip', {}, 'Совет: удаляйте скрипт только в том случае, если вы точно знаете, что это две несовместимые версии одного и того же мода, либо если автор мода явно требует удалить старую версию.')}</span>
          </div>

          <div class="modcheck-scripts-warning-actions">
            <button type="button" class="btn-confirm-scripts-warning" id="btnConfirmScriptsWarning">
              <span data-i18n="modcheck.scripts_warning_btn_confirm">${t('modcheck.scripts_warning_btn_confirm', {}, 'Я понимаю, показать список скриптов')}</span>
            </button>
          </div>
        </div>
      </div>
    `;

    const btnConfirm = modCheckerTableWrapper.querySelector('#btnConfirmScriptsWarning');
    if (btnConfirm) {
      btnConfirm.addEventListener('click', () => {
        scriptsWarningConfirmed = true;
        updateSubToolbar();
        renderTable();
      });
    }
  }

  function formatModFileSize(bytes) {
    if (!bytes || bytes <= 0) return '0 B';
    const isRu = (window.i18n && typeof window.i18n.getCurrentLanguage === 'function' && window.i18n.getCurrentLanguage() === 'ru') || (document.documentElement.lang === 'ru');
    if (bytes < 1024) {
      return `${bytes} ${isRu ? 'Б' : 'B'}`;
    } else if (bytes < 1024 * 1024) {
      return `${(bytes / 1024).toFixed(1)} ${isRu ? 'КБ' : 'KB'}`;
    } else if (bytes < 1024 * 1024 * 1024) {
      return `${(bytes / (1024 * 1024)).toFixed(1)} ${isRu ? 'МБ' : 'MB'}`;
    } else {
      return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} ${isRu ? 'ГБ' : 'GB'}`;
    }
  }

  function openModCheckImageModal(src, title) {
    let modal = document.getElementById('modCheckImgPreviewModal');
    if (!modal) {
      modal = document.createElement('div');
      modal.id = 'modCheckImgPreviewModal';
      modal.className = 'modal-backdrop-custom modcheck-lightbox-modal';
      modal.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,0.85);backdrop-filter:blur(8px);z-index:999999;display:flex;align-items:center;justify-content:center;cursor:zoom-out;animation:fadeIn 0.15s ease;';
      modal.innerHTML = `
        <div class="modcheck-lightbox-content" style="position:relative;max-width:90vw;max-height:90vh;display:flex;flex-direction:column;align-items:center;cursor:default;" onclick="event.stopPropagation()">
          <button type="button" class="modcheck-lightbox-close" style="position:absolute;top:-36px;right:0;background:none;border:none;color:#fff;font-size:28px;cursor:pointer;line-height:1;padding:4px;opacity:0.85;" title="✕">&times;</button>
          <img id="modCheckLightboxImg" src="" style="max-width:85vw;max-height:80vh;border-radius:12px;border:1px solid rgba(255,255,255,0.2);box-shadow:0 12px 40px rgba(0,0,0,0.7);object-fit:contain;background:#18181b;" alt="preview">
          <div id="modCheckLightboxTitle" style="margin-top:12px;font-size:13.5px;font-weight:700;color:#fff;text-align:center;text-shadow:0 2px 4px rgba(0,0,0,0.8);max-width:80vw;word-break:break-word;"></div>
        </div>
      `;
      document.body.appendChild(modal);
      modal.addEventListener('click', () => { modal.style.display = 'none'; });
      const closeBtn = modal.querySelector('.modcheck-lightbox-close');
      if (closeBtn) closeBtn.addEventListener('click', () => { modal.style.display = 'none'; });
      window.addEventListener('keydown', (ev) => {
        if (ev.key === 'Escape' && modal.style.display !== 'none') {
          modal.style.display = 'none';
        }
      });
    }
    const fullSrc = src.includes('?') ? `${src}&full=1` : `${src}?full=1`;
    const imgEl = modal.querySelector('#modCheckLightboxImg');
    const titleEl = modal.querySelector('#modCheckLightboxTitle');
    if (imgEl) imgEl.src = fullSrc;
    if (titleEl) titleEl.textContent = title || '';
    modal.style.display = 'flex';
  }

  function renderTable() {
    if (!modCheckerTableWrapper) return;

    if (pollInterval) return;

    if (!currentIssues || currentIssues.length === 0) {
      if (isLoadingResults || (hasPastScan && !hasLoadedResults)) {
        if (modCheckPaginationBar) modCheckPaginationBar.style.display = 'none';
        if (btnModCheckBatchDelete) btnModCheckBatchDelete.style.display = 'none';
        if (modCheckSubToolbar) modCheckSubToolbar.style.display = 'none';
        renderLoadingScreen();
        return;
      }
      if (!hasPastScan) {
        renderInitialScreen();
        return;
      }
    }

    if (activeTab === 'conflict' && !conflictsWarningConfirmed) {
      if (modCheckPaginationBar) modCheckPaginationBar.style.display = 'none';
      if (btnModCheckBatchDelete) btnModCheckBatchDelete.style.display = 'none';
      if (modCheckSubToolbar) modCheckSubToolbar.style.display = 'none';
      renderConflictsWarningScreen();
      return;
    }

    if (activeTab === 'script_issue' && !scriptsWarningConfirmed) {
      if (modCheckPaginationBar) modCheckPaginationBar.style.display = 'none';
      if (btnModCheckBatchDelete) btnModCheckBatchDelete.style.display = 'none';
      if (modCheckSubToolbar) modCheckSubToolbar.style.display = 'none';
      renderScriptsWarningScreen();
      return;
    }

    const tableCacheKey = `${issuesDataVersion}|${activeTab}|${duplicateSubFilter}|${duplicateTypeFilter}|${conflictSubFilter}|${JSON.stringify(garbageFilter)}|${searchQuery}|${sortCol}|${sortDir}`;
    let modGroups = null;

    if (cachedTableState.key === tableCacheKey && Array.isArray(cachedTableState.groups) && cachedTableState.groups.length > 0) {
      modGroups = cachedTableState.groups;
      currentModGroups = modGroups;
      rebuildModGroupsIndex(modGroups);
    } else {
    // Filter issues by tab and search
    let filtered = currentIssues.slice();

    if (activeTab === 'ignored') {
      filtered = filtered.filter(item => {
        const modKey = (item.is_merged && item.submod_name)
          ? `${item.file_path}:::${item.submod_name}`
          : item.file_path;
        return whitelistedModKeys.has(modKey);
      });
    } else {
      filtered = filtered.filter(item => {
        const modKey = (item.is_merged && item.submod_name)
          ? `${item.file_path}:::${item.submod_name}`
          : item.file_path;
        return !whitelistedModKeys.has(modKey);
      });

      if (activeTab !== 'all') {
        if (activeTab === 'merged') {
          filtered = filtered.filter(item => item.is_merged);
        } else if (activeTab === 'conflict') {
          filtered = filtered.filter(item => item.is_collision);
          if (conflictSubFilter === 'cas') {
            filtered = filtered.filter(item => {
              const rt = item.resource_type || '';
              const tit = item.title || '';
              return rt === 'CAS Part' || tit.includes('CAS Part') || item.cas_part_name;
            });
          } else if (conflictSubFilter === 'buildbuy') {
            filtered = filtered.filter(item => {
              const rt = item.resource_type || '';
              const tit = item.title || '';
              return rt.includes('OBJD') || tit.includes('OBJD') || tit.includes('Object');
            });
          } else if (conflictSubFilter === 'tuning') {
            filtered = filtered.filter(item => {
              const rt = item.resource_type || '';
              const tit = item.title || '';
              return rt.includes('Tuning') || tit.includes('Tuning') || tit.includes('XML');
            });
          }
        } else if (activeTab === 'duplicate') {
          filtered = filtered.filter(item => item.type === 'duplicate' && !item.is_collision);
          if (duplicateSubFilter === 'standalone') {
            filtered = filtered.filter(item => !item.is_merged && !item.submod_name && item.resource_type !== 'Merged Submod');
          } else if (duplicateSubFilter === 'merged') {
            filtered = filtered.filter(item => item.is_merged || item.submod_name || item.resource_type === 'Merged Submod');
          }
          if (duplicateTypeFilter === 'cas' || duplicateTypeFilter === 'buildbuy') {
            const allClusters = getDuplicateClusters(filtered);
            const targetModKeys = new Set();
            allClusters.forEach(c => {
              if (duplicateTypeFilter === 'cas' && c.isCas) {
                c.keys.forEach(k => targetModKeys.add(k));
              } else if (duplicateTypeFilter === 'buildbuy' && c.isBuildBuy) {
                c.keys.forEach(k => targetModKeys.add(k));
              }
            });
            filtered = filtered.filter(item => {
              const modKey = (item.is_merged && item.submod_name) ? `${item.file_path}:::${item.submod_name}` : item.file_path;
              if (targetModKeys.has(modKey)) return true;
              return duplicateTypeFilter === 'cas' ? isItemCas(item) : isItemBuildBuy(item);
            });
          }
        } else if (activeTab === 'garbage') {
          filtered = filtered.filter(item => (item.type === 'garbage' || item.type === 'non_ts4' || item.resource_type === 'Non-TS4') && isGarbageItemVisible(item));
        } else {
          filtered = filtered.filter(item => item.type === activeTab);
        }
      } else {
        filtered = filtered.filter(item => {
          // In "All issues" tab, do not display items from "ID Conflicts" and "Scripts" tabs
          if (item.is_collision) return false;
          if (item.type === 'script_issue') return false;
          if (item.type === 'garbage' || item.type === 'non_ts4' || item.resource_type === 'Non-TS4') {
            return isGarbageItemVisible(item);
          }
          return true;
        });
      }
    }

    if (btnModCheckClearIgnored) {
      btnModCheckClearIgnored.style.display = (activeTab === 'ignored' && whitelistedModKeys.size > 0) ? 'inline-flex' : 'none';
    }

    if (searchQuery.trim()) {
      const q = searchQuery.trim().toLowerCase();
      filtered = filtered.filter(item => {
        return (item.file_name && item.file_name.toLowerCase().includes(q)) ||
          (item.file_path && item.file_path.toLowerCase().includes(q)) ||
          (item.submod_name && item.submod_name.toLowerCase().includes(q)) ||
          (item.title && item.title.toLowerCase().includes(q)) ||
          (item.details && item.details.toLowerCase().includes(q)) ||
          (item.missing_key && item.missing_key.toLowerCase().includes(q)) ||
          (item.cas_part_name && item.cas_part_name.toLowerCase().includes(q)) ||
          (item.item_name && item.item_name.toLowerCase().includes(q)) ||
          (item.resource_type && item.resource_type.toLowerCase().includes(q)) ||
          (item.dup_target_name && item.dup_target_name.toLowerCase().includes(q)) ||
          (item.dup_target_file && item.dup_target_file.toLowerCase().includes(q));
      });
    }

    // Group filtered issues by mod
    const modGroupsMap = new Map();

    filtered.forEach(item => {
      const modKey = (item.is_merged && item.submod_name)
        ? `${item.file_path}:::${item.submod_name}`
        : item.file_path;

      let group = modGroupsMap.get(modKey);
      if (!group) {
        group = {
          key: modKey,
          file_path: item.file_path,
          file_name: item.file_name,
          submod_name: item.submod_name || null,
          is_merged: Boolean(item.is_merged),
          file_size: item.file_size || 0,
          file_size_formatted: item.file_size_formatted || '',
          submod_size: item.submod_size || 0,
          submod_size_formatted: item.submod_size_formatted || '',
          instanceHex: item.instance_hex || item.missing_key || null,
          mtime: item.mtime || 0,
          mtime_formatted: item.mtime_formatted || '',
          can_delete_file: Boolean(item.can_delete_file),
          can_disable_file: Boolean(item.can_disable_file),
          can_delete_submod: Boolean(item.can_delete_submod),
          dup_target_file: item.dup_target_file || null,
          dup_target_name: item.dup_target_name || null,
          dup_target_is_merged: Boolean(item.dup_target_is_merged),
          dup_target_submod: item.dup_target_submod || null,
          dup_group_id: item.dup_group_id || null,
          issues: [],
          meshCount: 0,
          texCount: 0,
          totalTextures: 0,
          dupCount: 0,
          conflictCount: 0,
          objdCount: 0,
          corruptCount: 0,
          nonTs4Count: 0,
          scriptCount: 0,
          garbageCount: 0,
          hasCasPart: false,
        };
        modGroupsMap.set(modKey, group);
      }

      if (!group.dup_target_file && item.dup_target_file) {
        group.dup_target_file = item.dup_target_file;
      }
      if (!group.dup_target_name && item.dup_target_name) {
        group.dup_target_name = item.dup_target_name;
      }
      if (!group.dup_group_id && item.dup_group_id) {
        group.dup_group_id = item.dup_group_id;
      }

      group.issues.push(item);
      if (item.type === 'missing_mesh') {
        group.meshCount++;
        group.hasCasPart = true;
      } else if (item.type === 'missing_texture') {
        group.texCount++;
        group.hasCasPart = true;
        if (item.total_textures && item.total_textures > group.totalTextures) {
          group.totalTextures = item.total_textures;
        }
      } else if (item.is_collision) {
        group.conflictCount++;
        if (item.resource_type && item.resource_type.includes('CAS')) group.hasCasPart = true;
        if (item.resource_type && item.resource_type.includes('OBJD')) group.objdCount++;
      } else if (item.type === 'duplicate') {
        group.dupCount++;
      } else if (item.type === 'corrupt') {
        group.corruptCount++;
      } else if (item.type === 'non_ts4' || item.resource_type === 'Non-TS4') {
        group.nonTs4Count++;
        group.garbageCount++;
      } else if (item.type === 'script_issue') {
        group.scriptCount++;
      } else if (item.type === 'garbage') {
        group.garbageCount++;
        if (item.resource_type === 'Non-TS4') group.nonTs4Count++;
      }

      if (item.cas_part_name) group.hasCasPart = true;
      if (item.can_delete_file) group.can_delete_file = true;
      if (item.can_disable_file) group.can_disable_file = true;
      if (item.can_delete_submod) group.can_delete_submod = true;
      if (item.submod_name && !group.submod_name) {
        group.submod_name = item.submod_name;
        group.is_merged = true;
      }
      if (item.dup_target_file && !group.dup_target_file) group.dup_target_file = item.dup_target_file;
      if (item.dup_target_name && !group.dup_target_name) group.dup_target_name = item.dup_target_name;
      if (item.dup_target_submod && !group.dup_target_submod) {
        group.dup_target_submod = item.dup_target_submod;
        group.dup_target_is_merged = true;
      }
      if (item.dup_group_id && !group.dup_group_id) group.dup_group_id = item.dup_group_id;
      if (!group.instanceHex && (item.instance_hex || item.missing_key)) {
        group.instanceHex = item.instance_hex || item.missing_key;
      }
      if (!group.submod_size && item.submod_size) {
        group.submod_size = item.submod_size;
      }
      if (!group.submod_size_formatted && item.submod_size_formatted) {
        group.submod_size_formatted = item.submod_size_formatted;
      }
    });

    const modGroupsBuilt = Array.from(modGroupsMap.values());
    modGroups = modGroupsBuilt;
    currentModGroups = modGroups;

    // Build localized problem categories for each group
    modGroups.forEach(group => {
      const cats = [];
      if (group.dupCount > 0) cats.push(t('modcheck.cat_duplicate', {}, 'дубликат'));
      if (group.conflictCount > 0) cats.push(t('modcheck.cat_conflict', {}, 'конфликт id'));
      if (group.meshCount > 0) cats.push(t('modcheck.cat_missing_mesh', {}, 'без меша'));
      if (group.texCount > 0) cats.push(t('modcheck.cat_missing_tex', {}, 'без текстуры'));
      if (group.scriptCount > 0) cats.push(t('modcheck.cat_script', {}, 'скрипт'));
      if (group.garbageCount > 0 || group.nonTs4Count > 0) cats.push(t('modcheck.cat_garbage', {}, 'мусор'));
      if (group.corruptCount > 0) cats.push(t('modcheck.cat_corrupt', {}, 'битый файл'));
      if (cats.length === 0) cats.push(t('modcheck.col_issue', {}, 'проблема'));
      group.problemCategories = cats;
      group.problemCategoryText = cats.join(', ');
    });

    if (modGroups.length === 0) {
      if (modCheckPaginationBar) modCheckPaginationBar.style.display = 'none';

      if (activeTab === 'ignored') {
        if (whitelistedModKeys.size === 0) {
          modCheckerTableWrapper.innerHTML = `
            <div class="mod-checker-empty-whitelist" style="padding: 48px 24px; max-width: 680px; margin: 0 auto; text-align: center;">
              <div style="font-size: 42px; margin-bottom: 12px; filter: drop-shadow(0 4px 12px rgba(56, 189, 248, 0.3));">🛡️</div>
              <div style="font-size: 18px; font-weight: 700; color: #fff; margin-bottom: 8px;">
                ${t('modcheck.empty_whitelist_title', {}, 'В белом списке пока ничего нет')}
              </div>
              <div style="font-size: 13px; line-height: 1.6; color: var(--text-muted, #94a3b8); margin-bottom: 24px;">
                ${t('modcheck.empty_whitelist_desc', {}, 'Белый список позволяет скрыть известные дефолтные оверрайды, разрешенные дубликаты и проверенные моды, чтобы они не отображались в списке проблем и не учитывались в счетчиках.')}
              </div>

              <div style="text-align: left; background: rgba(255, 255, 255, 0.03); border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 12px; padding: 20px; box-shadow: 0 8px 24px rgba(0,0,0,0.25);">
                <div style="font-size: 13px; font-weight: 700; color: #38bdf8; margin-bottom: 14px; display: flex; align-items: center; gap: 8px;">
                  <span>📋</span>
                  <span>${t('modcheck.empty_whitelist_how_to', {}, 'Как добавить мод в белый список:')}</span>
                </div>

                <div style="display: flex; flex-direction: column; gap: 14px;">
                  <div style="display: flex; gap: 12px; align-items: flex-start;">
                    <div style="width: 26px; height: 26px; border-radius: 50%; background: rgba(56, 189, 248, 0.15); border: 1px solid rgba(56, 189, 248, 0.4); color: #38bdf8; display: flex; align-items: center; justify-content: center; font-weight: 700; font-size: 12px; flex-shrink: 0;">1</div>
                    <div style="font-size: 12.5px; line-height: 1.5; color: var(--text-main, #e2e8f0);">
                      <div style="font-weight: 600; color: #fff; margin-bottom: 2px;">
                        ${t('modcheck.empty_whitelist_step1_title', {}, 'Способ 1. Через контекстное меню (правый клик)')}
                      </div>
                      <div style="color: var(--text-muted, #94a3b8);">
                        ${t('modcheck.empty_whitelist_step1_desc', {}, 'Нажмите правой кнопкой мыши по любой строке мода в таблице проблем и выберите пункт «🛡️ В белый список».')}
                      </div>
                    </div>
                  </div>

                  <div style="display: flex; gap: 12px; align-items: flex-start;">
                    <div style="width: 26px; height: 26px; border-radius: 50%; background: rgba(56, 189, 248, 0.15); border: 1px solid rgba(56, 189, 248, 0.4); color: #38bdf8; display: flex; align-items: center; justify-content: center; font-weight: 700; font-size: 12px; flex-shrink: 0;">2</div>
                    <div style="font-size: 12.5px; line-height: 1.5; color: var(--text-main, #e2e8f0);">
                      <div style="font-weight: 600; color: #fff; margin-bottom: 2px;">
                        ${t('modcheck.empty_whitelist_step2_title', {}, 'Способ 2. Внутри карточки проблемы')}
                      </div>
                      <div style="color: var(--text-muted, #94a3b8);">
                        ${t('modcheck.empty_whitelist_step2_desc', {}, 'Кликните по строке мода или стрелочке ▶, чтобы развернуть список проблем, и на карточке нажмите кнопку «🛡️ В белый список».')}
                      </div>
                    </div>
                  </div>
                </div>

                <div style="margin-top: 16px; padding-top: 14px; border-top: 1px solid rgba(255, 255, 255, 0.08); font-size: 12px; color: #4ade80; display: flex; align-items: center; gap: 8px;">
                  <span>💡</span>
                  <span>${t('modcheck.empty_whitelist_tip', {}, 'Любой добавленный мод можно в любой момент вернуть обратно кнопкой «↩️ Вернуть» в этой вкладке.')}</span>
                </div>
              </div>

              <button type="button" class="btn-secondary" onclick="document.querySelector('.mod-checker-tab-btn[data-tab=\\'all\\']')?.click();" style="margin-top: 20px; padding: 8px 18px; font-size: 12.5px; font-weight: 600; border-radius: 6px; cursor: pointer; display: inline-flex; align-items: center; gap: 7px; color: #38bdf8; border-color: rgba(56, 189, 248, 0.35); background: rgba(56, 189, 248, 0.08);">
                <span>🔍</span> <span>${t('modcheck.btn_view_all_issues', {}, 'Перейти к списку проблем')}</span>
              </button>
            </div>
          `;
          return;
        } else {
          modCheckerTableWrapper.innerHTML = `
            <div style="padding: 40px 20px; text-align: center; color: var(--text-dim);">
              <div style="font-size: 28px; margin-bottom: 8px;">🔍</div>
              <div style="font-size: 14px; font-weight: 600; color: var(--text-main);">
                ${t('modcheck.empty_filter', {}, 'По текущему фильтру ничего не найдено')}
              </div>
            </div>
          `;
          return;
        }
      }

      if (currentIssues.length === 0) {
        modCheckerTableWrapper.innerHTML = `
          <div style="padding: 56px 20px; text-align: center; color: var(--text-dim);">
            <div style="font-size: 40px; margin-bottom: 12px;">🎉</div>
            <div style="font-size: 16px; font-weight: 700; color: #22c55e; margin-bottom: 6px;">
              ${t('modcheck.empty_ok', {}, 'Отлично! Проблем не обнаружено')}
            </div>
            <div style="font-size: 13px; max-width: 520px; margin: 0 auto; line-height: 1.5; color: var(--text-muted);">
              ${t('modcheck.empty_ok_desc', {}, 'Все проверенные моды содержат необходимые меши, текстуры, дубликаты отсутствуют.')}
            </div>
          </div>
        `;
      } else if (activeTab === 'all') {
        const hasCollisionsOrScripts = currentIssues.some(i => (i.is_collision || i.type === 'script_issue') && !whitelistedModKeys.has((i.is_merged && i.submod_name) ? `${i.file_path}:::${i.submod_name}` : i.file_path));
        if (hasCollisionsOrScripts) {
          modCheckerTableWrapper.innerHTML = `
            <div style="padding: 48px 20px; text-align: center; max-width: 620px; margin: 0 auto;">
              <div style="font-size: 38px; margin-bottom: 12px;">✅</div>
              <div style="font-size: 16px; font-weight: 700; color: #38bdf8; margin-bottom: 8px;" data-i18n="modcheck.all_tab_empty_with_conflicts_title">
                ${t('modcheck.all_tab_empty_with_conflicts_title', {}, 'Критических дефектов модов не обнаружено')}
              </div>
              <div style="font-size: 13px; line-height: 1.6; color: var(--text-muted, #94a3b8); margin-bottom: 16px;" data-i18n="modcheck.all_tab_empty_with_conflicts_desc">
                ${t('modcheck.all_tab_empty_with_conflicts_desc', {}, 'В этой вкладке скрыты конфликты ID и скрипты во избежание случайного удаления рабочих файлов. Вы можете проверить их в отдельных вкладках «Конфликты ID» и «Скрипты».')}
              </div>
            </div>
          `;
          return;
        } else {
          modCheckerTableWrapper.innerHTML = `
            <div style="padding: 40px 20px; text-align: center; color: var(--text-dim);">
              <div style="font-size: 28px; margin-bottom: 8px;">🔍</div>
              <div style="font-size: 14px; font-weight: 600; color: var(--text-main);">
                ${t('modcheck.empty_filter', {}, 'По текущему фильтру ничего не найдено')}
              </div>
            </div>
          `;
          return;
        }
      } else {
        modCheckerTableWrapper.innerHTML = `
          <div style="padding: 40px 20px; text-align: center; color: var(--text-dim);">
            <div style="font-size: 28px; margin-bottom: 8px;">🔍</div>
            <div style="font-size: 14px; font-weight: 600; color: var(--text-main);">
              ${t('modcheck.empty_filter', {}, 'По текущему фильтру ничего не найдено')}
            </div>
          </div>
        `;
      }
      return;
    }

    // -------------------------------------------------------------------------
    // Duplicate Clustering & Cluster-aware Sorting
    // All duplicate copies/partners are guaranteed to be displayed adjacent
    // to each other in the table, even if their names or paths differ.
    // -------------------------------------------------------------------------
    function compareGroups(a, b) {
      if (sortCol === 'type') {
        const valA = (a.problemCategoryText || '').toLowerCase();
        const valB = (b.problemCategoryText || '').toLowerCase();
        if (valA !== valB) {
          return sortDir === 'asc' ? (valA < valB ? -1 : 1) : (valA > valB ? -1 : 1);
        }
        const diff = a.issues.length - b.issues.length;
        if (diff !== 0) {
          return sortDir === 'asc' ? diff : -diff;
        }
      } else if (sortCol === 'size') {
        const valA = a.is_merged ? (a.submod_size || a.file_size || 0) : (a.file_size || 0);
        const valB = b.is_merged ? (b.submod_size || b.file_size || 0) : (b.file_size || 0);
        if (valA !== valB) {
          return sortDir === 'asc' ? valA - valB : valB - valA;
        }
      }

      const nameA = (a.submod_name || a.file_name || '').toLowerCase();
      const nameB = (b.submod_name || b.file_name || '').toLowerCase();
      if (nameA < nameB) return sortDir === 'asc' ? -1 : 1;
      if (nameA > nameB) return sortDir === 'asc' ? 1 : -1;
      return 0;
    }

    // 1. Build adjacency graph for duplicate relationships
    const keyToGroup = new Map();
    const normKeyToKeys = new Map();
    const normPathToKeys = new Map();

    modGroups.forEach(g => {
      keyToGroup.set(g.key, g);

      const nk = normKey(g.key);
      if (!normKeyToKeys.has(nk)) normKeyToKeys.set(nk, new Set());
      normKeyToKeys.get(nk).add(g.key);

      const np = normPath(g.file_path);
      if (!normPathToKeys.has(np)) normPathToKeys.set(np, new Set());
      normPathToKeys.get(np).add(g.key);
    });

    const adj = new Map();
    function addEdge(k1, k2) {
      if (!k1 || !k2 || k1 === k2) return;
      if (!keyToGroup.has(k1) || !keyToGroup.has(k2)) return;
      if (!adj.has(k1)) adj.set(k1, new Set());
      if (!adj.has(k2)) adj.set(k2, new Set());
      adj.get(k1).add(k2);
      adj.get(k2).add(k1);
    }

    // Connect groups sharing the same non-empty dup_group_id (Set + O(K) chain)
    const dupGroupMap = new Map();
    modGroups.forEach(g => {
      const gDups = new Set();
      if (g.dup_group_id && (g.dupCount > 0 || g.conflictCount > 0)) {
        gDups.add(g.dup_group_id.trim().toLowerCase());
      }
      (g.issues || []).forEach(iss => {
        if ((iss.type === 'duplicate' || iss.is_collision) && iss.dup_group_id) {
          gDups.add(iss.dup_group_id.trim().toLowerCase());
        }
      });

      gDups.forEach(gid => {
        let kSet = dupGroupMap.get(gid);
        if (!kSet) {
          kSet = new Set();
          dupGroupMap.set(gid, kSet);
        }
        kSet.add(g.key);
      });
    });

    dupGroupMap.forEach(keysSet => {
      if (keysSet.size > 1) {
        const keys = Array.from(keysSet);
        for (let i = 1; i < keys.length; i++) {
          addEdge(keys[0], keys[i]);
        }
      }
    });

    // Connect groups sharing the same collision resource instance key
    const collisionMap = new Map();
    modGroups.forEach(g => {
      (g.issues || []).forEach(iss => {
        if (iss.is_collision && (iss.instance_hex || iss.missing_key)) {
          const cKey = (iss.instance_hex || iss.missing_key).trim().toLowerCase();
          let cSet = collisionMap.get(cKey);
          if (!cSet) { cSet = new Set(); collisionMap.set(cKey, cSet); }
          cSet.add(g.key);
        }
      });
    });
    collisionMap.forEach(keysSet => {
      if (keysSet.size > 1) {
        const keys = Array.from(keysSet);
        for (let i = 1; i < keys.length; i++) {
          addEdge(keys[0], keys[i]);
        }
      }
    });

    // Pre-index merged submod keys by normPath(file_path) + submod name/slug for O(1) partner linking
    const mergedSubLookup = new Map();
    modGroups.forEach(g => {
      if (!g.submod_name) return;
      const np = normPath(g.file_path);
      let subMap = mergedSubLookup.get(np);
      if (!subMap) {
        subMap = new Map();
        mergedSubLookup.set(np, subMap);
      }
      const addSubLookup = (lbl) => {
        if (!lbl) return;
        let s = subMap.get(lbl);
        if (!s) { s = new Set(); subMap.set(lbl, s); }
        s.add(g.key);
      };
      addSubLookup(g.submod_name.toLowerCase());
      addSubLookup(g.submod_name.toLowerCase().replace(/\.package(off)?$/, ''));
      const slug = normSubmodSlug(g.submod_name);
      if (slug) addSubLookup(slug);
    });

    // Connect groups by direct dup_target references
    modGroups.forEach(g => {
      if (g.dupCount === 0 && g.conflictCount === 0) return;

      const checkTarget = (targetFile, isMerged, submod, targetName) => {
        if (!targetFile) return;

        // 1. Try exact or normalized submod key: targetFile:::submod
        if (submod) {
          const directSubKey = `${targetFile}:::${submod}`;
          if (keyToGroup.has(directSubKey)) addEdge(g.key, directSubKey);
          const nSubKey = normKey(directSubKey);
          const nMatches = normKeyToKeys.get(nSubKey);
          if (nMatches) nMatches.forEach(tk => addEdge(g.key, tk));
        }

        // 2. Try direct file matching
        if (keyToGroup.has(targetFile)) addEdge(g.key, targetFile);
        const nTgt = normPath(targetFile);
        const nkMatches = normKeyToKeys.get(nTgt);
        if (nkMatches) nkMatches.forEach(tk => addEdge(g.key, tk));

        const subMap = mergedSubLookup.get(nTgt);
        const pathMatches = normPathToKeys.get(nTgt);
        if (pathMatches && !subMap) {
          pathMatches.forEach(tk => {
            const other = keyToGroup.get(tk);
            if (other && !other.is_merged) addEdge(g.key, tk);
          });
        } else if (pathMatches) {
          pathMatches.forEach(tk => {
            const other = keyToGroup.get(tk);
            if (other && !other.is_merged) addEdge(g.key, tk);
          });
        }

        if (subMap) {
          if (submod) {
            const sm = subMap.get(submod.toLowerCase());
            if (sm) sm.forEach(tk => addEdge(g.key, tk));
            const smSlug = subMap.get(normSubmodSlug(submod));
            if (smSlug) smSlug.forEach(tk => addEdge(g.key, tk));
          }
          const baseName = (g.submod_name || g.file_name || targetName || '').toLowerCase().replace(/\.package(off)?$/, '');
          if (baseName) {
            const bm = subMap.get(baseName);
            if (bm) bm.forEach(tk => addEdge(g.key, tk));
            const bmSlug = subMap.get(normSubmodSlug(baseName));
            if (bmSlug) bmSlug.forEach(tk => addEdge(g.key, tk));
          }
        }
      };

      if (g.dup_target_file) {
        checkTarget(g.dup_target_file, g.dup_target_is_merged, g.dup_target_submod, g.dup_target_name);
      }

      const issList = g.issues || [];
      for (let ii = 0; ii < issList.length; ii++) {
        const iss = issList[ii];
        if ((iss.type === 'duplicate' || iss.is_collision) && iss.dup_target_file) {
          checkTarget(iss.dup_target_file, iss.dup_target_is_merged, iss.dup_target_submod, iss.dup_target_name);
        }
      }
    });

    // Connect duplicates with identical cleaned name across standalone files
    const dupNameMap = new Map();
    modGroups.forEach(g => {
      if (g.dupCount > 0) {
        const cleanName = (g.submod_name || g.file_name || '').toLowerCase().replace(/\.package(off)?$/, '').trim();
        if (cleanName) {
          let arr = dupNameMap.get(cleanName);
          if (!arr) { arr = []; dupNameMap.set(cleanName, arr); }
          arr.push(g.key);
        }
      }
    });
    dupNameMap.forEach(keys => {
      for (let i = 1; i < keys.length; i++) {
        addEdge(keys[0], keys[i]);
      }
    });

    // 2. Compute Connected Components (Clusters)
    const visited = new Set();
    const clusters = [];

    modGroups.forEach(g => {
      if (visited.has(g.key)) return;

      const clusterItems = [];
      const queue = [g.key];
      let qHead = 0;
      visited.add(g.key);

      while (qHead < queue.length) {
        const currKey = queue[qHead++];
        const currG = keyToGroup.get(currKey);
        if (currG) clusterItems.push(currG);

        const neighbors = adj.get(currKey);
        if (neighbors) {
          neighbors.forEach(nKey => {
            if (!visited.has(nKey)) {
              visited.add(nKey);
              queue.push(nKey);
            }
          });
        }
      }

      // Sort items within this cluster using compareGroups
      clusterItems.sort(compareGroups);

      // Unify canonical dup_group_id for multi-item duplicate cluster
      if (clusterItems.length > 1) {
        let canonicalId = clusterItems.find(it => it.dup_group_id)?.dup_group_id;
        if (!canonicalId) {
          canonicalId = `cluster_dup_${clusterItems[0].key.replace(/[^a-zA-Z0-9_-]/g, '_')}`;
        }
        clusterItems.forEach(it => {
          it.dup_group_id = canonicalId;
        });
      }

      clusters.push({
        items: clusterItems,
        isDupCluster: clusterItems.length > 1,
      });
    });

    // 3. Sort clusters amongst themselves by their primary (first) item
    clusters.sort((cA, cB) => compareGroups(cA.items[0], cB.items[0]));

    // 4. Flatten sorted clusters back into modGroups and mark cluster positions
    const sortedModGroups = [];
    clusters.forEach(cluster => {
      cluster.items.forEach((item, idx) => {
        if (cluster.isDupCluster) {
          item.isDupCluster = true;
          item.isDupClusterFirst = (idx === 0);
          item.isDupClusterLast = (idx === cluster.items.length - 1);
        } else {
          item.isDupCluster = false;
          item.isDupClusterFirst = false;
          item.isDupClusterLast = false;
        }
        sortedModGroups.push(item);
      });
    });

    modGroups = sortedModGroups;
    currentModGroups = modGroups;
    rebuildModGroupsIndex(modGroups);
    cachedTableState = { key: tableCacheKey, groups: modGroups };
    } // end cache miss build

    // Pagination Calculation (progressive cap in 'all' mode to prevent browser DOM freeze)
    const totalGroups = modGroups.length;
    const isAllMode = (pageSize === 'all');
    const numPerPage = isAllMode ? Math.max(1, totalGroups) : parseInt(pageSize, 10);
    const totalPages = isAllMode ? 1 : Math.max(1, Math.ceil(totalGroups / numPerPage));
    if (currentPage > totalPages) currentPage = totalPages;
    if (currentPage < 1) currentPage = 1;

    const startIdx = isAllMode ? 0 : (currentPage - 1) * numPerPage;
    const endIdx = isAllMode ? Math.min(totalGroups, allModeLimit) : Math.min(startIdx + numPerPage, totalGroups);
    const visibleGroups = (startIdx === 0 && endIdx === totalGroups) ? modGroups : modGroups.slice(startIdx, endIdx);
    const hasMoreAllRows = isAllMode && endIdx < totalGroups;

    if (modCheckPaginationBar) {
      modCheckPaginationBar.style.display = 'flex';
      renderPaginationControls(startIdx + 1, endIdx, totalGroups, totalPages);
    }

    const rowsHtml = visibleGroups.map((group, vIdx) => {
      const idx = startIdx + vIdx;
      const isSelected = selectedModKeys.has(group.key);
      const isExpanded = expandedModKeys.has(group.key);
      const isMerged = Boolean(group.is_merged);
      const subName = group.submod_name;

      // Defect summary badges
      const defectBadges = [];
      if (group.meshCount > 0) {
        defectBadges.push(`<span class="mod-badge-issue-error" title="${t('modcheck.stat_missing_mesh', {}, 'Без мешей')}">🦴 ${group.meshCount} ${t('modcheck.stat_missing_mesh', {}, 'без меша')}</span>`);
      }
      if (group.texCount > 0) {
        const total = Math.max(group.totalTextures || 0, group.texCount);
        let badgeText = '';
        if (total > 0) {
          badgeText = t('modcheck.badge_missing_tex_detailed', { total, count: group.texCount }, `Текстур: ${total}, не найдено: ${group.texCount}`);
        } else {
          badgeText = `${group.texCount} ${t('modcheck.stat_missing_tex', {}, 'без текстуры')}`;
        }
        const badgeTitle = t('modcheck.badge_missing_tex_tooltip', { total, count: group.texCount }, `Всего текстур: ${total}, не найдено: ${group.texCount}`);
        defectBadges.push(`<span class="mod-badge-issue-error" title="${escapeHtml(badgeTitle)}">🎨 ${escapeHtml(badgeText)}</span>`);
      }
      if (group.conflictCount > 0) {
        defectBadges.push(`<span class="household-duplicate-badge" style="background: rgba(245, 158, 11, 0.22); border: 1px solid rgba(245, 158, 11, 0.5); color: #f59e0b; font-size: 10px; font-weight: 700; padding: 2px 7px; border-radius: 4px;" title="${t('modcheck.stat_conflicts', {}, 'Конфликт ID')}">⚡ ${group.conflictCount} ${t('modcheck.stat_conflicts', {}, 'Конфликт ID')}</span>`);
      }
      if (group.dupCount > 0) {
        defectBadges.push(`<span class="household-duplicate-badge" style="background: rgba(249, 115, 22, 0.22); border: 1px solid rgba(249, 115, 22, 0.5); color: #fb923c; font-size: 10px; font-weight: 700; padding: 2px 7px; border-radius: 4px;">🟠 ${group.dupCount > 1 ? `${group.dupCount} ` : ''}${t('modcheck.badge_duplicate', {}, 'Дубликат')}</span>`);
      }
      if (group.nonTs4Count > 0) {
        defectBadges.push(`<span class="mod-badge-issue-error" style="background: rgba(236, 72, 153, 0.22); border-color: rgba(236, 72, 153, 0.5); color: #f472b6;">🛑 ${t('modcheck.badge_non_ts4', {}, 'Не от Sims 4')}</span>`);
      }
      if (group.corruptCount > 0) {
        defectBadges.push(`<span class="mod-badge-issue-error">📦 ${t('modcheck.tab_corrupt', {}, 'Битый файл')}</span>`);
      }
      if (group.scriptCount > 0) {
        defectBadges.push(`<span class="mod-badge-issue-warn">📜 ${t('modcheck.tab_scripts', {}, 'Скрипт')}</span>`);
      }
      if (group.garbageCount > 0 && group.nonTs4Count === 0) {
        defectBadges.push(`<span class="household-duplicate-badge" style="background: rgba(148, 163, 184, 0.2); border: 1px solid rgba(148, 163, 184, 0.4); color: #94a3b8; font-size: 10px; font-weight: 700; padding: 2px 7px; border-radius: 4px;">🗑️ ${t('modcheck.tab_garbage', {}, 'Мусор')}</span>`);
      }

      // Merged Submod Badge
      const mergedBadge = isMerged
        ? `<span class="mod-badge-submod" title="${t('modcheck.badge_merged', {}, 'Merge-пак')}">📦 ${t('modcheck.badge_merged', {}, 'Merge')}</span>`
        : '';



      const grpAttr = group.dup_group_id ? `data-dup-group-id="${escapeHtml(group.dup_group_id)}"` : '';
      let dupRowCls = (group.dupCount > 0 || group.conflictCount > 0) ? 'save-cc-dup-group-row' : '';
      if (group.isDupCluster) {
        dupRowCls += ' save-cc-dup-group-row';
        if (group.isDupClusterFirst) dupRowCls += ' save-cc-dup-group-first';
        if (group.isDupClusterLast) dupRowCls += ' save-cc-dup-group-last';
      }

      // Problem category text for the group
      const issueCategoryText = group.problemCategoryText || '';

      // Thumbnail rendering for Preview column (specific mod or submod)
      let thumbHtml = '';
      if (group.scriptCount > 0 && !group.hasCasPart && group.objdCount === 0) {
        thumbHtml = `<div class="household-cc-thumb mod-preview-placeholder" style="display:flex;align-items:center;justify-content:center;background:rgba(56,189,248,0.08);border:1px solid rgba(56,189,248,0.25);font-size:24px;border-radius:8px;width:56px;height:56px;margin:0 auto;box-sizing:border-box;" title="${t('modcheck.cat_script', {}, 'Скрипт')}">📜</div>`;
      } else if (group.garbageCount > 0 && !group.hasCasPart && group.objdCount === 0) {
        thumbHtml = `<div class="household-cc-thumb mod-preview-placeholder" style="display:flex;align-items:center;justify-content:center;background:rgba(239,68,68,0.08);border:1px solid rgba(239,68,68,0.25);font-size:24px;border-radius:8px;width:56px;height:56px;margin:0 auto;box-sizing:border-box;" title="${t('modcheck.cat_garbage', {}, 'Мусор')}">🗑️</div>`;
      } else if (group.corruptCount > 0 && !group.hasCasPart && group.objdCount === 0 && !group.file_name.toLowerCase().endsWith('.package')) {
        thumbHtml = `<div class="household-cc-thumb mod-preview-placeholder" style="display:flex;align-items:center;justify-content:center;background:rgba(239,68,68,0.08);border:1px solid rgba(239,68,68,0.25);font-size:24px;border-radius:8px;width:56px;height:56px;margin:0 auto;box-sizing:border-box;" title="${t('modcheck.cat_corrupt', {}, 'Битый файл')}">⚠️</div>`;
      } else {
        const instHexOnly = (group.instanceHex || '').replace(/^0x/i, '');
        let thumbUrl = `/api/package/thumbnail?path=${encodeURIComponent(group.file_path)}`;
        if (group.is_merged && group.submod_name) {
          thumbUrl += `&sub_name=${encodeURIComponent(group.submod_name)}`;
        }
        if (instHexOnly) {
          thumbUrl += `&instance=${encodeURIComponent(instHexOnly)}`;
        }
        const thumbTitle = escapeHtml(subName || group.file_name);
        const tipText = t('modcheck.thumb_click_preview_tip', {}, 'Нажмите для 3D просмотра');
        const fullThumbTitle = `${thumbTitle} — ${tipText}`;
        thumbHtml = `
          <img src="${thumbUrl}"
               class="household-cc-thumb mod-check-table-thumb"
               loading="lazy"
               onerror="this.onerror=null;this.src='/default_thumb.png';"
               alt="preview"
               title="${fullThumbTitle}"
               data-mod-key="${escapeHtml(group.key)}"
               data-thumb-src="${thumbUrl}"
               data-thumb-title="${thumbTitle}"
               style="width: 56px; height: 56px; border-radius: 8px; object-fit: cover; display: block; margin: 0 auto; background: #111; cursor: pointer;">
        `;
      }

      // Size display logic: if merge-pack, submod size first, pack size in parentheses
      let sizeDisplayHtml = '';
      if (group.is_merged) {
        const pkFmt = group.file_size_formatted || (group.file_size ? formatModFileSize(group.file_size) : '');
        const smFmt = group.submod_size_formatted || (group.submod_size ? formatModFileSize(group.submod_size) : '');
        if (smFmt) {
          const packLabel = pkFmt ? ` <span style="opacity: 0.85; font-size: 10.5px;">(${t('modcheck.size_pack_label', {}, 'пак')}: ${escapeHtml(pkFmt)})</span>` : '';
          sizeDisplayHtml = `<span title="${escapeHtml(smFmt)}${pkFmt ? ` (${t('modcheck.size_pack_label', {}, 'пак')}: ${escapeHtml(pkFmt)})` : ''}">💾 <b style="color: #38bdf8;">${escapeHtml(smFmt)}</b>${packLabel}</span><span style="color: #64748b;">•</span>`;
        } else if (pkFmt) {
          sizeDisplayHtml = `<span title="${t('modcheck.size_pack_label', {}, 'пак')}: ${escapeHtml(pkFmt)}">💾 <span style="opacity: 0.85; font-size: 10.5px;">(${t('modcheck.size_pack_label', {}, 'пак')}: ${escapeHtml(pkFmt)})</span></span><span style="color: #64748b;">•</span>`;
        }
      } else if (group.file_size_formatted || group.file_size) {
        const fmt = group.file_size_formatted || formatModFileSize(group.file_size);
        sizeDisplayHtml = `<span>💾 ${escapeHtml(fmt)}</span><span style="color: #64748b;">•</span>`;
      }

      return `
        <tr class="household-cc-row save-cc-main-row mod-main-row ${isExpanded ? 'is-expanded' : ''} ${dupRowCls}" 
            ${grpAttr} 
            data-mod-key="${escapeHtml(group.key)}" 
            data-idx="${idx}" 
            style="cursor: pointer;">
          <td class="mod-check-select-cell" style="width: 36px; text-align: center; vertical-align: middle; cursor: pointer;">
            <input type="checkbox" class="mod-check-group-cb" data-mod-key="${escapeHtml(group.key)}" ${isSelected ? 'checked' : ''} style="cursor: pointer;">
          </td>
          <td class="household-col-thumb" data-mod-key="${escapeHtml(group.key)}" style="width: 60px; text-align: center; vertical-align: middle; padding: 4px 2px; cursor: pointer;">
            ${thumbHtml}
          </td>
          <td class="household-col-name-cell">
            <div class="household-cc-title-wrap" style="display: flex; align-items: center; gap: 8px; width: 100%; min-width: 0;">
              <span class="save-cc-chevron mod-expand-chevron" title="${t('modcheck.click_to_expand', {}, 'Нажмите, чтобы развернуть список проблемных элементов')}">▶</span>
              ${mergedBadge}
              ${(() => {
                const isIntra = group.is_merged && group.dup_target_file && (normPath(group.dup_target_file) === normPath(group.file_path));
                if (isIntra) {
                  return `<span class="mod-issue-badge mod-intra-dup-badge" style="background: rgba(249, 115, 22, 0.2); color: #fb923c; border: 1px solid rgba(249, 115, 22, 0.45); font-weight: 600;" title="${t('modcheck.badge_intra_dup_title', {}, 'Внутрипакетный дубликат: копии этого подмода находятся внутри одного и того же merge-пакета')}">🔄 ${t('modcheck.badge_intra_dup', {}, 'Дубликат в паке')}</span>`;
                }
                return '';
              })()}
              ${subName ? `
                <span class="household-cc-name-text" title="${escapeHtml(subName)} (в ${escapeHtml(group.file_name)})">
                  <span style="font-weight: 700; color: #38bdf8;">${escapeHtml(subName)}</span>
                  <span style="font-size: 11px; color: var(--text-muted); margin-left: 4px;">(в ${escapeHtml(group.file_name)})</span>
                </span>
              ` : `
                <span class="household-cc-name-text" style="font-weight: 700;" title="${escapeHtml(group.file_name)}">${escapeHtml(group.file_name)}</span>
              `}
              <div class="mod-badges-right-wrap" style="display: inline-flex; align-items: center; gap: 6px; margin-left: auto; flex-shrink: 0;">
                ${defectBadges.join(' ')}
                ${(group.is_config_file || (group.issues && group.issues.some(i => i.is_config_file))) ? `<span class="mod-issue-badge" style="background: rgba(168, 85, 247, 0.2); color: #c084fc; border: 1px solid rgba(168, 85, 247, 0.4);" title="${t('modcheck.badge_config_title', {}, 'Файл конфигурации/настроек мода')}">🔒 ${t('modcheck.badge_config', {}, 'Конфиг')}</span>` : ''}
                <span class="mod-issue-count-pill" title="${t('modcheck.click_to_expand', {}, 'Нажмите, чтобы развернуть список проблемных элементов')}">
                  ⚠️ ${group.issues.length}
                </span>
                ${activeTab === 'ignored' ? `
                  <button type="button" class="btn-secondary btn-unignore-mod" data-mod-key="${escapeHtml(group.key)}" style="padding: 2px 8px; font-size: 10.5px; border-radius: 4px; color: #22c55e; border-color: rgba(34, 197, 94, 0.4); background: rgba(34, 197, 94, 0.08); display: inline-flex; align-items: center; gap: 4px; cursor: pointer;" title="${t('modcheck.btn_unignore_title', {}, 'Вернуть мод в общий список проблем')}">
                    <span>↩️</span> <span>${t('modcheck.btn_unignore', {}, 'Вернуть')}</span>
                  </button>
                ` : ''}
              </div>
            </div>
            <div class="household-cc-subrow" style="font-size: 11px; color: var(--text-muted); margin-top: 4px; display: flex; align-items: center; gap: 8px; flex-wrap: wrap;">
              ${sizeDisplayHtml}
              <span style="font-family: monospace; color: var(--accent-cyan); display: inline-flex; align-items: center; gap: 4px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 480px;" title="${escapeHtml(group.file_path)}">
                <span>📁</span> ${escapeHtml(group.file_path)}
              </span>
              ${group.dup_target_file ? (() => {
                const isConflictContext = (activeTab === 'conflict' || activeTab === 'script_issue' || ((group.conflictCount > 0 || group.scriptCount > 0) && group.dupCount === 0));
                const partnerLabelText = isConflictContext
                  ? t('modcheck.conflict_partner_file', {}, 'Файл-конфликт:')
                  : t('modcheck.dup_partner_file', {}, 'Файл-дубликат:');
                const pFile = group.dup_target_file || '';
                const pSub = group.dup_target_submod || '';
                const pRawName = group.dup_target_name || '';
                const pFileBase = pFile ? pFile.split(/[\\/]/).pop() : '';
                const isMergedPartner = Boolean(group.dup_target_is_merged || pSub || isMergePackFile(pFile));
                const isIntraInSubrow = (pFile && normPath(pFile) === normPath(group.file_path));
                const displayPartner = isIntraInSubrow
                  ? `${pSub || pRawName} (${t('modcheck.in_same_pack', {}, 'в этом же паке')})`
                  : ((pSub && pFile && !pRawName.includes(' (в '))
                    ? `${pSub} (в ${pFileBase})`
                    : (pRawName || pFileBase || pFile));
                return `
                <span style="color: #64748b;">•</span>
                <span class="mod-issue-partner-badge-wrap"
                      data-partner-file="${escapeHtml(pFile)}"
                      data-partner-name="${escapeHtml(pRawName || displayPartner)}"
                      data-partner-is-merged="${isMergedPartner}"
                      data-partner-submod="${escapeHtml(pSub)}"
                      data-partner-instance="${escapeHtml(group.instanceHex || '')}"
                      title="${escapeHtml((pFile || displayPartner) + ' — ' + t('modcheck.partner_ctx_hint', {}, 'Правый клик: меню действий / просмотр'))}">
                  <span>🔄</span> <span class="mod-issue-partner-label">${partnerLabelText}</span>
                  <code class="mod-issue-partner-badge">
                    <span>${isMergedPartner ? '📦' : (group.objdCount > 0 ? '🛋️' : '👗')}</span>
                    <span>${escapeHtml(displayPartner)}</span>
                  </code>
                </span>
                `;
              })() : ''}
            </div>
          </td>
          <td style="width: 170px; font-size: 11.5px; color: var(--text-main); font-weight: 500; vertical-align: middle; line-height: 1.4;" title="${escapeHtml(issueCategoryText)}">
            ${escapeHtml(issueCategoryText)}
          </td>
        </tr>
        <tr class="save-cc-expand-row mod-expand-row" id="modExpandRow_${idx}" ${grpAttr} data-mod-key="${escapeHtml(group.key)}" data-loaded="${isExpanded ? '1' : '0'}" style="${isExpanded ? 'display: table-row;' : 'display: none;'}">${isExpanded ? buildExpandRowInnerHtml(group) : ''}</tr>
      `;
    }).join('');

    const sortTooltip = t('household.sort_tooltip', {}, 'Нажмите для сортировки');
    const loadMoreHtml = hasMoreAllRows
      ? `<div class="modcheck-load-more-wrap" style="padding: 12px 16px; display: flex; justify-content: center;">
           <button type="button" class="btn-secondary" id="btnModCheckLoadMore" style="padding: 8px 18px; font-size: 12.5px; font-weight: 600; border-radius: 8px; color: #38bdf8; border-color: rgba(56, 189, 248, 0.35); background: rgba(56, 189, 248, 0.08); cursor: pointer;">
             ${escapeHtml(t('modcheck.btn_load_more_rows', { step: ALL_MODE_STEP, shown: endIdx, total: totalGroups }, `Показать ещё ${ALL_MODE_STEP} (показано ${endIdx} из ${totalGroups})`))}
           </button>
         </div>`
      : '';

    modCheckerTableWrapper.innerHTML = `
      <div class="household-cc-table-wrap">
        ${activeTab === 'all' ? `
          <div class="modcheck-all-tab-banner">
            <span style="font-size: 18px; line-height: 1; flex-shrink: 0;">ℹ️</span>
            <div>
              <b data-i18n="modcheck.all_tab_banner_title">${t('modcheck.all_tab_banner_title', {}, 'Примечание:')}</b>
              <span data-i18n="modcheck.all_tab_banner_text">${t('modcheck.all_tab_banner_text', {}, 'В этой вкладке показаны дефекты модов (дубликаты, отсутствие мешей и текстур, битые файлы, мусор). Конфликты ID и скрипты скрыты во избежание случайного удаления рабочих файлов — их можно проверить в отдельных вкладках «Конфликты ID» и «Скрипты».')}</span>
            </div>
          </div>
        ` : ''}
        ${activeTab === 'script_issue' ? `
          <div class="modcheck-scripts-table-banner">
            <span style="font-size: 20px; line-height: 1; flex-shrink: 0;">⚠️</span>
            <div>
              <b data-i18n="modcheck.scripts_table_banner_title">${t('modcheck.scripts_table_banner_title', {}, 'Внимание:')}</b>
              <span data-i18n="modcheck.scripts_table_banner_desc">${t('modcheck.scripts_table_banner_desc', {}, 'В этом разделе без знания дела ничего не удаляйте! Конфликты скриптов не значат поломку: автор мог намеренно использовать общую библиотеку.')}</span>
            </div>
          </div>
        ` : ''}
        <table class="household-cc-table household-overview-cc-table save-cc-table-full">
          <thead>
            <tr>
              <th class="mod-check-select-cell" style="width: 36px; text-align: center; cursor: pointer;">
                <input type="checkbox" id="modCheckSelectAllCb" title="Выбрать все" style="cursor: pointer;">
              </th>
              <th class="household-col-thumb" style="width: 60px; text-align: center;">
                <span>${t('modcheck.col_preview', {}, 'Превью')}</span>
              </th>
              <th class="sortable-th ${sortCol === 'name' ? 'active-sort' : ''}" data-mod-sort="name" title="${sortTooltip}">
                <span>${t('modcheck.col_item', {}, 'Элемент и файл')}</span>
                <span class="sort-indicator">${sortCol === 'name' ? (sortDir === 'asc' ? '▲' : '▼') : '↕'}</span>
              </th>
              <th class="sortable-th ${sortCol === 'type' ? 'active-sort' : ''}" data-mod-sort="type" style="width: 170px;" title="${sortTooltip}">
                <span>${t('modcheck.col_issue', {}, 'Проблема')}</span>
                <span class="sort-indicator">${sortCol === 'type' ? (sortDir === 'asc' ? '▲' : '▼') : '↕'}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            ${rowsHtml}
          </tbody>
        </table>
        ${loadMoreHtml}
      </div>
    `;

    lastHoveredDupGroupId = '';
    lastRenderedPageKey = `${tableCacheKey}|${currentPage}|${pageSize}|${isAllMode ? allModeLimit : ''}|${expandedModKeys.size}|${selectedModKeys.size}`;
  }

  function buildExpandRowInnerHtml(group) {
    if (!group) return '';
    const elementsCardsHtml = (group.issues || []).map(iss => {
      let cardBorderCls = '';
      let cardIcon = '⚠️';
      const isObjd = Boolean(iss.resource_type && iss.resource_type.includes('OBJD'));
      if (iss.type === 'missing_mesh') {
        cardBorderCls = 'is-mesh';
        cardIcon = '🦴';
      } else if (iss.type === 'missing_texture') {
        cardBorderCls = 'is-tex';
        cardIcon = '🎨';
      } else if (iss.is_collision) {
        cardBorderCls = 'is-conflict';
        cardIcon = '⚡';
      } else if (iss.type === 'duplicate') {
        cardBorderCls = 'is-dup';
        cardIcon = '🟠';
      } else if (iss.type === 'non_ts4' || iss.resource_type === 'Non-TS4') {
        cardBorderCls = 'is-non-ts4';
        cardIcon = '🛑';
      } else if (iss.type === 'corrupt') {
        cardBorderCls = 'is-corrupt';
        cardIcon = '📦';
      } else if (iss.type === 'script_issue') {
        cardBorderCls = 'is-script';
        cardIcon = '📜';
      } else if (iss.type === 'garbage') {
        cardBorderCls = 'is-garbage';
        cardIcon = '🗑️';
      }

      const partName = iss.cas_part_name || iss.item_name;
      const keyVal = iss.missing_key || iss.instance_hex;
      const partnerFile = iss.dup_target_file || group.dup_target_file || '';
      const rawPartnerName = iss.dup_target_name || group.dup_target_name || '';
      const partnerIsMerged = Boolean(iss.dup_target_is_merged || group.dup_target_is_merged || iss.dup_target_submod || group.dup_target_submod || isMergePackFile(partnerFile));
      const partnerSubmod = iss.dup_target_submod || group.dup_target_submod || (partnerIsMerged && rawPartnerName && partnerFile && !rawPartnerName.toLowerCase().endsWith('.package') && !rawPartnerName.includes(' (в ') ? rawPartnerName : '');
      const partnerInstance = iss.instance_hex || iss.missing_key || group.instanceHex || '';
      const partnerFileBase = partnerFile ? partnerFile.split(/[\\/]/).pop() : '';
      const isIntraPartnerCard = Boolean(partnerFile && normPath(partnerFile) === normPath(group.file_path));
      const itemPartner = isIntraPartnerCard
        ? `${partnerSubmod || rawPartnerName} (${t('modcheck.in_same_pack', {}, 'в этом же паке')})`
        : ((partnerSubmod && partnerFile && !rawPartnerName.includes(' (в '))
          ? `${partnerSubmod} (в ${partnerFileBase})`
          : (rawPartnerName || partnerFileBase || partnerFile));
      const partnerName = rawPartnerName || itemPartner;

      let searchOnlineBtn = '';
      if (iss.type === 'missing_mesh') {
        const rawModName = iss.submod_name || group.submod_name || group.file_name || iss.file_name || '';
        const cleanModName = rawModName
          .replace(/\.package(off)?$/i, '')
          .replace(/[\s_]+package$/i, '')
          .trim();
        const cleanQ = cleanModName || (partName ? partName.replace(/0x[0-9a-fA-F]+/g, '').trim() : '');
        if (cleanQ) {
          searchOnlineBtn = `
            <button type="button" class="btn-secondary btn-check-search-online" data-query="${escapeHtml(cleanQ)}" style="padding: 2px 7px; font-size: 10px; border-radius: 4px; color: #38bdf8; border-color: rgba(56, 189, 248, 0.35); display: inline-flex; align-items: center; gap: 4px; margin-left: auto;" title="${t('modcheck.action_search_mesh_title', {}, 'Найти страницу мода в Google')}">
              <span>🌐</span> <span>${t('modcheck.action_search_mesh', {}, 'Искать меш')}</span>
            </button>
          `;
        }
      }

      return `
        <div class="mod-issue-card ${cardBorderCls}">
          <div class="mod-issue-card-header">
            <span style="font-size: 13px;">${cardIcon}</span>
            <span class="mod-issue-card-title">${escapeHtml(iss.title)}</span>
            ${partName ? `<span class="mod-issue-hex" style="color: ${isObjd ? '#fb923c' : '#38bdf8'}; background: ${isObjd ? 'rgba(249, 115, 22, 0.12)' : 'rgba(56, 189, 248, 0.12)'};" title="${isObjd ? 'Object (OBJD)' : 'CAS Part'}">${isObjd ? '🛋️' : '👗'} ${escapeHtml(partName)}</span>` : ''}
            ${searchOnlineBtn}
            <button type="button" class="btn-secondary btn-ignore-mod" data-mod-key="${escapeHtml(group.key)}" style="padding: 2px 7px; font-size: 10px; border-radius: 4px; color: #94a3b8; border-color: rgba(255, 255, 255, 0.2); display: inline-flex; align-items: center; gap: 4px; margin-left: ${searchOnlineBtn ? '6px' : 'auto'};" title="${t('modcheck.ctx_ignore_issue', {}, 'Игнорировать / В белый список')}">
              <span>🛡️</span> <span>${t('modcheck.ctx_ignore_issue', {}, 'В белый список')}</span>
            </button>
            <span style="font-size: 10.5px; font-weight: 600; color: var(--text-muted); margin-left: 8px;">${escapeHtml(iss.resource_type || '')}</span>
          </div>
          <div class="mod-issue-card-details">
            ${escapeHtml(iss.details)}
          </div>
          ${itemPartner ? `
            <div class="mod-issue-partner-row" style="margin-top: 5px; font-size: 11px; display: flex; align-items: center; justify-content: space-between; gap: 6px; flex-wrap: wrap;">
              <div style="display: flex; align-items: center; gap: 6px;">
                <span>🔄</span>
                <span class="mod-issue-partner-label">${(iss.type === 'script_issue' || iss.is_collision) ? t('modcheck.script_conflict_with_label', {}, 'Конфликт с модом:') : t('modcheck.dup_with_label', {}, 'Совпадает с модом:')}</span>
                <span class="mod-issue-partner-badge-wrap"
                      data-partner-file="${escapeHtml(partnerFile)}"
                      data-partner-submod-index="${iss.dup_target_submod_index !== undefined && iss.dup_target_submod_index !== null ? iss.dup_target_submod_index : ''}"
                      data-partner-name="${escapeHtml(partnerName)}"
                      data-partner-is-merged="${partnerIsMerged}"
                      data-partner-submod="${escapeHtml(partnerSubmod)}"
                      data-partner-instance="${escapeHtml(partnerInstance)}"
                      title="${escapeHtml((partnerFile || partnerName) + ' — ' + t('modcheck.partner_ctx_hint', {}, 'Правый клик: меню действий / просмотр'))}">
                  <code class="mod-issue-partner-badge">
                    <span>${partnerIsMerged ? '📦' : (isObjd ? '🛋️' : '👗')}</span>
                    <span>${escapeHtml(itemPartner)}</span>
                  </code>
                </span>
              </div>
              ${iss.type === 'duplicate' && partnerFile ? `
                <button type="button" class="btn-secondary btn-delete-dup-partner"
                        data-parent-mod-key="${escapeHtml(group.key)}"
                        data-partner-file="${escapeHtml(partnerFile)}"
                        data-partner-submod-index="${iss.dup_target_submod_index !== undefined && iss.dup_target_submod_index !== null ? iss.dup_target_submod_index : ''}"
                        data-partner-is-merged="${partnerIsMerged}"
                        data-partner-submod="${escapeHtml(partnerSubmod)}"
                        data-partner-name="${escapeHtml(partnerName)}"
                        style="padding: 2px 8px; font-size: 10.5px; border-radius: 4px; color: #ef4444; border-color: rgba(239, 68, 68, 0.35); background: rgba(239, 68, 68, 0.08); display: inline-flex; align-items: center; gap: 4px; cursor: pointer;"
                        title="${escapeHtml(t('modcheck.delete_dup_partner_title', {}, 'Удалить эту найденную копию-дубликат'))}">
                  <span>🗑️</span> <span>${t('modcheck.delete_dup_partner_btn', {}, 'Удалить дубликат')}</span>
                </button>
              ` : ''}
            </div>
          ` : ''}
          ${keyVal ? `
            <div class="mod-issue-card-key" data-copy-key="${escapeHtml(keyVal)}" title="${t('modcheck.copy_key_title', {}, 'Нажмите, чтобы скопировать ID в буфер обмена')}">
              <span style="font-size: 11px; color: var(--text-muted);">🔑 ${t('modcheck.col_key', {}, 'Ресурс')}:</span>
              <code>${escapeHtml(keyVal)}</code>
              <span class="mod-copy-hint" style="font-size: 10px; color: var(--accent-cyan); opacity: 0.85;">📋 (скопировать)</span>
            </div>
          ` : ''}
        </div>
      `;
    }).join('');

    return `
      <td colspan="4" class="save-cc-expand-cell" style="padding: 0 0 10px 0;">
        <div class="save-cc-expand-wrapper" style="padding: 12px 16px; background: rgba(0, 0, 0, 0.3); border-radius: 8px; margin: 2px 10px 8px 36px; border: 1px solid rgba(255, 255, 255, 0.08); box-shadow: inset 0 2px 8px rgba(0, 0, 0, 0.35);">
          <div style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; padding-bottom: 6px; border-bottom: 1px solid rgba(255, 255, 255, 0.07);">
            <div style="font-size: 12.5px; font-weight: 700; color: var(--accent-cyan, #00f2fe); display: flex; align-items: center; gap: 6px;">
              <span>🔍</span>
              <span>${t('modcheck.expand_title', { count: (group.issues || []).length }, `Список проблемных элементов (${(group.issues || []).length}):`)}</span>
            </div>
            <div style="font-size: 11px; color: var(--text-muted); font-family: monospace;">
              ${escapeHtml(group.submod_name || group.file_name)}
            </div>
          </div>
          <div class="mod-issue-items-list">
            ${elementsCardsHtml}
          </div>
        </div>
      </td>
    `;
  }

  function renderPaginationControls(startIdx, endIdx, totalCount, totalPages) {
    if (!modCheckPaginationInfo || !modCheckPageNumbers) return;

    modCheckPaginationInfo.textContent = t(
      'modcheck.pagination_info',
      { from: startIdx, to: endIdx, total: totalCount },
      `Показано ${startIdx}–${endIdx} из ${totalCount}`
    );

    if (btnModCheckPagePrev) {
      btnModCheckPagePrev.disabled = (currentPage <= 1);
    }
    if (btnModCheckPageNext) {
      btnModCheckPageNext.disabled = (currentPage >= totalPages);
    }

    if (pageSize === 'all' || totalPages <= 1) {
      modCheckPageNumbers.innerHTML = '';
      if (btnModCheckPagePrev) btnModCheckPagePrev.style.display = 'none';
      if (btnModCheckPageNext) btnModCheckPageNext.style.display = 'none';
      return;
    } else {
      if (btnModCheckPagePrev) btnModCheckPagePrev.style.display = 'inline-flex';
      if (btnModCheckPageNext) btnModCheckPageNext.style.display = 'inline-flex';
    }

    let pagesToRender = [];
    if (totalPages <= 7) {
      for (let i = 1; i <= totalPages; i++) pagesToRender.push(i);
    } else {
      pagesToRender.push(1);
      if (currentPage > 3) pagesToRender.push('...');
      const start = Math.max(2, currentPage - 1);
      const end = Math.min(totalPages - 1, currentPage + 1);
      for (let i = start; i <= end; i++) {
        if (!pagesToRender.includes(i)) pagesToRender.push(i);
      }
      if (currentPage < totalPages - 2) pagesToRender.push('...');
      if (!pagesToRender.includes(totalPages)) pagesToRender.push(totalPages);
    }

    modCheckPageNumbers.innerHTML = pagesToRender.map(p => {
      if (p === '...') {
        return `<span class="page-num-ellipsis">…</span>`;
      }
      const isActive = p === currentPage;
      return `<button type="button" class="btn-page-num ${isActive ? 'active' : ''}" data-page="${p}">${p}</button>`;
    }).join('');

    modCheckPageNumbers.querySelectorAll('.btn-page-num').forEach(btn => {
      btn.addEventListener('click', () => {
        const pNum = parseInt(btn.dataset.page, 10);
        if (pNum && pNum !== currentPage) {
          currentPage = pNum;
          renderTable();
          if (modCheckerTableWrapper) modCheckerTableWrapper.scrollTop = 0;
        }
      });
    });
  }

  function getModItemKey(item) {
    if (!item) return '';
    if (typeof item === 'string') return item;
    if (item.key) return item.key;
    const fp = item.file_path || '';
    const isMerged = Boolean(item.is_merged || item.submod_name || item.resource_type === 'Merged Submod');
    if (isMerged && item.submod_name) {
      const sIdx = (item.submod_index !== undefined && item.submod_index !== null && String(item.submod_index) !== '')
        ? parseInt(item.submod_index, 10)
        : null;
      if (sIdx !== null) {
        return `${fp}:::${item.submod_name}:::sub_${sIdx}`;
      }
      return `${fp}:::${item.submod_name}`;
    }
    return fp;
  }

  function removeDeletedItemsBatchFromState(items) {
    if (!Array.isArray(items) || items.length === 0) return;
    if (items.length === 1) {
      const it = items[0];
      removeDeletedItemFromState(it.file_path, it.submod_name, it.submod_index);
      return;
    }

    const delStandalonePaths = new Set();
    const delSubEntries = [];
    const delSubKeySet = new Set();

    items.forEach(it => {
      const fp = it.file_path;
      if (!fp) return;
      const nPath = normPath(fp);
      const subName = it.submod_name || null;
      const normSub = subName ? subName.toLowerCase().trim() : null;
      const sIdx = (it.submod_index !== undefined && it.submod_index !== null && String(it.submod_index) !== '') ? parseInt(it.submod_index, 10) : null;
      const targetKey = normSub ? (sIdx !== null ? `${nPath}:::${normSub}:::sub_${sIdx}` : `${nPath}:::${normSub}`) : nPath;

      deletedModKeys.add(targetKey);
      deletedModKeys.add(fp);
      if (normSub) {
        deletedModKeys.add(`${nPath}:::${normSub}`);
        delSubEntries.push({ nPath, normSub, sIdx });
        delSubKeySet.add(sIdx !== null ? `${nPath}:::${normSub}:::sub_${sIdx}` : `${nPath}:::${normSub}`);
        if (lastMergedSubmods > 0) lastMergedSubmods = Math.max(0, lastMergedSubmods - 1);
      } else {
        deletedModPaths.add(nPath);
        delStandalonePaths.add(nPath);
        if (lastTotalFiles > 0) lastTotalFiles = Math.max(0, lastTotalFiles - 1);
      }
      modInfoCache.delete(nPath);

      selectedModKeys.delete(targetKey);
      selectedModKeys.delete(fp);
      if (normSub) selectedModKeys.delete(`${fp}:::${subName}`);
    });

    const delSubByFile = new Map();
    delSubEntries.forEach(e => {
      let arr = delSubByFile.get(e.nPath);
      if (!arr) { arr = []; delSubByFile.set(e.nPath, arr); }
      arr.push(e);
    });

    const matchesDeletedTarget = (pathRaw, subRaw, idxRaw) => {
      if (!pathRaw) return false;
      const np = normPath(pathRaw);
      if (delStandalonePaths.has(np)) return true;
      const entries = delSubByFile.get(np);
      if (!entries) return false;
      const sn = (subRaw || '').toLowerCase().trim();
      const idx = (idxRaw !== undefined && idxRaw !== null && idxRaw !== '') ? parseInt(idxRaw, 10) : null;
      for (let j = 0; j < entries.length; j++) {
        const e = entries[j];
        if (!sn || e.normSub === sn) {
          if (e.sIdx === null || idx === null || e.sIdx === idx) return true;
        }
      }
      return false;
    };

    const affectedGroupIds = new Set();
    const surviving = [];
    const arr = currentIssues || [];
    for (let i = 0; i < arr.length; i++) {
      const iss = arr[i];
      const issPath = normPath(iss.file_path);
      let isDirect = delStandalonePaths.has(issPath);
      if (!isDirect && iss.submod_name && delSubByFile.has(issPath)) {
        const issSub = iss.submod_name.toLowerCase().trim();
        const issIdx = (iss.submod_index !== undefined && iss.submod_index !== null) ? parseInt(iss.submod_index, 10) : null;
        const entries = delSubByFile.get(issPath);
        for (let j = 0; j < entries.length; j++) {
          const e = entries[j];
          if (e.normSub === issSub && (e.sIdx === null || issIdx === null || e.sIdx === issIdx)) {
            isDirect = true;
            break;
          }
        }
      }
      if (isDirect) {
        if (iss.dup_group_id) affectedGroupIds.add(iss.dup_group_id);
      } else {
        surviving.push(iss);
        if (iss.dup_target_file && iss.dup_group_id && matchesDeletedTarget(iss.dup_target_file, iss.dup_target_submod || iss.dup_target_name, iss.dup_target_submod_index)) {
          affectedGroupIds.add(iss.dup_group_id);
        }
      }
    }

    let remainingIssues = surviving;
    if (affectedGroupIds.size > 0) {
      const grpMap = new Map();
      for (let i = 0; i < remainingIssues.length; i++) {
        const iss = remainingIssues[i];
        if (iss.dup_group_id && affectedGroupIds.has(iss.dup_group_id)) {
          let gArr = grpMap.get(iss.dup_group_id);
          if (!gArr) { gArr = []; grpMap.set(iss.dup_group_id, gArr); }
          gArr.push(iss);
        }
      }
      const soloGroups = new Set();
      grpMap.forEach((grpIssues, grpId) => {
        const distinctEntities = new Set();
        for (let i = 0; i < grpIssues.length; i++) {
          distinctEntities.add(normPath(getModItemKey(grpIssues[i])));
        }
        if (distinctEntities.size <= 1) {
          soloGroups.add(grpId);
        } else {
          for (let i = 0; i < grpIssues.length; i++) {
            const it = grpIssues[i];
            if (it.dup_target_file && matchesDeletedTarget(it.dup_target_file, it.dup_target_submod || it.dup_target_name, it.dup_target_submod_index)) {
              const myKey = normPath(getModItemKey(it));
              const other = grpIssues.find(o => normPath(getModItemKey(o)) !== myKey);
              if (other) {
                it.dup_target_file = other.file_path;
                it.dup_target_name = other.submod_name || other.file_name;
                it.dup_target_is_merged = Boolean(other.is_merged);
                it.dup_target_submod = other.submod_name || null;
                it.dup_target_submod_index = other.submod_index !== undefined ? other.submod_index : null;
              }
            }
          }
        }
      });
      if (soloGroups.size > 0) {
        remainingIssues = remainingIssues.filter(it => !it.dup_group_id || !soloGroups.has(it.dup_group_id));
      }
    }

    currentIssues = remainingIssues;
    rebuildIssueIndexes();
    invalidateModCheckTableCache();
    updateBatchDeleteButton();
    recalculateStatsFromIssues(lastStats);
    updateSubToolbar();
    renderTable();
  }

  function removeDeletedItemFromState(filePath, submodName, submodIndex) {
    if (!filePath) return;
    const nPath = normPath(filePath);
    const normSub = submodName ? submodName.toLowerCase().trim() : null;
    const sIdx = (submodIndex !== undefined && submodIndex !== null && String(submodIndex) !== '') ? parseInt(submodIndex, 10) : null;
    const targetKey = normSub ? (sIdx !== null ? `${nPath}:::${normSub}:::sub_${sIdx}` : `${nPath}:::${normSub}`) : nPath;

    deletedModKeys.add(targetKey);
    deletedModKeys.add(filePath);
    if (normSub) {
      deletedModKeys.add(`${nPath}:::${normSub}`);
    }
    if (!normSub) {
      deletedModPaths.add(nPath);
    }
    modInfoCache.delete(nPath);

    // 1. Identify issues to remove directly
    const affectedGroupIds = new Set();
    const toRemoveIndices = new Set();

    (currentIssues || []).forEach((iss, idx) => {
      const issPath = normPath(iss.file_path);
      const issSub = iss.submod_name ? iss.submod_name.toLowerCase().trim() : null;
      const issIdx = (iss.submod_index !== undefined && iss.submod_index !== null) ? parseInt(iss.submod_index, 10) : null;
      
      let isDirectMatch = (issPath === nPath) && (!normSub || issSub === normSub);
      if (isDirectMatch && sIdx !== null && issIdx !== null) {
        if (issIdx !== sIdx) isDirectMatch = false;
      }

      if (isDirectMatch) {
        toRemoveIndices.add(idx);
        if (iss.dup_group_id) affectedGroupIds.add(iss.dup_group_id);
      } else if (iss.dup_target_file && normPath(iss.dup_target_file) === nPath) {
        const targetSub = (iss.dup_target_submod || iss.dup_target_name || '').toLowerCase().trim();
        const tgtIdx = (iss.dup_target_submod_index !== undefined && iss.dup_target_submod_index !== null) ? parseInt(iss.dup_target_submod_index, 10) : null;
        let isTargetMatch = (!normSub || targetSub === normSub);
        if (isTargetMatch && sIdx !== null && tgtIdx !== null) {
          if (tgtIdx !== sIdx) isTargetMatch = false;
        }
        if (isTargetMatch) {
          if (iss.dup_group_id) affectedGroupIds.add(iss.dup_group_id);
        }
      }
    });

    // 2. Filter out directly deleted issues
    let remainingIssues = (currentIssues || []).filter((_, idx) => !toRemoveIndices.has(idx));

    // 3. Clean up affected duplicate / conflict groups
    if (affectedGroupIds.size > 0) {
      affectedGroupIds.forEach(grpId => {
        const grpIssues = remainingIssues.filter(i => i.dup_group_id === grpId);
        const distinctEntities = new Set(grpIssues.map(i => normPath(getModItemKey(i))));

        if (distinctEntities.size <= 1) {
          // If only 1 mod remains, it is no longer a duplicate or conflict! Remove from remaining.
          remainingIssues = remainingIssues.filter(i => i.dup_group_id !== grpId);
        } else {
          // Multi-duplicate: update any issue that pointed to deleted target
          grpIssues.forEach(i => {
            if (normPath(i.dup_target_file) === nPath) {
              const targetSub = (i.dup_target_submod || i.dup_target_name || '').toLowerCase().trim();
              const tgtIdx = (i.dup_target_submod_index !== undefined && i.dup_target_submod_index !== null) ? parseInt(i.dup_target_submod_index, 10) : null;
              let isTargetMatch = (!normSub || targetSub === normSub);
              if (isTargetMatch && sIdx !== null && tgtIdx !== null) {
                if (tgtIdx !== sIdx) isTargetMatch = false;
              }
              if (isTargetMatch) {
                const myKey = normPath(getModItemKey(i));
                const other = grpIssues.find(o => normPath(getModItemKey(o)) !== myKey);
                if (other) {
                  i.dup_target_file = other.file_path;
                  i.dup_target_name = other.submod_name || other.file_name;
                  i.dup_target_is_merged = Boolean(other.is_merged);
                  i.dup_target_submod = other.submod_name || null;
                  i.dup_target_submod_index = other.submod_index !== undefined ? other.submod_index : null;
                }
              }
            }
          });
        }
      });
    }

    currentIssues = remainingIssues;
    rebuildIssueIndexes();
    invalidateModCheckTableCache();

    // Deselect from batch selection
    selectedModKeys.delete(targetKey);
    selectedModKeys.delete(filePath);
    if (normSub) {
      selectedModKeys.delete(`${filePath}:::${submodName}`);
    }
    updateBatchDeleteButton();

    if (!normSub && lastTotalFiles > 0) {
      lastTotalFiles = Math.max(0, lastTotalFiles - 1);
    }
    if (normSub && lastMergedSubmods > 0) {
      lastMergedSubmods = Math.max(0, lastMergedSubmods - 1);
    }

    recalculateStatsFromIssues(lastStats);
    updateSubToolbar();
    renderTable();
  }

  function openModPreview(targetMod) {
    if (!targetMod || !targetMod.file_path) return;

    const targetKey = targetMod.key || (targetMod.is_merged && targetMod.submod_name ? `${targetMod.file_path}:::${targetMod.submod_name}` : targetMod.file_path);
    if (deletedModKeys.has(targetKey) || (!targetMod.is_merged && deletedModPaths.has(normPath(targetMod.file_path)))) {
      if (window.showToast) window.showToast(t('modcheck.err_file_deleted', {}, 'Этот файл уже был удален с диска'), 'warning');
      return;
    }

    const nPath = normPath(targetMod.file_path);
    const cached = modInfoCache.get(nPath);
    const isMerged = Boolean(
      targetMod.is_merged || 
      targetMod.submod_name || 
      cached?.isMerged ||
      isMergePackFile(targetMod.file_path) || 
      (targetMod.file_name || '').toLowerCase().includes('.merge.package') || 
      (targetMod.file_path || '').toLowerCase().includes('.merge.package')
    );

    const fLow = (targetMod.file_name || targetMod.file_path || '').toLowerCase();
    const isLikelyPose = !isMerged && (Boolean(cached?.isPose) || fLow.includes('pose') || fLow.includes('anim') || fLow.includes('clip'));
    const isLikelyStbl = !isMerged && (Boolean(cached?.isStbl) || fLow.includes('stbl') || fLow.includes('translation') || fLow.includes('strings'));

    const itemToPreview = {
      relPath: targetMod.file_path,
      isMerged: isMerged,
      subModName: targetMod.submod_name || '',
      instanceHex: targetMod.instanceHex || targetMod.instance_hex || '',
      isPose: !isMerged && (Boolean(cached?.isPose) || isLikelyPose),
      isStbl: !isMerged && (Boolean(cached?.isStbl) || isLikelyStbl)
    };

    if (typeof window.previewPackageMod === 'function') {
      window.previewPackageMod(itemToPreview);
    } else if (typeof window.previewHouseholdMod === 'function') {
      window.previewHouseholdMod(itemToPreview);
    } else if (typeof window.openPackage3DPreviewModal === 'function') {
      fetch(`/api/package/info?path=${encodeURIComponent(itemToPreview.relPath)}`)
        .then(r => r.json())
        .then(info => {
          if (info.error) {
            if (window.showToast) window.showToast(info.error, 'error');
          } else if (info.isMerged && typeof window.openMergeModal === 'function') {
            let targetIdx = 0;
            if (info.mergeData && itemToPreview.subModName) {
              const normSub = (itemToPreview.subModName || '').toLowerCase().replace(/\.package$/i, '').trim();
              const fIdx = info.mergeData.findIndex(sub => (sub.name || '').toLowerCase().replace(/\.package$/i, '').trim() === normSub);
              if (fIdx >= 0) targetIdx = fIdx;
            }
            window.openMergeModal(info, itemToPreview.relPath, targetIdx, true);
          } else {
            window.openPackage3DPreviewModal(info, itemToPreview.relPath);
          }
        })
        .catch(err => {
          if (window.showToast) window.showToast(err.message || 'Error', 'error');
        });
    } else if (typeof window.open3DViewer === 'function') {
      window.open3DViewer(targetMod.file_path, false);
    } else if (window.showToast) {
      window.showToast(t('modcheck.err_3d_not_available', {}, '3D просмотрщик недоступен для этого файла'), 'info');
    }
  }

  function showModCheckContextMenu(e, group, row) {
    if (!group) return;
    try {
      e.preventDefault();
      e.stopPropagation();

      const hhCtx = document.getElementById('householdCcContextMenu');
      if (hhCtx) hhCtx.style.display = 'none';

      currentCtxMod = group;
      if (currentCtxRow) {
        currentCtxRow.classList.remove('context-menu-active');
      }
      currentCtxRow = row;
      if (currentCtxRow) {
        currentCtxRow.classList.add('context-menu-active');
      }

      if (!modCheckContextMenu) {
        modCheckContextMenu = document.getElementById('modCheckContextMenu');
      }
      if (!modCheckContextMenu) return;

      const isMerged = Boolean(
        group.is_merged || 
        group.submod_name || 
        isMergePackFile(group.file_path) || 
        (group.file_name || '').toLowerCase().includes('.merge.package') || 
        (group.file_path || '').toLowerCase().includes('.merge.package')
      );
      const subName = group.submod_name || '';
      const fileName = (group.file_name || group.file_path || '').toLowerCase();
      const isOff = fileName.endsWith('off');
      const isPackage = fileName.endsWith('.package') || fileName.endsWith('.packageoff') || isMerged;
      const isCorrupt = Boolean(group.corruptCount > 0 && !group.hasCasPart && group.meshCount === 0 && group.texCount === 0);
      const canView = isPackage && !isCorrupt;

      const ctxHeader = document.getElementById('ctxModCheckHeader');
      if (ctxHeader) {
        const headerTitle = group.is_partner_target
          ? (group.submod_name ? `🔄 ${group.submod_name}` : `🔄 ${group.file_name || (group.file_path || '').split(/[\\/]/).pop()}`)
          : (group.submod_name ? `${group.submod_name}` : `${group.file_name || (group.file_path || '').split(/[\\/]/).pop()}`);
        ctxHeader.textContent = headerTitle;
        ctxHeader.title = group.file_path || '';
        ctxHeader.style.display = 'block';
      }

      const btn3DView = document.getElementById('ctxModCheck3DView');
      const btn3DViewIcon = document.getElementById('ctxModCheck3DViewIcon') || (btn3DView ? btn3DView.querySelector('.ctx-icon') : null);
      const btn3DViewText = document.getElementById('ctxModCheck3DViewText') || (btn3DView ? btn3DView.querySelector('span:not(.ctx-icon)') : null);
      const btnOpenS4S = document.getElementById('ctxModCheckOpenS4S');
      const btnOpenFolder = document.getElementById('ctxModCheckOpenFolder');
      const btnSearchGoogle = document.getElementById('ctxModCheckSearchGoogle');
      const btnKeepThis = document.getElementById('ctxModCheckKeepThis');
      const btnToggleDisable = document.getElementById('ctxModCheckToggleDisable');
      const btnToggleDisableIcon = document.getElementById('ctxModCheckToggleDisableIcon');
      const btnToggleDisableText = document.getElementById('ctxModCheckToggleDisableText');
      const btnCopyPath = document.getElementById('ctxModCheckCopyPath');
      const divPath = document.getElementById('ctxModCheckDividerPath');
      const divDanger = document.getElementById('ctxModCheckDividerDanger');
      const btnDeleteSubmod = document.getElementById('ctxModCheckDeleteSubmod');
      const btnDeleteFile = document.getElementById('ctxModCheckDeleteFile');

      const nPath = normPath(group.file_path);
      const cachedType = modInfoCache.get(nPath);

      function updateS4SButton(typeInfo) {
        const btnS4S = document.getElementById('ctxModCheckOpenS4S');
        if (!btnS4S) return;
        const tInfo = typeInfo || {};
        const isMerge = Boolean(
          isMerged ||
          tInfo.isMerged ||
          group.submod_name ||
          group.is_merged
        );
        const isSinglePackage = !isMerge && (fileName.endsWith('.package') || fileName.endsWith('.packageoff'));
        btnS4S.style.display = isSinglePackage ? 'flex' : 'none';
      }

      function updateViewButton(typeInfo) {
        const btn3D = document.getElementById('ctxModCheck3DView');
        const btnIcon = document.getElementById('ctxModCheck3DViewIcon') || (btn3D ? btn3D.querySelector('.ctx-icon') : null);
        const btnText = document.getElementById('ctxModCheck3DViewText') || (btn3D ? btn3D.querySelector('span:not(.ctx-icon)') : null);
        if (!btn3D) return;

        if (!canView) {
          btn3D.style.display = 'none';
          return;
        }
        btn3D.style.display = 'flex';

        const tInfo = typeInfo || {};
        const isMergedPack = Boolean(tInfo.isMerged || isMerged);
        if (isMergedPack) {
          if (btnIcon) btnIcon.textContent = '📦';
          if (btnText) {
            btnText.setAttribute('data-i18n', 'modcheck.ctx_view_merge');
            btnText.textContent = t('modcheck.ctx_view_merge', {}, 'Посмотреть в 3D (Merge-пак)');
          }
        } else if (tInfo.isPose) {
          if (btnIcon) btnIcon.textContent = '🕺';
          if (btnText) {
            btnText.setAttribute('data-i18n', 'modcheck.ctx_view_pose');
            btnText.textContent = t('modcheck.ctx_view_pose', {}, 'Просмотр поз');
          }
        } else if (tInfo.isStbl) {
          if (btnIcon) btnIcon.textContent = '🌐';
          if (btnText) {
            btnText.setAttribute('data-i18n', 'modcheck.ctx_view_stbl');
            btnText.textContent = t('modcheck.ctx_view_stbl', {}, 'Просмотр STBL');
          }
        } else {
          if (btnIcon) btnIcon.textContent = '👗';
          if (btnText) {
            btnText.setAttribute('data-i18n', 'modcheck.ctx_view_3d');
            btnText.textContent = t('modcheck.ctx_view_3d', {}, 'Посмотреть в 3D');
          }
        }
      }

      if (cachedType) {
        updateViewButton(cachedType);
        updateS4SButton(cachedType);
      } else {
        const fLow = (group.file_name || group.file_path || '').toLowerCase();
        const isLikelyPose = !isMerged && (fLow.includes('pose') || fLow.includes('anim') || fLow.includes('clip'));
        const isLikelyStbl = !isMerged && (fLow.includes('stbl') || fLow.includes('translation') || fLow.includes('strings'));
        updateViewButton({ isMerged, isPose: isLikelyPose, isStbl: isLikelyStbl });
        updateS4SButton({ isMerged });

        if (!isMerged) {
          getModTypeInfo(group.file_path).then(realType => {
            if (currentCtxMod && currentCtxMod.key === group.key) {
              updateViewButton(realType);
              updateS4SButton(realType);
            }
          }).catch(err => {
            console.warn('[ModCheck] Error fetching type info for context menu:', err);
          });
        }
      }

      if (btnOpenFolder) btnOpenFolder.style.display = 'flex';
      if (btnSearchGoogle) btnSearchGoogle.style.display = 'flex';

      if (btnKeepThis) {
        btnKeepThis.style.display = (!group.is_partner_target && group.dup_target_file) ? 'flex' : 'none';
      }

      if (btnToggleDisable) {
        const canToggle = !isMerged && group.can_disable_file && !group.is_partner_target;
        btnToggleDisable.style.display = canToggle ? 'flex' : 'none';
        if (canToggle) {
          if (btnToggleDisableIcon) btnToggleDisableIcon.textContent = isOff ? '🟢' : '🚫';
          if (btnToggleDisableText) {
            btnToggleDisableText.textContent = isOff ? t('modcheck.ctx_toggle_enable', {}, 'Включить мод') : t('modcheck.ctx_toggle_disable', {}, 'Отключить мод');
          }
        }
      }

      if (divPath) divPath.style.display = 'block';
      if (btnCopyPath) btnCopyPath.style.display = 'flex';

      const divWhitelist = document.getElementById('ctxModCheckDividerWhitelist');
      if (divWhitelist) divWhitelist.style.display = group.is_partner_target ? 'none' : 'block';
      if (ctxModCheckToggleWhitelist) {
        ctxModCheckToggleWhitelist.style.display = group.is_partner_target ? 'none' : 'flex';
        const targetKeys = getWhitelistTargetKeys(group);
        const isMultiple = targetKeys.length > 1;
        const isIgnored = whitelistedModKeys.has(group.key);
        if (ctxModCheckToggleWhitelistIcon) ctxModCheckToggleWhitelistIcon.textContent = isIgnored ? '↩️' : '🛡️';
        if (ctxModCheckToggleWhitelistText) {
          if (isMultiple) {
            ctxModCheckToggleWhitelistText.textContent = isIgnored
              ? t('modcheck.ctx_unignore_selected', { count: targetKeys.length }, `Вернуть в диагностику (${targetKeys.length})`)
              : t('modcheck.ctx_ignore_selected', { count: targetKeys.length }, `В белый список (${targetKeys.length})`);
          } else {
            ctxModCheckToggleWhitelistText.textContent = isIgnored
              ? t('modcheck.ctx_unignore_issue', {}, 'Вернуть в диагностику')
              : t('modcheck.ctx_ignore_issue', {}, 'В белый список');
          }
        }
      }

      const canDelSubmod = !group.is_partner_target && isMerged && subName && group.can_delete_submod;
      const canDelFile = !group.is_partner_target && group.can_delete_file && !canDelSubmod;

      if (divDanger) {
        divDanger.style.display = (canDelSubmod || canDelFile) ? 'block' : 'none';
      }
      if (btnDeleteSubmod) {
        btnDeleteSubmod.style.display = canDelSubmod ? 'flex' : 'none';
      }
      if (btnDeleteFile) {
        btnDeleteFile.style.display = canDelFile ? 'flex' : 'none';
      }

      // Position context menu with screen bounds and top z-index above modal
      modCheckContextMenu.style.display = 'block';
      modCheckContextMenu.style.setProperty('position', 'fixed', 'important');

      let maxZ = 10000100;
      try {
        const modalOverlay = document.getElementById('modCheckerModal');
        if (modalOverlay) {
          const computedZ = parseInt(window.getComputedStyle(modalOverlay).zIndex, 10);
          if (!isNaN(computedZ) && computedZ >= maxZ) {
            maxZ = computedZ + 20;
          }
        }
        document.querySelectorAll('.modal-overlay, .modal').forEach(m => {
          if (m.style && m.style.display && m.style.display !== 'none' && !m.hidden) {
            const z = parseInt(window.getComputedStyle(m).zIndex, 10);
            if (!isNaN(z) && z >= maxZ) {
              maxZ = z + 20;
            }
          }
        });
      } catch (_) {}
      modCheckContextMenu.style.setProperty('z-index', String(maxZ), 'important');

      const menuW = modCheckContextMenu.offsetWidth || 230;
      const menuH = modCheckContextMenu.offsetHeight || 220;
      let posX = e.clientX;
      let posY = e.clientY;

      if (posX + menuW > window.innerWidth - 10) {
        posX = Math.max(10, window.innerWidth - menuW - 10);
      }
      if (posY + menuH > window.innerHeight - 10) {
        posY = Math.max(10, window.innerHeight - menuH - 10);
      }

      modCheckContextMenu.style.left = `${posX}px`;
      modCheckContextMenu.style.top = `${posY}px`;
    } catch (err) {
      console.error('[ModCheck] Error showing context menu:', err);
    }
  }

  function closeModCheckContextMenu() {
    if (modCheckContextMenu) {
      modCheckContextMenu.style.display = 'none';
    }
    const ctxHeader = document.getElementById('ctxModCheckHeader');
    if (ctxHeader) {
      ctxHeader.textContent = '';
      ctxHeader.style.display = 'none';
    }
    if (currentCtxRow) {
      currentCtxRow.classList.remove('context-menu-active');
      currentCtxRow = null;
    }
    currentCtxMod = null;
  }

  function handleModCheckerContextMenu(e) {
    if (!e) return;
    if (e.target && e.target.closest && e.target.closest('a, button, input[type="checkbox"]')) {
      return;
    }

    // Check if clicked directly on a partner badge / wrap
    const partnerEl = (e.target && e.target.closest) ? e.target.closest('.mod-issue-partner-badge-wrap, [data-partner-file]') : null;
    if (partnerEl && partnerEl.dataset && partnerEl.dataset.partnerFile) {
      e.preventDefault();
      e.stopPropagation();

      const pFile = partnerEl.dataset.partnerFile;
      const pSubmod = partnerEl.dataset.partnerSubmod || '';
      const pName = partnerEl.dataset.partnerName || pFile.split(/[\\/]/).pop();
      const pIsMerged = partnerEl.dataset.partnerIsMerged === 'true' || Boolean(pSubmod) || isMergePackFile(pFile);
      const pInst = partnerEl.dataset.partnerInstance || '';

      // Try to find if this partner already has a full group in currentModGroups
      const normTgtFile = normPath(pFile);
      const normTgtSub = (pSubmod || '').toLowerCase().trim();
      let matchedGroup = null;

      if (normTgtSub) {
        matchedGroup = currentModGroups.find(g => 
          normPath(g.file_path) === normTgtFile && 
          ((g.submod_name || '').toLowerCase().trim() === normTgtSub)
        );
      }
      if (!matchedGroup) {
        matchedGroup = currentModGroups.find(g => normPath(g.file_path) === normTgtFile);
      }

      let partnerGroup;
      if (matchedGroup) {
        partnerGroup = Object.assign({}, matchedGroup, {
          is_partner_target: true,
          instanceHex: pInst || matchedGroup.instanceHex || ''
        });
        if (pSubmod && !partnerGroup.submod_name) {
          partnerGroup.submod_name = pSubmod;
          partnerGroup.is_merged = true;
        }
      } else {
        const fileNameOnly = pFile.split(/[\\/]/).pop();
        const groupKey = pSubmod ? `${pFile}:::${pSubmod}` : pFile;
        partnerGroup = {
          key: groupKey,
          file_path: pFile,
          file_name: fileNameOnly,
          is_merged: pIsMerged,
          submod_name: pSubmod,
          instanceHex: pInst,
          is_partner_target: true,
          can_disable_file: !pIsMerged,
          can_delete_file: false,
          can_delete_submod: false,
          issues: [],
          meshCount: 0,
          texCount: 0,
          dupCount: 0,
          conflictCount: 0
        };
      }

      showModCheckContextMenu(e, partnerGroup, partnerEl);
      return;
    }

    const row = (e.target && e.target.closest) ? e.target.closest('.household-cc-row.save-cc-main-row.mod-main-row, .save-cc-expand-row.mod-expand-row') : null;
    if (!row) return;

    e.preventDefault();
    e.stopPropagation();

    const modKey = row.dataset.modKey;
    if (!modKey) return;
    const normK = normPath(modKey);
    const group = currentModGroupsByKey.get(modKey) || currentModGroupsByNormKey.get(normK) || currentModGroups.find(g =>
      g.key === modKey ||
      normPath(g.key) === normK ||
      normPath(g.file_path) === normK
    );
    if (group) {
      const mainRow = row.classList.contains('mod-main-row') ? row : (row.previousElementSibling || row);
      showModCheckContextMenu(e, group, mainRow);
    }
  }

  function handleDelegatedTableClick(e) {
    if (!modCheckerTableWrapper) return;
    const target = e.target;
    if (!target || !target.closest) return;

    const loadMoreBtn = target.closest('#btnModCheckLoadMore');
    if (loadMoreBtn) {
      e.stopPropagation();
      allModeLimit += ALL_MODE_STEP;
      renderTable();
      return;
    }

    const th = target.closest('.sortable-th[data-mod-sort]');
    if (th) {
      const col = th.dataset.modSort;
      if (sortCol === col) {
        sortDir = (sortDir === 'asc') ? 'desc' : 'asc';
      } else {
        sortCol = col;
        sortDir = 'asc';
      }
      allModeLimit = ALL_MODE_STEP;
      renderTable();
      return;
    }

    const searchBtn = target.closest('.btn-check-search-online');
    if (searchBtn) {
      e.stopPropagation();
      const cleanQ = (searchBtn.dataset.query || '').trim();
      if (cleanQ) {
        const hasSims4 = /sims\s*4/i.test(cleanQ);
        const queryTerm = hasSims4 ? cleanQ : `${cleanQ} sims 4`;
        window.open(`https://www.google.com/search?q=${encodeURIComponent(queryTerm)}`, '_blank');
      }
      return;
    }

    const unignoreBtn = target.closest('.btn-unignore-mod');
    if (unignoreBtn) {
      e.stopPropagation();
      const modKey = unignoreBtn.dataset.modKey;
      if (modKey) toggleWhitelistMod(modKey);
      return;
    }

    const ignoreBtn = target.closest('.btn-ignore-mod');
    if (ignoreBtn) {
      e.stopPropagation();
      const modKey = ignoreBtn.dataset.modKey;
      if (modKey) toggleWhitelistMod(modKey);
      return;
    }

    const delPartnerBtn = target.closest('.btn-delete-dup-partner');
    if (delPartnerBtn) {
      e.stopPropagation();
      const pFile = delPartnerBtn.dataset.partnerFile;
      if (!pFile) return;
      const isMerged = delPartnerBtn.dataset.partnerIsMerged === 'true' || isMergePackFile(pFile);
      const submodName = delPartnerBtn.dataset.partnerSubmod || null;
      const pSubIdx = (delPartnerBtn.dataset.partnerSubmodIndex !== undefined && delPartnerBtn.dataset.partnerSubmodIndex !== '')
        ? parseInt(delPartnerBtn.dataset.partnerSubmodIndex, 10)
        : null;
      const pName = delPartnerBtn.dataset.partnerName || (isMerged ? submodName : pFile.split(/[\\/]/).pop());

      const targetKey = (isMerged && submodName)
        ? (pSubIdx !== null ? `${pFile}:::${submodName}:::sub_${pSubIdx}` : `${pFile}:::${submodName}`)
        : pFile;
      const existingInfo = getModInfoByKey(targetKey);

      const itemToDelete = existingInfo || {
        key: targetKey,
        file_path: pFile,
        file_name: pFile.split(/[\\/]/).pop(),
        is_merged: isMerged,
        submod_name: submodName,
        submod_index: pSubIdx,
        display_name: pName,
        problemCategories: [t('modcheck.cat_duplicate', {}, 'дубликат')],
        file_size_formatted: '',
      };
      if (itemToDelete && itemToDelete.submod_index === undefined && pSubIdx !== null) {
        itemToDelete.submod_index = pSubIdx;
      }

      const modalOpts = isMerged
        ? {
            title: t('modcheck.keep_this_modal_title', {}, 'Удаление копии-дубликата'),
            heading: t('modcheck.keep_this_modal_heading_merge',
              { keepFile: pName, submod: submodName || itemToDelete.file_name, pack: itemToDelete.file_name },
              `Удалить подмод «${submodName || itemToDelete.file_name}» из Merge-пака «${itemToDelete.file_name}»?`
            ),
            warning: t('modcheck.keep_this_modal_warning_merge',
              { submod: submodName || itemToDelete.file_name, pack: itemToDelete.file_name },
              `⚠️ Из пака «${itemToDelete.file_name}» будет аккуратно вырезан ТОЛЬКО подмод «${submodName || itemToDelete.file_name}», сам файл Merge-пака и остальные моды в нем не пострадают.`
            ),
            confirmBtnText: t('modcheck.btn_delete_duplicate', {}, 'Удалить дубликат')
          }
        : {
            title: t('modcheck.keep_this_modal_title', {}, 'Удаление копии-дубликата'),
            heading: t('modcheck.confirm_delete_text', { file: `«${itemToDelete.file_name}»` }, `Вы уверены, что хотите удалить файл «${itemToDelete.file_name}»?`),
            warning: t('modcheck.keep_this_modal_warning', {}, '⚠️ Выбранный файл будет безвозвратно удален с диска.'),
            confirmBtnText: t('modcheck.btn_delete_duplicate', {}, 'Удалить дубликат')
          };

      openModCheckDeleteConfirmModal([itemToDelete], async (confirmedItems, backupDir) => {
        if (!confirmedItems || confirmedItems.length === 0) return;
        const tgt = confirmedItems[0];
        try {
          setDeleteModalLoadingState(true);
          let success = false;
          let backedUp = false;
          let errMsg = null;
          if (tgt.is_merged && tgt.submod_name) {
            const res = await fetch('/api/mods/checker/action', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({
                action: 'delete_submod',
                file_path: tgt.file_path,
                submod_name: tgt.submod_name,
                submod_index: tgt.submod_index !== undefined ? tgt.submod_index : null,
                backup_dir: backupDir
              })
            });
            const data = await res.json();
            success = Boolean(data.success);
            backedUp = Boolean(data.backed_up);
            errMsg = data.error || data.message;
          } else {
            const res = await fetch('/api/mods/checker/action', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ action: 'delete_file', file_path: tgt.file_path, backup_dir: backupDir })
            });
            const data = await res.json();
            success = Boolean(data.success);
            backedUp = Boolean(data.backed_up);
            errMsg = data.error || data.message;
          }

          if (success) {
            if (typeof window.clearTrayFrontendCaches === 'function') window.clearTrayFrontendCaches();
            removeDeletedItemFromState(tgt.file_path, tgt.submod_name, tgt.submod_index);
            if (window.showToast) {
              if (backedUp && backupDir) {
                window.showToast(t('modcheck.backup_saved_toast', { count: 1, folder: backupDir }, `Мод удален. Бэкап сохранен в: ${backupDir}`), 'success');
              } else if (tgt.is_merged && tgt.submod_name) {
                window.showToast(t('modcheck.dup_submod_deleted_toast', { submod: tgt.submod_name, pack: tgt.file_name }, `Подмод «${tgt.submod_name}» удален из Merge-пака «${tgt.file_name}»`), 'success');
              } else {
                window.showToast(t('modcheck.dup_deleted_toast', { target: tgt.file_name }, `Дубликат ${tgt.file_name} удален`), 'success');
              }
            }
            closeModCheckDeleteConfirmModal(true);
            loadResults();
          } else if (window.showToast) {
            window.showToast(errMsg || t('modcheck.delete_failed', {}, 'Ошибка удаления'), 'error');
          }
        } catch (err) {
          console.error('[ModCheck] Error deleting duplicate partner:', err);
          if (window.showToast) {
            window.showToast(String(err && err.message ? err.message : err), 'error');
          }
        } finally {
          setDeleteModalLoadingState(false);
        }
      }, modalOpts);
      return;
    }

    const keyEl = target.closest('.mod-issue-card-key');
    if (keyEl) {
      e.stopPropagation();
      const val = keyEl.dataset.copyKey;
      if (!val) return;
      (async () => {
        try {
          await navigator.clipboard.writeText(val);
          const hint = keyEl.querySelector('.mod-copy-hint');
          if (hint) {
            const orig = hint.textContent;
            hint.textContent = '✓ ' + t('modcheck.copy_key', {}, 'Скопировано');
            hint.style.color = '#22c55e';
            setTimeout(() => {
              hint.textContent = orig;
              hint.style.color = '';
            }, 1600);
          }
          if (window.showToast) window.showToast(t('modcheck.copy_key', {}, 'Ключ скопирован в буфер'), 'info');
        } catch (err) {
          console.warn('Clipboard copy failed:', err);
        }
      })();
      return;
    }

    const thumbEl = target.closest('.household-col-thumb, .mod-check-table-thumb');
    if (thumbEl && thumbEl.tagName !== 'TH') {
      e.stopPropagation();
      e.preventDefault();
      const modKey = thumbEl.dataset.modKey || thumbEl.closest('[data-mod-key]')?.dataset.modKey;
      let targetMod = null;
      if (modKey) {
        const normK = normPath(modKey);
        targetMod = currentModGroupsByKey.get(modKey) || currentModGroupsByNormKey.get(normK) || getModInfoByKey(modKey);
      }
      if (targetMod) {
        openModPreview(targetMod);
      }
      return;
    }

    const selectCell = target.closest('.mod-check-select-cell');
    if (selectCell) {
      e.stopPropagation();
      if (!target.closest('input[type="checkbox"]')) {
        const cb = selectCell.querySelector('input[type="checkbox"]');
        if (cb && !cb.disabled) {
          cb.click();
        }
      }
      return;
    }

    if (target.closest('button, input[type="checkbox"], a')) {
      return;
    }

    const row = target.closest('.household-cc-row.save-cc-main-row.mod-main-row');
    if (row) {
      const modKey = row.dataset.modKey;
      const idx = row.dataset.idx;
      const expandRow = document.getElementById(`modExpandRow_${idx}`);
      if (expandRow) {
        const isCurrentlyShown = expandRow.style.display !== 'none';
        if (!isCurrentlyShown && expandRow.dataset.loaded !== '1') {
          const grp = currentModGroupsByKey.get(modKey) || currentModGroupsByNormKey.get(normPath(modKey)) || getModInfoByKey(modKey);
          if (grp) {
            expandRow.innerHTML = buildExpandRowInnerHtml(grp);
            expandRow.dataset.loaded = '1';
          }
        }
        expandRow.style.display = isCurrentlyShown ? 'none' : 'table-row';
        row.classList.toggle('is-expanded', !isCurrentlyShown);
        if (isCurrentlyShown) {
          expandedModKeys.delete(modKey);
        } else {
          expandedModKeys.add(modKey);
        }
      }
    }
  }

  function handleDelegatedTableChange(e) {
    if (!modCheckerTableWrapper) return;
    const target = e.target;
    if (!target) return;

    if (target.id === 'modCheckSelectAllCb') {
      const checked = target.checked;
      let skippedConfigs = 0;
      modCheckerTableWrapper.querySelectorAll('.mod-check-group-cb').forEach(cb => {
        const k = cb.dataset.modKey;
        const grp = currentModGroupsByKey.get(k);
        const isConfig = grp && Boolean(grp.is_config_file || (grp.issues && grp.issues.some(i => i.is_config_file)));
        if (checked && isConfig) {
          cb.checked = false;
          skippedConfigs++;
          return;
        }
        cb.checked = checked;
        if (checked) selectedModKeys.add(k);
        else selectedModKeys.delete(k);
      });
      if (checked && skippedConfigs > 0 && window.showToast) {
        window.showToast(t('modcheck.configs_protected_toast', { count: skippedConfigs }, `Защищено файлов конфигураций: ${skippedConfigs} (пропущены для безопасности настроек)`), 'info');
      }
      updateBatchDeleteButton();
      return;
    }

    if (target.classList && target.classList.contains('mod-check-group-cb')) {
      e.stopPropagation();
      const k = target.dataset.modKey;
      if (target.checked) selectedModKeys.add(k);
      else selectedModKeys.delete(k);
      updateBatchDeleteButton();
    }
  }

  function handleDelegatedTableDblClick(e) {
    if (!modCheckerTableWrapper) return;
    const el = e.target && e.target.closest ? e.target.closest('.mod-issue-partner-badge-wrap, .mod-issue-partner-badge') : null;
    if (!el) return;
    e.stopPropagation();
    e.preventDefault();
    const partnerEl = el.closest('[data-partner-file]');
    if (!partnerEl || !partnerEl.dataset.partnerFile) return;
    const pFile = partnerEl.dataset.partnerFile;
    const pSubmod = partnerEl.dataset.partnerSubmod || '';
    const pIsMerged = partnerEl.dataset.partnerIsMerged === 'true' || Boolean(pSubmod) || isMergePackFile(pFile);
    const pInst = partnerEl.dataset.partnerInstance || '';
    const itemToPreview = {
      relPath: pFile,
      isMerged: pIsMerged,
      subModName: pSubmod,
      instanceHex: pInst
    };
    if (typeof window.previewPackageMod === 'function') {
      window.previewPackageMod(itemToPreview);
    } else if (typeof window.previewHouseholdMod === 'function') {
      window.previewHouseholdMod(itemToPreview);
    }
  }

  function handleDelegatedTableMouseOver(e) {
    if (!modCheckerTableWrapper) return;
    const row = e.target && e.target.closest ? e.target.closest('tr[data-dup-group-id]') : null;
    const gid = row ? (row.dataset.dupGroupId || '') : '';
    if (gid === lastHoveredDupGroupId) return;
    if (lastHoveredDupGroupId) {
      modCheckerTableWrapper.querySelectorAll('tr.dup-hovered').forEach(r => r.classList.remove('dup-hovered'));
    }
    lastHoveredDupGroupId = gid;
    if (gid) {
      try {
        const escapedId = (window.CSS && CSS.escape) ? CSS.escape(gid) : gid.replace(/["\\]/g, '\\$&');
        modCheckerTableWrapper.querySelectorAll(`tr[data-dup-group-id="${escapedId}"]`).forEach(r => r.classList.add('dup-hovered'));
      } catch (err) {
        modCheckerTableWrapper.querySelectorAll('tr[data-dup-group-id]').forEach(r => {
          if (r.dataset.dupGroupId === gid) r.classList.add('dup-hovered');
        });
      }
    }
  }

  function bindTableEvents() {
    // Table interactions use single-level event delegation on modCheckerTableWrapper in initEvents().
  }

  function updateBatchDeleteButton() {
    if (!btnModCheckBatchDelete) return;
    const cnt = selectedModKeys.size;
    btnModCheckBatchDelete.style.display = cnt > 0 ? 'inline-flex' : 'none';
    if (batchDeleteCountBadge) batchDeleteCountBadge.textContent = `(${cnt})`;
  }

  function getModInfoByKey(modKey) {
    if (!modKey) return null;
    let grp = currentModGroupsByKey.get(modKey) || currentModGroupsByNormKey.get(normKey(modKey));
    if (!grp) {
      grp = currentModGroups.find(g => g.key === modKey || g.key.startsWith(modKey + ':::'));
    }
    if (grp) return grp;
    let matching = currentIssuesByModKey.get(modKey) || currentIssuesByModKey.get(normKey(modKey));
    if (!matching || matching.length === 0) {
      matching = currentIssues.filter(item => {
        const k = getModItemKey(item);
        return k === modKey || k.startsWith(modKey + ':::');
      });
    }
    if (matching.length > 0) {
      const item = matching[0];
      return {
        key: modKey,
        file_path: item.file_path,
        file_name: item.file_name,
        submod_name: item.submod_name || null,
        submod_index: item.submod_index !== undefined ? item.submod_index : null,
        is_merged: Boolean(item.is_merged),
        file_size_formatted: item.file_size_formatted || '',
        submod_size: item.submod_size || 0,
        submod_size_formatted: item.submod_size_formatted || '',
        problemCategories: [t('modcheck.col_issue', {}, 'проблема')],
        issues: matching,
      };
    }
    return null;
  }

  function resolveDuplicateTargetsToDelete(ctxMod) {
    if (!ctxMod) return [];

    const keepKey = ctxMod.key || (ctxMod.is_merged && ctxMod.submod_name
      ? `${ctxMod.file_path}:::${ctxMod.submod_name}`
      : ctxMod.file_path);

    const partnerMap = new Map();

    function addPartner(filePath, isMerged, submodName, displayName, submodIndex) {
      if (!filePath) return;
      const key = (isMerged && submodName) ? ((submodIndex !== undefined && submodIndex !== null) ? `${filePath}:::${submodName}:::sub_${submodIndex}` : `${filePath}:::${submodName}`) : filePath;
      if (key === keepKey) return;
      if (partnerMap.has(key)) return;

      const grp = getModInfoByKey(key);
      if (grp) {
        partnerMap.set(key, {
          key: grp.key,
          file_path: grp.file_path,
          file_name: grp.file_name,
          is_merged: Boolean(grp.is_merged),
          submod_name: grp.submod_name || null,
          submod_index: grp.submod_index !== undefined ? grp.submod_index : submodIndex,
          problemCategories: grp.problemCategories || [t('modcheck.cat_duplicate', {}, 'дубликат')],
          file_size_formatted: grp.file_size_formatted || '',
          submod_size: grp.submod_size || 0,
          submod_size_formatted: grp.submod_size_formatted || '',
        });
      } else {
        const fName = filePath.split(/[\\/]/).pop();
        partnerMap.set(key, {
          key: key,
          file_path: filePath,
          file_name: fName,
          is_merged: Boolean(isMerged),
          submod_name: submodName || null,
          submod_index: submodIndex !== undefined ? submodIndex : null,
          display_name: displayName || submodName || fName,
          problemCategories: [t('modcheck.cat_duplicate', {}, 'дубликат')],
          file_size_formatted: '',
        });
      }
    }

    // Helper: If filePath is a merge pack, find which submods inside it correspond to ctxMod
    function handlePotentialMergePack(filePath, fallbackSubmodName, displayName) {
      if (!isMergePackFile(filePath)) {
        addPartner(filePath, false, null, displayName);
        return;
      }

      // It IS a merge pack! We MUST find and add ONLY the specific submod(s), NEVER the whole pack file
      const foundSubmods = new Set();
      if (fallbackSubmodName) foundSubmods.add(fallbackSubmodName);

      const ctxNormName = (ctxMod.submod_name || ctxMod.file_name || '').toLowerCase().replace(/\.package(off)?$/, '');

      currentIssues.forEach(iss => {
        if (iss.file_path === filePath && iss.submod_name) {
          if (ctxMod.dup_group_id && iss.dup_group_id === ctxMod.dup_group_id) {
            foundSubmods.add(iss.submod_name);
          } else if (iss.dup_target_file === ctxMod.file_path) {
            foundSubmods.add(iss.submod_name);
          } else {
            const issNorm = iss.submod_name.toLowerCase().replace(/\.package(off)?$/, '');
            if (ctxNormName && issNorm === ctxNormName) {
              foundSubmods.add(iss.submod_name);
            }
          }
        }
      });

      // Also check if any issue on ctxMod mentioned the submod name in dup_target_name
      if (foundSubmods.size === 0) {
        (ctxMod.issues || []).forEach(myIss => {
          if (myIss.dup_target_file === filePath) {
            if (myIss.dup_target_submod) foundSubmods.add(myIss.dup_target_submod);
            else if (myIss.dup_target_name && myIss.dup_target_name !== filePath.split(/[\\/]/).pop()) {
              foundSubmods.add(myIss.dup_target_name);
            }
          }
        });
      }

      // Add each found submod
      if (foundSubmods.size > 0) {
        foundSubmods.forEach(sName => {
          addPartner(filePath, true, sName, displayName);
        });
      }
    }

    // 1. Direct targets from issues of ctxMod
    const issues = ctxMod.issues || [];
    issues.forEach(iss => {
      if (iss.dup_target_file) {
        if (iss.dup_target_is_merged || iss.dup_target_submod || isMergePackFile(iss.dup_target_file)) {
          handlePotentialMergePack(iss.dup_target_file, iss.dup_target_submod || iss.dup_target_name, iss.dup_target_name);
        } else {
          addPartner(iss.dup_target_file, false, null, iss.dup_target_name);
        }
      }
    });

    if (ctxMod.dup_target_file) {
      if (ctxMod.dup_target_is_merged || ctxMod.dup_target_submod || isMergePackFile(ctxMod.dup_target_file)) {
        handlePotentialMergePack(ctxMod.dup_target_file, ctxMod.dup_target_submod || ctxMod.dup_target_name, ctxMod.dup_target_name);
      } else {
        addPartner(ctxMod.dup_target_file, false, null, ctxMod.dup_target_name);
      }
    }

    // 2. Check by dup_group_id across currentIssues
    if (ctxMod.dup_group_id) {
      currentIssues.forEach(iss => {
        if (iss.dup_group_id === ctxMod.dup_group_id) {
          const isMerged = Boolean(iss.is_merged || iss.submod_name || iss.resource_type === 'Merged Submod');
          if (isMerged && !iss.submod_name) {
            return;
          }
          const issKey = getModItemKey(iss);
          if (issKey !== keepKey) {
            addPartner(iss.file_path, isMerged, iss.submod_name || null, iss.file_name, iss.submod_index);
          }
        }
      });
    }

    // 3. Check any issue where dup_target_file points to ctxMod.file_path
    currentIssues.forEach(iss => {
      if (iss.dup_target_file === ctxMod.file_path) {
        if (!ctxMod.is_merged || !iss.dup_target_submod || iss.dup_target_submod === ctxMod.submod_name) {
          const isMerged = Boolean(iss.is_merged || iss.submod_name || iss.resource_type === 'Merged Submod');
          if (isMerged && !iss.submod_name) {
            return;
          }
          const issKey = (isMerged && iss.submod_name)
            ? `${iss.file_path}:::${iss.submod_name}`
            : iss.file_path;
          if (issKey !== keepKey) {
            addPartner(iss.file_path, isMerged, iss.submod_name || null, iss.file_name);
          }
        }
      }
    });

    // 4. POST-FILTER: Absolute guarantee that no entire merge pack file is deleted
    const packsWithSubmods = new Set();
    partnerMap.forEach(item => {
      if (item.is_merged && item.submod_name) {
        packsWithSubmods.add(item.file_path);
      }
    });

    const finalItems = [];
    partnerMap.forEach(item => {
      if (!item.is_merged) {
        if (packsWithSubmods.has(item.file_path) || isMergePackFile(item.file_path)) {
          // Strictly drop the merge pack file from the deletion list!
          return;
        }
      }
      finalItems.push(item);
    });

    return finalItems;
  }

  function getDangerousDuplicateDeletions(itemsToDelete) {
    if (!itemsToDelete || itemsToDelete.length < 2) return [];

    function normK(k) {
      return (k || '').replace(/\\/g, '/').toLowerCase().trim();
    }

    const itemsByNormKey = new Map();
    const deleteNormKeys = new Set();
    for (let i = 0; i < itemsToDelete.length; i++) {
      const it = itemsToDelete[i];
      const k = it.key || (it.is_merged && it.submod_name ? `${it.file_path}:::${it.submod_name}` : it.file_path);
      if (!k) continue;
      const nk = normK(k);
      deleteNormKeys.add(nk);
      let arr = itemsByNormKey.get(nk);
      if (!arr) { arr = []; itemsByNormKey.set(nk, arr); }
      arr.push(it);
    }

    const adj = new Map();
    function addDupEdge(k1, k2) {
      const n1 = normK(k1);
      const n2 = normK(k2);
      if (!n1 || !n2 || n1 === n2) return;
      let s1 = adj.get(n1);
      if (!s1) { s1 = new Set(); adj.set(n1, s1); }
      let s2 = adj.get(n2);
      if (!s2) { s2 = new Set(); adj.set(n2, s2); }
      s1.add(n2);
      s2.add(n1);
    }

    const seenNormKeys = new Set();
    const dupGroupMap = new Map();

    const recordDupSource = (s, k) => {
      if (!k) return;
      seenNormKeys.add(normK(k));
      const gDups = new Set();
      if (s.dup_group_id) gDups.add(s.dup_group_id.trim().toLowerCase());
      const sIss = s.issues;
      if (Array.isArray(sIss)) {
        for (let i = 0; i < sIss.length; i++) {
          const iss = sIss[i];
          if (iss.type === 'duplicate' && iss.dup_group_id) {
            gDups.add(iss.dup_group_id.trim().toLowerCase());
          }
        }
      }
      gDups.forEach(gid => {
        let kSet = dupGroupMap.get(gid);
        if (!kSet) { kSet = new Set(); dupGroupMap.set(gid, kSet); }
        kSet.add(k);
      });
      if (s.dup_target_file) {
        const tgtSub = s.dup_target_submod || s.dup_target_name;
        const tgtKey = (s.dup_target_is_merged && tgtSub) ? `${s.dup_target_file}:::${tgtSub}` : s.dup_target_file;
        addDupEdge(k, tgtKey);
      }
      if (Array.isArray(sIss)) {
        for (let i = 0; i < sIss.length; i++) {
          const iss = sIss[i];
          if (iss.type === 'duplicate' && iss.dup_target_file) {
            const tgtSub = iss.dup_target_submod || iss.dup_target_name;
            const tgtKey = (iss.dup_target_is_merged && tgtSub) ? `${iss.dup_target_file}:::${tgtSub}` : iss.dup_target_file;
            addDupEdge(k, tgtKey);
          }
        }
      }
    };

    if (Array.isArray(currentModGroups)) {
      for (let i = 0; i < currentModGroups.length; i++) {
        const g = currentModGroups[i];
        if (g.dupCount > 0 || (g.issues && g.issues.some(iss => iss.type === 'duplicate'))) {
          recordDupSource(g, g.key);
        }
      }
    }
    if (Array.isArray(currentIssues)) {
      for (let i = 0; i < currentIssues.length; i++) {
        const iss = currentIssues[i];
        if (iss.type === 'duplicate') {
          const k = (iss.is_merged && iss.submod_name) ? `${iss.file_path}:::${iss.submod_name}` : iss.file_path;
          recordDupSource(iss, k);
        }
      }
    }

    dupGroupMap.forEach(keysSet => {
      if (keysSet.size > 1) {
        const keys = Array.from(keysSet);
        for (let i = 1; i < keys.length; i++) {
          addDupEdge(keys[0], keys[i]);
        }
      }
    });

    const visited = new Set();
    const dangerousDups = [];
    const seenClusterSigs = new Set();

    seenNormKeys.forEach(nk => {
      if (visited.has(nk) || !adj.has(nk)) return;

      const clusterNormKeys = [];
      const queue = [nk];
      let qHead = 0;
      visited.add(nk);

      while (qHead < queue.length) {
        const curr = queue[qHead++];
        clusterNormKeys.push(curr);

        const neighbors = adj.get(curr);
        if (neighbors) {
          neighbors.forEach(n => {
            if (!visited.has(n)) {
              visited.add(n);
              queue.push(n);
            }
          });
        }
      }

      if (clusterNormKeys.length > 1) {
        let selectedCnt = 0;
        for (let i = 0; i < clusterNormKeys.length; i++) {
          if (deleteNormKeys.has(clusterNormKeys[i])) selectedCnt++;
        }

        if (selectedCnt > 1 && selectedCnt >= clusterNormKeys.length) {
          const sig = clusterNormKeys.slice().sort().join('|');
          if (seenClusterSigs.has(sig)) return;
          seenClusterSigs.add(sig);

          const itemsInCluster = [];
          for (let i = 0; i < clusterNormKeys.length; i++) {
            const arr = itemsByNormKey.get(clusterNormKeys[i]);
            if (arr) itemsInCluster.push(...arr);
          }

          const firstItem = itemsInCluster[0] || {};
          const rawName = firstItem.submod_name || firstItem.file_name || (firstItem.file_path ? firstItem.file_path.split(/[\\/]/).pop() : '');
          const cleanName = (rawName || '')
            .replace(/\.package(off)?$/i, '')
            .replace(/[\s_]+package$/i, '')
            .trim();

          dangerousDups.push({
            modName: cleanName || rawName || t('modcheck.cat_duplicate', {}, 'Дубликат'),
            totalCopies: clusterNormKeys.length,
            selectedCopies: selectedCnt,
            normKeys: new Set(clusterNormKeys),
            items: itemsInCluster
          });
        }
      }
    });

    return dangerousDups;
  }

  let isDeleteInProgress = false;
  let deleteProgressTimer = null;
  let searchDebounceTimer = null;
  let lastRenderedDangerousDups = [];
  let deleteConfirmRenderToken = 0;
  let nextDeleteConfirmUid = 1;
  const deleteConfirmUidByItem = new WeakMap();

  function updateDeleteModalProgress(done, total, currentFile = '', stage = 'deleting') {
    const bar = document.getElementById('modCheckDeleteProgressBar');
    const txt = document.getElementById('modCheckDeleteProgressText');
    const remEl = document.getElementById('modCheckDeleteProgressRemaining');
    const fileEl = document.getElementById('modCheckDeleteProgressFile');
    const safeTotal = Math.max(0, Number(total) || 0);
    const safeDone = Math.min(safeTotal, Math.max(0, Number(done) || 0));
    const remaining = Math.max(0, safeTotal - safeDone);
    const pct = safeTotal > 0 ? Math.round((safeDone / safeTotal) * 100) : 0;

    if (bar) bar.style.width = `${pct}%`;
    if (txt) {
      txt.textContent = t(
        'modcheck.delete_modal_progress_count',
        { done: safeDone, total: safeTotal, percent: pct },
        `${safeDone} / ${safeTotal} (${pct}%)`
      );
    }
    if (remEl) {
      remEl.textContent = t(
        'modcheck.delete_modal_progress_remaining',
        { remaining },
        `Осталось: ${remaining}`
      );
    }
    if (fileEl) {
      if (stage === 'finalizing') {
        fileEl.textContent = t('modcheck.delete_modal_finalizing', {}, 'Обновление базы и списка модов...');
        fileEl.title = '';
      } else if (currentFile) {
        fileEl.textContent = t('modcheck.delete_modal_current_file', { file: currentFile }, `Удаляется: ${currentFile}`);
        fileEl.title = currentFile;
      } else {
        fileEl.textContent = t('modcheck.delete_modal_in_progress_desc', {}, 'Пожалуйста, подождите, операция выполняется на диске');
        fileEl.title = '';
      }
    }
  }

  function stopDeleteProgressPolling() {
    if (deleteProgressTimer) {
      clearInterval(deleteProgressTimer);
      deleteProgressTimer = null;
    }
  }

  function startDeleteProgressPolling(fallbackTotal) {
    stopDeleteProgressPolling();
    const totalNum = Math.max(0, Number(fallbackTotal) || 0);
    updateDeleteModalProgress(0, totalNum, '');
    let pollInFlight = false;
    deleteProgressTimer = setInterval(async () => {
      if (!isDeleteInProgress) {
        stopDeleteProgressPolling();
        return;
      }
      if (pollInFlight) return;
      pollInFlight = true;
      try {
        const res = await fetch('/api/mods/checker/delete_progress');
        if (!res.ok) return;
        const p = await res.json();
        if (p && p.active) {
          updateDeleteModalProgress(p.done, p.total || totalNum, p.current_file || '', p.stage || 'deleting');
        }
      } catch (_) {
        // ignore transient polling errors
      } finally {
        pollInFlight = false;
      }
    }, 150);
  }

  function setDeleteModalLoadingState(isLoading) {
    isDeleteInProgress = Boolean(isLoading);
    initDOMElements();

    const banner = document.getElementById('modCheckDeleteModalLoadingBanner');
    if (banner) {
      banner.style.display = isDeleteInProgress ? 'flex' : 'none';
    }
    if (isDeleteInProgress) {
      const pendingCount = pendingDeleteItems ? pendingDeleteItems.length : 0;
      if (!deleteProgressTimer && pendingCount > 0) {
        startDeleteProgressPolling(pendingCount);
      }
    } else {
      stopDeleteProgressPolling();
      updateDeleteModalProgress(0, pendingDeleteItems ? pendingDeleteItems.length : 0, '');
    }

    const iconSpan = document.getElementById('btnExecuteModCheckDeleteConfirmIcon');
    if (iconSpan) {
      if (isDeleteInProgress) {
        iconSpan.innerHTML = '<span class="modcheck-spinning-gear">⚙️</span>';
      } else {
        iconSpan.innerHTML = '🗑️';
      }
    }

    if (btnExecuteModCheckDeleteConfirm) {
      btnExecuteModCheckDeleteConfirm.disabled = isDeleteInProgress;
      if (isDeleteInProgress) {
        btnExecuteModCheckDeleteConfirm.style.opacity = '0.75';
        btnExecuteModCheckDeleteConfirm.style.cursor = 'wait';
      } else {
        btnExecuteModCheckDeleteConfirm.style.opacity = '1';
        btnExecuteModCheckDeleteConfirm.style.cursor = 'pointer';
      }
    }

    if (btnExecuteModCheckDeleteConfirmText) {
      if (isDeleteInProgress) {
        btnExecuteModCheckDeleteConfirmText.textContent = t('modcheck.delete_modal_deleting', {}, 'Удаление...');
      } else {
        const confirmLabel = (pendingDeleteOptions && pendingDeleteOptions.confirmBtnText) || t('modcheck.delete_modal_btn_confirm', {}, 'Удалить');
        const count = pendingDeleteItems ? pendingDeleteItems.length : 0;
        btnExecuteModCheckDeleteConfirmText.textContent = count > 0 ? `${confirmLabel} (${count})` : confirmLabel;
      }
    }

    const btnCancel = document.getElementById('btnCancelModCheckDeleteConfirm');
    if (btnCancel) {
      btnCancel.disabled = isDeleteInProgress;
    }

    const btnClose = document.getElementById('closeModCheckDeleteConfirmModalBtn');
    if (btnClose) {
      btnClose.disabled = isDeleteInProgress;
    }
  }

  function openModCheckDeleteConfirmModal(items, onConfirm, options = {}) {
    initDOMElements();
    if (!modCheckDeleteConfirmModal) {
      console.error('[ModCheck] Delete confirm modal not found');
      return;
    }
    setDeleteModalLoadingState(false);
    if (cbModCheckConfirmAllDupsDelete) {
      cbModCheckConfirmAllDupsDelete.checked = false;
    }
    pendingDeleteItems = (items || []).slice();
    pendingDeleteCallback = onConfirm;
    pendingDeleteOptions = options || {};
    if (cbModCheckIncludeIntraMergeDups) {
      cbModCheckIncludeIntraMergeDups.checked = Boolean(pendingDeleteOptions.autoDup && pendingDeleteOptions.autoDup.includeIntra);
    }
    renderDeleteConfirmList();
    modCheckDeleteConfirmModal.style.display = 'flex';
    modCheckDeleteConfirmModal.classList.add('active');
  }

  function closeModCheckDeleteConfirmModal(force = false) {
    if (isDeleteInProgress && !force) return;
    isDeleteInProgress = false;
    deleteConfirmRenderToken++;
    if (backupSpaceDebounceTimer) {
      clearTimeout(backupSpaceDebounceTimer);
      backupSpaceDebounceTimer = null;
    }
    backupSpaceCheckToken++;
    resetBackupSpaceStatus();
    if (modCheckDeleteConfirmModal) {
      modCheckDeleteConfirmModal.style.display = 'none';
      modCheckDeleteConfirmModal.classList.remove('active');
    }
    if (cbModCheckConfirmAllDupsDelete) {
      cbModCheckConfirmAllDupsDelete.checked = false;
    }
    if (cbModCheckIncludeIntraMergeDups) {
      cbModCheckIncludeIntraMergeDups.checked = false;
    }
    if (modCheckAutoDupOptionsCard) {
      modCheckAutoDupOptionsCard.style.display = 'none';
    }
    if (modCheckDeleteCustomFolderWarning) {
      modCheckDeleteCustomFolderWarning.style.display = 'none';
    }
    setDeleteModalLoadingState(false);
    pendingDeleteItems = [];
    pendingDeleteCallback = null;
    pendingDeleteOptions = {};
  }

  function getPendingDeleteItemNormKey(item) {
    const itK = item.key || (item.is_merged && item.submod_name ? `${item.file_path}:::${item.submod_name}` : item.file_path);
    return (itK || '').replace(/\\/g, '/').toLowerCase().trim();
  }

  function getDangerousNormKeySet(dangerousDups) {
    const dangerousNormKeySet = new Set();
    (dangerousDups || []).forEach(d => {
      d.normKeys.forEach(nk => dangerousNormKeySet.add(nk));
    });
    return dangerousNormKeySet;
  }

  function refreshDeleteConfirmHeaderAndWarnings() {
    const totalCount = pendingDeleteItems.length;

    if (modCheckDeleteConfirmTitle) {
      if (pendingDeleteOptions.title) {
        modCheckDeleteConfirmTitle.removeAttribute('data-i18n');
        modCheckDeleteConfirmTitle.textContent = pendingDeleteOptions.title;
      } else {
        modCheckDeleteConfirmTitle.setAttribute('data-i18n', 'modcheck.delete_modal_title');
        modCheckDeleteConfirmTitle.textContent = t('modcheck.delete_modal_title', {}, 'Подтверждение удаления модов');
      }
    }

    if (modCheckDeleteConfirmHeading) {
      if (pendingDeleteOptions.heading) {
        modCheckDeleteConfirmHeading.removeAttribute('data-i18n');
        modCheckDeleteConfirmHeading.textContent = pendingDeleteOptions.heading;
      } else {
        modCheckDeleteConfirmHeading.setAttribute('data-i18n', 'modcheck.delete_modal_heading');
        modCheckDeleteConfirmHeading.textContent = t('modcheck.delete_modal_heading', {}, 'Вы точно хотите удалить выбранные моды?');
      }
    }

    if (modCheckDeleteConfirmWarning) {
      if (pendingDeleteOptions.warning) {
        modCheckDeleteConfirmWarning.removeAttribute('data-i18n');
        modCheckDeleteConfirmWarning.textContent = pendingDeleteOptions.warning;
      } else {
        modCheckDeleteConfirmWarning.setAttribute('data-i18n', 'modcheck.delete_modal_warning');
        modCheckDeleteConfirmWarning.textContent = t('modcheck.delete_modal_warning', {}, '⚠️ Это действие необратимо: отдельные файлы будут удалены с диска, а из Merge-паков будут вырезаны выбранные подмоды.');
      }
    }

    if (modCheckDeleteConfirmCount) {
      modCheckDeleteConfirmCount.textContent = totalCount;
    }

    // Update Auto-Dedup summary & intra-pack submod toggle card if opened via auto-dedup
    const autoDup = pendingDeleteOptions && pendingDeleteOptions.autoDup;
    if (modCheckAutoDupOptionsCard) {
      if (autoDup && autoDup.stats) {
        const stats = autoDup.stats;
        const intraCount = stats.intraItems ? stats.intraItems.length : 0;
        const intraBytes = stats.intraBytes || 0;
        const activeBytes = pendingDeleteItems.reduce(
          (acc, it) => acc + (it.is_merged ? Number(it.submod_size || 0) : Number(it.file_size || 0)),
          0
        );
        const keptCount = stats.cleanedStandaloneGroups + (autoDup.includeIntra ? stats.cleanedIntraGroups : 0);
        const skippedCount = Math.max(0, stats.totalDupGroups - keptCount);

        modCheckAutoDupOptionsCard.style.display = 'flex';
        if (cbModCheckIncludeIntraMergeDups) {
          cbModCheckIncludeIntraMergeDups.checked = Boolean(autoDup.includeIntra);
          cbModCheckIncludeIntraMergeDups.disabled = (intraCount === 0);
        }
        if (modCheckAutoDupIntraLabel) {
          modCheckAutoDupIntraLabel.classList.toggle('is-disabled', intraCount === 0);
        }
        if (modCheckAutoDupIntraCountBadge) {
          modCheckAutoDupIntraCountBadge.textContent = intraCount > 0
            ? `+${intraCount} · ${formatModFileSize(intraBytes)}`
            : '0';
        }
        if (modCheckAutoDupSummaryText) {
          if (totalCount === 0 && !autoDup.includeIntra && intraCount > 0) {
            modCheckAutoDupSummaryText.textContent = t(
              'modcheck.auto_dedup_summary_empty_files',
              { intra: intraCount },
              `Безопасных отдельных файлов нет (оригиналы сохраняются). Включите опцию ниже, чтобы удалить ${intraCount} 100% одинаковых подмодов внутри Merge-паков.`
            );
          } else {
            modCheckAutoDupSummaryText.textContent = t(
              'modcheck.auto_dedup_summary',
              {
                count: totalCount,
                size: formatModFileSize(activeBytes),
                kept: keptCount,
                skipped: skippedCount
              },
              `Готово к безопасному удалению: ${totalCount} лишних копий (${formatModFileSize(activeBytes)}), оригиналов сохранится: ${keptCount}. Пропущено несовпадающих по размеру или межпаковых групп: ${skippedCount}.`
            );
          }
        }
      } else {
        modCheckAutoDupOptionsCard.style.display = 'none';
      }
    }

    // Check if any config files are in pendingDeleteItems
    const hasConfigs = pendingDeleteItems.some(i => i.is_config_file || (i.resource_type === 'Config'));
    if (modCheckDeleteConfigWarning) {
      modCheckDeleteConfigWarning.style.display = hasConfigs ? 'block' : 'none';
    }

    // Check if any items are located in user's curated Overrides folder
    const customFolderItems = pendingDeleteItems.filter(i => Boolean(i.in_overrides_folder && i.overrides_folder_name));
    if (modCheckDeleteCustomFolderWarning) {
      if (customFolderItems.length > 0) {
        const folderName = customFolderItems[0].overrides_folder_name;
        modCheckDeleteCustomFolderWarning.style.display = 'block';
        if (modCheckDeleteCustomFolderWarningText) {
          modCheckDeleteCustomFolderWarningText.textContent = pendingDeleteItems.length === 1
            ? t(
                'overrides.delete_custom_folder_warn_single',
                { folder: folderName },
                `⚠️ Внимание! Этот мод находится в вашей выбранной папке Override-замен «Mods / ${folderName}». Убедитесь, что действительно хотите удалить мод из своей папки!`
              )
            : t(
                'overrides.delete_custom_folder_warn_multi',
                { count: customFolderItems.length, folder: folderName },
                `⚠️ Внимание! Среди выбранных для удаления есть моды (${customFolderItems.length} шт.) из вашей папки Override-замен «Mods / ${folderName}». Они отмечены в списке ниже — вы можете исключить их кнопкой «×».`
              );
        }
      } else {
        modCheckDeleteCustomFolderWarning.style.display = 'none';
      }
    }

    // Refresh backup folder display & checkbox
    const savedBackup = (localStorage.getItem('modcheck_backup_folder') || '').trim();
    const backupPref = localStorage.getItem('modcheck_backup_before_delete');
    const isBackupActive = (backupPref === 'true') && Boolean(savedBackup);
    if (cbModCheckBackupBeforeDelete) {
      cbModCheckBackupBeforeDelete.checked = isBackupActive;
      const wrap = document.getElementById('modCheckBackupFolderWrap');
      if (wrap) wrap.style.opacity = isBackupActive ? '1' : '0.4';
    }
    if (modCheckBackupFolderPath) {
      modCheckBackupFolderPath.textContent = savedBackup || t('modcheck.delete_backup_not_selected', {}, '(Не выбрана — нажмите кнопку выбора)');
      modCheckBackupFolderPath.title = savedBackup;
    }

    if (btnExecuteModCheckDeleteConfirmText) {
      const confirmLabel = pendingDeleteOptions.confirmBtnText || t('modcheck.delete_modal_btn_confirm', {}, 'Удалить');
      btnExecuteModCheckDeleteConfirmText.textContent = `${confirmLabel} (${totalCount})`;
    }

    // Check for dangerous duplicate deletions (where all copies are selected)
    const dangerousDups = getDangerousDuplicateDeletions(pendingDeleteItems);
    lastRenderedDangerousDups = dangerousDups;
    const hasDangerousDups = dangerousDups.length > 0;

    if (modCheckDeleteAllDuplicatesWarning) {
      modCheckDeleteAllDuplicatesWarning.style.display = hasDangerousDups ? 'block' : 'none';
    }

    if (hasDangerousDups) {
      if (modCheckDeleteAllDupsWarningHeading) {
        modCheckDeleteAllDupsWarningHeading.textContent = t(
          'modcheck.delete_dups_warning_title_count',
          { count: dangerousDups.length },
          `Внимание: выбран и оригинал, и дубликат (${dangerousDups.length})!`
        );
      }
      if (modCheckDeleteAllDupsWarningList) {
        modCheckDeleteAllDupsWarningList.innerHTML = dangerousDups.map(d => {
          const copiesText = t('modcheck.all_dups_warning_item', { count: d.totalCopies }, `Все ${d.totalCopies} копии`);
          return `<div style="display: flex; align-items: center; justify-content: space-between; gap: 8px;">
            <span style="font-weight: 600; color: #fff; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">• ${escapeHtml(d.modName)}</span>
            <span style="color: #f59e0b; font-size: 11px; flex-shrink: 0;">(${escapeHtml(copiesText)})</span>
          </div>`;
        }).join('');
      }
    }

    const dangerousNormKeySet = getDangerousNormKeySet(dangerousDups);
    updateDeleteConfirmExecuteButtonState();
    scheduleBackupDiskSpaceCheck(60);

    // Summary badges: standalone vs merged
    let standaloneCount = 0;
    let mergedCount = 0;
    pendingDeleteItems.forEach(item => {
      if (item.is_merged) mergedCount++;
      else standaloneCount++;
    });

    if (modCheckDeleteConfirmSummaryBadges) {
      let badgesHtml = '';
      if (standaloneCount > 0) {
        badgesHtml += `<span style="color: var(--text-muted, #94a3b8); background: rgba(255,255,255,0.06); padding: 2px 7px; border-radius: 4px; font-weight: 500;">${t('modcheck.delete_modal_badge_standalone', { count: standaloneCount }, `Файлов: ${standaloneCount}`)}</span>`;
      }
      if (mergedCount > 0) {
        badgesHtml += `<span style="color: #38bdf8; background: rgba(56,189,248,0.12); padding: 2px 7px; border-radius: 4px; font-weight: 500;">${t('modcheck.delete_modal_badge_merged', { count: mergedCount }, `В Merge-паках: ${mergedCount}`)}</span>`;
      }
      modCheckDeleteConfirmSummaryBadges.innerHTML = badgesHtml;
    }

    // Update existing list rows if excluding one copy cleared a dangerous duplicate group
    if (modCheckDeleteConfirmList) {
      modCheckDeleteConfirmList.querySelectorAll('.modcheck-delete-confirm-item.is-dangerous-dup').forEach(el => {
        const nk = el.dataset.normKey || '';
        if (!dangerousNormKeySet.has(nk)) {
          el.classList.remove('is-dangerous-dup');
          const warnBadge = el.querySelector('.modcheck-delete-confirm-badge-warn');
          if (warnBadge) warnBadge.remove();
        }
      });
    }

    return dangerousNormKeySet;
  }

  function getDuplicateBadgeTooltip(item) {
    if (!item) return '';
    const selfNormPath = normPath(item.file_path || '');
    const selfSubNorm = (item.submod_name || '').toLowerCase().trim();
    const selfIdx = (item.submod_index !== undefined && item.submod_index !== null) ? String(item.submod_index) : '';

    const partners = [];
    const seenPartner = new Set();

    const addPartner = (filePath, isMerged, submodName, displayName, subIdx) => {
      if (!filePath) return;
      const np = normPath(filePath);
      const sn = (submodName || '').toLowerCase().trim();
      const sIdxStr = (subIdx !== undefined && subIdx !== null) ? String(subIdx) : '';
      // Skip self reference
      if (np === selfNormPath) {
        if (!item.is_merged && !isMerged) return;
        if (item.is_merged && isMerged && sn === selfSubNorm && (!sIdxStr || !selfIdx || sIdxStr === selfIdx)) return;
      }
      const pKey = `${np}:::${isMerged ? '1' : '0'}:::${sn}:::${sIdxStr}`;
      if (seenPartner.has(pKey)) return;
      seenPartner.add(pKey);
      partners.push({
        file_path: filePath,
        is_merged: Boolean(isMerged),
        submod_name: submodName || null,
        name: displayName || null,
      });
    };

    if (item.dup_target_file) {
      addPartner(
        item.dup_target_file,
        item.dup_target_is_merged,
        item.dup_target_submod,
        item.dup_target_name,
        item.dup_target_submod_index
      );
    }

    const lookupKey = item.key || ((item.is_merged && item.submod_name) ? `${item.file_path}:::${item.submod_name}` : item.file_path);
    const info = lookupKey ? getModInfoByKey(lookupKey) : null;
    if (info) {
      if (info.dup_target_file) {
        addPartner(info.dup_target_file, info.dup_target_is_merged, info.dup_target_submod, info.dup_target_name, null);
      }
      if (Array.isArray(info.issues)) {
        for (let i = 0; i < info.issues.length; i++) {
          const iss = info.issues[i];
          if (iss && iss.type === 'duplicate' && !iss.is_collision && iss.dup_target_file) {
            addPartner(iss.dup_target_file, iss.dup_target_is_merged, iss.dup_target_submod, iss.dup_target_name, iss.dup_target_submod_index);
          }
        }
      }
    }

    if (partners.length === 0) return '';

    const primary = partners[0];
    const packName = primary.file_path.split(/[\\/]/).pop() || primary.name || primary.file_path;
    let msg = '';
    if (primary.is_merged && primary.submod_name && normPath(primary.file_path) === selfNormPath) {
      msg = t(
        'modcheck.dup_tooltip_intra',
        { submod: primary.submod_name, pack: packName, path: primary.file_path },
        `Повторная копия подмода «${primary.submod_name}» в том же Merge-паке «${packName}»\nРасположение: ${primary.file_path}`
      );
    } else if (primary.is_merged && primary.submod_name) {
      msg = t(
        'modcheck.dup_tooltip_submod',
        { submod: primary.submod_name, pack: packName, path: primary.file_path },
        `Дубликат подмода «${primary.submod_name}» (в «${packName}»)\nРасположение: ${primary.file_path}`
      );
    } else {
      const fName = packName || primary.name || primary.file_path;
      msg = t(
        'modcheck.dup_tooltip_file',
        { name: fName, path: primary.file_path },
        `Дубликат файла «${fName}»\nРасположение: ${primary.file_path}`
      );
    }

    if (partners.length > 1) {
      msg += t('modcheck.dup_tooltip_more', { count: partners.length - 1 }, `\nИ ещё копий: ${partners.length - 1}`);
    }
    return msg;
  }

  function buildDeleteConfirmItemHtml(item, dangerousNormKeySet, confirmUid) {
    let icon = '📄';
    if (item.is_merged) icon = '👗';
    else if ((item.file_name || '').toLowerCase().endsWith('.ts4script')) icon = '📜';

    const subName = item.submod_name || item.display_name || item.name || '';
    const packName = item.file_name || (item.file_path ? item.file_path.split(/[\\/]/).pop() : '');
    const displayName = item.is_merged ? (subName || packName) : (packName || item.file_path);

    let mergeBadge = '';
    let pathHtml = '';
    let nameInnerHtml = '';
    if (item.is_merged) {
      mergeBadge = `<span class="modcheck-delete-confirm-badge-merge">${escapeHtml(t('modcheck.badge_merge_pack', {}, 'Merge-пак'))}</span>`;
      const inPackText = t('modcheck.delete_modal_in_pack', { file: packName }, `внутри «${packName}»`);
      pathHtml = `<div class="modcheck-delete-confirm-path" title="${escapeHtml(item.file_path)}">📦 <span class="modcheck-delete-pack-in">${escapeHtml(inPackText)}</span> · ${escapeHtml(item.file_path)}</div>`;
      const subLabel = t('modcheck.submod_label', {}, 'Подмод:');
      nameInnerHtml = `<span class="modcheck-delete-confirm-name" title="${escapeHtml(displayName)}"><span class="modcheck-delete-submod-label">${escapeHtml(subLabel)}</span><strong class="modcheck-delete-submod-title">${escapeHtml(displayName)}</strong></span>`;
    } else {
      pathHtml = `<div class="modcheck-delete-confirm-path" title="${escapeHtml(item.file_path)}">${escapeHtml(item.file_path)}</div>`;
      nameInnerHtml = `<span class="modcheck-delete-confirm-name" title="${escapeHtml(displayName)}">${escapeHtml(displayName)}</span>`;
    }

    const dupTooltip = getDuplicateBadgeTooltip(item);
    const normKey = getPendingDeleteItemNormKey(item);
    const isDangerousDup = dangerousNormKeySet.has(normKey);
    let dupWarnBadge = '';
    if (isDangerousDup) {
      const baseWarnTip = t('modcheck.badge_all_copies_tooltip', {}, 'Выбраны все существующие копии мода — удаление приведет к полному исчезновению мода');
      const warnTip = dupTooltip ? `${baseWarnTip}\n${dupTooltip}` : baseWarnTip;
      dupWarnBadge = `<span class="modcheck-delete-confirm-badge-warn" style="background: rgba(245, 158, 11, 0.22); border: 1px solid rgba(245, 158, 11, 0.5); color: #fbbf24; font-size: 10px; font-weight: 700; padding: 2px 6px; border-radius: 4px; cursor: help;" title="${escapeHtml(warnTip)}">${escapeHtml(t('modcheck.badge_all_copies_selected', {}, '⚠️ Оригинал и дубликат (полное удаление)'))}</span>`;
    }

    let catBadges = '';
    const isCustomOverrides = Boolean(item.in_overrides_folder && item.overrides_folder_name);
    if (isCustomOverrides) {
      const customLabel = t(
        'overrides.delete_custom_folder_badge',
        { folder: item.overrides_folder_name },
        `Ваша папка (${item.overrides_folder_name})`
      );
      const customTip = t(
        'overrides.delete_custom_folder_warn_single',
        { folder: item.overrides_folder_name },
        `⚠️ Внимание! Этот мод находится в вашей выбранной папке Override-замен «Mods / ${item.overrides_folder_name}». Убедитесь, что действительно хотите удалить мод из своей папки!`
      );
      catBadges += `<span class="modcheck-delete-custom-folder-badge" title="${escapeHtml(customTip)}">⚠️ 📁 ${escapeHtml(customLabel)}</span> `;
    }
    if (item.problemCategories && item.problemCategories.length > 0) {
      catBadges += item.problemCategories.slice(0, 2).map(c => {
        const isDupBadge = dupTooltip && /дубликат|duplicate/i.test(String(c));
        const titleAttr = isDupBadge ? ` title="${escapeHtml(dupTooltip)}"` : '';
        return `<span class="modcheck-delete-confirm-badge-cat"${titleAttr}>${escapeHtml(c)}</span>`;
      }).join(' ');
    }
    if (dupWarnBadge) {
      catBadges = catBadges ? `${dupWarnBadge} ${catBadges}` : dupWarnBadge;
    }

    let sizeText = '';
    if (item.is_merged) {
      const pkFmt = item.file_size_formatted || (item.file_size ? formatModFileSize(item.file_size) : '');
      const smFmt = item.submod_size_formatted || (item.submod_size ? formatModFileSize(item.submod_size) : '');
      if (smFmt) {
        sizeText = pkFmt ? `${smFmt} (${t('modcheck.size_pack_label', {}, 'пак')}: ${pkFmt})` : smFmt;
      } else if (pkFmt) {
        sizeText = `(${t('modcheck.size_pack_label', {}, 'пак')}: ${pkFmt})`;
      }
    } else if (item.file_size_formatted || item.file_size) {
      sizeText = item.file_size_formatted || formatModFileSize(item.file_size);
    }
    const sizeHtml = sizeText
      ? `<span class="modcheck-delete-confirm-size">${escapeHtml(sizeText)}</span>`
      : '';

    return `
      <div class="modcheck-delete-confirm-item${isDangerousDup ? ' is-dangerous-dup' : ''}${isCustomOverrides ? ' is-custom-overrides-folder' : ''}" data-uid="${confirmUid}" data-norm-key="${escapeHtml(normKey)}">
        <span class="modcheck-delete-confirm-icon">${icon}</span>
        <div class="modcheck-delete-confirm-info">
          <div class="modcheck-delete-confirm-name-row">
            ${nameInnerHtml}
            ${mergeBadge}
            ${catBadges}
          </div>
          ${pathHtml}
        </div>
        ${sizeHtml}
        <button type="button" class="modcheck-delete-confirm-remove-btn" data-remove-key="${escapeHtml(item.key || '')}" data-uid="${confirmUid}" title="${escapeHtml(t('modcheck.delete_modal_exclude_item', {}, 'Исключить из удаления'))}">&times;</button>
      </div>
    `;
  }

  function renderDeleteConfirmEmptyState() {
    if (!modCheckDeleteConfirmList) return;
    modCheckDeleteConfirmList.innerHTML = `
      <div style="padding: 24px; text-align: center; color: var(--text-muted, #94a3b8); font-size: 13px;">
        ${t('modcheck.delete_modal_empty', {}, 'Нет выбранных модов для удаления')}
      </div>
    `;
  }

  function renderDeleteConfirmList() {
    if (!modCheckDeleteConfirmList) return;
    const renderToken = ++deleteConfirmRenderToken;
    const dangerousNormKeySet = refreshDeleteConfirmHeaderAndWarnings();
    const totalCount = pendingDeleteItems.length;

    if (totalCount === 0) {
      renderDeleteConfirmEmptyState();
      return;
    }

    const snapshot = pendingDeleteItems.slice();
    for (let i = 0; i < snapshot.length; i++) {
      if (!deleteConfirmUidByItem.has(snapshot[i])) {
        deleteConfirmUidByItem.set(snapshot[i], nextDeleteConfirmUid++);
      }
    }

    const SYNC_CHUNK = 250;
    const CHUNK_SIZE = 300;
    const syncLimit = Math.min(snapshot.length, SYNC_CHUNK);
    const initialParts = [];
    for (let i = 0; i < syncLimit; i++) {
      const it = snapshot[i];
      initialParts.push(buildDeleteConfirmItemHtml(it, dangerousNormKeySet, deleteConfirmUidByItem.get(it)));
    }
    modCheckDeleteConfirmList.innerHTML = initialParts.join('');

    if (snapshot.length <= SYNC_CHUNK) {
      return;
    }

    let cursor = SYNC_CHUNK;
    function appendNextChunk() {
      if (renderToken !== deleteConfirmRenderToken || !modCheckDeleteConfirmList) return;
      const activeSet = new Set(pendingDeleteItems);
      const currentDangerousSet = getDangerousNormKeySet(lastRenderedDangerousDups);
      const chunkParts = [];
      const end = Math.min(snapshot.length, cursor + CHUNK_SIZE);
      for (let i = cursor; i < end; i++) {
        const it = snapshot[i];
        if (!activeSet.has(it)) continue;
        chunkParts.push(buildDeleteConfirmItemHtml(it, currentDangerousSet, deleteConfirmUidByItem.get(it)));
      }
      if (chunkParts.length > 0) {
        modCheckDeleteConfirmList.insertAdjacentHTML('beforeend', chunkParts.join(''));
      }
      cursor = end;
      if (cursor < snapshot.length) {
        requestAnimationFrame(appendNextChunk);
      }
    }
    requestAnimationFrame(appendNextChunk);
  }

  function isCopyLikeFilename(name) {
    if (!name) return false;
    const stem = String(name).replace(/\.(package|ts4script)(off)?$/i, '').trim();
    return /(\(\d+\)|\[\d+\]|[-_\s]+(copy|kopiya|копия|dup|duplicate)\b)/i.test(stem);
  }

  function getAutoDupStableKey(item) {
    if (!item || !item.file_path) return '';
    const nPath = normPath(item.file_path);
    if (item.is_merged && item.submod_name) {
      const idxPart = (item.submod_index !== undefined && item.submod_index !== null) ? String(item.submod_index) : '';
      return `${nPath}:::${String(item.submod_name).toLowerCase().trim()}:::sub_${idxPart}`;
    }
    return nPath;
  }

  function pickPrimaryStandaloneDuplicate(copies) {
    if (!Array.isArray(copies) || copies.length === 0) return null;
    const sorted = copies.slice().sort((a, b) => {
      const aWhite = whitelistedModKeys.has(a.file_path) ? 0 : 1;
      const bWhite = whitelistedModKeys.has(b.file_path) ? 0 : 1;
      if (aWhite !== bWhite) return aWhite - bWhite;

      const aOff = /off$/i.test(a.file_path || '') ? 1 : 0;
      const bOff = /off$/i.test(b.file_path || '') ? 1 : 0;
      if (aOff !== bOff) return aOff - bOff;

      const aCfg = (a.is_config_file || a.resource_type === 'Config') ? 0 : 1;
      const bCfg = (b.is_config_file || b.resource_type === 'Config') ? 0 : 1;
      if (aCfg !== bCfg) return aCfg - bCfg;

      const aCopy = isCopyLikeFilename(a.file_name || a.file_path) ? 1 : 0;
      const bCopy = isCopyLikeFilename(b.file_name || b.file_path) ? 1 : 0;
      if (aCopy !== bCopy) return aCopy - bCopy;

      const aDepth = String(a.file_path || '').split(/[\\/]/).length;
      const bDepth = String(b.file_path || '').split(/[\\/]/).length;
      if (aDepth !== bDepth) return aDepth - bDepth;

      const aPrim = a.is_primary_clone ? 0 : 1;
      const bPrim = b.is_primary_clone ? 0 : 1;
      if (aPrim !== bPrim) return aPrim - bPrim;

      const aLen = String(a.file_path || '').length;
      const bLen = String(b.file_path || '').length;
      if (aLen !== bLen) return aLen - bLen;

      return String(a.file_path || '').localeCompare(String(b.file_path || ''));
    });
    return sorted[0];
  }

  function pickPrimaryMergeDuplicate(copies) {
    if (!Array.isArray(copies) || copies.length === 0) return null;
    const sorted = copies.slice().sort((a, b) => {
      const aKey = `${a.file_path}:::${a.submod_name || ''}`;
      const bKey = `${b.file_path}:::${b.submod_name || ''}`;
      const aWhite = whitelistedModKeys.has(aKey) ? 0 : 1;
      const bWhite = whitelistedModKeys.has(bKey) ? 0 : 1;
      if (aWhite !== bWhite) return aWhite - bWhite;

      const aOff = /off$/i.test(a.file_path || '') ? 1 : 0;
      const bOff = /off$/i.test(b.file_path || '') ? 1 : 0;
      if (aOff !== bOff) return aOff - bOff;

      const aCopy = isCopyLikeFilename(a.file_name || a.file_path) ? 1 : 0;
      const bCopy = isCopyLikeFilename(b.file_name || b.file_path) ? 1 : 0;
      if (aCopy !== bCopy) return aCopy - bCopy;

      const aPackSz = Number(a.file_size || 0);
      const bPackSz = Number(b.file_size || 0);
      if (aPackSz !== bPackSz) return bPackSz - aPackSz;

      const aDepth = String(a.file_path || '').split(/[\\/]/).length;
      const bDepth = String(b.file_path || '').split(/[\\/]/).length;
      if (aDepth !== bDepth) return aDepth - bDepth;

      const aLen = String(a.file_path || '').length;
      const bLen = String(b.file_path || '').length;
      if (aLen !== bLen) return aLen - bLen;

      const cmp = String(a.file_path || '').localeCompare(String(b.file_path || ''));
      if (cmp !== 0) return cmp;
      return Number(a.submod_index || 0) - Number(b.submod_index || 0);
    });
    return sorted[0];
  }

  /**
   * Collects strictly safe duplicates with 100% identical byte size:
   * - standaloneItems: dup_md5_* groups (exact byte size + MD5 hash)
   * - intraItems: Merge Pack submod duplicates with exact submod_size match (both intra-pack dup_intra_* and cross-pack dup_sub_*)
   */
  function collectSafeAutoDeleteDuplicates() {
    const standaloneByGroup = new Map();
    const crossMergeByGroup = new Map();
    const intraByGroup = new Map();
    const exactCatLabel = t('modcheck.auto_dedup_cat_exact', {}, '100% дубликат');
    const intraCatLabel = t('modcheck.auto_dedup_cat_intra', {}, 'Дубликат в Merge-паке (100%)');
    const crossMergeCatLabel = t('modcheck.auto_dedup_cat_cross_merge', {}, 'Дубликат между Merge-паками (100%)');

    (currentIssues || []).forEach(iss => {
      if (!iss || iss.type !== 'duplicate' || iss.is_collision || !iss.file_path) return;
      const gid = (iss.dup_group_id || '').trim().toLowerCase();
      if (!gid) return;

      if (!iss.is_merged && (iss.is_exact_md5 || gid.startsWith('dup_md5_'))) {
        let mapForGid = standaloneByGroup.get(gid);
        if (!mapForGid) {
          mapForGid = new Map();
          standaloneByGroup.set(gid, mapForGid);
        }
        const np = normPath(iss.file_path);
        if (!mapForGid.has(np)) {
          mapForGid.set(np, iss);
        }
      } else if (
        iss.is_merged &&
        gid.startsWith('dup_intra_') &&
        iss.submod_name &&
        iss.submod_index !== undefined &&
        iss.submod_index !== null &&
        iss.can_delete_submod
      ) {
        const modKey = `${iss.file_path}:::${iss.submod_name}`;
        if (whitelistedModKeys.has(modKey)) return;
        let mapForGid = intraByGroup.get(gid);
        if (!mapForGid) {
          mapForGid = new Map();
          intraByGroup.set(gid, mapForGid);
        }
        const subKey = `${normPath(iss.file_path)}:::${iss.submod_index}`;
        if (!mapForGid.has(subKey)) {
          mapForGid.set(subKey, iss);
        }
      } else if (
        iss.is_merged &&
        gid.startsWith('dup_sub_') &&
        iss.submod_name &&
        iss.can_delete_submod
      ) {
        let mapForGid = crossMergeByGroup.get(gid);
        if (!mapForGid) {
          mapForGid = new Map();
          crossMergeByGroup.set(gid, mapForGid);
        }
        const packSubKey = `${normPath(iss.file_path)}:::${String(iss.submod_name).toLowerCase().trim()}`;
        if (!mapForGid.has(packSubKey)) {
          mapForGid.set(packSubKey, iss);
        }
      }
    });

    const standaloneItems = [];
    let standaloneBytes = 0;
    let cleanedStandaloneGroups = 0;

    standaloneByGroup.forEach(copiesMap => {
      const copies = Array.from(copiesMap.values());
      if (copies.length < 2) return;

      const keepItem = pickPrimaryStandaloneDuplicate(copies);
      if (!keepItem) return;
      const keepBytes = Number(keepItem.file_size || 0);
      if (keepBytes <= 0) return;

      const groupToDelete = [];
      let keptCount = 0;
      for (let i = 0; i < copies.length; i++) {
        const c = copies[i];
        if (c === keepItem || whitelistedModKeys.has(c.file_path) || c.is_config_file || c.resource_type === 'Config') {
          keptCount++;
          continue;
        }
        const cBytes = Number(c.file_size || 0);
        if (cBytes > 0 && cBytes === keepBytes) {
          groupToDelete.push(c);
        } else {
          keptCount++;
        }
      }

      // Hard safety invariant: always keep at least 1 copy in every group
      if (keptCount < 1 || groupToDelete.length === 0) return;

      cleanedStandaloneGroups++;
      groupToDelete.forEach(c => {
        const b = Number(c.file_size || 0);
        standaloneBytes += b;
        standaloneItems.push({
          key: c.file_path,
          file_path: c.file_path,
          file_name: c.file_name || (c.file_path ? c.file_path.split(/[\\/]/).pop() : ''),
          is_merged: false,
          submod_name: null,
          submod_index: null,
          problemCategories: [exactCatLabel],
          file_size: b,
          file_size_formatted: c.file_size_formatted || formatModFileSize(b),
          dup_target_file: keepItem.file_path,
          dup_target_name: keepItem.file_name || (keepItem.file_path ? keepItem.file_path.split(/[\\/]/).pop() : ''),
          dup_target_is_merged: false,
          dup_target_submod: null,
        });
      });
    });

    const intraItems = [];
    let intraBytes = 0;
    let cleanedIntraGroups = 0;
    const crossDeletedFullKeys = new Set();
    const addedMergeStableKeys = new Set();

    // Cross-Merge-pack duplicates (exact submod_size match across different Merge packs)
    crossMergeByGroup.forEach(copiesMap => {
      const copies = Array.from(copiesMap.values());
      if (copies.length < 2) return;

      const keepItem = pickPrimaryMergeDuplicate(copies);
      if (!keepItem) return;
      const keepSubBytes = Number(keepItem.submod_size || 0);
      if (keepSubBytes <= 0) return;

      const groupToDelete = [];
      let keptCount = 0;
      for (let i = 0; i < copies.length; i++) {
        const c = copies[i];
        const cModKey = `${c.file_path}:::${c.submod_name}`;
        if (c === keepItem || whitelistedModKeys.has(cModKey)) {
          keptCount++;
          continue;
        }
        const cSubBytes = Number(c.submod_size || 0);
        if (cSubBytes > 0 && cSubBytes === keepSubBytes) {
          groupToDelete.push(c);
        } else {
          keptCount++;
        }
      }

      if (keptCount < 1 || groupToDelete.length === 0) return;

      cleanedIntraGroups++;
      groupToDelete.forEach(c => {
        const sb = Number(c.submod_size || 0);
        const sIdx = (c.submod_index !== undefined && c.submod_index !== null) ? c.submod_index : null;
        if (sIdx === null) {
          crossDeletedFullKeys.add(`${normPath(c.file_path)}:::${String(c.submod_name).toLowerCase().trim()}`);
        }
        const entry = {
          key: `${c.file_path}:::${c.submod_name}`,
          file_path: c.file_path,
          file_name: c.file_name || (c.file_path ? c.file_path.split(/[\\/]/).pop() : ''),
          is_merged: true,
          submod_name: c.submod_name,
          submod_index: sIdx,
          submod_size: sb,
          submod_size_formatted: c.submod_size_formatted || formatModFileSize(sb),
          file_size: Number(c.file_size || 0),
          file_size_formatted: c.file_size_formatted || '',
          problemCategories: [crossMergeCatLabel],
          dup_target_file: keepItem.file_path,
          dup_target_name: keepItem.file_name || (keepItem.file_path ? keepItem.file_path.split(/[\\/]/).pop() : ''),
          dup_target_is_merged: true,
          dup_target_submod: keepItem.submod_name,
          dup_target_submod_index: keepItem.submod_index !== undefined ? keepItem.submod_index : null,
        };
        const sk = getAutoDupStableKey(entry);
        if (!addedMergeStableKeys.has(sk)) {
          addedMergeStableKeys.add(sk);
          intraBytes += sb;
          intraItems.push(entry);
        }
      });
    });

    // Intra-Merge-pack duplicates (same submod repeated inside the same Merge pack)
    intraByGroup.forEach(copiesMap => {
      const copies = Array.from(copiesMap.values()).sort(
        (a, b) => Number(a.submod_index) - Number(b.submod_index)
      );
      if (copies.length < 2) return;

      const keepItem = copies[0];
      const keepSubBytes = Number(keepItem.submod_size || 0);
      if (keepSubBytes <= 0) return;

      const groupToDelete = [];
      let keptCount = 1; // keepItem always stays
      for (let i = 1; i < copies.length; i++) {
        const c = copies[i];
        if (Number(c.submod_index) === Number(keepItem.submod_index)) {
          continue;
        }
        const cSubBytes = Number(c.submod_size || 0);
        if (cSubBytes > 0 && cSubBytes === keepSubBytes) {
          groupToDelete.push(c);
        } else {
          keptCount++;
        }
      }

      if (keptCount < 1 || groupToDelete.length === 0) return;

      cleanedIntraGroups++;
      groupToDelete.forEach(c => {
        const packSubKey = `${normPath(c.file_path)}:::${String(c.submod_name).toLowerCase().trim()}`;
        if (crossDeletedFullKeys.has(packSubKey)) return;
        const sb = Number(c.submod_size || 0);
        const entry = {
          key: `${c.file_path}:::${c.submod_name}`,
          file_path: c.file_path,
          file_name: c.file_name || (c.file_path ? c.file_path.split(/[\\/]/).pop() : ''),
          is_merged: true,
          submod_name: c.submod_name,
          submod_index: c.submod_index,
          submod_size: sb,
          submod_size_formatted: c.submod_size_formatted || formatModFileSize(sb),
          file_size: Number(c.file_size || 0),
          file_size_formatted: c.file_size_formatted || '',
          problemCategories: [intraCatLabel],
          dup_target_file: keepItem.file_path,
          dup_target_name: keepItem.file_name || (keepItem.file_path ? keepItem.file_path.split(/[\\/]/).pop() : ''),
          dup_target_is_merged: true,
          dup_target_submod: keepItem.submod_name,
          dup_target_submod_index: keepItem.submod_index,
        };
        const sk = getAutoDupStableKey(entry);
        if (!addedMergeStableKeys.has(sk)) {
          addedMergeStableKeys.add(sk);
          intraBytes += sb;
          intraItems.push(entry);
        }
      });
    });

    const totalDupGroups = getCachedActiveDuplicateClusters().length;
    return {
      standaloneItems,
      standaloneBytes,
      cleanedStandaloneGroups,
      intraItems,
      intraBytes,
      cleanedIntraGroups,
      totalDupGroups,
    };
  }

  function getCachedAutoDedupStats() {
    const lang = (window.i18n && typeof window.i18n.getCurrentLanguage === 'function')
      ? window.i18n.getCurrentLanguage()
      : (document.documentElement.lang || '');
    const cacheKey = `${issuesDataVersion}|${whitelistVersion}|${lang}`;
    if (cachedAutoDedupState.key === cacheKey && cachedAutoDedupState.result) {
      return cachedAutoDedupState.result;
    }
    const result = collectSafeAutoDeleteDuplicates();
    cachedAutoDedupState = { key: cacheKey, result };
    return result;
  }

  function updateAutoDedupToolbarButton() {
    if (!btnModCheckAutoDeleteDuplicates) return;
    const stats = getCachedAutoDedupStats();
    const standaloneCnt = stats.standaloneItems.length;
    const intraCnt = stats.intraItems.length;
    const totalAvail = standaloneCnt + intraCnt;

    btnModCheckAutoDeleteDuplicates.disabled = (totalAvail === 0);
    if (modCheckAutoDedupBadge) {
      if (standaloneCnt > 0) {
        modCheckAutoDedupBadge.textContent = `${standaloneCnt} · ${formatModFileSize(stats.standaloneBytes)}`;
      } else if (intraCnt > 0) {
        modCheckAutoDedupBadge.textContent = `Merge: ${intraCnt} · ${formatModFileSize(stats.intraBytes)}`;
      } else {
        modCheckAutoDedupBadge.textContent = '0';
      }
    }
    btnModCheckAutoDeleteDuplicates.title = totalAvail > 0
      ? t('modcheck.btn_auto_dedup_tooltip', {}, 'Безопасно удалить только 100% совпадающие по размеру и содержимому копии (по 1 оригиналу каждого мода сохранится)')
      : t('modcheck.btn_auto_dedup_empty_tooltip', {}, 'Нет безопасных 100% дубликатов по точному размеру (остались только отличающиеся по размеру или Merge-паки)');
  }

  function buildAutoDedupPendingItems(autoDup) {
    if (!autoDup || !autoDup.stats) return [];
    const excluded = autoDup.excludedKeys || new Set();
    const raw = autoDup.includeIntra
      ? autoDup.stats.standaloneItems.concat(autoDup.stats.intraItems)
      : autoDup.stats.standaloneItems.slice();
    return raw.filter(it => !excluded.has(getAutoDupStableKey(it)));
  }

  async function runBatchDeleteRequest(confirmedItems, backupDir) {
    const stillDangerous = (confirmedItems === pendingDeleteItems && Array.isArray(lastRenderedDangerousDups))
      ? lastRenderedDangerousDups
      : getDangerousDuplicateDeletions(confirmedItems);
    const isConfirmed = Boolean(cbModCheckConfirmAllDupsDelete && cbModCheckConfirmAllDupsDelete.checked);
    if (stillDangerous.length > 0 && !isConfirmed) {
      if (window.showToast) {
        window.showToast(t('modcheck.warn_both_orig_dup_selected_toast', { count: stillDangerous.length }, `⚠️ Внимание: для ${stillDangerous.length} модов выбраны и оригинал, и дубликат! Проверьте список перед удалением.`), 'warning');
      }
      return;
    }
    const payload = confirmedItems.map(i => ({
      file_path: i.file_path,
      is_merged: i.is_merged,
      submod_name: i.submod_name,
      submod_index: i.submod_index !== undefined ? i.submod_index : null
    }));

    try {
      setDeleteModalLoadingState(true);
      startDeleteProgressPolling(payload.length);
      const res = await fetch('/api/mods/checker/action', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'batch_delete', items: payload, backup_dir: backupDir })
      });
      const data = await res.json();
      stopDeleteProgressPolling();
      if (data.success) {
        if (typeof window.clearTrayFrontendCaches === 'function') window.clearTrayFrontendCaches();
        updateDeleteModalProgress(payload.length, payload.length, '');
        const itemsToPrune = Array.isArray(data.deleted_items) ? data.deleted_items : confirmedItems;
        removeDeletedItemsBatchFromState(itemsToPrune);
        const delCount = data.deleted_count != null ? data.deleted_count : itemsToPrune.length;
        const errCount = Array.isArray(data.errors) ? data.errors.length : 0;
        if (errCount > 0) {
          if (window.showToast) {
            window.showToast(
              t('modcheck.batch_delete_partial_error', { deleted: delCount, failed: errCount }, `Удалено: ${delCount}, не удалось удалить: ${errCount}`),
              'warning'
            );
          }
        } else if (data.backed_up_count > 0 && data.backup_dir) {
          if (window.showToast) {
            window.showToast(t('modcheck.backup_saved_toast', { count: delCount, folder: data.backup_dir }, `Удалено: ${delCount}. Бэкап сохранен в: ${data.backup_dir}`), 'success');
          }
        } else if (window.showToast) {
          window.showToast(t('modcheck.batch_deleted_toast', { count: delCount }, `Удалено модов: ${delCount}`), 'success');
        }
        closeModCheckDeleteConfirmModal(true);
        loadResults();
      } else if (window.showToast) {
        window.showToast(data.error || t('modcheck.delete_failed', {}, 'Ошибка пакетного удаления'), 'error');
      }
    } catch (e) {
      console.error('[ModCheck] Error during batch delete:', e);
      if (window.showToast) {
        window.showToast(String(e && e.message ? e.message : e), 'error');
      }
    } finally {
      setDeleteModalLoadingState(false);
    }
  }

  function executeAutoDeleteDuplicates() {
    const stats = collectSafeAutoDeleteDuplicates();
    if (stats.standaloneItems.length === 0 && stats.intraItems.length === 0) {
      if (window.showToast) {
        window.showToast(t('modcheck.auto_dedup_no_items_toast', {}, 'Нет безопасных дубликатов со 100% совпадением размера'), 'info');
      }
      return;
    }

    const autoDup = {
      stats,
      includeIntra: false,
      excludedKeys: new Set(),
    };
    const initialItems = buildAutoDedupPendingItems(autoDup);

    openModCheckDeleteConfirmModal(
      initialItems,
      async (confirmedItems, backupDir) => {
        await runBatchDeleteRequest(confirmedItems, backupDir);
      },
      {
        title: t('modcheck.auto_dedup_modal_title', {}, 'Автоудаление 100% дубликатов'),
        heading: t('modcheck.auto_dedup_modal_heading', {}, 'Удалить точные дубликаты, совпадающие на 100% по размеру?'),
        warning: t('modcheck.auto_dedup_modal_warning', {}, '🛡️ Безопасный режим: по каждому моду сохраняется 1 оригинал. Отличающиеся по размеру версии и спорные файлы пропущены.'),
        confirmBtnText: t('modcheck.auto_dedup_confirm_btn', {}, 'Удалить дубликаты'),
        autoDup,
      }
    );
  }

  function executeBatchDelete() {
    const cnt = selectedModKeys.size;
    if (cnt === 0) return;

    const itemsToDelete = [];
    selectedModKeys.forEach(modKey => {
      const info = getModInfoByKey(modKey);
      if (info) {
        itemsToDelete.push({
          key: info.key,
          file_path: info.file_path,
          file_name: info.file_name,
          is_merged: info.is_merged,
          submod_name: info.submod_name,
          submod_index: info.submod_index !== undefined ? info.submod_index : null,
          problemCategories: info.problemCategories || [],
          file_size_formatted: info.file_size_formatted || '',
        });
      }
    });

    if (itemsToDelete.length === 0) return;

    openModCheckDeleteConfirmModal(itemsToDelete, async (confirmedItems, backupDir) => {
      await runBatchDeleteRequest(confirmedItems, backupDir);
    });
  }

  // =========================================================================
  // Initialization & Event Listeners
  // =========================================================================

  function initEvents() {
    if (!window._headerDropdownMenuBound) {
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
    }

    const menuItemModChecker = document.getElementById('menuItemModChecker');
    if (menuItemModChecker && !menuItemModChecker.getAttribute('onclick')) {
      menuItemModChecker.addEventListener('click', () => {
        openModCheckerModal();
      });
    }

    const menuItemDeleteLocalthumbcache = document.getElementById('menuItemDeleteLocalthumbcache');
    if (menuItemDeleteLocalthumbcache && !menuItemDeleteLocalthumbcache.getAttribute('onclick')) {
      menuItemDeleteLocalthumbcache.addEventListener('click', (e) => {
        e.stopPropagation();
        closeDropdownMenu();
        if (typeof window.openDeleteLocalthumbcacheModal === 'function') {
          window.openDeleteLocalthumbcacheModal();
        } else {
          const modal = document.getElementById('deleteLocalthumbcacheConfirmModal');
          if (modal) {
            if (typeof window.bringModalToFront === 'function') window.bringModalToFront(modal);
            modal.style.display = 'flex';
            modal.classList.add('active');
          }
          if (typeof window.loadLocalthumbcacheInfo === 'function') {
            window.loadLocalthumbcacheInfo();
          }
        }
      });
    }

    if (!window._headerDropdownMenuBound) {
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
    }

    if (btnCloseModCheckModal) {
      btnCloseModCheckModal.addEventListener('click', closeModCheckerModal);
    }

    if (btnModCheckMaximize) {
      btnModCheckMaximize.addEventListener('click', () => {
        const isMax = modCheckerModal && modCheckerModal.classList.contains('is-maximized');
        setModCheckerMaximized(!isMax);
      });
    }

    if (btnModCheckHelp) {
      btnModCheckHelp.addEventListener('click', openModCheckHelpModal);
    }

    if (btnCloseModCheckHelpModal) {
      btnCloseModCheckHelpModal.addEventListener('click', closeModCheckHelpModal);
    }

    if (btnModCheckHelpOk) {
      btnModCheckHelpOk.addEventListener('click', closeModCheckHelpModal);
    }

    if (cbModCheckHelpDontShowAgain) {
      cbModCheckHelpDontShowAgain.addEventListener('change', () => {
        localStorage.setItem('modcheck_hide_warning_modal', cbModCheckHelpDontShowAgain.checked ? 'true' : 'false');
      });
    }

    if (modCheckHelpModal) {
      modCheckHelpModal.addEventListener('click', (e) => {
        if (e.target === modCheckHelpModal) {
          closeModCheckHelpModal();
        }
      });
    }

    if (btnModCheckStart) {
      btnModCheckStart.addEventListener('click', startScan);
    }

    if (btnModCheckCancel) {
      btnModCheckCancel.addEventListener('click', cancelScan);
    }

    if (btnModCheckRescan) {
      btnModCheckRescan.addEventListener('click', startScan);
    }

    if (btnModCheckExport) {
      btnModCheckExport.addEventListener('click', () => {
        window.open('/api/mods/checker/export', '_blank');
      });
    }

    if (btnModCheckBatchDelete) {
      btnModCheckBatchDelete.addEventListener('click', executeBatchDelete);
    }

    // Pagination events
    if (btnModCheckPagePrev) {
      btnModCheckPagePrev.addEventListener('click', () => {
        if (currentPage > 1) {
          currentPage--;
          renderTable();
          if (modCheckerTableWrapper) modCheckerTableWrapper.scrollTop = 0;
        }
      });
    }

    if (btnModCheckPageNext) {
      btnModCheckPageNext.addEventListener('click', () => {
        currentPage++;
        renderTable();
        if (modCheckerTableWrapper) modCheckerTableWrapper.scrollTop = 0;
      });
    }

    if (modCheckPageSizeSelect) {
      modCheckPageSizeSelect.addEventListener('change', () => {
        pageSize = modCheckPageSizeSelect.value;
        currentPage = 1;
        allModeLimit = ALL_MODE_STEP;
        renderTable();
        if (modCheckerTableWrapper) modCheckerTableWrapper.scrollTop = 0;
      });
    }

    // Search input (debounced for 20k+ issue lists)
    if (modCheckSearchInput) {
      modCheckSearchInput.addEventListener('input', () => {
        searchQuery = modCheckSearchInput.value;
        currentPage = 1;
        allModeLimit = ALL_MODE_STEP;
        if (searchDebounceTimer) clearTimeout(searchDebounceTimer);
        searchDebounceTimer = setTimeout(() => {
          searchDebounceTimer = null;
          renderTable();
        }, 220);
      });
    }

    // Filter tabs
    document.querySelectorAll('#modCheckerModal .mod-checker-tab-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        document.querySelectorAll('#modCheckerModal .mod-checker-tab-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        activeTab = btn.dataset.tab;
        currentPage = 1;
        allModeLimit = ALL_MODE_STEP;
        updateSubToolbar();
        renderTable();
      });
    });

    // Stat cards click -> switch filter tab
    document.querySelectorAll('#modCheckerModal .mod-checker-stat-card[data-stat-tab]').forEach(card => {
      card.addEventListener('click', () => {
        const targetTab = card.dataset.statTab;
        const matchingBtn = document.querySelector(`#modCheckerModal .mod-checker-tab-btn[data-tab="${targetTab}"]`);
        if (matchingBtn) {
          matchingBtn.click();
        }
      });
    });

    // Mod Diagnostics Context Menu Item Actions
    const ctxOpenS4S = document.getElementById('ctxModCheckOpenS4S');
    if (ctxOpenS4S) {
      ctxOpenS4S.addEventListener('click', () => {
        if (currentCtxMod && currentCtxMod.file_path) {
          const targetMod = currentCtxMod;
          const targetKey = targetMod.key || (targetMod.is_merged && targetMod.submod_name ? `${targetMod.file_path}:::${targetMod.submod_name}` : targetMod.file_path);
          if (deletedModKeys.has(targetKey) || (!targetMod.is_merged && deletedModPaths.has(normPath(targetMod.file_path)))) {
            if (window.showToast) window.showToast(t('modcheck.err_file_deleted', {}, 'Этот файл уже был удален с диска'), 'warning');
            closeModCheckContextMenu();
            return;
          }
          openModInSims4Studio(targetMod.file_path);
        }
        closeModCheckContextMenu();
      });
    }

    const ctxOpenFolder = document.getElementById('ctxModCheckOpenFolder');
    if (ctxOpenFolder) {
      ctxOpenFolder.addEventListener('click', () => {
        if (currentCtxMod && currentCtxMod.file_path) {
          fetch(`/api/open_folder?path=${encodeURIComponent(currentCtxMod.file_path)}`).catch(() => { });
        }
        closeModCheckContextMenu();
      });
    }

    const ctxSearchGoogle = document.getElementById('ctxModCheckSearchGoogle');
    if (ctxSearchGoogle) {
      ctxSearchGoogle.addEventListener('click', () => {
        if (!currentCtxMod) {
          closeModCheckContextMenu();
          return;
        }
        const targetMod = currentCtxMod;
        closeModCheckContextMenu();
        const rawName = targetMod.submod_name || targetMod.file_name || (targetMod.file_path ? targetMod.file_path.split(/[\\/]/).pop() : '');
        const cleanName = (rawName || '')
          .replace(/\.package(off)?$/i, '')
          .replace(/[\s_]+package$/i, '')
          .trim();
        if (cleanName) {
          const hasSims4 = /sims\s*4/i.test(cleanName);
          const queryTerm = hasSims4 ? cleanName : `${cleanName} sims 4`;
          const searchUrl = `https://www.google.com/search?q=${encodeURIComponent(queryTerm)}`;
          window.open(searchUrl, '_blank');
        }
      });
    }

    const ctx3DView = document.getElementById('ctxModCheck3DView');
    if (ctx3DView) {
      ctx3DView.addEventListener('click', () => {
        if (!currentCtxMod || !currentCtxMod.file_path) {
          closeModCheckContextMenu();
          return;
        }

        const targetMod = currentCtxMod;
        closeModCheckContextMenu();
        openModPreview(targetMod);
      });
    }

    const ctxKeepThis = document.getElementById('ctxModCheckKeepThis');
    if (ctxKeepThis) {
    ctxKeepThis.addEventListener('click', () => {
      if (!currentCtxMod) {
        closeModCheckContextMenu();
        return;
      }

      const itemsToDelete = resolveDuplicateTargetsToDelete(currentCtxMod);
      if (itemsToDelete.length === 0) {
        closeModCheckContextMenu();
        return;
      }

      const keepName = currentCtxMod.is_merged
        ? (currentCtxMod.submod_name || currentCtxMod.file_name)
        : (currentCtxMod.file_name || currentCtxMod.file_path.split(/[\\/]/).pop());

      const hasMergedTarget = itemsToDelete.some(it => it.is_merged);
      const allMergedTarget = itemsToDelete.every(it => it.is_merged);

      let modalHeading = '';
      let modalWarning = '';

      if (allMergedTarget && itemsToDelete.length === 1) {
        const m = itemsToDelete[0];
        modalHeading = t('modcheck.keep_this_modal_heading_merge',
          { keepFile: keepName, submod: m.submod_name || m.file_name, pack: m.file_name },
          `Оставить «${keepName}» и удалить подмод «${m.submod_name || m.file_name}» из Merge-пака «${m.file_name}»?`
        );
        modalWarning = t('modcheck.keep_this_modal_warning_merge',
          { submod: m.submod_name || m.file_name, pack: m.file_name },
          `⚠️ Выбранный файл останется в папке Mods. Из пака «${m.file_name}» будет аккуратно вырезан ТОЛЬКО подмод «${m.submod_name || m.file_name}», сам файл Merge-пака и остальные моды в нем не пострадают.`
        );
      } else if (hasMergedTarget) {
        modalHeading = t('modcheck.keep_this_modal_heading', { keepFile: keepName }, `Оставить файл «${keepName}» и удалить дубликат?`);
        modalWarning = t('modcheck.keep_this_modal_warning_mixed', {},
          '⚠️ Выбранный файл останется в папке Mods. Найденные копии-дубликаты будут удалены (из Merge-паков будут вырезаны только соответствующие подмоды, без удаления самих паков).'
        );
      } else {
        modalHeading = t('modcheck.keep_this_modal_heading', { keepFile: keepName }, `Оставить файл «${keepName}» и удалить дубликат?`);
        modalWarning = t('modcheck.keep_this_modal_warning', {}, '⚠️ Выбранный файл останется в папке Mods, а найденные копии-дубликаты будут безвозвратно удалены с диска.');
      }

      const modalOpts = {
        title: t('modcheck.keep_this_modal_title', {}, 'Удаление копии-дубликата'),
        heading: modalHeading,
        warning: modalWarning,
        confirmBtnText: t('modcheck.btn_delete_duplicate', {}, 'Удалить дубликат')
      };

      openModCheckDeleteConfirmModal(itemsToDelete, async (confirmedItems, backupDir) => {
        try {
          setDeleteModalLoadingState(true);
          if (confirmedItems.length > 1) {
            startDeleteProgressPolling(confirmedItems.length);
          } else {
            updateDeleteModalProgress(0, confirmedItems.length, confirmedItems[0] ? (confirmedItems[0].submod_name || confirmedItems[0].file_name || '') : '');
          }

          let success = false;
          let backedUpCount = 0;
          let errMsg = null;

          if (confirmedItems.length === 1) {
            const target = confirmedItems[0];
            if (target.is_merged && target.submod_name) {
              const res = await fetch('/api/mods/checker/action', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                  action: 'delete_submod',
                  file_path: target.file_path,
                  submod_name: target.submod_name,
                  submod_index: target.submod_index !== undefined ? target.submod_index : null,
                  backup_dir: backupDir
                })
              });
              const data = await res.json();
              success = Boolean(data.success);
              if (data.backed_up) backedUpCount = 1;
              errMsg = data.error || data.message;
            } else {
              const res = await fetch('/api/mods/checker/action', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ action: 'delete_file', file_path: target.file_path, backup_dir: backupDir })
              });
              const data = await res.json();
              success = Boolean(data.success);
              if (data.backed_up) backedUpCount = 1;
              errMsg = data.error || data.message;
            }
          } else {
            const payload = confirmedItems.map(i => ({
              file_path: i.file_path,
              is_merged: Boolean(i.is_merged),
              submod_name: i.submod_name || null,
              submod_index: i.submod_index !== undefined ? i.submod_index : null
            }));
            const res = await fetch('/api/mods/checker/action', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ action: 'batch_delete', items: payload, backup_dir: backupDir })
            });
            const data = await res.json();
            success = Boolean(data.success);
            backedUpCount = data.backed_up_count || 0;
            errMsg = data.error || data.message;
          }

          if (success) {
            if (typeof window.clearTrayFrontendCaches === 'function') window.clearTrayFrontendCaches();
            removeDeletedItemsBatchFromState(confirmedItems);
            if (window.showToast) {
              const first = confirmedItems[0];
              if (backedUpCount > 0 && backupDir) {
                window.showToast(t('modcheck.backup_saved_toast', { count: confirmedItems.length, folder: backupDir }, `Удалено: ${confirmedItems.length}. Бэкап сохранен в: ${backupDir}`), 'success');
              } else if (first.is_merged && first.submod_name) {
                window.showToast(t('modcheck.dup_submod_deleted_toast', { submod: first.submod_name, pack: first.file_name }, `Подмод «${first.submod_name}» удален из Merge-пака «${first.file_name}»`), 'success');
              } else {
                window.showToast(t('modcheck.dup_deleted_toast', { target: first.file_name }, `Дубликат ${first.file_name} удален`), 'success');
              }
            }
            closeModCheckDeleteConfirmModal(true);
            loadResults();
          } else if (window.showToast) {
            window.showToast(errMsg || t('modcheck.delete_failed', {}, 'Ошибка удаления дубликата'), 'error');
          }
        } catch (err) {
          console.error('[ModCheck] Error in keep this:', err);
          if (window.showToast) {
            window.showToast(String(err && err.message ? err.message : err), 'error');
          }
        } finally {
          setDeleteModalLoadingState(false);
        }
      }, modalOpts);

      closeModCheckContextMenu();
    });
  }

    const ctxToggleDisable = document.getElementById('ctxModCheckToggleDisable');
    if (ctxToggleDisable) {
      ctxToggleDisable.addEventListener('click', async () => {
        if (currentCtxMod && currentCtxMod.file_path) {
          const p = currentCtxMod.file_path;
          try {
            const res = await fetch('/api/mods/checker/action', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ action: 'toggle_disable', file_path: p })
            });
            const data = await res.json();
            if (data.success) {
              if (typeof window.clearTrayFrontendCaches === 'function') window.clearTrayFrontendCaches();
              if (window.showToast) window.showToast(t('modcheck.disabled_toast', {}, 'Статус мода изменен'), 'info');
              loadResults();
            }
          } catch (err) {
            console.error(err);
          }
        }
        closeModCheckContextMenu();
      });
    }

    const ctxCopyPath = document.getElementById('ctxModCheckCopyPath');
    if (ctxCopyPath) {
      ctxCopyPath.addEventListener('click', async () => {
        if (currentCtxMod && currentCtxMod.file_path) {
          try {
            await navigator.clipboard.writeText(currentCtxMod.file_path);
            if (window.showToast) window.showToast(t('modcheck.path_copied_toast', {}, 'Путь к файлу скопирован в буфер'), 'info');
          } catch (err) {
            console.error(err);
          }
        }
        closeModCheckContextMenu();
      });
    }

    const ctxDeleteSubmod = document.getElementById('ctxModCheckDeleteSubmod');
    if (ctxDeleteSubmod) {
      ctxDeleteSubmod.addEventListener('click', () => {
        if (currentCtxMod && currentCtxMod.file_path && currentCtxMod.submod_name) {
          const modItem = {
            key: currentCtxMod.key || `${currentCtxMod.file_path}:::${currentCtxMod.submod_name}`,
            file_path: currentCtxMod.file_path,
            file_name: currentCtxMod.file_name || currentCtxMod.file_path.split(/[\\/]/).pop(),
            is_merged: true,
            submod_name: currentCtxMod.submod_name,
            submod_index: currentCtxMod.submod_index !== undefined ? currentCtxMod.submod_index : null,
            problemCategories: currentCtxMod.problemCategories || [],
            file_size_formatted: currentCtxMod.file_size_formatted || '',
            submod_size: currentCtxMod.submod_size || 0,
            submod_size_formatted: currentCtxMod.submod_size_formatted || '',
          };
          openModCheckDeleteConfirmModal([modItem], async (confirmedItems, backupDir) => {
            try {
              setDeleteModalLoadingState(true);
              const res = await fetch('/api/mods/checker/action', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                  action: 'delete_submod',
                  file_path: modItem.file_path,
                  submod_name: modItem.submod_name,
                  submod_index: modItem.submod_index !== undefined ? modItem.submod_index : null,
                  backup_dir: backupDir
                })
              });
              const data = await res.json();
              if (data.success) {
                if (typeof window.clearTrayFrontendCaches === 'function') window.clearTrayFrontendCaches();
                removeDeletedItemFromState(modItem.file_path, modItem.submod_name, modItem.submod_index);
                if (data.backed_up && backupDir) {
                  if (window.showToast) window.showToast(t('modcheck.backup_saved_toast', { count: 1, folder: backupDir }, `Подмод удален. Бэкап сохранен в: ${backupDir}`), 'success');
                } else if (window.showToast) {
                  window.showToast(t('modcheck.submod_deleted_toast', {}, 'Подмод успешно удален из Merge-пака'), 'success');
                }
                closeModCheckDeleteConfirmModal(true);
                loadResults();
              } else if (window.showToast) {
                window.showToast(data.error || t('modcheck.delete_failed', {}, 'Ошибка удаления подмода'), 'error');
              }
            } catch (err) {
              console.error('[ModCheck] Error deleting submod:', err);
              if (window.showToast) {
                window.showToast(String(err && err.message ? err.message : err), 'error');
              }
            } finally {
              setDeleteModalLoadingState(false);
            }
          });
        }
        closeModCheckContextMenu();
      });
    }

    const ctxDeleteFile = document.getElementById('ctxModCheckDeleteFile');
    if (ctxDeleteFile) {
      ctxDeleteFile.addEventListener('click', () => {
        if (currentCtxMod && currentCtxMod.file_path) {
          const modItem = {
            key: currentCtxMod.key || currentCtxMod.file_path,
            file_path: currentCtxMod.file_path,
            file_name: currentCtxMod.file_name || currentCtxMod.file_path.split(/[\\/]/).pop(),
            is_merged: false,
            submod_name: null,
            problemCategories: currentCtxMod.problemCategories || [],
            file_size_formatted: currentCtxMod.file_size_formatted || '',
          };
          openModCheckDeleteConfirmModal([modItem], async (confirmedItems, backupDir) => {
            try {
              setDeleteModalLoadingState(true);
              const res = await fetch('/api/mods/checker/action', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ action: 'delete_file', file_path: modItem.file_path, backup_dir: backupDir })
              });
              const data = await res.json();
              if (data.success) {
                if (typeof window.clearTrayFrontendCaches === 'function') window.clearTrayFrontendCaches();
                removeDeletedItemFromState(modItem.file_path, null);
                if (data.backed_up && backupDir) {
                  if (window.showToast) window.showToast(t('modcheck.backup_saved_toast', { count: 1, folder: backupDir }, `Мод удален. Бэкап сохранен в: ${backupDir}`), 'success');
                } else if (window.showToast) {
                  window.showToast(t('modcheck.deleted_toast', {}, 'Мод успешно удален'), 'success');
                }
                closeModCheckDeleteConfirmModal(true);
                loadResults();
              } else if (window.showToast) {
                window.showToast(data.error || t('modcheck.delete_failed', {}, 'Ошибка удаления'), 'error');
              }
            } catch (err) {
              console.error('[ModCheck] Error deleting file:', err);
              if (window.showToast) {
                window.showToast(String(err && err.message ? err.message : err), 'error');
              }
            } finally {
              setDeleteModalLoadingState(false);
            }
          });
        }
        closeModCheckContextMenu();
      });
    }

    if (modCheckDeleteConfirmList && !modCheckDeleteConfirmList.dataset.delegatedRemoveBound) {
      modCheckDeleteConfirmList.dataset.delegatedRemoveBound = '1';
      modCheckDeleteConfirmList.addEventListener('click', (e) => {
        const btn = e.target.closest('.modcheck-delete-confirm-remove-btn');
        if (!btn || isDeleteInProgress) return;
        e.stopPropagation();
        const removeKey = btn.dataset.removeKey;
        const uid = Number(btn.dataset.uid);
        const isAutoDupMode = Boolean(pendingDeleteOptions && pendingDeleteOptions.autoDup);
        if (removeKey && !isAutoDupMode) {
          selectedModKeys.delete(removeKey);
          updateBatchDeleteButton();
          try {
            const rowCheckbox = document.querySelector(`.mod-check-group-cb[data-mod-key="${CSS.escape(removeKey)}"], .mod-row-checkbox[data-mod-key="${CSS.escape(removeKey)}"]`);
            if (rowCheckbox) rowCheckbox.checked = false;
          } catch (ex) {
            // ignore
          }
        }
        if (!Number.isNaN(uid)) {
          const removeIdx = pendingDeleteItems.findIndex(it => deleteConfirmUidByItem.get(it) === uid);
          if (removeIdx >= 0) {
            const [removedItem] = pendingDeleteItems.splice(removeIdx, 1);
            if (isAutoDupMode && removedItem && pendingDeleteOptions.autoDup.excludedKeys) {
              pendingDeleteOptions.autoDup.excludedKeys.add(getAutoDupStableKey(removedItem));
            }
          }
        }
        const rowEl = btn.closest('.modcheck-delete-confirm-item');
        if (rowEl) rowEl.remove();
        refreshDeleteConfirmHeaderAndWarnings();
        if (pendingDeleteItems.length === 0) {
          renderDeleteConfirmEmptyState();
        }
      });
    }
    if (closeModCheckDeleteConfirmModalBtn) {
      closeModCheckDeleteConfirmModalBtn.addEventListener('click', closeModCheckDeleteConfirmModal);
    }
    if (btnCancelModCheckDeleteConfirm) {
      btnCancelModCheckDeleteConfirm.addEventListener('click', closeModCheckDeleteConfirmModal);
    }
    if (modCheckDeleteConfirmModal) {
      modCheckDeleteConfirmModal.addEventListener('click', (e) => {
        if (e.target === modCheckDeleteConfirmModal) {
          closeModCheckDeleteConfirmModal(true);
        }
      });
    }
    if (ctxModCheckToggleWhitelist) {
      ctxModCheckToggleWhitelist.addEventListener('click', () => {
        if (currentCtxMod) {
          const targetKeys = getWhitelistTargetKeys(currentCtxMod);
          const isIgnored = whitelistedModKeys.has(currentCtxMod.key);
          if (targetKeys.length > 1) {
            setWhitelistForMultipleMods(targetKeys, isIgnored);
          } else {
            toggleWhitelistMod(currentCtxMod.key);
          }
        }
        closeModCheckContextMenu();
      });
    }

    if (btnModCheckClearIgnored) {
      btnModCheckClearIgnored.addEventListener('click', () => {
        if (whitelistedModKeys.size === 0) return;
        openModCheckClearWhitelistModal();
      });
    }

    if (btnCloseModCheckClearWhitelistModal) {
      btnCloseModCheckClearWhitelistModal.addEventListener('click', closeModCheckClearWhitelistModal);
    }
    if (btnCancelModCheckClearWhitelist) {
      btnCancelModCheckClearWhitelist.addEventListener('click', closeModCheckClearWhitelistModal);
    }
    if (modCheckClearWhitelistModal) {
      modCheckClearWhitelistModal.addEventListener('click', (e) => {
        if (e.target === modCheckClearWhitelistModal) {
          closeModCheckClearWhitelistModal();
        }
      });
    }
    if (btnConfirmModCheckClearWhitelist) {
      btnConfirmModCheckClearWhitelist.addEventListener('click', () => {
        whitelistedModKeys.clear();
        saveWhitelist();
        recalculateStatsFromIssues(lastStats);
        renderTable();
        if (btnModCheckClearIgnored) btnModCheckClearIgnored.style.display = 'none';
        closeModCheckClearWhitelistModal();
        if (window.showToast) {
          window.showToast(t('modcheck.toast_whitelist_cleared', {}, 'Белый список успешно очищен'), 'info');
        }
      });
    }

    if (btnModCheckAutoDeleteDuplicates) {
      btnModCheckAutoDeleteDuplicates.addEventListener('click', executeAutoDeleteDuplicates);
    }
    if (cbModCheckIncludeIntraMergeDups) {
      cbModCheckIncludeIntraMergeDups.addEventListener('change', () => {
        if (!pendingDeleteOptions || !pendingDeleteOptions.autoDup) return;
        pendingDeleteOptions.autoDup.includeIntra = Boolean(cbModCheckIncludeIntraMergeDups.checked);
        pendingDeleteItems = buildAutoDedupPendingItems(pendingDeleteOptions.autoDup);
        renderDeleteConfirmList();
      });
    }
    if (btnChangeModCheckBackupFolder) {
      btnChangeModCheckBackupFolder.addEventListener('click', () => {
        chooseBackupFolder();
      });
    }

    if (cbModCheckConfirmAllDupsDelete) {
      cbModCheckConfirmAllDupsDelete.addEventListener('change', () => {
        updateDeleteConfirmExecuteButtonState();
      });
    }

    if (cbModCheckBackupBeforeDelete) {
      cbModCheckBackupBeforeDelete.addEventListener('change', async () => {
        const isChecked = cbModCheckBackupBeforeDelete.checked;
        localStorage.setItem('modcheck_backup_before_delete', isChecked ? 'true' : 'false');
        const wrap = document.getElementById('modCheckBackupFolderWrap');
        if (wrap) wrap.style.opacity = isChecked ? '1' : '0.4';
        if (isChecked) {
          let cur = (localStorage.getItem('modcheck_backup_folder') || '').trim();
          if (!cur) {
            cur = await chooseBackupFolder() || '';
          }
          if (cur) {
            scheduleBackupDiskSpaceCheck(0, cur);
          } else {
            resetBackupSpaceStatus();
            updateDeleteConfirmExecuteButtonState();
          }
        } else {
          if (backupSpaceDebounceTimer) {
            clearTimeout(backupSpaceDebounceTimer);
            backupSpaceDebounceTimer = null;
          }
          backupSpaceCheckToken++;
          resetBackupSpaceStatus();
          updateDeleteConfirmExecuteButtonState();
        }
      });
    }

    if (btnExecuteModCheckDeleteConfirm) {
      btnExecuteModCheckDeleteConfirm.addEventListener('click', async () => {
        if (isDeleteInProgress) return;
        if (typeof pendingDeleteCallback === 'function' && pendingDeleteItems.length > 0) {
          const dangerousDups = getDangerousDuplicateDeletions(pendingDeleteItems);
          const isAllDupsConfirmed = Boolean(cbModCheckConfirmAllDupsDelete && cbModCheckConfirmAllDupsDelete.checked);
          if (dangerousDups.length > 0 && !isAllDupsConfirmed) {
            if (window.showToast) {
              window.showToast(t('modcheck.warn_both_orig_dup_selected_toast', { count: dangerousDups.length }, `⚠️ Внимание: для ${dangerousDups.length} модов выбраны и оригинал, и дубликат! Проверьте список перед удалением.`), 'warning');
            }
            return;
          }
          setDeleteModalLoadingState(true);
          let backupDir = null;
          if (cbModCheckBackupBeforeDelete && cbModCheckBackupBeforeDelete.checked) {
            backupDir = (localStorage.getItem('modcheck_backup_folder') || '').trim();
            if (!backupDir) {
              backupDir = await chooseBackupFolder();
              if (!backupDir) {
                // User cancelled choosing folder, ask if they want to proceed without backup
                const proceedWithoutBackup = window.confirm(
                  t('modcheck.confirm_delete_without_backup', {}, 'Папка для резервной копии не выбрана. Удалить выбранные моды без создания бэкапа?')
                );
                if (!proceedWithoutBackup) {
                  setDeleteModalLoadingState(false);
                  if (window.showToast) {
                    window.showToast(t('modcheck.delete_aborted_no_backup', {}, 'Удаление отменено: папка для бэкапа не выбрана'), 'info');
                  }
                  return;
                }
                cbModCheckBackupBeforeDelete.checked = false;
                localStorage.setItem('modcheck_backup_before_delete', 'false');
                const wrap = document.getElementById('modCheckBackupFolderWrap');
                if (wrap) wrap.style.opacity = '0.4';
                resetBackupSpaceStatus();
                backupDir = null;
              }
            }
            if (backupDir) {
              const spaceRes = await checkBackupDiskSpace(backupDir);
              if (spaceRes && spaceRes.has_dir && !spaceRes.exists) {
                setDeleteModalLoadingState(false);
                updateDeleteConfirmExecuteButtonState();
                if (window.showToast) {
                  window.showToast(t('modcheck.backup_folder_missing', {}, '⚠️ Папка бэкапа не найдена на диске. Выберите существующую папку или снимите галку бэкапа.'), 'error');
                }
                return;
              }
              if (spaceRes && spaceRes.has_dir && !spaceRes.enough) {
                setDeleteModalLoadingState(false);
                updateDeleteConfirmExecuteButtonState();
                if (window.showToast) {
                  window.showToast(
                    t(
                      'modcheck.backup_space_not_enough_toast',
                      {
                        free: formatModFileSize(Number(spaceRes.free_bytes || 0)),
                        required: formatModFileSize(Number(spaceRes.required_bytes || 0))
                      },
                      `❌ Недостаточно свободного места в папке бэкапа (${formatModFileSize(Number(spaceRes.free_bytes || 0))} свободно, требуется ${formatModFileSize(Number(spaceRes.required_bytes || 0))})`
                    ),
                    'error'
                  );
                }
                return;
              }
            }
          }
          try {
            await pendingDeleteCallback(pendingDeleteItems, backupDir);
          } catch (err) {
            console.error('[ModCheck] Error during delete confirm execution:', err);
            setDeleteModalLoadingState(false);
          }
        }
      });
    }

    // Dismiss context menu on click outside
    document.addEventListener('click', (e) => {
      if (modCheckContextMenu && modCheckContextMenu.style.display !== 'none') {
        if (!modCheckContextMenu.contains(e.target)) {
          closeModCheckContextMenu();
        }
      }
    });

    // Dismiss context menu on right-click outside table rows
    document.addEventListener('contextmenu', (e) => {
      if (modCheckContextMenu && modCheckContextMenu.style.display !== 'none') {
        if (!modCheckContextMenu.contains(e.target) && !e.target.closest('.mod-main-row, .mod-expand-row')) {
          closeModCheckContextMenu();
        }
      }
    });

    if (modCheckerTableWrapper) {
      modCheckerTableWrapper.addEventListener('scroll', closeModCheckContextMenu, { passive: true });
      modCheckerTableWrapper.addEventListener('contextmenu', handleModCheckerContextMenu);
      modCheckerTableWrapper.addEventListener('click', handleDelegatedTableClick);
      modCheckerTableWrapper.addEventListener('change', handleDelegatedTableChange);
      modCheckerTableWrapper.addEventListener('dblclick', handleDelegatedTableDblClick);
      modCheckerTableWrapper.addEventListener('mouseover', handleDelegatedTableMouseOver, { passive: true });
      modCheckerTableWrapper.addEventListener('mouseout', (e) => {
        if (!e.relatedTarget || !modCheckerTableWrapper.contains(e.relatedTarget)) {
          if (lastHoveredDupGroupId) {
            modCheckerTableWrapper.querySelectorAll('tr.dup-hovered').forEach(r => r.classList.remove('dup-hovered'));
            lastHoveredDupGroupId = '';
          }
        }
      }, { passive: true });
    }
    window.addEventListener('resize', closeModCheckContextMenu, { passive: true });

    // Re-render scan header & subtitle when language changes
    window.addEventListener('zs:language-changed', () => {
      if (hasPastScan && (lastScanTimestamp > 0 || lastScanFormatted)) {
        updateLastScanTime(lastScanFormatted, lastScanTimestamp, lastScanDuration);
        updateHeaderSummary(lastTotalFiles, lastMergedPkgs, lastMergedSubmods);
        if (btnModCheckStart) {
          btnModCheckStart.innerHTML = '<span>🔄</span> <span data-i18n="modcheck.btn_rescan">' + t('modcheck.btn_rescan', {}, 'Пересканировать') + '</span>';
        }
      } else {
        updateLastScanTime('', 0);
        if (btnModCheckStart) {
          btnModCheckStart.innerHTML = '<span>▶</span> <span data-i18n="modcheck.btn_start">' + t('modcheck.btn_start', {}, 'Начать проверку') + '</span>';
        }
      }
      updateSubToolbar();
      if (modCheckDeleteConfirmModal && modCheckDeleteConfirmModal.style.display !== 'none') {
        renderDeleteConfirmList();
      }
    });

    // Close on Esc
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        const pkgModal = document.getElementById('package3DPreviewModal');
        if (pkgModal && pkgModal.style.display !== 'none') return;
        const isMergeOpen = (typeof window.isMergeModalVisible === 'function') ? window.isMergeModalVisible() : Boolean(document.getElementById('mergeModal') && document.getElementById('mergeModal').style.display && document.getElementById('mergeModal').style.display !== 'none');
        if (isMergeOpen) return;

        if (modCheckDeleteConfirmModal && modCheckDeleteConfirmModal.style.display !== 'none') {
          closeModCheckDeleteConfirmModal(true);
          e.stopPropagation();
          return;
        }

        if (modCheckClearWhitelistModal && modCheckClearWhitelistModal.style.display !== 'none') {
          closeModCheckClearWhitelistModal();
          e.stopPropagation();
          return;
        }

        if (modCheckHelpModal && modCheckHelpModal.style.display !== 'none') {
          closeModCheckHelpModal();
          e.stopPropagation();
          return;
        }

        if (modCheckContextMenu && modCheckContextMenu.style.display !== 'none') {
          closeModCheckContextMenu();
          e.stopPropagation();
          return;
        }
        if (headerDropdownMenu && headerDropdownMenu.style.display !== 'none') {
          closeDropdownMenu();
          e.stopPropagation();
          return;
        }
        if (modCheckerModal && modCheckerModal.style.display !== 'none') {
          closeModCheckerModal();
          e.stopPropagation();
        }
      }
    });
  }

  function resetModCheckerCachedState() {
    invalidateModCheckTableCache();
    stopLoadingProgressTimer();
    loadingProgressValue = 0;
    if (pollInterval) {
      clearInterval(pollInterval);
      pollInterval = null;
    }
    hasPastScan = false;
    hasLoadedResults = false;
    isLoadingResults = false;
    lastTotalFiles = 0;
    lastMergedPkgs = 0;
    lastMergedSubmods = 0;
    lastScanFormatted = '';
    lastScanTimestamp = 0;
    lastScanDuration = 0;
    lastStats = {};
    currentIssues = [];
    currentModGroups = [];
    mergedPackPathsSet.clear();
    currentIssuesByModKey.clear();
    currentModGroupsByKey.clear();
    currentModGroupsByNormKey.clear();
    cachedDupClustersState = { key: '', clusters: null };
    lastHoveredDupGroupId = '';
    allModeLimit = ALL_MODE_STEP;
    selectedModKeys.clear();
    expandedModKeys.clear();
    deletedModKeys.clear();
    deletedModPaths.clear();
    modInfoCache.clear();
    try { localStorage.removeItem(STORAGE_KEY_LAST_SCAN); } catch (e) {}
    renderInitialScreen();
  }

  // Public API
  window.openModCheckerModal = openModCheckerModal;
  window.closeModCheckerModal = closeModCheckerModal;
  window.openModCheckHelpModal = openModCheckHelpModal;
  window.closeModCheckHelpModal = closeModCheckHelpModal;
  window.openModCheckClearWhitelistModal = openModCheckClearWhitelistModal;
  window.closeModCheckClearWhitelistModal = closeModCheckClearWhitelistModal;
  window.openModCheckDeleteConfirmModal = openModCheckDeleteConfirmModal;
  window.closeModCheckDeleteConfirmModal = closeModCheckDeleteConfirmModal;
  window.setModCheckDeleteModalLoadingState = setDeleteModalLoadingState;
  if (!window._headerDropdownMenuBound) {
    window.closeDropdownMenu = closeDropdownMenu;
  }
  window.resetModCheckerCachedState = resetModCheckerCachedState;

  // Initialize on load
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => {
      initDOMElements();
      initEvents();
      checkStatusOnOpen();
    });
  } else {
    initDOMElements();
    initEvents();
    checkStatusOnOpen();
  }
})();

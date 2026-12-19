(function () {
  'use strict';

  const t = (key, params, fallback) => {
    if (typeof window.t === 'function') {
      const res = window.t(key, params);
      if (res && res !== key) return res;
    }
    let out = fallback || key;
    if (params && typeof out === 'string') {
      Object.entries(params).forEach(([k, v]) => {
        out = out.replace(new RegExp(`\\{${k}\\}`, 'g'), String(v));
      });
    }
    return out;
  };

  function escapeHtml(str) {
    if (str === null || str === undefined) return '';
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function normPath(p) {
    return String(p || '').replace(/\\/g, '/').toLowerCase().trim();
  }

  function formatNumber(n) {
    return Number(n || 0).toLocaleString();
  }

  function getItemKey(item) {
    if (!item) return '';
    if (item.is_merged && item.submod_name) {
      return `${item.file_path}:::${item.submod_name}`;
    }
    return item.key || item.file_path || '';
  }

  function matchesNameKeyword(it, kw) {
    if (!it) return false;
    const check = (s) => {
      const low = String(s || '').toLowerCase().replace(/non[-_\s]?default/g, '');
      if (kw === 'override') return low.includes('override');
      if (kw === 'default') return low.includes('default');
      if (kw === 'replacement') return low.includes('replacement');
      return low.includes('override') || low.includes('default') || low.includes('replacement');
    };
    return check(it.submod_name) || check(it.file_name);
  }

  function isNameMatchItem(it) {
    if (!it) return false;
    if (typeof it.name_match === 'boolean') return it.name_match;
    return matchesNameKeyword(it, 'all');
  }

  // =========================================================================
  // DOM References & Module State
  // =========================================================================

  let modalEl = null;
  let btnStart = null;
  let btnCancel = null;
  let btnInitialStart = null;
  let btnClose = null;
  let btnMax = null;
  let btnToggleGuide = null;
  let btnBatchDelete = null;
  let batchDeleteBadge = null;

  let progressWrap = null;
  let progressFill = null;
  let progressStage = null;
  let progressFile = null;
  let progressCount = null;
  let progressPct = null;

  let headerSummary = null;
  let lastScanEl = null;
  let noGameWarnEl = null;
  let guidePanel = null;
  let folderValueEl = null;
  let btnPickFolder = null;
  let btnResetFolder = null;
  let heroStatsEl = null;
  let cardOutsideEl = null;
  let lblOutsideCardEl = null;
  let pillOnlyOutsideEl = null;
  let lblOnlyOutsidePillEl = null;
  let nameKwBarEl = null;
  let searchInput = null;
  let folderFilterWrap = null;
  let folderFilterSelect = null;
  let tableWrapper = null;
  let paginationBar = null;
  let paginationInfo = null;
  let paginationControls = null;
  let pageNumbers = null;
  let btnPrev = null;
  let btnNext = null;
  let pageSizeSelect = null;

  let cbOnlyOutside = null;
  let cbOnlyConflicts = null;
  let cbHideDisabled = null;

  let ctxMenu = null;
  let ctxHeader = null;
  let ctxView3D = null;
  let ctxView3DText = null;
  let ctxToggleDisable = null;
  let ctxToggleIcon = null;
  let ctxToggleText = null;
  let ctxMove = null;
  let ctxOpenFolder = null;
  let ctxCopyPath = null;
  let ctxDelete = null;
  let ctxDeleteText = null;

  let allItems = [];
  let activeKind = 'all'; // 'all' | 'game_override' | 'name_candidate'
  let activeCategory = 'all';
  let activeNameKeyword = 'all'; // 'all' | 'override' | 'default' | 'replacement'
  let customOverridesFolder = '';
  let onlyOutside = false;
  let onlyConflicts = false;
  let hideDisabled = false;
  let searchQuery = '';
  let activeFolderFilter = '';
  let currentPage = 1;
  let pageSize = 50;
  let selectedKeys = new Set();
  let expandedTargets = new Set();
  let expandedConflicts = new Set();

  let pollTimer = null;
  let isScanning = false;
  let hasPastScan = false;
  let lastScanTimestamp = 0;
  let lastScanFormatted = '';
  let lastScanDuration = 0;
  let lastTotalFiles = 0;
  let lastMergedPkgs = 0;
  let lastMergedSubmods = 0;
  let gameIndexReady = true;
  let guideExpanded = true;

  let currentCtxItem = null;
  let currentCtxRow = null;
  let eventsInitialized = false;

  const CATEGORY_META = {
    eyes: { icon: '👁️', i18n: 'overrides.cat_eyes_plain', fb: 'Глаза' },
    body_feet: { icon: '🦶', i18n: 'overrides.cat_body_feet_plain', fb: 'Тело / Ноги' },
    skin_details: { icon: '✨', i18n: 'overrides.cat_skin_details_plain', fb: 'Кожа / Детали' },
    hair_lashes: { icon: '💇', i18n: 'overrides.cat_hair_lashes_plain', fb: 'Волосы / Ресницы' },
    pets: { icon: '🐾', i18n: 'overrides.cat_pets_plain', fb: 'Питомцы' },
    cas_other: { icon: '👗', i18n: 'overrides.cat_cas_other_plain', fb: 'Прочий CAS' },
    objects_world: { icon: '🪑', i18n: 'overrides.cat_objects_world_plain', fb: 'Объекты / Мир' },
    name_candidate: { icon: '🏷️', i18n: 'overrides.cat_name_candidate_plain', fb: 'По названию' },
  };

  function initDOMElements() {
    modalEl = document.getElementById('defaultOverridesModal');
    btnStart = document.getElementById('btnOverridesStart');
    btnCancel = document.getElementById('btnOverridesCancel');
    btnInitialStart = document.getElementById('btnOverridesInitialStart');
    btnClose = document.getElementById('btnCloseOverridesModal');
    btnMax = document.getElementById('btnOverridesMaximize');
    btnToggleGuide = document.getElementById('btnOverridesToggleGuide');
    btnBatchDelete = document.getElementById('btnOverridesBatchDelete');
    batchDeleteBadge = document.getElementById('overridesBatchDeleteBadge');

    progressWrap = document.getElementById('overridesProgressWrap');
    progressFill = document.getElementById('overridesProgressFill');
    progressStage = document.getElementById('overridesProgressStage');
    progressFile = document.getElementById('overridesProgressFile');
    progressCount = document.getElementById('overridesProgressFilesCount');
    progressPct = document.getElementById('overridesProgressPercent');

    headerSummary = document.getElementById('overridesHeaderSummary');
    lastScanEl = document.getElementById('overridesLastScanTime');
    noGameWarnEl = document.getElementById('overridesNoGameIndexWarn');
    guidePanel = document.getElementById('overridesGuidePanel');
    folderValueEl = document.getElementById('overridesCustomFolderValue');
    btnPickFolder = document.getElementById('btnOverridesPickFolder');
    btnResetFolder = document.getElementById('btnOverridesResetFolder');
    heroStatsEl = document.getElementById('overridesHeroStats');
    cardOutsideEl = document.getElementById('cardOverridesOutside');
    lblOutsideCardEl = document.getElementById('lblOverridesOutsideCard');
    pillOnlyOutsideEl = document.getElementById('pillOverridesOnlyOutside');
    lblOnlyOutsidePillEl = document.getElementById('lblOverridesOnlyOutsidePill');
    nameKwBarEl = document.getElementById('overridesNameKeywordBar');
    searchInput = document.getElementById('overridesSearchInput');
    folderFilterWrap = document.getElementById('overridesFolderFilterWrap');
    folderFilterSelect = document.getElementById('overridesFolderFilterSelect');
    tableWrapper = document.getElementById('overridesTableWrapper');
    paginationBar = document.getElementById('overridesPaginationBar');
    paginationInfo = document.getElementById('overridesPaginationInfo');
    paginationControls = document.getElementById('overridesPaginationControls');
    pageNumbers = document.getElementById('overridesPageNumbers');
    btnPrev = document.getElementById('btnOverridesPagePrev');
    btnNext = document.getElementById('btnOverridesPageNext');
    pageSizeSelect = document.getElementById('overridesPageSizeSelect');

    cbOnlyOutside = document.getElementById('cbOverridesOnlyOutside');
    cbOnlyConflicts = document.getElementById('cbOverridesOnlyConflicts');
    cbHideDisabled = document.getElementById('cbOverridesHideDisabled');

    ctxMenu = document.getElementById('defaultOverridesContextMenu');
    ctxHeader = document.getElementById('ctxOverridesHeader');
    ctxView3D = document.getElementById('ctxOverridesView3D');
    ctxView3DText = document.getElementById('ctxOverridesView3DText');
    ctxToggleDisable = document.getElementById('ctxOverridesToggleDisable');
    ctxToggleIcon = document.getElementById('ctxOverridesToggleIcon');
    ctxToggleText = document.getElementById('ctxOverridesToggleText');
    ctxMove = document.getElementById('ctxOverridesMove');
    ctxOpenFolder = document.getElementById('ctxOverridesOpenFolder');
    ctxCopyPath = document.getElementById('ctxOverridesCopyPath');
    ctxDelete = document.getElementById('ctxOverridesDelete');
    ctxDeleteText = document.getElementById('ctxOverridesDeleteText');
  }

  function getStoredBool(key, fallback) {
    try {
      const v = localStorage.getItem(key);
      if (v === null) return fallback;
      return v === '1' || v === 'true';
    } catch (e) {
      return fallback;
    }
  }

  function applyGuideState(expanded) {
    guideExpanded = Boolean(expanded);
    if (guidePanel) {
      guidePanel.style.display = guideExpanded ? 'block' : 'none';
    }
    if (btnToggleGuide) {
      btnToggleGuide.classList.toggle('active', guideExpanded);
    }
    try { localStorage.setItem('zs_overrides_guide_open', guideExpanded ? '1' : '0'); } catch (e) { }
  }

  function setMaximized(max) {
    if (!modalEl) return;
    modalEl.classList.toggle('is-maximized', Boolean(max));
    if (btnMax) {
      const imax = btnMax.querySelector('.icon-maximize');
      const irest = btnMax.querySelector('.icon-restore');
      if (imax) imax.style.display = max ? 'none' : 'inline-block';
      if (irest) irest.style.display = max ? 'inline-block' : 'none';
    }
  }

  function restorePreferences() {
    guideExpanded = getStoredBool('zs_overrides_guide_open', false);
    applyGuideState(guideExpanded);
  }

  // =========================================================================
  // Open / Close Modal & Polling
  // =========================================================================

  function openDefaultOverridesModal() {
    initDOMElements();
    initEvents();
    if (!modalEl) return;

    restorePreferences();
    updateFolderBarUI();
    modalEl.style.display = 'flex';
    modalEl.classList.add('active');

    loadSavedResults();
    checkStatusOnce();
  }

  function closeDefaultOverridesModal() {
    closeContextMenu();
    if (modalEl) {
      modalEl.style.display = 'none';
      modalEl.classList.remove('active');
    }
  }

  function checkStatusOnce() {
    fetch('/api/mods/overrides/status')
      .then(r => r.json())
      .then(st => {
        if (!st) return;
        gameIndexReady = st.game_index_ready !== false;
        if (typeof st.overrides_folder === 'string') {
          customOverridesFolder = st.overrides_folder;
          updateFolderBarUI();
        }
        updateGameWarnBanner();
        if (st.running) {
          isScanning = true;
          updateProgressUI(st);
          startPolling();
        }
      })
      .catch(() => {});
  }

  function startPolling() {
    if (pollTimer) clearInterval(pollTimer);
    pollTimer = setInterval(async () => {
      try {
        const res = await fetch('/api/mods/overrides/status');
        const st = await res.json();
        gameIndexReady = st.game_index_ready !== false;
        updateGameWarnBanner();
        updateProgressUI(st);
        if (!st.running) {
          stopPolling();
          isScanning = false;
          setButtonsScanningState(false);
          if (st.status === 'finished') {
            await loadSavedResults();
          }
        }
      } catch (err) {
        stopPolling();
        isScanning = false;
        setButtonsScanningState(false);
      }
    }, 450);
  }

  function stopPolling() {
    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
  }

  function setButtonsScanningState(running) {
    isScanning = Boolean(running);
    if (btnStart) {
      btnStart.style.display = running ? 'none' : 'flex';
      btnStart.disabled = running;
    }
    if (btnCancel) {
      btnCancel.style.display = running ? 'flex' : 'none';
    }
    if (progressWrap) {
      progressWrap.style.display = running ? 'block' : 'none';
    }
  }

  function getItemFolderRel(it) {
    if (!it || !it.file_path) return '';
    const normFp = String(it.file_path).replace(/\\/g, '/');
    const lastSlash = normFp.lastIndexOf('/');
    return lastSlash > 0 ? normFp.slice(0, lastSlash) : '';
  }

  function isItemInCustomFolder(it) {
    if (!customOverridesFolder || !it) return false;
    if (typeof it.in_overrides_folder === 'boolean') {
      return it.in_overrides_folder;
    }
    const folderRel = getItemFolderRel(it).toLowerCase();
    const customNorm = String(customOverridesFolder || '').replace(/\\/g, '/').replace(/^\/+|\/+$/g, '').toLowerCase();
    if (!customNorm) return false;
    return folderRel === customNorm || folderRel.startsWith(`${customNorm}/`);
  }

  function updateFolderFilterOptions() {
    if (!folderFilterSelect) return;
    const folderMap = new Map();
    for (const it of allItems) {
      const rel = getItemFolderRel(it);
      const key = rel || '__root__';
      let entry = folderMap.get(key);
      if (!entry) {
        entry = { key, rel, count: 0, inCustom: false };
        folderMap.set(key, entry);
      }
      entry.count += 1;
      if (isItemInCustomFolder(it)) {
        entry.inCustom = true;
      }
    }

    const entries = Array.from(folderMap.values()).sort((a, b) => {
      if (a.key === '__root__' && b.key !== '__root__') return -1;
      if (b.key === '__root__' && a.key !== '__root__') return 1;
      return a.rel.localeCompare(b.rel, undefined, { sensitivity: 'base' });
    });

    if (activeFolderFilter && !folderMap.has(activeFolderFilter)) {
      activeFolderFilter = '';
    }

    folderFilterSelect.innerHTML = '';
    const allOpt = document.createElement('option');
    allOpt.value = '';
    const allLabel = t('overrides.folder_filter_all', {}, 'Все папки');
    allOpt.textContent = allItems.length > 0 ? `${allLabel} (${allItems.length})` : allLabel;
    folderFilterSelect.appendChild(allOpt);

    const rootLabel = t('overrides.root_mods_folder', {}, '(Корень Mods)');
    for (const entry of entries) {
      const opt = document.createElement('option');
      opt.value = entry.key;
      const displayLabel = entry.key === '__root__' ? rootLabel : entry.rel;
      const prefix = (customOverridesFolder && entry.inCustom) ? '✓ ' : '';
      opt.textContent = `${prefix}${displayLabel} (${entry.count})`;
      folderFilterSelect.appendChild(opt);
    }

    folderFilterSelect.value = activeFolderFilter;
    if (folderFilterWrap) {
      folderFilterWrap.classList.toggle('is-filtered', Boolean(activeFolderFilter));
      if (activeFolderFilter) {
        const activeEntry = folderMap.get(activeFolderFilter);
        const activeName = activeEntry ? (activeEntry.key === '__root__' ? rootLabel : activeEntry.rel) : '';
        folderFilterWrap.title = activeName || t('overrides.folder_filter_tip', {}, 'Выберите папку, чтобы показать дефолтные замены только из неё');
      } else {
        folderFilterWrap.title = t('overrides.folder_filter_tip', {}, 'Выберите папку, чтобы показать дефолтные замены только из неё');
      }
    }
  }

  function updateGameWarnBanner() {
    if (!noGameWarnEl) return;
    noGameWarnEl.style.display = gameIndexReady ? 'none' : 'flex';
  }

  function updateFolderBarUI() {
    const hasCustom = Boolean(customOverridesFolder);
    if (folderValueEl) {
      if (hasCustom) {
        folderValueEl.textContent = `Mods / ${customOverridesFolder}`;
        folderValueEl.classList.add('is-custom');
      } else {
        folderValueEl.textContent = t('overrides.folder_not_set', {}, 'Не задана');
        folderValueEl.classList.remove('is-custom');
      }
    }
    if (btnResetFolder) {
      btnResetFolder.style.display = hasCustom ? 'inline-flex' : 'none';
    }
    if (heroStatsEl) {
      heroStatsEl.classList.toggle('no-custom-folder', !hasCustom);
    }
    if (cardOutsideEl) {
      cardOutsideEl.style.display = hasCustom ? '' : 'none';
    }
    if (pillOnlyOutsideEl) {
      pillOnlyOutsideEl.style.display = hasCustom ? '' : 'none';
    }
    if (hasCustom) {
      const labelText = t(
        'overrides.outside_folder_label',
        { folder: customOverridesFolder },
        `Вне вашей папки (${customOverridesFolder})`
      );
      const tipText = t(
        'overrides.outside_btn_tooltip',
        { folder: customOverridesFolder },
        `Показать дефолтные замены, которые находятся вне выбранной вами папки «Mods / ${customOverridesFolder}». Помогает быстро найти случайные или чужие замены (например, попавшие со скачанными симами), которые могут конфликтовать с вашими отобранными модами.`
      );
      if (lblOutsideCardEl) lblOutsideCardEl.textContent = labelText;
      if (cardOutsideEl) cardOutsideEl.title = tipText;
      if (lblOnlyOutsidePillEl) lblOnlyOutsidePillEl.textContent = labelText;
      if (pillOnlyOutsideEl) pillOnlyOutsideEl.title = tipText;
    } else {
      onlyOutside = false;
      if (cbOnlyOutside) cbOnlyOutside.checked = false;
      if (pillOnlyOutsideEl) pillOnlyOutsideEl.classList.remove('is-checked');
      if (cardOutsideEl) cardOutsideEl.classList.remove('active');
    }
  }

  async function saveCustomOverridesFolder(folderRel) {
    try {
      const res = await fetch('/api/mods/overrides/folder', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ folder: folderRel || '' }),
      });
      const data = await res.json();
      if (!data || !data.success) {
        if (window.showToast) window.showToast((data && data.error) || 'Error', 'error');
        return;
      }
      customOverridesFolder = data.overrides_folder || '';
      if (!customOverridesFolder) onlyOutside = false;
      updateFolderBarUI();
      if (data.results) {
        allItems = Array.isArray(data.results.items) ? data.results.items : allItems;
        updateFolderFilterOptions();
        updateStatsUI(data.results.stats || {});
      } else {
        recomputeStatsFromLocal();
      }
      syncActiveCards();
      renderTable();
      if (window.showToast) {
        const msg = customOverridesFolder
          ? t('overrides.toast_folder_saved', { folder: `Mods / ${customOverridesFolder}` }, `Папка Override-замен обновлена: Mods / ${customOverridesFolder}`)
          : t('overrides.toast_folder_reset', {}, 'Выбранная папка Override сброшена');
        window.showToast(msg, 'success');
      }
    } catch (err) {
      if (window.showToast) window.showToast(String(err.message || err), 'error');
    }
  }

  function updateProgressUI(st) {
    setButtonsScanningState(Boolean(st.running));
    if (progressFill) {
      progressFill.style.width = `${Math.min(100, Math.max(0, st.progress || 0))}%`;
    }
    if (progressStage) {
      progressStage.textContent = st.stage || t('overrides.stage_scanning', {}, 'Сканирование модов...');
    }
    if (progressFile) {
      progressFile.textContent = st.current_file || '';
    }
    if (progressCount) {
      if (st.total_files > 0) {
        progressCount.style.display = 'inline-flex';
        progressCount.textContent = `${formatNumber(st.processed_files)} / ${formatNumber(st.total_files)}`;
      } else {
        progressCount.style.display = 'none';
      }
    }
    if (progressPct) {
      progressPct.textContent = `${Math.round(st.progress || 0)}%`;
    }
  }

  async function startScan(force = false) {
    if (isScanning) return;
    closeContextMenu();
    setButtonsScanningState(true);
    updateProgressUI({ running: true, progress: 1, stage: t('overrides.stage_starting', {}, 'Подготовка сканирования...'), total_files: 0, processed_files: 0 });
    try {
      const res = await fetch('/api/mods/overrides/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ force: Boolean(force) }),
      });
      const data = await res.json();
      if (!data || !data.success) {
        setButtonsScanningState(false);
        if (window.showToast) window.showToast((data && data.error) || 'Error', 'error');
        return;
      }
      if (data.status) {
        updateProgressUI(data.status);
      }
      startPolling();
    } catch (err) {
      setButtonsScanningState(false);
      if (window.showToast) window.showToast(String(err.message || err), 'error');
    }
  }

  async function cancelScan() {
    try {
      await fetch('/api/mods/overrides/cancel', { method: 'POST' });
    } catch (e) { }
    stopPolling();
    setButtonsScanningState(false);
  }

  // =========================================================================
  // Loading & Rendering Results
  // =========================================================================

  async function loadSavedResults() {
    try {
      const res = await fetch('/api/mods/overrides/results');
      const data = await res.json();
      if (!data) return;

      gameIndexReady = data.game_index_ready !== false;
      if (typeof data.overrides_folder === 'string') {
        customOverridesFolder = data.overrides_folder;
      }
      updateFolderBarUI();
      updateGameWarnBanner();

      hasPastScan = Boolean(data.last_scanned && data.last_scanned > 0);
      lastScanTimestamp = Number(data.last_scanned || 0);
      lastScanFormatted = data.last_scanned_formatted || '';
      lastScanDuration = Number((data.stats && data.stats.elapsed_time) || data.elapsed_time || 0);
      lastTotalFiles = Number(data.total_files || 0);
      lastMergedPkgs = Number(data.merged_packages_count || 0);
      lastMergedSubmods = Number(data.merged_submods_count || 0);
      allItems = Array.isArray(data.items) ? data.items : [];

      if (hasPastScan) {
        updateLastScanTime(lastScanFormatted, lastScanTimestamp, lastScanDuration);
        updateHeaderSummary(lastTotalFiles, lastMergedPkgs, lastMergedSubmods);
        if (btnStart) {
          const span = btnStart.querySelector('span[data-i18n]');
          if (span) {
            span.setAttribute('data-i18n', 'overrides.btn_rescan');
            span.textContent = t('overrides.btn_rescan', {}, 'Обновить');
          }
        }
      }
      updateStatsUI(data.stats || {});
      updateFolderFilterOptions();
      renderTable();
    } catch (err) {
      console.error('[Overrides] Load results error:', err);
    }
  }

  function updateLastScanTime(formatted, ts, durationSec) {
    if (!lastScanEl) return;
    if (!formatted && !ts) {
      lastScanEl.style.display = 'none';
      return;
    }
    const label = t('overrides.last_scan_prefix', {}, 'Проверка:');
    const durTxt = durationSec > 0 ? ` (${durationSec.toFixed(1)}s)` : '';
    lastScanEl.textContent = `${label} ${formatted}${durTxt}`;
    lastScanEl.style.display = 'inline-block';
  }

  function updateHeaderSummary(totalFiles, mergedPkgs, mergedSubmods) {
    if (!headerSummary) return;
    if (!hasPastScan || totalFiles <= 0) {
      headerSummary.innerHTML = '';
      return;
    }
    const filesTxt = t('overrides.summary_files', { count: formatNumber(totalFiles) }, `Файлов: ${formatNumber(totalFiles)}`);
    const mergeTxt = mergedPkgs > 0
      ? ` • ${t('overrides.summary_merged', { packs: formatNumber(mergedPkgs), mods: formatNumber(mergedSubmods) }, `Merge: ${formatNumber(mergedPkgs)} (${formatNumber(mergedSubmods)})`)}`
      : '';
    headerSummary.textContent = `${filesTxt}${mergeTxt}`;
  }

  function recomputeStatsFromLocal() {
    let gameCnt = 0;
    let nameCnt = 0;
    let conflictCnt = 0;
    let outsideCnt = 0;
    const catCounts = {};

    for (const it of allItems) {
      const k = it.override_kind || 'game_override';
      if (k === 'game_override') gameCnt++;
      if (isNameMatchItem(it)) nameCnt++;

      if (it.has_conflict) conflictCnt++;
      if (!it.in_overrides_folder) outsideCnt++;

      const cat = it.category || 'cas_other';
      catCounts[cat] = (catCounts[cat] || 0) + 1;
    }

    updateFolderFilterOptions();
    updateStatsUI({
      total_items: allItems.length,
      game_override_count: gameCnt,
      name_candidate_count: nameCnt,
      conflicts_count: conflictCnt,
      outside_overrides_count: outsideCnt,
      category_counts: catCounts,
    });
  }

  function updateStatsUI(stats) {
    const total = Number(stats.total_items || allItems.length || 0);
    const conflicts = Number(stats.conflicts_count || 0);
    const outside = Number(stats.outside_overrides_count || 0);
    const game = Number(stats.game_override_count || 0);
    const nameCnt = Number(stats.name_candidate_count || 0);

    const setTxt = (id, val) => {
      const el = document.getElementById(id);
      if (el) el.textContent = formatNumber(val);
    };

    setTxt('statOverridesTotal', total);
    setTxt('statOverridesConflicts', conflicts);
    setTxt('statOverridesOutside', outside);
    setTxt('statOverridesGame', game);
    setTxt('statOverridesName', nameCnt);

    setTxt('ovTabBadgeAll', total);
    setTxt('ovTabBadgeGame', game);
    setTxt('ovTabBadgeName', nameCnt);

    updateNameKeywordBadges();
    syncActiveCards();
  }

  function updateNameKeywordBadges() {
    let kwAll = 0;
    let kwOverride = 0;
    let kwDefault = 0;
    let kwReplacement = 0;
    for (const it of allItems) {
      if (isNameMatchItem(it)) kwAll++;
      if (matchesNameKeyword(it, 'override')) kwOverride++;
      if (matchesNameKeyword(it, 'default')) kwDefault++;
      if (matchesNameKeyword(it, 'replacement')) kwReplacement++;
    }
    const setTxt = (id, val) => {
      const el = document.getElementById(id);
      if (el) el.textContent = formatNumber(val);
    };
    setTxt('ovKwBadgeAll', kwAll);
    setTxt('ovKwBadgeOverride', kwOverride);
    setTxt('ovKwBadgeDefault', kwDefault);
    setTxt('ovKwBadgeReplacement', kwReplacement);
  }

  function syncActiveCards() {
    document.querySelectorAll('#defaultOverridesModal .mod-checker-stat-card').forEach(card => {
      const f = card.dataset.ovFilter || '';
      let isActive = false;
      if (f === 'conflicts') isActive = onlyConflicts;
      else if (f === 'outside') isActive = onlyOutside;
      else if (f === 'all') isActive = (activeKind === 'all' && !onlyConflicts && !onlyOutside && activeCategory === 'all' && !activeFolderFilter);
      else isActive = (activeKind === f);
      card.classList.toggle('active', isActive);
    });

    if (folderFilterSelect && folderFilterSelect.value !== activeFolderFilter) {
      folderFilterSelect.value = activeFolderFilter;
    }
    if (folderFilterWrap) {
      folderFilterWrap.classList.toggle('is-filtered', Boolean(activeFolderFilter));
    }

    document.querySelectorAll('#overridesKindTabs .overrides-kind-btn').forEach(btn => {
      btn.classList.toggle('active', (btn.dataset.kind || 'all') === activeKind);
    });

    document.querySelectorAll('#overridesCategoryChips .overrides-cat-chip').forEach(chip => {
      chip.classList.toggle('active', (chip.dataset.cat || 'all') === activeCategory);
    });

    const isNameView = (activeKind === 'name_candidate' || activeCategory === 'name_candidate');
    if (!isNameView) {
      activeNameKeyword = 'all';
    }
    if (nameKwBarEl) {
      nameKwBarEl.style.display = isNameView ? 'flex' : 'none';
    }
    document.querySelectorAll('#overridesNameKeywordChips .overrides-kw-chip').forEach(chip => {
      chip.classList.toggle('active', (chip.dataset.kw || 'all') === activeNameKeyword);
    });

    const syncToggle = (cb, checked) => {
      if (!cb) return;
      cb.checked = checked;
      const lbl = cb.closest('.overrides-toggle-pill');
      if (lbl) lbl.classList.toggle('is-checked', checked);
    };
    syncToggle(cbOnlyOutside, onlyOutside);
    syncToggle(cbOnlyConflicts, onlyConflicts);
    syncToggle(cbHideDisabled, hideDisabled);
  }

  function getFilteredItems() {
    const q = searchQuery.toLowerCase().trim();
    const isNameView = (activeKind === 'name_candidate' || activeCategory === 'name_candidate');
    return allItems.filter(it => {
      if (activeKind === 'game_override' && (it.override_kind || 'game_override') !== 'game_override') {
        return false;
      }
      if (activeKind === 'name_candidate' && !isNameMatchItem(it)) {
        return false;
      }
      if (activeCategory === 'name_candidate') {
        if (!isNameMatchItem(it)) return false;
      } else if (activeCategory !== 'all' && (it.category || '') !== activeCategory) {
        return false;
      }
      if (isNameView && activeNameKeyword !== 'all' && !matchesNameKeyword(it, activeNameKeyword)) {
        return false;
      }
      if (onlyOutside && customOverridesFolder && it.in_overrides_folder) {
        return false;
      }
      if (onlyConflicts && !it.has_conflict) {
        return false;
      }
      if (hideDisabled && it.is_disabled) {
        return false;
      }
      if (activeFolderFilter) {
        const folderKey = getItemFolderRel(it) || '__root__';
        if (folderKey !== activeFolderFilter) return false;
      }
      if (q) {
        const hay = [
          it.file_name || '',
          it.file_path || '',
          it.submod_name || '',
          (it.game_packs || []).join(' '),
          (it.sample_targets || []).join(' '),
          (it.conflicts_with || []).map(c => c.file_path || '').join(' '),
        ].join(' ').toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }

  function updateBatchDeleteButton() {
    if (!btnBatchDelete) return;
    const cnt = selectedKeys.size;
    btnBatchDelete.style.display = cnt > 0 ? 'inline-flex' : 'none';
    if (batchDeleteBadge) batchDeleteBadge.textContent = `(${cnt})`;
  }

  function getKindLabel(kind) {
    if (kind === 'game_override') return t('overrides.badge_game', {}, '🎯 Игровой (TGI)');
    return t('overrides.badge_name', {}, '🏷️ По названию');
  }

  function getCategoryBadge(cat) {
    const meta = CATEGORY_META[cat] || CATEGORY_META.cas_other;
    const label = t(meta.i18n, {}, meta.fb);
    return `<span class="overrides-cat-badge">${meta.icon} ${escapeHtml(label)}</span>`;
  }

  function renderTable() {
    if (!tableWrapper) return;
    syncActiveCards();

    if (!hasPastScan && allItems.length === 0) {
      if (paginationBar) paginationBar.style.display = 'none';
      return;
    }

    const filtered = getFilteredItems();
    const totalFiltered = filtered.length;

    if (totalFiltered === 0) {
      if (paginationBar) paginationBar.style.display = 'none';
      const noTitle = allItems.length === 0
        ? t('overrides.empty_none_title', {}, 'Дефолтных замен не найдено')
        : t('overrides.empty_filter_title', {}, 'По заданным фильтрам ничего не найдено');
      const noDesc = allItems.length === 0
        ? t('overrides.empty_none_desc', {}, 'В папке Mods не обнаружено модов, подменяющих ресурсы игры.')
        : t('overrides.empty_filter_desc', {}, 'Попробуйте сбросить поиск или фильтры выше.');
      tableWrapper.innerHTML = `
        <div style="padding: 46px 20px; text-align: center; color: var(--text-dim);">
          <div style="font-size: calc(34px * var(--app-font-scale, 1)); margin-bottom: 10px;">🧬</div>
          <div style="font-size: calc(15px * var(--app-font-scale, 1)); font-weight: 600; color: var(--text-main); margin-bottom: 5px;">${escapeHtml(noTitle)}</div>
          <div style="font-size: calc(12.5px * var(--app-font-scale, 1)); color: var(--text-muted);">${escapeHtml(noDesc)}</div>
        </div>
      `;
      updateBatchDeleteButton();
      return;
    }

    const numericSize = pageSize === 'all' ? totalFiltered : Math.max(1, parseInt(pageSize, 10) || 50);
    const totalPages = Math.max(1, Math.ceil(totalFiltered / numericSize));
    if (currentPage > totalPages) currentPage = totalPages;
    if (currentPage < 1) currentPage = 1;

    const startIdx = (currentPage - 1) * numericSize;
    const endIdx = Math.min(totalFiltered, startIdx + numericSize);
    const pageItems = filtered.slice(startIdx, endIdx);

    const thMod = escapeHtml(t('overrides.th_mod', {}, 'Мод / Расположение / Что заменяет'));
    const thKind = escapeHtml(t('overrides.th_kind', {}, 'Тип и категория'));
    const thTarget = escapeHtml(t('overrides.th_target', {}, 'Игра / Ресурсы'));
    const thStatus = escapeHtml(t('overrides.th_status', {}, 'Статус / Размер'));

    const allOnPageSelected = pageItems.length > 0 && pageItems.every(it => selectedKeys.has(getItemKey(it)));

    const rowsHtml = pageItems.map(it => {
      const k = getItemKey(it);
      const isSelected = selectedKeys.has(k);
      const isMerged = Boolean(it.is_merged && it.submod_name);
      const isDisabled = Boolean(it.is_disabled);
      const inOverrides = Boolean(it.in_overrides_folder);
      const kind = it.override_kind || 'game_override';
      const samples = Array.isArray(it.sample_targets) ? it.sample_targets : [];
      const packs = Array.isArray(it.game_packs) ? it.game_packs : [];
      const conflicts = Array.isArray(it.conflicts_with) ? it.conflicts_with : [];
      const isExpTargets = expandedTargets.has(k);
      const isExpConflicts = expandedConflicts.has(k);

      const normFp = String(it.file_path || '').replace(/\\/g, '/');
      const lastSlash = normFp.lastIndexOf('/');
      const folderRel = lastSlash > 0 ? normFp.slice(0, lastSlash) : '';
      const folderDisplay = folderRel
        ? `Mods / ${folderRel}`
        : t('overrides.root_mods_folder', {}, '(Корень Mods)');

      const titleHtml = isMerged
        ? `<div class="high-poly-name-wrap is-merged-pack">
             <div class="high-poly-pack-line" title="${escapeHtml(it.file_name)}">
               <span class="mod-merge-badge">📦 ${escapeHtml(t('polyscan.badge_merge_pack', {}, 'Merge-пак'))}</span>
               <span class="high-poly-pack-filename">${escapeHtml(it.file_name)}</span>
             </div>
             <div class="high-poly-submod-line" title="${escapeHtml(it.submod_name)}">
               <span class="submod-tree-arrow">↳</span>
               <span class="high-poly-submod-name">${escapeHtml(it.submod_name)}</span>
             </div>
           </div>`
        : `<div class="high-poly-name-wrap">
             <div class="high-poly-pack-line" title="${escapeHtml(it.file_name)}">
               <span>📄</span>
               <span class="high-poly-mod-filename">${escapeHtml(it.file_name)}</span>
             </div>
           </div>`;

      const hasCustomFolder = Boolean(customOverridesFolder);
      const folderBadgeCls = hasCustomFolder ? (inOverrides ? 'is-curated' : 'is-outside') : '';
      const folderPill = `<span class="overrides-folder-badge ${folderBadgeCls}" title="${escapeHtml(normFp)}">📁 ${escapeHtml(folderDisplay)}</span>`;
      const locationBadge = !hasCustomFolder
        ? ''
        : (inOverrides
          ? `<span class="overrides-curated-pill" title="${escapeHtml(t('overrides.in_folder_row_tooltip', { folder: customOverridesFolder }, `Находится в выбранной вами папке Override-замен «Mods / ${customOverridesFolder}»`))}">${escapeHtml(t('overrides.badge_in_overrides', {}, '✓ Ваша папка'))}</span>`
          : `<span class="overrides-outside-pill" title="${escapeHtml(t('overrides.outside_row_tooltip', { folder: customOverridesFolder }, `Находится вне выбранной вами папки «Mods / ${customOverridesFolder}» — мог попасть со скачанным симом или из чужой сборки`))}">${escapeHtml(t('overrides.badge_outside_named', { folder: customOverridesFolder }, `⚠️ Вне «${customOverridesFolder}»`))}</span>`);

      const disabledPill = isDisabled
        ? `<span class="badge-disabled" style="margin-left: 2px;">${escapeHtml(t('overrides.badge_disabled', {}, 'Выкл.'))}</span>`
        : '';

      let priorityBadgeHtml = '';
      if (it.has_conflict && !isDisabled) {
        const role = it.conflict_role || 'overridden';
        if (role === 'winner') {
          priorityBadgeHtml = `<span class="overrides-prio-badge is-winner" title="${escapeHtml(t('overrides.prio_winner_tip', {}, 'Этот мод загружается игрой раньше конфликтующих (по Resource.cfg и алфавиту) и именно он применяется в игре'))}">👑 ${escapeHtml(t('overrides.prio_winner', {}, 'В приоритете (грузится 1-м)'))}</span>`;
        } else if (role === 'partial') {
          priorityBadgeHtml = `<span class="overrides-prio-badge is-partial" title="${escapeHtml(t('overrides.prio_partial_tip', {}, 'Часть ресурсов этого мода грузится первой, а часть перекрывается другим модом'))}">⚖️ ${escapeHtml(t('overrides.prio_partial', {}, 'Частичный приоритет'))}</span>`;
        } else {
          priorityBadgeHtml = `<span class="overrides-prio-badge is-overridden" title="${escapeHtml(t('overrides.prio_overridden_tip', {}, 'Другой мод загружается раньше и перекрывает эти ресурсы в игре'))}">⬇️ ${escapeHtml(t('overrides.prio_overridden', {}, 'Перекрыт (грузится позже)'))}</span>`;
        }
      }

      let conflictHtml = '';
      if (it.has_conflict && conflicts.length > 0) {
        const confTitle = t('overrides.conflict_with_title', { count: conflicts.length }, `⚡ Пересекается по ID с другими модами (${conflicts.length}):`);
        const shownPeers = isExpConflicts ? conflicts : conflicts.slice(0, 2);
        const peersHtml = shownPeers.map(c => {
          const cFp = String(c.file_path || '').replace(/\\/g, '/');
          const cDir = c.folder_path || (cFp.includes('/') ? cFp.slice(0, cFp.lastIndexOf('/')) : '');
          const cFile = c.file_name || (cFp.includes('/') ? cFp.slice(cFp.lastIndexOf('/') + 1) : cFp);
          const cSub = c.submod_name ? ` → ${c.submod_name}` : '';
          const cPrioTag = c.peer_loads_first
            ? `<span class="overrides-peer-prio is-first">👑 ${escapeHtml(t('overrides.peer_loads_first', {}, 'грузится 1-м'))}</span>`
            : `<span class="overrides-peer-prio is-later">⬇️ ${escapeHtml(t('overrides.peer_overridden', {}, 'перекрыт'))}</span>`;
          const cDirTag = cDir ? `<span class="overrides-peer-folder">📁 ${escapeHtml(cDir)}/</span>` : '';
          return `<div class="overrides-peer-row">${cPrioTag} ${cDirTag}<strong>${escapeHtml(cFile + cSub)}</strong> <span style="opacity:0.8;">(${c.shared_keys_count} ID)</span></div>`;
        }).join('');
        const moreBtn = conflicts.length > 2
          ? `<button type="button" class="overrides-targets-toggle btn-ov-toggle-conflicts" data-key="${escapeHtml(k)}" style="margin-top:4px;">${isExpConflicts ? escapeHtml(t('overrides.hide_list', {}, 'Свернуть')) : escapeHtml(t('overrides.show_all_conflicts', { count: conflicts.length }, `Показать все (${conflicts.length})`))}</button>`
          : '';
        conflictHtml = `<div class="overrides-conflict-box">${priorityBadgeHtml ? `<div style="margin-bottom:4px;">${priorityBadgeHtml}</div>` : ''}<div><strong>${escapeHtml(confTitle)}</strong></div>${peersHtml}${moreBtn}</div>`;
      }

      let targetsHtml = '';
      if (samples.length > 0) {
        const previewSamples = samples.slice(0, 2).map(s => escapeHtml(s)).join(', ');
        const btnLabel = isExpTargets
          ? t('overrides.hide_targets', {}, 'Скрыть список ресурсов')
          : t('overrides.show_targets', { count: samples.length }, `Заменяемые ресурсы (${samples.length})`);
        targetsHtml = `
          <div style="margin-top: 4px; font-size: calc(11px * var(--app-font-scale, 1)); color: var(--text-muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap;" title="${escapeHtml(samples.join('\n'))}">
            ${previewSamples}${samples.length > 2 ? '…' : ''}
          </div>
          <button type="button" class="overrides-targets-toggle btn-ov-toggle-targets" data-key="${escapeHtml(k)}">${escapeHtml(btnLabel)}</button>
          ${isExpTargets ? `<div class="overrides-targets-list">${samples.map(s => `<div>• ${escapeHtml(s)}</div>`).join('')}</div>` : ''}
        `;
      }

      const packsHtml = packs.map(pk => `<span class="overrides-pack-badge">${escapeHtml(pk)}</span>`).join('');
      const countLbl = kind === 'name_candidate'
        ? t('overrides.matches_count_lbl', { count: formatNumber(it.matched_count || 1) }, `Совпадений: ${formatNumber(it.matched_count || 1)}`)
        : t('overrides.tgi_count_lbl', { count: formatNumber(it.matched_count || 0) }, `${formatNumber(it.matched_count || 0)} TGI`);

      const sizeLbl = isMerged && it.submod_size_formatted
        ? `${it.submod_size_formatted} <span style="opacity:0.65; font-size:10px;">/ ${it.file_size_formatted}</span>`
        : escapeHtml(it.file_size_formatted || '');

      return `
        <tr class="household-cc-row save-cc-main-row overrides-row ${isDisabled ? 'overrides-disabled-row' : ''}" data-key="${escapeHtml(k)}">
          <td style="width: 34px; text-align: center;">
            <input type="checkbox" class="ov-row-checkbox" data-key="${escapeHtml(k)}" ${isSelected ? 'checked' : ''}>
          </td>
          <td style="min-width: 340px;">
            ${titleHtml}
            <div class="overrides-folder-row">
              ${folderPill}${locationBadge}${disabledPill}
            </div>
            ${targetsHtml}
            ${conflictHtml}
          </td>
          <td style="width: 185px;">
            <div style="display: flex; flex-direction: column; gap: 5px; align-items: flex-start;">
              <span class="overrides-kind-badge is-${escapeHtml(kind)}">${escapeHtml(getKindLabel(kind))}</span>
              ${getCategoryBadge(it.category)}
            </div>
          </td>
          <td style="width: 185px;">
            <div>${packsHtml}</div>
            <div style="margin-top: 4px; font-size: calc(11px * var(--app-font-scale, 1)); color: var(--text-muted); font-family: monospace;">${escapeHtml(countLbl)}</div>
          </td>
          <td style="width: 130px;">
            <div style="font-size: calc(11.5px * var(--app-font-scale, 1)); font-weight: 600; color: ${isDisabled ? '#94a3b8' : '#34d399'};">
              ${escapeHtml(isDisabled ? t('overrides.status_disabled', {}, 'Выключен') : t('overrides.status_enabled', {}, 'Включён'))}
            </div>
            <div style="font-size: calc(11px * var(--app-font-scale, 1)); color: var(--text-muted); margin-top: 2px;">${sizeLbl}</div>
          </td>
        </tr>
      `;
    }).join('');

    tableWrapper.innerHTML = `
      <table class="household-cc-table save-cc-table mod-checker-table high-poly-table overrides-table">
        <thead>
          <tr>
            <th style="width: 34px; text-align: center;">
              <input type="checkbox" id="ovSelectAllCheckbox" ${allOnPageSelected ? 'checked' : ''}>
            </th>
            <th>${thMod}</th>
            <th>${thKind}</th>
            <th>${thTarget}</th>
            <th>${thStatus}</th>
          </tr>
        </thead>
        <tbody>${rowsHtml}</tbody>
      </table>
    `;

    // Bind table event handlers
    const itemByKey = new Map(pageItems.map(it => [getItemKey(it), it]));

    const selectAllCb = document.getElementById('ovSelectAllCheckbox');
    if (selectAllCb) {
      selectAllCb.addEventListener('change', () => {
        pageItems.forEach(it => {
          const key = getItemKey(it);
          if (selectAllCb.checked) selectedKeys.add(key);
          else selectedKeys.delete(key);
        });
        tableWrapper.querySelectorAll('.ov-row-checkbox').forEach(cb => {
          cb.checked = selectAllCb.checked;
        });
        updateBatchDeleteButton();
      });
    }

    tableWrapper.querySelectorAll('.ov-row-checkbox').forEach(cb => {
      cb.addEventListener('change', () => {
        const key = cb.dataset.key;
        if (cb.checked) selectedKeys.add(key);
        else selectedKeys.delete(key);
        updateBatchDeleteButton();
      });
    });

    tableWrapper.querySelectorAll('.btn-ov-toggle-targets').forEach(btn => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        const k = btn.dataset.key;
        if (expandedTargets.has(k)) expandedTargets.delete(k);
        else expandedTargets.add(k);
        renderTable();
      });
    });

    tableWrapper.querySelectorAll('.btn-ov-toggle-conflicts').forEach(btn => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        const k = btn.dataset.key;
        if (expandedConflicts.has(k)) expandedConflicts.delete(k);
        else expandedConflicts.add(k);
        renderTable();
      });
    });

    tableWrapper.querySelectorAll('.overrides-row').forEach(row => {
      const it = itemByKey.get(row.dataset.key);
      if (!it) return;

      row.addEventListener('contextmenu', (e) => {
        e.preventDefault();
        e.stopPropagation();
        showContextMenu(e, it, row);
      });
    });

    renderPagination(totalFiltered, startIdx, endIdx, totalPages);
    updateBatchDeleteButton();
  }

  function renderPagination(totalFiltered, startIdx, endIdx, totalPages) {
    if (!paginationBar) return;
    paginationBar.style.display = 'flex';
    if (paginationInfo) {
      paginationInfo.textContent = t(
        'modcheck.pagination_info',
        {
          start: formatNumber(startIdx + 1),
          end: formatNumber(endIdx),
          from: formatNumber(startIdx + 1),
          to: formatNumber(endIdx),
          total: formatNumber(totalFiltered),
        },
        `Показано ${formatNumber(startIdx + 1)}–${formatNumber(endIdx)} из ${formatNumber(totalFiltered)}`
      );
    }
    if (btnPrev) btnPrev.disabled = currentPage <= 1;
    if (btnNext) btnNext.disabled = currentPage >= totalPages;
    if (paginationControls) {
      paginationControls.style.display = totalPages > 1 ? 'flex' : 'none';
    }
    if (pageNumbers) {
      let pagesHtml = '';
      const maxShown = 7;
      let pStart = Math.max(1, currentPage - 3);
      let pEnd = Math.min(totalPages, pStart + maxShown - 1);
      if (pEnd - pStart + 1 < maxShown) {
        pStart = Math.max(1, pEnd - maxShown + 1);
      }
      if (pStart > 1) {
        pagesHtml += `<button type="button" class="btn-page-num" data-page="1">1</button>`;
        if (pStart > 2) pagesHtml += `<span class="page-ellipsis">…</span>`;
      }
      for (let p = pStart; p <= pEnd; p++) {
        pagesHtml += `<button type="button" class="btn-page-num ${p === currentPage ? 'active' : ''}" data-page="${p}">${p}</button>`;
      }
      if (pEnd < totalPages) {
        if (pEnd < totalPages - 1) pagesHtml += `<span class="page-ellipsis">…</span>`;
        pagesHtml += `<button type="button" class="btn-page-num" data-page="${totalPages}">${totalPages}</button>`;
      }
      pageNumbers.innerHTML = pagesHtml;
      pageNumbers.querySelectorAll('.btn-page-num').forEach(btn => {
        btn.addEventListener('click', () => {
          currentPage = parseInt(btn.dataset.page, 10) || 1;
          renderTable();
          if (tableWrapper) tableWrapper.scrollTop = 0;
        });
      });
    }
  }

  // =========================================================================
  // Actions: 3D Preview, Toggle Enable/Disable, Move, Delete
  // =========================================================================

  function openItemPreview(item) {
    if (!item || !item.file_path) return;
    const isMerged = Boolean(item.is_merged || item.submod_name);
    const previewPayload = {
      relPath: item.file_path,
      isMerged: isMerged,
      subModName: item.submod_name || '',
      subModIndex: item.submod_index !== undefined ? item.submod_index : null,
      instanceHex: item.instance_hex || '',
    };

    if (typeof window.previewPackageMod === 'function') {
      window.previewPackageMod(previewPayload);
    } else if (typeof window.openPackage3DPreviewModal === 'function') {
      const globalLoader = document.getElementById('globalLoadingOverlay');
      if (globalLoader) {
        globalLoader.style.zIndex = '10000250';
        globalLoader.style.display = 'flex';
      }
      fetch(`/api/package/info?path=${encodeURIComponent(item.file_path)}`)
        .then(r => r.json())
        .then(info => {
          if (globalLoader) {
            globalLoader.style.display = 'none';
            globalLoader.style.zIndex = '';
          }
          if (info.error) {
            if (window.showToast) window.showToast(info.error, 'error');
            return;
          }
          if (info.isMerged && typeof window.openMergeModal === 'function') {
            let targetIdx = (typeof item.submod_index === 'number' && item.submod_index >= 0) ? item.submod_index : 0;
            if (info.mergeData && item.submod_name) {
              const normSub = item.submod_name.toLowerCase().replace(/\.package$/i, '').trim();
              const fIdx = info.mergeData.findIndex(sub => (sub.name || '').toLowerCase().replace(/\.package$/i, '').trim() === normSub);
              if (fIdx >= 0) targetIdx = fIdx;
            }
            window.openMergeModal(info, item.file_path, targetIdx, true, item.instance_hex || '');
          } else {
            window.openPackage3DPreviewModal(info, item.file_path);
          }
        })
        .catch(err => {
          if (globalLoader) {
            globalLoader.style.display = 'none';
            globalLoader.style.zIndex = '';
          }
          if (window.showToast) window.showToast(String(err.message || err), 'error');
        });
    }
  }

  async function executeToggleEnableItem(item) {
    if (!item || !item.file_path) return;
    try {
      const res = await fetch('/api/mods/checker/action', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          action: 'toggle_disable',
          source: 'overrides',
          file_path: item.file_path,
        }),
      });
      const data = await res.json();
      if (!data || !data.success) {
        if (window.showToast) window.showToast((data && data.error) || t('overrides.toggle_failed', {}, 'Не удалось переключить файл'), 'error');
        return;
      }
      if (window.showToast) {
        window.showToast(
          data.new_rel_path && data.new_rel_path.toLowerCase().endsWith('.packageoff')
            ? t('overrides.toast_disabled', {}, 'Мод выключен')
            : t('overrides.toast_enabled', {}, 'Мод включён'),
          'success'
        );
      }
      if (typeof window.loadDirectoryTree === 'function') {
        window.loadDirectoryTree(true, true);
      }
      await loadSavedResults();
    } catch (err) {
      if (window.showToast) window.showToast(String(err.message || err), 'error');
    }
  }

  async function toggleEnableItem(item) {
    if (!item || !item.file_path) return;
    const pathLower = String(item.file_path || '').toLowerCase();
    const isDisabling = !item.is_disabled && !pathLower.endsWith('.packageoff') && !pathLower.endsWith('.ts4scriptoff');
    const isMergedPack = Boolean(item.is_merged);
    if (isDisabling && isMergedPack) {
      const packName = item.file_name || String(item.file_path).split(/[\\/]/).pop() || '';
      const subName = item.submod_name || packName;
      const title = t('modal_disable.merge_pack_title', {}, 'Этот мод находится в Merge-паке. Выключить весь Merge-пак?');
      const warning = t(
        'modal_disable.merge_pack_warning',
        { submod: subName, pack: packName },
        `Внимание: мод «${subName}» находится внутри Merge-пака «${packName}». Отключить отдельный мод внутри пака нельзя — будет выключен весь Merge-пак целиком, и все моды внутри него перестанут загружаться в игре.`
      );
      if (typeof window.openMergePackDisableConfirmModal === 'function') {
        window.openMergePackDisableConfirmModal({
          relPath: item.file_path,
          packName,
          subName,
          title,
          warning,
          fallbackSize: Number(item.file_size) || 0,
          onConfirm: () => executeToggleEnableItem(item),
        });
      } else if (typeof window.openDisableConfirmModal === 'function') {
        window.openDisableConfirmModal(
          title,
          [{ name: packName, relPath: item.file_path, size: Number(item.file_size) || 0 }],
          () => executeToggleEnableItem(item),
          { warning }
        );
      } else if (window.confirm(`${title}\n\n${warning}`)) {
        await executeToggleEnableItem(item);
      }
      return;
    }
    await executeToggleEnableItem(item);
  }

  function moveItem(item) {
    if (!item || !item.file_path) return;
    if (typeof window.openModMoveModal === 'function') {
      window.openModMoveModal([item.file_path]);
    } else if (window.showToast) {
      window.showToast(t('overrides.move_unavailable', {}, 'Модуль перемещения недоступен'), 'warning');
    }
  }

  function removeDeletedFromLocalState(filePath, submodName, submodIndex) {
    const nFile = normPath(filePath);
    const nSub = (submodName || '').toLowerCase().trim();
    allItems = allItems.filter(it => {
      if (normPath(it.file_path) !== nFile) return true;
      if (nSub) {
        if ((it.submod_name || '').toLowerCase().trim() === nSub) {
          selectedKeys.delete(getItemKey(it));
          return false;
        }
        return true;
      }
      if (submodIndex !== undefined && submodIndex !== null && it.submod_index === submodIndex) {
        selectedKeys.delete(getItemKey(it));
        return false;
      }
      selectedKeys.delete(getItemKey(it));
      return false;
    });
    updateFolderFilterOptions();
    updateBatchDeleteButton();
  }

  function promptDeleteSingleItem(item) {
    if (!item || !item.file_path) return;
    const isMerged = Boolean(item.is_merged && item.submod_name);
    const subName = item.submod_name || '';
    const packFile = item.file_name || item.file_path.split(/[\\/]/).pop();
    const inCustom = isItemInCustomFolder(item);

    const deleteItemObj = {
      key: getItemKey(item),
      file_path: item.file_path,
      file_name: packFile,
      is_merged: isMerged,
      submod_name: subName,
      submod_index: item.submod_index,
      file_size: item.file_size,
      file_size_formatted: item.file_size_formatted,
      submod_size: item.submod_size,
      submod_size_formatted: item.submod_size_formatted,
      in_overrides_folder: inCustom,
      overrides_folder_name: inCustom ? customOverridesFolder : '',
      category: getKindLabel(item.override_kind),
      poly_badge: `${formatNumber(item.matched_count || 0)} TGI`,
    };

    if (typeof window.openModCheckDeleteConfirmModal === 'function') {
      window.openModCheckDeleteConfirmModal([deleteItemObj], async (confirmedItems, backupDir) => {
        if (!confirmedItems || confirmedItems.length === 0) return;
        const target = confirmedItems[0];
        if (typeof window.setModCheckDeleteModalLoadingState === 'function') {
          window.setModCheckDeleteModalLoadingState(true, t('modcheck.deleting_progress', {}, 'Удаление...'));
        }
        try {
          const action = target.is_merged ? 'delete_submod' : 'delete_file';
          const res = await fetch('/api/mods/checker/action', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              action,
              source: 'overrides',
              file_path: target.file_path,
              submod_name: target.submod_name || undefined,
              submod_index: target.submod_index !== undefined ? target.submod_index : undefined,
              backup_dir: backupDir || undefined,
            }),
          });
          const data = await res.json();
          if (data && data.success) {
            removeDeletedFromLocalState(target.file_path, target.submod_name, target.submod_index);
            if (typeof window.closeModCheckDeleteConfirmModal === 'function') {
              window.closeModCheckDeleteConfirmModal(true);
            }
            if (typeof window.loadDirectoryTree === 'function') {
              window.loadDirectoryTree(true, true);
            }
            await loadSavedResults();
            if (window.showToast) {
              window.showToast(
                data.backed_up
                  ? t('modcheck.deleted_with_backup', {}, 'Удалено (копия сохранена)')
                  : t('modcheck.deleted_success', {}, 'Удалено успешно'),
                'success'
              );
            }
          } else if (window.showToast) {
            window.showToast((data && data.error) || t('modcheck.delete_failed', {}, 'Ошибка удаления'), 'error');
          }
        } catch (err) {
          if (window.showToast) window.showToast(String(err.message || err), 'error');
        } finally {
          if (typeof window.setModCheckDeleteModalLoadingState === 'function') {
            window.setModCheckDeleteModalLoadingState(false);
          }
        }
      });
    }
  }

  function executeBatchDelete() {
    if (selectedKeys.size === 0) return;
    const itemByKey = new Map(allItems.map(it => [getItemKey(it), it]));
    const itemsToDelete = [];
    for (const k of selectedKeys) {
      const it = itemByKey.get(k);
      if (!it) continue;
      const isMerged = Boolean(it.is_merged && it.submod_name);
      const inCustom = isItemInCustomFolder(it);
      itemsToDelete.push({
        key: k,
        file_path: it.file_path,
        file_name: it.file_name || it.file_path.split(/[\\/]/).pop(),
        is_merged: isMerged,
        submod_name: isMerged ? it.submod_name : '',
        submod_index: isMerged ? it.submod_index : undefined,
        file_size: it.file_size,
        file_size_formatted: it.file_size_formatted,
        submod_size: it.submod_size,
        submod_size_formatted: it.submod_size_formatted,
        in_overrides_folder: inCustom,
        overrides_folder_name: inCustom ? customOverridesFolder : '',
        category: getKindLabel(it.override_kind),
      });
    }
    if (itemsToDelete.length === 0) return;

    if (typeof window.openModCheckDeleteConfirmModal === 'function') {
      window.openModCheckDeleteConfirmModal(itemsToDelete, async (confirmedItems, backupDir) => {
        if (!confirmedItems || confirmedItems.length === 0) return;
        if (typeof window.setModCheckDeleteModalLoadingState === 'function') {
          window.setModCheckDeleteModalLoadingState(true, t('modcheck.deleting_progress', {}, 'Удаление...'));
        }
        try {
          const res = await fetch('/api/mods/checker/action', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              action: 'batch_delete',
              source: 'overrides',
              items: confirmedItems.map(ci => ({
                file_path: ci.file_path,
                is_merged: ci.is_merged,
                submod_name: ci.submod_name || undefined,
                submod_index: ci.submod_index !== undefined ? ci.submod_index : undefined,
              })),
              backup_dir: backupDir || undefined,
            }),
          });
          const data = await res.json();
          if (data && data.success) {
            confirmedItems.forEach(ci => {
              removeDeletedFromLocalState(ci.file_path, ci.submod_name, ci.submod_index);
            });
            if (typeof window.closeModCheckDeleteConfirmModal === 'function') {
              window.closeModCheckDeleteConfirmModal(true);
            }
            if (typeof window.loadDirectoryTree === 'function') {
              window.loadDirectoryTree(true, true);
            }
            await loadSavedResults();
            if (window.showToast) {
              window.showToast(t('modcheck.batch_deleted_toast', { count: data.deleted_count || confirmedItems.length }, `Удалено: ${data.deleted_count || confirmedItems.length}`), 'success');
            }
          } else if (window.showToast) {
            window.showToast((data && data.error) || t('modcheck.delete_failed', {}, 'Ошибка пакетного удаления'), 'error');
          }
        } catch (err) {
          if (window.showToast) window.showToast(String(err.message || err), 'error');
        } finally {
          if (typeof window.setModCheckDeleteModalLoadingState === 'function') {
            window.setModCheckDeleteModalLoadingState(false);
          }
        }
      });
    }
  }

  // =========================================================================
  // Context Menu
  // =========================================================================

  function showContextMenu(e, item, row) {
    initDOMElements();
    if (!ctxMenu || !item) return;
    if (ctxMenu.parentElement !== document.body) {
      document.body.appendChild(ctxMenu);
    }
    currentCtxItem = item;
    if (currentCtxRow) currentCtxRow.classList.remove('context-menu-active');
    currentCtxRow = row;
    if (currentCtxRow) currentCtxRow.classList.add('context-menu-active');

    const isMerged = Boolean(item.is_merged && item.submod_name);
    const isDisabled = Boolean(item.is_disabled);

    if (ctxHeader) {
      ctxHeader.textContent = isMerged
        ? `📦 ${item.submod_name}`
        : `📄 ${item.file_name || item.file_path.split(/[\\/]/).pop()}`;
      ctxHeader.style.display = 'block';
    }
    if (ctxView3D) {
      ctxView3D.style.display = 'flex';
    }
    if (ctxView3DText) {
      ctxView3DText.textContent = t('overrides.ctx_view_mod', {}, 'Посмотреть мод');
    }
    if (ctxToggleIcon) ctxToggleIcon.textContent = isDisabled ? '▶️' : '⏸️';
    if (ctxToggleText) {
      ctxToggleText.textContent = isDisabled
        ? t('overrides.ctx_enable', {}, 'Включить мод')
        : t('overrides.ctx_disable', {}, 'Выключить мод');
    }
    if (ctxDeleteText) {
      ctxDeleteText.textContent = isMerged
        ? t('polyscan.ctx_delete_submod', {}, 'Удалить подмод из Merge-пака')
        : t('polyscan.ctx_delete_mod', {}, 'Удалить');
    }

    ctxMenu.style.display = 'block';
    ctxMenu.style.setProperty('position', 'fixed', 'important');
    ctxMenu.style.setProperty('z-index', '10000126', 'important');

    const menuW = ctxMenu.offsetWidth || 240;
    const menuH = ctxMenu.offsetHeight || 200;
    let posX = e.clientX;
    let posY = e.clientY;
    if (posX + menuW > window.innerWidth - 10) posX = Math.max(10, window.innerWidth - menuW - 10);
    if (posY + menuH > window.innerHeight - 10) posY = Math.max(10, window.innerHeight - menuH - 10);
    ctxMenu.style.left = `${posX}px`;
    ctxMenu.style.top = `${posY}px`;
  }

  function closeContextMenu() {
    if (ctxMenu) ctxMenu.style.display = 'none';
    if (currentCtxRow) {
      currentCtxRow.classList.remove('context-menu-active');
      currentCtxRow = null;
    }
    currentCtxItem = null;
  }

  // =========================================================================
  // Event Wiring
  // =========================================================================

  function initEvents() {
    if (eventsInitialized) return;
    eventsInitialized = true;

    if (btnClose) btnClose.addEventListener('click', closeDefaultOverridesModal);
    if (btnMax) {
      btnMax.addEventListener('click', () => {
        const isMax = modalEl && modalEl.classList.contains('is-maximized');
        setMaximized(!isMax);
      });
    }
    if (btnToggleGuide) btnToggleGuide.addEventListener('click', () => applyGuideState(!guideExpanded));
    if (btnStart) btnStart.addEventListener('click', () => startScan(hasPastScan));
    if (btnInitialStart) btnInitialStart.addEventListener('click', () => startScan(false));
    if (btnCancel) btnCancel.addEventListener('click', cancelScan);
    if (btnBatchDelete) btnBatchDelete.addEventListener('click', executeBatchDelete);

    if (btnPickFolder) {
      btnPickFolder.addEventListener('click', () => {
        if (typeof window.openModsFolderPickerModal === 'function') {
          window.openModsFolderPickerModal({
            title: t('overrides.picker_title', {}, '📂 Выбор папки для Override-замен'),
            description: t('overrides.picker_desc', {}, 'Выберите папку внутри Mods, где хранятся ваши отобранные дефолтные замены (Override / DEFAULT).'),
            confirmLabel: t('overrides.btn_confirm_folder', {}, '✓ Выбрать папку'),
            initialRelPath: customOverridesFolder,
            allowRoot: false,
            onSelect: (pickedRel) => saveCustomOverridesFolder(pickedRel),
          });
        }
      });
    }
    if (btnResetFolder) {
      btnResetFolder.addEventListener('click', () => saveCustomOverridesFolder(''));
    }

    document.querySelectorAll('#overridesKindTabs .overrides-kind-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        activeKind = btn.dataset.kind || 'all';
        currentPage = 1;
        renderTable();
      });
    });

    document.querySelectorAll('#overridesCategoryChips .overrides-cat-chip').forEach(chip => {
      chip.addEventListener('click', () => {
        activeCategory = chip.dataset.cat || 'all';
        currentPage = 1;
        renderTable();
      });
    });

    document.querySelectorAll('#overridesNameKeywordChips .overrides-kw-chip').forEach(chip => {
      chip.addEventListener('click', () => {
        const kw = chip.dataset.kw || 'all';
        activeNameKeyword = (kw !== 'all' && activeNameKeyword === kw) ? 'all' : kw;
        currentPage = 1;
        renderTable();
      });
    });

    document.querySelectorAll('#defaultOverridesModal .mod-checker-stat-card').forEach(card => {
      card.addEventListener('click', () => {
        const f = card.dataset.ovFilter || 'all';
        if (f === 'all') {
          activeKind = 'all';
          activeCategory = 'all';
          activeFolderFilter = '';
          onlyConflicts = false;
          onlyOutside = false;
        } else if (f === 'conflicts') {
          onlyConflicts = !onlyConflicts;
          if (onlyConflicts) onlyOutside = false;
        } else if (f === 'outside') {
          onlyOutside = !onlyOutside;
          if (onlyOutside) onlyConflicts = false;
        } else {
          activeKind = (activeKind === f) ? 'all' : f;
        }
        currentPage = 1;
        renderTable();
      });
    });

    if (cbOnlyOutside) {
      cbOnlyOutside.addEventListener('change', () => {
        onlyOutside = Boolean(cbOnlyOutside.checked);
        currentPage = 1;
        renderTable();
      });
    }
    if (cbOnlyConflicts) {
      cbOnlyConflicts.addEventListener('change', () => {
        onlyConflicts = Boolean(cbOnlyConflicts.checked);
        currentPage = 1;
        renderTable();
      });
    }
    if (cbHideDisabled) {
      cbHideDisabled.addEventListener('change', () => {
        hideDisabled = Boolean(cbHideDisabled.checked);
        currentPage = 1;
        renderTable();
      });
    }

    if (searchInput) {
      searchInput.addEventListener('input', () => {
        searchQuery = searchInput.value || '';
        currentPage = 1;
        renderTable();
      });
    }

    if (folderFilterSelect) {
      folderFilterSelect.addEventListener('change', () => {
        activeFolderFilter = folderFilterSelect.value || '';
        currentPage = 1;
        renderTable();
      });
    }

    if (btnPrev) {
      btnPrev.addEventListener('click', () => {
        if (currentPage > 1) {
          currentPage--;
          renderTable();
          if (tableWrapper) tableWrapper.scrollTop = 0;
        }
      });
    }
    if (btnNext) {
      btnNext.addEventListener('click', () => {
        currentPage++;
        renderTable();
        if (tableWrapper) tableWrapper.scrollTop = 0;
      });
    }
    if (pageSizeSelect) {
      pageSizeSelect.addEventListener('change', () => {
        pageSize = pageSizeSelect.value;
        currentPage = 1;
        renderTable();
        if (tableWrapper) tableWrapper.scrollTop = 0;
      });
    }

    if (ctxView3D) {
      ctxView3D.addEventListener('click', () => {
        const target = currentCtxItem;
        closeContextMenu();
        if (target) openItemPreview(target);
      });
    }
    if (ctxToggleDisable) {
      ctxToggleDisable.addEventListener('click', () => {
        const target = currentCtxItem;
        closeContextMenu();
        if (target) toggleEnableItem(target);
      });
    }
    if (ctxMove) {
      ctxMove.addEventListener('click', () => {
        const target = currentCtxItem;
        closeContextMenu();
        if (target) moveItem(target);
      });
    }
    if (ctxOpenFolder) {
      ctxOpenFolder.addEventListener('click', () => {
        const target = currentCtxItem;
        closeContextMenu();
        if (target && target.file_path) {
          fetch(`/api/open_folder?path=${encodeURIComponent(target.file_path)}`).catch(() => {});
        }
      });
    }
    if (ctxCopyPath) {
      ctxCopyPath.addEventListener('click', async () => {
        const target = currentCtxItem;
        closeContextMenu();
        if (target && target.file_path) {
          try {
            await navigator.clipboard.writeText(target.file_path);
            if (window.showToast) window.showToast(t('modcheck.path_copied_toast', {}, 'Путь к файлу скопирован в буфер'), 'info');
          } catch (e) { }
        }
      });
    }
    if (ctxDelete) {
      ctxDelete.addEventListener('click', () => {
        const target = currentCtxItem;
        closeContextMenu();
        if (target) promptDeleteSingleItem(target);
      });
    }

    document.addEventListener('click', (e) => {
      if (ctxMenu && ctxMenu.style.display !== 'none' && !ctxMenu.contains(e.target)) {
        closeContextMenu();
      }
    });
    document.addEventListener('contextmenu', (e) => {
      if (ctxMenu && ctxMenu.style.display !== 'none') {
        if (!ctxMenu.contains(e.target) && !e.target.closest('.overrides-row')) {
          closeContextMenu();
        }
      }
    });
    if (tableWrapper) {
      tableWrapper.addEventListener('scroll', closeContextMenu, { passive: true });
    }
    window.addEventListener('resize', closeContextMenu, { passive: true });

    window.addEventListener('zs:mods-moved', () => {
      if (modalEl && modalEl.style.display !== 'none') {
        loadSavedResults();
      }
    });

    window.addEventListener('zs:language-changed', () => {
      updateFolderBarUI();
      if (hasPastScan && (lastScanTimestamp > 0 || lastScanFormatted)) {
        updateLastScanTime(lastScanFormatted, lastScanTimestamp, lastScanDuration);
        updateHeaderSummary(lastTotalFiles, lastMergedPkgs, lastMergedSubmods);
      }
      if (modalEl && modalEl.style.display !== 'none') {
        renderTable();
      }
    });

    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        const pkgModal = document.getElementById('package3DPreviewModal');
        if (pkgModal && pkgModal.style.display !== 'none') return;
        const delModal = document.getElementById('modCheckDeleteConfirmModal');
        if (delModal && delModal.style.display !== 'none') return;
        const moveModal = document.getElementById('modMoveModal');
        if (moveModal && moveModal.style.display !== 'none') return;
        const isMergeOpen = (typeof window.isMergeModalVisible === 'function') && window.isMergeModalVisible();
        if (isMergeOpen) return;

        if (ctxMenu && ctxMenu.style.display !== 'none') {
          closeContextMenu();
          return;
        }
        if (modalEl && modalEl.style.display !== 'none') {
          closeDefaultOverridesModal();
        }
      }
    });
  }

  window.openDefaultOverridesModal = openDefaultOverridesModal;
  window.closeDefaultOverridesModal = closeDefaultOverridesModal;
  window.resetOverridesCachedState = function () {
    allItems = [];
    hasPastScan = false;
    lastScanTimestamp = 0;
    lastScanFormatted = '';
    selectedKeys.clear();
    recomputeStatsFromLocal();
    if (modalEl && modalEl.style.display !== 'none') {
      renderTable();
    }
  };
})();

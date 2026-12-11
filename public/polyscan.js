/**
 * High-Poly Mesh Finder ("Поиск высокополигональных мешей")
 * Scans all standalone .package mods and Merged packages (0x7FB6AD8A)
 * for CAS and Build/Buy 3D meshes, calculates LOD0 polygon & vertex counts,
 * provides EA Maxis reference benchmarks, filtering, 3D/Merge preview, and deletion.
 */
(function () {
  'use strict';

  const STORAGE_KEY_LAST_SCAN = 'zs_polyscan_last_scan';
  const STORAGE_KEY_GUIDE_OPEN = 'zs_polyscan_guide_open';
  const STORAGE_KEY_MAXIMIZED = 'zs_polyscan_maximized';

  // DOM Elements
  let highPolyModal = null;
  let btnCloseHighPolyModal = null;
  let btnHighPolyMaximize = null;
  let btnHighPolyToggleGuide = null;
  let highPolyGuidePanel = null;
  let btnHighPolyStart = null;
  let btnHighPolyCancel = null;
  let highPolyHeaderSummary = null;
  let highPolyLastScanTime = null;

  // Progress Elements
  let highPolyProgressWrap = null;
  let highPolyProgressFill = null;
  let highPolyProgressStage = null;
  let highPolyProgressFile = null;
  let highPolyProgressFilesCount = null;
  let highPolyProgressPercent = null;

  // Stat Elements
  let statHighPolyTotal = null;
  let statHighPolyNormal = null;
  let statHighPolyElevated = null;
  let statHighPolyHigh = null;
  let statHighPolyExtreme = null;
  let statHighPolyOver100k = null;
  let statHighPolyMax = null;

  // Filter Elements
  let highPolySearchInput = null;
  let polyTabBadgeAll = null;
  let polyTabBadgeCas = null;
  let polyTabBadgeObject = null;
  let highPolyPresetChips = null;
  let highPolyThresholdInput = null;
  let btnHighPolyBatchDelete = null;
  let highPolyBatchDeleteBadge = null;

  // Table & Pagination Elements
  let highPolyTableWrapper = null;
  let highPolyPaginationBar = null;
  let highPolyPaginationInfo = null;
  let btnHighPolyPagePrev = null;
  let btnHighPolyPageNext = null;
  let highPolyPageNumbers = null;
  let highPolyPageSizeSelect = null;

  // Context Menu Elements
  let highPolyContextMenu = null;
  let ctxHighPolyHeader = null;
  let ctxHighPolyView3D = null;
  let ctxHighPolyView3DIcon = null;
  let ctxHighPolyView3DText = null;
  let ctxHighPolyOpenFolder = null;
  let ctxHighPolyCopyPath = null;
  let ctxHighPolyDividerDanger = null;
  let ctxHighPolyDelete = null;
  let ctxHighPolyDeleteText = null;

  // State
  let pollInterval = null;
  let allItems = [];
  let currentPageItems = [];
  let filteredItems = [];
  let selectedKeys = new Set();
  let activeCategory = 'all'; // 'all' | 'cas' | 'object'
  let activeSeverityFilter = ''; // '' | 'normal' | 'elevated' | 'high' | 'extreme'
  let polyThreshold = 15000;
  let searchQuery = '';
  let sortCol = 'polys'; // 'name' | 'category' | 'size' | 'polys' | 'verts'
  let sortDir = 'desc';
  let currentPage = 1;
  let pageSize = 50;

  let hasPastScan = false;
  let hasLoadedResults = false;
  let isLoadingResults = false;
  let lastScanTimestamp = 0;
  let lastScanFormatted = '';
  let lastScanDuration = 0;
  let lastTotalFiles = 0;
  let lastMergedPkgs = 0;
  let lastMergedSubmods = 0;
  let lastStats = {};

  let currentCtxItem = null;
  let currentCtxRow = null;

  function t(key, params, fallback) {
    if (typeof window.t === 'function') {
      return window.t(key, params, fallback);
    }
    return fallback || key;
  }

  function escapeHtml(str) {
    if (str === null || str === undefined) return '';
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function formatNumber(num) {
    const n = Number(num || 0);
    if (!Number.isFinite(n)) return '0';
    return Math.round(n).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ' ');
  }

  function formatFileSize(bytes) {
    const b = Number(bytes || 0);
    if (b <= 0) return '0 B';
    if (b < 1024) return `${b} B`;
    if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KB`;
    return `${(b / (1024 * 1024)).toFixed(2)} MB`;
  }

  function normPath(p) {
    return (p || '').replace(/\\/g, '/').toLowerCase().trim();
  }

  function getItemKey(item) {
    if (!item) return '';
    if (item.key) return item.key;
    if (item.is_merged && item.submod_name) {
      if (item.submod_index !== undefined && item.submod_index !== null) {
        return `${item.file_path}:::${item.submod_name}:::sub_${item.submod_index}`;
      }
      return `${item.file_path}:::${item.submod_name}`;
    }
    return item.file_path || '';
  }

  function readStoredScanSummary() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY_LAST_SCAN);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && (parsed.lastScanTimestamp > 0 || parsed.lastScanFormatted)) {
          return parsed;
        }
      }
    } catch (e) {}
    return null;
  }

  function writeStoredScanSummary(summary) {
    try {
      if (summary && (summary.lastScanTimestamp > 0 || summary.lastScanFormatted)) {
        localStorage.setItem(STORAGE_KEY_LAST_SCAN, JSON.stringify(summary));
      }
    } catch (e) {}
  }

  const initialStored = readStoredScanSummary();
  if (initialStored) {
    hasPastScan = true;
    lastScanTimestamp = initialStored.lastScanTimestamp || 0;
    lastScanFormatted = initialStored.lastScanFormatted || '';
    lastScanDuration = Number(initialStored.lastScanDuration || 0);
    lastTotalFiles = initialStored.totalFiles || 0;
    lastMergedPkgs = initialStored.mergedPackagesCount || 0;
    lastMergedSubmods = initialStored.mergedSubmodsCount || 0;
    lastStats = initialStored.stats || {};
  }

  function initDOMElements() {
    highPolyModal = document.getElementById('highPolyModal');
    btnCloseHighPolyModal = document.getElementById('btnCloseHighPolyModal');
    btnHighPolyMaximize = document.getElementById('btnHighPolyMaximize');
    btnHighPolyToggleGuide = document.getElementById('btnHighPolyToggleGuide');
    highPolyGuidePanel = document.getElementById('highPolyGuidePanel');
    btnHighPolyStart = document.getElementById('btnHighPolyStart');
    btnHighPolyCancel = document.getElementById('btnHighPolyCancel');
    highPolyHeaderSummary = document.getElementById('highPolyHeaderSummary');
    highPolyLastScanTime = document.getElementById('highPolyLastScanTime');

    highPolyProgressWrap = document.getElementById('highPolyProgressWrap');
    highPolyProgressFill = document.getElementById('highPolyProgressFill');
    highPolyProgressStage = document.getElementById('highPolyProgressStage');
    highPolyProgressFile = document.getElementById('highPolyProgressFile');
    highPolyProgressFilesCount = document.getElementById('highPolyProgressFilesCount');
    highPolyProgressPercent = document.getElementById('highPolyProgressPercent');

    statHighPolyTotal = document.getElementById('statHighPolyTotal');
    statHighPolyNormal = document.getElementById('statHighPolyNormal');
    statHighPolyElevated = document.getElementById('statHighPolyElevated');
    statHighPolyHigh = document.getElementById('statHighPolyHigh');
    statHighPolyExtreme = document.getElementById('statHighPolyExtreme');
    statHighPolyOver100k = document.getElementById('statHighPolyOver100k');
    statHighPolyMax = document.getElementById('statHighPolyMax');

    const btnInit = document.getElementById('btnHighPolyInitialStart');
    if (btnInit && !btnInit.dataset.bound) {
      btnInit.dataset.bound = 'true';
      btnInit.addEventListener('click', startScan);
    }

    highPolySearchInput = document.getElementById('highPolySearchInput');
    polyTabBadgeAll = document.getElementById('polyTabBadgeAll');
    polyTabBadgeCas = document.getElementById('polyTabBadgeCas');
    polyTabBadgeObject = document.getElementById('polyTabBadgeObject');
    highPolyPresetChips = document.getElementById('highPolyPresetChips');
    highPolyThresholdInput = document.getElementById('highPolyThresholdInput');
    btnHighPolyBatchDelete = document.getElementById('btnHighPolyBatchDelete');
    highPolyBatchDeleteBadge = document.getElementById('highPolyBatchDeleteBadge');

    highPolyTableWrapper = document.getElementById('highPolyTableWrapper');
    highPolyPaginationBar = document.getElementById('highPolyPaginationBar');
    highPolyPaginationInfo = document.getElementById('highPolyPaginationInfo');
    btnHighPolyPagePrev = document.getElementById('btnHighPolyPagePrev');
    btnHighPolyPageNext = document.getElementById('btnHighPolyPageNext');
    highPolyPageNumbers = document.getElementById('highPolyPageNumbers');
    highPolyPageSizeSelect = document.getElementById('highPolyPageSizeSelect');

    highPolyContextMenu = document.getElementById('highPolyContextMenu');
    if (highPolyContextMenu && highPolyContextMenu.parentElement !== document.body) {
      document.body.appendChild(highPolyContextMenu);
    }
    ctxHighPolyHeader = document.getElementById('ctxHighPolyHeader');
    ctxHighPolyView3D = document.getElementById('ctxHighPolyView3D');
    ctxHighPolyView3DIcon = document.getElementById('ctxHighPolyView3DIcon');
    ctxHighPolyView3DText = document.getElementById('ctxHighPolyView3DText');
    ctxHighPolyOpenFolder = document.getElementById('ctxHighPolyOpenFolder');
    ctxHighPolyCopyPath = document.getElementById('ctxHighPolyCopyPath');
    ctxHighPolyDividerDanger = document.getElementById('ctxHighPolyDividerDanger');
    ctxHighPolyDelete = document.getElementById('ctxHighPolyDelete');
    ctxHighPolyDeleteText = document.getElementById('ctxHighPolyDeleteText');

    // Restore guide open/collapsed state
    const guidePref = localStorage.getItem(STORAGE_KEY_GUIDE_OPEN);
    const isGuideOpen = guidePref !== 'false';
    if (highPolyGuidePanel) {
      highPolyGuidePanel.style.display = isGuideOpen ? 'block' : 'none';
    }
    if (btnHighPolyToggleGuide) {
      btnHighPolyToggleGuide.classList.toggle('active', isGuideOpen);
    }
  }

  // =========================================================================
  // Modal Open / Close / Maximize
  // =========================================================================

  function openHighPolyModal() {
    initDOMElements();
    if (typeof window.closeDropdownMenu === 'function') {
      window.closeDropdownMenu();
    }
    if (!highPolyModal) return;

    highPolyModal.style.display = 'flex';
    highPolyModal.classList.add('active');

    const isMax = localStorage.getItem(STORAGE_KEY_MAXIMIZED) === 'true';
    setHighPolyMaximized(isMax);

    checkStatusOnOpen();
  }

  function closeHighPolyModal() {
    closeHighPolyContextMenu();
    if (!highPolyModal) {
      highPolyModal = document.getElementById('highPolyModal');
    }
    if (!highPolyModal) return;
    highPolyModal.style.display = 'none';
    highPolyModal.classList.remove('active');
    if (pollInterval) {
      clearInterval(pollInterval);
      pollInterval = null;
    }
  }

  function setHighPolyMaximized(isMax) {
    if (!highPolyModal) return;
    highPolyModal.classList.toggle('is-maximized', isMax);
    localStorage.setItem(STORAGE_KEY_MAXIMIZED, String(isMax));

    const iconMax = btnHighPolyMaximize ? btnHighPolyMaximize.querySelector('.icon-maximize') : null;
    const iconRestore = btnHighPolyMaximize ? btnHighPolyMaximize.querySelector('.icon-restore') : null;
    if (iconMax && iconRestore) {
      iconMax.style.display = isMax ? 'none' : 'block';
      iconRestore.style.display = isMax ? 'block' : 'none';
    }
    if (btnHighPolyMaximize) {
      btnHighPolyMaximize.title = isMax
        ? t('household.btn_restore', {}, 'Восстановить')
        : t('household.btn_maximize', {}, 'Развернуть');
    }
  }

  function toggleGuidePanel() {
    if (!highPolyGuidePanel) return;
    const isVisible = highPolyGuidePanel.style.display !== 'none';
    const nextState = !isVisible;
    highPolyGuidePanel.style.display = nextState ? 'block' : 'none';
    if (btnHighPolyToggleGuide) {
      btnHighPolyToggleGuide.classList.toggle('active', nextState);
    }
    try {
      localStorage.setItem(STORAGE_KEY_GUIDE_OPEN, String(nextState));
    } catch (e) {}
  }

  // =========================================================================
  // Scanner Status, Start, Cancel & Results Loading
  // =========================================================================

  async function checkStatusOnOpen() {
    try {
      const res = await fetch('/api/mods/polyscan/status');
      if (!res.ok) {
        if (hasPastScan) {
          if (!allItems || allItems.length === 0) renderLoadingScreen();
          await loadResults();
        }
        return;
      }
      const data = await res.json();
      updateUIWithStatus(data);

      if (data.running) {
        startPolling();
      } else if (data.has_past_scan || (data.last_scanned && data.last_scanned > 0) || (data.items_count && data.items_count > 0) || hasPastScan) {
        hasPastScan = true;
        const serverTs = data.last_scanned || 0;
        if (hasLoadedResults && allItems && allItems.length > 0 && serverTs > 0 && serverTs === lastScanTimestamp) {
          renderTable();
          return;
        }
        if (!hasLoadedResults || !allItems || allItems.length === 0) {
          renderLoadingScreen();
        }
        await loadResults();
      } else {
        hasPastScan = false;
        renderInitialScreen();
      }
    } catch (e) {
      console.error('[PolyScan] Error checking status:', e);
      if (hasPastScan) {
        if (!allItems || allItems.length === 0) renderLoadingScreen();
        loadResults().catch(() => {});
      }
    }
  }

  async function startScan() {
    try {
      selectedKeys.clear();
      updateBatchDeleteButton();
      if (btnHighPolyStart) btnHighPolyStart.style.display = 'none';
      if (btnHighPolyCancel) btnHighPolyCancel.style.display = 'inline-flex';
      if (highPolyProgressWrap) highPolyProgressWrap.style.display = 'block';
      if (highPolyProgressFill) highPolyProgressFill.style.width = '2%';
      if (highPolyProgressPercent) highPolyProgressPercent.textContent = '0%';
      if (highPolyProgressStage) {
        highPolyProgressStage.textContent = t('polyscan.stage_starting', {}, 'Подготовка сканирования 3D-мешей...');
      }

      const res = await fetch('/api/mods/polyscan/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({})
      });
      const data = await res.json();
      if (data.error) {
        if (window.showToast) window.showToast(data.error, 'error');
        if (btnHighPolyStart) btnHighPolyStart.style.display = 'inline-flex';
        if (btnHighPolyCancel) btnHighPolyCancel.style.display = 'none';
        if (highPolyProgressWrap) highPolyProgressWrap.style.display = 'none';
        return;
      }
      startPolling();
    } catch (e) {
      console.error('[PolyScan] Failed to start scan:', e);
      if (window.showToast) window.showToast(String(e.message || e), 'error');
      if (btnHighPolyStart) btnHighPolyStart.style.display = 'inline-flex';
      if (btnHighPolyCancel) btnHighPolyCancel.style.display = 'none';
    }
  }

  async function cancelScan() {
    try {
      await fetch('/api/mods/polyscan/cancel', { method: 'POST' });
    } catch (e) {
      console.warn('[PolyScan] Cancel error:', e);
    }
  }

  function startPolling() {
    if (pollInterval) clearInterval(pollInterval);
    pollInterval = setInterval(async () => {
      try {
        const res = await fetch('/api/mods/polyscan/status');
        if (!res.ok) return;
        const data = await res.json();
        updateUIWithStatus(data);
        if (!data.running) {
          clearInterval(pollInterval);
          pollInterval = null;
          if (data.status === 'finished' || data.has_past_scan) {
            hasPastScan = true;
            await loadResults(true);
          } else if (data.status === 'cancelled') {
            if (window.showToast) {
              window.showToast(t('polyscan.scan_cancelled_toast', {}, 'Поиск высокополигональных модов остановлен'), 'info');
            }
            if (hasPastScan && allItems.length > 0) {
              renderTable();
            } else {
              renderInitialScreen();
            }
          }
        }
      } catch (e) {
        console.warn('[PolyScan] Poll error:', e);
      }
    }, 350);
  }

  function updateUIWithStatus(data) {
    if (!data) return;
    const isRunning = Boolean(data.running);

    if (btnHighPolyStart) {
      btnHighPolyStart.style.display = isRunning ? 'none' : 'inline-flex';
      if (hasPastScan || data.has_past_scan || data.last_scanned) {
        btnHighPolyStart.innerHTML = '<span>🔄</span> <span data-i18n="polyscan.btn_rescan">' + escapeHtml(t('polyscan.btn_rescan', {}, 'Пересканировать')) + '</span>';
      } else {
        btnHighPolyStart.innerHTML = '<span>▶</span> <span data-i18n="polyscan.btn_start">' + escapeHtml(t('polyscan.btn_start', {}, 'Начать поиск')) + '</span>';
      }
    }
    if (btnHighPolyCancel) {
      btnHighPolyCancel.style.display = isRunning ? 'inline-flex' : 'none';
    }
    if (highPolyProgressWrap) {
      highPolyProgressWrap.style.display = isRunning ? 'block' : 'none';
    }

    if (isRunning) {
      const pct = Math.min(100, Math.max(0, Number(data.progress || 0)));
      if (highPolyProgressFill) highPolyProgressFill.style.width = `${pct}%`;
      if (highPolyProgressPercent) highPolyProgressPercent.textContent = `${pct}%`;

      let stageText = t('polyscan.stage_scanning', {}, 'Анализ геометрии мешей (GEOM / MODL)...');
      if (data.stage === 'discovering') {
        stageText = t('polyscan.stage_discovering', {}, 'Поиск файлов .package в папке Mods...');
      } else if (data.stage === 'scanning_meshes') {
        stageText = t('polyscan.stage_scanning', {}, 'Анализ геометрии мешей (GEOM / MODL)...');
      }
      if (highPolyProgressStage) highPolyProgressStage.textContent = stageText;
      if (highPolyProgressFile) highPolyProgressFile.textContent = data.current_file || '';

      if (highPolyProgressFilesCount) {
        if (data.total_files > 0) {
          highPolyProgressFilesCount.style.display = 'inline-flex';
          highPolyProgressFilesCount.textContent = `${formatNumber(data.scanned_files || 0)} / ${formatNumber(data.total_files)}`;
        } else {
          highPolyProgressFilesCount.style.display = 'none';
        }
      }
    }

    if (data.stats) {
      lastStats = data.stats;
      updateHeroStats(data.stats);
    }
    if (data.total_files !== undefined) lastTotalFiles = data.total_files;
    if (data.merged_packages_count !== undefined) lastMergedPkgs = data.merged_packages_count;
    if (data.merged_submods_count !== undefined) lastMergedSubmods = data.merged_submods_count;

    if (data.last_scanned || data.last_scanned_formatted) {
      lastScanTimestamp = data.last_scanned || lastScanTimestamp;
      lastScanFormatted = data.last_scanned_formatted || lastScanFormatted;
      lastScanDuration = Number((data.stats && data.stats.elapsed_time) || lastScanDuration || 0);
      updateLastScanTime(lastScanFormatted, lastScanTimestamp, lastScanDuration);
      updateHeaderSummary(lastTotalFiles, lastMergedPkgs, lastMergedSubmods);
    }
  }

  async function loadResults(isFreshScan = false) {
    if (isLoadingResults) return;
    isLoadingResults = true;
    try {
      const res = await fetch('/api/mods/polyscan/results');
      if (!res.ok) return;
      const data = await res.json();

      allItems = Array.isArray(data.items) ? data.items : [];
      hasLoadedResults = true;

      if (data.stats) {
        lastStats = data.stats;
        updateHeroStats(data.stats);
      }
      if (data.total_files !== undefined) lastTotalFiles = data.total_files;
      if (data.merged_packages_count !== undefined) lastMergedPkgs = data.merged_packages_count;
      if (data.merged_submods_count !== undefined) lastMergedSubmods = data.merged_submods_count;
      if (data.last_scanned) lastScanTimestamp = data.last_scanned;
      if (data.last_scanned_formatted) lastScanFormatted = data.last_scanned_formatted;
      if (data.stats && data.stats.elapsed_time !== undefined) {
        lastScanDuration = Number(data.stats.elapsed_time || 0);
      }

      if (lastScanTimestamp > 0 || lastScanFormatted) {
        hasPastScan = true;
        updateLastScanTime(lastScanFormatted, lastScanTimestamp, lastScanDuration);
        updateHeaderSummary(lastTotalFiles, lastMergedPkgs, lastMergedSubmods);
        writeStoredScanSummary({
          lastScanTimestamp,
          lastScanFormatted,
          lastScanDuration,
          totalFiles: lastTotalFiles,
          mergedPackagesCount: lastMergedPkgs,
          mergedSubmodsCount: lastMergedSubmods,
          stats: lastStats
        });
      }

      if (btnHighPolyStart && hasPastScan) {
        btnHighPolyStart.innerHTML = '<span>🔄</span> <span data-i18n="polyscan.btn_rescan">' + escapeHtml(t('polyscan.btn_rescan', {}, 'Пересканировать')) + '</span>';
      }

      // If default threshold (> 15000) yields 0 items on fresh load when meshes exist, lower threshold to 0 so user sees all meshes
      if (isFreshScan && polyThreshold > 0 && allItems.length > 0) {
        const hasAboveThreshold = allItems.some(it => (it.poly_count || 0) > polyThreshold);
        if (!hasAboveThreshold) {
          setThreshold(0, false);
        }
      }

      renderTable();
    } catch (e) {
      console.error('[PolyScan] Failed to load results:', e);
    } finally {
      isLoadingResults = false;
    }
  }

  function updateHeroStats(stats) {
    const s = stats || {};
    const totalCount = s.total_mesh_mods || s.total_mesh_items || (allItems ? allItems.length : 0);
    if (statHighPolyTotal) statHighPolyTotal.textContent = formatNumber(totalCount);
    if (statHighPolyNormal) statHighPolyNormal.textContent = formatNumber(s.normal_count !== undefined ? s.normal_count : (allItems ? allItems.filter(i => i.severity === 'normal').length : 0));
    if (statHighPolyElevated) statHighPolyElevated.textContent = formatNumber(s.elevated_count !== undefined ? s.elevated_count : (allItems ? allItems.filter(i => i.severity === 'elevated').length : 0));
    if (statHighPolyHigh) statHighPolyHigh.textContent = formatNumber(s.high_count !== undefined ? s.high_count : (allItems ? allItems.filter(i => i.severity === 'high').length : 0));
    if (statHighPolyExtreme) statHighPolyExtreme.textContent = formatNumber(s.extreme_count !== undefined ? s.extreme_count : (allItems ? allItems.filter(i => i.severity === 'extreme').length : 0));

    let over100k = s.over_100k_count;
    if (over100k === undefined && allItems) {
      over100k = allItems.filter(i => (Number(i.poly_count) || 0) > 100000).length;
    }
    if (statHighPolyOver100k) {
      statHighPolyOver100k.textContent = formatNumber(over100k || 0);
    }
    if (statHighPolyMax) {
      const maxP = s.max_polys || s.max_poly_count || (allItems && allItems.length ? Math.max(...allItems.map(i => Number(i.poly_count) || 0)) : 0);
      statHighPolyMax.textContent = formatNumber(maxP || 0);
    }
  }

  function updateHeaderSummary(totalFiles, mergedPkgs, mergedSubmods) {
    if (totalFiles !== undefined && totalFiles !== null) lastTotalFiles = totalFiles;
    if (mergedPkgs !== undefined && mergedPkgs !== null) lastMergedPkgs = mergedPkgs;
    if (mergedSubmods !== undefined && mergedSubmods !== null) lastMergedSubmods = mergedSubmods;

    if (!highPolyHeaderSummary) return;
    const tf = (totalFiles !== undefined && totalFiles !== null) ? totalFiles : (lastTotalFiles || 0);
    const mp = (mergedPkgs !== undefined && mergedPkgs !== null) ? mergedPkgs : (lastMergedPkgs || 0);
    const ms = (mergedSubmods !== undefined && mergedSubmods !== null) ? mergedSubmods : (lastMergedSubmods || 0);

    if (!tf && !mp && (!allItems || allItems.length === 0)) {
      highPolyHeaderSummary.innerHTML = '';
      return;
    }
    const filesLabel = t('polyscan.summary_files', { count: formatNumber(tf || 0) }, `Файлов: ${formatNumber(tf || 0)}`);
    const mergeLabel = t('polyscan.summary_merge', { packs: formatNumber(mp || 0), submods: formatNumber(ms || 0) }, `Merge-паков: ${formatNumber(mp || 0)} (подмодов: ${formatNumber(ms || 0)})`);
    highPolyHeaderSummary.innerHTML = `
      <span class="modcheck-summary-pill">📄 ${escapeHtml(filesLabel)}</span>
      <span class="modcheck-summary-pill">📦 ${escapeHtml(mergeLabel)}</span>
    `;
  }

  function updateLastScanTime(formattedStr, timestamp, durationSec) {
    if (!highPolyLastScanTime) return;
    if (!formattedStr && !timestamp) {
      highPolyLastScanTime.style.display = 'none';
      return;
    }
    let displayStr = formattedStr || '';
    if (timestamp > 0) {
      try {
        const dt = new Date(timestamp * 1000);
        const pad = (n) => String(n).padStart(2, '0');
        displayStr = `${pad(dt.getDate())}.${pad(dt.getMonth() + 1)}.${dt.getFullYear()} ${pad(dt.getHours())}:${pad(dt.getMinutes())}`;
      } catch (e) {}
    }
    const durStr = durationSec > 0 ? ` (${durationSec.toFixed(1)}s)` : '';
    highPolyLastScanTime.textContent = `🕒 ${t('modcheck.last_scan_prefix', {}, 'Проверка:')} ${displayStr}${durStr}`;
    highPolyLastScanTime.style.display = 'inline-block';
  }

  // =========================================================================
  // Filtering, Threshold & Sorting
  // =========================================================================

  function setThreshold(val, shouldRender = true) {
    const num = Math.max(0, parseInt(val, 10) || 0);
    polyThreshold = num;
    activeSeverityFilter = '';

    if (highPolyThresholdInput && Number(highPolyThresholdInput.value) !== num) {
      highPolyThresholdInput.value = String(num);
    }

    if (highPolyPresetChips) {
      highPolyPresetChips.querySelectorAll('.high-poly-preset-chip').forEach(chip => {
        const chipVal = parseInt(chip.dataset.threshold, 10);
        chip.classList.toggle('active', chipVal === num);
      });
    }

    document.querySelectorAll('#highPolyModal .mod-checker-stat-card').forEach(card => {
      card.classList.remove('active');
    });

    currentPage = 1;
    if (shouldRender) {
      renderTable();
    }
  }

  function setCategory(cat, shouldRender = true) {
    activeCategory = cat || 'all';
    document.querySelectorAll('#highPolyCategoryTabs .high-poly-cat-btn').forEach(btn => {
      btn.classList.toggle('active', btn.dataset.cat === activeCategory);
    });
    currentPage = 1;
    if (shouldRender) {
      renderTable();
    }
  }

  function getCasSubtypeLabel(subtypeKey) {
    if (!subtypeKey) return 'CAS';
    const map = {
      hair: t('polyscan.cas_sub_hair', {}, 'Причёска'),
      hat: t('polyscan.cas_sub_hat', {}, 'Головной убор'),
      head: t('polyscan.cas_sub_head', {}, 'Голова / Лицо'),
      top: t('polyscan.cas_sub_top', {}, 'Верх (Одежда)'),
      bottom: t('polyscan.cas_sub_bottom', {}, 'Низ (Одежда)'),
      full_body: t('polyscan.cas_sub_body', {}, 'В полный рост'),
      shoes: t('polyscan.cas_sub_shoes', {}, 'Обувь'),
      accessory: t('polyscan.cas_sub_accessory', {}, 'Аксессуар'),
      cas_other: t('polyscan.cas_sub_other', {}, 'CAS деталь')
    };
    return map[subtypeKey] || 'CAS';
  }

  function getSeverityInfo(item) {
    const sev = item.severity || 'normal';
    const cat = item.category || 'cas';
    const polys = Number(item.poly_count || 0);

    if (sev === 'extreme') {
      const mult = cat === 'cas' ? (polys / 5000).toFixed(1) : (polys / 2500).toFixed(1);
      return {
        cls: 'is-extreme',
        icon: '🔴',
        label: t('polyscan.sev_extreme', {}, 'Экстремальные'),
        tooltip: cat === 'cas'
          ? t('polyscan.tip_cas_extreme', { polys: formatNumber(polys), mult }, `Экстремальная нагрузка (${formatNumber(polys)} полигонов — в ~${mult}x выше нормы EA Maxis для CAS и больше чем у 3–5 целых симов!). Сильно снижает FPS и увеличивает время загрузки.`)
          : t('polyscan.tip_obj_extreme', { polys: formatNumber(polys), mult }, `Экстремальная нагрузка (${formatNumber(polys)} полигонов — в ~${mult}x выше нормы EA Maxis для мебели!). Размещение нескольких таких объектов на участке вызовет лаги камеры.`)
      };
    }
    if (sev === 'high') {
      return {
        cls: 'is-high',
        icon: '🟠',
        label: t('polyscan.sev_high', {}, 'Высокие'),
        tooltip: cat === 'cas'
          ? t('polyscan.tip_cas_high', { polys: formatNumber(polys) }, `Высокое число полигонов для CAS (${formatNumber(polys)}). Превышает вес всего сима в базовой игре (10 000 – 15 000).`)
          : t('polyscan.tip_obj_high', { polys: formatNumber(polys) }, `Высокое число полигонов для объекта Build/Buy (${formatNumber(polys)}). Допустимо только для крупных детализированных объектов в 1 экземпляре.`)
      };
    }
    if (sev === 'elevated') {
      return {
        cls: 'is-elevated',
        icon: '🟡',
        label: t('polyscan.sev_elevated', {}, 'Выше нормы'),
        tooltip: cat === 'cas'
          ? t('polyscan.tip_cas_elevated', { polys: formatNumber(polys) }, `Выше стандарта EA Maxis (${formatNumber(polys)} полигонов), но типично для детализированных Alpha CC причёсок и одежды.`)
          : t('polyscan.tip_obj_elevated', { polys: formatNumber(polys) }, `Выше стандарта EA Maxis (${formatNumber(polys)} полигонов), приемлемо для сложной мебели и декора.`)
      };
    }
    return {
      cls: 'is-normal',
      icon: '🟢',
      label: t('polyscan.sev_normal', {}, 'Норма'),
      tooltip: cat === 'cas'
        ? t('polyscan.tip_cas_normal', { polys: formatNumber(polys) }, `Оптимальное количество полигонов для CAS (${formatNumber(polys)}). Не нагружает видеокарту.`)
        : t('polyscan.tip_obj_normal', { polys: formatNumber(polys) }, `Оптимальное количество полигонов для Build/Buy (${formatNumber(polys)}). Отличная оптимизация.`)
    };
  }

  function applyFiltersAndSort() {
    const q = (searchQuery || '').trim().toLowerCase();

    // Update category tab badges based on current threshold + search + severity
    let countAll = 0;
    let countCas = 0;
    let countObj = 0;

    const matchingThresholdAndSearch = [];

    for (let i = 0; i < allItems.length; i++) {
      const it = allItems[i];
      const polys = Number(it.poly_count || 0);

      // Threshold filter: show mods where poly_count > polyThreshold
      if (polyThreshold > 0 && polys <= polyThreshold) {
        continue;
      }

      // Optional severity card filter
      if (activeSeverityFilter && it.severity !== activeSeverityFilter) {
        continue;
      }

      // Search query filter
      if (q) {
        const fName = (it.file_name || '').toLowerCase();
        const sName = (it.submod_name || '').toLowerCase();
        const dName = (it.display_name || '').toLowerCase();
        const fPath = (it.file_path || '').toLowerCase();
        const subLabel = getCasSubtypeLabel(it.cas_subtype).toLowerCase();
        if (!fName.includes(q) && !sName.includes(q) && !dName.includes(q) && !fPath.includes(q) && !subLabel.includes(q)) {
          continue;
        }
      }

      countAll++;
      if (it.category === 'cas') countCas++;
      else if (it.category === 'object') countObj++;

      if (activeCategory === 'all' || it.category === activeCategory) {
        matchingThresholdAndSearch.push(it);
      }
    }

    if (polyTabBadgeAll) polyTabBadgeAll.textContent = formatNumber(countAll);
    if (polyTabBadgeCas) polyTabBadgeCas.textContent = formatNumber(countCas);
    if (polyTabBadgeObject) polyTabBadgeObject.textContent = formatNumber(countObj);

    // Sort matching items
    const dir = sortDir === 'asc' ? 1 : -1;
    matchingThresholdAndSearch.sort((a, b) => {
      if (sortCol === 'polys') {
        const diff = (Number(a.poly_count) || 0) - (Number(b.poly_count) || 0);
        if (diff !== 0) return diff * dir;
        return ((Number(a.vertex_count) || 0) - (Number(b.vertex_count) || 0)) * dir;
      }
      if (sortCol === 'verts') {
        const diff = (Number(a.vertex_count) || 0) - (Number(b.vertex_count) || 0);
        if (diff !== 0) return diff * dir;
        return ((Number(a.poly_count) || 0) - (Number(b.poly_count) || 0)) * dir;
      }
      if (sortCol === 'size') {
        const sizeA = a.is_merged && a.submod_size ? Number(a.submod_size) : Number(a.file_size || 0);
        const sizeB = b.is_merged && b.submod_size ? Number(b.submod_size) : Number(b.file_size || 0);
        const diff = sizeA - sizeB;
        if (diff !== 0) return diff * dir;
        return ((Number(b.poly_count) || 0) - (Number(a.poly_count) || 0));
      }
      if (sortCol === 'category') {
        const catA = `${a.category || ''}_${a.cas_subtype || ''}`;
        const catB = `${b.category || ''}_${b.cas_subtype || ''}`;
        const cmp = catA.localeCompare(catB);
        if (cmp !== 0) return cmp * dir;
        return ((Number(b.poly_count) || 0) - (Number(a.poly_count) || 0));
      }
      // 'name'
      const nameA = (a.file_name || '') + ' ' + (a.submod_name || '');
      const nameB = (b.file_name || '') + ' ' + (b.submod_name || '');
      const cmp = nameA.localeCompare(nameB, undefined, { numeric: true, sensitivity: 'base' });
      if (cmp !== 0) return cmp * dir;
      return ((Number(b.poly_count) || 0) - (Number(a.poly_count) || 0));
    });

    filteredItems = matchingThresholdAndSearch;
  }

  // =========================================================================
  // Table Rendering & Pagination
  // =========================================================================

  function renderInitialScreen() {
    if (!highPolyTableWrapper) return;
    if (highPolyPaginationBar) highPolyPaginationBar.style.display = 'none';
    if (btnHighPolyBatchDelete) btnHighPolyBatchDelete.style.display = 'none';

    highPolyTableWrapper.innerHTML = `
      <div style="padding: 52px 20px; text-align: center; color: var(--text-dim);">
        <div style="font-size: 40px; margin-bottom: 12px;">📐</div>
        <div style="font-size: 16px; font-weight: 700; color: var(--text-main); margin-bottom: 8px;" data-i18n="polyscan.initial_title">
          ${escapeHtml(t('polyscan.initial_title', {}, 'Поиск высокополигональных модов еще не запускался'))}
        </div>
        <div style="font-size: 13px; max-width: 540px; margin: 0 auto 20px; line-height: 1.55; color: var(--text-muted);" data-i18n="polyscan.initial_desc">
          ${escapeHtml(t('polyscan.initial_desc', {}, 'Нажмите «Начать поиск», чтобы просканировать все моды и Merge-паки и найти самые тяжелые 3D-модели одежды, причесок и мебели, снижающие FPS в игре.'))}
        </div>
        <button type="button" class="btn-primary" id="btnHighPolyInitialStart" style="padding: 9px 22px; font-size: 13px; font-weight: 600; display: inline-flex; align-items: center; gap: 8px;">
          <span>▶</span> <span>${escapeHtml(t('polyscan.btn_start', {}, 'Начать поиск'))}</span>
        </button>
      </div>
    `;
    const btnInit = document.getElementById('btnHighPolyInitialStart');
    if (btnInit) {
      btnInit.addEventListener('click', startScan);
    }
  }

  function renderLoadingScreen() {
    if (!highPolyTableWrapper) return;
    if (highPolyPaginationBar) highPolyPaginationBar.style.display = 'none';
    highPolyTableWrapper.innerHTML = `
      <div style="padding: 64px 20px; text-align: center; max-width: 580px; margin: 0 auto; color: var(--text-dim);">
        <div style="position: relative; width: 64px; height: 64px; margin: 0 auto 18px; display: flex; align-items: center; justify-content: center;">
          <div style="position: absolute; inset: 0; border-radius: 50%; border: 3px solid rgba(56, 189, 248, 0.16); border-top-color: var(--accent-color, #38bdf8); animation: modCheckSpin 0.85s linear infinite;"></div>
          <span style="font-size: 28px;">📐</span>
        </div>
        <div style="font-size: 16px; font-weight: 700; color: var(--text-main); margin-bottom: 6px;">
          ${escapeHtml(t('polyscan.loading_results', {}, 'Загрузка списка 3D-мешей...'))}
        </div>
      </div>
    `;
  }

  function renderTable() {
    if (!highPolyTableWrapper) return;

    applyFiltersAndSort();

    const totalFiltered = filteredItems.length;
    if (totalFiltered === 0) {
      if (highPolyPaginationBar) highPolyPaginationBar.style.display = 'none';
      if (!hasPastScan && allItems.length === 0) {
        renderInitialScreen();
        return;
      }

      const emptyDesc = polyThreshold > 0
        ? t('polyscan.empty_threshold_desc', { threshold: formatNumber(polyThreshold) }, `Модов с количеством полигонов больше ${formatNumber(polyThreshold)} в выбранной категории не найдено. Попробуйте снизить порог полигонов.`)
        : t('polyscan.empty_desc', {}, 'По вашему запросу 3D-мешей не найдено.');

      highPolyTableWrapper.innerHTML = `
        <div style="padding: 48px 20px; text-align: center; color: var(--text-dim);">
          <div style="font-size: 34px; margin-bottom: 10px;">✨</div>
          <div style="font-size: 15px; font-weight: 600; color: var(--text-main); margin-bottom: 6px;">
            ${escapeHtml(t('polyscan.empty_title', {}, 'Высокополигональных мешей по заданному фильтру не найдено'))}
          </div>
          <div style="font-size: 12.5px; max-width: 520px; margin: 0 auto 16px; color: var(--text-muted); line-height: 1.5;">
            ${escapeHtml(emptyDesc)}
          </div>
          ${polyThreshold > 0 ? `
            <button type="button" class="btn-secondary" id="btnHighPolyResetThreshold" style="padding: 6px 14px; font-size: 12px;">
              ${escapeHtml(t('polyscan.btn_show_all_meshes', {}, 'Показать все меши (> 0 полигонов)'))}
            </button>
          ` : ''}
        </div>
      `;
      const btnReset = document.getElementById('btnHighPolyResetThreshold');
      if (btnReset) {
        btnReset.addEventListener('click', () => setThreshold(0, true));
      }
      return;
    }

    // Pagination calculation
    const isAll = (pageSize === 'all');
    const numericPageSize = isAll ? totalFiltered : Math.max(1, parseInt(pageSize, 10) || 50);
    const totalPages = isAll ? 1 : Math.max(1, Math.ceil(totalFiltered / numericPageSize));
    if (currentPage > totalPages) currentPage = totalPages;
    if (currentPage < 1) currentPage = 1;

    const startIdx = isAll ? 0 : (currentPage - 1) * numericPageSize;
    const endIdx = isAll ? totalFiltered : Math.min(totalFiltered, startIdx + numericPageSize);
    const pageItems = filteredItems.slice(startIdx, endIdx);
    currentPageItems = pageItems;

    const sortArrow = (col) => {
      if (sortCol !== col) return '<span class="sort-indicator">⇅</span>';
      return `<span class="sort-indicator active">${sortDir === 'asc' ? '▲' : '▼'}</span>`;
    };

    const allPageSelected = pageItems.length > 0 && pageItems.every(it => selectedKeys.has(getItemKey(it)));

    let rowsHtml = '';
    for (let i = 0; i < pageItems.length; i++) {
      const item = pageItems[i];
      const itemKey = getItemKey(item);
      const isSelected = selectedKeys.has(itemKey);
      const isMerged = Boolean(item.is_merged && item.submod_name);
      const sevInfo = getSeverityInfo(item);

      // Thumbnail URL
      let thumbUrl = `/api/package/thumbnail?path=${encodeURIComponent(item.file_path || '')}`;
      if (isMerged) {
        if (item.submod_index !== undefined && item.submod_index !== null) {
          thumbUrl += `&sub_index=${encodeURIComponent(item.submod_index)}`;
        }
        if (item.submod_name) {
          thumbUrl += `&sub_name=${encodeURIComponent(item.submod_name)}`;
        }
      } else if (item.instance_hex) {
        thumbUrl += `&instance=${encodeURIComponent(item.instance_hex)}`;
      }
      const fallbackIcon = item.category === 'object' ? '🛋️' : '👗';

      // Name cell: If Merge pack -> Merge pack name first, then specific submod name from merge pack
      let nameCellHtml = '';
      if (isMerged) {
        nameCellHtml = `
          <div class="high-poly-name-wrap is-merged-pack">
            <div class="high-poly-pack-line" title="${escapeHtml(item.file_path)}">
              <span class="mod-merge-badge" title="${escapeHtml(t('polyscan.merge_pack_badge_tip', {}, 'Архив Merge-пака'))}">📦 ${escapeHtml(t('polyscan.badge_merge_pack', {}, 'Merge-пак'))}</span>
              <span class="high-poly-pack-filename">${escapeHtml(item.file_name)}</span>
            </div>
            <div class="high-poly-submod-line" title="${escapeHtml(item.submod_name)}">
              <span class="submod-tree-arrow">↳</span>
              <span class="submod-icon">${fallbackIcon}</span>
              <span class="high-poly-submod-name">${escapeHtml(item.submod_name)}</span>
            </div>
            <div class="high-poly-filepath-line" title="${escapeHtml(item.file_path)}">${escapeHtml(item.file_path)}</div>
          </div>
        `;
      } else {
        nameCellHtml = `
          <div class="high-poly-name-wrap">
            <div class="high-poly-standalone-line" title="${escapeHtml(item.file_name)}">
              <span class="high-poly-mod-filename">${escapeHtml(item.file_name)}</span>
            </div>
            <div class="high-poly-filepath-line" title="${escapeHtml(item.file_path)}">${escapeHtml(item.file_path)}</div>
          </div>
        `;
      }

      // Category cell
      let categoryHtml = '';
      if (item.category === 'cas') {
        const subText = getCasSubtypeLabel(item.cas_subtype);
        categoryHtml = `
          <div class="high-poly-cat-cell">
            <span class="high-poly-cat-badge is-cas">👗 CAS</span>
            <span class="high-poly-subcat-lbl">${escapeHtml(subText)}</span>
          </div>
        `;
      } else {
        categoryHtml = `
          <div class="high-poly-cat-cell">
            <span class="high-poly-cat-badge is-object">🛋️ Build/Buy</span>
            <span class="high-poly-subcat-lbl">${escapeHtml(t('polyscan.cat_object_sub', { count: item.objd_count || 1 }, 'Объект'))}</span>
          </div>
        `;
      }

      // Size cell
      let sizeHtml = '';
      if (isMerged) {
        const subSz = item.submod_size_formatted || formatFileSize(item.submod_size);
        const packSz = item.file_size_formatted || formatFileSize(item.file_size);
        sizeHtml = `
          <div class="high-poly-size-cell">
            <div class="size-primary">${escapeHtml(subSz)}</div>
            <div class="size-secondary" title="${escapeHtml(t('polyscan.pack_total_size_tip', {}, 'Общий размер файла Merge-пака'))}">${escapeHtml(t('modcheck.size_pack_label', {}, 'пак'))}: ${escapeHtml(packSz)}</div>
          </div>
        `;
      } else {
        const fileSz = item.file_size_formatted || formatFileSize(item.file_size);
        sizeHtml = `
          <div class="high-poly-size-cell">
            <div class="size-primary">${escapeHtml(fileSz)}</div>
          </div>
        `;
      }

      // Polygon count cell with severity badge
      const polysFormatted = formatNumber(item.poly_count || 0);
      const vertsFormatted = formatNumber(item.vertex_count || 0);

      rowsHtml += `
        <tr class="household-cc-row save-cc-main-row high-poly-row ${isSelected ? 'is-selected' : ''}" data-item-key="${escapeHtml(itemKey)}" data-row-idx="${i}">
          <td style="width: 36px; text-align: center;">
            <input type="checkbox" class="high-poly-row-cb" data-item-key="${escapeHtml(itemKey)}" ${isSelected ? 'checked' : ''}>
          </td>
          <td class="household-col-thumb high-poly-thumb-cell" data-item-key="${escapeHtml(itemKey)}" title="${escapeHtml(isMerged ? t('polyscan.ctx_view_merge', {}, 'Просмотр Merge-пака') : t('polyscan.ctx_view_3d', {}, 'Просмотр в 3D'))}">
            <div class="save-cc-thumb-box" style="position: relative; background: rgba(15, 23, 42, 0.65); border: 1px solid rgba(255,255,255,0.08); display: flex; align-items: center; justify-content: center; cursor: pointer;">
              <img src="${escapeHtml(thumbUrl)}" alt="" loading="lazy" style="width: 100%; height: 100%; object-fit: cover; display: block;" onerror="this.style.display='none'; if(this.nextElementSibling) this.nextElementSibling.style.display='flex';">
              <span style="display: none; font-size: 24px; align-items: center; justify-content: center; width: 100%; height: 100%;">${fallbackIcon}</span>
            </div>
          </td>
          <td class="high-poly-col-name">
            ${nameCellHtml}
          </td>
          <td class="high-poly-col-cat" style="width: 150px;">
            ${categoryHtml}
          </td>
          <td class="high-poly-col-size" style="width: 120px; text-align: right;">
            ${sizeHtml}
          </td>
          <td class="high-poly-col-polys" style="width: 175px; text-align: right;" title="${escapeHtml(sevInfo.tooltip)}">
            <div class="high-poly-count-wrap">
              <span class="high-poly-num ${sevInfo.cls}">${polysFormatted}</span>
              <span class="poly-severity-badge ${sevInfo.cls}">${sevInfo.icon} ${escapeHtml(sevInfo.label)}</span>
            </div>
          </td>
          <td class="high-poly-col-verts" style="width: 115px; text-align: right;">
            <span class="high-poly-verts-num">${vertsFormatted}</span>
          </td>
        </tr>
      `;
    }

    highPolyTableWrapper.innerHTML = `
      <table class="save-cc-table mod-checker-table high-poly-table">
        <thead>
          <tr>
            <th style="width: 36px; text-align: center;">
              <input type="checkbox" id="highPolySelectAllCb" ${allPageSelected ? 'checked' : ''} title="${escapeHtml(t('modcheck.select_all', {}, 'Выбрать все на странице'))}">
            </th>
            <th class="high-poly-col-thumb" style="width: 66px; text-align: center;">🖼️</th>
            <th class="sortable-th ${sortCol === 'name' ? 'active-sort' : ''}" data-poly-sort="name">
              <span>${escapeHtml(t('polyscan.col_mod_name', {}, 'Мод / Merge-пак и подмод'))}</span> ${sortArrow('name')}
            </th>
            <th class="sortable-th ${sortCol === 'category' ? 'active-sort' : ''}" data-poly-sort="category" style="width: 150px;">
              <span>${escapeHtml(t('polyscan.col_category', {}, 'Категория'))}</span> ${sortArrow('category')}
            </th>
            <th class="sortable-th ${sortCol === 'size' ? 'active-sort' : ''}" data-poly-sort="size" style="width: 120px; text-align: right;">
              <span>${escapeHtml(t('polyscan.col_size', {}, 'Размер'))}</span> ${sortArrow('size')}
            </th>
            <th class="sortable-th ${sortCol === 'polys' ? 'active-sort' : ''}" data-poly-sort="polys" style="width: 175px; text-align: right;">
              <span>${escapeHtml(t('polyscan.col_polys', {}, 'Полигоны (LOD0)'))}</span> ${sortArrow('polys')}
            </th>
            <th class="sortable-th ${sortCol === 'verts' ? 'active-sort' : ''}" data-poly-sort="verts" style="width: 115px; text-align: right;">
              <span>${escapeHtml(t('polyscan.col_verts', {}, 'Вершины'))}</span> ${sortArrow('verts')}
            </th>
          </tr>
        </thead>
        <tbody>
          ${rowsHtml}
        </tbody>
      </table>
    `;

    bindTableEvents(pageItems);
    renderPagination(totalFiltered, startIdx, endIdx, totalPages);
  }

  function renderPagination(totalFiltered, startIdx, endIdx, totalPages) {
    if (!highPolyPaginationBar) return;
    if (totalFiltered <= 0) {
      highPolyPaginationBar.style.display = 'none';
      return;
    }
    highPolyPaginationBar.style.display = 'flex';

    if (highPolyPaginationInfo) {
      highPolyPaginationInfo.textContent = t(
        'modcheck.pagination_info',
        {
          from: formatNumber(startIdx + 1),
          to: formatNumber(endIdx),
          total: formatNumber(totalFiltered),
          start: formatNumber(startIdx + 1),
          end: formatNumber(endIdx)
        },
        `Показано ${formatNumber(startIdx + 1)}–${formatNumber(endIdx)} из ${formatNumber(totalFiltered)}`
      );
    }

    if (btnHighPolyPagePrev) btnHighPolyPagePrev.disabled = (currentPage <= 1);
    if (btnHighPolyPageNext) btnHighPolyPageNext.disabled = (currentPage >= totalPages);

    if (highPolyPageNumbers) {
      let pagesHtml = '';
      const maxButtons = 7;
      let startPage = Math.max(1, currentPage - 3);
      let endPage = Math.min(totalPages, startPage + maxButtons - 1);
      if (endPage - startPage + 1 < maxButtons) {
        startPage = Math.max(1, endPage - maxButtons + 1);
      }

      if (startPage > 1) {
        pagesHtml += `<button type="button" class="btn-page-num" data-page="1">1</button>`;
        if (startPage > 2) pagesHtml += `<span class="page-ellipsis">…</span>`;
      }
      for (let p = startPage; p <= endPage; p++) {
        pagesHtml += `<button type="button" class="btn-page-num ${p === currentPage ? 'active' : ''}" data-page="${p}">${p}</button>`;
      }
      if (endPage < totalPages) {
        if (endPage < totalPages - 1) pagesHtml += `<span class="page-ellipsis">…</span>`;
        pagesHtml += `<button type="button" class="btn-page-num" data-page="${totalPages}">${totalPages}</button>`;
      }
      highPolyPageNumbers.innerHTML = pagesHtml;

      highPolyPageNumbers.querySelectorAll('.btn-page-num').forEach(btn => {
        btn.addEventListener('click', () => {
          const p = parseInt(btn.dataset.page, 10);
          if (p && p !== currentPage) {
            currentPage = p;
            renderTable();
            if (highPolyTableWrapper) highPolyTableWrapper.scrollTop = 0;
          }
        });
      });
    }
  }

  function bindTableEvents(pageItems) {
    if (!highPolyTableWrapper) return;

    // Column sort
    highPolyTableWrapper.querySelectorAll('.sortable-th[data-poly-sort]').forEach(th => {
      th.addEventListener('click', () => {
        const col = th.dataset.polySort;
        if (sortCol === col) {
          sortDir = (sortDir === 'asc') ? 'desc' : 'asc';
        } else {
          sortCol = col;
          sortDir = (col === 'name' || col === 'category') ? 'asc' : 'desc';
        }
        renderTable();
      });
    });

    // Select all checkbox
    const selectAllCb = highPolyTableWrapper.querySelector('#highPolySelectAllCb');
    if (selectAllCb) {
      selectAllCb.addEventListener('change', () => {
        const checked = selectAllCb.checked;
        pageItems.forEach(it => {
          const k = getItemKey(it);
          if (checked) selectedKeys.add(k);
          else selectedKeys.delete(k);
        });
        highPolyTableWrapper.querySelectorAll('.high-poly-row-cb').forEach(cb => {
          cb.checked = checked;
          const tr = cb.closest('tr');
          if (tr) tr.classList.toggle('is-selected', checked);
        });
        updateBatchDeleteButton();
      });
    }

    // Individual row checkboxes
    highPolyTableWrapper.querySelectorAll('.high-poly-row-cb').forEach(cb => {
      cb.addEventListener('change', (e) => {
        e.stopPropagation();
        const k = cb.dataset.itemKey;
        if (cb.checked) selectedKeys.add(k);
        else selectedKeys.delete(k);
        const tr = cb.closest('tr');
        if (tr) tr.classList.toggle('is-selected', cb.checked);
        updateBatchDeleteButton();
      });
    });

    // Thumbnail click -> open 3D preview or Merge pack modal
    highPolyTableWrapper.querySelectorAll('.high-poly-thumb-cell').forEach(cell => {
      cell.addEventListener('click', (e) => {
        e.stopPropagation();
        const tr = cell.closest('tr');
        const rowIdx = tr ? parseInt(tr.dataset.rowIdx, 10) : NaN;
        const k = cell.dataset.itemKey || (tr ? tr.dataset.itemKey : '');
        const target = (!isNaN(rowIdx) && pageItems && pageItems[rowIdx]) ? pageItems[rowIdx] : findItemByKey(k);
        if (target) {
          openItemPreview(target);
        }
      });
    });

    // Row double-click -> open 3D preview or Merge pack modal; right-click -> context menu
    highPolyTableWrapper.querySelectorAll('.high-poly-row').forEach(row => {
      row.addEventListener('dblclick', (e) => {
        if (e.target.closest('input[type="checkbox"], button')) return;
        const rowIdx = parseInt(row.dataset.rowIdx, 10);
        const k = row.dataset.itemKey;
        const target = (!isNaN(rowIdx) && pageItems && pageItems[rowIdx]) ? pageItems[rowIdx] : findItemByKey(k);
        if (target) {
          openItemPreview(target);
        }
      });

      row.addEventListener('contextmenu', (e) => {
        if (e.target.closest('input[type="checkbox"]')) return;
        e.preventDefault();
        e.stopPropagation();
        const rowIdx = parseInt(row.dataset.rowIdx, 10);
        const k = row.dataset.itemKey;
        const target = (!isNaN(rowIdx) && pageItems && pageItems[rowIdx]) ? pageItems[rowIdx] : findItemByKey(k);
        if (target) {
          showHighPolyContextMenu(e, target, row);
        }
      });
    });

    // Global delegation on table wrapper ensuring right-click and dblclick are 100% resilient across re-renders
    if (highPolyTableWrapper && !highPolyTableWrapper._boundRowEvents) {
      highPolyTableWrapper._boundRowEvents = true;

      highPolyTableWrapper.addEventListener('contextmenu', (e) => {
        const row = e.target.closest('.high-poly-row');
        if (!row) return;
        if (e.target.closest('input[type="checkbox"]')) return;
        e.preventDefault();
        e.stopPropagation();
        const rowIdx = parseInt(row.dataset.rowIdx, 10);
        const k = row.dataset.itemKey;
        const target = (!isNaN(rowIdx) && currentPageItems && currentPageItems[rowIdx]) ? currentPageItems[rowIdx] : findItemByKey(k);
        if (target) {
          showHighPolyContextMenu(e, target, row);
        }
      });

      highPolyTableWrapper.addEventListener('dblclick', (e) => {
        const row = e.target.closest('.high-poly-row');
        if (!row) return;
        if (e.target.closest('input[type="checkbox"], button')) return;
        const rowIdx = parseInt(row.dataset.rowIdx, 10);
        const k = row.dataset.itemKey;
        const target = (!isNaN(rowIdx) && currentPageItems && currentPageItems[rowIdx]) ? currentPageItems[rowIdx] : findItemByKey(k);
        if (target) {
          openItemPreview(target);
        }
      });
    }
  }

  function findItemByKey(key) {
    if (!key) return null;
    let found = allItems.find(it => getItemKey(it) === key);
    if (!found && currentPageItems && currentPageItems.length > 0) {
      found = currentPageItems.find(it => getItemKey(it) === key);
    }
    return found || null;
  }

  function updateBatchDeleteButton() {
    if (!btnHighPolyBatchDelete) return;
    const cnt = selectedKeys.size;
    btnHighPolyBatchDelete.style.display = cnt > 0 ? 'inline-flex' : 'none';
    if (highPolyBatchDeleteBadge) {
      highPolyBatchDeleteBadge.textContent = `(${cnt})`;
    }
  }

  // =========================================================================
  // 3D Preview & Merge Pack Viewer Integration
  // =========================================================================

  function openItemPreview(item) {
    if (!item || !item.file_path) return;
    const isMerged = Boolean(item.is_merged || item.submod_name);

    const previewPayload = {
      relPath: item.file_path,
      isMerged: isMerged,
      subModName: item.submod_name || '',
      subModIndex: item.submod_index !== undefined ? item.submod_index : null,
      instanceHex: item.instance_hex || ''
    };

    if (typeof window.previewPackageMod === 'function') {
      window.previewPackageMod(previewPayload);
    } else if (typeof window.previewHouseholdMod === 'function') {
      window.previewHouseholdMod(previewPayload);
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

  // =========================================================================
  // Context Menu & Deletion (Standalone Mod & Merge Pack Submod)
  // =========================================================================

  function showHighPolyContextMenu(e, item, row) {
    if (!highPolyContextMenu) {
      highPolyContextMenu = document.getElementById('highPolyContextMenu');
    }
    if (highPolyContextMenu && highPolyContextMenu.parentElement !== document.body) {
      document.body.appendChild(highPolyContextMenu);
    }
    if (!item || !highPolyContextMenu) return;

    if (!ctxHighPolyHeader) ctxHighPolyHeader = document.getElementById('ctxHighPolyHeader');
    if (!ctxHighPolyView3D) ctxHighPolyView3D = document.getElementById('ctxHighPolyView3D');
    if (!ctxHighPolyView3DIcon) ctxHighPolyView3DIcon = document.getElementById('ctxHighPolyView3DIcon');
    if (!ctxHighPolyView3DText) ctxHighPolyView3DText = document.getElementById('ctxHighPolyView3DText');
    if (!ctxHighPolyOpenFolder) ctxHighPolyOpenFolder = document.getElementById('ctxHighPolyOpenFolder');
    if (!ctxHighPolyCopyPath) ctxHighPolyCopyPath = document.getElementById('ctxHighPolyCopyPath');
    if (!ctxHighPolyDividerDanger) ctxHighPolyDividerDanger = document.getElementById('ctxHighPolyDividerDanger');
    if (!ctxHighPolyDelete) ctxHighPolyDelete = document.getElementById('ctxHighPolyDelete');
    if (!ctxHighPolyDeleteText) ctxHighPolyDeleteText = document.getElementById('ctxHighPolyDeleteText');

    // Close other context menus if open
    const mcCtx = document.getElementById('modCheckContextMenu');
    if (mcCtx) mcCtx.style.display = 'none';
    const hhCtx = document.getElementById('householdCcContextMenu');
    if (hhCtx) hhCtx.style.display = 'none';
    const mergeCtx = document.getElementById('mergeContextMenu');
    if (mergeCtx) {
      mergeCtx.style.display = 'none';
      mergeCtx.setAttribute('hidden', '');
    }

    currentCtxItem = item;
    if (currentCtxRow) currentCtxRow.classList.remove('context-menu-active');
    currentCtxRow = row;
    if (currentCtxRow) currentCtxRow.classList.add('context-menu-active');

    const isMerged = Boolean(item.is_merged && item.submod_name);

    if (ctxHighPolyHeader) {
      ctxHighPolyHeader.textContent = isMerged
        ? `📦 ${item.submod_name}`
        : `📄 ${item.file_name || item.file_path.split(/[\\/]/).pop()}`;
      ctxHighPolyHeader.title = isMerged ? `${item.file_name} → ${item.submod_name}` : item.file_path;
      ctxHighPolyHeader.style.display = 'block';
    }

    if (ctxHighPolyView3DIcon) {
      ctxHighPolyView3DIcon.textContent = isMerged ? '📦' : '👗';
    }
    if (ctxHighPolyView3DText) {
      if (isMerged) {
        ctxHighPolyView3DText.setAttribute('data-i18n', 'polyscan.ctx_view_merge');
        ctxHighPolyView3DText.textContent = t('polyscan.ctx_view_merge', {}, 'Просмотр Merge-пака');
      } else {
        ctxHighPolyView3DText.setAttribute('data-i18n', 'polyscan.ctx_view_3d');
        ctxHighPolyView3DText.textContent = t('polyscan.ctx_view_3d', {}, 'Просмотр в 3D');
      }
    }

    if (ctxHighPolyDeleteText) {
      if (isMerged) {
        ctxHighPolyDeleteText.setAttribute('data-i18n', 'polyscan.ctx_delete_submod');
        ctxHighPolyDeleteText.textContent = t('polyscan.ctx_delete_submod', {}, 'Удалить подмод из Merge-пака');
      } else {
        ctxHighPolyDeleteText.setAttribute('data-i18n', 'polyscan.ctx_delete_mod');
        ctxHighPolyDeleteText.textContent = t('polyscan.ctx_delete_mod', {}, 'Удалить');
      }
    }

    highPolyContextMenu.style.display = 'block';
    highPolyContextMenu.style.setProperty('position', 'fixed', 'important');
    highPolyContextMenu.style.setProperty('z-index', '10000125', 'important');
    highPolyContextMenu.style.setProperty('pointer-events', 'auto', 'important');

    const menuW = highPolyContextMenu.offsetWidth || 240;
    const menuH = highPolyContextMenu.offsetHeight || 180;
    let posX = e.clientX;
    let posY = e.clientY;
    if (posX + menuW > window.innerWidth - 10) {
      posX = Math.max(10, window.innerWidth - menuW - 10);
    }
    if (posY + menuH > window.innerHeight - 10) {
      posY = Math.max(10, window.innerHeight - menuH - 10);
    }
    highPolyContextMenu.style.left = `${posX}px`;
    highPolyContextMenu.style.top = `${posY}px`;
  }

  function closeHighPolyContextMenu() {
    if (!highPolyContextMenu) {
      highPolyContextMenu = document.getElementById('highPolyContextMenu');
    }
    if (highPolyContextMenu) {
      highPolyContextMenu.style.display = 'none';
    }
    if (currentCtxRow) {
      currentCtxRow.classList.remove('context-menu-active');
      currentCtxRow = null;
    }
    currentCtxItem = null;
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
      if (submodIndex !== undefined && submodIndex !== null) {
        if (it.submod_index === submodIndex) {
          selectedKeys.delete(getItemKey(it));
          return false;
        }
        return true;
      }
      selectedKeys.delete(getItemKey(it));
      return false;
    });
    updateBatchDeleteButton();
  }

  function promptDeleteSingleItem(item) {
    if (!item || !item.file_path) return;
    const isMerged = Boolean(item.is_merged && item.submod_name);
    const subName = item.submod_name || item.name || '';
    const packFile = item.file_name || (item.file_path ? item.file_path.split(/[\\/]/).pop() : '');
    const sevInfo = getSeverityInfo(item);
    const polyBadgeText = `${formatNumber(item.poly_count || 0)} ${t('polyscan.threshold_unit', {}, 'полигонов')} (${sevInfo.label})`;

    const deleteItemObj = {
      key: getItemKey(item),
      file_path: item.file_path,
      file_name: packFile,
      is_merged: isMerged,
      submod_name: isMerged ? subName : null,
      submod_index: isMerged && item.submod_index !== undefined ? item.submod_index : null,
      problemCategories: [polyBadgeText],
      file_size: item.file_size || 0,
      file_size_formatted: item.file_size_formatted || '',
      submod_size: item.submod_size || 0,
      submod_size_formatted: item.submod_size_formatted || ''
    };

    const deleteOptions = isMerged ? {
      title: t('polyscan.delete_submod_modal_title', {}, 'Удаление подмода из Merge-пака'),
      heading: t('polyscan.delete_submod_modal_heading', { name: subName }, `Удалить подмод «${subName}»?`),
      warning: t('polyscan.delete_submod_modal_warning', { pack: packFile }, `⚠️ Выбранный подмод будет полностью вырезан из архива Merge-пака «${packFile}». Остальные моды в паке останутся нетронутыми.`),
      confirmBtnText: t('polyscan.delete_submod_btn_confirm', {}, 'Удалить подмод')
    } : {
      title: t('polyscan.delete_mod_modal_title', {}, 'Удаление мода'),
      heading: t('polyscan.delete_mod_modal_heading', { name: packFile }, `Удалить файл «${packFile}»?`),
      warning: t('polyscan.delete_mod_modal_warning', {}, '⚠️ Файл будет безвозвратно удален с диска (или перемещен в резервную копию, если включен бэкап).'),
      confirmBtnText: t('polyscan.delete_mod_btn_confirm', {}, 'Удалить мод')
    };

    if (typeof window.openModCheckDeleteConfirmModal === 'function') {
      window.openModCheckDeleteConfirmModal([deleteItemObj], async (confirmedItems, backupDir) => {
        if (!confirmedItems || confirmedItems.length === 0) return;
        const target = confirmedItems[0];
        try {
          if (typeof window.setModCheckDeleteModalLoadingState === 'function') {
            window.setModCheckDeleteModalLoadingState(true);
          }
          const payload = target.is_merged && target.submod_name
            ? {
                action: 'delete_submod',
                source: 'polyscan',
                file_path: target.file_path,
                submod_name: target.submod_name,
                submod_index: target.submod_index !== undefined ? target.submod_index : null,
                backup_dir: backupDir
              }
            : {
                action: 'delete_file',
                source: 'polyscan',
                file_path: target.file_path,
                backup_dir: backupDir
              };

          const res = await fetch('/api/mods/checker/action', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
          });
          const data = await res.json();
          if (data.success) {
            if (typeof window.clearTrayFrontendCaches === 'function') window.clearTrayFrontendCaches();
            removeDeletedFromLocalState(target.file_path, target.submod_name, target.submod_index);
            if (window.showToast) {
              if (data.backed_up && backupDir) {
                window.showToast(t('modcheck.backup_saved_toast', { count: 1, folder: backupDir }, `Удалено. Бэкап сохранен в: ${backupDir}`), 'success');
              } else if (target.is_merged && target.submod_name) {
                window.showToast(t('modcheck.submod_deleted_toast', {}, 'Подмод успешно удален из Merge-пака'), 'success');
              } else {
                window.showToast(t('modcheck.deleted_toast', {}, 'Мод успешно удален'), 'success');
              }
            }
            if (typeof window.closeModCheckDeleteConfirmModal === 'function') {
              window.closeModCheckDeleteConfirmModal(true);
            }
            await loadResults();
          } else if (window.showToast) {
            window.showToast(data.error || t('modcheck.delete_failed', {}, 'Ошибка удаления'), 'error');
          }
        } catch (err) {
          console.error('[PolyScan] Error deleting item:', err);
          if (window.showToast) window.showToast(String(err.message || err), 'error');
        } finally {
          if (typeof window.setModCheckDeleteModalLoadingState === 'function') {
            window.setModCheckDeleteModalLoadingState(false);
          }
        }
      }, deleteOptions);
    }
  }

  function executeBatchDelete() {
    if (selectedKeys.size === 0) return;
    const itemsToDelete = [];
    selectedKeys.forEach(k => {
      const it = findItemByKey(k);
      if (!it) return;
      const isMerged = Boolean(it.is_merged && it.submod_name);
      const sevInfo = getSeverityInfo(it);
      itemsToDelete.push({
        key: getItemKey(it),
        file_path: it.file_path,
        file_name: it.file_name || it.file_path.split(/[\\/]/).pop(),
        is_merged: isMerged,
        submod_name: isMerged ? it.submod_name : null,
        submod_index: isMerged && it.submod_index !== undefined ? it.submod_index : null,
        problemCategories: [`${formatNumber(it.poly_count || 0)} 🔺 (${sevInfo.label})`],
        file_size: it.file_size || 0,
        file_size_formatted: it.file_size_formatted || '',
        submod_size: it.submod_size || 0,
        submod_size_formatted: it.submod_size_formatted || ''
      });
    });

    if (itemsToDelete.length === 0) return;

    if (typeof window.openModCheckDeleteConfirmModal === 'function') {
      window.openModCheckDeleteConfirmModal(itemsToDelete, async (confirmedItems, backupDir) => {
        if (!confirmedItems || confirmedItems.length === 0) return;
        const payload = confirmedItems.map(i => ({
          file_path: i.file_path,
          is_merged: i.is_merged,
          submod_name: i.submod_name,
          submod_index: i.submod_index !== undefined ? i.submod_index : null
        }));
        try {
          if (typeof window.setModCheckDeleteModalLoadingState === 'function') {
            window.setModCheckDeleteModalLoadingState(true);
          }
          const res = await fetch('/api/mods/checker/action', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ action: 'batch_delete', source: 'polyscan', items: payload, backup_dir: backupDir })
          });
          const data = await res.json();
          if (data.success) {
            if (typeof window.clearTrayFrontendCaches === 'function') window.clearTrayFrontendCaches();
            confirmedItems.forEach(i => {
              removeDeletedFromLocalState(i.file_path, i.submod_name, i.submod_index);
            });
            const delCount = data.deleted_count != null ? data.deleted_count : confirmedItems.length;
            if (window.showToast) {
              if (data.backed_up_count > 0 && data.backup_dir) {
                window.showToast(t('modcheck.backup_saved_toast', { count: delCount, folder: data.backup_dir }, `Удалено: ${delCount}. Бэкап сохранен в: ${data.backup_dir}`), 'success');
              } else {
                window.showToast(t('modcheck.batch_deleted_toast', { count: delCount }, `Удалено модов: ${delCount}`), 'success');
              }
            }
            if (typeof window.closeModCheckDeleteConfirmModal === 'function') {
              window.closeModCheckDeleteConfirmModal(true);
            }
            await loadResults();
          } else if (window.showToast) {
            window.showToast(data.error || t('modcheck.delete_failed', {}, 'Ошибка пакетного удаления'), 'error');
          }
        } catch (err) {
          console.error('[PolyScan] Batch delete error:', err);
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
  // Event Listeners Initialization
  // =========================================================================

  function initEvents() {
    const menuItemHighPolyScan = document.getElementById('menuItemHighPolyScan');
    if (menuItemHighPolyScan && !menuItemHighPolyScan.getAttribute('onclick')) {
      menuItemHighPolyScan.addEventListener('click', (e) => {
        e.stopPropagation();
        openHighPolyModal();
      });
    }

    if (btnCloseHighPolyModal) {
      btnCloseHighPolyModal.addEventListener('click', closeHighPolyModal);
    }

    if (btnHighPolyMaximize) {
      btnHighPolyMaximize.addEventListener('click', () => {
        const isMax = highPolyModal && highPolyModal.classList.contains('is-maximized');
        setHighPolyMaximized(!isMax);
      });
    }

    if (btnHighPolyToggleGuide) {
      btnHighPolyToggleGuide.addEventListener('click', toggleGuidePanel);
    }

    if (btnHighPolyStart) {
      btnHighPolyStart.addEventListener('click', startScan);
    }

    if (btnHighPolyCancel) {
      btnHighPolyCancel.addEventListener('click', cancelScan);
    }

    if (btnHighPolyBatchDelete) {
      btnHighPolyBatchDelete.addEventListener('click', executeBatchDelete);
    }

    // Category tabs ('all', 'cas', 'object')
    document.querySelectorAll('#highPolyCategoryTabs .high-poly-cat-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        setCategory(btn.dataset.cat || 'all', true);
      });
    });

    // Preset polygon threshold chips
    if (highPolyPresetChips) {
      highPolyPresetChips.querySelectorAll('.high-poly-preset-chip').forEach(chip => {
        chip.addEventListener('click', () => {
          const val = parseInt(chip.dataset.threshold, 10) || 0;
          setThreshold(val, true);
        });
      });
    }

    // Custom polygon threshold input
    if (highPolyThresholdInput) {
      highPolyThresholdInput.addEventListener('input', () => {
        const val = Math.max(0, parseInt(highPolyThresholdInput.value, 10) || 0);
        setThreshold(val, true);
      });
    }

    // Guide tier chips click -> filter by category + threshold
    document.querySelectorAll('#highPolyGuidePanel .guide-tier-chip').forEach(chip => {
      chip.addEventListener('click', () => {
        const targetCat = chip.dataset.setCat || 'all';
        const targetThresh = parseInt(chip.dataset.setThreshold, 10) || 0;
        setCategory(targetCat, false);
        setThreshold(targetThresh, true);
      });
    });

    // Hero stat cards click -> filter by severity or preset threshold
    document.querySelectorAll('#highPolyModal .mod-checker-stat-card').forEach(card => {
      card.addEventListener('click', () => {
        const sev = card.dataset.polySev || '';
        const preset = parseInt(card.dataset.polyPreset, 10) || 0;
        if (sev) {
          const isAlreadyActive = (activeSeverityFilter === sev);
          document.querySelectorAll('#highPolyModal .mod-checker-stat-card').forEach(c => c.classList.remove('active'));
          if (isAlreadyActive) {
            activeSeverityFilter = '';
            setThreshold(0, true);
          } else {
            setThreshold(0, false);
            activeSeverityFilter = sev;
            card.classList.add('active');
            renderTable();
          }
        } else {
          const isAlreadyActive = (polyThreshold === preset && !activeSeverityFilter);
          if (isAlreadyActive && preset > 0) {
            setThreshold(0, true);
          } else {
            setThreshold(preset, true);
            if (preset > 0) {
              card.classList.add('active');
            }
          }
        }
      });
    });

    // Search input
    if (highPolySearchInput) {
      highPolySearchInput.addEventListener('input', () => {
        searchQuery = highPolySearchInput.value || '';
        currentPage = 1;
        renderTable();
      });
    }

    // Pagination buttons
    if (btnHighPolyPagePrev) {
      btnHighPolyPagePrev.addEventListener('click', () => {
        if (currentPage > 1) {
          currentPage--;
          renderTable();
          if (highPolyTableWrapper) highPolyTableWrapper.scrollTop = 0;
        }
      });
    }

    if (btnHighPolyPageNext) {
      btnHighPolyPageNext.addEventListener('click', () => {
        currentPage++;
        renderTable();
        if (highPolyTableWrapper) highPolyTableWrapper.scrollTop = 0;
      });
    }

    if (highPolyPageSizeSelect) {
      highPolyPageSizeSelect.addEventListener('change', () => {
        pageSize = highPolyPageSizeSelect.value;
        currentPage = 1;
        renderTable();
        if (highPolyTableWrapper) highPolyTableWrapper.scrollTop = 0;
      });
    }

    // Context menu actions
    if (ctxHighPolyView3D) {
      ctxHighPolyView3D.addEventListener('click', () => {
        const target = currentCtxItem;
        closeHighPolyContextMenu();
        if (target) {
          openItemPreview(target);
        }
      });
    }

    if (ctxHighPolyOpenFolder) {
      ctxHighPolyOpenFolder.addEventListener('click', () => {
        const target = currentCtxItem;
        closeHighPolyContextMenu();
        if (target && target.file_path) {
          fetch(`/api/open_folder?path=${encodeURIComponent(target.file_path)}`).catch(() => {});
        }
      });
    }

    if (ctxHighPolyCopyPath) {
      ctxHighPolyCopyPath.addEventListener('click', async () => {
        const target = currentCtxItem;
        closeHighPolyContextMenu();
        if (target && target.file_path) {
          try {
            await navigator.clipboard.writeText(target.file_path);
            if (window.showToast) {
              window.showToast(t('modcheck.path_copied_toast', {}, 'Путь к файлу скопирован в буфер'), 'info');
            }
          } catch (err) {
            console.error('[PolyScan] Copy path failed:', err);
          }
        }
      });
    }

    if (ctxHighPolyDelete) {
      ctxHighPolyDelete.addEventListener('click', () => {
        const target = currentCtxItem;
        closeHighPolyContextMenu();
        if (target) {
          promptDeleteSingleItem(target);
        }
      });
    }

    // Dismiss context menu on outside click / right-click / scroll / resize
    document.addEventListener('click', (e) => {
      if (highPolyContextMenu && highPolyContextMenu.style.display !== 'none') {
        if (!highPolyContextMenu.contains(e.target)) {
          closeHighPolyContextMenu();
        }
      }
    });

    document.addEventListener('contextmenu', (e) => {
      if (highPolyContextMenu && highPolyContextMenu.style.display !== 'none') {
        if (!highPolyContextMenu.contains(e.target) && !e.target.closest('.high-poly-row')) {
          closeHighPolyContextMenu();
        }
      }
    });

    if (highPolyTableWrapper) {
      highPolyTableWrapper.addEventListener('scroll', closeHighPolyContextMenu, { passive: true });
    }
    window.addEventListener('resize', closeHighPolyContextMenu, { passive: true });

    // Re-render on language change
    window.addEventListener('zs:language-changed', () => {
      if (hasPastScan && (lastScanTimestamp > 0 || lastScanFormatted)) {
        updateLastScanTime(lastScanFormatted, lastScanTimestamp, lastScanDuration);
        updateHeaderSummary(lastTotalFiles, lastMergedPkgs, lastMergedSubmods);
      }
      if (highPolyModal && highPolyModal.style.display !== 'none') {
        renderTable();
      }
    });

    // Escape key closes context menu or modal
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        const pkgModal = document.getElementById('package3DPreviewModal');
        if (pkgModal && pkgModal.style.display !== 'none') return;
        const isMergeOpen = (typeof window.isMergeModalVisible === 'function')
          ? window.isMergeModalVisible()
          : Boolean(document.getElementById('mergeModal') && document.getElementById('mergeModal').style.display && document.getElementById('mergeModal').style.display !== 'none');
        if (isMergeOpen) return;
        const delModal = document.getElementById('modCheckDeleteConfirmModal');
        if (delModal && delModal.style.display !== 'none') return;

        if (highPolyContextMenu && highPolyContextMenu.style.display !== 'none') {
          closeHighPolyContextMenu();
          e.stopPropagation();
          return;
        }
        if (highPolyModal && highPolyModal.style.display !== 'none') {
          closeHighPolyModal();
          e.stopPropagation();
        }
      }
    });
  }

  function resetHighPolyCachedState() {
    if (pollInterval) {
      clearInterval(pollInterval);
      pollInterval = null;
    }
    hasPastScan = false;
    hasLoadedResults = false;
    isLoadingResults = false;
    allItems = [];
    filteredItems = [];
    selectedKeys.clear();
    lastScanTimestamp = 0;
    lastScanFormatted = '';
    lastScanDuration = 0;
    lastTotalFiles = 0;
    lastMergedPkgs = 0;
    lastMergedSubmods = 0;
    lastStats = {};
    try { localStorage.removeItem(STORAGE_KEY_LAST_SCAN); } catch (e) {}
    updateHeroStats({});
    if (highPolyHeaderSummary) highPolyHeaderSummary.innerHTML = '';
    if (highPolyLastScanTime) highPolyLastScanTime.style.display = 'none';
    renderInitialScreen();
  }

  function removeHighPolyDeletedItem(filePath, submodName, submodIndex) {
    removeDeletedFromLocalState(filePath, submodName, submodIndex);
    if (highPolyModal && highPolyModal.style.display && highPolyModal.style.display !== 'none') {
      renderTable();
    }
  }

  // Expose Public API
  window.openHighPolyModal = openHighPolyModal;
  window.closeHighPolyModal = closeHighPolyModal;
  window.resetHighPolyCachedState = resetHighPolyCachedState;
  window.removeHighPolyDeletedItem = removeHighPolyDeletedItem;

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => {
      initDOMElements();
      initEvents();
    });
  } else {
    initDOMElements();
    initEvents();
  }
})();


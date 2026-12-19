// =========================================================================
// The Sims 4 Saves Viewer & Manager (Modularized from app.js)
// =========================================================================
(function () {
  'use strict';

  // ==========================================
  // --- The Sims 4 Saves Viewer & Manager ---
  // ==========================================
  let currentSaveSlotBase = null;
  let currentSaveData = null;
  let currentSaveActiveTab = 'overview';
  let pendingSaveConfirmAction = null;
  let isSavesDomInitialized = false;

  const escapeHtml = (str) => {
    if (typeof window.escapeHtml === 'function') return window.escapeHtml(str);
    if (str == null) return '';
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#039;');
  };

  function formatDuplicateReason(reason, item) {
    if (typeof window.formatDuplicateReason === 'function') {
      return window.formatDuplicateReason(reason, item);
    }
    const activeLang = (window.i18n && window.i18n.currentLang) ? window.i18n.currentLang : 'ru';
    const isRu = (activeLang === 'ru');
    if (!reason && !item) {
      return window.t ? window.t('household.duplicate_hint', {}, isRu ? 'Найден дубликат мода по ID' : 'Mod duplicate found by ID') : (isRu ? 'Найден дубликат мода по ID' : 'Mod duplicate found by ID');
    }
    const r = (reason || '').trim();
    if (isRu) {
      if (r) return r;
      return window.t ? window.t('household.duplicate_hint', {}, 'Найден дубликат мода по ID') : 'Найден дубликат мода по ID';
    }
    if (/^Содержит дубликат с/i.test(r)) {
      const fn = r.replace(/^Содержит дубликат с[:\s]*/i, '').trim();
      return window.t ? window.t('saves.dup_contains_dup', { file: fn }, `Contains duplicate with ${fn}`) : `Contains duplicate with ${fn}`;
    }
    if (/^Включен в merge-пак/i.test(r)) {
      const fn = r.replace(/^Включен в merge-пак[:\s]*/i, '').trim();
      return window.t ? window.t('saves.dup_merged_in', { file: fn }, `Included in merge pack: ${fn}`) : `Included in merge pack: ${fn}`;
    }
    if (/^Дубликат CAS Part с/i.test(r)) {
      const fn = r.replace(/^Дубликат CAS Part с[:\s]*/i, '').trim();
      return window.t ? window.t('saves.dup_part_with', { file: fn }, `Duplicate CAS Part with ${fn}`) : `Duplicate CAS Part with ${fn}`;
    }
    if (/^Дубликат Build\/Buy с/i.test(r)) {
      const fn = r.replace(/^Дубликат Build\/Buy с[:\s]*/i, '').trim();
      return window.t ? window.t('saves.dup_bb_with', { file: fn }, `Duplicate Build/Buy with ${fn}`) : `Duplicate Build/Buy with ${fn}`;
    }
    if (/^Копия файла в папке/i.test(r)) {
      const folder = r.replace(/^Копия файла в папке[:\s]*/i, '').trim();
      return window.t ? window.t('saves.dup_copy_in_folder', { folder: folder }, `File copy in folder: ${folder}`) : `File copy in folder: ${folder}`;
    }
    if (item && item.duplicateFile) {
      const partnerName = (item.duplicateFile || '').split(/[\\/]/).pop();
      if (item.isMerged) {
        return window.t ? window.t('saves.dup_contains_dup', { file: partnerName }, `Contains duplicate with ${partnerName}`) : `Contains duplicate with ${partnerName}`;
      }
      if (item.duplicateIsMerged) {
        return window.t ? window.t('saves.dup_merged_in', { file: partnerName }, `Included in merge pack: ${partnerName}`) : `Included in merge pack: ${partnerName}`;
      }
      return window.t ? window.t('saves.dup_part_with', { file: partnerName }, `Duplicate with ${partnerName}`) : `Duplicate with ${partnerName}`;
    }
    if (r) return r;
    return window.t ? window.t('household.duplicate_hint', {}, 'Mod duplicate found by ID') : 'Mod duplicate found by ID';
  }

  function triggerReloadSavesFolder() {
    if (typeof window.setSavesFolderCache === 'function') {
      window.setSavesFolderCache(null);
    } else if (typeof window.savesFolderCache !== 'undefined') {
      window.savesFolderCache = null;
    }
    const curRel = (typeof window.getCurrentRelPath === 'function') ? window.getCurrentRelPath() : (typeof currentRelPath !== 'undefined' ? currentRelPath : '');
    if (curRel === '__saves__' && typeof window.loadFolder === 'function') {
      window.loadFolder('__saves__', null, true);
    }
    if (typeof window.loadDirectoryTree === 'function') {
      window.loadDirectoryTree(true);
    }
  }

  let saveModal = null;
  let saveModalTitle = null;
  let saveModalSubtitle = null;
  let btnSaveModalBackup = null;
  let btnSaveModalOpenFolder = null;
  let btnSaveModalDelete = null;
  let btnSaveModalRefresh = null;
  let btnSaveModalMaximize = null;
  let btnCloseSaveModal = null;
  let saveModalLoading = null;

  let btnSaveTabOverview = null;
  let btnSaveTabCc = null;
  let btnSaveTabHouseholds = null;
  let btnSaveTabGenealogy = null;
  let btnSaveTabVersions = null;
  let btnSaveTabWorlds = null;
  let btnSaveTabTextures = null;

  let saveCcCountBadge = null;
  let saveHouseholdsCountBadge = null;
  let saveGenealogyCountBadge = null;
  let saveVersionsCountBadge = null;
  let saveWorldsCountBadge = null;
  let saveTexturesCountBadge = null;

  let savePaneOverview = null;
  let savePaneCc = null;
  let savePaneHouseholds = null;
  let savePaneGenealogy = null;
  let savePaneVersions = null;
  let savePaneWorlds = null;
  let savePaneTextures = null;

  let saveCcSearchInput = null;
  let saveCcTypeFilter = null;
  let saveCcStatusFilter = null;
  let saveCcTotalStat = null;
  let saveCcTableWrapper = null;

  let saveHouseholdsSearchInput = null;
  let saveHouseholdFilterSelect = null;
  let saveHouseholdSortSelect = null;
  let saveHouseholdsTotalStat = null;
  let saveHouseholdsGrid = null;

  let saveVersionsList = null;
  let saveWorldsGrid = null;
  let saveWorldsSearchInput = null;
  let saveWorldsTypeFilter = null;
  let saveWorldsSortSelect = null;
  let saveWorldsTotalStat = null;

  let saveTexturesSearchInput = null;
  let saveTexturesFilterSelect = null;
  let saveTexturesTotalStat = null;
  let saveTexturesGrid = null;
  let saveTexturesModeToggle = null;
  let btnSaveTexturesModeView = null;
  let btnSaveTexturesModeEdit = null;
  let saveTexturesBatchActions = null;
  let btnSaveTexturesSelectAll = null;
  let btnSaveTexturesDeselectAll = null;
  let btnSaveTexturesDeleteSelected = null;
  let saveTexturesSelectedCount = null;

  // Save Card Context Menu elements
  let saveContextMenu = null;
  let ctxSaveOpenLocation = null;
  let ctxSaveExport = null;
  let ctxSaveDelete = null;

  let currentSaveContext = null;
  let currentSaveTextures = [];
  let saveTexturesSearchQuery = '';
  let saveTexturesTypeFilter = 'all';
  let saveTexturesEditMode = false;
  const saveTexturesSelectedKeys = new Set();
  let activeSaveCcFilterStatus = 'all';
  let activeSaveCcTypeFilter = 'all';

  // Confirmation modal elements
  let saveActionConfirmModal = null;
  let saveConfirmIcon = null;
  let saveConfirmTitle = null;
  let saveConfirmHeading = null;
  let saveConfirmText = null;
  let btnCloseSaveConfirmModal = null;
  let btnCancelSaveConfirm = null;
  let btnExecuteSaveConfirm = null;

  let currentSavePath = null;
  const saveDetailsSessionCache = new Map();
  const saveTexturesSessionCache = new Map();

  function applySaveDetailsToUI(data, slotBase, savePath) {
    currentSaveData = data;

    // Update header
    const title = data.saveTitle || data.slotName || slotBase;
    if (saveModalTitle) {
      saveModalTitle.textContent = title;
      saveModalTitle.onclick = () => {
        navigator.clipboard.writeText(title).then(() => {
          window.showToast(window.t ? window.t('app.copied', {}, 'Скопировано!') : 'Скопировано!', 'info');
        }).catch(() => { });
      };
    }
    if (saveModalSubtitle) {
      const verCount = data.versions ? data.versions.length : 1;
      saveModalSubtitle.textContent = `Slot ${data.slotId || slotBase.replace('Slot_', '')} • ${data.mtimeFormatted || ''} • ${data.fileSizeFormatted || ''} • ${window.formatSaveVersionsCount ? window.formatSaveVersionsCount(verCount) : `${verCount} версий`}`;
    }

    if (saveCcCountBadge) {
      const ccCount = data.usedCcCount || (Array.isArray(data.usedCc) ? data.usedCc.length : 0);
      let dupCount = data.duplicatesCount;
      if (typeof dupCount !== 'number' && Array.isArray(data.usedCc)) {
        dupCount = data.usedCc.filter(item => item && item.isDuplicate).length;
      }
      dupCount = dupCount || 0;
      saveCcCountBadge.textContent = `${ccCount} (${dupCount})`;
      const badgeTitle = window.t
        ? window.t('saves.cc_badge_title', { mods: ccCount, duplicates: dupCount })
        : `${ccCount} модов, ${dupCount} дубликатов`;
      saveCcCountBadge.title = badgeTitle;
    }
    if (saveHouseholdsCountBadge) saveHouseholdsCountBadge.textContent = data.householdsCount || 0;
    if (saveGenealogyCountBadge) saveGenealogyCountBadge.textContent = data.householdsCount || 0;
    if (saveVersionsCountBadge) saveVersionsCountBadge.textContent = data.versions ? data.versions.length : 0;
    if (saveWorldsCountBadge) {
      const worldsCount = data.worldsCount || 0;
      let nonEmptyLotsCount = data.nonEmptyLotsCount;
      if (typeof nonEmptyLotsCount !== 'number' && Array.isArray(data.worlds)) {
        nonEmptyLotsCount = data.worlds.reduce((total, w) => {
          if (!w || !Array.isArray(w.lots)) return total;
          return total + w.lots.filter(l => l && (l.isOccupied || l.hasThumb || (l.beds > 0) || (l.baths > 0))).length;
        }, 0);
      }
      nonEmptyLotsCount = nonEmptyLotsCount || 0;
      saveWorldsCountBadge.textContent = `${worldsCount} (${nonEmptyLotsCount})`;
      const badgeTitle = window.t
        ? window.t('saves.worlds_badge_title', { worlds: worldsCount, lots: nonEmptyLotsCount })
        : `${worldsCount} городов, ${nonEmptyLotsCount} застроенных участков`;
      saveWorldsCountBadge.title = badgeTitle;
    }

    // Render panes
    renderSaveOverview(data);
    renderSaveCc(data);
    renderSaveHouseholds(data);
    renderSaveVersions(data);
    renderSaveWorlds(data);
    if (window.SaveGenealogy && typeof window.SaveGenealogy.setSaveData === 'function') {
      window.SaveGenealogy.setSaveData(data, slotBase, savePath);
    }
  }

  // Save loading progress tracking
  let saveLoadProgressPollTimer = null;
  let saveLoadProgressCurrentPercent = 5;

  function stopSaveProgressPolling() {
    if (saveLoadProgressPollTimer) {
      clearInterval(saveLoadProgressPollTimer);
      saveLoadProgressPollTimer = null;
    }
  }

  function formatSaveStage(pData) {
    if (!pData) return '';
    const isRu = (window.i18n && window.i18n.currentLang === 'ru') || (!window.i18n && (navigator.language || '').toLowerCase().startsWith('ru'));
    if (!isRu && pData.stage) {
      const key = `saves.stage_${pData.stage}`;
      if (window.t && window.i18n && typeof window.i18n.has === 'function' && window.i18n.has(key)) {
        return window.t(key);
      }
    }
    return pData.detail || (window.t ? window.t('saves.loading') : 'Загрузка данных сохранения...');
  }

  function updateSaveLoadingProgressUI(percent, stageText) {
    const bar = document.getElementById('saveLoadingBarFill');
    const pct = document.getElementById('saveLoadingPercentText');
    const stg = document.getElementById('saveLoadingStageText');
    const sub = document.getElementById('saveModalSubLoadingText');

    const cleanPct = Math.max(0, Math.min(100, Math.round(percent)));
    if (bar) bar.style.width = `${cleanPct}%`;
    if (pct) pct.textContent = `${cleanPct}%`;
    if (stageText) {
      if (stg) stg.textContent = stageText;
      if (sub) sub.textContent = stageText;
    }
  }

  function startSaveProgressPolling(slotBase, savePath) {
    stopSaveProgressPolling();
    saveLoadProgressCurrentPercent = 5;
    const initText = window.t ? window.t('saves.loading_init') : 'Чтение файла сохранения...';
    updateSaveLoadingProgressUI(5, initText);

    let isPolling = false;
    let pollCount = 0;

    saveLoadProgressPollTimer = setInterval(() => {
      pollCount++;
      // Optimistic smooth progression so user feels active responsiveness
      if (saveLoadProgressCurrentPercent < 90 && pollCount % 3 === 0) {
        saveLoadProgressCurrentPercent = Math.min(90, saveLoadProgressCurrentPercent + 1);
        updateSaveLoadingProgressUI(saveLoadProgressCurrentPercent);
      }

      if (isPolling) return;
      isPolling = true;

      const url = `/api/saves/progress?slot_base=${encodeURIComponent(slotBase || '')}${savePath ? `&path=${encodeURIComponent(savePath)}` : ''}`;
      fetch(url)
        .then(res => res.ok ? res.json() : null)
        .then(data => {
          isPolling = false;
          if (!data || currentSaveSlotBase !== slotBase) return;
          const srvPercent = typeof data.percent === 'number' ? data.percent : 0;
          if (srvPercent > saveLoadProgressCurrentPercent) {
            saveLoadProgressCurrentPercent = srvPercent;
          }
          const stageMsg = formatSaveStage(data);
          updateSaveLoadingProgressUI(saveLoadProgressCurrentPercent, stageMsg);
        })
        .catch(() => {
          isPolling = false;
        });
    }, 200);
  }

  async function openSaveDetailsModal(slotBase, savePath = null, force = false) {
    if (!isSavesDomInitialized) initSavesManagerDOM();
    if (!saveModal) return;
    currentSaveSlotBase = slotBase;
    currentSavePath = savePath;
    saveModal.style.display = 'flex';
    const isMaxSaved = localStorage.getItem('zs_save_modal_maximized') === 'true';
    setSaveModalMaximized(isMaxSaved);

    // Reset tabs to overview & filters
    switchSaveTab('overview');
    activeSaveCcFilterStatus = 'all';
    activeSaveCcTypeFilter = 'all';
    if (saveCcStatusFilter) saveCcStatusFilter.value = 'all';
    if (saveCcTypeFilter) saveCcTypeFilter.value = 'all';
    currentSaveTextures = [];
    if (saveTexturesCountBadge) saveTexturesCountBadge.textContent = '0';

    const cacheKey = `${slotBase}_${savePath || ''}`;
    if (!force && saveDetailsSessionCache.has(cacheKey)) {
      stopSaveProgressPolling();
      if (saveModalLoading) saveModalLoading.style.display = 'none';
      const cachedData = saveDetailsSessionCache.get(cacheKey);
      applySaveDetailsToUI(cachedData, slotBase, savePath);
      loadSaveCustomTextures(slotBase, savePath, false);
      return;
    }

    if (saveModalLoading) saveModalLoading.style.display = 'flex';
    const saveInitText = window.t ? window.t('saves.loading_init') : 'Чтение файла сохранения...';
    if (saveModalTitle) saveModalTitle.textContent = slotBase;
    if (saveModalSubtitle) {
      saveModalSubtitle.innerHTML = `<span style="display: inline-flex; align-items: center; gap: 6px;"><span class="household-loading-spinner" style="width: 11px; height: 11px; border-width: 2px;"></span><span id="saveModalSubLoadingText">${saveInitText}</span></span>`;
    }
    startSaveProgressPolling(slotBase, savePath);

    try {
      const url = `/api/saves/details?slot_base=${encodeURIComponent(slotBase)}${savePath ? `&path=${encodeURIComponent(savePath)}` : ''}${force ? '&force=1' : ''}`;
      const res = await fetch(url);
      if (!res.ok) {
        throw new Error(`HTTP ${res.status}`);
      }
      const data = await res.json();
      stopSaveProgressPolling();
      updateSaveLoadingProgressUI(100, window.t ? window.t('saves.loading_done') : 'Готово!');
      saveDetailsSessionCache.set(cacheKey, data);
      applySaveDetailsToUI(data, slotBase, savePath);

      // Fetch custom textures metadata in background
      loadSaveCustomTextures(slotBase, savePath, force);
    } catch (err) {
      stopSaveProgressPolling();
      console.error('Error loading save details:', err);
      if (saveModalSubtitle) saveModalSubtitle.textContent = 'Ошибка загрузки данных';
      if (savePaneOverview) savePaneOverview.innerHTML = `<div style="padding: 40px; text-align: center; color: #ef4444;">Ошибка: ${escapeHtml(err.message)}</div>`;
    } finally {
      if (saveModalLoading) saveModalLoading.style.display = 'none';
    }
  }

  function closeSaveModal() {
    stopSaveProgressPolling();
    if (saveModal) saveModal.style.display = 'none';
    currentSaveSlotBase = null;
    currentSaveData = null;
    window.refreshSaveCcTable = null;
    setSaveTexturesEditMode(false);
    if (window.SaveGenealogy && typeof window.SaveGenealogy.reset === 'function') {
      window.SaveGenealogy.reset();
    }
  }

  function setSaveModalMaximized(maximized) {
    if (!saveModal) return;
    const isMax = Boolean(maximized);
    saveModal.classList.toggle('is-maximized', isMax);
    localStorage.setItem('zs_save_modal_maximized', String(isMax));
    if (btnSaveModalMaximize) {
      btnSaveModalMaximize.title = isMax ? (window.t ? window.t('household.btn_restore') : 'Восстановить') : (window.t ? window.t('household.btn_maximize') : 'Развернуть');
    }
  }

  function switchSaveTab(tabName) {
    currentSaveActiveTab = tabName;
    const navButtons = [
      { name: 'overview', btn: btnSaveTabOverview, pane: savePaneOverview },
      { name: 'cc', btn: btnSaveTabCc, pane: savePaneCc },
      { name: 'households', btn: btnSaveTabHouseholds, pane: savePaneHouseholds },
      { name: 'genealogy', btn: btnSaveTabGenealogy, pane: savePaneGenealogy },
      { name: 'worlds', btn: btnSaveTabWorlds, pane: savePaneWorlds },
      { name: 'textures', btn: btnSaveTabTextures, pane: savePaneTextures },
      { name: 'versions', btn: btnSaveTabVersions, pane: savePaneVersions },
    ];
    navButtons.forEach(item => {
      if (item.btn) item.btn.classList.toggle('active', item.name === tabName);
      if (item.pane) item.pane.style.display = (item.name === tabName) ? '' : 'none';
    });
    if (tabName === 'genealogy' && window.SaveGenealogy && typeof window.SaveGenealogy.onTabActivated === 'function') {
      window.SaveGenealogy.onTabActivated();
    }
  }
  window.switchSaveTab = switchSaveTab;

  let saveCcSortCol = 'name';
  let saveCcSortDir = 'asc';

  function formatSimAge(rawAge) {
    const ageKey = String(rawAge || '').toLowerCase();
    if (!window.t) return rawAge || '';
    if (ageKey === 'baby') return window.t('saves.age_baby', {}, 'Младенец');
    if (ageKey === 'infant') return window.t('saves.age_infant', {}, 'Грудничок');
    if (ageKey === 'toddler') return window.t('saves.age_toddler', {}, 'Малыш');
    if (ageKey === 'child') return window.t('saves.age_child', {}, 'Ребенок');
    if (ageKey === 'teen') return window.t('saves.age_teen', {}, 'Подросток');
    if (ageKey === 'young_adult' || ageKey === 'youngadult') return window.t('saves.age_young_adult', {}, 'Молодой');
    if (ageKey === 'adult') return window.t('saves.age_adult', {}, 'Взрослый');
    if (ageKey === 'elder') return window.t('saves.age_elder', {}, 'Пожилой');
    return rawAge || '';
  }

  function getSimTypeBadge(sim) {
    const st = String(sim.simType || sim.species || 'human').toLowerCase();
    let label = 'Человек';
    let icon = '👤';
    let cls = 'human';

    if (st === 'vampire') {
      label = window.t ? window.t('saves.sim_type_vampire', {}, 'Вампир') : 'Вампир';
      icon = '🧛';
      cls = 'vampire';
    } else if (st === 'werewolf') {
      label = window.t ? window.t('saves.sim_type_werewolf', {}, 'Оборотень') : 'Оборотень';
      icon = '🐺';
      cls = 'werewolf';
    } else if (st === 'spellcaster') {
      label = window.t ? window.t('saves.sim_type_spellcaster', {}, 'Чародей') : 'Чародей';
      icon = '🧙';
      cls = 'spellcaster';
    } else if (st === 'mermaid') {
      label = window.t ? window.t('saves.sim_type_mermaid', {}, 'Русалка') : 'Русалка';
      icon = '🧜';
      cls = 'mermaid';
    } else if (st === 'alien') {
      label = window.t ? window.t('saves.sim_type_alien', {}, 'Пришелец') : 'Пришелец';
      icon = '👽';
      cls = 'alien';
    } else if (st === 'ghost') {
      label = window.t ? window.t('saves.sim_type_ghost', {}, 'Призрак') : 'Призрак';
      icon = '👻';
      cls = 'ghost';
    } else if (st === 'servo') {
      label = window.t ? window.t('saves.sim_type_servo', {}, 'Робот') : 'Робот';
      icon = '🤖';
      cls = 'servo';
    } else if (st === 'dog') {
      label = window.t ? window.t('saves.sim_type_dog', {}, 'Собака') : 'Собака';
      icon = '🐶';
      cls = 'dog';
    } else if (st === 'small_dog') {
      label = window.t ? window.t('saves.sim_type_small_dog', {}, 'Маленькая собака') : 'Маленькая собака';
      icon = '🦊';
      cls = 'small_dog';
    } else if (st === 'cat') {
      label = window.t ? window.t('saves.sim_type_cat', {}, 'Кошка') : 'Кошка';
      icon = '🐱';
      cls = 'cat';
    } else if (st === 'horse') {
      label = window.t ? window.t('saves.sim_type_horse', {}, 'Лошадь') : 'Лошадь';
      icon = '🐴';
      cls = 'horse';
    } else {
      label = window.t ? window.t('saves.sim_type_human', {}, 'Человек') : 'Человек';
      icon = '👤';
      cls = 'human';
    }

    return `<span class="save-sim-type-badge ${cls}">${icon} ${escapeHtml(label)}</span>`;
  }

  function renderSaveOverview(data) {
    if (!savePaneOverview) return;
    const activeHh = data.activeHousehold;
    const thumbUrl = data.thumbUrl || `/api/saves/thumbnail?slot=${encodeURIComponent(data.slotName || '')}&v=4&_t=${data.mtime || ''}`;
    const title = data.saveTitle || data.slotName || 'Save';
    const slotDisplayId = data.slotId || (data.slotName ? data.slotName.replace(/^Slot_0*/i, '') : '');
    const verCount = data.versions ? data.versions.length : 1;

    let activeFamilyHtml = '';
    if (activeHh) {
      const activeMembers = activeHh.members || [];
      const membersList = activeMembers.map(sim => {
        const isAnimal = ['dog', 'small_dog', 'cat', 'horse'].includes(String(sim.species || '').toLowerCase());
        const g = String(sim.gender || '').toLowerCase();
        const isFem = g === 'female' || g.includes('fem') || g.includes('жен');
        const isMale = g === 'male' || g.includes('муж');
        let genderIcon = isFem ? '♀' : (isMale ? '♂' : '👤');
        let genderClass = isFem ? 'female' : (isMale ? 'male' : 'neutral');
        if (isAnimal) {
          genderIcon = isFem ? '🐾 ♀' : (isMale ? '🐾 ♂' : '🐾');
          genderClass = 'pet';
        }

        const ageLabel = formatSimAge(sim.age);
        const typeBadge = getSimTypeBadge(sim);

        const ccPartsLabel = sim.casPartsCount > 0
          ? `<span class="sim-cc-badge" title="${window.t ? window.t('saves.sim_cas_parts_title', { count: sim.casPartsCount }, `${sim.casPartsCount} деталей CAS (во всех нарядах)`) : `${sim.casPartsCount} CAS`}">${window.t ? window.t('saves.sim_cas_parts_badge', { count: sim.casPartsCount }, `${sim.casPartsCount} CAS`) : `${sim.casPartsCount} CAS`}</span>`
          : '';

        return `
          <div class="save-sim-card">
            <div class="save-sim-avatar ${genderClass}">
              <span>${genderIcon}</span>
            </div>
            <div class="save-sim-info">
              <div class="save-sim-name" title="${escapeHtml(sim.fullName || `${sim.firstName} ${sim.lastName}`)}">${escapeHtml(sim.fullName || `${sim.firstName} ${sim.lastName}`)}</div>
              <div class="save-sim-meta">
                ${typeBadge}
                <span class="save-sim-age">${escapeHtml(ageLabel)}</span>
                ${ccPartsLabel}
              </div>
            </div>
          </div>
        `;
      }).join('');

      activeFamilyHtml = `
        <div class="save-active-family-card">
          <div class="save-active-family-header">
            <div class="save-family-header-main">
              <div class="save-active-tag">
                <span class="active-dot">●</span>
                <span>${window.t ? window.t('saves.active_family_heading', {}, 'Основная играемая семья') : 'Основная играемая семья'}</span>
              </div>
              <h3 class="save-active-family-name">${escapeHtml(activeHh.name || 'Семья')}</h3>
            </div>
            <div class="save-family-header-stats">
              <div class="save-funds-badge" title="${window.t ? window.t('saves.funds') : 'Бюджет семьи'}">
                <span class="funds-icon">💰</span>
                <span class="funds-label">${window.t ? window.t('saves.funds') : 'Бюджет'}:</span>
                <span class="funds-val">${escapeHtml(activeHh.fundsFormatted || (activeHh.funds ? activeHh.funds.toLocaleString() + ' §' : '0 §'))}</span>
              </div>
              <div class="save-members-badge">
                <span class="members-icon">👨‍👩‍👧‍👦</span>
                <span class="members-count">${window.t ? window.t('card.household_members', { count: activeMembers.length }, `${activeMembers.length} перс.`) : `${activeMembers.length} перс.`}</span>
              </div>
            </div>
          </div>
          ${activeHh.description ? `<div class="save-family-bio">“${escapeHtml(activeHh.description)}”</div>` : ''}
          <div class="save-sims-grid">
            ${membersList || `<div style="color:var(--text-dim); font-size:12px;">${window.t ? window.t('saves.empty', {}, 'Нет симов') : 'Нет симов'}</div>`}
          </div>
        </div>
      `;
    } else {
      activeFamilyHtml = `
        <div class="save-active-family-card empty-active-family">
          <div style="font-size: 24px; margin-bottom: 6px;">🏡</div>
          <div style="font-weight: 600; color: var(--text-main); font-size: 14px;">${window.t ? window.t('saves.no_active_household', {}, 'Нет активной семьи') : 'Нет активной семьи'}</div>
          <div style="font-size: 12px; color: var(--text-dim); margin-top: 4px;">В данный момент в этом слоте не выбрана активная играемая семья. Вы можете просмотреть все семьи во вкладке «Все семьи».</div>
        </div>
      `;
    }

    savePaneOverview.innerHTML = `
      <div class="save-overview-hero">
        <div class="save-hero-thumb-wrapper" id="saveHeroThumbWrapper" title="${window.t ? window.t('saves.zoom_hint', {}, 'Развернуть на весь экран') : 'Развернуть на весь экран'}">
          <img src="${thumbUrl}" alt="${escapeHtml(title)}" class="save-hero-thumb-large" onerror="this.src='/default_thumb.png'">
          <div class="save-thumb-zoom-badge">
            <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <path d="M15 15l-3.5-3.5M10.5 6.5a4 4 0 1 1-8 0 4 4 0 0 1 8 0zM6.5 4.5v4M4.5 6.5h4"/>
            </svg>
            <span>${window.t ? window.t('saves.zoom_hint', {}, 'Развернуть') : 'Развернуть'}</span>
          </div>
        </div>
        <div class="save-hero-info">
          <div class="save-hero-title-section">
            <h1 class="save-hero-title" title="${escapeHtml(title)}">${escapeHtml(title)}</h1>
          </div>
          <div class="save-meta-grid">
            <div class="save-meta-item">
              <div class="save-meta-icon">🏷️</div>
              <div class="save-meta-data">
                <span class="save-meta-label">${window.t ? window.t('saves.meta_slot', {}, 'Слот') : 'Слот'}</span>
                <span class="save-meta-val">Slot ${escapeHtml(slotDisplayId)}</span>
              </div>
            </div>
            <div class="save-meta-item is-clickable" onclick="window.switchSaveTab('versions')" title="${window.t ? window.t('saves.tab_versions', {}, 'История версий') : 'История версий'}">
              <div class="save-meta-icon">🕒</div>
              <div class="save-meta-data">
                <span class="save-meta-label">${window.t ? window.t('saves.meta_versions', {}, 'Кол-во версий') : 'Кол-во версий'}</span>
                <span class="save-meta-val">${verCount}</span>
              </div>
            </div>
            <div class="save-meta-item">
              <div class="save-meta-icon">📝</div>
              <div class="save-meta-data">
                <span class="save-meta-label">${window.t ? window.t('saves.meta_name', {}, 'Название') : 'Название'}</span>
                <span class="save-meta-val" title="${escapeHtml(title)}">${escapeHtml(title)}</span>
              </div>
            </div>
            <div class="save-meta-item">
              <div class="save-meta-icon">📅</div>
              <div class="save-meta-data">
                <span class="save-meta-label">${window.t ? window.t('saves.meta_date', {}, 'Дата') : 'Дата'}</span>
                <span class="save-meta-val">${escapeHtml(data.mtimeFormatted || '—')}</span>
              </div>
            </div>
            <div class="save-meta-item">
              <div class="save-meta-icon">💾</div>
              <div class="save-meta-data">
                <span class="save-meta-label">${window.t ? window.t('saves.meta_size', {}, 'Размер') : 'Размер'}</span>
                <span class="save-meta-val">${escapeHtml(data.fileSizeFormatted || '—')}</span>
              </div>
            </div>
            <div class="save-meta-item is-clickable" onclick="window.switchSaveTab('households')" title="${window.t ? window.t('saves.tab_households', {}, 'Все семьи') : 'Все семьи'}">
              <div class="save-meta-icon">👨‍👩‍👧‍👦</div>
              <div class="save-meta-data">
                <span class="save-meta-label">${window.t ? window.t('saves.total_families', {}, 'Всего семей') : 'Всего семей'}</span>
                <span class="save-meta-val">${data.householdsCount || 0}</span>
              </div>
            </div>
            <div class="save-meta-item is-clickable" onclick="window.switchSaveTab('cc')" title="${window.t ? window.t('saves.tab_cc', {}, 'Используемые моды') : 'Используемые моды'}">
              <div class="save-meta-icon">👗</div>
              <div class="save-meta-data">
                <span class="save-meta-label">${window.t ? window.t('saves.total_cc', {}, 'Найдено модов') : 'Найдено модов'}</span>
                <span class="save-meta-val">${data.usedCcCount || 0}</span>
              </div>
            </div>
            <div class="save-meta-item is-clickable" onclick="window.switchSaveTab('worlds')" title="${window.t ? window.t('saves.tab_worlds', {}, 'Города и участки') : 'Города и участки'}">
              <div class="save-meta-icon">🌍</div>
              <div class="save-meta-data">
                <span class="save-meta-label">${window.t ? window.t('saves.total_worlds', {}, 'Городов в мире') : 'Городов в мире'}</span>
                <span class="save-meta-val">${data.worldsCount || 0}</span>
              </div>
            </div>
          </div>
        </div>
      </div>
      <div class="save-overview-sections">
        ${activeFamilyHtml}
      </div>
    `;

    const heroThumbWrap = document.getElementById('saveHeroThumbWrapper');
    if (heroThumbWrap) {
      heroThumbWrap.onclick = () => {
        if (typeof window.openHouseholdZoomModal === 'function') {
          window.openHouseholdZoomModal(thumbUrl, title);
        } else if (typeof openHouseholdZoomModal === 'function') {
          openHouseholdZoomModal(thumbUrl, title);
        }
      };
    }
  }

  function renderSaveCc(data) {
    if (!saveCcTableWrapper) return;
    const ccList = (data.usedCc || []).slice();

    // Ensure duplicate status is strictly set for installed files from backend evaluation
    ccList.forEach(item => {
      const isInstalled = item.isInstalled !== false && item.status !== 'missing';
      item.isDuplicate = Boolean(isInstalled && item.isDuplicate);
    });

    if (saveCcTotalStat) {
      saveCcTotalStat.textContent = `${window.t ? window.t('saves.total_cc') : 'Найдено модов'}: ${ccList.length}`;
    }

    if (!ccList || ccList.length === 0) {
      saveCcTableWrapper.innerHTML = `
        <div style="padding: 48px 20px; text-align: center; color: var(--text-dim);">
          <div style="font-size: 32px; margin-bottom: 12px;">👗</div>
          <div style="font-size: 14.5px; font-weight: 600; color: var(--text-main); margin-bottom: 6px;">
            ${window.t ? window.t('saves.no_cc') : 'В этом сохранении не обнаружено используемого CC или база еще не проиндексирована.'}
          </div>
          <div style="font-size: 12.5px; max-width: 500px; margin: 0 auto; line-height: 1.5;">
            Если в сохранении используется кастомный контент (CC), убедитесь, что в Настройках выполнена индексация папки Mods.
          </div>
        </div>
      `;
      return;
    }

    const sortTooltip = window.t ? window.t('household.sort_tooltip', {}, 'Нажмите для сортировки') : 'Нажмите для сортировки';

    const renderTable = (items) => {
      if (items.length === 0) {
        saveCcTableWrapper.innerHTML = `
          <div class="household-cc-table-wrap">
            <div style="padding: 30px; text-align: center; color: var(--text-dim);">${window.t ? window.t('grid.no_matching') : 'Ничего не найдено'}</div>
          </div>
        `;
        return;
      }

      // Helper for filename stem
      const getStem = (fname) => {
        if (!fname) return '';
        let base = fname.replace(/\.(package|packageoff)$/i, '').toLowerCase().trim();
        base = base.replace(/[\s_]*\(\d+\)$/, '');
        base = base.replace(/[\s_]+copy\d*$/, '');
        return base.trim();
      };

      const norm = (p) => (p || '').replace(/\\/g, '/').toLowerCase();

      // Duplicate grouping: cluster duplicate pairs and copies together
      const n = items.length;
      const parent = Array.from({ length: n }, (_, i) => i);
      const find = (i) => {
        let root = i;
        while (root !== parent[root]) root = parent[root];
        let curr = i;
        while (curr !== root) {
          let nxt = parent[curr];
          parent[curr] = root;
          curr = nxt;
        }
        return root;
      };
      const union = (i, j) => {
        const rootI = find(i);
        const rootJ = find(j);
        if (rootI !== rootJ) parent[rootI] = rootJ;
      };

      const relPathToIndices = new Map();
      const instHexToIndices = new Map();
      const stemToIndices = new Map();

      for (let i = 0; i < n; i++) {
        const item = items[i];
        const p = norm(item.relPath);
        if (p) {
          if (!relPathToIndices.has(p)) relPathToIndices.set(p, []);
          relPathToIndices.get(p).push(i);
        }
        if (item.isDuplicate) {
          const hex = (item.instanceHex || '').trim().toLowerCase();
          if (hex) {
            if (!instHexToIndices.has(hex)) instHexToIndices.set(hex, []);
            instHexToIndices.get(hex).push(i);
          }
          const stem = getStem(item.fileName);
          if (stem) {
            if (!stemToIndices.has(stem)) stemToIndices.set(stem, []);
            stemToIndices.get(stem).push(i);
          }
        }
      }

      for (let i = 0; i < n; i++) {
        const item = items[i];
        if (!item.isDuplicate && !item.duplicateFile) continue;

        if (item.duplicateFile) {
          const targetIndices = relPathToIndices.get(norm(item.duplicateFile));
          if (targetIndices) {
            for (const tidx of targetIndices) {
              if (tidx !== i) union(i, tidx);
            }
          }
        }

        if (item.isDuplicate && item.instanceHex) {
          const sameHex = instHexToIndices.get(item.instanceHex.trim().toLowerCase());
          if (sameHex) {
            for (const tidx of sameHex) {
              if (tidx !== i) union(i, tidx);
            }
          }
        }

        if (item.isDuplicate && item.fileName) {
          const stem = getStem(item.fileName);
          if (stem) {
            const sameStem = stemToIndices.get(stem);
            if (sameStem) {
              for (const tidx of sameStem) {
                if (tidx !== i) union(i, tidx);
              }
            }
          }
        }
      }

      const groupsMap = new Map();
      for (let i = 0; i < n; i++) {
        const root = find(i);
        if (!groupsMap.has(root)) groupsMap.set(root, []);
        groupsMap.get(root).push(items[i]);
      }

      const statusFilterVal = saveCcStatusFilter ? saveCcStatusFilter.value : activeSaveCcFilterStatus;
      const groupUnits = [];
      let dupGroupIdCounter = 1;

      for (const [root, groupItems] of groupsMap.entries()) {
        if (groupItems.length > 1) {
          groupItems.sort((a, b) => {
            const aMerged = a.isMerged ? 1 : 0;
            const bMerged = b.isMerged ? 1 : 0;
            if (aMerged !== bMerged) return aMerged - bMerged;
            return (a.fileName || '').localeCompare(b.fileName || '');
          });

          const currentGroupId = `dup_group_${dupGroupIdCounter++}`;
          groupItems.forEach((item, k) => {
            const partner = groupItems[k === 0 ? 1 : 0];
            item._dupGroup = {
              id: currentGroupId,
              index: k,
              size: groupItems.length,
              isFirst: k === 0,
              isLast: k === groupItems.length - 1,
              partnerFileName: partner ? partner.fileName : '',
              partnerRelPath: partner ? partner.relPath : ''
            };
          });
        } else {
          const item = groupItems[0];
          if (item.isDuplicate) {
            const partnerName = item.duplicateFile ? item.duplicateFile.split(/[\\/]/).pop() : '';
            item._dupGroup = {
              id: `single_dup_${root}`,
              index: 0,
              size: 1,
              isFirst: true,
              isLast: true,
              partnerFileName: partnerName,
              partnerRelPath: item.duplicateFile || ''
            };
          } else {
            item._dupGroup = null;
          }
        }
        groupUnits.push(groupItems);
      }

      groupUnits.sort((groupA, groupB) => {
        const repA = groupA[0];
        const repB = groupB[0];
        let valA = '';
        let valB = '';

        if (saveCcSortCol === 'status') {
          valA = repA.isInstalled !== false ? 1 : 0;
          valB = repB.isInstalled !== false ? 1 : 0;
        } else {
          if (statusFilterVal === 'duplicates' && saveCcSortCol === 'name') {
            const hexA = (repA.instanceHex || '').toLowerCase();
            const hexB = (repB.instanceHex || '').toLowerCase();
            if (hexA !== hexB) {
              return saveCcSortDir === 'asc' ? hexA.localeCompare(hexB) : hexB.localeCompare(hexA);
            }
          }
          valA = (repA.fileName || '').toLowerCase();
          valB = (repB.fileName || '').toLowerCase();
        }

        if (valA < valB) return saveCcSortDir === 'asc' ? -1 : 1;
        if (valA > valB) return saveCcSortDir === 'asc' ? 1 : -1;
        return 0;
      });

      const sorted = [];
      for (const grp of groupUnits) {
        sorted.push(...grp);
      }

      const rows = sorted.map((item, idx) => {
        const rel = (item.relPath || '').replace(/\\/g, '/');
        const thumbUrl = rel ? `/api/package/thumbnail?path=${encodeURIComponent(rel)}&index=0&v=3` : '/default_thumb.png';
        const folderPath = rel.includes('/') ? rel.substring(0, rel.lastIndexOf('/')) : '';
        const cleanRelPath = rel;
        const fileTooltipPrefix = window.t ? window.t('household.file_path_tooltip', {}, 'Путь к файлу:') : 'Путь к файлу:';
        const isInstalled = item.isInstalled !== false && item.status !== 'missing';
        const isDuplicate = Boolean(item.isDuplicate);
        const isBuildBuy = item.modType === 'buildbuy';

        // Mod Type Badge
        const typeBadge = isBuildBuy
          ? `<span class="save-cc-type-badge bb" title="Build/Buy CC">🔨 ${window.t ? window.t('saves.type_bb', {}, 'Build/Buy') : 'Build/Buy'}</span>`
          : `<span class="save-cc-type-badge cas" title="CAS CC">👗 ${window.t ? window.t('saves.type_cas', {}, 'CAS') : 'CAS'}</span>`;

        // Usage Badge
        const simsCount = (item.usedBySims || []).length;
        const lotsCount = (item.usedByLots || []).length;
        const usageBadge = isBuildBuy
          ? `<span class="save-cc-usage-badge bb" title="${window.t ? window.t('saves.used_on_lots_badge_tip', {}, 'Нажмите, чтобы развернуть список участков') : 'Нажмите, чтобы развернуть список участков'}">🏡 ${lotsCount} ${window.t ? window.t('saves.used_on_lots_badge', {}, 'участков') : 'участков'}</span>`
          : `<span class="save-cc-usage-badge cas" title="${window.t ? window.t('saves.used_by_sims_badge_tip', {}, 'Нажмите, чтобы развернуть список симов') : 'Нажмите, чтобы развернуть список симов'}">👤 ${simsCount} ${window.t ? window.t('saves.used_by_sims_badge', {}, 'симов') : 'симов'}</span>`;

        const rawTip = item.duplicateReason || '';
        const dupTip = rawTip
          ? escapeHtml(formatDuplicateReason(rawTip, item))
          : (window.t ? window.t('household.duplicate_hint', {}, 'Найден дубликат мода по ID') : 'Найден дубликат мода по ID');

        const dupGroup = item._dupGroup;
        const inGroup = Boolean(dupGroup && dupGroup.size > 1);
        const grpCls = inGroup
          ? `save-cc-dup-group-row ${dupGroup.isFirst ? 'save-cc-dup-group-first' : ''} ${dupGroup.isLast ? 'save-cc-dup-group-last' : ''}`
          : '';
        const grpAttr = inGroup ? `data-dup-group-id="${dupGroup.id}"` : '';

        let dupBadge = '';
        if (isDuplicate) {
          const dupLabel = window.t
            ? window.t('household.duplicate_badge', {}, 'Дубликат')
            : 'Дубликат';
          dupBadge = `<span class="household-duplicate-badge ${inGroup ? 'dup-linked' : ''}" style="background: rgba(249, 115, 22, 0.22); border: 1px solid rgba(249, 115, 22, 0.5); color: #fb923c; font-size: 10px; font-weight: 700; padding: 2px 7px; border-radius: 4px; margin-left: 6px;" title="${dupTip}">🟠 ${escapeHtml(dupLabel)}</span>`;
        }

        let dupHintHtml = '';
        if (isDuplicate && dupGroup && dupGroup.partnerFileName) {
          const hintLabel = window.t ? window.t('saves.dup_with', {}, 'Дубликат с:') : 'Дубликат с:';
          dupHintHtml = `
            <div class="save-cc-dup-partner-hint" title="${dupTip}">
              <span>🔗</span> <span>${escapeHtml(hintLabel)} <b>${escapeHtml(dupGroup.partnerFileName)}</b></span>
            </div>
          `;
        }

        const showInModsBtn = isInstalled ? `
          <button type="button" class="btn-secondary btn-show-cc-mods" data-path="${escapeHtml(item.relPath)}" data-folder="${escapeHtml(folderPath)}" style="padding: 4px 10px; font-size: 11px; font-weight: 600; display: inline-flex; align-items: center; justify-content: center; gap: 4px; white-space: nowrap;" title="${window.t ? window.t('saves.cc_show_in_folder') : 'Показать в Mods'}">
            <span>📁</span> <span>${window.t ? window.t('saves.cc_show_in_folder', {}, 'Показать') : 'Показать'}</span>
          </button>
        ` : `
          <button type="button" class="btn-secondary" disabled style="padding: 4px 10px; font-size: 11px; opacity: 0.35; cursor: not-allowed; display: inline-flex; align-items: center; justify-content: center; gap: 4px; white-space: nowrap;" title="${window.t ? window.t('household.status_missing') : 'Не найден в Mods'}">
            <span>📁</span> <span>${window.t ? window.t('saves.cc_show_in_folder', {}, 'Показать') : 'Показать'}</span>
          </button>
        `;

        // Expand Sub-row Content (Sims or Lots)
        let expandContentHtml = '';
        if (isBuildBuy) {
          const usedLots = item.usedByLots || [];
          if (usedLots.length === 0) {
            expandContentHtml = `
              <div class="save-cc-expand-empty">
                <span>ℹ️</span> <span>${window.t ? window.t('saves.no_lots_recorded', {}, 'Данных об участках не найдено в сохранении.') : 'Данных об участках не найдено в сохранении.'}</span>
              </div>
            `;
          } else {
            const lotsCardsHtml = usedLots.map(lot => `
              <div class="save-cc-lot-card">
                <div class="save-cc-lot-icon">🏡</div>
                <div class="save-cc-lot-info">
                  <div class="save-cc-lot-name" title="${escapeHtml(lot.lotName || 'Участок')}">${escapeHtml(lot.lotName || 'Участок')}</div>
                  <div class="save-cc-lot-world">
                    <span>${escapeHtml(lot.worldName || 'Город / Мир')}</span>
                    ${lot.zoneId ? `<span class="save-cc-meta-divider">•</span><span class="save-cc-zone-id">Zone: ${escapeHtml(lot.zoneId)}</span>` : ''}
                  </div>
                </div>
              </div>
            `).join('');

            expandContentHtml = `
              <div class="save-cc-expand-wrapper">
                <div class="save-cc-expand-title">
                  <span>🏡</span>
                  <span>${window.t ? window.t('saves.used_on_lots_title', { count: usedLots.length }, `Участки, на которых размещен этот мод (${usedLots.length}):`) : `Участки, на которых размещен этот мод (${usedLots.length}):`}</span>
                </div>
                <div class="save-cc-lots-grid">
                  ${lotsCardsHtml}
                </div>
              </div>
            `;
          }
        } else {
          const usedSims = item.usedBySims || [];
          if (usedSims.length === 0) {
            expandContentHtml = `
              <div class="save-cc-expand-empty">
                <span>ℹ️</span> <span>${window.t ? window.t('saves.no_sims_recorded', {}, 'Данных о персонажах не найдено в сохранении.') : 'Данных о персонажах не найдено в сохранении.'}</span>
              </div>
            `;
          } else {
            const simsCardsHtml = usedSims.map(sim => {
              const isAnimal = ['dog', 'small_dog', 'cat', 'horse'].includes(String(sim.species || sim.simType || '').toLowerCase());
              const g = String(sim.gender || '').toLowerCase();
              const isFem = g === 'female' || g.includes('fem') || g.includes('жен');
              const isMale = g === 'male' || g.includes('муж');
              let genderIcon = isFem ? '♀' : (isMale ? '♂' : '👤');
              let genderClass = isFem ? 'female' : (isMale ? 'male' : 'neutral');
              if (isAnimal) {
                genderIcon = isFem ? '🐾 ♀' : (isMale ? '🐾 ♂' : '🐾');
                genderClass = 'pet';
              }
              const ageLabel = formatSimAge(sim.age);
              const typeBadgeHtml = getSimTypeBadge(sim);

              return `
                <div class="save-cc-sim-card">
                  <div class="save-sim-avatar ${genderClass}">
                    <span>${genderIcon}</span>
                  </div>
                  <div class="save-cc-sim-info">
                    <div class="save-cc-sim-name" title="${escapeHtml(sim.name || 'Сим')}">${escapeHtml(sim.name || 'Сим')}</div>
                    <div class="save-cc-sim-household" title="${escapeHtml(sim.householdName || '')}">
                      ${sim.householdName ? `🏠 ${escapeHtml(sim.householdName)}` : (window.t ? window.t('saves.filter_homeless', {}, 'Без семьи') : 'Без семьи')}
                    </div>
                    <div class="save-cc-sim-meta">
                      ${typeBadgeHtml}
                      <span class="save-sim-age">${escapeHtml(ageLabel)}</span>
                    </div>
                  </div>
                </div>
              `;
            }).join('');

            expandContentHtml = `
              <div class="save-cc-expand-wrapper">
                <div class="save-cc-expand-title">
                  <span>👗</span>
                  <span>${window.t ? window.t('saves.used_by_sims_title', { count: usedSims.length }, `Персонажи, использующие этот мод (${usedSims.length}):`) : `Персонажи, использующие этот мод (${usedSims.length}):`}</span>
                </div>
                <div class="save-cc-sims-grid">
                  ${simsCardsHtml}
                </div>
              </div>
            `;
          }
        }

        return `
          <tr class="household-cc-row save-cc-main-row ${isDuplicate ? 'is-duplicate-row' : ''} ${grpCls}" ${grpAttr} data-idx="${idx}" data-path="${escapeHtml(item.relPath || '')}" style="cursor: pointer; ${isDuplicate ? 'border-left: 3px solid #f97316;' : ''}">
            <td class="household-col-thumb" style="padding-right: 3px;">
              <div class="save-cc-thumb-wrapper">
                <span class="save-cc-chevron" title="Развернуть детали">▶</span>
                <img src="${thumbUrl}" class="household-cc-thumb" loading="lazy" onerror="this.src='/default_thumb.png'">
              </div>
            </td>
            <td class="household-col-name-cell">
              <div class="household-cc-title-wrap" title="${escapeHtml(item.fileName)}">
                ${typeBadge}
                <span class="household-cc-name-text">${escapeHtml(item.fileName)}</span>
                ${item.subName ? `<span class="household-status-tag" style="background: rgba(56, 189, 248, 0.15); color: #38bdf8; border: 1px solid rgba(56, 189, 248, 0.35); font-weight: 600; padding: 2px 6px; border-radius: 4px; font-size: 11px; margin-left: 6px;">${escapeHtml(item.subName)}</span>` : ''}
                ${dupBadge}
                ${usageBadge}
              </div>
              ${dupHintHtml}
              <div class="household-cc-subrow" style="font-size: 11px; color: var(--text-muted); font-family: monospace; display: flex; align-items: center; flex-wrap: nowrap; gap: 6px; margin-top: 2px; min-width: 0; max-width: 100%; overflow: hidden;">
                ${item.instanceHex ? `<span class="household-cc-hex" style="${isDuplicate ? 'color: #fb923c; font-weight: 600;' : ''}">${item.instanceHex}</span><span class="household-cc-meta-divider" style="color: #64748b;">•</span>` : ''}
                <span class="household-cc-size" style="font-family: sans-serif;">💾 ${escapeHtml(item.fileSizeFormatted || '')}</span>
                ${cleanRelPath ? `
                  <span class="household-cc-meta-divider" style="color: #64748b;">•</span>
                  <span class="household-cc-file household-cc-filepath" style="font-size: 11px; color: ${isDuplicate ? '#fb923c' : 'var(--accent-cyan, #00f2fe)'}; display: inline-flex; align-items: center; gap: 4px; font-family: monospace; font-weight: 500; min-width: 0; max-width: 100%; overflow: hidden;" title="${escapeHtml(fileTooltipPrefix + ' ' + cleanRelPath)}">
                    <span style="font-size: 11px; opacity: 0.85; flex-shrink: 0;">📁</span>
                    <span class="household-cc-filepath-text" style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">${escapeHtml(cleanRelPath)}</span>
                  </span>
                ` : ''}
              </div>
            </td>
            <td class="household-col-status-cell">
              <span class="household-status-tag ${isInstalled ? 'installed' : 'missing'}">
                ${isInstalled ? `🟢 ${window.t ? window.t('household.status_installed', {}, 'Установлен') : 'Установлен'}` : `🔴 ${window.t ? window.t('household.status_missing', {}, 'Отсутствует') : 'Отсутствует'}`}
              </span>
            </td>
            <td class="household-col-actions">${showInModsBtn}</td>
          </tr>
          <tr class="save-cc-expand-row" id="saveCcExpandRow_${idx}" style="display: none;">
            <td colspan="4" class="save-cc-expand-cell">
              ${expandContentHtml}
            </td>
          </tr>
        `;
      }).join('');

      saveCcTableWrapper.innerHTML = `
        <div class="household-cc-table-wrap">
          <table class="household-cc-table household-overview-cc-table save-cc-table-full">
            <colgroup>
              <col class="household-col-thumb" style="width: 75px;">
              <col class="household-col-name" style="width: auto;">
              <col class="household-col-status" style="width: 125px;">
              <col class="household-col-actions" style="width: 135px;">
            </colgroup>
            <thead>
              <tr>
                <th class="household-col-thumb" style="padding-right: 3px;"></th>
                <th class="sortable-th household-col-name ${saveCcSortCol === 'name' ? 'active-sort' : ''}" data-cc-sort="name" title="${sortTooltip}">
                  <span>${window.t ? window.t('household.col_name_id_size', {}, 'Название, ID и размер') : 'Название, ID и размер'}</span>
                  <span class="sort-indicator">${saveCcSortCol === 'name' ? (saveCcSortDir === 'asc' ? '▲' : '▼') : '↕'}</span>
                </th>
                <th class="sortable-th household-col-status ${saveCcSortCol === 'status' ? 'active-sort' : ''}" data-cc-sort="status" title="${sortTooltip}">
                  <span>${window.t ? window.t('household.col_status', {}, 'Статус') : 'Статус'}</span>
                  <span class="sort-indicator">${saveCcSortCol === 'status' ? (saveCcSortDir === 'asc' ? '▲' : '▼') : '↕'}</span>
                </th>
                <th class="household-col-actions">${window.t ? window.t('household.col_actions', {}, 'Действия') : 'Действия'}</th>
              </tr>
            </thead>
            <tbody>
              ${rows}
            </tbody>
          </table>
        </div>
      `;

      // Sorting click handlers
      saveCcTableWrapper.querySelectorAll('.sortable-th[data-cc-sort]').forEach(th => {
        th.addEventListener('click', () => {
          const col = th.dataset.ccSort;
          if (saveCcSortCol === col) {
            saveCcSortDir = (saveCcSortDir === 'asc' ? 'desc' : 'asc');
          } else {
            saveCcSortCol = col;
            saveCcSortDir = 'asc';
          }
          applyFiltersAndRender();
        });
      });

      // Row click selection, expand toggle, double-click navigation & context menu
      saveCcTableWrapper.querySelectorAll('.household-cc-row.save-cc-main-row').forEach(row => {
        row.addEventListener('click', (e) => {
          if (e.target.closest('.btn-show-cc-mods')) return;

          saveCcTableWrapper.querySelectorAll('.household-cc-row.save-cc-main-row').forEach(r => {
            if (r !== row) r.classList.remove('selected-row');
          });
          row.classList.add('selected-row');

          const idx = row.dataset.idx;
          const expandRow = document.getElementById(`saveCcExpandRow_${idx}`);
          if (expandRow) {
            const isCurrentlyShown = expandRow.style.display !== 'none';
            expandRow.style.display = isCurrentlyShown ? 'none' : 'table-row';
            row.classList.toggle('is-expanded', !isCurrentlyShown);
          }
        });
        if (row.dataset.dupGroupId) {
          const groupId = row.dataset.dupGroupId;
          row.addEventListener('mouseenter', () => {
            saveCcTableWrapper.querySelectorAll(`tr[data-dup-group-id="${groupId}"]`).forEach(r => r.classList.add('dup-hovered'));
          });
          row.addEventListener('mouseleave', () => {
            saveCcTableWrapper.querySelectorAll(`tr[data-dup-group-id="${groupId}"]`).forEach(r => r.classList.remove('dup-hovered'));
          });
        }
        row.addEventListener('dblclick', () => {
          const btn = row.querySelector('.btn-show-cc-mods');
          if (btn && !btn.disabled) btn.click();
        });
        row.addEventListener('contextmenu', (e) => {
          const idx = Number(row.dataset.idx);
          const item = (!isNaN(idx) && sorted[idx]) ? sorted[idx] : null;
          if (item) {
            saveCcTableWrapper.querySelectorAll('.household-cc-row').forEach(r => r.classList.remove('selected-row'));
            row.classList.add('selected-row');
            if (typeof window.showHouseholdCcContextMenu === 'function') {
              window.showHouseholdCcContextMenu(e, item, null);
            }
          }
        });
      });

      // Bind show in mods buttons
      saveCcTableWrapper.querySelectorAll('.btn-show-cc-mods').forEach(btn => {
        btn.addEventListener('click', (e) => {
          e.stopPropagation();
          if (btn.disabled) return;
          const targetRelPath = btn.dataset.path;
          const targetFolder = btn.dataset.folder;
          closeSaveModal();
          if (typeof window.loadFolder === 'function') {
            window.loadFolder(targetFolder, targetRelPath);
          }
        });
      });
    };

    const applyFiltersAndRender = () => {
      let filtered = ccList.slice();
      const statusFilterVal = saveCcStatusFilter ? saveCcStatusFilter.value : activeSaveCcFilterStatus;

      // Status filter (installed, missing, duplicates)
      if (statusFilterVal === 'missing') {
        filtered = filtered.filter(item => !item.isInstalled || item.status === 'missing');
      } else if (statusFilterVal === 'installed') {
        filtered = filtered.filter(item => item.isInstalled !== false && item.status !== 'missing');
      } else if (statusFilterVal === 'duplicates') {
        filtered = filtered.filter(item => item.isDuplicate && item.isInstalled !== false && item.status !== 'missing');
      }

      // Type filter (CAS vs Build/Buy)
      const typeFilterVal = saveCcTypeFilter ? saveCcTypeFilter.value : activeSaveCcTypeFilter;
      if (typeFilterVal === 'cas') {
        filtered = filtered.filter(item => (item.modType || 'cas') === 'cas');
      } else if (typeFilterVal === 'buildbuy') {
        filtered = filtered.filter(item => item.modType === 'buildbuy');
      }

      // Search query (matches file name, path, instance hex, subName, sim names/households, lot names/worlds)
      const q = (saveCcSearchInput ? saveCcSearchInput.value : '').trim().toLowerCase();
      if (q) {
        filtered = filtered.filter(item => {
          if ((item.fileName || '').toLowerCase().includes(q)) return true;
          if ((item.relPath || '').toLowerCase().includes(q)) return true;
          if ((item.instanceHex || '').toLowerCase().includes(q)) return true;
          if ((item.subName || '').toLowerCase().includes(q)) return true;
          if (item.modType === 'buildbuy') {
            if ((item.usedByLots || []).some(l =>
              (l.lotName || '').toLowerCase().includes(q) ||
              (l.worldName || '').toLowerCase().includes(q)
            )) return true;
          } else {
            if ((item.usedBySims || []).some(s =>
              (s.name || '').toLowerCase().includes(q) ||
              (s.householdName || '').toLowerCase().includes(q)
            )) return true;
          }
          return false;
        });
      }

      if (saveCcTotalStat) {
        const stats = data.usedCcStats || {};
        const totalAll = data.usedCcCount || ccList.length;
        const totalCas = stats.cas != null ? stats.cas : ccList.filter(x => (x.modType || 'cas') === 'cas').length;
        const totalBb = stats.buildbuy != null ? stats.buildbuy : ccList.filter(x => x.modType === 'buildbuy').length;

        if (filtered.length !== ccList.length) {
          saveCcTotalStat.textContent = `${window.t ? window.t('saves.shown_cc', { filtered: filtered.length, total: ccList.length }) : `Показано: ${filtered.length} из ${ccList.length}`}`;
        } else {
          saveCcTotalStat.textContent = `${window.t ? window.t('saves.total_cc') : 'Всего модов'}: ${totalAll} (👗 ${totalCas} • 🔨 ${totalBb})`;
        }
      }

      renderTable(filtered);
    };

    if (saveCcStatusFilter) {
      saveCcStatusFilter.value = activeSaveCcFilterStatus || 'all';
      saveCcStatusFilter.onchange = (e) => {
        activeSaveCcFilterStatus = e.target.value;
        applyFiltersAndRender();
      };
    }

    if (saveCcTypeFilter) {
      saveCcTypeFilter.value = activeSaveCcTypeFilter || 'all';
      saveCcTypeFilter.onchange = (e) => {
        activeSaveCcTypeFilter = e.target.value;
        applyFiltersAndRender();
      };
    }

    if (saveCcSearchInput) {
      saveCcSearchInput.value = '';
      saveCcSearchInput.oninput = () => {
        applyFiltersAndRender();
      };
    }

    applyFiltersAndRender();
    window.refreshSaveCcTable = applyFiltersAndRender;
  }

  function renderSaveHouseholds(data) {
    if (!saveHouseholdsGrid) return;
    const hhList = data.households || [];

    const formatAge = formatSimAge;

    const renderList = (items) => {
      if (items.length === 0) {
        saveHouseholdsGrid.innerHTML = `<div style="padding: 48px; text-align: center; color: var(--text-dim); font-size: 14px;">${window.t ? window.t('grid.no_matching', {}, 'Семьи не найдены') : 'Семьи не найдены'}</div>`;
        return;
      }

      saveHouseholdsGrid.innerHTML = items.map((hh, idx) => {
        const isPlayed = Boolean(hh.isPlayed || hh.isActive);

        // Status badge
        let statusBadge = '';
        if (hh.isActive) {
          statusBadge = `<span class="save-hh-badge active">🟢 ${window.t ? window.t('saves.hh_status_active', {}, 'Активная семья') : 'Активная семья'}</span>`;
        } else if (isPlayed) {
          statusBadge = `<span class="save-hh-badge played">⭐ ${window.t ? window.t('saves.hh_status_played', {}, 'Играемая семья') : 'Играемая семья'}</span>`;
        } else {
          statusBadge = `<span class="save-hh-badge unplayed">${window.t ? window.t('saves.hh_status_unplayed', {}, 'Неиграемая семья') : 'Неиграемая семья'}</span>`;
        }

        // Location badge
        let locationBadge = '';
        if (hh.hasHome && (hh.worldName || hh.lotName)) {
          const locText = hh.worldName ? `${hh.worldName} • ${hh.lotName}` : hh.lotName;
          const locFull = hh.worldName ? `${hh.worldName} — ${hh.lotName}` : hh.lotName;
          locationBadge = `<span class="save-hh-badge location" title="${escapeHtml(locFull)}">📍 ${escapeHtml(locText)}</span>`;
        } else {
          locationBadge = `<span class="save-hh-badge homeless">⛺ ${window.t ? window.t('saves.hh_location_homeless', {}, 'Не в мире') : 'Не в мире'}</span>`;
        }

        const sims = hh.members || [];
        const simsCount = sims.length;
        const simsLabel = window.t ? window.t('card.household_members', { count: simsCount }, `${simsCount} перс.`) : `${simsCount} перс.`;
        const fundsStr = escapeHtml(hh.fundsFormatted || (hh.funds !== undefined ? Number(hh.funds).toLocaleString() + ' §' : '0 §'));

        const memberRowsHtml = sims.map(sim => {
          const isAnimal = ['dog', 'small_dog', 'cat', 'horse'].includes(String(sim.species || '').toLowerCase());
          const g = String(sim.gender || '').toLowerCase();
          const isFem = g === 'female' || g.includes('fem') || g.includes('жен');
          const isMale = g === 'male' || g.includes('муж');
          let genderIcon = isFem ? '♀' : (isMale ? '♂' : '👤');
          let genderClass = isFem ? 'female' : (isMale ? 'male' : 'neutral');
          if (isAnimal) {
            genderIcon = isFem ? '🐾 ♀' : (isMale ? '🐾 ♂' : '🐾');
            genderClass = 'pet';
          }

          const fName = sim.firstName || '—';
          const lName = sim.lastName || '—';
          const typeBadge = getSimTypeBadge(sim);
          const ageLabel = formatAge(sim.age);
          const partsCount = sim.casPartsCount || 0;
          const itemsText = window.t ? window.t('saves.hh_items_count', { count: partsCount }, `${partsCount} шт.`) : `${partsCount} шт.`;

          return `
            <tr>
              <td style="text-align: center;">
                <div class="save-hh-sim-avatar ${genderClass}"><span>${genderIcon}</span></div>
              </td>
              <td style="font-weight: 600;">${escapeHtml(fName)}</td>
              <td style="color: var(--text-dim);">${escapeHtml(lName)}</td>
              <td>${typeBadge}</td>
              <td><span class="save-sim-age-badge">${escapeHtml(ageLabel)}</span></td>
              <td style="text-align: right;">
                <span class="sim-cc-badge" style="font-size: 11px; padding: 2px 7px;" title="${window.t ? window.t('saves.sim_cas_parts_title', { count: partsCount }, `${partsCount} деталей CAS (во всех нарядах)`) : `${partsCount} CAS`}">👗 ${escapeHtml(itemsText)}</span>
              </td>
            </tr>
          `;
        }).join('');

        const tableHtml = sims.length > 0
          ? `
            <div class="save-hh-table-wrap">
              <table class="save-hh-table">
                <thead>
                  <tr>
                    <th style="width: 46px; text-align: center;">${window.t ? window.t('saves.hh_th_gender', {}, 'Пол') : 'Пол'}</th>
                    <th>${window.t ? window.t('saves.hh_th_first_name', {}, 'Имя') : 'Имя'}</th>
                    <th>${window.t ? window.t('saves.hh_th_last_name', {}, 'Фамилия') : 'Фамилия'}</th>
                    <th>${window.t ? window.t('saves.hh_th_type', {}, 'Тип / Существо') : 'Тип / Существо'}</th>
                    <th>${window.t ? window.t('saves.hh_th_age', {}, 'Возраст') : 'Возраст'}</th>
                    <th style="text-align: right;">${window.t ? window.t('saves.hh_th_items', {}, 'Вещи (CAS)') : 'Вещи (CAS)'}</th>
                  </tr>
                </thead>
                <tbody>
                  ${memberRowsHtml}
                </tbody>
              </table>
            </div>
          `
          : `<div style="color: var(--text-dim); font-size: 12.5px; padding: 8px 0;">${window.t ? window.t('saves.empty', {}, 'Нет персонажей') : 'Нет персонажей'}</div>`;

        const itemClass = `save-hh-item${hh.isActive ? ' is-active' : (isPlayed ? ' is-played' : '')}`;

        return `
          <div class="${itemClass}" data-hh-id="${escapeHtml(hh.householdId || String(idx))}">
            <div class="save-hh-item-header">
              <div class="save-hh-header-left">
                <span class="save-hh-chevron">▶</span>
                <span class="save-hh-name" title="${escapeHtml(hh.name || 'Семья')}">${escapeHtml(hh.name || 'Семья')}</span>
                <div class="save-hh-badges-wrap">
                  ${statusBadge}
                  ${locationBadge}
                </div>
              </div>
              <div class="save-hh-header-right">
                <button type="button" class="btn-save-hh-tree" data-hh-tree-id="${escapeHtml(hh.householdId || '')}" title="${window.t ? window.t('saves.gen_btn_open_tree_tip', {}, 'Показать генеалогическое древо семьи') : 'Показать генеалогическое древо семьи'}">🌳 ${window.t ? window.t('saves.gen_btn_open_tree', {}, 'Древо') : 'Древо'}</button>
                <span class="save-hh-members-pill">👨‍👩‍👧‍👦 ${simsLabel}</span>
                <span class="save-hh-funds" title="${window.t ? window.t('saves.funds', {}, 'Бюджет семьи') : 'Бюджет семьи'}">💰 ${fundsStr}</span>
              </div>
            </div>
            <div class="save-hh-item-body">
              ${hh.description ? `<div class="save-hh-bio-quote" title="${escapeHtml(hh.description)}">“${escapeHtml(hh.description)}”</div>` : ''}
              ${tableHtml}
            </div>
          </div>
        `;
      }).join('');

      // Wire up accordion click toggles & quick tree button
      const rows = saveHouseholdsGrid.querySelectorAll('.save-hh-item');
      rows.forEach(row => {
        const treeBtn = row.querySelector('.btn-save-hh-tree');
        if (treeBtn) {
          treeBtn.onclick = (e) => {
            e.stopPropagation();
            const hhId = treeBtn.getAttribute('data-hh-tree-id');
            switchSaveTab('genealogy');
            if (hhId && window.SaveGenealogy && typeof window.SaveGenealogy.selectHousehold === 'function') {
              window.SaveGenealogy.selectHousehold(hhId);
            }
          };
        }
        const header = row.querySelector('.save-hh-item-header');
        if (header) {
          header.onclick = () => {
            row.classList.toggle('is-expanded');
          };
        }
      });
    };

    const applyFiltersAndSort = () => {
      const q = (saveHouseholdsSearchInput ? saveHouseholdsSearchInput.value : '').trim().toLowerCase();
      const filterMode = saveHouseholdFilterSelect ? saveHouseholdFilterSelect.value : 'all';
      const sortMode = saveHouseholdSortSelect ? saveHouseholdSortSelect.value : 'active_played';

      let filtered = [...hhList];

      // Filtering
      if (filterMode === 'played') {
        filtered = filtered.filter(h => h.isPlayed || h.isActive);
      } else if (filterMode === 'unplayed') {
        filtered = filtered.filter(h => !h.isPlayed && !h.isActive);
      } else if (filterMode === 'in_world') {
        filtered = filtered.filter(h => Boolean(h.hasHome));
      } else if (filterMode === 'homeless') {
        filtered = filtered.filter(h => !h.hasHome);
      }

      // Text search
      if (q) {
        filtered = filtered.filter(h => {
          if ((h.name || '').toLowerCase().includes(q)) return true;
          if ((h.description || '').toLowerCase().includes(q)) return true;
          if ((h.worldName || '').toLowerCase().includes(q)) return true;
          if ((h.lotName || '').toLowerCase().includes(q)) return true;
          return (h.members || []).some(m => {
            const fn = (m.fullName || '').toLowerCase();
            const f1 = (m.firstName || '').toLowerCase();
            const f2 = (m.lastName || '').toLowerCase();
            const st = (m.simType || '').toLowerCase();
            return fn.includes(q) || f1.includes(q) || f2.includes(q) || st.includes(q);
          });
        });
      }

      // Sorting
      if (sortMode === 'name_asc') {
        filtered.sort((a, b) => (a.name || '').localeCompare(b.name || '', undefined, { sensitivity: 'base' }));
      } else if (sortMode === 'name_desc') {
        filtered.sort((a, b) => (b.name || '').localeCompare(a.name || '', undefined, { sensitivity: 'base' }));
      } else if (sortMode === 'funds_desc') {
        filtered.sort((a, b) => (b.funds || 0) - (a.funds || 0));
      } else if (sortMode === 'funds_asc') {
        filtered.sort((a, b) => (a.funds || 0) - (b.funds || 0));
      } else if (sortMode === 'members_desc') {
        filtered.sort((a, b) => (b.membersCount || (b.members || []).length) - (a.membersCount || (a.members || []).length));
      } else {
        // 'active_played' (default)
        filtered.sort((a, b) => {
          if (Boolean(a.isActive) !== Boolean(b.isActive)) return a.isActive ? -1 : 1;
          if (Boolean(a.isPlayed) !== Boolean(b.isPlayed)) return a.isPlayed ? -1 : 1;
          if (Boolean(a.hasHome) !== Boolean(b.hasHome)) return a.hasHome ? -1 : 1;
          const diffMembers = (b.membersCount || (b.members || []).length) - (a.membersCount || (a.members || []).length);
          if (diffMembers !== 0) return diffMembers;
          return (a.name || '').localeCompare(b.name || '', undefined, { sensitivity: 'base' });
        });
      }

      // Stat count label
      if (saveHouseholdsTotalStat) {
        if (window.t) {
          saveHouseholdsTotalStat.textContent = window.t('saves.hh_shown', { count: filtered.length, total: hhList.length }, `Показано семей: ${filtered.length} из ${hhList.length}`);
        } else {
          saveHouseholdsTotalStat.textContent = `Показано семей: ${filtered.length} из ${hhList.length}`;
        }
      }

      renderList(filtered);
    };

    const btnExpandAll = document.getElementById('btnSaveHhExpandAll');
    const btnCollapseAll = document.getElementById('btnSaveHhCollapseAll');
    if (btnExpandAll) {
      btnExpandAll.onclick = () => {
        const items = saveHouseholdsGrid.querySelectorAll('.save-hh-item');
        items.forEach(el => el.classList.add('is-expanded'));
      };
    }
    if (btnCollapseAll) {
      btnCollapseAll.onclick = () => {
        const items = saveHouseholdsGrid.querySelectorAll('.save-hh-item');
        items.forEach(el => el.classList.remove('is-expanded'));
      };
    }

    if (saveHouseholdsSearchInput) {
      saveHouseholdsSearchInput.value = '';
      saveHouseholdsSearchInput.oninput = applyFiltersAndSort;
    }
    if (saveHouseholdFilterSelect) {
      saveHouseholdFilterSelect.value = 'all';
      saveHouseholdFilterSelect.onchange = applyFiltersAndSort;
    }
    if (saveHouseholdSortSelect) {
      saveHouseholdSortSelect.value = 'active_played';
      saveHouseholdSortSelect.onchange = applyFiltersAndSort;
    }

    applyFiltersAndSort();
  }

  function formatBytesHuman(bytes) {
    if (!bytes || isNaN(bytes) || bytes <= 0) return '0 B';
    if (bytes >= 1024 * 1024 * 1024) return (bytes / (1024 * 1024 * 1024)).toFixed(2) + ' GB';
    if (bytes >= 1024 * 1024) return (bytes / (1024 * 1024)).toFixed(2) + ' MB';
    if (bytes >= 1024) return (bytes / 1024).toFixed(1) + ' KB';
    return bytes + ' B';
  }

  function renderSaveVersions(data) {
    if (!saveVersionsList) return;
    const versions = (data.versions || []).slice();
    const slotBase = data.slotName || currentSaveSlotBase || '';

    // Update hero banner statistics and action buttons
    const heroCountTag = document.getElementById('saveVersionsHeroCountTag');
    const heroTotalSize = document.getElementById('saveVersionsStatTotalSize');
    const heroLatestTime = document.getElementById('saveVersionsStatLatestTime');
    const btnHeroBackup = document.getElementById('btnSaveVersionsHeroBackup');
    const btnHeroFolder = document.getElementById('btnSaveVersionsHeroFolder');

    const totalBytes = versions.reduce((sum, v) => sum + (v.size || 0), 0);
    const mainVer = versions.find(v => v.isMain) || versions[0];
    const mainSize = mainVer ? (mainVer.size || 0) : 0;

    if (heroCountTag) {
      heroCountTag.textContent = window.formatSaveVersionsCount ? window.formatSaveVersionsCount(versions.length) : `${versions.length} версий`;
    }
    if (heroTotalSize) {
      heroTotalSize.textContent = formatBytesHuman(totalBytes);
    }
    if (heroLatestTime) {
      const latestVer = versions[0];
      heroLatestTime.textContent = latestVer ? (latestVer.mtimeFormatted || '—') : '—';
    }

    if (btnHeroBackup) {
      btnHeroBackup.onclick = () => handleBackupSave(slotBase);
    }
    if (btnHeroFolder) {
      btnHeroFolder.onclick = () => {
        fetch(`/api/saves/open_folder?slot=${encodeURIComponent(slotBase)}`).catch(() => { });
      };
    }

    if (versions.length === 0) {
      saveVersionsList.innerHTML = `
        <div style="padding: 48px 24px; text-align: center; background: rgba(255, 255, 255, 0.02); border: 1px dashed rgba(255, 255, 255, 0.1); border-radius: 14px;">
          <div style="font-size: 38px; margin-bottom: 12px;">🛡️</div>
          <div style="font-size: 15px; font-weight: 700; color: #fff; margin-bottom: 6px;">
            ${window.t ? window.t('saves.versions_empty_title', {}, 'Резервные копии не найдены') : 'Резервные копии не найдены'}
          </div>
          <div style="font-size: 13px; color: var(--text-dim); max-width: 440px; margin: 0 auto 16px auto; line-height: 1.5;">
            ${window.t ? window.t('saves.versions_empty_desc', {}, 'Для этого слота пока нет дополнительных файлов .ver0–.ver4. Игра создаст их при следующем сохранении.') : 'Для этого слота пока нет дополнительных файлов .ver0–.ver4. Игра создаст их при следующем сохранении.'}
          </div>
          <button type="button" class="btn-primary btn-backup-main" data-slot="${escapeHtml(slotBase)}" style="padding: 7px 16px; font-size: 12.5px; display: inline-flex; align-items: center; gap: 6px;">
            <span>📦</span> <span>${window.t ? window.t('saves.backup_btn', {}, 'Создать бэкап') : 'Создать бэкап'}</span>
          </button>
        </div>
      `;
      saveVersionsList.querySelectorAll('.btn-backup-main').forEach(btn => {
        btn.addEventListener('click', () => handleBackupSave(slotBase));
      });
      return;
    }

    function getRelativeTimeStr(timestamp) {
      if (!timestamp) return '';
      const diffSec = Math.floor((Date.now() - timestamp * 1000) / 1000);
      if (diffSec < 60) return window.t ? window.t('common.just_now', {}, 'Только что') : 'Только что';
      const diffMin = Math.floor(diffSec / 60);
      if (diffMin < 60) return window.t ? window.t('saves.time_min_ago', { count: diffMin }, `${diffMin} мин. назад`) : `${diffMin} мин. назад`;
      const diffHours = Math.floor(diffMin / 60);
      if (diffHours < 24) return window.t ? window.t('saves.time_hours_ago', { count: diffHours }, `${diffHours} ч. назад`) : `${diffHours} ч. назад`;
      const diffDays = Math.floor(diffHours / 24);
      if (diffDays < 30) return window.t ? window.t('saves.time_days_ago', { count: diffDays }, `${diffDays} дн. назад`) : `${diffDays} дн. назад`;
      return '';
    }

    function getDeltaBadge(vSize, baseSize) {
      if (!vSize || !baseSize || vSize === baseSize) {
        return `<span class="delta-badge zero" title="${window.t ? window.t('saves.versions_diff_size', {}, 'Разница:') : 'Разница:'} 0 B">0 B</span>`;
      }
      const diff = vSize - baseSize;
      const absDiff = Math.abs(diff);
      const fmt = formatBytesHuman(absDiff);
      if (diff > 0) {
        return `<span class="delta-badge pos" title="${window.t ? window.t('saves.versions_diff_size', {}, 'Разница:') : 'Разница:'} +${fmt}">+${fmt}</span>`;
      } else {
        return `<span class="delta-badge neg" title="${window.t ? window.t('saves.versions_diff_size', {}, 'Разница:') : 'Разница:'} -${fmt}">-${fmt}</span>`;
      }
    }

    saveVersionsList.innerHTML = versions.map((ver, idx) => {
      const isMain = Boolean(ver.isMain);
      const filename = ver.path ? ver.path.split(/[\\/]/).pop() : ver.name;
      const relTime = getRelativeTimeStr(ver.mtime);
      const deltaBadge = isMain ? '' : getDeltaBadge(ver.size, mainSize);
      const verTag = ver.versionTag || ver.version || (isMain ? 'active' : `ver${idx}`);

      let verLabel = '';
      if (isMain) {
        verLabel = window.t ? window.t('saves.versions_active_card_badge', {}, '⭐ ТЕКУЩАЯ АКТИВНАЯ ИГРА') : '⭐ ТЕКУЩАЯ АКТИВНАЯ ИГРА';
      } else {
        const verNum = (ver.versionIndex !== undefined && ver.versionIndex >= 0) ? ver.versionIndex : (verTag.replace(/^ver/i, '') || idx);
        const basePoint = window.t ? window.t('saves.versions_backup_point', { num: verNum }, `Резервная копия #${verNum}`) : `Резервная копия #${verNum}`;
        const extraTag = verNum == 0
          ? ` • <span style="opacity: 0.9;">${window.t ? window.t('saves.versions_latest_tag', {}, 'Свежая копия') : 'Свежая копия'}</span>`
          : (idx === versions.length - 1 ? ` • <span style="opacity: 0.75;">${window.t ? window.t('saves.versions_oldest_tag', {}, 'Ранняя копия') : 'Ранняя копия'}</span>` : '');
        verLabel = `${basePoint}${extraTag}`;
      }

      if (isMain) {
        return `
          <div class="save-version-card is-active-version">
            <div class="save-ver-timeline-indicator">
              <div class="save-ver-timeline-dot is-active" title="${window.t ? window.t('saves.version_active', {}, 'Активное сохранение') : 'Активное сохранение'}">⭐</div>
              <div class="save-ver-timeline-line"></div>
            </div>
            <div class="save-ver-card-body">
              <div class="save-ver-card-header">
                <div class="save-ver-title-group">
                  <span class="save-ver-card-tag is-active">
                    <span class="pulse-dot"></span>
                    <span>${verLabel}</span>
                  </span>
                  <span class="save-ver-filename" title="${escapeHtml(ver.path)}">${escapeHtml(filename)}</span>
                </div>
                <div class="save-ver-card-badges">
                  <span class="save-ver-status-pill is-active">
                    ${window.t ? window.t('saves.versions_status_active', {}, '🟢 Загружается игрой') : '🟢 Загружается игрой'}
                  </span>
                </div>
              </div>
              <div class="save-ver-meta-grid">
                <div class="save-ver-meta-cell">
                  <span class="meta-label">${window.t ? window.t('saves.versions_time_label', {}, 'Дата и время') : 'Дата и время'}</span>
                  <span class="meta-value">${escapeHtml(ver.mtimeFormatted || '')}</span>
                </div>
                <div class="save-ver-meta-cell">
                  <span class="meta-label">${window.t ? window.t('saves.versions_size_label', {}, 'Размер файла') : 'Размер файла'}</span>
                  <span class="meta-value">${escapeHtml(ver.sizeFormatted || '')}</span>
                </div>
                <div class="save-ver-meta-cell">
                  <span class="meta-label">${window.t ? window.t('saves.versions_status_label', {}, '🎮 Состояние') : '🎮 Состояние'}</span>
                  <span class="meta-value" style="color: #34d399;">${window.t ? window.t('saves.versions_primary_slot', {}, 'Основной слот игры') : 'Основной слот игры'}</span>
                </div>
                <div class="save-ver-meta-cell path-cell">
                  <span class="meta-label">${window.t ? window.t('saves.versions_path_label', {}, 'Расположение') : 'Расположение'}</span>
                  <span class="meta-value path-text" title="${escapeHtml(ver.path)}">${escapeHtml(ver.path)}</span>
                </div>
              </div>
              <div class="save-ver-card-footer">
                <div class="save-ver-footer-notice">
                  <span>${window.t ? window.t('saves.versions_active_card_desc', {}, 'Этот файл сейчас загружается игрой при продолжении слота') : 'Этот файл сейчас загружается игрой при продолжении слота'}</span>
                </div>
                <div class="save-ver-footer-actions">
                  <button type="button" class="btn-secondary btn-copy-ver-path" data-path="${escapeHtml(ver.path)}" title="${window.t ? window.t('saves.versions_copy_path', {}, 'Скопировать путь к файлу') : 'Скопировать путь к файлу'}" style="padding: 6px 12px; font-size: 11.5px; display: inline-flex; align-items: center; gap: 5px;">
                    <span>📋</span> <span>${window.t ? window.t('saves.versions_copy_path', {}, 'Скопировать путь') : 'Скопировать путь'}</span>
                  </button>
                  <button type="button" class="btn-secondary btn-backup-main" data-slot="${escapeHtml(slotBase)}" style="padding: 6px 12px; font-size: 11.5px; display: inline-flex; align-items: center; gap: 5px;">
                    <span>📦</span> <span>${window.t ? window.t('saves.backup_btn', {}, 'Создать бэкап') : 'Создать бэкап'}</span>
                  </button>
                </div>
              </div>
            </div>
          </div>
        `;
      } else {
        return `
          <div class="save-version-card is-backup-version">
            <div class="save-ver-timeline-indicator">
              <div class="save-ver-timeline-dot" title="${window.t ? window.t('saves.backup_snapshot', {}, 'Резервная копия') : 'Резервная копия'}">🕒</div>
              <div class="save-ver-timeline-line"></div>
            </div>
            <div class="save-ver-card-body">
              <div class="save-ver-card-header">
                <div class="save-ver-title-group">
                  <span class="save-ver-card-tag is-backup">
                    <span>🕒</span>
                    <span>${verLabel}</span>
                  </span>
                  <span class="save-ver-filename" title="${escapeHtml(ver.path)}">${escapeHtml(filename)}</span>
                </div>
                <div class="save-ver-card-badges">
                  ${relTime ? `<span class="save-ver-relative-time">(${relTime})</span>` : ''}
                </div>
              </div>
              <div class="save-ver-meta-grid">
                <div class="save-ver-meta-cell">
                  <span class="meta-label">${window.t ? window.t('saves.versions_time_label', {}, 'Дата и время') : 'Дата и время'}</span>
                  <span class="meta-value">${escapeHtml(ver.mtimeFormatted || '')}</span>
                </div>
                <div class="save-ver-meta-cell">
                  <span class="meta-label">${window.t ? window.t('saves.versions_size_label', {}, 'Размер файла') : 'Размер файла'}</span>
                  <span class="meta-value">${escapeHtml(ver.sizeFormatted || '')} ${deltaBadge}</span>
                </div>
                <div class="save-ver-meta-cell">
                  <span class="meta-label">${window.t ? window.t('saves.versions_point_type', {}, '🛡️ Тип точки') : '🛡️ Тип точки'}</span>
                  <span class="meta-value" style="color: #c084fc;">
                    ${window.t ? window.t('saves.versions_status_backup', {}, 'Авто-ротация (.ver)') : 'Авто-ротация (.ver)'}
                  </span>
                </div>
                <div class="save-ver-meta-cell path-cell">
                  <span class="meta-label">${window.t ? window.t('saves.versions_path_label', {}, 'Расположение') : 'Расположение'}</span>
                  <span class="meta-value path-text" title="${escapeHtml(ver.path)}">${escapeHtml(ver.path)}</span>
                </div>
              </div>
              <div class="save-ver-card-footer">
                <div class="save-ver-footer-notice">
                  <span>${window.t ? window.t('saves.versions_rollback_notice', {}, 'ℹ️ Перед откатом текущая игра автоматически сохранится в страховочную копию') : 'ℹ️ Перед откатом текущая игра автоматически сохранится в страховочную копию'}</span>
                </div>
                <div class="save-ver-footer-actions">
                  <button type="button" class="tool-btn btn-copy-ver-path" data-path="${escapeHtml(ver.path)}" title="${window.t ? window.t('saves.versions_copy_path', {}, 'Скопировать путь к файлу') : 'Скопировать путь к файлу'}" style="padding: 6px 9px;">
                    📋
                  </button>
                  <button type="button" class="tool-btn danger btn-delete-version" data-version="${escapeHtml(verTag)}" data-file="${escapeHtml(ver.path)}" title="${window.t ? window.t('saves.delete_version', {}, 'Удалить эту версию') : 'Удалить эту версию'}" style="padding: 6px 9px;">
                    🗑️
                  </button>
                  <button type="button" class="btn-primary btn-rollback-version" data-version="${escapeHtml(verTag)}" data-file="${escapeHtml(ver.path)}" style="padding: 6px 14px; font-size: 12px; font-weight: 600; display: inline-flex; align-items: center; gap: 6px;">
                    <span>⏪</span> <span>${window.t ? window.t('saves.versions_rollback_btn', {}, 'Откатить к этой версии') : 'Откатить к этой версии'}</span>
                  </button>
                </div>
              </div>
            </div>
          </div>
        `;
      }
    }).join('');

    // Bind Rollback button
    saveVersionsList.querySelectorAll('.btn-rollback-version').forEach(btn => {
      btn.addEventListener('click', () => {
        const verName = btn.dataset.version;
        const verFile = btn.dataset.file;
        showSaveConfirmModal({
          icon: '⏪',
          title: window.t ? window.t('saves.restore_version') : 'Восстановление версии',
          heading: `${window.t ? window.t('saves.restore_version') : 'Откат к версии'} ${verName}?`,
          text: window.t ? window.t('saves.restore_confirm', { version: verName }) : `Текущее активное сохранение будет автоматически заархивировано в страховочную копию перед откатом к версии ${verName}.`,
          confirmBtnText: window.t ? window.t('saves.restore_version') : 'Восстановить',
          onConfirm: async () => {
            try {
              const res = await fetch('/api/saves/restore_version', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                  slot_base: currentSaveSlotBase,
                  version_file: verFile
                })
              });
              const r = await res.json();
              if (r.success) {
                window.showToast(window.t ? window.t('saves.restore_success') : 'Версия успешно восстановлена!', 'success');
                triggerReloadSavesFolder();
                openSaveDetailsModal(currentSaveSlotBase);
              } else {
                window.customAlert(r.error || 'Ошибка восстановления');
              }
            } catch (err) {
              window.customAlert('Ошибка: ' + err);
            }
          }
        });
      });
    });

    // Bind Delete Version button
    saveVersionsList.querySelectorAll('.btn-delete-version').forEach(btn => {
      btn.addEventListener('click', () => {
        const verFile = btn.dataset.file;
        const filename = verFile.split(/[\\/]/).pop();
        showSaveConfirmModal({
          icon: '🗑️',
          title: window.t ? window.t('saves.delete_version') : 'Удаление версии',
          heading: `${window.t ? window.t('saves.delete_version') : 'Удалить версию'} ${filename}?`,
          text: window.t ? window.t('saves.delete_confirm', { name: filename }) : `Файл ${filename} будет безвозвратно удален с диска.`,
          confirmBtnText: window.t ? window.t('saves.delete_version') : 'Удалить',
          onConfirm: async () => {
            try {
              const res = await fetch('/api/saves/delete', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                  slot_base: currentSaveSlotBase,
                  target_file: verFile
                })
              });
              const r = await res.json();
              if (r.success) {
                window.showToast(window.t ? window.t('saves.delete_success', { count: r.deletedCount || 1 }) : 'Версия удалена', 'info');
                triggerReloadSavesFolder();
                openSaveDetailsModal(currentSaveSlotBase);
              } else {
                window.customAlert(r.error || 'Ошибка удаления');
              }
            } catch (err) {
              window.customAlert('Ошибка: ' + err);
            }
          }
        });
      });
    });

    // Bind Backup buttons
    saveVersionsList.querySelectorAll('.btn-backup-main').forEach(btn => {
      btn.addEventListener('click', () => {
        handleBackupSave(currentSaveSlotBase);
      });
    });

    // Bind Copy Path buttons
    saveVersionsList.querySelectorAll('.btn-copy-ver-path').forEach(btn => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        const p = btn.dataset.path;
        if (p && navigator.clipboard) {
          navigator.clipboard.writeText(p);
          window.showToast(window.t ? window.t('toast.path_copied', {}, 'Путь скопирован в буфер обмена') : 'Путь скопирован в буфер обмена', 'info');
        }
      });
    });
  }

  function renderSaveWorlds(data) {
    if (!saveWorldsGrid) return;
    const allWorlds = data.worlds || [];

    const applyWorldsFilterAndRender = () => {
      const q = (saveWorldsSearchInput ? saveWorldsSearchInput.value : '').trim().toLowerCase();
      const filterType = saveWorldsTypeFilter ? saveWorldsTypeFilter.value : 'all';
      const sortType = saveWorldsSortSelect ? saveWorldsSortSelect.value : 'default';

      let filtered = allWorlds.filter(w => {
        // Type filter
        if (filterType === 'residential' && w.category !== 'residential') return false;
        if (filterType === 'occupied' && (!w.occupiedCount || w.occupiedCount <= 0)) return false;
        if (filterType === 'vacation' && w.category !== 'vacation') return false;
        if (filterType === 'special' && w.category !== 'special') return false;

        // Search filter
        if (q) {
          const matchName = String(w.name || '').toLowerCase().includes(q);
          const matchDesc = String(w.description || '').toLowerCase().includes(q);
          const matchHh = (w.households || []).some(h => String(h.name || '').toLowerCase().includes(q));
          const matchLot = (w.lots || []).some(l =>
            String(l.name || '').toLowerCase().includes(q) ||
            String(l.householdName || '').toLowerCase().includes(q) ||
            String(l.description || '').toLowerCase().includes(q)
          );
          if (!matchName && !matchDesc && !matchHh && !matchLot) return false;
        }

        return true;
      });

      // Sorting
      if (sortType === 'lots_desc') {
        filtered.sort((a, b) => (b.lotsCount || (b.lots ? b.lots.length : 0)) - (a.lotsCount || (a.lots ? a.lots.length : 0)));
      } else if (sortType === 'residents_desc') {
        filtered.sort((a, b) => (b.residentsCount || 0) - (a.residentsCount || 0));
      } else if (sortType === 'name_asc') {
        filtered.sort((a, b) => String(a.name || '').localeCompare(String(b.name || '')));
      } else if (sortType === 'name_desc') {
        filtered.sort((a, b) => String(b.name || '').localeCompare(String(a.name || '')));
      }

      // Update badge
      if (saveWorldsTotalStat) {
        saveWorldsTotalStat.textContent = window.t
          ? window.t('saves.worlds_shown', { count: filtered.length, total: allWorlds.length }, `Показано городов: ${filtered.length} из ${allWorlds.length}`)
          : `Показано городов: ${filtered.length} из ${allWorlds.length}`;
      }

      if (filtered.length === 0) {
        saveWorldsGrid.innerHTML = `
          <div style="padding: 48px; text-align: center; color: var(--text-dim); font-size: 14px;">
            ${window.t ? window.t('saves.worlds_no_results', {}, 'Города или участки не найдены') : 'Города или участки не найдены'}
          </div>
        `;
        return;
      }

      saveWorldsGrid.innerHTML = filtered.map((w, wIdx) => {
        const cat = w.category || 'residential';
        let catLabel = 'Жилой';
        let catClass = 'residential';
        let worldIcon = '🏡';

        if (cat === 'vacation') {
          catLabel = window.t ? window.t('saves.worlds_type_vacation', {}, 'Отпуск') : 'Отпуск';
          catClass = 'vacation';
          worldIcon = '🏕️';
        } else if (cat === 'special') {
          catLabel = window.t ? window.t('saves.worlds_type_special', {}, 'Работа / Секретная') : 'Работа / Секретная';
          catClass = 'special';
          worldIcon = String(w.name || '').includes('Бизнес') ? '💼' : '🔮';
        } else {
          catLabel = window.t ? window.t('saves.worlds_type_residential', {}, 'Жилой') : 'Жилой';
          catClass = 'residential';
          worldIcon = '🏡';
        }

        const lots = w.lots || [];
        const lotsCount = lots.length || (w.lotsCount || 0);
        const hhsCount = w.households ? w.households.length : (w.occupiedCount || 0);
        const resCount = w.residentsCount || 0;

        const lotsLabel = window.t ? window.t('saves.worlds_stat_lots', { count: lotsCount }, `${lotsCount} уч.`) : `${lotsCount} уч.`;
        const hhsLabel = window.t ? window.t('saves.worlds_stat_households', { count: hhsCount }, `${hhsCount} сем.`) : `${hhsCount} сем.`;
        const resLabel = window.t ? window.t('saves.worlds_stat_sims', { count: resCount }, `${resCount} перс.`) : `${resCount} перс.`;

        // Lots table
        let lotsTableHtml = '';
        if (lots.length > 0) {
          const rowsHtml = lots.map((lot, lIdx) => {
            const isOcc = Boolean(lot.isOccupied);
            const isRes = Boolean(lot.isResidential);
            const hhName = lot.householdName || '';
            const isPlayed = Boolean(lot.isPlayed);

            let rowIcon = isOcc ? '🏡' : (isRes ? '🏠' : '🏛️');
            let iconClass = isOcc ? 'occupied' : (isRes ? 'empty' : 'community');

            let lotTypeLabel = isRes
              ? (window.t ? window.t('saves.worlds_lot_type_residential', {}, 'Жилой') : 'Жилой')
              : (window.t ? window.t('saves.worlds_lot_type_community', {}, 'Общественный') : 'Общественный');
            let lotTypeClass = isRes ? 'residential' : 'community';

            const membersCount = lot.membersCount || 0;
            const membersLabel = window.t ? window.t('card.household_members', { count: membersCount }, `${membersCount} перс.`) : `${membersCount} перс.`;

            let familyStatusHtml = '';
            if (isOcc) {
              familyStatusHtml = `
                <div class="save-lot-family-cell">
                  <span class="save-lot-family-name">👨‍👩‍👧‍👦 ${escapeHtml(hhName)}</span>
                  <span class="save-lot-family-count">(${escapeHtml(membersLabel)})</span>
                  ${isPlayed ? `<span class="save-hh-badge played" style="font-size: 10px; padding: 1px 5px; margin-left: 4px;">⭐</span>` : ''}
                </div>
              `;
            } else if (isRes) {
              familyStatusHtml = `<span class="save-lot-empty-pill home">⚪ ${window.t ? window.t('saves.worlds_lot_empty_home', {}, 'Пустой дом (свободен)') : 'Пустой дом (свободен)'}</span>`;
            } else {
              familyStatusHtml = `<span class="save-lot-empty-pill community">🏛️ ${window.t ? window.t('saves.worlds_lot_empty_community', {}, 'Общественное заведение') : 'Общественное заведение'}</span>`;
            }

            const bedBathBadge = (lot.beds || lot.baths)
              ? `<span class="save-lot-bed-bath-badge">${lot.beds ? `🛏️ ${lot.beds}` : ''} ${lot.baths ? `🛁 ${lot.baths}` : ''}</span>`
              : '';

            const descHtml = lot.description
              ? `<span class="save-lot-desc-text" title="${escapeHtml(lot.description)}">${escapeHtml(lot.description)}</span>`
              : `<span class="save-lot-desc-empty">—</span>`;

            const detailTargetId = `lot-detail-${wIdx}-${lIdx}`;
            const expandTooltip = window.t ? window.t('saves.worlds_lot_expand_tooltip', {}, 'Нажмите, чтобы развернуть подробности и превью') : 'Нажмите, чтобы развернуть подробности и превью';

            // Left column: preview thumbnail if available in save, otherwise lot type icon
            const thumbHtml = (lot.hasThumb && lot.thumbUrl)
              ? `
                <div class="save-lot-thumb-wrap" data-lot-target="${detailTargetId}" title="${escapeHtml(expandTooltip)}">
                  <img src="${lot.thumbUrl}" class="save-lot-thumb-img" alt="${escapeHtml(lot.name || '')}" loading="lazy" onerror="this.closest('.save-lot-thumb-wrap').outerHTML='<div class=\\'save-lot-icon-cell ${iconClass}\\'><span>${rowIcon}</span></div>'">
                </div>
              `
              : `
                <div class="save-lot-icon-cell ${iconClass}" data-lot-target="${detailTargetId}" style="cursor: pointer;" title="${escapeHtml(expandTooltip)}">
                  <span>${rowIcon}</span>
                </div>
              `;

            // Lot name with clickable interactive title and expand chevron
            const lotNameHtml = `
              <div class="save-lot-name-cell">
                <div class="save-lot-name-clickable" data-lot-target="${detailTargetId}" title="${escapeHtml(expandTooltip)}">
                  <span class="save-lot-expand-chevron">▶</span>
                  <span class="save-lot-name-title">${escapeHtml(lot.name || '—')}</span>
                </div>
                ${bedBathBadge}
              </div>
            `;

            // Enlarged image in expanded view
            const enlargedImgHtml = (lot.hasThumb && (lot.fullImageUrl || lot.thumbUrl))
              ? `
                <div class="save-lot-enlarged-thumb-wrap is-clickable" data-zoom-url="${escapeHtml(lot.fullImageUrl || lot.thumbUrl)}" data-zoom-title="${escapeHtml(lot.name || '')}" title="${window.t ? window.t('saves.worlds_zoom_tooltip', {}, 'Нажмите для полноэкранного просмотра') : 'Нажмите для полноэкранного просмотра'}">
                  <img src="${lot.fullImageUrl || lot.thumbUrl}" class="save-lot-enlarged-img" loading="lazy" alt="${escapeHtml(lot.name || '')}">
                  <div class="save-lot-zoom-badge"><span>🔍</span> ${window.t ? window.t('saves.worlds_click_to_zoom', {}, 'Увеличить') : 'Увеличить'}</div>
                </div>
              `
              : `
                <div class="save-lot-enlarged-thumb-wrap is-placeholder">
                  <div class="save-lot-enlarged-placeholder-icon">${rowIcon}</div>
                  <div class="save-lot-enlarged-placeholder-label">${escapeHtml(lotTypeLabel)}</div>
                </div>
              `;

            // Expandable detail row
            const detailRowHtml = `
              <tr class="save-lot-detail-row" id="${detailTargetId}" style="display: none;">
                <td colspan="5" class="save-lot-detail-cell">
                  <div class="save-lot-expanded-card">
                    <div class="save-lot-expanded-media">
                      ${enlargedImgHtml}
                    </div>
                    <div class="save-lot-expanded-info">
                      <div class="save-lot-expanded-top">
                        <div class="save-lot-expanded-title-group">
                          <span class="save-lot-expanded-name">${escapeHtml(lot.name || '—')}</span>
                          <span class="save-lot-type-badge ${lotTypeClass}">${escapeHtml(lotTypeLabel)}</span>
                          ${bedBathBadge}
                        </div>
                        <div class="save-lot-expanded-meta-tags">
                          <span class="save-lot-meta-tag zone-id">📍 Zone ID: ${escapeHtml(lot.zoneId || '—')}</span>
                          ${isOcc
                ? `<span class="save-lot-meta-tag hh">👨‍👩‍👧‍👦 ${escapeHtml(hhName)} (${escapeHtml(membersLabel)})</span>`
                : (isRes ? `<span class="save-lot-meta-tag vacant">⚪ ${window.t ? window.t('saves.worlds_lot_empty_home', {}, 'Пустой дом (свободен)') : 'Пустой дом (свободен)'}</span>` : `<span class="save-lot-meta-tag community">🏛️ ${window.t ? window.t('saves.worlds_lot_empty_community', {}, 'Общественное заведение') : 'Общественное заведение'}</span>`)
              }
                        </div>
                      </div>
                      <div class="save-lot-expanded-desc-section">
                        <div class="save-lot-desc-section-title">
                          <span>📝</span>
                          <span>${window.t ? window.t('saves.worlds_detail_description', {}, 'Полное описание / Автор') : 'Полное описание / Автор'}</span>
                        </div>
                        <div class="save-lot-expanded-desc-content ${lot.description ? '' : 'is-empty'}">
                          ${lot.description ? escapeHtml(lot.description) : `<span class="save-lot-desc-empty">${window.t ? window.t('saves.worlds_lot_no_desc', {}, 'Описание участка отсутствует') : 'Описание участка отсутствует'}</span>`}
                        </div>
                      </div>
                    </div>
                  </div>
                </td>
              </tr>
            `;

            return `
              <tr class="save-lot-main-row ${isOcc ? 'is-occupied' : 'is-vacant'}">
                <td style="text-align: center; width: 56px; padding: 6px 8px;">
                  ${thumbHtml}
                </td>
                <td style="font-weight: 600;">
                  ${lotNameHtml}
                </td>
                <td>
                  <span class="save-lot-type-badge ${lotTypeClass}">${escapeHtml(lotTypeLabel)}</span>
                </td>
                <td>
                  ${familyStatusHtml}
                </td>
                <td>
                  ${descHtml}
                </td>
              </tr>
              ${detailRowHtml}
            `;
          }).join('');

          lotsTableHtml = `
            <div class="save-world-table-wrap">
              <table class="save-world-table">
                <thead>
                  <tr>
                    <th style="width: 56px; text-align: center;">${window.t ? window.t('saves.worlds_th_preview', {}, 'Превью') : 'Превью'}</th>
                    <th>${window.t ? window.t('saves.worlds_th_lot_name', {}, 'Название участка') : 'Название участка'}</th>
                    <th style="width: 130px;">${window.t ? window.t('saves.worlds_th_lot_type', {}, 'Тип участка') : 'Тип участка'}</th>
                    <th>${window.t ? window.t('saves.worlds_th_household', {}, 'Проживающая семья / Статус') : 'Проживающая семья / Статус'}</th>
                    <th>${window.t ? window.t('saves.worlds_th_description', {}, 'Описание / Создатель') : 'Описание / Создатель'}</th>
                  </tr>
                </thead>
                <tbody>
                  ${rowsHtml}
                </tbody>
              </table>
            </div>
          `;
        } else {
          lotsTableHtml = `
            <div style="color: var(--text-dim); font-size: 12.5px; padding: 12px 0;">
              ${window.t ? window.t('saves.worlds_empty_world', {}, 'В этом мире пока нет участков') : 'В этом мире пока нет участков'}
            </div>
          `;
        }

        const itemClass = `save-world-item ${catClass}`;

        return `
          <div class="${itemClass}" data-world-id="${escapeHtml(w.worldId || String(wIdx))}">
            <div class="save-world-item-header">
              <div class="save-world-header-left">
                <span class="save-world-chevron">▶</span>
                <span class="save-world-header-icon ${catClass}">${worldIcon}</span>
                <span class="save-world-name" title="${escapeHtml(w.name)}">${escapeHtml(w.name)}</span>
                <div class="save-world-badges-wrap">
                  <span class="save-world-cat-badge ${catClass}">${escapeHtml(catLabel)}</span>
                </div>
              </div>
              <div class="save-world-header-right">
                <span class="save-world-stat-pill" title="Количество участков">🏡 ${escapeHtml(lotsLabel)}</span>
                <span class="save-world-stat-pill households" title="Жилые семьи">👨‍👩‍👧‍👦 ${escapeHtml(hhsLabel)}</span>
                <span class="save-world-stat-pill residents" title="Количество симов">👥 ${escapeHtml(resLabel)}</span>
              </div>
            </div>
            <div class="save-world-item-body">
              ${w.description ? `<div class="save-world-bio-quote" title="${escapeHtml(w.description)}">“${escapeHtml(w.description)}”</div>` : ''}
              ${lotsTableHtml}
            </div>
          </div>
        `;
      }).join('');

      // Wire up accordion click toggles
      const rows = saveWorldsGrid.querySelectorAll('.save-world-item');
      rows.forEach(row => {
        const header = row.querySelector('.save-world-item-header');
        if (header) {
          header.onclick = () => {
            row.classList.toggle('is-expanded');
          };
        }
      });

      // Wire up lot expand/collapse toggles
      saveWorldsGrid.querySelectorAll('.save-lot-name-clickable, .save-lot-thumb-wrap, .save-lot-icon-cell[data-lot-target]').forEach(trigger => {
        trigger.addEventListener('click', (e) => {
          e.stopPropagation();
          const targetId = trigger.dataset.lotTarget;
          if (!targetId) return;
          const detailRow = document.getElementById(targetId);
          if (!detailRow) return;
          const mainRow = trigger.closest('tr.save-lot-main-row');
          const isExpanded = detailRow.style.display !== 'none';
          if (isExpanded) {
            detailRow.style.display = 'none';
            if (mainRow) mainRow.classList.remove('is-expanded-lot');
            const chevron = mainRow ? mainRow.querySelector('.save-lot-expand-chevron') : null;
            if (chevron) chevron.textContent = '▶';
          } else {
            detailRow.style.display = 'table-row';
            if (mainRow) mainRow.classList.add('is-expanded-lot');
            const chevron = mainRow ? mainRow.querySelector('.save-lot-expand-chevron') : null;
            if (chevron) chevron.textContent = '▼';
          }
        });
      });

      // Wire up enlarged image zoom modals
      saveWorldsGrid.querySelectorAll('.save-lot-enlarged-thumb-wrap.is-clickable').forEach(el => {
        el.addEventListener('click', (e) => {
          e.stopPropagation();
          const zoomUrl = el.dataset.zoomUrl;
          const zoomTitle = el.dataset.zoomTitle || 'Lot Preview';
          if (zoomUrl) {
            if (typeof window.openHouseholdZoomModal === 'function') {
              window.openHouseholdZoomModal(zoomUrl, zoomTitle);
            } else if (typeof openHouseholdZoomModal === 'function') {
              openHouseholdZoomModal(zoomUrl, zoomTitle);
            }
          }
        });
      });

      // If active search query, expand matching worlds and matching lots automatically
      if (q) {
        rows.forEach(row => {
          row.classList.add('is-expanded');
          row.querySelectorAll('.save-lot-main-row').forEach(mr => {
            const clicker = mr.querySelector('.save-lot-name-clickable');
            if (!clicker) return;
            const tId = clicker.dataset.lotTarget;
            const dr = tId ? document.getElementById(tId) : null;
            const textMatch = mr.textContent.toLowerCase().includes(q) || (dr && dr.textContent.toLowerCase().includes(q));
            if (textMatch && dr) {
              dr.style.display = 'table-row';
              mr.classList.add('is-expanded-lot');
              const ch = mr.querySelector('.save-lot-expand-chevron');
              if (ch) ch.textContent = '▼';
            }
          });
        });
      }
    };

    if (saveWorldsSearchInput) {
      saveWorldsSearchInput.value = '';
      saveWorldsSearchInput.oninput = applyWorldsFilterAndRender;
    }
    if (saveWorldsTypeFilter) {
      saveWorldsTypeFilter.value = 'all';
      saveWorldsTypeFilter.onchange = applyWorldsFilterAndRender;
    }
    if (saveWorldsSortSelect) {
      saveWorldsSortSelect.value = 'default';
      saveWorldsSortSelect.onchange = applyWorldsFilterAndRender;
    }

    applyWorldsFilterAndRender();
  }

  async function handleBackupSave(slotBase) {
    if (!slotBase) slotBase = currentSaveSlotBase;
    if (!slotBase) return;
    const defaultName = `${slotBase}_backup_${new Date().toISOString().slice(0, 10).replace(/-/g, '')}.zip`;
    let chosenPath = null;
    if (window.electronAPI && window.electronAPI.saveFile) {
      chosenPath = await window.electronAPI.saveFile({
        title: window.t ? window.t('saves.backup_dialog_title') : 'Сохранить резервную копию сохранения',
        defaultPath: defaultName,
        filters: [{ name: 'ZIP Archives', extensions: ['zip'] }]
      });
      if (!chosenPath) return; // user cancelled dialog
    }

    try {
      const res = await fetch('/api/saves/backup', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ slot_base: slotBase, backup_path: chosenPath })
      });
      const result = await res.json();
      if (result.success) {
        const savedPath = result.backup_path || result.destPath || result.path || chosenPath || '';
        window.showToast(window.t ? window.t('saves.backup_success', { path: savedPath }) : `Бэкап сохранен: ${savedPath}`, 'success');
      } else {
        window.customAlert(result.error || 'Ошибка создания бэкапа');
      }
    } catch (e) {
      window.customAlert('Ошибка: ' + e);
    }
  }

  function showSaveConfirmModal({ icon, title, heading, text, confirmBtnText, onConfirm, checkbox }) {
    if (!saveActionConfirmModal) return;
    if (saveConfirmIcon) saveConfirmIcon.textContent = icon || '⚠️';
    if (saveConfirmTitle) saveConfirmTitle.textContent = title || (window.t ? window.t('app.confirm') : 'Подтверждение');
    if (saveConfirmHeading) saveConfirmHeading.textContent = heading || '';
    if (saveConfirmText) saveConfirmText.textContent = text || '';
    if (btnExecuteSaveConfirm) btnExecuteSaveConfirm.textContent = confirmBtnText || 'Выполнить';

    const chkWrap = document.getElementById('saveConfirmCheckboxWrap');
    const chkInput = document.getElementById('saveConfirmCheckbox');
    const chkLabel = document.getElementById('saveConfirmCheckboxLabel');
    if (chkWrap && chkInput && chkLabel) {
      if (checkbox && checkbox.label) {
        chkWrap.style.display = 'flex';
        chkInput.checked = (checkbox.defaultChecked !== undefined) ? Boolean(checkbox.defaultChecked) : true;
        chkLabel.textContent = checkbox.label;
      } else {
        chkWrap.style.display = 'none';
      }
    }

    pendingSaveConfirmAction = onConfirm;
    saveActionConfirmModal.style.display = 'flex';
  }

  function closeSaveConfirmModal() {
    if (saveActionConfirmModal) saveActionConfirmModal.style.display = 'none';
    pendingSaveConfirmAction = null;
  }

  function initSavesManagerDOM() {
    if (isSavesDomInitialized) return;

    saveModal = document.getElementById('saveModal');
    if (!saveModal) return;

    isSavesDomInitialized = true;

    saveModalTitle = document.getElementById('saveModalTitle');
    saveModalSubtitle = document.getElementById('saveModalSubtitle');
    btnSaveModalBackup = document.getElementById('btnSaveModalBackup');
    btnSaveModalOpenFolder = document.getElementById('btnSaveModalOpenFolder');
    btnSaveModalDelete = document.getElementById('btnSaveModalDelete');
    btnSaveModalRefresh = document.getElementById('btnSaveModalRefresh');
    btnSaveModalMaximize = document.getElementById('btnSaveModalMaximize');
    btnCloseSaveModal = document.getElementById('btnCloseSaveModal');
    saveModalLoading = document.getElementById('saveModalLoading');

    btnSaveTabOverview = document.getElementById('btnSaveTabOverview');
    btnSaveTabCc = document.getElementById('btnSaveTabCc');
    btnSaveTabHouseholds = document.getElementById('btnSaveTabHouseholds');
    btnSaveTabGenealogy = document.getElementById('btnSaveTabGenealogy');
    btnSaveTabVersions = document.getElementById('btnSaveTabVersions');
    btnSaveTabWorlds = document.getElementById('btnSaveTabWorlds');
    btnSaveTabTextures = document.getElementById('btnSaveTabTextures');

    saveCcCountBadge = document.getElementById('saveCcCountBadge');
    saveHouseholdsCountBadge = document.getElementById('saveHouseholdsCountBadge');
    saveGenealogyCountBadge = document.getElementById('saveGenealogyCountBadge');
    saveVersionsCountBadge = document.getElementById('saveVersionsCountBadge');
    saveWorldsCountBadge = document.getElementById('saveWorldsCountBadge');
    saveTexturesCountBadge = document.getElementById('saveTexturesCountBadge');

    savePaneOverview = document.getElementById('savePaneOverview');
    savePaneCc = document.getElementById('savePaneCc');
    savePaneHouseholds = document.getElementById('savePaneHouseholds');
    savePaneGenealogy = document.getElementById('savePaneGenealogy');
    savePaneVersions = document.getElementById('savePaneVersions');
    savePaneWorlds = document.getElementById('savePaneWorlds');
    savePaneTextures = document.getElementById('savePaneTextures');

    saveCcSearchInput = document.getElementById('saveCcSearchInput');
    saveCcTypeFilter = document.getElementById('saveCcTypeFilter');
    saveCcStatusFilter = document.getElementById('saveCcStatusFilter');
    saveCcTotalStat = document.getElementById('saveCcTotalStat');
    saveCcTableWrapper = document.getElementById('saveCcTableWrapper');

    saveHouseholdsSearchInput = document.getElementById('saveHouseholdsSearchInput');
    saveHouseholdFilterSelect = document.getElementById('saveHouseholdFilterSelect');
    saveHouseholdSortSelect = document.getElementById('saveHouseholdSortSelect');
    saveHouseholdsTotalStat = document.getElementById('saveHouseholdsTotalStat');
    saveHouseholdsGrid = document.getElementById('saveHouseholdsGrid');

    saveVersionsList = document.getElementById('saveVersionsList');
    saveWorldsGrid = document.getElementById('saveWorldsGrid');
    saveWorldsSearchInput = document.getElementById('saveWorldsSearchInput');
    saveWorldsTypeFilter = document.getElementById('saveWorldsTypeFilter');
    saveWorldsSortSelect = document.getElementById('saveWorldsSortSelect');
    saveWorldsTotalStat = document.getElementById('saveWorldsTotalStat');

    saveTexturesSearchInput = document.getElementById('saveTexturesSearchInput');
    saveTexturesFilterSelect = document.getElementById('saveTexturesFilterSelect');
    saveTexturesTotalStat = document.getElementById('saveTexturesTotalStat');
    saveTexturesGrid = document.getElementById('saveTexturesGrid');
    saveTexturesModeToggle = document.getElementById('saveTexturesModeToggle');
    btnSaveTexturesModeView = document.getElementById('btnSaveTexturesModeView');
    btnSaveTexturesModeEdit = document.getElementById('btnSaveTexturesModeEdit');
    saveTexturesBatchActions = document.getElementById('saveTexturesBatchActions');
    btnSaveTexturesSelectAll = document.getElementById('btnSaveTexturesSelectAll');
    btnSaveTexturesDeselectAll = document.getElementById('btnSaveTexturesDeselectAll');
    btnSaveTexturesDeleteSelected = document.getElementById('btnSaveTexturesDeleteSelected');
    saveTexturesSelectedCount = document.getElementById('saveTexturesSelectedCount');

    saveContextMenu = document.getElementById('saveContextMenu');
    ctxSaveOpenLocation = document.getElementById('ctxSaveOpenLocation');
    ctxSaveExport = document.getElementById('ctxSaveExport');
    ctxSaveDelete = document.getElementById('ctxSaveDelete');

    saveActionConfirmModal = document.getElementById('saveActionConfirmModal');
    saveConfirmIcon = document.getElementById('saveConfirmIcon');
    saveConfirmTitle = document.getElementById('saveConfirmTitle');
    saveConfirmHeading = document.getElementById('saveConfirmHeading');
    saveConfirmText = document.getElementById('saveConfirmText');
    btnCloseSaveConfirmModal = document.getElementById('btnCloseSaveConfirmModal');
    btnCancelSaveConfirm = document.getElementById('btnCancelSaveConfirm');
    btnExecuteSaveConfirm = document.getElementById('btnExecuteSaveConfirm');

    if (btnCloseSaveModal) btnCloseSaveModal.addEventListener('click', closeSaveModal);
    if (btnSaveModalMaximize) btnSaveModalMaximize.addEventListener('click', () => {
      const isMax = saveModal ? saveModal.classList.contains('is-maximized') : false;
      setSaveModalMaximized(!isMax);
    });
    if (btnSaveModalBackup) btnSaveModalBackup.addEventListener('click', () => {
      handleBackupSave(currentSaveSlotBase);
    });
    if (btnSaveModalOpenFolder) btnSaveModalOpenFolder.addEventListener('click', () => {
      fetch(`/api/saves/open_folder?slot=${encodeURIComponent(currentSaveSlotBase || '')}`);
    });
    if (btnSaveModalDelete) btnSaveModalDelete.addEventListener('click', () => {
      if (!currentSaveSlotBase) return;
      showSaveConfirmModal({
        icon: '🗑️',
        title: window.t ? window.t('saves.delete_save') : 'Удаление сохранения',
        heading: `${window.t ? window.t('saves.delete_save') : 'Удалить сохранение'} ${currentSaveSlotBase}?`,
        text: window.t ? window.t('saves.delete_confirm', { name: currentSaveSlotBase }) : `Все файлы сохранения (основной и резервные версии) будут удалены.`,
        confirmBtnText: window.t ? window.t('saves.delete_save') : 'Удалить сохранение',
        onConfirm: async () => {
          try {
            const res = await fetch('/api/saves/delete', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ slot_base: currentSaveSlotBase })
            });
            const r = await res.json();
            if (r.success) {
              window.showToast(window.t ? window.t('saves.delete_success', { count: r.deletedCount || 1 }) : 'Сохранение удалено', 'info');
              closeSaveModal();
              triggerReloadSavesFolder();
            } else {
              window.customAlert(r.error || 'Ошибка удаления');
            }
          } catch (e) {
            window.customAlert('Ошибка: ' + e);
          }
        }
      });
    });
    if (btnSaveModalRefresh) btnSaveModalRefresh.addEventListener('click', async () => {
      if (currentSaveSlotBase) {
        const refreshIcon = btnSaveModalRefresh.querySelector('.save-refresh-icon');
        if (refreshIcon) refreshIcon.classList.add('is-spinning');
        try {
          await openSaveDetailsModal(currentSaveSlotBase, currentSavePath, true);
          if (typeof window.showToast === 'function') {
            window.showToast(window.t ? window.t('saves.refreshed', {}, 'Данные сохранения обновлены!') : 'Данные сохранения обновлены!', 'info');
          }
        } finally {
          if (refreshIcon) refreshIcon.classList.remove('is-spinning');
        }
      }
    });

    // Tab switcher buttons
    if (btnSaveTabOverview) btnSaveTabOverview.addEventListener('click', () => switchSaveTab('overview'));
    if (btnSaveTabCc) btnSaveTabCc.addEventListener('click', () => switchSaveTab('cc'));
    if (btnSaveTabHouseholds) btnSaveTabHouseholds.addEventListener('click', () => switchSaveTab('households'));
    if (btnSaveTabGenealogy) btnSaveTabGenealogy.addEventListener('click', () => switchSaveTab('genealogy'));
    if (btnSaveTabVersions) btnSaveTabVersions.addEventListener('click', () => switchSaveTab('versions'));
    if (btnSaveTabWorlds) btnSaveTabWorlds.addEventListener('click', () => switchSaveTab('worlds'));
    if (btnSaveTabTextures) btnSaveTabTextures.addEventListener('click', () => {
      switchSaveTab('textures');
      setSaveTexturesEditMode(false);
      if (currentSaveTextures.length === 0 && currentSaveSlotBase) {
        loadSaveCustomTextures(currentSaveSlotBase);
      }
    });

    if (saveTexturesSearchInput) {
      saveTexturesSearchInput.oninput = (e) => {
        saveTexturesSearchQuery = (e.target.value || '').trim();
        renderSaveTextures();
      };
    }

    if (saveTexturesFilterSelect) {
      saveTexturesFilterSelect.onchange = (e) => {
        saveTexturesTypeFilter = e.target.value;
        renderSaveTextures();
      };
    }

    if (btnSaveTexturesModeView) {
      btnSaveTexturesModeView.addEventListener('click', () => setSaveTexturesEditMode(false));
    }
    if (btnSaveTexturesModeEdit) {
      btnSaveTexturesModeEdit.addEventListener('click', () => setSaveTexturesEditMode(true));
    }
    if (btnSaveTexturesSelectAll) {
      btnSaveTexturesSelectAll.addEventListener('click', handleSelectAllSaveTextures);
    }
    if (btnSaveTexturesDeselectAll) {
      btnSaveTexturesDeselectAll.addEventListener('click', handleDeselectAllSaveTextures);
    }
    if (btnSaveTexturesDeleteSelected) {
      btnSaveTexturesDeleteSelected.addEventListener('click', handleDeleteSelectedSaveTextures);
    }

    if (ctxSaveOpenLocation) {
      ctxSaveOpenLocation.addEventListener('click', () => {
        closeSaveContextMenu();
        if (!currentSaveContext || !currentSaveContext.slotBase) return;
        fetch(`/api/saves/open_folder?slot=${encodeURIComponent(currentSaveContext.slotBase)}`);
      });
    }

    if (ctxSaveExport) {
      ctxSaveExport.addEventListener('click', async () => {
        closeSaveContextMenu();
        if (!currentSaveContext || !currentSaveContext.slotBase) return;
        await handleExportSaveFile(currentSaveContext.slotBase);
      });
    }

    if (ctxSaveDelete) {
      ctxSaveDelete.addEventListener('click', () => {
        closeSaveContextMenu();
        if (!currentSaveContext || !currentSaveContext.slotBase) return;
        const slotBase = currentSaveContext.slotBase;
        showSaveConfirmModal({
          icon: '🗑️',
          title: window.t ? window.t('saves.delete_save') : 'Удаление сохранения',
          heading: `${window.t ? window.t('saves.delete_save') : 'Удалить сохранение'} ${slotBase}?`,
          text: window.t ? window.t('saves.delete_confirm', { name: slotBase }) : `Все файлы сохранения (основной и резервные версии) будут удалены.`,
          confirmBtnText: window.t ? window.t('saves.delete_save') : 'Удалить сохранение',
          onConfirm: async () => {
            try {
              const res = await fetch('/api/saves/delete', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ slot_base: slotBase })
              });
              const r = await res.json();
              if (r.success) {
                window.showToast(window.t ? window.t('saves.delete_success', { count: r.deletedCount || 1 }) : 'Сохранение удалено', 'info');
                triggerReloadSavesFolder();
              } else {
                window.customAlert(r.error || 'Ошибка удаления');
              }
            } catch (e) {
              window.customAlert('Ошибка: ' + e);
            }
          }
        });
      });
    }

    // Confirm modal buttons
    if (btnCloseSaveConfirmModal) btnCloseSaveConfirmModal.addEventListener('click', closeSaveConfirmModal);
    if (btnCancelSaveConfirm) btnCancelSaveConfirm.addEventListener('click', closeSaveConfirmModal);
    if (btnExecuteSaveConfirm) btnExecuteSaveConfirm.addEventListener('click', () => {
      if (typeof pendingSaveConfirmAction === 'function') {
        const act = pendingSaveConfirmAction;
        const chk = document.getElementById('saveConfirmCheckbox');
        const createBackup = chk ? chk.checked : true;
        closeSaveConfirmModal();
        act(createBackup);
      } else {
        closeSaveConfirmModal();
      }
    });
  }

  // --- Save Context Menu & Export Handlers ---
  function openSaveContextMenu(e, pkg) {
    if (!isSavesDomInitialized) initSavesManagerDOM();
    if (!saveContextMenu) return;
    const slotBase = pkg.slotBase || pkg.slot_base || (pkg.name ? pkg.name.replace(/\.save.*$/i, '') : '');
    const slotTitle = pkg.saveTitle || pkg.title || slotBase;
    currentSaveContext = {
      slotBase: slotBase,
      mainFile: pkg.mainFile ? pkg.mainFile.path : null,
      title: slotTitle
    };

    saveContextMenu.removeAttribute('hidden');
    saveContextMenu.style.display = 'block';

    const menuWidth = 220;
    const menuHeight = 140;
    let x = e ? e.clientX : 100;
    let y = e ? e.clientY : 100;
    if (x + menuWidth > window.innerWidth) x = Math.max(10, window.innerWidth - menuWidth - 10);
    if (y + menuHeight > window.innerHeight) y = Math.max(10, window.innerHeight - menuHeight - 10);

    saveContextMenu.style.left = `${x}px`;
    saveContextMenu.style.top = `${y}px`;
  }

  function closeSaveContextMenu() {
    if (saveContextMenu) {
      saveContextMenu.style.display = 'none';
      saveContextMenu.setAttribute('hidden', '');
    }
  }

  document.addEventListener('click', (e) => {
    if (saveContextMenu && !saveContextMenu.contains(e.target)) {
      closeSaveContextMenu();
    }
  });

  async function handleExportSaveFile(slotBase) {
    if (!slotBase) return;
    const defaultName = slotBase.toLowerCase().endsWith('.save') ? slotBase : `${slotBase}.save`;
    let chosenPath = null;
    if (window.electronAPI && typeof window.electronAPI.saveFile === 'function') {
      chosenPath = await window.electronAPI.saveFile({
        title: window.t ? window.t('saves.ctx_export') : 'Сохранить Save',
        defaultPath: defaultName,
        filters: [{ name: 'The Sims 4 Save (*.save)', extensions: ['save'] }]
      });
      if (!chosenPath) return; // user cancelled
    }

    try {
      const res = await fetch('/api/saves/export_file', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ slot_base: slotBase, dest_path: chosenPath })
      });
      const r = await res.json();
      if (r.success) {
        window.showToast(window.t ? window.t('saves.save_export_success', { path: r.destPath || r.fileName }) : `Сохранение успешно сохранено: ${r.fileName || r.destPath}`, 'success');
      } else if (!r.canceled) {
        window.customAlert(r.error || 'Ошибка экспорта сохранения');
      }
    } catch (e) {
      window.customAlert('Ошибка: ' + e);
    }
  }

  // --- Custom In-Game Textures & Photos Logic ---
  function setSaveTexturesEditMode(editMode) {
    saveTexturesEditMode = Boolean(editMode);
    if (!saveTexturesEditMode) {
      saveTexturesSelectedKeys.clear();
    }
    if (btnSaveTexturesModeView) btnSaveTexturesModeView.classList.toggle('active', !saveTexturesEditMode);
    if (btnSaveTexturesModeEdit) btnSaveTexturesModeEdit.classList.toggle('active', saveTexturesEditMode);
    if (saveTexturesBatchActions) saveTexturesBatchActions.style.display = saveTexturesEditMode ? 'flex' : 'none';
    if (saveTexturesGrid) saveTexturesGrid.classList.toggle('is-edit-mode', saveTexturesEditMode);
    updateSaveTexturesBatchToolbar();
    updateSaveTexturesCardsSelectionUI();
  }

  function updateSaveTexturesBatchToolbar() {
    const count = saveTexturesSelectedKeys.size;
    if (saveTexturesSelectedCount) {
      saveTexturesSelectedCount.textContent = String(count);
    }
    if (btnSaveTexturesDeleteSelected) {
      btnSaveTexturesDeleteSelected.disabled = (count === 0);
      btnSaveTexturesDeleteSelected.style.opacity = (count === 0) ? '0.5' : '1';
      btnSaveTexturesDeleteSelected.style.cursor = (count === 0) ? 'not-allowed' : 'pointer';
    }
  }

  function updateSaveTexturesCardsSelectionUI() {
    if (!saveTexturesGrid) return;
    saveTexturesGrid.querySelectorAll('.save-texture-card').forEach(card => {
      const key = card.dataset.instance;
      const isSelected = saveTexturesSelectedKeys.has(key);
      card.classList.toggle('is-selected', isSelected);
      const chk = card.querySelector('.save-texture-checkbox');
      if (chk) chk.checked = isSelected;
    });
  }

  function handleSelectAllSaveTextures() {
    let list = currentSaveTextures.slice();
    if (saveTexturesTypeFilter === 'photos') {
      list = list.filter(t => t.type === 'photo');
    } else if (saveTexturesTypeFilter === 'textures') {
      list = list.filter(t => t.type === 'texture');
    }
    if (saveTexturesSearchQuery) {
      const q = saveTexturesSearchQuery.toLowerCase();
      list = list.filter(t => {
        return (t.instanceHex || '').toLowerCase().includes(q) ||
          (t.resolution || '').toLowerCase().includes(q) ||
          (t.typeName || '').toLowerCase().includes(q);
      });
    }
    list.forEach(t => {
      if (t.instanceHex) saveTexturesSelectedKeys.add(t.instanceHex);
    });
    updateSaveTexturesBatchToolbar();
    updateSaveTexturesCardsSelectionUI();
  }

  function handleDeselectAllSaveTextures() {
    saveTexturesSelectedKeys.clear();
    updateSaveTexturesBatchToolbar();
    updateSaveTexturesCardsSelectionUI();
  }

  async function handleDeleteSingleSaveTexture(item) {
    if (!currentSaveSlotBase || !item || !item.instanceHex) return;
    const id = item.instanceHex;
    const title = window.t ? window.t('saves.textures_delete_single_title') : 'Удаление текстуры';
    const heading = window.t ? window.t('saves.textures_delete_single_heading', { id }) : `Удалить текстуру ${id} из сохранения?`;
    const text = window.t ? window.t('saves.textures_delete_single_confirm') : 'Изображение будет удалено из файла сохранения. Перед удалением создается страховочная копия файла сохранения.';
    const confirmBtnText = window.t ? window.t('saves.textures_delete_confirm_btn') : 'Удалить';

    showSaveConfirmModal({
      icon: '🗑️',
      title,
      heading,
      text,
      confirmBtnText,
      checkbox: {
        label: window.t ? window.t('saves.create_backup_checkbox') : 'Создать страховочную копию файла сохранения (.save)',
        defaultChecked: true
      },
      onConfirm: async (createBackup) => {
        try {
          const res = await fetch('/api/saves/delete_custom_textures', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              slot_base: currentSaveSlotBase,
              path: currentSavePath,
              items: [{ instance: item.instanceHex, type: item.typeHex }],
              create_backup: (createBackup !== undefined ? Boolean(createBackup) : true)
            })
          });
          const r = await res.json();
          if (r.success) {
            const successMsg = window.t ? window.t('saves.textures_delete_success', { count: r.deletedCount || 1 }) : `Успешно удалено текстур: ${r.deletedCount || 1}`;
            window.showToast(successMsg, 'success');
            saveTexturesSelectedKeys.delete(item.instanceHex);
            for (const k of Array.from(saveTexturesSessionCache.keys())) {
              if (k.startsWith(currentSaveSlotBase)) saveTexturesSessionCache.delete(k);
            }
            if (r.textures) {
              currentSaveTextures = r.textures;
              saveTexturesSessionCache.set(`${currentSaveSlotBase}_${currentSavePath || ''}`, currentSaveTextures);
              if (saveTexturesCountBadge) saveTexturesCountBadge.textContent = String(r.count || currentSaveTextures.length);
              renderSaveTextures();
            } else {
              await loadSaveCustomTextures(currentSaveSlotBase, currentSavePath, true);
            }
            updateSaveTexturesBatchToolbar();
            triggerReloadSavesFolder();
          } else {
            const errMsg = window.t ? window.t('saves.textures_delete_error', { error: r.error || 'Unknown error' }) : ('Ошибка при удалении текстур: ' + (r.error || 'Unknown error'));
            window.customAlert(errMsg);
          }
        } catch (e) {
          window.customAlert(String(e));
        }
      }
    });
  }

  async function handleDeleteSelectedSaveTextures() {
    if (!currentSaveSlotBase || saveTexturesSelectedKeys.size === 0) return;
    const count = saveTexturesSelectedKeys.size;
    const title = window.t ? window.t('saves.textures_delete_bulk_title') : 'Массовое удаление текстур';
    const heading = window.t ? window.t('saves.textures_delete_bulk_heading', { count }) : `Удалить ${count} текстур из сохранения?`;
    const text = window.t ? window.t('saves.textures_delete_bulk_confirm', { count }) : `Выбранные ${count} текстур/фотографий будут безвозвратно удалены из сохранения. Перед удалением создается страховочная копия файла сохранения.`;
    const confirmBtnText = window.t ? window.t('saves.textures_delete_confirm_btn') : 'Удалить';

    const items = Array.from(saveTexturesSelectedKeys).map(inst => {
      const found = currentSaveTextures.find(t => t.instanceHex === inst);
      return { instance: inst, type: found ? found.typeHex : null };
    });

    showSaveConfirmModal({
      icon: '🗑️',
      title,
      heading,
      text,
      confirmBtnText,
      checkbox: {
        label: window.t ? window.t('saves.create_backup_checkbox') : 'Создать страховочную копию файла сохранения (.save)',
        defaultChecked: true
      },
      onConfirm: async (createBackup) => {
        try {
          const res = await fetch('/api/saves/delete_custom_textures', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              slot_base: currentSaveSlotBase,
              path: currentSavePath,
              items,
              create_backup: (createBackup !== undefined ? Boolean(createBackup) : true)
            })
          });
          const r = await res.json();
          if (r.success) {
            const successMsg = window.t ? window.t('saves.textures_delete_success', { count: r.deletedCount || count }) : `Успешно удалено текстур: ${r.deletedCount || count}`;
            window.showToast(successMsg, 'success');
            saveTexturesSelectedKeys.clear();
            for (const k of Array.from(saveTexturesSessionCache.keys())) {
              if (k.startsWith(currentSaveSlotBase)) saveTexturesSessionCache.delete(k);
            }
            if (r.textures) {
              currentSaveTextures = r.textures;
              saveTexturesSessionCache.set(`${currentSaveSlotBase}_${currentSavePath || ''}`, currentSaveTextures);
              if (saveTexturesCountBadge) saveTexturesCountBadge.textContent = String(r.count || currentSaveTextures.length);
              renderSaveTextures();
            } else {
              await loadSaveCustomTextures(currentSaveSlotBase, currentSavePath, true);
            }
            updateSaveTexturesBatchToolbar();
            triggerReloadSavesFolder();
          } else {
            const errMsg = window.t ? window.t('saves.textures_delete_error', { error: r.error || 'Unknown error' }) : ('Ошибка при удалении текстур: ' + (r.error || 'Unknown error'));
            window.customAlert(errMsg);
          }
        } catch (e) {
          window.customAlert(String(e));
        }
      }
    });
  }

  async function loadSaveCustomTextures(slotBase, savePath = null, force = false) {
    if (!slotBase) return;
    setSaveTexturesEditMode(false);
    const cacheKey = `${slotBase}_${savePath || ''}`;
    if (!force && saveTexturesSessionCache.has(cacheKey)) {
      currentSaveTextures = saveTexturesSessionCache.get(cacheKey) || [];
      if (saveTexturesCountBadge) saveTexturesCountBadge.textContent = currentSaveTextures.length;
      renderSaveTextures();
      return;
    }
    try {
      const url = `/api/saves/custom_textures?slot_base=${encodeURIComponent(slotBase)}${savePath ? `&path=${encodeURIComponent(savePath)}` : ''}${force ? '&force=1' : ''}`;
      const res = await fetch(url);
      const r = await res.json();
      if (r.success) {
        currentSaveTextures = r.textures || [];
        saveTexturesSessionCache.set(cacheKey, currentSaveTextures);
        if (saveTexturesCountBadge) saveTexturesCountBadge.textContent = r.count || 0;
        renderSaveTextures();
      } else {
        if (saveTexturesCountBadge) saveTexturesCountBadge.textContent = '0';
        currentSaveTextures = [];
        renderSaveTextures();
      }
    } catch (e) {
      console.error('Error fetching save custom textures:', e);
      if (saveTexturesCountBadge) saveTexturesCountBadge.textContent = '0';
      currentSaveTextures = [];
      renderSaveTextures();
    }
  }

  function renderSaveTextures() {
    if (!saveTexturesGrid) return;
    saveTexturesGrid.classList.toggle('is-edit-mode', saveTexturesEditMode);
    let list = currentSaveTextures.slice();

    if (saveTexturesTypeFilter === 'photos') {
      list = list.filter(t => t.type === 'photo');
    } else if (saveTexturesTypeFilter === 'textures') {
      list = list.filter(t => t.type === 'texture');
    }

    if (saveTexturesSearchQuery) {
      const q = saveTexturesSearchQuery.toLowerCase();
      list = list.filter(t => {
        return (t.instanceHex || '').toLowerCase().includes(q) ||
          (t.resolution || '').toLowerCase().includes(q) ||
          (t.typeName || '').toLowerCase().includes(q);
      });
    }

    if (saveTexturesTotalStat) {
      const totalTxt = window.t ? window.t('saves.textures_total') : 'Всего текстур';
      saveTexturesTotalStat.textContent = `${totalTxt}: ${list.length}${list.length !== currentSaveTextures.length ? ` (${currentSaveTextures.length})` : ''}`;
    }

    if (list.length === 0) {
      const noTxt = window.t ? window.t('saves.no_textures') : 'В этом сохранении не обнаружено кастомных текстур или фото.';
      saveTexturesGrid.innerHTML = `
        <div style="grid-column: 1/-1; padding: 48px 20px; text-align: center; color: var(--text-dim);">
          <div style="font-size: 32px; margin-bottom: 12px;">🖼️</div>
          <div style="font-size: 14.5px; font-weight: 600; color: var(--text-main); margin-bottom: 6px;">
            ${noTxt}
          </div>
        </div>
      `;
      updateSaveTexturesBatchToolbar();
      return;
    }

    saveTexturesGrid.innerHTML = list.map((item, idx) => {
      const imgUrl = `/api/saves/custom_texture_image?slot_base=${encodeURIComponent(currentSaveSlotBase)}&instance=${encodeURIComponent(item.instanceHex)}&type=${encodeURIComponent(item.typeHex)}`;
      const isPhoto = item.type === 'photo';
      const badgeClass = isPhoto ? 'badge-photo' : 'badge-texture';
      const badgeIcon = isPhoto ? '📷' : '🎨';
      const typeLabel = isPhoto ? (window.t ? window.t('saves.textures_filter_photos') : 'Фото / Картина') : (window.t ? window.t('saves.textures_filter_textures') : 'Текстура');
      const copyTitle = window.t ? window.t('household.copy_id', {}, 'Копировать ID') : 'Копировать ID';
      const zoomTitle = window.t ? window.t('household.zoom_preview', {}, 'Увеличить') : 'Увеличить';
      const saveTitle = window.t ? window.t('saves.ctx_export', {}, 'Сохранить...') : 'Сохранить';
      const deleteBtnTitle = window.t ? window.t('saves.textures_delete_btn') : 'Удалить из сохранения';
      const selectTitle = window.t ? window.t('saves.select') : 'Выбрать';
      const isSelected = saveTexturesSelectedKeys.has(item.instanceHex);
      const selectedClass = isSelected ? ' is-selected' : '';

      return `
        <div class="save-texture-card${selectedClass}" data-idx="${idx}" data-instance="${escapeHtml(item.instanceHex)}" data-type="${escapeHtml(item.typeHex)}">
          <div class="save-texture-thumb-wrap">
            <img src="${imgUrl}" alt="${escapeHtml(item.instanceHex)}" loading="lazy" onerror="this.src='/default_thumb.png'">
            <div class="save-texture-badge ${badgeClass}">${badgeIcon} ${escapeHtml(typeLabel)}</div>
            ${item.resolution ? `<div class="save-texture-res-badge">${escapeHtml(item.resolution)}</div>` : ''}
            <div class="save-texture-checkbox-wrapper" title="${selectTitle}">
              <input type="checkbox" class="save-texture-checkbox" ${isSelected ? 'checked' : ''} tabindex="-1">
              <span class="save-texture-custom-check"></span>
            </div>
          </div>
          <div class="save-texture-info">
            <div class="save-texture-inst" title="${escapeHtml(item.instanceHex)}">${escapeHtml(item.instanceHex)}</div>
            <div class="save-texture-meta">
              <span>💾 ${escapeHtml(item.sizeFormatted || '')}</span>
              <span>${item.format || 'IMG'}</span>
            </div>
            <div class="save-texture-actions">
              <button type="button" class="save-texture-action-btn btn-zoom-texture" title="${zoomTitle}" data-src="${imgUrl}" data-caption="${escapeHtml(typeLabel + ' • ' + (item.resolution || '') + ' • ' + item.instanceHex)}">
                <span>🔍</span> <span>${zoomTitle}</span>
              </button>
              <button type="button" class="save-texture-action-btn btn-save-texture" title="${saveTitle}" data-src="${imgUrl}" data-name="${escapeHtml((currentSaveSlotBase || 'save') + '_' + item.instanceHex + '.' + (item.format === 'JPEG' ? 'jpg' : 'png'))}">
                <span>💾</span>
              </button>
              <button type="button" class="save-texture-action-btn btn-copy-texture-id" title="${copyTitle}" data-id="${escapeHtml(item.instanceHex)}">
                <span>📋</span>
              </button>
              <button type="button" class="save-texture-action-btn btn-delete-texture" title="${deleteBtnTitle}" data-instance="${escapeHtml(item.instanceHex)}" data-type="${escapeHtml(item.typeHex)}">
                <span>🗑️</span>
              </button>
            </div>
          </div>
        </div>
      `;
    }).join('');

    // Bind zoom buttons, select checks, and card click
    saveTexturesGrid.querySelectorAll('.save-texture-card').forEach(card => {
      card.addEventListener('click', (e) => {
        if (e.target.closest('.btn-save-texture') || e.target.closest('.btn-copy-texture-id') || e.target.closest('.btn-delete-texture') || e.target.closest('.btn-zoom-texture')) return;
        if (saveTexturesEditMode) {
          const inst = card.dataset.instance;
          if (saveTexturesSelectedKeys.has(inst)) {
            saveTexturesSelectedKeys.delete(inst);
          } else {
            saveTexturesSelectedKeys.add(inst);
          }
          updateSaveTexturesBatchToolbar();
          updateSaveTexturesCardsSelectionUI();
        } else {
          const zoomBtn = card.querySelector('.btn-zoom-texture');
          if (zoomBtn) {
            openTextureLightbox(zoomBtn.dataset.src, zoomBtn.dataset.caption);
          }
        }
      });

      const chkWrap = card.querySelector('.save-texture-checkbox-wrapper');
      if (chkWrap) {
        chkWrap.addEventListener('click', (e) => {
          e.stopPropagation();
          const inst = card.dataset.instance;
          if (saveTexturesSelectedKeys.has(inst)) {
            saveTexturesSelectedKeys.delete(inst);
          } else {
            saveTexturesSelectedKeys.add(inst);
          }
          updateSaveTexturesBatchToolbar();
          updateSaveTexturesCardsSelectionUI();
        });
      }
    });

    saveTexturesGrid.querySelectorAll('.btn-zoom-texture').forEach(btn => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        openTextureLightbox(btn.dataset.src, btn.dataset.caption);
      });
    });

    saveTexturesGrid.querySelectorAll('.btn-save-texture').forEach(btn => {
      btn.addEventListener('click', async (e) => {
        e.stopPropagation();
        await handleSaveTextureImage(btn.dataset.src, btn.dataset.name);
      });
    });

    saveTexturesGrid.querySelectorAll('.btn-copy-texture-id').forEach(btn => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        navigator.clipboard.writeText(btn.dataset.id).then(() => {
          window.showToast(window.t ? window.t('app.copied', {}, 'Скопировано!') : 'Скопировано!', 'info');
        }).catch(() => { });
      });
    });

    saveTexturesGrid.querySelectorAll('.btn-delete-texture').forEach(btn => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        const inst = btn.dataset.instance;
        const typeHex = btn.dataset.type;
        handleDeleteSingleSaveTexture({ instanceHex: inst, typeHex });
      });
    });

    updateSaveTexturesBatchToolbar();
  }

  function openTextureLightbox(src, caption) {
    const zoomModal = document.getElementById('householdZoomModal');
    const zoomImg = document.getElementById('householdZoomImg');
    const zoomCaption = document.getElementById('householdZoomCaption');
    if (zoomModal && zoomImg) {
      zoomImg.src = src;
      if (zoomCaption) zoomCaption.textContent = caption || '';
      zoomModal.style.display = 'flex';
    }
  }

  async function handleSaveTextureImage(src, defaultName) {
    if (window.electronAPI && typeof window.electronAPI.saveFile === 'function') {
      const ext = defaultName.toLowerCase().endsWith('.png') ? 'png' : 'jpg';
      const chosenPath = await window.electronAPI.saveFile({
        title: window.t ? window.t('saves.save_image_title') : 'Сохранить изображение',
        defaultPath: defaultName,
        filters: [{ name: ext.toUpperCase() + ' Image', extensions: [ext] }]
      });
      if (!chosenPath) return; // user cancelled

      try {
        const resp = await fetch(src);
        const blob = await resp.blob();
        const reader = new FileReader();
        reader.onloadend = async () => {
          const base64data = reader.result.split(',')[1];
          await fetch('/api/save_file_direct', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ dest_path: chosenPath, base64_data: base64data })
          }).catch(() => null);
          window.showToast(window.t ? window.t('saves.save_image_success', { path: chosenPath }) : `Изображение сохранено: ${chosenPath}`, 'success');
        };
        reader.readAsDataURL(blob);
        return;
      } catch (err) {
        console.error('Error saving texture image:', err);
      }
    }
    const a = document.createElement('a');
    a.href = src;
    a.download = defaultName;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initSavesManagerDOM);
  } else {
    initSavesManagerDOM();
  }

  window.initSavesManagerDOM = initSavesManagerDOM;
  window.openSaveDetailsModal = openSaveDetailsModal;
  window.closeSaveModal = closeSaveModal;
  window.openSaveContextMenu = openSaveContextMenu;
})();

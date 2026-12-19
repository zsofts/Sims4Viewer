/* eslint-disable no-use-before-define */
(function () {
  'use strict';

  function initGameCatalog() {
    const modal = document.getElementById('gameCatalogModal');
    if (!modal) return;

    const btnClose = document.getElementById('btnCloseGameCatalog');
    const btnRescan = document.getElementById('btnGcRescan');
    const btnToggle3d = document.getElementById('btnGcToggle3d');
    const secCasBtn = document.getElementById('btnGcSecCas');
    const secBbBtn = document.getElementById('btnGcSecBb');
    const casTotalBadge = document.getElementById('gcCasTotalBadge');
    const bbTotalBadge = document.getElementById('gcBbTotalBadge');

    const bbModeBar = document.getElementById('gcBbModeBar');
    const btnBbModeFunc = document.getElementById('btnGcBbModeFunc');
    const btnBbModeRoom = document.getElementById('btnGcBbModeRoom');
    const catSearchInput = document.getElementById('gcCatSearchInput');
    const chkHideEmpty = document.getElementById('chkGcHideEmpty');
    const treeEl = document.getElementById('gcCategoryTree');

    const progressWrap = document.getElementById('gcProgressWrap');
    const progressText = document.getElementById('gcProgressText');
    const progressPct = document.getElementById('gcProgressPct');
    const progressFill = document.getElementById('gcProgressFill');

    const leftCol = document.getElementById('gcLeftCol');
    const resizerLeft = document.getElementById('gcResizerLeft');
    const resizerRight = document.getElementById('gcResizerRight');
    const rightCol = document.getElementById('gcRightCol');
    const previewHost = document.getElementById('gc3dHost');
    const previewEmpty = document.getElementById('gc3dEmpty');

    const activePathLabel = document.getElementById('gcActivePathLabel');
    const activeCountPill = document.getElementById('gcActiveCountPill');
    const btnPreloadCache = document.getElementById('btnGcPreloadCache');
    const preloadBtnIcon = document.getElementById('gcPreloadBtnIcon');
    const preloadBtnText = document.getElementById('gcPreloadBtnText');
    const preloadProgressWrap = document.getElementById('gcPreloadProgressWrap');
    const preloadProgressBar = document.getElementById('gcPreloadProgressBar');
    const preloadProgressPercent = document.getElementById('gcPreloadProgressPercent');
    const preloadProgressCount = document.getElementById('gcPreloadProgressCount');
    const preloadProgressText = document.getElementById('gcPreloadProgressText');
    const preloadSubText = document.getElementById('gcPreloadSubText');
    const preloadSpinner = document.getElementById('gcPreloadSpinner');
    const btnPreloadCancel = document.getElementById('btnGcPreloadCancel');
    const disabledBanner = document.getElementById('gcDisabledBanner');
    const disabledCountText = document.getElementById('gcDisabledCountText');
    const btnShowDisabled = document.getElementById('btnGcShowDisabled');
    const searchInput = document.getElementById('gcSearchInput');
    const sortSelect = document.getElementById('gcSortSelect');
    const statusSelect = document.getElementById('gcStatusSelect');
    const btnModeGrid = document.getElementById('btnGcModeGrid');
    const btnModeList = document.getElementById('btnGcModeList');
    const scaleSlider = document.getElementById('gcScaleSlider');

    const casFiltersWrap = document.getElementById('gcCasFilters');
    const genderBtns = modal.querySelectorAll('.gc-gender-btn');
    const ageSelect = document.getElementById('gcAgeSelect');
    const outfitSelect = document.getElementById('gcOutfitSelect');

    const bbFiltersWrap = document.getElementById('gcBbFilters');
    const roomFilterWrap = document.getElementById('gcRoomFilterWrap');
    const roomSelect = document.getElementById('gcRoomSelect');
    const styleSelect = document.getElementById('gcStyleSelect');
    const btnResetFilters = document.getElementById('btnGcResetFilters');

    const itemsScroll = document.getElementById('gcItemsScroll');
    const itemsGrid = document.getElementById('gcItemsGrid');
    const loadMoreWrap = document.getElementById('gcLoadMoreWrap');
    const btnLoadMore = document.getElementById('btnGcLoadMore');

    const ctxMenu = document.getElementById('gcContextMenu');
    const btnEditMode = document.getElementById('btnGcEditMode');
    const btnBulkDelete = document.getElementById('btnGcBulkDelete');
    const diagMenuWrap = document.getElementById('gcDiagMenuWrap');
    const btnDiagMenu = document.getElementById('btnGcDiagMenu');
    const diagDropdown = document.getElementById('gcDiagDropdown');
    const btnDiagModCheck = document.getElementById('btnGcDiagModCheck');
    const btnDiagHighPoly = document.getElementById('btnGcDiagHighPoly');
    const btnDiagOverrides = document.getElementById('btnGcDiagOverrides');
    const deleteModal = document.getElementById('gcDeleteConfirmModal');
    const btnDeleteClose = document.getElementById('btnGcDeleteClose');
    const btnDeleteCancel = document.getElementById('btnGcDeleteCancel');
    const btnDeleteConfirm = document.getElementById('btnGcDeleteConfirm');
    const deleteFileNameEl = document.getElementById('gcDeleteFileName');
    const deleteMergeWarnEl = document.getElementById('gcDeleteMergeWarn');
    const deleteModalTitleEl = document.getElementById('gcDeleteModalTitle');
    const deleteModalDescEl = document.getElementById('gcDeleteModalDesc');
    const cbDeleteBackup = document.getElementById('cbGcBackupBeforeDelete');
    const deleteBackupFolderWrap = document.getElementById('gcBackupFolderWrap');
    const deleteBackupFolderPathEl = document.getElementById('gcBackupFolderPath');
    const btnDeleteChangeBackupFolder = document.getElementById('btnGcChangeBackupFolder');

    const BACKUP_FOLDER_KEY = 'modcheck_backup_folder';
    const BACKUP_ENABLED_KEY = 'modcheck_backup_before_delete';

    const tt = (k, params, fb) => (window.t ? window.t(k, params, fb) : (fb || k));
    const esc = (s) => String(s || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');

    const SESSION_STATE_KEY = 'zs_gc_session_state';
    const DEFAULT_EXPANDED_CAS_NODES = ['head', 'body', 'occult_special', 'pets_horses', 'pets_dogs_cats', 'pets_horses_group', 'other_cas'];

    const state = {
      section: 'CAS',
      bbMode: 'function', // 'function' | 'room'
      groupId: '',
      catId: '',
      catSearch: '',
      hideEmpty: true,
      collapsedGroups: new Set(),
      expandedCasNodes: new Set(DEFAULT_EXPANDED_CAS_NODES),
      search: '',
      gender: 'all',
      age: 'all',
      outfit: 'all',
      room: 'all',
      style: 'all',
      status: 'all',
      sort: 'name_asc',
      viewMode: localStorage.getItem('zs_gc_view_mode') || 'grid',
      cardScale: Number(localStorage.getItem('zs_gc_card_scale')) || 124,
      hide3d: localStorage.getItem('zs_gc_hide_3d') === '1',
      tree: null,
      items: [],
      total: 0,
      hasMore: false,
      loadingItems: false,
      selectedItemId: '',
      selectedItem: null,
      pollTimer: null,
      searchDebounce: null,
      scrollSaveTimer: null,
      pendingDeleteItem: null,
      pendingDeleteItems: [],
      isEditMode: false,
      selectedIds: new Set(),
      shiftAnchorIdx: -1,
      folderNeedsRefresh: false,
      showAllDisabled: false,
      disabledTotal: 0,
      savedItemsScrollTop: 0,
      savedTreeScrollTop: 0,
      savedSelectedIndex: -1,
      pendingRestore: false,
      pendingRestoreTree: false,
    };

    function syncFilterControlsFromState() {
      if (catSearchInput) catSearchInput.value = state.catSearch || '';
      if (chkHideEmpty) chkHideEmpty.checked = !!state.hideEmpty;
      if (searchInput) searchInput.value = state.search || '';
      if (sortSelect) sortSelect.value = state.sort || 'name_asc';
      if (statusSelect) statusSelect.value = state.status || 'all';
      genderBtns.forEach(b => b.classList.toggle('active', (b.dataset.gender || 'all') === (state.gender || 'all')));
      if (ageSelect && state.age) ageSelect.value = state.age;
      if (outfitSelect && state.outfit) outfitSelect.value = state.outfit;
      if (roomSelect && state.room) roomSelect.value = state.room;
      if (styleSelect && state.style) styleSelect.value = state.style;
    }

    function loadPersistedSessionState() {
      let saved = null;
      try {
        const raw = localStorage.getItem(SESSION_STATE_KEY);
        if (raw) saved = JSON.parse(raw);
      } catch (e) { }
      if (!saved || typeof saved !== 'object') return false;

      if (saved.section === 'CAS' || saved.section === 'BuildBuy') state.section = saved.section;
      if (saved.bbMode === 'function' || saved.bbMode === 'room') state.bbMode = saved.bbMode;
      if (typeof saved.groupId === 'string') state.groupId = saved.groupId;
      if (typeof saved.catId === 'string') state.catId = saved.catId;
      if (typeof saved.catSearch === 'string') state.catSearch = saved.catSearch;
      if (typeof saved.hideEmpty === 'boolean') state.hideEmpty = saved.hideEmpty;
      if (Array.isArray(saved.collapsedGroups)) {
        state.collapsedGroups = new Set(saved.collapsedGroups.filter(x => typeof x === 'string'));
      }
      if (Array.isArray(saved.expandedCasNodes)) {
        state.expandedCasNodes = new Set(saved.expandedCasNodes.filter(x => typeof x === 'string'));
      }
      if (typeof saved.search === 'string') state.search = saved.search;
      if (typeof saved.gender === 'string') state.gender = saved.gender || 'all';
      if (typeof saved.age === 'string') state.age = saved.age || 'all';
      if (typeof saved.outfit === 'string') state.outfit = saved.outfit || 'all';
      if (typeof saved.room === 'string') state.room = saved.room || 'all';
      if (typeof saved.style === 'string') state.style = saved.style || 'all';
      if (typeof saved.status === 'string') state.status = saved.status || 'all';
      if (typeof saved.sort === 'string') state.sort = saved.sort || 'name_asc';
      state.showAllDisabled = !!saved.showAllDisabled;
      if (state.showAllDisabled) state.status = 'disabled';
      if (typeof saved.selectedItemId === 'string') state.selectedItemId = saved.selectedItemId;
      state.savedSelectedIndex = Number.isFinite(Number(saved.selectedItemIndex)) ? Number(saved.selectedItemIndex) : -1;
      state.savedItemsScrollTop = Math.max(0, Number(saved.itemsScrollTop) || 0);
      state.savedTreeScrollTop = Math.max(0, Number(saved.treeScrollTop) || 0);
      state.pendingRestore = true;
      state.pendingRestoreTree = true;
      return true;
    }

    function persistSessionState() {
      try {
        const isModalVisible = modal && modal.classList.contains('active') && modal.style.display !== 'none';
        const liveItemsTop = (isModalVisible && itemsScroll) ? Math.max(0, Math.round(itemsScroll.scrollTop)) : state.savedItemsScrollTop;
        const liveTreeTop = (isModalVisible && treeEl) ? Math.max(0, Math.round(treeEl.scrollTop)) : state.savedTreeScrollTop;
        if (isModalVisible) {
          state.savedItemsScrollTop = liveItemsTop;
          state.savedTreeScrollTop = liveTreeTop;
        }
        const selectedIdx = state.selectedItemId
          ? state.items.findIndex(it => it && it.id === state.selectedItemId)
          : -1;
        if (selectedIdx >= 0) {
          state.savedSelectedIndex = selectedIdx;
        }
        const payload = {
          section: state.section,
          bbMode: state.bbMode,
          groupId: state.groupId,
          catId: state.catId,
          catSearch: state.catSearch,
          hideEmpty: !!state.hideEmpty,
          collapsedGroups: Array.from(state.collapsedGroups),
          expandedCasNodes: Array.from(state.expandedCasNodes),
          search: state.search,
          gender: state.gender,
          age: state.age,
          outfit: state.outfit,
          room: state.room,
          style: state.style,
          status: state.status,
          sort: state.sort,
          showAllDisabled: !!state.showAllDisabled,
          selectedItemId: state.selectedItemId || '',
          selectedItemIndex: state.savedSelectedIndex >= 0 ? state.savedSelectedIndex : -1,
          itemsScrollTop: liveItemsTop,
          treeScrollTop: liveTreeTop,
        };
        localStorage.setItem(SESSION_STATE_KEY, JSON.stringify(payload));
      } catch (e) { }
    }

    function scheduleScrollPersist() {
      if (state.scrollSaveTimer) clearTimeout(state.scrollSaveTimer);
      state.scrollSaveTimer = setTimeout(() => {
        state.scrollSaveTimer = null;
        persistSessionState();
      }, 180);
    }

    function ensureActiveCategoryExpanded(tree) {
      if (!tree) return;
      if (state.section === 'CAS' && state.catId && Array.isArray(tree.casTree)) {
        const findChainIds = (nodes, targetId) => {
          for (const n of nodes) {
            if (!n) continue;
            if (n.id === targetId) return [n.id];
            if (Array.isArray(n.children) && n.children.length) {
              const sub = findChainIds(n.children, targetId);
              if (sub) return [n.id, ...sub];
            }
          }
          return null;
        };
        const chain = findChainIds(tree.casTree, state.catId);
        if (chain) {
          // Expand every ancestor of the selected CAS category node
          for (let i = 0; i < chain.length - 1; i++) {
            state.expandedCasNodes.add(chain[i]);
          }
        }
      } else if (state.groupId) {
        state.collapsedGroups.delete(`${state.section}:${state.groupId}`);
      }
    }

    function syncDisabledBannerUi() {
      const cnt = Number(state.disabledTotal) || 0;
      if (cnt <= 0 && state.showAllDisabled) {
        state.showAllDisabled = false;
        if (state.status === 'disabled') {
          state.status = 'all';
          if (statusSelect) statusSelect.value = 'all';
        }
      }
      if (disabledBanner) {
        disabledBanner.style.display = cnt > 0 ? 'inline-flex' : 'none';
      }
      if (disabledCountText) {
        disabledCountText.textContent = tt('catalog.disabled_count', { count: cnt }, `Выключено: ${cnt}`);
      }
      if (btnShowDisabled) {
        btnShowDisabled.classList.toggle('active', !!state.showAllDisabled);
        const key = state.showAllDisabled ? 'catalog.btn_show_all_back' : 'catalog.btn_show_disabled';
        btnShowDisabled.setAttribute('data-i18n', key);
        btnShowDisabled.textContent = tt(key, {}, state.showAllDisabled ? 'Показать все' : 'Показать выключенные');
      }
    }

    // Apply persisted panel widths & card scale
    function applyLayoutPrefs() {
      const lw = Number(localStorage.getItem('zs_gc_left_w'));
      const rw = Number(localStorage.getItem('zs_gc_right_w'));
      if (leftCol && lw >= 220 && lw <= 460) leftCol.style.width = `${lw}px`;
      if (rightCol && rw >= 300 && rw <= 720) rightCol.style.width = `${rw}px`;
      if (itemsGrid) {
        itemsGrid.style.setProperty('--gc-card-size', `${Math.max(90, Math.min(220, state.cardScale))}px`);
        itemsGrid.classList.toggle('is-list', state.viewMode === 'list');
      }
      if (scaleSlider) scaleSlider.value = String(Math.max(90, Math.min(220, state.cardScale)));
      if (btnModeGrid) btnModeGrid.classList.toggle('active', state.viewMode === 'grid');
      if (btnModeList) btnModeList.classList.toggle('active', state.viewMode === 'list');
      if (rightCol) rightCol.classList.toggle('is-collapsed', state.hide3d);
      if (resizerRight) resizerRight.style.display = state.hide3d ? 'none' : '';
      if (btnToggle3d) btnToggle3d.classList.toggle('active', !state.hide3d);
      if (typeof window.sync3DSidebarDescUi === 'function') window.sync3DSidebarDescUi(false);
    }

    let cardTooltipEl = null;
    function ensureCardTooltip() {
      if (!cardTooltipEl) {
        cardTooltipEl = document.createElement('div');
        cardTooltipEl.id = 'gcCardTooltip';
        cardTooltipEl.className = 'gc-card-tooltip';
        cardTooltipEl.style.display = 'none';
        document.body.appendChild(cardTooltipEl);
      }
      return cardTooltipEl;
    }

    function positionCardTooltip(e) {
      if (!cardTooltipEl || cardTooltipEl.style.display === 'none') return;
      const offset = 14;
      const w = cardTooltipEl.offsetWidth || 220;
      const h = cardTooltipEl.offsetHeight || 68;
      let left = e.clientX + offset;
      let top = e.clientY + offset;
      if (left + w > window.innerWidth - 10) {
        left = Math.max(8, e.clientX - w - offset);
      }
      if (top + h > window.innerHeight - 10) {
        top = Math.max(8, e.clientY - h - offset);
      }
      cardTooltipEl.style.left = `${left}px`;
      cardTooltipEl.style.top = `${top}px`;
    }

    function formatBytes(bytes) {
      const b = Number(bytes) || 0;
      if (b < 1024) return `${b} B`;
      if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KB`;
      if (b < 1024 * 1024 * 1024) return `${(b / (1024 * 1024)).toFixed(2)} MB`;
      return `${(b / (1024 * 1024 * 1024)).toFixed(2)} GB`;
    }

    function showCardTooltip(e, item) {
      if (!item) return;
      const tip = ensureCardTooltip();
      const titleText = item.displayName || item.fileName || '';
      const pathText = (item.relPath || item.fileName || '').replace(/\//g, '\\');
      const swCount = Math.max(1, Number(item.swatchCount) || 1);
      const swText = tt('catalog.tooltip_swatches', { count: swCount }, `Расцветок: ${swCount}`);
      const sizeBytes = Number(item.size) || 0;
      const packSizeBytes = item.isMerged ? (Number(item.packSize) || 0) : 0;

      const metaLines = [];
      if (sizeBytes > 0 && packSizeBytes > 0) {
        const sStr = formatBytes(sizeBytes);
        const pStr = formatBytes(packSizeBytes);
        metaLines.push(tt('catalog.tooltip_size_mod_pack', { size: sStr, packSize: pStr }, `Размер: мода ${sStr}, пака ${pStr}`));
      } else if (sizeBytes > 0) {
        const sStr = formatBytes(sizeBytes);
        metaLines.push(tt('catalog.tooltip_size_mod', { size: sStr }, `Размер: мода ${sStr}`));
      } else if (packSizeBytes > 0) {
        const pStr = formatBytes(packSizeBytes);
        metaLines.push(tt('catalog.tooltip_size_pack_only', { packSize: pStr }, `Размер: пака ${pStr}`));
      }

      const gsParts = [];
      if (item.gender) {
        const gKey = item.gender === 'Female'
          ? 'catalog.gender_full_female'
          : (item.gender === 'Male' ? 'catalog.gender_full_male' : 'catalog.gender_full_unisex');
        const gFallback = item.gender === 'Female' ? 'Женский' : (item.gender === 'Male' ? 'Мужской' : 'Унисекс');
        const gLabel = tt(gKey, {}, gFallback);
        gsParts.push(tt('catalog.tooltip_gender', { gender: gLabel }, `Пол: ${gLabel}`));
      }
      gsParts.push(swText);
      metaLines.push(gsParts.join('  •  '));

      if (Array.isArray(item.ages) && item.ages.length > 0) {
        const agesText = item.ages.map(a => tt(`catalog.age.${a}`, {}, a)).join(', ');
        metaLines.push(tt('catalog.tooltip_ages', { ages: agesText }, `Возрасты: ${agesText}`));
      }

      const metaLinesHtml = metaLines.map(line => `<div class="gc-tip-meta">${esc(line)}</div>`).join('');
      tip.innerHTML = `
        <div class="gc-tip-title">${esc(titleText)}</div>
        <div class="gc-tip-path">${esc(pathText)}</div>
        ${metaLinesHtml}
      `;
      tip.style.display = 'flex';
      positionCardTooltip(e);
    }

    function hideCardTooltip() {
      if (cardTooltipEl) cardTooltipEl.style.display = 'none';
    }

    function updateBulkDeleteBtn() {
      if (!btnBulkDelete) return;
      const count = state.selectedIds.size;
      const label = tt('grid.btn_delete_selected_count', { count }, `🗑️ Удалить (${count})`);
      btnBulkDelete.textContent = label;
      btnBulkDelete.style.display = (state.isEditMode && count > 0) ? 'inline-flex' : 'none';
    }

    function clearEditSelection() {
      state.selectedIds.clear();
      state.shiftAnchorIdx = -1;
      if (itemsGrid) {
        itemsGrid.querySelectorAll('.gc-card.is-checked').forEach(el => {
          el.classList.remove('is-checked');
        });
      }
      updateBulkDeleteBtn();
    }

    function toggleEditMode(enable = null) {
      state.isEditMode = (enable !== null) ? Boolean(enable) : !state.isEditMode;
      if (btnEditMode) {
        btnEditMode.classList.toggle('active', state.isEditMode);
        const span = btnEditMode.querySelector('span');
        if (span) {
          const key = state.isEditMode ? 'viewer3d.btn_mode_view' : 'viewer3d.btn_mode_toggle';
          span.setAttribute('data-i18n', key);
          span.textContent = state.isEditMode
            ? tt('viewer3d.btn_mode_view', {}, 'Режим просмотра')
            : tt('viewer3d.btn_mode_toggle', {}, 'Режим редактирования');
        }
        const titleKey = state.isEditMode ? 'viewer3d.btn_mode_view_title' : 'viewer3d.btn_mode_edit_title';
        btnEditMode.setAttribute('data-i18n-title', titleKey);
        btnEditMode.title = state.isEditMode
          ? tt('viewer3d.btn_mode_view_title', {}, 'Переключиться в обычный режим просмотра')
          : tt('viewer3d.btn_mode_edit_title', {}, 'Включить режим редактирования (выбор файлов, Shift для диапазона)');
      }
      if (itemsGrid) {
        itemsGrid.classList.toggle('edit-mode', state.isEditMode);
      }
      if (!state.isEditMode) {
        clearEditSelection();
      } else {
        updateBulkDeleteBtn();
      }
    }

    function handleEditCardSelection(idx, isShiftKey) {
      const item = state.items[idx];
      if (!item || !item.id) return;

      if (isShiftKey && state.shiftAnchorIdx >= 0 && state.shiftAnchorIdx < state.items.length) {
        const anchorItem = state.items[state.shiftAnchorIdx];
        const selectAction = anchorItem ? state.selectedIds.has(anchorItem.id) : true;
        const start = Math.min(state.shiftAnchorIdx, idx);
        const end = Math.max(state.shiftAnchorIdx, idx);
        for (let i = start; i <= end; i++) {
          const cur = state.items[i];
          if (!cur || !cur.id) continue;
          if (selectAction) state.selectedIds.add(cur.id);
          else state.selectedIds.delete(cur.id);
          if (itemsGrid) {
            const cEl = itemsGrid.querySelector(`.gc-card[data-gc-idx="${i}"]`);
            if (cEl) cEl.classList.toggle('is-checked', selectAction);
          }
        }
      } else {
        const nowChecked = !state.selectedIds.has(item.id);
        if (nowChecked) state.selectedIds.add(item.id);
        else state.selectedIds.delete(item.id);
        state.shiftAnchorIdx = idx;
        if (itemsGrid) {
          const cEl = itemsGrid.querySelector(`.gc-card[data-gc-idx="${idx}"]`);
          if (cEl) cEl.classList.toggle('is-checked', nowChecked);
        }
      }
      updateBulkDeleteBtn();
    }

    function hideContextMenu() {
      if (ctxMenu) ctxMenu.style.display = 'none';
    }

    function closeDiagMenu() {
      if (diagDropdown) diagDropdown.style.display = 'none';
      if (btnDiagMenu) btnDiagMenu.setAttribute('aria-expanded', 'false');
    }

    function updateProgressUi(st) {
      if (!progressWrap) return;
      if (!st || !st.running) {
        progressWrap.style.display = 'none';
        return;
      }
      progressWrap.style.display = 'flex';
      const pct = Math.max(0, Math.min(100, Number(st.percent) || 0));
      if (progressPct) progressPct.textContent = `${pct}%`;
      if (progressFill) progressFill.style.width = `${pct}%`;
      if (progressText) {
        const base = st.phase === 'walking'
          ? tt('catalog.scan_walking', {}, 'Поиск файлов в Mods...')
          : tt('catalog.scan_indexing', { processed: st.processed || 0, total: st.total || 0 }, `Индексация: ${st.processed || 0} / ${st.total || 0}`);
        const cur = st.currentFile ? ` — ${st.currentFile}` : '';
        progressText.textContent = base + cur;
      }
    }

    function stopPoll() {
      if (state.pollTimer !== null) {
        clearInterval(state.pollTimer);
        state.pollTimer = null;
      }
    }

    function startPoll() {
      stopPoll();
      state.pollTimer = setInterval(async () => {
        try {
          const r = await fetch(`/api/catalog/status?t=${Date.now()}`);
          const st = await r.json();
          updateProgressUi(st);
          if (!st || !st.running) {
            stopPoll();
            await Promise.all([fetchTree(), fetchItems(false)]);
          }
        } catch (e) {
          stopPoll();
        }
      }, 320);
    }

    async function triggerScan(force = false) {
      try {
        const res = await fetch('/api/catalog/scan', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ force: !!force }),
        });
        const st = await res.json();
        updateProgressUi(st);
        if (st && st.running) {
          startPoll();
        } else {
          await Promise.all([fetchTree(), fetchItems(false)]);
        }
      } catch (e) {
        if (typeof window.showToast === 'function') window.showToast(String(e), 'error');
      }
    }

    function populateFilterSelects(tree) {
      if (!tree) return;
      if (ageSelect) {
        const prev = state.age;
        const ages = Array.isArray(tree.ages) ? tree.ages : [];
        ageSelect.innerHTML = `<option value="all">${esc(tt('catalog.filter_age_all', {}, 'Любой возраст'))}</option>` +
          ages.map(a => `<option value="${esc(a)}">${esc(tt(`catalog.age.${a}`, {}, a))}</option>`).join('');
        ageSelect.value = ages.includes(prev) ? prev : 'all';
      }
      if (outfitSelect) {
        const prev = state.outfit;
        const outfits = Array.isArray(tree.outfits) ? tree.outfits : [];
        outfitSelect.innerHTML = `<option value="all">${esc(tt('catalog.filter_outfit_all', {}, 'Любой наряд'))}</option>` +
          outfits.map(o => `<option value="${esc(o)}">${esc(tt(`catalog.outfit.${o}`, {}, o))}</option>`).join('');
        outfitSelect.value = outfits.includes(prev) ? prev : 'all';
      }
      if (roomSelect) {
        const prev = state.room;
        const rooms = Array.isArray(tree.bbRooms) ? tree.bbRooms : [];
        roomSelect.innerHTML = `<option value="all">${esc(tt('catalog.filter_room_all', {}, 'Все комнаты'))}</option>` +
          rooms.map(r => `<option value="${esc(r.id)}">${esc(tt(r.i18nKey, {}, r.id))} (${r.count})</option>`).join('');
        roomSelect.value = rooms.some(r => r.id === prev) ? prev : 'all';
      }
      if (styleSelect) {
        const prev = state.style;
        const styles = Array.isArray(tree.bbStyles) ? tree.bbStyles : [];
        styleSelect.innerHTML = `<option value="all">${esc(tt('catalog.filter_style_all', {}, 'Все стили'))}</option>` +
          styles.map(s => `<option value="${esc(s)}">${esc(tt(`catalog.style.${s}`, {}, s))}</option>`).join('');
        styleSelect.value = styles.includes(prev) ? prev : 'all';
      }
    }

    function syncSectionUi() {
      const isCas = state.section === 'CAS';
      if (secCasBtn) secCasBtn.classList.toggle('active', isCas);
      if (secBbBtn) secBbBtn.classList.toggle('active', !isCas);
      if (bbModeBar) bbModeBar.style.display = isCas ? 'none' : 'flex';
      if (btnBbModeFunc) btnBbModeFunc.classList.toggle('active', state.bbMode === 'function');
      if (btnBbModeRoom) btnBbModeRoom.classList.toggle('active', state.bbMode === 'room');
      if (casFiltersWrap) casFiltersWrap.style.display = isCas ? 'flex' : 'none';
      if (bbFiltersWrap) bbFiltersWrap.style.display = isCas ? 'none' : 'flex';
      if (roomFilterWrap) roomFilterWrap.style.display = (!isCas && state.bbMode === 'function') ? 'flex' : 'none';

      // Show/hide price sort options depending on section
      if (sortSelect) {
        sortSelect.querySelectorAll('option[data-bb-only="1"]').forEach(opt => {
          opt.hidden = isCas;
        });
        if (isCas && (sortSelect.value === 'price_asc' || sortSelect.value === 'price_desc')) {
          sortSelect.value = 'name_asc';
          state.sort = 'name_asc';
        }
      }
      syncPreloadButtonUi();
    }

    const PRELOADED_SECTIONS_KEY = 'zs_gc_preloaded_sections_v1';
    const FALLBACK_CAS_ROOT_IDS = new Set(['head', 'body', 'occult_special', 'pets_horses', 'other_cas']);
    let preloadAbortController = null;
    let preloadRunning = false;
    let preloadActiveKey = '';

    function getPreloadedSectionsMap() {
      try {
        const raw = localStorage.getItem(PRELOADED_SECTIONS_KEY);
        if (raw) {
          const arr = JSON.parse(raw);
          if (Array.isArray(arr)) return new Map(arr);
        }
      } catch (e) { }
      return new Map();
    }

    function savePreloadedSectionRecord(sectionKey, record) {
      try {
        const map = getPreloadedSectionsMap();
        map.set(sectionKey, record);
        if (map.size > 300) {
          const firstKey = map.keys().next().value;
          map.delete(firstKey);
        }
        localStorage.setItem(PRELOADED_SECTIONS_KEY, JSON.stringify(Array.from(map.entries())));
      } catch (e) { }
    }

    function getPreloadedSectionRecord(sectionKey) {
      try {
        return getPreloadedSectionsMap().get(sectionKey) || null;
      } catch (e) {
        return null;
      }
    }

    function formatCatalogPreloadElapsed(elapsedSec) {
      const isEn = (window.i18n && window.i18n.getCurrentLanguage && window.i18n.getCurrentLanguage() === 'en');
      return `${elapsedSec} ${isEn ? 's' : 'с'}`;
    }

    function getPreloadSectionKey() {
      return [
        state.section,
        state.bbMode,
        state.groupId || '',
        state.catId || '',
        state.status || 'all',
        state.gender || 'all',
        state.age || 'all',
        state.outfit || 'all',
        state.room || 'all',
        state.style || 'all',
        state.search || '',
      ].join('|');
    }

    function isPreloadEligibleSection() {
      if (state.showAllDisabled) return false;
      if (!state.catId) return false;
      if (state.section === 'CAS') {
        const rootIds = (state.tree && Array.isArray(state.tree.casTree) && state.tree.casTree.length)
          ? new Set(state.tree.casTree.map(n => n.id))
          : FALLBACK_CAS_ROOT_IDS;
        if (rootIds.has(state.catId)) return false;
      }
      return true;
    }

    function syncPreloadButtonUi() {
      if (!btnPreloadCache) return;
      const eligible = isPreloadEligibleSection();
      btnPreloadCache.style.display = eligible ? 'inline-flex' : 'none';
      if (!eligible) {
        btnPreloadCache.classList.remove('btn-preload-success');
        return;
      }
      if (preloadRunning) {
        btnPreloadCache.disabled = true;
        return;
      }
      const total = Number(state.total) || 0;
      btnPreloadCache.disabled = total <= 0;
      const rec = total > 0 ? getPreloadedSectionRecord(getPreloadSectionKey()) : null;
      const isCached = !!(rec && Number(rec.total) === total);
      btnPreloadCache.classList.toggle('btn-preload-success', isCached);
      if (isCached) {
        if (preloadBtnIcon) preloadBtnIcon.textContent = '✓';
        const timeFormatted = rec.elapsedSec ? formatCatalogPreloadElapsed(rec.elapsedSec) : '';
        const text = timeFormatted
          ? tt('catalog.btn_preload_done_time', { time: timeFormatted }, `Раздел в кэше (${timeFormatted})`)
          : tt('catalog.btn_preload_done', {}, 'Раздел в кэше');
        if (preloadBtnText) preloadBtnText.textContent = text;
      } else {
        if (preloadBtnIcon) preloadBtnIcon.textContent = '⚡';
        if (preloadBtnText) preloadBtnText.textContent = tt('catalog.btn_preload', {}, 'Прогрузить раздел');
      }
    }

    function cancelSectionPreload() {
      if (preloadAbortController) {
        try { preloadAbortController.abort(); } catch (e) { }
        preloadAbortController = null;
      }
      preloadRunning = false;
      preloadActiveKey = '';
      if (preloadSpinner) preloadSpinner.style.display = 'none';
      if (preloadProgressWrap) preloadProgressWrap.style.display = 'none';
      syncPreloadButtonUi();
    }

    async function handleCatalogPreloadCache() {
      if (!isPreloadEligibleSection() || preloadRunning) return;
      const expectedTotal = Number(state.total) || 0;
      if (expectedTotal <= 0) return;

      const sectionKey = getPreloadSectionKey();
      const startTime = performance.now();

      if (preloadAbortController) {
        try { preloadAbortController.abort(); } catch (e) { }
      }
      preloadAbortController = new AbortController();
      const signal = preloadAbortController.signal;
      preloadRunning = true;
      preloadActiveKey = sectionKey;
      syncPreloadButtonUi();

      if (preloadProgressWrap) preloadProgressWrap.style.display = 'flex';
      if (preloadProgressBar) {
        preloadProgressBar.style.width = '0%';
        preloadProgressBar.classList.remove('completed');
      }
      if (preloadProgressPercent) preloadProgressPercent.textContent = '0%';
      if (preloadProgressCount) preloadProgressCount.textContent = `0 / ${expectedTotal}`;
      if (preloadProgressText) preloadProgressText.textContent = tt('catalog.preload_in_progress', {}, 'Кэширование раздела в память...');
      if (preloadSubText) preloadSubText.textContent = '';
      if (preloadSpinner) preloadSpinner.style.display = 'inline-block';

      try {
        const resp = await fetch('/api/catalog/preload_cache', {
          method: 'POST',
          headers: {
            'Accept': 'application/x-ndjson, application/json',
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({
            section: state.section,
            group: state.groupId || '',
            cat: state.catId || '',
            bb_mode: state.bbMode,
            q: state.search || '',
            gender: state.gender || 'all',
            age: state.age || 'all',
            outfit: state.outfit || 'all',
            room: state.room || 'all',
            style: state.style || 'all',
            status: state.status || 'all',
            sort: state.sort || 'name_asc',
          }),
          signal,
        });

        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);

        const reader = resp.body.getReader();
        const decoder = new TextDecoder('utf-8');
        let buffer = '';

        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split('\n');
          buffer = lines.pop();

          for (const line of lines) {
            if (!line.trim()) continue;
            let msg;
            try { msg = JSON.parse(line); } catch (e) { continue; }

            if (msg.type === 'progress') {
              const pct = Math.max(0, Math.min(100, msg.percent || 0));
              if (preloadProgressBar) preloadProgressBar.style.width = `${pct}%`;
              if (preloadProgressPercent) preloadProgressPercent.textContent = `${pct}%`;
              if (preloadProgressCount) preloadProgressCount.textContent = `${msg.current || 0} / ${msg.total || expectedTotal}`;
              if (preloadSubText) preloadSubText.textContent = msg.name ? `• ${msg.name}` : '';
            } else if (msg.type === 'done') {
              const finalTotal = Number(msg.total) || expectedTotal;
              if (preloadProgressBar) {
                preloadProgressBar.style.width = '100%';
                preloadProgressBar.classList.add('completed');
              }
              if (preloadProgressPercent) preloadProgressPercent.textContent = '100%';
              if (preloadProgressCount) preloadProgressCount.textContent = `${finalTotal} / ${finalTotal}`;
              if (preloadProgressText) preloadProgressText.textContent = tt('catalog.preload_completed', {}, '✓ Раздел полностью закэширован!');
              if (preloadSubText) preloadSubText.textContent = '';
              if (preloadSpinner) preloadSpinner.style.display = 'none';

              // Warm browser image cache for currently rendered cards
              if (Array.isArray(state.items)) {
                state.items.slice(0, 120).forEach(it => {
                  if (it) {
                    const img = new Image();
                    img.src = thumbUrlFor(it);
                  }
                });
              }

              const elapsedMs = Math.max(100, performance.now() - startTime);
              const elapsedSec = (elapsedMs / 1000).toFixed(1);
              const timeFormatted = formatCatalogPreloadElapsed(elapsedSec);

              savePreloadedSectionRecord(sectionKey, {
                total: finalTotal,
                elapsedSec,
                timestamp: Date.now(),
              });

              preloadRunning = false;
              preloadActiveKey = '';
              syncPreloadButtonUi();

              if (typeof window.showToast === 'function') {
                window.showToast(
                  tt('catalog.preload_toast_success', { time: timeFormatted }, `Все моды раздела успешно закэшированы за ${timeFormatted}!`),
                  'success'
                );
              }

              setTimeout(() => {
                if (preloadProgressWrap && preloadProgressBar && preloadProgressBar.classList.contains('completed')) {
                  preloadProgressWrap.style.display = 'none';
                }
              }, 4000);
            } else if (msg.type === 'error') {
              throw new Error(msg.error || 'Preload error');
            }
          }
        }
      } catch (err) {
        if (err && err.name === 'AbortError') return;
        console.error('[GameCatalog] Section preload error:', err);
        preloadRunning = false;
        preloadActiveKey = '';
        if (preloadSpinner) preloadSpinner.style.display = 'none';
        if (preloadProgressWrap) preloadProgressWrap.style.display = 'none';
        syncPreloadButtonUi();
        const errMsg = tt('catalog.preload_error', { error: (err && err.message) || err }, `Ошибка при кэшировании: ${(err && err.message) || err}`);
        if (typeof window.showToast === 'function') {
          window.showToast(errMsg, 'error');
        }
      } finally {
        preloadAbortController = null;
        if (preloadRunning) {
          preloadRunning = false;
          preloadActiveKey = '';
          syncPreloadButtonUi();
        }
      }
    }

    function renderTree() {
      if (!treeEl) return;
      const t = state.tree;
      if (!t) {
        treeEl.innerHTML = `<div class="gc-tree-empty">${esc(tt('catalog.loading_tree', {}, 'Загрузка категорий...'))}</div>`;
        return;
      }
      if (casTotalBadge) casTotalBadge.textContent = String(t.casTotal || 0);
      if (bbTotalBadge) bbTotalBadge.textContent = String(t.bbTotal || 0);

      const q = (state.catSearch || '').trim().toLowerCase();
      const hideEmpty = state.hideEmpty;
      const secTotal = state.section === 'CAS' ? (t.casTotal || 0) : (t.bbTotal || 0);
      const isAllActive = !state.groupId && !state.catId;

      let html = `
        <button type="button" class="gc-tree-all-btn ${isAllActive ? 'active' : ''}" data-gc-all="1">
          <span>${esc(tt('catalog.cat_all_section', {}, 'Все категории раздела'))}</span>
          <span class="gc-count-pill">${secTotal}</span>
        </button>
      `;

      if (state.section === 'BuildBuy' && state.bbMode === 'room') {
        const rooms = Array.isArray(t.bbRooms) ? t.bbRooms : [];
        let visibleRooms = rooms.filter(r => {
          if (hideEmpty && (r.count || 0) === 0) return false;
          if (q) {
            const label = tt(r.i18nKey, {}, r.id).toLowerCase();
            return label.includes(q);
          }
          return true;
        });
        if (visibleRooms.length === 0) {
          html += `<div class="gc-tree-empty">${esc(tt('catalog.no_matching_cats', {}, 'Нет подходящих категорий'))}</div>`;
        } else {
          html += visibleRooms.map(r => {
            const active = state.catId === r.id;
            const label = tt(r.i18nKey, {}, r.id);
            return `
              <button type="button" class="gc-subcat-btn gc-room-btn ${active ? 'active' : ''}" data-gc-cat="${esc(r.id)}" data-gc-group="">
                <span class="gc-subcat-name"><span>${esc(label)}</span></span>
                <span class="gc-count-pill">${r.count || 0}</span>
              </button>
            `;
          }).join('');
        }
        treeEl.innerHTML = html;
        bindTreeClicks();
        return;
      }

      if (state.section === 'CAS') {
        const casTree = Array.isArray(t.casTree) ? t.casTree : [];
        let casRendered = 0;

        const nodeOrDescMatches = (node) => {
          const label = tt(node.i18nKey, {}, node.id).toLowerCase();
          if (label.includes(q)) return true;
          return (node.children || []).some(nodeOrDescMatches);
        };

        const renderCasList = (nodes, depth, forceShowAll) => {
          let outHtml = '';
          for (const node of nodes) {
            if (hideEmpty && (node.count || 0) === 0) continue;
            const nLabel = tt(node.i18nKey, {}, node.id);
            const selfMatches = !q || nLabel.toLowerCase().includes(q);
            const childMatches = !q || (node.children || []).some(nodeOrDescMatches);
            if (q && !forceShowAll && !selfMatches && !childMatches) continue;

            if (depth === 0) casRendered++;
            const children = Array.isArray(node.children) ? node.children : [];
            const visibleChildren = children.filter(ch => {
              if (hideEmpty && (ch.count || 0) === 0) return false;
              if (q && !selfMatches && !forceShowAll) return nodeOrDescMatches(ch);
              return true;
            });
            const hasKids = visibleChildren.length > 0;
            const isExpanded = q ? true : state.expandedCasNodes.has(node.id);
            const isActive = state.catId === node.id;

            outHtml += `
              <div class="gc-node-block is-depth-${depth} ${isExpanded ? '' : 'is-collapsed'}">
                <div class="gc-node-row is-depth-${depth} ${isActive ? 'active' : ''}">
                  ${hasKids
                    ? `<button type="button" class="gc-group-chev" data-gc-cas-toggle="${esc(node.id)}" title="${esc(tt('catalog.toggle_group', {}, 'Свернуть / развернуть'))}"><svg viewBox="0 0 24 24" width="22" height="22" fill="currentColor" aria-hidden="true"><path d="M5 8l7 9 7-9z"/></svg></button>`
                    : `<span class="gc-node-spacer"></span>`
                  }
                  <button type="button" class="gc-group-btn" data-gc-cas-select="${esc(node.id)}" data-gc-has-kids="${hasKids ? '1' : '0'}">
                    <span class="gc-subcat-name"><span>${esc(nLabel)}</span></span>
                    <span class="gc-count-pill">${node.count || 0}</span>
                  </button>
                </div>
                ${hasKids ? `<div class="gc-node-children is-depth-${depth + 1}">${renderCasList(visibleChildren, depth + 1, forceShowAll || (q && selfMatches))}</div>` : ''}
              </div>
            `;
          }
          return outHtml;
        };

        const casHtml = renderCasList(casTree, 0, false);
        html += casRendered === 0
          ? `<div class="gc-tree-empty">${esc(tt('catalog.no_matching_cats', {}, 'Нет подходящих категорий'))}</div>`
          : casHtml;
        treeEl.innerHTML = html;
        bindTreeClicks();
        return;
      }

      const groups = state.section === 'CAS' ? (t.casGroups || []) : (t.bbFuncGroups || []);
      let renderedGroups = 0;

      for (const grp of groups) {
        const gLabel = tt(grp.i18nKey, {}, grp.id);
        const gMatches = q && gLabel.toLowerCase().includes(q);
        const subcats = (grp.subcats || []).filter(sub => {
          if (hideEmpty && (sub.count || 0) === 0) return false;
          if (q && !gMatches) {
            return tt(sub.i18nKey, {}, sub.id).toLowerCase().includes(q);
          }
          return true;
        });

        if (hideEmpty && (grp.count || 0) === 0 && subcats.length === 0) continue;
        if (q && !gMatches && subcats.length === 0) continue;

        renderedGroups++;
        const collKey = `${state.section}:${grp.id}`;
        const isCollapsed = !q && state.collapsedGroups.has(collKey);
        const grpActive = state.groupId === grp.id && !state.catId;

        html += `
          <div class="gc-group-block ${isCollapsed ? 'is-collapsed' : ''}" data-gc-group-block="${esc(grp.id)}">
            <div class="gc-group-row ${grpActive ? 'active' : ''}">
              <button type="button" class="gc-group-chev" data-gc-toggle="${esc(grp.id)}" title="${esc(tt('catalog.toggle_group', {}, 'Свернуть / развернуть'))}"><svg viewBox="0 0 24 24" width="22" height="22" fill="currentColor" aria-hidden="true"><path d="M5 8l7 9 7-9z"/></svg></button>
              <button type="button" class="gc-group-btn" data-gc-select-group="${esc(grp.id)}">
                <span class="gc-subcat-name"><span>${esc(gLabel)}</span></span>
                <span class="gc-count-pill">${grp.count || 0}</span>
              </button>
            </div>
            <div class="gc-subcats-list">
              ${subcats.map(sub => {
                const subActive = state.catId === sub.id && state.groupId === grp.id;
                const sLabel = tt(sub.i18nKey, {}, sub.id);
                return `
                  <button type="button" class="gc-subcat-btn ${subActive ? 'active' : ''}" data-gc-group="${esc(grp.id)}" data-gc-cat="${esc(sub.id)}">
                    <span class="gc-subcat-name"><span>${esc(sLabel)}</span></span>
                    <span class="gc-count-pill">${sub.count || 0}</span>
                  </button>
                `;
              }).join('')}
            </div>
          </div>
        `;
      }

      if (renderedGroups === 0) {
        html += `<div class="gc-tree-empty">${esc(tt('catalog.no_matching_cats', {}, 'Нет подходящих категорий'))}</div>`;
      }

      treeEl.innerHTML = html;
      bindTreeClicks();
    }

    function bindTreeClicks() {
      if (!treeEl) return;
      treeEl.querySelectorAll('[data-gc-cas-toggle]').forEach(btn => {
        btn.addEventListener('click', (e) => {
          e.stopPropagation();
          const nid = btn.dataset.gcCasToggle;
          if (!nid) return;
          if (state.expandedCasNodes.has(nid)) state.expandedCasNodes.delete(nid);
          else state.expandedCasNodes.add(nid);
          const prevTreeTop = treeEl.scrollTop;
          renderTree();
          treeEl.scrollTop = prevTreeTop;
          persistSessionState();
        });
      });
      treeEl.querySelectorAll('[data-gc-cas-select]').forEach(btn => {
        btn.addEventListener('click', () => {
          const nid = btn.dataset.gcCasSelect || '';
          const hasKids = btn.dataset.gcHasKids === '1';
          if (hasKids && nid && !state.expandedCasNodes.has(nid)) {
            state.expandedCasNodes.add(nid);
          }
          state.pendingRestore = false;
          state.pendingRestoreTree = false;
          state.showAllDisabled = false;
          syncDisabledBannerUi();
          state.groupId = '';
          state.catId = nid;
          const prevTreeTop = treeEl.scrollTop;
          renderTree();
          treeEl.scrollTop = prevTreeTop;
          persistSessionState();
          fetchItems(false);
        });
      });
      treeEl.querySelectorAll('[data-gc-all]').forEach(btn => {
        btn.addEventListener('click', () => {
          state.pendingRestore = false;
          state.pendingRestoreTree = false;
          state.showAllDisabled = false;
          syncDisabledBannerUi();
          state.groupId = '';
          state.catId = '';
          const prevTreeTop = treeEl.scrollTop;
          renderTree();
          treeEl.scrollTop = prevTreeTop;
          persistSessionState();
          fetchItems(false);
        });
      });
      treeEl.querySelectorAll('[data-gc-toggle]').forEach(btn => {
        btn.addEventListener('click', (e) => {
          e.stopPropagation();
          const gid = btn.dataset.gcToggle;
          const k = `${state.section}:${gid}`;
          if (state.collapsedGroups.has(k)) state.collapsedGroups.delete(k);
          else state.collapsedGroups.add(k);
          const prevTreeTop = treeEl.scrollTop;
          renderTree();
          treeEl.scrollTop = prevTreeTop;
          persistSessionState();
        });
      });
      treeEl.querySelectorAll('[data-gc-select-group]').forEach(btn => {
        btn.addEventListener('click', () => {
          state.pendingRestore = false;
          state.pendingRestoreTree = false;
          state.showAllDisabled = false;
          syncDisabledBannerUi();
          state.groupId = btn.dataset.gcSelectGroup || '';
          state.catId = '';
          const prevTreeTop = treeEl.scrollTop;
          renderTree();
          treeEl.scrollTop = prevTreeTop;
          persistSessionState();
          fetchItems(false);
        });
      });
      treeEl.querySelectorAll('[data-gc-cat]').forEach(btn => {
        btn.addEventListener('click', () => {
          state.pendingRestore = false;
          state.pendingRestoreTree = false;
          state.showAllDisabled = false;
          syncDisabledBannerUi();
          state.groupId = btn.dataset.gcGroup || '';
          state.catId = btn.dataset.gcCat || '';
          const prevTreeTop = treeEl.scrollTop;
          renderTree();
          treeEl.scrollTop = prevTreeTop;
          persistSessionState();
          fetchItems(false);
        });
      });
    }

    function updateBreadcrumb() {
      if (!activePathLabel) return;
      if (state.showAllDisabled) {
        activePathLabel.textContent = tt('catalog.disabled_view_label', {}, 'Все выключенные моды');
        if (activeCountPill) activeCountPill.textContent = String(state.total || 0);
        syncPreloadButtonUi();
        return;
      }
      const parts = [state.section === 'CAS' ? 'CAS' : 'Build/Buy'];
      const t = state.tree;
      if (state.section === 'CAS' && state.catId && t && Array.isArray(t.casTree)) {
        const findChain = (nodes, targetId) => {
          for (const n of nodes) {
            if (n.id === targetId) return [n];
            if (n.children && n.children.length) {
              const subChain = findChain(n.children, targetId);
              if (subChain) return [n, ...subChain];
            }
          }
          return null;
        };
        const chain = findChain(t.casTree, state.catId);
        if (chain && chain.length) {
          chain.forEach(n => parts.push(tt(n.i18nKey, {}, n.id)));
        } else {
          parts.push(state.catId);
        }
      } else if (state.section === 'BuildBuy' && state.bbMode === 'room' && state.catId && t) {
        const r = (t.bbRooms || []).find(x => x.id === state.catId);
        parts.push(r ? tt(r.i18nKey, {}, r.id) : state.catId);
      } else if (state.groupId && t) {
        const grpList = state.section === 'CAS' ? (t.casGroups || []) : (t.bbFuncGroups || []);
        const grp = grpList.find(x => x.id === state.groupId);
        if (grp) {
          parts.push(tt(grp.i18nKey, {}, grp.id));
          if (state.catId) {
            const sub = (grp.subcats || []).find(x => x.id === state.catId);
            if (sub) parts.push(tt(sub.i18nKey, {}, sub.id));
          }
        }
      } else {
        parts.push(tt('catalog.cat_all_section', {}, 'Все категории раздела'));
      }
      activePathLabel.textContent = parts.join('  ›  ');
      if (activeCountPill) activeCountPill.textContent = String(state.total || 0);
      syncPreloadButtonUi();
    }

    async function fetchTree() {
      try {
        const qs = new URLSearchParams({ status: state.status || 'all', t: String(Date.now()) });
        const r = await fetch(`/api/catalog/tree?${qs.toString()}`);
        const data = await r.json();
        if (data && data.success) {
          state.tree = data;
          state.disabledTotal = Number(data.disabledTotal) || 0;
          syncDisabledBannerUi();
          populateFilterSelects(data);
          ensureActiveCategoryExpanded(data);
          renderTree();
          updateBreadcrumb();
          if (state.pendingRestoreTree && treeEl) {
            state.pendingRestoreTree = false;
            if (state.savedTreeScrollTop > 0) {
              treeEl.scrollTop = state.savedTreeScrollTop;
            }
            const activeNode = treeEl.querySelector('.gc-tree-sub.active, .gc-tree-cas-node.active, .gc-tree-group-hdr.active, .gc-tree-all-btn.active');
            if (activeNode) {
              const tRect = treeEl.getBoundingClientRect();
              const nRect = activeNode.getBoundingClientRect();
              if (nRect.top < tRect.top || nRect.bottom > tRect.bottom) {
                activeNode.scrollIntoView({ block: 'center', behavior: 'instant' });
              }
            }
          }
        }
      } catch (e) { }
    }

    async function fetchItems(append = false, opts = {}) {
      if (!append && preloadRunning && getPreloadSectionKey() !== preloadActiveKey) {
        cancelSectionPreload();
      }
      if (state.loadingItems) return;
      state.loadingItems = true;
      const isRestoreInitial = !append && state.pendingRestore && !opts.skipRestore;
      const offset = append ? state.items.length : 0;
      if (!append && itemsGrid) {
        clearEditSelection();
        itemsGrid.innerHTML = `<div class="gc-grid-status"><span class="spinner"></span> ${esc(tt('catalog.loading_items', {}, 'Загрузка модов...'))}</div>`;
      }
      let fetchSucceeded = false;
      try {
        const qs = new URLSearchParams({
          section: state.showAllDisabled ? 'ALL' : state.section,
          group: state.showAllDisabled ? '' : state.groupId,
          cat: state.showAllDisabled ? '' : state.catId,
          bb_mode: state.bbMode,
          q: state.search,
          gender: state.gender,
          age: state.age,
          outfit: state.outfit,
          room: state.room,
          style: state.style,
          status: state.showAllDisabled ? 'disabled' : state.status,
          sort: state.sort,
          offset: String(offset),
          limit: '60',
          t: String(Date.now()),
        });
        const r = await fetch(`/api/catalog/items?${qs.toString()}`);
        const data = await r.json();
        if (data && data.success) {
          fetchSucceeded = true;
          const incoming = Array.isArray(data.items) ? data.items : [];
          state.items = append ? state.items.concat(incoming) : incoming;
          state.total = Number(data.total) || 0;
          state.hasMore = !!data.hasMore;
          renderItems(append, incoming, { preserveScroll: isRestoreInitial || !!opts.preserveScroll });
          updateBreadcrumb();
        }
      } catch (e) {
        if (itemsGrid && !append) {
          itemsGrid.innerHTML = `<div class="gc-grid-status">${esc(String(e))}</div>`;
        }
      } finally {
        state.loadingItems = false;
      }
      if (fetchSucceeded && isRestoreInitial) {
        await applyPendingItemsRestore();
      }
    }

    function buildMissingTexBadgeHtml() {
      const tip = tt(
        'card.missing_texture_tooltip',
        {},
        'У мода отсутствует текстура (Diffuse) — в игре может отображаться с ошибкой (бело-красная сетка со знаками вопроса)'
      );
      return `<span class="gc-card-missing-tex-badge" title="${esc(tip)}" data-i18n-title="card.missing_texture_tooltip" aria-label="${esc(tip)}"><svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 2.5L1.5 21h21L12 2.5zm0 5.6l6.7 11.4H5.3L12 8.1zm-1.1 3.7v4.7h2.2v-4.7h-2.2zm0 5.8v2h2.2v-2h-2.2z"/></svg></span>`;
    }

    function applyMissingTexBadgeToCatalog(relPath, isMissing) {
      const normTarget = String(relPath || '').replace(/\\/g, '/').trim().toLowerCase();
      if (!normTarget || !itemsGrid) return;
      const flag = Boolean(isMissing);
      state.items.forEach((it, idx) => {
        if (!it || it.isMerged) return;
        const rp = String(it.relPath || '').replace(/\\/g, '/').trim().toLowerCase();
        if (rp !== normTarget) return;
        it.hasMissingTexture = flag;
        const cardEl = itemsGrid.querySelector(`.gc-card[data-gc-idx="${idx}"]`);
        if (!cardEl) return;
        const thumbEl = cardEl.querySelector('.gc-card-thumb');
        if (!thumbEl) return;
        const existing = thumbEl.querySelector('.gc-card-missing-tex-badge');
        if (flag && !existing) {
          thumbEl.insertAdjacentHTML('beforeend', buildMissingTexBadgeHtml());
        } else if (!flag && existing) {
          existing.remove();
        }
      });
    }

    function scheduleCatalogMissingTextureCheck(itemsList) {
      if (!Array.isArray(itemsList) || itemsList.length === 0) return;
      const paths = [];
      const seen = new Set();
      for (const it of itemsList) {
        if (!it || it.section !== 'CAS' || it.isMerged || !it.relPath) continue;
        if (it.hasMissingTexture !== undefined) continue;
        const norm = String(it.relPath).replace(/\\/g, '/').trim().toLowerCase();
        if (!norm || seen.has(norm)) continue;
        seen.add(norm);
        paths.push(it.relPath);
        if (paths.length >= 200) break;
      }
      if (paths.length === 0) return;

      fetch('/api/folder/missing_textures', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ paths }),
      })
        .then(r => (r.ok ? r.json() : null))
        .then(res => {
          if (!res || !res.success) return;
          const missSet = new Set((res.missing || []).map(x => String(x || '').replace(/\\/g, '/').trim().toLowerCase()));
          const checkedSet = new Set(paths.map(x => String(x || '').replace(/\\/g, '/').trim().toLowerCase()));
          state.items.forEach(it => {
            if (!it || it.isMerged || !it.relPath) return;
            const norm = String(it.relPath).replace(/\\/g, '/').trim().toLowerCase();
            if (checkedSet.has(norm) && it.hasMissingTexture === undefined) {
              it.hasMissingTexture = missSet.has(norm);
            }
          });
          missSet.forEach(normRp => applyMissingTexBadgeToCatalog(normRp, true));
        })
        .catch(() => { });
    }

    function thumbUrlFor(item) {
      const params = new URLSearchParams({ path: item.relPath || '' });
      if (item.isMerged && item.subIndex !== null && item.subIndex !== undefined) {
        params.set('sub_index', String(item.subIndex));
        if (item.subName) params.set('sub_name', String(item.subName));
      }
      if (item.instanceHex) params.set('instance', String(item.instanceHex));
      params.set('v', '2');
      return `/api/package/thumbnail?${params.toString()}`;
    }

    function buildCardHtml(item, idx) {
      const active = state.selectedItemId === item.id;
      const checked = state.isEditMode && state.selectedIds.has(item.id);
      const disCls = item.isDisabled ? 'is-disabled' : '';
      const secCls = item.section === 'BuildBuy' ? 'is-bb' : 'is-cas';
      const folderDir = (item.relPath || '').includes('/') ? item.relPath.split('/').slice(0, -1).join('/') : '/';
      const badges = [];
      if (item.isDisabled) badges.push(`<span class="gc-badge gc-badge-off">🔴 ${esc(tt('catalog.badge_off', {}, 'Выкл'))}</span>`);
      if (item.isMerged) badges.push(`<span class="gc-badge gc-badge-merge">📦 ${esc(tt('catalog.badge_pack', {}, 'Пак'))}</span>`);
      if (item.section === 'BuildBuy' && Number(item.price) > 0) {
        badges.push(`<span class="gc-badge gc-badge-price">§ ${Number(item.price)}</span>`);
      }

      const catTag = item.section === 'CAS'
        ? tt(`catalog.cas_tree.${item.casCat}`, {}, item.casCat || '')
        : (item.bbCats && item.bbCats[0] ? tt(`catalog.bb.${item.bbCats[0].split(':')[1]}`, {}, item.bbCats[0].split(':')[1]) : '');

      return `
        <div class="gc-card ${secCls} ${active ? 'active' : ''} ${checked ? 'is-checked' : ''} ${disCls}" data-gc-idx="${idx}" tabindex="-1">
          <div class="gc-card-thumb">
            <span class="gc-edit-checkbox" aria-hidden="true"></span>
            <img src="${thumbUrlFor(item)}" loading="lazy" alt="" onerror="this.src='/default_thumb.png'">
            <div class="gc-card-badges-top">${badges.join('')}</div>
            ${item.hasMissingTexture ? buildMissingTexBadgeHtml() : ''}
          </div>
          <div class="gc-card-body">
            <div class="gc-card-title">${esc(item.displayName || item.fileName)}</div>
            <div class="gc-card-sub">
              <span class="gc-card-author">${esc(item.author || catTag || '—')}</span>
              <span class="gc-card-folder">📁 ${esc(folderDir || '/')}</span>
            </div>
          </div>
        </div>
      `;
    }

    function bindCardEvents(rootEl) {
      rootEl.querySelectorAll('.gc-card').forEach(cardEl => {
        const idx = Number(cardEl.dataset.gcIdx);
        const item = state.items[idx];
        if (!item) return;
        cardEl.addEventListener('click', (e) => {
          if (state.isEditMode) {
            handleEditCardSelection(idx, e.shiftKey);
            if (e.shiftKey || (e.target && e.target.closest && e.target.closest('.gc-edit-checkbox'))) {
              return;
            }
          }
          selectAndPreviewItem(item);
        });
        cardEl.addEventListener('contextmenu', (e) => showContextMenu(e, item));
        cardEl.addEventListener('mouseenter', (e) => showCardTooltip(e, item));
        cardEl.addEventListener('mousemove', (e) => positionCardTooltip(e));
        cardEl.addEventListener('mouseleave', hideCardTooltip);
      });
    }

    function renderItems(append = false, newlyAdded = [], opts = {}) {
      if (!itemsGrid) return;
      if (!append) {
        if (state.items.length === 0) {
          itemsGrid.innerHTML = `<div class="gc-grid-status">🔍 ${esc(tt('catalog.no_items_found', {}, 'Моды по выбранным фильтрам не найдены.'))}</div>`;
        } else {
          itemsGrid.innerHTML = state.items.map((it, idx) => buildCardHtml(it, idx)).join('');
          bindCardEvents(itemsGrid);
          scheduleCatalogMissingTextureCheck(state.items);
        }
        if (itemsScroll && !opts.preserveScroll) itemsScroll.scrollTop = 0;
      } else if (newlyAdded.length > 0) {
        const startIdx = state.items.length - newlyAdded.length;
        const frag = document.createElement('div');
        frag.innerHTML = newlyAdded.map((it, k) => buildCardHtml(it, startIdx + k)).join('');
        bindCardEvents(frag);
        while (frag.firstElementChild) {
          itemsGrid.appendChild(frag.firstElementChild);
        }
        scheduleCatalogMissingTextureCheck(newlyAdded);
      }
      if (loadMoreWrap) loadMoreWrap.style.display = state.hasMore ? 'flex' : 'none';
    }

    async function applyPendingItemsRestore() {
      if (!state.pendingRestore) return;
      if (!modal.classList.contains('active')) {
        state.pendingRestore = false;
        return;
      }
      const targetId = state.selectedItemId || '';
      const maxRestoreItems = Math.max(300, state.savedSelectedIndex >= 0 ? state.savedSelectedIndex + 60 : 240);
      while (
        state.pendingRestore &&
        targetId &&
        !state.items.some(it => it && it.id === targetId) &&
        state.hasMore &&
        state.items.length < maxRestoreItems
      ) {
        await fetchItems(true, { preserveScroll: true, skipRestore: true });
        if (!modal.classList.contains('active') || !state.pendingRestore) break;
      }
      if (!state.pendingRestore) return;
      state.pendingRestore = false;

      if (itemsScroll) {
        itemsScroll.scrollTop = Math.max(0, state.savedItemsScrollTop || 0);
      }

      if (targetId) {
        const targetIdx = state.items.findIndex(it => it && it.id === targetId);
        if (targetIdx >= 0) {
          const item = state.items[targetIdx];
          selectAndPreviewItem(item, { skipPersist: true });
          const cardEl = itemsGrid ? itemsGrid.querySelector(`[data-gc-idx="${targetIdx}"]`) : null;
          if (cardEl) {
            if (itemsScroll) {
              const sRect = itemsScroll.getBoundingClientRect();
              const cRect = cardEl.getBoundingClientRect();
              if (state.savedItemsScrollTop <= 0 || cRect.bottom < sRect.top + 8 || cRect.top > sRect.bottom - 8) {
                cardEl.scrollIntoView({ block: 'center', behavior: 'instant' });
              }
            } else {
              cardEl.scrollIntoView({ block: 'center', behavior: 'instant' });
            }
            try { cardEl.focus({ preventScroll: true }); } catch (e) { }
          }
        } else {
          state.selectedItem = null;
          if (previewEmpty) previewEmpty.style.display = 'flex';
          const vl = document.getElementById('viewportLoadingOverlay');
          if (vl) vl.style.display = 'none';
        }
      }
      persistSessionState();
    }

    function selectAndPreviewItem(item, opts = {}) {
      if (!item) return;
      state.selectedItemId = item.id;
      const foundIdx = state.items.findIndex(it => it && it.id === item.id);
      if (foundIdx >= 0) state.savedSelectedIndex = foundIdx;
      state.selectedItem = item;
      if (itemsGrid) {
        itemsGrid.querySelectorAll('.gc-card').forEach(c => {
          const idx = Number(c.dataset.gcIdx);
          const it = state.items[idx];
          c.classList.toggle('active', !!(it && it.id === item.id));
        });
      }
      if (state.hide3d) {
        state.hide3d = false;
        localStorage.setItem('zs_gc_hide_3d', '0');
        applyLayoutPrefs();
      }
      if (previewEmpty) previewEmpty.style.display = 'none';
      if (typeof window.dock3DViewportTo === 'function' && previewHost) {
        window.dock3DViewportTo(previewHost);
      }
      if (typeof window.sync3DSidebarDescUi === 'function') window.sync3DSidebarDescUi(true);
      if (typeof window.previewCatalogItemIn3D === 'function') {
        window.previewCatalogItemIn3D(item);
      } else if (typeof window.open3DViewer === 'function') {
        window.open3DViewer(item.relPath, false);
      }
      if (!opts.skipPersist) {
        persistSessionState();
      }
    }

    async function executeToggleItemEnabled(item) {
      if (!item || !item.relPath) return;
      try {
        const res = await fetch('/api/package/toggle_enabled', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ path: item.relPath }),
        });
        const data = await res.json();
        if (!data || !data.success) {
          if (typeof window.showToast === 'function') window.showToast((data && data.error) || 'Error', 'error');
          return;
        }
        const oldPath = item.relPath;
        const oldNorm = oldPath.replace(/\\/g, '/');
        const newPath = String(data.new_path || data.path || oldPath).replace(/\\/g, '/');
        const isDis = !!data.is_disabled;
        const newName = newPath.split('/').pop();
        item.relPath = newPath;
        item.fileName = newName;
        item.isDisabled = isDis;
        state.items.forEach(it => {
          if ((it.relPath || '').replace(/\\/g, '/') === oldNorm) {
            it.relPath = newPath;
            it.fileName = newName;
            it.isDisabled = isDis;
          }
        });
        if (state.selectedItem && (state.selectedItem.relPath || '').replace(/\\/g, '/') === oldNorm) {
          state.selectedItem.relPath = newPath;
          state.selectedItem.fileName = newName;
          state.selectedItem.isDisabled = isDis;
        }
        state.folderNeedsRefresh = true;
        if (typeof window.showToast === 'function') {
          window.showToast(
            isDis ? tt('catalog.toast_disabled', { name: newName }, `Отключен: ${newName}`) : tt('catalog.toast_enabled', { name: newName }, `Включен: ${newName}`),
            isDis ? 'info' : 'success'
          );
        }
        await fetchTree();
        if (state.status !== 'all') {
          await fetchItems(false);
        } else {
          renderItems(false);
        }
      } catch (e) {
        if (typeof window.showToast === 'function') window.showToast(String(e), 'error');
      }
    }

    async function toggleItemEnabled(item) {
      if (!item || !item.relPath) return;
      const pathLower = String(item.relPath || '').toLowerCase();
      const isDisabling = !item.isDisabled && !pathLower.endsWith('.packageoff') && !pathLower.endsWith('.ts4scriptoff');
      const isMergedPack = Boolean(item.isMerged);
      if (isDisabling && isMergedPack) {
        const packName = item.fileName || String(item.relPath).split(/[\\/]/).pop() || '';
        const subName = item.subName || item.displayName || packName;
        const title = tt('modal_disable.merge_pack_title', {}, 'Этот мод находится в Merge-паке. Выключить весь Merge-пак?');
        const warning = tt(
          'modal_disable.merge_pack_warning',
          { submod: subName, pack: packName },
          `Внимание: мод «${subName}» находится внутри Merge-пака «${packName}». Отключить отдельный мод внутри пака нельзя — будет выключен весь Merge-пак целиком, и все моды внутри него перестанут загружаться в игре.`
        );
        if (typeof window.openMergePackDisableConfirmModal === 'function') {
          window.openMergePackDisableConfirmModal({
            relPath: item.relPath,
            packName,
            subName,
            title,
            warning,
            fallbackSize: Number(item.packSize) || 0,
            onConfirm: () => executeToggleItemEnabled(item),
          });
        } else if (typeof window.openDisableConfirmModal === 'function') {
          window.openDisableConfirmModal(
            title,
            [{ name: packName, relPath: item.relPath, size: Number(item.packSize) || 0 }],
            () => executeToggleItemEnabled(item),
            { warning }
          );
        } else if (window.confirm(`${title}\n\n${warning}`)) {
          await executeToggleItemEnabled(item);
        }
        return;
      }
      await executeToggleItemEnabled(item);
    }

    function openDeleteConfirm(item) {
      if (!item || !deleteModal) return;
      state.pendingDeleteItem = item;
      state.pendingDeleteItems = [item];
      const isMergedSub = Boolean(item.isMerged);
      if (deleteModalTitleEl) {
        const titleKey = isMergedSub ? 'catalog.delete_submod_title' : 'catalog.delete_modal_title';
        deleteModalTitleEl.setAttribute('data-i18n', titleKey);
        deleteModalTitleEl.textContent = tt(
          titleKey,
          {},
          isMergedSub ? 'Удалить мод из Merge-пака?' : 'Удалить файл мода?'
        );
      }
      if (deleteModalDescEl) {
        const descKey = isMergedSub ? 'catalog.delete_submod_desc' : 'catalog.delete_modal_desc';
        deleteModalDescEl.setAttribute('data-i18n', descKey);
        deleteModalDescEl.textContent = tt(
          descKey,
          {},
          isMergedSub
            ? 'Выбранный мод будет удалён только из этого Merge-пака (остальные моды в паке сохранятся):'
            : 'Этот .package файл будет перемещён в Корзину Windows:'
        );
      }
      if (deleteFileNameEl) {
        deleteFileNameEl.classList.remove('is-bulk-list');
        deleteFileNameEl.textContent = isMergedSub
          ? `${item.subName || item.displayName || ''}  (${item.fileName || item.relPath})`
          : (item.fileName || item.relPath);
      }
      if (btnDeleteConfirm) {
        btnDeleteConfirm.setAttribute('data-i18n', 'catalog.btn_confirm_delete');
        btnDeleteConfirm.textContent = tt('catalog.btn_confirm_delete', {}, 'Удалить файл');
      }
      if (deleteMergeWarnEl) {
        deleteMergeWarnEl.style.display = 'none';
      }
      syncGcBackupUi();
      deleteModal.style.display = 'flex';
      if (typeof window.bringModalToFront === 'function') {
        window.bringModalToFront(deleteModal);
      }
    }

    async function chooseGcBackupFolder() {
      let folder = null;
      const promptTitle = tt('modcheck.prompt_select_backup_folder', {}, 'Укажите папку для сохранения резервных копий удаляемых модов:');
      try {
        if (window.electronAPI && typeof window.electronAPI.selectFolder === 'function') {
          folder = await window.electronAPI.selectFolder({ title: promptTitle });
        }
      } catch (e) {
        console.warn('[GameCatalog] selectFolder failed, fallback to prompt:', e);
      }
      if (!folder && (!window.electronAPI || typeof window.electronAPI.selectFolder !== 'function')) {
        const cur = localStorage.getItem(BACKUP_FOLDER_KEY) || '';
        folder = window.prompt(promptTitle, cur);
      }
      if (folder && folder.trim()) {
        const cleanPath = folder.trim();
        localStorage.setItem(BACKUP_FOLDER_KEY, cleanPath);
        return cleanPath;
      }
      return null;
    }

    function syncGcBackupUi() {
      const savedFolder = (localStorage.getItem(BACKUP_FOLDER_KEY) || '').trim();
      const pref = localStorage.getItem(BACKUP_ENABLED_KEY);
      const isEnabled = pref === 'true' && Boolean(savedFolder);
      if (cbDeleteBackup) cbDeleteBackup.checked = isEnabled;
      if (deleteBackupFolderPathEl) {
        if (savedFolder) {
          deleteBackupFolderPathEl.textContent = savedFolder;
          deleteBackupFolderPathEl.title = savedFolder;
        } else {
          const notSelectedText = tt('modcheck.delete_backup_not_selected', {}, '(Не выбрана — нажмите кнопку выбора)');
          deleteBackupFolderPathEl.textContent = notSelectedText;
          deleteBackupFolderPathEl.title = '';
        }
      }
      if (deleteBackupFolderWrap) {
        deleteBackupFolderWrap.classList.toggle('is-dimmed', !isEnabled);
      }
    }

    function openBulkDeleteConfirm() {
      if (!deleteModal || state.selectedIds.size === 0) return;
      const items = state.items.filter(it => it && it.id && state.selectedIds.has(it.id));
      if (items.length === 0) return;
      if (items.length === 1) {
        openDeleteConfirm(items[0]);
        return;
      }

      state.pendingDeleteItem = items[0];
      state.pendingDeleteItems = items;

      const fileSet = new Set();
      let mergedCount = 0;
      items.forEach(it => {
        if (it.isMerged) mergedCount++;
        else if (it.relPath) fileSet.add(String(it.relPath).replace(/\\/g, '/').trim().toLowerCase());
      });
      const filesCount = fileSet.size;
      const totalCount = items.length;

      if (deleteModalTitleEl) {
        deleteModalTitleEl.removeAttribute('data-i18n');
        deleteModalTitleEl.textContent = tt('catalog.delete_bulk_title', { count: totalCount }, `Удалить выбранные моды (${totalCount})?`);
      }
      if (deleteModalDescEl) {
        deleteModalDescEl.removeAttribute('data-i18n');
        if (filesCount > 0 && mergedCount > 0) {
          deleteModalDescEl.textContent = tt(
            'catalog.delete_bulk_desc_mixed',
            { files: filesCount, merged: mergedCount },
            `Отдельные файлы (${filesCount}) будут перемещены в Корзину Windows, а моды из Merge-паков (${mergedCount}) будут удалены только из паков:`
          );
        } else if (mergedCount > 0) {
          deleteModalDescEl.textContent = tt(
            'catalog.delete_bulk_desc_merged',
            {},
            'Выбранные моды будут удалены из соответствующих Merge-паков (остальные моды в паках сохранятся):'
          );
        } else {
          deleteModalDescEl.textContent = tt(
            'catalog.delete_bulk_desc_files',
            {},
            'Выбранные .package файлы будут перемещены в Корзину Windows:'
          );
        }
      }
      if (deleteFileNameEl) {
        deleteFileNameEl.classList.add('is-bulk-list');
        deleteFileNameEl.innerHTML = items.map(it => {
          const title = esc(it.isMerged ? (it.subName || it.displayName || it.fileName) : (it.fileName || it.relPath));
          const meta = it.isMerged ? ` <span class="gc-delete-bulk-pack">(${esc(it.fileName || it.relPath)})</span>` : '';
          return `<div class="gc-delete-bulk-row">${it.isMerged ? '📦' : '📄'} <span>${title}${meta}</span></div>`;
        }).join('');
      }
      if (btnDeleteConfirm) {
        btnDeleteConfirm.removeAttribute('data-i18n');
        btnDeleteConfirm.textContent = tt('catalog.btn_confirm_delete_bulk', { count: totalCount }, `Удалить (${totalCount})`);
      }
      if (deleteMergeWarnEl) {
        deleteMergeWarnEl.style.display = 'none';
      }
      syncGcBackupUi();
      deleteModal.style.display = 'flex';
      if (typeof window.bringModalToFront === 'function') {
        window.bringModalToFront(deleteModal);
      }
    }

    function closeDeleteConfirm() {
      state.pendingDeleteItem = null;
      state.pendingDeleteItems = [];
      if (deleteModal) deleteModal.style.display = 'none';
    }

    async function executeDelete() {
      const itemsToDelete = (Array.isArray(state.pendingDeleteItems) && state.pendingDeleteItems.length > 0)
        ? state.pendingDeleteItems
        : (state.pendingDeleteItem ? [state.pendingDeleteItem] : []);
      if (itemsToDelete.length === 0) return;

      let backupDir = '';
      if (cbDeleteBackup && cbDeleteBackup.checked) {
        backupDir = (localStorage.getItem(BACKUP_FOLDER_KEY) || '').trim();
        if (!backupDir) {
          backupDir = (await chooseGcBackupFolder()) || '';
          syncGcBackupUi();
        }
        if (!backupDir) {
          if (typeof window.showToast === 'function') {
            window.showToast(
              tt('catalog.toast_backup_folder_required', {}, 'Укажите папку для резервной копии или снимите галочку бэкапа'),
              'warning'
            );
          }
          return;
        }
      }

      if (btnDeleteConfirm) btnDeleteConfirm.disabled = true;
      let deletedCount = 0;
      let failedCount = 0;
      let firstError = '';
      const deletedStandalonePaths = new Set();
      const deletedItemIds = new Set();

      try {
        const standaloneMap = new Map();
        const mergedGroups = new Map();
        itemsToDelete.forEach(it => {
          if (!it || !it.relPath) return;
          const norm = String(it.relPath).replace(/\\/g, '/').trim().toLowerCase();
          if (it.isMerged) {
            if (!mergedGroups.has(norm)) {
              mergedGroups.set(norm, { relPath: it.relPath, items: [] });
            }
            mergedGroups.get(norm).items.push(it);
          } else if (!standaloneMap.has(norm)) {
            standaloneMap.set(norm, { item: it, count: 1 });
          } else {
            standaloneMap.get(norm).count++;
          }
        });

        for (const [norm, entry] of standaloneMap.entries()) {
          try {
            const payload = { path: entry.item.relPath };
            if (backupDir) payload.backup_dir = backupDir;
            const res = await fetch('/api/package/delete_file', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify(payload),
            });
            const data = await res.json();
            if (data && data.success) {
              deletedCount += entry.count;
              deletedStandalonePaths.add(norm);
              itemsToDelete.forEach(it => {
                if (!it.isMerged && String(it.relPath || '').replace(/\\/g, '/').trim().toLowerCase() === norm && it.id) {
                  deletedItemIds.add(it.id);
                }
              });
            } else {
              if (!firstError && data && data.error) firstError = data.error;
              failedCount += entry.count;
            }
          } catch (e) {
            if (!firstError) firstError = String(e);
            failedCount += entry.count;
          }
        }

        for (const grp of mergedGroups.values()) {
          const modNames = [];
          const subIndices = [];
          grp.items.forEach(it => {
            const nm = it.subName || it.displayName || '';
            if (nm) modNames.push(nm);
            if (it.subIndex !== null && it.subIndex !== undefined && it.subIndex !== '') {
              subIndices.push(Number(it.subIndex));
            }
          });
          const payload = {
            path: grp.relPath,
            mod_names: modNames,
          };
          if (backupDir) payload.backup_dir = backupDir;
          if (subIndices.length === grp.items.length && subIndices.length > 0) {
            payload.sub_indices = subIndices;
          }
          try {
            const res = await fetch('/api/package/delete_mod', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify(payload),
            });
            const data = await res.json();
            if (data && data.success) {
              deletedCount += grp.items.length;
              grp.items.forEach(it => {
                if (it.id) deletedItemIds.add(it.id);
              });
            } else {
              if (!firstError && data && data.error) firstError = data.error;
              failedCount += grp.items.length;
            }
          } catch (e) {
            if (!firstError) firstError = String(e);
            failedCount += grp.items.length;
          }
        }

        const singleItem = itemsToDelete.length === 1 ? itemsToDelete[0] : null;
        closeDeleteConfirm();
        if (deletedCount > 0) {
          state.folderNeedsRefresh = true;
          deletedItemIds.forEach(id => state.selectedIds.delete(id));
          updateBulkDeleteBtn();
          if (state.selectedItem) {
            const selNorm = String(state.selectedItem.relPath || '').replace(/\\/g, '/').trim().toLowerCase();
            if (deletedItemIds.has(state.selectedItem.id) || deletedStandalonePaths.has(selNorm)) {
              state.selectedItem = null;
              state.selectedItemId = '';
            }
          }
        }

        if (typeof window.showToast === 'function') {
          if (itemsToDelete.length === 1 && deletedCount > 0 && failedCount === 0 && singleItem) {
            const isMergedSub = Boolean(singleItem.isMerged);
            const subName = singleItem.subName || singleItem.displayName || '';
            const toastName = isMergedSub ? (subName || singleItem.fileName || singleItem.relPath) : (singleItem.fileName || singleItem.relPath);
            window.showToast(tt('catalog.toast_deleted', { name: toastName }, `Удалён: ${toastName}`), 'success');
          } else if (failedCount === 0 && deletedCount > 0) {
            window.showToast(tt('catalog.toast_bulk_deleted', { count: deletedCount }, `Удалено модов: ${deletedCount}`), 'success');
          } else if (deletedCount > 0) {
            window.showToast(tt('catalog.toast_bulk_deleted_partial', { deleted: deletedCount, failed: failedCount }, `Удалено: ${deletedCount}, ошибок: ${failedCount}`), 'warning');
          } else {
            window.showToast(firstError || 'Error deleting selected items', 'error');
          }
        }
        await Promise.all([fetchTree(), fetchItems(false)]);
      } catch (e) {
        if (typeof window.showToast === 'function') window.showToast(String(e), 'error');
      } finally {
        if (btnDeleteConfirm) btnDeleteConfirm.disabled = false;
      }
    }

    async function revealItem(item) {
      if (!item || !item.relPath) return;
      try {
        await fetch('/api/history/reveal', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ path: item.relPath }),
        });
      } catch (e) { }
    }

    async function openInS4S(item) {
      if (!item || !item.relPath) return;
      try {
        const res = await fetch('/api/s4s/open', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ path: item.relPath }),
        });
        const data = await res.json();
        if (data && !data.success && typeof window.showToast === 'function') {
          window.showToast(data.error || 'S4S Error', 'warning');
        }
      } catch (e) {
        if (typeof window.showToast === 'function') window.showToast(String(e), 'error');
      }
    }

    function editItemCategory(item) {
      if (!item) return;
      selectAndPreviewItem(item);
      setTimeout(() => {
        const btn = item.section === 'BuildBuy'
          ? document.getElementById('btnEditObjectTags')
          : document.getElementById('btnEditCasTags');
        if (btn) btn.click();
      }, 280);
    }

    function goToFolderInMain(item) {
      if (!item || !item.relPath) return;
      const parts = item.relPath.split('/');
      const dir = parts.length > 1 ? parts.slice(0, -1).join('/') : '';
      closeModal();
      if (typeof window.loadFolder === 'function') {
        window.loadFolder(dir);
      }
    }

    function searchItemInGoogle(item) {
      if (!item) return;
      const rawName = (item.isMerged ? (item.subName || item.displayName) : (item.displayName || item.fileName || '')) || '';
      const cleanName = rawName
        .replace(/\.package(off)?$/i, '')
        .replace(/[\s_]+package$/i, '')
        .trim();
      if (!cleanName) return;
      const hasSims4 = /sims\s*4/i.test(cleanName);
      const queryTerm = hasSims4 ? cleanName : `${cleanName} sims 4`;
      window.open(`https://www.google.com/search?q=${encodeURIComponent(queryTerm)}`, '_blank');
    }

    function openMergePackForItem(item) {
      if (!item || !item.relPath) return;
      if (typeof window.previewHouseholdMod === 'function') {
        window.previewHouseholdMod({
          path: item.relPath,
          relPath: item.relPath,
          name: item.subName || item.displayName || item.fileName,
          isMerged: true,
          subModName: item.subName || item.displayName,
          subModIndex: item.subIndex,
          instanceHex: item.instanceHex,
        });
      }
    }

    function openModDiagnostics(item) {
      if (item) selectAndPreviewItem(item);
      if (typeof window.openModCheckerModal === 'function') {
        window.openModCheckerModal();
      }
    }

    async function saveItemAs(item) {
      if (!item || !item.relPath) return;
      try {
        const res = await fetch('/api/package/save_as', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            path: item.relPath,
            sub_name: item.isMerged ? (item.subName || item.displayName || '') : '',
          }),
        });
        const data = await res.json();
        if (data && data.success) {
          if (typeof window.showToast === 'function') {
            window.showToast(tt('catalog.toast_saved_as', { path: data.saved_to || '' }, `Сохранено: ${data.saved_to || ''}`), 'success');
          }
        } else if (data && !data.canceled) {
          if (typeof window.showToast === 'function') window.showToast(data.error || 'Save Error', 'error');
        }
      } catch (e) {
        if (typeof window.showToast === 'function') window.showToast(String(e), 'error');
      }
    }

    function showContextMenu(e, item) {
      e.preventDefault();
      e.stopPropagation();
      hideCardTooltip();
      if (!ctxMenu || !item) return;

      const toggleLabel = item.isDisabled
        ? `🟢 ${tt('catalog.ctx_enable', {}, 'Включить мод')}`
        : `🔴 ${tt('catalog.ctx_disable', {}, 'Отключить мод')}`;

      const mergeEntry = item.isMerged
        ? `<div class="context-menu-item" data-gc-act="open_merge">📦 ${esc(tt('catalog.ctx_open_merge', {}, 'Просмотреть Merge-пак'))}</div>`
        : '';

      const isMultiSelected = state.isEditMode && state.selectedIds.size > 1 && state.selectedIds.has(item.id);
      const deleteLabel = isMultiSelected
        ? tt('catalog.ctx_delete_selected', { count: state.selectedIds.size }, `Удалить выбранные (${state.selectedIds.size})`)
        : tt('catalog.ctx_delete_mod', {}, 'Удалить');

      ctxMenu.innerHTML = `
        <div class="context-menu-item" data-gc-act="toggle">${esc(toggleLabel)}</div>
        ${mergeEntry}
        <div class="context-menu-divider"></div>
        <div class="context-menu-item" data-gc-act="reveal">📂 ${esc(tt('catalog.ctx_reveal', {}, 'Открыть расположение'))}</div>
        <div class="context-menu-item" data-gc-act="s4s" style="display:flex;align-items:center;gap:8px;"><img src="/s4s_icon.png" width="16" height="16" alt="S4S" style="border-radius:3px;object-fit:contain;flex-shrink:0;"><span>${esc(tt('catalog.ctx_open_s4s', {}, 'Открыть в Sims 4 Studio'))}</span></div>
        <div class="context-menu-item" data-gc-act="google">🔍 ${esc(tt('catalog.ctx_search_google', {}, 'Искать мод в Google'))}</div>
        <div class="context-menu-item" data-gc-act="modcheck">🩺 ${esc(tt('catalog.ctx_mod_check', {}, 'Диагностика модов'))}</div>
        <div class="context-menu-item" data-gc-act="save_as">💾 ${esc(tt('catalog.ctx_save_as', {}, 'Сохранить как'))}</div>
        <div class="context-menu-divider"></div>
        <div class="context-menu-item danger" data-gc-act="${isMultiSelected ? 'delete_bulk' : 'delete'}">🗑️ ${esc(deleteLabel)}</div>
      `;

      const modalZ = parseInt(window.getComputedStyle(modal).zIndex, 10) || 10000040;
      ctxMenu.style.setProperty('z-index', String(Math.max(10000100, modalZ + 40)), 'important');
      ctxMenu.style.display = 'block';
      const mw = ctxMenu.offsetWidth || 235;
      const mh = ctxMenu.offsetHeight || 280;
      const x = Math.min(e.clientX, window.innerWidth - mw - 10);
      const y = Math.min(e.clientY, window.innerHeight - mh - 10);
      ctxMenu.style.left = `${Math.max(8, x)}px`;
      ctxMenu.style.top = `${Math.max(8, y)}px`;

      ctxMenu.querySelectorAll('.context-menu-item').forEach(el => {
        el.addEventListener('click', () => {
          const act = el.dataset.gcAct;
          hideContextMenu();
          if (act === 'toggle') toggleItemEnabled(item);
          else if (act === 'open_merge') openMergePackForItem(item);
          else if (act === 'reveal') revealItem(item);
          else if (act === 's4s') openInS4S(item);
          else if (act === 'google') searchItemInGoogle(item);
          else if (act === 'modcheck') openModDiagnostics(item);
          else if (act === 'save_as') saveItemAs(item);
          else if (act === 'delete') openDeleteConfirm(item);
          else if (act === 'delete_bulk') openBulkDeleteConfirm();
        });
      });
    }

    function openModal() {
      loadPersistedSessionState();
      syncFilterControlsFromState();
      applyLayoutPrefs();
      syncSectionUi();
      syncDisabledBannerUi();
      modal.style.display = 'flex';
      modal.classList.add('active');

      if (window.i18n && typeof window.i18n.translateDOM === 'function') {
        window.i18n.translateDOM();
      }
      if (typeof window.dock3DViewportTo === 'function' && previewHost) {
        window.dock3DViewportTo(previewHost);
      }
      if (typeof window.sync3DSidebarDescUi === 'function') window.sync3DSidebarDescUi(true);
      if (previewEmpty) {
        previewEmpty.style.display = state.selectedItem ? 'none' : 'flex';
      }
      if (!state.selectedItem) {
        const vl = document.getElementById('viewportLoadingOverlay');
        if (vl) vl.style.display = 'none';
      }
      triggerScan(false);
    }

    function closeModal() {
      cancelSectionPreload();
      persistSessionState();
      stopPoll();
      hideCardTooltip();
      hideContextMenu();
      closeDiagMenu();
      closeDeleteConfirm();
      toggleEditMode(false);
      const vl = document.getElementById('viewportLoadingOverlay');
      if (vl) vl.style.display = 'none';
      modal.classList.remove('active');
      modal.style.display = 'none';
      if (typeof window.restore3DViewportFrom === 'function' && previewHost) {
        window.restore3DViewportFrom(previewHost);
      }
      if (state.folderNeedsRefresh && typeof window.loadFolder === 'function') {
        state.folderNeedsRefresh = false;
        const curF = typeof window.getCurrentFolderPath === 'function' ? window.getCurrentFolderPath() : '';
        window.loadFolder(curF || '');
      }
    }

    // Draggable splitters
    function setupResizer(resizerEl, side) {
      if (!resizerEl) return;
      let dragging = false;
      let startX = 0;
      let startW = 0;
      resizerEl.addEventListener('mousedown', (e) => {
        e.preventDefault();
        dragging = true;
        startX = e.clientX;
        const targetCol = side === 'left' ? leftCol : rightCol;
        startW = targetCol ? targetCol.getBoundingClientRect().width : 300;
        document.body.style.cursor = 'col-resize';
      });
      window.addEventListener('mousemove', (e) => {
        if (!dragging) return;
        const dx = e.clientX - startX;
        if (side === 'left' && leftCol) {
          const nw = Math.max(220, Math.min(460, startW + dx));
          leftCol.style.width = `${nw}px`;
          localStorage.setItem('zs_gc_left_w', String(Math.round(nw)));
        } else if (side === 'right' && rightCol) {
          const nw = Math.max(300, Math.min(760, startW - dx));
          rightCol.style.width = `${nw}px`;
          localStorage.setItem('zs_gc_right_w', String(Math.round(nw)));
          if (typeof window.updateThreeCanvasBounds === 'function') window.updateThreeCanvasBounds();
        }
      });
      window.addEventListener('mouseup', () => {
        if (!dragging) return;
        dragging = false;
        document.body.style.cursor = '';
        if (typeof window.updateThreeCanvasBounds === 'function') window.updateThreeCanvasBounds();
      });
    }
    setupResizer(resizerLeft, 'left');
    setupResizer(resizerRight, 'right');

    // Bind UI events
    if (btnClose) btnClose.addEventListener('click', closeModal);
    if (btnEditMode) btnEditMode.addEventListener('click', () => toggleEditMode());
    if (btnBulkDelete) btnBulkDelete.addEventListener('click', openBulkDeleteConfirm);
    if (itemsGrid) {
      itemsGrid.addEventListener('mousedown', (e) => {
        if (state.isEditMode && e.shiftKey) {
          e.preventDefault();
        }
      });
    }
    window.addEventListener('zs:language-changed', () => {
      if (state.isEditMode) toggleEditMode(true);
      updateBulkDeleteBtn();
      if (deleteModal && deleteModal.style.display !== 'none') syncGcBackupUi();
    });
    if (btnPreloadCache) btnPreloadCache.addEventListener('click', handleCatalogPreloadCache);
    if (btnPreloadCancel) btnPreloadCancel.addEventListener('click', cancelSectionPreload);
    if (btnRescan) btnRescan.addEventListener('click', () => triggerScan(true));
    if (btnToggle3d) {
      btnToggle3d.addEventListener('click', () => {
        state.hide3d = !state.hide3d;
        localStorage.setItem('zs_gc_hide_3d', state.hide3d ? '1' : '0');
        applyLayoutPrefs();
        if (!state.hide3d && typeof window.updateThreeCanvasBounds === 'function') {
          requestAnimationFrame(() => window.updateThreeCanvasBounds());
        }
      });
    }

    if (secCasBtn) {
      secCasBtn.addEventListener('click', () => {
        const wasDisabledView = state.showAllDisabled;
        state.showAllDisabled = false;
        syncDisabledBannerUi();
        if (state.section === 'CAS' && !wasDisabledView) return;
        state.pendingRestore = false;
        state.pendingRestoreTree = false;
        state.section = 'CAS';
        state.groupId = '';
        state.catId = '';
        syncSectionUi();
        renderTree();
        persistSessionState();
        fetchItems(false);
      });
    }
    if (secBbBtn) {
      secBbBtn.addEventListener('click', () => {
        const wasDisabledView = state.showAllDisabled;
        state.showAllDisabled = false;
        syncDisabledBannerUi();
        if (state.section === 'BuildBuy' && !wasDisabledView) return;
        state.pendingRestore = false;
        state.pendingRestoreTree = false;
        state.section = 'BuildBuy';
        state.groupId = '';
        state.catId = '';
        syncSectionUi();
        renderTree();
        persistSessionState();
        fetchItems(false);
      });
    }
    if (btnBbModeFunc) {
      btnBbModeFunc.addEventListener('click', () => {
        if (state.bbMode === 'function') return;
        state.pendingRestore = false;
        state.pendingRestoreTree = false;
        state.bbMode = 'function';
        state.groupId = '';
        state.catId = '';
        syncSectionUi();
        renderTree();
        persistSessionState();
        fetchItems(false);
      });
    }
    if (btnBbModeRoom) {
      btnBbModeRoom.addEventListener('click', () => {
        if (state.bbMode === 'room') return;
        state.pendingRestore = false;
        state.pendingRestoreTree = false;
        state.bbMode = 'room';
        state.groupId = '';
        state.catId = '';
        state.room = 'all';
        if (roomSelect) roomSelect.value = 'all';
        syncSectionUi();
        renderTree();
        persistSessionState();
        fetchItems(false);
      });
    }

    if (catSearchInput) {
      catSearchInput.addEventListener('input', () => {
        state.catSearch = catSearchInput.value || '';
        renderTree();
        persistSessionState();
      });
    }
    if (chkHideEmpty) {
      chkHideEmpty.checked = state.hideEmpty;
      chkHideEmpty.addEventListener('change', () => {
        state.hideEmpty = chkHideEmpty.checked;
        renderTree();
        persistSessionState();
      });
    }

    if (searchInput) {
      searchInput.addEventListener('input', () => {
        if (state.searchDebounce) clearTimeout(state.searchDebounce);
        state.searchDebounce = setTimeout(() => {
          state.pendingRestore = false;
          state.search = searchInput.value || '';
          persistSessionState();
          fetchItems(false);
        }, 200);
      });
    }
    if (sortSelect) {
      sortSelect.addEventListener('change', () => {
        state.pendingRestore = false;
        state.sort = sortSelect.value || 'name_asc';
        persistSessionState();
        fetchItems(false);
      });
    }
    if (statusSelect) {
      statusSelect.addEventListener('change', async () => {
        state.pendingRestore = false;
        state.pendingRestoreTree = false;
        state.status = statusSelect.value || 'all';
        if (state.status !== 'disabled') {
          state.showAllDisabled = false;
          syncDisabledBannerUi();
        }
        persistSessionState();
        await Promise.all([fetchTree(), fetchItems(false)]);
      });
    }
    if (btnShowDisabled) {
      btnShowDisabled.addEventListener('click', async () => {
        state.pendingRestore = false;
        state.pendingRestoreTree = false;
        state.showAllDisabled = !state.showAllDisabled;
        if (state.showAllDisabled) {
          state.status = 'disabled';
          if (statusSelect) statusSelect.value = 'disabled';
          state.groupId = '';
          state.catId = '';
        } else {
          state.status = 'all';
          if (statusSelect) statusSelect.value = 'all';
        }
        syncDisabledBannerUi();
        renderTree();
        persistSessionState();
        await Promise.all([fetchTree(), fetchItems(false)]);
      });
    }
    if (btnModeGrid) {
      btnModeGrid.addEventListener('click', () => {
        state.viewMode = 'grid';
        localStorage.setItem('zs_gc_view_mode', 'grid');
        applyLayoutPrefs();
      });
    }
    if (btnModeList) {
      btnModeList.addEventListener('click', () => {
        state.viewMode = 'list';
        localStorage.setItem('zs_gc_view_mode', 'list');
        applyLayoutPrefs();
      });
    }
    if (scaleSlider) {
      scaleSlider.addEventListener('input', () => {
        state.cardScale = Number(scaleSlider.value) || 124;
        localStorage.setItem('zs_gc_card_scale', String(state.cardScale));
        if (itemsGrid) itemsGrid.style.setProperty('--gc-card-size', `${state.cardScale}px`);
      });
    }

    genderBtns.forEach(btn => {
      btn.addEventListener('click', () => {
        state.pendingRestore = false;
        genderBtns.forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        state.gender = btn.dataset.gender || 'all';
        persistSessionState();
        fetchItems(false);
      });
    });
    if (ageSelect) {
      ageSelect.addEventListener('change', () => {
        state.pendingRestore = false;
        state.age = ageSelect.value || 'all';
        persistSessionState();
        fetchItems(false);
      });
    }
    if (outfitSelect) {
      outfitSelect.addEventListener('change', () => {
        state.pendingRestore = false;
        state.outfit = outfitSelect.value || 'all';
        persistSessionState();
        fetchItems(false);
      });
    }
    if (roomSelect) {
      roomSelect.addEventListener('change', () => {
        state.pendingRestore = false;
        state.room = roomSelect.value || 'all';
        persistSessionState();
        fetchItems(false);
      });
    }
    if (styleSelect) {
      styleSelect.addEventListener('change', () => {
        state.pendingRestore = false;
        state.style = styleSelect.value || 'all';
        persistSessionState();
        fetchItems(false);
      });
    }
    if (btnResetFilters) {
      btnResetFilters.addEventListener('click', async () => {
        state.pendingRestore = false;
        state.pendingRestoreTree = false;
        state.showAllDisabled = false;
        state.search = '';
        state.gender = 'all';
        state.age = 'all';
        state.outfit = 'all';
        state.room = 'all';
        state.style = 'all';
        state.status = 'all';
        if (searchInput) searchInput.value = '';
        if (ageSelect) ageSelect.value = 'all';
        if (outfitSelect) outfitSelect.value = 'all';
        if (roomSelect) roomSelect.value = 'all';
        if (styleSelect) styleSelect.value = 'all';
        if (statusSelect) statusSelect.value = 'all';
        syncDisabledBannerUi();
        genderBtns.forEach(b => b.classList.toggle('active', b.dataset.gender === 'all'));
        persistSessionState();
        await Promise.all([fetchTree(), fetchItems(false)]);
      });
    }

    if (btnLoadMore) {
      btnLoadMore.addEventListener('click', () => {
        if (state.hasMore && !state.loadingItems) fetchItems(true);
      });
    }
    if (itemsScroll) {
      itemsScroll.addEventListener('scroll', () => {
        hideCardTooltip();
        hideContextMenu();
        if (modal.classList.contains('active') && !state.pendingRestore) {
          scheduleScrollPersist();
        }
        if (state.hasMore && !state.loadingItems) {
          if (itemsScroll.scrollTop + itemsScroll.clientHeight >= itemsScroll.scrollHeight - 260) {
            fetchItems(true);
          }
        }
      }, { passive: true });
    }
    if (treeEl) {
      treeEl.addEventListener('scroll', () => {
        if (modal.classList.contains('active') && !state.pendingRestoreTree) {
          scheduleScrollPersist();
        }
      }, { passive: true });
    }

    if (btnDeleteClose) btnDeleteClose.addEventListener('click', closeDeleteConfirm);
    if (btnDeleteCancel) btnDeleteCancel.addEventListener('click', closeDeleteConfirm);
    if (btnDeleteConfirm) btnDeleteConfirm.addEventListener('click', executeDelete);
    if (cbDeleteBackup) {
      cbDeleteBackup.addEventListener('change', async () => {
        if (cbDeleteBackup.checked) {
          const savedFolder = (localStorage.getItem(BACKUP_FOLDER_KEY) || '').trim();
          if (!savedFolder) {
            const picked = await chooseGcBackupFolder();
            if (!picked) {
              cbDeleteBackup.checked = false;
              localStorage.setItem(BACKUP_ENABLED_KEY, 'false');
              syncGcBackupUi();
              return;
            }
          }
          localStorage.setItem(BACKUP_ENABLED_KEY, 'true');
          syncGcBackupUi();
        } else {
          localStorage.setItem(BACKUP_ENABLED_KEY, 'false');
          syncGcBackupUi();
        }
      });
    }
    if (btnDeleteChangeBackupFolder) {
      btnDeleteChangeBackupFolder.addEventListener('click', async () => {
        const picked = await chooseGcBackupFolder();
        if (picked) {
          localStorage.setItem(BACKUP_ENABLED_KEY, 'true');
        }
        syncGcBackupUi();
      });
    }

    if (btnDiagMenu) {
      btnDiagMenu.addEventListener('click', (e) => {
        e.stopPropagation();
        if (!diagDropdown) return;
        const willOpen = diagDropdown.style.display === 'none' || !diagDropdown.style.display;
        diagDropdown.style.display = willOpen ? 'flex' : 'none';
        btnDiagMenu.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
      });
    }
    if (btnDiagModCheck) {
      btnDiagModCheck.addEventListener('click', () => {
        closeDiagMenu();
        if (typeof window.openModCheckerModal === 'function') {
          window.openModCheckerModal();
        }
      });
    }
    if (btnDiagHighPoly) {
      btnDiagHighPoly.addEventListener('click', () => {
        closeDiagMenu();
        if (typeof window.openHighPolyModal === 'function') {
          window.openHighPolyModal();
        }
      });
    }
    if (btnDiagOverrides) {
      btnDiagOverrides.addEventListener('click', () => {
        closeDiagMenu();
        if (typeof window.openDefaultOverridesModal === 'function') {
          window.openDefaultOverridesModal();
        }
      });
    }

    document.addEventListener('click', (e) => {
      if (ctxMenu && ctxMenu.style.display !== 'none' && !ctxMenu.contains(e.target)) {
        hideContextMenu();
      }
      if (diagDropdown && diagDropdown.style.display !== 'none' && (!diagMenuWrap || !diagMenuWrap.contains(e.target))) {
        closeDiagMenu();
      }
    });

    document.addEventListener('keydown', (e) => {
      const blockingIds = [
        'casMetaEditorModal', 'objectMetaEditorModal', 'tagsModal',
        'texturesModal', 'exportModModal', 'blenderExportModal',
        'fullscreenImageModal', 'modPreviewCaptureModal',
        'modCheckerModal', 'highPolyModal',
      ];
      const hasBlockingModal = () => blockingIds.some(bid => {
        const el = document.getElementById(bid);
        return el && el.style.display && el.style.display !== 'none';
      });

      if (e.key === 'Escape') {
        if (diagDropdown && diagDropdown.style.display !== 'none') {
          closeDiagMenu();
          return;
        }
        if (ctxMenu && ctxMenu.style.display !== 'none') {
          hideContextMenu();
          return;
        }
        if (deleteModal && deleteModal.style.display !== 'none') {
          closeDeleteConfirm();
          return;
        }
        if (!modal.classList.contains('active')) return;
        if (hasBlockingModal()) return;
        closeModal();
        return;
      }

      if (['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(e.key)) {
        if (!modal.classList.contains('active')) return;
        if (e.ctrlKey || e.altKey || e.metaKey) return;
        if (ctxMenu && ctxMenu.style.display !== 'none') return;
        if (deleteModal && deleteModal.style.display !== 'none') return;
        if (hasBlockingModal()) return;

        const ae = document.activeElement;
        if (ae && (['INPUT', 'TEXTAREA', 'SELECT'].includes(ae.tagName) || ae.isContentEditable)) return;

        const cards = itemsGrid ? Array.from(itemsGrid.querySelectorAll('.gc-card')) : [];
        if (cards.length === 0) return;

        let curIdx = state.selectedItemId
          ? state.items.findIndex(it => it && it.id === state.selectedItemId)
          : -1;
        if (curIdx < 0) {
          curIdx = cards.findIndex(c => c.classList.contains('active'));
        }

        let cols = 1;
        if (state.viewMode !== 'list' && cards.length >= 2) {
          const firstTop = cards[0].offsetTop;
          let countInFirstRow = 0;
          for (const c of cards) {
            if (Math.abs(c.offsetTop - firstTop) < 15) countInFirstRow++;
            else break;
          }
          cols = Math.max(1, countInFirstRow);
        }

        let nextIdx = 0;
        if (curIdx < 0) {
          nextIdx = 0;
        } else if (state.viewMode === 'list') {
          if (e.key === 'ArrowUp' || e.key === 'ArrowLeft') {
            nextIdx = Math.max(0, curIdx - 1);
          } else {
            nextIdx = Math.min(cards.length - 1, curIdx + 1);
          }
        } else {
          if (e.key === 'ArrowLeft') {
            nextIdx = Math.max(0, curIdx - 1);
          } else if (e.key === 'ArrowRight') {
            nextIdx = Math.min(cards.length - 1, curIdx + 1);
          } else if (e.key === 'ArrowUp') {
            nextIdx = (curIdx - cols >= 0) ? (curIdx - cols) : curIdx;
          } else if (e.key === 'ArrowDown') {
            if (curIdx + cols < cards.length) {
              nextIdx = curIdx + cols;
            } else if (Math.floor(curIdx / cols) < Math.floor((cards.length - 1) / cols)) {
              nextIdx = cards.length - 1;
            } else {
              nextIdx = curIdx;
            }
          }
        }

        e.preventDefault();
        e.stopPropagation();

        if (nextIdx === curIdx && state.selectedItemId) {
          if ((e.key === 'ArrowDown' || e.key === 'ArrowRight') && state.hasMore && !state.loadingItems) {
            fetchItems(true);
          }
          return;
        }

        const nextItem = state.items[nextIdx];
        if (!nextItem) return;

        hideCardTooltip();
        hideContextMenu();
        selectAndPreviewItem(nextItem);

        const nextCard = itemsGrid.querySelector(`[data-gc-idx="${nextIdx}"]`);
        if (nextCard) {
          nextCard.scrollIntoView({ block: 'nearest', inline: 'nearest' });
          try { nextCard.focus({ preventScroll: true }); } catch (err) { }
        }

        if (state.hasMore && !state.loadingItems && nextIdx >= cards.length - Math.max(cols * 2, 6)) {
          fetchItems(true);
        }
      }
    });

    window.addEventListener('zs:catalog-meta-updated', async () => {
      if (modal.classList.contains('active')) {
        await Promise.all([fetchTree(), fetchItems(false)]);
      }
    });

    window.addEventListener('zs:mod-missing-texture', (e) => {
      if (e && e.detail && e.detail.relPath) {
        applyMissingTexBadgeToCatalog(e.detail.relPath, e.detail.isMissing);
      }
    });

    window.addEventListener('beforeunload', () => {
      if (modal.classList.contains('active')) {
        persistSessionState();
      }
    });

    loadPersistedSessionState();
    syncFilterControlsFromState();

    window.openGameCatalogModal = openModal;
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initGameCatalog);
  } else {
    initGameCatalog();
  }
})();

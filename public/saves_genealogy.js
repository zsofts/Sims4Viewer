// =========================================================================
// The Sims 4 Save Genealogy / Interactive Family Tree Viewer
// =========================================================================
(function () {
  'use strict';

  const NODE_W = 198;
  const NODE_H = 88;
  const PARTNER_GAP = 34;
  const SIBLING_GAP = 30;
  const BRANCH_GAP = 54;
  const ROW_GAP_Y = 92;
  const STAGE_PAD = 72;

  const state = {
    initialized: false,
    saveData: null,
    slotBase: null,
    savePath: null,
    genealogy: null,
    selectedHouseholdId: null,
    viewMode: 'clan', // 'clan' | 'focus'
    focusSimId: null,
    selectedSimId: null,
    showPets: true,
    familySearch: '',
    familyFilter: 'all',
    familySort: 'dynasty',
    simSearch: '',
    graph: null,
    transform: { x: 40, y: 40, scale: 1 },
    stageSize: { w: 1000, h: 700 },
    isDragging: false,
    dragStart: { x: 0, y: 0, tx: 0, ty: 0 },
    dragMoved: false,
    isMinimapDragging: false,
    isFetchingFast: false,
    portraits: {}, // simId -> { url, source, isCustom }
    checkedPortraits: new Set(),
    pendingUploadSimId: null,
    lightboxSimId: null,
    hoveredAvatarSimId: null,
  };

  let els = {};

  const tr = (key, vars, fallback) => {
    if (typeof window.t === 'function') {
      const val = window.t(key, vars, fallback);
      if (val && val !== key) return val;
    }
    let out = fallback != null ? String(fallback) : key;
    if (vars && typeof vars === 'object') {
      Object.keys(vars).forEach((k) => {
        out = out.replace(new RegExp(`\\{${k}\\}`, 'g'), String(vars[k]));
      });
    }
    return out;
  };

  const esc = (str) => {
    if (typeof window.escapeHtml === 'function') return window.escapeHtml(str);
    if (str == null) return '';
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#039;');
  };

  function isVirtualId(id) {
    return String(id || '').startsWith('__vp_');
  }

  function getOccultMeta(sim) {
    if (!sim) return { icon: '👤', cls: 'human', label: '' };
    if (sim.isVirtual) return { icon: '❔', cls: 'virtual', label: tr('saves.gen_unknown_parent', {}, 'Неизвестный предок') };
    const st = String(sim.simType || sim.occult || sim.species || 'human').toLowerCase();
    const map = {
      vampire: { icon: '🧛', cls: 'vampire', label: tr('saves.sim_type_vampire', {}, 'Вампир') },
      werewolf: { icon: '🐺', cls: 'werewolf', label: tr('saves.sim_type_werewolf', {}, 'Оборотень') },
      spellcaster: { icon: '🧙', cls: 'spellcaster', label: tr('saves.sim_type_spellcaster', {}, 'Чародей') },
      mermaid: { icon: '🧜', cls: 'mermaid', label: tr('saves.sim_type_mermaid', {}, 'Русалка') },
      alien: { icon: '👽', cls: 'alien', label: tr('saves.sim_type_alien', {}, 'Пришелец') },
      ghost: { icon: '👻', cls: 'ghost', label: tr('saves.sim_type_ghost', {}, 'Призрак') },
      servo: { icon: '🤖', cls: 'servo', label: tr('saves.sim_type_servo', {}, 'Серво') },
      dog: { icon: '🐶', cls: 'pet', label: tr('saves.sim_type_dog', {}, 'Собака') },
      small_dog: { icon: '🐕', cls: 'pet', label: tr('saves.sim_type_small_dog', {}, 'Маленькая собака') },
      cat: { icon: '🐱', cls: 'pet', label: tr('saves.sim_type_cat', {}, 'Кошка') },
      horse: { icon: '🐴', cls: 'pet', label: tr('saves.sim_type_horse', {}, 'Лошадь') },
    };
    if (map[st]) return map[st];
    return {
      icon: sim.gender === 'female' ? '👩' : '👨',
      cls: 'human',
      label: tr('saves.sim_type_human', {}, 'Человек'),
    };
  }

  function formatAge(rawAge) {
    const k = String(rawAge || '').toLowerCase();
    if (!k) return '';
    const fallbacks = {
      baby: 'Младенец',
      infant: 'Грудничок',
      toddler: 'Малыш',
      child: 'Ребёнок',
      teen: 'Подросток',
      young_adult: 'Молодой',
      adult: 'Взрослый',
      elder: 'Пожилой',
    };
    const norm = k === 'youngadult' ? 'young_adult' : k;
    return tr(`saves.age_${norm}`, {}, fallbacks[norm] || rawAge);
  }

  function getAgeRank(rawAge) {
    const order = { baby: 1, infant: 2, toddler: 3, child: 4, teen: 5, young_adult: 6, adult: 7, elder: 8 };
    return order[String(rawAge || '').toLowerCase()] || 6;
  }

  function cacheElements() {
    els = {
      pane: document.getElementById('savePaneGenealogy'),
      familySearch: document.getElementById('sgFamilySearchInput'),
      familyFilter: document.getElementById('sgFamilyFilter'),
      familySort: document.getElementById('sgFamilySort'),
      dynastySummary: document.getElementById('sgDynastySummary'),
      familiesList: document.getElementById('sgFamiliesList'),
      treeTitle: document.getElementById('sgTreeTitle'),
      treeMeta: document.getElementById('sgTreeMeta'),
      modeClanBtn: document.getElementById('sgModeClanBtn'),
      modeFocusBtn: document.getElementById('sgModeFocusBtn'),
      simSearch: document.getElementById('sgSimSearchInput'),
      togglePets: document.getElementById('sgTogglePets'),
      zoomOut: document.getElementById('sgZoomOut'),
      zoomLabel: document.getElementById('sgZoomLabel'),
      zoomIn: document.getElementById('sgZoomIn'),
      zoomFit: document.getElementById('sgZoomFit'),
      exportPng: document.getElementById('sgExportPngBtn'),
      exportSvg: document.getElementById('sgExportSvgBtn'),
      viewportWrap: document.getElementById('sgViewportWrap'),
      viewport: document.getElementById('sgViewport'),
      stage: document.getElementById('sgStage'),
      edgesSvg: document.getElementById('sgEdgesSvg'),
      nodesLayer: document.getElementById('sgNodesLayer'),
      emptyState: document.getElementById('sgEmptyState'),
      minimapWrap: document.getElementById('sgMinimapWrap'),
      minimapCanvas: document.getElementById('sgMinimapCanvas'),
      inspectorDrawer: document.getElementById('sgInspectorDrawer'),
      portraitFileInput: document.getElementById('sgPortraitFileInput'),
    };
  }

  function bindEventsOnce() {
    if (state.initialized) return;
    cacheElements();
    if (!els.pane) return;
    state.initialized = true;

    if (els.familySearch) {
      els.familySearch.addEventListener('input', () => {
        state.familySearch = (els.familySearch.value || '').trim().toLowerCase();
        renderFamiliesSidebar();
      });
    }
    if (els.familyFilter) {
      els.familyFilter.addEventListener('change', () => {
        state.familyFilter = els.familyFilter.value || 'all';
        renderFamiliesSidebar();
      });
    }
    if (els.familySort) {
      els.familySort.addEventListener('change', () => {
        state.familySort = els.familySort.value || 'dynasty';
        renderFamiliesSidebar();
      });
    }

    if (els.modeClanBtn) {
      els.modeClanBtn.addEventListener('click', () => setViewMode('clan'));
    }
    if (els.modeFocusBtn) {
      els.modeFocusBtn.addEventListener('click', () => setViewMode('focus'));
    }

    if (els.simSearch) {
      els.simSearch.addEventListener('input', () => {
        state.simSearch = (els.simSearch.value || '').trim().toLowerCase();
        highlightAndPanToSimSearch();
      });
    }

    if (els.togglePets) {
      els.togglePets.addEventListener('change', () => {
        state.showPets = Boolean(els.togglePets.checked);
        rebuildAndRenderTree(true);
      });
    }

    if (els.zoomOut) els.zoomOut.addEventListener('click', () => zoomByFactor(0.84));
    if (els.zoomIn) els.zoomIn.addEventListener('click', () => zoomByFactor(1.18));
    if (els.zoomFit) els.zoomFit.addEventListener('click', () => fitToView());

    if (els.exportPng) els.exportPng.addEventListener('click', exportTreePng);
    if (els.exportSvg) els.exportSvg.addEventListener('click', exportTreeSvg);

    if (els.viewport) {
      els.viewport.addEventListener('mousedown', (e) => {
        if (e.button !== 0) return;
        hidePortraitHoverPreview();
        if (e.target.closest('.sg-node-card')) return;
        state.isDragging = true;
        state.dragMoved = false;
        state.dragStart = { x: e.clientX, y: e.clientY, tx: state.transform.x, ty: state.transform.y };
        els.viewport.classList.add('is-panning');
      });

      window.addEventListener('mousemove', (e) => {
        if (state.isDragging) {
          const dx = e.clientX - state.dragStart.x;
          const dy = e.clientY - state.dragStart.y;
          if (Math.abs(dx) > 3 || Math.abs(dy) > 3) state.dragMoved = true;
          state.transform.x = state.dragStart.tx + dx;
          state.transform.y = state.dragStart.ty + dy;
          applyTransform();
        } else if (state.isMinimapDragging) {
          panFromMinimapEvent(e);
        }
      });

      window.addEventListener('mouseup', () => {
        if (state.isDragging) {
          state.isDragging = false;
          if (els.viewport) els.viewport.classList.remove('is-panning');
        }
        state.isMinimapDragging = false;
      });

      els.viewport.addEventListener('wheel', (e) => {
        if (!state.graph || state.graph.nodes.length === 0) return;
        hidePortraitHoverPreview();
        e.preventDefault();
        const rect = els.viewport.getBoundingClientRect();
        const mx = e.clientX - rect.left;
        const my = e.clientY - rect.top;
        const factor = e.deltaY < 0 ? 1.12 : 0.89;
        zoomAtPoint(factor, mx, my);
      }, { passive: false });
    }

    if (els.nodesLayer) {
      els.nodesLayer.addEventListener('mouseover', (e) => {
        if (state.isDragging || state.lightboxSimId) return;
        const av = e.target.closest('.sg-node-avatar.has-portrait');
        if (!av || !els.nodesLayer.contains(av)) return;
        const card = av.closest('.sg-node-card');
        const sid = card ? card.getAttribute('data-sim-id') : '';
        if (!sid || !state.portraits[sid] || !state.portraits[sid].url) return;
        if (state.hoveredAvatarSimId !== sid) {
          showPortraitHoverPreview(sid, av);
        }
      });

      els.nodesLayer.addEventListener('mouseout', (e) => {
        const av = e.target.closest('.sg-node-avatar.has-portrait');
        if (!av) return;
        const related = e.relatedTarget;
        if (related && av.contains(related)) return;
        hidePortraitHoverPreview();
      });
    }

    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && state.lightboxSimId) {
        e.preventDefault();
        e.stopPropagation();
        closePortraitLightbox();
      }
    }, true);

    if (els.minimapCanvas) {
      els.minimapCanvas.addEventListener('mousedown', (e) => {
        e.stopPropagation();
        state.isMinimapDragging = true;
        panFromMinimapEvent(e);
      });
    }

    if (els.portraitFileInput) {
      els.portraitFileInput.addEventListener('change', async () => {
        const file = els.portraitFileInput.files && els.portraitFileInput.files[0];
        const targetSid = state.pendingUploadSimId;
        els.portraitFileInput.value = '';
        state.pendingUploadSimId = null;
        if (!file || !targetSid) return;
        await uploadCustomPortrait(targetSid, file);
      });
    }

    window.addEventListener('zs:language-changed', () => {
      if (!state.saveData) return;
      renderFamiliesSidebar();
      if (state.graph) {
        renderNodesAndEdges();
        renderInspector();
      }
    });
  }

  function reset() {
    state.saveData = null;
    state.slotBase = null;
    state.savePath = null;
    state.genealogy = null;
    state.selectedHouseholdId = null;
    state.focusSimId = null;
    state.selectedSimId = null;
    state.graph = null;
    state.familySearch = '';
    state.simSearch = '';
    state.portraits = {};
    state.checkedPortraits = new Set();
    state.pendingUploadSimId = null;
    state.lightboxSimId = null;
    state.hoveredAvatarSimId = null;
    hidePortraitHoverPreview();
    closePortraitLightbox();
    if (els.familySearch) els.familySearch.value = '';
    if (els.simSearch) els.simSearch.value = '';
    if (els.familiesList) els.familiesList.innerHTML = '';
    if (els.nodesLayer) els.nodesLayer.innerHTML = '';
    if (els.edgesSvg) els.edgesSvg.innerHTML = '';
    if (els.inspectorDrawer) els.inspectorDrawer.style.display = 'none';
    if (els.emptyState) els.emptyState.style.display = 'flex';
    if (els.minimapWrap) els.minimapWrap.style.display = 'none';
  }

  function buildFallbackGenealogyFromSave(data) {
    const sims = {};
    const households = data && Array.isArray(data.households) ? data.households : [];
    const hhStats = {};
    households.forEach((hh) => {
      const hid = String(hh.householdId || '');
      const members = Array.isArray(hh.members) ? hh.members : [];
      members.forEach((m) => {
        const sid = String(m.simId || '');
        if (!sid) return;
        sims[sid] = {
          simId: sid,
          firstName: m.firstName || '',
          lastName: m.lastName || '',
          fullName: m.fullName || 'Сим',
          gender: m.gender || 'female',
          age: m.age || 'adult',
          species: m.species || 'human',
          occult: m.occult || '',
          simType: m.simType || 'human',
          isGhost: Boolean(m.isGhost || m.occult === 'ghost'),
          householdId: hid,
          householdName: hh.name || '',
          casPartsCount: Number(m.casPartsCount || 0),
          motherId: String(m.motherId || ''),
          fatherId: String(m.fatherId || ''),
          grandparents: m.grandparents || {},
          spouseId: String(m.spouseId || ''),
          fianceId: String(m.fianceId || ''),
        };
      });
      if (hid) {
        hhStats[hid] = { generationsCount: 1, clanSize: members.length, externalRelativesCount: 0, hasTree: false };
      }
    });
    return { sims, householdStats: hhStats, topDynasties: [], totalSims: Object.keys(sims).length, simsWithLinks: 0 };
  }

  async function ensureFastGenealogyFetchIfNeeded() {
    if (!state.saveData || state.isFetchingFast) return;
    if (state.genealogy && typeof state.genealogy.simsWithLinks === 'number' && Object.keys(state.genealogy.sims || {}).length > 0) {
      // Check if sims actually contain genealogy metadata or if cached save lacked simsWithLinks
      const hasAnyMeta = Object.values(state.genealogy.sims).some((s) => s.motherId || s.fatherId || s.spouseId || s.fianceId);
      if (hasAnyMeta || state.genealogy.simsWithLinks === 0) return;
    }
    if (!state.slotBase && !state.savePath) return;
    state.isFetchingFast = true;
    try {
      const qs = state.savePath
        ? `path=${encodeURIComponent(state.savePath)}`
        : `slot_base=${encodeURIComponent(state.slotBase)}`;
      const res = await fetch(`/api/saves/genealogy?${qs}`);
      if (!res.ok) return;
      const payload = await res.json();
      if (payload && payload.sims) {
        // Preserve casPartsCount from saveData.households members where available
        const casCounts = {};
        (state.saveData.households || []).forEach((hh) => {
          (hh.members || []).forEach((m) => {
            if (m.simId && m.casPartsCount) casCounts[String(m.simId)] = m.casPartsCount;
          });
        });
        Object.keys(payload.sims).forEach((sid) => {
          if (casCounts[sid] && !payload.sims[sid].casPartsCount) {
            payload.sims[sid].casPartsCount = casCounts[sid];
          }
        });
        state.genealogy = payload;
        state.saveData.genealogy = payload;
        updateGenealogyNavBadge();
        if (!state.selectedHouseholdId) autoPickInitialHousehold();
        renderFamiliesSidebar();
        rebuildAndRenderTree(true);
      }
    } catch (e) {
      console.warn('[SaveGenealogy] Background genealogy fetch failed:', e);
    } finally {
      state.isFetchingFast = false;
    }
  }

  function updateGenealogyNavBadge() {
    const badge = document.getElementById('saveGenealogyCountBadge');
    if (!badge || !state.saveData) return;
    const households = state.saveData.households || [];
    const stats = (state.genealogy && state.genealogy.householdStats) || {};
    const withTree = households.filter((hh) => {
      const st = stats[String(hh.householdId || '')];
      return st && st.hasTree;
    }).length;
    badge.textContent = withTree > 0 ? String(withTree) : String(households.length);
  }

  function autoPickInitialHousehold() {
    if (!state.saveData) return;
    const households = state.saveData.households || [];
    if (households.length === 0) {
      state.selectedHouseholdId = null;
      return;
    }
    const active = households.find((h) => h.isActive);
    if (active) {
      state.selectedHouseholdId = String(active.householdId);
      return;
    }
    const topDyn = (state.genealogy && state.genealogy.topDynasties) || [];
    if (topDyn.length > 0) {
      state.selectedHouseholdId = String(topDyn[0].householdId);
      return;
    }
    state.selectedHouseholdId = String(households[0].householdId || '');
  }

  function setSaveData(data, slotBase, savePath) {
    bindEventsOnce();
    state.saveData = data || null;
    state.slotBase = slotBase || null;
    state.savePath = savePath || null;
    state.selectedHouseholdId = null;
    state.focusSimId = null;
    state.selectedSimId = null;
    state.graph = null;

    if (!data) {
      reset();
      return;
    }

    state.genealogy = (data.genealogy && data.genealogy.sims)
      ? data.genealogy
      : buildFallbackGenealogyFromSave(data);

    updateGenealogyNavBadge();
    autoPickInitialHousehold();
    renderFamiliesSidebar();

    const paneVisible = els.pane && els.pane.style.display !== 'none';
    if (paneVisible) {
      ensureFastGenealogyFetchIfNeeded();
      rebuildAndRenderTree(true);
    }
  }

  function onTabActivated() {
    bindEventsOnce();
    if (!state.saveData) return;
    ensureFastGenealogyFetchIfNeeded();
    if (!state.selectedHouseholdId) autoPickInitialHousehold();
    renderFamiliesSidebar();
    if (!state.graph) {
      rebuildAndRenderTree(true);
    } else {
      requestAnimationFrame(() => updateMinimap());
    }
  }

  function selectHousehold(householdId) {
    if (!state.saveData) return;
    hidePortraitHoverPreview();
    closePortraitLightbox();
    state.selectedHouseholdId = String(householdId || '');
    state.focusSimId = null;
    state.selectedSimId = null;
    if (els.inspectorDrawer) els.inspectorDrawer.style.display = 'none';
    renderFamiliesSidebar();
    rebuildAndRenderTree(true);
  }

  function setViewMode(mode) {
    if (mode !== 'clan' && mode !== 'focus') return;
    state.viewMode = mode;
    if (els.modeClanBtn) els.modeClanBtn.classList.toggle('active', mode === 'clan');
    if (els.modeFocusBtn) els.modeFocusBtn.classList.toggle('active', mode === 'focus');
    if (mode === 'focus' && !state.focusSimId) {
      state.focusSimId = state.selectedSimId || pickDefaultFocusSimId();
    }
    rebuildAndRenderTree(true);
  }

  function focusSim(simId) {
    const sid = String(simId || '');
    if (!sid || isVirtualId(sid)) return;
    state.focusSimId = sid;
    state.selectedSimId = sid;
    state.viewMode = 'focus';
    if (els.modeClanBtn) els.modeClanBtn.classList.toggle('active', false);
    if (els.modeFocusBtn) els.modeFocusBtn.classList.toggle('active', true);
    rebuildAndRenderTree(true);
    renderInspector();
  }

  function pickDefaultFocusSimId() {
    if (!state.saveData) return null;
    const hh = (state.saveData.households || []).find((h) => String(h.householdId) === String(state.selectedHouseholdId));
    if (!hh || !hh.members || hh.members.length === 0) return null;
    const humans = hh.members.filter((m) => (m.species || 'human') === 'human');
    const pool = humans.length ? humans : hh.members;
    const sorted = [...pool].sort((a, b) => getAgeRank(b.age) - getAgeRank(a.age));
    return String(sorted[0].simId);
  }

  function getFilteredSortedHouseholds() {
    const households = (state.saveData && state.saveData.households) || [];
    const stats = (state.genealogy && state.genealogy.householdStats) || {};
    const simsMap = (state.genealogy && state.genealogy.sims) || {};
    const q = state.familySearch;

    let list = households.filter((hh) => {
      const hid = String(hh.householdId || '');
      const st = stats[hid] || { generationsCount: 1, clanSize: (hh.members || []).length, hasTree: false };
      if (state.familyFilter === 'has_tree' && !st.hasTree) return false;
      if (state.familyFilter === 'dynasties' && (st.generationsCount || 1) < 2) return false;
      if (state.familyFilter === 'played' && !(hh.isPlayed || hh.isActive)) return false;

      if (q) {
        const hhNameMatch = (hh.name || '').toLowerCase().includes(q);
        const worldMatch = (hh.worldName || '').toLowerCase().includes(q);
        const memberMatch = (hh.members || []).some((m) => (m.fullName || '').toLowerCase().includes(q));
        if (!hhNameMatch && !worldMatch && !memberMatch) {
          // Also check if any sim linked to household matches
          const extMatch = Object.values(simsMap).some((s) => s.householdId === hid && (s.fullName || '').toLowerCase().includes(q));
          if (!extMatch) return false;
        }
      }
      return true;
    });

    list.sort((a, b) => {
      const sa = stats[String(a.householdId || '')] || { generationsCount: 1, clanSize: 0 };
      const sb = stats[String(b.householdId || '')] || { generationsCount: 1, clanSize: 0 };
      if (state.familySort === 'dynasty') {
        if ((sb.generationsCount || 1) !== (sa.generationsCount || 1)) {
          return (sb.generationsCount || 1) - (sa.generationsCount || 1);
        }
        if ((sb.clanSize || 0) !== (sa.clanSize || 0)) {
          return (sb.clanSize || 0) - (sa.clanSize || 0);
        }
        if (Boolean(b.isActive) !== Boolean(a.isActive)) return b.isActive ? 1 : -1;
      } else if (state.familySort === 'active') {
        if (Boolean(b.isActive) !== Boolean(a.isActive)) return b.isActive ? 1 : -1;
        const pa = Boolean(a.isPlayed || a.isActive);
        const pb = Boolean(b.isPlayed || b.isActive);
        if (pb !== pa) return pb ? 1 : -1;
        if ((sb.generationsCount || 1) !== (sa.generationsCount || 1)) {
          return (sb.generationsCount || 1) - (sa.generationsCount || 1);
        }
      } else if (state.familySort === 'size') {
        if ((sb.clanSize || 0) !== (sa.clanSize || 0)) return (sb.clanSize || 0) - (sa.clanSize || 0);
      }
      return (a.name || '').localeCompare(b.name || '');
    });

    return list;
  }

  function renderFamiliesSidebar() {
    if (!els.familiesList) return;
    const stats = (state.genealogy && state.genealogy.householdStats) || {};
    const topDyn = (state.genealogy && state.genealogy.topDynasties) || [];

    if (els.dynastySummary) {
      if (topDyn.length > 0) {
        els.dynastySummary.style.display = 'flex';
        const chipsHtml = topDyn.slice(0, 6).map((d) => {
          const isSel = String(d.householdId) === String(state.selectedHouseholdId);
          return `<button type="button" class="sg-dynasty-chip${isSel ? ' active' : ''}" data-hh-id="${esc(d.householdId)}" title="${esc(d.name)} — ${d.generationsCount} пок., ${d.clanSize} родств.">
            <span>👑</span>
            <span class="sg-dc-name">${esc(d.name)}</span>
            <span class="sg-dc-gen">${d.generationsCount}</span>
          </button>`;
        }).join('');
        els.dynastySummary.innerHTML = `<span class="sg-dynasty-label">${tr('saves.gen_top_dynasties', {}, '👑 Топ династий:')}</span><div class="sg-dynasty-chips">${chipsHtml}</div>`;
        els.dynastySummary.querySelectorAll('.sg-dynasty-chip').forEach((btn) => {
          btn.onclick = () => selectHousehold(btn.getAttribute('data-hh-id'));
        });
      } else {
        els.dynastySummary.style.display = 'none';
      }
    }

    const list = getFilteredSortedHouseholds();
    if (list.length === 0) {
      els.familiesList.innerHTML = `<div class="sg-families-empty">${tr('saves.gen_no_families', {}, 'Семьи не найдены')}</div>`;
      return;
    }

    els.familiesList.innerHTML = list.map((hh) => {
      const hid = String(hh.householdId || '');
      const st = stats[hid] || { generationsCount: 1, clanSize: (hh.members || []).length, hasTree: false };
      const isSelected = hid === String(state.selectedHouseholdId);
      const genBadge = st.generationsCount >= 2
        ? `<span class="sg-fam-pill gen">${tr('saves.gen_generations_short', { count: st.generationsCount }, `${st.generationsCount} пок.`)}</span>`
        : '';
      const relCount = st.clanSize > (hh.membersCount || 0)
        ? `<span class="sg-fam-pill rel">${tr('saves.gen_relatives_short', { count: st.clanSize }, `${st.clanSize} родств.`)}</span>`
        : `<span class="sg-fam-pill count">👤 ${hh.membersCount || (hh.members || []).length}</span>`;
      const activeBadge = hh.isActive
        ? '<span class="sg-fam-pill active">★</span>'
        : (hh.isPlayed ? '<span class="sg-fam-pill played">▶</span>' : '');
      const loc = hh.worldName || (hh.hasHome ? '' : tr('saves.hh_location_homeless', {}, 'Не в мире (бездомные)'));

      return `
        <button type="button" class="sg-family-item${isSelected ? ' active' : ''}" data-hh-id="${esc(hid)}">
          <div class="sg-family-item-top">
            <span class="sg-family-name" title="${esc(hh.name || 'Семья')}">${esc(hh.name || 'Семья')}</span>
            <div class="sg-family-badges">${activeBadge}${genBadge}${relCount}</div>
          </div>
          ${loc ? `<div class="sg-family-sub">${esc(loc)}</div>` : ''}
        </button>
      `;
    }).join('');

    els.familiesList.querySelectorAll('.sg-family-item').forEach((item) => {
      item.onclick = () => selectHousehold(item.getAttribute('data-hh-id'));
    });
  }

  // =========================================================================
  // Family Tree Graph Construction & Hierarchical Layout Engine
  // =========================================================================
  function buildChildrenIndex(allSims) {
    const childrenOf = new Map(); // parentId -> Set<childId>
    const coparents = new Map(); // simId -> Set<otherParentId>

    const addChild = (pId, cId) => {
      if (!pId || !cId || pId === cId) return;
      if (!childrenOf.has(pId)) childrenOf.set(pId, new Set());
      childrenOf.get(pId).add(cId);
    };

    Object.values(allSims).forEach((sim) => {
      if (sim.motherId) addChild(sim.motherId, sim.simId);
      if (sim.fatherId) addChild(sim.fatherId, sim.simId);
      if (sim.motherId && sim.fatherId && sim.motherId !== sim.fatherId) {
        if (!coparents.has(sim.motherId)) coparents.set(sim.motherId, new Set());
        if (!coparents.has(sim.fatherId)) coparents.set(sim.fatherId, new Set());
        coparents.get(sim.motherId).add(sim.fatherId);
        coparents.get(sim.fatherId).add(sim.motherId);
      }
    });

    return { childrenOf, coparents };
  }

  function extractSubgraphForHousehold() {
    if (!state.saveData || !state.genealogy || !state.selectedHouseholdId) return null;
    const allSims = state.genealogy.sims || {};
    const hh = (state.saveData.households || []).find((h) => String(h.householdId) === String(state.selectedHouseholdId));
    if (!hh) return null;

    const { childrenOf, coparents } = buildChildrenIndex(allSims);
    const nodes = new Map(); // id -> simObj (real or virtual)
    const parentLinks = new Map(); // childId -> { motherId, fatherId }

    const ensureNode = (id, virtualMeta) => {
      if (!id) return null;
      if (nodes.has(id)) return nodes.get(id);
      if (allSims[id]) {
        const copy = Object.assign({}, allSims[id], { isVirtual: false });
        nodes.set(id, copy);
        return copy;
      }
      const vObj = Object.assign({
        simId: id,
        firstName: '',
        lastName: '',
        fullName: tr('saves.gen_unknown_parent', {}, 'Неизвестный предок'),
        gender: 'female',
        age: 'adult',
        species: 'human',
        occult: '',
        simType: 'virtual',
        isGhost: true,
        isVirtual: true,
        householdId: '',
        householdName: '',
        casPartsCount: 0,
        motherId: '',
        fatherId: '',
        grandparents: {},
        spouseId: '',
        fianceId: '',
      }, virtualMeta || {});
      nodes.set(id, vObj);
      return vObj;
    };

    const getEffectiveParents = (sim) => {
      if (!sim || sim.isVirtual) return { motherId: '', fatherId: '', gps: {} };
      const gp = sim.grandparents || {};
      let mId = sim.motherId || '';
      let fId = sim.fatherId || '';
      if (!mId && (gp.mothersMom || gp.mothersDad)) {
        mId = `__vp_m_${sim.simId}`;
        ensureNode(mId, {
          gender: 'female',
          motherId: gp.mothersMom || '',
          fatherId: gp.mothersDad || '',
        });
      }
      if (!fId && (gp.fathersMom || gp.fathersDad)) {
        fId = `__vp_f_${sim.simId}`;
        ensureNode(fId, {
          gender: 'male',
          motherId: gp.fathersMom || '',
          fatherId: gp.fathersDad || '',
        });
      }
      if (mId && !allSims[mId] && !isVirtualId(mId)) {
        ensureNode(mId, {
          gender: 'female',
          motherId: gp.mothersMom || '',
          fatherId: gp.mothersDad || '',
        });
      }
      if (fId && !allSims[fId] && !isVirtualId(fId)) {
        ensureNode(fId, {
          gender: 'male',
          motherId: gp.fathersMom || '',
          fatherId: gp.fathersDad || '',
        });
      }
      return { motherId: mId, fatherId: fId, gp };
    };

    const rawMembers = (hh.members || []).map((m) => String(m.simId || '')).filter((sid) => sid && allSims[sid]);
    const filteredSeeds = state.showPets
      ? rawMembers
      : rawMembers.filter((sid) => (allSims[sid].species || 'human') === 'human');
    const seeds = filteredSeeds.length > 0 ? filteredSeeds : rawMembers;
    if (seeds.length === 0) return { hh, nodes: [], partnerEdges: [], parentChildEdges: [], generations: [] };

    if (state.viewMode === 'focus') {
      const centerId = (state.focusSimId && allSims[state.focusSimId]) ? state.focusSimId : (pickDefaultFocusSimId() || seeds[0]);
      state.focusSimId = centerId;
      ensureNode(centerId);

      // Ancestors up
      const upQueue = [centerId];
      const upSeen = new Set([centerId]);
      while (upQueue.length && upSeen.size < 160) {
        const curId = upQueue.shift();
        const cur = nodes.get(curId);
        if (!cur) continue;
        const mId = cur.isVirtual ? cur.motherId : getEffectiveParents(cur).motherId;
        const fId = cur.isVirtual ? cur.fatherId : getEffectiveParents(cur).fatherId;
        [mId, fId].forEach((pid, idx) => {
          if (!pid) return;
          ensureNode(pid, { gender: idx === 0 ? 'female' : 'male' });
          if (!upSeen.has(pid)) {
            upSeen.add(pid);
            upQueue.push(pid);
          }
        });
      }

      // Descendants down from centerId
      const downQueue = [centerId];
      const downSeen = new Set([centerId]);
      while (downQueue.length && downSeen.size < 160) {
        const curId = downQueue.shift();
        const kids = childrenOf.get(curId);
        if (!kids) continue;
        kids.forEach((cid) => {
          const kid = allSims[cid];
          if (!kid) return;
          if (!state.showPets && (kid.species || 'human') !== 'human') return;
          ensureNode(cid);
          if (!downSeen.has(cid)) {
            downSeen.add(cid);
            downQueue.push(cid);
          }
        });
      }

      // Siblings & half-siblings of centerId
      const centerSim = allSims[centerId];
      if (centerSim) {
        [centerSim.motherId, centerSim.fatherId].forEach((pid) => {
          if (!pid) return;
          const kids = childrenOf.get(pid);
          if (kids) {
            kids.forEach((cid) => {
              const sib = allSims[cid];
              if (sib && (state.showPets || (sib.species || 'human') === 'human')) {
                ensureNode(cid);
              }
            });
          }
        });
      }

      // Attach spouses/fiances/co-parents of all included nodes (without cascading infinitely outward)
      const baseIds = Array.from(nodes.keys());
      baseIds.forEach((sid) => {
        const s = nodes.get(sid);
        if (!s || s.isVirtual) return;
        [s.spouseId, s.fianceId].forEach((pid) => {
          if (pid && allSims[pid] && (state.showPets || (allSims[pid].species || 'human') === 'human')) {
            ensureNode(pid);
          }
        });
        const cps = coparents.get(sid);
        if (cps) {
          cps.forEach((pid) => {
            if (allSims[pid] && (state.showPets || (allSims[pid].species || 'human') === 'human')) {
              // Add co-parent only if shared child is also in graph
              const sharedKids = Array.from(childrenOf.get(sid) || []).some((cid) => nodes.has(cid) && (allSims[cid].motherId === pid || allSims[cid].fatherId === pid));
              if (sharedKids) ensureNode(pid);
            }
          });
        }
      });
    } else {
      // CLAN mode: BFS connected family graph starting from household members
      const queue = [];
      const visited = new Set();
      seeds.forEach((sid) => {
        ensureNode(sid);
        visited.add(sid);
        queue.push(sid);
      });

      while (queue.length && nodes.size < 220) {
        const curId = queue.shift();
        const cur = nodes.get(curId);
        if (!cur) continue;

        const nextIds = [];
        if (cur.isVirtual) {
          if (cur.motherId) nextIds.push({ id: cur.motherId, gender: 'female' });
          if (cur.fatherId) nextIds.push({ id: cur.fatherId, gender: 'male' });
        } else {
          const eff = getEffectiveParents(cur);
          if (eff.motherId) nextIds.push({ id: eff.motherId, gender: 'female' });
          if (eff.fatherId) nextIds.push({ id: eff.fatherId, gender: 'male' });
          if (cur.spouseId) nextIds.push({ id: cur.spouseId });
          if (cur.fianceId) nextIds.push({ id: cur.fianceId });
          const kids = childrenOf.get(curId);
          if (kids) {
            kids.forEach((cid) => nextIds.push({ id: cid }));
          }
          const cps = coparents.get(curId);
          if (cps) {
            cps.forEach((cpId) => nextIds.push({ id: cpId }));
          }
        }

        nextIds.forEach((item) => {
          const nid = item.id;
          if (!nid || visited.has(nid)) return;
          const real = allSims[nid];
          if (real && !state.showPets && (real.species || 'human') !== 'human') return;
          if (!real && !isVirtualId(nid) && !nodes.has(nid)) {
            ensureNode(nid, { gender: item.gender || 'female' });
          } else {
            ensureNode(nid, { gender: item.gender });
          }
          visited.add(nid);
          queue.push(nid);
        });
      }
    }

    // Build effective parentLinks only among included nodes
    nodes.forEach((node, nid) => {
      if (node.isVirtual) {
        const mId = node.motherId && nodes.has(node.motherId) ? node.motherId : '';
        const fId = node.fatherId && nodes.has(node.fatherId) ? node.fatherId : '';
        parentLinks.set(nid, { motherId: mId, fatherId: fId });
      } else {
        const gp = node.grandparents || {};
        let mId = node.motherId || '';
        let fId = node.fatherId || '';
        if (!mId && nodes.has(`__vp_m_${nid}`)) mId = `__vp_m_${nid}`;
        if (!fId && nodes.has(`__vp_f_${nid}`)) fId = `__vp_f_${nid}`;
        parentLinks.set(nid, {
          motherId: mId && nodes.has(mId) ? mId : '',
          fatherId: fId && nodes.has(fId) ? fId : '',
        });
      }
    });

    // Collect partner edges inside included nodes
    const partnerEdgesMap = new Map();
    const addPartnerEdge = (a, b, kind) => {
      if (!a || !b || a === b || !nodes.has(a) || !nodes.has(b)) return;
      const key = a < b ? `${a}|${b}` : `${b}|${a}`;
      const rank = { spouse: 3, fiance: 2, coparent: 1 };
      const existing = partnerEdgesMap.get(key);
      if (!existing || rank[kind] > rank[existing.kind]) {
        partnerEdgesMap.set(key, { a: a < b ? a : b, b: a < b ? b : a, kind });
      }
    };

    nodes.forEach((node, sid) => {
      if (node.isVirtual) return;
      if (node.spouseId && nodes.has(node.spouseId)) addPartnerEdge(sid, node.spouseId, 'spouse');
      if (node.fianceId && nodes.has(node.fianceId)) addPartnerEdge(sid, node.fianceId, 'fiance');
    });

    parentLinks.forEach(({ motherId, fatherId }) => {
      if (motherId && fatherId && motherId !== fatherId) {
        addPartnerEdge(motherId, fatherId, 'coparent');
      }
    });

    // Compute generational levels via relaxation
    const genOf = new Map();
    nodes.forEach((_, nid) => genOf.set(nid, 0));

    const maxPasses = Math.min(nodes.size * 2 + 4, 36);
    for (let pass = 0; pass < maxPasses; pass++) {
      let changed = false;
      parentLinks.forEach(({ motherId, fatherId }, cid) => {
        const cg = genOf.get(cid);
        if (motherId && genOf.get(motherId) + 1 > cg) {
          genOf.set(cid, genOf.get(motherId) + 1);
          changed = true;
        }
        const cg2 = genOf.get(cid);
        if (fatherId && genOf.get(fatherId) + 1 > cg2) {
          genOf.set(cid, genOf.get(fatherId) + 1);
          changed = true;
        }
      });
      partnerEdgesMap.forEach(({ a, b }) => {
        const ga = genOf.get(a);
        const gb = genOf.get(b);
        if (ga !== gb) {
          const mg = Math.max(ga, gb);
          genOf.set(a, mg);
          genOf.set(b, mg);
          changed = true;
        }
      });
      if (!changed) break;
    }

    // Pull root parents down directly above their highest children if isolated higher
    for (let pass = 0; pass < 8; pass++) {
      let pulled = false;
      nodes.forEach((_, nid) => {
        const p = parentLinks.get(nid) || { motherId: '', fatherId: '' };
        if (p.motherId || p.fatherId) return; // only nodes without parents in graph
        const directKids = [];
        parentLinks.forEach(({ motherId, fatherId }, cid) => {
          if (motherId === nid || fatherId === nid) directKids.push(cid);
        });
        if (directKids.length > 0) {
          const minKidGen = Math.min(...directKids.map((cid) => genOf.get(cid)));
          if (genOf.get(nid) < minKidGen - 1) {
            genOf.set(nid, minKidGen - 1);
            pulled = true;
          }
        }
      });
      partnerEdgesMap.forEach(({ a, b }) => {
        const ga = genOf.get(a);
        const gb = genOf.get(b);
        if (ga !== gb) {
          const mg = Math.max(ga, gb);
          genOf.set(a, mg);
          genOf.set(b, mg);
          pulled = true;
        }
      });
      if (!pulled) break;
    }

    let minGen = Infinity;
    genOf.forEach((g) => { if (g < minGen) minGen = g; });
    if (!Number.isFinite(minGen)) minGen = 0;
    genOf.forEach((g, nid) => genOf.set(nid, g - minGen));

    // Layout rows top-to-bottom keeping partner chains together and sorting by parent barycenter
    const maxGen = Math.max(0, ...Array.from(genOf.values()));
    const rowMap = new Map();
    for (let g = 0; g <= maxGen; g++) rowMap.set(g, []);
    nodes.forEach((node, nid) => {
      node.generation = genOf.get(nid) || 0;
      rowMap.get(node.generation).push(nid);
    });

    const partnerAdj = new Map();
    partnerEdgesMap.forEach(({ a, b, kind }) => {
      if ((genOf.get(a) || 0) !== (genOf.get(b) || 0)) return;
      if (!partnerAdj.has(a)) partnerAdj.set(a, []);
      if (!partnerAdj.has(b)) partnerAdj.set(b, []);
      partnerAdj.get(a).push({ id: b, kind });
      partnerAdj.get(b).push({ id: a, kind });
    });

    const posX = new Map();
    const posY = new Map();
    const hhIdStr = String(state.selectedHouseholdId);

    const rowUnitLists = [];
    let maxRowWidth = 0;

    for (let g = 0; g <= maxGen; g++) {
      const ids = rowMap.get(g) || [];
      const visitedInRow = new Set();
      const units = [];

      // Sort candidate order in row by parents' average X (if g > 0), then household priority, then name
      ids.sort((a, b) => {
        const pa = parentLinks.get(a) || {};
        const pb = parentLinks.get(b) || {};
        const parentCenter = (p) => {
          const xs = [];
          if (p.motherId && posX.has(p.motherId)) xs.push(posX.get(p.motherId) + NODE_W / 2);
          if (p.fatherId && posX.has(p.fatherId)) xs.push(posX.get(p.fatherId) + NODE_W / 2);
          return xs.length ? xs.reduce((s, v) => s + v, 0) / xs.length : null;
        };
        const ax = parentCenter(pa);
        const bx = parentCenter(pb);
        if (ax !== null && bx !== null && Math.abs(ax - bx) > 1) return ax - bx;
        if (ax !== null && bx === null) return -1;
        if (ax === null && bx !== null) return 1;
        const na = nodes.get(a);
        const nb = nodes.get(b);
        const ha = na.householdId === hhIdStr ? 1 : 0;
        const hb = nb.householdId === hhIdStr ? 1 : 0;
        if (ha !== hb) return hb - ha;
        return (na.fullName || '').localeCompare(nb.fullName || '');
      });

      ids.forEach((seedId) => {
        if (visitedInRow.has(seedId)) return;
        // Build connected chain of partners on this row via BFS so couples & multi-marriages sit adjacent
        const comp = [];
        const q = [seedId];
        visitedInRow.add(seedId);
        while (q.length) {
          const cur = q.shift();
          comp.push(cur);
          const adj = partnerAdj.get(cur) || [];
          adj.forEach(({ id }) => {
            if (!visitedInRow.has(id)) {
              visitedInRow.add(id);
              q.push(id);
            }
          });
        }
        // Order comp neatly: left male/parents or parented node, partner adjacent
        if (comp.length === 2) {
          const n0 = nodes.get(comp[0]);
          const n1 = nodes.get(comp[1]);
          if (n0.gender === 'female' && n1.gender === 'male') {
            comp.reverse();
          }
        }
        const unitParentsAvg = (() => {
          const xs = [];
          comp.forEach((cid) => {
            const p = parentLinks.get(cid) || {};
            if (p.motherId && posX.has(p.motherId)) xs.push(posX.get(p.motherId) + NODE_W / 2);
            if (p.fatherId && posX.has(p.fatherId)) xs.push(posX.get(p.fatherId) + NODE_W / 2);
          });
          return xs.length ? xs.reduce((s, v) => s + v, 0) / xs.length : null;
        })();
        const width = comp.length * NODE_W + Math.max(0, comp.length - 1) * PARTNER_GAP;
        units.push({ members: comp, width, targetX: unitParentsAvg });
      });

      // Sort units using targetX barycenter when available
      units.sort((ua, ub) => {
        if (ua.targetX !== null && ub.targetX !== null && Math.abs(ua.targetX - ub.targetX) > 1) {
          return ua.targetX - ub.targetX;
        }
        if (ua.targetX !== null && ub.targetX === null) return -1;
        if (ua.targetX === null && ub.targetX !== null) return 1;
        return (nodes.get(ua.members[0]).fullName || '').localeCompare(nodes.get(ub.members[0]).fullName || '');
      });

      // Place units on row centered around parent barycenter where possible while enforcing minimum spacing
      let curX = STAGE_PAD;
      const y = STAGE_PAD + g * (NODE_H + ROW_GAP_Y);
      units.forEach((u, uIdx) => {
        if (u.targetX !== null) {
          const desiredStart = u.targetX - u.width / 2;
          if (desiredStart > curX) curX = desiredStart;
        }
        u.x = curX;
        u.members.forEach((mid, mIdx) => {
          const nx = curX + mIdx * (NODE_W + PARTNER_GAP);
          posX.set(mid, nx);
          posY.set(mid, y);
        });
        curX += u.width + (uIdx < units.length - 1 ? SIBLING_GAP : 0);
      });

      const totalW = units.length > 0 ? (curX + STAGE_PAD) : STAGE_PAD * 2;
      if (totalW > maxRowWidth) maxRowWidth = totalW;
      rowUnitLists.push({ g, units, width: totalW });
    }

    // Center narrower rows relative to the widest row if row has no parent-anchored alignment shifts needed
    rowUnitLists.forEach(({ units }) => {
      if (units.length === 0) return;
      const firstX = units[0].x;
      const lastUnit = units[units.length - 1];
      const endX = lastUnit.x + lastUnit.width;
      const usedW = endX - firstX;
      // Only center row 0 (ancestors) or disconnected rows smoothly when shorter than canvas width
      if (usedW + STAGE_PAD * 2 < maxRowWidth && units.every((u) => u.targetX === null)) {
        const shift = Math.round((maxRowWidth - usedW) / 2) - firstX;
        units.forEach((u) => {
          u.members.forEach((mid) => posX.set(mid, posX.get(mid) + shift));
        });
      }
    });

    const laidOutNodes = [];
    nodes.forEach((node, nid) => {
      const p = parentLinks.get(nid) || { motherId: '', fatherId: '' };
      laidOutNodes.push(Object.assign({}, node, {
        x: Math.round(posX.get(nid) || STAGE_PAD),
        y: Math.round(posY.get(nid) || STAGE_PAD),
        motherId: p.motherId,
        fatherId: p.fatherId,
      }));
    });

    const nodeById = new Map(laidOutNodes.map((n) => [n.simId, n]));
    const partnerEdges = [];
    partnerEdgesMap.forEach(({ a, b, kind }) => {
      const na = nodeById.get(a);
      const nb = nodeById.get(b);
      if (!na || !nb) return;
      const left = na.x <= nb.x ? na : nb;
      const right = na.x <= nb.x ? nb : na;
      partnerEdges.push({ a: left.simId, b: right.simId, kind });
    });

    // Group children by exact union key (mother+father sorted) so siblings share a horizontal bus cleanly
    const unionGroups = new Map();
    laidOutNodes.forEach((child) => {
      const m = child.motherId && nodeById.has(child.motherId) ? child.motherId : '';
      const f = child.fatherId && nodeById.has(child.fatherId) ? child.fatherId : '';
      if (!m && !f) return;
      const pair = [m, f].filter(Boolean).sort();
      const key = pair.join('&');
      if (!unionGroups.has(key)) {
        unionGroups.set(key, { parents: pair, children: [] });
      }
      unionGroups.get(key).children.push(child.simId);
    });

    const stageW = Math.max(820, Math.round(maxRowWidth));
    const stageH = Math.max(540, STAGE_PAD * 2 + (maxGen + 1) * NODE_H + maxGen * ROW_GAP_Y);

    return {
      hh,
      nodes: laidOutNodes,
      nodeById,
      childrenOf,
      partnerEdges,
      unionGroups: Array.from(unionGroups.values()),
      generationsCount: maxGen + 1,
      stageW,
      stageH,
    };
  }

  // =========================================================================
  // Relationship Calculator & Lineage Highlighter (Feature 2)
  // =========================================================================
  function computeRelationshipsFrom(anchorId, graph) {
    const relMap = new Map(); // simId -> { label, directLineage }
    if (!anchorId || !graph || !graph.nodeById.has(anchorId)) return relMap;
    const nodeById = graph.nodeById;
    const anchor = nodeById.get(anchorId);

    relMap.set(anchorId, { label: tr('saves.rel_self', {}, 'Выбранный сим'), direct: true });

    // Build ancestor depth map from anchorId
    const ancDepth = new Map([[anchorId, 0]]);
    const aq = [anchorId];
    while (aq.length) {
      const cid = aq.shift();
      const d = ancDepth.get(cid);
      const cn = nodeById.get(cid);
      if (!cn) continue;
      [cn.motherId, cn.fatherId].forEach((pid) => {
        if (pid && nodeById.has(pid) && !ancDepth.has(pid)) {
          ancDepth.set(pid, d + 1);
          aq.push(pid);
        }
      });
    }

    // Build descendant depth map from anchorId
    const kidsMap = new Map();
    nodeById.forEach((n) => {
      [n.motherId, n.fatherId].forEach((pid) => {
        if (pid && nodeById.has(pid)) {
          if (!kidsMap.has(pid)) kidsMap.set(pid, []);
          kidsMap.get(pid).push(n.simId);
        }
      });
    });

    const descDepth = new Map([[anchorId, 0]]);
    const dq = [anchorId];
    while (dq.length) {
      const cur = dq.shift();
      const d = descDepth.get(cur);
      (kidsMap.get(cur) || []).forEach((kidId) => {
        if (!descDepth.has(kidId)) {
          descDepth.set(kidId, d + 1);
          dq.push(kidId);
        }
      });
    }

    // Direct partner
    if (anchor.spouseId && nodeById.has(anchor.spouseId)) {
      const sp = nodeById.get(anchor.spouseId);
      relMap.set(sp.simId, {
        label: sp.gender === 'female' ? tr('saves.rel_spouse_f', {}, 'Жена') : tr('saves.rel_spouse_m', {}, 'Муж'),
        direct: true,
      });
    }
    if (anchor.fianceId && nodeById.has(anchor.fianceId) && !relMap.has(anchor.fianceId)) {
      const fi = nodeById.get(anchor.fianceId);
      relMap.set(fi.simId, {
        label: fi.gender === 'female' ? tr('saves.rel_fiance_f', {}, 'Невеста') : tr('saves.rel_fiance_m', {}, 'Жених'),
        direct: true,
      });
    }

    // Ancestor labels
    ancDepth.forEach((d, sid) => {
      if (d === 0 || relMap.has(sid)) return;
      const n = nodeById.get(sid);
      if (n.isVirtual) {
        relMap.set(sid, { label: '', direct: true });
        return;
      }
      const isF = n.gender === 'female';
      let label = '';
      if (d === 1) label = isF ? tr('saves.rel_mother', {}, 'Мать') : tr('saves.rel_father', {}, 'Отец');
      else if (d === 2) label = isF ? tr('saves.rel_grandmother', {}, 'Бабушка') : tr('saves.rel_grandfather', {}, 'Дедушка');
      else if (d === 3) label = isF ? tr('saves.rel_great_grandmother', {}, 'Прабабушка') : tr('saves.rel_great_grandfather', {}, 'Прадедушка');
      else label = tr('saves.rel_ancestor', { gen: d }, `Предок (${d} пок.)`);
      relMap.set(sid, { label, direct: true });
    });

    // Descendant labels
    descDepth.forEach((d, sid) => {
      if (d === 0 || relMap.has(sid)) return;
      const n = nodeById.get(sid);
      const isF = n.gender === 'female';
      let label = '';
      if (d === 1) label = isF ? tr('saves.rel_daughter', {}, 'Дочь') : tr('saves.rel_son', {}, 'Сын');
      else if (d === 2) label = isF ? tr('saves.rel_granddaughter', {}, 'Внучка') : tr('saves.rel_grandson', {}, 'Внук');
      else if (d === 3) label = isF ? tr('saves.rel_great_granddaughter', {}, 'Правнучка') : tr('saves.rel_great_grandson', {}, 'Правнук');
      else label = tr('saves.rel_descendant', { gen: d }, `Потомок (${d} пок.)`);
      relMap.set(sid, { label, direct: true });
    });

    // Co-parents
    (kidsMap.get(anchorId) || []).forEach((cid) => {
      const c = nodeById.get(cid);
      if (!c) return;
      const other = c.motherId === anchorId ? c.fatherId : c.motherId;
      if (other && nodeById.has(other) && !relMap.has(other)) {
        relMap.set(other, { label: tr('saves.rel_coparent', {}, 'Общий ребёнок'), direct: true });
      }
    });

    // Collateral relatives via shared ancestor map: ancDepth(x) x ancOfOther
    nodeById.forEach((other, oid) => {
      if (relMap.has(oid) || other.isVirtual) return;
      const isF = other.gender === 'female';
      // BFS upward from oid up to 5 hops to find nearest common ancestor in ancDepth
      const oAnc = new Map([[oid, 0]]);
      const q = [oid];
      let best = null;
      while (q.length) {
        const cur = q.shift();
        const od = oAnc.get(cur);
        if (ancDepth.has(cur)) {
          const ad = ancDepth.get(cur);
          if (!best || (ad + od < best.ad + best.od)) {
            best = { lca: cur, ad, od };
          }
        }
        if (od >= 5) continue;
        const cn = nodeById.get(cur);
        if (!cn) continue;
        [cn.motherId, cn.fatherId].forEach((pid) => {
          if (pid && nodeById.has(pid) && !oAnc.has(pid)) {
            oAnc.set(pid, od + 1);
            q.push(pid);
          }
        });
      }

      if (best) {
        const { ad, od } = best;
        if (ad === 1 && od === 1) {
          // Check full vs half sibling
          const sameM = Boolean(anchor.motherId && other.motherId && anchor.motherId === other.motherId);
          const sameF = Boolean(anchor.fatherId && other.fatherId && anchor.fatherId === other.fatherId);
          const isHalf = !(sameM && sameF) && (Boolean(anchor.motherId || other.motherId) && Boolean(anchor.fatherId || other.fatherId));
          const lbl = isHalf
            ? (isF ? tr('saves.rel_half_sister', {}, 'Сводная сестра') : tr('saves.rel_half_brother', {}, 'Сводный брат'))
            : (isF ? tr('saves.rel_sister', {}, 'Сестра') : tr('saves.rel_brother', {}, 'Брат'));
          relMap.set(oid, { label: lbl, direct: true });
        } else if (ad === 2 && od === 1) {
          relMap.set(oid, { label: isF ? tr('saves.rel_aunt', {}, 'Тётя') : tr('saves.rel_uncle', {}, 'Дядя'), direct: false });
        } else if (ad === 1 && od === 2) {
          relMap.set(oid, { label: isF ? tr('saves.rel_niece', {}, 'Племянница') : tr('saves.rel_nephew', {}, 'Племянник'), direct: false });
        } else if (ad === 2 && od === 2) {
          relMap.set(oid, { label: isF ? tr('saves.rel_cousin_f', {}, 'Двоюродная сестра') : tr('saves.rel_cousin_m', {}, 'Двоюродный брат'), direct: false });
        }
      }
    });

    // Spouse/fiance of relatives => in-law
    nodeById.forEach((other, oid) => {
      if (relMap.has(oid) || other.isVirtual) return;
      const partnerId = other.spouseId || other.fianceId;
      if (partnerId && relMap.has(partnerId)) {
        relMap.set(oid, { label: tr('saves.rel_inlaw', {}, 'Свойственник'), direct: false });
      }
    });

    return relMap;
  }

  // =========================================================================
  // Rendering Tree Nodes, SVG Edges, Minimap & Inspector
  // =========================================================================
  function rebuildAndRenderTree(shouldFit) {
    if (!els.nodesLayer || !els.edgesSvg) return;
    const graph = extractSubgraphForHousehold();
    state.graph = graph;

    if (!graph || graph.nodes.length === 0) {
      els.nodesLayer.innerHTML = '';
      els.edgesSvg.innerHTML = '';
      if (els.emptyState) els.emptyState.style.display = 'flex';
      if (els.minimapWrap) els.minimapWrap.style.display = 'none';
      if (els.treeTitle) els.treeTitle.textContent = tr('saves.tab_genealogy', {}, '🌳 Генеалогическое древо');
      if (els.treeMeta) els.treeMeta.textContent = '';
      return;
    }

    if (els.emptyState) els.emptyState.style.display = 'none';
    state.stageSize = { w: graph.stageW, h: graph.stageH };
    if (els.stage) {
      els.stage.style.width = `${graph.stageW}px`;
      els.stage.style.height = `${graph.stageH}px`;
    }

    if (els.treeTitle) {
      els.treeTitle.textContent = `🌳 ${graph.hh.name || 'Семья'}`;
    }
    if (els.treeMeta) {
      const realCount = graph.nodes.filter((n) => !n.isVirtual).length;
      const genText = tr('saves.gen_generations_short', { count: graph.generationsCount }, `${graph.generationsCount} пок.`);
      const relText = tr('saves.gen_relatives_short', { count: realCount }, `${realCount} родств.`);
      els.treeMeta.textContent = `${genText} • ${relText}`;
    }

    renderNodesAndEdges();
    fetchPortraitsForVisibleNodes(graph.nodes);
    if (shouldFit) {
      requestAnimationFrame(() => fitToView());
    } else {
      updateMinimap();
    }
  }

  function getPortraitSourceLabel(source) {
    if (source === 'custom') return tr('saves.gen_portrait_src_custom', {}, 'Свой портрет');
    if (source === 'ltc') return tr('saves.gen_portrait_src_ltc', {}, 'Портрет из кэша игры');
    if (source === 'tray') return tr('saves.gen_portrait_src_tray', {}, 'Портрет из Tray');
    if (source === 'cache') return tr('saves.gen_portrait_src_cache', {}, 'Сохранённый портрет');
    return '';
  }

  function buildAvatarInnerHtml(node, occ, isGhost) {
    const p = (!node.isVirtual && node.simId) ? state.portraits[node.simId] : null;
    const ghostHalo = isGhost ? '<span class="sg-ghost-halo">👻</span>' : '';
    if (p && p.url) {
      const customDot = p.isCustom ? `<span class="sg-portrait-custom-dot" title="${esc(getPortraitSourceLabel('custom'))}">✎</span>` : '';
      return `<img class="sg-node-portrait-img" src="${esc(p.url)}" alt="" loading="lazy">${ghostHalo}${customDot}`;
    }
    return `${occ.icon}${ghostHalo}`;
  }

  function patchRenderedAvatars(updatedIds) {
    if (!els.nodesLayer || !state.graph) return;
    updatedIds.forEach((sid) => {
      const node = state.graph.nodeById.get(sid);
      const card = els.nodesLayer.querySelector(`.sg-node-card[data-sim-id="${CSS.escape(sid)}"]`);
      if (!node || !card) return;
      const av = card.querySelector('.sg-node-avatar');
      if (!av) return;
      const occ = getOccultMeta(node);
      const isGhost = Boolean(node.isGhost && !node.isVirtual);
      const p = state.portraits[sid];
      av.classList.toggle('has-portrait', Boolean(p && p.url));
      av.innerHTML = buildAvatarInnerHtml(node, occ, isGhost);
    });
  }

  async function fetchPortraitsForVisibleNodes(nodes) {
    if (!Array.isArray(nodes) || nodes.length === 0) return;
    const pending = [];
    nodes.forEach((n) => {
      if (!n || n.isVirtual || !n.simId) return;
      if (state.checkedPortraits.has(n.simId)) return;
      state.checkedPortraits.add(n.simId);
      pending.push({
        simId: n.simId,
        fullName: n.fullName || '',
        householdName: n.householdName || '',
      });
    });
    if (pending.length === 0) return;

    try {
      const res = await fetch('/api/saves/sim_portraits_status', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ sims: pending }),
      });
      if (!res.ok) return;
      const json = await res.json();
      const map = (json && json.portraits) || {};
      const updatedIds = Object.keys(map);
      if (updatedIds.length === 0) return;
      updatedIds.forEach((sid) => {
        state.portraits[sid] = map[sid];
      });
      patchRenderedAvatars(updatedIds);
      if (state.selectedSimId && map[state.selectedSimId]) {
        renderInspector();
      }
    } catch (e) {
      console.warn('[SaveGenealogy] Portrait batch resolve failed:', e);
    }
  }

  function triggerPortraitFilePicker(simId) {
    if (!els.portraitFileInput || !simId || isVirtualId(simId)) return;
    state.pendingUploadSimId = String(simId);
    els.portraitFileInput.click();
  }

  async function uploadCustomPortrait(simId, file) {
    const fd = new FormData();
    fd.append('sim_id', String(simId));
    fd.append('file', file);
    try {
      const res = await fetch('/api/saves/sim_portrait/upload', {
        method: 'POST',
        body: fd,
      });
      const json = await res.json();
      if (!res.ok || !json || !json.success || !json.portrait) {
        throw new Error((json && json.error) || 'Upload failed');
      }
      state.portraits[String(simId)] = json.portrait;
      state.checkedPortraits.add(String(simId));
      patchRenderedAvatars([String(simId)]);
      if (state.selectedSimId === String(simId)) renderInspector();
      if (state.lightboxSimId === String(simId)) openPortraitLightbox(String(simId));
      if (typeof window.showToast === 'function') {
        window.showToast(tr('saves.gen_portrait_updated', {}, 'Портрет сима обновлён!'), 'success');
      }
    } catch (e) {
      console.error('[SaveGenealogy] Portrait upload failed:', e);
      if (typeof window.showToast === 'function') {
        window.showToast(tr('saves.gen_portrait_upload_error', {}, 'Не удалось загрузить изображение'), 'error');
      }
    }
  }

  async function resetCustomPortrait(fullSim) {
    if (!fullSim || !fullSim.simId) return;
    try {
      const res = await fetch('/api/saves/sim_portrait/reset', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          sim_id: fullSim.simId,
          fullName: fullSim.fullName || '',
          householdName: fullSim.householdName || '',
        }),
      });
      const json = await res.json();
      if (!res.ok || !json || !json.success) {
        throw new Error((json && json.error) || 'Reset failed');
      }
      if (json.portrait) {
        state.portraits[fullSim.simId] = json.portrait;
      } else {
        delete state.portraits[fullSim.simId];
      }
      patchRenderedAvatars([fullSim.simId]);
      if (state.selectedSimId === fullSim.simId) renderInspector();
      if (state.lightboxSimId === fullSim.simId) {
        if (json.portrait) {
          openPortraitLightbox(fullSim.simId);
        } else {
          closePortraitLightbox();
        }
      }
      if (typeof window.showToast === 'function') {
        window.showToast(tr('saves.gen_portrait_reset_done', {}, 'Свой портрет сброшен'), 'info');
      }
    } catch (e) {
      console.error('[SaveGenealogy] Portrait reset failed:', e);
    }
  }

  function ensureHoverPreviewEl() {
    let tip = document.getElementById('sgPortraitHoverPreview');
    if (!tip) {
      tip = document.createElement('div');
      tip.id = 'sgPortraitHoverPreview';
      tip.className = 'sg-portrait-hover-preview';
      tip.style.display = 'none';
      tip.innerHTML = `
        <div class="sg-portrait-hover-img-wrap">
          <img class="sg-portrait-hover-img" id="sgPortraitHoverImg" alt="">
        </div>
        <div class="sg-portrait-hover-caption">
          <div class="sg-portrait-hover-name" id="sgPortraitHoverName"></div>
          <div class="sg-portrait-hover-sub" id="sgPortraitHoverSub"></div>
        </div>
      `;
      document.body.appendChild(tip);
    }
    return tip;
  }

  function showPortraitHoverPreview(simId, avatarEl, opts) {
    const p = state.portraits[simId];
    const sim = (state.graph && state.graph.nodeById.get(simId)) || (state.genealogy && state.genealogy.sims && state.genealogy.sims[simId]);
    if (!p || !p.url || !sim || !avatarEl) return;

    const tip = ensureHoverPreviewEl();
    const imgWrap = tip.querySelector('.sg-portrait-hover-img-wrap');
    const img = document.getElementById('sgPortraitHoverImg');
    const nameEl = document.getElementById('sgPortraitHoverName');
    const subEl = document.getElementById('sgPortraitHoverSub');
    if (!img || !nameEl || !subEl) return;

    const previewSize = (opts && Number(opts.size) > 0) ? Number(opts.size) : 168;
    tip.style.width = `${previewSize + 16}px`;
    if (imgWrap) {
      imgWrap.style.width = `${previewSize}px`;
      imgWrap.style.height = `${previewSize}px`;
    }
    img.style.width = `${previewSize}px`;
    img.style.height = `${previewSize}px`;

    state.hoveredAvatarSimId = simId;
    img.src = p.url;
    tip.classList.toggle('is-ghost', Boolean(sim.isGhost));
    nameEl.textContent = sim.fullName || '';
    const occ = getOccultMeta(sim);
    const subParts = [formatAge(sim.age), (occ.label && occ.cls !== 'human') ? occ.label : ''].filter(Boolean);
    subEl.textContent = subParts.join(' • ');
    subEl.style.display = subParts.length ? '' : 'none';

    tip.style.display = 'flex';
    const cssZoom = parseFloat(getComputedStyle(document.documentElement).zoom) || 1;
    const rect = avatarEl.getBoundingClientRect();
    const tipRect = tip.getBoundingClientRect();
    const tipW = (tipRect.width || (previewSize + 16)) / cssZoom;
    const tipH = (tipRect.height || (previewSize + 60)) / cssZoom;
    const winW = window.innerWidth / cssZoom;
    const winH = window.innerHeight / cssZoom;
    const avRight = rect.right / cssZoom;
    const avLeft = rect.left / cssZoom;
    const avTop = rect.top / cssZoom;
    const gap = 12;

    let left = avRight + gap;
    if (left + tipW > winW - 12) {
      left = avLeft - tipW - gap;
    }
    if (left < 12) {
      left = Math.max(12, Math.min(winW - tipW - 12, avLeft));
    }
    let top = avTop - Math.round((tipH - rect.height / cssZoom) / 2);
    if (top + tipH > winH - 12) top = winH - tipH - 12;
    if (top < 12) top = 12;

    tip.style.left = `${Math.round(left)}px`;
    tip.style.top = `${Math.round(top)}px`;
  }

  function hidePortraitHoverPreview() {
    state.hoveredAvatarSimId = null;
    const tip = document.getElementById('sgPortraitHoverPreview');
    if (tip) tip.style.display = 'none';
  }

  function ensurePortraitLightboxEl() {
    let modal = document.getElementById('sgPortraitLightbox');
    if (!modal) {
      modal = document.createElement('div');
      modal.id = 'sgPortraitLightbox';
      modal.className = 'sg-portrait-lightbox';
      modal.style.display = 'none';
      modal.addEventListener('click', (e) => {
        if (e.target === modal) closePortraitLightbox();
      });
      document.body.appendChild(modal);
    }
    return modal;
  }

  function openPortraitLightbox(simId) {
    if (!simId || isVirtualId(simId)) return;
    const p = state.portraits[simId];
    const allSims = (state.genealogy && state.genealogy.sims) || {};
    const sim = allSims[simId] || (state.graph && state.graph.nodeById.get(simId));
    if (!p || !p.url || !sim) return;

    hidePortraitHoverPreview();
    state.lightboxSimId = String(simId);
    const modal = ensurePortraitLightboxEl();
    const occ = getOccultMeta(sim);
    const subParts = [formatAge(sim.age), occ.label].filter(Boolean);
    const srcLabel = getPortraitSourceLabel(p.source);

    modal.innerHTML = `
      <div class="sg-portrait-lb-card${sim.isGhost ? ' is-ghost' : ''}">
        <button type="button" class="sg-portrait-lb-close" id="sgLbCloseBtn" title="${esc(tr('settings.btn_close', {}, 'Закрыть'))}">&times;</button>
        <div class="sg-portrait-lb-img-wrap">
          <img class="sg-portrait-lb-img" src="${esc(p.url)}" alt="${esc(sim.fullName || '')}">
        </div>
        <div class="sg-portrait-lb-info">
          <div class="sg-portrait-lb-name">${esc(sim.fullName || '')}</div>
          ${subParts.length ? `<div class="sg-portrait-lb-sub">${esc(subParts.join(' • '))}</div>` : ''}
          <div class="sg-portrait-lb-hh">🏠 ${esc(sim.householdName || tr('saves.gen_homeless', {}, 'Без семьи / Призрак'))}</div>
          ${srcLabel ? `<div class="sg-portrait-lb-src">${p.isCustom ? '✨ ' : '🖼️ '}${esc(srcLabel)}</div>` : ''}
        </div>
        <div class="sg-portrait-lb-actions">
          <button type="button" class="sg-ins-btn" id="sgLbChangeBtn">📷 ${tr('saves.gen_btn_change_portrait', {}, 'Выбрать / сменить портрет')}</button>
          ${p.isCustom ? `<button type="button" class="sg-ins-btn danger-subtle" id="sgLbResetBtn">↩️ ${tr('saves.gen_btn_reset_portrait', {}, 'Сбросить свой портрет')}</button>` : ''}
        </div>
      </div>
    `;
    modal.style.display = 'flex';

    const closeBtn = document.getElementById('sgLbCloseBtn');
    if (closeBtn) closeBtn.onclick = closePortraitLightbox;
    const changeBtn = document.getElementById('sgLbChangeBtn');
    if (changeBtn) changeBtn.onclick = () => triggerPortraitFilePicker(simId);
    const resetBtn = document.getElementById('sgLbResetBtn');
    if (resetBtn) resetBtn.onclick = () => resetCustomPortrait(sim);
  }

  function closePortraitLightbox() {
    state.lightboxSimId = null;
    const modal = document.getElementById('sgPortraitLightbox');
    if (modal) modal.style.display = 'none';
  }

  function renderNodesAndEdges() {
    const graph = state.graph;
    if (!graph) return;

    const relMap = state.selectedSimId ? computeRelationshipsFrom(state.selectedSimId, graph) : new Map();
    const hasSelection = relMap.size > 0;
    const hhIdStr = String(state.selectedHouseholdId);
    const searchQ = state.simSearch;

    // 1. Render SVG Edges
    const svgParts = [];
    const nodeById = graph.nodeById;

    // Partner lines
    graph.partnerEdges.forEach(({ a, b, kind }) => {
      const na = nodeById.get(a);
      const nb = nodeById.get(b);
      if (!na || !nb) return;
      const x1 = na.x + NODE_W;
      const x2 = nb.x;
      const y = na.y + Math.round(NODE_H * 0.44);
      const midX = Math.round((x1 + x2) / 2);
      const isLit = hasSelection && relMap.get(a)?.direct && relMap.get(b)?.direct;
      const dimCls = hasSelection && !isLit ? ' is-dimmed' : (isLit ? ' is-lineage' : '');

      if (x2 >= x1) {
        if (kind === 'spouse') {
          svgParts.push(`<line class="sg-edge sg-edge-spouse${dimCls}" x1="${x1}" y1="${y - 2}" x2="${x2}" y2="${y - 2}" />`);
          svgParts.push(`<line class="sg-edge sg-edge-spouse${dimCls}" x1="${x1}" y1="${y + 2}" x2="${x2}" y2="${y + 2}" />`);
          svgParts.push(`<circle class="sg-edge-badge-bg spouse${dimCls}" cx="${midX}" cy="${y}" r="9" />`);
          svgParts.push(`<text class="sg-edge-badge-icon${dimCls}" x="${midX}" y="${y + 3.5}" text-anchor="middle">💍</text>`);
        } else if (kind === 'fiance') {
          svgParts.push(`<line class="sg-edge sg-edge-fiance${dimCls}" x1="${x1}" y1="${y}" x2="${x2}" y2="${y}" />`);
          svgParts.push(`<circle class="sg-edge-badge-bg fiance${dimCls}" cx="${midX}" cy="${y}" r="9" />`);
          svgParts.push(`<text class="sg-edge-badge-icon${dimCls}" x="${midX}" y="${y + 3.5}" text-anchor="middle">💎</text>`);
        } else {
          svgParts.push(`<line class="sg-edge sg-edge-coparent${dimCls}" x1="${x1}" y1="${y}" x2="${x2}" y2="${y}" />`);
        }
      } else {
        // Non-adjacent multi-marriage partner curve slightly above nodes
        const ax = na.x + NODE_W / 2;
        const bx = nb.x + NODE_W / 2;
        const arcY = na.y - 18;
        const cls = kind === 'spouse' ? 'sg-edge-spouse' : (kind === 'fiance' ? 'sg-edge-fiance' : 'sg-edge-coparent');
        svgParts.push(`<path class="sg-edge ${cls}${dimCls}" d="M ${ax} ${na.y} C ${ax} ${arcY}, ${bx} ${arcY}, ${bx} ${nb.y}" fill="none" />`);
      }
    });

    // Parent -> child rails
    graph.unionGroups.forEach(({ parents, children }) => {
      let ux = 0;
      let uy = 0;
      if (parents.length >= 2) {
        const p1 = nodeById.get(parents[0]);
        const p2 = nodeById.get(parents[1]);
        const left = p1.x <= p2.x ? p1 : p2;
        const right = p1.x <= p2.x ? p2 : p1;
        // If directly adjacent horizontally, drop from midpoint between cards
        if (Math.abs(right.x - (left.x + NODE_W)) <= PARTNER_GAP + 14 && left.y === right.y) {
          ux = Math.round((left.x + NODE_W + right.x) / 2);
          uy = left.y + Math.round(NODE_H * 0.44) + 9;
        } else {
          ux = Math.round(((left.x + right.x) / 2) + NODE_W / 2);
          uy = Math.max(left.y, right.y) + NODE_H;
        }
      } else {
        const p1 = nodeById.get(parents[0]);
        ux = p1.x + Math.round(NODE_W / 2);
        uy = p1.y + NODE_H;
      }

      const childNodes = children.map((cid) => nodeById.get(cid)).filter(Boolean);
      if (childNodes.length === 0) return;

      const minChildY = Math.min(...childNodes.map((c) => c.y));
      const busY = Math.round(Math.max(uy + 18, minChildY - ROW_GAP_Y * 0.42));

      const anyParentLit = parents.some((pid) => relMap.get(pid)?.direct);
      const anyChildLit = childNodes.some((c) => relMap.get(c.simId)?.direct);
      const stemLit = hasSelection && anyParentLit && anyChildLit;
      const stemCls = hasSelection ? (stemLit ? ' is-lineage' : ' is-dimmed') : '';

      // Vertical trunk down from union point to sibling bus
      svgParts.push(`<path class="sg-edge sg-edge-blood${stemCls}" d="M ${ux} ${uy} L ${ux} ${busY}" fill="none" />`);

      // Horizontal bus spanning union x and all children
      const xs = [ux, ...childNodes.map((c) => c.x + Math.round(NODE_W / 2))];
      const minX = Math.min(...xs);
      const maxX = Math.max(...xs);
      if (maxX > minX) {
        svgParts.push(`<path class="sg-edge sg-edge-blood${stemCls}" d="M ${minX} ${busY} L ${maxX} ${busY}" fill="none" />`);
      }

      childNodes.forEach((child) => {
        const cx = child.x + Math.round(NODE_W / 2);
        const cy = child.y;
        const branchLit = hasSelection && anyParentLit && relMap.get(child.simId)?.direct;
        const bCls = hasSelection ? (branchLit ? ' is-lineage' : ' is-dimmed') : '';
        svgParts.push(`<path class="sg-edge sg-edge-blood${bCls}" d="M ${cx} ${busY} L ${cx} ${cy}" fill="none" />`);
      });
    });

    els.edgesSvg.setAttribute('viewBox', `0 0 ${graph.stageW} ${graph.stageH}`);
    els.edgesSvg.setAttribute('width', String(graph.stageW));
    els.edgesSvg.setAttribute('height', String(graph.stageH));
    els.edgesSvg.innerHTML = svgParts.join('');

    // 2. Render Node Cards
    const nodesHtml = graph.nodes.map((node) => {
      const occ = getOccultMeta(node);
      const ageLabel = node.isVirtual ? '' : formatAge(node.age);
      const isSelected = node.simId === state.selectedSimId;
      const isCenter = state.viewMode === 'focus' && node.simId === state.focusSimId;
      const isGhost = Boolean(node.isGhost && !node.isVirtual);
      const isExternal = !node.isVirtual && node.householdId !== hhIdStr;
      const relInfo = relMap.get(node.simId);
      const isSearchMatch = Boolean(searchQ && (node.fullName || '').toLowerCase().includes(searchQ));

      const classes = ['sg-node-card', `occ-${occ.cls}`];
      if (node.gender === 'female') classes.push('gender-f');
      else classes.push('gender-m');
      if (node.isVirtual) classes.push('is-virtual');
      if (isGhost) classes.push('is-ghost');
      if (isExternal) classes.push('is-external');
      if (isSelected) classes.push('is-selected');
      if (isCenter) classes.push('is-center');
      if (isSearchMatch) classes.push('is-search-match');
      if (hasSelection) {
        if (relInfo && relInfo.direct) classes.push('is-lineage');
        else if (!relInfo) classes.push('is-dimmed');
      }

      const relBadgeHtml = relInfo && relInfo.label
        ? `<div class="sg-node-rel-badge${isSelected ? ' self' : ''}">${esc(relInfo.label)}</div>`
        : '';

      const extLabel = isExternal
        ? (node.householdName
          ? `<button type="button" class="sg-node-ext-pill" data-jump-hh="${esc(node.householdId)}" title="${tr('saves.gen_btn_go_household', {}, 'Открыть его семью')}">🏠 ${esc(node.householdName)}</button>`
          : `<span class="sg-node-ext-pill static">🌫️ ${esc(tr('saves.gen_homeless', {}, 'Без семьи / Призрак'))}</span>`)
        : '';

      const subParts = [];
      if (ageLabel) subParts.push(ageLabel);
      if (occ.label && occ.cls !== 'human') subParts.push(occ.label);
      if (isGhost && occ.cls !== 'ghost') subParts.push(tr('saves.sim_type_ghost', {}, 'Призрак'));

      return `
        <div class="${classes.join(' ')}" data-sim-id="${esc(node.simId)}" style="left:${node.x}px; top:${node.y}px; width:${NODE_W}px; height:${NODE_H}px;">
          ${relBadgeHtml}
          <div class="sg-node-main">
            <div class="sg-node-avatar ${occ.cls}${(!node.isVirtual && state.portraits[node.simId]?.url) ? ' has-portrait' : ''}">${buildAvatarInnerHtml(node, occ, isGhost)}</div>
            <div class="sg-node-info">
              <div class="sg-node-name" title="${esc(node.fullName)}">${esc(node.fullName)}</div>
              ${subParts.length ? `<div class="sg-node-meta">${esc(subParts.join(' • '))}</div>` : ''}
              ${extLabel}
            </div>
          </div>
        </div>
      `;
    }).join('');

    els.nodesLayer.innerHTML = nodesHtml;

    els.nodesLayer.querySelectorAll('.sg-node-card').forEach((card) => {
      const sid = card.getAttribute('data-sim-id');
      card.addEventListener('click', (e) => {
        const avatarPortrait = e.target.closest('.sg-node-avatar.has-portrait');
        if (avatarPortrait) {
          e.stopPropagation();
          openPortraitLightbox(sid);
          return;
        }
        const jumpBtn = e.target.closest('[data-jump-hh]');
        if (jumpBtn) {
          e.stopPropagation();
          selectHousehold(jumpBtn.getAttribute('data-jump-hh'));
          return;
        }
        e.stopPropagation();
        selectSim(sid);
      });
      card.addEventListener('dblclick', (e) => {
        if (e.target.closest('[data-jump-hh]') || e.target.closest('.sg-node-avatar.has-portrait')) return;
        e.stopPropagation();
        if (!isVirtualId(sid)) focusSim(sid);
      });
    });

    updateMinimap();
  }

  function selectSim(simId) {
    if (!simId || isVirtualId(simId)) return;
    state.selectedSimId = state.selectedSimId === simId ? null : simId;
    renderNodesAndEdges();
    renderInspector();
  }

  function panToNode(simId) {
    if (!state.graph || !els.viewport) return;
    const node = state.graph.nodeById.get(String(simId));
    if (!node) return;
    const vw = els.viewport.clientWidth || 800;
    const vh = els.viewport.clientHeight || 550;
    const scale = Math.max(state.transform.scale, 0.85);
    state.transform.scale = scale;
    state.transform.x = vw / 2 - (node.x + NODE_W / 2) * scale;
    state.transform.y = vh / 2 - (node.y + NODE_H / 2) * scale;
    applyTransform();
  }

  function highlightAndPanToSimSearch() {
    renderNodesAndEdges();
    if (!state.simSearch || !state.graph) return;
    const hit = state.graph.nodes.find((n) => !n.isVirtual && (n.fullName || '').toLowerCase().includes(state.simSearch));
    if (hit) {
      state.selectedSimId = hit.simId;
      renderNodesAndEdges();
      renderInspector();
      panToNode(hit.simId);
    }
  }

  // =========================================================================
  // Sim Inspector Drawer (Feature 3)
  // =========================================================================
  function renderInspector() {
    if (!els.inspectorDrawer) return;
    if (!state.selectedSimId || !state.graph || !state.graph.nodeById.has(state.selectedSimId)) {
      els.inspectorDrawer.style.display = 'none';
      return;
    }

    const sim = state.graph.nodeById.get(state.selectedSimId);
    if (!sim || sim.isVirtual) {
      els.inspectorDrawer.style.display = 'none';
      return;
    }

    const allSims = (state.genealogy && state.genealogy.sims) || {};
    const occ = getOccultMeta(sim);
    const ageLabel = formatAge(sim.age);
    const fullSim = allSims[sim.simId] || sim;

    // Collect grouped relatives from full save genealogy
    const parents = [fullSim.motherId, fullSim.fatherId].map((id) => allSims[id]).filter(Boolean);
    const partners = [fullSim.spouseId, fullSim.fianceId]
      .filter((v, i, arr) => v && arr.indexOf(v) === i)
      .map((id) => ({ sim: allSims[id], kind: id === fullSim.spouseId ? 'spouse' : 'fiance' }))
      .filter((x) => x.sim);
    const gpIds = Object.values(fullSim.grandparents || {});
    const grandparents = gpIds.filter((v, i, arr) => v && arr.indexOf(v) === i).map((id) => allSims[id]).filter(Boolean);

    const children = Object.values(allSims).filter((s) => s.motherId === sim.simId || s.fatherId === sim.simId);
    const siblingSet = new Set();
    Object.values(allSims).forEach((s) => {
      if (s.simId === sim.simId) return;
      if ((fullSim.motherId && s.motherId === fullSim.motherId) || (fullSim.fatherId && s.fatherId === fullSim.fatherId)) {
        siblingSet.add(s);
      }
    });
    const siblings = Array.from(siblingSet);

    const grandchildren = [];
    const childIdSet = new Set(children.map((c) => c.simId));
    Object.values(allSims).forEach((s) => {
      if ((s.motherId && childIdSet.has(s.motherId)) || (s.fatherId && childIdSet.has(s.fatherId))) {
        grandchildren.push(s);
      }
    });

    const renderGroup = (title, items, tag) => {
      if (!items || items.length === 0) return '';
      const chips = items.map((item) => {
        const s = item.sim || item;
        const inTree = state.graph.nodeById.has(s.simId);
        const badge = item.kind === 'spouse' ? '💍 ' : (item.kind === 'fiance' ? '💎 ' : '');
        return `<button type="button" class="sg-ins-rel-chip${inTree ? '' : ' off-tree'}" data-rel-sim="${esc(s.simId)}" data-rel-hh="${esc(s.householdId || '')}">
          ${badge}${esc(s.fullName)}
        </button>`;
      }).join('');
      return `
        <div class="sg-ins-group">
          <div class="sg-ins-group-title">${esc(title)}</div>
          <div class="sg-ins-group-chips">${chips}</div>
        </div>
      `;
    };

    const casCount = fullSim.casPartsCount || 0;
    const isExtHh = Boolean(fullSim.householdId && String(fullSim.householdId) !== String(state.selectedHouseholdId));
    const portrait = state.portraits[fullSim.simId] || null;
    const portraitSrcLabel = portrait ? getPortraitSourceLabel(portrait.source) : '';
    const insAvatarHtml = (portrait && portrait.url)
      ? `<img class="sg-node-portrait-img" src="${esc(portrait.url)}" alt="">`
      : occ.icon;

    els.inspectorDrawer.style.display = 'flex';
    els.inspectorDrawer.innerHTML = `
      <div class="sg-ins-header">
        <span class="sg-ins-title">${tr('saves.gen_inspector_title', {}, 'Профиль сима')}</span>
        <button type="button" class="sg-ins-close" id="sgInsCloseBtn">&times;</button>
      </div>
      <div class="sg-ins-profile">
        <button type="button" class="sg-ins-avatar-wrap ${occ.cls}${portrait?.url ? ' has-portrait' : ''}" id="sgInsAvatarBtn" title="${tr('saves.gen_btn_change_portrait', {}, 'Выбрать / сменить портрет')}">
          ${insAvatarHtml}
          <span class="sg-ins-avatar-overlay">📷</span>
        </button>
        <div class="sg-ins-profile-info">
          <div class="sg-ins-name">${esc(fullSim.fullName)}</div>
          <div class="sg-ins-sub">${esc([ageLabel, occ.label].filter(Boolean).join(' • '))}</div>
          <div class="sg-ins-hh">🏠 ${esc(fullSim.householdName || tr('saves.gen_homeless', {}, 'Без семьи / Призрак'))}</div>
          ${portraitSrcLabel ? `<div class="sg-ins-portrait-src">${portrait.isCustom ? '✨ ' : '🖼️ '}${esc(portraitSrcLabel)}</div>` : ''}
          ${casCount > 0 ? `<div class="sg-ins-cc">👗 ${esc(tr('saves.gen_cc_count', { count: casCount }, `Деталей CAS: ${casCount}`))}</div>` : ''}
        </div>
      </div>
      <div class="sg-ins-actions">
        <button type="button" class="sg-ins-btn primary" id="sgInsMakeCenterBtn">🎯 ${tr('saves.gen_btn_make_center', {}, 'Сделать центром древа')}</button>
        <button type="button" class="sg-ins-btn" id="sgInsUploadPortraitBtn">📷 ${tr('saves.gen_btn_change_portrait', {}, 'Выбрать / сменить портрет')}</button>
        ${portrait && portrait.isCustom ? `<button type="button" class="sg-ins-btn danger-subtle" id="sgInsResetPortraitBtn">↩️ ${tr('saves.gen_btn_reset_portrait', {}, 'Сбросить свой портрет')}</button>` : ''}
        ${casCount > 0 ? `<button type="button" class="sg-ins-btn" id="sgInsShowCcBtn">👗 ${tr('saves.gen_btn_show_cc', {}, 'Показать CC этого сима')}</button>` : ''}
        ${isExtHh ? `<button type="button" class="sg-ins-btn" id="sgInsGoHouseholdBtn">🏠 ${tr('saves.gen_btn_go_household', {}, 'Открыть его семью')}</button>` : ''}
      </div>
      <div class="sg-ins-rels">
        ${renderGroup(tr('saves.gen_rel_group_partners', {}, 'Партнёр'), partners)}
        ${renderGroup(tr('saves.gen_rel_group_parents', {}, 'Родители'), parents)}
        ${renderGroup(tr('saves.gen_rel_group_siblings', {}, 'Братья и сёстры'), siblings)}
        ${renderGroup(tr('saves.gen_rel_group_children', {}, 'Дети'), children)}
        ${renderGroup(tr('saves.gen_rel_group_grandparents', {}, 'Бабушки и дедушки'), grandparents)}
        ${renderGroup(tr('saves.gen_rel_group_grandchildren', {}, 'Внуки'), grandchildren)}
        ${(parents.length + partners.length + siblings.length + children.length + grandparents.length + grandchildren.length === 0)
          ? `<div class="sg-ins-empty">${tr('saves.gen_no_relatives', {}, 'Прямые родственные связи в этом сейве не найдены')}</div>`
          : ''}
      </div>
    `;

    const closeBtn = document.getElementById('sgInsCloseBtn');
    if (closeBtn) {
      closeBtn.onclick = () => {
        hidePortraitHoverPreview();
        state.selectedSimId = null;
        els.inspectorDrawer.style.display = 'none';
        renderNodesAndEdges();
      };
    }

    const centerBtn = document.getElementById('sgInsMakeCenterBtn');
    if (centerBtn) {
      centerBtn.onclick = () => focusSim(fullSim.simId);
    }

    const avatarBtn = document.getElementById('sgInsAvatarBtn');
    if (avatarBtn) {
      avatarBtn.onclick = () => {
        hidePortraitHoverPreview();
        triggerPortraitFilePicker(fullSim.simId);
      };
      if (portrait && portrait.url) {
        avatarBtn.addEventListener('mouseenter', () => {
          if (state.lightboxSimId) return;
          showPortraitHoverPreview(fullSim.simId, avatarBtn, { size: 216 });
        });
        avatarBtn.addEventListener('mouseleave', hidePortraitHoverPreview);
      }
    }

    const uploadPortraitBtn = document.getElementById('sgInsUploadPortraitBtn');
    if (uploadPortraitBtn) {
      uploadPortraitBtn.onclick = () => triggerPortraitFilePicker(fullSim.simId);
    }

    const resetPortraitBtn = document.getElementById('sgInsResetPortraitBtn');
    if (resetPortraitBtn) {
      resetPortraitBtn.onclick = () => resetCustomPortrait(fullSim);
    }

    const showCcBtn = document.getElementById('sgInsShowCcBtn');
    if (showCcBtn) {
      showCcBtn.onclick = () => {
        if (typeof window.switchSaveTab === 'function') window.switchSaveTab('cc');
        const ccSearch = document.getElementById('saveCcSearchInput');
        if (ccSearch) {
          ccSearch.value = fullSim.fullName || '';
          ccSearch.dispatchEvent(new Event('input', { bubbles: true }));
        }
      };
    }

    const goHhBtn = document.getElementById('sgInsGoHouseholdBtn');
    if (goHhBtn) {
      goHhBtn.onclick = () => selectHousehold(fullSim.householdId);
    }

    els.inspectorDrawer.querySelectorAll('[data-rel-sim]').forEach((btn) => {
      btn.onclick = () => {
        const targetSid = btn.getAttribute('data-rel-sim');
        const targetHh = btn.getAttribute('data-rel-hh');
        if (state.graph && state.graph.nodeById.has(targetSid)) {
          state.selectedSimId = targetSid;
          renderNodesAndEdges();
          renderInspector();
          panToNode(targetSid);
        } else if (targetHh) {
          state.selectedHouseholdId = targetHh;
          focusSim(targetSid);
          renderFamiliesSidebar();
        }
      };
    });
  }

  // =========================================================================
  // Pan, Zoom & Minimap (Feature 5)
  // =========================================================================
  function applyTransform() {
    if (!els.stage) return;
    const { x, y, scale } = state.transform;
    els.stage.style.transform = `translate(${x}px, ${y}px) scale(${scale})`;
    if (els.zoomLabel) {
      els.zoomLabel.textContent = `${Math.round(scale * 100)}%`;
    }
    updateMinimap();
  }

  function zoomAtPoint(factor, cx, cy) {
    const oldScale = state.transform.scale;
    const newScale = Math.max(0.18, Math.min(2.2, oldScale * factor));
    const ratio = newScale / oldScale;
    state.transform.x = cx - (cx - state.transform.x) * ratio;
    state.transform.y = cy - (cy - state.transform.y) * ratio;
    state.transform.scale = newScale;
    applyTransform();
  }

  function zoomByFactor(factor) {
    if (!els.viewport) return;
    const cx = (els.viewport.clientWidth || 800) / 2;
    const cy = (els.viewport.clientHeight || 550) / 2;
    zoomAtPoint(factor, cx, cy);
  }

  function fitToView() {
    if (!els.viewport || !state.graph || state.graph.nodes.length === 0) return;
    const vw = els.viewport.clientWidth || 800;
    const vh = els.viewport.clientHeight || 540;

    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    state.graph.nodes.forEach((n) => {
      if (n.x < minX) minX = n.x;
      if (n.y < minY) minY = n.y;
      if (n.x + NODE_W > maxX) maxX = n.x + NODE_W;
      if (n.y + NODE_H > maxY) maxY = n.y + NODE_H;
    });
    const bw = Math.max(100, maxX - minX);
    const bh = Math.max(100, maxY - minY);
    const pad = 44;
    const scale = Math.max(0.2, Math.min(1.15, (vw - pad * 2) / bw, (vh - pad * 2) / bh));
    state.transform.scale = scale;
    state.transform.x = (vw - bw * scale) / 2 - minX * scale;
    state.transform.y = Math.max(pad, (vh - bh * scale) / 2) - minY * scale;
    applyTransform();
  }

  function updateMinimap() {
    if (!els.minimapWrap || !els.minimapCanvas || !els.viewport || !state.graph) return;
    const nodes = state.graph.nodes || [];
    if (nodes.length < 4) {
      els.minimapWrap.style.display = 'none';
      return;
    }
    els.minimapWrap.style.display = 'block';
    const canvas = els.minimapCanvas;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const cw = canvas.width;
    const ch = canvas.height;
    const sw = state.stageSize.w || 1000;
    const sh = state.stageSize.h || 700;
    const ratio = Math.min(cw / sw, ch / sh);
    const ox = (cw - sw * ratio) / 2;
    const oy = (ch - sh * ratio) / 2;
    const hhIdStr = String(state.selectedHouseholdId);

    ctx.clearRect(0, 0, cw, ch);

    // Draw nodes
    nodes.forEach((n) => {
      const rx = ox + n.x * ratio;
      const ry = oy + n.y * ratio;
      const rw = Math.max(4, NODE_W * ratio);
      const rh = Math.max(3, NODE_H * ratio);
      if (n.simId === state.selectedSimId) ctx.fillStyle = '#f59e0b';
      else if (n.householdId === hhIdStr) ctx.fillStyle = '#38bdf8';
      else if (n.isGhost) ctx.fillStyle = 'rgba(148, 163, 184, 0.45)';
      else ctx.fillStyle = 'rgba(148, 163, 184, 0.85)';
      ctx.fillRect(rx, ry, rw, rh);
    });

    // Draw current viewport frame
    const vw = els.viewport.clientWidth || 800;
    const vh = els.viewport.clientHeight || 540;
    const vx = (-state.transform.x / state.transform.scale) * ratio + ox;
    const vy = (-state.transform.y / state.transform.scale) * ratio + oy;
    const vrw = (vw / state.transform.scale) * ratio;
    const vrh = (vh / state.transform.scale) * ratio;

    ctx.strokeStyle = '#10b981';
    ctx.lineWidth = 1.5;
    ctx.strokeRect(vx, vy, vrw, vrh);
  }

  function panFromMinimapEvent(e) {
    if (!els.minimapCanvas || !els.viewport || !state.graph) return;
    const rect = els.minimapCanvas.getBoundingClientRect();
    const cw = els.minimapCanvas.width;
    const ch = els.minimapCanvas.height;
    const sw = state.stageSize.w || 1000;
    const sh = state.stageSize.h || 700;
    const ratio = Math.min(cw / sw, ch / sh);
    const ox = (cw - sw * ratio) / 2;
    const oy = (ch - sh * ratio) / 2;

    const mx = ((e.clientX - rect.left) / rect.width) * cw;
    const my = ((e.clientY - rect.top) / rect.height) * ch;
    const stageX = (mx - ox) / ratio;
    const stageY = (my - oy) / ratio;

    const vw = els.viewport.clientWidth || 800;
    const vh = els.viewport.clientHeight || 540;
    state.transform.x = vw / 2 - stageX * state.transform.scale;
    state.transform.y = vh / 2 - stageY * state.transform.scale;
    applyTransform();
  }

  // =========================================================================
  // Export to SVG & PNG (Feature 4)
  // =========================================================================
  async function fetchDataUriForPortraitUrl(url) {
    try {
      const res = await fetch(url);
      if (!res.ok) return '';
      const blob = await res.blob();
      return await new Promise((resolve) => {
        const reader = new FileReader();
        reader.onloadend = () => resolve(typeof reader.result === 'string' ? reader.result : '');
        reader.onerror = () => resolve('');
        reader.readAsDataURL(blob);
      });
    } catch (e) {
      return '';
    }
  }

  async function buildExportSvgString() {
    if (!state.graph || state.graph.nodes.length === 0) return '';
    const g = state.graph;
    const isLight = document.body.classList.contains('theme-light');
    const bg = isLight ? '#f8fafc' : '#0b1120';
    const cardBg = isLight ? '#ffffff' : '#162033';
    const cardExtBg = isLight ? '#f1f5f9' : '#121a2b';
    const textMain = isLight ? '#0f172a' : '#f1f5f9';
    const textDim = isLight ? '#64748b' : '#94a3b8';
    const borderCol = isLight ? '#cbd5e1' : '#334155';
    const bloodCol = isLight ? '#64748b' : '#94a3b8';
    const spouseCol = '#f59e0b';
    const fianceCol = '#06b6d4';

    // Pre-fetch visible portraits as inline base64 data URIs for crisp self-contained SVG & PNG
    const portraitDataMap = new Map();
    await Promise.all(g.nodes.map(async (n) => {
      if (n.isVirtual) return;
      const p = state.portraits[n.simId];
      if (p && p.url) {
        const dataUri = await fetchDataUriForPortraitUrl(p.url);
        if (dataUri) portraitDataMap.set(n.simId, dataUri);
      }
    }));

    const relMap = state.selectedSimId ? computeRelationshipsFrom(state.selectedSimId, g) : new Map();
    const headerH = 56;
    const w = g.stageW;
    const h = g.stageH + headerH;
    const out = [];

    out.push(`<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}">`);
    out.push('<defs>');
    portraitDataMap.forEach((_, sid) => {
      const n = g.nodeById.get(sid);
      if (n) {
        out.push(`<clipPath id="sgClip_${sid}"><rect x="${n.x + 10}" y="${n.y + 22}" width="40" height="40" rx="10" /></clipPath>`);
      }
    });
    out.push('</defs>');
    out.push(`<rect width="100%" height="100%" fill="${bg}" />`);
    out.push(`<text x="32" y="38" fill="${textMain}" font-family="Segoe UI, Arial, sans-serif" font-size="22" font-weight="700">${esc(g.hh.name || 'Семья')} (${g.generationsCount} пок.)</text>`);
    out.push(`<g transform="translate(0, ${headerH})">`);

    // Edges
    g.partnerEdges.forEach(({ a, b, kind }) => {
      const na = g.nodeById.get(a);
      const nb = g.nodeById.get(b);
      if (!na || !nb) return;
      const x1 = na.x + NODE_W;
      const x2 = nb.x;
      const y = na.y + Math.round(NODE_H * 0.44);
      const col = kind === 'spouse' ? spouseCol : (kind === 'fiance' ? fianceCol : bloodCol);
      const dash = kind === 'spouse' ? '' : ' stroke-dasharray="6,4"';
      if (x2 >= x1) {
        if (kind === 'spouse') {
          out.push(`<line x1="${x1}" y1="${y - 2}" x2="${x2}" y2="${y - 2}" stroke="${col}" stroke-width="2" />`);
          out.push(`<line x1="${x1}" y1="${y + 2}" x2="${x2}" y2="${y + 2}" stroke="${col}" stroke-width="2" />`);
        } else {
          out.push(`<line x1="${x1}" y1="${y}" x2="${x2}" y2="${y}" stroke="${col}" stroke-width="2"${dash} />`);
        }
      } else {
        const ax = na.x + NODE_W / 2;
        const bx = nb.x + NODE_W / 2;
        out.push(`<path d="M ${ax} ${na.y} C ${ax} ${na.y - 18}, ${bx} ${na.y - 18}, ${bx} ${nb.y}" stroke="${col}" stroke-width="2"${dash} fill="none" />`);
      }
    });

    g.unionGroups.forEach(({ parents, children }) => {
      let ux = 0, uy = 0;
      if (parents.length >= 2) {
        const p1 = g.nodeById.get(parents[0]);
        const p2 = g.nodeById.get(parents[1]);
        const left = p1.x <= p2.x ? p1 : p2;
        const right = p1.x <= p2.x ? p2 : p1;
        if (Math.abs(right.x - (left.x + NODE_W)) <= PARTNER_GAP + 14 && left.y === right.y) {
          ux = Math.round((left.x + NODE_W + right.x) / 2);
          uy = left.y + Math.round(NODE_H * 0.44) + 9;
        } else {
          ux = Math.round(((left.x + right.x) / 2) + NODE_W / 2);
          uy = Math.max(left.y, right.y) + NODE_H;
        }
      } else {
        const p1 = g.nodeById.get(parents[0]);
        ux = p1.x + Math.round(NODE_W / 2);
        uy = p1.y + NODE_H;
      }
      const childNodes = children.map((cid) => g.nodeById.get(cid)).filter(Boolean);
      if (!childNodes.length) return;
      const minChildY = Math.min(...childNodes.map((c) => c.y));
      const busY = Math.round(Math.max(uy + 18, minChildY - ROW_GAP_Y * 0.42));
      out.push(`<path d="M ${ux} ${uy} L ${ux} ${busY}" stroke="${bloodCol}" stroke-width="2" fill="none" />`);
      const xs = [ux, ...childNodes.map((c) => c.x + Math.round(NODE_W / 2))];
      out.push(`<path d="M ${Math.min(...xs)} ${busY} L ${Math.max(...xs)} ${busY}" stroke="${bloodCol}" stroke-width="2" fill="none" />`);
      childNodes.forEach((c) => {
        const cx = c.x + Math.round(NODE_W / 2);
        out.push(`<path d="M ${cx} ${busY} L ${cx} ${c.y}" stroke="${bloodCol}" stroke-width="2" fill="none" />`);
      });
    });

    // Nodes
    const hhIdStr = String(state.selectedHouseholdId);
    g.nodes.forEach((n) => {
      const fill = n.householdId === hhIdStr ? cardBg : cardExtBg;
      const stroke = n.simId === state.selectedSimId ? '#f59e0b' : (n.gender === 'female' ? '#ec4899' : '#38bdf8');
      const opacity = n.isGhost ? '0.68' : '1';
      const dash = (n.isVirtual || n.householdId !== hhIdStr) ? ' stroke-dasharray="4,3"' : '';
      const sub = [formatAge(n.age), n.isGhost ? 'Призрак' : ''].filter(Boolean).join(' • ');
      const rel = relMap.get(n.simId);
      const dataUri = portraitDataMap.get(n.simId);
      const textX = dataUri ? n.x + 58 : n.x + 12;
      const maxChars = dataUri ? 16 : 22;

      out.push(`<g opacity="${opacity}">`);
      out.push(`<rect x="${n.x}" y="${n.y}" width="${NODE_W}" height="${NODE_H}" rx="12" fill="${fill}" stroke="${stroke}" stroke-width="1.6"${dash} />`);
      if (dataUri) {
        out.push(`<rect x="${n.x + 10}" y="${n.y + 22}" width="40" height="40" rx="10" fill="rgba(148,163,184,0.16)" />`);
        out.push(`<image href="${dataUri}" x="${n.x + 10}" y="${n.y + 22}" width="40" height="40" preserveAspectRatio="xMidYMin slice" clip-path="url(#sgClip_${n.simId})" />`);
      }
      out.push(`<text x="${textX}" y="${n.y + 34}" fill="${textMain}" font-family="Segoe UI, Arial, sans-serif" font-size="12.5" font-weight="700">${esc(String(n.fullName || '').slice(0, maxChars))}</text>`);
      if (sub) {
        out.push(`<text x="${textX}" y="${n.y + 52}" fill="${textDim}" font-family="Segoe UI, Arial, sans-serif" font-size="10.5">${esc(sub)}</text>`);
      }
      if (n.householdId !== hhIdStr && n.householdName) {
        out.push(`<text x="${textX}" y="${n.y + 70}" fill="${borderCol}" font-family="Segoe UI, Arial, sans-serif" font-size="10">🏠 ${esc(String(n.householdName).slice(0, maxChars))}</text>`);
      }
      if (rel && rel.label) {
        out.push(`<rect x="${n.x + 10}" y="${n.y - 10}" width="${Math.min(NODE_W - 20, rel.label.length * 7 + 16)}" height="18" rx="9" fill="#6366f1" />`);
        out.push(`<text x="${n.x + 18}" y="${n.y + 2.5}" fill="#ffffff" font-family="Segoe UI, Arial, sans-serif" font-size="10" font-weight="600">${esc(rel.label)}</text>`);
      }
      out.push('</g>');
    });

    out.push('</g></svg>');
    return out.join('');
  }

  function downloadBlob(blob, filename) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  async function exportTreeSvg() {
    const svgStr = await buildExportSvgString();
    if (!svgStr) return;
    const safeName = (state.graph?.hh?.name || 'family_tree').replace(/[^\wа-яА-ЯёЁ-]+/g, '_');
    downloadBlob(new Blob([svgStr], { type: 'image/svg+xml;charset=utf-8' }), `${safeName}_tree.svg`);
    if (typeof window.showToast === 'function') {
      window.showToast(tr('saves.gen_export_done', {}, 'Древо сохранено!'), 'success');
    }
  }

  async function exportTreePng() {
    const svgStr = await buildExportSvgString();
    if (!svgStr) return;
    const safeName = (state.graph?.hh?.name || 'family_tree').replace(/[^\wа-яА-ЯёЁ-]+/g, '_');
    const headerH = 56;
    const sw = state.graph.stageW;
    const sh = state.graph.stageH + headerH;
    const maxDim = 4096;
    const dpiScale = Math.min(2, maxDim / Math.max(sw, sh));

    const img = new Image();
    const svgBlob = new Blob([svgStr], { type: 'image/svg+xml;charset=utf-8' });
    const url = URL.createObjectURL(svgBlob);
    img.onload = () => {
      const canvas = document.createElement('canvas');
      canvas.width = Math.round(sw * dpiScale);
      canvas.height = Math.round(sh * dpiScale);
      const ctx = canvas.getContext('2d');
      ctx.scale(dpiScale, dpiScale);
      ctx.drawImage(img, 0, 0);
      URL.revokeObjectURL(url);
      canvas.toBlob((pngBlob) => {
        if (pngBlob) {
          downloadBlob(pngBlob, `${safeName}_tree.png`);
          if (typeof window.showToast === 'function') {
            window.showToast(tr('saves.gen_export_done', {}, 'Древо сохранено!'), 'success');
          }
        }
      }, 'image/png');
    };
    img.onerror = () => {
      URL.revokeObjectURL(url);
    };
    img.src = url;
  }

  window.SaveGenealogy = {
    init: bindEventsOnce,
    setSaveData,
    onTabActivated,
    selectHousehold,
    focusSim,
    reset,
    exportTreePng,
    exportTreeSvg,
  };
})();

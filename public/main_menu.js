(function () {
  'use strict';

  const escapeHtml = (str) => String(str == null ? '' : str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');

  const tt = (k, params, fb) => (window.t ? window.t(k, params, fb) : (fb || k));

  const MM_ERR_KEY_MAP = {
    'Не указан путь к папке главных экранов.': 'main_menu.err_dir_empty',
    'Указанная папка не существует.': 'loading_screens.err_dir_not_exists',
    'Папка главных экранов не может совпадать с папкой Mods.': 'main_menu.err_dir_same_mods',
    'Папка главных экранов не может находиться внутри папки Mods.': 'main_menu.err_dir_inside_mods',
    'Папка главных экранов не может быть родительской папкой для Mods.': 'main_menu.err_dir_parent_mods',
    'Папка Mods не найдена.': 'loading_screens.err_mods_not_found',
    'Выбранный файл главного экрана не найден.': 'main_menu.err_file_not_found',
    'Файл главного экрана не найден.': 'main_menu.err_file_not_found',
    'Устанавливаемый файл должен находиться в папке библиотеки главных экранов.': 'main_menu.err_must_be_in_library',
    'Файл не находится в папке Mods.': 'loading_screens.err_not_in_mods',
    'Оставляемый файл должен находиться внутри папки Mods.': 'loading_screens.err_must_be_in_mods',
    'Ошибка проверки созданного DBPF-пакета.': 'loading_screens.err_dbpf_verify',
    'В библиотеке нет других главных экранов.': 'main_menu.err_no_other_screens',
    'Изображение не передано.': 'loading_screens.err_no_image_data',
    'Не найден ванильный GameEntryLauncher.gfx в UI.package игры. Укажите папку установленной игры в настройках.': 'main_menu.err_template_not_found',
    'Файл не найден.': 'loading_screens.err_file_not_found',
    'Файл с таким именем уже существует.': 'loading_screens.err_file_exists',
  };

  function localizeMmError(rawErr) {
    const msg = String(rawErr || '').trim();
    if (!msg) return tt('loading_screens.err_generic', {}, 'Error');
    const mappedKey = MM_ERR_KEY_MAP[msg];
    return mappedKey ? tt(mappedKey, {}, msg) : msg;
  }

  let initialized = false;
  let mmState = {
    modsDir: '',
    libraryDir: '',
    activeScreens: [],
    libraryScreens: [],
    autoRotate: false,
    autoRotateFavOnly: false,
  };
  let activeFilter = 'all';
  let searchQuery = '';
  let previewItem = null;
  let mockOverlayVisible = true;
  let mmHasLoaded = false;
  let mmLastSignature = '';
  let mmRenderedLang = '';
  let mmProgressTimer = null;
  let mmFetchPromise = null;
  let mmPreviewBust = 0;
  let mmPrevMaximized = localStorage.getItem('zs_sims4_mm_prev_maximized') === '1';
  let pendingRenameItem = null;
  let pendingDeleteItem = null;

  // Creator state
  let creatorImage = null;
  let creatorImageDataUrl = '';
  let creatorMediaRelPath = '';
  let creatorOffsetX = 0;
  let creatorOffsetY = 0;
  let creatorDragging = false;
  let creatorDragStartX = 0;
  let creatorDragStartY = 0;
  let creatorDragOrigX = 0;
  let creatorDragOrigY = 0;
  let creatorBusy = false;

  const HUD_W = 1920;
  const HUD_H = 1080;
  const BLOCK_LIMITS = {
    nav: { xMin: -15, xMax: 78, yMin: -25, yMax: 55, sMin: 60, sMax: 140 },
    logo: { xMin: -10, xMax: 88, yMin: -5, yMax: 90, sMin: 50, sMax: 160 },
    hero: { xMin: -55, xMax: 55, yMin: -35, yMax: 45, sMin: 50, sMax: 150 },
    tabs: { xMin: -30, xMax: 65, yMin: -5, yMax: 88, sMin: 65, sMax: 135 },
    profile: { xMin: -82, xMax: 18, yMin: -5, yMax: 88, sMin: 65, sMax: 140 },
    version: { xMin: -10, xMax: 88, yMin: -94, yMax: 8, sMin: 65, sMax: 140 },
  };
  const BLOCK_BASE_POS = {
    nav: { x: 0, y: 265 },
    logo: { x: 20, y: 20 },
    hero: { x: 490, y: 329 },
    tabs: { x: 503, y: 20 },
    profile: { x: 1333, y: 20 },
    version: { x: 16, y: 1019 },
  };
  const DEFAULT_COLOR_INPUTS = {
    play_btn_color: '#22c55e',
    menu_btn_color: '#0f172a',
    btn_border_color: '#38bdf8',
    play_text_color: '#ffffff',
    menu_text_color: '#ffffff',
    tabs_text_color: '#ffffff',
    profile_text_color: '#ffffff',
    version_text_color: '#ffffff',
    logo_color: '#ffffff',
  };

  let activeCreatorTab = 'bg';
  let activeLayoutBlock = 'nav';
  let creatorLayoutState = createDefaultLayoutState();
  let creatorStyleState = createDefaultStyleState();
  let blockDragging = null;
  let editingItem = null;
  let creatorBgDirty = false;

  function createDefaultLayoutState() {
    return {
      nav: { x: 0, y: 0, scale: 1.0 },
      logo: { x: 0, y: 0, scale: 1.0 },
      hero: { x: 0, y: 0, scale: 1.0 },
      tabs: { x: 0, y: 0, scale: 1.0 },
      profile: { x: 0, y: 0, scale: 1.0 },
      version: { x: 0, y: 0, scale: 1.0 },
    };
  }

  function createDefaultStyleState() {
    return {
      button_style: 'default',
      text_scale: 1.0,
      btn_opacity: 0.78,
      btn_border_width: 1.0,
      play_btn_color: '',
      menu_btn_color: '',
      btn_border_color: '',
      play_text_color: '',
      menu_text_color: '',
      tabs_text_color: '',
      profile_text_color: '',
      version_text_color: '',
      logo_color: '',
    };
  }

  // DOM refs
  let modal, prevModal, creatorModal;
  let btnClose, btnRefresh, btnRandom, btnOpenCreator;
  let btnSelectFolder, btnOpenFolder, folderPathEl;
  let chkAutoRotate, chkAutoFavOnly;
  let conflictBanner, activeCountBadge, activeContainer, libCountBadge, libGrid;
  let searchInput, filterPills, mmModalBody;
  let loadingBarWrap, loadingStatusText, loadingCountText, loadingPercentEl, loadingProgressFill;

  let btnClosePrev, btnPrevMaximize, prevStage, prevImg, prevLoader, prevBasePlaceholder;
  let prevTitle, prevStatusPill, prevMeta, btnToggleMockOverlay, toggleMockLabel, mmSimOverlay;
  let btnPrevFav, btnPrevRebuild, btnPrevExportPng, btnPrevRename, btnPrevReveal, btnPrevDelete;
  let btnPrevActivate, btnPrevDeactivate;

  let btnCloseCreator, creatorDropZone, creatorCanvas, creatorEmpty, creatorFileInput;
  let creatorSimOverlay, chkCreatorSimOverlay, btnCreatorChooseFile, btnCreatorCenter;
  let creatorNameInput, creatorRes, creatorFitSelect;
  let creatorZoom, creatorZoomVal, creatorDarken, creatorDarkenVal;
  let creatorGradient, creatorGradientVal, creatorBlur, creatorBlurVal, creatorVignette, creatorVignetteVal;
  let layoutPresetBtns, optHideNews, optHidePopups, optHidePromo, optHideHero;
  let optHideTabs, optHideProfile, optHideVersion, optHideLogo, optHideBtnEffects, optApplyToStore;
  let creatorTabBtns, creatorPanes, layoutBlockPills;
  let layoutOffX, layoutOffXVal, layoutOffY, layoutOffYVal, layoutScale, layoutScaleVal;
  let btnResetBlock, btnResetLayout;
  let stylePresetBtns, styleBtnDesign, styleBtnSize, styleBtnSizeVal;
  let styleTextSize, styleTextSizeVal, styleBtnOpacity, styleBtnOpacityVal;
  let styleBorderWidth, styleBorderWidthVal;
  let colorInputs, colorResetBtns;
  let creatorHeaderTitle, btnCreatorSaveLib, btnCreatorSaveInstall, btnCreatorSaveEdit;

  let mmCtxMenu, mmRenameModal, mmRenameInput, btnMmRenameClose, btnMmRenameCancel, btnMmRenameSave;
  let mmDeleteModal, mmDeleteHeading, btnMmDeleteClose, btnMmDeleteCancel, btnMmDeleteConfirm;
  let mmNeedFolderModal, mmNeedFolderErr, btnMmNeedFolderClose, btnMmNeedFolderCancel, btnMmNeedFolderChoose;
  let mmNeedGameDirModal, mmNeedGameDirErr, btnMmNeedGameDirClose, btnMmNeedGameDirCancel, btnMmNeedGameDirChoose;

  let needFolderResolver = null;
  let needGameDirResolver = null;

  function queryElements() {
    modal = document.getElementById('mainMenuModal');
    prevModal = document.getElementById('mainMenuPreviewModal');
    creatorModal = document.getElementById('mainMenuCreatorModal');
    if (!modal) return false;

    btnClose = document.getElementById('btnCloseMmModal');
    btnRefresh = document.getElementById('btnMmRefresh');
    btnRandom = document.getElementById('btnMmRandom');
    btnOpenCreator = document.getElementById('btnMmOpenCreator');
    btnSelectFolder = document.getElementById('btnMmSelectFolder');
    btnOpenFolder = document.getElementById('btnMmOpenFolder');
    folderPathEl = document.getElementById('mmFolderPath');
    chkAutoRotate = document.getElementById('chkMmAutoRotate');
    chkAutoFavOnly = document.getElementById('chkMmAutoRotateFavOnly');
    conflictBanner = document.getElementById('mmConflictBanner');
    activeCountBadge = document.getElementById('mmActiveCountBadge');
    activeContainer = document.getElementById('mmActiveContainer');
    libCountBadge = document.getElementById('mmLibCountBadge');
    libGrid = document.getElementById('mmLibraryGrid');
    searchInput = document.getElementById('mmSearchInput');
    filterPills = modal.querySelectorAll('.mm-filter-pill');
    mmModalBody = document.getElementById('mmModalBody');

    loadingBarWrap = document.getElementById('mmLoadingBarWrap');
    loadingStatusText = document.getElementById('mmLoadingStatusText');
    loadingCountText = document.getElementById('mmLoadingCountText');
    loadingPercentEl = document.getElementById('mmLoadingPercent');
    loadingProgressFill = document.getElementById('mmLoadingProgressFill');

    btnClosePrev = document.getElementById('btnCloseMmPreview');
    btnPrevMaximize = document.getElementById('btnMmPrevMaximize');
    prevStage = document.getElementById('mmPreviewStage');
    prevImg = document.getElementById('mmPreviewImg');
    prevLoader = document.getElementById('mmPreviewLoader');
    prevBasePlaceholder = document.getElementById('mmPrevBasePlaceholder');
    prevTitle = document.getElementById('mmPrevTitle');
    prevStatusPill = document.getElementById('mmPrevStatusPill');
    prevMeta = document.getElementById('mmPrevMeta');
    btnToggleMockOverlay = document.getElementById('btnMmToggleSimOverlay');
    toggleMockLabel = document.getElementById('mmToggleMockLabel');
    mmSimOverlay = document.getElementById('mmSimOverlay');
    btnPrevFav = document.getElementById('btnMmPrevFav');
    btnPrevRebuild = document.getElementById('btnMmPrevRebuild');
    btnPrevExportPng = document.getElementById('btnMmPrevExportPng');
    btnPrevRename = document.getElementById('btnMmPrevRename');
    btnPrevReveal = document.getElementById('btnMmPrevReveal');
    btnPrevDelete = document.getElementById('btnMmPrevDelete');
    btnPrevActivate = document.getElementById('btnMmPrevActivate');
    btnPrevDeactivate = document.getElementById('btnMmPrevDeactivate');

    btnCloseCreator = document.getElementById('btnCloseMmCreator');
    creatorDropZone = document.getElementById('mmCreatorDropZone');
    creatorCanvas = document.getElementById('mmCreatorCanvas');
    creatorEmpty = document.getElementById('mmCreatorEmpty');
    creatorFileInput = document.getElementById('mmCreatorFileInput');
    creatorSimOverlay = document.getElementById('mmCreatorSimOverlay');
    chkCreatorSimOverlay = document.getElementById('chkMmCreatorSimOverlay');
    btnCreatorChooseFile = document.getElementById('btnMmCreatorChooseFile');
    btnCreatorCenter = document.getElementById('btnMmCreatorCenter');
    creatorNameInput = document.getElementById('mmCreatorName');
    creatorRes = document.getElementById('mmCreatorRes');
    creatorFitSelect = document.getElementById('mmCreatorFitMode');
    creatorZoom = document.getElementById('mmCreatorZoom');
    creatorZoomVal = document.getElementById('mmCreatorZoomVal');
    creatorDarken = document.getElementById('mmCreatorDarken');
    creatorDarkenVal = document.getElementById('mmCreatorDarkenVal');
    creatorGradient = document.getElementById('mmCreatorGradient');
    creatorGradientVal = document.getElementById('mmCreatorGradientVal');
    creatorBlur = document.getElementById('mmCreatorBlur');
    creatorBlurVal = document.getElementById('mmCreatorBlurVal');
    creatorVignette = document.getElementById('mmCreatorVignette');
    creatorVignetteVal = document.getElementById('mmCreatorVignetteVal');
    layoutPresetBtns = creatorModal ? creatorModal.querySelectorAll('.mm-preset-btn') : [];
    optHideNews = document.getElementById('mmOptHideNews');
    optHidePopups = document.getElementById('mmOptHidePopups');
    optHidePromo = document.getElementById('mmOptHidePromo');
    optHideHero = document.getElementById('mmOptHideHero');
    optHideTabs = document.getElementById('mmOptHideTabs');
    optHideProfile = document.getElementById('mmOptHideProfile');
    optHideVersion = document.getElementById('mmOptHideVersion');
    optHideLogo = document.getElementById('mmOptHideLogo');
    optHideBtnEffects = document.getElementById('mmOptHideBtnEffects');
    optApplyToStore = document.getElementById('mmOptApplyToStore');
    creatorTabBtns = creatorModal ? creatorModal.querySelectorAll('.mm-creator-tab') : [];
    creatorPanes = creatorModal ? creatorModal.querySelectorAll('.mm-creator-pane') : [];
    layoutBlockPills = creatorModal ? creatorModal.querySelectorAll('.mm-block-pill') : [];
    layoutOffX = document.getElementById('mmLayoutOffX');
    layoutOffXVal = document.getElementById('mmLayoutOffXVal');
    layoutOffY = document.getElementById('mmLayoutOffY');
    layoutOffYVal = document.getElementById('mmLayoutOffYVal');
    layoutScale = document.getElementById('mmLayoutScale');
    layoutScaleVal = document.getElementById('mmLayoutScaleVal');
    btnResetBlock = document.getElementById('btnMmResetBlock');
    btnResetLayout = document.getElementById('btnMmResetLayout');
    stylePresetBtns = creatorModal ? creatorModal.querySelectorAll('[data-mm-style-preset]') : [];
    styleBtnDesign = document.getElementById('mmStyleBtnDesign');
    styleBtnSize = document.getElementById('mmStyleBtnSize');
    styleBtnSizeVal = document.getElementById('mmStyleBtnSizeVal');
    styleTextSize = document.getElementById('mmStyleTextSize');
    styleTextSizeVal = document.getElementById('mmStyleTextSizeVal');
    styleBtnOpacity = document.getElementById('mmStyleBtnOpacity');
    styleBtnOpacityVal = document.getElementById('mmStyleBtnOpacityVal');
    styleBorderWidth = document.getElementById('mmStyleBorderWidth');
    styleBorderWidthVal = document.getElementById('mmStyleBorderWidthVal');
    colorInputs = creatorModal ? creatorModal.querySelectorAll('.mm-color-input') : [];
    colorResetBtns = creatorModal ? creatorModal.querySelectorAll('.mm-color-reset') : [];
    creatorHeaderTitle = document.getElementById('mmCreatorHeaderTitle');
    btnCreatorSaveLib = document.getElementById('btnMmCreatorSaveLib');
    btnCreatorSaveInstall = document.getElementById('btnMmCreatorSaveInstall');
    btnCreatorSaveEdit = document.getElementById('btnMmCreatorSaveEdit');

    mmCtxMenu = document.getElementById('mmContextMenu');
    mmRenameModal = document.getElementById('mmRenameModal');
    mmRenameInput = document.getElementById('mmRenameInput');
    btnMmRenameClose = document.getElementById('btnMmRenameClose');
    btnMmRenameCancel = document.getElementById('btnMmRenameCancel');
    btnMmRenameSave = document.getElementById('btnMmRenameSave');

    mmDeleteModal = document.getElementById('mmDeleteConfirmModal');
    mmDeleteHeading = document.getElementById('mmDeleteHeading');
    btnMmDeleteClose = document.getElementById('btnMmDeleteClose');
    btnMmDeleteCancel = document.getElementById('btnMmDeleteCancel');
    btnMmDeleteConfirm = document.getElementById('btnMmDeleteConfirm');

    mmNeedFolderModal = document.getElementById('mmNeedFolderModal');
    mmNeedFolderErr = document.getElementById('mmNeedFolderErr');
    btnMmNeedFolderClose = document.getElementById('btnMmNeedFolderClose');
    btnMmNeedFolderCancel = document.getElementById('btnMmNeedFolderCancel');
    btnMmNeedFolderChoose = document.getElementById('btnMmNeedFolderChoose');

    mmNeedGameDirModal = document.getElementById('mmNeedGameDirModal');
    mmNeedGameDirErr = document.getElementById('mmNeedGameDirErr');
    btnMmNeedGameDirClose = document.getElementById('btnMmNeedGameDirClose');
    btnMmNeedGameDirCancel = document.getElementById('btnMmNeedGameDirCancel');
    btnMmNeedGameDirChoose = document.getElementById('btnMmNeedGameDirChoose');

    return true;
  }

  function openModalEl(el) {
    if (!el) return;
    el.style.display = 'flex';
    el.classList.add('active');
    if (window.i18n && typeof window.i18n.translateDOM === 'function') {
      window.i18n.translateDOM();
    }
  }

  function closeModalEl(el) {
    if (!el) return;
    el.classList.remove('active');
    el.style.display = 'none';
    if (el === modal) {
      stopLoadingProgressPoll();
      hideContextMenu();
    }
  }

  function hideContextMenu() {
    if (mmCtxMenu) mmCtxMenu.style.display = 'none';
  }

  function previewThumbUrl(item, full = false) {
    const ver = Math.floor(item.mtime || Date.now());
    return `/api/main_menu/preview?path=${encodeURIComponent(item.path)}&full=${full ? '1' : '0'}&v=${ver}&s=${item.fileSize || 0}&b=${mmPreviewBust}`;
  }

  function getKindBadgeText(item) {
    if (!item) return '';
    if (item.isZsCreated) return tt('main_menu.kind_zs', {}, 'Автономный');
    if (item.kind === 'base_gfx') return tt('main_menu.kind_base', {}, 'UI База');
    if (item.kind === 'bg_dds') return tt('main_menu.kind_bg', {}, 'Фон DDS');
    return tt('main_menu.kind_standalone', {}, 'Мод меню');
  }

  function hexToRgba(hex, alpha) {
    if (!hex || !/^#[0-9a-f]{6}$/i.test(hex)) return '';
    const r = parseInt(hex.slice(1, 3), 16);
    const g = parseInt(hex.slice(3, 5), 16);
    const b = parseInt(hex.slice(5, 7), 16);
    return `rgba(${r}, ${g}, ${b}, ${Math.max(0, Math.min(1, Number(alpha) || 0)).toFixed(2)})`;
  }

  function syncHudCanvasScale(overlayEl) {
    if (!overlayEl) return;
    const canvasEl = overlayEl.querySelector('.mm-hud-canvas');
    if (!canvasEl) return;
    const rect = overlayEl.getBoundingClientRect();
    if (rect.width > 10 && rect.height > 10) {
      const s = Math.min(rect.width / HUD_W, rect.height / HUD_H);
      canvasEl.style.transform = `translateX(-50%) scale(${s.toFixed(5)})`;
    }
  }

  function applyMockOverlayOptions(overlayEl, opts) {
    if (!overlayEl) return;
    const o = opts || {};
    const setVis = (sel, hidden) => {
      overlayEl.querySelectorAll(`[data-mm-el="${sel}"]`).forEach(el => {
        el.style.display = hidden ? 'none' : '';
      });
    };
    const tabsOx = Number(o.tabs_offset_x) || 0;
    const tabsOy = Number(o.tabs_offset_y) || 0;
    const tabsSc = Number(o.tabs_scale) || 1;
    const tabsMoved = Math.abs(tabsOx) > 0.001 || Math.abs(tabsOy) > 0.001;
    const tabsScaled = Math.abs(tabsSc - 1.0) > 0.005;
    setVis('news', !!o.hide_news_ads);
    setVis('popups', !!o.hide_popups || !!o.hide_news_ads);
    setVis('promo', !!o.hide_promo_badges);
    setVis('hero', !!o.hide_hero);
    setVis('tabs', !!o.hide_top_tabs);
    setVis('divider', !!o.hide_top_tabs || tabsMoved || tabsScaled);
    setVis('profile', !!o.hide_profile);
    setVis('version', !!o.hide_version);
    setVis('logo', !!o.hide_logo);

    // Позиции и размеры 6 блоков HUD в виртуальных координатах 1920x1080 (origin 0,0 как во Flash)
    const posMap = {
      nav: { ox: Number(o.nav_offset_x) || 0, oy: Number(o.nav_offset_y) || 0, sc: Number(o.nav_scale) || 1 },
      logo: { ox: Number(o.logo_offset_x) || 0, oy: Number(o.logo_offset_y) || 0, sc: Number(o.logo_scale) || 1 },
      hero: { ox: Number(o.hero_offset_x) || 0, oy: Number(o.hero_offset_y) || 0, sc: Number(o.hero_scale) || 1 },
      tabs: { ox: tabsOx, oy: tabsOy, sc: Number(o.tabs_scale) || 1 },
      profile: { ox: Number(o.profile_offset_x) || 0, oy: Number(o.profile_offset_y) || 0, sc: Number(o.profile_scale) || 1 },
      version: { ox: Number(o.version_offset_x) || 0, oy: Number(o.version_offset_y) || 0, sc: Number(o.version_scale) || 1 },
    };
    Object.keys(posMap).forEach(bk => {
      const el = overlayEl.querySelector(`[data-mm-block="${bk}"]`);
      if (!el) return;
      const p = posMap[bk];
      const base = BLOCK_BASE_POS[bk] || { x: 0, y: 0 };
      el.style.left = `${(base.x + p.ox * HUD_W).toFixed(1)}px`;
      el.style.top = `${(base.y + p.oy * HUD_H).toFixed(1)}px`;
      el.style.right = 'auto';
      el.style.bottom = 'auto';
      el.style.transformOrigin = 'top left';
      el.style.transform = `scale(${p.sc.toFixed(3)})`;
      el.classList.toggle('is-selected-block', overlayEl === creatorSimOverlay && activeCreatorTab === 'layout' && activeLayoutBlock === bk);
    });

    // Стили кнопок и текста в масштабе виртуального холста 1920x1080
    const textScale = Math.max(0.75, Math.min(1.35, Number(o.text_scale) || 1));
    const btnStyle = String(o.button_style || 'default');
    const opacity = (o.btn_opacity != null && o.btn_opacity !== '') ? Number(o.btn_opacity) : 0.78;
    const borderW = (o.btn_border_width != null && o.btn_border_width !== '') ? Number(o.btn_border_width) : 1.0;
    const scaledBorderW = Math.max(0, borderW * 1.5);
    const playCol = o.play_btn_color || '';
    const menuCol = o.menu_btn_color || '';
    const borderCol = o.btn_border_color || '';
    const customBtn = (btnStyle !== 'default') || !!playCol || !!menuCol || !!borderCol;

    let radius = '';
    if (customBtn) {
      if (btnStyle === 'pill') radius = '999px';
      else if (btnStyle === 'sharp') radius = '4px';
      else if (btnStyle === 'minimal') radius = '0px';
      else radius = '16px';
    }

    const effAlpha = btnStyle === 'minimal' ? 0 : (btnStyle === 'outline' ? Math.min(opacity, 0.18) : opacity);
    const effBorder = (btnStyle === 'minimal')
      ? '1px solid transparent'
      : (customBtn && borderCol
        ? `${scaledBorderW.toFixed(1)}px solid ${borderCol}`
        : (btnStyle === 'outline' ? `${Math.max(2.0, scaledBorderW).toFixed(1)}px solid ${menuCol || 'rgba(148, 163, 184, 0.85)'}` : ''));

    overlayEl.querySelectorAll('.mm-mock-btn').forEach(btn => {
      const isPlay = btn.classList.contains('is-play');
      const isLarge = btn.classList.contains('is-large');
      const isSmall = btn.classList.contains('is-small');
      const baseFs = isPlay ? 36 : (isLarge ? 32 : (isSmall ? 22 : 26));
      btn.style.fontSize = `${(baseFs * textScale).toFixed(1)}px`;
      btn.style.borderRadius = radius;
      btn.style.border = customBtn ? effBorder : '';
      if (isPlay) {
        const pCol = playCol || '#22c55e';
        btn.style.background = btnStyle === 'minimal' ? 'transparent' : (customBtn ? hexToRgba(pCol, effAlpha) : '');
        btn.style.color = o.play_text_color || o.menu_text_color || '';
        btn.style.boxShadow = (o.hide_button_effects || btnStyle === 'minimal') ? 'none' : '';
      } else {
        const mCol = menuCol || '#0f172a';
        btn.style.background = (!customBtn || btnStyle === 'minimal') ? 'transparent' : hexToRgba(mCol, effAlpha);
        btn.style.color = o.menu_text_color || '';
      }
    });

    const hhWelcome = overlayEl.querySelector('.mm-mock-hh-welcome');
    if (hhWelcome) {
      hhWelcome.style.fontSize = `${(18 * textScale).toFixed(1)}px`;
      hhWelcome.style.color = o.menu_text_color || '';
    }
    const hhName = overlayEl.querySelector('.mm-mock-hh-name');
    if (hhName) {
      hhName.style.fontSize = `${(30 * textScale).toFixed(1)}px`;
      hhName.style.color = o.menu_text_color || '';
    }
    const hhFunds = overlayEl.querySelector('.mm-mock-hh-funds');
    if (hhFunds) {
      hhFunds.style.fontSize = `${(20 * textScale).toFixed(1)}px`;
      hhFunds.style.color = o.menu_text_color || '';
    }

    const logo = overlayEl.querySelector('.mm-mock-logo');
    if (logo) {
      logo.style.fontSize = '30px';
      logo.style.color = o.logo_color || '';
      const pb = logo.querySelector('.mm-mock-plumbob polygon');
      if (pb) pb.setAttribute('fill', o.logo_color || '#4ade80');
    }
    const heroCard = overlayEl.querySelector('.mm-mock-hero-card');
    if (heroCard) {
      heroCard.style.color = o.menu_text_color || '';
    }
    const heroLabel = overlayEl.querySelector('.mm-mock-hero-label');
    if (heroLabel) {
      heroLabel.style.fontSize = `${(22 * textScale).toFixed(1)}px`;
      heroLabel.style.color = o.menu_text_color || '';
    }
    overlayEl.querySelectorAll('.mm-mock-tab').forEach(tab => {
      tab.style.fontSize = `${(24 * textScale).toFixed(1)}px`;
      tab.style.color = o.tabs_text_color || '';
      tab.style.borderRadius = radius || '';
      tab.style.boxShadow = o.hide_button_effects ? 'none' : '';
    });
    const tabsBar = overlayEl.querySelector('.mm-mock-tabs-bar');
    if (tabsBar) {
      tabsBar.style.borderRadius = radius || '';
      tabsBar.style.background = btnStyle === 'minimal' ? 'transparent' : (customBtn ? hexToRgba(menuCol || '#0f172a', effAlpha) : '');
      tabsBar.style.border = effBorder || '';
    }
    const profEl = overlayEl.querySelector('.mm-mock-profile');
    if (profEl) {
      profEl.style.color = o.profile_text_color || '';
    }
    const profPill = overlayEl.querySelector('.mm-mock-profile-pill');
    if (profPill) {
      profPill.style.fontSize = `${(20 * textScale).toFixed(1)}px`;
      profPill.style.color = o.profile_text_color || '';
    }
    const verEl = overlayEl.querySelector('.mm-mock-version');
    if (verEl) {
      verEl.style.fontSize = `${(16 * textScale).toFixed(1)}px`;
      verEl.style.color = o.version_text_color || '';
      verEl.style.background = btnStyle === 'minimal' ? 'transparent' : (customBtn ? hexToRgba(menuCol || '#0f172a', effAlpha * 0.78) : '');
      verEl.style.borderRadius = radius || '';
    }

    syncHudCanvasScale(overlayEl);
  }

  function readCreatorLayoutOptions() {
    return {
      hide_news_ads: !!(optHideNews && optHideNews.checked),
      hide_popups: !!(optHidePopups && optHidePopups.checked),
      hide_promo_badges: !!(optHidePromo && optHidePromo.checked),
      hide_hero: !!(optHideHero && optHideHero.checked),
      hide_top_tabs: !!(optHideTabs && optHideTabs.checked),
      hide_profile: !!(optHideProfile && optHideProfile.checked),
      hide_version: !!(optHideVersion && optHideVersion.checked),
      hide_logo: !!(optHideLogo && optHideLogo.checked),
      hide_button_effects: !!(optHideBtnEffects && optHideBtnEffects.checked),
      apply_to_store: !!(optApplyToStore && optApplyToStore.checked),
      nav_offset_x: creatorLayoutState.nav.x,
      nav_offset_y: creatorLayoutState.nav.y,
      nav_scale: creatorLayoutState.nav.scale,
      logo_offset_x: creatorLayoutState.logo.x,
      logo_offset_y: creatorLayoutState.logo.y,
      logo_scale: creatorLayoutState.logo.scale,
      hero_offset_x: creatorLayoutState.hero.x,
      hero_offset_y: creatorLayoutState.hero.y,
      hero_scale: creatorLayoutState.hero.scale,
      tabs_offset_x: creatorLayoutState.tabs.x,
      tabs_offset_y: creatorLayoutState.tabs.y,
      tabs_scale: creatorLayoutState.tabs.scale,
      profile_offset_x: creatorLayoutState.profile.x,
      profile_offset_y: creatorLayoutState.profile.y,
      profile_scale: creatorLayoutState.profile.scale,
      version_offset_x: creatorLayoutState.version.x,
      version_offset_y: creatorLayoutState.version.y,
      version_scale: creatorLayoutState.version.scale,
      button_style: creatorStyleState.button_style,
      text_scale: creatorStyleState.text_scale,
      btn_opacity: creatorStyleState.btn_opacity,
      btn_border_width: creatorStyleState.btn_border_width,
      play_btn_color: creatorStyleState.play_btn_color,
      menu_btn_color: creatorStyleState.menu_btn_color,
      btn_border_color: creatorStyleState.btn_border_color,
      play_text_color: creatorStyleState.play_text_color,
      menu_text_color: creatorStyleState.menu_text_color,
      tabs_text_color: creatorStyleState.tabs_text_color,
      profile_text_color: creatorStyleState.profile_text_color,
      version_text_color: creatorStyleState.version_text_color,
      logo_color: creatorStyleState.logo_color,
    };
  }

  function syncCreatorTabUI(tabName) {
    activeCreatorTab = tabName || 'bg';
    creatorTabBtns.forEach(b => b.classList.toggle('active', b.dataset.mmTab === activeCreatorTab));
    creatorPanes.forEach(p => p.classList.toggle('active', p.dataset.mmPane === activeCreatorTab));
    if (creatorSimOverlay) {
      creatorSimOverlay.classList.toggle('is-layout-mode', activeCreatorTab === 'layout');
    }
    applyMockOverlayOptions(creatorSimOverlay, readCreatorLayoutOptions());
  }

  function syncLayoutBlockUI() {
    const lim = BLOCK_LIMITS[activeLayoutBlock] || BLOCK_LIMITS.nav;
    const st = creatorLayoutState[activeLayoutBlock] || creatorLayoutState.nav;
    layoutBlockPills.forEach(p => p.classList.toggle('active', p.dataset.mmBlockBtn === activeLayoutBlock));
    if (layoutOffX) {
      layoutOffX.min = String(lim.xMin);
      layoutOffX.max = String(lim.xMax);
      layoutOffX.value = String(Math.round(st.x * 100));
    }
    if (layoutOffXVal) layoutOffXVal.textContent = `${Math.round(st.x * 100)}%`;
    if (layoutOffY) {
      layoutOffY.min = String(lim.yMin);
      layoutOffY.max = String(lim.yMax);
      layoutOffY.value = String(Math.round(st.y * 100));
    }
    if (layoutOffYVal) layoutOffYVal.textContent = `${Math.round(st.y * 100)}%`;
    if (layoutScale) {
      layoutScale.min = String(lim.sMin);
      layoutScale.max = String(lim.sMax);
      layoutScale.value = String(Math.round(st.scale * 100));
    }
    if (layoutScaleVal) layoutScaleVal.textContent = `${Math.round(st.scale * 100)}%`;
    if (activeLayoutBlock === 'nav') {
      if (styleBtnSize) styleBtnSize.value = String(Math.round(st.scale * 100));
      if (styleBtnSizeVal) styleBtnSizeVal.textContent = `${Math.round(st.scale * 100)}%`;
    }
  }

  function syncStyleControlsUI() {
    if (styleBtnDesign) styleBtnDesign.value = creatorStyleState.button_style || 'default';
    if (styleBtnSize) styleBtnSize.value = String(Math.round((creatorLayoutState.nav.scale || 1) * 100));
    if (styleBtnSizeVal) styleBtnSizeVal.textContent = `${Math.round((creatorLayoutState.nav.scale || 1) * 100)}%`;
    if (styleTextSize) styleTextSize.value = String(Math.round((creatorStyleState.text_scale || 1) * 100));
    if (styleTextSizeVal) styleTextSizeVal.textContent = `${Math.round((creatorStyleState.text_scale || 1) * 100)}%`;
    if (styleBtnOpacity) styleBtnOpacity.value = String(Math.round((creatorStyleState.btn_opacity ?? 0.78) * 100));
    if (styleBtnOpacityVal) styleBtnOpacityVal.textContent = `${Math.round((creatorStyleState.btn_opacity ?? 0.78) * 100)}%`;
    if (styleBorderWidth) styleBorderWidth.value = String(creatorStyleState.btn_border_width ?? 1);
    if (styleBorderWidthVal) styleBorderWidthVal.textContent = `${Number(creatorStyleState.btn_border_width ?? 1).toFixed(1)} px`;

    colorInputs.forEach(inp => {
      const k = inp.dataset.mmColor;
      const val = creatorStyleState[k] || '';
      inp.value = val || DEFAULT_COLOR_INPUTS[k] || '#ffffff';
      const stEl = creatorModal ? creatorModal.querySelector(`[data-mm-color-status="${k}"]`) : null;
      if (stEl) {
        if (val) {
          stEl.textContent = val.toUpperCase();
          stEl.classList.add('is-custom');
        } else {
          stEl.textContent = tt('main_menu.color_auto', {}, 'Авто');
          stEl.classList.remove('is-custom');
        }
      }
    });
  }

  function applyStylePreset(preset) {
    creatorStyleState = createDefaultStyleState();
    if (preset === 'glass') {
      creatorStyleState.button_style = 'rounded';
      creatorStyleState.menu_btn_color = '#0f172a';
      creatorStyleState.play_btn_color = '#10b981';
      creatorStyleState.btn_border_color = '#94a3b8';
      creatorStyleState.btn_border_width = 1.0;
      creatorStyleState.btn_opacity = 0.56;
    } else if (preset === 'minimal') {
      creatorStyleState.button_style = 'minimal';
      creatorStyleState.menu_text_color = '#f8fafc';
      creatorStyleState.play_text_color = '#4ade80';
      creatorStyleState.btn_opacity = 0.0;
      if (optHideBtnEffects) optHideBtnEffects.checked = true;
    } else if (preset === 'neon') {
      creatorStyleState.button_style = 'outline';
      creatorStyleState.menu_btn_color = '#090d16';
      creatorStyleState.play_btn_color = '#06b6d4';
      creatorStyleState.btn_border_color = '#38bdf8';
      creatorStyleState.btn_border_width = 2.0;
      creatorStyleState.btn_opacity = 0.22;
      creatorStyleState.play_text_color = '#e0f2fe';
      creatorStyleState.tabs_text_color = '#7dd3fc';
    } else if (preset === 'light') {
      creatorStyleState.button_style = 'pill';
      creatorStyleState.menu_btn_color = '#f8fafc';
      creatorStyleState.play_btn_color = '#0ea5e9';
      creatorStyleState.btn_border_color = '#cbd5e1';
      creatorStyleState.btn_border_width = 1.0;
      creatorStyleState.btn_opacity = 0.86;
      creatorStyleState.menu_text_color = '#0f172a';
      creatorStyleState.play_text_color = '#ffffff';
      creatorStyleState.tabs_text_color = '#0f172a';
    } else if (optHideBtnEffects) {
      optHideBtnEffects.checked = false;
    }
    stylePresetBtns.forEach(b => b.classList.toggle('active', b.dataset.mmStylePreset === preset));
    syncStyleControlsUI();
    applyMockOverlayOptions(creatorSimOverlay, readCreatorLayoutOptions());
  }

  function syncCreatorPresetHighlight() {
    if (!layoutPresetBtns) return;
    const o = readCreatorLayoutOptions();
    let matched = '';
    if (o.hide_news_ads && o.hide_popups && o.hide_promo_badges && !o.hide_hero && !o.hide_top_tabs && !o.hide_profile && !o.hide_version && !o.hide_logo) {
      matched = 'clean';
    } else if (o.hide_news_ads && o.hide_popups && o.hide_promo_badges && o.hide_hero && o.hide_top_tabs && !o.hide_profile && !o.hide_version && !o.hide_logo) {
      matched = 'minimal';
    } else if (o.hide_news_ads && o.hide_popups && o.hide_promo_badges && o.hide_hero && o.hide_top_tabs && o.hide_profile && o.hide_version && o.hide_logo) {
      matched = 'bg_only';
    }
    layoutPresetBtns.forEach(btn => {
      btn.classList.toggle('active', btn.dataset.mmPreset === matched);
    });
  }

  function applyCreatorLayoutPreset(preset) {
    const setChk = (el, val) => { if (el) el.checked = !!val; };
    if (preset === 'clean') {
      setChk(optHideNews, true);
      setChk(optHidePopups, true);
      setChk(optHidePromo, true);
      setChk(optHideHero, false);
      setChk(optHideTabs, false);
      setChk(optHideProfile, false);
      setChk(optHideVersion, false);
      setChk(optHideLogo, false);
    } else if (preset === 'minimal') {
      setChk(optHideNews, true);
      setChk(optHidePopups, true);
      setChk(optHidePromo, true);
      setChk(optHideHero, true);
      setChk(optHideTabs, true);
      setChk(optHideProfile, false);
      setChk(optHideVersion, false);
      setChk(optHideLogo, false);
    } else if (preset === 'bg_only') {
      setChk(optHideNews, true);
      setChk(optHidePopups, true);
      setChk(optHidePromo, true);
      setChk(optHideHero, true);
      setChk(optHideTabs, true);
      setChk(optHideProfile, true);
      setChk(optHideVersion, true);
      setChk(optHideLogo, true);
    }
    syncCreatorPresetHighlight();
    applyMockOverlayOptions(creatorSimOverlay, readCreatorLayoutOptions());
  }

  function computeStateSignature(data) {
    if (!data) return '';
    const pick = (arr) => (Array.isArray(arr) ? arr.map(x => [
      x.path, x.mtime, x.fileSize, x.isFavorite, x.kind, x.width, x.height, x.isZsCreated
    ]) : []);
    return JSON.stringify([
      data.libraryDir || '',
      !!data.autoRotate,
      !!data.autoRotateFavOnly,
      !!data.hasConflict,
      pick(data.activeScreens),
      pick(data.libraryScreens),
    ]);
  }

  function formatScanPhaseLabel(phase) {
    if (phase === 'scanning_mods') return tt('main_menu.loading_scanning_mods', {}, 'Поиск модов главного экрана в папке Mods...');
    if (phase === 'scanning_library') return tt('main_menu.loading_scanning_lib', {}, 'Сканирование библиотеки главных экранов...');
    if (phase === 'inspecting') return tt('main_menu.loading_inspecting', {}, 'Анализ файлов главного экрана...');
    return tt('main_menu.loading_scanning', {}, 'Сканирование модов главного экрана...');
  }

  function stopLoadingProgressPoll() {
    if (mmProgressTimer !== null) {
      clearInterval(mmProgressTimer);
      mmProgressTimer = null;
    }
  }

  function applyProgressUi(st) {
    if (!loadingBarWrap) return;
    const pct = Math.max(0, Math.min(100, Number(st && st.percent) || 0));
    if (loadingStatusText) {
      const base = formatScanPhaseLabel(st && st.phase);
      const curF = st && st.currentFile ? ` — ${st.currentFile}` : '';
      loadingStatusText.textContent = base + curF;
    }
    if (loadingCountText) {
      const total = Number(st && st.total) || 0;
      const proc = Number(st && st.processed) || 0;
      loadingCountText.textContent = total > 0 ? `${proc} / ${total}` : '';
    }
    if (loadingPercentEl) loadingPercentEl.textContent = `${pct}%`;
    if (loadingProgressFill) loadingProgressFill.style.width = `${pct}%`;
  }

  function showLoadingBar() {
    stopLoadingProgressPoll();
    if (!loadingBarWrap) return;
    loadingBarWrap.style.display = 'flex';
    applyProgressUi({ phase: 'scanning_mods', processed: 0, total: 0, percent: 6, currentFile: '' });
    mmProgressTimer = setInterval(async () => {
      try {
        const pr = await fetch('/api/main_menu/progress?t=' + Date.now());
        if (!pr.ok) return;
        const st = await pr.json();
        if (st && st.success) applyProgressUi(st);
      } catch (e) { }
    }, 180);
  }

  function hideLoadingBar() {
    stopLoadingProgressPoll();
    if (!loadingBarWrap) return;
    if (loadingProgressFill) loadingProgressFill.style.width = '100%';
    if (loadingPercentEl) loadingPercentEl.textContent = '100%';
    setTimeout(() => {
      if (!mmFetchPromise && loadingBarWrap) {
        loadingBarWrap.style.display = 'none';
      }
    }, 160);
  }

  function renderLoadingSkeletons() {
    const waitTxt = tt('main_menu.loading_scanning', {}, 'Сканирование модов главного экрана...');
    const hintTxt = tt('loading_screens.loading_wait_hint', {}, 'Первое сканирование кэшируется — последующие открытия будут мгновенными.');
    if (activeContainer) {
      activeContainer.innerHTML = `
        <div class="ls-loading-placeholder">
          <div style="font-weight:600;color:#38bdf8;">⏳ ${escapeHtml(waitTxt)}</div>
          <div style="font-size:12px;opacity:0.85;">${escapeHtml(hintTxt)}</div>
        </div>
      `;
    }
    if (libGrid) {
      libGrid.innerHTML = `<div class="ls-loading-skeleton-grid">${'<div class="ls-skeleton-card"></div>'.repeat(6)}</div>`;
    }
  }

  async function fetchStatus(options = {}) {
    const opts = (options && typeof options === 'object' && !options.target) ? options : {};
    const force = !!opts.force;
    const silent = !!opts.silent;

    if (mmFetchPromise && !force) return mmFetchPromise;

    const showBar = !silent || !mmHasLoaded || force;
    if (!mmHasLoaded) renderLoadingSkeletons();
    if (showBar) showLoadingBar();

    const run = (async () => {
      try {
        const res = await fetch(`/api/main_menu/status?force=${force ? '1' : '0'}&t=${Date.now()}`);
        const data = await res.json();
        if (data && data.success) {
          const curLang = window.i18n ? window.i18n.getCurrentLanguage() : 'ru';
          const newSig = computeStateSignature(data);
          const changed = !mmHasLoaded || force || newSig !== mmLastSignature || curLang !== mmRenderedLang;
          mmState = data;
          mmHasLoaded = true;
          mmLastSignature = newSig;
          if (changed) renderAll();
          if (data.libraryDirError && typeof window.showToast === 'function') {
            window.showToast(localizeMmError(data.libraryDirError), 'warning');
          }
        }
      } catch (e) {
        if (typeof window.showToast === 'function') window.showToast(String(e), 'error');
      } finally {
        if (mmFetchPromise === run) mmFetchPromise = null;
        if (showBar) hideLoadingBar();
      }
    })();

    mmFetchPromise = run;
    return run;
  }

  function renderAll() {
    mmRenderedLang = window.i18n ? window.i18n.getCurrentLanguage() : 'ru';
    if (folderPathEl) {
      folderPathEl.textContent = mmState.libraryDir || tt('loading_screens.folder_not_selected', {}, 'Папка не выбрана');
      folderPathEl.title = mmState.libraryDir || '';
    }
    if (btnOpenFolder) {
      btnOpenFolder.style.display = mmState.libraryDir ? '' : 'none';
    }
    if (chkAutoRotate) chkAutoRotate.checked = !!mmState.autoRotate;
    if (chkAutoFavOnly) {
      chkAutoFavOnly.checked = !!mmState.autoRotateFavOnly;
      chkAutoFavOnly.disabled = !mmState.autoRotate;
    }

    const actives = Array.isArray(mmState.activeScreens) ? mmState.activeScreens : [];
    if (conflictBanner) {
      if (actives.length > 1) {
        conflictBanner.style.display = 'flex';
        conflictBanner.innerHTML = `
          <div style="font-weight:700;">⚠️ ${escapeHtml(tt('main_menu.conflict_title', { count: actives.length }, `Обнаружено несколько замен главного экрана в Mods (${actives.length})!`))}</div>
          <div style="font-size:12px;opacity:0.92;">${escapeHtml(tt('main_menu.conflict_desc', {}, 'В игре должна быть установлена только 1 замена главного экрана. Выберите какую оставить — остальные будут перенесены в библиотеку.'))}</div>
          ${actives.map(a => `
            <div class="ls-conflict-row">
              <span style="font-family:monospace;font-size:12px;overflow:hidden;text-overflow:ellipsis;">${escapeHtml(a.relPath || a.name)} (${escapeHtml(a.sizeFormatted)})</span>
              <button type="button" class="tool-btn mm-keep-conflict-btn" data-path="${escapeHtml(a.path)}">✅ ${escapeHtml(tt('loading_screens.btn_keep_this', {}, 'Оставить этот'))}</button>
            </div>
          `).join('')}
        `;
        conflictBanner.querySelectorAll('.mm-keep-conflict-btn').forEach(btn => {
          btn.addEventListener('click', () => resolveConflict(btn.dataset.path));
        });
      } else {
        conflictBanner.style.display = 'none';
        conflictBanner.innerHTML = '';
      }
    }

    if (activeCountBadge) activeCountBadge.textContent = String(actives.length);
    if (activeContainer) {
      if (actives.length === 0) {
        activeContainer.innerHTML = `
          <div class="ls-empty-box">
            <div style="font-weight:600;margin-bottom:4px;">🏠 ${escapeHtml(tt('main_menu.active_empty_title', {}, 'Пользовательский главный экран не установлен'))}</div>
            <div style="font-size:12px;opacity:0.85;">${escapeHtml(tt('main_menu.active_empty_hint', {}, 'Сейчас игра использует стандартный главный экран The Sims 4. Выберите экран из библиотеки ниже или создайте свой.'))}</div>
          </div>
        `;
      } else {
        const cur = actives[0];
        const resTxt = (cur.width && cur.height) ? `${cur.width}×${cur.height}` : 'UI GFX';
        const aspectBadge = cur.aspect ? `<span>• 📐 ${escapeHtml(cur.aspect)}</span>` : '';
        const rebuildBtn = cur.isZsCreated
          ? `<button type="button" class="tool-btn" id="btnMmActiveRebuild" title="${escapeHtml(tt('main_menu.btn_rebuild_title', {}, 'Пересобрать на основе UI.package игры'))}">🔄 ${escapeHtml(tt('main_menu.btn_rebuild', {}, 'Обновить под игру'))}</button>`
          : '';
        const thumbHtml = cur.hasPreview
          ? `<img src="${previewThumbUrl(cur, false)}" alt="${escapeHtml(cur.displayName)}">`
          : `<div class="mm-base-card-thumb"><span style="font-size:26px;">🏠</span><span>${escapeHtml(getKindBadgeText(cur))}</span></div>`;

        activeContainer.innerHTML = `
          <div class="ls-active-card">
            <div class="ls-active-thumb-wrap" id="mmActiveThumbWrap" title="${escapeHtml(tt('loading_screens.btn_preview', {}, 'Просмотр'))}">
              ${thumbHtml}
            </div>
            <div class="ls-active-info">
              <div>
                <div class="ls-active-name">${escapeHtml(cur.displayName)}</div>
                <div class="ls-active-path">${escapeHtml(cur.relPath || cur.path)}</div>
              </div>
              <div class="ls-active-meta">
                <span>${escapeHtml(getKindBadgeText(cur))}</span>
                <span>•</span>
                <span>${escapeHtml(resTxt)}</span>
                ${aspectBadge}
                <span>•</span>
                <span>💾 ${escapeHtml(cur.sizeFormatted)}</span>
                ${cur.isFavorite ? '<span>• ⭐</span>' : ''}
              </div>
              <div class="ls-active-actions">
                <button type="button" class="btn-primary" id="btnMmActivePreview">${escapeHtml(tt('loading_screens.btn_preview', {}, 'Просмотр'))}</button>
                ${rebuildBtn}
                <button type="button" class="tool-btn" id="btnMmActiveReveal">📂 ${escapeHtml(tt('loading_screens.btn_open_folder', {}, 'Открыть в папке'))}</button>
                <button type="button" class="tool-btn" id="btnMmActiveDeactivate">↩️ ${escapeHtml(tt('loading_screens.btn_deactivate', {}, 'Убрать из Mods'))}</button>
              </div>
            </div>
          </div>
        `;
        const activeCardEl = activeContainer.querySelector('.ls-active-card');
        const thumbW = document.getElementById('mmActiveThumbWrap');
        const btnPrev = document.getElementById('btnMmActivePreview');
        const btnReb = document.getElementById('btnMmActiveRebuild');
        const btnRev = document.getElementById('btnMmActiveReveal');
        const btnDeact = document.getElementById('btnMmActiveDeactivate');
        if (thumbW) thumbW.addEventListener('click', () => openPreview(cur));
        if (btnPrev) btnPrev.addEventListener('click', () => openPreview(cur));
        if (btnReb) btnReb.addEventListener('click', () => rebuildItem(cur));
        if (btnRev) btnRev.addEventListener('click', () => revealItem(cur.path));
        if (btnDeact) btnDeact.addEventListener('click', () => deactivateItem(cur.path));
        if (activeCardEl) activeCardEl.addEventListener('contextmenu', (e) => showContextMenu(e, cur));
      }
    }

    const libs = Array.isArray(mmState.libraryScreens) ? mmState.libraryScreens : [];
    if (libCountBadge) libCountBadge.textContent = String(libs.length);
    if (btnRandom) btnRandom.disabled = libs.length === 0 || !mmState.libraryDir;

    if (libGrid) {
      if (!mmState.libraryDir) {
        libGrid.innerHTML = `<div class="ls-empty-box" style="grid-column:1/-1;">${escapeHtml(tt('main_menu.library_empty_no_dir', {}, 'Укажите отдельную папку (вне папки Mods), где хранятся ваши замены главного экрана.'))}</div>`;
        return;
      }
      let filtered = libs;
      if (activeFilter === 'favorites') {
        filtered = filtered.filter(x => x.isFavorite);
      } else if (activeFilter === 'ultrawide') {
        filtered = filtered.filter(x => x.aspect === '21:9');
      } else if (activeFilter === 'standalone') {
        filtered = filtered.filter(x => x.isZsCreated || x.kind === 'standalone');
      }
      if (searchQuery) {
        const q = searchQuery.toLowerCase();
        filtered = filtered.filter(x =>
          (x.displayName || '').toLowerCase().includes(q) ||
          (x.name || '').toLowerCase().includes(q)
        );
      }
      if (filtered.length === 0) {
        libGrid.innerHTML = `<div class="ls-empty-box" style="grid-column:1/-1;">${escapeHtml(tt('main_menu.library_empty', {}, 'В выбранной папке не найдено файлов главного экрана (.package).'))}</div>`;
        return;
      }

      libGrid.innerHTML = filtered.map((item, i) => {
        const resTxt = (item.width && item.height) ? `${item.width}×${item.height}` : getKindBadgeText(item);
        const thumbHtml = item.hasPreview
          ? `<img src="${previewThumbUrl(item, false)}" loading="lazy" alt="${escapeHtml(item.displayName)}">`
          : `<div class="mm-base-card-thumb"><span style="font-size:28px;">🏠</span><span>${escapeHtml(getKindBadgeText(item))}</span></div>`;
        const aspectBadge = item.aspect === '21:9' ? `<span class="mm-card-aspect-badge">21:9</span>` : '';
        const kindBadge = `<span class="mm-card-kind-badge">${escapeHtml(getKindBadgeText(item))}</span>`;
        return `
          <div class="ls-card" data-idx="${i}">
            <div class="ls-card-thumb">
              ${thumbHtml}
              ${kindBadge}
              ${aspectBadge}
              <button type="button" class="ls-card-fav ${item.isFavorite ? 'is-fav' : ''}" data-fav-name="${escapeHtml(item.name)}" title="${escapeHtml(tt('loading_screens.btn_fav', {}, 'В избранное'))}">${item.isFavorite ? '⭐' : '☆'}</button>
            </div>
            <div class="ls-card-body">
              <div class="ls-card-title" title="${escapeHtml(item.name)}">${escapeHtml(item.displayName)}</div>
              <div class="ls-card-meta">
                <span>${escapeHtml(resTxt)}</span>
                <span>${escapeHtml(item.sizeFormatted)}</span>
              </div>
            </div>
          </div>
        `;
      }).join('');

      libGrid.querySelectorAll('.ls-card').forEach(cardEl => {
        const idx = Number(cardEl.dataset.idx);
        const item = filtered[idx];
        if (!item) return;
        cardEl.addEventListener('click', (e) => {
          if (e.target.closest('.ls-card-fav')) return;
          openPreview(item);
        });
        cardEl.addEventListener('contextmenu', (e) => showContextMenu(e, item));
        const favBtn = cardEl.querySelector('.ls-card-fav');
        if (favBtn) {
          favBtn.addEventListener('click', async (e) => {
            e.stopPropagation();
            await toggleFavorite(item.name);
          });
        }
      });
    }
  }

  function syncToggleMockBtn() {
    if (btnToggleMockOverlay) btnToggleMockOverlay.classList.toggle('active', mockOverlayVisible);
    if (toggleMockLabel) {
      toggleMockLabel.textContent = mockOverlayVisible
        ? tt('main_menu.btn_hide_mock', {}, 'Скрыть макет')
        : tt('main_menu.btn_show_mock', {}, 'Показать макет');
    }
  }

  function applyPrevMaximizedState() {
    if (!prevModal) return;
    prevModal.classList.toggle('is-maximized', mmPrevMaximized);
    if (btnPrevMaximize) btnPrevMaximize.classList.toggle('active', mmPrevMaximized);
  }

  function syncPreviewOverlayBounds() {
    if (mmSimOverlay && prevStage) {
      if (prevImg && prevImg.style.display !== 'none' && prevImg.naturalWidth > 0) {
        const stRect = prevStage.getBoundingClientRect();
        const imRect = prevImg.getBoundingClientRect();
        if (stRect.width > 10 && imRect.width > 10 && imRect.height > 10) {
          mmSimOverlay.style.left = `${(imRect.left - stRect.left).toFixed(1)}px`;
          mmSimOverlay.style.top = `${(imRect.top - stRect.top).toFixed(1)}px`;
          mmSimOverlay.style.width = `${imRect.width.toFixed(1)}px`;
          mmSimOverlay.style.height = `${imRect.height.toFixed(1)}px`;
          mmSimOverlay.style.right = 'auto';
          mmSimOverlay.style.bottom = 'auto';
          syncHudCanvasScale(mmSimOverlay);
          return;
        }
      }
      mmSimOverlay.style.left = '0';
      mmSimOverlay.style.top = '0';
      mmSimOverlay.style.right = '0';
      mmSimOverlay.style.bottom = '0';
      mmSimOverlay.style.width = '';
      mmSimOverlay.style.height = '';
      syncHudCanvasScale(mmSimOverlay);
    }
  }

  function openPreview(item) {
    if (!item || !prevModal) return;
    previewItem = item;
    applyPrevMaximizedState();
    if (prevTitle) prevTitle.textContent = item.displayName || item.name;
    if (prevStatusPill) {
      prevStatusPill.className = 'ls-status-pill' + (item.isActive ? ' is-active' : '');
      prevStatusPill.textContent = item.isActive
        ? tt('loading_screens.badge_active', {}, 'В Mods')
        : tt('loading_screens.badge_library', {}, 'Библиотека');
    }
    const resTxt = (item.width && item.height) ? `${item.width}×${item.height}${item.aspect ? ` (${item.aspect})` : ''}` : getKindBadgeText(item);
    if (prevMeta) {
      prevMeta.textContent = `${item.name} • ${resTxt} • ${item.sizeFormatted}`;
    }

    if (btnPrevActivate) btnPrevActivate.style.display = item.isActive ? 'none' : '';
    if (btnPrevDeactivate) btnPrevDeactivate.style.display = item.isActive ? '' : 'none';
    if (btnPrevRebuild) btnPrevRebuild.style.display = item.isZsCreated ? '' : 'none';
    if (btnPrevExportPng) btnPrevExportPng.style.display = item.hasPreview ? '' : 'none';
    if (btnPrevFav) {
      btnPrevFav.textContent = item.isFavorite ? '⭐' : '☆';
      btnPrevFav.classList.toggle('active', !!item.isFavorite);
    }

    mockOverlayVisible = true;
    applyMockOverlayOptions(mmSimOverlay, item.options || {});
    if (mmSimOverlay) mmSimOverlay.style.display = mockOverlayVisible ? 'block' : 'none';
    syncToggleMockBtn();

    if (prevStage) {
      const iw = Number(item.width) || 0;
      const ih = Number(item.height) || 0;
      const ratio = (iw > 0 && ih > 0) ? (iw / ih) : (16 / 9);
      prevStage.style.aspectRatio = (ratio >= 1.2 && ratio <= 3.6) ? `${iw} / ${ih}` : '16 / 9';
    }

    if (item.hasPreview) {
      if (prevBasePlaceholder) prevBasePlaceholder.style.display = 'none';
      if (prevImg) prevImg.style.display = '';
      if (prevLoader) prevLoader.style.display = 'flex';
      if (prevImg) {
        prevImg.onload = () => {
          if (prevLoader) prevLoader.style.display = 'none';
          requestAnimationFrame(syncPreviewOverlayBounds);
        };
        prevImg.onerror = () => {
          if (prevLoader) prevLoader.style.display = 'none';
          requestAnimationFrame(syncPreviewOverlayBounds);
        };
        prevImg.removeAttribute('src');
        prevImg.src = previewThumbUrl(item, true);
      }
    } else {
      if (prevLoader) prevLoader.style.display = 'none';
      if (prevImg) {
        prevImg.removeAttribute('src');
        prevImg.style.display = 'none';
      }
      if (prevBasePlaceholder) prevBasePlaceholder.style.display = 'flex';
    }

    openModalEl(prevModal);
    requestAnimationFrame(syncPreviewOverlayBounds);
  }

  async function selectLibraryFolder(rawOpts = {}) {
    const opts = (rawOpts && typeof rawOpts === 'object' && !('isTrusted' in rawOpts)) ? rawOpts : {};
    try {
      const res = await fetch('/api/select_folder?kind=main_menu');
      const data = await res.json();
      if (!data || data.canceled || !data.path) return { canceled: true };
      const setRes = await fetch('/api/main_menu/set_dir', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: data.path }),
      });
      const setData = await setRes.json();
      if (!setData || !setData.success) {
        const errMsg = localizeMmError(setData && setData.error);
        if (!opts.suppressToast && typeof window.showToast === 'function') window.showToast(errMsg, 'error');
        return { ok: false, error: errMsg };
      }
      await fetchStatus({ force: true });
      return { ok: true, path: setData.libraryDir || data.path };
    } catch (e) {
      const errMsg = String(e);
      if (!opts.suppressToast && typeof window.showToast === 'function') window.showToast(errMsg, 'error');
      return { ok: false, error: errMsg };
    }
  }

  function closeNeedFolderModal(result) {
    if (mmNeedFolderModal) closeModalEl(mmNeedFolderModal);
    if (needFolderResolver) {
      const r = needFolderResolver;
      needFolderResolver = null;
      r(!!result);
    }
  }

  async function promptLibraryFolderWithWarning() {
    if (mmState.libraryDir) return true;
    if (!mmNeedFolderModal) {
      await selectLibraryFolder();
      return !!mmState.libraryDir;
    }
    if (needFolderResolver) closeNeedFolderModal(false);
    if (mmNeedFolderErr) {
      mmNeedFolderErr.style.display = 'none';
      mmNeedFolderErr.textContent = '';
    }
    openModalEl(mmNeedFolderModal);
    return new Promise((resolve) => {
      needFolderResolver = resolve;
    });
  }

  function closeNeedGameDirModal(result) {
    if (mmNeedGameDirModal) closeModalEl(mmNeedGameDirModal);
    if (needGameDirResolver) {
      const r = needGameDirResolver;
      needGameDirResolver = null;
      r(!!result);
    }
  }

  async function promptGameDirForTemplate() {
    if (!mmNeedGameDirModal) return false;
    if (needGameDirResolver) closeNeedGameDirModal(false);
    if (mmNeedGameDirErr) {
      mmNeedGameDirErr.style.display = 'none';
      mmNeedGameDirErr.textContent = '';
    }
    openModalEl(mmNeedGameDirModal);
    return new Promise((resolve) => {
      needGameDirResolver = resolve;
    });
  }

  async function activateItem(item) {
    if (!item) return;
    if (!mmState.libraryDir) {
      const picked = await promptLibraryFolderWithWarning();
      if (!picked || !mmState.libraryDir) return;
    }
    try {
      const res = await fetch('/api/main_menu/activate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: item.path }),
      });
      const data = await res.json();
      if (!data || !data.success) {
        if (typeof window.showToast === 'function') window.showToast(localizeMmError(data && data.error), 'error');
        return;
      }
      closeModalEl(prevModal);
      if (typeof window.showToast === 'function') {
        window.showToast(tt('main_menu.activated_toast', { name: item.displayName || item.name }, `Основной главный экран установлен: ${item.displayName}`), 'success');
      }
      if (typeof window.loadDirectoryTree === 'function') window.loadDirectoryTree(true, true);
      await fetchStatus({ force: true, silent: true });
    } catch (e) {
      if (typeof window.showToast === 'function') window.showToast(String(e), 'error');
    }
  }

  async function deactivateItem(path) {
    if (!mmState.libraryDir) {
      const picked = await promptLibraryFolderWithWarning();
      if (!picked || !mmState.libraryDir) return;
    }
    try {
      const res = await fetch('/api/main_menu/deactivate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path }),
      });
      const data = await res.json();
      if (!data || !data.success) {
        if (typeof window.showToast === 'function') window.showToast(localizeMmError(data && data.error), 'error');
        return;
      }
      closeModalEl(prevModal);
      if (typeof window.showToast === 'function') {
        window.showToast(tt('main_menu.deactivated_toast', {}, 'Главный экран перенесён в библиотеку'), 'success');
      }
      if (typeof window.loadDirectoryTree === 'function') window.loadDirectoryTree(true, true);
      await fetchStatus({ force: true, silent: true });
    } catch (e) {
      if (typeof window.showToast === 'function') window.showToast(String(e), 'error');
    }
  }

  async function resolveConflict(keepPath) {
    if (!mmState.libraryDir) {
      const picked = await promptLibraryFolderWithWarning();
      if (!picked || !mmState.libraryDir) return;
    }
    try {
      const res = await fetch('/api/main_menu/resolve_conflicts', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ keepPath }),
      });
      const data = await res.json();
      if (!data || !data.success) {
        if (typeof window.showToast === 'function') window.showToast(localizeMmError(data && data.error), 'error');
        return;
      }
      if (typeof window.showToast === 'function') {
        window.showToast(tt('loading_screens.conflict_resolved_toast', {}, 'Конфликт устранён'), 'success');
      }
      if (typeof window.loadDirectoryTree === 'function') window.loadDirectoryTree(true, true);
      await fetchStatus({ force: true, silent: true });
    } catch (e) {
      if (typeof window.showToast === 'function') window.showToast(String(e), 'error');
    }
  }

  async function activateRandom() {
    if (!mmState.libraryDir) {
      const picked = await promptLibraryFolderWithWarning();
      if (!picked || !mmState.libraryDir) return;
    }
    try {
      const res = await fetch('/api/main_menu/random', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({}),
      });
      const data = await res.json();
      if (!data || !data.success) {
        if (typeof window.showToast === 'function') window.showToast(localizeMmError(data && data.error), 'warning');
        return;
      }
      const ch = data.chosen || {};
      if (typeof window.showToast === 'function') {
        window.showToast(tt('main_menu.activated_toast', { name: ch.displayName || ch.name || '' }, `Установлен: ${ch.displayName}`), 'success');
      }
      if (typeof window.loadDirectoryTree === 'function') window.loadDirectoryTree(true, true);
      await fetchStatus({ force: true, silent: true });
    } catch (e) {
      if (typeof window.showToast === 'function') window.showToast(String(e), 'error');
    }
  }

  async function toggleFavorite(name) {
    if (!name) return;
    try {
      await fetch('/api/main_menu/settings', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ toggleFavoriteName: name }),
      });
      await fetchStatus({ silent: true });
      if (previewItem && previewItem.name === name) {
        const all = [...(mmState.activeScreens || []), ...(mmState.libraryScreens || [])];
        const updated = all.find(x => x.name === name);
        if (updated) openPreview(updated);
      }
    } catch (e) { }
  }

  async function rebuildItem(item, isRetry = false) {
    if (!item) return;
    try {
      const res = await fetch('/api/main_menu/rebuild', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: item.path }),
      });
      const data = await res.json();
      if (!data || !data.success) {
        if (data && data.needGameDir && !isRetry) {
          const pickedGame = await promptGameDirForTemplate();
          if (pickedGame) return await rebuildItem(item, true);
          return;
        }
        if (typeof window.showToast === 'function') window.showToast(localizeMmError(data && data.error), 'error');
        return;
      }
      if (typeof window.showToast === 'function') {
        window.showToast(tt('main_menu.rebuilt_toast', { name: item.displayName || item.name }, 'Обновлено на основе текущего UI.package игры'), 'success');
      }
      await fetchStatus({ force: true, silent: true });
      if (previewItem && previewItem.path === item.path && data.item) {
        const updated = Object.assign({}, item, data.item);
        openPreview(updated);
      }
    } catch (e) {
      if (typeof window.showToast === 'function') window.showToast(String(e), 'error');
    }
  }

  async function saveItemPngAs(item) {
    if (!item || !item.hasPreview) return;
    try {
      const res = await fetch('/api/main_menu/save_png_as', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: item.path, dialogTitle: tt('loading_screens.save_png_dialog_title', {}, 'Save image as PNG') }),
      });
      const data = await res.json();
      if (data && data.canceled) return;
      if (!data || !data.success) {
        if (typeof window.showToast === 'function') window.showToast(localizeMmError(data && data.error), 'error');
        return;
      }
      if (typeof window.showToast === 'function') {
        window.showToast(tt('loading_screens.export_png_saved_toast', { path: data.destPath || '' }, `Изображение сохранено: ${data.destPath || ''}`), 'success');
      }
    } catch (e) {
      if (typeof window.showToast === 'function') window.showToast(String(e), 'error');
    }
  }

  async function revealItem(path) {
    if (!path) return;
    try {
      await fetch('/api/main_menu/reveal', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path }),
      });
    } catch (e) { }
  }

  function renameItem(item) {
    if (!item || !mmRenameModal) return;
    pendingRenameItem = item;
    if (mmRenameInput) {
      mmRenameInput.value = item.displayName || '';
      setTimeout(() => { mmRenameInput.focus(); mmRenameInput.select(); }, 30);
    }
    openModalEl(mmRenameModal);
  }

  async function executeRename() {
    const item = pendingRenameItem;
    const newName = mmRenameInput ? mmRenameInput.value.trim() : '';
    if (!item || !newName) return;
    if (btnMmRenameSave) btnMmRenameSave.disabled = true;
    try {
      const res = await fetch('/api/main_menu/rename', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: item.path, newName }),
      });
      const data = await res.json();
      if (!data || !data.success) {
        if (typeof window.showToast === 'function') window.showToast(localizeMmError(data && data.error), 'error');
        return;
      }
      closeModalEl(mmRenameModal);
      pendingRenameItem = null;
      mmPreviewBust++;
      if (typeof window.showToast === 'function') {
        window.showToast(tt('loading_screens.renamed_toast', { name: data.name }, `Переименовано в ${data.name}`), 'success');
      }
      if (typeof window.loadDirectoryTree === 'function') window.loadDirectoryTree(true, true);
      await fetchStatus({ force: true, silent: true });
      if (prevModal && prevModal.classList.contains('active')) {
        const all = [...(mmState.activeScreens || []), ...(mmState.libraryScreens || [])];
        const updated = all.find(x => x.path === data.path);
        if (updated) openPreview(updated);
      }
    } catch (e) {
      if (typeof window.showToast === 'function') window.showToast(String(e), 'error');
    } finally {
      if (btnMmRenameSave) btnMmRenameSave.disabled = false;
    }
  }

  function deleteItem(item) {
    if (!item || !mmDeleteModal) return;
    pendingDeleteItem = item;
    if (mmDeleteHeading) {
      mmDeleteHeading.textContent = tt('main_menu.delete_confirm', { name: item.name }, `Переместить главный экран "${item.name}" в корзину?`);
    }
    openModalEl(mmDeleteModal);
  }

  async function executeDelete() {
    const item = pendingDeleteItem;
    if (!item) return;
    if (btnMmDeleteConfirm) btnMmDeleteConfirm.disabled = true;
    try {
      const res = await fetch('/api/main_menu/delete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: item.path }),
      });
      const data = await res.json();
      if (!data || !data.success) {
        if (typeof window.showToast === 'function') window.showToast(localizeMmError(data && data.error), 'error');
        return;
      }
      closeModalEl(mmDeleteModal);
      pendingDeleteItem = null;
      closeModalEl(prevModal);
      if (typeof window.showToast === 'function') {
        window.showToast(tt('loading_screens.deleted_toast', {}, 'Файл перемещён в корзину'), 'success');
      }
      if (typeof window.loadDirectoryTree === 'function') window.loadDirectoryTree(true, true);
      await fetchStatus({ force: true, silent: true });
    } catch (e) {
      if (typeof window.showToast === 'function') window.showToast(String(e), 'error');
    } finally {
      if (btnMmDeleteConfirm) btnMmDeleteConfirm.disabled = false;
    }
  }

  function showContextMenu(e, item) {
    if (!mmCtxMenu || !item) return;
    e.preventDefault();
    e.stopPropagation();

    const favLabel = item.isFavorite
      ? tt('loading_screens.ctx_remove_fav', {}, 'Убрать из избранного')
      : tt('loading_screens.ctx_add_fav', {}, 'Добавить в избранное');
    const rows = [];
    if (!item.isActive) {
      rows.push(`<div class="context-menu-item" data-act="activate" style="font-weight: 600;">⚡ ${escapeHtml(tt('main_menu.ctx_set_active', {}, 'Установить как основной'))}</div>`);
    } else {
      rows.push(`<div class="context-menu-item" data-act="deactivate">↩️ ${escapeHtml(tt('loading_screens.btn_deactivate', {}, 'Убрать из Mods'))}</div>`);
    }
    rows.push(
      `<div class="context-menu-item" data-act="fav" style="font-weight: 600;">${item.isFavorite ? '🤍' : '⭐'} ${escapeHtml(favLabel)}</div>`,
      `<div class="context-menu-divider"></div>`,
      `<div class="context-menu-item" data-act="reveal">📂 ${escapeHtml(tt('loading_screens.btn_open_folder', {}, 'Открыть в папке'))}</div>`
    );
    if (item.isZsCreated) {
      rows.push(`<div class="context-menu-item" data-act="edit" style="font-weight: 600;">🎨 ${escapeHtml(tt('main_menu.ctx_edit', {}, 'Редактировать'))}</div>`);
      rows.push(`<div class="context-menu-item" data-act="rebuild">🔄 ${escapeHtml(tt('main_menu.btn_rebuild', {}, 'Обновить под игру'))}</div>`);
    }
    if (item.hasPreview) {
      rows.push(`<div class="context-menu-item" data-act="save_png">💾 ${escapeHtml(tt('loading_screens.ctx_save_png', {}, 'Сохранить в PNG'))}</div>`);
    }
    rows.push(`<div class="context-menu-item" data-act="rename">✏️ ${escapeHtml(tt('loading_screens.btn_rename', {}, 'Переименовать'))}</div>`);
    rows.push(`<div class="context-menu-divider"></div>`);
    rows.push(`<div class="context-menu-item danger" data-act="delete">🗑️ ${escapeHtml(tt('loading_screens.btn_delete', {}, 'Удалить в корзину'))}</div>`);

    mmCtxMenu.innerHTML = rows.join('');
    mmCtxMenu.style.display = 'block';
    const mw = mmCtxMenu.offsetWidth || 230;
    const mh = mmCtxMenu.offsetHeight || 220;
    const x = Math.min(e.clientX, window.innerWidth - mw - 10);
    const y = Math.min(e.clientY, window.innerHeight - mh - 10);
    mmCtxMenu.style.left = `${Math.max(8, x)}px`;
    mmCtxMenu.style.top = `${Math.max(8, y)}px`;

    mmCtxMenu.querySelectorAll('.context-menu-item').forEach(el => {
      el.addEventListener('click', () => {
        const act = el.dataset.act;
        hideContextMenu();
        if (act === 'activate') activateItem(item);
        else if (act === 'deactivate') deactivateItem(item.path);
        else if (act === 'fav') toggleFavorite(item.name);
        else if (act === 'reveal') revealItem(item.path);
        else if (act === 'edit') openCreatorForEdit(item);
        else if (act === 'rebuild') rebuildItem(item);
        else if (act === 'save_png') saveItemPngAs(item);
        else if (act === 'rename') renameItem(item);
        else if (act === 'delete') deleteItem(item);
      });
    });
  }

  // -------------------------------------------------------------------------
  // Creator Canvas Rendering & Controls
  // -------------------------------------------------------------------------

  function parseCreatorResolution() {
    const raw = creatorRes ? String(creatorRes.value || '1920x1080') : '1920x1080';
    const m = raw.match(/^(\d+)x(\d+)$/i);
    if (!m) return { w: 1920, h: 1080 };
    return {
      w: Math.max(320, Number(m[1]) || 1920),
      h: Math.max(180, Number(m[2]) || 1080),
    };
  }

  function updateCreatorStageAspect() {
    const { w, h } = parseCreatorResolution();
    if (creatorDropZone) {
      creatorDropZone.style.aspectRatio = `${w} / ${h}`;
    }
    if (creatorCanvas) {
      const baseH = 540;
      const targetCw = Math.max(320, Math.round((w / h) * baseH));
      if (creatorCanvas.width !== targetCw || creatorCanvas.height !== baseH) {
        creatorCanvas.width = targetCw;
        creatorCanvas.height = baseH;
      }
    }
    requestAnimationFrame(() => syncHudCanvasScale(creatorSimOverlay));
  }

  function renderCreatorCanvas() {
    if (!creatorCanvas) return;
    const ctx = creatorCanvas.getContext('2d');
    const cw = creatorCanvas.width;
    const ch = creatorCanvas.height;
    ctx.fillStyle = '#080b13';
    ctx.fillRect(0, 0, cw, ch);
    if (!creatorImage || !creatorImage.naturalWidth) return;

    const iw = creatorImage.naturalWidth;
    const ih = creatorImage.naturalHeight;
    const fit = creatorFitSelect ? creatorFitSelect.value : 'cover';
    const zoom = creatorZoom ? (Number(creatorZoom.value) / 100.0) : 1.0;
    const blurPx = creatorBlur ? Number(creatorBlur.value) : 0;

    if (fit === 'contain_blur') {
      const bgScale = Math.max(cw / iw, ch / ih);
      const bw = iw * bgScale;
      const bh = ih * bgScale;
      ctx.save();
      ctx.filter = 'blur(18px) brightness(0.68)';
      ctx.drawImage(creatorImage, (cw - bw) / 2, (ch - bh) / 2, bw, bh);
      ctx.restore();

      const fgScale = Math.min(cw / iw, ch / ih) * zoom;
      const fw = iw * fgScale;
      const fh = ih * fgScale;
      const px = (cw - fw) / 2 + creatorOffsetX * Math.max(0, (cw - fw) * 0.5);
      const py = (ch - fh) / 2 + creatorOffsetY * Math.max(0, (ch - fh) * 0.5);
      ctx.save();
      if (blurPx > 0) ctx.filter = `blur(${blurPx}px)`;
      ctx.drawImage(creatorImage, px, py, fw, fh);
      ctx.restore();
    } else {
      const scale = Math.max(cw / iw, ch / ih) * zoom;
      const dw = iw * scale;
      const dh = ih * scale;
      const slackX = Math.max(0, dw - cw);
      const slackY = Math.max(0, dh - ch);
      const dx = -(slackX * 0.5 - creatorOffsetX * slackX * 0.5);
      const dy = -(slackY * 0.5 - creatorOffsetY * slackY * 0.5);
      ctx.save();
      if (blurPx > 0) ctx.filter = `blur(${blurPx}px)`;
      ctx.drawImage(creatorImage, dx, dy, dw, dh);
      ctx.restore();
    }

    const darken = creatorDarken ? (Number(creatorDarken.value) / 100.0) : 0;
    if (darken > 0) {
      ctx.fillStyle = `rgba(0, 0, 0, ${darken})`;
      ctx.fillRect(0, 0, cw, ch);
    }

    const vig = creatorVignette ? (Number(creatorVignette.value) / 100.0) : 0;
    if (vig > 0) {
      const vg = ctx.createRadialGradient(cw * 0.5, ch * 0.5, cw * 0.25, cw * 0.5, ch * 0.5, cw * 0.72);
      vg.addColorStop(0, 'rgba(0, 0, 0, 0)');
      vg.addColorStop(1, `rgba(0, 0, 0, ${vig})`);
      ctx.fillStyle = vg;
      ctx.fillRect(0, 0, cw, ch);
    }

    const gradVal = creatorGradient ? (Number(creatorGradient.value) / 100.0) : 0;
    if (gradVal > 0) {
      const gw = cw * 0.42;
      const grad = ctx.createLinearGradient(0, 0, gw, 0);
      grad.addColorStop(0, `rgba(0, 0, 0, ${gradVal})`);
      grad.addColorStop(1, 'rgba(0, 0, 0, 0)');
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, gw, ch);
    }
  }

  function loadCreatorFile(file) {
    if (!file || !file.type || !file.type.startsWith('image/')) return;
    const reader = new FileReader();
    reader.onload = () => {
      creatorImageDataUrl = String(reader.result || '');
      creatorMediaRelPath = '';
      creatorBgDirty = true;
      const img = new Image();
      img.onload = () => {
        creatorImage = img;
        creatorOffsetX = 0;
        creatorOffsetY = 0;
        if (creatorZoom) creatorZoom.value = '100';
        if (creatorZoomVal) creatorZoomVal.textContent = '100%';
        if (creatorEmpty) creatorEmpty.style.display = 'none';
        if (creatorNameInput && !creatorNameInput.value.trim()) {
          const base = (file.name || 'Custom_MainMenu').replace(/\.[^.]+$/, '');
          creatorNameInput.value = `MainMenu_${base}`;
        }
        renderCreatorCanvas();
      };
      img.src = creatorImageDataUrl;
    };
    reader.readAsDataURL(file);
  }

  function openCreator(mediaItem = null) {
    if (!creatorModal) return;
    editingItem = null;
    creatorBgDirty = false;
    if (creatorHeaderTitle) {
      creatorHeaderTitle.setAttribute('data-i18n', 'main_menu.creator_title');
      creatorHeaderTitle.textContent = tt('main_menu.creator_title', {}, 'Создать свой главный экран');
    }
    if (btnCreatorSaveLib) btnCreatorSaveLib.style.display = '';
    if (btnCreatorSaveInstall) btnCreatorSaveInstall.style.display = '';
    if (btnCreatorSaveEdit) btnCreatorSaveEdit.style.display = 'none';
    creatorImage = null;
    creatorImageDataUrl = '';
    creatorMediaRelPath = '';
    creatorOffsetX = 0;
    creatorOffsetY = 0;
    if (creatorZoom) creatorZoom.value = '100';
    if (creatorZoomVal) creatorZoomVal.textContent = '100%';
    if (creatorDarken) creatorDarken.value = '0';
    if (creatorDarkenVal) creatorDarkenVal.textContent = '0%';
    if (creatorGradient) creatorGradient.value = '25';
    if (creatorGradientVal) creatorGradientVal.textContent = '25%';
    if (creatorBlur) creatorBlur.value = '0';
    if (creatorBlurVal) creatorBlurVal.textContent = '0 px';
    if (creatorVignette) creatorVignette.value = '0';
    if (creatorVignetteVal) creatorVignetteVal.textContent = '0%';
    if (creatorEmpty) creatorEmpty.style.display = 'flex';
    if (creatorNameInput) creatorNameInput.value = '';
    if (chkCreatorSimOverlay) chkCreatorSimOverlay.checked = true;
    if (creatorSimOverlay) creatorSimOverlay.style.display = 'block';

    applyCreatorLayoutPreset('clean');
    if (optApplyToStore) optApplyToStore.checked = false;
    if (optHideBtnEffects) optHideBtnEffects.checked = false;

    activeLayoutBlock = 'nav';
    creatorLayoutState = createDefaultLayoutState();
    creatorStyleState = createDefaultStyleState();
    stylePresetBtns.forEach(b => b.classList.toggle('active', b.dataset.mmStylePreset === 'default'));
    syncCreatorTabUI('bg');
    syncLayoutBlockUI();
    syncStyleControlsUI();

    if (creatorRes) {
      try {
        const savedRes = localStorage.getItem('zs_sims4_mm_creator_res');
        if (savedRes && Array.from(creatorRes.options).some(o => o.value === savedRes)) {
          creatorRes.value = savedRes;
        }
      } catch (e) { }
    }
    updateCreatorStageAspect();
    renderCreatorCanvas();

    if (mediaItem && mediaItem.relPath) {
      creatorMediaRelPath = mediaItem.relPath;
      const base = (mediaItem.name || 'Screenshot').replace(/\.[^.]+$/, '');
      if (creatorNameInput) creatorNameInput.value = `MainMenu_${base}`;
      const img = new Image();
      img.crossOrigin = 'anonymous';
      img.onload = () => {
        creatorImage = img;
        if (creatorEmpty) creatorEmpty.style.display = 'none';
        renderCreatorCanvas();
      };
      img.src = `/api/media/file?path=${encodeURIComponent(mediaItem.relPath)}&v=${Math.floor(mediaItem.mtime || Date.now())}`;
    }

    openModalEl(creatorModal);
    requestAnimationFrame(() => syncHudCanvasScale(creatorSimOverlay));
  }

  function openCreatorForEdit(item) {
    if (!creatorModal || !item || !item.isZsCreated) return;
    openCreator(null);
    editingItem = item;
    creatorBgDirty = false;

    if (creatorHeaderTitle) {
      creatorHeaderTitle.setAttribute('data-i18n', 'main_menu.creator_edit_title');
      creatorHeaderTitle.textContent = tt('main_menu.creator_edit_title', {}, 'Редактировать главный экран');
    }
    if (btnCreatorSaveLib) btnCreatorSaveLib.style.display = 'none';
    if (btnCreatorSaveInstall) btnCreatorSaveInstall.style.display = 'none';
    if (btnCreatorSaveEdit) btnCreatorSaveEdit.style.display = '';

    if (creatorNameInput) creatorNameInput.value = item.displayName || '';
    if (creatorRes && item.width && item.height) {
      const targetRes = `${item.width}x${item.height}`;
      if (Array.from(creatorRes.options).some(o => o.value === targetRes)) {
        creatorRes.value = targetRes;
      }
    }
    // Не накладываем повторно левый градиент на уже готовый DDS при редактировании
    if (creatorGradient) creatorGradient.value = '0';
    if (creatorGradientVal) creatorGradientVal.textContent = '0%';

    const o = (item.options && typeof item.options === 'object') ? item.options : {};
    const setChk = (el, val) => { if (el) el.checked = !!val; };
    if ('hide_news_ads' in o) setChk(optHideNews, o.hide_news_ads);
    if ('hide_popups' in o) setChk(optHidePopups, o.hide_popups);
    if ('hide_promo_badges' in o) setChk(optHidePromo, o.hide_promo_badges);
    if ('hide_hero' in o) setChk(optHideHero, o.hide_hero);
    if ('hide_top_tabs' in o) setChk(optHideTabs, o.hide_top_tabs);
    if ('hide_profile' in o) setChk(optHideProfile, o.hide_profile);
    if ('hide_version' in o) setChk(optHideVersion, o.hide_version);
    if ('hide_logo' in o) setChk(optHideLogo, o.hide_logo);
    if ('hide_button_effects' in o) setChk(optHideBtnEffects, o.hide_button_effects);
    if ('apply_to_store' in o) setChk(optApplyToStore, o.apply_to_store);

    creatorLayoutState = createDefaultLayoutState();
    ['nav', 'logo', 'hero', 'tabs', 'profile', 'version'].forEach(bk => {
      if (o[`${bk}_offset_x`] != null) creatorLayoutState[bk].x = Number(o[`${bk}_offset_x`]) || 0;
      if (o[`${bk}_offset_y`] != null) creatorLayoutState[bk].y = Number(o[`${bk}_offset_y`]) || 0;
      if (o[`${bk}_scale`] != null) creatorLayoutState[bk].scale = Number(o[`${bk}_scale`]) || 1;
    });

    creatorStyleState = createDefaultStyleState();
    Object.keys(creatorStyleState).forEach(k => {
      if (o[k] != null && o[k] !== '') creatorStyleState[k] = o[k];
    });
    const isDefaultStyle = (creatorStyleState.button_style === 'default')
      && Math.abs((creatorStyleState.text_scale || 1) - 1) < 0.005
      && !creatorStyleState.play_btn_color
      && !creatorStyleState.menu_btn_color
      && !creatorStyleState.btn_border_color
      && !creatorStyleState.play_text_color
      && !creatorStyleState.menu_text_color
      && !creatorStyleState.tabs_text_color
      && !creatorStyleState.profile_text_color
      && !creatorStyleState.version_text_color
      && !creatorStyleState.logo_color;
    stylePresetBtns.forEach(b => b.classList.toggle('active', isDefaultStyle && b.dataset.mmStylePreset === 'default'));

    syncCreatorPresetHighlight();
    syncLayoutBlockUI();
    syncStyleControlsUI();
    syncCreatorTabUI('layout');
    updateCreatorStageAspect();
    renderCreatorCanvas();

    if (item.hasPreview) {
      const img = new Image();
      img.crossOrigin = 'anonymous';
      img.onload = () => {
        creatorImage = img;
        if (creatorEmpty) creatorEmpty.style.display = 'none';
        renderCreatorCanvas();
      };
      img.src = previewThumbUrl(item, true);
    }
  }

  async function submitEdit(isRetry = false) {
    if (creatorBusy || !editingItem) return;
    creatorBusy = true;
    const origHtml = btnCreatorSaveEdit ? btnCreatorSaveEdit.innerHTML : '';
    if (btnCreatorSaveEdit) {
      btnCreatorSaveEdit.disabled = true;
      btnCreatorSaveEdit.textContent = tt('loading_screens.creating_status', {}, 'Сборка .package...');
    }

    try {
      const payload = {
        path: editingItem.path,
        name: (creatorNameInput ? creatorNameInput.value.trim() : '') || editingItem.displayName || 'Custom_MainMenu',
        resolution: creatorRes ? creatorRes.value : '1920x1080',
        reencodeBg: !!(creatorBgDirty || creatorImageDataUrl),
        fitMode: creatorFitSelect ? creatorFitSelect.value : 'cover',
        zoom: creatorZoom ? Number(creatorZoom.value) / 100.0 : 1.0,
        offsetX: creatorOffsetX,
        offsetY: creatorOffsetY,
        darken: creatorDarken ? Number(creatorDarken.value) / 100.0 : 0.0,
        leftGradient: creatorGradient ? Number(creatorGradient.value) / 100.0 : 0.0,
        blurRadius: creatorBlur ? Number(creatorBlur.value) : 0.0,
        vignette: creatorVignette ? Number(creatorVignette.value) / 100.0 : 0.0,
        layoutOptions: readCreatorLayoutOptions(),
      };
      if (creatorImageDataUrl) payload.imageBase64 = creatorImageDataUrl;

      const res = await fetch('/api/main_menu/edit', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!data || !data.success) {
        if (data && data.needGameDir && !isRetry && mmNeedGameDirModal) {
          creatorBusy = false;
          if (btnCreatorSaveEdit) {
            btnCreatorSaveEdit.disabled = false;
            btnCreatorSaveEdit.innerHTML = origHtml;
          }
          const pickedGame = await promptGameDirForTemplate();
          if (pickedGame) {
            return await submitEdit(true);
          }
          return;
        }
        if (typeof window.showToast === 'function') window.showToast(localizeMmError(data && data.error), 'error');
        return;
      }

      closeModalEl(creatorModal);
      mmPreviewBust += 1;
      if (typeof window.showToast === 'function') {
        window.showToast(tt('main_menu.edited_saved_toast', { name: data.name }, `Изменения сохранены: ${data.name}`), 'success');
      }
      if (typeof window.loadDirectoryTree === 'function') {
        window.loadDirectoryTree(true, true);
      }
      await fetchStatus({ force: true, silent: true });
    } catch (e) {
      if (typeof window.showToast === 'function') window.showToast(String(e), 'error');
    } finally {
      creatorBusy = false;
      if (btnCreatorSaveEdit) {
        btnCreatorSaveEdit.disabled = false;
        btnCreatorSaveEdit.innerHTML = origHtml;
      }
    }
  }

  async function submitCreator(installNow, isRetry = false) {
    if (creatorBusy) return;
    if (!creatorImage || (!creatorImageDataUrl && !creatorMediaRelPath)) {
      if (typeof window.showToast === 'function') {
        window.showToast(tt('loading_screens.creator_need_image', {}, 'Сначала выберите или перетащите картинку.'), 'warning');
      }
      return;
    }
    if (!mmState.libraryDir) {
      const picked = await promptLibraryFolderWithWarning();
      if (!picked || !mmState.libraryDir) return;
    }

    creatorBusy = true;
    const activeBtn = installNow ? btnCreatorSaveInstall : btnCreatorSaveLib;
    const origHtml = activeBtn ? activeBtn.innerHTML : '';
    if (activeBtn) {
      activeBtn.disabled = true;
      activeBtn.textContent = tt('loading_screens.creating_status', {}, 'Сборка .package...');
    }

    try {
      const payload = {
        name: (creatorNameInput ? creatorNameInput.value.trim() : '') || 'Custom_MainMenu',
        resolution: creatorRes ? creatorRes.value : '1920x1080',
        fitMode: creatorFitSelect ? creatorFitSelect.value : 'cover',
        zoom: creatorZoom ? Number(creatorZoom.value) / 100.0 : 1.0,
        offsetX: creatorOffsetX,
        offsetY: creatorOffsetY,
        darken: creatorDarken ? Number(creatorDarken.value) / 100.0 : 0.0,
        leftGradient: creatorGradient ? Number(creatorGradient.value) / 100.0 : 0.25,
        blurRadius: creatorBlur ? Number(creatorBlur.value) : 0.0,
        vignette: creatorVignette ? Number(creatorVignette.value) / 100.0 : 0.0,
        layoutOptions: readCreatorLayoutOptions(),
        installNow: !!installNow,
      };
      if (creatorMediaRelPath) payload.mediaRelPath = creatorMediaRelPath;
      else payload.imageBase64 = creatorImageDataUrl;

      const res = await fetch('/api/main_menu/create', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!data || !data.success) {
        if (data && data.needGameDir && !isRetry && mmNeedGameDirModal) {
          creatorBusy = false;
          if (activeBtn) {
            activeBtn.disabled = false;
            activeBtn.innerHTML = origHtml;
          }
          const pickedGame = await promptGameDirForTemplate();
          if (pickedGame) {
            return await submitCreator(installNow, true);
          }
          return;
        }
        if (typeof window.showToast === 'function') window.showToast(localizeMmError(data && data.error), 'error');
        return;
      }

      closeModalEl(creatorModal);
      if (typeof window.showToast === 'function') {
        const msgKey = data.installed ? 'main_menu.created_installed_toast' : 'main_menu.created_saved_toast';
        window.showToast(tt(msgKey, { name: data.name }, `Готово: ${data.name}`), 'success');
      }
      if (!modal.classList.contains('active')) {
        openModalEl(modal);
      }
      if (data.installed && typeof window.loadDirectoryTree === 'function') {
        window.loadDirectoryTree(true, true);
      }
      await fetchStatus({ force: true, silent: mmHasLoaded });
    } catch (e) {
      if (typeof window.showToast === 'function') window.showToast(String(e), 'error');
    } finally {
      creatorBusy = false;
      if (activeBtn) {
        activeBtn.disabled = false;
        activeBtn.innerHTML = origHtml;
      }
    }
  }

  function bindEvents() {
    if (btnClose) btnClose.addEventListener('click', () => closeModalEl(modal));
    if (btnRefresh) btnRefresh.addEventListener('click', () => fetchStatus({ force: true }));
    if (btnSelectFolder) btnSelectFolder.addEventListener('click', selectLibraryFolder);
    if (btnOpenFolder) btnOpenFolder.addEventListener('click', () => revealItem(mmState.libraryDir));
    if (btnRandom) btnRandom.addEventListener('click', activateRandom);
    if (btnOpenCreator) btnOpenCreator.addEventListener('click', () => openCreator(null));

    if (chkAutoRotate) {
      chkAutoRotate.addEventListener('change', async () => {
        await fetch('/api/main_menu/settings', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ autoRotate: chkAutoRotate.checked }),
        });
        await fetchStatus({ silent: true });
      });
    }
    if (chkAutoFavOnly) {
      chkAutoFavOnly.addEventListener('change', async () => {
        await fetch('/api/main_menu/settings', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ autoRotateFavOnly: chkAutoFavOnly.checked }),
        });
        await fetchStatus({ silent: true });
      });
    }

    filterPills.forEach(pill => {
      pill.addEventListener('click', () => {
        filterPills.forEach(p => p.classList.remove('active'));
        pill.classList.add('active');
        activeFilter = pill.dataset.mmFilter || 'all';
        renderAll();
      });
    });
    if (searchInput) {
      searchInput.addEventListener('input', () => {
        searchQuery = (searchInput.value || '').trim();
        renderAll();
      });
    }

    if (btnClosePrev) btnClosePrev.addEventListener('click', () => closeModalEl(prevModal));
    if (btnPrevMaximize) {
      btnPrevMaximize.addEventListener('click', () => {
        mmPrevMaximized = !mmPrevMaximized;
        localStorage.setItem('zs_sims4_mm_prev_maximized', mmPrevMaximized ? '1' : '0');
        applyPrevMaximizedState();
        requestAnimationFrame(syncPreviewOverlayBounds);
      });
    }
    window.addEventListener('resize', () => {
      if (prevModal && prevModal.classList.contains('active')) {
        syncPreviewOverlayBounds();
      }
      if (creatorModal && creatorModal.classList.contains('active')) {
        syncHudCanvasScale(creatorSimOverlay);
      }
    });
    if (typeof ResizeObserver === 'function') {
      const hudObserver = new ResizeObserver((entries) => {
        entries.forEach(entry => {
          if (entry && entry.target) syncHudCanvasScale(entry.target);
        });
      });
      if (creatorSimOverlay) hudObserver.observe(creatorSimOverlay);
      if (mmSimOverlay) hudObserver.observe(mmSimOverlay);
    }
    if (btnToggleMockOverlay) {
      btnToggleMockOverlay.addEventListener('click', () => {
        mockOverlayVisible = !mockOverlayVisible;
        if (mmSimOverlay) mmSimOverlay.style.display = mockOverlayVisible ? 'block' : 'none';
        if (mockOverlayVisible) requestAnimationFrame(syncPreviewOverlayBounds);
        syncToggleMockBtn();
      });
    }
    if (btnPrevActivate) btnPrevActivate.addEventListener('click', () => activateItem(previewItem));
    if (btnPrevDeactivate) btnPrevDeactivate.addEventListener('click', () => deactivateItem(previewItem && previewItem.path));
    if (btnPrevFav) btnPrevFav.addEventListener('click', () => previewItem && toggleFavorite(previewItem.name));
    if (btnPrevRebuild) btnPrevRebuild.addEventListener('click', () => rebuildItem(previewItem));
    if (btnPrevExportPng) btnPrevExportPng.addEventListener('click', () => previewItem && saveItemPngAs(previewItem));
    if (btnPrevRename) btnPrevRename.addEventListener('click', () => renameItem(previewItem));
    if (btnPrevReveal) btnPrevReveal.addEventListener('click', () => previewItem && revealItem(previewItem.path));
    if (btnPrevDelete) btnPrevDelete.addEventListener('click', () => deleteItem(previewItem));

    if (btnMmRenameClose) btnMmRenameClose.addEventListener('click', () => closeModalEl(mmRenameModal));
    if (btnMmRenameCancel) btnMmRenameCancel.addEventListener('click', () => closeModalEl(mmRenameModal));
    if (btnMmRenameSave) btnMmRenameSave.addEventListener('click', executeRename);
    if (mmRenameInput) {
      mmRenameInput.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
          e.preventDefault();
          executeRename();
        }
      });
    }

    if (btnMmDeleteClose) btnMmDeleteClose.addEventListener('click', () => closeModalEl(mmDeleteModal));
    if (btnMmDeleteCancel) btnMmDeleteCancel.addEventListener('click', () => closeModalEl(mmDeleteModal));
    if (btnMmDeleteConfirm) btnMmDeleteConfirm.addEventListener('click', executeDelete);

    if (btnMmNeedFolderClose) btnMmNeedFolderClose.addEventListener('click', () => closeNeedFolderModal(false));
    if (btnMmNeedFolderCancel) btnMmNeedFolderCancel.addEventListener('click', () => closeNeedFolderModal(false));
    if (btnMmNeedFolderChoose) {
      btnMmNeedFolderChoose.addEventListener('click', async () => {
        btnMmNeedFolderChoose.disabled = true;
        try {
          if (mmNeedFolderErr) {
            mmNeedFolderErr.style.display = 'none';
            mmNeedFolderErr.textContent = '';
          }
          const r = await selectLibraryFolder({ suppressToast: true });
          if (r && r.ok && mmState.libraryDir) {
            closeNeedFolderModal(true);
          } else if (r && r.error && mmNeedFolderErr) {
            mmNeedFolderErr.textContent = r.error;
            mmNeedFolderErr.style.display = '';
          }
        } finally {
          btnMmNeedFolderChoose.disabled = false;
        }
      });
    }

    if (btnMmNeedGameDirClose) btnMmNeedGameDirClose.addEventListener('click', () => closeNeedGameDirModal(false));
    if (btnMmNeedGameDirCancel) btnMmNeedGameDirCancel.addEventListener('click', () => closeNeedGameDirModal(false));
    if (btnMmNeedGameDirChoose) {
      btnMmNeedGameDirChoose.addEventListener('click', async () => {
        btnMmNeedGameDirChoose.disabled = true;
        try {
          if (mmNeedGameDirErr) {
            mmNeedGameDirErr.style.display = 'none';
            mmNeedGameDirErr.textContent = '';
          }
          const selRes = await fetch('/api/select_folder?kind=game');
          const selData = await selRes.json();
          if (!selData || selData.canceled || !selData.path) return;
          const setRes = await fetch('/api/settings', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ gameDir: selData.path }),
          });
          const setData = await setRes.json();
          if (!setData || !setData.success) {
            if (mmNeedGameDirErr) {
              mmNeedGameDirErr.textContent = localizeMmError(setData && setData.error);
              mmNeedGameDirErr.style.display = '';
            }
            return;
          }
          const settingsGameInput = document.getElementById('settingsGameDir');
          if (settingsGameInput && setData.gameDir) {
            settingsGameInput.value = setData.gameDir;
          }
          closeNeedGameDirModal(true);
        } catch (e) {
          if (mmNeedGameDirErr) {
            mmNeedGameDirErr.textContent = String(e);
            mmNeedGameDirErr.style.display = '';
          }
        } finally {
          btnMmNeedGameDirChoose.disabled = false;
        }
      });
    }

    document.addEventListener('click', (e) => {
      if (mmCtxMenu && mmCtxMenu.style.display !== 'none' && !mmCtxMenu.contains(e.target)) {
        hideContextMenu();
      }
    });
    if (mmModalBody) {
      mmModalBody.addEventListener('scroll', hideContextMenu, { passive: true });
    }

    // Creator bindings
    if (btnCloseCreator) btnCloseCreator.addEventListener('click', () => closeModalEl(creatorModal));
    if (creatorEmpty && creatorFileInput) creatorEmpty.addEventListener('click', () => creatorFileInput.click());
    if (btnCreatorChooseFile && creatorFileInput) btnCreatorChooseFile.addEventListener('click', () => creatorFileInput.click());
    if (creatorFileInput) {
      creatorFileInput.addEventListener('change', () => {
        if (creatorFileInput.files && creatorFileInput.files[0]) {
          loadCreatorFile(creatorFileInput.files[0]);
          creatorFileInput.value = '';
        }
      });
    }
    if (creatorDropZone) {
      creatorDropZone.addEventListener('dragover', (e) => {
        e.preventDefault();
        creatorDropZone.classList.add('is-dragover');
      });
      creatorDropZone.addEventListener('dragleave', () => creatorDropZone.classList.remove('is-dragover'));
      creatorDropZone.addEventListener('drop', (e) => {
        e.preventDefault();
        creatorDropZone.classList.remove('is-dragover');
        if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0]) {
          loadCreatorFile(e.dataTransfer.files[0]);
        }
      });
      creatorDropZone.addEventListener('mousedown', (e) => {
        if (e.button !== 0 || (e.target && e.target.closest('.ls-creator-empty'))) return;
        const blockEl = (activeCreatorTab === 'layout' && e.target && e.target.closest) ? e.target.closest('[data-mm-block]') : null;
        if (blockEl) {
          const bk = blockEl.dataset.mmBlock;
          if (bk && creatorLayoutState[bk]) {
            e.preventDefault();
            e.stopPropagation();
            activeLayoutBlock = bk;
            syncLayoutBlockUI();
            const hudEl = creatorSimOverlay ? creatorSimOverlay.querySelector('.mm-hud-canvas') : null;
            const rect = (hudEl || creatorDropZone).getBoundingClientRect();
            blockDragging = {
              block: bk,
              startX: e.clientX,
              startY: e.clientY,
              origX: creatorLayoutState[bk].x,
              origY: creatorLayoutState[bk].y,
              w: Math.max(120, rect.width || 640),
              h: Math.max(80, rect.height || 360),
            };
            if (creatorSimOverlay) creatorSimOverlay.classList.add('is-dragging-block');
            applyMockOverlayOptions(creatorSimOverlay, readCreatorLayoutOptions());
            return;
          }
        }
        if (!creatorImage) return;
        creatorDragging = true;
        creatorDragStartX = e.clientX;
        creatorDragStartY = e.clientY;
        creatorDragOrigX = creatorOffsetX;
        creatorDragOrigY = creatorOffsetY;
      });
      window.addEventListener('mousemove', (e) => {
        if (blockDragging) {
          const bk = blockDragging.block;
          const lim = BLOCK_LIMITS[bk] || BLOCK_LIMITS.nav;
          const nx = Math.max(lim.xMin / 100, Math.min(lim.xMax / 100, blockDragging.origX + (e.clientX - blockDragging.startX) / blockDragging.w));
          const ny = Math.max(lim.yMin / 100, Math.min(lim.yMax / 100, blockDragging.origY + (e.clientY - blockDragging.startY) / blockDragging.h));
          creatorLayoutState[bk].x = Math.round(nx * 100) / 100;
          creatorLayoutState[bk].y = Math.round(ny * 100) / 100;
          syncLayoutBlockUI();
          applyMockOverlayOptions(creatorSimOverlay, readCreatorLayoutOptions());
          return;
        }
        if (!creatorDragging) return;
        creatorBgDirty = true;
        const dx = (e.clientX - creatorDragStartX) / 220.0;
        const dy = (e.clientY - creatorDragStartY) / 140.0;
        creatorOffsetX = Math.max(-1, Math.min(1, creatorDragOrigX + dx));
        creatorOffsetY = Math.max(-1, Math.min(1, creatorDragOrigY + dy));
        renderCreatorCanvas();
      });
      window.addEventListener('mouseup', () => {
        creatorDragging = false;
        if (blockDragging) {
          blockDragging = null;
          if (creatorSimOverlay) creatorSimOverlay.classList.remove('is-dragging-block');
        }
      });
      creatorDropZone.addEventListener('wheel', (e) => {
        if (!creatorImage || !creatorZoom) return;
        e.preventDefault();
        creatorBgDirty = true;
        const delta = e.deltaY < 0 ? 5 : -5;
        const nextVal = Math.max(100, Math.min(250, Number(creatorZoom.value) + delta));
        creatorZoom.value = String(nextVal);
        if (creatorZoomVal) creatorZoomVal.textContent = `${nextVal}%`;
        renderCreatorCanvas();
      }, { passive: false });
    }
    if (btnCreatorCenter) {
      btnCreatorCenter.addEventListener('click', () => {
        creatorBgDirty = true;
        creatorOffsetX = 0;
        creatorOffsetY = 0;
        renderCreatorCanvas();
      });
    }
    if (chkCreatorSimOverlay) {
      chkCreatorSimOverlay.addEventListener('change', () => {
        if (creatorSimOverlay) creatorSimOverlay.style.display = chkCreatorSimOverlay.checked ? 'block' : 'none';
      });
    }

    if (creatorFitSelect) {
      creatorFitSelect.addEventListener('change', () => {
        creatorBgDirty = true;
        renderCreatorCanvas();
      });
    }
    if (creatorRes) {
      creatorRes.addEventListener('change', () => {
        creatorBgDirty = true;
        try { localStorage.setItem('zs_sims4_mm_creator_res', creatorRes.value); } catch (e) { }
        updateCreatorStageAspect();
        renderCreatorCanvas();
      });
    }
    const bindSlider = (el, valEl, suffix) => {
      if (!el) return;
      el.addEventListener('input', () => {
        creatorBgDirty = true;
        if (valEl) valEl.textContent = `${el.value}${suffix}`;
        renderCreatorCanvas();
      });
    };
    bindSlider(creatorZoom, creatorZoomVal, '%');
    bindSlider(creatorDarken, creatorDarkenVal, '%');
    bindSlider(creatorGradient, creatorGradientVal, '%');
    bindSlider(creatorBlur, creatorBlurVal, ' px');
    bindSlider(creatorVignette, creatorVignetteVal, '%');

    layoutPresetBtns.forEach(btn => {
      btn.addEventListener('click', () => {
        applyCreatorLayoutPreset(btn.dataset.mmPreset || 'clean');
      });
    });
    [optHideNews, optHidePopups, optHidePromo, optHideHero, optHideTabs, optHideProfile, optHideVersion, optHideLogo, optHideBtnEffects, optApplyToStore].forEach(chk => {
      if (!chk) return;
      chk.addEventListener('change', () => {
        syncCreatorPresetHighlight();
        applyMockOverlayOptions(creatorSimOverlay, readCreatorLayoutOptions());
      });
    });

    // Вкладки конструктора
    creatorTabBtns.forEach(btn => {
      btn.addEventListener('click', () => syncCreatorTabUI(btn.dataset.mmTab || 'bg'));
    });

    // Выбор и настройка 5 блоков HUD
    layoutBlockPills.forEach(pill => {
      pill.addEventListener('click', () => {
        activeLayoutBlock = pill.dataset.mmBlockBtn || 'nav';
        syncLayoutBlockUI();
        applyMockOverlayOptions(creatorSimOverlay, readCreatorLayoutOptions());
      });
    });
    if (layoutOffX) {
      layoutOffX.addEventListener('input', () => {
        creatorLayoutState[activeLayoutBlock].x = Number(layoutOffX.value) / 100.0;
        if (layoutOffXVal) layoutOffXVal.textContent = `${layoutOffX.value}%`;
        applyMockOverlayOptions(creatorSimOverlay, readCreatorLayoutOptions());
      });
    }
    if (layoutOffY) {
      layoutOffY.addEventListener('input', () => {
        creatorLayoutState[activeLayoutBlock].y = Number(layoutOffY.value) / 100.0;
        if (layoutOffYVal) layoutOffYVal.textContent = `${layoutOffY.value}%`;
        applyMockOverlayOptions(creatorSimOverlay, readCreatorLayoutOptions());
      });
    }
    if (layoutScale) {
      layoutScale.addEventListener('input', () => {
        creatorLayoutState[activeLayoutBlock].scale = Number(layoutScale.value) / 100.0;
        if (layoutScaleVal) layoutScaleVal.textContent = `${layoutScale.value}%`;
        if (activeLayoutBlock === 'nav') {
          if (styleBtnSize) styleBtnSize.value = layoutScale.value;
          if (styleBtnSizeVal) styleBtnSizeVal.textContent = `${layoutScale.value}%`;
        }
        applyMockOverlayOptions(creatorSimOverlay, readCreatorLayoutOptions());
      });
    }
    if (btnResetBlock) {
      btnResetBlock.addEventListener('click', () => {
        creatorLayoutState[activeLayoutBlock] = { x: 0, y: 0, scale: 1.0 };
        syncLayoutBlockUI();
        applyMockOverlayOptions(creatorSimOverlay, readCreatorLayoutOptions());
      });
    }
    if (btnResetLayout) {
      btnResetLayout.addEventListener('click', () => {
        creatorLayoutState = createDefaultLayoutState();
        syncLayoutBlockUI();
        applyMockOverlayOptions(creatorSimOverlay, readCreatorLayoutOptions());
      });
    }

    // Стиль кнопок и текста
    stylePresetBtns.forEach(btn => {
      btn.addEventListener('click', () => applyStylePreset(btn.dataset.mmStylePreset || 'default'));
    });
    const clearStylePresetActive = () => stylePresetBtns.forEach(b => b.classList.remove('active'));
    if (styleBtnDesign) {
      styleBtnDesign.addEventListener('change', () => {
        creatorStyleState.button_style = styleBtnDesign.value || 'default';
        clearStylePresetActive();
        applyMockOverlayOptions(creatorSimOverlay, readCreatorLayoutOptions());
      });
    }
    if (styleBtnSize) {
      styleBtnSize.addEventListener('input', () => {
        creatorLayoutState.nav.scale = Number(styleBtnSize.value) / 100.0;
        if (styleBtnSizeVal) styleBtnSizeVal.textContent = `${styleBtnSize.value}%`;
        if (activeLayoutBlock === 'nav') syncLayoutBlockUI();
        applyMockOverlayOptions(creatorSimOverlay, readCreatorLayoutOptions());
      });
    }
    if (styleTextSize) {
      styleTextSize.addEventListener('input', () => {
        creatorStyleState.text_scale = Number(styleTextSize.value) / 100.0;
        if (styleTextSizeVal) styleTextSizeVal.textContent = `${styleTextSize.value}%`;
        clearStylePresetActive();
        applyMockOverlayOptions(creatorSimOverlay, readCreatorLayoutOptions());
      });
    }
    if (styleBtnOpacity) {
      styleBtnOpacity.addEventListener('input', () => {
        creatorStyleState.btn_opacity = Number(styleBtnOpacity.value) / 100.0;
        if (styleBtnOpacityVal) styleBtnOpacityVal.textContent = `${styleBtnOpacity.value}%`;
        clearStylePresetActive();
        applyMockOverlayOptions(creatorSimOverlay, readCreatorLayoutOptions());
      });
    }
    if (styleBorderWidth) {
      styleBorderWidth.addEventListener('input', () => {
        creatorStyleState.btn_border_width = Number(styleBorderWidth.value);
        if (styleBorderWidthVal) styleBorderWidthVal.textContent = `${Number(styleBorderWidth.value).toFixed(1)} px`;
        clearStylePresetActive();
        applyMockOverlayOptions(creatorSimOverlay, readCreatorLayoutOptions());
      });
    }
    colorInputs.forEach(inp => {
      inp.addEventListener('input', () => {
        const k = inp.dataset.mmColor;
        creatorStyleState[k] = String(inp.value || '').toLowerCase();
        clearStylePresetActive();
        syncStyleControlsUI();
        applyMockOverlayOptions(creatorSimOverlay, readCreatorLayoutOptions());
      });
    });
    colorResetBtns.forEach(btn => {
      btn.addEventListener('click', () => {
        const k = btn.dataset.mmColorReset;
        creatorStyleState[k] = '';
        clearStylePresetActive();
        syncStyleControlsUI();
        applyMockOverlayOptions(creatorSimOverlay, readCreatorLayoutOptions());
      });
    });

    if (btnCreatorSaveLib) btnCreatorSaveLib.addEventListener('click', () => submitCreator(false));
    if (btnCreatorSaveInstall) btnCreatorSaveInstall.addEventListener('click', () => submitCreator(true));
    if (btnCreatorSaveEdit) btnCreatorSaveEdit.addEventListener('click', () => submitEdit(false));

    document.addEventListener('keydown', (e) => {
      if (e.key !== 'Escape') return;
      if (mmNeedGameDirModal && mmNeedGameDirModal.classList.contains('active')) {
        closeNeedGameDirModal(false);
      } else if (mmNeedFolderModal && mmNeedFolderModal.classList.contains('active')) {
        closeNeedFolderModal(false);
      } else if (mmDeleteModal && mmDeleteModal.classList.contains('active')) {
        closeModalEl(mmDeleteModal);
      } else if (mmRenameModal && mmRenameModal.classList.contains('active')) {
        closeModalEl(mmRenameModal);
      } else if (creatorModal && creatorModal.classList.contains('active')) {
        closeModalEl(creatorModal);
      } else if (prevModal && prevModal.classList.contains('active')) {
        closeModalEl(prevModal);
      } else if (modal && modal.classList.contains('active')) {
        closeModalEl(modal);
      }
    });
  }

  function ensureInit() {
    if (initialized) return true;
    if (!queryElements()) return false;
    bindEvents();
    initialized = true;
    return true;
  }

  window.openMainMenuModal = function () {
    if (!ensureInit()) return;
    openModalEl(modal);
    const curLang = window.i18n ? window.i18n.getCurrentLanguage() : 'ru';
    if (mmHasLoaded && curLang !== mmRenderedLang) {
      renderAll();
    }
    fetchStatus({ silent: mmHasLoaded });
  };

  window.openMainMenuCreatorForMedia = async function (mediaItem) {
    if (!ensureInit()) return;
    openCreator(mediaItem);
    if (!mmState.libraryDir) {
      await fetchStatus({ silent: true });
    }
  };

  window.refreshMainMenuModal = function () {
    if (!initialized || !modal || !modal.classList.contains('active')) return;
    fetchStatus({ force: true, silent: true });
  };
})();

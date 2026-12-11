/**
 * public/game_config.js — Модуль управления игровыми конфигурациями The Sims 4:
 * Default.ini (PlumbBob), Camera.ini, VideoCamera.ini.
 * 
 * Поддерживает:
 * - Автоматический .backup перед заменой
 * - Быстрые пресеты в один клик
 * - Визуальное интерактивное превью кристалла PlumbBob
 * - Полный редактор исходного кода INI
 * - Определение сброса файлов при обновлении игры
 * - Применение всех конфигов в один клик
 */

(function () {
  'use strict';

  // Состояние
  let currentTab = 'plumbob'; // 'plumbob' | 'camera' | 'videocamera'
  let editorMode = 'visual'; // 'visual' | 'raw'
  let allConfigsStatus = null;
  let activeDetails = null;
  let isSavingOrApplying = false;

  // DOM элементы
  let modalEl = null;
  let tabBtnPlumbob = null;
  let tabBtnCamera = null;
  let tabBtnVideoCamera = null;
  let statusBanner = null;
  let statusBadge = null;
  let statusText = null;
  let pathText = null;
  let backupPathText = null;
  let btnApplyCurrent = null;
  let btnApplyAll = null;
  let btnRestoreBackup = null;
  let btnSaveCustom = null;
  let btnOpenFolder = null;
  let btnToggleRawEditor = null;
  let visualEditorWrap = null;
  let rawEditorWrap = null;
  let rawIniTextarea = null;

  // Вспомогательный перевод
  function tr(key, def) {
    if (window.t && typeof window.t === 'function') {
      const res = window.t(key);
      if (res && res !== key) return res;
    }
    return def || key;
  }

  function showToast(msg, isSuccess = true) {
    if (typeof window.showGlobalNotification === 'function') {
      window.showGlobalNotification(msg, isSuccess ? 'success' : 'error');
    } else {
      console.log(`[GameConfig] ${msg}`);
    }
  }

  // --- Преобразование цветов для PlumbBob ---
  // Sims 4 формат: '0.43, 0.78, 0.12, 1.00' (r, g, b, a в диапазоне 0.0 - 1.0)
  function parseColorString(str) {
    if (!str) return { r: 110, g: 200, b: 30, a: 1.0, hex: '#6ec81e' };
    const parts = str.split(',').map(s => parseFloat(s.trim()));
    const r = Math.min(255, Math.max(0, Math.round((parts[0] || 0) * 255)));
    const g = Math.min(255, Math.max(0, Math.round((parts[1] || 0) * 255)));
    const b = Math.min(255, Math.max(0, Math.round((parts[2] || 0) * 255)));
    const a = parts.length > 3 && !isNaN(parts[3]) ? Math.min(1, Math.max(0, parts[3])) : 1.0;
    const hex = '#' + [r, g, b].map(x => x.toString(16).padStart(2, '0')).join('');
    return { r, g, b, a, hex };
  }

  function formatColorString(hex, alpha) {
    const r = parseInt(hex.slice(1, 3), 16) / 255;
    const g = parseInt(hex.slice(3, 5), 16) / 255;
    const b = parseInt(hex.slice(5, 7), 16) / 255;
    const a = Math.min(1, Math.max(0, parseFloat(alpha) || 0));
    return `${r.toFixed(2)}, ${g.toFixed(2)}, ${b.toFixed(2)}, ${a.toFixed(2)}`;
  }

  // --- Пресеты настроек ---
  const PRESETS = {
    plumbob: {
      invisible: {
        titleKey: 'game_config.preset_plumbob_invisible',
        title: 'Скрыть пламбоб (Полная невидимость)',
        descKey: 'game_config.preset_plumbob_invisible_desc',
        desc: 'Кристалл над головой симов полностью скрыт (Alpha = 0). Идеально для фото и видео.',
        colors: {
          playeractivecolor: '0.00, 0.00, 0.00, 0.00',
          motivestatered: '0.00, 0.00, 0.00, 0.00',
          motivestateorange: '0.00, 0.00, 0.00, 0.00',
          motivestateyellow: '0.00, 0.00, 0.00, 0.00',
          socialgroup: '0.00, 0.00, 0.00, 0.00',
          club: '0.00, 0.00, 0.00, 0.00',
          npcclub: '0.00, 0.00, 0.00, 0.00',
          ensemble: '0.00, 0.00, 0.00, 0.00'
        }
      },
      translucent: {
        titleKey: 'game_config.preset_plumbob_translucent',
        title: 'Полупрозрачный (25%)',
        descKey: 'game_config.preset_plumbob_translucent_desc',
        desc: 'Неброский кристалл с мягкой прозрачностью, не отвлекающий от игры.',
        colors: {
          playeractivecolor: '0.43, 0.78, 0.12, 0.25',
          motivestatered: '1.00, 0.00, 0.00, 0.25',
          motivestateorange: '1.00, 0.50, 0.00, 0.25',
          motivestateyellow: '1.00, 1.00, 0.00, 0.25',
          socialgroup: '1.00, 1.00, 1.00, 0.20',
          club: '1.00, 1.00, 1.00, 0.25',
          npcclub: '1.00, 1.00, 1.00, 0.15',
          ensemble: '1.00, 1.00, 1.00, 0.25'
        }
      },
      pastel: {
        titleKey: 'game_config.preset_plumbob_pastel',
        title: 'Пастельный розовый',
        descKey: 'game_config.preset_plumbob_pastel_desc',
        desc: 'Эстетичный мягкий сиренево-розовый цвет для атмосферной игры.',
        colors: {
          playeractivecolor: '0.90, 0.55, 0.85, 0.85',
          motivestatered: '0.95, 0.40, 0.50, 0.85',
          motivestateorange: '0.95, 0.70, 0.50, 0.85',
          motivestateyellow: '0.95, 0.90, 0.55, 0.85',
          socialgroup: '1.00, 0.90, 0.95, 0.50',
          club: '0.90, 0.60, 0.95, 0.90',
          npcclub: '0.90, 0.60, 0.95, 0.45',
          ensemble: '1.00, 0.80, 0.90, 0.90'
        }
      },
      cyan_neon: {
        titleKey: 'game_config.preset_plumbob_cyan',
        title: 'Неоновый бирюзовый',
        descKey: 'game_config.preset_plumbob_cyan_desc',
        desc: 'Яркий неоновый циан для футуристичного и стильного вида.',
        colors: {
          playeractivecolor: '0.00, 0.85, 0.95, 0.95',
          motivestatered: '1.00, 0.15, 0.40, 0.95',
          motivestateorange: '1.00, 0.55, 0.10, 0.95',
          motivestateyellow: '0.20, 1.00, 0.80, 0.95',
          socialgroup: '0.70, 0.95, 1.00, 0.60',
          club: '0.10, 0.70, 1.00, 0.95',
          npcclub: '0.10, 0.70, 1.00, 0.50',
          ensemble: '0.00, 0.90, 1.00, 0.95'
        }
      },
      default_ea: {
        titleKey: 'game_config.preset_default_ea',
        title: 'Оригинал EA (Дефолт)',
        descKey: 'game_config.preset_plumbob_default_ea_desc',
        desc: 'Классический зелёный пламбоб со стандартными цветами потребностей The Sims 4.',
        colors: {
          playeractivecolor: '0.43, 0.78, 0.12, 1.00',
          motivestatered: '1.00, 0.00, 0.00, 1.00',
          motivestateorange: '1.00, 0.50, 0.00, 1.00',
          motivestateyellow: '1.00, 1.00, 0.00, 1.00',
          socialgroup: '1.00, 1.00, 1.00, 0.50',
          club: '1.00, 1.00, 1.00, 1.00',
          npcclub: '1.00, 1.00, 1.00, 0.50',
          ensemble: '1.00, 1.00, 1.00, 1.00'
        }
      }
    },
    camera: {
      fast_free: {
        titleKey: 'game_config.preset_cam_fast',
        title: 'Быстрая свободная камера',
        descKey: 'game_config.preset_cam_fast_desc',
        desc: 'Ускоренное перемещение, вращение и зум. Идеально для больших участков и династий.',
        params: {
          MouseMoveSpeed: 0.025,
          MousePitchSpeed: 0.0012,
          MouseYawSpeed: 0.0018,
          MouseZoomInSpeed: 2.8,
          MouseZoomOutSpeed: 2.8,
          KeyboardMoveSpeed: 4.5,
          KeyboardPitchSpeed: 2.0,
          KeyboardYawSpeed: 3.5,
          KeyboardZoomInSpeed: 50,
          KeyboardZoomOutSpeed: 50,
          TranslationVelocityScale: 30
        }
      },
      cinematic_smooth: {
        titleKey: 'game_config.preset_cam_smooth',
        title: 'Плавная кинематографичная',
        descKey: 'game_config.preset_cam_smooth_desc',
        desc: 'Мягкое затухание, замедленные аккуратные повороты и плавный кинематографичный ход.',
        params: {
          MouseMoveSpeed: 0.008,
          MousePitchSpeed: 0.0003,
          MouseYawSpeed: 0.0005,
          MouseZoomInSpeed: 1.2,
          MouseZoomOutSpeed: 1.2,
          KeyboardMoveSpeed: 1.2,
          KeyboardPitchSpeed: 0.7,
          KeyboardYawSpeed: 1.2,
          TranslationDecay: 0.004,
          RotationDecay: 0.004,
          ZoomDecay: 0.015
        }
      },
      default_ea: {
        titleKey: 'game_config.preset_default_ea',
        title: 'Оригинал EA (Дефолт)',
        descKey: 'game_config.preset_cam_default_ea_desc',
        desc: 'Стандартные игровые настройки чувствительности и скорости камеры The Sims 4.',
        params: {
          MouseMoveSpeed: 0.01,
          MousePitchSpeed: 0.0005,
          MouseYawSpeed: 0.0008,
          MouseZoomInSpeed: 1.5,
          MouseZoomOutSpeed: 1.5,
          KeyboardMoveSpeed: 2,
          KeyboardPitchSpeed: 1,
          KeyboardYawSpeed: 2,
          KeyboardZoomInSpeed: 30,
          KeyboardZoomOutSpeed: 30,
          TranslationDecay: 0.0005,
          RotationDecay: 0.0005,
          ZoomDecay: 0.005,
          TranslationVelocityScale: 18
        }
      }
    },
    videocamera: {
      floor_level: {
        titleKey: 'game_config.preset_vcam_floor',
        title: 'Съемка до пола (MinHeight = 0.01)',
        descKey: 'game_config.preset_vcam_floor_desc',
        desc: 'Снимает ограничение минимальной высоты камеры! Позволяет опускать камеру до уровня пола или земли.',
        params: {
          MinPosHeight: 0.01,
          Move: 1.2,
          MaxMoveSpeed: 220.0,
          MoveVertical: 1.2,
          Zoom: 75.0,
          FastModifier: 6.0
        }
      },
      drone_cinematic: {
        titleKey: 'game_config.preset_vcam_drone',
        title: 'Кинематографичный дрон',
        descKey: 'game_config.preset_vcam_drone_desc',
        desc: 'Мягкий и инерционный полет камеры без резких рывков для съемки клипов, роликов и интерьеров.',
        params: {
          MinPosHeight: 0.01,
          Move: 0.7,
          MaxMoveSpeed: 120.0,
          MoveVertical: 0.8,
          Zoom: 50.0,
          Pitch: 0.002,
          Yaw: 0.002,
          Roll: 0.8,
          FastModifier: 3.5
        }
      },
      default_ea: {
        titleKey: 'game_config.preset_default_ea',
        title: 'Оригинал EA (Дефолт)',
        descKey: 'game_config.preset_vcam_default_ea_desc',
        desc: 'Стандартные заводские настройки кинокамеры (Tab в игре) от разработчиков The Sims 4.',
        params: {
          MinPosHeight: 0.2,
          Move: 1.0,
          MaxMoveSpeed: 200.0,
          MoveVertical: 1.0,
          MaxVerticalMoveSpeed: 200.0,
          Zoom: 60.0,
          Pitch: 0.003,
          Yaw: 0.003,
          Roll: 0.6,
          FastModifier: 5.0
        }
      }
    }
  };

  // Инициализация при загрузке документа
  function init() {
    modalEl = document.getElementById('gameConfigModal');
    if (!modalEl) return;

    tabBtnPlumbob = document.getElementById('tabGameConfigPlumbob');
    tabBtnCamera = document.getElementById('tabGameConfigCamera');
    tabBtnVideoCamera = document.getElementById('tabGameConfigVideoCamera');

    statusBanner = document.getElementById('gameConfigStatusBanner');
    statusBadge = document.getElementById('gameConfigStatusBadge');
    statusText = document.getElementById('gameConfigStatusText');
    pathText = document.getElementById('gameConfigPathText');
    backupPathText = document.getElementById('gameConfigBackupPathText');

    btnApplyCurrent = document.getElementById('btnGameConfigApplyCurrent');
    btnApplyAll = document.getElementById('btnGameConfigApplyAll');
    btnRestoreBackup = document.getElementById('btnGameConfigRestoreBackup');
    btnSaveCustom = document.getElementById('btnGameConfigSaveCustom');
    btnOpenFolder = document.getElementById('btnGameConfigOpenFolder');
    btnToggleRawEditor = document.getElementById('btnToggleRawEditor');

    visualEditorWrap = document.getElementById('gameConfigVisualWrap');
    rawEditorWrap = document.getElementById('gameConfigRawWrap');
    rawIniTextarea = document.getElementById('gameConfigRawTextarea');

    // Кнопка закрытия
    const closeBtn = document.getElementById('btnCloseGameConfigModal');
    if (closeBtn) closeBtn.addEventListener('click', closeGameConfigModal);

    // Закрытие по клику вне модального окна
    modalEl.addEventListener('click', (e) => {
      if (e.target === modalEl) closeGameConfigModal();
    });

    // Закрытие по клавише Escape
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && modalEl && modalEl.style.display !== 'none') {
        closeGameConfigModal();
      }
    });

    // Обработчики вкладок
    if (tabBtnPlumbob) tabBtnPlumbob.addEventListener('click', () => switchTab('plumbob'));
    if (tabBtnCamera) tabBtnCamera.addEventListener('click', () => switchTab('camera'));
    if (tabBtnVideoCamera) tabBtnVideoCamera.addEventListener('click', () => switchTab('videocamera'));

    // Переключение Визуальный / Код
    if (btnToggleRawEditor) {
      btnToggleRawEditor.addEventListener('click', () => {
        editorMode = editorMode === 'visual' ? 'raw' : 'visual';
        updateEditorModeUI();
      });
    }

    // Действия
    if (btnApplyCurrent) btnApplyCurrent.addEventListener('click', applyCurrentConfig);
    if (btnApplyAll) btnApplyAll.addEventListener('click', applyAllConfigs);
    if (btnRestoreBackup) btnRestoreBackup.addEventListener('click', restoreCurrentBackup);
    if (btnSaveCustom) btnSaveCustom.addEventListener('click', saveCurrentCustom);
    if (btnOpenFolder) btnOpenFolder.addEventListener('click', openConfigFolder);

    // Обновление интерфейса при смене языка
    window.addEventListener('zs:language-changed', () => {
      if (modalEl && modalEl.style.display !== 'none' && currentTabKey) {
        renderTab(currentTabKey);
      }
    });

    // Меню в шапке (Header Dropdown Menu items)
    const miPlumbob = document.getElementById('menuItemConfigPlumbob');
    if (miPlumbob && !miPlumbob.getAttribute('onclick')) {
      miPlumbob.addEventListener('click', () => {
        if (typeof window.closeDropdownMenu === 'function') window.closeDropdownMenu();
        window.openGameConfigModal('plumbob');
      });
    }
    const miCamera = document.getElementById('menuItemConfigCamera');
    if (miCamera && !miCamera.getAttribute('onclick')) {
      miCamera.addEventListener('click', () => {
        if (typeof window.closeDropdownMenu === 'function') window.closeDropdownMenu();
        window.openGameConfigModal('camera');
      });
    }
    const miVideoCamera = document.getElementById('menuItemConfigVideoCamera');
    if (miVideoCamera && !miVideoCamera.getAttribute('onclick')) {
      miVideoCamera.addEventListener('click', () => {
        if (typeof window.closeDropdownMenu === 'function') window.closeDropdownMenu();
        window.openGameConfigModal('videocamera');
      });
    }
  }

  // --- Открытие / Закрытие окна ---
  function updateActiveTabButtons(tabKey) {
    [tabBtnPlumbob, tabBtnCamera, tabBtnVideoCamera].forEach(btn => {
      if (btn) btn.classList.remove('active');
    });

    if (tabKey === 'plumbob' && tabBtnPlumbob) tabBtnPlumbob.classList.add('active');
    if (tabKey === 'camera' && tabBtnCamera) tabBtnCamera.classList.add('active');
    if (tabKey === 'videocamera' && tabBtnVideoCamera) tabBtnVideoCamera.classList.add('active');
  }

  window.openGameConfigModal = function (targetTab) {
    if (!modalEl) init();
    if (!modalEl) return;

    if (targetTab && ['plumbob', 'camera', 'videocamera'].includes(targetTab)) {
      currentTab = targetTab;
    }

    updateActiveTabButtons(currentTab);
    modalEl.style.display = 'flex';
    editorMode = 'visual';
    updateEditorModeUI();
    refreshAllStatusAndLoad();
  };

  window.closeGameConfigModal = function () {
    if (modalEl) modalEl.style.display = 'none';
  };

  function updateEditorModeUI() {
    if (!visualEditorWrap || !rawEditorWrap || !btnToggleRawEditor) return;
    if (editorMode === 'visual') {
      visualEditorWrap.style.display = 'block';
      rawEditorWrap.style.display = 'none';
      btnToggleRawEditor.classList.remove('active');
      btnToggleRawEditor.innerHTML = `<span>📝</span> <span>${tr('game_config.btn_raw_editor', 'Редактировать INI-код')}</span>`;
    } else {
      visualEditorWrap.style.display = 'none';
      rawEditorWrap.style.display = 'block';
      btnToggleRawEditor.classList.add('active');
      btnToggleRawEditor.innerHTML = `<span>🎨</span> <span>${tr('game_config.btn_visual_editor', 'Визуальные настройки')}</span>`;
    }
  }

  function switchTab(tabKey) {
    currentTab = tabKey;
    updateActiveTabButtons(tabKey);
    loadConfigDetails(tabKey);
  }

  // --- Загрузка статуса и содержимого ---
  async function refreshAllStatusAndLoad() {
    try {
      const resp = await fetch('/api/game_config/status');
      allConfigsStatus = await resp.json();
      updateGlobalStatusBanner();
    } catch (e) {
      console.error('[GameConfig] Status error:', e);
    }
    await loadConfigDetails(currentTab);
  }

  function updateGlobalStatusBanner() {
    if (!allConfigsStatus) return;
    const globalNotice = document.getElementById('gameConfigGlobalNotice');
    if (!globalNotice) return;

    if (allConfigsStatus.anyUpdateDetected) {
      globalNotice.style.display = 'flex';
      globalNotice.className = 'game-config-notice warning';
      globalNotice.innerHTML = `
        <span class="notice-icon">⚠️</span>
        <div class="notice-content">
          <div class="notice-title">${tr('game_config.update_detected_title', 'Обнаружено обновление The Sims 4!')}</div>
          <div class="notice-desc">${tr('game_config.update_detected_desc', 'Файлы игры были сброшены на стандартные EA. Нажмите кнопку «Применить все конфиги», чтобы моментально вернуть ваши настройки.')}</div>
        </div>
        <button type="button" class="btn-primary btn-notice-apply" id="btnNoticeApplyAll">
          ⚡ ${tr('game_config.btn_apply_all', 'Применить все конфиги')}
        </button>
      `;
      const btn = document.getElementById('btnNoticeApplyAll');
      if (btn) btn.addEventListener('click', applyAllConfigs);
    } else if (!allConfigsStatus.hasValidGameDir) {
      globalNotice.style.display = 'flex';
      globalNotice.className = 'game-config-notice danger';
      globalNotice.innerHTML = `
        <span class="notice-icon">❌</span>
        <div class="notice-content">
          <div class="notice-title">${tr('game_config.no_game_dir_title', 'Папка игры The Sims 4 не найдена')}</div>
          <div class="notice-desc">${tr('game_config.no_game_dir_desc', 'Укажите путь к установленной игре The Sims 4 в Настройках программы, чтобы применять конфигурации.')}</div>
        </div>
      `;
    } else {
      globalNotice.style.display = 'none';
    }
  }

  async function loadConfigDetails(tabKey) {
    const visualContentWrap = document.getElementById('gameConfigVisualContent');
    if (!visualContentWrap) return;
    visualContentWrap.innerHTML = `
      <div class="game-config-loading">
        <div class="spinner"></div>
        <span>${tr('game_config.loading', 'Загрузка параметров конфигурации...')}</span>
      </div>
    `;

    try {
      const resp = await fetch(`/api/game_config/get?type=${tabKey}`);
      activeDetails = await resp.json();

      if (rawIniTextarea) {
        rawIniTextarea.value = activeDetails.customContent || activeDetails.gameContent || '';
      }

      updateTabStatusHeader(tabKey);
      renderVisualControls(tabKey, activeDetails);
    } catch (e) {
      visualContentWrap.innerHTML = `
        <div class="game-config-error">
          <span>❌</span>
          <span>${tr('game_config.error_loading', 'Ошибка загрузки конфига: ')} ${e.message}</span>
        </div>
      `;
    }
  }

  function updateTabStatusHeader(tabKey) {
    if (!activeDetails) return;

    if (pathText) pathText.textContent = activeDetails.targetPath || '—';
    if (backupPathText) backupPathText.textContent = (activeDetails.targetPath ? activeDetails.targetPath + '.backup' : '—');

    if (statusBadge && statusText) {
      if (!activeDetails.targetExists) {
        statusBadge.className = 'config-status-badge danger';
        statusText.textContent = tr('game_config.status_file_not_found', 'Файл игры не найден');
      } else if (activeDetails.isApplied) {
        statusBadge.className = 'config-status-badge success';
        statusText.textContent = tr('game_config.status_custom_active', 'Кастомный конфиг активен в игре');
      } else {
        statusBadge.className = 'config-status-badge warning';
        statusText.textContent = tr('game_config.status_default_or_outdated', 'Стандартный файл EA (Не применён)');
      }
    }

    if (btnRestoreBackup) {
      btnRestoreBackup.disabled = !activeDetails.hasBackup;
      btnRestoreBackup.title = activeDetails.hasBackup
        ? tr('game_config.restore_backup_tooltip', 'Восстановить исходный файл игры из резервной копии .backup')
        : tr('game_config.no_backup_tooltip', 'Резервная копия .backup пока отсутствует (создается при первом применении)');
    }
  }

  // --- Отрисовка элементов управления вкладки ---
  function renderVisualControls(tabKey, details) {
    const visualContentWrap = document.getElementById('gameConfigVisualContent');
    if (!visualContentWrap) return;

    let html = '';

    // 1. Блок пресетов
    html += `
      <div class="config-section-card">
        <div class="config-section-header">
          <div class="config-section-title-wrap">
            <span class="config-section-icon">⚡</span>
            <span class="config-section-title">${tr('game_config.presets_title', 'Готовые пресеты в один клик')}</span>
          </div>
          <span class="config-section-hint">${tr('game_config.presets_hint', 'Выберите желаемый стиль или настройте значения вручную ниже')}</span>
        </div>
        <div class="config-presets-grid" id="configPresetsGrid">
    `;

    const tabPresets = PRESETS[tabKey] || {};
    Object.keys(tabPresets).forEach(pKey => {
      const p = tabPresets[pKey];
      html += `
        <div class="preset-card" role="button" tabindex="0" data-preset="${pKey}">
          <div class="preset-card-title">${tr(p.titleKey, p.title)}</div>
          <div class="preset-card-desc">${tr(p.descKey, p.desc)}</div>
        </div>
      `;
    });

    html += `
        </div>
      </div>
    `;

    // 2. Специфичный редактор
    if (tabKey === 'plumbob') {
      html += renderPlumbobEditorHtml(details.parsedParams || {});
    } else if (tabKey === 'camera') {
      html += renderCameraEditorHtml(details.parsedParams || {});
    } else if (tabKey === 'videocamera') {
      html += renderVideoCameraEditorHtml(details.parsedParams || {});
    }

    visualContentWrap.innerHTML = html;

    // Привязываем события пресетов
    visualContentWrap.querySelectorAll('.preset-card').forEach(card => {
      card.addEventListener('click', () => {
        applyPreset(tabKey, card.getAttribute('data-preset'));
      });
    });

    // Привязываем обработчики изменений параметров
    if (tabKey === 'plumbob') {
      bindPlumbobEvents();
    } else if (tabKey === 'camera') {
      bindCameraEvents();
    } else if (tabKey === 'videocamera') {
      bindVideoCameraEvents();
    }
  }

  // --- Редактор PlumbBob ---
  function renderPlumbobEditorHtml(colors) {
    const activeColor = parseColorString(colors.playeractivecolor || '0.43, 0.78, 0.12, 1.00');

    return `
      <div class="config-section-card">
        <div class="config-section-header">
          <div class="config-section-title-wrap">
            <span class="config-section-icon">💎</span>
            <span class="config-section-title">${tr('game_config.plumbob_visual_title', 'Цвета и прозрачность кристалла PlumbBob')}</span>
          </div>
        </div>

        <div class="plumbob-editor-layout">
          <!-- Интерактивное SVG превью кристалла -->
          <div class="plumbob-preview-card">
            <div class="plumbob-preview-title">${tr('game_config.preview_title', 'Живое превью кристалла')}</div>
            <div class="plumbob-svg-wrap" id="plumbobSvgWrap">
              <svg viewBox="0 0 100 160" class="plumbob-crystal-svg" id="plumbobCrystalSvg">
                <defs>
                  <linearGradient id="plumbGradLeft" x1="0%" y1="0%" x2="100%" y2="100%">
                    <stop offset="0%" id="plumbStopLeftTop" stop-color="${activeColor.hex}" stop-opacity="${activeColor.a}"/>
                    <stop offset="100%" id="plumbStopLeftBottom" stop-color="${activeColor.hex}" stop-opacity="${Math.max(0, activeColor.a - 0.2)}"/>
                  </linearGradient>
                  <linearGradient id="plumbGradRight" x1="0%" y1="0%" x2="100%" y2="100%">
                    <stop offset="0%" id="plumbStopRightTop" stop-color="#ffffff" stop-opacity="${activeColor.a * 0.4}"/>
                    <stop offset="100%" id="plumbStopRightBottom" stop-color="${activeColor.hex}" stop-opacity="${activeColor.a}"/>
                  </linearGradient>
                  <filter id="plumbGlow" x="-20%" y="-20%" width="140%" height="140%">
                    <feGaussianBlur stdDeviation="6" result="blur"/>
                    <feComposite in="SourceGraphic" in2="blur" operator="over"/>
                  </filter>
                </defs>
                <g filter="url(#plumbGlow)" id="plumbobCrystalGroup">
                  <!-- Верхняя пирамида (грани) -->
                  <polygon points="50,10 20,75 50,70" fill="url(#plumbGradLeft)" id="polyTopLeft"/>
                  <polygon points="50,10 50,70 80,75" fill="url(#plumbGradRight)" id="polyTopRight"/>
                  <polygon points="50,10 20,75 80,75" fill="none" stroke="#ffffff" stroke-width="0.8" opacity="0.6"/>

                  <!-- Нижняя пирамида (грани) -->
                  <polygon points="50,150 20,75 50,70" fill="url(#plumbGradLeft)" id="polyBottomLeft"/>
                  <polygon points="50,150 50,70 80,75" fill="url(#plumbGradRight)" id="polyBottomRight"/>
                  <polygon points="50,150 20,75 80,75" fill="none" stroke="#ffffff" stroke-width="0.8" opacity="0.6"/>
                </g>
              </svg>
            </div>
            <div class="plumbob-preview-status" id="plumbobPreviewStatus">
              ${activeColor.a === 0 ? '🚫 ' + tr('game_config.invisible_in_game', 'Невидим в игре (Скрыт)') : tr('game_config.active_sim_plumbob', 'Активный персонаж')}
            </div>
          </div>

          <!-- Список контроллеров цветов -->
          <div class="plumbob-colors-list">
            ${renderColorControlRow('playeractivecolor', tr('game_config.color_active_sim', 'Активный сим (Зелёный дефолт)'), colors.playeractivecolor)}
            ${renderColorControlRow('motivestatered', tr('game_config.color_motive_red', 'Критические потребности (Красный)'), colors.motivestatered)}
            ${renderColorControlRow('motivestateorange', tr('game_config.color_motive_orange', 'Низкие потребности (Оранжевый)'), colors.motivestateorange)}
            ${renderColorControlRow('motivestateyellow', tr('game_config.color_motive_yellow', 'Средние потребности (Жёлтый)'), colors.motivestateyellow)}
            ${renderColorControlRow('socialgroup', tr('game_config.color_social_group', 'Социальная группа'), colors.socialgroup)}
            ${renderColorControlRow('club', tr('game_config.color_club', 'Клуб (Белый дефолт)'), colors.club)}
            ${renderColorControlRow('npcclub', tr('game_config.color_npc_club', 'NPC Клуб'), colors.npcclub)}
            ${renderColorControlRow('ensemble', tr('game_config.color_ensemble', 'Ансамбль'), colors.ensemble)}
          </div>
        </div>
      </div>
    `;
  }

  function renderColorControlRow(key, label, rawVal) {
    const c = parseColorString(rawVal);
    const alphaPct = Math.round(c.a * 100);

    return `
      <div class="color-control-row" data-color-key="${key}">
        <div class="color-control-info">
          <span class="color-control-label">${label}</span>
          <span class="color-control-subval">${rawVal || '—'}</span>
        </div>
        <div class="color-control-inputs">
          <input type="color" class="color-picker-input" data-key="${key}" value="${c.hex}">
          <div class="color-alpha-wrap">
            <span class="alpha-icon">💧</span>
            <input type="range" class="alpha-slider-input" data-key="${key}" min="0" max="100" value="${alphaPct}">
            <span class="alpha-val-badge" id="alphaBadge_${key}">${alphaPct}%</span>
          </div>
        </div>
      </div>
    `;
  }

  function bindPlumbobEvents() {
    const wrap = document.getElementById('gameConfigVisualContent');
    if (!wrap) return;

    wrap.querySelectorAll('.color-picker-input, .alpha-slider-input').forEach(input => {
      input.addEventListener('input', () => {
        const key = input.getAttribute('data-key');
        const row = wrap.querySelector(`.color-control-row[data-color-key="${key}"]`);
        if (!row) return;

        const hex = row.querySelector('.color-picker-input').value;
        const alphaPct = parseInt(row.querySelector('.alpha-slider-input').value, 10);
        const alpha = (alphaPct / 100).toFixed(2);

        const badge = document.getElementById(`alphaBadge_${key}`);
        if (badge) badge.textContent = `${alphaPct}%`;

        const newFormatted = formatColorString(hex, alpha);
        const subval = row.querySelector('.color-control-subval');
        if (subval) subval.textContent = newFormatted;

        if (!activeDetails.parsedParams) activeDetails.parsedParams = {};
        activeDetails.parsedParams[key] = newFormatted;

        // Если изменился цвет активного сима, обновляем SVG превью
        if (key === 'playeractivecolor') {
          updatePlumbobSvgPreview(hex, parseFloat(alpha));
        }

        syncParamsToRawText();
      });
    });
  }

  function updatePlumbobSvgPreview(hex, alpha) {
    const stopLT = document.getElementById('plumbStopLeftTop');
    const stopLB = document.getElementById('plumbStopLeftBottom');
    const stopRT = document.getElementById('plumbStopRightTop');
    const stopRB = document.getElementById('plumbStopRightBottom');
    const statusLabel = document.getElementById('plumbobPreviewStatus');

    if (stopLT) {
      stopLT.setAttribute('stop-color', hex);
      stopLT.setAttribute('stop-opacity', alpha.toString());
    }
    if (stopLB) {
      stopLB.setAttribute('stop-color', hex);
      stopLB.setAttribute('stop-opacity', Math.max(0, alpha - 0.2).toString());
    }
    if (stopRT) {
      stopRT.setAttribute('stop-color', '#ffffff');
      stopRT.setAttribute('stop-opacity', (alpha * 0.4).toString());
    }
    if (stopRB) {
      stopRB.setAttribute('stop-color', hex);
      stopRB.setAttribute('stop-opacity', alpha.toString());
    }

    if (statusLabel) {
      if (alpha === 0) {
        statusLabel.innerHTML = '🚫 ' + tr('game_config.invisible_in_game', 'Невидим в игре (Скрыт)');
      } else {
        statusLabel.innerHTML = tr('game_config.active_sim_plumbob', 'Активный персонаж');
      }
    }
  }

  // --- Редактор Camera.ini ---
  function renderCameraEditorHtml(params) {
    return `
      <div class="config-section-card">
        <div class="config-section-header">
          <div class="config-section-title-wrap">
            <span class="config-section-icon">📷</span>
            <span class="config-section-title">${tr('game_config.camera_speeds_title', 'Скорость и чувствительность камеры')}</span>
          </div>
        </div>

        <div class="camera-controls-grid">
          ${renderSliderControlRow('MouseMoveSpeed', tr('game_config.cam_mouse_move', 'Скорость мыши (Move)'), params.MouseMoveSpeed || 0.01, 0.002, 0.05, 0.001)}
          ${renderSliderControlRow('MousePitchSpeed', tr('game_config.cam_mouse_pitch', 'Чувствительность наклона мыши'), params.MousePitchSpeed || 0.0005, 0.0001, 0.003, 0.0001)}
          ${renderSliderControlRow('MouseYawSpeed', tr('game_config.cam_mouse_yaw', 'Чувствительность поворота мыши'), params.MouseYawSpeed || 0.0008, 0.0001, 0.005, 0.0001)}
          ${renderSliderControlRow('MouseZoomInSpeed', tr('game_config.cam_zoom_speed', 'Скорость зума колесиком'), params.MouseZoomInSpeed || 1.5, 0.5, 5.0, 0.1)}
          ${renderSliderControlRow('KeyboardMoveSpeed', tr('game_config.cam_kb_move', 'Скорость перемещения клавишами (WASD)'), params.KeyboardMoveSpeed || 2, 0.5, 10, 0.5)}
          ${renderSliderControlRow('KeyboardYawSpeed', tr('game_config.cam_kb_yaw', 'Скорость вращения клавишами'), params.KeyboardYawSpeed || 2, 0.5, 8, 0.5)}
          ${renderSliderControlRow('TranslationVelocityScale', tr('game_config.cam_velocity_scale', 'Импульс ускорения (Velocity Scale)'), params.TranslationVelocityScale || 18, 5, 50, 1)}
          ${renderSliderControlRow('TranslationDecay', tr('game_config.cam_decay', 'Плавность торможения (Decay)'), params.TranslationDecay || 0.0005, 0.0001, 0.01, 0.0005)}
        </div>
      </div>
    `;
  }

  function renderSliderControlRow(key, label, val, min, max, step) {
    return `
      <div class="slider-control-card" data-param-key="${key}">
        <div class="slider-control-header">
          <span class="slider-control-label">${label}</span>
          <span class="slider-control-value" id="sliderVal_${key}">${val}</span>
        </div>
        <div class="slider-input-wrap">
          <input type="range" class="param-slider-input" data-key="${key}" min="${min}" max="${max}" step="${step}" value="${val}">
        </div>
      </div>
    `;
  }

  function bindCameraEvents() {
    const wrap = document.getElementById('gameConfigVisualContent');
    if (!wrap) return;

    wrap.querySelectorAll('.param-slider-input').forEach(slider => {
      slider.addEventListener('input', () => {
        const key = slider.getAttribute('data-key');
        const numVal = parseFloat(slider.value);
        const valBadge = document.getElementById(`sliderVal_${key}`);
        if (valBadge) valBadge.textContent = numVal;

        if (!activeDetails.parsedParams) activeDetails.parsedParams = {};
        activeDetails.parsedParams[key] = numVal;

        // Если это зум мыши, синхронизируем In и Out
        if (key === 'MouseZoomInSpeed') {
          activeDetails.parsedParams['MouseZoomOutSpeed'] = numVal;
        }

        syncParamsToRawText();
      });
    });
  }

  // --- Редактор VideoCamera.ini ---
  function renderVideoCameraEditorHtml(params) {
    return `
      <div class="config-section-card">
        <div class="config-section-header">
          <div class="config-section-title-wrap">
            <span class="config-section-icon">🎬</span>
            <span class="config-section-title">${tr('game_config.videocam_title', 'Параметры свободной кинокамеры (Tab)')}</span>
          </div>
        </div>

        <div class="camera-controls-grid">
          ${renderSliderControlRow('MinPosHeight', tr('game_config.vcam_min_height', 'Минимальная высота над полом (0.01 = до самого пола!)'), params.MinPosHeight || 0.2, 0.01, 1.0, 0.01)}
          ${renderSliderControlRow('Move', tr('game_config.vcam_move_speed', 'Базовая скорость свободного полета'), params.Move || 1.0, 0.2, 5.0, 0.1)}
          ${renderSliderControlRow('MaxMoveSpeed', tr('game_config.vcam_max_speed', 'Максимальная скорость полета'), params.MaxMoveSpeed || 200, 50, 500, 10)}
          ${renderSliderControlRow('MoveVertical', tr('game_config.vcam_move_vert', 'Скорость вертикального подъема (E / Q)'), params.MoveVertical || 1.0, 0.2, 4.0, 0.1)}
          ${renderSliderControlRow('Zoom', tr('game_config.vcam_zoom', 'Скорость оптического приближения (Z / X)'), params.Zoom || 60.0, 20, 150, 5)}
          ${renderSliderControlRow('FastModifier', tr('game_config.vcam_fast_modifier', 'Ускоритель при зажатом Shift'), params.FastModifier || 5.0, 2.0, 15.0, 0.5)}
          ${renderSliderControlRow('Roll', tr('game_config.vcam_roll', 'Скорость наклона горизонта (Крен)'), params.Roll || 0.6, 0.1, 2.0, 0.1)}
        </div>
      </div>
    `;
  }

  function bindVideoCameraEvents() {
    const wrap = document.getElementById('gameConfigVisualContent');
    if (!wrap) return;

    wrap.querySelectorAll('.param-slider-input').forEach(slider => {
      slider.addEventListener('input', () => {
        const key = slider.getAttribute('data-key');
        const numVal = parseFloat(slider.value);
        const valBadge = document.getElementById(`sliderVal_${key}`);
        if (valBadge) valBadge.textContent = numVal;

        if (!activeDetails.parsedParams) activeDetails.parsedParams = {};
        activeDetails.parsedParams[key] = numVal;

        syncParamsToRawText();
      });
    });
  }

  // --- Применение пресета ---
  function applyPreset(tabKey, presetKey) {
    const preset = PRESETS[tabKey] && PRESETS[tabKey][presetKey];
    if (!preset) return;

    if (tabKey === 'plumbob') {
      if (!activeDetails.parsedParams) activeDetails.parsedParams = {};
      Object.assign(activeDetails.parsedParams, preset.colors);
    } else {
      if (!activeDetails.parsedParams) activeDetails.parsedParams = {};
      Object.assign(activeDetails.parsedParams, preset.params);
    }

    renderVisualControls(tabKey, activeDetails);
    syncParamsToRawText();
    showToast(`${tr('game_config.preset_applied', 'Пресет применен:')} ${tr(preset.titleKey, preset.title)}`, true);
  }

  // --- Синхронизация визуальных параметров в текстовый редактор ---
  function syncParamsToRawText() {
    if (!rawIniTextarea || !activeDetails) return;
    let content = rawIniTextarea.value || activeDetails.customContent || activeDetails.gameContent || '';
    const params = activeDetails.parsedParams || {};

    if (currentTab === 'plumbob') {
      content = updatePlumbobLines(content, params);
    } else {
      content = updateNumericLines(content, params);
    }

    rawIniTextarea.value = content;
    activeDetails.customContent = content;
  }

  function updatePlumbobLines(text, colors) {
    const lines = text.split('\n');
    const newLines = [];
    let inSection = false;
    let found = false;
    const written = new Set();

    for (const line of lines) {
      const trimmed = line.trim();
      if (trimmed.startsWith('[') && trimmed.endsWith(']')) {
        if (inSection) {
          Object.keys(colors).forEach(k => {
            if (!written.has(k.toLowerCase())) newLines.push(`${k} = ${colors[k]}`);
          });
          inSection = false;
        }
        if (trimmed.toLowerCase() === '[plumbbob]') {
          inSection = true;
          found = true;
          newLines.push(line);
          continue;
        }
      }
      if (inSection && trimmed.includes('=')) {
        const k = trimmed.split('=')[0].trim().toLowerCase();
        if (colors[k]) {
          newLines.push(`${k} = ${colors[k]}`);
          written.add(k);
          continue;
        }
      }
      newLines.push(line);
    }

    if (inSection) {
      Object.keys(colors).forEach(k => {
        if (!written.has(k.toLowerCase())) newLines.push(`${k} = ${colors[k]}`);
      });
    }

    if (!found) {
      newLines.push('\n[PlumbBob]');
      Object.keys(colors).forEach(k => newLines.push(`${k} = ${colors[k]}`));
    }

    return newLines.join('\n');
  }

  function updateNumericLines(text, updates) {
    const lines = text.split('\n');
    const newLines = [];
    const map = {};
    Object.keys(updates).forEach(k => { map[k.toLowerCase()] = updates[k]; });

    for (const line of lines) {
      const trimmed = line.trim();
      if (trimmed.includes('=') && !trimmed.startsWith('#')) {
        const k = trimmed.split('=')[0].trim();
        if (map[k.toLowerCase()] !== undefined) {
          let comment = '';
          if (trimmed.includes('#')) {
            comment = '    #' + trimmed.split('#')[1];
          }
          newLines.push(`${k} = ${map[k.toLowerCase()]}${comment}`);
          continue;
        }
      }
      newLines.push(line);
    }
    return newLines.join('\n');
  }

  // --- Сохранение и Применение ---

  async function saveCurrentCustom() {
    if (isSavingOrApplying) return;
    isSavingOrApplying = true;
    try {
      const content = rawIniTextarea ? rawIniTextarea.value : (activeDetails ? activeDetails.customContent : '');
      const resp = await fetch('/api/game_config/save_custom', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          type: currentTab,
          content: content,
          parsedParams: activeDetails ? activeDetails.parsedParams : null
        })
      });
      const data = await resp.json();
      if (data.success) {
        showToast(tr('game_config.saved_to_profile', 'Настройки успешно сохранены в профиль!'), true);
        await refreshAllStatusAndLoad();
      } else {
        showToast(tr('game_config.error_save', 'Ошибка сохранения настроек'), false);
      }
    } catch (e) {
      showToast(e.message, false);
    } finally {
      isSavingOrApplying = false;
    }
  }

  async function applyCurrentConfig() {
    if (isSavingOrApplying) return;
    isSavingOrApplying = true;
    try {
      const content = rawIniTextarea ? rawIniTextarea.value : (activeDetails ? activeDetails.customContent : '');
      const resp = await fetch('/api/game_config/apply', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          type: currentTab,
          content: content
        })
      });
      const data = await resp.json();
      if (data.success) {
        showToast(data.message || tr('game_config.applied_success', 'Конфиг успешно применён в игру (оригинал сохранен в .backup)!'), true);
        await refreshAllStatusAndLoad();
      } else {
        showToast(data.message || tr('game_config.error_apply', 'Ошибка применения в игру'), false);
      }
    } catch (e) {
      showToast(e.message, false);
    } finally {
      isSavingOrApplying = false;
    }
  }

  async function applyAllConfigs() {
    if (isSavingOrApplying) return;
    isSavingOrApplying = true;
    try {
      const resp = await fetch('/api/game_config/apply_all', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' }
      });
      const data = await resp.json();
      if (data.success) {
        showToast(tr('game_config.all_applied_success', 'Все кастомные конфиги успешно возвращены в игру!'), true);
      } else {
        showToast(tr('game_config.all_applied_partial', 'Конфиги применены с предупреждениями'), true);
      }
      await refreshAllStatusAndLoad();
    } catch (e) {
      showToast(e.message, false);
    } finally {
      isSavingOrApplying = false;
    }
  }

  async function restoreCurrentBackup() {
    if (isSavingOrApplying) return;
    if (!confirm(tr('game_config.confirm_restore', 'Восстановить исходный файл игры из резервной копии .backup?'))) {
      return;
    }
    isSavingOrApplying = true;
    try {
      const resp = await fetch('/api/game_config/restore_backup', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ type: currentTab })
      });
      const data = await resp.json();
      if (data.success) {
        showToast(tr('game_config.restored_success', 'Оригинальный файл успешно восстановлен из .backup!'), true);
        await refreshAllStatusAndLoad();
      } else {
        showToast(data.message || tr('game_config.error_restore', 'Ошибка восстановления'), false);
      }
    } catch (e) {
      showToast(e.message, false);
    } finally {
      isSavingOrApplying = false;
    }
  }

  function openConfigFolder() {
    if (!activeDetails || !activeDetails.targetPath) return;
    fetch('/api/open_folder', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path: activeDetails.targetPath, isFile: true })
    }).catch(e => console.error(e));
  }

  // Экспорт наружу
  window.gameConfigModule = {
    init,
    open: window.openGameConfigModal,
    close: window.closeGameConfigModal
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }

})();

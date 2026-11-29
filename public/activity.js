/**
 * ZS SIMS 4 VIEWER - Deep Background Activity & Workload Tracker
 * Comprehensive real-time monitoring of all frontend HTTP requests, image rendering queues,
 * background workers (gameindex, mod indexer, tray cache, diagnostics), and system workload.
 */

(function () {
  'use strict';

  class ActivityTrackerManager {
    constructor() {
      this.clientTasks = new Map();
      this.inFlightFetches = new Map();
      this.backendData = null;
      this.pollTimer = null;
      this.isPolling = false;
      this.isPopoverOpen = false;
      this.currentWorkload = 0;
      this.statusState = 'idle'; // 'idle' | 'busy' | 'heavy' | 'error'
      this.fetchReqSeq = 0;

      this.initDomReferences();
      this.interceptFetch();
      this.bindEvents();
      this.startPolling();
    }

    initDomReferences() {
      this.pill = document.getElementById('activityPill');
      this.statusDot = document.getElementById('activityStatusDot');
      this.spinner = document.getElementById('activitySpinner');
      this.label = document.getElementById('activityLabel');
      this.badgePct = document.getElementById('activityBadgePct');
      this.popover = document.getElementById('activityPopover');
      this.workloadBadge = document.getElementById('activityWorkloadBadge');
      this.workloadFill = document.getElementById('activityWorkloadFill');

      // Dynamic Active Tasks section
      this.activeCountBadge = document.getElementById('activityActiveCountBadge');
      this.activeListContainer = document.getElementById('activityActiveList');

      // Subsystem task rows
      this.taskStatusTree = document.getElementById('taskStatusTree');
      this.taskDotTree = document.getElementById('taskDotTree');

      this.taskStatusFolder = document.getElementById('taskStatusFolder');
      this.taskDotFolder = document.getElementById('taskDotFolder');

      this.taskStatusIndexer = document.getElementById('taskStatusIndexer');
      this.taskDotIndexer = document.getElementById('taskDotIndexer');

      this.taskStatusGameIndex = document.getElementById('taskStatusGameIndex');
      this.taskDotGameIndex = document.getElementById('taskDotGameIndex');

      this.taskStatusTray = document.getElementById('taskStatusTray');
      this.taskDotTray = document.getElementById('taskDotTray');

      this.taskStatusChecker = document.getElementById('taskStatusChecker');
      this.taskDotChecker = document.getElementById('taskDotChecker');

      this.taskStatusThumbs = document.getElementById('taskStatusThumbs');
      this.taskDotThumbs = document.getElementById('taskDotThumbs');
    }

    isIgnoredFetchUrl(url) {
      if (!url || typeof url !== 'string') return true;
      const clean = url.replace(/^[a-z]+:\/\/[^/]+/i, '').split('?')[0];
      if (
        clean === '/api/system/activity' ||
        clean === '/api/game/status' ||
        clean === '/api/tree/check' ||
        clean === '/api/mods/index/status' ||
        clean === '/api/mods/checker/status' ||
        clean === '/api/mods/polyscan/status' ||
        clean === '/api/history/log'
      ) {
        return true;
      }
      return clean.endsWith('/status') || clean.endsWith('/progress') || clean.endsWith('_progress');
    }

    /**
     * Globally intercept all window.fetch calls to guarantee 100% of network operations
     * (folder navigation, 3D meshes, textures, tray exports, searches, etc.) are monitored.
     */
    interceptFetch() {
      if (typeof window.fetch !== 'function') return;
      const originalFetch = window.fetch.bind(window);

      window.fetch = (input, init) => {
        let url = typeof input === 'string' ? input : (input && input.url ? input.url : '');

        // Exclude silent polling/telemetry endpoints from activity status tracking
        if (this.isIgnoredFetchUrl(url)) {
          return originalFetch(input, init);
        }

        const reqId = ++this.fetchReqSeq;
        const info = this.classifyFetchUrl(url);
        const entry = {
          id: reqId,
          url: url,
          category: info.category,
          nameKey: info.nameKey,
          nameFallback: info.nameFallback,
          detailKey: info.detailKey,
          detailFallback: info.detailFallback,
          detail: info.detail,
          visible: false,
          startTime: Date.now()
        };

        this.inFlightFetches.set(reqId, entry);

        // Avoid flickering the status pill on fast < 250ms background requests
        const showTimer = setTimeout(() => {
          if (this.inFlightFetches.has(reqId)) {
            entry.visible = true;
            this.render();
            this.wakeUp();
          }
        }, 250);

        return originalFetch(input, init)
          .then(response => {
            clearTimeout(showTimer);
            const wasVisible = entry.visible;
            this.inFlightFetches.delete(reqId);
            if (wasVisible) {
              this.render();
            }
            return response;
          })
          .catch(err => {
            clearTimeout(showTimer);
            const wasVisible = entry.visible;
            this.inFlightFetches.delete(reqId);
            if (wasVisible) {
              this.render();
            }
            throw err;
          });
      };
    }

    classifyFetchUrl(url) {
      const clean = url.replace(/^[a-z]+:\/\/[^/]+/i, '');

      if (clean.includes('/api/folder')) {
        const match = clean.match(/[?&]path=([^&]+)/);
        const p = match ? decodeURIComponent(match[1]) : '';
        const name = p ? p.split('/').pop() : 'Mods';
        return {
          category: 'folder',
          nameKey: 'activity.popover_folder',
          nameFallback: 'Текущая папка',
          detail: name
        };
      }
      if (clean.includes('/api/tree')) {
        return {
          category: 'tree',
          nameKey: 'activity.popover_tree',
          nameFallback: 'Дерево папок',
          detailKey: 'activity.task_scanning',
          detailFallback: 'Сканирование...'
        };
      }
      if (clean.includes('/api/package/thumbnail') || clean.includes('/api/saves/thumbnail') || clean.includes('/api/tray/thumbnail')) {
        return {
          category: 'thumbnail',
          nameKey: 'activity.popover_thumbs',
          nameFallback: 'Миниатюры и рендеринг',
          detail: ''
        };
      }
      if (clean.includes('/api/package/textures')) {
        const m = clean.match(/[?&]path=([^&]+)/);
        const pkg = m ? decodeURIComponent(m[1]).split('/').pop() : '';
        return {
          category: '3d',
          nameKey: 'activity.fetch_3d_textures',
          nameFallback: '3D Текстуры',
          detail: pkg
        };
      }
      if (clean.includes('/api/package/mesh')) {
        const m = clean.match(/[?&]path=([^&]+)/);
        const pkg = m ? decodeURIComponent(m[1]).split('/').pop() : '';
        return {
          category: '3d',
          nameKey: 'activity.fetch_3d_mesh',
          nameFallback: '3D Геометрия',
          detail: pkg
        };
      }
      if (clean.includes('/api/package/info')) {
        const m = clean.match(/[?&]path=([^&]+)/);
        const pkg = m ? decodeURIComponent(m[1]).split('/').pop() : '';
        return {
          category: 'info',
          nameKey: 'activity.fetch_pkg_info',
          nameFallback: 'Чтение пакета',
          detail: pkg
        };
      }
      if (clean.includes('/api/search')) {
        return {
          category: 'search',
          nameKey: 'activity.fetch_search',
          nameFallback: 'Поиск',
          detailKey: 'activity.fetch_search_detail',
          detailFallback: 'Сканирование модов...'
        };
      }
      if (clean.includes('/api/tray/')) {
        return {
          category: 'tray',
          nameKey: 'activity.popover_tray',
          nameFallback: 'Библиотека (Tray)',
          detailKey: 'activity.task_syncing',
          detailFallback: 'Синхронизация...'
        };
      }
      if (clean.includes('/api/saves/')) {
        return {
          category: 'saves',
          nameKey: 'activity.fetch_saves',
          nameFallback: 'Сохранения',
          detailKey: 'activity.fetch_saves_detail',
          detailFallback: 'Чтение слотов...'
        };
      }
      if (clean.includes('/api/package/merge') || clean.includes('/api/merge/')) {
        return {
          category: 'merge',
          nameKey: 'activity.fetch_merge',
          nameFallback: 'Слияние пакетов',
          detailKey: 'activity.fetch_merge_detail',
          detailFallback: 'Запись merge-пака...'
        };
      }
      if (clean.includes('/api/package/delete')) {
        return {
          category: 'delete',
          nameKey: 'activity.fetch_delete',
          nameFallback: 'Удаление файлов',
          detailKey: 'activity.fetch_delete_detail',
          detailFallback: 'Операция с файлами...'
        };
      }
      if (clean.includes('/api/media/')) {
        return {
          category: 'media',
          nameKey: 'activity.fetch_media',
          nameFallback: 'Медиа',
          detailKey: 'activity.fetch_media_detail',
          detailFallback: 'Обработка медиа...'
        };
      }
      if (clean.includes('/api/mods/checker')) {
        return {
          category: 'checker',
          nameKey: 'activity.popover_checker',
          nameFallback: 'Диагностика модов',
          detailKey: 'activity.fetch_checker_detail',
          detailFallback: 'Анализ модов...'
        };
      }
      if (clean.includes('/api/mods/index')) {
        return {
          category: 'indexer',
          nameKey: 'activity.popover_indexer',
          nameFallback: 'Индексатор модов (SQLite)',
          detailKey: 'activity.fetch_indexer_detail',
          detailFallback: 'База данных...'
        };
      }

      return {
        category: 'network',
        nameKey: 'activity.fetch_network',
        nameFallback: 'Сетевой запрос',
        detail: clean.split('?')[0]
      };
    }

    bindEvents() {
      if (this.pill) {
        this.pill.addEventListener('click', (e) => {
          e.stopPropagation();
          this.togglePopover();
        });

        this.pill.addEventListener('keydown', (e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            this.togglePopover();
          }
        });
      }

      document.addEventListener('click', (e) => {
        if (this.isPopoverOpen && this.popover && !this.popover.contains(e.target) && !this.pill.contains(e.target)) {
          this.closePopover();
        }
      });

      document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape' && this.isPopoverOpen) {
          this.closePopover();
        }
      });

      const onLangChanged = () => {
        this.render();
      };
      window.addEventListener('zs:language-changed', onLangChanged);
      window.addEventListener('language-changed', onLangChanged);
      if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', onLangChanged);
      }
    }

    togglePopover() {
      if (this.isPopoverOpen) {
        this.closePopover();
      } else {
        this.openPopover();
      }
    }

    openPopover() {
      if (!this.popover) return;
      this.isPopoverOpen = true;
      this.popover.style.display = 'block';
      if (this.pill) this.pill.classList.add('active');
      this.fetchActivityStatus();
    }

    closePopover() {
      if (!this.popover) return;
      this.isPopoverOpen = false;
      this.popover.style.display = 'none';
      if (this.pill) this.pill.classList.remove('active');
    }

    startTask(id, meta = {}) {
      this.clientTasks.set(id, {
        name: meta.name || id,
        nameKey: meta.nameKey || null,
        status: meta.status || '',
        statusKey: meta.statusKey || null,
        workloadPct: meta.workloadPct || 30,
        isHeavy: !!meta.isHeavy,
        startTime: Date.now()
      });
      this.render();
      this.wakeUp();
    }

    updateTask(id, updates = {}) {
      if (!this.clientTasks.has(id)) return;
      const t = this.clientTasks.get(id);
      Object.assign(t, updates);
      this.render();
    }

    endTask(id) {
      if (this.clientTasks.delete(id)) {
        this.render();
      }
    }

    wakeUp() {
      if (this.pollTimer) {
        clearTimeout(this.pollTimer);
        this.pollTimer = null;
      }
      this.fetchActivityStatus();
    }

    startPolling() {
      this.fetchActivityStatus();
    }

    async fetchActivityStatus() {
      if (this.isPolling) return;
      this.isPolling = true;

      try {
        const res = await fetch('/api/system/activity?t=' + Date.now());
        if (res.ok) {
          this.backendData = await res.json();
        }
      } catch (err) {
        this.backendData = { status: 'error', error: String(err) };
      } finally {
        this.isPolling = false;
        this.render();

        let hasVisibleFetch = false;
        this.inFlightFetches.forEach(f => { if (f.visible) hasVisibleFetch = true; });
        const isBusy = (this.currentWorkload > 0) || this.clientTasks.size > 0 || hasVisibleFetch || this.isPopoverOpen;
        const delay = isBusy ? 850 : 3500;

        if (this.pollTimer) clearTimeout(this.pollTimer);
        this.pollTimer = setTimeout(() => this.fetchActivityStatus(), delay);
      }
    }

    tr(key, params, fallback) {
      if (window.t && typeof window.t === 'function') {
        return window.t(key, params || {}, fallback);
      }
      return fallback || key;
    }

    localizeBackendTask(bt) {
      if (!bt || typeof bt !== 'object') return bt;
      const id = String(bt.id || '');
      let name = bt.name || '';
      let status = bt.status || bt.current || '';

      if (id === 'tree_update') {
        name = this.tr('activity.popover_tree', null, 'Дерево папок');
        status = this.tr('activity.task_scanning_dirs', null, 'Сканирование структуры каталогов...');
      } else if (id === 'mod_indexer') {
        name = this.tr('activity.popover_indexer_short', null, 'Индексатор модов');
        const total = Number(bt.total || 0);
        const processed = Number(bt.processed || 0);
        const pct = Math.round(Number(bt.percent || 0));
        if (total > 0) {
          status = this.tr('activity.task_running_pct', { pct, current: processed, total }, `${pct}% (${processed} из ${total})`);
        } else {
          status = this.tr('activity.status_indexing', null, 'Индексация...');
        }
      } else if (id === 'mod_checker') {
        name = this.tr('activity.popover_checker', null, 'Диагностика модов');
        const total = Number(bt.total || 0);
        const processed = Number(bt.processed || 0);
        const pct = Math.round(Number(bt.percent || 0));
        if (total > 0) {
          status = this.tr('activity.task_running_pct', { pct, current: processed, total }, `${pct}% (${processed} из ${total})`);
        } else {
          status = this.tr('activity.task_checking_dups', null, 'Проверка на ошибки и дубликаты...');
        }
      } else if (id.startsWith('gameindex')) {
        const scope = bt.scope || id.replace(/^gameindex_?/, '') || 'game';
        name = this.tr('activity.task_gameindex_named', { scope }, `Индекс ресурсов (${scope})`);
        const total = Number(bt.total || 0);
        const done = Number(bt.done || 0);
        const pct = Math.round(Number(bt.percent || 0));
        if (total > 0) {
          status = this.tr('activity.task_running_pct', { pct, current: done, total }, `${pct}% (${done} из ${total})`);
        } else {
          status = this.tr('activity.status_indexing', null, 'Индексация...');
        }
      } else if (id === 'tray_households') {
        name = this.tr('activity.task_tray_households', null, 'Библиотека: Семьи (Tray)');
        status = this.tr('activity.task_syncing_households', null, 'Синхронизация данных семей...');
      } else if (id === 'tray_lots') {
        name = this.tr('activity.task_tray_lots', null, 'Библиотека: Дома (Tray)');
        status = this.tr('activity.task_syncing_lots', null, 'Синхронизация данных участков...');
      } else if (id === 'thumbnails_queue') {
        name = this.tr('activity.task_thumbs_preview', null, 'Миниатюры и превью');
        if (typeof bt.count === 'number') {
          status = this.tr('activity.task_in_processing_count', { count: bt.count }, `${bt.count} в обработке`);
        }
      } else if (id === 'server_io') {
        name = this.tr('activity.task_server_io', null, 'Обработка запросов данных');
        if (typeof bt.count === 'number') {
          status = this.tr('activity.task_io_ops_count', { count: bt.count }, `${bt.count} активных операций ввода-вывода`);
        }
      }

      return Object.assign({}, bt, { name, status });
    }

    render() {
      if (!this.pill) return;

      const data = this.backendData || {};
      const backendWorkload = typeof data.workload === 'number' ? data.workload : 0;
      const backendTasks = Array.isArray(data.activeTasksList) ? data.activeTasksList : [];

      // Consolidate visible in-flight fetches by category
      const clientActiveItems = [];
      const fetchGroupCounts = {};
      const fetchGroupMeta = {};
      let visibleFetchCount = 0;

      this.inFlightFetches.forEach(f => {
        if (!f.visible) return;
        visibleFetchCount++;
        fetchGroupCounts[f.category] = (fetchGroupCounts[f.category] || 0) + 1;
        fetchGroupMeta[f.category] = f;
      });

      Object.keys(fetchGroupCounts).forEach(cat => {
        const count = fetchGroupCounts[cat];
        const meta = fetchGroupMeta[cat] || {};
        let name = meta.nameKey ? this.tr(meta.nameKey, null, meta.nameFallback) : (meta.nameFallback || '');
        let detail = meta.detailKey ? this.tr(meta.detailKey, null, meta.detailFallback) : (meta.detail || '');

        if (cat === 'thumbnail') {
          name = this.tr('activity.popover_thumbs', null, 'Миниатюры и рендеринг');
          detail = this.tr('activity.thumbs_loading_count', { count }, `${count} в загрузке`);
        } else if (cat === 'folder') {
          name = this.tr('activity.popover_folder', null, 'Текущая папка');
        } else if (cat === '3d') {
          name = this.tr('activity.fetch_3d_viewport', null, '3D просмотр');
        } else if (cat === 'tree') {
          name = this.tr('activity.popover_tree', null, 'Дерево папок');
        } else if (count > 1) {
          detail = this.tr('activity.in_progress_count', { count }, `${count} в процессе`);
        } else if (!detail) {
          detail = name;
        }

        if (!name) {
          name = this.tr('activity.fetch_network', null, 'Сетевой запрос');
        }

        clientActiveItems.push({
          id: `fetch_${cat}`,
          name: name,
          status: detail,
          isHeavy: false,
          isClient: true
        });
      });

      // Explicit client tasks (folder loading, tree scanning)
      this.clientTasks.forEach((t, id) => {
        const name = t.nameKey ? this.tr(t.nameKey, null, t.name) : t.name;
        const status = t.statusKey ? this.tr(t.statusKey, null, t.status) : t.status;
        clientActiveItems.push({
          id: `client_${id}`,
          name: name,
          status: status,
          isHeavy: t.isHeavy,
          isClient: true
        });
      });

      // Deduplicate combined tasks
      const allActiveTasks = [];
      const seenIds = new Set();

      // Add backend tasks first (localized)
      backendTasks.forEach(bt => {
        if (!seenIds.has(bt.id)) {
          seenIds.add(bt.id);
          allActiveTasks.push(this.localizeBackendTask(bt));
        }
      });

      // Add client tasks if not already represented
      clientActiveItems.forEach(ct => {
        if (!seenIds.has(ct.id)) {
          seenIds.add(ct.id);
          allActiveTasks.push(ct);
        }
      });

      // Calculate aggregated workload
      let clientWorkload = 0;
      let hasHeavy = false;
      allActiveTasks.forEach(t => {
        if (t.isHeavy) hasHeavy = true;
      });

      if (visibleFetchCount > 0) {
        clientWorkload = Math.max(clientWorkload, Math.min(70, 20 + visibleFetchCount * 6));
      }
      this.clientTasks.forEach(t => {
        clientWorkload = Math.max(clientWorkload, t.workloadPct || 25);
      });

      let totalWorkload = Math.max(backendWorkload, clientWorkload);
      if (allActiveTasks.length === 0) {
        totalWorkload = 0;
      }
      this.currentWorkload = totalWorkload;

      // Determine state and label
      let state = 'idle';
      let statusLabel = this.tr('activity.status_ready', null, 'Готово');
      let displayPct = null;
      let tooltipLines = [];

      if (data.status === 'error' && allActiveTasks.length === 0) {
        state = 'error';
        statusLabel = this.tr('activity.status_error', null, 'Сбой связи');
        tooltipLines.push(statusLabel);
      } else if (allActiveTasks.length > 0) {
        state = hasHeavy ? 'heavy' : 'busy';

        // Check for specific heavy tasks
        const idxTask = allActiveTasks.find(t => t.id === 'mod_indexer' || t.category === 'indexer');
        const gameIdxTask = allActiveTasks.find(t => t.id && t.id.startsWith('gameindex'));
        const chkTask = allActiveTasks.find(t => t.id === 'mod_checker' || t.category === 'checker');

        if (idxTask && idxTask.percent > 0) {
          displayPct = Math.round(idxTask.percent) + '%';
          statusLabel = this.tr('activity.status_indexing', null, 'Индексация...');
        } else if (gameIdxTask && gameIdxTask.percent > 0) {
          displayPct = Math.round(gameIdxTask.percent) + '%';
          statusLabel = this.tr('activity.status_gameindex', null, 'Индекс игры...');
        } else if (chkTask && chkTask.percent > 0) {
          displayPct = Math.round(chkTask.percent) + '%';
          statusLabel = this.tr('activity.status_checking', null, 'Диагностика...');
        } else if (allActiveTasks.length === 1) {
          const single = allActiveTasks[0];
          statusLabel = single.name || this.tr('activity.status_loading', null, 'Загрузка...');
          if (statusLabel.length > 18) {
            statusLabel = statusLabel.slice(0, 16) + '...';
          }
        } else {
          statusLabel = this.tr('activity.status_busy_multiple', { count: allActiveTasks.length }, `В работе (${allActiveTasks.length})...`);
        }

        // Form tooltip text listing all running processes
        const inProgressFallback = this.tr('activity.task_in_progress', null, 'В процессе');
        tooltipLines.push(this.tr('activity.load_level', { level: totalWorkload }, `Нагрузка: ${totalWorkload}%`));
        tooltipLines.push(this.tr('activity.tooltip_active_header', null, '--- Активные задачи ---'));
        allActiveTasks.forEach(t => {
          tooltipLines.push(`• ${t.name}: ${t.status || t.current || inProgressFallback}`);
        });
      } else {
        tooltipLines.push(this.tr('activity.tooltip_all_idle', null, 'Все процессы завершены. Программа полностью готова к работе.'));
      }

      this.statusState = state;

      // Update Pill
      this.pill.className = `activity-pill ${state}` + (this.isPopoverOpen ? ' active' : '');
      this.pill.title = tooltipLines.join('\n');

      if (state === 'idle') {
        if (this.statusDot) this.statusDot.style.display = 'inline-block';
        if (this.spinner) this.spinner.style.display = 'none';
        if (this.badgePct) this.badgePct.style.display = 'none';
      } else {
        if (this.statusDot) this.statusDot.style.display = 'none';
        if (this.spinner) this.spinner.style.display = 'inline-block';
        if (displayPct && this.badgePct) {
          this.badgePct.textContent = displayPct;
          this.badgePct.style.display = 'inline-block';
        } else if (this.badgePct) {
          this.badgePct.style.display = 'none';
        }
      }

      if (this.label) {
        this.label.textContent = statusLabel;
      }

      // Update Popover Header & Workload Badge
      if (this.workloadBadge) {
        let badgeText = '';
        if (totalWorkload === 0) {
          badgeText = this.tr('activity.load_idle', null, '0% Нагрузка (Покой)');
          this.workloadBadge.className = 'activity-workload-badge';
        } else if (totalWorkload < 40) {
          badgeText = this.tr('activity.load_low', { level: totalWorkload }, `${totalWorkload}% Нагрузка (Низкая)`);
          this.workloadBadge.className = 'activity-workload-badge busy';
        } else if (totalWorkload < 70) {
          badgeText = this.tr('activity.load_med', { level: totalWorkload }, `${totalWorkload}% Нагрузка (Средняя)`);
          this.workloadBadge.className = 'activity-workload-badge busy';
        } else {
          badgeText = this.tr('activity.load_high', { level: totalWorkload }, `${totalWorkload}% Нагрузка (Высокая)`);
          this.workloadBadge.className = 'activity-workload-badge heavy';
        }
        this.workloadBadge.textContent = badgeText;
      }

      if (this.workloadFill) {
        this.workloadFill.style.width = `${totalWorkload}%`;
        this.workloadFill.className = `activity-popover-progress-fill ${state}`;
      }

      // Render Active Tasks List in Popover
      this.renderActiveTasksList(allActiveTasks);

      // Render Subsystems Overview
      this.renderSubsystems(data, allActiveTasks);
    }

    renderActiveTasksList(tasks) {
      if (!this.activeListContainer) return;

      if (this.activeCountBadge) {
        this.activeCountBadge.textContent = String(tasks.length);
        this.activeCountBadge.style.display = tasks.length > 0 ? 'inline-block' : 'none';
      }

      if (tasks.length === 0) {
        this.activeListContainer.innerHTML = `
          <div class="activity-empty-state">
            <span class="activity-empty-icon">🟢</span>
            <span>${this.tr('activity.all_tasks_idle', null, 'Все задачи завершены, система свободна')}</span>
          </div>
        `;
        return;
      }

      const frag = document.createDocumentFragment();
      tasks.forEach(t => {
        const item = document.createElement('div');
        item.className = 'activity-live-task-item' + (t.isHeavy ? ' heavy' : '');

        const hasProgress = typeof t.percent === 'number' && t.percent > 0;
        const progressHtml = hasProgress ? `
          <div class="activity-live-task-progress">
            <div class="activity-live-task-progress-fill" style="width: ${Math.min(100, Math.max(0, t.percent))}%;"></div>
          </div>
        ` : '';

        item.innerHTML = `
          <div class="activity-live-task-top">
            <div class="activity-live-task-name-box">
              <span class="activity-spinner" style="width: 8px; height: 8px; border-width: 1px;"></span>
              <span class="activity-live-task-name">${this.escape(t.name)}</span>
            </div>
            <span class="activity-live-task-status">${this.escape(t.status || t.current || this.tr('activity.task_in_progress', null, 'В процессе'))}</span>
          </div>
          ${progressHtml}
        `;
        frag.appendChild(item);
      });

      this.activeListContainer.innerHTML = '';
      this.activeListContainer.appendChild(frag);
    }

    renderSubsystems(data, allActiveTasks) {
      const isTreeUpdating = !!(data.tree && data.tree.isUpdating) || allActiveTasks.some(t => t.id === 'tree_update' || t.id === 'client_tree_scan');
      const isIndexerRunning = !!(data.indexer && data.indexer.running);
      const isGameIndexRunning = !!(data.gameindex && data.gameindex.running);
      const isTrayUpdating = !!(data.tray && (data.tray.isUpdatingHouseholds || data.tray.isUpdatingLots));
      const isCheckerRunning = !!(data.checker && data.checker.running);
      const thumbActive = ((data.thumbnails && data.thumbnails.pending) || 0) + ((data.thumbnails && data.thumbnails.activeRequests) || 0);

      // 1. Folder Tree
      if (this.taskStatusTree && this.taskDotTree) {
        if (isTreeUpdating) {
          this.taskStatusTree.textContent = this.tr('activity.task_scanning', null, 'Сканирование...');
          this.taskDotTree.className = 'activity-task-dot busy';
        } else {
          this.taskStatusTree.textContent = this.tr('activity.task_synced', null, 'Синхронизировано');
          this.taskDotTree.className = 'activity-task-dot idle';
        }
      }

      // 2. Current Folder
      if (this.taskStatusFolder && this.taskDotFolder) {
        const folderTask = allActiveTasks.find(t => t.id === 'client_folder_load' || t.category === 'folder');
        if (folderTask) {
          this.taskStatusFolder.textContent = folderTask.status || this.tr('activity.task_loading', null, 'Загрузка...');
          this.taskDotFolder.className = 'activity-task-dot busy';
        } else {
          this.taskStatusFolder.textContent = this.tr('activity.task_ready', null, 'Готово');
          this.taskDotFolder.className = 'activity-task-dot idle';
        }
      }

      // 3. Mod Indexer (SQLite)
      if (this.taskStatusIndexer && this.taskDotIndexer) {
        if (isIndexerRunning && data.indexer) {
          const pct = Math.round(data.indexer.percent || 0);
          const curr = data.indexer.processed || 0;
          const tot = data.indexer.total || 0;
          this.taskStatusIndexer.textContent = this.tr('activity.task_running_pct', { pct, current: curr, total: tot }, `${pct}% (${curr} из ${tot})`);
          this.taskDotIndexer.className = 'activity-task-dot heavy';
        } else {
          this.taskStatusIndexer.textContent = this.tr('activity.task_idle', null, 'В ожидании');
          this.taskDotIndexer.className = 'activity-task-dot idle';
        }
      }

      // 4. Game Indexer
      if (this.taskStatusGameIndex && this.taskDotGameIndex) {
        if (isGameIndexRunning && data.gameindex) {
          const gTot = Number(data.gameindex.total || 0);
          const gDone = Number(data.gameindex.done || 0);
          const gPct = Math.round(Number(data.gameindex.percent || 0));
          this.taskStatusGameIndex.textContent = gTot > 0
            ? this.tr('activity.task_running_pct', { pct: gPct, current: gDone, total: gTot }, `${gPct}% (${gDone} из ${gTot})`)
            : this.tr('activity.status_indexing', null, 'Индексация...');
          this.taskDotGameIndex.className = 'activity-task-dot heavy';
        } else {
          this.taskStatusGameIndex.textContent = this.tr('activity.task_synced', null, 'Синхронизировано');
          this.taskDotGameIndex.className = 'activity-task-dot idle';
        }
      }

      // 5. Tray Library
      if (this.taskStatusTray && this.taskDotTray) {
        if (isTrayUpdating) {
          this.taskStatusTray.textContent = this.tr('activity.task_syncing_cache', null, 'Синхронизация кэша...');
          this.taskDotTray.className = 'activity-task-dot busy';
        } else {
          this.taskStatusTray.textContent = this.tr('activity.task_synced', null, 'Синхронизировано');
          this.taskDotTray.className = 'activity-task-dot idle';
        }
      }

      // 6. Diagnostics (Checker)
      if (this.taskStatusChecker && this.taskDotChecker) {
        if (isCheckerRunning && data.checker) {
          const pct = Math.round(data.checker.percent || 0);
          const curr = data.checker.processed || 0;
          const tot = data.checker.total || 0;
          this.taskStatusChecker.textContent = tot > 0 
            ? this.tr('activity.task_running_pct', { pct, current: curr, total: tot }, `${pct}% (${curr} из ${tot})`)
            : this.tr('activity.task_running', null, 'Выполняется...');
          this.taskDotChecker.className = 'activity-task-dot heavy';
        } else {
          this.taskStatusChecker.textContent = this.tr('activity.task_idle', null, 'В ожидании');
          this.taskDotChecker.className = 'activity-task-dot idle';
        }
      }

      // 7. Thumbnails & Rendering
      if (this.taskStatusThumbs && this.taskDotThumbs) {
        if (thumbActive > 0) {
          this.taskStatusThumbs.textContent = this.tr('activity.task_queue_count', { count: thumbActive }, `В очереди: ${thumbActive}`);
          this.taskDotThumbs.className = 'activity-task-dot busy';
        } else {
          this.taskStatusThumbs.textContent = this.tr('activity.task_ready', null, 'Готово');
          this.taskDotThumbs.className = 'activity-task-dot idle';
        }
      }
    }

    escape(str) {
      if (!str) return '';
      return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;');
    }
  }

  // Export singleton to global scope
  window.ActivityTracker = new ActivityTrackerManager();

})();

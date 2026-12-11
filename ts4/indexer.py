"""
ts4.indexer — Модуль полной и инкрементальной индексации папки Mods.
Сканирует все моды, извлекает метаданные в SQLite и предварительно генерирует
все thumbnail превью-изображения для мгновенной отдачи в интерфейс.
"""

import os
import time
import hashlib
import threading
from ts4 import cache_db, modinfo, enums
from ts4.dbpf import open_package
from ts4.worker import decode_and_save_thumb_worker, find_existing_thumb_cache

VALID_EXTENSIONS = ('.package', '.packageoff', '.ts4script', '.ts4scriptoff')

class ModIndexState:
    def __init__(self):
        self.lock = threading.Lock()
        self.running = False
        self.total = 0
        self.processed = 0
        self.remaining = 0
        self.percent = 0.0
        self.current_folder = ""
        self.current_file = ""
        self.thumbnails_generated = 0
        self.finished = False
        self.error = None
        self.is_full = True
        self.last_completed_time = 0.0

    def snapshot(self):
        with self.lock:
            return {
                'running': self.running,
                'total': self.total,
                'processed': self.processed,
                'remaining': self.remaining,
                'percent': self.percent,
                'currentFolder': self.current_folder,
                'currentFile': self.current_file,
                'thumbnailsGenerated': self.thumbnails_generated,
                'finished': self.finished,
                'error': self.error,
                'isFull': self.is_full,
                'lastCompletedTime': self.last_completed_time
            }

STATE = ModIndexState()
_index_thread = None
_last_user_activity = 0.0


def notify_user_activity(duration=2.0):
    """Уведомляет фоновые задачи о том, что пользователь активно взаимодействует с программой."""
    global _last_user_activity
    _last_user_activity = max(_last_user_activity, time.time() + duration)


def is_user_active():
    """Проверяет, было ли интерактивное действие пользователя за последнее время."""
    return time.time() < _last_user_activity


def get_state():
    return STATE.snapshot()


def is_running():
    with STATE.lock:
        return STATE.running


def reset_state():
    """Сброс состояния индексатора при полной очистке кэша."""
    with STATE.lock:
        STATE.running = False
        STATE.total = 0
        STATE.processed = 0
        STATE.remaining = 0
        STATE.percent = 0.0
        STATE.current_folder = ""
        STATE.current_file = ""
        STATE.thumbnails_generated = 0
        STATE.finished = False
        STATE.error = None
        STATE.last_completed_time = 0.0


def check_indexing_needed(mods_dir):
    """
    Проверяет, требуется ли полная индексация (например, первый запуск или папка изменилась).
    """
    if not mods_dir or not os.path.isdir(mods_dir):
        return False
    try:
        conn = cache_db.get_connection()
        cur = conn.cursor()
        cur.execute("CREATE TABLE IF NOT EXISTS index_meta (key TEXT PRIMARY KEY, value TEXT, updated_at REAL);")
        cur.execute("SELECT value FROM index_meta WHERE key = 'last_indexed_mods_dir'")
        row = cur.fetchone()
        if not row or not row['value']:
            return True
        norm_current = os.path.normcase(os.path.abspath(mods_dir))
        norm_saved = os.path.normcase(os.path.abspath(row['value']))
        if norm_current != norm_saved:
            return True
        cur.execute("SELECT COUNT(*) as cnt FROM mod_summaries")
        count = cur.fetchone()['cnt']
        return count == 0
    except Exception:
        return True


def check_folders_have_changes(mods_dir):
    """
    Быстрая проверка (до ~50-80 мс), изменились ли какие-либо папки в каталоге модов.
    Сравнивает mtime каждой папки и структуру директорий с закэшированными в dir_scan_meta.
    Возвращает True, если есть добавленные, удаленные или измененные подпапки.
    """
    if not mods_dir or not os.path.isdir(mods_dir):
        return False
    cached_dirs = cache_db.get_dir_scan_meta_map()
    if not cached_dirs:
        return True

    found_dirs = set()
    for root, dirs, _ in os.walk(mods_dir):
        dirs[:] = [d for d in dirs if not d.startswith('.') and d not in ('node_modules', '__pycache__', 'venv', '.git')]
        dir_rel = os.path.relpath(root, mods_dir).replace('\\', '/')
        if dir_rel == '.':
            dir_rel = ''
        found_dirs.add(dir_rel)

        try:
            cur_mtime = os.stat(root).st_mtime
        except OSError:
            continue

        if dir_rel not in cached_dirs:
            return True  # Новая папка

        saved_mtime, _ = cached_dirs[dir_rel]
        if abs(saved_mtime - cur_mtime) >= 0.001:
            return True  # Изменилась дата модификации папки

    if set(cached_dirs.keys()) - found_dirs:
        return True  # Какая-то папка была удалена

    return False


def mark_indexing_completed(mods_dir, mods_changed=True):
    """Сохраняет отметку об успешной индексации директории и обновляет индекс ресурсов модов."""
    try:
        conn = cache_db.get_connection()
        with cache_db._write_lock:
            with conn:
                conn.execute(
                    """
                    INSERT INTO index_meta (key, value, updated_at)
                    VALUES ('last_indexed_mods_dir', ?, ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at;
                    """,
                    (mods_dir, time.time())
                )
    except Exception:
        pass

    try:
        from ts4 import gameindex
        if mods_changed:
            gameindex.build_async(mods_dir, 'mods')
        else:
            gameindex.ensure_indexed_async(mods_dir, 'mods')
    except Exception:
        pass


def _extract_and_cache_thumbnail(pkg, rel_f, mtime, is_full=False, sub_index=None, target_key=None):
    """Быстрое извлечение и декодирование миниатюры файла в .cache/thumb без разбора мешей."""
    sub_str = str(sub_index) if sub_index is not None else 'None'
    lookup_key = f"{rel_f}|{sub_str}|None|None|{is_full}|False"
    
    cached = cache_db.get_cached_thumb_record(lookup_key, mtime)
    if cached and os.path.isfile(cached):
        return cached

    thumb_key = target_key
    if not thumb_key:
        for t_type in enums.THUMBNAIL_TYPES:
            for entry in pkg.by_type(t_type):
                thumb_key = entry.key
                break
            if thumb_key:
                break

    if not thumb_key:
        return None

    hash_str = hashlib.md5(f"{rel_f}_{thumb_key.as_tuple()}".encode()).hexdigest()
    cache_base = os.path.join(modinfo.THUMB_CACHE_DIR, hash_str + ('_full' if is_full else '_thumb'))

    existing = find_existing_thumb_cache(cache_base)
    if existing:
        cache_db.set_cached_thumb_record(lookup_key, mtime, existing)
        return existing

    cache_file = cache_base + '.webp'
    data, _ = modinfo.read_resource(pkg, thumb_key)
    if data:
        success, _, _ = decode_and_save_thumb_worker(data, cache_file, full_size=is_full)
        if success and os.path.isfile(cache_file):
            cache_db.set_cached_thumb_record(lookup_key, mtime, cache_file)
            return cache_file

    return None


def run_indexer(mods_dir, full=True):
    """Основной рабочий цикл индексатора с оптимизацией по дате изменения подпапок."""
    global STATE
    with STATE.lock:
        STATE.running = True
        STATE.finished = False
        STATE.error = None
        STATE.is_full = full
        STATE.processed = 0
        STATE.total = 0
        STATE.remaining = 0
        STATE.percent = 0.0
        STATE.thumbnails_generated = 0
        STATE.current_folder = "Проверка структуры папок..."
        STATE.current_file = ""

    try:
        if not mods_dir or not os.path.isdir(mods_dir):
            with STATE.lock:
                STATE.running = False
                STATE.finished = True
                STATE.percent = 100.0
            return

        # Загружаем закэшированные метки времени подпапок
        cached_dirs = {} if full else cache_db.get_dir_scan_meta_map()
        is_initial_indexing = len(cached_dirs) == 0

        # 1. Быстрый обход директорий и проверка mtime подпапок
        found_dirs = set()
        changed_dirs = []  # list of (dir_rel, root_path, cur_mtime)

        for root, dirs, files in os.walk(mods_dir):
            dirs[:] = [d for d in dirs if not d.startswith('.') and d not in ('node_modules', '__pycache__', 'venv', '.git')]
            dir_rel = os.path.relpath(root, mods_dir).replace('\\', '/')
            if dir_rel == '.':
                dir_rel = ''
            found_dirs.add(dir_rel)

            try:
                st = os.stat(root)
                cur_mtime = st.st_mtime
            except OSError:
                continue

            if not full and not is_initial_indexing and dir_rel in cached_dirs:
                saved_mtime, saved_count = cached_dirs[dir_rel]
                # Если дата изменения папки совпадает (до 1 мс), пропускаем ее файлы целиком!
                if abs(saved_mtime - cur_mtime) < 0.001:
                    continue

            changed_dirs.append((dir_rel, root, cur_mtime))

        # Очистка полностью удаленных с диска подпапок
        deleted_dirs = set(cached_dirs.keys()) - found_dirs
        if deleted_dirs:
            for del_dir in deleted_dirs:
                cache_db.delete_mod_summaries_prefix(del_dir)
            cache_db.delete_dir_scan_meta(list(deleted_dirs))

        # Если инкрементальный запуск и ни одна папка не менялась — мгновенное завершение!
        if not full and not is_initial_indexing and not changed_dirs and not deleted_dirs:
            mark_indexing_completed(mods_dir, mods_changed=False)
            with STATE.lock:
                STATE.running = False
                STATE.finished = True
                STATE.percent = 100.0
                STATE.processed = 0
                STATE.total = 0
                STATE.current_folder = "Все папки актуальны"
                STATE.current_file = ""
                STATE.last_completed_time = time.time()
            return

        # 2. Сбор файлов ТОЛЬКО из измененных/новых папок (или всех папок при full)
        file_list = []
        dir_records_to_save = []
        for dir_rel, root, cur_mtime in changed_dirs:
            try:
                folder_mod_files = []
                with os.scandir(root) as entries:
                    for entry in entries:
                        if entry.is_file() and entry.name.lower().endswith(VALID_EXTENSIONS):
                            try:
                                st = entry.stat()
                                rel_f = f"{dir_rel}/{entry.name}" if dir_rel else entry.name
                                folder_mod_files.append((rel_f, entry.path, st.st_mtime, st.st_size, entry.name))
                            except OSError:
                                continue
                
                file_list.extend(folder_mod_files)
                dir_records_to_save.append((dir_rel, cur_mtime, len(folder_mod_files)))

                # Для измененных папок проверяем удаленные внутри них файлы
                if not full and not is_initial_indexing:
                    prev_files = cache_db.get_direct_rel_paths_in_dir(dir_rel)
                    curr_rel_set = {f[0] for f in folder_mod_files}
                    removed_in_dir = [p for p in prev_files if p not in curr_rel_set]
                    if removed_in_dir:
                        cache_db.delete_mod_summaries_by_rel_paths(removed_in_dir)

            except OSError:
                continue

        total_count = len(file_list)
        with STATE.lock:
            STATE.total = total_count
            STATE.remaining = total_count
            STATE.processed = 0

        if total_count == 0:
            if dir_records_to_save:
                cache_db.save_dir_scan_meta_batch(dir_records_to_save)
            mark_indexing_completed(mods_dir, mods_changed=bool(deleted_dirs))
            with STATE.lock:
                STATE.running = False
                STATE.finished = True
                STATE.percent = 100.0
                STATE.current_folder = "Индексация завершена"
                STATE.current_file = ""
                STATE.last_completed_time = time.time()
            return

        # 3. Пакетная выборка уже существующих сводок для файлов
        query_entries = [(item[0], item[2], item[3]) for item in file_list]
        cached_summaries = cache_db.get_cached_summaries_batch(query_entries)

        new_summaries_batch = []
        known_rel_paths = set()

        for idx, (rel_f, full_f, mtime, size, fname) in enumerate(file_list):
            while is_user_active():
                time.sleep(0.1)

            if idx % 8 == 0:
                time.sleep(0.002)

            known_rel_paths.add(rel_f)
            summary = cached_summaries.get(rel_f)
            is_new_or_modified = (summary is None) or full

            if is_new_or_modified or (idx % 25 == 0) or (idx == total_count - 1):
                folder_name = os.path.dirname(rel_f).replace('\\', '/') or 'Mods'
                with STATE.lock:
                    STATE.current_folder = folder_name
                    STATE.current_file = fname
                    STATE.processed = idx + 1
                    STATE.remaining = total_count - (idx + 1)
                    STATE.percent = round(((idx + 1) / total_count) * 100, 1)

            if is_new_or_modified:
                try:
                    summary = modinfo.quick_summary(full_f, rel_f)
                    if summary:
                        new_summaries_batch.append((rel_f, full_f, mtime, size, summary.get('author', ''), summary))
                except Exception:
                    pass

            # Предварительная генерация превью (только для новых/измененных файлов или при полной индексации)
            if is_new_or_modified and summary and not summary.get('isScript') and not summary.get('isXml') and not summary.get('isStbl'):
                try:
                    pkg = open_package(full_f)
                    if pkg is not None:
                        # Извлекаем превью для миниатюр DBPF
                        thumb_entries = []
                        for t_type in enums.THUMBNAIL_TYPES:
                            thumb_entries.extend(pkg.by_type(t_type))
                        
                        if thumb_entries:
                            main_cf = _extract_and_cache_thumbnail(pkg, rel_f, mtime, target_key=thumb_entries[0].key)
                            if main_cf:
                                with STATE.lock:
                                    STATE.thumbnails_generated += 1
                            for te in thumb_entries[:30]:
                                inst_key = f"{rel_f}|None|None|{hex(te.instance)}|False|False"
                                if not cache_db.get_cached_thumb_record(inst_key, mtime):
                                    hash_str = hashlib.md5(f"{rel_f}_{te.key.as_tuple()}".encode()).hexdigest()
                                    cache_base = os.path.join(modinfo.THUMB_CACHE_DIR, hash_str + '_thumb')
                                    existing_cf = find_existing_thumb_cache(cache_base)
                                    if existing_cf:
                                        cache_db.set_cached_thumb_record(inst_key, mtime, existing_cf)
                                    else:
                                        cf = cache_base + '.webp'
                                        data = pkg.read(te)
                                        if data:
                                            succ, _, _ = decode_and_save_thumb_worker(data, cf)
                                            if succ:
                                                cache_db.set_cached_thumb_record(inst_key, mtime, cf)
                            main_cf = None
                            casp_entries = pkg.by_type(enums.TYPE_CASP)
                            for ce in casp_entries[:5]:
                                try:
                                    c_data = pkg.read(ce)
                                    if c_data:
                                        from ts4 import casp
                                        c_info = casp.parse_casp(c_data)
                                        if c_info and c_info.thumb_key:
                                            main_cf = _extract_and_cache_thumbnail(pkg, rel_f, mtime, target_key=c_info.thumb_key)
                                            if main_cf:
                                                with STATE.lock:
                                                    STATE.thumbnails_generated += 1
                                                break
                                except Exception:
                                    pass

                            if not main_cf:
                                try:
                                    from ts4 import localthumbcache
                                    cand_insts = [e.instance for e in pkg.entries if e.type in (enums.T_CASP, enums.T_COBJ, enums.T_OBJD)][:25]
                                    if cand_insts:
                                        ltc_e, ltc_p = localthumbcache.get_localthumbcache_manager().find_thumbnail_entry(cand_insts, mods_dir=mods_dir)
                                        if ltc_e and ltc_p:
                                            sub_str = 'None'
                                            lookup_key = f"{rel_f}|{sub_str}|None|None|False|False"
                                            hash_str = hashlib.md5(f"ltc_alpha_{ltc_e.key.as_tuple()}".encode()).hexdigest()
                                            cache_base = os.path.join(modinfo.THUMB_CACHE_DIR, hash_str + '_thumb')
                                            existing_cf = find_existing_thumb_cache(cache_base)
                                            if existing_cf:
                                                cache_db.set_cached_thumb_record(lookup_key, mtime, existing_cf)
                                            else:
                                                cf = cache_base + '.webp'
                                                raw = ltc_p.read(ltc_e)
                                                if raw:
                                                    succ, _, _ = decode_and_save_thumb_worker(raw, cf)
                                                    if succ:
                                                        cache_db.set_cached_thumb_record(lookup_key, mtime, cf)
                                                        with STATE.lock:
                                                            STATE.thumbnails_generated += 1
                                except Exception:
                                    pass
                except Exception:
                    pass

            if len(new_summaries_batch) >= 100:
                cache_db.set_cached_summaries_batch(new_summaries_batch)
                new_summaries_batch.clear()

        if new_summaries_batch:
            cache_db.set_cached_summaries_batch(new_summaries_batch)
            new_summaries_batch.clear()

        # 4. Сохраняем обновленные метрики проверенных директорий
        if dir_records_to_save:
            cache_db.save_dir_scan_meta_batch(dir_records_to_save)

        # 5. Очистка удаленных файлов (при полной индексации)
        if full or is_initial_indexing:
            try:
                conn = cache_db.get_connection()
                cur = conn.cursor()
                cur.execute("SELECT rel_path FROM mod_summaries")
                db_paths = [r['rel_path'] for r in cur.fetchall()]
                to_delete = [p for p in db_paths if p not in known_rel_paths]
                if to_delete:
                    cache_db.delete_mod_summaries_by_rel_paths(to_delete)
            except Exception:
                pass

        # 6. Завершение
        has_actual_changes = bool(new_summaries_batch or deleted_dirs) or full or is_initial_indexing
        mark_indexing_completed(mods_dir, mods_changed=has_actual_changes)
        with STATE.lock:
            STATE.running = False
            STATE.finished = True
            STATE.percent = 100.0
            STATE.current_folder = "Индексация успешно завершена"
            STATE.current_file = ""
            STATE.last_completed_time = time.time()

    except Exception as exc:
        with STATE.lock:
            STATE.running = False
            STATE.finished = True
            STATE.error = str(exc)


def start_indexing_async(mods_dir, full=True, force=False):
    """Запуск индексации в фоновом потоке."""
    global _index_thread
    with STATE.lock:
        if STATE.running and not force:
            return False

    # Если инкрементальный запуск без force, сначала проверяем, есть ли вообще изменения в папках
    if not full and not force:
        if not check_folders_have_changes(mods_dir):
            with STATE.lock:
                STATE.running = False
                STATE.finished = True
                STATE.percent = 100.0
                STATE.processed = 0
                STATE.total = 0
                STATE.current_folder = "Все папки актуальны"
                STATE.current_file = ""
                STATE.last_completed_time = time.time()
            return False

    _index_thread = threading.Thread(target=run_indexer, args=(mods_dir, full), daemon=True)
    _index_thread.start()
    return True

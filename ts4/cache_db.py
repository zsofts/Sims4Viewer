"""
ts4.cache_db — Персистентная база данных кэша метаданных модов (SQLite).
Обеспечивает мгновенный инкрементальный скан и быстрый возврат превью без повторного парсинга DBPF.
"""

import os
import json
import sqlite3
import time
import threading
from typing import Optional, Dict, Any, List, Tuple

from ts4.paths import CACHE_ROOT
DB_PATH = os.path.join(CACHE_ROOT, 'metadata.db')

_local = threading.local()
_write_lock = threading.Lock()
_all_conns = set()
_all_conns_lock = threading.Lock()

# ОЗУ-кэш распарсенных сводок модов для мгновенного переключения папок без json.loads() и SQL-запросов
_ram_summaries_lock = threading.RLock()
_ram_summaries_by_rel: Dict[str, Dict[str, Any]] = {}
_ram_summaries_loaded = False
_loaded_branch_roots: set = set()

_missing_tex_ram_lock = threading.Lock()
_missing_tex_ram: Dict[str, Tuple[float, int, bool]] = {}


def _invalidate_ram_summaries():
    global _ram_summaries_loaded
    with _ram_summaries_lock:
        _ram_summaries_by_rel.clear()
        _loaded_branch_roots.clear()
        _ram_summaries_loaded = False


def _ensure_ram_summaries_loaded(target_rel_root: Optional[str] = None):
    """
    Ленивая загрузка сводок из SQLite в память.
    Если передан target_rel_root (например, 'Clothing/Dresses'), загружает только
    сводки для этой ветки папок, экономя сотни мегабайт RAM.
    Если target_rel_root не передан или равен '', загружает всю базу (если еще не загружена).
    """
    global _ram_summaries_loaded
    with _ram_summaries_lock:
        if _ram_summaries_loaded:
            return

        branch_key = (target_rel_root or '').strip().replace('\\', '/').strip('/')
        if branch_key == '':
            query = "SELECT rel_path, summary_json FROM mod_summaries;"
            params = ()
        else:
            if branch_key in _loaded_branch_roots:
                return
            query = "SELECT rel_path, summary_json FROM mod_summaries WHERE rel_path = ? OR rel_path LIKE ?;"
            params = (branch_key, branch_key + '/%')

        try:
            conn = get_connection()
            cur = conn.cursor()
            cur.execute(query, params)
            loaded = {}
            for row in cur.fetchall():
                rp = row['rel_path']
                sj = row['summary_json']
                if rp and sj:
                    try:
                        val = json.loads(sj)
                        if 'isWWAnimation' in val:
                            if val.get('isPosePack') and ('ww' in rp.lower() or 'wicked' in rp.lower()):
                                continue
                            if val.get('isMerged') and not val.get('subPackageCount'):
                                continue
                            if val.get('isWWAnimation'):
                                val['isPosePack'] = False
                                if not val.get('isMerged'):
                                    val['isObject'] = False
                        loaded[rp] = val
                    except Exception:
                        pass
            _ram_summaries_by_rel.update(loaded)
            if branch_key == '':
                _ram_summaries_loaded = True
                _loaded_branch_roots.add('')
            else:
                _loaded_branch_roots.add(branch_key)
        except Exception:
            pass


def _safe_json_dumps(obj):
    """Безопасная сериализация JSON с автоматическим преобразованием множеств в списки."""
    return json.dumps(
        obj,
        ensure_ascii=False,
        default=lambda o: sorted(list(o), key=str) if isinstance(o, (set, frozenset)) else str(o)
    )


def _ensure_schema_on_conn(conn):
    """Создает таблицы и индексы на переданном подключении SQLite."""
    with conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS meta_info (
                key TEXT PRIMARY KEY,
                val TEXT
            );
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS mod_summaries (
                rel_path TEXT PRIMARY KEY,
                full_path TEXT,
                mtime REAL,
                size INTEGER,
                author TEXT,
                summary_json TEXT,
                last_scanned REAL
            );
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_summaries_mtime ON mod_summaries(rel_path, mtime, size);")

        cur = conn.cursor()
        cur.execute("SELECT val FROM meta_info WHERE key = 'cache_version'")
        row = cur.fetchone()
        if not row or row['val'] != CURRENT_CACHE_VERSION:
            conn.execute("DROP TABLE IF EXISTS package_details;")
            conn.execute("DROP TABLE IF EXISTS thumb_lookup;")
            try:
                conn.execute("DELETE FROM mod_summaries WHERE summary_json LIKE '%\"isWWAnimation\": true%' OR summary_json LIKE '%\"isMerged\": true%' OR (lower(rel_path) LIKE '%ww%' OR lower(rel_path) LIKE '%wicked%');")
                conn.execute("DELETE FROM mod_summaries WHERE (lower(rel_path) LIKE '%ww%' OR lower(rel_path) LIKE '%wicked%') AND summary_json LIKE '%\"isPosePack\": true%';")
                conn.execute("DELETE FROM mod_summaries WHERE summary_json LIKE '%\"isMerged\": true%' AND summary_json NOT LIKE '%\"subPackageCount\"%';")
            except Exception:
                pass
            _invalidate_ram_summaries()
            conn.execute("INSERT OR REPLACE INTO meta_info (key, val) VALUES ('cache_version', ?);", (CURRENT_CACHE_VERSION,))

        conn.execute("""
            CREATE TABLE IF NOT EXISTS package_details (
                rel_path TEXT PRIMARY KEY,
                mtime REAL,
                size INTEGER,
                info_json TEXT,
                last_scanned REAL
            );
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_details_mtime ON package_details(rel_path, mtime, size);")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS thumb_lookup (
                lookup_key TEXT PRIMARY KEY,
                mtime REAL,
                cache_file TEXT,
                created_at REAL
            );
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS catalog_index (
                rel_path TEXT PRIMARY KEY,
                mtime REAL,
                size INTEGER,
                items_json TEXT,
                last_scanned REAL
            );
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_catalog_mtime ON catalog_index(rel_path, mtime, size);")

        cur.execute("SELECT val FROM meta_info WHERE key = 'catalog_schema_version'")
        cat_ver_row = cur.fetchone()
        if not cat_ver_row or cat_ver_row['val'] != '6':
            conn.execute("DELETE FROM catalog_index;")
            conn.execute("INSERT OR REPLACE INTO meta_info (key, val) VALUES ('catalog_schema_version', '6');")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS tray_items_cache (
                instance_hex TEXT PRIMARY KEY,
                mtime REAL,
                file_size INTEGER,
                data_json TEXT
            );
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tray_mtime ON tray_items_cache(instance_hex, mtime);")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS household_full_cache (
                instance_hex TEXT PRIMARY KEY,
                tray_mtime REAL,
                data_json TEXT
            );
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_hh_full_mtime ON household_full_cache(instance_hex, tray_mtime);")
        cur.execute("SELECT val FROM meta_info WHERE key = 'hh_cache_version'")
        hh_ver_row = cur.fetchone()
        if not hh_ver_row or hh_ver_row['val'] != '7':
            conn.execute("DELETE FROM household_full_cache;")
            conn.execute("INSERT OR REPLACE INTO meta_info (key, val) VALUES ('hh_cache_version', '7');")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS lot_full_cache (
                instance_hex TEXT PRIMARY KEY,
                tray_mtime REAL,
                data_json TEXT
            );
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_lot_full_mtime ON lot_full_cache(instance_hex, tray_mtime);")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS tray_favorites (
                item_id TEXT PRIMARY KEY,
                item_type TEXT,
                created_at REAL
            );
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tray_fav_type ON tray_favorites(item_type);")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS folders_tree_cache (
                mods_dir TEXT PRIMARY KEY,
                tree_json TEXT,
                dir_counts_json TEXT,
                dir_disabled_json TEXT,
                updated_at REAL
            );
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS dir_scan_meta (
                dir_rel TEXT PRIMARY KEY,
                mtime REAL,
                file_count INTEGER,
                last_scanned REAL
            );
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS bb_index (
                instance_hex TEXT,
                rel_path TEXT,
                file_size INTEGER,
                mtime REAL,
                sub_name TEXT
            );
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_bb_hex ON bb_index(instance_hex);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_bb_rel ON bb_index(rel_path);")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS bb_scanned_files (
                rel_path TEXT PRIMARY KEY,
                mtime REAL
            );
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS bb_merge_manifests (
                rel_path TEXT PRIMARY KEY,
                mtime REAL,
                sub_names_json TEXT
            );
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_bb_mm_rel ON bb_merge_manifests(rel_path);")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS saves_full_cache (
                save_path TEXT PRIMARY KEY,
                mtime REAL,
                file_size INTEGER,
                data_json TEXT,
                textures_json TEXT,
                updated_at REAL
            );
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_saves_cache_lookup ON saves_full_cache(save_path, mtime, file_size);")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS modcheck_pkg_cache (
                rel_path TEXT PRIMARY KEY,
                mtime REAL,
                size INTEGER,
                is_corrupt INTEGER,
                is_merged INTEGER,
                is_non_ts4 INTEGER,
                error_msg TEXT,
                submods_json TEXT,
                casp_json TEXT,
                objd_json TEXT,
                resources_json TEXT,
                last_scanned REAL
            );
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_modcheck_lookup ON modcheck_pkg_cache(rel_path, mtime, size);")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS modcheck_last_scan (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                last_scanned REAL,
                total_files INTEGER,
                merged_packages_count INTEGER,
                merged_submods_count INTEGER,
                stats_json TEXT,
                issues_json TEXT
            );
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS polyscan_pkg_cache (
                rel_path TEXT PRIMARY KEY,
                mtime REAL,
                size INTEGER,
                is_merged INTEGER,
                submods_count INTEGER,
                items_json TEXT,
                last_scanned REAL
            );
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_polyscan_lookup ON polyscan_pkg_cache(rel_path, mtime, size);")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS polyscan_last_scan (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                last_scanned REAL,
                total_files INTEGER,
                merged_packages_count INTEGER,
                merged_submods_count INTEGER,
                stats_json TEXT,
                items_json TEXT
            );
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS overrides_pkg_cache (
                rel_path TEXT PRIMARY KEY,
                mtime REAL,
                size INTEGER,
                game_idx_sig TEXT,
                is_merged INTEGER,
                submods_count INTEGER,
                items_json TEXT,
                last_scanned REAL
            );
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_overrides_lookup ON overrides_pkg_cache(rel_path, mtime, size);")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS overrides_last_scan (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                last_scanned REAL,
                total_files INTEGER,
                merged_packages_count INTEGER,
                merged_submods_count INTEGER,
                game_index_ready INTEGER,
                stats_json TEXT,
                items_json TEXT
            );
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS ww_props_cache (
                prop_id TEXT PRIMARY KEY,
                name_en TEXT,
                name_ru TEXT,
                icon TEXT,
                package_name TEXT,
                package_path TEXT,
                source TEXT
            );
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_ww_props_id ON ww_props_cache(prop_id);")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS ww_scanned_prop_packages (
                pkg_path TEXT PRIMARY KEY,
                mtime REAL,
                size INTEGER
            );
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS missing_tex_cache (
                rel_path TEXT PRIMARY KEY,
                mtime REAL,
                size INTEGER,
                has_missing INTEGER,
                checked_at REAL
            );
        """)



_schema_checked = False


def get_connection():
    """Потокобезопасное подключение к SQLite с WAL-режимом и memory-mapped I/O."""
    global _schema_checked
    if not hasattr(_local, 'conn') or _local.conn is None:
        need_schema = (not _schema_checked) or (not os.path.exists(DB_PATH)) or os.path.getsize(DB_PATH) <= 4096
        os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
        conn = sqlite3.connect(DB_PATH, timeout=45.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        with conn:
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute("PRAGMA synchronous = NORMAL;")
            conn.execute("PRAGMA cache_size = -64000;")  # 64MB RAM cache
            conn.execute("PRAGMA temp_store = MEMORY;")
            conn.execute("PRAGMA mmap_size = 268435456;")  # 256MB memory-mapped I/O
            conn.execute("PRAGMA busy_timeout = 10000;")
        _local.conn = conn
        with _all_conns_lock:
            _all_conns.add(conn)
        if need_schema:
            try:
                _ensure_schema_on_conn(conn)
                _schema_checked = True
            except Exception:
                pass
    return _local.conn


def close_connections(all_threads=False):
    """Закрытие активных подключений SQLite для текущего потока или всех потоков."""
    global _local
    if hasattr(_local, 'conn') and _local.conn is not None:
        try:
            with _all_conns_lock:
                _all_conns.discard(_local.conn)
            _local.conn.close()
        except Exception:
            pass
        _local.conn = None

    if all_threads:
        with _all_conns_lock:
            for conn in list(_all_conns):
                try:
                    conn.close()
                except Exception:
                    pass
            _all_conns.clear()
        import gc
        gc.collect()


CURRENT_CACHE_VERSION = '0.814'


def init_db():
    """Создание таблиц и индексов при инициализации с проверкой версии схемы."""
    conn = get_connection()
    with _write_lock:
        _ensure_schema_on_conn(conn)


def clear_all_db_caches():
    """Полная очистка всех таблиц кэша в SQLite со сжатием и сбросом размера файла (VACUUM)."""
    global _schema_checked
    _schema_checked = False
    _invalidate_ram_summaries()
    with _missing_tex_ram_lock:
        _missing_tex_ram.clear()
    with _write_lock:
        # 1. Закрываем все соединения во всех потоках
        with _all_conns_lock:
            for c in list(_all_conns):
                try:
                    c.close()
                except Exception:
                    pass
            _all_conns.clear()
        if hasattr(_local, 'conn') and _local.conn is not None:
            try:
                _local.conn.close()
            except Exception:
                pass
            _local.conn = None

        # 2. Пытаемся физически удалить файл metadata.db (и его -wal / -shm), чтобы гарантировать чистую БД
        removed_physically = False
        if DB_PATH and os.path.exists(DB_PATH):
            try:
                os.unlink(DB_PATH)
                removed_physically = True
            except Exception:
                pass
            for ext in ('-wal', '-shm'):
                extra = DB_PATH + ext
                if os.path.exists(extra):
                    try:
                        os.unlink(extra)
                    except Exception:
                        pass

        # 3. Если файл удерживался другим процессом и удалить не вышло — очищаем все таблицы, делаем VACUUM и TRUNCATE WAL
        if not removed_physically and DB_PATH and os.path.exists(DB_PATH):
            try:
                conn = sqlite3.connect(DB_PATH, timeout=30.0, check_same_thread=False)
                conn.isolation_level = None
                try:
                    cur = conn.cursor()
                    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%';")
                    tables = [row[0] for row in cur.fetchall()]
                    for t in tables:
                        try:
                            cur.execute(f'DROP TABLE IF EXISTS "{t}";')
                        except Exception:
                            try:
                                cur.execute(f'DELETE FROM "{t}";')
                            except Exception:
                                pass
                    try:
                        cur.execute("VACUUM;")
                    except Exception:
                        pass
                    try:
                        cur.execute("PRAGMA wal_checkpoint(TRUNCATE);")
                    except Exception:
                        pass
                finally:
                    conn.close()
            except Exception as e:
                print(f"[cache_db] Error clearing db caches: {e}")

    # 4. Пересоздаем чистую структуру базы данных только если файл остался на диске (не был удален физически)
    if not removed_physically and DB_PATH and os.path.exists(DB_PATH):
        try:
            init_db()
        except Exception:
            pass


def _wipe_and_vacuum_db_file(db_file: str):
    """Очищает все таблицы и сжимает произвольный SQLite файл БД (или удаляет его)."""
    if not db_file or not os.path.exists(db_file):
        return
    try:
        os.unlink(db_file)
        for ext in ('-wal', '-shm'):
            extra = db_file + ext
            if os.path.exists(extra):
                try:
                    os.unlink(extra)
                except Exception:
                    pass
        return
    except Exception:
        pass
    try:
        conn = sqlite3.connect(db_file, timeout=15.0)
        conn.isolation_level = None
        cur = conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%';")
        tables = [r[0] for r in cur.fetchall()]
        for t in tables:
            try:
                cur.execute(f'DROP TABLE IF EXISTS "{t}";')
            except Exception:
                try:
                    cur.execute(f'DELETE FROM "{t}";')
                except Exception:
                    pass
        try:
            cur.execute("VACUUM;")
        except Exception:
            pass
        try:
            cur.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        except Exception:
            pass
        conn.close()
    except Exception as e:
        print(f"[cache_db] Error wiping db {db_file}: {e}")


def clear_all_candidate_databases():
    """Очищает и сжимает все найденные базы данных metadata.db (активную и в альтернативных путях AppData/BASE_DIR)."""
    # 1. Сначала очищаем активную базу
    clear_all_db_caches()
    # 2. Очищаем все остальные найденные файлы metadata.db
    for db_path in _get_all_candidate_db_paths():
        if os.path.exists(db_path) and os.path.normpath(db_path) != os.path.normpath(DB_PATH):
            _wipe_and_vacuum_db_file(db_path)


# --- Операции со сводками (Quick Summaries) ---

def get_cached_summary(rel_path, mtime, size):
    """Быстрое получение закэшированной сводки одного файла."""
    try:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute(
            "SELECT summary_json FROM mod_summaries WHERE rel_path = ? AND mtime = ? AND size = ?",
            (rel_path, mtime, size)
        )
        row = cur.fetchone()
        if row and row['summary_json']:
            val = json.loads(row['summary_json'])
            if 'isWWAnimation' in val:
                if val.get('isPosePack') and ('ww' in rel_path.lower() or 'wicked' in rel_path.lower()):
                    return None
                if val.get('isMerged') and not val.get('subPackageCount'):
                    return None
                if val.get('isWWAnimation'):
                    val['isPosePack'] = False
                    if not val.get('isMerged'):
                        val['isObject'] = False
                return val
    except Exception:
        pass
    return None


def set_cached_summary(rel_path, full_path, mtime, size, summary_dict):
    """Сохранение сводки одного файла."""
    try:
        with _ram_summaries_lock:
            if _ram_summaries_loaded and rel_path and summary_dict:
                _ram_summaries_by_rel[rel_path] = summary_dict
        data_str = json.dumps(summary_dict, ensure_ascii=False)
        author = summary_dict.get('author', '')
        now = time.time()
        conn = get_connection()
        with _write_lock:
            with conn:
                conn.execute(
                    """
                    INSERT INTO mod_summaries (rel_path, full_path, mtime, size, author, summary_json, last_scanned)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(rel_path) DO UPDATE SET
                        full_path = excluded.full_path,
                        mtime = excluded.mtime,
                        size = excluded.size,
                        author = excluded.author,
                        summary_json = excluded.summary_json,
                        last_scanned = excluded.last_scanned;
                    """,
                    (rel_path, full_path, mtime, size, author, data_str, now)
                )
    except Exception:
        pass


def get_cached_summaries_batch(file_entries):
    """
    Пакетная выборка сводок для списка файлов.
    file_entries: список кортежей (rel_path, mtime, size)
    Возвращает dict: {rel_path: summary_dict}
    """
    if not file_entries:
        return {}
    results = {}
    try:
        conn = get_connection()
        # Разбиваем на порции по 500 для SQLite IN-clause
        chunk_size = 500
        for i in range(0, len(file_entries), chunk_size):
            chunk = file_entries[i:i + chunk_size]
            rel_paths = [e[0] for e in chunk]
            placeholders = ','.join(['?'] * len(rel_paths))
            cur = conn.cursor()
            cur.execute(
                f"SELECT rel_path, mtime, size, summary_json FROM mod_summaries WHERE rel_path IN ({placeholders})",
                rel_paths
            )
            # Сопоставляем mtime и size для проверки актуальности
            entry_map = {e[0]: (e[1], e[2]) for e in chunk}
            for row in cur.fetchall():
                rp = row['rel_path']
                expected = entry_map.get(rp)
                if expected and abs(row['mtime'] - expected[0]) < 0.001 and row['size'] == expected[1]:
                    if row['summary_json']:
                        try:
                            val = json.loads(row['summary_json'])
                            if 'isWWAnimation' in val:
                                if val.get('isPosePack') and ('ww' in rp.lower() or 'wicked' in rp.lower()):
                                    continue
                                if val.get('isMerged') and not val.get('subPackageCount'):
                                    continue
                                if val.get('isWWAnimation'):
                                    val['isPosePack'] = False
                                    if not val.get('isMerged'):
                                        val['isObject'] = False
                                results[rp] = val
                        except Exception:
                            pass
    except Exception:
        pass
    return results


def set_cached_summaries_batch(batch_items):
    """
    Пакетная запись новых/обновленных сводок в одной транзакции.
    batch_items: список кортежей (rel_path, full_path, mtime, size, author, summary_dict)
    """
    if not batch_items:
        return
    try:
        with _ram_summaries_lock:
            if _ram_summaries_loaded:
                for item in batch_items:
                    if item[0] and item[5]:
                        _ram_summaries_by_rel[item[0]] = item[5]
        now = time.time()
        rows = [
            (item[0], item[1], item[2], item[3], item[4], json.dumps(item[5], ensure_ascii=False), now)
            for item in batch_items
        ]
        conn = get_connection()
        with _write_lock:
            with conn:
                conn.executemany(
                    """
                    INSERT INTO mod_summaries (rel_path, full_path, mtime, size, author, summary_json, last_scanned)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(rel_path) DO UPDATE SET
                        full_path = excluded.full_path,
                        mtime = excluded.mtime,
                        size = excluded.size,
                        author = excluded.author,
                        summary_json = excluded.summary_json,
                        last_scanned = excluded.last_scanned;
                    """,
                    rows
                )
    except Exception:
        pass


# --- Операции со сканированием директорий (Subfolder MTime Optimization) ---

def get_dir_scan_meta_map():
    """Возвращает словарь {dir_rel: (mtime, file_count)} для всех просканированных подпапок."""
    try:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute("SELECT dir_rel, mtime, file_count FROM dir_scan_meta")
        return {row['dir_rel']: (row['mtime'], row['file_count']) for row in cur.fetchall()}
    except Exception:
        return {}


def save_dir_scan_meta_batch(entries):
    """
    Пакетная запись/обновление метаданных просканированных директорий.
    entries: список кортежей (dir_rel, mtime, file_count)
    """
    if not entries:
        return
    try:
        now = time.time()
        rows = [(e[0], e[1], e[2], now) for e in entries]
        conn = get_connection()
        with _write_lock:
            with conn:
                conn.executemany(
                    """
                    INSERT INTO dir_scan_meta (dir_rel, mtime, file_count, last_scanned)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(dir_rel) DO UPDATE SET
                        mtime = excluded.mtime,
                        file_count = excluded.file_count,
                        last_scanned = excluded.last_scanned;
                    """,
                    rows
                )
    except Exception:
        pass


def delete_dir_scan_meta(dir_rels):
    """Удаление метаданных удаленных директорий."""
    if not dir_rels:
        return
    try:
        conn = get_connection()
        with _write_lock:
            with conn:
                for chunk_i in range(0, len(dir_rels), 500):
                    del_chunk = dir_rels[chunk_i:chunk_i + 500]
                    ph = ','.join(['?'] * len(del_chunk))
                    conn.execute(f"DELETE FROM dir_scan_meta WHERE dir_rel IN ({ph})", del_chunk)
    except Exception:
        pass


def clear_dir_scan_meta():
    """Полная очистка метаданных всех директорий."""
    try:
        conn = get_connection()
        with _write_lock:
            with conn:
                conn.execute("DELETE FROM dir_scan_meta;")
    except Exception:
        pass


def get_direct_rel_paths_in_dir(dir_rel):
    """Возвращает список относительных путей файлов, находящихся непосредственно в dir_rel (без вложенных подпапок)."""
    try:
        conn = get_connection()
        cur = conn.cursor()
        if not dir_rel:
            cur.execute("SELECT rel_path FROM mod_summaries WHERE rel_path NOT LIKE ?", ('%/%',))
        else:
            prefix = dir_rel.rstrip('/') + '/'
            cur.execute(
                "SELECT rel_path FROM mod_summaries WHERE rel_path LIKE ? AND rel_path NOT LIKE ?",
                (prefix + '%', prefix + '%/%')
            )
        return [row['rel_path'] for row in cur.fetchall()]
    except Exception:
        return []


def delete_mod_summaries_prefix(dir_rel):
    """Удаляет все записи файлов из mod_summaries и package_details при удалении всей директории."""
    if not dir_rel:
        return
    try:
        prefix = dir_rel.rstrip('/') + '/'
        with _ram_summaries_lock:
            if _ram_summaries_loaded:
                to_rem = [k for k in _ram_summaries_by_rel if k.startswith(prefix)]
                for k in to_rem:
                    _ram_summaries_by_rel.pop(k, None)
        conn = get_connection()
        with _write_lock:
            with conn:
                conn.execute("DELETE FROM mod_summaries WHERE rel_path LIKE ?", (prefix + '%',))
                conn.execute("DELETE FROM package_details WHERE rel_path LIKE ?", (prefix + '%',))
    except Exception:
        pass


def delete_mod_summaries_by_rel_paths(rel_paths):
    """Удаление списка файлов из mod_summaries и package_details."""
    if not rel_paths:
        return
    try:
        with _ram_summaries_lock:
            if _ram_summaries_loaded:
                for rp in rel_paths:
                    _ram_summaries_by_rel.pop(rp, None)
        conn = get_connection()
        with _write_lock:
            with conn:
                for chunk_i in range(0, len(rel_paths), 500):
                    del_chunk = rel_paths[chunk_i:chunk_i + 500]
                    ph = ','.join(['?'] * len(del_chunk))
                    conn.execute(f"DELETE FROM mod_summaries WHERE rel_path IN ({ph})", del_chunk)
                    conn.execute(f"DELETE FROM package_details WHERE rel_path IN ({ph})", del_chunk)
    except Exception:
        pass


# --- Операции с PackageInfo (Детальная информация / Merge Data) ---

def get_cached_package_info(rel_path, mtime, size):
    """Получение закэшированного JSON полного PackageInfo."""
    try:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute(
            "SELECT info_json FROM package_details WHERE rel_path = ? AND mtime = ? AND size = ?",
            (rel_path, mtime, size)
        )
        row = cur.fetchone()
        if row and row['info_json']:
            data = json.loads(row['info_json'])
            # Integrity check: if package has WW animations and is merged, ensure mergeData has the WW animation submod
            if data.get('isMerged') and data.get('isWWAnimation'):
                mdata = data.get('mergeData') or []
                if not any(s.get('isWWAnimation') or s.get('modType') == 'ww_anim' for s in mdata):
                    return None
            return data
    except Exception:
        pass
    return None


def set_cached_package_info(rel_path, mtime, size, info_dict):
    """Сохранение JSON полного PackageInfo в базу."""
    try:
        data_str = _safe_json_dumps(info_dict)
        now = time.time()
        conn = get_connection()
        with _write_lock:
            with conn:
                conn.execute(
                    """
                    INSERT INTO package_details (rel_path, mtime, size, info_json, last_scanned)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(rel_path) DO UPDATE SET
                        mtime = excluded.mtime,
                        size = excluded.size,
                        info_json = excluded.info_json,
                        last_scanned = excluded.last_scanned;
                    """,
                    (rel_path, mtime, size, data_str, now)
                )
    except Exception:
        pass


# --- Операции с маппингом превью (Thumbnails) ---

def get_cached_thumb_record(lookup_key, mtime):
    """Быстрый поиск готового файла превью на диске."""
    try:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute(
            "SELECT cache_file FROM thumb_lookup WHERE lookup_key = ? AND mtime = ?",
            (lookup_key, mtime)
        )
        row = cur.fetchone()
        if row and row['cache_file']:
            cf = row['cache_file']
            if os.path.isfile(cf):
                return cf
    except Exception:
        pass
    return None


def set_cached_thumb_record(lookup_key, mtime, cache_file):
    """Сохранение пути к файлу превью."""
    try:
        now = time.time()
        conn = get_connection()
        with _write_lock:
            with conn:
                conn.execute(
                    """
                    INSERT INTO thumb_lookup (lookup_key, mtime, cache_file, created_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(lookup_key) DO UPDATE SET
                        mtime = excluded.mtime,
                        cache_file = excluded.cache_file,
                        created_at = excluded.created_at;
                    """,
                    (lookup_key, mtime, cache_file, now)
                )
    except Exception:
        pass


def invalidate_cache(path_or_rel):
    """Удаление записей о файле из SQLite кэша и дискового кэша миниатюр."""
    if not path_or_rel:
        return
    try:
        norm_slash = path_or_rel.replace('\\', '/')
        norm_bslash = path_or_rel.replace('/', '\\')
        base = os.path.basename(path_or_rel)

        conn = get_connection()
        with _write_lock:
            with conn:
                # 1. Находим и удаляем файлы миниатюр с диска
                cur = conn.cursor()
                cur.execute(
                    """
                    SELECT cache_file FROM thumb_lookup
                    WHERE lookup_key LIKE ? OR lookup_key LIKE ? OR lookup_key LIKE ? OR lookup_key LIKE ?
                    """,
                    (f"%{norm_slash}%", f"%{norm_bslash}%", f"%{base}%", f"%{path_or_rel}%")
                )
                for row in cur.fetchall():
                    if row and row['cache_file']:
                        cf = row['cache_file']
                        try:
                            if os.path.isfile(cf):
                                os.remove(cf)
                        except Exception:
                            pass

                # 2. Удаляем записи из таблиц базы данных
                conn.execute(
                    "DELETE FROM mod_summaries WHERE rel_path = ? OR rel_path = ? OR full_path = ? OR rel_path LIKE ?",
                    (norm_slash, norm_bslash, path_or_rel, f"%{base}")
                )
                conn.execute(
                    "DELETE FROM package_details WHERE rel_path = ? OR rel_path = ? OR rel_path LIKE ?",
                    (norm_slash, norm_bslash, f"%{base}")
                )
                conn.execute(
                    "DELETE FROM thumb_lookup WHERE lookup_key LIKE ? OR lookup_key LIKE ? OR lookup_key LIKE ?",
                    (f"%{norm_slash}%", f"%{norm_bslash}%", f"%{base}%")
                )
        with _ram_summaries_lock:
            if _ram_summaries_loaded:
                _ram_summaries_by_rel.pop(norm_slash, None)
                _ram_summaries_by_rel.pop(norm_bslash, None)
                to_rem = [k for k in _ram_summaries_by_rel if k.endswith(base)]
                for k in to_rem:
                    _ram_summaries_by_rel.pop(k, None)
    except Exception:
        pass


# --- Инкрементальное сканирование папок ---

VALID_EXTENSIONS = ('.package', '.packageoff', '.ts4script', '.ts4scriptoff')

def is_mod_file(filename):
    return filename.lower().endswith(VALID_EXTENSIONS)


def scan_folder_incrementally(target_dir, current_mods_dir, quick_summary_fn):
    """
    Сверхбыстрое инкрементальное сканирование директории с оптимизацией по mtime подпапок (dir_scan_meta):
    1. Проверяет только mtime подпапок (без os.stat на каждый из 30 000+ файлов).
    2. Если подпапки не менялись и все файлы есть в ОЗУ/SQLite кэше — возвращает готовые сводки за миллисекунды.
    3. Если изменились отдельные подпапки — делает os.stat и парсит ТОЛЬКО файлы внутри измененных подпапок.
    """
    try:
        target_rel_root = os.path.relpath(target_dir, current_mods_dir).replace('\\', '/')
        if target_rel_root == '.':
            target_rel_root = ''
        is_inside_mods = not target_rel_root.startswith('..')
    except ValueError:
        target_rel_root = ''
        is_inside_mods = False

    _ensure_ram_summaries_loaded(target_rel_root if is_inside_mods else '')
    cached_dirs = get_dir_scan_meta_map()

    unchanged_rel_paths = []
    changed_file_list = []
    dir_records_to_save = []
    found_dirs = set()

    with _ram_summaries_lock:
        ram_snapshot = dict(_ram_summaries_by_rel)

    for root, dirs, files in os.walk(target_dir):
        dirs[:] = [d for d in dirs if not d.startswith('.') and d not in ('node_modules', '__pycache__', 'venv', '.git')]
        mod_files = [f for f in files if is_mod_file(f)]

        if is_inside_mods:
            try:
                dir_rel = os.path.relpath(root, current_mods_dir).replace('\\', '/')
                if dir_rel == '.':
                    dir_rel = ''
            except ValueError:
                dir_rel = None
        else:
            dir_rel = None

        if dir_rel is not None:
            found_dirs.add(dir_rel)
            try:
                cur_dir_mtime = os.stat(root).st_mtime
            except OSError:
                cur_dir_mtime = 0

            saved_meta = cached_dirs.get(dir_rel)
            if saved_meta is not None:
                saved_mtime, saved_count = saved_meta
                if abs(saved_mtime - cur_dir_mtime) < 0.001 and saved_count == len(mod_files):
                    rel_list = [(f"{dir_rel}/{f}" if dir_rel else f) for f in mod_files]
                    if all(rp in ram_snapshot for rp in rel_list):
                        unchanged_rel_paths.extend(rel_list)
                        continue

            # Папка новая, изменилась её дата модификации или в кэше не хватает какого-то файла
            folder_entries = []
            for f in mod_files:
                full_f = os.path.join(root, f)
                try:
                    st = os.stat(full_f)
                    mtime = st.st_mtime
                    size = st.st_size
                except OSError:
                    continue
                rel_f = f"{dir_rel}/{f}" if dir_rel else f
                folder_entries.append((rel_f, full_f, mtime, size, f))

            changed_file_list.extend(folder_entries)
            dir_records_to_save.append((dir_rel, cur_dir_mtime, len(folder_entries)))

            if saved_meta is not None:
                prev_files = get_direct_rel_paths_in_dir(dir_rel)
                curr_rel_set = {e[0] for e in folder_entries}
                removed_in_dir = [p for p in prev_files if p not in curr_rel_set]
                if removed_in_dir:
                    delete_mod_summaries_by_rel_paths(removed_in_dir)
        else:
            for f in mod_files:
                full_f = os.path.join(root, f)
                try:
                    st = os.stat(full_f)
                    mtime = st.st_mtime
                    size = st.st_size
                except OSError:
                    continue
                try:
                    rel_f = os.path.relpath(full_f, target_dir).replace('\\', '/')
                except ValueError:
                    rel_f = full_f.replace('\\', '/')
                changed_file_list.append((rel_f, full_f, mtime, size, f))

    # Проверяем удаленные подпапки внутри просматриваемой ветки
    if is_inside_mods and cached_dirs:
        if target_rel_root == '':
            expected_dirs = set(cached_dirs.keys())
        else:
            prefix = target_rel_root + '/'
            expected_dirs = {d for d in cached_dirs.keys() if d == target_rel_root or d.startswith(prefix)}
        deleted_dirs = expected_dirs - found_dirs
        if deleted_dirs:
            for del_dir in deleted_dirs:
                delete_mod_summaries_prefix(del_dir)
            delete_dir_scan_meta(list(deleted_dirs))

    results = []
    for rp in unchanged_rel_paths:
        s = ram_snapshot.get(rp)
        if s:
            results.append(s)

    if changed_file_list:
        query_entries = [(item[0], item[2], item[3]) for item in changed_file_list]
        cached_map = get_cached_summaries_batch(query_entries)

        to_parse = []
        for rel_f, full_f, mtime, size, fname in changed_file_list:
            if rel_f in cached_map:
                s = cached_map[rel_f]
                results.append(s)
                with _ram_summaries_lock:
                    _ram_summaries_by_rel[rel_f] = s
            else:
                to_parse.append((rel_f, full_f, mtime, size, fname))

        if to_parse:
            new_batch = []
            for rel_f, full_f, mtime, size, fname in to_parse:
                try:
                    summary = quick_summary_fn(full_f, rel_f)
                    if summary:
                        results.append(summary)
                        author = summary.get('author', '')
                        new_batch.append((rel_f, full_f, mtime, size, author, summary))
                except Exception:
                    pass
            if new_batch:
                set_cached_summaries_batch(new_batch)

    if dir_records_to_save:
        save_dir_scan_meta_batch(dir_records_to_save)

    # Синхронизация флага isDisabled со статусом расширения файла и сортировка по имени
    for r in results:
        rp = r.get('relPath') or r.get('name') or ''
        is_dis = rp.lower().endswith(('.packageoff', '.ts4scriptoff'))
        r['isDisabled'] = is_dis
        r['is_disabled'] = is_dis
    results.sort(key=lambda x: x.get('name', '').lower())
    return results


# --- Операции с кэшем Tray файлов ---

def get_tray_folder_meta(tray_dir):
    """
    Возвращает сохраненный слепок состояния папки Tray из meta_info:
    {'tray_dir': norm_dir, 'mtime': float, 'mtime_ns': int, 'hh_count': int|None, 'lots_count': int|None}
    или None, если слепка нет или путь папки Tray изменился.
    """
    if not tray_dir:
        return None
    norm_dir = os.path.normcase(os.path.abspath(tray_dir))
    try:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute("SELECT val FROM meta_info WHERE key = 'tray_folder_meta';")
        row = cur.fetchone()
        if row and row['val']:
            data = json.loads(row['val'])
            if isinstance(data, dict) and data.get('tray_dir') == norm_dir:
                return data
    except Exception:
        pass
    return None


def save_tray_folder_meta(tray_dir, mtime, mtime_ns=None, hh_count=None, lots_count=None):
    """Сохраняет или обновляет слепок состояния папки Tray (mtime и счетчики семей/домов)."""
    if not tray_dir:
        return
    norm_dir = os.path.normcase(os.path.abspath(tray_dir))
    try:
        conn = get_connection()
        with _write_lock:
            cur = conn.cursor()
            cur.execute("SELECT val FROM meta_info WHERE key = 'tray_folder_meta';")
            row = cur.fetchone()
            data = {}
            if row and row['val']:
                try:
                    prev = json.loads(row['val'])
                    if isinstance(prev, dict) and prev.get('tray_dir') == norm_dir:
                        data = prev
                except Exception:
                    data = {}
            data['tray_dir'] = norm_dir
            data['mtime'] = float(mtime or 0)
            if mtime_ns is not None:
                data['mtime_ns'] = int(mtime_ns)
            if hh_count is not None:
                data['hh_count'] = int(hh_count)
            if lots_count is not None:
                data['lots_count'] = int(lots_count)
            with conn:
                conn.execute(
                    "INSERT OR REPLACE INTO meta_info (key, val) VALUES ('tray_folder_meta', ?);",
                    (json.dumps(data, ensure_ascii=False),)
                )
    except Exception:
        pass


def get_tray_cache_map():
    """Возвращает словарь {instance_hex: (mtime, data_json)}."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT instance_hex, mtime, data_json FROM tray_items_cache;")
        return {row['instance_hex']: (row['mtime'], row['data_json']) for row in cur.fetchall()}
    except Exception:
        return {}


def save_tray_cache_batch(items):
    """
    Пакетное сохранение кэша Tray элементов.
    items: список кортежей (instance_hex, mtime, file_size, data_json)
    """
    if not items:
        return
    conn = get_connection()
    with _write_lock:
        with conn:
            conn.executemany(
                "INSERT OR REPLACE INTO tray_items_cache (instance_hex, mtime, file_size, data_json) VALUES (?, ?, ?, ?);",
                items
            )


def delete_tray_cache_items_batch(instance_keys):
    """Пакетное удаление списка элементов из кэша Tray в одной транзакции."""
    if not instance_keys:
        return
    conn = get_connection()
    try:
        with _write_lock:
            with conn:
                for i in range(0, len(instance_keys), 400):
                    chunk = instance_keys[i:i + 400]
                    ph = ','.join(['?'] * len(chunk))
                    conn.execute(f"DELETE FROM tray_items_cache WHERE instance_hex IN ({ph});", chunk)
                    raw_insts = [k[4:] if k.startswith('lot_') else k.lower().replace('0x', '') for k in chunk]
                    ph_raw = ','.join(['?'] * len(raw_insts))
                    conn.execute(f"DELETE FROM household_full_cache WHERE lower(replace(instance_hex, '0x', '')) IN ({ph_raw});", raw_insts)
                    conn.execute(f"DELETE FROM lot_full_cache WHERE lower(replace(instance_hex, '0x', '')) IN ({ph_raw});", raw_insts)
    except Exception:
        pass


def delete_tray_cache_item(instance_hex):
    """Удаление элемента из кэша Tray по instance_hex (как карточки, так и полных данных семей и домов)."""
    if not instance_hex:
        return
    inst = instance_hex.lower().replace('0x', '')
    lot_key = f"lot_{inst}"
    conn = get_connection()
    try:
        with _write_lock:
            with conn:
                conn.execute("DELETE FROM tray_items_cache WHERE lower(replace(instance_hex, '0x', '')) IN (?, ?);", (inst, lot_key))
                conn.execute("DELETE FROM household_full_cache WHERE lower(replace(instance_hex, '0x', '')) = ?;", (inst,))
                conn.execute("DELETE FROM lot_full_cache WHERE lower(replace(instance_hex, '0x', '')) = ?;", (inst,))
                conn.execute("DELETE FROM meta_info WHERE key = 'tray_folder_meta';")
    except Exception:
        pass


def clear_tray_cache():
    """Очистка кэша Tray элементов и полных данных семей и домов при смене папок."""
    conn = get_connection()
    try:
        with _write_lock:
            with conn:
                conn.execute("DELETE FROM tray_items_cache;")
                conn.execute("DELETE FROM household_full_cache;")
                conn.execute("DELETE FROM lot_full_cache;")
                conn.execute("DELETE FROM meta_info WHERE key = 'tray_folder_meta';")
    except Exception:
        pass


def get_household_full_cache(instance_hex, mtime, current_mods_dir=None):
    """Возвращает кэшированные полные данные семьи, если mtime и папка модов совпадают."""
    if not instance_hex:
        return None
    inst = instance_hex.lower().replace('0x', '')
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT tray_mtime, data_json FROM household_full_cache WHERE lower(replace(instance_hex, '0x', '')) = ?;", (inst,))
        row = cur.fetchone()
        if row and abs(row['tray_mtime'] - mtime) < 1.0:
            data = json.loads(row['data_json'])
            if current_mods_dir:
                expected_dir = os.path.normcase(os.path.abspath(current_mods_dir))
                cached_dir = os.path.normcase(os.path.abspath(data.get('_mods_dir', ''))) if data.get('_mods_dir') else ''
                if expected_dir != cached_dir:
                    return None
            return data
    except Exception:
        pass
    return None


def save_household_full_cache(instance_hex, mtime, data_dict, current_mods_dir=None):
    """Сохраняет полные данные семьи в кэш с привязкой к текущей папке модов."""
    if not instance_hex or not data_dict:
        return
    inst = instance_hex.lower().replace('0x', '')
    conn = get_connection()
    try:
        if current_mods_dir:
            data_dict['_mods_dir'] = os.path.normcase(os.path.abspath(current_mods_dir))
        data_json = _safe_json_dumps(data_dict)
        with _write_lock:
            with conn:
                conn.execute(
                    "INSERT OR REPLACE INTO household_full_cache (instance_hex, tray_mtime, data_json) VALUES (?, ?, ?);",
                    (inst, mtime, data_json)
                )
    except Exception:
        pass


def delete_household_full_cache(instance_hex):
    """Удаление полных данных семьи из кэша."""
    if not instance_hex:
        return
    inst = instance_hex.lower().replace('0x', '')
    conn = get_connection()
    try:
        with _write_lock:
            with conn:
                conn.execute("DELETE FROM household_full_cache WHERE lower(replace(instance_hex, '0x', '')) = ?;", (inst,))
    except Exception:
        pass


def get_lot_full_cache(instance_hex, mtime, current_mods_dir=None):
    """Возвращает кэшированные полные данные лота, если mtime и папка модов совпадают."""
    if not instance_hex:
        return None
    inst = instance_hex.lower().replace('0x', '')
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT tray_mtime, data_json FROM lot_full_cache WHERE lower(replace(instance_hex, '0x', '')) = ?;", (inst,))
        row = cur.fetchone()
        if row and abs(row['tray_mtime'] - mtime) < 1.0:
            data = json.loads(row['data_json'])
            if current_mods_dir:
                expected_dir = os.path.normcase(os.path.abspath(current_mods_dir))
                cached_dir = os.path.normcase(os.path.abspath(data.get('_mods_dir', ''))) if data.get('_mods_dir') else ''
                if expected_dir != cached_dir:
                    return None
            return data
    except Exception:
        pass
    return None


def save_lot_full_cache(instance_hex, mtime, data_dict, current_mods_dir=None):
    """Сохраняет полные данные лота в кэш с привязкой к текущей папке модов."""
    if not instance_hex or not data_dict:
        return
    inst = instance_hex.lower().replace('0x', '')
    conn = get_connection()
    try:
        if current_mods_dir:
            data_dict['_mods_dir'] = os.path.normcase(os.path.abspath(current_mods_dir))
        data_json = _safe_json_dumps(data_dict)
        with _write_lock:
            with conn:
                conn.execute(
                    "INSERT OR REPLACE INTO lot_full_cache (instance_hex, tray_mtime, data_json) VALUES (?, ?, ?);",
                    (inst, mtime, data_json)
                )
    except Exception:
        pass


def delete_lot_full_cache(instance_hex):
    """Удаление полных данных лота из кэша."""
    if not instance_hex:
        return
    inst = instance_hex.lower().replace('0x', '')
    conn = get_connection()
    try:
        with _write_lock:
            with conn:
                conn.execute("DELETE FROM lot_full_cache WHERE lower(replace(instance_hex, '0x', '')) = ?;", (inst,))
    except Exception:
        pass


# --- Операции с избранным Tray (Дома и Семьи) ---

def get_tray_favorites(item_type=None):
    """Возвращает множество (set) идентификаторов (rel_path/item_id) избранных элементов Tray."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        if item_type:
            cur.execute("SELECT item_id FROM tray_favorites WHERE item_type = ?;", (item_type,))
        else:
            cur.execute("SELECT item_id FROM tray_favorites;")
        rows = cur.fetchall()
        return {row['item_id'] for row in rows if row and row['item_id']}
    except Exception:
        return set()


def is_tray_favorite(item_id):
    """Проверяет, помечен ли элемент Tray как избранный."""
    if not item_id:
        return False
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM tray_favorites WHERE item_id = ? LIMIT 1;", (str(item_id).strip(),))
        return bool(cur.fetchone())
    except Exception:
        return False


def set_tray_favorite(item_id, is_fav, item_type=''):
    """Устанавливает статус избранного для элемента Tray."""
    if not item_id:
        return False
    item_id = str(item_id).strip()
    conn = get_connection()
    try:
        with _write_lock:
            with conn:
                if is_fav:
                    conn.execute(
                        "INSERT OR REPLACE INTO tray_favorites (item_id, item_type, created_at) VALUES (?, ?, ?);",
                        (item_id, item_type or '', time.time())
                    )
                else:
                    conn.execute("DELETE FROM tray_favorites WHERE item_id = ?;", (item_id,))
        return True
    except Exception:
        return False


def toggle_tray_favorite(item_id, item_type=''):
    """Переключает статус избранного (добавляет или удаляет). Возвращает новый статус (True/False)."""
    if not item_id:
        return False
    item_id = str(item_id).strip()
    conn = get_connection()
    try:
        with _write_lock:
            with conn:
                cur = conn.cursor()
                cur.execute("SELECT 1 FROM tray_favorites WHERE item_id = ? LIMIT 1;", (item_id,))
                exists = bool(cur.fetchone())
                if exists:
                    conn.execute("DELETE FROM tray_favorites WHERE item_id = ?;", (item_id,))
                    return False
                else:
                    conn.execute(
                        "INSERT OR REPLACE INTO tray_favorites (item_id, item_type, created_at) VALUES (?, ?, ?);",
                        (item_id, item_type or '', time.time())
                    )
                    return True
    except Exception:
        return False


# --- Операции с кэшем дерева папок (Folders Tree Cache) ---

def get_tree_cache(mods_dir):
    """Получение сохраненного дерева папок и счетчиков файлов из SQLite."""
    if not mods_dir:
        return None
    key = os.path.normcase(os.path.abspath(mods_dir))
    try:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute("SELECT tree_json, dir_counts_json, dir_disabled_json, updated_at FROM folders_tree_cache WHERE mods_dir = ?;", (key,))
        row = cur.fetchone()
        if row and row['tree_json']:
            return {
                'tree': json.loads(row['tree_json']),
                'dir_counts': json.loads(row['dir_counts_json']) if row['dir_counts_json'] else {},
                'dir_disabled': json.loads(row['dir_disabled_json']) if row['dir_disabled_json'] else {},
                'updated_at': row['updated_at']
            }
    except Exception:
        pass
    return None


def save_tree_cache(mods_dir, tree_data, dir_counts=None, dir_disabled=None):
    """Сохранение структуры дерева папок и счетчиков файлов в SQLite."""
    if not mods_dir or not tree_data:
        return
    key = os.path.normcase(os.path.abspath(mods_dir))
    conn = get_connection()
    try:
        tree_json = json.dumps(tree_data, ensure_ascii=False)
        counts_json = json.dumps(dir_counts or {}, ensure_ascii=False)
        disabled_json = json.dumps(dir_disabled or {}, ensure_ascii=False)
        with _write_lock:
            with conn:
                conn.execute(
                    "INSERT OR REPLACE INTO folders_tree_cache (mods_dir, tree_json, dir_counts_json, dir_disabled_json, updated_at) VALUES (?, ?, ?, ?, ?);",
                    (key, tree_json, counts_json, disabled_json, time.time())
                )
    except Exception:
        pass


def clear_tree_cache(mods_dir=None):
    """Очистка кэша дерева папок (для конкретного mods_dir или всех)."""
    conn = get_connection()
    try:
        with _write_lock:
            with conn:
                if mods_dir:
                    key = os.path.normcase(os.path.abspath(mods_dir))
                    conn.execute("DELETE FROM folders_tree_cache WHERE mods_dir = ?;", (key,))
                else:
                    conn.execute("DELETE FROM folders_tree_cache;")
    except Exception:
        pass


def sync_bb_file_renamed(old_rel, new_rel, new_full=None):
    """Синхронизация пути переименованного файла в кэшах БД (mod_summaries, package_details, bb_index и др.)."""
    if not old_rel or not new_rel:
        return
    old_norm = old_rel.replace('\\', '/')
    new_norm = new_rel.replace('\\', '/')
    new_filename = os.path.basename(new_norm)
    new_is_disabled = new_norm.lower().endswith(('.packageoff', '.ts4scriptoff'))
    conn = get_connection()
    try:
        cur_mtime = None
        cur_size = None
        if new_full and os.path.exists(new_full):
            try:
                st = os.stat(new_full)
                cur_mtime = st.st_mtime
                cur_size = st.st_size
            except Exception:
                pass

        with _write_lock:
            with conn:
                for tbl in ('bb_index', 'bb_scanned_files', 'bb_merge_manifests', 'casp_index', 'casp_scanned_files', 'deformer_index', 'deformer_scanned_files', 'trait_index', 'trait_scanned_files'):
                    try:
                        conn.execute(
                            f"UPDATE OR IGNORE {tbl} SET rel_path = ? WHERE rel_path = ? OR rel_path = ?;",
                            (new_norm, old_norm, old_rel)
                        )
                        conn.execute(
                            f"DELETE FROM {tbl} WHERE rel_path = ? OR rel_path = ?;",
                            (old_norm, old_rel)
                        )
                    except Exception:
                        pass
                try:
                    conn.execute(
                        "UPDATE thumb_lookup SET lookup_key = replace(lookup_key, ?, ?) WHERE lookup_key LIKE ? OR lookup_key LIKE ?;",
                        (old_norm, new_norm, f"%|{old_norm}|%", f"%|{old_rel}|%")
                    )
                except Exception:
                    pass
                cur = conn.cursor()
                cur.execute(
                    "SELECT full_path, mtime, size, author, summary_json, last_scanned FROM mod_summaries WHERE rel_path = ? OR rel_path = ?;",
                    (old_norm, old_rel)
                )
                row = cur.fetchone()
                if row:
                    try:
                        s_obj = json.loads(row['summary_json']) if row['summary_json'] else {}
                        if isinstance(s_obj, dict):
                            s_obj['name'] = new_filename
                            s_obj['relPath'] = new_norm
                            s_obj['isDisabled'] = new_is_disabled
                            s_obj['is_disabled'] = new_is_disabled
                            if cur_mtime is not None:
                                s_obj['mtime'] = cur_mtime
                                s_obj['size'] = cur_size
                        new_sj = _safe_json_dumps(s_obj)
                    except Exception:
                        new_sj = row['summary_json']
                    conn.execute("DELETE FROM mod_summaries WHERE rel_path = ? OR rel_path = ?;", (old_norm, old_rel))
                    conn.execute(
                        """INSERT OR REPLACE INTO mod_summaries
                           (rel_path, full_path, mtime, size, author, summary_json, last_scanned)
                           VALUES (?, ?, ?, ?, ?, ?, ?);""",
                        (new_norm, new_full or row['full_path'], cur_mtime if cur_mtime is not None else row['mtime'], cur_size if cur_size is not None else row['size'], row['author'], new_sj, row['last_scanned'])
                    )

                cur.execute(
                    "SELECT mtime, size, info_json, last_scanned FROM package_details WHERE rel_path = ? OR rel_path = ?;",
                    (old_norm, old_rel)
                )
                prow = cur.fetchone()
                if prow:
                    try:
                        p_obj = json.loads(prow['info_json']) if prow['info_json'] else {}
                        if isinstance(p_obj, dict):
                            p_obj['name'] = new_filename
                            p_obj['relPath'] = new_norm
                            p_obj['isDisabled'] = new_is_disabled
                            p_obj['is_disabled'] = new_is_disabled
                            if cur_mtime is not None:
                                p_obj['mtime'] = cur_mtime
                                p_obj['size'] = cur_size
                        new_pj = _safe_json_dumps(p_obj)
                    except Exception:
                        new_pj = prow['info_json']
                    conn.execute("DELETE FROM package_details WHERE rel_path = ? OR rel_path = ?;", (old_norm, old_rel))
                    conn.execute(
                        """INSERT OR REPLACE INTO package_details
                           (rel_path, mtime, size, info_json, last_scanned)
                           VALUES (?, ?, ?, ?, ?);""",
                        (new_norm, cur_mtime if cur_mtime is not None else prow['mtime'], cur_size if cur_size is not None else prow['size'], new_pj, prow['last_scanned'])
                    )
                else:
                    conn.execute(
                        "UPDATE OR REPLACE package_details SET rel_path = ? WHERE rel_path = ? OR rel_path = ?;",
                        (new_norm, old_norm, old_rel)
                    )

                old_dir = os.path.dirname(old_norm)
                new_dir = os.path.dirname(new_norm)
                for d in {old_dir, new_dir}:
                    conn.execute("DELETE FROM dir_scan_meta WHERE dir_rel = ?;", (d,))

                try:
                    conn.execute("DELETE FROM household_full_cache;")
                except Exception:
                    pass
                conn.execute("DELETE FROM lot_full_cache;")

        with _ram_summaries_lock:
            old_entry = _ram_summaries_by_rel.pop(old_norm, None) or _ram_summaries_by_rel.pop(old_rel, None)
            if isinstance(old_entry, dict):
                updated_entry = dict(old_entry)
                updated_entry['name'] = new_filename
                updated_entry['relPath'] = new_norm
                updated_entry['isDisabled'] = new_is_disabled
                updated_entry['is_disabled'] = new_is_disabled
                if cur_mtime is not None:
                    updated_entry['mtime'] = cur_mtime
                    updated_entry['size'] = cur_size
                _ram_summaries_by_rel[new_norm] = updated_entry

        try:
            from . import modinfo
            summary_keys_to_del = [
                k for k in list(modinfo.SUMMARY_CACHE.keys())
                if (k[3] in (old_norm, old_rel, new_norm, new_rel)) or (new_full and k[0] == new_full)
            ]
            for k in summary_keys_to_del:
                modinfo.SUMMARY_CACHE.pop(k, None)
        except Exception:
            pass
    except Exception:
        pass


def sync_mod_files_changed(deleted_rels=None, modified_rels=None, deleted_prefixes=None):
    """Удаление/сброс записей удалённых, изменённых файлов и папок во всех индексных и Tray-таблицах."""
    del_list = [r for r in (deleted_rels or ()) if r]
    mod_list = [r for r in (modified_rels or ()) if r]
    pref_list = [p for p in (deleted_prefixes or ()) if p]
    all_rels = set(del_list) | set(mod_list)
    if not all_rels and not pref_list:
        return

    norm_pairs = set()
    rel_dirs = set()
    for r in all_rels:
        r_slash = str(r).replace('\\', '/')
        r_bslash = str(r).replace('/', '\\')
        norm_pairs.add(r_slash)
        norm_pairs.add(r_bslash)
        norm_pairs.add(str(r))
        rel_dirs.add(os.path.dirname(r_slash))

    pref_pairs = []
    for p in pref_list:
        p_slash = str(p).replace('\\', '/').rstrip('/')
        p_bslash = str(p).replace('/', '\\').rstrip('\\')
        if p_slash:
            pref_pairs.append((p_slash, p_bslash))

    tables = (
        'casp_index',
        'casp_scanned_files',
        'deformer_index',
        'deformer_scanned_files',
        'trait_index',
        'trait_scanned_files',
        'bb_index',
        'bb_scanned_files',
        'bb_merge_manifests',
        'mod_summaries',
        'package_details',
    )

    conn = get_connection()
    try:
        with _write_lock:
            with conn:
                if norm_pairs:
                    pair_list = list(norm_pairs)
                    for idx in range(0, len(pair_list), 400):
                        ch = pair_list[idx:idx + 400]
                        ph = ','.join('?' for _ in ch)
                        for tbl in tables:
                            try:
                                conn.execute(f"DELETE FROM {tbl} WHERE rel_path IN ({ph});", ch)
                            except Exception:
                                pass
                for p_slash, p_bslash in pref_pairs:
                    like_slash = p_slash + '/%'
                    like_bslash = p_bslash + '\\%'
                    for tbl in tables:
                        try:
                            conn.execute(
                                f"DELETE FROM {tbl} WHERE rel_path = ? OR rel_path = ? OR rel_path LIKE ? OR rel_path LIKE ?;",
                                (p_slash, p_bslash, like_slash, like_bslash)
                            )
                        except Exception:
                            pass
                for d in rel_dirs:
                    try:
                        conn.execute("DELETE FROM dir_scan_meta WHERE dir_rel = ?;", (d,))
                    except Exception:
                        pass
                for cache_tbl in ('household_full_cache', 'lot_full_cache'):
                    try:
                        conn.execute(f"DELETE FROM {cache_tbl};")
                    except Exception:
                        pass

        with _ram_summaries_lock:
            if _ram_summaries_loaded:
                for np_key in norm_pairs:
                    _ram_summaries_by_rel.pop(np_key, None)
                if pref_pairs:
                    to_del = [
                        k for k in _ram_summaries_by_rel
                        if any(k == ps or k == pb or k.startswith(ps + '/') or k.startswith(pb + '\\') for ps, pb in pref_pairs)
                    ]
                    for k in to_del:
                        _ram_summaries_by_rel.pop(k, None)

        try:
            from . import modinfo
            summary_keys_to_del = [
                k for k in list(modinfo.SUMMARY_CACHE.keys())
                if k[3] in norm_pairs or any(
                    str(k[3]).startswith(ps + '/') or str(k[3]).startswith(pb + '\\') or k[3] == ps or k[3] == pb
                    for ps, pb in pref_pairs
                )
            ]
            for k in summary_keys_to_del:
                modinfo.SUMMARY_CACHE.pop(k, None)
        except Exception:
            pass
    except Exception:
        pass


def sync_bb_file_deleted(rel_path):
    """Удаление записей удаленного файла из индексных и Tray-кэшей."""
    if not rel_path:
        return
    sync_mod_files_changed(deleted_rels=[rel_path])


# --- Операции с кэшем сохранений (Saves Full Cache) ---

def get_save_full_cache(save_path, mtime, file_size, current_mods_dir=None):
    """
    Получение закэшированных полных данных сохранения, если mtime и размер совпадают.
    Возвращает dict с распарсенными данными или None.
    """
    if not save_path:
        return None
    norm_path = os.path.normcase(os.path.abspath(save_path))
    try:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute(
            "SELECT mtime, file_size, data_json FROM saves_full_cache WHERE save_path = ?;",
            (norm_path,)
        )
        row = cur.fetchone()
        if row and row['data_json']:
            if abs(row['mtime'] - mtime) < 0.001 and row['file_size'] == file_size:
                data = json.loads(row['data_json'])
                if data.get('_bb_v') != 2:
                    return None
                if current_mods_dir:
                    expected_dir = os.path.normcase(os.path.abspath(current_mods_dir))
                    cached_dir = os.path.normcase(os.path.abspath(data.get('_mods_dir', ''))) if data.get('_mods_dir') else ''
                    if expected_dir != cached_dir:
                        return None
                return data
    except Exception:
        pass
    return None


def save_save_full_cache(save_path, mtime, file_size, data_dict, textures_list=None, current_mods_dir=None):
    """
    Сохранение полных данных сохранения и опционально списка текстур в SQLite.
    """
    if not save_path or not data_dict:
        return
    norm_path = os.path.normcase(os.path.abspath(save_path))
    try:
        data_dict['_bb_v'] = 2
        if current_mods_dir:
            data_dict['_mods_dir'] = os.path.normcase(os.path.abspath(current_mods_dir))
        data_json = _safe_json_dumps(data_dict)
        now = time.time()
        conn = get_connection()
        with _write_lock:
            with conn:
                if textures_list is not None:
                    tex_json = _safe_json_dumps(textures_list)
                    conn.execute("""
                        INSERT INTO saves_full_cache (save_path, mtime, file_size, data_json, textures_json, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?)
                        ON CONFLICT(save_path) DO UPDATE SET
                            mtime = excluded.mtime,
                            file_size = excluded.file_size,
                            data_json = excluded.data_json,
                            textures_json = excluded.textures_json,
                            updated_at = excluded.updated_at;
                    """, (norm_path, mtime, file_size, data_json, tex_json, now))
                else:
                    conn.execute("""
                        INSERT INTO saves_full_cache (save_path, mtime, file_size, data_json, updated_at)
                        VALUES (?, ?, ?, ?, ?)
                        ON CONFLICT(save_path) DO UPDATE SET
                            mtime = excluded.mtime,
                            file_size = excluded.file_size,
                            data_json = excluded.data_json,
                            updated_at = excluded.updated_at;
                    """, (norm_path, mtime, file_size, data_json, now))
    except Exception:
        pass


def get_save_textures_cache(save_path, mtime, file_size):
    """
    Получение закэшированного списка пользовательских текстур/фотографий сохранения.
    """
    if not save_path:
        return None
    norm_path = os.path.normcase(os.path.abspath(save_path))
    try:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute(
            "SELECT mtime, file_size, textures_json FROM saves_full_cache WHERE save_path = ?;",
            (norm_path,)
        )
        row = cur.fetchone()
        if row and row['textures_json']:
            if abs(row['mtime'] - mtime) < 0.001 and row['file_size'] == file_size:
                return json.loads(row['textures_json'])
    except Exception:
        pass
    return None


def save_save_textures_cache(save_path, mtime, file_size, textures_list):
    """
    Сохранение списка текстур в запись сохранения.
    """
    if not save_path or textures_list is None:
        return
    norm_path = os.path.normcase(os.path.abspath(save_path))
    try:
        tex_json = _safe_json_dumps(textures_list)
        now = time.time()
        conn = get_connection()
        with _write_lock:
            with conn:
                conn.execute("""
                    INSERT INTO saves_full_cache (save_path, mtime, file_size, textures_json, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(save_path) DO UPDATE SET
                        mtime = excluded.mtime,
                        file_size = excluded.file_size,
                        textures_json = excluded.textures_json,
                        updated_at = excluded.updated_at;
                """, (norm_path, mtime, file_size, tex_json, now))
    except Exception:
        pass


def delete_save_full_cache(save_path):
    """Удаление кэша сохранения (при force refresh или удалении файла)."""
    if not save_path:
        return
    norm_path = os.path.normcase(os.path.abspath(save_path))
    try:
        conn = get_connection()
        with _write_lock:
            with conn:
                conn.execute("DELETE FROM saves_full_cache WHERE save_path = ?;", (norm_path,))
    except Exception:
        pass


# =============================================================================
# Кэш диагностики и проверки модов (Mod Health Checker)
# =============================================================================

def get_modcheck_cache_batch(file_entries):
    """
    Пакетная выборка кэша диагностики для списка файлов.
    file_entries: список кортежей (rel_path, mtime, size)
    Возвращает dict: {rel_path: dict}
    """
    if not file_entries:
        return {}
    results = {}
    entry_map = {e[0]: (e[1], e[2]) for e in file_entries}
    try:
        conn = get_connection()
        chunk_size = 500
        for i in range(0, len(file_entries), chunk_size):
            chunk = file_entries[i:i + chunk_size]
            rel_paths = [e[0] for e in chunk]
            placeholders = ','.join(['?'] * len(rel_paths))
            cur = conn.cursor()
            cur.execute(
                f"""
                SELECT rel_path, mtime, size, is_corrupt, is_merged, is_non_ts4, error_msg,
                       submods_json, casp_json, objd_json, resources_json
                FROM modcheck_pkg_cache
                WHERE rel_path IN ({placeholders})
                """,
                rel_paths
            )
            for row in cur.fetchall():
                rp = row['rel_path']
                expected = entry_map.get(rp)
                if not expected:
                    continue
                if abs(row['mtime'] - expected[0]) < 0.01 and row['size'] == expected[1]:
                    submods = []
                    if row['submods_json']:
                        try:
                            raw_subs = json.loads(row['submods_json'])
                            for s in raw_subs:
                                submods.append({
                                    'name': s.get('name', ''),
                                    'keys': [tuple(k) for k in s.get('keys', ())]
                                })
                        except Exception:
                            pass

                    casps = []
                    if row['casp_json']:
                        try:
                            raw_casps = json.loads(row['casp_json'])
                            for c in raw_casps:
                                lods = []
                                for lod in c.get('lods', []):
                                    lods.append({
                                        'lod': lod.get('lod', 0),
                                        'geom_keys': [tuple(gk) for gk in lod.get('geom_keys', [])]
                                    })
                                casps.append({
                                    'instance': c.get('instance'),
                                    'key': tuple(c['key']) if c.get('key') else None,
                                    'name': c.get('name'),
                                    'body_type': c.get('body_type', 0),
                                    'lods': lods,
                                    'diff_key': tuple(c['diff_key']) if c.get('diff_key') else None,
                                })
                        except Exception:
                            pass

                    objds = []
                    if row['objd_json']:
                        try:
                            objds = [tuple(o) for o in json.loads(row['objd_json'])]
                        except Exception:
                            pass

                    resources = []
                    if row['resources_json']:
                        try:
                            resources = [tuple(r) for r in json.loads(row['resources_json'])]
                        except Exception:
                            pass

                    results[rp] = {
                        'is_corrupt': bool(row['is_corrupt']),
                        'is_merged': bool(row['is_merged']),
                        'is_non_ts4': bool(row['is_non_ts4']),
                        'error_msg': row['error_msg'] or '',
                        'submods': submods,
                        'casps': casps,
                        'objds': objds,
                        'resources': resources,
                    }
    except Exception:
        pass
    return results


def get_modcheck_pkg_casp_counts(rel_paths: List[str]) -> Dict[str, Dict[Optional[str], int]]:
    """
    Возвращает словарь количеств CAS-частей (текстурных вариантов) для указанных пакетов и их подмодов.
    Формат: { rel_path: { submod_name: count, ..., '__total__': total_count } }
    """
    results: Dict[str, Dict[Optional[str], int]] = {}
    if not rel_paths:
        return results
    try:
        conn = get_connection()
        chunk_size = 900
        for i in range(0, len(rel_paths), chunk_size):
            chunk = rel_paths[i:i + chunk_size]
            placeholders = ','.join(['?'] * len(chunk))
            cur = conn.cursor()
            cur.execute(
                f"""
                SELECT rel_path, is_merged, submods_json, casp_json
                FROM modcheck_pkg_cache
                WHERE rel_path IN ({placeholders})
                """,
                chunk
            )
            for row in cur.fetchall():
                rp = row['rel_path']
                is_merged = bool(row['is_merged'])
                sub_packages = []
                if row['submods_json']:
                    try:
                        sub_packages = json.loads(row['submods_json'])
                    except Exception:
                        sub_packages = []

                casps = []
                if row['casp_json']:
                    try:
                        casps = json.loads(row['casp_json'])
                    except Exception:
                        casps = []

                def _find_sub(k_tup):
                    if not is_merged or not sub_packages or not k_tup:
                        return None
                    for sub in sub_packages:
                        s_keys = {tuple(k) for k in sub.get('keys', [])}
                        if tuple(k_tup) in s_keys:
                            return sub.get('name')
                    return None

                counts: Dict[Optional[str], int] = {}
                for c in casps:
                    c_key = tuple(c['key']) if c.get('key') else None
                    s_name = _find_sub(c_key) if is_merged else None
                    counts[s_name] = counts.get(s_name, 0) + 1

                counts['__total__'] = len(casps)
                results[rp] = counts
    except Exception as e:
        print(f"[CacheDB] Error getting modcheck casp counts: {e}")
    return results



def save_modcheck_cache_batch(items):
    """
    Пакетное сохранение разобранных данных диагностики пакетов в SQLite.
    items: список кортежей (rel_path, mtime, size, is_corrupt, is_merged, is_non_ts4, error_msg,
                           submods_json, casp_json, objd_json, resources_json, last_scanned)
    """
    if not items:
        return
    try:
        conn = get_connection()
        with _write_lock:
            with conn:
                conn.executemany(
                    """
                    INSERT INTO modcheck_pkg_cache (
                        rel_path, mtime, size, is_corrupt, is_merged, is_non_ts4, error_msg,
                        submods_json, casp_json, objd_json, resources_json, last_scanned
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(rel_path) DO UPDATE SET
                        mtime = excluded.mtime,
                        size = excluded.size,
                        is_corrupt = excluded.is_corrupt,
                        is_merged = excluded.is_merged,
                        is_non_ts4 = excluded.is_non_ts4,
                        error_msg = excluded.error_msg,
                        submods_json = excluded.submods_json,
                        casp_json = excluded.casp_json,
                        objd_json = excluded.objd_json,
                        resources_json = excluded.resources_json,
                        last_scanned = excluded.last_scanned;
                    """,
                    items
                )
    except Exception:
        pass


def _parse_modcheck_scan_row(row) -> Optional[Dict[str, Any]]:
    if not row:
        return None
    last_scanned = float(row['last_scanned'] or 0)
    if last_scanned <= 0:
        return None
    formatted_time = time.strftime('%d.%m.%Y %H:%M', time.localtime(last_scanned))
    stats = {}
    if row['stats_json']:
        try:
            stats = json.loads(row['stats_json'])
        except Exception:
            stats = {}
    issues = []
    if row['issues_json']:
        try:
            issues = json.loads(row['issues_json'])
        except Exception:
            issues = []

    if issues:
        existing_keys = {
            (f"{it.get('file_path')}:::{it.get('submod_name')}" if (it.get('is_merged') and it.get('submod_name')) else it.get('file_path'))
            for it in issues if it.get('file_path')
        }
        new_issues = []
        for it in issues:
            if it.get('type') == 'duplicate' and it.get('dup_target_file'):
                tgt = it.get('dup_target_file')
                if it.get('is_merged') and it.get('submod_name'):
                    tgt_sub = it.get('dup_target_submod')
                    tgt_is_merged = bool(it.get('dup_target_is_merged') or tgt_sub)
                    tgt_key = f"{tgt}:::{tgt_sub}" if (tgt_is_merged and tgt_sub) else tgt
                    if tgt_key not in existing_keys:
                        existing_keys.add(tgt_key)
                        fname = os.path.basename(tgt)
                        if tgt_is_merged and tgt_sub:
                            new_issues.append({
                                'type': 'duplicate',
                                'severity': 'warning',
                                'file_path': tgt,
                                'file_name': fname,
                                'file_size': 0,
                                'file_size_formatted': '',
                                'mtime': 0,
                                'mtime_formatted': '',
                                'is_merged': True,
                                'submod_name': tgt_sub,
                                'merge_parent_path': tgt,
                                'title': 'Подмод дублируется в другом Merge-паке',
                                'details': f'Подмод "{tgt_sub}" уже включен в другой объединенный пак: {it.get("file_path")}',
                                'resource_type': 'Merged Submod',
                                'dup_group_id': it.get('dup_group_id') or f"dup_sub_{tgt_sub.lower()}",
                                'dup_target_file': it.get('file_path'),
                                'dup_target_name': f"{it.get('submod_name')} (внутри {it.get('file_name', os.path.basename(it.get('file_path')))})",
                                'dup_target_is_merged': True,
                                'dup_target_submod': it.get('submod_name'),
                                'can_delete_submod': True,
                            })
                        else:
                            new_issues.append({
                                'type': 'duplicate',
                                'severity': 'warning',
                                'file_path': tgt,
                                'file_name': fname,
                                'file_size': 0,
                                'file_size_formatted': '',
                                'mtime': 0,
                                'mtime_formatted': '',
                                'is_merged': False,
                                'submod_name': None,
                                'title': 'Файл дублируется внутри Merge-пака',
                                'details': f'Этот файл уже упакован как подмод "{it.get("submod_name")}" в пак: {it.get("file_path")}',
                                'resource_type': 'Package',
                                'dup_group_id': it.get('dup_group_id') or f"dup_sub_{it.get('submod_name')}",
                                'dup_target_file': it.get('file_path'),
                                'dup_target_name': f"{it.get('submod_name')} (внутри {it.get('file_name', os.path.basename(it.get('file_path')))})",
                                'dup_target_is_merged': True,
                                'dup_target_submod': it.get('submod_name'),
                                'can_delete_file': True,
                                'can_disable_file': True,
                            })
        if new_issues:
            issues = issues + new_issues
    return {
        'last_scanned': last_scanned,
        'last_scanned_formatted': formatted_time,
        'total_files': int(row['total_files'] or 0),
        'merged_packages_count': int(row['merged_packages_count'] or 0),
        'merged_submods_count': int(row['merged_submods_count'] or 0),
        'elapsed_time': float(stats.get('elapsed_time') or 0.0),
        'stats': stats,
        'issues': issues,
    }


def _get_all_candidate_db_paths() -> List[str]:
    """Возвращает список всех возможных путей к SQLite БД (активная, BASE_DIR, AppData)."""
    candidates = []
    if DB_PATH:
        candidates.append(os.path.normpath(DB_PATH))
    try:
        from ts4.paths import BASE_DIR, USER_DATA_DIR
        if BASE_DIR:
            candidates.append(os.path.normpath(os.path.join(BASE_DIR, '.cache', 'metadata.db')))
        if USER_DATA_DIR:
            candidates.append(os.path.normpath(os.path.join(USER_DATA_DIR, '.cache', 'metadata.db')))
    except Exception:
        pass

    for env_var in ('APPDATA', 'LOCALAPPDATA'):
        base = os.environ.get(env_var)
        if base:
            for folder in ('zs_sims4_viewer', 'ZS_SIMS4_Viewer'):
                candidates.append(os.path.normpath(os.path.join(base, folder, '.cache', 'metadata.db')))

    unique_candidates = []
    seen = set()
    for p in candidates:
        if p and p not in seen:
            seen.add(p)
            unique_candidates.append(p)
    return unique_candidates


def save_modcheck_last_scan(last_scanned: float, total_files: int, merged_packages_count: int, merged_submods_count: int, stats: dict, issues: list):
    """Сохраняет результаты последней проверки модов в SQLite для мгновенного восстановления."""
    sql = """
        INSERT INTO modcheck_last_scan (
            id, last_scanned, total_files, merged_packages_count, merged_submods_count, stats_json, issues_json
        ) VALUES (1, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            last_scanned = excluded.last_scanned,
            total_files = excluded.total_files,
            merged_packages_count = excluded.merged_packages_count,
            merged_submods_count = excluded.merged_submods_count,
            stats_json = excluded.stats_json,
            issues_json = excluded.issues_json;
    """
    params = (
        last_scanned,
        total_files,
        merged_packages_count,
        merged_submods_count,
        _safe_json_dumps(stats or {}),
        _safe_json_dumps(issues or [])
    )

    # 1. Сохраняем в активную БД
    try:
        conn = get_connection()
        with _write_lock:
            with conn:
                conn.execute(sql, params)
    except Exception as e:
        print(f"[cache_db] Error saving modcheck last scan: {e}")

    # 2. Зеркалируем во все альтернативные БД (BASE_DIR, USER_DATA_DIR, AppData), чтобы при смене контекста данные не терялись
    for alt_db in _get_all_candidate_db_paths():
        if os.path.normpath(alt_db) == os.path.normpath(DB_PATH):
            continue
        try:
            os.makedirs(os.path.dirname(alt_db), exist_ok=True)
            with sqlite3.connect(alt_db, timeout=10.0) as alt_conn:
                alt_conn.execute("""
                    CREATE TABLE IF NOT EXISTS modcheck_last_scan (
                        id INTEGER PRIMARY KEY CHECK (id = 1),
                        last_scanned REAL,
                        total_files INTEGER,
                        merged_packages_count INTEGER,
                        merged_submods_count INTEGER,
                        stats_json TEXT,
                        issues_json TEXT
                    );
                """)
                alt_conn.execute(sql, params)
        except Exception:
            pass


def get_modcheck_last_scan() -> Optional[Dict[str, Any]]:
    """Загружает сохраненные результаты предыдущей диагностики модов с поиском наиболее свежего среза во всех базах."""
    all_paths = _get_all_candidate_db_paths()
    best_res: Optional[Dict[str, Any]] = None
    best_ts = -1.0
    best_path = None

    for db_file in all_paths:
        if not os.path.exists(db_file):
            continue
        try:
            if os.path.normpath(db_file) == os.path.normpath(DB_PATH):
                conn = get_connection()
                cur = conn.cursor()
                cur.execute("SELECT * FROM modcheck_last_scan WHERE id = 1")
                row = cur.fetchone()
            else:
                with sqlite3.connect(db_file, timeout=10.0) as alt_conn:
                    alt_conn.row_factory = sqlite3.Row
                    cur = alt_conn.cursor()
                    cur.execute("SELECT * FROM modcheck_last_scan WHERE id = 1")
                    row = cur.fetchone()
            res = _parse_modcheck_scan_row(row)
            if res and res.get('last_scanned'):
                ts = float(res['last_scanned'])
                if ts > best_ts:
                    best_ts = ts
                    best_res = res
                    best_path = os.path.normpath(db_file)
        except Exception:
            pass

    # Если найден актуальный срез
    if best_res and best_ts > 0:
        # Если лучший срез лежал не в активной БД (или в активной БД устаревшие данные), синхронизируем во все БД
        if best_path != os.path.normpath(DB_PATH):
            try:
                save_modcheck_last_scan(
                    best_res['last_scanned'],
                    best_res['total_files'],
                    best_res['merged_packages_count'],
                    best_res['merged_submods_count'],
                    best_res['stats'],
                    best_res['issues']
                )
            except Exception:
                pass
        return best_res

    return None


def get_polyscan_cache_batch(entries: List[Tuple[str, float, int]]) -> Dict[str, Dict[str, Any]]:
    """
    Пакетная загрузка кэша полигонов для списка файлов (rel_path, mtime, size).
    Возвращает словарь { rel_path: {'is_merged': bool, 'submods_count': int, 'items': list} }.
    """
    results: Dict[str, Dict[str, Any]] = {}
    if not entries:
        return results
    entry_map = {e[0]: (e[1], e[2]) for e in entries}
    rel_paths = list(entry_map.keys())
    try:
        conn = get_connection()
        chunk_size = 900
        for i in range(0, len(rel_paths), chunk_size):
            chunk = rel_paths[i:i + chunk_size]
            placeholders = ','.join(['?'] * len(chunk))
            cur = conn.cursor()
            cur.execute(
                f"""
                SELECT rel_path, mtime, size, is_merged, submods_count, items_json
                FROM polyscan_pkg_cache
                WHERE rel_path IN ({placeholders})
                """,
                chunk
            )
            for row in cur.fetchall():
                rp = row['rel_path']
                expected = entry_map.get(rp)
                if not expected:
                    continue
                if abs(row['mtime'] - expected[0]) < 0.01 and row['size'] == expected[1]:
                    items = []
                    if row['items_json']:
                        try:
                            items = json.loads(row['items_json'])
                        except Exception:
                            items = []
                    results[rp] = {
                        'is_merged': bool(row['is_merged']),
                        'submods_count': int(row['submods_count'] or 0),
                        'items': items,
                    }
    except Exception:
        pass
    return results


def save_polyscan_cache_batch(rows):
    """
    Пакетное сохранение результатов сканирования полигонов в SQLite.
    rows: список кортежей (rel_path, mtime, size, is_merged, submods_count, items_json, last_scanned)
    """
    if not rows:
        return
    try:
        conn = get_connection()
        with _write_lock:
            with conn:
                conn.executemany(
                    """
                    INSERT INTO polyscan_pkg_cache (
                        rel_path, mtime, size, is_merged, submods_count, items_json, last_scanned
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(rel_path) DO UPDATE SET
                        mtime = excluded.mtime,
                        size = excluded.size,
                        is_merged = excluded.is_merged,
                        submods_count = excluded.submods_count,
                        items_json = excluded.items_json,
                        last_scanned = excluded.last_scanned;
                    """,
                    rows
                )
    except Exception:
        pass


def save_polyscan_last_scan(last_scanned: float, total_files: int, merged_packages_count: int, merged_submods_count: int, stats: dict, items: list):
    """Сохраняет результаты последнего поиска высокополигональных мешей в SQLite."""
    sql = """
        INSERT INTO polyscan_last_scan (
            id, last_scanned, total_files, merged_packages_count, merged_submods_count, stats_json, items_json
        ) VALUES (1, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            last_scanned = excluded.last_scanned,
            total_files = excluded.total_files,
            merged_packages_count = excluded.merged_packages_count,
            merged_submods_count = excluded.merged_submods_count,
            stats_json = excluded.stats_json,
            items_json = excluded.items_json;
    """
    params = (
        last_scanned,
        total_files,
        merged_packages_count,
        merged_submods_count,
        _safe_json_dumps(stats or {}),
        _safe_json_dumps(items or [])
    )
    try:
        conn = get_connection()
        with _write_lock:
            with conn:
                conn.execute(sql, params)
    except Exception as e:
        print(f"[cache_db] Error saving polyscan last scan: {e}")

    for alt_db in _get_all_candidate_db_paths():
        if os.path.normpath(alt_db) == os.path.normpath(DB_PATH):
            continue
        try:
            os.makedirs(os.path.dirname(alt_db), exist_ok=True)
            with sqlite3.connect(alt_db, timeout=10.0) as alt_conn:
                alt_conn.execute("""
                    CREATE TABLE IF NOT EXISTS polyscan_last_scan (
                        id INTEGER PRIMARY KEY CHECK (id = 1),
                        last_scanned REAL,
                        total_files INTEGER,
                        merged_packages_count INTEGER,
                        merged_submods_count INTEGER,
                        stats_json TEXT,
                        items_json TEXT
                    );
                """)
                alt_conn.execute(sql, params)
        except Exception:
            pass


def get_polyscan_last_scan() -> Optional[Dict[str, Any]]:
    """Загружает сохраненные результаты предыдущего сканирования высокополигональных мешей."""
    all_paths = _get_all_candidate_db_paths()
    best_res: Optional[Dict[str, Any]] = None
    best_ts = -1.0

    for db_file in all_paths:
        if not os.path.exists(db_file):
            continue
        try:
            if os.path.normpath(db_file) == os.path.normpath(DB_PATH):
                conn = get_connection()
                cur = conn.cursor()
                cur.execute("SELECT * FROM polyscan_last_scan WHERE id = 1")
                row = cur.fetchone()
            else:
                with sqlite3.connect(db_file, timeout=10.0) as alt_conn:
                    alt_conn.row_factory = sqlite3.Row
                    cur = alt_conn.cursor()
                    cur.execute("SELECT * FROM polyscan_last_scan WHERE id = 1")
                    row = cur.fetchone()
            if not row:
                continue
            last_scanned = float(row['last_scanned'] or 0)
            if last_scanned <= 0:
                continue
            formatted_time = time.strftime('%d.%m.%Y %H:%M', time.localtime(last_scanned))
            stats = json.loads(row['stats_json']) if row['stats_json'] else {}
            items = json.loads(row['items_json']) if row['items_json'] else []
            res = {
                'last_scanned': last_scanned,
                'last_scanned_formatted': formatted_time,
                'total_files': int(row['total_files'] or 0),
                'merged_packages_count': int(row['merged_packages_count'] or 0),
                'merged_submods_count': int(row['merged_submods_count'] or 0),
                'elapsed_time': float(stats.get('elapsed_time') or 0.0),
                'stats': stats,
                'items': items,
            }
            if last_scanned > best_ts:
                best_ts = last_scanned
                best_res = res
        except Exception:
            pass
    return best_res


def get_overrides_cache_batch(entries: List[Tuple[str, float, int]], game_idx_sig: str) -> Dict[str, Dict[str, Any]]:
    """
    Пакетная загрузка кэша дефолтных замен для списка файлов (rel_path, mtime, size).
    Возвращает словарь { rel_path: {'is_merged': bool, 'submods_count': int, 'items': list} }.
    """
    results: Dict[str, Dict[str, Any]] = {}
    if not entries:
        return results
    entry_map = {e[0]: (e[1], e[2]) for e in entries}
    rel_paths = list(entry_map.keys())
    sig_str = str(game_idx_sig or 'none')
    try:
        conn = get_connection()
        chunk_size = 900
        for i in range(0, len(rel_paths), chunk_size):
            chunk = rel_paths[i:i + chunk_size]
            placeholders = ','.join(['?'] * len(chunk))
            cur = conn.cursor()
            cur.execute(
                f"""
                SELECT rel_path, mtime, size, game_idx_sig, is_merged, submods_count, items_json
                FROM overrides_pkg_cache
                WHERE rel_path IN ({placeholders})
                """,
                chunk
            )
            for row in cur.fetchall():
                rp = row['rel_path']
                expected = entry_map.get(rp)
                if not expected:
                    continue
                if (row['game_idx_sig'] or 'none') != sig_str:
                    continue
                if abs(row['mtime'] - expected[0]) < 0.01 and row['size'] == expected[1]:
                    items = []
                    if row['items_json']:
                        try:
                            items = json.loads(row['items_json'])
                        except Exception:
                            items = []
                    results[rp] = {
                        'is_merged': bool(row['is_merged']),
                        'submods_count': int(row['submods_count'] or 0),
                        'items': items,
                    }
    except Exception:
        pass
    return results


def save_overrides_cache_batch(rows):
    """
    Пакетное сохранение результатов сканирования дефолтных замен в SQLite.
    rows: список кортежей (rel_path, mtime, size, game_idx_sig, is_merged, submods_count, items_json, last_scanned)
    """
    if not rows:
        return
    try:
        conn = get_connection()
        with _write_lock:
            with conn:
                conn.executemany(
                    """
                    INSERT INTO overrides_pkg_cache (
                        rel_path, mtime, size, game_idx_sig, is_merged, submods_count, items_json, last_scanned
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(rel_path) DO UPDATE SET
                        mtime = excluded.mtime,
                        size = excluded.size,
                        game_idx_sig = excluded.game_idx_sig,
                        is_merged = excluded.is_merged,
                        submods_count = excluded.submods_count,
                        items_json = excluded.items_json,
                        last_scanned = excluded.last_scanned;
                    """,
                    rows
                )
    except Exception:
        pass


def save_overrides_last_scan(
    last_scanned: float,
    total_files: int,
    merged_packages_count: int,
    merged_submods_count: int,
    game_index_ready: bool,
    stats: dict,
    items: list,
):
    """Сохраняет результаты последнего поиска дефолтных замен в SQLite."""
    sql = """
        INSERT INTO overrides_last_scan (
            id, last_scanned, total_files, merged_packages_count, merged_submods_count, game_index_ready, stats_json, items_json
        ) VALUES (1, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            last_scanned = excluded.last_scanned,
            total_files = excluded.total_files,
            merged_packages_count = excluded.merged_packages_count,
            merged_submods_count = excluded.merged_submods_count,
            game_index_ready = excluded.game_index_ready,
            stats_json = excluded.stats_json,
            items_json = excluded.items_json;
    """
    params = (
        last_scanned,
        total_files,
        merged_packages_count,
        merged_submods_count,
        1 if game_index_ready else 0,
        _safe_json_dumps(stats or {}),
        _safe_json_dumps(items or [])
    )
    try:
        conn = get_connection()
        with _write_lock:
            with conn:
                conn.execute(sql, params)
    except Exception as e:
        print(f"[cache_db] Error saving overrides last scan: {e}")

    for alt_db in _get_all_candidate_db_paths():
        if os.path.normpath(alt_db) == os.path.normpath(DB_PATH):
            continue
        try:
            os.makedirs(os.path.dirname(alt_db), exist_ok=True)
            with sqlite3.connect(alt_db, timeout=10.0) as alt_conn:
                alt_conn.execute("""
                    CREATE TABLE IF NOT EXISTS overrides_last_scan (
                        id INTEGER PRIMARY KEY CHECK (id = 1),
                        last_scanned REAL,
                        total_files INTEGER,
                        merged_packages_count INTEGER,
                        merged_submods_count INTEGER,
                        game_index_ready INTEGER,
                        stats_json TEXT,
                        items_json TEXT
                    );
                """)
                alt_conn.execute(sql, params)
        except Exception:
            pass


def get_overrides_last_scan() -> Optional[Dict[str, Any]]:
    """Загружает сохраненные результаты предыдущего сканирования дефолтных замен."""
    all_paths = _get_all_candidate_db_paths()
    best_res: Optional[Dict[str, Any]] = None
    best_ts = -1.0

    for db_file in all_paths:
        if not os.path.exists(db_file):
            continue
        try:
            if os.path.normpath(db_file) == os.path.normpath(DB_PATH):
                conn = get_connection()
                cur = conn.cursor()
                cur.execute("SELECT * FROM overrides_last_scan WHERE id = 1")
                row = cur.fetchone()
            else:
                with sqlite3.connect(db_file, timeout=10.0) as alt_conn:
                    alt_conn.row_factory = sqlite3.Row
                    cur = alt_conn.cursor()
                    cur.execute("SELECT * FROM overrides_last_scan WHERE id = 1")
                    row = cur.fetchone()
            if not row:
                continue
            last_scanned = float(row['last_scanned'] or 0)
            if last_scanned <= 0:
                continue
            formatted_time = time.strftime('%d.%m.%Y %H:%M', time.localtime(last_scanned))
            stats = json.loads(row['stats_json']) if row['stats_json'] else {}
            items = json.loads(row['items_json']) if row['items_json'] else []
            res = {
                'last_scanned': last_scanned,
                'last_scanned_formatted': formatted_time,
                'total_files': int(row['total_files'] or 0),
                'merged_packages_count': int(row['merged_packages_count'] or 0),
                'merged_submods_count': int(row['merged_submods_count'] or 0),
                'game_index_ready': bool(row['game_index_ready']),
                'elapsed_time': float(stats.get('elapsed_time') or 0.0),
                'stats': stats,
                'items': items,
            }
            if last_scanned > best_ts:
                best_ts = last_scanned
                best_res = res
        except Exception:
            pass
    return best_res


def clear_overrides_cache() -> None:
    """Очищает кэш сканирования дефолтных замен."""
    for db_file in _get_all_candidate_db_paths():
        if not os.path.exists(db_file):
            continue
        try:
            if os.path.normpath(db_file) == os.path.normpath(DB_PATH):
                conn = get_connection()
                with _write_lock:
                    with conn:
                        conn.execute("DELETE FROM overrides_pkg_cache")
                        conn.execute("DELETE FROM overrides_last_scan")
            else:
                with sqlite3.connect(db_file, timeout=10.0) as alt_conn:
                    alt_conn.execute("DELETE FROM overrides_pkg_cache")
                    alt_conn.execute("DELETE FROM overrides_last_scan")
        except Exception:
            pass


def get_cached_ww_props() -> Dict[str, Dict[str, Any]]:
    """Возвращает кэшированные кастомные пропсы из SQLite."""
    props = {}
    try:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute("SELECT prop_id, name_en, name_ru, icon, package_name, package_path, source FROM ww_props_cache;")
        for row in cur.fetchall():
            props[row['prop_id']] = {
                'name_en': row['name_en'],
                'name_ru': row['name_ru'],
                'icon': row['icon'] or '🧸',
                'package': row['package_name'],
                'package_path': row['package_path'],
                'source': row['source']
            }
    except Exception:
        pass
    return props


def save_cached_ww_props(props: Dict[str, Dict[str, Any]]) -> None:
    """Сохраняет пачку распознанных пропсов в SQLite."""
    if not props:
        return
    try:
        conn = get_connection()
        rows = []
        for prop_id, info in props.items():
            rows.append((
                str(prop_id),
                info.get('name_en', ''),
                info.get('name_ru', ''),
                info.get('icon', '🧸'),
                info.get('package', ''),
                info.get('package_path', ''),
                info.get('source', 'mod')
            ))
        with _write_lock, conn:
            conn.executemany("""
                INSERT OR REPLACE INTO ww_props_cache 
                (prop_id, name_en, name_ru, icon, package_name, package_path, source)
                VALUES (?, ?, ?, ?, ?, ?, ?);
            """, rows)
    except Exception:
        pass


def get_scanned_prop_packages() -> Dict[str, Tuple[float, int]]:
    """Возвращает метаданные отсканированных пакетов с пропсами {pkg_path: (mtime, size)}."""
    scanned = {}
    try:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute("SELECT pkg_path, mtime, size FROM ww_scanned_prop_packages;")
        for row in cur.fetchall():
            scanned[row['pkg_path']] = (float(row['mtime']), int(row['size']))
    except Exception:
        pass
    return scanned


def record_scanned_prop_packages_batch(pkg_tuples: List[Tuple[str, float, int]]) -> None:
    """Записывает отсканированные пакеты в базу."""
    if not pkg_tuples:
        return
    try:
        conn = get_connection()
        with _write_lock, conn:
            conn.executemany("""
                INSERT OR REPLACE INTO ww_scanned_prop_packages (pkg_path, mtime, size)
                VALUES (?, ?, ?);
            """, pkg_tuples)
    except Exception:
        pass


# --- Индекс игрового каталога CAS / BuildBuy ---

def get_all_catalog_entries() -> Dict[str, Tuple[float, int, str]]:
    """Возвращает {rel_path: (mtime, size, items_json)} из таблицы catalog_index."""
    out: Dict[str, Tuple[float, int, str]] = {}
    try:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute("SELECT rel_path, mtime, size, items_json FROM catalog_index;")
        for row in cur.fetchall():
            rp = (row['rel_path'] or '').replace('\\', '/')
            if rp:
                out[rp] = (float(row['mtime'] or 0.0), int(row['size'] or 0), row['items_json'] or '[]')
    except Exception:
        pass
    return out


def upsert_catalog_entries(rows: List[Tuple[str, float, int, str, float]]) -> None:
    """Пакетное сохранение записей catalog_index: [(rel_path, mtime, size, items_json, last_scanned)]."""
    if not rows:
        return
    try:
        conn = get_connection()
        with _write_lock, conn:
            conn.executemany("""
                INSERT OR REPLACE INTO catalog_index (rel_path, mtime, size, items_json, last_scanned)
                VALUES (?, ?, ?, ?, ?);
            """, rows)
    except Exception:
        pass


def delete_catalog_entries(rel_paths: List[str]) -> None:
    """Удаляет устаревшие записи catalog_index чанками."""
    if not rel_paths:
        return
    try:
        conn = get_connection()
        clean = [p.replace('\\', '/') for p in rel_paths if p]
        with _write_lock, conn:
            for i in range(0, len(clean), 400):
                chunk = clean[i:i + 400]
                placeholders = ','.join(['?'] * len(chunk))
                conn.execute(f"DELETE FROM catalog_index WHERE rel_path IN ({placeholders});", chunk)
    except Exception:
        pass


def clear_catalog_index() -> None:
    """Полностью очищает таблицу catalog_index."""
    try:
        conn = get_connection()
        with _write_lock, conn:
            conn.execute("DELETE FROM catalog_index;")
    except Exception:
        pass


def sync_catalog_file_deleted(rel_path: str) -> None:
    """Удаляет запись одного файла из catalog_index при удалении мода."""
    if not rel_path:
        return
    try:
        norm = rel_path.replace('\\', '/')
        conn = get_connection()
        with _write_lock, conn:
            conn.execute("DELETE FROM catalog_index WHERE rel_path = ? OR rel_path = ?;", (norm, rel_path))
    except Exception:
        pass


def sync_catalog_file_renamed(old_rel: str, new_rel: str, new_full: Optional[str] = None) -> None:
    """Обновляет rel_path, fileName, isDisabled и mtime/size в catalog_index при переименовании или вкл/выкл."""
    if not old_rel or not new_rel:
        return
    try:
        old_norm = old_rel.replace('\\', '/')
        new_norm = new_rel.replace('\\', '/')
        new_base = os.path.basename(new_norm)
        new_disabled = new_base.lower().endswith(('.packageoff', '.ts4scriptoff'))
        new_mtime = None
        new_size = None
        if new_full and os.path.isfile(new_full):
            try:
                st = os.stat(new_full)
                new_mtime = float(st.st_mtime)
                new_size = int(st.st_size)
            except OSError:
                pass

        conn = get_connection()
        with _write_lock, conn:
            cur = conn.cursor()
            cur.execute("SELECT mtime, size, items_json FROM catalog_index WHERE rel_path = ? OR rel_path = ?;", (old_norm, old_rel))
            row = cur.fetchone()
            if not row:
                return
            items = json.loads(row['items_json'] or '[]')
            for it in items:
                if isinstance(it, dict):
                    it['relPath'] = new_norm
                    it['fileName'] = new_base
                    it['isDisabled'] = new_disabled
            conn.execute("DELETE FROM catalog_index WHERE rel_path = ? OR rel_path = ?;", (old_norm, old_rel))
            conn.execute("""
                INSERT OR REPLACE INTO catalog_index (rel_path, mtime, size, items_json, last_scanned)
                VALUES (?, ?, ?, ?, ?);
            """, (
                new_norm,
                new_mtime if new_mtime is not None else float(row['mtime'] or 0.0),
                new_size if new_size is not None else int(row['size'] or 0),
                json.dumps(items, ensure_ascii=False),
                time.time(),
            ))
    except Exception:
        pass


def get_missing_tex_cache_batch(entries: List[Tuple[str, float, int]]) -> Dict[str, bool]:
    """
    Пакетное чтение статуса отсутствующих текстур для списка (rel_path, mtime, size).
    Возвращает {normalized_rel_path: bool} только для свежих записей кэша.
    """
    if not entries:
        return {}
    results: Dict[str, bool] = {}
    misses: List[Tuple[str, float, int]] = []

    with _missing_tex_ram_lock:
        for rel_p, mtime, size in entries:
            norm = (rel_p or '').replace('\\', '/').strip().lower()
            if not norm:
                continue
            cached = _missing_tex_ram.get(norm)
            if cached is not None and abs(cached[0] - float(mtime or 0.0)) < 0.01 and cached[1] == int(size or 0):
                results[norm] = bool(cached[2])
            else:
                misses.append((norm, float(mtime or 0.0), int(size or 0)))

    if not misses:
        return results

    try:
        conn = get_connection()
        cur = conn.cursor()
        miss_map = {m[0]: (m[1], m[2]) for m in misses}
        miss_keys = list(miss_map.keys())
        new_ram: List[Tuple[str, float, int, bool]] = []
        for i in range(0, len(miss_keys), 400):
            chunk = miss_keys[i:i + 400]
            placeholders = ','.join(['?'] * len(chunk))
            cur.execute(
                f"SELECT rel_path, mtime, size, has_missing FROM missing_tex_cache WHERE rel_path IN ({placeholders})",
                chunk,
            )
            for row in cur.fetchall():
                rp = row['rel_path']
                expected = miss_map.get(rp)
                if not expected:
                    continue
                row_mtime = float(row['mtime'] or 0.0)
                row_size = int(row['size'] or 0)
                if abs(expected[0] - row_mtime) < 0.01 and expected[1] == row_size:
                    flag = bool(row['has_missing'])
                    results[rp] = flag
                    new_ram.append((rp, row_mtime, row_size, flag))
        if new_ram:
            with _missing_tex_ram_lock:
                for rp, rm, rs, rf in new_ram:
                    _missing_tex_ram[rp] = (rm, rs, rf)
    except Exception:
        pass
    return results


def set_missing_tex_cache_batch(rows: List[Tuple[str, float, int, int, float]]):
    """Сохраняет пакет результатов проверки текстур: (rel_path, mtime, size, has_missing_int, checked_at)."""
    if not rows:
        return
    norm_rows: List[Tuple[str, float, int, int, float]] = []
    for rp, mt, sz, hm, ts in rows:
        norm = (rp or '').replace('\\', '/').strip().lower()
        if not norm:
            continue
        norm_rows.append((norm, float(mt or 0.0), int(sz or 0), 1 if hm else 0, float(ts or time.time())))
    if not norm_rows:
        return
    try:
        conn = get_connection()
        with _write_lock, conn:
            conn.executemany(
                """
                INSERT OR REPLACE INTO missing_tex_cache (rel_path, mtime, size, has_missing, checked_at)
                VALUES (?, ?, ?, ?, ?);
                """,
                norm_rows,
            )
        with _missing_tex_ram_lock:
            for norm, mt, sz, hm, _ in norm_rows:
                _missing_tex_ram[norm] = (mt, sz, bool(hm))
    except Exception:
        pass


def set_missing_tex_cache_one(rel_path: str, mtime: float, size: int, has_missing: bool):
    set_missing_tex_cache_batch([(rel_path, mtime, size, 1 if has_missing else 0, time.time())])


def clear_missing_tex_cache():
    with _missing_tex_ram_lock:
        _missing_tex_ram.clear()
    try:
        conn = get_connection()
        with _write_lock, conn:
            conn.execute("DELETE FROM missing_tex_cache;")
    except Exception:
        pass


# Инициализируем БД при импорте модуля
init_db()




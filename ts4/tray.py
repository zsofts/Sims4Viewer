"""
ts4.tray — Модуль чтения и парсинга файлов The Sims 4 Tray (семьи/домохозяйства).
Поддерживает форматы:
  - .trayitem (метаданные семьи, автор, дата, бюджет, паки)
  - .householdbinary (состав семьи, симы, возраст, пол, порода, черты характера, наряды, CAS-детали)
  - .hhi (изображения семьи, расшифровка XOR)
  - .sgi (портреты симов, расшифровка XOR)
"""

import os
import re
import json
import struct
import hashlib
import uuid
import threading
import base64
from datetime import datetime
from ts4 import enums, cache_db
from ts4.paths import CACHE_ROOT
from ts4.dbpf import Package, open_package

TRAY_XOR_KEY = bytes.fromhex("4125e6cd47bab21a")

_DIR_NAMES_CACHE = {}
_DIR_NAMES_LOCK = threading.Lock()
_TRAY_MODS_SCAN_LOCK = threading.Lock()
_VARINT_64_RE = re.compile(rb'[\x80-\xff]{4,}[\x00-\x7f]')

_TRAY_DEFORMER_TYPES = frozenset((
    0x5B282D45,
    enums.T_CAS_PRESET,
    enums.T_SCULPT,
    0xC5F6763E,
    0x8B18FF6E,
    0x8B18CA4F,
    0x0166038C,
    0xDB43E069,
    0x0355E0A6,
    0x067CAA11,
))

_TRAY_TRAIT_TYPES = frozenset((0xCB5FDDC7, 0x545AC67A, 0x28B64838))

_TRAY_BB_TYPES = frozenset((
    enums.T_OBJD, enums.T_COBJ, enums.T_CWAL, enums.T_CFLR, enums.T_MODL,
    0xC0DB5AE7, 0x319E4F1D, 0xD5F0F921, 0xB4F762C9, 0x01661233,
))

_HEAD_CASP_TO_GEOM = {
    0x0000000000001B41: 0x3E68F8B6F44DA2AA,  # yfHead
    0x000000000000229C: 0xC7B7131033261079,  # ymHead
    0x0000000000006CA8: 0x9953316D1243AED3,  # cuHead
    0x00000000000206C9: 0xD3D82C46D3C42F2E,  # puHead
    0x0000000000045580: 0xF55D11CEB36BB8A1,  # iuHead
}
_CANON_HEAD_GEOM_INSTANCES = frozenset(_HEAD_CASP_TO_GEOM.values())


def _ensure_tray_index_tables(conn):
    with cache_db._write_lock:
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS casp_index (
                    instance_hex TEXT,
                    rel_path TEXT,
                    file_size INTEGER,
                    mtime REAL,
                    sub_name TEXT,
                    PRIMARY KEY (instance_hex, rel_path)
                );
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_casp_hex ON casp_index(instance_hex);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_casp_rel ON casp_index(rel_path);")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS casp_scanned_files (
                    rel_path TEXT PRIMARY KEY,
                    mtime REAL
                );
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS geom_override_index (
                    instance_hex TEXT,
                    rel_path TEXT,
                    file_size INTEGER,
                    mtime REAL,
                    sub_name TEXT,
                    PRIMARY KEY (instance_hex, rel_path)
                );
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_geom_ov_hex ON geom_override_index(instance_hex);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_geom_ov_rel ON geom_override_index(rel_path);")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS geom_override_scanned_files (
                    rel_path TEXT PRIMARY KEY,
                    mtime REAL
                );
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS deformer_index (
                    instance_hex TEXT,
                    rel_path TEXT,
                    file_size INTEGER,
                    mtime REAL,
                    is_preset INTEGER,
                    is_slider INTEGER,
                    preset_type TEXT,
                    sub_name TEXT
                );
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_def_hex ON deformer_index(instance_hex);")
            cur = conn.cursor()
            cur.execute("PRAGMA table_info(deformer_index);")
            def_cols = [c[1] for c in cur.fetchall()]
            if def_cols and 'sub_name' not in def_cols:
                conn.execute("ALTER TABLE deformer_index ADD COLUMN sub_name TEXT;")
                conn.execute("DELETE FROM deformer_scanned_files;")
                conn.execute("DELETE FROM deformer_index;")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS deformer_scanned_files (
                    rel_path TEXT PRIMARY KEY,
                    mtime REAL
                );
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS trait_index (
                    instance_hex TEXT,
                    rel_path TEXT,
                    file_size INTEGER,
                    mtime REAL,
                    trait_name TEXT,
                    PRIMARY KEY (instance_hex, rel_path)
                );
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_trait_hex ON trait_index(instance_hex);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_trait_rel ON trait_index(rel_path);")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS trait_scanned_files (
                    rel_path TEXT PRIMARY KEY,
                    mtime REAL
                );
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS bb_index (
                    instance_hex TEXT,
                    rel_path TEXT,
                    file_size INTEGER,
                    mtime REAL,
                    sub_name TEXT,
                    PRIMARY KEY (instance_hex, rel_path)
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
            conn.execute("""
                CREATE TABLE IF NOT EXISTS geom_override_index (
                    instance_hex TEXT,
                    rel_path TEXT,
                    file_size INTEGER,
                    mtime REAL,
                    sub_name TEXT,
                    PRIMARY KEY (instance_hex, rel_path)
                );
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_geom_ov_hex ON geom_override_index(instance_hex);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_geom_ov_rel ON geom_override_index(rel_path);")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS geom_override_scanned_files (
                    rel_path TEXT PRIMARY KEY,
                    mtime REAL
                );
            """)


def _scan_pkg_for_tray_indexes(task):
    full_p, rel, f_mtime, need_casp, need_def, need_trait, need_bb, need_geom = task
    rows_casp = []
    rows_def = []
    rows_trait = []
    rows_bb = []
    rows_geom = []
    manifest_row = None

    try:
        from ts4.merge import MANIFEST_TYPE, parse_merge_manifest
        pkg = open_package(full_p)
        f_size = os.path.getsize(full_p)
        t_counts = pkg.type_counts()

        has_casp = need_casp and (enums.T_CASP in t_counts)
        has_def = need_def and any(t in _TRAY_DEFORMER_TYPES for t in t_counts)
        has_trait = need_trait and any(t in _TRAY_TRAIT_TYPES for t in t_counts)
        has_bb = need_bb and any(t in _TRAY_BB_TYPES for t in t_counts)
        has_geom = need_geom and (enums.T_GEOM in t_counts)

        pkg_merge_casp = {}
        pkg_merge_def = {}
        pkg_merge_geom = {}
        sub_names_list = None

        if (has_casp or has_def or need_bb or has_geom) and (MANIFEST_TYPE in t_counts):
            m_entries = pkg.by_type(MANIFEST_TYPE)
            if m_entries:
                try:
                    subs = parse_merge_manifest(pkg.read(m_entries[0]))
                    sub_names_list = [s.get('name') or '' for s in subs]
                    for s in subs:
                        s_n = s.get('name') or ''
                        s_cl = s_n[:-8] if s_n.lower().endswith('.package') else s_n
                        if has_def:
                            s_low = s_n.lower()
                            sub_types = set(k[0] for k in s.get('keys', ()))
                            sub_is_s = int('slider' in s_low or 0x8B18CA4F in sub_types or 0x8B18FF6E in sub_types)
                            sub_is_p = int(not sub_is_s and ('preset' in s_low or 0x5B282D45 in sub_types or enums.T_CAS_PRESET in sub_types or enums.T_SCULPT in sub_types or 0x067CAA11 in sub_types or 0xDB43E069 in sub_types or 0xC5F6763E in sub_types))
                            sub_p_tp = ''
                            if not sub_is_s:
                                if 'body' in s_low: sub_p_tp = 'Body Preset'
                                elif 'eye' in s_low: sub_p_tp = 'Eyes Preset'
                                elif 'nose' in s_low: sub_p_tp = 'Nose Preset'
                                elif 'mouth' in s_low or 'lip' in s_low: sub_p_tp = 'Mouth Preset'
                                elif 'ear' in s_low: sub_p_tp = 'Ears Preset'
                                elif 'cheek' in s_low: sub_p_tp = 'Cheeks Preset'
                                elif 'jaw' in s_low: sub_p_tp = 'Jaw Preset'
                                elif 'chin' in s_low: sub_p_tp = 'Chin Preset'
                                elif 'forehead' in s_low or 'head' in s_low: sub_p_tp = 'Head Preset'
                                elif 'brow' in s_low: sub_p_tp = 'Eyebrows Preset'
                                elif 0xDB43E069 in sub_types: sub_p_tp = 'Body Preset'
                                elif 0x067CAA11 in sub_types: sub_p_tp = 'Face Preset'
                        for rtype, _group, inst in s.get('keys', ()):
                            if rtype == enums.T_CASP or (has_bb and rtype in _TRAY_BB_TYPES):
                                pkg_merge_casp[inst] = s_cl
                            if has_def and rtype in _TRAY_DEFORMER_TYPES:
                                pkg_merge_def[inst] = (s_cl, sub_is_p, sub_is_s, sub_p_tp)
                            if has_geom and rtype == enums.T_GEOM and inst in _CANON_HEAD_GEOM_INSTANCES:
                                pkg_merge_geom[inst] = s_cl
                except Exception:
                    pass

        if need_bb:
            manifest_row = (rel, f_mtime, json.dumps(sub_names_list, ensure_ascii=False) if sub_names_list is not None else '[]')

        fname_lower = os.path.basename(full_p).lower()
        pkg_base = os.path.basename(rel)
        if has_def:
            is_p_pkg = int('preset' in fname_lower or enums.T_CAS_PRESET in t_counts or 0x5B282D45 in t_counts)
            is_s_pkg = int('slider' in fname_lower)
            p_tp_pkg = ''
            if 'body' in fname_lower: p_tp_pkg = 'Body Preset'
            elif 'eye' in fname_lower: p_tp_pkg = 'Eyes Preset'
            elif 'nose' in fname_lower: p_tp_pkg = 'Nose Preset'
            elif 'mouth' in fname_lower or 'lip' in fname_lower: p_tp_pkg = 'Mouth Preset'
            elif 'ear' in fname_lower: p_tp_pkg = 'Ears Preset'
            elif 'cheek' in fname_lower: p_tp_pkg = 'Cheeks Preset'
            elif 'jaw' in fname_lower: p_tp_pkg = 'Jaw Preset'
            elif 'chin' in fname_lower: p_tp_pkg = 'Chin Preset'

        if has_casp or has_def or has_trait or has_bb or has_geom:
            seen_geom_insts = set()
            for entry in pkg.entries:
                ek = entry.key
                et = ek.type
                if has_casp and et == enums.T_CASP:
                    hex_k = f"0x{ek.instance:016x}".lower()
                    rows_casp.append((hex_k, rel, f_size, f_mtime, pkg_merge_casp.get(ek.instance)))
                if has_geom and et == enums.T_GEOM and ek.instance in _CANON_HEAD_GEOM_INSTANCES and ek.instance not in seen_geom_insts:
                    seen_geom_insts.add(ek.instance)
                    hex_k = f"0x{ek.instance:016x}".lower()
                    rows_geom.append((hex_k, rel, f_size, f_mtime, pkg_merge_geom.get(ek.instance)))
                if has_bb and et in _TRAY_BB_TYPES and ek.instance:
                    hex_k = f"0x{ek.instance:016x}".lower()
                    rows_bb.append((hex_k, rel, f_size, f_mtime, pkg_merge_casp.get(ek.instance) or pkg_base))
                if has_def and et in _TRAY_DEFORMER_TYPES:
                    hex_k = f"0x{ek.instance:016x}".lower()
                    if ek.instance in pkg_merge_def:
                        s_cl, sub_is_p, sub_is_s, sub_p_tp = pkg_merge_def[ek.instance]
                        rows_def.append((hex_k, rel, f_size, f_mtime, sub_is_p, sub_is_s, sub_p_tp, s_cl))
                    else:
                        rows_def.append((hex_k, rel, f_size, f_mtime, is_p_pkg, is_s_pkg, p_tp_pkg, None))
                if has_trait and (et == 0xCB5FDDC7 or (et == 0x545AC67A and ek.group in (0x005FDD0C, 0x0017E8F6)) or et == 0x28B64838):
                    t_name = None
                    if et in (0xCB5FDDC7, 0x28B64838):
                        try:
                            raw_t = pkg.read(entry)
                            m_n = re.search(rb'<I\s+[^>]*\bn="([^"]+)"', raw_t)
                            if m_n:
                                t_name = m_n.group(1).decode('utf-8', errors='ignore')
                        except Exception:
                            pass
                    if not t_name:
                        t_name = pkg_base
                    h64 = f"0x{ek.instance:016x}".lower()
                    h32 = f"0x{(ek.instance & 0xFFFFFFFF):08x}".lower()
                    rows_trait.append((h64, rel, f_size, f_mtime, t_name))
                    if h32 != h64:
                        rows_trait.append((h32, rel, f_size, f_mtime, t_name))
    except Exception:
        pass

    return (
        rel, f_mtime,
        need_casp, need_def, need_trait, need_bb, need_geom,
        rows_casp, rows_def, rows_trait, rows_bb, rows_geom, manifest_row
    )


def ensure_tray_mods_index(mods_dir, extra_dirs=None, progress_callback=None, pct_start=35, pct_end=75):
    """
    Единый потокобезопасный (single-flight) многопоточный индексатор Mods для Tray (Семьи и Дома).
    За один проход обновляет casp_index, deformer_index, trait_index и bb_index.
    """
    if not mods_dir or not os.path.isdir(mods_dir):
        return False

    dirs_to_scan = [mods_dir]
    if extra_dirs:
        base_abs = os.path.normcase(os.path.abspath(mods_dir))
        for ed in extra_dirs:
            if ed and os.path.isdir(ed) and os.path.normcase(os.path.abspath(ed)) != base_abs:
                dirs_to_scan.append(ed)

    with _TRAY_MODS_SCAN_LOCK:
        conn = cache_db.get_connection()
        _ensure_tray_index_tables(conn)
        cur = conn.cursor()

        cur.execute("SELECT rel_path, mtime FROM casp_scanned_files;")
        casp_map = {r['rel_path']: r['mtime'] for r in cur.fetchall()}
        cur.execute("SELECT rel_path, mtime FROM deformer_scanned_files;")
        def_map = {r['rel_path']: r['mtime'] for r in cur.fetchall()}
        cur.execute("SELECT rel_path, mtime FROM trait_scanned_files;")
        trait_map = {r['rel_path']: r['mtime'] for r in cur.fetchall()}
        cur.execute("SELECT rel_path, mtime FROM bb_scanned_files;")
        bb_map = {r['rel_path']: r['mtime'] for r in cur.fetchall()}
        cur.execute("SELECT rel_path, mtime FROM geom_override_scanned_files;")
        geom_map = {r['rel_path']: r['mtime'] for r in cur.fetchall()}

        tasks = []
        seen_rels = set()
        seen_paths = set()
        for scan_root in dirs_to_scan:
            for r_dir, d_names, f_names in os.walk(scan_root):
                d_names[:] = [
                    d for d in d_names
                    if not d.startswith('.') and d.lower() not in ('tray', 'node_modules', '__pycache__', 'venv', '.git')
                ]
                for fn in f_names:
                    low = fn.lower()
                    if not low.endswith(('.package', '.packageoff')):
                        continue
                    full_p = os.path.join(r_dir, fn)
                    clean_norm = full_p.replace('\\', '/')
                    try:
                        rel = os.path.relpath(full_p, mods_dir).replace('\\', '/')
                    except ValueError:
                        rel = clean_norm
                    if rel in seen_rels:
                        continue
                    seen_rels.add(rel)
                    seen_paths.add(rel)
                    seen_paths.add(clean_norm)
                    try:
                        f_mtime = os.path.getmtime(full_p)
                    except OSError:
                        continue

                    n_casp = not ((rel in casp_map and abs(casp_map[rel] - f_mtime) < 1.0) or (clean_norm in casp_map and abs(casp_map[clean_norm] - f_mtime) < 1.0))
                    n_def = not ((rel in def_map and abs(def_map[rel] - f_mtime) < 1.0) or (clean_norm in def_map and abs(def_map[clean_norm] - f_mtime) < 1.0))
                    n_trait = not ((rel in trait_map and abs(trait_map[rel] - f_mtime) < 1.0) or (clean_norm in trait_map and abs(trait_map[clean_norm] - f_mtime) < 1.0))
                    n_bb = not ((rel in bb_map and abs(bb_map[rel] - f_mtime) < 1.0) or (clean_norm in bb_map and abs(bb_map[clean_norm] - f_mtime) < 1.0))
                    n_geom = not ((rel in geom_map and abs(geom_map[rel] - f_mtime) < 1.0) or (clean_norm in geom_map and abs(geom_map[clean_norm] - f_mtime) < 1.0))
                    if n_casp or n_def or n_trait or n_bb or n_geom:
                        tasks.append((full_p, rel, f_mtime, n_casp, n_def, n_trait, n_bb, n_geom))

        def _collect_stale_rels(scan_map):
            stale = []
            for k in scan_map.keys():
                if k in seen_paths:
                    continue
                k_norm = k.replace('\\', '/')
                if k_norm in seen_paths:
                    continue
                cand = k if os.path.isabs(k) else os.path.join(mods_dir, k)
                if not os.path.isfile(cand):
                    stale.append(k)
            return stale

        stale_casp_rels = _collect_stale_rels(casp_map)
        stale_def_rels = _collect_stale_rels(def_map)
        stale_trait_rels = _collect_stale_rels(trait_map)
        stale_bb_rels = _collect_stale_rels(bb_map)
        stale_geom_rels = _collect_stale_rels(geom_map)

        total_tasks = len(tasks)
        has_stale = bool(stale_casp_rels or stale_def_rels or stale_trait_rels or stale_bb_rels or stale_geom_rels)
        if total_tasks == 0 and not has_stale:
            return False

        all_casp = []
        all_def = []
        all_trait = []
        all_bb = []
        all_geom = []
        all_manifests = []
        sc_casp = []
        sc_def = []
        sc_trait = []
        sc_bb = []
        sc_geom = []
        rescanned_casp_rels = []
        rescanned_def_rels = []
        rescanned_trait_rels = []
        rescanned_bb_rels = []
        rescanned_geom_rels = []

        if total_tasks > 0:
            import time
            from concurrent.futures import ThreadPoolExecutor

            if progress_callback:
                try:
                    progress_callback(pct_start, 'indexing_mods', f"0/{total_tasks}")
                except Exception:
                    pass

            max_workers = min(8, max(2, os.cpu_count() or 4), total_tasks)
            done_count = 0
            last_report = time.monotonic()

            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                for res in pool.map(_scan_pkg_for_tray_indexes, tasks):
                    rel, f_mtime, n_casp, n_def, n_trait, n_bb, n_geom, rc, rd, rt, rb, rg, mr = res
                    clean_rel = os.path.join(mods_dir, rel).replace('\\', '/')
                    done_count += 1
                    if n_casp:
                        sc_casp.append((rel, f_mtime))
                        if rel in casp_map or clean_rel in casp_map:
                            rescanned_casp_rels.append(rel)
                        if rc: all_casp.extend(rc)
                    if n_def:
                        sc_def.append((rel, f_mtime))
                        if rel in def_map or clean_rel in def_map:
                            rescanned_def_rels.append(rel)
                        if rd: all_def.extend(rd)
                    if n_trait:
                        sc_trait.append((rel, f_mtime))
                        if rel in trait_map or clean_rel in trait_map:
                            rescanned_trait_rels.append(rel)
                        if rt: all_trait.extend(rt)
                    if n_bb:
                        sc_bb.append((rel, f_mtime))
                        if rel in bb_map or clean_rel in bb_map:
                            rescanned_bb_rels.append(rel)
                        if rb: all_bb.extend(rb)
                        if mr: all_manifests.append(mr)
                    if n_geom:
                        sc_geom.append((rel, f_mtime))
                        if rel in geom_map or clean_rel in geom_map:
                            rescanned_geom_rels.append(rel)
                        if rg: all_geom.extend(rg)

                    now = time.monotonic()
                    if progress_callback and (done_count % 60 == 0 or done_count == total_tasks or (now - last_report) >= 0.25):
                        last_report = now
                        pct = pct_start + int((done_count / max(1, total_tasks)) * (pct_end - pct_start))
                        try:
                            progress_callback(pct, 'indexing_mods', f"{done_count}/{total_tasks}")
                        except Exception:
                            pass

        def _delete_rels_batched(table_name, rel_list):
            if not rel_list:
                return
            for idx in range(0, len(rel_list), 500):
                ch = rel_list[idx:idx + 500]
                ph = ','.join('?' for _ in ch)
                conn.execute(f"DELETE FROM {table_name} WHERE rel_path IN ({ph})", ch)

        del_casp_rels = list(set(stale_casp_rels) | set(rescanned_casp_rels))
        del_def_rels = list(set(stale_def_rels) | set(rescanned_def_rels))
        del_trait_rels = list(set(stale_trait_rels) | set(rescanned_trait_rels))
        del_bb_rels = list(set(stale_bb_rels) | set(rescanned_bb_rels))
        del_geom_rels = list(set(stale_geom_rels) | set(rescanned_geom_rels))

        with cache_db._write_lock:
            with conn:
                _delete_rels_batched('casp_index', del_casp_rels)
                _delete_rels_batched('casp_scanned_files', stale_casp_rels)
                _delete_rels_batched('deformer_index', del_def_rels)
                _delete_rels_batched('deformer_scanned_files', stale_def_rels)
                _delete_rels_batched('trait_index', del_trait_rels)
                _delete_rels_batched('trait_scanned_files', stale_trait_rels)
                _delete_rels_batched('bb_index', del_bb_rels)
                _delete_rels_batched('bb_scanned_files', stale_bb_rels)
                _delete_rels_batched('bb_merge_manifests', stale_bb_rels)
                _delete_rels_batched('geom_override_index', del_geom_rels)
                _delete_rels_batched('geom_override_scanned_files', stale_geom_rels)
                if all_casp:
                    conn.executemany(
                        "INSERT OR REPLACE INTO casp_index (instance_hex, rel_path, file_size, mtime, sub_name) VALUES (?, ?, ?, ?, ?)",
                        all_casp
                    )
                if sc_casp:
                    conn.executemany("INSERT OR REPLACE INTO casp_scanned_files (rel_path, mtime) VALUES (?, ?)", sc_casp)
                if all_def:
                    conn.executemany(
                        "INSERT INTO deformer_index (instance_hex, rel_path, file_size, mtime, is_preset, is_slider, preset_type, sub_name) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        all_def
                    )
                if sc_def:
                    conn.executemany("INSERT OR REPLACE INTO deformer_scanned_files (rel_path, mtime) VALUES (?, ?)", sc_def)
                if all_trait:
                    conn.executemany(
                        "INSERT OR REPLACE INTO trait_index (instance_hex, rel_path, file_size, mtime, trait_name) VALUES (?, ?, ?, ?, ?)",
                        all_trait
                    )
                if sc_trait:
                    conn.executemany("INSERT OR REPLACE INTO trait_scanned_files (rel_path, mtime) VALUES (?, ?)", sc_trait)
                if all_bb:
                    conn.executemany(
                        "INSERT OR REPLACE INTO bb_index (instance_hex, rel_path, file_size, mtime, sub_name) VALUES (?, ?, ?, ?, ?)",
                        all_bb
                    )
                if sc_bb:
                    conn.executemany("INSERT OR REPLACE INTO bb_scanned_files (rel_path, mtime) VALUES (?, ?)", sc_bb)
                if all_manifests:
                    conn.executemany(
                        "INSERT OR REPLACE INTO bb_merge_manifests (rel_path, mtime, sub_names_json) VALUES (?, ?, ?)",
                        all_manifests
                    )
                if all_geom:
                    conn.executemany(
                        "INSERT OR REPLACE INTO geom_override_index (instance_hex, rel_path, file_size, mtime, sub_name) VALUES (?, ?, ?, ?, ?)",
                        all_geom
                    )
                if sc_geom:
                    conn.executemany("INSERT OR REPLACE INTO geom_override_scanned_files (rel_path, mtime) VALUES (?, ?)", sc_geom)
        return True

def _get_dir_file_names(target_dir):
    if not target_dir or not os.path.isdir(target_dir):
        return []
    try:
        mtime = os.path.getmtime(target_dir)
    except OSError:
        mtime = 0
    with _DIR_NAMES_LOCK:
        cached = _DIR_NAMES_CACHE.get(target_dir)
        if cached and cached[0] == mtime:
            return cached[1]
    try:
        with os.scandir(target_dir) as it:
            names = [e.name for e in it if e.is_file()]
    except OSError:
        try:
            names = [f for f in os.listdir(target_dir) if os.path.isfile(os.path.join(target_dir, f))]
        except OSError:
            names = []
    with _DIR_NAMES_LOCK:
        _DIR_NAMES_CACHE[target_dir] = (mtime, names)
        if len(_DIR_NAMES_CACHE) > 30:
            _DIR_NAMES_CACHE.pop(next(iter(_DIR_NAMES_CACHE)))
    return names


# Официальные паки The Sims 4 (Код -> Названия RU / EN)
PACK_NAMES = {
    # Дополнения (Expansion Packs)
    'EP01': {'ru': 'На работу!', 'en': 'Get to Work'},
    'EP02': {'ru': 'Веселимся вместе!', 'en': 'Get Together'},
    'EP03': {'ru': 'Жизнь в городе', 'en': 'City Living'},
    'EP04': {'ru': 'Кошки и собаки', 'en': 'Cats & Dogs'},
    'EP05': {'ru': 'Времена года', 'en': 'Seasons'},
    'EP06': {'ru': 'Путь к славе', 'en': 'Get Famous'},
    'EP07': {'ru': 'Жизнь на острове', 'en': 'Island Living'},
    'EP08': {'ru': 'В университете', 'en': 'Discover University'},
    'EP09': {'ru': 'Экологичная жизнь', 'en': 'Eco Lifestyle'},
    'EP10': {'ru': 'Снежные просторы', 'en': 'Snowy Escape'},
    'EP11': {'ru': 'Загородная жизнь', 'en': 'Cottage Living'},
    'EP12': {'ru': 'Старшая школа', 'en': 'High School Years'},
    'EP13': {'ru': 'Жизненный путь', 'en': 'Growing Together'},
    'EP14': {'ru': 'Конное ранчо', 'en': 'Horse Ranch'},
    'EP15': {'ru': 'Сдается!', 'en': 'For Rent'},
    'EP16': {'ru': 'Стрелы купидона', 'en': 'Lovestruck'},
    'EP17': {'ru': 'Жизнь и смерть', 'en': 'Life & Death'},

    # Игровые наборы (Game Packs)
    'GP01': {'ru': 'В поход!', 'en': 'Outdoor Retreat'},
    'GP02': {'ru': 'День спа', 'en': 'Spa Day'},
    'GP03': {'ru': 'В ресторане', 'en': 'Dine Out'},
    'GP04': {'ru': 'Вампиры', 'en': 'Vampires'},
    'GP05': {'ru': 'Родители', 'en': 'Parenthood'},
    'GP06': {'ru': 'Приключения в джунглях', 'en': 'Jungle Adventure'},
    'GP07': {'ru': 'Стрейнджервиль', 'en': 'StrangerVille'},
    'GP08': {'ru': 'Мир магии', 'en': 'Realm of Magic'},
    'GP09': {'ru': 'Star Wars: Путешествие на Батуу', 'en': 'Star Wars: Journey to Batuu'},
    'GP10': {'ru': 'Интерьер мечты', 'en': 'Dream Home Decorator'},
    'GP11': {'ru': 'Свадебные истории', 'en': 'My Wedding Stories'},
    'GP12': {'ru': 'Оборотни', 'en': 'Werewolves'},

    # Каталоги (Stuff Packs)
    'SP01': {'ru': 'Роскошная вечеринка', 'en': 'Luxury Party Stuff'},
    'SP02': {'ru': 'Внутренний дворик', 'en': 'Perfect Patio Stuff'},
    'SP03': {'ru': 'Классная кухня', 'en': 'Cool Kitchen Stuff'},
    'SP04': {'ru': 'Жуткие вещи', 'en': 'Spooky Stuff'},
    'SP05': {'ru': 'Домашний кинотеатр', 'en': 'Movie Hangout Stuff'},
    'SP06': {'ru': 'Романтический сад', 'en': 'Romantic Garden Stuff'},
    'SP07': {'ru': 'Детская комната', 'en': 'Kids Room Stuff'},
    'SP08': {'ru': 'На заднем дворе', 'en': 'Backyard Stuff'},
    'SP09': {'ru': 'Гламурный винтаж', 'en': 'Vintage Glamour Stuff'},
    'SP10': {'ru': 'Вечер боулинга', 'en': 'Bowling Night Stuff'},
    'SP11': {'ru': 'Фитнес', 'en': 'Fitness Stuff'},
    'SP12': {'ru': 'Детские вещи', 'en': 'Toddler Stuff'},
    'SP13': {'ru': 'День стирки', 'en': 'Laundry Day Stuff'},
    'SP14': {'ru': 'Мой первый питомец', 'en': 'My First Pet Stuff'},
    'SP15': {'ru': 'Москино', 'en': 'Moschino Stuff'},
    'SP16': {'ru': 'Компактная жизнь', 'en': 'Tiny Living Stuff'},
    'SP17': {'ru': 'Нарядные нитки', 'en': 'Nifty Knitting Stuff'},
    'SP18': {'ru': 'Паранормальное', 'en': 'Paranormal Stuff'},
    'SP19': {'ru': 'Кулинарные страсти', 'en': 'Home Chef Hustle Stuff'},
    'SP20': {'ru': 'Сияние самоцветов', 'en': 'Crystal Creations Stuff'},

    # Комплекты (Kits)
    'SP21': {'ru': 'Наряды из прошлого', 'en': 'Throwback Fit Kit'},
    'SP22': {'ru': 'Сельская кухня', 'en': 'Country Kitchen Kit'},
    'SP23': {'ru': 'Ни пылинки', 'en': 'Bust the Dust Kit'},
    'SP24': {'ru': 'Оазис', 'en': 'Courtyard Oasis Kit'},
    'SP25': {'ru': 'Лофт', 'en': 'Industrial Loft Kit'},
    'SP26': {'ru': 'Фэшн-стрит', 'en': 'Fashion Street Kit'},
    'SP27': {'ru': 'Стиль Инчхона', 'en': 'Incheon Arrivals Kit'},
    'SP28': {'ru': 'Мужская мода', 'en': 'Modern Menswear Kit'},
    'SP29': {'ru': 'Карнавал', 'en': 'Carnaval Streetwear Kit'},
    'SP30': {'ru': 'Максимализм в интерьере', 'en': 'Decor to the Max Kit'},
    'SP31': {'ru': 'Полуночный шик', 'en': 'Moonlight Chic Kit'},
    'SP32': {'ru': 'Маленькие туристы', 'en': 'Little Campers Kit'},
    'SP33': {'ru': 'Первые наряды', 'en': 'First Fits Kit'},
    'SP34': {'ru': 'Роскоши пустыни', 'en': 'Desert Luxe Kit'},
    'SP35': {'ru': 'Пастельные тона', 'en': 'Pastel Pop Kit'},
    'SP36': {'ru': 'Беспорядок в комнатах', 'en': 'Everyday Clutter Kit'},
    'SP37': {'ru': 'Ванные принадлежности', 'en': 'Bathroom Clutter Kit'},
    'SP38': {'ru': 'Симтимная мода', 'en': 'Simtimates Collection Kit'},
    'SP39': {'ru': 'Теплица мечты', 'en': 'Greenhouse Haven Kit'},
    'SP40': {'ru': 'Сокровища из подвала', 'en': 'Basement Treasures Kit'},
    'SP41': {'ru': 'Возвращение гранжа', 'en': 'Grunge Revival Kit'},
    'SP42': {'ru': 'Уголок для чтения', 'en': 'Book Nook Kit'},
    'SP43': {'ru': 'У бассейна', 'en': 'Poolside Splash Kit'},
    'SP44': {'ru': 'Современная роскошь', 'en': 'Modern Luxe Kit'},
    'SP45': {'ru': 'Праздничный стиль', 'en': 'Goth Galore Kit'},
    'SP46': {'ru': 'Замковое поместье', 'en': 'Castle Estate Kit'},
    'SP47': {'ru': 'Городская мода', 'en': 'Urban Homage Kit'},
    'SP48': {'ru': 'Праздник вечеринок', 'en': 'Party Essentials Kit'},
    'SP49': {'ru': 'Бистро Ривьера', 'en': 'Riviera Retreat Kit'},
    'SP50': {'ru': 'Уютное бистро', 'en': 'Cozy Bistro Kit'},
    'SP51': {'ru': 'Художественная студия', 'en': 'Artist Studio Kit'},
    'SP52': {'ru': 'Детская сказка', 'en': 'Storybook Nursery Kit'},
    'SP53': {'ru': 'Пижамная вечеринка', 'en': 'Sweet Slumber Party Kit'},
    'SP54': {'ru': 'Уютный китч', 'en': 'Cozy Kitsch Kit'},

    # Бесплатные наборы
    'FP01': {'ru': 'Праздничный', 'en': 'Holiday Celebration Pack'},
}

# Коды паков из enum Protobuf Consts_pb2
PACK_ENUM_MAP = {
    1: 'SP01', 2: 'GP01', 3: 'EP01', 4: 'SP02', 5: 'FP01', 6: 'GP02', 7: 'SP03', 8: 'SP04',
    9: 'EP02', 10: 'GP03', 11: 'SP05', 12: 'SP06', 13: 'SP07', 14: 'SP08', 15: 'SP09',
    16: 'SP10', 17: 'GP04', 18: 'GP05', 19: 'GP06', 20: 'GP07', 21: 'SP11', 22: 'SP12',
    23: 'GP10', 24: 'SP13', 25: 'SP14', 26: 'EP05', 27: 'EP06', 28: 'SP15', 29: 'EP08',
    30: 'GP08', 31: 'EP10', 32: 'SP11', 33: 'GP09', 34: 'SP16', 35: 'SP17', 36: 'EP09',
    37: 'SP18', 38: 'SP19', 39: 'SP20', 40: 'SP21', 41: 'SP22', 42: 'EP11', 43: 'GP11',
    44: 'SP23', 45: 'SP24', 46: 'SP25', 47: 'SP26', 48: 'SP27', 49: 'SP28', 50: 'SP29',
    51: 'SP30', 52: 'SP31', 53: 'EP12', 54: 'GP12', 55: 'SP32', 56: 'SP33', 57: 'SP34',
    58: 'SP35', 59: 'SP36', 60: 'SP37', 61: 'EP13', 62: 'SP38', 63: 'SP39', 64: 'SP40',
    65: 'EP14', 67: 'SP41', 68: 'SP42', 69: 'SP43', 70: 'EP15', 71: 'SP44',
    72: 'SP45', 73: 'SP46', 74: 'EP16', 75: 'SP47', 76: 'SP48', 77: 'SP49', 78: 'SP50',
}

# Типы заведений/участков (VenueType ID -> Названия RU / EN)
VENUE_NAMES = {
    28614: {'ru': 'Жилой дом', 'en': 'Residential', 'icon': '🏠'},
    123794: {'ru': 'Бассейн', 'en': 'Pool', 'icon': '🏊'},
    16870: {'ru': 'Бар', 'en': 'Bar', 'icon': '🍸'},
    16876: {'ru': 'Коктейль-бар', 'en': 'Lounge', 'icon': '🍹'},
    16875: {'ru': 'Ночной клуб', 'en': 'Nightclub', 'icon': '🎶'},
    16869: {'ru': 'Музей', 'en': 'Museum', 'icon': '🏛️'},
    16873: {'ru': 'Парк', 'en': 'Park', 'icon': '🌳'},
    16874: {'ru': 'Спортзал', 'en': 'Gym', 'icon': '🏋️'},
    16871: {'ru': 'Библиотека', 'en': 'Library', 'icon': '📚'},
    16872: {'ru': 'Универсальный', 'en': 'Generic', 'icon': '📍'},
    110576: {'ru': 'Кафе', 'en': 'Cafe', 'icon': '☕'},
    130526: {'ru': 'Ресторан', 'en': 'Restaurant', 'icon': '🍽️'},
    158847: {'ru': 'Ветклиника', 'en': 'Vet Clinic', 'icon': '🐾'},
    229251: {'ru': 'Крошечный жилой дом', 'en': 'Tiny Home Residential', 'icon': '🏡'},
    223944: {'ru': 'Студенческое общежитие', 'en': 'University Housing', 'icon': '🎓'},
    231104: {'ru': 'Общественное пространство', 'en': 'Community Space', 'icon': '🤝'},
    247264: {'ru': 'Онсэн', 'en': 'Onsen Bathhouse', 'icon': '♨️'},
    258834: {'ru': 'Место для свадеб', 'en': 'Wedding Venue', 'icon': '💒'},
    286566: {'ru': 'Секонд-хенд и чайная', 'en': 'Thrift and Bubble Tea Store', 'icon': '🧋'},
    278305: {'ru': 'Старшая школа', 'en': 'High School', 'icon': '🏫'},
    278306: {'ru': 'Зрительный зал', 'en': 'Auditorium', 'icon': '🎭'},
    339737: {'ru': 'Съемное жилье', 'en': 'Rental Residential', 'icon': '🏢'},
}

AGE_MAP = {
    1: {'ru': 'Новорожденный', 'en': 'Baby', 'key': 'baby'},
    2: {'ru': 'Малыш', 'en': 'Toddler', 'key': 'toddler'},
    4: {'ru': 'Ребенок', 'en': 'Child', 'key': 'child'},
    8: {'ru': 'Подросток', 'en': 'Teen', 'key': 'teen'},
    16: {'ru': 'Молодой', 'en': 'Young Adult', 'key': 'young_adult'},
    32: {'ru': 'Взрослый', 'en': 'Adult', 'key': 'adult'},
    64: {'ru': 'Пожилой', 'en': 'Elder', 'key': 'elder'},
    128: {'ru': 'Младенец', 'en': 'Infant', 'key': 'infant'},
}

GENDER_MAP = {
    4096: {'ru': 'Мужской', 'en': 'Male', 'icon': '♂', 'key': 'male'},
    8192: {'ru': 'Женский', 'en': 'Female', 'icon': '♀', 'key': 'female'},
}

SPECIES_MAP = {
    1: {'ru': 'Человек', 'en': 'Human', 'icon': '👤', 'key': 'human'},
    2: {'ru': 'Собака', 'en': 'Dog', 'icon': '🐕', 'key': 'dog'},
    3: {'ru': 'Кошка', 'en': 'Cat', 'icon': '🐈', 'key': 'cat'},
    4: {'ru': 'Малая собака', 'en': 'Small Dog', 'icon': '🐕', 'key': 'dog', 'isLittleDog': True},
    5: {'ru': 'Лиса', 'en': 'Fox', 'icon': '🦊', 'key': 'dog', 'isFox': True},
    6: {'ru': 'Лошадь', 'en': 'Horse', 'icon': '🐎', 'key': 'horse'},
}

# The Sims 4 CAS Outfit Categories (from game enum sims.outfits.outfit_enums.OutfitCategory)
OUTFIT_CATEGORIES = {
    0: {'key': 'everyday', 'ru': 'Повседневная', 'en': 'Everyday', 'icon': '☀️', 'order': 0, 'isMain': True},
    1: {'key': 'formal', 'ru': 'Костюм', 'en': 'Formal', 'icon': '🎩', 'order': 1, 'isMain': True},
    2: {'key': 'athletic', 'ru': 'Спортивный', 'en': 'Athletic', 'icon': '🏃', 'order': 2, 'isMain': True},
    3: {'key': 'sleep', 'ru': 'Для сна', 'en': 'Sleep', 'icon': '🌙', 'order': 3, 'isMain': True},
    4: {'key': 'party', 'ru': 'Праздничный', 'en': 'Party', 'icon': '🎉', 'order': 4, 'isMain': True},
    5: {'key': 'bathing', 'ru': 'Ванна / Душ', 'en': 'Bathing', 'icon': '🛁', 'order': 8, 'isMain': False},
    6: {'key': 'career', 'ru': 'Карьера', 'en': 'Career', 'icon': '💼', 'order': 9, 'isMain': False},
    7: {'key': 'situation', 'ru': 'Ситуация', 'en': 'Situation', 'icon': '🎭', 'order': 10, 'isMain': False},
    8: {'key': 'special', 'ru': 'Особый', 'en': 'Special', 'icon': '✨', 'order': 11, 'isMain': False},
    9: {'key': 'swimwear', 'ru': 'Купальный', 'en': 'Swimwear', 'icon': '🩱', 'order': 5, 'isMain': True},
    10: {'key': 'hotweather', 'ru': 'Жаркая погода', 'en': 'Hot Weather', 'icon': '🌡️', 'order': 6, 'isMain': True},
    11: {'key': 'coldweather', 'ru': 'Холодная погода', 'en': 'Cold Weather', 'icon': '❄️', 'order': 7, 'isMain': True},
    12: {'key': 'batuu', 'ru': 'Батуу', 'en': 'Batuu', 'icon': '🪐', 'order': 12, 'isMain': False},
    13: {'key': 'small_business', 'ru': 'Бизнес', 'en': 'Business', 'icon': '🏪', 'order': 13, 'isMain': False},
}


def parse_varint(data, pos):
    res = 0
    shift = 0
    while True:
        if pos >= len(data):
            raise IndexError("Unexpected end of data parsing varint")
        b = data[pos]
        pos += 1
        res |= (b & 0x7F) << shift
        shift += 7
        if not (b & 0x80):
            break
    return res, pos


def parse_proto(data, pos=0, end=None, max_depth=3, depth=0):
    """
    Универсальный чистый парсер Protobuf без внешних зависимостей.
    Возвращает список кортежей (field_num, wire_type_name, value).
    Поддерживает wire types 0 (varint), 1 (fixed64), 2 (length-delimited), 3/4 (groups), 5 (fixed32).
    """
    if end is None:
        end = len(data)
    fields = []
    while pos < end:
        try:
            tag, pos = parse_varint(data, pos)
        except Exception:
            break
        field_num = tag >> 3
        wire_type = tag & 0x7
        if wire_type == 0:
            try:
                val, pos = parse_varint(data, pos)
            except Exception:
                break
            fields.append((field_num, "varint", val))
        elif wire_type == 1:
            if pos + 8 > end:
                break
            val = struct.unpack("<Q", data[pos:pos+8])[0]
            pos += 8
            fields.append((field_num, "fixed64", val))
        elif wire_type == 2:
            try:
                length, pos = parse_varint(data, pos)
            except Exception:
                break
            if pos + length > end:
                break
            chunk = data[pos:pos+length]
            pos += length
            # Попытка декодировать как валидную UTF-8 строку
            try:
                s = chunk.decode("utf-8")
                if all(c.isprintable() or c in "\r\n\t " for c in s) and len(s) > 0:
                    fields.append((field_num, "string", s))
                    continue
            except Exception:
                pass
            # Попытка разобрать как вложенное сообщение Protobuf
            if depth < max_depth and len(chunk) > 1:
                try:
                    sub = parse_proto(chunk, 0, len(chunk), max_depth, depth + 1)
                    if len(sub) > 0:
                        fields.append((field_num, "msg", sub))
                        continue
                except Exception:
                    pass
            fields.append((field_num, "bytes", chunk))
        elif wire_type == 3:
            # START_GROUP (Proto2)
            group_fields, pos = parse_group(data, pos, end, field_num, max_depth, depth + 1)
            fields.append((field_num, "group", group_fields))
        elif wire_type == 4:
            # END_GROUP (Proto2)
            break
        elif wire_type == 5:
            if pos + 4 > end:
                break
            val = struct.unpack("<I", data[pos:pos+4])[0]
            pos += 4
            fields.append((field_num, "fixed32", val))
        else:
            break
    return fields


def parse_group(data, pos, end, group_fn, max_depth=3, depth=0):
    """
    Парсит поля группы Protobuf (wire type 3) до закрывающего тега END_GROUP (wire type 4).
    """
    fields = []
    while pos < end:
        try:
            tag, pos = parse_varint(data, pos)
        except Exception:
            break
        field_num = tag >> 3
        wire_type = tag & 0x7
        if wire_type == 4 and field_num == group_fn:
            return fields, pos
        if wire_type == 0:
            try:
                val, pos = parse_varint(data, pos)
            except Exception:
                break
            fields.append((field_num, "varint", val))
        elif wire_type == 1:
            if pos + 8 > end:
                break
            val = struct.unpack("<Q", data[pos:pos+8])[0]
            pos += 8
            fields.append((field_num, "fixed64", val))
        elif wire_type == 2:
            try:
                length, pos = parse_varint(data, pos)
            except Exception:
                break
            if pos + length > end:
                break
            chunk = data[pos:pos+length]
            pos += length
            try:
                s = chunk.decode("utf-8")
                if all(c.isprintable() or c in "\r\n\t " for c in s) and len(s) > 0:
                    fields.append((field_num, "string", s))
                    continue
            except Exception:
                pass
            if depth < max_depth and len(chunk) > 1:
                try:
                    sub = parse_proto(chunk, 0, len(chunk), max_depth, depth + 1)
                    if len(sub) > 0:
                        fields.append((field_num, "msg", sub))
                        continue
                except Exception:
                    pass
            fields.append((field_num, "bytes", chunk))
        elif wire_type == 3:
            subg, pos = parse_group(data, pos, end, field_num, max_depth, depth + 1)
            fields.append((field_num, "group", subg))
        elif wire_type == 4:
            break
        elif wire_type == 5:
            if pos + 4 > end:
                break
            val = struct.unpack("<I", data[pos:pos+4])[0]
            pos += 4
            fields.append((field_num, "fixed32", val))
        else:
            break
    return fields, pos


def parse_outfit_data(outfit_item):
    """
    Парсит структуру наряда (Outfit) из protobuf Tag 21.
    Возвращает (outfit_id, category, parts, slots).
    parts - список uint64 instance ID CAS-деталей.
    slots - список int кодов слотов (BodyType).
    """
    outfit_id = 0
    category = 0
    parts = []
    slots = []

    def _extract_from_packed(chunk, fn):
        res = []
        pos = 0
        while pos < len(chunk):
            try:
                tag, pos = parse_varint(chunk, pos)
                if (tag >> 3) == 1 and (tag & 7) == 2:
                    l, pos = parse_varint(chunk, pos)
                    pdata = chunk[pos:pos+l]
                    pos += l
                    if fn == 5:
                        for i in range(0, len(pdata) - 7, 8):
                            res.append(struct.unpack("<Q", pdata[i:i+8])[0])
                    elif fn == 7:
                        res.extend(list(pdata))
                else:
                    break
            except Exception:
                break
        return res

    if outfit_item[1] == 'msg':
        f_map = {sf[0]: sf for sf in outfit_item[2]}
        if 1 in f_map and f_map[1][1] in ('varint', 'fixed64'):
            outfit_id = f_map[1][2]
        if 2 in f_map and f_map[2][1] == 'varint':
            category = f_map[2][2]
        if 5 in f_map and f_map[5][1] == 'bytes':
            parts = _extract_from_packed(f_map[5][2], 5)
        if 7 in f_map and f_map[7][1] == 'bytes':
            slots = _extract_from_packed(f_map[7][2], 7)
    elif outfit_item[1] == 'bytes':
        raw = outfit_item[2]
        pos = 0
        end = len(raw)
        while pos < end:
            try:
                b, pos = parse_varint(raw, pos)
            except Exception:
                break
            fn = b >> 3
            wt = b & 7
            if wt == 0:
                v, pos = parse_varint(raw, pos)
                if fn == 1:
                    outfit_id = v
                elif fn == 2:
                    category = v
            elif wt == 1:
                v = struct.unpack("<Q", raw[pos:pos+8])[0]
                pos += 8
                if fn == 1:
                    outfit_id = v
            elif wt == 2:
                l, pos = parse_varint(raw, pos)
                chunk = raw[pos:pos+l]
                pos += l
                if fn == 5:
                    parts = _extract_from_packed(chunk, 5)
                elif fn == 7:
                    slots = _extract_from_packed(chunk, 7)
            elif wt == 5:
                pos += 4
            else:
                break

    return outfit_id, category, parts, slots


def extract_outfit_parts(outfit_bytes):
    """
    Обратная совместимость: извлекает parts и slots из сырых байт наряда.
    """
    _, _, parts, slots = parse_outfit_data((0, 'bytes', outfit_bytes))
    return parts, slots


def _encode_tray_png_to_webp(png_bytes, bg_color=(16, 22, 36)):
    """Кодирует PNG-байты Tray-превью в компактный WebP (накладывая альфу на bg_color)."""
    try:
        from PIL import Image, ImageFile
        import io
        ImageFile.LOAD_TRUNCATED_IMAGES = True
        with Image.open(io.BytesIO(png_bytes)) as pimg:
            if pimg.mode in ('RGBA', 'LA') or 'transparency' in pimg.info:
                rgba = pimg.convert('RGBA')
                bg = Image.new('RGB', rgba.size, bg_color)
                bg.paste(rgba, (0, 0), rgba.getchannel('A'))
                im = bg
            else:
                im = pimg.convert('RGB')
            out = io.BytesIO()
            im.save(out, 'WEBP', quality=85, method=2)
            return out.getvalue()
    except Exception:
        return None


def _apply_tray_alpha_if_present(payload, bg_color=(16, 22, 36)):
    """
    Извлекает встроенную PNG альфа-маску (сегмент APP0 'ALFA' в JFIF The Sims 4)
    и накладывает её на RGB-изображение поверх тёмного фона интерфейса,
    убирая белый фон и размытую окантовку краёв сима.
    Для портретов с альфа-маской возвращает WebP bytes (.webp); при отсутствии альфа-маски
    (дома/комнаты .bpi/.rmi) возвращает исходный JPEG payload без перекодирования.
    """
    if not payload or not payload.startswith(b'\xff\xd8\xff'):
        return payload
    png_start = -1
    alfa_idx = payload.find(b'ALFA')
    if alfa_idx != -1:
        png_start = payload.find(b'\x89PNG\r\n\x1a\n', alfa_idx)
    if png_start == -1:
        png_start = payload.find(b'\x89PNG\r\n\x1a\n', 4)
    if png_start == -1:
        return payload

    png_end = payload.find(b'IEND', png_start)
    if png_end == -1:
        return payload

    mask_bytes = payload[png_start:png_end + 8]
    try:
        from PIL import Image, ImageFile
        import io
        ImageFile.LOAD_TRUNCATED_IMAGES = True
        with Image.open(io.BytesIO(payload)) as c_im:
            color_img = c_im.convert('RGB')
        with Image.open(io.BytesIO(mask_bytes)) as a_im:
            if a_im.mode == 'L':
                alpha_mask = a_im.copy()
            elif a_im.mode in ('RGBA', 'LA'):
                alpha_mask = a_im.getchannel('A')
            else:
                alpha_mask = a_im.convert('L')

        if alpha_mask.size != color_img.size:
            alpha_mask = alpha_mask.resize(color_img.size, Image.Resampling.LANCZOS)

        extrema = alpha_mask.getextrema()
        if extrema and extrema[0] < 252:
            bg_img = Image.new('RGB', color_img.size, bg_color)
            bg_img.paste(color_img, (0, 0), alpha_mask)
            out = io.BytesIO()
            bg_img.save(out, 'WEBP', quality=85, method=2)
            return out.getvalue()
    except Exception:
        pass
    return payload


def decrypt_tray_image(file_path):
    """
    Расшифровывает .hhi, .sgi, .bpi или .rmi изображение.
    Для портретов симов и семей (.hhi, .sgi), содержащих встроенную альфа-маску ALFA,
    отсекает размытую окантовку краёв и белый фон, накладывая силуэт на тёмный фон и сохраняя в WebP (.webp).
    Для домов и комнат (.bpi, .rmi) без альфа-маски возвращает исходный JPEG (.jpg) без перекодирования.
    """
    if not os.path.isfile(file_path):
        return None
    try:
        with open(file_path, 'rb') as f:
            data = f.read()

        # 1. Проверяем, не является ли файл уже открытым JPEG или PNG
        if data.startswith(b'\xff\xd8\xff'):
            return _apply_tray_alpha_if_present(data)
        if data.startswith(b'\x89PNG\r\n\x1a\n'):
            return _encode_tray_png_to_webp(data)

        if len(data) < 24:
            return None

        raw_payload = data[24:]
        key_len = len(TRAY_XOR_KEY)
        key_repeat = (TRAY_XOR_KEY * ((len(raw_payload) // key_len) + 1))[:len(raw_payload)]
        payload = (int.from_bytes(raw_payload, 'little') ^ int.from_bytes(key_repeat, 'little')).to_bytes(len(raw_payload), 'little')

        if payload.startswith(b'\xff\xd8\xff'):
            return _apply_tray_alpha_if_present(payload)

        if payload.startswith(b'\x89PNG\r\n\x1a\n'):
            return _encode_tray_png_to_webp(payload)

        return None
    except Exception:
        return None


def get_cached_tray_image(file_path):
    """
    Возвращает путь к кэшированному расшифрованному файлу изображения (.webp для обработанных
    портретов или .jpg для домов/комнат и legacy-кэша), создавая его при необходимости в .cache/thumb/.
    Использует атомарную запись через временный файл для защиты от гонок потоков.
    """
    if not file_path or not os.path.isfile(file_path):
        return None
    try:
        mtime = int(os.path.getmtime(file_path))
    except OSError:
        mtime = 0
    h = hashlib.md5(file_path.encode('utf-8', 'ignore')).hexdigest()
    cache_dir = os.path.join(CACHE_ROOT, 'thumb')
    os.makedirs(cache_dir, exist_ok=True)

    cache_base = os.path.join(cache_dir, f"tray_{h}_{mtime}_v5")
    cache_webp = f"{cache_base}.webp"
    cache_jpg = f"{cache_base}.jpg"
    check_order = (cache_jpg, cache_webp) if file_path.lower().endswith(('.bpi', '.rmi')) else (cache_webp, cache_jpg)
    for existing in check_order:
        if os.path.isfile(existing):
            try:
                if os.path.getsize(existing) > 0:
                    return existing
            except OSError:
                pass

    img_bytes = decrypt_tray_image(file_path)
    if not img_bytes:
        return None

    if img_bytes[:4] == b'RIFF' and img_bytes[8:12] == b'WEBP':
        cache_target = cache_webp
    elif img_bytes.startswith(b'\x89PNG\r\n\x1a\n'):
        cache_target = f"{cache_base}.png"
    else:
        cache_target = cache_jpg

    # Удаляем устаревшие кэш-файлы v3/v4 (.jpg, .png и .webp) если они присутствовали
    for old_ver in ('v3', 'v4'):
        for old_ext in ('jpg', 'png', 'webp'):
            old_p = os.path.join(cache_dir, f"tray_{h}_{mtime}_{old_ver}.{old_ext}")
            if os.path.isfile(old_p):
                try:
                    os.remove(old_p)
                except OSError:
                    pass

    temp_target = os.path.join(cache_dir, f"tmp_{uuid.uuid4().hex}_{os.path.basename(cache_target)}")
    try:
        with open(temp_target, 'wb') as f:
            f.write(img_bytes)
        os.replace(temp_target, cache_target)
        return cache_target
    except Exception:
        if os.path.isfile(temp_target):
            try:
                os.remove(temp_target)
            except OSError:
                pass
        if os.path.isfile(cache_target) and os.path.getsize(cache_target) > 0:
            return cache_target
        return None



def parse_trayitem(file_path):
    """
    Парсит файл .trayitem.
    Возвращает словарь с метаданными (семья, лот или комната):
      name, description, creator, created_date, funds/price, packs,
      itemType (1=household, 2=lot, 3=room),
      sizeX, sizeZ, bedrooms, bathrooms, venueType, isRoom, isLot, isModded
    """
    if not file_path or not os.path.isfile(file_path):
        return None
    try:
        with open(file_path, 'rb') as f:
            data = f.read()
        if len(data) < 8:
            return None
        proto_size = struct.unpack("<I", data[4:8])[0]
        fields = parse_proto(data[8:8+proto_size], max_depth=4)

        meta = {
            'householdId': 0,
            'lotId': 0,
            'itemType': 1,
            'isHousehold': True,
            'isLot': False,
            'isRoom': False,
            'name': '',
            'description': '',
            'creator': '',
            'createdDate': '',
            'createdTimestamp': 0,
            'funds': 0,
            'price': 0,
            'architectureValue': 0,
            'sizeX': 0,
            'sizeZ': 0,
            'numBedrooms': 0,
            'bedrooms': 0,
            'numBathrooms': 0,
            'bathrooms': 0,
            'venueTypeId': 0,
            'venueNameRu': '',
            'venueNameEn': '',
            'venueIcon': '🏠',
            'roomType': 0,
            'roomHeight': 0,
            'groundFloorIndex': 2,
            'lotTraits': [],
            'isModded': False,
            'tags': [],
            'packs': [],
        }

        def _add_pack(pack_code):
            if pack_code in PACK_NAMES and pack_code not in [p['code'] for p in meta['packs']]:
                p_info = PACK_NAMES[pack_code]
                meta['packs'].append({
                    'code': pack_code,
                    'nameRu': p_info['ru'],
                    'nameEn': p_info['en'],
                    'type': pack_code[:2]  # EP, GP, SP, FP
                })

        for fn, ft, fv in fields:
            if fn == 1 and ft in ('varint', 'fixed64'):
                meta['householdId'] = fv
                meta['lotId'] = fv
            elif fn == 2 and ft == 'varint':
                meta['itemType'] = fv
                if fv == 2:
                    meta['isLot'] = True
                    meta['isHousehold'] = False
                elif fv == 3:
                    meta['isRoom'] = True
                    meta['isLot'] = True
                    meta['isHousehold'] = False
            elif fn == 4 and ft == 'string':
                meta['name'] = fv
            elif fn == 5 and ft == 'string':
                meta['description'] = fv
            elif fn == 7 and ft == 'string' and not meta['creator']:
                meta['creator'] = fv
            elif fn == 29 and ft == 'string':
                meta['creator'] = fv
            elif fn == 11 and ft == 'varint':
                dt_sec = fv
                unix_sec = 0
                if dt_sec > 50000000000:
                    unix_sec = max(0, dt_sec - 62135596800)
                elif dt_sec > 1000000000:
                    unix_sec = dt_sec
                if unix_sec > 0:
                    try:
                        dt = datetime.fromtimestamp(unix_sec)
                        meta['createdDate'] = dt.strftime('%Y-%m-%d %H:%M')
                        meta['createdTimestamp'] = unix_sec
                    except Exception:
                        pass
            elif fn == 12:
                # mtx_ids (packed varints of packs/entitlements)
                raw_bytes = fv if ft == 'bytes' else []
                if ft == 'bytes':
                    pos = 0
                    while pos < len(raw_bytes):
                        try:
                            v, pos = parse_varint(raw_bytes, pos)
                            if v in PACK_ENUM_MAP:
                                _add_pack(PACK_ENUM_MAP[v])
                            # Также проверяем младшие биты/байт
                            elif (v & 0xFF) in PACK_ENUM_MAP:
                                _add_pack(PACK_ENUM_MAP[v & 0xFF])
                        except Exception:
                            break
                elif ft == 'varint' and fv in PACK_ENUM_MAP:
                    _add_pack(PACK_ENUM_MAP[fv])
            elif fn == 10 and ft == 'msg':
                for sfn, sft, sfv in fv:
                    if sfn == 1001 and sft == 'varint':
                        meta['funds'] = sfv
                    elif sfn == 5 and sft == 'varint':
                        meta['isModded'] = bool(sfv)
                    elif sfn == 8 and sft == 'string':
                        meta['tags'] = [t.strip() for t in sfv.replace('#', ',').split(',') if t.strip()]
                    elif sfn == 12 and sft == 'varint' and not meta['price']:
                        meta['price'] = sfv
                    elif sfn == 1 and sft == 'msg':
                        # bp_metadata (TrayBlueprintMetadata)
                        for bfn, bft, bfv in sfv:
                            if bfn == 1 and bft in ('varint', 'fixed64'):
                                meta['venueTypeId'] = bfv
                                if bfv in VENUE_NAMES:
                                    meta['venueNameRu'] = VENUE_NAMES[bfv]['ru']
                                    meta['venueNameEn'] = VENUE_NAMES[bfv]['en']
                                    meta['venueIcon'] = VENUE_NAMES[bfv].get('icon', '🏠')
                                else:
                                    meta['venueNameRu'] = 'Участок'
                                    meta['venueNameEn'] = 'Lot'
                            elif bfn == 2 and bft == 'varint':
                                meta['sizeX'] = bfv
                            elif bfn == 3 and bft == 'varint':
                                meta['sizeZ'] = bfv
                            elif bfn == 5 and bft == 'varint':
                                meta['price'] = bfv
                            elif bfn == 6 and bft == 'varint':
                                meta['numBedrooms'] = bfv
                                meta['bedrooms'] = bfv
                            elif bfn == 7 and bft == 'varint':
                                meta['numBathrooms'] = bfv
                                meta['bathrooms'] = bfv
                            elif bfn == 8 and bft == 'varint':
                                meta['architectureValue'] = bfv
                            elif bfn == 12 and bft == 'varint':
                                meta['groundFloorIndex'] = bfv
                            elif bfn == 14 and bft == 'bytes':
                                pos = 0
                                while pos < len(bfv):
                                    try:
                                        t_id, pos = parse_varint(bfv, pos)
                                        meta['lotTraits'].append(t_id)
                                    except Exception:
                                        break
                    elif sfn == 7 and sft == 'msg':
                        # ro_metadata (TrayRoomBlueprintMetadata)
                        for rfn, rft, rfv in sfv:
                            if rfn == 1 and rft == 'varint':
                                meta['roomType'] = rfv
                            elif rfn == 2 and rft == 'varint':
                                meta['sizeX'] = rfv
                            elif rfn == 3 and rft == 'varint':
                                meta['sizeZ'] = rfv
                            elif rfn == 4 and rft == 'varint':
                                meta['price'] = rfv
                            elif rfn == 5 and rft == 'varint':
                                meta['roomHeight'] = rfv
                    elif sfn == 6 and sft == 'msg':
                        for ssfn, ssft, ssfv in sfv:
                            if ssft == 'bytes':
                                for b in ssfv:
                                    if b in PACK_ENUM_MAP:
                                        _add_pack(PACK_ENUM_MAP[b])
                    elif sfn == 27 and sft == 'bytes':
                        for b in sfv:
                            if b in PACK_ENUM_MAP:
                                _add_pack(PACK_ENUM_MAP[b])

        # Если цена не была указана в bp_metadata, но есть funds
        if not meta['price'] and meta['funds']:
            meta['price'] = meta['funds']

        meta['bedrooms'] = meta.get('numBedrooms', 0)
        meta['bathrooms'] = meta.get('numBathrooms', 0)

        return meta
    except Exception:
        return None


_TRAITS_DB = None


def get_traits_db():
    global _TRAITS_DB
    if _TRAITS_DB is None:
        json_path = os.path.join(os.path.dirname(__file__), 'traits_data.json')
        if os.path.isfile(json_path):
            try:
                with open(json_path, 'r', encoding='utf-8') as f:
                    _TRAITS_DB = json.load(f)
            except Exception:
                _TRAITS_DB = {}
        else:
            _TRAITS_DB = {}
    return _TRAITS_DB


def _extract_trait_ids_from_tracker_bytes(chunk):
    ids = []
    p = 0
    end = len(chunk)
    while p < end:
        tag, p = parse_varint(chunk, p)
        fn = tag >> 3
        wt = tag & 7
        if wt == 0:
            _, p = parse_varint(chunk, p)
        elif wt == 1:
            p += 8
        elif wt == 2:
            length, p = parse_varint(chunk, p)
            tchunk = chunk[p:p+length]
            p += length
            if fn == 1:
                cp = 0
                while cp < len(tchunk):
                    tid, cp = parse_varint(tchunk, cp)
                    ids.append(tid)
        elif wt == 5:
            p += 4
    return ids


def extract_trait_ids_from_k30(v, t):
    t_ids = []
    if t == 'bytes' or isinstance(v, (bytes, bytearray)):
        raw = v
        pos = 0
        end = len(raw)
        while pos < end:
            tag, pos = parse_varint(raw, pos)
            fn = tag >> 3
            wt = tag & 7
            if wt == 0:
                _, pos = parse_varint(raw, pos)
            elif wt == 1:
                pos += 8
            elif wt == 2:
                length, pos = parse_varint(raw, pos)
                chunk = raw[pos:pos+length]
                pos += length
                if fn == 10:
                    t_ids.extend(_extract_trait_ids_from_tracker_bytes(chunk))
            elif wt == 5:
                pos += 4
    elif t == 'msg' and isinstance(v, list):
        for fn, wt, sub in v:
            if fn == 10:
                if wt == 'bytes':
                    t_ids.extend(_extract_trait_ids_from_tracker_bytes(sub))
                elif wt == 'msg' and isinstance(sub, list):
                    for sfn, swt, sval in sub:
                        if sfn == 1:
                            if swt == 'bytes':
                                p = 0
                                while p < len(sval):
                                    tid, p = parse_varint(sval, p)
                                    t_ids.append(tid)
                            elif swt == 'msg' and isinstance(sval, list):
                                for leaf in sval:
                                    if len(leaf) >= 3 and leaf[1] == 'varint':
                                        t_ids.append(leaf[2])
    return t_ids


def clean_gender_declensions(name):
    """
    Устраняет гендерные двойные окончания из названий черт (например, 'Чудаковатый / Чудаковатая' -> 'Чудаковатый').
    """
    if not name or '/' not in name:
        return name
    parts = [p.strip() for p in name.split('/')]
    if len(parts) >= 2:
        left = parts[0]
        right = parts[1]
        right_words = right.split()
        left_words = left.split()

        # If right is just a suffix (e.g. 'ка', 'ница')
        if len(right_words) == 1 and len(right_words[0]) <= 5 and right_words[0].islower():
            return left

        # e.g. 'Повелитель / ница вампиров' -> 'Повелитель вампиров'
        if len(right_words) > 1 and len(right_words[0]) <= 5 and right_words[0].islower():
            tail = ' '.join(right_words[1:])
            return f"{left} {tail}"

        # e.g. 'Свой / Своя в доску' -> 'Свой в доску'
        # e.g. 'Любитель / Любительница кошек' -> 'Любитель кошек'
        if len(left_words) == 1 and len(right_words) > 1:
            tail = ' '.join(right_words[1:])
            return f"{left} {tail}"

        return left
    return parts[0]


# The Sims 4 Occult Types & Definitions
OCCULT_DEFINITIONS = [
    {
        'key': 'vampire',
        'nameRu': 'Вампир',
        'nameEn': 'Vampire',
        'icon': '🧛',
        'core_traits': {'trait_occultvampire', 'trait_occultvampire_manifested', 'trait_occultvampire_darkform'},
        'exclude_traits': {'trait_occultvampire_cured'},
    },
    {
        'key': 'werewolf',
        'nameRu': 'Оборотень',
        'nameEn': 'Werewolf',
        'icon': '🐺',
        'core_traits': {'trait_occultwerewolf', 'trait_occultwerewolf_manifested', 'trait_occultwerewolf_wereform', 'trait_occultwerewolf_dormantwolf'},
        'exclude_traits': set(),
    },
    {
        'key': 'spellcaster',
        'nameRu': 'Чародей',
        'nameEn': 'Spellcaster',
        'icon': '🧙',
        'core_traits': {'trait_occult_witchoccult', 'trait_occult_witchoccult_manifested', 'trait_witchoccult_manifested'},
        'exclude_traits': set(),
    },
    {
        'key': 'mermaid',
        'nameRu': 'Русалка',
        'nameEn': 'Mermaid',
        'icon': '🧜',
        'core_traits': {'trait_occultmermaid', 'trait_occultmermaid_tyae', 'trait_occultmermaid_mermaidform', 'trait_occultmermaid_discovered'},
        'exclude_traits': {'trait_occultmermaid_temporarydiscovered'},
    },
    {
        'key': 'alien',
        'nameRu': 'Пришелец',
        'nameEn': 'Alien',
        'icon': '👽',
        'core_traits': {'trait_occultalien', 'trait_occultalienpart', 'trait_occultalien_current'},
        'exclude_traits': {'trait_occultalien_fakealien'},
    },
    {
        'key': 'fairy',
        'nameRu': 'Фея',
        'nameEn': 'Fairy',
        'icon': '🧚',
        'core_traits': {'trait_occultfairy', 'trait_occultfairy_allages', 'trait_occultfairy_tyae', 'trait_occultfairy_fairyform'},
        'prefix': 'trait_occultfairy',
        'exclude_traits': set(),
    },
    {
        'key': 'ghost',
        'nameRu': 'Призрак',
        'nameEn': 'Ghost',
        'icon': '👻',
        'core_traits': {'trait_isghost', 'trait_ghostrisen', 'trait_occultalien_and_ghost', 'trait_occultmermaidandghost'},
        'exclude_traits': set(),
    },
    {
        'key': 'servo',
        'nameRu': 'Серво',
        'nameEn': 'Servo',
        'icon': '🤖',
        'core_traits': {'trait_humanoid_robots_maintrait'},
        'exclude_traits': set(),
    },
    {
        'key': 'plantsim',
        'nameRu': 'Ростоман',
        'nameEn': 'PlantSim',
        'icon': '🌱',
        'core_traits': {'trait_plantsim', 'trait_isplantsimnpc', 'trait_isplantsimnpc_improvements'},
        'exclude_traits': set(),
    },
    {
        'key': 'skeleton',
        'nameRu': 'Скелет',
        'nameEn': 'Skeleton',
        'icon': '💀',
        'core_traits': {'trait_hidden_skeleton', 'trait_hidden_skeleton_templeskeleton', 'trait_hidden_skeleton_serviceskeleton'},
        'exclude_traits': set(),
    },
    {
        'key': 'reaper',
        'nameRu': 'Жнец смерти',
        'nameEn': 'Grim Reaper',
        'icon': '⚰️',
        'core_traits': {'trait_grimreaper', 'trait_reaper_dummy'},
        'exclude_traits': set(),
    },
]


def detect_sim_occult(trait_objs):
    """
    Определяет оккультный статус сима по его чертам характера (The Sims 4 Occult Types).
    Возвращает dict с детальной информацией об оккультизме или None, если сим обычный человек/питомец.
    """
    if not trait_objs:
        return None

    sim_codes = set()
    for t in trait_objs:
        code = t.get('code')
        if code:
            sim_codes.add(code.lower())

    detected_types = []
    seen_keys = set()

    for occ in OCCULT_DEFINITIONS:
        key = occ['key']
        if key in seen_keys:
            continue

        # Проверяем исключения (например, излеченные вампиры или фальшивые инопланетяне)
        if occ['exclude_traits'] and (sim_codes & occ['exclude_traits']):
            continue

        is_match = False
        # Проверяем точные совпадения core_traits
        if sim_codes & occ['core_traits']:
            is_match = True
        elif occ.get('prefix') and any(c.startswith(occ['prefix']) for c in sim_codes):
            is_match = True
        elif key == 'ghost':
            # Проверка на черты смерти призрака
            for c in sim_codes:
                if c.startswith('trait_ghost_') or c.startswith('trait_ghost'):
                    if not any(x in c for x in ['fear', 'whisperer', 'rebirthed', 'woohoo', 'powers', 'scenario', 'nightstalker']):
                        is_match = True
                        break
        elif key == 'servo':
            if any(c.startswith('trait_humanoid_robot_outfit_') or c == 'trait_humanoid_robot_hover' for c in sim_codes):
                is_match = True

        if is_match:
            seen_keys.add(key)
            detected_types.append({
                'key': key,
                'nameRu': occ['nameRu'],
                'nameEn': occ['nameEn'],
                'icon': occ['icon'],
            })

    if not detected_types:
        return None

    primary = detected_types[0]
    return {
        'key': primary['key'],
        'nameRu': primary['nameRu'],
        'nameEn': primary['nameEn'],
        'icon': primary['icon'],
        'isHybrid': len(detected_types) > 1,
        'types': detected_types,
    }


def parse_sim_physique(s: str) -> dict:
    """
    Парсит строку параметров телосложения сима из тега 12 .householdbinary:
    [Fat Pos, Fit Pos, Fat Neg, Fit Neg, ...]
    """
    if not s:
        return {'fat': 0.0, 'fit': 0.0, 'fatPos': 0.0, 'fitPos': 0.0, 'fatNeg': 0.0, 'fitNeg': 0.0}
    try:
        parts = [float(x.strip()) for x in s.split(',') if x.strip()]
        fat_pos = parts[0] if len(parts) > 0 else 0.0
        fit_pos = parts[1] if len(parts) > 1 else 0.0
        fat_neg = parts[2] if len(parts) > 2 else 0.0
        fit_neg = parts[3] if len(parts) > 3 else 0.0
        fat = round(fat_pos - fat_neg, 4)
        fit = round(fit_pos - fit_neg, 4)
        return {
            'fat': fat,
            'fit': fit,
            'fatPos': round(fat_pos, 4),
            'fitPos': round(fit_pos, 4),
            'fatNeg': round(fat_neg, 4),
            'fitNeg': round(fit_neg, 4),
        }
    except Exception:
        return {'fat': 0.0, 'fit': 0.0}


OCCULT_TYPE_MAP = {
    1: {'formId': 'human', 'key': 'human', 'nameRu': 'Обычная форма', 'nameEn': 'Normal Form', 'icon': '👤'},
    2: {'formId': 'alien', 'key': 'alien', 'nameRu': 'Истинный облик', 'nameEn': 'Alien Form', 'icon': '👽'},
    4: {'formId': 'vampire', 'key': 'vampire', 'nameRu': 'Тёмный облик', 'nameEn': 'Dark Form', 'icon': '🧛'},
    8: {'formId': 'mermaid', 'key': 'mermaid', 'nameRu': 'Форма русалки', 'nameEn': 'Mermaid Form', 'icon': '🧜‍♀️'},
    16: {'formId': 'spellcaster', 'key': 'spellcaster', 'nameRu': 'Облик чародея', 'nameEn': 'Spellcaster Form', 'icon': '🧙'},
    32: {'formId': 'werewolf', 'key': 'werewolf', 'nameRu': 'Звериный облик', 'nameEn': 'Beast Form', 'icon': '🐺'},
    64: {'formId': 'fairy', 'key': 'fairy', 'nameRu': 'Облик феи', 'nameEn': 'Fairy Form', 'icon': '🧚'},
}


def parse_occult_sim_data(raw_fields, base_sim=None, tracker_occult=None, raw_fa_bytes=None):
    """
    Парсит сообщение OccultSimData из PersistableOccultTracker (тег 3).
    Возвращает dict с параметрами оккультной формы (скинтон, модификаторы, наряды, CAS-детали).
    """
    from ts4 import skintones
    s_fields = raw_fields if isinstance(raw_fields, list) else parse_proto(raw_fields, max_depth=2)
    d = {f[0]: f for f in s_fields}
    occ_type = d.get(1, (0, 'varint', 1))[2]

    # Корректировка типа оккультной формы с учетом контекста сима:
    # В The Sims 4 у вампиров вторичная форма в Cas/OccultSimData иногда ошибочно получает код 32 (werewolf).
    # Если сим является вампиром (и не является оборотнем), его вторичная форма обязана быть Vampire Dark Form (4).
    if base_sim or tracker_occult is not None:
        sim_occ = (base_sim.get('occult') or {}) if base_sim else {}
        sim_occ_key = sim_occ.get('key')
        sim_occ_types = {t.get('key') for t in sim_occ.get('types', []) if isinstance(t, dict)}
        if sim_occ_key:
            sim_occ_types.add(sim_occ_key)

        sim_codes = {t.get('code', '').lower() for t in (base_sim.get('traits', []) if base_sim else []) if isinstance(t, dict)}

        is_vamp = ('vampire' in sim_occ_types) or any('occultvampire' in c for c in sim_codes) or (tracker_occult == 4)
        is_wolf = ('werewolf' in sim_occ_types) or any('occultwerewolf' in c for c in sim_codes) or (tracker_occult == 32)
        is_mermaid = ('mermaid' in sim_occ_types) or any('occultmermaid' in c for c in sim_codes) or (tracker_occult == 8)
        is_alien = ('alien' in sim_occ_types) or any('occultalien' in c for c in sim_codes) or (tracker_occult == 2)
        is_fairy = ('fairy' in sim_occ_types) or any('occultfairy' in c for c in sim_codes) or (tracker_occult == 64)

        if occ_type != 1:
            if is_vamp and not is_wolf:
                occ_type = 4
            elif is_wolf and not is_vamp:
                occ_type = 32
            elif is_mermaid and not (is_vamp or is_wolf):
                occ_type = 8
            elif is_alien and not (is_vamp or is_wolf):
                occ_type = 2
            elif is_fairy and not (is_vamp or is_wolf):
                occ_type = 64

    info = OCCULT_TYPE_MAP.get(occ_type, {
        'formId': f'occult_{occ_type}',
        'key': f'occult_{occ_type}',
        'nameRu': f'Форма {occ_type}',
        'nameEn': f'Form {occ_type}',
        'icon': '🔮'
    })

    st_val = d.get(16, (0, 'varint', 0))[2]
    st_shift = 0.0
    if 22 in d:
        try:
            raw_shift = d[22][2]
            st_shift = round(struct.unpack('<f', struct.pack('<I', raw_shift))[0], 3)
        except Exception:
            pass

    if st_val == 0 and base_sim:
        st_val = base_sim.get('skinTone', 0)
        st_shift = base_sim.get('skinToneValShift', 0.0)

    st_hex = f'0x{st_val:08x}' if st_val < 0x100000000 else f'0x{st_val:016x}'
    st_info = skintones.get_skintone_info(st_val, st_shift)

    phys = d.get(11, (0, 'string', ''))[2]
    if not phys and base_sim:
        phys = base_sim.get('physique', '')
    phys_info = parse_sim_physique(phys)

    mods = []
    seen_mods = set()
    if raw_fa_bytes:
        mods = _parse_facial_attributes_raw(raw_fa_bytes, seen_mods)
    elif 12 in d:
        raw_fa = d[12][2]
        if isinstance(raw_fa, (bytes, bytearray)):
            mods = _parse_facial_attributes_raw(raw_fa, seen_mods)
        else:
            fa_fields = raw_fa if isinstance(raw_fa, list) else parse_proto(raw_fa, max_depth=3)
            for m_item in fa_fields:
                if m_item[0] == 1:
                    sc_ids = []
                    if m_item[1] in ('varint', 'fixed64'):
                        sc_ids.append(m_item[2])
                    elif m_item[1] == 'bytes' and isinstance(m_item[2], (bytes, bytearray)):
                        p2 = 0
                        buf = m_item[2]
                        while p2 < len(buf):
                            try:
                                val, p2 = parse_varint(buf, p2)
                                sc_ids.append(val)
                            except Exception:
                                break
                    for m_inst in sc_ids:
                        if m_inst and m_inst not in seen_mods:
                            seen_mods.add(m_inst)
                            mods.append({
                                'instance': m_inst,
                                'instanceHex': f'0x{m_inst:016x}',
                                'value': 1.0,
                                'isSculpt': True,
                            })
                elif m_item[0] in (2, 3):
                    sub_fields = m_item[2] if isinstance(m_item[2], list) else parse_proto(m_item[2], max_depth=2)
                    m_inst = None
                    m_val = 1.0
                    for sf in sub_fields:
                        if sf[0] == 1 and sf[1] in ('varint', 'fixed64'):
                            m_inst = sf[2]
                        elif sf[0] == 2 and sf[1] == 'fixed32':
                            try:
                                m_val = round(struct.unpack('<f', struct.pack('<I', sf[2]))[0], 3)
                            except Exception:
                                pass
                    if m_inst and m_inst not in seen_mods:
                        seen_mods.add(m_inst)
                        mods.append({
                            'instance': m_inst,
                            'instanceHex': f'0x{m_inst:016x}',
                            'value': m_val
                        })

    outfits = []
    cas_parts = []
    if 21 in d:
        raw_o = d[21][2]
        o_list = parse_proto(raw_o, max_depth=1) if isinstance(raw_o, bytes) else raw_o
        cat_counts = {}
        for o_item in o_list:
            oid, cat_code, p_list, s_list = parse_outfit_data(o_item)
            cat_info = OUTFIT_CATEGORIES.get(cat_code, {
                'key': f'cat_{cat_code}',
                'ru': f'Наряд {cat_code}',
                'en': f'Outfit {cat_code}',
                'icon': '👔',
                'order': 99
            })
            sub_idx = cat_counts.get(cat_code, 0) + 1
            cat_counts[cat_code] = sub_idx

            outfit_obj = {
                'outfitId': oid,
                'outfitIdHex': f'0x{oid:016x}',
                'category': cat_code,
                'categoryKey': cat_info['key'],
                'categoryNameRu': cat_info['ru'],
                'categoryNameEn': cat_info['en'],
                'categoryIcon': cat_info['icon'],
                'index': sub_idx,
                'labelRu': f"{cat_info['icon']} {cat_info['ru']} {sub_idx}",
                'labelEn': f"{cat_info['icon']} {cat_info['en']} {sub_idx}",
                'parts': p_list,
                'partsHex': [f'0x{p:016x}' for p in p_list],
                'slots': s_list,
                'order': cat_info.get('order', 99),
                'isMain': cat_info.get('isMain', cat_info.get('order', 99) < 8),
            }
            outfits.append(outfit_obj)

            count = min(len(p_list), len(s_list))
            for idx in range(count):
                part_inst = p_list[idx]
                slot_code = s_list[idx]
                slot_name_en = enums.BODY_TYPE.get(slot_code, f'Slot_{slot_code}')
                slot_name_ru = enums.BODY_TYPE_RU.get(slot_name_en, slot_name_en)
                if not any(cp['instance'] == part_inst for cp in cas_parts):
                    cas_parts.append({
                        'instance': part_inst,
                        'instanceHex': f'0x{part_inst:016x}',
                        'slotCode': slot_code,
                        'slotName': slot_name_en,
                        'slotNameRu': slot_name_ru,
                    })
        outfits.sort(key=lambda o: (o['order'], o['index']))

    return {
        'occultType': occ_type,
        'formId': info['formId'],
        'key': info['key'],
        'nameRu': info['nameRu'],
        'nameEn': info['nameEn'],
        'icon': info['icon'],
        'skinTone': st_val,
        'skinToneHex': st_hex,
        'skinToneValShift': st_shift,
        'skinToneInfo': st_info,
        'physique': phys,
        'physiqueInfo': phys_info,
        'modifiers': mods,
        'peltLayers': [],
        'customTextureId': 0,
        'customTextureIdHex': '',
        'outfits': outfits,
        'casParts': cas_parts,
        'outfitCount': len(outfits),
        'appliedMods': [],
        'ccCount': 0,
        'missingCcCount': 0,
        'gameItemsCount': 0,
        'missingDlcCount': 0,
        'totalItemsCount': 0,
    }


def _parse_proto_shallow(buf):
    """Читает верхний уровень Protobuf-буфера без рекурсивного декодирования вложенных bytes."""
    p = 0
    end = len(buf)
    out = []
    while p < end:
        try:
            tag, p = parse_varint(buf, p)
        except Exception:
            break
        fn, wt = tag >> 3, tag & 7
        if wt == 0:
            try:
                v, p = parse_varint(buf, p)
            except Exception:
                break
            out.append((fn, wt, v))
        elif wt == 1:
            if p + 8 > end:
                break
            v = struct.unpack_from('<Q', buf, p)[0]
            p += 8
            out.append((fn, wt, v))
        elif wt == 2:
            try:
                length, p = parse_varint(buf, p)
            except Exception:
                break
            if p + length > end:
                break
            v = buf[p:p + length]
            p += length
            out.append((fn, wt, v))
        elif wt == 3:
            # Skip group conservatively via end marker not guaranteed; stop safely
            break
        elif wt == 5:
            if p + 4 > end:
                break
            v = struct.unpack_from('<I', buf, p)[0]
            p += 4
            out.append((fn, wt, v))
        else:
            break
    return out


def _extract_sims_raw_tag18(proto_bytes):
    """Извлекает сырые bytes поля tag 18 (facial_attributes) по каждому симу без потери packed varints."""
    out = []
    for fn, wt, fv in _parse_proto_shallow(proto_bytes):
        if fn == 1 and wt == 2:
            for sfn, swt, sfv in _parse_proto_shallow(fv):
                if sfn == 6 and swt == 2:
                    t18 = None
                    for k, kw, kv in _parse_proto_shallow(sfv):
                        if k == 18 and kw == 2:
                            t18 = kv
                            break
                    out.append(t18)
    return out


def _extract_sims_raw_occult_fa(proto_bytes):
    """Извлекает сырые bytes поля tag 12 (BlobSimFacialCustomizationData) для каждой формы OccultSimData каждого сима."""
    out = []
    for fn, wt, fv in _parse_proto_shallow(proto_bytes):
        if fn == 1 and wt == 2:
            for sfn, swt, sfv in _parse_proto_shallow(fv):
                if sfn == 6 and swt == 2:
                    per_form = []
                    for k, kw, kv in _parse_proto_shallow(sfv):
                        if k == 30 and kw == 2:
                            found_tracker = False
                            for itf, itw, itv in _parse_proto_shallow(kv):
                                if itf == 17 and itw == 2:
                                    for tf, tw, tv in _parse_proto_shallow(itv):
                                        if tf == 3 and tw == 2:
                                            fa_bytes = None
                                            for xf, xw, xv in _parse_proto_shallow(tv):
                                                if xf == 12 and xw == 2:
                                                    fa_bytes = xv
                                                    break
                                            per_form.append(fa_bytes)
                                    found_tracker = True
                                    break
                            if found_tracker:
                                break
                    out.append(per_form)
    return out


def _parse_facial_attributes_raw(t18_bytes, seen_mods=None):
    """Парсит BlobSimFacialCustomizationData (tag 18): sculpts (field 1), face (field 2), body (field 3)."""
    mods = []
    if not t18_bytes:
        return mods
    if seen_mods is None:
        seen_mods = set()
    for tf, tw, tv in _parse_proto_shallow(t18_bytes):
        if tf == 1:
            sc_ids = []
            if tw in (0, 1):
                sc_ids.append(tv)
            elif tw == 2:
                p2 = 0
                while p2 < len(tv):
                    try:
                        val, p2 = parse_varint(tv, p2)
                        sc_ids.append(val)
                    except Exception:
                        break
            for m_inst in sc_ids:
                if m_inst and m_inst not in seen_mods:
                    seen_mods.add(m_inst)
                    mods.append({
                        'instance': m_inst,
                        'instanceHex': f"0x{m_inst:016x}",
                        'value': 1.0,
                        'isSculpt': True,
                    })
        elif tf in (2, 3) and tw == 2:
            m_inst = None
            m_val = 1.0
            for mf, mw, mval in _parse_proto_shallow(tv):
                if mf == 1 and mw in (0, 1):
                    m_inst = mval
                elif mf == 2 and mw == 5:
                    try:
                        m_val = round(struct.unpack('<f', struct.pack('<I', mval))[0], 3)
                    except Exception:
                        m_val = 1.0
            if m_inst and m_inst not in seen_mods:
                seen_mods.add(m_inst)
                mods.append({
                    'instance': m_inst,
                    'instanceHex': f"0x{m_inst:016x}",
                    'value': m_val,
                })
    return mods


def parse_householdbinary(file_path):
    """
    Парсит файл .householdbinary.
    Возвращает список симов семьи:
      sims: [ { simId, firstName, lastName, fullName, gender, age, species, breed, traits, casParts } ]
    """
    if not os.path.isfile(file_path):
        return []
    try:
        with open(file_path, 'rb') as f:
            data = f.read()
        if len(data) < 8:
            return []
        header_ver = struct.unpack("<I", data[:4])[0]
        offset = 16 if header_ver >= 2 else 8
        if len(data) < offset:
            return []
        if header_ver >= 2:
            proto_size = struct.unpack("<I", data[12:16])[0]
        else:
            proto_size = struct.unpack("<I", data[4:8])[0]
        actual_size = min(proto_size, len(data) - offset)
        proto_slice = data[offset:offset+actual_size]
        raw_tag18_per_sim = _extract_sims_raw_tag18(proto_slice)
        raw_occ_fa_per_sim = _extract_sims_raw_occult_fa(proto_slice)
        fields = parse_proto(proto_slice, max_depth=4)

        sims = []
        sim_raw_idx = 0

        for fn, ft, fv in fields:
            if fn == 1 and ft == 'msg':
                for sfn, sft, sfv in fv:
                    if sfn == 6 and sft == 'msg':
                        cur_raw_t18 = raw_tag18_per_sim[sim_raw_idx] if sim_raw_idx < len(raw_tag18_per_sim) else None
                        cur_raw_occ_fa = raw_occ_fa_per_sim[sim_raw_idx] if sim_raw_idx < len(raw_occ_fa_per_sim) else None
                        sim_raw_idx += 1
                        sim = {
                            'simId': 0,
                            'simIdHex': '',
                            'firstName': '',
                            'lastName': '',
                            'fullName': '',
                            'genderCode': 0,
                            'gender': 'Unknown',
                            'ageCode': 0,
                            'age': 'Unknown',
                            'speciesCode': 1,
                            'species': 'Human',
                            'speciesRu': 'Человек',
                            'speciesEn': 'Human',
                            'speciesKey': 'human',
                            'speciesIcon': '👤',
                            'isLittleDog': False,
                            'isFox': False,
                            'breed': '',
                            'isOccult': False,
                            'occult': None,
                            'aspiration': None,
                            'aspirationId': 0,
                            'traits': [],
                            'personalityTraits': [],
                            'skinTone': 0,
                            'skinToneHex': '',
                            'skinToneIndex': 0,
                            'skinToneValShift': 0.0,
                            'skinToneInfo': None,
                            'peltLayers': [],
                            'customTextureId': 0,
                            'customTextureIdHex': '',
                            'casParts': [],
                            'outfits': [],
                            'modifiers': [],
                            'physique': '',
                            'physiqueInfo': {'fat': 0.0, 'fit': 0.0},
                        }

                        raw_sim_traits = []
                        seen_mods = set()
                        raw_occult_tracker = None
                        for k, t, v in sfv:
                            if k == 1 and t == 'fixed64':
                                sim['simId'] = v
                                sim['simIdHex'] = f"0x{v:016x}"
                            elif k == 5 and t in ('string', 'bytes'):
                                sim['firstName'] = v if t == 'string' else (v.decode('utf-8', errors='ignore') if isinstance(v, bytes) else '')
                            elif k == 6 and t in ('string', 'bytes'):
                                sim['lastName'] = v if t == 'string' else (v.decode('utf-8', errors='ignore') if isinstance(v, bytes) else '')
                            elif k == 7 and t == 'varint':
                                sim['genderCode'] = v
                                g_info = GENDER_MAP.get(v, {'ru': 'Не указан', 'en': 'Unknown', 'icon': '', 'key': 'unknown'})
                                sim['gender'] = g_info['en']
                                sim['genderRu'] = g_info['ru']
                                sim['genderEn'] = g_info['en']
                                sim['genderKey'] = g_info.get('key', 'unknown')
                                sim['genderIcon'] = g_info.get('icon', '')
                            elif k == 8 and t == 'varint':
                                sim['ageCode'] = v
                                a_info = AGE_MAP.get(v, {'ru': 'Неизвестно', 'en': 'Unknown', 'key': 'unknown'})
                                sim['age'] = a_info['en']
                                sim['ageRu'] = a_info['ru']
                                sim['ageEn'] = a_info['en']
                                sim['ageKey'] = a_info.get('key', 'unknown')
                            elif k == 10 and t == 'varint':
                                sim['skinTone'] = v
                                sim['skinToneHex'] = f"0x{v:08x}" if v < 0x100000000 else f"0x{v:016x}"
                            elif k == 11 and t == 'varint':
                                sim['skinToneIndex'] = v
                            elif k == 13 and t == 'fixed32':
                                # Field 13 is age_progress, not skinToneValShift (which is field 67).
                                pass
                            elif k == 67 and t == 'fixed32':
                                try:
                                    sim['skinToneValShift'] = round(struct.unpack('<f', struct.pack('<I', v))[0], 4)
                                except Exception:
                                    sim['skinToneValShift'] = 0.0
                            elif k == 60 and t == 'varint':
                                sim['speciesCode'] = v
                                sp_info = SPECIES_MAP.get(v, {'ru': 'Человек', 'en': 'Human', 'icon': '👤', 'key': 'human'})
                                sim['species'] = sp_info['en']
                                sim['speciesRu'] = sp_info['ru']
                                sim['speciesEn'] = sp_info['en']
                                sim['speciesKey'] = sp_info.get('key', 'human')
                                sim['speciesIcon'] = sp_info.get('icon', '👤')
                                sim['isLittleDog'] = bool(sp_info.get('isLittleDog', False))
                                sim['isFox'] = bool(sp_info.get('isFox', False))
                            elif k == 12 and t == 'string':
                                sim['physique'] = v
                                sim['physiqueInfo'] = parse_sim_physique(v)
                            elif k == 18:
                                try:
                                    if cur_raw_t18 is not None:
                                        sim['modifiers'].extend(_parse_facial_attributes_raw(cur_raw_t18, seen_mods))
                                    elif t == 'bytes':
                                        sim['modifiers'].extend(_parse_facial_attributes_raw(v, seen_mods))
                                    elif t == 'msg':
                                        for m_item in v:
                                            if m_item[0] in (2, 3):
                                                sub_fields = m_item[2] if m_item[1] == 'msg' else (parse_proto(m_item[2]) if m_item[1] == 'bytes' else [])
                                                m_inst = None
                                                m_val = 1.0
                                                for sfn_sub, sft_sub, sfv_item in sub_fields:
                                                    if sfn_sub == 1 and sft_sub in ('varint', 'fixed64'):
                                                        m_inst = sfv_item
                                                    elif sfn_sub == 2 and sft_sub == 'fixed32':
                                                        try:
                                                            m_val = round(struct.unpack('<f', struct.pack('<I', sfv_item))[0], 3)
                                                        except Exception:
                                                            m_val = 1.0
                                                if m_inst and m_inst not in seen_mods:
                                                    seen_mods.add(m_inst)
                                                    sim['modifiers'].append({
                                                        'instance': m_inst,
                                                        'instanceHex': f"0x{m_inst:016x}",
                                                        'value': m_val
                                                    })
                                except Exception:
                                    pass
                            elif k == 28:
                                try:
                                    items_to_parse = v if t == 'msg' else (parse_proto(v, max_depth=3) if t == 'bytes' else [])
                                    for sub in items_to_parse:
                                        leaves_list = sub[2] if sub[1] == 'msg' else (parse_proto(sub[2], max_depth=3) if sub[1] == 'bytes' else [])
                                        for leaf in leaves_list:
                                            try:
                                                inner = parse_proto(leaf[2]) if leaf[1] == 'bytes' else [leaf]
                                                m_inst = None
                                                m_val = 1.0
                                                for f in inner:
                                                    if f[0] == 1 and f[1] in ('varint', 'fixed64'):
                                                        m_inst = f[2]
                                                    elif f[0] == 2 and f[1] == 'fixed32':
                                                        try:
                                                            m_val = round(struct.unpack('<f', struct.pack('<I', f[2]))[0], 3)
                                                        except Exception:
                                                            pass
                                                    elif f[0] == 3 and f[1] in ('varint', 'fixed64'):
                                                        try:
                                                            m_val = round(struct.unpack('<d', struct.pack('<Q', f[2]))[0], 3)
                                                        except Exception:
                                                            pass
                                                if m_inst and m_inst not in seen_mods:
                                                    seen_mods.add(m_inst)
                                                    sim['modifiers'].append({
                                                        'instance': m_inst,
                                                        'instanceHex': f"0x{m_inst:016x}",
                                                        'value': m_val
                                                    })
                                            except Exception:
                                                pass
                                except Exception:
                                    pass
                            elif k == 64 and t == 'string':
                                sim['breed'] = v
                            elif k == 62 and t in ('varint', 'fixed64') and v > 0:
                                sim['customTextureId'] = v
                                sim['customTextureIdHex'] = f"0x{v:016x}"
                            elif k == 63:
                                # Tag 63: PeltLayers (окрас и слои шерсти питомцев)
                                try:
                                    pelt_items = v if t == 'msg' else (parse_proto(v, max_depth=3) if t == 'bytes' else [])
                                    for p_item in pelt_items:
                                        sub_fields = p_item[2] if p_item[1] == 'msg' else (parse_proto(p_item[2]) if p_item[1] == 'bytes' else [])
                                        p_layer_id = None
                                        p_color_val = None
                                        for pl_fn, pl_ft, pl_fv in sub_fields:
                                            if pl_fn == 1 and pl_ft in ('varint', 'fixed32', 'fixed64'):
                                                p_layer_id = pl_fv
                                            elif pl_fn == 2 and pl_ft in ('varint', 'fixed32', 'fixed64'):
                                                p_color_val = pl_fv
                                        if p_color_val is not None:
                                            a = (p_color_val >> 24) & 0xff
                                            r = (p_color_val >> 16) & 0xff
                                            g = (p_color_val >> 8) & 0xff
                                            b = p_color_val & 0xff
                                            sim['peltLayers'].append({
                                                'layerId': p_layer_id,
                                                'layerIdHex': f"0x{p_layer_id:08x}" if p_layer_id is not None else "",
                                                'colorInt': p_color_val,
                                                'hex': f"#{r:02x}{g:02x}{b:02x}",
                                                'rgb': [r, g, b],
                                                'alpha': a
                                            })
                                except Exception:
                                    pass
                            elif k == 34 and t == 'varint' and v > 0:
                                sim['aspirationId'] = v
                            elif k == 30:
                                raw_sim_traits.extend(extract_trait_ids_from_k30(v, t))
                                try:
                                    sub30 = v if t == 'msg' else (parse_proto(v, max_depth=3) if t == 'bytes' else [])
                                    for it in sub30:
                                        if it[0] == 17:
                                            raw_occult_tracker = it[2]
                                            break
                                except Exception:
                                    pass
                            elif k == 21 and t == 'msg':
                                # Tag 21 — наряды сима (The Sims 4 CAS Outfits)
                                cat_counts = {}
                                for outfit_item in v:
                                    outfit_id, cat_code, p_list, s_list = parse_outfit_data(outfit_item)
                                    cat_info = OUTFIT_CATEGORIES.get(cat_code, {
                                        'key': f'cat_{cat_code}',
                                        'ru': f'Наряд {cat_code}',
                                        'en': f'Outfit {cat_code}',
                                        'icon': '👔',
                                        'order': 99
                                    })
                                    sub_idx = cat_counts.get(cat_code, 0) + 1
                                    cat_counts[cat_code] = sub_idx

                                    outfit_obj = {
                                        'outfitId': outfit_id,
                                        'outfitIdHex': f"0x{outfit_id:016x}",
                                        'category': cat_code,
                                        'categoryKey': cat_info['key'],
                                        'categoryNameRu': cat_info['ru'],
                                        'categoryNameEn': cat_info['en'],
                                        'categoryIcon': cat_info['icon'],
                                        'index': sub_idx,
                                        'labelRu': f"{cat_info['icon']} {cat_info['ru']} {sub_idx}",
                                        'labelEn': f"{cat_info['icon']} {cat_info['en']} {sub_idx}",
                                        'parts': p_list,
                                        'partsHex': [f"0x{p:016x}" for p in p_list],
                                        'slots': s_list,
                                        'order': cat_info.get('order', 99),
                                        'isMain': cat_info.get('isMain', cat_info.get('order', 99) < 8),
                                    }
                                    sim['outfits'].append(outfit_obj)

                                    count = min(len(p_list), len(s_list))
                                    for idx in range(count):
                                        part_inst = p_list[idx]
                                        slot_code = s_list[idx]
                                        slot_name_en = enums.BODY_TYPE.get(slot_code, f'Slot_{slot_code}')
                                        slot_name_ru = enums.BODY_TYPE_RU.get(slot_name_en, slot_name_en)
                                        if not any(cp['instance'] == part_inst for cp in sim['casParts']):
                                             sim['casParts'].append({
                                                'instance': part_inst,
                                                'instanceHex': f"0x{part_inst:016x}",
                                                'slotCode': slot_code,
                                                'slotName': slot_name_en,
                                                'slotNameRu': slot_name_ru,
                                            })
                                # Сортируем наряды в каноничном порядке The Sims 4 (Повседневный -> Официальный -> Спортивный и т.д.)
                                sim['outfits'].sort(key=lambda o: (o['order'], o['index']))
                        full_name = f"{sim['firstName']} {sim['lastName']}".strip()
                        sim['fullName'] = full_name or sim['firstName'] or ''

                        # Декодирование жизненной цели (Aspiration) и черт характера (Traits)
                        tdb = get_traits_db()

                        if sim.get('aspirationId', 0) > 0:
                            asp_id = sim['aspirationId']
                            asp_info = tdb.get(str(asp_id))
                            hex_asp = f"0x{asp_id:08x}" if asp_id < 0x100000000 else f"0x{asp_id:016x}"
                            if asp_info:
                                sim['aspiration'] = {
                                    'id': asp_id,
                                    'hex': hex_asp,
                                    'code': asp_info.get('code', f'aspiration_{hex_asp}'),
                                    'nameRu': clean_gender_declensions(asp_info.get('nameRu', '')),
                                    'nameEn': asp_info.get('nameEn', ''),
                                    'descRu': asp_info.get('descRu', ''),
                                    'descEn': asp_info.get('descEn', ''),
                                    'icon': '🎯',
                                }
                            else:
                                sim['aspiration'] = {
                                    'id': asp_id,
                                    'hex': hex_asp,
                                    'code': f'aspiration_{hex_asp}',
                                    'nameRu': f'Жизненная цель {hex_asp}',
                                    'nameEn': f'Aspiration {hex_asp}',
                                    'descRu': '',
                                    'descEn': '',
                                    'icon': '🎯',
                                }

                        seen_traits = set()
                        trait_objs = []
                        for tr in raw_sim_traits:
                            if not isinstance(tr, int) or tr <= 0:
                                continue
                            if tr in seen_traits:
                                continue
                            seen_traits.add(tr)

                            info = tdb.get(str(tr))
                            hex_val = f"0x{tr:08x}" if tr < 0x100000000 else f"0x{tr:016x}"
                            if info:
                                c_key = info.get('catKey', 'unknown')
                                c_ru = 'ЧХ' if c_key == 'personality' else info.get('catRu', '❓ Особая')
                                c_en = 'Trait' if c_key == 'personality' else info.get('catEn', '❓ Special')
                                trait_objs.append({
                                    'traitId': tr,
                                    'traitIdHex': hex_val,
                                    'code': info.get('code', f'trait_{hex_val}'),
                                    'nameRu': clean_gender_declensions(info.get('nameRu', '')) or info.get('nameEn', '') or f'Черта {hex_val}',
                                    'nameEn': info.get('nameEn', '') or info.get('nameRu', '') or f'Trait {hex_val}',
                                    'descRu': info.get('descRu', ''),
                                    'descEn': info.get('descEn', ''),
                                    'catKey': c_key,
                                    'catRu': c_ru,
                                    'catEn': c_en,
                                    'order': info.get('order', 99),
                                    'isPersonality': info.get('isPersonality', False),
                                    'isCustom': False,
                                })
                            else:
                                trait_objs.append({
                                    'traitId': tr,
                                    'traitIdHex': hex_val,
                                    'code': f'trait_{hex_val}',
                                    'nameRu': f'Черта {hex_val}',
                                    'nameEn': f'Trait {hex_val}',
                                    'descRu': '',
                                    'descEn': '',
                                    'catKey': 'unknown',
                                    'catRu': '❓ Особая',
                                    'catEn': '❓ Special',
                                    'order': 99,
                                    'isPersonality': False,
                                    'isCustom': True,
                                })

                        # Сортировка: Личность (order 1) в начале, затем Награды (2), Оккультизм (3) и т.д.
                        trait_objs.sort(key=lambda t: (t.get('order', 99), 0 if t.get('isPersonality') else 1, t.get('nameRu', '')))
                        sim['traits'] = trait_objs
                        sim['personalityTraits'] = [t for t in trait_objs if t.get('isPersonality') or t.get('order', 99) <= 1]

                        # Определение оккультного статуса сима (Werewolf, Vampire, Fairy, Mermaid, Ghost, etc.)
                        occult_info = detect_sim_occult(trait_objs)
                        sim['isOccult'] = bool(occult_info)
                        sim['occult'] = occult_info

                        # Определение тона кожи / окраса шерсти
                        if sim.get('speciesCode', 1) == 1:
                            from ts4 import skintones
                            sim['skinToneInfo'] = skintones.get_skintone_info(sim.get('skinTone', 0), sim.get('skinToneValShift', 0.0))
                        else:
                            pelt_layers = sim.get('peltLayers', [])
                            if pelt_layers:
                                base_coat = pelt_layers[0]
                                if len(pelt_layers) > 1:
                                    r0, g0, b0 = base_coat.get('rgb', [207, 207, 203])
                                    is_neutral_base = (abs(r0 - g0) <= 8 and abs(g0 - b0) <= 8 and r0 >= 180)
                                    breed_lower = str(sim.get('breed') or '').lower()
                                    is_white_breed = any(w in breed_lower for w in ['dalmatian', 'далматин', 'samoyed', 'самоед', 'westie', 'веран', 'poodle', 'пудель', 'maltese', 'мальтезе', 'white', 'бел'])
                                    if is_neutral_base and not is_white_breed:
                                        for cand in pelt_layers[1:]:
                                            cr, cg, cb = cand.get('rgb', [0, 0, 0])
                                            sat = max(cr, cg, cb) - min(cr, cg, cb)
                                            if sat >= 15 or cr < 120 or cg < 120 or cb < 120:
                                                base_coat = cand
                                                break
                                sim['skinToneInfo'] = {
                                    'hex': base_coat['hex'],
                                    'rgb': base_coat['rgb'],
                                    'nameRu': 'Окрас шерсти',
                                    'nameEn': 'Coat Color',
                                    'peltLayers': pelt_layers
                                }
                            else:
                                sim['skinToneInfo'] = {
                                    'hex': '#c8b49c',
                                    'rgb': [200, 180, 156],
                                    'nameRu': 'Окрас шерсти',
                                    'nameEn': 'Coat Color',
                                    'peltLayers': []
                                }

                        # Обработка оккультных форм персонажа (Двойной облик / Dual Appearance)
                        occult_forms = []
                        if raw_occult_tracker is not None and sim.get('speciesCode', 1) == 1:
                            try:
                                tr_fields = raw_occult_tracker if isinstance(raw_occult_tracker, list) else parse_proto(raw_occult_tracker, max_depth=2)
                                tracker_occ_val = None
                                for tf in tr_fields:
                                    if tf[0] == 1 and tf[1] in ('varint', 'fixed32', 'fixed64'):
                                        tracker_occ_val = tf[2]
                                        break

                                sim_infos = [tf for tf in tr_fields if tf[0] == 3]
                                if sim_infos:
                                    for idx_f, tf in enumerate(sim_infos):
                                        s_data = parse_proto(tf[2], max_depth=2) if isinstance(tf[2], bytes) else tf[2]
                                        fa_raw = cur_raw_occ_fa[idx_f] if (cur_raw_occ_fa and idx_f < len(cur_raw_occ_fa)) else None
                                        form_obj = parse_occult_sim_data(s_data, base_sim=sim, tracker_occult=tracker_occ_val, raw_fa_bytes=fa_raw)
                                        if form_obj and (form_obj.get('outfits') or form_obj.get('casParts') or form_obj.get('modifiers')):
                                            occult_forms.append(form_obj)
                            except Exception:
                                pass

                        # Если найдены валидные формы и среди них есть оккультная
                        if len(occult_forms) > 1 or (len(occult_forms) == 1 and occult_forms[0]['occultType'] != 1):
                            if not any(f['occultType'] == 1 for f in occult_forms):
                                base_human_form = {
                                    'occultType': 1,
                                    'formId': 'human',
                                    'key': 'human',
                                    'nameRu': 'Обычная форма',
                                    'nameEn': 'Normal Form',
                                    'icon': '👤',
                                    'skinTone': sim.get('skinTone', 0),
                                    'skinToneHex': sim.get('skinToneHex', ''),
                                    'skinToneValShift': sim.get('skinToneValShift', 0.0),
                                    'skinToneInfo': sim.get('skinToneInfo'),
                                    'physique': sim.get('physique', ''),
                                    'physiqueInfo': sim.get('physiqueInfo', {}),
                                    'modifiers': list(sim.get('modifiers', [])),
                                    'peltLayers': [],
                                    'customTextureId': 0,
                                    'customTextureIdHex': '',
                                    'outfits': list(sim.get('outfits', [])),
                                    'casParts': list(sim.get('casParts', [])),
                                    'outfitCount': len(sim.get('outfits', [])),
                                    'appliedMods': [],
                                    'ccCount': 0,
                                    'missingCcCount': 0,
                                    'gameItemsCount': 0,
                                    'missingDlcCount': 0,
                                    'totalItemsCount': 0,
                                }
                                occult_forms.insert(0, base_human_form)

                            # Упорядочиваем формы: Human (1) всегда на первом месте, затем оккультные
                            occult_forms.sort(key=lambda f: 0 if f['occultType'] == 1 else f['occultType'])

                            # Проверяем оккультную принадлежность сима:
                            # Для вампиров вторичная форма обязана быть Темным обликом (Vampire Dark Form), а не звериной формой оборотня
                            sim_occ_key = sim.get('occult', {}).get('key') if sim.get('occult') else None
                            is_vamp = sim_occ_key == 'vampire' or any('occultvampire' in t.get('code', '').lower() for t in sim.get('traits', []))
                            is_wolf = sim_occ_key == 'werewolf' or any('occultwerewolf' in t.get('code', '').lower() for t in sim.get('traits', []))

                            if is_vamp and not is_wolf:
                                for f in occult_forms:
                                    if f['occultType'] != 1:
                                        f['occultType'] = 4
                                        f['formId'] = 'vampire'
                                        f['key'] = 'vampire'
                                        f['nameRu'] = 'Тёмный облик'
                                        f['nameEn'] = 'Dark Form'
                                        f['icon'] = '🧛'

                            # Для звериного облика оборотня (werewolf / occType 32) переносим слои шерсти (peltLayers) и кастомную текстуру
                            # из корневого объекта сима, а для обычной формы (human) — обнуляем.
                            sim_pelt = sim.get('peltLayers') or []
                            sim_ctex = sim.get('customTextureId', 0) or 0
                            sim_ctex_hex = sim.get('customTextureIdHex', '') or ''
                            for f in occult_forms:
                                if f.get('occultType') == 32 or f.get('formId') == 'werewolf':
                                    if sim_pelt and not f.get('peltLayers'):
                                        f['peltLayers'] = [dict(pl) for pl in sim_pelt]
                                    if sim_ctex and not f.get('customTextureId'):
                                        f['customTextureId'] = sim_ctex
                                        f['customTextureIdHex'] = sim_ctex_hex
                                else:
                                    f['peltLayers'] = []
                                    f['customTextureId'] = 0
                                    f['customTextureIdHex'] = ''

                            # Если среди форм есть Alien (2), то форма 1 является маскировкой (Disguise)
                            has_alien = any(f['occultType'] == 2 for f in occult_forms)
                            if has_alien:
                                for f in occult_forms:
                                    if f['occultType'] == 1:
                                        f['nameRu'] = 'Маскировка'
                                        f['nameEn'] = 'Disguise'

                            # Если sim['occult'] не был определен по чертам, но у сима есть оккультная форма
                            if not sim.get('occult'):
                                non_human = next((f for f in occult_forms if f['occultType'] != 1), None)
                                if non_human:
                                    sim['isOccult'] = True
                                    sim['occult'] = {
                                        'key': non_human['key'],
                                        'nameRu': non_human['nameRu'],
                                        'nameEn': non_human['nameEn'],
                                        'icon': non_human['icon'],
                                        'isHybrid': False,
                                        'types': [{
                                            'key': non_human['key'],
                                            'nameRu': non_human['nameRu'],
                                            'nameEn': non_human['nameEn'],
                                            'icon': non_human['icon'],
                                        }]
                                    }

                            sim['hasOccultForms'] = True
                            sim['occultForms'] = occult_forms
                            sim['activeFormId'] = occult_forms[0]['formId']
                        else:
                            sim['hasOccultForms'] = False
                            sim['occultForms'] = []
                            sim['activeFormId'] = 'human'

                        # 1. Физическая верификация вида питомца по базовым анатомическим CASP-инстансам
                        # (например, порода "Red Fox" / "Одомашненная лиса" или "Бульдог" в CAS создана на базе большой собаки ad,
                        # а НЕ дикой лисы ax или малой собаки al!)
                        cas_insts = {cp.get('instance') for cp in sim.get('casParts', []) if cp.get('instance')}
                        has_ad = bool(cas_insts & {0x1e945, 0x1e941, 0x1e943})
                        has_al = bool(cas_insts & {0x24565, 0x24563, 0x24567})
                        has_cd = bool(cas_insts & {0x2695c, 0x26955, 0x2695e})
                        has_ac = bool(cas_insts & {0x24b87, 0x24b48, 0x24b5f, 0x28112, 0x280ee, 0x2810f})
                        has_ah = bool(cas_insts & {0x50f2a, 0x524f3, 0x524f4, 0x53d9c, 0x53d9f, 0x53da1})

                        if has_ad or has_cd:
                            sim['speciesCode'] = 2
                            sim['speciesKey'] = 'dog'
                            sim['speciesRu'] = 'Собака'
                            sim['speciesEn'] = 'Dog'
                            sim['species'] = 'Dog'
                            sim['speciesIcon'] = '🐕'
                            sim['isLittleDog'] = False
                            sim['isFox'] = False
                        elif has_al:
                            sim['speciesCode'] = 4
                            sim['speciesKey'] = 'dog'
                            sim['speciesRu'] = 'Малая собака'
                            sim['speciesEn'] = 'Small Dog'
                            sim['species'] = 'Small Dog'
                            sim['speciesIcon'] = '🐕'
                            sim['isLittleDog'] = True
                            sim['isFox'] = False
                        elif has_ac:
                            sim['speciesCode'] = 3
                            sim['speciesKey'] = 'cat'
                            sim['speciesRu'] = 'Кошка'
                            sim['speciesEn'] = 'Cat'
                            sim['species'] = 'Cat'
                            sim['speciesIcon'] = '🐈'
                            sim['isLittleDog'] = False
                            sim['isFox'] = False
                        elif has_ah:
                            sim['speciesCode'] = 6
                            sim['speciesKey'] = 'horse'
                            sim['speciesRu'] = 'Лошадь'
                            sim['speciesEn'] = 'Horse'
                            sim['species'] = 'Horse'
                            sim['speciesIcon'] = '🐎'
                            sim['isLittleDog'] = False
                            sim['isFox'] = False

                        # 2. Дополнительное уточнение вида по породе ТОЛЬКО если speciesCode не задан (равен 1)
                        # Никогда не перезаписываем валидный speciesCode (2/3/4/5/6) по названию породы!
                        breed_val = sim.get('breed', '')
                        if breed_val and sim.get('speciesCode', 1) == 1:
                            breed_lower = breed_val.lower()
                            horse_keywords = ('лошад', 'конь', 'жереб', 'horse', 'foal', 'mustang', 'мустанг', 'friesian', 'arabian', 'pony', 'пони')
                            fox_keywords = ('лиса', 'лис', 'fox')
                            little_dog_keywords = ('мопс', 'pug', 'чихуа', 'chihuahua', 'померан', 'такса', 'dachshund', 'corgi', 'корги', 'йорк', 'york', 'малая', 'small')
                            dog_keywords = ('собака', 'dog', 'пес', 'пёс', 'puppy', 'щенок', 'овчарк', 'shepherd', 'хаски', 'husky', 'лабрадор', 'labrador', 'ретривер', 'retriever', 'дог', 'dane', 'боксер', 'boxer', 'ротвейлер', 'rottweiler')
                            cat_keywords = ('кошка', 'кот', 'cat', 'kitten', 'персидск', 'сиамск', 'мейн-кун', 'сфинкс', 'sphinx', 'mainecoon', 'bengal', 'бенгал')

                            if any(kw in breed_lower for kw in horse_keywords):
                                sim['speciesCode'] = 6
                                sim['speciesKey'] = 'horse'
                                sim['speciesRu'] = 'Лошадь'
                                sim['speciesEn'] = 'Horse'
                                sim['species'] = 'Horse'
                                sim['speciesIcon'] = '🐎'
                                sim['isLittleDog'] = False
                                sim['isFox'] = False
                            elif any(kw in breed_lower for kw in fox_keywords):
                                sim['speciesCode'] = 5
                                sim['speciesKey'] = 'dog'
                                sim['speciesRu'] = 'Лиса'
                                sim['speciesEn'] = 'Fox'
                                sim['species'] = 'Fox'
                                sim['speciesIcon'] = '🦊'
                                sim['isLittleDog'] = False
                                sim['isFox'] = True
                            elif any(kw in breed_lower for kw in little_dog_keywords):
                                sim['speciesCode'] = 4
                                sim['speciesKey'] = 'dog'
                                sim['speciesRu'] = 'Малая собака'
                                sim['speciesEn'] = 'Small Dog'
                                sim['species'] = 'Small Dog'
                                sim['speciesIcon'] = '🐕'
                                sim['isLittleDog'] = True
                                sim['isFox'] = False
                            elif any(kw in breed_lower for kw in dog_keywords):
                                sim['speciesCode'] = 2
                                sim['speciesKey'] = 'dog'
                                sim['speciesRu'] = 'Собака'
                                sim['speciesEn'] = 'Dog'
                                sim['species'] = 'Dog'
                                sim['speciesIcon'] = '🐕'
                            elif any(kw in breed_lower for kw in cat_keywords):
                                sim['speciesCode'] = 3
                                sim['speciesKey'] = 'cat'
                                sim['speciesRu'] = 'Кошка'
                                sim['speciesEn'] = 'Cat'
                                sim['species'] = 'Cat'
                                sim['speciesIcon'] = '🐈'

                        sims.append(sim)

        return sims
    except Exception:
        return []


def match_traits_with_mods(sim_traits, mods_dir):
    """
    Сопоставляет кастомные черты характера сима с .package файлами в папке Mods.
    Использует persistent SQLite cache trait_index в metadata.db для мгновенного поиска (<1 мс).
    """
    if not sim_traits or not mods_dir or not os.path.isdir(mods_dir):
        return {}

    custom_traits = [
        t for t in sim_traits
        if t.get('isCustom') or (t.get('isCustom') is not False and (t.get('catKey') == 'unknown' or (t.get('code') or '').startswith('trait_0x')))
    ]
    if not custom_traits:
        return {}

    conn = cache_db.get_connection()
    with cache_db._write_lock:
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS trait_index (
                    instance_hex TEXT,
                    rel_path TEXT,
                    file_size INTEGER,
                    mtime REAL,
                    trait_name TEXT,
                    PRIMARY KEY (instance_hex, rel_path)
                );
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_trait_hex ON trait_index(instance_hex);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_trait_rel ON trait_index(rel_path);")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS trait_scanned_files (
                    rel_path TEXT PRIMARY KEY,
                    mtime REAL
                );
            """)

    cur = conn.cursor()
    lookup_map = {}
    for t in custom_traits:
        tid = t.get('traitId')
        if not tid:
            continue
        h64 = f"0x{tid:016x}".lower()
        h32 = f"0x{(tid & 0xFFFFFFFF):08x}".lower()
        lookup_map.setdefault(h64, set()).add(tid)
        lookup_map.setdefault(h32, set()).add(tid)
        custom_hex = (t.get('traitIdHex') or '').lower()
        if custom_hex:
            lookup_map.setdefault(custom_hex, set()).add(tid)

    matched_by_id = {}
    stale_rows = []

    if lookup_map:
        keys_list = list(lookup_map.keys())
        placeholders = ','.join('?' for _ in keys_list)
        cur.execute(f"SELECT instance_hex, rel_path, file_size, trait_name FROM trait_index WHERE instance_hex IN ({placeholders})", keys_list)
        for row in cur.fetchall():
            i_hex = row['instance_hex'].lower()
            rel = row['rel_path']
            full_p = os.path.join(mods_dir, rel)
            if full_p and os.path.isfile(full_p):
                tids = lookup_map.get(i_hex, ())
                for tid in tids:
                    if tid not in matched_by_id:
                        matched_by_id[tid] = []
                    item = (rel, row['file_size'], row['trait_name'])
                    if item not in matched_by_id[tid]:
                        matched_by_id[tid].append(item)
            else:
                stale_rows.append((row['instance_hex'], rel))

    if stale_rows:
        try:
            with cache_db._write_lock:
                with conn:
                    conn.executemany("DELETE FROM trait_index WHERE instance_hex = ? AND rel_path = ?", stale_rows)
        except Exception:
            pass

    unmatched_tids = set(t.get('traitId') for t in custom_traits if t.get('traitId') not in matched_by_id)
    if unmatched_tids and mods_dir and os.path.isdir(mods_dir):
        if ensure_tray_mods_index(mods_dir):
            keys_list = [k for k, v in lookup_map.items() if any(tid in unmatched_tids for tid in v)]
            if keys_list:
                placeholders = ','.join('?' for _ in keys_list)
                cur.execute(f"SELECT instance_hex, rel_path, file_size, trait_name FROM trait_index WHERE instance_hex IN ({placeholders})", keys_list)
                for row in cur.fetchall():
                    i_hex = row['instance_hex'].lower()
                    rel = row['rel_path']
                    full_p = os.path.join(mods_dir, rel)
                    if full_p and os.path.isfile(full_p):
                        tids = lookup_map.get(i_hex, ())
                        for tid in tids:
                            if tid not in matched_by_id:
                                matched_by_id[tid] = []
                            item = (rel, row['file_size'], row['trait_name'])
                            if item not in matched_by_id[tid]:
                                matched_by_id[tid].append(item)

    return matched_by_id


_NULL_EA_WING_INSTANCES = frozenset((0x00000000000716b4,))


def _is_sim_fairy(sim_occult=None, sim_traits=None):
    """Returns True if the Sim has Fairy occult status or a trait_occultfairy* trait."""
    if isinstance(sim_occult, dict):
        if sim_occult.get('key') == 'fairy':
            return True
        if any(isinstance(t, dict) and t.get('key') == 'fairy' for t in (sim_occult.get('types') or ())):
            return True
    for tr in (sim_traits or ()):
        if isinstance(tr, dict):
            code = str(tr.get('code') or '').lower()
            if code.startswith('trait_occultfairy'):
                return True
    return False


def match_sim_cc(cas_parts, mods_dir, sim_outfits=None, sim_modifiers=None, sim_gender=None, sim_traits=None, sim_age=None, sim_species=None, sim_occult=None):
    """
    Сопоставляет CAS-детали со скачанными модами (.package) в папке Mods.
    Использует persistent SQLite cache casp_index в metadata.db и gameindex для мгновенного поиска.
    Привязывает информацию об используемых нарядах (sim_outfits) к каждому моду.
    Также находит используемые симом пресеты и слайдеры (sim_modifiers), а также DATA-моды (сим-трейты).
    """
    if not cas_parts and not sim_modifiers and not sim_traits:
        return []

    conn = cache_db.get_connection()
    with cache_db._write_lock:
        with conn:
            cur = conn.cursor()
            cur.execute("PRAGMA table_info(casp_index);")
            raw_cols = cur.fetchall()
            cols = [r[1] for r in raw_cols]
            pk_cols = [r[1] for r in raw_cols if r[5] > 0]
            if cols and ('instance_hex' not in cols or len(pk_cols) == 1):
                try:
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS casp_index_v2 (
                            instance_hex TEXT,
                            rel_path TEXT,
                            file_size INTEGER,
                            mtime REAL,
                            sub_name TEXT,
                            PRIMARY KEY (instance_hex, rel_path)
                        );
                    """)
                    conn.execute("INSERT OR IGNORE INTO casp_index_v2 SELECT instance_hex, rel_path, file_size, mtime, sub_name FROM casp_index;")
                    conn.execute("DROP TABLE IF EXISTS casp_index;")
                    conn.execute("ALTER TABLE casp_index_v2 RENAME TO casp_index;")
                except Exception:
                    pass
            else:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS casp_index (
                        instance_hex TEXT,
                        rel_path TEXT,
                        file_size INTEGER,
                        mtime REAL,
                        sub_name TEXT,
                        PRIMARY KEY (instance_hex, rel_path)
                    );
                """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_casp_hex ON casp_index(instance_hex);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_casp_rel ON casp_index(rel_path);")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS casp_scanned_files (
                    rel_path TEXT PRIMARY KEY,
                    mtime REAL
                );
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS geom_override_index (
                    instance_hex TEXT,
                    rel_path TEXT,
                    file_size INTEGER,
                    mtime REAL,
                    sub_name TEXT,
                    PRIMARY KEY (instance_hex, rel_path)
                );
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_geom_ov_hex ON geom_override_index(instance_hex);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_geom_ov_rel ON geom_override_index(rel_path);")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS geom_override_scanned_files (
                    rel_path TEXT PRIMARY KEY,
                    mtime REAL
                );
            """)

    cur = conn.cursor()
    hex_map = {cp['instanceHex'].lower(): cp['instance'] for cp in cas_parts}
    hex_keys = list(hex_map.keys())
    cached_hits = {}
    cached_duplicates = {}
    stale_rels = set()

    if hex_keys:
        placeholders = ','.join('?' for _ in hex_keys)
        cur.execute(f"SELECT instance_hex, rel_path, file_size, sub_name FROM casp_index WHERE instance_hex IN ({placeholders})", hex_keys)
        for row in cur.fetchall():
            i_hex = row['instance_hex'].lower()
            if i_hex in hex_map:
                inst_val = hex_map[i_hex]
                rel = row['rel_path']
                full = os.path.join(mods_dir, rel) if mods_dir else None
                if full and os.path.isfile(full):
                    s_name = row['sub_name'] if ('sub_name' in row.keys() and row['sub_name']) else None
                    if inst_val not in cached_hits:
                        cached_hits[inst_val] = (rel, row['file_size'], s_name)
                        cached_duplicates[inst_val] = [rel]
                    else:
                        if rel not in cached_duplicates[inst_val]:
                            cached_duplicates[inst_val].append(rel)
                else:
                    if rel:
                        stale_rels.add(rel)

    if stale_rels:
        try:
            with cache_db._write_lock:
                with conn:
                    for s_rel in stale_rels:
                        s_norm = s_rel.replace('\\', '/')
                        conn.execute("DELETE FROM casp_index WHERE rel_path = ? OR rel_path = ?", (s_rel, s_norm))
                        conn.execute("DELETE FROM casp_scanned_files WHERE rel_path = ? OR rel_path = ?", (s_rel, s_norm))
        except Exception:
            pass

    missing_instances = set(cas_parts[i]['instance'] for i in range(len(cas_parts))) - set(cached_hits.keys())

    # 1. Проверяем gameindex ('mods')
    if missing_instances:
        try:
            from ts4 import gameindex
            from ts4.dbpf import ResourceKey
            idx_mods = gameindex.get('mods')
            if idx_mods:
                for inst in list(missing_instances):
                    rk = ResourceKey(enums.T_CASP, 0, inst)
                    if hasattr(idx_mods, 'find_all'):
                        rows = idx_mods.find_all(rk)
                    else:
                        r0 = idx_mods.find(rk)
                        rows = [r0] if r0 is not None else []
                    for row in rows:
                        rel = idx_mods.packages[int(row['pkg'])]
                        full = os.path.join(idx_mods.root_dir, rel)
                        if os.path.isfile(full):
                            f_size = os.path.getsize(full)
                            if inst not in cached_hits:
                                cached_hits[inst] = (rel, f_size, None)
                                cached_duplicates[inst] = [rel]
                            elif rel not in cached_duplicates.get(inst, ()):
                                cached_duplicates.setdefault(inst, []).append(rel)
                    if inst in cached_hits:
                        missing_instances.remove(inst)
        except Exception:
            pass

    # 2. Сначала проверяем gameindex ('game') для официального контента (Базовая игра и установленные DLC)
    game_hits = {}
    try:
        from ts4 import gameindex, casp
        from ts4.dbpf import ResourceKey
        idx_game = gameindex.get('game')
        if idx_game:
            for cp in cas_parts:
                inst = cp['instance']
                if inst not in cached_hits:
                    row = idx_game.find(ResourceKey(enums.T_CASP, 0, inst))
                    if row is not None:
                        pkg_rel = idx_game.packages[int(row['pkg'])]
                        c_name = None
                        is_anat = False
                        try:
                            c_data = idx_game.read(ResourceKey(enums.T_CASP, 0, inst))
                            if c_data:
                                p_obj = casp.parse(c_data)
                                if p_obj:
                                    c_name = getattr(p_obj, 'name', None)
                                    s_code = cp.get('slotCode', 0)
                                    # Slots 3 (Head), 4 (Face), 59 (Fur), 60 (Ears), 61 (Tail), 62 (NoseColor), 105 (Hoof), 111 (TailBase)
                                    if s_code in (3, 4, 59, 60, 61, 62, 105, 111):
                                        is_anat = True
                                    elif c_name and ('_nude' in c_name.lower() or c_name.lower().endswith('nude')):
                                        is_anat = True
                                    elif getattr(p_obj, 'species', 1) != 1 and s_code == 8:
                                        # Animal naked paws / hooves
                                        is_anat = True
                        except Exception:
                            pass
                        game_hits[inst] = (pkg_rel, c_name, is_anat)
    except Exception:
        pass

    # 2.5. Проверяем прямые GEOM-замены головы (например, [WightSpider] No Lashes Default)
    head_geom_hits = {}
    head_geom_ranks = {}
    head_geom_dups = {}
    if mods_dir and os.path.isdir(mods_dir):
        def _record_head_geom_candidate(g_inst, rel_p, f_sz, s_name):
            full_p = os.path.join(mods_dir, rel_p)
            if not os.path.isfile(full_p):
                return False
            dups = head_geom_dups.setdefault(g_inst, [])
            if rel_p not in dups:
                dups.append(rel_p)
            rel_norm = rel_p.replace('\\', '/').lower()
            rank = (
                1 if not rel_norm.endswith('.packageoff') else 0,
                1 if (rel_norm.startswith('overrides/') or '/overrides/' in rel_norm) else 0,
                rel_norm,
            )
            prev_rank = head_geom_ranks.get(g_inst)
            if prev_rank is None or rank > prev_rank:
                head_geom_ranks[g_inst] = rank
                head_geom_hits[g_inst] = (rel_p, f_sz, s_name)
            return True

        norm_mods_abs = os.path.normcase(os.path.abspath(mods_dir))
        idx_mods_matched_dir = False
        try:
            from ts4 import gameindex
            from ts4.dbpf import ResourceKey
            idx_mods = gameindex.get('mods')
            if idx_mods and getattr(idx_mods, 'root_dir', None) and os.path.normcase(os.path.abspath(idx_mods.root_dir)) == norm_mods_abs:
                idx_mods_matched_dir = True
                for g_inst in _CANON_HEAD_GEOM_INSTANCES:
                    rk_g = ResourceKey(enums.T_GEOM, 0, g_inst)
                    rows_g = idx_mods.find_all(rk_g) if hasattr(idx_mods, 'find_all') else ([idx_mods.find(rk_g)] if idx_mods.find(rk_g) is not None else [])
                    for row in rows_g:
                        if row is None:
                            continue
                        rel_g = idx_mods.packages[int(row['pkg'])]
                        full_g = os.path.join(idx_mods.root_dir, rel_g)
                        if os.path.isfile(full_g):
                            _record_head_geom_candidate(g_inst, rel_g, os.path.getsize(full_g), None)
        except Exception:
            pass

        head_geom_hexes = [f"0x{g:016x}".lower() for g in _CANON_HEAD_GEOM_INSTANCES]
        ph_g = ','.join('?' for _ in head_geom_hexes)
        cur.execute(f"SELECT instance_hex, rel_path, file_size, sub_name FROM geom_override_index WHERE instance_hex IN ({ph_g})", head_geom_hexes)
        stale_geom_rels = set()
        for row in cur.fetchall():
            g_inst = int(row['instance_hex'], 16)
            rel_g = row['rel_path']
            s_name_g = row['sub_name'] if ('sub_name' in row.keys() and row['sub_name']) else None
            if not _record_head_geom_candidate(g_inst, rel_g, row['file_size'], s_name_g) and rel_g:
                stale_geom_rels.add(rel_g)

        # If this Mods folder hasn't been scanned for geom_override_scanned_files yet (and gameindex didn't cover it), index now
        need_geom_scan = False
        if not idx_mods_matched_dir:
            cur.execute("SELECT rel_path FROM geom_override_scanned_files LIMIT 5")
            sample_rows = cur.fetchall()
            if not sample_rows or not any(os.path.isfile(os.path.join(mods_dir, r['rel_path'])) for r in sample_rows if r['rel_path']):
                need_geom_scan = True
        if need_geom_scan and ensure_tray_mods_index(mods_dir):
            cur.execute(f"SELECT instance_hex, rel_path, file_size, sub_name FROM geom_override_index WHERE instance_hex IN ({ph_g})", head_geom_hexes)
            for row in cur.fetchall():
                g_inst = int(row['instance_hex'], 16)
                rel_g = row['rel_path']
                s_name_g = row['sub_name'] if ('sub_name' in row.keys() and row['sub_name']) else None
                _record_head_geom_candidate(g_inst, rel_g, row['file_size'], s_name_g)

        if stale_geom_rels:
            try:
                with cache_db._write_lock:
                    with conn:
                        for s_rel in stale_geom_rels:
                            s_norm = s_rel.replace('\\', '/')
                            conn.execute("DELETE FROM geom_override_index WHERE rel_path = ? OR rel_path = ?", (s_rel, s_norm))
                            conn.execute("DELETE FROM geom_override_scanned_files WHERE rel_path = ? OR rel_path = ?", (s_rel, s_norm))
            except Exception:
                pass

    # 3. Если остались ненайденные CC (>= 0x100000000), индексируем новые/изменённые моды единым многопоточным проходом
    custom_missing = {inst for inst in missing_instances if inst not in game_hits and inst >= 0x100000000}
    if custom_missing and mods_dir and os.path.isdir(mods_dir):
        if ensure_tray_mods_index(mods_dir):
            miss_map = {f"0x{inst:016x}".lower(): inst for inst in custom_missing}
            miss_hexes = list(miss_map.keys())
            placeholders = ','.join('?' for _ in miss_hexes)
            cur.execute(f"SELECT instance_hex, rel_path, file_size, sub_name FROM casp_index WHERE instance_hex IN ({placeholders})", miss_hexes)
            for row in cur.fetchall():
                i_hex = row['instance_hex'].lower()
                inst_val = miss_map.get(i_hex)
                rel = row['rel_path']
                full = os.path.join(mods_dir, rel)
                if inst_val is not None and os.path.isfile(full):
                    s_name = row['sub_name'] if ('sub_name' in row.keys() and row['sub_name']) else None
                    if inst_val not in cached_hits:
                        cached_hits[inst_val] = (rel, row['file_size'], s_name)
                        cached_duplicates[inst_val] = [rel]
                    else:
                        if rel not in cached_duplicates[inst_val]:
                            cached_duplicates[inst_val].append(rel)

    manifest_cache = {}
    to_update_sub_names = []

    def _resolve_merge_sub(rel_path, target_inst, initial_sub_name=None):
        sub_name = initial_sub_name
        sub_idx = None
        if mods_dir and (not sub_name or '.merge' in rel_path.lower()):
            if rel_path not in manifest_cache:
                full_pkg = os.path.join(mods_dir, rel_path)
                if os.path.isfile(full_pkg):
                    try:
                        from ts4.merge import MANIFEST_TYPE, parse_merge_manifest
                        pkg_m = open_package(full_pkg)
                        m_entries = pkg_m.by_type(MANIFEST_TYPE)
                        if m_entries:
                            m_data = pkg_m.read(m_entries[0])
                            m_map = {}
                            for s_num, sub in enumerate(parse_merge_manifest(m_data)):
                                raw_n = sub.get('name') or ''
                                cl_n = raw_n[:-8] if raw_n.lower().endswith('.package') else raw_n
                                for _rtype, _group, i in sub.get('keys', ()):
                                    m_map[i] = (cl_n, s_num)
                            manifest_cache[rel_path] = m_map
                        else:
                            manifest_cache[rel_path] = None
                    except Exception:
                        manifest_cache[rel_path] = None
                else:
                    manifest_cache[rel_path] = None
            pkg_map = manifest_cache.get(rel_path)
            if pkg_map:
                entry_val = pkg_map.get(target_inst)
                if isinstance(entry_val, tuple):
                    if not sub_name:
                        sub_name = entry_val[0]
                    sub_idx = entry_val[1]
                elif entry_val and not sub_name:
                    sub_name = entry_val
        is_merged_pkg = bool(sub_name) or (sub_idx is not None) or (manifest_cache.get(rel_path) is not None) or ('.merge' in rel_path.lower())
        return sub_name, sub_idx, is_merged_pkg

    def _build_head_geom_mod_entry(casp_inst, casp_hex, slot_en, slot_ru, g_inst):
        rel_g, f_size_g, sub_name_g = head_geom_hits[g_inst]
        sub_name_g, sub_idx_g, is_merged_g = _resolve_merge_sub(rel_g, g_inst, sub_name_g)
        f_name_g = os.path.basename(rel_g)
        dup_files_g = head_geom_dups.get(g_inst, [rel_g])
        return {
            'instance': casp_inst,
            'instanceHex': casp_hex,
            'geomInstanceHex': f"0x{g_inst:016x}",
            'isGeomOverride': True,
            'isHeadOverride': True,
            'slotCode': 3,
            'bodyType': 3,
            'slotName': slot_en,
            'slotNameRu': slot_ru,
            'modName': f_name_g,
            'subModName': sub_name_g,
            'subIndex': sub_idx_g,
            'isMerged': is_merged_g,
            'relPath': rel_g,
            'sizeBytes': f_size_g,
            'sizeFormatted': f"{(f_size_g / (1024 * 1024)):.2f} MB" if f_size_g >= 1024 * 1024 else f"{max(1, f_size_g // 1024)} KB",
            'status': 'found',
            'statusLabelRu': 'Установлен',
            'statusLabelEn': 'Installed',
            'isCustomContent': True,
            'isDuplicate': len(dup_files_g) > 1,
            'duplicateFiles': dup_files_g,
        }

    sim_is_fairy = _is_sim_fairy(sim_occult=sim_occult, sim_traits=sim_traits)
    found_head_override = False
    results = []
    for cp in cas_parts:
        inst = cp['instance']
        hit = cached_hits.get(inst)
        slot_code = cp.get('slotCode', 0)
        if slot_code == 114 and inst < 0x100000000 and not hit:
            if inst in _NULL_EA_WING_INSTANCES or not sim_is_fairy:
                continue
        if hit:
            rel_path = hit[0]
            f_size = hit[1]
            init_sub = hit[2] if len(hit) > 2 else None
            sub_name, sub_idx, is_merged_pkg = _resolve_merge_sub(rel_path, inst, init_sub)
            if not init_sub and sub_name:
                to_update_sub_names.append((sub_name, cp['instanceHex'].lower()))

            f_name = os.path.basename(rel_path)
            dup_files = cached_duplicates.get(inst, [rel_path])
            is_dup = len(dup_files) > 1
            if slot_code == 3:
                found_head_override = True

            results.append({
                'instance': inst,
                'instanceHex': cp['instanceHex'],
                'slotCode': slot_code,
                'bodyType': slot_code,
                'slotName': cp['slotName'],
                'slotNameRu': cp['slotNameRu'],
                'modName': f_name,
                'subModName': sub_name,
                'subIndex': sub_idx,
                'isMerged': is_merged_pkg,
                'relPath': rel_path,
                'sizeBytes': f_size,
                'sizeFormatted': f"{(f_size / (1024 * 1024)):.2f} MB" if f_size >= 1024*1024 else f"{max(1, f_size // 1024)} KB",
                'status': 'found',
                'statusLabelRu': 'Установлен',
                'statusLabelEn': 'Installed',
                'isCustomContent': True,
                'isHeadOverride': bool(slot_code == 3),
                'isDuplicate': is_dup,
                'duplicateFiles': dup_files,
            })
        elif inst in _HEAD_CASP_TO_GEOM and _HEAD_CASP_TO_GEOM[inst] in head_geom_hits:
            found_head_override = True
            results.append(_build_head_geom_mod_entry(
                inst, cp['instanceHex'], cp['slotName'], cp['slotNameRu'], _HEAD_CASP_TO_GEOM[inst]
            ))
        elif inst in game_hits:
            hit_info = game_hits[inst]
            if isinstance(hit_info, tuple):
                pkg_rel, c_name, is_anat = hit_info
            else:
                pkg_rel, c_name, is_anat = hit_info, None, False
            # Определение кода дополнения: EP01..EP21, GP01..GP12, SP01..SP82, FP01
            pack_code = None
            for segment in pkg_rel.replace('\\', '/').split('/'):
                seg_u = segment.upper()
                if seg_u.startswith(('EP', 'GP', 'SP', 'FP')) and len(seg_u) == 4 and seg_u[2:].isdigit():
                    pack_code = seg_u
                    break

            if pack_code:
                pack_info = PACK_NAMES.get(pack_code, {'ru': pack_code, 'en': pack_code})
                pack_title_ru = pack_info.get('ru', pack_code)
                pack_title_en = pack_info.get('en', pack_code)
                results.append({
                    'instance': inst,
                    'instanceHex': cp['instanceHex'],
                    'name': c_name or cp['slotName'],
                    'caspName': c_name,
                    'isAnatomical': is_anat,
                    'slotCode': slot_code,
                    'bodyType': slot_code,
                    'slotName': cp['slotName'],
                    'slotNameRu': cp['slotNameRu'],
                    'modName': f"[{pack_code}] {pack_title_ru}",
                    'modNameRu': f"[{pack_code}] {pack_title_ru}",
                    'modNameEn': f"[{pack_code}] {pack_title_en}",
                    'packCode': pack_code,
                    'relPath': f"__game__/{pkg_rel}",
                    'sizeBytes': 0,
                    'sizeFormatted': pack_code,
                    'status': 'game_dlc',
                    'statusLabelRu': f"DLC: {pack_code}",
                    'statusLabelEn': f"DLC: {pack_code}",
                    'isCustomContent': False,
                    'isDuplicate': False,
                    'duplicateFiles': [],
                })
            else:
                results.append({
                    'instance': inst,
                    'instanceHex': cp['instanceHex'],
                    'name': c_name or cp['slotName'],
                    'caspName': c_name,
                    'isAnatomical': is_anat,
                    'slotCode': slot_code,
                    'bodyType': slot_code,
                    'slotName': cp['slotName'],
                    'slotNameRu': cp['slotNameRu'],
                    'modName': 'Базовая игра',
                    'modNameRu': 'Базовая игра',
                    'modNameEn': 'Base Game',
                    'packCode': 'BASE',
                    'relPath': f"__game__/{pkg_rel}",
                    'sizeBytes': 0,
                    'sizeFormatted': 'Base Game',
                    'status': 'game_base',
                    'statusLabelRu': 'Базовая игра',
                    'statusLabelEn': 'Base Game',
                    'isCustomContent': False,
                    'isDuplicate': False,
                    'duplicateFiles': [],
                })
        else:
            # Ни в папке Mods, ни в установленной игре
            is_game_seq = (inst < 0x100000000)
            if is_game_seq:
                results.append({
                    'instance': inst,
                    'instanceHex': cp['instanceHex'],
                    'slotCode': slot_code,
                    'bodyType': slot_code,
                    'slotName': cp['slotName'],
                    'slotNameRu': cp['slotNameRu'],
                    'modName': 'DLC не установлено',
                    'modNameRu': 'DLC не установлено',
                    'modNameEn': 'DLC not installed',
                    'relPath': '',
                    'sizeBytes': 0,
                    'sizeFormatted': '—',
                    'status': 'missing_dlc',
                    'statusLabelRu': 'DLC не установлено',
                    'statusLabelEn': 'DLC not installed',
                    'isCustomContent': False,
                    'isDuplicate': False,
                    'duplicateFiles': [],
                })
            else:
                results.append({
                    'instance': inst,
                    'instanceHex': cp['instanceHex'],
                    'slotCode': slot_code,
                    'bodyType': slot_code,
                    'slotName': cp['slotName'],
                    'slotNameRu': cp['slotNameRu'],
                    'modName': 'Не найден в Mods',
                    'modNameRu': 'Не найден в Mods',
                    'modNameEn': 'Missing from Mods',
                    'relPath': '',
                    'sizeBytes': 0,
                    'sizeFormatted': '—',
                    'status': 'missing',
                    'statusLabelRu': 'Не найден в Mods',
                    'statusLabelEn': 'Missing from Mods',
                    'isCustomContent': True,
                    'isDuplicate': False,
                    'duplicateFiles': [],
                })

    if not found_head_override and head_geom_hits and (not sim_species or str(sim_species).lower() == 'human'):
        age_l = str(sim_age or 'Adult').lower()
        gen_l = str(sim_gender or 'Female').lower()
        if 'infant' in age_l:
            canon_casp, canon_geom = 0x0000000000045580, 0xF55D11CEB36BB8A1
        elif 'toddler' in age_l:
            canon_casp, canon_geom = 0x00000000000206C9, 0xD3D82C46D3C42F2E
        elif 'child' in age_l:
            canon_casp, canon_geom = 0x0000000000006CA8, 0x9953316D1243AED3
        elif 'male' in gen_l and 'female' not in gen_l:
            canon_casp, canon_geom = 0x000000000000229C, 0xC7B7131033261079
        else:
            canon_casp, canon_geom = 0x0000000000001B41, 0x3E68F8B6F44DA2AA
        if canon_geom in head_geom_hits:
            head_entry = _build_head_geom_mod_entry(
                canon_casp, f"0x{canon_casp:016x}", 'Head', 'Голова', canon_geom
            )
            head_entry['outfits'] = []
            results.append(head_entry)

    if to_update_sub_names:
        try:
            with cache_db._write_lock:
                with conn:
                    conn.executemany(
                        "UPDATE casp_index SET sub_name = ? WHERE instance_hex = ?",
                        to_update_sub_names
                    )
        except Exception:
            pass

    # Обогащаем результаты метаданными из mod_summaries (isPreset, isSlider, presetType, etc.)
    pkg_rels = set(r.get('relPath') for r in results if r.get('relPath') and not r.get('relPath').startswith('__game__'))
    summary_map = {}
    if pkg_rels:
        try:
            placeholders_summ = ','.join('?' for _ in pkg_rels)
            cur.execute(f"SELECT rel_path, summary_json FROM mod_summaries WHERE rel_path IN ({placeholders_summ})", list(pkg_rels))
            for s_row in cur.fetchall():
                try:
                    summary_map[s_row['rel_path']] = json.loads(s_row['summary_json'])
                except Exception:
                    pass
        except Exception:
            pass

    for r in results:
        summ = summary_map.get(r.get('relPath'))
        is_mod_slot = r.get('slotCode') in (998, 999)
        if summ and is_mod_slot:
            r['isPreset'] = bool(summ.get('isPreset'))
            r['isSlider'] = bool(summ.get('isSlider'))
            r['presetType'] = summ.get('presetType')
            r['isBodyPreset'] = bool(summ.get('isBodyPreset'))
            r['modType'] = summ.get('modType')
        else:
            r['isPreset'] = False
            r['isSlider'] = False
            r['presetType'] = None
            r['isBodyPreset'] = False
            summ_mt = summ.get('modType') if summ else None
            r['modType'] = 'cas' if summ_mt in ('preset', 'slider') else summ_mt

    # Обработка пресетов и слайдеров сима из sim_modifiers
    matched_cc_instances = set()
    if sim_modifiers:
        mod_hex_map = {f"0x{m['instance']:016x}".lower(): (m['instance'], m.get('value', 1.0)) for m in sim_modifiers if m.get('instance')}
        if mods_dir and os.path.isdir(mods_dir) and mod_hex_map:
            # 1. Создаем таблицу deformer_index если еще не создана
            with cache_db._write_lock:
                with conn:
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS deformer_index (
                            instance_hex TEXT,
                            rel_path TEXT,
                            file_size INTEGER,
                            mtime REAL,
                            is_preset INTEGER,
                            is_slider INTEGER,
                            preset_type TEXT,
                            sub_name TEXT
                        );
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_def_hex ON deformer_index(instance_hex);")
                    cur.execute("PRAGMA table_info(deformer_index);")
                    cols = [c['name'] for c in cur.fetchall()]
                    if 'sub_name' not in cols:
                        conn.execute("ALTER TABLE deformer_index ADD COLUMN sub_name TEXT;")
                        conn.execute("DELETE FROM deformer_scanned_files;")
                        conn.execute("DELETE FROM deformer_index;")
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS deformer_scanned_files (
                            rel_path TEXT PRIMARY KEY,
                            mtime REAL
                        );
                    """)

            DEFORMER_TYPES = {
                0x5B282D45,  # CASPreset Catalog
                enums.T_CAS_PRESET,  # 0xEAA32ADD CASPreset
                enums.T_SCULPT,  # 0x9D1AB874 Sculpt
                0xC5F6763E,  # SimModifier
                0x8B18FF6E,  # FacialModifier
                0x8B18CA4F,  # Sculpt/Slider
                0x0166038C,  # HotSpotControl
                0xDB43E069,  # BOND BoneDelta / DMAP
                0x0355E0A6,  # SimModifier bone delta
                0x067CAA11,  # BGEO
            }

            # 2. Инкрементальное обновление индексов пресетов/слайдеров из mod_summaries
            cur.execute("SELECT rel_path, mtime FROM deformer_scanned_files;")
            def_scanned_map = {row['rel_path']: row['mtime'] for row in cur.fetchall()}

            # 3. Выборка из SQLite и валидация наличия файлов на диске
            hex_keys_def = list(mod_hex_map.keys())
            placeholders_def = ','.join('?' for _ in hex_keys_def)
            cur.execute(f"""
                SELECT instance_hex, rel_path, file_size, is_preset, is_slider, preset_type, sub_name
                FROM deformer_index
                WHERE instance_hex IN ({placeholders_def})
            """, hex_keys_def)

            valid_hits = []
            stale_def_rels = set()
            found_instances_set = set()

            for d_row in cur.fetchall():
                ps_rel = d_row['rel_path']
                full_p = os.path.join(mods_dir, ps_rel) if (mods_dir and ps_rel) else None
                if full_p and os.path.isfile(full_p):
                    valid_hits.append(d_row)
                    found_instances_set.add(d_row['instance_hex'].lower())
                else:
                    if ps_rel:
                        stale_def_rels.add(ps_rel)

            if stale_def_rels:
                try:
                    with cache_db._write_lock:
                        with conn:
                            for s_chunk in range(0, len(stale_def_rels), 500):
                                chunk = list(stale_def_rels)[s_chunk:s_chunk + 500]
                                ph = ','.join(['?'] * len(chunk))
                                conn.execute(f"DELETE FROM deformer_index WHERE rel_path IN ({ph})", chunk)
                                conn.execute(f"DELETE FROM deformer_scanned_files WHERE rel_path IN ({ph})", chunk)
                except Exception:
                    pass

            # 4. Если остались ненайденные модификаторы, используем единый многопоточный индекс Mods
            missing_def_hexes = set(hex_keys_def) - found_instances_set
            if missing_def_hexes and mods_dir and os.path.isdir(mods_dir):
                if ensure_tray_mods_index(mods_dir):
                    missing_placeholders = ','.join('?' for _ in missing_def_hexes)
                    cur.execute(f"""
                        SELECT instance_hex, rel_path, file_size, is_preset, is_slider, preset_type, sub_name
                        FROM deformer_index
                        WHERE instance_hex IN ({missing_placeholders})
                    """, list(missing_def_hexes))
                    for d_row in cur.fetchall():
                        ps_rel = d_row['rel_path']
                        full_p = os.path.join(mods_dir, ps_rel) if (mods_dir and ps_rel) else None
                        if full_p and os.path.isfile(full_p):
                            valid_hits.append(d_row)

            def is_gender_compatible(path_or_name: str, s_gender: str) -> bool:
                if not s_gender:
                    return True
                s_low = path_or_name.lower()
                g_low = s_gender.lower()
                if g_low == 'male':
                    if 'female' in s_low or '(af)' in s_low or '_af_' in s_low or 'yfbody' in s_low:
                        return False
                elif g_low == 'female':
                    if (' male' in s_low or '_male' in s_low or '(am)' in s_low or '_am_' in s_low or 'ymbody' in s_low) and 'female' not in s_low:
                        return False
                return True

            def get_pkg_manifest_map(rel_path):
                if rel_path in manifest_cache:
                    return manifest_cache[rel_path]
                full_pkg = os.path.join(mods_dir, rel_path)
                if os.path.isfile(full_pkg):
                    try:
                        from ts4.dbpf import open_package
                        from ts4.merge import MANIFEST_TYPE, parse_merge_manifest
                        pkg_m = open_package(full_pkg)
                        m_entries = pkg_m.by_type(MANIFEST_TYPE)
                        if m_entries:
                            m_data = pkg_m.read(m_entries[0])
                            m_map = {}
                            for sub in parse_merge_manifest(m_data):
                                raw_n = sub.get('name') or ''
                                cl_n = raw_n[:-8] if raw_n.lower().endswith('.package') else raw_n
                                for rtype, group, i in sub.get('keys', ()):
                                    m_map[i] = cl_n
                            manifest_cache[rel_path] = m_map
                            return m_map
                    except Exception:
                        pass
                manifest_cache[rel_path] = None
                return None

            # Pick ONE winning source row per instance_hex across all matching packages
            # (prefer enabled .package over .packageOFF, then gender compatibility as tiebreaker)
            best_row_by_hex = {}
            for d_row in valid_hits:
                i_hex = d_row['instance_hex'].lower()
                if i_hex not in mod_hex_map:
                    continue
                ps_rel = d_row['rel_path']
                sub_name = d_row['sub_name'] if 'sub_name' in d_row.keys() else None
                if not sub_name and mods_dir:
                    m_map = get_pkg_manifest_map(ps_rel)
                    if m_map:
                        m_inst_val = int(i_hex, 16)
                        sub_name = m_map.get(m_inst_val)

                check_target = sub_name or ps_rel
                is_def_slider = bool(d_row['is_slider'])
                is_enabled = not ps_rel.lower().endswith('.packageoff')
                is_g_compat = is_gender_compatible(check_target, sim_gender) if sim_gender else True
                cand_rank = (1 if is_enabled else 0, 1 if is_g_compat else 0, 1 if is_def_slider else 0)
                prev = best_row_by_hex.get(i_hex)
                if prev is None or cand_rank > prev[0]:
                    best_row_by_hex[i_hex] = (cand_rank, d_row, ps_rel, sub_name)

            rows_by_item = {}
            for i_hex, (_rank, d_row, ps_rel, sub_name) in best_row_by_hex.items():
                item_key = (ps_rel, sub_name, d_row['preset_type'] or '', i_hex if not sub_name else '')
                if item_key not in rows_by_item:
                    rows_by_item[item_key] = {
                        'info': d_row,
                        'sub_name': sub_name,
                        'matches': {}
                    }
                rows_by_item[item_key]['matches'][i_hex] = mod_hex_map[i_hex]

            body_presets = []
            other_mods = []
            for (ps_rel, sub_name, _, _), pdata in rows_by_item.items():
                d_row = pdata['info']
                is_p = bool(d_row['is_preset'])
                is_s = bool(d_row['is_slider'])
                p_tp = d_row['preset_type'] or ''
                if sub_name:
                    s_low = sub_name.lower()
                    if 'slider' in s_low:
                        is_s = True
                        is_p = False
                    elif 'body' in s_low:
                        p_tp = 'Body Preset'
                        is_p = True
                    elif 'eye' in s_low and 'eyebrow' not in s_low:
                        p_tp = 'Eyes Preset'
                        is_p = True
                    elif 'nose' in s_low:
                        p_tp = 'Nose Preset'
                        is_p = True
                    elif 'mouth' in s_low or 'lip' in s_low:
                        p_tp = 'Mouth Preset'
                        is_p = True
                    elif 'ear' in s_low:
                        p_tp = 'Ears Preset'
                        is_p = True
                    elif 'cheek' in s_low:
                        p_tp = 'Cheeks Preset'
                        is_p = True
                    elif 'jaw' in s_low:
                        p_tp = 'Jaw Preset'
                        is_p = True
                    elif 'chin' in s_low:
                        p_tp = 'Chin Preset'
                        is_p = True

                is_bp = (not is_s) and ((p_tp == 'Body Preset') or (is_p and 'body' in (sub_name or ps_rel).lower()))
                score = len(pdata['matches'])
                if is_bp:
                    body_presets.append((score, ps_rel, sub_name, pdata, is_p, is_s, p_tp))
                else:
                    other_mods.append((score, ps_rel, sub_name, pdata, is_p, is_s, p_tp))

            # Deduplicate body presets only if two packages match the exact same modifier set
            body_presets.sort(key=lambda x: x[0], reverse=True)
            chosen_body_presets = []
            seen_body_instance_sets = []
            for score, ps_rel, sub_name, pdata, is_p, is_s, p_tp in body_presets:
                inst_keys = frozenset(pdata['matches'].keys())
                if any(inst_keys == s for s in seen_body_instance_sets):
                    continue
                seen_body_instance_sets.append(inst_keys)
                chosen_body_presets.append((score, ps_rel, sub_name, pdata, is_p, is_s, p_tp))

            # Deduplicate other mods only if two packages match the exact same modifier set
            final_other_mods = []
            seen_other_instance_sets = []
            for score, ps_rel, sub_name, pdata, is_p, is_s, p_tp in other_mods:
                inst_keys = frozenset(pdata['matches'].keys())
                if any(inst_keys == s for s in seen_other_instance_sets):
                    continue
                seen_other_instance_sets.append(inst_keys)
                final_other_mods.append((score, ps_rel, sub_name, pdata, is_p, is_s, p_tp))

            matched_candidates = chosen_body_presets + final_other_mods

            existing_items = set(
                (r.get('relPath'), r.get('subModName'))
                for r in results
                if r.get('relPath') and (r.get('slotCode') in (998, 999) or r.get('isPreset') or r.get('isSlider'))
            )
            preset_ru_map = {
                'Body Preset': 'Пресет тела',
                'Eyes Preset': 'Пресет глаз',
                'Nose Preset': 'Пресет носа',
                'Mouth Preset': 'Пресет губ',
                'Cheeks Preset': 'Пресет щек',
                'Head Preset': 'Пресет головы',
                'Jaw Preset': 'Пресет челюсти',
                'Chin Preset': 'Пресет подбородка',
                'Ears Preset': 'Пресет ушей',
                'Eyebrows Preset': 'Пресет бровей',
            }

            for score, ps_rel, sub_name, pdata, is_p, is_s, p_tp in matched_candidates:
                modifier_instances = []
                for hex_k, (inst_int, raw_w) in pdata['matches'].items():
                    matched_cc_instances.add(inst_int)
                    modifier_instances.append({
                        'instanceHex': f"0x{inst_int:016x}",
                        'value': float(raw_w) if raw_w is not None else 1.0
                    })
                d_row = pdata['info']
                f_size = d_row['file_size']
                f_name = os.path.basename(ps_rel)
                f_size_fmt = f"{(f_size / (1024 * 1024)):.2f} MB" if f_size >= 1024*1024 else f"{max(1, f_size // 1024)} KB"
                first_hex = next(iter(pdata['matches']))
                m_inst, val = pdata['matches'][first_hex]
                if is_p and not is_s and len(modifier_instances) <= 1:
                    val = 1.0

                item_key = (ps_rel, sub_name)
                if item_key in existing_items:
                    for r in results:
                        if r.get('relPath') == ps_rel and r.get('subModName') == sub_name and (r.get('slotCode') in (998, 999) or r.get('isPreset') or r.get('isSlider')):
                            r['sliderValue'] = val
                            existing_mi = r.get('modifierInstances') or []
                            seen_mi = {x.get('instanceHex', '').lower() for x in existing_mi}
                            for mi in modifier_instances:
                                if mi['instanceHex'].lower() not in seen_mi:
                                    existing_mi.append(mi)
                                    seen_mi.add(mi['instanceHex'].lower())
                            r['modifierInstances'] = existing_mi
                            if not r.get('isPreset') and not r.get('isSlider'):
                                r['isPreset'] = is_p
                                r['isSlider'] = is_s
                                r['presetType'] = p_tp
                                r['isBodyPreset'] = bool(p_tp == 'Body Preset' and not is_s)
                    continue

                p_type = p_tp or ('Preset' if is_p else 'Slider')
                p_type_ru = preset_ru_map.get(p_type, ('Пресет' if is_p else 'Слайдер'))
                is_merged_pkg = bool(sub_name) or (manifest_cache.get(ps_rel) is not None) or ('.merge' in ps_rel.lower())

                results.append({
                    'instance': m_inst,
                    'instanceHex': f"0x{m_inst:016x}",
                    'slotCode': 999 if is_p else 998,
                    'bodyType': 999 if is_p else 998,
                    'slotName': p_type,
                    'slotNameRu': p_type_ru,
                    'modName': f_name,
                    'subModName': sub_name,
                    'isMerged': is_merged_pkg,
                    'relPath': ps_rel,
                    'sizeBytes': f_size,
                    'sizeFormatted': f_size_fmt,
                    'status': 'found',
                    'statusLabelRu': 'Установлен',
                    'statusLabelEn': 'Installed',
                    'isCustomContent': True,
                    'isPreset': is_p,
                    'isSlider': is_s,
                    'presetType': p_type,
                    'isBodyPreset': bool(p_type == 'Body Preset' and not is_s),
                    'sliderValue': val,
                    'modifierInstances': modifier_instances,
                    'outfits': []
                })

        # Обработка официальных (EA base game & DLC) пресетов и слайдеров сима
        try:
            from server import load_game_dir
            active_game_dir = load_game_dir()
        except Exception:
            active_game_dir = None
        if active_game_dir:
            try:
                from ts4 import deformers
                for m in sim_modifiers:
                    m_inst = m.get('instance')
                    if not m_inst or m_inst in matched_cc_instances:
                        continue
                    g_info = deformers.get_game_modifier_info(active_game_dir, m_inst)
                    if not g_info:
                        continue

                    pack_code = g_info.get('packCode')
                    is_p = g_info.get('isPreset', True)
                    is_s = g_info.get('isSlider', False)
                    p_tp = g_info.get('presetType', 'Preset')
                    slot_ru = g_info.get('slotNameRu', 'Слайдер CAS')
                    slot_en = g_info.get('slotNameEn', 'CAS Slider')
                    val = m.get('value', 1.0)

                    if pack_code and pack_code != 'BASE':
                        pack_info = PACK_NAMES.get(pack_code, {'ru': pack_code, 'en': pack_code})
                        pack_title_ru = pack_info.get('ru', pack_code)
                        pack_title_en = pack_info.get('en', pack_code)
                        mod_name_ru = f"[{pack_code}] {slot_ru}"
                        mod_name_en = f"[{pack_code}] {slot_en}"
                        status_code = 'game_dlc'
                        status_label_ru = f"DLC: {pack_code}"
                        status_label_en = f"DLC: {pack_code}"
                    else:
                        mod_name_ru = slot_ru
                        mod_name_en = slot_en
                        status_code = 'game_base'
                        status_label_ru = 'Базовая игра'
                        status_label_en = 'Base Game'

                    results.append({
                        'instance': m_inst,
                        'instanceHex': f"0x{m_inst:016x}",
                        'slotCode': 999 if is_p else 998,
                        'bodyType': 999 if is_p else 998,
                        'slotName': slot_en,
                        'slotNameRu': slot_ru,
                        'modName': mod_name_ru,
                        'modNameRu': mod_name_ru,
                        'modNameEn': mod_name_en,
                        'subModName': None,
                        'isMerged': False,
                        'relPath': f"__game__/SimModifier/{m_inst:016x}",
                        'sizeBytes': 0,
                        'sizeFormatted': pack_code or 'Base Game',
                        'status': status_code,
                        'statusLabelRu': status_label_ru,
                        'statusLabelEn': status_label_en,
                        'packCode': pack_code or 'BASE',
                        'isCustomContent': False,
                        'isPreset': is_p,
                        'isSlider': is_s,
                        'presetType': p_tp,
                        'isBodyPreset': (p_tp == 'Body Preset'),
                        'sliderValue': val,
                        'outfits': []
                    })
            except Exception:
                pass

    # Обработка DATA-модов сима (кастомные черты характера и т.д.)
    if sim_traits:
        matched_traits = match_traits_with_mods(sim_traits, mods_dir) if mods_dir else {}
        for t in sim_traits:
            is_custom = t.get('isCustom') or (t.get('isCustom') is not False and (t.get('catKey') == 'unknown' or (t.get('code') or '').startswith('trait_0x')))
            if is_custom:
                t_inst = t.get('traitId')
                t_hex = (t.get('traitIdHex') or (f"0x{t_inst:016x}" if t_inst else '')).lower()
                hits = matched_traits.get(t_inst) or []
                if hits:
                    best_rel, best_size, best_name = hits[0]
                    f_size_fmt = f"{(best_size / (1024 * 1024)):.2f} MB" if best_size >= 1024*1024 else f"{max(1, best_size // 1024)} KB"
                    dup_files = [h[0] for h in hits]
                    is_dup = len(dup_files) > 1
                    clean_name = best_name or os.path.basename(best_rel)

                    t['relPath'] = best_rel
                    t['status'] = 'found'
                    t['statusLabelRu'] = 'Установлен'
                    t['statusLabelEn'] = 'Installed'
                    t['sizeBytes'] = best_size
                    t['sizeFormatted'] = f_size_fmt
                    t['modName'] = clean_name
                    t['isDuplicate'] = is_dup
                    t['duplicateFiles'] = dup_files

                    results.append({
                        'instance': t_inst,
                        'instanceHex': t.get('traitIdHex') or t_hex,
                        'slotCode': 997,
                        'bodyType': 997,
                        'slotName': 'Trait (DATA)',
                        'slotNameRu': 'Черта характера (DATA)',
                        'modName': clean_name,
                        'subModName': None,
                        'isMerged': False,
                        'relPath': best_rel,
                        'sizeBytes': best_size,
                        'sizeFormatted': f_size_fmt,
                        'status': 'found',
                        'statusLabelRu': 'Установлен',
                        'statusLabelEn': 'Installed',
                        'isCustomContent': True,
                        'isDataMod': True,
                        'isDuplicate': is_dup,
                        'duplicateFiles': dup_files,
                        'outfits': []
                    })
                else:
                    results.append({
                        'instance': t_inst,
                        'instanceHex': t.get('traitIdHex') or t_hex,
                        'slotCode': 997,
                        'bodyType': 997,
                        'slotName': 'Trait (DATA)',
                        'slotNameRu': 'Черта характера (DATA)',
                        'modName': t.get('nameRu') or t.get('nameEn') or t.get('code') or f"Trait {t_hex}",
                        'subModName': None,
                        'isMerged': False,
                        'relPath': '',
                        'sizeBytes': 0,
                        'sizeFormatted': '—',
                        'status': 'missing',
                        'statusLabelRu': 'Не найден в Mods',
                        'statusLabelEn': 'Missing from Mods',
                        'isCustomContent': True,
                        'isDataMod': True,
                        'isDuplicate': False,
                        'duplicateFiles': [],
                        'outfits': []
                    })

    # Привязываем принадлежность к конкретным нарядам сима
    for r in results:
        r_inst = r['instance']
        r['outfits'] = []
        if sim_outfits:
            for o in sim_outfits:
                if r_inst in o.get('parts', []):
                    r['outfits'].append({
                        'category': o['category'],
                        'categoryKey': o['categoryKey'],
                        'index': o['index'],
                        'labelRu': o['labelRu'],
                        'labelEn': o['labelEn'],
                        'categoryNameRu': o['categoryNameRu'],
                        'categoryNameEn': o['categoryNameEn'],
                        'icon': o['categoryIcon'],
                    })

    status_order = {'found': 0, 'game_dlc': 1, 'game_base': 2, 'missing': 3, 'missing_dlc': 4}
    results.sort(key=lambda x: (status_order.get(x['status'], 5), x['slotNameRu']))
    return results


def get_household_summary(household_dir, rel_path, mods_dir=None):
    """
    Легковесная сводка о семье для вывода в сетку карточек (modGrid).
    """
    files_info = find_household_in_dir(household_dir)
    if not files_info:
        return None

    meta = parse_trayitem(files_info['trayitem'])
    if not meta:
        meta = {
            'householdId': 0,
            'name': os.path.basename(household_dir),
            'description': '',
            'creator': '',
            'createdDate': '',
            'funds': 0,
            'packs': []
        }

    sims = []
    if files_info['householdbinary']:
        sims = parse_householdbinary(files_info['householdbinary'])

    main_hhi = files_info['hhi'][0] if files_info['hhi'] else None
    rel_clean = rel_path.replace('\\', '/')
    thumb_url = f"/api/tray/image?path={rel_clean}/{os.path.basename(main_hhi)}&v=5" if main_hhi else '/default_thumb.png'

    total_size = sum(os.path.getsize(os.path.join(household_dir, f)) for f in os.listdir(household_dir) if os.path.isfile(os.path.join(household_dir, f)))

    return {
        'name': meta['name'] or os.path.basename(household_dir),
        'relPath': rel_clean,
        'fullPath': household_dir,
        'author': meta['creator'] or 'ZSkaaa',
        'mtime': os.path.getmtime(files_info['trayitem']) if os.path.exists(files_info['trayitem']) else 0,
        'size': total_size,
        'isHousehold': True,
        'hasThumbnail': True,
        'thumbUrl': thumb_url,
        'householdId': meta['householdId'],
        'householdIdHex': files_info['instanceHex'],
        'description': meta['description'],
        'createdDate': meta['createdDate'],
        'funds': meta['funds'],
        'fundsFormatted': f"§{meta['funds']:,}".replace(',', ' '),
        'simCount': len(sims),
        'simNames': [s['fullName'] for s in sims],
        'packsCount': len(meta['packs']),
        'isModded': bool(meta.get('isModded', False)),
    }


def find_household_in_dir(target_dir, instance_hex=None):
    """
    Проверяет, содержит ли target_dir файлы семьи The Sims 4.
    Если передан instance_hex, находит комплект файлов конкретной семьи в плоской папке Tray.
    Возвращает словарь с путями к связанным файлам или None.
    """
    files = _get_dir_file_names(target_dir)
    if not files:
        return None

    inst_filter = instance_hex.lower().replace('0x', '') if instance_hex else None

    if inst_filter:
        trayitems = [f for f in files if f.lower().endswith('.trayitem') and inst_filter in f.lower() and not f.startswith('._')]
        householdbinaries = [f for f in files if f.lower().endswith('.householdbinary') and inst_filter in f.lower() and not f.startswith('._')]
    else:
        trayitems = [f for f in files if f.lower().endswith('.trayitem') and not f.startswith('._')]
        householdbinaries = [f for f in files if f.lower().endswith('.householdbinary') and not f.startswith('._')]

    if not trayitems and not householdbinaries:
        return None

    main_trayitem = trayitems[0] if trayitems else None
    inst_hex = ''
    if main_trayitem and '!' in main_trayitem:
        inst_hex = main_trayitem.split('!')[1].split('.')[0].lower()
    elif householdbinaries and '!' in householdbinaries[0]:
        inst_hex = householdbinaries[0].split('!')[1].split('.')[0].lower()
    elif inst_filter:
        inst_hex = f"0x{inst_filter}"

    hhi_files = []
    sgi_files = []
    hb_file = None

    target_match_inst = inst_filter or (inst_hex.replace('0x', '') if inst_hex else None)

    for f in files:
        if f.startswith('._'):
            continue
        low = f.lower()
        full = os.path.join(target_dir, f)
        if target_match_inst:
            if target_match_inst in low:
                if low.endswith('.householdbinary'):
                    hb_file = full
                elif low.endswith('.hhi'):
                    hhi_files.append(full)
            if low.endswith('.sgi'):
                sgi_files.append(full)
        else:
            if low.endswith('.householdbinary'):
                hb_file = full
            elif low.endswith('.hhi'):
                hhi_files.append(full)
            elif low.endswith('.sgi'):
                sgi_files.append(full)

    hhi_files.sort(key=lambda x: os.path.getsize(x) if os.path.exists(x) else 0, reverse=True)
    sgi_files.sort()

    return {
        'folder': target_dir,
        'instanceHex': inst_hex,
        'trayitem': os.path.join(target_dir, main_trayitem) if main_trayitem else None,
        'householdbinary': hb_file,
        'hhi': hhi_files,
        'sgi': sgi_files,
    }


def _is_tray_dir_meta_valid(tray_dir):
    """Проверяет, совпадает ли текущее время модификации папки Tray с сохраненным в SQLite."""
    if not tray_dir or not os.path.isdir(tray_dir):
        return False, None, 0, 0
    try:
        st = os.stat(tray_dir)
        cur_mtime = st.st_mtime
        cur_mtime_ns = getattr(st, 'st_mtime_ns', int(cur_mtime * 1e9))
    except OSError:
        return False, None, 0, 0

    meta = cache_db.get_tray_folder_meta(tray_dir)
    if not meta:
        return False, None, cur_mtime, cur_mtime_ns

    saved_ns = meta.get('mtime_ns')
    if saved_ns is not None and saved_ns == cur_mtime_ns:
        return True, meta, cur_mtime, cur_mtime_ns
    if abs(float(meta.get('mtime') or 0) - cur_mtime) < 0.001:
        return True, meta, cur_mtime, cur_mtime_ns
    return False, meta, cur_mtime, cur_mtime_ns


def count_tray_households(tray_dir):
    """
    Быстрый подсчет количества семей в папке Tray без глубокого парсинга Protobuf.
    Если папка Tray не менялась — мгновенно возвращает сохраненный счетчик из ОЗУ или SQLite.
    """
    if not tray_dir or not os.path.isdir(tray_dir):
        return 0
    norm_dir = os.path.normcase(os.path.abspath(tray_dir))
    with _TRAY_CACHE_LOCK:
        if _TRAY_CACHE_DATA is not None and _TRAY_CACHE_DIR == norm_dir:
            return len(_TRAY_CACHE_DATA)

    is_valid, meta, cur_mtime, cur_mtime_ns = _is_tray_dir_meta_valid(tray_dir)
    if is_valid and meta and meta.get('hh_count') is not None:
        return int(meta['hh_count'])

    insts = set()
    try:
        with os.scandir(tray_dir) as entries:
            for entry in entries:
                if not entry.is_file():
                    continue
                low = entry.name.lower()
                if low.startswith('._') or '!' not in low:
                    continue
                parts = low.split('!')
                if len(parts) >= 2:
                    type_part = parts[0]
                    rest = parts[1]
                    inst = rest.split('.')[0]
                    ext = os.path.splitext(rest)[1]
                    if (type_part == '0x00000001' and ext == '.trayitem') or ext == '.householdbinary':
                        insts.add(inst)
    except OSError:
        return 0
    return len(insts)


def count_tray_lots(tray_dir):
    """
    Быстрый подсчет количества домов и комнат в папке Tray без глубокого парсинга Protobuf.
    Если папка Tray не менялась — мгновенно возвращает сохраненный счетчик из ОЗУ или SQLite.
    """
    if not tray_dir or not os.path.isdir(tray_dir):
        return 0
    norm_dir = os.path.normcase(os.path.abspath(tray_dir))
    with _TRAY_LOTS_CACHE_LOCK:
        if _TRAY_LOTS_CACHE_DATA is not None and _TRAY_LOTS_CACHE_DIR == norm_dir:
            return len(_TRAY_LOTS_CACHE_DATA)

    is_valid, meta, cur_mtime, cur_mtime_ns = _is_tray_dir_meta_valid(tray_dir)
    if is_valid and meta and meta.get('lots_count') is not None:
        return int(meta['lots_count'])

    insts = set()
    try:
        with os.scandir(tray_dir) as entries:
            for entry in entries:
                if not entry.is_file():
                    continue
                low = entry.name.lower()
                if low.startswith('._') or '!' not in low:
                    continue
                parts = low.split('!')
                if len(parts) >= 2:
                    type_part = parts[0]
                    rest = parts[1]
                    inst = rest.split('.')[0]
                    ext = os.path.splitext(rest)[1]
                    if (type_part in ('0x00000002', '0x00000003') and ext == '.trayitem') or ext in ('.blueprint', '.room'):
                        insts.add(inst)
    except OSError:
        return 0
    return len(insts)


# --- Global In-Memory Tray Cache & Background Watcher ---
import threading
import time

_TRAY_CACHE_LOCK = threading.RLock()
_TRAY_CACHE_DATA = None       # List of household summary dicts
_TRAY_CACHE_DIR = None        # Normalized path of tray_dir
_TRAY_CACHE_VERSION = 1       # Monotonically increasing cache version integer
_TRAY_CACHE_MTIME = 0         # Dir mtime when cache was built
_TRAY_IS_UPDATING = False     # Flag if background scan is currently in progress
_TRAY_WATCHER_THREAD = None   # Background daemon watcher thread
_TRAY_OBSERVER = None         # watchdog Observer instance if active

_TRAY_LOTS_CACHE_LOCK = threading.RLock()
_TRAY_LOTS_CACHE_DATA = None       # List of lot summary dicts
_TRAY_LOTS_CACHE_DIR = None        # Normalized path of tray_dir
_TRAY_LOTS_CACHE_VERSION = 1       # Monotonically increasing cache version integer
_TRAY_LOTS_CACHE_MTIME = 0         # Dir mtime when cache was built
_TRAY_LOTS_IS_UPDATING = False     # Flag if background scan is currently in progress


def get_tray_cache_status(tray_dir=None):
    """Возвращает информацию о текущем состоянии кэша папки Tray (семьи)."""
    with _TRAY_CACHE_LOCK:
        norm_dir = os.path.normcase(os.path.abspath(tray_dir)) if tray_dir else None
        is_matched = bool(norm_dir and _TRAY_CACHE_DIR == norm_dir and _TRAY_CACHE_DATA is not None)
        return {
            'version': _TRAY_CACHE_VERSION,
            'count': len(_TRAY_CACHE_DATA) if _TRAY_CACHE_DATA is not None else 0,
            'isUpdating': _TRAY_IS_UPDATING,
            'isCached': is_matched
        }


def get_tray_lots_cache_status(tray_dir=None):
    """Возвращает информацию о текущем состоянии кэша домов и лотов папки Tray."""
    with _TRAY_LOTS_CACHE_LOCK:
        norm_dir = os.path.normcase(os.path.abspath(tray_dir)) if tray_dir else None
        is_matched = bool(norm_dir and _TRAY_LOTS_CACHE_DIR == norm_dir and _TRAY_LOTS_CACHE_DATA is not None)
        return {
            'version': _TRAY_LOTS_CACHE_VERSION,
            'count': len(_TRAY_LOTS_CACHE_DATA) if _TRAY_LOTS_CACHE_DATA is not None else 0,
            'isUpdating': _TRAY_LOTS_IS_UPDATING,
            'isCached': is_matched
        }


def invalidate_tray_cache():
    """Сбрасывает оперативный кэш семей и домов/лотов, инкрементирует номера версий."""
    global _TRAY_CACHE_DATA, _TRAY_CACHE_VERSION
    global _TRAY_LOTS_CACHE_DATA, _TRAY_LOTS_CACHE_VERSION
    with _TRAY_CACHE_LOCK:
        _TRAY_CACHE_DATA = None
        _TRAY_CACHE_VERSION += 1
    with _TRAY_LOTS_CACHE_LOCK:
        _TRAY_LOTS_CACHE_DATA = None
        _TRAY_LOTS_CACHE_VERSION += 1


def refresh_tray_cache_async(tray_dir, mods_dir=None):
    """Запускает обновление кэша Tray в фоновом потоке без блокировки вызывающего кода."""
    if not tray_dir or not os.path.isdir(tray_dir):
        return

    def _worker():
        global _TRAY_IS_UPDATING
        with _TRAY_CACHE_LOCK:
            if _TRAY_IS_UPDATING:
                return
            _TRAY_IS_UPDATING = True
        try:
            get_all_tray_households(tray_dir, mods_dir, force_refresh=True)
        except Exception:
            pass
        finally:
            with _TRAY_CACHE_LOCK:
                _TRAY_IS_UPDATING = False

    t = threading.Thread(target=_worker, daemon=True, name="TrayCacheAsyncRefresh")
    t.start()


def start_tray_watcher(tray_dir, mods_dir=None):
    """
    Запускает постоянный фоновый процесс мониторинга папки Tray.
    При первом запуске прогревает кэш в фоне, а при изменениях файлов
    автоматически пересканирует и обновляет кэш с дебаунсом.
    """
    global _TRAY_WATCHER_THREAD, _TRAY_OBSERVER
    if not tray_dir or not os.path.isdir(tray_dir):
        return

    with _TRAY_CACHE_LOCK:
        if _TRAY_WATCHER_THREAD is not None and _TRAY_WATCHER_THREAD.is_alive():
            return

        def _watcher_worker():
            global _TRAY_IS_UPDATING, _TRAY_LOTS_IS_UPDATING, _TRAY_OBSERVER
            norm_dir = os.path.normcase(os.path.abspath(tray_dir))

            # 1. Начальный прогрев кэша в фоне, если ещё не прогрет (без принудительного пересканирования диска, если папка Tray не менялась)
            need_warmup_hh = False
            with _TRAY_CACHE_LOCK:
                if _TRAY_CACHE_DATA is None or _TRAY_CACHE_DIR != norm_dir:
                    need_warmup_hh = True
            if need_warmup_hh:
                try:
                    with _TRAY_CACHE_LOCK:
                        _TRAY_IS_UPDATING = True
                    get_all_tray_households(tray_dir, mods_dir, force_refresh=False)
                except Exception:
                    pass
                finally:
                    with _TRAY_CACHE_LOCK:
                        _TRAY_IS_UPDATING = False

            need_warmup_lots = False
            with _TRAY_LOTS_CACHE_LOCK:
                if _TRAY_LOTS_CACHE_DATA is None or _TRAY_LOTS_CACHE_DIR != norm_dir:
                    need_warmup_lots = True
            if need_warmup_lots:
                try:
                    with _TRAY_LOTS_CACHE_LOCK:
                        _TRAY_LOTS_IS_UPDATING = True
                    get_all_tray_lots(tray_dir, mods_dir, force_refresh=False)
                except Exception:
                    pass
                finally:
                    with _TRAY_LOTS_CACHE_LOCK:
                        _TRAY_LOTS_IS_UPDATING = False

            # 2. Подключение watchdog observer, если доступен
            change_event = threading.Event()
            try:
                from watchdog.observers import Observer
                from watchdog.events import FileSystemEventHandler

                class _TrayChangeHandler(FileSystemEventHandler):
                    def on_any_event(self, event):
                        src = (event.src_path or '').lower()
                        if src.endswith(('.trayitem', '.householdbinary', '.hhi', '.sgi', '.blueprint', '.bpi', '.room')) or event.event_type in ('created', 'deleted', 'moved'):
                            change_event.set()

                event_handler = _TrayChangeHandler()
                observer = Observer()
                observer.schedule(event_handler, tray_dir, recursive=False)
                observer.daemon = True
                observer.start()
                _TRAY_OBSERVER = observer
            except Exception:
                _TRAY_OBSERVER = None

            # 3. Периодический мониторинг с резервной проверкой mtime папки
            last_mtime = 0
            try:
                last_mtime = os.path.getmtime(tray_dir)
            except OSError:
                pass

            while True:
                time.sleep(3.0)
                try:
                    cur_mtime = os.path.getmtime(tray_dir)
                except OSError:
                    cur_mtime = 0

                has_fs_event = change_event.is_set()
                has_mtime_change = (cur_mtime > 0 and abs(cur_mtime - last_mtime) > 0.001)

                if has_fs_event or has_mtime_change:
                    change_event.clear()
                    last_mtime = cur_mtime
                    # Дебаунс 1.5 секунды, чтобы The Sims 4 закончила пакетную запись файлов семьи
                    time.sleep(1.5)
                    change_event.clear()
                    try:
                        with _TRAY_CACHE_LOCK:
                            _TRAY_IS_UPDATING = True
                        with _TRAY_LOTS_CACHE_LOCK:
                            _TRAY_LOTS_IS_UPDATING = True
                        get_all_tray_households(tray_dir, mods_dir, force_refresh=True)
                        get_all_tray_lots(tray_dir, mods_dir, force_refresh=True)
                    except Exception:
                        pass
                    finally:
                        with _TRAY_CACHE_LOCK:
                            _TRAY_IS_UPDATING = False
                        with _TRAY_LOTS_CACHE_LOCK:
                            _TRAY_LOTS_IS_UPDATING = False
                    try:
                        last_mtime = os.path.getmtime(tray_dir)
                    except OSError:
                        pass

        _TRAY_WATCHER_THREAD = threading.Thread(target=_watcher_worker, daemon=True, name="TrayCacheWatcher")
        _TRAY_WATCHER_THREAD.start()


def pre_cache_household_thumbnails(household_summaries, max_count=350):
    """
    Фоновый прогрев кэша изображений семей (расшифровка hhi в .cache/thumb).
    Выполняется в отдельном потоке с пулом воркеров.
    """
    if not household_summaries:
        return
    def _worker():
        from concurrent.futures import ThreadPoolExecutor
        def _cache_item(item):
            try:
                thumb_url = item.get('thumbUrl') or ''
                if '__tray__/' in thumb_url:
                    fname = thumb_url.split('__tray__/')[1].split('&')[0]
                    norm_dir = _TRAY_CACHE_DIR
                    if norm_dir and fname:
                        fpath = os.path.join(norm_dir, fname)
                        if os.path.isfile(fpath):
                            get_cached_tray_image(fpath)
            except Exception:
                pass
        max_w = min(4, max(2, (os.cpu_count() or 2)))
        with ThreadPoolExecutor(max_workers=max_w) as ex:
            list(ex.map(_cache_item, household_summaries[:max_count]))
    t = threading.Thread(target=_worker, daemon=True, name="PreCacheHouseholdThumbs")
    t.start()


def get_all_tray_households(tray_dir, mods_dir=None, force_refresh=False):
    """
    Возвращает список всех семей The Sims 4 из папки Tray для сетки карточек modGrid.
    Использует in-memory кэш для моментального ответа (<1мс).
    Использует кэш SQLite (cache_db) для мгновенной повторной отдачи при холодном запуске.
    Использует быстрый os.scandir без лишних вызовов stat() для .hhi файлов.
    """
    global _TRAY_CACHE_DATA, _TRAY_CACHE_DIR, _TRAY_CACHE_VERSION, _TRAY_CACHE_MTIME
    if not tray_dir or not os.path.isdir(tray_dir):
        return []

    norm_dir = os.path.normcase(os.path.abspath(tray_dir))

    # 1. Быстрый ответ из оперативной памяти
    if not force_refresh:
        with _TRAY_CACHE_LOCK:
            if _TRAY_CACHE_DATA is not None and _TRAY_CACHE_DIR == norm_dir:
                return _TRAY_CACHE_DATA

    is_valid_meta, tray_meta, cur_dir_mtime, cur_dir_mtime_ns = _is_tray_dir_meta_valid(tray_dir)

    # 2. Если папка Tray не менялась с прошлого запуска — загружаем готовые семьи напрямую из SQLite без os.scandir!
    if not force_refresh and is_valid_meta and tray_meta and tray_meta.get('hh_count') is not None:
        expected_hh_count = int(tray_meta['hh_count'])
        if expected_hh_count == 0:
            with _TRAY_CACHE_LOCK:
                _TRAY_CACHE_DATA = []
                _TRAY_CACHE_DIR = norm_dir
                _TRAY_CACHE_MTIME = cur_dir_mtime
            return []
        cache_map = cache_db.get_tray_cache_map()
        hh_entries = [v[1] for k, v in cache_map.items() if not k.startswith('lot_')]
        if len(hh_entries) == expected_hh_count:
            fast_results = []
            all_ok = True
            for raw_json in hh_entries:
                try:
                    data = json.loads(raw_json)
                    if not data.get('creator') and data.get('author'):
                        data['creator'] = data['author']
                    if not data.get('author') and data.get('creator'):
                        data['author'] = data['creator']
                    t_url = data.get('thumbUrl') or ''
                    if t_url.startswith('/api/tray/image?') and 'v=5' not in t_url:
                        data['thumbUrl'] = f"{t_url}&v=5"
                    fast_results.append(data)
                except Exception:
                    all_ok = False
                    break
            if all_ok and len(fast_results) == expected_hh_count:
                fast_results.sort(key=lambda x: x.get('name', '').lower())
                with _TRAY_CACHE_LOCK:
                    _TRAY_CACHE_DATA = fast_results
                    _TRAY_CACHE_DIR = norm_dir
                    _TRAY_CACHE_MTIME = cur_dir_mtime
                pre_cache_household_thumbnails(fast_results, max_count=350)
                return fast_results

    households = {}
    try:
        with os.scandir(tray_dir) as entries:
            for entry in entries:
                if not entry.is_file():
                    continue
                low = entry.name.lower()
                if low.startswith('._') or '!' not in low:
                    continue
                parts = low.split('!')
                if len(parts) < 2:
                    continue
                type_part = parts[0]
                rest = parts[1]
                inst = rest.split('.')[0]
                ext = os.path.splitext(rest)[1]

                if type_part == '0x00000001' and ext == '.trayitem':
                    try:
                        st = entry.stat()
                        mtime, size = st.st_mtime, st.st_size
                    except OSError:
                        mtime, size = 0, 0
                    if inst not in households:
                        households[inst] = {'inst': inst, 'hhi': []}
                    households[inst]['trayitem'] = entry.name
                    households[inst]['trayitem_path'] = entry.path
                    households[inst]['mtime'] = mtime
                    households[inst]['size'] = size
                elif ext == '.householdbinary':
                    if inst not in households:
                        households[inst] = {'inst': inst, 'hhi': []}
                    households[inst]['householdbinary'] = entry.name
                    households[inst]['householdbinary_path'] = entry.path
                elif ext == '.hhi':
                    if inst not in households:
                        households[inst] = {'inst': inst, 'hhi': []}
                    # Сохраняем имя без дорогого stat() на 20000+ файлов; размер выясняется только для новых семей
                    households[inst]['hhi'].append(entry.name)
    except OSError:
        return []

    if not households:
        cache_db.save_tray_folder_meta(tray_dir, cur_dir_mtime, cur_dir_mtime_ns, hh_count=0)
        with _TRAY_CACHE_LOCK:
            _TRAY_CACHE_DATA = []
            _TRAY_CACHE_DIR = norm_dir
            _TRAY_CACHE_VERSION += 1
            _TRAY_CACHE_MTIME = cur_dir_mtime
        return []

    cache_map = cache_db.get_tray_cache_map()

    # Очистка удалённых семей из SQLite кэша (исключая записи домов lot_*)
    cached_insts = {k for k in cache_map.keys() if not k.startswith('lot_')}
    existing_insts = set(households.keys())
    deleted_insts = cached_insts - existing_insts
    if deleted_insts:
        try:
            cache_db.delete_tray_cache_items_batch(list(deleted_insts))
        except Exception:
            pass

    results = []
    to_parse = []
    to_cache = []

    for inst, info in households.items():
        trayitem_name = info.get('trayitem')
        if not trayitem_name:
            continue
        mtime = info.get('mtime', 0)
        f_size = info.get('size', 0)

        cached_entry = cache_map.get(inst)
        if cached_entry and abs(cached_entry[0] - mtime) < 1.0:
            try:
                data = json.loads(cached_entry[1])
                if 'isModded' not in data:
                    t_item = info.get('trayitem_path')
                    m_ti = parse_trayitem(t_item) if t_item else None
                    data['isModded'] = bool(m_ti.get('isModded', False)) if m_ti else False
                if not data.get('creator') and data.get('author'):
                    data['creator'] = data['author']
                if not data.get('author') and data.get('creator'):
                    data['author'] = data['creator']
                t_url = data.get('thumbUrl') or ''
                if t_url.startswith('/api/tray/image?') and 'v=5' not in t_url:
                    data['thumbUrl'] = f"{t_url}&v=5"
                results.append(data)
                continue
            except Exception:
                pass

        to_parse.append((inst, info))

    if to_parse:
        def _parse_single_hh(item_tuple):
            inst, info = item_tuple
            full_trayitem = info['trayitem_path']
            mtime = info.get('mtime', 0)
            f_size = info.get('size', 0)

            meta = parse_trayitem(full_trayitem)
            if not meta:
                meta = {
                    'householdId': 0,
                    'name': f"Household {inst}",
                    'description': '',
                    'creator': '',
                    'createdDate': '',
                    'funds': 0,
                    'packs': []
                }

            sims = []
            full_hb = info.get('householdbinary_path')
            if full_hb and os.path.exists(full_hb):
                sims = parse_householdbinary(full_hb)

            hhi_names = info.get('hhi', [])
            main_hhi = None
            if hhi_names:
                def _get_hhi_size(name):
                    try:
                        return os.path.getsize(os.path.join(tray_dir, name))
                    except OSError:
                        return 0
                main_hhi = max(hhi_names, key=_get_hhi_size)

            thumb_url = f"/api/tray/image?path=__tray__/{main_hhi}&v=5" if main_hhi else '/default_thumb.png'

            item_summary = {
                'name': meta['name'] or f"Household {inst}",
                'relPath': f"__tray__/{inst}",
                'fullPath': full_trayitem,
                'author': meta['creator'] or '',
                'creator': meta['creator'] or '',
                'mtime': mtime,
                'size': f_size,
                'isHousehold': True,
                'hasThumbnail': bool(main_hhi),
                'thumbUrl': thumb_url,
                'householdId': meta['householdId'],
                'householdIdHex': inst,
                'description': meta['description'],
                'createdDate': meta['createdDate'],
                'funds': meta['funds'],
                'fundsFormatted': f"§{meta['funds']:,}".replace(',', ' '),
                'simCount': len(sims),
                'simNames': [s['fullName'] for s in sims],
                'packsCount': len(meta['packs']),
                'isModded': bool(meta.get('isModded', False)),
            }
            return inst, mtime, f_size, item_summary

        if len(to_parse) > 1:
            from concurrent.futures import ThreadPoolExecutor
            max_w = min(8, max(2, (os.cpu_count() or 4)))
            with ThreadPoolExecutor(max_workers=max_w) as executor:
                for inst, mtime, f_size, item_summary in executor.map(_parse_single_hh, to_parse):
                    results.append(item_summary)
                    to_cache.append((inst, mtime, f_size, json.dumps(item_summary, ensure_ascii=False)))
        else:
            inst, mtime, f_size, item_summary = _parse_single_hh(to_parse[0])
            results.append(item_summary)
            to_cache.append((inst, mtime, f_size, json.dumps(item_summary, ensure_ascii=False)))

    if to_cache:
        try:
            cache_db.save_tray_cache_batch(to_cache)
        except Exception:
            pass

    results.sort(key=lambda x: x.get('name', '').lower())

    try:
        cache_db.save_tray_folder_meta(tray_dir, cur_dir_mtime, cur_dir_mtime_ns, hh_count=len(results))
    except Exception:
        pass

    # Сохраняем в оперативный кэш
    with _TRAY_CACHE_LOCK:
        _TRAY_CACHE_DATA = results
        _TRAY_CACHE_DIR = norm_dir
        _TRAY_CACHE_VERSION += 1
        _TRAY_CACHE_MTIME = cur_dir_mtime

    pre_cache_household_thumbnails(results, max_count=350)

    return results


_household_load_progress = {}
_hh_progress_lock = threading.Lock()

def update_household_load_progress(path_or_inst, percent, stage, detail=''):
    if not path_or_inst:
        return
    import time
    key = str(path_or_inst).strip().replace('\\', '/').lower().rstrip('/')
    with _hh_progress_lock:
        _household_load_progress[key] = {
            'percent': max(0, min(100, int(percent))),
            'stage': stage,
            'detail': detail,
            'updatedAt': time.time()
        }

def get_household_load_progress(path_or_inst):
    if not path_or_inst:
        return {'percent': 0, 'stage': '', 'detail': ''}
    key = str(path_or_inst).strip().replace('\\', '/').lower().rstrip('/')
    key_basename = os.path.basename(key)
    with _hh_progress_lock:
        if key in _household_load_progress:
            return dict(_household_load_progress[key])
        if key_basename in _household_load_progress:
            return dict(_household_load_progress[key_basename])
        for k, v in _household_load_progress.items():
            if key == k or key in k or k in key or key_basename in k or k in key_basename:
                return dict(v)
        return {'percent': 0, 'stage': '', 'detail': ''}

_lot_load_progress = {}
_lot_progress_lock = threading.Lock()

def update_lot_load_progress(path_or_inst, percent, stage, detail=''):
    if not path_or_inst:
        return
    import time
    key = str(path_or_inst).strip().replace('\\', '/').lower().rstrip('/')
    with _lot_progress_lock:
        _lot_load_progress[key] = {
            'percent': max(0, min(100, int(percent))),
            'stage': stage,
            'detail': detail,
            'updatedAt': time.time()
        }

def get_lot_load_progress(path_or_inst):
    if not path_or_inst:
        return {'percent': 0, 'stage': '', 'detail': ''}
    key = str(path_or_inst).strip().replace('\\', '/').lower().rstrip('/')
    key_basename = os.path.basename(key)
    with _lot_progress_lock:
        if key in _lot_load_progress:
            return dict(_lot_load_progress[key])
        if key_basename in _lot_load_progress:
            return dict(_lot_load_progress[key_basename])
        for k, v in _lot_load_progress.items():
            if key == k or key in k or k in key or key_basename in k or k in key_basename:
                return dict(v)
        return {'percent': 0, 'stage': '', 'detail': ''}


def _is_household_cache_valid(cached_data, mods_dir):
    """Проверяет, что все найденные моды из household_full_cache все еще существуют и не изменили размер."""
    if not isinstance(cached_data, dict):
        return False
    if not mods_dir or not os.path.isdir(mods_dir):
        return True
    seen = {}
    for sim in (cached_data.get('sims') or ()):
        if not isinstance(sim, dict):
            continue
        mod_lists = [sim.get('appliedMods') or ()]
        for form in (sim.get('occultForms') or ()):
            if isinstance(form, dict) and form.get('appliedMods'):
                mod_lists.append(form.get('appliedMods'))
        for mlist in mod_lists:
            for m in mlist:
                if not isinstance(m, dict):
                    continue
                if (m.get('isPreset') or m.get('isSlider')) and m.get('slotCode') not in (None, 998, 999):
                    return False
                if m.get('status') != 'found':
                    continue
                rel = m.get('relPath')
                if not rel or str(rel).startswith('__game__/'):
                    continue
                f_size = m.get('fileSize')
                prev_sz = seen.get(rel)
                if prev_sz is None:
                    seen[rel] = f_size
    for rel, expected_size in seen.items():
        full_p = os.path.join(mods_dir, rel)
        if not os.path.isfile(full_p):
            return False
        if isinstance(expected_size, int) and expected_size > 0:
            try:
                if os.path.getsize(full_p) != expected_size:
                    return False
            except OSError:
                return False
    return True


def get_household_full_data(household_dir, mods_dir=None, instance_hex=None, skip_cc=False, force_refresh=False):
    """
    Полный сбор всех данных семьи для отдачи в модальное окно.
    Использует персистентный SQLite кэш (household_full_cache) для мгновенного открытия.
    При skip_cc=True пропускает тяжёлое сопоставление CC-модов (Этап 1 быстрой загрузки).
    При force_refresh=True сбрасывает кэши и заново пересчитывает все моды семьи.
    """
    if force_refresh:
        with _DIR_NAMES_LOCK:
            _DIR_NAMES_CACHE.clear()
        try:
            from ts4 import ww_anatomy
            ww_anatomy.clear_cache()
        except Exception:
            pass
        try:
            from ts4 import skintones
            skintones.invalidate_mod_caches()
        except Exception:
            pass
        try:
            from ts4 import modinfo
            modinfo.clear_runtime_caches()
        except Exception:
            pass
    if mods_dir:
        try:
            from ts4 import skintones
            skintones.configure_paths(mods_dir=mods_dir)
        except Exception:
            pass
    files_info = find_household_in_dir(household_dir, instance_hex=instance_hex)
    if not files_info:
        return None

    trayitem_path = files_info.get('trayitem')
    tray_mtime = 0
    if trayitem_path and os.path.isfile(trayitem_path):
        try:
            tray_mtime = os.path.getmtime(trayitem_path)
        except OSError:
            tray_mtime = 0

    effective_inst = instance_hex or files_info.get('instanceHex') or ''

    # Progress tracking keys
    progress_keys = set()
    if instance_hex:
        progress_keys.add(instance_hex.lower())
        progress_keys.add(f"__tray__/{instance_hex.lower()}")
    if effective_inst:
        progress_keys.add(effective_inst.lower())
        progress_keys.add(f"__tray__/{effective_inst.lower()}")
    if household_dir:
        norm_dir = household_dir.lower().replace('\\', '/').rstrip('/')
        progress_keys.add(norm_dir)
        progress_keys.add(os.path.basename(norm_dir))

    def _report_progress(pct, stage, detail=''):
        for pk in progress_keys:
            update_household_load_progress(pk, pct, stage, detail)

    _report_progress(5, 'reading_files', 'Чтение файлов семьи...')

    # 1. Проверяем кэш полных данных семьи
    from ts4 import cache_db
    if force_refresh:
        if effective_inst:
            try:
                cache_db.delete_household_full_cache(effective_inst)
            except Exception:
                pass
    elif effective_inst and tray_mtime > 0:
        cached_data = cache_db.get_household_full_cache(effective_inst, tray_mtime, current_mods_dir=mods_dir)
        if cached_data and not _is_household_cache_valid(cached_data, mods_dir):
            cache_db.delete_household_full_cache(effective_inst)
            cached_data = None
        if cached_data:
            def _bump_v4(u):
                return f"{u}&v=5" if isinstance(u, str) and u.startswith('/api/tray/image?') and 'v=5' not in u else u
            if cached_data.get('mainImageUrl'):
                cached_data['mainImageUrl'] = _bump_v4(cached_data['mainImageUrl'])
            if isinstance(cached_data.get('allImageUrls'), list):
                cached_data['allImageUrls'] = [_bump_v4(u) for u in cached_data['allImageUrls']]
            for s in cached_data.get('sims', []):
                if isinstance(s, dict) and s.get('sgiUrl'):
                    s['sgiUrl'] = _bump_v4(s['sgiUrl'])
            _report_progress(100, 'done', 'Загрузка завершена')
            cached_data['ccLoading'] = False
            return cached_data

    _report_progress(15, 'parsing_manifest', 'Разбор манифеста семьи...')

    meta = parse_trayitem(trayitem_path) if trayitem_path else None
    if not meta:
        meta = {
            'householdId': 0,
            'name': os.path.basename(household_dir) if not instance_hex else f"Household {instance_hex}",
            'description': '',
            'creator': '',
            'createdDate': '',
            'createdTimestamp': 0,
            'funds': 0,
            'packs': []
        }

    sims = []
    if files_info['householdbinary']:
        _report_progress(25, 'parsing_binary', 'Чтение персонажей семьи...')
        sims = parse_householdbinary(files_info['householdbinary'])

    total_sims = len(sims)
    _report_progress(35, 'analyzing_sims', f'Персонажей в семье: {total_sims}. Анализ нарядов...')

    is_tray_inst = bool(instance_hex) or (household_dir and os.path.basename(household_dir).lower() == 'tray' and files_info.get('instanceHex'))
    if is_tray_inst:
        rel_folder = f"__tray__/{effective_inst}" if effective_inst else "__tray__"
        img_prefix = "/api/tray/image?path=__tray__/"
    else:
        try:
            rel_folder = os.path.relpath(household_dir, mods_dir).replace('\\', '/') if mods_dir else os.path.basename(household_dir)
        except (ValueError, Exception):
            rel_folder = os.path.basename(household_dir)
        img_prefix = f"/api/tray/image?path={rel_folder}/"

    processed_sims_count = [0]
    processed_sims_lock = threading.Lock()

    def _process_single_sim(sim):
        sim_hex = sim['simIdHex'].lower().replace('0x', '')
        matched_sgi = None
        for sgi_path in files_info['sgi']:
            if sim_hex in sgi_path.lower():
                matched_sgi = sgi_path
                break
        if not matched_sgi and files_info['sgi'] and not is_tray_inst:
            try:
                sim_idx = sims.index(sim)
                if sim_idx < len(files_info['sgi']):
                    matched_sgi = files_info['sgi'][sim_idx]
            except Exception:
                pass

        sim['sgiPath'] = matched_sgi
        sim['sgiUrl'] = f"{img_prefix}{os.path.basename(matched_sgi)}&v=5" if matched_sgi else '/default_thumb.png'

        if skip_cc:
            sim['appliedMods'] = []
            sim['ccCount'] = 0
            sim['missingCcCount'] = 0
            sim['gameItemsCount'] = 0
            sim['missingDlcCount'] = 0
            sim['totalItemsCount'] = 0
            if sim.get('occultForms'):
                for form in sim['occultForms']:
                    form['appliedMods'] = []
                    form['ccCount'] = 0
                    form['missingCcCount'] = 0
                    form['gameItemsCount'] = 0
                    form['missingDlcCount'] = 0
                    form['totalItemsCount'] = 0
            return sim

        sim['appliedMods'] = match_sim_cc(sim['casParts'], mods_dir, sim.get('outfits', []), sim_modifiers=sim.get('modifiers', []), sim_gender=sim.get('gender'), sim_traits=sim.get('traits', []), sim_age=sim.get('age'), sim_species=sim.get('species'), sim_occult=sim.get('occult'))
        sim['ccCount'] = sum(1 for m in sim['appliedMods'] if m['isCustomContent'] and m['status'] == 'found')
        sim['missingCcCount'] = sum(1 for m in sim['appliedMods'] if m['status'] == 'missing')
        sim['gameItemsCount'] = sum(1 for m in sim['appliedMods'] if m['status'] in ('game_base', 'game_dlc'))
        sim['missingDlcCount'] = sum(1 for m in sim['appliedMods'] if m['status'] == 'missing_dlc')
        sim['totalItemsCount'] = len(sim['appliedMods'])

        # Сопоставление CC для всех вторичных/оккультных форм сима
        if sim.get('occultForms'):
            for form in sim['occultForms']:
                form['appliedMods'] = match_sim_cc(
                    form.get('casParts', []),
                    mods_dir,
                    sim_outfits=form.get('outfits', []),
                    sim_modifiers=form.get('modifiers', []),
                    sim_gender=sim.get('gender'),
                    sim_traits=form.get('traits', []) or sim.get('traits', []),
                    sim_age=form.get('age') or sim.get('age'),
                    sim_species=form.get('species') or sim.get('species'),
                    sim_occult=sim.get('occult')
                )
                form['ccCount'] = sum(1 for m in form['appliedMods'] if m['isCustomContent'] and m['status'] == 'found')
                form['missingCcCount'] = sum(1 for m in form['appliedMods'] if m['status'] == 'missing')
                form['gameItemsCount'] = sum(1 for m in form['appliedMods'] if m['status'] in ('game_base', 'game_dlc'))
                form['missingDlcCount'] = sum(1 for m in form['appliedMods'] if m['status'] == 'missing_dlc')
                form['totalItemsCount'] = len(form['appliedMods'])

        with processed_sims_lock:
            processed_sims_count[0] += 1
            cur_done = processed_sims_count[0]
        cur_pct = 70 + int((cur_done / max(1, total_sims)) * 22)
        sim_name = sim.get('name') or sim.get('simIdHex') or f"Сим #{cur_done}"
        _report_progress(cur_pct, 'matching_cc', f"Обработка: {sim_name} ({cur_done}/{total_sims}) — сопоставление CC...")
        return sim

    if not skip_cc and mods_dir and os.path.isdir(mods_dir) and sims:
        has_custom_ids = any(
            any(cp.get('instance', 0) >= 0x100000000 for cp in (s.get('casParts') or ()))
            or bool(s.get('modifiers'))
            or bool(s.get('traits'))
            or any(
                any(cp.get('instance', 0) >= 0x100000000 for cp in (f.get('casParts') or ()))
                or bool(f.get('modifiers'))
                or bool(f.get('traits'))
                for f in (s.get('occultForms') or ())
            )
            for s in sims
        )
        if force_refresh or has_custom_ids:
            index_changed = ensure_tray_mods_index(mods_dir, progress_callback=_report_progress, pct_start=35, pct_end=70)
            if force_refresh and index_changed:
                try:
                    from ts4 import gameindex
                    gameindex.build_async(mods_dir, 'mods')
                except Exception:
                    pass

    if len(sims) > 1:
        from concurrent.futures import ThreadPoolExecutor
        max_sim_workers = min(4, len(sims))
        with ThreadPoolExecutor(max_workers=max_sim_workers) as executor:
            sims = list(executor.map(_process_single_sim, sims))
    elif len(sims) == 1:
        sims = [_process_single_sim(sims[0])]

    if skip_cc:
        _report_progress(25, 'analyzing_sims', 'Предварительный просмотр загружен, сопоставление CC...')
    else:
        _report_progress(95, 'finishing', 'Подготовка портретов и нарядов...')

    main_hhi = files_info['hhi'][0] if files_info['hhi'] else None
    main_hhi_url = f"{img_prefix}{os.path.basename(main_hhi)}&v=5" if main_hhi else '/default_thumb.png'

    full_result = {
        'isHousehold': True,
        'relPath': rel_folder,
        'folderName': os.path.basename(household_dir) if not is_tray_inst else (meta['name'] or f"Household {instance_hex}"),
        'householdId': meta['householdId'],
        'householdIdHex': files_info['instanceHex'],
        'name': meta['name'] or os.path.basename(household_dir),
        'description': meta['description'],
        'creator': meta['creator'],
        'createdDate': meta['createdDate'],
        'createdTimestamp': meta['createdTimestamp'],
        'funds': meta['funds'],
        'fundsFormatted': f"§{meta['funds']:,}".replace(',', ' '),
        'simCount': len(sims),
        'packs': meta['packs'],
        'isModded': bool(meta.get('isModded', False)),
        'mainImageUrl': main_hhi_url,
        'allImageUrls': [f"{img_prefix}{os.path.basename(img)}&v=5" for img in files_info['hhi']],
        'sims': sims,
        'ccLoading': bool(skip_cc),
    }

    # Сохраняем в персистентный кэш только полные данные (с CC)
    if not skip_cc and effective_inst and tray_mtime > 0:
        try:
            cache_db.save_household_full_cache(effective_inst, tray_mtime, full_result, current_mods_dir=mods_dir)
        except Exception:
            pass

    if not skip_cc:
        _report_progress(100, 'done', 'Загрузка завершена')
    return full_result


def get_household_exact_files(target_dir, instance_hex=None):
    """
    Возвращает точный список путей ко всем файлам семьи (.trayitem, .householdbinary, .hhi, .sgi).
    Фильтрует портреты .sgi строго по simIdHex персонажей этой семьи, чтобы в общей папке Tray
    не захватывались чужие портреты.
    """
    if not target_dir or not os.path.isdir(target_dir):
        return []

    inst_clean = instance_hex.lower().replace('0x', '') if instance_hex else None
    try:
        files = os.listdir(target_dir)
    except OSError:
        return []

    is_flat_tray = os.path.basename(target_dir).lower() == 'tray' or any(
        f.lower().endswith('.trayitem') and (inst_clean is None or inst_clean not in f.lower())
        for f in files if f.lower().endswith('.trayitem')
    )

    if not is_flat_tray and not inst_clean:
        return [os.path.join(target_dir, f) for f in files if not f.startswith('._') and os.path.isfile(os.path.join(target_dir, f))]

    matched_files = []
    hb_file = None

    for f in files:
        if f.startswith('._'):
            continue
        low = f.lower()
        if inst_clean and inst_clean in low:
            if low.endswith(('.trayitem', '.householdbinary', '.hhi')):
                full = os.path.join(target_dir, f)
                matched_files.append(full)
                if low.endswith('.householdbinary'):
                    hb_file = full

    if hb_file and os.path.exists(hb_file):
        sims = parse_householdbinary(hb_file)
        for sim in sims:
            sim_hex = sim.get('simIdHex', '').lower().replace('0x', '')
            if not sim_hex:
                continue
            for f in files:
                if f.startswith('._'):
                    continue
                low = f.lower()
                if low.endswith('.sgi') and sim_hex in low:
                    full = os.path.join(target_dir, f)
                    if full not in matched_files:
                        matched_files.append(full)

    return sorted(matched_files)


def find_household_companion_files(unique_mods, mods_dir, has_custom_traits=False):
    """
    Находит все сопутствующие файлы для уже найденных модов семьи:
    - Скриптовые моды (.ts4script), лежащие в той же папке или родительской папке мода
    - Файлы конфигураций (.ini, .cfg)
    - Файлы локализации/переводов (!*.package, *_RU.package и т.д.)
    - Файлы мешей (*_Mesh.package, либо через внешние GEOM-зависимости CASP)
    - XML Injector (при наличии кастомных трейтов)
    """
    if not mods_dir or not os.path.isdir(mods_dir):
        return []

    companion_mods = {}
    known_rel_paths = set(unique_mods.keys())

    # 1. Поиск XML Injector при наличии кастомных черт характера (DATA)
    if has_custom_traits:
        for root, dirs, files in os.walk(mods_dir):
            if 'tray' in os.path.split(root)[1].lower():
                continue
            for f in files:
                f_low = f.lower()
                if ('xmlinjector' in f_low or 'xml_injector' in f_low) and f_low.endswith(('.ts4script', '.package')):
                    full_p = os.path.join(root, f)
                    rel_p = os.path.relpath(full_p, mods_dir).replace('\\', '/')
                    if rel_p not in known_rel_paths and rel_p not in companion_mods:
                        sz = os.path.getsize(full_p)
                        sz_fmt = f"{(sz / (1024 * 1024)):.2f} MB" if sz >= 1024 * 1024 else f"{max(1, sz // 1024)} KB"
                        is_sc = f_low.endswith('.ts4script')
                        companion_mods[rel_p] = {
                            'name': f,
                            'subModName': 'XML Injector (Dependency)',
                            'isMerged': False,
                            'relPath': rel_p,
                            'fullPath': full_p,
                            'sizeBytes': sz,
                            'sizeFormatted': sz_fmt,
                            'isScript': is_sc,
                            'isDependency': True,
                            'fileType': 'script' if is_sc else 'package',
                        }
            if len(companion_mods) > 0:
                break

    # 2. Инспектирование папок каждого найденного мода и внешних DBPF-зависимостей
    import time
    import struct
    from ts4 import gameindex, enums
    from ts4.dbpf import open_package, ResourceKey
    from ts4 import casp

    idx_mods = None
    try:
        idx_mods = gameindex.get('mods') or gameindex.reload('mods')
    except Exception:
        pass

    inspected_dirs = set()
    inspected_pkgs = set()

    # Очередь для BFS-обхода транзитивных зависимостей (меши, текстуры, сопутствующие пакеты)
    pkg_queue = []
    for rel_p, m in list(unique_mods.items()):
        fp = m.get('fullPath')
        if fp and os.path.isfile(fp) and fp.lower().endswith(('.package', '.packageoff')):
            pkg_queue.append((rel_p, fp, m.get('name', os.path.basename(rel_p))))

    while pkg_queue:
        curr_rel, curr_full, parent_name = pkg_queue.pop(0)
        curr_rel_norm = curr_rel.replace('\\', '/')
        if curr_rel_norm in inspected_pkgs:
            continue
        inspected_pkgs.add(curr_rel_norm)

        if not idx_mods or not os.path.isfile(curr_full):
            continue

        try:
            pkg_obj = open_package(curr_full)
            casp_entries = pkg_obj.by_type(enums.T_CASP)

            # Проверяем все CASP в пакете (до 100)
            for centry in casp_entries[:100]:
                cdata = pkg_obj.read(centry)
                c_obj = casp.parse(cdata)
                if not c_obj or not hasattr(c_obj, 'tgis'):
                    continue

                for tgi in c_obj.tgis:
                    if not tgi or (tgi.type == 0 and tgi.instance == 0):
                        continue

                    # Проверяем, есть ли ресурс внутри самого файла
                    if pkg_obj.get_entry(tgi) is not None:
                        continue

                    # Ресурс внешний! Определяем тип зависимости
                    is_mesh = (tgi.type == enums.T_GEOM)
                    is_texture = (tgi.type in enums.TEXTURE_TYPES)
                    is_slider = (tgi.type in (enums.T_DEFORMER_MAP, enums.T_BONE_DELTA, enums.T_SCULPT))
                    is_dep = (tgi.type == enums.T_CASP)

                    if not (is_mesh or is_texture or is_slider or is_dep):
                        continue

                    dep_pkg = idx_mods.source_package(tgi)
                    if not dep_pkg:
                        continue

                    dep_rel = dep_pkg.replace('\\', '/')
                    if dep_rel == curr_rel_norm or dep_rel in known_rel_paths or dep_rel in companion_mods:
                        continue

                    dep_full = os.path.join(mods_dir, dep_rel)
                    if not os.path.isfile(dep_full):
                        continue

                    sz = os.path.getsize(dep_full)
                    sz_fmt = f"{(sz / (1024 * 1024)):.2f} MB" if sz >= 1024 * 1024 else f"{max(1, sz // 1024)} KB"

                    sub_title = f"Mesh for {parent_name}" if is_mesh else (
                        f"Texture for {parent_name}" if is_texture else (
                            f"Slider for {parent_name}" if is_slider else f"Dependency for {parent_name}"
                        )
                    )

                    companion_mods[dep_rel] = {
                        'name': os.path.basename(dep_rel),
                        'subModName': sub_title,
                        'isMerged': False,
                        'relPath': dep_rel,
                        'fullPath': dep_full,
                        'sizeBytes': sz,
                        'sizeFormatted': sz_fmt,
                        'isMesh': is_mesh,
                        'isTexture': is_texture,
                        'isSlider': is_slider,
                        'isDependency': is_dep,
                        'fileType': 'package',
                    }
                    pkg_queue.append((dep_rel, dep_full, os.path.basename(dep_rel)))

            # Проверяем внешние ссылки в заголовках GEOM (RCOL) на текстуры
            geom_entries = pkg_obj.by_type(enums.T_GEOM)
            for gentry in geom_entries[:30]:
                gdata = pkg_obj.read(gentry)
                if not gdata or len(gdata) < 20:
                    continue
                ext_count = struct.unpack_from('<I', gdata, 12)[0]
                if 0 < ext_count <= 256 and 20 + ext_count * 16 <= len(gdata):
                    pos = 20
                    for _ in range(ext_count):
                        inst = struct.unpack_from('<Q', gdata, pos)[0]
                        rtype, grp = struct.unpack_from('<II', gdata, pos + 8)
                        pos += 16
                        gtgi = ResourceKey(rtype, grp, inst)
                        if gtgi.type in enums.TEXTURE_TYPES:
                            if pkg_obj.get_entry(gtgi) is not None:
                                continue
                            tex_pkg = idx_mods.source_package(gtgi)
                            if not tex_pkg:
                                continue
                            tex_rel = tex_pkg.replace('\\', '/')
                            if tex_rel == curr_rel_norm or tex_rel in known_rel_paths or tex_rel in companion_mods:
                                continue
                            tex_full = os.path.join(mods_dir, tex_rel)
                            if not os.path.isfile(tex_full):
                                continue
                            sz = os.path.getsize(tex_full)
                            sz_fmt = f"{(sz / (1024 * 1024)):.2f} MB" if sz >= 1024 * 1024 else f"{max(1, sz // 1024)} KB"
                            companion_mods[tex_rel] = {
                                'name': os.path.basename(tex_rel),
                                'subModName': f"Texture for {parent_name}",
                                'isMerged': False,
                                'relPath': tex_rel,
                                'fullPath': tex_full,
                                'sizeBytes': sz,
                                'sizeFormatted': sz_fmt,
                                'isTexture': True,
                                'fileType': 'package',
                            }
                            pkg_queue.append((tex_rel, tex_full, os.path.basename(tex_rel)))
        except Exception:
            pass

    # 3. Поиск сопутствующих скриптов, конфигов, переводов и текстур в директориях модов
    for rel_p, m in list(unique_mods.items()):
        full_p = m.get('fullPath')
        if not full_p or not os.path.isfile(full_p):
            continue

        pkg_dir = os.path.dirname(full_p)
        pkg_base = os.path.splitext(os.path.basename(full_p))[0]
        pkg_stem = pkg_base.lower()

        dirs_to_check = [pkg_dir]
        parent_dir = os.path.dirname(pkg_dir)
        if parent_dir and os.path.isdir(parent_dir):
            try:
                rel_parent = os.path.relpath(parent_dir, mods_dir)
                if rel_parent != '.' and not rel_parent.startswith('..'):
                    dirs_to_check.append(parent_dir)
            except Exception:
                pass

        for cur_d in dirs_to_check:
            if cur_d in inspected_dirs:
                continue
            inspected_dirs.add(cur_d)

            try:
                dir_files = os.listdir(cur_d)
            except OSError:
                continue

            rel_cur_d = os.path.relpath(cur_d, mods_dir).replace('\\', '/')
            is_root_mods = (rel_cur_d == '.' or rel_cur_d == '')
            has_script = any(f.lower().endswith('.ts4script') for f in dir_files)
            is_dedicated = (not is_root_mods) and (len(dir_files) <= 35 or has_script)

            for f in dir_files:
                if f.startswith('._'):
                    continue
                f_full = os.path.join(cur_d, f)
                if not os.path.isfile(f_full):
                    continue
                f_rel = os.path.relpath(f_full, mods_dir).replace('\\', '/')
                if f_rel in known_rel_paths or f_rel in companion_mods:
                    continue

                f_low = f.lower()
                f_stem, f_ext = os.path.splitext(f_low)

                # Проверка скриптовых модов .ts4script
                if f_ext == '.ts4script':
                    should_include = False
                    if is_dedicated:
                        should_include = True
                    else:
                        if (f_stem in pkg_stem or pkg_stem in f_stem or
                            f_stem.split('_')[0] == pkg_stem.split('_')[0] or
                            f_stem.split(' ')[0] == pkg_stem.split(' ')[0]):
                            should_include = True

                    if should_include:
                        sz = os.path.getsize(f_full)
                        sz_fmt = f"{(sz / (1024 * 1024)):.2f} MB" if sz >= 1024 * 1024 else f"{max(1, sz // 1024)} KB"
                        companion_mods[f_rel] = {
                            'name': f,
                            'subModName': 'Script Mod',
                            'isMerged': False,
                            'relPath': f_rel,
                            'fullPath': f_full,
                            'sizeBytes': sz,
                            'sizeFormatted': sz_fmt,
                            'isScript': True,
                            'fileType': 'script',
                        }
                    continue

                # Проверка конфигурационных файлов (.ini, .cfg)
                if f_ext in ('.ini', '.cfg'):
                    should_include = False
                    if is_dedicated:
                        should_include = True
                    elif f_stem in pkg_stem or pkg_stem in f_stem:
                        should_include = True

                    if should_include:
                        sz = os.path.getsize(f_full)
                        sz_fmt = f"{(sz / (1024 * 1024)):.2f} MB" if sz >= 1024 * 1024 else f"{max(1, sz // 1024)} KB"
                        companion_mods[f_rel] = {
                            'name': f,
                            'subModName': 'Config',
                            'isMerged': False,
                            'relPath': f_rel,
                            'fullPath': f_full,
                            'sizeBytes': sz,
                            'sizeFormatted': sz_fmt,
                            'isConfig': True,
                            'fileType': 'config',
                        }
                    continue

                # Проверка сопутствующих .package (переводы, меши, текстуры, аддоны в выделенной папке)
                if f_ext in ('.package', '.packageoff'):
                    should_include = False
                    is_mesh = False
                    is_texture = False
                    sub_desc = None

                    if f.startswith('!') and (is_dedicated or f_stem[1:] in pkg_stem or pkg_stem in f_stem):
                        should_include = True
                        sub_desc = 'Translation'
                    elif any(w in f_stem for w in ('_ru', '_rus', '_russian', '_translat')):
                        if is_dedicated or (f_stem.split('_')[0] == pkg_stem.split('_')[0]):
                            should_include = True
                            sub_desc = 'Translation'
                    elif 'mesh' in f_stem:
                        clean_pkg = pkg_stem.replace('_recolor', '').replace('_swatch', '').replace('_color', '')
                        clean_f = f_stem.replace('_mesh', '').replace('mesh_', '')
                        if is_dedicated or clean_pkg in clean_f or clean_f in clean_pkg:
                            should_include = True
                            is_mesh = True
                            sub_desc = 'Mesh'
                    elif any(w in f_stem for w in ('texture', 'textures')):
                        clean_pkg = pkg_stem.replace('_mesh', '').replace('_recolor', '')
                        clean_f = f_stem.replace('_texture', '').replace('_textures', '').replace('texture_', '').replace('textures_', '')
                        if is_dedicated or clean_pkg in clean_f or clean_f in clean_pkg:
                            should_include = True
                            is_texture = True
                            sub_desc = 'Texture'
                    elif is_dedicated and any(w in f_stem for w in ('swatch', 'recolor', 'core', 'require', 'base', 'script', 'module', 'addon', 'part')):
                        should_include = True
                        sub_desc = 'Texture' if ('swatch' in f_stem or 'recolor' in f_stem) else 'Companion'
                        if sub_desc == 'Texture':
                            is_texture = True

                    if should_include:
                        sz = os.path.getsize(f_full)
                        sz_fmt = f"{(sz / (1024 * 1024)):.2f} MB" if sz >= 1024 * 1024 else f"{max(1, sz // 1024)} KB"
                        companion_mods[f_rel] = {
                            'name': f,
                            'subModName': sub_desc or 'Companion',
                            'isMerged': False,
                            'relPath': f_rel,
                            'fullPath': f_full,
                            'sizeBytes': sz,
                            'sizeFormatted': sz_fmt,
                            'isMesh': is_mesh,
                            'isTexture': is_texture,
                            'fileType': 'package',
                        }

    return list(companion_mods.values())


def get_household_cc_mods(household_dir, mods_dir=None, instance_hex=None):
    """
    Возвращает список всех CC модов (.package, .ts4script, конфигурации и т.д.),
    связанных с семьей (включая оккультные формы, слайдеры, пресеты, черты характера,
    кастомные тона кожи и сопутствующие скриптовые модули).
    """
    if not mods_dir or not os.path.isdir(mods_dir):
        return []

    data = get_household_full_data(household_dir, mods_dir=mods_dir, instance_hex=instance_hex)
    if not data:
        return []

    from ts4.skintones_data import EA_SKINTONES
    from ts4 import gameindex, enums
    from ts4.dbpf import ResourceKey

    idx_mods = None
    try:
        idx_mods = gameindex.get('mods') or gameindex.reload('mods')
    except Exception:
        pass

    unique_mods = {}
    has_custom_traits = False

    def _register_mod(m):
        nonlocal has_custom_traits
        if m.get('isDataMod') or m.get('slotCode') == 997:
            has_custom_traits = True
        if m.get('isCustomContent') and m.get('status') == 'found' and m.get('relPath'):
            rp = m['relPath'].replace('\\', '/')
            sub_n = m.get('subModName')
            inst_val = m.get('instanceHex') or m.get('instance')
            is_merged = bool(m.get('isMerged'))

            if rp in unique_mods:
                if is_merged:
                    unique_mods[rp]['isMerged'] = True
                if sub_n:
                    unique_mods[rp]['usedSubMods'].add(sub_n)
                if inst_val:
                    unique_mods[rp]['usedInstances'].add(inst_val)
                return

            full_p = os.path.join(mods_dir, m['relPath'])
            if not os.path.isfile(full_p):
                return
            sz = m.get('sizeBytes') or os.path.getsize(full_p)
            sz_fmt = m.get('sizeFormatted') or (f"{(sz / (1024 * 1024)):.2f} MB" if sz >= 1024*1024 else f"{max(1, sz // 1024)} KB")
            unique_mods[rp] = {
                'name': m.get('modName') or os.path.basename(rp),
                'subModName': sub_n,
                'usedSubMods': {sub_n} if sub_n else set(),
                'usedInstances': {inst_val} if inst_val else set(),
                'isMerged': is_merged,
                'relPath': rp,
                'fullPath': full_p,
                'sizeBytes': sz,
                'sizeFormatted': sz_fmt,
                'isPreset': bool(m.get('isPreset')),
                'isSlider': bool(m.get('isSlider')),
                'isDataMod': bool(m.get('isDataMod')),
                'isScript': False,
                'isMesh': False,
                'isTexture': False,
                'fileType': 'package',
            }

    for sim in data.get('sims', []):
        for m in sim.get('appliedMods', []):
            _register_mod(m)
        for form in sim.get('occultForms', []):
            for m in form.get('appliedMods', []):
                _register_mod(m)

        # Проверка кастомных тонов кожи (TONE 0x0354796A)
        tones_to_check = [sim.get('skinTone', 0)]
        for form in sim.get('occultForms', []):
            tones_to_check.append(form.get('skinTone', 0))
        for st in tones_to_check:
            if st and st not in EA_SKINTONES and idx_mods:
                try:
                    row = idx_mods.find(ResourceKey(enums.T_TONE, 0, st))
                    if row is not None:
                        pkg_rel = idx_mods.packages[int(row['pkg'])].replace('\\', '/')
                        if pkg_rel not in unique_mods:
                            full_p = os.path.join(mods_dir, pkg_rel)
                            if os.path.isfile(full_p):
                                sz = os.path.getsize(full_p)
                                sz_fmt = f"{(sz / (1024 * 1024)):.2f} MB" if sz >= 1024*1024 else f"{max(1, sz // 1024)} KB"
                                unique_mods[pkg_rel] = {
                                    'name': os.path.basename(pkg_rel),
                                    'subModName': 'Skin Tone',
                                    'usedSubMods': set(),
                                    'usedInstances': set(),
                                    'isMerged': False,
                                    'relPath': pkg_rel,
                                    'fullPath': full_p,
                                    'sizeBytes': sz,
                                    'sizeFormatted': sz_fmt,
                                    'isSkinTone': True,
                                    'fileType': 'package',
                                }
                except Exception:
                    pass

    # Находим все сопутствующие файлы (скрипты, конфиги, переводы, меши, текстуры, XML Injector)
    companion_list = find_household_companion_files(unique_mods, mods_dir, has_custom_traits=has_custom_traits)
    for c in companion_list:
        if c['relPath'] not in unique_mods:
            c['usedSubMods'] = set()
            c['usedInstances'] = set()
            unique_mods[c['relPath']] = c

    # Преобразуем множества в списки для JSON
    for item in unique_mods.values():
        item['usedSubMods'] = sorted(list(item.get('usedSubMods') or []))
        item['usedInstances'] = sorted(list(str(x) for x in (item.get('usedInstances') or [])))

    return sorted(list(unique_mods.values()), key=lambda x: (x.get('fileType') != 'package', x['name'].lower()))


def export_household_zip(household_dir, mods_dir, instance_hex, out_zip_path, include_mods=False, selected_mod_paths=None, progress_callback=None, extract_merged_mods=False):
    """
    Экспортирует семью в ZIP-архив.
    Если include_mods=True, файлы Tray помещаются в папку Tray/, а выбранные моды — в Mods/ с сохранением всей структуры подпапок.
    Иначе файлы Tray помещаются в корень архива.
    Если extract_merged_mods=True, то из merge-паков извлекаются только используемые семьей под-моды, а не весь огромный пак.
    Поддерживает progress_callback с передачей статистики прогресса и расчёта времени.
    """
    import zipfile
    import time
    if not instance_hex:
        f_info = find_household_in_dir(household_dir)
        if f_info:
            instance_hex = f_info.get('instanceHex')

    tray_files = get_household_exact_files(household_dir, instance_hex=instance_hex)
    if not tray_files:
        return {'success': False, 'error': 'Файлы семьи не найдены'}

    os.makedirs(os.path.dirname(os.path.abspath(out_zip_path)), exist_ok=True)

    mods_to_pack = []
    if include_mods and mods_dir:
        all_mods = get_household_cc_mods(household_dir, mods_dir=mods_dir, instance_hex=instance_hex)
        if selected_mod_paths is not None:
            sel_set = set(p.replace('\\', '/') for p in selected_mod_paths)
            mods_to_pack = [m for m in all_mods if m['relPath'] in sel_set or m['fullPath'] in sel_set]

            # Если выбран основной .package, гарантируем включение его сопутствующих .ts4script
            selected_dirs = set(os.path.dirname(m['relPath']).replace('\\', '/') for m in mods_to_pack if not m.get('isScript'))
            selected_stems = set(os.path.splitext(os.path.basename(m['relPath']))[0].lower() for m in mods_to_pack)
            packed_rel_paths = set(m['relPath'] for m in mods_to_pack)
            for m in all_mods:
                if m['relPath'] not in packed_rel_paths and m.get('isScript'):
                    m_dir = os.path.dirname(m['relPath']).replace('\\', '/')
                    m_stem = os.path.splitext(os.path.basename(m['relPath']))[0].lower()
                    if m_dir in selected_dirs or any(s in m_stem or m_stem in s for s in selected_stems):
                        mods_to_pack.append(m)
                        packed_rel_paths.add(m['relPath'])
        else:
            mods_to_pack = all_mods

    # Подсчёт общего объёма данных для точного расчёта прогресса и оставшегося времени
    total_files = len(tray_files) + (len(mods_to_pack) if include_mods else 0)
    total_bytes = sum(os.path.getsize(f) for f in tray_files if os.path.isfile(f))
    if include_mods:
        for m in mods_to_pack:
            fp = m.get('fullPath')
            if fp and os.path.isfile(fp):
                total_bytes += (m.get('sizeBytes') or os.path.getsize(fp))

    start_time = time.time()
    processed_files = 0
    written_bytes = 0

    def _notify(current_fname, file_bytes):
        nonlocal processed_files, written_bytes
        processed_files += 1
        written_bytes += file_bytes
        elapsed = time.time() - start_time
        bytes_per_sec = written_bytes / max(0.001, elapsed)
        remaining_bytes = max(0, total_bytes - written_bytes)
        remaining_sec = (remaining_bytes / max(1.0, bytes_per_sec)) if written_bytes > 0 else 0.0
        pct = int(min(100, max(0, (written_bytes / max(1, total_bytes)) * 100))) if total_bytes > 0 else int((processed_files / max(1, total_files)) * 100)
        if progress_callback:
            try:
                progress_callback({
                    'current': processed_files,
                    'totalFiles': total_files,
                    'filename': current_fname,
                    'bytesDone': written_bytes,
                    'totalBytes': total_bytes,
                    'elapsed': round(elapsed, 1),
                    'remaining': round(remaining_sec, 1),
                    'percent': pct
                })
            except Exception:
                pass

    with zipfile.ZipFile(out_zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
        for tf in tray_files:
            fname = os.path.basename(tf)
            arcname = f"Tray/{fname}" if include_mods else fname
            sz = os.path.getsize(tf) if os.path.isfile(tf) else 0
            zf.write(tf, arcname)
            _notify(fname, sz)

        if include_mods:
            import tempfile
            import shutil
            from ts4.merge import extract_subpackages_from_merged

            temp_extract_dir = None
            if extract_merged_mods:
                temp_extract_dir = os.path.join(tempfile.gettempdir(), f's4_extract_{int(time.time()*1000)}')

            try:
                packed_arcnames = set()
                for m in mods_to_pack:
                    fp = m.get('fullPath')
                    if not (fp and os.path.isfile(fp)):
                        continue

                    rel_p = m.get('relPath') or (os.path.relpath(fp, mods_dir) if mods_dir else os.path.basename(fp))
                    clean_rel = rel_p.replace('\\', '/').lstrip('/')
                    rel_parent_dir = os.path.dirname(clean_rel)

                    extracted_items = []
                    if extract_merged_mods and m.get('isMerged'):
                        sub_names = m.get('usedSubMods') or ([m.get('subModName')] if m.get('subModName') else [])
                        instances = m.get('usedInstances') or []
                        try:
                            extracted_items = extract_subpackages_from_merged(
                                package_path=fp,
                                target_sub_names=sub_names,
                                target_instances=instances,
                                out_dir=temp_extract_dir
                            )
                        except Exception:
                            extracted_items = []

                    if extracted_items:
                        for ext_fp, ext_name in extracted_items:
                            arcname = f"Mods/{rel_parent_dir}/{ext_name}" if rel_parent_dir else f"Mods/{ext_name}"
                            arcname = arcname.replace('//', '/')
                            if arcname not in packed_arcnames:
                                packed_arcnames.add(arcname)
                                sz = os.path.getsize(ext_fp)
                                zf.write(ext_fp, arcname)
                                _notify(ext_name, sz)
                    else:
                        arcname = f"Mods/{clean_rel}"
                        if arcname not in packed_arcnames:
                            packed_arcnames.add(arcname)
                            sz = os.path.getsize(fp)
                            zf.write(fp, arcname)
                            _notify(os.path.basename(fp), sz)
            finally:
                if temp_extract_dir and os.path.isdir(temp_extract_dir):
                    try:
                        shutil.rmtree(temp_extract_dir, ignore_errors=True)
                    except Exception:
                        pass

    elapsed_total = time.time() - start_time
    return {
        'success': True,
        'outPath': out_zip_path,
        'trayFilesCount': len(tray_files),
        'modsCount': len(mods_to_pack) if include_mods else 0,
        'elapsed': round(elapsed_total, 2)
    }


def delete_household_files(household_dir, instance_hex=None):
    """
    Удаляет все связанные файлы семьи (перемещая в корзину через send2trash, если доступно).
    Также удаляет запись из кэша tray_items_cache.
    """
    exact_files = get_household_exact_files(household_dir, instance_hex=instance_hex)
    if not exact_files:
        return {'success': False, 'error': 'Файлы семьи не найдены', 'deletedCount': 0}

    deleted = []
    errors = []

    try:
        import send2trash
        use_trash = True
    except ImportError:
        use_trash = False

    for fp in exact_files:
        try:
            if os.path.isfile(fp):
                if use_trash:
                    send2trash.send2trash(fp)
                else:
                    os.remove(fp)
                deleted.append(os.path.basename(fp))
        except Exception as e:
            errors.append(f"{os.path.basename(fp)}: {e}")

    if instance_hex:
        from ts4 import cache_db
        cache_db.delete_tray_cache_item(instance_hex)

    if deleted:
        invalidate_tray_cache()

    return {
        'success': len(deleted) > 0,
        'deletedCount': len(deleted),
        'deletedFiles': deleted,
        'errors': errors
    }


# ==============================================================================
# --- LOTS / HOUSES & ROOMS (ДОМА, УЧАСТКИ И КОМНАТЫ TRAY) ---
# ==============================================================================

def find_lot_in_dir(target_dir, instance_hex=None):
    """
    Находит все связанные файлы лота (дома или комнаты) в указанной папке.
    Возвращает словарь с путями к .trayitem, .blueprint, .room, .bpi, .rmi.
    """
    entries = _get_dir_file_names(target_dir)
    if not entries:
        return None
    inst_hex = (instance_hex or '').lower().replace('0x', '')

    main_trayitem = None
    bp_file = None
    room_file = None
    bpi_files = []
    rmi_files = []

    for name in entries:
        low = name.lower()
        if low.startswith('._'):
            continue
        if inst_hex and inst_hex not in low:
            continue
        full = os.path.join(target_dir, name)
        if low.endswith('.trayitem'):
            if '0x00000002!' in low or '0x00000003!' in low or not main_trayitem:
                main_trayitem = full
                if not inst_hex and '!' in low:
                    inst_hex = low.split('!')[1].split('.')[0].replace('0x', '')
        elif low.endswith('.blueprint'):
            bp_file = full
            if not inst_hex and '!' in low:
                inst_hex = low.split('!')[1].split('.')[0].replace('0x', '')
        elif low.endswith('.room'):
            room_file = full
            if not inst_hex and '!' in low:
                inst_hex = low.split('!')[1].split('.')[0].replace('0x', '')
        elif low.endswith('.bpi'):
            bpi_files.append(full)
        elif low.endswith('.rmi'):
            rmi_files.append(full)

    def _img_sort_key(p):
        bn = os.path.basename(p).lower()
        if '0x00000002!' in bn:
            return (0, bn)
        if '0x00000003!' in bn:
            return (1, bn)
        return (2, bn)

    bpi_files.sort(key=_img_sort_key)
    rmi_files.sort(key=_img_sort_key)

    if not (main_trayitem or bp_file or room_file or bpi_files or rmi_files):
        return None

    is_room = bool(room_file or rmi_files or (main_trayitem and '0x00000003!' in os.path.basename(main_trayitem).lower()))

    return {
        'folder': target_dir,
        'instanceHex': inst_hex,
        'trayitem': main_trayitem,
        'blueprint': bp_file,
        'room': room_file,
        'bpi': bpi_files,
        'rmi': rmi_files,
        'isRoom': is_room,
        'isLot': True
    }


def get_lot_exact_files(lot_dir, instance_hex=None):
    """
    Возвращает точный список всех файлов лота/комнаты (.trayitem, .blueprint, .room, .bpi, .rmi).
    """
    f_info = find_lot_in_dir(lot_dir, instance_hex=instance_hex)
    if not f_info:
        return []
    exact = []
    if f_info['trayitem']:
        exact.append(f_info['trayitem'])
    if f_info['blueprint']:
        exact.append(f_info['blueprint'])
    if f_info['room']:
        exact.append(f_info['room'])
    exact.extend(f_info['bpi'])
    exact.extend(f_info['rmi'])
    return [f for f in exact if os.path.isfile(f)]


def _decode_lot_transform(data):
    """
    Прямой парсер Protobuf Transform (quat_pos):
    Transform {
        Vector3 translation = 1; // x=1, y=2, z=3 (float fixed32)
        Vector4 orientation = 2; // x=1, y=2, z=3, w=4 (float fixed32)
    }
    """
    pos = [0.0, 0.0, 0.0]
    rot = [0.0, 0.0, 0.0, 1.0]
    p = 0
    end = len(data)
    has_pos = False
    while p < end:
        tag, p = parse_varint(data, p)
        fn = tag >> 3
        wt = tag & 0x07
        if wt == 2:
            sub_len, p = parse_varint(data, p)
            send = p + sub_len
            if fn == 1:  # Vector3 translation
                sp = p
                while sp < send:
                    stag, sp = parse_varint(data, sp)
                    sfn = stag >> 3
                    swt = stag & 0x07
                    if swt == 5 and sp + 4 <= send:
                        flt = struct.unpack('<f', data[sp:sp+4])[0]
                        sp += 4
                        if sfn == 1:
                            pos[0] = round(flt, 3)
                            has_pos = True
                        elif sfn == 2:
                            pos[1] = round(flt, 3)
                            has_pos = True
                        elif sfn == 3:
                            pos[2] = round(flt, 3)
                            has_pos = True
                    elif swt == 0:
                        _, sp = parse_varint(data, sp)
                    elif swt == 1:
                        sp += 8
                    elif swt == 2:
                        l, sp = parse_varint(data, sp)
                        sp += l
                    elif swt == 5:
                        sp += 4
                    else:
                        break
            elif fn == 2:  # Vector4 orientation
                sp = p
                while sp < send:
                    stag, sp = parse_varint(data, sp)
                    sfn = stag >> 3
                    swt = stag & 0x07
                    if swt == 5 and sp + 4 <= send:
                        flt = struct.unpack('<f', data[sp:sp+4])[0]
                        sp += 4
                        if sfn == 1:
                            rot[0] = round(flt, 3)
                        elif sfn == 2:
                            rot[1] = round(flt, 3)
                        elif sfn == 3:
                            rot[2] = round(flt, 3)
                        elif sfn == 4:
                            rot[3] = round(flt, 3)
                    elif swt == 0:
                        _, sp = parse_varint(data, sp)
                    elif swt == 1:
                        sp += 8
                    elif swt == 2:
                        l, sp = parse_varint(data, sp)
                        sp += l
                    elif swt == 5:
                        sp += 4
                    else:
                        break
            p = send
        elif wt == 0:
            _, p = parse_varint(data, p)
        elif wt == 1:
            p += 8
        elif wt == 2:
            l, p = parse_varint(data, p)
            p += l
        elif wt == 5:
            p += 4
        else:
            break
    return (pos if has_pos else None), rot


def parse_blueprint_geometry(file_path):
    """
    Извлекает геометрические координаты стен и контуров комнат из architecture-блока .blueprint/.room:
    [ (x, z), ... ] в мировых координатах лота.
    """
    if not file_path or not os.path.isfile(file_path):
        return []
    try:
        with open(file_path, 'rb') as f:
            data = f.read()
        if len(data) < 20:
            return []
        end = len(data)
        points = []
        seen = set()
        p = 0
        while p < end - 16:
            if data[p] in (0x0a, 0x12):
                try:
                    sl, p2 = parse_varint(data, p + 1)
                    if 12 <= sl <= 36 and p2 + sl <= end:
                        sub = data[p2:p2+sl]
                        coords = {}
                        sp = 0
                        while sp < len(sub):
                            stag, sp = parse_varint(sub, sp)
                            sfn = stag >> 3
                            swt = stag & 7
                            if swt == 5 and sp + 4 <= len(sub):
                                v = struct.unpack('<f', sub[sp:sp+4])[0]
                                sp += 4
                                coords[sfn] = v
                            elif swt == 0:
                                _, sp = parse_varint(sub, sp)
                            elif swt == 1:
                                sp += 8
                            elif swt == 2:
                                l2, sp = parse_varint(sub, sp)
                                sp += l2
                            else:
                                break
                        if 1 in coords and 3 in coords:
                            x = round(coords[1], 2)
                            z = round(coords[3], 2)
                            if -60.0 <= x <= 100.0 and -60.0 <= z <= 100.0 and (abs(x) > 0.1 or abs(z) > 0.1):
                                pt = (x, z)
                                if pt not in seen:
                                    seen.add(pt)
                                    points.append(pt)
                except Exception:
                    pass
            p += 1
        return points
    except Exception:
        return []


def parse_blueprint(file_path):
    """
    Парсит файл .blueprint или .room (Protobuf LotTemplate).
    Извлекает размещенные объекты с GUID и 3D координатами:
    [ { 'guid': int, 'guidHex': str, 'pos': [x, y, z], 'rot': [x, y, z, w], 'scale': float, 'floor': int, 'level': int, 'catalogGuid': int, 'objectDefGuid': int, 'parentId': int, 'slotHash': int, 'variant': int } ]
    """
    if not file_path or not os.path.isfile(file_path):
        return []
    try:
        with open(file_path, 'rb') as f:
            data = f.read()
        if len(data) < 20:
            return []

        objects = []
        seen_ids = set()
        pos = 0
        end = len(data)

        while pos < end - 10:
            b = data[pos]
            if b == 0x12:  # Tag 18 (Field 2, wire_type 2: PlacedObject candidate)
                parsed_len = None
                try:
                    l, after_l = parse_varint(data, pos + 1)
                    if 8 <= l <= 65536 and after_l + l <= end:
                        chunk = data[after_l:after_l + l]
                        if len(chunk) > 1 and chunk[0] == 0x08:  # Tag 8 (Field 1, varint: Object instance id)
                            id_val, cpos = parse_varint(chunk, 1)
                            id_val = id_val & 0xFFFFFFFFFFFFFFFF
                            if id_val > 0 and id_val not in seen_ids:
                                seen_ids.add(id_val)
                                pos_coords = None
                                rot_coords = [0.0, 0.0, 0.0, 1.0]
                                level_val = 0
                                cat_guid = None
                                obj_def_guid = None
                                scale_val = 1.0
                                variant_val = 0
                                parent_id = 0
                                slot_hash = 0

                                while cpos < len(chunk):
                                    tag, cpos = parse_varint(chunk, cpos)
                                    fn = tag >> 3
                                    wt = tag & 0x07
                                    if wt == 0:  # varint
                                        val, cpos = parse_varint(chunk, cpos)
                                        val_clean = val & 0xFFFFFFFFFFFFFFFF
                                        if fn == 4 and val_clean > 0:
                                            obj_def_guid = val_clean
                                        elif fn == 5:
                                            # signed int32 level (floor: -2=basement 2, 0=ground, 1=1st, ...)
                                            lvl = val_clean & 0xFFFFFFFF
                                            if lvl >= (1 << 31):
                                                lvl -= (1 << 32)
                                            level_val = lvl
                                        elif fn == 6:
                                            parent_id = val_clean
                                        elif fn == 7:
                                            slot_hash = val_clean
                                        elif fn == 15 and val_clean > 0:
                                            cat_guid = val_clean
                                        elif fn == 22:
                                            variant_val = val_clean
                                    elif wt == 1:  # 64-bit fixed
                                        val = struct.unpack('<Q', chunk[cpos:cpos+8])[0]
                                        cpos += 8
                                        if fn == 15 and val > 0:
                                            cat_guid = val
                                    elif wt == 2:  # length-delimited
                                        slen, cpos = parse_varint(chunk, cpos)
                                        sub_bytes = chunk[cpos:cpos + slen]
                                        cpos += slen
                                        if fn == 3:  # Transform (quat_pos)
                                            try:
                                                t_pos, t_rot = _decode_lot_transform(sub_bytes)
                                                if t_pos:
                                                    pos_coords = t_pos
                                                if t_rot:
                                                    rot_coords = t_rot
                                            except Exception:
                                                pass
                                        elif fn == 17 and cat_guid is None:
                                            # ResourceKey model_override_key
                                            try:
                                                sub_fields = parse_proto(sub_bytes, max_depth=1)
                                                for rfn, rft, rfv in sub_fields:
                                                    if rfn == 3 and rfv and cat_guid is None:
                                                        cat_guid = rfv & 0xFFFFFFFFFFFFFFFF
                                            except Exception:
                                                pass
                                        elif fn in (21, 22) and cat_guid is None:
                                            try:
                                                sub_fields = parse_proto(sub_bytes, max_depth=3)
                                                for sfn, swt, sv in sub_fields:
                                                    if swt == 'varint' and 1000 <= sv <= 0xFFFFFFFF and cat_guid is None:
                                                        cat_guid = sv
                                            except Exception:
                                                pass
                                    elif wt == 5:  # 32-bit fixed
                                        if fn == 13 and cpos + 4 <= len(chunk):
                                            try:
                                                scale_val = round(struct.unpack('<f', chunk[cpos:cpos+4])[0], 3)
                                            except Exception:
                                                pass
                                        cpos += 4
                                    else:
                                        break

                                primary_cat = cat_guid or obj_def_guid
                                if pos_coords or primary_cat:
                                    objects.append({
                                        'guid': id_val,
                                        'guidHex': f"0x{id_val:016x}",
                                        'catalogGuid': primary_cat,
                                        'catalogGuidHex': f"0x{primary_cat:016x}" if primary_cat else '',
                                        'objectDefGuid': obj_def_guid,
                                        'objectDefGuidHex': f"0x{obj_def_guid:016x}" if obj_def_guid else '',
                                        'pos': pos_coords or [0, 0, 0],
                                        'rot': rot_coords or [0, 0, 0, 1],
                                        'scale': scale_val if (0.1 <= scale_val <= 20.0) else 1.0,
                                        'floor': max(0, level_val),
                                        'level': level_val,
                                        'parentId': parent_id,
                                        'slotHash': slot_hash,
                                        'variant': variant_val
                                    })
                                parsed_len = l
                except Exception:
                    pass
                if parsed_len is not None:
                    pos = after_l + parsed_len
                    continue
            pos += 1
        return objects
    except Exception:
        return []



def pre_cache_lot_thumbnails(lot_summaries, max_count=250):
    """
    Фоновый прогрев кэша изображений лотов (расшифровка bpi/rmi в .cache/thumb).
    Выполняется в отдельном потоке с пулом воркеров.
    """
    if not lot_summaries:
        return
    def _worker():
        from concurrent.futures import ThreadPoolExecutor
        def _cache_item(item):
            try:
                thumb_url = item.get('thumbUrl') or ''
                if '&file=' in thumb_url:
                    fname = thumb_url.split('&file=')[1].split('&')[0]
                    norm_dir = _TRAY_LOTS_CACHE_DIR
                    if norm_dir and fname:
                        fpath = os.path.join(norm_dir, fname)
                        if os.path.isfile(fpath):
                            get_cached_tray_image(fpath)
            except Exception:
                pass
        max_w = min(4, max(2, (os.cpu_count() or 2)))
        with ThreadPoolExecutor(max_workers=max_w) as ex:
            list(ex.map(_cache_item, lot_summaries[:max_count]))
    t = threading.Thread(target=_worker, daemon=True, name="PreCacheLotThumbs")
    t.start()


def get_all_tray_lots(tray_dir, mods_dir=None, force_refresh=False):
    """
    Возвращает список всех домов и комнат The Sims 4 из папки Tray для сетки карточек modGrid.
    Использует in-memory кэш для моментального ответа (<1мс).
    Использует кэш SQLite (cache_db) для быстрой отдачи при старте.
    """
    global _TRAY_LOTS_CACHE_DATA, _TRAY_LOTS_CACHE_DIR, _TRAY_LOTS_CACHE_VERSION, _TRAY_LOTS_CACHE_MTIME
    if not tray_dir or not os.path.isdir(tray_dir):
        return []

    norm_dir = os.path.normcase(os.path.abspath(tray_dir))
    with _TRAY_LOTS_CACHE_LOCK:
        if not force_refresh and _TRAY_LOTS_CACHE_DATA is not None and _TRAY_LOTS_CACHE_DIR == norm_dir:
            return _TRAY_LOTS_CACHE_DATA

    is_valid_meta, tray_meta, tray_dir_mtime, tray_dir_mtime_ns = _is_tray_dir_meta_valid(tray_dir)

    # Если папка Tray не менялась с прошлого запуска — загружаем готовые дома/лоты напрямую из SQLite без os.scandir!
    if not force_refresh and is_valid_meta and tray_meta and tray_meta.get('lots_count') is not None:
        expected_lots_count = int(tray_meta['lots_count'])
        if expected_lots_count == 0:
            with _TRAY_LOTS_CACHE_LOCK:
                _TRAY_LOTS_CACHE_DATA = []
                _TRAY_LOTS_CACHE_DIR = norm_dir
                _TRAY_LOTS_CACHE_MTIME = tray_dir_mtime
            return []
        cached_db_map = cache_db.get_tray_cache_map()
        lot_entries = [v[1] for k, v in cached_db_map.items() if k.startswith('lot_')]
        if len(lot_entries) == expected_lots_count:
            fast_lots = []
            all_ok = True
            for raw_json in lot_entries:
                try:
                    summary = json.loads(raw_json)
                    if not summary.get('author') and summary.get('creator'):
                        summary['author'] = summary['creator']
                    if not summary.get('creator') and summary.get('author'):
                        summary['creator'] = summary['author']
                    fast_lots.append(summary)
                except Exception:
                    all_ok = False
                    break
            if all_ok and len(fast_lots) == expected_lots_count:
                fast_lots.sort(key=lambda x: (x.get('createdTimestamp') or 0, x.get('name', '').lower()), reverse=True)
                with _TRAY_LOTS_CACHE_LOCK:
                    _TRAY_LOTS_CACHE_DATA = fast_lots
                    _TRAY_LOTS_CACHE_DIR = norm_dir
                    _TRAY_LOTS_CACHE_MTIME = tray_dir_mtime
                return fast_lots

    lots = {}
    try:
        with os.scandir(tray_dir) as entries:
            for entry in entries:
                if not entry.is_file():
                    continue
                name = entry.name
                low = name.lower()
                if low.startswith('._') or '!' not in low:
                    continue
                parts = low.split('!')
                if len(parts) < 2:
                    continue
                type_part = parts[0]
                rest = parts[1]
                inst = rest.split('.')[0].replace('0x', '')
                ext = os.path.splitext(rest)[1]

                if type_part in ('0x00000002', '0x00000003') and ext == '.trayitem':
                    if inst not in lots:
                        lots[inst] = {'trayitem': None, 'blueprint': None, 'room': None, 'bpi': [], 'rmi': [], 'isRoom': False}
                    lots[inst]['trayitem'] = entry.path
                    lots[inst]['trayitem_name'] = entry.name
                    if type_part == '0x00000003':
                        lots[inst]['isRoom'] = True
                elif ext == '.blueprint':
                    if inst not in lots:
                        lots[inst] = {'trayitem': None, 'blueprint': None, 'room': None, 'bpi': [], 'rmi': [], 'isRoom': False}
                    lots[inst]['blueprint'] = entry.path
                elif ext == '.room':
                    if inst not in lots:
                        lots[inst] = {'trayitem': None, 'blueprint': None, 'room': None, 'bpi': [], 'rmi': [], 'isRoom': True}
                    lots[inst]['room'] = entry.path
                    lots[inst]['isRoom'] = True
                elif ext == '.bpi':
                    if inst not in lots:
                        lots[inst] = {'trayitem': None, 'blueprint': None, 'room': None, 'bpi': [], 'rmi': [], 'isRoom': False}
                    lots[inst]['bpi'].append((entry.name, entry.path))
                elif ext == '.rmi':
                    if inst not in lots:
                        lots[inst] = {'trayitem': None, 'blueprint': None, 'room': None, 'bpi': [], 'rmi': [], 'isRoom': True}
                    lots[inst]['rmi'].append((entry.name, entry.path))
                    lots[inst]['isRoom'] = True
    except OSError:
        return []

    cached_db_map = cache_db.get_tray_cache_map()

    # Очистка удалённых лотов из SQLite кэша (только записи lot_*)
    cached_lot_keys = {k for k in cached_db_map.keys() if k.startswith('lot_')}
    existing_lot_keys = {f"lot_{inst}" for inst in lots.keys()}
    deleted_lot_keys = cached_lot_keys - existing_lot_keys
    if deleted_lot_keys:
        try:
            cache_db.delete_tray_cache_items_batch(list(deleted_lot_keys))
        except Exception:
            pass

    results = []
    to_insert_batch = []

    for inst, info in lots.items():
        main_ti = info.get('trayitem')
        if not main_ti and not info.get('blueprint') and not info.get('room'):
            continue

        ti_path = main_ti or info.get('blueprint') or info.get('room')
        try:
            ti_stat = os.stat(ti_path)
            ti_mtime = ti_stat.st_mtime
            ti_ctime = getattr(ti_stat, 'st_ctime', ti_mtime) or ti_mtime
            ti_size = ti_stat.st_size
        except OSError:
            continue

        cache_key = f"lot_{inst}"
        if cache_key in cached_db_map:
            cached_mtime, cached_json = cached_db_map[cache_key]
            if abs(cached_mtime - ti_mtime) < 1.0:
                try:
                    summary = json.loads(cached_json)
                    if not summary.get('createdTimestamp'):
                        summary['createdTimestamp'] = int(ti_ctime or ti_mtime)
                    if not summary.get('createdDate') and summary.get('createdTimestamp'):
                        try:
                            summary['createdDate'] = datetime.fromtimestamp(summary['createdTimestamp']).strftime('%Y-%m-%d %H:%M')
                        except Exception:
                            pass
                    if 'isModded' not in summary:
                        meta_ti = parse_trayitem(main_ti) if main_ti else None
                        summary['isModded'] = bool(meta_ti.get('isModded', False)) if meta_ti else False
                    if not summary.get('author') and summary.get('creator'):
                        summary['author'] = summary['creator']
                    if not summary.get('creator') and summary.get('author'):
                        summary['creator'] = summary['author']
                    if not summary.get('thumbUrl') or '&file=' not in summary.get('thumbUrl', ''):
                        images = info['bpi'] if info['bpi'] else info['rmi']
                        if images:
                            def _sort_bpi(item):
                                bn = item[0].lower()
                                if '0x00000002!' in bn: return (0, bn)
                                if '0x00000003!' in bn: return (1, bn)
                                return (2, bn)
                            images.sort(key=_sort_bpi)
                            summary['thumbUrl'] = f"/api/tray/image?path=__tray_lots__/{inst}&type={'rmi' if summary.get('isRoom') else 'bpi'}&file={images[0][0]}"
                        else:
                            summary['thumbUrl'] = f"/api/tray/image?path=__tray_lots__/{inst}&type={'rmi' if summary.get('isRoom') else 'bpi'}"
                    results.append(summary)
                    continue
                except Exception:
                    pass

        meta = parse_trayitem(main_ti) if main_ti else None
        if not meta:
            meta = {
                'name': os.path.basename(ti_path),
                'description': '',
                'creator': '',
                'createdDate': datetime.fromtimestamp(ti_ctime).strftime('%Y-%m-%d %H:%M') if ti_ctime else '',
                'createdTimestamp': int(ti_ctime or ti_mtime),
                'price': 0,
                'sizeX': 0,
                'sizeZ': 0,
                'numBedrooms': 0,
                'bedrooms': 0,
                'numBathrooms': 0,
                'bathrooms': 0,
                'venueNameRu': 'Комната' if info.get('isRoom') else 'Участок',
                'venueNameEn': 'Room' if info.get('isRoom') else 'Lot',
                'venueIcon': '🚪' if info.get('isRoom') else '🏠',
                'isLot': True,
                'isRoom': info.get('isRoom', False),
                'isModded': False,
                'packs': [],
                'tags': []
            }

        images = info['bpi'] if info['bpi'] else info['rmi']
        best_thumb_name = None
        if images:
            def _sort_bpi(item):
                bn = item[0].lower()
                if '0x00000002!' in bn: return (0, bn)
                if '0x00000003!' in bn: return (1, bn)
                return (2, bn)
            images.sort(key=_sort_bpi)
            best_thumb_name = images[0][0]

        img_type = 'rmi' if info.get('isRoom') else 'bpi'
        thumb_url = f"/api/tray/image?path=__tray_lots__/{inst}&type={img_type}"
        if best_thumb_name:
            thumb_url += f"&file={best_thumb_name}"

        price_val = meta.get('price', 0)
        price_fmt = f"§ {price_val:,}".replace(',', ' ') if price_val else "§ 0"

        venue_ru = meta.get('venueNameRu') or ('Комната' if info.get('isRoom') else 'Жилой дом')
        venue_en = meta.get('venueNameEn') or ('Room' if info.get('isRoom') else 'Residential')
        venue_icon = meta.get('venueIcon') or ('🚪' if info.get('isRoom') else '🏠')

        summary = {
            'name': meta.get('name') or os.path.splitext(os.path.basename(ti_path))[0],
            'relPath': f"__tray_lots__/{inst}",
            'lotIdHex': f"0x{inst}",
            'instanceHex': inst,
            'isLot': True,
            'isRoom': meta.get('isRoom', False) or info.get('isRoom', False),
            'isHousehold': False,
            'sizeX': meta.get('sizeX', 0),
            'sizeZ': meta.get('sizeZ', 0),
            'dimensions': f"{meta.get('sizeX', 0)}×{meta.get('sizeZ', 0)}" if meta.get('sizeX') else '',
            'price': price_val,
            'priceFormatted': price_fmt,
            'numBedrooms': meta.get('numBedrooms', 0),
            'bedrooms': meta.get('numBedrooms', 0),
            'numBathrooms': meta.get('numBathrooms', 0),
            'bathrooms': meta.get('numBathrooms', 0),
            'venueType': venue_ru,
            'venueNameRu': venue_ru,
            'venueNameEn': venue_en,
            'venueIcon': venue_icon,
            'creator': meta.get('creator', ''),
            'author': meta.get('creator', ''),
            'description': re.sub(r'(?<=\S)#(?=\w)', r' #', meta.get('description', '')) if meta.get('description') else '',
            'createdDate': meta.get('createdDate') or (datetime.fromtimestamp(ti_ctime).strftime('%Y-%m-%d %H:%M') if ti_ctime else ''),
            'createdTimestamp': meta.get('createdTimestamp') or int(ti_ctime or ti_mtime),
            'thumbUrl': thumb_url,
            'imagesCount': len(images),
            'packsCount': len(meta.get('packs', [])),
            'packs': meta.get('packs', []),
            'isModded': meta.get('isModded', False),
            'tags': meta.get('tags', []),
            'size': ti_size,
            'mtime': ti_mtime
        }

        results.append(summary)
        to_insert_batch.append((cache_key, ti_mtime, ti_size, json.dumps(summary, ensure_ascii=False)))

    if to_insert_batch:
        try:
            cache_db.save_tray_cache_batch(to_insert_batch)
        except Exception:
            pass

    results.sort(key=lambda x: (x.get('createdTimestamp') or 0, x.get('name', '').lower()), reverse=True)

    try:
        cache_db.save_tray_folder_meta(tray_dir, tray_dir_mtime, tray_dir_mtime_ns, lots_count=len(results))
    except Exception:
        pass

    with _TRAY_LOTS_CACHE_LOCK:
        _TRAY_LOTS_CACHE_DATA = results
        _TRAY_LOTS_CACHE_DIR = norm_dir
        _TRAY_LOTS_CACHE_MTIME = tray_dir_mtime

    return results


def get_lot_summary(target_path, rel_path, mods_dir=None):
    """
    Возвращает сводку лота по прямому пути к папке лота (если экспортирован или сохранен в отдельной папке).
    """
    if not target_path or not os.path.exists(target_path):
        return None
    f_info = find_lot_in_dir(target_path)
    if not f_info:
        return None

    inst = f_info.get('instanceHex') or '0'
    main_ti = f_info.get('trayitem')
    meta = parse_trayitem(main_ti) if main_ti else None

    ti_path = main_ti or f_info.get('blueprint') or f_info.get('room')
    ti_mtime = os.path.getmtime(ti_path) if ti_path and os.path.exists(ti_path) else 0
    ti_ctime = getattr(os.stat(ti_path), 'st_ctime', ti_mtime) if ti_path and os.path.exists(ti_path) else ti_mtime
    ti_size = os.path.getsize(ti_path) if ti_path and os.path.exists(ti_path) else 0

    if not meta:
        meta = {
            'name': os.path.basename(target_path),
            'description': '',
            'creator': '',
            'createdDate': datetime.fromtimestamp(ti_ctime).strftime('%Y-%m-%d %H:%M') if ti_ctime else '',
            'createdTimestamp': int(ti_ctime or ti_mtime),
            'price': 0,
            'sizeX': 0,
            'sizeZ': 0,
            'numBedrooms': 0,
            'bedrooms': 0,
            'numBathrooms': 0,
            'bathrooms': 0,
            'venueNameRu': 'Комната' if f_info.get('isRoom') else 'Участок',
            'venueNameEn': 'Room' if f_info.get('isRoom') else 'Lot',
            'venueIcon': '🚪' if f_info.get('isRoom') else '🏠',
            'isLot': True,
            'isRoom': f_info.get('isRoom', False),
            'isModded': False,
            'packs': [],
            'tags': []
        }

    images = f_info['bpi'] if f_info['bpi'] else f_info['rmi']
    best_thumb_name = os.path.basename(images[0]) if images else None
    img_type = 'rmi' if f_info.get('isRoom') else 'bpi'
    thumb_url = f"/api/tray/image?path={rel_path}&type={img_type}"
    if best_thumb_name:
        thumb_url += f"&file={best_thumb_name}"

    price_val = meta.get('price', 0)
    price_fmt = f"§ {price_val:,}".replace(',', ' ') if price_val else "§ 0"

    venue_ru = meta.get('venueNameRu') or ('Комната' if f_info.get('isRoom') else 'Жилой дом')
    venue_en = meta.get('venueNameEn') or ('Room' if f_info.get('isRoom') else 'Residential')
    venue_icon = meta.get('venueIcon') or ('🚪' if f_info.get('isRoom') else '🏠')

    return {
        'name': meta.get('name') or os.path.basename(target_path),
        'relPath': rel_path,
        'lotIdHex': f"0x{inst}",
        'instanceHex': inst,
        'isLot': True,
        'isRoom': meta.get('isRoom', False) or f_info.get('isRoom', False),
        'isHousehold': False,
        'sizeX': meta.get('sizeX', 0),
        'sizeZ': meta.get('sizeZ', 0),
        'dimensions': f"{meta.get('sizeX', 0)}×{meta.get('sizeZ', 0)}" if meta.get('sizeX') else '',
        'price': price_val,
        'priceFormatted': price_fmt,
        'numBedrooms': meta.get('numBedrooms', 0),
        'bedrooms': meta.get('numBedrooms', 0),
        'numBathrooms': meta.get('numBathrooms', 0),
        'bathrooms': meta.get('numBathrooms', 0),
        'venueType': venue_ru,
        'venueNameRu': venue_ru,
        'venueNameEn': venue_en,
        'venueIcon': venue_icon,
        'creator': meta.get('creator', ''),
        'author': meta.get('creator', ''),
        'description': re.sub(r'(?<=\S)#(?=\w)', r' #', meta.get('description', '')) if meta.get('description') else '',
        'createdDate': meta.get('createdDate') or (datetime.fromtimestamp(ti_ctime).strftime('%Y-%m-%d %H:%M') if ti_ctime else ''),
        'createdTimestamp': meta.get('createdTimestamp') or int(ti_ctime or ti_mtime),
        'thumbUrl': thumb_url,
        'imagesCount': len(images),
        'packsCount': len(meta.get('packs', [])),
        'packs': meta.get('packs', []),
        'isModded': meta.get('isModded', False),
        'tags': meta.get('tags', []),
        'size': ti_size,
        'mtime': ti_mtime
    }


def match_lot_cc(lot_objects, mods_dir=None, lot_is_modded=False, blueprint_file=None, progress_callback=None):
    """
    Сопоставляет объекты лота с модами CC в папке Mods (Build/Buy index в SQLite).
    Поддерживает извлечение как из 3D-объектов, так и из файла .blueprint/.room целиком (обои, полы, заборы).
    Возвращает список модов и счетчики для вкладок:
      - 'all' (Все CC)
      - 'installed' (Установлено)
      - 'missing' (Отсутствует)
      - 'duplicates' (Дубликаты)
    """
    default_md = os.path.join(os.path.expanduser('~'), 'Documents', 'Electronic Arts', 'The Sims 4', 'Mods')
    if not mods_dir or not os.path.isdir(mods_dir):
        if os.path.isdir(default_md):
            mods_dir = default_md
        else:
            return {
                'all': [],
                'installed': [],
                'missing': [],
                'duplicates': [],
                'counts': {'all': 0, 'installed': 0, 'missing': 0, 'duplicates': 0}
            }

    from ts4 import cache_db, enums
    from ts4.dbpf import open_package

    # Создаем/проверяем таблицу bb_index в SQLite
    conn = cache_db.get_connection()
    with cache_db._write_lock:
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS bb_index (
                    instance_hex TEXT,
                    rel_path TEXT,
                    file_size INTEGER,
                    mtime REAL,
                    sub_name TEXT,
                    PRIMARY KEY (instance_hex, rel_path)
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

    # Сканируем новые или измененные пакеты в Mods
    cur = conn.cursor()
    cur.execute("SELECT rel_path, mtime FROM bb_scanned_files;")
    scanned_map = {row['rel_path']: row['mtime'] for row in cur.fetchall()}

    bb_types = (enums.T_OBJD, enums.T_COBJ, enums.T_CWAL, enums.T_CFLR, enums.T_MODL,
                0xC0DB5AE7, 0x319E4F1D, 0xD5F0F921, 0xB4F762C9, 0x01661233)

    to_insert_bb = []
    to_insert_files = []

    dirs_to_scan = [mods_dir]
    if os.path.isdir(default_md) and os.path.normcase(os.path.abspath(default_md)) != os.path.normcase(os.path.abspath(mods_dir)):
        dirs_to_scan.append(default_md)

    ensure_tray_mods_index(
        mods_dir,
        extra_dirs=dirs_to_scan[1:] if len(dirs_to_scan) > 1 else None,
        progress_callback=progress_callback,
        pct_start=40,
        pct_end=75
    )
    cur.execute("SELECT rel_path, mtime FROM bb_scanned_files;")
    scanned_map = {row['rel_path']: row['mtime'] for row in cur.fetchall()}

    # Собираем candidate GUIDs из размещенных объектов лота
    guids_to_check = set()
    for obj in lot_objects:
        if not isinstance(obj, dict):
            continue
        for k in ('catalogGuid', 'objectDefGuid', 'guid'):
            cg = obj.get(k)
            if cg and cg > 0:
                guids_to_check.add(cg)

    # Если передан blueprint_file, извлекаем все числовые идентификаторы (varints и uint64)
    # Это позволяет найти CC-обои, CC-полы, CC-заборы, а также вложенные CC-объекты архитектуры
    if blueprint_file and os.path.isfile(blueprint_file):
        try:
            with open(blueprint_file, 'rb') as bf:
                bp_bytes = bf.read()
            for m_var in _VARINT_64_RE.finditer(bp_bytes):
                end_pos = m_var.end()
                start_min = max(m_var.start(), end_pos - 10)
                for p in range(start_min, end_pos - 4):
                    try:
                        val, _ = parse_varint(bp_bytes, p)
                        val64 = val & 0xFFFFFFFFFFFFFFFF
                        if val64 >= 0x100000000:
                            guids_to_check.add(val64)
                    except Exception:
                        pass
        except Exception:
            pass

    matched_mods = {}
    missing_items = []
    duplicate_items = []
    stale_rel_to_remove = set()
    guid_to_files = {}

    def _resolve_full_path(rel_p):
        if not rel_p:
            return None
        if os.path.isabs(rel_p) and os.path.isfile(rel_p):
            return rel_p
        p1 = os.path.join(mods_dir, rel_p)
        if os.path.isfile(p1):
            return p1
        if default_md and os.path.isdir(default_md):
            p2 = os.path.join(default_md, rel_p)
            if os.path.isfile(p2):
                return p2
        return None

    # Поиск установленных модов по bb_index
    if progress_callback:
        progress_callback(78, 'matching_cc', 'Поиск установленного контента CC...')
    hex_list = [f"0x{g:016x}".lower() for g in guids_to_check]
    found_guids = set()

    if hex_list:
        cur = conn.cursor()
        for i in range(0, len(hex_list), 500):
            batch = hex_list[i:i+500]
            placeholders = ','.join('?' for _ in batch)
            cur.execute(f"SELECT instance_hex, rel_path, file_size, sub_name FROM bb_index WHERE instance_hex IN ({placeholders})", batch)
            for row in cur.fetchall():
                rel = row['rel_path']
                full_p = _resolve_full_path(rel)
                if not full_p:
                    stale_rel_to_remove.add(rel)
                    continue

                i_hex = row['instance_hex'].lower()
                try:
                    g_val = int(i_hex, 16)
                    found_guids.add(g_val)
                except Exception:
                    pass

                try:
                    if os.path.isabs(rel):
                        clean_rel = os.path.relpath(full_p, mods_dir).replace('\\', '/')
                    else:
                        clean_rel = rel.replace('\\', '/')
                except Exception:
                    clean_rel = rel.replace('\\', '/')

                guid_to_files.setdefault(i_hex, set()).add(clean_rel)

                sz = row['file_size'] or os.path.getsize(full_p)
                sz_fmt = f"{(sz / (1024 * 1024)):.2f} MB" if sz >= 1024*1024 else f"{max(1, sz // 1024)} KB"

                if clean_rel not in matched_mods:
                    matched_mods[clean_rel] = {
                        'instance': int(i_hex, 16) if i_hex.startswith('0x') else 0,
                        'instanceHex': i_hex,
                        'name': os.path.basename(clean_rel),
                        'modName': os.path.basename(clean_rel),
                        'subModName': row['sub_name'] or 'Build/Buy Object',
                        'usedSubMods': set(),
                        'usedInstances': set(),
                        'isMerged': False,
                        'relPath': clean_rel,
                        'fullPath': full_p,
                        'sizeBytes': sz,
                        'sizeFormatted': sz_fmt,
                        'status': 'found',
                        'statusLabelRu': 'Установлен',
                        'statusLabelEn': 'Installed',
                        'isCustomContent': True,
                        'category': 'Objects',
                        'categoryRu': 'Объект',
                        'categoryEn': 'Object',
                        'duplicateFiles': [],
                        'duplicateSubMods': {},
                    }
                matched_mods[clean_rel]['usedInstances'].add(i_hex)
                if row['sub_name'] and row['sub_name'] != os.path.basename(clean_rel):
                    clean_sub_n = row['sub_name'][:-8] if row['sub_name'].lower().endswith('.package') else row['sub_name']
                    matched_mods[clean_rel]['usedSubMods'].add(clean_sub_n)

    # Проверяем, какие из найденных модов являются merge-паками, и извлекаем точный список используемых под-модов
    for clean_rel, m in matched_mods.items():
        full_p = m.get('fullPath')
        if full_p and os.path.isfile(full_p):
            try:
                pkg = open_package(full_p)
                m_entries = pkg.by_type(0x7FB6AD8A)
                if m_entries:
                    m['isMerged'] = True
                    from ts4.merge import parse_merge_manifest
                    subs = parse_merge_manifest(pkg.read(m_entries[0]))
                    all_sub_names = []
                    sub_key_map = {}
                    for s in subs:
                        raw_sn = s.get('name') or ''
                        clean_sn = raw_sn[:-8] if raw_sn.lower().endswith('.package') else raw_sn
                        all_sub_names.append(clean_sn)
                        for k in s.get('keys', ()):
                            sub_key_map[k[2]] = clean_sn

                    m['allSubMods'] = all_sub_names
                    m['totalSubModsCount'] = len(all_sub_names)

                    for g in guids_to_check:
                        if g in sub_key_map:
                            m['usedSubMods'].add(sub_key_map[g])
            except Exception:
                pass

        if m.get('isMerged'):
            if not m['usedSubMods'] and m.get('subModName') and m['subModName'] != m['name']:
                clean_s = m['subModName'][:-8] if m['subModName'].lower().endswith('.package') else m['subModName']
                m['usedSubMods'].add(clean_s)
            m['usedSubMods'] = sorted(list(m['usedSubMods']))
            m['usedSubModsCount'] = len(m['usedSubMods'])
        else:
            m['usedSubMods'] = []
            m['usedSubModsCount'] = 0

    # Проверяем, содержит ли лот CC
    has_cc_in_lot = bool(lot_is_modded or len(matched_mods) > 0)

    # Ненайденные объекты: только если в лоте действительно есть CC, ищем отсутствующие 64-битные CC GUIDs
    if has_cc_in_lot:
        for obj in lot_objects:
            cg = obj.get('catalogGuid') or obj.get('objectDefGuid')
            if cg and cg in guids_to_check and cg not in found_guids:
                if cg >= 0x100000000:
                    found_guids.add(cg)
                    g_hex = f"0x{cg:016x}"
                    missing_items.append({
                        'instance': cg,
                        'instanceHex': g_hex,
                        'name': f"Объект CC ({g_hex})",
                        'modName': 'Объект CC',
                        'subModName': 'Не найден в папке Mods',
                        'relPath': 'Не установлен / Отсутствует',
                        'fullPath': '',
                        'sizeBytes': 0,
                        'sizeFormatted': '-',
                        'status': 'missing',
                        'statusLabelRu': 'Отсутствует',
                        'statusLabelEn': 'Missing',
                        'isCustomContent': True,
                        'category': 'Objects',
                        'categoryRu': 'Объект',
                        'categoryEn': 'Object'
                    })

        # Если лот помечен как модифицированный (lot_is_modded), но ни один мод не был найден:
        if lot_is_modded and len(matched_mods) == 0 and len(missing_items) == 0:
            missing_items.append({
                'instance': 0,
                'instanceHex': '-',
                'name': 'Custom Content (Пользовательский контент)',
                'modName': 'Custom Content',
                'subModName': 'Файлы CC не найдены в папке Mods',
                'relPath': 'Не установлен / Отсутствует',
                'fullPath': '',
                'sizeBytes': 0,
                'sizeFormatted': '-',
                'status': 'missing',
                'statusLabelRu': 'Отсутствует',
                'statusLabelEn': 'Missing',
                'isCustomContent': True,
                'category': 'Objects',
                'categoryRu': 'Объект',
                'categoryEn': 'Object'
            })

    # Загружаем кэш манифестов всех merge-паков из SQLite для быстрого выявления дубликатов
    cur.execute("SELECT rel_path, sub_names_json FROM bb_merge_manifests WHERE sub_names_json != '[]';")
    merge_manifest_map = {}
    for r in cur.fetchall():
        try:
            merge_manifest_map[r['rel_path']] = json.loads(r['sub_names_json'])
        except Exception:
            pass

    for clean_rel, m in matched_mods.items():
        if m.get('isMerged') and clean_rel not in merge_manifest_map:
            merge_manifest_map[clean_rel] = m.get('allSubMods', [])

    submod_stem_to_merge_packs = {}
    for m_rel, sub_names in merge_manifest_map.items():
        for sn in sub_names:
            clean_sn = sn[:-8] if sn.lower().endswith('.package') else sn
            stem = clean_sn.lower()
            submod_stem_to_merge_packs.setdefault(stem, set()).add((m_rel, clean_sn))

    # Карта базовых имен только для затронутых модов лота (без 20k+ os.path.isfile вызовов)
    needed_stems = set()
    for m in matched_mods.values():
        if m.get('isMerged'):
            for sn in (m['usedSubMods'] if m['usedSubMods'] else m.get('allSubMods', [])):
                needed_stems.add((sn[:-8] if sn.lower().endswith('.package') else sn).lower())
        else:
            needed_stems.add(re.sub(r'\.(package|packageoff)$', '', os.path.basename(m['relPath']).lower(), flags=re.I))

    pkg_basename_map = {}
    if needed_stems:
        all_known_files = set(scanned_map.keys())
        for rel_f in all_known_files:
            fn = os.path.basename(rel_f)
            low = fn.lower()
            if low.endswith(('.package', '.packageoff')):
                stem = re.sub(r'\.(package|packageoff)$', '', low, flags=re.I)
                if stem not in needed_stems:
                    continue
                full_p = _resolve_full_path(rel_f)
                if not full_p:
                    stale_rel_to_remove.add(rel_f)
                    continue
                pkg_basename_map.setdefault(stem, []).append((rel_f, full_p))

    seen_dup_rel = set(k.lower() for k in matched_mods.keys())
    for m in list(matched_mods.values()):
        m_canon = os.path.normcase(os.path.abspath(m['fullPath']))
        conflicting_files = set()

        # 1. Проверка дубликатов для MERGE-ПАКА (под-моды пака vs standalone файлы и другие merge-паки)
        if m.get('isMerged'):
            subs_to_check = m['usedSubMods'] if m['usedSubMods'] else m.get('allSubMods', [])
            for sn in subs_to_check:
                s_stem = (sn[:-8] if sn.lower().endswith('.package') else sn).lower()

                # Проверка: есть ли этот под-мод на диске как отдельный файл .package?
                if s_stem in pkg_basename_map:
                    for cand_rel, cand_full in pkg_basename_map[s_stem]:
                        c_canon = os.path.normcase(os.path.abspath(cand_full))
                        if c_canon != m_canon:
                            conflicting_files.add(cand_rel)
                            m['duplicateSubMods'].setdefault(sn, []).append(cand_rel)
                            norm_d = cand_rel.replace('\\', '/').lower()
                            if norm_d not in seen_dup_rel:
                                seen_dup_rel.add(norm_d)
                                sz = os.path.getsize(cand_full) if os.path.isfile(cand_full) else 0
                                sz_fmt = f"{(sz / (1024 * 1024)):.2f} MB" if sz >= 1024*1024 else f"{max(1, sz // 1024)} KB"
                                duplicate_items.append({
                                    'instance': m['instance'],
                                    'instanceHex': m['instanceHex'],
                                    'name': os.path.basename(cand_rel),
                                    'modName': os.path.basename(cand_rel),
                                    'subModName': f"Дубликат: также в merge паке {os.path.basename(m['relPath'])}",
                                    'relPath': cand_rel,
                                    'fullPath': cand_full,
                                    'sizeBytes': sz,
                                    'sizeFormatted': sz_fmt,
                                    'status': 'duplicate',
                                    'isDuplicate': True,
                                    'statusLabelRu': 'Дубликат',
                                    'statusLabelEn': 'Duplicate',
                                    'isCustomContent': True,
                                    'category': 'Duplicates',
                                    'categoryRu': 'Дубликаты',
                                    'categoryEn': 'Duplicates'
                                })

                # Проверка: есть ли этот под-мод в ДРУГОМ merge-паке?
                if s_stem in submod_stem_to_merge_packs:
                    for other_m_rel, other_sn in submod_stem_to_merge_packs[s_stem]:
                        other_full = _resolve_full_path(other_m_rel)
                        if other_full and os.path.normcase(os.path.abspath(other_full)) != m_canon:
                            conflicting_files.add(other_m_rel)
                            m['duplicateSubMods'].setdefault(sn, []).append(other_m_rel)
                            norm_d = other_m_rel.replace('\\', '/').lower()
                            if norm_d not in seen_dup_rel:
                                seen_dup_rel.add(norm_d)
                                sz = os.path.getsize(other_full) if os.path.isfile(other_full) else 0
                                sz_fmt = f"{(sz / (1024 * 1024)):.2f} MB" if sz >= 1024*1024 else f"{max(1, sz // 1024)} KB"
                                duplicate_items.append({
                                    'instance': m['instance'],
                                    'instanceHex': m['instanceHex'],
                                    'name': os.path.basename(other_m_rel),
                                    'modName': os.path.basename(other_m_rel),
                                    'subModName': f"Конфликт: под-мод «{sn}» также в этом merge паке",
                                    'relPath': other_m_rel,
                                    'fullPath': other_full,
                                    'sizeBytes': sz,
                                    'sizeFormatted': sz_fmt,
                                    'status': 'duplicate',
                                    'isDuplicate': True,
                                    'statusLabelRu': 'Дубликат',
                                    'statusLabelEn': 'Duplicate',
                                    'isCustomContent': True,
                                    'category': 'Duplicates',
                                    'categoryRu': 'Дубликаты',
                                    'categoryEn': 'Duplicates'
                                })

        # 2. Проверка дубликатов для STANDALONE мода (не упакован ли он внутрь merge-пака)
        else:
            pkg_stem = re.sub(r'\.(package|packageoff)$', '', os.path.basename(m['relPath']).lower(), flags=re.I)
            if pkg_stem in submod_stem_to_merge_packs:
                for m_rel, s_name in submod_stem_to_merge_packs[pkg_stem]:
                    m_full = _resolve_full_path(m_rel)
                    if m_full and os.path.normcase(os.path.abspath(m_full)) != m_canon:
                        conflicting_files.add(m_rel)
                        norm_d = m_rel.replace('\\', '/').lower()
                        if norm_d not in seen_dup_rel:
                            seen_dup_rel.add(norm_d)
                            sz = os.path.getsize(m_full) if os.path.isfile(m_full) else 0
                            sz_fmt = f"{(sz / (1024 * 1024)):.2f} MB" if sz >= 1024*1024 else f"{max(1, sz // 1024)} KB"
                            duplicate_items.append({
                                'instance': m['instance'],
                                'instanceHex': m['instanceHex'],
                                'name': os.path.basename(m_rel),
                                'modName': os.path.basename(m_rel),
                                'subModName': f"Merge пак содержит «{os.path.basename(m['relPath'])}»",
                                'relPath': m_rel,
                                'fullPath': m_full,
                                'sizeBytes': sz,
                                'sizeFormatted': sz_fmt,
                                'status': 'duplicate',
                                'isDuplicate': True,
                                'statusLabelRu': 'Дубликат',
                                'statusLabelEn': 'Duplicate',
                                'isCustomContent': True,
                                'category': 'Duplicates',
                                'categoryRu': 'Дубликаты',
                                'categoryEn': 'Duplicates'
                            })

            # Обычные дубликаты одиночных файлов
            candidates = pkg_basename_map.get(pkg_stem, [])
            for cand_rel, cand_full in candidates:
                c_canon = os.path.normcase(os.path.abspath(cand_full))
                if c_canon != m_canon:
                    conflicting_files.add(cand_rel)
                    norm_d = cand_rel.replace('\\', '/').lower()
                    if norm_d not in seen_dup_rel:
                        seen_dup_rel.add(norm_d)
                        sz = os.path.getsize(cand_full) if os.path.isfile(cand_full) else 0
                        sz_fmt = f"{(sz / (1024 * 1024)):.2f} MB" if sz >= 1024*1024 else f"{max(1, sz // 1024)} KB"
                        duplicate_items.append({
                            'instance': m['instance'],
                            'instanceHex': m['instanceHex'],
                            'name': os.path.basename(cand_rel),
                            'modName': os.path.basename(cand_rel),
                            'subModName': 'Дубликат / Конфликт',
                            'relPath': cand_rel,
                            'fullPath': cand_full,
                            'sizeBytes': sz,
                            'sizeFormatted': sz_fmt,
                            'status': 'duplicate',
                            'isDuplicate': True,
                            'statusLabelRu': 'Дубликат',
                            'statusLabelEn': 'Duplicate',
                            'isCustomContent': True,
                            'category': 'Duplicates',
                            'categoryRu': 'Дубликаты',
                            'categoryEn': 'Duplicates'
                        })

        # 3. Проверка дубликатов по конкретным GUID ресурсов
        for inst_h in m.get('usedInstances', []):
            if len(guid_to_files.get(inst_h, [])) > 1:
                for other_rel in guid_to_files[inst_h]:
                    o_full = _resolve_full_path(other_rel)
                    if o_full and os.path.normcase(os.path.abspath(o_full)) != m_canon:
                        conflicting_files.add(other_rel)
                        norm_d = other_rel.replace('\\', '/').lower()
                        if norm_d not in seen_dup_rel:
                            seen_dup_rel.add(norm_d)
                            sz = os.path.getsize(o_full) if os.path.isfile(o_full) else 0
                            sz_fmt = f"{(sz / (1024 * 1024)):.2f} MB" if sz >= 1024*1024 else f"{max(1, sz // 1024)} KB"
                            duplicate_items.append({
                                'instance': m['instance'],
                                'instanceHex': inst_h,
                                'name': os.path.basename(other_rel),
                                'modName': os.path.basename(other_rel),
                                'subModName': 'Дубликат по ID ресурса',
                                'relPath': other_rel,
                                'fullPath': o_full,
                                'sizeBytes': sz,
                                'sizeFormatted': sz_fmt,
                                'status': 'duplicate',
                                'isDuplicate': True,
                                'statusLabelRu': 'Дубликат',
                                'statusLabelEn': 'Duplicate',
                                'isCustomContent': True,
                                'category': 'Duplicates',
                                'categoryRu': 'Дубликаты',
                                'categoryEn': 'Duplicates'
                            })

        if conflicting_files:
            m['isDuplicate'] = True
            m['duplicateFiles'] = sorted(list(conflicting_files))

    # Преобразуем множества в списки для безопасной JSON-сериализации
    for m in matched_mods.values():
        if isinstance(m.get('usedInstances'), (set, list)):
            m['usedInstances'] = sorted(list(str(x) for x in m['usedInstances']))
        if isinstance(m.get('usedSubMods'), (set, list)):
            m['usedSubMods'] = sorted(list(str(x) for x in m['usedSubMods']))

    if stale_rel_to_remove:
        try:
            with cache_db._write_lock:
                with conn:
                    for s_rel in stale_rel_to_remove:
                        s_norm = s_rel.replace('\\', '/')
                        conn.execute("DELETE FROM bb_index WHERE rel_path = ? OR rel_path = ?;", (s_rel, s_norm))
                        conn.execute("DELETE FROM bb_scanned_files WHERE rel_path = ? OR rel_path = ?;", (s_rel, s_norm))
                        conn.execute("DELETE FROM bb_merge_manifests WHERE rel_path = ? OR rel_path = ?;", (s_rel, s_norm))
        except Exception:
            pass

    installed_list = sorted(list(matched_mods.values()), key=lambda x: x['name'].lower())
    all_list = installed_list + duplicate_items + missing_items
    dup_count = len(duplicate_items) + sum(1 for m in installed_list if m.get('isDuplicate'))

    return {
        'all': all_list,
        'installed': installed_list,
        'missing': missing_items,
        'duplicates': duplicate_items,
        'counts': {
            'all': len(all_list),
            'installed': len(installed_list),
            'missing': len(missing_items),
            'duplicates': dup_count
        }
    }


def classify_lot_gallery_images(raw_images, lot_name, gfi=None, effective_inst='', is_room=False):
    """
    Классифицирует и строго упорядочивает изображения лота:
    1. Главное фото (0x00000002!) с названием лота/дома (или room preview)
    2. Вид участка (0x00000003!) с названием 'Лот' / 'Lot'
    3. Подвалы (если есть, X < gfi при gfi > 1) с названием 'Подвал' / 'Basement'
    4. Этажи ('Этаж 1', 'Этаж 2'...)
    5. Прочие ракурсы
    """
    front_entry = None
    lot_entry = None
    floor_entries = []
    other_entries = []

    for img_item in raw_images:
        if isinstance(img_item, dict):
            p = img_item.get('path') or img_item.get('filename') or ''
            fname = img_item.get('filename') or os.path.basename(p)
        else:
            p = str(img_item)
            fname = os.path.basename(p)

        low = fname.lower()
        if '0x00000002!' in low:
            front_entry = (p, fname)
        elif '0x00000003!' in low:
            lot_entry = (p, fname)
        else:
            prefix = low.split('!')[0] if '!' in low else ''
            try:
                val = int(prefix, 16)
                if (val & 0xFF) == 3:
                    x_idx = val >> 8
                    floor_entries.append((x_idx, p, fname))
                else:
                    other_entries.append((p, fname))
            except Exception:
                other_entries.append((p, fname))

    floor_entries.sort(key=lambda item: item[0])
    gallery_images = []

    # Главное фото участка: используем полноразмерное качественное фото 0x00000003!
    # с названием участка. Низкокачественная миниатюра 0x00000002! исключается из галереи.
    house_title = lot_name or ('Комната' if is_room else 'Главный вид')
    house_title_en = lot_name or ('Room' if is_room else 'Front View')

    main_entry = lot_entry or front_entry
    if main_entry:
        p, fname = main_entry
        gallery_images.append({
            'filename': fname,
            'path': p,
            'url': f"/api/tray/image?path=__tray_lots__/{effective_inst}&file={fname}",
            'isFront': True,
            'isLotOverview': False,
            'isFloorPlan': False,
            'labelRu': house_title,
            'labelEn': house_title_en,
            'orderKey': 0
        })

    if is_room:
        for idx, (x_idx, p, fname) in enumerate(floor_entries):
            gallery_images.append({
                'filename': fname,
                'path': p,
                'url': f"/api/tray/image?path=__tray_lots__/{effective_inst}&file={fname}",
                'isFront': False,
                'isLotOverview': False,
                'isFloorPlan': False,
                'labelRu': f'Вид {idx + 2}',
                'labelEn': f'View {idx + 2}',
                'orderKey': 10 + idx
            })
    else:
        # В The Sims 4 Tray:
        # - x_idx == 1 (файл 0x00000103!) ВСЕГДА является вторичным внешним ракурсом участка (аксонометрия дома)
        # - Реальные поэтажные планы и срезы уровней начинаются строго с x_idx >= 2
        # - groundFloorIndex (gfi) по умолчанию равен 2 (уровень 0 / 1-й этаж). Если gfi < 2 или отсутствует, дефолт 2.
        # - Подвалом является уровень x_idx ТОЛЬКО если 2 <= x_idx < gfi_val (при gfi_val >= 3)
        gfi_val = gfi if (isinstance(gfi, int) and gfi >= 2) else 2

        persp_entry = None
        real_floor_entries = []
        for x_idx, p, fname in floor_entries:
            if x_idx == 1:
                persp_entry = (x_idx, p, fname)
            elif x_idx >= 2:
                real_floor_entries.append((x_idx, p, fname))
            else:
                other_entries.append((p, fname))

        # Добавляем внешний ракурс 0x00000103!
        if persp_entry:
            _, p, fname = persp_entry
            gallery_images.append({
                'filename': fname,
                'path': p,
                'url': f"/api/tray/image?path=__tray_lots__/{effective_inst}&file={fname}",
                'isFront': False,
                'isLotOverview': False,
                'isFloorPlan': False,
                'isPerspective': True,
                'labelRu': 'Ракурс',
                'labelEn': 'Perspective',
                'orderKey': 1
            })

        # Подвалы: x_idx в диапазоне [2, gfi_val - 1]
        basement_entries = [e for e in real_floor_entries if e[0] < gfi_val]
        num_basements = len(basement_entries)

        for x_idx, p, fname in real_floor_entries:
            if x_idx < gfi_val:
                b_depth = gfi_val - x_idx
                if num_basements == 1:
                    b_ru = 'Подвал'
                    b_en = 'Basement'
                else:
                    b_ru = f'Подвал {b_depth}'
                    b_en = f'Basement {b_depth}'
                gallery_images.append({
                    'filename': fname,
                    'path': p,
                    'url': f"/api/tray/image?path=__tray_lots__/{effective_inst}&file={fname}",
                    'isFront': False,
                    'isLotOverview': False,
                    'isBasement': True,
                    'isFloorPlan': True,
                    'basementNumber': b_depth if num_basements > 1 else 1,
                    'labelRu': b_ru,
                    'labelEn': b_en,
                    'orderKey': 5 + x_idx
                })
            else:
                fl_num = x_idx - gfi_val + 1
                gallery_images.append({
                    'filename': fname,
                    'path': p,
                    'url': f"/api/tray/image?path=__tray_lots__/{effective_inst}&file={fname}",
                    'isFront': False,
                    'isLotOverview': False,
                    'isFloorPlan': True,
                    'floorNumber': fl_num,
                    'labelRu': f'Этаж {fl_num}',
                    'labelEn': f'Floor {fl_num}',
                    'orderKey': 20 + fl_num
                })

    # 4. Прочие ракурсы
    for p, fname in other_entries:
        gallery_images.append({
            'filename': fname,
            'path': p,
            'url': f"/api/tray/image?path=__tray_lots__/{effective_inst}&file={fname}",
            'isFront': False,
            'isLotOverview': False,
            'isFloorPlan': False,
            'labelRu': 'Ракурс',
            'labelEn': 'Perspective',
            'orderKey': 100
        })

    return gallery_images


def get_lot_full_data(lot_dir, mods_dir=None, instance_hex=None, skip_cc=False):
    """
    Полный сбор всех данных лота/комнаты для модального окна лота.
    Использует кэш lot_full_cache для мгновенного открытия.
    Возвращает:
      метаданные, галерею всех .bpi/.rmi, поэтажные планы,
      3D-объекты и координаты для Three.js, сопоставленные моды CC и DLC паки.
    """
    f_info = find_lot_in_dir(lot_dir, instance_hex=instance_hex)
    if not f_info:
        return None

    trayitem_path = f_info.get('trayitem')
    bp_path = f_info.get('blueprint')
    room_path = f_info.get('room')
    effective_inst = instance_hex or f_info.get('instanceHex') or ''

    # Progress tracking keys
    progress_keys = set()
    for ih in (instance_hex, effective_inst):
        if ih:
            s_ih = str(ih).lower().strip()
            progress_keys.add(s_ih)
            progress_keys.add(f"__tray_lots__/{s_ih}")
            if s_ih.startswith('0x'):
                progress_keys.add(s_ih[2:])
                progress_keys.add(f"__tray_lots__/{s_ih[2:]}")
            else:
                progress_keys.add(f"0x{s_ih}")
                progress_keys.add(f"__tray_lots__/0x{s_ih}")
    if lot_dir:
        norm_dir = lot_dir.lower().replace('\\', '/').rstrip('/')
        progress_keys.add(norm_dir)
        progress_keys.add(os.path.basename(norm_dir))

    def _report_progress(pct, stage, detail=''):
        for pk in progress_keys:
            update_lot_load_progress(pk, pct, stage, detail)

    _report_progress(5, 'reading_files', 'Чтение файлов участка...')

    ti_mtime = 0
    check_file = trayitem_path or bp_path or room_path
    if check_file and os.path.isfile(check_file):
        try:
            ti_mtime = os.path.getmtime(check_file)
        except OSError:
            ti_mtime = 0

    # Проверка SQLite кэша
    if effective_inst and ti_mtime > 0:
        cached_data = cache_db.get_lot_full_cache(effective_inst, ti_mtime, current_mods_dir=mods_dir)
        if cached_data:
            if cached_data.get('description'):
                cached_data['description'] = re.sub(r'(?<=\S)#(?=\w)', r' #', cached_data['description'])
            raw_imgs = f_info.get('bpi') or f_info.get('rmi') or cached_data.get('images') or []
            lot_nm = cached_data.get('name') or os.path.basename(lot_dir)
            gfi = cached_data.get('groundFloorIndex')
            cached_data['images'] = classify_lot_gallery_images(raw_imgs, lot_nm, gfi=gfi, effective_inst=effective_inst, is_room=cached_data.get('isRoom', False))

            # Если в кэше cc отсутствует или ccCount == 0, перепроверяем актуальное состояние CC
            if not cached_data.get('cc') or cached_data.get('ccCount', 0) == 0:
                blueprint_file = bp_path or room_path
                lot_objects = parse_blueprint(blueprint_file) if blueprint_file else []
                cc_data = match_lot_cc(lot_objects, mods_dir=mods_dir, lot_is_modded=cached_data.get('isModded', False), blueprint_file=blueprint_file)
                if cc_data['counts']['all'] > 0:
                    cached_data['lotObjects'] = lot_objects
                    cached_data['objectsCount'] = len(lot_objects)
                    cached_data['isModded'] = True
                    cached_data['cc'] = cc_data
                    cached_data['ccMods'] = cc_data.get('all', [])
                    cached_data['ccCount'] = cc_data['counts']['all']
                    cached_data['installedCcCount'] = cc_data['counts']['installed']
                    cached_data['missingCcCount'] = cc_data['counts']['missing']
                    cached_data['duplicateCcCount'] = cc_data['counts']['duplicates']
                    try:
                        cache_db.save_lot_full_cache(effective_inst, ti_mtime, cached_data, current_mods_dir=mods_dir)
                    except Exception:
                        pass

            # Обогащаем lotObjects информацией о CC для 3D вьювера
            if cached_data.get('lotObjects') and cached_data.get('cc'):
                cc_inst_map = {}
                for m in cached_data['cc'].get('installed', []):
                    for u in m.get('usedInstances', []):
                        u_clean = str(u).lower()
                        if not u_clean.startswith('0x'):
                            try:
                                u_clean = f"0x{int(u_clean):016x}"
                            except Exception:
                                pass
                        cc_inst_map[u_clean] = m
                for obj in cached_data['lotObjects']:
                    if 'isCustomContent' not in obj:
                        cat_hex = (obj.get('catalogGuidHex') or '').lower()
                        obj_hex = (obj.get('objectDefGuidHex') or '').lower()
                        guid_hex = (obj.get('guidHex') or '').lower()
                        cc_item = cc_inst_map.get(cat_hex) or cc_inst_map.get(obj_hex) or cc_inst_map.get(guid_hex)
                        if cc_item:
                            obj['isCustomContent'] = True
                            obj['relPath'] = cc_item.get('relPath', '')
                            obj['modName'] = cc_item.get('modName', '')
                            obj['subModName'] = cc_item.get('subModName', '')
                            obj['category'] = cc_item.get('category', 'Objects')
                            obj['instanceHex'] = cat_hex or obj_hex or cc_item.get('instanceHex', '')
                        else:
                            obj['isCustomContent'] = False

            _report_progress(100, 'done', 'Загрузка завершена')
            cached_data['ccLoading'] = False
            return cached_data

    _report_progress(15, 'parsing_manifest', 'Разбор манифеста и свойств участка...')
    meta = parse_trayitem(trayitem_path) if trayitem_path else None
    if not meta:
        meta = {
            'householdId': 0,
            'lotId': 0,
            'name': os.path.basename(lot_dir),
            'description': '',
            'creator': '',
            'createdDate': '',
            'createdTimestamp': int(ti_mtime),
            'price': 0,
            'architectureValue': 0,
            'sizeX': 0,
            'sizeZ': 0,
            'numBedrooms': 0,
            'bedrooms': 0,
            'numBathrooms': 0,
            'bathrooms': 0,
            'venueTypeId': 0,
            'venueNameRu': 'Комната' if f_info.get('isRoom') else 'Жилой дом',
            'venueNameEn': 'Room' if f_info.get('isRoom') else 'Residential',
            'venueIcon': '🚪' if f_info.get('isRoom') else '🏠',
            'isLot': True,
            'isRoom': f_info.get('isRoom', False),
            'isModded': False,
            'packs': [],
            'tags': []
        }

    # Сбор и классификация изображений (.bpi или .rmi)
    raw_images = f_info['bpi'] if f_info['bpi'] else f_info['rmi']
    lot_nm = meta.get('name') or os.path.basename(lot_dir)
    gfi = meta.get('groundFloorIndex')
    gallery_images = classify_lot_gallery_images(raw_images, lot_nm, gfi=gfi, effective_inst=effective_inst, is_room=f_info.get('isRoom', False))
    floor_plans = [img for img in gallery_images if img.get('isFloorPlan')]

    # Разбор 3D объектов из .blueprint или .room
    _report_progress(25, 'parsing_blueprint', 'Чтение плана и 3D-моделей (.blueprint)...')
    blueprint_file = bp_path or room_path
    lot_objects = parse_blueprint(blueprint_file) if blueprint_file else []
    wall_points = parse_blueprint_geometry(blueprint_file) if blueprint_file else []

    # Сопоставление модов CC (Этап 2) либо мгновенный возврат без CC при skip_cc=True (Этап 1)
    if skip_cc:
        _report_progress(30, 'matching_cc', 'Предварительный просмотр загружен, сопоставление CC...')
        cc_data = {
            'all': [],
            'installed': [],
            'missing': [],
            'duplicates': [],
            'counts': {'all': 0, 'installed': 0, 'missing': 0, 'duplicates': 0}
        }
    else:
        _report_progress(40, 'matching_cc', f'Объектов на участке: {len(lot_objects)}. Сопоставление CC...')
        cc_data = match_lot_cc(lot_objects, mods_dir=mods_dir, lot_is_modded=meta.get('isModded', False), blueprint_file=blueprint_file, progress_callback=_report_progress)
        _report_progress(92, 'enriching_objects', 'Подготовка 3D-моделей и галереи...')
    # Обогащаем lot_objects информацией о CC для 3D вьювера
    cc_inst_map = {}
    for m in cc_data.get('installed', []):
        for u in m.get('usedInstances', []):
            u_clean = str(u).lower()
            if not u_clean.startswith('0x'):
                try:
                    u_clean = f"0x{int(u_clean):016x}"
                except Exception:
                    pass
            cc_inst_map[u_clean] = m

    for obj in lot_objects:
        cat_hex = (obj.get('catalogGuidHex') or '').lower()
        obj_hex = (obj.get('objectDefGuidHex') or '').lower()
        guid_hex = (obj.get('guidHex') or '').lower()
        cc_item = cc_inst_map.get(cat_hex) or cc_inst_map.get(obj_hex) or cc_inst_map.get(guid_hex)
        if cc_item:
            obj['isCustomContent'] = True
            obj['relPath'] = cc_item.get('relPath', '')
            obj['modName'] = cc_item.get('modName', '')
            obj['subModName'] = cc_item.get('subModName', '')
            obj['category'] = cc_item.get('category', 'Objects')
            obj['instanceHex'] = cat_hex or obj_hex or cc_item.get('instanceHex', '')
        else:
            obj['isCustomContent'] = False

    price_val = meta.get('price', 0)
    price_fmt = f"§ {price_val:,}".replace(',', ' ') if price_val else "§ 0"
    arch_val = meta.get('architectureValue', 0)
    arch_fmt = f"§ {arch_val:,}".replace(',', ' ') if arch_val else "§ 0"

    venue_ru = meta.get('venueNameRu') or ('Комната' if f_info.get('isRoom') else 'Жилой дом')
    venue_en = meta.get('venueNameEn') or ('Room' if f_info.get('isRoom') else 'Residential')
    venue_icon = meta.get('venueIcon') or ('🚪' if f_info.get('isRoom') else '🏠')

    result_data = {
        'name': meta.get('name') or os.path.basename(lot_dir),
        'lotId': meta.get('lotId', 0),
        'lotIdHex': f"0x{effective_inst}",
        'instanceHex': effective_inst,
        'folderPath': f_info.get('folder', ''),
        'relPath': f"__tray_lots__/{effective_inst}",
        'description': re.sub(r'(?<=\S)#(?=\w)', r' #', meta.get('description', '')) if meta.get('description') else '',
        'tags': meta.get('tags', []),
        'creator': meta.get('creator', ''),
        'author': meta.get('creator', ''),
        'createdDate': meta.get('createdDate') or (datetime.fromtimestamp(ti_mtime).strftime('%Y-%m-%d %H:%M') if ti_mtime else ''),
        'createdTimestamp': meta.get('createdTimestamp') or int(ti_mtime),
        'mtime': ti_mtime,
        'isLot': True,
        'isRoom': meta.get('isRoom', False) or f_info.get('isRoom', False),
        'sizeX': meta.get('sizeX', 0),
        'sizeZ': meta.get('sizeZ', 0),
        'dimensions': f"{meta.get('sizeX', 0)} × {meta.get('sizeZ', 0)}" if meta.get('sizeX') else '',
        'price': price_val,
        'priceFormatted': price_fmt,
        'architectureValue': arch_val,
        'architectureValueFormatted': arch_fmt,
        'numBedrooms': meta.get('numBedrooms', 0),
        'bedrooms': meta.get('numBedrooms', 0),
        'numBathrooms': meta.get('numBathrooms', 0),
        'bathrooms': meta.get('numBathrooms', 0),
        'groundFloorIndex': meta.get('groundFloorIndex', 0),
        'venueTypeId': meta.get('venueTypeId', 0),
        'venueNameRu': venue_ru,
        'venueNameEn': venue_en,
        'venueIcon': venue_icon,
        'isModded': meta.get('isModded', False) or (cc_data['counts']['all'] > 0),
        'packs': meta.get('packs', []),
        'dlcPacks': meta.get('packs', []),
        'images': gallery_images,
        'floorPlans': floor_plans,
        'lotObjects': lot_objects,
        'wallPoints': wall_points,
        'objectsCount': len(lot_objects),
        'cc': cc_data,
        'ccMods': cc_data.get('all', []),
        'ccCount': cc_data['counts']['all'],
        'installedCcCount': cc_data['counts']['installed'],
        'missingCcCount': cc_data['counts']['missing'],
        'duplicateCcCount': cc_data['counts']['duplicates'],
        'ccLoading': bool(skip_cc),
    }

    # Сохраняем в кэш SQLite только полные данные (с CC)
    if not skip_cc and effective_inst and ti_mtime > 0:
        try:
            cache_db.save_lot_full_cache(effective_inst, ti_mtime, result_data, current_mods_dir=mods_dir)
        except Exception:
            pass

    if not skip_cc:
        _report_progress(100, 'done', 'Загрузка завершена')
    return result_data


def export_lot_zip(lot_dir, mods_dir, instance_hex, out_zip_path, include_mods=False, selected_mod_paths=None, progress_callback=None):
    """
    Экспортирует лот в ZIP-архив (.trayitem, .blueprint, .bpi, .room, .rmi + папка Mods/ при include_mods=True).
    """
    import zipfile
    import time

    f_info = find_lot_in_dir(lot_dir, instance_hex=instance_hex)
    if not f_info:
        return {'success': False, 'error': 'Файлы лота не найдены'}

    tray_files = get_lot_exact_files(lot_dir, instance_hex=instance_hex)
    if not tray_files:
        return {'success': False, 'error': 'Файлы лота не найдены'}

    os.makedirs(os.path.dirname(os.path.abspath(out_zip_path)), exist_ok=True)

    mods_to_pack = []
    if include_mods and mods_dir:
        full_data = get_lot_full_data(lot_dir, mods_dir=mods_dir, instance_hex=instance_hex)
        if full_data and full_data.get('cc'):
            all_installed = full_data['cc'].get('installed', [])
            if selected_mod_paths is not None:
                sel_set = set(p.replace('\\', '/') for p in selected_mod_paths)
                mods_to_pack = [m for m in all_installed if m['relPath'] in sel_set or m['fullPath'] in sel_set]
            else:
                mods_to_pack = all_installed

    start_time = time.time()
    with zipfile.ZipFile(out_zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
        for tf in tray_files:
            fname = os.path.basename(tf)
            arcname = f"Tray/{fname}" if include_mods else fname
            zf.write(tf, arcname)

        if include_mods and mods_to_pack:
            for m in mods_to_pack:
                fp = m.get('fullPath')
                if fp and os.path.isfile(fp):
                    rel = m.get('relPath') or os.path.basename(fp)
                    zf.write(fp, f"Mods/{rel}")

    elapsed = round(time.time() - start_time, 2)
    return {
        'success': True,
        'outPath': out_zip_path,
        'trayFilesCount': len(tray_files),
        'modsCount': len(mods_to_pack),
        'elapsed': elapsed
    }


def delete_lot_files(lot_dir, instance_hex=None):
    """
    Удаляет все связанные файлы лота (через send2trash, если доступно).
    Также удаляет запись из кэша SQLite.
    """
    exact_files = get_lot_exact_files(lot_dir, instance_hex=instance_hex)
    if not exact_files:
        return {'success': False, 'error': 'Файлы лота не найдены', 'deletedCount': 0}

    deleted = []
    errors = []

    try:
        import send2trash
        use_trash = True
    except ImportError:
        use_trash = False

    for fp in exact_files:
        try:
            if os.path.isfile(fp):
                if use_trash:
                    send2trash.send2trash(fp)
                else:
                    os.remove(fp)
                deleted.append(os.path.basename(fp))
        except Exception as e:
            errors.append(f"{os.path.basename(fp)}: {e}")

    if instance_hex:
        from ts4 import cache_db
        cache_db.delete_lot_full_cache(instance_hex)
        cache_db.delete_tray_cache_item(f"lot_{instance_hex.lower().replace('0x', '')}")

    if deleted:
        invalidate_tray_cache()

    return {
        'success': len(deleted) > 0,
        'deletedCount': len(deleted),
        'deletedFiles': deleted,
        'errors': errors
    }


def get_lot_cc_mods(lot_dir, mods_dir=None, instance_hex=None):
    """
    Возвращает список установленных CC-модов, используемых на участке.
    """
    full_data = get_lot_full_data(lot_dir, mods_dir=mods_dir, instance_hex=instance_hex)
    if not full_data or not full_data.get('cc'):
        return []
    return full_data['cc'].get('installed', [])


def encode_varint(val):
    out = bytearray()
    while True:
        b = val & 0x7F
        val >>= 7
        if val:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def encode_string_field(field_num, text):
    tag = (field_num << 3) | 2
    b_text = text.encode('utf-8')
    return encode_varint(tag) + encode_varint(len(b_text)) + b_text


def update_trayitem_name_desc_bytes(data, new_name, new_desc):
    """
    Безопасно пересобирает бинарный файл .trayitem, обновляя только имя (tag 4)
    и описание (tag 5), оставляя все остальные поля и структуру нетронутыми.
    """
    if len(data) < 8:
        raise ValueError('Invalid trayitem data length')
    header_magic = data[0:4]
    proto_size = struct.unpack('<I', data[4:8])[0]
    proto_data = data[8:8+proto_size]
    trailing = data[8+proto_size:]

    pos = 0
    end = len(proto_data)
    out_pieces = []
    has_name = False
    has_desc = False

    while pos < end:
        start_pos = pos
        tag, pos = parse_varint(proto_data, pos)
        field_num = tag >> 3
        wire_type = tag & 0x7

        if wire_type == 0:
            _, pos = parse_varint(proto_data, pos)
            out_pieces.append(proto_data[start_pos:pos])
        elif wire_type == 1:
            pos += 8
            out_pieces.append(proto_data[start_pos:pos])
        elif wire_type == 2:
            length, pos = parse_varint(proto_data, pos)
            pos += length
            if field_num == 4:
                out_pieces.append(encode_string_field(4, new_name))
                has_name = True
            elif field_num == 5:
                out_pieces.append(encode_string_field(5, new_desc))
                has_desc = True
            else:
                out_pieces.append(proto_data[start_pos:pos])
        elif wire_type == 5:
            pos += 4
            out_pieces.append(proto_data[start_pos:pos])
        elif wire_type == 3:
            depth = 1
            while pos < end and depth > 0:
                gtag, pos = parse_varint(proto_data, pos)
                gwt = gtag & 0x7
                if gwt == 0:
                    _, pos = parse_varint(proto_data, pos)
                elif gwt == 1:
                    pos += 8
                elif gwt == 2:
                    glen, pos = parse_varint(proto_data, pos)
                    pos += glen
                elif gwt == 3:
                    depth += 1
                elif gwt == 4:
                    depth -= 1
                elif gwt == 5:
                    pos += 4
            out_pieces.append(proto_data[start_pos:pos])
        else:
            out_pieces.append(proto_data[start_pos:])
            break

    if not has_name and new_name:
        out_pieces.append(encode_string_field(4, new_name))
    if not has_desc and new_desc:
        out_pieces.append(encode_string_field(5, new_desc))

    new_proto = b''.join(out_pieces)
    new_header = header_magic + struct.pack('<I', len(new_proto))
    return new_header + new_proto + trailing


def replace_tray_thumbnail(target_dir, instance_hex=None, image_data=None, item_type='household'):
    """
    Заменяет основное превью (.hhi для семьи, .bpi/.rmi для лота/комнаты)
    на переданное изображение (bytes или base64).
    Автоматически конвертирует в оптимизированный JPEG, шифрует при необходимости,
    обновляет кэш миниатюр.
    """
    if not target_dir or not os.path.isdir(target_dir):
        return {'success': False, 'error': 'Каталог не найден'}
    if not image_data:
        return {'success': False, 'error': 'Данные изображения не переданы'}

    # 1. Раскодировать переданное изображение (base64 или raw bytes)
    try:
        if isinstance(image_data, str):
            clean_b64 = image_data
            if ',' in clean_b64:
                clean_b64 = clean_b64.split(',', 1)[1]
            raw_bytes = base64.b64decode(clean_b64)
        elif isinstance(image_data, (bytes, bytearray)):
            raw_bytes = bytes(image_data)
        else:
            return {'success': False, 'error': 'Неверный формат изображения'}
    except Exception as e:
        return {'success': False, 'error': f'Ошибка декодирования base64: {e}'}

    # 2. Обработать и конвертировать через PIL в JPEG
    try:
        from PIL import Image, ImageOps
        import io
        with Image.open(io.BytesIO(raw_bytes)) as pimg:
            try:
                pimg = ImageOps.exif_transpose(pimg)
            except Exception:
                pass
            if pimg.mode in ('RGBA', 'LA') or 'transparency' in pimg.info:
                rgba = pimg.convert('RGBA')
                bg = Image.new('RGB', rgba.size, (16, 22, 36))
                bg.paste(rgba, (0, 0), rgba.getchannel('A'))
                im = bg
            else:
                im = pimg.convert('RGB')
            out_buf = io.BytesIO()
            im.save(out_buf, 'JPEG', quality=92, optimize=True)
            jpeg_bytes = out_buf.getvalue()
            img_width, img_height = im.size
    except Exception as e:
        return {'success': False, 'error': f'Ошибка обработки изображения: {e}'}

    # 3. Найти целевые файлы превью в target_dir
    # Для лотов/комнат Sims 4 хранит как миниатюру 0x00000002! (карточка), так и главное фото 0x00000003! (галерея).
    target_files = []
    inst_clean = (instance_hex or '').lower().replace('0x', '')
    if item_type == 'household':
        f_info = find_household_in_dir(target_dir, instance_hex=inst_clean)
        if f_info and f_info.get('hhi'):
            target_files.extend(f_info['hhi'])
        elif inst_clean:
            target_files.append(os.path.join(target_dir, f"0x00000002!0x{inst_clean}.hhi"))
            target_files.append(os.path.join(target_dir, f"0x00000003!0x{inst_clean}.hhi"))
    else:
        lot_info = find_lot_in_dir(target_dir, instance_hex=inst_clean)
        if lot_info:
            all_imgs = lot_info.get('bpi') or lot_info.get('rmi') or []
            for img_path in all_imgs:
                bn = os.path.basename(img_path).lower()
                if '0x00000002!' in bn or '0x00000003!' in bn:
                    target_files.append(img_path)
            if not target_files and all_imgs:
                target_files.append(all_imgs[0])
        if not target_files and inst_clean:
            ext = 'rmi' if item_type == 'room' else 'bpi'
            target_files.append(os.path.join(target_dir, f"0x00000002!0x{inst_clean}.{ext}"))

    if not target_files:
        return {'success': False, 'error': 'Не удалось определить целевой файл превью (.hhi или .bpi)'}

    # 4-6. Сформировать заголовок, зашифровать payload, записать на диск и очистить кэш миниатюр
    key_len = len(TRAY_XOR_KEY)
    key_repeat = (TRAY_XOR_KEY * ((len(jpeg_bytes) // key_len) + 1))[:len(jpeg_bytes)]
    encrypted_payload = (int.from_bytes(jpeg_bytes, 'little') ^ int.from_bytes(key_repeat, 'little')).to_bytes(len(jpeg_bytes), 'little')
    cache_dir = os.path.join(CACHE_ROOT, 'thumb')
    last_size = 0

    for tf in target_files:
        magic_val = 0x3c0e789b4824fc8e
        type_val = 2
        is_raw_jpeg = False
        if os.path.isfile(tf):
            try:
                with open(tf, 'rb') as f_orig:
                    orig_data = f_orig.read(24)
                if orig_data.startswith(b'\xff\xd8\xff'):
                    is_raw_jpeg = True
                elif len(orig_data) == 24:
                    _orig_len, magic_val, type_val = struct.unpack('<QQQ', orig_data)
            except Exception:
                pass

        if is_raw_jpeg:
            file_content = jpeg_bytes
        else:
            header = struct.pack('<QQQ', len(jpeg_bytes), magic_val, type_val)
            file_content = header + encrypted_payload
        last_size = len(file_content)

        try:
            tmp_file = tf + f".tmp_{os.getpid()}"
            with open(tmp_file, 'wb') as f:
                f.write(file_content)
            os.replace(tmp_file, tf)
        except Exception as e:
            if os.path.exists(tf + f".tmp_{os.getpid()}"):
                try:
                    os.remove(tf + f".tmp_{os.getpid()}")
                except Exception:
                    pass
            return {'success': False, 'error': f'Ошибка сохранения файла превью: {e}'}

        try:
            h = hashlib.md5(tf.encode('utf-8', 'ignore')).hexdigest()
            if os.path.isdir(cache_dir):
                for cf in os.listdir(cache_dir):
                    if cf.startswith(f"tray_{h}_"):
                        try:
                            os.remove(os.path.join(cache_dir, cf))
                        except Exception:
                            pass
        except Exception:
            pass

    with _DIR_NAMES_LOCK:
        _DIR_NAMES_CACHE.pop(target_dir, None)

    return {
        'success': True,
        'width': img_width,
        'height': img_height,
        'size': last_size,
        'targetFile': target_files[0]
    }


def edit_lot_metadata(lot_dir, instance_hex=None, new_name='', new_desc='', image_data=None):
    """
    Находит .trayitem лота/комнаты и обновляет название и описание (и превью при наличии image_data).
    Синхронизирует кэши SQLite и in-memory.
    """
    f_info = find_lot_in_dir(lot_dir, instance_hex=instance_hex)
    if not f_info or not f_info.get('trayitem'):
        return {'success': False, 'error': 'Файл .trayitem не найден'}

    trayitem_path = f_info['trayitem']
    if not os.path.isfile(trayitem_path):
        return {'success': False, 'error': f'Файл не существует: {trayitem_path}'}

    old_meta = None
    try:
        old_meta = parse_trayitem(trayitem_path)
    except Exception:
        old_meta = None
    old_name = (old_meta.get('name') or '').strip() if old_meta else ''
    old_desc = (old_meta.get('description') or '').strip() if old_meta else ''
    is_room = bool(old_meta.get('isRoom', False) or f_info.get('isRoom', False)) if old_meta else bool(f_info.get('isRoom', False))

    try:
        with open(trayitem_path, 'rb') as fp:
            orig_data = fp.read()

        updated_data = update_trayitem_name_desc_bytes(orig_data, (new_name or '').strip(), (new_desc or '').strip())

        # Атомарная запись через временный файл
        tmp_path = trayitem_path + '.tmp'
        with open(tmp_path, 'wb') as fp:
            fp.write(updated_data)
        os.replace(tmp_path, trayitem_path)

        new_mtime = os.path.getmtime(trayitem_path)
    except Exception as e:
        if os.path.exists(trayitem_path + '.tmp'):
            try:
                os.remove(trayitem_path + '.tmp')
            except Exception:
                pass
        return {'success': False, 'error': f'Ошибка записи файла: {e}'}

    effective_inst = (instance_hex or f_info.get('instanceHex') or '').lower().replace('0x', '')

    # Если передано изображение, обновляем файл превью
    thumb_res = None
    if image_data:
        thumb_res = replace_tray_thumbnail(lot_dir, instance_hex=effective_inst, image_data=image_data, item_type='lot')
        if thumb_res and not thumb_res.get('success'):
            return {'success': False, 'error': thumb_res.get('error') or 'Ошибка сохранения превью'}

    # Синхронизация кэша SQLite
    if effective_inst:
        try:
            from ts4 import cache_db
            cache_db.delete_lot_full_cache(effective_inst)
            cache_db.delete_tray_cache_item(f"lot_{effective_inst}")
        except Exception:
            pass

    # Обновление in-memory кэша лотов если он загружен
    global _TRAY_LOTS_CACHE_DATA
    with _TRAY_LOTS_CACHE_LOCK:
        if _TRAY_LOTS_CACHE_DATA is not None:
            for item in _TRAY_LOTS_CACHE_DATA:
                item_inst = (item.get('instanceHex') or item.get('lotIdHex') or '').lower().replace('0x', '')
                if item_inst == effective_inst:
                    item['name'] = (new_name or '').strip()
                    item['mtime'] = new_mtime
                    break

    invalidate_tray_cache()

    return {
        'success': True,
        'instanceHex': effective_inst,
        'oldName': old_name,
        'oldDescription': old_desc,
        'isRoom': is_room,
        'name': (new_name or '').strip(),
        'description': (new_desc or '').strip(),
        'filePath': trayitem_path,
        'mtime': new_mtime,
        'thumb': thumb_res
    }


def edit_household_metadata(household_dir, instance_hex=None, new_name='', new_desc='', image_data=None):
    """
    Находит .trayitem семьи и обновляет название и описание (и превью при наличии image_data).
    Синхронизирует кэши SQLite и in-memory.
    """
    f_info = find_household_in_dir(household_dir, instance_hex=instance_hex)
    if not f_info or not f_info.get('trayitem'):
        return {'success': False, 'error': 'Файл .trayitem семьи не найден'}

    trayitem_path = f_info['trayitem']
    if not os.path.isfile(trayitem_path):
        return {'success': False, 'error': f'Файл не существует: {trayitem_path}'}

    old_meta = None
    try:
        old_meta = parse_trayitem(trayitem_path)
    except Exception:
        old_meta = None
    old_name = (old_meta.get('name') or '').strip() if old_meta else ''
    old_desc = (old_meta.get('description') or '').strip() if old_meta else ''

    try:
        with open(trayitem_path, 'rb') as fp:
            orig_data = fp.read()

        updated_data = update_trayitem_name_desc_bytes(orig_data, (new_name or '').strip(), (new_desc or '').strip())

        # Атомарная запись через временный файл
        tmp_path = trayitem_path + '.tmp'
        with open(tmp_path, 'wb') as fp:
            fp.write(updated_data)
        os.replace(tmp_path, trayitem_path)

        new_mtime = os.path.getmtime(trayitem_path)
    except Exception as e:
        if os.path.exists(trayitem_path + '.tmp'):
            try:
                os.remove(trayitem_path + '.tmp')
            except Exception:
                pass
        return {'success': False, 'error': f'Ошибка записи файла: {e}'}

    # Синхронизация кэша SQLite
    effective_inst = (instance_hex or f_info.get('instanceHex') or '').lower().replace('0x', '')
    if effective_inst:
        try:
            from ts4 import cache_db
            cache_db.delete_household_full_cache(effective_inst)
            cache_db.delete_tray_cache_item(effective_inst)
        except Exception:
            pass

    # Если передано изображение, обновляем файл превью семьи (.hhi)
    thumb_res = None
    if image_data:
        thumb_res = replace_tray_thumbnail(household_dir, instance_hex=effective_inst, image_data=image_data, item_type='household')
        if thumb_res and not thumb_res.get('success'):
            return {'success': False, 'error': thumb_res.get('error') or 'Ошибка сохранения превью'}

    # Обновление in-memory кэша семей если он загружен
    global _TRAY_CACHE_DATA
    with _TRAY_CACHE_LOCK:
        if _TRAY_CACHE_DATA is not None:
            for item in _TRAY_CACHE_DATA:
                item_inst = (item.get('householdIdHex') or item.get('instanceHex') or '').lower().replace('0x', '')
                if item_inst == effective_inst:
                    item['name'] = (new_name or '').strip()
                    item['description'] = (new_desc or '').strip()
                    item['mtime'] = new_mtime
                    break

    invalidate_tray_cache()

    return {
        'success': True,
        'instanceHex': effective_inst,
        'oldName': old_name,
        'oldDescription': old_desc,
        'name': (new_name or '').strip(),
        'description': (new_desc or '').strip(),
        'filePath': trayitem_path,
        'mtime': new_mtime,
        'thumb': thumb_res
    }







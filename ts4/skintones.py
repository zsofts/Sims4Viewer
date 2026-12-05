"""
ts4.skintones — Модуль определения, извлечения и сопоставления тонов кожи (Skin Tones / TONE resources).
"""

import colorsys
import io
import json
import os
import re
import struct
import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image

from . import dbpf, gameindex, images, paths
from .skintones_data import EA_SKINTONES

TONE_TYPE = 0x0354796A
TEXTURE_TYPES = (0x2BC04EDF, 0x3453CF95, 0x00B2D882)

HUE_NAMES = {
    'Red': {'ru': 'Тёплый', 'en': 'Warm'},
    'Yellow': {'ru': 'Тёплый (золотистый)', 'en': 'Warm (Golden)'},
    'Olive': {'ru': 'Нейтральный', 'en': 'Neutral'},
    'Neutral': {'ru': 'Нейтральный', 'en': 'Neutral'},
    'Blue': {'ru': 'Фэнтези (синий)', 'en': 'Fantasy (Blue)'},
    'BlueSkin': {'ru': 'Фэнтези (синий)', 'en': 'Fantasy (Blue)'},
    'Green': {'ru': 'Фэнтези (зелёный)', 'en': 'Fantasy (Green)'},
    'GreenSkin': {'ru': 'Фэнтези (зелёный)', 'en': 'Fantasy (Green)'},
    'Purple': {'ru': 'Фэнтези (фиолетовый)', 'en': 'Fantasy (Purple)'},
    'RedSkin': {'ru': 'Фэнтези (красный)', 'en': 'Fantasy (Red)'},
}

VALUE_NAMES = {
    '0': {'ru': 'Очень светлый', 'en': 'Very Light'},
    '1': {'ru': 'Светлый', 'en': 'Light'},
    '2': {'ru': 'Умеренно-светлый', 'en': 'Medium Light'},
    '3': {'ru': 'Средний', 'en': 'Medium'},
    '4': {'ru': 'Тёмный', 'en': 'Dark'},
    '5': {'ru': 'Очень тёмный', 'en': 'Very Dark'},
}

DEFAULT_SKIN = {
    'instance': 0,
    'instanceHex': '0x00000000',
    'hex': '#d49a7a',
    'rgb': [212, 154, 122],
    'hue': 'Neutral',
    'hueRu': 'Естественный',
    'hueEn': 'Natural',
    'value': '',
    'valueRu': '',
    'valueEn': '',
    'nameRu': 'Стандартный тон',
    'nameEn': 'Default Tone',
    'shortNameRu': 'Тон кожи',
    'shortNameEn': 'Skin Tone',
    'isCustom': False,
    'hasToneTexture': False,
}

_LOCK = threading.RLock()
_CONFIG_GAME_DIR = None
_CONFIG_MODS_DIR = None

_EA_TONE_INDEX = {}        # tone_id -> pkg_path
_EA_TONE_DIR = None
_EA_TEX_INDEX = {}         # tex_inst -> (pkg_path, res_type)
_EA_TEX_DIR = None
_EA_TONE_TEX_HITS_CACHE = None

_MOD_TONE_INDEX = {}       # tone_id -> pkg_path
_MOD_TONE_DIR = None
_MOD_TONE_FILES = {}       # rel_path -> (mtime_int, [tone_id_int, ...])
_MOD_TONE_SCANNED_RELS = set()
_MOD_TONE_STAGE1_DONE = False
_MOD_TONE_FULL_DONE = False
_MOD_TONE_BG_RUNNING = False

_TONE_PARSED_CACHE = {}    # (pkg_path, tone_id) -> dict
_TONE_TEX_PNG_CACHE = OrderedDict()
_TONE_TEX_PNG_MAX = 64

_SKIN_MOD_RE = re.compile(r'skin|tone|bare|north|obscurus|wicked|lamatisse|goly|sims3m|default|0354796a', re.I)


def _norm_abs_dir(p):
    return os.path.normcase(os.path.abspath(p)) if p else ''


def _atomic_write_json(path, payload):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(payload, f)
        os.replace(tmp, path)
    except Exception:
        pass


def configure_paths(game_dir=None, mods_dir=None):
    """Configures active game and Mods directories and invalidates stale Mod TONE caches on change."""
    global _CONFIG_GAME_DIR, _CONFIG_MODS_DIR
    global _EA_TONE_INDEX, _EA_TONE_DIR, _EA_TEX_INDEX, _EA_TEX_DIR, _EA_TONE_TEX_HITS_CACHE
    global _MOD_TONE_INDEX, _MOD_TONE_DIR, _MOD_TONE_FILES, _MOD_TONE_SCANNED_RELS
    global _MOD_TONE_STAGE1_DONE, _MOD_TONE_FULL_DONE
    with _LOCK:
        if game_dir:
            norm_g = os.path.normpath(game_dir)
            if _CONFIG_GAME_DIR != norm_g:
                _CONFIG_GAME_DIR = norm_g
                _EA_TONE_INDEX = {}
                _EA_TONE_DIR = None
                _EA_TEX_INDEX = {}
                _EA_TEX_DIR = None
                _EA_TONE_TEX_HITS_CACHE = None
                _TONE_TEX_PNG_CACHE.clear()
        if mods_dir:
            norm_m = os.path.normpath(mods_dir)
            if _CONFIG_MODS_DIR != norm_m:
                _CONFIG_MODS_DIR = norm_m
                _MOD_TONE_INDEX = {}
                _MOD_TONE_DIR = None
                _MOD_TONE_FILES = {}
                _MOD_TONE_SCANNED_RELS = set()
                _MOD_TONE_STAGE1_DONE = False
                _MOD_TONE_FULL_DONE = False
                _TONE_TEX_PNG_CACHE.clear()


def invalidate_mod_caches():
    """Resets in-memory Mod TONE index and texture caches so updated Mods are rescanned."""
    global _MOD_TONE_INDEX, _MOD_TONE_DIR, _MOD_TONE_FILES, _MOD_TONE_SCANNED_RELS
    global _MOD_TONE_STAGE1_DONE, _MOD_TONE_FULL_DONE
    with _LOCK:
        _MOD_TONE_INDEX = {}
        _MOD_TONE_DIR = None
        _MOD_TONE_FILES = {}
        _MOD_TONE_SCANNED_RELS = set()
        _MOD_TONE_STAGE1_DONE = False
        _MOD_TONE_FULL_DONE = False
        _TONE_PARSED_CACHE.clear()
        _TONE_TEX_PNG_CACHE.clear()


def _iter_client_packages(game_dir, include_all_builds=False):
    """Yields EA client .package paths ordered so Delta overrides Full."""
    if not game_dir or not os.path.isdir(game_dir):
        return
    client_dir = os.path.join(game_dir, 'Data', 'Client')
    full_pkgs = []
    delta_pkgs = []
    if os.path.isdir(client_dir):
        for fn in sorted(os.listdir(client_dir)):
            fl = fn.lower()
            if not fl.endswith('.package'):
                continue
            fp = os.path.join(client_dir, fn)
            if 'delta' in fl:
                if include_all_builds or fl in ('clientdeltabuild0.package',):
                    delta_pkgs.append(fp)
            elif 'clientfullbuild' in fl:
                if include_all_builds or fl in ('clientfullbuild0.package',):
                    full_pkgs.append(fp)

    dlc_pkgs = []
    try:
        for entry in sorted(os.listdir(game_dir)):
            el = entry.lower()
            if not (el.startswith(('ep', 'gp', 'sp', 'fp')) and os.path.isdir(os.path.join(game_dir, entry))):
                continue
            dlc_dir = os.path.join(game_dir, entry)
            for fn in sorted(os.listdir(dlc_dir)):
                fl = fn.lower()
                if not fl.endswith('.package'):
                    continue
                if include_all_builds or 'fullbuild' in fl or fl == 'simulationfullbuild0.package':
                    dlc_pkgs.append(os.path.join(dlc_dir, fn))
    except OSError:
        pass

    for fp in dlc_pkgs:
        yield fp
    for fp in full_pkgs:
        yield fp
    for fp in delta_pkgs:
        yield fp


def _ea_tone_cache_path():
    return os.path.join(paths.CACHE_ROOT, 'ea_tone_index.json')


def _ea_tone_dir_sig(norm_g, pkg_count):
    sig = [int(pkg_count)]
    for fn in ('ClientFullBuild0.package', 'ClientDeltaBuild0.package'):
        fp = os.path.join(norm_g, 'Data', 'Client', fn)
        try:
            sig.append(int(os.path.getmtime(fp)) if os.path.isfile(fp) else 0)
        except OSError:
            sig.append(0)
    return sig


def _extract_tones_from_pkg(fp):
    tones = []
    try:
        pkg = dbpf.open_package(fp)
        if pkg:
            for e in pkg.entries:
                if e.key.type == TONE_TYPE:
                    tones.append(e.key.instance)
    except Exception:
        pass
    return fp, tones


def _ensure_ea_tone_index(game_dir):
    global _EA_TONE_INDEX, _EA_TONE_DIR
    if not game_dir or not os.path.isdir(game_dir):
        return _EA_TONE_INDEX
    norm_g = os.path.normpath(game_dir)
    with _LOCK:
        if _EA_TONE_DIR == norm_g and _EA_TONE_INDEX:
            return _EA_TONE_INDEX

        pkgs = list(_iter_client_packages(norm_g, include_all_builds=False))
        sig = _ea_tone_dir_sig(norm_g, len(pkgs))
        cache_file = _ea_tone_cache_path()
        if os.path.isfile(cache_file):
            try:
                with open(cache_file, 'r', encoding='utf-8') as f:
                    saved = json.load(f)
                if (
                    saved.get('version') == 1
                    and _norm_abs_dir(saved.get('gameDir')) == _norm_abs_dir(norm_g)
                    and saved.get('sig') == sig
                    and isinstance(saved.get('tones'), dict)
                    and saved['tones']
                ):
                    _EA_TONE_INDEX = {int(k): v for k, v in saved['tones'].items()}
                    _EA_TONE_DIR = norm_g
                    return _EA_TONE_INDEX
            except Exception:
                pass

        idx = {}
        if pkgs:
            worker_count = min(6, len(pkgs))
            with ThreadPoolExecutor(max_workers=worker_count) as pool:
                scanned = list(pool.map(_extract_tones_from_pkg, pkgs))
            for fp, tones in scanned:
                for tid in tones:
                    idx[tid] = fp

        _EA_TONE_INDEX = idx
        _EA_TONE_DIR = norm_g
        if idx:
            _atomic_write_json(cache_file, {
                'version': 1,
                'gameDir': norm_g,
                'sig': sig,
                'tones': {str(k): v for k, v in idx.items()},
            })
        return _EA_TONE_INDEX


def _ensure_ea_tex_index(game_dir):
    global _EA_TEX_INDEX, _EA_TEX_DIR
    if not game_dir or not os.path.isdir(game_dir):
        return _EA_TEX_INDEX
    norm_g = os.path.normpath(game_dir)
    with _LOCK:
        if _EA_TEX_DIR == norm_g and _EA_TEX_INDEX:
            return _EA_TEX_INDEX
        idx = {}
        for fp in _iter_client_packages(norm_g, include_all_builds=True):
            try:
                pkg = dbpf.open_package(fp)
                if not pkg:
                    continue
                for e in pkg.entries:
                    if e.key.type in TEXTURE_TYPES:
                        idx[e.key.instance] = (fp, e.key.type)
            except Exception:
                continue
        _EA_TEX_INDEX = idx
        _EA_TEX_DIR = norm_g
        return _EA_TEX_INDEX


def _looks_like_texture(raw):
    if not raw or len(raw) < 12:
        return False
    h4 = bytes(raw[:4])
    if h4 in (b'LRLE', b'DDS ', b'\x89PNG') or h4[:3] == b'\xff\xd8\xff':
        return True
    if bytes(raw[4:8]) in (b'RLE2', b'RLES'):
        return True
    return False


def _read_tex_from_pkg(pkg, tex_inst, ttypes=TEXTURE_TYPES):
    if not pkg:
        return None, None
    by_ti = getattr(pkg, '_by_type_instance', None)
    if by_ti:
        for ttype in ttypes:
            e = (by_ti.get(ttype) or {}).get(tex_inst)
            if e:
                raw = pkg.read(e)
                if _looks_like_texture(raw):
                    return raw, int(ttype)
    else:
        e = next((x for x in pkg.entries if x.key.instance == tex_inst and x.key.type in ttypes), None)
        if e:
            raw = pkg.read(e)
            if _looks_like_texture(raw):
                return raw, int(e.key.type)
    return None, None


def _read_tex_from_gameindex(tex_inst, prefer_mods=False):
    order = ('mods', 'game') if prefer_mods else ('game', 'mods')
    for idx_name in order:
        try:
            idx = gameindex.get(idx_name)
            if not idx:
                continue
            for ttype in TEXTURE_TYPES:
                key = dbpf.ResourceKey(ttype, 0, tex_inst)
                row = idx.find(key)
                if row is None:
                    continue
                raw = idx.read(key)
                if _looks_like_texture(raw):
                    return raw
                # Stale index_game.npy offset after a game update: fall back directly to live DBPF package
                pkg_path = idx.package_path(row['pkg'])
                if pkg_path and os.path.isfile(pkg_path):
                    pkg = dbpf.open_package(pkg_path)
                    raw2, _ = _read_tex_from_pkg(pkg, tex_inst, (ttype,) + TEXTURE_TYPES)
                    if raw2:
                        return raw2
        except Exception:
            continue
    return None


def _ea_tex_hits_cache_path():
    return os.path.join(paths.CACHE_ROOT, 'ea_tone_tex_hits.json')


def _find_ea_tex_fallback(eff_game, tex_inst):
    """Lightweight fallback if index_game.npy is unavailable: checks tiny disk hit cache or Data/Client Delta/Full (~18 files)."""
    global _EA_TONE_TEX_HITS_CACHE
    if not eff_game or not os.path.isdir(eff_game):
        return None
    norm_g = os.path.normpath(eff_game)
    norm_g_abs = _norm_abs_dir(norm_g)
    hits_path = _ea_tex_hits_cache_path()
    tex_key_str = str(tex_inst)

    with _LOCK:
        if _EA_TONE_TEX_HITS_CACHE is None or _norm_abs_dir(_EA_TONE_TEX_HITS_CACHE.get('gameDir')) != norm_g_abs:
            loaded = {'version': 1, 'gameDir': norm_g, 'hits': {}}
            if os.path.isfile(hits_path):
                try:
                    with open(hits_path, 'r', encoding='utf-8') as f:
                        saved = json.load(f)
                    if (
                        saved.get('version') == 1
                        and _norm_abs_dir(saved.get('gameDir')) == norm_g_abs
                        and isinstance(saved.get('hits'), dict)
                    ):
                        loaded = saved
                except Exception:
                    pass
            _EA_TONE_TEX_HITS_CACHE = loaded
        cached_hit = _EA_TONE_TEX_HITS_CACHE['hits'].get(tex_key_str)

    if cached_hit and len(cached_hit) >= 2:
        t_pkg_path, t_type = cached_hit[0], int(cached_hit[1])
        try:
            pkg = dbpf.open_package(t_pkg_path)
            raw, _ = _read_tex_from_pkg(pkg, tex_inst, (t_type,))
            if raw:
                return raw
        except Exception:
            pass

    client_dir = os.path.join(norm_g, 'Data', 'Client')
    if not os.path.isdir(client_dir):
        return None
    delta_pkgs = []
    full_pkgs = []
    try:
        for fn in sorted(os.listdir(client_dir)):
            fl = fn.lower()
            if not fl.endswith('.package'):
                continue
            if fl.startswith('clientdeltabuild'):
                delta_pkgs.append(os.path.join(client_dir, fn))
            elif fl.startswith('clientfullbuild'):
                full_pkgs.append(os.path.join(client_dir, fn))
    except OSError:
        return None
    cand_pkgs = delta_pkgs + full_pkgs
    if not cand_pkgs:
        return None

    def _probe_pkg(fp):
        try:
            pkg = dbpf.open_package(fp)
            raw, t_type = _read_tex_from_pkg(pkg, tex_inst, TEXTURE_TYPES)
            if raw and t_type:
                return fp, t_type, raw
        except Exception:
            pass
        return None

    with ThreadPoolExecutor(max_workers=min(6, len(cand_pkgs))) as pool:
        results = list(pool.map(_probe_pkg, cand_pkgs))

    hit_res = next((r for r in results if r is not None), None)
    if hit_res:
        fp, t_type, raw = hit_res
        with _LOCK:
            if _EA_TONE_TEX_HITS_CACHE is None or _norm_abs_dir(_EA_TONE_TEX_HITS_CACHE.get('gameDir')) != norm_g_abs:
                _EA_TONE_TEX_HITS_CACHE = {'version': 1, 'gameDir': norm_g, 'hits': {}}
            _EA_TONE_TEX_HITS_CACHE['hits'][tex_key_str] = [fp, t_type]
            _atomic_write_json(hits_path, _EA_TONE_TEX_HITS_CACHE)
        return raw
    return None


def _mod_tone_cache_path():
    return os.path.join(paths.CACHE_ROOT, 'mod_tone_index.json')


def _scan_mod_pkg_entry(item):
    rel_path, fp, mtime_int = item
    tones = []
    try:
        pkg = dbpf.open_package(fp)
        if pkg:
            for e in pkg.entries:
                if e.key.type == TONE_TYPE:
                    tones.append(e.key.instance)
    except Exception:
        pass
    return rel_path, fp, mtime_int, tones


def _rebuild_mod_tone_index_locked(norm_m):
    idx = {}
    for rel_path, (_mt, tids) in _MOD_TONE_FILES.items():
        if not tids:
            continue
        fp = os.path.join(norm_m, rel_path)
        for tid in tids:
            idx[tid] = fp
    return idx


def _save_mod_tone_cache_locked(norm_m):
    payload = {
        'version': 1,
        'modsDir': norm_m,
        'fullDone': bool(_MOD_TONE_FULL_DONE),
        'files': {
            rel: [int(mt), [str(int(t)) for t in tids]]
            for rel, (mt, tids) in _MOD_TONE_FILES.items()
        },
    }
    _atomic_write_json(_mod_tone_cache_path(), payload)


def _start_mod_tone_full_bg(mods_dir):
    global _MOD_TONE_BG_RUNNING
    if not mods_dir or not os.path.isdir(mods_dir):
        return
    norm_m = os.path.normpath(mods_dir)
    with _LOCK:
        if _MOD_TONE_FULL_DONE or _MOD_TONE_BG_RUNNING:
            return
        _MOD_TONE_BG_RUNNING = True
        known_files = dict(_MOD_TONE_FILES)

    def _worker():
        global _MOD_TONE_INDEX, _MOD_TONE_FULL_DONE, _MOD_TONE_BG_RUNNING
        try:
            to_scan = []
            seen_rels = set()
            for root, _, files in os.walk(norm_m):
                for fn in files:
                    if not fn.lower().endswith(('.package', '.packageoff')):
                        continue
                    fp = os.path.join(root, fn)
                    rel_path = os.path.relpath(fp, norm_m)
                    seen_rels.add(rel_path)
                    try:
                        mt = int(os.path.getmtime(fp))
                    except OSError:
                        mt = 0
                    cached = known_files.get(rel_path)
                    if cached and cached[0] == mt:
                        continue
                    to_scan.append((rel_path, fp, mt))

            scanned = []
            if to_scan:
                with ThreadPoolExecutor(max_workers=min(6, len(to_scan))) as pool:
                    scanned = list(pool.map(_scan_mod_pkg_entry, to_scan))

            with _LOCK:
                if _MOD_TONE_DIR == norm_m:
                    for rel_old in list(_MOD_TONE_FILES.keys()):
                        if rel_old not in seen_rels:
                            _MOD_TONE_FILES.pop(rel_old, None)
                    for rel_path, _fp, mt, tids in scanned:
                        _MOD_TONE_FILES[rel_path] = (mt, tids)
                        _MOD_TONE_SCANNED_RELS.add(rel_path)
                    _MOD_TONE_SCANNED_RELS.update(seen_rels)
                    _MOD_TONE_INDEX = _rebuild_mod_tone_index_locked(norm_m)
                    _MOD_TONE_FULL_DONE = True
                    _save_mod_tone_cache_locked(norm_m)
        except Exception:
            pass
        finally:
            with _LOCK:
                _MOD_TONE_BG_RUNNING = False

    threading.Thread(target=_worker, daemon=True).start()


def _ensure_mod_tone_index(mods_dir, allow_full_walk=False):
    global _MOD_TONE_INDEX, _MOD_TONE_DIR, _MOD_TONE_FILES, _MOD_TONE_SCANNED_RELS
    global _MOD_TONE_STAGE1_DONE, _MOD_TONE_FULL_DONE
    if not mods_dir or not os.path.isdir(mods_dir):
        return _MOD_TONE_INDEX
    norm_m = os.path.normpath(mods_dir)
    need_bg = False
    with _LOCK:
        if _MOD_TONE_DIR != norm_m:
            _MOD_TONE_INDEX = {}
            _MOD_TONE_DIR = norm_m
            _MOD_TONE_FILES = {}
            _MOD_TONE_SCANNED_RELS = set()
            _MOD_TONE_STAGE1_DONE = False
            _MOD_TONE_FULL_DONE = False

        if not _MOD_TONE_STAGE1_DONE:
            cache_file = _mod_tone_cache_path()
            loaded_from_disk = False
            if os.path.isfile(cache_file):
                try:
                    with open(cache_file, 'r', encoding='utf-8') as f:
                        saved = json.load(f)
                    if (
                        saved.get('version') == 1
                        and _norm_abs_dir(saved.get('modsDir')) == _norm_abs_dir(norm_m)
                        and isinstance(saved.get('files'), dict)
                    ):
                        for rel, entry_val in saved['files'].items():
                            if isinstance(entry_val, (list, tuple)) and len(entry_val) == 2:
                                mt = int(entry_val[0] or 0)
                                tids = [int(x) for x in (entry_val[1] or [])]
                                if not tids or os.path.isfile(os.path.join(norm_m, rel)):
                                    _MOD_TONE_FILES[rel] = (mt, tids)
                                    _MOD_TONE_SCANNED_RELS.add(rel)
                        _MOD_TONE_FULL_DONE = bool(saved.get('fullDone', False))
                        loaded_from_disk = True
                except Exception:
                    pass

            stage1_items = []
            stage1_rels = set()
            for root, _, files in os.walk(norm_m):
                for fn in files:
                    fl = fn.lower()
                    if not fl.endswith(('.package', '.packageoff')):
                        continue
                    fp = os.path.join(root, fn)
                    rel_path = os.path.relpath(fp, norm_m)
                    if _SKIN_MOD_RE.search(rel_path.lower()):
                        stage1_rels.add(rel_path)
                        try:
                            mt = int(os.path.getmtime(fp))
                        except OSError:
                            mt = 0
                        stage1_items.append((rel_path, fp, mt))

            to_scan = []
            dirty = False
            for rel_old in list(_MOD_TONE_FILES.keys()):
                if _SKIN_MOD_RE.search(rel_old.lower()) and rel_old not in stage1_rels:
                    _MOD_TONE_FILES.pop(rel_old, None)
                    _MOD_TONE_SCANNED_RELS.discard(rel_old)
                    dirty = True

            for rel_path, fp, mt in stage1_items:
                cached = _MOD_TONE_FILES.get(rel_path)
                if cached and cached[0] == mt:
                    continue
                to_scan.append((rel_path, fp, mt))

            if to_scan:
                with ThreadPoolExecutor(max_workers=min(6, len(to_scan))) as pool:
                    scanned = list(pool.map(_scan_mod_pkg_entry, to_scan))
                for rel_path, _fp, mt, tids in scanned:
                    _MOD_TONE_FILES[rel_path] = (mt, tids)
                    _MOD_TONE_SCANNED_RELS.add(rel_path)
                dirty = True

            if dirty or not loaded_from_disk:
                _MOD_TONE_INDEX = _rebuild_mod_tone_index_locked(norm_m)
                _save_mod_tone_cache_locked(norm_m)
            elif not _MOD_TONE_INDEX:
                _MOD_TONE_INDEX = _rebuild_mod_tone_index_locked(norm_m)
            _MOD_TONE_STAGE1_DONE = True

        if allow_full_walk and not _MOD_TONE_FULL_DONE:
            need_bg = True

        res_idx = _MOD_TONE_INDEX

    if need_bg:
        _start_mod_tone_full_bg(norm_m)
    return res_idx


def _parse_tone_resource(raw: bytes) -> dict:
    """Parses TONE (0x0354796A) binary header for texture instance IDs and UI swatch color."""
    if not raw or len(raw) < 24:
        return {}
    ver = struct.unpack_from('<I', raw, 0)[0]
    skin_sets = []
    if ver >= 6:
        skin_set_count = raw[4]
        if 1 <= skin_set_count <= 10:
            off = 5
            for _ in range(skin_set_count):
                if off + 28 > len(raw):
                    break
                tex_inst = struct.unpack_from('<Q', raw, off)[0]
                skin_sets.append(tex_inst)
                off += 28

    swatch_rgb = None
    for i in range(len(raw) - 6, 16, -1):
        if raw[i] in (1, 2, 3) and raw[i + 4] == 0xFF:
            b, g, r, a = raw[i + 1:i + 5]
            if a == 255:
                swatch_rgb = [int(r), int(g), int(b)]
                break

    return {
        'version': ver,
        'skin_sets': skin_sets,
        'swatch_rgb': swatch_rgb,
    }


def _resolve_tone_resource(tone_id, game_dir=None, mods_dir=None, trigger_bg_scan=True):
    """Finds and parses the TONE resource for tone_id, prioritizing Mods (CC/overrides) then EA files."""
    if not tone_id:
        return None, None, False
    eff_mods = mods_dir or _CONFIG_MODS_DIR
    eff_game = game_dir or _CONFIG_GAME_DIR

    pkg_path = None
    is_mod = False

    if eff_mods and os.path.isdir(eff_mods):
        m_idx = _ensure_mod_tone_index(eff_mods, allow_full_walk=False)
        pkg_path = m_idx.get(tone_id)
        if pkg_path:
            is_mod = True

    if not pkg_path and eff_game and os.path.isdir(eff_game):
        ea_idx = _ensure_ea_tone_index(eff_game)
        pkg_path = ea_idx.get(tone_id)

    if not pkg_path and trigger_bg_scan and eff_mods and os.path.isdir(eff_mods) and not _MOD_TONE_FULL_DONE:
        _start_mod_tone_full_bg(eff_mods)

    if not pkg_path:
        return None, None, False

    cache_key = (pkg_path, tone_id)
    with _LOCK:
        if cache_key in _TONE_PARSED_CACHE:
            return pkg_path, _TONE_PARSED_CACHE[cache_key], is_mod

    try:
        pkg = dbpf.open_package(pkg_path)
        entry = next((e for e in pkg.entries if e.key.type == TONE_TYPE and e.key.instance == tone_id), None)
        if entry:
            parsed = _parse_tone_resource(pkg.read(entry))
            if parsed:
                with _LOCK:
                    _TONE_PARSED_CACHE[cache_key] = parsed
                return pkg_path, parsed, is_mod
    except Exception:
        pass
    return None, None, False


def _apply_val_shift(raw_rgb, val_shift):
    """Shifts RGB lightness smoothly using CAS skin_tone_val_shift."""
    r, g, b = int(raw_rgb[0]), int(raw_rgb[1]), int(raw_rgb[2])
    shift = float(val_shift or 0.0)
    shift = max(-0.5, min(0.5, shift))
    if abs(shift) < 1e-4:
        return [r, g, b]
    h, l, s = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
    l = max(0.03, min(0.97, l + shift))
    nr, ng, nb = colorsys.hls_to_rgb(h, l, s)
    return [
        max(0, min(255, int(round(nr * 255.0)))),
        max(0, min(255, int(round(ng * 255.0)))),
        max(0, min(255, int(round(nb * 255.0)))),
    ]


def get_skintone_info(tone_id, val_shift=0.0, game_dir=None, mods_dir=None):
    """
    Возвращает словарь с метаданными тона кожи:
    instance, instanceHex, hex, rgb, hueRu, hueEn, nameRu, nameEn, shortNameRu, shortNameEn, isCustom, hasToneTexture
    """
    if not tone_id or tone_id == 0:
        return dict(DEFAULT_SKIN)

    try:
        tone_id = int(tone_id)
    except Exception:
        return dict(DEFAULT_SKIN)

    _, parsed, is_mod = _resolve_tone_resource(tone_id, game_dir=game_dir, mods_dir=mods_dir)
    has_tex = bool(parsed and any(x > 0 for x in parsed.get('skin_sets', [])))
    real_swatch = parsed.get('swatch_rgb') if parsed else None

    ea_entry = EA_SKINTONES.get(tone_id) or EA_SKINTONES.get(str(tone_id))
    if ea_entry and not is_mod:
        hue_key = ea_entry.get('hue', 'Neutral')
        val_key = str(ea_entry.get('value', ''))
        h_info = HUE_NAMES.get(hue_key, {'ru': hue_key, 'en': hue_key})
        v_info = VALUE_NAMES.get(val_key, {'ru': '', 'en': ''})

        name_parts_ru = [h_info['ru']]
        name_parts_en = [h_info['en']]
        if v_info['ru']:
            name_parts_ru.append(f"({v_info['ru'].lower()})")
        if v_info['en']:
            name_parts_en.append(f"({v_info['en']})")

        full_name_ru = " ".join(name_parts_ru)
        full_name_en = " ".join(name_parts_en)
        short_name_ru = h_info['ru']
        short_name_en = h_info['en']

        base_rgb = real_swatch if real_swatch else ea_entry.get('rgb', [212, 154, 122])
        final_rgb = _apply_val_shift(base_rgb, val_shift)
        final_hex = f"#{final_rgb[0]:02x}{final_rgb[1]:02x}{final_rgb[2]:02x}"

        return {
            'instance': tone_id,
            'instanceHex': ea_entry.get('instanceHex', f"0x{tone_id:08x}"),
            'hex': final_hex,
            'rgb': final_rgb,
            'hue': hue_key,
            'hueRu': h_info['ru'],
            'hueEn': h_info['en'],
            'value': val_key,
            'valueRu': v_info['ru'],
            'valueEn': v_info['en'],
            'nameRu': full_name_ru,
            'nameEn': full_name_en,
            'shortNameRu': short_name_ru,
            'shortNameEn': short_name_en,
            'isCustom': False,
            'hasToneTexture': has_tex,
        }

    # Custom CC skin tone (or override)
    custom_color = real_swatch
    if custom_color is None:
        try:
            key = gameindex.ResourceKey(TONE_TYPE, 0, tone_id)
            raw, _ = gameindex.lookup(key)
            if raw and len(raw) > 20:
                p_fallback = _parse_tone_resource(raw)
                custom_color = p_fallback.get('swatch_rgb')
        except Exception:
            pass

    if custom_color:
        rgb_c = _apply_val_shift(custom_color, val_shift)
        hex_c = f"#{rgb_c[0]:02x}{rgb_c[1]:02x}{rgb_c[2]:02x}"
    else:
        hex_c = '#cfa085'
        rgb_c = [207, 160, 133]

    hex_id = f"0x{tone_id:08x}" if tone_id < 0x100000000 else f"0x{tone_id:016x}"
    return {
        'instance': tone_id,
        'instanceHex': hex_id,
        'hex': hex_c,
        'rgb': rgb_c,
        'hue': 'Custom',
        'hueRu': 'Пользовательский (CC)',
        'hueEn': 'Custom (CC)',
        'value': '',
        'valueRu': '',
        'valueEn': '',
        'nameRu': f'CC скинтон ({hex_id})',
        'nameEn': f'CC Skin Tone ({hex_id})',
        'shortNameRu': 'CC скинтон',
        'shortNameEn': 'CC Skin',
        'isCustom': True,
        'hasToneTexture': has_tex,
    }


def get_skintone_texture_png(tone_id, val_shift=0.0, rig_id='yf', game_dir=None, mods_dir=None):
    """
    Extracts and decodes the real Sims 4 TONE base texture (0x2BC04EDF/0x3453CF95/0x00B2D882)
    for the given EA or CC skin tone ID, applies optional skin_tone_val_shift, and returns 512x1024 RGBA PNG bytes.
    """
    if not tone_id:
        return None
    try:
        tone_id = int(tone_id)
    except Exception:
        return None

    eff_game = game_dir or _CONFIG_GAME_DIR
    eff_mods = mods_dir or _CONFIG_MODS_DIR
    rig_low = str(rig_id or 'yf').lower().strip()
    if rig_low == 'cu':
        set_pref = 1
    elif rig_low in ('pu', 'iu'):
        set_pref = 2
    else:
        set_pref = 0

    shift = max(-0.35, min(0.35, float(val_shift or 0.0)))
    cache_key = (tone_id, round(shift, 4), set_pref)
    with _LOCK:
        if cache_key in _TONE_TEX_PNG_CACHE:
            _TONE_TEX_PNG_CACHE.move_to_end(cache_key)
            return _TONE_TEX_PNG_CACHE[cache_key]

    pkg_path, parsed, is_mod = _resolve_tone_resource(tone_id, game_dir=eff_game, mods_dir=eff_mods)
    if not parsed:
        return None
    skin_sets = parsed.get('skin_sets') or []
    tex_inst = 0
    if set_pref < len(skin_sets) and skin_sets[set_pref] > 0:
        tex_inst = skin_sets[set_pref]
    else:
        tex_inst = next((x for x in skin_sets if x and x > 0), 0)
    if not tex_inst:
        return None

    raw_tex = None
    # 1. Try package that holds the TONE resource (all CC TONEs embed their own textures)
    if is_mod and pkg_path:
        try:
            pkg = dbpf.open_package(pkg_path)
            raw_tex, _ = _read_tex_from_pkg(pkg, tex_inst, TEXTURE_TYPES)
        except Exception:
            raw_tex = None
    if not _looks_like_texture(raw_tex):
        raw_tex = None

    # 2. Try fast indexed lookup via gameindex (index_game.npy / index_mods.npy)
    if raw_tex is None:
        raw_tex = _read_tex_from_gameindex(tex_inst, prefer_mods=is_mod)
        if not _looks_like_texture(raw_tex):
            raw_tex = None

    # 3. Lightweight fallback (Data/Client Delta/Full + tiny disk hit cache) if gameindex is not yet built
    if raw_tex is None and eff_game and os.path.isdir(eff_game):
        raw_tex = _find_ea_tex_fallback(eff_game, tex_inst)
        if not _looks_like_texture(raw_tex):
            raw_tex = None

    if not raw_tex:
        return None

    im = images.decode_texture(raw_tex)
    if im is None:
        return None
    im = im.convert('RGBA')
    resample = Image.Resampling.BILINEAR if hasattr(Image, 'Resampling') else Image.BILINEAR
    if im.size != (512, 1024):
        im = im.resize((512, 1024), resample)

    if abs(shift) > 1e-4:
        arr = np.array(im, dtype=np.float32)
        rgb = arr[:, :, :3] / 255.0
        mask = arr[:, :, 3] >= 16
        if shift > 0:
            rgb = np.clip(rgb + shift * (1.0 - rgb) * 1.4, 0.0, 1.0)
        else:
            rgb = np.clip(rgb * (1.0 + shift * 1.4), 0.0, 1.0)
        out = arr.copy()
        out[mask, :3] = np.round(rgb[mask] * 255.0)
        im = Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), 'RGBA')

    buf = io.BytesIO()
    im.save(buf, format='PNG', compress_level=3)
    png_bytes = buf.getvalue()

    with _LOCK:
        _TONE_TEX_PNG_CACHE[cache_key] = png_bytes
        if len(_TONE_TEX_PNG_CACHE) > _TONE_TEX_PNG_MAX:
            _TONE_TEX_PNG_CACHE.popitem(last=False)

    return png_bytes

"""
ts4.sim_portraits — Извлечение, кэширование и пользовательские портреты симов.

Приоритет источников (строго сверху вниз):
  0. Пользовательский портрет (sim_portraits_custom/<sim_id>.webp) — никогда не перезаписывается.
  1. localthumbcache.package (индекс 0xb93a9915 -> портреты 0xe254ae6e / 0x16ccf748 / 0xe18caee2).
     При извлечении сохраняется в .cache/sim_portraits/<sim_id>.webp.
  2. Сохранённый ранее локальный кэш (.cache/sim_portraits/<sim_id>.webp), если кэш игры чистили.
  3. Библиотека Tray (*.householdbinary + *.sgi) по совпадению имени сима/семьи, с кэшированием в WebP.
"""

import io
import json
import os
import re
import struct
import threading
import uuid

from PIL import Image, ImageFile, ImageOps

from ts4 import cache_db, paths, tray
from ts4.dbpf import open_package

ImageFile.LOAD_TRUNCATED_IMAGES = True

SIM_PORTRAITS_CUSTOM_DIR = os.path.join(paths.USER_DATA_DIR, 'sim_portraits_custom')
SIM_PORTRAITS_CACHE_DIR = os.path.join(paths.USER_DATA_DIR, '.cache', 'sim_portraits')

_PORTRAIT_TYPES_RANK = {
    0xE254AE6E: 3,  # 256x256 face portrait
    0x16CCF748: 2,  # 256x256 / 128x128 portrait
    0xE18CAEE2: 1,  # 96x96 / 48x48 portrait
}

_LOCK = threading.Lock()
_LTC_INDEX_CACHE = {'key': None, 'map': {}, 'mtime': 0.0}
_TRAY_NAME_CACHE = {'key': None, 'name_map': {}, 'hb_by_inst': {}, 'sgi_by_hex': {}, 'mtime': 0.0}
_NEGATIVE_CACHE = {}  # (sim_id, full_name_low) -> (ltc_mtime, tray_mtime)
_SOURCE_HINT = {}  # sim_id -> 'ltc' | 'tray' | 'cache'


def _safe_sim_id(sim_id):
    s = str(sim_id or '').strip()
    if not s or not re.fullmatch(r'[0-9]{1,24}', s):
        return None
    return s


def _resolve_ts4_dir(saves_dir=None, tray_dir=None):
    if saves_dir:
        parent = os.path.dirname(os.path.normpath(saves_dir))
        if os.path.isdir(parent):
            return parent
    if tray_dir:
        parent = os.path.dirname(os.path.normpath(tray_dir))
        if os.path.isdir(parent):
            return parent
    return os.path.join(os.path.expanduser('~'), 'Documents', 'Electronic Arts', 'The Sims 4')


def _atomic_write_bytes(target_path, payload):
    os.makedirs(os.path.dirname(target_path), exist_ok=True)
    tmp_path = f"{target_path}.{uuid.uuid4().hex[:8]}.tmp"
    with open(tmp_path, 'wb') as f:
        f.write(payload)
    os.replace(tmp_path, target_path)


def _decode_jfif_alfa_to_webp(payload, max_size=256):
    """
    Декодирует портрет Sims 4 (JPEG/PNG с возможным APP0 ALFA PNG-сегментом)
    в квадратный/пропорциональный RGBA WebP с прозрачным фоном.
    """
    if not payload or len(payload) < 16:
        return None
    try:
        rgba_img = None
        if payload.startswith(b'\xff\xd8\xff'):
            with Image.open(io.BytesIO(payload)) as c_im:
                color_rgb = c_im.convert('RGB')

            png_start = -1
            alfa_idx = payload.find(b'ALFA')
            if alfa_idx != -1:
                png_start = payload.find(b'\x89PNG\r\n\x1a\n', alfa_idx)
            if png_start == -1:
                png_start = payload.find(b'\x89PNG\r\n\x1a\n', 4)

            alpha_mask = None
            if png_start != -1:
                png_end = payload.find(b'IEND', png_start)
                if png_end != -1:
                    mask_bytes = payload[png_start:png_end + 8]
                    with Image.open(io.BytesIO(mask_bytes)) as a_im:
                        if a_im.mode == 'L':
                            alpha_mask = a_im.copy()
                        elif a_im.mode in ('RGBA', 'LA'):
                            alpha_mask = a_im.getchannel('A')
                        else:
                            alpha_mask = a_im.convert('L')
                    if alpha_mask.size != color_rgb.size:
                        alpha_mask = alpha_mask.resize(color_rgb.size, Image.Resampling.LANCZOS)

            if alpha_mask is not None:
                extrema = alpha_mask.getextrema()
                if extrema and extrema[0] < 252:
                    rgba_img = color_rgb.convert('RGBA')
                    rgba_img.putalpha(alpha_mask)
                else:
                    rgba_img = color_rgb.convert('RGBA')
            else:
                rgba_img = color_rgb.convert('RGBA')
        elif payload.startswith(b'\x89PNG\r\n\x1a\n'):
            with Image.open(io.BytesIO(payload)) as p_im:
                rgba_img = p_im.convert('RGBA')
        else:
            with Image.open(io.BytesIO(payload)) as g_im:
                rgba_img = g_im.convert('RGBA')

        if max_size and (rgba_img.width > max_size or rgba_img.height > max_size):
            rgba_img.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)

        out = io.BytesIO()
        rgba_img.save(out, 'WEBP', quality=88, method=4)
        return out.getvalue()
    except Exception:
        return None


def _get_ltc_index(ts4_dir):
    """Загружает и кэширует индекс портретов sim_id -> (rank, order, type, group, instance) из localthumbcache.package."""
    ltc_path = os.path.join(ts4_dir, 'localthumbcache.package') if ts4_dir else ''
    if not ltc_path or not os.path.isfile(ltc_path):
        return None, {}, 0.0

    try:
        st = os.stat(ltc_path)
    except OSError:
        return None, {}, 0.0

    cache_key = (ltc_path, st.st_mtime, st.st_size)
    if _LTC_INDEX_CACHE['key'] == cache_key:
        return ltc_path, _LTC_INDEX_CACHE['map'], _LTC_INDEX_CACHE['mtime']

    best_map = {}  # sim_id_str -> (rank, group_pref, idx, t, grp, inst)
    try:
        pkg = open_package(ltc_path)
        idx_entries = pkg.by_type(0xB93A9915)
        if idx_entries:
            idx_raw = pkg.read(idx_entries[0])
            existing_tgi = {(e.type, e.group, e.instance) for e in pkg.entries if e.type in _PORTRAIT_TYPES_RANK}
            idx_len = len(idx_raw)
            order = 0
            for off in range(16, idx_len - 15):
                t = struct.unpack_from('<I', idx_raw, off)[0]
                rank = _PORTRAIT_TYPES_RANK.get(t)
                if not rank:
                    continue
                grp = struct.unpack_from('<I', idx_raw, off + 4)[0]
                inst = struct.unpack_from('<Q', idx_raw, off + 8)[0]
                if (t, grp, inst) not in existing_tgi:
                    continue
                sid = struct.unpack_from('<Q', idx_raw, off - 12)[0]
                if not sid:
                    continue
                sid_str = str(sid)
                grp_pref = 2 if grp in (0x1, 0x2, 0xE2) else (1 if grp == 0x62 else 0)
                cand = (rank, grp_pref, order, t, grp, inst)
                prev = best_map.get(sid_str)
                if not prev or cand[:3] > prev[:3]:
                    best_map[sid_str] = cand
                order += 1
    except Exception as e:
        print(f"[sim_portraits] Error reading localthumbcache index: {e}")

    _LTC_INDEX_CACHE['key'] = cache_key
    _LTC_INDEX_CACHE['map'] = best_map
    _LTC_INDEX_CACHE['mtime'] = st.st_mtime
    return ltc_path, best_map, st.st_mtime


def _get_tray_lookup(tray_dir):
    """Индексирует симов из tray_items_cache и файлы .householdbinary / .sgi в Tray."""
    if not tray_dir or not os.path.isdir(tray_dir):
        return {}, {}, {}, 0.0

    try:
        dir_mtime = os.stat(tray_dir).st_mtime
    except OSError:
        dir_mtime = 0.0

    row_count = 0
    try:
        conn = cache_db.get_connection()
        row = conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='tray_items_cache'").fetchone()
        if row and row[0]:
            row_count = conn.execute("SELECT COUNT(*) FROM tray_items_cache").fetchone()[0]
    except Exception:
        row_count = 0

    key = (os.path.normcase(os.path.abspath(tray_dir)), dir_mtime, row_count)
    if _TRAY_NAME_CACHE['key'] == key:
        return (
            _TRAY_NAME_CACHE['name_map'],
            _TRAY_NAME_CACHE['hb_by_inst'],
            _TRAY_NAME_CACHE['sgi_by_hex'],
            dir_mtime,
        )

    hb_by_inst = {}
    sgi_by_hex = {}
    try:
        with os.scandir(tray_dir) as entries:
            for entry in entries:
                if not entry.is_file():
                    continue
                low = entry.name.lower()
                if low.endswith('.householdbinary'):
                    parts = low[:-len('.householdbinary')].split('!')
                    if len(parts) == 2:
                        hx = parts[1].replace('0x', '').lstrip('0') or '0'
                        hb_by_inst[hx] = entry.path
                elif low.endswith('.sgi'):
                    parts = low[:-len('.sgi')].split('!')
                    if len(parts) == 2:
                        hx = parts[1].replace('0x', '').lstrip('0') or '0'
                        sgi_by_hex[hx] = entry.path
    except Exception as e:
        print(f"[sim_portraits] Error scanning tray dir: {e}")

    name_map = {}
    try:
        conn = cache_db.get_connection()
        rows = conn.execute("SELECT instance_hex, data_json FROM tray_items_cache").fetchall()
        for inst_hex, dj in rows:
            try:
                d = json.loads(dj)
            except Exception:
                continue
            hh_name = str(d.get('name') or '').strip()
            hh_hex = str(d.get('householdIdHex') or inst_hex or '').lower().replace('0x', '').lstrip('0') or '0'
            if hh_hex not in hb_by_inst:
                # Fallback from fullPath !0x...
                fp = str(d.get('fullPath') or '').lower()
                if '!' in fp:
                    stem = os.path.splitext(os.path.basename(fp))[0]
                    hh_hex = stem.split('!')[-1].replace('0x', '').lstrip('0') or '0'
            if hh_hex not in hb_by_inst:
                continue
            for nm in (d.get('simNames') or []):
                low_nm = str(nm or '').strip().lower()
                if low_nm:
                    name_map.setdefault(low_nm, []).append((hh_hex, hh_name))
    except Exception as e:
        print(f"[sim_portraits] Error reading tray_items_cache: {e}")

    _TRAY_NAME_CACHE['key'] = key
    _TRAY_NAME_CACHE['name_map'] = name_map
    _TRAY_NAME_CACHE['hb_by_inst'] = hb_by_inst
    _TRAY_NAME_CACHE['sgi_by_hex'] = sgi_by_hex
    _TRAY_NAME_CACHE['mtime'] = dir_mtime
    return name_map, hb_by_inst, sgi_by_hex, dir_mtime


def _decrypt_sgi_to_webp(sgi_path, max_size=256):
    if not sgi_path or not os.path.isfile(sgi_path):
        return None
    try:
        with open(sgi_path, 'rb') as f:
            data = f.read()
        if data.startswith(b'\xff\xd8\xff') or data.startswith(b'\x89PNG\r\n\x1a\n'):
            return _decode_jfif_alfa_to_webp(data, max_size=max_size)
        if len(data) < 24:
            return None
        raw_payload = data[24:]
        key_len = len(tray.TRAY_XOR_KEY)
        key_repeat = (tray.TRAY_XOR_KEY * ((len(raw_payload) // key_len) + 1))[:len(raw_payload)]
        payload = (int.from_bytes(raw_payload, 'little') ^ int.from_bytes(key_repeat, 'little')).to_bytes(len(raw_payload), 'little')
        return _decode_jfif_alfa_to_webp(payload, max_size=max_size)
    except Exception:
        return None


def _extract_from_tray(full_name, household_name, tray_dir):
    low_name = str(full_name or '').strip().lower()
    if not low_name:
        return None
    name_map, hb_by_inst, sgi_by_hex, _ = _get_tray_lookup(tray_dir)
    candidates = name_map.get(low_name)
    if not candidates:
        return None

    hh_low = str(household_name or '').strip().lower()
    if hh_low:
        ordered = sorted(candidates, key=lambda item: 0 if item[1].lower() == hh_low else 1)
    else:
        ordered = candidates

    for hh_hex, _ in ordered[:4]:
        hb_path = hb_by_inst.get(hh_hex)
        if not hb_path or not os.path.isfile(hb_path):
            continue
        try:
            sims = tray.parse_householdbinary(hb_path)
        except Exception:
            sims = []
        if not sims:
            continue

        matched_sgi = None
        for sim in sims:
            s_full = (sim.get('fullName') or f"{sim.get('firstName', '')} {sim.get('lastName', '')}").strip().lower()
            if s_full == low_name:
                sim_hex = str(sim.get('simIdHex') or '').lower().replace('0x', '').lstrip('0') or '0'
                matched_sgi = sgi_by_hex.get(sim_hex)
                if matched_sgi:
                    break
        if matched_sgi:
            webp_bytes = _decrypt_sgi_to_webp(matched_sgi, max_size=256)
            if webp_bytes:
                return webp_bytes
    return None


def _resolve_single_unlocked(sim_id, full_name='', household_name='', saves_dir=None, tray_dir=None, ltc_ctx=None):
    sid = _safe_sim_id(sim_id)
    if not sid:
        return None

    # 0. Ручной пользовательский портрет — всегда в наивысшем приоритете и не перезаписывается
    custom_path = os.path.join(SIM_PORTRAITS_CUSTOM_DIR, f"{sid}.webp")
    if os.path.isfile(custom_path) and os.path.getsize(custom_path) > 0:
        return {
            'path': custom_path,
            'source': 'custom',
            'isCustom': True,
            'mtime': int(os.path.getmtime(custom_path)),
        }

    ts4_dir = _resolve_ts4_dir(saves_dir=saves_dir, tray_dir=tray_dir)
    cache_path = os.path.join(SIM_PORTRAITS_CACHE_DIR, f"{sid}.webp")
    has_cache = os.path.isfile(cache_path) and os.path.getsize(cache_path) > 0
    cache_mtime = os.path.getmtime(cache_path) if has_cache else 0.0

    # 1. localthumbcache.package
    if ltc_ctx is not None:
        ltc_path, ltc_map, ltc_mtime, open_pkg_holder = ltc_ctx
    else:
        ltc_path, ltc_map, ltc_mtime = _get_ltc_index(ts4_dir)
        open_pkg_holder = {}

    ltc_entry_info = ltc_map.get(sid)
    if ltc_entry_info and ltc_path:
        if not has_cache or ltc_mtime > cache_mtime + 1.0:
            try:
                pkg = open_pkg_holder.get('pkg')
                if pkg is None:
                    pkg = open_package(ltc_path)
                    open_pkg_holder['pkg'] = pkg
                _, _, _, t, grp, inst = ltc_entry_info
                entry = pkg.by_tgi(t, grp, inst) if hasattr(pkg, 'by_tgi') else None
                if entry is None:
                    for e in pkg.by_type(t):
                        if e.group == grp and e.instance == inst:
                            entry = e
                            break
                if entry is not None:
                    raw = pkg.read(entry)
                    webp_bytes = _decode_jfif_alfa_to_webp(raw, max_size=256)
                    if webp_bytes:
                        _atomic_write_bytes(cache_path, webp_bytes)
                        _SOURCE_HINT[sid] = 'ltc'
                        return {
                            'path': cache_path,
                            'source': 'ltc',
                            'isCustom': False,
                            'mtime': int(os.path.getmtime(cache_path)),
                        }
            except Exception as e:
                print(f"[sim_portraits] Error extracting ltc portrait for {sid}: {e}")
        elif has_cache:
            _SOURCE_HINT.setdefault(sid, 'ltc')
            return {
                'path': cache_path,
                'source': _SOURCE_HINT.get(sid, 'ltc'),
                'isCustom': False,
                'mtime': int(cache_mtime),
            }

    # 2. Персистентный локальный кэш программы (сохраняется даже после удаления localthumbcache)
    if has_cache:
        return {
            'path': cache_path,
            'source': _SOURCE_HINT.get(sid, 'cache'),
            'isCustom': False,
            'mtime': int(cache_mtime),
        }

    # 3. Tray (.sgi + .householdbinary)
    eff_tray = tray_dir or os.path.join(ts4_dir, 'Tray')
    try:
        tray_mtime = os.stat(eff_tray).st_mtime if eff_tray and os.path.isdir(eff_tray) else 0.0
    except OSError:
        tray_mtime = 0.0

    neg_key = (sid, str(full_name or '').strip().lower())
    if _NEGATIVE_CACHE.get(neg_key) == (ltc_mtime, tray_mtime):
        return None

    if eff_tray and os.path.isdir(eff_tray) and full_name:
        webp_bytes = _extract_from_tray(full_name, household_name, eff_tray)
        if webp_bytes:
            _atomic_write_bytes(cache_path, webp_bytes)
            _SOURCE_HINT[sid] = 'tray'
            return {
                'path': cache_path,
                'source': 'tray',
                'isCustom': False,
                'mtime': int(os.path.getmtime(cache_path)),
            }

    _NEGATIVE_CACHE[neg_key] = (ltc_mtime, tray_mtime)
    return None


def resolve_sim_portrait(sim_id, full_name='', household_name='', saves_dir=None, tray_dir=None):
    with _LOCK:
        return _resolve_single_unlocked(
            sim_id,
            full_name=full_name,
            household_name=household_name,
            saves_dir=saves_dir,
            tray_dir=tray_dir,
        )


def resolve_batch_portraits(sims_list, saves_dir=None, tray_dir=None):
    if not sims_list:
        return {}
    ts4_dir = _resolve_ts4_dir(saves_dir=saves_dir, tray_dir=tray_dir)
    results = {}
    with _LOCK:
        ltc_path, ltc_map, ltc_mtime = _get_ltc_index(ts4_dir)
        ltc_ctx = (ltc_path, ltc_map, ltc_mtime, {})
        for item in sims_list[:300]:
            if not isinstance(item, dict):
                continue
            sid = _safe_sim_id(item.get('simId'))
            if not sid:
                continue
            res = _resolve_single_unlocked(
                sid,
                full_name=item.get('fullName', ''),
                household_name=item.get('householdName', ''),
                saves_dir=saves_dir,
                tray_dir=tray_dir,
                ltc_ctx=ltc_ctx,
            )
            if res:
                results[sid] = {
                    'url': f"/api/saves/sim_portrait?sim_id={sid}&v={res['mtime']}",
                    'source': res['source'],
                    'isCustom': res['isCustom'],
                }
    return results


def save_custom_portrait(sim_id, image_bytes):
    sid = _safe_sim_id(sim_id)
    if not sid:
        raise ValueError('Invalid sim_id')
    if not image_bytes:
        raise ValueError('Empty image')

    with Image.open(io.BytesIO(image_bytes)) as im:
        im = ImageOps.exif_transpose(im)
        has_alpha = im.mode in ('RGBA', 'LA', 'P') and ('transparency' in im.info or 'A' in im.getbands())
        conv = im.convert('RGBA' if has_alpha else 'RGB')
        cropped = ImageOps.fit(conv, (256, 256), method=Image.Resampling.LANCZOS, centering=(0.5, 0.35))
        out = io.BytesIO()
        cropped.save(out, 'WEBP', quality=90, method=4)
        webp_bytes = out.getvalue()

    custom_path = os.path.join(SIM_PORTRAITS_CUSTOM_DIR, f"{sid}.webp")
    with _LOCK:
        _atomic_write_bytes(custom_path, webp_bytes)
        mtime = int(os.path.getmtime(custom_path))
    return {
        'url': f"/api/saves/sim_portrait?sim_id={sid}&v={mtime}",
        'source': 'custom',
        'isCustom': True,
        'mtime': mtime,
    }


def delete_custom_portrait(sim_id):
    sid = _safe_sim_id(sim_id)
    if not sid:
        return False
    custom_path = os.path.join(SIM_PORTRAITS_CUSTOM_DIR, f"{sid}.webp")
    with _LOCK:
        if os.path.isfile(custom_path):
            os.remove(custom_path)
            return True
    return False

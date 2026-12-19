"""
ts4.saves — Модуль чтения, анализа и управления файлами сохранений The Sims 4.
Поддерживает форматы:
  - Slot_XXXXXXXX.save (основное сохранение, контейнер DBPF 2.1)
  - Slot_XXXXXXXX.save.ver0 ... Slot_XXXXXXXX.save.ver4 (резервные версии игры)
"""

import os
import re
import json
import struct
import zipfile
import hashlib
import sqlite3
import threading
import uuid
import shutil
from datetime import datetime

from ts4 import enums, cache_db, paths
from ts4.dbpf import open_package, ResourceKey

# Дефолтный путь к сохранениям The Sims 4
DEFAULT_SAVES_DIR = os.path.join(
    os.path.expanduser('~'), 'Documents', 'Electronic Arts', 'The Sims 4', 'saves'
)

SAVES_CACHE_DIR = os.path.join(paths.USER_DATA_DIR, '.cache', 'saves_thumb')
os.makedirs(SAVES_CACHE_DIR, exist_ok=True)
LOTS_CACHE_DIR = os.path.join(SAVES_CACHE_DIR, 'lots')
os.makedirs(LOTS_CACHE_DIR, exist_ok=True)
CACHE_FILE = os.path.join(SAVES_CACHE_DIR, 'saves_summary_cache.json')

def _purge_legacy_jpg_cache():
    """Удаляет устаревшие .jpg кэши сохранений, чтобы гарантировать отдачу прозрачных PNG без блюра и ореола."""
    dirs_to_clean = set()
    dirs_to_clean.add(SAVES_CACHE_DIR)
    appdata = os.environ.get('APPDATA')
    if appdata:
        dirs_to_clean.add(os.path.join(appdata, 'zs_sims4_viewer', '.cache', 'saves_thumb'))
        dirs_to_clean.add(os.path.join(appdata, 'ZS_SIMS4_Viewer', '.cache', 'saves_thumb'))
    base_dir = paths.get_base_dir()
    dirs_to_clean.add(os.path.join(base_dir, '.cache', 'saves_thumb'))

    for c_dir in dirs_to_clean:
        if os.path.isdir(c_dir):
            try:
                for entry in os.scandir(c_dir):
                    if entry.is_file() and entry.name.lower().endswith('.jpg'):
                        try:
                            os.remove(entry.path)
                        except OSError:
                            pass
            except Exception:
                pass

_purge_legacy_jpg_cache()

_CACHE_LOCK = threading.Lock()
_SAVES_CACHE = {}

def _load_cache():
    global _SAVES_CACHE
    if os.path.isfile(CACHE_FILE):
        try:
            with open(CACHE_FILE, 'r', encoding='utf-8') as f:
                _SAVES_CACHE = json.load(f)
        except Exception:
            _SAVES_CACHE = {}

def _save_cache():
    try:
        with open(CACHE_FILE, 'w', encoding='utf-8') as f:
            json.dump(_SAVES_CACHE, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

_load_cache()

TYPE_SAVE_DATA = 0x0000000D


def read_varint(data, pos):
    """Декодирование Varint из Protobuf."""
    val = 0
    shift = 0
    length = len(data)
    while pos < length:
        b = data[pos]
        pos += 1
        val |= (b & 0x7F) << shift
        if not (b & 0x80):
            break
        shift += 7
    return val, pos


def parse_protobuf_fields(data):
    """Быстрый разбор верхнего уровня Protobuf сообщения."""
    pos = 0
    length = len(data)
    fields = {}
    while pos < length:
        tag, pos = read_varint(data, pos)
        fn = tag >> 3
        wt = tag & 0x07
        if wt == 0:  # Varint
            v, pos = read_varint(data, pos)
            fields.setdefault(fn, []).append(('varint', v))
        elif wt == 1:  # 64-bit fixed
            v = data[pos:pos+8]
            pos += 8
            fields.setdefault(fn, []).append(('fixed64', v))
        elif wt == 2:  # Length-delimited (string / bytes / embedded message)
            l, pos = read_varint(data, pos)
            v = data[pos:pos+l]
            pos += l
            fields.setdefault(fn, []).append(('delimited', v))
        elif wt == 5:  # 32-bit fixed
            v = data[pos:pos+4]
            pos += 4
            fields.setdefault(fn, []).append(('fixed32', v))
        else:
            break
    return fields


def decode_string_clean(raw_bytes):
    """Корректное декодирование строк из сохранения (UTF-8 или CP1251 для русской версии)."""
    if raw_bytes is None:
        return ""
    if isinstance(raw_bytes, str):
        return raw_bytes.strip()
    if not isinstance(raw_bytes, (bytes, bytearray)):
        return str(raw_bytes)
    if not raw_bytes:
        return ""
    # 1. Попытка UTF-8
    try:
        s = raw_bytes.decode('utf-8')
        if any('\u0400' <= c <= '\u04FF' for c in s) or all(ord(c) >= 32 or c in '\r\n\t' for c in s):
            return s.strip()
    except Exception:
        pass
    # 2. Попытка CP1251 (для русской локализации старых сборок/Windows)
    try:
        s = raw_bytes.decode('cp1251')
        if any('\u0400' <= c <= '\u04FF' for c in s):
            return s.strip()
    except Exception:
        pass
    # 3. Fallback UTF-8 ignore
    try:
        return raw_bytes.decode('utf-8', 'ignore').strip()
    except Exception:
        return ""


def format_bytes_human(num_bytes):
    """Форматирование размера в удобочитаемый вид."""
    if num_bytes is None:
        return "0 B"
    for unit in ['B', 'KB', 'MB', 'GB']:
        if abs(num_bytes) < 1024.0:
            return f"{num_bytes:3.1f} {unit}" if unit != 'B' else f"{int(num_bytes)} B"
        num_bytes /= 1024.0
    return f"{num_bytes:.1f} TB"


def get_save_thumbnail_data(save_path):
    """
    Извлекает превью-обложку сохранения из ресурса 0x14 DBPF.
    Если в ресурсе присутствует встроенная PNG альфа-маска ('ALFA\x00' + PNG),
    применяет её к RGB изображению через PIL, устраняя размытый блюр вокруг силуэтов
    и белую подложку, возвращая четкий прозрачный PNG.
    Иначе возвращает исходные байты изображения.
    """
    if not os.path.isfile(save_path):
        return None
    try:
        pkg = open_package(save_path)
        e14 = pkg.by_type(0x00000014)
        if not e14:
            return None
        data = pkg.read(e14[0])
        if not data:
            return None

        # Проверяем наличие встроенной альфа-маски (блок ALFA или прямой PNG чанк)
        png_start = -1
        idx = data.find(b'ALFA')
        if idx != -1:
            png_start = data.find(b'\x89PNG\r\n\x1a\n', idx)
        if png_start == -1:
            png_start = data.find(b'\x89PNG\r\n\x1a\n')

        if png_start != -1:
            png_end = data.find(b'IEND', png_start)
            if png_end != -1:
                mask_bytes = data[png_start:png_end+8]
                try:
                    from PIL import Image
                    import io
                    img_rgb = Image.open(io.BytesIO(data)).convert('RGB')
                    mask_img = Image.open(io.BytesIO(mask_bytes)).convert('L')
                    if mask_img.size != img_rgb.size:
                        mask_img = mask_img.resize(img_rgb.size, Image.Resampling.LANCZOS)
                    img_rgb.putalpha(mask_img)
                    out = io.BytesIO()
                    img_rgb.save(out, 'PNG', optimize=False)
                    return out.getvalue()
                except Exception as pe:
                    print(f"[saves] Error applying alpha mask to thumbnail: {pe}")

        return data
    except Exception as e:
        print(f"[saves] Error reading thumbnail from {save_path}: {e}")
        return None


def get_save_lot_image_data(save_path, zone_id, size='thumb'):
    """
    Извлекает превью участка (lot preview / thumbnail) из контейнера сохранения DBPF.
    Ресурсы лотов в сохранении TS4:
      - 0x00000012: высокое разрешение (750x630 JPEG, снимки сохраненных участков)
      - 0x0000000F: изометрическая миниатюра участка (256x256 JPEG)
    Instance ID ресурса равен Zone ID (uint64).
    """
    if not os.path.isfile(save_path):
        return None
    try:
        zid = int(zone_id)
        if not zid:
            return None
    except Exception:
        return None

    try:
        pkg = open_package(save_path)
        types_to_try = [0x00000012, 0x0000000F] if size == 'full' else [0x0000000F, 0x00000012]
        for t in types_to_try:
            matches = [e for e in pkg.by_type(t) if e.instance == zid]
            if matches:
                return pkg.read(matches[0])
    except Exception as e:
        print(f"[saves] Error reading lot image for zone {zone_id} from {save_path}: {e}")
    return None


def read_save_title_fast(save_path):
    """
    Быстрое извлечение имени сохранения из Field 2 без полного парсинга всех сущностей.
    """
    try:
        pkg = open_package(save_path)
        ed_list = pkg.by_type(TYPE_SAVE_DATA)
        if not ed_list:
            return None
        data = pkg.read(ed_list[0])
        pos = 0
        length = len(data)
        f2_data = None
        while pos < length:
            tag, pos = read_varint(data, pos)
            fn = tag >> 3
            wt = tag & 0x07
            if wt == 0:
                _, pos = read_varint(data, pos)
            elif wt == 1:
                pos += 8
            elif wt == 2:
                l, pos = read_varint(data, pos)
                if fn == 2:
                    f2_data = data[pos:pos+l]
                    break
                pos += l
            elif wt == 5:
                pos += 4
            if fn > 2:
                break

        if f2_data:
            f2_sub = parse_protobuf_fields(f2_data)
            if 9 in f2_sub:
                raw_title = f2_sub[9][0][1]
                dec = decode_string_clean(raw_title)
                if dec:
                    return dec
    except Exception:
        pass
    return None


_SAVES_COUNT_CACHE = {'dir': None, 'mtime': 0, 'count': 0}


def count_save_slots(saves_dir):
    """
    Мгновенный подсчет количества слотов сохранений в папке saves (< 1 мс)
    без открытия DBPF архивов и без распаковки превью-изображений.
    Использует кэширование по mtime папки saves.
    """
    if not saves_dir or not os.path.isdir(saves_dir):
        return 0
    norm_dir = os.path.normcase(os.path.abspath(saves_dir))
    try:
        cur_mtime = os.stat(saves_dir).st_mtime
    except OSError:
        cur_mtime = 0

    with _CACHE_LOCK:
        if _SAVES_COUNT_CACHE['dir'] == norm_dir and cur_mtime > 0 and abs(_SAVES_COUNT_CACHE['mtime'] - cur_mtime) < 0.001:
            return _SAVES_COUNT_CACHE['count']

    slots = set()
    backups = 0
    try:
        with os.scandir(saves_dir) as entries:
            for entry in entries:
                if not entry.is_file():
                    continue
                name = entry.name
                if name.endswith('.tmp'):
                    continue
                if re.match(r'^(Slot_[0-9a-fA-F]+)\.save\.pre_tex_del_(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})(\d{2})$', name, re.IGNORECASE):
                    backups += 1
                    continue
                m = re.match(r'^(Slot_[0-9a-fA-F]+)\.save(\.ver[0-9]+)?$', name, re.IGNORECASE)
                if m:
                    slots.add(m.group(1).lower())
    except Exception:
        return 0

    total = len(slots) + backups
    with _CACHE_LOCK:
        _SAVES_COUNT_CACHE['dir'] = norm_dir
        _SAVES_COUNT_CACHE['mtime'] = cur_mtime
        _SAVES_COUNT_CACHE['count'] = total
    return total


def scan_saves(saves_dir):
    """
    Молниеносное сканирование сохранений (< 200 мс для всех слотов):
    - Группирует файлы по слотам (Slot_XXXXXXXX.save) и находит все резервные версии (.ver0 - .ver4).
    - Извлекает и кэширует обложки из ресурса 0x14.
    - Быстро подтягивает название из кэша или файла.
    """
    if not saves_dir or not os.path.isdir(saves_dir):
        return []

    slots_map = {}
    backup_cards = []
    uncached_slots = []

    try:
        with os.scandir(saves_dir) as entries:
            for entry in entries:
                if not entry.is_file():
                    continue
                name = entry.name
                if name.endswith('.tmp'):
                    continue

                # Backup save created during texture deletion (e.g. Slot_00000002.save.pre_tex_del_20261022_211853)
                m_backup = re.match(r'^(Slot_[0-9a-fA-F]+)\.save\.pre_tex_del_(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})(\d{2})$', name, re.IGNORECASE)
                if m_backup:
                    parent_slot_base = m_backup.group(1)
                    year, month, day, hour, minute, second = m_backup.groups()[1:]
                    backup_date_formatted = f"{day}.{month}.{year} {hour}:{minute}:{second}"
                    slot_id_match = re.search(r'Slot_0*([0-9a-fA-F]+)', parent_slot_base, re.IGNORECASE)
                    slot_display_id = slot_id_match.group(1).upper() if slot_id_match else parent_slot_base

                    b_stat = entry.stat()
                    b_file_info = {
                        'name': name,
                        'path': entry.path,
                        'isMain': True,
                        'versionTag': 'backup',
                        'size': b_stat.st_size,
                        'sizeFormatted': format_bytes_human(b_stat.st_size),
                        'mtime': b_stat.st_mtime,
                        'mtimeFormatted': datetime.fromtimestamp(b_stat.st_mtime).strftime('%d.%m.%Y %H:%M:%S'),
                    }

                    b_cache_key = f"{entry.path}_{b_stat.st_mtime}_{b_stat.st_size}"
                    b_save_title = f"Slot {slot_display_id}"
                    b_active_hh_name = None

                    with _CACHE_LOCK:
                        b_cached = _SAVES_CACHE.get(b_cache_key)
                        if b_cached:
                            b_save_title = b_cached.get('saveTitle') or b_save_title
                            b_active_hh_name = b_cached.get('activeHouseholdName')
                        else:
                            uncached_slots.append((b_cache_key, entry.path, slot_display_id))

                    thumb_cache_png = os.path.join(SAVES_CACHE_DIR, f"{name}.png")
                    thumb_cache_jpg = os.path.join(SAVES_CACHE_DIR, f"{name}.jpg")
                    if os.path.isfile(thumb_cache_jpg):
                        try: os.remove(thumb_cache_jpg)
                        except OSError: pass

                    b_has_thumb = os.path.isfile(thumb_cache_png) and os.path.getsize(thumb_cache_png) > 0
                    if not b_has_thumb:
                        parent_thumb = os.path.join(SAVES_CACHE_DIR, f"{parent_slot_base}.png")
                        if os.path.isfile(parent_thumb) and os.path.getsize(parent_thumb) > 0:
                            try:
                                shutil.copy2(parent_thumb, thumb_cache_png)
                                b_has_thumb = True
                            except Exception:
                                pass
                        if not b_has_thumb:
                            b_thumb_data = get_save_thumbnail_data(entry.path)
                            if b_thumb_data:
                                tmp_cache = os.path.join(SAVES_CACHE_DIR, f"tmp_{uuid.uuid4().hex}_{name}.png")
                                try:
                                    with open(tmp_cache, 'wb') as f:
                                        f.write(b_thumb_data)
                                    os.replace(tmp_cache, thumb_cache_png)
                                    b_has_thumb = True
                                except Exception:
                                    if os.path.isfile(tmp_cache):
                                        try: os.remove(tmp_cache)
                                        except OSError: pass

                    b_card = {
                        'name': b_save_title,
                        'relPath': f"__saves__/{name}",
                        'isSaves': True,
                        'is_saves': True,
                        'isBackup': True,
                        'backupType': 'tex_del',
                        'backupDateFormatted': backup_date_formatted,
                        'parentSlotBase': parent_slot_base,
                        'size': b_stat.st_size,
                        'slotBase': name,
                        'slotId': slot_display_id,
                        'saveTitle': b_save_title,
                        'activeHouseholdName': b_active_hh_name,
                        'mainFile': b_file_info,
                        'versionsCount': 0,
                        'versions': [],
                        'totalSize': b_stat.st_size,
                        'totalSizeFormatted': format_bytes_human(b_stat.st_size),
                        'mtime': b_stat.st_mtime,
                        'mtimeFormatted': datetime.fromtimestamp(b_stat.st_mtime).strftime('%d.%m.%Y %H:%M'),
                        'hasThumbnail': b_has_thumb,
                        'thumbUrl': f"/api/saves/thumbnail?slot_base={name}&v=4&t={int(b_stat.st_mtime)}" if b_has_thumb else None
                    }
                    backup_cards.append(b_card)
                    continue

                m = re.match(r'^(Slot_[0-9a-fA-F]+)\.save(\.ver[0-9]+)?$', name, re.IGNORECASE)
                if not m:
                    continue

                slot_base = m.group(1)
                ver_ext = m.group(2)

                if slot_base not in slots_map:
                    slots_map[slot_base] = {
                        'baseFile': None,
                        'versions': []
                    }

                stat = entry.stat()
                file_info = {
                    'name': name,
                    'path': entry.path,
                    'isMain': (ver_ext is None),
                    'versionTag': ver_ext.replace('.', '') if ver_ext else 'active',
                    'size': stat.st_size,
                    'sizeFormatted': format_bytes_human(stat.st_size),
                    'mtime': stat.st_mtime,
                    'mtimeFormatted': datetime.fromtimestamp(stat.st_mtime).strftime('%d.%m.%Y %H:%M:%S'),
                }

                if ver_ext is None:
                    slots_map[slot_base]['baseFile'] = file_info
                else:
                    slots_map[slot_base]['versions'].append(file_info)
    except Exception as e:
        print(f"[saves] Error scanning saves dir {saves_dir}: {e}")
        return []

    result = []

    for slot_base, data in slots_map.items():
        base_file = data['baseFile']
        if not base_file and data['versions']:
            sorted_vers = sorted(data['versions'], key=lambda x: x['mtime'], reverse=True)
            base_file = sorted_vers[0]

        if not base_file:
            continue

        versions_list = sorted(data['versions'], key=lambda x: x['name'])
        total_size = base_file['size'] + sum(v['size'] for v in versions_list)

        slot_id_match = re.search(r'Slot_0*([0-9a-fA-F]+)', slot_base, re.IGNORECASE)
        slot_display_id = slot_id_match.group(1).upper() if slot_id_match else slot_base

        cache_key = f"{base_file['path']}_{base_file['mtime']}_{base_file['size']}"
        save_title = f"Slot {slot_display_id}"
        active_hh_name = None

        with _CACHE_LOCK:
            cached = _SAVES_CACHE.get(cache_key)
            if cached:
                save_title = cached.get('saveTitle') or save_title
                active_hh_name = cached.get('activeHouseholdName')
            else:
                uncached_slots.append((cache_key, base_file['path'], slot_display_id))

        thumb_cache_png = os.path.join(SAVES_CACHE_DIR, f"{slot_base}.png")
        thumb_cache_jpg = os.path.join(SAVES_CACHE_DIR, f"{slot_base}.jpg")
        if os.path.isfile(thumb_cache_jpg):
            try:
                os.remove(thumb_cache_jpg)
            except OSError:
                pass

        has_thumb = os.path.isfile(thumb_cache_png) and os.path.getsize(thumb_cache_png) > 0
        if not has_thumb:
            thumb_data = get_save_thumbnail_data(base_file['path'])
            if thumb_data:
                tmp_cache = os.path.join(SAVES_CACHE_DIR, f"tmp_{uuid.uuid4().hex}_{slot_base}.png")
                try:
                    with open(tmp_cache, 'wb') as f:
                        f.write(thumb_data)
                    os.replace(tmp_cache, thumb_cache_png)
                    has_thumb = True
                except Exception:
                    if os.path.isfile(tmp_cache):
                        try:
                            os.remove(tmp_cache)
                        except OSError:
                            pass

        card = {
            'name': save_title,
            'relPath': f"__saves__/{slot_base}",
            'isSaves': True,
            'is_saves': True,
            'size': total_size,
            'slotBase': slot_base,
            'slotId': slot_display_id,
            'saveTitle': save_title,
            'activeHouseholdName': active_hh_name,
            'mainFile': base_file,
            'versionsCount': len(versions_list),
            'versions': versions_list,
            'totalSize': total_size,
            'totalSizeFormatted': format_bytes_human(total_size),
            'mtime': base_file['mtime'],
            'mtimeFormatted': datetime.fromtimestamp(base_file['mtime']).strftime('%d.%m.%Y %H:%M'),
            'hasThumbnail': has_thumb,
            'thumbUrl': f"/api/saves/thumbnail?slot_base={slot_base}&v=4&t={int(base_file['mtime'])}" if has_thumb else None
        }
        result.append(card)

    # В фоновом потоке обогащаем имена сохранений, если есть некэшированные
    if uncached_slots:
        threading.Thread(target=_bg_enrich_titles, args=(uncached_slots,), daemon=True).start()

    result.extend(backup_cards)
    result.sort(key=lambda x: x['mtime'], reverse=True)

    # Фоновый предпрогрев кэша самого свежего сохранения (то, которое с наибольшей вероятностью откроют)
    if result:
        latest_card = result[0]
        latest_file = latest_card.get('mainFile')
        if latest_file and latest_file.get('path'):
            threading.Thread(
                target=_bg_prewarm_latest_save,
                args=(latest_file['path'], latest_file['mtime'], latest_file['size']),
                daemon=True
            ).start()

    return result


def _bg_prewarm_latest_save(save_path, mtime, file_size):
    """Фоновый прогрев кэша деталей и текстур для самого свежего сохранения."""
    try:
        from ts4 import paths
        mods_dir = getattr(paths, 'MODS_DIR', None)
        if not cache_db.get_save_full_cache(save_path, mtime, file_size, current_mods_dir=mods_dir):
            get_save_full_details(save_path, mods_dir=mods_dir)
            get_save_custom_textures(save_path)
    except Exception:
        pass


def _bg_enrich_titles(uncached_slots):
    """Фоновое считывание заголовков некэшированных слотов без задержки выдачи API."""
    changed = False
    for cache_key, path, slot_display_id in uncached_slots:
        try:
            title = read_save_title_fast(path)
            if title:
                with _CACHE_LOCK:
                    _SAVES_CACHE[cache_key] = {'saveTitle': title}
                changed = True
        except Exception:
            pass
    if changed:
        with _CACHE_LOCK:
            _save_cache()


_save_progress_lock = threading.Lock()
_save_load_progress = {}

def update_save_load_progress(path_or_slot, percent, stage, detail=''):
    if not path_or_slot:
        return
    import time
    key = str(path_or_slot).strip().replace('\\', '/').lower().rstrip('/')
    with _save_progress_lock:
        _save_load_progress[key] = {
            'percent': max(0, min(100, int(percent))),
            'stage': stage,
            'detail': detail,
            'updatedAt': time.time()
        }

def get_save_load_progress(path_or_slot):
    if not path_or_slot:
        return {'percent': 0, 'stage': '', 'detail': ''}
    key = str(path_or_slot).strip().replace('\\', '/').lower().rstrip('/')
    key_basename = os.path.basename(key)
    with _save_progress_lock:
        if key in _save_load_progress:
            return dict(_save_load_progress[key])
        if key_basename in _save_load_progress:
            return dict(_save_load_progress[key_basename])
        for k, v in _save_load_progress.items():
            if key == k or key in k or k in key or key_basename in k or k in key_basename:
                return dict(v)
        return {'percent': 0, 'stage': '', 'detail': ''}


def _parse_u64_proto_val(entry):
    if not entry:
        return 0
    vt, val = entry
    if vt == 'varint' and isinstance(val, int):
        return val if val > 0 else 0
    if isinstance(val, (bytes, bytearray)) and len(val) == 8:
        iv = int.from_bytes(val, 'little')
        return iv if iv > 0 else 0
    return 0


def _extract_sim_genealogy_fields(s_sub, self_sim_id=None):
    """Извлекает родственные и партнерские связи (мать, отец, бабушки/дедушки, супруг/а, жених/невеста)."""
    spouse_id = ''
    fiance_id = ''
    mother_id = ''
    father_id = ''
    grandparents = {}

    if 15 in s_sub and s_sub[15]:
        sp_val = _parse_u64_proto_val(s_sub[15][0])
        if sp_val and sp_val != self_sim_id:
            spouse_id = str(sp_val)

    if 68 in s_sub and s_sub[68]:
        fi_val = _parse_u64_proto_val(s_sub[68][0])
        if fi_val and fi_val != self_sim_id:
            fiance_id = str(fi_val)

    if 30 in s_sub and s_sub[30]:
        for _, b30 in s_sub[30]:
            if not isinstance(b30, (bytes, bytearray)):
                continue
            try:
                s30 = parse_protobuf_fields(b30)
                if 14 not in s30:
                    continue
                for _, b14 in s30[14]:
                    if not isinstance(b14, (bytes, bytearray)):
                        continue
                    s14 = parse_protobuf_fields(b14)
                    for _, rb in s14.get(1, []):
                        if not isinstance(rb, (bytes, bytearray)):
                            continue
                        rsub = parse_protobuf_fields(rb)
                        rt_list = rsub.get(1)
                        tid_list = rsub.get(2)
                        if not rt_list or not tid_list:
                            continue
                        rt = rt_list[0][1]
                        tid = _parse_u64_proto_val(tid_list[0])
                        if not tid or tid == self_sim_id:
                            continue
                        tid_str = str(tid)
                        if rt == 0 and not mother_id:
                            mother_id = tid_str
                        elif rt == 1 and not father_id:
                            father_id = tid_str
                        elif rt == 2:
                            grandparents['mothersMom'] = tid_str
                        elif rt == 3:
                            grandparents['mothersDad'] = tid_str
                        elif rt == 4:
                            grandparents['fathersMom'] = tid_str
                        elif rt == 5:
                            grandparents['fathersDad'] = tid_str
            except Exception:
                pass

    return {
        'motherId': mother_id,
        'fatherId': father_id,
        'grandparents': grandparents,
        'spouseId': spouse_id,
        'fianceId': fiance_id,
    }


def _build_genealogy_payload(all_sims_by_id, households):
    """Формирует единый граф родословных по всему сохранению и статистику династий по семьям."""
    sims_dict = {}
    for sid_key, s in (all_sims_by_id or {}).items():
        sid_str = str(s.get('simId') or sid_key or '').strip()
        if not sid_str:
            continue
        gp_raw = s.get('grandparents') or {}
        sims_dict[sid_str] = {
            'simId': sid_str,
            'firstName': s.get('firstName', ''),
            'lastName': s.get('lastName', ''),
            'fullName': s.get('fullName', 'Сим'),
            'gender': s.get('gender', 'female'),
            'age': s.get('age', 'adult'),
            'species': s.get('species', 'human'),
            'occult': s.get('occult', ''),
            'simType': s.get('simType', s.get('species', 'human')),
            'isGhost': bool(s.get('isGhost') or s.get('occult') == 'ghost'),
            'householdId': str(s.get('householdId') or ''),
            'householdName': s.get('householdName', ''),
            'casPartsCount': int(s.get('casPartsCount') or 0),
            'motherId': str(s.get('motherId') or ''),
            'fatherId': str(s.get('fatherId') or ''),
            'grandparents': {str(k): str(v) for k, v in gp_raw.items() if v} if isinstance(gp_raw, dict) else {},
            'spouseId': str(s.get('spouseId') or ''),
            'fianceId': str(s.get('fianceId') or ''),
        }

    # Symmetrize spouse / fiance references
    for sid, s in sims_dict.items():
        sp = s['spouseId']
        if sp and sp != sid and sp in sims_dict and not sims_dict[sp]['spouseId']:
            sims_dict[sp]['spouseId'] = sid
        fi = s['fianceId']
        if fi and fi != sid and fi in sims_dict and not sims_dict[fi]['fianceId']:
            sims_dict[fi]['fianceId'] = sid

    # Build adjacency graph (directed parent->child, undirected partner, including grandparent fallback links)
    neighbors = {}  # node_id -> set of (other_id, delta_gen)
    def add_link(u, v, delta_uv):
        if not u or not v or u == v:
            return
        neighbors.setdefault(u, []).append((v, delta_uv))
        neighbors.setdefault(v, []).append((u, -delta_uv))

    sims_with_links = 0
    for sid, s in sims_dict.items():
        has_link = False
        m_id = s['motherId']
        f_id = s['fatherId']
        gp = s['grandparents']
        if m_id:
            add_link(m_id, sid, 1)
            has_link = True
        if f_id:
            add_link(f_id, sid, 1)
            has_link = True
        # Grandparent links attach via mother/father (or placeholder if culled)
        if gp.get('mothersMom') or gp.get('mothersDad'):
            m_node = m_id or f"__vp_{sid}_m"
            if not m_id:
                add_link(m_node, sid, 1)
            if gp.get('mothersMom'):
                add_link(gp['mothersMom'], m_node, 1)
                has_link = True
            if gp.get('mothersDad'):
                add_link(gp['mothersDad'], m_node, 1)
                has_link = True
        if gp.get('fathersMom') or gp.get('fathersDad'):
            f_node = f_id or f"__vp_{sid}_f"
            if not f_id:
                add_link(f_node, sid, 1)
            if gp.get('fathersMom'):
                add_link(gp['fathersMom'], f_node, 1)
                has_link = True
            if gp.get('fathersDad'):
                add_link(gp['fathersDad'], f_node, 1)
                has_link = True

        sp = s['spouseId']
        if sp and sp != sid:
            add_link(sid, sp, 0)
            has_link = True
        fi = s['fianceId']
        if fi and fi != sid:
            add_link(sid, fi, 0)
            has_link = True

        if has_link:
            sims_with_links += 1

    # Connected component BFS per seed
    comp_cache = {}  # node_id -> (component_real_sids_list, gen_span)
    for node_id in list(sims_dict.keys()):
        if node_id in comp_cache:
            continue
        if node_id not in neighbors:
            comp_cache[node_id] = ([node_id], 1)
            continue
        visited = {node_id: 0}
        queue = [node_id]
        qi = 0
        while qi < len(queue) and len(visited) < 600:
            cur = queue[qi]
            qi += 1
            cur_g = visited[cur]
            for nxt, dg in neighbors.get(cur, ()):
                if nxt not in visited:
                    visited[nxt] = cur_g + dg
                    queue.append(nxt)
        real_nodes = [nid for nid in visited if not nid.startswith('__vp_') and nid in sims_dict]
        gens = list(visited.values())
        span = (max(gens) - min(gens) + 1) if gens else 1
        info = (real_nodes, span)
        for nid in real_nodes:
            comp_cache[nid] = info

    household_stats = {}
    top_dynasties = []

    for hh in (households or []):
        hh_id = str(hh.get('householdId') or '')
        if not hh_id:
            continue
        members = hh.get('members') or []
        member_ids = [str(m.get('simId') or '') for m in members if m.get('simId')]
        # Prefer human/occult members for dynasty generation calculation if household has any
        human_member_ids = [
            mid for mid in member_ids
            if mid in sims_dict and sims_dict[mid].get('species', 'human') == 'human'
        ]
        eval_ids = human_member_ids or [mid for mid in member_ids if mid in sims_dict]

        best_span = 1
        union_clan = set()
        has_partner_or_blood_in_hh = False
        for mid in eval_ids:
            real_nodes, span = comp_cache.get(mid, ([mid], 1))
            if span > best_span:
                best_span = span
            union_clan.update(real_nodes)
            if len(real_nodes) > 1:
                has_partner_or_blood_in_hh = True

        ext_relatives = sum(
            1 for nid in union_clan
            if sims_dict.get(nid, {}).get('householdId', '') != hh_id
        )
        clan_size = max(len(union_clan), len(member_ids))
        has_tree = bool(best_span >= 2 or ext_relatives > 0 or has_partner_or_blood_in_hh)

        household_stats[hh_id] = {
            'generationsCount': best_span,
            'clanSize': clan_size,
            'externalRelativesCount': ext_relatives,
            'hasTree': has_tree,
        }

        if best_span >= 2:
            top_dynasties.append({
                'householdId': hh_id,
                'name': hh.get('name', 'Семья'),
                'worldName': hh.get('worldName', ''),
                'isPlayed': bool(hh.get('isPlayed') or hh.get('isActive')),
                'isActive': bool(hh.get('isActive')),
                'generationsCount': best_span,
                'clanSize': clan_size,
                'membersCount': len(members),
            })

    top_dynasties.sort(key=lambda d: (-d['generationsCount'], -d['clanSize'], d['name'].lower()))

    return {
        'sims': sims_dict,
        'householdStats': household_stats,
        'topDynasties': top_dynasties[:20],
        'totalSims': len(sims_dict),
        'simsWithLinks': sims_with_links,
    }


def get_save_genealogy_fast(save_path):
    """Быстрое извлечение графа родословных сохранения без полного сканирования CC-модов и участков."""
    if not save_path or not os.path.isfile(save_path):
        return None
    try:
        pkg = open_package(save_path)
        ed_list = pkg.by_type(TYPE_SAVE_DATA)
        if not ed_list:
            return {'sims': {}, 'householdStats': {}, 'topDynasties': [], 'totalSims': 0, 'simsWithLinks': 0}

        fields = parse_protobuf_fields(pkg.read(ed_list[0]))
        active_hh_id = None
        f2_list = fields.get(2, [])
        if f2_list:
            f2_sub = parse_protobuf_fields(f2_list[0][1])
            if 11 in f2_sub and f2_sub[11][0][0] == 'varint':
                active_hh_id = f2_sub[11][0][1]

        all_sims_by_id = {}
        sims_by_household = {}

        for _, sim_bytes in fields.get(6, []):
            s_sub = parse_protobuf_fields(sim_bytes)
            sim_id_raw = s_sub.get(1, [(None, None)])[0][1]
            sim_id = int.from_bytes(sim_id_raw, 'little') if isinstance(sim_id_raw, (bytes, bytearray)) and len(sim_id_raw) == 8 else sim_id_raw
            if sim_id is None:
                continue

            hh_id_raw = s_sub.get(4, [(None, None)])[0][1]
            hh_id = int.from_bytes(hh_id_raw, 'little') if isinstance(hh_id_raw, (bytes, bytearray)) and len(hh_id_raw) == 8 else hh_id_raw
            if hh_id is None:
                hh_id_raw2 = s_sub.get(2, [(None, None)])[0][1]
                hh_id = int.from_bytes(hh_id_raw2, 'little') if isinstance(hh_id_raw2, (bytes, bytearray)) and len(hh_id_raw2) == 8 else hh_id_raw2

            first_name = decode_string_clean(s_sub.get(5, [(None, b'')])[0][1])
            last_name = decode_string_clean(s_sub.get(6, [(None, b'')])[0][1])
            full_name = f"{first_name} {last_name}".strip() or "Сим"

            gender_raw = s_sub.get(7, [(None, 0)])[0][1]
            gender_val = int.from_bytes(gender_raw, 'little') if isinstance(gender_raw, (bytes, bytearray)) else (gender_raw or 0)
            gender_str = "female" if (gender_val & 0x2000) else "male"

            age_raw = s_sub.get(8, [(None, 0)])[0][1]
            age_val = int.from_bytes(age_raw, 'little') if isinstance(age_raw, (bytes, bytearray)) else (age_raw or 0)
            age_str = "adult"
            if age_val & 0x01: age_str = "baby"
            elif age_val & 0x02: age_str = "toddler"
            elif age_val & 0x04: age_str = "child"
            elif age_val & 0x08: age_str = "teen"
            elif age_val & 0x10: age_str = "young_adult"
            elif age_val & 0x20: age_str = "adult"
            elif age_val & 0x40: age_str = "elder"
            elif age_val & 0x80: age_str = "infant"

            sp_val = s_sub[60][0][1] if (60 in s_sub and s_sub[60][0][0] == 'varint') else 1
            species_str = 'human'
            if sp_val == 2: species_str = 'dog'
            elif sp_val == 3: species_str = 'cat'
            elif sp_val == 4: species_str = 'horse'
            elif sp_val == 6: species_str = 'small_dog'

            traits = set()
            if 47 in s_sub:
                try:
                    f47 = parse_protobuf_fields(s_sub[47][0][1])
                    if 20 in f47:
                        r20 = f47[20][0][1]
                        v20 = int.from_bytes(r20, 'little') if isinstance(r20, (bytes, bytearray)) else r20
                        if v20:
                            traits.add(v20)
                    for _, b22 in f47.get(22, []):
                        for _, b3 in parse_protobuf_fields(b22).get(3, []):
                            for _, v1 in parse_protobuf_fields(b3).get(1, []):
                                if isinstance(v1, int):
                                    traits.add(v1)
                except Exception:
                    pass

            occult_str = ''
            if species_str == 'human':
                if 153543 in traits or 153867 in traits or any(150000 <= t <= 155000 for t in traits):
                    occult_str = 'vampire'
                elif 289881 in traits or 276222 in traits or any(284000 <= t <= 290000 for t in traits):
                    occult_str = 'werewolf'
                elif 213061 in traits or any(213000 <= t <= 221000 for t in traits):
                    occult_str = 'spellcaster'
                elif 199043 in traits or 199044 in traits or any(199000 <= t <= 201000 for t in traits):
                    occult_str = 'mermaid'
                elif 102785 in traits or 102786 in traits:
                    occult_str = 'alien'
                elif 218438 in traits or 218439 in traits:
                    occult_str = 'servo'
                elif any(t in (102448, 168514, 182185) for t in traits):
                    occult_str = 'ghost'

            sim_type_str = occult_str if occult_str else species_str
            gen_fields = _extract_sim_genealogy_fields(s_sub, sim_id)
            hh_id_str = str(hh_id) if hh_id is not None else ''
            sim_obj = {
                'simId': str(sim_id),
                'firstName': first_name,
                'lastName': last_name,
                'fullName': full_name,
                'gender': gender_str,
                'age': age_str,
                'species': species_str,
                'occult': occult_str,
                'simType': sim_type_str,
                'isGhost': (occult_str == 'ghost'),
                'householdId': hh_id_str,
                'householdName': '',
                'casPartsCount': 0,
                'motherId': gen_fields['motherId'],
                'fatherId': gen_fields['fatherId'],
                'grandparents': gen_fields['grandparents'],
                'spouseId': gen_fields['spouseId'],
                'fianceId': gen_fields['fianceId'],
            }
            all_sims_by_id[sim_id] = sim_obj
            if hh_id is not None:
                sims_by_household.setdefault(hh_id_str, []).append(sim_obj)

        households = []
        for _, h_bytes in fields.get(5, []):
            h_sub = parse_protobuf_fields(h_bytes)
            h_id_raw = h_sub.get(2, [(None, None)])[0][1]
            h_id = int.from_bytes(h_id_raw, 'little') if isinstance(h_id_raw, (bytes, bytearray)) and len(h_id_raw) == 8 else h_id_raw
            if h_id is None:
                h_id_raw4 = h_sub.get(4, [(None, None)])[0][1]
                h_id = int.from_bytes(h_id_raw4, 'little') if isinstance(h_id_raw4, (bytes, bytearray)) and len(h_id_raw4) == 8 else h_id_raw4

            h_alt_raw = h_sub.get(4, [(None, None)])[0][1]
            h_alt_id = int.from_bytes(h_alt_raw, 'little') if isinstance(h_alt_raw, (bytes, bytearray)) and len(h_alt_raw) == 8 else h_alt_raw
            h_name_raw = h_sub.get(3, [(None, b'')])[0][1]
            h_name = decode_string_clean(h_name_raw) if h_name_raw else 'Семья'
            hh_id_str = str(h_id) if h_id is not None else ''

            member_sim_ids = []
            for _, f11_raw in h_sub.get(11, []):
                f11_sub = parse_protobuf_fields(f11_raw)
                for _, s_chunk in f11_sub.get(1, []):
                    if isinstance(s_chunk, (bytes, bytearray)):
                        for j in range(0, len(s_chunk), 8):
                            if j + 8 <= len(s_chunk):
                                sid_val = int.from_bytes(s_chunk[j:j+8], 'little')
                                if sid_val not in member_sim_ids:
                                    member_sim_ids.append(sid_val)
            members = [all_sims_by_id[sid] for sid in member_sim_ids if sid in all_sims_by_id] if member_sim_ids else sims_by_household.get(hh_id_str, [])
            is_active = bool(active_hh_id and (h_id == active_hh_id or h_alt_id == active_hh_id))
            is_played_flag = bool(31 in h_sub and h_sub[31][0][0] == 'varint' and h_sub[31][0][1])
            is_played = is_active or is_played_flag
            funds = h_sub[5][0][1] if (5 in h_sub and h_sub[5][0][0] == 'varint') else 0
            hh_desc = decode_string_clean(h_sub.get(18, [(None, b'')])[0][1])
            if not members and not is_active and funds == 0 and not hh_desc:
                continue
            for m in members:
                if not m.get('householdId'):
                    m['householdId'] = hh_id_str
                m['householdName'] = h_name
            households.append({
                'householdId': hh_id_str,
                'name': h_name,
                'isPlayed': is_played,
                'isActive': is_active,
                'worldName': '',
                'members': members,
            })

        hh_id_to_name = {hh['householdId']: hh['name'] for hh in households}
        for s_obj in all_sims_by_id.values():
            hid = s_obj.get('householdId', '')
            if hid in hh_id_to_name:
                s_obj['householdName'] = hh_id_to_name[hid]

        return _build_genealogy_payload(all_sims_by_id, households)
    except Exception as e:
        print(f"[saves] Error in get_save_genealogy_fast({save_path}): {e}")
        return None


def get_save_full_details(save_path, mods_dir=None, force=False):
    """
    Полный детальный анализ сохранения для модального окна:
    - Играемая семья и ее члены (симы, возраст, черты, используемый CC)
    - Список всех семей в сохранении
    - Список городов и участков
    - Список используемого CC сопоставленный с casp_index в mods_dir
    - Список всех резервных версий сохранения
    Использует персистентный SQLite кэш (saves_full_cache) для мгновенного открытия.
    """
    if not os.path.isfile(save_path):
        return None

    st = os.stat(save_path)
    file_size = st.st_size
    mtime = st.st_mtime

    progress_keys = set()
    if save_path:
        norm_path = save_path.replace('\\', '/').lower().rstrip('/')
        progress_keys.add(norm_path)
        base_file = os.path.basename(norm_path)
        progress_keys.add(base_file)
        if base_file.endswith('.save'):
            progress_keys.add(base_file[:-5])

    slot_base_temp = re.match(r'^(Slot_[0-9a-fA-F]+)', os.path.basename(save_path), re.IGNORECASE)
    slot_base_name_temp = slot_base_temp.group(1) if slot_base_temp else os.path.splitext(os.path.basename(save_path))[0]
    if slot_base_name_temp:
        sbn = slot_base_name_temp.lower().strip()
        progress_keys.add(sbn)
        progress_keys.add(f"{sbn}.save")

    def _report_progress(pct, stage, detail=''):
        for pk in progress_keys:
            update_save_load_progress(pk, pct, stage, detail)

    _report_progress(5, 'reading_files', 'Чтение файла сохранения...')

    # 1. Проверяем персистентный SQLite кэш (мгновенный возврат при неизмененном файле)
    if not force and mtime > 0:
        cached = cache_db.get_save_full_cache(save_path, mtime, file_size, current_mods_dir=mods_dir)
        if cached and 'usedCcStats' in cached:
            if 'genealogy' not in cached:
                try:
                    cached['genealogy'] = get_save_genealogy_fast(save_path)
                    cache_db.save_save_full_cache(save_path, mtime, file_size, cached, current_mods_dir=mods_dir)
                except Exception as ge:
                    print(f"[saves] Error backfilling genealogy for cached save: {ge}")
            _report_progress(100, 'done', 'Загрузка завершена')
            return cached

    _report_progress(10, 'scanning_versions', 'Поиск резервных копий и версий сохранения...')

    slot_dir = os.path.dirname(save_path)
    slot_base = re.match(r'^(Slot_[0-9a-fA-F]+)', os.path.basename(save_path), re.IGNORECASE)
    slot_base_name = slot_base.group(1) if slot_base else os.path.splitext(os.path.basename(save_path))[0]

    slot_id_match = re.search(r'Slot_0*([0-9a-fA-F]+)', slot_base_name, re.IGNORECASE)
    slot_display_id = slot_id_match.group(1).upper() if slot_id_match else slot_base_name

    formatted_date = datetime.fromtimestamp(mtime).strftime('%d.%m.%Y %H:%M')

    save_title = f"Slot {slot_display_id}"
    active_hh_id = None
    active_hh_name = None

    versions = []
    try:
        with os.scandir(slot_dir) as entries:
            for entry in entries:
                if not entry.is_file():
                    continue
                name = entry.name
                if name.startswith(slot_base_name) and (name.endswith('.save') or '.save.ver' in name):
                    v_st = entry.stat()
                    ver_m = re.search(r'\.save\.ver([0-9]+)$', name, re.IGNORECASE)
                    ver_tag = f"ver{ver_m.group(1)}" if ver_m else "active"
                    versions.append({
                        'name': name,
                        'path': entry.path,
                        'isMain': (name == f"{slot_base_name}.save"),
                        'versionTag': ver_tag,
                        'version': ver_tag,
                        'versionIndex': int(ver_m.group(1)) if ver_m else -1,
                        'size': v_st.st_size,
                        'sizeFormatted': format_bytes_human(v_st.st_size),
                        'mtime': v_st.st_mtime,
                        'mtimeFormatted': datetime.fromtimestamp(v_st.st_mtime).strftime('%d.%m.%Y %H:%M:%S'),
                    })
    except Exception as e:
        print(f"[saves] Error listing versions: {e}")

    versions.sort(key=lambda x: x['mtime'], reverse=True)

    worlds = []
    households = []
    all_sims_by_id = {}
    sims_by_household = {}
    all_sim_part_ids = set()
    part_to_sims = {}
    lot_inst_to_lots = {}

    try:
        pkg = open_package(save_path)
        lot_thumbs_f = {e.instance for e in pkg.by_type(0x0000000F)}
        lot_thumbs_12 = {e.instance for e in pkg.by_type(0x00000012)}
        ed_list = pkg.by_type(TYPE_SAVE_DATA)
        if ed_list:
            data = pkg.read(ed_list[0])
            fields = parse_protobuf_fields(data)

            # Field 2: AccountData / SaveSlotData
            f2_list = fields.get(2, [])
            if f2_list:
                f2_sub = parse_protobuf_fields(f2_list[0][1])
                if 9 in f2_sub:
                    raw_title = f2_sub[9][0][1]
                    dec = decode_string_clean(raw_title)
                    if dec:
                        save_title = dec
                if 11 in f2_sub and f2_sub[11][0][0] == 'varint':
                    active_hh_id = f2_sub[11][0][1]

            # Field 7: ZoneData (lot names, descriptions, residential vs community, beds, baths)
            zone_data_map = {}
            for vt, b in fields.get(7, []):
                zsub = parse_protobuf_fields(b)
                zid = int.from_bytes(zsub[1][0][1], 'little') if 1 in zsub and len(zsub[1][0][1]) == 8 else 0
                if zid:
                    zname = decode_string_clean(zsub[2][0][1]) if 2 in zsub and zsub[2][0][0] == 'delimited' else ''
                    zdesc = decode_string_clean(zsub[14][0][1]) if 14 in zsub and zsub[14][0][0] == 'delimited' else ''
                    is_res = False
                    if 11 in zsub:
                        s11 = parse_protobuf_fields(zsub[11][0][1])
                        if 8 in s11:
                            k8 = parse_protobuf_fields(s11[8][0][1])
                            is_res = (k8.get(2, [(None, 0)])[0][1] == 1)
                    beds = zsub.get(16, [(None, 0)])[0][1]
                    baths = zsub.get(17, [(None, 0)])[0][1]
                    zone_data_map[zid] = {
                        'name': zname,
                        'description': zdesc,
                        'isResidential': is_res,
                        'beds': beds,
                        'baths': baths
                    }

            # Field 4: Worlds
            f4_list = fields.get(4, [])
            raw_worlds = []
            lot_map = {}
            for vt, w_bytes in f4_list:
                w_sub = parse_protobuf_fields(w_bytes)
                w_id_raw = w_sub.get(1, [(None, None)])[0][1]
                w_id = int.from_bytes(w_id_raw, 'little') if isinstance(w_id_raw, (bytes, bytearray)) and len(w_id_raw) == 8 else w_id_raw
                w_type = w_sub.get(4, [(None, 0)])[0][1]
                w_name = decode_string_clean(w_sub[3][0][1]) if 3 in w_sub and w_sub[3][0][0] == 'delimited' else ''
                w_desc = decode_string_clean(w_sub[10][0][1]) if 10 in w_sub and w_sub[10][0][0] == 'delimited' else ''

                lots_raw = w_sub.get(5, [])
                if not lots_raw and (not w_name or w_name == 'No Name'):
                    continue  # skip dummy empty world

                # Disambiguate career / special worlds
                if w_type == 72179:
                    w_name = 'Бизнес-центр (Больница)'
                elif w_type == 72479:
                    w_name = 'Бизнес-центр (Лаборатория)'
                elif w_type == 88224:
                    w_name = 'Бизнес-центр (Полицейский участок)'
                elif w_type == 72481 or (not w_name and w_type == 72481):
                    w_name = 'Сиксам'
                elif not w_name:
                    w_name = f'Локация {w_id}'

                lots_data = []
                for l_idx, (l_vt, l_bytes) in enumerate(lots_raw):
                    l_sub = parse_protobuf_fields(l_bytes)
                    lot_name = decode_string_clean(l_sub[3][0][1]) if 3 in l_sub and l_sub[3][0][0] == 'delimited' else ''
                    l_zone_id = 0
                    if 2 in l_sub and len(l_sub[2][0][1]) == 8:
                        l_zone_id = int.from_bytes(l_sub[2][0][1], 'little')

                    zi = zone_data_map.get(l_zone_id, {})
                    effective_lot_name = lot_name or zi.get('name', '')

                    lots_data.append({
                        'zoneId': str(l_zone_id) if l_zone_id else '',
                        'zoneIdInt': l_zone_id,
                        'name': effective_lot_name,
                        'lotIndex': l_idx + 1
                    })

                    if l_zone_id:
                        lot_map[l_zone_id] = {
                            'worldName': w_name or 'Мир',
                            'lotName': effective_lot_name or ''
                        }

                cat = 'residential'
                if w_name in ('Гранит Фоллз', 'Сельвадорада', 'Батуу'):
                    cat = 'vacation'
                elif w_name in ('Силван Глейд', 'Забытый грот', 'Волшебный мир', 'Сиксам') or 'Бизнес-центр' in w_name:
                    cat = 'special'

                raw_worlds.append({
                    'worldId': str(w_id) if w_id is not None else '',
                    'name': w_name,
                    'type': w_type,
                    'category': cat,
                    'description': w_desc,
                    'lots': lots_data
                })

            _report_progress(35, 'parsing_worlds', f'Анализ городов и участков (городов: {len(raw_worlds)})...')
            # Field 6: Sims
            known_casp_ints = set()
            try:
                c_conn = cache_db.get_connection()
                c_cur = c_conn.cursor()
                c_cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='casp_index';")
                if c_cur.fetchone():
                    c_cur.execute("SELECT instance_hex FROM casp_index;")
                    for r in c_cur.fetchall():
                        try:
                            known_casp_ints.add(int(r['instance_hex'], 16))
                        except Exception:
                            pass
            except Exception:
                pass

            f6_list = fields.get(6, [])
            for vt, sim_bytes in f6_list:
                s_sub = parse_protobuf_fields(sim_bytes)
                sim_id_raw = s_sub.get(1, [(None, None)])[0][1]
                sim_id = int.from_bytes(sim_id_raw, 'little') if isinstance(sim_id_raw, (bytes, bytearray)) and len(sim_id_raw) == 8 else sim_id_raw

                # In TS4 protobuf, Sim's household ID is stored in Field 4 (fallback to Field 2)
                hh_id_raw = s_sub.get(4, [(None, None)])[0][1]
                hh_id = int.from_bytes(hh_id_raw, 'little') if isinstance(hh_id_raw, (bytes, bytearray)) and len(hh_id_raw) == 8 else hh_id_raw
                if hh_id is None:
                    hh_id_raw2 = s_sub.get(2, [(None, None)])[0][1]
                    hh_id = int.from_bytes(hh_id_raw2, 'little') if isinstance(hh_id_raw2, (bytes, bytearray)) and len(hh_id_raw2) == 8 else hh_id_raw2

                first_name_raw = s_sub.get(5, [(None, b'')])[0][1]
                last_name_raw = s_sub.get(6, [(None, b'')])[0][1]
                first_name = decode_string_clean(first_name_raw)
                last_name = decode_string_clean(last_name_raw)
                full_name = f"{first_name} {last_name}".strip() or "Сим"

                gender_raw = s_sub.get(7, [(None, 0)])[0][1]
                gender_val = int.from_bytes(gender_raw, 'little') if isinstance(gender_raw, (bytes, bytearray)) else (gender_raw or 0)
                is_female = bool(gender_val & 0x2000)
                gender_str = "female" if is_female else "male"

                age_raw = s_sub.get(8, [(None, 0)])[0][1]
                age_val = int.from_bytes(age_raw, 'little') if isinstance(age_raw, (bytes, bytearray)) else (age_raw or 0)
                age_str = "adult"
                if age_val & 0x01: age_str = "baby"
                elif age_val & 0x02: age_str = "toddler"
                elif age_val & 0x04: age_str = "child"
                elif age_val & 0x08: age_str = "teen"
                elif age_val & 0x10: age_str = "young_adult"
                elif age_val & 0x20: age_str = "adult"
                elif age_val & 0x40: age_str = "elder"
                elif age_val & 0x80: age_str = "infant"

                # CAS Parts from Outfits (Key 21) and fallback fields (18, 28)
                sim_cas_parts = []
                for _, k21_raw in s_sub.get(21, []):
                    try:
                        k21_sub = parse_protobuf_fields(k21_raw)
                        for _, out_raw in k21_sub.get(1, []):
                            out_sub = parse_protobuf_fields(out_raw)
                            for _, f5_raw in out_sub.get(5, []):
                                pos = 0
                                while pos < len(f5_raw):
                                    ptag, pos = read_varint(f5_raw, pos)
                                    pwt = ptag & 7
                                    if pwt == 2:
                                        pl, pos = read_varint(f5_raw, pos)
                                        sub_bytes = f5_raw[pos:pos+pl]
                                        pos += pl
                                        count = len(sub_bytes) // 8
                                        for i in range(count):
                                            val = struct.unpack_from('<Q', sub_bytes, i*8)[0]
                                            if val > 0x10000:
                                                all_sim_part_ids.add(val)
                                                sim_cas_parts.append(val)
                                    else:
                                        break
                    except Exception:
                        pass

                # Modern & Occult Outfits from Field 30
                if 30 in s_sub:
                    for _, b30 in s_sub[30]:
                        try:
                            sub30 = parse_protobuf_fields(b30)
                            for k30, v30 in sub30.items():
                                for _, bv in v30:
                                    if isinstance(bv, (bytes, bytearray)):
                                        sub_k = parse_protobuf_fields(bv)
                                        for _, f5_raw in sub_k.get(5, []):
                                            if isinstance(f5_raw, (bytes, bytearray)):
                                                pos = 0
                                                while pos < len(f5_raw):
                                                    ptag, pos = read_varint(f5_raw, pos)
                                                    if (ptag & 7) == 2:
                                                        pl, pos = read_varint(f5_raw, pos)
                                                        sub_bytes = f5_raw[pos:pos+pl]
                                                        pos += pl
                                                        count = len(sub_bytes) // 8
                                                        for i in range(count):
                                                            val = struct.unpack_from('<Q', sub_bytes, i*8)[0]
                                                            if val > 0x10000:
                                                                all_sim_part_ids.add(val)
                                                                sim_cas_parts.append(val)
                                                    else:
                                                        break
                        except Exception:
                            pass

                for sfn in (18, 28):
                    if sfn in s_sub:
                        for pvt, pbytes in s_sub[sfn]:
                            ppos = 0
                            while ppos < len(pbytes):
                                pt, ppos = read_varint(pbytes, ppos)
                                pwt = pt & 7
                                if pwt == 0:
                                    pv, ppos = read_varint(pbytes, ppos)
                                    if pv > 0x10000:
                                        all_sim_part_ids.add(pv)
                                        sim_cas_parts.append(pv)
                                elif pwt == 1:
                                    pv_bytes = pbytes[ppos:ppos+8]
                                    ppos += 8
                                    val64 = int.from_bytes(pv_bytes, 'little')
                                    if val64 > 0x10000:
                                        all_sim_part_ids.add(val64)
                                        sim_cas_parts.append(val64)
                                elif pwt == 2:
                                    pl, ppos = read_varint(pbytes, ppos)
                                    ppos += pl
                                elif pwt == 5:
                                    ppos += 4
                                else:
                                    break

                # Also verify any 8-byte integers in sim_bytes against known CAS parts (occults, transformations, overlays)
                if known_casp_ints:
                    b_len = len(sim_bytes)
                    for offset in range(b_len - 7):
                        v64 = struct.unpack_from('<Q', sim_bytes, offset)[0]
                        if v64 in known_casp_ints:
                            all_sim_part_ids.add(v64)
                            sim_cas_parts.append(v64)

                # Field 60: Species (1: Human, 2: Dog, 3: Cat, 4: Horse, 6: Small Dog)
                sp_val = 1
                if 60 in s_sub and s_sub[60][0][0] == 'varint':
                    sp_val = s_sub[60][0][1]

                species_str = 'human'
                if sp_val == 2:
                    species_str = 'dog'
                elif sp_val == 3:
                    species_str = 'cat'
                elif sp_val == 4:
                    species_str = 'horse'
                elif sp_val == 6:
                    species_str = 'small_dog'

                # Traits extraction from Field 47 (PersistableTraitTracker)
                traits = set()
                if 47 in s_sub:
                    try:
                        f47 = parse_protobuf_fields(s_sub[47][0][1])
                        if 20 in f47:
                            r20 = f47[20][0][1]
                            v20 = int.from_bytes(r20, 'little') if isinstance(r20, (bytes, bytearray)) else r20
                            if v20:
                                traits.add(v20)
                        if 22 in f47:
                            for _, b22 in f47[22]:
                                sub22 = parse_protobuf_fields(b22)
                                for _, b3 in sub22.get(3, []):
                                    sub3 = parse_protobuf_fields(b3)
                                    for _, v1 in sub3.get(1, []):
                                        if isinstance(v1, int):
                                            traits.add(v1)
                    except Exception:
                        pass

                occult_str = ''
                if species_str == 'human':
                    if 153543 in traits or 153867 in traits or any(150000 <= t <= 155000 for t in traits):
                        occult_str = 'vampire'
                    elif 289881 in traits or 276222 in traits or any(284000 <= t <= 290000 for t in traits):
                        occult_str = 'werewolf'
                    elif 213061 in traits or any(213000 <= t <= 221000 for t in traits):
                        occult_str = 'spellcaster'
                    elif 199043 in traits or 199044 in traits or any(199000 <= t <= 201000 for t in traits):
                        occult_str = 'mermaid'
                    elif 102785 in traits or 102786 in traits:
                        occult_str = 'alien'
                    elif 218438 in traits or 218439 in traits:
                        occult_str = 'servo'
                    elif any(t in (102448, 168514, 182185) for t in traits):
                        occult_str = 'ghost'

                sim_type_str = occult_str if occult_str else species_str
                gen_fields = _extract_sim_genealogy_fields(s_sub, sim_id)

                sim_obj = {
                    'simId': str(sim_id) if sim_id is not None else '',
                    'firstName': first_name,
                    'lastName': last_name,
                    'fullName': full_name,
                    'gender': gender_str,
                    'age': age_str,
                    'species': species_str,
                    'occult': occult_str,
                    'simType': sim_type_str,
                    'isGhost': (occult_str == 'ghost'),
                    'householdId': str(hh_id) if hh_id is not None else '',
                    'householdName': '',
                    'casPartsCount': len(sim_cas_parts),
                    'motherId': gen_fields['motherId'],
                    'fatherId': gen_fields['fatherId'],
                    'grandparents': gen_fields['grandparents'],
                    'spouseId': gen_fields['spouseId'],
                    'fianceId': gen_fields['fianceId'],
                }

                sim_summary = {
                    'simId': str(sim_id) if sim_id is not None else '',
                    'name': full_name,
                    'householdId': str(hh_id) if hh_id is not None else '',
                    'householdName': '',
                    'gender': gender_str,
                    'age': age_str,
                    'simType': sim_type_str
                }
                for pid in sim_cas_parts:
                    part_to_sims.setdefault(pid, []).append(sim_summary)

                if sim_id is not None:
                    all_sims_by_id[sim_id] = sim_obj

                if hh_id is not None:
                    sims_by_household.setdefault(str(hh_id), []).append(sim_obj)

            _report_progress(50, 'parsing_sims', f'Чтение персонажей (персонажей: {len(all_sims_by_id)})...')
            # Field 5: Households
            f5_list = fields.get(5, [])
            for vt, h_bytes in f5_list:
                h_sub = parse_protobuf_fields(h_bytes)
                # Primary household ID is in Field 2 (matching Sim field 4 and SaveSlotData active_hh_id)
                h_id_raw = h_sub.get(2, [(None, None)])[0][1]
                h_id = int.from_bytes(h_id_raw, 'little') if isinstance(h_id_raw, (bytes, bytearray)) and len(h_id_raw) == 8 else h_id_raw
                if h_id is None:
                    h_id_raw4 = h_sub.get(4, [(None, None)])[0][1]
                    h_id = int.from_bytes(h_id_raw4, 'little') if isinstance(h_id_raw4, (bytes, bytearray)) and len(h_id_raw4) == 8 else h_id_raw4

                h_alt_raw = h_sub.get(4, [(None, None)])[0][1]
                h_alt_id = int.from_bytes(h_alt_raw, 'little') if isinstance(h_alt_raw, (bytes, bytearray)) and len(h_alt_raw) == 8 else h_alt_raw

                h_name_raw = h_sub.get(3, [(None, b'')])[0][1]
                h_name = decode_string_clean(h_name_raw) if h_name_raw else 'Семья'

                # Real household funds in Field 5 (Simoleons / Симолеоны)
                funds = 0
                if 5 in h_sub and h_sub[5][0][0] == 'varint':
                    funds = h_sub[5][0][1]

                # Home Zone / Lot ID in Field 4
                home_zone_id = 0
                if 4 in h_sub and isinstance(h_sub[4][0][1], (bytes, bytearray)) and len(h_sub[4][0][1]) == 8:
                    home_zone_id = int.from_bytes(h_sub[4][0][1], 'little')

                lot_info = lot_map.get(home_zone_id) if home_zone_id else None
                world_name = lot_info['worldName'] if lot_info else ''
                lot_name = lot_info['lotName'] if lot_info else ''
                has_home = bool(home_zone_id and home_zone_id > 0)

                hh_desc = decode_string_clean(h_sub.get(18, [(None, b'')])[0][1])
                hh_id_str = str(h_id) if h_id is not None else ''

                # Field 11 stores explicit living household member Sim IDs
                member_sim_ids = []
                for _, f11_raw in h_sub.get(11, []):
                    f11_sub = parse_protobuf_fields(f11_raw)
                    for _, s_chunk in f11_sub.get(1, []):
                        if isinstance(s_chunk, (bytes, bytearray)):
                            for j in range(0, len(s_chunk), 8):
                                if j + 8 <= len(s_chunk):
                                    sid_val = int.from_bytes(s_chunk[j:j+8], 'little')
                                    if sid_val not in member_sim_ids:
                                        member_sim_ids.append(sid_val)

                if member_sim_ids:
                    members = [all_sims_by_id[sid] for sid in member_sim_ids if sid in all_sims_by_id]
                else:
                    members = sims_by_household.get(hh_id_str, [])

                is_active = False
                if active_hh_id:
                    if h_id == active_hh_id or h_alt_id == active_hh_id:
                        is_active = True

                # Field 31 stores the authoritative TS4 Played Household flag
                is_played_flag = False
                if 31 in h_sub and h_sub[31][0][0] == 'varint':
                    is_played_flag = bool(h_sub[31][0][1])

                is_played = is_active or is_played_flag

                if not members and not is_active and funds == 0 and not hh_desc:
                    continue

                households.append({
                    'householdId': hh_id_str,
                    'name': h_name,
                    'description': hh_desc,
                    'funds': funds,
                    'fundsFormatted': f"{funds:,} §".replace(',', ' '),
                    'isPlayed': is_played,
                    'isActive': is_active,
                    'hasHome': has_home,
                    'worldName': world_name,
                    'lotName': lot_name,
                    'homeZoneId': str(home_zone_id) if home_zone_id else '',
                    'membersCount': len(members),
                    'members': members
                })

            # Update household names in part_to_sims and all_sims_by_id
            hh_id_to_name = {hh['householdId']: hh['name'] for hh in households}
            for hh in households:
                hid = hh.get('householdId', '')
                hnm = hh.get('name', '')
                for m in hh.get('members', []):
                    if not m.get('householdId'):
                        m['householdId'] = hid
                    m['householdName'] = hnm
            for s_obj in all_sims_by_id.values():
                hid = s_obj.get('householdId', '')
                if hid in hh_id_to_name:
                    s_obj['householdName'] = hh_id_to_name[hid]
            for sim_list in part_to_sims.values():
                for s_info in sim_list:
                    hid = s_info.get('householdId', '')
                    if hid in hh_id_to_name:
                        s_info['householdName'] = hh_id_to_name[hid]

            genealogy_payload = _build_genealogy_payload(all_sims_by_id, households)

            _report_progress(65, 'parsing_households', f'Чтение семей (семей: {len(households)})...')
            # Lot Data (Type 0x00000006): Extract placed Build/Buy CC object instances
            e06_entries = pkg.by_type(0x00000006)
            if e06_entries:
                try:
                    conn_bb = cache_db.get_connection()
                    cur_bb = conn_bb.cursor()
                    cur_bb.execute("SELECT instance_hex FROM bb_index")
                    all_hexes = [r[0].lower() for r in cur_bb.fetchall() if r[0]]

                    u64_set = set()
                    u32_set = set()
                    u64_to_hex = {}
                    u32_to_hex = {}
                    for h in all_hexes:
                        try:
                            v = int(h, 16)
                            u64_set.add(v)
                            u64_to_hex[v] = h
                            v32 = v & 0xFFFFFFFF
                            if v32 > 0x100:
                                u32_set.add(v32)
                                u32_to_hex[v32] = h
                        except Exception:
                            pass

                    for e in e06_entries:
                        try:
                            data = pkg.read(e)
                            if not data or len(data) < 100:
                                continue
                            zone_id = e.instance
                            l_info = lot_map.get(zone_id)
                            zi = zone_data_map.get(zone_id)
                            lot_name = (l_info and l_info.get('lotName')) or (zi and zi.get('name')) or f"Участок {zone_id}"
                            world_name = (l_info and l_info.get('worldName')) or ""

                            lot_ref = {
                                'zoneId': str(zone_id),
                                'lotName': lot_name,
                                'worldName': world_name
                            }

                            matched_here = set()

                            # 1. 32-bit bulk scan (covers every 4-byte offset in the lot)
                            n_i = len(data) // 4
                            if n_i > 0:
                                matched_32 = set(struct.unpack(f'<{n_i}I', data[:n_i*4])) & u32_set
                                for m in matched_32:
                                    hex_val = u32_to_hex[m]
                                    if hex_val not in matched_here:
                                        matched_here.add(hex_val)
                                        lot_inst_to_lots.setdefault(hex_val, []).append(lot_ref)

                            # 2. 64-bit bulk scan at even 8-byte boundaries
                            n_q = len(data) // 8
                            if n_q > 0:
                                matched_64 = set(struct.unpack(f'<{n_q}Q', data[:n_q*8])) & u64_set
                                for m in matched_64:
                                    hex_val = u64_to_hex[m]
                                    if hex_val not in matched_here:
                                        matched_here.add(hex_val)
                                        lot_inst_to_lots.setdefault(hex_val, []).append(lot_ref)

                            # 3. 64-bit bulk scan at odd 4-byte boundaries (offsets 4, 12, 20...)
                            if len(data) >= 12:
                                d_sub = data[4:]
                                n_q2 = len(d_sub) // 8
                                matched_64_2 = set(struct.unpack(f'<{n_q2}Q', d_sub[:n_q2*8])) & u64_set
                                for m in matched_64_2:
                                    hex_val = u64_to_hex[m]
                                    if hex_val not in matched_here:
                                        matched_here.add(hex_val)
                                        lot_inst_to_lots.setdefault(hex_val, []).append(lot_ref)
                        except Exception:
                            pass
                except Exception as e_bb:
                    print(f"[saves] Error scanning lot BB objects: {e_bb}")

    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"[saves] Error parsing full save details: {e}")

    households.sort(key=lambda x: (x.get('isActive', False), x['isPlayed'], x.get('hasHome', False), x['membersCount']), reverse=True)

    active_hh = None
    for hh in households:
        if hh.get('isActive'):
            active_hh = hh
            break
    if not active_hh:
        for hh in households:
            if hh.get('isPlayed') and hh.get('membersCount', 0) > 0:
                active_hh = hh
                break
    if not active_hh and households:
        active_hh = households[0]

    # Map households by homeZoneId and enrich raw_worlds with resident families & lots
    hh_by_home_zone = {}
    for hh in households:
        hz_id = hh.get('homeZoneId')
        if hz_id:
            hh_by_home_zone.setdefault(str(hz_id), []).append(hh)
            if not hh.get('lotName'):
                try:
                    z_int = int(hz_id)
                    l_info = lot_map.get(z_int)
                    if l_info and not l_info.get('lotName'):
                        hh['lotName'] = f"Дом семьи {hh['name']}"
                        l_info['lotName'] = hh['lotName']
                except Exception:
                    pass

    for rw in raw_worlds:
        w_lots = []
        w_hhs = []
        for l in rw['lots']:
            zid_str = l['zoneId']
            h_list = hh_by_home_zone.get(zid_str, []) if zid_str else []
            is_occ = bool(h_list)
            hh_obj = h_list[0] if is_occ else None

            zi = zone_data_map.get(l.get('zoneIdInt', 0), {})
            is_res = bool(zi.get('isResidential') or is_occ or (zi.get('beds', 0) > 0))

            display_name = l['name'] or zi.get('name', '')
            if not display_name:
                if is_occ:
                    display_name = f"Дом семьи {hh_obj['name']}"
                else:
                    display_name = f"Участок #{l['lotIndex']}"

            zid_int = l.get('zoneIdInt', 0)
            has_thumb = bool(zid_int and (zid_int in lot_thumbs_f or zid_int in lot_thumbs_12))
            has_full = bool(zid_int and zid_int in lot_thumbs_12)
            import urllib.parse
            path_query = f"&path={urllib.parse.quote(save_path)}" if save_path else ""

            lot_item = {
                'zoneId': l['zoneId'],
                'name': display_name,
                'description': zi.get('description', ''),
                'lotType': 'residential' if is_res else 'community',
                'isResidential': is_res,
                'beds': zi.get('beds', 0),
                'baths': zi.get('baths', 0),
                'isOccupied': is_occ,
                'hasThumb': has_thumb,
                'hasFullImage': has_full,
                'thumbUrl': f"/api/saves/lot_image?slot_base={slot_base_name}&zone_id={zid_int}{path_query}&t={int(mtime)}" if has_thumb else None,
                'fullImageUrl': f"/api/saves/lot_image?slot_base={slot_base_name}&zone_id={zid_int}{path_query}&size=full&t={int(mtime)}" if has_thumb else None,
                'householdId': hh_obj['householdId'] if hh_obj else '',
                'householdName': hh_obj['name'] if hh_obj else '',
                'membersCount': hh_obj['membersCount'] if hh_obj else 0,
                'isPlayed': hh_obj['isPlayed'] if hh_obj else False,
                'fundsFormatted': hh_obj.get('fundsFormatted', '0 §') if hh_obj else ''
            }
            w_lots.append(lot_item)
            if is_occ and hh_obj:
                w_hhs.append({
                    'householdId': hh_obj['householdId'],
                    'name': hh_obj['name'],
                    'membersCount': hh_obj['membersCount'],
                    'isPlayed': hh_obj['isPlayed'],
                    'fundsFormatted': hh_obj.get('fundsFormatted', '0 §'),
                    'lotName': display_name
                })

        occupied_count = sum(1 for lot in w_lots if lot['isOccupied'])
        empty_count = len(w_lots) - occupied_count
        residents_count = sum(h['membersCount'] for h in w_hhs)

        non_empty_w_lots = sum(1 for lot in w_lots if lot.get('isOccupied') or lot.get('hasThumb') or (lot.get('beds') or 0) > 0 or (lot.get('baths') or 0) > 0)

        worlds.append({
            'worldId': rw['worldId'],
            'name': rw['name'],
            'category': rw['category'],
            'description': rw['description'],
            'lotsCount': len(w_lots),
            'nonEmptyLotsCount': non_empty_w_lots,
            'occupiedCount': occupied_count,
            'emptyCount': empty_count,
            'residentsCount': residents_count,
            'householdsCount': len(w_hhs),
            'households': w_hhs,
            'lots': w_lots
        })

    cat_order = {'residential': 0, 'vacation': 1, 'special': 2}
    worlds.sort(key=lambda w: (cat_order.get(w['category'], 3), -w['residentsCount'], -w['lotsCount'], w['name']))

    # Обновляем кэш сводки с реальным именем
    cache_key = f"{save_path}_{mtime}_{file_size}"
    with _CACHE_LOCK:
        _SAVES_CACHE[cache_key] = {
            'saveTitle': save_title,
            'activeHouseholdName': active_hh['name'] if active_hh else None
        }
        _save_cache()

    used_cc_list = []
    cas_mods = []
    bb_mods = []
    if all_sim_part_ids:
        _report_progress(75, 'matching_cas_cc', 'Сопоставление одежды и генетики симов (CAS)...')
        try:
            cas_mods = match_save_cc_parts(all_sim_part_ids, mods_dir, part_to_sims=part_to_sims)
        except Exception as e:
            print(f"[saves] Error matching save CAS CC: {e}")

    if lot_inst_to_lots:
        _report_progress(85, 'matching_bb_cc', 'Сопоставление установленных предметов мебели и декора (Build/Buy)...')
        try:
            bb_mods = match_save_bb_parts(lot_inst_to_lots, mods_dir=mods_dir)
        except Exception as e:
            print(f"[saves] Error matching save Build/Buy CC: {e}")

    used_cc_list = cas_mods + bb_mods
    used_cc_list.sort(key=lambda x: (0 if x.get('modType') == 'cas' else 1, x.get('fileName', '').lower()))

    details_res = {
        'slotId': slot_display_id,
        'slotName': slot_base_name,
        'saveTitle': save_title,
        'mtimeFormatted': formatted_date,
        'fileSizeFormatted': format_bytes_human(file_size),
        'mainFilePath': save_path,
        'versions': versions,
        'activeHousehold': active_hh,
        'households': households,
        'householdsCount': len(households),
        'worlds': worlds,
        'worldsCount': len(worlds),
        'nonEmptyLotsCount': sum(w.get('nonEmptyLotsCount', 0) for w in worlds),
        'totalLotsCount': sum(w.get('lotsCount', 0) for w in worlds),
        'usedCc': used_cc_list,
        'usedCcCount': len(used_cc_list),
        'duplicatesCount': sum(1 for item in used_cc_list if item.get('isDuplicate')),
        'usedCcStats': {
            'total': len(used_cc_list),
            'cas': len(cas_mods),
            'buildbuy': len(bb_mods),
            'duplicates': sum(1 for item in used_cc_list if item.get('isDuplicate'))
        },
        'genealogy': genealogy_payload if 'genealogy_payload' in locals() else {'sims': {}, 'householdStats': {}, 'topDynasties': [], 'totalSims': 0, 'simsWithLinks': 0},
        'thumbUrl': f"/api/saves/thumbnail?slot={slot_base_name}&v=4&t={int(mtime)}"
    }

    if mtime > 0:
        _report_progress(95, 'finishing', 'Формирование сводки сохранения...')
        try:
            cache_db.save_save_full_cache(save_path, mtime, file_size, details_res, current_mods_dir=mods_dir)
        except Exception as ce:
            print(f"[saves] Error saving to saves_full_cache: {ce}")

    _report_progress(100, 'done', 'Загрузка завершена')
    return details_res


def match_save_cc_parts(part_ids, mods_dir, part_to_sims=None):
    """
    Сопоставляет CAS Part IDs из сохранения с базой casp_index в SQLite.
    Возвращает список найденных CC модов с путями, именами, размерами, статусом и списком симов (usedBySims).
    """
    if not part_ids:
        return []

    conn = cache_db.get_connection()
    hex_keys = [f"0x{pid:016x}" for pid in part_ids]
    hex_set = set(hex_keys)

    installed_map = {}
    missing_candidates = {}  # rel_p -> list of rows
    package_instances = {}
    inst_to_installed_files = {}
    installed_instances = set()
    stale_paths = set()

    with cache_db._write_lock:
        with conn:
            cur = conn.cursor()
            cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='casp_index';")
            if not cur.fetchone():
                return []

            hex_list = list(hex_set)
            for i in range(0, len(hex_list), 500):
                chunk = hex_list[i:i+500]
                placeholders = ','.join('?' * len(chunk))
                cur.execute(f"""
                    SELECT instance_hex, rel_path, file_size, mtime, sub_name 
                    FROM casp_index 
                    WHERE instance_hex IN ({placeholders})
                """, chunk)
                for row in cur.fetchall():
                    rel_p = row['rel_path']
                    inst_hex_raw = row['instance_hex'] or ''
                    inst_hex = inst_hex_raw.lower()
                    full_p = os.path.normpath(os.path.join(mods_dir, rel_p)) if mods_dir else rel_p
                    is_installed = os.path.isfile(full_p) if mods_dir else True

                    if is_installed:
                        if inst_hex:
                            installed_instances.add(inst_hex)
                            package_instances.setdefault(rel_p, {})[inst_hex] = inst_hex_raw
                            inst_to_installed_files.setdefault(inst_hex, set()).add(rel_p)

                        has_sub = bool(row['sub_name'])
                        if rel_p not in installed_map:
                            file_name = os.path.basename(rel_p)
                            is_merged = has_sub or ('.merge' in rel_p.lower())
                            installed_map[rel_p] = {
                                'instanceHex': inst_hex_raw,
                                'relPath': rel_p,
                                'fileName': file_name,
                                'subName': row['sub_name'] or '',
                                'subModName': row['sub_name'] or '',
                                'fileSize': row['file_size'],
                                'fileSizeFormatted': format_bytes_human(row['file_size']),
                                'isInstalled': True,
                                'isMerged': is_merged,
                                'status': 'found',
                                'isDuplicate': False,
                                'modType': 'cas',
                                'usedBySims': [],
                                'usedCount': 0,
                            }
                        else:
                            if has_sub:
                                installed_map[rel_p]['isMerged'] = True
                                if not installed_map[rel_p]['subName']:
                                    installed_map[rel_p]['subName'] = row['sub_name']
                                    installed_map[rel_p]['subModName'] = row['sub_name']

                        if part_to_sims and inst_hex:
                            try:
                                pid = int(inst_hex, 16)
                                if pid in part_to_sims:
                                    installed_map[rel_p]['usedBySims'].extend(part_to_sims[pid])
                            except Exception:
                                pass
                    else:
                        stale_paths.add(rel_p)
                        missing_candidates.setdefault(rel_p, []).append(row)

            # Очищаем устаревшие записи перемещенных/удаленных файлов из casp_index
            if stale_paths:
                try:
                    for s_rel in stale_paths:
                        conn.execute("DELETE FROM casp_index WHERE rel_path = ?", (s_rel,))
                        conn.execute("DELETE FROM casp_scanned_files WHERE rel_path = ?", (s_rel,))
                except Exception:
                    pass

    # Проверяем gameindex ('mods') для поиска перемещенных или непроиндексированных файлов
    try:
        from ts4 import gameindex, enums
        from ts4.dbpf import ResourceKey
        idx_mods = gameindex.get('mods')
        if idx_mods:
            for rel_p, rows in list(missing_candidates.items()):
                for r in rows:
                    i_hex = (r['instance_hex'] or '').lower()
                    if i_hex in installed_instances:
                        continue
                    try:
                        int_id = int(i_hex, 16)
                    except Exception:
                        continue
                    res_row = idx_mods.find(ResourceKey(enums.T_CASP, 0, int_id))
                    if res_row is not None:
                        new_rel = idx_mods.packages[int(res_row['pkg'])].replace('\\', '/')
                        new_full = os.path.normpath(os.path.join(mods_dir, new_rel)) if mods_dir else new_rel
                        if os.path.isfile(new_full):
                            installed_instances.add(i_hex)
                            inst_to_installed_files.setdefault(i_hex, set()).add(new_rel)
                            package_instances.setdefault(new_rel, {})[i_hex] = r['instance_hex']
                            has_sub = bool(r['sub_name'])
                            if new_rel not in installed_map:
                                f_size = os.path.getsize(new_full)
                                is_merged = has_sub or ('.merge' in new_rel.lower())
                                installed_map[new_rel] = {
                                    'instanceHex': r['instance_hex'],
                                    'relPath': new_rel,
                                    'fileName': os.path.basename(new_rel),
                                    'subName': r['sub_name'] or '',
                                    'subModName': r['sub_name'] or '',
                                    'fileSize': f_size,
                                    'fileSizeFormatted': format_bytes_human(f_size),
                                    'isInstalled': True,
                                    'isMerged': is_merged,
                                    'status': 'found',
                                    'isDuplicate': False,
                                    'modType': 'cas',
                                    'usedBySims': [],
                                    'usedCount': 0,
                                }
                            else:
                                if has_sub:
                                    installed_map[new_rel]['isMerged'] = True
                                    if not installed_map[new_rel]['subName']:
                                        installed_map[new_rel]['subName'] = r['sub_name']
                                        installed_map[new_rel]['subModName'] = r['sub_name']

                            if part_to_sims:
                                try:
                                    pid = int(i_hex, 16)
                                    if pid in part_to_sims:
                                        installed_map[new_rel]['usedBySims'].extend(part_to_sims[pid])
                                except Exception:
                                    pass
    except Exception:
        pass

    # Формируем список реально отсутствующих модов
    # Показываем только те записи, НИ ОДИН CAS Part которых не найден ни в одном установленном моде
    missing_map = {}
    for rel_p, rows in missing_candidates.items():
        uncovered_rows = [r for r in rows if (r['instance_hex'] or '').lower() not in installed_instances]
        if not uncovered_rows:
            continue

        first_row = uncovered_rows[0]
        file_name = os.path.basename(rel_p)
        is_merged = bool(first_row['sub_name']) or ('.merge' in rel_p.lower())
        m_item = {
            'instanceHex': first_row['instance_hex'],
            'relPath': rel_p,
            'fileName': file_name,
            'subName': first_row['sub_name'] or '',
            'subModName': first_row['sub_name'] or '',
            'fileSize': first_row['file_size'],
            'fileSizeFormatted': format_bytes_human(first_row['file_size']),
            'isInstalled': False,
            'isMerged': is_merged,
            'status': 'missing',
            'isDuplicate': False,
            'modType': 'cas',
            'usedBySims': [],
            'usedCount': 0,
        }
        if part_to_sims:
            for r in uncovered_rows:
                ih = (r['instance_hex'] or '').lower()
                try:
                    pid = int(ih, 16)
                    if pid in part_to_sims:
                        m_item['usedBySims'].extend(part_to_sims[pid])
                except Exception:
                    pass
        missing_map[rel_p] = m_item

    # Дедупликация usedBySims по simId
    for item in list(installed_map.values()) + list(missing_map.values()):
        sim_seen = set()
        unique_sims = []
        for s in item['usedBySims']:
            sid = s.get('simId')
            if sid and sid not in sim_seen:
                sim_seen.add(sid)
                unique_sims.append(s)
            elif not sid and s not in unique_sims:
                unique_sims.append(s)
        item['usedBySims'] = unique_sims
        item['usedCount'] = len(unique_sims)

    # Вычисляем истинные дубликаты среди установленных файлов
    def _pkg_stem(fname):
        base = re.sub(r'\.(package|packageoff)$', '', fname, flags=re.I).lower().strip()
        base = re.sub(r'[\s_]*\(\d+\)$', '', base)
        base = re.sub(r'[\s_]+copy\d*$', '', base)
        return base

    stem_to_files = {}
    for rel_p, item in installed_map.items():
        st = _pkg_stem(item['fileName'])
        stem_to_files.setdefault(st, []).append(rel_p)

    for rel_p, item in installed_map.items():
        st = _pkg_stem(item['fileName'])
        is_merged = bool(item.get('isMerged'))
        item['isDuplicate'] = False

        same_stem_files = [other_p for other_p in stem_to_files.get(st, []) if other_p != rel_p]
        if same_stem_files:
            other_p = same_stem_files[0]
            other_item = installed_map.get(other_p)
            item['isDuplicate'] = True
            item['duplicateFile'] = other_p
            item['duplicateIsMerged'] = bool(other_item.get('isMerged')) if other_item else False
            item['duplicateSubName'] = other_item.get('subName', '') if other_item else ''
            item['duplicateSubModName'] = other_item.get('subModName', '') if other_item else ''
            item['duplicateReason'] = f"Копия файла в папке: {os.path.dirname(other_p) or 'Mods'}"
            continue

        if not is_merged:
            inst_dict = package_instances.get(rel_p, {})
            found_dup = False
            for inst_lower, orig_hex in inst_dict.items():
                other_files = inst_to_installed_files.get(inst_lower, set()) - {rel_p}
                for other_p in other_files:
                    other_item = installed_map.get(other_p)
                    if not other_item:
                        continue
                    if not other_item.get('isMerged'):
                        item['isDuplicate'] = True
                        item['instanceHex'] = orig_hex
                        item['duplicateFile'] = other_p
                        item['duplicateIsMerged'] = False
                        item['duplicateSubName'] = ''
                        item['duplicateSubModName'] = ''
                        item['duplicateReason'] = f"Дубликат CAS Part с {other_item['fileName']}"
                        found_dup = True
                        break
                    else:
                        item['isDuplicate'] = True
                        item['instanceHex'] = orig_hex
                        item['duplicateFile'] = other_p
                        item['duplicateIsMerged'] = True
                        item['duplicateSubName'] = other_item.get('subName', '')
                        item['duplicateSubModName'] = other_item.get('subModName', '')
                        item['duplicateReason'] = f"Включен в merge-пак: {other_item['fileName']}"
                        found_dup = True
                        break
                if found_dup:
                    break
        else:
            inst_dict = package_instances.get(rel_p, {})
            found_dup = False
            for inst_lower, orig_hex in inst_dict.items():
                other_files = inst_to_installed_files.get(inst_lower, set()) - {rel_p}
                for other_p in other_files:
                    other_item = installed_map.get(other_p)
                    if not other_item:
                        continue
                    item['isDuplicate'] = True
                    item['instanceHex'] = orig_hex
                    item['duplicateFile'] = other_p
                    item['duplicateIsMerged'] = bool(other_item.get('isMerged'))
                    item['duplicateSubName'] = other_item.get('subName', '')
                    item['duplicateSubModName'] = other_item.get('subModName', '')
                    item['duplicateReason'] = f"Содержит дубликат с {other_item['fileName']}"
                    found_dup = True
                    break
                if found_dup:
                    break

    result = list(installed_map.values()) + list(missing_map.values())
    result.sort(key=lambda x: x['fileName'].lower())
    return result


def match_save_bb_parts(lot_inst_to_lots, mods_dir=None):
    """
    Сопоставляет Build/Buy GUIDs/instances лотов из сохранения с базой bb_index в SQLite.
    Возвращает список найденных CC Build/Buy модов с привязкой к участкам (usedByLots).
    """
    if not lot_inst_to_lots:
        return []

    conn = cache_db.get_connection()
    hex_list = list(lot_inst_to_lots.keys())
    installed_map = {}
    missing_candidates = {}
    package_instances = {}
    inst_to_installed_files = {}
    installed_instances = set()
    stale_paths = set()

    default_md = os.path.join(os.path.expanduser('~'), 'Documents', 'Electronic Arts', 'The Sims 4', 'Mods')
    if not mods_dir or not os.path.isdir(mods_dir):
        if os.path.isdir(default_md):
            mods_dir = default_md

    def _resolve_full_path(rel_p):
        if not rel_p:
            return None
        if os.path.isabs(rel_p) and os.path.isfile(rel_p):
            return rel_p
        if mods_dir:
            p1 = os.path.normpath(os.path.join(mods_dir, rel_p))
            if os.path.isfile(p1):
                return p1
        if default_md and os.path.isdir(default_md):
            p2 = os.path.normpath(os.path.join(default_md, rel_p))
            if os.path.isfile(p2):
                return p2
        return None

    with cache_db._write_lock:
        with conn:
            cur = conn.cursor()
            cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='bb_index';")
            if not cur.fetchone():
                return []

            for i in range(0, len(hex_list), 500):
                chunk = hex_list[i:i+500]
                placeholders = ','.join('?' * len(chunk))
                cur.execute(f"""
                    SELECT instance_hex, rel_path, file_size, mtime, sub_name 
                    FROM bb_index 
                    WHERE instance_hex IN ({placeholders})
                """, chunk)
                for row in cur.fetchall():
                    rel_p = row['rel_path']
                    inst_hex_raw = row['instance_hex'] or ''
                    inst_hex = inst_hex_raw.lower()
                    full_p = _resolve_full_path(rel_p)
                    is_installed = bool(full_p and os.path.isfile(full_p))

                    try:
                        if full_p and mods_dir and os.path.isabs(rel_p):
                            clean_rel = os.path.relpath(full_p, mods_dir).replace('\\', '/')
                        else:
                            clean_rel = rel_p.replace('\\', '/')
                    except Exception:
                        clean_rel = rel_p.replace('\\', '/')

                    if is_installed:
                        if inst_hex:
                            installed_instances.add(inst_hex)
                            package_instances.setdefault(clean_rel, {})[inst_hex] = inst_hex_raw
                            inst_to_installed_files.setdefault(inst_hex, set()).add(clean_rel)

                        has_sub = bool(row['sub_name'])
                        f_size = row['file_size'] or (os.path.getsize(full_p) if full_p else 0)

                        if clean_rel not in installed_map:
                            file_name = os.path.basename(clean_rel)
                            is_merged = has_sub or ('.merge' in clean_rel.lower())
                            installed_map[clean_rel] = {
                                'instanceHex': inst_hex_raw,
                                'relPath': clean_rel,
                                'fileName': file_name,
                                'subName': row['sub_name'] or '',
                                'subModName': row['sub_name'] or '',
                                'fileSize': f_size,
                                'fileSizeFormatted': format_bytes_human(f_size),
                                'isInstalled': True,
                                'isMerged': is_merged,
                                'status': 'found',
                                'isDuplicate': False,
                                'modType': 'buildbuy',
                                'usedByLots': [],
                                'usedCount': 0
                            }
                        else:
                            if has_sub:
                                installed_map[clean_rel]['isMerged'] = True
                                if not installed_map[clean_rel]['subName']:
                                    installed_map[clean_rel]['subName'] = row['sub_name']
                                    installed_map[clean_rel]['subModName'] = row['sub_name']

                        lots = lot_inst_to_lots.get(inst_hex, [])
                        installed_map[clean_rel]['usedByLots'].extend(lots)
                    else:
                        stale_paths.add(rel_p)
                        missing_candidates.setdefault(clean_rel, []).append((row, inst_hex))

            # Удаляем устаревшие пути
            if stale_paths:
                try:
                    for s_rel in stale_paths:
                        conn.execute("DELETE FROM bb_index WHERE rel_path = ?", (s_rel,))
                        conn.execute("DELETE FROM bb_scanned_files WHERE rel_path = ?", (s_rel,))
                except Exception:
                    pass

    # Формируем список реально отсутствующих модов для BB
    missing_map = {}
    for clean_rel, rows_with_inst in missing_candidates.items():
        uncovered = [(r, ih) for (r, ih) in rows_with_inst if ih not in installed_instances]
        if not uncovered:
            continue
        first_row, first_inst = uncovered[0]
        file_name = os.path.basename(clean_rel)
        is_merged = bool(first_row['sub_name']) or ('.merge' in clean_rel.lower())
        m_item = {
            'instanceHex': first_row['instance_hex'],
            'relPath': clean_rel,
            'fileName': file_name,
            'subName': first_row['sub_name'] or '',
            'subModName': first_row['sub_name'] or '',
            'fileSize': first_row['file_size'],
            'fileSizeFormatted': format_bytes_human(first_row['file_size']),
            'isInstalled': False,
            'isMerged': is_merged,
            'status': 'missing',
            'isDuplicate': False,
            'modType': 'buildbuy',
            'usedByLots': [],
            'usedCount': 0
        }
        for _, ih in uncovered:
            m_item['usedByLots'].extend(lot_inst_to_lots.get(ih, []))
        missing_map[clean_rel] = m_item

    # Дедупликация usedByLots
    all_bb_items = list(installed_map.values()) + list(missing_map.values())
    for item in all_bb_items:
        lot_seen = set()
        unique_lots = []
        for l in item['usedByLots']:
            zid = l.get('zoneId')
            if zid and zid not in lot_seen:
                lot_seen.add(zid)
                unique_lots.append(l)
            elif not zid and l not in unique_lots:
                unique_lots.append(l)
        item['usedByLots'] = unique_lots
        item['usedCount'] = len(unique_lots)

    # Проверка дубликатов BB
    def _pkg_stem(fname):
        base = re.sub(r'\.(package|packageoff)$', '', fname, flags=re.I).lower().strip()
        base = re.sub(r'[\s_]*\(\d+\)$', '', base)
        base = re.sub(r'[\s_]+copy\d*$', '', base)
        return base

    stem_to_files = {}
    for clean_rel, item in installed_map.items():
        st = _pkg_stem(item['fileName'])
        stem_to_files.setdefault(st, []).append(clean_rel)

    for clean_rel, item in installed_map.items():
        st = _pkg_stem(item['fileName'])
        is_merged = bool(item.get('isMerged'))
        item['isDuplicate'] = False

        same_stem_files = [other_p for other_p in stem_to_files.get(st, []) if other_p != clean_rel]
        if same_stem_files:
            other_p = same_stem_files[0]
            other_item = installed_map.get(other_p)
            item['isDuplicate'] = True
            item['duplicateFile'] = other_p
            item['duplicateIsMerged'] = bool(other_item.get('isMerged')) if other_item else False
            item['duplicateSubName'] = other_item.get('subName', '') if other_item else ''
            item['duplicateSubModName'] = other_item.get('subModName', '') if other_item else ''
            item['duplicateReason'] = f"Копия файла в папке: {os.path.dirname(other_p) or 'Mods'}"
            continue

        if not is_merged:
            inst_dict = package_instances.get(clean_rel, {})
            found_dup = False
            for inst_lower, orig_hex in inst_dict.items():
                other_files = inst_to_installed_files.get(inst_lower, set()) - {clean_rel}
                for other_p in other_files:
                    other_item = installed_map.get(other_p)
                    if not other_item:
                        continue
                    if not other_item.get('isMerged'):
                        item['isDuplicate'] = True
                        item['instanceHex'] = orig_hex
                        item['duplicateFile'] = other_p
                        item['duplicateIsMerged'] = False
                        item['duplicateSubName'] = ''
                        item['duplicateSubModName'] = ''
                        item['duplicateReason'] = f"Дубликат Build/Buy с {other_item['fileName']}"
                        found_dup = True
                        break
                    else:
                        item['isDuplicate'] = True
                        item['instanceHex'] = orig_hex
                        item['duplicateFile'] = other_p
                        item['duplicateIsMerged'] = True
                        item['duplicateSubName'] = other_item.get('subName', '')
                        item['duplicateSubModName'] = other_item.get('subModName', '')
                        item['duplicateReason'] = f"Включен в merge-пак: {other_item['fileName']}"
                        found_dup = True
                        break
                if found_dup:
                    break
        else:
            inst_dict = package_instances.get(clean_rel, {})
            found_dup = False
            for inst_lower, orig_hex in inst_dict.items():
                other_files = inst_to_installed_files.get(inst_lower, set()) - {clean_rel}
                for other_p in other_files:
                    other_item = installed_map.get(other_p)
                    if not other_item:
                        continue
                    item['isDuplicate'] = True
                    item['instanceHex'] = orig_hex
                    item['duplicateFile'] = other_p
                    item['duplicateIsMerged'] = bool(other_item.get('isMerged'))
                    item['duplicateSubName'] = other_item.get('subName', '')
                    item['duplicateSubModName'] = other_item.get('subModName', '')
                    item['duplicateReason'] = f"Содержит дубликат с {other_item['fileName']}"
                    found_dup = True
                    break
                if found_dup:
                    break

    all_bb_items.sort(key=lambda x: x['fileName'].lower())
    return all_bb_items


def create_save_backup(slot_paths, dest_zip_path):
    """
    Создает ZIP-архив резервной копии для выбранных сохранений и всех их версий.
    """
    if not slot_paths or not dest_zip_path:
        return {'success': False, 'error': 'No files or destination path provided'}

    try:
        os.makedirs(os.path.dirname(os.path.abspath(dest_zip_path)), exist_ok=True)
        files_added = 0

        with zipfile.ZipFile(dest_zip_path, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as zip_f:
            for p in slot_paths:
                if not os.path.isfile(p):
                    continue
                arcname = os.path.basename(p)
                zip_f.write(p, arcname=arcname)
                files_added += 1

                base_slot = re.match(r'^(Slot_[0-9a-fA-F]+)\.save', os.path.basename(p), re.IGNORECASE)
                if base_slot:
                    s_prefix = base_slot.group(1)
                    s_dir = os.path.dirname(p)
                    for fn in os.listdir(s_dir):
                        if fn.startswith(s_prefix) and '.save.ver' in fn:
                            ver_path = os.path.join(s_dir, fn)
                            if os.path.isfile(ver_path):
                                zip_f.write(ver_path, arcname=fn)
                                files_added += 1

        return {
            'success': True,
            'destPath': dest_zip_path,
            'backup_path': dest_zip_path,
            'path': dest_zip_path,
            'filesCount': files_added,
            'archiveSize': os.path.getsize(dest_zip_path),
            'archiveSizeFormatted': format_bytes_human(os.path.getsize(dest_zip_path))
        }
    except Exception as e:
        print(f"[saves] Error creating backup: {e}")
        return {'success': False, 'error': str(e)}


def restore_save_version(slot_base, version_filename, saves_dir):
    """
    Откат сохранения к выбранной версии с автоматической страховочной копией.
    """
    if not saves_dir or not os.path.isdir(saves_dir):
        return {'success': False, 'error': 'Invalid saves directory'}

    main_save_name = f"{slot_base}.save"
    main_save_path = os.path.join(saves_dir, main_save_name)
    version_path = os.path.join(saves_dir, version_filename)

    if not os.path.isfile(version_path):
        return {'success': False, 'error': f'Version file {version_filename} not found'}

    try:
        import shutil
        if os.path.isfile(main_save_path):
            backup_name = f"{main_save_name}.pre_restore_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
            backup_path = os.path.join(saves_dir, backup_name)
            shutil.copy2(main_save_path, backup_path)

        shutil.copy2(version_path, main_save_path)

        for ext in ('.png', '.jpg'):
            thumb_cache_file = os.path.join(SAVES_CACHE_DIR, f"{slot_base}{ext}")
            if os.path.exists(thumb_cache_file):
                try: os.remove(thumb_cache_file)
                except: pass

        try:
            cache_db.delete_save_full_cache(main_save_path)
        except Exception:
            pass

        return {'success': True, 'restoredFrom': version_filename, 'mainSave': main_save_name}
    except Exception as e:
        print(f"[saves] Error restoring version: {e}")
        return {'success': False, 'error': str(e)}


def delete_save_slot(slot_base, saves_dir, specific_version=None):
    """
    Удаляет слот сохранения или конкретную версию.
    """
    if not saves_dir or not os.path.isdir(saves_dir):
        return {'success': False, 'error': 'Invalid saves directory'}

    deleted = []
    try:
        if specific_version:
            v_path = os.path.join(saves_dir, specific_version)
            if os.path.isfile(v_path):
                os.remove(v_path)
                deleted.append(specific_version)
        elif os.path.isfile(os.path.join(saves_dir, slot_base)):
            # This is a specific backup file (e.g. Slot_00000002.save.pre_tex_del_...)
            target_f = os.path.join(saves_dir, slot_base)
            os.remove(target_f)
            deleted.append(slot_base)
            for ext in ('.png', '.jpg'):
                thumb_cache_file = os.path.join(SAVES_CACHE_DIR, f"{slot_base}{ext}")
                if os.path.exists(thumb_cache_file):
                    try: os.remove(thumb_cache_file)
                    except: pass
            try:
                cache_db.delete_save_full_cache(target_f)
            except Exception:
                pass
            return {'success': True, 'deletedFiles': deleted}
        else:
            for fn in os.listdir(saves_dir):
                if fn.startswith(slot_base) and (fn.endswith('.save') or '.save.ver' in fn or fn.endswith('.tmp')):
                    f_path = os.path.join(saves_dir, fn)
                    if os.path.isfile(f_path):
                        os.remove(f_path)
                        deleted.append(fn)

            for ext in ('.png', '.jpg'):
                thumb_cache_file = os.path.join(SAVES_CACHE_DIR, f"{slot_base}{ext}")
                if os.path.exists(thumb_cache_file):
                    try: os.remove(thumb_cache_file)
                    except: pass

            try:
                cache_db.delete_save_full_cache(os.path.join(saves_dir, f"{slot_base}.save"))
            except Exception:
                pass

        return {'success': True, 'deletedFiles': deleted}
    except Exception as e:
        print(f"[saves] Error deleting save: {e}")
        return {'success': False, 'error': str(e)}


def fast_image_size(raw):
    """
    Быстро определяет ширину и высоту изображения без полного декодирования.
    Поддерживает PNG (IHDR) и JPEG (SOF маркеры).
    """
    if not raw or len(raw) < 16:
        return None, None

    if raw.startswith(b'\x89PNG\r\n\x1a\n') and len(raw) >= 24:
        try:
            w, h = struct.unpack('>II', raw[16:24])
            return int(w), int(h)
        except Exception:
            return None, None

    if raw.startswith(b'\xff\xd8'):
        idx = 2
        l = len(raw)
        try:
            while idx < l - 8:
                if raw[idx] != 0xff:
                    idx += 1
                    continue
                marker = raw[idx + 1]
                if marker in (0xc0, 0xc1, 0xc2):
                    h, w = struct.unpack('>HH', raw[idx + 5:idx + 9])
                    return int(w), int(h)
                elif marker in (0xd9, 0xda):
                    break
                length = struct.unpack('>H', raw[idx + 2:idx + 4])[0]
                idx += 2 + length
        except Exception:
            return None, None

    return None, None


def get_save_custom_textures(save_path, force=False):
    """
    Извлекает список всех пользовательских текстур, фото и картин из файла сохранения (.save).
    Ресурс 0xe88db35f: фотографии симов, селфи, картины по фото (JPEG).
    Ресурс 0xf8e1457a: композитные текстуры участков / холсты (PNG).
    Использует персистентный SQLite кэш (saves_full_cache) для мгновенной отдачи.
    """
    if not save_path or not os.path.isfile(save_path):
        return []

    try:
        st = os.stat(save_path)
        mtime = st.st_mtime
        file_size = st.st_size
    except OSError:
        mtime = 0
        file_size = 0

    if not force and mtime > 0:
        cached = cache_db.get_save_textures_cache(save_path, mtime, file_size)
        if cached is not None:
            return cached

    try:
        pkg = open_package(save_path)
    except Exception as e:
        print(f"[saves] Error opening save package for custom textures: {e}")
        return []

    results = []
    for entry in pkg.entries:
        t = entry.key.type
        if t in (0xe88db35f, 0xf8e1457a):
            inst_hex = f"0x{entry.key.instance:016x}"
            type_hex = f"0x{t:08x}"
            is_photo = (t == 0xe88db35f)

            w, h = None, None
            try:
                raw = pkg.read(entry)
                size_bytes = len(raw)
                w, h = fast_image_size(raw)
            except Exception:
                size_bytes = entry.filesize

            results.append({
                'instanceHex': inst_hex,
                'instance': entry.key.instance,
                'typeHex': type_hex,
                'type': 'photo' if is_photo else 'texture',
                'typeName': 'Фото / Картина' if is_photo else 'Текстура участка',
                'format': 'JPEG' if is_photo else 'PNG',
                'size': size_bytes,
                'sizeFormatted': format_bytes_human(size_bytes),
                'width': w,
                'height': h,
                'resolution': f"{w}x{h}" if (w and h) else None,
            })

    # Сортировка: сначала фото, затем текстуры, по размеру файла (убывание)
    results.sort(key=lambda x: (0 if x['type'] == 'photo' else 1, -(x['size'] or 0)))

    if mtime > 0:
        try:
            cache_db.save_save_textures_cache(save_path, mtime, file_size, results)
        except Exception as e:
            print(f"[saves] Error saving textures cache to DB: {e}")

    return results


def read_save_custom_texture(save_path, instance, type_id=None):
    """
    Извлекает бинарные данные текстуры/изображения по instance ID.
    Возвращает (raw_bytes, mime_type).
    """
    if not save_path or not os.path.isfile(save_path):
        return None, None

    try:
        pkg = open_package(save_path)
    except Exception as e:
        print(f"[saves] Error opening package: {e}")
        return None, None

    if isinstance(instance, str):
        inst_int = int(instance, 16) if instance.lower().startswith('0x') else int(instance)
    else:
        inst_int = int(instance)

    if type_id is not None:
        if isinstance(type_id, str):
            t_int = int(type_id, 16) if type_id.lower().startswith('0x') else int(type_id)
        else:
            t_int = int(type_id)
        target_types = (t_int,)
    else:
        target_types = (0xe88db35f, 0xf8e1457a)

    for entry in pkg.entries:
        if entry.key.instance == inst_int and entry.key.type in target_types:
            try:
                raw = pkg.read(entry)
                mime = 'image/jpeg' if (entry.key.type == 0xe88db35f or raw.startswith(b'\xff\xd8')) else 'image/png'
                return raw, mime
            except Exception as e:
                print(f"[saves] Error reading custom texture {inst_int}: {e}")
                return None, None

    return None, None


def delete_save_custom_textures(save_path, target_items, create_backup=True):
    """
    Удаляет указанные пользовательские текстуры/фотографии из файла сохранения (.save).
    target_items: список hex-строк/чисел или объектов с полями instance/instanceHex, type/typeHex.
    Создает автоматическую страховочную копию сохранения перед операцией.
    """
    import shutil
    import time
    from ts4.dbpf import Package, CACHE
    from ts4.merge import write_package

    if not save_path or not os.path.isfile(save_path):
        return {'success': False, 'error': 'Save file not found'}

    if not target_items:
        return {'success': False, 'error': 'No items specified for deletion'}

    target_inst_set = set()
    target_key_set = set()

    for it in target_items:
        if isinstance(it, dict):
            inst = it.get('instance') or it.get('instanceHex')
            t = it.get('type') or it.get('typeHex')
        else:
            inst = it
            t = None

        if inst is None:
            continue

        try:
            inst_int = int(inst, 16) if isinstance(inst, str) and inst.lower().startswith('0x') else int(inst)
            target_inst_set.add(inst_int)
            if t is not None:
                t_int = int(t, 16) if isinstance(t, str) and t.lower().startswith('0x') else int(t)
                target_key_set.add((t_int, inst_int))
        except (ValueError, TypeError):
            continue

    if not target_inst_set and not target_key_set:
        return {'success': False, 'error': 'Invalid target instances'}

    try:
        pkg = Package(save_path)
    except Exception as e:
        return {'success': False, 'error': f'Failed to open save package: {e}'}

    if not pkg or not pkg.entries:
        return {'success': False, 'error': 'Save package is empty or invalid'}

    deleted_instances = []
    kept_entries = []

    for entry in pkg.entries:
        t = entry.key.type
        inst = entry.key.instance
        is_texture_type = (t in (0xe88db35f, 0xf8e1457a))
        should_delete = False

        if is_texture_type:
            if (t, inst) in target_key_set:
                should_delete = True
            elif inst in target_inst_set:
                should_delete = True

        if should_delete:
            deleted_instances.append(f"0x{inst:016x}")
        else:
            kept_entries.append(entry)

    if not deleted_instances:
        return {'success': False, 'error': 'No matching textures found to delete'}

    backup_path = None
    if create_backup:
        saves_dir = os.path.dirname(os.path.abspath(save_path))
        save_name = os.path.basename(save_path)
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        backup_name = f"{save_name}.pre_tex_del_{timestamp}"
        backup_path = os.path.join(saves_dir, backup_name)
        try:
            shutil.copy2(save_path, backup_path)
        except Exception as e:
            print(f"[saves] Warning: failed to create pre-deletion backup: {e}")
            backup_path = None

    tmp_path = save_path + f".tmp_{os.getpid()}_{int(time.time())}"
    try:
        write_package(tmp_path, kept_entries, save_path)
        test_pkg = Package(tmp_path)
        if len(test_pkg.entries) != len(kept_entries):
            raise ValueError(f"Package validation failed: expected {len(kept_entries)} entries, got {len(test_pkg.entries)}")
        os.replace(tmp_path, save_path)
    except Exception as e:
        if os.path.exists(tmp_path):
            try: os.remove(tmp_path)
            except: pass
        return {'success': False, 'error': f'Failed to write modified save: {e}'}

    CACHE.clear()
    try:
        cache_db.delete_save_full_cache(save_path)
    except Exception:
        pass

    new_textures = get_save_custom_textures(save_path, force=True)

    return {
        'success': True,
        'deletedCount': len(deleted_instances),
        'deletedInstances': deleted_instances,
        'count': len(new_textures),
        'textures': new_textures,
        'backupPath': backup_path
    }



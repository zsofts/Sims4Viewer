"""
ts4.loading_screens — Менеджер и конструктор загрузочных экранов The Sims 4.

Функции:
- Поиск загрузочных экранов (TransitionScreen.gfx: T=0x62ECC59A, G=0x0, I=0x432D1D2ADDFFC6D8)
  в папке Mods и в пользовательской библиотеке.
- Извлечение активного фонового изображения через разбор SWF/GFX DefineShape -> Bitmap
  (игнорирует неиспользуемые шаблонные дубли).
- Безопасный обмен (Swap) между Mods и библиотекой, разрешение конфликтов (>=2 экранов в Mods).
- Оптимизация .package (удаление неиспользуемых шаблонных картинок внутри GFX).
- Создание пользовательского загрузочного экрана из любого изображения (включая скриншоты).
"""

import base64
import ctypes
import hashlib
import io
import json
import math
import os
import random
import re
import shutil
import struct
import threading
import time
import zlib
from collections import Counter, deque
from typing import Any, Dict, List, Optional, Set, Tuple

from PIL import Image, ImageDraw, ImageFilter, ImageOps, ImageSequence

from ts4.dbpf import Package, ResourceKey
from ts4.paths import BASE_DIR, CACHE_THUMB_DIR

try:
    import numpy as np
except ImportError:
    np = None

try:
    from scipy import ndimage as _scipy_ndimage
except ImportError:
    _scipy_ndimage = None

GFX_TYPE = 0x62ECC59A
LOADING_SCREEN_GROUP = 0x00000000
LOADING_SCREEN_INSTANCE = 0x432D1D2ADDFFC6D8
LOADING_SCREEN_KEY = ResourceKey(GFX_TYPE, LOADING_SCREEN_GROUP, LOADING_SCREEN_INSTANCE)

IMAGE_TAG_TYPES = (20, 21, 35, 36, 90)
SHAPE_TAG_TYPES = (2, 22, 32, 83)
CHARACTER_DEF_TAG_TYPES = (
    2, 10, 11, 13, 14, 20, 21, 22, 32, 33, 34, 35, 36, 37,
    39, 46, 48, 75, 83, 84, 90, 1008, 1009,
)

PREVIEW_CACHE_DIR = os.path.join(CACHE_THUMB_DIR, 'loading_screens')
SCAN_CACHE_PATH = os.path.join(PREVIEW_CACHE_DIR, 'ls_scan_cache.json')

_INDEX_CACHE_LOCK = threading.Lock()
_INDEX_CACHE: Dict[str, Tuple[int, int, bool]] = {}
_META_CACHE_LOCK = threading.Lock()
_META_CACHE: Dict[str, Tuple[int, int, Dict[str, Any]]] = {}

_DISK_CACHE_LOCK = threading.Lock()
_DISK_CACHE_LOADED = False
_DISK_CACHE_DIRTY = False

_FOLDER_SNAPSHOT_LOCK = threading.Lock()
_FOLDER_SNAPSHOT_CACHE: Dict[str, Tuple[Tuple[Tuple[str, int, int], ...], List[Dict[str, Any]]]] = {}

_TEMPLATE_AVAIL_LOCK = threading.Lock()
_TEMPLATE_AVAIL_CACHE: Dict[Tuple[str, str, str], Tuple[float, bool]] = {}

_SCAN_PROGRESS_LOCK = threading.Lock()
_SCAN_PROGRESS: Dict[str, Any] = {
    'running': False,
    'phase': 'idle',
    'processed': 0,
    'total': 0,
    'percent': 0,
    'currentFile': '',
    'foundCount': 0,
}

VANILLA_GAME_CANDIDATES = (
    r'C:\Program Files (x86)\Origin Games\The Sims 4',
    r'C:\Program Files\EA Games\The Sims 4',
    r'C:\Program Files (x86)\Steam\steamapps\common\The Sims 4',
    r'C:\Games\The Sims 4',
    r'D:\Games\The Sims 4',
)


def _format_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024.0:.1f} KB"
    return f"{num_bytes / (1024.0 * 1024.0):.2f} MB"


def _norm_abs(path: str) -> str:
    return os.path.normcase(os.path.normpath(os.path.realpath(path)))


def validate_library_dir(lib_dir: str, mods_dir: Optional[str]) -> Tuple[bool, str]:
    """
    Проверяет, что папка библиотеки существует и НЕ пересекается с папкой Mods
    (не совпадает с ней, не лежит внутри Mods и не содержит Mods внутри себя).
    """
    if not lib_dir or not isinstance(lib_dir, str):
        return False, 'Не указан путь к папке загрузочных экранов.'
    lib_dir = lib_dir.strip()
    if not os.path.isdir(lib_dir):
        return False, 'Указанная папка не существует.'

    if mods_dir and os.path.isdir(mods_dir):
        n_lib = _norm_abs(lib_dir)
        n_mods = _norm_abs(mods_dir)
        if n_lib == n_mods:
            return False, 'Папка загрузочных экранов не может совпадать с папкой Mods.'
        try:
            common = os.path.commonpath([n_lib, n_mods])
            if common == n_mods:
                return False, 'Папка загрузочных экранов не может находиться внутри папки Mods.'
            if common == n_lib:
                return False, 'Папка загрузочных экранов не может быть родительской папкой для Mods.'
        except ValueError:
            # Разные диски — пересечение невозможно
            pass
    return True, ''


def is_subpath(child_path: str, parent_dir: str) -> bool:
    if not child_path or not parent_dir or not os.path.isdir(parent_dir):
        return False
    try:
        n_child = _norm_abs(child_path)
        n_parent = _norm_abs(parent_dir)
        return os.path.commonpath([n_child, n_parent]) == n_parent
    except ValueError:
        return False


def get_scan_progress() -> Dict[str, Any]:
    with _SCAN_PROGRESS_LOCK:
        return dict(_SCAN_PROGRESS)


def set_scan_progress(**kwargs: Any) -> None:
    with _SCAN_PROGRESS_LOCK:
        _SCAN_PROGRESS.update(kwargs)


def _ensure_disk_cache_loaded() -> None:
    global _DISK_CACHE_LOADED
    if _DISK_CACHE_LOADED:
        return
    with _DISK_CACHE_LOCK:
        if _DISK_CACHE_LOADED:
            return
        try:
            if os.path.isfile(SCAN_CACHE_PATH):
                with open(SCAN_CACHE_PATH, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                if isinstance(data, dict) and data.get('v') == 1:
                    raw_idx = data.get('index') or {}
                    raw_meta = data.get('meta') or {}
                    with _INDEX_CACHE_LOCK:
                        for k, v in raw_idx.items():
                            if isinstance(v, list) and len(v) == 3:
                                _INDEX_CACHE[str(k)] = (int(v[0]), int(v[1]), bool(v[2]))
                    with _META_CACHE_LOCK:
                        for k, v in raw_meta.items():
                            if isinstance(v, list) and len(v) == 3 and isinstance(v[2], dict):
                                _META_CACHE[str(k)] = (int(v[0]), int(v[1]), dict(v[2]))
        except Exception:
            pass
        _DISK_CACHE_LOADED = True


def _save_disk_cache_if_dirty() -> None:
    global _DISK_CACHE_DIRTY
    with _DISK_CACHE_LOCK:
        if not _DISK_CACHE_DIRTY:
            return
        try:
            os.makedirs(PREVIEW_CACHE_DIR, exist_ok=True)
            with _INDEX_CACHE_LOCK:
                idx_dump = {k: [v[0], v[1], v[2]] for k, v in _INDEX_CACHE.items()}
            with _META_CACHE_LOCK:
                meta_dump = {k: [v[0], v[1], v[2]] for k, v in _META_CACHE.items()}
            payload = {'v': 1, 'index': idx_dump, 'meta': meta_dump}
            tmp_path = SCAN_CACHE_PATH + '.tmp'
            with open(tmp_path, 'w', encoding='utf-8') as f:
                json.dump(payload, f, ensure_ascii=False)
            os.replace(tmp_path, SCAN_CACHE_PATH)
            _DISK_CACHE_DIRTY = False
        except Exception:
            pass


def is_loading_screen_package(pkg_path: str, stat_info: Optional[Tuple[int, int]] = None) -> bool:
    """Быстрая проверка по DBPF-индексу без чтения тела GFX (с памятью + дисковым кэшем)."""
    global _DISK_CACHE_DIRTY
    if not pkg_path:
        return False
    _ensure_disk_cache_loaded()

    if stat_info is not None:
        mtime_ns, fsize = stat_info
        if fsize < 96:
            return False
    else:
        if not os.path.isfile(pkg_path):
            return False
        try:
            st = os.stat(pkg_path)
            mtime_ns = getattr(st, 'st_mtime_ns', int(st.st_mtime * 1e9))
            fsize = st.st_size
            if fsize < 96:
                return False
        except OSError:
            return False

    key_cache = _norm_abs(pkg_path)
    with _INDEX_CACHE_LOCK:
        cached = _INDEX_CACHE.get(key_cache)
        if cached and cached[0] == mtime_ns and cached[1] == fsize:
            return cached[2]

    found = False
    try:
        pkg = Package(pkg_path)
        found = pkg.get_entry(LOADING_SCREEN_KEY) is not None
    except Exception:
        found = False

    with _INDEX_CACHE_LOCK:
        _INDEX_CACHE[key_cache] = (mtime_ns, fsize, found)
    with _DISK_CACHE_LOCK:
        _DISK_CACHE_DIRTY = True
    return found


def invalidate_cache(pkg_path: Optional[str] = None) -> None:
    global _DISK_CACHE_DIRTY
    if pkg_path:
        k = _norm_abs(pkg_path)
        with _INDEX_CACHE_LOCK:
            _INDEX_CACHE.pop(k, None)
        with _META_CACHE_LOCK:
            _META_CACHE.pop(k, None)
        with _FOLDER_SNAPSHOT_LOCK:
            drop_dirs = [
                d for d in _FOLDER_SNAPSHOT_CACHE.keys()
                if k == d or k.startswith(d.rstrip('\\/') + os.sep) or k.startswith(d.rstrip('\\/') + '/')
            ]
            for d in drop_dirs:
                _FOLDER_SNAPSHOT_CACHE.pop(d, None)
    else:
        with _INDEX_CACHE_LOCK:
            _INDEX_CACHE.clear()
        with _META_CACHE_LOCK:
            _META_CACHE.clear()
        with _FOLDER_SNAPSHOT_LOCK:
            _FOLDER_SNAPSHOT_CACHE.clear()
    with _TEMPLATE_AVAIL_LOCK:
        _TEMPLATE_AVAIL_CACHE.clear()
    with _DISK_CACHE_LOCK:
        _DISK_CACHE_DIRTY = True


# ---------------------------------------------------------------------------
# Scaleform GFX / SWF binary parsing & reconstruction
# ---------------------------------------------------------------------------

def _get_swf_header_end(data: bytes) -> int:
    if len(data) < 13:
        raise ValueError('GFX data too short')
    sig = data[:3]
    if sig not in (b'GFX', b'FWS', b'CWS'):
        raise ValueError(f'Unsupported GFX/SWF signature: {sig!r}')
    nbits = data[8] >> 3
    total_bits = 5 + nbits * 4
    rect_bytes = (total_bits + 7) // 8
    header_end = 8 + rect_bytes + 4
    if header_end > len(data):
        raise ValueError('Invalid SWF header RECT length')
    return header_end


def _ensure_uncompressed_swf(data: bytes) -> bytes:
    if len(data) >= 8 and data[:3] == b'CWS':
        body = zlib.decompress(data[8:])
        return b'FWS' + data[3:4] + struct.pack('<I', 8 + len(body)) + body
    return data


def parse_gfx_tags(data: bytes) -> Tuple[bytes, List[Tuple[int, bytes]]]:
    """Разбирает GFX/SWF на (header_prefix, [(tag_type, payload), ...])."""
    data = _ensure_uncompressed_swf(data)
    header_end = _get_swf_header_end(data)
    header_prefix = data[:header_end]
    pos = header_end
    tags: List[Tuple[int, bytes]] = []
    n = len(data)
    while pos + 2 <= n:
        hdr = struct.unpack_from('<H', data, pos)[0]
        pos += 2
        tag_type = hdr >> 6
        tag_len = hdr & 0x3F
        if tag_len == 0x3F:
            if pos + 4 > n:
                break
            tag_len = struct.unpack_from('<I', data, pos)[0]
            pos += 4
        payload = data[pos:pos + tag_len]
        pos += tag_len
        tags.append((tag_type, payload))
        if tag_type == 0:
            break
    return header_prefix, tags


def pack_swf_tag(tag_type: int, payload: bytes, force_long: bool = False) -> bytes:
    length = len(payload)
    if force_long or length >= 0x3F:
        hdr = ((tag_type & 0x3FF) << 6) | 0x3F
        return struct.pack('<HI', hdr, length) + payload
    hdr = ((tag_type & 0x3FF) << 6) | (length & 0x3F)
    return struct.pack('<H', hdr) + payload


def rebuild_gfx(header_prefix: bytes, tags: List[Tuple[int, bytes]]) -> bytes:
    chunks = [header_prefix]
    for tt, payload in tags:
        force_long = tt in IMAGE_TAG_TYPES
        chunks.append(pack_swf_tag(tt, payload, force_long=force_long))
    if not tags or tags[-1][0] != 0:
        chunks.append(pack_swf_tag(0, b''))
    out = bytearray(b''.join(chunks))
    struct.pack_into('<I', out, 4, len(out))
    return bytes(out)


def _parse_sprite_subtags(payload: bytes) -> List[Tuple[int, bytes]]:
    spos = 4
    sub_tags: List[Tuple[int, bytes]] = []
    while spos + 2 <= len(payload):
        shdr = struct.unpack_from('<H', payload, spos)[0]
        spos += 2
        stt = shdr >> 6
        stl = shdr & 0x3F
        if stl == 0x3F:
            if spos + 4 > len(payload):
                break
            stl = struct.unpack_from('<I', payload, spos)[0]
            spos += 4
        sub_tags.append((stt, payload[spos:spos + stl]))
        spos += stl
        if stt == 0:
            break
    return sub_tags


def _collect_placed_cids_from_stream(tags: List[Tuple[int, bytes]]) -> Set[int]:
    cids: Set[int] = set()
    for tt, p in tags:
        if tt == 4 and len(p) >= 2:
            cids.add(struct.unpack_from('<H', p, 0)[0])
        elif tt == 26 and len(p) >= 5:
            if p[0] & 0x02:
                cids.add(struct.unpack_from('<H', p, 3)[0])
        elif tt == 70 and len(p) >= 6:
            if p[0] & 0x02:
                cids.add(struct.unpack_from('<H', p, 4)[0])
    return cids


def _extract_shape_referenced_cids(tags: List[Tuple[int, bytes]]) -> Tuple[Optional[int], Set[int]]:
    """
    Ищет ID картинок, на которые ссылаются DefineShape/DefineMorphShape (2, 22, 32, 46, 83, 84),
    а также PlaceObject/2/3 (4, 26, 70) на главном таймлайне и внутри DefineSprite (39).
    Возвращает (shape6_bitmap_cid, all_referenced_cids).
    """
    image_cids: Set[int] = set()
    for tt, p in tags:
        if tt in IMAGE_TAG_TYPES and len(p) >= 2:
            image_cids.add(struct.unpack_from('<H', p, 0)[0])

    shape6_cid: Optional[int] = None
    ref_cids: Set[int] = set()
    shape_and_morph = SHAPE_TAG_TYPES + (46, 84)
    for tt, p in tags:
        if tt in shape_and_morph and len(p) >= 6:
            scid = struct.unpack_from('<H', p, 0)[0]
            for ftype in (0x40, 0x41, 0x42, 0x43):
                idx = 0
                while True:
                    idx = p.find(bytes([ftype]), idx)
                    if idx < 0 or idx + 3 > len(p):
                        break
                    cand = struct.unpack_from('<H', p, idx + 1)[0]
                    if cand in image_cids:
                        ref_cids.add(cand)
                        if scid == 6 and shape6_cid is None:
                            shape6_cid = cand
                    idx += 1
        elif tt == 39 and len(p) >= 4:
            sub_tags = _parse_sprite_subtags(p)
            ref_cids |= (_collect_placed_cids_from_stream(sub_tags) & image_cids)

    ref_cids |= (_collect_placed_cids_from_stream(tags) & image_cids)
    return shape6_cid, ref_cids


def extract_plumbob_frame_cids(tags: List[Tuple[int, bytes]]) -> List[int]:
    """
    Извлекает упорядоченный список ID растровых кадров (bitmap CID) кастомного Пламбоба
    из SymbolClass (GenericPlumbobLogoAnimation) -> DefineSprite -> DefineShape.
    Для стандартного векторного пламбоба возвращает [].
    """
    sprites: Dict[int, List[Tuple[int, bytes]]] = {}
    shapes: Dict[int, bytes] = {}
    image_cids: Set[int] = set()
    plumbob_cid: Optional[int] = None

    for tt, p in tags:
        if tt == 76 and len(p) >= 2:
            cnt = struct.unpack_from('<H', p, 0)[0]
            sp = 2
            for _ in range(cnt):
                if sp + 2 > len(p):
                    break
                cid = struct.unpack_from('<H', p, sp)[0]
                sp += 2
                nul = p.find(b'\x00', sp)
                if nul < 0:
                    break
                name = p[sp:nul].decode('utf-8', 'replace')
                sp = nul + 1
                if 'plumbob' in name.lower():
                    plumbob_cid = cid
        elif tt == 39 and len(p) >= 4:
            scid = struct.unpack_from('<H', p, 0)[0]
            sprites[scid] = _parse_sprite_subtags(p)
        elif tt in SHAPE_TAG_TYPES and len(p) >= 2:
            shapes[struct.unpack_from('<H', p, 0)[0]] = p
        elif tt in IMAGE_TAG_TYPES and len(p) >= 2:
            image_cids.add(struct.unpack_from('<H', p, 0)[0])

    if plumbob_cid is None or plumbob_cid not in sprites:
        if 61 in sprites:
            plumbob_cid = 61
        else:
            return []

    def _collect_frames(scid: int, depth: int = 0) -> List[List[int]]:
        if scid not in sprites:
            return []
        dl: Dict[int, int] = {}
        frames: List[List[int]] = []
        for stt, sp in sprites[scid]:
            if stt == 1:
                frames.append([dl[d] for d in sorted(dl.keys())])
            elif stt == 26 and len(sp) >= 3:
                flags = sp[0]
                d = struct.unpack_from('<H', sp, 1)[0]
                if (flags & 0x02) and len(sp) >= 5:
                    dl[d] = struct.unpack_from('<H', sp, 3)[0]
            elif stt == 70 and len(sp) >= 4:
                flags1 = sp[0]
                d = struct.unpack_from('<H', sp, 2)[0]
                if (flags1 & 0x02) and len(sp) >= 6:
                    dl[d] = struct.unpack_from('<H', sp, 4)[0]
            elif stt == 28 and len(sp) >= 2:
                d = struct.unpack_from('<H', sp, 0)[0]
                dl.pop(d, None)
        uniq = {c for f in frames for c in f}
        if len(uniq) == 1:
            only_c = next(iter(uniq))
            if only_c in sprites and depth < 3:
                return _collect_frames(only_c, depth + 1)
        return frames

    frames = _collect_frames(plumbob_cid)
    seq: List[int] = []
    for f in frames:
        for ch_id in f:
            if ch_id in image_cids:
                seq.append(ch_id)
                break
            sp_bytes = shapes.get(ch_id)
            if not sp_bytes:
                continue
            found_ic = None
            for ftype in (0x40, 0x41, 0x42, 0x43):
                idx = 0
                while True:
                    idx = sp_bytes.find(bytes([ftype]), idx)
                    if idx < 0 or idx + 3 > len(sp_bytes):
                        break
                    cand = struct.unpack_from('<H', sp_bytes, idx + 1)[0]
                    if cand in image_cids:
                        found_ic = cand
                        break
                    idx += 1
                if found_ic is not None:
                    break
            if found_ic is not None:
                seq.append(found_ic)
                break
    return seq


def _get_symbol_class_cids(tags: List[Tuple[int, bytes]]) -> Set[int]:
    cids: Set[int] = set()
    for tt, p in tags:
        if tt == 76 and len(p) >= 2:
            cnt = struct.unpack_from('<H', p, 0)[0]
            sp = 2
            for _ in range(cnt):
                if sp + 2 > len(p):
                    break
                cid = struct.unpack_from('<H', p, sp)[0]
                cids.add(cid)
                sp += 2
                nul = p.find(b'\x00', sp)
                if nul < 0:
                    break
                sp = nul + 1
    return cids


def _image_tag_info(tt: int, payload: bytes) -> Tuple[int, int, int]:
    """Возвращает (cid, width, height) без полной распаковки zlib."""
    if len(payload) < 2:
        return -1, 0, 0
    cid = struct.unpack_from('<H', payload, 0)[0]
    if tt in (20, 36) and len(payload) >= 7:
        _, _, w, h = struct.unpack_from('<HBHH', payload, 0)
        return cid, w, h
    if tt in (21, 35, 90):
        # JPEG: можно быстро прочитать размер через PIL
        try:
            img_bytes = _extract_jpeg_bytes_from_tag(tt, payload)
            if img_bytes:
                with Image.open(io.BytesIO(img_bytes)) as im:
                    return cid, im.width, im.height
        except Exception:
            pass
    return cid, 0, 0


def _extract_jpeg_bytes_from_tag(tt: int, payload: bytes) -> Optional[bytes]:
    if len(payload) < 4:
        return None
    if tt == 21:
        raw = payload[2:]
    elif tt == 35:
        if len(payload) < 6:
            return None
        alpha_off = struct.unpack_from('<I', payload, 2)[0]
        raw = payload[6:6 + alpha_off]
    elif tt == 90:
        if len(payload) < 8:
            return None
        alpha_off = struct.unpack_from('<I', payload, 2)[0]
        raw = payload[8:8 + alpha_off]
    else:
        return None
    # SWF JPEG2 может начинаться с ошибочной пары 0xFF 0xD9 0xFF 0xD8 или иметь SOI позже
    if raw.startswith(b'\xff\xd9\xff\xd8'):
        raw = raw[2:]
    soi = raw.find(b'\xff\xd8')
    if soi > 0:
        raw = raw[soi:]
    return raw if raw.startswith(b'\xff\xd8') else None


def decode_swf_image_rgba(tt: int, payload: bytes) -> Optional[Image.Image]:
    """Декодирует растровый SWF-тег (20, 21, 35, 36, 90) в PIL.Image RGBA."""
    if tt in (21, 35, 90):
        raw_jpg = _extract_jpeg_bytes_from_tag(tt, payload)
        if not raw_jpg:
            return None
        with Image.open(io.BytesIO(raw_jpg)) as im:
            rgb_im = im.convert('RGB')
        if tt in (35, 90):
            try:
                hdr_sz = 6 if tt == 35 else 8
                alpha_off = struct.unpack_from('<I', payload, 2)[0]
                alpha_raw = payload[hdr_sz + alpha_off:]
                if alpha_raw:
                    alpha_bytes = zlib.decompress(alpha_raw)
                    w, h = rgb_im.size
                    if len(alpha_bytes) >= w * h:
                        a_im = Image.frombytes('L', (w, h), alpha_bytes[:w * h])
                        rgba_im = rgb_im.convert('RGBA')
                        rgba_im.putalpha(a_im)
                        return rgba_im
            except Exception:
                pass
        return rgb_im.convert('RGBA')

    if tt in (20, 36) and len(payload) >= 7:
        _, fmt, w, h = struct.unpack_from('<HBHH', payload, 0)
        if w <= 0 or h <= 0:
            return None
        if fmt == 5:
            raw = zlib.decompress(payload[7:])
            expected = w * h * 4
            if len(raw) < expected:
                return None
            if np is not None:
                arr = np.frombuffer(raw[:expected], dtype=np.uint8).reshape((h, w, 4))
                rgb = arr[:, :, 1:4]
                if tt == 36:
                    alpha = arr[:, :, 0]
                    if np.all(alpha == 255):
                        out_arr = np.empty((h, w, 4), dtype=np.uint8)
                        out_arr[:, :, :3] = rgb
                        out_arr[:, :, 3] = 255
                        return Image.fromarray(out_arr, 'RGBA')
                    rgb_f = rgb.astype(np.float32)
                    a_safe = np.maximum(alpha.astype(np.float32), 1.0)[..., None] / 255.0
                    unpremult = np.where(alpha[..., None] > 0, np.clip(rgb_f / a_safe, 0, 255), 0).astype(np.uint8)
                    out_arr = np.concatenate([unpremult, alpha[..., None]], axis=-1)
                    return Image.fromarray(out_arr, 'RGBA')
                out_arr = np.empty((h, w, 4), dtype=np.uint8)
                out_arr[:, :, :3] = rgb
                out_arr[:, :, 3] = 255
                return Image.fromarray(out_arr, 'RGBA')
            else:
                img_raw = Image.frombytes('RGBA', (w, h), raw[:expected])
                a, r, g, b = img_raw.split()
                if tt != 36:
                    a = Image.new('L', (w, h), 255)
                return Image.merge('RGBA', (r, g, b, a))

        if fmt == 3 and len(payload) >= 8:
            color_count = payload[7] + 1
            raw = zlib.decompress(payload[8:])
            bpp = 4 if tt == 36 else 3
            pal_len = color_count * bpp
            palette = raw[:pal_len]
            pixels = raw[pal_len:]
            stride = (w + 3) & ~3
            out = Image.new('RGBA', (w, h))
            pix_rgba = bytearray(w * h * 4)
            for y in range(h):
                row_off = y * stride
                for x in range(w):
                    cidx = pixels[row_off + x]
                    po = cidx * bpp
                    if po + 2 < len(palette):
                        dst = (y * w + x) * 4
                        pix_rgba[dst] = palette[po]
                        pix_rgba[dst + 1] = palette[po + 1]
                        pix_rgba[dst + 2] = palette[po + 2]
                        pix_rgba[dst + 3] = palette[po + 3] if tt == 36 and po + 3 < len(palette) else 255
            out.frombytes(bytes(pix_rgba))
            return out
    return None


def decode_swf_image(tt: int, payload: bytes) -> Optional[Image.Image]:
    """Декодирует растровый SWF-тег (20, 21, 35, 36, 90) в PIL.Image RGB."""
    rgba = decode_swf_image_rgba(tt, payload)
    return rgba.convert('RGB') if rgba is not None else None


def analyze_gfx_images(data: bytes) -> Dict[str, Any]:
    """
    Находит активный фон загрузочного экрана, кадры кастомного пламбоба и неиспользуемые шаблонные картинки.
    """
    header_prefix, tags = parse_gfx_tags(data)
    shape6_cid, shape_refs = _extract_shape_referenced_cids(tags)
    sym_refs = _get_symbol_class_cids(tags)
    plumbob_cids = extract_plumbob_frame_cids(tags)
    all_refs = shape_refs | sym_refs | set(plumbob_cids)

    imgs: List[Tuple[int, int, int, int, bytes]] = []  # (tt, cid, w, h, payload)
    max_cid = 0
    for tt, p in tags:
        if tt in CHARACTER_DEF_TAG_TYPES and len(p) >= 2:
            c = struct.unpack_from('<H', p, 0)[0]
            if c < 0x8000 and c > max_cid:
                max_cid = c
        if tt in IMAGE_TAG_TYPES:
            cid, w, h = _image_tag_info(tt, p)
            imgs.append((tt, cid, w, h, p))

    active_entry = None
    # 1. Приоритет — картинка, привязанная к Shape 6 (фоновая плашка Sims 4)
    if shape6_cid is not None:
        for entry in imgs:
            if entry[1] == shape6_cid:
                active_entry = entry
                break
    # 2. Иначе — самая большая картинка среди упомянутых в DefineShape
    if active_entry is None and shape_refs:
        ref_imgs = [e for e in imgs if e[1] in shape_refs]
        if ref_imgs:
            active_entry = max(ref_imgs, key=lambda e: (e[2] * e[3], len(e[4])))
    # 3. Фоллбэк — самая большая картинка в потоке
    if active_entry is None and imgs:
        active_entry = max(imgs, key=lambda e: (e[2] * e[3], len(e[4])))

    active_cid = active_entry[1] if active_entry else None
    orphaned = [
        e for e in imgs
        if e[1] != active_cid
        and e[1] not in all_refs
        and e[2] >= 1000
        and e[3] >= 600
        and e[2] > e[3]
        and len(e[4]) >= 256 * 1024
    ]
    orphaned_bytes = sum(len(e[4]) for e in orphaned)

    return {
        'headerPrefix': header_prefix,
        'tags': tags,
        'maxCid': max_cid,
        'activeEntry': active_entry,
        'plumbobFrameCids': plumbob_cids,
        'plumbobFrameCount': len(plumbob_cids),
        'referencedCids': all_refs,
        'orphanedEntries': orphaned,
        'orphanedCount': len(orphaned),
        'orphanedBytes': orphaned_bytes,
    }


def get_plumbob_preview_path(pkg_path: str, animated: bool = True) -> Optional[str]:
    """
    Извлекает и кэширует кастомный пламбоб из TransitionScreen.gfx:
    - animated=True -> анимированный RGBA WebP для просмотра
    - animated=False -> статичный первый кадр RGBA WebP для карточек галереи
    """
    if not pkg_path or not os.path.isfile(pkg_path):
        return None
    os.makedirs(PREVIEW_CACHE_DIR, exist_ok=True)
    digest, _, _ = _cache_key_for_file(pkg_path)
    anim_path = os.path.join(PREVIEW_CACHE_DIR, f"{digest}_plumbob_anim_v2.webp")
    static_path = os.path.join(PREVIEW_CACHE_DIR, f"{digest}_plumbob_static_v2.webp")

    target_path = anim_path if animated else static_path
    if os.path.isfile(target_path) and os.path.getsize(target_path) > 0:
        return target_path

    pkg = Package(pkg_path)
    entry = pkg.get_entry(LOADING_SCREEN_KEY)
    if entry is None:
        return None
    gfx_data = pkg.read(entry)
    analysis = analyze_gfx_images(gfx_data)
    pb_cids = analysis.get('plumbobFrameCids') or []
    if not pb_cids:
        return None

    img_tags_by_cid: Dict[int, Tuple[int, bytes]] = {}
    for tt, p in analysis['tags']:
        if tt in IMAGE_TAG_TYPES and len(p) >= 2:
            img_tags_by_cid[struct.unpack_from('<H', p, 0)[0]] = (tt, p)

    # Для статичного превью при необходимости достаточно 1 кадра, но для единой обрезки
    # декодируем уникальные кадры один раз и сохраняем сразу оба варианта.
    runs: List[Tuple[int, int]] = []
    for cid in pb_cids:
        if runs and runs[-1][0] == cid:
            runs[-1] = (cid, runs[-1][1] + 1)
        else:
            runs.append((cid, 1))

    decoded_cache: Dict[int, Image.Image] = {}
    frames: List[Image.Image] = []
    frame_ticks: List[int] = []
    for cid, tick_cnt in runs:
        im = decoded_cache.get(cid)
        if im is None:
            tag_pair = img_tags_by_cid.get(cid)
            if not tag_pair:
                continue
            im = decode_swf_image_rgba(tag_pair[0], tag_pair[1])
            if im is None:
                continue
            decoded_cache[cid] = im
        frames.append(im)
        frame_ticks.append(tick_cnt)

    if not frames:
        return None

    # Сохраняем полные пропорции холста Пламбоба (RECT 186:376) без жесткой обрезки,
    # чтобы размер в превью строго соответствовал реальному размеру в игре.
    sized_anim: List[Image.Image] = [
        f.resize((124, 250), Image.Resampling.LANCZOS) for f in frames
    ]

    if not os.path.isfile(static_path):
        st_im = frames[0].resize((62, 125), Image.Resampling.LANCZOS)
        tmp_st = static_path + '.tmp'
        st_im.save(tmp_st, format='WEBP', quality=86, method=4)
        os.replace(tmp_st, static_path)

    if not os.path.isfile(anim_path):
        tmp_an = anim_path + '.tmp'
        if len(sized_anim) > 1:
            hp = analysis.get('headerPrefix') or b''
            swf_fps = 30.0
            if len(hp) >= 4:
                fps_raw = struct.unpack_from('<H', hp, len(hp) - 4)[0] / 256.0
                if 5.0 <= fps_raw <= 120.0:
                    swf_fps = fps_raw
            has_var_ticks = any(t > 1 for t in frame_ticks)
            webp_dur: Any = (
                [max(25, int(round(t * 1000.0 / swf_fps))) for t in frame_ticks]
                if has_var_ticks
                else 60
            )
            sized_anim[0].save(
                tmp_an,
                format='WEBP',
                save_all=True,
                append_images=sized_anim[1:],
                duration=webp_dur,
                loop=0,
                background=(0, 0, 0, 0),
                quality=86,
                method=4,
            )
        else:
            sized_anim[0].save(tmp_an, format='WEBP', quality=86, method=4)
        os.replace(tmp_an, anim_path)

    return target_path if os.path.isfile(target_path) else None


# ---------------------------------------------------------------------------
# Preview Caching & Metadata Inspection
# ---------------------------------------------------------------------------

def _cache_key_for_file(pkg_path: str) -> Tuple[str, int, int]:
    st = os.stat(pkg_path)
    mtime_ns = getattr(st, 'st_mtime_ns', int(st.st_mtime * 1e9))
    raw = f"{_norm_abs(pkg_path)}|{mtime_ns}|{st.st_size}"
    digest = hashlib.md5(raw.encode('utf-8')).hexdigest()[:24]
    return digest, mtime_ns, st.st_size


def get_preview_image_path(pkg_path: str, full: bool = False) -> Tuple[Optional[str], int, int]:
    """
    Возвращает путь к кэшированному превью (.webp для карточки, .png для полного просмотра)
    и исходные размеры изображения (width, height).
    """
    if not os.path.isfile(pkg_path):
        return None, 0, 0
    os.makedirs(PREVIEW_CACHE_DIR, exist_ok=True)
    digest, _, _ = _cache_key_for_file(pkg_path)
    thumb_path = os.path.join(PREVIEW_CACHE_DIR, f"{digest}_thumb.webp")
    full_path = os.path.join(PREVIEW_CACHE_DIR, f"{digest}_full.png")
    dim_path = os.path.join(PREVIEW_CACHE_DIR, f"{digest}.dim")

    target_path = full_path if full else thumb_path
    if os.path.isfile(target_path) and os.path.getsize(target_path) > 0:
        w, h = 0, 0
        if os.path.isfile(dim_path):
            try:
                parts = open(dim_path, 'r', encoding='utf-8').read().strip().split('x')
                w, h = int(parts[0]), int(parts[1])
            except Exception:
                pass
        if w == 0 or h == 0:
            try:
                with Image.open(full_path if os.path.isfile(full_path) else target_path) as im:
                    w, h = im.size
            except Exception:
                pass
        return target_path, w, h

    # Декодируем из .package
    pkg = Package(pkg_path)
    entry = pkg.get_entry(LOADING_SCREEN_KEY)
    if entry is None:
        return None, 0, 0
    gfx_data = pkg.read(entry)
    analysis = analyze_gfx_images(gfx_data)
    active = analysis.get('activeEntry')
    if not active:
        return None, 0, 0
    tt, cid, w, h, payload = active
    img = decode_swf_image(tt, payload)
    if img is None:
        return None, 0, 0

    w, h = img.size
    try:
        with open(dim_path, 'w', encoding='utf-8') as f:
            f.write(f"{w}x{h}")
    except Exception:
        pass

    # Генерируем и thumb, и full (чтобы повторное открытие просмотра было мгновенным)
    if not os.path.isfile(full_path):
        tmp_full = full_path + '.tmp'
        img.save(tmp_full, format='PNG', compress_level=3)
        os.replace(tmp_full, full_path)
    if not os.path.isfile(thumb_path):
        thumb_img = img.copy()
        thumb_img.thumbnail((640, 360), Image.Resampling.LANCZOS)
        tmp_thumb = thumb_path + '.tmp'
        thumb_img.save(tmp_thumb, format='WEBP', quality=86, method=4)
        os.replace(tmp_thumb, thumb_path)

    return (full_path if full else thumb_path), w, h


def inspect_loading_screen(
    pkg_path: str,
    root_dir: Optional[str] = None,
    is_active: bool = False,
    favorites: Optional[Set[str]] = None,
) -> Optional[Dict[str, Any]]:
    global _DISK_CACHE_DIRTY
    _ensure_disk_cache_loaded()
    if not os.path.isfile(pkg_path):
        return None
    try:
        st = os.stat(pkg_path)
        mtime_ns = getattr(st, 'st_mtime_ns', int(st.st_mtime * 1e9))
        fsize = st.st_size
    except OSError:
        return None

    k_cache = _norm_abs(pkg_path)
    base_meta: Optional[Dict[str, Any]] = None
    with _META_CACHE_LOCK:
        cached = _META_CACHE.get(k_cache)
        if cached and cached[0] == mtime_ns and cached[1] == fsize:
            base_meta = dict(cached[2])

    if base_meta is None:
        try:
            pkg = Package(pkg_path)
            entry = pkg.get_entry(LOADING_SCREEN_KEY)
            if entry is None:
                return None
            gfx_data = pkg.read(entry)
            analysis = analyze_gfx_images(gfx_data)
            active = analysis.get('activeEntry')
            w, h = (active[2], active[3]) if active else (0, 0)
            orph_cnt = int(analysis.get('orphanedCount', 0))
            orph_bytes = int(analysis.get('orphanedBytes', 0))
            pb_count = int(analysis.get('plumbobFrameCount', 0))
            base_meta = {
                'width': w,
                'height': h,
                'orphanedCount': orph_cnt,
                'orphanedBytes': orph_bytes,
                'canOptimize': orph_cnt > 0 and orph_bytes >= 128 * 1024,
                'plumbobFrameCount': pb_count,
                'hasCustomPlumbob': pb_count > 0,
            }
            with _META_CACHE_LOCK:
                _META_CACHE[k_cache] = (mtime_ns, fsize, dict(base_meta))
            with _DISK_CACHE_LOCK:
                _DISK_CACHE_DIRTY = True
        except Exception:
            base_meta = {
                'width': 0,
                'height': 0,
                'orphanedCount': 0,
                'orphanedBytes': 0,
                'canOptimize': False,
                'plumbobFrameCount': 0,
                'hasCustomPlumbob': False,
            }

    name = os.path.basename(pkg_path)
    display_name = os.path.splitext(name)[0]
    rel_path = name
    if root_dir and os.path.isdir(root_dir):
        try:
            rel_path = os.path.relpath(pkg_path, root_dir).replace('\\', '/')
        except ValueError:
            rel_path = name

    fav_set = favorites or set()
    is_fav = (name.lower() in fav_set) or (_norm_abs(pkg_path) in fav_set)

    return {
        'path': os.path.normpath(pkg_path),
        'relPath': rel_path,
        'name': name,
        'displayName': display_name,
        'fileSize': fsize,
        'sizeFormatted': _format_size(fsize),
        'mtime': st.st_mtime,
        'width': base_meta['width'],
        'height': base_meta['height'],
        'orphanedCount': base_meta['orphanedCount'],
        'orphanedBytes': base_meta['orphanedBytes'],
        'orphanedSizeFormatted': _format_size(base_meta['orphanedBytes']),
        'canOptimize': base_meta['canOptimize'],
        'plumbobFrameCount': base_meta.get('plumbobFrameCount', 0),
        'hasCustomPlumbob': bool(base_meta.get('hasCustomPlumbob', False)),
        'isActive': is_active,
        'isFavorite': is_fav,
    }


def _collect_package_entries(folder_dir: str) -> List[Tuple[str, int, int]]:
    """Быстрый обход папки через os.scandir с получением (path, mtime_ns, size) без лишних stat-вызовов."""
    results: List[Tuple[str, int, int]] = []
    stack: List[str] = [folder_dir]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    name = entry.name
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if not name.startswith('.'):
                                stack.append(entry.path)
                        elif name.lower().endswith('.package') and entry.is_file(follow_symlinks=False):
                            st = entry.stat(follow_symlinks=False)
                            mtime_ns = getattr(st, 'st_mtime_ns', int(st.st_mtime * 1e9))
                            results.append((entry.path, mtime_ns, st.st_size))
                    except OSError:
                        continue
        except OSError:
            continue
    results.sort(key=lambda x: _norm_abs(x[0]))
    return results


def _apply_favorites_and_sort(
    base_items: List[Dict[str, Any]],
    is_active: bool,
    favorites: Optional[Set[str]],
) -> List[Dict[str, Any]]:
    fav_set = favorites or set()
    out: List[Dict[str, Any]] = []
    for raw in base_items:
        it = dict(raw)
        name = it.get('name') or ''
        p = it.get('path') or ''
        it['isActive'] = is_active
        it['isFavorite'] = (name.lower() in fav_set) or (_norm_abs(p) in fav_set)
        out.append(it)
    out.sort(key=lambda x: (0 if x.get('isFavorite') else 1, (x.get('displayName') or '').lower()))
    return out


def scan_folder_loading_screens(
    folder_dir: Optional[str],
    is_active: bool = False,
    favorites: Optional[Set[str]] = None,
    force: bool = False,
    progress_phase: Optional[str] = None,
    pct_start: int = 0,
    pct_end: int = 100,
) -> List[Dict[str, Any]]:
    if not folder_dir or not os.path.isdir(folder_dir):
        return []
    _ensure_disk_cache_loaded()

    entries = _collect_package_entries(folder_dir)
    sig = tuple((_norm_abs(p), m, s) for p, m, s in entries)
    folder_key = _norm_abs(folder_dir)

    if not force:
        with _FOLDER_SNAPSHOT_LOCK:
            snap = _FOLDER_SNAPSHOT_CACHE.get(folder_key)
            if snap and snap[0] == sig:
                if progress_phase:
                    set_scan_progress(
                        phase=progress_phase,
                        processed=len(entries),
                        total=len(entries),
                        percent=pct_end,
                        currentFile='',
                        foundCount=len(snap[1]),
                    )
                return _apply_favorites_and_sort(snap[1], is_active=is_active, favorites=favorites)

    total = len(entries)
    span = max(1, pct_end - pct_start)
    if progress_phase:
        set_scan_progress(
            phase=progress_phase,
            processed=0,
            total=total,
            percent=pct_start,
            currentFile='',
            foundCount=0,
        )

    found_paths: List[str] = []
    for idx, (fp, mtime_ns, fsize) in enumerate(entries, start=1):
        if is_loading_screen_package(fp, stat_info=(mtime_ns, fsize)):
            found_paths.append(fp)
        if progress_phase and (idx == total or idx % 8 == 0):
            pct = pct_start + int((idx / float(max(1, total))) * span * 0.75)
            set_scan_progress(
                phase=progress_phase,
                processed=idx,
                total=total,
                percent=min(pct_end, pct),
                currentFile=os.path.basename(fp),
                foundCount=len(found_paths),
            )

    items: List[Dict[str, Any]] = []
    n_found = len(found_paths)
    for fi, fp in enumerate(found_paths, start=1):
        if progress_phase:
            pct = pct_start + int(span * (0.75 + 0.25 * (fi / float(max(1, n_found)))))
            set_scan_progress(
                phase='inspecting',
                processed=fi,
                total=n_found,
                percent=min(pct_end, pct),
                currentFile=os.path.basename(fp),
                foundCount=n_found,
            )
        meta = inspect_loading_screen(fp, root_dir=folder_dir, is_active=is_active, favorites=favorites)
        if meta:
            items.append(meta)

    with _FOLDER_SNAPSHOT_LOCK:
        _FOLDER_SNAPSHOT_CACHE[folder_key] = (sig, [dict(it) for it in items])
    _save_disk_cache_if_dirty()

    if progress_phase:
        set_scan_progress(
            phase=progress_phase,
            processed=total,
            total=total,
            percent=pct_end,
            currentFile='',
            foundCount=len(items),
        )

    return _apply_favorites_and_sort(items, is_active=is_active, favorites=favorites)


# ---------------------------------------------------------------------------
# Safe File Swap, Conflict Resolution, Optimization & Trash
# ---------------------------------------------------------------------------

def _file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _move_with_dedup(src_path: str, dst_dir: str) -> str:
    """
    Переносит файл в dst_dir.
    Если файл с таким же именем уже там и по SHA-256 идентичен — удаляет исходный дубль.
    Если содержимое отличается — подбирает свободное имя с суффиксом _1, _2...
    """
    os.makedirs(dst_dir, exist_ok=True)
    src_norm = _norm_abs(src_path)
    base = os.path.basename(src_path)
    stem, ext = os.path.splitext(base)
    candidate = os.path.join(dst_dir, base)

    if _norm_abs(candidate) == src_norm:
        return candidate

    if os.path.isfile(candidate):
        try:
            if _file_sha256(src_path) == _file_sha256(candidate):
                os.remove(src_path)
                invalidate_cache(src_path)
                return os.path.normpath(candidate)
        except Exception:
            pass
        idx = 1
        while True:
            cand2 = os.path.join(dst_dir, f"{stem}_{idx}{ext}")
            if not os.path.isfile(cand2):
                candidate = cand2
                break
            try:
                if _file_sha256(src_path) == _file_sha256(cand2):
                    os.remove(src_path)
                    invalidate_cache(src_path)
                    return os.path.normpath(cand2)
            except Exception:
                pass
            idx += 1

    shutil.move(src_path, candidate)
    invalidate_cache(src_path)
    invalidate_cache(candidate)
    return os.path.normpath(candidate)


def activate_loading_screen(
    source_path: str,
    mods_dir: str,
    lib_dir: str,
    target_subdir: str = '',
) -> Dict[str, Any]:
    ok, err = validate_library_dir(lib_dir, mods_dir)
    if not ok:
        raise ValueError(err)
    if not mods_dir or not os.path.isdir(mods_dir):
        raise ValueError('Папка Mods не найдена.')
    if not source_path or not os.path.isfile(source_path):
        raise FileNotFoundError('Выбранный файл загрузочного экрана не найден.')
    if not is_subpath(source_path, lib_dir):
        raise ValueError('Устанавливаемый файл должен находиться в указанной папке библиотеки загрузочных экранов.')

    active_list = scan_folder_loading_screens(mods_dir, is_active=True)
    dest_folder = os.path.join(mods_dir, target_subdir) if target_subdir else os.path.normpath(mods_dir)
    if active_list:
        first_dir = os.path.dirname(active_list[0]['path'])
        if is_subpath(first_dir, mods_dir):
            dest_folder = first_dir

    moved_to_lib = []
    for act in active_list:
        ap = act['path']
        if os.path.isfile(ap):
            dst = _move_with_dedup(ap, lib_dir)
            moved_to_lib.append(dst)

    os.makedirs(dest_folder, exist_ok=True)
    new_active = _move_with_dedup(source_path, dest_folder)
    return {
        'activatedPath': new_active,
        'movedToLibrary': moved_to_lib,
        'targetFolder': dest_folder,
    }


def deactivate_loading_screen(
    mods_dir: str,
    lib_dir: str,
    active_path: Optional[str] = None,
) -> List[str]:
    ok, err = validate_library_dir(lib_dir, mods_dir)
    if not ok:
        raise ValueError(err)
    if not mods_dir or not os.path.isdir(mods_dir):
        raise ValueError('Папка Mods не найдена.')

    moved = []
    if active_path and os.path.isfile(active_path):
        if not is_subpath(active_path, mods_dir):
            raise ValueError('Файл не находится в папке Mods.')
        moved.append(_move_with_dedup(active_path, lib_dir))
    else:
        for act in scan_folder_loading_screens(mods_dir, is_active=True):
            if os.path.isfile(act['path']):
                moved.append(_move_with_dedup(act['path'], lib_dir))
    return moved


def resolve_conflicts(keep_path: str, mods_dir: str, lib_dir: str) -> List[str]:
    ok, err = validate_library_dir(lib_dir, mods_dir)
    if not ok:
        raise ValueError(err)
    if not keep_path or not os.path.isfile(keep_path) or not is_subpath(keep_path, mods_dir):
        raise ValueError('Оставляемый файл должен находиться внутри папки Mods.')
    keep_norm = _norm_abs(keep_path)
    moved = []
    for act in scan_folder_loading_screens(mods_dir, is_active=True):
        if _norm_abs(act['path']) != keep_norm and os.path.isfile(act['path']):
            moved.append(_move_with_dedup(act['path'], lib_dir))
    return moved


def activate_random_loading_screen(
    mods_dir: str,
    lib_dir: str,
    favorites: Optional[Set[str]] = None,
    fav_only: bool = False,
) -> Optional[Dict[str, Any]]:
    lib_items = scan_folder_loading_screens(lib_dir, is_active=False, favorites=favorites)
    if not lib_items:
        return None
    pool = lib_items
    if fav_only:
        fav_pool = [it for it in lib_items if it.get('isFavorite')]
        if fav_pool:
            pool = fav_pool
    chosen = random.choice(pool)
    res = activate_loading_screen(chosen['path'], mods_dir, lib_dir)
    chosen['activatedPath'] = res['activatedPath']
    return chosen


def write_single_resource_dbpf(out_path: str, key: ResourceKey, raw_bytes: bytes, compress: bool = True) -> None:
    """Атомарно записывает валидный DBPF 2.1 .package с одним ресурсом и проверяет его."""
    out_dir = os.path.dirname(os.path.abspath(out_path))
    os.makedirs(out_dir, exist_ok=True)
    tmp_path = out_path + '.tmp'

    if compress:
        comp_bytes = zlib.compress(raw_bytes, level=6)
        if len(comp_bytes) < len(raw_bytes):
            payload = comp_bytes
            comp_flag = 0x5A42
        else:
            payload = raw_bytes
            comp_flag = 0x0000
    else:
        payload = raw_bytes
        comp_flag = 0x0000

    disk_size = len(payload)
    mem_size = len(raw_bytes)
    sz_flag = disk_size | 0x80000000
    comp_comm = comp_flag | (1 << 16)

    with open(tmp_path, 'wb') as f:
        f.write(b'DBPF')
        f.write(struct.pack('<II', 2, 1))
        f.write(b'\x00' * 24)
        f.write(struct.pack('<I', 1))           # indexCount = 1
        f.write(b'\x00' * 4)
        f.write(struct.pack('<I', 36))          # indexSize = 32 + 4
        f.write(b'\x00' * 12)
        f.write(struct.pack('<I', 3))           # indexVersion = 3
        f.write(struct.pack('<I', 0))           # indexPosition placeholder (offset 64)
        f.write(b'\x00' * 28)
        assert f.tell() == 96

        data_offset = f.tell()
        f.write(payload)
        idx_pos = f.tell()
        f.write(struct.pack('<I', 0))           # indexFlags = 0
        f.write(struct.pack(
            '<IIIIIIII',
            key.type,
            key.group,
            (key.instance >> 32) & 0xFFFFFFFF,
            key.instance & 0xFFFFFFFF,
            data_offset,
            sz_flag,
            mem_size,
            comp_comm,
        ))
        f.seek(64)
        f.write(struct.pack('<I', idx_pos))

    # Проверка целостности
    verify_pkg = Package(tmp_path)
    ve = verify_pkg.get_entry(key)
    if ve is None:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise RuntimeError('Ошибка проверки созданного DBPF-пакета.')

    os.replace(tmp_path, out_path)
    invalidate_cache(out_path)


def optimize_loading_screen(pkg_path: str) -> Dict[str, Any]:
    """Удаляет неиспользуемые дублирующиеся растровые теги из TransitionScreen.gfx."""
    if not pkg_path or not os.path.isfile(pkg_path):
        raise FileNotFoundError('Файл загрузочного экрана не найден.')
    old_size = os.path.getsize(pkg_path)
    pkg = Package(pkg_path)
    entry = pkg.get_entry(LOADING_SCREEN_KEY)
    if entry is None:
        raise ValueError('Ресурс TransitionScreen.gfx не найден в файле.')
    gfx_data = pkg.read(entry)
    analysis = analyze_gfx_images(gfx_data)
    orph_cids = {e[1] for e in analysis.get('orphanedEntries', [])}
    if not orph_cids:
        return {'oldSize': old_size, 'newSize': old_size, 'savedBytes': 0, 'removedImages': 0}

    new_tags = []
    removed = 0
    for tt, payload in analysis['tags']:
        if tt in IMAGE_TAG_TYPES and len(payload) >= 2:
            cid = struct.unpack_from('<H', payload, 0)[0]
            if cid in orph_cids:
                removed += 1
                continue
        new_tags.append((tt, payload))

    new_gfx = rebuild_gfx(analysis['headerPrefix'], new_tags)
    write_single_resource_dbpf(pkg_path, LOADING_SCREEN_KEY, new_gfx, compress=True)
    new_size = os.path.getsize(pkg_path)
    return {
        'oldSize': old_size,
        'newSize': new_size,
        'savedBytes': max(0, old_size - new_size),
        'removedImages': removed,
    }


# ---------------------------------------------------------------------------
# Custom Loading Screen Builder (Creator)
# ---------------------------------------------------------------------------

class _SwfBitWriter:
    def __init__(self):
        self.buf = bytearray()
        self.cur = 0
        self.nbits = 0

    def write_ub(self, val: int, n: int) -> None:
        for i in range(n - 1, -1, -1):
            bit = (val >> i) & 1
            self.cur = (self.cur << 1) | bit
            self.nbits += 1
            if self.nbits == 8:
                self.buf.append(self.cur)
                self.cur = 0
                self.nbits = 0

    def write_sb(self, val: int, n: int) -> None:
        if val < 0:
            val = (1 << n) + val
        self.write_ub(val, n)

    def align(self) -> None:
        if self.nbits > 0:
            self.buf.append(self.cur << (8 - self.nbits))
            self.cur = 0
            self.nbits = 0

    def to_bytes(self) -> bytes:
        self.align()
        return bytes(self.buf)


def _min_sb_bits(vals: Tuple[int, ...]) -> int:
    max_bits = 1
    for v in vals:
        if v == 0:
            continue
        b = (abs(v) if v >= 0 else abs(v) - 1).bit_length() + 1
        if b > max_bits:
            max_bits = b
    return min(31, max_bits)


def _build_shape6_payload(bmp_cid: int, img_w: int, img_h: int) -> bytes:
    """
    Собирает SWF DefineShape (cid=6, RECT 0..5120 x 0..5120) с FillStyle=0x40 (bitmapId=bmp_cid),
    растягивающий изображение строго на весь прямоугольник экрана 5120x5120 твипов.
    """
    bw = _SwfBitWriter()
    # RECT(0, 5120, 0, 5120): nbits=14 (5120 signed needs 14 bits)
    nb_rect = _min_sb_bits((0, 5120))
    bw.write_ub(nb_rect, 5)
    bw.write_sb(0, nb_rect)
    bw.write_sb(5120, nb_rect)
    bw.write_sb(0, nb_rect)
    bw.write_sb(5120, nb_rect)
    bw.align()

    head = bytearray(struct.pack('<H', 6))
    head.extend(bw.to_bytes())
    head.append(1)                  # FillStyleCount = 1
    head.append(0x40)               # Repeating/clipped bitmap fill
    head.extend(struct.pack('<H', bmp_cid))

    # MATRIX с ScaleX / ScaleY в fixed-point 16.16
    sx = int(round((5120.0 / float(max(1, img_w))) * 65536.0))
    sy = int(round((5120.0 / float(max(1, img_h))) * 65536.0))
    sbits = _min_sb_bits((sx, sy))

    mw = _SwfBitWriter()
    mw.write_ub(1, 1)               # HasScale = 1
    mw.write_ub(sbits, 5)
    mw.write_sb(sx, sbits)
    mw.write_sb(sy, sbits)
    mw.write_ub(0, 1)               # HasRotate = 0
    mw.write_ub(0, 5)               # NTranslateBits = 0 (tx=0, ty=0)
    mw.align()
    head.extend(mw.to_bytes())

    # LineStyleCount=0 + NumBits + прямоугольник 5120x5120 (идентично TransitionScreen Shape 6)
    head.extend(bytes.fromhex('00100c1f2a000001e40005003cd800000790002c0000'))
    return bytes(head)


_DEFAULT_PLUMBOB_SHAPE_CIDS = [31, 33, 35, 37, 39, 41, 43, 45, 47, 49, 51, 53, 55, 57, 59]


def _extract_plumbob_sprite_and_shapes(tags: List[Tuple[int, bytes]]) -> Tuple[Optional[int], List[int]]:
    """
    Возвращает (loop_sprite_cid, ordered_shape_cids) для анимации Пламбоба из
    SymbolClass (GenericPlumbobLogoAnimation) -> DefineSprite -> DefineShape.
    """
    sprites: Dict[int, List[Tuple[int, bytes]]] = {}
    shape_cids: Set[int] = set()
    plumbob_cid: Optional[int] = None

    for tt, p in tags:
        if tt == 76 and len(p) >= 2:
            cnt = struct.unpack_from('<H', p, 0)[0]
            sp = 2
            for _ in range(cnt):
                if sp + 2 > len(p):
                    break
                cid = struct.unpack_from('<H', p, sp)[0]
                sp += 2
                nul = p.find(b'\x00', sp)
                if nul < 0:
                    break
                name = p[sp:nul].decode('utf-8', 'replace')
                sp = nul + 1
                if 'plumbob' in name.lower():
                    plumbob_cid = cid
        elif tt == 39 and len(p) >= 4:
            scid = struct.unpack_from('<H', p, 0)[0]
            sprites[scid] = _parse_sprite_subtags(p)
        elif tt in SHAPE_TAG_TYPES and len(p) >= 2:
            shape_cids.add(struct.unpack_from('<H', p, 0)[0])

    if plumbob_cid is None or plumbob_cid not in sprites:
        if 61 in sprites:
            plumbob_cid = 61
        else:
            return (60 if 60 in sprites else None), list(_DEFAULT_PLUMBOB_SHAPE_CIDS)

    def _collect(scid: int, depth: int = 0) -> Tuple[int, List[List[int]]]:
        if scid not in sprites:
            return scid, []
        dl: Dict[int, int] = {}
        frames: List[List[int]] = []
        for stt, sp in sprites[scid]:
            if stt == 1:
                frames.append([dl[d] for d in sorted(dl.keys())])
            elif stt == 26 and len(sp) >= 3:
                flags = sp[0]
                d = struct.unpack_from('<H', sp, 1)[0]
                if (flags & 0x02) and len(sp) >= 5:
                    dl[d] = struct.unpack_from('<H', sp, 3)[0]
            elif stt == 70 and len(sp) >= 4:
                flags1 = sp[0]
                d = struct.unpack_from('<H', sp, 2)[0]
                if (flags1 & 0x02) and len(sp) >= 6:
                    dl[d] = struct.unpack_from('<H', sp, 4)[0]
            elif stt == 28 and len(sp) >= 2:
                d = struct.unpack_from('<H', sp, 0)[0]
                dl.pop(d, None)
        uniq = {c for f in frames for c in f}
        if len(uniq) == 1:
            only_c = next(iter(uniq))
            if only_c in sprites and depth < 3:
                return _collect(only_c, depth + 1)
        return scid, frames

    loop_cid, frames = _collect(plumbob_cid)
    ordered: List[int] = []
    seen: Set[int] = set()
    for f in frames:
        for cid in f:
            if cid in shape_cids and cid not in seen:
                seen.add(cid)
                ordered.append(cid)
                break
    return loop_cid, (ordered if ordered else list(_DEFAULT_PLUMBOB_SHAPE_CIDS))


def _extract_plumbob_shape_cids(tags: List[Tuple[int, bytes]]) -> List[int]:
    """
    Возвращает упорядоченный список CID DefineShape-кадров Пламбоба из
    SymbolClass (GenericPlumbobLogoAnimation) -> DefineSprite -> DefineShape.
    """
    return _extract_plumbob_sprite_and_shapes(tags)[1]


def _build_plumbob_loop_sprite_payload(sprite_cid: int, shape_sequence: List[int]) -> bytes:
    """
    Собирает SWF DefineSprite (tag 39) для циклической покадровой анимации Пламбоба
    с заданной последовательностью shape CID на каждый тик таймлайна.
    """
    if not shape_sequence:
        raise ValueError('shape_sequence must not be empty')
    chunks = [struct.pack('<HH', sprite_cid, len(shape_sequence))]
    chunks.append(pack_swf_tag(26, struct.pack('<BHHB', 0x06, 1, shape_sequence[0], 0)))
    chunks.append(pack_swf_tag(1, b''))
    prev_cid = shape_sequence[0]
    for scid in shape_sequence[1:]:
        if scid != prev_cid:
            chunks.append(pack_swf_tag(26, struct.pack('<BHH', 0x03, 1, scid)))
            prev_cid = scid
        chunks.append(pack_swf_tag(1, b''))
    chunks.append(pack_swf_tag(0, b''))
    return b''.join(chunks)


def _encode_swf_rgba_lossless2(img_rgba: Image.Image, cid: int) -> Tuple[int, bytes]:
    """
    Кодирует RGBA-изображение в SWF DefineBitsLossless2 (tag 36, fmt=5)
    с корректным преумножением RGB на альфа-канал (Premultiplied ARGB).
    """
    rgba_im = img_rgba.convert('RGBA')
    w, h = rgba_im.size
    if np is not None:
        arr = np.array(rgba_im, dtype=np.uint16)
        a = arr[:, :, 3:4]
        rgb_p = ((arr[:, :, :3] * a + 127) // 255).astype(np.uint8)
        argb = np.empty((h, w, 4), dtype=np.uint8)
        argb[:, :, 0] = arr[:, :, 3].astype(np.uint8)
        argb[:, :, 1:4] = rgb_p
        raw = argb.tobytes()
    else:
        src_bytes = rgba_im.tobytes()
        out = bytearray(len(src_bytes))
        for i in range(0, len(src_bytes), 4):
            r, g, b, a_val = src_bytes[i], src_bytes[i + 1], src_bytes[i + 2], src_bytes[i + 3]
            out[i] = a_val
            if a_val == 255:
                out[i + 1], out[i + 2], out[i + 3] = r, g, b
            elif a_val > 0:
                out[i + 1] = (r * a_val + 127) // 255
                out[i + 2] = (g * a_val + 127) // 255
                out[i + 3] = (b * a_val + 127) // 255
        raw = bytes(out)

    compressed = zlib.compress(raw, level=6)
    payload = struct.pack('<HBHH', cid, 5, w, h) + compressed
    return 36, payload


def _build_plumbob_shape_payload(
    shape_cid: int,
    bmp_cid: int,
    img_w: int,
    img_h: int,
    box_scale: float = 1.0,
) -> bytes:
    """
    Собирает SWF DefineShape для кадра Пламбоба, центрированный вокруг (-3800) по Y.
    При box_scale=1.0 даёт ванильный RECT(-1860, 1860, -7560, -40) твипов (3720x7520).
    При box_scale > 1.0 пропорционально расширяет область отображения в игре без обрезки.
    """
    bs = max(0.5, min(2.5, float(box_scale)))
    half_w = int(round(1860.0 * bs))
    half_h = int(round(3760.0 * bs))
    xmin = -half_w
    xmax = half_w
    ymin = -3800 - half_h
    ymax = -3800 + half_h
    rect_w = xmax - xmin
    rect_h = ymax - ymin

    bw = _SwfBitWriter()
    nb_rect = _min_sb_bits((xmin, xmax, ymin, ymax))
    bw.write_ub(nb_rect, 5)
    bw.write_sb(xmin, nb_rect)
    bw.write_sb(xmax, nb_rect)
    bw.write_sb(ymin, nb_rect)
    bw.write_sb(ymax, nb_rect)
    bw.align()

    head = bytearray(struct.pack('<H', shape_cid))
    head.extend(bw.to_bytes())
    head.append(1)                  # FillStyleCount = 1
    head.append(0x40)               # Clipped/repeating bitmap fill
    head.extend(struct.pack('<H', bmp_cid))

    sx = int(round((float(rect_w) / float(max(1, img_w))) * 65536.0))
    sy = int(round((float(rect_h) / float(max(1, img_h))) * 65536.0))
    tx = xmin
    ty = ymin
    sbits = _min_sb_bits((sx, sy))
    tbits = _min_sb_bits((tx, ty))

    mw = _SwfBitWriter()
    mw.write_ub(1, 1)               # HasScale = 1
    mw.write_ub(sbits, 5)
    mw.write_sb(sx, sbits)
    mw.write_sb(sy, sbits)
    mw.write_ub(0, 1)               # HasRotate = 0
    mw.write_ub(tbits, 5)
    mw.write_sb(tx, tbits)
    mw.write_sb(ty, tbits)
    mw.align()
    head.extend(mw.to_bytes())

    # LineStyleCount = 0, NumFillBits = 1, NumLineBits = 0
    head.append(0x00)
    head.append(0x10)

    sw = _SwfBitWriter()
    sw.write_ub(0, 1)               # TypeFlag=0 (StyleChangeRecord)
    sw.write_ub(0b00011, 5)         # StateFillStyle0 | StateMoveTo
    mb = _min_sb_bits((xmin, ymin))
    sw.write_ub(mb, 5)
    sw.write_sb(xmin, mb)
    sw.write_sb(ymin, mb)
    sw.write_ub(1, 1)               # FillStyle0 = 1

    for dx, dy in ((rect_w, 0), (0, rect_h), (-rect_w, 0), (0, -rect_h)):
        nb = max(2, _min_sb_bits((dx, dy)))
        sw.write_ub(1, 1)           # TypeFlag=1 (Edge)
        sw.write_ub(1, 1)           # StraightFlag=1
        sw.write_ub(nb - 2, 4)      # NumBits
        sw.write_ub(1, 1)           # GeneralLineFlag=1
        sw.write_sb(dx, nb)
        sw.write_sb(dy, nb)

    sw.write_ub(0, 1)               # EndShapeRecord TypeFlag=0
    sw.write_ub(0, 5)               # EndOfShape=0
    head.extend(sw.to_bytes())
    return bytes(head)


def _parse_hex_color(hex_color: str, default: Tuple[int, int, int] = (46, 204, 64)) -> Tuple[int, int, int]:
    s = (hex_color or '').strip().lstrip('#')
    if len(s) == 3:
        s = ''.join(ch * 2 for ch in s)
    if len(s) != 6:
        return default
    try:
        return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    except ValueError:
        return default


def _v3_norm(v: Tuple[float, float, float]) -> Tuple[float, float, float]:
    l = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if l < 1e-9:
        return 0.0, 0.0, 1.0
    return v[0] / l, v[1] / l, v[2] / l


def _v3_cross(a: Tuple[float, float, float], b: Tuple[float, float, float]) -> Tuple[float, float, float]:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _render_3d_plumbob_frames(
    hex_color: str = '#2ecc40',
    glow: bool = True,
    n_frames: int = 15,
    size: Tuple[int, int] = (248, 500),
    scale: float = 1.0,
) -> List[Image.Image]:
    """
    Генерирует n_frames RGBA-кадров вращающегося 6-гранного 3D-Пламбоба заданного цвета.
    Использует симметрию 60 градусов для идеально плавной цикличной анимации.
    """
    base_r, base_g, base_b = _parse_hex_color(hex_color)
    sc = max(0.35, min(2.20, float(scale)))
    w, h = size
    sw, sh = w * 2, h * 2  # 2x supersampling for crisp edges
    cx, cy = sw * 0.5, sh * 0.5
    scale_x = sw * 0.82 * sc
    scale_y = sh * 0.42 * sc

    tilt = math.radians(9.0)
    cos_t, sin_t = math.cos(tilt), math.sin(tilt)
    rad = 0.43

    l1 = _v3_norm((-0.46, 0.54, 0.70))
    l2 = _v3_norm((0.58, -0.30, 0.45))
    h1 = _v3_norm((l1[0], l1[1], l1[2] + 1.0))

    def _rot_pt(p: Tuple[float, float, float], cos_a: float, sin_a: float) -> Tuple[float, float, float]:
        rx = p[0] * cos_a - p[2] * sin_a
        rz = p[0] * sin_a + p[2] * cos_a
        ry = p[1]
        # Tilt around X axis so top tilts slightly toward camera
        ty = ry * cos_t - rz * sin_t
        tz = ry * sin_t + rz * cos_t
        return rx, ty, tz

    def _proj(p: Tuple[float, float, float]) -> Tuple[float, float]:
        persp = 3.8 / (3.8 - p[2])
        return cx + p[0] * scale_x * persp, cy - p[1] * scale_y * persp

    frames: List[Image.Image] = []
    n_frames = max(1, n_frames)
    for fi in range(n_frames):
        ang0 = fi * (math.pi / 3.0) / float(n_frames)
        cos_a, sin_a = math.cos(ang0), math.sin(ang0)

        top_v = _rot_pt((0.0, 1.0, 0.0), cos_a, sin_a)
        bot_v = _rot_pt((0.0, -1.0, 0.0), cos_a, sin_a)
        ring = [
            _rot_pt((rad * math.cos(k * math.pi / 3.0), 0.0, rad * math.sin(k * math.pi / 3.0)), cos_a, sin_a)
            for k in range(6)
        ]

        tris: List[Tuple[float, Tuple[Tuple[float, float, float], ...], Tuple[int, int, int]]] = []
        for k in range(6):
            v0 = ring[k]
            v1 = ring[(k + 1) % 6]
            for tri in ((top_v, v1, v0), (bot_v, v0, v1)):
                e1 = (tri[1][0] - tri[0][0], tri[1][1] - tri[0][1], tri[1][2] - tri[0][2])
                e2 = (tri[2][0] - tri[0][0], tri[2][1] - tri[0][1], tri[2][2] - tri[0][2])
                n = _v3_norm(_v3_cross(e1, e2))
                cent = (
                    (tri[0][0] + tri[1][0] + tri[2][0]) / 3.0,
                    (tri[0][1] + tri[1][1] + tri[2][1]) / 3.0,
                    (tri[0][2] + tri[1][2] + tri[2][2]) / 3.0,
                )
                if (n[0] * cent[0] + n[1] * cent[1] + n[2] * cent[2]) < 0.0:
                    n = (-n[0], -n[1], -n[2])
                if n[2] <= -0.04:
                    continue
                d1 = max(0.0, n[0] * l1[0] + n[1] * l1[1] + n[2] * l1[2])
                d2 = max(0.0, n[0] * l2[0] + n[1] * l2[1] + n[2] * l2[2])
                spec_dot = max(0.0, n[0] * h1[0] + n[1] * h1[1] + n[2] * h1[2])
                spec = pow(spec_dot, 18.0) * 0.42
                shade = 0.40 + 0.68 * d1 + 0.28 * d2
                fr = int(max(0, min(255, base_r * shade + 255.0 * spec)))
                fg = int(max(0, min(255, base_g * shade + 255.0 * spec)))
                fb = int(max(0, min(255, base_b * shade + 255.0 * spec)))
                tris.append((cent[2], tri, (fr, fg, fb)))

        tris.sort(key=lambda item: item[0])

        gem = Image.new('RGBA', (sw, sh), (0, 0, 0, 0))
        draw = ImageDraw.Draw(gem)
        edge_rgb = (
            min(255, int(base_r * 0.65 + 95)),
            min(255, int(base_g * 0.65 + 95)),
            min(255, int(base_b * 0.65 + 95)),
            135,
        )
        for _, tri, col in tris:
            pts2 = [_proj(tri[0]), _proj(tri[1]), _proj(tri[2])]
            draw.polygon(pts2, fill=(col[0], col[1], col[2], 255))
            draw.line([pts2[0], pts2[1], pts2[2], pts2[0]], fill=edge_rgb, width=2)

        if glow:
            glow_col = (
                min(255, int(base_r * 0.8 + 55)),
                min(255, int(base_g * 0.8 + 55)),
                min(255, int(base_b * 0.8 + 55)),
            )
            alpha_ch = gem.getchannel('A').point(lambda a: int(a * 0.65))
            halo = Image.new('RGBA', (sw, sh), glow_col + (0,))
            halo.putalpha(alpha_ch)
            halo = halo.filter(ImageFilter.GaussianBlur(radius=22))
            gem = Image.alpha_composite(halo, gem)

        frames.append(gem.resize(size, Image.Resampling.LANCZOS))
    return frames


def _apply_rgba_brightness(im: Image.Image, factor: float) -> Image.Image:
    if abs(factor - 1.0) < 0.01:
        return im
    r, g, b, a = im.split()
    lut = [min(255, max(0, int(round(i * factor)))) for i in range(256)]
    return Image.merge('RGBA', (r.point(lut), g.point(lut), b.point(lut), a))


def _decode_animated_frames_with_durations(
    image_bytes: bytes,
    max_frames: int = 15,
) -> Tuple[List[Image.Image], List[int], bool]:
    """
    Декодирует изображение/GIF/анимированный WebP.
    Возвращает (frames_rgba, frame_durations_ms, is_animated).
    Если исходных кадров больше max_frames, равномерно прореживает по времени,
    суммируя длительности пропущенных кадров для сохранения общего темпа анимации.
    """
    with Image.open(io.BytesIO(image_bytes)) as src:
        total_src = int(getattr(src, 'n_frames', 1) or 1)
        if total_src <= 1:
            return [src.convert('RGBA')], [100], False

        raw_frames: List[Image.Image] = []
        raw_durs: List[int] = []
        for fr in ImageSequence.Iterator(src):
            raw_frames.append(fr.convert('RGBA'))
            d = int(fr.info.get('duration') or 0)
            if d < 20:
                d = 100
            raw_durs.append(max(20, min(5000, d)))

    if len(raw_frames) <= 1:
        return (raw_frames or []), (raw_durs or [100]), False

    cap = max(1, int(max_frames))
    if len(raw_frames) <= cap:
        return raw_frames, raw_durs, True

    total_ms = sum(raw_durs)
    step_ms = total_ms / float(cap)
    cum = []
    acc = 0
    for d in raw_durs:
        acc += d
        cum.append(acc)

    kept_idx: List[int] = []
    ptr = 0
    for i in range(cap):
        target = (i + 0.5) * step_ms
        while ptr + 1 < len(cum) and cum[ptr] < target:
            ptr += 1
        kept_idx.append(ptr)

    out_frames: List[Image.Image] = []
    out_durs: List[int] = []
    bucket_ms = 0
    k_set = set(kept_idx)
    for idx in range(len(raw_frames)):
        bucket_ms += raw_durs[idx]
        if idx in k_set:
            out_frames.append(raw_frames[idx])
            out_durs.append(bucket_ms)
            bucket_ms = 0
    if bucket_ms > 0 and out_durs:
        out_durs[-1] += bucket_ms

    return out_frames, out_durs, (len(out_frames) > 1)


def _detect_solid_bg_color(frames: List[Image.Image]) -> Tuple[bool, Optional[Tuple[int, int, int]]]:
    """
    Определяет, имеет ли изображение/GIF однотонный непрозрачный фон по краям.
    Возвращает (has_solid_bg, (r, g, b)).
    """
    if not frames:
        return False, None

    step = max(1, len(frames) // 5)
    sampled = frames[::step][:5]

    if np is not None:
        all_borders = []
        for fr in sampled:
            arr = np.asarray(fr.convert('RGBA'))
            h, w = arr.shape[:2]
            if h < 2 or w < 2:
                continue
            top = arr[0, :, :]
            bot = arr[-1, :, :]
            left = arr[1:-1, 0, :] if h > 2 else np.empty((0, 4), dtype=np.uint8)
            right = arr[1:-1, -1, :] if h > 2 else np.empty((0, 4), dtype=np.uint8)
            all_borders.append(np.vstack([top, bot, left, right]))
        if not all_borders:
            return False, None
        border = np.vstack(all_borders)
        if len(border) == 0:
            return False, None
        alpha = border[:, 3]
        trans_ratio = float(np.mean(alpha < 30))
        if trans_ratio >= 0.45:
            return False, None
        opaque_rgb = border[alpha >= 30][:, :3].astype(np.int32)
        if len(opaque_rgb) == 0:
            return False, None
        q = opaque_rgb // 16
        packed = (q[:, 0] << 10) | (q[:, 1] << 5) | q[:, 2]
        vals, counts = np.unique(packed, return_counts=True)
        dom_pack = vals[int(np.argmax(counts))]
        dom_q = np.array([(dom_pack >> 10) * 16 + 8, ((dom_pack >> 5) & 31) * 16 + 8, (dom_pack & 31) * 16 + 8], dtype=np.int32)
        near = opaque_rgb[np.max(np.abs(opaque_rgb - dom_q), axis=1) <= 24]
        bg_rgb_arr = np.median(near, axis=0) if len(near) > 0 else dom_q
        bg_rgb = (int(round(bg_rgb_arr[0])), int(round(bg_rgb_arr[1])), int(round(bg_rgb_arr[2])))
        dists = np.sqrt(np.sum((opaque_rgb.astype(np.float32) - np.array(bg_rgb, dtype=np.float32)) ** 2, axis=1))
        match_ratio = float(np.mean(dists <= 42.0))
        if match_ratio >= 0.62:
            return True, bg_rgb
        return False, None

    border_px: List[Tuple[int, int, int, int]] = []
    for fr in sampled:
        rgba = fr.convert('RGBA')
        w, h = rgba.size
        if w < 2 or h < 2:
            continue
        px = rgba.load()
        for x in range(w):
            border_px.append(px[x, 0])
            border_px.append(px[x, h - 1])
        for y in range(1, h - 1):
            border_px.append(px[0, y])
            border_px.append(px[w - 1, y])
    if not border_px:
        return False, None
    trans_cnt = sum(1 for p in border_px if p[3] < 30)
    if trans_cnt / float(len(border_px)) >= 0.45:
        return False, None
    opaque = [p[:3] for p in border_px if p[3] >= 30]
    if not opaque:
        return False, None
    buckets = Counter((r // 16, g // 16, b // 16) for r, g, b in opaque)
    dom_q = buckets.most_common(1)[0][0]
    est = (dom_q[0] * 16 + 8, dom_q[1] * 16 + 8, dom_q[2] * 16 + 8)
    near = [c for c in opaque if max(abs(c[0] - est[0]), abs(c[1] - est[1]), abs(c[2] - est[2])) <= 24]
    if near:
        bg_rgb = (
            sorted(c[0] for c in near)[len(near) // 2],
            sorted(c[1] for c in near)[len(near) // 2],
            sorted(c[2] for c in near)[len(near) // 2],
        )
    else:
        bg_rgb = est
    matched = sum(
        1 for r, g, b in opaque
        if ((r - bg_rgb[0]) ** 2 + (g - bg_rgb[1]) ** 2 + (b - bg_rgb[2]) ** 2) <= (42.0 ** 2)
    )
    if matched / float(len(opaque)) >= 0.62:
        return True, bg_rgb
    return False, None


def _remove_solid_bg_rgba(
    img_rgba: Image.Image,
    bg_rgb: Tuple[int, int, int],
    tolerance: int = 36,
    remove_all: bool = False,
) -> Image.Image:
    """
    Удаляет однотонный фон (по краям через flood-fill или везде при remove_all=True)
    с мягким сглаживанием контура.
    """
    rgba = img_rgba.convert('RGBA')
    w, h = rgba.size
    if w < 2 or h < 2:
        return rgba

    tol_px = float(max(5, min(110, int(tolerance)))) * 1.15
    tol_feather = tol_px * 1.9

    if np is not None:
        arr = np.array(rgba, dtype=np.uint8)
        rgb_f = arr[:, :, :3].astype(np.float32)
        bg_vec = np.array(bg_rgb, dtype=np.float32)
        dist = np.sqrt(np.sum((rgb_f - bg_vec) ** 2, axis=2))
        alpha = arr[:, :, 3]
        candidate = (alpha < 20) | (dist <= tol_px)

        if remove_all:
            bg_mask = candidate
        else:
            border_mask = np.zeros((h, w), dtype=bool)
            border_mask[0, :] = True
            border_mask[-1, :] = True
            border_mask[:, 0] = True
            border_mask[:, -1] = True

            if _scipy_ndimage is not None:
                labeled, _ = _scipy_ndimage.label(candidate)
                border_labels = np.unique(labeled[border_mask & (labeled > 0)])
                if len(border_labels) == 0:
                    return rgba
                bg_mask = np.isin(labeled, border_labels)
            else:
                bg_mask = np.zeros((h, w), dtype=bool)
                q_bfs: deque = deque()
                ys, xs = np.where(candidate & border_mask)
                for y0, x0 in zip(ys.tolist(), xs.tolist()):
                    bg_mask[y0, x0] = True
                    q_bfs.append((y0, x0))
                while q_bfs:
                    cy, cx = q_bfs.popleft()
                    for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                        if 0 <= ny < h and 0 <= nx < w and candidate[ny, nx] and not bg_mask[ny, nx]:
                            bg_mask[ny, nx] = True
                            q_bfs.append((ny, nx))

        arr[bg_mask, 3] = 0

        dilated = bg_mask.copy()
        dilated[1:, :] |= bg_mask[:-1, :]
        dilated[:-1, :] |= bg_mask[1:, :]
        dilated[:, 1:] |= bg_mask[:, :-1]
        dilated[:, :-1] |= bg_mask[:, 1:]
        rim_mask = dilated & (~bg_mask) & (alpha > 0) & (dist < tol_feather)
        if np.any(rim_mask):
            d_rim = dist[rim_mask]
            denom = max(1e-3, tol_feather - tol_px * 0.85)
            factor = np.clip((d_rim - tol_px * 0.85) / denom, 0.0, 1.0)
            arr[rim_mask, 3] = np.round(arr[rim_mask, 3].astype(np.float32) * factor).astype(np.uint8)
            safe_f = np.maximum(factor[:, None], 0.25)
            decontam = (rgb_f[rim_mask] - (1.0 - safe_f) * bg_vec) / safe_f
            arr[rim_mask, :3] = np.clip(np.round(decontam), 0, 255).astype(np.uint8)

        return Image.fromarray(arr, 'RGBA')

    out = rgba.copy()
    px = out.load()
    br, bg_c, bb = bg_rgb
    tol_sq = tol_px * tol_px

    def _is_cand(x: int, y: int) -> bool:
        r, g, b, a = px[x, y]
        if a < 20:
            return True
        return ((r - br) ** 2 + (g - bg_c) ** 2 + (b - bb) ** 2) <= tol_sq

    if remove_all:
        for y in range(h):
            for x in range(w):
                if _is_cand(x, y):
                    r, g, b, _ = px[x, y]
                    px[x, y] = (r, g, b, 0)
        return out

    bg_mask_py = [[False] * w for _ in range(h)]
    q_py: deque = deque()

    for x in range(w):
        for y in (0, h - 1):
            if _is_cand(x, y) and not bg_mask_py[y][x]:
                bg_mask_py[y][x] = True
                q_py.append((x, y))
    for y in range(1, h - 1):
        for x in (0, w - 1):
            if _is_cand(x, y) and not bg_mask_py[y][x]:
                bg_mask_py[y][x] = True
                q_py.append((x, y))

    while q_py:
        cx, cy = q_py.popleft()
        for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
            if 0 <= nx < w and 0 <= ny < h and not bg_mask_py[ny][nx] and _is_cand(nx, ny):
                bg_mask_py[ny][nx] = True
                q_py.append((nx, ny))

    for y in range(h):
        for x in range(w):
            if bg_mask_py[y][x]:
                r, g, b, _ = px[x, y]
                px[x, y] = (r, g, b, 0)
    return out


def process_plumbob_gif_preview(
    image_bytes: bytes,
    remove_bg: bool = False,
    bg_tolerance: int = 36,
    max_frames: int = 15,
    remove_bg_all: bool = False,
) -> Dict[str, Any]:
    """
    Готовит покадровое превью для GIF/WebP-пламбоба:
    определяет анимацию, однотонный фон и при remove_bg=True вырезает фон.
    """
    frames, durations, is_anim = _decode_animated_frames_with_durations(image_bytes, max_frames=max_frames)
    has_solid_bg, bg_rgb = _detect_solid_bg_color(frames)
    if remove_bg and has_solid_bg and bg_rgb is not None:
        frames = [
            _remove_solid_bg_rgba(fr, bg_rgb, tolerance=bg_tolerance, remove_all=remove_bg_all)
            for fr in frames
        ]

    boxes = [fr.getbbox() for fr in frames if fr.getbbox()]
    union_bbox: Optional[Tuple[int, int, int, int]] = None
    if boxes:
        union_bbox = (
            min(b[0] for b in boxes),
            min(b[1] for b in boxes),
            max(b[2] for b in boxes),
            max(b[3] for b in boxes),
        )

    out_frames: List[Dict[str, Any]] = []
    for fr, dur in zip(frames, durations):
        work = fr.crop(union_bbox) if union_bbox else fr
        if work.width > 220 or work.height > 220:
            work = work.copy()
            work.thumbnail((220, 220), Image.Resampling.LANCZOS)
        bio = io.BytesIO()
        work.save(bio, format='WEBP', quality=85, method=0)
        b64 = base64.b64encode(bio.getvalue()).decode('ascii')
        out_frames.append({
            'dataUrl': f'data:image/webp;base64,{b64}',
            'durationMs': int(dur),
        })

    return {
        'isAnimated': bool(is_anim),
        'frameCount': len(out_frames),
        'hasSolidBg': bool(has_solid_bg),
        'detectedBgColor': ('#%02x%02x%02x' % bg_rgb) if bg_rgb else '',
        'frames': out_frames,
    }


def _render_custom_image_plumbob_with_timing(
    image_bytes: bytes,
    anim_mode: str = 'spin',
    scale: float = 1.0,
    glow: bool = False,
    n_frames: int = 15,
    size: Tuple[int, int] = (248, 500),
    remove_bg: bool = False,
    bg_tolerance: int = 36,
    remove_bg_all: bool = False,
) -> Tuple[List[Image.Image], List[int], bool]:
    """
    Генерирует кадры Пламбоба из пользовательской картинки (PNG/WebP/JPG) или анимированного GIF/WebP.
    Возвращает (frames_rgba, frame_durations_ms, is_animated).
    """
    cw, ch = size
    scale = max(0.4, min(2.20, float(scale)))
    n_frames = max(1, n_frames)
    anim_mode = (anim_mode or 'spin').strip().lower()

    def _fit_frame(
        src_rgba: Image.Image,
        bbox: Optional[Tuple[int, int, int, int]],
        extra_sx: float = 1.0,
        extra_sy: float = 1.0,
        rot_deg: float = 0.0,
        offset_y: int = 0,
        mirror: bool = False,
        brightness: float = 1.0,
    ) -> Image.Image:
        work = src_rgba.crop(bbox) if bbox else src_rgba
        if mirror:
            work = ImageOps.mirror(work)
        work = _apply_rgba_brightness(work, brightness)
        ww, wh = max(1, work.width), max(1, work.height)
        fit_scale = min((cw * 0.84 * scale) / float(ww), (ch * 0.84 * scale) / float(wh))
        tw = max(1, int(round(ww * fit_scale * extra_sx)))
        th = max(1, int(round(wh * fit_scale * extra_sy)))
        resized = work.resize((tw, th), Image.Resampling.LANCZOS)
        if abs(rot_deg) > 0.1:
            resized = resized.rotate(rot_deg, resample=Image.Resampling.BICUBIC, expand=True)

        canvas = Image.new('RGBA', (cw, ch), (0, 0, 0, 0))
        px = (cw - resized.width) // 2
        py = (ch - resized.height) // 2 + offset_y
        canvas.paste(resized, (px, py), resized)

        if glow:
            a_ch = canvas.getchannel('A').point(lambda v: int(v * 0.55))
            halo = Image.new('RGBA', (cw, ch), (255, 255, 255, 0))
            halo.putalpha(a_ch)
            halo = halo.filter(ImageFilter.GaussianBlur(radius=9))
            canvas = Image.alpha_composite(halo, canvas)
        return canvas

    raw_frames, raw_durs, is_anim = _decode_animated_frames_with_durations(image_bytes, max_frames=n_frames)
    if is_anim and len(raw_frames) > 1:
        if remove_bg:
            has_solid_bg, bg_rgb = _detect_solid_bg_color(raw_frames)
            if has_solid_bg and bg_rgb is not None:
                raw_frames = [
                    _remove_solid_bg_rgba(fr, bg_rgb, tolerance=bg_tolerance, remove_all=remove_bg_all)
                    for fr in raw_frames
                ]
        boxes = [f.getbbox() for f in raw_frames if f.getbbox()]
        union_bbox: Optional[Tuple[int, int, int, int]] = None
        if boxes:
            union_bbox = (
                min(b[0] for b in boxes),
                min(b[1] for b in boxes),
                max(b[2] for b in boxes),
                max(b[3] for b in boxes),
            )
        out_frames: List[Image.Image] = [_fit_frame(fr, union_bbox) for fr in raw_frames]
        return out_frames, raw_durs, True

    base_rgba = raw_frames[0] if raw_frames else Image.open(io.BytesIO(image_bytes)).convert('RGBA')
    bbox = base_rgba.getbbox()
    if anim_mode == 'static':
        return [_fit_frame(base_rgba, bbox)], [], False

    out_frames = []
    for i in range(n_frames):
        phase = (2.0 * math.pi * i) / float(n_frames)
        if anim_mode == 'pulse':
            p = 1.0 + 0.08 * math.sin(phase)
            dy = int(round(-12.0 * math.sin(phase)))
            out_frames.append(_fit_frame(base_rgba, bbox, extra_sx=p, extra_sy=p, offset_y=dy))
        elif anim_mode == 'rotate':
            deg = -i * (360.0 / float(n_frames))
            out_frames.append(_fit_frame(base_rgba, bbox, rot_deg=deg))
        else:  # 'spin'
            c = math.cos(phase)
            sx = max(0.08, abs(c))
            br = 0.85 if c < 0.0 else (0.92 + 0.08 * abs(c))
            out_frames.append(_fit_frame(base_rgba, bbox, extra_sx=sx, mirror=(c < 0.0), brightness=br))
    return out_frames, [], False


def _render_custom_image_plumbob_frames(
    image_bytes: bytes,
    anim_mode: str = 'spin',
    scale: float = 1.0,
    glow: bool = False,
    n_frames: int = 15,
    size: Tuple[int, int] = (248, 500),
    remove_bg: bool = False,
    bg_tolerance: int = 36,
    remove_bg_all: bool = False,
) -> List[Image.Image]:
    """
    Генерирует кадры Пламбоба из пользовательской картинки (PNG/WebP/JPG) или анимированного GIF/WebP.
    """
    return _render_custom_image_plumbob_with_timing(
        image_bytes,
        anim_mode=anim_mode,
        scale=scale,
        glow=glow,
        n_frames=n_frames,
        size=size,
        remove_bg=remove_bg,
        bg_tolerance=bg_tolerance,
        remove_bg_all=remove_bg_all,
    )[0]


def _extract_tip_text_cids(tags: List[Tuple[int, bytes]]) -> Set[int]:
    """
    Находит CharacterID текстовых полей DefineEditText (tag 37), привязанных к txtTip
    (строка подсказок под Пламбобом в TransitionScreen.gfx).
    """
    tip_cids: Set[int] = set()
    for tt, p in tags:
        if tt == 39 and len(p) >= 4:
            for stt, sp in _parse_sprite_subtags(p):
                if stt in (26, 70) and sp and (sp[0] & 0x02) and b'txtTip\x00' in sp:
                    off = 3 if stt == 26 else 4
                    if off + 2 <= len(sp):
                        tip_cids.add(struct.unpack_from('<H', sp, off)[0])
    if not tip_cids:
        for tt, p in tags:
            if tt == 37 and len(p) >= 6:
                cid = struct.unpack_from('<H', p, 0)[0]
                if b'Loading tip' in p or cid in (62, 80, 82):
                    tip_cids.add(cid)
    return tip_cids


def _recolor_define_edit_text(payload: bytes, hex_color: str) -> bytes:
    """
    Меняет цвет текста в SWF DefineEditText (tag 37) и опционально в встроенном HTML.
    """
    if len(payload) < 6:
        return payload
    r, g, b = _parse_hex_color(hex_color, (255, 255, 255))
    nb = payload[2] >> 3
    rect_bytes = (5 + nb * 4 + 7) // 8
    flags_pos = 2 + rect_bytes
    if flags_pos + 2 > len(payload):
        return payload
    flags1 = payload[flags_pos]
    flags2 = payload[flags_pos + 1]
    pos = flags_pos + 2

    has_color = bool(flags1 & 0x04)
    has_font = bool(flags1 & 0x01)
    has_font_class = bool(flags2 & 0x80)
    has_html = bool(flags2 & 0x02)

    if has_font:
        pos += 2
    if has_font_class:
        nul = payload.find(b'\x00', pos)
        if nul < 0:
            return payload
        pos = nul + 1
    if has_font or has_font_class:
        pos += 2

    out = bytearray(payload)
    if has_color:
        if pos + 4 > len(out):
            return payload
        out[pos] = r
        out[pos + 1] = g
        out[pos + 2] = b
    else:
        out[flags_pos] = flags1 | 0x04
        out[pos:pos] = bytes((r, g, b, 255))

    result = bytes(out)
    if has_html:
        hex_bytes = f'#{r:02x}{g:02x}{b:02x}'.encode('ascii')
        result = re.sub(rb'color="#[0-9a-fA-F]{6}"', b'color="' + hex_bytes + b'"', result)
    return result


class TemplateGfxNotFoundError(RuntimeError):
    """Не найден базовый шаблон TransitionScreen.gfx (ни в папке игры, ни среди экранов)."""


def discover_sims4_game_dirs(extra_game_dir: Optional[str] = None) -> List[str]:
    """
    Собирает список потенциальных корневых папок установки The Sims 4:
    из переданного пути (+родители/дочерняя), реестра Windows, библиотек Steam и всех дисков.
    """
    candidates: List[str] = []
    seen: Set[str] = set()

    def _add(p: Optional[str]) -> None:
        if not p:
            return
        try:
            norm = os.path.normpath(str(p).strip().strip('"'))
        except Exception:
            return
        if not norm or not os.path.isdir(norm):
            return
        key = _norm_abs(norm)
        if key not in seen:
            seen.add(key)
            candidates.append(norm)

    if extra_game_dir:
        base = os.path.normpath(str(extra_game_dir).strip())
        _add(base)
        cur = base
        for _ in range(3):
            parent = os.path.dirname(cur)
            if parent and parent != cur:
                _add(parent)
                cur = parent
            else:
                break
        if os.path.isdir(os.path.join(base, 'The Sims 4')):
            _add(os.path.join(base, 'The Sims 4'))

    if os.name == 'nt':
        try:
            import winreg
            reg_paths = [
                (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Maxis\The Sims 4', 'Install Dir'),
                (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\WOW6432Node\Maxis\The Sims 4', 'Install Dir'),
                (winreg.HKEY_CURRENT_USER, r'SOFTWARE\Maxis\The Sims 4', 'Install Dir'),
                (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\WOW6432Node\Electronic Arts\The Sims 4', 'Install Dir'),
                (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Steam App 1222670', 'InstallLocation'),
                (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\Steam App 1222670', 'InstallLocation'),
            ]
            for hive, sub, val_name in reg_paths:
                try:
                    with winreg.OpenKey(hive, sub) as k:
                        val, _ = winreg.QueryValueEx(k, val_name)
                        if val:
                            _add(str(val))
                except OSError:
                    pass

            steam_roots: List[str] = []
            for hive, sub, val_name in (
                (winreg.HKEY_CURRENT_USER, r'SOFTWARE\Valve\Steam', 'SteamPath'),
                (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\WOW6432Node\Valve\Steam', 'InstallPath'),
                (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Valve\Steam', 'InstallPath'),
            ):
                try:
                    with winreg.OpenKey(hive, sub) as k:
                        val, _ = winreg.QueryValueEx(k, val_name)
                        if val and os.path.isdir(str(val)):
                            steam_roots.append(os.path.normpath(str(val)))
                except OSError:
                    pass
            if os.path.isdir(r'C:\Program Files (x86)\Steam'):
                steam_roots.append(r'C:\Program Files (x86)\Steam')

            for sr in steam_roots:
                _add(os.path.join(sr, 'steamapps', 'common', 'The Sims 4'))
                vdf = os.path.join(sr, 'steamapps', 'libraryfolders.vdf')
                if os.path.isfile(vdf):
                    try:
                        with open(vdf, 'r', encoding='utf-8', errors='ignore') as f:
                            vdf_txt = f.read()
                        for m in re.finditer(r'"path"\s+"([^"]+)"', vdf_txt):
                            lib_p = m.group(1).replace('\\\\', '\\')
                            _add(os.path.join(lib_p, 'steamapps', 'common', 'The Sims 4'))
                    except Exception:
                        pass
        except Exception:
            pass

        rel_subdirs = (
            os.path.join('Program Files', 'EA Games', 'The Sims 4'),
            os.path.join('Program Files (x86)', 'Origin Games', 'The Sims 4'),
            os.path.join('Program Files (x86)', 'Steam', 'steamapps', 'common', 'The Sims 4'),
            os.path.join('Program Files', 'Steam', 'steamapps', 'common', 'The Sims 4'),
            os.path.join('SteamLibrary', 'steamapps', 'common', 'The Sims 4'),
            os.path.join('Steam', 'steamapps', 'common', 'The Sims 4'),
            os.path.join('EA Games', 'The Sims 4'),
            os.path.join('Origin Games', 'The Sims 4'),
            os.path.join('Epic Games', 'The Sims 4'),
            os.path.join('Games', 'The Sims 4'),
            os.path.join('Games', 'Sims 4'),
            'The Sims 4',
            'Sims 4',
        )
        for drv_code in range(ord('C'), ord('Z') + 1):
            drv_root = f"{chr(drv_code)}:\\"
            if not os.path.isdir(drv_root):
                continue
            for rel_sd in rel_subdirs:
                _add(os.path.join(drv_root, rel_sd))

    for cand in VANILLA_GAME_CANDIDATES:
        _add(cand)

    return candidates


def _iter_ui_package_candidates(game_dir: Optional[str] = None) -> List[str]:
    """Возвращает существующие пути к UI.package (Data/Client, Delta/Client или прямо в папке)."""
    out: List[str] = []
    seen: Set[str] = set()
    for base in discover_sims4_game_dirs(extra_game_dir=game_dir):
        for ui_pkg in (
            os.path.join(base, 'Data', 'Client', 'UI.package'),
            os.path.join(base, 'Delta', 'Client', 'UI.package'),
            os.path.join(base, 'UI.package'),
        ):
            if os.path.isfile(ui_pkg):
                key = _norm_abs(ui_pkg)
                if key not in seen:
                    seen.add(key)
                    out.append(ui_pkg)
    return out


def find_template_gfx(
    game_dir: Optional[str] = None,
    mods_dir: Optional[str] = None,
    lib_dir: Optional[str] = None,
) -> Optional[bytes]:
    """Ищет чистый шаблон TransitionScreen.gfx (в приоритете — оригинальный UI.package игры)."""
    for ui_pkg in _iter_ui_package_candidates(game_dir):
        try:
            pkg = Package(ui_pkg)
            e = pkg.get_entry(LOADING_SCREEN_KEY)
            if e is not None:
                data = pkg.read(e)
                if data:
                    return data
        except Exception:
            pass

    # Фоллбэк: любой установленный или библиотечный экран (очистим чужие битмапы при сборке)
    for folder in (mods_dir, lib_dir):
        if folder and os.path.isdir(folder):
            for root, dirs, files in os.walk(folder):
                dirs[:] = [d for d in dirs if not d.startswith('.')]
                for fn in files:
                    if fn.lower().endswith('.package'):
                        fp = os.path.join(root, fn)
                        if is_loading_screen_package(fp):
                            try:
                                pkg = Package(fp)
                                e = pkg.get_entry(LOADING_SCREEN_KEY)
                                if e is not None:
                                    data = pkg.read(e)
                                    if data:
                                        return data
                            except Exception:
                                pass
    return None


def has_template_gfx(
    game_dir: Optional[str] = None,
    mods_dir: Optional[str] = None,
    lib_dir: Optional[str] = None,
) -> bool:
    """Быстрая кэшированная проверка доступности шаблона TransitionScreen.gfx (без лишнего чтения файла)."""
    cache_key = (
        _norm_abs(game_dir) if game_dir else '',
        _norm_abs(mods_dir) if mods_dir else '',
        _norm_abs(lib_dir) if lib_dir else '',
    )
    now = time.monotonic()
    with _TEMPLATE_AVAIL_LOCK:
        cached = _TEMPLATE_AVAIL_CACHE.get(cache_key)
        if cached and (now - cached[0]) < 60.0:
            return cached[1]

    ok = False
    for ui_pkg in _iter_ui_package_candidates(game_dir):
        try:
            if Package(ui_pkg).get_entry(LOADING_SCREEN_KEY) is not None:
                ok = True
                break
        except Exception:
            pass

    if not ok:
        with _FOLDER_SNAPSHOT_LOCK:
            for d in (mods_dir, lib_dir):
                if d and _norm_abs(d) in _FOLDER_SNAPSHOT_CACHE:
                    if _FOLDER_SNAPSHOT_CACHE[_norm_abs(d)][1]:
                        ok = True
                        break
    if not ok:
        ok = find_template_gfx(game_dir=game_dir, mods_dir=mods_dir, lib_dir=lib_dir) is not None

    with _TEMPLATE_AVAIL_LOCK:
        _TEMPLATE_AVAIL_CACHE[cache_key] = (now, ok)
    return ok


def _compose_loading_image(
    src_img: Image.Image,
    target_w: int,
    target_h: int,
    fit_mode: str = 'cover',
    zoom: float = 1.0,
    offset_x: float = 0.0,
    offset_y: float = 0.0,
    darken: float = 0.0,
    bottom_gradient: float = 0.25,
) -> Image.Image:
    img = src_img.convert('RGB')
    sw, sh = img.size
    zoom = max(1.0, min(3.0, float(zoom)))
    offset_x = max(-1.0, min(1.0, float(offset_x)))
    offset_y = max(-1.0, min(1.0, float(offset_y)))

    if fit_mode == 'contain_blur':
        # Размытый фон Cover
        scale_bg = max(target_w / float(sw), target_h / float(sh))
        bw_bg = max(1, int(round(sw * scale_bg)))
        bh_bg = max(1, int(round(sh * scale_bg)))
        bg = img.resize((bw_bg, bh_bg), Image.Resampling.LANCZOS)
        left_bg = (bw_bg - target_w) // 2
        top_bg = (bh_bg - target_h) // 2
        bg = bg.crop((left_bg, top_bg, left_bg + target_w, top_bg + target_h))
        bg = bg.filter(ImageFilter.GaussianBlur(radius=28))
        # Слегка затемняем фон для контраста
        dark_overlay = Image.new('RGB', (target_w, target_h), (10, 14, 24))
        bg = Image.blend(bg, dark_overlay, 0.32)

        scale_fg = min(target_w / float(sw), target_h / float(sh)) * zoom
        fw = max(1, int(round(sw * scale_fg)))
        fh = max(1, int(round(sh * scale_fg)))
        fg = img.resize((fw, fh), Image.Resampling.LANCZOS)
        px = (target_w - fw) // 2 + int(round(offset_x * max(0, target_w - fw) * 0.5))
        py = (target_h - fh) // 2 + int(round(offset_y * max(0, target_h - fh) * 0.5))
        canvas = bg.copy()
        canvas.paste(fg, (px, py))
    else:
        # Cover + Pan + Zoom
        base_scale = max(target_w / float(sw), target_h / float(sh))
        scale = base_scale * zoom
        rw = max(target_w, int(round(sw * scale)))
        rh = max(target_h, int(round(sh * scale)))
        resized = img.resize((rw, rh), Image.Resampling.LANCZOS)
        slack_x = max(0, rw - target_w)
        slack_y = max(0, rh - target_h)
        cx = int(round((slack_x * 0.5) - offset_x * (slack_x * 0.5)))
        cy = int(round((slack_y * 0.5) - offset_y * (slack_y * 0.5)))
        cx = max(0, min(slack_x, cx))
        cy = max(0, min(slack_y, cy))
        canvas = resized.crop((cx, cy, cx + target_w, cy + target_h))

    if darken > 0.005:
        alpha = max(0.0, min(0.75, float(darken)))
        black = Image.new('RGB', (target_w, target_h), (0, 0, 0))
        canvas = Image.blend(canvas, black, alpha)

    if bottom_gradient > 0.005:
        grad_strength = max(0.0, min(0.9, float(bottom_gradient)))
        grad_h = int(round(target_h * 0.36))
        if grad_h > 0:
            if np is not None:
                c_arr = np.array(canvas, dtype=np.float32)
                y_weights = np.linspace(0.0, grad_strength, grad_h, dtype=np.float32)[:, None, None]
                c_arr[target_h - grad_h:, :, :] *= (1.0 - y_weights)
                canvas = Image.fromarray(np.clip(c_arr, 0, 255).astype(np.uint8), 'RGB')
            else:
                grad_img = Image.new('RGBA', (target_w, target_h), (0, 0, 0, 0))
                draw = ImageDraw.Draw(grad_img)
                start_y = target_h - grad_h
                for idx in range(grad_h):
                    a = int(round(255.0 * grad_strength * (idx / float(max(1, grad_h - 1)))))
                    draw.line([(0, start_y + idx), (target_w, start_y + idx)], fill=(0, 0, 0, a))
                canvas = Image.alpha_composite(canvas.convert('RGBA'), grad_img).convert('RGB')

    return canvas


def _encode_swf_bitmap_tag(img: Image.Image, cid: int, quality_mode: str = 'lossless') -> Tuple[int, bytes]:
    w, h = img.size
    if quality_mode == 'jpeg':
        bio = io.BytesIO()
        img.save(bio, format='JPEG', quality=94, subsampling=0, optimize=True)
        jpeg_bytes = bio.getvalue()
        return 21, struct.pack('<H', cid) + jpeg_bytes

    # DefineBitsLossless2 (tag 36, fmt=5, 32-bit ARGB [A=255, R, G, B])
    if np is not None:
        rgb = np.array(img.convert('RGB'), dtype=np.uint8)
        argb = np.empty((h, w, 4), dtype=np.uint8)
        argb[:, :, 0] = 255
        argb[:, :, 1:4] = rgb
        raw = argb.tobytes()
    else:
        rgba = img.convert('RGBA')
        r, g, b, _ = rgba.split()
        a = Image.new('L', (w, h), 255)
        raw = Image.merge('RGBA', (a, r, g, b)).tobytes()

    compressed = zlib.compress(raw, level=6)
    payload = struct.pack('<HBHH', cid, 5, w, h) + compressed
    return 36, payload


def _sanitize_filename(name: str) -> str:
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', '_', (name or '').strip())
    clean = clean.strip('. ')
    if not clean:
        clean = 'Custom_LoadingScreen'
    if not clean.lower().endswith('.package'):
        clean += '.package'
    return clean


def create_loading_screen(
    image_bytes: bytes,
    name: str,
    mods_dir: Optional[str],
    lib_dir: Optional[str],
    game_dir: Optional[str] = None,
    width: int = 1920,
    height: int = 1080,
    fit_mode: str = 'cover',
    zoom: float = 1.0,
    offset_x: float = 0.0,
    offset_y: float = 0.0,
    darken: float = 0.0,
    bottom_gradient: float = 0.25,
    quality_mode: str = 'lossless',
    install_now: bool = False,
    plumbob_mode: str = 'default',
    plumbob_color: str = '#2ecc40',
    plumbob_glow: bool = True,
    plumbob_image_bytes: Optional[bytes] = None,
    plumbob_anim: str = 'spin',
    plumbob_scale: float = 1.0,
    plumbob_speed: float = 1.0,
    plumbob_remove_bg: bool = False,
    plumbob_bg_tolerance: int = 36,
    plumbob_remove_bg_all: bool = False,
    tip_color: str = '#ffffff',
) -> Dict[str, Any]:
    template_gfx = find_template_gfx(game_dir=game_dir, mods_dir=mods_dir, lib_dir=lib_dir)
    if not template_gfx:
        raise TemplateGfxNotFoundError(
            'Не найден базовый шаблон TransitionScreen.gfx (ни в UI.package игры, ни среди установленных экранов). '
            'Укажите папку установленной игры в настройках.'
        )

    if not lib_dir or not os.path.isdir(lib_dir):
        if install_now and mods_dir and os.path.isdir(mods_dir):
            pass
        else:
            raise ValueError('Сначала укажите папку для загрузочных экранов.')

    if lib_dir and os.path.isdir(lib_dir):
        ok, err = validate_library_dir(lib_dir, mods_dir)
        if not ok:
            raise ValueError(err)

    pb_mode = (plumbob_mode or 'default').strip().lower()
    if pb_mode not in ('default', 'color', 'image', 'hidden'):
        pb_mode = 'default'
    if pb_mode == 'image' and not plumbob_image_bytes:
        raise ValueError('Выберите изображение для кастомного Пламбоба.')

    with Image.open(io.BytesIO(image_bytes)) as src_im:
        final_img = _compose_loading_image(
            src_im,
            target_w=width,
            target_h=height,
            fit_mode=fit_mode,
            zoom=zoom,
            offset_x=offset_x,
            offset_y=offset_y,
            darken=darken,
            bottom_gradient=bottom_gradient,
        )

    analysis = analyze_gfx_images(template_gfx)
    new_cid = max(120, int(analysis.get('maxCid', 118)) + 1)
    bmp_tag_type, bmp_payload = _encode_swf_bitmap_tag(final_img, new_cid, quality_mode='lossless')
    shape6_payload = _build_shape6_payload(new_cid, width, height)

    # Опциональная генерация кастомного Пламбоба
    pb_bmp_by_cid: Dict[int, Tuple[int, bytes]] = {}
    pb_shape_map: Dict[int, Tuple[int, int, int]] = {}
    pb_sprite_payload: Optional[bytes] = None
    pb_loop_sprite_cid: Optional[int] = None
    pb_box_scale = max(1.0, min(2.20, float(plumbob_scale or 1.0)))
    pb_inner_scale = min(1.0, max(0.35, float(plumbob_scale or 1.0)))
    pb_res_mult = min(1.6, pb_box_scale)
    pb_canvas_size = (int(round(248.0 * pb_res_mult)), int(round(500.0 * pb_res_mult)))
    old_pb_bmp_cids: Set[int] = set(analysis.get('plumbobFrameCids') or [])
    if pb_mode != 'default':
        pb_loop_sprite_cid, pb_shape_cids = _extract_plumbob_sprite_and_shapes(analysis['tags'])
        n_pb = max(1, len(pb_shape_cids))
        pb_durations_ms: List[int] = []
        pb_is_animated = False
        if pb_mode == 'hidden':
            pb_frames = [Image.new('RGBA', (4, 4), (0, 0, 0, 0))]
        elif pb_mode == 'color':
            pb_frames = _render_3d_plumbob_frames(
                plumbob_color,
                glow=plumbob_glow,
                n_frames=n_pb,
                size=pb_canvas_size,
                scale=pb_inner_scale,
            )
        else:
            pb_frames, pb_durations_ms, pb_is_animated = _render_custom_image_plumbob_with_timing(
                plumbob_image_bytes,  # type: ignore[arg-type]
                anim_mode=plumbob_anim,
                scale=pb_inner_scale,
                glow=plumbob_glow,
                n_frames=n_pb,
                size=pb_canvas_size,
                remove_bg=plumbob_remove_bg,
                bg_tolerance=plumbob_bg_tolerance,
                remove_bg_all=plumbob_remove_bg_all,
            )

        encoded_infos: List[Tuple[int, int, int]] = []
        next_cid = new_cid + 1
        for fr in pb_frames:
            pt, pp = _encode_swf_rgba_lossless2(fr, next_cid)
            pb_bmp_by_cid[next_cid] = (pt, pp)
            encoded_infos.append((next_cid, fr.width, fr.height))
            next_cid += 1

        for idx, scid in enumerate(pb_shape_cids):
            pb_shape_map[scid] = encoded_infos[idx % len(encoded_infos)]

        if pb_is_animated and pb_loop_sprite_cid is not None and pb_durations_ms:
            hp = analysis.get('headerPrefix') or b''
            swf_fps = 30.0
            if len(hp) >= 4:
                fps_raw = struct.unpack_from('<H', hp, len(hp) - 4)[0] / 256.0
                if 5.0 <= fps_raw <= 120.0:
                    swf_fps = fps_raw
            spd = max(0.25, min(3.0, float(plumbob_speed or 1.0)))
            ticks_list = [max(1, int(round((d / spd) / (1000.0 / swf_fps)))) for d in pb_durations_ms]
            total_ticks = sum(ticks_list)
            if total_ticks > 300:
                ticks_list = [max(1, int(round(t * 300.0 / total_ticks))) for t in ticks_list]
            shape_sequence: List[int] = []
            for k_idx, tk in enumerate(ticks_list):
                if k_idx < len(pb_shape_cids):
                    shape_sequence.extend([pb_shape_cids[k_idx]] * tk)
            if shape_sequence:
                pb_sprite_payload = _build_plumbob_loop_sprite_payload(pb_loop_sprite_cid, shape_sequence)

    # Перекрашиваем текст подсказок (txtTip DefineEditText) при необходимости
    tip_cids: Set[int] = set()
    clean_tip_hex = (tip_color or '').strip()
    if clean_tip_hex:
        tip_cids = _extract_tip_text_cids(analysis['tags'])

    # Убираем только крупные/осиротевшие фоновые картинки шаблона (и старые битмапы Пламбоба при замене)
    old_active = analysis.get('activeEntry')
    old_active_cid = old_active[1] if old_active else None
    orph_cids = {e[1] for e in analysis.get('orphanedEntries', [])}

    new_tags: List[Tuple[int, bytes]] = []
    inserted = False
    emitted_pb_cids: Set[int] = set()
    for tt, payload in analysis['tags']:
        if tt in IMAGE_TAG_TYPES and len(payload) >= 2:
            cid = struct.unpack_from('<H', payload, 0)[0]
            if cid == old_active_cid or cid in orph_cids or (pb_mode != 'default' and cid in old_pb_bmp_cids):
                continue
        if tt == 37 and tip_cids and len(payload) >= 6:
            ecid = struct.unpack_from('<H', payload, 0)[0]
            if ecid in tip_cids:
                new_tags.append((37, _recolor_define_edit_text(payload, clean_tip_hex)))
                continue
        if pb_sprite_payload is not None and tt == 39 and len(payload) >= 4:
            sc_id = struct.unpack_from('<H', payload, 0)[0]
            if sc_id == pb_loop_sprite_cid:
                new_tags.append((39, pb_sprite_payload))
                continue
        if tt in SHAPE_TAG_TYPES and len(payload) >= 2:
            scid = struct.unpack_from('<H', payload, 0)[0]
            if scid == 6:
                new_tags.append((bmp_tag_type, bmp_payload))
                new_tags.append((2, shape6_payload))
                inserted = True
                continue
            if pb_mode != 'default' and scid in pb_shape_map:
                bmp_c, fw, fh = pb_shape_map[scid]
                if bmp_c not in emitted_pb_cids and bmp_c in pb_bmp_by_cid:
                    new_tags.append(pb_bmp_by_cid[bmp_c])
                    emitted_pb_cids.add(bmp_c)
                new_tags.append((2, _build_plumbob_shape_payload(scid, bmp_c, fw, fh, box_scale=pb_box_scale)))
                continue
        if tt == 0 and not inserted:
            new_tags.append((bmp_tag_type, bmp_payload))
            new_tags.append((2, shape6_payload))
            inserted = True
        new_tags.append((tt, payload))

    new_gfx = rebuild_gfx(analysis['headerPrefix'], new_tags)

    filename = _sanitize_filename(name)
    save_dir = lib_dir if (lib_dir and os.path.isdir(lib_dir)) else os.path.normpath(mods_dir)
    os.makedirs(save_dir, exist_ok=True)
    out_path = os.path.join(save_dir, filename)
    if os.path.isfile(out_path):
        stem, ext = os.path.splitext(filename)
        idx = 1
        while os.path.isfile(os.path.join(save_dir, f"{stem}_{idx}{ext}")):
            idx += 1
        out_path = os.path.join(save_dir, f"{stem}_{idx}{ext}")

    write_single_resource_dbpf(out_path, LOADING_SCREEN_KEY, new_gfx, compress=True)

    activated_path = None
    if install_now and mods_dir and os.path.isdir(mods_dir) and lib_dir and os.path.isdir(lib_dir):
        res = activate_loading_screen(out_path, mods_dir, lib_dir)
        activated_path = res['activatedPath']

    return {
        'path': activated_path or out_path,
        'name': os.path.basename(activated_path or out_path),
        'installed': bool(activated_path),
        'fileSize': os.path.getsize(activated_path or out_path),
        'sizeFormatted': _format_size(os.path.getsize(activated_path or out_path)),
        'plumbobMode': pb_mode,
    }


def rename_loading_screen(pkg_path: str, new_name: str) -> str:
    if not pkg_path or not os.path.isfile(pkg_path):
        raise FileNotFoundError('Файл не найден.')
    clean = _sanitize_filename(new_name)
    target = os.path.join(os.path.dirname(pkg_path), clean)
    if _norm_abs(target) == _norm_abs(pkg_path):
        return pkg_path
    if os.path.isfile(target):
        raise FileExistsError('Файл с таким именем уже существует.')
    os.replace(pkg_path, target)
    invalidate_cache(pkg_path)
    invalidate_cache(target)
    return os.path.normpath(target)


def delete_loading_screen_to_trash(pkg_path: str) -> bool:
    """Перемещает .package в Корзину Windows (или удаляет с диска при недоступности)."""
    if not pkg_path or not os.path.isfile(pkg_path):
        return False
    abs_path = os.path.abspath(pkg_path)
    invalidate_cache(abs_path)

    if os.name == 'nt':
        try:
            from ctypes import wintypes

            class SHFILEOPSTRUCTW(ctypes.Structure):
                _fields_ = [
                    ('hwnd', wintypes.HWND),
                    ('wFunc', wintypes.UINT),
                    ('pFrom', wintypes.LPCWSTR),
                    ('pTo', wintypes.LPCWSTR),
                    ('fFlags', ctypes.c_uint16),
                    ('fAnyOperationsAborted', wintypes.BOOL),
                    ('hNameMappings', wintypes.LPVOID),
                    ('lpszProgressTitle', wintypes.LPCWSTR),
                ]

            FO_DELETE = 3
            FOF_SILENT = 0x0004
            FOF_NOCONFIRMATION = 0x0010
            FOF_ALLOWUNDO = 0x0040
            FOF_NOERRORUI = 0x0400

            op = SHFILEOPSTRUCTW()
            op.hwnd = None
            op.wFunc = FO_DELETE
            op.pFrom = abs_path + '\0\0'
            op.pTo = None
            op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
            op.fAnyOperationsAborted = False
            op.hNameMappings = None
            op.lpszProgressTitle = None
            res = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
            if res == 0 and not os.path.exists(abs_path):
                return True
        except Exception:
            pass

    if os.path.isfile(abs_path):
        os.remove(abs_path)
    return not os.path.exists(abs_path)

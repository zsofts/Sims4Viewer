"""
ts4.main_menu — Менеджер и автономный конструктор главного экрана The Sims 4.

Функции:
- Поиск замен главного экрана (GameEntryLauncher.gfx T=0x62ECC59A I=0x6D20AB71641B1539
  и фоновых DST/DDS ресурсов T=0x00B2D882 I=0xB9BF2DB2BE0BB5F3 / #HEX-фонов)
  в папке Mods и отдельной папке библиотеки.
- Безопасный обмен (Swap) между Mods и библиотекой, разрешение конфликтов (>=2 в Mods).
- Случайная ротация (вручную и после выхода из The Sims 4) с поддержкой Избранного.
- Автономная сборка пользовательского главного экрана из ванильного UI.package игры:
  поддержка 16:9 (1080p/2K/4K) и 21:9 (2560x1080/3440x1440), кодирование в EA DST5,
  и патчинг элементов интерфейса внутри GameEntryLauncher.gfx (реклама/новости, поп-апы,
  акции, портрет семьи, вкладки, профиль, версия, фон вкладки Магазин).
"""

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
from typing import Any, Dict, List, Optional, Set, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from ts4.dbpf import Package, ResourceKey
from ts4.images import decode_dds
from ts4.loading_screens import (
    _format_size,
    _iter_ui_package_candidates,
    _move_with_dedup,
    _norm_abs,
    _parse_sprite_subtags,
    _sanitize_filename,
    is_subpath,
    pack_swf_tag,
    parse_gfx_tags,
    rebuild_gfx,
)
from ts4.paths import CACHE_THUMB_DIR
from ts4.recycle import move_to_recycle_bin

GFX_TYPE = 0x62ECC59A
DDS_TYPE = 0x00B2D882
META_TYPE = 0x5A534D4D  # 'ZSMM' — метаданные конструктора ZS Sims 4 Viewer

MAIN_MENU_GFX_KEY = ResourceKey(GFX_TYPE, 0x00000000, 0x6D20AB71641B1539)
MAIN_MENU_BG_KEY = ResourceKey(DDS_TYPE, 0x00000000, 0xB9BF2DB2BE0BB5F3)
MAIN_MENU_META_KEY = ResourceKey(META_TYPE, 0x00000000, 0x00000001)

# Дополнительный ванильный фон вкладки Магазин
STORE_DEFAULT_BG_KEY = ResourceKey(DDS_TYPE, 0x00000000, 0x855F9F4C12D139DE)

RESOLUTION_PRESETS: Dict[str, Tuple[int, int, str]] = {
    '1920x1080': (1920, 1080, '16:9'),
    '2560x1440': (2560, 1440, '16:9'),
    '3840x2160': (3840, 2160, '16:9'),
    '2560x1080': (2560, 1080, '21:9'),
    '3440x1440': (3440, 1440, '21:9'),
}

BUTTON_STYLES: Tuple[str, ...] = ('default', 'rounded', 'pill', 'sharp', 'outline', 'minimal')

DEFAULT_LAYOUT_OPTIONS: Dict[str, Any] = {
    'hide_news_ads': True,
    'hide_popups': True,
    'hide_promo_badges': True,
    'hide_hero': False,
    'hide_top_tabs': False,
    'hide_profile': False,
    'hide_version': False,
    'hide_logo': False,
    'apply_to_store': False,
    'hide_button_effects': False,
    # Позиции и размеры 6 блоков HUD
    'nav_offset_x': 0.0,
    'nav_offset_y': 0.0,
    'nav_scale': 1.0,
    'logo_offset_x': 0.0,
    'logo_offset_y': 0.0,
    'logo_scale': 1.0,
    'hero_offset_x': 0.0,
    'hero_offset_y': 0.0,
    'hero_scale': 1.0,
    'tabs_offset_x': 0.0,
    'tabs_offset_y': 0.0,
    'tabs_scale': 1.0,
    'profile_offset_x': 0.0,
    'profile_offset_y': 0.0,
    'profile_scale': 1.0,
    'version_offset_x': 0.0,
    'version_offset_y': 0.0,
    'version_scale': 1.0,
    # Текст и дизайн кнопок
    'text_scale': 1.0,
    'menu_text_color': '',
    'play_text_color': '',
    'tabs_text_color': '',
    'profile_text_color': '',
    'version_text_color': '',
    'logo_color': '',
    'button_style': 'default',
    'play_btn_color': '',
    'menu_btn_color': '',
    'btn_border_color': '',
    'btn_border_width': 1.0,
    'btn_opacity': 0.78,
}

_LAYOUT_FLOAT_BOUNDS: Dict[str, Tuple[float, float]] = {
    'nav_offset_x': (-0.15, 0.78),
    'nav_offset_y': (-0.25, 0.55),
    'nav_scale': (0.60, 1.40),
    'logo_offset_x': (-0.10, 0.88),
    'logo_offset_y': (-0.05, 0.90),
    'logo_scale': (0.50, 1.60),
    'hero_offset_x': (-0.55, 0.55),
    'hero_offset_y': (-0.35, 0.45),
    'hero_scale': (0.50, 1.50),
    'tabs_offset_x': (-0.30, 0.65),
    'tabs_offset_y': (-0.05, 0.88),
    'tabs_scale': (0.65, 1.35),
    'profile_offset_x': (-0.82, 0.18),
    'profile_offset_y': (-0.05, 0.88),
    'profile_scale': (0.65, 1.40),
    'version_offset_x': (-0.10, 0.88),
    'version_offset_y': (-0.94, 0.08),
    'version_scale': (0.65, 1.40),
    'text_scale': (0.75, 1.35),
    'btn_border_width': (0.0, 4.0),
    'btn_opacity': (0.0, 1.0),
}

_COLOR_OPT_KEYS: Tuple[str, ...] = (
    'menu_text_color',
    'play_text_color',
    'tabs_text_color',
    'profile_text_color',
    'version_text_color',
    'logo_color',
    'play_btn_color',
    'menu_btn_color',
    'btn_border_color',
)

_HEX_COLOR_RE = re.compile(r'^#[0-9a-fA-F]{6}$')

PREVIEW_CACHE_DIR = os.path.join(CACHE_THUMB_DIR, 'main_menu')
SCAN_CACHE_PATH = os.path.join(PREVIEW_CACHE_DIR, 'mm_scan_cache.json')

_INDEX_CACHE_LOCK = threading.Lock()
_INDEX_CACHE: Dict[str, Tuple[int, int, str]] = {}
_META_CACHE_LOCK = threading.Lock()
_META_CACHE: Dict[str, Tuple[int, int, Dict[str, Any]]] = {}

_DISK_CACHE_LOCK = threading.Lock()
_DISK_CACHE_LOADED = False
_DISK_CACHE_DIRTY = False

_FOLDER_SNAPSHOT_LOCK = threading.Lock()
_FOLDER_SNAPSHOT_CACHE: Dict[str, Tuple[Tuple[Tuple[str, int, int], ...], List[Dict[str, Any]]]] = {}

_TEMPLATE_AVAIL_LOCK = threading.Lock()
_TEMPLATE_AVAIL_CACHE: Dict[str, Tuple[float, bool]] = {}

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

_HASH_TAG_RE = re.compile(r'#([0-9a-fA-F]{16})')


class MainMenuTemplateNotFoundError(FileNotFoundError):
    """Выбрасывается, когда не найден ванильный GameEntryLauncher.gfx в UI.package игры."""


def validate_library_dir(lib_dir: str, mods_dir: Optional[str]) -> Tuple[bool, str]:
    """Проверяет, что папка библиотеки главных экранов существует и не пересекается с Mods."""
    if not lib_dir or not isinstance(lib_dir, str):
        return False, 'Не указан путь к папке главных экранов.'
    lib_dir = lib_dir.strip()
    if not os.path.isdir(lib_dir):
        return False, 'Указанная папка не существует.'

    if mods_dir and os.path.isdir(mods_dir):
        n_lib = _norm_abs(lib_dir)
        n_mods = _norm_abs(mods_dir)
        if n_lib == n_mods:
            return False, 'Папка главных экранов не может совпадать с папкой Mods.'
        try:
            common = os.path.commonpath([n_lib, n_mods])
            if common == n_mods:
                return False, 'Папка главных экранов не может находиться внутри папки Mods.'
            if common == n_lib:
                return False, 'Папка главных экранов не может быть родительской папкой для Mods.'
        except ValueError:
            pass
    return True, ''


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
                                _INDEX_CACHE[str(k)] = (int(v[0]), int(v[1]), str(v[2]))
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
                idx_copy = {k: [v[0], v[1], v[2]] for k, v in _INDEX_CACHE.items()}
            with _META_CACHE_LOCK:
                meta_copy = {k: [v[0], v[1], v[2]] for k, v in _META_CACHE.items()}
            tmp = SCAN_CACHE_PATH + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump({'v': 1, 'index': idx_copy, 'meta': meta_copy}, f, ensure_ascii=False)
            os.replace(tmp, SCAN_CACHE_PATH)
            _DISK_CACHE_DIRTY = False
        except Exception:
            pass


def invalidate_cache(pkg_path: Optional[str] = None) -> None:
    global _DISK_CACHE_DIRTY
    _ensure_disk_cache_loaded()
    with _FOLDER_SNAPSHOT_LOCK:
        _FOLDER_SNAPSHOT_CACHE.clear()
    if pkg_path:
        key = _norm_abs(pkg_path)
        with _INDEX_CACHE_LOCK:
            _INDEX_CACHE.pop(key, None)
        with _META_CACHE_LOCK:
            _META_CACHE.pop(key, None)
    else:
        with _INDEX_CACHE_LOCK:
            _INDEX_CACHE.clear()
        with _META_CACHE_LOCK:
            _META_CACHE.clear()
    _DISK_CACHE_DIRTY = True
    _save_disk_cache_if_dirty()


def _extract_filename_hex_instance(pkg_path: str) -> Optional[int]:
    bn = os.path.basename(pkg_path or '')
    m = _HASH_TAG_RE.search(bn)
    if not m:
        return None
    try:
        return int(m.group(1), 16)
    except ValueError:
        return None


def _classify_package_from_dbpf(pkg_path: str) -> str:
    """Возвращает '', 'standalone', 'base_gfx', или 'bg_dds'."""
    pkg = Package(pkg_path)
    has_gfx = pkg.get_entry(MAIN_MENU_GFX_KEY) is not None
    has_vanilla_bg = pkg.get_entry(MAIN_MENU_BG_KEY) is not None
    if has_gfx and has_vanilla_bg:
        return 'standalone'
    if has_gfx:
        return 'base_gfx'
    if has_vanilla_bg:
        return 'bg_dds'

    fn_inst = _extract_filename_hex_instance(pkg_path)
    if fn_inst is not None:
        if pkg.get_entry(ResourceKey(DDS_TYPE, 0x00000000, fn_inst)) is not None:
            return 'bg_dds'
    return ''


def detect_main_menu_package(
    pkg_path: str,
    stat_info: Optional[Tuple[int, int]] = None,
) -> str:
    """Определяет, относится ли .package к главному экрану. Возвращает kind или ''."""
    global _DISK_CACHE_DIRTY
    if not pkg_path or not pkg_path.lower().endswith('.package'):
        return ''
    _ensure_disk_cache_loaded()
    key = _norm_abs(pkg_path)
    try:
        if stat_info is None:
            st = os.stat(pkg_path)
            mtime_ns = int(getattr(st, 'st_mtime_ns', int(st.st_mtime * 1e9)))
            fsize = int(st.st_size)
        else:
            mtime_ns, fsize = stat_info
    except OSError:
        return ''

    with _INDEX_CACHE_LOCK:
        cached = _INDEX_CACHE.get(key)
        if cached and cached[0] == mtime_ns and cached[1] == fsize:
            return cached[2]

    kind = ''
    try:
        kind = _classify_package_from_dbpf(pkg_path)
    except Exception:
        kind = ''

    with _INDEX_CACHE_LOCK:
        _INDEX_CACHE[key] = (mtime_ns, fsize, kind)
    _DISK_CACHE_DIRTY = True
    return kind


# ---------------------------------------------------------------------------
# EA DST5 Encoder (Chunked BC3/DXT5 + EA Scrambling)
# ---------------------------------------------------------------------------

def _encode_dxt5_rgba_chunk(blocks: np.ndarray) -> Tuple[bytes, bytes, bytes, bytes]:
    """Кодирует чанк из N блоков (N, 16, 4) uint8 в раздельные потоки DST5 (p0, p1, p2, p3)."""
    n_blocks = blocks.shape[0]

    # 1. Alpha blocks: fast-path для полностью непрозрачных блоков (экономит время на 1080p/4K)
    alphas = blocks[:, :, 3]
    alpha_min = np.min(alphas, axis=1)
    alpha_max = np.max(alphas, axis=1)

    b0 = np.empty((n_blocks, 2), dtype=np.uint8)
    b1 = np.zeros((n_blocks, 6), dtype=np.uint8)

    all_opaque = bool(np.all(alpha_min == 255))
    if all_opaque:
        b0[:, 0] = 255
        b0[:, 1] = 255
    else:
        max_f = alpha_max.astype(np.float32)
        min_f = alpha_min.astype(np.float32)
        b0[:, 0] = alpha_max
        b0[:, 1] = alpha_min

        rng = max_f - min_f
        non_const = rng > 0.0
        if np.any(non_const):
            af = alphas[non_const].astype(np.float32)
            mf = min_f[non_const][:, None]
            rf = rng[non_const][:, None]
            step_k = np.clip(np.round((af - mf) * 7.0 / rf), 0, 7).astype(np.uint64)
            lookup = np.array([1, 7, 6, 5, 4, 3, 2, 0], dtype=np.uint64)
            idx_a = lookup[step_k]
            packed_a = np.zeros(idx_a.shape[0], dtype=np.uint64)
            for k in range(16):
                packed_a |= (idx_a[:, k] << (3 * k))
            b1_nc = np.empty((idx_a.shape[0], 6), dtype=np.uint8)
            for byte_i in range(6):
                b1_nc[:, byte_i] = ((packed_a >> (8 * byte_i)) & 0xFF).astype(np.uint8)
            b1[non_const] = b1_nc

    # 2. RGB color blocks (endpoints + 4-color interpolation)
    rgb = blocks[:, :, :3].astype(np.float32)
    diffs = rgb[:, :, None, :] - rgb[:, None, :, :]
    dists_flat = np.sum(diffs * diffs, axis=-1).reshape(n_blocks, 256)
    max_pair = np.argmax(dists_flat, axis=1)
    idx_i = max_pair // 16
    idx_j = max_pair % 16

    row_arange = np.arange(n_blocks)
    col_a = rgb[row_arange, idx_i]
    col_b = rgb[row_arange, idx_j]

    c0 = (
        ((col_a[:, 0].astype(np.uint16) >> 3) << 11)
        | ((col_a[:, 1].astype(np.uint16) >> 2) << 5)
        | (col_a[:, 2].astype(np.uint16) >> 3)
    )
    c1 = (
        ((col_b[:, 0].astype(np.uint16) >> 3) << 11)
        | ((col_b[:, 1].astype(np.uint16) >> 2) << 5)
        | (col_b[:, 2].astype(np.uint16) >> 3)
    )

    swap = c0 < c1
    if np.any(swap):
        c0_s = c0.copy()
        c0[swap] = c1[swap]
        c1[swap] = c0_s[swap]

    eq = c0 == c1
    if np.any(eq):
        # Гарантируем c0 >= c1; при равенстве палитра все равно дает один цвет
        pass

    r0 = ((c0 >> 11) << 3).astype(np.float32)
    g0 = (((c0 >> 5) & 0x3F) << 2).astype(np.float32)
    b0c = ((c0 & 0x1F) << 3).astype(np.float32)

    r1 = ((c1 >> 11) << 3).astype(np.float32)
    g1 = (((c1 >> 5) & 0x3F) << 2).astype(np.float32)
    b1c = ((c1 & 0x1F) << 3).astype(np.float32)

    p0 = np.stack([r0, g0, b0c], axis=1)
    p1 = np.stack([r1, g1, b1c], axis=1)
    p2 = (2.0 * p0 + p1) / 3.0
    p3 = (p0 + 2.0 * p1) / 3.0

    palette = np.stack([p0, p1, p2, p3], axis=1)
    diffs_pal = rgb[:, :, None, :] - palette[:, None, :, :]
    dists_pal = np.sum(diffs_pal * diffs_pal, axis=-1)
    color_idx = np.argmin(dists_pal, axis=2).astype(np.uint32)

    packed_c = np.zeros(n_blocks, dtype=np.uint32)
    for k in range(16):
        packed_c |= (color_idx[:, k] << (2 * k))

    b2 = np.empty((n_blocks, 4), dtype=np.uint8)
    b2[:, 0] = (c0 & 0xFF).astype(np.uint8)
    b2[:, 1] = ((c0 >> 8) & 0xFF).astype(np.uint8)
    b2[:, 2] = (c1 & 0xFF).astype(np.uint8)
    b2[:, 3] = ((c1 >> 8) & 0xFF).astype(np.uint8)

    b3 = np.empty((n_blocks, 4), dtype=np.uint8)
    b3[:, 0] = (packed_c & 0xFF).astype(np.uint8)
    b3[:, 1] = ((packed_c >> 8) & 0xFF).astype(np.uint8)
    b3[:, 2] = ((packed_c >> 16) & 0xFF).astype(np.uint8)
    b3[:, 3] = ((packed_c >> 24) & 0xFF).astype(np.uint8)

    return b0.tobytes(), b1.tobytes(), b2.tobytes(), b3.tobytes()


def encode_dst5(image: Image.Image) -> bytes:
    """Кодирует PIL Image в EA DDS DST5 (128-байтовый DDS заголовок + разделённые блоки BC3)."""
    if not isinstance(image, Image.Image):
        raise TypeError('Expected PIL Image')
    rgba = image.convert('RGBA')
    w, h = rgba.size
    pad_w = (w + 3) & ~3
    pad_h = (h + 3) & ~3
    if pad_w != w or pad_h != h:
        rgba = rgba.resize((pad_w, pad_h), Image.Resampling.LANCZOS)
        w, h = pad_w, pad_h

    arr = np.array(rgba, dtype=np.uint8)
    bx = w // 4
    by = h // 4
    n_blocks = bx * by
    blocks = arr.reshape(by, 4, bx, 4, 4).transpose(0, 2, 1, 3, 4).reshape(n_blocks, 16, 4)

    chunk_size = 65536
    p0_chunks: List[bytes] = []
    p1_chunks: List[bytes] = []
    p2_chunks: List[bytes] = []
    p3_chunks: List[bytes] = []

    for start in range(0, n_blocks, chunk_size):
        b0, b1, b2, b3 = _encode_dxt5_rgba_chunk(blocks[start:start + chunk_size])
        p0_chunks.append(b0)
        p1_chunks.append(b1)
        p2_chunks.append(b2)
        p3_chunks.append(b3)

    linear_size = n_blocks * 16
    # Стандартный 128-байтовый DDS-заголовок для DST5
    header = bytearray(128)
    struct.pack_into('<4sIIIII', header, 0, b'DDS ', 124, 0x00081007, h, w, linear_size)
    struct.pack_into('<II', header, 24, 0, 1)  # dwDepth=0, dwMipMapCount=1
    struct.pack_into('<II4sI', header, 76, 32, 0x00000004, b'DST5', 0)
    struct.pack_into('<I', header, 108, 0x00001000)  # DDSCAPS_TEXTURE

    return bytes(header) + b''.join(p0_chunks) + b''.join(p2_chunks) + b''.join(p1_chunks) + b''.join(p3_chunks)


# ---------------------------------------------------------------------------
# AVM2 DoABC Patcher для ванильного GameEntryLauncher.gfx
# ---------------------------------------------------------------------------

def _read_u30(buf: bytes, pos: int) -> Tuple[int, int]:
    res = 0
    shift = 0
    for _ in range(5):
        b = buf[pos]
        pos += 1
        res |= (b & 0x7F) << shift
        if not (b & 0x80):
            return res, pos
        shift += 7
    return res, pos


def _encode_u30(val: int) -> bytes:
    val = int(val) & 0xFFFFFFFF
    out = bytearray()
    while True:
        byte = val & 0x7F
        val >>= 7
        if val:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            break
    return bytes(out)


def _skip_traits(buf: bytes, pos: int) -> Tuple[List[Tuple[str, str, int]], int]:
    tc, pos = _read_u30(buf, pos)
    found: List[Tuple[str, str, int]] = []
    for _ in range(tc):
        nm_idx, pos = _read_u30(buf, pos)
        ka = buf[pos]
        pos += 1
        kind = ka & 0x0F
        if kind in (0, 6):
            _, pos = _read_u30(buf, pos)
            _, pos = _read_u30(buf, pos)
            vi, pos = _read_u30(buf, pos)
            if vi:
                pos += 1
            found.append(('slot', str(nm_idx), vi))
        elif kind in (1, 2, 3):
            _, pos = _read_u30(buf, pos)
            mid, pos = _read_u30(buf, pos)
            found.append(('method', str(nm_idx), mid))
        elif kind in (4, 5):
            _, pos = _read_u30(buf, pos)
            _, pos = _read_u30(buf, pos)
        else:
            raise ValueError(f'Unknown AVM2 trait kind {kind}')
        if ka & 0x40:
            mc2, pos = _read_u30(buf, pos)
            for _ in range(mc2):
                _, pos = _read_u30(buf, pos)
    return found, pos


def _parse_abc_for_patching(abc_payload: bytes) -> Dict[str, Any]:
    """Разбирает DoABC тег для безопасного патчинга пула строк и тел методов."""
    pos = 4  # skip DoABC flags
    end_name = abc_payload.index(0, pos)
    pos = end_name + 1 + 4  # null terminator + minor(2) + major(2)

    ic, pos = _read_u30(abc_payload, pos)
    for _ in range(max(0, ic - 1)):
        _, pos = _read_u30(abc_payload, pos)
    uc, pos = _read_u30(abc_payload, pos)
    for _ in range(max(0, uc - 1)):
        _, pos = _read_u30(abc_payload, pos)
    dc, pos = _read_u30(abc_payload, pos)
    pos += max(0, dc - 1) * 8

    sc, pos = _read_u30(abc_payload, pos)
    strs = ['']
    for _ in range(max(0, sc - 1)):
        slen, pos = _read_u30(abc_payload, pos)
        strs.append(abc_payload[pos:pos + slen].decode('utf-8', 'ignore'))
        pos += slen

    nsc, pos = _read_u30(abc_payload, pos)
    nss: List[Optional[Tuple[int, str]]] = [None]
    for _ in range(max(0, nsc - 1)):
        k = abc_payload[pos]
        pos += 1
        nm, pos = _read_u30(abc_payload, pos)
        nss.append((k, strs[nm] if nm < len(strs) else ''))

    nssc, pos = _read_u30(abc_payload, pos)
    for _ in range(max(0, nssc - 1)):
        c, pos = _read_u30(abc_payload, pos)
        for _ in range(c):
            _, pos = _read_u30(abc_payload, pos)

    mnc, pos = _read_u30(abc_payload, pos)
    mns: List[Optional[Tuple[str, str]]] = [None]
    mn_infos: List[Optional[Tuple[int, int, str, str]]] = [None]
    for _ in range(max(0, mnc - 1)):
        k = abc_payload[pos]
        pos += 1
        if k in (0x07, 0x0D):
            ns, pos = _read_u30(abc_payload, pos)
            nm, pos = _read_u30(abc_payload, pos)
            ns_kind = nss[ns][0] if (ns < len(nss) and nss[ns]) else 0
            ns_name = nss[ns][1] if (ns < len(nss) and nss[ns]) else ''
            s_name = strs[nm] if nm < len(strs) else ''
            mns.append((ns_name, s_name))
            mn_infos.append((k, ns_kind, ns_name, s_name))
        elif k in (0x0F, 0x10):
            nm, pos = _read_u30(abc_payload, pos)
            s_name = strs[nm] if nm < len(strs) else ''
            mns.append(('', s_name))
            mn_infos.append((k, 0, '', s_name))
        elif k in (0x11, 0x12):
            mns.append(('', ''))
            mn_infos.append((k, 0, '', ''))
        elif k in (0x09, 0x0E):
            nm, pos = _read_u30(abc_payload, pos)
            _, pos = _read_u30(abc_payload, pos)
            s_name = strs[nm] if nm < len(strs) else ''
            mns.append(('', s_name))
            mn_infos.append((k, 0, '', s_name))
        elif k in (0x1B, 0x1C):
            _, pos = _read_u30(abc_payload, pos)
            mns.append(('', ''))
            mn_infos.append((k, 0, '', ''))
        elif k == 0x1D:
            _, pos = _read_u30(abc_payload, pos)
            pc, pos = _read_u30(abc_payload, pos)
            for _ in range(pc):
                _, pos = _read_u30(abc_payload, pos)
            mns.append(('', 'TypeName'))
            mn_infos.append((k, 0, '', 'TypeName'))
        else:
            raise ValueError(f'Unknown AVM2 multiname kind {hex(k)}')

    mc, pos = _read_u30(abc_payload, pos)
    method_param_counts: List[int] = []
    for _ in range(mc):
        pc, pos = _read_u30(abc_payload, pos)
        _, pos = _read_u30(abc_payload, pos)
        for _ in range(pc):
            _, pos = _read_u30(abc_payload, pos)
        _, pos = _read_u30(abc_payload, pos)
        flags = abc_payload[pos]
        pos += 1
        if flags & 0x08:
            oc, pos = _read_u30(abc_payload, pos)
            for _ in range(oc):
                _, pos = _read_u30(abc_payload, pos)
                pos += 1
        if flags & 0x80:
            for _ in range(pc):
                _, pos = _read_u30(abc_payload, pos)
        method_param_counts.append(pc)

    mdc, pos = _read_u30(abc_payload, pos)
    for _ in range(mdc):
        _, pos = _read_u30(abc_payload, pos)
        ic2, pos = _read_u30(abc_payload, pos)
        for _ in range(ic2):
            _, pos = _read_u30(abc_payload, pos)
            _, pos = _read_u30(abc_payload, pos)

    cc, pos = _read_u30(abc_payload, pos)
    class_methods: Dict[Tuple[str, str], int] = {}
    class_names: List[str] = []
    for _ in range(cc):
        nm_idx, pos = _read_u30(abc_payload, pos)
        _, pos = _read_u30(abc_payload, pos)
        fl = abc_payload[pos]
        pos += 1
        if fl & 0x08:
            _, pos = _read_u30(abc_payload, pos)
        if_cnt, pos = _read_u30(abc_payload, pos)
        for _ in range(if_cnt):
            _, pos = _read_u30(abc_payload, pos)
        _, pos = _read_u30(abc_payload, pos)  # iinit
        traits, pos = _skip_traits(abc_payload, pos)
        cname = mns[nm_idx][1] if (nm_idx < len(mns) and mns[nm_idx]) else ''
        class_names.append(cname)
        for t_kind, mn_str, mid in traits:
            if t_kind == 'method':
                mn_i = int(mn_str)
                mname = mns[mn_i][1] if (mn_i < len(mns) and mns[mn_i]) else ''
                if cname and mname:
                    class_methods[(cname, mname)] = mid

    for ci in range(cc):
        _, pos = _read_u30(abc_payload, pos)  # cinit
        traits, pos = _skip_traits(abc_payload, pos)
        cname = class_names[ci] if ci < len(class_names) else ''
        for t_kind, mn_str, mid in traits:
            if t_kind == 'method':
                mn_i = int(mn_str)
                mname = mns[mn_i][1] if (mn_i < len(mns) and mns[mn_i]) else ''
                if cname and mname:
                    class_methods[(cname, f'static:{mname}')] = mid

    sc_cnt, pos = _read_u30(abc_payload, pos)
    for _ in range(sc_cnt):
        _, pos = _read_u30(abc_payload, pos)
        _, pos = _skip_traits(abc_payload, pos)

    bodies_pos = pos
    mbc, pos = _read_u30(abc_payload, pos)
    body_records: List[Dict[str, Any]] = []
    for _ in range(mbc):
        b_start = pos
        mid, pos = _read_u30(abc_payload, pos)
        max_stack, pos = _read_u30(abc_payload, pos)
        local_cnt, pos = _read_u30(abc_payload, pos)
        init_sc, pos = _read_u30(abc_payload, pos)
        max_sc, pos = _read_u30(abc_payload, pos)
        clen, pos = _read_u30(abc_payload, pos)
        code = abc_payload[pos:pos + clen]
        pos += clen
        post_code_start = pos
        exc_cnt, pos = _read_u30(abc_payload, pos)
        for _ in range(exc_cnt):
            for _ in range(5):
                _, pos = _read_u30(abc_payload, pos)
        _, pos = _skip_traits(abc_payload, pos)
        b_end = pos
        body_records.append({
            'mid': mid,
            'start': b_start,
            'end': b_end,
            'max_stack': max_stack,
            'local_cnt': local_cnt,
            'init_sc': init_sc,
            'max_sc': max_sc,
            'code_len': clen,
            'code': code,
            'exc_cnt': exc_cnt,
            'post_code': abc_payload[post_code_start:b_end],
        })

    return {
        'class_methods': class_methods,
        'method_param_counts': method_param_counts,
        'mn_infos': mn_infos,
        'bodies_pos': bodies_pos,
        'body_records': body_records,
        'trailer_pos': pos,
    }


def _normalize_hex_color(val: Any) -> str:
    if not isinstance(val, str):
        return ''
    s = val.strip()
    return s.lower() if _HEX_COLOR_RE.match(s) else ''


def _parse_hex_rgb(hex_str: str) -> Optional[Tuple[int, int, int]]:
    s = _normalize_hex_color(hex_str)
    if not s:
        return None
    return int(s[1:3], 16), int(s[3:5], 16), int(s[5:7], 16)


def _lighten_rgb(rgb: Tuple[int, int, int], factor: float = 0.18) -> Tuple[int, int, int]:
    r, g, b = rgb
    f = max(-0.8, min(0.8, float(factor)))
    if f >= 0:
        return (
            min(255, int(round(r + (255 - r) * f))),
            min(255, int(round(g + (255 - g) * f))),
            min(255, int(round(b + (255 - b) * f))),
        )
    k = 1.0 + f
    return (
        max(0, int(round(r * k))),
        max(0, int(round(g * k))),
        max(0, int(round(b * k))),
    )


def _normalize_layout_options(options: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    out: Dict[str, Any] = dict(DEFAULT_LAYOUT_OPTIONS)
    if not isinstance(options, dict):
        return out
    bool_keys = (
        'hide_news_ads', 'hide_popups', 'hide_promo_badges', 'hide_hero',
        'hide_top_tabs', 'hide_profile', 'hide_version', 'hide_logo',
        'apply_to_store', 'hide_button_effects',
    )
    for k in bool_keys:
        if k in options:
            out[k] = bool(options[k])
    for k, (lo, hi) in _LAYOUT_FLOAT_BOUNDS.items():
        if k in options and options[k] is not None:
            try:
                v = float(options[k])
                if not math.isfinite(v):
                    v = float(DEFAULT_LAYOUT_OPTIONS[k])
                out[k] = round(max(lo, min(hi, v)), 4)
            except (TypeError, ValueError):
                pass
    for k in _COLOR_OPT_KEYS:
        if k in options:
            out[k] = _normalize_hex_color(options[k])
    if 'button_style' in options:
        bs = str(options.get('button_style') or 'default').strip().lower()
        out['button_style'] = bs if bs in BUTTON_STYLES else 'default'
    return out


def _find_qname(
    mn_infos: List[Optional[Tuple[int, int, str, str]]],
    name: str,
    class_suffix: Optional[str] = None,
) -> Optional[int]:
    if class_suffix:
        for idx, info in enumerate(mn_infos):
            if info and info[0] == 0x07 and info[3] == name:
                if info[2].endswith(':' + class_suffix) or info[2] == class_suffix:
                    return idx
    for idx, info in enumerate(mn_infos):
        if info and info[0] == 0x07 and info[1] == 0x16 and info[2] == '' and info[3] == name:
            return idx
    return None


def _find_multiname(
    mn_infos: List[Optional[Tuple[int, int, str, str]]],
    name: str,
    class_suffix: Optional[str] = None,
) -> Optional[int]:
    """Ищет QName, а при отсутствии (например mcPlayerProfilePane) — статический Multiname (0x09)."""
    q = _find_qname(mn_infos, name, class_suffix=class_suffix)
    if q is not None:
        return q
    for idx, info in enumerate(mn_infos):
        if info and info[0] == 0x09 and info[3] == name:
            return idx
    return None


def _encode_s24(val: int) -> bytes:
    v = int(val) & 0xFFFFFF
    return bytes((v & 0xFF, (v >> 8) & 0xFF, (v >> 16) & 0xFF))


def _code_return_void() -> bytes:
    return b'\xd0\x30\x47'


def _code_return_false() -> bytes:
    return b'\xd0\x30\x27\x48'


def _code_hide_self(
    mn_visible: Optional[int],
    mn_alpha: Optional[int] = None,
    mn_mouse_enabled: Optional[int] = None,
    mn_mouse_children: Optional[int] = None,
) -> bytes:
    out = bytearray(b'\xd0\x30')
    if mn_visible is not None:
        out.extend(b'\xd0\x27\x61' + _encode_u30(mn_visible))
    if mn_alpha is not None:
        out.extend(b'\xd0\x24\x00\x61' + _encode_u30(mn_alpha))
    if mn_mouse_enabled is not None:
        out.extend(b'\xd0\x27\x61' + _encode_u30(mn_mouse_enabled))
    if mn_mouse_children is not None:
        out.extend(b'\xd0\x27\x61' + _encode_u30(mn_mouse_children))
    out.append(0x47)
    return bytes(out)


def _code_hide_children(
    child_specs: List[Tuple[Optional[int], Optional[int], Optional[int], Optional[int], Optional[int]]],
) -> bytes:
    out = bytearray(b'\xd0\x30')
    for mn_child, mn_vis, mn_alpha, mn_me, mn_mc in child_specs:
        if mn_child is None or mn_vis is None:
            continue
        mc_u30 = _encode_u30(mn_child)
        inner = bytearray()
        inner.extend(b'\xd0\x66' + mc_u30 + b'\x27\x61' + _encode_u30(mn_vis))
        if mn_alpha is not None:
            inner.extend(b'\xd0\x66' + mc_u30 + b'\x24\x00\x61' + _encode_u30(mn_alpha))
        if mn_me is not None:
            inner.extend(b'\xd0\x66' + mc_u30 + b'\x27\x61' + _encode_u30(mn_me))
        if mn_mc is not None:
            inner.extend(b'\xd0\x66' + mc_u30 + b'\x27\x61' + _encode_u30(mn_mc))
        out.extend(b'\xd0\x66' + mc_u30 + b'\x12' + _encode_s24(len(inner)))
        out.extend(inner)
    out.append(0x47)
    return bytes(out)


def _getlocal(idx: int) -> bytes:
    if 0 <= idx <= 3:
        return bytes((0xD0 + idx,))
    return b'\x62' + _encode_u30(idx)


def _setlocal(idx: int) -> bytes:
    if 0 <= idx <= 3:
        return bytes((0xD4 + idx,))
    return b'\x63' + _encode_u30(idx)


def _if_block(skip_opcode: int, cond_bytes: bytes, then_bytes: bytes) -> bytes:
    return cond_bytes + bytes((skip_opcode,)) + _encode_s24(len(then_bytes)) + then_bytes


def _if_else_block(skip_opcode: int, cond_bytes: bytes, then_bytes: bytes, else_bytes: bytes) -> bytes:
    then_full = then_bytes + b'\x10' + _encode_s24(len(else_bytes))
    return cond_bytes + bytes((skip_opcode,)) + _encode_s24(len(then_full)) + then_full + else_bytes


def _code_call_this_void(mn_list: List[Optional[int]]) -> bytes:
    out = bytearray(b'\xd0\x30')
    for mn in mn_list:
        if mn is not None:
            out.extend(b'\xd0\x4f' + _encode_u30(mn) + b'\x00')
    out.append(0x47)
    return bytes(out)


def _push_int(val: int) -> bytes:
    """Кодирует целое число как AVM2 pushbyte (-128..127) или pushshort (0..32767)."""
    iv = int(val)
    if -128 <= iv <= 127:
        return b'\x24' + bytes((iv & 0xFF,))
    if 0 <= iv <= 32767:
        return b'\x25' + _encode_u30(iv)
    return b'\x24\x00' + _push_int(-iv) + b'\xa1'


def _push_frac(val: float) -> bytes:
    """Кодирует вещественное число с точностью 0.001 (безопасно для отрицательных значений)."""
    milli = int(round(float(val) * 1000.0))
    if milli == 0:
        return b'\x24\x00'
    if milli % 1000 == 0:
        return _push_int(milli // 1000)
    neg = milli < 0
    mag = abs(milli)
    core = b'\x25' + _encode_u30(mag) + b'\x25' + _encode_u30(1000) + b'\xa3'
    if neg:
        return b'\x24\x00' + core + b'\xa1'
    return core


class _SwfBitWriter:
    """MSB-first битовый буфер для кодирования SWF RECT / MATRIX / DefineShape3."""

    def __init__(self) -> None:
        self.bits: List[int] = []

    def write_ub(self, val: int, nbits: int) -> None:
        v = int(val)
        for i in range(nbits - 1, -1, -1):
            self.bits.append((v >> i) & 1)

    def write_sb(self, val: int, nbits: int) -> None:
        mask = (1 << nbits) - 1
        self.write_ub(int(val) & mask, nbits)

    def align_byte(self) -> None:
        while len(self.bits) % 8 != 0:
            self.bits.append(0)

    def to_bytes(self) -> bytes:
        self.align_byte()
        out = bytearray()
        for i in range(0, len(self.bits), 8):
            b = 0
            for j in range(8):
                b = (b << 1) | self.bits[i + j]
            out.append(b)
        return bytes(out)


def _signed_bit_width(val: int) -> int:
    iv = int(val)
    if iv >= 0:
        return max(2, iv.bit_length() + 1)
    return max(2, ((-iv - 1).bit_length()) + 1)


def _read_swf_rect(data: bytes, pos: int = 0) -> Tuple[Tuple[int, int, int, int], int]:
    """Читает SWF RECT: ((xmin, xmax, ymin, ymax) в twips, next_byte_pos)."""
    bp = pos * 8

    def _rb(n: int) -> int:
        nonlocal bp
        v = 0
        for _ in range(n):
            v = (v << 1) | ((data[bp >> 3] >> (7 - (bp & 7))) & 1)
            bp += 1
        return v

    def _rsb(n: int) -> int:
        v = _rb(n)
        if n > 0 and (v & (1 << (n - 1))):
            v -= (1 << n)
        return v

    nb = _rb(5)
    xmin, xmax, ymin, ymax = _rsb(nb), _rsb(nb), _rsb(nb), _rsb(nb)
    return (xmin, xmax, ymin, ymax), (bp + 7) // 8


def _encode_swf_rect(xmin: int, xmax: int, ymin: int, ymax: int) -> bytes:
    nb = max(
        _signed_bit_width(xmin),
        _signed_bit_width(xmax),
        _signed_bit_width(ymin),
        _signed_bit_width(ymax),
    )
    nb = max(2, min(31, nb))
    bw = _SwfBitWriter()
    bw.write_ub(nb, 5)
    bw.write_sb(xmin, nb)
    bw.write_sb(xmax, nb)
    bw.write_sb(ymin, nb)
    bw.write_sb(ymax, nb)
    return bw.to_bytes()


def _build_define_shape3_rect(
    shape_id: int,
    rect_twips: Tuple[int, int, int, int],
    fill_rgba: Optional[Tuple[int, int, int, int]] = None,
    stroke_rgba: Optional[Tuple[int, int, int, int]] = None,
    stroke_width_twips: int = 0,
    radius_twips: int = 0,
    round_left: bool = True,
    round_right: bool = True,
    stroke_left: bool = True,
    stroke_right: bool = True,
    inset_stroke: bool = False,
) -> bytes:
    """Строит валидный тег SWF DefineShape3 (tag 32) с прямоугольником/скруглением или пустой фигурой."""
    x0, x1, y0, y1 = (int(v) for v in rect_twips)
    if x1 < x0:
        x0, x1 = x1, x0
    if y1 < y0:
        y0, y1 = y1, y0
    has_fill = bool(fill_rgba and fill_rgba[3] > 0)
    has_stroke = bool(stroke_rgba and stroke_rgba[3] > 0 and int(stroke_width_twips) > 0)
    pad = (int(stroke_width_twips) + 1) // 2 if has_stroke else 0

    out = bytearray(struct.pack('<H', int(shape_id)))
    if inset_stroke:
        out.extend(_encode_swf_rect(x0, x1, y0, y1))
        dx0 = x0 + (pad if (has_stroke and stroke_left) else 0)
        dx1 = x1 - (pad if (has_stroke and stroke_right) else 0)
        dy0 = y0 + (pad if has_stroke else 0)
        dy1 = y1 - (pad if has_stroke else 0)
        if dx1 <= dx0:
            dx0, dx1 = x0, x1
        if dy1 <= dy0:
            dy0, dy1 = y0, y1
    else:
        out.extend(_encode_swf_rect(x0 - pad, x1 + pad, y0 - pad, y1 + pad))
        dx0, dx1, dy0, dy1 = x0, x1, y0, y1

    if not has_fill and not has_stroke:
        out.extend(b'\x00\x00\x00\x00')  # FillCount=0, LineCount=0, NumBits=0x00, EndShape=0x00
        return bytes(out)

    # FillStyleArray
    if has_fill:
        r, g, b, a = fill_rgba  # type: ignore[misc]
        out.append(1)
        out.extend((0x00, int(r) & 0xFF, int(g) & 0xFF, int(b) & 0xFF, int(a) & 0xFF))
    else:
        out.append(0)

    # LineStyleArray
    if has_stroke:
        sr, sg, sb, sa = stroke_rgba  # type: ignore[misc]
        out.append(1)
        out.extend(struct.pack('<H', int(stroke_width_twips)))
        out.extend((int(sr) & 0xFF, int(sg) & 0xFF, int(sb) & 0xFF, int(sa) & 0xFF))
    else:
        out.append(0)

    n_fill_bits = 1 if has_fill else 0
    n_line_bits = 1 if has_stroke else 0

    bw = _SwfBitWriter()
    bw.write_ub(n_fill_bits, 4)
    bw.write_ub(n_line_bits, 4)

    w = dx1 - dx0
    h = dy1 - dy0
    max_rx = (w // 2) if (round_left and round_right) else w
    max_r = max(0, min(max_rx, h // 2))
    rl = min(max_r, max(0, int(radius_twips))) if round_left else 0
    rr = min(max_r, max(0, int(radius_twips))) if round_right else 0

    def _emit_straight(dx: int, dy: int) -> None:
        if dx == 0 and dy == 0:
            return
        nb = max(2, _signed_bit_width(dx if dy == 0 else dy))
        bw.write_ub(1, 1)  # TypeFlag = 1
        bw.write_ub(1, 1)  # StraightFlag = 1
        bw.write_ub(nb - 2, 4)
        bw.write_ub(0, 1)  # GeneralLineFlag = 0
        if dx == 0:
            bw.write_ub(1, 1)  # VertLineFlag = 1
            bw.write_sb(dy, nb)
        else:
            bw.write_ub(0, 1)  # VertLineFlag = 0
            bw.write_sb(dx, nb)

    def _emit_curve(cdx: int, cdy: int, adx: int, ady: int) -> None:
        nb = max(
            2,
            _signed_bit_width(cdx),
            _signed_bit_width(cdy),
            _signed_bit_width(adx),
            _signed_bit_width(ady),
        )
        bw.write_ub(1, 1)  # TypeFlag = 1
        bw.write_ub(0, 1)  # StraightFlag = 0
        bw.write_ub(nb - 2, 4)
        bw.write_sb(cdx, nb)
        bw.write_sb(cdy, nb)
        bw.write_sb(adx, nb)
        bw.write_sb(ady, nb)

    def _emit_line_toggle(line_idx: int) -> None:
        if not has_stroke:
            return
        bw.write_ub(0, 1)  # TypeFlag = 0
        bw.write_ub(0, 1)  # StateNewStyles = 0
        bw.write_ub(1, 1)  # StateLineStyle = 1
        bw.write_ub(0, 1)  # StateFillStyle1 = 0
        bw.write_ub(0, 1)  # StateFillStyle0 = 0
        bw.write_ub(0, 1)  # StateMoveTo = 0
        bw.write_ub(line_idx, 1)

    start_x = dx0 + rl
    start_y = dy0
    mv_bits = max(_signed_bit_width(start_x), _signed_bit_width(start_y))
    bw.write_ub(0, 1)  # TypeFlag = 0
    bw.write_ub(0, 1)  # StateNewStyles = 0
    bw.write_ub(1 if has_stroke else 0, 1)  # StateLineStyle
    bw.write_ub(1 if has_fill else 0, 1)  # StateFillStyle1
    bw.write_ub(0, 1)  # StateFillStyle0
    bw.write_ub(1, 1)  # StateMoveTo
    bw.write_ub(mv_bits, 5)
    bw.write_sb(start_x, mv_bits)
    bw.write_sb(start_y, mv_bits)
    if has_fill:
        bw.write_ub(1, 1)
    if has_stroke:
        bw.write_ub(1, 1)

    # По часовой стрелке: FillStyle1 заливает правую (внутреннюю) область
    _emit_straight((dx1 - rr) - (dx0 + rl), 0)
    if rr > 0:
        _emit_curve(rr, 0, 0, rr)
    if has_stroke and not stroke_right:
        _emit_line_toggle(0)
    _emit_straight(0, (dy1 - rr) - (dy0 + rr))
    if has_stroke and not stroke_right:
        _emit_line_toggle(1)
    if rr > 0:
        _emit_curve(0, rr, -rr, 0)
    _emit_straight((dx0 + rl) - (dx1 - rr), 0)
    if rl > 0:
        _emit_curve(-rl, 0, 0, -rl)
    if has_stroke and not stroke_left:
        _emit_line_toggle(0)
    _emit_straight(0, (dy0 + rl) - (dy1 - rl))
    if has_stroke and not stroke_left:
        _emit_line_toggle(1)
    if rl > 0:
        _emit_curve(0, -rl, rl, 0)

    bw.write_ub(0, 6)  # EndShapeRecord
    out.extend(bw.to_bytes())
    return bytes(out)


def _patch_edit_text_tag(payload: bytes, text_scale: float = 1.0, text_color_hex: str = '') -> bytes:
    """Обновляет FontHeight, TextColor и HTML <font size/color> в SWF DefineEditText (tag 37)."""
    if len(payload) < 8:
        return payload
    cid = struct.unpack_from('<H', payload, 0)[0]
    (xmin, xmax, ymin, ymax), p = _read_swf_rect(payload, 2)
    if p + 2 > len(payload):
        return payload
    b0, b1 = payload[p], payload[p + 1]
    flags_pos = p
    p += 2

    has_text = bool(b0 & 0x80)
    has_color = bool(b0 & 0x04)
    has_maxlen = bool(b0 & 0x02)
    has_font = bool(b0 & 0x01)
    has_font_cls = bool(b1 & 0x80)
    has_layout = bool(b1 & 0x20)
    is_html = bool(b1 & 0x02)

    if has_font:
        p += 2
    if has_font_cls:
        nul = payload.find(b'\x00', p)
        if nul < 0:
            return payload
        p = nul + 1

    font_h_off = None
    if has_font or has_font_cls:
        font_h_off = p
        p += 2
    color_off = None
    if has_color:
        color_off = p
        p += 4
    if has_maxlen:
        p += 2
    if has_layout:
        p += 9
    var_nul = payload.find(b'\x00', p)
    if var_nul < 0:
        return payload
    init_txt_off = var_nul + 1

    ba = bytearray(payload)
    scale_changed = abs(float(text_scale) - 1.0) > 0.005
    rgb = _parse_hex_rgb(text_color_hex)

    if scale_changed and font_h_off is not None and font_h_off + 2 <= len(ba):
        orig_h = struct.unpack_from('<H', ba, font_h_off)[0]
        if orig_h > 0:
            new_h = max(160, min(2000, int(round(orig_h * float(text_scale)))))
            struct.pack_into('<H', ba, font_h_off, new_h)

    if rgb is not None and color_off is not None and color_off + 4 <= len(ba):
        ba[color_off] = rgb[0]
        ba[color_off + 1] = rgb[1]
        ba[color_off + 2] = rgb[2]

    if has_text and init_txt_off < len(ba) and (scale_changed or rgb is not None):
        txt_bytes = bytes(ba[init_txt_off:])
        has_nul = txt_bytes.endswith(b'\x00')
        raw_str = (txt_bytes[:-1] if has_nul else txt_bytes).decode('utf-8', errors='replace')
        new_str = raw_str
        if is_html and '<font' in new_str.lower():
            if scale_changed:
                new_str = re.sub(
                    r'(?i)(size=")([0-9]+)(")',
                    lambda m: f'{m.group(1)}{max(8, int(round(int(m.group(2)) * float(text_scale))))}{m.group(3)}',
                    new_str,
                )
            if rgb is not None and text_color_hex:
                new_str = re.sub(
                    r'(?i)(color=")(#[0-9a-f]{6})(")',
                    lambda m: f'{m.group(1)}{text_color_hex}{m.group(3)}',
                    new_str,
                )
        if new_str != raw_str:
            ba = ba[:init_txt_off] + new_str.encode('utf-8') + (b'\x00' if has_nul else b'')

    # Если шрифт увеличен, слегка расширяем высоту RECT, чтобы строки не обрезались снизу
    if float(text_scale) > 1.02:
        new_ymax = ymin + int(round((ymax - ymin) * max(1.0, float(text_scale))))
        new_rect = _encode_swf_rect(xmin, xmax, ymin, new_ymax)
        out = bytearray(struct.pack('<H', cid))
        out.extend(new_rect)
        out.extend(ba[flags_pos:])
        return bytes(out)

    return bytes(ba)


def _collect_descendant_cids(
    sprites: Dict[int, bytes],
    root_cid: Optional[int],
    target_set: Set[int],
    max_depth: int = 5,
) -> Set[int]:
    """Динамически собирает дочерние character ID, достижимые из корневого DefineSprite."""
    found: Set[int] = set()
    if root_cid is None:
        return found
    visited: Set[int] = set()
    stack: List[Tuple[int, int]] = [(root_cid, 0)]
    while stack:
        sid, depth = stack.pop()
        if sid in visited:
            continue
        visited.add(sid)
        if sid in target_set:
            found.add(sid)
        if depth >= max_depth or sid not in sprites:
            continue
        for stt, spl in _parse_sprite_subtags(sprites[sid]):
            if stt == 26 and len(spl) >= 5 and (spl[0] & 0x02):
                ch = struct.unpack_from('<H', spl, 3)[0]
                if ch in target_set:
                    found.add(ch)
                if ch in sprites and ch not in visited:
                    stack.append((ch, depth + 1))
    return found


def _patch_swf_texts_and_buttons(
    tags: List[Tuple[int, bytes]],
    opts: Dict[str, Any],
) -> List[Tuple[int, bytes]]:
    """
    Применяет кастомные стили текста (размер и цвета), скрытие частиц/бликов
    и перерисовку векторных кнопок меню и вкладок на лету в тегах GFX.
    """
    text_scale = float(opts.get('text_scale', 1.0))
    play_txt_col = str(opts.get('play_text_color') or '')
    menu_txt_col = str(opts.get('menu_text_color') or '')
    tabs_txt_col = str(opts.get('tabs_text_color') or '')
    prof_txt_col = str(opts.get('profile_text_color') or '')
    ver_txt_col = str(opts.get('version_text_color') or '')

    btn_style = str(opts.get('button_style') or 'default')
    play_btn_col = str(opts.get('play_btn_color') or '')
    menu_btn_col = str(opts.get('menu_btn_color') or '')
    border_col = str(opts.get('btn_border_color') or '')
    border_w_px = float(opts.get('btn_border_width', 1.0))
    btn_opacity = float(opts.get('btn_opacity', 0.78))
    hide_fx = bool(opts.get('hide_button_effects', False))

    need_text = abs(text_scale - 1.0) > 0.005 or any((play_txt_col, menu_txt_col, tabs_txt_col, prof_txt_col, ver_txt_col))
    need_btn_style = (btn_style != 'default') or bool(play_btn_col or menu_btn_col or border_col)
    if not need_text and not need_btn_style and not hide_fx:
        return tags

    out_tags = list(tags)
    sym = _parse_symbol_class_map(out_tags)
    sprites: Dict[int, bytes] = {
        struct.unpack_from('<H', pl, 0)[0]: pl
        for tt, pl in out_tags
        if tt == 39 and len(pl) >= 4
    }
    shape_map: Dict[int, Tuple[int, int, bytes]] = {}
    edit_text_ids: Set[int] = set()
    max_cid = 0
    for idx, (tt, pl) in enumerate(out_tags):
        if len(pl) >= 2:
            if tt in (2, 22, 32, 83):
                cid = struct.unpack_from('<H', pl, 0)[0]
                shape_map[cid] = (idx, tt, pl)
                max_cid = max(max_cid, cid)
            elif tt == 37:
                cid = struct.unpack_from('<H', pl, 0)[0]
                edit_text_ids.add(cid)
                max_cid = max(max_cid, cid)
            elif tt in (39, 10, 48, 75, 20, 36):
                max_cid = max(max_cid, struct.unpack_from('<H', pl, 0)[0])

    def _sym_cid(suffix: str) -> Optional[int]:
        for name, cid in sym.items():
            if name.endswith('.' + suffix) or name == suffix:
                return cid
        return None

    # 1. Текст: размер и цвета DefineEditText
    if need_text:
        play_cid = _sym_cid('LauncherNavigationPlayButton')
        gen_cid = _sym_cid('LauncherNavigationGenericButton')
        txt_btn_cid = _sym_cid('LauncherNavigationTextButton')
        hh_cid = _sym_cid('LauncherNavigationHouseholdInfo')
        share_cid = _sym_cid('LauncherNavigationShareButtonContainer')
        opt_cid = _sym_cid('LauncherNavigationOptionButtonContainer')
        tab_cid = _sym_cid('LauncherInfoPanelTabButton')
        prof_cid = _sym_cid('LauncherProfilePane')
        ver_cid = _sym_cid('VersionInfo')

        play_ets = _collect_descendant_cids(sprites, play_cid, edit_text_ids)
        menu_ets: Set[int] = set()
        for rc in (gen_cid, txt_btn_cid, hh_cid, share_cid, opt_cid):
            menu_ets.update(_collect_descendant_cids(sprites, rc, edit_text_ids))
        tab_ets = _collect_descendant_cids(sprites, tab_cid, edit_text_ids)
        prof_ets = _collect_descendant_cids(sprites, prof_cid, edit_text_ids)
        ver_ets = _collect_descendant_cids(sprites, ver_cid, edit_text_ids)

        for idx, (tt, pl) in enumerate(out_tags):
            if tt != 37 or len(pl) < 8:
                continue
            cid = struct.unpack_from('<H', pl, 0)[0]
            col = ''
            matched = False
            if cid in play_ets:
                col = play_txt_col or menu_txt_col
                matched = True
            elif cid in menu_ets:
                col = menu_txt_col
                matched = True
            elif cid in tab_ets:
                col = tabs_txt_col
                matched = True
            elif cid in prof_ets:
                col = prof_txt_col
                matched = True
            elif cid in ver_ets:
                col = ver_txt_col
                matched = True
            if matched:
                out_tags[idx] = (37, _patch_edit_text_tag(pl, text_scale=text_scale, text_color_hex=col))

    shape_ids = set(shape_map.keys())

    # 2. Скрытие частиц на кнопке «Играть» и теней/бликов на вкладках
    if hide_fx:
        fx_roots = (
            _sym_cid('LauncherNavigationPlayButtonIconAnim_131'),
            _sym_cid('LauncherInfoPanelTabButtonShadow'),
            _sym_cid('LauncherInfoPanelTabButtonShine'),
        )
        for rc in fx_roots:
            for sh_cid in _collect_descendant_cids(sprites, rc, shape_ids):
                s_idx, _, s_pl = shape_map[sh_cid]
                rect_tw, _ = _read_swf_rect(s_pl, 2)
                empty_pl = _build_define_shape3_rect(sh_cid, rect_tw)
                out_tags[s_idx] = (32, empty_pl)
                shape_map[sh_cid] = (s_idx, 32, empty_pl)

    # 3. Дизайн, цвет, прозрачность и обводка кнопок
    if need_btn_style:
        eff_style = 'rounded' if btn_style == 'default' else btn_style
        alpha_byte = int(round(max(0.0, min(1.0, btn_opacity)) * 255.0))
        if eff_style == 'outline':
            alpha_byte = min(alpha_byte, 48)
        elif eff_style == 'minimal':
            alpha_byte = 0

        play_rgb = _parse_hex_rgb(play_btn_col) or (34, 197, 94)
        menu_rgb = _parse_hex_rgb(menu_btn_col) or (15, 23, 42)
        border_rgb = _parse_hex_rgb(border_col)
        eff_border_w = border_w_px
        if eff_style == 'outline' and border_rgb is None:
            border_rgb = _lighten_rgb(menu_rgb, 0.35)
            eff_border_w = max(1.5, border_w_px)
        stroke_twips = int(round(max(0.0, min(4.0, eff_border_w)) * 20.0)) if (eff_style != 'minimal' and border_rgb) else 0
        stroke_rgba = (border_rgb[0], border_rgb[1], border_rgb[2], 235) if (border_rgb and stroke_twips > 0) else None

        def _radius_for_twips(rect_tw: Tuple[int, int, int, int]) -> int:
            h_tw = abs(rect_tw[3] - rect_tw[2])
            if eff_style == 'pill':
                return max(40, h_tw // 2)
            if eff_style == 'sharp':
                return 40  # 2 px
            if eff_style == 'minimal':
                return 0
            return min(360, max(80, int(round(h_tw * 0.24))))

        # 3a. Кнопка Play (LauncherNavigationPlayButton)
        play_bg_cid = _sym_cid('LauncherNavigationPlayButtonBackgroundAnimClip_122')
        if play_bg_cid is not None:
            play_shapes = sorted(_collect_descendant_cids(sprites, play_bg_cid, shape_ids, max_depth=3))
            if eff_style == 'minimal' or alpha_byte == 0 and stroke_rgba is None:
                for sh_cid in play_shapes:
                    s_idx, _, s_pl = shape_map[sh_cid]
                    rect_tw, _ = _read_swf_rect(s_pl, 2)
                    new_pl = _build_define_shape3_rect(sh_cid, rect_tw)
                    out_tags[s_idx] = (32, new_pl)
            else:
                for k, sh_cid in enumerate(play_shapes):
                    s_idx, _, s_pl = shape_map[sh_cid]
                    rect_tw, _ = _read_swf_rect(s_pl, 2)
                    p_rgb = _lighten_rgb(play_rgb, 0.16) if k >= 2 else play_rgb
                    p_alpha = min(255, alpha_byte + 20) if k >= 2 else alpha_byte
                    new_pl = _build_define_shape3_rect(
                        sh_cid,
                        rect_tw,
                        fill_rgba=(p_rgb[0], p_rgb[1], p_rgb[2], p_alpha),
                        stroke_rgba=stroke_rgba,
                        stroke_width_twips=stroke_twips,
                        radius_twips=_radius_for_twips(rect_tw),
                    )
                    out_tags[s_idx] = (32, new_pl)

        # 3b. Обычные кнопки меню (LauncherNavigationGenericButton -> динамический спрайт mcButton + 9-slice)
        gen_cid = _sym_cid('LauncherNavigationGenericButton')
        if gen_cid is not None and gen_cid in sprites and (eff_style != 'minimal') and (alpha_byte > 0 or stroke_rgba is not None):
            gen_idx = next(
                (i for i, (tt, pl) in enumerate(out_tags)
                 if tt == 39 and len(pl) >= 4 and struct.unpack_from('<H', pl, 0)[0] == gen_cid),
                -1,
            )
            if gen_idx >= 0:
                max_cid += 1
                new_btn_shape_id = max_cid
                max_cid += 1
                new_btn_sprite_id = max_cid
                btn_rect_tw = (0, 4000, 0, 640)  # 200x32 px, растягивается через GenericCustomizableButton.Layout
                r_tw = min(300, _radius_for_twips(btn_rect_tw))
                btn_shape_pl = _build_define_shape3_rect(
                    new_btn_shape_id,
                    btn_rect_tw,
                    fill_rgba=(menu_rgb[0], menu_rgb[1], menu_rgb[2], alpha_byte),
                    stroke_rgba=stroke_rgba,
                    stroke_width_twips=stroke_twips,
                    radius_twips=r_tw,
                )
                btn_sprite_pl = (
                    struct.pack('<HH', new_btn_sprite_id, 1)
                    + pack_swf_tag(26, bytes((0x06,)) + struct.pack('<HH', 1, new_btn_shape_id) + b'\x00')
                    + pack_swf_tag(1, b'')
                    + pack_swf_tag(0, b'')
                )
                gx0 = min(max(r_tw + 40, 120), 1600)
                gx1 = 4000 - gx0
                gy0 = min(max(r_tw + 20, 80), 260)
                gy1 = 640 - gy0
                grid_pl = struct.pack('<H', new_btn_sprite_id) + _encode_swf_rect(gx0, gx1, gy0, gy1)

                g_pl = out_tags[gen_idx][1]
                g_sid, g_fc = struct.unpack_from('<HH', g_pl, 0)
                place_mc_btn = pack_swf_tag(
                    26,
                    bytes((0x26,)) + struct.pack('<HH', 1, new_btn_sprite_id) + b'\x00mcButton\x00',
                )
                rebuilt_g = bytearray(struct.pack('<HH', g_sid, g_fc))
                inserted_btn = False
                for stt, spl in _parse_sprite_subtags(g_pl):
                    if stt == 0:
                        continue
                    if stt == 26 and len(spl) >= 3:
                        if not inserted_btn:
                            rebuilt_g.extend(place_mc_btn)
                            inserted_btn = True
                        ba_spl = bytearray(spl)
                        cur_d = struct.unpack_from('<H', ba_spl, 1)[0]
                        struct.pack_into('<H', ba_spl, 1, cur_d + 1)
                        rebuilt_g.extend(pack_swf_tag(stt, bytes(ba_spl)))
                    elif stt == 70 and len(spl) >= 4:
                        if not inserted_btn:
                            rebuilt_g.extend(place_mc_btn)
                            inserted_btn = True
                        ba_spl = bytearray(spl)
                        cur_d = struct.unpack_from('<H', ba_spl, 2)[0]
                        struct.pack_into('<H', ba_spl, 2, cur_d + 1)
                        rebuilt_g.extend(pack_swf_tag(stt, bytes(ba_spl)))
                    else:
                        rebuilt_g.extend(pack_swf_tag(stt, spl))
                if not inserted_btn:
                    rebuilt_g.extend(place_mc_btn)
                rebuilt_g.extend(pack_swf_tag(0, b''))

                out_tags[gen_idx] = (39, bytes(rebuilt_g))
                out_tags.insert(gen_idx, (78, grid_pl))
                out_tags.insert(gen_idx, (39, btn_sprite_pl))
                out_tags.insert(gen_idx, (32, btn_shape_pl))

        # 3c. LauncherNavigationTextButton (только фон mcButton -> mcBg, НЕ трогая общий mcHitArea)
        txt_btn_cid = _sym_cid('LauncherNavigationTextButton')
        if txt_btn_cid is not None and txt_btn_cid in sprites:
            mc_btn_cid = None
            for stt, spl in _parse_sprite_subtags(sprites[txt_btn_cid]):
                if stt == 26 and len(spl) >= 6 and (spl[0] & 0x02) and b'mcButton\x00' in spl[5:]:
                    mc_btn_cid = struct.unpack_from('<H', spl, 3)[0]
                    break
            if mc_btn_cid is not None:
                for sh_cid in _collect_descendant_cids(sprites, mc_btn_cid, shape_ids, max_depth=3):
                    s_idx = next((i for i, (tt, pl) in enumerate(out_tags) if tt in (2, 22, 32, 83) and len(pl) >= 2 and struct.unpack_from('<H', pl, 0)[0] == sh_cid), -1)
                    if s_idx < 0:
                        continue
                    rect_tw, _ = _read_swf_rect(out_tags[s_idx][1], 2)
                    if eff_style == 'minimal':
                        out_tags[s_idx] = (32, _build_define_shape3_rect(sh_cid, rect_tw))
                    else:
                        out_tags[s_idx] = (32, _build_define_shape3_rect(
                            sh_cid,
                            rect_tw,
                            fill_rgba=(menu_rgb[0], menu_rgb[1], menu_rgb[2], alpha_byte),
                            stroke_rgba=stroke_rgba,
                            stroke_width_twips=stroke_twips,
                            radius_twips=_radius_for_twips(rect_tw),
                        ))

        # 3d. Верхние вкладки (9-slice/3-slice слева/центр/справа в LauncherInfoPanelTabButtonBackgroundTheme1)
        tab_theme_cid = _sym_cid('LauncherInfoPanelTabButtonBackgroundTheme1')
        if tab_theme_cid is not None and tab_theme_cid in sprites:
            piece_shapes: List[int] = []
            for stt, spl in _parse_sprite_subtags(sprites[tab_theme_cid]):
                if stt == 26 and len(spl) >= 5 and (spl[0] & 0x02):
                    ch_spr = struct.unpack_from('<H', spl, 3)[0]
                    chs = sorted(_collect_descendant_cids(sprites, ch_spr, shape_ids, max_depth=2))
                    if chs:
                        piece_shapes.append(chs[0])
            tab_stroke_twips = max(44, int(round(stroke_twips * 2.2))) if stroke_twips > 0 else 0
            for piece_i, sh_cid in enumerate(piece_shapes[:3]):
                s_idx = next((i for i, (tt, pl) in enumerate(out_tags) if tt in (2, 22, 32, 83) and len(pl) >= 2 and struct.unpack_from('<H', pl, 0)[0] == sh_cid), -1)
                if s_idx < 0:
                    continue
                rect_tw, _ = _read_swf_rect(out_tags[s_idx][1], 2)
                if eff_style == 'minimal':
                    out_tags[s_idx] = (32, _build_define_shape3_rect(sh_cid, rect_tw))
                else:
                    is_left = (piece_i == 0)
                    is_right = (piece_i == 2)
                    out_tags[s_idx] = (32, _build_define_shape3_rect(
                        sh_cid,
                        rect_tw,
                        fill_rgba=(menu_rgb[0], menu_rgb[1], menu_rgb[2], alpha_byte),
                        stroke_rgba=stroke_rgba,
                        stroke_width_twips=tab_stroke_twips,
                        radius_twips=_radius_for_twips(rect_tw),
                        round_left=is_left,
                        round_right=is_right,
                        stroke_left=is_left,
                        stroke_right=is_right,
                        inset_stroke=True,
                    ))

        if (not hide_fx) and (eff_style != 'pill'):
            for rc in (_sym_cid('LauncherInfoPanelTabButtonShadow'), _sym_cid('LauncherInfoPanelTabButtonShine')):
                for sh_cid in _collect_descendant_cids(sprites, rc, shape_ids):
                    s_idx = next(
                        (i for i, (tt, pl) in enumerate(out_tags)
                         if tt in (2, 22, 32, 83) and len(pl) >= 2 and struct.unpack_from('<H', pl, 0)[0] == sh_cid),
                        -1,
                    )
                    if s_idx < 0:
                        continue
                    rect_tw, _ = _read_swf_rect(out_tags[s_idx][1], 2)
                    out_tags[s_idx] = (32, _build_define_shape3_rect(sh_cid, rect_tw))

        # 3e. Подложка версии игры (VersionInfo -> mcBG)
        ver_cid = _sym_cid('VersionInfo')
        if ver_cid is not None:
            for sh_cid in _collect_descendant_cids(sprites, ver_cid, shape_ids, max_depth=2):
                s_idx = next((i for i, (tt, pl) in enumerate(out_tags) if tt in (2, 22, 32, 83) and len(pl) >= 2 and struct.unpack_from('<H', pl, 0)[0] == sh_cid), -1)
                if s_idx < 0:
                    continue
                rect_tw, _ = _read_swf_rect(out_tags[s_idx][1], 2)
                if eff_style == 'minimal':
                    out_tags[s_idx] = (32, _build_define_shape3_rect(sh_cid, rect_tw))
                else:
                    v_alpha = int(round(alpha_byte * 0.78))
                    out_tags[s_idx] = (32, _build_define_shape3_rect(
                        sh_cid,
                        rect_tw,
                        fill_rgba=(menu_rgb[0], menu_rgb[1], menu_rgb[2], v_alpha),
                        stroke_rgba=stroke_rgba,
                        stroke_width_twips=stroke_twips,
                        radius_twips=min(120, _radius_for_twips(rect_tw)),
                    ))

    return out_tags


def _encode_swf_scale_matrix(scale_x: float, scale_y: float) -> bytes:
    """Кодирует SWF MATRIX только с масштабированием (HasScale=1, 16.16 fixed-point)."""
    sx = int(round(float(scale_x) * 65536.0))
    sy = int(round(float(scale_y) * 65536.0))

    def _signed_bits(v: int) -> int:
        if v >= 0:
            return max(2, v.bit_length() + 1)
        return max(2, ((-v - 1).bit_length()) + 1)

    nbits = max(_signed_bits(sx), _signed_bits(sy))
    nbits = max(2, min(31, nbits))
    mask = (1 << nbits) - 1

    bits: List[int] = [1]  # HasScale = 1
    for i in range(4, -1, -1):
        bits.append((nbits >> i) & 1)
    for v in (sx, sy):
        uv = v & mask
        for i in range(nbits - 1, -1, -1):
            bits.append((uv >> i) & 1)
    bits.append(0)  # HasRotate = 0
    bits.extend((0, 0, 0, 0, 0))  # NTranslateBits = 0

    while len(bits) % 8 != 0:
        bits.append(0)

    out = bytearray()
    for i in range(0, len(bits), 8):
        b = 0
        for j in range(8):
            b = (b << 1) | bits[i + j]
        out.append(b)
    return bytes(out)


def _parse_symbol_class_map(tags: List[Tuple[int, bytes]]) -> Dict[str, int]:
    """Читает карту SymbolClass (tag 76): class_name -> character_id."""
    out: Dict[str, int] = {}
    for tt, pl in tags:
        if tt != 76 or len(pl) < 2:
            continue
        count = struct.unpack_from('<H', pl, 0)[0]
        pos = 2
        n = len(pl)
        for _ in range(count):
            if pos + 2 > n:
                break
            cid = struct.unpack_from('<H', pl, pos)[0]
            pos += 2
            nul = pl.find(b'\x00', pos)
            if nul < 0:
                break
            name = pl[pos:nul].decode('utf-8', errors='replace')
            pos = nul + 1
            out[name] = cid
    return out


def _patch_launcher_bg_sprite_aspect(
    tags: List[Tuple[int, bytes]],
    bg_w: int,
    bg_h: int,
) -> List[Tuple[int, bytes]]:
    """
    Обновляет SWF MATRIX внутри спрайта-обёртки mcImage (в LauncherBackground)
    под реальное соотношение сторон фона (например 21:9 -> ~1706.67x720 вместо 1280x720),
    чтобы Scaleform ImageLoader не добавлял чёрные полосы (letterbox) сверху/снизу.
    """
    if bg_w <= 0 or bg_h <= 0:
        return tags
    img_aspect = float(bg_w) / float(bg_h)
    if abs(img_aspect - (16.0 / 9.0)) <= 0.01:
        return tags

    sym_map = _parse_symbol_class_map(tags)
    launcher_bg_cid = None
    for name, cid in sym_map.items():
        if name.endswith('.LauncherBackground') or name == 'LauncherBackground':
            launcher_bg_cid = cid
            break
    if launcher_bg_cid is None:
        return tags

    sprite_index: Dict[int, int] = {}
    for idx, (tt, pl) in enumerate(tags):
        if tt == 39 and len(pl) >= 4:
            sid = struct.unpack_from('<H', pl, 0)[0]
            sprite_index[sid] = idx

    lbg_tag_idx = sprite_index.get(launcher_bg_cid)
    if lbg_tag_idx is None:
        return tags

    mc_img_cid = None
    for stt, spl in _parse_sprite_subtags(tags[lbg_tag_idx][1]):
        if stt == 26 and len(spl) >= 6:
            flags = spl[0]
            if (flags & 0x02) and (flags & 0x20) and b'mcImage\x00' in spl[5:]:
                mc_img_cid = struct.unpack_from('<H', spl, 3)[0]
                break
    if mc_img_cid is None:
        return tags

    wrapper_tag_idx = sprite_index.get(mc_img_cid)
    if wrapper_tag_idx is None:
        return tags

    wrapper_pl = tags[wrapper_tag_idx][1]
    sprite_id, frame_count = struct.unpack_from('<HH', wrapper_pl, 0)
    subtags = _parse_sprite_subtags(wrapper_pl)
    new_subtags: List[Tuple[int, bytes]] = []
    replaced = False
    for stt, spl in subtags:
        if not replaced and stt == 26 and len(spl) >= 6 and spl[0] == 0x26 and spl.endswith(b'mcImage\x00'):
            depth, char_id = struct.unpack_from('<HH', spl, 1)
            new_matrix = _encode_swf_scale_matrix(7.2 * img_aspect, 7.2)
            new_spl = bytes((0x26,)) + struct.pack('<HH', depth, char_id) + new_matrix + b'mcImage\x00'
            new_subtags.append((stt, new_spl))
            replaced = True
        else:
            new_subtags.append((stt, spl))

    if not replaced:
        return tags

    rebuilt_sprite = bytearray(struct.pack('<HH', sprite_id, frame_count))
    for stt, spl in new_subtags:
        rebuilt_sprite.extend(pack_swf_tag(stt, spl))
    if not new_subtags or new_subtags[-1][0] != 0:
        rebuilt_sprite.extend(pack_swf_tag(0, b''))

    out_tags = list(tags)
    out_tags[wrapper_tag_idx] = (39, bytes(rebuilt_sprite))
    return out_tags


def _code_transform_child(
    mn_child: Optional[int],
    mn_x: Optional[int],
    mn_y: Optional[int],
    mn_sx: Optional[int],
    mn_sy: Optional[int],
    ref_w_bytes: bytes,
    ref_h_bytes: bytes,
    off_x: float = 0.0,
    off_y: float = 0.0,
    scale: float = 1.0,
    multiply_scale: bool = True,
    mn_parent: Optional[int] = None,
) -> bytes:
    """Генерирует AVM2-байткод смещения и масштабирования дочернего объекта (опционально this.parent.child)."""
    if any(x is None for x in (mn_child, mn_x, mn_y, mn_sx, mn_sy)):
        return b''
    has_scale = abs(float(scale) - 1.0) > 0.005
    has_ox = abs(float(off_x)) > 0.001
    has_oy = abs(float(off_y)) > 0.001
    if not (has_scale or has_ox or has_oy):
        return b''

    u_child = _encode_u30(mn_child)
    u_x = _encode_u30(mn_x)
    u_y = _encode_u30(mn_y)
    u_sx = _encode_u30(mn_sx)
    u_sy = _encode_u30(mn_sy)

    if mn_parent is not None:
        u_parent = _encode_u30(mn_parent)
        get_target = _getlocal(0) + b'\x66' + u_parent + b'\x66' + u_child
    else:
        get_target = _getlocal(0) + b'\x66' + u_child

    inner = bytearray()
    if has_scale:
        sc_expr = _push_frac(scale)
        if multiply_scale:
            inner.extend(get_target + get_target + b'\x66' + u_sx + sc_expr + b'\xa2\x61' + u_sx)
            inner.extend(get_target + get_target + b'\x66' + u_sy + sc_expr + b'\xa2\x61' + u_sy)
        else:
            inner.extend(get_target + sc_expr + b'\x61' + u_sx)
            inner.extend(get_target + sc_expr + b'\x61' + u_sy)
    if has_ox:
        inner.extend(get_target + get_target + b'\x66' + u_x + ref_w_bytes + _push_frac(off_x) + b'\xa2\xa0\x61' + u_x)
    if has_oy:
        inner.extend(get_target + get_target + b'\x66' + u_y + ref_h_bytes + _push_frac(off_y) + b'\xa2\xa0\x61' + u_y)

    guarded = _if_block(0x12, get_target, bytes(inner))
    if mn_parent is not None:
        return _if_block(0x12, _getlocal(0) + b'\x66' + _encode_u30(mn_parent), guarded)
    return guarded


def _code_tint_textfield(
    mn_infos: List[Optional[Tuple[int, int, str, str]]],
    field_name: str,
    hex_color: str,
) -> Optional[bytes]:
    """Перекрашивает текстовое поле через ColorTransform(0,0,0,1, R,G,B,0) (обходит CSS styleSheet)."""
    rgb = _parse_hex_rgb(hex_color)
    if rgb is None:
        return None
    mn_field = _find_qname(mn_infos, field_name)
    mn_tr = _find_qname(mn_infos, 'transform')
    mn_ct_prop = _find_qname(mn_infos, 'colorTransform')
    mn_ct_cls = _find_qname(mn_infos, 'ColorTransform', 'flash.geom')
    if any(x is None for x in (mn_field, mn_tr, mn_ct_prop, mn_ct_cls)):
        return None

    r, g, b = rgb
    u_field = _encode_u30(mn_field)
    u_ct_cls = _encode_u30(mn_ct_cls)
    body = (
        _getlocal(0) + b'\x66' + u_field + b'\x66' + _encode_u30(mn_tr)
        + b'\x5d' + u_ct_cls
        + b'\x24\x00\x24\x00\x24\x00\x24\x01'
        + _push_int(r) + _push_int(g) + _push_int(b) + b'\x24\x00'
        + b'\x4a' + u_ct_cls + b'\x08'
        + b'\x61' + _encode_u30(mn_ct_prop)
    )
    return _if_block(0x12, _getlocal(0) + b'\x66' + u_field, body)


def _code_layout_mcbg_cover(
    mn_infos: List[Optional[Tuple[int, int, str, str]]],
    bg_w: int,
    bg_h: int,
    base_local: int,
    opts: Optional[Dict[str, Any]] = None,
) -> Optional[bytes]:
    """
    Генерирует AVM2-байткод для вставки в конец GELauncherMain.LayoutStageElements
    перед финальным returnvoid: равномерно (cover) масштабирует и центрирует
    this.mcBG, а также применяет пользовательские смещения/масштаб для mcNavigation и mcVersionInfo.
    """
    mn_mcbg = _find_qname(mn_infos, 'mcBG')
    mn_x = _find_qname(mn_infos, 'x')
    mn_y = _find_qname(mn_infos, 'y')
    mn_sx = _find_qname(mn_infos, 'scaleX')
    mn_sy = _find_qname(mn_infos, 'scaleY')
    if any(x is None for x in (mn_mcbg, mn_x, mn_y, mn_sx, mn_sy)):
        return None

    if bg_w <= 0 or bg_h <= 0:
        rw, rh = 16, 9
    else:
        g = math.gcd(int(bg_w), int(bg_h))
        rw, rh = max(1, int(bg_w) // g), max(1, int(bg_h) // g)
        if rw > 10000 or rh > 10000:
            rw = max(1, int(round((float(bg_w) / float(bg_h)) * 1000.0)))
            rh = 1000

    u_mcbg = _encode_u30(mn_mcbg)
    u_x = _encode_u30(mn_x)
    u_y = _encode_u30(mn_y)
    u_sx = _encode_u30(mn_sx)
    u_sy = _encode_u30(mn_sy)

    loc_bg_w = base_local
    loc_content_w = base_local + 1
    loc_scale = base_local + 2

    # Вычисляем contentW всегда (нужен и для mcBG, и для позиционирования mcNavigation / mcVersionInfo)
    calc_content_w = (
        # loc_content_w = Number(stageH * (16 / 9))
        _getlocal(2) + b'\x24\x10\x24\x09\xa3\xa2\x75' + _setlocal(loc_content_w)
        # if (stageW < loc_content_w) loc_content_w = Number(stageW)
        + _if_block(
            0x12,
            _getlocal(1) + _getlocal(loc_content_w) + b'\xad',
            _getlocal(1) + b'\x75' + _setlocal(loc_content_w),
        )
    )

    calc_dims = (
        # loc_bg_w = Number(stageH * (rw / rh))
        _getlocal(2) + _push_int(rw) + _push_int(rh) + b'\xa3\xa2\x75' + _setlocal(loc_bg_w)
    )

    then_cover = (
        _getlocal(1) + _getlocal(loc_bg_w) + b'\xa3\x75' + _setlocal(loc_scale)
        + _getlocal(0) + b'\x66' + u_mcbg + _getlocal(loc_scale) + b'\x61' + u_sx
        + _getlocal(0) + b'\x66' + u_mcbg + _getlocal(loc_scale) + b'\x61' + u_sy
        + _getlocal(0) + b'\x66' + u_mcbg
        + _getlocal(loc_content_w) + b'\x24\x01' + _getlocal(loc_scale) + b'\xa1\xa2\x24\x02\xa3'
        + b'\x61' + u_x
        + _getlocal(0) + b'\x66' + u_mcbg
        + _getlocal(2) + b'\x24\x01' + _getlocal(loc_scale) + b'\xa1\xa2\x24\x02\xa3'
        + b'\x61' + u_y
    )

    else_reset = (
        _getlocal(0) + b'\x66' + u_mcbg + b'\x24\x01\x61' + u_sx
        + _getlocal(0) + b'\x66' + u_mcbg + b'\x24\x01\x61' + u_sy
        + _getlocal(0) + b'\x66' + u_mcbg + b'\x24\x00\x61' + u_x
        + _getlocal(0) + b'\x66' + u_mcbg + b'\x24\x00\x61' + u_y
    )

    scale_guard = _if_block(
        0x12,
        _getlocal(loc_bg_w) + b'\x24\x00\xaf',
        _if_else_block(0x12, _getlocal(1) + _getlocal(loc_bg_w) + b'\xaf', then_cover, else_reset),
    )

    out = bytearray(calc_content_w)
    out.extend(_if_block(0x12, _getlocal(0) + b'\x66' + u_mcbg, calc_dims + scale_guard))

    if opts:
        nav_tr = _code_transform_child(
            _find_qname(mn_infos, 'mcNavigation'),
            mn_x, mn_y, mn_sx, mn_sy,
            _getlocal(loc_content_w), _getlocal(2),
            off_x=float(opts.get('nav_offset_x', 0.0)),
            off_y=float(opts.get('nav_offset_y', 0.0)),
            scale=float(opts.get('nav_scale', 1.0)),
            multiply_scale=True,
        )
        out.extend(nav_tr)

        if not opts.get('hide_version'):
            ver_tr = _code_transform_child(
                _find_qname(mn_infos, 'mcVersionInfo'),
                mn_x, mn_y, mn_sx, mn_sy,
                _getlocal(loc_content_w), _getlocal(2),
                off_x=float(opts.get('version_offset_x', 0.0)),
                off_y=float(opts.get('version_offset_y', 0.0)),
                scale=float(opts.get('version_scale', 1.0)),
                multiply_scale=False,
            )
            out.extend(ver_tr)

    return bytes(out)


def _build_patch_map(
    opts: Dict[str, Any],
    parsed: Dict[str, Any],
    bg_width: int = 1920,
    bg_height: int = 1080,
) -> Dict[Tuple[str, str], Tuple[str, bytes, int, int]]:
    mn_infos = parsed['mn_infos']
    mn_vis = _find_qname(mn_infos, 'visible')
    mn_alpha = _find_qname(mn_infos, 'alpha')
    mn_me = _find_qname(mn_infos, 'mouseEnabled')
    mn_mc = _find_qname(mn_infos, 'mouseChildren')
    mn_x = _find_qname(mn_infos, 'x')
    mn_y = _find_qname(mn_infos, 'y')
    mn_sx = _find_qname(mn_infos, 'scaleX')
    mn_sy = _find_qname(mn_infos, 'scaleY')
    mn_layout_api = _find_qname(mn_infos, 'LayoutAPI', 'olympus.gamepad')
    mn_stage_w = _find_qname(mn_infos, 'StageWidth')
    mn_stage_h = _find_qname(mn_infos, 'StageHeight')

    patches: Dict[Tuple[str, str], Tuple[str, bytes, int, int]] = {}

    def put(cls_name: str, m_name: str, mode: str, code: bytes, min_stack: int = 3, min_locals: int = 0) -> None:
        patches[(cls_name, m_name)] = (mode, code, min_stack, min_locals)

    # Полноэкранное cover-масштабирование this.mcBG + позиционирование mcNavigation / mcVersionInfo
    layout_mid = parsed['class_methods'].get(('GELauncherMain', 'LayoutStageElements'))
    base_local = 12
    if layout_mid is not None:
        for rec in parsed['body_records']:
            if rec['mid'] == layout_mid:
                base_local = max(int(rec['local_cnt']), 3)
                break
    cover_code = _code_layout_mcbg_cover(mn_infos, bg_width, bg_height, base_local, opts=opts)
    if cover_code:
        put('GELauncherMain', 'LayoutStageElements', 'append_before_return', cover_code, 6, base_local + 3)

    # Позиция и масштаб портрета семьи (mcHeroImage внутри LauncherMainInfoScrollableView)
    if not opts.get('hide_hero'):
        hero_tr = _code_transform_child(
            _find_qname(mn_infos, 'mcHeroImage'),
            mn_x, mn_y, mn_sx, mn_sy,
            _getlocal(1), _getlocal(2),
            off_x=float(opts.get('hero_offset_x', 0.0)),
            off_y=float(opts.get('hero_offset_y', 0.0)),
            scale=float(opts.get('hero_scale', 1.0)),
            multiply_scale=True,
        )
        if hero_tr:
            put('LauncherMainInfoScrollableView', 'SetSize', 'append_before_return', hero_tr, 6, 0)

    # Перекраска текста версии и профиля через ColorTransform (после установки стилей)
    if not opts.get('hide_version') and opts.get('version_text_color'):
        ver_tint = _code_tint_textfield(mn_infos, 'txtLabel', str(opts['version_text_color']))
        if ver_tint:
            put('VersionInfo', 'SetStyle', 'append_before_return', ver_tint, 12, 0)

    if not opts.get('hide_profile') and opts.get('profile_text_color'):
        prof_tint = _code_tint_textfield(mn_infos, 'txtField', str(opts['profile_text_color']))
        if prof_tint:
            put('LauncherProfilePane', 'FormatText', 'append_before_return', prof_tint, 12, 0)

    # Позиция и масштаб верхних вкладок в FitButtonsClipToArea (идемпотентно при каждом пересчёте)
    tabs_ox = float(opts.get('tabs_offset_x', 0.0))
    tabs_oy = float(opts.get('tabs_offset_y', 0.0))
    tabs_sc = float(opts.get('tabs_scale', 1.0))
    tabs_moved = abs(tabs_ox) > 0.001 or abs(tabs_oy) > 0.001
    tabs_scaled = abs(tabs_sc - 1.0) > 0.005
    if not opts.get('hide_top_tabs') and (tabs_moved or tabs_scaled) and mn_layout_api and mn_stage_w and mn_stage_h:
        fit_mid = parsed['class_methods'].get(('LauncherInfoPanel', 'FitButtonsClipToArea'))
        fit_base_local = 6
        if fit_mid is not None:
            for rec in parsed['body_records']:
                if rec['mid'] == fit_mid:
                    fit_base_local = max(int(rec['local_cnt']), 2)
                    break
        loc_cw = fit_base_local
        loc_sh = fit_base_local + 1
        ref_w_expr = b'\x60' + _encode_u30(mn_layout_api) + b'\x66' + _encode_u30(mn_stage_w)
        ref_h_expr = b'\x60' + _encode_u30(mn_layout_api) + b'\x66' + _encode_u30(mn_stage_h)
        calc_cw = (
            ref_h_expr + b'\x75' + _setlocal(loc_sh)
            + _getlocal(loc_sh) + b'\x24\x10\x24\x09\xa3\xa2\x75' + _setlocal(loc_cw)
            + _if_block(
                0x12,
                ref_w_expr + _getlocal(loc_cw) + b'\xad',
                ref_w_expr + b'\x75' + _setlocal(loc_cw),
            )
        )
        tabs_tr = _code_transform_child(
            _find_qname(mn_infos, 'mcButtonContainer'),
            mn_x, mn_y, mn_sx, mn_sy,
            _getlocal(loc_cw), _getlocal(loc_sh),
            off_x=tabs_ox, off_y=tabs_oy, scale=tabs_sc,
            multiply_scale=True,
        )
        if tabs_tr:
            put('LauncherInfoPanel', 'FitButtonsClipToArea', 'append_before_return', calc_cw + tabs_tr, 6, fit_base_local + 2)

    # Позиция и масштаб панели профиля (mcProfileContainer), скрытие mcDivider и управление логотипом mcLogo в LauncherInfoPanel.SetSize
    prof_ox = float(opts.get('profile_offset_x', 0.0))
    prof_oy = float(opts.get('profile_offset_y', 0.0))
    prof_sc = float(opts.get('profile_scale', 1.0))
    prof_changed = (not opts.get('hide_profile')) and (
        abs(prof_ox) > 0.001 or abs(prof_oy) > 0.001 or abs(prof_sc - 1.0) > 0.005
    )
    need_hide_div = (not opts.get('hide_top_tabs')) and (tabs_moved or tabs_scaled) and (mn_vis is not None)

    logo_hide = bool(opts.get('hide_logo'))
    logo_ox = float(opts.get('logo_offset_x', 0.0))
    logo_oy = float(opts.get('logo_offset_y', 0.0))
    logo_sc = float(opts.get('logo_scale', 1.0))
    logo_col = str(opts.get('logo_color') or '')
    logo_moved_or_scaled = (not logo_hide) and (
        abs(logo_ox) > 0.001 or abs(logo_oy) > 0.001 or abs(logo_sc - 1.0) > 0.005
    )
    logo_tinted = (not logo_hide) and bool(logo_col)

    if prof_changed or need_hide_div or logo_hide or logo_moved_or_scaled or logo_tinted:
        info_set_parts = bytearray()
        if prof_changed:
            prof_tr = _code_transform_child(
                _find_qname(mn_infos, 'mcProfileContainer'),
                mn_x, mn_y, mn_sx, mn_sy,
                _getlocal(1), _getlocal(2),
                off_x=prof_ox, off_y=prof_oy, scale=prof_sc,
                multiply_scale=True,
            )
            info_set_parts.extend(prof_tr)
        if need_hide_div:
            mn_div = _find_qname(mn_infos, 'mcDivider')
            if mn_div is not None and mn_vis is not None:
                u_div = _encode_u30(mn_div)
                info_set_parts.extend(_if_block(
                    0x12,
                    _getlocal(0) + b'\x66' + u_div,
                    _getlocal(0) + b'\x66' + u_div + b'\x27\x61' + _encode_u30(mn_vis),
                ))
        if logo_hide:
            mn_logo = _find_qname(mn_infos, 'mcLogo')
            if mn_logo is not None and mn_vis is not None:
                u_logo = _encode_u30(mn_logo)
                hide_logo_inner = bytearray(_getlocal(0) + b'\x66' + u_logo + b'\x27\x61' + _encode_u30(mn_vis))
                if mn_alpha is not None:
                    hide_logo_inner.extend(_getlocal(0) + b'\x66' + u_logo + b'\x24\x00\x61' + _encode_u30(mn_alpha))
                info_set_parts.extend(_if_block(0x12, _getlocal(0) + b'\x66' + u_logo, bytes(hide_logo_inner)))
        else:
            if logo_moved_or_scaled:
                logo_tr = _code_transform_child(
                    _find_qname(mn_infos, 'mcLogo'),
                    mn_x, mn_y, mn_sx, mn_sy,
                    _getlocal(1), _getlocal(2),
                    off_x=logo_ox, off_y=logo_oy, scale=logo_sc,
                    multiply_scale=True,
                )
                info_set_parts.extend(logo_tr)
            if logo_tinted:
                logo_tint = _code_tint_textfield(mn_infos, 'mcLogo', logo_col)
                if logo_tint:
                    info_set_parts.extend(logo_tint)
        if info_set_parts:
            min_set_stack = 12 if logo_tinted else 6
            put('LauncherInfoPanel', 'SetSize', 'append_before_return', bytes(info_set_parts), min_set_stack, 0)

    if opts.get('hide_news_ads'):
        put(
            'LauncherMainInfoScrollableView',
            'Initialize',
            'replace',
            _code_hide_children([(_find_qname(mn_infos, 'mcMessageCarousel'), mn_vis, mn_alpha, mn_me, mn_mc)]),
        )
        put('EngagementCarousel', 'Initialize', 'replace', _code_hide_self(mn_vis, mn_alpha, mn_me, mn_mc))
        for m in ('Show', 'ShowLayoutPage', 'FadeIn', 'HandleCarouselPagesCreated'):
            put('EngagementCarousel', m, 'replace', _code_hide_self(mn_vis, mn_alpha))
        put('EngagementCarousel', 'SetupAndStartTimerAutoScroll', 'replace', _code_return_void())
        for m in ('CreateLayouts', 'CreateDefaultMessagePane', 'ShowCurrentMessagePanes'):
            put('EngagementLayoutCarousel', m, 'replace', _code_return_void())
        for m in ('Initialize', 'RequestData', 'OnDataResponse', 'OnShow'):
            put('LauncherNewsPanel', m, 'replace', _code_hide_self(mn_vis, mn_alpha))

    if opts.get('hide_popups'):
        for m in ('DoesInterstitialExist', 'ShowDialog', 'ShowDialogById', 'ShowDialogInternal', 'ShowDialogItem'):
            put('LauncherInterstitial', m, 'replace', _code_return_false())
        for m in ('RequestData', 'RequestDataResponse'):
            put('LauncherInterstitial', m, 'replace', _code_return_void())
        put(
            'GELauncherMain',
            'ShowFSI',
            'replace',
            _code_call_this_void([
                _find_qname(mn_infos, 'RemoveInterstitialTimeoutTimer', 'GELauncherMain'),
                _find_qname(mn_infos, 'OnFSIFinished', 'GELauncherMain'),
            ]),
        )
        put(
            'GELauncherMain',
            'ShowLiveEvent',
            'replace',
            _code_call_this_void([_find_qname(mn_infos, 'HandleLiveEventClosed', 'GELauncherMain')]),
        )
        put(
            'GELauncherMain',
            'ShowInterstitial',
            'replace',
            _code_call_this_void([
                _find_qname(mn_infos, 'RemoveInterstitialTimeoutTimer', 'GELauncherMain'),
                _find_qname(mn_infos, 'OnInterstitialFinished', 'GELauncherMain'),
            ]),
        )
        for m in ('HandleShowFSI', 'ShowTrialCelebrations', 'ShowChallenges'):
            put('GELauncherMain', m, 'replace', _code_return_void())
        put('CDSWelcomeDialog', 'static:ShowDialog', 'replace', _code_return_false())

    if opts.get('hide_promo_badges'):
        # Не патчим SetupFreeTrial: его ветка else скрывает BUTTON_NAME_FREETRIAL со сцены
        put('LauncherNavigation', 'ShouldShowTryGameTrialButton', 'replace', _code_return_false())
        put('LauncherInfoPanel', 'ApplyButtonAffordances', 'replace', _code_return_void())
        put('LauncherInfoPanel', 'ShowOptionButtonAlert', 'prepend', b'\x27\xd5')
        put(
            'LauncherInfoPanel',
            'FadeInVCWallet',
            'replace',
            _code_hide_children([(_find_qname(mn_infos, 'mVCWallet', 'LauncherInfoPanel'), mn_vis, mn_alpha, None, None)]),
        )

    if opts.get('hide_hero'):
        for m in ('LoadImage', 'FadeIn', 'OnShow'):
            put('LauncherHeroImage', m, 'replace', _code_hide_self(mn_vis, mn_alpha))

    if opts.get('hide_top_tabs'):
        # Не патчим CreateButtons, чтобы SetStartPage() корректно инициализировал страницу
        put(
            'LauncherInfoPanel',
            'PositionButtons',
            'replace',
            _code_hide_children([
                (_find_qname(mn_infos, 'mcButtonContainer'), mn_vis, mn_alpha, mn_me, mn_mc),
                (_find_qname(mn_infos, 'mcDivider'), mn_vis, None, None, None),
            ]),
        )
        put('LauncherInfoPanel', 'FitButtonsClipToArea', 'replace', _code_return_void())

    if opts.get('hide_profile'):
        # Не патчим LayoutPlayerProfileContainer, чтобы сохранились кнопки Опций и Загрузок
        for m in ('SetText', 'FormatText'):
            put('LauncherProfilePane', m, 'replace', _code_hide_self(mn_vis, mn_alpha))

    if opts.get('hide_version'):
        for m in ('SetVersionText', 'FadeIn', 'Initialize'):
            put('VersionInfo', m, 'replace', _code_hide_self(mn_vis, mn_alpha))

    return patches


def patch_main_menu_gfx(
    raw_gfx: bytes,
    options: Optional[Dict[str, Any]] = None,
    bg_width: int = 1920,
    bg_height: int = 1080,
) -> bytes:
    """
    Патчит ванильный GameEntryLauncher.gfx:
    1) Отключает онлайн-перекрытие фонов EA ('0x8315e2f3135f835b' -> '0x0000000000000000'),
       чтобы всегда отображался наш локальный MAIN_MENU_BG_KEY (0xB9BF2DB2BE0BB5F3).
    2) Масштабирует фон в режиме cover на весь Stage через GELauncherMain.LayoutStageElements
       и подстраивает пропорции спрайта mcImage в LauncherBackground под 21:9/любой формат.
    3) Применяет выбранные настройки видимости элементов меню (реклама, поп-апы, семья, вкладки...).
    """
    opts = _normalize_layout_options(options)
    header_prefix, tags = parse_gfx_tags(raw_gfx)

    abc_idx = -1
    for i, (tt, pl) in enumerate(tags):
        if tt == 82 and b'LauncherInfoPanelBackgroundManager' in pl:
            abc_idx = i
            break
    if abc_idx < 0:
        raise ValueError('В GameEntryLauncher.gfx не найден основной блок DoABC.')

    abc_ba = bytearray(tags[abc_idx][1])

    # 1. Фиксированная 18-байтовая подмена ID онлайн-параметра фона
    old_main_param = b'0x8315e2f3135f835b'
    new_zero_param = b'0x0000000000000000'
    if old_main_param not in abc_ba:
        raise ValueError('Не найдена константа FEATURE_PARAMETER_MAIN_MENU_BACKGROUND в UI.package.')
    abc_ba = abc_ba.replace(old_main_param, new_zero_param)

    if opts.get('apply_to_store'):
        abc_ba = abc_ba.replace(b'0xc940e39fcf5927de', new_zero_param)
        abc_ba = abc_ba.replace(b'0x855f9f4c12d139de', b'0xb9bf2db2be0bb5f3')

    abc_bytes = bytes(abc_ba)
    parsed = _parse_abc_for_patching(abc_bytes)
    patch_by_name = _build_patch_map(opts, parsed, bg_width=bg_width, bg_height=bg_height)
    cm = parsed['class_methods']
    param_cnts = parsed['method_param_counts']

    patch_by_mid: Dict[int, Tuple[str, bytes, int, int]] = {}
    for (cls_name, m_name), patch_spec in patch_by_name.items():
        mid = cm.get((cls_name, m_name))
        if mid is not None:
            patch_by_mid[mid] = patch_spec

    if patch_by_mid:
        out_abc = bytearray(abc_bytes[:parsed['bodies_pos']])
        recs = parsed['body_records']
        out_abc.extend(_encode_u30(len(recs)))
        for rec in recs:
            mid = rec['mid']
            if mid in patch_by_mid:
                mode, patch_bytes, min_stack, min_locals = patch_by_mid[mid]
                if mode == 'prepend':
                    if int(rec['exc_cnt']) > 0:
                        raise RuntimeError(f'Prepend patch unsupported when exc_cnt > 0 (mid={mid}).')
                    new_code = patch_bytes + rec['code']
                    trailer = rec['post_code']
                elif mode == 'append_before_return':
                    if int(rec['exc_cnt']) > 0 or not rec['code'].endswith(b'\x47'):
                        raise RuntimeError(f'Append-before-return patch unsupported (mid={mid}).')
                    new_code = rec['code'][:-1] + patch_bytes + b'\x47'
                    trailer = rec['post_code']
                else:
                    new_code = patch_bytes
                    trailer = _encode_u30(0) + _encode_u30(0)
                pc = param_cnts[mid] if mid < len(param_cnts) else 0
                safe_stack = max(int(rec['max_stack']), int(min_stack))
                safe_locals = max(int(rec['local_cnt']), pc + 1, int(min_locals))
                init_sc = int(rec['init_sc'])
                max_sc = max(int(rec['max_sc']), init_sc + 1)
                out_abc.extend(_encode_u30(mid))
                out_abc.extend(_encode_u30(safe_stack))
                out_abc.extend(_encode_u30(safe_locals))
                out_abc.extend(_encode_u30(init_sc))
                out_abc.extend(_encode_u30(max_sc))
                out_abc.extend(_encode_u30(len(new_code)))
                out_abc.extend(new_code)
                out_abc.extend(trailer)
            else:
                out_abc.extend(abc_bytes[rec['start']:rec['end']])
        out_abc.extend(abc_bytes[parsed['trailer_pos']:])
        abc_bytes = bytes(out_abc)

        # Самопроверка структуры ABC после патча
        verify = _parse_abc_for_patching(abc_bytes)
        if len(verify['body_records']) != len(parsed['body_records']):
            raise RuntimeError('Ошибка проверки целостности ABC после патчинга.')

    new_tags = list(tags)
    new_tags[abc_idx] = (82, abc_bytes)
    new_tags = _patch_launcher_bg_sprite_aspect(new_tags, bg_width, bg_height)
    new_tags = _patch_swf_texts_and_buttons(new_tags, opts)
    return rebuild_gfx(header_prefix, new_tags)


# ---------------------------------------------------------------------------
# Multi-resource DBPF Writer & Template Discovery
# ---------------------------------------------------------------------------

def write_multi_resource_dbpf(
    out_path: str,
    resources: List[Tuple[ResourceKey, bytes]],
    compress: bool = True,
) -> None:
    """Атомарно записывает валидный DBPF 2.1 .package с несколькими ресурсами."""
    out_dir = os.path.dirname(os.path.abspath(out_path))
    os.makedirs(out_dir, exist_ok=True)
    tmp_path = out_path + '.tmp'

    count = len(resources)
    index_size = 4 + count * 32

    prepared: List[Tuple[ResourceKey, bytes, int, int]] = []
    for key, raw_bytes in resources:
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
        prepared.append((key, payload, len(raw_bytes), comp_flag))

    with open(tmp_path, 'wb') as f:
        f.write(b'DBPF')
        f.write(struct.pack('<II', 2, 1))
        f.write(b'\x00' * 24)
        f.write(struct.pack('<I', count))
        f.write(b'\x00' * 4)
        f.write(struct.pack('<I', index_size))
        f.write(b'\x00' * 12)
        f.write(struct.pack('<I', 3))
        f.write(struct.pack('<I', 0))
        f.write(b'\x00' * 28)
        assert f.tell() == 96

        index_entries: List[Tuple[ResourceKey, int, int, int, int]] = []
        for key, payload, mem_size, comp_flag in prepared:
            data_offset = f.tell()
            f.write(payload)
            index_entries.append((key, data_offset, len(payload), mem_size, comp_flag))

        idx_pos = f.tell()
        f.write(struct.pack('<I', 0))  # indexFlags = 0
        for key, data_offset, disk_size, mem_size, comp_flag in index_entries:
            f.write(struct.pack(
                '<IIIIIIII',
                key.type,
                key.group,
                (key.instance >> 32) & 0xFFFFFFFF,
                key.instance & 0xFFFFFFFF,
                data_offset,
                disk_size | 0x80000000,
                mem_size,
                comp_flag | (1 << 16),
            ))
        f.seek(64)
        f.write(struct.pack('<I', idx_pos))

    verify_pkg = Package(tmp_path)
    for key, _ in resources:
        if verify_pkg.get_entry(key) is None:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            raise RuntimeError('Ошибка проверки созданного DBPF-пакета.')

    os.replace(tmp_path, out_path)
    invalidate_cache(out_path)


def find_vanilla_main_menu_gfx(game_dir: Optional[str] = None) -> bytes:
    """Извлекает свежий ванильный GameEntryLauncher.gfx из UI.package установленной игры."""
    for ui_pkg_path in _iter_ui_package_candidates(game_dir):
        try:
            pkg = Package(ui_pkg_path)
            entry = pkg.get_entry(MAIN_MENU_GFX_KEY)
            if entry is not None:
                return pkg.read(entry)
        except Exception:
            continue
    raise MainMenuTemplateNotFoundError(
        'Не найден ванильный GameEntryLauncher.gfx в UI.package игры. Укажите папку установленной игры в настройках.'
    )


def has_vanilla_template(game_dir: Optional[str] = None) -> bool:
    cache_key = str(game_dir or '')
    now = time.time()
    with _TEMPLATE_AVAIL_LOCK:
        cached = _TEMPLATE_AVAIL_CACHE.get(cache_key)
        if cached and (now - cached[0]) < 15.0:
            return cached[1]
    ok = False
    for ui_pkg_path in _iter_ui_package_candidates(game_dir):
        try:
            pkg = Package(ui_pkg_path)
            if pkg.get_entry(MAIN_MENU_GFX_KEY) is not None:
                ok = True
                break
        except Exception:
            continue
    with _TEMPLATE_AVAIL_LOCK:
        _TEMPLATE_AVAIL_CACHE[cache_key] = (now, ok)
    return ok


# ---------------------------------------------------------------------------
# Previews, Inspection, Scanning & Library Operations
# ---------------------------------------------------------------------------

def _extract_bg_image_from_package(pkg_path: str) -> Tuple[Optional[Image.Image], str, Optional[Dict[str, Any]]]:
    """Извлекает фоновую картинку и метаданные (если есть) из пакета главного экрана."""
    pkg = Package(pkg_path)
    meta: Optional[Dict[str, Any]] = None
    meta_entry = pkg.get_entry(MAIN_MENU_META_KEY)
    if meta_entry is not None:
        try:
            meta = json.loads(pkg.read(meta_entry).decode('utf-8'))
        except Exception:
            meta = None

    bg_entry = pkg.get_entry(MAIN_MENU_BG_KEY)
    if bg_entry is None:
        fn_inst = _extract_filename_hex_instance(pkg_path)
        if fn_inst is not None:
            bg_entry = pkg.get_entry(ResourceKey(DDS_TYPE, 0x00000000, fn_inst))

    if bg_entry is not None:
        raw_dds = pkg.read(bg_entry)
        arr = decode_dds(raw_dds)
        if arr is not None:
            im = Image.fromarray(arr, 'RGBA').convert('RGB')
            return im, 'dds', meta

    # Проверка: вдруг это GFX-мод без отдельного 0xB9BF2DB2BE0BB5F3 (напр. SimMattically BASE)
    gfx_entry = pkg.get_entry(MAIN_MENU_GFX_KEY)
    if gfx_entry is not None:
        return None, 'base_gfx', meta

    return None, 'none', meta


def _cache_key_for_file(pkg_path: str) -> Tuple[str, int, int]:
    st = os.stat(pkg_path)
    mtime_ns = int(getattr(st, 'st_mtime_ns', int(st.st_mtime * 1e9)))
    fsize = int(st.st_size)
    digest = f"{_norm_abs(pkg_path)}:{mtime_ns}:{fsize}"
    import hashlib
    return hashlib.sha1(digest.encode('utf-8')).hexdigest(), mtime_ns, fsize


def get_preview_image_path(pkg_path: str, full: bool = False) -> Tuple[Optional[str], int, int]:
    """Возвращает путь к кэшированному превью (.webp / .png для full) и исходные размеры (w, h)."""
    os.makedirs(PREVIEW_CACHE_DIR, exist_ok=True)
    hkey, _, _ = _cache_key_for_file(pkg_path)
    ext = 'png' if full else 'webp'
    cache_file = os.path.join(PREVIEW_CACHE_DIR, f"{hkey}_{'full' if full else 'thumb'}.{ext}")
    if os.path.isfile(cache_file):
        try:
            with Image.open(cache_file) as im:
                return cache_file, im.width, im.height
        except Exception:
            pass

    img, _, _ = _extract_bg_image_from_package(pkg_path)
    if img is None:
        return None, 0, 0

    src_w, src_h = img.size
    tmp = cache_file + f'.tmp.{ext}'
    if full:
        img.save(tmp, format='PNG', compress_level=3)
    else:
        thumb = img
        if src_w > 640:
            th = max(1, int(round(src_h * (640.0 / src_w))))
            thumb = img.resize((640, th), Image.Resampling.LANCZOS)
        thumb.save(tmp, format='WEBP', quality=86, method=4)
    os.replace(tmp, cache_file)
    return cache_file, src_w, src_h


def inspect_main_menu_screen(
    pkg_path: str,
    is_active: bool = False,
    favorites: Optional[Set[str]] = None,
    force: bool = False,
) -> Dict[str, Any]:
    """Собирает метаданные и подготавливает миниатюру для карточки главного экрана."""
    global _DISK_CACHE_DIRTY
    _ensure_disk_cache_loaded()

    st = os.stat(pkg_path)
    mtime_ns = int(getattr(st, 'st_mtime_ns', int(st.st_mtime * 1e9)))
    fsize = int(st.st_size)
    c_key = _norm_abs(pkg_path)

    cached_meta = None
    if not force:
        with _META_CACHE_LOCK:
            cm = _META_CACHE.get(c_key)
            if cm and cm[0] == mtime_ns and cm[1] == fsize:
                cached_meta = dict(cm[2])

    if cached_meta is None:
        kind = _classify_package_from_dbpf(pkg_path)
        meta_obj: Optional[Dict[str, Any]] = None
        img_w = 0
        img_h = 0
        has_preview = False

        try:
            pkg = Package(pkg_path)
            me = pkg.get_entry(MAIN_MENU_META_KEY)
            if me is not None:
                try:
                    meta_obj = json.loads(pkg.read(me).decode('utf-8'))
                except Exception:
                    meta_obj = None
        except Exception:
            pass

        if kind in ('standalone', 'bg_dds'):
            try:
                thumb_p, tw, th = get_preview_image_path(pkg_path, full=False)
                if thumb_p and os.path.isfile(thumb_p):
                    has_preview = True
                    # Для точного разрешения читаем заголовок DDS из пакета
                    pkg = Package(pkg_path)
                    bg_entry = pkg.get_entry(MAIN_MENU_BG_KEY)
                    if bg_entry is None:
                        fn_inst = _extract_filename_hex_instance(pkg_path)
                        if fn_inst is not None:
                            bg_entry = pkg.get_entry(ResourceKey(DDS_TYPE, 0x00000000, fn_inst))
                    if bg_entry is not None:
                        raw_dds = pkg.read(bg_entry)
                        if len(raw_dds) >= 20 and raw_dds[:4] == b'DDS ':
                            img_h, img_w = struct.unpack_from('<II', raw_dds, 12)
                    if img_w <= 0:
                        img_w, img_h = tw, th
            except Exception:
                pass

        aspect = ''
        if img_w > 0 and img_h > 0:
            aspect = '21:9' if (img_w / float(img_h)) > 2.05 else '16:9'
        elif isinstance(meta_obj, dict) and meta_obj.get('aspect'):
            aspect = str(meta_obj.get('aspect'))

        is_zs = isinstance(meta_obj, dict) and meta_obj.get('generator') == 'ZS_SIMS4_Viewer'
        options = dict(meta_obj.get('options') or {}) if isinstance(meta_obj, dict) else {}

        cached_meta = {
            'kind': kind or 'standalone',
            'width': int(img_w),
            'height': int(img_h),
            'aspect': aspect,
            'hasPreview': has_preview,
            'isZsCreated': is_zs,
            'options': options,
            'size': fsize,
            'sizeFormatted': _format_size(fsize),
        }
        with _META_CACHE_LOCK:
            _META_CACHE[c_key] = (mtime_ns, fsize, dict(cached_meta))
        _DISK_CACHE_DIRTY = True

    bn = os.path.basename(pkg_path)
    stem = os.path.splitext(bn)[0]
    fav_set = favorites or set()
    is_fav = (bn.lower() in fav_set) or (stem.lower() in fav_set)

    out = dict(cached_meta)
    out.update({
        'name': bn,
        'displayName': stem,
        'path': os.path.normpath(pkg_path),
        'mtime': st.st_mtime,
        'fileSize': fsize,
        'isActive': bool(is_active),
        'isFavorite': bool(is_fav),
    })
    return out


def _collect_package_entries(folder_dir: str) -> List[Tuple[str, int, int]]:
    out: List[Tuple[str, int, int]] = []
    if not folder_dir or not os.path.isdir(folder_dir):
        return out
    for root, _, files in os.walk(folder_dir):
        for fn in files:
            if not fn.lower().endswith('.package'):
                continue
            fp = os.path.join(root, fn)
            try:
                st = os.stat(fp)
                mtime_ns = int(getattr(st, 'st_mtime_ns', int(st.st_mtime * 1e9)))
                out.append((fp, mtime_ns, int(st.st_size)))
            except OSError:
                continue
    return out


def _apply_favorites_and_sort(
    items: List[Dict[str, Any]],
    favorites: Optional[Set[str]],
) -> List[Dict[str, Any]]:
    fav_set = favorites or set()
    out: List[Dict[str, Any]] = []
    for it in items:
        copied = dict(it)
        bn = str(copied.get('name') or '').lower()
        stem = str(copied.get('displayName') or '').lower()
        copied['isFavorite'] = (bn in fav_set) or (stem in fav_set)
        out.append(copied)
    out.sort(key=lambda x: (not x['isFavorite'], (x.get('displayName') or '').lower()))
    return out


def scan_folder_main_menu_screens(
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

    pkg_entries = _collect_package_entries(folder_dir)
    sig_tuple = tuple(sorted((os.path.normcase(os.path.normpath(p)), mt, sz) for p, mt, sz in pkg_entries))
    snap_key = f"{'1' if is_active else '0'}:{_norm_abs(folder_dir)}"

    if not force:
        with _FOLDER_SNAPSHOT_LOCK:
            snap = _FOLDER_SNAPSHOT_CACHE.get(snap_key)
            if snap and snap[0] == sig_tuple:
                if progress_phase:
                    set_scan_progress(
                        phase=progress_phase,
                        processed=len(pkg_entries),
                        total=len(pkg_entries),
                        percent=pct_end,
                        currentFile='',
                        foundCount=len(snap[1]),
                    )
                return _apply_favorites_and_sort(snap[1], favorites)

    candidates: List[str] = []
    total = len(pkg_entries)
    detect_end = pct_start + max(1, int((pct_end - pct_start) * 0.45))

    if progress_phase:
        set_scan_progress(
            phase=progress_phase,
            processed=0,
            total=total,
            percent=pct_start,
            currentFile='',
        )

    for idx, (fp, mt, sz) in enumerate(pkg_entries, 1):
        if progress_phase and (idx == 1 or idx == total or idx % 20 == 0):
            pct = pct_start + int((idx / max(1, total)) * (detect_end - pct_start))
            set_scan_progress(
                phase=progress_phase,
                processed=idx,
                total=total,
                percent=min(detect_end, pct),
                currentFile=os.path.basename(fp),
                foundCount=len(candidates),
            )
        if detect_main_menu_package(fp, stat_info=(mt, sz)):
            candidates.append(fp)

    results: List[Dict[str, Any]] = []
    norm_root = os.path.normpath(folder_dir)
    cand_total = len(candidates)

    for idx, fp in enumerate(candidates, 1):
        if progress_phase:
            pct = detect_end + int((idx / max(1, cand_total)) * (pct_end - detect_end))
            set_scan_progress(
                phase='inspecting',
                processed=idx,
                total=cand_total,
                percent=min(pct_end, pct),
                currentFile=os.path.basename(fp),
                foundCount=len(results),
            )
        try:
            info = inspect_main_menu_screen(fp, is_active=is_active, favorites=favorites, force=force)
            try:
                info['relPath'] = os.path.relpath(fp, norm_root).replace('\\', '/')
            except ValueError:
                info['relPath'] = os.path.basename(fp)
            results.append(info)
        except Exception:
            continue

    _save_disk_cache_if_dirty()

    if progress_phase:
        set_scan_progress(
            phase=progress_phase,
            processed=cand_total,
            total=cand_total,
            percent=pct_end,
            currentFile='',
            foundCount=len(results),
        )

    with _FOLDER_SNAPSHOT_LOCK:
        _FOLDER_SNAPSHOT_CACHE[snap_key] = (sig_tuple, [dict(x) for x in results])

    return _apply_favorites_and_sort(results, favorites)


def activate_main_menu_screen(
    pkg_path: str,
    mods_dir: str,
    lib_dir: str,
) -> Dict[str, Any]:
    """Устанавливает выбранный экран как единственный активный в Mods, прежние переносит в библиотеку."""
    if not mods_dir or not os.path.isdir(mods_dir):
        raise ValueError('Папка Mods не найдена.')
    ok, err = validate_library_dir(lib_dir, mods_dir)
    if not ok:
        raise ValueError(err)
    if not pkg_path or not os.path.isfile(pkg_path):
        raise FileNotFoundError('Выбранный файл главного экрана не найден.')
    if not is_subpath(pkg_path, lib_dir) and not is_subpath(pkg_path, mods_dir):
        raise PermissionError('Устанавливаемый файл должен находиться в папке библиотеки главных экранов.')

    moved_old: List[str] = []
    cur_active = scan_folder_main_menu_screens(mods_dir, is_active=True)
    target_norm = _norm_abs(pkg_path)
    for item in cur_active:
        p = item['path']
        if _norm_abs(p) == target_norm:
            continue
        dst = _move_with_dedup(p, lib_dir)
        invalidate_cache(p)
        invalidate_cache(dst)
        moved_old.append(dst)

    if is_subpath(pkg_path, mods_dir):
        activated_path = os.path.normpath(pkg_path)
    else:
        activated_path = _move_with_dedup(pkg_path, mods_dir)
        invalidate_cache(pkg_path)
        invalidate_cache(activated_path)

    return {
        'activatedPath': activated_path,
        'movedToLibrary': moved_old,
    }


def deactivate_main_menu_screen(
    mods_dir: str,
    lib_dir: str,
    active_path: Optional[str] = None,
) -> List[str]:
    if not mods_dir or not os.path.isdir(mods_dir):
        raise ValueError('Папка Mods не найдена.')
    ok, err = validate_library_dir(lib_dir, mods_dir)
    if not ok:
        raise ValueError(err)

    moved: List[str] = []
    if active_path:
        if not os.path.isfile(active_path) or not is_subpath(active_path, mods_dir):
            raise ValueError('Файл не находится в папке Mods.')
        dst = _move_with_dedup(active_path, lib_dir)
        invalidate_cache(active_path)
        invalidate_cache(dst)
        moved.append(dst)
    else:
        for item in scan_folder_main_menu_screens(mods_dir, is_active=True):
            dst = _move_with_dedup(item['path'], lib_dir)
            invalidate_cache(item['path'])
            invalidate_cache(dst)
            moved.append(dst)
    return moved


def resolve_conflicts(keep_path: str, mods_dir: str, lib_dir: str) -> List[str]:
    if not keep_path or not os.path.isfile(keep_path) or not is_subpath(keep_path, mods_dir):
        raise ValueError('Оставляемый файл должен находиться внутри папки Mods.')
    ok, err = validate_library_dir(lib_dir, mods_dir)
    if not ok:
        raise ValueError(err)

    keep_norm = _norm_abs(keep_path)
    moved: List[str] = []
    for item in scan_folder_main_menu_screens(mods_dir, is_active=True):
        if _norm_abs(item['path']) != keep_norm:
            dst = _move_with_dedup(item['path'], lib_dir)
            invalidate_cache(item['path'])
            invalidate_cache(dst)
            moved.append(dst)
    return moved


def activate_random_main_menu_screen(
    mods_dir: str,
    lib_dir: str,
    favorites: Optional[Set[str]] = None,
    fav_only: bool = False,
) -> Optional[Dict[str, Any]]:
    """Выбирает случайный главный экран из библиотеки и делает его активным в Mods."""
    ok, err = validate_library_dir(lib_dir, mods_dir)
    if not ok:
        raise ValueError(err)

    lib_items = scan_folder_main_menu_screens(lib_dir, is_active=False, favorites=favorites)
    if not lib_items:
        return None

    # Исключаем BASE-моды без фона, если есть экраны с превью/фоном
    with_visual = [x for x in lib_items if x.get('kind') in ('standalone', 'bg_dds')]
    candidates = with_visual if with_visual else lib_items

    if fav_only:
        fav_items = [x for x in candidates if x.get('isFavorite')]
        if fav_items:
            candidates = fav_items

    active_items = scan_folder_main_menu_screens(mods_dir, is_active=True)
    active_names = {os.path.basename(x['path']).lower() for x in active_items}
    non_repeat = [x for x in candidates if os.path.basename(x['path']).lower() not in active_names]
    pool = non_repeat if non_repeat else candidates

    chosen = random.choice(pool)
    res = activate_main_menu_screen(chosen['path'], mods_dir, lib_dir)
    chosen['activatedPath'] = res['activatedPath']
    return chosen


# ---------------------------------------------------------------------------
# Конструктор главного экрана и обновление под патчи игры
# ---------------------------------------------------------------------------

def compose_main_menu_image(
    src_img: Image.Image,
    target_w: int = 1920,
    target_h: int = 1080,
    fit_mode: str = 'cover',
    zoom: float = 1.0,
    offset_x: float = 0.0,
    offset_y: float = 0.0,
    darken: float = 0.0,
    left_gradient: float = 0.25,
    blur_radius: float = 0.0,
    vignette: float = 0.0,
) -> Image.Image:
    """Компонует изображение нужного разрешения (16:9 или 21:9) с фильтрами и градиентом под меню."""
    src = src_img.convert('RGBA')
    sw, sh = src.size
    zoom = max(1.0, min(3.0, float(zoom)))
    offset_x = max(-1.0, min(1.0, float(offset_x)))
    offset_y = max(-1.0, min(1.0, float(offset_y)))

    if fit_mode == 'contain_blur':
        bg_scale = max(target_w / sw, target_h / sh)
        bw, bh = max(target_w, int(round(sw * bg_scale))), max(target_h, int(round(sh * bg_scale)))
        bg = src.resize((bw, bh), Image.Resampling.LANCZOS)
        left = (bw - target_w) // 2
        top = (bh - target_h) // 2
        bg = bg.crop((left, top, left + target_w, top + target_h))
        bg = bg.filter(ImageFilter.GaussianBlur(radius=34))
        dark_overlay = Image.new('RGBA', (target_w, target_h), (8, 12, 20, 82))
        canvas = Image.alpha_composite(bg, dark_overlay)

        fg_scale = min(target_w / sw, target_h / sh) * zoom
        fw = max(1, int(round(sw * fg_scale)))
        fh = max(1, int(round(sh * fg_scale)))
        fg = src.resize((fw, fh), Image.Resampling.LANCZOS)
        px = int(round((target_w - fw) * 0.5 + offset_x * max(0.0, (target_w - fw) * 0.5)))
        py = int(round((target_h - fh) * 0.5 + offset_y * max(0.0, (target_h - fh) * 0.5)))
        canvas.paste(fg, (px, py), fg)
    else:
        scale = max(target_w / sw, target_h / sh) * zoom
        nw = max(target_w, int(round(sw * scale)))
        nh = max(target_h, int(round(sh * scale)))
        resized = src.resize((nw, nh), Image.Resampling.LANCZOS)
        slack_x = max(0, nw - target_w)
        slack_y = max(0, nh - target_h)
        cx = int(round(slack_x * 0.5 - offset_x * slack_x * 0.5))
        cy = int(round(slack_y * 0.5 - offset_y * slack_y * 0.5))
        cx = max(0, min(slack_x, cx))
        cy = max(0, min(slack_y, cy))
        canvas = resized.crop((cx, cy, cx + target_w, cy + target_h))

    blur_r = max(0.0, min(20.0, float(blur_radius)))
    if blur_r > 0.2:
        canvas = canvas.filter(ImageFilter.GaussianBlur(radius=blur_r))

    darken = max(0.0, min(0.75, float(darken)))
    if darken > 0.001:
        shade = Image.new('RGBA', (target_w, target_h), (0, 0, 0, int(round(255 * darken))))
        canvas = Image.alpha_composite(canvas, shade)

    vignette = max(0.0, min(0.85, float(vignette)))
    if vignette > 0.001:
        yy, xx = np.mgrid[0:target_h, 0:target_w]
        nx = (xx - target_w * 0.5) / max(1.0, target_w * 0.5)
        ny = (yy - target_h * 0.5) / max(1.0, target_h * 0.5)
        dist = np.sqrt(nx * nx + ny * ny)
        v_mask = np.clip((dist - 0.52) / 0.85, 0.0, 1.0)
        v_alpha = (v_mask * v_mask * 255.0 * vignette).astype(np.uint8)
        vig_rgba = np.zeros((target_h, target_w, 4), dtype=np.uint8)
        vig_rgba[:, :, 3] = v_alpha
        canvas = Image.alpha_composite(canvas, Image.fromarray(vig_rgba, 'RGBA'))

    left_gradient = max(0.0, min(0.90, float(left_gradient)))
    if left_gradient > 0.001:
        grad_w = max(1, int(round(target_w * 0.42)))
        grad_layer = Image.new('RGBA', (target_w, target_h), (0, 0, 0, 0))
        x_norm = np.linspace(1.0, 0.0, grad_w, dtype=np.float32)
        col_a = np.clip(np.round((x_norm ** 1.35) * 255.0 * left_gradient), 0, 255).astype(np.uint8)
        strip = np.zeros((1, grad_w, 4), dtype=np.uint8)
        strip[0, :, 3] = col_a
        strip_full = np.repeat(strip, target_h, axis=0)
        grad_layer.paste(Image.fromarray(strip_full, 'RGBA'), (0, 0))
        canvas = Image.alpha_composite(canvas, grad_layer)

    return canvas


def create_main_menu_screen(
    image_bytes: bytes,
    name: str,
    mods_dir: Optional[str],
    lib_dir: str,
    game_dir: Optional[str] = None,
    width: int = 1920,
    height: int = 1080,
    fit_mode: str = 'cover',
    zoom: float = 1.0,
    offset_x: float = 0.0,
    offset_y: float = 0.0,
    darken: float = 0.0,
    left_gradient: float = 0.25,
    blur_radius: float = 0.0,
    vignette: float = 0.0,
    layout_options: Optional[Dict[str, Any]] = None,
    install_now: bool = False,
) -> Dict[str, Any]:
    """Создаёт автономный .package главного экрана из картинки и ванильного UI.package игры."""
    ok, err = validate_library_dir(lib_dir, mods_dir)
    if not ok:
        raise ValueError(err)
    if install_now and (not mods_dir or not os.path.isdir(mods_dir)):
        raise ValueError('Папка Mods не найдена.')

    raw_gfx = find_vanilla_main_menu_gfx(game_dir=game_dir)
    opts = _normalize_layout_options(layout_options)
    patched_gfx = patch_main_menu_gfx(raw_gfx, opts, bg_width=width, bg_height=height)

    with Image.open(io.BytesIO(image_bytes)) as src_im:
        composed = compose_main_menu_image(
            src_im,
            target_w=width,
            target_h=height,
            fit_mode=fit_mode,
            zoom=zoom,
            offset_x=offset_x,
            offset_y=offset_y,
            darken=darken,
            left_gradient=left_gradient,
            blur_radius=blur_radius,
            vignette=vignette,
        )

    dst5_bytes = encode_dst5(composed)
    aspect = '21:9' if (width / float(max(1, height))) > 2.05 else '16:9'
    meta_payload = json.dumps({
        'generator': 'ZS_SIMS4_Viewer',
        'version': 1,
        'width': int(width),
        'height': int(height),
        'aspect': aspect,
        'options': opts,
        'createdAt': int(time.time()),
    }, ensure_ascii=False).encode('utf-8')

    resources: List[Tuple[ResourceKey, bytes]] = [
        (MAIN_MENU_GFX_KEY, patched_gfx),
        (MAIN_MENU_BG_KEY, dst5_bytes),
        (MAIN_MENU_META_KEY, meta_payload),
    ]

    clean_name = _sanitize_filename(name)
    out_path = os.path.join(lib_dir, clean_name)
    if os.path.exists(out_path):
        stem, ext = os.path.splitext(clean_name)
        idx = 2
        while os.path.exists(os.path.join(lib_dir, f"{stem}_{idx}{ext}")):
            idx += 1
        out_path = os.path.join(lib_dir, f"{stem}_{idx}{ext}")

    write_multi_resource_dbpf(out_path, resources, compress=True)

    final_path = os.path.normpath(out_path)
    installed = False
    if install_now and mods_dir:
        res = activate_main_menu_screen(final_path, mods_dir, lib_dir)
        final_path = res['activatedPath']
        installed = True

    info = inspect_main_menu_screen(final_path, is_active=installed, force=True)
    return {
        'path': final_path,
        'name': os.path.basename(final_path),
        'installed': installed,
        'item': info,
    }


def rebuild_main_menu_for_game_update(
    pkg_path: str,
    game_dir: Optional[str] = None,
    new_options: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Обновляет GameEntryLauncher.gfx внутри пакета из свежего UI.package игры, сохраняя фон и настройки."""
    if not pkg_path or not os.path.isfile(pkg_path):
        raise FileNotFoundError('Файл главного экрана не найден.')

    pkg = Package(pkg_path)
    bg_entry = pkg.get_entry(MAIN_MENU_BG_KEY)
    if bg_entry is None:
        raise ValueError('В этом пакете нет встроенного фона главного экрана для пересборки.')
    raw_dds = pkg.read(bg_entry)

    meta_obj: Dict[str, Any] = {}
    meta_entry = pkg.get_entry(MAIN_MENU_META_KEY)
    if meta_entry is not None:
        try:
            meta_obj = json.loads(pkg.read(meta_entry).decode('utf-8'))
        except Exception:
            meta_obj = {}

    img_w = int(meta_obj.get('width') or 0)
    img_h = int(meta_obj.get('height') or 0)
    if (img_w <= 0 or img_h <= 0) and len(raw_dds) >= 20 and raw_dds[:4] == b'DDS ':
        img_h, img_w = struct.unpack_from('<II', raw_dds, 12)
    aspect = '21:9' if (img_w > 0 and img_h > 0 and (img_w / float(img_h)) > 2.05) else '16:9'

    opts = _normalize_layout_options(new_options if new_options is not None else meta_obj.get('options'))
    raw_gfx = find_vanilla_main_menu_gfx(game_dir=game_dir)
    patched_gfx = patch_main_menu_gfx(
        raw_gfx,
        opts,
        bg_width=img_w if img_w > 0 else 1920,
        bg_height=img_h if img_h > 0 else 1080,
    )

    meta_payload = json.dumps({
        'generator': 'ZS_SIMS4_Viewer',
        'version': 1,
        'width': img_w,
        'height': img_h,
        'aspect': aspect,
        'options': opts,
        'createdAt': int(meta_obj.get('createdAt') or time.time()),
        'rebuiltAt': int(time.time()),
    }, ensure_ascii=False).encode('utf-8')

    write_multi_resource_dbpf(
        pkg_path,
        [
            (MAIN_MENU_GFX_KEY, patched_gfx),
            (MAIN_MENU_BG_KEY, raw_dds),
            (MAIN_MENU_META_KEY, meta_payload),
        ],
        compress=True,
    )
    info = inspect_main_menu_screen(pkg_path, force=True)
    return {'item': info, 'options': opts}


def update_main_menu_screen(
    pkg_path: str,
    game_dir: Optional[str] = None,
    new_name: Optional[str] = None,
    new_image_bytes: Optional[bytes] = None,
    reencode_bg: bool = False,
    width: int = 1920,
    height: int = 1080,
    fit_mode: str = 'cover',
    zoom: float = 1.0,
    offset_x: float = 0.0,
    offset_y: float = 0.0,
    darken: float = 0.0,
    left_gradient: float = 0.0,
    blur_radius: float = 0.0,
    vignette: float = 0.0,
    layout_options: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Обновляет настройки, макет/стили и (опционально) фон или имя уже созданного .package главного экрана."""
    if not pkg_path or not os.path.isfile(pkg_path):
        raise FileNotFoundError('Файл главного экрана не найден.')

    pkg = Package(pkg_path)
    bg_entry = pkg.get_entry(MAIN_MENU_BG_KEY)
    raw_dds = pkg.read(bg_entry) if bg_entry is not None else b''
    if not raw_dds and not new_image_bytes:
        raise ValueError('В этом пакете нет встроенного фона главного экрана для пересборки.')

    meta_obj: Dict[str, Any] = {}
    meta_entry = pkg.get_entry(MAIN_MENU_META_KEY)
    if meta_entry is not None:
        try:
            meta_obj = json.loads(pkg.read(meta_entry).decode('utf-8'))
        except Exception:
            meta_obj = {}

    img_w = int(meta_obj.get('width') or 0)
    img_h = int(meta_obj.get('height') or 0)
    if (img_w <= 0 or img_h <= 0) and len(raw_dds) >= 20 and raw_dds[:4] == b'DDS ':
        img_h, img_w = struct.unpack_from('<II', raw_dds, 12)

    if new_image_bytes or reencode_bg:
        if new_image_bytes:
            with Image.open(io.BytesIO(new_image_bytes)) as src_im:
                composed = compose_main_menu_image(
                    src_im,
                    target_w=width,
                    target_h=height,
                    fit_mode=fit_mode,
                    zoom=zoom,
                    offset_x=offset_x,
                    offset_y=offset_y,
                    darken=darken,
                    left_gradient=left_gradient,
                    blur_radius=blur_radius,
                    vignette=vignette,
                )
        else:
            arr = decode_dds(raw_dds)
            if arr is None:
                raise ValueError('Не удалось декодировать встроенный DDS-фон для повторной обработки.')
            with Image.fromarray(arr, 'RGBA') as src_im:
                composed = compose_main_menu_image(
                    src_im,
                    target_w=width,
                    target_h=height,
                    fit_mode=fit_mode,
                    zoom=zoom,
                    offset_x=offset_x,
                    offset_y=offset_y,
                    darken=darken,
                    left_gradient=left_gradient,
                    blur_radius=blur_radius,
                    vignette=vignette,
                )
        final_dds = encode_dst5(composed)
        img_w = int(width)
        img_h = int(height)
    else:
        final_dds = raw_dds

    aspect = '21:9' if (img_w > 0 and img_h > 0 and (img_w / float(img_h)) > 2.05) else '16:9'
    opts = _normalize_layout_options(layout_options if layout_options is not None else meta_obj.get('options'))
    raw_gfx = find_vanilla_main_menu_gfx(game_dir=game_dir)
    patched_gfx = patch_main_menu_gfx(
        raw_gfx,
        opts,
        bg_width=img_w if img_w > 0 else 1920,
        bg_height=img_h if img_h > 0 else 1080,
    )

    meta_payload = json.dumps({
        'generator': 'ZS_SIMS4_Viewer',
        'version': 1,
        'width': img_w,
        'height': img_h,
        'aspect': aspect,
        'options': opts,
        'createdAt': int(meta_obj.get('createdAt') or time.time()),
        'rebuiltAt': int(time.time()),
    }, ensure_ascii=False).encode('utf-8')

    write_multi_resource_dbpf(
        pkg_path,
        [
            (MAIN_MENU_GFX_KEY, patched_gfx),
            (MAIN_MENU_BG_KEY, final_dds),
            (MAIN_MENU_META_KEY, meta_payload),
        ],
        compress=True,
    )

    final_path = os.path.normpath(pkg_path)
    clean_req = (new_name or '').strip()
    if clean_req:
        sanitized_new = _sanitize_filename(clean_req)
        if sanitized_new.lower() != os.path.basename(pkg_path).lower():
            final_path = rename_main_menu_screen(pkg_path, clean_req)

    invalidate_cache(final_path)
    info = inspect_main_menu_screen(final_path, force=True)
    return {
        'path': final_path,
        'name': os.path.basename(final_path),
        'item': info,
        'options': opts,
    }


def rename_main_menu_screen(pkg_path: str, new_name: str) -> str:
    if not pkg_path or not os.path.isfile(pkg_path):
        raise FileNotFoundError('Файл не найден.')
    clean = _sanitize_filename(new_name)
    # Сохраняем #HEX-тег, если это фон формата RMM3 с привязанным instance-хешем
    m_old = _HASH_TAG_RE.search(os.path.basename(pkg_path))
    if m_old and not _HASH_TAG_RE.search(clean):
        stem, ext = os.path.splitext(clean)
        clean = f"{stem}_#{m_old.group(1).upper()}{ext}"
    target = os.path.join(os.path.dirname(pkg_path), clean)
    if _norm_abs(target) == _norm_abs(pkg_path):
        return pkg_path
    if os.path.isfile(target):
        raise FileExistsError('Файл с таким именем уже существует.')
    os.replace(pkg_path, target)
    invalidate_cache(pkg_path)
    invalidate_cache(target)
    return os.path.normpath(target)


def delete_main_menu_screen_to_trash(pkg_path: str) -> bool:
    """Перемещает .package главного экрана в Корзину Windows."""
    if not pkg_path or not os.path.isfile(pkg_path):
        return False
    abs_path = os.path.abspath(pkg_path)
    invalidate_cache(abs_path)
    return bool(move_to_recycle_bin(abs_path, fallback_unlink=True))

"""Композитинг многослойной окраски питомцев (PeltLayers / L8 RLE2) для 3D-превью."""

import json
import os
import struct
import threading
from collections import OrderedDict
from io import BytesIO

import numpy as np
from PIL import Image, ImageFile, ImageFilter

from . import dbpf, enums, gameindex, images, paths

_PELT_MAP_LOCK = threading.Lock()
_PELT_MAP_CACHE = {}  # norm_game_dir -> {layer_id_int: texture_id_int}

_MASK_CACHE_LOCK = threading.Lock()
_MASK_CACHE = OrderedDict()  # texture_id_int -> np.ndarray(uint8, (h, w))
_MAX_MASK_CACHE = 64

_COAT_CACHE_VER = 6
_PNG_CACHE_LOCK = threading.Lock()
_PNG_CACHE = OrderedDict()  # cache_key -> bytes
_MAX_PNG_CACHE = 48

_WEREWOLF_NORM_LOCK = threading.Lock()
_WEREWOLF_NORM_CACHE = {}      # 'male'|'female' -> np.ndarray(uint8, (1024, 1024, 3))
_WEREWOLF_NORM_PNG_CACHE = {}  # 'male'|'female' -> bytes

_WEREWOLF_NORM_IDS = {
    'male': (0xB904E185109874F2, 0x5332920EABCDB624),
    'female': (0xE8D7DB7A460FC667, 0xE1226F9CBC4B0E5F),
}

_PELT_SEARCH_SUBDIRS = (
    'Delta/EP04', 'EP04',
    'Delta/EP11', 'EP11',
    'Delta/EP14', 'EP14',
    'Delta/GP12', 'GP12',
    'Data/Client',
)


def _pelt_index_cache_path():
    return os.path.join(paths.CACHE_ROOT, 'pelt_layer_index.json')


def _norm_dir(p):
    return os.path.normcase(os.path.abspath(p)) if p else ''


def get_pelt_layer_map(game_dir=None):
    """Возвращает {pelt_layer_instance: rle2_texture_instance} для EP04/EP11/EP14."""
    if not game_dir:
        gidx = gameindex.get('game')
        if gidx and gidx.root_dir:
            game_dir = gidx.root_dir
    norm_gd = _norm_dir(game_dir)
    if not norm_gd or not os.path.isdir(game_dir):
        return {}

    with _PELT_MAP_LOCK:
        cached = _PELT_MAP_CACHE.get(norm_gd)
        if cached is not None:
            return cached

    cache_file = _pelt_index_cache_path()
    if os.path.isfile(cache_file):
        try:
            with open(cache_file, 'r', encoding='utf-8') as f:
                saved = json.load(f)
            if saved.get('version') == 2 and _norm_dir(saved.get('gameDir')) == norm_gd and isinstance(saved.get('layers'), dict):
                loaded = {int(k): int(v) for k, v in saved['layers'].items()}
                with _PELT_MAP_LOCK:
                    _PELT_MAP_CACHE[norm_gd] = loaded
                return loaded
        except Exception:
            pass

    pelt_map = {}
    for sub in _PELT_SEARCH_SUBDIRS:
        sub_dir = os.path.join(game_dir, sub)
        if not os.path.isdir(sub_dir):
            continue
        pkg_names = ('ClientDeltaBuild0.package',) if sub.startswith('Delta') else (
            'ClientFullBuild0.package', 'ClientFullBuild1.package', 'ClientFullBuild2.package'
        )
        for pkg_name in pkg_names:
            pp = os.path.join(sub_dir, pkg_name)
            if not os.path.isfile(pp):
                continue
            pkg = dbpf.open_package(pp)
            if not pkg:
                continue
            for entry in pkg.entries:
                if entry.key.type != enums.T_PELT_LAYER:
                    continue
                inst = entry.key.instance
                if inst in pelt_map:
                    continue
                data = pkg.read(entry)
                if not data or len(data) < 25:
                    continue
                ver = struct.unpack_from('<I', data, 0)[0]
                tex_off = 17 if ver <= 5 else 30
                if len(data) >= tex_off + 8:
                    tex_id = struct.unpack_from('<Q', data, tex_off)[0]
                    if tex_id:
                        pelt_map[inst] = tex_id

    if pelt_map:
        try:
            os.makedirs(paths.CACHE_ROOT, exist_ok=True)
            with open(cache_file, 'w', encoding='utf-8') as f:
                json.dump({
                    'version': 2,
                    'gameDir': game_dir,
                    'layers': {str(k): int(v) for k, v in pelt_map.items()},
                }, f)
        except Exception:
            pass

    with _PELT_MAP_LOCK:
        _PELT_MAP_CACHE[norm_gd] = pelt_map
    return pelt_map


def _load_pelt_mask(tex_id):
    """Загружает и декодирует 8-битную маску L8 RLE2 из индекса игры (или модов)."""
    if not tex_id:
        return None
    with _MASK_CACHE_LOCK:
        hit = _MASK_CACHE.get(tex_id)
        if hit is not None:
            _MASK_CACHE.move_to_end(tex_id)
            return hit

    raw = None
    for idx_name in ('game', 'mods'):
        idx = gameindex.get(idx_name)
        if not idx:
            continue
        raw = idx.read(dbpf.ResourceKey(enums.T_RLE2, 0, tex_id))
        if raw:
            break

    if not raw or bytes(raw[:4]) != b'L8  ':
        return None

    mask = images.decode_rle_l8(raw)
    if mask is None:
        return None

    with _MASK_CACHE_LOCK:
        _MASK_CACHE[tex_id] = mask
        _MASK_CACHE.move_to_end(tex_id)
        while len(_MASK_CACHE) > _MAX_MASK_CACHE:
            _MASK_CACHE.popitem(last=False)
    return mask


def _parse_layer_rgb(layer):
    rgb = layer.get('rgb')
    if isinstance(rgb, (list, tuple)) and len(rgb) >= 3:
        return [int(rgb[0]) & 0xFF, int(rgb[1]) & 0xFF, int(rgb[2]) & 0xFF]
    hx = str(layer.get('hex') or '').lstrip('#')
    if len(hx) == 6:
        return [int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)]
    cint = layer.get('colorInt')
    if cint is not None:
        cint = int(cint)
        return [(cint >> 16) & 0xFF, (cint >> 8) & 0xFF, cint & 0xFF]
    return [200, 180, 156]


def _skin_meta_for_rig(rig_id):
    rid = str(rig_id or '').lower()
    if rid in ('ym', 'am'):
        return 'HumanSkinMale_Nude.webp', 'werewolf'
    if rid in ('yf', 'af'):
        return 'HumanSkinFemale_Nude.webp', 'werewolf'
    if rid in ('cu', 'cf', 'cm'):
        return 'ChildSkin.webp', 'werewolf'
    if rid in ('pu', 'pf', 'pm'):
        return 'ToddlerSkin.webp', 'werewolf'
    if rid in ('iu', 'if', 'im'):
        return 'HumanSkinFemale_Nude.webp', 'werewolf'
    if rid in ('ac', 'cc'):
        return 'CatSkin.webp', 'cat'
    if rid in ('ah', 'ch'):
        return 'HorseSkin.webp', 'horse'
    if kind == 'ax':
        return 'FoxSkin.webp', 'dog'
    return 'DogSkin.webp', 'dog'


def _read_game_norm_rgb(tex_id, game_dir=None):
    """Читает и распаковывает карту нормалей TS4 (0x00B2D882) в RGB (1024x1024)."""
    if not tex_id:
        return None
    raw = None
    gidx = gameindex.get('game')
    if gidx:
        raw = gidx.read(dbpf.ResourceKey(0x00B2D882, 0, tex_id))
    if not raw and game_dir and os.path.isdir(game_dir):
        for rel in ('Delta/GP12/ClientDeltaBuild0.package', 'GP12/ClientFullBuild0.package'):
            pp = os.path.join(game_dir, rel)
            if not os.path.isfile(pp):
                continue
            pkg = dbpf.open_package(pp)
            if pkg:
                raw = pkg.read_key(dbpf.ResourceKey(0x00B2D882, 0, tex_id))
                if raw:
                    break
    if not raw:
        return None
    try:
        dec = images.decode_texture(raw)
        if dec is None:
            return None
        unpacked = images.unpack_normal_map(dec)
        if unpacked is None:
            return None
        if unpacked.size != (1024, 1024):
            unpacked = unpacked.resize((1024, 1024), Image.LANCZOS)
        return np.array(unpacked.convert('RGB'), dtype=np.uint8)
    except Exception:
        return None


def _get_werewolf_body_normal_arr(rig_id, game_dir=None):
    """Возвращает объединённую карту нормалей шерсти тела/рук/ног оборотня (1024x1024, V=0.5..1.0)."""
    rid = str(rig_id or '').lower()
    gkey = 'female' if rid in ('yf', 'af', 'cf', 'pf', 'iu', 'if') else 'male'
    with _WEREWOLF_NORM_LOCK:
        cached = _WEREWOLF_NORM_CACHE.get(gkey)
        if cached is not None:
            return cached

    top_id, bot_id = _WEREWOLF_NORM_IDS[gkey]
    top_arr = _read_game_norm_rgb(top_id, game_dir=game_dir)
    bot_arr = _read_game_norm_rgb(bot_id, game_dir=game_dir)
    if top_arr is None and bot_arr is None:
        return None
    if top_arr is None:
        combined = bot_arr
    elif bot_arr is None:
        combined = top_arr
    else:
        combined = top_arr.copy()
        dev_top = np.abs(top_arr[:, :, :2].astype(np.int32) - 128).sum(axis=2)
        dev_bot = np.abs(bot_arr[:, :, :2].astype(np.int32) - 128).sum(axis=2)
        use_bot = dev_bot > (dev_top + 2)
        combined[use_bot] = bot_arr[use_bot]

    with _WEREWOLF_NORM_LOCK:
        _WEREWOLF_NORM_CACHE[gkey] = combined
    return combined


def get_werewolf_fur_normal_png(rig_id, game_dir=None):
    """Возвращает 1024x2048 PNG карту нормалей меха оборотня (верх плоский [128,128,255], низ — тело/руки/ноги GP12)."""
    rid = str(rig_id or '').lower()
    gkey = 'female' if rid in ('yf', 'af', 'cf', 'pf', 'iu', 'if') else 'male'
    with _WEREWOLF_NORM_LOCK:
        cached = _WEREWOLF_NORM_PNG_CACHE.get(gkey)
        if cached is not None:
            return cached

    body_norm = _get_werewolf_body_normal_arr(rig_id, game_dir=game_dir)
    if body_norm is None:
        return None
    atlas = np.empty((2048, 1024, 3), dtype=np.uint8)
    atlas[:1024, :, 0] = 128
    atlas[:1024, :, 1] = 128
    atlas[:1024, :, 2] = 255
    atlas[1024:, :, :] = body_norm
    # Плавно затухаем рельеф меха на верхнем шве торса (V=0.50, U=0..0.5), чтобы на затылке/шее не было резкого стыка с головой.
    fade_rows = 28
    t = np.linspace(0.0, 1.0, fade_rows, dtype=np.float32)[:, None, None]
    w = t * t * (3.0 - 2.0 * t)
    flat = np.array([128.0, 128.0, 255.0], dtype=np.float32)
    collar = atlas[1024:1024 + fade_rows, :512, :].astype(np.float32)
    atlas[1024:1024 + fade_rows, :512, :] = np.clip(flat * (1.0 - w) + collar * w, 0, 255).astype(np.uint8)
    buf = BytesIO()
    Image.fromarray(atlas, 'RGB').save(buf, format='PNG', optimize=False)
    png_bytes = buf.getvalue()
    with _WEREWOLF_NORM_LOCK:
        _WEREWOLF_NORM_PNG_CACHE[gkey] = png_bytes
    return png_bytes


def _decode_custom_texture_blob(blob):
    """Декодирует хвост custom_texture из .householdbinary (PNG RGBA или JPEG с ALFJ/ALFX альфой)."""
    if not blob:
        return None
    ImageFile.LOAD_TRUNCATED_IMAGES = True
    try:
        if blob.startswith(b'\x89PNG'):
            return Image.open(BytesIO(blob)).convert('RGBA')
        if blob.startswith(b'\xff\xd8'):
            alpha_chunks = []
            p = 2
            blen = len(blob)
            while p + 4 <= blen:
                if blob[p] != 0xFF:
                    p += 1
                    continue
                while p < blen and blob[p] == 0xFF:
                    p += 1
                if p >= blen:
                    break
                marker = blob[p]
                p += 1
                if marker in (0xDA, 0xD9):  # SOS / EOI
                    break
                if marker == 0x00 or marker == 0x01 or (0xD0 <= marker <= 0xD7):
                    continue
                if p + 2 > blen:
                    break
                mlen = struct.unpack_from('>H', blob, p)[0]
                seg_end = p + mlen
                if seg_end > blen:
                    break
                if marker == 0xE0 and mlen >= 10:
                    tag = blob[p + 2:p + 6]
                    if tag in (b'ALFJ', b'ALFA'):
                        alpha_chunks.append(blob[p + 10:seg_end])
                    elif tag == b'ALFX':
                        alpha_chunks.append(blob[p + 6:seg_end])
                p = seg_end

            rgb_im = Image.open(BytesIO(blob)).convert('RGB')
            if alpha_chunks:
                alpha_bytes = b''.join(alpha_chunks)
                try:
                    a_src = Image.open(BytesIO(alpha_bytes))
                    if a_src.mode in ('RGBA', 'LA'):
                        a_im = a_src.getchannel('A')
                    else:
                        a_im = a_src.convert('L')
                    if a_im.size != rgb_im.size:
                        a_im = a_im.resize(rgb_im.size, Image.BILINEAR)
                    return Image.merge('RGBA', (*rgb_im.split(), a_im))
                except Exception:
                    pass
            return rgb_im.convert('RGBA')
    except Exception:
        pass
    return None


def extract_custom_texture_rgba(household_binary_path, texture_id):
    """Извлекает ручную CAS-текстуру (custom_texture) по её ID из конца файла .householdbinary."""
    if not household_binary_path or not os.path.isfile(household_binary_path):
        return None
    target_tid = int(texture_id or 0)
    if target_tid <= 0:
        return None
    try:
        with open(household_binary_path, 'rb') as f:
            data = f.read()
        if len(data) < 20:
            return None
        header_ver = struct.unpack_from('<I', data, 0)[0]
        offset = 16 if header_ver >= 2 else 8
        proto_size = struct.unpack_from('<I', data, 12 if header_ver >= 2 else 4)[0]
        pos = offset + proto_size
        if pos + 5 > len(data) or data[pos] != 1:
            return None
        cnt = struct.unpack_from('<I', data, pos + 1)[0]
        pos += 5
        for _ in range(cnt):
            if pos + 12 > len(data):
                break
            tid, dlen = struct.unpack_from('<QI', data, pos)
            pos += 12
            if dlen < 0 or pos + dlen > len(data):
                break
            if tid == target_tid:
                return _decode_custom_texture_blob(data[pos:pos + dlen])
            pos += dlen
    except Exception:
        return None
    return None


def compose_pet_coat_png(
    rig_id,
    pelt_layers,
    game_dir=None,
    base_public_dir=None,
    household_binary_path=None,
    custom_texture_id=0,
):
    """Собирает реальную многослойную текстуру шерсти питомца (PeltLayers + custom_texture) в PNG (1024x512)."""
    pelt_layers = pelt_layers if isinstance(pelt_layers, list) else []
    custom_tid = int(custom_texture_id or 0)
    has_custom_src = bool(custom_tid > 0 and household_binary_path and os.path.isfile(household_binary_path))
    if not pelt_layers and not has_custom_src:
        return None

    skin_file, kind = _skin_meta_for_rig(rig_id)
    pub_dir = base_public_dir or os.path.join(paths.BASE_DIR, 'public')
    base_path = os.path.join(pub_dir, 'rig', 'skin', skin_file)
    if not os.path.isfile(base_path):
        return None

    sig_items = []
    for lyr in pelt_layers:
        if not isinstance(lyr, dict):
            continue
        lid = lyr.get('layerId')
        if lid is None and lyr.get('layerIdHex'):
            try:
                lid = int(str(lyr['layerIdHex']), 16)
            except Exception:
                lid = 0
        lid = int(lid or 0)
        r, g, b = _parse_layer_rgb(lyr)
        sig_items.append((lid, r, g, b))
    if not sig_items and not has_custom_src:
        return None

    hb_mtime = 0
    if has_custom_src:
        try:
            hb_mtime = int(os.path.getmtime(household_binary_path))
        except OSError:
            hb_mtime = 0
    cache_key = (
        _COAT_CACHE_VER,
        kind,
        skin_file,
        tuple(sig_items),
        custom_tid if has_custom_src else 0,
        household_binary_path if has_custom_src else '',
        hb_mtime,
    )
    with _PNG_CACHE_LOCK:
        cached_png = _PNG_CACHE.get(cache_key)
        if cached_png is not None:
            _PNG_CACHE.move_to_end(cache_key)
            return cached_png

    pelt_map = get_pelt_layer_map(game_dir) if sig_items else {}
    if not pelt_map and not has_custom_src:
        return None

    base_im = Image.open(base_path).convert('RGBA')
    base_arr = np.array(base_im, dtype=np.float32)
    h, w, _ = base_arr.shape

    if sig_items:
        coat = np.empty((h, w, 3), dtype=np.float32)
        coat[:, :, 0] = sig_items[0][1]
        coat[:, :, 1] = sig_items[0][2]
        coat[:, :, 2] = sig_items[0][3]
    else:
        coat = base_arr[:, :, :3].copy()

    applied_masks = 0
    if pelt_map:
        for idx, (lid, r, g, b) in enumerate(sig_items):
            tex_id = pelt_map.get(lid)
            if not tex_id:
                continue
            mask = _load_pelt_mask(tex_id)
            if mask is None:
                continue
            if idx == 0 and int(mask.min()) >= 245:
                applied_masks += 1
                continue
            if mask.shape != (h, w):
                mask = np.array(
                    Image.fromarray(mask, 'L').resize((w, h), Image.BILINEAR),
                    dtype=np.uint8,
                )
            a = (mask.astype(np.float32) / 255.0)[:, :, None]
            col = np.array([r, g, b], dtype=np.float32)[None, None, :]
            coat = coat * (1.0 - a) + col * a
            applied_masks += 1

    # Поверх игровых слоёв PeltLayer накладываем ручную CAS-роспись (custom_texture), если она есть
    if has_custom_src:
        custom_im = extract_custom_texture_rgba(household_binary_path, custom_tid)
        if custom_im is not None:
            if custom_im.size != (w, h):
                custom_im = custom_im.resize((w, h), Image.LANCZOS)
            c_arr = np.array(custom_im, dtype=np.float32)
            ca = c_arr[:, :, 3:4] / 255.0
            coat = coat * (1.0 - ca) + c_arr[:, :, :3] * ca
            applied_masks += 1

    if applied_masks == 0:
        return None

    # Мелкая фактура шерсти (high-pass) без перенесения старых пятен с базовой текстуры
    lum_u8 = np.clip(
        base_arr[:, :, 0] * 0.299 + base_arr[:, :, 1] * 0.587 + base_arr[:, :, 2] * 0.114,
        0, 255
    ).astype(np.uint8)
    lum_blur = np.array(Image.fromarray(lum_u8, 'L').filter(ImageFilter.GaussianBlur(radius=2)), dtype=np.float32)
    hp = (lum_u8.astype(np.float32) - lum_blur) / 255.0
    hp_strength = 0.18 if kind == 'werewolf' else 0.45
    detail = np.clip(1.0 + hp * hp_strength, 0.88, 1.12)[:, :, None]
    out_rgb = np.clip(coat * detail, 0, 255)

    # Для оборотней GP12 добавляем фактуру прядей меха, груди, рук и подушечек лап из карты нормалей GP12
    if kind == 'werewolf':
        body_norm = _get_werewolf_body_normal_arr(rig_id, game_dir=game_dir)
        if body_norm is not None:
            half_h = h - (h // 2)
            if body_norm.shape[0] != half_h or body_norm.shape[1] != w:
                bn_im = Image.fromarray(body_norm, 'RGB').resize((w, half_h), Image.BILINEAR)
                bn_arr = np.array(bn_im, dtype=np.float32)
            else:
                bn_arr = body_norm.astype(np.float32)
            nx = (bn_arr[:, :, 0] - 128.0) / 127.0
            ny = (bn_arr[:, :, 1] - 128.0) / 127.0
            nz = (bn_arr[:, :, 2] - 128.0) / 127.0
            strand_light = np.clip(ny * 0.65 + nx * 0.25, -0.55, 0.55)
            crevice = np.clip((1.0 - nz) * 2.8, 0.0, 0.35)
            y0 = h // 2
            body_out = out_rgb[y0:, :, :]
            body_out = body_out * (1.0 + strand_light * 0.42 - crevice * 0.32)[:, :, None]
            body_out = body_out + (np.clip(strand_light, 0.0, 1.0) * 18.0)[:, :, None]
            out_rgb[y0:, :, :] = np.clip(body_out, 0, 255)

    # Сохраняем анатомические участки UV (глаза, пасть, язык, нос, подушечки лап / грива и хвост)
    sx = w / 2048.0
    sy = h / 1024.0
    lum_f = lum_u8.astype(np.float32)
    r_c = base_arr[:, :, 0]
    g_c = base_arr[:, :, 1]
    b_c = base_arr[:, :, 2]
    gb_diff = g_c - b_c
    sat = base_arr[:, :, :3].max(axis=2) - base_arr[:, :, :3].min(axis=2)
    keep = np.zeros((h, w), dtype=np.float32)

    if kind == 'dog':
        y_top = int(round(108 * sy))
        # Пасть/язык/глаза слева (0..385) и розовая пасть/десна справа (1020..1340), не трогая мех 385..640
        for x0_r, x1_r in ((0, 385), (1020, 1340)):
            xa, xb = int(round(x0_r * sx)), int(round(x1_r * sx))
            strip_mask = np.maximum(
                np.clip((205.0 - lum_f[:y_top, xa:xb]) / 45.0, 0.0, 1.0),
                np.clip((sat[:y_top, xa:xb] - 20.0) / 25.0, 0.0, 1.0),
            )
            keep[:y_top, xa:xb] = np.maximum(keep[:y_top, xa:xb], strip_mask)

        # Верхние подушечки лап (640..1020) — только тёмные подушечки
        xp_top0, xp_top1 = int(round(640 * sx)), int(round(1020 * sx))
        keep[:y_top, xp_top0:xp_top1] = np.maximum(
            keep[:y_top, xp_top0:xp_top1],
            np.clip((155.0 - lum_f[:y_top, xp_top0:xp_top1]) / 40.0, 0.0, 1.0),
        )

        yb = int(round(925 * sy))
        xb0, xb1 = int(round(600 * sx)), int(round(960 * sx))
        keep[yb:, xb0:xb1] = np.maximum(
            keep[yb:, xb0:xb1],
            np.clip((190.0 - lum_f[yb:, xb0:xb1]) / 45.0, 0.0, 1.0),
        )

        ym0, ym1 = int(round(415 * sy)), int(round(610 * sy))
        xm1 = int(round(155 * sx))
        keep[ym0:ym1, :xm1] = np.maximum(
            keep[ym0:ym1, :xm1],
            np.clip((95.0 - lum_f[ym0:ym1, :xm1]) / 40.0, 0.0, 1.0),
        )
    elif kind == 'cat':
        # В верхнем левом углу CatSkin.png рыжий мех груди вплотную прилегает к пасти/языку;
        # отличительный признак рыжей шерсти — высокий (G - B >= 18), у дёсен и языка G ~= B.
        ym_h, xm_w = int(round(340 * sy)), int(round(365 * sx))
        not_orange_m = np.clip((14.0 - gb_diff[:ym_h, :xm_w]) / 6.0, 0.0, 1.0)
        pink_or_dark = np.maximum(
            np.clip((r_c[:ym_h, :xm_w] - g_c[:ym_h, :xm_w] - 8.0) / 14.0, 0.0, 1.0),
            np.clip((75.0 - lum_f[:ym_h, :xm_w]) / 30.0, 0.0, 1.0),
        )
        mouth_mask = pink_or_dark * not_orange_m
        # Зубы внутри самой пасти (y < 235, x < 180)
        yt_h, xt_w = int(round(235 * sy)), int(round(180 * sx))
        teeth_alpha = (base_arr[:yt_h, :xt_w, 3] > 10).astype(np.float32)
        teeth_mask = teeth_alpha * np.clip((18.0 - gb_diff[:yt_h, :xt_w]) / 6.0, 0.0, 1.0)
        mouth_mask[:yt_h, :xt_w] = np.maximum(mouth_mask[:yt_h, :xt_w], teeth_mask)
        keep[:ym_h, :xm_w] = np.maximum(keep[:ym_h, :xm_w], mouth_mask)

        # Круги глаз (исключая рыжую шерсть вокруг век)
        yy, xx = np.ogrid[:h, :w]
        not_orange_eye = ~((r_c > g_c + 15.0) & (gb_diff > 15.0))
        rad2 = (76.0 * min(sx, sy)) ** 2
        for cy in (143.0 * sy, 881.0 * sy):
            cx = 658.0 * sx
            eye_in = (((xx - cx) ** 2 + (yy - cy) ** 2) <= rad2) & not_orange_eye
            keep[eye_in] = 1.0

        # Когти справа вверху
        yc1 = int(round(220 * sy))
        xc0, xc1 = int(round(1255 * sx)), int(round(1435 * sx))
        keep[:yc1, xc0:xc1] = 1.0

        # Подушечки лап справа (без рыжей окантовки шерсти вокруг них)
        xp0, xp1 = int(round(1220 * sx)), int(round(1410 * sx))
        for yp0_r, yp1_r in ((300, 405), (620, 725)):
            yp0, yp1 = int(round(yp0_r * sy)), int(round(yp1_r * sy))
            pad_dark = np.clip((105.0 - lum_f[yp0:yp1, xp0:xp1]) / 35.0, 0.0, 1.0)
            pad_not_orange = np.clip((20.0 - gb_diff[yp0:yp1, xp0:xp1]) / 8.0, 0.0, 1.0)
            keep[yp0:yp1, xp0:xp1] = np.maximum(keep[yp0:yp1, xp0:xp1], pad_dark * pad_not_orange)

        # Розовый носик (без рыжей переносицы вокруг него)
        yn0, yn1 = int(round(488 * sy)), int(round(536 * sy))
        xn0, xn1 = int(round(98 * sx)), int(round(132 * sx))
        nose_not_orange = np.clip((14.0 - gb_diff[yn0:yn1, xn0:xn1]) / 6.0, 0.0, 1.0)
        nose_pink_dark = np.maximum(
            np.clip((r_c[yn0:yn1, xn0:xn1] - g_c[yn0:yn1, xn0:xn1] - 6.0) / 14.0, 0.0, 1.0),
            np.clip((75.0 - lum_f[yn0:yn1, xn0:xn1]) / 30.0, 0.0, 1.0),
        )
        keep[yn0:yn1, xn0:xn1] = np.maximum(keep[yn0:yn1, xn0:xn1], nose_pink_dark * nose_not_orange)
    elif kind == 'horse':
        y_mane = int(round(760 * sy))
        x_mane = int(round(512 * sx))
        keep[y_mane:, :x_mane] = 1.0

        yt0, yt1 = int(round(465 * sy)), int(round(560 * sy))
        xt0, xt1 = int(round(1240 * sx)), int(round(1540 * sx))
        keep[yt0:yt1, xt0:xt1] = 1.0

        yh0, yh1 = int(round(425 * sy)), int(round(600 * sy))
        xh1 = int(round(290 * sx))
        keep[yh0:yh1, :xh1] = np.maximum(
            keep[yh0:yh1, :xh1],
            np.clip((55.0 - lum_f[yh0:yh1, :xh1]) / 25.0, 0.0, 1.0),
        )

    keep3 = keep[:, :, None]
    out_rgb = out_rgb * (1.0 - keep3) + base_arr[:, :, :3] * keep3
    out_rgba = np.dstack([
        np.clip(out_rgb, 0, 255).astype(np.uint8),
        (np.full((h, w), 255, dtype=np.uint8) if kind == 'werewolf' else base_arr[:, :, 3].astype(np.uint8)),
    ])

    out_im = Image.fromarray(out_rgba, 'RGBA')
    max_h = 2048 if kind == 'werewolf' else 512
    if w > 1024 or h > max_h:
        out_im = out_im.resize((1024, max_h), Image.LANCZOS)

    buf = BytesIO()
    out_im.save(buf, format='PNG', optimize=False)
    png_bytes = buf.getvalue()

    with _PNG_CACHE_LOCK:
        _PNG_CACHE[cache_key] = png_bytes
        _PNG_CACHE.move_to_end(cache_key)
        while len(_PNG_CACHE) > _MAX_PNG_CACHE:
            _PNG_CACHE.popitem(last=False)

    return png_bytes

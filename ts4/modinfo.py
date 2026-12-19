"""Сборка данных мода: CAS-части, текстуры по ролям, меши, превью, метаданные.

Текстуры декодируются в PNG в дисковый кэш, наружу отдаются имена файлов —
чтобы не гонять многомегабайтные data-URL через JSON.
"""

import hashlib
import os
import re
import struct
import sys
import time
import numpy as np
from PIL import Image

from . import casp, enums, gameindex, images, rcol, rmap, tags as tag_dict, cache_db, dbpf, localthumbcache
from .dbpf import open_package, ResourceKey, IndexEntry

IMAGE_EXECUTOR = None
MESH_EXECUTOR = None

# Determine the root directory of the application.
# In a PyInstaller frozen exe, __file__ points inside sys._MEIPASS (temp dir).
# We want _ROOT to be the directory containing server.exe so caches persist.
if getattr(sys, 'frozen', False):
    _ROOT = os.path.dirname(os.path.abspath(sys.executable))
else:
    _ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


import functools
import threading
from collections import OrderedDict

# Directory sibling package resource index cache (e.g. split volumes CC1..CC5, mesh/recolor pairs)
_DIR_RESOURCE_INDEX = {}
_DIR_INDEX_LOCK = threading.Lock()
_SIBLING_PKG_CACHE = OrderedDict()
_MAX_SIBLING_PKGS = 32

def _get_sibling_package(path):
    with _DIR_INDEX_LOCK:
        if path in _SIBLING_PKG_CACHE:
            _SIBLING_PKG_CACHE.move_to_end(path)
            return _SIBLING_PKG_CACHE[path]
        try:
            spkg = open_package(path)
            if spkg is not None:
                _SIBLING_PKG_CACHE[path] = spkg
                if len(_SIBLING_PKG_CACHE) > _MAX_SIBLING_PKGS:
                    _SIBLING_PKG_CACHE.popitem(last=False)
                return spkg
        except Exception:
            pass
    return None

def _get_dir_resource_map(dir_path):
    if not dir_path or not os.path.isdir(dir_path):
        return None
    try:
        cur_mtime = os.path.getmtime(dir_path)
    except OSError:
        return None

    with _DIR_INDEX_LOCK:
        cached = _DIR_RESOURCE_INDEX.get(dir_path)
        if cached and cached.get('mtime') == cur_mtime:
            return cached.get('map')

    resource_map = {}
    try:
        files = os.listdir(dir_path)
        pkg_files = [f for f in files if f.lower().endswith('.package')]
        if len(pkg_files) > 150:
            with _DIR_INDEX_LOCK:
                _DIR_RESOURCE_INDEX[dir_path] = {'mtime': cur_mtime, 'map': {}}
            return {}

        _MESH_PREFER_LARGEST = (0x015A1849, 0xAC16FBEC, 0x01661233, 0x01D10F34)
        ti_sizes = {}
        for fname in pkg_files:
            full_sp = os.path.join(dir_path, fname)
            try:
                spkg = _get_sibling_package(full_sp)
                if spkg:
                    for entry in spkg.entries:
                        k = entry.key
                        resource_map.setdefault((k.type, k.group, k.instance), (full_sp, k))
                        ti_key = (k.type, k.instance)
                        if k.type in _MESH_PREFER_LARGEST:
                            if entry.memsize > ti_sizes.get(ti_key, -1):
                                ti_sizes[ti_key] = entry.memsize
                                resource_map[ti_key] = (full_sp, k)
                        else:
                            resource_map.setdefault(ti_key, (full_sp, k))
                        if k.instance not in resource_map:
                            resource_map[k.instance] = (full_sp, k)
            except Exception:
                pass
    except Exception:
        pass

    with _DIR_INDEX_LOCK:
        _DIR_RESOURCE_INDEX[dir_path] = {'mtime': cur_mtime, 'map': resource_map}
        if len(_DIR_RESOURCE_INDEX) > 64:
            _DIR_RESOURCE_INDEX.pop(next(iter(_DIR_RESOURCE_INDEX)))

    return resource_map

def _iter_texture_keys(key):
    yield key
    if key.type in enums.TEXTURE_TYPES:
        for t in enums.TEXTURE_TYPES:
            if t != key.type:
                yield type(key)(t, key.group, key.instance)
    elif key.type in (enums.T_GEOM, 0xAC16FBEC):
        alt_t = 0xAC16FBEC if key.type == enums.T_GEOM else enums.T_GEOM
        yield type(key)(alt_t, key.group, key.instance)


def read_resource(pkg, key):
    """Ресурс из самого пакета, иначе из индексов игры, иначе из соседних пакетов.

    -> (bytes, source), где source: package | sibling | game | mods | None.
    """
    if key is None:
        return None, None
    for k in _iter_texture_keys(key):
        entry = pkg.get_entry(k)
        if entry is not None:
            return pkg.read(entry), 'package'

    # Быстрая проверка в индексах игры (оригинальные ресурсы EA base game / DLC)
    for k in _iter_texture_keys(key):
        data, index = gameindex.lookup(k)
        if data:
            return data, index.name

    # Соседние пакеты в текущей папке или на 1-3 уровня выше (максимум 4 уровня)
    pkg_path = getattr(pkg, 'path', None)
    if pkg_path and os.path.isfile(pkg_path):
        curr_dir = os.path.dirname(os.path.abspath(pkg_path))
        for _ in range(4):
            if not curr_dir or not os.path.isdir(curr_dir):
                break
            res_map = _get_dir_resource_map(curr_dir)
            if res_map:
                for k in _iter_texture_keys(key):
                    match = res_map.get((k.type, k.group, k.instance)) or res_map.get((k.type, k.instance)) or res_map.get(k.instance)
                    if match:
                        sp_path, actual_k = match
                        if sp_path != pkg_path:
                            spkg = _get_sibling_package(sp_path)
                            if spkg:
                                s_entry = spkg.get_entry(actual_k)
                                if s_entry is not None:
                                    return spkg.read(s_entry), 'sibling'
            parent = os.path.dirname(curr_dir)
            if not parent or parent == curr_dir:
                break
            curr_dir = parent

    return None, None

@functools.lru_cache(maxsize=16384)
def _has_in_gameindex(k):
    return gameindex.has_key(k)

@functools.lru_cache(maxsize=16384)
def _locate_in_gameindex(k):
    for index in gameindex.indexes():
        name = index.source_package(k)
        if name is not None:
            return index.name, name
    return None, None

def locate_resource(pkg, key):
    """Где лежит ресурс, без чтения байтов. -> (source, package_name)."""
    if key is None:
        return None, None
    for k in _iter_texture_keys(key):
        if pkg.get_entry(k) is not None:
            return 'package', os.path.basename(pkg.path)

    pkg_path = getattr(pkg, 'path', None)
    if pkg_path and os.path.isfile(pkg_path):
        curr_dir = os.path.dirname(os.path.abspath(pkg_path))
        for _ in range(4):
            if not curr_dir or not os.path.isdir(curr_dir):
                break
            res_map = _get_dir_resource_map(curr_dir)
            if res_map:
                for k in _iter_texture_keys(key):
                    match = res_map.get((k.type, k.group, k.instance)) or res_map.get((k.type, k.instance)) or res_map.get(k.instance)
                    if match:
                        sp_path, actual_k = match
                        if sp_path != pkg_path:
                            return 'sibling', os.path.basename(sp_path)
            parent = os.path.dirname(curr_dir)
            if not parent or parent == curr_dir:
                break
            curr_dir = parent

    for k in _iter_texture_keys(key):
        src, name = _locate_in_gameindex(k)
        if src is not None:
            return src, name
    return None, None

from ts4.paths import _ROOT, CACHE_TEX_DIR as CACHE_DIR, CACHE_THUMB_DIR as THUMB_CACHE_DIR, CACHE_MESH_DIR as MESH_CACHE_DIR, CONFIG_FILE


def _fast_image_dimensions(path):
    """Сверхбыстрое чтение размеров WebP/PNG из заголовка файла за 0.05мс без инициализации PIL."""
    try:
        with open(path, 'rb') as f:
            head = f.read(32)
        if head.startswith(b'RIFF') and len(head) >= 30 and head[8:12] == b'WEBP':
            tag = head[12:16]
            if tag == b'VP8 ':
                w = (head[26] | (head[27] << 8)) & 0x3fff
                h = (head[28] | (head[29] << 8)) & 0x3fff
                return w, h
            elif tag == b'VP8L' and len(head) >= 25:
                b1, b2, b3, b4 = head[21:25]
                w = 1 + (((b2 & 0x3f) << 8) | b1)
                h = 1 + (((b4 & 0x0f) << 10) | (b3 << 2) | ((b2 & 0xc0) >> 6))
                return w, h
            elif tag == b'VP8X' and len(head) >= 30:
                w = 1 + (head[24] | (head[25] << 8) | (head[26] << 16))
                h = 1 + (head[27] | (head[28] << 8) | (head[29] << 16))
                return w, h
        elif head.startswith(b'\x89PNG\r\n\x1a\n') and len(head) >= 24:
            import struct
            return struct.unpack('>II', head[16:24])
    except Exception:
        pass
    return 0, 0


def _cache_name_base(pkg, key, role, max_dim=None):
    norm_path = os.path.normcase(os.path.abspath(pkg.path)) if (pkg and getattr(pkg, 'path', None)) else ''
    md_tag = f'|md{int(max_dim)}' if max_dim and int(max_dim) > 0 else ''
    raw = '%s|%s|%s|%s%s' % (norm_path, getattr(pkg, 'mtime', 0), key, role, md_tag)
    return hashlib.md5(raw.encode('utf-8')).hexdigest()[:24]


def _cache_name(pkg, key, role, max_dim=None):
    """Стабильное имя файла кэша (WebP по умолчанию)."""
    base = _cache_name_base(pkg, key, role, max_dim=max_dim)
    # Если уже существует кэш .webp или .png, используем его
    webp_path = os.path.join(CACHE_DIR, base + '.webp')
    if os.path.isfile(webp_path):
        return base + '.webp'
    png_path = os.path.join(CACHE_DIR, base + '.png')
    if os.path.isfile(png_path):
        return base + '.png'
    return base + '.webp'


def _mesh_cache_name(pkg_path, cache_key):
    """Стабильное имя файла кэша для мешей с учетом даты модификации пакета."""
    import hashlib
    try:
        mtime = os.path.getmtime(pkg_path)
    except OSError:
        mtime = 0
    norm_p = os.path.normcase(os.path.abspath(pkg_path)) if pkg_path else ''
    cache_ver = 'v11' if (isinstance(cache_key, tuple) and cache_key and cache_key[0] == 'object') else 'v9'
    raw = '%s|%s|%s|%s' % (cache_ver, norm_p, mtime, repr(cache_key))
    return hashlib.md5(raw.encode('utf-8')).hexdigest()[:24] + '.zsm'


def _is_zsm_valid(cache_file):
    """Returns True if cache_file is a complete, non-truncated ZSM1 binary mesh."""
    if not cache_file or not os.path.isfile(cache_file):
        return False
    try:
        import struct, json
        file_size = os.path.getsize(cache_file)
        if file_size < 12:
            return False
        with open(cache_file, 'rb') as f:
            if f.read(4) != b'ZSM1':
                return False
            json_len = struct.unpack('<I', f.read(4))[0]
            if 8 + json_len > file_size:
                return False
            header = json.loads(f.read(json_len).decode('utf-8'))
        vc = int(header.get('vertexCount') or 0)
        fc = int(header.get('faceCount') or 0)
        if vc < 0 or fc < 0:
            return False
        expected = 8 + json_len + vc * 32 + fc * 12
        if header.get('hasUv2'):
            expected += vc * 8
        if header.get('hasSkinning'):
            expected += vc * 24
        return file_size >= expected
    except Exception:
        return False


def _write_zsm_file(cache_file, header, positions, normals, uvs, indices, skin_indices=None, skin_weights=None, uv2s=None):
    """Writes a ZSM1 binary mesh cache file atomically."""
    import uuid, json, struct, array
    v_count = len(positions) // 3
    if len(normals) < v_count * 3:
        normals = list(normals) + [0.0, 1.0, 0.0] * (v_count - len(normals) // 3)
    elif len(normals) > v_count * 3:
        normals = normals[:v_count * 3]
    if len(uvs) < v_count * 2:
        uvs = list(uvs) + [0.0, 0.0] * (v_count - len(uvs) // 2)
    elif len(uvs) > v_count * 2:
        uvs = uvs[:v_count * 2]
    has_skin = bool(skin_indices and skin_weights and len(skin_indices) == v_count * 4)
    has_uv2 = bool(uv2s and len(uv2s) == v_count * 2)
    header['hasSkinning'] = has_skin
    header['hasUv2'] = has_uv2

    json_bytes = json.dumps(header, separators=(',', ':')).encode('utf-8')
    padding = (4 - (len(json_bytes) % 4)) % 4
    json_bytes += b' ' * padding
    json_len = len(json_bytes)
    tmp = cache_file + '.' + uuid.uuid4().hex
    os.makedirs(os.path.dirname(cache_file), exist_ok=True)
    with open(tmp, 'wb') as f:
        f.write(b'ZSM1')
        f.write(struct.pack('<I', json_len))
        f.write(json_bytes)
        f.write(array.array('f', positions).tobytes())
        f.write(array.array('f', normals).tobytes())
        f.write(array.array('f', uvs).tobytes())
        if has_uv2:
            f.write(array.array('f', uv2s).tobytes())
        f.write(array.array('I', indices).tobytes())
        if has_skin:
            f.write(array.array('H', skin_indices).tobytes())
            f.write(array.array('f', skin_weights).tobytes())
    os.replace(tmp, cache_file)


def _write_geom_group_zsm(cache_file, chosen, merged, meta_extra=None):
    """Builds common ZSM1 metadata header for merged CAS/GEOM submeshes and writes cache_file."""
    has_skin = bool(getattr(merged, 'skin_indices', None)) and bool(getattr(merged, 'skin_weights', None))
    bone_names = list(getattr(merged, 'bone_names', []) or []) if has_skin else []
    if has_skin and not bone_names:
        from .deformers import STANDARD_SIMS4_BONES
        bone_names = list(STANDARD_SIMS4_BONES)

    groups = []
    materials = []
    current_start = 0
    for idx, (_k, geom) in enumerate(chosen):
        count = len(geom.indices)
        if count > 0:
            is_glass = (geom.shader_name in ('SimGlass', 'SimWings'))
            is_wings = (geom.shader_name == 'SimWings')
            is_skin = (geom.shader_name == 'SimSkin')
            groups.append({
                'start': current_start,
                'count': count,
                'materialIndex': len(materials)
            })
            materials.append({
                'name': f'material_{idx}_{geom.shader_name}',
                'shader': geom.shader_name,
                'transparent': is_glass or is_wings,
                'isGlass': is_glass,
                'isWings': is_wings,
                'isSkin': is_skin,
                'opacity': 1.0,
                'has_uvs': bool(geom.uvs)
            })
            current_start += count

    has_uv2 = bool(getattr(merged, 'has_uv2', False) and getattr(merged, 'uv2s', None) and len(merged.uv2s) == merged.vertex_count * 2)
    header = {
        'vertexCount': merged.vertex_count,
        'faceCount': merged.face_count,
        'bounds': merged.bounds,
        'shader': merged.shader_name,
        'hasSkinning': has_skin,
        'hasUv2': has_uv2,
        'boneNames': bone_names,
        'groups': groups,
        'materials': materials
    }
    vids = getattr(merged, 'vertex_ids', None)
    if vids is not None and len(vids) == merged.vertex_count and merged.vertex_count <= 2500:
        header['vertexIds'] = [int(v) for v in vids]
    if meta_extra:
        header.update(meta_extra)
    _write_zsm_file(
        cache_file, header, merged.positions, merged.normals, merged.uvs, merged.indices,
        getattr(merged, 'skin_indices', None), getattr(merged, 'skin_weights', None),
        getattr(merged, 'uv2s', None) if has_uv2 else None,
    )
    return cache_file


def geom_mesh_zsm(full_path, geom_inst, lod=0):
    """Extracts a direct T_GEOM override by instance ID (selecting LOD by vertex count/size) to ZSM1."""
    if not full_path or not os.path.isfile(full_path):
        return None
    g_int = int(geom_inst)
    lod_int = max(0, int(lod or 0))
    cache_key = ('direct_geom', g_int, lod_int)
    cache_file = os.path.join(MESH_CACHE_DIR, _mesh_cache_name(full_path, cache_key))
    if os.path.exists(cache_file):
        return cache_file

    pkg = open_package(full_path)
    if not pkg:
        return None
    matches = [e for e in pkg.entries if e.key.type == enums.T_GEOM and e.key.instance == g_int]
    if not matches:
        return None

    parsed_lods = []
    for e in matches:
        try:
            raw = pkg.read_key(e.key)
            gms = rcol.geoms_from_resource(raw)
            if not gms:
                continue
            vc_total = sum(int(getattr(g, 'vertex_count', 0) or (len(g.positions) // 3)) for g in gms)
            parsed_lods.append((vc_total, len(raw), e.key, gms))
        except Exception:
            continue
    if not parsed_lods:
        return None

    parsed_lods.sort(key=lambda x: (x[0], x[1]), reverse=True)
    idx = min(lod_int, len(parsed_lods) - 1)
    _vc, _sz, key, gms = parsed_lods[idx]
    merged = rcol.merge_geoms(gms)
    if merged is None or not merged.positions:
        return None

    chosen = [(key, g) for g in gms]
    return _write_geom_group_zsm(cache_file, chosen, merged, meta_extra={
        'partIndex': 0,
        'lod': idx,
        'lodLevels': list(range(len(parsed_lods))),
        'meshSource': 'package',
        'submeshCount': len(chosen),
        'variantCount': len(parsed_lods),
    })


from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
import threading

_RAM_TEXTURE_CACHE = OrderedDict()
_MAX_RAM_TEXTURE_CACHE = 1024

_RAM_BYTES_CACHE = OrderedDict()
_MAX_RAM_BYTES_COUNT = 384
_RAM_LOCK = threading.Lock()
_DISK_WRITE_EXECUTOR = ThreadPoolExecutor(max_workers=2)
_WEBP_BG_EXECUTOR = ThreadPoolExecutor(max_workers=2)


def _flush_texture_to_disk(tmp_path, target_path, raw_bytes):
    """Асинхронная запись закодированной текстуры на диск, не блокирующая HTTP-ответ."""
    import time
    try:
        with open(tmp_path, 'wb') as f:
            f.write(raw_bytes)
        for attempt in range(5):
            try:
                os.replace(tmp_path, target_path)
                break
            except Exception:
                if attempt == 4:
                    try:
                        if os.path.exists(target_path):
                            os.remove(target_path)
                        os.rename(tmp_path, target_path)
                    except Exception:
                        try:
                            if os.path.exists(tmp_path):
                                os.remove(tmp_path)
                        except Exception:
                            pass
                time.sleep(0.02 * (attempt + 1))
        _cleanup_cache_if_needed()
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except Exception:
            pass

_GEOM_MAT_CACHE = OrderedDict()
_MAX_GEOM_MAT_CACHE = 1024
_GEOM_MAT_LOCK = threading.Lock()



def get_ram_texture_bytes(file_name):
    """Получить сырые байты текстуры прямо из RAM без обращения к диску."""
    with _RAM_LOCK:
        if file_name in _RAM_BYTES_CACHE:
            _RAM_BYTES_CACHE.move_to_end(file_name)
            return _RAM_BYTES_CACHE[file_name]
    
    file_path = os.path.join(CACHE_DIR, file_name)
    if os.path.isfile(file_path):
        try:
            with open(file_path, 'rb') as f:
                data = f.read()
            with _RAM_LOCK:
                _RAM_BYTES_CACHE[file_name] = data
                if len(_RAM_BYTES_CACHE) > _MAX_RAM_BYTES_COUNT:
                    _RAM_BYTES_CACHE.popitem(last=False)
            return data
        except Exception:
            pass
    return None


_IN_FLIGHT_DECODES = {}
_IN_FLIGHT_LOCK = threading.Lock()

def wait_in_flight_decode(name, timeout=2.5):
    """Ожидание завершения фонового декодирования текстуры другим потоком."""
    if not name:
        return False
    with _IN_FLIGHT_LOCK:
        evt = _IN_FLIGHT_DECODES.get(name)
    if evt is not None:
        evt.wait(timeout=timeout)
        return True
    return False


_NEGATIVE_TEXTURES = set()
_BLANK_TRANSPARENT_TEXTURES = set()
_MAX_NEGATIVE_TEXTURES = 20000


def _encode_webp_bg(name, path, img, role):
    """Фоновое сжатие уже отданного в 3D-превью изображения в WebP для компактного RAM/диск-кэша."""
    import uuid
    from io import BytesIO
    try:
        buf = BytesIO()
        if role == 'NormalMap':
            img.save(buf, format='WEBP', quality=94, method=0)
        else:
            img.save(buf, format='WEBP', quality=88, method=0)
        encoded_bytes = buf.getvalue()
        if encoded_bytes:
            size = len(encoded_bytes)
            res_obj = {'file': name, 'width': img.width, 'height': img.height, 'size_bytes': size}
            with _RAM_LOCK:
                _RAM_BYTES_CACHE[name] = encoded_bytes
                if len(_RAM_BYTES_CACHE) > _MAX_RAM_BYTES_COUNT:
                    _RAM_BYTES_CACHE.popitem(last=False)
                _RAM_TEXTURE_CACHE[name] = res_obj
                _RAM_TEXTURE_CACHE.move_to_end(name)
                if len(_RAM_TEXTURE_CACHE) > _MAX_RAM_TEXTURE_CACHE:
                    _RAM_TEXTURE_CACHE.popitem(last=False)
            tmp = path + '.' + uuid.uuid4().hex
            try:
                _DISK_WRITE_EXECUTOR.submit(_flush_texture_to_disk, tmp, path, encoded_bytes)
            except Exception:
                _flush_texture_to_disk(tmp, path, encoded_bytes)
    except Exception:
        pass


def is_negative_texture(file_name):
    """Проверка, известна ли карта как пустая/недоступная без повторного декодирования."""
    return bool(file_name and file_name in _NEGATIVE_TEXTURES)


def is_blank_transparent_texture(file_name):
    """True, если текстура существует, успешно декодировалась и намеренно полностью прозрачна."""
    return bool(file_name and file_name in _BLANK_TRANSPARENT_TEXTURES)


def _remember_negative_texture(name, blank_transparent=False):
    """Запоминает, что карта пустая/нераспознаваемая, чтобы не декодировать её заново."""
    if len(_NEGATIVE_TEXTURES) >= _MAX_NEGATIVE_TEXTURES:
        _NEGATIVE_TEXTURES.clear()
        _BLANK_TRANSPARENT_TEXTURES.clear()
    _NEGATIVE_TEXTURES.add(name)
    if blank_transparent:
        _BLANK_TRANSPARENT_TEXTURES.add(name)


def texture_png(pkg, key, role='DiffuseMap', max_dim=None, fast_3d=False):
    """Декод текстуры в WebP/PNG-кэш и RAM-кэш. -> {'file', 'width', 'height', 'size_bytes'} или None."""
    if key is None:
        return None
    name = _cache_name(pkg, key, role, max_dim=max_dim)
    if name in _NEGATIVE_TEXTURES:
        return None
    with _RAM_LOCK:
        if name in _RAM_TEXTURE_CACHE:
            cached_meta = _RAM_TEXTURE_CACHE[name]
            _RAM_TEXTURE_CACHE.move_to_end(name)
            return cached_meta

    path = os.path.join(CACHE_DIR, name)
    if os.path.isfile(path):
        try:
            size = os.path.getsize(path)
            if size > 0:
                w, h = _fast_image_dimensions(path)
                res = {'file': name, 'width': w, 'height': h, 'size_bytes': size}
                with _RAM_LOCK:
                    _RAM_TEXTURE_CACHE[name] = res
                    _RAM_TEXTURE_CACHE.move_to_end(name)
                    if len(_RAM_TEXTURE_CACHE) > _MAX_RAM_TEXTURE_CACHE:
                        _RAM_TEXTURE_CACHE.popitem(last=False)
                # Если файл умеренного размера, сразу затягиваем в RAM-кэш байт
                if size < 4 * 1024 * 1024:
                    with _RAM_LOCK:
                        need_read = name not in _RAM_BYTES_CACHE
                    if need_read:
                        try:
                            with open(path, 'rb') as f:
                                b_data = f.read()
                            with _RAM_LOCK:
                                _RAM_BYTES_CACHE[name] = b_data
                                if len(_RAM_BYTES_CACHE) > _MAX_RAM_BYTES_COUNT:
                                    _RAM_BYTES_CACHE.popitem(last=False)
                        except Exception:
                            pass
                return res
        except Exception:
            pass

    # Координация потоков: если эта текстура уже декодируется другим потоком (например, фоновым пре-декодом),
    # ждем завершения вместо параллельного повторного чтения и блокировки файла на Windows!
    my_evt = None
    with _IN_FLIGHT_LOCK:
        if name in _IN_FLIGHT_DECODES:
            evt = _IN_FLIGHT_DECODES[name]
        else:
            evt = threading.Event()
            _IN_FLIGHT_DECODES[name] = evt
            my_evt = evt

    if my_evt is None:
        evt.wait(timeout=20.0)
        with _RAM_LOCK:
            if name in _RAM_TEXTURE_CACHE:
                _RAM_TEXTURE_CACHE.move_to_end(name)
                return _RAM_TEXTURE_CACHE[name]
        if os.path.isfile(path):
            try:
                size = os.path.getsize(path)
                if size > 0:
                    w, h = _fast_image_dimensions(path)
                    res = {'file': name, 'width': w, 'height': h, 'size_bytes': size}
                    with _RAM_LOCK:
                        _RAM_TEXTURE_CACHE[name] = res
                        _RAM_TEXTURE_CACHE.move_to_end(name)
                        if len(_RAM_TEXTURE_CACHE) > _MAX_RAM_TEXTURE_CACHE:
                            _RAM_TEXTURE_CACHE.popitem(last=False)
                    return res
            except Exception:
                pass
        # Если первый поток по какой-то причине не закончил, берем управление на себя
        with _IN_FLIGHT_LOCK:
            if name not in _IN_FLIGHT_DECODES:
                my_evt = threading.Event()
                _IN_FLIGHT_DECODES[name] = my_evt

    try:
        res = read_resource(pkg, key)
        data, _source = res if res else (None, None)
        if not data:
            return None

        img = _decode_for_role(data, role)
        if img is None:
            _remember_negative_texture(name)
            return None
        if img.mode != 'RGBA':
            img = img.convert('RGBA')
        if role == 'EmissionMap':
            img = _normalize_emission_alpha(img)
        if max_dim and int(max_dim) > 0 and max(img.width, img.height) > int(max_dim):
            from PIL import Image
            md = int(max_dim)
            img = img.copy()
            img.thumbnail((md, md), Image.BILINEAR)
        if _is_blank(img, role):
            # Пустая карта (намеренно 100% прозрачная, но валидная)
            _remember_negative_texture(name, blank_transparent=True)
            return None
        if role in ('DiffuseMap', 'ShadowMap'):
            img = _clear_transparent_color(img)

        if fast_3d:
            from io import BytesIO
            try:
                buf_fast = BytesIO()
                img.save(buf_fast, format='PNG', compress_level=1, optimize=False)
                fast_bytes = buf_fast.getvalue()
                if fast_bytes:
                    res_obj = {'file': name, 'width': img.width, 'height': img.height, 'size_bytes': len(fast_bytes)}
                    with _RAM_LOCK:
                        _RAM_BYTES_CACHE[name] = fast_bytes
                        if len(_RAM_BYTES_CACHE) > _MAX_RAM_BYTES_COUNT:
                            _RAM_BYTES_CACHE.popitem(last=False)
                        _RAM_TEXTURE_CACHE[name] = res_obj
                        _RAM_TEXTURE_CACHE.move_to_end(name)
                        if len(_RAM_TEXTURE_CACHE) > _MAX_RAM_TEXTURE_CACHE:
                            _RAM_TEXTURE_CACHE.popitem(last=False)
                    try:
                        _WEBP_BG_EXECUTOR.submit(_encode_webp_bg, name, path, img, role)
                    except Exception:
                        pass
                    return res_obj
            except Exception:
                pass

        encoded_bytes = None
        import uuid
        from io import BytesIO

        try:
            # WebP кодирование работает в 10 раз быстрее чем PNG
            buf = BytesIO()
            if role == 'NormalMap':
                img.save(buf, format='WEBP', quality=94, method=0)
            else:
                img.save(buf, format='WEBP', quality=88, method=0)
            encoded_bytes = buf.getvalue()

            # КРИТИЧНО: сразу отдаем в RAM-кэш байт до записи на диск, чтобы HTTP-поток
            # мог мгновенно отдать текстуру клиенту без задержек дискового ввода-вывода!
            if encoded_bytes:
                size = len(encoded_bytes)
                res_obj = {'file': name, 'width': img.width, 'height': img.height, 'size_bytes': size}
                with _RAM_LOCK:
                    _RAM_BYTES_CACHE[name] = encoded_bytes
                    if len(_RAM_BYTES_CACHE) > _MAX_RAM_BYTES_COUNT:
                        _RAM_BYTES_CACHE.popitem(last=False)
                    _RAM_TEXTURE_CACHE[name] = res_obj
                    _RAM_TEXTURE_CACHE.move_to_end(name)
                    if len(_RAM_TEXTURE_CACHE) > _MAX_RAM_TEXTURE_CACHE:
                        _RAM_TEXTURE_CACHE.popitem(last=False)

                tmp = path + '.' + uuid.uuid4().hex
                try:
                    _DISK_WRITE_EXECUTOR.submit(_flush_texture_to_disk, tmp, path, encoded_bytes)
                except Exception:
                    _flush_texture_to_disk(tmp, path, encoded_bytes)
                return res_obj
        except Exception:
            # Fallback to PNG if WebP fails for any reason
            try:
                name = _cache_name_base(pkg, key, role, max_dim=max_dim) + '.png'
                path = os.path.join(CACHE_DIR, name)
                buf_png = BytesIO()
                img.save(buf_png, format='PNG', compress_level=1, optimize=False)
                png_bytes = buf_png.getvalue()
                if png_bytes:
                    with _RAM_LOCK:
                        _RAM_BYTES_CACHE[name] = png_bytes
                        if len(_RAM_BYTES_CACHE) > _MAX_RAM_BYTES_COUNT:
                            _RAM_BYTES_CACHE.popitem(last=False)
                    tmp = path + '.' + uuid.uuid4().hex
                    try:
                        _DISK_WRITE_EXECUTOR.submit(_flush_texture_to_disk, tmp, path, png_bytes)
                    except Exception:
                        _flush_texture_to_disk(tmp, path, png_bytes)
                    encoded_bytes = png_bytes
            except Exception:
                pass

        size = len(encoded_bytes) if encoded_bytes else (os.path.getsize(path) if (os.path.exists(path) and os.path.getsize(path) > 0) else 0)
        res = {'file': name, 'width': img.width, 'height': img.height, 'size_bytes': size}
        
        with _RAM_LOCK:
            _RAM_TEXTURE_CACHE[name] = res
            _RAM_TEXTURE_CACHE.move_to_end(name)
            if len(_RAM_TEXTURE_CACHE) > _MAX_RAM_TEXTURE_CACHE:
                _RAM_TEXTURE_CACHE.popitem(last=False)
        return res
    finally:
        if my_evt is not None:
            with _IN_FLIGHT_LOCK:
                _IN_FLIGHT_DECODES.pop(name, None)
            my_evt.set()




_last_cleanup = 0
_cleanup_lock = threading.Lock()
_cleanup_running = False
def _cleanup_cache_if_needed():
    global _last_cleanup, _cleanup_running
    now = time.time()
    if now - _last_cleanup < 60:
        return
    with _cleanup_lock:
        if _cleanup_running or (time.time() - _last_cleanup < 60):
            return
        _last_cleanup = time.time()
        _cleanup_running = True

    def _run_cleanup():
        global _cleanup_running
        try:
            limit_tex = 100
            limit_thumb = 300
            limit_mesh = 100
            try:
                config_path = CONFIG_FILE
                if os.path.isfile(config_path):
                    import json
                    with open(config_path, 'r', encoding='utf-8') as f:
                        cfg = json.load(f)
                        if cfg:
                            if 'cacheSizeLimit' in cfg: limit_tex = cfg['cacheSizeLimit']
                            if 'thumbCacheSizeLimit' in cfg: limit_thumb = cfg['thumbCacheSizeLimit']
                            if 'meshCacheSizeLimit' in cfg: limit_mesh = cfg['meshCacheSizeLimit']
            except Exception:
                pass

            def _clean_dir(d, limit_mb):
                if not os.path.exists(d): return
                limit_bytes = limit_mb * 1024 * 1024
                total_size = 0
                files = []
                with os.scandir(d) as it:
                    for entry in it:
                        if entry.is_file():
                            try:
                                st = entry.stat()
                                total_size += st.st_size
                                files.append((st.st_mtime, entry.path, st.st_size))
                            except Exception:
                                pass
                if total_size > limit_bytes:
                    files.sort(key=lambda x: x[0])
                    target_size = limit_bytes * 0.9
                    for _mtime, fp, size in files:
                        try:
                            os.unlink(fp)
                            total_size -= size
                        except Exception:
                            pass
                        if total_size <= target_size:
                            break

            _clean_dir(CACHE_DIR, limit_tex)
            _clean_dir(THUMB_CACHE_DIR, limit_thumb)
            _clean_dir(MESH_CACHE_DIR, limit_mesh)
        finally:
            _cleanup_running = False

    threading.Thread(target=_run_cleanup, daemon=True).start()


def region_sets(region_map):
    """RegionMap -> {(type, group, instance): (frozenset регионов, макс. слой)}.

    Ключи причёски под разные состояния шляпы перечислены в пересекающихся
    наборах регионов; ключ, покрывающий все регионы, — вариант без шляпы.
    """
    if not region_map:
        return {}
    out = {}
    for block in region_map.get('blocks', ()):
        region = block.get('regionName')
        layer = block.get('layer', 0.0)
        for key in block.get('keys', ()):
            ident = (key.type, key.group, key.instance)
            regions, best = out.get(ident, (set(), layer))
            regions.add(region)
            out[ident] = (regions, max(best, layer))
    return {k: (frozenset(v[0]), v[1]) for k, v in out.items()}


def select_geoms(entries, region_map=None):
    return list(entries)
    """Отбор мешей для предпросмотра из [(key, geom), ...].

    Ключи одного LOD бывают двух видов: альтернативные состояния одного
    элемента (причёска под шляпу) и отдельные части (комбинезон + колено +
    голень). Отличаем по RegionMap: если набор регионов одного ключа строго
    вложен в набор другого — это состояние того же элемента, берём внешний.
    Без RegionMap собираем все части.
    """
    regions = region_sets(region_map)
    if not regions:
        return list(entries)

    def coverage(item):
        info = regions.get((item[0].type, item[0].group, item[0].instance))
        return info if info else (frozenset(), 0.0)

    # Сначала более широкое покрытие и более высокий слой.
    ranked = sorted(entries,
                    key=lambda kg: (len(coverage(kg)[0]), coverage(kg)[1]),
                    reverse=True)
    chosen = []
    for key, geom in ranked:
        mine = coverage((key, geom))[0]
        superseded = any(
            mine and mine < coverage(other)[0]
            for other in chosen
        )
        if superseded:
            continue
        chosen.append((key, geom))
    return chosen


# Категории, у которых меш закрывает кожу и её надо вырезать у манекена.
COVERING_BODY_TYPES = frozenset((
    'Top', 'Bottom', 'Body', 'Socks', 'Tights', 'Gloves',
))
# Размер маски тела. Развёртка CAS у TS4 вертикальная 1:2.
MASK_WIDTH = 1024
MASK_HEIGHT = 2048
# Запас по краям, чтобы кожа не выглядывала из-под шва одежды.
MASK_DILATE = 0
# Если маска закрывает почти всё — она недостоверна, лучше не применять.
MASK_MAX_COVER = 0.9


def body_mask_png(pkg, part_info, lod=0):
    """Маска скрытой кожи: растеризация UV-треугольников меша одежды.

    Манекен и CAS-часть делят одну развёртку тела, поэтому UV одежды прямо
    указывают, какие места кожи не видны. Маска отдаётся как alphaMap:
    255 — кожу видно, 0 — закрыта одеждой.
    """
    part = part_info.part
    if part.body_type_name not in COVERING_BODY_TYPES:
        return None
    name = _cache_name(pkg, part_info.key, 'BodyMask%d' % lod)
    path = os.path.join(CACHE_DIR, name)
    if os.path.isfile(path):
        return {'file': name, 'width': MASK_WIDTH, 'height': MASK_HEIGHT,
                'coverRatio': _mask_cover_ratio(path)}
    levels = part_info.available_lod_levels(pkg)
    if not levels:
        return None
    target = min(part_info.meshes,
                 key=lambda m: abs(m['level'] - lod) if m['level'] in levels else 99)
    entries = []
    for key in target['keys']:
        data, _src = read_resource(pkg, key)
        if not data:
            continue
        for geom in rcol.geoms_from_resource(data):
            entries.append((key, geom))
    chosen = select_geoms(entries, _region_map_of(pkg, part))
    return _rasterize_mask(chosen, path, name)


def _mask_cover_ratio(path):
    """Доля вырезанной площади у готовой маски на диске."""
    try:
        import numpy as np
        from PIL import Image
        with Image.open(path) as im:
            arr = np.asarray(im.convert('L'))
        return round(float((arr < 128).mean()), 4)
    except Exception:
        return 0.0


def _region_map_of(pkg, part):
    """Разобранный RegionMap части или None."""
    data, _src = read_resource(pkg, part.region_map_key())
    return rmap.parse(data) if data else None


def _rasterize_mask(chosen, path, name):
    """UV-треугольники -> PNG-маска: 0 там, где кожа закрыта."""
    if not chosen:
        return None
    try:
        import numpy as np
        from PIL import Image, ImageDraw, ImageFilter
        covered = Image.new('L', (MASK_WIDTH, MASK_HEIGHT), 0)
        draw = ImageDraw.Draw(covered)
        drawn = 0
        for _key, geom in chosen:
            uvs = geom.uvs
            if not uvs or len(uvs) // 2 != geom.vertex_count:
                continue
            # Меш отдаётся с UV в виде 1-v; возвращаем в развёртку TS4.
            xs = [uvs[i * 2] * MASK_WIDTH for i in range(geom.vertex_count)]
            ys = [(1.0 - uvs[i * 2 + 1]) * MASK_HEIGHT
                  for i in range(geom.vertex_count)]
            idx = geom.indices
            for t in range(0, len(idx) - 2, 3):
                a, b, c = idx[t], idx[t + 1], idx[t + 2]
                draw.polygon([(xs[a], ys[a]), (xs[b], ys[b]), (xs[c], ys[c])],
                             fill=255)
                drawn += 1
        if not drawn:
            return None
        if MASK_DILATE > 0:
            covered = covered.filter(ImageFilter.MaxFilter(MASK_DILATE * 2 + 1))
        arr = np.asarray(covered)
        cover_ratio = float((arr > 127).mean())
        if cover_ratio <= 0.001 or cover_ratio >= MASK_MAX_COVER:
            return None
        # alphaMap в three.js читает зелёный канал: 255 — видно, 0 — вырезано.
        visible = (255 - arr).astype(np.uint8)
        Image.fromarray(visible, 'L').save(path, format='PNG', optimize=False)
        return {'file': name, 'width': MASK_WIDTH, 'height': MASK_HEIGHT,
                'coverRatio': round(cover_ratio, 4)}
    except Exception:
        return None


def _clear_transparent_color(img):
    """Погасить цвет в прозрачных пикселях.

    RLE2 заполняет невидимые области зелёным; при билинейной фильтрации
    он проступает зелёным ореолом по краям прядей волос.
    """
    try:
        import numpy as np
        from PIL import Image
        from . import images
        if isinstance(img, Image.Image):
            arr = np.array(img)
            images._numba_clear_transparent(arr)
            return Image.fromarray(arr, 'RGBA')
        elif isinstance(img, np.ndarray):
            images._numba_clear_transparent(img)
            return img
        return img
    except Exception:
        return img


def _normalize_emission_alpha(img):
    """Restores alpha from max RGB channel when an EmissionMap stores glow RGB with alpha == 0."""
    try:
        import numpy as np
        from PIL import Image
        if isinstance(img, Image.Image):
            rgba = img if img.mode == 'RGBA' else img.convert('RGBA')
            arr = np.array(rgba, copy=True)
            if arr.shape[-1] == 4 and arr[:, :, 3].max() == 0 and arr[:, :, :3].max() > 0:
                arr[:, :, 3] = arr[:, :, :3].max(axis=-1)
                return Image.fromarray(arr, 'RGBA')
            return rgba
        elif isinstance(img, np.ndarray) and img.ndim == 3 and img.shape[-1] == 4:
            if img[:, :, 3].max() == 0 and img[:, :, :3].max() > 0:
                out = img.copy()
                out[:, :, 3] = out[:, :, :3].max(axis=-1)
                return out
        return img
    except Exception:
        return img


def _is_blank(img, role=None):
    """Полностью прозрачная карта — толку от неё нет."""
    try:
        import numpy as np
        arr = np.asarray(img)
        if arr.shape[-1] == 4:
            if role in ('SpecularMap', 'SpecularMask'):
                # В спекуляре и маске важны и цвет, и альфа.
                # Карта считается пустой только если во ВСЕХ пикселях alpha == 0 и RGB == 0 (или transparent green)
                has_content = (arr[:, :, 3] > 0) | (arr[:, :, 0] > 0) | (arr[:, :, 2] > 0) | ((arr[:, :, 1] > 0) & (arr[:, :, 1] != 162))
                return not bool(has_content.any())
            elif role == 'EmissionMap':
                has_rgb = (arr[:, :, 0] > 0) | (arr[:, :, 1] > 0) | (arr[:, :, 2] > 0)
                return not bool(has_rgb.any())
            else:
                alpha = arr[:, :, 3]
                return not bool((alpha > 0).any())
        return False
    except Exception:
        return False


def _decode_for_role(data, role):
    """Роль влияет на декод: спекуляр в RLES лежит отдельным слоем, нормаль — упакована."""
    if role == 'SpecularMap':
        if bytes(data[4:8]) == b'RLES':
            diff_arr, _ = images.decode_rle_dual(data)
            if diff_arr is not None:
                return Image.fromarray(diff_arr, 'RGBA')
        return images.decode_texture(data)
    if role == 'SpecularMask':
        if bytes(data[4:8]) == b'RLES':
            _, spec_arr = images.decode_rle_dual(data)
            if spec_arr is not None:
                mask_rgb = np.dstack([spec_arr[:, :, 3], spec_arr[:, :, 3], spec_arr[:, :, 3], np.full(spec_arr.shape[:2], 255, dtype=np.uint8)])
                return Image.fromarray(mask_rgb, 'RGBA')
        mask_img = images.decode_specular_layer(data) if bytes(data[4:8]) == b'RLES' else None
        return mask_img
    if role == 'NormalMap':
        img = images.decode_texture(data)
        return images.unpack_normal_map(img) if img is not None else None
    return images.decode_texture(data)


# Шероховатость там, где спекуляр-карта прозрачна: матовая поверхность.
NEUTRAL_ROUGHNESS = 235


def _specular_to_roughness(mask_img, spec_img):
    if spec_img is None and mask_img is None:
        return None
    try:
        import numpy as np
        from PIL import Image
        
        if mask_img is not None:
            mask_arr = np.asarray(mask_img.convert('RGBA'))
            alpha_ch = mask_arr[:, :, 3]
            # Если альфа-канал имеет прозрачность, значит маска нарисована в нем.
            # Если он полностью непрозрачный (255), значит маска нарисована в RGB (используем красный канал).
            if alpha_ch.min() < 255:
                mask_intensity = alpha_ch.astype(np.float32) / 255.0
            else:
                mask_intensity = mask_arr[:, :, 0].astype(np.float32) / 255.0
        else:
            if spec_img is not None:
                mask_intensity = np.ones((spec_img.height, spec_img.width), dtype=np.float32)
            else:
                return None
                
        if spec_img is not None:
            spec_arr = np.asarray(spec_img.convert('RGBA'))
            smoothness = spec_arr[:, :, 0].astype(np.float32)
            strength = spec_arr[:, :, 1].astype(np.float32) / 255.0
        else:
            smoothness = np.full(mask_intensity.shape, 128, dtype=np.float32)
            strength = np.ones(mask_intensity.shape, dtype=np.float32)
            
        # Убедимся, что размеры совпадают
        if mask_intensity.shape != smoothness.shape:
            # RLES блоки всегда одного размера, но на всякий случай
            return spec_img or mask_img
            
        rough_surf = 255.0 - smoothness
        active_shine = mask_intensity * strength
        final_rough = (active_shine * rough_surf + (1.0 - active_shine) * 255.0).astype(np.uint8)
        
        out = np.dstack([final_rough, final_rough, final_rough, np.full(final_rough.shape, 255, dtype=np.uint8)])
        return Image.fromarray(out, 'RGBA')
    except Exception as e:
        print("Error processing specular:", e)
        return spec_img or mask_img


def thumbnail_bytes(pkg, key):
    """Миниатюра как есть (JPEG/PNG) -> (bytes, mime) или None."""
    res = read_resource(pkg, key)
    data, _source = res if res else (None, None)
    if not data:
        return None
    return thumbnail_bytes_from_data(data)

def thumbnail_bytes_from_data(data):
    if not data:
        return None
    from . import images
    # 1. DDS or TS4 texture format headers:
    if data.startswith(b'DDS ') or data.startswith(b'DST') or data.startswith(b'RLE') or data.startswith(b'LRLE'):
        img = images.decode_texture(data)
        if img is not None:
            from io import BytesIO
            buf = BytesIO()
            img.convert('RGBA').save(buf, format='PNG')
            return buf.getvalue(), 'image/png'

    # 1.5 TS4 Thumbnail with embedded ALFA channel (ALFA chunk)
    alfa_idx = data.find(b'ALFA')
    if 0 <= alfa_idx <= 128 and len(data) > alfa_idx + 8:
        try:
            import struct
            from io import BytesIO
            from PIL import Image
            alpha_len = struct.unpack('>I', data[alfa_idx+4:alfa_idx+8])[0]
            if 0 < alpha_len <= len(data) - (alfa_idx + 8):
                alpha_bytes = data[alfa_idx+8 : alfa_idx+8+alpha_len]
                color_img = Image.open(BytesIO(data)).convert('RGB')
                alpha_img = Image.open(BytesIO(alpha_bytes))
                if alpha_img.mode != 'L':
                    alpha_mask = alpha_img.getchannel('A') if 'A' in alpha_img.mode else alpha_img.convert('L')
                else:
                    alpha_mask = alpha_img
                if alpha_mask.size != color_img.size:
                    alpha_mask = alpha_mask.resize(color_img.size, Image.Resampling.LANCZOS)
                rgba_img = color_img.copy()
                rgba_img.putalpha(alpha_mask)
                buf = BytesIO()
                rgba_img.save(buf, format='PNG')
                return buf.getvalue(), 'image/png'
        except Exception:
            pass

    # 2. Real JPEG (starts near the beginning, e.g. offset <= 64):
    at = data.find(images.JPG_MAGIC)
    if 0 <= at <= 64:
        return bytes(data[at:]), 'image/jpeg'

    # 3. Real PNG (starts near the beginning, e.g. offset <= 64):
    at = data.find(images.PNG_MAGIC)
    if 0 <= at <= 64:
        return bytes(data[at:]), 'image/png'

    # 4. Fallback texture decoder:
    img = images.decode_texture(data)
    if img is not None:
        from io import BytesIO
        buf = BytesIO()
        img.convert('RGBA').save(buf, format='PNG')
        return buf.getvalue(), 'image/png'

    # 5. Last resort JPEG check with verification:
    if at >= 0:
        try:
            from PIL import Image
            import io
            test_img = Image.open(io.BytesIO(data[at:]))
            test_img.verify()
            return bytes(data[at:]), 'image/jpeg'
        except Exception:
            pass

    return None


def detect_author(rel_path, filename):
    """Автор из имени файла или папки: [Author], либо первый значимый токен."""
    match = re.search(r'\[([^\]]+)\]', filename) or re.search(r'\[([^\]]+)\]', rel_path)
    if match:
        return match.group(1).strip()
    parts = rel_path.replace('\\', '/').split('/')
    if len(parts) > 1 and parts[0] not in ('.', ''):
        folder = re.sub(r'^[!#\s]+', '', parts[0]).strip()
        if folder:
            return folder.split(' - ')[0].split('_')[0]
    clean = re.sub(r'^[!#\s]+', '', filename)
    token = clean.split('_')[0].split('-')[0].strip()
    if len(token) > 2 and not token.isdigit() and token.lower() not in (
            'mod', 'sims4', 'bg', 'cas', 'default', 'the'):
        return token
    return 'Неизвестный автор'


class PartInfo(object):
    """CAS-часть с разрешёнными ролями текстур, мешами и превью."""

    __slots__ = ('index', 'part', 'key', 'textures', 'meshes', 'thumb_key',
                 'region_map', '_textures_resolved')

    def __init__(self, index, part, key):
        self.index = index
        self.part = part
        self.key = key
        self.textures = part.texture_keys()
        self.meshes = part.mesh_keys()
        self.thumb_key = None
        self.region_map = None
        self._textures_resolved = False

    @property
    def lod_levels(self):
        """Уровни, объявленные в CASP (ключи GEOM могут быть в другом пакете)."""
        return sorted(m['level'] for m in self.meshes if m['keys'])

    def available_lod_levels(self, pkg):
        """Уровни, чьи GEOM доступны — в пакете, в игре или в другом моде."""
        out = []
        is_overlay_cat = bool(getattr(self, 'part', None) and getattr(self.part, 'body_type_name', None) and enums.overlay_target(self.part.body_type_name) != 'unknown')
        for m in self.meshes:
            for key in m['keys']:
                in_pkg = (pkg.get_entry(key) is not None
                        or (getattr(key, 'type', None) == 0x015A1849 and pkg.get_entry(ResourceKey(0xAC16FBEC, key.group, key.instance)) is not None)
                        or (getattr(key, 'type', None) == 0xAC16FBEC and pkg.get_entry(ResourceKey(0x015A1849, key.group, key.instance)) is not None))
                if in_pkg or (not is_overlay_cat and _has_in_gameindex(key)):
                    out.append(m['level'])
                    break
        return sorted(out)

    def mesh_source(self, pkg, cache=None):
        """Откуда берётся геометрия: package | game | mods | None."""
        for m in self.meshes:
            for key in m['keys']:
                source, _name = cache.get(key) if cache and key in cache else locate_resource(pkg, key)
                if source is not None:
                    return source
        return None

    def mesh_origin(self, pkg, cache=None):
        """Имя файла, откуда берётся геометрия — для подписи в интерфейсе."""
        for m in self.meshes:
            for key in m['keys']:
                source, name = cache.get(key) if cache and key in cache else locate_resource(pkg, key)
                if source is not None:
                    return name
        return None

    def mesh_status(self, pkg):
        """mesh — геометрия доступна; external — объявлена, но не найдена;
        none — меш не объявлен вовсе (настоящий оверлей)."""
        if not self.lod_levels:
            return 'none'
        return 'mesh' if self.available_lod_levels(pkg) else 'external'

    def _fallback_materials_from_geom(self, pkg):
        """Читает материал из GEOM LOD0, чтобы исправить битые NormalMap/SpecularMap в CasPart."""
        geom_keys = []
        for m in self.meshes:
            if m['level'] == 0:
                geom_keys.extend(m.get('keys', []))
        
        if not geom_keys:
            return {}
            
        import struct
        from ts4 import rcol
        from ts4.dbpf import ResourceKey
        
        geom_textures = {}
        pkg_norm = os.path.normcase(os.path.abspath(pkg.path)) if getattr(pkg, 'path', None) else ''
        for k in geom_keys:
            if k is None: continue
            k_tuple = k.as_tuple() if hasattr(k, 'as_tuple') else k
            cache_k = (pkg_norm, k_tuple)
            with _GEOM_MAT_LOCK:
                if cache_k in _GEOM_MAT_CACHE:
                    cached_mats = _GEOM_MAT_CACHE[cache_k]
                    if cached_mats:
                        geom_textures.update(cached_mats)
                        break
                    continue

            e = pkg.get_entry(k)
            if not e: continue
            data = pkg.read(e)
            
            idx = data.find(b'MTNF')
            if idx == -1:
                with _GEOM_MAT_LOCK:
                    _GEOM_MAT_CACHE[cache_k] = {}
                    if len(_GEOM_MAT_CACHE) > _MAX_GEOM_MAT_CACHE:
                        _GEOM_MAT_CACHE.popitem(last=False)
                continue
            
            try:
                count = struct.unpack_from('<I', data, idx+12)[0]
                if count > 128:
                    with _GEOM_MAT_LOCK:
                        _GEOM_MAT_CACHE[cache_k] = {}
                        if len(_GEOM_MAT_CACHE) > _MAX_GEOM_MAT_CACHE:
                            _GEOM_MAT_CACHE.popitem(last=False)
                    continue
                
                tgi_array = []
                # Ищем конец массива TGI в конце файла
                for num_tgis in range(1, 32):
                    expected_start = len(data) - num_tgis * 16 - 4
                    if expected_start >= 0 and struct.unpack_from('<I', data, expected_start)[0] == num_tgis:
                        for i in range(num_tgis):
                            tgi_data = struct.unpack_from('<4I', data, expected_start + 4 + i * 16)
                            # tgi_data: 0=type, 1=group, 2=inst_low, 3=inst_high
                            typ = tgi_data[0]
                            grp = tgi_data[1]
                            inst = tgi_data[2] | (tgi_data[3] << 32)
                            tgi_array.append(ResourceKey(typ, grp, inst))
                        break
                        
                if not tgi_array:
                    with _GEOM_MAT_LOCK:
                        _GEOM_MAT_CACHE[cache_k] = {}
                        if len(_GEOM_MAT_CACHE) > _MAX_GEOM_MAT_CACHE:
                            _GEOM_MAT_CACHE.popitem(last=False)
                    continue
                
                curr_geom_textures = {}
                for i in range(count):
                    base = idx + 16 + i * 16
                    name_hash, dtype, cnt, offset = struct.unpack_from('<IIII', data, base)
                    name = rcol.SHADER_PARAMS.get(name_hash)
                    if name in ('NormalMap', 'SpecularMap', 'DiffuseMap', 'EmissionMap'):
                        if dtype & 0xFFFF in (2, 4) and cnt == 4:
                            obase = idx + 16 + offset if offset < 16 else idx + offset
                            vals = struct.unpack_from('<4I', data, obase)
                            # vals[0] - index in TGI array
                            if vals[1] == 0 and vals[2] == 0 and vals[3] == 0 and vals[0] < len(tgi_array):
                                tgi_index = vals[0]
                                curr_geom_textures[name] = tgi_array[tgi_index]

                with _GEOM_MAT_LOCK:
                    _GEOM_MAT_CACHE[cache_k] = curr_geom_textures
                    if len(_GEOM_MAT_CACHE) > _MAX_GEOM_MAT_CACHE:
                        _GEOM_MAT_CACHE.popitem(last=False)

                if curr_geom_textures:
                    geom_textures.update(curr_geom_textures)
                    break
            except Exception:
                with _GEOM_MAT_LOCK:
                    _GEOM_MAT_CACHE[cache_k] = {}
                    if len(_GEOM_MAT_CACHE) > _MAX_GEOM_MAT_CACHE:
                        _GEOM_MAT_CACHE.popitem(last=False)
                pass
                
        return geom_textures

    def resolve_textures(self, pkg):
        """Достает текстуры из GEOM, чтобы исправить битые или отсутствующие CasPart текстуры."""
        if getattr(self, '_textures_resolved', False):
            return
        fallback = self._fallback_materials_from_geom(pkg)
        for role, key in fallback.items():
            if role == 'NormalMap':
                # CasPart NormalMap часто битые, берем GEOM как приоритет
                self.textures[role] = key
            elif role == 'SpecularMap':
                # Авторская SpecularMap из CasPart (обычно RLES) приоритетнее:
                # в GEOM часто остается ссылка на базовую текстуру клонированного EA-предмета.
                cur = self.textures.get(role)
                cur_ok = False
                if cur is not None and getattr(cur, 'instance', 0) != 0:
                    try:
                        cur_ok = locate_resource(pkg, cur)[0] is not None
                    except Exception:
                        cur_ok = False
                if not cur_ok:
                    self.textures[role] = key
            elif role not in self.textures or not self.textures[role] or self.textures[role].instance == 0:
                self.textures[role] = key
        if 'SpecularMap' in self.textures and self.textures['SpecularMap'] and self.textures['SpecularMap'].instance != 0:
            self.textures['SpecularMask'] = self.textures['SpecularMap']
        self._textures_resolved = True

    def to_json(self, pkg, cache=None):
        if cache is None:
            cache = {}
            
        def _cached_locate(k):
            if k not in cache:
                cache[k] = locate_resource(pkg, k)
            return cache[k]
            
        self.resolve_textures(pkg)

        p = self.part
        tex = {}
        for role, key in self.textures.items():
            source, origin = _cached_locate(key)
            tex[role] = {
                'type': enums.RESOURCE_NAMES.get(key.type, '0x%08X' % key.type),
                'available': source is not None,
                'source': source,
                'origin': origin,
                'instance': '0x%016X' % key.instance,
                'keyStr': f"{key.type:08X}-{key.group:08X}-{key.instance:016X}"
            }
        return {
            'index': self.index,
            'instance': '0x%016X' % self.key.instance,
            'caspVersion': p.version,
            'name': p.name,
            'bodyType': p.body_type,
            'bodyTypeName': p.body_type_name,
            'bodyTypeLabel': p.body_type_label,
            'subType': p.sub_type_name,
            'ages': p.ages,
            'agesLabel': [enums.AGE_RU.get(a, a) for a in p.ages],
            'gender': p.gender,
            'species': p.species_name,
            'speciesLabel': enums.SPECIES_RU.get(p.species_name, p.species_name),
            'occult': p.occult_types,
            'occultLabel': [enums.OCCULT_RU.get(o, o) for o in p.occult_types],
            'swatchColors': p.swatch_colors,
            'tagCount': len(p.tags),
            'tagList': [f"{tag_dict.TAG_CATEGORIES.get(c, str(c))}: {tag_dict.TAGS.get(v, str(v)).replace(tag_dict.TAG_CATEGORIES.get(c, str(c)) + '_', '')}" for c, v in p.tags],
            'sortPriority': p.sort_priority,
            'sortLayer': p.sort_layer,
            'swatchOrder': p.swatch_order if p.swatch_order is not None else 0,
            'hasEmbeddedThumb': self.thumb_key is not None,
            'uniqueTextureSpace': bool(p.texture_space),
            'compositionMethod': p.composition_method,
            'overrides': p.overrides,
            'paramFlags': enums.decode_flags(p.param_flags or 0, enums.PARAM_FLAGS),
            'textures': tex,
            'meshStatus': self.mesh_status(pkg),
            'meshSource': self.mesh_source(pkg, cache),
            'meshOrigin': self.mesh_origin(pkg, cache),
            'hasMesh': bool(self.available_lod_levels(pkg)) if (enums.overlay_target(p.body_type_name) != 'unknown') else (bool(self.available_lod_levels(pkg)) or bool(self.lod_levels) or (enums.overlay_target(p.body_type_name) == 'unknown')),
            'lodLevels': self.available_lod_levels(pkg),
            'declaredLodLevels': self.lod_levels,
            # Оверлей — когда меш не объявлен в CASP или категория относится к оверлеям (колготки, носки, тату, макияж, composition_method).
            'overlayTarget': (enums.overlay_target(p.body_type_name) if (enums.overlay_target(p.body_type_name) != 'unknown')
                              else ('face' if getattr(p, 'composition_method', 0) in (1, 3) else (None if self.lod_levels else 'unknown'))),
            'hasThumbnail': self.thumb_key is not None or (self.key is not None and localthumbcache.get_localthumbcache_manager().has_any_thumbnail(self.key.instance)),
            'regionMap': self.region_map,
            'meshKey': str([tuple(k.as_tuple() for k in m['keys']) for m in self.meshes]) if self.meshes else None,
        }

def _sample_dominant_color_quick(pkg, key):
    """Быстрое определение цвета текстуры (для обоев, полов и объектов без явных hex-свотчей)."""
    if key is None:
        return None
    try:
        res = read_resource(pkg, key)
        data = res[0] if res else None
        if not data or len(data) < 16:
            return None
        import io
        from PIL import Image
        import numpy as np
        
        # 1. Если это PNG или JPG
        if data[:8] == b'\x89PNG\r\n\x1a\n' or data[:3] == b'\xff\xd8\xff':
            with Image.open(io.BytesIO(data)) as im:
                im = im.convert('RGB').resize((8, 8))
                arr = np.asarray(im)
                avg = arr.mean(axis=(0, 1)).astype(int)
                return '#%02X%02X%02X' % (int(avg[0]), int(avg[1]), int(avg[2]))
        
        # 2. Если это DXT / DDS / RLE / DST / LRLE
        from . import images
        img = images.decode_texture(data)
        if img is not None:
            im = img.convert('RGB').resize((8, 8))
            arr = np.asarray(im)
            avg = arr.mean(axis=(0, 1)).astype(int)
            return '#%02X%02X%02X' % (int(avg[0]), int(avg[1]), int(avg[2]))
    except Exception:
        pass
    return None


class ObjectPartInfo(object):
    """3D object part info representing a material swatch."""
    __slots__ = ('index', 'textures', 'submesh_textures', 'thumb_key', 'key', 'cobj_key', 'mesh_key', 'mesh_keys', 'swatch_colors', 'build_mode_type', 'variant_hash', 'fallback_texture')

    def __init__(self, index, swatch_submeshes=None, build_mode_type=None, fallback_texture=None):
        self.index = index
        self.build_mode_type = build_mode_type
        self.fallback_texture = fallback_texture
        self.submesh_textures = []
        self.swatch_colors = []
        self.cobj_key = None
        self.mesh_key = None
        self.mesh_keys = []
        self.thumb_key = None
        self.key = None
        self.variant_hash = None
        
        self.textures = {}
        if swatch_submeshes:
            self._populate_textures_from_swatch(swatch_submeshes)

    def _populate_textures_from_swatch(self, swatch_submeshes):
        from .dbpf import ResourceKey
        for submesh_dict in swatch_submeshes:
            tex = {}
            for role, instance in submesh_dict.items():
                if role == 'isGlass':
                    tex['isGlass'] = True
                    continue
                if role == 'isMirror':
                    tex['isMirror'] = True
                    continue
                tex[role] = ResourceKey(0x00B2D882, 0, instance)
                if role not in self.textures:
                    self.textures[role] = tex[role]
            self.submesh_textures.append(tex)
        self.key = self.textures.get('DiffuseMap')

    def resolve_textures(self, pkg):
        if self.textures:
            return
        if not getattr(self, 'mesh_key', None):
            return
        mesh_entry = pkg.get_entry(self.mesh_key)
        if not mesh_entry:
            return
        
        from .rcol import extract_best_materials
        
        swatches_list, swatches_dict = [], {}
        try:
            if getattr(self, 'mesh_keys', None):
                meshes_to_check = [pkg.get_entry(k) for k in self.mesh_keys if pkg.get_entry(k) is not None]
            else:
                meshes_to_check = [mesh_entry]
            
            if not meshes_to_check:
                meshes_to_check = pkg.by_type(0x01661233) + pkg.by_type(0x01D10F34)
            
            meshes_to_check.sort(key=lambda m: (1 if (m.type == 0x01D10F34 and m.group == 0) or m.type == 0x01661233 else 0, getattr(m, 'memsize', 0)), reverse=True)
            swatches_list, swatches_dict = extract_best_materials(pkg, meshes_to_check, mesh_entry)
        except Exception as e:
            import logging
            logging.warning(f"Error extracting swatches from meshes: {e}")
        
        swatch = None
        if self.variant_hash is not None and self.variant_hash in swatches_dict:
            swatch = swatches_dict[self.variant_hash]
        elif self.fallback_texture is not None and swatches_dict:
            # No variant_hash (e.g. merged sub-object without COBJ/OBJD in manifest):
            # match the exact MTST swatch referencing this part's in-package texture
            # before falling back to state 0 (often a leftover base-game EA texture).
            fb_inst = getattr(self.fallback_texture, 'instance', None)
            if fb_inst:
                for _vh, _sw in swatches_dict.items():
                    _sms = _sw if isinstance(_sw, list) else [_sw]
                    if any(isinstance(_sm, dict) and _sm.get('DiffuseMap') == fb_inst for _sm in _sms):
                        swatch = _sw
                        break
        if swatch is None:
            if 0 in swatches_dict:
                swatch = swatches_dict[0]
            elif swatches_list:
                swatch = swatches_list[0]
            
        if swatch:
            self._populate_textures_from_swatch(swatch)
            
        # Fallback if no textures were found in the mesh
        if not self.textures and self.fallback_texture:
            self.textures['DiffuseMap'] = self.fallback_texture
            if not self.key:
                self.key = self.fallback_texture

    def to_json(self, pkg, cache=None):
        tex = {}
        self.resolve_textures(pkg)
        for role, key in self.textures.items():
            source, origin = locate_resource(pkg, key)
            tex[role] = {
                'type': 'Texture',
                'available': source is not None,
                'source': source,
                'origin': origin,
                'instance': '0x%016X' % key.instance,
            }
        swatch_colors = list(self.swatch_colors) if self.swatch_colors else []
        if not swatch_colors:
            diff_key = self.textures.get('DiffuseMap') if hasattr(self, 'textures') else None
            if not diff_key and getattr(self, 'fallback_texture', None):
                diff_key = self.fallback_texture
            if diff_key:
                dom = _sample_dominant_color_quick(pkg, diff_key)
                if dom:
                    swatch_colors = [dom]
                    self.swatch_colors = swatch_colors

        return {
            'index': self.index,
            'instance': '0x%016X' % self.key.instance if self.key else 'None',
            'cobjInstance': ('0x%016X' % self.cobj_key.instance) if getattr(self, 'cobj_key', None) else None,
            'textures': tex,
            'swatchColors': swatch_colors,
            'hasMesh': True,
            'meshStatus': 'mesh',
            'meshSource': 'package',
            'meshOrigin': os.path.basename(pkg.path),
            'hasThumbnail': self.thumb_key is not None or (self.key is not None and localthumbcache.get_localthumbcache_manager().has_any_thumbnail(self.key.instance)),
            'bodyTypeName': self.build_mode_type if self.build_mode_type else 'object',
            'meshKey': str(self.mesh_key.as_tuple()) if getattr(self, 'mesh_key', None) else None
        }


def extract_clip_name_from_data(data):
    """Извлечение имени анимации/клипа из CLIP (0x6B20C4F3) или ClipHeader (0xBC4A5044)."""
    if not data or len(data) < 16:
        return None
    # Стандартное смещение длины имени в заголовке (offset 56)
    if len(data) >= 60:
        s_len = struct.unpack_from('<I', data, 56)[0]
        if 0 < s_len < 256 and len(data) >= 60 + s_len:
            try:
                candidate = data[60:60+s_len].decode('utf-8', errors='ignore').strip('\x00')
                if candidate and re.match(r'^[a-zA-Z0-9_\-]+$', candidate):
                    return candidate
            except Exception:
                pass
    # Запасной поиск имени клипа в заголовке
    m = re.search(rb'[a-zA-Z0-9_]{3,80}', data[:512])
    if m:
        try:
            return m.group(0).decode('utf-8', errors='ignore')
        except Exception:
            pass
    return None


def parse_trait_from_clip_name(clip_name):
    """Извлечение имени черты характера из имени клипа CAS позы.
    Например: 'a_CAS_trait_rancher_x' -> 'rancher', 'c_CAS_trait_lazy_x' -> 'lazy'.
    """
    if not clip_name:
        return None
    m = re.search(r'(?:[acpt]_)?cas_trait_([a-zA-Z0-9]+)(?:_[a-zA-Z0-9]+)?', clip_name, re.IGNORECASE)
    if m:
        return m.group(1)
    return None


class PackageInfo(object):
    """Разобранный пакет: список CAS-частей и сводка по ресурсам."""

    __slots__ = ('pkg', 'rel_path', 'parts', 'author', 'is_object', 'is_merged', 'merge_data',
                 '_mesh_cache', 'build_mode_type', '_stbl_cache', 'is_pose_pack', 'pose_pack_data',
                 'pose_packs_by_instance', 'is_cas_pose', 'cas_pose_trait', 'cas_pose_traits',
                 'cas_pose_clips', 'cas_pose_count', '_rmap_cache', '_rmap_raw_cache',
                 'is_ww_animation', 'ww_animation_data')

    def __init__(self, pkg, rel_path='', progress_callback=None):
        self.pkg = pkg
        self.rel_path = rel_path
        self.author = detect_author(rel_path, os.path.basename(pkg.path))
        self.parts = []
        self.is_object = False
        self.build_mode_type = None
        self.is_merged = False
        self.merge_data = []
        self._mesh_cache = {}
        self.is_pose_pack = False
        self.pose_pack_data = {}
        self.pose_packs_by_instance = {}
        self.is_ww_animation = False
        self.ww_animation_data = {}
        self.is_cas_pose = False
        self.cas_pose_trait = None
        self.cas_pose_traits = []
        self.cas_pose_clips = []
        self.cas_pose_count = 0
        self._rmap_cache = {}
        self._rmap_raw_cache = {}
        with self.pkg.open_stream():
            self._collect_parts(progress_callback=progress_callback)
            self._check_merge(progress_callback=progress_callback)

    def _check_merge(self, progress_callback=None):
        try:
            from .merge import MANIFEST_TYPE, parse_merge_manifest
            entries = self.pkg.by_type(MANIFEST_TYPE)
            if entries:
                self.is_merged = True
                if self.merge_data:
                    sub_packages = self.merge_data
                else:
                    manifest_data = self.pkg.read(entries[0])
                    sub_packages = parse_merge_manifest(manifest_data)
                
                total_subs = len(sub_packages)
                if progress_callback:
                    try:
                        progress_callback({
                            'stage': 'merge_init',
                            'percent': 30,
                            'current': 0,
                            'total': total_subs,
                            'message': f'Найдено модов: {total_subs}'
                        })
                    except Exception:
                        pass

                # Fast index of parts to avoid O(subs * parts * keys) nested scan
                part_by_tuple = {}
                part_by_inst = {}
                def _add_inst(inst, p_idx):
                    if not inst: return
                    part_by_inst.setdefault(inst, []).append(p_idx)
                    swapped = ((inst & 0xFFFFFFFF) << 32) | (inst >> 32)
                    part_by_inst.setdefault(swapped, []).append(p_idx)
                    low = inst & 0xFFFFFFFF
                    part_by_inst.setdefault(low, []).append(p_idx)
                    high = (inst >> 32) & 0xFFFFFFFF
                    if high:
                        part_by_inst.setdefault(high, []).append(p_idx)

                for p in self.parts:
                    p_idx = p.index
                    for attr in ('key', 'cobj_key', 'mesh_key'):
                        k = getattr(p, attr, None)
                        if k:
                            part_by_tuple.setdefault(k.as_tuple(), []).append(p_idx)
                            _add_inst(k.instance, p_idx)
                    if hasattr(p, 'textures') and p.textures:
                        for tk in p.textures.values():
                            if tk:
                                part_by_tuple.setdefault(tk.as_tuple(), []).append(p_idx)
                                _add_inst(tk.instance, p_idx)
                    if hasattr(p, 'meshes') and p.meshes:
                        for m in p.meshes:
                            for gk in m.get('keys', []):
                                part_by_tuple.setdefault(gk.as_tuple(), []).append(p_idx)
                                _add_inst(gk.instance, p_idx)
                    if hasattr(p, 'mesh_keys') and p.mesh_keys:
                        for mk in p.mesh_keys:
                            part_by_tuple.setdefault(mk.as_tuple(), []).append(p_idx)
                            _add_inst(mk.instance, p_idx)

                # Map sub_packages to parts
                for sub_idx, sub in enumerate(sub_packages):
                    sub_keys = sub['keys']
                    sub_insts = {k[2] for k in sub_keys if len(k) > 2}
                    if 'parts' not in sub or not sub['parts']:
                        part_set = set()
                        for k in sub_keys:
                            if k in part_by_tuple:
                                part_set.update(part_by_tuple[k])
                            if len(k) > 2 and k[2] in part_by_inst:
                                part_set.update(part_by_inst[k[2]])
                        part_indices = sorted(list(part_set))
                        sub['parts'] = part_indices
                    else:
                        part_indices = sub['parts']
                    
                    from .dbpf import ResourceKey
                    sub_thumb_keys = [ResourceKey(*k) for k in sub_keys if k[0] in enums.THUMBNAIL_TYPES and self.pkg.get_entry(ResourceKey(*k))]
                    if sub_thumb_keys:
                        sub['thumb_key'] = f"{sub_thumb_keys[0].type:08x}:{sub_thumb_keys[0].group:08x}:{sub_thumb_keys[0].instance:016x}"
                        sub_thumb_dict = {}
                        for tk in sub_thumb_keys:
                            sub_thumb_dict[tk.instance] = tk
                            swapped = ((tk.instance & 0xFFFFFFFF) << 32) | (tk.instance >> 32)
                            sub_thumb_dict[swapped] = tk
                        
                        for p_idx in part_indices:
                            if 0 <= p_idx < len(self.parts) and not self.parts[p_idx].thumb_key:
                                p = self.parts[p_idx]
                                p_inst = getattr(p, 'key', None).instance if getattr(p, 'key', None) else (getattr(p, 'cobj_key', None).instance if getattr(p, 'cobj_key', None) else None)
                                if p_inst is not None and p_inst in sub_thumb_dict:
                                    p.thumb_key = sub_thumb_dict[p_inst]
                                elif len(part_indices) == 1 and len(sub_thumb_keys) == 1:
                                    p.thumb_key = sub_thumb_keys[0]
                                elif len(part_indices) == len(sub_thumb_keys):
                                    part_pos = part_indices.index(p_idx)
                                    p.thumb_key = sub_thumb_keys[part_pos]
                    rc = {}
                    for t, g, i in sub_keys:
                        name = enums.RESOURCE_NAMES.get(t, '0x%08X' % t)
                        rc[name] = rc.get(name, 0) + 1
                    sub['resourceCounts'] = rc
                    
                    if 'objectMetadata' not in sub:
                        cobj_entry = None
                        for target_t in (0x319E4F1D, 0xD5F0F921, 0xB4F762C9):
                            for t, g, i in sub_keys:
                                if t == target_t:
                                    from .dbpf import ResourceKey
                                    entry = self.pkg.get_entry(ResourceKey(t, g, i))
                                    if entry:
                                        cobj_entry = entry
                                        break
                            if cobj_entry:
                                break
                        if cobj_entry:
                            sub['objectMetadata'] = self._extract_object_metadata(cobj_entry)
                    
                    # Determine modType using fast set intersections (O(1))
                    type_set = {t for t, g, i in sub_keys}
                    mod_type = 'other'
                    preset_region = None

                    # Check for WW animations in subpackage if not already resolved
                    from .ww_animations import is_ww_animation_snippet, parse_ww_animation_xml
                    from .dbpf import ResourceKey
                    is_sub_ww = bool(sub.get('isWWAnimation') and sub.get('wwAnimationData'))
                    ww_data = sub.get('wwAnimationData')
                    if not is_sub_ww:
                        ww_types = (0x7DF2169C, 0x0333406C, 0x738793C9, 0x6017E896, 0x545AC67A, 0x03B33DDF, 0xE882D22F)
                        for t, g, i in sub_keys:
                            if t in ww_types:
                                entry = self.pkg.get_entry(ResourceKey(t, g, i))
                                if entry:
                                    try:
                                        raw_data = self.pkg.read(entry)
                                        if is_ww_animation_snippet(raw_data):
                                            parsed_ww = parse_ww_animation_xml(raw_data, self._get_string)
                                            if parsed_ww and parsed_ww.get('animationsCount', 0) > 0:
                                                is_sub_ww = True
                                                ww_data = parsed_ww
                                                sub['isWWAnimation'] = True
                                                sub['wwAnimationData'] = parsed_ww
                                                break
                                    except Exception:
                                        pass

                    has_clip = bool(type_set & {0x6B20C4F3, 0xBC4A5044})
                    has_wall = 0xD5F0F921 in type_set
                    has_floor = 0xB4F762C9 in type_set
                    has_obj = bool(type_set & {0x319E4F1D, 0xC0DB5AE7, 0x01661233, 0x01D10F34, 0xB61DE6B4})
                    has_cas = bool(type_set & {enums.T_CASP, 0x034AEECB, 0x03453CF95, 0x03B33DDF, 0x3453CF95, enums.T_GEOM, 0x015A1849, enums.T_RMAP, 0xAC16FBEC, enums.T_LRLE, 0x2BC04EDF, enums.T_RLES, 0xBA856C78})
                    has_preset = bool(type_set & {enums.T_CAS_PRESET, 0xEAA32ADD, 0x0166038C, enums.T_BLEND_GEOMETRY, 0x067CAA11, enums.T_DEFORMER_MAP, 0xDB43E069, enums.T_BONE_DELTA, 0x0355E0A6, enums.T_SCULPT, 0x9D1AB874})
                    has_slider = bool(type_set & {enums.T_HOTSPOT, 0x8B18FF6E, 0x8B18CA4F, enums.T_SIM_MODIFIER, 0xC5F6763E})
                    has_script = bool(type_set & {0x2EE25488, 0x738E6A56})
                    has_xml = bool(type_set & {0x0333406C, 0xE882D22F, 0x02D5DF13, 0x62E94D38, 0x545AC67A, 0x738793C9, 0x6017E896, 0x00000000})
                    has_stbl = bool(type_set & {0x220557DA, 0x5B0281AC, 0x5B02819E})

                    if is_sub_ww:
                        mod_type = 'ww_anim'
                    elif has_wall:
                        mod_type = 'wall'
                    elif has_floor:
                        mod_type = 'floor'
                    elif has_obj:
                        mod_type = 'object'
                    elif has_cas:
                        mod_type = 'cas'
                    elif has_preset:
                        mod_type = 'preset'
                    elif has_slider:
                        mod_type = 'slider'
                    elif has_script:
                        mod_type = 'ts4script'
                    elif has_xml:
                        mod_type = 'xml'
                    elif has_stbl:
                        mod_type = 'stbl'
                    elif has_clip:
                        mod_type = 'cas_pose'
                    else:
                        mod_type = 'other'
                        
                    # Detailed CAS pose logic for merge subpackage
                    if mod_type == 'cas_pose' and not is_sub_ww:
                        sub_clips = []
                        sub_traits = []
                        from .dbpf import ResourceKey
                        for t, g, i in sub_keys:
                            if t in (0xBC4A5044, 0x6B20C4F3):
                                entry = self.pkg.get_entry(ResourceKey(t, g, i))
                                if entry:
                                    try:
                                        name = extract_clip_name_from_data(self.pkg.read(entry))
                                        if name and name not in sub_clips:
                                            sub_clips.append(name)
                                            tr = parse_trait_from_clip_name(name)
                                            if tr and tr not in sub_traits:
                                                sub_traits.append(tr)
                                    except Exception:
                                        pass
                        sub['isCasPose'] = True
                        sub['casPoseTrait'] = sub_traits[0] if sub_traits else (sub_clips[0] if sub_clips else None)
                        sub['casPoseTraits'] = sub_traits
                        sub['casPoseClips'] = sub_clips
                        
                    # Detailed preset logic
                    if mod_type == 'preset':
                        from .deformers import parse_cas_preset_resource
                        from .dbpf import ResourceKey
                        for t, g, i in sub_keys:
                            if t == 0x0166038C:
                                entry = self.pkg.get_entry(ResourceKey(t, g, i))
                                if entry:
                                    raw = self.pkg.read(entry)
                                    preset_info = parse_cas_preset_resource(raw, sub['name'])
                                    if preset_info and preset_info.get('region') is not None:
                                        preset_region = PRESET_REGIONS.get(preset_info['region'])
                                break
                        if not preset_region:
                            name_low = sub['name'].lower()
                            if 'ear' in name_low and 'earring' not in name_low: preset_region = 'Ears Preset'
                            elif 'nose' in name_low: preset_region = 'Nose Preset'
                            elif 'eye' in name_low and 'brow' not in name_low: preset_region = 'Eyes Preset'
                            elif 'mouth' in name_low or 'lip' in name_low: preset_region = 'Mouth Preset'
                            elif 'cheek' in name_low: preset_region = 'Cheeks Preset'
                            elif 'head' in name_low: preset_region = 'Head Preset'
                            elif 'jaw' in name_low: preset_region = 'Jaw Preset'
                            elif 'chin' in name_low: preset_region = 'Chin Preset'
                            elif 'brow' in name_low: preset_region = 'Eyebrows Preset'
                            elif 'body' in name_low: preset_region = 'Body Preset'

                    sub['modType'] = mod_type
                    if is_sub_ww:
                        sub['isWWAnimation'] = True
                        sub['wwAnimationData'] = ww_data
                        sub['modType'] = 'ww_anim'
                        sub['isCasPose'] = False
                        sub['casPoseTrait'] = None
                        sub['casPoseTraits'] = []
                        sub['casPoseClips'] = []
                        self.is_ww_animation = True
                        if ww_data:
                            if ww_data.get('primaryAuthor') and (not sub.get('author') or sub['author'] == 'Unknown'):
                                sub['author'] = ww_data['primaryAuthor']
                            if ww_data.get('packageName') and (not sub.get('name') or sub['name'].startswith('0x')):
                                sub['name'] = ww_data['packageName']
                            if not self.ww_animation_data:
                                self.ww_animation_data = dict(ww_data)
                            else:
                                if 'animations' in self.ww_animation_data:
                                    self.ww_animation_data['animations'].extend(ww_data.get('animations', []))
                                    self.ww_animation_data['animationsCount'] = self.ww_animation_data.get('animationsCount', 0) + ww_data.get('animationsCount', 0)
                                    existing_obj_ids = {o['id'] for o in self.ww_animation_data.get('objects', [])}
                                    for obj in ww_data.get('objects', []):
                                        if obj['id'] not in existing_obj_ids:
                                            self.ww_animation_data['objects'].append(obj)
                                            existing_obj_ids.add(obj['id'])
                                    existing_cat_ids = {c['id'] for c in self.ww_animation_data.get('categories', [])}
                                    for cat in ww_data.get('categories', []):
                                        if cat['id'] not in existing_cat_ids:
                                            self.ww_animation_data['categories'].append(cat)
                                            existing_cat_ids.add(cat['id'])
                    if mod_type in ('wall', 'floor', 'object'):
                        sub['isObject'] = True
                        if mod_type == 'wall':
                            sub['build_mode_type'] = 'wall'
                        elif mod_type == 'floor':
                            sub['build_mode_type'] = 'floor'
                    if preset_region:
                        sub['presetRegion'] = preset_region

                    sub['keys'] = [f"{t}-{g}-{i}" for t, g, i in sub_keys]
                    has_sub_geom = bool(type_set & {0x015A1849, 0xAC16FBEC, 0x01661233, 0x01D10F34, 0x067CAA11, 0xDB43E069, 0x8EAF13DE})
                    sub['hasGeom'] = has_sub_geom
                    sub_has_mesh = has_sub_geom or any(
                        0 <= p_idx < len(self.parts) and (
                            (enums.overlay_target(getattr(self.parts[p_idx].part, 'body_type_name', None)) == 'unknown') and (
                                bool(self.parts[p_idx].lod_levels) or 
                                bool(self.parts[p_idx].available_lod_levels(self.pkg))
                            )
                        )
                        for p_idx in part_indices
                    )
                    sub['hasMesh'] = sub_has_mesh
                    
                    # Pose pack detection for subpackage
                    matched_pp_data = None
                    if hasattr(self, 'pose_packs_by_instance') and self.pose_packs_by_instance:
                        for inst in sub_insts:
                            swapped = ((inst & 0xFFFFFFFF) << 32) | (inst >> 32)
                            if inst in self.pose_packs_by_instance:
                                matched_pp_data = self._parse_pose_pack(self.pose_packs_by_instance[inst])
                                break
                            elif swapped in self.pose_packs_by_instance:
                                matched_pp_data = self._parse_pose_pack(self.pose_packs_by_instance[swapped])
                                break
                                
                        # If not matched by instance, check if clip names match
                        if not matched_pp_data and sub.get('casPoseClips'):
                            sub_clip_set = set(sub['casPoseClips'])
                            for inst_k, xml_t in self.pose_packs_by_instance.items():
                                pp_cand = self._parse_pose_pack(xml_t)
                                if any(p.get('clip_name') in sub_clip_set for p in pp_cand.get('poses', [])):
                                    matched_pp_data = pp_cand
                                    break
                                    
                        # If still not matched, check if clip names or sub name are mentioned in xml
                        if not matched_pp_data and (has_clip or mod_type == 'cas_pose'):
                            for inst_k, xml_t in self.pose_packs_by_instance.items():
                                xml_low = xml_t.lower()
                                if any(c.lower() in xml_low for c in sub.get('casPoseClips', [])) or sub['name'].lower() in xml_low:
                                    matched_pp_data = self._parse_pose_pack(xml_t)
                                    break

                    if matched_pp_data:
                        sub['isPosePack'] = True
                        sub['posePackData'] = matched_pp_data
                        sub['modType'] = 'pose'
                        
                        # Auto-find and populate thumb_key for sub
                        if not sub.get('thumb_key'):
                            pack_icon = matched_pp_data.get('icon')
                            cand_icons = [pack_icon] if pack_icon else []
                            for p in matched_pp_data.get('poses', []):
                                if p.get('icon'):
                                    cand_icons.append(p['icon'])
                            for cand in cand_icons:
                                if cand and not cand.endswith(':0000000000000000') and not cand.endswith(':95840c0388906fdd'):
                                    try:
                                        c_raw = cand.split(':')[2] if ':' in cand else (cand.split('-')[2] if '-' in cand else cand)
                                        c_inst = int(c_raw, 16) if ('0x' in c_raw or any(c in 'abcdefABCDEF' for c in c_raw)) else int(c_raw)
                                        c_swapped = ((c_inst & 0xFFFFFFFF) << 32) | (c_inst >> 32)
                                        for t_type in getattr(enums, 'POSE_THUMBNAIL_TYPES', enums.THUMBNAIL_TYPES):
                                            for entry in self.pkg.by_type(t_type):
                                                if entry.instance in (c_inst, c_swapped):
                                                    sub['thumb_key'] = f"{entry.type:08x}:{entry.group:08x}:{entry.instance:016x}"
                                                    break
                                            if sub.get('thumb_key'):
                                                break
                                        if sub.get('thumb_key'):
                                            break
                                    except Exception:
                                        pass
                                
                    if progress_callback:
                        step = 1 if total_subs <= 30 else (5 if total_subs <= 200 else 10)
                        if (sub_idx + 1) % step == 0 or sub_idx == total_subs - 1:
                            try:
                                pct = 30 + int(45 * (sub_idx + 1) / max(1, total_subs))
                                sub_name = sub.get('name') or f'Мод {sub_idx + 1}'
                                progress_callback({
                                    'stage': 'submods',
                                    'percent': min(75, pct),
                                    'current': sub_idx + 1,
                                    'total': total_subs,
                                    'message': sub_name
                                })
                            except Exception:
                                pass

                # Check for any unmanifested WW animation snippets (e.g. injected into merge pack without S4S manifest entry)
                all_manifest_keys = set()
                all_manifest_instances = set()
                for sub in sub_packages:
                    for k in sub.get('keys', []):
                        if isinstance(k, tuple):
                            all_manifest_keys.add(k)
                            all_manifest_instances.add(k[2] if len(k) > 2 else 0)
                        elif isinstance(k, str) and '-' in k:
                            parts = k.split('-')
                            if len(parts) >= 3:
                                try:
                                    t, g, inst = int(parts[0]), int(parts[1]), int(parts[2])
                                    all_manifest_keys.add((t, g, inst))
                                    all_manifest_instances.add(inst)
                                except Exception:
                                    pass

                from .ww_animations import is_ww_animation_snippet, parse_ww_animation_xml
                ww_types = (0x7DF2169C, 0x0333406C, 0x738793C9, 0x6017E896, 0x545AC67A, 0x03B33DDF, 0xE882D22F)
                unmanifested_ww_subs = []
                for t in ww_types:
                    for e in self.pkg.by_type(t):
                        if e.key.as_tuple() not in all_manifest_keys and e.instance not in all_manifest_instances:
                            try:
                                raw = self.pkg.read(e)
                                if is_ww_animation_snippet(raw):
                                    parsed = parse_ww_animation_xml(raw, self._get_string)
                                    if parsed and parsed.get('animationsCount', 0) > 0:
                                        pkg_n = parsed.get('packageName')
                                        if pkg_n:
                                            name = pkg_n.replace(':', ' - ')
                                        else:
                                            name = f"{parsed.get('primaryAuthor') or self.author or 'WW'}: Animations"
                                        unmanifested_ww_subs.append({
                                            'name': name,
                                            'author': parsed.get('primaryAuthor') or self.author or 'Unknown',
                                            'isWWAnimation': True,
                                            'wwAnimationData': parsed,
                                            'modType': 'ww_anim',
                                            'isObject': False,
                                            'isCasPose': False,
                                            'parts': [],
                                            'keys': [(e.type, e.group, e.instance)]
                                        })
                                        self.is_ww_animation = True
                                        if not self.ww_animation_data:
                                            self.ww_animation_data = dict(parsed)
                            except Exception:
                                pass
                if unmanifested_ww_subs:
                    # Place WW animations at the beginning of sub_packages
                    sub_packages = unmanifested_ww_subs + sub_packages

                self.merge_data = sub_packages
                if progress_callback:
                    try:
                        progress_callback({
                            'stage': 'merge_ready',
                            'percent': 75,
                            'current': total_subs,
                            'total': total_subs,
                            'message': f'Обработано модов: {total_subs}'
                        })
                    except Exception:
                        pass

            if not self.is_merged and self.is_ww_animation:
                has_objects = bool(
                    self.parts or
                    self.pkg.by_type(0x319E4F1D) or
                    self.pkg.by_type(0xC0DB5AE7) or
                    self.pkg.by_type(0x01661233) or
                    self.pkg.by_type(0x01D10F34) or
                    self.pkg.by_type(0xD5F0F921) or
                    self.pkg.by_type(0xB4F762C9) or
                    self.pkg.by_type(0x034AEECB)
                )
                if has_objects:
                    self.is_merged = True
                    self.is_object = True
                    sub_packages = []
                    ww_data = getattr(self, 'ww_animation_data', {}) or {}
                    anim_name = (ww_data.get('packageName') or '').replace(':', ' - ')
                    if not anim_name:
                        anim_name = f"{ww_data.get('primaryAuthor') or self.author or 'WW'}: Animations"
                    ww_author = ww_data.get('primaryAuthor') or (self.author if self.author and self.author not in ('Unknown', 'Неизвестный автор') else 'Unknown')
                    ww_keys = [(e.type, e.group, e.instance) for e in self.pkg.by_type(0x7DF2169C)]
                    sub_packages.append({
                        'name': anim_name,
                        'author': ww_author,
                        'isWWAnimation': True,
                        'modType': 'ww_anim',
                        'wwAnimationData': ww_data,
                        'isObject': False,
                        'isCasPose': False,
                        'parts': [],
                        'keys': ww_keys
                    })

                    import re
                    from . import ww_props
                    author_clean = ww_author if ww_author and ww_author not in ('Unknown', 'Неизвестный автор') else (self.author if self.author and self.author not in ('Unknown', 'Неизвестный автор') else 'WW Prop')
                    
                    for part in self.parts:
                        part_idx = part.index
                        cobj_entry = self.pkg.get_entry(part.cobj_key) if getattr(part, 'cobj_key', None) else None
                        meta = self._extract_object_metadata(cobj_entry) if cobj_entry else {}
                        
                        obj_name = None
                        if meta and meta.get('localizations'):
                            locs = meta['localizations']
                            cand = (locs.get('11', {}).get('name') or locs.get('0', {}).get('name') or 
                                    next((v.get('name') for v in locs.values() if v.get('name')), None))
                            if cand and not cand.isdigit() and len(cand.strip()) > 1:
                                obj_name = cand.strip()
                        
                        if not obj_name and cobj_entry:
                            res_p = ww_props.resolve_prop(cobj_entry.instance)
                            if res_p and res_p.get('found') and res_p.get('name_ru'):
                                cand = res_p['name_ru']
                                if not cand.startswith('Доп. объект') and not cand.isdigit():
                                    obj_name = cand
                        
                        if not obj_name and cobj_entry:
                            objd_entries = [e for e in self.pkg.by_type(0xC0DB5AE7) if e.instance == cobj_entry.instance]
                            if not objd_entries:
                                objd_entries = self.pkg.by_type(0xC0DB5AE7)
                            if objd_entries:
                                d = self.pkg.read(objd_entries[min(part_idx, len(objd_entries) - 1)])
                                m_set = re.search(rb'(?:set|Set)\s*([0-9]+)', d)
                                if m_set:
                                    set_num = m_set.group(1).decode('utf-8', errors='ignore')
                                    obj_name = f"{author_clean}: Prop (Set {set_num})"
                                else:
                                    m_name = re.search(rb'([a-zA-Z0-9_]{4,})', d)
                                    if m_name:
                                        raw_n = m_name.group(1).decode('utf-8', errors='ignore')
                                        if not raw_n.startswith('justarandom'):
                                            obj_name = raw_n
                        
                        if not obj_name:
                            obj_name = getattr(part, 'name', None) or f"{author_clean}: Prop #{part_idx + 1}"
                            
                        part_thumb_key_str = None
                        if getattr(part, 'thumb_key', None):
                            tk = part.thumb_key
                            part_thumb_key_str = f"{tk.type:08x}:{tk.group:08x}:{tk.instance:016x}"
                            
                        sub_keys = []
                        if getattr(part, 'key', None):
                            sub_keys.append(part.key.as_tuple())
                        if getattr(part, 'cobj_key', None):
                            sub_keys.append(part.cobj_key.as_tuple())
                        if getattr(part, 'mesh_key', None):
                            sub_keys.append(part.mesh_key.as_tuple())
                        for mk in getattr(part, 'mesh_keys', []):
                            sub_keys.append(mk.as_tuple())
                            
                        is_cas_part = hasattr(part, 'body_type') or hasattr(part, 'bodyTypeName')
                        sub_packages.append({
                            'name': obj_name,
                            'author': author_clean,
                            'isWWAnimation': False,
                            'isObject': not is_cas_part,
                            'modType': 'cas' if is_cas_part else 'object',
                            'parts': [part_idx],
                            'thumb_key': part_thumb_key_str,
                            'objectMetadata': meta if meta else {},
                            'keys': sub_keys
                        })
                    self.merge_data = sub_packages
        except Exception:
            pass

    def _extract_swatch_colors(self, part, objd_entry):
        try:
            cobj_data = self.pkg.read(objd_entry)
            for offset in range(len(cobj_data)-4, 0, -1):
                if cobj_data[offset:offset+4] in (b'\x01\x00\x00\x00', b'\x00\x00\x00\x00', b'\x02\x00\x00\x00'):
                    for n in (1, 2, 3, 4):
                        test_offset = offset - (1 + n * 4)
                        if test_offset >= 0 and cobj_data[test_offset] == n:
                            valid = True
                            for c in range(n):
                                if cobj_data[test_offset + 1 + c*4 + 3] != 0xFF:
                                    valid = False
                                    break
                            if valid:
                                swatch = []
                                for c in range(n):
                                    b, g, r = cobj_data[test_offset+1+c*4 : test_offset+4+c*4]
                                    swatch.append('#%02X%02X%02X' % (r, g, b))
                                part.swatch_colors = swatch
                                return
                        # Also check 4-byte count prefix (uint32 count)
                        test_offset_u32 = offset - (4 + n * 4)
                        if test_offset_u32 >= 0 and cobj_data[test_offset_u32:test_offset_u32+4] == bytes([n, 0, 0, 0]):
                            valid = True
                            for c in range(n):
                                if cobj_data[test_offset_u32 + 4 + c*4 + 3] != 0xFF:
                                    valid = False
                                    break
                            if valid:
                                swatch = []
                                for c in range(n):
                                    b, g, r = cobj_data[test_offset_u32+4+c*4 : test_offset_u32+7+c*4]
                                    swatch.append('#%02X%02X%02X' % (r, g, b))
                                part.swatch_colors = swatch
                                return
        except Exception:
            pass
        return []


    def _collect_parts(self, progress_callback=None):
        if progress_callback:
            try:
                progress_callback({'stage': 'reading', 'percent': 10, 'message': 'Чтение структуры пакета...'})
            except Exception:
                pass
        # Check for Pose Pack across all tuning/snippet types
        SNIPPET_TYPES = (0x7DF2169C, 0x0333406C, 0x738793C9, 0x6017E896, 0x545AC67A, 0x03B33DDF, 0xE882D22F)
        snippets = []
        for st in SNIPPET_TYPES:
            snippets.extend(self.pkg.by_type(st))
            
        self.pose_packs_by_instance = {}
        from .ww_animations import is_ww_animation_snippet, parse_ww_animation_xml
        for snippet_entry in snippets:
            try:
                data = self.pkg.read(snippet_entry)
                if is_ww_animation_snippet(data):
                    parsed_ww = parse_ww_animation_xml(data, self._get_string)
                    if parsed_ww and parsed_ww.get('animationsCount', 0) > 0:
                        self.is_ww_animation = True
                        if not self.ww_animation_data:
                            self.ww_animation_data = parsed_ww
                        else:
                            # Merge multi-snippet WW animations
                            self.ww_animation_data['animations'].extend(parsed_ww.get('animations', []))
                            self.ww_animation_data['animationsCount'] += parsed_ww.get('animationsCount', 0)
                            # Merge objects
                            existing_obj_ids = {o['id'] for o in self.ww_animation_data.get('objects', [])}
                            for obj in parsed_ww.get('objects', []):
                                if obj['id'] not in existing_obj_ids:
                                    self.ww_animation_data['objects'].append(obj)
                                    existing_obj_ids.add(obj['id'])
                            # Merge categories
                            existing_cat_ids = {c['id'] for c in self.ww_animation_data.get('categories', [])}
                            for cat in parsed_ww.get('categories', []):
                                if cat['id'] not in existing_cat_ids:
                                    self.ww_animation_data['categories'].append(cat)
                                    existing_cat_ids.add(cat['id'])
                        if parsed_ww.get('primaryAuthor') and (not self.author or self.author == 'Unknown'):
                            self.author = parsed_ww['primaryAuthor']
                        continue

                text = data.decode('utf-8', errors='ignore')
                low_text = text.lower()
                if 'pose_pack' in low_text or 'pose_list' in low_text or '<i c="animationpose' in low_text or 's4s_mod_type' in low_text:
                    self.pose_packs_by_instance[snippet_entry.instance] = text
                    swapped_inst = ((snippet_entry.instance & 0xFFFFFFFF) << 32) | (snippet_entry.instance >> 32)
                    self.pose_packs_by_instance[swapped_inst] = text
            except Exception:
                pass
        
        if self.is_ww_animation:
            self.is_pose_pack = False
            self.pose_packs_by_instance = {}
            self.pose_pack_data = {}
        elif hasattr(self, 'pose_packs_by_instance') and self.pose_packs_by_instance:
            self.is_pose_pack = True
            first_key = list(self.pose_packs_by_instance.keys())[0]
            self.pose_pack_data = self._parse_pose_pack(self.pose_packs_by_instance[first_key])
            # Do NOT return early, so we can also parse other CAS/Build items in a merged package

        thumbs = {}
        thumbs_sizes = {}
        for entry in self.pkg.by_type(*enums.THUMBNAIL_TYPES):
            if entry.memsize >= thumbs_sizes.get(entry.instance, -1):
                thumbs[entry.instance] = entry.key
                thumbs_sizes[entry.instance] = entry.memsize
        
        cas_parts_by_tuple = {}
        cas_parts_by_inst = {}
        casp_entries = list(self.pkg.by_type(enums.T_CASP))
        total_casp = len(casp_entries)
        parsed_casp_items = []
        for i, entry in enumerate(casp_entries):
            part = casp.parse(self.pkg.read(entry))
            if part is None:
                continue
            thumb_key = self._find_thumb(part, entry, thumbs)
            swatch_ord = part.swatch_order if part.swatch_order is not None else 0xFFFF
            parsed_casp_items.append((swatch_ord, 0 if thumb_key is not None else 1, i, entry, part, thumb_key))
            if progress_callback and total_casp > 30 and (i % 25 == 0 or i == total_casp - 1):
                try:
                    pct = 10 + int(14 * (i + 1) / total_casp)
                    progress_callback({
                        'stage': 'casp',
                        'percent': pct,
                        'current': i + 1,
                        'total': total_casp,
                        'message': f'Чтение ресурсов: {i + 1} / {total_casp}'
                    })
                except Exception:
                    pass

        parsed_casp_items.sort(key=lambda item: (item[0], item[1], item[2]))
        for _, _, _, entry, part, thumb_key in parsed_casp_items:
            info = PartInfo(len(self.parts), part, entry.key)
            info.thumb_key = thumb_key
            info.region_map = self._read_region_map(part)
            cas_parts_by_tuple[entry.key.as_tuple()] = info.index
            cas_parts_by_inst[entry.instance] = info.index
            self.parts.append(info)

        # Check for merge manifest and object entries
        from .merge import MANIFEST_TYPE, parse_merge_manifest
        manifest_entries = self.pkg.by_type(MANIFEST_TYPE)
        
        modls = self.pkg.by_type(0x01661233)
        mlods = self.pkg.by_type(0x01D10F34)
        cobjs = self.pkg.by_type(0x319E4F1D)
        cwals = self.pkg.by_type(0xD5F0F921)
        cflrs = self.pkg.by_type(0xB4F762C9)
        
        if manifest_entries or modls or mlods or cobjs or cwals or cflrs:
            self.is_object = bool(modls or mlods or cobjs or cwals or cflrs)

            obdfs = self.pkg.by_type(0xc0db5ae7)
            obdfs_dict = {e.instance: e for e in obdfs}
            
            obj_thumbs = list(self.pkg.by_type(*enums.THUMBNAIL_TYPES))
            obj_thumbs_dict = {}
            for t in obj_thumbs:
                obj_thumbs_dict.setdefault(t.instance, []).append(t)
            
            obj_thumb_key = None
            if obj_thumbs:
                largest_thumb = max(obj_thumbs, key=lambda x: x.memsize)
                obj_thumb_key = largest_thumb.key

            # Helper to extract diffuse map for walls/floors
            from .rcol import parse_mtnf
            from .dbpf import ResourceKey
            def _extract_swatch_dict(matd_instance):
                r = self.pkg.get_entry(ResourceKey(0x01D0E75D, 0, matd_instance))
                if not r:
                    for cand in self.pkg.by_type(0x01D0E75D):
                        if cand.instance == matd_instance:
                            r = cand
                            break
                if not r: return None
                data = self.pkg.read(r)
                idx = data.find(b'MTRL')
                if idx >= 0:
                    params = parse_mtnf(data[idx:])
                    diffuse = params.get('DiffuseMap')
                    if diffuse is not None:
                        swatch_dict = {'DiffuseMap': diffuse}
                        if 'NormalMap' in params: swatch_dict['NormalMap'] = params['NormalMap']
                        if 'SpecularMap' in params: swatch_dict['SpecularMap'] = params['SpecularMap']
                        return swatch_dict
                return None

            if manifest_entries:
                sub_packages = parse_merge_manifest(self.pkg.read(manifest_entries[0]))
                all_modls = self.pkg.by_type(0x01661233)
                all_mlods = self.pkg.by_type(0x01D10F34)
                all_cobjs = self.pkg.by_type(0x319E4F1D)
                all_objds = self.pkg.by_type(0xC0DB5AE7)
                all_cwals = self.pkg.by_type(0xD5F0F921)
                all_cflrs = self.pkg.by_type(0xB4F762C9)
                all_thumbs = list(self.pkg.by_type(*enums.THUMBNAIL_TYPES))

                # Fast O(1) pre-indexing to avoid millions of comparisons across subpackages
                def _build_entry_index(entries_list):
                    by_tup = {}
                    by_ins = {}
                    for e in entries_list:
                        by_tup.setdefault(e.key.as_tuple(), []).append(e)
                        by_ins.setdefault(e.instance, []).append(e)
                    return by_tup, by_ins

                modls_tup, modls_ins = _build_entry_index(all_modls)
                mlods_tup, mlods_ins = _build_entry_index(all_mlods)
                cobjs_tup, cobjs_ins = _build_entry_index(all_cobjs)
                objds_tup, objds_ins = _build_entry_index(all_objds)
                cwals_tup, cwals_ins = _build_entry_index(all_cwals)
                cflrs_tup, cflrs_ins = _build_entry_index(all_cflrs)
                thumbs_tup, thumbs_ins = _build_entry_index(all_thumbs)
                stbl_cache = {}
                
                total_manifest_subs = len(sub_packages)
                sub_step = 1 if total_manifest_subs <= 20 else (5 if total_manifest_subs <= 100 else 10)
                
                for sub_idx, sub in enumerate(sub_packages):
                    sub_keys = sub['keys']
                    sub_keys_set = set(sub_keys)
                    sub_insts = {inst for t, g, inst in sub_keys}
                    
                    if progress_callback and total_manifest_subs > 5 and (sub_idx % sub_step == 0 or sub_idx == total_manifest_subs - 1):
                        try:
                            pct = 15 + int(15 * (sub_idx + 1) / max(1, total_manifest_subs))
                            progress_callback({
                                'stage': 'catalog',
                                'percent': pct,
                                'current': sub_idx + 1,
                                'total': total_manifest_subs,
                                'message': f'Разбор каталога: {sub_idx + 1} / {total_manifest_subs}'
                            })
                        except Exception:
                            pass
                    
                    def _lookup_entries(by_tup, by_ins):
                        res = []
                        seen = set()
                        for k in sub_keys:
                            for e in by_tup.get(k, ()):
                                if id(e) not in seen:
                                    seen.add(id(e))
                                    res.append(e)
                        for inst in sub_insts:
                            for e in by_ins.get(inst, ()):
                                if id(e) not in seen:
                                    seen.add(id(e))
                                    res.append(e)
                        return res

                    sub_modls = _lookup_entries(modls_tup, modls_ins)
                    sub_mlods = _lookup_entries(mlods_tup, mlods_ins)
                    sub_cobjs = _lookup_entries(cobjs_tup, cobjs_ins)
                    sub_objds = _lookup_entries(objds_tup, objds_ins)
                    sub_cwals = _lookup_entries(cwals_tup, cwals_ins)
                    sub_cflrs = _lookup_entries(cflrs_tup, cflrs_ins)
                    sub_thumbs = _lookup_entries(thumbs_tup, thumbs_ins)
                    
                    sub_meshes = sorted(sub_modls + sub_mlods, key=lambda x: (1 if (x.type == 0x01D10F34 and x.group == 0) or x.type == 0x01661233 else 0, x.memsize), reverse=True)
                    
                    meta_entry = sub_cobjs[0] if sub_cobjs else (sub_objds[0] if sub_objds else (sub_cwals[0] if sub_cwals else (sub_cflrs[0] if sub_cflrs else None)))
                    if meta_entry:
                        sub['objectMetadata'] = self._extract_object_metadata(meta_entry)
                        
                    if not sub.get('objectMetadata') and (sub_meshes or sub_cobjs or sub_objds or sub_cwals or sub_cflrs):
                        stbl_keys = [k for k in sub_keys if k[0] in (0x220557DA, 0x5B0281AC, 0x5B02819E)]
                        stbl_strings = []
                        import struct
                        for k in stbl_keys:
                            if k in stbl_cache:
                                strings = stbl_cache[k]
                            else:
                                entry = self.pkg.get_entry(ResourceKey(*k))
                                strings = []
                                if entry:
                                    data = self.pkg.read(entry)
                                    if data and data[:4] == b'STBL':
                                        try:
                                            num = struct.unpack_from('<I', data, 7)[0]
                                            off = 21
                                            for _ in range(num):
                                                if off + 7 > len(data): break
                                                _, l = struct.unpack_from('<IH', data, off)[0], struct.unpack_from('<H', data, off+5)[0]
                                                off += 7
                                                s = data[off:off+l].decode('utf-8', errors='ignore')
                                                off += l
                                                if s and s not in strings:
                                                    strings.append(s)
                                        except Exception:
                                            pass
                                stbl_cache[k] = strings
                            for s in strings:
                                if s not in stbl_strings:
                                    stbl_strings.append(s)
                        title = stbl_strings[0] if stbl_strings else sub['name']
                        desc = stbl_strings[1] if len(stbl_strings) > 1 else ''
                        sub['objectMetadata'] = {
                            'name': title,
                            'description': desc,
                            'price': 0,
                            'tags': [],
                            'localizations': {
                                '0': {'name': title, 'description': desc}
                            }
                        }

                    # Check for WW animations in subpackage
                    ww_sub_keys = [k for k in sub_keys if k[0] in (0x7DF2169C, 0x0333406C, 0x738793C9, 0x6017E896, 0x545AC67A, 0x03B33DDF, 0xE882D22F)]
                    if ww_sub_keys:
                        for k in ww_sub_keys:
                            e = self.pkg.get_entry(ResourceKey(*k))
                            if e:
                                data = self.pkg.read(e)
                                if is_ww_animation_snippet(data):
                                    parsed_ww = parse_ww_animation_xml(data, self._get_string)
                                    if parsed_ww and parsed_ww.get('animationsCount', 0) > 0:
                                        sub['isWWAnimation'] = True
                                        sub['wwAnimationData'] = parsed_ww
                                        sub['modType'] = 'ww_anim'
                                        self.is_ww_animation = True
                                        if parsed_ww.get('primaryAuthor') and (not sub.get('author') or sub['author'] == 'Unknown'):
                                            sub['author'] = parsed_ww['primaryAuthor']
                                        break

                    # Check if this subpackage belongs to CAS parts
                    cas_indices = []
                    for k in sub_keys:
                        if k in cas_parts_by_tuple:
                            cas_indices.append(cas_parts_by_tuple[k])
                    if not cas_indices:
                        for inst in sub_insts:
                            if inst in cas_parts_by_inst:
                                cas_indices.append(cas_parts_by_inst[inst])
                    
                    if cas_indices:
                        sub['parts'] = sorted(set(cas_indices))
                        continue

                    sub_created_part_indices = []
                    # Handle walls/floors first
                    if sub_cwals or sub_cflrs:
                        bm_type = 'wall' if sub_cwals else 'floor'
                        entries = sub_cwals if sub_cwals else sub_cflrs
                        
                        import struct
                        for i, entry in enumerate(entries):
                            data = self.pkg.read(entry)
                            swatch_list = []
                            idx = 0
                            while True:
                                idx = data.find(b'\x5d\xe7\xd0\x01', idx)
                                if idx < 8:
                                    if idx == -1: break
                                    idx += 1
                                    continue
                                matd_inst = struct.unpack_from('<Q', data, idx - 8)[0]
                                sd = _extract_swatch_dict(matd_inst)
                                if sd:
                                    swatch_list.append(sd)
                                idx += 4
                                if len(swatch_list) >= 3:
                                    break
                            
                            if swatch_list:
                                while len(swatch_list) < 3:
                                    swatch_list.append(swatch_list[-1])
                                part = ObjectPartInfo(len(self.parts), swatch_list, build_mode_type=bm_type)
                                part.key = entry.key  # IMPORTANT for merge mapping
                                part.cobj_key = entry.key
                                part.thumb_key = None
                                specific_thumbs = obj_thumbs_dict.get(entry.instance, [])
                                if specific_thumbs:
                                    largest = max(specific_thumbs, key=lambda x: x.memsize)
                                    part.thumb_key = largest.key
                                elif sub_thumbs:
                                    part.thumb_key = (sub_thumbs[i].key if i < len(sub_thumbs) else sub_thumbs[0].key)
                                else:
                                    part.thumb_key = None
                                self._extract_swatch_colors(part, entry)
                                sub_created_part_indices.append(part.index)
                                self.parts.append(part)
                        sub['parts'] = sub_created_part_indices
                        continue # Done with this subpackage if it was walls/floors
                    
                    if not sub_meshes and not sub_cobjs and not sub_objds:
                        sub['parts'] = []
                        continue
                    
                    fallback_textures = []
                    sub_imgs = [k for k in sub_keys if k[0] in (0x3453CF95, 0x00B2D882)]
                    if sub_imgs:
                        img_entries = [self.pkg.get_entry(ResourceKey(*k)) for k in sub_imgs]
                        img_entries = [e for e in img_entries if e is not None]
                        if not img_entries:
                            img_entries = [e for e in self.pkg.by_type(0x3453CF95) + self.pkg.by_type(0x00B2D882) if e.instance in sub_insts]
                        if img_entries:
                            img_entries.sort(key=lambda x: x.memsize, reverse=True)
                            max_size = img_entries[0].memsize
                            for e in img_entries:
                                if e.memsize >= max_size * 0.9:
                                    fallback_textures.append(ResourceKey(e.type, e.group, e.instance))

                    catalog_entries = sub_cobjs if sub_cobjs else sub_objds
                    if catalog_entries:
                        for i, objd in enumerate(catalog_entries):
                            fallback_tex = fallback_textures[i % len(fallback_textures)] if fallback_textures else None
                            
                            part = ObjectPartInfo(len(self.parts), [], fallback_texture=fallback_tex)
                            part.mesh_key = sub_meshes[0].key if sub_meshes else None
                            part.mesh_keys = [m.key for m in sub_meshes] if sub_meshes else []
                            part.cobj_key = objd.key
                            part.key = objd.key
                            part.variant_hash = self._find_material_variant_hash(objd.key, obdfs_dict)
                            
                            specific_thumbs = obj_thumbs_dict.get(objd.instance, [])
                            if specific_thumbs:
                                largest = max(specific_thumbs, key=lambda x: x.memsize)
                                part.thumb_key = largest.key
                            elif sub_thumbs:
                                part.thumb_key = (sub_thumbs[i].key if i < len(sub_thumbs) else sub_thumbs[0].key)
                            else:
                                part.thumb_key = None
                            
                            self._extract_swatch_colors(part, objd)
                            sub_created_part_indices.append(part.index)
                            self.parts.append(part)
                    elif fallback_textures:
                        for i, fb_tex in enumerate(fallback_textures):
                            part = ObjectPartInfo(len(self.parts), [], fallback_texture=fb_tex)
                            part.mesh_key = sub_meshes[0].key if sub_meshes else None
                            part.mesh_keys = [m.key for m in sub_meshes] if sub_meshes else []
                            part.key = fb_tex
                            part.cobj_key = fb_tex
                            part.thumb_key = (sub_thumbs[i].key if i < len(sub_thumbs) else (sub_thumbs[0].key if sub_thumbs else None))
                            sub_created_part_indices.append(part.index)
                            self.parts.append(part)
                    elif sub_meshes:
                        part = ObjectPartInfo(len(self.parts), [], fallback_texture=None)
                        part.mesh_key = sub_meshes[0].key
                        part.mesh_keys = [m.key for m in sub_meshes]
                        part.key = sub_meshes[0].key
                        part.cobj_key = sub_meshes[0].key
                        part.thumb_key = max(sub_thumbs, key=lambda x: x.memsize).key if sub_thumbs else None
                        sub_created_part_indices.append(part.index)
                        self.parts.append(part)
                    sub['parts'] = sub_created_part_indices
                # Check for any unmanifested WW animation snippets (e.g. injected into merge pack without S4S manifest entry)
                all_manifest_keys = set()
                all_manifest_instances = set()
                for sub in sub_packages:
                    for k in sub.get('keys', []):
                        if isinstance(k, tuple):
                            all_manifest_keys.add(k)
                            all_manifest_instances.add(k[2] if len(k) > 2 else 0)
                        elif isinstance(k, str) and '-' in k:
                            parts = k.split('-')
                            if len(parts) >= 3:
                                try:
                                    t, g, inst = int(parts[0]), int(parts[1]), int(parts[2])
                                    all_manifest_keys.add((t, g, inst))
                                    all_manifest_instances.add(inst)
                                except Exception:
                                    pass

                from .ww_animations import is_ww_animation_snippet, parse_ww_animation_xml
                ww_types = (0x7DF2169C, 0x0333406C, 0x738793C9, 0x6017E896, 0x545AC67A, 0x03B33DDF, 0xE882D22F)
                unmanifested_ww_subs = []
                for t in ww_types:
                    for e in self.pkg.by_type(t):
                        if e.key.as_tuple() not in all_manifest_keys and e.instance not in all_manifest_instances:
                            try:
                                raw = self.pkg.read(e)
                                if is_ww_animation_snippet(raw):
                                    parsed = parse_ww_animation_xml(raw, self._get_string)
                                    if parsed and parsed.get('animationsCount', 0) > 0:
                                        pkg_n = parsed.get('packageName')
                                        if pkg_n:
                                            name = pkg_n.replace(':', ' - ')
                                        else:
                                            name = f"{parsed.get('primaryAuthor') or self.author or 'WW'}: Animations"
                                        unmanifested_ww_subs.append({
                                            'name': name,
                                            'author': parsed.get('primaryAuthor') or self.author or 'Unknown',
                                            'isWWAnimation': True,
                                            'wwAnimationData': parsed,
                                            'modType': 'ww_anim',
                                            'isObject': False,
                                            'isCasPose': False,
                                            'parts': [],
                                            'keys': [(e.type, e.group, e.instance)]
                                        })
                                        self.is_ww_animation = True
                                        if not self.ww_animation_data:
                                            self.ww_animation_data = dict(parsed)
                            except Exception:
                                pass
                if unmanifested_ww_subs:
                    # Place WW animations at the beginning of sub_packages
                    sub_packages = unmanifested_ww_subs + sub_packages

                self.merge_data = sub_packages
                        
            else:
                # Standalone parsing
                if cwals or cflrs:
                    self.build_mode_type = 'wall' if cwals else 'floor'
                    entries = cwals if cwals else cflrs
                    import struct
                    for entry in entries:
                        data = self.pkg.read(entry)
                        swatch_list = []
                        idx = 0
                        while True:
                            idx = data.find(b'\x5d\xe7\xd0\x01', idx)
                            if idx < 8:
                                if idx == -1: break
                                idx += 1
                                continue
                            matd_inst = struct.unpack_from('<Q', data, idx - 8)[0]
                            sd = _extract_swatch_dict(matd_inst)
                            if sd:
                                swatch_list.append(sd)
                            idx += 4
                            if len(swatch_list) >= 3:
                                break
                        
                        if swatch_list:
                            while len(swatch_list) < 3:
                                swatch_list.append(swatch_list[-1])
                            part = ObjectPartInfo(len(self.parts), swatch_list, build_mode_type=self.build_mode_type)
                            part.key = entry.key  # IMPORTANT for merge mapping
                            part.thumb_key = obj_thumb_key
                            specific_thumbs = obj_thumbs_dict.get(entry.instance, [])
                            if specific_thumbs:
                                largest = max(specific_thumbs, key=lambda x: x.memsize)
                                part.thumb_key = largest.key
                            self._extract_swatch_colors(part, entry)
                            self.parts.append(part)
                elif modls or mlods or cobjs:
                    all_meshes = sorted(modls + mlods, key=lambda x: (1 if (x.type == 0x01D10F34 and x.group == 0) or x.type == 0x01661233 else 0, x.memsize), reverse=True)
                    best_mesh = all_meshes[0] if all_meshes else None
                    sub_img_entries = list(self.pkg.by_type(0x3453CF95)) + list(self.pkg.by_type(0x00B2D882))
                    
                    if cobjs:
                        fallback_textures = []
                        if sub_img_entries:
                            sub_img_entries.sort(key=lambda x: x.memsize, reverse=True)
                            max_size = sub_img_entries[0].memsize
                            for e in sub_img_entries:
                                if e.memsize >= max_size * 0.9:
                                    fallback_textures.append(ResourceKey(e.type, e.group, e.instance))

                        for i, objd in enumerate(cobjs):
                            fallback_tex = fallback_textures[i % len(fallback_textures)] if fallback_textures else None
                                
                            part = ObjectPartInfo(len(self.parts), [], fallback_texture=fallback_tex)
                            part.mesh_key = best_mesh.key if best_mesh else None
                            part.mesh_keys = [m.key for m in all_meshes] if all_meshes else []
                            part.cobj_key = objd.key
                            part.variant_hash = self._find_material_variant_hash(objd.key, obdfs_dict)
                            
                            specific_thumbs = obj_thumbs_dict.get(objd.instance, [])
                            if specific_thumbs:
                                largest = max(specific_thumbs, key=lambda x: x.memsize)
                                part.thumb_key = largest.key
                            else:
                                part.thumb_key = obj_thumb_key
                            
                            if not part.mesh_key and fallback_tex:
                                part.textures['DiffuseMap'] = fallback_tex
                                
                            self._extract_swatch_colors(part, objd)
                            self.parts.append(part)
                    elif best_mesh:
                        fallback_tex = None
                        if sub_img_entries:
                            fallback_tex = ResourceKey(sub_img_entries[0].type, sub_img_entries[0].group, sub_img_entries[0].instance)
                        part = ObjectPartInfo(len(self.parts), [], fallback_texture=fallback_tex)
                        part.mesh_key = best_mesh.key
                        part.mesh_keys = [m.key for m in all_meshes] if all_meshes else []
                        part.thumb_key = obj_thumb_key
                        self.parts.append(part)

        # Check for CAS Poses
        if not self.is_pose_pack and not self.is_ww_animation and not self.parts and not self.is_object:
            clip_entries = self.pkg.by_type(0xBC4A5044, 0x6B20C4F3)
            if clip_entries:
                clips = []
                traits = []
                for entry in clip_entries:
                    if entry.key.type == 0xBC4A5044:
                        try:
                            name = extract_clip_name_from_data(self.pkg.read(entry))
                            if name and name not in clips:
                                clips.append(name)
                                tr = parse_trait_from_clip_name(name)
                                if tr and tr not in traits:
                                    traits.append(tr)
                        except Exception:
                            pass
                if not clips:
                    for entry in clip_entries:
                        if entry.key.type == 0x6B20C4F3:
                            try:
                                name = extract_clip_name_from_data(self.pkg.read(entry))
                                if name and name not in clips:
                                    clips.append(name)
                                    tr = parse_trait_from_clip_name(name)
                                    if tr and tr not in traits:
                                        traits.append(tr)
                                if len(clips) >= 10:
                                    break
                            except Exception:
                                pass
                if traits or any('cas' in c.lower() for c in clips) or len(clip_entries) > 0:
                    self.is_cas_pose = True
                    self.cas_pose_clips = clips
                    self.cas_pose_traits = traits
                    self.cas_pose_trait = traits[0] if traits else (clips[0] if clips else None)
                    self.cas_pose_count = len(clips)

    def _find_material_variant_hash(self, objd_key, obdfs_dict=None):
        """Finds the FNV32 hash of the MaterialVariant string from the matching OBDF (Object Definition)."""
        import re
        if obdfs_dict is not None:
            e = obdfs_dict.get(objd_key.instance)
            obdfs = [e] if e else []
        else:
            obdfs = [e for e in self.pkg.by_type(0xc0db5ae7) if e.instance == objd_key.instance]
        if obdfs:
            data = self.pkg.read(obdfs[0])
            strings = re.findall(b'[a-zA-Z0-9_-]*[mM]aterial[vV]ariant', data)
            if strings:
                s = strings[0].decode('utf-8', errors='ignore').lower()
                h = 0x811c9dc5
                for c in s.encode('utf-8'):
                    h = (h * 0x1000193) & 0xFFFFFFFF
                    h ^= c
                return h
        return None

    def _read_region_map(self, part):
        rm_key = part.region_map_key()
        if not rm_key:
            return None
        if not hasattr(self, '_rmap_cache'):
            self._rmap_cache = {}
        if rm_key in self._rmap_cache:
            return self._rmap_cache[rm_key]
        data, _source = read_resource(self.pkg, rm_key)
        res = rmap.summary(data) if data else None
        self._rmap_cache[rm_key] = res
        return res

    def _region_map_raw(self, part):
        """Полный разбор RegionMap — нужен для отбора вариантов меша."""
        rm_key = part.region_map_key()
        if not rm_key:
            return None
        if not hasattr(self, '_rmap_raw_cache'):
            self._rmap_raw_cache = {}
        if rm_key in self._rmap_raw_cache:
            return self._rmap_raw_cache[rm_key]
        data, _source = read_resource(self.pkg, rm_key)
        res = rmap.parse(data) if data else None
        self._rmap_raw_cache[rm_key] = res
        return res

    def _get_string(self, key_hash):
        if not hasattr(self, '_stbl_cache'):
            self._stbl_cache = {}
            stbls = self.pkg.by_type(0x220557DA) + self.pkg.by_type(0x5B0281AC) + self.pkg.by_type(0x5B02819E)
            for stbl in stbls:
                lang_code = (stbl.instance >> 56) & 0xFF
                if lang_code not in self._stbl_cache:
                    self._stbl_cache[lang_code] = {}
                    
                stbl_data = self.pkg.read(stbl)
                if not stbl_data or stbl_data[:4] != b'STBL': continue
                
                import struct
                try:
                    num_entries = struct.unpack_from('<I', stbl_data, 7)[0]
                    offset = 21
                    for _ in range(num_entries):
                        if offset + 7 > len(stbl_data): break
                        key = struct.unpack_from('<I', stbl_data, offset)[0]
                        str_len = struct.unpack_from('<H', stbl_data, offset+5)[0]
                        offset += 7
                        if offset + str_len > len(stbl_data): break
                        self._stbl_cache[lang_code][key] = stbl_data[offset:offset+str_len].decode('utf-8', errors='ignore')
                        offset += str_len
                except:
                    pass

        for lang_code in (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22):
            if lang_code in self._stbl_cache and key_hash in self._stbl_cache[lang_code]:
                return self._stbl_cache[lang_code][key_hash]
        for lang_code, strings in self._stbl_cache.items():
            if key_hash in strings:
                return strings[key_hash]
        return None

    def _parse_pose_pack(self, xml_text):
        import xml.etree.ElementTree as ET
        data = {}
        try:
            root = ET.fromstring(xml_text)
            
            def get_text(node):
                return node.text if node is not None else ''
                
            def resolve_or_text(node):
                if node is None or not node.text: return ''
                t = node.text
                if t.startswith('0x') or t.startswith('0X'):
                    try:
                        h = int(t, 16)
                        res = self._get_string(h)
                        if res: return res
                    except ValueError:
                        pass
                return t

            data['display_name'] = resolve_or_text(root.find(".//T[@n='display_name']"))
            data['creator_name'] = resolve_or_text(root.find(".//T[@n='creator_name']"))
            data['description'] = resolve_or_text(root.find(".//T[@n='description']"))
            pack_icon = get_text(root.find(".//T[@n='icon']"))
            data['icon'] = pack_icon
            
            poses = []
            pose_list = root.find(".//L[@n='pose_list']")
            if pose_list is not None:
                for u in list(pose_list):
                    pose = {}
                    pose['name'] = resolve_or_text(u.find(".//T[@n='pose_display_name']")) or get_text(u.find(".//T[@n='pose_name']"))
                    pose['clip_name'] = get_text(u.find(".//T[@n='pose_name']"))
                    pose['description'] = resolve_or_text(u.find(".//T[@n='pose_description']"))
                    pose['icon'] = get_text(u.find(".//T[@n='icon']"))
                    poses.append(pose)
            elif root.find(".//T[@n='pose_name']") is not None:
                # Single pose snippet
                pose = {
                    'name': resolve_or_text(root.find(".//T[@n='pose_display_name']")) or get_text(root.find(".//T[@n='pose_name']")),
                    'clip_name': get_text(root.find(".//T[@n='pose_name']")),
                    'description': resolve_or_text(root.find(".//T[@n='pose_description']")),
                    'icon': pack_icon
                }
                poses.append(pose)
                    
            data['poses'] = poses

            # If pack_icon is dummy or missing, fallback to first pose's icon
            if not pack_icon or pack_icon.endswith(':0000000000000000') or pack_icon.endswith(':95840c0388906fdd'):
                for p in poses:
                    if p.get('icon') and not p['icon'].endswith(':0000000000000000') and not p['icon'].endswith(':95840c0388906fdd'):
                        data['icon'] = p['icon']
                        break
        except Exception as e:
            data['error'] = str(e)
            
        self.pose_pack_data = data
        return data

    def _find_thumb(self, part, entry, thumbs):
        """Превью: ссылка swatchIndex из CASP, TGIs, прямое совпадение instance или 64-bit swapped (СТРОГО тип из THUMBNAIL_TYPES)."""
        key = part.key_at(part.swatch_index)
        if key is not None and key.type in enums.THUMBNAIL_TYPES and self.pkg.get_entry(key) is not None:
            return key
        if getattr(part, 'tgis', None):
            for tgi in part.tgis:
                if tgi.type in enums.THUMBNAIL_TYPES and self.pkg.get_entry(tgi) is not None:
                    return tgi
        hit = thumbs.get(entry.instance)
        if hit is not None and hit.type in enums.THUMBNAIL_TYPES:
            return hit
        swapped = ((entry.instance & 0xFFFFFFFF) << 32) | (entry.instance >> 32)
        hit_swapped = thumbs.get(swapped)
        if hit_swapped is not None and hit_swapped.type in enums.THUMBNAIL_TYPES:
            return hit_swapped
        return None

    @property
    def has_mesh(self):
        if self.is_object: return True
        return any(getattr(p, 'available_lod_levels', lambda pkg: False)(self.pkg) for p in self.parts if hasattr(p, 'available_lod_levels'))

    @property
    def is_overlay(self):
        """Оверлей — когда ни одна часть не объявляет меш вовсе или все части относятся к категориям оверлеев без меша в пакете."""
        if self.is_object: return False
        if not self.parts: return False
        geom_count = self.pkg.type_counts().get(enums.T_GEOM, 0) + self.pkg.type_counts().get(0x015A1849, 0) + self.pkg.type_counts().get(0xAC16FBEC, 0)
        if geom_count == 0:
            if all(getattr(p, 'part', None) and enums.overlay_target(getattr(p.part, 'body_type_name', None)) != 'unknown' for p in self.parts):
                return True
        return not any(getattr(p, 'lod_levels', False) for p in self.parts)

    def resource_counts(self):
        out = {}
        for rtype, count in self.pkg.type_counts().items():
            name = enums.RESOURCE_NAMES.get(rtype, '0x%08X' % rtype)
            out[name] = out.get(name, 0) + count
        return out

    def to_json(self, progress_callback=None):
        with self.pkg.open_stream():
            return self._to_json_impl(progress_callback=progress_callback)

    def _to_json_impl(self, progress_callback=None):
        cache = {}
        counts = self.resource_counts()
        is_cas = len(self.parts) > 0
        is_obj = self.is_object
        is_merged = self.is_merged
        is_pose = getattr(self, 'is_pose_pack', False)
        
        preset_count = self.pkg.type_counts().get(enums.T_CAS_PRESET, 0)
        is_preset = preset_count > 0
        is_body_preset = False
        preset_type = None
        if is_preset:
            for entry in self.pkg.by_type(enums.T_CAS_PRESET):
                try:
                    raw = self.pkg.read(entry)
                    if len(raw) >= 20:
                        ver, age_gender, gender, species, region = struct.unpack('<IIIII', raw[:20])
                        if region in (28, 29, 30, 31, 32, 33, 34, 35, 36) or region == 28:
                            is_body_preset = True
                            preset_type = 'Body Preset'
                            break
                        elif region in PRESET_REGIONS:
                            preset_type = PRESET_REGIONS[region]
                except Exception:
                    pass
            if not preset_type or preset_type == 'Preset':
                fname_low = os.path.basename(self.pkg.path).lower()
                if 'ear' in fname_low and 'earring' not in fname_low: preset_type = 'Ears Preset'
                elif 'nose' in fname_low: preset_type = 'Nose Preset'
                elif 'eye' in fname_low and 'brow' not in fname_low: preset_type = 'Eyes Preset'
                elif 'mouth' in fname_low or 'lip' in fname_low: preset_type = 'Mouth Preset'
                elif 'cheek' in fname_low: preset_type = 'Cheeks Preset'
                elif 'head' in fname_low: preset_type = 'Head Preset'
                elif 'jaw' in fname_low: preset_type = 'Jaw Preset'
                elif 'chin' in fname_low: preset_type = 'Chin Preset'
                elif 'brow' in fname_low: preset_type = 'Eyebrows Preset'
                elif 'body' in fname_low: preset_type = 'Body Preset'
                else: preset_type = 'Body Preset' if is_body_preset else 'Preset'

        tuning_keys = ('DATA', 'SimData', 'Tuning', 'XML', 'Snippet')
        has_tuning = any(counts.get(k, 0) > 0 for k in tuning_keys) or any(t in self.pkg.type_counts() for t in (0x545AC67A, 0xE882D22F, 0x738793C9, 0x6017E896, 0x03B33DDF, 0x02DC343F, 0x598F28E7, 0xDEBAFB73, 0x0C77D39A, 0x0C772E27, 0xCB5FDDC7, 0xB61DE6B4, 0x9902FA76, 0xB0118C15, 0x16CA6BC4, 0xEB97F823, 0xD3044521))
        stbl_c = counts.get('STBL', 0)

        has_hotspot = any(t in self.pkg.type_counts() for t in (0x8B18CA4F, 0x8B18FF6E, enums.T_HOTSPOT))
        has_sim_mod = 0xC5F6763E in self.pkg.type_counts() or enums.T_SIM_MODIFIER in self.pkg.type_counts()
        has_deformer = any(t in self.pkg.type_counts() for t in (0xDB43E069, 0x0355E0A6, 0x067CAA11))
        is_slider = False
        if not (is_cas or is_obj or is_pose or is_merged or is_preset):
            if has_hotspot or (has_sim_mod and has_deformer) or (has_sim_mod and not stbl_c and not has_tuning):
                is_slider = True

        is_stbl = False
        is_xml = False
        is_other = False
        is_cas_pose = getattr(self, 'is_cas_pose', False)
        is_ww_anim = getattr(self, 'is_ww_animation', False)
        if is_ww_anim:
            is_pose = False
            if not self.is_merged:
                is_obj = False
                self.is_object = False
        if not (is_cas or is_obj or is_pose or is_merged or is_preset or is_slider or is_cas_pose or is_ww_anim):
            if not has_tuning and stbl_c > 0:
                is_stbl = True
            elif has_tuning:
                is_xml = True
            elif stbl_c > 0:
                is_stbl = True
            else:
                is_other = True

        low = self.pkg.path.lower()
        is_dis = low.endswith('.packageoff') or self.rel_path.lower().endswith('.packageoff')

        serialized_merge_data = []
        if self.merge_data:
            entry_by_tgi = {}
            entry_by_ti = {}
            for e in self.pkg.entries:
                entry_by_tgi[(e.type, e.group, e.instance)] = e
                entry_by_ti[(e.type, e.instance)] = e
            for sub in self.merge_data:
                sub_copy = dict(sub)
                raw_keys = sub_copy.get('keys') or ()
                matched_entries = []
                seen_ent_keys = set()
                for rk in raw_keys:
                    t = g = inst = None
                    if isinstance(rk, (list, tuple)) and len(rk) >= 3:
                        try:
                            t, g, inst = int(rk[0]), int(rk[1]), int(rk[2])
                        except (TypeError, ValueError):
                            t = g = inst = None
                    elif isinstance(rk, str):
                        parts = rk.split('-')
                        if len(parts) >= 3:
                            try:
                                t, g, inst = int(parts[0]), int(parts[1]), int(parts[2])
                            except (TypeError, ValueError):
                                t = g = inst = None
                    if t is not None:
                        ent = entry_by_tgi.get((t, g, inst)) or entry_by_ti.get((t, inst))
                        if ent is not None:
                            ek = ent.key.as_tuple()
                            if ek not in seen_ent_keys:
                                seen_ent_keys.add(ek)
                                matched_entries.append(ent)
                sub_copy['size'] = sum(int(e.filesize or e.memsize or 0) for e in matched_entries)
                sub_copy['totalEntries'] = len(matched_entries) if matched_entries else len(raw_keys)
                if not sub_copy.get('resourceCounts') and matched_entries:
                    rc = {}
                    for ent in matched_entries:
                        rname = enums.RESOURCE_NAMES.get(ent.type, '0x%08X' % ent.type)
                        rc[rname] = rc.get(rname, 0) + 1
                    sub_copy['resourceCounts'] = rc
                if 'keys' in sub_copy:
                    k_val = sub_copy['keys']
                    if isinstance(k_val, (set, frozenset, list, tuple)):
                        sub_copy['keys'] = [list(k) if isinstance(k, tuple) else k for k in k_val]
                        sub_copy['cobjInstances'] = [
                            f'0x{k[2]:016X}' for k in k_val
                            if isinstance(k, (list, tuple)) and len(k) >= 3 and k[0] in (0x319E4F1D, 0xC0DB5AE7)
                        ]
                if sub_copy.get('isWWAnimation') and sub_copy.get('wwAnimationData'):
                    try:
                        from ts4 import ww_props
                        sub_copy['wwAnimationData'] = ww_props.resolve_ww_animation_objects(sub_copy['wwAnimationData'], mods_dir=getattr(self, 'path', None))
                    except Exception:
                        pass
                serialized_merge_data.append(sub_copy)

        ww_anim_data = getattr(self, 'ww_animation_data', {})
        if is_ww_anim and ww_anim_data:
            try:
                from ts4 import ww_props
                ww_anim_data = ww_props.resolve_ww_animation_objects(ww_anim_data, mods_dir=getattr(self, 'path', None))
                self.ww_animation_data = ww_anim_data
            except Exception:
                pass

        total_parts = len(self.parts)
        parts_data = []
        step_p = 1 if total_parts <= 20 else (5 if total_parts <= 100 else 10)
        for p_idx, p in enumerate(self.parts):
            parts_data.append(p.to_json(self.pkg, cache))
            if progress_callback and (p_idx % step_p == 0 or p_idx == total_parts - 1):
                try:
                    pct = 75 + int(22 * (p_idx + 1) / max(1, total_parts))
                    progress_callback({
                        'stage': 'resolving',
                        'percent': pct,
                        'current': p_idx + 1,
                        'total': total_parts,
                        'message': f'Обработка моделей: {p_idx + 1} / {total_parts}'
                    })
                except Exception:
                    pass

        return {
            'name': os.path.basename(self.pkg.path),
            'relPath': self.rel_path,
            'size': self.pkg.size,
            'mtime': self.pkg.mtime,
            'author': self.author,
            'totalEntries': len(self.pkg.entries),
            'resourceCounts': counts,
            'partCount': len(self.parts),
            'hasMesh': self.has_mesh or self.is_object,
            'isObject': self.is_object,
            'isOverlay': self.is_overlay,
            'build_mode_type': self.build_mode_type,
            'isBuildMode': bool(self.build_mode_type),
            'isMerged': self.is_merged,
            'subPackageCount': len(serialized_merge_data) if serialized_merge_data else (len(self.merge_data) if self.merge_data else 0),
            'isPosePack': is_pose,
            'posePackData': getattr(self, 'pose_pack_data', {}),
            'isWWAnimation': is_ww_anim,
            'wwAnimationData': getattr(self, 'ww_animation_data', {}),
            'wwAnimCount': getattr(self, 'ww_animation_data', {}).get('animationsCount', 0) if is_ww_anim else 0,
            'isCasPose': is_cas_pose,
            'casPoseTrait': getattr(self, 'cas_pose_trait', None),
            'casPoseTraits': getattr(self, 'cas_pose_traits', []),
            'casPoseClips': getattr(self, 'cas_pose_clips', []),
            'casPoseCount': getattr(self, 'cas_pose_count', 0),
            'mergeData': serialized_merge_data,
            'parts': parts_data,
            'objectMetadata': self._extract_object_metadata(),
            'hasEmbeddedThumbnail': any(e.type in enums.THUMBNAIL_TYPES for e in self.pkg.entries),
            'isPreset': is_preset,
            'isBodyPreset': is_body_preset,
            'presetType': preset_type,
            'isSlider': is_slider,
            'isStbl': is_stbl,
            'isXml': is_xml,
            'isOther': is_other,
            'isDisabled': is_dis,
        }

    def _get_string(self, key_hash):
        if not hasattr(self, '_stbl_cache'):
            self._stbl_cache = {}
            stbls = self.pkg.by_type(0x220557DA)
            for stbl in stbls:
                lang_code = (stbl.instance >> 56) & 0xFF
                if lang_code not in self._stbl_cache:
                    self._stbl_cache[lang_code] = {}
                    
                stbl_data = self.pkg.read(stbl)
                if not stbl_data or stbl_data[:4] != b'STBL': continue
                
                import struct
                try:
                    num_entries = struct.unpack_from('<I', stbl_data, 7)[0]
                    offset = 21
                    for _ in range(num_entries):
                        if offset + 7 > len(stbl_data): break
                        key = struct.unpack_from('<I', stbl_data, offset)[0]
                        str_len = struct.unpack_from('<H', stbl_data, offset+5)[0]
                        offset += 7
                        if offset + str_len > len(stbl_data): break
                        self._stbl_cache[lang_code][key] = stbl_data[offset:offset+str_len].decode('utf-8', errors='ignore')
                        offset += str_len
                except:
                    pass

        for lang_code in (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22):
            if lang_code in self._stbl_cache and key_hash in self._stbl_cache[lang_code]:
                return self._stbl_cache[lang_code][key_hash]
        for lang_code, strings in self._stbl_cache.items():
            if key_hash in strings:
                return strings[key_hash]
        return None

    def _extract_object_metadata(self, objd_entry=None):
        CATALOG_TYPES = (0x319E4F1D, 0xD5F0F921, 0xB4F762C9)
        if objd_entry is None:
            for t in CATALOG_TYPES:
                objds = self.pkg.by_type(t)
                if objds:
                    objd_entry = objds[0]
                    break
            if not objd_entry:
                return None
        elif getattr(objd_entry, 'type', None) not in CATALOG_TYPES:
            found = None
            if hasattr(objd_entry, 'instance'):
                from .dbpf import ResourceKey
                for t in CATALOG_TYPES:
                    found = self.pkg.get_entry(ResourceKey(t, 0, objd_entry.instance)) or self.pkg.get_entry(ResourceKey(t, 0x80000000, objd_entry.instance))
                    if found:
                        break
                if not found:
                    for t in CATALOG_TYPES:
                        for e in self.pkg.by_type(t):
                            if e.instance == objd_entry.instance:
                                found = e
                                break
                        if found:
                            break
            if found:
                objd_entry = found
            else:
                return None
        
        cobj_data = self.pkg.read(objd_entry)
        if len(cobj_data) < 20:
            return None
            
        import struct
        name_hash = struct.unpack_from('<I', cobj_data, 8)[0]
        desc_hash = struct.unpack_from('<I', cobj_data, 12)[0]
        price = struct.unpack_from('<I', cobj_data, 16)[0]
        
        if not hasattr(self, '_stbl_cache'):
            self._stbl_cache = {}
            stbls = self.pkg.by_type(0x220557DA) + self.pkg.by_type(0x5B0281AC) + self.pkg.by_type(0x5B02819E)
            for stbl in stbls:
                lang_code = (stbl.instance >> 56) & 0xFF
                if lang_code not in self._stbl_cache:
                    self._stbl_cache[lang_code] = {}
                    
                stbl_data = self.pkg.read(stbl)
                if not stbl_data or stbl_data[:4] != b'STBL': continue
                
                try:
                    num_entries = struct.unpack_from('<I', stbl_data, 7)[0]
                    offset = 21
                    for _ in range(num_entries):
                        if offset + 7 > len(stbl_data): break
                        key = struct.unpack_from('<I', stbl_data, offset)[0]
                        str_len = struct.unpack_from('<H', stbl_data, offset+5)[0]
                        offset += 7
                        if offset + str_len > len(stbl_data): break
                        self._stbl_cache[lang_code][key] = stbl_data[offset:offset+str_len].decode('utf-8', errors='ignore')
                        offset += str_len
                except Exception:
                    pass
                    
        localizations = {}
        for lang_code, strings in self._stbl_cache.items():
            if name_hash in strings or desc_hash in strings:
                localizations[str(lang_code)] = {
                    'name': strings.get(name_hash, ''),
                    'description': strings.get(desc_hash, '')
                }
                
        # Extract tags using a sliding window uint32 scan
        tag_list = []
        try:
            from . import tags as tag_dict
            found = set()
            for i in range(len(cobj_data) - 3):
                val = struct.unpack_from('<I', cobj_data, i)[0]
                if val in tag_dict.TAGS:
                    found.add(val)
            for val in sorted(found):
                tag_name = tag_dict.TAGS[val]
                if '_' in tag_name:
                    parts = tag_name.split('_', 1)
                    cat_str = parts[0]
                    tag_str = parts[1]
                else:
                    cat_str = 'Object'
                    tag_str = tag_name
                tag_list.append(f"{cat_str}: {tag_str}")
        except Exception:
            pass

        return {
            'price': price,
            'localizations': localizations,
            'tagList': tag_list,
            'tagCount': len(tag_list)
        }
        
    def _write_zsm(self, cache_file, header, positions, normals, uvs, indices, skin_indices=None, skin_weights=None, uv2s=None):
        _write_zsm_file(cache_file, header, positions, normals, uvs, indices, skin_indices=skin_indices, skin_weights=skin_weights, uv2s=uv2s)

    def mesh_json(self, part_index=0, lod=0, check_aborted=None):
        """Геометрия части. Возвращает None если меш внешний или отсутствует."""
        if not self.parts:
            return None
        part_index = max(0, min(part_index, len(self.parts) - 1))
        part = self.parts[part_index]
        is_part_object = isinstance(part, ObjectPartInfo)
        
        if is_part_object:
            modls = self.pkg.by_type(0x01661233)
            mlods = self.pkg.by_type(0x01D10F34)
            all_meshes = sorted(modls + mlods, key=lambda x: (1 if (x.type == 0x01D10F34 and x.group == 0) or x.type == 0x01661233 else 0, x.memsize), reverse=True)
            
            if getattr(part, 'build_mode_type', None):
                from .rcol import generate_buildmode_mesh
                g = generate_buildmode_mesh(part.build_mode_type)
                cache_key = ('build_mode', part.build_mode_type, lod)
                cache_file = os.path.join(MESH_CACHE_DIR, _mesh_cache_name(self.pkg.path, cache_key))
                if _is_zsm_valid(cache_file):
                    return cache_file
                    
                sub_count = len(g.groups) if hasattr(g, 'groups') and g.groups else 1
                header = {
                    'partIndex': part_index,
                    'lod': lod,
                    'lodLevels': [0],
                    'meshSource': 'package',
                    'submeshCount': sub_count,
                    'variantCount': 1,
                    'groups': g.groups if hasattr(g, 'groups') and g.groups else [],
                    'materials': [{'shader': 'Phong'}] * sub_count,
                    'vertexCount': len(g.positions) // 3,
                    'faceCount': len(g.indices) // 3,
                    'bounds': g.bounds,
                    'shader': 'Phong',
                    'isObject': True,
                    'isBuildMode': True
                }
                self._write_zsm(cache_file, header, g.positions, g.normals, g.uvs, g.indices)
                return cache_file

            if not all_meshes:
                return None
                
            mesh_entries_to_try = []
            if hasattr(part, 'mesh_keys') and part.mesh_keys:
                lod_index = min(lod, len(part.mesh_keys) - 1)
                for mk in part.mesh_keys[lod_index:]:
                    entry = self.pkg.get_entry(mk)
                    if entry and entry not in mesh_entries_to_try:
                        mesh_entries_to_try.append(entry)
            
            # Append all_meshes only as a last-resort fallback for STANDALONE packages (never merged!)
            if not mesh_entries_to_try and not self.is_merged:
                lod_index_all = min(lod, len(all_meshes) - 1)
                for m in all_meshes[lod_index_all:]:
                    if m not in mesh_entries_to_try:
                        mesh_entries_to_try.append(m)
                
            lod_count = len(part.mesh_keys) if hasattr(part, 'mesh_keys') and part.mesh_keys else len(all_meshes)
            for m_entry in mesh_entries_to_try:
                if check_aborted and check_aborted(): return None
                if not m_entry: continue
                cache_key = ('object', m_entry.key.as_tuple(), lod)
                if cache_key in self._mesh_cache:
                    res = dict(self._mesh_cache[cache_key])
                    res['partIndex'] = part_index
                    return res

                cache_file = os.path.join(MESH_CACHE_DIR, _mesh_cache_name(self.pkg.path, cache_key))
                if _is_zsm_valid(cache_file):
                    return cache_file

                data = self.pkg.read(m_entry)
                if MESH_EXECUTOR:
                    from .worker import parse_and_save_mesh_worker
                    try:
                        future = MESH_EXECUTOR.submit(parse_and_save_mesh_worker, data, part_index, lod, lod_count, cache_file)
                        success, res_file = future.result(timeout=10.0)
                        if success:
                            return res_file
                    except Exception:
                        pass
                else:
                    try:
                        merged = rcol.parse_modl_mesh(data)
                    except Exception:
                        merged = None
                        
                    if merged and merged.positions:
                        header = {
                            'partIndex': part_index,
                            'lod': lod_index if hasattr(part, 'mesh_keys') and part.mesh_keys else lod_index_all,
                            'lodLevels': list(range(lod_count)),
                            'meshSource': 'package',
                            'submeshCount': len(merged.groups) if hasattr(merged, 'groups') and merged.groups else 1,
                            'variantCount': 1,
                            'groups': merged.groups if hasattr(merged, 'groups') else [],
                            'materials': merged.materials if hasattr(merged, 'materials') else [],
                            'vertexCount': merged.vertex_count,
                            'faceCount': merged.face_count,
                            'bounds': merged.bounds,
                            'shader': merged.shader_name if hasattr(merged, 'shader_name') else 'Unknown',
                            'isObject': True
                        }
                        self._write_zsm(cache_file, header, merged.positions, merged.normals, merged.uvs, merged.indices)
                        return cache_file
            
            return None

        if not self.parts:
            return None
        part_index = max(0, min(part_index, len(self.parts) - 1))
        info = self.parts[part_index]
        levels = info.available_lod_levels(self.pkg)
        if not levels:
            return None
        available = [m for m in info.meshes if m['level'] in levels]
        target = min(available, key=lambda m: abs(m['level'] - lod))
        
        keys_tuple = tuple(k.as_tuple() for k in target['keys'])
        cp = info.part
        part_bt = int(getattr(cp, 'body_type', 0) or 0)
        part_cm = int(getattr(cp, 'composition_method', 0) or 0)
        cache_key = ('cas', keys_tuple, part_bt, part_cm)
        cache_file = os.path.join(MESH_CACHE_DIR, _mesh_cache_name(self.pkg.path, cache_key))
        if _is_zsm_valid(cache_file):
            return cache_file

        entries = []
        source = None
        for key in target['keys']:
            data, src = read_resource(self.pkg, key)
            if not data:
                continue
            source = source or src
            for geom in rcol.geoms_from_resource(data):
                entries.append((key, geom))
        region_data = self._region_map_raw(info.part)
        chosen = select_geoms(entries, region_data)
        merged = rcol.merge_geoms([geom for _key, geom in chosen])
        if merged is None or not merged.positions:
            return None
        return _write_geom_group_zsm(cache_file, chosen, merged, meta_extra={
            'partIndex': part_index,
            'lod': target['level'],
            'lodLevels': levels,
            'meshSource': source,
            'submeshCount': len(chosen),
            'variantCount': len(entries),
            'part': {
                'name': getattr(cp, 'name', '') or '',
                'bodyType': part_bt,
                'bodyTypeName': getattr(cp, 'body_type_name', '') or '',
                'compositionMethod': part_cm,
                'sortLayer': int(getattr(cp, 'sort_layer', 0) or 0),
                'ages': list(getattr(cp, 'ages', None) or []),
                'gender': getattr(cp, 'gender', None),
                'species': getattr(cp, 'species_name', None) or 'Human',
                'tagList': [
                    f"{tag_dict.TAG_CATEGORIES.get(c, str(c))}: {tag_dict.TAGS.get(v, str(v)).replace(tag_dict.TAG_CATEGORIES.get(c, str(c)) + '_', '')}"
                    for c, v in (getattr(cp, 'tags', None) or ())
                ][:32],
            },
        })


_ACTIVE_PACKAGE_LOCK = threading.Lock()
_ACTIVE_PACKAGE_PATH = None
_ACTIVE_PACKAGE_MTIME = 0.0
_ACTIVE_PACKAGE_INFO = None


def get_active_package(path):
    norm_p = os.path.normcase(os.path.abspath(path)) if path else ''
    with _ACTIVE_PACKAGE_LOCK:
        if _ACTIVE_PACKAGE_PATH == norm_p:
            return _ACTIVE_PACKAGE_INFO
    return None


def set_active_package(path, mtime, info):
    global _ACTIVE_PACKAGE_PATH, _ACTIVE_PACKAGE_MTIME, _ACTIVE_PACKAGE_INFO
    norm_p = os.path.normcase(os.path.abspath(path)) if path else ''
    with _ACTIVE_PACKAGE_LOCK:
        _ACTIVE_PACKAGE_PATH = norm_p
        _ACTIVE_PACKAGE_MTIME = mtime
        _ACTIVE_PACKAGE_INFO = info


class InfoCache(object):
    """LRU-кэш разобранных PackageInfo (потокобезопасный + singleflight)."""
    def __init__(self, capacity=48):
        from collections import OrderedDict
        import threading
        self.capacity = capacity
        self._items = OrderedDict()
        self._lock = threading.Lock()
        self._inflight = {}

    def get(self, path, rel_path='', progress_callback=None):
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            return None

        norm_p = os.path.normcase(os.path.abspath(path))

        # Быстрый возврат активного открытого пакета (0ms delay)
        active = get_active_package(norm_p)
        if active is not None and getattr(getattr(active, 'pkg', None), 'mtime', 0) == mtime:
            return active

        event = None
        is_leader = False
        with self._lock:
            hit = self._items.get(norm_p)
            if hit is not None and hit[0] == mtime:
                self._items.move_to_end(norm_p)
                return hit[1]
            if norm_p in self._inflight:
                event = self._inflight[norm_p]
            else:
                import threading
                event = threading.Event()
                self._inflight[norm_p] = event
                is_leader = True

        if not is_leader and event is not None:
            # Wait for leader thread to build PackageInfo (avoids duplicating heavy parse on large merge packs)
            wait_deadline = time.time() + 180.0
            while time.time() < wait_deadline:
                event.wait(timeout=2.0)
                with self._lock:
                    hit = self._items.get(norm_p)
                    if hit is not None and hit[0] == mtime:
                        return hit[1]
                    if norm_p not in self._inflight:
                        break
            with self._lock:
                hit = self._items.get(norm_p)
                if hit is not None and hit[0] == mtime:
                    return hit[1]
                if norm_p in self._inflight:
                    # Leader still processing; avoid spawning a competing heavy parse
                    return None

        # Leader thread builds PackageInfo
        try:
            pkg = open_package(path)
            if pkg is None:
                info = None
            else:
                info = PackageInfo(pkg, rel_path, progress_callback=progress_callback)
            with self._lock:
                if info is not None:
                    self._items[norm_p] = (mtime, info)
                    self._items.move_to_end(norm_p)
                    while len(self._items) > self.capacity:
                        self._items.popitem(last=False)
            if info is not None:
                set_active_package(norm_p, mtime, info)
            return info
        finally:
            if is_leader:
                with self._lock:
                    ev = self._inflight.pop(norm_p, None)
                    if ev is not None:
                        ev.set()

    def clear(self):
        with self._lock:
            self._items.clear()
            self._inflight.clear()

INFO_CACHE = InfoCache()


def invalidate_package_cache(path, rel_path=''):
    """Полная очистка всех кэшей в памяти и на диске для измененного пакета."""
    global _ACTIVE_PACKAGE_PATH, _ACTIVE_PACKAGE_MTIME, _ACTIVE_PACKAGE_INFO
    norm_path = os.path.normcase(os.path.abspath(path)) if path else ''
    with _ACTIVE_PACKAGE_LOCK:
        if _ACTIVE_PACKAGE_PATH and (os.path.normcase(os.path.abspath(_ACTIVE_PACKAGE_PATH)) == norm_path):
            _ACTIVE_PACKAGE_PATH = None
            _ACTIVE_PACKAGE_MTIME = 0.0
            _ACTIVE_PACKAGE_INFO = None

    from .dbpf import CACHE
    
    # 1. DBPF Package Cache
    with CACHE._lock:
        keys_to_del = [k for k in list(CACHE._items.keys()) if os.path.normcase(os.path.abspath(k)) == norm_path]
        for k in keys_to_del:
            CACHE._items.pop(k, None)
            
    # 2. ModInfo PackageInfo Cache
    with INFO_CACHE._lock:
        keys_to_del = [k for k in list(INFO_CACHE._items.keys()) if os.path.normcase(os.path.abspath(k)) == norm_path]
        for k in keys_to_del:
            INFO_CACHE._items.pop(k, None)
            
    # 3. Summary Cache
    summary_keys_to_del = [k for k in list(SUMMARY_CACHE.keys()) if (path and k[0] == path) or (rel_path and k[3] == rel_path)]
    for k in summary_keys_to_del:
        SUMMARY_CACHE.pop(k, None)
        
    # 4. RAM Texture Caches
    with _RAM_LOCK:
        _RAM_TEXTURE_CACHE.clear()
        _RAM_BYTES_CACHE.clear()
        
    # 5. SQLite Cache DB
    if rel_path:
        cache_db.invalidate_cache(rel_path)

    # 6. MODL Swatches Cache
    try:
        from .rcol import _extract_modl_swatches_cache
        _extract_modl_swatches_cache.clear()
    except Exception:
        pass

    # 7. GEOM Material Cache
    with _GEOM_MAT_LOCK:
        geom_keys_to_del = [k for k in list(_GEOM_MAT_CACHE.keys()) if k[0] == norm_path]
        for k in geom_keys_to_del:
            _GEOM_MAT_CACHE.pop(k, None)


def clear_runtime_caches():
    """Clears in-memory package, summary, directory-index, and GEOM material caches."""
    global _ACTIVE_PACKAGE_PATH, _ACTIVE_PACKAGE_MTIME, _ACTIVE_PACKAGE_INFO
    with _ACTIVE_PACKAGE_LOCK:
        _ACTIVE_PACKAGE_PATH = None
        _ACTIVE_PACKAGE_MTIME = 0.0
        _ACTIVE_PACKAGE_INFO = None

    try:
        from .dbpf import CACHE
        with CACHE._lock:
            CACHE._items.clear()
    except Exception:
        pass

    INFO_CACHE.clear()
    SUMMARY_CACHE.clear()

    with _DIR_INDEX_LOCK:
        _DIR_RESOURCE_INDEX.clear()
        _SIBLING_PKG_CACHE.clear()

    with _RAM_LOCK:
        _RAM_TEXTURE_CACHE.clear()
        _RAM_BYTES_CACHE.clear()

    with _GEOM_MAT_LOCK:
        _GEOM_MAT_CACHE.clear()


class ScriptModInfo:
    """Представление скриптового мода (.ts4script / .ts4scriptOFF)."""
    def __init__(self, path, rel_path=''):
        self.path = path
        self.rel_path = rel_path
        self.name = os.path.basename(path)
        try:
            st = os.stat(path)
            self.size = st.st_size
            self.mtime = st.st_mtime
        except OSError:
            self.size = 0
            self.mtime = 0
        self.author = detect_author(rel_path, self.name)
        low_path = path.lower()
        low_rel = rel_path.lower()
        self.is_disabled = low_path.endswith(('.packageoff', '.ts4scriptoff')) or low_rel.endswith(('.packageoff', '.ts4scriptoff'))
        self.is_script = True
        self.parts = []
        self.is_object = False
        self.is_merged = False
        self.is_pose_pack = False
        self.pose_pack_data = {}
        self.merge_data = None
        self.has_mesh = False

    def to_json(self):
        return {
            'name': self.name,
            'relPath': self.rel_path,
            'size': self.size,
            'mtime': self.mtime,
            'author': self.author,
            'totalEntries': 0,
            'resourceCounts': {},
            'partCount': 0,
            'hasMesh': False,
            'isObject': False,
            'isMerged': False,
            'isPosePack': False,
            'posePackData': {},
            'mergeData': None,
            'parts': [],
            'objectMetadata': None,
            'isScript': True,
            'isDisabled': self.is_disabled,
        }


def load(path, rel_path='', progress_callback=None):
    """Полный разбор пакета -> PackageInfo, ScriptModInfo или None."""
    low_path = path.lower()
    low_rel = rel_path.lower()
    if low_path.endswith(('.ts4script', '.ts4scriptoff')) or low_rel.endswith(('.ts4script', '.ts4scriptoff')):
        try:
            return ScriptModInfo(path, rel_path)
        except OSError:
            return None
    return INFO_CACHE.get(path, rel_path, progress_callback=progress_callback)


def load_targeted(path, rel_path, target_instance):
    """
    Быстрая загрузка PackageInfo только для одного конкретного instance (для огромных официальных пакетов игры).
    Выполняется за ~15 мс вместо сканирования 26 000 частей.
    """
    if target_instance is None:
        return load(path, rel_path)

    pkg = dbpf.open_package(path)
    if not pkg:
        return None

    clean_inst = target_instance
    if isinstance(clean_inst, str):
        try:
            clean_inst = int(clean_inst.lower().replace('0x', ''), 16)
        except ValueError:
            return None

    entry = pkg.get_entry(dbpf.ResourceKey(enums.T_CASP, 0, clean_inst))
    if not entry:
        return None

    try:
        raw = pkg.read(entry)
        part = casp.parse(raw)
        if not part:
            return None
        pinfo = PartInfo(0, part, entry.key)

        info = PackageInfo.__new__(PackageInfo)
        info.pkg = pkg
        info.rel_path = rel_path
        info.author = ''
        info.parts = [pinfo]
        info.is_object = False
        info.build_mode_type = None
        info.is_merged = False
        info.merge_data = []
        info._mesh_cache = {}
        info.is_pose_pack = False
        info.pose_pack_data = {}
        info.pose_packs_by_instance = {}
        info.is_cas_pose = False
        info.cas_pose_trait = None
        info.cas_pose_traits = []
        info.cas_pose_clips = []
        info.cas_pose_count = 0
        return info
    except Exception:
        return None


PRESET_REGIONS = {
    0: 'Eyes Preset',
    1: 'Nose Preset',
    2: 'Mouth Preset',
    3: 'Cheeks Preset',
    4: 'Head Preset',
    5: 'Jaw Preset',
    6: 'Chin Preset',
    9: 'Ears Preset',
    28: 'Body Preset',
    29: 'Body Preset',
    30: 'Body Preset',
    31: 'Body Preset',
    32: 'Body Preset',
    33: 'Body Preset',
    34: 'Body Preset',
    35: 'Body Preset',
    36: 'Body Preset',
}


SUMMARY_CACHE = {}


def quick_summary(path, rel_path=''):
    """Быстрая сводка для списка папки: без декода текстур и мешей."""
    low_path = path.lower()
    low_rel = rel_path.lower()
    is_script = low_path.endswith(('.ts4script', '.ts4scriptoff')) or low_rel.endswith(('.ts4script', '.ts4scriptoff'))
    is_disabled = low_path.endswith(('.packageoff', '.ts4scriptoff')) or low_rel.endswith(('.packageoff', '.ts4scriptoff'))

    try:
        st = os.stat(path)
        size = st.st_size
        mtime = st.st_mtime
    except OSError:
        size = 0
        mtime = 0

    cache_key = (path, mtime, size, rel_path)
    if cache_key in SUMMARY_CACHE:
        return SUMMARY_CACHE[cache_key]

    cached_db = cache_db.get_cached_summary(rel_path, mtime, size)
    if cached_db is not None and 'isCasPose' in cached_db:
        SUMMARY_CACHE[cache_key] = cached_db
        return cached_db

    if is_script:
        res = {
            'name': os.path.basename(path),
            'relPath': rel_path,
            'size': size,
            'mtime': mtime,
            'author': detect_author(rel_path, os.path.basename(path)),
            'entryCount': 0,
            'casCount': 0,
            'swatchCount': 0,
            'geomCount': 0,
            'textureCount': 0,
            'thumbnailCount': 0,
            'hasThumbnail': False,
            'isCas': False,
            'hasMesh': False,
            'isObject': False,
            'isOverlay': False,
            'isMerged': False,
            'isPosePack': False,
            'poseIcon': None,
            'poseCount': 0,
            'isPreset': False,
            'isBodyPreset': False,
            'presetType': None,
            'isScript': True,
            'isStbl': False,
            'isXml': False,
            'isOther': False,
            'isDisabled': is_disabled,
        }
        SUMMARY_CACHE[cache_key] = res
        return res

    pkg = open_package(path)
    if pkg is None:
        res = {
            'name': os.path.basename(path),
            'relPath': rel_path,
            'size': size,
            'mtime': mtime,
            'author': detect_author(rel_path, os.path.basename(path)),
            'entryCount': 0,
            'casCount': 0,
            'swatchCount': 0,
            'geomCount': 0,
            'textureCount': 0,
            'thumbnailCount': 0,
            'hasThumbnail': False,
            'isCas': False,
            'hasMesh': False,
            'isObject': False,
            'isOverlay': False,
            'isMerged': False,
            'isPosePack': False,
            'poseIcon': None,
            'poseCount': 0,
            'isPreset': False,
            'isBodyPreset': False,
            'presetType': None,
            'isScript': False,
            'isStbl': False,
            'isXml': False,
            'isOther': True,
            'isDisabled': is_disabled,
        }
        SUMMARY_CACHE[cache_key] = res
        return res

    with pkg.open_stream():
        return _quick_summary_from_pkg(pkg, path, rel_path, size, mtime, is_disabled, cache_key)


def _quick_summary_from_pkg(pkg, path, rel_path, size, mtime, is_disabled, cache_key):
    counts = pkg.type_counts()
    casp_count = counts.get(enums.T_CASP, 0)
    geom_count = counts.get(enums.T_GEOM, 0)
    tex_count = sum(counts.get(t, 0) for t in enums.TEXTURE_TYPES)
    thumb_count = sum(counts.get(t, 0) for t in enums.THUMBNAIL_TYPES)

    is_pose_pack = False
    pose_icon = None
    pose_count = 0
    is_ww_animation = False
    ww_anim_count = 0
    ww_author = None
    ww_snippet_types = (0x7DF2169C, 0x0333406C, 0x738793C9, 0x6017E896, 0x545AC67A, 0x03B33DDF, 0xE882D22F)
    has_any_ww_snippet = any(t in counts for t in ww_snippet_types)
    if has_any_ww_snippet:
        from .ww_animations import is_ww_animation_snippet, parse_ww_animation_xml
        # 1. Проверяем все сниппеты на наличие анимаций WickedWhims
        for st in ww_snippet_types:
            if st in counts:
                for entry in pkg.by_type(st):
                    try:
                        data = pkg.read(entry)
                        if is_ww_animation_snippet(data):
                            parsed_ww = parse_ww_animation_xml(data)
                            if parsed_ww and parsed_ww.get('animationsCount', 0) > 0:
                                is_ww_animation = True
                                ww_anim_count += parsed_ww.get('animationsCount', 0)
                                if not ww_author and parsed_ww.get('primaryAuthor'):
                                    ww_author = parsed_ww['primaryAuthor']
                    except Exception:
                        pass

        # 2. Если в пакете НЕ найдены WW-анимации, проверяем его на обычный Pose Pack (S4S)
        if not is_ww_animation and (0x7DF2169C in counts):
            for entry in pkg.by_type(0x7DF2169C):
                try:
                    data = pkg.read(entry)
                    text = data.decode('utf-8', errors='ignore')
                    if '<T n="s4s_mod_type">POSE_PACK</T>' in text:
                        is_pose_pack = True
                        import re
                        m = re.search(r'<T n="icon"[^>]*>([^<]*)</T>', text)
                        if m:
                            candidate_icon = m.group(1).strip()
                            if candidate_icon and not candidate_icon.endswith(':0000000000000000') and not candidate_icon.endswith(':95840c0388906fdd'):
                                pose_icon = candidate_icon
                        m_list = re.search(r'<L n="pose_list">(.*?)</L>', text, re.DOTALL)
                        if m_list:
                            list_content = m_list.group(1)
                            pose_count = list_content.count('<T n="pose_name">') or list_content.count('<U>') or list_content.count('<T>')
                            if not pose_icon:
                                m_first_icon = re.search(r'<T n="icon"[^>]*>([^<]*)</T>', list_content)
                                if m_first_icon:
                                    p_ic = m_first_icon.group(1).strip()
                                    if p_ic and not p_ic.endswith(':0000000000000000') and not p_ic.endswith(':95840c0388906fdd'):
                                        pose_icon = p_ic
                        elif '<T n="pose_name">' in text:
                            pose_count = 1
                        if not pose_icon and m:
                            pose_icon = m.group(1).strip()
                        break
                except Exception:
                    pass

    if is_ww_animation:
        is_pose_pack = False
        pose_icon = None
        pose_count = 0

    is_cas_pose = False
    cas_pose_trait = None
    cas_pose_traits = []
    cas_pose_clips = []
    cas_pose_count = 0
    has_clips = (0x6B20C4F3 in counts) or (0xBC4A5044 in counts)
    if has_clips and not is_pose_pack and not is_ww_animation and casp_count == 0 and not (counts.get(0x01661233, 0) > 0 or counts.get(0x01D10F34, 0) > 0 or counts.get(0x319E4F1D, 0) > 0 or counts.get(0xD5F0F921, 0) > 0 or counts.get(0xB4F762C9, 0) > 0) and counts.get(enums.T_CAS_PRESET, 0) == 0:
        clip_entries = pkg.by_type(0xBC4A5044, 0x6B20C4F3)
        for entry in clip_entries:
            if entry.key.type == 0xBC4A5044:
                try:
                    name = extract_clip_name_from_data(pkg.read(entry))
                    if name and name not in cas_pose_clips:
                        cas_pose_clips.append(name)
                        tr = parse_trait_from_clip_name(name)
                        if tr and tr not in cas_pose_traits:
                            cas_pose_traits.append(tr)
                except Exception:
                    pass
        if not cas_pose_clips:
            for entry in clip_entries:
                if entry.key.type == 0x6B20C4F3:
                    try:
                        name = extract_clip_name_from_data(pkg.read(entry))
                        if name and name not in cas_pose_clips:
                            cas_pose_clips.append(name)
                            tr = parse_trait_from_clip_name(name)
                            if tr and tr not in cas_pose_traits:
                                cas_pose_traits.append(tr)
                        if len(cas_pose_clips) >= 10:
                            break
                    except Exception:
                        pass
        if cas_pose_traits or any('cas' in c.lower() for c in cas_pose_clips) or len(clip_entries) > 0:
            is_cas_pose = True
            cas_pose_trait = cas_pose_traits[0] if cas_pose_traits else (cas_pose_clips[0] if cas_pose_clips else None)
            cas_pose_count = len(cas_pose_clips)

    preset_count = counts.get(enums.T_CAS_PRESET, 0)
    is_preset = preset_count > 0
    is_body_preset = False
    preset_type = None
    if is_preset:
        for entry in pkg.by_type(enums.T_CAS_PRESET):
            try:
                raw = pkg.read(entry)
                if len(raw) >= 20:
                    ver, age_gender, gender, species, region = struct.unpack('<IIIII', raw[:20])
                    if region in (28, 29, 30, 31, 32, 33, 34, 35, 36) or region == 28:
                        is_body_preset = True
                        preset_type = 'Body Preset'
                        break
                    elif region in PRESET_REGIONS:
                        preset_type = PRESET_REGIONS[region]
            except Exception:
                pass
        if not preset_type or preset_type == 'Preset':
            fname_low = os.path.basename(path).lower()
            if 'ear' in fname_low and 'earring' not in fname_low: preset_type = 'Ears Preset'
            elif 'nose' in fname_low: preset_type = 'Nose Preset'
            elif 'eye' in fname_low and 'brow' not in fname_low: preset_type = 'Eyes Preset'
            elif 'mouth' in fname_low or 'lip' in fname_low: preset_type = 'Mouth Preset'
            elif 'cheek' in fname_low: preset_type = 'Cheeks Preset'
            elif 'head' in fname_low: preset_type = 'Head Preset'
            elif 'jaw' in fname_low: preset_type = 'Jaw Preset'
            elif 'chin' in fname_low: preset_type = 'Chin Preset'
            elif 'brow' in fname_low: preset_type = 'Eyebrows Preset'
            elif 'body' in fname_low: preset_type = 'Body Preset'
            else: preset_type = 'Body Preset' if is_body_preset else 'Preset'

    is_cas = casp_count > 0
    is_object = counts.get(0x01661233, 0) > 0 or counts.get(0x01D10F34, 0) > 0 or counts.get(0x319E4F1D, 0) > 0 or counts.get(0xD5F0F921, 0) > 0 or counts.get(0xB4F762C9, 0) > 0
    is_merged = counts.get(0x7FB6AD8A, 0) > 0
    sub_package_count = 0
    if is_merged:
        try:
            m_entries = pkg.by_type(0x7FB6AD8A)
            if m_entries:
                m_data = pkg.read(m_entries[0])
                if len(m_data) >= 16:
                    import struct
                    sub_package_count = struct.unpack_from('<I', m_data, 12)[0]
                if is_ww_animation:
                    sub_package_count = (sub_package_count + 1) if sub_package_count > 0 else 1
        except Exception:
            pass
    elif is_ww_animation:
        if is_object or is_cas:
            is_merged = True
            obj_count = counts.get(0x319E4F1D, 0) or casp_count or 1
            sub_package_count = obj_count + 1
        else:
            is_object = False
    
    stbl_count = counts.get(0x220557DA, 0) + counts.get(0x5B0281AC, 0) + counts.get(0x5B02819E, 0)
    tuning_types = (0x545AC67A, 0xE882D22F, 0x738793C9, 0x6017E896, 0x03B33DDF, 0x02DC343F, 0x598F28E7, 0xDEBAFB73, 0x0C77D39A, 0x0C772E27, 0xCB5FDDC7, 0xB61DE6B4, 0x9902FA76, 0xB0118C15, 0x16CA6BC4, 0xEB97F823, 0xD3044521)
    has_tuning = any(t in counts for t in tuning_types)

    has_hotspot = counts.get(0x8B18CA4F, 0) > 0 or counts.get(0x8B18FF6E, 0) > 0 or counts.get(enums.T_HOTSPOT, 0) > 0
    has_sim_mod = counts.get(0xC5F6763E, 0) > 0 or counts.get(enums.T_SIM_MODIFIER, 0) > 0
    has_deformer = counts.get(0xDB43E069, 0) > 0 or counts.get(0x0355E0A6, 0) > 0 or counts.get(0x067CAA11, 0) > 0
    is_slider = False
    if not (is_cas or is_object or is_pose_pack or is_merged or is_preset or is_ww_animation):
        if has_hotspot or (has_sim_mod and has_deformer) or (has_sim_mod and not stbl_count and not has_tuning):
            is_slider = True

    is_stbl = False
    is_xml = False
    is_other = False

    if not (is_cas or is_object or is_pose_pack or is_cas_pose or is_merged or is_preset or is_slider or is_ww_animation):
        if stbl_count > 0 and (not has_tuning or stbl_count == len(pkg.entries)):
            is_stbl = True
        elif has_tuning:
            is_xml = True
        else:
            is_other = True
    primary_body_type = None
    if casp_count > 0:
        for entry in pkg.by_type(enums.T_CASP):
            try:
                part = casp.parse(pkg.read(entry))
                if part and part.body_type_name:
                    primary_body_type = part.body_type_name
                    break
            except Exception:
                pass

    author_val = detect_author(rel_path, os.path.basename(path))
    if ww_author and (not author_val or author_val == 'Unknown'):
        author_val = ww_author

    res = {
        'name': os.path.basename(path),
        'relPath': rel_path,
        'size': pkg.size,
        'mtime': pkg.mtime,
        'author': author_val,
        'entryCount': len(pkg.entries),
        'casCount': casp_count,
        'swatchCount': counts.get(0x319E4F1D, 0) or counts.get(0xD5F0F921, 0) or counts.get(0xB4F762C9, 0),
        'geomCount': geom_count,
        'textureCount': tex_count,
        'thumbnailCount': thumb_count,
        'hasEmbeddedThumbnail': thumb_count > 0,
        'hasThumbnail': thumb_count > 0 or tex_count > 0 or ((is_cas or is_object) and localthumbcache.get_localthumbcache_manager().has_any_thumbnail([e.instance for e in pkg.entries if e.type in (enums.T_CASP, enums.T_COBJ, enums.T_OBJD)][:25])),
        'isCas': is_cas,
        'primaryBodyType': primary_body_type,
        'hasMesh': geom_count > 0 or counts.get(0x01661233, 0) > 0 or counts.get(0x01D10F34, 0) > 0 or counts.get(0xD5F0F921, 0) > 0 or counts.get(0xB4F762C9, 0) > 0,
        'isObject': is_object,
        'isBuildMode': counts.get(0xD5F0F921, 0) > 0 or counts.get(0xB4F762C9, 0) > 0,
        'buildModeType': 'wall' if counts.get(0xD5F0F921, 0) > 0 else ('floor' if counts.get(0xB4F762C9, 0) > 0 else None),
        'isOverlay': is_cas and geom_count == 0,
        'isMerged': is_merged,
        'subPackageCount': sub_package_count,
        'isPosePack': is_pose_pack,
        'poseIcon': pose_icon,
        'poseCount': pose_count,
        'isWWAnimation': is_ww_animation,
        'wwAnimCount': ww_anim_count,
        'wwAuthor': ww_author,
        'modType': 'ww_anim' if is_ww_animation else ('posepack' if is_pose_pack else ('cas_pose' if is_cas_pose else ('cas' if is_cas else ('object' if is_object else None)))),
        'isCasPose': is_cas_pose,
        'casPoseTrait': cas_pose_trait,
        'casPoseTraits': cas_pose_traits,
        'casPoseClips': cas_pose_clips,
        'casPoseCount': cas_pose_count,
        'isPreset': is_preset,
        'isBodyPreset': is_body_preset,
        'presetType': preset_type,
        'isSlider': is_slider,
        'isScript': False,
        'isStbl': is_stbl,
        'isXml': is_xml,
        'isOther': is_other,
        'isDisabled': is_disabled,
    }
    SUMMARY_CACHE[cache_key] = res
    cache_db.set_cached_summary(rel_path, path, mtime, size, res)
    return res


def check_package_missing_texture(full_path: str) -> bool:
    """
    Быстрая проверка одиночного CAS .package на отсутствующую Diffuse-текстуру
    (учитывая исключение для светящихся модов с валидной EmissionMap).
    """
    if not full_path or not os.path.isfile(full_path):
        return False
    pkg = open_package(full_path)
    if pkg is None:
        return False
    counts = pkg.type_counts()
    if counts.get(enums.T_CASP, 0) <= 0:
        return False
    if counts.get(0x7FB6AD8A, 0) > 0:
        return False

    casp_entries = list(pkg.by_type(enums.T_CASP))
    if not casp_entries:
        return False

    sample = list(casp_entries[:6])
    n = len(casp_entries)
    if n > 6:
        for extra_idx in (n // 2, n - 1):
            ent = casp_entries[extra_idx]
            if ent not in sample:
                sample.append(ent)

    try:
        with pkg.open_stream():
            for ent in sample:
                try:
                    part = casp.parse(pkg.read(ent))
                except Exception:
                    continue
                if not part:
                    continue
                texs = part.texture_keys()
                em_k = texs.get('EmissionMap')
                if em_k and getattr(em_k, 'instance', 0) != 0 and locate_resource(pkg, em_k)[0] is not None:
                    continue
                diff_k = texs.get('DiffuseMap')
                if diff_k and getattr(diff_k, 'instance', 0) != 0:
                    if locate_resource(pkg, diff_k)[0] is None:
                        return True
                elif part.has_mesh:
                    return True
    except Exception:
        return False
    return False



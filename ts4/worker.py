import os
import sys
import uuid
import json

from ts4.paths import USER_DATA_DIR
_ERR_LOG = os.path.join(USER_DATA_DIR, 'sims4_worker_errors.log')
_MAX_WORKER_LOG_SIZE = 256 * 1024  # 256 KB максимальный размер файла


def _log_worker_error(msg: str):
    """Пишет критические ошибки воркера с контролем размера (не более 256 КБ)."""
    try:
        if os.path.exists(_ERR_LOG) and os.path.getsize(_ERR_LOG) > _MAX_WORKER_LOG_SIZE:
            with open(_ERR_LOG, 'w', encoding='utf-8') as f:
                f.write('[WORKER LOG RESET DUE TO SIZE LIMIT]\n')
        import datetime
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(_ERR_LOG, 'a', encoding='utf-8') as f:
            f.write(f'[{timestamp}] {msg}\n')
    except Exception:
        pass

def decode_and_save_image_worker(data, role, cache_file):
    from ts4 import modinfo
    try:
        img = modinfo._decode_for_role(data, role)
        if img is None:
            return False, None
        img = img.convert('RGBA')
        if modinfo._is_blank(img, role):
            return False, None
        if role in ('DiffuseMap', 'ShadowMap'):
            img = modinfo._clear_transparent_color(img)
        elif role == 'EmissionMap':
            img = modinfo._normalize_emission_alpha(img)
            
        width, height = img.width, img.height
        tmp = cache_file + '.' + uuid.uuid4().hex
        img.save(tmp, format='PNG', compress_level=1, optimize=False)
        os.replace(tmp, cache_file)
        return True, {'width': width, 'height': height}
    except Exception as e:
        return False, str(e)

def decode_and_save_diffuse_thumb_worker(data, role, cache_file):
    from ts4 import modinfo
    try:
        img = modinfo._decode_for_role(data, role)
        if img is None:
            return False, None
        
        from PIL import Image
        img = img.convert('RGB')
        img = img.resize((104, 148), Image.Resampling.BICUBIC)
        
        tmp = cache_file + '.' + uuid.uuid4().hex
        img.save(tmp, format='JPEG', quality=85)
        os.replace(tmp, cache_file)
        return True, {'width': 104, 'height': 148}
    except Exception as e:
        return False, str(e)

def parse_and_save_mesh_worker(data, part_index, lod_index, all_meshes_len, cache_file):
    from ts4 import rcol
    try:
        merged = rcol.parse_modl_mesh(data)
        if merged is None or not merged.positions:
            print(f"DEBUG: parse_modl_mesh returned {merged} for data len {len(data)}")
            return False, None
            
        header = {
            'partIndex': part_index,
            'lod': lod_index,
            'lodLevels': list(range(all_meshes_len)),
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
        
        import struct
        import array
        
        json_bytes = json.dumps(header, separators=(',', ':')).encode('utf-8')
        padding = (4 - (len(json_bytes) % 4)) % 4
        json_bytes += b' ' * padding
        json_len = len(json_bytes)
        
        positions = merged.positions
        v_count = len(positions) // 3
        normals = merged.normals
        if len(normals) < v_count * 3:
            normals = list(normals) + [0.0, 1.0, 0.0] * (v_count - len(normals) // 3)
        elif len(normals) > v_count * 3:
            normals = normals[:v_count * 3]
        uvs = merged.uvs
        if len(uvs) < v_count * 2:
            uvs = list(uvs) + [0.0, 0.0] * (v_count - len(uvs) // 2)
        elif len(uvs) > v_count * 2:
            uvs = uvs[:v_count * 2]

        os.makedirs(os.path.dirname(cache_file), exist_ok=True)
        tmp = cache_file + '.' + uuid.uuid4().hex
        with open(tmp, 'wb') as f:
            f.write(b'ZSM1')
            f.write(struct.pack('<I', json_len))
            f.write(json_bytes)
            f.write(array.array('f', positions).tobytes())
            f.write(array.array('f', normals).tobytes())
            f.write(array.array('f', uvs).tobytes())
            f.write(array.array('I', merged.indices).tobytes())
            
        os.replace(tmp, cache_file)
        return True, cache_file
    except Exception as e:
        return False, str(e)

def detect_image_mime(header_bytes: bytes, path: str = '') -> str:
    """Detects image MIME type by magic bytes, falling back to extension."""
    if header_bytes:
        if len(header_bytes) >= 12 and header_bytes[:4] == b'RIFF' and header_bytes[8:12] == b'WEBP':
            return 'image/webp'
        if header_bytes[:4] == b'\x89PNG':
            return 'image/png'
        if header_bytes[:2] == b'\xff\xd8':
            return 'image/jpeg'
    low = (path or '').lower()
    if low.endswith('.webp'):
        return 'image/webp'
    if low.endswith('.png'):
        return 'image/png'
    return 'image/jpeg'


def detect_image_file_mime(path: str) -> str:
    """Reads initial magic bytes of an image file and returns its MIME type."""
    hdr = b''
    try:
        with open(path, 'rb') as f:
            hdr = f.read(12)
    except OSError:
        pass
    return detect_image_mime(hdr, path)


def find_existing_thumb_cache(base_no_ext: str):
    """Variant A lookup: prefer .webp, then fall back to legacy .jpg / .png cache."""
    for ext in ('.webp', '.jpg', '.png'):
        candidate = base_no_ext + ext
        if os.path.isfile(candidate):
            return candidate
    return None


def decode_and_save_thumb_worker(data, cache_file, full_size=False):
    from ts4 import modinfo
    import io
    from PIL import Image
    try:
        blob = modinfo.thumbnail_bytes_from_data(data)
        if blob is not None:
            buf, _mime = blob
            try:
                img = Image.open(io.BytesIO(buf))
            except Exception as e:
                _log_worker_error(f'Image.open error: {e}')
                return False, 'image/jpeg', None

            has_alpha = (img.mode == 'RGBA' or 'transparency' in img.info)
            if not full_size:
                w, h = img.size
                if w == h:
                    target_sz = min(148, max(w, 128))
                    img = img.resize((target_sz, target_sz), Image.Resampling.LANCZOS)
                else:
                    img = img.resize((104, 148), Image.Resampling.LANCZOS)
            os.makedirs(os.path.dirname(cache_file), exist_ok=True)
            tmp = cache_file + '.' + uuid.uuid4().hex
            if cache_file.lower().endswith('.webp'):
                if has_alpha:
                    if img.mode != 'RGBA':
                        img = img.convert('RGBA')
                else:
                    if img.mode != 'RGB':
                        img = img.convert('RGB')
                img.save(tmp, format='WEBP', quality=85, method=2)
                out_mime = 'image/webp'
            elif has_alpha:
                img.save(tmp, format='PNG')
                out_mime = 'image/png'
            else:
                img = img.convert('RGB')
                img.save(tmp, format='JPEG', quality=85)
                out_mime = 'image/jpeg'
            try:
                os.replace(tmp, cache_file)
            except Exception:
                try:
                    if os.path.exists(cache_file):
                        os.remove(cache_file)
                    os.replace(tmp, cache_file)
                except Exception as e2:
                    if os.path.exists(cache_file):
                        try:
                            os.remove(tmp)
                        except Exception:
                            pass
                        return True, out_mime, None
                    return False, str(e2), None
            return True, out_mime, None
        # blob is None - штатная ситуация отсутствия превью, спамить в лог не требуется
        return False, None, None
    except Exception as e:
        _log_worker_error(f'Outer error: {e}')
        return False, str(e), None

"""
ZS SIMS 4 VIEWER - Media (Screenshots & Recorded Videos) Backend Module
Handles localized Sims 4 folder discovery, media scanning, MD5 duplicate detection,
thumbnail caching, EXIF/PNG metadata read/write, image compression/conversion, and ZIP export.
"""

import hashlib
import json
import os
import shutil
import stat
import struct
import subprocess
import sys
import threading
import time
import uuid
import zipfile
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from ts4.paths import BASE_DIR, CACHE_ROOT, CACHE_THUMB_DIR, USER_DATA_DIR

CUSTOM_MEDIA_FOLDERS_FILE = os.path.join(USER_DATA_DIR, 'media_custom_folders.json')
_custom_folders_lock = threading.Lock()

IMAGE_EXTS = {'.png', '.jpg', '.jpeg', '.webp', '.bmp', '.gif'}
VIDEO_EXTS = {'.avi', '.mp4', '.webm', '.mov', '.mkv', '.wmv', '.m4v'}
BROWSER_NATIVE_VIDEO_EXTS = {'.mp4', '.webm', '.m4v'}

_FFMPEG_CHECKED = False
_FFMPEG_PATH: Optional[str] = None


def find_ffmpeg() -> Optional[str]:
    """Finds ffmpeg executable in PATH, app root, or common Windows paths (cached)."""
    global _FFMPEG_CHECKED, _FFMPEG_PATH
    if _FFMPEG_CHECKED:
        return _FFMPEG_PATH
    candidates = []
    w = shutil.which('ffmpeg')
    if w:
        candidates.append(w)
    exe_name = 'ffmpeg.exe' if sys.platform == 'win32' else 'ffmpeg'
    candidates.append(os.path.join(BASE_DIR, exe_name))
    if sys.platform == 'win32':
        candidates.extend([
            r'C:\Windows\ffmpeg.exe',
            r'C:\ffmpeg\bin\ffmpeg.exe',
        ])
    for cand in candidates:
        if cand and os.path.isfile(cand):
            _FFMPEG_PATH = os.path.normpath(cand)
            break
    _FFMPEG_CHECKED = True
    return _FFMPEG_PATH

# Known localized folder names in The Sims 4 across all supported languages
SCREENSHOT_FOLDER_NAMES = [
    'Screenshots',
    'Снимки экрана',
    "Captures d'écran",
    'Capturas de pantalla',
    'Captura de pantalla',
    'Capturas de tela',
    'Captura de tela',
    'Bildschirmfotos',
    'Catture',
    'Zrzuty ekranu',
    'Snímky obrazovky',
    'Schermafbeeldingen',
    'Skärmdumpar',
    'Skjermbilder',
    'Skærmbilleder',
    'Kuvakaappaukset',
    'スクリーンショット',
    '스크린샷',
    '截圖',
    '截图',
]

VIDEO_FOLDER_NAMES = [
    'Recorded Videos',
    'Записанные видеоролики',
    'Vidéos enregistrées',
    'Aufgenommene Videos',
    'Vídeos grabados',
    'Videos grabados',
    'Vídeos gravados',
    'Video registrati',
    'Nagrane filmy',
    'Nahraná videa',
    "Opgenomen video's",
    'Inspelade videor',
    'Innspilte videoer',
    'Optagede videoer',
    'Tallennetut videot',
    '録画ビデオ',
    '녹화된 동영상',
    '錄製的影片',
    '录制的视频',
]

_EXCLUDED_SCAN_DIRS = {
    'mods', 'tray', 'saves', 'configoverride', 'custom music',
    'onlinethumbnailcache', 'cache', 'cachestr', 'lotcacheddata',
}

_META_CACHE_FILE = os.path.join(CACHE_ROOT, 'media_meta_cache.json')
_META_CACHE_LOCK = threading.Lock()
_META_CACHE: Optional[Dict[str, Any]] = None


def _load_meta_cache() -> Dict[str, Any]:
    global _META_CACHE
    with _META_CACHE_LOCK:
        if _META_CACHE is not None:
            return _META_CACHE
        try:
            if os.path.isfile(_META_CACHE_FILE):
                with open(_META_CACHE_FILE, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        _META_CACHE = data
                        return _META_CACHE
        except Exception:
            pass
        _META_CACHE = {}
        return _META_CACHE


def _save_meta_cache():
    with _META_CACHE_LOCK:
        if _META_CACHE is None:
            return
        try:
            tmp = _META_CACHE_FILE + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(_META_CACHE, f, ensure_ascii=False)
            os.replace(tmp, _META_CACHE_FILE)
        except Exception:
            pass


def _format_size(num_bytes: int) -> str:
    if not num_bytes or num_bytes < 0:
        return '0 B'
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    if num_bytes < 1024 * 1024 * 1024:
        return f"{num_bytes / (1024 * 1024):.2f} MB"
    return f"{num_bytes / (1024 * 1024 * 1024):.2f} GB"


def _folder_contains_ext(folder_path: str, exts: set) -> bool:
    try:
        with os.scandir(folder_path) as it:
            for entry in it:
                if entry.is_file():
                    _, ext = os.path.splitext(entry.name)
                    if ext.lower() in exts:
                        return True
    except Exception:
        pass
    return False


def _detect_sims4_root(mods_dir=None, tray_dir=None, saves_dir=None) -> str:
    for d in (mods_dir, tray_dir, saves_dir):
        if d and os.path.isdir(d):
            parent = os.path.dirname(os.path.normpath(d))
            if os.path.isdir(parent):
                return parent
    docs = os.path.join(os.path.expanduser('~'), 'Documents')
    for sub in (
        os.path.join('Electronic Arts', 'The Sims 4'),
        'Electronic Arts\\The Sims 4',
        'The Sims 4',
    ):
        cand = os.path.join(docs, sub)
        if os.path.isdir(cand):
            return cand
    return ''


def resolve_media_dirs(
    mods_dir: Optional[str] = None,
    tray_dir: Optional[str] = None,
    saves_dir: Optional[str] = None,
    custom_screenshots_dir: Optional[str] = None,
    custom_videos_dir: Optional[str] = None,
) -> Dict[str, str]:
    """
    Resolves localized Screenshots and Recorded Videos directories next to Mods/Tray/Saves.
    """
    root_dir = _detect_sims4_root(mods_dir, tray_dir, saves_dir)
    screenshots_dir = ''
    videos_dir = ''

    if custom_screenshots_dir and os.path.isdir(custom_screenshots_dir):
        screenshots_dir = os.path.normpath(custom_screenshots_dir)
    if custom_videos_dir and os.path.isdir(custom_videos_dir):
        videos_dir = os.path.normpath(custom_videos_dir)

    if root_dir and os.path.isdir(root_dir) and (not screenshots_dir or not videos_dir):
        try:
            subdirs = {
                entry.name.lower(): entry.path
                for entry in os.scandir(root_dir)
                if entry.is_dir()
            }
        except Exception:
            subdirs = {}

        if not screenshots_dir:
            for name in SCREENSHOT_FOLDER_NAMES:
                hit = subdirs.get(name.lower())
                if hit and os.path.isdir(hit):
                    screenshots_dir = hit
                    break

        if not videos_dir:
            for name in VIDEO_FOLDER_NAMES:
                hit = subdirs.get(name.lower())
                if hit and os.path.isdir(hit):
                    videos_dir = hit
                    break

        # Fallback: inspect unknown localized folders for image/video files
        if not screenshots_dir or not videos_dir:
            for low_name, path in subdirs.items():
                if low_name in _EXCLUDED_SCAN_DIRS or low_name.startswith('.'):
                    continue
                if not screenshots_dir and path != videos_dir and _folder_contains_ext(path, IMAGE_EXTS):
                    screenshots_dir = path
                    continue
                if not videos_dir and path != screenshots_dir and _folder_contains_ext(path, VIDEO_EXTS):
                    videos_dir = path

    return {
        'root': root_dir,
        'screenshotsDir': screenshots_dir,
        'videosDir': videos_dir,
        'customDirs': load_custom_media_folders(),
    }


def load_custom_media_folders() -> List[Dict[str, str]]:
    """Loads user-defined custom media folders from USER_DATA_DIR."""
    with _custom_folders_lock:
        try:
            if os.path.isfile(CUSTOM_MEDIA_FOLDERS_FILE):
                with open(CUSTOM_MEDIA_FOLDERS_FILE, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                if isinstance(data, list):
                    valid = []
                    for item in data:
                        if isinstance(item, dict) and item.get('id') and item.get('path'):
                            valid.append({
                                'id': str(item['id']),
                                'name': str(item.get('name') or os.path.basename(item['path']) or item['path']),
                                'path': os.path.normpath(str(item['path'])),
                            })
                    return valid
        except Exception:
            pass
    return []


def save_custom_media_folders(folders: List[Dict[str, str]]) -> bool:
    """Persists user-defined custom media folders."""
    with _custom_folders_lock:
        try:
            os.makedirs(os.path.dirname(CUSTOM_MEDIA_FOLDERS_FILE), exist_ok=True)
            tmp = CUSTOM_MEDIA_FOLDERS_FILE + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(folders, f, ensure_ascii=False, indent=2)
            os.replace(tmp, CUSTOM_MEDIA_FOLDERS_FILE)
            return True
        except Exception:
            return False


def add_custom_media_folder(folder_path: str) -> Tuple[bool, str, List[Dict[str, str]], Optional[Dict[str, str]]]:
    """Adds a custom folder path if valid and not already present."""
    norm = os.path.normpath((folder_path or '').strip())
    if not norm or not os.path.isdir(norm):
        return False, 'Папка не найдена', load_custom_media_folders(), None
    folders = load_custom_media_folders()
    norm_low = os.path.normcase(norm)
    for f in folders:
        if os.path.normcase(f['path']) == norm_low:
            return True, '', folders, f
    new_entry = {
        'id': f"custom_{uuid.uuid4().hex[:8]}",
        'name': os.path.basename(norm) or norm,
        'path': norm,
    }
    folders.append(new_entry)
    save_custom_media_folders(folders)
    return True, '', folders, new_entry


def scan_single_media_folder_with_progress(folder_entry: Dict[str, str], progress_cb=None) -> int:
    """Pre-scans a single custom media folder, warming EXIF/MD5 cache with progress callbacks."""
    bucket = str(folder_entry.get('id') or '')
    root_path = folder_entry.get('path') or ''
    if not bucket or not root_path or not os.path.isdir(root_path):
        if progress_cb:
            progress_cb(0, 0, '')
        return 0

    allowed_exts = IMAGE_EXTS | VIDEO_EXTS
    targets: List[Tuple[str, str]] = []
    for dirpath, _, filenames in os.walk(root_path):
        for fname in filenames:
            ext_low = os.path.splitext(fname)[1].lower()
            if ext_low in allowed_exts:
                full_path = os.path.join(dirpath, fname)
                sub_rel = os.path.relpath(full_path, root_path).replace('\\', '/')
                targets.append((full_path, sub_rel))

    total = len(targets)
    if progress_cb:
        progress_cb(0, total, '')

    meta_cache = _load_meta_cache()
    cache_dirty = False

    for idx, (full_path, sub_rel) in enumerate(targets, 1):
        fname = os.path.basename(full_path)
        try:
            st = os.stat(full_path)
            mtime = int(st.st_mtime)
            size = int(st.st_size)
            rel_path = f"__media__/{bucket}/{sub_rel}"
            is_video = os.path.splitext(fname)[1].lower() in VIDEO_EXTS
            cached = meta_cache.get(rel_path)
            if not cached or cached.get('mtime') != mtime or cached.get('size') != size:
                info = read_media_meta(full_path) if not is_video else {'description': '', 'tags': [], 'width': 0, 'height': 0}
                try:
                    md5_hex = _compute_file_md5(full_path)
                except Exception:
                    md5_hex = ''
                meta_cache[rel_path] = {
                    'mtime': mtime,
                    'size': size,
                    'width': info.get('width', 0),
                    'height': info.get('height', 0),
                    'description': info.get('description', ''),
                    'tags': info.get('tags', []),
                    'md5': md5_hex,
                }
                cache_dirty = True
        except Exception:
            pass

        if progress_cb:
            progress_cb(idx, total, fname)

    if cache_dirty:
        _save_meta_cache()
    return total


def remove_custom_media_folder(folder_id: str) -> List[Dict[str, str]]:
    """Removes a custom media folder by id."""
    folders = [f for f in load_custom_media_folders() if f.get('id') != folder_id]
    save_custom_media_folders(folders)
    return folders


def _normalize_tags(raw_tags: Any) -> List[str]:
    if isinstance(raw_tags, list):
        items = raw_tags
    elif isinstance(raw_tags, str):
        # Support comma/semicolon/hashtag separated tags
        cleaned = raw_tags.replace('#', ',').replace(';', ',')
        items = cleaned.split(',')
    else:
        return []
    out: List[str] = []
    seen = set()
    for it in items:
        t = str(it or '').strip().lstrip('#').strip()
        if t and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return out


def _decode_xp_tag(val: Any) -> str:
    if isinstance(val, bytes):
        try:
            return val.decode('utf-16le', errors='ignore').rstrip('\x00').strip()
        except Exception:
            return ''
    if isinstance(val, (list, tuple)):
        try:
            return bytes(val).decode('utf-16le', errors='ignore').rstrip('\x00').strip()
        except Exception:
            return ''
    return str(val or '').strip()


def _decode_user_comment(val: Any) -> str:
    if isinstance(val, bytes):
        if val.startswith(b'UNICODE\x00'):
            return val[8:].decode('utf-16le', errors='ignore').rstrip('\x00').strip()
        if val.startswith(b'ASCII\x00\x00\x00'):
            return val[8:].decode('utf-8', errors='ignore').rstrip('\x00').strip()
        return val.decode('utf-8', errors='ignore').rstrip('\x00').strip()
    return str(val or '').strip()


def read_media_meta(file_path: str) -> Dict[str, Any]:
    """Reads description, tags, and image dimensions from EXIF / PNG chunks."""
    result: Dict[str, Any] = {'description': '', 'tags': [], 'width': 0, 'height': 0}
    if not file_path or not os.path.isfile(file_path):
        return result
    _, ext = os.path.splitext(file_path)
    if ext.lower() not in IMAGE_EXTS:
        return result

    try:
        from PIL import Image
        with Image.open(file_path) as img:
            result['width'], result['height'] = img.size
            info = img.info or {}

            desc = ''
            tags_raw: Any = ''

            # 1. PNG text chunks (iTXt / tEXt)
            for k in ('Description', 'Comment', 'ImageDescription'):
                if isinstance(info.get(k), str) and info[k].strip():
                    desc = info[k].strip()
                    break
            for k in ('Keywords', 'Tags'):
                if isinstance(info.get(k), str) and info[k].strip():
                    tags_raw = info[k].strip()
                    break

            # 2. EXIF tags (works for JPEG, WebP, and Pillow PNG eXIf)
            try:
                exif = img.getexif()
                if exif:
                    if not desc:
                        d_val = exif.get(0x010E) or _decode_xp_tag(exif.get(0x9C9C)) or _decode_user_comment(exif.get(0x9286))
                        if d_val:
                            desc = str(d_val).strip()
                    if not tags_raw:
                        t_val = _decode_xp_tag(exif.get(0x9C9E))
                        if t_val:
                            tags_raw = t_val
            except Exception:
                pass

            result['description'] = desc
            result['tags'] = _normalize_tags(tags_raw)
    except Exception:
        pass
    return result


def write_media_meta(file_path: str, description: str, tags: Any) -> Tuple[bool, str]:
    """
    Writes description and tags into image EXIF (and PNG iTXt chunks for PNG files) atomically.
    """
    if not file_path or not os.path.isfile(file_path):
        return False, 'Файл не найден'

    _, ext = os.path.splitext(file_path)
    ext_low = ext.lower()
    if ext_low not in IMAGE_EXTS or ext_low in ('.gif', '.bmp'):
        return False, 'Запись EXIF поддерживается для PNG, JPEG и WebP изображений'

    clean_desc = (description or '').strip()
    clean_tags = _normalize_tags(tags)
    tags_str = ', '.join(clean_tags)

    try:
        from PIL import Image, PngImagePlugin
        with Image.open(file_path) as img:
            exif = img.getexif()
            if clean_desc:
                exif[0x010E] = clean_desc
                exif[0x9C9C] = clean_desc.encode('utf-16le') + b'\x00\x00'
                exif[0x9286] = b'UNICODE\x00' + clean_desc.encode('utf-16le')
            else:
                for tag_id in (0x010E, 0x9C9C, 0x9286):
                    exif.pop(tag_id, None)

            if tags_str:
                exif[0x9C9E] = tags_str.encode('utf-16le') + b'\x00\x00'
            else:
                exif.pop(0x9C9E, None)

            exif_bytes = exif.tobytes()

            tmp_path = f"{file_path}.tmp_{os.getpid()}"
            if ext_low == '.png':
                pnginfo = PngImagePlugin.PngInfo()
                for k, v in (img.info or {}).items():
                    if k in ('Description', 'Comment', 'Keywords', 'Tags', 'exif'):
                        continue
                    if isinstance(v, str):
                        pnginfo.add_itxt(k, v)
                if clean_desc:
                    pnginfo.add_itxt('Description', clean_desc)
                if tags_str:
                    pnginfo.add_itxt('Keywords', tags_str)
                img.save(tmp_path, format='PNG', pnginfo=pnginfo, exif=exif_bytes)
            elif ext_low in ('.jpg', '.jpeg'):
                save_img = img.convert('RGB') if img.mode not in ('RGB', 'L') else img
                save_img.save(tmp_path, format='JPEG', quality=95, subsampling=0, exif=exif_bytes)
            elif ext_low == '.webp':
                img.save(tmp_path, format='WEBP', quality=95, exif=exif_bytes)

        try:
            os.chmod(file_path, stat.S_IWRITE)
        except Exception:
            pass
        os.replace(tmp_path, file_path)
        return True, ''
    except Exception as e:
        tmp_path = f"{file_path}.tmp_{os.getpid()}"
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass
        return False, str(e)


def _compute_file_md5(file_path: str) -> str:
    h = hashlib.md5()
    file_size = os.path.getsize(file_path)
    if file_size <= 32 * 1024 * 1024:
        with open(file_path, 'rb') as f:
            while True:
                chunk = f.read(1024 * 1024)
                if not chunk:
                    break
                h.update(chunk)
    else:
        # Fast deterministic fingerprint for huge multi-GB recordings (header + middle + tail)
        sample = 2 * 1024 * 1024
        h.update(struct.pack('<Q', file_size))
        with open(file_path, 'rb') as f:
            h.update(f.read(sample))
            f.seek(max(0, (file_size // 2) - (sample // 2)))
            h.update(f.read(sample))
            f.seek(max(0, file_size - sample))
            h.update(f.read(sample))
    return h.hexdigest()


def read_video_meta(file_path: str) -> Dict[str, Any]:
    """Reads basic dimensions (width/height) from AVI video headers."""
    result: Dict[str, Any] = {'description': '', 'tags': [], 'width': 0, 'height': 0}
    if not file_path or not os.path.isfile(file_path):
        return result
    if os.path.splitext(file_path)[1].lower() != '.avi':
        return result
    try:
        with open(file_path, 'rb') as f:
            hdr = f.read(65536)
        if len(hdr) < 64 or hdr[:4] != b'RIFF' or hdr[8:12] != b'AVI ':
            return result
        vids_idx = hdr.find(b'vids')
        if vids_idx == -1:
            return result
        strf_idx = hdr.find(b'strf', vids_idx)
        if strf_idx == -1 or strf_idx + 40 > len(hdr):
            return result
        _bi_size, bi_w, bi_h = struct.unpack_from('<Iii', hdr, strf_idx + 8)
        w, h = abs(int(bi_w)), abs(int(bi_h))
        if 1 <= w <= 8192 and 1 <= h <= 8192:
            result['width'] = w
            result['height'] = h
    except Exception:
        pass
    return result


def _resolve_bucket_root(media_dirs: Dict[str, str], bucket: str) -> str:
    b = (bucket or '').lower()
    if b == 'screenshots':
        return media_dirs.get('screenshotsDir') or ''
    if b == 'videos':
        return media_dirs.get('videosDir') or ''
    for cf in (media_dirs.get('customDirs') or []):
        if str(cf.get('id', '')).lower() == b:
            return cf.get('path') or ''
    return ''


def resolve_media_relpath(media_dirs: Dict[str, str], rel_path: str) -> Tuple[Optional[str], str, str]:
    """
    Resolves `__media__/screenshots/<subpath>` or `__media__/videos/<subpath>` to an absolute path.
    Returns `(abs_path, source_folder, sub_rel)`.
    """
    clean = (rel_path or '').strip().replace('\\', '/')
    if clean.startswith('__media__/'):
        clean = clean[len('__media__/'):]
    parts = clean.split('/', 1)
    if len(parts) < 2:
        return None, '', ''
    bucket, sub = parts[0].lower(), parts[1].lstrip('/')
    base_dir = _resolve_bucket_root(media_dirs, bucket)
    if not base_dir or not os.path.isdir(base_dir) or not sub:
        return None, bucket, sub
    norm_base = os.path.abspath(base_dir)
    cand = os.path.abspath(os.path.join(norm_base, sub))
    try:
        if os.path.commonpath([norm_base.lower(), cand.lower()]) != norm_base.lower():
            return None, bucket, sub
    except ValueError:
        return None, bucket, sub
    return cand, bucket, sub


def scan_media(media_dirs: Dict[str, str]) -> List[Dict[str, Any]]:
    """
    Scans Screenshots and Recorded Videos directories, reads cached EXIF/MD5 metadata,
    and flags duplicate media files.
    """
    meta_cache = _load_meta_cache()
    cache_dirty = False
    items: List[Dict[str, Any]] = []

    buckets = [
        ('screenshots', media_dirs.get('screenshotsDir') or '', IMAGE_EXTS, ''),
        ('videos', media_dirs.get('videosDir') or '', VIDEO_EXTS, ''),
    ]
    for cf in (media_dirs.get('customDirs') or []):
        if cf.get('id') and cf.get('path'):
            buckets.append((cf['id'], cf['path'], IMAGE_EXTS | VIDEO_EXTS, cf.get('name') or ''))

    for bucket, root_path, allowed_exts, source_label in buckets:
        if not root_path or not os.path.isdir(root_path):
            continue
        for dirpath, _, filenames in os.walk(root_path):
            for fname in filenames:
                _, ext = os.path.splitext(fname)
                ext_low = ext.lower()
                if ext_low not in allowed_exts and ext_low not in IMAGE_EXTS and ext_low not in VIDEO_EXTS:
                    continue
                full_path = os.path.join(dirpath, fname)
                try:
                    st = os.stat(full_path)
                except OSError:
                    continue

                mtime = int(st.st_mtime)
                size = int(st.st_size)
                sub_rel = os.path.relpath(full_path, root_path).replace('\\', '/')
                rel_path = f"__media__/{bucket}/{sub_rel}"
                is_video = ext_low in VIDEO_EXTS
                media_type = 'video' if is_video else 'image'

                cached = meta_cache.get(rel_path)
                if not cached or cached.get('mtime') != mtime or cached.get('size') != size:
                    info = read_video_meta(full_path) if is_video else read_media_meta(full_path)
                    try:
                        md5_hex = _compute_file_md5(full_path)
                    except Exception:
                        md5_hex = ''
                    cached = {
                        'mtime': mtime,
                        'size': size,
                        'width': info.get('width', 0),
                        'height': info.get('height', 0),
                        'description': info.get('description', ''),
                        'tags': info.get('tags', []),
                        'md5': md5_hex,
                    }
                    meta_cache[rel_path] = cached
                    cache_dirty = True
                elif is_video and ext_low == '.avi' and not cached.get('width'):
                    vinfo = read_video_meta(full_path)
                    if vinfo.get('width'):
                        cached['width'] = vinfo['width']
                        cached['height'] = vinfo['height']
                        meta_cache[rel_path] = cached
                        cache_dirty = True

                created_dt = datetime.fromtimestamp(mtime).strftime('%Y-%m-%d %H:%M')
                items.append({
                    'id': rel_path,
                    'relPath': rel_path,
                    'name': fname,
                    'fileName': fname,
                    'ext': ext_low.lstrip('.').upper(),
                    'mediaType': media_type,
                    'isMedia': True,
                    'isVideo': is_video,
                    'isImage': not is_video,
                    'needsTranscode': bool(is_video and ext_low not in BROWSER_NATIVE_VIDEO_EXTS),
                    'canTranscode': bool(is_video and find_ffmpeg()),
                    'sourceFolder': bucket,
                    'sourceLabel': source_label,
                    'size': size,
                    'sizeFormatted': _format_size(size),
                    'mtime': st.st_mtime,
                    'createdDate': created_dt,
                    'width': cached.get('width', 0),
                    'height': cached.get('height', 0),
                    'dimensions': f"{cached.get('width', 0)} × {cached.get('height', 0)}" if cached.get('width') else '',
                    'description': cached.get('description', ''),
                    'tags': cached.get('tags', []),
                    'md5': cached.get('md5', ''),
                    'thumbUrl': f"/api/media/thumb?path={rel_path}&_t={mtime}",
                })

    # Detect duplicate media files by MD5
    hash_groups: Dict[str, List[Dict[str, Any]]] = {}
    for it in items:
        h = it.get('md5')
        if h:
            hash_groups.setdefault(h, []).append(it)

    for h, grp in hash_groups.items():
        is_dup = len(grp) > 1
        for it in grp:
            it['isDuplicate'] = is_dup
            it['dupCount'] = len(grp) if is_dup else 1
            it['dupGroupId'] = h if is_dup else ''

    items.sort(key=lambda x: x.get('mtime', 0), reverse=True)
    if cache_dirty:
        _save_meta_cache()
    return items


def count_media_items(media_dirs: Dict[str, str]) -> int:
    total = 0
    scan_roots = [
        (media_dirs.get('screenshotsDir') or '', IMAGE_EXTS | VIDEO_EXTS),
        (media_dirs.get('videosDir') or '', IMAGE_EXTS | VIDEO_EXTS),
    ]
    for cf in (media_dirs.get('customDirs') or []):
        if cf.get('path'):
            scan_roots.append((cf['path'], IMAGE_EXTS | VIDEO_EXTS))
    for root_path, exts in scan_roots:
        if not root_path or not os.path.isdir(root_path):
            continue
        for _, _, filenames in os.walk(root_path):
            for fn in filenames:
                if os.path.splitext(fn)[1].lower() in exts:
                    total += 1
    return total


def _extract_avi_uncompressed_frame(full_path: str):
    """Extracts a visible frame directly from an uncompressed BI_RGB AVI (Sims 4 default recording) using Python + Pillow."""
    try:
        from PIL import Image, ImageStat
    except Exception:
        return None
    try:
        file_size = os.path.getsize(full_path)
        with open(full_path, 'rb') as f:
            hdr = f.read(65536)
            if len(hdr) < 64 or hdr[:4] != b'RIFF' or hdr[8:12] != b'AVI ':
                return None
            vids_idx = hdr.find(b'vids')
            if vids_idx == -1:
                return None
            strf_idx = hdr.find(b'strf', vids_idx)
            if strf_idx == -1 or strf_idx + 40 > len(hdr):
                return None
            _bi_size, bi_w, bi_h, _planes, bi_bpp, bi_comp, _bi_img = struct.unpack_from('<IiiHHII', hdr, strf_idx + 8)
            if bi_comp != 0 or bi_bpp not in (24, 32):
                return None
            w, h = abs(int(bi_w)), abs(int(bi_h))
            if not (1 <= w <= 8192 and 1 <= h <= 8192):
                return None
            stride = ((w * (bi_bpp // 8)) + 3) & ~3
            expected_bytes = stride * h
            movi_idx = hdr.find(b'movi')
            if movi_idx == -1:
                return None

            pos = movi_idx + 4
            first_img = None
            video_frames_seen = 0
            chunks_seen = 0
            orient = -1 if bi_h > 0 else 1
            raw_mode = 'BGR' if bi_bpp == 24 else 'BGRA'

            while pos + 8 <= file_size and chunks_seen < 90 and video_frames_seen < 15:
                f.seek(pos)
                ch_hdr = f.read(8)
                if len(ch_hdr) < 8:
                    break
                cid = ch_hdr[:4]
                csz = struct.unpack_from('<I', ch_hdr, 4)[0]
                if cid == b'LIST':
                    list_type = f.read(4)
                    if list_type == b'rec ':
                        pos += 12
                    else:
                        pos += 8 + csz + (csz & 1)
                    chunks_seen += 1
                    continue
                if cid == b'idx1':
                    break
                if cid in (b'00dc', b'00db', b'01dc', b'01db') and csz >= expected_bytes:
                    frame_bytes = f.read(expected_bytes)
                    if len(frame_bytes) == expected_bytes:
                        img = Image.frombytes(
                            'RGBA' if bi_bpp == 32 else 'RGB',
                            (w, h),
                            frame_bytes,
                            'raw',
                            raw_mode,
                            stride,
                            orient,
                        ).convert('RGB')
                        if first_img is None:
                            first_img = img
                        video_frames_seen += 1
                        luma = ImageStat.Stat(img.resize((64, 36))).mean
                        if (sum(luma[:3]) / 3.0) >= 10.0:
                            return img
                pos += 8 + csz + (csz & 1)
                chunks_seen += 1
            return first_img
    except Exception:
        return None


def _extract_ffmpeg_thumb(full_path: str, tmp_jpg: str, max_size: int) -> bool:
    """Extracts a scaled JPEG frame using FFmpeg if available."""
    ff = find_ffmpeg()
    if not ff:
        return False
    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' and hasattr(subprocess, 'CREATE_NO_WINDOW') else 0
    for seek in ('0.5', '0'):
        try:
            cmd = [
                ff, '-hide_banner', '-loglevel', 'error',
                '-ss', seek,
                '-i', full_path,
                '-vframes', '1',
                '-vf', f'scale={max_size}:{max_size}:force_original_aspect_ratio=decrease',
                '-q:v', '3',
                '-y', tmp_jpg,
            ]
            res = subprocess.run(cmd, capture_output=True, timeout=12, creationflags=creationflags)
            if res.returncode == 0 and os.path.isfile(tmp_jpg) and os.path.getsize(tmp_jpg) > 0:
                return True
        except Exception:
            pass
    return False


def get_media_thumbnail(full_path: str, max_size: int = 420) -> Optional[str]:
    """Returns path to cached JPEG thumbnail for image or video (AVI DIB parser, ffmpeg, or cv2)."""
    if not full_path or not os.path.isfile(full_path):
        return None
    try:
        mtime = int(os.path.getmtime(full_path))
    except OSError:
        mtime = 0
    h = hashlib.md5(full_path.encode('utf-8', 'ignore')).hexdigest()
    os.makedirs(CACHE_THUMB_DIR, exist_ok=True)
    cache_jpg = os.path.join(CACHE_THUMB_DIR, f"media_{h}_{mtime}.jpg")
    if os.path.isfile(cache_jpg) and os.path.getsize(cache_jpg) > 0:
        return cache_jpg

    _, ext = os.path.splitext(full_path)
    ext_low = ext.lower()
    tmp_jpg = f"{cache_jpg}.tmp_{os.getpid()}.jpg"

    try:
        from PIL import Image, ImageOps
        if ext_low in IMAGE_EXTS:
            with Image.open(full_path) as img:
                try:
                    img = ImageOps.exif_transpose(img)
                except Exception:
                    pass
                img.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
                if img.mode in ('RGBA', 'LA', 'P'):
                    rgba = img.convert('RGBA')
                    bg = Image.new('RGB', rgba.size, (15, 23, 42))
                    bg.paste(rgba, (0, 0), rgba.getchannel('A'))
                    out_img = bg
                else:
                    out_img = img.convert('RGB')
                out_img.save(tmp_jpg, 'JPEG', quality=85, optimize=True)
            os.replace(tmp_jpg, cache_jpg)
            return cache_jpg

        if ext_low in VIDEO_EXTS:
            if ext_low == '.avi':
                avi_img = _extract_avi_uncompressed_frame(full_path)
                if avi_img is not None:
                    avi_img.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
                    avi_img.save(tmp_jpg, 'JPEG', quality=85, optimize=True)
                    os.replace(tmp_jpg, cache_jpg)
                    return cache_jpg

            if _extract_ffmpeg_thumb(full_path, tmp_jpg, max_size):
                os.replace(tmp_jpg, cache_jpg)
                return cache_jpg

            # Best-effort fallback if OpenCV is installed
            try:
                import cv2  # type: ignore
                cap = cv2.VideoCapture(full_path)
                ok, frame = cap.read()
                cap.release()
                if ok and frame is not None:
                    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                    img = Image.fromarray(rgb)
                    img.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
                    img.save(tmp_jpg, 'JPEG', quality=85, optimize=True)
                    os.replace(tmp_jpg, cache_jpg)
                    return cache_jpg
            except Exception:
                pass
    except Exception:
        if os.path.exists(tmp_jpg):
            try:
                os.remove(tmp_jpg)
            except Exception:
                pass
    return None


def rename_media_file(media_dirs: Dict[str, str], rel_path: str, new_name: str) -> Dict[str, Any]:
    abs_path, bucket, sub = resolve_media_relpath(media_dirs, rel_path)
    if not abs_path or not os.path.isfile(abs_path):
        return {'success': False, 'error': 'Файл не найден'}

    clean_new = os.path.basename((new_name or '').strip())
    if not clean_new:
        return {'success': False, 'error': 'Новое имя не указано'}

    _, old_ext = os.path.splitext(abs_path)
    if not os.path.splitext(clean_new)[1]:
        clean_new += old_ext

    dest_path = os.path.join(os.path.dirname(abs_path), clean_new)
    if os.path.abspath(dest_path).lower() == os.path.abspath(abs_path).lower():
        cur_name = os.path.basename(abs_path)
        return {
            'success': True,
            'oldRelPath': rel_path,
            'newRelPath': rel_path,
            'oldName': cur_name,
            'newName': cur_name,
            'fullPath': abs_path,
            'newPath': abs_path,
        }
    if os.path.exists(dest_path):
        return {'success': False, 'error': f'Файл с именем «{clean_new}» уже существует'}

    try:
        os.rename(abs_path, dest_path)
        root_dir = _resolve_bucket_root(media_dirs, bucket) or os.path.dirname(dest_path)
        new_sub = os.path.relpath(dest_path, root_dir).replace('\\', '/')
        new_rel = f"__media__/{bucket}/{new_sub}"
        cache = _load_meta_cache()
        with _META_CACHE_LOCK:
            if rel_path in cache:
                cache[new_rel] = cache.pop(rel_path)
        _save_meta_cache()
        return {
            'success': True,
            'oldRelPath': rel_path,
            'newRelPath': new_rel,
            'oldName': os.path.basename(abs_path),
            'newName': clean_new,
            'fullPath': dest_path,
            'newPath': dest_path,
        }
    except Exception as e:
        return {'success': False, 'error': str(e)}


def delete_media_files(media_dirs: Dict[str, str], rel_paths: List[str]) -> Dict[str, Any]:
    deleted_items: List[Dict[str, str]] = []
    errors: List[str] = []
    cache = _load_meta_cache()

    for rp in rel_paths:
        abs_path, _, _ = resolve_media_relpath(media_dirs, rp)
        if not abs_path or not os.path.isfile(abs_path):
            errors.append(f"{rp}: Файл не найден")
            continue
        try:
            try:
                os.chmod(abs_path, stat.S_IWRITE)
            except Exception:
                pass
            os.remove(abs_path)
            deleted_items.append({
                'relPath': rp,
                'name': os.path.basename(abs_path),
                'fullPath': abs_path,
            })
            with _META_CACHE_LOCK:
                cache.pop(rp, None)
        except Exception as e:
            errors.append(f"{os.path.basename(abs_path)}: {e}")

    if deleted_items:
        _save_meta_cache()

    return {
        'success': len(deleted_items) > 0,
        'deletedCount': len(deleted_items),
        'deletedItems': deleted_items,
        'errors': errors,
        'error': errors[0] if (not deleted_items and errors) else None,
    }


def convert_media_image(
    media_dirs: Dict[str, str],
    rel_path: str,
    target_format: str = 'jpeg',
    quality: int = 90,
    replace_original: bool = False,
) -> Dict[str, Any]:
    """Converts/compresses an image (e.g. PNG -> JPEG or WebP) while preserving EXIF metadata."""
    abs_path, bucket, _ = resolve_media_relpath(media_dirs, rel_path)
    if not abs_path or not os.path.isfile(abs_path):
        return {'success': False, 'error': 'Файл не найден'}

    fmt_low = (target_format or 'jpeg').strip().lower()
    if fmt_low in ('jpg', 'jpeg'):
        pil_fmt = 'JPEG'
        ext = '.jpg'
    elif fmt_low == 'webp':
        pil_fmt = 'WEBP'
        ext = '.webp'
    else:
        return {'success': False, 'error': 'Неподдерживаемый формат конвертации'}

    base_no_ext, old_ext = os.path.splitext(abs_path)
    if old_ext.lower() == ext and not replace_original:
        dest_path = f"{base_no_ext}_compressed{ext}"
    else:
        dest_path = f"{base_no_ext}{ext}"

    if not replace_original and os.path.exists(dest_path):
        idx = 2
        while os.path.exists(f"{base_no_ext}_{idx}{ext}"):
            idx += 1
        dest_path = f"{base_no_ext}_{idx}{ext}"

    try:
        from PIL import Image
        meta = read_media_meta(abs_path)
        orig_size = os.path.getsize(abs_path)

        with Image.open(abs_path) as img:
            exif = img.getexif()
            if meta.get('description'):
                exif[0x010E] = meta['description']
                exif[0x9C9C] = meta['description'].encode('utf-16le') + b'\x00\x00'
            if meta.get('tags'):
                t_str = ', '.join(meta['tags'])
                exif[0x9C9E] = t_str.encode('utf-16le') + b'\x00\x00'

            if pil_fmt == 'JPEG' and img.mode in ('RGBA', 'LA', 'P'):
                rgba = img.convert('RGBA')
                bg = Image.new('RGB', rgba.size, (15, 23, 42))
                bg.paste(rgba, (0, 0), rgba.getchannel('A'))
                out_img = bg
            elif pil_fmt == 'JPEG':
                out_img = img.convert('RGB')
            else:
                out_img = img

            tmp_out = f"{dest_path}.tmp_{os.getpid()}"
            out_img.save(tmp_out, format=pil_fmt, quality=max(50, min(100, int(quality))), optimize=True, exif=exif.tobytes())
        os.replace(tmp_out, dest_path)

        if replace_original and os.path.abspath(dest_path).lower() != os.path.abspath(abs_path).lower():
            try:
                os.chmod(abs_path, stat.S_IWRITE)
            except Exception:
                pass
            os.remove(abs_path)

        new_size = os.path.getsize(dest_path)
        root_dir = _resolve_bucket_root(media_dirs, bucket) or os.path.dirname(dest_path)
        new_sub = os.path.relpath(dest_path, root_dir).replace('\\', '/')
        return {
            'success': True,
            'oldRelPath': rel_path,
            'newRelPath': f"__media__/{bucket}/{new_sub}",
            'oldName': os.path.basename(abs_path),
            'newName': os.path.basename(dest_path),
            'fullPath': dest_path,
            'newPath': dest_path,
            'format': fmt_low,
            'oldSize': orig_size,
            'newSize': new_size,
            'replaced': bool(replace_original),
        }
    except Exception as e:
        return {'success': False, 'error': str(e)}


def convert_media_video_to_mp4(
    media_dirs: Dict[str, str],
    rel_path: str,
    crf: int = 22,
    replace_original: bool = False,
) -> Dict[str, Any]:
    """Transcodes a video file (e.g. Sims 4 .avi) into web-compatible MP4 (H.264 + AAC) via FFmpeg."""
    ff = find_ffmpeg()
    if not ff:
        return {'success': False, 'errorCode': 'ffmpeg_missing', 'error': 'FFmpeg не найден в системе'}

    abs_path, bucket, _ = resolve_media_relpath(media_dirs, rel_path)
    if not abs_path or not os.path.isfile(abs_path):
        return {'success': False, 'error': 'Файл не найден'}

    base_no_ext, old_ext = os.path.splitext(abs_path)
    ext = '.mp4'
    if old_ext.lower() == ext and not replace_original:
        dest_path = f"{base_no_ext}_converted{ext}"
    else:
        dest_path = f"{base_no_ext}{ext}"

    if not replace_original and os.path.exists(dest_path):
        idx = 2
        while os.path.exists(f"{base_no_ext}_{idx}{ext}"):
            idx += 1
        dest_path = f"{base_no_ext}_{idx}{ext}"

    crf_val = max(18, min(30, int(crf)))
    tmp_out = f"{dest_path}.tmp_{os.getpid()}.mp4"
    try:
        orig_size = os.path.getsize(abs_path)
        creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' and hasattr(subprocess, 'CREATE_NO_WINDOW') else 0
        cmd = [
            ff, '-hide_banner', '-loglevel', 'error',
            '-i', abs_path,
            '-c:v', 'libx264', '-preset', 'veryfast', '-crf', str(crf_val),
            '-pix_fmt', 'yuv420p',
            '-movflags', '+faststart',
            '-c:a', 'aac', '-b:a', '160k',
            '-y', tmp_out,
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=600, creationflags=creationflags)
        if res.returncode != 0 or not os.path.isfile(tmp_out) or os.path.getsize(tmp_out) <= 0:
            if os.path.exists(tmp_out):
                try:
                    os.remove(tmp_out)
                except Exception:
                    pass
            err_msg = (res.stderr or '').strip() or f'FFmpeg exited with code {res.returncode}'
            return {'success': False, 'error': err_msg}

        os.replace(tmp_out, dest_path)

        if replace_original and os.path.abspath(dest_path).lower() != os.path.abspath(abs_path).lower():
            try:
                os.chmod(abs_path, stat.S_IWRITE)
            except Exception:
                pass
            os.remove(abs_path)
            cache = _load_meta_cache()
            with _META_CACHE_LOCK:
                cache.pop(rel_path, None)
            _save_meta_cache()

        new_size = os.path.getsize(dest_path)
        root_dir = _resolve_bucket_root(media_dirs, bucket) or os.path.dirname(dest_path)
        new_sub = os.path.relpath(dest_path, root_dir).replace('\\', '/')
        return {
            'success': True,
            'oldRelPath': rel_path,
            'newRelPath': f"__media__/{bucket}/{new_sub}",
            'oldName': os.path.basename(abs_path),
            'newName': os.path.basename(dest_path),
            'fullPath': dest_path,
            'newPath': dest_path,
            'format': 'mp4',
            'oldSize': orig_size,
            'newSize': new_size,
            'replaced': bool(replace_original),
        }
    except Exception as e:
        if os.path.exists(tmp_out):
            try:
                os.remove(tmp_out)
            except Exception:
                pass
        return {'success': False, 'error': str(e)}


def export_media_zip(media_dirs: Dict[str, str], rel_paths: List[str], dest_zip_path: str) -> Dict[str, Any]:
    if not dest_zip_path:
        return {'success': False, 'error': 'Путь для архива не указан'}
    added: List[str] = []
    try:
        os.makedirs(os.path.dirname(os.path.abspath(dest_zip_path)), exist_ok=True)
        with zipfile.ZipFile(dest_zip_path, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
            used_names = set()
            for rp in rel_paths:
                abs_path, bucket, sub = resolve_media_relpath(media_dirs, rp)
                if not abs_path or not os.path.isfile(abs_path):
                    continue
                arc_name = f"{bucket}/{sub}"
                if arc_name in used_names:
                    base, ext = os.path.splitext(arc_name)
                    i = 2
                    while f"{base}_{i}{ext}" in used_names:
                        i += 1
                    arc_name = f"{base}_{i}{ext}"
                used_names.add(arc_name)
                zf.write(abs_path, arcname=arc_name)
                added.append(os.path.basename(abs_path))
        if not added:
            return {'success': False, 'error': 'Не найдено файлов для упаковки'}
        return {
            'success': True,
            'zipPath': dest_zip_path,
            'count': len(added),
            'files': added,
            'size': os.path.getsize(dest_zip_path) if os.path.isfile(dest_zip_path) else 0,
        }
    except Exception as e:
        return {'success': False, 'error': str(e)}

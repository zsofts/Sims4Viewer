"""ZS Sims 4 Mod Viewer — сервер.

Разбор пакетов вынесен в пакет `ts4` (DBPF, RCOL/GEOM, CASP, текстуры, RegionMap).
"""

import copy
import hashlib
import json
import os
import re
import sys
import time

# Ensure Windows DLL search path includes PyInstaller bundle directory or Conda environment
if sys.platform == 'win32':
    if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
        if hasattr(os, 'add_dll_directory'):
            try:
                os.add_dll_directory(sys._MEIPASS)
            except Exception:
                pass
        os.environ['PATH'] = sys._MEIPASS + ';' + os.environ.get('PATH', '')
    else:
        conda_bin = os.path.join(sys.prefix, 'Library', 'bin')
        if os.path.isdir(conda_bin) and hasattr(os, 'add_dll_directory'):
            try:
                os.add_dll_directory(conda_bin)
            except Exception:
                pass

import unicodedata
import subprocess
import threading
from io import BytesIO
from urllib.parse import unquote
from concurrent.futures import ThreadPoolExecutor

image_executor = ThreadPoolExecutor(max_workers=min(8, max(4, (os.cpu_count() or 4))))
diffuse_3d_executor = ThreadPoolExecutor(max_workers=min(4, max(2, (os.cpu_count() or 4) // 2)))
mesh_executor = ThreadPoolExecutor(max_workers=2)

def _decode_thumb(data, cache_file, full_size=False):
    from ts4.worker import decode_and_save_thumb_worker
    if image_executor is not None:
        try:
            future = image_executor.submit(decode_and_save_thumb_worker, data, cache_file, full_size)
            return future.result(timeout=4.0)[:2]
        except Exception:
            pass
    return decode_and_save_thumb_worker(data, cache_file, full_size)[:2]

THUMBNAIL_SEMAPHORE = threading.Semaphore(2)

import queue
from flask import Flask, jsonify, request, send_file, send_from_directory, Response, make_response, stream_with_context

from ts4 import enums, gameindex, modinfo, deformers, cache_db, indexer, stbl, tray, pose_editor, saves, modcheck, game_config, polyscan, overrides, game_status, media, blender_export, ww_anatomy, loading_screens, main_menu, game_catalog, sim_portraits
from ts4.worker import detect_image_mime, detect_image_file_mime, find_existing_thumb_cache

def _get_media_dirs():
    """Возвращает пути к папкам Снимков экрана и Записанных видеороликов."""
    mods_d = current_mods_dir or load_mods_dir()
    tray_d = current_tray_dir or load_tray_dir()
    saves_d = current_saves_dir or load_saves_dir()
    return media.resolve_media_dirs(mods_dir=mods_d, tray_dir=tray_d, saves_dir=saves_d)
from ts4.paths import BASE_DIR, USER_DATA_DIR, CONFIG_FILE
from ts4.dbpf import open_package, ResourceKey

os.environ['PYTHONUTF8'] = '1'
for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, 'reconfigure'):
        stream.reconfigure(encoding='utf-8')

RIG_DIR = os.path.join(BASE_DIR, 'public', 'rig')
DEFAULT_MODS_DIR = os.path.join(
    os.path.expanduser('~'), 'Documents', 'Electronic Arts', 'The Sims 4', 'Mods')
DEFAULT_TRAY_DIR = os.path.join(
    os.path.expanduser('~'), 'Documents', 'Electronic Arts', 'The Sims 4', 'Tray')
DEFAULT_SAVES_DIR = saves.DEFAULT_SAVES_DIR

# static_folder must be an absolute path so Flask finds public/ next to server.exe
app = Flask(__name__, static_folder=os.path.join(BASE_DIR, 'public'), static_url_path='')

try:
    from flask.json.provider import DefaultJSONProvider
    class CustomJSONProvider(DefaultJSONProvider):
        def default(self, obj):
            if isinstance(obj, (set, frozenset)):
                return sorted(list(obj), key=str)
            return super().default(obj)
    app.json_provider_class = CustomJSONProvider
    app.json = CustomJSONProvider(app)
except Exception:
    pass

def ensure_critical_public_files():
    """Самовосстановление файлов фронтенда в случае повреждения или усечения внешними редакторами (только dev-режим)."""
    if getattr(sys, 'frozen', False):
        return
    try:
        import shutil
        public_dir = os.path.join(BASE_DIR, 'public')
        for name in ('index.html', 'style.css', 'changelog.txt', 'i18n.js', 'app.js'):
            target = os.path.join(public_dir, name)
            bak = os.path.join(public_dir, name + '.bak')
            if not os.path.exists(bak) or not os.path.exists(target):
                continue
            needs_restore = False
            try:
                with open(target, 'r', encoding='utf-8', errors='ignore') as f:
                    txt = f.read()
                if 'truncated for diff preview' in txt[-512:]:
                    needs_restore = True
                elif name == 'index.html' and ('app.js' not in txt or len(txt) < 100000):
                    needs_restore = True
                elif name == 'style.css' and ('.history-drawer-tab' not in txt or len(txt) < 100000):
                    needs_restore = True
                elif name == 'i18n.js' and ('window.i18n = i18n' not in txt or len(txt) < 200000):
                    needs_restore = True
                elif name == 'app.js' and ('initLoadingScreenManager' not in txt or len(txt) < 500000):
                    needs_restore = True
            except Exception as read_err:
                print(f"[ensure_critical_public_files] Skipping {name} due to read error: {read_err}")
                continue
            if needs_restore:
                print(f"[ensure_critical_public_files] Restoring corrupted/truncated {name} from {name}.bak (size={os.path.getsize(target)})")
                shutil.copyfile(bak, target)
    except Exception:
        pass

ensure_critical_public_files()

_ACTIVE_HTTP_LOCK = threading.Lock()
_ACTIVE_HTTP_REQUESTS = 0
_ACTIVE_HTTP_BY_ENDPOINT = {}

def _classify_http_endpoint(path: str) -> str:
    if not path:
        return 'other'
    if '/thumbnail' in path or path.startswith('/api/tray/image'):
        return 'thumbnail'
    parts = path.strip('/').split('/')
    return parts[1] if len(parts) > 1 and parts[0] == 'api' else 'other'

_IGNORED_ACTIVITY_HTTP_PATHS = frozenset((
    '/api/system/activity',
    '/api/game/status',
    '/api/tree/check',
    '/api/mods/index/status',
    '/api/mods/checker/status',
    '/api/mods/polyscan/status',
    '/api/mods/overrides/status',
    '/api/folder/missing_textures',
    '/api/history/log',
))

def _is_ignored_activity_http_path(path: str) -> bool:
    if not path:
        return True
    clean = path.split('?', 1)[0]
    if clean in _IGNORED_ACTIVITY_HTTP_PATHS:
        return True
    return clean.endswith(('/status', '/progress', '_progress'))

@app.before_request
def track_request_start():
    global _ACTIVE_HTTP_REQUESTS
    try:
        path = request.path or ''
        if not getattr(sys, 'frozen', False) and path in ('/', '/index.html', '/i18n.js', '/app.js', '/style.css'):
            ensure_critical_public_files()
        if not _is_ignored_activity_http_path(path):
            with _ACTIVE_HTTP_LOCK:
                _ACTIVE_HTTP_REQUESTS += 1
                ep = _classify_http_endpoint(path)
                _ACTIVE_HTTP_BY_ENDPOINT[ep] = _ACTIVE_HTTP_BY_ENDPOINT.get(ep, 0) + 1
    except Exception:
        pass

@app.teardown_request
def track_request_end(exception=None):
    global _ACTIVE_HTTP_REQUESTS
    try:
        path = request.path or ''
        if not _is_ignored_activity_http_path(path):
            with _ACTIVE_HTTP_LOCK:
                _ACTIVE_HTTP_REQUESTS = max(0, _ACTIVE_HTTP_REQUESTS - 1)
                ep = _classify_http_endpoint(path)
                if ep in _ACTIVE_HTTP_BY_ENDPOINT:
                    _ACTIVE_HTTP_BY_ENDPOINT[ep] = max(0, _ACTIVE_HTTP_BY_ENDPOINT[ep] - 1)
                    if _ACTIVE_HTTP_BY_ENDPOINT[ep] == 0:
                        _ACTIVE_HTTP_BY_ENDPOINT.pop(ep, None)
    except Exception:
        pass

_COMPRESSIBLE_MIMETYPES = frozenset((
    'text/html', 'text/css', 'text/plain', 'text/javascript',
    'application/javascript', 'application/x-javascript', 'application/json',
    'image/svg+xml',
))
_STATIC_CACHE_PREFIXES = ('/vendor/', '/rig/')
_STATIC_CACHE_EXTS = ('.js', '.css', '.ico', '.png', '.jpg', '.jpeg', '.webp', '.woff', '.woff2', '.ttf', '.glb', '.svg')


@app.after_request
def apply_response_headers_and_compression(response):
    response.headers['Access-Control-Allow-Origin'] = '*'
    response.headers['Access-Control-Allow-Methods'] = 'GET, POST, OPTIONS, PUT, DELETE'
    response.headers['Access-Control-Allow-Headers'] = '*'

    req_path = request.path or ''
    if 'Cache-Control' not in response.headers:
        if req_path.startswith(_STATIC_CACHE_PREFIXES) or (not req_path.startswith('/api/') and req_path.lower().endswith(_STATIC_CACHE_EXTS)):
            response.headers['Cache-Control'] = 'public, max-age=86400'
        else:
            response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, post-check=0, pre-check=0, max-age=0'
            response.headers['Pragma'] = 'no-cache'
            response.headers['Expires'] = '-1'

    # Fast gzip compression for JSON/JS/CSS/HTML payloads > 1 KB (skip for local loopback)
    is_loopback = request.remote_addr in ('127.0.0.1', '::1', 'localhost')
    if (
        not is_loopback
        and response.status_code == 200
        and not response.direct_passthrough
        and 'Content-Encoding' not in response.headers
        and 'gzip' in (request.headers.get('Accept-Encoding') or '').lower()
    ):
        mime = (response.mimetype or '').split(';')[0].strip().lower()
        if mime in _COMPRESSIBLE_MIMETYPES:
            try:
                data = response.get_data()
                if data and len(data) > 1024:
                    import gzip
                    compressed = gzip.compress(data, compresslevel=4)
                    if len(compressed) < len(data):
                        response.set_data(compressed)
                        response.headers['Content-Encoding'] = 'gzip'
                        response.headers['Content-Length'] = str(len(compressed))
                        response.headers['Vary'] = 'Accept-Encoding'
            except Exception:
                pass
    return response



GAME_DIR_CANDIDATES = (
    r'C:\Program Files (x86)\Origin Games\The Sims 4',
    r'C:\Program Files\EA Games\The Sims 4',
    r'C:\Program Files (x86)\Steam\steamapps\common\The Sims 4',
    r'C:\Games\The Sims 4',
    r'D:\Games\The Sims 4',
)


def load_config():
    if os.path.isfile(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                return json.load(f) or {}
        except Exception:
            pass
    return {}


def save_config(**changes):
    cfg = load_config()
    cfg.update(changes)
    try:
        with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def load_mods_dir():
    path = load_config().get('modsDir')
    if path and os.path.isdir(path):
        return os.path.normpath(path)
    return DEFAULT_MODS_DIR


def load_tray_dir():
    """Папка The Sims 4 Tray: из конфига, рядом с папкой модов или по умолчанию в Documents."""
    path = load_config().get('trayDir')
    if path and os.path.isdir(path):
        return os.path.normpath(path)
    if 'current_mods_dir' in globals() and current_mods_dir:
        sibling = os.path.join(os.path.dirname(current_mods_dir), 'Tray')
        if os.path.isdir(sibling):
            return os.path.normpath(sibling)
    if os.path.isdir(DEFAULT_TRAY_DIR):
        return os.path.normpath(DEFAULT_TRAY_DIR)
    return None


def load_saves_dir():
    """Папка The Sims 4 saves: из конфига, рядом с папкой модов или по умолчанию в Documents."""
    path = load_config().get('savesDir')
    if path and os.path.isdir(path):
        return os.path.normpath(path)
    if 'current_mods_dir' in globals() and current_mods_dir:
        sibling = os.path.join(os.path.dirname(current_mods_dir), 'saves')
        if os.path.isdir(sibling):
            return os.path.normpath(sibling)
    if os.path.isdir(DEFAULT_SAVES_DIR):
        return os.path.normpath(DEFAULT_SAVES_DIR)
    return None


def load_game_dir():
    """Папка установленной игры: из конфига, иначе автопоиск по обычным местам, реестру, Steam и дискам."""
    path = load_config().get('gameDir')
    if path and os.path.isdir(path):
        return resolve_game_root(path) or os.path.normpath(path)
    for candidate in GAME_DIR_CANDIDATES:
        if os.path.isdir(os.path.join(candidate, 'Data', 'Client')):
            return candidate
    try:
        from ts4 import loading_screens as _ls_disc
        for cand in _ls_disc.discover_sims4_game_dirs():
            if os.path.isdir(os.path.join(cand, 'Data', 'Client')):
                return cand
    except Exception:
        pass
    return None


def resolve_game_root(path):
    """Ищет корневую папку игры или папку, содержащую Data/Client."""
    if not path or not os.path.isdir(path):
        return None
    norm = os.path.normpath(path)
    
    # 1. Если папка напрямую содержит Data/Client
    if os.path.isdir(os.path.join(norm, 'Data', 'Client')):
        return norm
        
    # 2. Если выбрана папка Game/Bin или Game или Delta
    parent = norm
    for _ in range(3):
        if os.path.isdir(os.path.join(parent, 'Data', 'Client')):
            return parent
        parent = os.path.dirname(parent)
        
    # 3. Если выбрана сама папка Data/Client или Data
    if os.path.basename(norm).lower() == 'client' and os.path.basename(os.path.dirname(norm)).lower() == 'data':
        return os.path.dirname(os.path.dirname(norm))
    if os.path.basename(norm).lower() == 'data':
        return os.path.dirname(norm)
        
    # 4. Если в папке или её подпапках найдутся файлы игры (ClientFullBuild, etc.)
    for root, dirs, files in os.walk(norm):
        if any(f.lower().startswith('client') and f.lower().endswith('.package') for f in files):
            return os.path.dirname(os.path.dirname(root)) if os.path.basename(root).lower() == 'client' else norm
        if root.count(os.sep) - norm.count(os.sep) > 2:
            break
            
    # 5. Если в папке есть любые .package файлы
    for root, dirs, files in os.walk(norm):
        if any(f.lower().endswith('.package') for f in files):
            return norm
        if root.count(os.sep) - norm.count(os.sep) > 2:
            break
            
    return None


def is_game_dir(path):
    """Признак настоящей установки: наличие Data\\Client с паками или файлов игры."""
    return resolve_game_root(path) is not None


S4S_CANDIDATES = (
    r'C:\Program Files (x86)\Sims 4 Studio',
    r'C:\Program Files\Sims 4 Studio',
    r'C:\Program Files (x86)\Sims 4 Studio (Wishes)',
    r'C:\Program Files\Sims 4 Studio (Wishes)',
    os.path.expandvars(r'%LOCALAPPDATA%\Programs\Sims 4 Studio'),
    os.path.expandvars(r'%PROGRAMFILES%\Sims 4 Studio'),
    os.path.expandvars(r'%PROGRAMFILES(X86)%\Sims 4 Studio'),
)


def find_s4s_exe(path_or_dir=None):
    """Ищет S4Studio.exe по указанному пути или в стандартных папках установки."""
    if path_or_dir:
        norm = os.path.normpath(path_or_dir)
        if os.path.isfile(norm):
            return norm
        if os.path.isdir(norm):
            for name in ('S4Studio.exe', 'Sims4Studio.exe'):
                exe = os.path.join(norm, name)
                if os.path.isfile(exe):
                    return exe

    cfg_path = load_config().get('s4sPath')
    if cfg_path:
        norm = os.path.normpath(cfg_path)
        if os.path.isfile(norm):
            return norm
        if os.path.isdir(norm):
            for name in ('S4Studio.exe', 'Sims4Studio.exe'):
                exe = os.path.join(norm, name)
                if os.path.isfile(exe):
                    return exe

    for cand in S4S_CANDIDATES:
        if os.path.isdir(cand):
            for name in ('S4Studio.exe', 'Sims4Studio.exe'):
                exe = os.path.join(cand, name)
                if os.path.isfile(exe):
                    return exe
    return None


def load_s4s_path():
    cfg_path = load_config().get('s4sPath')
    if cfg_path and (os.path.isfile(cfg_path) or os.path.isdir(cfg_path)):
        return os.path.normpath(cfg_path)
    exe = find_s4s_exe()
    if exe:
        return exe
    return ''


current_mods_dir = load_mods_dir()
current_tray_dir = load_tray_dir()
current_saves_dir = load_saves_dir()
current_game_dir = load_game_dir()
current_s4s_path = load_s4s_path()

try:
    _init_cfg = load_config()
    overrides.overrides_scanner.set_custom_overrides_folder(
        (_init_cfg.get('overridesFolder') or '').strip(),
        mods_dir=current_mods_dir,
    )
except Exception:
    pass

try:
    from ts4 import skintones as _skintones_init
    _skintones_init.configure_paths(game_dir=current_game_dir, mods_dir=current_mods_dir)
except Exception:
    pass


def _init_background_indices():
    try:
        import time
        time.sleep(3.5)
        while indexer.is_user_active():
            time.sleep(0.5)
        if current_tray_dir and os.path.isdir(current_tray_dir):
            tray.start_tray_watcher(current_tray_dir, current_mods_dir)
        time.sleep(1.5)
        while indexer.is_user_active():
            time.sleep(0.5)
        if current_game_dir and is_game_dir(current_game_dir):
            game_root = resolve_game_root(current_game_dir)
            if game_root:
                gameindex.ensure_indexed_async(game_root, 'game')
        if current_mods_dir and os.path.isdir(current_mods_dir):
            gameindex.ensure_indexed_async(current_mods_dir, 'mods')
        if DEFAULT_MODS_DIR and os.path.isdir(DEFAULT_MODS_DIR):
            if not current_mods_dir or os.path.normcase(os.path.abspath(current_mods_dir)) != os.path.normcase(os.path.abspath(DEFAULT_MODS_DIR)):
                gameindex.ensure_indexed_async(DEFAULT_MODS_DIR, 'mods_default')
        if current_mods_dir and os.path.isdir(current_mods_dir):
            try:
                from ts4 import ww_props
                ww_props.build_props_index(current_mods_dir)
            except Exception:
                pass
    except Exception:
        pass

threading.Thread(target=_init_background_indices, daemon=True).start()


def safe_join(rel_path):
    """Путь внутри папки модов или папки tray; None при попытке выйти за их пределы."""
    if not rel_path:
        return current_mods_dir
    unq = unquote(rel_path)
    clean = unicodedata.normalize('NFC', unq.replace('\\', '/')).strip('/')

    tray_root = current_tray_dir or load_tray_dir()
    game_root = current_game_dir or load_game_dir()
    saves_root = current_saves_dir or load_saves_dir()

    # Поддержка виртуального пути __tray__ и __tray_lots__
    if clean in ('__tray__', '__tray_lots__') or clean.startswith('__tray__/') or clean.startswith('__tray_lots__/'):
        if not tray_root or not os.path.isdir(tray_root):
            return None
        if clean in ('__tray__', '__tray_lots__'):
            return tray_root
        prefix = '__tray_lots__/' if clean.startswith('__tray_lots__/') else '__tray__/'
        sub = clean[len(prefix):]
        full_tray = os.path.normpath(os.path.join(tray_root, sub))
        if os.path.normcase(full_tray).startswith(os.path.normcase(tray_root)):
            return full_tray
        return None

    # Поддержка виртуального пути __saves__ (папка сохранений)
    if clean == '__saves__' or clean.startswith('__saves__/'):
        if not saves_root or not os.path.isdir(saves_root):
            return None
        if clean == '__saves__':
            return saves_root
        sub = clean[len('__saves__/'):]
        full_saves = os.path.normpath(os.path.join(saves_root, sub))
        if os.path.normcase(full_saves).startswith(os.path.normcase(saves_root)):
            return full_saves
        return None

    # Поддержка виртуального пути __media__ (Снимки экрана и Записанные видеоролики)
    if clean == '__media__' or clean.startswith('__media__/'):
        media_dirs = _get_media_dirs()
        if clean == '__media__':
            return media_dirs.get('screenshotsDir') or media_dirs.get('videosDir') or media_dirs.get('root')
        full_media, _, _ = media.resolve_media_relpath(media_dirs, clean)
        return full_media

    # Поддержка виртуального пути __game__ (папка установленной игры)
    if clean == '__game__' or clean.startswith('__game__/'):
        if not game_root or not os.path.isdir(game_root):
            return None
        if clean == '__game__':
            return game_root
        sub = clean[len('__game__/'):]
        full_game = os.path.normpath(os.path.join(game_root, sub))
        if os.path.normcase(full_game).startswith(os.path.normcase(game_root)):
            return full_game
        return None

    # Поддержка абсолютных путей, если они находятся внутри разрешённых папок
    cand_abs = None
    if os.path.isabs(unq) or (len(unq) > 1 and unq[1] == ':'):
        cand_abs = os.path.normpath(unq)
    elif os.path.isabs(clean) or (len(clean) > 1 and clean[1] == ':'):
        cand_abs = os.path.normpath(clean)

    if cand_abs:
        allowed_roots = []
        if current_mods_dir and os.path.isdir(current_mods_dir):
            allowed_roots.append(os.path.normcase(os.path.abspath(current_mods_dir)))
        if DEFAULT_MODS_DIR and os.path.isdir(DEFAULT_MODS_DIR):
            norm_def = os.path.normcase(os.path.abspath(DEFAULT_MODS_DIR))
            if norm_def not in allowed_roots:
                allowed_roots.append(norm_def)
        if tray_root and os.path.isdir(tray_root):
            norm_tray = os.path.normcase(os.path.abspath(tray_root))
            if norm_tray not in allowed_roots:
                allowed_roots.append(norm_tray)
        if saves_root and os.path.isdir(saves_root):
            norm_saves = os.path.normcase(os.path.abspath(saves_root))
            if norm_saves not in allowed_roots:
                allowed_roots.append(norm_saves)
        if game_root and os.path.isdir(game_root):
            norm_game = os.path.normcase(os.path.abspath(game_root))
            if norm_game not in allowed_roots:
                allowed_roots.append(norm_game)

        norm_cand = os.path.normcase(os.path.abspath(cand_abs))
        for r in allowed_roots:
            if norm_cand == r or norm_cand.startswith(r + os.sep) or norm_cand.startswith(r + '/'):
                return cand_abs
        return None

    # Относительный путь: сначала проверяем текущую папку модов (current_mods_dir)
    root = os.path.normpath(current_mods_dir)
    full = os.path.normpath(os.path.join(current_mods_dir, clean))
    if os.path.exists(full) and os.path.normcase(full).startswith(os.path.normcase(root)):
        return full
    alt = os.path.normpath(os.path.join(current_mods_dir, unquote(rel_path)))
    if os.path.exists(alt) and os.path.normcase(alt).startswith(os.path.normcase(root)):
        return alt

    # Если в текущей папке модов не найден, проверяем папку модов по умолчанию (DEFAULT_MODS_DIR)
    if DEFAULT_MODS_DIR and os.path.isdir(DEFAULT_MODS_DIR) and os.path.normcase(os.path.abspath(DEFAULT_MODS_DIR)) != os.path.normcase(root):
        def_root = os.path.normpath(DEFAULT_MODS_DIR)
        def_full = os.path.normpath(os.path.join(def_root, clean))
        if os.path.exists(def_full) and os.path.normcase(def_full).startswith(os.path.normcase(def_root)):
            return def_full
        def_alt = os.path.normpath(os.path.join(def_root, unquote(rel_path)))
        if os.path.exists(def_alt) and os.path.normcase(def_alt).startswith(os.path.normcase(def_root)):
            return def_alt

    # Если это package-файл (например, запрошенный пропс или мод), сначала ищем в SQLite-индексе, затем fallback на os.walk
    if clean.lower().endswith('.package'):
        cand_name = os.path.basename(clean).lower()
        try:
            conn = cache_db.get_connection()
            cur = conn.cursor()
            cur.execute(
                "SELECT full_path FROM mod_summaries WHERE lower(rel_path) = ? OR lower(rel_path) LIKE ? LIMIT 1;",
                (cand_name, '%/' + cand_name)
            )
            row = cur.fetchone()
            if row and row['full_path'] and os.path.isfile(row['full_path']):
                return os.path.normpath(row['full_path'])
        except Exception:
            pass
        try:
            from ts4 import ww_props
            for cand_dir in ww_props.get_candidate_mods_dirs():
                for root_dir, _, files in os.walk(cand_dir):
                    for f in files:
                        if f.lower() == cand_name:
                            matched = os.path.normpath(os.path.join(root_dir, f))
                            if os.path.isfile(matched):
                                return matched
        except Exception:
            pass

    if not os.path.normcase(full).startswith(os.path.normcase(root)):
        return None
    return full


def rel_of(path):
    norm_p = os.path.normcase(os.path.abspath(path))
    tray_root = current_tray_dir or load_tray_dir()
    if tray_root and norm_p.startswith(os.path.normcase(os.path.abspath(tray_root))):
        rel = os.path.relpath(path, tray_root).replace('\\', '/')
        return '__tray__' if rel == '.' else f'__tray__/{rel}'
    saves_root = current_saves_dir or load_saves_dir()
    if saves_root and norm_p.startswith(os.path.normcase(os.path.abspath(saves_root))):
        rel = os.path.relpath(path, saves_root).replace('\\', '/')
        return '__saves__' if rel == '.' else f'__saves__/{rel}'
    game_root = current_game_dir or load_game_dir()
    if game_root and norm_p.startswith(os.path.normcase(os.path.abspath(game_root))):
        rel = os.path.relpath(path, game_root).replace('\\', '/')
        return '__game__' if rel == '.' else f'__game__/{rel}'
        return '__game__' if rel == '.' else f'__game__/{rel}'
    if current_mods_dir and norm_p.startswith(os.path.normcase(os.path.abspath(current_mods_dir))):
        return os.path.relpath(path, current_mods_dir).replace('\\', '/')
    if DEFAULT_MODS_DIR and norm_p.startswith(os.path.normcase(os.path.abspath(DEFAULT_MODS_DIR))):
        return os.path.relpath(path, DEFAULT_MODS_DIR).replace('\\', '/')
    try:
        return os.path.relpath(path, current_mods_dir).replace('\\', '/')
    except ValueError:
        return path.replace('\\', '/')





_DBG_LOG = os.path.join(USER_DATA_DIR, 'sims4_server_debug.log')
_MAX_LOG_SIZE = 1 * 1024 * 1024  # 1 MB максимальный размер файла за сессию


def _init_debug_log():
    """Очищает отладочный лог при старте приложения и инициализирует новую сессию."""
    try:
        os.makedirs(USER_DATA_DIR, exist_ok=True)
        # Очищаем лог воркеров, если он остался от прошлых сессий
        w_log = os.path.join(USER_DATA_DIR, 'sims4_worker_errors.log')
        if os.path.exists(w_log):
            try:
                os.remove(w_log)
            except Exception:
                pass
        import datetime
        with open(_DBG_LOG, 'w', encoding='utf-8') as _f:
            _f.write('=== ZS SIMS 4 VIEWER SERVER LOG ===\n')
            _f.write(f'Started at: {datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")}\n')
            _f.write(f'PID: {os.getpid()}\n\n')
    except Exception:
        pass


def _write_debug_log(msg: str):
    """Пишет сообщение в лог с контролем максимального размера (не более 1 МБ)."""
    try:
        if os.path.exists(_DBG_LOG) and os.path.getsize(_DBG_LOG) > _MAX_LOG_SIZE:
            try:
                with open(_DBG_LOG, 'r', encoding='utf-8', errors='replace') as _f:
                    lines = _f.readlines()
                # Оставляем последнюю половину записей
                lines = lines[len(lines) // 2:]
                with open(_DBG_LOG, 'w', encoding='utf-8') as _f:
                    _f.write('[LOG TRUNCATED DUE TO SIZE LIMIT]\n')
                    _f.writelines(lines)
            except Exception:
                with open(_DBG_LOG, 'w', encoding='utf-8') as _f:
                    _f.write('[LOG RESET DUE TO SIZE LIMIT]\n')
        with open(_DBG_LOG, 'a', encoding='utf-8') as _f:
            _f.write(msg)
    except Exception:
        pass


@app.errorhandler(404)
def handle_404(e):
    if request.path.startswith('/api/'):
        # Логируем только реальные неожиданные 404 API вызовы, исключая штатные запросы отсутствующих превью модов
        if not request.path.startswith('/api/package/thumbnail') and not request.path.startswith('/api/swatch'):
            _write_debug_log(f'[404] API Not Found: {request.method} {request.path}\n')
        return jsonify({'success': False, 'error': 'API endpoint not found'}), 404
    return str(e), 404


@app.route('/')
def serve_index():
    ensure_critical_public_files()
    index_path = os.path.join(BASE_DIR, 'public', 'index.html')
    response = make_response(send_file(index_path, mimetype='text/html'))
    response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    response.headers['Pragma'] = 'no-cache'
    response.headers['Expires'] = '0'
    return response


@app.errorhandler(Exception)
def handle_exception(e):
    import traceback
    from werkzeug.exceptions import HTTPException
    tb = traceback.format_exc()
    if not isinstance(e, HTTPException) or (e.code and e.code >= 500):
        import datetime
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _write_debug_log(f'\n[{timestamp} ERROR] {request.method} {request.url}\n{tb}\n')
    if isinstance(e, HTTPException):
        if request.path.startswith('/api/'):
            return jsonify({'success': False, 'error': e.description or str(e)}), e.code
        return e
    return jsonify({'success': False, 'error': str(e), 'traceback': tb}), 500


@app.route('/favicon.ico')
def favicon():
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
           '<polygon points="50,5 95,50 50,95 5,50" fill="#00FF99" '
           'stroke="#00E5FF" stroke-width="4"/></svg>')
    return Response(svg, mimetype='image/svg+xml')


@app.route('/api/settings', methods=['GET', 'POST'])
def api_settings():
    global current_mods_dir, current_tray_dir, current_saves_dir, current_game_dir, current_s4s_path
    if request.method == 'POST':
        data = request.json or {}
        changes = {}
        index_needed = False
        if 'modsDir' in data:
            new_dir = (data.get('modsDir') or '').strip()
            if not new_dir:
                return jsonify({'success': False,
                                'error': 'Путь к папке модов не указан'}), 400
            norm = os.path.normpath(new_dir)
            if not os.path.isdir(norm):
                return jsonify({'success': False,
                                'error': 'Папка модов не найдена: %s' % norm}), 400
            if norm != current_mods_dir:
                index_needed = True
                invalidate_tree_cache()
            current_mods_dir = norm
            changes['modsDir'] = norm
        if 'trayDir' in data:
            raw = (data.get('trayDir') or '').strip()
            if raw:
                norm = os.path.normpath(raw)
                if not os.path.isdir(norm):
                    return jsonify({'success': False,
                                    'error': 'Папка Tray не найдена: %s' % norm}), 400
                if norm != current_tray_dir:
                    cache_db.clear_tray_cache()
                    tray.invalidate_tray_cache()
                current_tray_dir = norm
                changes['trayDir'] = norm
                tray.start_tray_watcher(current_tray_dir, current_mods_dir)
            else:
                default_tray = load_tray_dir()
                if default_tray != current_tray_dir:
                    cache_db.clear_tray_cache()
                    tray.invalidate_tray_cache()
                current_tray_dir = default_tray
                changes['trayDir'] = ''
                if current_tray_dir:
                    tray.start_tray_watcher(current_tray_dir, current_mods_dir)
        if 'savesDir' in data:
            raw = (data.get('savesDir') or '').strip()
            if raw:
                norm = os.path.normpath(raw)
                if not os.path.isdir(norm):
                    return jsonify({'success': False,
                                    'error': 'Папка сохранений не найдена: %s' % norm}), 400
                current_saves_dir = norm
                changes['savesDir'] = norm
            else:
                default_saves = load_saves_dir()
                current_saves_dir = default_saves
                changes['savesDir'] = ''
        if 'gameDir' in data:
            raw = (data.get('gameDir') or '').strip()
            if raw:
                norm = os.path.normpath(raw)
                if not os.path.isdir(norm):
                    return jsonify({'success': False,
                                    'error': 'Папка игры не найдена: %s' % norm}), 400
                game_root = resolve_game_root(norm)
                if not game_root:
                    return jsonify({
                        'success': False,
                        'error': 'Это не папка игры: не найдено Data\\Client с .package',
                    }), 400
                current_game_dir = game_root
                changes['gameDir'] = game_root
            else:
                current_game_dir = None
                changes['gameDir'] = ''
            try:
                loading_screens.invalidate_cache()
            except Exception:
                pass
        if 's4sPath' in data:
            raw = (data.get('s4sPath') or '').strip()
            if raw:
                norm = os.path.normpath(raw)
                current_s4s_path = norm
                changes['s4sPath'] = norm
            else:
                current_s4s_path = ''
                changes['s4sPath'] = ''
        if 'overridesFolder' in data:
            raw_ov = (data.get('overridesFolder') or '').strip().replace('\\', '/').strip('/')
            if raw_ov and os.path.isabs(raw_ov) and current_mods_dir:
                try:
                    raw_ov = os.path.relpath(raw_ov, current_mods_dir).replace('\\', '/').strip('/')
                except ValueError:
                    raw_ov = ''
            if '..' in raw_ov.split('/'):
                raw_ov = ''
            changes['overridesFolder'] = raw_ov
            try:
                overrides.overrides_scanner.set_custom_overrides_folder(raw_ov, mods_dir=current_mods_dir)
            except Exception:
                pass
        elif index_needed:
            try:
                overrides.overrides_scanner.set_custom_overrides_folder(
                    (load_config().get('overridesFolder') or '').strip(),
                    mods_dir=current_mods_dir,
                )
            except Exception:
                pass
        if 'cacheSizeLimit' in data:
            try:
                val = int(data.get('cacheSizeLimit'))
                if val >= 50:
                    changes['cacheSizeLimit'] = val
            except (ValueError, TypeError):
                pass
        if 'thumbCacheSizeLimit' in data:
            try:
                val = int(data.get('thumbCacheSizeLimit'))
                if val >= 50:
                    changes['thumbCacheSizeLimit'] = val
            except (ValueError, TypeError):
                pass
        if 'meshCacheSizeLimit' in data:
            try:
                val = int(data.get('meshCacheSizeLimit'))
                if val >= 50:
                    changes['meshCacheSizeLimit'] = val
            except (ValueError, TypeError):
                pass
        if not changes:
            return jsonify({'success': False, 'error': 'Нечего сохранять'}), 400
        save_config(**changes)
        try:
            from ts4 import skintones
            skintones.configure_paths(game_dir=current_game_dir, mods_dir=current_mods_dir)
        except Exception:
            pass
        if index_needed:
            cache_db.clear_tray_cache()
            indexer.start_indexing_async(current_mods_dir, full=True, force=True)
        cfg_saved = load_config()
        return jsonify({'success': True, 'modsDir': current_mods_dir,
                        'trayDir': current_tray_dir,
                        'savesDir': current_saves_dir,
                        'gameDir': current_game_dir, 's4sPath': current_s4s_path,
                        'overridesFolder': cfg_saved.get('overridesFolder', ''),
                        'cacheSizeLimit': cfg_saved.get('cacheSizeLimit', 100),
                        'thumbCacheSizeLimit': cfg_saved.get('thumbCacheSizeLimit', 300),
                        'meshCacheSizeLimit': cfg_saved.get('meshCacheSizeLimit', 100),
                        'indexNeeded': index_needed})
    active_tray = current_tray_dir or load_tray_dir()
    active_saves = current_saves_dir or load_saves_dir()
    cfg = load_config()
    return jsonify({
        'modsDir': current_mods_dir,
        'exists': os.path.isdir(current_mods_dir),
        'defaultDir': DEFAULT_MODS_DIR,
        'trayDir': active_tray or '',
        'trayDirExists': bool(active_tray and os.path.isdir(active_tray)),
        'defaultTrayDir': DEFAULT_TRAY_DIR,
        'savesDir': active_saves or '',
        'savesDirExists': bool(active_saves and os.path.isdir(active_saves)),
        'defaultSavesDir': DEFAULT_SAVES_DIR,
        'gameDir': current_game_dir,
        'gameDirValid': bool(current_game_dir and is_game_dir(current_game_dir)),
        's4sPath': current_s4s_path or '',
        'overridesFolder': cfg.get('overridesFolder', ''),
        's4sExeFound': bool(find_s4s_exe(current_s4s_path)),
        'gameIndex': gameindex.status(),
        'locale': _get_game_locale(),
        'cacheSizeLimit': cfg.get('cacheSizeLimit', 100),
        'thumbCacheSizeLimit': cfg.get('thumbCacheSizeLimit', 300),
        'meshCacheSizeLimit': cfg.get('meshCacheSizeLimit', 100),
    })

def _get_game_locale():
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Maxis\The Sims 4')
        locale, _ = winreg.QueryValueEx(key, 'Locale')
        return locale
    except Exception:
        return 'ru_RU'

@app.route('/api/cache/info', methods=['GET'])
def api_cache_info():
    from ts4.paths import CACHE_ROOT
    total_size = 0
    dirs = [modinfo.CACHE_DIR, modinfo.THUMB_CACHE_DIR, modinfo.MESH_CACHE_DIR, CACHE_ROOT]
    seen_files = set()
    for d in dirs:
        if os.path.exists(d):
            for root, _, files in os.walk(d):
                for f in files:
                    fp = os.path.join(root, f)
                    if fp not in seen_files:
                        seen_files.add(fp)
                        try:
                            total_size += os.path.getsize(fp)
                        except Exception:
                            pass
    cfg = load_config()
    limit_mb = cfg.get('cacheSizeLimit', 100) + cfg.get('thumbCacheSizeLimit', 300) + cfg.get('meshCacheSizeLimit', 100)
    return jsonify({
        'sizeBytes': total_size,
        'limitMb': limit_mb,
        'cacheRoot': CACHE_ROOT
    })

@app.route('/api/cache/open_location', methods=['POST'])
def api_cache_open_location():
    from ts4.paths import CACHE_ROOT
    if not os.path.exists(CACHE_ROOT):
        try:
            os.makedirs(CACHE_ROOT, exist_ok=True)
        except Exception:
            pass
    try:
        if sys.platform == 'win32':
            subprocess.Popen(['explorer', '/select,', os.path.normpath(CACHE_ROOT)])
        elif sys.platform == 'darwin':
            subprocess.Popen(['open', '-R', CACHE_ROOT])
        else:
            subprocess.Popen(['xdg-open', os.path.dirname(CACHE_ROOT)])
        return jsonify({'success': True, 'path': CACHE_ROOT})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})

def _reset_all_runtime_caches(clear_gameindex=False):
    """Сбрасывает все оперативные in-memory кэши модулей после очистки metadata.db."""
    modinfo.INFO_CACHE.clear()
    modinfo.SUMMARY_CACHE.clear()
    invalidate_tree_cache()
    try:
        tray.invalidate_tray_cache()
    except Exception:
        pass
    try:
        modcheck.reset_cached_state()
    except Exception:
        pass
    try:
        polyscan.poly_scanner.reset_cached_state()
    except Exception:
        pass
    try:
        overrides.overrides_scanner.reset_cached_state()
    except Exception:
        pass
    try:
        indexer.reset_state()
    except Exception:
        pass
    if clear_gameindex:
        try:
            gameindex.clear()
        except Exception:
            pass


@app.route('/api/cache/clear', methods=['POST'])
def api_cache_clear():
    from ts4.paths import CACHE_ROOT
    dirs = [
        modinfo.CACHE_DIR,
        modinfo.THUMB_CACHE_DIR,
        modinfo.MESH_CACHE_DIR,
        os.path.join(CACHE_ROOT, 'saves_thumb')
    ]
    for d in dirs:
        if os.path.exists(d):
            for root, _, files in os.walk(d):
                for f in files:
                    fp = os.path.join(root, f)
                    try:
                        if os.path.isfile(fp) or os.path.islink(fp):
                            os.unlink(fp)
                    except Exception:
                        pass
    cache_db.clear_all_candidate_databases()
    _reset_all_runtime_caches(clear_gameindex=False)
    return jsonify({'success': True})

@app.route('/api/cache/clear_all', methods=['POST'])
def api_cache_clear_all():
    from ts4.paths import CACHE_ROOT, CACHE_TEX_DIR, CACHE_THUMB_DIR, CACHE_MESH_DIR
    from ts4 import cache_db
    import shutil
    import gc
    import time

    # 1. Сначала закрываем все активные sqlite подключения во всех потоках
    cache_db.close_connections(all_threads=True)
    gc.collect()
    time.sleep(0.05)

    # 2. Удаляем файлы и поддиректории внутри CACHE_ROOT
    if os.path.exists(CACHE_ROOT):
        for item in os.listdir(CACHE_ROOT):
            item_path = os.path.join(CACHE_ROOT, item)
            try:
                if os.path.isfile(item_path) or os.path.islink(item_path):
                    try:
                        os.unlink(item_path)
                    except PermissionError:
                        time.sleep(0.05)
                        gc.collect()
                        try:
                            os.unlink(item_path)
                        except Exception:
                            pass
                elif os.path.isdir(item_path):
                    shutil.rmtree(item_path, ignore_errors=True)
            except Exception:
                pass

    # 3. Также удаляем альтернативные файлы metadata.db (если запускалось через Electron / AppData)
    for alt_db in cache_db._get_all_candidate_db_paths():
        try:
            if os.path.exists(alt_db):
                try:
                    os.unlink(alt_db)
                except Exception:
                    pass
            for ext in ('-wal', '-shm'):
                alt_extra = alt_db + ext
                if os.path.exists(alt_extra):
                    try:
                        os.unlink(alt_extra)
                    except Exception:
                        pass
        except Exception:
            pass

    # 4. Заново создаем базовые директории
    for d in (CACHE_ROOT, CACHE_TEX_DIR, CACHE_THUMB_DIR, CACHE_MESH_DIR, os.path.join(CACHE_ROOT, 'saves_thumb')):
        try:
            os.makedirs(d, exist_ok=True)
        except Exception:
            pass

    # 5. Очищаем и пересоздаем чистую БД (с VACUUM и PRAGMA wal_checkpoint(TRUNCATE))
    try:
        cache_db.clear_all_candidate_databases()
    except Exception:
        try:
            cache_db.init_db()
        except Exception:
            pass

    # 6. Очищаем все in-memory кэши и состояния
    _reset_all_runtime_caches(clear_gameindex=True)
    return jsonify({'success': True})

@app.route('/api/localthumbcache/info', methods=['GET'])
def api_localthumbcache_info():
    """Возвращает информацию о файле localthumbcache.package The Sims 4."""
    from ts4 import localthumbcache
    mods_dir = current_mods_dir or load_mods_dir()
    info = localthumbcache.get_localthumbcache_info(mods_dir)
    return jsonify(info)

@app.route('/api/localthumbcache/delete', methods=['POST'])
def api_localthumbcache_delete():
    """Удаляет файл localthumbcache.package The Sims 4."""
    from ts4 import localthumbcache
    mods_dir = current_mods_dir or load_mods_dir()
    info = localthumbcache.get_localthumbcache_info(mods_dir)
    success, detail = localthumbcache.delete_localthumbcache_file(mods_dir)
    if success:
        try:
            from ts4 import history
            file_size = info.get('sizeBytes', 0) if isinstance(info, dict) else 0
            size_fmt = info.get('sizeFormatted', '') if isinstance(info, dict) else ''
            entries_cnt = info.get('entryCount', 0) if isinstance(info, dict) else 0
            history.log_action(
                action_type='localthumbcache_delete',
                category='delete',
                title='Удаление кэша localthumbcache.package',
                target_path=detail,
                target_full_path=detail,
                target_name=os.path.basename(detail),
                details={
                    'file_size': file_size,
                    'size_formatted': size_fmt,
                    'entry_count': entries_cnt
                }
            )
        except Exception:
            pass
        return jsonify({'success': True, 'path': detail})
    else:
        return jsonify({'success': False, 'error': detail})


def ask_directory_dialog(title='', initialdir=''):
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.lift()
        root.attributes('-topmost', True)
        res = filedialog.askdirectory(parent=root, title=title or 'Выберите папку', initialdir=initialdir or None)
        root.destroy()
        if res:
            return res.strip()
    except Exception:
        pass
    return ''

def ask_save_filename_dialog(title='', initialdir='', initialfile='', defaultextension=".package", filetypes=None):
    if not initialdir:
        initialdir = os.path.expanduser('~\\Desktop')
    if not os.path.isdir(initialdir):
        initialdir = os.path.expanduser('~')

    ext_clean = (defaultextension or '.package').lstrip('.')
    if filetypes:
        ft = filetypes
    elif ext_clean == "zip":
        ft = [("ZIP Archive (*.zip)", "*.zip"), ("All Files (*.*)", "*.*")]
    elif ext_clean == "package":
        ft = [("Sims 4 Package (*.package)", "*.package"), ("All Files (*.*)", "*.*")]
    else:
        ft = [(f"Files (*.{ext_clean})", f"*.{ext_clean}"), ("All Files (*.*)", "*.*")]

    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.lift()
        root.attributes('-topmost', True)
        res = filedialog.asksaveasfilename(
            parent=root,
            title=title or "Сохранить файл",
            initialdir=initialdir or None,
            initialfile=initialfile or f"Export.{ext_clean}",
            defaultextension=f".{ext_clean}" if not (defaultextension or '').startswith('.') else defaultextension,
            filetypes=ft
        )
        root.destroy()
        if res:
            return res.strip()
    except Exception:
        pass
    return ''

def ask_open_file_dialog(title='', initialdir='', mode='file'):
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.lift()
        root.attributes('-topmost', True)
        if mode == 'package':
            ft = [("The Sims 4 Package Files", "*.package"), ("All Files", "*.*")]
        elif mode in ('s4s', 'exe', 'file'):
            ft = [("Sims 4 Studio / Executables", "*.exe"), ("All Files", "*.*")]
        else:
            ft = [("All Files", "*.*")]
        res = filedialog.askopenfilename(parent=root, title=title or 'Выберите файл', initialdir=initialdir or None, filetypes=ft)
        root.destroy()
        if res:
            return res.strip()
    except Exception:
        pass
    return ''


@app.route('/api/select_file', methods=['GET', 'POST'])
def api_select_file():
    title = request.args.get('title', 'Выберите файл')
    kind = request.args.get('kind', '')
    mode = 'package' if kind == 'package' else ('s4s' if kind == 's4s' else 'file')
    path = ask_open_file_dialog(title=title, mode=mode)
    if path:
        return jsonify({'success': True, 'path': os.path.normpath(path), 'canceled': False})
    return jsonify({'success': False, 'canceled': True})


@app.route('/api/select_folder', methods=['GET', 'POST'])
def api_select_folder():
    """Системный выбор папки. kind=game — для папки игры."""
    kind = (request.args.get('kind')
            or ((request.json or {}).get('kind') if request.is_json else None)
            or 'mods')
    
    custom_title = request.args.get('title') or ((request.json or {}).get('title') if request.is_json else None)

    if kind == 'game':
        title = custom_title or 'Укажите папку установленной The Sims 4'
        start = current_game_dir or 'C:\\'
    elif kind == 'saves':
        title = custom_title or 'Выберите папку сохранений Sims 4'
        start = current_saves_dir or DEFAULT_SAVES_DIR or 'C:\\'
    elif kind == 'tray':
        title = custom_title or 'Выберите папку Tray'
        start = current_tray_dir or DEFAULT_TRAY_DIR or 'C:\\'
    elif kind == 'loading_screens':
        title = custom_title or 'Выберите папку загрузочных экранов (не в папке Mods)'
        cfg_ls = (load_config().get('loadingScreensDir') or '').strip()
        if cfg_ls and os.path.isdir(cfg_ls):
            start = cfg_ls
        else:
            docs_d = os.path.join(os.path.expanduser('~'), 'Documents')
            start = docs_d if os.path.isdir(docs_d) else 'C:\\'
    elif kind == 'main_menu':
        title = custom_title or 'Выберите папку главных экранов (не в папке Mods)'
        cfg_mm = (load_config().get('mainMenuScreensDir') or '').strip()
        if cfg_mm and os.path.isdir(cfg_mm):
            start = cfg_mm
        else:
            docs_d = os.path.join(os.path.expanduser('~'), 'Documents')
            start = docs_d if os.path.isdir(docs_d) else 'C:\\'
    elif kind == 'backup':
        title = custom_title or 'Выберите папку для резервных копий удаляемых модов'
        docs_d = os.path.join(os.path.expanduser('~'), 'Documents')
        start = docs_d if os.path.isdir(docs_d) else 'C:\\'
    elif kind == 'export':
        title = custom_title or 'Выберите папку для экспорта'
        req_init = (request.args.get('initialdir') or ((request.json or {}).get('initialdir') if request.is_json else '') or '').strip()
        if req_init and os.path.isdir(req_init):
            start = req_init
        else:
            desk = os.path.join(os.path.expanduser('~'), 'Desktop')
            start = desk if os.path.isdir(desk) else (os.path.expanduser('~') or 'C:\\')
    else:
        title = custom_title or 'Выберите папку с модами Sims 4'
        start = current_mods_dir if os.path.isdir(current_mods_dir) else 'C:\\'
    try:
        selected = ask_directory_dialog(title=title, initialdir=start)
        if selected:
            norm = os.path.normpath(selected)
            return jsonify({'success': True, 'path': norm,
                            'isGameDir': is_game_dir(norm)})
        return jsonify({'success': False, 'canceled': True})
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 500


@app.route('/api/game/index', methods=['GET', 'POST'])
def api_game_index():
    """GET — статус индексов; POST — запуск построения (which=game|mods|all)."""
    global current_game_dir
    if request.method == 'POST':
        data = request.get_json(silent=True) or {}
        which = (request.args.get('which') or data.get('which') or 'all')
        if 'gameDir' in data and data.get('gameDir'):
            raw_gd = (data.get('gameDir') or '').strip()
            if raw_gd:
                resolved = resolve_game_root(raw_gd)
                if resolved:
                    current_game_dir = resolved
                    save_config(gameDir=resolved)
        targets = []
        if which in ('game', 'all'):
            if not current_game_dir:
                if which == 'game':
                    return jsonify({'success': False,
                                    'error': 'Папка игры не указана'}), 400
            else:
                game_root = resolve_game_root(current_game_dir)
                if not game_root:
                    return jsonify({'success': False,
                                    'error': 'В указанной папке нет Data\\Client'}), 400
                targets.append(('game', game_root))
        if which in ('mods', 'all'):
            if current_mods_dir and os.path.isdir(current_mods_dir):
                targets.append(('mods', current_mods_dir))
        if not targets:
            return jsonify({'success': False,
                            'error': 'Нечего индексировать'}), 400
        started = []
        for name, root in targets:
            if gameindex.build_async(root, name):
                started.append(name)
        if not started:
            return jsonify({'success': False,
                            'error': 'Индексация уже идёт'}), 409
        return jsonify({'success': True, 'started': started,
                        'status': gameindex.status()})
    return jsonify(gameindex.status())


@app.route('/api/game/index/clear', methods=['POST'])
def api_game_index_clear():
    data = request.get_json(silent=True) or {}
    which = request.args.get('which') or data.get('which')
    gameindex.clear(which if which in gameindex.INDEX_NAMES else None)
    return jsonify({'success': True, 'status': gameindex.status()})


# --- The Sims 4 Game Process & Version Status ---

_ls_game_watch_lock = threading.Lock()
_ls_last_game_running = False
_ls_last_auto_rotate_ts = 0.0
_ls_pending_rotated_name = None

_mm_game_watch_lock = threading.Lock()
_mm_last_auto_rotate_ts = 0.0
_mm_pending_rotated_name = None


def _trigger_ls_auto_rotate_async():
    def _worker():
        global _ls_pending_rotated_name
        try:
            time.sleep(2.0)
            cfg = load_config()
            if not cfg.get('loadingScreenAutoRotate'):
                return
            mods_d = current_mods_dir or load_mods_dir()
            lib_d = (cfg.get('loadingScreensDir') or '').strip()
            ok, _ = loading_screens.validate_library_dir(lib_d, mods_d)
            if not ok:
                return
            favs = {str(x).lower() for x in (cfg.get('loadingScreenFavorites') or []) if x}
            fav_only = bool(cfg.get('loadingScreenAutoRotateFavOnly', False))
            chosen = loading_screens.activate_random_loading_screen(
                mods_d, lib_d, favorites=favs, fav_only=fav_only
            )
            if chosen:
                with _ls_game_watch_lock:
                    _ls_pending_rotated_name = chosen.get('displayName') or chosen.get('name') or ''
        except Exception as exc:
            print(f'[loading_screens] auto-rotate warning: {exc}')

    threading.Thread(target=_worker, daemon=True).start()


def _trigger_mm_auto_rotate_async():
    def _worker():
        global _mm_pending_rotated_name
        try:
            time.sleep(2.2)
            cfg = load_config()
            if not cfg.get('mainMenuAutoRotate'):
                return
            mods_d = current_mods_dir or load_mods_dir()
            lib_d = (cfg.get('mainMenuScreensDir') or '').strip()
            ok, _ = main_menu.validate_library_dir(lib_d, mods_d)
            if not ok:
                return
            favs = {str(x).lower() for x in (cfg.get('mainMenuFavorites') or []) if x}
            fav_only = bool(cfg.get('mainMenuAutoRotateFavOnly', False))
            chosen = main_menu.activate_random_main_menu_screen(
                mods_d, lib_d, favorites=favs, fav_only=fav_only
            )
            if chosen:
                invalidate_tree_cache()
                with _mm_game_watch_lock:
                    _mm_pending_rotated_name = chosen.get('displayName') or chosen.get('name') or ''
        except Exception as exc:
            print(f'[main_menu] auto-rotate warning: {exc}')

    threading.Thread(target=_worker, daemon=True).start()


@app.route('/api/game/status')
def api_game_status():
    """Возвращает статус запущенного процесса The Sims 4 и версию игры."""
    global _ls_last_game_running, _ls_last_auto_rotate_ts, _ls_pending_rotated_name
    global _mm_last_auto_rotate_ts, _mm_pending_rotated_name
    g_dir = current_game_dir or load_game_dir()
    d_dir = current_saves_dir or load_saves_dir()
    if d_dir:
        # Папка The Sims 4 в Документах — это родительская папка для saves/Mods/Tray
        if os.path.basename(d_dir).lower() in ('saves', 'mods', 'tray'):
            d_dir = os.path.dirname(d_dir)
    res = game_status.get_game_full_status(game_dir=g_dir, docs_dir=d_dir)
    now_running = bool(res.get('isRunning'))
    should_rotate_ls = False
    should_rotate_mm = False
    with _ls_game_watch_lock:
        was_running = _ls_last_game_running
        _ls_last_game_running = now_running
        if was_running and not now_running:
            cfg_now = load_config()
            now_ts = time.time()
            if (now_ts - _ls_last_auto_rotate_ts) > 15.0 and cfg_now.get('loadingScreenAutoRotate'):
                _ls_last_auto_rotate_ts = now_ts
                should_rotate_ls = True
            if (now_ts - _mm_last_auto_rotate_ts) > 15.0 and cfg_now.get('mainMenuAutoRotate'):
                _mm_last_auto_rotate_ts = now_ts
                should_rotate_mm = True
        if _ls_pending_rotated_name:
            res['autoRotatedLoadingScreen'] = _ls_pending_rotated_name
            _ls_pending_rotated_name = None
    with _mm_game_watch_lock:
        if _mm_pending_rotated_name:
            res['autoRotatedMainMenu'] = _mm_pending_rotated_name
            _mm_pending_rotated_name = None
    if should_rotate_ls:
        _trigger_ls_auto_rotate_async()
    if should_rotate_mm:
        _trigger_mm_auto_rotate_async()
    return jsonify(res)


# --- Game Configurations (Default.ini, Camera.ini, VideoCamera.ini) ---

@app.route('/api/game_config/status')
def api_game_config_status():
    """Получение комплексного статуса конфигурационных файлов игры."""
    g_dir = current_game_dir or load_game_dir()
    return jsonify(game_config.get_all_configs_status(g_dir))


@app.route('/api/game_config/get')
def api_game_config_get():
    """Получение содержимого и распарсенных параметров для указанного конфига."""
    ctype = (request.args.get('type') or 'plumbob').strip().lower()
    g_dir = current_game_dir or load_game_dir()
    return jsonify(game_config.get_config_details(g_dir, ctype))


@app.route('/api/game_config/save_custom', methods=['POST'])
def api_game_config_save_custom():
    """Сохранение кастомных настроек конфига в хранилище программы."""
    data = request.get_json(silent=True) or {}
    ctype = (data.get('type') or 'plumbob').strip().lower()
    content = data.get('content') or ''
    parsed_params = data.get('parsedParams')
    ok = game_config.save_custom_config(ctype, content, parsed_params)
    return jsonify({'success': ok})


@app.route('/api/game_config/apply', methods=['POST'])
def api_game_config_apply():
    """Применение кастомных настроек к файлу игры с автоматическим .backup."""
    data = request.get_json(silent=True) or {}
    ctype = (data.get('type') or 'plumbob').strip().lower()
    custom_content = data.get('content')
    g_dir = current_game_dir or load_game_dir()
    ok, msg = game_config.apply_config_to_game(g_dir, ctype, custom_content)
    return jsonify({'success': ok, 'message': msg, 'status': game_config.get_all_configs_status(g_dir)})


@app.route('/api/game_config/apply_all', methods=['POST'])
def api_game_config_apply_all():
    """Применение всех сохраненных пользовательских конфигов в игру (после обновления)."""
    g_dir = current_game_dir or load_game_dir()
    res = game_config.apply_all_configs_to_game(g_dir)
    return jsonify(res)


@app.route('/api/game_config/restore_backup', methods=['POST'])
def api_game_config_restore_backup():
    """Восстановление файла игры из .backup."""
    data = request.get_json(silent=True) or {}
    ctype = (data.get('type') or 'plumbob').strip().lower()
    g_dir = current_game_dir or load_game_dir()
    ok, msg = game_config.restore_backup(g_dir, ctype)
    return jsonify({'success': ok, 'message': msg, 'status': game_config.get_all_configs_status(g_dir)})


@app.route('/api/mods/index/status')
def api_mods_index_status():
    """Получение текущего прогресса индексации модов."""
    return jsonify(indexer.get_state())


@app.route('/api/mods/index/start', methods=['POST'])
def api_mods_index_start():
    """Запуск индексации модов (full=true/false, force=true/false)."""
    data = request.get_json(silent=True) or {}
    full = request.args.get('full') == 'true' or data.get('full', True)
    force = request.args.get('force') == 'true' or data.get('force', False)
    if not os.path.isdir(current_mods_dir):
        return jsonify({'success': False, 'error': 'Папка модов не найдена'}), 404
    if full or force:
        cache_db.clear_tray_cache()
    started = indexer.start_indexing_async(current_mods_dir, full=full, force=force)
    return jsonify({'success': True, 'started': started, 'status': indexer.get_state()})


@app.route('/api/mods/index/check_needed')
def api_mods_index_check_needed():
    """Проверка, требуется ли индексация для текущей папки Mods."""
    full_needed = indexer.check_indexing_needed(current_mods_dir)
    has_changes = False
    if not full_needed:
        has_changes = indexer.check_folders_have_changes(current_mods_dir)
    else:
        has_changes = True
    return jsonify({
        'needed': full_needed,
        'hasChanges': has_changes,
        'modsDir': current_mods_dir,
        'status': indexer.get_state()
    })


@app.route('/api/mods/checker/start', methods=['POST'])
def api_mods_checker_start():
    """Запуск фоновой проверки модов на ошибки, дубликаты, меши и текстуры."""
    if not os.path.isdir(current_mods_dir):
        return jsonify({'success': False, 'error': 'Папка модов не найдена'}), 404
    started = modcheck.start_diagnostics_async(current_mods_dir, game_dir=current_game_dir)
    return jsonify({'success': True, 'started': started, 'status': modcheck.get_state()})


@app.route('/api/mods/checker/status')
def api_mods_checker_status():
    """Получение текущего прогресса проверки модов."""
    return jsonify(modcheck.get_state())


@app.route('/api/mods/checker/cancel', methods=['POST'])
def api_mods_checker_cancel():
    """Отмена текущего сканирования."""
    cancelled = modcheck.cancel_check()
    return jsonify({'success': True, 'cancelled': cancelled, 'status': modcheck.get_state()})


@app.route('/api/mods/checker/results')
def api_mods_checker_results():
    """Получение списка найденных проблем."""
    return jsonify(modcheck.get_results())


@app.route('/api/mods/polyscan/start', methods=['POST'])
def api_mods_polyscan_start():
    """Запуск фонового поиска высокополигональных мешей."""
    if not os.path.isdir(current_mods_dir):
        return jsonify({'success': False, 'error': 'Папка модов не найдена'}), 404
    started = polyscan.poly_scanner.start_scan(current_mods_dir)
    return jsonify({'success': True, 'started': started, 'status': polyscan.poly_scanner.get_status()})


@app.route('/api/mods/polyscan/status')
def api_mods_polyscan_status():
    """Получение прогресса сканирования полигонов."""
    return jsonify(polyscan.poly_scanner.get_status())


@app.route('/api/mods/polyscan/cancel', methods=['POST'])
def api_mods_polyscan_cancel():
    """Отмена сканирования полигонов."""
    polyscan.poly_scanner.cancel()
    return jsonify({'success': True, 'status': polyscan.poly_scanner.get_status()})


@app.route('/api/mods/polyscan/results')
def api_mods_polyscan_results():
    """Получение списка мешей и статистики полигонов."""
    return jsonify(polyscan.poly_scanner.get_results())


@app.route('/api/mods/overrides/start', methods=['POST'])
def api_mods_overrides_start():
    """Запуск фонового поиска дефолтных замен (Overrides / Default Replacements)."""
    if not os.path.isdir(current_mods_dir):
        return jsonify({'success': False, 'error': 'Папка модов не найдена'}), 404
    data = request.get_json(silent=True) or {}
    force = bool(data.get('force'))
    started = overrides.overrides_scanner.start_scan(
        current_mods_dir,
        game_dir=current_game_dir,
        force=force,
    )
    return jsonify({'success': True, 'started': started, 'status': overrides.overrides_scanner.get_status()})


@app.route('/api/mods/overrides/status')
def api_mods_overrides_status():
    """Получение прогресса сканирования дефолтных замен."""
    return jsonify(overrides.overrides_scanner.get_status())


@app.route('/api/mods/overrides/cancel', methods=['POST'])
def api_mods_overrides_cancel():
    """Отмена сканирования дефолтных замен."""
    overrides.overrides_scanner.cancel()
    return jsonify({'success': True, 'status': overrides.overrides_scanner.get_status()})


@app.route('/api/mods/overrides/results')
def api_mods_overrides_results():
    """Получение списка найденных дефолтных замен и конфликтов."""
    return jsonify(overrides.overrides_scanner.get_results())


@app.route('/api/mods/overrides/folder', methods=['POST'])
def api_mods_overrides_set_folder():
    """Сохраняет выбранную пользователем папку Override-замен внутри Mods и пересчитывает статусы."""
    data = request.get_json(silent=True) or {}
    raw = (data.get('folder') or '').strip()
    norm_rel = ''
    if raw:
        if os.path.isabs(raw) and current_mods_dir:
            try:
                raw = os.path.relpath(raw, current_mods_dir)
            except ValueError:
                return jsonify({'success': False, 'error': 'Папка должна находиться внутри папки Mods'}), 400
        norm_rel = raw.replace('\\', '/').strip('/')
        if '..' in norm_rel.split('/'):
            return jsonify({'success': False, 'error': 'Некорректный путь папки'}), 400
        if norm_rel:
            full_target = safe_join(norm_rel)
            if (
                not full_target
                or not os.path.isdir(full_target)
                or os.path.normcase(os.path.abspath(full_target)) == os.path.normcase(os.path.abspath(current_mods_dir))
            ):
                return jsonify({'success': False, 'error': 'Выбранная подпапка не найдена в Mods'}), 400
    save_config(overridesFolder=norm_rel)
    overrides.overrides_scanner.set_custom_overrides_folder(norm_rel, mods_dir=current_mods_dir)
    return jsonify({
        'success': True,
        'overrides_folder': norm_rel,
        'results': overrides.overrides_scanner.get_results(),
    })

@app.route('/api/system/activity')
def api_system_activity():
    """Единый эндпоинт глубокого мониторинга всей фоновой активности и степени загруженности системы."""
    try:
        active_tasks_list = []
        overall_workload = 0

        # 1. Фоновое обновление дерева папок
        global _is_updating_tree
        tree_updating = bool(globals().get('_is_updating_tree', False))
        if tree_updating:
            overall_workload = max(overall_workload, 45)
            active_tasks_list.append({
                'id': 'tree_update',
                'category': 'tree',
                'name': 'Дерево папок',
                'status': 'Сканирование структуры каталогов...',
                'isHeavy': False
            })

        # 2. Фоновый индексатор модов (SQLite кэш)
        idx_state = indexer.get_state() if 'indexer' in globals() and hasattr(indexer, 'get_state') else {}
        idx_running = bool(idx_state.get('running', False))
        idx_pct = round(float(idx_state.get('percent', 0.0)), 1)
        idx_processed = idx_state.get('processed', 0)
        idx_total = idx_state.get('total', 0)
        if idx_running:
            overall_workload = max(overall_workload, 85)
            active_tasks_list.append({
                'id': 'mod_indexer',
                'category': 'indexer',
                'name': 'Индексатор модов',
                'status': f"{idx_processed} из {idx_total} ({idx_pct}%)",
                'processed': idx_processed,
                'total': idx_total,
                'current': idx_state.get('currentFile', '') or idx_state.get('currentFolder', ''),
                'percent': idx_pct,
                'isHeavy': True
            })

        # 3. Фоновая диагностика модов (Checker / Дубликаты / Ошибки)
        chk_state = modcheck.get_state() if 'modcheck' in globals() and hasattr(modcheck, 'get_state') else {}
        chk_running = bool(chk_state.get('running', False))
        chk_pct = round(float(chk_state.get('percent', 0.0)), 1) if chk_state.get('percent') is not None else 0.0
        chk_processed = chk_state.get('processed', 0)
        chk_total = chk_state.get('total', 0)
        chk_phase = chk_state.get('phase', '')
        if chk_running:
            overall_workload = max(overall_workload, 75)
            active_tasks_list.append({
                'id': 'mod_checker',
                'category': 'checker',
                'name': 'Диагностика модов',
                'status': chk_phase or 'Проверка на ошибки и дубликаты...',
                'phase': chk_phase,
                'processed': chk_processed,
                'total': chk_total,
                'current': f"{chk_processed} / {chk_total}",
                'percent': chk_pct,
                'isHeavy': True
            })

        # 4. Фоновая индексация ресурсов игры (The Sims 4 GameIndex)
        game_idx_active = False
        game_idx_name = ''
        game_idx_status_str = ''
        game_idx_pct = 0.0
        game_idx_done = 0
        game_idx_total = 0
        try:
            if 'gameindex' in globals():
                for g_name in ('game', 'mods', 'mods_default'):
                    st = gameindex.state_of(g_name).snapshot()
                    if st.get('running'):
                        game_idx_active = True
                        game_idx_name = g_name
                        done = st.get('done', 0)
                        tot = st.get('total', 0)
                        game_idx_done = done
                        game_idx_total = tot
                        game_idx_pct = round((done / max(1, tot)) * 100, 1) if tot > 0 else 0.0
                        game_idx_status_str = f"{done} из {tot} ({game_idx_pct}%)"
                        overall_workload = max(overall_workload, 80)
                        active_tasks_list.append({
                            'id': f'gameindex_{g_name}',
                            'category': 'gameindex',
                            'scope': g_name,
                            'name': f'Индекс ресурсов ({g_name})',
                            'status': game_idx_status_str,
                            'done': done,
                            'total': tot,
                            'current': st.get('current', ''),
                            'percent': game_idx_pct,
                            'isHeavy': True
                        })
                        break
        except Exception:
            pass

        # 5. Фоновый прогрев и мониторинг Tray (Семьи и Участки)
        tray_hh_updating = False
        tray_lots_updating = False
        try:
            tray_hh_updating = bool(getattr(tray, '_TRAY_IS_UPDATING', False))
            tray_lots_updating = bool(getattr(tray, '_TRAY_LOTS_IS_UPDATING', False))
            if tray_hh_updating:
                overall_workload = max(overall_workload, 50)
                active_tasks_list.append({
                    'id': 'tray_households',
                    'category': 'tray',
                    'name': 'Библиотека: Семьи (Tray)',
                    'status': 'Синхронизация данных семей...',
                    'isHeavy': False
                })
            if tray_lots_updating:
                overall_workload = max(overall_workload, 50)
                active_tasks_list.append({
                    'id': 'tray_lots',
                    'category': 'tray',
                    'name': 'Библиотека: Дома (Tray)',
                    'status': 'Синхронизация данных участков...',
                    'isHeavy': False
                })
        except Exception:
            pass

        # 6. Очередь фонового декодирования миниатюр и изображений
        thumb_pending = 0
        try:
            if 'image_executor' in globals() and hasattr(image_executor, '_work_queue'):
                wq = image_executor._work_queue
                if hasattr(wq, 'qsize'):
                    thumb_pending = wq.qsize()
                elif hasattr(wq, '__len__'):
                    thumb_pending = len(wq)
        except Exception:
            thumb_pending = 0

        # 7. Активные HTTP-запросы к серверу
        with _ACTIVE_HTTP_LOCK:
            active_http = _ACTIVE_HTTP_REQUESTS
            active_endpoints = dict(_ACTIVE_HTTP_BY_ENDPOINT)

        thumb_http_active = active_endpoints.get('thumbnail', 0)
        total_thumb_work = thumb_pending + thumb_http_active
        if total_thumb_work > 0:
            overall_workload = max(overall_workload, min(75, 20 + total_thumb_work * 4))
            active_tasks_list.append({
                'id': 'thumbnails_queue',
                'category': 'thumbnails',
                'name': 'Миниатюры и превью',
                'status': f'{total_thumb_work} в обработке',
                'count': total_thumb_work,
                'isHeavy': False
            })

        # Другие активные запросы (загрузка папки, чтение 3D мешей и т.д.)
        other_http = max(0, active_http - thumb_http_active)
        if other_http > 0:
            overall_workload = max(overall_workload, min(65, 25 + other_http * 8))
            active_tasks_list.append({
                'id': 'server_io',
                'category': 'io',
                'name': 'Обработка запросов данных',
                'status': f'{other_http} активных операций ввода-вывода',
                'count': other_http,
                'isHeavy': False
            })

        # Определение категории главного статуса
        if len(active_tasks_list) == 0:
            overall_workload = 0
            status_key = 'idle'
        elif any(t.get('isHeavy') for t in active_tasks_list):
            status_key = 'heavy'
        else:
            status_key = 'busy'

        return jsonify({
            'success': True,
            'status': status_key,
            'workload': overall_workload,
            'activeTasksCount': len(active_tasks_list),
            'activeTasksList': active_tasks_list,
            'tree': {
                'isUpdating': tree_updating
            },
            'indexer': {
                'running': idx_running,
                'total': idx_state.get('total', 0),
                'processed': idx_state.get('processed', 0),
                'percent': idx_pct,
                'currentFile': idx_state.get('currentFile', '')
            },
            'checker': {
                'running': chk_running,
                'total': chk_state.get('total', 0),
                'processed': chk_state.get('processed', 0),
                'percent': chk_pct,
                'phase': chk_state.get('phase', '')
            },
            'gameindex': {
                'running': game_idx_active,
                'name': game_idx_name,
                'percent': game_idx_pct,
                'done': game_idx_done,
                'total': game_idx_total,
                'status': game_idx_status_str
            },
            'tray': {
                'isUpdatingHouseholds': tray_hh_updating,
                'isUpdatingLots': tray_lots_updating
            },
            'thumbnails': {
                'pending': thumb_pending,
                'activeRequests': thumb_http_active
            },
            'http': {
                'activeRequests': active_http,
                'byEndpoint': active_endpoints
            }
        })
    except Exception as e:
        return jsonify({
            'success': False,
            'status': 'error',
            'workload': 0,
            'activeTasksCount': 0,
            'activeTasksList': [],
            'error': str(e)
        }), 500



_MODCHECK_DELETE_PROGRESS_LOCK = threading.Lock()
_MODCHECK_DELETE_PROGRESS = {
    'active': False,
    'done': 0,
    'total': 0,
    'current_file': '',
    'stage': ''
}


@app.route('/api/mods/checker/delete_progress')
def api_mods_checker_delete_progress():
    """Возвращает текущий прогресс пакетного удаления модов в диагностике."""
    with _MODCHECK_DELETE_PROGRESS_LOCK:
        return jsonify(dict(_MODCHECK_DELETE_PROGRESS))


def _log_checker_delete_history(source, is_batch, target_path='', target_name='', details=None):
    """Записывает удаление из Диагностики модов, Поиска высокополигональных модов или Дефолтных замен в историю."""
    try:
        from ts4 import history
        if source == 'polyscan':
            action_type = 'polyscan_batch_delete' if is_batch else 'polyscan_delete'
            title = 'Массовое удаление (Поиск высокополигональных модов)' if is_batch else 'Удаление (Поиск высокополигональных модов)'
        elif source == 'overrides':
            action_type = 'overrides_batch_delete' if is_batch else 'overrides_delete'
            title = 'Массовое удаление (Поиск Дефолтных замен)' if is_batch else 'Удаление (Поиск Дефолтных замен)'
        else:
            action_type = 'modcheck_batch_delete' if is_batch else 'modcheck_delete'
            title = 'Массовое удаление (Диагностика модов)' if is_batch else 'Удаление (Диагностика модов)'
        full_p = os.path.join(current_mods_dir, target_path) if (current_mods_dir and target_path) else ''
        history.log_action(
            action_type=action_type,
            category='delete',
            title=title,
            target_path=target_path or '',
            target_full_path=full_p,
            target_name=target_name or os.path.basename(target_path or ''),
            details=details or {},
            status='success'
        )
    except Exception as he:
        print(f"[Checker] Warning: Failed to log delete history: {he}")


@app.route('/api/mods/checker/action', methods=['POST'])
def api_mods_checker_action():
    """Выполнение действий над модами (удаление, отключение, удаление из merge пака)."""
    data = request.get_json(silent=True) or {}
    action = data.get('action')
    source = (data.get('source') or 'modcheck').strip().lower()
    rel_path = data.get('file_path') or data.get('rel_path')
    backup_dir = data.get('backup_dir')
    if backup_dir:
        backup_dir = os.path.normpath(backup_dir)
        try:
            abs_mods = os.path.abspath(current_mods_dir)
            abs_backup = os.path.abspath(backup_dir)
            if os.path.commonpath([abs_mods.lower(), abs_backup.lower()]) == abs_mods.lower():
                return jsonify({
                    'success': False,
                    'error': 'Папка для резервной копии не должна находиться внутри папки Mods — иначе моды останутся в игре и будут найдены повторно!'
                }), 400
        except ValueError:
            pass
        try:
            os.makedirs(backup_dir, exist_ok=True)
        except Exception as e:
            return jsonify({'success': False, 'error': f'Не удалось создать папку бэкапа: {e}'}), 400

    if not rel_path and action != 'batch_delete':
        return jsonify({'success': False, 'error': 'Не указан путь к файлу'}), 400

    if action == 'delete_file':
        res = modcheck.delete_mod_file(current_mods_dir, rel_path, backup_dir=backup_dir)
        if res.get('success'):
            try:
                cache_db.sync_mod_files_changed(deleted_rels=[rel_path])
            except Exception:
                pass
            try:
                modinfo.invalidate_package_cache(os.path.join(current_mods_dir, rel_path), rel_path)
            except Exception:
                pass
            try:
                overrides.overrides_scanner.update_toggled_target(rel_path, res['new_rel_path'])
            except Exception:
                pass
            invalidate_tree_cache()
            try:
                polyscan.poly_scanner.remove_deleted_target(rel_path)
            except Exception:
                pass
            try:
                overrides.overrides_scanner.remove_deleted_target(rel_path)
            except Exception:
                pass
            _log_checker_delete_history(
                source,
                is_batch=False,
                target_path=rel_path,
                target_name=os.path.basename(rel_path),
                details={'is_submod': False, 'backed_up': bool(res.get('backed_up')), 'backup_dir': backup_dir or ''}
            )
        return jsonify(res)
    elif action == 'toggle_disable':
        res = modcheck.toggle_disable_mod(current_mods_dir, rel_path)
        if res.get('success') and res.get('new_rel_path'):
            try:
                cache_db.sync_bb_file_renamed(
                    rel_path,
                    res['new_rel_path'],
                    os.path.join(current_mods_dir, res['new_rel_path'])
                )
            except Exception:
                pass
            try:
                modinfo.invalidate_package_cache(os.path.join(current_mods_dir, rel_path), rel_path)
            except Exception:
                pass
            try:
                overrides.overrides_scanner.update_toggled_target(rel_path, res['new_rel_path'])
            except Exception:
                pass
            invalidate_tree_cache()
        return jsonify(res)
    elif action == 'delete_submod':
        submod_name = data.get('submod_name')
        if not submod_name:
            return jsonify({'success': False, 'error': 'Не указано имя подмода'}), 400
        submod_index = data.get('submod_index')
        res = modcheck.delete_submod_from_merge(current_mods_dir, rel_path, submod_name, backup_dir=backup_dir, submod_index=submod_index)
        if res.get('success'):
            try:
                cache_db.sync_mod_files_changed(modified_rels=[rel_path])
            except Exception:
                pass
            try:
                modinfo.invalidate_package_cache(os.path.join(current_mods_dir, rel_path), rel_path)
            except Exception:
                pass
            try:
                overrides.overrides_scanner.update_toggled_target(rel_path, res['new_rel_path'])
            except Exception:
                pass
            invalidate_tree_cache()
            try:
                polyscan.poly_scanner.remove_deleted_target(rel_path, submod_name=submod_name, submod_index=submod_index)
            except Exception:
                pass
            try:
                overrides.overrides_scanner.remove_deleted_target(rel_path, submod_name=submod_name, submod_index=submod_index)
            except Exception:
                pass
            _log_checker_delete_history(
                source,
                is_batch=False,
                target_path=rel_path,
                target_name=f"{submod_name} ({os.path.basename(rel_path)})",
                details={'is_submod': True, 'submod_name': submod_name, 'backed_up': bool(res.get('backed_up')), 'backup_dir': backup_dir or ''}
            )
        return jsonify(res)
    elif action == 'batch_delete':
        items = data.get('items', [])
        deleted_count = 0
        backed_up_count = 0
        errors = []
        # Защита от случайного удаления всего Merge-пака, если в списке удаляется отдельный подмод из него
        submod_packs = {item.get('file_path') for item in items if item.get('is_merged') and item.get('submod_name')}
        filtered_items = []
        for item in items:
            f_path = item.get('file_path')
            is_sub = item.get('is_merged') and item.get('submod_name')
            if not is_sub and f_path in submod_packs:
                continue
            filtered_items.append(item)

        # Сортируем подмоды по убыванию submod_index, чтобы удаление в одном Merge-паке не сдвигало индексы следующих
        def _batch_sort_key(it):
            is_sub = bool(it.get('is_merged') and it.get('submod_name'))
            idx = it.get('submod_index')
            try:
                idx_num = int(idx) if idx is not None else -1
            except (ValueError, TypeError):
                idx_num = -1
            return (0 if is_sub else 1, str(it.get('file_path') or '').lower(), -idx_num)

        filtered_items.sort(key=_batch_sort_key)

        deleted_items = []
        total_items = len(filtered_items)
        with _MODCHECK_DELETE_PROGRESS_LOCK:
            _MODCHECK_DELETE_PROGRESS['active'] = True
            _MODCHECK_DELETE_PROGRESS['done'] = 0
            _MODCHECK_DELETE_PROGRESS['total'] = total_items
            _MODCHECK_DELETE_PROGRESS['current_file'] = ''
            _MODCHECK_DELETE_PROGRESS['stage'] = 'deleting'

        try:
            for idx, item in enumerate(filtered_items):
                f_path = item.get('file_path')
                is_sub = item.get('is_merged') and item.get('submod_name')
                display_name = (
                    f"{item.get('submod_name')} ({os.path.basename(str(f_path or ''))})"
                    if is_sub else os.path.basename(str(f_path or ''))
                )
                with _MODCHECK_DELETE_PROGRESS_LOCK:
                    _MODCHECK_DELETE_PROGRESS['current_file'] = display_name or ''
                if is_sub:
                    r = modcheck.delete_submod_from_merge(
                        current_mods_dir,
                        f_path,
                        item.get('submod_name'),
                        backup_dir=backup_dir,
                        submod_index=item.get('submod_index'),
                        save_snapshot=False,
                        recompute_stats=False,
                        prune_state=False,
                    )
                else:
                    r = modcheck.delete_mod_file(
                        current_mods_dir,
                        f_path,
                        backup_dir=backup_dir,
                        save_snapshot=False,
                        recompute_stats=False,
                        prune_state=False,
                    )
                if r.get('success'):
                    deleted_count += 1
                    deleted_items.append({
                        'file_path': f_path,
                        'is_merged': bool(is_sub),
                        'submod_name': item.get('submod_name') if is_sub else None,
                        'submod_index': item.get('submod_index') if is_sub else None,
                    })
                    if r.get('backed_up'):
                        backed_up_count += 1
                    try:
                        polyscan.poly_scanner.remove_deleted_target(
                            f_path,
                            submod_name=item.get('submod_name') if is_sub else None,
                            submod_index=item.get('submod_index') if is_sub else None,
                        )
                    except Exception:
                        pass
                    try:
                        overrides.overrides_scanner.remove_deleted_target(
                            f_path,
                            submod_name=item.get('submod_name') if is_sub else None,
                            submod_index=item.get('submod_index') if is_sub else None,
                        )
                    except Exception:
                        pass
                else:
                    errors.append(f"{f_path}: {r.get('error')}")
                with _MODCHECK_DELETE_PROGRESS_LOCK:
                    _MODCHECK_DELETE_PROGRESS['done'] = idx + 1
        finally:
            with _MODCHECK_DELETE_PROGRESS_LOCK:
                _MODCHECK_DELETE_PROGRESS['done'] = total_items
                _MODCHECK_DELETE_PROGRESS['current_file'] = ''
                _MODCHECK_DELETE_PROGRESS['stage'] = 'finalizing'
            try:
                if deleted_items:
                    del_rels = [it.get('file_path') for it in deleted_items if it.get('file_path') and not it.get('is_merged')]
                    mod_rels = [it.get('file_path') for it in deleted_items if it.get('file_path') and it.get('is_merged')]
                    try:
                        cache_db.sync_mod_files_changed(deleted_rels=del_rels, modified_rels=mod_rels)
                    except Exception:
                        pass
                    for rp in set(del_rels) | set(mod_rels):
                        try:
                            modinfo.invalidate_package_cache(os.path.join(current_mods_dir, rp), rp)
                        except Exception:
                            pass
                    invalidate_tree_cache()
                    modcheck.prune_deleted_items(current_mods_dir, deleted_items)
                modcheck.save_scan_snapshot()
            except Exception:
                pass
            with _MODCHECK_DELETE_PROGRESS_LOCK:
                _MODCHECK_DELETE_PROGRESS['active'] = False
                _MODCHECK_DELETE_PROGRESS['done'] = total_items
                _MODCHECK_DELETE_PROGRESS['current_file'] = ''
                _MODCHECK_DELETE_PROGRESS['stage'] = ''

        overall_success = deleted_count > 0 or len(filtered_items) == 0
        if deleted_count > 0:
            first_path = deleted_items[0]['file_path'] if deleted_items else ''
            detailed_deleted_items = [
                {
                    'name': it.get('submod_name') or os.path.basename(str(it.get('file_path') or '')),
                    'path': str(it.get('file_path') or ''),
                    'is_submod': bool(it.get('is_merged') and it.get('submod_name')),
                    'pack_name': os.path.basename(str(it.get('file_path') or '')) if (it.get('is_merged') and it.get('submod_name')) else ''
                }
                for it in deleted_items
            ]
            all_names = [x['name'] for x in detailed_deleted_items]
            _log_checker_delete_history(
                source,
                is_batch=True,
                target_path=first_path,
                target_name=f"{deleted_count} шт.",
                details={
                    'deleted_count': deleted_count,
                    'backed_up_count': backed_up_count,
                    'backup_dir': backup_dir or '',
                    'deleted_files': all_names,
                    'deleted_items': detailed_deleted_items
                }
            )
        return jsonify({
            'success': overall_success,
            'deleted_count': deleted_count,
            'deleted_items': deleted_items,
            'backed_up_count': backed_up_count,
            'backup_dir': backup_dir if backed_up_count > 0 else None,
            'errors': errors,
            'error': errors[0] if (not overall_success and errors) else None
        })
    else:
        return jsonify({'success': False, 'error': f'Неизвестное действие: {action}'}), 400


@app.route('/api/mods/checker/check_backup_space', methods=['POST'])
def api_mods_checker_check_backup_space():
    """Проверяет свободное место на диске в папке резервной копии для выбранных модов."""
    data = request.json or {}
    backup_dir = (data.get('backup_dir') or '').strip()
    items = data.get('items') or []
    result = modcheck.check_backup_disk_space(current_mods_dir, backup_dir, items)
    return jsonify(result)


@app.route('/api/mods/checker/export')
def api_mods_checker_export():
    """Экспорт отчета найденных проблем в формате TXT."""
    results = modcheck.get_results()
    issues = results.get('issues', [])
    stats = results.get('stats', {})

    lines = []
    lines.append("=" * 60)
    lines.append("SIMS 4 VIEWER — ОТЧЕТ О ПРОВЕРКЕ МОДОВ (MOD DIAGNOSTICS REPORT)")
    lines.append(f"Дата формирования: {time.strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append(f"Папка Mods: {current_mods_dir}")
    lines.append(f"Проверено файлов: {results.get('total_files', 0)}")
    lines.append(f"Merge паков: {results.get('merged_packages_count', 0)}")
    lines.append(f"Проверено подмодов в Merge: {stats.get('merged_submods_checked', 0)}")
    lines.append(f"Всего проблем: {stats.get('total_issues', 0)}")
    lines.append(f"Модов с дубликатами: {stats.get('duplicates_count', 0)}")
    lines.append(f"Конфликтов ID: {stats.get('conflicts_count', 0)}")
    lines.append(f"Модов без мешей: {stats.get('missing_mesh_count', 0)}")
    lines.append(f"Модов без текстур: {stats.get('missing_tex_count', 0)}")
    lines.append(f"Битых файлов: {stats.get('corrupt_count', 0)}")
    lines.append(f"Не от The Sims 4: {stats.get('non_ts4_count', 0)}")
    lines.append(f"Конфликтов скриптов: {stats.get('script_issue_count', 0)}")
    lines.append(f"Мусорных файлов: {stats.get('garbage_count', 0)}")
    lines.append(f"Всего дефектов элементов: {len(issues)}")
    lines.append("=" * 60)
    lines.append("")

    for idx, iss in enumerate(issues, 1):
        lines.append(f"[{idx}] {iss.get('title', 'Проблема')}")
        lines.append(f"    Тип: {iss.get('type')} ({iss.get('resource_type', '')})")
        lines.append(f"    Файл: {iss.get('file_path')}")
        if iss.get('submod_name'):
            lines.append(f"    Подмод в Merge-паке: {iss.get('submod_name')}")
        lines.append(f"    Детали: {iss.get('details')}")
        if iss.get('missing_key'):
            lines.append(f"    Ключ ресурса: {iss.get('missing_key')}")
        lines.append("-" * 40)

    report_text = "\n".join(lines)
    response = make_response(report_text)
    response.headers['Content-Type'] = 'text/plain; charset=utf-8'
    response.headers['Content-Disposition'] = 'attachment; filename="Sims4Viewer_Mods_Report.txt"'
    return response


DIR_COUNT_CACHE = {}
DIR_DISABLED_CACHE = {}

_tree_lock = threading.Lock()
_MEM_TREE_CACHE = {
    'mods_dir': None,
    'tree_data': None,
    'dir_counts': {},
    'dir_disabled': {},
    'timestamp': 0.0
}
_is_updating_tree = False


def invalidate_tree_cache(mods_dir=None):
    """Сброс кэша дерева в оперативной памяти и в базе SQLite."""
    with _tree_lock:
        _MEM_TREE_CACHE['mods_dir'] = None
        _MEM_TREE_CACHE['tree_data'] = None
        _MEM_TREE_CACHE['dir_counts'] = {}
        _MEM_TREE_CACHE['dir_disabled'] = {}
        _MEM_TREE_CACHE['timestamp'] = 0.0
    DIR_COUNT_CACHE.clear()
    DIR_DISABLED_CACHE.clear()
    try:
        cache_db.clear_tree_cache(mods_dir)
    except Exception:
        pass


def build_tree_data(mods_dir):
    """Полная сборка структуры дерева каталогов и подсчет модов."""
    dir_counts = {}
    dir_disabled = {}
    dir_records = []

    def build(path):
        rel = os.path.relpath(path, mods_dir)
        dir_rel = '' if rel == '.' else rel.replace('\\', '/')
        try:
            mtime = os.stat(path).st_mtime
        except OSError:
            mtime = 0.0

        node = {
            'name': os.path.basename(path) if rel != '.' else 'Mods',
            'relPath': dir_rel,
            'subfolders': [],
            'packageCount': 0,
            'disabledCount': 0,
            'authors': set(),
            'mtime': mtime,
        }

        try:
            with os.scandir(path) as it:
                entries = sorted(it, key=lambda e: e.name)
        except OSError:
            entries = []
        direct_pkg_count = 0
        for entry in entries:
            name = entry.name
            try:
                is_dir = entry.is_dir()
            except OSError:
                continue
            if is_dir:
                if name.startswith('.') or name in ('node_modules', '__pycache__', 'venv', '.git'):
                    continue
                child = build(entry.path)
                node['subfolders'].append(child)
                node['packageCount'] += child['packageCount']
                node['disabledCount'] += child.get('disabledCount', 0)
                node['authors'].update(child['authors'])
                if child.get('mtime', 0) > node['mtime']:
                    node['mtime'] = child['mtime']
            else:
                low_name = name.lower()
                if low_name.endswith(('.package', '.packageoff', '.ts4script', '.ts4scriptoff')):
                    direct_pkg_count += 1
                    node['packageCount'] += 1
                    if low_name.endswith(('.packageoff', '.ts4scriptoff')):
                        node['disabledCount'] += 1
                    node['authors'].add(modinfo.detect_author(dir_rel, name))
                    try:
                        f_mtime = entry.stat().st_mtime
                        if f_mtime > node['mtime']:
                            node['mtime'] = f_mtime
                    except OSError:
                        pass
        node['authors'] = sorted(node['authors'])
        dir_counts[path] = node['packageCount']
        dir_disabled[path] = node['disabledCount']
        dir_records.append((dir_rel, mtime, direct_pkg_count))
        return node

    tree_data = build(mods_dir)
    try:
        cached_dirs = cache_db.get_dir_scan_meta_map()
        if cached_dirs:
            curr_rels = set(r[0] for r in dir_records)
            del_rels = set(cached_dirs.keys()) - curr_rels
            if del_rels:
                cache_db.delete_dir_scan_meta(list(del_rels))
        cache_db.save_dir_scan_meta_batch(dir_records)
    except Exception:
        pass

    return tree_data, dir_counts, dir_disabled


def _bg_update_tree_worker(mods_dir):
    global _is_updating_tree
    try:
        norm_dir = os.path.normcase(os.path.abspath(mods_dir))
        # Если в папках модов не было изменений, не обходим все 30 000+ файлов заново
        if _MEM_TREE_CACHE.get('mods_dir') == norm_dir and _MEM_TREE_CACHE.get('tree_data'):
            if not indexer.check_folders_have_changes(mods_dir):
                with _tree_lock:
                    _MEM_TREE_CACHE['timestamp'] = time.time()
                return
        tree_data, dir_counts, dir_disabled = build_tree_data(mods_dir)
        with _tree_lock:
            if os.path.normcase(os.path.abspath(current_mods_dir)) == norm_dir:
                _MEM_TREE_CACHE['mods_dir'] = norm_dir
                _MEM_TREE_CACHE['tree_data'] = tree_data
                _MEM_TREE_CACHE['dir_counts'] = dir_counts
                _MEM_TREE_CACHE['dir_disabled'] = dir_disabled
                _MEM_TREE_CACHE['timestamp'] = time.time()
                DIR_COUNT_CACHE.update(dir_counts)
                DIR_DISABLED_CACHE.update(dir_disabled)
        cache_db.save_tree_cache(mods_dir, tree_data, dir_counts, dir_disabled)
    except Exception as e:
        print(f"[Tree Cache] Background update error: {e}")
    finally:
        _is_updating_tree = False


def trigger_bg_tree_update(mods_dir):
    global _is_updating_tree
    with _tree_lock:
        if _is_updating_tree:
            return
        _is_updating_tree = True
    t = threading.Thread(target=_bg_update_tree_worker, args=(mods_dir,), daemon=True)
    t.start()


def ensure_tree_cache_loaded():
    """Загрузка дерева в память из SQLite, если память еще пуста."""
    norm_mods_dir = os.path.normcase(os.path.abspath(current_mods_dir))
    with _tree_lock:
        if _MEM_TREE_CACHE.get('mods_dir') == norm_mods_dir and _MEM_TREE_CACHE.get('tree_data'):
            return True
    try:
        cached_db = cache_db.get_tree_cache(current_mods_dir)
        if cached_db and cached_db.get('tree'):
            with _tree_lock:
                _MEM_TREE_CACHE['mods_dir'] = norm_mods_dir
                _MEM_TREE_CACHE['tree_data'] = cached_db['tree']
                _MEM_TREE_CACHE['dir_counts'] = cached_db.get('dir_counts', {})
                _MEM_TREE_CACHE['dir_disabled'] = cached_db.get('dir_disabled', {})
                _MEM_TREE_CACHE['timestamp'] = cached_db.get('updated_at', time.time())
            DIR_COUNT_CACHE.update(_MEM_TREE_CACHE['dir_counts'])
            DIR_DISABLED_CACHE.update(_MEM_TREE_CACHE['dir_disabled'])
            return True
    except Exception:
        pass
    return False


@app.route('/api/tree/check')
def api_tree_check():
    """Быстрая проверка (<1 мс), изменилась ли структура папок в Mods на диске."""
    if not os.path.isdir(current_mods_dir):
        return jsonify({'changed': False}), 200
    try:
        changed = indexer.check_folders_have_changes(current_mods_dir)
        return jsonify({'changed': bool(changed)})
    except Exception:
        return jsonify({'changed': False}), 200


@app.route('/api/tree')
def api_tree():
    if not os.path.isdir(current_mods_dir):
        return jsonify({'error': 'Папка модов не найдена'}), 404

    force_refresh = request.args.get('refresh') in ('1', 'true', 'True') or request.args.get('force') in ('1', 'true', 'True')
    norm_mods_dir = os.path.normcase(os.path.abspath(current_mods_dir))

    tree_data = None
    is_cached = False

    if not force_refresh:
        with _tree_lock:
            if _MEM_TREE_CACHE.get('mods_dir') == norm_mods_dir and _MEM_TREE_CACHE.get('tree_data'):
                if 'mtime' in _MEM_TREE_CACHE['tree_data']:
                    if not indexer.check_folders_have_changes(current_mods_dir):
                        tree_data = copy.deepcopy(_MEM_TREE_CACHE['tree_data'])
                        DIR_COUNT_CACHE.update(_MEM_TREE_CACHE.get('dir_counts', {}))
                        DIR_DISABLED_CACHE.update(_MEM_TREE_CACHE.get('dir_disabled', {}))
                        is_cached = True
                    else:
                        _MEM_TREE_CACHE['mods_dir'] = None
                        _MEM_TREE_CACHE['tree_data'] = None
                else:
                    _MEM_TREE_CACHE['mods_dir'] = None
                    _MEM_TREE_CACHE['tree_data'] = None

        if not tree_data or ('mtime' not in tree_data):
            try:
                cached_db = cache_db.get_tree_cache(current_mods_dir)
                if cached_db and cached_db.get('tree') and ('mtime' in cached_db['tree']):
                    if not indexer.check_folders_have_changes(current_mods_dir):
                        raw = cached_db['tree']
                        counts = cached_db.get('dir_counts', {})
                        disabled = cached_db.get('dir_disabled', {})
                        with _tree_lock:
                            _MEM_TREE_CACHE['mods_dir'] = norm_mods_dir
                            _MEM_TREE_CACHE['tree_data'] = raw
                            _MEM_TREE_CACHE['dir_counts'] = counts
                            _MEM_TREE_CACHE['dir_disabled'] = disabled
                            _MEM_TREE_CACHE['timestamp'] = cached_db.get('updated_at', time.time())
                        DIR_COUNT_CACHE.update(counts)
                        DIR_DISABLED_CACHE.update(disabled)
                        tree_data = copy.deepcopy(raw)
                        is_cached = True
            except Exception:
                pass

    if not tree_data or force_refresh or ('mtime' not in tree_data):
        tree_raw, dir_counts, dir_disabled = build_tree_data(current_mods_dir)
        with _tree_lock:
            _MEM_TREE_CACHE['mods_dir'] = norm_mods_dir
            _MEM_TREE_CACHE['tree_data'] = tree_raw
            _MEM_TREE_CACHE['dir_counts'] = dir_counts
            _MEM_TREE_CACHE['dir_disabled'] = dir_disabled
            _MEM_TREE_CACHE['timestamp'] = time.time()
        DIR_COUNT_CACHE.clear()
        DIR_COUNT_CACHE.update(dir_counts)
        DIR_DISABLED_CACHE.clear()
        DIR_DISABLED_CACHE.update(dir_disabled)
        cache_db.save_tree_cache(current_mods_dir, tree_raw, dir_counts, dir_disabled)
        tree_data = copy.deepcopy(tree_raw)
    elif is_cached:
        # При отдаче из кэша, если кэш старше 90 секунд, фоново проверяем диск
        age = time.time() - _MEM_TREE_CACHE.get('timestamp', 0)
        if age > 90.0:
            trigger_bg_tree_update(current_mods_dir)

    tray_dir = current_tray_dir or load_tray_dir()
    if tray_dir and os.path.isdir(tray_dir):
        hh_count = tray.count_tray_households(tray_dir)
        tray_node = {
            'name': 'Tray',
            'relPath': '__tray__',
            'subfolders': [],
            'packageCount': hh_count,
            'disabledCount': 0,
            'authors': [],
            'isTray': True,
        }
        tree_data['tray'] = tray_node

        lot_count = tray.count_tray_lots(tray_dir)
        tray_lots_node = {
            'name': 'Дома (Tray)',
            'relPath': '__tray_lots__',
            'subfolders': [],
            'packageCount': lot_count,
            'disabledCount': 0,
            'authors': [],
            'isTrayLots': True,
        }
        tree_data['tray_lots'] = tray_lots_node

    saves_dir = current_saves_dir or load_saves_dir()
    if saves_dir and os.path.isdir(saves_dir):
        saves_count = saves.count_save_slots(saves_dir)
        saves_node = {
            'name': 'Сохранения',
            'relPath': '__saves__',
            'subfolders': [],
            'packageCount': saves_count,
            'disabledCount': 0,
            'authors': [],
            'isSaves': True,
        }
        tree_data['saves'] = saves_node

    media_dirs = _get_media_dirs()
    media_count = media.count_media_items(media_dirs)
    tree_data['media'] = {
        'name': 'Медиа (Фото и видео)',
        'relPath': '__media__',
        'subfolders': [],
        'packageCount': media_count,
        'disabledCount': 0,
        'authors': [],
        'isMedia': True,
    }

    return jsonify(tree_data)


@app.route('/api/folder')
def api_folder():
    indexer.notify_user_activity(2.5)
    raw_path = (request.args.get('path') or '').strip().replace('\\', '/')
    clean_path = raw_path.rstrip('/')

    # Специальная обработка папки Сохранения
    if clean_path == '__saves__':
        saves_dir = current_saves_dir or load_saves_dir()
        if not saves_dir or not os.path.isdir(saves_dir):
            return jsonify({'error': 'Папка сохранений не найдена', 'packages': [], 'subfolders': [], 'isSaves': True}), 404
        try:
            saves_list = saves.scan_saves(saves_dir)
            for s in saves_list:
                s['isSaves'] = True
                s['is_saves'] = True
                s['relPath'] = s.get('relPath') or f"__saves__/{s.get('slotBase')}"
                s['name'] = s.get('saveTitle') or s.get('slotBase')
            return jsonify({
                'relPath': '__saves__',
                'subfolders': [],
                'packages': saves_list,
                'isSaves': True
            })
        except Exception as e:
            logger.error(f"Error scanning saves: {e}", exc_info=True)
            return jsonify({'error': f'Ошибка сканирования сохранений: {str(e)}', 'packages': [], 'subfolders': [], 'isSaves': True}), 500

    # Специальная обработка папки Медиа (Снимки экрана и Записанные видеоролики)
    if clean_path == '__media__':
        try:
            media_dirs = _get_media_dirs()
            items = media.scan_media(media_dirs)
            try:
                favs = cache_db.get_tray_favorites() or {}
            except Exception:
                favs = {}
            for item in items:
                rp = item.get('relPath')
                item['isFavorite'] = bool(rp and rp in favs)
            return jsonify({
                'relPath': '__media__',
                'subfolders': [],
                'packages': items,
                'isMedia': True,
                'mediaDirs': {
                    'screenshots': media_dirs.get('screenshotsDir', ''),
                    'videos': media_dirs.get('videosDir', ''),
                    'root': media_dirs.get('root', ''),
                },
                'customFolders': media_dirs.get('customDirs', []),
            })
        except Exception as e:
            logger.error(f"Error scanning media: {e}", exc_info=True)
            return jsonify({'error': f'Ошибка сканирования медиа: {str(e)}', 'packages': [], 'subfolders': [], 'isMedia': True}), 500

    # Специальная обработка папки Семьи (Tray)
    if clean_path == '__tray__':
        tray_dir = current_tray_dir or load_tray_dir()
        if not tray_dir or not os.path.isdir(tray_dir):
            return jsonify({'error': 'Папка Tray не найдена'}), 404
        tray.start_tray_watcher(tray_dir, current_mods_dir)

        req_version = request.args.get('version')
        status = tray.get_tray_cache_status(tray_dir)
        if req_version is not None and str(status['version']) == str(req_version) and status['isCached'] and not status['isUpdating']:
            return jsonify({'relPath': '__tray__', 'notModified': True, 'cacheVersion': status['version']})

        packages = tray.get_all_tray_households(tray_dir, current_mods_dir)
        subfolders = []
        try:
            with os.scandir(tray_dir) as entries:
                dir_entries = [e for e in entries if e.is_dir()]
            for d_entry in sorted(dir_entries, key=lambda e: e.name.lower()):
                hh_summary = tray.get_household_summary(d_entry.path, f'__tray__/{d_entry.name}', current_mods_dir)
                subfolders.append({
                    'name': d_entry.name,
                    'relPath': f'__tray__/{d_entry.name}',
                    'packageCount': 1 if hh_summary else 0,
                    'disabledCount': 0,
                    'isHousehold': bool(hh_summary)
                })
        except OSError:
            pass
        status = tray.get_tray_cache_status(tray_dir)
        favorites = list(cache_db.get_tray_favorites())
        return jsonify({'relPath': '__tray__', 'subfolders': subfolders, 'packages': packages, 'favorites': favorites, 'cacheVersion': status['version']})

    # Специальная обработка папки Дома (Tray)
    if clean_path == '__tray_lots__':
        tray_dir = current_tray_dir or load_tray_dir()
        if not tray_dir or not os.path.isdir(tray_dir):
            return jsonify({'error': 'Папка Tray не найдена'}), 404
        tray.start_tray_watcher(tray_dir, current_mods_dir)

        req_version = request.args.get('version')
        status = tray.get_tray_lots_cache_status(tray_dir)
        if req_version is not None and str(status['version']) == str(req_version) and status['isCached'] and not status['isUpdating']:
            return jsonify({'relPath': '__tray_lots__', 'notModified': True, 'cacheVersion': status['version']})

        packages = tray.get_all_tray_lots(tray_dir, current_mods_dir)
        status = tray.get_tray_lots_cache_status(tray_dir)
        favorites = list(cache_db.get_tray_favorites())
        return jsonify({'relPath': '__tray_lots__', 'subfolders': [], 'packages': packages, 'favorites': favorites, 'cacheVersion': status['version']})

    target = safe_join(clean_path)
    if not target:
        return jsonify({'error': 'Недопустимый путь'}), 403
    if not os.path.isdir(target):
        return jsonify({'error': 'Папка не найдена'}), 404
    packages = []
    subfolders = []
    ensure_tree_cache_loaded()
    try:
        items = sorted(os.listdir(target))
    except OSError as exc:
        return jsonify({'error': str(exc)}), 500
    for item in items:
        full = os.path.join(target, item)
        rel = rel_of(full)
        if os.path.isdir(full):
            hh_summary = tray.get_household_summary(full, rel, current_mods_dir)
            if hh_summary:
                packages.append(hh_summary)

            if full in DIR_COUNT_CACHE and full in DIR_DISABLED_CACHE:
                count = DIR_COUNT_CACHE[full]
                disabled_count = DIR_DISABLED_CACHE[full]
            else:
                count = 0
                disabled_count = 0
                for _, _, files in os.walk(full):
                    for f in files:
                        low = f.lower()
                        if low.endswith(('.package', '.packageoff', '.ts4script', '.ts4scriptoff')):
                            count += 1
                            if low.endswith(('.packageoff', '.ts4scriptoff')):
                                disabled_count += 1
                DIR_COUNT_CACHE[full] = count
                DIR_DISABLED_CACHE[full] = disabled_count
                
            subfolders.append({'name': item, 'relPath': rel,
                               'packageCount': count, 'disabledCount': disabled_count,
                               'isHousehold': bool(hh_summary)})

    # Если сама текущая папка является сохраненной семьей (но не корень Tray и не корень Mods)
    tray_root = current_tray_dir or load_tray_dir()
    is_tray_root = bool(tray_root and os.path.normpath(target) == os.path.normpath(tray_root))
    if not is_tray_root and os.path.normpath(target) != os.path.normpath(current_mods_dir):
        curr_hh = tray.get_household_summary(target, clean_path, current_mods_dir)
        if curr_hh and not any(p.get('isHousehold') and p.get('relPath') == curr_hh['relPath'] for p in packages):
            packages.append(curr_hh)

    # Fast incremental scan using persistent SQLite cache
    base_dir = current_mods_dir
    if DEFAULT_MODS_DIR and os.path.normcase(target).startswith(os.path.normcase(os.path.abspath(DEFAULT_MODS_DIR))):
        base_dir = DEFAULT_MODS_DIR
    packages_scanned = cache_db.scan_folder_incrementally(target, base_dir, modinfo.quick_summary)
    packages.extend(packages_scanned)

    # Прикрепляем уже известные флаги отсутствующих текстур (из SQLite/RAM-кэша или Диагностики)
    try:
        mt_lookup = []
        for p in packages:
            if not isinstance(p, dict) or p.get('isHousehold') or p.get('isLot') or p.get('isRoom') or p.get('isScript'):
                continue
            rp = (p.get('relPath') or '').strip()
            if rp:
                mt_lookup.append((rp, float(p.get('mtime') or 0.0), int(p.get('size') or 0)))
        cached_mt = cache_db.get_missing_tex_cache_batch(mt_lookup) if mt_lookup else {}
        mc_files, _ = modcheck.get_missing_texture_sets()
        for p in packages:
            if not isinstance(p, dict) or p.get('isHousehold') or p.get('isLot') or p.get('isRoom') or p.get('isScript'):
                continue
            norm_rp = (p.get('relPath') or '').replace('\\', '/').strip().lower()
            if not norm_rp:
                continue
            if norm_rp in mc_files:
                p['hasMissingTexture'] = True
            elif norm_rp in cached_mt:
                p['hasMissingTexture'] = bool(cached_mt[norm_rp])
    except Exception:
        pass

    return jsonify({'relPath': clean_path, 'subfolders': subfolders,
                    'packages': packages})


@app.route('/api/folder/missing_textures', methods=['POST'])
def api_folder_missing_textures():
    """Пакетно проверяет одиночные моды на отсутствие Diffuse-текстуры (с кэшированием в SQLite)."""
    data = request.get_json(silent=True) or {}
    raw_paths = data.get('paths') or []
    if not isinstance(raw_paths, list):
        return jsonify({'success': False, 'error': 'Invalid paths'}), 400

    seen_norm = set()
    entries = []  # (norm_rel, full_path, mtime, size)
    for raw in raw_paths[:450]:
        norm_rel = str(raw or '').replace('\\', '/').strip('/')
        if not norm_rel:
            continue
        key_low = norm_rel.lower()
        if key_low in seen_norm:
            continue
        if not key_low.endswith(('.package', '.packageoff')):
            continue
        full = safe_join(norm_rel)
        if not full or not os.path.isfile(full):
            continue
        try:
            st = os.stat(full)
        except OSError:
            continue
        seen_norm.add(key_low)
        entries.append((key_low, norm_rel, full, float(st.st_mtime), int(st.st_size)))

    if not entries:
        return jsonify({'success': True, 'missing': [], 'checked': 0})

    cached_mt = cache_db.get_missing_tex_cache_batch([(e[0], e[3], e[4]) for e in entries])
    mc_files, _ = modcheck.get_missing_texture_sets()

    missing_out = []
    to_check = []
    for key_low, norm_rel, full, mtime, size in entries:
        if key_low in mc_files:
            missing_out.append(norm_rel)
        elif key_low in cached_mt:
            if cached_mt[key_low]:
                missing_out.append(norm_rel)
        else:
            to_check.append((key_low, norm_rel, full, mtime, size))

    if to_check:
        now_ts = time.time()
        db_rows = []
        workers = min(4, len(to_check))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            fut_map = {
                pool.submit(modinfo.check_package_missing_texture, item[2]): item
                for item in to_check
            }
            for fut, item in fut_map.items():
                key_low, norm_rel, _, mtime, size = item
                is_miss = False
                try:
                    is_miss = bool(fut.result())
                except Exception:
                    is_miss = False
                if is_miss:
                    missing_out.append(norm_rel)
                db_rows.append((key_low, mtime, size, 1 if is_miss else 0, now_ts))
        if db_rows:
            cache_db.set_missing_tex_cache_batch(db_rows)

    return jsonify({'success': True, 'missing': missing_out, 'checked': len(to_check)})


@app.route('/api/tray/household')
def api_tray_household():
    raw_path = (request.args.get('path') or '').strip().replace('\\', '/')
    clean_path = raw_path.rstrip('/')
    fast = request.args.get('fast') in ('1', 'true', 'yes')
    refresh = request.args.get('refresh') in ('1', 'true', 'yes')

    if clean_path == '__tray__':
        tray_dir = current_tray_dir or load_tray_dir()
        if not tray_dir or not os.path.isdir(tray_dir):
            return jsonify({'error': 'Папка Tray не найдена'}), 404
        households = tray.get_all_tray_households(tray_dir, current_mods_dir, force_refresh=refresh)
        if households:
            first_inst = households[0]['householdIdHex']
            data = tray.get_household_full_data(tray_dir, current_mods_dir, instance_hex=first_inst, skip_cc=fast, force_refresh=refresh)
            if data:
                data['relPath'] = f"__tray__/{first_inst}"
                return jsonify(data)
        return jsonify({'error': 'В папке Tray не найдено семей'}), 404

    elif clean_path.startswith('__tray__/'):
        inst = clean_path[len('__tray__/'):].strip('/').lower().split('.')[0]
        if '!' in inst:
            inst = inst.split('!')[-1]
        tray_dir = current_tray_dir or load_tray_dir()
        if not tray_dir or not os.path.isdir(tray_dir):
            return jsonify({'error': 'Папка Tray не найдена'}), 404
        if not inst:
            households = tray.get_all_tray_households(tray_dir, current_mods_dir, force_refresh=refresh)
            if households:
                inst = households[0]['householdIdHex']
        data = tray.get_household_full_data(tray_dir, current_mods_dir, instance_hex=inst, skip_cc=fast, force_refresh=refresh)
        if not data:
            return jsonify({'error': 'Не удалось прочитать данные семьи'}), 400
        data['relPath'] = clean_path
        return jsonify(data)

    target = safe_join(clean_path)
    if not target or not os.path.isdir(target):
        return jsonify({'error': 'Папка семьи не найдена'}), 404
    data = tray.get_household_full_data(target, current_mods_dir, skip_cc=fast, force_refresh=refresh)
    if not data:
        return jsonify({'error': 'Не удалось прочитать данные семьи'}), 400
    data['relPath'] = clean_path
    return jsonify(data)


@app.route('/api/tray/household_progress')
def api_tray_household_progress():
    raw_path = (request.args.get('path') or '').strip().replace('\\', '/')
    clean_path = raw_path.rstrip('/')
    inst = None
    if clean_path.startswith('__tray__/'):
        inst = clean_path[len('__tray__/'):].strip('/').lower().split('.')[0]
        if '!' in inst:
            inst = inst.split('!')[-1]
    progress = tray.get_household_load_progress(inst or clean_path)
    return jsonify(progress)


@app.route('/api/tray/lot_progress')
def api_tray_lot_progress():
    raw_path = (request.args.get('path') or '').strip().replace('\\', '/')
    clean_path = raw_path.rstrip('/')
    inst = None
    if clean_path.startswith('__tray_lots__/'):
        inst = clean_path[len('__tray_lots__/'):].strip('/').lower().split('.')[0]
        if '!' in inst:
            inst = inst.split('!')[-1]
    progress = tray.get_lot_load_progress(inst or clean_path)
    return jsonify(progress)


@app.route('/api/tray/lot')
def api_tray_lot():
    raw_path = (request.args.get('path') or '').strip().replace('\\', '/')
    clean_path = raw_path.rstrip('/')
    fast = request.args.get('fast') in ('1', 'true', 'yes')

    if clean_path == '__tray_lots__':
        tray_dir = current_tray_dir or load_tray_dir()
        if not tray_dir or not os.path.isdir(tray_dir):
            return jsonify({'error': 'Папка Tray не найдена'}), 404
        lots = tray.get_all_tray_lots(tray_dir, current_mods_dir)
        if lots:
            first_inst = lots[0]['lotIdHex']
            data = tray.get_lot_full_data(tray_dir, current_mods_dir, instance_hex=first_inst, skip_cc=fast)
            if data:
                data['relPath'] = f"__tray_lots__/{first_inst}"
                return jsonify(data)
        return jsonify({'error': 'В папке Tray не найдено участков'}), 404

    elif clean_path.startswith('__tray_lots__/'):
        inst = clean_path[len('__tray_lots__/'):].strip('/').lower().split('.')[0]
        if '!' in inst:
            inst = inst.split('!')[-1]
        tray_dir = current_tray_dir or load_tray_dir()
        if not tray_dir or not os.path.isdir(tray_dir):
            return jsonify({'error': 'Папка Tray не найдена'}), 404
        if not inst:
            lots = tray.get_all_tray_lots(tray_dir, current_mods_dir)
            if lots:
                inst = lots[0]['lotIdHex']
        data = tray.get_lot_full_data(tray_dir, current_mods_dir, instance_hex=inst, skip_cc=fast)
        if not data:
            return jsonify({'error': 'Не удалось прочитать данные участка'}), 400
        data['relPath'] = clean_path
        return jsonify(data)

    target = safe_join(clean_path)
    if not target or not os.path.isdir(target):
        return jsonify({'error': 'Папка участка не найдена'}), 404
    data = tray.get_lot_full_data(target, current_mods_dir, skip_cc=fast)
    if not data:
        return jsonify({'error': 'Не удалось прочитать данные участка'}), 400
    data['relPath'] = clean_path
    return jsonify(data)



@app.route('/api/tray/status')
def api_tray_status():
    tray_dir = current_tray_dir or load_tray_dir()
    if not tray_dir or not os.path.isdir(tray_dir):
        return jsonify({'error': 'Папка Tray не найдена', 'isCached': False, 'version': 0, 'count': 0, 'isUpdating': False}), 404
    tray.start_tray_watcher(tray_dir, current_mods_dir)
    return jsonify(tray.get_tray_cache_status(tray_dir))


@app.route('/api/tray/lot_status')
def api_tray_lot_status():
    tray_dir = current_tray_dir or load_tray_dir()
    if not tray_dir or not os.path.isdir(tray_dir):
        return jsonify({'error': 'Папка Tray не найдена', 'isCached': False, 'version': 0, 'count': 0, 'isUpdating': False}), 404
    tray.start_tray_watcher(tray_dir, current_mods_dir)
    return jsonify(tray.get_tray_lots_cache_status(tray_dir))


@app.route('/api/tray/image')
def api_tray_image():
    rel_path = (request.args.get('path') or '').strip().replace('\\', '/')
    file_param = (request.args.get('file') or '').strip()
    target = None
    is_tray = rel_path.startswith('__tray__') or rel_path.startswith('__tray_lots__')
    if not is_tray:
        target = safe_join(rel_path)

    tray_root = current_tray_dir or load_tray_dir()

    # Если прямо передан файл (например, имя .bpi или .rmi файла)
    if file_param and tray_root and os.path.isdir(tray_root):
        clean_file = os.path.basename(file_param)
        candidate = os.path.normpath(os.path.join(tray_root, clean_file))
        if os.path.isfile(candidate):
            target = candidate

    # Если путь вида __tray_lots__/<instance_hex> или __tray_lots__/<filename>
    if (not target or not os.path.exists(target)) and (rel_path.startswith('__tray_lots__/') or rel_path == '__tray_lots__'):
        if tray_root and os.path.isdir(tray_root):
            sub = rel_path[len('__tray_lots__/'):].strip('/') if rel_path.startswith('__tray_lots__/') else ''
            direct_file = os.path.join(tray_root, sub) if sub else None
            if direct_file and os.path.isfile(direct_file):
                target = direct_file
            else:
                clean_sub = sub.split('!')[1].split('.')[0] if '!' in sub else sub.split('.')[0]
                files_info = tray.find_lot_in_dir(tray_root, instance_hex=clean_sub)
                if files_info:
                    target_file = None
                    if file_param:
                        clean_fp = os.path.basename(file_param).lower()
                        for f in (files_info.get('bpi', []) + files_info.get('rmi', [])):
                            if clean_fp in os.path.basename(f).lower():
                                target_file = f
                                break
                    if not target_file:
                        if files_info.get('bpi'):
                            target_file = files_info['bpi'][0]
                        elif files_info.get('rmi'):
                            target_file = files_info['rmi'][0]
                    if target_file and os.path.isfile(target_file):
                        target = target_file

    # Если путь вида __tray__/<instance_hex> или __tray__/<filename>, ищем файл семьи в папке Tray
    if (not target or not os.path.exists(target)) and (rel_path.startswith('__tray__/') or rel_path == '__tray__'):
        if tray_root and os.path.isdir(tray_root):
            sub = rel_path[len('__tray__/'):].strip('/') if rel_path.startswith('__tray__/') else ''
            direct_file = os.path.join(tray_root, sub) if sub else None
            if direct_file and os.path.isfile(direct_file):
                target = direct_file
            else:
                img_type = request.args.get('type', 'hhi').lower()
                sim_id = (request.args.get('sim_id') or '').lower().replace('0x', '')
                clean_sub = sub.split('!')[1].split('.')[0] if '!' in sub else sub.split('.')[0]
                files_info = tray.find_household_in_dir(tray_root, instance_hex=clean_sub)
                if files_info:
                    target_file = None
                    if sim_id:
                        for sgi in files_info.get('sgi', []):
                            if sim_id in os.path.basename(sgi).lower():
                                target_file = sgi
                                break
                    elif img_type == 'sgi' and files_info.get('sgi'):
                        target_file = files_info['sgi'][0]
                    elif files_info.get('hhi'):
                        target_file = files_info['hhi'][0]
                    if target_file and os.path.isfile(target_file):
                        target = target_file

    if not target or not os.path.exists(target):
        return jsonify({'error': 'Файл или папка не найдены'}), 404

    if os.path.isdir(target):
        img_type = request.args.get('type', 'hhi').lower()
        sim_id = (request.args.get('sim_id') or '').lower().replace('0x', '')
        inst = (request.args.get('inst') or '').lower().replace('0x', '')
        target_file = None

        # Проверяем как лот
        lot_info = tray.find_lot_in_dir(target, instance_hex=inst)
        if lot_info:
            if file_param:
                clean_fp = os.path.basename(file_param).lower()
                for f in (lot_info.get('bpi', []) + lot_info.get('rmi', [])):
                    if clean_fp in os.path.basename(f).lower():
                        target_file = f
                        break
            if not target_file:
                if lot_info.get('bpi'):
                    target_file = lot_info['bpi'][0]
                elif lot_info.get('rmi'):
                    target_file = lot_info['rmi'][0]

        # Проверяем как семью если не лот
        if not target_file:
            files_info = tray.find_household_in_dir(target, instance_hex=inst)
            if files_info:
                if sim_id:
                    for sgi in files_info['sgi']:
                        if sim_id in os.path.basename(sgi).lower():
                            target_file = sgi
                            break
                elif img_type == 'sgi' and files_info['sgi']:
                    target_file = files_info['sgi'][0]
                elif files_info['hhi']:
                    target_file = files_info['hhi'][0]

        if not target_file or not os.path.isfile(target_file):
            return jsonify({'error': 'Изображение не найдено'}), 404
        target = target_file

    cached_file = tray.get_cached_tray_image(target)
    if not cached_file or not os.path.isfile(cached_file):
        return jsonify({'error': 'Не удалось расшифровать изображение'}), 500

    try:
        cmtime = int(os.path.getmtime(cached_file))
    except OSError:
        cmtime = 0
    h = hashlib.md5(target.encode('utf-8', 'ignore')).hexdigest()[:16]
    ext = os.path.splitext(cached_file)[1].lower().lstrip('.') or 'jpg'
    etag_val = f"tray_v5_{h}_{cmtime}_{ext}"
    etag = f'W/"{etag_val}"'
    if_none = request.headers.get('If-None-Match', '')
    if if_none and (if_none == etag or if_none.strip('W/"') == etag_val):
        return Response(status=304)

    try:
        with open(cached_file, 'rb') as f:
            img_data = f.read()
    except Exception:
        return jsonify({'error': 'Не удалось прочитать кэшированное изображение'}), 500

    if img_data[:4] == b'RIFF' and img_data[8:12] == b'WEBP':
        mime = 'image/webp'
    elif img_data.startswith(b'\x89PNG\r\n\x1a\n'):
        mime = 'image/png'
    else:
        mime = 'image/jpeg'

    resp = Response(img_data, mimetype=mime)
    resp.headers['Cache-Control'] = 'no-cache'
    resp.headers['ETag'] = etag
    return resp


def _resolve_tray_request(data, id_keys=('instanceHex', 'householdIdHex', 'lotIdHex'), allow_lots=False, not_found_msg='Папка не найдена'):
    """Общий разбор path и instanceHex для маршрутов Tray (семьи / участки)."""
    raw_path = data.get('path')
    if isinstance(raw_path, dict):
        raw_path = raw_path.get('relPath') or raw_path.get('path') or ''
    raw_path = (raw_path or '').strip().replace('\\', '/')
    inst = ''
    for k in id_keys:
        val = data.get(k)
        if val:
            if isinstance(val, dict):
                inst = val.get('householdIdHex') or val.get('lotIdHex') or val.get('instanceHex') or ''
            else:
                inst = val
            break
    inst = str(inst).strip().lower()

    clean_path = raw_path.rstrip('/')
    is_lots_prefix = allow_lots and clean_path.startswith('__tray_lots__')
    is_tray_prefix = clean_path.startswith('__tray__')
    if is_lots_prefix or is_tray_prefix:
        target_dir = current_tray_dir or load_tray_dir()
        if not target_dir or not os.path.isdir(target_dir):
            return None, inst, (jsonify({'success': False, 'error': 'Папка Tray не найдена'}), 404)
        prefix = '__tray_lots__/' if is_lots_prefix else '__tray__/'
        if not inst and clean_path.startswith(prefix):
            inst = clean_path[len(prefix):].strip('/').lower().split('.')[0]
            if '!' in inst:
                inst = inst.split('!')[-1]
    else:
        target_dir = safe_join(clean_path) if clean_path else (current_tray_dir or load_tray_dir())
        if not target_dir or not os.path.isdir(target_dir):
            return None, inst, (jsonify({'success': False, 'error': not_found_msg}), 404)
    return target_dir, inst, None


@app.route('/api/tray/household_files', methods=['GET', 'POST'])
def api_tray_household_files():
    if request.method == 'POST':
        data = request.get_json(silent=True) or {}
        raw_path = data.get('path')
        if isinstance(raw_path, dict):
            raw_path = raw_path.get('relPath') or raw_path.get('path') or ''
        raw_path = (raw_path or '').strip().replace('\\', '/')
        inst = data.get('instanceHex') or ''
        if isinstance(inst, dict):
            inst = inst.get('householdIdHex') or inst.get('instanceHex') or ''
        inst = str(inst).strip().lower()
    else:
        raw_path = (request.args.get('path') or '').strip().replace('\\', '/')
        inst = (request.args.get('instance') or request.args.get('instanceHex') or '').strip().lower()

    clean_path = raw_path.rstrip('/')
    if clean_path.startswith('__tray__'):
        household_dir = current_tray_dir or load_tray_dir()
        if not household_dir or not os.path.isdir(household_dir):
            return jsonify({'success': False, 'error': 'Папка Tray не найдена'}), 404
        if not inst and clean_path.startswith('__tray__/'):
            inst = clean_path[len('__tray__/'):].strip('/').lower().split('.')[0]
            if '!' in inst:
                inst = inst.split('!')[-1]
    else:
        household_dir = safe_join(clean_path) if clean_path else (current_tray_dir or load_tray_dir())
        if not household_dir or not os.path.isdir(household_dir):
            return jsonify({'success': False, 'error': 'Папка семьи не найдена'}), 404

    exact_files = tray.get_household_exact_files(household_dir, instance_hex=inst)
    tray_files_info = []
    total_tray_size = 0
    for fp in exact_files:
        sz = os.path.getsize(fp) if os.path.exists(fp) else 0
        total_tray_size += sz
        sz_fmt = f"{(sz / (1024 * 1024)):.2f} MB" if sz >= 1024 * 1024 else f"{max(1, sz // 1024)} KB"
        tray_files_info.append({
            'filename': os.path.basename(fp),
            'fullPath': fp,
            'size': sz,
            'sizeFormatted': sz_fmt
        })

    cc_mods = tray.get_household_cc_mods(household_dir, mods_dir=current_mods_dir, instance_hex=inst)
    total_mods_size = sum(m.get('sizeBytes', 0) for m in cc_mods)

    # Resolve household name and creator
    household_name = 'Household'
    household_creator = ''
    hh_data = tray.get_household_full_data(household_dir, mods_dir=current_mods_dir, instance_hex=inst)
    if hh_data:
        if hh_data.get('name'):
            household_name = hh_data['name']
        household_creator = hh_data.get('creator') or ''

    return jsonify({
        'success': True,
        'name': household_name,
        'creator': household_creator,
        'householdIdHex': inst or (hh_data.get('householdIdHex') if hh_data else ''),
        'trayFiles': tray_files_info,
        'totalTraySize': total_tray_size,
        'totalTraySizeFormatted': f"{(total_tray_size / (1024 * 1024)):.2f} MB" if total_tray_size >= 1024 * 1024 else f"{max(1, total_tray_size // 1024)} KB",
        'mods': cc_mods,
        'totalModsSize': total_mods_size,
        'totalModsSizeFormatted': f"{(total_mods_size / (1024 * 1024)):.2f} MB" if total_mods_size >= 1024 * 1024 else f"{max(1, total_mods_size // 1024)} KB"
    })


def make_household_export_filename(creator, name, inst_id):
    """
    Формирует имя архива семьи по схеме: Household_Автор_НазваниеСемьи_id.zip
    """
    clean_creator = re.sub(r'[\\/:*?"<>|\s]+', '_', (creator or 'Unknown').strip()).strip('_') or 'Unknown'
    clean_name = re.sub(r'[\\/:*?"<>|\s]+', '_', (name or 'Household').strip()).strip('_') or 'Household'
    clean_id = re.sub(r'[\\/:*?"<>|\s]+', '_', str(inst_id or '').strip()).strip('_')
    if clean_id:
        return f"Household_{clean_creator}_{clean_name}_{clean_id}.zip"
    return f"Household_{clean_creator}_{clean_name}.zip"


@app.route('/api/tray/save_zip', methods=['POST'])
def api_tray_save_zip():
    data = request.get_json(silent=True) or {}
    include_mods = bool(data.get('includeMods', False))
    selected_mods = data.get('selectedMods')
    extract_merged_mods = bool(data.get('extractMergedMods', False))
    save_path = (data.get('savePath') or data.get('save_path') or '').strip()

    household_dir, inst, err_resp = _resolve_tray_request(data, id_keys=('instanceHex',), allow_lots=False, not_found_msg='Папка семьи не найдена')
    if err_resp:
        return err_resp

    hh_data = tray.get_household_full_data(household_dir, mods_dir=current_mods_dir, instance_hex=inst)
    hh_name = (hh_data.get('name') if hh_data else None) or inst or 'Household'
    hh_creator = (hh_data.get('creator') if hh_data else '') or ''
    default_zip_name = make_household_export_filename(hh_creator, hh_name, inst or (hh_data.get('householdIdHex') if hh_data else ''))

    if not save_path:
        save_path = ask_save_filename_dialog(
            title="Сохранить семью как",
            initialdir=os.path.expanduser('~\\Desktop'),
            initialfile=default_zip_name,
            defaultextension=".zip",
            filetypes=[("ZIP Archive", "*.zip"), ("All Files", "*.*")]
        )
        if not save_path:
            return jsonify({'success': False, 'canceled': True})

    res = tray.export_household_zip(
        household_dir=household_dir,
        mods_dir=current_mods_dir,
        instance_hex=inst,
        out_zip_path=save_path,
        include_mods=include_mods,
        selected_mod_paths=selected_mods,
        extract_merged_mods=extract_merged_mods
    )
    return jsonify(res)


@app.route('/api/tray/save_zip_stream', methods=['POST'])
def api_tray_save_zip_stream():
    data = request.get_json(silent=True) or {}
    include_mods = bool(data.get('includeMods', False))
    selected_mods = data.get('selectedMods')
    extract_merged_mods = bool(data.get('extractMergedMods', False))
    save_path = (data.get('savePath') or data.get('save_path') or '').strip()

    household_dir, inst, err_resp = _resolve_tray_request(data, id_keys=('instanceHex',), allow_lots=False, not_found_msg='Папка семьи не найдена')
    if err_resp:
        return err_resp

    hh_data = tray.get_household_full_data(household_dir, mods_dir=current_mods_dir, instance_hex=inst)
    hh_name = (hh_data.get('name') if hh_data else None) or inst or 'Household'
    hh_creator = (hh_data.get('creator') if hh_data else '') or ''
    default_zip_name = make_household_export_filename(hh_creator, hh_name, inst or (hh_data.get('householdIdHex') if hh_data else ''))

    if not save_path:
        save_path = ask_save_filename_dialog(
            title="Сохранить семью с модами как",
            initialdir=os.path.expanduser('~\\Desktop'),
            initialfile=default_zip_name,
            defaultextension=".zip",
            filetypes=[("ZIP Archive", "*.zip"), ("All Files", "*.*")]
        )
        if not save_path:
            return jsonify({'success': False, 'canceled': True})

    def generate():
        event_queue = queue.Queue()

        def on_progress(pdata):
            event_queue.put({'type': 'progress', **pdata})

        def worker():
            try:
                res = tray.export_household_zip(
                    household_dir=household_dir,
                    mods_dir=current_mods_dir,
                    instance_hex=inst,
                    out_zip_path=save_path,
                    include_mods=include_mods,
                    selected_mod_paths=selected_mods,
                    extract_merged_mods=extract_merged_mods,
                    progress_callback=on_progress
                )
                event_queue.put({'type': 'done', **res})
            except Exception as e:
                event_queue.put({'type': 'error', 'error': str(e)})

        t = threading.Thread(target=worker, daemon=True)
        t.start()

        while True:
            try:
                msg = event_queue.get(timeout=0.1)
                yield json.dumps(msg, ensure_ascii=False) + '\n'
                if msg.get('type') in ('done', 'error'):
                    break
            except queue.Empty:
                if not t.is_alive():
                    # Thread ended without sending done/error
                    yield json.dumps({'type': 'error', 'error': 'Export terminated unexpectedly'}, ensure_ascii=False) + '\n'
                    break

    return Response(stream_with_context(generate()), mimetype='application/x-ndjson')


@app.route('/api/tray/delete_household', methods=['POST'])
def api_tray_delete_household():
    data = request.get_json(silent=True) or {}
    household_dir, inst, err_resp = _resolve_tray_request(data, id_keys=('instanceHex',), allow_lots=False, not_found_msg='Папка семьи не найдена')
    if err_resp:
        return err_resp

    res = tray.delete_household_files(household_dir, instance_hex=inst)
    tray.invalidate_tray_cache()
    tray.refresh_tray_cache_async(household_dir, current_mods_dir)
    return jsonify(res)


def make_lot_export_filename(creator, name, inst_id):
    """
    Формирует имя архива участка по схеме: Lot_Автор_НазваниеЛота_id.zip
    """
    clean_creator = re.sub(r'[\\/:*?"<>|\s]+', '_', (creator or 'Unknown').strip()).strip('_') or 'Unknown'
    clean_name = re.sub(r'[\\/:*?"<>|\s]+', '_', (name or 'Lot').strip()).strip('_') or 'Lot'
    clean_id = re.sub(r'[\\/:*?"<>|\s]+', '_', str(inst_id or '').strip()).strip('_')
    if clean_id:
        return f"Lot_{clean_creator}_{clean_name}_{clean_id}.zip"
    return f"Lot_{clean_creator}_{clean_name}.zip"


@app.route('/api/tray/lot_files', methods=['GET', 'POST'])
def api_tray_lot_files():
    if request.method == 'POST':
        data = request.get_json(silent=True) or {}
        raw_path = data.get('path')
        if isinstance(raw_path, dict):
            raw_path = raw_path.get('relPath') or raw_path.get('path') or ''
        raw_path = (raw_path or '').strip().replace('\\', '/')
        inst = data.get('instanceHex') or ''
        if isinstance(inst, dict):
            inst = inst.get('lotIdHex') or inst.get('instanceHex') or ''
        inst = str(inst).strip().lower()
    else:
        raw_path = (request.args.get('path') or '').strip().replace('\\', '/')
        inst = (request.args.get('instance') or request.args.get('instanceHex') or '').strip().lower()

    clean_path = raw_path.rstrip('/')
    if clean_path.startswith('__tray_lots__'):
        lot_dir = current_tray_dir or load_tray_dir()
        if not lot_dir or not os.path.isdir(lot_dir):
            return jsonify({'success': False, 'error': 'Папка Tray не найдена'}), 404
        if not inst and clean_path.startswith('__tray_lots__/'):
            inst = clean_path[len('__tray_lots__/'):].strip('/').lower().split('.')[0]
            if '!' in inst:
                inst = inst.split('!')[-1]
    elif clean_path.startswith('__tray__'):
        lot_dir = current_tray_dir or load_tray_dir()
        if not lot_dir or not os.path.isdir(lot_dir):
            return jsonify({'success': False, 'error': 'Папка Tray не найдена'}), 404
        if not inst and clean_path.startswith('__tray__/'):
            inst = clean_path[len('__tray__/'):].strip('/').lower().split('.')[0]
            if '!' in inst:
                inst = inst.split('!')[-1]
    else:
        lot_dir = safe_join(clean_path) if clean_path else (current_tray_dir or load_tray_dir())
        if not lot_dir or not os.path.isdir(lot_dir):
            return jsonify({'success': False, 'error': 'Папка участка не найдена'}), 404

    exact_files = tray.get_lot_exact_files(lot_dir, instance_hex=inst)
    tray_files_info = []
    total_tray_size = 0
    for fp in exact_files:
        sz = os.path.getsize(fp) if os.path.exists(fp) else 0
        total_tray_size += sz
        sz_fmt = f"{(sz / (1024 * 1024)):.2f} MB" if sz >= 1024 * 1024 else f"{max(1, sz // 1024)} KB"
        tray_files_info.append({
            'filename': os.path.basename(fp),
            'fullPath': fp,
            'size': sz,
            'sizeFormatted': sz_fmt
        })

    cc_mods = tray.get_lot_cc_mods(lot_dir, mods_dir=current_mods_dir, instance_hex=inst)
    total_mods_size = sum(m.get('sizeBytes', 0) for m in cc_mods)

    lot_name = 'Lot'
    lot_creator = ''
    lot_data = tray.get_lot_full_data(lot_dir, mods_dir=current_mods_dir, instance_hex=inst)
    if lot_data:
        if lot_data.get('name'):
            lot_name = lot_data['name']
        lot_creator = lot_data.get('creator') or ''

    return jsonify({
        'success': True,
        'name': lot_name,
        'creator': lot_creator,
        'lotIdHex': inst or (lot_data.get('lotIdHex') if lot_data else ''),
        'trayFiles': tray_files_info,
        'totalTraySize': total_tray_size,
        'totalTraySizeFormatted': f"{(total_tray_size / (1024 * 1024)):.2f} MB" if total_tray_size >= 1024 * 1024 else f"{max(1, total_tray_size // 1024)} KB",
        'mods': cc_mods,
        'totalModsSize': total_mods_size,
        'totalModsSizeFormatted': f"{(total_mods_size / (1024 * 1024)):.2f} MB" if total_mods_size >= 1024 * 1024 else f"{max(1, total_mods_size // 1024)} KB"
    })


@app.route('/api/tray/save_lot_zip', methods=['POST'])
def api_tray_save_lot_zip():
    data = request.get_json(silent=True) or {}
    include_mods = bool(data.get('includeMods', False))
    selected_mods = data.get('selectedMods')
    save_path = (data.get('savePath') or data.get('save_path') or '').strip()

    lot_dir, inst, err_resp = _resolve_tray_request(data, id_keys=('instanceHex',), allow_lots=True, not_found_msg='Папка участка не найдена')
    if err_resp:
        return err_resp

    lot_data = tray.get_lot_full_data(lot_dir, mods_dir=current_mods_dir, instance_hex=inst)
    lot_name = (lot_data.get('name') if lot_data else None) or inst or 'Lot'
    lot_creator = (lot_data.get('creator') if lot_data else '') or ''
    default_zip_name = make_lot_export_filename(lot_creator, lot_name, inst or (lot_data.get('lotIdHex') if lot_data else ''))

    if not save_path:
        save_path = ask_save_filename_dialog(
            title="Сохранить лот как",
            initialdir=os.path.expanduser('~\\Desktop'),
            initialfile=default_zip_name,
            defaultextension=".zip",
            filetypes=[("ZIP Archive", "*.zip"), ("All Files", "*.*")]
        )
        if not save_path:
            return jsonify({'success': False, 'canceled': True})

    res = tray.export_lot_zip(
        lot_dir=lot_dir,
        mods_dir=current_mods_dir,
        instance_hex=inst,
        out_zip_path=save_path,
        include_mods=include_mods,
        selected_mod_paths=selected_mods
    )
    return jsonify(res)


@app.route('/api/tray/save_lot_zip_stream', methods=['POST'])
def api_tray_save_lot_zip_stream():
    data = request.get_json(silent=True) or {}
    include_mods = bool(data.get('includeMods', False))
    selected_mods = data.get('selectedMods')
    save_path = (data.get('savePath') or data.get('save_path') or '').strip()

    lot_dir, inst, err_resp = _resolve_tray_request(data, id_keys=('instanceHex',), allow_lots=True, not_found_msg='Папка участка не найдена')
    if err_resp:
        return err_resp

    lot_data = tray.get_lot_full_data(lot_dir, mods_dir=current_mods_dir, instance_hex=inst)
    lot_name = (lot_data.get('name') if lot_data else None) or inst or 'Lot'
    lot_creator = (lot_data.get('creator') if lot_data else '') or ''
    default_zip_name = make_lot_export_filename(lot_creator, lot_name, inst or (lot_data.get('lotIdHex') if lot_data else ''))

    if not save_path:
        save_path = ask_save_filename_dialog(
            title="Сохранить лот с модами как",
            initialdir=os.path.expanduser('~\\Desktop'),
            initialfile=default_zip_name,
            defaultextension=".zip",
            filetypes=[("ZIP Archive", "*.zip"), ("All Files", "*.*")]
        )
        if not save_path:
            return jsonify({'success': False, 'canceled': True})

    def generate():
        event_queue = queue.Queue()

        def on_progress(pdata):
            event_queue.put({'type': 'progress', **pdata})

        def worker():
            try:
                res = tray.export_lot_zip(
                    lot_dir=lot_dir,
                    mods_dir=current_mods_dir,
                    instance_hex=inst,
                    out_zip_path=save_path,
                    include_mods=include_mods,
                    selected_mod_paths=selected_mods,
                    progress_callback=on_progress
                )
                event_queue.put({'type': 'done', **res})
            except Exception as e:
                event_queue.put({'type': 'error', 'error': str(e)})

        t = threading.Thread(target=worker, daemon=True)
        t.start()

        while True:
            try:
                msg = event_queue.get(timeout=0.1)
                yield json.dumps(msg, ensure_ascii=False) + '\n'
                if msg.get('type') in ('done', 'error'):
                    break
            except queue.Empty:
                if not t.is_alive():
                    yield json.dumps({'type': 'error', 'error': 'Export terminated unexpectedly'}, ensure_ascii=False) + '\n'
                    break

    return Response(stream_with_context(generate()), mimetype='application/x-ndjson')


@app.route('/api/tray/delete_lot', methods=['POST'])
def api_tray_delete_lot():
    data = request.get_json(silent=True) or {}
    lot_dir, inst, err_resp = _resolve_tray_request(data, id_keys=('instanceHex',), allow_lots=True, not_found_msg='Папка участка не найдена')
    if err_resp:
        return err_resp

    res = tray.delete_lot_files(lot_dir, instance_hex=inst)
    tray.invalidate_tray_cache()
    tray.refresh_tray_cache_async(lot_dir, current_mods_dir)
    return jsonify(res)


def _log_tray_edit_history(res, item_type, rel_path, has_image):
    """Записывает подробную информацию об изменении элемента Tray в журнал истории действий."""
    try:
        from ts4 import history
        old_name = (res.get('oldName') or '').strip()
        new_name = (res.get('name') or '').strip()
        old_desc = (res.get('oldDescription') or '').strip()
        new_desc = (res.get('description') or '').strip()
        name_changed = old_name != new_name
        desc_changed = old_desc != new_desc
        image_changed = bool(has_image and res.get('thumb'))

        details = {
            'item_type': item_type,
            'name_changed': name_changed,
            'old_name': old_name,
            'new_name': new_name,
            'desc_changed': desc_changed,
            'old_desc': old_desc,
            'new_desc': new_desc,
            'image_changed': image_changed,
        }
        thumb = res.get('thumb')
        if image_changed and isinstance(thumb, dict):
            if thumb.get('width'):
                details['thumb_width'] = thumb.get('width')
            if thumb.get('height'):
                details['thumb_height'] = thumb.get('height')
            if thumb.get('size'):
                details['thumb_size'] = thumb.get('size')

        history.log_action(
            action_type='tray_edit',
            category='rename',
            title='Редактирование Tray',
            target_path=rel_path or '',
            target_full_path=res.get('filePath') or '',
            target_name=new_name or old_name,
            details=details,
            status='success'
        )
    except Exception as e:
        print(f"[TrayEdit] Warning: Failed to log history: {e}")


@app.route('/api/tray/lot_edit', methods=['POST'])
@app.route('/api/tray/lot/edit', methods=['POST'])
def api_tray_lot_edit():
    data = request.get_json(silent=True) or {}
    new_name = str(data.get('name') or '').strip()
    new_desc = str(data.get('description') or data.get('desc') or '').strip()

    if not new_name:
        return jsonify({'success': False, 'error': 'Название участка не может быть пустым'}), 400

    lot_dir, inst, err_resp = _resolve_tray_request(data, id_keys=('instanceHex', 'lotIdHex'), allow_lots=True, not_found_msg='Папка участка не найдена')
    if err_resp:
        return err_resp

    image_base64 = data.get('imageBase64') or data.get('image')

    res = tray.edit_lot_metadata(lot_dir, instance_hex=inst, new_name=new_name, new_desc=new_desc, image_data=image_base64)
    if res.get('success'):
        _log_tray_edit_history(
            res,
            'room' if res.get('isRoom') else 'lot',
            str(data.get('path') or ''),
            bool(image_base64)
        )
        tray.refresh_tray_cache_async(lot_dir, current_mods_dir)
        return jsonify(res)
    else:
        return jsonify(res), 400


@app.route('/api/tray/household_edit', methods=['POST'])
@app.route('/api/tray/household/edit', methods=['POST'])
def api_tray_household_edit():
    data = request.get_json(silent=True) or {}
    new_name = str(data.get('name') or '').strip()
    new_desc = str(data.get('description') or data.get('desc') or '').strip()

    if not new_name:
        return jsonify({'success': False, 'error': 'Название семьи не может быть пустым'}), 400

    household_dir, inst, err_resp = _resolve_tray_request(data, id_keys=('instanceHex', 'householdIdHex'), allow_lots=False, not_found_msg='Папка семьи не найдена')
    if err_resp:
        return err_resp

    image_base64 = data.get('imageBase64') or data.get('image')

    res = tray.edit_household_metadata(household_dir, instance_hex=inst, new_name=new_name, new_desc=new_desc, image_data=image_base64)
    if res.get('success'):
        _log_tray_edit_history(
            res,
            'household',
            str(data.get('path') or ''),
            bool(image_base64)
        )
        tray.refresh_tray_cache_async(household_dir, current_mods_dir)
        return jsonify(res)
    else:
        return jsonify(res), 400


@app.route('/api/tray/replace_thumb', methods=['POST'])
def api_tray_replace_thumb():
    """Замена изображения превью для лота или семьи."""
    data = request.get_json(silent=True) or {}
    item_type = (data.get('type') or 'household').lower()
    image_base64 = data.get('imageBase64') or data.get('image')
    if not image_base64:
        return jsonify({'success': False, 'error': 'Изображение не передано'}), 400

    target_dir, inst, err_resp = _resolve_tray_request(data, id_keys=('instanceHex', 'householdIdHex', 'lotIdHex'), allow_lots=True, not_found_msg='Папка не найдена')
    if err_resp:
        return err_resp

    from ts4 import tray as ts4_tray
    res = ts4_tray.replace_tray_thumbnail(target_dir, instance_hex=inst, image_data=image_base64, item_type=item_type)
    if res.get('success'):
        ts4_tray.refresh_tray_cache_async(target_dir, current_mods_dir)
        return jsonify(res)
    else:
        return jsonify(res), 400


@app.route('/api/tray/favorites', methods=['GET'])
def api_tray_favorites():
    """Возвращает список идентификаторов избранных элементов Tray."""
    item_type = request.args.get('type')
    favs = cache_db.get_tray_favorites(item_type)
    return jsonify({'success': True, 'favorites': list(favs)})


@app.route('/api/tray/favorite/toggle', methods=['POST'])
def api_tray_favorite_toggle():
    """Переключает статус избранного для элемента Tray."""
    data = request.get_json(silent=True) or {}
    item_id = data.get('item_id') or data.get('path') or data.get('id')
    item_type = data.get('item_type') or ''
    item_name = (data.get('item_name') or data.get('name') or '').strip()
    if not item_id:
        return jsonify({'success': False, 'error': 'Missing item_id'}), 400
    new_status = cache_db.toggle_tray_favorite(item_id, item_type)

    # Запись действия в Историю действий (Action History)
    try:
        from ts4 import history, tray
        tray_root = current_tray_dir or load_tray_dir()
        target_full = ''

        clean_id = str(item_id).replace('\\', '/').strip('/')
        inst = ''
        if '/' in clean_id:
            inst = clean_id.split('/')[-1]
        elif clean_id.startswith('0x') or len(clean_id) >= 8:
            inst = clean_id

        is_hh = (item_type == 'household') or clean_id.startswith('__tray__/')
        is_lot = (item_type in ('lot', 'room')) or clean_id.startswith('__tray_lots__')
        is_media = (item_type in ('image', 'video', 'media')) or clean_id.startswith('__media__/')

        if not item_type:
            item_type = 'household' if is_hh else ('lot' if is_lot else ('media' if is_media else 'tray'))

        if not item_name and inst and not is_media:
            try:
                cached = cache_db.get_cached_tray_items()
                if cached:
                    lookup_keys = [inst.lower(), f"0x{inst.lower().replace('0x', '')}", f"lot_{inst.lower().replace('0x', '')}"]
                    for lk in lookup_keys:
                        if lk in cached:
                            c_raw = cached[lk][1]
                            c_data = json.loads(c_raw) if isinstance(c_raw, str) else c_raw
                            if isinstance(c_data, dict) and c_data.get('name'):
                                item_name = c_data.get('name').strip()
                                break
            except Exception:
                pass

        if is_media:
            try:
                full_media, mtype, _ = media.resolve_media_relpath(_get_media_dirs(), clean_id)
                target_full = full_media or ''
                if not item_name:
                    item_name = clean_id.split('/')[-1]
                if item_type == 'media' and mtype:
                    item_type = mtype
            except Exception:
                pass
        elif tray_root and os.path.isdir(tray_root):
            try:
                if is_hh:
                    exact_files = tray.get_household_exact_files(tray_root, instance_hex=inst)
                    target_full = exact_files[0] if exact_files else tray_root
                elif is_lot:
                    exact_files = tray.get_lot_exact_files(tray_root, instance_hex=inst)
                    target_full = exact_files[0] if exact_files else tray_root
                else:
                    target_full = tray_root
            except Exception:
                target_full = tray_root

        action_type = 'favorite_add' if new_status else 'favorite_remove'
        title = 'Добавить в избранное' if new_status else 'Убрать из избранного'
        display_name = item_name or (f"Семья ({inst})" if is_hh and inst else (f"Участок ({inst})" if is_lot and inst else (clean_id.split('/')[-1] or clean_id)))
        type_label = 'Фото' if item_type == 'image' else ('Видео' if item_type == 'video' else ('Медиа' if is_media else ('Семья' if is_hh else ('Комната' if item_type == 'room' else ('Участок' if is_lot else 'Tray')))))

        history.log_action(
            action_type=action_type,
            category='favorite',
            title=title,
            target_path=item_id,
            target_full_path=target_full,
            target_name=display_name,
            details={
                'is_favorite': new_status,
                'item_type': item_type,
                'type_label': type_label,
                'name': display_name
            },
            status='success'
        )
    except Exception as e:
        print(f"[Favorites] Warning: Failed to log history: {e}")

    return jsonify({'success': True, 'isFavorite': new_status, 'item_id': item_id})




def _load_info(rel_path, target_inst=None, progress_callback=None):
    """PackageInfo по относительному пути или (None, ответ с ошибкой)."""
    full = safe_join(rel_path)
    if not full or not os.path.isfile(full):
        return None, (jsonify({'error': 'Файл не найден'}), 404)
    info = None
    if target_inst:
        try:
            info = modinfo.load_targeted(full, rel_path, target_inst)
        except Exception:
            info = None
    if info is None:
        info = modinfo.load(full, rel_path, progress_callback=progress_callback)
    if info is None:
        return None, (jsonify({'error': 'Не удалось прочитать пакет'}), 400)
    return info, None


@app.route('/api/package/info')
def api_package_info():
    indexer.notify_user_activity(15.0)
    rel = (request.args.get('path') or '').strip()
    full = safe_join(rel)
    if not full or not os.path.isfile(full):
        return jsonify({'error': 'Файл не найден'}), 404
    try:
        st = os.stat(full)
        mtime, size = st.st_mtime, st.st_size
    except OSError:
        mtime, size = 0, 0

    is_force = request.args.get('force') == '1' or request.args.get('refresh') == '1'
    is_stream = request.args.get('stream') == '1' or 'application/x-ndjson' in request.headers.get('Accept', '')

    if is_force:
        try:
            from ts4 import ww_props
            ww_props.build_props_index(force=True)
        except Exception:
            pass

    if not is_stream:
        if not is_force:
            cached_info = cache_db.get_cached_package_info(rel, mtime, size)
            if cached_info is not None:
                cached_info['isDisabled'] = rel.lower().endswith(('.packageoff', '.ts4scriptoff'))
                cached_info['is_disabled'] = cached_info['isDisabled']
                return jsonify(cached_info)
        indexer.notify_user_activity(15.0)
        info, err = _load_info(rel)
        if err:
            return err
        res = info.to_json()
        cache_db.set_cached_package_info(rel, mtime, size, res)
        return jsonify(res)

    def generate():
        event_queue = queue.Queue()

        def on_progress(pdata):
            indexer.notify_user_activity(15.0)
            event_queue.put({'type': 'progress', **pdata})

        def _safe_dumps(data):
            return json.dumps(data, ensure_ascii=False, default=lambda o: list(o) if isinstance(o, (set, frozenset, tuple)) else str(o))

        if not is_force:
            cached_info = cache_db.get_cached_package_info(rel, mtime, size)
            if cached_info is not None:
                cached_info['isDisabled'] = rel.lower().endswith(('.packageoff', '.ts4scriptoff'))
                cached_info['is_disabled'] = cached_info['isDisabled']
                subs = cached_info.get('mergeData') or []
                total = len(subs) if cached_info.get('isMerged') else len(cached_info.get('parts') or [])
                event_queue.put({'type': 'progress', 'percent': 100, 'current': total, 'total': total, 'stage': 'cached', 'message': 'Готово'})
                event_queue.put({'type': 'done', 'info': cached_info})
                while not event_queue.empty():
                    msg = event_queue.get_nowait()
                    yield _safe_dumps(msg) + '\n'
                return

        def worker():
            try:
                info, err = _load_info(rel, progress_callback=on_progress)
                if err:
                    err_msg = 'Не удалось прочитать пакет'
                    try:
                        err_data = err[0].get_json() if hasattr(err[0], 'get_json') else {}
                        err_msg = err_data.get('error', err_msg)
                    except Exception:
                        pass
                    event_queue.put({'type': 'error', 'error': err_msg})
                    return
                res = info.to_json(progress_callback=on_progress)
                cache_db.set_cached_package_info(rel, mtime, size, res)
                total_items = len(res.get('mergeData') or res.get('parts') or [])
                event_queue.put({
                    'type': 'progress',
                    'percent': 100,
                    'current': total_items,
                    'total': total_items,
                    'stage': 'done',
                    'message': 'Готово'
                })
                event_queue.put({'type': 'done', 'info': res})
            except Exception as e:
                event_queue.put({'type': 'error', 'error': str(e)})

        t = threading.Thread(target=worker, daemon=True)
        t.start()

        while True:
            try:
                msg = event_queue.get(timeout=0.1)
                yield _safe_dumps(msg) + '\n'
                if msg.get('type') in ('done', 'error'):
                    break
            except queue.Empty:
                if not t.is_alive():
                    yield _safe_dumps({'type': 'error', 'error': 'Загрузка неожиданно прервалась'}) + '\n'
                    break

    return Response(stream_with_context(generate()), mimetype='application/x-ndjson')


@app.route('/api/package/deformers')
def api_package_deformers():
    indexer.notify_user_activity(2.5)
    rel_path = (request.args.get('path') or '').strip()
    full = safe_join(rel_path)
    if not full or not os.path.isfile(full):
        return jsonify({'success': False, 'error': 'Файл не найден'}), 404
        
    sub_index_str = request.args.get('sub_index')
    inst_arg = request.args.get('instance')
    instances_arg = request.args.get('instances')
    sub_name_arg = request.args.get('sub_name')

    if instances_arg:
        modifier_specs = []
        for token in instances_arg.split(','):
            token = token.strip()
            if not token:
                continue
            if ':' in token:
                h_part, w_part = token.split(':', 1)
            else:
                h_part, w_part = token, '1.0'
            try:
                i_val = int(h_part.lower().replace('0x', ''), 16)
                w_val = float(w_part)
                if i_val:
                    modifier_specs.append((i_val, w_val))
            except Exception:
                pass
        if modifier_specs:
            game_dir = current_game_dir or load_game_dir()
            data = deformers.extract_package_weighted_modifiers(
                full, modifier_specs, sub_name=sub_name_arg, game_dir=game_dir
            )
            return jsonify(data)

    filter_instances = None
    target_inst = None
    if inst_arg:
        try:
            target_inst = int(inst_arg.lower().replace('0x', ''), 16)
        except Exception:
            target_inst = None

    matched_sub_name = sub_name_arg
    try:
        from ts4.dbpf import open_package
        from ts4.merge import MANIFEST_TYPE, parse_merge_manifest
        pkg = open_package(full)
        if pkg:
            m_entries = pkg.by_type(MANIFEST_TYPE)
            if m_entries:
                manifest_data = pkg.read(m_entries[0])
                sub_packages = parse_merge_manifest(manifest_data)
                matched_sub = None
                
                # 1. By sub_index if explicitly given
                if sub_index_str is not None:
                    try:
                        s_idx = int(sub_index_str)
                        if 0 <= s_idx < len(sub_packages):
                            matched_sub = sub_packages[s_idx]
                    except Exception:
                        pass
                
                # 2. By sub_name_arg if given (exact subpackage match)
                if not matched_sub and sub_name_arg:
                    s_clean = sub_name_arg.lower().replace('.package', '').strip()
                    for sub in sub_packages:
                        sub_n = (sub.get('name') or '').lower().replace('.package', '').strip()
                        if s_clean == sub_n or s_clean in sub_n or sub_n in s_clean:
                            matched_sub = sub
                            break

                def _get_key_inst(k):
                    if isinstance(k, str) and '-' in k:
                        try:
                            return int(k.split('-')[2], 16)
                        except Exception:
                            return None
                    elif isinstance(k, (list, tuple)) and len(k) >= 3:
                        try:
                            return int(k[2])
                        except Exception:
                            return None
                    return None

                # 3. By target_inst in keys fallback
                if not matched_sub and target_inst:
                    for sub in sub_packages:
                        if any(_get_key_inst(k) == target_inst for k in sub.get('keys', [])):
                            matched_sub = sub
                            break

                if matched_sub:
                    filter_instances = set(_get_key_inst(k) for k in matched_sub.get('keys', []))
                    filter_instances = {i for i in filter_instances if i is not None}
                    matched_sub_name = matched_sub.get('name') or matched_sub_name
    except Exception:
        pass

    if target_inst:
        if not filter_instances:
            filter_instances = {target_inst}
            try:
                from ts4 import dbpf
                pkg_check = dbpf.open_package(full)
                if pkg_check:
                    linked = deformers.get_linked_instances_in_package(pkg_check, target_inst)
                    if linked:
                        filter_instances.update(linked)
            except Exception:
                pass
        else:
            filter_instances.add(target_inst)

    game_dir = current_game_dir or load_game_dir()
    data = deformers.extract_package_deformers(full, filter_instances=filter_instances, sub_name=matched_sub_name, target_inst=target_inst, game_dir=game_dir)
    return jsonify(data)


@app.route('/api/sim/game_deformers', methods=['POST', 'GET'])
def api_sim_game_deformers():
    game_dir = current_game_dir or load_game_dir()
    if not game_dir or not os.path.isdir(game_dir):
        return jsonify({'success': False, 'error': 'Game directory not configured', 'boneDeltas': [], 'hasBgeo': False, 'bgeo': None})

    modifiers = []
    gender = 'female'
    rig_id = None
    physique_info = None
    is_beast_werewolf = False
    if request.method == 'POST':
        req_json = request.get_json(silent=True) or {}
        modifiers = req_json.get('modifiers', [])
        gender = req_json.get('gender', 'female')
        rig_id = req_json.get('rigId')
        physique_info = req_json.get('physiqueInfo')
        is_beast_werewolf = bool(req_json.get('isBeastWerewolf'))
    else:
        inst_param = request.args.get('instances', '')
        gender = request.args.get('gender', 'female')
        rig_id = request.args.get('rigId')
        is_beast_werewolf = str(request.args.get('isBeastWerewolf', '')).lower() in ('1', 'true', 'yes')
        if inst_param:
            for s in inst_param.split(','):
                s = s.strip()
                if s:
                    modifiers.append({'instance': s, 'value': 1.0})

    data = deformers.extract_game_modifiers(game_dir, modifiers, gender=gender, rig_id=rig_id, physique_info=physique_info, is_beast_werewolf=is_beast_werewolf)
    return jsonify(data)


@app.route('/api/sim/pet_coat_texture', methods=['POST'])
def api_sim_pet_coat_texture():
    from ts4 import pelt
    req_json = request.get_json(silent=True) or {}
    rig_id = req_json.get('rigId') or 'ad'
    pelt_layers = req_json.get('peltLayers') or []
    custom_tex_id = int(req_json.get('customTextureId') or 0)
    hh_rel_path = (req_json.get('householdRelPath') or '').strip().replace('\\', '/').rstrip('/')

    hb_path = None
    if custom_tex_id > 0 and hh_rel_path:
        if hh_rel_path.startswith('__tray__/'):
            inst = hh_rel_path[len('__tray__/'):].strip('/').lower().split('.')[0]
            if '!' in inst:
                inst = inst.split('!')[-1]
            tray_dir = current_tray_dir or load_tray_dir()
            if tray_dir and os.path.isdir(tray_dir):
                info = tray.find_household_in_dir(tray_dir, instance_hex=inst)
                if info:
                    hb_path = info.get('householdbinary')
        elif hh_rel_path != '__tray__':
            target = safe_join(hh_rel_path)
            if target and os.path.isdir(target):
                info = tray.find_household_in_dir(target)
                if info:
                    hb_path = info.get('householdbinary')

    game_dir = current_game_dir or load_game_dir()
    public_dir = os.path.join(BASE_DIR, 'public')
    png_bytes = pelt.compose_pet_coat_png(
        rig_id,
        pelt_layers,
        game_dir=game_dir,
        base_public_dir=public_dir,
        household_binary_path=hb_path,
        custom_texture_id=custom_tex_id,
    )
    if not png_bytes:
        return Response(status=204)
    return Response(png_bytes, mimetype='image/png')


@app.route('/api/sim/werewolf_fur_normal', methods=['GET'])
def api_sim_werewolf_fur_normal():
    from ts4 import pelt
    rig_id = (request.args.get('rig') or 'ym').strip()
    game_dir = current_game_dir or load_game_dir()
    png_bytes = pelt.get_werewolf_fur_normal_png(rig_id, game_dir=game_dir)
    if not png_bytes:
        return Response(status=204)
    return Response(png_bytes, mimetype='image/png')


@app.route('/api/sim/skin_tone_texture', methods=['GET'])
def api_sim_skin_tone_texture():
    from ts4 import skintones
    tone_arg = (request.args.get('tone') or '').strip()
    if not tone_arg:
        return Response(status=204)
    try:
        tone_id = int(tone_arg, 16) if tone_arg.lower().startswith('0x') else int(tone_arg)
    except Exception:
        return Response(status=204)
    try:
        val_shift = float(request.args.get('shift') or 0.0)
    except Exception:
        val_shift = 0.0
    rig_id = (request.args.get('rig') or 'yf').strip()
    game_dir = current_game_dir or load_game_dir()
    skintones.configure_paths(game_dir=game_dir, mods_dir=current_mods_dir)
    png_bytes = skintones.get_skintone_texture_png(
        tone_id,
        val_shift=val_shift,
        rig_id=rig_id,
        game_dir=game_dir,
        mods_dir=current_mods_dir,
    )
    if not png_bytes:
        return Response(status=204)
    return Response(png_bytes, mimetype='image/png', headers={'Cache-Control': 'public, max-age=3600'})


def _locate_valid_emission(pkg, textures_dict, fallback_textures=None, max_dim=None):
    """Returns (em_key, cache_name, is_cached) if part/submesh has a resolvable EmissionMap."""
    em_key = None
    if isinstance(textures_dict, dict):
        em_key = textures_dict.get('EmissionMap')
    if (not em_key or getattr(em_key, 'instance', 0) == 0) and isinstance(fallback_textures, dict):
        em_key = fallback_textures.get('EmissionMap')
    if not em_key or getattr(em_key, 'instance', 0) == 0:
        return None, None, False
    c_name = modinfo._cache_name(pkg, em_key, 'EmissionMap', max_dim=max_dim)
    is_cached = (
        modinfo.get_ram_texture_bytes(c_name) is not None or
        (os.path.isfile(os.path.join(modinfo.CACHE_DIR, c_name)) and os.path.getsize(os.path.join(modinfo.CACHE_DIR, c_name)) > 0)
    )
    if not is_cached and modinfo.locate_resource(pkg, em_key)[0] is None:
        return None, None, False
    return em_key, c_name, is_cached


@app.route('/api/sim/prewarm_outfit', methods=['POST'])
def api_sim_prewarm_outfit():
    """Пакетная подготовка мешей (.zsm) и фоновый пре-декод DiffuseMap для всего наряда за 1 запрос."""
    indexer.notify_user_activity(3.5)
    body = request.get_json(silent=True) or {}
    raw_items = body.get('items') or []
    if not isinstance(raw_items, list) or not raw_items:
        return jsonify({'success': True, 'items': {}})

    try:
        lod = int(body.get('lod', 0))
    except Exception:
        lod = 0
    try:
        max_dim = int(body.get('maxDim') or 0)
        max_dim = max_dim if max_dim > 0 else None
    except Exception:
        max_dim = None

    import urllib.parse
    import struct
    from ts4 import enums

    # Deduplicate while preserving priority sort order
    unique_items = []
    seen_keys = set()
    for it in raw_items:
        if not isinstance(it, dict):
            continue
        rel_path = (it.get('relPath') or '').strip()
        inst_hex = (it.get('instanceHex') or '').strip()
        if not rel_path or not inst_hex:
            continue
        norm_inst = inst_hex.lower()
        if not norm_inst.startswith('0x'):
            norm_inst = '0x' + norm_inst
        cache_key = f"{rel_path}#{norm_inst}"
        if cache_key in seen_keys:
            continue
        seen_keys.add(cache_key)
        try:
            prio = int(it.get('priority', 3))
        except Exception:
            prio = 3
        try:
            item_md_raw = int(it.get('maxDim') or 0)
            item_md = item_md_raw if item_md_raw > 0 else max_dim
        except Exception:
            item_md = max_dim
        geom_inst = (it.get('geomInstanceHex') or '').strip()
        unique_items.append((prio, cache_key, rel_path, norm_inst, geom_inst, item_md))

    unique_items.sort(key=lambda x: x[0])

    results = {}
    tex_jobs = []
    tex_jobs_lock = threading.Lock()
    results_lock = threading.Lock()

    def _prepare_one(entry):
        prio, cache_key, rel_path, norm_inst, geom_inst, item_md = entry
        md_param = f"&max_dim={item_md}" if item_md else ""
        full = safe_join(rel_path)
        if not full or not os.path.isfile(full):
            return
        if geom_inst:
            try:
                g_int = int(geom_inst.lower().replace('0x', ''), 16)
                payload = modinfo.geom_mesh_zsm(full, g_int, lod=lod)
                with results_lock:
                    results[cache_key] = {
                        'isOverlay': False,
                        'hasMesh': bool(payload),
                        'part': {'bodyType': 3, 'bodyTypeName': 'Head', 'compositionMethod': 0, 'meshStatus': 'embedded', 'overlayTarget': None},
                        'maps': {},
                        'mapsArray': [],
                    }
            except Exception:
                pass
            return
        try:
            target_inst = int(norm_inst.replace('0x', ''), 16)
        except Exception:
            return
        try:
            info = modinfo.load_targeted(full, rel_path, target_inst)
            if info is None or not info.parts:
                return
            part = info.parts[0]
            part_index = getattr(part, 'index', 0)

            levels = part.available_lod_levels(info.pkg) if hasattr(part, 'available_lod_levels') else []
            bt_val = getattr(getattr(part, 'part', None), 'body_type', None)
            is_tattoo_slot = (bt_val is not None) and ((45 <= int(bt_val) <= 54) or int(bt_val) == 113)
            is_dummy = False
            has_mesh = bool(levels) and not is_tattoo_slot
            if has_mesh:
                payload = info.mesh_json(part_index, lod)
                if isinstance(payload, str):
                    try:
                        with open(payload, 'rb') as f:
                            if f.read(4) == b'ZSM1':
                                j_len = struct.unpack('<I', f.read(4))[0]
                                hdr = json.loads(f.read(j_len).decode('utf-8'))
                                if not hdr.get('isBuildMode') and not hdr.get('isObject') and hdr.get('vertexCount', 0) < 15:
                                    is_dummy = True
                    except Exception:
                        pass
                elif payload is None:
                    is_dummy = True

            is_overlay = is_tattoo_slot or (not has_mesh) or is_dummy
            if hasattr(part, 'resolve_textures'):
                part.resolve_textures(info.pkg)

            pkg_mtime = int(getattr(info.pkg, 'mtime', 0))
            pkg_base = os.path.splitext(os.path.basename(rel_path))[0]
            safe_pkg_base = "".join(c for c in pkg_base if c.isalnum() or c in (' ', '_', '-')).strip() or "texture"
            quoted_rel = urllib.parse.quote(rel_path)
            inst_param = f"&instance={hex(target_inst)}"

            maps = {}
            part_textures = getattr(part, 'textures', None) or {}
            em_key, em_cname, is_em_cached = _locate_valid_emission(info.pkg, part_textures, max_dim=item_md)

            def _add_map_entry(src_dict, role_name, out_dict, sub_idx=None, pre_key=None, pre_cname=None, pre_cached=None, job_prio=prio):
                t_key = pre_key if pre_key is not None else src_dict.get(role_name)
                if not t_key or getattr(t_key, 'instance', 0) == 0:
                    return False
                c_name = pre_cname or modinfo._cache_name(info.pkg, t_key, role_name, max_dim=item_md)
                is_c = pre_cached if pre_cached is not None else (
                    modinfo.get_ram_texture_bytes(c_name) is not None or
                    (os.path.isfile(os.path.join(modinfo.CACHE_DIR, c_name)) and os.path.getsize(os.path.join(modinfo.CACHE_DIR, c_name)) > 0)
                )
                if not is_c and role_name == 'DiffuseMap' and modinfo.locate_resource(info.pkg, t_key)[0] is None:
                    return False
                if is_c:
                    t_url = f"/api/texture/{c_name}?v={pkg_mtime}"
                else:
                    sub_p = f"&subpart={sub_idx}" if sub_idx is not None else ""
                    t_url = f"/api/package/texture_raw?path={quoted_rel}&part={part_index}{sub_p}&role={role_name}{inst_param}&cache_file={c_name}{md_param}&v={pkg_mtime}"
                    with tex_jobs_lock:
                        tex_jobs.append((job_prio, info.pkg, t_key, role_name, c_name, item_md))
                suffix = f"_mesh{sub_idx}" if sub_idx is not None else ""
                out_dict[role_name] = {
                    'url': t_url,
                    'file': f"{safe_pkg_base}_{role_name}{suffix}.png",
                    'cache_file': c_name,
                }
                return True

            if em_key:
                maps['hasEmission'] = True
                _add_map_entry(part_textures, 'EmissionMap', maps, pre_key=em_key, pre_cname=em_cname, pre_cached=is_em_cached, job_prio=prio + 1)

            diff_key = part_textures.get('DiffuseMap')
            if diff_key and getattr(diff_key, 'instance', 0) != 0:
                c_name = modinfo._cache_name(info.pkg, diff_key, 'DiffuseMap', max_dim=item_md)
                is_cached = (
                    modinfo.get_ram_texture_bytes(c_name) is not None or
                    (os.path.isfile(os.path.join(modinfo.CACHE_DIR, c_name)) and os.path.getsize(os.path.join(modinfo.CACHE_DIR, c_name)) > 0)
                )
                if not is_cached and modinfo.locate_resource(info.pkg, diff_key)[0] is None:
                    if not em_key:
                        maps['missingDiffuse'] = True
                        maps['missingDiffuseReason'] = 'unresolvable'
                else:
                    _add_map_entry(part_textures, 'DiffuseMap', maps, pre_key=diff_key, pre_cname=c_name, pre_cached=is_cached, job_prio=prio)
            elif not em_key:
                maps['missingDiffuse'] = True
                maps['missingDiffuseReason'] = 'none'

            for sec_role in ('NormalMap', 'SpecularMap', 'SpecularMask'):
                _add_map_entry(part_textures, sec_role, maps, job_prio=prio + 2)

            maps_array = []
            if getattr(part, 'submesh_textures', None):
                for sub_idx, sub_tex in enumerate(part.submesh_textures):
                    sub_maps = {}
                    for flag_k in ('isGlass', 'isMirror', 'alphaFromDiffuse'):
                        if flag_k in sub_tex:
                            sub_maps[flag_k] = True
                    s_em_key, s_em_cname, s_em_cached = _locate_valid_emission(info.pkg, sub_tex, fallback_textures=part_textures, max_dim=item_md)
                    if s_em_key:
                        sub_maps['hasEmission'] = True
                        _add_map_entry(sub_tex, 'EmissionMap', sub_maps, sub_idx=sub_idx, pre_key=s_em_key, pre_cname=s_em_cname, pre_cached=s_em_cached, job_prio=prio + 1)
                    s_diff = sub_tex.get('DiffuseMap')
                    if s_diff and getattr(s_diff, 'instance', 0) != 0:
                        c_name = modinfo._cache_name(info.pkg, s_diff, 'DiffuseMap', max_dim=item_md)
                        is_sub_cached = (
                            modinfo.get_ram_texture_bytes(c_name) is not None or
                            (os.path.isfile(os.path.join(modinfo.CACHE_DIR, c_name)) and os.path.getsize(os.path.join(modinfo.CACHE_DIR, c_name)) > 0)
                        )
                        if not is_sub_cached and modinfo.locate_resource(info.pkg, s_diff)[0] is None:
                            if not s_em_key:
                                sub_maps['missingDiffuse'] = True
                                sub_maps['missingDiffuseReason'] = 'unresolvable'
                        else:
                            _add_map_entry(sub_tex, 'DiffuseMap', sub_maps, sub_idx=sub_idx, pre_key=s_diff, pre_cname=c_name, pre_cached=is_sub_cached, job_prio=prio)
                    elif not s_em_key:
                        sub_maps['missingDiffuse'] = True
                        sub_maps['missingDiffuseReason'] = 'none'
                    for sec_role in ('NormalMap', 'SpecularMap', 'SpecularMask'):
                        _add_map_entry(sub_tex, sec_role, sub_maps, sub_idx=sub_idx, job_prio=prio + 2)
                    maps_array.append(sub_maps)

            cp = getattr(part, 'part', None)
            part_meta = None
            if cp is not None:
                bt_name = getattr(cp, 'body_type_name', '') or ''
                part_meta = {
                    'bodyType': getattr(cp, 'body_type', None),
                    'bodyTypeName': bt_name,
                    'compositionMethod': getattr(cp, 'composition_method', 0),
                    'meshStatus': 'none' if is_overlay else 'embedded',
                    'overlayTarget': enums.overlay_target(bt_name) if is_overlay else None,
                }

            with results_lock:
                results[cache_key] = {
                    'isOverlay': is_overlay,
                    'hasMesh': not is_overlay,
                    'part': part_meta,
                    'maps': maps,
                    'mapsArray': maps_array,
                }
        except Exception:
            pass

    worker_count = min(6, max(1, len(unique_items)))
    if worker_count > 1:
        with ThreadPoolExecutor(max_workers=worker_count) as batch_pool:
            list(batch_pool.map(_prepare_one, unique_items))
    elif unique_items:
        _prepare_one(unique_items[0])

    # Submit uncached textures to image_executor in priority order (Diffuse first, secondary maps after)
    if tex_jobs:
        tex_jobs.sort(key=lambda x: x[0])
        submitted_cnames = set()
        for _prio, pkg_obj, tex_key, role_name, cname, job_md in tex_jobs:
            if cname in submitted_cnames:
                continue
            submitted_cnames.add(cname)
            try:
                if image_executor is not None:
                    image_executor.submit(modinfo.texture_png, pkg_obj, tex_key, role_name, job_md)
            except Exception:
                pass

    return jsonify({'success': True, 'items': results})


_BLENDER_EXPORT_JOBS = {}
_BLENDER_EXPORT_LOCK = threading.Lock()


@app.route('/api/household/export_blender', methods=['POST'])
def api_household_export_blender():
    """Запускает фоновый экспорт выбранного сима и наряда для Blender (GLB / glTF / OBJ)."""
    import uuid
    data = request.get_json(silent=True) or {}
    raw_dir = (data.get('outputDir') or '').strip()
    if not raw_dir:
        return jsonify({'success': False, 'error': 'Output directory is required'}), 400
    base_dir = os.path.normpath(os.path.abspath(raw_dir))
    export_name = blender_export._safe_name(data.get('exportName') or 'Sim_Export', 'Sim_Export')
    target_dir = os.path.join(base_dir, export_name)
    try:
        os.makedirs(target_dir, exist_ok=True)
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 400

    payload = dict(data)
    payload['outputDir'] = target_dir
    payload['exportName'] = export_name

    mods_dir = current_mods_dir or load_mods_dir() or ''
    game_dir = current_game_dir or load_game_dir() or ''
    job_id = uuid.uuid4().hex[:12]

    with _BLENDER_EXPORT_LOCK:
        # Keep only the most recent 16 jobs in memory
        if len(_BLENDER_EXPORT_JOBS) > 16:
            oldest_k = next(iter(_BLENDER_EXPORT_JOBS))
            _BLENDER_EXPORT_JOBS.pop(oldest_k, None)
        _BLENDER_EXPORT_JOBS[job_id] = {
            'jobId': job_id,
            'status': 'running',
            'percent': 0,
            'stageKey': 'starting',
            'stage': 'Starting export...',
            'done': False,
            'outputDir': target_dir,
            'mainFile': '',
            'files': [],
            'stats': None,
            'error': None,
        }

    def _on_prog(pct, stage_key, msg):
        with _BLENDER_EXPORT_LOCK:
            job = _BLENDER_EXPORT_JOBS.get(job_id)
            if job:
                job['percent'] = int(pct)
                job['stageKey'] = stage_key
                job['stage'] = msg

    def _worker():
        try:
            res = blender_export.export_sim_to_blender(
                payload,
                mods_dir=mods_dir,
                game_dir=game_dir,
                rig_root=RIG_DIR,
                progress_cb=_on_prog,
            )
            with _BLENDER_EXPORT_LOCK:
                job = _BLENDER_EXPORT_JOBS.get(job_id)
                if job:
                    job['status'] = 'done'
                    job['done'] = True
                    job['percent'] = 100
                    job['stageKey'] = 'done'
                    job['outputDir'] = res.get('outputDir', target_dir)
                    job['mainFile'] = res.get('mainFile', '')
                    job['files'] = res.get('files', [])
                    job['stats'] = res.get('stats')
        except Exception as exc:
            import traceback
            traceback.print_exc()
            with _BLENDER_EXPORT_LOCK:
                job = _BLENDER_EXPORT_JOBS.get(job_id)
                if job:
                    job['status'] = 'error'
                    job['done'] = True
                    job['error'] = str(exc)

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    return jsonify({'success': True, 'jobId': job_id, 'outputDir': target_dir})


@app.route('/api/household/export_blender/status', methods=['GET'])
def api_household_export_blender_status():
    """Возвращает статус фоновой задачи экспорта в Blender."""
    job_id = (request.args.get('jobId') or '').strip()
    if not job_id:
        return jsonify({'success': False, 'error': 'Missing jobId'}), 400
    with _BLENDER_EXPORT_LOCK:
        job = _BLENDER_EXPORT_JOBS.get(job_id)
        if not job:
            return jsonify({'success': False, 'error': 'Job not found'}), 404
        return jsonify({'success': True, **job})


@app.route('/api/household/export_blender/open', methods=['POST'])
def api_household_export_blender_open():
    """Открывает папку с экспортированным симом в Проводнике Windows."""
    data = request.get_json(silent=True) or {}
    main_file = (data.get('mainFile') or '').strip()
    out_dir = (data.get('outputDir') or '').strip()
    target = main_file if (main_file and os.path.exists(main_file)) else out_dir
    if not target or not os.path.exists(target):
        return jsonify({'success': False, 'error': 'Target path not found'}), 404
    norm_t = os.path.normpath(target)
    try:
        if os.path.isfile(norm_t):
            subprocess.Popen(f'explorer.exe /select,"{norm_t}"', shell=True)
        else:
            os.startfile(norm_t)
        return jsonify({'success': True})
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 500


GLOBAL_MESH_REQ_ID = None

@app.route('/api/package/mesh')
def api_package_mesh():
    indexer.notify_user_activity(2.5)
    rel_path = (request.args.get('path') or '').strip()
    geom_inst_arg = (request.args.get('geom_instance') or '').strip()
    if geom_inst_arg:
        full = safe_join(rel_path)
        if not full or not os.path.isfile(full):
            return jsonify({'error': 'Файл не найден'}), 404
        try:
            g_int = int(geom_inst_arg.lower().replace('0x', ''), 16)
            lod_val = int(request.args.get('lod', 0))
        except Exception:
            return jsonify({'error': 'Некорректные параметры geom_instance/lod'}), 400
        payload = modinfo.geom_mesh_zsm(full, g_int, lod=lod_val)
        if payload and os.path.isfile(payload):
            return send_file(payload, mimetype='application/octet-stream')
        return jsonify({'error': 'GEOM not found'}), 404
    inst_arg = request.args.get('instance')
    target_inst = None
    if inst_arg:
        try:
            target_inst = int(inst_arg.lower().replace('0x', ''), 16)
        except Exception:
            target_inst = None
    info, err = _load_info(rel_path, target_inst=target_inst)
    if err:
        return err
    try:
        part_index = int(request.args.get('part', 0))
    except ValueError:
        part_index = 0
    if target_inst and info.parts:
        for p in info.parts:
            if p.key.instance == target_inst:
                part_index = p.index
                break
    try:
        lod = int(request.args.get('lod', 0))
    except ValueError:
        lod = 0
        
    global GLOBAL_MESH_REQ_ID
    is_preload = bool(request.args.get('is_preload'))
    req_id = request.args.get('req_id')
    req_id_int = None
    if req_id and not is_preload:
        try:
            req_id_int = int(req_id)
            if GLOBAL_MESH_REQ_ID is None or req_id_int > GLOBAL_MESH_REQ_ID:
                GLOBAL_MESH_REQ_ID = req_id_int
        except ValueError:
            pass

    # Add a check callback to pass to mesh_json if it supports it, 
    # or just check right before calling it.
    def check_aborted():
        return bool(not is_preload and req_id_int and GLOBAL_MESH_REQ_ID and GLOBAL_MESH_REQ_ID > req_id_int)
        
    if check_aborted():
        return jsonify({'aborted': True})

    matched_for_bt = None
    if info.parts:
        for p in info.parts:
            if getattr(p, 'index', None) == part_index:
                matched_for_bt = p
                break
        if matched_for_bt is None and 0 <= part_index < len(info.parts):
            matched_for_bt = info.parts[part_index]
        if matched_for_bt is None:
            matched_for_bt = info.parts[0]
    bt_val = getattr(getattr(matched_for_bt, 'part', None), 'body_type', None) if matched_for_bt else None
    is_tattoo_slot = (bt_val is not None) and ((45 <= int(bt_val) <= 54) or int(bt_val) == 113)

    if is_tattoo_slot:
        payload = None
        is_dummy = True
    else:
        payload = info.mesh_json(part_index, lod, check_aborted=check_aborted)

        if check_aborted():
            return jsonify({'aborted': True})

        # Ignore dummy meshes (e.g. tiny triangles used to satisfy EA cloning requirements)
        is_dummy = False
        if isinstance(payload, str):
            try:
                import struct, json
                with open(payload, 'rb') as f:
                    magic = f.read(4)
                    if magic == b'ZSM1':
                        json_len = struct.unpack('<I', f.read(4))[0]
                        header = json.loads(f.read(json_len).decode('utf-8'))
                        if not header.get('isBuildMode') and not header.get('isObject') and header.get('vertexCount', 0) < 15:
                            is_dummy = True
            except Exception:
                pass

    if payload is None or is_dummy:
        if info.parts and 0 <= part_index < len(info.parts):
            idx = part_index
            cur = info.parts[idx].to_json(info.pkg)
        elif info.parts:
            idx = max(0, min(part_index, len(info.parts) - 1))
            cur = info.parts[idx].to_json(info.pkg)
        else:
            idx = 0
            cur = None
        status = cur.get('meshStatus', 'none') if cur else 'none'
        
        from ts4 import enums
        is_overlay_cat = (enums.overlay_target(cur.get('bodyTypeName', '')) != 'unknown') if cur else False
        if is_overlay_cat or is_dummy:
            status = 'none'
            if cur:
                cur['meshStatus'] = 'none'
                if not cur.get('overlayTarget'):
                    cur['overlayTarget'] = enums.overlay_target(cur.get('bodyTypeName', ''))
                
        is_obj = cur.get('bodyTypeName') in ('object', 'wall', 'floor') if cur else False
        return jsonify({
            'isOverlay': (status in ('none', 'external')) and not is_obj,
            'meshStatus': status,
            'partIndex': idx,
            'part': cur,
            'positions': [], 'normals': [], 'uvs': [], 'indices': [],
            'vertexCount': 0, 'faceCount': 0, 'lodLevels': [],
            'declaredLodLevels': cur.get('declaredLodLevels', []) if cur else [],
            'isObject': is_obj,
        })
    
    # If it's a valid ZSM file, serve it directly!
    return send_file(payload, mimetype='application/octet-stream')


@app.route('/api/package/texture')
def api_package_texture():
    """Метаданные текстуры части: имя файла в кэше + размеры."""
    indexer.notify_user_activity(2.5)
    rel_path = (request.args.get('path') or '').strip()
    info, err = _load_info(rel_path)
    if err:
        return err
    try:
        part_index = int(request.args.get('part', 0))
    except ValueError:
        part_index = 0
    role = request.args.get('role') or 'DiffuseMap'
    if not info.parts:
        return jsonify({'error': 'В пакете нет частей с текстурами'}), 404
    part_index = max(0, min(part_index, len(info.parts) - 1))
    part = info.parts[part_index]
    if hasattr(part, 'resolve_textures'):
        part.resolve_textures(info.pkg)
        
    key = part.textures.get(role)
    if key is None:
        return jsonify({'error': 'Роль %s отсутствует' % role}), 404
    try:
        max_dim_arg = int(request.args.get('max_dim') or 0)
        max_dim = max_dim_arg if max_dim_arg > 0 else None
    except Exception:
        max_dim = None

    result = modinfo.texture_png(info.pkg, key, role, max_dim=max_dim)
    if result is None:
        return jsonify({'error': 'Не удалось декодировать текстуру'}), 415
    result['role'] = role
    result['partIndex'] = part_index
    result['url'] = '/api/texture/' + result['file']
    return jsonify(result)


def _texture_mime_from_bytes(raw_bytes, default_name=''):
    if raw_bytes and len(raw_bytes) >= 4:
        if raw_bytes[:4] == b'\x89PNG':
            return 'image/png'
        if raw_bytes[:4] == b'RIFF':
            return 'image/webp'
    return 'image/webp' if default_name.lower().endswith('.webp') else 'image/png'


@app.route('/api/package/texture_raw')
def api_package_texture_raw():
    indexer.notify_user_activity(2.5)
    role = request.args.get('role', 'DiffuseMap')

    # 0. Сверхбыстрый путь (0-1ms) без повторного разбора пакета и CAS-частей
    cache_file = request.args.get('cache_file')
    if cache_file and os.path.basename(cache_file) == cache_file:
        if role != 'DiffuseMap' and modinfo.is_negative_texture(cache_file):
            resp = jsonify({'error': f'Texture {role} is blank or unavailable'})
            resp.status_code = 404
            resp.headers['X-Texture-Blank'] = '1'
            return resp
        raw_bytes = modinfo.get_ram_texture_bytes(cache_file)
        if raw_bytes is not None:
            resp = Response(raw_bytes, mimetype=_texture_mime_from_bytes(raw_bytes, cache_file))
            resp.headers['Cache-Control'] = 'public, max-age=86400'
            return resp

        # Если фоновый поток прямо сейчас декодирует эту текстуру, ждем завершения
        modinfo.wait_in_flight_decode(cache_file, timeout=20.0)
        if role != 'DiffuseMap' and modinfo.is_negative_texture(cache_file):
            resp = jsonify({'error': f'Texture {role} is blank or unavailable'})
            resp.status_code = 404
            resp.headers['X-Texture-Blank'] = '1'
            return resp
        raw_bytes = modinfo.get_ram_texture_bytes(cache_file)
        if raw_bytes is not None:
            resp = Response(raw_bytes, mimetype=_texture_mime_from_bytes(raw_bytes, cache_file))
            resp.headers['Cache-Control'] = 'public, max-age=86400'
            return resp

        file_path = os.path.join(modinfo.CACHE_DIR, cache_file)
        if os.path.isfile(file_path) and os.path.getsize(file_path) > 0:
            mime = 'image/webp' if cache_file.lower().endswith('.webp') else 'image/png'
            try:
                resp = send_file(file_path, mimetype=mime)
                resp.headers['Cache-Control'] = 'public, max-age=86400'
                return resp
            except Exception:
                try:
                    with open(file_path, 'rb') as f:
                        f_data = f.read()
                    if f_data:
                        resp = Response(f_data, mimetype=_texture_mime_from_bytes(f_data, cache_file))
                        resp.headers['Cache-Control'] = 'public, max-age=86400'
                        return resp
                except Exception:
                    pass

    rel_path = (request.args.get('path') or '').strip()
    role = request.args.get('role', 'DiffuseMap')
    try:
        part_index = int(request.args.get('part', 0))
    except ValueError:
        part_index = 0
    inst_arg = request.args.get('instance')
    target_inst = None
    if inst_arg:
        try:
            target_inst = int(inst_arg.lower().replace('0x', ''), 16)
        except Exception:
            target_inst = None
        
    info, err = _load_info(rel_path, target_inst=target_inst)
    if err or not info or not info.parts:
        return send_from_directory(*DEFAULT_THUMB)
        
    if target_inst and info.parts:
        for p in info.parts:
            if getattr(p.key, 'instance', None) == target_inst:
                part_index = p.index
                break

    matched_part = None
    if info.parts:
        for p in info.parts:
            if getattr(p, 'index', None) == part_index:
                matched_part = p
                break
        if matched_part is None and 0 <= part_index < len(info.parts):
            matched_part = info.parts[part_index]
        if matched_part is None:
            matched_part = info.parts[0]
    part = matched_part
    
    if hasattr(part, 'resolve_textures'):
        part.resolve_textures(info.pkg)
        
    try:
        sub_index = int(request.args.get('subpart', -1))
    except ValueError:
        sub_index = -1

    key = None
    if sub_index >= 0 and hasattr(part, 'submesh_textures') and part.submesh_textures and sub_index < len(part.submesh_textures):
        key = part.submesh_textures[sub_index].get(role)
    if key is None:
        key = part.textures.get(role)
    if key is None:
        clean_role = role.split(' ')[0]
        if sub_index >= 0 and hasattr(part, 'submesh_textures') and part.submesh_textures and sub_index < len(part.submesh_textures):
            key = part.submesh_textures[sub_index].get(clean_role)
        if key is None:
            key = part.textures.get(clean_role)
    if key is None:
        return jsonify({'error': f'Texture role {role} not in part'}), 404
        
    try:
        max_dim_arg = int(request.args.get('max_dim') or 0)
        max_dim = max_dim_arg if max_dim_arg > 0 else None
    except Exception:
        max_dim = None

    result = modinfo.texture_png(info.pkg, key, role, max_dim=max_dim, fast_3d=True)
    if result is not None:
        file_name = result['file']

        # 1. Попытка отдать прямо из оперативной памяти (0ms delay)
        raw_bytes = modinfo.get_ram_texture_bytes(file_name)
        if raw_bytes is not None:
            resp = Response(raw_bytes, mimetype=_texture_mime_from_bytes(raw_bytes, file_name))
            resp.headers['Cache-Control'] = 'public, max-age=86400'
            return resp

        mime = 'image/webp' if file_name.lower().endswith('.webp') else 'image/png'
            
        # 2. Отдача с диска
        file_path = os.path.join(modinfo.CACHE_DIR, file_name)
        if os.path.isfile(file_path) and os.path.getsize(file_path) > 0:
            try:
                resp = send_file(file_path, mimetype=mime)
                resp.headers['Cache-Control'] = 'public, max-age=86400'
                return resp
            except Exception:
                try:
                    with open(file_path, 'rb') as f:
                        f_data = f.read()
                    if f_data:
                        resp = Response(f_data, mimetype=mime)
                        resp.headers['Cache-Control'] = 'public, max-age=86400'
                        return resp
                except Exception:
                    pass
            
    # Если это скин-деталь / оверлей волос без меша и БЕЗ текстуры (например, намеренно лысый оверлей),
    # можно отдать 1x1 прозрачный PNG, чтобы очистить оверлей на коже манекена.
    # Для 3D мешей или если ресурс был объявлен, отдаем 404, чтобы сработал fallback на цвет свотча.
    bt = getattr(part.part, 'body_type_name', '') if hasattr(part, 'part') else ''
    is_skin_overlay_only = (not hasattr(part, 'meshes') or not part.meshes) and (
        'bodyhair' in bt.lower() or 'facial_hair' in bt.lower() or 'facialhair' in bt.lower()
    )
    part_inst = getattr(getattr(part, 'key', None), 'instance', None)
    part_comp = getattr(part.part, 'composition_method', 0) if hasattr(part, 'part') else 0
    _nude_body_instances = {
        0x198c, 0x199b, 0x19a2, 0x19a0, 0x19ae, 0x199d, 0x1990, 0x19a3, 0x198f,
        0x46bd7, 0x46bd9, 0x30460, 0x169ca, 0x13df4, 0x5635, 0x13df5, 0x563a, 0x5602,
        0x47c51, 0x22f87, 0x206c7, 0x22f88, 0x206cc, 0x206d2, 0x45585, 0x45587, 0x45588,
    }
    part_name_low = (getattr(part.part, 'name', '') if hasattr(part, 'part') else '').lower()
    part_tags = getattr(part.part, 'tags', None) if hasattr(part, 'part') else None
    has_nude_tag = bool(part_tags and any(isinstance(t, (tuple, list)) and len(t) >= 1 and t[0] == 112 for t in part_tags))
    is_blank_skin_composited_part = (
        part_comp in (1, 3) and key is not None and info.pkg.read_key(key) is not None
    )
    is_nude_body_part = (
        role == 'DiffuseMap' and (
            has_nude_tag or
            part_inst in _nude_body_instances or
            is_blank_skin_composited_part or
            bool(re.search(r'(?:_nude\b|nudetop|nudebottom|nudeshoes|nudebody|top_nude|bottom_nude|shoes_nude|body_nude|_naked\b|bodeii|alluredr|allureacc)', f'{part_name_low} {rel_path.lower()}'))
        )
    )
    # Намеренно полностью прозрачная DiffuseMap у сабмеша многосоставного объекта
    # (например, скрытый клонированный каркас кровати у автономного матраса).
    sub_cache_name = modinfo._cache_name(info.pkg, key, role, max_dim=max_dim)
    is_intentional_blank_obj_submesh = (
        role == 'DiffuseMap'
        and sub_index >= 0
        and hasattr(part, 'submesh_textures')
        and part.submesh_textures
        and len(part.submesh_textures) > 1
        and modinfo.is_blank_transparent_texture(sub_cache_name)
    )
    if is_intentional_blank_obj_submesh:
        transparent_1x1_png = bytes.fromhex('89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360606060000000050001a5f645400000000049454e44ae426082')
        resp = Response(transparent_1x1_png, mimetype='image/png')
        resp.headers['Cache-Control'] = 'public, max-age=86400'
        resp.headers['X-Texture-Blank'] = '1'
        resp.headers['X-Texture-Transparent-Blank'] = '1'
        return resp

    if (is_skin_overlay_only and (key is None or getattr(key, 'instance', 0) == 0) and role == 'DiffuseMap') or is_nude_body_part:
        transparent_1x1_png = bytes.fromhex('89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360606060000000050001a5f645400000000049454e44ae426082')
        resp = Response(transparent_1x1_png, mimetype='image/png')
        resp.headers['Cache-Control'] = 'public, max-age=86400'
        resp.headers['X-Texture-Blank'] = '1'
        return resp

    resp = jsonify({'error': f'Texture {role} is blank or unavailable'})
    resp.status_code = 404
    resp.headers['X-Texture-Blank'] = '1'
    return resp


@app.route('/api/package/texture_png_export')
def api_package_texture_png_export():
    """Экспорт оригинальной текстуры из .package в чистый файл PNG без сжатия/потерь."""
    rel_path = (request.args.get('path') or '').strip()
    role = request.args.get('role', 'DiffuseMap')
    try:
        part_index = int(request.args.get('part', 0))
    except ValueError:
        part_index = 0
        
    try:
        sub_index = int(request.args.get('subpart', -1))
    except ValueError:
        sub_index = -1

    inst_arg = request.args.get('instance')
    target_inst = None
    if inst_arg:
        try:
            target_inst = int(inst_arg.lower().replace('0x', ''), 16)
        except Exception:
            target_inst = None
        
    info, err = _load_info(rel_path, target_inst=target_inst)
    if err or not info or not info.parts:
        return jsonify({'error': 'Пакет или часть не найдены'}), 404
        
    if target_inst and info.parts:
        for p in info.parts:
            if p.key.instance == target_inst:
                part_index = p.index
                break
    part_index = max(0, min(part_index, len(info.parts) - 1))
    part = info.parts[part_index]
    
    if hasattr(part, 'resolve_textures'):
        part.resolve_textures(info.pkg)
        
    key = None
    if sub_index >= 0 and hasattr(part, 'submesh_textures') and part.submesh_textures and sub_index < len(part.submesh_textures):
        key = part.submesh_textures[sub_index].get(role)
        
    if key is None:
        key = part.textures.get(role)
        
    if key is None:
        # Check by clean role name
        clean_role = role.split(' ')[0]
        if sub_index >= 0 and hasattr(part, 'submesh_textures') and part.submesh_textures and sub_index < len(part.submesh_textures):
            key = part.submesh_textures[sub_index].get(clean_role)
        if key is None:
            key = part.textures.get(clean_role)
            
    if key is None:
        return jsonify({'error': f'Текстура для роли {role} не найдена'}), 404
        
    res = modinfo.read_resource(info.pkg, key)
    data, _ = res if res else (None, None)
    if not data:
        for idx_name in ('mods', 'mods_default', 'game'):
            if gameindex.state_of(idx_name).running:
                import time
                for _ in range(20):
                    time.sleep(0.1)
                    res = modinfo.read_resource(info.pkg, key)
                    data, _ = res if res else (None, None)
                    if data:
                        break
                if data:
                    break
    if not data:
        return jsonify({'error': 'Не удалось прочитать ресурс текстуры из пакета'}), 404
        
    img = modinfo._decode_for_role(data, role)
    if img is None:
        return jsonify({'error': 'Не удалось декодировать изображение'}), 500
        
    img = img.convert('RGBA')
    if role in ('DiffuseMap', 'ShadowMap'):
        img = modinfo._clear_transparent_color(img)
    elif role == 'EmissionMap':
        img = modinfo._normalize_emission_alpha(img)
        
    from io import BytesIO
    buf = BytesIO()
    img.save(buf, format='PNG', compress_level=6)
    png_bytes = buf.getvalue()
    
    pkg_name = os.path.splitext(os.path.basename(rel_path))[0]
    safe_pkg_name = "".join(c for c in pkg_name if c.isalnum() or c in (' ', '_', '-')).strip() or "texture"
    clean_role_name = role.replace(' ', '_').replace('(', '').replace(')', '')
    download_filename = f"{safe_pkg_name}_{clean_role_name}.png"
    
    resp = Response(png_bytes, mimetype='image/png')
    resp.headers['Content-Disposition'] = f'attachment; filename="{download_filename}"'
    resp.headers['Cache-Control'] = 'no-cache'
    return resp


GLOBAL_TEX_REQ_ID = None

@app.route('/api/package/textures')
def api_package_textures():
    """Все роли карт части сразу — для материала в 3D."""
    indexer.notify_user_activity(2.5)
    if (request.args.get('geom_instance') or '').strip():
        return jsonify({'partIndex': 0, 'maps': {}, 'mapsArray': [], 'bodyMask': None})
    rel_path = (request.args.get('path') or '').strip()
    inst_arg = request.args.get('instance')
    target_inst = None
    if inst_arg:
        try:
            target_inst = int(inst_arg.lower().replace('0x', ''), 16)
        except Exception:
            target_inst = None

    info, err = _load_info(rel_path, target_inst=target_inst)
    if err:
        return err
    try:
        part_index = int(request.args.get('part', 0))
    except ValueError:
        part_index = 0
    if target_inst and info.parts:
        for p in info.parts:
            if p.key.instance == target_inst:
                part_index = p.index
                break
        
    global GLOBAL_TEX_REQ_ID
    is_preload = bool(request.args.get('is_preload'))
    req_id = request.args.get('req_id')
    req_id_int = None
    if req_id and not is_preload:
        try:
            req_id_int = int(req_id)
            if GLOBAL_TEX_REQ_ID is None or req_id_int > GLOBAL_TEX_REQ_ID:
                GLOBAL_TEX_REQ_ID = req_id_int
        except ValueError:
            pass
            
    if not is_preload and req_id_int and GLOBAL_TEX_REQ_ID and GLOBAL_TEX_REQ_ID > req_id_int:
        return jsonify({'aborted': True})
    maps = {}
    if not info.parts:
        return jsonify({'error': 'В пакете нет частей'}), 404

    matched_part = None
    if info.parts:
        for p in info.parts:
            if getattr(p, 'index', None) == part_index:
                matched_part = p
                break
        if matched_part is None and 0 <= part_index < len(info.parts):
            matched_part = info.parts[part_index]
        if matched_part is None:
            matched_part = info.parts[0]
    part = matched_part
    part_index = getattr(part, 'index', part_index)
    
    if hasattr(part, 'resolve_textures'):
        part.resolve_textures(info.pkg)
        
    import urllib.parse
    pkg_base = os.path.splitext(os.path.basename(rel_path))[0]
    safe_pkg_base = "".join(c for c in pkg_base if c.isalnum() or c in (' ', '_', '-')).strip() or "texture"
    pkg_mtime = int(getattr(info.pkg, 'mtime', 0))
    inst_param = f"&instance={hex(target_inst)}" if target_inst else ""
    try:
        max_dim_arg = int(request.args.get('max_dim') or 0)
        max_dim = max_dim_arg if max_dim_arg > 0 else None
    except Exception:
        max_dim = None
    md_param = f"&max_dim={max_dim}" if max_dim else ""
    sec_max_dim = max_dim if max_dim else 2048
    sec_md_param = f"&max_dim={sec_max_dim}" if sec_max_dim else ""

    # Пре-декод DiffuseMap с высшим приоритетом (вторичные карты подгружаются отдельно после DiffuseMap)
    has_valid_part_emission = _locate_valid_emission(info.pkg, getattr(part, 'textures', None), max_dim=sec_max_dim)[0] is not None
    if has_valid_part_emission:
        maps['hasEmission'] = True

    diff_key = part.textures.get('DiffuseMap')
    diff_future = None
    secondary_jobs = []
    diff_missing_unresolvable = False
    if diff_key and getattr(diff_key, 'instance', 0) != 0:
        c_name = modinfo._cache_name(info.pkg, diff_key, 'DiffuseMap', max_dim=max_dim)
        is_cached = (modinfo.get_ram_texture_bytes(c_name) is not None or (os.path.isfile(os.path.join(modinfo.CACHE_DIR, c_name)) and os.path.getsize(os.path.join(modinfo.CACHE_DIR, c_name)) > 0))
        if not is_cached and modinfo.locate_resource(info.pkg, diff_key)[0] is None:
            diff_missing_unresolvable = True
            if not has_valid_part_emission:
                maps['missingDiffuse'] = True
                maps['missingDiffuseReason'] = 'unresolvable'
        elif not is_cached:
            def _run_diff(pkg=info.pkg, dk=diff_key, md=max_dim, rid=req_id_int, preload=is_preload):
                if not preload and rid and GLOBAL_TEX_REQ_ID and GLOBAL_TEX_REQ_ID > rid:
                    return None
                return modinfo.texture_png(pkg, dk, 'DiffuseMap', md, fast_3d=(not preload))
            target_exec = image_executor if is_preload else diffuse_3d_executor
            if target_exec is not None:
                diff_future = target_exec.submit(_run_diff)
            else:
                threading.Thread(target=_run_diff, daemon=True).start()
    elif not has_valid_part_emission:
        maps['missingDiffuse'] = True
        maps['missingDiffuseReason'] = 'none'

    for role, key in part.textures.items():
        if role in ('isGlass', 'isMirror'):  # not a real texture role, only relevant in mapsArray
            continue
        if role == 'DiffuseMap' and (diff_missing_unresolvable or not key or getattr(key, 'instance', 0) == 0):
            continue
        role_md = max_dim if role == 'DiffuseMap' else sec_max_dim
        role_md_param = md_param if role == 'DiffuseMap' else sec_md_param
        c_name = modinfo._cache_name(info.pkg, key, role, max_dim=role_md)
        if role != 'DiffuseMap' and modinfo.is_negative_texture(c_name):
            continue
        # Если файл уже в RAM или на диске (>0 байт), отдаём прямой мгновенный URL /api/texture/<name>
        if modinfo.get_ram_texture_bytes(c_name) is not None or (os.path.isfile(os.path.join(modinfo.CACHE_DIR, c_name)) and os.path.getsize(os.path.join(modinfo.CACHE_DIR, c_name)) > 0):
            url = f"/api/texture/{c_name}?v={pkg_mtime}"
        else:
            url = f"/api/package/texture_raw?path={urllib.parse.quote(rel_path)}&part={part_index}&role={role}{inst_param}&cache_file={c_name}{role_md_param}&v={pkg_mtime}"
            # Пре-декод вторичных карт запускается ПОСЛЕ DiffuseMap, чтобы не замедлять первый показ модели
            if role in ('NormalMap', 'SpecularMap', 'SpecularMask', 'ShadowMap', 'EmissionMap') and key and getattr(key, 'instance', 0) != 0:
                secondary_jobs.append((key, role, role_md))
        download_url = f"/api/package/texture_png_export?path={urllib.parse.quote(rel_path)}&part={part_index}&role={role}{inst_param}&v={pkg_mtime}"
        maps[role] = {
            'url': url,
            'download_url': download_url,
            'file': f"{safe_pkg_base}_{role}.png",
            'cache_file': c_name,
            'width': 0,
            'height': 0
        }
        
    mapsArray = []
    if secondary_jobs:
        def _submit_secondary(_f=None, pkg=info.pkg, jobs=tuple(secondary_jobs), rid=req_id_int, preload=is_preload):
            if not preload and rid and GLOBAL_TEX_REQ_ID and GLOBAL_TEX_REQ_ID > rid:
                return
            for k, r, r_md in jobs:
                try:
                    def _run_sec(pkg_o=pkg, tex_k=k, role_r=r, md_v=r_md, req_i=rid, pre=preload):
                        if not pre and req_i and GLOBAL_TEX_REQ_ID and GLOBAL_TEX_REQ_ID > req_i:
                            return None
                        return modinfo.texture_png(pkg_o, tex_k, role_r, md_v, fast_3d=(not pre))
                    if image_executor is not None:
                        image_executor.submit(_run_sec)
                    else:
                        threading.Thread(target=_run_sec, daemon=True).start()
                except Exception:
                    pass
        if diff_future is not None:
            diff_future.add_done_callback(_submit_secondary)
        else:
            _submit_secondary()
    if hasattr(part, 'submesh_textures') and part.submesh_textures:
        diff_keys_to_predecode = []
        for sub_idx, subTex in enumerate(part.submesh_textures):
            subMaps = {}
            has_sub_diff = False
            has_valid_sub_emission = has_valid_part_emission or (_locate_valid_emission(info.pkg, subTex, max_dim=sec_max_dim)[0] is not None)
            if has_valid_sub_emission:
                subMaps['hasEmission'] = True
            for role, key in subTex.items():
                if role == 'isGlass':
                    subMaps['isGlass'] = True
                    continue
                if role == 'isMirror':
                    subMaps['isMirror'] = True
                    continue
                if role == 'alphaFromDiffuse':
                    subMaps['alphaFromDiffuse'] = True
                    continue
                if role == 'DiffuseMap':
                    has_sub_diff = True
                    if not key or getattr(key, 'instance', 0) == 0:
                        if not has_valid_sub_emission:
                            subMaps['missingDiffuse'] = True
                            subMaps['missingDiffuseReason'] = 'none'
                        continue
                role_md = max_dim if role == 'DiffuseMap' else sec_max_dim
                role_md_param = md_param if role == 'DiffuseMap' else sec_md_param
                c_name = modinfo._cache_name(info.pkg, key, role, max_dim=role_md)
                if role != 'DiffuseMap' and modinfo.is_negative_texture(c_name):
                    continue
                is_sub_cached = (modinfo.get_ram_texture_bytes(c_name) is not None or (os.path.isfile(os.path.join(modinfo.CACHE_DIR, c_name)) and os.path.getsize(os.path.join(modinfo.CACHE_DIR, c_name)) > 0))
                if role == 'DiffuseMap':
                    if not is_sub_cached and modinfo.locate_resource(info.pkg, key)[0] is None:
                        if not has_valid_sub_emission:
                            subMaps['missingDiffuse'] = True
                            subMaps['missingDiffuseReason'] = 'unresolvable'
                        continue
                    elif not is_sub_cached:
                        diff_keys_to_predecode.append((key, role))
                if is_sub_cached:
                    url = f"/api/texture/{c_name}?v={pkg_mtime}"
                else:
                    url = f"/api/package/texture_raw?path={urllib.parse.quote(rel_path)}&part={part_index}&subpart={sub_idx}&role={role}{inst_param}&cache_file={c_name}{role_md_param}&v={pkg_mtime}"
                download_url = f"/api/package/texture_png_export?path={urllib.parse.quote(rel_path)}&part={part_index}&subpart={sub_idx}&role={role}{inst_param}&v={pkg_mtime}"
                file_name = f"{safe_pkg_base}_{role}_mesh{sub_idx}.png" if len(part.submesh_textures) > 1 else f"{safe_pkg_base}_{role}.png"
                subMaps[role] = {
                    'url': url,
                    'download_url': download_url,
                    'file': file_name,
                    'cache_file': c_name,
                    'width': 0,
                    'height': 0
                }
            if not has_sub_diff and not has_valid_sub_emission:
                subMaps['missingDiffuse'] = True
                subMaps['missingDiffuseReason'] = 'none'

            mapsArray.append(subMaps)

        if diff_keys_to_predecode:
            def _bg_submesh_predecode(pkg, items, md, rid=req_id_int, preload=is_preload):
                for k, r in items:
                    if not preload and rid and GLOBAL_TEX_REQ_ID and GLOBAL_TEX_REQ_ID > rid:
                        break
                    try:
                        modinfo.texture_png(pkg, k, r, max_dim=md, fast_3d=(not preload))
                    except Exception:
                        pass
            target_exec = image_executor if is_preload else diffuse_3d_executor
            if target_exec is not None:
                target_exec.submit(_bg_submesh_predecode, info.pkg, diff_keys_to_predecode, max_dim)
            else:
                threading.Thread(target=_bg_submesh_predecode, args=(info.pkg, diff_keys_to_predecode, max_dim), daemon=True).start()

    if not getattr(info, 'is_merged', False) and rel_path and getattr(info, 'pkg', None) is not None:
        try:
            any_missing_diff = bool(maps.get('missingDiffuse')) or any(
                isinstance(sm, dict) and sm.get('missingDiffuse') and not sm.get('isGlass') and not sm.get('isMirror')
                for sm in mapsArray
            )
            if any_missing_diff:
                pkg_path = getattr(info.pkg, 'path', None)
                if pkg_path and os.path.isfile(pkg_path):
                    st_p = os.stat(pkg_path)
                    cache_db.set_missing_tex_cache_one(rel_path, float(st_p.st_mtime), int(st_p.st_size), True)
                else:
                    cache_db.set_missing_tex_cache_one(
                        rel_path,
                        float(getattr(info.pkg, 'mtime', 0.0) or 0.0),
                        int(getattr(info.pkg, 'size', 0) or 0),
                        True,
                    )
        except Exception:
            pass

    return jsonify({'partIndex': part_index, 'maps': maps, 'mapsArray': mapsArray,
                    'bodyMask': None})


@app.route('/api/sim/ww_anatomy', methods=['GET'])
def api_sim_ww_anatomy():
    """Возвращает стандартные меши и кости гениталий из WickedWhims, если мод установлен в Mods."""
    mods_dir = current_mods_dir or load_mods_dir() or ''
    if request.args.get('refresh') in ('1', 'true', 'yes'):
        ww_anatomy.clear_cache()
    info = ww_anatomy.find_ww_anatomy(mods_dir)
    if not info or not info.get('installed'):
        return jsonify({'installed': False, 'relPath': None, 'parts': {}, 'rigBones': []})
    return jsonify({
        'installed': True,
        'relPath': info.get('relPath'),
        'parts': info.get('parts') or {},
        'rigBones': info.get('rigBones') or [],
    })


@app.route('/api/texture/<name>')
def api_texture_file(name):
    """Отдача декодированного WebP/PNG из оперативной памяти или дискового кэша."""
    if not (name.endswith('.webp') or name.endswith('.png')) or '/' in name or '\\' in name:
        return jsonify({'error': 'Недопустимое имя'}), 400
        
    mime = 'image/webp' if name.endswith('.webp') else 'image/png'
    
    # 1. Попытка отдать прямо из RAM
    raw_bytes = modinfo.get_ram_texture_bytes(name)
    if raw_bytes is not None:
        response = Response(raw_bytes, mimetype=_texture_mime_from_bytes(raw_bytes, name))
        response.headers['Cache-Control'] = 'public, max-age=86400'
        return response

    # 2. Ожидание завершения фонового декодирования, если текстура декодируется прямо сейчас
    modinfo.wait_in_flight_decode(name, timeout=8.0)
    raw_bytes = modinfo.get_ram_texture_bytes(name)
    if raw_bytes is not None:
        response = Response(raw_bytes, mimetype=_texture_mime_from_bytes(raw_bytes, name))
        response.headers['Cache-Control'] = 'public, max-age=86400'
        return response
        
    # 3. Отдача с диска
    path = os.path.join(modinfo.CACHE_DIR, name)
    if not (os.path.isfile(path) and os.path.getsize(path) > 0):
        return jsonify({'error': 'Не найдено'}), 404
    try:
        response = send_file(path, mimetype=mime)
        response.headers['Cache-Control'] = 'public, max-age=86400'
        return response
    except Exception:
        try:
            with open(path, 'rb') as f:
                f_data = f.read()
            if f_data:
                response = Response(f_data, mimetype=mime)
                response.headers['Cache-Control'] = 'public, max-age=86400'
                return response
        except Exception:
            pass
    return jsonify({'error': 'Не найдено'}), 404


@app.route('/api/tattoo/save', methods=['POST'])
def api_tattoo_save():
    try:
        data = request.json
        if not data or 'image' not in data:
            return jsonify({'error': 'No image data provided'}), 400
        
        b64 = data['image']
        if ',' in b64:
            b64 = b64.split(',')[1]
            
        import base64
        img_data = base64.b64decode(b64)
        
        import os, uuid
        from ts4 import tattoo_maker
        
        # Read options from request
        options = {
            'body_type': int(data.get('body_type', 51)),
            'composition_method': int(data.get('composition_method', 1)),
            'ages_flags': int(data.get('ages_flags', 0x0078)),
            'gender_flags': int(data.get('gender_flags', 0x3000)),
            'author': data.get('author', 'Creator'),
            'swatch_color': data.get('swatch_color', '#000000'),
            'male_thumbnail': data.get('male_thumbnail'),
            'female_thumbnail': data.get('female_thumbnail')
        }
        
        out_file = data.get('out_file') or data.get('save_path') or data.get('filePath')
        if not out_file:
            clean_author = "".join(c for c in options.get('author', 'Creator') if c.isalnum() or c in ('_', '-')) or 'Creator'
            out_file = ask_save_filename_dialog(
                title='Сохранить мод татуировки',
                initialfile=f"{clean_author}_Tattoo_{uuid.uuid4().hex[:6]}.package",
                defaultextension=".package",
                filetypes=[("Sims 4 Package (*.package)", "*.package"), ("All Files (*.*)", "*.*")]
            )
            
        if not out_file:
            return jsonify({'canceled': True}), 200
        
        # Save temp png
        tmp_dir = os.path.join(USER_DATA_DIR, 'tmp')
        os.makedirs(tmp_dir, exist_ok=True)
        tmp_png = os.path.join(tmp_dir, f'tattoo_{uuid.uuid4().hex}.png')
        with open(tmp_png, 'wb') as f:
            f.write(img_data)
            
        err = tattoo_maker.create_tattoo_package(tmp_png, out_file, options)
        if os.path.exists(tmp_png):
            os.remove(tmp_png)
            
        if err:
            fake_exc = PermissionError(err) if ('Permission denied' in err or 'Отказано' in err or 'WinError' in err) else Exception(err)
            payload = _file_op_error_payload(fake_exc, rel_path=out_file)
            payload['error'] = err
            return jsonify(payload), (423 if payload.get('locked') else 500)
            
        try:
            from ts4 import history, enums
            file_size = os.path.getsize(out_file) if os.path.isfile(out_file) else 0
            body_type_id = options.get('body_type', 51)
            body_type_name = enums.BODY_TYPES.get(body_type_id, str(body_type_id))
            history.log_action(
                action_type='tattoo_package_create',
                category='tattoo',
                title='Создание мода татуировки (.package)',
                target_path=out_file,
                target_full_path=out_file,
                target_name=os.path.basename(out_file),
                details={
                    'author': options.get('author'),
                    'body_type': body_type_id,
                    'body_type_name': body_type_name,
                    'file_size': file_size,
                    'swatch_color': options.get('swatch_color')
                }
            )
        except Exception:
            pass

        return jsonify({'success': True, 'file': out_file})
        
    except Exception as e:
        import traceback
        traceback.print_exc()
        return _file_op_error_response(e, (request.json or {}).get('out_file'))


@app.route('/api/package/save_preview_image', methods=['POST'])
def api_package_save_preview_image():
    """Сохранение изображения превью в файл, выбранный пользователем."""
    try:
        data = request.json or {}
        file_path = data.get('filePath')
        b64 = data.get('imageBase64')
        if not file_path or not b64:
            return jsonify({'error': 'Не указан путь к файлу или данные изображения'}), 400
        if ',' in b64:
            b64 = b64.split(',', 1)[1]
        import base64
        img_data = base64.b64decode(b64)
        parent_dir = os.path.dirname(os.path.abspath(file_path))
        if parent_dir:
            os.makedirs(parent_dir, exist_ok=True)
        with open(file_path, 'wb') as f:
            f.write(img_data)
        return jsonify({'success': True, 'file': file_path})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


@app.route('/api/package/embed_thumbnail', methods=['POST'])
def api_package_embed_thumbnail():
    """Встраивание превью 104x148 напрямую в указанный .package файл."""
    try:
        data = request.json or {}
        rel_path = (data.get('path') or '').strip()
        b64 = data.get('imageBase64')
        if not rel_path or not b64:
            return jsonify({'error': 'Не указан путь к моду или данные изображения'}), 400

        full_path = safe_join(rel_path)
        if not full_path or not os.path.isfile(full_path):
            return jsonify({'error': 'Файл мода не найден'}), 404

        from ts4 import thumb_embedder
        res = thumb_embedder.embed_thumbnail_into_package(full_path, b64)

        # Очищаем кэши SQLite для данного файла
        try:
            cache_db.invalidate_cache(rel_path)
            cache_db.invalidate_cache(full_path)
        except Exception:
            pass

        return jsonify({
            'success': True,
            'path': rel_path,
            'entriesAdded': res.get('entriesAdded', 0)
        })
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify(_file_op_error_payload(e, (request.json or {}).get('path'))), 500


@app.route('/api/cas/meta', methods=['GET'])
def api_cas_meta():
    """Получение категорий, параметров и тегов CAS-предмета."""
    try:
        rel_path = (request.args.get('path') or request.args.get('file') or '').strip()
        if not rel_path:
            return jsonify({'success': False, 'error': 'Не указан путь к моду'}), 400

        full_path = safe_join(rel_path)
        if not full_path or not os.path.isfile(full_path):
            if os.path.isabs(rel_path) and os.path.isfile(rel_path):
                full_path = rel_path
            else:
                return jsonify({'success': False, 'error': 'Файл мода не найден'}), 404

        from ts4 import cas_editor
        casp_insts_param = request.args.get('casp_instances') or request.args.get('instances')
        casp_instances = [x.strip() for x in str(casp_insts_param).split(',') if x.strip()] if casp_insts_param else None
        meta = cas_editor.get_cas_meta(full_path, casp_instances=casp_instances)
        if not meta or not meta.get('success'):
            return jsonify({'success': False, 'error': 'В пакете не найдены CAS-компоненты'}), 404

        meta['path'] = rel_path
        return jsonify(meta)
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify(_file_op_error_payload(e, request.args.get('path'))), 500


@app.route('/api/cas/save_meta', methods=['POST'])
def api_cas_save_meta():
    """Сохранение категорий и тегов ко всем раскраскам CAS-предмета."""
    try:
        data = request.json or {}
        rel_path = (data.get('path') or data.get('filePath') or '').strip()
        if not rel_path:
            return jsonify({'success': False, 'error': 'Не указан путь к моду'}), 400

        full_path = safe_join(rel_path)
        if not full_path or not os.path.isfile(full_path):
            if os.path.isabs(rel_path) and os.path.isfile(rel_path):
                full_path = rel_path
            else:
                return jsonify({'success': False, 'error': 'Файл мода не найден'}), 404

        from ts4 import cas_editor
        updates = data.get('updates') or data
        casp_instances = data.get('casp_instances') or (updates.get('casp_instances') if isinstance(updates, dict) else None)
        res = cas_editor.save_cas_meta_to_package(full_path, updates, casp_instances=casp_instances)

        # Очищаем кэши SQLite для данного файла
        try:
            cache_db.invalidate_cache(rel_path)
            cache_db.invalidate_cache(full_path)
            if current_mods_dir:
                game_catalog.reindex_single_file(current_mods_dir, rel_path)
        except Exception:
            pass

        try:
            from ts4 import history
            history.log_action(
                action_type='cas_meta_edit',
                category='tags',
                title='Редактирование тегов CAS',
                target_path=rel_path,
                target_full_path=full_path,
                target_name=os.path.basename(full_path),
                details={
                    'swatches_patched': res.get('patchedSwatches', 0),
                    'categories': (updates.get('categories') if isinstance(updates, dict) else None),
                    'gender': (updates.get('gender') if isinstance(updates, dict) else None),
                    'age': (updates.get('age') if isinstance(updates, dict) else None)
                }
            )
        except Exception:
            pass

        return jsonify(res)
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify(_file_op_error_payload(e, (request.json or {}).get('path'))), 500


@app.route('/api/object/meta', methods=['GET'])
def api_object_meta():
    """Получение категорий, параметров, стилей и цены предмета Build/Buy."""
    try:
        rel_path = (request.args.get('path') or request.args.get('file') or '').strip()
        if not rel_path:
            return jsonify({'success': False, 'error': 'Не указан путь к моду'}), 400

        full_path = safe_join(rel_path)
        if not full_path or not os.path.isfile(full_path):
            if os.path.isabs(rel_path) and os.path.isfile(rel_path):
                full_path = rel_path
            else:
                return jsonify({'success': False, 'error': 'Файл мода не найден'}), 404

        from ts4 import buildbuy_editor
        cobj_insts_param = request.args.get('cobj_instances') or request.args.get('instances')
        cobj_instances = [x.strip() for x in str(cobj_insts_param).split(',') if x.strip()] if cobj_insts_param else None
        sub_idx_param = request.args.get('sub_index')
        sub_name_param = request.args.get('sub_name') or request.args.get('submod_name')
        meta = buildbuy_editor.get_object_meta(
            full_path,
            cobj_instances=cobj_instances,
            sub_index=sub_idx_param,
            sub_mod_name=sub_name_param
        )
        if not meta or not meta.get('success'):
            return jsonify({'success': False, 'error': (meta or {}).get('error', 'В пакете не найдены Build/Buy компоненты')}), 404

        meta['path'] = rel_path
        return jsonify(meta)
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify(_file_op_error_payload(e, request.args.get('path'))), 500


@app.route('/api/object/save_meta', methods=['POST'])
def api_object_save_meta():
    """Сохранение категорий, тегов и цены ко всем расцветкам предмета Build/Buy."""
    try:
        data = request.json or {}
        rel_path = (data.get('path') or data.get('filePath') or '').strip()
        if not rel_path:
            return jsonify({'success': False, 'error': 'Не указан путь к моду'}), 400

        full_path = safe_join(rel_path)
        if not full_path or not os.path.isfile(full_path):
            if os.path.isabs(rel_path) and os.path.isfile(rel_path):
                full_path = rel_path
            else:
                return jsonify({'success': False, 'error': 'Файл мода не найден'}), 404

        from ts4 import buildbuy_editor
        updates = data.get('updates') or data
        cobj_instances = data.get('cobj_instances') or (updates.get('cobj_instances') if isinstance(updates, dict) else None)
        sub_index = data.get('sub_index')
        if sub_index is None and isinstance(updates, dict):
            sub_index = updates.get('sub_index')
        sub_name = data.get('sub_name') or data.get('submod_name')
        if not sub_name and isinstance(updates, dict):
            sub_name = updates.get('sub_name') or updates.get('submod_name')
        res = buildbuy_editor.save_object_meta_to_package(
            full_path,
            updates,
            cobj_instances=cobj_instances,
            sub_index=sub_index,
            sub_mod_name=sub_name
        )

        # Очищаем кэши SQLite для данного файла
        try:
            cache_db.invalidate_cache(rel_path)
            cache_db.invalidate_cache(full_path)
            if current_mods_dir:
                game_catalog.reindex_single_file(current_mods_dir, rel_path)
        except Exception:
            pass

        try:
            from ts4 import history
            history.log_action(
                action_type='buildbuy_meta_edit',
                category='tags',
                title='Редактирование тегов Build/Buy',
                target_path=rel_path,
                target_full_path=full_path,
                target_name=os.path.basename(full_path),
                details={
                    'swatches_patched': res.get('patchedSwatches', 0),
                    'new_price': res.get('newPrice'),
                    'rooms': (updates.get('rooms') if isinstance(updates, dict) else None),
                    'functions': (updates.get('functions') if isinstance(updates, dict) else None),
                    'styles': (updates.get('styles') if isinstance(updates, dict) else None)
                }
            )
        except Exception:
            pass

        return jsonify(res)
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify(_file_op_error_payload(e, (request.json or {}).get('path'))), 500


@app.route('/api/buildbuy/update_inline_meta', methods=['POST'])
def api_buildbuy_update_inline_meta():
    """Быстрое inline-редактирование названия, описания (для выбранного языка STBL) и цены Build/Buy объекта."""
    try:
        data = request.get_json(silent=True) or {}
        rel_path = (data.get('path') or '').strip()
        if not rel_path:
            return jsonify({'success': False, 'error': 'Не указан путь к моду'}), 400

        full_path = safe_join(rel_path)
        if not full_path or not os.path.isfile(full_path):
            if os.path.isabs(rel_path) and os.path.isfile(rel_path):
                full_path = rel_path
            else:
                return jsonify({'success': False, 'error': 'Файл мода не найден'}), 404

        lang_code = data.get('langCode')
        new_name = data.get('name')
        new_desc = data.get('description')
        new_price = data.get('price')
        cobj_instances = data.get('cobjInstances') or data.get('cobj_instances')
        sub_index = data.get('subIndex')
        sub_name = data.get('subName')

        import struct
        from ts4 import buildbuy_editor, stbl

        result_price = None
        if new_price is not None and str(new_price).strip() != '':
            try:
                p_int = max(0, int(new_price))
                price_res = buildbuy_editor.save_object_meta_to_package(
                    full_path,
                    {'price': p_int},
                    cobj_instances=cobj_instances,
                    sub_index=sub_index,
                    sub_mod_name=sub_name,
                )
                result_price = price_res.get('newPrice', p_int)
            except Exception as pe:
                return jsonify({'success': False, 'error': f'Ошибка обновления цены: {pe}'}), 500

        if lang_code is not None and (new_name is not None or new_desc is not None):
            try:
                lang_int = int(lang_code)
            except Exception:
                lang_int = 0

            pkg = stbl.open_package(full_path)
            if not pkg:
                return jsonify({'success': False, 'error': 'Не удалось открыть .package'}), 500

            target_cobj_set = set()
            if isinstance(cobj_instances, list):
                for ci in cobj_instances:
                    try:
                        s_ci = str(ci).strip()
                        target_cobj_set.add(int(s_ci, 16) if s_ci.lower().startswith('0x') else int(s_ci))
                    except Exception:
                        pass

            name_hashes = set()
            desc_hashes = set()
            for entry in pkg.entries:
                if entry.type == 0x319E4F1D:  # COBJ
                    if target_cobj_set and int(entry.instance) not in target_cobj_set:
                        continue
                    raw = pkg.read(entry)
                    if raw and len(raw) >= 16:
                        nh, dh = struct.unpack_from('<II', raw, 8)
                        if nh:
                            name_hashes.add(nh)
                        if dh:
                            desc_hashes.add(dh)

            if name_hashes or desc_hashes:
                tables = stbl.get_package_stbl_tables(pkg, sub_name=sub_name, sub_index=sub_index) or []
                lang_tables = [t for t in tables if int(t.get('lang_code', -1)) == lang_int]
                updated_tables = []
                matched_name_in_existing = False
                matched_desc_in_existing = False

                for tbl in lang_tables:
                    entries = list(tbl.get('entries') or [])
                    key_map = {}
                    for idx_e, ent in enumerate(entries):
                        k = ent.get('key')
                        if isinstance(k, str):
                            k = int(k, 16 if k.lower().startswith('0x') else 10)
                        key_map[int(k)] = idx_e

                    tbl_changed = False
                    if new_name is not None:
                        for nh in name_hashes:
                            if nh in key_map:
                                entries[key_map[nh]]['value'] = str(new_name)
                                matched_name_in_existing = True
                                tbl_changed = True
                    if new_desc is not None:
                        for dh in desc_hashes:
                            if dh in key_map:
                                entries[key_map[dh]]['value'] = str(new_desc)
                                matched_desc_in_existing = True
                                tbl_changed = True

                    if tbl_changed:
                        tbl['entries'] = entries
                        updated_tables.append(tbl)

                if lang_tables and ((new_name is not None and not matched_name_in_existing and name_hashes) or (new_desc is not None and not matched_desc_in_existing and desc_hashes)):
                    fallback_tbl = lang_tables[0]
                    entries = list(fallback_tbl.get('entries') or [])
                    if new_name is not None and not matched_name_in_existing:
                        for nh in name_hashes:
                            entries.append({'key': nh, 'value': str(new_name)})
                    if new_desc is not None and not matched_desc_in_existing:
                        for dh in desc_hashes:
                            entries.append({'key': dh, 'value': str(new_desc)})
                    fallback_tbl['entries'] = entries
                    if fallback_tbl not in updated_tables:
                        updated_tables.append(fallback_tbl)

                if updated_tables:
                    ok, err = stbl.save_package_stbl_tables(full_path, updated_tables, backup=False)
                    if not ok:
                        return jsonify({'success': False, 'error': err or 'STBL save error'}), 500

        try:
            cache_db.invalidate_cache(rel_path)
            cache_db.invalidate_cache(full_path)
        except Exception:
            pass

        try:
            from ts4 import history
            history.log_action(
                action_type='buildbuy_meta_edit',
                category='tags',
                title='Редактирование свойств объекта',
                target_path=rel_path,
                target_full_path=full_path,
                target_name=os.path.basename(full_path),
                details={
                    'new_price': result_price,
                    'lang_code': lang_code,
                    'name': new_name,
                },
                status='success',
            )
        except Exception:
            pass

        return jsonify({
            'success': True,
            'price': result_price,
            'langCode': str(lang_code) if lang_code is not None else None,
            'name': new_name,
            'description': new_desc,
        })
    except Exception as e:
        return jsonify(_file_op_error_payload(e, (request.json or {}).get('path'))), 500


@app.route('/api/package/pose/save', methods=['POST'])
def api_package_pose_save():
    """Сохранение названия, описания и превью позы в .package файл."""
    try:
        data = request.json or {}
        rel_path = (data.get('path') or '').strip()
        if not rel_path:
            return jsonify({'error': 'Не указан путь к моду'}), 400

        full_path = safe_join(rel_path)
        if not full_path or not os.path.isfile(full_path):
            return jsonify({'error': 'Файл мода не найден'}), 404

        clip_name = (data.get('clip_name') or '').strip() or None
        pose_index = data.get('pose_index')
        if pose_index is not None:
            try:
                pose_index = int(pose_index)
            except ValueError:
                pose_index = None

        sub_index = data.get('sub_index')
        if sub_index is not None and str(sub_index).strip() != '':
            try:
                sub_index = int(sub_index)
            except ValueError:
                sub_index = None
        else:
            sub_index = None

        new_name = (data.get('name') or '').strip()
        new_desc = (data.get('description') or '').strip()
        img_b64 = data.get('image') or data.get('imageBase64')

        is_pack_header = bool(data.get('is_pack_header'))

        from ts4 import pose_editor
        res = pose_editor.save_pose_details(
            full_path,
            clip_name=clip_name,
            new_name=new_name,
            new_description=new_desc,
            image_input=img_b64,
            pose_index=pose_index,
            sub_index=sub_index,
            is_pack_header=is_pack_header
        )

        try:
            from ts4 import history
            history.log_action(
                action_type='pose_edit',
                category='tags',
                title='Редактирование позы/анимации',
                target_path=rel_path,
                target_full_path=full_path,
                target_name=os.path.basename(full_path),
                details={'clip_name': clip_name, 'name': new_name}
            )
        except Exception:
            pass

        return jsonify({
            'success': True,
            'path': rel_path,
            **res
        })
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


# =========================================================================
# ACTION HISTORY API (Журнал действий и аудита изменений файлов)
# =========================================================================

@app.route('/api/history/list', methods=['GET'])
def api_history_list():
    """Получение списка действий с фильтрацией по категории, поиску, периоду и пагинации."""
    try:
        from ts4 import history
        category = request.args.get('category') or 'all'
        search = request.args.get('search') or ''
        period = request.args.get('period') or 'all'
        try:
            limit = int(request.args.get('limit') or 50)
        except ValueError:
            limit = 50
        try:
            offset = int(request.args.get('offset') or 0)
        except ValueError:
            offset = 0

        data = history.get_history(category=category, search=search, period=period, limit=limit, offset=offset)
        return jsonify(data)
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e), 'items': [], 'total': 0}), 500


@app.route('/api/history/clear', methods=['POST'])
def api_history_clear():
    """Очистка всей истории или записей старше указанного числа дней."""
    try:
        from ts4 import history
        data = request.json or {}
        days = data.get('days')
        if days is not None:
            try:
                days = int(days)
            except ValueError:
                days = None
        ok = history.clear_history(days=days)
        return jsonify({'success': ok})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/history/export', methods=['GET', 'POST'])
def api_history_export():
    """Экспорт текстового отчета журнала действий (прямое сохранение по пути или загрузка через браузер)."""
    try:
        from ts4 import history
        content = history.export_history_text()
        if request.method == 'POST':
            data = request.json or {}
            file_path = (data.get('filePath') or '').strip()
            if not file_path:
                return jsonify({'success': False, 'error': 'Путь к файлу не указан'}), 400
            os.makedirs(os.path.dirname(os.path.abspath(file_path)), exist_ok=True)
            with open(file_path, 'w', encoding='utf-8') as f:
                f.write(content)
            return jsonify({'success': True, 'path': file_path})

        from flask import Response
        return Response(
            content,
            mimetype="text/plain; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=sims4_viewer_action_history.txt"}
        )
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/history/reveal', methods=['POST'])
def api_history_reveal():
    """Открытие папки с файлом в Проводнике Windows."""
    try:
        data = request.json or {}
        path = (data.get('path') or data.get('full_path') or '').strip()
        if not path:
            return jsonify({'success': False, 'error': 'Путь не указан'}), 400

        full = safe_join(path) if not os.path.isabs(path) else path
        if not full or not os.path.exists(full):
            return jsonify({'success': False, 'error': 'Файл или папка не найдены на диске'}), 404

        if os.path.isfile(full):
            select_files_in_explorer(os.path.dirname(full), [full])
        else:
            select_files_in_explorer(full, [])

        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/history/log', methods=['POST'])
def api_history_log():
    """Запись произвольного действия в журнал истории с клиента."""
    try:
        from ts4 import history
        data = request.json or {}
        action_type = data.get('action_type') or 'generic'
        category = data.get('category') or 'other'
        title = data.get('title') or 'Действие'
        target_path = data.get('target_path') or ''
        target_full_path = data.get('target_full_path') or ''
        target_name = data.get('target_name') or ''
        details = data.get('details') or {}
        status = data.get('status') or 'success'

        ok = history.log_action(
            action_type=action_type,
            category=category,
            title=title,
            target_path=target_path,
            target_full_path=target_full_path,
            target_name=target_name,
            details=details,
            status=status
        )
        return jsonify({'success': ok})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


# =========================================================================
# NOTES API (Простые текстовые заметки пользователя)
# =========================================================================

@app.route('/api/notes/list', methods=['GET'])
def api_notes_list():
    """Получение списка текстовых заметок."""
    try:
        from ts4 import notes
        items = notes.get_notes()
        return jsonify({'success': True, 'notes': items, 'total': len(items)})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e), 'notes': []}), 500


@app.route('/api/notes/save', methods=['POST'])
def api_notes_save():
    """Создание или обновление текстовой заметки."""
    try:
        from ts4 import notes
        data = request.json or {}
        note_id = data.get('id')
        text = data.get('text', '')
        saved = notes.save_note(note_id=note_id, text=text)
        if saved:
            return jsonify({'success': True, 'note': saved})
        return jsonify({'success': False, 'error': 'Пустой текст заметки или ошибка записи'}), 400
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/notes/delete', methods=['POST'])
def api_notes_delete():
    """Удаление текстовой заметки по ID."""
    try:
        from ts4 import notes
        data = request.json or {}
        note_id = data.get('id')
        if not note_id:
            return jsonify({'success': False, 'error': 'ID не указан'}), 400
        ok = notes.delete_note(note_id=str(note_id))
        return jsonify({'success': ok})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/notes/export', methods=['GET', 'POST'])
def api_notes_export():
    """Экспорт конкретной заметки в файл (.txt или .json)."""
    try:
        from ts4 import notes
        if request.method == 'POST':
            data = request.json or {}
            note_id = data.get('noteId') or data.get('id')
            file_path = (data.get('filePath') or '').strip()
            if not note_id or not file_path:
                return jsonify({'success': False, 'error': 'Не указан ID заметки или путь для сохранения'}), 400
            ok = notes.export_note_to_file(str(note_id), file_path)
            if ok:
                return jsonify({'success': True, 'path': file_path})
            return jsonify({'success': False, 'error': 'Не удалось сохранить заметку'}), 500
        else:
            note_id = request.args.get('id')
            fmt = (request.args.get('format') or 'txt').lower()
            note = notes.get_note_by_id(str(note_id)) if note_id else None
            if not note:
                return jsonify({'success': False, 'error': 'Заметка не найдена'}), 404
            from flask import Response
            if fmt == 'json':
                content = json.dumps(note, ensure_ascii=False, indent=2)
                return Response(
                    content,
                    mimetype="application/json; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename=note_{note_id}.json"}
                )
            else:
                content = note.get('text', '')
                return Response(
                    content,
                    mimetype="text/plain; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename=note_{note_id}.txt"}
                )
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/notes/import', methods=['POST'])
def api_notes_import():
    """Импорт заметки из файла (TXT или JSON) или переданного текста."""
    try:
        from ts4 import notes
        data = request.json or {}
        file_path = (data.get('filePath') or '').strip()
        content = data.get('content')
        filename = (data.get('filename') or '').strip()

        if file_path:
            imported = notes.import_notes_from_file(file_path)
        elif content is not None:
            imported = notes.import_notes_from_text(content, is_json_hint=filename.lower().endswith('.json'))
        else:
            return jsonify({'success': False, 'error': 'Не указан файл или текст для импорта'}), 400

        if imported:
            return jsonify({'success': True, 'imported_count': len(imported), 'notes': imported})
        return jsonify({'success': False, 'error': 'Не удалось извлечь текст заметки из файла'}), 400
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


DEFAULT_THUMB = (os.path.join(BASE_DIR, 'public'), 'default_thumb.png')


def _try_serve_localthumbcache(rel_path, info, lookup_key, mtime, is_full, target_inst=None, part_str=None, sub_index_str=None):
    """Попытка найти и отдать миниатюру из localthumbcache.package, созданную игрой The Sims 4."""
    candidate_instances = []
    if target_inst:
        candidate_instances.append(target_inst)

    if part_str is not None:
        try:
            p_idx = int(part_str)
            if info and 0 <= p_idx < len(info.parts):
                p = info.parts[p_idx]
                if getattr(p, 'key', None):
                    candidate_instances.append(p.key.instance)
                if getattr(p, 'cobj_key', None):
                    candidate_instances.append(p.cobj_key.instance)
        except ValueError:
            pass

    if sub_index_str is not None:
        try:
            s_idx = int(sub_index_str)
            if info and info.merge_data and 0 <= s_idx < len(info.merge_data):
                m = info.merge_data[s_idx]
                for p_idx in m.get('parts', []):
                    if 0 <= p_idx < len(info.parts):
                        p = info.parts[p_idx]
                        if getattr(p, 'key', None):
                            candidate_instances.append(p.key.instance)
                        if getattr(p, 'cobj_key', None):
                            candidate_instances.append(p.cobj_key.instance)
                for k_str in m.get('keys', []):
                    parts_k = [int(x) for x in k_str.split('-')]
                    if len(parts_k) >= 3:
                        candidate_instances.append(parts_k[2])
        except ValueError:
            pass
    elif info:
        for p in info.parts:
            if getattr(p, 'key', None):
                candidate_instances.append(p.key.instance)
            if getattr(p, 'cobj_key', None):
                candidate_instances.append(p.cobj_key.instance)
        if not candidate_instances and getattr(info, 'pkg', None):
            for e in info.pkg.entries:
                if e.type in (enums.T_CASP, enums.T_COBJ, enums.T_OBJD):
                    candidate_instances.append(e.instance)

    if candidate_instances:
        try:
            from ts4 import localthumbcache
            m_dir = current_mods_dir if 'current_mods_dir' in globals() else None
            ltc_entry, ltc_pkg = localthumbcache.get_localthumbcache_manager().find_thumbnail_entry(
                candidate_instances, mods_dir=m_dir
            )
            if ltc_entry and ltc_pkg:
                import hashlib
                hash_str = hashlib.md5(f"ltc_alpha_{ltc_entry.key.as_tuple()}".encode()).hexdigest()
                cache_base = os.path.join(modinfo.THUMB_CACHE_DIR, hash_str + ('_full' if is_full else '_thumb'))
                existing_file = find_existing_thumb_cache(cache_base)
                if existing_file:
                    cache_db.set_cached_thumb_record(lookup_key, mtime, existing_file)
                    etag = f'W/"{hashlib.md5(lookup_key.encode()).hexdigest()[:16]}_{int(mtime)}"'
                    resp = send_file(existing_file, mimetype=detect_image_file_mime(existing_file))
                    resp.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
                    resp.headers['ETag'] = etag
                    return resp

                raw_data = ltc_pkg.read(ltc_entry)
                if raw_data:
                    cache_file = cache_base + '.webp'
                    success, mime = _decode_thumb(raw_data, cache_file, is_full)
                    if success and os.path.exists(cache_file):
                        cache_db.set_cached_thumb_record(lookup_key, mtime, cache_file)
                        etag = f'W/"{hashlib.md5(lookup_key.encode()).hexdigest()[:16]}_{int(mtime)}"'
                        resp = send_file(cache_file, mimetype=detect_image_file_mime(cache_file))
                        resp.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
                        resp.headers['ETag'] = etag
                        return resp
        except Exception:
            pass

    return None



def _pick_largest_thumb_key(pkg, target_insts, thumb_types):
    """Возвращает ResourceKey самой крупной по memsize миниатюры из pkg для указанных instance ID (включая 64-bit swapped)."""
    if not pkg or not target_insts:
        return None
    inst_set = set()
    for inst in target_insts:
        if inst is None:
            continue
        inst_set.add(inst)
        inst_set.add(((inst & 0xFFFFFFFF) << 32) | (inst >> 32))
    if not inst_set:
        return None
    best_entry = None
    for t_type in thumb_types:
        for entry in pkg.by_type(t_type):
            if entry.instance in inst_set:
                if best_entry is None or entry.memsize > best_entry.memsize:
                    best_entry = entry
    return best_entry.key if best_entry is not None else None


@app.route('/api/package/thumbnail')
def api_package_thumbnail():
    """Превью для карточки: миниатюра части/мода, иначе заглушка (без диффуза)."""
    indexer.notify_user_activity(1.5)
    rel_path = (request.args.get('path') or '').strip()
    full = safe_join(rel_path)
    if not full or not os.path.isfile(full):
        return send_from_directory(*DEFAULT_THUMB)

    try:
        st = os.stat(full)
        mtime = st.st_mtime
    except OSError:
        mtime = 0

    sub_index_str = request.args.get('sub_index')
    sub_name = (request.args.get('sub_name') or '').strip()
    part_str = request.args.get('part')
    instance_hex = request.args.get('instance')
    strict = request.args.get('strict') == '1'
    is_full = request.args.get('full') == '1'

    target_inst = None
    if instance_hex:
        try:
            target_inst = int(instance_hex.lower().replace('0x', ''), 16)
        except ValueError:
            pass

    # Быстрый поиск официальных миниатюр игры в gameindex
    if target_inst and (rel_path.startswith('__game__') or target_inst < 0x100000000):
        g = gameindex.get('game')
        if g:
            from ts4.dbpf import ResourceKey
            for t in enums.THUMBNAIL_TYPES:
                raw = g.read(ResourceKey(t, 0, target_inst))
                if raw:
                    mime = 'image/png' if raw.startswith(b'\x89PNG') else 'image/jpeg'
                    resp = Response(raw, mimetype=mime)
                    resp.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
                    return resp

    # 0. Быстрый поиск в SQLite и проверка дискового кэша без открытия .package
    import hashlib
    v_param = request.args.get('v', '1')
    lookup_key = f"v5|{rel_path}|{sub_index_str}|{sub_name}|{part_str}|{instance_hex}|{is_full}|{strict}|{v_param}"
    cached_file = cache_db.get_cached_thumb_record(lookup_key, mtime)
    if cached_file and os.path.isfile(cached_file):
        etag = f'W/"{hashlib.md5(lookup_key.encode()).hexdigest()[:16]}_{int(mtime)}"'
        if request.headers.get('If-None-Match') == etag:
            return Response(status=304)
        mime = detect_image_file_mime(cached_file)
        resp = send_file(cached_file, mimetype=mime)
        resp.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
        resp.headers['ETag'] = etag
        return resp

    # Для запросов подмодов внутри Merge-пака не передаем target_inst в _load_info,
    # чтобы load_targeted не урезал структуру пакета до единственной случайной части и не стирал merge_data
    load_inst = None if (sub_index_str is not None or sub_name) else target_inst
    info, err = _load_info(rel_path, target_inst=load_inst)
    if not info or err:
        info = modinfo.load(full, rel_path)
    if not info:
        return send_from_directory(*DEFAULT_THUMB)

    target_thumb_key = None

    # 0. Direct thumbnail lookup by instance if instance_hex is specified.
    # When a specific instance is requested (e.g. pose thumbnail or specific swatch),
    # prioritize finding this specific resource directly in the package over any sub-mod cover.
    all_thumb_types = tuple(set(enums.THUMBNAIL_TYPES) | set(getattr(enums, 'POSE_THUMBNAIL_TYPES', ())))
    if instance_hex:
        try:
            from ts4.dbpf import ResourceKey
            inst = None
            if ':' in instance_hex or '-' in instance_hex:
                sep = ':' if ':' in instance_hex else '-'
                parts_k = [int(x, 16) for x in instance_hex.split(sep)]
                if len(parts_k) == 3:
                    tk = ResourceKey(parts_k[0], parts_k[1], parts_k[2])
                    if info.pkg.get_entry(tk):
                        target_thumb_key = tk
                    inst = parts_k[2]
                else:
                    inst = int(instance_hex.split(sep)[-1], 16)
            elif target_inst is not None:
                inst = target_inst
            else:
                inst = int(instance_hex, 16)

            if inst is not None and not target_thumb_key:
                target_thumb_key = _pick_largest_thumb_key(info.pkg, (inst,), all_thumb_types)
        except Exception:
            pass

    # 1. Handling for merged packages (by sub_index, target_inst, or sub_name)
    from ts4.merge import MANIFEST_TYPE, parse_merge_manifest
    manifest_entries = info.pkg.by_type(MANIFEST_TYPE) if (info and getattr(info, 'pkg', None)) else []
    is_merged_pkg = bool(getattr(info, 'is_merged', False)) or bool(manifest_entries)

    merge_subs = getattr(info, 'merge_data', None)
    if not merge_subs and manifest_entries:
        try:
            raw_m = info.pkg.read(manifest_entries[0])
            merge_subs = parse_merge_manifest(raw_m)
        except Exception:
            merge_subs = []

    target_sub = None
    target_sub_idx = None

    if not target_thumb_key and is_merged_pkg and merge_subs:
        if sub_index_str is not None:
            try:
                s_idx = int(sub_index_str)
                if 0 <= s_idx < len(merge_subs):
                    target_sub = merge_subs[s_idx]
                    target_sub_idx = s_idx
            except ValueError:
                pass

        if target_sub is None and target_inst is not None:
            swapped_target = ((target_inst & 0xFFFFFFFF) << 32) | (target_inst >> 32)
            for idx, sub_item in enumerate(merge_subs):
                sub_k_tuples = sub_item.get('keys', [])
                for k_item in sub_k_tuples:
                    parts_k = [int(x) for x in k_item.split('-')] if isinstance(k_item, str) else list(k_item)
                    if len(parts_k) >= 3 and (parts_k[2] == target_inst or parts_k[2] == swapped_target):
                        target_sub = sub_item
                        target_sub_idx = idx
                        break
                if target_sub is not None:
                    break

        if target_sub is None and sub_name:
            clean_sub_req = sub_name.lower().replace('.package', '').strip()
            for idx, sub_item in enumerate(merge_subs):
                s_name = (sub_item.get('name') or '').lower().replace('.package', '').strip()
                if s_name == clean_sub_req:
                    target_sub = sub_item
                    target_sub_idx = idx
                    break
            if target_sub is None:
                for idx, sub_item in enumerate(merge_subs):
                    s_name = (sub_item.get('name') or '').lower().replace('.package', '').strip()
                    if clean_sub_req in s_name or s_name in clean_sub_req:
                        target_sub = sub_item
                        target_sub_idx = idx
                        break

    if target_sub is not None:
        parts = target_sub.get('parts', [])
        # If part_str is specified and is in parts for this sub-mod, check that part first
        if part_str is not None:
            try:
                p_idx = int(part_str)
                if (not parts or p_idx in parts) and 0 <= p_idx < len(info.parts) and info.parts[p_idx].thumb_key:
                    target_thumb_key = info.parts[p_idx].thumb_key
            except ValueError:
                pass

        # Otherwise, check all parts belonging to this sub-mod
        if not target_thumb_key and parts:
            for p_idx in parts:
                if 0 <= p_idx < len(info.parts) and info.parts[p_idx].thumb_key:
                    target_thumb_key = info.parts[p_idx].thumb_key
                    break

        # Check sub's own thumb_key if stored
        if not target_thumb_key and target_sub.get('thumb_key'):
            tk_val = target_sub.get('thumb_key')
            if hasattr(tk_val, 'instance'):
                target_thumb_key = tk_val
            elif isinstance(tk_val, str):
                sep = ':' if ':' in tk_val else '-'
                try:
                    parts_tk = [int(x, 16) for x in tk_val.split(sep)]
                    if len(parts_tk) == 3:
                        from ts4.dbpf import ResourceKey
                        target_thumb_key = ResourceKey(parts_tk[0], parts_tk[1], parts_tk[2])
                except Exception:
                    pass

        # If not found, check if any part belonging to this sub-mod has a key that matches a thumbnail in package
        if not target_thumb_key and parts:
            for p_idx in parts:
                if 0 <= p_idx < len(info.parts):
                    p = info.parts[p_idx]
                    p_key = getattr(p, 'key', None) or getattr(p, 'cobj_key', None)
                    if p_key:
                        target_thumb_key = _pick_largest_thumb_key(info.pkg, (p_key.instance,), enums.THUMBNAIL_TYPES)
                if target_thumb_key:
                    break

        sub_k_tuples = target_sub.get('keys', [])
        # Check if any resource in sub.keys is a genuine THUMBNAIL_TYPE (strictly excluding raw DDS textures)
        if not target_thumb_key:
            from ts4.dbpf import ResourceKey
            cand_thumbs = []
            for k_item in sub_k_tuples:
                parts_k = [int(x) for x in k_item.split('-')] if isinstance(k_item, str) else list(k_item)
                if len(parts_k) >= 3 and parts_k[0] in enums.THUMBNAIL_TYPES:
                    rk = ResourceKey(parts_k[0], parts_k[1], parts_k[2])
                    if info.pkg.get_entry(rk):
                        cand_thumbs.append(rk)
                    else:
                        rk0 = ResourceKey(parts_k[0], 0, parts_k[2])
                        if info.pkg.get_entry(rk0):
                            cand_thumbs.append(rk0)
            if cand_thumbs:
                if target_inst:
                    swapped_t = ((target_inst & 0xFFFFFFFF) << 32) | (target_inst >> 32)
                    inst_match = [tk for tk in cand_thumbs if tk.instance in (target_inst, swapped_t)]
                    if inst_match:
                        target_thumb_key = max(inst_match, key=lambda tk: (info.pkg.get_entry(tk).memsize if info.pkg.get_entry(tk) else 0))
                if not target_thumb_key:
                    target_thumb_key = max(cand_thumbs, key=lambda tk: (info.pkg.get_entry(tk).memsize if info.pkg.get_entry(tk) else 0))

        # If still not found in sub.keys, check if any key in sub.keys shares instance ID with a THUMBNAIL_TYPE in package
        if not target_thumb_key:
            sub_insts = set()
            for k_item in sub_k_tuples:
                parts_k = [int(x) for x in k_item.split('-')] if isinstance(k_item, str) else list(k_item)
                if len(parts_k) >= 3:
                    inst_val = parts_k[2]
                    sub_insts.add(inst_val)
                    sub_insts.add(((inst_val & 0xFFFFFFFF) << 32) | (inst_val >> 32))
            target_thumb_key = _pick_largest_thumb_key(info.pkg, sub_insts, enums.THUMBNAIL_TYPES)

        # If still not found, check pose pack data if present
        if not target_thumb_key and (target_sub.get('isPosePack') or target_sub.get('posePackData')):
            pp_data = target_sub.get('posePackData', {})
            pack_icon = pp_data.get('icon')
            cand_icons = [pack_icon] if pack_icon else []
            for pose in pp_data.get('poses', []):
                if pose.get('icon'):
                    cand_icons.append(pose['icon'])
            for cand in cand_icons:
                if cand and not cand.endswith(':0000000000000000') and not cand.endswith(':95840c0388906fdd'):
                    try:
                        c_raw = cand.split(':')[2] if ':' in cand else (cand.split('-')[2] if '-' in cand else cand)
                        c_inst = int(c_raw, 16) if ('0x' in c_raw or any(c in 'abcdefABCDEF' for c in c_raw)) else int(c_raw)
                        c_swapped = ((c_inst & 0xFFFFFFFF) << 32) | (c_inst >> 32)
                        for t_type in getattr(enums, 'POSE_THUMBNAIL_TYPES', enums.THUMBNAIL_TYPES):
                            for entry in info.pkg.by_type(t_type):
                                if entry.instance in (c_inst, c_swapped):
                                    target_thumb_key = entry.key
                                    break
                            if target_thumb_key:
                                break
                        if not target_thumb_key:
                            for entry in info.pkg.entries:
                                if entry.instance in (c_inst, c_swapped) and entry.type in getattr(enums, 'POSE_THUMBNAIL_TYPES', enums.THUMBNAIL_TYPES):
                                    target_thumb_key = entry.key
                                    break
                        if target_thumb_key:
                            break
                    except Exception:
                        pass

        # If still not found, check localthumbcache for this specific sub-mod
        if not target_thumb_key:
            ltc_insts = [target_inst] if target_inst else []
            if not ltc_insts:
                for k_item in sub_k_tuples:
                    parts_k = [int(x) for x in k_item.split('-')] if isinstance(k_item, str) else list(k_item)
                    if len(parts_k) >= 3 and parts_k[0] == enums.T_CASP:
                        ltc_insts.append(parts_k[2])
            for c_inst in ltc_insts:
                ltc_resp = _try_serve_localthumbcache(rel_path, info, lookup_key, mtime, is_full, target_inst=c_inst, part_str=part_str, sub_index_str=str(target_sub_idx))
                if ltc_resp:
                    return ltc_resp

        # IMPORTANT: For a specific sub-mod in a merged package, if thumbnail is not found,
        # never fall through to taking the first thumbnail in the package (which would show Sub 0's thumbnail)!
        if not target_thumb_key:
            return send_from_directory(*DEFAULT_THUMB), (404 if strict else 200)

    # 2. If instance_hex is specified (specific pose or icon)
    if not target_thumb_key and instance_hex:
        try:
            from ts4.dbpf import ResourceKey
            inst = None
            if ':' in instance_hex or '-' in instance_hex:
                sep = ':' if ':' in instance_hex else '-'
                parts_k = [int(x, 16) for x in instance_hex.split(sep)]
                if len(parts_k) == 3:
                    tk = ResourceKey(parts_k[0], parts_k[1], parts_k[2])
                    if info.pkg.get_entry(tk):
                        target_thumb_key = tk
                    inst = parts_k[2]
                else:
                    inst = int(instance_hex.split(sep)[-1], 16)
            else:
                inst = int(instance_hex, 16)

            if inst is not None and not target_thumb_key:
                target_thumb_key = _pick_largest_thumb_key(info.pkg, (inst,), getattr(enums, 'POSE_THUMBNAIL_TYPES', enums.THUMBNAIL_TYPES))
            if not target_thumb_key and strict:
                ltc_resp = _try_serve_localthumbcache(rel_path, info, lookup_key, mtime, is_full, target_inst=inst, part_str=part_str, sub_index_str=sub_index_str)
                if ltc_resp:
                    return ltc_resp
                return send_from_directory(*DEFAULT_THUMB), 404
        except Exception:
            pass

    # 3. For standalone packages (sub_index is None and not a sub-query in merged pack)
    if not target_thumb_key and sub_index_str is None and not (is_merged_pkg and (target_inst is not None or sub_name)):
        if part_str is not None:
            try:
                p_idx = int(part_str)
                if 0 <= p_idx < len(info.parts) and info.parts[p_idx].thumb_key:
                    target_thumb_key = info.parts[p_idx].thumb_key
            except ValueError:
                pass

        if not target_thumb_key and getattr(info, 'is_pose_pack', False) and hasattr(info, 'pose_pack_data'):
            pack_icon = info.pose_pack_data.get('icon')
            candidate_icons = [pack_icon] if pack_icon else []
            for p in info.pose_pack_data.get('poses', []):
                if p.get('icon'):
                    candidate_icons.append(p['icon'])
            for cand in candidate_icons:
                if cand and not cand.endswith(':0000000000000000') and not cand.endswith(':95840c0388906fdd'):
                    try:
                        c_raw = cand.split(':')[2] if ':' in cand else (cand.split('-')[2] if '-' in cand else cand)
                        c_inst = int(c_raw, 16) if ('0x' in c_raw or any(c in 'abcdefABCDEF' for c in c_raw)) else int(c_raw)
                        c_swapped = ((c_inst & 0xFFFFFFFF) << 32) | (c_inst >> 32)
                        for t_type in getattr(enums, 'POSE_THUMBNAIL_TYPES', enums.THUMBNAIL_TYPES):
                            for entry in info.pkg.by_type(t_type):
                                if entry.instance in (c_inst, c_swapped):
                                    target_thumb_key = entry.key
                                    break
                            if target_thumb_key:
                                break
                        if not target_thumb_key:
                            for entry in info.pkg.entries:
                                if entry.instance in (c_inst, c_swapped) and entry.type in getattr(enums, 'POSE_THUMBNAIL_TYPES', enums.THUMBNAIL_TYPES):
                                    target_thumb_key = entry.key
                                    break
                        if target_thumb_key:
                            break
                    except Exception:
                        pass

        if not target_thumb_key:
            for part in info.parts:
                if part.thumb_key:
                    target_thumb_key = part.thumb_key
                    break
        if not target_thumb_key:
            pkg_thumbs = list(info.pkg.by_type(*enums.THUMBNAIL_TYPES))
            if pkg_thumbs:
                target_thumb_key = max(pkg_thumbs, key=lambda e: e.memsize).key

    # 5. If we found a target_thumb_key, decode and send it
    if target_thumb_key:
        hash_str = hashlib.md5(f"{rel_path}_{target_thumb_key.as_tuple()}".encode()).hexdigest()
        cache_base = os.path.join(modinfo.THUMB_CACHE_DIR, hash_str + ('_full' if is_full else '_thumb'))
        existing_file = find_existing_thumb_cache(cache_base)
        if existing_file:
            cache_db.set_cached_thumb_record(lookup_key, mtime, existing_file)
            etag = f'W/"{hashlib.md5(lookup_key.encode()).hexdigest()[:16]}_{int(mtime)}"'
            resp = send_file(existing_file, mimetype=detect_image_file_mime(existing_file))
            resp.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
            resp.headers['ETag'] = etag
            return resp
            
        data, _source = modinfo.read_resource(info.pkg, target_thumb_key)
        if data:
            cache_file = cache_base + '.webp'
            success, mime = _decode_thumb(data, cache_file, is_full)
            if success and os.path.exists(cache_file):
                cache_db.set_cached_thumb_record(lookup_key, mtime, cache_file)
                etag = f'W/"{hashlib.md5(lookup_key.encode()).hexdigest()[:16]}_{int(mtime)}"'
                resp = send_file(cache_file, mimetype=detect_image_file_mime(cache_file))
                resp.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
                resp.headers['ETag'] = etag
                return resp

        if strict:
            return send_from_directory(*DEFAULT_THUMB), 404

    # 6. Fallback for standalone packages when no specific sub_index / strict requested
    if strict or sub_index_str is not None or is_merged_pkg or getattr(info, 'is_merged', False):
        ltc_resp = _try_serve_localthumbcache(rel_path, info, lookup_key, mtime, is_full, target_inst=target_inst, part_str=part_str, sub_index_str=sub_index_str)
        if ltc_resp:
            return ltc_resp
        return send_from_directory(*DEFAULT_THUMB), (404 if strict else 200)

    # Standard package-level thumbnail fallback for standalone packages
    for part in info.parts:
        if part.thumb_key:
            hash_str = hashlib.md5(f"{rel_path}_{part.thumb_key.as_tuple()}".encode()).hexdigest()
            cache_base = os.path.join(modinfo.THUMB_CACHE_DIR, hash_str + ('_full' if is_full else '_thumb'))
            existing_file = find_existing_thumb_cache(cache_base)
            if existing_file:
                cache_db.set_cached_thumb_record(lookup_key, mtime, existing_file)
                etag = f'W/"{hashlib.md5(lookup_key.encode()).hexdigest()[:16]}_{int(mtime)}"'
                resp = send_file(existing_file, mimetype=detect_image_file_mime(existing_file))
                resp.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
                resp.headers['ETag'] = etag
                return resp
            data, _source = modinfo.read_resource(info.pkg, part.thumb_key)
            if data:
                cache_file = cache_base + '.webp'
                success, mime = _decode_thumb(data, cache_file, is_full)
                if success and os.path.exists(cache_file):
                    cache_db.set_cached_thumb_record(lookup_key, mtime, cache_file)
                    etag = f'W/"{hashlib.md5(lookup_key.encode()).hexdigest()[:16]}_{int(mtime)}"'
                    resp = send_file(cache_file, mimetype=detect_image_file_mime(cache_file))
                    resp.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
                    resp.headers['ETag'] = etag
                    return resp

    for entry in sorted(info.pkg.by_type(*enums.THUMBNAIL_TYPES), key=lambda e: e.memsize, reverse=True):
        hash_str = hashlib.md5(f"{rel_path}_{entry.key.as_tuple()}".encode()).hexdigest()
        cache_base = os.path.join(modinfo.THUMB_CACHE_DIR, hash_str + ('_full' if is_full else '_thumb'))
        existing_file = find_existing_thumb_cache(cache_base)
        if existing_file:
            cache_db.set_cached_thumb_record(lookup_key, mtime, existing_file)
            etag = f'W/"{hashlib.md5(lookup_key.encode()).hexdigest()[:16]}_{int(mtime)}"'
            resp = send_file(existing_file, mimetype=detect_image_file_mime(existing_file))
            resp.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
            resp.headers['ETag'] = etag
            return resp
        data, _source = modinfo.read_resource(info.pkg, entry.key)
        if data:
            cache_file = cache_base + '.webp'
            success, mime = _decode_thumb(data, cache_file, is_full)
            if success and os.path.exists(cache_file):
                cache_db.set_cached_thumb_record(lookup_key, mtime, cache_file)
                etag = f'W/"{hashlib.md5(lookup_key.encode()).hexdigest()[:16]}_{int(mtime)}"'
                resp = send_file(cache_file, mimetype=detect_image_file_mime(cache_file))
                resp.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
                resp.headers['ETag'] = etag
                return resp

    ltc_resp = _try_serve_localthumbcache(rel_path, info, lookup_key, mtime, is_full, target_inst=target_inst, part_str=part_str, sub_index_str=sub_index_str)
    if ltc_resp:
        return ltc_resp

    return send_from_directory(*DEFAULT_THUMB)


GLOBAL_THUMB_REQ_ID = None

@app.route('/api/package/thumbs_batch')
def api_package_thumbs_batch():
    global GLOBAL_THUMB_REQ_ID
    req_id = request.args.get('req_id')
    req_id_int = None
    if req_id:
        try:
            req_id_int = int(req_id)
            if GLOBAL_THUMB_REQ_ID is None or req_id_int > GLOBAL_THUMB_REQ_ID:
                GLOBAL_THUMB_REQ_ID = req_id_int
        except ValueError:
            pass

    rel_path = (request.args.get('path') or '').strip()
    info, err = _load_info(rel_path)
    if err:
        return err

    results = {}
    futures = []
    
    parts = request.args.get('parts')
    if parts:
        indices = [int(x) for x in parts.split(',') if x.isdigit()]
    else:
        indices = list(range(len(info.parts)))

    for idx in indices:
        if req_id_int and GLOBAL_THUMB_REQ_ID and GLOBAL_THUMB_REQ_ID > req_id_int:
            return jsonify({'aborted': True})
            
        if idx >= len(info.parts): continue
        part = info.parts[idx]
        thumb_key = getattr(part, 'thumb_key', None)
        if thumb_key is None and hasattr(part, 'key') and part.key:
            from ts4.dbpf import ResourceKey
            for t_type in enums.THUMBNAIL_TYPES:
                tk = ResourceKey(t_type, 0, part.key.instance)
                if info.pkg.get_entry(tk):
                    thumb_key = tk
                    break
            if thumb_key is None:
                swapped = ((part.key.instance & 0xFFFFFFFF) << 32) | (part.key.instance >> 32)
                for t_type in enums.THUMBNAIL_TYPES:
                    tk = ResourceKey(t_type, 0, swapped)
                    if info.pkg.get_entry(tk):
                        thumb_key = tk
                        break
        elif thumb_key is None and hasattr(part, 'cobj_key') and part.cobj_key:
            thumb_key = _pick_largest_thumb_key(info.pkg, (part.cobj_key.instance,), enums.THUMBNAIL_TYPES)
        
        # Fallback: поиск в localthumbcache.package
        if thumb_key is None:
            cand_insts = []
            if hasattr(part, 'key') and part.key:
                cand_insts.append(part.key.instance)
            if hasattr(part, 'cobj_key') and part.cobj_key:
                cand_insts.append(part.cobj_key.instance)
            if cand_insts:
                try:
                    from ts4 import localthumbcache
                    m_dir = current_mods_dir if 'current_mods_dir' in globals() else None
                    ltc_entry, ltc_pkg = localthumbcache.get_localthumbcache_manager().find_thumbnail_entry(
                        cand_insts, mods_dir=m_dir
                    )
                    if ltc_entry and ltc_pkg:
                        import hashlib
                        hash_str = hashlib.md5(f"ltc_alpha_{ltc_entry.key.as_tuple()}".encode()).hexdigest()
                        cache_base = os.path.join(modinfo.THUMB_CACHE_DIR, hash_str + '_thumb')
                        existing_cf = find_existing_thumb_cache(cache_base)
                        if existing_cf:
                            futures.append((idx, None, existing_cf))
                        else:
                            cache_file = cache_base + '.webp'
                            raw_data = ltc_pkg.read(ltc_entry)
                            if raw_data:
                                from ts4.worker import decode_and_save_thumb_worker
                                futures.append((idx, image_executor.submit(decode_and_save_thumb_worker, raw_data, cache_file), cache_file))
                except Exception:
                    pass
        
        if thumb_key is not None:
            import hashlib
            hash_str = hashlib.md5(f"{rel_path}_{thumb_key.as_tuple()}".encode()).hexdigest()
            cache_base = os.path.join(modinfo.THUMB_CACHE_DIR, hash_str + '_thumb')
            existing_cf = find_existing_thumb_cache(cache_base)
            if existing_cf:
                futures.append((idx, None, existing_cf))
            else:
                cache_file = cache_base + '.webp'
                data, _source = modinfo.read_resource(info.pkg, thumb_key)
                if data:
                    from ts4.worker import decode_and_save_thumb_worker
                    futures.append((idx, image_executor.submit(decode_and_save_thumb_worker, data, cache_file), cache_file))
                
    # Wait for futures and read base64
    import base64
    for idx, future, cache_file in futures:
        if req_id_int and GLOBAL_THUMB_REQ_ID and GLOBAL_THUMB_REQ_ID > req_id_int:
            # Отменяем еще не начавшиеся задачи, чтобы не забивать пул
            for _, f, _ in futures:
                if f is not None: f.cancel()
            return jsonify({'aborted': True})
            
        try:
            if future is not None:
                success = future.result(timeout=8.0)[0]
                if not success: continue
            
            if os.path.exists(cache_file):
                with open(cache_file, 'rb') as f:
                    content = f.read()
                b64 = base64.b64encode(content).decode()
                mime = detect_image_mime(content[:12], cache_file)
                results[idx] = f"data:{mime};base64,{b64}"
        except Exception:
            pass
            
    return jsonify(results)


@app.route('/api/fs/list', methods=['GET'])
def api_fs_list():
    path = request.args.get('path', '').strip()
    import string
    
    # If no path, return drives
    if not path:
        drives = [d + ':\\' for d in string.ascii_uppercase if os.path.exists(d + ':\\')]
        return jsonify({'path': '', 'dirs': [{'name': d, 'path': d} for d in drives], 'parent': None})
        
    if not os.path.exists(path):
        return jsonify({'error': 'Path does not exist'}), 404
        
    try:
        dirs = []
        for item in os.listdir(path):
            try:
                full_item = os.path.join(path, item)
                if os.path.isdir(full_item):
                    dirs.append({'name': item, 'path': full_item})
            except:
                pass # skip unreadable
        
        dirs.sort(key=lambda x: x['name'].lower())
        
        parent = os.path.dirname(path)
        if parent == path: # e.g. C:\
            parent = ''
            
        return jsonify({'path': path, 'dirs': dirs, 'parent': parent})
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/package/resources')
def api_package_resources():
    """Полный список ресурсов пакета — для вкладки «содержимое» и отладки."""
    rel_path = (request.args.get('path') or '').strip()
    full = safe_join(rel_path)
    if not full or not os.path.isfile(full):
        return jsonify({'error': 'Файл не найден'}), 404
    pkg = open_package(full)
    if pkg is None:
        return jsonify({'error': 'Не удалось прочитать пакет'}), 400
    out = []
    for entry in pkg.entries[:5000]:
        out.append({
            'type': '0x%08X' % entry.type,
            'typeName': enums.RESOURCE_NAMES.get(entry.type),
            'group': '0x%08X' % entry.group,
            'instance': '0x%016X' % entry.instance,
            'size': entry.memsize,
            'compressed': entry.compression != 0,
        })
    return jsonify({'total': len(pkg.entries), 'resources': out})


@app.route('/api/package/stbl')
def api_package_stbl():
    """Возвращает строковые таблицы STBL для указанного пакета (или конкретного подмода в merge-паке), сгруппированные по языкам."""
    rel_path = (request.args.get('path') or '').strip()
    full = safe_join(rel_path)
    if not full or not os.path.isfile(full):
        return jsonify({'success': False, 'error': 'Файл не найден'}), 404

    sub_name = (request.args.get('sub_name') or '').strip() or None
    sub_index = request.args.get('sub_index')
    if sub_index is not None and str(sub_index).strip() != '':
        try:
            sub_index = int(sub_index)
        except ValueError:
            sub_index = None

    try:
        tables = stbl.get_package_stbl_tables(full, sub_name=sub_name, sub_index=sub_index)
        return jsonify({
            'success': True,
            'path': rel_path,
            'filename': os.path.basename(full),
            'sub_name': sub_name,
            'sub_index': sub_index,
            'tables': tables
        })
    except Exception as exc:
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(exc)}), 500


@app.route('/api/package/stbl/save', methods=['POST'])
def api_package_stbl_save():
    """Сохраняет обновленные/добавленные таблицы STBL обратно в .package файл."""
    data = request.json or {}
    rel_path = (data.get('path') or '').strip()
    full = safe_join(rel_path)
    if not full or not os.path.isfile(full):
        return jsonify({'success': False, 'error': 'Файл не найден'}), 404

    tables = data.get('tables', [])
    backup = data.get('backup', True)
    if not tables:
        return jsonify({'success': False, 'error': 'Нет данных таблиц для сохранения'}), 400

    ok, msg = stbl.save_package_stbl_tables(full, tables, backup=backup)
    if ok:
        try:
            from ts4 import history
            history.log_action(
                action_type='stbl_edit',
                category='tags',
                title='Редактирование STBL строк',
                target_path=rel_path,
                target_full_path=full,
                target_name=os.path.basename(full),
                details={'tables_count': len(tables), 'backup': backup}
            )
        except Exception:
            pass
        return jsonify({'success': True, 'message': msg})
    return jsonify({'success': False, 'error': msg}), 500


@app.route('/api/package/stbl/compare_external', methods=['POST'])
def api_package_stbl_compare_external():
    """Сравнивает таблицы текущего мода с внешним файлом главного мода или другим языком."""
    data = request.json or {}
    current_raw = (data.get('current_path') or data.get('target_path') or '').strip()
    main_path_raw = (data.get('main_path') or data.get('source_path') or '').strip()
    target_lang = int(data.get('target_lang', 0x0F))
    source_lang = int(data.get('source_lang', 0x00))

    if os.path.isabs(current_raw) and os.path.isfile(current_raw):
        current_full = current_raw
    else:
        current_full = safe_join(current_raw)
        if (not current_full or not os.path.isfile(current_full)) and os.path.isfile(current_raw):
            current_full = os.path.abspath(current_raw)

    if not current_full or not os.path.isfile(current_full):
        return jsonify({'success': False, 'error': 'Текущий файл не найден'}), 404

    if os.path.isabs(main_path_raw) and os.path.isfile(main_path_raw):
        main_full = main_path_raw
    else:
        main_full = safe_join(main_path_raw)
        if (not main_full or not os.path.isfile(main_full)) and os.path.isfile(main_path_raw):
            main_full = os.path.abspath(main_path_raw)

    if not main_full or not os.path.isfile(main_full):
        return jsonify({'success': False, 'error': 'Файл главного мода не найден'}), 404

    try:
        curr_tables = stbl.get_package_stbl_tables(current_full)
        main_tables = stbl.get_package_stbl_tables(main_full)

        target_table = next((t for t in curr_tables if t['lang_code'] == target_lang), None)
        if not target_table and curr_tables:
            target_table = curr_tables[0]

        target_entries = target_table['entries'] if target_table else []

        source_table = next((t for t in main_tables if t['lang_code'] == source_lang), None)
        if not source_table and main_tables:
            source_table = next((t for t in main_tables if t['lang_code'] == 0x00), main_tables[0])

        source_entries = source_table['entries'] if source_table else []

        compared = stbl.compare_stbl_tables(source_entries, target_entries)

        missing_count = sum(1 for c in compared if c['status'] == 'missing')
        untranslated_count = sum(1 for c in compared if c['status'] == 'untranslated')
        translated_count = sum(1 for c in compared if c['status'] == 'translated')

        return jsonify({
            'success': True,
            'current_file': os.path.basename(current_full),
            'main_file': os.path.basename(main_full),
            'source_lang': source_table['lang_info'] if source_table else stbl.get_lang_info(source_lang),
            'target_lang': target_table['lang_info'] if target_table else stbl.get_lang_info(target_lang),
            'total_keys': len(compared),
            'missing_count': missing_count,
            'untranslated_count': untranslated_count,
            'translated_count': translated_count,
            'rows': compared
        })
    except Exception as exc:
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(exc)}), 500


@app.route('/api/package/unmerge', methods=['POST'])
def api_package_unmerge():
    data = request.json or {}
    rel_path = (data.get('path') or '').strip()
    full = safe_join(rel_path)
    if not full or not os.path.isfile(full):
        return jsonify({'error': 'Файл не найден'}), 404
        
    try:
        base_dir = os.path.dirname(full)
        folder_name = os.path.splitext(os.path.basename(full))[0]
        raw_out = (data.get('out_dir') or '').strip()
        
        if not raw_out:
            out_dir = os.path.join(base_dir, folder_name)
        elif os.path.isabs(raw_out):
            out_dir = os.path.normpath(raw_out)
        else:
            resolved = safe_join(raw_out)
            if resolved:
                out_dir = resolved
            else:
                out_dir = os.path.normpath(os.path.join(current_mods_dir, raw_out))
                
        os.makedirs(out_dir, exist_ok=True)
        from ts4.merge import unmerge_package
        unmerge_package(full, out_dir)
        try:
            from ts4 import history
            history.log_action(
                action_type='merge_unmerge',
                category='merge',
                title='Распаковка merge-пака',
                target_path=rel_path,
                target_full_path=full,
                target_name=os.path.basename(full),
                details={'out_dir': out_dir}
            )
        except Exception:
            pass
        return jsonify({'success': True, 'out_dir': out_dir})
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 500


@app.route('/api/package/unmerge_progress', methods=['GET'])
def api_package_unmerge_progress():
    """Возвращает текущий прогресс распаковки merge-пака."""
    rel_path = (request.args.get('path') or '').strip()
    full = safe_join(rel_path) if rel_path else None
    from ts4.merge import get_merge_unpack_progress
    prog = get_merge_unpack_progress(full)
    return jsonify(prog)


def _backup_mod_file_before_delete(full_path, rel_path, backup_dir, overwrite=True):
    """Copy a mod file into backup_dir preserving its relative subfolder before deletion."""
    import shutil
    import stat

    backup_root = (backup_dir or '').strip()
    if not backup_root:
        return False

    abs_backup = os.path.abspath(backup_root)
    os.makedirs(abs_backup, exist_ok=True)

    norm_rel = (rel_path or os.path.basename(full_path)).replace('\\', '/').lstrip('/')
    dest_path = os.path.abspath(os.path.join(abs_backup, norm_rel))

    if os.path.commonpath([os.path.normcase(abs_backup), os.path.normcase(dest_path)]) != os.path.normcase(abs_backup):
        raise ValueError('Invalid backup destination path')

    if overwrite or not os.path.exists(dest_path):
        os.makedirs(os.path.dirname(dest_path), exist_ok=True)
        if os.path.exists(dest_path):
            try:
                os.chmod(dest_path, stat.S_IWRITE)
            except Exception:
                pass
        shutil.copy2(full_path, dest_path)
    return True


@app.route('/api/package/delete_mod', methods=['POST'])
def api_package_delete_mod():
    data = request.json or {}
    rel_path = (data.get('path') or '').strip()
    backup_dir = (data.get('backup_dir') or '').strip()
    
    mod_names = data.get('mod_names')
    if not mod_names:
        mod_name = (data.get('mod_name') or '').strip()
        mod_names = [mod_name] if mod_name else []

    raw_sub_indices = data.get('sub_indices')
    raw_sub_idx = data.get('sub_index')
    sub_indices = None
    if isinstance(raw_sub_indices, list) and len(raw_sub_indices) > 0:
        parsed_indices = []
        for x in raw_sub_indices:
            if x is not None and x != '':
                try:
                    parsed_indices.append(int(x))
                except (TypeError, ValueError):
                    pass
        if parsed_indices:
            sub_indices = parsed_indices
    elif raw_sub_idx is not None and raw_sub_idx != '':
        try:
            sub_indices = [int(raw_sub_idx)]
        except (TypeError, ValueError):
            sub_indices = None

    full = safe_join(rel_path)
    if not full or not os.path.isfile(full):
        return jsonify({'error': 'Файл не найден'}), 404

    backed_up = False
    if backup_dir:
        try:
            backed_up = _backup_mod_file_before_delete(full, rel_path, backup_dir, overwrite=False)
        except Exception as bke:
            return jsonify({'success': False, 'error': f'Ошибка создания резервной копии: {bke}'}), 500
        
    try:
        from ts4.merge import delete_mods_from_package
        delete_mods_from_package(full, mod_names, rel_path=rel_path, submod_indices_to_delete=sub_indices)
        try:
            modinfo.invalidate_package_cache(full, rel_path)
        except Exception:
            pass
        try:
            cache_db.sync_mod_files_changed(modified_rels=[rel_path])
        except Exception:
            pass
        invalidate_tree_cache()
        try:
            game_catalog.reindex_single_file(current_mods_dir, rel_path)
        except Exception:
            pass
        try:
            from ts4 import history
            log_details = {'deleted_submods': mod_names, 'backed_up': backed_up}
            if backed_up:
                log_details['backup_dir'] = backup_dir
            history.log_action(
                action_type='merge_delete_submod',
                category='merge',
                title='Удаление из merge-пака',
                target_path=rel_path,
                target_full_path=full,
                target_name=os.path.basename(full),
                details=log_details
            )
        except Exception:
            pass
        return jsonify({'success': True, 'backed_up': backed_up, 'backup_dir': backup_dir if backed_up else ''})
    except Exception as exc:
        return jsonify(_file_op_error_payload(exc, rel_path)), 500


@app.route('/api/package/delete_mod_progress', methods=['GET'])
def api_package_delete_mod_progress():
    rel_path = (request.args.get('path') or '').strip()
    full = safe_join(rel_path) if rel_path else None
    try:
        from ts4.merge import get_merge_delete_progress
        return jsonify(get_merge_delete_progress(full))
    except Exception as exc:
        return jsonify({'running': False, 'stage': 'error', 'error': str(exc)}), 500


@app.route('/api/package/submods', methods=['GET'])
def api_package_submods():
    rel = (request.args.get('path') or '').strip()
    full = safe_join(rel)
    if not full or not os.path.isfile(full):
        if os.path.isfile(rel) and rel.lower().endswith('.package'):
            full = os.path.normpath(rel)
        else:
            return jsonify({'error': 'Файл не найден'}), 404
    try:
        from ts4.dbpf import open_package
        from ts4.merge import MANIFEST_TYPE, parse_merge_manifest
        pkg = open_package(full)
        if not pkg:
            return jsonify({'error': 'Не удалось открыть пакет'}), 400
        m_entries = pkg.by_type(MANIFEST_TYPE)
        if not m_entries:
            stem = os.path.splitext(os.path.basename(full))[0]
            return jsonify({
                'is_merged': False,
                'count': 1,
                'submods': [{'name': stem, 'resource_count': len(pkg.entries)}]
            })
        manifest_data = pkg.read(m_entries[0])
        subs = parse_merge_manifest(manifest_data)
        res_list = []
        for s in subs:
            res_list.append({
                'name': s.get('name', ''),
                'resource_count': len(s.get('keys', []))
            })
        return jsonify({
            'is_merged': True,
            'count': len(res_list),
            'submods': res_list
        })
    except Exception as exc:
        return jsonify({'error': str(exc)}), 500


@app.route('/api/package/append_mods', methods=['POST'])
def api_package_append_mods():
    data = request.json or {}
    rel_path = (data.get('target_path') or data.get('path') or '').strip()
    source_paths = data.get('source_paths') or []
    replace_submods = data.get('replace_submods') or []
    delete_sources = bool(data.get('delete_sources'))
    backup_dir = (data.get('backup_dir') or '').strip() or None

    if not rel_path:
        return jsonify({'success': False, 'error': 'Не указан целевой файл пака'}), 400

    target_full = safe_join(rel_path)
    if not target_full or not os.path.isfile(target_full):
        if os.path.isfile(rel_path) and rel_path.lower().endswith('.package'):
            target_full = os.path.normpath(rel_path)
        else:
            return jsonify({'success': False, 'error': 'Целевой файл пака не найден'}), 404

    if not source_paths:
        return jsonify({'success': False, 'error': 'Не выбраны файлы для добавления'}), 400

    resolved_sources = []
    for sp in source_paths:
        sp_str = str(sp).strip()
        if not sp_str:
            continue
        f_cand = safe_join(sp_str)
        if f_cand and os.path.isfile(f_cand):
            resolved_sources.append(f_cand)
        elif os.path.isfile(sp_str) and sp_str.lower().endswith('.package'):
            resolved_sources.append(os.path.normpath(sp_str))

    if not resolved_sources:
        return jsonify({'success': False, 'error': 'Указанные файлы модов не найдены на диске'}), 404

    try:
        from ts4.merge import append_packages_to_merge_package
        res = append_packages_to_merge_package(
            target_package_path=target_full,
            source_paths=resolved_sources,
            replace_submods=replace_submods,
            delete_sources=delete_sources,
            backup_dir=backup_dir,
            rel_path=rel_path
        )
        try:
            from ts4 import history
            history.log_action(
                action_type='merge_append',
                category='merge',
                title='Добавление в merge-пак',
                target_path=rel_path,
                target_full_path=target_full,
                target_name=os.path.basename(target_full),
                details={
                    'added_count': len(resolved_sources),
                    'added_files': [os.path.basename(s) for s in resolved_sources],
                    'delete_sources': delete_sources
                }
            )
        except Exception:
            pass
        return jsonify(res)
    except Exception as exc:
        return jsonify(_file_op_error_payload(exc, rel_path)), 500


@app.route('/api/package/append_mods_progress', methods=['GET'])
def api_package_append_mods_progress():
    rel_path = (request.args.get('path') or '').strip()
    full = safe_join(rel_path) if rel_path else None
    if not full and rel_path and os.path.isfile(rel_path):
        full = os.path.normpath(rel_path)
    try:
        from ts4.merge import get_merge_append_progress
        return jsonify(get_merge_append_progress(full))
    except Exception as exc:
        return jsonify({'running': False, 'stage': 'error', 'error': str(exc)}), 500

@app.route('/api/package/export_mods', methods=['POST'])
def api_package_export_mods():
    data = request.json or {}
    rel_path = (data.get('path') or '').strip()
    mod_names = data.get('mod_names') or []
    raw_out_dir = (data.get('out_dir') or '').strip()
    mode = data.get('mode') or 'merge'
    custom_name = data.get('custom_name')
    
    full = safe_join(rel_path)
    if not full or not os.path.isfile(full):
        return jsonify({'error': 'Файл не найден'}), 404
        
    if not mod_names:
        return jsonify({'error': 'Моды для экспорта не выбраны'}), 400
        
    if not raw_out_dir:
        return jsonify({'error': 'Папка для сохранения не выбрана'}), 400
        
    # Нормализуем путь для сохранения, разрешаем абсолютные пути
    if os.path.isabs(raw_out_dir):
        out_dir = os.path.normpath(raw_out_dir)
    else:
        out_dir = safe_join(raw_out_dir)
        if not out_dir:
            out_dir = os.path.normpath(os.path.join(current_mods_dir, raw_out_dir))
            
    try:
        from ts4.merge import export_mods_from_package
        out_path = export_mods_from_package(full, mod_names, out_dir, mode, custom_name)
        return jsonify({'success': True, 'out_path': out_path})
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 500


def _preload_single_submod_cache(info, rel_path, full, sub_idx, sub, mtime):
    """Предварительно кэширует миниатюру, 3D-модель (меш .zsm), DiffuseMap и деформеры под-мода."""
    import hashlib
    # 1. Кэширование миниатюры под-мода в disk/SQLite
    lookup_key = f"v4|{rel_path}|{sub_idx}||||False|True|1"
    cached = cache_db.get_cached_thumb_record(lookup_key, mtime)
    if not (cached and os.path.isfile(cached)):
        target_thumb_key = None
        # Проверяем части под-мода
        parts = sub.get('parts', [])
        if parts:
            for p_idx in parts:
                if 0 <= p_idx < len(info.parts) and getattr(info.parts[p_idx], 'thumb_key', None):
                    target_thumb_key = info.parts[p_idx].thumb_key
                    break
        # Проверяем собственную миниатюру под-мода
        if not target_thumb_key and sub.get('thumb_key'):
            tk_val = sub.get('thumb_key')
            if hasattr(tk_val, 'instance'):
                target_thumb_key = tk_val
            elif isinstance(tk_val, str):
                sep = ':' if ':' in tk_val else '-'
                try:
                    parts_tk = [int(x, 16) for x in tk_val.split(sep)]
                    if len(parts_tk) == 3:
                        from ts4.dbpf import ResourceKey
                        target_thumb_key = ResourceKey(parts_tk[0], parts_tk[1], parts_tk[2])
                except Exception:
                    pass
        # Проверяем ключи ресурсов (строго миниатюры enums.THUMBNAIL_TYPES)
        if not target_thumb_key:
            sub_k_tuples = sub.get('keys', [])
            sub_insts = set()
            for k_item in sub_k_tuples:
                parts_k = [int(x) for x in k_item.split('-')] if isinstance(k_item, str) else list(k_item)
                if len(parts_k) >= 3 and parts_k[0] in enums.THUMBNAIL_TYPES:
                    inst_val = parts_k[2]
                    sub_insts.add(inst_val)
                    sub_insts.add(((inst_val & 0xFFFFFFFF) << 32) | (inst_val >> 32))
            for t_type in enums.THUMBNAIL_TYPES:
                for entry in info.pkg.by_type(t_type):
                    if entry.instance in sub_insts:
                        target_thumb_key = entry.key
                        break
                if target_thumb_key:
                    break

        if target_thumb_key:
            try:
                data, _ = modinfo.read_resource(info.pkg, target_thumb_key)
                if data:
                    hash_str = hashlib.md5(f"{rel_path}_{target_thumb_key.as_tuple()}_{sub_idx}".encode()).hexdigest()
                    cache_base = os.path.join(modinfo.THUMB_CACHE_DIR, hash_str + '_thumb')
                    existing_cf = find_existing_thumb_cache(cache_base)
                    if existing_cf:
                        cache_db.set_cached_thumb_record(lookup_key, mtime, existing_cf)
                    else:
                        cache_file = cache_base + '.webp'
                        success, _ = _decode_thumb(data, cache_file, False)
                        if success and os.path.exists(cache_file):
                            cache_db.set_cached_thumb_record(lookup_key, mtime, cache_file)
            except Exception:
                pass

    # 2. Кэширование 3D меша и текстур для первой части
    parts = sub.get('parts', [])
    if parts:
        target_p_idx = parts[0]
        for p_idx in parts:
            if 0 <= p_idx < len(info.parts):
                p = info.parts[p_idx]
                if getattr(p, 'thumb_key', None) or getattr(p, 'hasMesh', False) or getattr(p, 'has_mesh', False):
                    target_p_idx = p_idx
                    break
        if 0 <= target_p_idx < len(info.parts):
            part = info.parts[target_p_idx]
            # Кэширование меша .zsm
            try:
                info.mesh_json(target_p_idx, lod=0)
            except Exception:
                pass
            # Кэширование DiffuseMap
            try:
                if hasattr(part, 'resolve_textures'):
                    part.resolve_textures(info.pkg)
                diff_key = getattr(part, 'textures', {}).get('DiffuseMap')
                if diff_key:
                    modinfo.texture_png(info.pkg, diff_key, 'DiffuseMap')
            except Exception:
                pass

    # 3. Кэширование деформеров для пресетов и слайдеров
    if sub.get('modType') in ('preset', 'slider') or sub.get('isPreset') or sub.get('isSlider'):
        try:
            filter_insts = set()
            for k in sub.get('keys', []):
                parts_k = [int(x) for x in k.split('-')] if isinstance(k, str) else list(k)
                if len(parts_k) >= 3 and parts_k[0] in (enums.T_BONE_DELTA, enums.T_DEFORMER_MAP, enums.T_BLEND_GEOMETRY, enums.T_HOTSPOT):
                    filter_insts.add(parts_k[2])
            from ts4 import deformers
            deformers.extract_package_deformers(full, filter_instances=filter_insts or None, sub_name=sub.get('name'))
        except Exception:
            pass


def _preload_single_catalog_item(info, rel_path, full, mtime, item):
    """Предварительно кэширует миниатюру, 3D-меш (.zsm), текстуры и деформеры элемента каталога."""
    import hashlib
    if not info or not getattr(info, 'pkg', None):
        return

    is_merged = bool(item.get('isMerged'))
    sub_idx = item.get('subIndex')
    sub_name = (item.get('subName') or '').strip()
    instance_hex = item.get('instanceHex')

    has_sub_idx = is_merged and sub_idx is not None
    sub_index_str = str(sub_idx) if has_sub_idx else None
    sub_name_param = sub_name if (has_sub_idx and sub_name) else ''
    inst_param = str(instance_hex) if instance_hex else None
    lookup_key = f"v5|{rel_path}|{sub_index_str}|{sub_name_param}|None|{inst_param}|False|False|2"

    target_inst = None
    if inst_param:
        try:
            target_inst = int(inst_param.lower().replace('0x', ''), 16)
        except ValueError:
            pass

    target_sub = None
    merge_subs = getattr(info, 'merge_data', None) or []
    if is_merged and merge_subs:
        if has_sub_idx:
            try:
                s_idx_i = int(sub_idx)
                if 0 <= s_idx_i < len(merge_subs):
                    target_sub = merge_subs[s_idx_i]
            except (TypeError, ValueError):
                pass
        if target_sub is None and sub_name:
            clean_sub_req = sub_name.lower().replace('.package', '').strip()
            for s_it in merge_subs:
                if (s_it.get('name') or '').lower().replace('.package', '').strip() == clean_sub_req:
                    target_sub = s_it
                    break

    # 1. Кэширование миниатюры карточки
    cached_thumb = cache_db.get_cached_thumb_record(lookup_key, mtime)
    if not (cached_thumb and os.path.isfile(cached_thumb)):
        target_thumb_key = None
        all_thumb_types = tuple(set(enums.THUMBNAIL_TYPES) | set(getattr(enums, 'POSE_THUMBNAIL_TYPES', ())))
        if inst_param:
            try:
                from ts4.dbpf import ResourceKey
                inst_val = None
                if ':' in inst_param or '-' in inst_param:
                    sep = ':' if ':' in inst_param else '-'
                    parts_k = [int(x, 16) for x in inst_param.split(sep)]
                    if len(parts_k) == 3:
                        tk = ResourceKey(parts_k[0], parts_k[1], parts_k[2])
                        if info.pkg.get_entry(tk):
                            target_thumb_key = tk
                        inst_val = parts_k[2]
                    else:
                        inst_val = int(inst_param.split(sep)[-1], 16)
                elif target_inst is not None:
                    inst_val = target_inst
                if inst_val is not None and not target_thumb_key:
                    target_thumb_key = _pick_largest_thumb_key(info.pkg, (inst_val,), all_thumb_types)
            except Exception:
                pass

        if not target_thumb_key and target_sub is not None:
            sub_parts = target_sub.get('parts', [])
            for p_idx in sub_parts:
                if 0 <= p_idx < len(info.parts) and getattr(info.parts[p_idx], 'thumb_key', None):
                    target_thumb_key = info.parts[p_idx].thumb_key
                    break
            if not target_thumb_key and target_sub.get('thumb_key'):
                tk_val = target_sub.get('thumb_key')
                if hasattr(tk_val, 'instance'):
                    target_thumb_key = tk_val
                elif isinstance(tk_val, str):
                    sep = ':' if ':' in tk_val else '-'
                    try:
                        parts_tk = [int(x, 16) for x in tk_val.split(sep)]
                        if len(parts_tk) == 3:
                            from ts4.dbpf import ResourceKey
                            target_thumb_key = ResourceKey(parts_tk[0], parts_tk[1], parts_tk[2])
                    except Exception:
                        pass
            if not target_thumb_key:
                sub_insts = set()
                for k_item in target_sub.get('keys', []):
                    parts_k = [int(x) for x in k_item.split('-')] if isinstance(k_item, str) else list(k_item)
                    if len(parts_k) >= 3:
                        iv = parts_k[2]
                        sub_insts.add(iv)
                        sub_insts.add(((iv & 0xFFFFFFFF) << 32) | (iv >> 32))
                if sub_insts:
                    target_thumb_key = _pick_largest_thumb_key(info.pkg, sub_insts, enums.THUMBNAIL_TYPES)

        if not target_thumb_key and not is_merged:
            for part in getattr(info, 'parts', ()):
                if getattr(part, 'thumb_key', None):
                    target_thumb_key = part.thumb_key
                    break
            if not target_thumb_key:
                for t_type in enums.THUMBNAIL_TYPES:
                    entries = list(info.pkg.by_type(t_type))
                    if entries:
                        target_thumb_key = entries[0].key
                        break

        if target_thumb_key:
            try:
                data, _ = modinfo.read_resource(info.pkg, target_thumb_key)
                if data:
                    hash_str = hashlib.md5(f"{rel_path}_{target_thumb_key.as_tuple()}_{lookup_key}".encode()).hexdigest()
                    cache_base = os.path.join(modinfo.THUMB_CACHE_DIR, hash_str + '_thumb')
                    existing_cf = find_existing_thumb_cache(cache_base)
                    if existing_cf:
                        cache_db.set_cached_thumb_record(lookup_key, mtime, existing_cf)
                    else:
                        cache_file = cache_base + '.webp'
                        success, _ = _decode_thumb(data, cache_file, False)
                        if success and os.path.exists(cache_file):
                            cache_db.set_cached_thumb_record(lookup_key, mtime, cache_file)
            except Exception:
                pass

    # 2. Кэширование 3D-меша и текстур
    all_parts = getattr(info, 'parts', ()) or ()
    cand_indices = list(target_sub.get('parts', [])) if target_sub is not None else list(range(len(all_parts)))
    if cand_indices:
        target_p_idx = None
        if inst_param:
            clean_pref = inst_param.lower().replace('0x', '')
            for p_idx in cand_indices:
                if 0 <= p_idx < len(all_parts):
                    p = all_parts[p_idx]
                    p_inst = str(getattr(p, 'instance', '') or '').lower().replace('0x', '')
                    p_hex = str(getattr(p, 'instanceHex', '') or '').lower().replace('0x', '')
                    if p_inst == clean_pref or p_hex == clean_pref:
                        target_p_idx = p_idx
                        break
        if target_p_idx is None:
            for p_idx in cand_indices:
                if 0 <= p_idx < len(all_parts):
                    p = all_parts[p_idx]
                    if getattr(p, 'thumb_key', None) or getattr(p, 'hasMesh', False) or getattr(p, 'has_mesh', False):
                        target_p_idx = p_idx
                        break
        if target_p_idx is None and 0 <= cand_indices[0] < len(all_parts):
            target_p_idx = cand_indices[0]

        if target_p_idx is not None and 0 <= target_p_idx < len(all_parts):
            part = all_parts[target_p_idx]
            try:
                info.mesh_json(target_p_idx, lod=0)
            except Exception:
                pass
            try:
                if hasattr(part, 'resolve_textures'):
                    part.resolve_textures(info.pkg)
                textures_map = getattr(part, 'textures', {}) or {}
                for map_name in ('DiffuseMap', 'EmissionMap'):
                    t_key = textures_map.get(map_name)
                    if t_key:
                        modinfo.texture_png(info.pkg, t_key, map_name)
            except Exception:
                pass

    # 3. Кэширование деформеров для пресетов и слайдеров
    cas_cat = item.get('casCat') or ''
    is_preset_or_slider = bool(
        cas_cat in ('Preset', 'Slider', 'body_presets', 'cas_sliders')
        or (isinstance(cas_cat, str) and cas_cat.startswith('preset_'))
        or item.get('bodyType') == 'Preset'
        or (target_sub and (target_sub.get('modType') in ('preset', 'slider') or target_sub.get('isPreset') or target_sub.get('isSlider')))
    )
    if is_preset_or_slider:
        try:
            filter_insts = set()
            if target_sub is not None:
                for k in target_sub.get('keys', []):
                    parts_k = [int(x) for x in k.split('-')] if isinstance(k, str) else list(k)
                    if len(parts_k) >= 3 and parts_k[0] in (enums.T_BONE_DELTA, enums.T_DEFORMER_MAP, enums.T_BLEND_GEOMETRY, enums.T_HOTSPOT):
                        filter_insts.add(parts_k[2])
            elif target_inst is not None:
                filter_insts.add(target_inst)
            from ts4 import deformers
            deformers.extract_package_deformers(full, filter_instances=filter_insts or None, sub_name=sub_name or None)
        except Exception:
            pass


@app.route('/api/package/preload_merge_cache', methods=['GET', 'POST'])
def api_package_preload_merge_cache():
    indexer.notify_user_activity(2.5)
    data = request.get_json(silent=True) or {}
    rel = (data.get('path') or request.args.get('path') or '').strip()
    full = safe_join(rel)
    if not full or not os.path.isfile(full):
        return jsonify({'error': 'Файл не найден'}), 404

    try:
        st = os.stat(full)
        mtime = st.st_mtime
    except OSError:
        mtime = 0

    def generate():
        event_queue = queue.Queue()

        def _safe_dumps(data):
            return json.dumps(data, ensure_ascii=False, default=lambda o: list(o) if isinstance(o, (set, frozenset, tuple)) else str(o))

        def worker():
            try:
                info, err = _load_info(rel)
                if err or not info:
                    event_queue.put({'type': 'error', 'error': 'Не удалось прочитать пакет'})
                    return
                merge_subs = getattr(info, 'merge_data', [])
                total = len(merge_subs)
                if total == 0:
                    event_queue.put({'type': 'done', 'total': 0, 'percent': 100, 'message': 'Нет модов для кэширования'})
                    return

                for idx, sub in enumerate(merge_subs):
                    sub_name = sub.get('name') or f"Мод {idx + 1}"
                    try:
                        _preload_single_submod_cache(info, rel, full, idx, sub, mtime)
                    except Exception as e:
                        print(f"[preload_merge_cache] Error on sub {idx} ({sub_name}): {e}")

                    pct = int(100 * (idx + 1) / total)
                    event_queue.put({
                        'type': 'progress',
                        'current': idx + 1,
                        'total': total,
                        'percent': pct,
                        'name': sub_name
                    })

                event_queue.put({
                    'type': 'done',
                    'total': total,
                    'percent': 100,
                    'message': f'Успешно закэшировано {total} элементов'
                })
            except Exception as exc:
                event_queue.put({'type': 'error', 'error': str(exc)})

        t = threading.Thread(target=worker, daemon=True)
        t.start()

        while True:
            try:
                msg = event_queue.get(timeout=0.1)
                yield _safe_dumps(msg) + '\n'
                if msg.get('type') in ('done', 'error'):
                    break
            except queue.Empty:
                if not t.is_alive():
                    yield _safe_dumps({'type': 'error', 'error': 'Кэширование неожиданно прервалось'}) + '\n'
                    break

    return Response(stream_with_context(generate()), mimetype='application/x-ndjson')


@app.route('/api/package/merge_files', methods=['POST'])
def api_package_merge_files():
    data = request.json or {}
    rel_paths = data.get('paths') or []
    raw_out_dir = (data.get('out_dir') or '').strip()
    custom_name = (data.get('custom_name') or '').strip()
    delete_sources = bool(data.get('delete_sources'))
    
    if not rel_paths or len(rel_paths) < 2:
        return jsonify({'error': 'Выберите хотя бы 2 файла для объединения'}), 400
        
    full_paths = []
    for rp in rel_paths:
        f = safe_join(rp)
        if f and os.path.isfile(f):
            full_paths.append(f)
            
    if len(full_paths) < 2:
        return jsonify({'error': 'Не удалось найти указанные файлы для объединения'}), 404
        
    # Output directory
    if not raw_out_dir:
        out_dir = os.path.dirname(full_paths[0])
    elif os.path.isabs(raw_out_dir):
        out_dir = os.path.normpath(raw_out_dir)
    else:
        resolved = safe_join(raw_out_dir)
        out_dir = resolved if resolved else os.path.normpath(os.path.join(current_mods_dir, raw_out_dir))
        
    os.makedirs(out_dir, exist_ok=True)
    
    if not custom_name:
        import datetime
        now_str = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        custom_name = f"MergedPack_{now_str}"
        
    if not custom_name.lower().endswith('.package'):
        custom_name += '.package'
        
    out_path = os.path.join(out_dir, custom_name)
    
    try:
        from ts4.merge import merge_packages
        merge_packages(full_paths, out_path)
        
        if delete_sources:
            norm_out = os.path.normpath(out_path).lower()
            for src_file in full_paths:
                if os.path.normpath(src_file).lower() != norm_out and os.path.isfile(src_file):
                    try:
                        os.remove(src_file)
                    except Exception as e:
                        print(f"Warning: could not delete {src_file}: {e}")

        try:
            from ts4 import history
            history.log_action(
                action_type='merge_create',
                category='merge',
                title='Создание merge-пака',
                target_path=rel_of(out_path) if current_mods_dir else out_path,
                target_full_path=out_path,
                target_name=custom_name,
                details={
                    'merged_count': len(full_paths),
                    'delete_sources': delete_sources,
                    'sources': [os.path.basename(f) for f in full_paths]
                }
            )
        except Exception:
            pass
                        
        return jsonify({'success': True, 'out_path': out_path, 'merged_count': len(full_paths)})
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 500


@app.route('/api/merge/pick_out_dir', methods=['POST'])
def api_merge_pick_out_dir():
    """Открывает системный диалог выбора папки для сохранения нового Merge-пака."""
    data = request.get_json(silent=True) or {}
    init_dir = (data.get('initialDir') or '').strip()
    if init_dir and not os.path.isabs(init_dir):
        resolved = safe_join(init_dir)
        init_dir = resolved or (current_mods_dir or '')
    if not init_dir or not os.path.isdir(init_dir):
        init_dir = current_mods_dir or ''
    chosen = ask_directory_dialog(title='Выберите папку для сохранения пака', initialdir=init_dir)
    if not chosen:
        return jsonify({'success': False, 'canceled': True})
    return jsonify({'success': True, 'path': os.path.normpath(chosen)})


@app.route('/api/merge/inspect_files', methods=['POST'])
def api_merge_inspect_files():
    """Проверяет список .package файлов на размер и дубликаты (внутри списка и среди модов)."""
    import hashlib
    data = request.get_json(silent=True) or {}
    raw_paths = data.get('paths') or []
    results = []
    seen_md5 = {}
    seen_sig = {}

    for raw in raw_paths:
        p = (raw or '').strip()
        full = p if (p and os.path.isabs(p) and os.path.isfile(p)) else safe_join(p)
        if not full or not os.path.isfile(full):
            continue
        norm_full = os.path.normpath(full)
        fname = os.path.basename(norm_full)
        try:
            size = int(os.path.getsize(norm_full))
        except OSError:
            size = 0

        md5_hex = ''
        try:
            h = hashlib.md5()
            with open(norm_full, 'rb') as f:
                while True:
                    chunk = f.read(65536)
                    if not chunk:
                        break
                    h.update(chunk)
            md5_hex = h.hexdigest()
        except Exception:
            pass

        is_dup = False
        dup_reason = ''
        sig = (fname.lower(), size)
        if md5_hex and md5_hex in seen_md5:
            is_dup = True
            dup_reason = f"Дубликат: {seen_md5[md5_hex]}"
        elif sig in seen_sig:
            is_dup = True
            dup_reason = f"Дубликат имени и размера: {seen_sig[sig]}"
        else:
            if md5_hex:
                seen_md5[md5_hex] = fname
            seen_sig[sig] = fname

        results.append({
            'path': norm_full,
            'name': fname,
            'size': size,
            'md5': md5_hex,
            'isDuplicate': is_dup,
            'dupReason': dup_reason,
        })

    return jsonify({'success': True, 'files': results})


_create_pack_lock = threading.Lock()
_create_pack_state = {
    'running': False,
    'done': False,
    'percent': 0,
    'currentPack': '',
    'packIndex': 0,
    'totalPacks': 0,
    'createdPacks': [],
    'error': '',
}


@app.route('/api/merge/create_from_files', methods=['POST'])
def api_merge_create_from_files():
    """Создаёт один или несколько Merge-паков с нуля с опциональным авторазбиением."""
    data = request.get_json(silent=True) or {}
    raw_paths = data.get('paths') or []
    raw_out_dir = (data.get('outDir') or '').strip()
    raw_name = (data.get('packName') or '').strip()
    auto_split = bool(data.get('autoSplit', False))
    try:
        max_files = max(1, int(data.get('maxFiles', 300)))
    except Exception:
        max_files = 300
    try:
        max_size_mb = max(1, int(data.get('maxSizeMb', 1700)))
    except Exception:
        max_size_mb = 1700
    delete_sources = bool(data.get('deleteSources', False))

    full_paths = []
    seen_paths = set()
    for p in raw_paths:
        cand = p if (p and os.path.isabs(p) and os.path.isfile(p)) else safe_join(p)
        if cand and os.path.isfile(cand):
            norm = os.path.normpath(cand)
            key = os.path.normcase(norm)
            if key not in seen_paths:
                seen_paths.add(key)
                full_paths.append(norm)

    if len(full_paths) < 1:
        return jsonify({'success': False, 'error': 'Не выбраны .package файлы'}), 400

    if not raw_out_dir:
        out_dir = current_mods_dir or os.path.dirname(full_paths[0])
    elif os.path.isabs(raw_out_dir):
        out_dir = os.path.normpath(raw_out_dir)
    else:
        resolved = safe_join(raw_out_dir)
        out_dir = resolved if resolved else os.path.normpath(os.path.join(current_mods_dir or os.path.dirname(full_paths[0]), raw_out_dir))

    os.makedirs(out_dir, exist_ok=True)

    base_name = raw_name
    if base_name.lower().endswith('.package'):
        base_name = base_name[:-8]
    if base_name.upper().endswith('_MERGED'):
        base_name = base_name[:-7]
    base_name = base_name.strip(' _-')
    if not base_name:
        import datetime
        base_name = f"MergedPack_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}"

    max_bytes = max_size_mb * 1024 * 1024
    chunks = []
    if auto_split:
        cur_chunk = []
        cur_bytes = 0
        for fp in full_paths:
            try:
                fsize = int(os.path.getsize(fp))
            except OSError:
                fsize = 0
            if cur_chunk and (len(cur_chunk) >= max_files or (cur_bytes + fsize) > max_bytes):
                chunks.append(cur_chunk)
                cur_chunk = [fp]
                cur_bytes = fsize
            else:
                cur_chunk.append(fp)
                cur_bytes += fsize
        if cur_chunk:
            chunks.append(cur_chunk)
    else:
        chunks = [full_paths]

    total_packs = len(chunks)
    with _create_pack_lock:
        _create_pack_state.update({
            'running': True,
            'done': False,
            'percent': 0,
            'currentPack': '',
            'packIndex': 0,
            'totalPacks': total_packs,
            'createdPacks': [],
            'error': '',
        })

    def _run():
        try:
            from ts4.merge import merge_packages
            from ts4 import history
            created = []
            for idx, chunk in enumerate(chunks, 1):
                pack_filename = f"{base_name}_MERGED.package" if total_packs == 1 else f"{base_name}_{idx}_MERGED.package"
                out_path = os.path.join(out_dir, pack_filename)
                with _create_pack_lock:
                    _create_pack_state['currentPack'] = pack_filename
                    _create_pack_state['packIndex'] = idx
                    _create_pack_state['percent'] = int(((idx - 1) / total_packs) * 100)

                merge_packages(chunk, out_path)
                created.append({'name': pack_filename, 'path': out_path, 'count': len(chunk)})

            if delete_sources:
                created_norm = {os.path.normcase(os.path.normpath(c['path'])) for c in created}
                for src in full_paths:
                    if os.path.normcase(src) not in created_norm and os.path.isfile(src):
                        try:
                            os.remove(src)
                        except Exception:
                            pass

            try:
                history.log_action(
                    action_type='merge_create',
                    category='merge',
                    title='Создание merge-пака',
                    target_path=created[0]['name'] if created else '',
                    target_full_path=created[0]['path'] if created else out_dir,
                    target_name=created[0]['name'] if len(created) == 1 else f"{base_name}_1..{len(created)}_MERGED",
                    details={
                        'merged_count': len(full_paths),
                        'packs_count': len(created),
                        'auto_split': auto_split,
                        'delete_sources': delete_sources,
                        'created_packs': created,
                    },
                    status='success',
                )
            except Exception:
                pass

            with _create_pack_lock:
                _create_pack_state['running'] = False
                _create_pack_state['done'] = True
                _create_pack_state['percent'] = 100
                _create_pack_state['createdPacks'] = created
        except Exception as exc:
            with _create_pack_lock:
                _create_pack_state['running'] = False
                _create_pack_state['done'] = True
                _create_pack_state['error'] = str(exc)

    threading.Thread(target=_run, daemon=True).start()
    return jsonify({'success': True, 'totalPacks': total_packs})


@app.route('/api/merge/create_status', methods=['GET'])
def api_merge_create_status():
    """Возвращает статус создания Merge-пака с нуля."""
    with _create_pack_lock:
        return jsonify(dict(_create_pack_state))


def select_files_in_explorer(folder_path, file_paths):
    """
    Открывает Проводник Windows и выделяет один или несколько файлов в папке.
    Для нескольких файлов использует Shell.Application через COM для выделения всех элементов.
    Обеспечивает надежный поиск окна (через Document.Folder.Self.Path и LocationURL)
    и фоновый опрос (до 15 секунд), пока Проводник завершает инициализацию вида.
    """
    if sys.platform != 'win32':
        if file_paths and os.path.exists(file_paths[0]):
            os.startfile(os.path.dirname(file_paths[0]))
        elif os.path.isdir(folder_path):
            os.startfile(folder_path)
        return True

    norm_folder = os.path.normcase(os.path.normpath(folder_path))
    norm_files = [os.path.normpath(f) for f in file_paths if os.path.exists(f)]

    if not norm_files:
        if os.path.isdir(folder_path):
            subprocess.Popen(f'explorer.exe "{os.path.normpath(folder_path)}"', shell=True)
            return True
        return False

    if len(norm_files) == 1:
        subprocess.Popen(f'explorer.exe /select,"{norm_files[0]}"', shell=True)
        return True

    def _get_window_folder_path(w):
        try:
            doc = getattr(w, 'Document', None)
            folder = getattr(doc, 'Folder', None)
            self_item = getattr(folder, 'Self', None)
            p = getattr(self_item, 'Path', None)
            if p:
                return os.path.normcase(os.path.normpath(p))
        except Exception:
            pass
        try:
            from urllib.parse import unquote
            url = getattr(w, 'LocationURL', '') or ''
            if url.startswith('file:///'):
                raw = unquote(url[8:]).replace('/', '\\')
                return os.path.normcase(os.path.normpath(raw))
        except Exception:
            pass
        return None

    def force_foreground_window(hwnd):
        if not hwnd:
            return
        try:
            import ctypes
            user32 = ctypes.windll.user32
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            user32.SetForegroundWindow(hwnd)
            user32.BringWindowToTop(hwnd)
        except Exception:
            pass

    def _apply_selection(shell, win, f_path, f_list):
        try:
            hwnd = getattr(win, 'HWND', 0)
            if hwnd:
                force_foreground_window(hwnd)

            folder = shell.NameSpace(os.path.normpath(f_path))
            if not folder:
                return False
            doc = getattr(win, 'Document', None)
            if not doc:
                return False

            first = True
            for fp in f_list:
                fn = os.path.basename(fp)
                it = folder.ParseName(fn)
                if it:
                    # 1 = SVSI_SELECT, 4 = SVSI_DESELECTOTHERS, 8 = SVSI_ENSUREVISIBLE
                    flags = (1 | 4 | 8) if first else 1
                    doc.SelectItem(it, flags)
                    first = False

            sel = getattr(doc, 'SelectedItems', None)
            items = sel() if callable(sel) else sel
            count = items.Count if items else 0
            return count >= len(f_list)
        except Exception:
            return False

    try:
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()

        # 1. Быстрая проверка: возможно, окно папки уже открыто в Проводнике
        try:
            shell = win32com.client.Dispatch('Shell.Application')
            for w in shell.Windows():
                if _get_window_folder_path(w) == norm_folder:
                    if _apply_selection(shell, w, folder_path, norm_files):
                        return True
        except Exception:
            pass

        # 2. Если окно еще не открыто или не готово: открываем Проводник с фокусом на первом файле
        subprocess.Popen(f'explorer.exe /select,"{norm_files[0]}"', shell=True)

        # 3. Фоновый опрос для выделения всех файлов, пока Проводник загружает папку
        def _bg_selection_worker():
            try:
                import pythoncom
                import win32com.client
                import time

                pythoncom.CoInitialize()
                try:
                    # Опрашиваем в течение до 15 секунд (50 попыток с шагом 0.3 сек)
                    for _ in range(50):
                        time.sleep(0.3)
                        try:
                            shell = win32com.client.Dispatch('Shell.Application')
                            for w in shell.Windows():
                                if _get_window_folder_path(w) == norm_folder:
                                    if _apply_selection(shell, w, folder_path, norm_files):
                                        return
                        except Exception:
                            continue
                finally:
                    pythoncom.CoUninitialize()
            except Exception:
                pass

        import threading
        t = threading.Thread(target=_bg_selection_worker, daemon=True)
        t.start()
        return True
    except Exception:
        subprocess.Popen(f'explorer.exe /select,"{norm_files[0]}"', shell=True)
        return True


@app.route('/api/open_folder', methods=['GET', 'POST'])
def api_open_folder():
    """Открывает папку или выделяет файл(ы) в Проводнике Windows."""
    if request.method == 'POST':
        data = request.get_json(silent=True) or {}
        path_val = (data.get('path') or '').strip()
        household_id = (data.get('household_id') or '').strip()
        lot_id = (data.get('lot_id') or '').strip()
        is_household = bool(data.get('is_household', False))
        is_lot = bool(data.get('is_lot', False))
        resolve_only = data.get('resolve_only', False)
    else:
        path_val = (request.args.get('path') or '').strip()
        household_id = (request.args.get('household_id') or '').strip()
        lot_id = (request.args.get('lot_id') or '').strip()
        is_household = (request.args.get('is_household', '').lower() in ('1', 'true'))
        is_lot = (request.args.get('is_lot', '').lower() in ('1', 'true'))
        resolve_only = False

    exact_files = []
    folder_dir = None
    tray_dir = current_tray_dir or load_tray_dir()

    # Determine if this is a household, lot, or tray request
    inst = None
    if household_id:
        inst = household_id.lower().replace('0x', '')
        is_household = True
    elif lot_id:
        inst = lot_id.lower().replace('0x', '')
        is_lot = True

    if not inst and path_val:
        low_p = path_val.lower().replace('\\', '/')
        if '__tray_lots__' in low_p:
            is_lot = True
            sub = low_p.split('__tray_lots__')[-1].strip('/').split('.')[0]
            inst = sub.split('!')[-1] if '!' in sub else sub
        elif '__tray__' in low_p:
            is_household = True
            sub = low_p.split('__tray__')[-1].strip('/').split('.')[0]
            inst = sub.split('!')[-1] if '!' in sub else sub
        elif any(ext in low_p for ext in ('.blueprint', '.bpi', '.room', '.rmi')):
            is_lot = True
            bname = os.path.basename(low_p).split('.')[0]
            inst = bname.split('!')[-1] if '!' in bname else bname
        elif any(ext in low_p for ext in ('.trayitem', '.householdbinary', '.hhi', '.sgi')):
            bname = os.path.basename(low_p).split('.')[0]
            inst = bname.split('!')[-1] if '!' in bname else bname
            if tray_dir and os.path.isdir(tray_dir):
                lot_f = tray.get_lot_exact_files(tray_dir, instance_hex=inst)
                if lot_f:
                    is_lot = True
                    exact_files = lot_f
                else:
                    is_household = True
            else:
                is_household = True

    if is_lot or (path_val and (path_val.startswith('__tray_lots__') or path_val.startswith('__tray_lots/'))):
        if not tray_dir or not os.path.isdir(tray_dir):
            return jsonify({'error': 'Папка Tray не найдена'}), 404
        folder_dir = tray_dir
        if not exact_files:
            exact_files = tray.get_lot_exact_files(tray_dir, instance_hex=inst)
        if exact_files:
            target = exact_files[0]
        else:
            target = tray_dir
    elif is_household or (path_val and (path_val.startswith('__tray__') or path_val.startswith('__tray/'))) or (inst and (not path_val or path_val.startswith('__tray'))):
        if not tray_dir or not os.path.isdir(tray_dir):
            return jsonify({'error': 'Папка Tray не найдена'}), 404
        folder_dir = tray_dir
        if not exact_files:
            exact_files = tray.get_household_exact_files(tray_dir, instance_hex=inst)
        if exact_files:
            target = exact_files[0]
        else:
            target = tray_dir
    elif not path_val and not inst:
        if current_mods_dir and os.path.exists(current_mods_dir):
            target = current_mods_dir
        else:
            return jsonify({'error': 'Путь не указан'}), 400
    else:
        target = path_val
        full_rel = safe_join(path_val)
        if full_rel and os.path.exists(full_rel):
            target = full_rel
        elif tray_dir and os.path.exists(os.path.join(tray_dir, path_val)):
            target = os.path.join(tray_dir, path_val)

        if os.path.isdir(target):
            folder_dir = target
            exact_files = tray.get_household_exact_files(target, instance_hex=inst)
            if not exact_files and is_household:
                try:
                    exact_files = [os.path.join(target, f) for f in os.listdir(target) if not f.startswith('._') and os.path.isfile(os.path.join(target, f))]
                except Exception:
                    exact_files = []
            if exact_files:
                target = exact_files[0]
        elif os.path.isfile(target):
            low_t = os.path.basename(target).lower()
            if any(low_t.endswith(ext) for ext in ('.blueprint', '.bpi', '.room', '.rmi')):
                folder_dir = os.path.dirname(target)
                if not inst:
                    bname = low_t.split('.')[0]
                    inst = bname.split('!')[-1] if '!' in bname else bname
                exact_files = tray.get_lot_exact_files(folder_dir, instance_hex=inst)
            elif any(low_t.endswith(ext) for ext in ('.trayitem', '.householdbinary', '.hhi', '.sgi')):
                folder_dir = os.path.dirname(target)
                if not inst:
                    bname = low_t.split('.')[0]
                    inst = bname.split('!')[-1] if '!' in bname else bname
                lot_f = tray.get_lot_exact_files(folder_dir, instance_hex=inst)
                if lot_f:
                    exact_files = lot_f
                else:
                    exact_files = tray.get_household_exact_files(folder_dir, instance_hex=inst)

    if not os.path.exists(target):
        return jsonify({'error': 'Путь не найден'}), 404

    norm_target = os.path.normpath(target)
    handled_multi = False

    # If there are multiple exact files, select ALL of them in Explorer
    if exact_files and len(exact_files) > 1 and folder_dir:
        select_files_in_explorer(folder_dir, exact_files)
        handled_multi = True
    elif not resolve_only:
        try:
            if exact_files and folder_dir:
                select_files_in_explorer(folder_dir, exact_files)
            elif sys.platform == 'win32':
                if os.path.isfile(norm_target):
                    subprocess.Popen(f'explorer.exe /select,"{norm_target}"', shell=True)
                else:
                    subprocess.Popen(f'explorer.exe "{norm_target}"', shell=True)
            else:
                if os.path.isfile(norm_target):
                    os.startfile(os.path.dirname(norm_target))
                else:
                    os.startfile(norm_target)
        except Exception as exc:
            return jsonify({'success': False, 'error': str(exc)}), 500

    return jsonify({'success': True, 'fullPath': norm_target, 'exactFiles': exact_files, 'handled': handled_multi})


def _is_file_locked_error(exc):
    """True, если ошибка ФС вызвана блокировкой файла (занят другим процессом / нет доступа)."""
    if isinstance(exc, PermissionError):
        return True
    if isinstance(exc, OSError):
        # WinError 32 (sharing violation), 33 (lock violation), 5 (access denied)
        if getattr(exc, 'winerror', None) in (5, 32, 33):
            return True
        if getattr(exc, 'errno', None) in (13, 16):  # EACCES, EBUSY
            return True
    return False


def _file_op_error_payload(exc, rel_path=None):
    """Единый формат ошибки файловых операций для фронтенда (с признаком блокировки и статусом игры)."""
    locked = _is_file_locked_error(exc)
    game_running = False
    if locked:
        try:
            game_running = bool(game_status.check_game_process().get('isRunning'))
        except Exception:
            game_running = False
    payload = {
        'success': False,
        'error': str(exc),
        'path': rel_path,
        'locked': locked,
        'game_running': game_running,
    }
    if locked:
        payload['error_code'] = 'file_locked_game' if game_running else 'file_locked'
    return payload


def _file_op_error_response(exc, rel_path=None):
    payload = _file_op_error_payload(exc, rel_path)
    return jsonify(payload), (423 if payload['locked'] else 500)


@app.route('/api/folder/rename', methods=['POST'])
def api_folder_rename():
    data = request.json or {}
    rel_path = (data.get('path') or '').strip().replace('\\', '/')
    new_name = (data.get('new_name') or '').strip()
    
    if not rel_path:
        return jsonify({'success': False, 'error': 'Нельзя переименовать корневую папку Mods'}), 400
    if not new_name:
        return jsonify({'success': False, 'error': 'Укажите новое имя папки'}), 400
        
    invalid_chars = set('<>:"/\\|?*')
    if any(c in invalid_chars for c in new_name):
        return jsonify({'success': False, 'error': 'Имя папки содержит недопустимые символы (/ \\ : * ? " < > |)'}), 400
        
    old_full = safe_join(rel_path)
    if not old_full or not os.path.isdir(old_full):
        return jsonify({'success': False, 'error': 'Папка не найдена'}), 404
        
    parent_dir = os.path.dirname(old_full)
    new_full = os.path.join(parent_dir, new_name)
    
    if os.path.exists(new_full):
        return jsonify({'success': False, 'error': f'Папка с именем «{new_name}» уже существует'}), 400
        
    try:
        os.rename(old_full, new_full)
        new_rel = rel_of(new_full)
        invalidate_tree_cache()
        try:
            from ts4 import history
            history.log_action(
                action_type='folder_rename',
                category='rename',
                title='Переименование папки',
                target_path=new_rel,
                target_full_path=new_full,
                target_name=new_name,
                details={'old_path': rel_path, 'new_path': new_rel}
            )
        except Exception:
            pass
        return jsonify({'success': True, 'old_path': rel_path, 'new_path': new_rel, 'new_name': new_name})
    except Exception as exc:
        return _file_op_error_response(exc, rel_path)


@app.route('/api/folder/move', methods=['POST'])
def api_folder_move():
    data = request.json or {}
    rel_path = (data.get('path') or '').strip().replace('\\', '/')
    dest_dir_input = (data.get('dest_dir') if data.get('dest_dir') is not None else '').strip().replace('\\', '/')

    if not rel_path:
        return jsonify({'success': False, 'error': 'Нельзя переместить корневую папку Mods'}), 400

    src_full = safe_join(rel_path)
    if not src_full or not os.path.isdir(src_full):
        return jsonify({'success': False, 'error': 'Исходная папка не найдена'}), 404

    if os.path.isabs(dest_dir_input):
        dest_full = os.path.normpath(dest_dir_input)
    else:
        dest_full = _resolve_mods_dir_path(dest_dir_input)

    if not dest_full or not os.path.isdir(dest_full):
        return jsonify({'success': False, 'error': 'Папка назначения не найдена'}), 404

    src_abs = os.path.abspath(src_full)
    dest_abs = os.path.abspath(dest_full)
    src_norm = os.path.normcase(src_abs)
    dest_norm = os.path.normcase(dest_abs)
    if src_norm == dest_norm or dest_norm.startswith(src_norm + os.sep):
        return jsonify({'success': False, 'error': 'Нельзя переместить папку внутрь самой себя или своей подпапки'}), 400
    if os.path.normcase(os.path.dirname(src_abs)) == dest_norm:
        return jsonify({'success': False, 'error': 'Папка уже находится внутри выбранной папки'}), 400

    folder_name = os.path.basename(src_abs)
    target_final = os.path.join(dest_abs, folder_name)
    if os.path.exists(target_final):
        return jsonify({'success': False, 'error': f'В папке назначения уже есть папка с именем «{folder_name}»'}), 400

    # Collect relative paths of nested files before moving so caches/DBPF handles can sync cleanly
    old_file_rels = []
    for root_walk, _, files_walk in os.walk(src_abs):
        for fn in files_walk:
            f_abs = os.path.join(root_walk, fn)
            rel_inside = os.path.relpath(f_abs, src_abs).replace('\\', '/')
            old_file_rels.append((f_abs, f'{rel_path}/{rel_inside}', rel_inside))

    try:
        from ts4.merge import _evict_dbpf_cache
        for f_abs, _, _ in old_file_rels:
            try:
                _evict_dbpf_cache(f_abs)
            except Exception:
                pass
    except Exception:
        pass

    try:
        import shutil
        shutil.move(src_abs, target_final)
        root_mods_abs = os.path.abspath(current_mods_dir)
        root_mods_norm = os.path.normcase(root_mods_abs)
        if os.path.normcase(os.path.abspath(target_final)).startswith(root_mods_norm + os.sep):
            new_rel = rel_of(target_final)
            for _, old_file_rel, rel_inside in old_file_rels:
                new_file_rel = f'{new_rel}/{rel_inside}'.replace('\\', '/')
                new_file_abs = os.path.join(target_final, rel_inside.replace('/', os.sep))
                try:
                    cache_db.sync_bb_file_renamed(old_file_rel, new_file_rel, new_full=new_file_abs)
                    game_catalog.sync_renamed(old_file_rel, new_file_rel, new_full=new_file_abs)
                except Exception:
                    pass
        else:
            new_rel = target_final
        invalidate_tree_cache()
        try:
            from ts4 import history
            history.log_action(
                action_type='folder_move',
                category='rename',
                title='Перемещение папки',
                target_path=new_rel,
                target_full_path=target_final,
                target_name=folder_name,
                details={'from_path': rel_path, 'dest_dir': dest_dir_input, 'new_path': new_rel}
            )
        except Exception:
            pass
        return jsonify({'success': True, 'old_path': rel_path, 'new_path': new_rel, 'out_path': target_final})
    except Exception as exc:
        invalidate_tree_cache()
        return _file_op_error_response(exc, rel_path)


@app.route('/api/folder/delete', methods=['POST'])
def api_folder_delete():
    data = request.json or {}
    rel_path = (data.get('path') or '').strip().replace('\\', '/')
    
    if not rel_path:
        return jsonify({'success': False, 'error': 'Нельзя удалить корневую папку Mods'}), 400
        
    full = safe_join(rel_path)
    if not full or not os.path.isdir(full):
        return jsonify({'success': False, 'error': 'Папка не найдена'}), 404
        
    if os.path.normpath(full).lower() == os.path.normpath(current_mods_dir).lower():
        return jsonify({'success': False, 'error': 'Нельзя удалить главную папку Mods'}), 400
        
    try:
        import shutil
        shutil.rmtree(full)
        invalidate_tree_cache()
        try:
            cache_db.sync_mod_files_changed(deleted_prefixes=[rel_path])
        except Exception:
            pass
        try:
            from ts4 import history
            history.log_action(
                action_type='folder_delete',
                category='delete',
                title='Удаление папки',
                target_path=rel_path,
                target_full_path=full,
                target_name=os.path.basename(full),
                details={'deleted_path': rel_path}
            )
        except Exception:
            pass
        return jsonify({'success': True, 'deleted_path': rel_path})
    except Exception as exc:
        # rmtree мог удалить часть файлов до ошибки — обновляем дерево
        invalidate_tree_cache()
        return _file_op_error_response(exc, rel_path)


@app.route('/api/package/delete_file', methods=['POST'])
def api_package_delete_file():
    data = request.json or {}
    rel_path = (data.get('path') or '').strip()
    backup_dir = (data.get('backup_dir') or '').strip()
    full = safe_join(rel_path)
    if not full or not os.path.isfile(full):
        return jsonify({'error': 'Файл не найден'}), 404

    backed_up = False
    if backup_dir:
        try:
            backed_up = _backup_mod_file_before_delete(full, rel_path, backup_dir, overwrite=True)
        except Exception as bke:
            return jsonify({'success': False, 'error': f'Ошибка создания резервной копии: {bke}'}), 500
        
    try:
        from ts4.recycle import move_to_recycle_bin
        f_size = os.path.getsize(full) if os.path.exists(full) else 0
        move_to_recycle_bin(full)
        invalidate_tree_cache()
        try:
            cache_db.sync_bb_file_deleted(rel_path)
            game_catalog.sync_deleted(rel_path)
        except Exception:
            pass
        try:
            from ts4 import history
            log_details = {'file_size': f_size, 'recycled': True, 'backed_up': backed_up}
            if backed_up:
                log_details['backup_dir'] = backup_dir
            history.log_action(
                action_type='mod_delete',
                category='delete',
                title='Удаление мода',
                target_path=rel_path,
                target_full_path=full,
                target_name=os.path.basename(full),
                details=log_details
            )
        except Exception:
            pass
        return jsonify({'success': True, 'recycled': True, 'backed_up': backed_up, 'backup_dir': backup_dir if backed_up else ''})
    except Exception as exc:
        return _file_op_error_response(exc, rel_path)

@app.route('/api/package/rename', methods=['POST'])
def api_package_rename():
    data = request.json or {}
    rel_path = (data.get('path') or '').strip().replace('\\', '/')
    new_name_raw = (data.get('new_name') or '').strip()

    if not rel_path:
        return jsonify({'success': False, 'error': 'Файл не указан'}), 400
    if not new_name_raw:
        return jsonify({'success': False, 'error': 'Укажите новое имя файла'}), 400

    invalid_chars = set('<>:"/\\|?*')
    if any(c in invalid_chars for c in new_name_raw):
        return jsonify({'success': False, 'error': 'Имя файла содержит недопустимые символы (/ \\ : * ? " < > |)'}), 400

    full = safe_join(rel_path)
    if not full or not os.path.isfile(full):
        return jsonify({'success': False, 'error': 'Файл не найден'}), 404

    parent_dir = os.path.dirname(full)
    old_filename = os.path.basename(full)

    # Preserve original extension (.package, .packageOFF, .ts4script, .ts4scriptOFF, etc.)
    old_low = old_filename.lower()
    orig_ext = ''
    for ext_cand in ('.packageoff', '.ts4scriptoff', '.package', '.ts4script'):
        if old_low.endswith(ext_cand):
            orig_ext = old_filename[len(old_filename) - len(ext_cand):]
            break
    if not orig_ext:
        _, orig_ext = os.path.splitext(old_filename)

    clean_stem = new_name_raw
    if orig_ext and clean_stem.lower().endswith(orig_ext.lower()):
        clean_stem = clean_stem[:len(clean_stem) - len(orig_ext)].strip()
    clean_stem = clean_stem.rstrip('. ')
    if not clean_stem:
        return jsonify({'success': False, 'error': 'Укажите корректное имя файла'}), 400

    new_filename = clean_stem + orig_ext
    new_full = os.path.join(parent_dir, new_filename)

    if new_filename == old_filename:
        return jsonify({
            'success': True,
            'old_path': rel_path,
            'new_path': rel_path,
            'new_name': new_filename
        })

    if os.path.normcase(new_full) != os.path.normcase(full) and os.path.exists(new_full):
        return jsonify({'success': False, 'error': f'Файл с именем «{new_filename}» уже существует в этой папке'}), 400

    try:
        try:
            from ts4.merge import _evict_dbpf_cache
            _evict_dbpf_cache(full)
        except Exception:
            pass
        os.rename(full, new_full)
        new_rel = rel_of(new_full)
        invalidate_tree_cache()
        try:
            cache_db.sync_bb_file_renamed(rel_path, new_rel, new_full=new_full)
            game_catalog.sync_renamed(rel_path, new_rel, new_full=new_full)
        except Exception:
            pass
        try:
            from ts4 import history
            history.log_action(
                action_type='mod_rename',
                category='rename',
                title='Переименование мода',
                target_path=new_rel,
                target_full_path=new_full,
                target_name=new_filename,
                details={
                    'old_name': old_filename,
                    'new_name': new_filename,
                    'old_path': rel_path,
                    'new_path': new_rel
                }
            )
        except Exception:
            pass
        return jsonify({
            'success': True,
            'old_path': rel_path,
            'new_path': new_rel,
            'new_name': new_filename
        })
    except Exception as exc:
        return _file_op_error_response(exc, rel_path)


def _resolve_mods_dir_path(rel_dir=''):
    """Возвращает абсолютный путь к папке внутри current_mods_dir или None при выходе за её пределы."""
    if not current_mods_dir or not os.path.isdir(current_mods_dir):
        return None
    mods_root = os.path.abspath(current_mods_dir)
    clean = (rel_dir or '').strip().replace('\\', '/').strip('/')
    if not clean or clean == '.':
        return mods_root
    full = os.path.abspath(os.path.normpath(os.path.join(mods_root, clean)))
    norm_root = os.path.normcase(mods_root)
    norm_full = os.path.normcase(full)
    if norm_full == norm_root or norm_full.startswith(norm_root + os.sep):
        return full
    return None


@app.route('/api/folder/create', methods=['POST'])
def api_folder_create():
    data = request.json or {}
    parent_rel = (data.get('parent_dir') or '').strip().replace('\\', '/')
    folder_name = (data.get('name') or '').strip()

    if not folder_name or folder_name in ('.', '..'):
        return jsonify({'success': False, 'error': 'Укажите корректное имя папки'}), 400
    invalid_chars = set('<>:"/\\|?*')
    if any(c in invalid_chars for c in folder_name):
        return jsonify({'success': False, 'error': 'Имя папки содержит недопустимые символы (/ \\ : * ? " < > |)'}), 400

    parent_full = _resolve_mods_dir_path(parent_rel)
    if not parent_full or not os.path.isdir(parent_full):
        return jsonify({'success': False, 'error': 'Родительская папка не найдена'}), 404

    new_full = os.path.abspath(os.path.join(parent_full, folder_name))
    if os.path.exists(new_full):
        return jsonify({'success': False, 'error': f'Папка с именем «{folder_name}» уже существует'}), 400

    try:
        os.makedirs(new_full, exist_ok=False)
        new_rel = rel_of(new_full)
        invalidate_tree_cache()
        return jsonify({'success': True, 'rel_path': new_rel, 'name': folder_name})
    except Exception as exc:
        return _file_op_error_response(exc, parent_rel or folder_name)


@app.route('/api/package/move', methods=['POST'])
def api_package_move():
    data = request.json or {}
    raw_paths = data.get('paths')
    if not isinstance(raw_paths, list):
        single = data.get('path')
        raw_paths = [single] if single else []

    rel_paths = []
    seen = set()
    for p in raw_paths:
        rp = str(p or '').strip().replace('\\', '/')
        if rp and rp not in seen:
            seen.add(rp)
            rel_paths.append(rp)

    if not rel_paths:
        return jsonify({'success': False, 'error': 'Не указаны файлы для переноса'}), 400

    dest_input = (data.get('dest_dir') if data.get('dest_dir') is not None else '').strip().replace('\\', '/')
    dest_full = _resolve_mods_dir_path(dest_input)
    if not dest_full or not os.path.isdir(dest_full):
        return jsonify({'success': False, 'error': 'Целевая папка внутри Mods не найдена'}), 404

    mods_root = os.path.abspath(current_mods_dir)
    norm_mods_root = os.path.normcase(mods_root)
    dest_rel = rel_of(dest_full)
    if dest_rel == '.':
        dest_rel = ''

    import shutil
    try:
        from ts4.merge import _evict_dbpf_cache
    except Exception:
        _evict_dbpf_cache = None

    moved_items = []
    conflicts = []
    skipped_same = []
    errors = []

    for rp in rel_paths:
        src_full = safe_join(rp)
        if not src_full or not os.path.isfile(src_full):
            errors.append({'path': rp, 'error': 'Файл не найден'})
            continue
        src_abs = os.path.abspath(src_full)
        if not os.path.normcase(src_abs).startswith(norm_mods_root + os.sep):
            errors.append({'path': rp, 'error': 'Файл находится вне папки Mods'})
            continue

        filename = os.path.basename(src_abs)
        if os.path.normcase(os.path.dirname(src_abs)) == os.path.normcase(dest_full):
            skipped_same.append(rp)
            continue

        dest_file = os.path.join(dest_full, filename)
        if os.path.exists(dest_file):
            conflicts.append(filename)
            continue

        try:
            if _evict_dbpf_cache:
                try:
                    _evict_dbpf_cache(src_abs)
                except Exception:
                    pass
            shutil.move(src_abs, dest_file)
            new_rel = rel_of(dest_file)
            try:
                cache_db.sync_bb_file_renamed(rp, new_rel, new_full=dest_file)
                game_catalog.sync_renamed(rp, new_rel, new_full=dest_file)
                overrides.overrides_scanner.update_moved_target(rp, new_rel)
            except Exception:
                pass
            moved_items.append({
                'old_path': rp,
                'new_path': new_rel,
                'name': filename,
                'full_path': dest_file,
            })
        except Exception as exc:
            if len(rel_paths) == 1:
                return _file_op_error_response(exc, rp)
            errors.append({'path': rp, 'error': str(exc)})

    if moved_items:
        invalidate_tree_cache()
        try:
            from ts4 import history
            if len(moved_items) == 1:
                m = moved_items[0]
                history.log_action(
                    action_type='mod_move',
                    category='rename',
                    title='Перемещение мода',
                    target_path=m['new_path'],
                    target_full_path=m['full_path'],
                    target_name=m['name'],
                    details={
                        'old_path': m['old_path'],
                        'new_path': m['new_path'],
                        'dest_dir': dest_rel,
                        'name': m['name'],
                    }
                )
            else:
                history.log_action(
                    action_type='mod_batch_move',
                    category='rename',
                    title='Массовое перемещение модов',
                    target_path=dest_rel,
                    target_name=f'{len(moved_items)}',
                    details={
                        'count': len(moved_items),
                        'dest_dir': dest_rel,
                        'moved': [
                            {'old_path': m['old_path'], 'new_path': m['new_path'], 'name': m['name']}
                            for m in moved_items[:25]
                        ],
                    }
                )
        except Exception:
            pass

    if not moved_items:
        if conflicts and not errors and not skipped_same:
            msg = (
                f'Файл с именем «{conflicts[0]}» уже существует в целевой папке'
                if len(conflicts) == 1
                else f'Файлы уже существуют в целевой папке ({len(conflicts)})'
            )
            return jsonify({'success': False, 'error': msg, 'conflicts': conflicts, 'skipped_same': skipped_same}), 400
        if skipped_same and not conflicts and not errors:
            return jsonify({'success': False, 'error': 'Выбранные моды уже находятся в этой папке', 'skipped_same': skipped_same}), 400
        err_msg = errors[0]['error'] if errors else 'Не удалось перенести файлы'
        return jsonify({'success': False, 'error': err_msg, 'errors': errors, 'conflicts': conflicts}), 400

    return jsonify({
        'success': True,
        'moved_count': len(moved_items),
        'moved': [{'old_path': m['old_path'], 'new_path': m['new_path'], 'name': m['name']} for m in moved_items],
        'dest_dir': dest_rel,
        'conflicts': conflicts,
        'skipped_same': skipped_same,
        'errors': errors,
    })


@app.route('/api/package/save_as', methods=['POST'])
def api_package_save_as():
    data = request.json or {}
    rel_path = (data.get('path') or '').strip()
    sub_name = (data.get('sub_name') or '').strip()
    full = safe_join(rel_path)
    if not full or not os.path.isfile(full):
        return jsonify({'error': 'Файл не найден'}), 404
        
    try:
        import shutil
        init_dir = os.path.dirname(full)
        if sub_name:
            safe_sub = ''.join('_' if c in '<>:"/\\|?*' else c for c in sub_name).strip() or 'mod'
            init_file = safe_sub if safe_sub.lower().endswith('.package') else f"{safe_sub}.package"
        else:
            init_file = os.path.basename(full)
        save_path = (data.get('save_path') or '').strip()
        if not save_path:
            save_path = ask_save_filename_dialog(
                title="Сохранить мод как",
                initialdir=init_dir,
                initialfile=init_file
            )
            
        if not save_path:
            return jsonify({'success': False, 'canceled': True})

        if sub_name:
            try:
                from ts4.merge import export_mods_from_package
                out_dir = os.path.dirname(save_path) or init_dir
                out_name = os.path.basename(save_path)
                saved_to = export_mods_from_package(full, [sub_name], out_dir, 'single', custom_name=out_name)
                return jsonify({'success': True, 'saved_to': saved_to})
            except Exception as sub_exc:
                if 'not a merged pack' not in str(sub_exc).lower():
                    raise

        shutil.copy2(full, save_path)
        return jsonify({'success': True, 'saved_to': save_path})
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 500


@app.route('/api/s4s/open', methods=['POST'])
def api_s4s_open():
    data = request.json or {}
    rel_path = (data.get('path') or '').strip()
    if not rel_path:
        return jsonify({'error': 'Файл не указан'}), 400
        
    full = safe_join(rel_path)
    if not full or not os.path.isfile(full):
        return jsonify({'error': 'Файл не найден'}), 404
        
    exe = find_s4s_exe(current_s4s_path)
    if not exe or not os.path.isfile(exe):
        return jsonify({'success': False, 'not_found': True, 'error': 'Sims 4 Studio не найден. Укажите путь к Sims 4 Studio (папку или S4Studio.exe) в настройках.'}), 400
        
    try:
        import subprocess
        subprocess.Popen([exe, full])
        return jsonify({'success': True, 'exe': exe, 'file': full})
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 500


@app.route('/api/rigs')
def api_rigs():
    """Доступные манекены из public/rig/manifest.json."""
    path = os.path.join(RIG_DIR, 'manifest.json')
    if not os.path.isfile(path):
        return jsonify({'rigs': []})
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return jsonify(json.load(f))
    except Exception as exc:
        return jsonify({'rigs': [], 'error': str(exc)}), 500


@app.route('/api/package/toggle_enabled', methods=['POST'])
def api_package_toggle_enabled():
    data = request.json or {}
    rel_path = (data.get('path') or '').strip()
    force_enable = data.get('enable')  # None, True, False
    
    full = safe_join(rel_path)
    if not full or not os.path.isfile(full):
        return jsonify({'success': False, 'error': 'Файл не найден'}), 404
        
    low = full.lower()
    is_currently_disabled = low.endswith(('.packageoff', '.ts4scriptoff'))
    if force_enable is not None:
        if force_enable and not is_currently_disabled:
            return jsonify({'success': True, 'path': rel_path, 'is_disabled': False})
        if not force_enable and is_currently_disabled:
            return jsonify({'success': True, 'path': rel_path, 'is_disabled': True})
            
    parent_dir = os.path.dirname(full)
    filename = os.path.basename(full)
    
    if is_currently_disabled:
        new_filename = re.sub(r'off$', '', filename, flags=re.IGNORECASE)
        new_is_disabled = False
    else:
        new_filename = filename + 'OFF'
        new_is_disabled = True
        
    new_full = os.path.join(parent_dir, new_filename)
    if os.path.exists(new_full) and new_full.lower() != full.lower():
        return jsonify({'success': False, 'error': f'Файл с именем {new_filename} уже существует'}), 400
        
    try:
        os.rename(full, new_full)
        invalidate_tree_cache()
        new_rel = rel_of(new_full)
        try:
            cache_db.sync_bb_file_renamed(rel_path, new_rel, new_full)
            game_catalog.sync_renamed(rel_path, new_rel, new_full=new_full)
        except Exception:
            pass
        try:
            from ts4 import history
            history.log_action(
                action_type='mod_toggle',
                category='toggle',
                title='Включение мода' if not new_is_disabled else 'Отключение мода',
                target_path=new_rel,
                target_full_path=new_full,
                target_name=new_filename,
                details={
                    'old_path': rel_path,
                    'new_path': new_rel,
                    'is_disabled': new_is_disabled
                }
            )
        except Exception:
            pass
        return jsonify({
            'success': True,
            'old_path': rel_path,
            'new_path': new_rel,
            'path': new_rel,
            'is_disabled': new_is_disabled,
            'name': new_filename
        })
    except Exception as exc:
        return _file_op_error_response(exc, rel_path)


def _rename_mod_with_retry(src, dst, retries=5):
    """Переименование файла мода с короткими повторами при временной блокировке (Defender/индексатор/Explorer)."""
    last_exc = None
    for attempt in range(retries):
        try:
            os.rename(src, dst)
            return True
        except (PermissionError, OSError) as exc:
            last_exc = exc
            winerr = getattr(exc, 'winerror', None)
            if isinstance(exc, PermissionError) or winerr in (5, 32, 33):
                if attempt < retries - 1:
                    time.sleep(0.04 * (attempt + 1))
                    continue
            raise
    if last_exc:
        raise last_exc
    return False


_BATCH_TOGGLE_PROGRESS_LOCK = threading.Lock()
_BATCH_TOGGLE_PROGRESS = {
    'active': False,
    'done': 0,
    'total': 0,
    'current_file': '',
    'stage': '',
    'enable': False,
}


@app.route('/api/package/toggle_progress')
def api_package_toggle_progress():
    """Возвращает текущий прогресс массового включения/отключения модов."""
    with _BATCH_TOGGLE_PROGRESS_LOCK:
        return jsonify(dict(_BATCH_TOGGLE_PROGRESS))


@app.route('/api/package/batch_toggle_enabled', methods=['POST'])
def api_package_batch_toggle_enabled():
    indexer.notify_user_activity(5.0)
    data = request.json or {}
    rel_paths = data.get('paths') or []
    force_enable = data.get('enable')  # True or False or None
    
    if not rel_paths:
        return jsonify({'success': False, 'error': 'Список файлов пуст'}), 400
        
    results = []
    failed = []
    retry_queue = []

    def _try_batch_item(rp, full, new_full, new_filename, new_is_disabled, is_final=False):
        try:
            _rename_mod_with_retry(full, new_full, retries=(6 if is_final else 3))
            new_rel = rel_of(new_full)
            try:
                cache_db.sync_bb_file_renamed(rp, new_rel, new_full)
            except Exception:
                pass
            results.append({
                'old_path': rp,
                'new_path': new_rel,
                'is_disabled': new_is_disabled,
                'name': new_filename
            })
        except Exception as e:
            winerr = getattr(e, 'winerror', None)
            if not is_final and (isinstance(e, PermissionError) or winerr in (5, 32, 33)):
                retry_queue.append((rp, full, new_full, new_filename, new_is_disabled))
            else:
                print(f"Error toggling {full}: {e}")
                failed.append(_file_op_error_payload(e, rp))

    total_paths = len(rel_paths)
    with _BATCH_TOGGLE_PROGRESS_LOCK:
        _BATCH_TOGGLE_PROGRESS['active'] = True
        _BATCH_TOGGLE_PROGRESS['done'] = 0
        _BATCH_TOGGLE_PROGRESS['total'] = total_paths
        _BATCH_TOGGLE_PROGRESS['current_file'] = ''
        _BATCH_TOGGLE_PROGRESS['stage'] = 'processing'
        _BATCH_TOGGLE_PROGRESS['enable'] = bool(force_enable)

    try:
        for idx, rp in enumerate(rel_paths):
            with _BATCH_TOGGLE_PROGRESS_LOCK:
                _BATCH_TOGGLE_PROGRESS['current_file'] = os.path.basename(str(rp or ''))

            full = safe_join(rp)
            if not full or not os.path.isfile(full):
                with _BATCH_TOGGLE_PROGRESS_LOCK:
                    _BATCH_TOGGLE_PROGRESS['done'] = idx + 1
                continue

            low = full.lower()
            is_currently_disabled = low.endswith(('.packageoff', '.ts4scriptoff'))
            if force_enable is not None:
                if force_enable and not is_currently_disabled:
                    results.append({'old_path': rp, 'new_path': rp, 'is_disabled': False})
                    with _BATCH_TOGGLE_PROGRESS_LOCK:
                        _BATCH_TOGGLE_PROGRESS['done'] = idx + 1
                    continue
                if not force_enable and is_currently_disabled:
                    results.append({'old_path': rp, 'new_path': rp, 'is_disabled': True})
                    with _BATCH_TOGGLE_PROGRESS_LOCK:
                        _BATCH_TOGGLE_PROGRESS['done'] = idx + 1
                    continue

            parent_dir = os.path.dirname(full)
            filename = os.path.basename(full)

            if is_currently_disabled:
                new_filename = re.sub(r'off$', '', filename, flags=re.IGNORECASE)
                new_is_disabled = False
            else:
                new_filename = filename + 'OFF'
                new_is_disabled = True

            new_full = os.path.join(parent_dir, new_filename)
            if os.path.exists(new_full) and new_full.lower() != full.lower():
                with _BATCH_TOGGLE_PROGRESS_LOCK:
                    _BATCH_TOGGLE_PROGRESS['done'] = idx + 1
                continue

            _try_batch_item(rp, full, new_full, new_filename, new_is_disabled, is_final=False)
            with _BATCH_TOGGLE_PROGRESS_LOCK:
                _BATCH_TOGGLE_PROGRESS['done'] = idx + 1

        if retry_queue:
            with _BATCH_TOGGLE_PROGRESS_LOCK:
                _BATCH_TOGGLE_PROGRESS['stage'] = 'retrying'
            time.sleep(0.25)
            for item in retry_queue:
                with _BATCH_TOGGLE_PROGRESS_LOCK:
                    _BATCH_TOGGLE_PROGRESS['current_file'] = item[3]
                _try_batch_item(*item, is_final=True)

        with _BATCH_TOGGLE_PROGRESS_LOCK:
            _BATCH_TOGGLE_PROGRESS['stage'] = 'finalizing'
            _BATCH_TOGGLE_PROGRESS['done'] = total_paths
            _BATCH_TOGGLE_PROGRESS['current_file'] = ''
        invalidate_tree_cache()
    finally:
        with _BATCH_TOGGLE_PROGRESS_LOCK:
            _BATCH_TOGGLE_PROGRESS['active'] = False
            _BATCH_TOGGLE_PROGRESS['stage'] = ''
            _BATCH_TOGGLE_PROGRESS['current_file'] = ''

    if results:
        try:
            from ts4 import history
            first_state = results[0].get('is_disabled') if results else False
            history.log_action(
                action_type='mod_batch_toggle',
                category='toggle',
                title='Массовое включение модов' if not first_state else 'Массовое отключение модов',
                target_path='',
                target_name=f'Модов: {len(results)}',
                details={
                    'count': len(results),
                    'files': [r.get('name') for r in results[:10]],
                    'is_disabled': first_state
                }
            )
        except Exception:
            pass
    return jsonify({'success': True, 'changed': results, 'count': len(results),
                    'failed': failed, 'failed_count': len(failed),
                    'game_running': any(f.get('game_running') for f in failed)})


@app.route('/api/folder/toggle_enabled', methods=['POST'])
def api_folder_toggle_enabled():
    indexer.notify_user_activity(5.0)
    data = request.json or {}
    rel_path = (data.get('path') or '').strip().replace('\\', '/')
    enable = bool(data.get('enable', True))
    
    target = safe_join(rel_path)
    if not target or not os.path.isdir(target):
        return jsonify({'success': False, 'error': 'Папка не найдена'}), 404
        
    changed = []
    failed = []
    retry_queue = []

    def _try_folder_rename(src, dst, new_name, is_final=False):
        try:
            _rename_mod_with_retry(src, dst, retries=(6 if is_final else 3))
            old_p = rel_of(src)
            new_p = rel_of(dst)
            try:
                cache_db.sync_bb_file_renamed(old_p, new_p, dst)
            except Exception:
                pass
            changed.append({'old_path': old_p, 'new_path': new_p, 'name': new_name})
        except Exception as e:
            winerr = getattr(e, 'winerror', None)
            if not is_final and (isinstance(e, PermissionError) or winerr in (5, 32, 33)):
                retry_queue.append((src, dst, new_name))
            else:
                print(f"Error renaming {src}: {e}")
                failed.append(_file_op_error_payload(e, rel_of(src)))

    candidates = []
    for root, _dirs, files in os.walk(target):
        for f in files:
            low = f.lower()
            if enable and low.endswith(('.packageoff', '.ts4scriptoff')):
                src = os.path.join(root, f)
                new_name = re.sub(r'off$', '', f, flags=re.IGNORECASE)
                dst = os.path.join(root, new_name)
                if not os.path.exists(dst) or dst.lower() == src.lower():
                    candidates.append((src, dst, new_name, f))
            elif not enable and low.endswith(('.package', '.ts4script')):
                src = os.path.join(root, f)
                new_name = f + 'OFF'
                dst = os.path.join(root, new_name)
                if not os.path.exists(dst) or dst.lower() == src.lower():
                    candidates.append((src, dst, new_name, f))

    total_candidates = len(candidates)
    with _BATCH_TOGGLE_PROGRESS_LOCK:
        _BATCH_TOGGLE_PROGRESS['active'] = True
        _BATCH_TOGGLE_PROGRESS['done'] = 0
        _BATCH_TOGGLE_PROGRESS['total'] = total_candidates
        _BATCH_TOGGLE_PROGRESS['current_file'] = ''
        _BATCH_TOGGLE_PROGRESS['stage'] = 'processing'
        _BATCH_TOGGLE_PROGRESS['enable'] = enable

    try:
        for idx, (src, dst, new_name, orig_name) in enumerate(candidates):
            with _BATCH_TOGGLE_PROGRESS_LOCK:
                _BATCH_TOGGLE_PROGRESS['current_file'] = orig_name
            _try_folder_rename(src, dst, new_name, is_final=False)
            with _BATCH_TOGGLE_PROGRESS_LOCK:
                _BATCH_TOGGLE_PROGRESS['done'] = idx + 1

        if retry_queue:
            with _BATCH_TOGGLE_PROGRESS_LOCK:
                _BATCH_TOGGLE_PROGRESS['stage'] = 'retrying'
            time.sleep(0.25)
            for src, dst, new_name in retry_queue:
                with _BATCH_TOGGLE_PROGRESS_LOCK:
                    _BATCH_TOGGLE_PROGRESS['current_file'] = os.path.basename(src)
                _try_folder_rename(src, dst, new_name, is_final=True)

        with _BATCH_TOGGLE_PROGRESS_LOCK:
            _BATCH_TOGGLE_PROGRESS['stage'] = 'finalizing'
            _BATCH_TOGGLE_PROGRESS['done'] = total_candidates
            _BATCH_TOGGLE_PROGRESS['current_file'] = ''
        invalidate_tree_cache()
    finally:
        with _BATCH_TOGGLE_PROGRESS_LOCK:
            _BATCH_TOGGLE_PROGRESS['active'] = False
            _BATCH_TOGGLE_PROGRESS['stage'] = ''
            _BATCH_TOGGLE_PROGRESS['current_file'] = ''

    if changed:
        try:
            from ts4 import history
            history.log_action(
                action_type='folder_toggle',
                category='toggle',
                title='Включение модов в папке' if enable else 'Отключение модов в папке',
                target_path=rel_path,
                target_full_path=target,
                target_name=os.path.basename(target),
                details={
                    'enable': enable,
                    'count': len(changed)
                }
            )
        except Exception:
            pass
    return jsonify({'success': True, 'count': len(changed), 'changed': changed,
                    'failed': failed, 'failed_count': len(failed),
                    'game_running': any(f.get('game_running') for f in failed)})


@app.route('/api/folder/mods_in_folder', methods=['GET', 'POST'])
def api_folder_mods_in_folder():
    data = request.json if request.is_json else request.args
    rel_path = (data.get('path') or '').strip().replace('\\', '/')
    
    target = safe_join(rel_path)
    if not target or not os.path.isdir(target):
        return jsonify({'success': False, 'error': 'Папка не найдена'}), 404
        
    mods = []
    for root, _dirs, files in os.walk(target):
        for f in files:
            low = f.lower()
            if low.endswith(('.package', '.packageoff', '.ts4script', '.ts4scriptoff')):
                full_p = os.path.join(root, f)
                mods.append({
                    'name': f,
                    'relPath': rel_of(full_p),
                    'isDisabled': low.endswith(('.packageoff', '.ts4scriptoff')),
                    'isScript': low.endswith(('.ts4script', '.ts4scriptoff')),
                    'size': os.path.getsize(full_p) if os.path.isfile(full_p) else 0
                })
                
    mods.sort(key=lambda x: x['name'].lower())
    disabled_count = sum(1 for m in mods if m['isDisabled'])
    enabled_count = len(mods) - disabled_count
    
    return jsonify({
        'success': True,
        'relPath': rel_path,
        'mods': mods,
        'totalCount': len(mods),
        'disabledCount': disabled_count,
        'enabledCount': enabled_count
    })


@app.route('/api/search')
def api_search():
    query = (request.args.get('q') or request.args.get('query') or '').strip().lower()
    raw_path = (request.args.get('path') or '').strip().replace('\\', '/')
    clean_path = raw_path.rstrip('/')
    if not query:
        return jsonify([])

    tray_dir = current_tray_dir or load_tray_dir()

    # 1. Если поиск только внутри раздела Семьи (Tray)
    if clean_path in ('__tray__', '__tray_households__') or clean_path.startswith('__tray__/'):
        if not tray_dir or not os.path.isdir(tray_dir):
            return jsonify([])
        all_hh = tray.get_all_tray_households(tray_dir, current_mods_dir)
        matched = []
        for hh in all_hh:
            name = (hh.get('name') or '').lower()
            author = (hh.get('author') or hh.get('creator') or '').lower()
            desc = (hh.get('description') or '').lower()
            sim_names = ' '.join(s.lower() for s in hh.get('simNames', []))
            if query in name or query in author or query in desc or query in sim_names:
                matched.append(hh)
        matched.sort(key=lambda x: x.get('name', '').lower())
        return jsonify(matched)

    # 2. Если поиск только внутри раздела Дома (Tray)
    if clean_path == '__tray_lots__' or clean_path.startswith('__tray_lots__/'):
        if not tray_dir or not os.path.isdir(tray_dir):
            return jsonify([])
        all_lots = tray.get_all_tray_lots(tray_dir, current_mods_dir)
        matched = []
        for lot in all_lots:
            name = (lot.get('name') or '').lower()
            author = (lot.get('author') or lot.get('creator') or '').lower()
            desc = (lot.get('description') or '').lower()
            venue_ru = (lot.get('venueNameRu') or lot.get('venueType') or '').lower()
            venue_en = (lot.get('venueNameEn') or '').lower()
            if query in name or query in author or query in desc or query in venue_ru or query in venue_en:
                matched.append(lot)
        matched.sort(key=lambda x: x.get('name', '').lower())
        return jsonify(matched)

    # 3. Обычный поиск по папке модов или глобальный поиск ("везде")
    search_dir = current_mods_dir
    is_specific_mod_folder = False
    if clean_path:
        target_dir = os.path.normpath(os.path.join(current_mods_dir, clean_path))
        if target_dir.startswith(current_mods_dir) and os.path.isdir(target_dir):
            search_dir = target_dir
            is_specific_mod_folder = True

    matched_files = []
    for root, _dirs, files in os.walk(search_dir):
        for name in files:
            low_name = name.lower()
            if not low_name.endswith(('.package', '.packageoff', '.ts4script', '.ts4scriptoff')):
                continue
            full_path = os.path.join(root, name)
            rel = rel_of(full_path)
            author = modinfo.detect_author(rel, name)
            if (query in name.lower() or query in author.lower() or query in rel.lower()):
                try:
                    st = os.stat(full_path)
                    mtime = st.st_mtime
                    size = st.st_size
                except OSError:
                    mtime = 0
                    size = 0
                matched_files.append((rel, full_path, mtime, size, name))
                if len(matched_files) >= 500:
                    break
        if len(matched_files) >= 500:
            break

    results = []
    if matched_files:
        # Batch retrieve summaries from SQLite cache
        query_entries = [(item[0], item[2], item[3]) for item in matched_files]
        cached_map = cache_db.get_cached_summaries_batch(query_entries)

        to_parse = []
        for rel, full, mtime, size, fname in matched_files:
            if rel in cached_map:
                results.append(cached_map[rel])
            else:
                to_parse.append((rel, full, mtime, size, fname))

        if to_parse:
            new_batch = []
            for rel, full, mtime, size, fname in to_parse:
                try:
                    summary = modinfo.quick_summary(full, rel)
                    if summary:
                        results.append(summary)
                        author = summary.get('author', '')
                        new_batch.append((rel, full, mtime, size, author, summary))
                except Exception:
                    pass
            if new_batch:
                cache_db.set_cached_summaries_batch(new_batch)

    # 4. Если это глобальный поиск ("везде"), также добавляем совпадения из папки Tray (Семьи и Дома)
    if not is_specific_mod_folder and tray_dir and os.path.isdir(tray_dir):
        try:
            all_hh = tray.get_all_tray_households(tray_dir, current_mods_dir)
            for hh in all_hh:
                name = (hh.get('name') or '').lower()
                author = (hh.get('author') or hh.get('creator') or '').lower()
                desc = (hh.get('description') or '').lower()
                sim_names = ' '.join(s.lower() for s in hh.get('simNames', []))
                if query in name or query in author or query in desc or query in sim_names:
                    results.append(hh)
        except Exception:
            pass

        try:
            all_lots = tray.get_all_tray_lots(tray_dir, current_mods_dir)
            for lot in all_lots:
                name = (lot.get('name') or '').lower()
                author = (lot.get('author') or lot.get('creator') or '').lower()
                desc = (lot.get('description') or '').lower()
                venue_ru = (lot.get('venueNameRu') or lot.get('venueType') or '').lower()
                venue_en = (lot.get('venueNameEn') or '').lower()
                if query in name or query in author or query in desc or query in venue_ru or query in venue_en:
                    results.append(lot)
        except Exception:
            pass

    results.sort(key=lambda x: x.get('name', '').lower())
    return jsonify(results)

@app.route('/api/poses/list', methods=['GET'])
def get_poses_list():
    target = os.path.join(BASE_DIR, 'public', 'rig', 'poses')
    if not os.path.isdir(target):
        return jsonify([])
    
    poses = []
    for root, _, files in os.walk(target):
        for f in files:
            if f.lower().endswith(('.json', '.glb')):
                # Return the URL path for the frontend
                rel_path = os.path.relpath(os.path.join(root, f), os.path.join(BASE_DIR, 'public'))
                poses.append({
                    'name': f,
                    'url': '/' + rel_path.replace('\\', '/')
                })
    return jsonify(poses)

@app.route('/api/poses/get', methods=['GET'])
def get_pose_file():
    path = request.args.get('path', '')
    if not path or not os.path.isfile(path):
        return "File not found", 404
    return send_file(path)

@app.route('/api/poses/export_info', methods=['GET'])
def get_pose_export_info():
    poses_dir = os.path.join(BASE_DIR, 'public', 'rig', 'poses')
    os.makedirs(poses_dir, exist_ok=True)
    
    script_content = f'''import bpy
import os

# ==============================================================================
# ZS SIMS4 VIEWER - EXPORT POSE FROM BLENDER TO VIEWER
# ==============================================================================
# 1. Open your .blend file with the Sims 4 character pose (Rig/Armature).
# 2. Go to the 'Scripting' tab (or open 'Text Editor').
# 3. Click 'New', paste this script, and click 'Run Script' (▶).
# 4. The pose file (.glb) will be saved directly into ZS SIMS4 Viewer poses directory.
# 5. In ZS SIMS4 Viewer, open the Poses menu and select your new custom pose!
# ==============================================================================

# Destination folder in ZS SIMS4 Viewer:
OUTPUT_DIR = r"{poses_dir}"

def export_sims4_pose():
    if not os.path.exists(OUTPUT_DIR):
        try:
            os.makedirs(OUTPUT_DIR, exist_ok=True)
        except Exception as e:
            print(f"Error creating folder {{OUTPUT_DIR}}: {{e}}")
            return

    # Find the armature / rig in the scene
    rig = None
    if bpy.context.active_object and bpy.context.active_object.type == 'ARMATURE':
        rig = bpy.context.active_object
    else:
        for obj in bpy.data.objects:
            if obj.type == 'ARMATURE':
                rig = obj
                break

    if not rig:
        print("❌ Error: No armature (Rig) found in the scene.")
        return

    # Determine pose name from file or action
    pose_name = "My_Custom_Pose"
    if bpy.data.filepath:
        pose_name = os.path.splitext(os.path.basename(bpy.data.filepath))[0]
    elif rig.animation_data and rig.animation_data.action:
        pose_name = rig.animation_data.action.name

    clean_name = "".join(c for c in pose_name if c.isalnum() or c in (' ', '_', '-')).strip() or "Custom_Pose"
    out_glb_path = os.path.join(OUTPUT_DIR, f"{{clean_name}}.glb")

    # Select only the rig
    for obj in bpy.context.view_layer.objects:
        obj.select_set(False)

    rig.select_set(True)
    bpy.context.view_layer.objects.active = rig

    # Switch to Object mode for clean export
    if bpy.context.mode != 'OBJECT':
        try:
            bpy.ops.object.mode_set(mode='OBJECT')
        except:
            pass

    # Keyframe the pose on all bones
    try:
        bpy.ops.object.mode_set(mode='POSE')
        bpy.ops.pose.select_all(action='SELECT')
        bpy.ops.anim.keyframe_insert_menu(type='LocRotScale')
        bpy.ops.object.mode_set(mode='OBJECT')
    except Exception as e:
        print("Keyframe notice:", e)

    # Export to GLB (glTF 2.0 Binary)
    bpy.ops.export_scene.gltf(
        filepath=out_glb_path,
        export_format='GLB',
        use_selection=True,
        export_animations=True,
        export_current_frame=True,
        export_def_bones=False,
        export_cameras=False,
        export_lights=False
    )

    print(f"✅ Pose successfully exported: {{out_glb_path}}")

if __name__ == "__main__":
    export_sims4_pose()
'''
    return jsonify({
        'base_dir': BASE_DIR,
        'poses_dir': poses_dir,
        'script': script_content
    })


# ==============================================================================
# Saves Management API (The Sims 4 .save and .save.ver0 ... .save.ver4)
# ==============================================================================

@app.route('/api/saves')
def api_saves_list():
    saves_dir = current_saves_dir or load_saves_dir()
    if not saves_dir or not os.path.isdir(saves_dir):
        return jsonify({'error': 'Папка сохранений не найдена', 'saves': [], 'savesDir': saves_dir or ''}), 404
    data = saves.scan_saves(saves_dir)
    return jsonify({'saves': data, 'savesDir': saves_dir, 'count': len(data)})


@app.route('/api/saves/thumbnail')
def api_saves_thumbnail():
    slot = (request.args.get('slot_base') or request.args.get('slot') or '').strip()
    path = (request.args.get('path') or '').strip()
    saves_dir = current_saves_dir or load_saves_dir()

    # 1. Try cached thumbnail file (.png preferred)
    if slot:
        cache_png = os.path.join(saves.SAVES_CACHE_DIR, f"{slot}.png")
        if os.path.isfile(cache_png) and os.path.getsize(cache_png) > 0:
            resp = send_file(cache_png, mimetype='image/png')
            resp.headers['Cache-Control'] = 'public, max-age=86400'
            return resp
        # Clean up legacy .jpg so it is never served with fuzzy silhouette or solid background
        cache_jpg = os.path.join(saves.SAVES_CACHE_DIR, f"{slot}.jpg")
        if os.path.isfile(cache_jpg):
            try:
                os.remove(cache_jpg)
            except OSError:
                pass

    # 2. Extract on demand from save file
    target_file = None
    if path:
        cand = safe_join(path)
        if cand and os.path.isfile(cand):
            target_file = cand
        elif os.path.isabs(path) and os.path.isfile(path):
            target_file = path
    if not target_file and slot and saves_dir:
        cand = os.path.join(saves_dir, slot if slot.lower().endswith('.save') else f"{slot}.save")
        if os.path.isfile(cand):
            target_file = cand
        elif os.path.isfile(os.path.join(saves_dir, slot)):
            target_file = os.path.join(saves_dir, slot)

    if target_file and os.path.isfile(target_file):
        thumb_data = saves.get_save_thumbnail_data(target_file)
        if thumb_data:
            is_png = thumb_data.startswith(b'\x89PNG')
            ext = 'png' if is_png else 'jpg'
            mime = 'image/png' if is_png else 'image/jpeg'
            if slot:
                try:
                    cache_file = os.path.join(saves.SAVES_CACHE_DIR, f"{slot}.{ext}")
                    with open(cache_file, 'wb') as f:
                        f.write(thumb_data)
                except Exception:
                    pass
            resp = Response(thumb_data, mimetype=mime)
            resp.headers['Cache-Control'] = 'public, max-age=86400'
            return resp

    def_thumb = os.path.join(BASE_DIR, 'public', 'default_thumb.png')
    if os.path.isfile(def_thumb):
        return send_file(def_thumb, mimetype='image/png')
    return ('', 404)


@app.route('/api/saves/lot_image')
def api_saves_lot_image():
    slot = (request.args.get('slot_base') or request.args.get('slot') or '').strip()
    path = (request.args.get('path') or '').strip()
    zone_id = (request.args.get('zone_id') or request.args.get('zoneId') or '').strip()
    size = (request.args.get('size') or 'thumb').strip().lower()
    saves_dir = current_saves_dir or load_saves_dir()

    if not zone_id:
        return ('Missing zone_id', 400)

    # 1. Try disk cache if slot is known
    if slot:
        cache_jpg = os.path.join(saves.LOTS_CACHE_DIR, f"{slot}_{zone_id}_{size}.jpg")
        if os.path.isfile(cache_jpg) and os.path.getsize(cache_jpg) > 0:
            resp = send_file(cache_jpg, mimetype='image/jpeg')
            resp.headers['Cache-Control'] = 'public, max-age=86400'
            return resp

    # 2. Extract on demand from save file
    target_file = None
    if path:
        cand = safe_join(path)
        if cand and os.path.isfile(cand):
            target_file = cand
        elif os.path.isabs(path) and os.path.isfile(path):
            target_file = path
    if not target_file and slot and saves_dir:
        cand = os.path.join(saves_dir, slot if slot.lower().endswith('.save') else f"{slot}.save")
        if os.path.isfile(cand):
            target_file = cand
        elif os.path.isfile(os.path.join(saves_dir, slot)):
            target_file = os.path.join(saves_dir, slot)

    if target_file and os.path.isfile(target_file):
        img_data = saves.get_save_lot_image_data(target_file, zone_id, size=size)
        if img_data:
            if slot:
                try:
                    cache_file = os.path.join(saves.LOTS_CACHE_DIR, f"{slot}_{zone_id}_{size}.jpg")
                    with open(cache_file, 'wb') as f:
                        f.write(img_data)
                except Exception:
                    pass
            resp = Response(img_data, mimetype='image/jpeg')
            resp.headers['Cache-Control'] = 'public, max-age=86400'
            return resp

    def_thumb = os.path.join(BASE_DIR, 'public', 'default_thumb.png')
    if os.path.isfile(def_thumb):
        return send_file(def_thumb, mimetype='image/png')
    return ('', 404)


@app.route('/api/saves/details')
def api_saves_details():
    slot = (request.args.get('slot_base') or request.args.get('slot') or '').strip()
    path = (request.args.get('path') or '').strip()
    force = request.args.get('force') in ('1', 'true', 'yes')
    saves_dir = current_saves_dir or load_saves_dir()

    target_file = None
    if path:
        cand = safe_join(path)
        if cand and os.path.isfile(cand):
            target_file = cand
        elif os.path.isabs(path) and os.path.isfile(path):
            target_file = path
    if not target_file and slot and saves_dir:
        cand = os.path.join(saves_dir, slot if slot.lower().endswith('.save') else f"{slot}.save")
        if os.path.isfile(cand):
            target_file = cand
        elif os.path.isfile(os.path.join(saves_dir, slot)):
            target_file = os.path.join(saves_dir, slot)

    if not target_file or not os.path.isfile(target_file):
        return jsonify({'error': 'Файл сохранения не найден'}), 404

    mods_dir = current_mods_dir or load_mods_dir()
    details = saves.get_save_full_details(target_file, mods_dir, force=force)
    if not details:
        return jsonify({'error': 'Не удалось прочитать детали сохранения'}), 500
    return jsonify(details)


@app.route('/api/saves/genealogy')
def api_saves_genealogy():
    slot = (request.args.get('slot_base') or request.args.get('slot') or '').strip()
    path = (request.args.get('path') or '').strip()
    saves_dir = current_saves_dir or load_saves_dir()

    target_file = None
    if path:
        cand = safe_join(path)
        if cand and os.path.isfile(cand):
            target_file = cand
        elif os.path.isabs(path) and os.path.isfile(path):
            target_file = path
    if not target_file and slot and saves_dir:
        cand = os.path.join(saves_dir, slot if slot.lower().endswith('.save') else f"{slot}.save")
        if os.path.isfile(cand):
            target_file = cand
        elif os.path.isfile(os.path.join(saves_dir, slot)):
            target_file = os.path.join(saves_dir, slot)

    if not target_file or not os.path.isfile(target_file):
        return jsonify({'error': 'Файл сохранения не найден'}), 404

    payload = saves.get_save_genealogy_fast(target_file)
    if payload is None:
        return jsonify({'error': 'Не удалось прочитать генеалогию сохранения'}), 500
    return jsonify(payload)


@app.route('/api/saves/sim_portrait')
def api_saves_sim_portrait():
    sim_id = (request.args.get('sim_id') or '').strip()
    full_name = (request.args.get('name') or '').strip()
    hh_name = (request.args.get('hh') or '').strip()
    saves_dir = current_saves_dir or load_saves_dir()
    tray_dir = current_tray_dir or load_tray_dir()

    res = sim_portraits.resolve_sim_portrait(
        sim_id,
        full_name=full_name,
        household_name=hh_name,
        saves_dir=saves_dir,
        tray_dir=tray_dir,
    )
    if not res or not os.path.isfile(res['path']):
        return ('', 404)
    return send_file(res['path'], mimetype='image/webp', max_age=3600)


@app.route('/api/saves/sim_portraits_status', methods=['POST'])
def api_saves_sim_portraits_status():
    body = request.get_json(silent=True) or {}
    sims_list = body.get('sims') or []
    saves_dir = current_saves_dir or load_saves_dir()
    tray_dir = current_tray_dir or load_tray_dir()

    portraits = sim_portraits.resolve_batch_portraits(
        sims_list,
        saves_dir=saves_dir,
        tray_dir=tray_dir,
    )
    return jsonify({'portraits': portraits})


@app.route('/api/saves/sim_portrait/upload', methods=['POST'])
def api_saves_sim_portrait_upload():
    sim_id = (request.form.get('sim_id') or '').strip()
    file = request.files.get('file')
    if not sim_id or not file:
        return jsonify({'success': False, 'error': 'Missing sim_id or file'}), 400

    raw = file.read(15 * 1024 * 1024 + 1)
    if len(raw) > 15 * 1024 * 1024:
        return jsonify({'success': False, 'error': 'File too large (max 15 MB)'}), 413

    try:
        info = sim_portraits.save_custom_portrait(sim_id, raw)
        return jsonify({'success': True, 'portrait': info})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 400


@app.route('/api/saves/sim_portrait/reset', methods=['POST'])
def api_saves_sim_portrait_reset():
    body = request.get_json(silent=True) or {}
    sim_id = str(body.get('sim_id') or '').strip()
    full_name = str(body.get('fullName') or '').strip()
    hh_name = str(body.get('householdName') or '').strip()
    if not sim_id:
        return jsonify({'success': False, 'error': 'Missing sim_id'}), 400

    sim_portraits.delete_custom_portrait(sim_id)
    saves_dir = current_saves_dir or load_saves_dir()
    tray_dir = current_tray_dir or load_tray_dir()
    fallback = sim_portraits.resolve_sim_portrait(
        sim_id,
        full_name=full_name,
        household_name=hh_name,
        saves_dir=saves_dir,
        tray_dir=tray_dir,
    )
    portrait_info = None
    if fallback:
        portrait_info = {
            'url': f"/api/saves/sim_portrait?sim_id={sim_id}&v={fallback['mtime']}",
            'source': fallback['source'],
            'isCustom': fallback['isCustom'],
        }
    return jsonify({'success': True, 'portrait': portrait_info})


@app.route('/api/saves/progress')
def api_saves_progress():
    slot = (request.args.get('slot_base') or request.args.get('slot') or '').strip()
    path = (request.args.get('path') or '').strip()
    progress = saves.get_save_load_progress(path or slot)
    return jsonify(progress)


def _log_save_action(action_type, category, title, target_path='', target_full_path='', target_name='', details=None):
    """Записывает действие над сохранением в журнал истории действий."""
    try:
        from ts4 import history
        history.log_action(
            action_type=action_type,
            category=category,
            title=title,
            target_path=target_path or '',
            target_full_path=target_full_path or '',
            target_name=target_name or '',
            details=details or {},
            status='success'
        )
    except Exception as e:
        print(f"[Saves] Warning: Failed to log history ({action_type}): {e}")


@app.route('/api/saves/backup', methods=['POST'])
def api_saves_backup():
    data = request.json or {}
    slot_paths = data.get('slotPaths') or data.get('slot_paths') or []
    slot_bases = data.get('slotBases') or data.get('slot_bases') or []
    single_slot = data.get('slot_base') or data.get('slotBase') or data.get('slot')
    if single_slot and not slot_bases:
        slot_bases = [single_slot]
    dest_path = (data.get('backup_path') or data.get('destPath') or data.get('dest_path') or '').strip()

    saves_dir = current_saves_dir or load_saves_dir()
    if not saves_dir or not os.path.isdir(saves_dir):
        return jsonify({'success': False, 'error': 'Папка сохранений не найдена'}), 404

    resolved_paths = []
    if slot_paths:
        for p in slot_paths:
            cand = safe_join(p) if not os.path.isabs(p) else p
            if cand and os.path.isfile(cand):
                resolved_paths.append(cand)
    elif slot_bases:
        for sb in slot_bases:
            cand = os.path.join(saves_dir, sb if sb.lower().endswith('.save') else f"{sb}.save")
            if os.path.isfile(cand):
                resolved_paths.append(cand)

    if not resolved_paths:
        return jsonify({'success': False, 'error': 'Не выбраны файлы для резервного копирования'}), 400

    if not dest_path:
        from datetime import datetime
        dt_str = datetime.now().strftime('%Y%m%d_%H%M%S')
        def_name = f"Sims4_Saves_Backup_{dt_str}.zip"
        dest_path = ask_save_filename_dialog(
            title="Сохранить резервную копию сохранений",
            initialfile=def_name,
            defaultextension=".zip"
        )
        if not dest_path:
            return jsonify({'success': False, 'canceled': True})

    res = saves.create_save_backup(resolved_paths, dest_path)
    if isinstance(res, dict) and res.get('success'):
        final_backup_path = res.get('destPath') or dest_path
        if 'backup_path' not in res:
            res['backup_path'] = final_backup_path
        if 'path' not in res:
            res['path'] = final_backup_path
        _log_save_action(
            action_type='save_backup',
            category='merge',
            title='Резервное копирование сохранения',
            target_path=os.path.basename(resolved_paths[0]) if resolved_paths else '',
            target_full_path=final_backup_path,
            target_name=os.path.basename(final_backup_path) if final_backup_path else '',
            details={
                'files_count': len(resolved_paths),
                'sources': [os.path.basename(p) for p in resolved_paths],
                'backup_path': final_backup_path,
                'backup_size': os.path.getsize(final_backup_path) if final_backup_path and os.path.isfile(final_backup_path) else 0
            }
        )
    return jsonify(res)


@app.route('/api/saves/restore_version', methods=['POST'])
def api_saves_restore_version():
    data = request.json or {}
    slot_base = (data.get('slot_base') or data.get('slotBase') or '').strip()
    version_filename = (data.get('version_file') or data.get('versionFileName') or data.get('version_filename') or '').strip()

    saves_dir = current_saves_dir or load_saves_dir()
    if not saves_dir or not os.path.isdir(saves_dir):
        return jsonify({'success': False, 'error': 'Папка сохранений не найдена'}), 404

    res = saves.restore_save_version(slot_base, version_filename, saves_dir)
    if isinstance(res, dict) and res.get('success'):
        main_save_name = slot_base if slot_base.lower().endswith('.save') else f"{slot_base}.save"
        _log_save_action(
            action_type='save_restore',
            category='rename',
            title='Восстановление версии сохранения',
            target_path=version_filename or main_save_name,
            target_full_path=os.path.join(saves_dir, main_save_name),
            target_name=main_save_name,
            details={
                'slot_base': slot_base,
                'version_file': version_filename
            }
        )
    return jsonify(res)


@app.route('/api/saves/delete', methods=['POST'])
def api_saves_delete():
    data = request.json or {}
    slot_base = (data.get('slot_base') or data.get('slotBase') or '').strip()
    version_filename = data.get('target_file') or data.get('versionFileName') or data.get('version_filename')

    saves_dir = current_saves_dir or load_saves_dir()
    if not saves_dir or not os.path.isdir(saves_dir):
        return jsonify({'success': False, 'error': 'Папка сохранений не найдена'}), 404

    res = saves.delete_save_slot(slot_base, saves_dir, version_filename)
    if isinstance(res, dict) and res.get('success'):
        del_target = version_filename or (slot_base if slot_base.lower().endswith('.save') else f"{slot_base}.save")
        deleted_files = res.get('deletedFiles') or res.get('deleted_files') or []
        _log_save_action(
            action_type='save_delete',
            category='delete',
            title='Удаление сохранения',
            target_path=del_target,
            target_full_path=os.path.join(saves_dir, del_target),
            target_name=del_target,
            details={
                'slot_base': slot_base,
                'version_file': version_filename or '',
                'deleted_count': res.get('deletedCount') or len(deleted_files) or 1,
                'deleted_files': [os.path.basename(f) for f in deleted_files] if deleted_files else []
            }
        )
    return jsonify(res)


@app.route('/api/saves/open_folder', methods=['GET', 'POST'])
def api_saves_open_folder():
    saves_dir = current_saves_dir or load_saves_dir()
    if not saves_dir or not os.path.isdir(saves_dir):
        return jsonify({'success': False, 'error': 'Папка сохранений не найдена'}), 404

    import subprocess
    slot = request.args.get('slot') or (request.json.get('slot') if request.is_json and request.json else None)
    if slot:
        cand1 = os.path.join(saves_dir, slot)
        cand2 = os.path.join(saves_dir, f"{slot}.save")
        target = cand1 if os.path.isfile(cand1) else (cand2 if os.path.isfile(cand2) else None)
        if target:
            subprocess.Popen(f'explorer /select,"{target}"')
            return jsonify({'success': True})
    subprocess.Popen(f'explorer "{saves_dir}"')
    return jsonify({'success': True})

    try:
        if sys.platform == 'win32':
            os.startfile(saves_dir)
        elif sys.platform == 'darwin':
            subprocess.Popen(['open', saves_dir])
        else:
            subprocess.Popen(['xdg-open', saves_dir])
        return jsonify({'success': True, 'path': saves_dir})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})


@app.route('/api/saves/export_file', methods=['POST'])
def api_saves_export_file():
    data = request.json or {}
    slot_base = (data.get('slot_base') or data.get('slotBase') or data.get('slot') or '').strip()
    dest_path = (data.get('dest_path') or data.get('destPath') or '').strip()

    saves_dir = current_saves_dir or load_saves_dir()
    if not saves_dir or not os.path.isdir(saves_dir):
        return jsonify({'success': False, 'error': 'Папка сохранений не найдена'}), 404

    target_name = slot_base if os.path.isfile(os.path.join(saves_dir, slot_base)) else (f"{slot_base}.save" if not slot_base.lower().endswith('.save') else slot_base)
    src_file = os.path.join(saves_dir, target_name)
    if not os.path.isfile(src_file):
        return jsonify({'success': False, 'error': f'Файл сохранения не найден: {target_name}'}), 404

    if not dest_path:
        dest_path = ask_save_filename_dialog(
            title="Сохранить файл сохранения",
            initialfile=target_name,
            defaultextension=".save",
            filetypes=[("The Sims 4 Save (*.save)", "*.save"), ("All Files (*.*)", "*.*")]
        )
        if not dest_path:
            return jsonify({'success': False, 'canceled': True})

    try:
        os.makedirs(os.path.dirname(os.path.abspath(dest_path)), exist_ok=True)
        import shutil
        shutil.copy2(src_file, dest_path)
        _log_save_action(
            action_type='save_export',
            category='merge',
            title='Экспорт сохранения',
            target_path=target_name,
            target_full_path=dest_path,
            target_name=os.path.basename(dest_path),
            details={
                'source_file': target_name,
                'dest_path': dest_path,
                'file_size': os.path.getsize(dest_path) if os.path.isfile(dest_path) else 0
            }
        )
        return jsonify({'success': True, 'destPath': dest_path, 'fileName': os.path.basename(dest_path)})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/saves/download')
def api_saves_download():
    slot_base = (request.args.get('slot_base') or request.args.get('slot') or '').strip()
    saves_dir = current_saves_dir or load_saves_dir()
    if not saves_dir or not os.path.isdir(saves_dir):
        return jsonify({'error': 'Папка сохранений не найдена'}), 404
    target_name = slot_base if os.path.isfile(os.path.join(saves_dir, slot_base)) else (f"{slot_base}.save" if not slot_base.lower().endswith('.save') else slot_base)
    src_file = os.path.join(saves_dir, target_name)
    if not os.path.isfile(src_file):
        return jsonify({'error': 'Файл сохранения не найден'}), 404
    _log_save_action(
        action_type='save_download',
        category='merge',
        title='Скачивание сохранения',
        target_path=target_name,
        target_full_path=src_file,
        target_name=target_name,
        details={
            'source_file': target_name,
            'file_size': os.path.getsize(src_file) if os.path.isfile(src_file) else 0
        }
    )
    return send_file(src_file, as_attachment=True, download_name=target_name)


@app.route('/api/saves/custom_textures')
def api_saves_custom_textures():
    slot_base = (request.args.get('slot_base') or request.args.get('slot') or '').strip()
    save_path = (request.args.get('path') or '').strip()
    force = request.args.get('force') in ('1', 'true', 'yes')

    if not save_path or not os.path.isfile(save_path):
        saves_dir = current_saves_dir or load_saves_dir()
        if saves_dir and slot_base:
            cand = os.path.join(saves_dir, slot_base)
            if os.path.isfile(cand):
                save_path = cand
            else:
                target_name = f"{slot_base}.save" if not slot_base.lower().endswith('.save') else slot_base
                cand = os.path.join(saves_dir, target_name)
                if os.path.isfile(cand):
                    save_path = cand

    if not save_path or not os.path.isfile(save_path):
        return jsonify({'success': False, 'error': 'Файл сохранения не найден', 'textures': [], 'count': 0}), 404

    try:
        textures = saves.get_save_custom_textures(save_path, force=force)
        return jsonify({'success': True, 'textures': textures, 'count': len(textures), 'slotBase': slot_base})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e), 'textures': [], 'count': 0}), 500


@app.route('/api/saves/custom_texture_image')
def api_saves_custom_texture_image():
    slot_base = (request.args.get('slot_base') or request.args.get('slot') or '').strip()
    save_path = (request.args.get('path') or '').strip()
    instance = request.args.get('instance')
    type_id = request.args.get('type')

    if not instance:
        return 'Missing instance parameter', 400

    if not save_path or not os.path.isfile(save_path):
        saves_dir = current_saves_dir or load_saves_dir()
        if saves_dir and slot_base:
            cand = os.path.join(saves_dir, slot_base)
            if os.path.isfile(cand):
                save_path = cand
            else:
                target_name = f"{slot_base}.save" if not slot_base.lower().endswith('.save') else slot_base
                cand = os.path.join(saves_dir, target_name)
                if os.path.isfile(cand):
                    save_path = cand

    if not save_path or not os.path.isfile(save_path):
        return 'Save file not found', 404

    try:
        raw, mime = saves.read_save_custom_texture(save_path, instance, type_id)
        if not raw:
            return 'Texture not found', 404
        import io
        resp = send_file(io.BytesIO(raw), mimetype=mime or 'image/jpeg')
        resp.headers['Cache-Control'] = 'public, max-age=86400'
        return resp
    except Exception as e:
        return f'Error: {e}', 500


@app.route('/api/saves/delete_custom_textures', methods=['POST'])
def api_saves_delete_custom_textures():
    data = request.json or {}
    slot_base = (data.get('slot_base') or data.get('slot') or '').strip()
    save_path = (data.get('path') or '').strip()
    items = data.get('items') or []
    if not items and data.get('instance'):
        items = [{'instance': data.get('instance'), 'type': data.get('type')}]

    if not items:
        return jsonify({'success': False, 'error': 'No items specified for deletion'}), 400

    create_backup = data.get('create_backup')
    if create_backup is None:
        create_backup = True
    else:
        create_backup = bool(create_backup)

    if not save_path or not os.path.isfile(save_path):
        saves_dir = current_saves_dir or load_saves_dir()
        if saves_dir and slot_base:
            cand = os.path.join(saves_dir, slot_base)
            if os.path.isfile(cand):
                save_path = cand
            else:
                target_name = f"{slot_base}.save" if not slot_base.lower().endswith('.save') else slot_base
                cand = os.path.join(saves_dir, target_name)
                if os.path.isfile(cand):
                    save_path = cand

    if not save_path or not os.path.isfile(save_path):
        return jsonify({'success': False, 'error': 'Файл сохранения не найден'}), 404

    try:
        res = saves.delete_save_custom_textures(save_path, items, create_backup=create_backup)
        if isinstance(res, dict) and res.get('success'):
            _log_save_action(
                action_type='save_delete_textures',
                category='delete',
                title='Удаление текстур из сохранения',
                target_path=os.path.basename(save_path),
                target_full_path=save_path,
                target_name=os.path.basename(save_path),
                details={
                    'deleted_count': res.get('deletedCount') or len(items),
                    'create_backup': create_backup,
                    'backup_path': res.get('backupPath') or ''
                }
            )
        return jsonify(res)
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500




@app.route('/api/select_save_file', methods=['GET', 'POST'])
def api_select_save_file():
    title = request.args.get('title') or (request.json or {}).get('title') or 'Сохранить файл'
    default_name = request.args.get('defaultName') or (request.json or {}).get('defaultName') or 'Sims4_Backup.zip'
    ext = request.args.get('ext') or (request.json or {}).get('ext') or 'zip'
    path = ask_save_filename_dialog(title=title, initialfile=default_name, defaultextension=f".{ext}")
    if path:
        return jsonify({'success': True, 'path': os.path.normpath(path), 'canceled': False})
    return jsonify({'success': False, 'canceled': True})


# ============================================================================
# Media (Screenshots & Recorded Videos) API Routes
# ============================================================================

@app.route('/api/media/thumb')
def api_media_thumb():
    """Возвращает миниатюру (JPEG) для фото или первого кадра видео."""
    rel_path = (request.args.get('path') or '').strip()
    try:
        max_size = int(request.args.get('size', 420))
    except Exception:
        max_size = 420
    full_path, _, _ = media.resolve_media_relpath(_get_media_dirs(), rel_path)
    if not full_path or not os.path.isfile(full_path):
        return '', 404
    thumb_path = media.get_media_thumbnail(full_path, max_size=max_size)
    if not thumb_path or not os.path.isfile(thumb_path):
        return '', 404
    return send_file(thumb_path, mimetype='image/jpeg', max_age=86400)


@app.route('/api/media/file')
def api_media_file():
    """Отдаёт исходный медиафайл (с поддержкой Range для видео)."""
    rel_path = (request.args.get('path') or '').strip()
    as_download = request.args.get('download') == '1'
    full_path, _, _ = media.resolve_media_relpath(_get_media_dirs(), rel_path)
    if not full_path or not os.path.isfile(full_path):
        return jsonify({'error': 'Файл не найден'}), 404
    return send_file(
        full_path,
        as_attachment=as_download,
        download_name=os.path.basename(full_path) if as_download else None,
        conditional=True,
    )


@app.route('/api/media/video_stream')
def api_media_video_stream():
    """Отдаёт нативное видео напрямую или транскодирует .avi/.mkv/.mov на лету через ffmpeg в fMP4."""
    rel_path = (request.args.get('path') or '').strip()
    full_path, _, _ = media.resolve_media_relpath(_get_media_dirs(), rel_path)
    if not full_path or not os.path.isfile(full_path):
        return jsonify({'error': 'Файл не найден'}), 404

    ext_low = os.path.splitext(full_path)[1].lower()
    if ext_low in media.BROWSER_NATIVE_VIDEO_EXTS:
        return send_file(full_path, conditional=True)

    ff = media.find_ffmpeg()
    if not ff:
        return jsonify({'error': 'ffmpeg_missing'}), 501

    cmd = [
        ff, '-hide_banner', '-loglevel', 'error',
        '-i', full_path,
        '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '23',
        '-pix_fmt', 'yuv420p',
        '-c:a', 'aac', '-b:a', '128k',
        '-movflags', 'frag_keyframe+empty_moov+default_base_moof',
        '-f', 'mp4', 'pipe:1',
    ]
    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' and hasattr(subprocess, 'CREATE_NO_WINDOW') else 0
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=creationflags,
    )

    def generate():
        try:
            while True:
                chunk = proc.stdout.read(65536)
                if not chunk:
                    break
                yield chunk
        finally:
            try:
                if proc.stdout:
                    proc.stdout.close()
            except Exception:
                pass
            if proc.poll() is None:
                try:
                    proc.terminate()
                except Exception:
                    pass
                try:
                    proc.wait(timeout=2)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass

    return Response(
        stream_with_context(generate()),
        mimetype='video/mp4',
        headers={'Cache-Control': 'no-store'},
    )


@app.route('/api/media/meta', methods=['POST'])
def api_media_meta():
    """Обновляет EXIF/PNG описание и теги (одиночное или пакетное)."""
    from ts4 import history
    data = request.get_json(silent=True) or {}
    paths = data.get('paths')
    if not paths:
        single = (data.get('path') or '').strip()
        paths = [single] if single else []
    description = data.get('description')
    tags = data.get('tags')
    merge_tags = bool(data.get('mergeTags'))

    media_dirs = _get_media_dirs()
    is_batch_req = len(paths) > 1
    updated = []
    errors = []
    for rp in paths:
        full_path, _, _ = media.resolve_media_relpath(media_dirs, rp)
        ext_low = os.path.splitext(full_path)[1].lower() if full_path else ''
        if not full_path or not os.path.isfile(full_path) or ext_low not in media.IMAGE_EXTS:
            errors.append({'path': rp, 'error': 'Не найдено изображение'})
            continue
        cur_meta = media.read_media_meta(full_path)
        new_desc = cur_meta['description'] if (is_batch_req or description is None) else str(description)
        if tags is None:
            new_tags = cur_meta['tags']
        elif merge_tags:
            existing = list(cur_meta['tags'])
            seen = {t.lower() for t in existing}
            for t in (tags if isinstance(tags, list) else str(tags).replace(';', ',').split(',')):
                t_clean = str(t).strip()
                if t_clean and t_clean.lower() not in seen:
                    seen.add(t_clean.lower())
                    existing.append(t_clean)
            new_tags = existing
        else:
            new_tags = tags

        ok, err = media.write_media_meta(full_path, new_desc, new_tags)
        if ok:
            after_meta = media.read_media_meta(full_path)
            updated.append({
                'relPath': rp,
                'name': os.path.basename(full_path),
                'fullPath': full_path,
                'description': after_meta['description'],
                'tags': after_meta['tags'],
            })
        else:
            errors.append({'path': rp, 'error': err or 'Write failed'})

    if updated:
        is_batch = len(updated) > 1
        first = updated[0]
        history.log_action(
            action_type='media_exif_edit',
            category='media',
            title='Редактирование EXIF медиа' if not is_batch else f'Пакетное редактирование EXIF ({len(updated)})',
            target_path=first['relPath'],
            target_full_path=first['fullPath'],
            target_name=first['name'] if not is_batch else f'{len(updated)} файлов',
            details={
                'count': len(updated),
                'description': (description or '') if description is not None else '',
                'tags': first.get('tags', []),
                'items': [{'name': u['name'], 'path': u['fullPath']} for u in updated],
            },
            status='success',
        )

    return jsonify({'success': len(updated) > 0, 'updated': updated, 'errors': errors})


@app.route('/api/media/rename', methods=['POST'])
def api_media_rename():
    """Переименовывает медиафайл."""
    from ts4 import history
    data = request.get_json(silent=True) or {}
    rel_path = (data.get('path') or '').strip()
    new_name = (data.get('newName') or '').strip()
    if not rel_path or not new_name:
        return jsonify({'success': False, 'error': 'Не указан файл или новое имя'}), 400

    res = media.rename_media_file(_get_media_dirs(), rel_path, new_name)
    if res.get('success'):
        new_rel = res.get('newRelPath') or rel_path
        new_path = res.get('newPath') or res.get('fullPath') or ''
        old_name = res.get('oldName') or os.path.basename(rel_path)
        new_name_res = res.get('newName') or new_name
        if new_rel != rel_path:
            try:
                cur_favs = cache_db.get_tray_favorites() or {}
                if rel_path in cur_favs:
                    mtype = 'video' if os.path.splitext(new_path or new_name_res)[1].lower() in media.VIDEO_EXTS else 'image'
                    cache_db.toggle_tray_favorite(rel_path, mtype)
                    if new_rel not in cur_favs:
                        cache_db.toggle_tray_favorite(new_rel, mtype)
            except Exception:
                pass
        history.log_action(
            action_type='media_rename',
            category='media',
            title='Переименование медиафайла',
            target_path=new_rel,
            target_full_path=new_path,
            target_name=new_name_res,
            details={
                'old_name': old_name,
                'new_name': new_name_res,
                'path': new_path,
            },
            status='success',
        )
        return jsonify(res)
    return jsonify(res), 400


@app.route('/api/media/delete', methods=['POST'])
def api_media_delete():
    """Удаляет один или несколько медиафайлов."""
    from ts4 import history
    data = request.get_json(silent=True) or {}
    paths = data.get('paths')
    if not paths:
        single = (data.get('path') or '').strip()
        paths = [single] if single else []
    if not paths:
        return jsonify({'success': False, 'error': 'Не выбраны файлы'}), 400

    res = media.delete_media_files(_get_media_dirs(), paths)
    deleted = res.get('deleted') or []
    if deleted:
        first = deleted[0]
        history.log_action(
            action_type='media_delete',
            category='media',
            title='Удаление медиафайла' if len(deleted) == 1 else f'Удаление медиафайлов ({len(deleted)})',
            target_path=first['relPath'],
            target_full_path=first['fullPath'],
            target_name=first['name'] if len(deleted) == 1 else f'{len(deleted)} файлов',
            details={
                'count': len(deleted),
                'deleted_items': [{'name': d['name'], 'path': d['fullPath'], 'mediaType': d['mediaType']} for d in deleted],
            },
            status='success',
        )
    return jsonify(res)


@app.route('/api/media/save_as', methods=['POST'])
def api_media_save_as():
    """Сохраняет копию медиафайла в выбранное пользователем место."""
    from ts4 import history
    data = request.get_json(silent=True) or {}
    rel_path = (data.get('path') or '').strip()
    full_path, _, _ = media.resolve_media_relpath(_get_media_dirs(), rel_path)
    if not full_path or not os.path.isfile(full_path):
        return jsonify({'success': False, 'error': 'Файл не найден'}), 404

    dest_path = (data.get('destPath') or '').strip()
    if not dest_path:
        ext = os.path.splitext(full_path)[1].lstrip('.') or 'png'
        dest_path = ask_save_filename_dialog(
            title='Сохранить как',
            initialfile=os.path.basename(full_path),
            defaultextension=f'.{ext}',
        )
    if not dest_path:
        return jsonify({'success': False, 'canceled': True})

    try:
        shutil.copy2(full_path, dest_path)
        history.log_action(
            action_type='media_save_as',
            category='media',
            title='Сохранение медиафайла как',
            target_path=rel_path,
            target_full_path=dest_path,
            target_name=os.path.basename(dest_path),
            details={
                'source_name': os.path.basename(full_path),
                'source_path': full_path,
                'dest_path': dest_path,
            },
            status='success',
        )
        return jsonify({'success': True, 'destPath': os.path.normpath(dest_path)})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/media/export_zip', methods=['POST'])
def api_media_export_zip():
    """Упаковывает выбранные медиафайлы в .zip архив."""
    from ts4 import history
    data = request.get_json(silent=True) or {}
    paths = data.get('paths') or []
    if not paths:
        return jsonify({'success': False, 'error': 'Не выбраны файлы'}), 400

    dest_path = (data.get('destPath') or '').strip()
    if not dest_path:
        dest_path = ask_save_filename_dialog(
            title='Экспорт медиа в ZIP',
            initialfile='Sims4_Media.zip',
            defaultextension='.zip',
        )
    if not dest_path:
        return jsonify({'success': False, 'canceled': True})

    res = media.export_media_zip(_get_media_dirs(), paths, dest_path)
    if res.get('success'):
        added = res.get('added') or []
        history.log_action(
            action_type='media_export_zip',
            category='media',
            title=f'Экспорт медиа в ZIP ({len(added)})',
            target_path=os.path.basename(dest_path),
            target_full_path=res['zipPath'],
            target_name=os.path.basename(dest_path),
            details={
                'count': len(added),
                'zip_path': res['zipPath'],
                'items': added,
            },
            status='success',
        )
        return jsonify(res)
    return jsonify(res), 400


@app.route('/api/media/convert', methods=['POST'])
def api_media_convert():
    """Конвертирует одно или несколько изображений (PNG/WebP/JPEG -> JPEG/WebP) с сохранением EXIF."""
    from ts4 import history
    data = request.get_json(silent=True) or {}
    raw_paths = data.get('paths')
    rel_path = (data.get('path') or '').strip()
    target_format = (data.get('format') or 'jpeg').strip()
    quality = int(data.get('quality', 90))
    delete_original = bool(data.get('deleteOriginal', False))

    if isinstance(raw_paths, list) and len(raw_paths) > 0:
        media_dirs = _get_media_dirs()
        seen_paths = set()
        paths = []
        for p in raw_paths:
            sp = str(p or '').strip()
            if sp and sp not in seen_paths:
                seen_paths.add(sp)
                paths.append(sp)
        if not paths:
            return jsonify({'success': False, 'error': 'Не указаны файлы'}), 400

        try:
            cur_favs = cache_db.get_tray_favorites() or {}
        except Exception:
            cur_favs = {}

        converted = []
        errors = []
        total_old_size = 0
        total_new_size = 0

        for rp in paths:
            full_path, _, _ = media.resolve_media_relpath(media_dirs, rp)
            ext_low = os.path.splitext(full_path)[1].lower() if full_path else ''
            if not full_path or not os.path.isfile(full_path) or ext_low not in media.IMAGE_EXTS:
                errors.append({'path': rp, 'error': 'Не найдено изображение'})
                continue

            res = media.convert_media_image(
                media_dirs,
                rp,
                target_format=target_format,
                quality=quality,
                replace_original=delete_original,
            )
            if res.get('success'):
                new_rel = res.get('newRelPath') or rp
                if delete_original and new_rel != rp and rp in cur_favs:
                    try:
                        cache_db.toggle_tray_favorite(rp, 'image')
                        cur_favs.pop(rp, None)
                        if new_rel not in cur_favs:
                            cache_db.toggle_tray_favorite(new_rel, 'image')
                            cur_favs[new_rel] = 'image'
                    except Exception:
                        pass
                total_old_size += int(res.get('oldSize') or 0)
                total_new_size += int(res.get('newSize') or 0)
                converted.append(res)
            else:
                errors.append({'path': rp, 'error': res.get('error') or 'Ошибка конвертации'})

        if converted:
            first = converted[0]
            fmt_upper = str(first.get('format') or target_format).upper()
            is_multi = len(converted) > 1
            history.log_action(
                action_type='media_convert',
                category='media',
                title=f"Конвертация изображения ({fmt_upper})" if not is_multi else f"Пакетная конвертация изображений ({fmt_upper}, {len(converted)})",
                target_path=first.get('newRelPath') or '',
                target_full_path=first.get('newPath') or first.get('fullPath') or '',
                target_name=first.get('newName') or '' if not is_multi else f"{len(converted)} файлов",
                details={
                    'count': len(converted),
                    'format': str(first.get('format') or target_format),
                    'quality': quality,
                    'old_size': total_old_size,
                    'new_size': total_new_size,
                    'deleted_original': delete_original,
                    'items': [
                        {
                            'old_name': c.get('oldName') or '',
                            'new_name': c.get('newName') or '',
                            'path': c.get('newPath') or c.get('fullPath') or '',
                        }
                        for c in converted
                    ],
                },
                status='success',
            )

        resp_payload = {
            'success': len(converted) > 0,
            'batch': True,
            'converted': converted,
            'convertedCount': len(converted),
            'errors': errors,
            'error': errors[0]['error'] if (not converted and errors) else None,
            'totalOldSize': total_old_size,
            'totalNewSize': total_new_size,
            'replaced': bool(delete_original),
        }
        return jsonify(resp_payload), (200 if converted else 400)

    if not rel_path:
        return jsonify({'success': False, 'error': 'Не указан файл'}), 400

    res = media.convert_media_image(
        _get_media_dirs(),
        rel_path,
        target_format=target_format,
        quality=quality,
        replace_original=delete_original,
    )
    if res.get('success'):
        new_rel = res.get('newRelPath') or rel_path
        new_path = res.get('newPath') or res.get('fullPath') or ''
        fmt_str = str(res.get('format') or target_format)
        old_name = res.get('oldName') or os.path.basename(rel_path)
        new_name_res = res.get('newName') or ''
        old_size = res.get('oldSize', 0)
        new_size = res.get('newSize', 0)
        if delete_original and new_rel != rel_path:
            try:
                cur_favs = cache_db.get_tray_favorites() or {}
                if rel_path in cur_favs:
                    cache_db.toggle_tray_favorite(rel_path, 'image')
                    if new_rel not in cur_favs:
                        cache_db.toggle_tray_favorite(new_rel, 'image')
            except Exception:
                pass
        history.log_action(
            action_type='media_convert',
            category='media',
            title=f"Конвертация изображения ({fmt_str.upper()})",
            target_path=new_rel,
            target_full_path=new_path,
            target_name=new_name_res,
            details={
                'old_name': old_name,
                'new_name': new_name_res,
                'format': fmt_str,
                'quality': quality,
                'old_size': old_size,
                'new_size': new_size,
                'deleted_original': delete_original,
            },
            status='success',
        )
        return jsonify(res)
    return jsonify(res), 400


@app.route('/api/media/convert_video', methods=['POST'])
def api_media_convert_video():
    """Сжимает видеофайл (например, .avi из Sims 4) в .mp4 (H.264/AAC) через ffmpeg."""
    from ts4 import history
    data = request.get_json(silent=True) or {}
    rel_path = (data.get('path') or '').strip()
    if not rel_path:
        return jsonify({'success': False, 'error': 'Не указан файл'}), 400

    if data.get('crf') is not None:
        try:
            crf = int(data.get('crf'))
        except Exception:
            crf = 22
    else:
        try:
            q = max(60, min(100, int(data.get('quality', 90))))
        except Exception:
            q = 90
        crf = round(30 - ((q - 60) * 12.0 / 40.0))
    crf = max(18, min(30, crf))
    delete_original = bool(data.get('deleteOriginal', False))

    res = media.convert_media_video_to_mp4(
        _get_media_dirs(),
        rel_path,
        crf=crf,
        replace_original=delete_original,
    )
    if res.get('success'):
        new_rel = res.get('newRelPath') or rel_path
        new_path = res.get('newPath') or res.get('fullPath') or ''
        old_name = res.get('oldName') or os.path.basename(rel_path)
        new_name_res = res.get('newName') or ''
        old_size = res.get('oldSize', 0)
        new_size = res.get('newSize', 0)
        if delete_original and new_rel != rel_path:
            try:
                cur_favs = cache_db.get_tray_favorites() or {}
                if rel_path in cur_favs:
                    cache_db.toggle_tray_favorite(rel_path, 'video')
                    if new_rel not in cur_favs:
                        cache_db.toggle_tray_favorite(new_rel, 'video')
            except Exception:
                pass
        history.log_action(
            action_type='media_convert',
            category='media',
            title='Конвертация видео (MP4)',
            target_path=new_rel,
            target_full_path=new_path,
            target_name=new_name_res,
            details={
                'old_name': old_name,
                'new_name': new_name_res,
                'format': 'mp4',
                'crf': crf,
                'old_size': old_size,
                'new_size': new_size,
                'deleted_original': delete_original,
            },
            status='success',
        )
        return jsonify(res)
    status_code = 501 if res.get('errorCode') == 'ffmpeg_missing' else 400
    return jsonify(res), status_code


@app.route('/api/media/reveal', methods=['POST'])
def api_media_reveal():
    """Открывает расположение медиафайла в Проводнике и выделяет его."""
    data = request.get_json(silent=True) or {}
    rel_path = (data.get('path') or '').strip()
    full_path, _, _ = media.resolve_media_relpath(_get_media_dirs(), rel_path)
    if not full_path or not os.path.isfile(full_path):
        return jsonify({'success': False, 'error': 'Файл не найден'}), 404

    norm_path = os.path.normpath(full_path)
    try:
        if sys.platform == 'win32':
            subprocess.Popen(['explorer', '/select,', norm_path])
        elif sys.platform == 'darwin':
            subprocess.Popen(['open', '-R', norm_path])
        else:
            subprocess.Popen(['xdg-open', os.path.dirname(norm_path)])
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/media/open_external', methods=['POST'])
def api_media_open_external():
    """Открывает медиафайл во внешнем плеере/просмотрщике по умолчанию."""
    data = request.get_json(silent=True) or {}
    rel_path = (data.get('path') or '').strip()
    full_path, mtype, _ = media.resolve_media_relpath(_get_media_dirs(), rel_path)
    if not full_path or not os.path.isfile(full_path):
        return jsonify({'success': False, 'error': 'Файл не найден'}), 404

    try:
        if sys.platform == 'win32':
            os.startfile(full_path)
        elif sys.platform == 'darwin':
            subprocess.Popen(['open', full_path])
        else:
            subprocess.Popen(['xdg-open', full_path])
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/media/favorites/batch', methods=['POST'])
def api_media_favorites_batch():
    """Массово добавляет или удаляет выбранные медиафайлы из избранного."""
    from ts4 import history
    data = request.get_json(silent=True) or {}
    paths = data.get('paths') or []
    target_fav = bool(data.get('favorite', True))
    if not paths:
        return jsonify({'success': False, 'error': 'Не выбраны файлы'}), 400

    media_dirs = _get_media_dirs()
    try:
        cur_favs = cache_db.get_tray_favorites() or {}
    except Exception:
        cur_favs = {}

    changed = []
    for rp in paths:
        full_path, bucket, _ = media.resolve_media_relpath(media_dirs, rp)
        if not full_path or not os.path.isfile(full_path):
            continue
        is_now = (rp in cur_favs)
        ext = os.path.splitext(full_path)[1].lower()
        mtype = 'video' if ext in media.VIDEO_EXTS else 'image'
        if is_now != target_fav:
            new_status = cache_db.toggle_tray_favorite(rp, mtype)
            changed.append({'relPath': rp, 'name': os.path.basename(full_path), 'path': full_path, 'isFavorite': bool(new_status), 'mediaType': mtype})

    if changed:
        action_type = 'favorite_add' if target_fav else 'favorite_remove'
        title = 'Добавить в избранное' if target_fav else 'Убрать из избранного'
        first = changed[0]
        history.log_action(
            action_type=action_type,
            category='favorite',
            title=title,
            target_path=first['relPath'],
            target_full_path=first['path'],
            target_name=first['name'] if len(changed) == 1 else f"{len(changed)} файлов",
            details={
                'is_favorite': target_fav,
                'item_type': first['mediaType'] if len(changed) == 1 else 'media',
                'type_label': 'Медиа',
                'count': len(changed),
                'items': [{'name': c['name'], 'path': c['path']} for c in changed],
            },
            status='success',
        )

    return jsonify({'success': True, 'favorite': target_fav, 'updatedCount': len(changed)})


@app.route('/api/media/custom_folders', methods=['GET'])
def api_media_custom_folders():
    """Возвращает список пользовательских папок для сканирования медиа."""
    return jsonify({'success': True, 'folders': media.load_custom_media_folders()})


@app.route('/api/media/custom_folders/add', methods=['POST'])
def api_media_custom_folders_add():
    """Добавляет пользовательскую папку для сканирования скриншотов/видео."""
    data = request.get_json(silent=True) or {}
    folder_path = (data.get('path') or '').strip()
    if not folder_path:
        folder_path = ask_directory_dialog(title='Выберите папку со скриншотами / видео')
    if not folder_path:
        return jsonify({'success': False, 'canceled': True, 'folders': media.load_custom_media_folders()})
    ok, err, folders, added_entry = media.add_custom_media_folder(folder_path)
    if not ok:
        return jsonify({'success': False, 'error': err, 'folders': folders}), 400
    return jsonify({'success': True, 'folders': folders, 'addedFolder': added_entry})


_media_custom_scan_lock = threading.Lock()
_media_custom_scan_state = {
    'running': False,
    'total': 0,
    'processed': 0,
    'percent': 0,
    'currentFile': '',
    'folderName': '',
    'done': False,
    'error': '',
}


@app.route('/api/media/custom_folders/scan', methods=['POST'])
def api_media_custom_folders_scan():
    """Запускает фоновое сканирование добавленной пользовательской папки с прогрессом."""
    data = request.get_json(silent=True) or {}
    folder_id = (data.get('id') or '').strip()
    folders = media.load_custom_media_folders()
    target = next((f for f in folders if f.get('id') == folder_id), None)
    if not target:
        return jsonify({'success': False, 'error': 'Папка не найдена'}), 404

    with _media_custom_scan_lock:
        _media_custom_scan_state.update({
            'running': True,
            'total': 0,
            'processed': 0,
            'percent': 0,
            'currentFile': '',
            'folderName': target.get('name') or '',
            'done': False,
            'error': '',
        })

    def _run():
        try:
            def _cb(processed, total, fname):
                pct = int(round((processed / total) * 100)) if total > 0 else 100
                with _media_custom_scan_lock:
                    _media_custom_scan_state['processed'] = processed
                    _media_custom_scan_state['total'] = total
                    _media_custom_scan_state['percent'] = pct
                    _media_custom_scan_state['currentFile'] = fname

            total = media.scan_single_media_folder_with_progress(target, progress_cb=_cb)
            with _media_custom_scan_lock:
                _media_custom_scan_state['running'] = False
                _media_custom_scan_state['processed'] = total
                _media_custom_scan_state['total'] = total
                _media_custom_scan_state['percent'] = 100
                _media_custom_scan_state['done'] = True
        except Exception as exc:
            with _media_custom_scan_lock:
                _media_custom_scan_state['running'] = False
                _media_custom_scan_state['done'] = True
                _media_custom_scan_state['error'] = str(exc)

    threading.Thread(target=_run, daemon=True).start()
    return jsonify({'success': True})


@app.route('/api/media/custom_folders/scan_status', methods=['GET'])
def api_media_custom_folders_scan_status():
    """Возвращает статус сканирования пользовательской папки медиа."""
    with _media_custom_scan_lock:
        return jsonify(dict(_media_custom_scan_state))


@app.route('/api/media/custom_folders/remove', methods=['POST'])
def api_media_custom_folders_remove():
    """Удаляет пользовательскую папку из списка сканирования медиа."""
    data = request.get_json(silent=True) or {}
    folder_id = (data.get('id') or '').strip()
    if not folder_id:
        return jsonify({'success': False, 'error': 'Missing folder id'}), 400
    folders = media.remove_custom_media_folder(folder_id)
    return jsonify({'success': True, 'folders': folders})


# ---------------------------------------------------------------------------
# Loading Screen Manager & Creator API
# ---------------------------------------------------------------------------

def _ls_get_cfg_and_dirs():
    cfg = load_config()
    mods_d = current_mods_dir or load_mods_dir()
    lib_d = (cfg.get('loadingScreensDir') or '').strip()
    fav_set = {str(x).lower() for x in (cfg.get('loadingScreenFavorites') or []) if x}
    return cfg, mods_d, lib_d, fav_set


def _ls_resolve_allowed_file(req_path: str):
    if not req_path or not os.path.isfile(req_path):
        return None
    _, mods_d, lib_d, _ = _ls_get_cfg_and_dirs()
    if mods_d and loading_screens.is_subpath(req_path, mods_d):
        return os.path.normpath(req_path)
    if lib_d and os.path.isdir(lib_d) and loading_screens.is_subpath(req_path, lib_d):
        return os.path.normpath(req_path)
    return None


@app.route('/api/loading_screens/progress', methods=['GET'])
def api_loading_screens_progress():
    return jsonify({'success': True, **loading_screens.get_scan_progress()})


@app.route('/api/loading_screens/status', methods=['GET'])
def api_loading_screens_status():
    cfg, mods_d, lib_d, fav_set = _ls_get_cfg_and_dirs()
    force = request.args.get('force', '0').lower() in ('1', 'true', 'yes')
    lib_valid, lib_err = loading_screens.validate_library_dir(lib_d, mods_d) if lib_d else (False, '')
    loading_screens.set_scan_progress(
        running=True,
        phase='scanning_mods',
        processed=0,
        total=0,
        percent=5,
        currentFile='',
        foundCount=0,
    )
    try:
        mods_end = 45 if lib_valid else 96
        active_list = loading_screens.scan_folder_loading_screens(
            mods_d,
            is_active=True,
            favorites=fav_set,
            force=force,
            progress_phase='scanning_mods',
            pct_start=5,
            pct_end=mods_end,
        )
        lib_list = loading_screens.scan_folder_loading_screens(
            lib_d,
            is_active=False,
            favorites=fav_set,
            force=force,
            progress_phase='scanning_library',
            pct_start=mods_end,
            pct_end=98,
        ) if lib_valid else []
        g_dir = current_game_dir or load_game_dir()
        tpl_ok = loading_screens.has_template_gfx(game_dir=g_dir, mods_dir=mods_d, lib_dir=lib_d if lib_valid else None)
    finally:
        loading_screens.set_scan_progress(running=False, phase='done', percent=100, currentFile='')
    return jsonify({
        'success': True,
        'modsDir': mods_d or '',
        'libraryDir': lib_d if lib_valid else '',
        'libraryDirRaw': lib_d,
        'libraryDirError': lib_err if (lib_d and not lib_valid) else '',
        'activeScreens': active_list,
        'hasConflict': len(active_list) > 1,
        'libraryScreens': lib_list,
        'autoRotate': bool(cfg.get('loadingScreenAutoRotate', False)),
        'autoRotateFavOnly': bool(cfg.get('loadingScreenAutoRotateFavOnly', False)),
        'favorites': sorted(list(fav_set)),
        'templateAvailable': tpl_ok,
    })


@app.route('/api/loading_screens/set_dir', methods=['POST'])
def api_loading_screens_set_dir():
    data = request.get_json(silent=True) or {}
    path = (data.get('path') or '').strip()
    mods_d = current_mods_dir or load_mods_dir()
    ok, err = loading_screens.validate_library_dir(path, mods_d)
    if not ok:
        return jsonify({'success': False, 'error': err}), 400
    norm = os.path.normpath(path)
    save_config(loadingScreensDir=norm)
    return jsonify({'success': True, 'libraryDir': norm})


@app.route('/api/loading_screens/settings', methods=['POST'])
def api_loading_screens_settings():
    data = request.get_json(silent=True) or {}
    cfg = load_config()
    updates = {}
    if 'autoRotate' in data:
        updates['loadingScreenAutoRotate'] = bool(data.get('autoRotate'))
    if 'autoRotateFavOnly' in data:
        updates['loadingScreenAutoRotateFavOnly'] = bool(data.get('autoRotateFavOnly'))
    if 'toggleFavoriteName' in data:
        fname = (data.get('toggleFavoriteName') or '').strip().lower()
        favs = {str(x).lower() for x in (cfg.get('loadingScreenFavorites') or []) if x}
        if fname:
            if fname in favs:
                favs.discard(fname)
            else:
                favs.add(fname)
        updates['loadingScreenFavorites'] = sorted(list(favs))
    if updates:
        save_config(**updates)
    return jsonify({'success': True, **updates})


@app.route('/api/loading_screens/preview', methods=['GET'])
def api_loading_screens_preview():
    req_path = (request.args.get('path') or '').strip()
    full = request.args.get('full', '0').lower() in ('1', 'true', 'yes')
    allowed = _ls_resolve_allowed_file(req_path)
    if not allowed:
        return jsonify({'success': False, 'error': 'File not accessible'}), 404
    try:
        out_path, w, h = loading_screens.get_preview_image_path(allowed, full=full)
        if not out_path or not os.path.isfile(out_path):
            return jsonify({'success': False, 'error': 'Preview unavailable'}), 404
        mime = 'image/png' if full else 'image/webp'
        resp = send_file(out_path, mimetype=mime, conditional=True)
        resp.headers['Cache-Control'] = 'public, max-age=86400'
        return resp
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 500


@app.route('/api/loading_screens/plumbob', methods=['GET'])
def api_loading_screens_plumbob():
    req_path = (request.args.get('path') or '').strip()
    is_static = request.args.get('static', '0').lower() in ('1', 'true', 'yes')
    allowed = _ls_resolve_allowed_file(req_path)
    if not allowed:
        return jsonify({'success': False, 'error': 'File not accessible'}), 404
    try:
        out_path = loading_screens.get_plumbob_preview_path(allowed, animated=not is_static)
        if not out_path or not os.path.isfile(out_path):
            return jsonify({'success': False, 'error': 'No custom Plumbob'}), 404
        resp = send_file(out_path, mimetype='image/webp', conditional=True)
        resp.headers['Cache-Control'] = 'public, max-age=86400'
        return resp
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 500


@app.route('/api/loading_screens/export_png', methods=['GET'])
def api_loading_screens_export_png():
    req_path = (request.args.get('path') or '').strip()
    allowed = _ls_resolve_allowed_file(req_path)
    if not allowed:
        return jsonify({'success': False, 'error': 'File not found'}), 404
    try:
        out_path, _, _ = loading_screens.get_preview_image_path(allowed, full=True)
        if not out_path or not os.path.isfile(out_path):
            return jsonify({'success': False, 'error': 'Image unavailable'}), 404
        dl_name = os.path.splitext(os.path.basename(allowed))[0] + '.png'
        return send_file(out_path, mimetype='image/png', as_attachment=True, download_name=dl_name)
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 500


@app.route('/api/loading_screens/save_png_as', methods=['POST'])
def api_loading_screens_save_png_as():
    data = request.get_json(silent=True) or {}
    req_path = (data.get('path') or '').strip()
    allowed = _ls_resolve_allowed_file(req_path)
    if not allowed:
        return jsonify({'success': False, 'error': 'File not found'}), 404
    try:
        out_path, _, _ = loading_screens.get_preview_image_path(allowed, full=True)
        if not out_path or not os.path.isfile(out_path):
            return jsonify({'success': False, 'error': 'Image unavailable'}), 404
        dl_name = os.path.splitext(os.path.basename(allowed))[0] + '.png'
        dialog_title = (data.get('dialogTitle') or '').strip() or 'Save image as PNG'
        dest_path = ask_save_filename_dialog(
            title=dialog_title,
            initialfile=dl_name,
            defaultextension='.png',
        )
        if not dest_path:
            return jsonify({'success': False, 'canceled': True})
        shutil.copy2(out_path, dest_path)
        return jsonify({'success': True, 'destPath': os.path.normpath(dest_path)})
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 500


@app.route('/api/loading_screens/activate', methods=['POST'])
def api_loading_screens_activate():
    data = request.get_json(silent=True) or {}
    req_path = (data.get('path') or '').strip()
    _, mods_d, lib_d, _ = _ls_get_cfg_and_dirs()
    allowed = _ls_resolve_allowed_file(req_path)
    if not allowed:
        return jsonify({'success': False, 'error': 'Loading screen file not found'}), 404
    try:
        res = loading_screens.activate_loading_screen(allowed, mods_d, lib_d)
        return jsonify({'success': True, **res})
    except loading_screens.TemplateGfxNotFoundError as exc:
        return jsonify({'success': False, 'needGameDir': True, 'error': str(exc)}), 400
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 400


@app.route('/api/loading_screens/deactivate', methods=['POST'])
def api_loading_screens_deactivate():
    data = request.get_json(silent=True) or {}
    req_path = (data.get('path') or '').strip() or None
    _, mods_d, lib_d, _ = _ls_get_cfg_and_dirs()
    try:
        moved = loading_screens.deactivate_loading_screen(mods_d, lib_d, active_path=req_path)
        return jsonify({'success': True, 'movedToLibrary': moved})
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 400


@app.route('/api/loading_screens/resolve_conflicts', methods=['POST'])
def api_loading_screens_resolve_conflicts():
    data = request.get_json(silent=True) or {}
    keep_path = (data.get('keepPath') or '').strip()
    _, mods_d, lib_d, _ = _ls_get_cfg_and_dirs()
    try:
        moved = loading_screens.resolve_conflicts(keep_path, mods_d, lib_d)
        return jsonify({'success': True, 'movedToLibrary': moved})
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 400


@app.route('/api/loading_screens/random', methods=['POST'])
def api_loading_screens_random():
    data = request.get_json(silent=True) or {}
    cfg, mods_d, lib_d, fav_set = _ls_get_cfg_and_dirs()
    fav_only = bool(data.get('favOnly', cfg.get('loadingScreenAutoRotateFavOnly', False)))
    try:
        chosen = loading_screens.activate_random_loading_screen(mods_d, lib_d, favorites=fav_set, fav_only=fav_only)
        if not chosen:
            return jsonify({'success': False, 'error': 'В библиотеке нет других загрузочных экранов.'}), 400
        return jsonify({'success': True, 'chosen': chosen})
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 400


@app.route('/api/loading_screens/optimize', methods=['POST'])
def api_loading_screens_optimize():
    data = request.get_json(silent=True) or {}
    req_path = (data.get('path') or '').strip()
    allowed = _ls_resolve_allowed_file(req_path)
    if not allowed:
        return jsonify({'success': False, 'error': 'File not found'}), 404
    try:
        res = loading_screens.optimize_loading_screen(allowed)
        return jsonify({'success': True, **res})
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 500


@app.route('/api/loading_screens/process_plumbob_gif', methods=['POST'])
def api_loading_screens_process_plumbob_gif():
    import base64
    data = request.get_json(silent=True) or {}
    img_b64 = data.get('imageBase64') or ''
    if ',' in img_b64:
        img_b64 = img_b64.split(',', 1)[1]
    if not img_b64:
        return jsonify({'success': False, 'error': 'Изображение не передано.'}), 400
    try:
        img_bytes = base64.b64decode(img_b64)
        remove_bg = bool(data.get('removeBg', False))
        remove_bg_all = bool(data.get('removeBgAll', False))
        try:
            bg_tol = int(data.get('bgTolerance', 36))
        except (TypeError, ValueError):
            bg_tol = 36
        res = loading_screens.process_plumbob_gif_preview(
            img_bytes,
            remove_bg=remove_bg,
            bg_tolerance=bg_tol,
            remove_bg_all=remove_bg_all,
        )
        return jsonify({'success': True, **res})
    except loading_screens.TemplateGfxNotFoundError as exc:
        return jsonify({'success': False, 'needGameDir': True, 'error': str(exc)}), 400
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 400


@app.route('/api/loading_screens/create', methods=['POST'])
def api_loading_screens_create():
    import base64
    data = request.get_json(silent=True) or {}
    _, mods_d, lib_d, _ = _ls_get_cfg_and_dirs()
    g_dir = current_game_dir or load_game_dir()

    img_bytes = None
    media_rel = (data.get('mediaRelPath') or '').strip()
    img_b64 = data.get('imageBase64') or ''
    if media_rel:
        full_m, _, _ = media.resolve_media_relpath(_get_media_dirs(), media_rel)
        if full_m and os.path.isfile(full_m):
            with open(full_m, 'rb') as f:
                img_bytes = f.read()
    elif img_b64:
        if ',' in img_b64:
            img_b64 = img_b64.split(',', 1)[1]
        img_bytes = base64.b64decode(img_b64)

    if not img_bytes:
        return jsonify({'success': False, 'error': 'Изображение не передано.'}), 400

    allowed_resolutions = {
        '1920x1080': (1920, 1080),
        '2560x1440': (2560, 1440),
        '2560x1080': (2560, 1080),
        '3440x1440': (3440, 1440),
    }
    res_str = (data.get('resolution') or '1920x1080').strip().lower()
    tw, th = allowed_resolutions.get(res_str, (1920, 1080))

    pb_mode = (data.get('plumbobMode') or 'default').strip().lower()
    pb_color = (data.get('plumbobColor') or '#2ecc40').strip()
    pb_glow = bool(data.get('plumbobGlow', True))
    pb_anim = (data.get('plumbobAnim') or 'spin').strip().lower()
    try:
        pb_scale = float(data.get('plumbobScale', 1.0))
    except (TypeError, ValueError):
        pb_scale = 1.0
    try:
        pb_speed = float(data.get('plumbobSpeed', 1.0))
    except (TypeError, ValueError):
        pb_speed = 1.0
    pb_remove_bg = bool(data.get('plumbobRemoveBg', False))
    pb_remove_bg_all = bool(data.get('plumbobRemoveBgAll', False))
    tip_color = (data.get('tipColor') or '#ffffff').strip()
    try:
        pb_bg_tol = int(data.get('plumbobBgTolerance', 36))
    except (TypeError, ValueError):
        pb_bg_tol = 36

    pb_img_bytes = None
    pb_b64 = data.get('plumbobImageBase64') or ''
    if pb_b64:
        if ',' in pb_b64:
            pb_b64 = pb_b64.split(',', 1)[1]
        pb_img_bytes = base64.b64decode(pb_b64)

    try:
        res = loading_screens.create_loading_screen(
            image_bytes=img_bytes,
            name=(data.get('name') or 'Custom_LoadingScreen').strip(),
            mods_dir=mods_d,
            lib_dir=lib_d,
            game_dir=g_dir,
            width=tw,
            height=th,
            fit_mode=(data.get('fitMode') or 'cover'),
            zoom=float(data.get('zoom', 1.0)),
            offset_x=float(data.get('offsetX', 0.0)),
            offset_y=float(data.get('offsetY', 0.0)),
            darken=float(data.get('darken', 0.0)),
            bottom_gradient=float(data.get('bottomGradient', 0.25)),
            quality_mode='lossless',
            install_now=bool(data.get('installNow', False)),
            plumbob_mode=pb_mode,
            plumbob_color=pb_color,
            plumbob_glow=pb_glow,
            plumbob_image_bytes=pb_img_bytes,
            plumbob_anim=pb_anim,
            plumbob_scale=pb_scale,
            plumbob_speed=pb_speed,
            plumbob_remove_bg=pb_remove_bg,
            plumbob_bg_tolerance=pb_bg_tol,
            plumbob_remove_bg_all=pb_remove_bg_all,
            tip_color=tip_color,
        )
        return jsonify({'success': True, **res})
    except loading_screens.TemplateGfxNotFoundError as exc:
        return jsonify({'success': False, 'needGameDir': True, 'error': str(exc)}), 400
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 400


@app.route('/api/loading_screens/rename', methods=['POST'])
def api_loading_screens_rename():
    data = request.get_json(silent=True) or {}
    req_path = (data.get('path') or '').strip()
    new_name = (data.get('newName') or '').strip()
    allowed = _ls_resolve_allowed_file(req_path)
    if not allowed:
        return jsonify({'success': False, 'error': 'File not found'}), 404
    try:
        old_bn = os.path.basename(allowed).lower()
        new_path = loading_screens.rename_loading_screen(allowed, new_name)
        new_bn = os.path.basename(new_path).lower()
        cfg = load_config()
        favs = {str(x).lower() for x in (cfg.get('loadingScreenFavorites') or []) if x}
        if old_bn in favs:
            favs.discard(old_bn)
            favs.add(new_bn)
            save_config(loadingScreenFavorites=sorted(list(favs)))
        return jsonify({'success': True, 'path': new_path, 'name': os.path.basename(new_path)})
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 400


@app.route('/api/loading_screens/delete', methods=['POST'])
def api_loading_screens_delete():
    data = request.get_json(silent=True) or {}
    req_path = (data.get('path') or '').strip()
    allowed = _ls_resolve_allowed_file(req_path)
    if not allowed:
        return jsonify({'success': False, 'error': 'File not found'}), 404
    try:
        bn = os.path.basename(allowed).lower()
        ok = loading_screens.delete_loading_screen_to_trash(allowed)
        cfg = load_config()
        favs = {str(x).lower() for x in (cfg.get('loadingScreenFavorites') or []) if x}
        if bn in favs:
            favs.discard(bn)
            save_config(loadingScreenFavorites=sorted(list(favs)))
        return jsonify({'success': ok})
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 500


@app.route('/api/loading_screens/reveal', methods=['POST'])
def api_loading_screens_reveal():
    data = request.get_json(silent=True) or {}
    req_path = (data.get('path') or '').strip()
    _, mods_d, lib_d, _ = _ls_get_cfg_and_dirs()
    target = None
    if req_path and os.path.isfile(req_path) and _ls_resolve_allowed_file(req_path):
        target = ('file', os.path.normpath(req_path))
    elif req_path and os.path.isdir(req_path):
        if (mods_d and loading_screens.is_subpath(req_path, mods_d)) or (lib_d and os.path.isdir(lib_d) and loading_screens.is_subpath(req_path, lib_d)):
            target = ('dir', os.path.normpath(req_path))
    if not target:
        return jsonify({'success': False, 'error': 'Path not accessible'}), 404
    try:
        if os.name == 'nt':
            if target[0] == 'file':
                subprocess.Popen(f'explorer.exe /select,"{target[1]}"', shell=True)
            else:
                subprocess.Popen(f'explorer.exe "{target[1]}"', shell=True)
        return jsonify({'success': True})
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 500


# ---------------------------------------------------------------------------
# Main Menu Screen Manager & Creator API
# ---------------------------------------------------------------------------

def _mm_get_cfg_and_dirs():
    cfg = load_config()
    mods_d = current_mods_dir or load_mods_dir()
    lib_d = (cfg.get('mainMenuScreensDir') or '').strip()
    fav_set = {str(x).lower() for x in (cfg.get('mainMenuFavorites') or []) if x}
    return cfg, mods_d, lib_d, fav_set


def _mm_resolve_allowed_file(req_path: str):
    if not req_path or not os.path.isfile(req_path):
        return None
    _, mods_d, lib_d, _ = _mm_get_cfg_and_dirs()
    if mods_d and main_menu.is_subpath(req_path, mods_d):
        return os.path.normpath(req_path)
    if lib_d and os.path.isdir(lib_d) and main_menu.is_subpath(req_path, lib_d):
        return os.path.normpath(req_path)
    return None


@app.route('/api/main_menu/progress', methods=['GET'])
def api_main_menu_progress():
    return jsonify({'success': True, **main_menu.get_scan_progress()})


@app.route('/api/main_menu/status', methods=['GET'])
def api_main_menu_status():
    cfg, mods_d, lib_d, fav_set = _mm_get_cfg_and_dirs()
    force = request.args.get('force', '0').lower() in ('1', 'true', 'yes')
    lib_valid, lib_err = main_menu.validate_library_dir(lib_d, mods_d) if lib_d else (False, '')
    main_menu.set_scan_progress(
        running=True,
        phase='scanning_mods',
        processed=0,
        total=0,
        percent=5,
        currentFile='',
        foundCount=0,
    )
    try:
        mods_end = 45 if lib_valid else 96
        active_list = main_menu.scan_folder_main_menu_screens(
            mods_d,
            is_active=True,
            favorites=fav_set,
            force=force,
            progress_phase='scanning_mods',
            pct_start=5,
            pct_end=mods_end,
        )
        lib_list = main_menu.scan_folder_main_menu_screens(
            lib_d,
            is_active=False,
            favorites=fav_set,
            force=force,
            progress_phase='scanning_library',
            pct_start=mods_end,
            pct_end=98,
        ) if lib_valid else []
        g_dir = current_game_dir or load_game_dir()
        tpl_ok = main_menu.has_vanilla_template(game_dir=g_dir)
    finally:
        main_menu.set_scan_progress(running=False, phase='done', percent=100, currentFile='')
    return jsonify({
        'success': True,
        'modsDir': mods_d or '',
        'libraryDir': lib_d if lib_valid else '',
        'libraryDirRaw': lib_d,
        'libraryDirError': lib_err if (lib_d and not lib_valid) else '',
        'activeScreens': active_list,
        'hasConflict': len(active_list) > 1,
        'libraryScreens': lib_list,
        'autoRotate': bool(cfg.get('mainMenuAutoRotate', False)),
        'autoRotateFavOnly': bool(cfg.get('mainMenuAutoRotateFavOnly', False)),
        'favorites': sorted(list(fav_set)),
        'templateAvailable': tpl_ok,
        'resolutions': [
            {'id': k, 'w': v[0], 'h': v[1], 'aspect': v[2]}
            for k, v in main_menu.RESOLUTION_PRESETS.items()
        ],
    })


@app.route('/api/main_menu/set_dir', methods=['POST'])
def api_main_menu_set_dir():
    data = request.get_json(silent=True) or {}
    path = (data.get('path') or '').strip()
    mods_d = current_mods_dir or load_mods_dir()
    ok, err = main_menu.validate_library_dir(path, mods_d)
    if not ok:
        return jsonify({'success': False, 'error': err}), 400
    norm = os.path.normpath(path)
    save_config(mainMenuScreensDir=norm)
    return jsonify({'success': True, 'libraryDir': norm})


@app.route('/api/main_menu/settings', methods=['POST'])
def api_main_menu_settings():
    data = request.get_json(silent=True) or {}
    cfg = load_config()
    updates = {}
    if 'autoRotate' in data:
        updates['mainMenuAutoRotate'] = bool(data.get('autoRotate'))
    if 'autoRotateFavOnly' in data:
        updates['mainMenuAutoRotateFavOnly'] = bool(data.get('autoRotateFavOnly'))
    if 'toggleFavoriteName' in data:
        fname = (data.get('toggleFavoriteName') or '').strip().lower()
        favs = {str(x).lower() for x in (cfg.get('mainMenuFavorites') or []) if x}
        if fname:
            if fname in favs:
                favs.discard(fname)
            else:
                favs.add(fname)
        updates['mainMenuFavorites'] = sorted(list(favs))
    if updates:
        save_config(**updates)
    return jsonify({'success': True, **updates})


@app.route('/api/main_menu/preview', methods=['GET'])
def api_main_menu_preview():
    req_path = (request.args.get('path') or '').strip()
    full = request.args.get('full', '0').lower() in ('1', 'true', 'yes')
    allowed = _mm_resolve_allowed_file(req_path)
    if not allowed:
        return jsonify({'success': False, 'error': 'File not accessible'}), 404
    try:
        out_path, _, _ = main_menu.get_preview_image_path(allowed, full=full)
        if not out_path or not os.path.isfile(out_path):
            return jsonify({'success': False, 'error': 'Preview unavailable'}), 404
        mime = 'image/png' if full else 'image/webp'
        resp = send_file(out_path, mimetype=mime, conditional=True)
        resp.headers['Cache-Control'] = 'public, max-age=86400'
        return resp
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 500


@app.route('/api/main_menu/export_png', methods=['GET'])
def api_main_menu_export_png():
    req_path = (request.args.get('path') or '').strip()
    allowed = _mm_resolve_allowed_file(req_path)
    if not allowed:
        return jsonify({'success': False, 'error': 'File not found'}), 404
    try:
        out_path, _, _ = main_menu.get_preview_image_path(allowed, full=True)
        if not out_path or not os.path.isfile(out_path):
            return jsonify({'success': False, 'error': 'Image unavailable'}), 404
        dl_name = os.path.splitext(os.path.basename(allowed))[0] + '.png'
        return send_file(out_path, mimetype='image/png', as_attachment=True, download_name=dl_name)
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 500


@app.route('/api/main_menu/save_png_as', methods=['POST'])
def api_main_menu_save_png_as():
    data = request.get_json(silent=True) or {}
    req_path = (data.get('path') or '').strip()
    allowed = _mm_resolve_allowed_file(req_path)
    if not allowed:
        return jsonify({'success': False, 'error': 'File not found'}), 404
    try:
        out_path, _, _ = main_menu.get_preview_image_path(allowed, full=True)
        if not out_path or not os.path.isfile(out_path):
            return jsonify({'success': False, 'error': 'Image unavailable'}), 404
        dl_name = os.path.splitext(os.path.basename(allowed))[0] + '.png'
        dialog_title = (data.get('dialogTitle') or '').strip() or 'Save image as PNG'
        dest_path = ask_save_filename_dialog(
            title=dialog_title,
            initialfile=dl_name,
            defaultextension='.png',
        )
        if not dest_path:
            return jsonify({'success': False, 'canceled': True})
        shutil.copy2(out_path, dest_path)
        return jsonify({'success': True, 'destPath': os.path.normpath(dest_path)})
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 500


@app.route('/api/main_menu/activate', methods=['POST'])
def api_main_menu_activate():
    data = request.get_json(silent=True) or {}
    req_path = (data.get('path') or '').strip()
    _, mods_d, lib_d, _ = _mm_get_cfg_and_dirs()
    allowed = _mm_resolve_allowed_file(req_path)
    if not allowed:
        return jsonify({'success': False, 'error': 'Файл главного экрана не найден.'}), 404
    try:
        res = main_menu.activate_main_menu_screen(allowed, mods_d, lib_d)
        invalidate_tree_cache()
        return jsonify({'success': True, **res})
    except main_menu.MainMenuTemplateNotFoundError as exc:
        return jsonify({'success': False, 'needGameDir': True, 'error': str(exc)}), 400
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 400


@app.route('/api/main_menu/deactivate', methods=['POST'])
def api_main_menu_deactivate():
    data = request.get_json(silent=True) or {}
    req_path = (data.get('path') or '').strip() or None
    _, mods_d, lib_d, _ = _mm_get_cfg_and_dirs()
    try:
        moved = main_menu.deactivate_main_menu_screen(mods_d, lib_d, active_path=req_path)
        invalidate_tree_cache()
        return jsonify({'success': True, 'movedToLibrary': moved})
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 400


@app.route('/api/main_menu/resolve_conflicts', methods=['POST'])
def api_main_menu_resolve_conflicts():
    data = request.get_json(silent=True) or {}
    keep_path = (data.get('keepPath') or '').strip()
    _, mods_d, lib_d, _ = _mm_get_cfg_and_dirs()
    try:
        moved = main_menu.resolve_conflicts(keep_path, mods_d, lib_d)
        invalidate_tree_cache()
        return jsonify({'success': True, 'movedToLibrary': moved})
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 400


@app.route('/api/main_menu/random', methods=['POST'])
def api_main_menu_random():
    data = request.get_json(silent=True) or {}
    cfg, mods_d, lib_d, fav_set = _mm_get_cfg_and_dirs()
    fav_only = bool(data.get('favOnly', cfg.get('mainMenuAutoRotateFavOnly', False)))
    try:
        chosen = main_menu.activate_random_main_menu_screen(mods_d, lib_d, favorites=fav_set, fav_only=fav_only)
        if not chosen:
            return jsonify({'success': False, 'error': 'В библиотеке нет других главных экранов.'}), 400
        invalidate_tree_cache()
        return jsonify({'success': True, 'chosen': chosen})
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 400


@app.route('/api/main_menu/create', methods=['POST'])
def api_main_menu_create():
    import base64
    data = request.get_json(silent=True) or {}
    _, mods_d, lib_d, _ = _mm_get_cfg_and_dirs()
    g_dir = current_game_dir or load_game_dir()

    img_bytes = None
    media_rel = (data.get('mediaRelPath') or '').strip()
    img_b64 = data.get('imageBase64') or ''
    if media_rel:
        full_m, _, _ = media.resolve_media_relpath(_get_media_dirs(), media_rel)
        if full_m and os.path.isfile(full_m):
            with open(full_m, 'rb') as f:
                img_bytes = f.read()
    elif img_b64:
        if ',' in img_b64:
            img_b64 = img_b64.split(',', 1)[1]
        img_bytes = base64.b64decode(img_b64)

    if not img_bytes:
        return jsonify({'success': False, 'error': 'Изображение не передано.'}), 400

    res_str = (data.get('resolution') or '1920x1080').strip().lower()
    tw, th, _ = main_menu.RESOLUTION_PRESETS.get(res_str, (1920, 1080, '16:9'))

    layout_opts = data.get('layoutOptions') if isinstance(data.get('layoutOptions'), dict) else {}

    try:
        res = main_menu.create_main_menu_screen(
            image_bytes=img_bytes,
            name=(data.get('name') or 'Custom_MainMenu').strip(),
            mods_dir=mods_d,
            lib_dir=lib_d,
            game_dir=g_dir,
            width=tw,
            height=th,
            fit_mode=(data.get('fitMode') or 'cover'),
            zoom=float(data.get('zoom', 1.0)),
            offset_x=float(data.get('offsetX', 0.0)),
            offset_y=float(data.get('offsetY', 0.0)),
            darken=float(data.get('darken', 0.0)),
            left_gradient=float(data.get('leftGradient', 0.25)),
            blur_radius=float(data.get('blurRadius', 0.0)),
            vignette=float(data.get('vignette', 0.0)),
            layout_options=layout_opts,
            install_now=bool(data.get('installNow', False)),
        )
        if res.get('installed'):
            invalidate_tree_cache()
        return jsonify({'success': True, **res})
    except main_menu.MainMenuTemplateNotFoundError as exc:
        return jsonify({'success': False, 'needGameDir': True, 'error': str(exc)}), 400
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 400


@app.route('/api/main_menu/rebuild', methods=['POST'])
def api_main_menu_rebuild():
    data = request.get_json(silent=True) or {}
    req_path = (data.get('path') or '').strip()
    allowed = _mm_resolve_allowed_file(req_path)
    if not allowed:
        return jsonify({'success': False, 'error': 'File not found'}), 404
    g_dir = current_game_dir or load_game_dir()
    new_opts = data.get('layoutOptions') if isinstance(data.get('layoutOptions'), dict) else None
    try:
        res = main_menu.rebuild_main_menu_for_game_update(allowed, game_dir=g_dir, new_options=new_opts)
        invalidate_tree_cache()
        return jsonify({'success': True, **res})
    except main_menu.MainMenuTemplateNotFoundError as exc:
        return jsonify({'success': False, 'needGameDir': True, 'error': str(exc)}), 400
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 400


@app.route('/api/main_menu/edit', methods=['POST'])
def api_main_menu_edit():
    import base64
    data = request.get_json(silent=True) or {}
    req_path = (data.get('path') or '').strip()
    allowed = _mm_resolve_allowed_file(req_path)
    if not allowed:
        return jsonify({'success': False, 'error': 'File not found'}), 404
    g_dir = current_game_dir or load_game_dir()

    new_img_bytes = None
    img_b64 = data.get('imageBase64') or ''
    if img_b64:
        if ',' in img_b64:
            img_b64 = img_b64.split(',', 1)[1]
        new_img_bytes = base64.b64decode(img_b64)

    res_str = (data.get('resolution') or '1920x1080').strip().lower()
    tw, th, _ = main_menu.RESOLUTION_PRESETS.get(res_str, (1920, 1080, '16:9'))
    layout_opts = data.get('layoutOptions') if isinstance(data.get('layoutOptions'), dict) else None

    try:
        old_bn = os.path.basename(allowed).lower()
        res = main_menu.update_main_menu_screen(
            pkg_path=allowed,
            game_dir=g_dir,
            new_name=(data.get('name') or '').strip() or None,
            new_image_bytes=new_img_bytes,
            reencode_bg=bool(data.get('reencodeBg', False)),
            width=tw,
            height=th,
            fit_mode=(data.get('fitMode') or 'cover'),
            zoom=float(data.get('zoom', 1.0)),
            offset_x=float(data.get('offsetX', 0.0)),
            offset_y=float(data.get('offsetY', 0.0)),
            darken=float(data.get('darken', 0.0)),
            left_gradient=float(data.get('leftGradient', 0.0)),
            blur_radius=float(data.get('blurRadius', 0.0)),
            vignette=float(data.get('vignette', 0.0)),
            layout_options=layout_opts,
        )
        new_bn = os.path.basename(res.get('path') or '').lower()
        if new_bn and new_bn != old_bn:
            cfg = load_config()
            favs = {str(x).lower() for x in (cfg.get('mainMenuFavorites') or []) if x}
            if old_bn in favs:
                favs.discard(old_bn)
                favs.add(new_bn)
                save_config(mainMenuFavorites=sorted(list(favs)))
        invalidate_tree_cache()
        return jsonify({'success': True, **res})
    except main_menu.MainMenuTemplateNotFoundError as exc:
        return jsonify({'success': False, 'needGameDir': True, 'error': str(exc)}), 400
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 400


@app.route('/api/main_menu/rename', methods=['POST'])
def api_main_menu_rename():
    data = request.get_json(silent=True) or {}
    req_path = (data.get('path') or '').strip()
    new_name = (data.get('newName') or '').strip()
    allowed = _mm_resolve_allowed_file(req_path)
    if not allowed:
        return jsonify({'success': False, 'error': 'File not found'}), 404
    try:
        old_bn = os.path.basename(allowed).lower()
        new_path = main_menu.rename_main_menu_screen(allowed, new_name)
        new_bn = os.path.basename(new_path).lower()
        cfg = load_config()
        favs = {str(x).lower() for x in (cfg.get('mainMenuFavorites') or []) if x}
        if old_bn in favs:
            favs.discard(old_bn)
            favs.add(new_bn)
            save_config(mainMenuFavorites=sorted(list(favs)))
        invalidate_tree_cache()
        return jsonify({'success': True, 'path': new_path, 'name': os.path.basename(new_path)})
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 400


@app.route('/api/main_menu/delete', methods=['POST'])
def api_main_menu_delete():
    data = request.get_json(silent=True) or {}
    req_path = (data.get('path') or '').strip()
    allowed = _mm_resolve_allowed_file(req_path)
    if not allowed:
        return jsonify({'success': False, 'error': 'File not found'}), 404
    try:
        bn = os.path.basename(allowed).lower()
        ok = main_menu.delete_main_menu_screen_to_trash(allowed)
        cfg = load_config()
        favs = {str(x).lower() for x in (cfg.get('mainMenuFavorites') or []) if x}
        if bn in favs:
            favs.discard(bn)
            save_config(mainMenuFavorites=sorted(list(favs)))
        invalidate_tree_cache()
        return jsonify({'success': ok})
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 500


@app.route('/api/main_menu/reveal', methods=['POST'])
def api_main_menu_reveal():
    data = request.get_json(silent=True) or {}
    req_path = (data.get('path') or '').strip()
    _, mods_d, lib_d, _ = _mm_get_cfg_and_dirs()
    target = None
    if req_path and os.path.isfile(req_path) and _mm_resolve_allowed_file(req_path):
        target = ('file', os.path.normpath(req_path))
    elif req_path and os.path.isdir(req_path):
        if (mods_d and main_menu.is_subpath(req_path, mods_d)) or (lib_d and os.path.isdir(lib_d) and main_menu.is_subpath(req_path, lib_d)):
            target = ('dir', os.path.normpath(req_path))
    if not target:
        return jsonify({'success': False, 'error': 'Path not accessible'}), 404
    try:
        if os.name == 'nt':
            if target[0] == 'file':
                subprocess.Popen(f'explorer.exe /select,"{target[1]}"', shell=True)
            else:
                subprocess.Popen(f'explorer.exe "{target[1]}"', shell=True)
        return jsonify({'success': True})
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 500


# =========================================================
# Игровой каталог модов (CAS / BuildBuy)
# =========================================================

@app.route('/api/catalog/status', methods=['GET'])
def api_catalog_status():
    return jsonify({'success': True, **game_catalog.get_status()})


@app.route('/api/catalog/scan', methods=['POST'])
def api_catalog_scan():
    data = request.get_json(silent=True) or {}
    force = bool(data.get('force', False))
    mods_dir = current_mods_dir or load_mods_dir()
    st = game_catalog.start_scan(mods_dir, force=force)
    return jsonify({'success': True, **st})


@app.route('/api/catalog/cancel', methods=['POST'])
def api_catalog_cancel():
    game_catalog.cancel_scan()
    return jsonify({'success': True})


@app.route('/api/catalog/tree', methods=['GET'])
def api_catalog_tree():
    status_filter = (request.args.get('status') or 'all').strip().lower()
    return jsonify(game_catalog.get_catalog_tree(status=status_filter))


@app.route('/api/catalog/items', methods=['GET'])
def api_catalog_items():
    section = request.args.get('section', 'CAS')
    group_id = (request.args.get('group') or '').strip()
    cat_id = (request.args.get('cat') or '').strip()
    bb_mode = (request.args.get('bb_mode') or 'function').strip().lower()
    search = (request.args.get('q') or '').strip()
    gender = (request.args.get('gender') or 'all').strip()
    age = (request.args.get('age') or 'all').strip()
    outfit = (request.args.get('outfit') or 'all').strip()
    room = (request.args.get('room') or 'all').strip()
    style = (request.args.get('style') or 'all').strip()
    status_filter = (request.args.get('status') or 'all').strip().lower()
    sort_by = (request.args.get('sort') or 'name_asc').strip().lower()
    try:
        offset = int(request.args.get('offset', 0))
    except (TypeError, ValueError):
        offset = 0
    try:
        limit = int(request.args.get('limit', 120))
    except (TypeError, ValueError):
        limit = 120

    res = game_catalog.query_catalog_items(
        section=section,
        group_id=group_id,
        cat_id=cat_id,
        bb_mode=bb_mode,
        search=search,
        gender=gender,
        age=age,
        outfit=outfit,
        room=room,
        style=style,
        status=status_filter,
        sort=sort_by,
        offset=offset,
        limit=limit,
    )
    return jsonify(res)


@app.route('/api/catalog/preload_cache', methods=['POST'])
def api_catalog_preload_cache():
    indexer.notify_user_activity(2.5)
    data = request.get_json(silent=True) or {}
    section = (data.get('section') or 'CAS').strip()
    group_id = (data.get('group') or '').strip()
    cat_id = (data.get('cat') or '').strip()
    bb_mode = (data.get('bb_mode') or 'function').strip().lower()
    search = (data.get('q') or '').strip()
    gender = (data.get('gender') or 'all').strip()
    age = (data.get('age') or 'all').strip()
    outfit = (data.get('outfit') or 'all').strip()
    room = (data.get('room') or 'all').strip()
    style = (data.get('style') or 'all').strip()
    status_filter = (data.get('status') or 'all').strip().lower()
    sort_by = (data.get('sort') or 'name_asc').strip().lower()

    sec_low = section.lower()
    if sec_low == 'all':
        return jsonify({'success': False, 'error': 'Cannot preload root section'}), 400
    is_cas = sec_low not in ('buildbuy', 'bb', 'object')
    if not cat_id:
        return jsonify({'success': False, 'error': 'Cannot preload root section'}), 400
    if is_cas and cat_id in game_catalog.CAS_ROOT_IDS:
        return jsonify({'success': False, 'error': 'Cannot preload top-level CAS category'}), 400

    res = game_catalog.query_catalog_items(
        section=section,
        group_id=group_id,
        cat_id=cat_id,
        bb_mode=bb_mode,
        search=search,
        gender=gender,
        age=age,
        outfit=outfit,
        room=room,
        style=style,
        status=status_filter,
        sort=sort_by,
        offset=0,
        limit=0,
    )
    items = list(res.get('items') or [])
    total = len(items)

    def generate():
        event_queue = queue.Queue()
        cancel_event = threading.Event()

        def _safe_dumps(payload):
            return json.dumps(
                payload,
                ensure_ascii=False,
                default=lambda o: list(o) if isinstance(o, (set, frozenset, tuple)) else str(o),
            )

        def worker():
            try:
                if total == 0:
                    event_queue.put({'type': 'done', 'total': 0, 'percent': 100})
                    return

                from collections import OrderedDict
                from concurrent.futures import ThreadPoolExecutor

                grouped = OrderedDict()
                for it in items:
                    rp = (it.get('relPath') or '').strip()
                    grouped.setdefault(rp, []).append(it)

                progress_lock = threading.Lock()
                processed_count = [0]

                def _process_group(rp, group_items):
                    if cancel_event.is_set():
                        return
                    full = safe_join(rp) if rp else None
                    info = None
                    mtime = 0
                    if full and os.path.isfile(full):
                        try:
                            mtime = os.stat(full).st_mtime
                        except OSError:
                            mtime = 0
                        try:
                            info, _err = _load_info(rp)
                        except Exception:
                            info = None

                    for it in group_items:
                        if cancel_event.is_set():
                            return
                        item_name = it.get('displayName') or it.get('fileName') or ''
                        if info is not None and full:
                            try:
                                _preload_single_catalog_item(info, rp, full, mtime, it)
                            except Exception as e:
                                print(f"[catalog_preload_cache] Error on {rp}: {e}")
                        with progress_lock:
                            processed_count[0] += 1
                            cur = processed_count[0]
                            pct = int(100 * cur / total)
                        event_queue.put({
                            'type': 'progress',
                            'current': cur,
                            'total': total,
                            'percent': pct,
                            'name': item_name,
                        })

                max_workers = min(3, max(1, os.cpu_count() or 2))
                with ThreadPoolExecutor(max_workers=max_workers) as pool:
                    futures = [pool.submit(_process_group, rp, grp) for rp, grp in grouped.items()]
                    for fut in futures:
                        if cancel_event.is_set():
                            break
                        fut.result()

                if not cancel_event.is_set():
                    event_queue.put({
                        'type': 'done',
                        'total': total,
                        'percent': 100,
                    })
            except Exception as exc:
                if not cancel_event.is_set():
                    event_queue.put({'type': 'error', 'error': str(exc)})

        t = threading.Thread(target=worker, daemon=True)
        t.start()

        try:
            while True:
                try:
                    msg = event_queue.get(timeout=0.1)
                    yield _safe_dumps(msg) + '\n'
                    if msg.get('type') in ('done', 'error'):
                        break
                except queue.Empty:
                    if not t.is_alive():
                        if not cancel_event.is_set():
                            yield _safe_dumps({'type': 'error', 'error': 'Кэширование неожиданно прервалось'}) + '\n'
                        break
        finally:
            cancel_event.set()

    return Response(stream_with_context(generate()), mimetype='application/x-ndjson')


if __name__ == '__main__':
    # Инициализация чистого отладочного лога для новой сессии
    _init_debug_log()

    # Read port from environment variable set by Electron (dynamic port allocation)
    try:
        flask_port = int(os.environ.get('FLASK_PORT', 3000))
    except Exception:
        flask_port = 3000

    _write_debug_log(f'[startup] calling app.run() on port {flask_port}\n')
    _write_debug_log(f'[startup] app.static_folder={app.static_folder}\n')
    _write_debug_log(f'[startup] app.root_path={app.root_path}\n\n')

    try:
        import waitress
        try:
            import importlib.metadata as _ilm
            _w_ver = _ilm.version('waitress')
        except Exception:
            _w_ver = getattr(waitress, '__version__', '') or 'unknown'
        _wsgi_label = f'Waitress {_w_ver} (16 threads)'
    except ImportError:
        waitress = None
        _wsgi_label = 'Werkzeug (fallback)'

    print('=' * 54)
    print(' ZS SIMS 4 MOD VIEWER')
    print(' Папка модов: %s' % current_mods_dir)
    print(' http://127.0.0.1:%d' % flask_port)
    print(' WSGI: %s' % _wsgi_label)
    print('=' * 54)

    _write_debug_log(f'[startup] wsgi={_wsgi_label}\n')
    max_port = flask_port if 'FLASK_PORT' in os.environ else flask_port + 50
    while flask_port <= max_port:
        try:
            if waitress is not None:
                waitress.serve(
                    app,
                    host='127.0.0.1',
                    port=flask_port,
                    threads=16,
                    channel_timeout=120,
                    send_bytes=1,
                    ident='SIMS4Viewer',
                )
            else:
                app.run(host='127.0.0.1', port=flask_port, debug=False, threaded=True)
            break
        except OSError as exc:
            if flask_port < max_port:
                flask_port += 1
                print(f'[server] Порт занят ({exc}), пробуем http://127.0.0.1:{flask_port}...')
            else:
                raise

import os
import sys

def get_base_dir():
    """Каталог с исполняемыми и статическими файлами (read-only safe)."""
    env_base = os.environ.get('ZS_BASE_DIR')
    if env_base and os.path.isdir(os.path.join(env_base, 'public')):
        return os.path.abspath(env_base)
    if getattr(sys, 'frozen', False):
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        if os.path.isdir(os.path.join(exe_dir, 'public')):
            return exe_dir
        parent_dir = os.path.dirname(exe_dir)
        if os.path.isdir(os.path.join(parent_dir, 'public')):
            return parent_dir
        return exe_dir
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def get_user_data_dir():
    """Каталог для записи пользовательских данных, настроек и кэша (write safe)."""
    # 1. Явно переданный путь из Electron
    env_dir = os.environ.get('ZS_USER_DATA')
    if env_dir:
        try:
            os.makedirs(env_dir, exist_ok=True)
            test_file = os.path.join(env_dir, '.write_test')
            with open(test_file, 'w') as f:
                f.write('1')
            os.remove(test_file)
            return env_dir
        except Exception:
            pass

    base_dir = get_base_dir()

    # 2. Если запускается локально/портативно вне Program Files и каталог доступен для записи
    if 'program files' not in base_dir.lower():
        try:
            test_file = os.path.join(base_dir, '.write_test')
            with open(test_file, 'w') as f:
                f.write('1')
            os.remove(test_file)
            return base_dir
        except Exception:
            pass

    # 3. Стандартная папка AppData пользователя Windows
    appdata = os.environ.get('APPDATA') or os.environ.get('LOCALAPPDATA') or os.path.expanduser('~')
    user_data_dir = os.path.join(appdata, 'ZS_SIMS4_Viewer')
    os.makedirs(user_data_dir, exist_ok=True)
    return user_data_dir

USER_DATA_DIR = get_user_data_dir()
BASE_DIR = get_base_dir()
_ROOT = BASE_DIR

CACHE_ROOT = os.path.join(USER_DATA_DIR, '.cache')
CACHE_TEX_DIR = os.path.join(CACHE_ROOT, 'tex')
CACHE_THUMB_DIR = os.path.join(CACHE_ROOT, 'thumb')
CACHE_MESH_DIR = os.path.join(CACHE_ROOT, 'mesh')
CONFIG_FILE = os.path.join(USER_DATA_DIR, 'config.json')

# Если в BASE_DIR остался старый config.json (при обновлении), скопируем настройки если в AppData еще нет
try:
    old_config = os.path.join(BASE_DIR, 'config.json')
    if old_config != CONFIG_FILE and os.path.exists(old_config) and not os.path.exists(CONFIG_FILE):
        import shutil
        shutil.copy2(old_config, CONFIG_FILE)
except Exception:
    pass

# Создаем все поддиректории кэша
for d in (CACHE_ROOT, CACHE_TEX_DIR, CACHE_THUMB_DIR, CACHE_MESH_DIR):
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        pass

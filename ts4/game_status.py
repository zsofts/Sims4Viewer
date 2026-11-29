"""
ts4.game_status — Детекция установленной версии The Sims 4 и статуса запущенного процесса игры.
"""

import os
import re
import ctypes
from typing import Dict, Any, Optional

try:
    import psutil
except ImportError:
    psutil = None

GAME_PROCESS_NAMES = {'ts4_x64.exe', 'ts4_dx9_x64.exe', 'ts4.exe', 'ts4_x64_fpb.exe'}


def check_game_process() -> Dict[str, Any]:
    """Проверяет, запущен ли процесс The Sims 4 в системе."""
    if not psutil:
        return {'isRunning': False, 'pid': None, 'exe': None}
    try:
        dead_statuses = {
            getattr(psutil, 'STATUS_STOPPED', 'stopped'),
            getattr(psutil, 'STATUS_ZOMBIE', 'zombie'),
            getattr(psutil, 'STATUS_DEAD', 'dead'),
        }
        for proc in psutil.process_iter(['pid', 'name']):
            try:
                name = (proc.info.get('name') or '').lower()
                if name in GAME_PROCESS_NAMES:
                    # Проверяем, что процесс живой и имеет выполняющиеся потоки,
                    # а не является завершённым процессом-зомби (stopped / 0 threads),
                    # остающимся в таблице процессов Windows из-за незакрытых дескрипторов.
                    try:
                        status = proc.status()
                        if status in dead_statuses:
                            continue
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        pass

                    try:
                        threads = proc.num_threads()
                        if threads <= 0:
                            continue
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        pass

                    return {
                        'isRunning': True,
                        'pid': proc.info.get('pid'),
                        'exe': proc.info.get('name')
                    }
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
    except Exception:
        pass
    return {'isRunning': False, 'pid': None, 'exe': None}


def _get_pe_file_version(filepath: str) -> Optional[str]:
    """Извлекает версию файла из PE-заголовка Windows EXE/DLL через ctypes."""
    if not filepath or not os.path.isfile(filepath):
        return None
    try:
        size = ctypes.windll.version.GetFileVersionInfoSizeW(filepath, None)
        if size == 0:
            return None
        res = ctypes.create_string_buffer(size)
        if not ctypes.windll.version.GetFileVersionInfoW(filepath, 0, size, res):
            return None
        ptr = ctypes.c_void_p()
        u_len = ctypes.c_uint()
        if not ctypes.windll.version.VerQueryValueW(res, '\\', ctypes.byref(ptr), ctypes.byref(u_len)):
            return None
        import struct
        data = ctypes.string_at(ptr, u_len.value)
        vals = struct.unpack_from('<IIII', data)
        ms, ls = vals[2], vals[3]
        return f"{ms >> 16}.{ms & 0xffff}.{ls >> 16}.{ls & 0xffff}"
    except Exception:
        return None


def get_game_version(game_dir: Optional[str] = None, docs_dir: Optional[str] = None) -> Optional[str]:
    """
    Определяет текущую установленную версию The Sims 4:
    1. Из GameVersion.txt в Документах (Electronic Arts/The Sims 4)
    2. Из PE-свойств TS4_x64.exe в Game/Bin
    3. Из Default.ini
    """
    candidates = []
    if docs_dir and os.path.isdir(docs_dir):
        candidates.append(os.path.join(docs_dir, 'GameVersion.txt'))

    # Стандартные пути Документов
    home = os.path.expanduser('~')
    candidates.append(os.path.join(home, 'Documents', 'Electronic Arts', 'The Sims 4', 'GameVersion.txt'))
    candidates.append(os.path.join(home, 'OneDrive', 'Documents', 'Electronic Arts', 'The Sims 4', 'GameVersion.txt'))

    # 1. Поиск по GameVersion.txt
    for c in candidates:
        if os.path.isfile(c):
            try:
                with open(c, 'rb') as f:
                    raw = f.read()
                    # The Sims 4 GameVersion.txt часто имеет 4-байтный бинарный префикс длины
                    decoded = raw.decode('utf-8', errors='ignore')
                    # Извлекаем последовательность цифр с точками (напр. 1.126.73.1030)
                    match = re.search(r'\b\d+\.\d+(?:\.\d+)+\b', decoded)
                    if match:
                        return match.group(0)
                    clean = ''.join(ch for ch in decoded if ch.isdigit() or ch in '.-_').strip()
                    if clean and '.' in clean:
                        return clean
            except Exception:
                pass

    # 2. Поиск по PE EXE в Game/Bin
    if game_dir and os.path.isdir(game_dir):
        bin_dir = os.path.join(game_dir, 'Game', 'Bin')
        for exe_name in ('TS4_x64.exe', 'TS4_DX9_x64.exe', 'TS4.exe'):
            exe_path = os.path.join(bin_dir, exe_name)
            ver = _get_pe_file_version(exe_path)
            if ver:
                return ver

    # 3. Поиск по Default.ini
    if game_dir and os.path.isdir(game_dir):
        default_ini = os.path.join(game_dir, 'Game', 'Bin', 'Default.ini')
        if os.path.isfile(default_ini):
            try:
                with open(default_ini, 'r', encoding='utf-8', errors='ignore') as f:
                    for line in f:
                        if 'gameversion' in line.lower() and '=' in line:
                            val = line.split('=', 1)[1].strip()
                            if val:
                                return val
            except Exception:
                pass

    return None


def get_game_full_status(game_dir: Optional[str] = None, docs_dir: Optional[str] = None) -> Dict[str, Any]:
    """Возвращает агрегированный статус: запущен ли процесс и версия игры."""
    proc = check_game_process()
    ver = get_game_version(game_dir=game_dir, docs_dir=docs_dir)
    return {
        'isRunning': proc.get('isRunning', False),
        'pid': proc.get('pid'),
        'exe': proc.get('exe'),
        'gameVersion': ver,
        'gameDir': game_dir
    }

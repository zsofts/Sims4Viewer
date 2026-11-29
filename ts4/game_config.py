"""
ts4.game_config — Управление конфигурационными файлами The Sims 4:
  - Default.ini (настройки кристалла PlumbBob и игры)
  - Camera.ini (настройки обычной камеры)
  - VideoCamera.ini (настройки свободной кинокамеры)

Обеспечивает:
  1. Автоматическое резервное копирование (.backup) оригинальных файлов игры.
  2. Хранение кастомных настроек и пресетов в профиле пользователя.
  3. Определение сброса файлов после обновления игры EA.
  4. Применение кастомных настроек в один клик.
"""

import os
import re
import shutil
import hashlib
from typing import Dict, Any, Optional, Tuple

from ts4.paths import USER_DATA_DIR

CONFIG_DIR = os.path.join(USER_DATA_DIR, 'game_configs')
os.makedirs(CONFIG_DIR, exist_ok=True)

CONFIG_TYPES = ('plumbob', 'camera', 'videocamera')

CONFIG_INFO = {
    'plumbob': {
        'name': 'Plumbbob (Default.ini)',
        'subpath': os.path.join('Game', 'Bin', 'Default.ini'),
        'custom_filename': 'custom_Default.ini',
        'default_backup_filename': 'original_Default.ini'
    },
    'camera': {
        'name': 'Camera (Camera.ini)',
        'subpath': os.path.join('Game', 'Bin', 'res', 'Camera.ini'),
        'custom_filename': 'custom_Camera.ini',
        'default_backup_filename': 'original_Camera.ini'
    },
    'videocamera': {
        'name': 'VideoCamera (VideoCamera.ini)',
        'subpath': os.path.join('Game', 'Bin', 'res', 'VideoCamera.ini'),
        'custom_filename': 'custom_VideoCamera.ini',
        'default_backup_filename': 'original_VideoCamera.ini'
    }
}

# Стандартные секции PlumbBob по умолчанию от EA
EA_DEFAULT_PLUMBBOB = {
    'playeractivecolor': '0.43, 0.78, 0.12, 1.00',
    'motivestatered': '1.00, 0.00, 0.00, 1.00',
    'motivestateorange': '1.00, 0.50, 0.00, 1.00',
    'motivestateyellow': '1.00, 1.00, 0.00, 1.00',
    'socialgroup': '1.00, 1.00, 1.00, 0.50',
    'club': '1.00, 1.00, 1.00, 1.00',
    'npcclub': '1.00, 1.00, 1.00, 0.50',
    'ensemble': '1.00, 1.00, 1.00, 1.00'
}


def _norm_content(text: str) -> str:
    """Нормализует переносы строк и завершающие пробелы для сравнения хэшей."""
    if not text:
        return ""
    lines = [line.rstrip() for line in text.replace('\r\n', '\n').split('\n')]
    return '\n'.join(lines).strip()


def _file_hash(path: str) -> str:
    """Вычисляет MD5-хэш нормализованного содержимого текстового файла."""
    if not path or not os.path.isfile(path):
        return ""
    try:
        with open(path, 'r', encoding='utf-8', errors='ignore') as f:
            content = _norm_content(f.read())
        return hashlib.md5(content.encode('utf-8')).hexdigest()
    except Exception:
        return ""


def get_target_game_path(game_dir: str, config_type: str) -> Optional[str]:
    """Возвращает путь к соответствующему файлу конфигурации в папке игры."""
    if not game_dir or not os.path.isdir(game_dir) or config_type not in CONFIG_INFO:
        return None
    try:
        from server import resolve_game_root
        root = resolve_game_root(game_dir) or game_dir
    except Exception:
        root = game_dir
    return os.path.join(root, CONFIG_INFO[config_type]['subpath'])


def get_backup_path(game_target_path: str) -> str:
    """Возвращает путь к бэкапу (.backup) в той же папке игры."""
    return game_target_path + '.backup'


def get_custom_stored_path(config_type: str) -> str:
    """Возвращает путь к сохранённому пользовательскому файлу настроек в хранилище программы."""
    return os.path.join(CONFIG_DIR, CONFIG_INFO[config_type]['custom_filename'])


def get_original_stored_path(config_type: str) -> str:
    """Возвращает путь к эталонному чистому оригиналу EA в хранилище программы."""
    return os.path.join(CONFIG_DIR, CONFIG_INFO[config_type]['default_backup_filename'])


def parse_plumbob_ini(content: str) -> Dict[str, str]:
    """Извлекает значения цветов из секции [PlumbBob]."""
    res = dict(EA_DEFAULT_PLUMBBOB)
    in_section = False
    for line in content.splitlines():
        line_clean = line.strip()
        if line_clean.startswith('[') and line_clean.endswith(']'):
            in_section = bool(line_clean.lower() == '[plumbbob]')
            continue
        if in_section and '=' in line_clean:
            key, val = line_clean.split('=', 1)
            key = key.strip().lower()
            val_clean = val.split('#')[0].strip()
            if key in res and val_clean:
                res[key] = val_clean
    return res


def update_plumbob_ini(content: str, colors: Dict[str, str]) -> str:
    """Обновляет секцию [PlumbBob] в тексте Default.ini, сохраняя все остальные секции."""
    lines = content.splitlines()
    new_lines = []
    in_section = False
    found_section = False
    keys_written = set()

    for line in lines:
        line_clean = line.strip()
        if line_clean.startswith('[') and line_clean.endswith(']'):
            if in_section:
                # Дописываем пропущенные ключи секции перед началом следующей
                for k, v in colors.items():
                    if k.lower() not in keys_written:
                        new_lines.append(f"{k} = {v}")
                in_section = False
            if line_clean.lower() == '[plumbbob]':
                in_section = True
                found_section = True
                new_lines.append(line)
                continue
        if in_section:
            if '=' in line_clean:
                key, _ = line_clean.split('=', 1)
                key_l = key.strip().lower()
                if key_l in colors:
                    new_lines.append(f"{key.strip()} = {colors[key_l]}")
                    keys_written.add(key_l)
                    continue
            new_lines.append(line)
        else:
            new_lines.append(line)

    if in_section:
        for k, v in colors.items():
            if k.lower() not in keys_written:
                new_lines.append(f"{k} = {v}")

    if not found_section:
        # Если секции [PlumbBob] не было, добавляем её в конец
        new_lines.append("\n[PlumbBob]")
        for k, v in colors.items():
            new_lines.append(f"{k} = {v}")

    return '\n'.join(new_lines) + '\n'


def get_installed_exe_version(game_dir: str) -> Optional[str]:
    """Извлекает версию файла TS4_x64.exe или других исполняемых файлов игры."""
    if not game_dir or not os.path.isdir(game_dir):
        return None
    try:
        from server import resolve_game_root
        root = resolve_game_root(game_dir) or game_dir
    except Exception:
        root = game_dir

    from ts4.game_status import get_game_version, _get_pe_file_version
    bin_dir = os.path.join(root, 'Game', 'Bin')
    for exe_name in ('TS4_x64.exe', 'TS4_DX9_x64.exe', 'TS4.exe'):
        exe_path = os.path.join(bin_dir, exe_name)
        ver = _get_pe_file_version(exe_path)
        if ver:
            return ver
    return get_game_version(root)


def ensure_correct_game_version(content: str, game_ver: str) -> str:
    """
    Проверяет и актуализирует строку gameversion = <game_ver> в секции [Version] текста Default.ini.
    Все остальные строки и секции остаются неизменными.
    """
    if not game_ver or not content:
        return content

    lines = content.splitlines()
    new_lines = []
    in_version = False
    version_found = False
    gameversion_updated = False

    for line in lines:
        line_clean = line.strip()
        if line_clean.startswith('[') and line_clean.endswith(']'):
            if in_version and not gameversion_updated:
                new_lines.append(f"gameversion = {game_ver}")
                gameversion_updated = True
            in_version = bool(line_clean.lower() == '[version]')
            if in_version:
                version_found = True
            new_lines.append(line)
            continue
        if in_version and '=' in line_clean:
            k, _ = line_clean.split('=', 1)
            if k.strip().lower() == 'gameversion':
                new_lines.append(f"gameversion = {game_ver}")
                gameversion_updated = True
                continue
        new_lines.append(line)

    if in_version and not gameversion_updated:
        new_lines.append(f"gameversion = {game_ver}")
        gameversion_updated = True

    if not version_found:
        new_lines.append("\n[Version]")
        new_lines.append(f"gameversion = {game_ver}")

    return '\n'.join(new_lines) + '\n'


def check_and_repair_game_version(target_path: str, game_dir: str) -> bool:
    """
    Проверяет файл Default.ini в папке игры на соответствие версии с установленным TS4_x64.exe.
    Если обнаружено расхождение версий (из-за некорректной замены файла или обновления игры),
    исправляет строку gameversion в [Version], сохраняя всю структуру файла.
    Также исправляет бэкап .backup, если он был создан с устаревшей версией.
    """
    if not target_path or not os.path.isfile(target_path):
        return False
    real_ver = get_installed_exe_version(game_dir)
    if not real_ver:
        return False

    repaired = False
    try:
        with open(target_path, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read()

        current_ver = None
        for line in content.splitlines():
            if 'gameversion' in line.lower() and '=' in line:
                current_ver = line.split('=', 1)[1].strip()
                break

        if current_ver != real_ver:
            fixed_content = ensure_correct_game_version(content, real_ver)
            with open(target_path, 'w', encoding='utf-8') as f:
                f.write(fixed_content)
            repaired = True

        backup_path = get_backup_path(target_path)
        if os.path.isfile(backup_path):
            try:
                with open(backup_path, 'r', encoding='utf-8', errors='ignore') as bf:
                    b_content = bf.read()
                b_ver = None
                for line in b_content.splitlines():
                    if 'gameversion' in line.lower() and '=' in line:
                        b_ver = line.split('=', 1)[1].strip()
                        break
                if b_ver != real_ver:
                    b_fixed = ensure_correct_game_version(b_content, real_ver)
                    with open(backup_path, 'w', encoding='utf-8') as bf:
                        bf.write(b_fixed)
            except Exception:
                pass
    except Exception:
        pass
    return repaired


def parse_camera_ini(content: str) -> Dict[str, Any]:
    """Извлекает ключевые числовые настройки камеры из Camera.ini."""
    keys = (
        'KeyboardMoveSpeed', 'KeyboardPitchSpeed', 'KeyboardYawSpeed',
        'KeyboardZoomInSpeed', 'KeyboardZoomOutSpeed',
        'MouseMoveSpeed', 'MousePitchSpeed', 'MouseYawSpeed',
        'MouseZoomInSpeed', 'MouseZoomOutSpeed',
        'UIMoveSpeed', 'UIZoomInSpeed',
        'TranslationDecay', 'RotationDecay', 'ZoomDecay', 'TranslationVelocityScale'
    )
    result = {}
    for line in content.splitlines():
        line_clean = line.strip()
        if '=' in line_clean and not line_clean.startswith('#'):
            k, v = line_clean.split('=', 1)
            k = k.strip()
            v_val = v.split('#')[0].strip()
            for target_k in keys:
                if k.lower() == target_k.lower():
                    try:
                        result[target_k] = float(v_val) if '.' in v_val else int(v_val)
                    except ValueError:
                        result[target_k] = v_val
    return result


def update_camera_ini(content: str, updates: Dict[str, Any]) -> str:
    """Обновляет числовые параметры в Camera.ini, сохраняя структуру файла."""
    lines = content.splitlines()
    new_lines = []
    upd_lower = {k.lower(): (k, v) for k, v in updates.items()}
    keys_written = set()

    for line in lines:
        line_clean = line.strip()
        if '=' in line_clean and not line_clean.startswith('#'):
            k, v = line_clean.split('=', 1)
            k_clean = k.strip()
            if k_clean.lower() in upd_lower:
                orig_k, val = upd_lower[k_clean.lower()]
                comment = ""
                if '#' in v:
                    comment = "    #" + v.split('#', 1)[1]
                new_lines.append(f"{k_clean} = {val}{comment}")
                keys_written.add(k_clean.lower())
                continue
        new_lines.append(line)

    return '\n'.join(new_lines) + '\n'


def parse_videocamera_ini(content: str) -> Dict[str, Any]:
    """Извлекает параметры кинокамеры из VideoCamera.ini."""
    keys = (
        'Move', 'MaxMoveSpeed', 'MoveVertical', 'MaxVerticalMoveSpeed',
        'Zoom', 'Pitch', 'Yaw', 'Roll', 'FastModifier',
        'MinPosHeight', 'MinPitch', 'MaxPitch', 'MinRoll', 'MaxRoll'
    )
    result = {}
    for line in content.splitlines():
        line_clean = line.strip()
        if '=' in line_clean and not line_clean.startswith('#'):
            k, v = line_clean.split('=', 1)
            k = k.strip()
            v_val = v.split('#')[0].strip()
            for target_k in keys:
                if k.lower() == target_k.lower():
                    try:
                        result[target_k] = float(v_val) if '.' in v_val else int(v_val)
                    except ValueError:
                        result[target_k] = v_val
    return result


def update_videocamera_ini(content: str, updates: Dict[str, Any]) -> str:
    """Обновляет параметры в VideoCamera.ini, сохраняя структуру."""
    lines = content.splitlines()
    new_lines = []
    upd_lower = {k.lower(): (k, v) for k, v in updates.items()}

    for line in lines:
        line_clean = line.strip()
        if '=' in line_clean and not line_clean.startswith('#'):
            k, v = line_clean.split('=', 1)
            k_clean = k.strip()
            if k_clean.lower() in upd_lower:
                orig_k, val = upd_lower[k_clean.lower()]
                comment = ""
                if '#' in v:
                    comment = "    #" + v.split('#', 1)[1]
                new_lines.append(f"{k_clean} = {val}{comment}")
                continue
        new_lines.append(line)

    return '\n'.join(new_lines) + '\n'


# --- Получение комплексного статуса конфигураций ---

def get_all_configs_status(game_dir: str) -> Dict[str, Any]:
    """
    Возвращает статус готовности, существования, бэкапов и признак обновления игры
    для всех трёх файлов (Plumbob, Camera, VideoCamera).
    """
    from server import resolve_game_root
    game_root = resolve_game_root(game_dir) if game_dir else None
    has_valid_game_dir = bool(game_root and os.path.isdir(game_root))

    configs_status = {}
    any_update_detected = False

    for ctype in CONFIG_TYPES:
        target_path = get_target_game_path(game_dir, ctype) if has_valid_game_dir else None
        target_exists = bool(target_path and os.path.isfile(target_path))
        backup_path = get_backup_path(target_path) if target_path else None
        has_backup = bool(backup_path and os.path.isfile(backup_path))

        custom_path = get_custom_stored_path(ctype)
        has_custom = os.path.isfile(custom_path)

        orig_stored = get_original_stored_path(ctype)
        has_orig_stored = os.path.isfile(orig_stored)

        # Для plumbob: проверяем и при необходимости восстанавливаем корректную версию gameversion в Default.ini
        if ctype == 'plumbob' and target_exists:
            check_and_repair_game_version(target_path, game_dir)

        # Вычисляем хэши
        game_hash = _file_hash(target_path) if target_exists else ""
        custom_hash = _file_hash(custom_path) if has_custom else ""
        backup_hash = _file_hash(backup_path) if has_backup else ""

        if ctype == 'plumbob':
            # Для кристалла PlumbBob сравниваем ТОЛЬКО цвета секции [PlumbBob],
            # а не весь файл Default.ini целиком, чтобы не ломать версионирование игры
            if target_exists and has_custom:
                try:
                    with open(target_path, 'r', encoding='utf-8', errors='ignore') as f:
                        g_text = f.read()
                    with open(custom_path, 'r', encoding='utf-8', errors='ignore') as f:
                        c_text = f.read()
                    g_plumbob = parse_plumbob_ini(g_text)
                    c_plumbob = parse_plumbob_ini(c_text)
                    is_custom_applied = bool(g_plumbob and g_plumbob == c_plumbob)
                except Exception:
                    is_custom_applied = False
            else:
                is_custom_applied = False
            game_update_detected = bool(target_exists and has_custom and not is_custom_applied)
        else:
            is_custom_applied = bool(target_exists and has_custom and game_hash and game_hash == custom_hash)
            game_update_detected = bool(target_exists and has_custom and not is_custom_applied)

        if game_update_detected:
            any_update_detected = True

        configs_status[ctype] = {
            'type': ctype,
            'name': CONFIG_INFO[ctype]['name'],
            'targetPath': target_path or '',
            'targetExists': target_exists,
            'hasBackup': has_backup,
            'backupPath': backup_path or '',
            'hasCustom': has_custom,
            'isCustomApplied': is_custom_applied,
            'gameUpdateDetected': game_update_detected,
            'gameHash': game_hash,
            'customHash': custom_hash
        }

    return {
        'hasValidGameDir': has_valid_game_dir,
        'gameDir': game_root or game_dir or '',
        'configs': configs_status,
        'anyUpdateDetected': any_update_detected
    }


def get_config_details(game_dir: str, config_type: str) -> Dict[str, Any]:
    """Загружает содержимое файла игры, кастомного файла, бэкапа и распарсенные параметры."""
    if config_type not in CONFIG_INFO:
        return {'error': 'Неверный тип конфигурации'}

    target_path = get_target_game_path(game_dir, config_type)
    target_exists = bool(target_path and os.path.isfile(target_path))
    backup_path = get_backup_path(target_path) if target_path else None
    has_backup = bool(backup_path and os.path.isfile(backup_path))
    custom_path = get_custom_stored_path(config_type)
    has_custom = os.path.isfile(custom_path)

    # Для PlumbBob предварительно проверяем и чиним gameversion в файле игры
    if config_type == 'plumbob' and target_exists:
        check_and_repair_game_version(target_path, game_dir)

    game_content = ""
    if target_exists:
        try:
            with open(target_path, 'r', encoding='utf-8', errors='ignore') as f:
                game_content = f.read()
        except Exception:
            pass

    custom_content = ""
    if has_custom:
        try:
            with open(custom_path, 'r', encoding='utf-8', errors='ignore') as f:
                custom_content = f.read()
        except Exception:
            pass
    elif target_exists and game_content:
        # Если кастомного файла еще нет в хранилище, берем текущий игровой файл как базу
        custom_content = game_content

    # Сохраняем эталонный исходник игры, если его еще нет
    orig_stored = get_original_stored_path(config_type)
    if not os.path.isfile(orig_stored) and game_content:
        try:
            with open(orig_stored, 'w', encoding='utf-8') as f:
                f.write(game_content)
        except Exception:
            pass

    # Разбираем параметры в зависимости от типа
    active_content = custom_content or game_content
    parsed_params = {}
    if config_type == 'plumbob':
        parsed_params = parse_plumbob_ini(active_content)
    elif config_type == 'camera':
        parsed_params = parse_camera_ini(active_content)
    elif config_type == 'videocamera':
        parsed_params = parse_videocamera_ini(active_content)

    game_hash = hashlib.md5(_norm_content(game_content).encode('utf-8')).hexdigest() if game_content else ""
    custom_hash = hashlib.md5(_norm_content(custom_content).encode('utf-8')).hexdigest() if custom_content else ""

    if config_type == 'plumbob':
        g_plumbob = parse_plumbob_ini(game_content) if game_content else {}
        c_plumbob = parse_plumbob_ini(custom_content) if custom_content else {}
        is_applied = bool(target_exists and has_custom and g_plumbob and g_plumbob == c_plumbob)
    else:
        is_applied = bool(target_exists and has_custom and game_hash and game_hash == custom_hash)

    return {
        'type': config_type,
        'targetPath': target_path or '',
        'targetExists': target_exists,
        'hasBackup': has_backup,
        'hasCustom': has_custom,
        'isApplied': is_applied,
        'gameContent': game_content,
        'customContent': custom_content,
        'parsedParams': parsed_params
    }


def save_custom_config(config_type: str, content: str, parsed_params: Optional[dict] = None) -> bool:
    """Сохраняет кастомный шаблон конфигурации в хранилище программы."""
    if config_type not in CONFIG_INFO:
        return False
    custom_path = get_custom_stored_path(config_type)
    try:
        if parsed_params and content:
            # Синхронизируем переданные визуальные параметры с текстом
            if config_type == 'plumbob':
                content = update_plumbob_ini(content, parsed_params)
            elif config_type == 'camera':
                content = update_camera_ini(content, parsed_params)
            elif config_type == 'videocamera':
                content = update_videocamera_ini(content, parsed_params)

        with open(custom_path, 'w', encoding='utf-8') as f:
            f.write(content)
        return True
    except Exception:
        return False


def apply_config_to_game(game_dir: str, config_type: str, custom_content: Optional[str] = None) -> Tuple[bool, str]:
    """
    Применяет настройки к файлу игры:
    1. Создает .backup, если он еще не существует.
    2. Для PlumbBob: модифицирует СТРОГО секцию [PlumbBob], сохраняя [Version], [Config]
       и остальные секции игры нетронутыми.
    3. Гарантирует корректность gameversion, предотвращая ошибку несовместимости версий при запуске.
    """
    target_path = get_target_game_path(game_dir, config_type)
    if not target_path:
        return False, "Папка игры не найдена. Укажите верный путь к The Sims 4 в настройках программы."

    # Содержимое для записи
    if custom_content is None:
        custom_path = get_custom_stored_path(config_type)
        if not os.path.isfile(custom_path):
            return False, "Кастомный конфиг еще не сохранен."
        try:
            with open(custom_path, 'r', encoding='utf-8', errors='ignore') as f:
                custom_content = f.read()
        except Exception as e:
            return False, f"Ошибка чтения кастомного конфига: {e}"

    try:
        os.makedirs(os.path.dirname(target_path), exist_ok=True)
        backup_path = get_backup_path(target_path)

        # 1. Если оригинальный файл игры существует, но бэкапа еще нет — создаем .backup
        if os.path.isfile(target_path) and not os.path.isfile(backup_path):
            shutil.copy2(target_path, backup_path)

        if config_type == 'plumbob':
            # Извлекаем параметры ТОЛЬКО секции [PlumbBob]
            colors = parse_plumbob_ini(custom_content)

            # Сохраняем пользовательский конфиг в хранилище программы
            custom_path = get_custom_stored_path('plumbob')
            c_base = custom_content
            if os.path.isfile(custom_path):
                try:
                    with open(custom_path, 'r', encoding='utf-8', errors='ignore') as cf:
                        c_base = cf.read()
                except Exception:
                    c_base = custom_content
            with open(custom_path, 'w', encoding='utf-8') as cf:
                cf.write(update_plumbob_ini(c_base, colors))

            # Читаем текущий файл игры Default.ini
            if os.path.isfile(target_path):
                with open(target_path, 'r', encoding='utf-8', errors='ignore') as f:
                    game_file_content = f.read()
            else:
                orig_stored = get_original_stored_path('plumbob')
                if os.path.isfile(orig_stored):
                    with open(orig_stored, 'r', encoding='utf-8', errors='ignore') as f:
                        game_file_content = f.read()
                else:
                    game_file_content = custom_content

            # Меняем СТРОГО секцию [PlumbBob], не трогая [Version], [Config], [GameplayKeys] и прочие!
            merged_content = update_plumbob_ini(game_file_content, colors)

            # Гарантируем корректность gameversion в [Version], совпадающую с TS4_x64.exe
            real_ver = get_installed_exe_version(game_dir)
            if real_ver:
                merged_content = ensure_correct_game_version(merged_content, real_ver)

            with open(target_path, 'w', encoding='utf-8') as f:
                f.write(merged_content)

            # Также исправляем бэкап, если в нем была устаревшая версия
            if os.path.isfile(backup_path) and real_ver:
                try:
                    with open(backup_path, 'r', encoding='utf-8', errors='ignore') as bf:
                        b_text = bf.read()
                    b_fixed = ensure_correct_game_version(b_text, real_ver)
                    if b_fixed != b_text:
                        with open(backup_path, 'w', encoding='utf-8') as bf:
                            bf.write(b_fixed)
                except Exception:
                    pass

            return True, "Секция [PlumbBob] успешно обновлена в Default.ini (версия игры и остальные секции сохранены)!"
        else:
            # Для Camera.ini и VideoCamera.ini
            custom_path = get_custom_stored_path(config_type)
            with open(custom_path, 'w', encoding='utf-8') as f:
                f.write(custom_content)

            with open(target_path, 'w', encoding='utf-8') as f:
                f.write(custom_content)

            return True, f"Конфиг {CONFIG_INFO[config_type]['name']} успешно применён в игру!"
    except PermissionError:
        return False, "Нет прав на запись в папку игры (Game\\Bin). Запустите программу от имени Администратора."
    except Exception as e:
        return False, f"Ошибка записи: {e}"


def apply_all_configs_to_game(game_dir: str) -> Dict[str, Any]:
    """Применяет все сохраненные пользовательские конфиги в игру в один клик."""
    results = {}
    all_success = True
    for ctype in CONFIG_TYPES:
        custom_path = get_custom_stored_path(ctype)
        if os.path.isfile(custom_path):
            ok, msg = apply_config_to_game(game_dir, ctype)
            results[ctype] = {'success': ok, 'message': msg}
            if not ok:
                all_success = False
        else:
            results[ctype] = {'success': False, 'message': 'Кастомный конфиг еще не настроен'}

    return {
        'success': all_success,
        'results': results,
        'status': get_all_configs_status(game_dir)
    }


def restore_backup(game_dir: str, config_type: str) -> Tuple[bool, str]:
    """Восстанавливает оригинальный файл игры из .backup."""
    target_path = get_target_game_path(game_dir, config_type)
    if not target_path:
        return False, "Папка игры не найдена."
    backup_path = get_backup_path(target_path)
    if not os.path.isfile(backup_path):
        return False, "Файл резервной копии (.backup) не найден."

    try:
        shutil.copy2(backup_path, target_path)
        if config_type == 'plumbob':
            check_and_repair_game_version(target_path, game_dir)
        return True, "Оригинальный файл успешно восстановлен из .backup!"
    except Exception as e:
        return False, f"Ошибка восстановления: {e}"

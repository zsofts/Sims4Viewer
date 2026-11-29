"""Менеджер поиска миниатюр в localthumbcache.package The Sims 4.

Игра The Sims 4 генерирует миниатюры для CAS-вещей и объектов режима покупки/строительства
и сохраняет их в localthumbcache.package.
Ключом поиска служит Instance ID соответствующего ресурса (CASP, COBJ, OBJD).
"""

import os
import threading
from ts4 import enums, modinfo
from ts4.paths import CONFIG_FILE
from ts4.dbpf import open_package, Package

_MANAGER = None
_LOCK = threading.Lock()


class LocalThumbCacheManager:
    """Кэш и быстрый индекс записей localthumbcache.package."""

    def __init__(self):
        self._path = None
        self._mtime = 0
        self._size = 0
        self._pkg = None
        self._index = {}  # instance (int) -> list of DBPFEntry
        self._lock = threading.Lock()

    def resolve_path(self, mods_dir=None, must_exist=True):
        """Определяет путь к localthumbcache.package."""
        # 1. Из config.json
        if os.path.isfile(CONFIG_FILE):
            try:
                import json
                with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                    cfg = json.load(f)
                    custom = cfg.get('localthumbcachePath')
                    if custom and (not must_exist or os.path.isfile(custom)):
                        return os.path.normpath(custom)
            except Exception:
                pass

        # 2. Рядом с папкой Mods (родительская папка The Sims 4)
        if mods_dir:
            candidate = os.path.join(os.path.dirname(os.path.normpath(mods_dir)), 'localthumbcache.package')
            if not must_exist or os.path.isfile(candidate):
                return candidate

        # 3. Стандартный путь в Documents/Electronic Arts/The Sims 4
        std_docs = os.path.join(
            os.path.expanduser('~'), 'Documents', 'Electronic Arts', 'The Sims 4', 'localthumbcache.package'
        )
        if not must_exist or os.path.isfile(std_docs):
            return std_docs

        return None

    def _ensure_loaded(self, mods_dir=None):
        """Загружает или обновляет индекс при изменении файла."""
        path = self.resolve_path(mods_dir)
        if not path or not os.path.isfile(path):
            self._pkg = None
            self._index = {}
            self._path = None
            self._mtime = 0
            self._size = 0
            return False

        try:
            st = os.stat(path)
            mtime = st.st_mtime
            size = st.st_size
        except OSError:
            return False

        # Если файл тот же и не менялся — используем текущий индекс
        if self._pkg is not None and self._path == path and self._mtime == mtime and self._size == size:
            return True

        with self._lock:
            # Двойная проверка под локом
            if self._pkg is not None and self._path == path and self._mtime == mtime and self._size == size:
                return True

            try:
                pkg = open_package(path)
                if not pkg:
                    return False

                new_index = {}
                for entry in pkg.entries:
                    if entry.type in enums.THUMBNAIL_TYPES:
                        new_index.setdefault(entry.instance, []).append(entry)

                # Сортируем записи каждого instance по размеру (наибольшее превью первым)
                for inst, entries in new_index.items():
                    entries.sort(key=lambda e: e.memsize, reverse=True)

                self._pkg = pkg
                self._index = new_index
                self._path = path
                self._mtime = mtime
                self._size = size
                return True
            except Exception:
                return False

    def find_thumbnail_entry(self, instances, mods_dir=None):
        """Ищет наилучшую запись миниатюры для одного или нескольких instance ID.
        
        instances: int или iterable of int
        Возвращает: (entry, pkg) или (None, None)
        """
        if not self._ensure_loaded(mods_dir):
            return None, None

        if isinstance(instances, int):
            inst_list = (instances,)
        else:
            inst_list = instances

        best_entry = None

        with self._lock:
            index = self._index
            pkg = self._pkg
            if not index or not pkg:
                return None, None

            for inst in inst_list:
                if not inst:
                    continue

                # 1. Прямой поиск instance
                entries = index.get(inst)
                # 2. Если не найден, пробуем 64-bit swapped (на случай альтернативного порядка байт)
                if not entries:
                    swapped = ((inst & 0xFFFFFFFF) << 32) | (inst >> 32)
                    entries = index.get(swapped)
                # 3. 32-битный срез
                if not entries:
                    low32 = inst & 0xFFFFFFFF
                    if low32 != inst:
                        entries = index.get(low32)

                if entries:
                    cand = entries[0]
                    if best_entry is None or cand.memsize > best_entry.memsize:
                        best_entry = cand

            if best_entry is not None:
                return best_entry, pkg

        return None, None

    def get_thumbnail_data(self, instances, mods_dir=None):
        """Находит и декодирует миниатюру для указанных instances.
        
        Возвращает: (img_bytes, mime_type) или (None, None)
        """
        entry, pkg = self.find_thumbnail_entry(instances, mods_dir)
        if not entry or not pkg:
            return None, None

        try:
            raw_data = pkg.read(entry)
            if not raw_data:
                return None, None
            return modinfo.thumbnail_bytes_from_data(raw_data)
        except Exception:
            return None, None

    def get_thumbnail_raw(self, instances, mods_dir=None):
        """Находит и возвращает сырые байты ресурса миниатюры (для воркеров декодирования).
        
        Возвращает: raw_data (bytes) или None
        """
        entry, pkg = self.find_thumbnail_entry(instances, mods_dir)
        if not entry or not pkg:
            return None
        try:
            return pkg.read(entry)
        except Exception:
            return None

    def has_any_thumbnail(self, instances, mods_dir=None):
        """Быстро проверяет, есть ли миниатюра для хотя бы одного из instances."""
        if not self._ensure_loaded(mods_dir):
            return False

        if isinstance(instances, int):
            inst_list = (instances,)
        else:
            inst_list = instances

        with self._lock:
            index = self._index
            for inst in inst_list:
                if inst in index:
                    return True
                swapped = ((inst & 0xFFFFFFFF) << 32) | (inst >> 32)
                if swapped in index:
                    return True
        return False

    def clear_cache(self):
        """Сбрасывает внутренний индекс и ссылки на файл."""
        with self._lock:
            self._pkg = None
            self._index = {}
            self._path = None
            self._mtime = 0
            self._size = 0

    def delete_file(self, mods_dir=None):
        """Удаляет файл localthumbcache.package с диска и сбрасывает кэш."""
        path = self.resolve_path(mods_dir)
        self.clear_cache()
        if not path or not os.path.isfile(path):
            return False, "File not found"
        try:
            os.remove(path)
            return True, path
        except Exception as e:
            return False, str(e)

    def get_info(self, mods_dir=None):
        """Возвращает информацию о файле localthumbcache.package."""
        path = self.resolve_path(mods_dir, must_exist=True)
        if not path or not os.path.isfile(path):
            expected = self.resolve_path(mods_dir, must_exist=False) or ''
            return {
                'exists': False,
                'path': expected,
                'sizeBytes': 0,
                'sizeFormatted': '0 B',
                'entryCount': 0
            }
        try:
            st = os.stat(path)
            size_bytes = st.st_size
            if size_bytes < 1024:
                size_str = f"{size_bytes} B"
            elif size_bytes < 1024 * 1024:
                size_str = f"{size_bytes / 1024:.1f} KB"
            elif size_bytes < 1024 * 1024 * 1024:
                size_str = f"{size_bytes / (1024 * 1024):.1f} MB"
            else:
                size_str = f"{size_bytes / (1024 * 1024 * 1024):.2f} GB"

            self._ensure_loaded(mods_dir)
            with self._lock:
                entry_count = len(self._index) if self._index else 0

            return {
                'exists': True,
                'path': path,
                'sizeBytes': size_bytes,
                'sizeFormatted': size_str,
                'mtime': st.st_mtime,
                'entryCount': entry_count
            }
        except Exception as e:
            return {
                'exists': False,
                'path': path or '',
                'sizeBytes': 0,
                'sizeFormatted': '0 B',
                'entryCount': 0,
                'error': str(e)
            }


def get_localthumbcache_manager():
    """Возвращает глобальный синглтон LocalThumbCacheManager."""
    global _MANAGER
    if _MANAGER is None:
        with _LOCK:
            if _MANAGER is None:
                _MANAGER = LocalThumbCacheManager()
    return _MANAGER


def find_game_thumbnail(instances, mods_dir=None):
    """Удобная функция для быстрого поиска и извлечения превью из кэша игры."""
    return get_localthumbcache_manager().get_thumbnail_data(instances, mods_dir)


def find_game_thumbnail_raw(instances, mods_dir=None):
    """Удобная функция для получения сырых байт превью из кэша игры."""
    return get_localthumbcache_manager().get_thumbnail_raw(instances, mods_dir)


def get_localthumbcache_info(mods_dir=None):
    """Возвращает информацию о файле localthumbcache.package."""
    return get_localthumbcache_manager().get_info(mods_dir)


def delete_localthumbcache_file(mods_dir=None):
    """Удаляет файл localthumbcache.package."""
    return get_localthumbcache_manager().delete_file(mods_dir)

"""Индексы ресурсов вне открытого пакета.

Мод часто объявляет меш в CASP, но сам GEOM лежит в другом файле:
в паках установленной игры или в моде-зависимости. Модуль строит два индекса
('game' и 'mods') и достаёт ресурс по TGI-ключу.

Кэш: JSON со списком пакетов + numpy-массив, отсортированный по (type, instance)
для двоичного поиска.
"""

import json
import os
import threading

import numpy as np

from . import enums
from .dbpf import ResourceKey, decompress, open_package
from ts4.paths import CACHE_ROOT as CACHE_DIR
FORMAT_VERSION = 4
INDEX_NAMES = ('game', 'mods', 'mods_default')

# Индексируем то, что нужно для предпросмотра CAS, проверки зависимостей и поиска дефолтных замен.
WANTED_TYPES = frozenset(
    (
        enums.T_GEOM, enums.T_MODL, enums.T_MLOD, enums.T_RMAP, enums.T_CASP, enums.T_DEFORMER_MAP,
        enums.T_TONE, enums.T_SIM_MODIFIER, enums.T_CAS_PRESET, enums.T_BLEND_GEOMETRY, enums.T_SCULPT,
        enums.T_OBJD, enums.T_COBJ, enums.T_CWAL, enums.T_CFLR,
        0x545AC67A,  # SimData
        0x62ECC59A,  # Scaleform GFX (Loading screen / UI)
    )
    + tuple(enums.TEXTURE_TYPES)
    + tuple(enums.THUMBNAIL_TYPES)
)

# Папки с бинарниками игры, а не с ресурсами.
SKIP_DIRS = frozenset(('game', 'game-cracked', '__installer', 'support',
                       'crackfix', 'bin'))

ENTRY_DTYPE = np.dtype([
    ('type', '<u4'),
    ('group', '<u4'),
    ('instance', '<u8'),
    ('pkg', '<u4'),
    ('offset', '<u4'),
    ('filesize', '<u4'),
    ('memsize', '<u4'),
    ('compression', '<u2'),
])


def npy_path(name):
    return os.path.join(CACHE_DIR, 'index_%s.npy' % name)


def meta_path(name):
    return os.path.join(CACHE_DIR, 'index_%s.json' % name)


def find_packages(root_dir):
    """Все .package каталога, кроме папок с бинарниками игры."""
    out = []
    for root, dirs, files in os.walk(root_dir):
        dirs[:] = [d for d in dirs if d.lower() not in SKIP_DIRS]
        for name in files:
            if name.lower().endswith('.package'):
                full = os.path.join(root, name)
                out.append(os.path.relpath(full, root_dir).replace('\\', '/'))
    out.sort()
    return out


class BuildState(object):
    """Состояние фоновой индексации для отчёта в интерфейс."""

    def __init__(self):
        self.lock = threading.Lock()
        self.running = False
        self.done = 0
        self.total = 0
        self.entries = 0
        self.current = ''
        self.error = None
        self.finished = False

    def snapshot(self):
        with self.lock:
            return {
                'running': self.running,
                'done': self.done,
                'total': self.total,
                'entries': self.entries,
                'current': self.current,
                'error': self.error,
                'finished': self.finished,
            }


STATES = {name: BuildState() for name in INDEX_NAMES}


def state_of(name):
    return STATES.setdefault(name, BuildState())


def build(root_dir, name='game'):
    """Обход пакетов каталога и запись индекса на диск."""
    state = state_of(name)
    packages = find_packages(root_dir)
    with state.lock:
        state.running = True
        state.total = len(packages)
        state.done = 0
        state.entries = 0
        state.error = None
        state.finished = False
    chunks = []
    kept = []
    try:
        from ts4 import indexer as mod_indexer
    except Exception:
        mod_indexer = None

    try:
        for idx_rel, rel in enumerate(packages):
            if mod_indexer and hasattr(mod_indexer, 'is_user_active'):
                while mod_indexer.is_user_active():
                    import time
                    time.sleep(0.1)
            if idx_rel % 6 == 0:
                import time
                time.sleep(0.002)

            with state.lock:
                state.current = rel
            pkg = open_package(os.path.join(root_dir, rel))
            if pkg is not None:
                rows = [
                    (e.key.type, e.key.group, e.key.instance, len(kept),
                     e.offset, e.filesize, e.memsize, e.compression)
                    for e in pkg.entries if e.key.type in WANTED_TYPES
                ]
                if rows:
                    chunks.append(np.array(rows, dtype=ENTRY_DTYPE))
                kept.append(rel)
            with state.lock:
                state.done += 1
                state.entries = sum(len(c) for c in chunks)
        table = (np.concatenate(chunks) if chunks
                 else np.zeros(0, dtype=ENTRY_DTYPE))
        table = table[np.lexsort((table['instance'], table['type']))]
        os.makedirs(CACHE_DIR, exist_ok=True)
        np.save(npy_path(name), table)
        with open(meta_path(name), 'w', encoding='utf-8') as f:
            json.dump({'version': FORMAT_VERSION, 'rootDir': root_dir,
                       'packages': kept, 'entries': int(len(table))},
                      f, ensure_ascii=False)
        with state.lock:
            state.entries = int(len(table))
    except Exception as exc:
        with state.lock:
            state.error = str(exc)
    finally:
        with state.lock:
            state.running = False
            state.finished = True
            state.current = ''
    reload(name)
    return state.snapshot()


def build_async(root_dir, name='game'):
    """Запуск индексации в фоне. -> True если поток стартовал."""
    state = state_of(name)
    with state.lock:
        if state.running:
            return False
    threading.Thread(target=build, args=(root_dir, name), daemon=True).start()
    return True


def ensure_indexed_async(root_dir, name='mods'):
    """Проверяет наличие индекса на диске. Если отсутствует или путь изменился — запускает сборку в фоне."""
    if not root_dir or not os.path.isdir(root_dir):
        return False
    npy = npy_path(name)
    meta = meta_path(name)
    if not (os.path.isfile(npy) and os.path.isfile(meta)):
        return build_async(root_dir, name)

    idx = get(name)
    if idx is None:
        idx = reload(name)
        if idx is None:
            return build_async(root_dir, name)

    norm_current = os.path.normcase(os.path.abspath(root_dir))
    norm_indexed = os.path.normcase(os.path.abspath(idx.root_dir)) if (idx and idx.root_dir) else ''
    if norm_current != norm_indexed:
        return build_async(root_dir, name)
    return False


class ResourceIndex(object):
    """Загруженный индекс: поиск ресурса по ключу и чтение его байтов."""

    __slots__ = ('name', 'root_dir', 'packages', 'table', '_type_ranges', '_tgi_lookup', '_tgi_lock')

    def __init__(self, name, root_dir, packages, table):
        self.name = name
        self.root_dir = root_dir
        self.packages = packages
        self.table = table
        self._type_ranges = {}
        self._tgi_lookup = None
        self._tgi_lock = threading.Lock()

    def __len__(self):
        return int(len(self.table))

    def get_tgi_lookup(self):
        """Кэшированный словарь {(type, group, instance): (pkg_idx, memsize)} без миниатюр."""
        if self._tgi_lookup is not None:
            return self._tgi_lookup
        with self._tgi_lock:
            if self._tgi_lookup is not None:
                return self._tgi_lookup
            tbl = self.table
            if tbl is None or len(tbl) == 0:
                self._tgi_lookup = {}
                return self._tgi_lookup
            thumb_arr = np.array(list(enums.THUMBNAIL_TYPES), dtype=np.uint32)
            mask = ~np.isin(tbl['type'], thumb_arr)
            sub = tbl[mask]
            lookup = dict(zip(
                zip(sub['type'].tolist(), sub['group'].tolist(), sub['instance'].tolist()),
                zip(sub['pkg'].tolist(), sub['memsize'].tolist())
            ))
            self._tgi_lookup = lookup
            return self._tgi_lookup

    def _range_for_type(self, rtype):
        """Границы блока записей одного типа (таблица отсортирована по type)."""
        rtype = int(rtype)
        hit = self._type_ranges.get(rtype)
        if hit is not None:
            return hit
        types = self.table['type']
        key_type = np.uint32(rtype)
        lo = int(np.searchsorted(types, key_type, side='left'))
        hi = int(np.searchsorted(types, key_type, side='right'))
        self._type_ranges[rtype] = (lo, hi)
        return lo, hi

    def find(self, key):
        """Запись по ключу: точное совпадение группы, иначе любая с тем instance."""
        lo, hi = self._range_for_type(key.type)
        if lo >= hi:
            return None
        block = self.table[lo:hi]
        insts = block['instance']
        key_inst = np.uint64(int(key.instance) & 0xFFFFFFFFFFFFFFFF)
        left = int(np.searchsorted(insts, key_inst, side='left'))
        right = int(np.searchsorted(insts, key_inst, side='right'))
        if left >= right:
            return None
        candidates = block[left:right]
        exact = candidates[candidates['group'] == np.uint32(int(key.group) & 0xFFFFFFFF)]
        return exact[0] if len(exact) else candidates[0]

    def find_all(self, key):
        """Все записи по ключу (сначала точное совпадение группы, затем остальные с тем же instance)."""
        lo, hi = self._range_for_type(key.type)
        if lo >= hi:
            return []
        block = self.table[lo:hi]
        insts = block['instance']
        key_inst = np.uint64(int(key.instance) & 0xFFFFFFFFFFFFFFFF)
        left = int(np.searchsorted(insts, key_inst, side='left'))
        right = int(np.searchsorted(insts, key_inst, side='right'))
        if left >= right:
            return []
        candidates = block[left:right]
        target_group = np.uint32(int(key.group) & 0xFFFFFFFF)
        exact_mask = (candidates['group'] == target_group)
        rows = []
        seen_pkgs = set()
        for row in candidates[exact_mask]:
            p_idx = int(row['pkg'])
            if p_idx not in seen_pkgs:
                seen_pkgs.add(p_idx)
                rows.append(row)
        for row in candidates[~exact_mask]:
            p_idx = int(row['pkg'])
            if p_idx not in seen_pkgs:
                seen_pkgs.add(p_idx)
                rows.append(row)
        return rows

    def has(self, key):
        return self.find(key) is not None

    def has_instance(self, instance, rtypes=None):
        """Быстрая проверка наличия ресурса по instance (и опционально типам)."""
        if self.table is None or len(self.table) == 0:
            return False
        key_inst = np.uint64(int(instance) & 0xFFFFFFFFFFFFFFFF)
        if rtypes is not None:
            if isinstance(rtypes, int):
                rtypes = (rtypes,)
            for rtype in rtypes:
                lo, hi = self._range_for_type(rtype)
                if lo < hi:
                    insts = self.table['instance'][lo:hi]
                    left = int(np.searchsorted(insts, key_inst, side='left'))
                    if left < len(insts) and insts[left] == key_inst:
                        return True
            return False
        # Fallback: check across all types in the table
        unique_types = np.unique(self.table['type'])
        for rtype in unique_types:
            lo, hi = self._range_for_type(int(rtype))
            if lo < hi:
                insts = self.table['instance'][lo:hi]
                left = int(np.searchsorted(insts, key_inst, side='left'))
                if left < len(insts) and insts[left] == key_inst:
                    return True
        return False

    def package_path(self, pkg_index):
        return os.path.join(self.root_dir, self.packages[int(pkg_index)])

    def read(self, key):
        """Распакованные байты ресурса или None."""
        row = self.find(key)
        if row is None:
            return None
        pkg_path = self.package_path(row['pkg'])
        memsize = int(row['memsize'])
        compression = int(row['compression'])
        out = None
        try:
            with open(pkg_path, 'rb') as f:
                f.seek(int(row['offset']))
                raw = f.read(int(row['filesize']))
            out = decompress(raw, memsize, compression)
        except Exception:
            out = None
        # Self-heal if cached offset/size in index became stale after a patch or mod edit
        if out is None or len(out) == 0 or (compression != 0 and memsize > 0 and len(out) != memsize):
            try:
                pkg = open_package(pkg_path)
                if pkg is not None:
                    entry = pkg.get_entry(key)
                    if entry is not None:
                        return pkg.read(entry)
            except Exception:
                return None
            return None
        return out

    def source_package(self, key):
        """Имя пакета, откуда взят ресурс, для отчёта в интерфейс."""
        row = self.find(key)
        if row is None:
            return None
        return self.packages[int(row['pkg'])]

    def resolve_key(self, key):
        row = self.find(key)
        if row is None:
            return None
        return ResourceKey(int(row['type']), int(row['group']),
                           int(row['instance']))


_LOADED = {}
_TRIED = set()


def reload(name):
    """Перечитать индекс с диска. -> ResourceIndex или None."""
    _TRIED.add(name)
    _LOADED.pop(name, None)
    npy = npy_path(name)
    meta = meta_path(name)
    if not (os.path.isfile(npy) and os.path.isfile(meta)):
        return None
    try:
        with open(meta, 'r', encoding='utf-8') as f:
            info = json.load(f)
        if info.get('version') != FORMAT_VERSION:
            return None
        root = info.get('rootDir')
        if not root or not os.path.isdir(root):
            return None
        table = np.load(npy)
        if table.dtype != ENTRY_DTYPE:
            return None
        idx = ResourceIndex(name, root, info.get('packages') or [], table)
        _LOADED[name] = idx
        return idx
    except Exception:
        return None


def get(name):
    """Индекс по имени, подгружая при первом обращении."""
    if name not in _TRIED:
        reload(name)
    return _LOADED.get(name)


def indexes():
    """Все загруженные индексы в порядке приоритета поиска."""
    out = []
    for name in INDEX_NAMES:
        idx = get(name)
        if idx is not None:
            out.append(idx)
    return out


def lookup(key):
    """Первый индекс, где есть ключ. -> (bytes, index) или (None, None)."""
    for idx in indexes():
        data = idx.read(key)
        if data:
            return data, idx
    return None, None


def has_key(key):
    return any(idx.has(key) for idx in indexes())


def has_instance(instance, rtypes=None):
    """Проверка наличия ресурса по instance среди всех загруженных индексов."""
    return any(idx.has_instance(instance, rtypes) for idx in indexes())


def status(name=None):
    """Сводка для интерфейса по одному индексу или по всем."""
    if name is not None:
        idx = get(name)
        info = state_of(name).snapshot()
        info['name'] = name
        info['indexed'] = idx is not None
        info['entryCount'] = len(idx) if idx else 0
        info['packageCount'] = len(idx.packages) if idx else 0
        info['rootDir'] = idx.root_dir if idx else None
        return info
    return {n: status(n) for n in INDEX_NAMES}


def clear(name=None):
    """Удалить кэш индекса (или всех индексов)."""
    names = INDEX_NAMES if name is None else (name,)
    for n in names:
        _LOADED.pop(n, None)
        _TRIED.discard(n)
        for path in (npy_path(n), meta_path(n)):
            try:
                if os.path.isfile(path):
                    os.remove(path)
            except OSError:
                pass

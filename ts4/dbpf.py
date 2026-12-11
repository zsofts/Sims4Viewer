"""Чтение контейнера DBPF (.package) и распаковка ресурсов.

Структура заголовка и индекса — по s4pi/Package.cs.
Распаковка: zlib (0x5A42), без сжатия (0x0000), RefPack/QFS (header[1] == 0xFB).
"""

import os
import struct
import threading
import zlib
from collections import OrderedDict
from contextlib import contextmanager

MAGIC = b'DBPF'

COMP_NONE = 0x0000
COMP_ZLIB = 0x5A42
COMP_STREAMED = 0xFFFE
COMP_INTERNAL = 0xFFFF


class ResourceKey(object):
    """Ключ ресурса: тип, группа, 64-битный instance."""

    __slots__ = ('type', 'group', 'instance')

    def __init__(self, rtype, group, instance):
        self.type = rtype
        self.group = group
        self.instance = instance

    def __eq__(self, other):
        return (isinstance(other, ResourceKey)
                and self.type == other.type
                and self.group == other.group
                and self.instance == other.instance)

    def __hash__(self):
        return hash((self.type, self.group, self.instance))

    def __repr__(self):
        return 'T%08X-G%08X-I%016X' % (self.type, self.group, self.instance)

    def as_tuple(self):
        return (self.type, self.group, self.instance)


def decompress_qfs(data):
    """RefPack/QFS. Таблица опкодов по s4pi/Compression.cs (OldDecompress)."""
    if len(data) < 2 or data[1] != 0xFB:
        return None
    flags = data[0]
    pos = 2
    nbytes = 3 if flags != 0x80 else 4
    size = 0
    for _ in range(nbytes):
        size = (size << 8) | data[pos]
        pos += 1
    out = bytearray(size)
    o = 0
    n = len(data)
    while pos < n and o < size:
        b0 = data[pos]
        if b0 < 0x80:
            if pos + 1 >= n:
                break
            b1 = data[pos + 1]
            pos += 2
            plain = b0 & 0x03
            count = ((b0 & 0x1C) >> 2) + 3
            offset = ((b0 & 0x60) << 3) + b1 + 1
        elif b0 < 0xC0:
            if pos + 2 >= n:
                break
            b1 = data[pos + 1]
            b2 = data[pos + 2]
            pos += 3
            plain = (b1 & 0xC0) >> 6
            count = (b0 & 0x3F) + 4
            offset = ((b1 & 0x3F) << 8) + b2 + 1
        elif b0 < 0xE0:
            if pos + 3 >= n:
                break
            b1 = data[pos + 1]
            b2 = data[pos + 2]
            b3 = data[pos + 3]
            pos += 4
            plain = b0 & 0x03
            count = ((b0 & 0x0C) << 6) + b3 + 5
            offset = ((b0 & 0x10) << 12) + (b1 << 8) + b2 + 1
        elif b0 < 0xFC:
            pos += 1
            plain = ((b0 & 0x1F) << 2) + 4
            count = 0
            offset = 0
        else:
            pos += 1
            plain = b0 & 0x03
            count = 0
            offset = 0
        if plain:
            plain = min(plain, size - o, n - pos)
            out[o:o + plain] = data[pos:pos + plain]
            pos += plain
            o += plain
        if count:
            src = o - offset
            if src < 0:
                break
            to_copy = min(count, size - o)
            if offset >= to_copy:
                out[o:o + to_copy] = out[src:src + to_copy]
                o += to_copy
            elif offset == 1:
                out[o:o + to_copy] = bytes([out[src]]) * to_copy
                o += to_copy
            else:
                while to_copy > 0:
                    chunk = min(to_copy, offset)
                    out[o:o + chunk] = out[o - offset:o - offset + chunk]
                    o += chunk
                    to_copy -= chunk
    return bytes(out)


def decompress(raw, memsize, compression):
    """Распаковка одного ресурса по типу сжатия из индекса."""
    if compression == COMP_NONE or len(raw) == memsize:
        return raw
    if compression == COMP_ZLIB:
        for wbits in (15, -15):
            try:
                return zlib.decompress(raw, wbits)
            except zlib.error:
                pass
    if compression == COMP_INTERNAL or (len(raw) > 1 and raw[1] == 0xFB):
        try:
            res = decompress_qfs(raw)
            if res:
                return res
        except Exception:
            pass
    if raw[:1] == b'\x78':
        try:
            return zlib.decompress(raw)
        except zlib.error:
            pass
    return raw


class IndexEntry(object):
    """Описание ресурса в индексе."""
    __slots__ = ('key', 'offset', 'filesize', 'memsize', 'compression', 'committed', 'is_compressed_flag')

    def __init__(self, key, offset, filesize, memsize, compression, committed, is_compressed_flag=False):
        self.key = key
        self.offset = offset
        self.filesize = filesize
        self.memsize = memsize
        self.compression = compression
        self.committed = committed
        self.is_compressed_flag = is_compressed_flag

    @property
    def type(self):
        return self.key.type

    @property
    def group(self):
        return self.key.group

    @property
    def instance(self):
        return self.key.instance


class Package(object):
    """Разобранный .package: индекс в памяти, данные читаются с диска по запросу."""

    __slots__ = ('path', 'mtime', 'size', 'major', 'minor', 'entries',
                 '_by_key', '_by_type', '_by_type_instance', '_local')

    def __init__(self, path):
        self.path = path
        st = os.stat(path)
        self.mtime = st.st_mtime
        self.size = st.st_size
        self.entries = []
        self._by_key = {}
        self._by_type = {}
        self._by_type_instance = None
        self._local = threading.local()
        with open(path, 'rb') as f:
            head = f.read(96)
            if len(head) < 96 or head[:4] != MAGIC:
                raise ValueError('not a DBPF package')
            self.major, self.minor = struct.unpack_from('<II', head, 4)
            count = struct.unpack_from('<I', head, 36)[0]
            index_size = struct.unpack_from('<I', head, 44)[0]
            index_pos = struct.unpack_from('<I', head, 64)[0]
            if index_pos == 0:
                index_pos = struct.unpack_from('<I', head, 40)[0]
            if index_pos == 0 or count == 0:
                return
            f.seek(index_pos)
            idx = f.read(index_size if index_size else count * 32 + 32)
        self._parse_index(idx, count)

    def _parse_index(self, idx, count):
        p = 0
        flags = struct.unpack_from('<I', idx, p)[0]
        p += 4
        const_type = const_group = const_inst_hi = None
        if flags & 1:
            const_type = struct.unpack_from('<I', idx, p)[0]
            p += 4
        if flags & 2:
            const_group = struct.unpack_from('<I', idx, p)[0]
            p += 4
        if flags & 4:
            const_inst_hi = struct.unpack_from('<I', idx, p)[0]
            p += 4
        has_type = const_type is None
        has_group = const_group is None
        has_inst_hi = const_inst_hi is None

        if has_type and has_group and has_inst_hi:
            row_struct = struct.Struct('<IIIIIIIHH')
            unpack_from = row_struct.unpack_from
            step = row_struct.size
            for _ in range(count):
                rtype, group, inst_hi, inst_lo, offset, filesize, memsize, compression, committed = unpack_from(idx, p)
                p += step
                key = ResourceKey(rtype, group, (inst_hi << 32) | inst_lo)
                e = IndexEntry(key, offset, filesize & 0x7FFFFFFF, memsize,
                               compression, committed, (filesize & 0x80000000) != 0)
                self.entries.append(e)
                self._by_key.setdefault(key, e)
                self._by_type.setdefault(rtype, []).append(e)
        else:
            fmt = '<' + ('I' if has_type else '') + ('I' if has_group else '') + ('I' if has_inst_hi else '') + 'IIIIHH'
            row_struct = struct.Struct(fmt)
            unpack_from = row_struct.unpack_from
            step = row_struct.size
            for _ in range(count):
                vals = unpack_from(idx, p)
                p += step
                vi = 0
                if has_type:
                    rtype = vals[vi]
                    vi += 1
                else:
                    rtype = const_type
                if has_group:
                    group = vals[vi]
                    vi += 1
                else:
                    group = const_group
                if has_inst_hi:
                    inst_hi = vals[vi]
                    vi += 1
                else:
                    inst_hi = const_inst_hi
                inst_lo, offset, filesize, memsize, compression, committed = vals[vi:]
                key = ResourceKey(rtype, group, (inst_hi << 32) | inst_lo)
                e = IndexEntry(key, offset, filesize & 0x7FFFFFFF, memsize,
                               compression, committed, (filesize & 0x80000000) != 0)
                self.entries.append(e)
                self._by_key.setdefault(key, e)
                self._by_type.setdefault(rtype, []).append(e)

        # Pre-compute fast lookup dictionary during init for complete thread-safety.
        # For mesh resources that share (type, instance) across LOD groups, prefer the
        # largest memsize (LOD0); for all other types, preserve the first entry in index order.
        _MESH_PREFER_LARGEST = frozenset((0x015A1849, 0xAC16FBEC, 0x01661233, 0x01D10F34))
        by_ti = {}
        for t, items in self._by_type.items():
            inst_map = {}
            if t in _MESH_PREFER_LARGEST:
                for item in items:
                    prev = inst_map.get(item.instance)
                    if prev is None or item.memsize > prev.memsize:
                        inst_map[item.instance] = item
            else:
                for item in items:
                    if item.instance not in inst_map:
                        inst_map[item.instance] = item
            by_ti[t] = inst_map
        self._by_type_instance = by_ti

    def by_type(self, *types):
        """Записи указанных типов, в порядке индекса."""
        out = []
        for t in types:
            out.extend(self._by_type.get(t, ()))
        return out

    def get_entry(self, key):
        e = self._by_key.get(key)
        if e is not None:
            return e
            
        # Fast lookup by type and instance (ignoring group)
        if self._by_type_instance is not None:
            by_inst = self._by_type_instance.get(key.type)
            if by_inst is not None:
                e = by_inst.get(key.instance)
                if e is not None:
                    return e
            if key.type in (0x015A1849, 0xAC16FBEC):
                alt_type = 0xAC16FBEC if key.type == 0x015A1849 else 0x015A1849
                alt_inst = self._by_type_instance.get(alt_type)
                if alt_inst is not None:
                    return alt_inst.get(key.instance)
            
        return None

    @contextmanager
    def open_stream(self):
        """Реентерабельный файловый поток для потокового чтения ресурсов без повторных open()."""
        depth = getattr(self._local, 'depth', 0)
        if depth > 0 and getattr(self._local, 'file', None) is not None:
            self._local.depth = depth + 1
            try:
                yield self._local.file
            finally:
                self._local.depth = depth
            return

        f = open(self.path, 'rb')
        self._local.file = f
        self._local.depth = 1
        try:
            yield f
        finally:
            self._local.depth = 0
            self._local.file = None
            try:
                f.close()
            except Exception:
                pass

    def read(self, entry):
        """Распакованные байты ресурса."""
        if entry is None:
            return None
        stream = getattr(self._local, 'file', None)
        if stream is not None:
            stream.seek(entry.offset)
            raw = stream.read(entry.filesize)
        else:
            with open(self.path, 'rb') as f:
                f.seek(entry.offset)
                raw = f.read(entry.filesize)
        return decompress(raw, entry.memsize, entry.compression)

    def read_many(self, entries):
        """Пакетное последовательное чтение ресурсов (в порядке offset на одном файловом дескрипторе)."""
        valid = [e for e in entries if e is not None]
        if not valid:
            return {}
        ordered = sorted(valid, key=lambda e: e.offset)
        raw_items = []
        with self.open_stream() as f:
            for e in ordered:
                f.seek(e.offset)
                raw_items.append((e, f.read(e.filesize)))
        return {e: decompress(raw, e.memsize, e.compression) for e, raw in raw_items}

    def read_key(self, key):
        return self.read(self.get_entry(key))

    def type_counts(self):
        return {t: len(v) for t, v in self._by_type.items()}


class PackageCache(object):
    """LRU-кэш разобранных индексов с инвалидацией по mtime (потокобезопасный)."""

    def __init__(self, capacity=192):
        self.capacity = capacity
        self._items = OrderedDict()
        self._lock = threading.Lock()

    def get(self, path):
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            return None
        with self._lock:
            hit = self._items.get(path)
            if hit is not None and hit.mtime == mtime:
                self._items.move_to_end(path)
                return hit
        try:
            pkg = Package(path)
        except Exception:
            return None
        with self._lock:
            self._items[path] = pkg
            self._items.move_to_end(path)
            while len(self._items) > self.capacity:
                self._items.popitem(last=False)
        return pkg

    def clear(self):
        with self._lock:
            self._items.clear()


CACHE = PackageCache()


def open_package(path):
    """Разобранный пакет из кэша или None."""
    if not path or not os.path.isfile(path):
        return None
    return CACHE.get(path)

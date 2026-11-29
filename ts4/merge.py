"""Работа с объединенными (Merged) пакетами DBPF (манифест 0x7FB6AD8A)."""

import os
import struct
import shutil
import threading
from .dbpf import open_package, MAGIC, COMP_NONE

MANIFEST_TYPE = 0x7FB6AD8A

_PACKAGE_WRITE_LOCKS = {}
_LOCKS_GUARD = threading.Lock()
_MERGE_DELETE_PROGRESS = {}
_MERGE_APPEND_PROGRESS = {}
_MERGE_UNPACK_PROGRESS = {}
_PROGRESS_GUARD = threading.Lock()


def _update_merge_delete_progress(package_path, **kwargs):
    """Обновляет потокобезопасное состояние прогресса удаления модов из merge-пака."""
    norm = os.path.normcase(os.path.abspath(package_path)) if package_path else '__latest__'
    with _PROGRESS_GUARD:
        st = dict(_MERGE_DELETE_PROGRESS.get(norm) or {})
        st.update(kwargs)
        _MERGE_DELETE_PROGRESS[norm] = st
        _MERGE_DELETE_PROGRESS['__latest__'] = st


def get_merge_delete_progress(package_path=None):
    """Возвращает текущий прогресс удаления модов из merge-пака."""
    norm = os.path.normcase(os.path.abspath(package_path)) if package_path else '__latest__'
    with _PROGRESS_GUARD:
        st = _MERGE_DELETE_PROGRESS.get(norm) or _MERGE_DELETE_PROGRESS.get('__latest__')
        if not st:
            return {
                'running': False,
                'stage': 'idle',
                'percent': 0,
                'total_mods': 0,
                'done_mods': 0,
                'remaining_mods': 0,
                'current_mod': '',
                'mod_names': [],
                'written_entries': 0,
                'total_entries': 0,
                'package_name': os.path.basename(package_path) if package_path else ''
            }
        return dict(st)


def _update_merge_append_progress(package_path, **kwargs):
    """Обновляет потокобезопасное состояние прогресса добавления модов в merge-пак."""
    norm = os.path.normcase(os.path.abspath(package_path)) if package_path else '__latest__'
    with _PROGRESS_GUARD:
        st = dict(_MERGE_APPEND_PROGRESS.get(norm) or {})
        st.update(kwargs)
        _MERGE_APPEND_PROGRESS[norm] = st
        _MERGE_APPEND_PROGRESS['__latest__'] = st


def get_merge_append_progress(package_path=None):
    """Возвращает текущий прогресс добавления модов в merge-пак."""
    norm = os.path.normcase(os.path.abspath(package_path)) if package_path else '__latest__'
    with _PROGRESS_GUARD:
        st = _MERGE_APPEND_PROGRESS.get(norm) or _MERGE_APPEND_PROGRESS.get('__latest__')
        if not st:
            return {
                'running': False,
                'stage': 'idle',
                'percent': 0,
                'total_files': 0,
                'done_files': 0,
                'remaining_files': 0,
                'current_file': '',
                'package_name': os.path.basename(package_path) if package_path else '',
                'backup_path': None
            }
        return dict(st)


def _update_merge_unpack_progress(package_path, **kwargs):
    """Обновляет потокобезопасное состояние прогресса распаковки merge-пака."""
    norm = os.path.normcase(os.path.abspath(package_path)) if package_path else '__latest__'
    with _PROGRESS_GUARD:
        st = dict(_MERGE_UNPACK_PROGRESS.get(norm) or {})
        st.update(kwargs)
        _MERGE_UNPACK_PROGRESS[norm] = st
        _MERGE_UNPACK_PROGRESS['__latest__'] = st


def get_merge_unpack_progress(package_path=None):
    """Возвращает текущий прогресс распаковки merge-пака."""
    norm = os.path.normcase(os.path.abspath(package_path)) if package_path else '__latest__'
    with _PROGRESS_GUARD:
        st = _MERGE_UNPACK_PROGRESS.get(norm) or _MERGE_UNPACK_PROGRESS.get('__latest__')
        if not st:
            return {
                'running': False,
                'stage': 'idle',
                'percent': 0,
                'total_files': 0,
                'done_files': 0,
                'remaining_files': 0,
                'current_file': '',
                'package_name': os.path.basename(package_path) if package_path else ''
            }
        return dict(st)


def _get_package_write_lock(package_path):
    """Возвращает индивидуальный потоковый лок для безопасной сериализации записи одного и того же .package."""
    norm = os.path.normcase(os.path.abspath(package_path))
    with _LOCKS_GUARD:
        lock = _PACKAGE_WRITE_LOCKS.get(norm)
        if lock is None:
            lock = threading.RLock()
            _PACKAGE_WRITE_LOCKS[norm] = lock
        return lock


def _evict_dbpf_cache(package_path):
    """Удаляет пакет из памяти dbpf.CACHE, чтобы гарантировать чтение актуального заголовка с диска."""
    try:
        from .dbpf import CACHE
        with CACHE._lock:
            norm = os.path.normcase(os.path.abspath(package_path))
            for k in list(CACHE._items.keys()):
                if os.path.normcase(os.path.abspath(k)) == norm:
                    CACHE._items.pop(k, None)
    except Exception:
        pass

def parse_merge_manifest(data):
    """Парсинг манифеста Sims 4 Studio (0x7FB6AD8A)."""
    offset = 0
    if len(data) < 16:
        return []
    
    # Заголовок (12 байт)
    v1, v2, v3 = struct.unpack_from('<III', data, offset)
    offset += 12
    num_packages = struct.unpack_from('<I', data, offset)[0]
    offset += 4
    
    sub_packages = []
    for _ in range(num_packages):
        if offset >= len(data): break
        name_len = struct.unpack_from('<I', data, offset)[0]
        offset += 4
        
        name = data[offset:offset+name_len].decode('utf-8', errors='ignore')
        offset += name_len
        
        num_keys = struct.unpack_from('<I', data, offset)[0]
        offset += 4
        
        keys = []
        seen_keys = set()
        for _ in range(num_keys):
            if offset + 16 > len(data): break
            inst, rtype, group = struct.unpack_from('<QII', data, offset)
            offset += 16
            kt = (rtype, group, inst)
            if kt not in seen_keys:
                seen_keys.add(kt)
                keys.append(kt)
            
        sub_packages.append({'name': name, 'keys': keys})
        
    return sub_packages

def build_merge_manifest(sub_packages):
    """Сборка манифеста Sims 4 Studio (0x7FB6AD8A)."""
    out = bytearray()
    # Заголовок: 1, 0, 0
    out.extend(struct.pack('<III', 1, 0, 0))
    out.extend(struct.pack('<I', len(sub_packages)))
    
    for sub in sub_packages:
        name_bytes = sub['name'].encode('utf-8')
        out.extend(struct.pack('<I', len(name_bytes)))
        out.extend(name_bytes)
        
        out.extend(struct.pack('<I', len(sub['keys'])))
        for rtype, group, inst in sub['keys']:
            out.extend(struct.pack('<QII', inst, rtype, group))
            
    return bytes(out)

def write_package(path, entries, source_pkg_path, extra_data=None, progress_cb=None):
    """
    Записывает новый DBPF, копируя сырые байты из source_pkg_path.
    entries: список объектов IndexEntry из оригинального пакета.
    extra_data: словарь { (type, group, inst): bytes } для новых или перезаписанных ресурсов (например, измененный манифест).
    progress_cb: опциональный коллбэк progress_cb(written_count, total_count).
    """
    import zlib
    if extra_data is None:
        extra_data = {}
        
    # Сначала подготовим индекс и соберем данные
    index_entries = [] # (type, group, inst_hi, inst_lo, offset, filesize, memsize, compression, committed)
    total_entries_count = max(1, len(entries))
    report_step = max(1, total_entries_count // 60)
    
    try:
        with open(source_pkg_path, 'rb') as src, open(path, 'wb') as dst:
            # Пишем пустой заголовок
            dst.write(b'\x00' * 96)
            
            for entry_idx, entry in enumerate(entries):
                key_tup = entry.key.as_tuple()
                if key_tup in extra_data:
                    # Берем новые данные
                    raw = extra_data[key_tup]
                    memsize = len(raw)
                    # CASPart (0x034AEECB), манифест (0x7FB6AD8A) и ресурсы, которые были сжаты zlib, ВСЕГДА сжимаем обратно
                    if entry.type in (0x034AEECB, MANIFEST_TYPE) or entry.compression in (0x5A42, 0x5A45):
                        compressed_raw = zlib.compress(raw)
                        filesize = len(compressed_raw)
                        compression = 0x5A42
                        data_to_write = compressed_raw
                    else:
                        filesize = len(raw)
                        compression = COMP_NONE
                        data_to_write = raw
                else:
                    # Копируем из оригинала со строгой проверкой полноты чтения
                    src.seek(entry.offset)
                    data_to_write = src.read(entry.filesize)
                    if len(data_to_write) != entry.filesize:
                        raise IOError(
                            f"Truncated read from {source_pkg_path} at offset {entry.offset}: "
                            f"expected {entry.filesize} bytes, got {len(data_to_write)}"
                        )
                    filesize = entry.filesize
                    memsize = entry.memsize
                    compression = entry.compression
                    
                offset = dst.tell()
                dst.write(data_to_write)
                
                inst_hi = (entry.instance >> 32) & 0xFFFFFFFF
                inst_lo = entry.instance & 0xFFFFFFFF
                index_entries.append((entry.type, entry.group, inst_hi, inst_lo, offset, filesize, memsize, compression, entry.committed, getattr(entry, 'is_compressed_flag', compression != 0x0000)))

                if progress_cb is not None and ((entry_idx + 1) % report_step == 0 or (entry_idx + 1) == total_entries_count):
                    try:
                        progress_cb(entry_idx + 1, total_entries_count)
                    except Exception:
                        pass
                
            # Записываем новые ключи, которых не было в entries
            existing_entry_keys = {e.key.as_tuple() for e in entries}
            for key_tup, raw in extra_data.items():
                if key_tup in existing_entry_keys:
                    continue
                rtype, group, inst = key_tup
                inst_hi = (inst >> 32) & 0xFFFFFFFF
                inst_lo = inst & 0xFFFFFFFF
                memsize = len(raw)
                if rtype in (0x034AEECB, MANIFEST_TYPE):
                    compressed_raw = zlib.compress(raw)
                    filesize = len(compressed_raw)
                    compression = 0x5A42
                    data_to_write = compressed_raw
                else:
                    filesize = len(raw)
                    compression = COMP_NONE
                    data_to_write = raw
                
                offset = dst.tell()
                dst.write(data_to_write)
                index_entries.append((rtype, group, inst_hi, inst_lo, offset, filesize, memsize, compression, 1, True))

            index_pos = dst.tell()
            
            # Пишем индекс
            dst.write(struct.pack('<I', 0))
            for e in index_entries:
                rtype, group, inst_hi, inst_lo, offset, filesize, memsize, comp, comm, is_compressed_flag = e
                
                # В DBPF 2.1 каждый 32-байтный элемент индекса (с полями comp и comm)
                # ОБЯЗАН иметь установленный старший бит (0x80000000) в filesize,
                # иначе Sims 4 Studio и игра считают его 28-байтным и ломают чтение последующих ресурсов.
                filesize |= 0x80000000
                    
                dst.write(struct.pack('<IIIIIIIHH', rtype, group, inst_hi, inst_lo, offset, filesize, memsize, comp, comm))
                
            index_size = dst.tell() - index_pos
            
            # Возвращаемся и пишем реальный заголовок
            dst.seek(0)
            # MAGIC(4), major(4)=2, minor(4)=1, unused(24), count(4), unused(4), index_size(4), unused(12), index_version(4)=3, index_pos(4), unused(28)
            header = struct.pack('<4sII 24s I I I 12s I I 28s',
                                 MAGIC, 2, 1,
                                 b'\x00'*24,
                                 len(index_entries),
                                 0,  # Offset 40 is 0 in EA DBPF 2.1
                                 index_size,
                                 b'\x00'*12,
                                 3,
                                 index_pos,  # Index pos is at offset 64
                                 b'\x00'*28)
            dst.write(header)
            dst.flush()
    except Exception:
        if path != source_pkg_path and os.path.exists(path):
            try:
                os.remove(path)
            except Exception:
                pass
        raise

def unmerge_package(package_path, out_dir):
    """Распаковывает merge-пак на отдельные .package файлы в out_dir."""
    pkg_name = os.path.basename(package_path) if package_path else ''
    _update_merge_unpack_progress(
        package_path,
        running=True,
        stage='reading_manifest',
        percent=5,
        total_files=0,
        done_files=0,
        remaining_files=0,
        current_file='Чтение структуры пака...',
        package_name=pkg_name,
        error=None
    )
    try:
        pkg = open_package(package_path)
        if not pkg:
            raise ValueError("Invalid package")
        
        manifest_entries = pkg.by_type(MANIFEST_TYPE)
        if not manifest_entries:
            raise ValueError("Package is not a merged pack (no manifest found)")
            
        manifest_data = pkg.read(manifest_entries[0])
        sub_packages = parse_merge_manifest(manifest_data)
        
        if not sub_packages:
            raise ValueError("Manifest is empty")
            
        total_files = len(sub_packages)
        _update_merge_unpack_progress(
            package_path,
            running=True,
            stage='unpacking',
            percent=10,
            total_files=total_files,
            done_files=0,
            remaining_files=total_files,
            current_file='Подготовка папки...',
            package_name=pkg_name
        )

        os.makedirs(out_dir, exist_ok=True)
        
        for idx, sub in enumerate(sub_packages):
            sub_name = sub.get('name') or f"mod_{idx + 1}"
            pct = int(10 + (idx / max(1, total_files)) * 88)
            _update_merge_unpack_progress(
                package_path,
                running=True,
                stage='unpacking',
                percent=pct,
                total_files=total_files,
                done_files=idx,
                remaining_files=total_files - idx,
                current_file=sub_name,
                package_name=pkg_name
            )

            out_path = os.path.join(out_dir, sub_name)
            if not out_path.lower().endswith('.package'):
                out_path += '.package'
                
            # Находим нужные entries
            entries_to_write = []
            for key_tup in sub.get('keys', []):
                from .dbpf import ResourceKey
                key = ResourceKey(*key_tup)
                entry = pkg.get_entry(key)
                if not entry:
                    inst = key_tup[2]
                    swapped_inst = ((inst & 0xFFFFFFFF) << 32) | (inst >> 32)
                    key2 = ResourceKey(key_tup[0], key_tup[1], swapped_inst)
                    entry = pkg.get_entry(key2)
                
                if entry:
                    entries_to_write.append(entry)
                    
            if entries_to_write:
                write_package(out_path, entries_to_write, package_path)

        _update_merge_unpack_progress(
            package_path,
            running=False,
            stage='done',
            percent=100,
            total_files=total_files,
            done_files=total_files,
            remaining_files=0,
            current_file='Распаковка завершена!',
            package_name=pkg_name
        )
    except Exception as exc:
        _update_merge_unpack_progress(
            package_path,
            running=False,
            stage='error',
            error=str(exc),
            package_name=pkg_name
        )
        raise

def delete_mods_from_package(package_path, mod_names_to_delete, rel_path='', submod_indices_to_delete=None):
    """Удаляет список модов из пака, пересохраняет файл потокобезопасно и атомарно."""
    clean_mod_list = [str(n).strip() for n in (mod_names_to_delete or []) if n and str(n).strip()]
    total_mods = max(1, len(clean_mod_list))
    pkg_basename = os.path.basename(package_path) if package_path else ''

    _update_merge_delete_progress(
        package_path,
        running=True,
        stage='reading_manifest',
        percent=4,
        total_mods=total_mods,
        done_mods=0,
        remaining_mods=total_mods,
        current_mod=clean_mod_list[0] if clean_mod_list else '',
        mod_names=clean_mod_list,
        written_entries=0,
        total_entries=0,
        package_name=pkg_basename
    )

    with _get_package_write_lock(package_path):
        try:
            _evict_dbpf_cache(package_path)
            pkg = open_package(package_path)
            if not pkg:
                raise ValueError("Invalid package")
                
            manifest_entries = pkg.by_type(MANIFEST_TYPE)
            if not manifest_entries:
                raise ValueError("Package is not a merged pack")
                
            manifest_data = pkg.read(manifest_entries[0])
            sub_packages = parse_merge_manifest(manifest_data)
            
            # Собираем индексы удаляемых подмодов с обязательной сверкой имен
            names_to_delete_set = {str(n).strip().lower() for n in mod_names_to_delete if n and str(n).strip()} if mod_names_to_delete else set()
            exact_names_to_delete = {str(n) for n in mod_names_to_delete if n} if mod_names_to_delete else set()

            del_indices = set()
            if submod_indices_to_delete is not None:
                for raw_idx in submod_indices_to_delete:
                    try:
                        idx = int(raw_idx)
                    except (ValueError, TypeError):
                        continue
                    if 0 <= idx < len(sub_packages):
                        sub_name = sub_packages[idx].get('name', '')
                        # Если переданы имена, строго проверяем совпадение имени на этой позиции
                        if not names_to_delete_set or sub_name in exact_names_to_delete or sub_name.strip().lower() in names_to_delete_set:
                            del_indices.add(idx)

            # Дополнительно сопоставляем по имени (на случай смещения или отсутствия индекса)
            if names_to_delete_set:
                for idx, sub in enumerate(sub_packages):
                    s_name = sub.get('name', '')
                    if s_name in exact_names_to_delete or s_name.strip().lower() in names_to_delete_set:
                        del_indices.add(idx)

            # Если ни один подмод не подошел (уже удален ранее), не перезаписываем архив повторно!
            if not del_indices:
                _update_merge_delete_progress(
                    package_path,
                    running=False,
                    stage='done',
                    percent=100,
                    done_mods=total_mods,
                    remaining_mods=0
                )
                return False

            matched_names = [sub_packages[idx].get('name', '') for idx in sorted(del_indices) if sub_packages[idx].get('name', '')]
            if matched_names:
                clean_mod_list = matched_names
                total_mods = len(clean_mod_list)

            remaining_sub_packages = [
                sub for idx, sub in enumerate(sub_packages)
                if idx not in del_indices
            ]
            
            keys_to_keep = set()
            for sub in remaining_sub_packages:
                keys_to_keep.update(sub['keys'])
                
            # Сохраняем и сам манифест
            manifest_key = manifest_entries[0].key.as_tuple()
            keys_to_keep.add(manifest_key)
            
            # Формируем новый манифест
            new_manifest_data = build_merge_manifest(remaining_sub_packages)
            extra_data = {manifest_key: new_manifest_data}
            
            # Отбираем entries
            entries_to_write = []
            for entry in pkg.entries:
                if entry.key.as_tuple() in keys_to_keep:
                    entries_to_write.append(entry)

            total_entries_to_write = len(entries_to_write)
            _update_merge_delete_progress(
                package_path,
                running=True,
                stage='filtering_mods',
                percent=10,
                total_mods=total_mods,
                done_mods=0,
                remaining_mods=total_mods,
                current_mod=clean_mod_list[0] if clean_mod_list else '',
                mod_names=clean_mod_list,
                written_entries=0,
                total_entries=total_entries_to_write
            )

            def _on_write_progress(written_cnt, total_cnt):
                frac = float(written_cnt) / float(max(1, total_cnt))
                done_m = min(total_mods, int(frac * total_mods))
                curr_idx = min(total_mods - 1, int(frac * total_mods)) if total_mods > 0 else 0
                curr_mod_name = clean_mod_list[curr_idx] if clean_mod_list else ''
                rem_m = max(0, total_mods - done_m)
                pct = min(92, max(10, int(10 + frac * 82)))
                _update_merge_delete_progress(
                    package_path,
                    running=True,
                    stage='rewriting_package',
                    percent=pct,
                    total_mods=total_mods,
                    done_mods=done_m,
                    remaining_mods=rem_m,
                    current_mod=curr_mod_name,
                    mod_names=clean_mod_list,
                    written_entries=written_cnt,
                    total_entries=total_cnt
                )
                    
            # Записываем в уникальный временный файл в той же директории
            tmp_path = f"{package_path}.{os.getpid()}.{threading.get_ident()}.tmp"
            write_package(tmp_path, entries_to_write, package_path, extra_data, progress_cb=_on_write_progress)

            _update_merge_delete_progress(
                package_path,
                running=True,
                stage='replacing_file',
                percent=95,
                total_mods=total_mods,
                done_mods=total_mods,
                remaining_mods=0,
                current_mod=clean_mod_list[-1] if clean_mod_list else '',
                mod_names=clean_mod_list,
                written_entries=total_entries_to_write,
                total_entries=total_entries_to_write
            )
            
            # Атомарно заменяем оригинальный файл через os.replace (MoveFileExW на Windows без усечения/копирования!)
            import time
            for attempt in range(15):
                try:
                    _evict_dbpf_cache(package_path)
                    os.replace(tmp_path, package_path)
                    break
                except (PermissionError, OSError):
                    if attempt == 14:
                        if os.path.exists(tmp_path):
                            try:
                                os.remove(tmp_path)
                            except Exception:
                                pass
                        raise
                    time.sleep(0.2)
                    
            try:
                os.utime(package_path, None)
            except Exception:
                pass
            
            _evict_dbpf_cache(package_path)

            # Инвалидируем все кэши в памяти и в базе данных
            try:
                from .modinfo import invalidate_package_cache
                invalidate_package_cache(package_path, rel_path=rel_path)
            except Exception:
                pass

            _update_merge_delete_progress(
                package_path,
                running=False,
                stage='done',
                percent=100,
                total_mods=total_mods,
                done_mods=total_mods,
                remaining_mods=0,
                current_mod=clean_mod_list[-1] if clean_mod_list else '',
                mod_names=clean_mod_list,
                written_entries=total_entries_to_write,
                total_entries=total_entries_to_write
            )
            return True
        except Exception as exc:
            _update_merge_delete_progress(
                package_path,
                running=False,
                stage='error',
                error=str(exc)
            )
            raise

def export_mods_from_package(package_path, mod_names_to_save, out_dir, mode, custom_name=None):
    """
    Сохраняет выбранные моды из merge-пака.
    mode: 'merge' - создать один общий пак
          'zip' - создать ZIP с отдельными файлами
    custom_name: имя сохраняемого файла (без расширения)
    """
    pkg = open_package(package_path)
    if not pkg:
        raise ValueError("Invalid package")
        
    manifest_entries = pkg.by_type(MANIFEST_TYPE)
    if not manifest_entries:
        raise ValueError("Package is not a merged pack")
        
    manifest_data = pkg.read(manifest_entries[0])
    sub_packages = parse_merge_manifest(manifest_data)
    
    # Оставляем только те, что нужно сохранить
    target_subs = [sub for sub in sub_packages if sub['name'] in mod_names_to_save]
    if not target_subs:
        raise ValueError("No matching mods found to export")
        
    os.makedirs(out_dir, exist_ok=True)
    
    if mode == 'merge':
        name = custom_name if custom_name else "ExportedMerged"
        if not name.endswith('.package'):
            name += '.package'
        out_path = os.path.join(out_dir, name)
        
        keys_to_keep = set()
        for sub in target_subs:
            keys_to_keep.update(sub['keys'])
            
        new_manifest_data = build_merge_manifest(target_subs)
        # В новом паке создадим новый манифест, используя старый ключ или сгенерировав новый
        manifest_key = manifest_entries[0].key.as_tuple()
        keys_to_keep.add(manifest_key)
        extra_data = {manifest_key: new_manifest_data}
        
        entries_to_write = []
        for entry in pkg.entries:
            if entry.key.as_tuple() in keys_to_keep:
                entries_to_write.append(entry)
                
        write_package(out_path, entries_to_write, package_path, extra_data)
        return out_path
        
    elif mode == 'single':
        if len(target_subs) > 1:
            raise ValueError("mode='single' supports only one mod")
        sub = target_subs[0]
        
        name = custom_name if custom_name else sub['name']
        if not name.lower().endswith('.package'):
            name += '.package'
        out_path = os.path.join(out_dir, name)
        
        from .dbpf import ResourceKey
        entries_to_write = []
        for key_tup in sub['keys']:
            key = ResourceKey(*key_tup)
            entry = pkg.get_entry(key)
            if not entry:
                inst = key_tup[2]
                swapped_inst = ((inst & 0xFFFFFFFF) << 32) | (inst >> 32)
                key2 = ResourceKey(key_tup[0], key_tup[1], swapped_inst)
                entry = pkg.get_entry(key2)
            if entry:
                entries_to_write.append(entry)
                
        if not entries_to_write:
            raise ValueError("Could not extract any files for the mod")
            
        write_package(out_path, entries_to_write, package_path)
        return out_path
        
    elif mode == 'zip':
        import zipfile
        import tempfile
        import datetime
        
        now_str = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        name = custom_name if custom_name else f"{now_str}_ExportedMods.zip"
        if not name.endswith('.zip'):
            name += '.zip'
        out_path = os.path.join(out_dir, name)
        
        with tempfile.TemporaryDirectory() as tmpdirname:
            zip_files = []
            from .dbpf import ResourceKey
            
            for sub in target_subs:
                entries_to_write = []
                for key_tup in sub['keys']:
                    key = ResourceKey(*key_tup)
                    entry = pkg.get_entry(key)
                    if not entry:
                        inst = key_tup[2]
                        swapped_inst = ((inst & 0xFFFFFFFF) << 32) | (inst >> 32)
                        key2 = ResourceKey(key_tup[0], key_tup[1], swapped_inst)
                        entry = pkg.get_entry(key2)
                    if entry:
                        entries_to_write.append(entry)
                        
                if entries_to_write:
                    sub_name = sub['name']
                    if not sub_name.lower().endswith('.package'):
                        sub_name += '.package'
                    sub_out_path = os.path.join(tmpdirname, sub_name)
                    write_package(sub_out_path, entries_to_write, package_path)
                    zip_files.append((sub_out_path, sub_name))
                    
            if not zip_files:
                raise ValueError("Could not extract any files for zip")
                
            with zipfile.ZipFile(out_path, 'w', zipfile.ZIP_DEFLATED) as zf:
                for fpath, arcname in zip_files:
                    zf.write(fpath, arcname)
                    
        return out_path
    
    else:
        raise ValueError(f"Unknown mode: {mode}")


def merge_packages(source_paths, out_path):
    """
    Объединяет несколько отдельных .package файлов в один Merge-пак
    по стандартам Sims 4 Studio (с манифестом 0x7FB6AD8A).
    """
    if not source_paths:
        raise ValueError("Не указаны файлы для объединения")
        
    out_dir = os.path.dirname(out_path)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
        
    sub_packages = []
    all_index_entries = []
    written_keys = set()
    
    with open(out_path, 'wb') as dst:
        # Резервируем 96 байт под DBPF заголовок
        dst.write(b'\x00' * 96)
        
        for src_path in source_paths:
            if not os.path.isfile(src_path):
                continue
                
            pkg = open_package(src_path)
            if not pkg:
                continue
                
            base_name = os.path.splitext(os.path.basename(src_path))[0]
            
            # Проверяем, не является ли этот файл уже merge-паком
            manifest_entries = pkg.by_type(MANIFEST_TYPE)
            existing_subs = []
            if manifest_entries:
                try:
                    existing_subs = parse_merge_manifest(pkg.read(manifest_entries[0]))
                except Exception:
                    existing_subs = []
                    
            if existing_subs:
                current_mod_subs = existing_subs
                current_mod_seen = set()
            else:
                current_mod_subs = [{'name': base_name, 'keys': []}]
                current_mod_seen = set()
                
            with open(src_path, 'rb') as src_file:
                for entry in pkg.entries:
                    # Пропускаем манифесты из исходных пакетов
                    if entry.type == MANIFEST_TYPE:
                        continue
                        
                    key_tup = entry.key.as_tuple()
                    
                    if not existing_subs and key_tup not in current_mod_seen:
                        current_mod_seen.add(key_tup)
                        current_mod_subs[0]['keys'].append(key_tup)
                        
                    # Если ресурс с таким ключом еще не записан в новый файл — записываем
                    if key_tup not in written_keys:
                        src_file.seek(entry.offset)
                        raw = src_file.read(entry.filesize)
                        
                        offset = dst.tell()
                        dst.write(raw)
                        
                        inst_hi = (entry.instance >> 32) & 0xFFFFFFFF
                        inst_lo = entry.instance & 0xFFFFFFFF
                        
                        all_index_entries.append((
                            entry.type,
                            entry.group,
                            inst_hi,
                            inst_lo,
                            offset,
                            entry.filesize,
                            entry.memsize,
                            entry.compression,
                            entry.committed,
                            True
                        ))
                        written_keys.add(key_tup)
                        
            sub_packages.extend(current_mod_subs)
            
        if not sub_packages or not all_index_entries:
            raise ValueError("Не удалось извлечь ресурсы из выбранных файлов")
            
        # Формируем единый манифест Sims 4 Studio (0x7FB6AD8A) и сжимаем его zlib (0x5A42), как это делает S4S
        import zlib
        manifest_data = build_merge_manifest(sub_packages)
        compressed_manifest = zlib.compress(manifest_data)
        manifest_offset = dst.tell()
        dst.write(compressed_manifest)
        
        manifest_inst = 0x0000000000000000
        all_index_entries.append((
            MANIFEST_TYPE,
            0x00000000,
            (manifest_inst >> 32) & 0xFFFFFFFF,
            manifest_inst & 0xFFFFFFFF,
            manifest_offset,
            len(compressed_manifest),
            len(manifest_data),
            0x5A42,
            1,
            True
        ))
        
        # Записываем таблицу индекса
        index_pos = dst.tell()
        dst.write(struct.pack('<I', 0)) # flags = 0
        for e in all_index_entries:
            rtype, group, inst_hi, inst_lo, offset, filesize, memsize, comp, comm, is_compressed_flag = e
            # В DBPF 2.1 каждый 32-байтный элемент индекса (с полями comp и comm)
            # ОБЯЗАН иметь установленный старший бит (0x80000000) в filesize,
            # иначе Sims 4 и Sims 4 Studio считают его 28-байтным и ломают чтение таблицы индекса!
            filesize |= 0x80000000
            dst.write(struct.pack('<IIIIIIIHH', rtype, group, inst_hi, inst_lo, offset, filesize, memsize, comp, comm))
            
        index_size = dst.tell() - index_pos
        
        # Возвращаемся в начало и пишем валидный заголовок DBPF
        dst.seek(0)
        header = struct.pack('<4sII 24s I I I 12s I I 28s',
                             MAGIC, 2, 1,
                             b'\x00'*24,
                             len(all_index_entries),
                             0,  # EA DBPF 2.1: offset 40 is 0
                             index_size,
                             b'\x00'*12,
                             3,
                             index_pos,
                             b'\x00'*28)
        dst.write(header)
        
    return out_path


def append_packages_to_merge_package(
    target_package_path: str,
    source_paths: list,
    replace_submods: list = None,
    delete_sources: bool = False,
    backup_dir: str = None,
    rel_path: str = ''
):
    """
    Добавляет выбранные .package файлы в существующий merge-пак (Sims 4 Studio).
    Если заменяются существующие подмоды (replace_submods), их старые записи удаляются.
    Если указан backup_dir, создает резервную копию целевого файла в этой папке.
    Прогресс транслируется в _MERGE_APPEND_PROGRESS.
    """
    if not target_package_path or not os.path.isfile(target_package_path):
        raise ValueError("Целевой файл пакета не найден")

    clean_sources = []
    for sp in (source_paths or []):
        if sp and os.path.isfile(sp):
            try:
                if not os.path.samefile(sp, target_package_path):
                    clean_sources.append(sp)
            except Exception:
                if os.path.abspath(sp).lower() != os.path.abspath(target_package_path).lower():
                    clean_sources.append(sp)

    if not clean_sources:
        raise ValueError("Не выбраны файлы для добавления в пак")

    total_sources = len(clean_sources)
    pkg_basename = os.path.basename(target_package_path)

    _update_merge_append_progress(
        target_package_path,
        running=True,
        stage='starting',
        percent=3,
        total_files=total_sources,
        done_files=0,
        remaining_files=total_sources,
        current_file='',
        package_name=pkg_basename,
        backup_path=None
    )

    with _get_package_write_lock(target_package_path):
        tmp_path = None
        try:
            # 1. Резервная копия (если указана папка)
            backup_path = None
            if backup_dir and str(backup_dir).strip():
                _update_merge_append_progress(
                    target_package_path,
                    stage='backup',
                    percent=6,
                    current_file='Создание резервной копии...'
                )
                try:
                    b_dir = os.path.normpath(str(backup_dir).strip())
                    os.makedirs(b_dir, exist_ok=True)
                    name_root, ext = os.path.splitext(pkg_basename)
                    import datetime
                    ts_str = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
                    backup_filename = f"{name_root}_{ts_str}{ext}"
                    backup_path = os.path.join(b_dir, backup_filename)
                    shutil.copy2(target_package_path, backup_path)
                    _update_merge_append_progress(
                        target_package_path,
                        backup_path=backup_path
                    )
                except Exception as bke:
                    print(f"[MergeAppend] Backup error: {bke}")

            # 2. Открытие целевого пакета и чтение манифеста
            _update_merge_append_progress(
                target_package_path,
                stage='reading_target',
                percent=10,
                current_file='Чтение целевого пака...'
            )
            _evict_dbpf_cache(target_package_path)
            target_pkg = open_package(target_package_path)
            if not target_pkg:
                raise ValueError("Не удалось открыть целевой файл пакета")

            manifest_entries = target_pkg.by_type(MANIFEST_TYPE)
            existing_subs = []
            if manifest_entries:
                try:
                    manifest_data = target_pkg.read(manifest_entries[0])
                    existing_subs = parse_merge_manifest(manifest_data)
                except Exception:
                    existing_subs = []

            target_pkg_stem = os.path.splitext(pkg_basename)[0]
            if not existing_subs:
                # Если пак еще не был merge-паком, делаем его подпакетом
                existing_subs = [{
                    'name': target_pkg_stem,
                    'keys': [e.key.as_tuple() for e in target_pkg.entries if e.type != MANIFEST_TYPE]
                }]

            # 3. Обработка заменяемых подмодов (replace_submods)
            replace_set = {str(n).strip().lower() for n in (replace_submods or []) if n and str(n).strip()}
            remaining_target_subs = []
            replaced_names = []
            for sub in existing_subs:
                sub_name = sub.get('name', '')
                if replace_set and (sub_name.lower() in replace_set or os.path.splitext(sub_name.lower())[0] in replace_set):
                    replaced_names.append(sub_name)
                else:
                    remaining_target_subs.append(sub)

            # Ключи, которые мы сохраняем из оригинального файла
            keys_to_keep_from_target = set()
            for sub in remaining_target_subs:
                keys_to_keep_from_target.update(sub.get('keys', []))

            # 4. Создаем временный файл и пишем в него существующие ресурсы
            _update_merge_append_progress(
                target_package_path,
                stage='copying_existing',
                percent=15,
                current_file='Копирование существующих ресурсов...'
            )

            tmp_path = f"{target_package_path}.append.{os.getpid()}.{threading.get_ident()}.tmp"
            all_index_entries = []
            written_keys = set()
            final_sub_packages = list(remaining_target_subs)

            with open(target_package_path, 'rb') as orig_file, open(tmp_path, 'wb') as dst:
                # 96 байт под DBPF заголовок
                dst.write(b'\x00' * 96)

                # Копируем сохраненные ресурсы целевого пакета
                for entry in target_pkg.entries:
                    if entry.type == MANIFEST_TYPE:
                        continue
                    key_tup = entry.key.as_tuple()
                    if replace_set and key_tup not in keys_to_keep_from_target:
                        continue
                    if key_tup not in written_keys:
                        orig_file.seek(entry.offset)
                        raw = orig_file.read(entry.filesize)
                        if len(raw) != entry.filesize:
                            raise IOError(f"Truncated read from {target_package_path}: expected {entry.filesize}, got {len(raw)}")
                        offset = dst.tell()
                        dst.write(raw)
                        inst_hi = (entry.instance >> 32) & 0xFFFFFFFF
                        inst_lo = entry.instance & 0xFFFFFFFF
                        all_index_entries.append((
                            entry.type,
                            entry.group,
                            inst_hi,
                            inst_lo,
                            offset,
                            entry.filesize,
                            entry.memsize,
                            entry.compression,
                            entry.committed,
                            True
                        ))
                        written_keys.add(key_tup)

                # 5. Добавляем новые пакеты из clean_sources
                for src_idx, src_path in enumerate(clean_sources):
                    src_fname = os.path.basename(src_path)
                    progress_pct = int(25 + (src_idx / max(1, total_sources)) * 60)
                    _update_merge_append_progress(
                        target_package_path,
                        stage='appending_mods',
                        percent=progress_pct,
                        total_files=total_sources,
                        done_files=src_idx,
                        remaining_files=total_sources - src_idx,
                        current_file=src_fname
                    )

                    src_pkg = open_package(src_path)
                    if not src_pkg:
                        continue

                    # Проверяем, не является ли добавляемый файл merge-паком
                    src_manifest = src_pkg.by_type(MANIFEST_TYPE)
                    src_subs = []
                    if src_manifest:
                        try:
                            src_subs = parse_merge_manifest(src_pkg.read(src_manifest[0]))
                        except Exception:
                            src_subs = []

                    single_mode = False
                    if not src_subs:
                        single_mode = True
                        stem = os.path.splitext(src_fname)[0]
                        src_subs = [{'name': stem, 'keys': []}]

                    with open(src_path, 'rb') as s_f:
                        for entry in src_pkg.entries:
                            if entry.type == MANIFEST_TYPE:
                                continue
                            key_tup = entry.key.as_tuple()
                            if single_mode:
                                if key_tup not in src_subs[0]['keys']:
                                    src_subs[0]['keys'].append(key_tup)

                            if key_tup not in written_keys:
                                s_f.seek(entry.offset)
                                raw = s_f.read(entry.filesize)
                                if len(raw) != entry.filesize:
                                    raise IOError(f"Truncated read from {src_path}: expected {entry.filesize}, got {len(raw)}")
                                offset = dst.tell()
                                dst.write(raw)
                                inst_hi = (entry.instance >> 32) & 0xFFFFFFFF
                                inst_lo = entry.instance & 0xFFFFFFFF
                                all_index_entries.append((
                                    entry.type,
                                    entry.group,
                                    inst_hi,
                                    inst_lo,
                                    offset,
                                    entry.filesize,
                                    entry.memsize,
                                    entry.compression,
                                    entry.committed,
                                    True
                                ))
                                written_keys.add(key_tup)

                    final_sub_packages.extend(src_subs)

                # 6. Формируем единый манифест Sims 4 Studio (0x7FB6AD8A)
                _update_merge_append_progress(
                    target_package_path,
                    stage='building_manifest',
                    percent=88,
                    done_files=total_sources,
                    remaining_files=0,
                    current_file='Сборка манифеста...'
                )

                import zlib
                manifest_data = build_merge_manifest(final_sub_packages)
                compressed_manifest = zlib.compress(manifest_data)
                manifest_offset = dst.tell()
                dst.write(compressed_manifest)

                manifest_inst = 0x0000000000000000
                all_index_entries.append((
                    MANIFEST_TYPE,
                    0x00000000,
                    (manifest_inst >> 32) & 0xFFFFFFFF,
                    manifest_inst & 0xFFFFFFFF,
                    manifest_offset,
                    len(compressed_manifest),
                    len(manifest_data),
                    0x5A42,
                    1,
                    True
                ))

                # 7. Записываем таблицу индекса
                _update_merge_append_progress(
                    target_package_path,
                    stage='finalizing',
                    percent=93,
                    current_file='Запись индекса пакета...'
                )

                index_pos = dst.tell()
                dst.write(struct.pack('<I', 0))  # flags = 0
                for e in all_index_entries:
                    rtype, group, inst_hi, inst_lo, offset, filesize, memsize, comp, comm, is_compressed_flag = e
                    filesize |= 0x80000000
                    dst.write(struct.pack('<IIIIIIIHH', rtype, group, inst_hi, inst_lo, offset, filesize, memsize, comp, comm))

                index_size = dst.tell() - index_pos

                # 8. Заголовок DBPF
                dst.seek(0)
                header = struct.pack('<4sII 24s I I I 12s I I 28s',
                                     MAGIC, 2, 1,
                                     b'\x00'*24,
                                     len(all_index_entries),
                                     0,
                                     index_size,
                                     b'\x00'*12,
                                     3,
                                     index_pos,
                                     b'\x00'*28)
                dst.write(header)
                dst.flush()

            # 9. Атомарно заменяем оригинальный файл через os.replace
            _update_merge_append_progress(
                target_package_path,
                stage='replacing_file',
                percent=97,
                current_file='Замена целевого файла...'
            )

            import time
            for attempt in range(15):
                try:
                    _evict_dbpf_cache(target_package_path)
                    os.replace(tmp_path, target_package_path)
                    break
                except (PermissionError, OSError):
                    if attempt == 14:
                        if os.path.exists(tmp_path):
                            try:
                                os.remove(tmp_path)
                            except Exception:
                                pass
                        raise
                    time.sleep(0.2)

            try:
                os.utime(target_package_path, None)
            except Exception:
                pass

            _evict_dbpf_cache(target_package_path)

            # 10. Удаление исходных файлов, если запрошено
            if delete_sources:
                norm_tgt = os.path.normcase(os.path.abspath(target_package_path))
                for sp in clean_sources:
                    try:
                        if os.path.normcase(os.path.abspath(sp)) != norm_tgt and os.path.isfile(sp):
                            os.remove(sp)
                    except Exception as de:
                        print(f"[MergeAppend] Warning: cannot delete source {sp}: {de}")

            # 11. Инвалидация кэшей
            try:
                from .modinfo import invalidate_package_cache
                invalidate_package_cache(target_package_path, rel_path=rel_path)
            except Exception:
                pass
            try:
                from . import cache_db
                cache_db.invalidate_cache(target_package_path)
            except Exception:
                pass

            _update_merge_append_progress(
                target_package_path,
                running=False,
                stage='done',
                percent=100,
                total_files=total_sources,
                done_files=total_sources,
                remaining_files=0,
                current_file='',
                package_name=pkg_basename,
                backup_path=backup_path
            )

            return {
                'success': True,
                'added_count': total_sources,
                'total_submods': len(final_sub_packages),
                'replaced_mods': replaced_names,
                'backup_path': backup_path,
                'backed_up': bool(backup_path)
            }

        except Exception as exc:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass
            _update_merge_append_progress(
                target_package_path,
                running=False,
                stage='error',
                error=str(exc)
            )
            raise


def extract_subpackages_from_merged(package_path, target_sub_names=None, target_instances=None, out_dir=None):
    """
    Извлекает указанные под-моды из merge-пакета (Sims 4 Studio) во временную папку out_dir.
    target_sub_names: коллекция имён под-модов (строки, например, 'Nightcrawler_Hair.package')
    target_instances: коллекция int-инстансов ресурсов (CASP/деформеров), принадлежащих нужному моду
    Возвращает список кортежей [(extracted_file_path, sub_name)].
    """
    if not package_path or not os.path.isfile(package_path):
        return []

    try:
        pkg = open_package(package_path)
    except Exception:
        return []
    if not pkg:
        return []

    manifest_entries = pkg.by_type(MANIFEST_TYPE)
    if not manifest_entries:
        return []

    try:
        manifest_data = pkg.read(manifest_entries[0])
        sub_packages = parse_merge_manifest(manifest_data)
    except Exception:
        return []

    if not sub_packages:
        return []

    if out_dir is None:
        import tempfile
        out_dir = os.path.join(tempfile.gettempdir(), 'sims4_extracted_merged')
    os.makedirs(out_dir, exist_ok=True)

    names_set = set()
    if target_sub_names:
        for s in target_sub_names:
            if s:
                names_set.add(s.strip().lower())
                names_set.add(os.path.splitext(s.strip().lower())[0])

    inst_set = set()
    if target_instances:
        for it in target_instances:
            if it:
                try:
                    val = int(it, 16) if isinstance(it, str) and it.startswith(('0x', '0X')) else int(it)
                    inst_set.add(val)
                except (ValueError, TypeError):
                    pass

    extracted = []
    from .dbpf import ResourceKey

    for sub in sub_packages:
        sub_name = sub.get('name', '').strip()
        if not sub_name:
            continue
        sub_name_low = sub_name.lower()
        sub_stem = os.path.splitext(sub_name_low)[0]

        is_match = False
        if names_set and (sub_name_low in names_set or sub_stem in names_set or any(n in sub_name_low or sub_name_low in n for n in names_set)):
            is_match = True
        elif inst_set:
            for k in sub.get('keys', set()):
                k_inst = k[2]
                swapped = ((k_inst & 0xFFFFFFFF) << 32) | (k_inst >> 32)
                if k_inst in inst_set or swapped in inst_set:
                    is_match = True
                    break

        if not is_match:
            continue

        clean_fname = sub_name if sub_name.lower().endswith('.package') else f"{sub_name}.package"
        clean_fname = "".join(c for c in clean_fname if c.isalnum() or c in (' ', '_', '-', '.', '[', ']', '(', ')')).strip() or 'mod.package'
        if not clean_fname.lower().endswith('.package'):
            clean_fname += '.package'

        out_path = os.path.join(out_dir, clean_fname)

        entries_to_write = []
        for key_tup in sub.get('keys', set()):
            key = ResourceKey(*key_tup)
            entry = pkg.get_entry(key)
            if not entry:
                k_inst = key_tup[2]
                swapped_inst = ((k_inst & 0xFFFFFFFF) << 32) | (k_inst >> 32)
                key2 = ResourceKey(key_tup[0], key_tup[1], swapped_inst)
                entry = pkg.get_entry(key2)
            if entry:
                entries_to_write.append(entry)

        if entries_to_write:
            try:
                write_package(out_path, entries_to_write, package_path)
                extracted.append((out_path, clean_fname))
            except Exception:
                pass

    return extracted

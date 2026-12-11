"""
ts4.polyscan — Модуль поиска высокополигональных 3D-мешей (CAS и Build/Buy Objects).

Выполняет сверхбыстрое многопоточное сканирование всех одиночных модов (.package / .packageoff)
и объединенных паков (Merge-паков с манифестом 0x7FB6AD8A), извлекая точное количество
полигонов (треугольников) и вершин для LOD0 без полной распаковки геометрии.
Поддерживает персистентное инкрементальное кэширование в SQLite (metadata.db).
"""

import os
import time
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Dict, Any, Optional, Tuple

from .dbpf import Package
from .merge import MANIFEST_TYPE, parse_merge_manifest
from .rcol import fast_geom_poly_stats, fast_modl_poly_stats
from . import casp, enums
from . import cache_db

T_CASP = 0x034AEECB
T_GEOM = 0x015A1849
T_OBJD = 0xC0DB5AE7
T_COBJ = 0x319E4F1D
T_MODL = 0x01661233
T_MLOD = 0x01D10F34


def format_size(size_bytes: int) -> str:
    """Форматирование размера файла в человекочитаемый вид."""
    if not size_bytes or size_bytes <= 0:
        return "0 B"
    if size_bytes < 1024:
        return f"{size_bytes} B"
    elif size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    else:
        return f"{size_bytes / (1024 * 1024):.2f} MB"


def get_poly_severity(category: str, poly_count: int) -> str:
    """
    Определяет уровень тяжести меша по количеству полигонов (треугольников) и категории:
      - 'normal'   (🟢 Норма)
      - 'elevated' (🟡 Выше нормы)
      - 'high'     (🟠 Высокий)
      - 'extreme'  (🔴 Экстремальный)
    """
    if category == 'object':
        if poly_count <= 5000:
            return 'normal'
        elif poly_count <= 15000:
            return 'elevated'
        elif poly_count <= 35000:
            return 'high'
        else:
            return 'extreme'
    else:
        # CAS
        if poly_count <= 10000:
            return 'normal'
        elif poly_count <= 25000:
            return 'elevated'
        elif poly_count <= 50000:
            return 'high'
        else:
            return 'extreme'


def _compute_unit_mesh_stats(
    geom_keys_set: set,
    modl_keys_set: set,
    casp_list: list,
    objd_list: list,
    geom_stats_map: Dict[Tuple[int, int, int], Tuple[int, int, int]],
    modl_stats_map: Dict[Tuple[int, int, int], Tuple[int, int, int, int]],
) -> Optional[Dict[str, Any]]:
    """
    Рассчитывает полигоны и вершины LOD0 для одного мода или одного подмода из Merge-пака.
    Возвращает словарь метаданных или None, если 3D-мешей с полигонами > 0 нет.
    """
    unit_geoms = {k: geom_stats_map[k] for k in geom_keys_set if k in geom_stats_map}
    unit_modls = {k: modl_stats_map[k] for k in modl_keys_set if k in modl_stats_map}

    if not unit_geoms and not unit_modls:
        return None

    # 1. Расчет для CAS (GEOM)
    cas_lod0_polys = 0
    cas_lod0_verts = 0
    cas_total_polys = sum(v[1] for v in unit_geoms.values())
    cas_total_verts = sum(v[0] for v in unit_geoms.values())
    best_body_type = 0
    best_casp_instance = None

    if unit_geoms:
        # Пытаемся определить точный набор мешей LOD0 по ссылкам из CASP
        for c_info in casp_list:
            lods = c_info.get('lods') or []
            if not lods:
                continue
            # Сортируем уровни детализации по возрастанию (LOD0 идет первым)
            sorted_lods = sorted(lods, key=lambda x: x.get('level', 99))
            for lod_entry in sorted_lods:
                g_keys = [k for k in lod_entry.get('keys', ()) if k in unit_geoms]
                if g_keys:
                    # Уникальные GEOM этого уровня детализации для данного CASP
                    unique_g = set(g_keys)
                    p_sum = sum(unit_geoms[k][1] for k in unique_g)
                    v_sum = sum(unit_geoms[k][0] for k in unique_g)
                    if p_sum > cas_lod0_polys:
                        cas_lod0_polys = p_sum
                        cas_lod0_verts = v_sum
                        best_body_type = c_info.get('body_type') or 0
                        best_casp_instance = c_info.get('instance')
                    break  # Взяли самый высокий доступный LOD (LOD0) для этого CASP

        # Fallback: если в пакете/подмоде нет CASP (например, отдельный Mesh-пакет) или ссылки внешние
        if cas_lod0_polys <= 0:
            best_g = max(unit_geoms.values(), key=lambda x: x[1])
            cas_lod0_verts, cas_lod0_polys = best_g[0], best_g[1]
            if casp_list:
                best_body_type = casp_list[0].get('body_type') or 0
                best_casp_instance = casp_list[0].get('instance')

    # 2. Расчет для Build/Buy Object (MODL / MLOD)
    obj_lod0_polys = 0
    obj_lod0_verts = 0
    obj_total_polys = sum(v[1] for v in unit_modls.values())
    obj_total_verts = sum(v[0] for v in unit_modls.values())
    best_obj_instance = None

    if unit_modls:
        # Предпочитаем визуальные меши с group == 0x00000000 (исключая теневые меши group == 0x00010000)
        primary_modls = [v for k, v in unit_modls.items() if k[1] == 0]
        if not primary_modls:
            primary_modls = [v for k, v in unit_modls.items() if k[1] != 0x00010000]
        if not primary_modls:
            primary_modls = list(unit_modls.values())

        best_m = max(primary_modls, key=lambda x: x[1])
        obj_lod0_verts, obj_lod0_polys = best_m[0], best_m[1]
        if objd_list:
            best_obj_instance = objd_list[0]
        else:
            best_obj_instance = best_m[3]

    # 3. Определяем итоговую категорию ('cas' или 'object')
    if cas_lod0_polys > 0 and obj_lod0_polys == 0:
        category = 'cas'
    elif obj_lod0_polys > 0 and cas_lod0_polys == 0:
        category = 'object'
    elif cas_lod0_polys >= obj_lod0_polys:
        category = 'cas'
    else:
        category = 'object'

    if category == 'cas':
        poly_count = cas_lod0_polys
        vertex_count = cas_lod0_verts
        total_polys_all_lods = cas_total_polys
        total_verts_all_lods = cas_total_verts
        mesh_count = len(unit_geoms)
        sub_type_label = enums.body_type_ru(best_body_type) if best_body_type else ''
        inst_val = best_casp_instance
    else:
        poly_count = obj_lod0_polys
        vertex_count = obj_lod0_verts
        total_polys_all_lods = obj_total_polys
        total_verts_all_lods = obj_total_verts
        mesh_count = len(unit_modls)
        sub_type_label = 'Build/Buy'
        inst_val = best_obj_instance

    if poly_count <= 0:
        return None

    return {
        'category': category,
        'sub_type_label': sub_type_label,
        'body_type': best_body_type if category == 'cas' else 0,
        'poly_count': int(poly_count),
        'vertex_count': int(vertex_count),
        'total_polys_all_lods': int(total_polys_all_lods),
        'total_verts_all_lods': int(total_verts_all_lods),
        'mesh_count': int(mesh_count),
        'severity': get_poly_severity(category, int(poly_count)),
        'instance_hex': f"0x{inst_val:016X}" if inst_val else '',
    }


def _scan_single_package(task: Tuple[str, str, float, int]) -> Tuple[str, float, int, bool, int, List[Dict[str, Any]]]:
    """
    Парсит один файл .package/.packageoff и возвращает:
    (rel_path, mtime, size, is_merged, submods_count, items_list)
    """
    full_path, rel_path, mtime, fsize = task
    fname = os.path.basename(rel_path)
    items: List[Dict[str, Any]] = []
    is_merged = False
    submods_count = 0

    try:
        pkg = Package(full_path)
    except Exception:
        return (rel_path, mtime, fsize, False, 0, [])

    entries = pkg.entries
    if not entries:
        return (rel_path, mtime, fsize, False, 0, [])

    # 1. Проверяем наличие манифеста Merge-пака
    manifest_entries = [e for e in entries if e.type == MANIFEST_TYPE]
    sub_packages = []

    # 2. Быстрая проверка: есть ли вообще ресурсы мешей GEOM / MODL / MLOD в пакете?
    geom_entries = [e for e in entries if e.type == T_GEOM]
    modl_entries = [e for e in entries if e.type in (T_MODL, T_MLOD) and not (e.type == T_MLOD and e.group == 0x00010000)]

    geom_stats_map: Dict[Tuple[int, int, int], Tuple[int, int, int]] = {}
    modl_stats_map: Dict[Tuple[int, int, int], Tuple[int, int, int, int]] = {}
    casp_by_key: Dict[Tuple[int, int, int], Dict[str, Any]] = {}

    with pkg.open_stream():
        if manifest_entries:
            try:
                raw_man = pkg.read(manifest_entries[0])
                sub_packages = parse_merge_manifest(raw_man)
                if sub_packages:
                    is_merged = True
                    submods_count = len(sub_packages)
            except Exception:
                pass

        if not geom_entries and not modl_entries:
            return (rel_path, mtime, fsize, is_merged, submods_count, [])

        # 3. Извлекаем количество вершин и полигонов из заголовков мешей (последовательно по offset)
        for e in sorted(geom_entries, key=lambda x: x.offset):
            try:
                vc, fc = fast_geom_poly_stats(pkg.read(e))
                if fc > 0 and vc > 0:
                    geom_stats_map[(e.type, e.group, e.instance)] = (vc, fc, e.memsize or e.filesize)
            except Exception:
                pass

        for e in sorted(modl_entries, key=lambda x: x.offset):
            try:
                vc, fc = fast_modl_poly_stats(pkg.read(e))
                if fc > 0 and vc > 0:
                    modl_stats_map[(e.type, e.group, e.instance)] = (vc, fc, e.memsize or e.filesize, e.instance)
            except Exception:
                pass

        if not geom_stats_map and not modl_stats_map:
            return (rel_path, mtime, fsize, is_merged, submods_count, [])

        # 4. Разбираем CASP (если есть GEOM) для точной привязки LOD0 и категории одежды/прически
        if geom_stats_map:
            casp_list = sorted((e for e in entries if e.type == T_CASP), key=lambda x: x.offset)
            for e in casp_list:
                try:
                    cp = casp.parse(pkg.read(e))
                    if cp:
                        casp_by_key[(e.type, e.group, e.instance)] = {
                            'instance': e.instance,
                            'body_type': cp.body_type or 0,
                            'name': cp.name or '',
                            'lods': cp.mesh_keys(),
                        }
                except Exception:
                    pass

    objd_by_key: Dict[Tuple[int, int, int], int] = {}
    if modl_stats_map:
        for e in entries:
            if e.type in (T_OBJD, T_COBJ):
                objd_by_key[(e.type, e.group, e.instance)] = e.instance

    # Карта размеров всех ресурсов пакета для подсчета веса подмода в Merge-паке
    entry_size_map: Dict[Tuple[int, int, int], int] = {}
    if is_merged:
        for e in entries:
            entry_size_map[(e.type, e.group, e.instance)] = e.filesize or e.memsize or 0

    # 5. Если это Merge-пак: рассчитываем статистику отдельно для каждого подмода
    if is_merged and sub_packages:
        assigned_geom_keys = set()
        assigned_modl_keys = set()

        for sub_idx, sub in enumerate(sub_packages):
            sub_name = sub.get('name') or f"Submod #{sub_idx + 1}"
            s_keys = sub.get('keys') or set()

            sub_geoms = {k for k in s_keys if k in geom_stats_map}
            sub_modls = {k for k in s_keys if k in modl_stats_map}

            # Если в CASP подмода есть ссылки на GEOM в этом же пакете, подтягиваем их
            sub_casps = [casp_by_key[k] for k in s_keys if k in casp_by_key]
            for c_info in sub_casps:
                for lod_entry in c_info.get('lods', ()):
                    for gk in lod_entry.get('keys', ()):
                        gk_tup = (gk.type, gk.group, gk.instance)
                        if gk_tup in geom_stats_map:
                            sub_geoms.add(gk_tup)

            # Преобразуем ключи в кортежи внутри sub_casps для _compute_unit_mesh_stats
            norm_sub_casps = []
            for c_info in sub_casps:
                norm_lods = []
                for lod_entry in c_info.get('lods', ()):
                    norm_lods.append({
                        'level': lod_entry.get('level', 0),
                        'keys': [(gk.type, gk.group, gk.instance) for gk in lod_entry.get('keys', ())]
                    })
                norm_sub_casps.append({
                    'instance': c_info['instance'],
                    'body_type': c_info['body_type'],
                    'lods': norm_lods,
                })

            sub_objds = [objd_by_key[k] for k in s_keys if k in objd_by_key]

            assigned_geom_keys.update(sub_geoms)
            assigned_modl_keys.update(sub_modls)

            if not sub_geoms and not sub_modls:
                continue

            stats = _compute_unit_mesh_stats(
                sub_geoms, sub_modls, norm_sub_casps, sub_objds, geom_stats_map, modl_stats_map
            )
            if not stats:
                continue

            sub_size = sum(entry_size_map.get(k, 0) for k in s_keys)
            items.append({
                'key': f"{rel_path}:::{sub_name}:::sub_{sub_idx}",
                'file_path': rel_path,
                'file_name': fname,
                'file_size': fsize,
                'file_size_formatted': format_size(fsize),
                'is_merged': True,
                'submod_name': sub_name,
                'submod_index': sub_idx,
                'submod_size': sub_size,
                'submod_size_formatted': format_size(sub_size) if sub_size > 0 else '',
                'category': stats['category'],
                'sub_type_label': stats['sub_type_label'],
                'body_type': stats['body_type'],
                'poly_count': stats['poly_count'],
                'vertex_count': stats['vertex_count'],
                'total_polys_all_lods': stats['total_polys_all_lods'],
                'total_verts_all_lods': stats['total_verts_all_lods'],
                'mesh_count': stats['mesh_count'],
                'severity': stats['severity'],
                'instance_hex': stats['instance_hex'],
            })

        # Если в Merge-паке остались меши, не привязанные ни к одному подмоду манифеста
        orphan_geoms = set(geom_stats_map.keys()) - assigned_geom_keys
        orphan_modls = set(modl_stats_map.keys()) - assigned_modl_keys
        if (orphan_geoms or orphan_modls) and not items:
            norm_all_casps = []
            for c_info in casp_by_key.values():
                norm_lods = [{
                    'level': l.get('level', 0),
                    'keys': [(gk.type, gk.group, gk.instance) for gk in l.get('keys', ())]
                } for l in c_info.get('lods', ())]
                norm_all_casps.append({
                    'instance': c_info['instance'],
                    'body_type': c_info['body_type'],
                    'lods': norm_lods,
                })
            stats = _compute_unit_mesh_stats(
                orphan_geoms, orphan_modls, norm_all_casps, list(objd_by_key.values()), geom_stats_map, modl_stats_map
            )
            if stats:
                items.append({
                    'key': rel_path,
                    'file_path': rel_path,
                    'file_name': fname,
                    'file_size': fsize,
                    'file_size_formatted': format_size(fsize),
                    'is_merged': True,
                    'submod_name': '',
                    'submod_index': None,
                    'submod_size': 0,
                    'submod_size_formatted': '',
                    'category': stats['category'],
                    'sub_type_label': stats['sub_type_label'],
                    'body_type': stats['body_type'],
                    'poly_count': stats['poly_count'],
                    'vertex_count': stats['vertex_count'],
                    'total_polys_all_lods': stats['total_polys_all_lods'],
                    'total_verts_all_lods': stats['total_verts_all_lods'],
                    'mesh_count': stats['mesh_count'],
                    'severity': stats['severity'],
                    'instance_hex': stats['instance_hex'],
                })

        return (rel_path, mtime, fsize, True, submods_count, items)

    # 6. Одиночный мод (.package / .packageoff)
    norm_all_casps = []
    for c_info in casp_by_key.values():
        norm_lods = [{
            'level': l.get('level', 0),
            'keys': [(gk.type, gk.group, gk.instance) for gk in l.get('keys', ())]
        } for l in c_info.get('lods', ())]
        norm_all_casps.append({
            'instance': c_info['instance'],
            'body_type': c_info['body_type'],
            'lods': norm_lods,
        })

    stats = _compute_unit_mesh_stats(
        set(geom_stats_map.keys()),
        set(modl_stats_map.keys()),
        norm_all_casps,
        list(objd_by_key.values()),
        geom_stats_map,
        modl_stats_map,
    )
    if stats:
        items.append({
            'key': rel_path,
            'file_path': rel_path,
            'file_name': fname,
            'file_size': fsize,
            'file_size_formatted': format_size(fsize),
            'is_merged': False,
            'submod_name': None,
            'submod_index': None,
            'submod_size': 0,
            'submod_size_formatted': '',
            'category': stats['category'],
            'sub_type_label': stats['sub_type_label'],
            'body_type': stats['body_type'],
            'poly_count': stats['poly_count'],
            'vertex_count': stats['vertex_count'],
            'total_polys_all_lods': stats['total_polys_all_lods'],
            'total_verts_all_lods': stats['total_verts_all_lods'],
            'mesh_count': stats['mesh_count'],
            'severity': stats['severity'],
            'instance_hex': stats['instance_hex'],
        })

    return (rel_path, mtime, fsize, False, 0, items)


class HighPolyScanner:
    """Асинхронный многопоточный сканер высокополигональных мешей."""

    def __init__(self):
        self._lock = threading.Lock()
        self.running = False
        self.cancel_requested = False
        self.status = "idle"
        self.stage = ""
        self.progress = 0
        self.total_files = 0
        self.processed_files = 0
        self.current_file = ""
        self.start_time = 0.0
        self.elapsed_time = 0.0
        self.last_scanned = 0.0
        self.last_scanned_formatted = ""
        self.merged_packages_count = 0
        self.merged_submods_count = 0
        self.items: List[Dict[str, Any]] = []
        self.stats: Dict[str, Any] = {
            'total_mesh_mods': 0,
            'total_mesh_items': 0,
            'cas_count': 0,
            'object_count': 0,
            'normal_count': 0,
            'elevated_count': 0,
            'high_count': 0,
            'extreme_count': 0,
            'over_100k_count': 0,
            'max_polys': 0,
            'elapsed_time': 0.0,
        }
        self._restore_from_db()

    def _restore_from_db(self):
        try:
            saved = cache_db.get_polyscan_last_scan()
            if saved and saved.get('last_scanned'):
                self.last_scanned = float(saved['last_scanned'])
                self.last_scanned_formatted = saved.get('last_scanned_formatted') or ''
                self.total_files = int(saved.get('total_files') or 0)
                self.merged_packages_count = int(saved.get('merged_packages_count') or 0)
                self.merged_submods_count = int(saved.get('merged_submods_count') or 0)
                self.elapsed_time = float(saved.get('elapsed_time') or 0.0)
                if saved.get('stats'):
                    self.stats.update(saved['stats'])
                self.items = saved.get('items') or []
                self._recalc_stats_unlocked()
                self.status = "finished"
        except Exception as e:
            print(f"[PolyScan] Failed to restore previous scan from DB: {e}")

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            if not self.running and self.last_scanned <= 0:
                self._restore_from_db()
            elapsed = (time.time() - self.start_time) if self.running else self.elapsed_time
            return {
                'running': self.running,
                'status': self.status,
                'stage': self.stage,
                'progress': self.progress,
                'total_files': self.total_files,
                'processed_files': self.processed_files,
                'current_file': self.current_file,
                'elapsed_time': round(elapsed, 1),
                'last_scanned': self.last_scanned,
                'last_scanned_formatted': self.last_scanned_formatted,
                'has_past_scan': self.last_scanned > 0,
                'merged_packages_count': self.merged_packages_count,
                'merged_submods_count': self.merged_submods_count,
                'stats': dict(self.stats),
            }

    def get_results(self) -> Dict[str, Any]:
        with self._lock:
            if not self.running and self.last_scanned <= 0:
                self._restore_from_db()
            return {
                'status': self.status,
                'last_scanned': self.last_scanned,
                'last_scanned_formatted': self.last_scanned_formatted,
                'total_files': self.total_files,
                'merged_packages_count': self.merged_packages_count,
                'merged_submods_count': self.merged_submods_count,
                'stats': dict(self.stats),
                'items': list(self.items),
            }

    def remove_deleted_target(self, rel_path: str, submod_name: Optional[str] = None, submod_index: Optional[int] = None):
        """Удаляет мод или подмод из текущих результатов и обновляет кэш SQLite."""
        norm_rel = (rel_path or '').replace('\\', '/').strip().lower()
        if not norm_rel:
            return
        with self._lock:
            new_items = []
            for it in self.items:
                it_path = (it.get('file_path') or '').replace('\\', '/').strip().lower()
                if it_path != norm_rel:
                    new_items.append(it)
                    continue
                if submod_name:
                    if submod_index is not None and it.get('submod_index') is not None:
                        if int(it.get('submod_index')) == int(submod_index):
                            continue
                    if (it.get('submod_name') or '').strip().lower() == submod_name.strip().lower():
                        continue
                    new_items.append(it)
                else:
                    # Удален весь файл целиком
                    continue
            self.items = new_items
            self._recalc_stats_unlocked()
            if self.last_scanned > 0:
                try:
                    cache_db.save_polyscan_last_scan(
                        self.last_scanned,
                        self.total_files,
                        self.merged_packages_count,
                        self.merged_submods_count,
                        self.stats,
                        self.items,
                    )
                except Exception:
                    pass

    def _recalc_stats_unlocked(self):
        cas_cnt = 0
        obj_cnt = 0
        norm_cnt = 0
        elev_cnt = 0
        high_cnt = 0
        ext_cnt = 0
        over_100k_cnt = 0
        max_p = 0
        for it in self.items:
            p = int(it.get('poly_count') or 0)
            if p > 100000:
                over_100k_cnt += 1
            if p > max_p:
                max_p = p
            cat = it.get('category') or 'cas'
            if cat == 'object':
                obj_cnt += 1
            else:
                cas_cnt += 1
            sev = it.get('severity') or get_poly_severity(cat, p)
            if sev == 'extreme':
                ext_cnt += 1
            elif sev == 'high':
                high_cnt += 1
            elif sev == 'elevated':
                elev_cnt += 1
            else:
                norm_cnt += 1

        self.stats = {
            'total_mesh_mods': len(self.items),
            'total_mesh_items': len(self.items),
            'cas_count': cas_cnt,
            'object_count': obj_cnt,
            'normal_count': norm_cnt,
            'elevated_count': elev_cnt,
            'high_count': high_cnt,
            'extreme_count': ext_cnt,
            'over_100k_count': over_100k_cnt,
            'max_polys': max_p,
            'elapsed_time': round(self.elapsed_time, 1),
        }

    def cancel(self):
        with self._lock:
            if self.running:
                self.cancel_requested = True
                self.status = "cancelled"

    def reset_cached_state(self):
        with self._lock:
            self.last_scanned = 0.0
            self.last_scanned_formatted = ""
            self.total_files = 0
            self.merged_packages_count = 0
            self.merged_submods_count = 0
            self.elapsed_time = 0.0
            self.items = []
            self._recalc_stats_unlocked()
            if not self.running:
                self.status = "idle"


    def start_scan(self, mods_dir: str) -> bool:
        with self._lock:
            if self.running:
                return False
            self.running = True
            self.cancel_requested = False
            self.status = "scanning"
            self.stage = "Поиск файлов..."
            self.progress = 0
            self.processed_files = 0
            self.total_files = 0
            self.current_file = ""
            self.start_time = time.time()

        t = threading.Thread(target=self._run_scan, args=(mods_dir,), daemon=True)
        t.start()
        return True

    def _run_scan(self, mods_dir: str):
        try:
            self.start_time = time.time()
            if not mods_dir or not os.path.isdir(mods_dir):
                with self._lock:
                    self.running = False
                    self.status = "error"
                    self.stage = "Папка Mods не найдена"
                return

            pkg_tasks: List[Tuple[str, str, float, int]] = []
            for root, dirs, files in os.walk(mods_dir):
                if self.cancel_requested:
                    break
                dirs[:] = [d for d in dirs if not d.startswith('.')]
                for f in files:
                    if f.startswith('.'):
                        continue
                    low = f.lower()
                    if low.endswith('.package') or low.endswith('.packageoff'):
                        full_p = os.path.join(root, f)
                        try:
                            st = os.stat(full_p)
                            rel_p = os.path.relpath(full_p, mods_dir).replace('\\', '/')
                            pkg_tasks.append((full_p, rel_p, st.st_mtime, st.st_size))
                        except OSError:
                            pass

            if self.cancel_requested:
                with self._lock:
                    self.running = False
                    self.status = "cancelled"
                return

            total = len(pkg_tasks)
            with self._lock:
                self.total_files = total
                self.stage = "Проверка кэша SQLite..."
                self.progress = 5

            cache_lookup_entries = [(t[1], t[2], t[3]) for t in pkg_tasks]
            cached_map = cache_db.get_polyscan_cache_batch(cache_lookup_entries)

            all_items: List[Dict[str, Any]] = []
            merged_pkgs = 0
            merged_subs = 0
            tasks_to_parse: List[Tuple[str, str, float, int]] = []

            for full_p, rel_p, mtime, fsize in pkg_tasks:
                c_entry = cached_map.get(rel_p)
                if c_entry is not None:
                    if c_entry.get('is_merged'):
                        merged_pkgs += 1
                        merged_subs += int(c_entry.get('submods_count') or 0)
                    c_items = c_entry.get('items') or []
                    if c_items:
                        all_items.extend(c_items)
                else:
                    tasks_to_parse.append((full_p, rel_p, mtime, fsize))

            cached_count = total - len(tasks_to_parse)
            with self._lock:
                self.processed_files = cached_count
                self.progress = int(5 + (cached_count / max(1, total)) * 90)
                self.stage = "Анализ 3D-мешей и полигонов..."

            if tasks_to_parse and not self.cancel_requested:
                max_workers = min(8, (os.cpu_count() or 4))
                db_batch = []
                now_ts = time.time()

                with ThreadPoolExecutor(max_workers=max_workers) as pool:
                    futures = {pool.submit(_scan_single_package, t): t for t in tasks_to_parse}
                    for fut in as_completed(futures):
                        if self.cancel_requested:
                            break
                        task_info = futures[fut]
                        try:
                            rel_p, mtime, fsize, is_m, sub_cnt, parsed_items = fut.result()
                            if is_m:
                                merged_pkgs += 1
                                merged_subs += sub_cnt
                            if parsed_items:
                                all_items.extend(parsed_items)
                            db_batch.append((
                                rel_p,
                                mtime,
                                fsize,
                                1 if is_m else 0,
                                sub_cnt,
                                cache_db._safe_json_dumps(parsed_items),
                                now_ts
                            ))
                            if len(db_batch) >= 150:
                                cache_db.save_polyscan_cache_batch(db_batch)
                                db_batch.clear()
                        except Exception:
                            pass

                        with self._lock:
                            self.processed_files += 1
                            self.current_file = os.path.basename(task_info[1])
                            self.progress = int(5 + (self.processed_files / max(1, total)) * 90)

                if db_batch and not self.cancel_requested:
                    cache_db.save_polyscan_cache_batch(db_batch)
                    db_batch.clear()

            if self.cancel_requested:
                with self._lock:
                    self.running = False
                    self.status = "cancelled"
                return

            # Сортируем по убыванию полигонов по умолчанию
            all_items.sort(key=lambda x: (int(x.get('poly_count') or 0), int(x.get('vertex_count') or 0)), reverse=True)

            finish_ts = time.time()
            elapsed = finish_ts - self.start_time
            formatted_ts = time.strftime('%d.%m.%Y %H:%M', time.localtime(finish_ts))

            with self._lock:
                was_rescan = bool(self.last_scanned > 0)
                self.items = all_items
                self.merged_packages_count = merged_pkgs
                self.merged_submods_count = merged_subs
                self.elapsed_time = round(elapsed, 1)
                self.last_scanned = finish_ts
                self.last_scanned_formatted = formatted_ts
                self._recalc_stats_unlocked()
                self.progress = 100
                self.stage = "Завершено"
                self.current_file = ""
                self.status = "finished"
                self.running = False

            cache_db.save_polyscan_last_scan(
                finish_ts,
                total,
                merged_pkgs,
                merged_subs,
                self.stats,
                all_items,
            )

            try:
                from ts4 import history
                history.log_action(
                    action_type='polyscan_rescan' if was_rescan else 'polyscan_scan',
                    category='tags',
                    title='Пересканирование высокополигональных модов' if was_rescan else 'Сканирование высокополигональных модов',
                    target_path=mods_dir,
                    target_full_path=mods_dir,
                    target_name=os.path.basename(mods_dir) or 'Mods',
                    details={
                        'total_scanned': total,
                        'items_count': len(all_items),
                        'high_count': self.stats.get('high_count', 0),
                        'extreme_count': self.stats.get('extreme_count', 0),
                        'elapsed_sec': round(elapsed, 1),
                        'is_rescan': was_rescan,
                    },
                    status='success'
                )
            except Exception as he:
                print(f"[PolyScan] Warning: Failed to log scan history: {he}")

        except Exception as e:
            print(f"[PolyScan] Error in _run_scan: {e}")
            with self._lock:
                self.running = False
                self.status = "error"
                self.stage = str(e)


poly_scanner = HighPolyScanner()

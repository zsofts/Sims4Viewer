"""
ts4.overrides — Поиск дефолтных замен (Default Replacements / Overrides) в папке Mods.

Многопоточный инкрементальный сканер (.package / .packageoff и Merge-паков с манифестом 0x7FB6AD8A):
  1. Игровые TGI-замены ('game_override'): точное совпадение (Type, Group, Instance) с индексом игры
     (с фильтрацией миниатюр, тюнинга/UI и байт-в-байт неизменённых EA-копий DDS/текстур).
  2. Кандидаты по имени ('name_candidate'): моды с явными маркерами Default / Override / Replacement
     в имени файла или CASP (исключая Non-Default).

Вычисляет конфликты между активными модами, заменяющими одинаковые TGI, определяет приоритет загрузки
по Resource.cfg и алфавиту (в Sims 4 побеждает загруженный первым) и отмечает моды,
находящиеся вне папки Overrides (например, занесённые вместе со скачанными симами).
"""

import os
import re
import time
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Dict, Any, Optional, Tuple, Set

from .dbpf import open_package
from .merge import MANIFEST_TYPE, parse_merge_manifest
from . import casp, enums, gameindex, cache_db

SCANNER_LOGIC_VERSION = 4

# Ресурсы, которые НЕ относятся к дефолтным визуальным заменам (тюнинг XML, SimData, Scaleform UI/Экран загрузки)
IGNORED_OVERRIDE_TYPES = frozenset((
    0x03B33DDF,  # ITUN / Module / Snippet / Interaction Tuning XML
    0xE882D22F,  # Interaction Tuning
    0x6017E896,  # Tuning / XML
    0x0C772E27,  # LootAction / Buff / Trait Tuning
    0xCB5FDDC7,  # Aspiration / Objective Tuning
    0x545AC67A,  # SimData
    0x62ECC59A,  # GFX / Scaleform UI & Loading Screen
))

DDS_TYPES = frozenset((enums.T_DDS, enums.T_DDS_RAW))
THUMBNAIL_TYPES = frozenset(enums.THUMBNAIL_TYPES)
OBJECT_WORLD_TYPES = frozenset((
    enums.T_MODL, enums.T_MLOD, enums.T_OBJD, enums.T_COBJ, enums.T_CWAL, enums.T_CFLR
))
CAS_SUPPORT_TYPES = frozenset((
    enums.T_CASP, enums.T_GEOM, enums.T_RMAP, enums.T_DEFORMER_MAP,
    enums.T_SIM_MODIFIER, enums.T_CAS_PRESET, enums.T_BLEND_GEOMETRY, enums.T_SCULPT
))

_OVERRIDE_DIR_NAMES = frozenset((
    'overrides', 'override', 'default', 'defaults', 'default replacements',
    'default_replacements', 'замены', 'дефолт', 'дефолты'
))

_KNOWN_NUDE_INSTANCES = frozenset((
    0x198C, 0x199B, 0x19A2, 0x19A0, 0x19AE, 0x199D, 0x1990, 0x19A3, 0x198F,
    0x46BD7, 0x46BD9, 0x30460, 0x169CA, 0x13DF4, 0x5635, 0x13DF5, 0x563A, 0x5602,
    0x47C51, 0x22F87, 0x206C7, 0x22F88, 0x206CC, 0x206D2, 0x45585, 0x45587, 0x45588,
))

_RE_PACK_CODE = re.compile(r'^(?:Delta/)?((?:EP|GP|SP|FP)\d{2})/', re.IGNORECASE)
_RE_NON_DEFAULT = re.compile(r'non[-_\s]?default', re.IGNORECASE)


def has_override_or_default_in_name(name: str) -> bool:
    """True, если в имени файла/подмода встречается Override, DEFAULT или Replacement (исключая Non-Default)."""
    low = (name or '').lower()
    if not low:
        return False
    cleaned = _RE_NON_DEFAULT.sub('', low)
    return ('override' in cleaned) or ('default' in cleaned) or ('replacement' in cleaned)

MAX_STORED_KEYS_PER_ITEM = 1000
MAX_SAMPLE_TARGETS = 10

_DEFAULT_RESOURCE_CFG_PATTERNS = (
    '*.package',
    '*/*.package',
    '*/*/*.package',
    '*/*/*/*.package',
    '*/*/*/*/*.package',
    '*/*/*/*/*/*.package',
)


def format_size(size_bytes: int) -> str:
    if not size_bytes or size_bytes <= 0:
        return "0 B"
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    return f"{size_bytes / (1024 * 1024):.2f} MB"


def is_in_overrides_folder(rel_path: str, custom_folder: str = '') -> bool:
    """
    Возвращает True, если файл находится внутри пользовательской папки Overrides
    (или авто-определяемой папки Overrides / Default, если пользовательская не задана).
    """
    norm = (rel_path or '').replace('\\', '/').strip('/').lower()
    cf = (custom_folder or '').replace('\\', '/').strip('/').lower()
    if cf:
        return norm.startswith(cf + '/')
    parts = [p.strip() for p in norm.split('/')[:-1] if p.strip()]
    for part in parts:
        if part in _OVERRIDE_DIR_NAMES or 'override' in part:
            return True
    return False


def _extract_pack_label(game_pkg_rel: str) -> str:
    norm = (game_pkg_rel or '').replace('\\', '/')
    m = _RE_PACK_CODE.match(norm)
    if m:
        return m.group(1).upper()
    if norm.lower().startswith('data/'):
        return 'Base Game'
    return norm.split('/', 1)[0] or 'Game'


def _classify_game_override_category(
    rel_path: str,
    unit_name: str,
    matched_types: Set[int],
    casp_infos: List[Dict[str, Any]],
    pack_labels: Set[str],
) -> str:
    hint = f"{rel_path} {unit_name}".lower()

    # 1. Животные (питомцы)
    for c in casp_infos:
        if int(c.get('species') or 1) != 1:
            return 'pets'
    if any(w in hint for w in ('pet-', 'pet_', '-cat-', '-dog-', '-horse-', '-goat-', '-sheep-', 'werewolf')):
        if pack_labels & {'EP04', 'EP11', 'EP14', 'GP12'} or any(w in hint for w in ('cat', 'dog', 'horse', 'goat', 'sheep', 'pet')):
            return 'pets'

    # 2. Глаза
    for c in casp_infos:
        bt = (c.get('body_type_name') or '').lower()
        cname = (c.get('name') or '').lower()
        if bt == 'eyecolor' or 'eyecolor' in cname:
            return 'eyes'
    if 'eye' in hint and enums.T_CASP in matched_types:
        return 'eyes'

    # 3. Тело и ноги (стопы, нижняя/верхняя часть тела, nude части)
    for c in casp_infos:
        bt = (c.get('body_type_name') or '').lower()
        cname = (c.get('name') or '').lower()
        inst = int(c.get('instance') or 0)
        if bt in ('shoes', 'bottom', 'top', 'body'):
            if '_nude' in cname or 'nude' in cname or inst in _KNOWN_NUDE_INSTANCES or any(w in hint for w in ('feet', 'bottom', 'body', 'bode', 'allure')):
                return 'body_feet'
    if enums.T_GEOM in matched_types and not (OBJECT_WORLD_TYPES & matched_types):
        if any(w in hint for w in ('feet', 'foot', 'bottom', 'body', 'bode', 'allure', 'toe', 'top')):
            return 'body_feet'

    # 5. Ресницы / волосы / брови / бороды
    for c in casp_infos:
        bt = (c.get('body_type_name') or '').lower()
        if bt in ('hair', 'eyebrows', 'facialhair', 'mascara'):
            return 'hair_lashes'
    if enums.T_GEOM in matched_types and any(w in hint for w in ('lash', 'eyelash', 'hair', 'brow')):
        return 'hair_lashes'

    # 6. Кожа, скинтоны, зубы, родинки, веснушки
    if enums.T_TONE in matched_types:
        return 'skin_details'
    for c in casp_infos:
        bt = (c.get('body_type_name') or '').lower()
        if any(k in bt for k in ('skindetail', 'freckles', 'mole', 'dimple', 'crease', 'teeth', 'birthmark', 'scar', 'stretchmark')):
            return 'skin_details'
    if (enums.T_RLE2 in matched_types or enums.T_LRLE in matched_types) and not (OBJECT_WORLD_TYPES & matched_types):
        if any(w in hint for w in ('skin', 'smoothish', 'face', 'body', 'teeth', 'mole', 'freckle', 'detail', 'overlay', 'headlight')):
            return 'skin_details'

    # 7. Объекты / BuildBuy / мир / VFX / CAS-комнаты
    if (OBJECT_WORLD_TYPES & matched_types) or (
        DDS_TYPES & matched_types and not (CAS_SUPPORT_TYPES & matched_types) and enums.T_RLE2 not in matched_types
    ):
        return 'objects_world'

    # 8. Остальной CAS (одежда, пресеты, слайдеры, аксессуары)
    if CAS_SUPPORT_TYPES & matched_types or enums.T_RLE2 in matched_types or enums.T_LRLE in matched_types or enums.T_RLES in matched_types:
        return 'cas_other'

    return 'objects_world'


def _parse_casp_summary(pkg, entry, kg: int, ki: int) -> Optional[Dict[str, Any]]:
    try:
        p = casp.parse(pkg.read(entry))
        return {
            'name': (p.name or '').strip(),
            'body_type': int(getattr(p, 'body_type', 0) or 0),
            'body_type_name': getattr(p, 'body_type_name', '') or enums.body_type_name(getattr(p, 'body_type', 0)),
            'species': int(getattr(p, 'species', 1) or 1),
            'composition_method': int(getattr(p, 'composition_method', 0) or 0),
            'group': kg,
            'instance': ki,
        }
    except Exception:
        return None


def _inspect_unit(
    pkg,
    entries,
    rel_path: str,
    fname: str,
    fsize: int,
    unit_size: int,
    is_merged: bool,
    submod_name: Optional[str],
    submod_index: Optional[int],
    game_index,
    game_tgi_lookup: Optional[Dict[Tuple[int, int, int], Tuple[int, int]]],
    custom_overrides_folder: str = '',
) -> Optional[Dict[str, Any]]:
    is_disabled = rel_path.lower().endswith('.packageoff')
    unit_label = submod_name or fname
    in_overrides = is_in_overrides_folder(rel_path, custom_overrides_folder)

    matched_types: Set[int] = set()
    matched_packs: Set[str] = set()
    casp_infos: List[Dict[str, Any]] = []
    casp_entries = []
    sample_targets: List[str] = []
    seen_targets: Set[str] = set()
    override_keys: List[str] = []
    seen_okeys: Set[str] = set()

    has_cas_or_obj_preview = is_merged

    def add_target(label: str):
        if label and label not in seen_targets and len(sample_targets) < MAX_SAMPLE_TARGETS:
            seen_targets.add(label)
            sample_targets.append(label)

    def add_okey(t: int, g: int, i: int):
        if len(override_keys) >= MAX_STORED_KEYS_PER_ITEM:
            return
        ks = f"{t:08x}:{g:08x}:{i:016x}"
        if ks not in seen_okeys:
            seen_okeys.add(ks)
            override_keys.append(ks)

    # 1. Ищем точные совпадения по TGI игры без лишней распаковки обычных CC-ресурсов
    for e in entries:
        kt = int(e.key.type)
        kg = int(e.key.group) & 0xFFFFFFFF
        ki = int(e.key.instance) & 0xFFFFFFFFFFFFFFFF
        if kt in THUMBNAIL_TYPES or kt == MANIFEST_TYPE or kt in IGNORED_OVERRIDE_TYPES:
            continue

        if kt == enums.T_CASP:
            has_cas_or_obj_preview = True
            casp_entries.append((e, kg, ki))
        elif kt in OBJECT_WORLD_TYPES:
            has_cas_or_obj_preview = True

        if game_tgi_lookup is not None:
            hit = game_tgi_lookup.get((kt, kg, ki))
            if hit is not None:
                pkg_idx, game_memsize = hit
                # Отсеиваем неизмененные EA DDS иконки (частый false-positive у геймплейных модов)
                if kt in DDS_TYPES and int(e.memsize) == int(game_memsize):
                    try:
                        mod_bytes = pkg.read(e)
                        game_bytes = game_index.read(e.key)
                        if mod_bytes and game_bytes and mod_bytes == game_bytes:
                            continue
                    except Exception:
                        pass

                matched_types.add(kt)
                pack_lbl = _extract_pack_label(game_index.packages[pkg_idx]) if pkg_idx < len(game_index.packages) else 'Game'
                matched_packs.add(pack_lbl)
                add_okey(kt, kg, ki)

                if kt == enums.T_CASP and len(casp_infos) < 12:
                    parsed_casp = _parse_casp_summary(pkg, e, kg, ki)
                    if parsed_casp is not None:
                        casp_infos.append(parsed_casp)
                        lbl = parsed_casp['name'] or f"CASP 0x{ki:x}"
                        if parsed_casp['body_type_name']:
                            lbl = f"{lbl} ({parsed_casp['body_type_name']})"
                        add_target(lbl)
                        continue
                rname = enums.RESOURCE_NAMES.get(kt, f"0x{kt:08X}")
                add_target(f"{rname} 0x{ki:x} [{pack_lbl}]")

    if override_keys:
        cat = _classify_game_override_category(rel_path, unit_label, matched_types, casp_infos, matched_packs)
        sorted_packs = sorted(matched_packs, key=lambda x: (x != 'Base Game', x))
        first_inst = ''
        if casp_infos:
            first_inst = f"0x{casp_infos[0]['instance']:x}"
        name_match = has_override_or_default_in_name(unit_label) or (is_merged and has_override_or_default_in_name(fname))
        return {
            'key': f"{rel_path}:::{submod_name}" if (is_merged and submod_name) else rel_path,
            'file_path': rel_path,
            'file_name': fname,
            'file_size': fsize,
            'file_size_formatted': format_size(fsize),
            'is_merged': is_merged,
            'submod_name': submod_name,
            'submod_index': submod_index,
            'submod_size': unit_size if is_merged else 0,
            'submod_size_formatted': format_size(unit_size) if (is_merged and unit_size > 0) else '',
            'is_disabled': is_disabled,
            'in_overrides_folder': in_overrides,
            'override_kind': 'game_override',
            'category': cat,
            'name_match': name_match,
            'matched_count': len(seen_okeys),
            'game_packs': sorted_packs[:6],
            'sample_targets': sample_targets,
            'can_preview_3d': has_cas_or_obj_preview,
            'instance_hex': first_inst,
            'override_keys': override_keys,
        }

    # 2. Кандидаты по имени файла/подмода: содержит Override или DEFAULT (кроме Non-Default)
    has_name_override = has_override_or_default_in_name(unit_label)
    if has_name_override:
        all_casp_infos: List[Dict[str, Any]] = []
        if casp_entries:
            for ce, kg, ki in casp_entries[:4]:
                parsed_c = _parse_casp_summary(pkg, ce, kg, ki)
                if parsed_c is not None:
                    all_casp_infos.append(parsed_c)

        cand_samples: List[str] = []
        seen_cs: Set[str] = set()
        for c in all_casp_infos:
            lbl = c.get('name') or ''
            if lbl and c.get('body_type_name'):
                lbl = f"{lbl} ({c['body_type_name']})"
            if lbl and lbl not in seen_cs and len(cand_samples) < MAX_SAMPLE_TARGETS:
                seen_cs.add(lbl)
                cand_samples.append(lbl)
        if not cand_samples:
            cand_samples.append(unit_label)
        first_inst = ''
        if all_casp_infos:
            first_inst = f"0x{all_casp_infos[0]['instance']:x}"
        return {
            'key': f"{rel_path}:::{submod_name}" if (is_merged and submod_name) else rel_path,
            'file_path': rel_path,
            'file_name': fname,
            'file_size': fsize,
            'file_size_formatted': format_size(fsize),
            'is_merged': is_merged,
            'submod_name': submod_name,
            'submod_index': submod_index,
            'submod_size': unit_size if is_merged else 0,
            'submod_size_formatted': format_size(unit_size) if (is_merged and unit_size > 0) else '',
            'is_disabled': is_disabled,
            'in_overrides_folder': in_overrides,
            'override_kind': 'name_candidate',
            'category': 'name_candidate',
            'name_match': True,
            'matched_count': 1,
            'game_packs': ['Name Match'],
            'sample_targets': cand_samples,
            'can_preview_3d': has_cas_or_obj_preview,
            'instance_hex': first_inst,
            'override_keys': [],
        }

    return None


def _scan_single_package(
    task: Tuple[str, str, float, int],
    game_index,
    game_tgi_lookup: Optional[Dict[Tuple[int, int, int], Tuple[int, int]]],
    custom_overrides_folder: str = '',
) -> Tuple[str, float, int, bool, int, List[Dict[str, Any]]]:
    full_path, rel_path, mtime, fsize = task
    fname = os.path.basename(full_path)
    items: List[Dict[str, Any]] = []

    try:
        pkg = open_package(full_path)
    except Exception:
        return (rel_path, mtime, fsize, False, 0, items)
    if pkg is None:
        return (rel_path, mtime, fsize, False, 0, items)

    entries = pkg.entries
    manifest_entry = next((e for e in entries if e.key.type == MANIFEST_TYPE), None)

    if manifest_entry is not None:
        sub_packages = []
        try:
            sub_packages = parse_merge_manifest(pkg.read(manifest_entry)) or []
        except Exception:
            sub_packages = []

        if sub_packages:
            entry_by_key = {}
            for e in entries:
                if e.key.type in THUMBNAIL_TYPES or e.key.type == MANIFEST_TYPE:
                    continue
                k = (int(e.key.type), int(e.key.group) & 0xFFFFFFFF, int(e.key.instance) & 0xFFFFFFFFFFFFFFFF)
                entry_by_key[k] = e

            assigned_keys: Set[Tuple[int, int, int]] = set()
            for sub_idx, sub in enumerate(sub_packages):
                sub_name = sub.get('name') or f"Submod {sub_idx + 1}"
                sub_entries = []
                sub_size = 0
                for kt_tuple in (sub.get('keys') or ()):
                    k_norm = (int(kt_tuple[0]), int(kt_tuple[1]) & 0xFFFFFFFF, int(kt_tuple[2]) & 0xFFFFFFFFFFFFFFFF)
                    assigned_keys.add(k_norm)
                    ent = entry_by_key.get(k_norm)
                    if ent is not None:
                        sub_entries.append(ent)
                        sub_size += int(getattr(ent, 'filesize', 0) or 0)
                if sub_entries:
                    res = _inspect_unit(
                        pkg, sub_entries, rel_path, fname, fsize, sub_size,
                        True, sub_name, sub_idx, game_index, game_tgi_lookup,
                        custom_overrides_folder=custom_overrides_folder,
                    )
                    if res is not None:
                        items.append(res)

            orphan_entries = [e for k, e in entry_by_key.items() if k not in assigned_keys]
            if orphan_entries and not items:
                res = _inspect_unit(
                    pkg, orphan_entries, rel_path, fname, fsize, fsize,
                    True, '', None, game_index, game_tgi_lookup,
                    custom_overrides_folder=custom_overrides_folder,
                )
                if res is not None:
                    items.append(res)

            if not items and has_override_or_default_in_name(fname):
                items.append({
                    'key': rel_path,
                    'file_path': rel_path,
                    'file_name': fname,
                    'file_size': fsize,
                    'file_size_formatted': format_size(fsize),
                    'is_merged': True,
                    'submod_name': None,
                    'submod_index': None,
                    'submod_size': 0,
                    'submod_size_formatted': '',
                    'is_disabled': rel_path.lower().endswith('.packageoff'),
                    'in_overrides_folder': is_in_overrides_folder(rel_path, custom_overrides_folder),
                    'override_kind': 'name_candidate',
                    'category': 'name_candidate',
                    'name_match': True,
                    'matched_count': 1,
                    'game_packs': ['Name Match'],
                    'sample_targets': [fname],
                    'can_preview_3d': True,
                    'instance_hex': '',
                    'override_keys': [],
                })

            return (rel_path, mtime, fsize, True, len(sub_packages), items)

    res = _inspect_unit(
        pkg, entries, rel_path, fname, fsize, fsize,
        False, None, None, game_index, game_tgi_lookup,
        custom_overrides_folder=custom_overrides_folder,
    )
    if res is not None:
        items.append(res)
    return (rel_path, mtime, fsize, False, 0, items)


def _glob_to_regex(pattern: str) -> re.Pattern:
    pat = (pattern or '').replace('\\', '/').strip().lstrip('/')
    out = ['^']
    for ch in pat:
        if ch == '*':
            out.append('[^/]*')
        elif ch == '?':
            out.append('[^/]')
        else:
            out.append(re.escape(ch))
    out.append('$')
    return re.compile(''.join(out), re.IGNORECASE)


def _parse_resource_cfg(mods_dir: Optional[str]) -> List[Tuple[int, int, re.Pattern]]:
    """
    Разбирает Resource.cfg для определения порядка загрузки модов в The Sims 4:
    более высокое Priority грузится раньше; при равном Priority — по порядку правил и алфавиту папок/файлов.
    """
    rules: List[Tuple[int, int, re.Pattern]] = []
    cfg_path = os.path.join(mods_dir, 'Resource.cfg') if mods_dir else ''
    if cfg_path and os.path.isfile(cfg_path):
        try:
            cur_prio = 500
            idx = 0
            with open(cfg_path, 'r', encoding='utf-8', errors='ignore') as fp:
                for raw_line in fp:
                    line = raw_line.split('#', 1)[0].split(';', 1)[0].strip()
                    if not line:
                        continue
                    parts = line.split(None, 1)
                    if len(parts) < 2:
                        continue
                    kw = parts[0].strip().lower()
                    val = parts[1].strip().strip('"').strip("'")
                    if kw == 'priority':
                        try:
                            cur_prio = int(val)
                        except ValueError:
                            pass
                    elif kw in ('packedfile', 'directoryfiles'):
                        rules.append((cur_prio, idx, _glob_to_regex(val)))
                        idx += 1
        except Exception:
            rules = []
    if not rules:
        rules = [(500, i, _glob_to_regex(pat)) for i, pat in enumerate(_DEFAULT_RESOURCE_CFG_PATTERNS)]
    return rules


def _compute_load_sort_key(
    it: Dict[str, Any],
    rules: List[Tuple[int, int, re.Pattern]],
) -> Tuple[int, int, Tuple[str, ...], int]:
    """Ключ сортировки загрузки (меньше = загружается раньше = побеждает по правилу First Wins)."""
    rel = (it.get('file_path') or '').replace('\\', '/').strip('/')
    best_prio = -1
    best_idx = 999999
    matched = False
    for prio, r_idx, rx in rules:
        if rx.match(rel):
            if not matched or prio > best_prio or (prio == best_prio and r_idx < best_idx):
                best_prio = prio
                best_idx = r_idx
                matched = True
    segs = tuple(s.lower() for s in rel.split('/') if s)
    sub_idx = int(it.get('submod_index') or 0)
    return (-best_prio, best_idx, segs, sub_idx)


def _compute_conflicts(items: List[Dict[str, Any]], mods_dir: Optional[str] = None) -> None:
    """
    Помечает включенные моды, которые перезаписывают одинаковые TGI ключи,
    и вычисляет приоритет загрузки по Resource.cfg + алфавиту ("грузится первым" побеждает).
    Выключенные (.packageoff) в конфликтах не участвуют.
    """
    for it in items:
        it['has_conflict'] = False
        it['conflict_count'] = 0
        it['conflicts_with'] = []
        it['conflict_role'] = ''
        it['conflict_won_keys'] = 0
        it['conflict_lost_keys'] = 0
        it['load_priority_num'] = 500

    rules = _parse_resource_cfg(mods_dir)
    load_keys: Dict[int, Tuple[int, int, Tuple[str, ...], int]] = {}
    key_owners: Dict[str, List[int]] = {}

    for idx, it in enumerate(items):
        if it.get('is_disabled'):
            continue
        lk = _compute_load_sort_key(it, rules)
        load_keys[idx] = lk
        it['load_priority_num'] = -lk[0]
        okeys = it.get('override_keys') or []
        if not okeys:
            continue
        for ks in okeys:
            lst = key_owners.get(ks)
            if lst is None:
                key_owners[ks] = [idx]
            else:
                lst.append(idx)

    pair_shared: Dict[Tuple[int, int], int] = {}
    pair_samples: Dict[Tuple[int, int], List[str]] = {}
    won_counts: Dict[int, int] = {}
    lost_counts: Dict[int, int] = {}

    for ks, idxs in key_owners.items():
        if len(idxs) < 2:
            continue
        unique_idxs = list(dict.fromkeys(idxs))
        if len(unique_idxs) < 2:
            continue
        unique_idxs.sort(key=lambda i: load_keys[i])
        winner_idx = unique_idxs[0]
        won_counts[winner_idx] = won_counts.get(winner_idx, 0) + 1
        for loser_idx in unique_idxs[1:]:
            lost_counts[loser_idx] = lost_counts.get(loser_idx, 0) + 1

        for i in range(len(unique_idxs)):
            a = unique_idxs[i]
            for j in range(i + 1, len(unique_idxs)):
                b = unique_idxs[j]
                pk = (a, b)
                pair_shared[pk] = pair_shared.get(pk, 0) + 1
                slist = pair_samples.get(pk)
                if slist is None:
                    pair_samples[pk] = [ks]
                elif len(slist) < 3:
                    slist.append(ks)

    if not pair_shared:
        return

    adj: Dict[int, List[Tuple[int, int, List[str]]]] = {}
    for (a, b), cnt in pair_shared.items():
        samps = pair_samples.get((a, b), [])
        adj.setdefault(a, []).append((b, cnt, samps))
        adj.setdefault(b, []).append((a, cnt, samps))

    roles: Dict[int, str] = {}
    for idx in adj:
        won = won_counts.get(idx, 0)
        lost = lost_counts.get(idx, 0)
        if won > 0 and lost == 0:
            roles[idx] = 'winner'
        elif won > 0 and lost > 0:
            roles[idx] = 'partial'
        else:
            roles[idx] = 'overridden'

    for idx, peers in adj.items():
        it = items[idx]
        my_lk = load_keys[idx]
        it['has_conflict'] = True
        it['conflict_count'] = len(peers)
        it['conflict_won_keys'] = won_counts.get(idx, 0)
        it['conflict_lost_keys'] = lost_counts.get(idx, 0)
        it['conflict_role'] = roles.get(idx, 'overridden')

        peer_objs = []
        for p_idx, cnt, samps in peers:
            p_it = items[p_idx]
            p_fp = p_it.get('file_path') or ''
            p_folder = os.path.dirname(p_fp).replace('\\', '/').strip('/')
            peer_objs.append({
                'key': p_it.get('key') or p_fp,
                'file_path': p_fp,
                'folder_path': p_folder,
                'file_name': p_it.get('file_name') or '',
                'submod_name': p_it.get('submod_name') or '',
                'in_overrides_folder': bool(p_it.get('in_overrides_folder')),
                'peer_loads_first': load_keys[p_idx] < my_lk,
                'peer_role': roles.get(p_idx, ''),
                'shared_keys_count': cnt,
                'sample_keys': samps,
            })
        peer_objs.sort(key=lambda p: (0 if p['peer_loads_first'] else 1, -p['shared_keys_count'], p['file_path'].lower()))
        it['conflicts_with'] = peer_objs[:12]


def _public_item_copy(it: Dict[str, Any]) -> Dict[str, Any]:
    """Копия элемента без внутреннего тяжелого поля override_keys."""
    out = dict(it)
    out.pop('override_keys', None)
    return out


class OverridesScanner:
    """Асинхронный многопоточный сканер дефолтных замен."""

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
        self.game_index_ready = False
        self.custom_overrides_folder = ''
        self._mods_dir = ''
        self.items: List[Dict[str, Any]] = []
        self.stats: Dict[str, Any] = {
            'total_items': 0,
            'game_override_count': 0,
            'name_candidate_count': 0,
            'conflicts_count': 0,
            'outside_overrides_count': 0,
            'disabled_count': 0,
            'category_counts': {},
            'elapsed_time': 0.0,
        }
        self._restore_from_db()

    def _apply_custom_folder_unlocked(self):
        cf = self.custom_overrides_folder
        for it in self.items:
            it['in_overrides_folder'] = is_in_overrides_folder(it.get('file_path', ''), cf)

    def set_custom_overrides_folder(self, folder: str, mods_dir: Optional[str] = None):
        norm = (folder or '').replace('\\', '/').strip('/')
        with self._lock:
            self.custom_overrides_folder = norm
            if mods_dir:
                self._mods_dir = mods_dir
            if self.items:
                self._apply_custom_folder_unlocked()
                _compute_conflicts(self.items, self._mods_dir or None)
                self._recalc_stats_unlocked()
                self._persist_last_scan_unlocked()

    def _restore_from_db(self):
        try:
            saved = cache_db.get_overrides_last_scan()
            if saved and saved.get('last_scanned'):
                self.last_scanned = float(saved['last_scanned'])
                self.last_scanned_formatted = saved.get('last_scanned_formatted') or ''
                self.total_files = int(saved.get('total_files') or 0)
                self.merged_packages_count = int(saved.get('merged_packages_count') or 0)
                self.merged_submods_count = int(saved.get('merged_submods_count') or 0)
                self.game_index_ready = bool(saved.get('game_index_ready'))
                self.elapsed_time = float(saved.get('elapsed_time') or 0.0)
                raw_items = saved.get('items') or []
                cleaned_items: List[Dict[str, Any]] = []
                for it in raw_items:
                    kind = it.get('override_kind') or 'game_override'
                    cat = it.get('category') or ''
                    if kind == 'tuning_override' or cat in ('tuning', 'ui_loading', 'ww_body'):
                        continue
                    if kind == 'ww_candidate':
                        kind = 'name_candidate'
                        it['override_kind'] = 'name_candidate'
                    nm = has_override_or_default_in_name(it.get('submod_name') or '') or has_override_or_default_in_name(it.get('file_name') or '')
                    if kind == 'name_candidate' and not nm:
                        continue
                    it['name_match'] = nm
                    cleaned_items.append(it)
                self.items = cleaned_items
                self._apply_custom_folder_unlocked()
                _compute_conflicts(self.items, self._mods_dir or None)
                self._recalc_stats_unlocked()
                self.status = "finished"
        except Exception as e:
            print(f"[Overrides] Failed to restore previous scan from DB: {e}")

    def _recalc_stats_unlocked(self):
        game_cnt = 0
        name_cnt = 0
        conflict_cnt = 0
        outside_cnt = 0
        disabled_cnt = 0
        cat_counts: Dict[str, int] = {}

        for it in self.items:
            kind = it.get('override_kind') or 'game_override'
            if kind == 'game_override':
                game_cnt += 1
            if bool(it.get('name_match')) or kind == 'name_candidate':
                name_cnt += 1

            if it.get('has_conflict'):
                conflict_cnt += 1
            if not it.get('in_overrides_folder'):
                outside_cnt += 1
            if it.get('is_disabled'):
                disabled_cnt += 1

            cat = it.get('category') or 'cas_other'
            cat_counts[cat] = cat_counts.get(cat, 0) + 1

        self.stats = {
            'total_items': len(self.items),
            'game_override_count': game_cnt,
            'name_candidate_count': name_cnt,
            'conflicts_count': conflict_cnt,
            'outside_overrides_count': outside_cnt,
            'disabled_count': disabled_cnt,
            'category_counts': cat_counts,
            'elapsed_time': round(self.elapsed_time, 1),
        }

    def _persist_last_scan_unlocked(self):
        if self.last_scanned <= 0:
            return
        try:
            cache_db.save_overrides_last_scan(
                self.last_scanned,
                self.total_files,
                self.merged_packages_count,
                self.merged_submods_count,
                self.game_index_ready,
                self.stats,
                self.items,
            )
        except Exception:
            pass

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            if not self.running and self.last_scanned <= 0:
                self._restore_from_db()
            elapsed = (time.time() - self.start_time) if self.running else self.elapsed_time
            g_idx = gameindex.get('game')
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
                'game_index_ready': g_idx is not None and len(g_idx) > 0,
                'overrides_folder': self.custom_overrides_folder,
                'stats': dict(self.stats),
            }

    def get_results(self) -> Dict[str, Any]:
        with self._lock:
            if not self.running and self.last_scanned <= 0:
                self._restore_from_db()
            g_idx = gameindex.get('game')
            return {
                'status': self.status,
                'last_scanned': self.last_scanned,
                'last_scanned_formatted': self.last_scanned_formatted,
                'total_files': self.total_files,
                'merged_packages_count': self.merged_packages_count,
                'merged_submods_count': self.merged_submods_count,
                'game_index_ready': g_idx is not None and len(g_idx) > 0,
                'overrides_folder': self.custom_overrides_folder,
                'stats': dict(self.stats),
                'items': [_public_item_copy(it) for it in self.items],
            }

    def remove_deleted_target(self, rel_path: str, submod_name: Optional[str] = None, submod_index: Optional[int] = None):
        norm_rel = (rel_path or '').replace('\\', '/').strip().lower()
        if not norm_rel:
            return
        with self._lock:
            new_items = []
            changed = False
            for it in self.items:
                it_path = (it.get('file_path') or '').replace('\\', '/').strip().lower()
                if it_path != norm_rel:
                    new_items.append(it)
                    continue
                if submod_name:
                    if submod_index is not None and it.get('submod_index') is not None:
                        if int(it.get('submod_index')) == int(submod_index):
                            changed = True
                            continue
                    if (it.get('submod_name') or '').strip().lower() == submod_name.strip().lower():
                        changed = True
                        continue
                    new_items.append(it)
                else:
                    changed = True
                    continue
            if changed:
                self.items = new_items
                _compute_conflicts(self.items, self._mods_dir or None)
                self._recalc_stats_unlocked()
                self._persist_last_scan_unlocked()

    def update_toggled_target(self, old_rel_path: str, new_rel_path: str):
        self._update_path_unlocked(old_rel_path, new_rel_path)

    def update_moved_target(self, old_rel_path: str, new_rel_path: str):
        self._update_path_unlocked(old_rel_path, new_rel_path)

    def _update_path_unlocked(self, old_rel_path: str, new_rel_path: str):
        old_norm = (old_rel_path or '').replace('\\', '/').strip().lower()
        new_norm = (new_rel_path or '').replace('\\', '/').strip('/')
        if not old_norm or not new_norm:
            return
        with self._lock:
            changed = False
            cf = self.custom_overrides_folder
            for it in self.items:
                it_path = (it.get('file_path') or '').replace('\\', '/').strip().lower()
                if it_path != old_norm:
                    continue
                changed = True
                it['file_path'] = new_norm
                it['file_name'] = os.path.basename(new_norm)
                it['is_disabled'] = new_norm.lower().endswith('.packageoff')
                it['in_overrides_folder'] = is_in_overrides_folder(new_norm, cf)
                if it.get('is_merged') and it.get('submod_name'):
                    it['key'] = f"{new_norm}:::{it['submod_name']}"
                else:
                    it['key'] = new_norm
            if changed:
                _compute_conflicts(self.items, self._mods_dir or None)
                self._recalc_stats_unlocked()
                self._persist_last_scan_unlocked()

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

    def start_scan(self, mods_dir: str, game_dir: Optional[str] = None, force: bool = False) -> bool:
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
            self._mods_dir = mods_dir

        t = threading.Thread(target=self._run_scan, args=(mods_dir, game_dir, force), daemon=True)
        t.start()
        return True

    def _run_scan(self, mods_dir: str, game_dir: Optional[str] = None, force: bool = False):
        try:
            self.start_time = time.time()
            self._mods_dir = mods_dir
            custom_folder = self.custom_overrides_folder
            if not mods_dir or not os.path.isdir(mods_dir):
                with self._lock:
                    self.running = False
                    self.status = "error"
                    self.stage = "Папка Mods не найдена"
                return

            # 1. Проверяем / подготавливаем индекс установленной игры
            g_idx = gameindex.get('game')
            if (g_idx is None or len(g_idx) == 0) and game_dir and os.path.isdir(game_dir):
                with self._lock:
                    self.stage = "Индексация файлов игры..."
                    self.progress = 2
                # Если индекс уже строится в фоне — подождем или соберем синхронно
                st = gameindex.state_of('game').snapshot()
                if st.get('running'):
                    while not self.cancel_requested:
                        st = gameindex.state_of('game').snapshot()
                        if not st.get('running'):
                            break
                        time.sleep(0.2)
                    g_idx = gameindex.get('game')
                else:
                    gameindex.build(game_dir, 'game')
                    g_idx = gameindex.get('game')

            if self.cancel_requested:
                with self._lock:
                    self.running = False
                    self.status = "cancelled"
                return

            game_tgi_lookup = None
            game_idx_sig = f"v{SCANNER_LOGIC_VERSION}:none"
            has_game_idx = g_idx is not None and len(g_idx) > 0
            if has_game_idx:
                with self._lock:
                    self.stage = "Загрузка базы игровых ресурсов..."
                    self.progress = 4
                game_tgi_lookup = g_idx.get_tgi_lookup()
                game_idx_sig = f"v{SCANNER_LOGIC_VERSION}:{len(g_idx)}:{len(g_idx.packages)}"

            # 2. Собираем все .package / .packageoff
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
                            st_f = os.stat(full_p)
                            rel_p = os.path.relpath(full_p, mods_dir).replace('\\', '/')
                            pkg_tasks.append((full_p, rel_p, st_f.st_mtime, st_f.st_size))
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
                self.game_index_ready = has_game_idx
                self.stage = "Проверка кэша SQLite..."
                self.progress = 6

            cached_map: Dict[str, Dict[str, Any]] = {}
            if not force:
                cache_lookup_entries = [(t[1], t[2], t[3]) for t in pkg_tasks]
                cached_map = cache_db.get_overrides_cache_batch(cache_lookup_entries, game_idx_sig)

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
                        for cit in c_items:
                            cit['is_disabled'] = rel_p.lower().endswith('.packageoff')
                            cit['in_overrides_folder'] = is_in_overrides_folder(rel_p, custom_folder)
                        all_items.extend(c_items)
                else:
                    tasks_to_parse.append((full_p, rel_p, mtime, fsize))

            cached_count = total - len(tasks_to_parse)
            with self._lock:
                self.processed_files = cached_count
                self.progress = int(6 + (cached_count / max(1, total)) * 88)
                self.stage = "Поиск дефолтных замен..."

            if tasks_to_parse and not self.cancel_requested:
                max_workers = min(8, (os.cpu_count() or 4))
                db_batch = []
                now_ts = time.time()

                with ThreadPoolExecutor(max_workers=max_workers) as pool:
                    futures = {
                        pool.submit(_scan_single_package, t, g_idx, game_tgi_lookup, custom_folder): t
                        for t in tasks_to_parse
                    }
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
                                game_idx_sig,
                                1 if is_m else 0,
                                sub_cnt,
                                cache_db._safe_json_dumps(parsed_items),
                                now_ts,
                            ))
                            if len(db_batch) >= 150:
                                cache_db.save_overrides_cache_batch(db_batch)
                                db_batch.clear()
                        except Exception:
                            pass

                        with self._lock:
                            self.processed_files += 1
                            self.current_file = os.path.basename(task_info[1])
                            self.progress = int(6 + (self.processed_files / max(1, total)) * 88)

                if db_batch and not self.cancel_requested:
                    cache_db.save_overrides_cache_batch(db_batch)
                    db_batch.clear()

            if self.cancel_requested:
                with self._lock:
                    self.running = False
                    self.status = "cancelled"
                return

            with self._lock:
                self.stage = "Анализ конфликтов..."
                self.progress = 96

            _compute_conflicts(all_items, mods_dir)

            # Сортируем: конфликты -> вне папки Overrides -> игровые TGI -> по названию -> совпадения
            kind_rank = {'game_override': 0, 'name_candidate': 1}
            all_items.sort(key=lambda x: (
                0 if x.get('has_conflict') else 1,
                0 if not x.get('in_overrides_folder') else 1,
                kind_rank.get(x.get('override_kind') or 'name_candidate', 2),
                1 if x.get('is_disabled') else 0,
                -int(x.get('matched_count') or 0),
                (x.get('file_name') or '').lower(),
            ))

            finish_ts = time.time()
            elapsed = finish_ts - self.start_time
            formatted_ts = time.strftime('%d.%m.%Y %H:%M', time.localtime(finish_ts))

            with self._lock:
                was_rescan = bool(self.last_scanned > 0)
                self.items = all_items
                self.merged_packages_count = merged_pkgs
                self.merged_submods_count = merged_subs
                self.game_index_ready = has_game_idx
                self.elapsed_time = round(elapsed, 1)
                self.last_scanned = finish_ts
                self.last_scanned_formatted = formatted_ts
                self._recalc_stats_unlocked()
                self.progress = 100
                self.stage = "Завершено"
                self.current_file = ""
                self.status = "finished"
                self.running = False

            cache_db.save_overrides_last_scan(
                finish_ts,
                total,
                merged_pkgs,
                merged_subs,
                has_game_idx,
                self.stats,
                all_items,
            )

            try:
                from ts4 import history
                history.log_action(
                    action_type='overrides_rescan' if was_rescan else 'overrides_scan',
                    category='tags',
                    title='Пересканирование дефолтных замен' if was_rescan else 'Сканирование дефолтных замен',
                    target_path=mods_dir,
                    target_full_path=mods_dir,
                    target_name=os.path.basename(mods_dir) or 'Mods',
                    details={
                        'total_scanned': total,
                        'items_count': len(all_items),
                        'conflicts_count': self.stats.get('conflicts_count', 0),
                        'outside_overrides_count': self.stats.get('outside_overrides_count', 0),
                        'elapsed_sec': round(elapsed, 1),
                        'is_rescan': was_rescan,
                    },
                    status='success'
                )
            except Exception as he:
                print(f"[Overrides] Warning: Failed to log scan history: {he}")

        except Exception as e:
            print(f"[Overrides] Error in _run_scan: {e}")
            with self._lock:
                self.running = False
                self.status = "error"
                self.stage = str(e)


overrides_scanner = OverridesScanner()

"""
ts4.modcheck — Высокоскоростной модуль комплексной диагностики и проверки модов.
Сканирует всю директорию Mods (включая обычные .package, .ts4script и Merged-паки),
используя инкрементальный SQLite-кэш, многопоточный парсинг и многоуровневое хеширование.

Находит:
- Точные дубликаты файлов (быстрый срез + MD5)
- Дубликаты подмодов между объединенными (Merged) паками и отдельными файлами
- Коллизии Instance ID (CASP, OBJD, COBJ, Tuning/XML)
- Моды без мешей (отсутствуют GEOM LODs ни в файле, ни в других модах, ни в игре)
- Моды без текстур (отсутствует Diffuse карта ни в файле, ни в игре)
- Битые и пустые файлы (0 байт, поврежденные DBPF заголовки)
- Пакеты от других игр (The Sims 2 / The Sims 3)
- Ошибки скриптов (.ts4script: глубина вложенности, несовместимый Python 3.7 байткод)
- Мусор и лишние файлы в папке Mods (.zip, .rar, изображения, текстовые файлы, temp)
"""

import os
import shutil
import time
import hashlib
import zipfile
import threading
import uuid
import json
import struct
import re
import concurrent.futures
from typing import Dict, List, Any, Optional, Set, Tuple
import numpy as np

from ts4 import enums, gameindex, casp, cache_db
from ts4.paths import CONFIG_FILE
from ts4.dbpf import open_package, ResourceKey
from ts4.merge import MANIFEST_TYPE, parse_merge_manifest, delete_mods_from_package

VALID_MOD_EXTENSIONS = ('.package', '.packageoff')
VALID_SCRIPT_EXTENSIONS = ('.ts4script', '.ts4scriptoff')
ARCHIVE_EXTENSIONS = ('.zip', '.rar', '.7z')

# Немодовые файлы, захламляющие папку Mods
GARBAGE_EXTENSIONS = (
    '.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp', '.tga',
    '.txt', '.doc', '.docx', '.pdf', '.rtf', '.html', '.htm', '.url', '.md',
    '.torrent', '.tmp', '.crdownload', '.part', '.download', '.bak', '.old', '.log', '.ini'
)
GARBAGE_EXACT_NAMES = frozenset({'thumbs.db', '.ds_store', 'desktop.ini'})

# Ключевые слова в именах файлов конфигураций и настроек модов
CONFIG_KEYWORDS = (
    'config', 'settings', 'setting', 'options', 'option', 'preset',
    'profile', 'whitelist', 'blacklist', 'hotkey', 'hotkeys', 'tuning',
    'pose_list', 'poselist', 'mod_data', 'moddata', 'save_data'
)

# Сигнатуры байткода Python в .pyc для проверки совместимости скриптов
PY_MAGIC_311 = b'\xa7\r\r\n'  # Python 3.11 (The Sims 4 патч 1.109+)
PY_MAGIC_37 = b'\x42\r\r\n'   # Python 3.7 (The Sims 4 до патча 1.109)
PY_MAGIC_33 = b'\xee\x0c\r\n'  # Python 3.3 (Ранний The Sims 4)
PY_MAGIC_27 = b'\x03\xf3\r\n'  # Python 2.7 (The Sims 3 / несовместимый)

# Tuning / XML Resource Types
T_TUNING = 0x03B33DDF
T_SIMDATA = 0x545AC67A

# CAS части, являющиеся исключительно 2D текстурными наложениями (тату, макияж, детали кожи и т.д.)
# У таких предметов нет и не должно быть 3D геометрии, поэтому отсутствие GEOM для них норма.
TEXTURE_OVERLAY_BODY_TYPES = frozenset({
    29, 30, 31, 32, 33, 34, 35, 37, 38, 39, 40, 41, 43, 44,
    45, 46, 47, 48, 49, 50, 51, 52, 53, 54,
    55, 56, 57, 58, 62, 63, 64, 65, 66, 67, 68, 69, 70,
    71, 72, 75, 78, 79, 80, 81, 82, 83, 84, 85, 86, 87,
    89, 91, 92, 93, 94, 95, 96, 97, 98, 99, 100,
    105, 112, 113, 116
})

# Категории нательных аксессуаров, которые регулярно создаются как 2D-наложения текстуры
# на тело сима (перчатки, носки, колготки, ногти, нательные топы/сетки в категории перчаток).
# При наличии валидной Diffuse-текстуры и отсутствии найденного 3D-меша они работают
# в The Sims 4 как штатные текстурные оверлеи поверх базовой геометрии тела.
BODY_TEXTURE_OVERLAY_TYPES = frozenset({
    13,  # Gloves (перчатки, кружево, нательные топы под одежду, сетка)
    36,  # Socks (носки, гольфы)
    42,  # Tights (колготки, чулки)
    73,  # Fingernails (ногти на руках, лак)
    74,  # Toenails (ногти на ногах, педикюр)
})

OVERLAY_KEYWORDS_RE = re.compile(
    r'(gloves?|socks?|tights?|stockings?|nails?|fingernails?|toenails?|bodysuit|overlay|lace|netting)',
    re.IGNORECASE
)


def normalize_mod_stem(name: str) -> str:
    """
    Нормализует имя мода, подмода или CAS-части для сопоставления связей мешей и перекрасок/компаньонов.
    Очищает расширения (.package), теги качества (HQ/NonHQ), роли в скобках/суффиксах
    (Hat, Hair, Mesh, Recolor, Swatches, Acc, Gloves Category и т.д.), приводя к единой основе.
    """
    if not name:
        return ''
    s = re.sub(r'\.package(off)?$', '', name, flags=re.IGNORECASE)
    # Удаление меток качества NonHQ / HQ
    s = re.sub(r'[\(\[\{_ -]*(non[-_ ]?hq|hq)[\)\]\}_ -]*', ' ', s, flags=re.IGNORECASE)
    # Удаление категорий и ролей в круглых/квадратных скобках: (Hat), (Hair), (Acc), (Gloves Category), [Mesh], [Recolor], (NEEDS MESH) и т.д.
    s = re.sub(r'[\(\[\{][^\)\]\}]*(?:mesh|recolor|swatch|color|texture|pattern|hair|hat|acc|glove|top|bottom|shoes|cat|need|require)[^\)\]\}]*[\)\]\}]', ' ', s, flags=re.IGNORECASE)
    # Удаление ключевых суффиксов: _mesh, _newmesh, _recolor, _hair, _hat, _acc, -colors и т.п.
    s = re.sub(r'[_ -]+(?:mesh|newmesh|recolor|recolored|swatches|swatch|colors|color|textures|texture|patterns|pattern|hair|hat|accessory|acc)\b', ' ', s, flags=re.IGNORECASE)
    # Удаление префиксов вида "recolor of", "mesh of"
    s = re.sub(r'\b(?:recolor of|mesh of)\b', ' ', s, flags=re.IGNORECASE)
    # Нормализация пунктуации и пробелов
    s = re.sub(r'[^\w\s]', ' ', s, flags=re.UNICODE)
    s = re.sub(r'[\s_]+', ' ', s).strip().lower()
    return s


def _norm_sub_name(s: Optional[str]) -> str:
    """
    Нормализует имя мода или подмода для надежного выявления дубликатов:
    - очищает расширение .package / .packageoff и случайные суффиксы вида ' package'
    - унифицирует авторские скобки: {} [] () заменяются на пробелы
    - удаляет префиксы репаков/конверсий (sims4pack_...)
    - удаляет суффиксы качества и текстур (HQ, NonHQ, 2HQ, 4HQ)
    - удаляет суффиксы версий и правок (FIX, fixed, update, v1.0 и т.д.)
    - удаляет косметические категории на границах слов (nails, nogti, manikyur, manicure, pedicure, pedikyur)
    - удаляет вариативные префиксы (True, Real, Alt) и коллаборации (xAuthor_)
    - заменяет знаки пунктуации, дефисы, подчеркивания
    - сворачивает все пробелы, разделители и подчеркивания в единый идентификатор в нижнем регистре
      (благодаря чему Darte77_VansOldSkool и Darte77VansOldSkool, или [EAN] FBO_ShortPajamas и [EAN] FBO_ShortPajamasHQ,
       или [HONGZOXWATERBLUE] Y2K NAILS и sims4pack_10374-Manikyur-HONGZOXWATERBLUE-Y2KHQ гарантированно распознаются как дубликаты)
    - гарантирует стандартный суффикс .package
    """
    if not s:
        return ''
    base = s.strip()
    base = re.sub(r'\s*\((?:внутри|inside|в)\s+[^)]+\)', '', base)
    base = re.sub(r'\.package(off)?$', '', base, flags=re.IGNORECASE).strip()
    base = re.sub(r'[\s_]+package$', '', base, flags=re.IGNORECASE).strip()
    base = re.sub(r'[\{\}\[\]\(\)]', ' ', base)
    base = re.sub(r'\bsims4pack_\d+(?:-[a-zA-Z]+)?-?', ' ', base, flags=re.IGNORECASE)
    base = re.sub(r'[_\-][24]hq(?:_|\b|\s|$)', ' ', base, flags=re.IGNORECASE)
    base = re.sub(r'(?:_|\b|\s)?(?:non-?hq|hq)(?:_|\b|\s|$)', ' ', base, flags=re.IGNORECASE)
    base = re.sub(r'(?:_|\b|\s)(?:fix|fixed|update|updated|remaster|edit)(?:_|\b|\s|$)', ' ', base, flags=re.IGNORECASE)
    base = re.sub(r'(?:_|\b|\s)(?:nails?|nogti|manikyur|manicure|pedicure|pedikyur)(?:_|\b|\s|$)', ' ', base, flags=re.IGNORECASE)
    base = re.sub(r'(?:_|\b|\s)(?:true|real)(?:_|\b|\s|(?=[A-Z]))', ' ', base, flags=re.IGNORECASE)
    base = re.sub(r'x[a-zA-Z]+_', '_', base, flags=re.IGNORECASE)
    base = re.sub(r'[^\w\s\+]', ' ', base)
    base = re.sub(r'[\s_]+', '', base).strip().lower()
    return base + '.package'


def _meaningful_res_keys(keys_iterable) -> Set[Tuple[int, int]]:
    """
    Возвращает множество значимых идентификаторов ресурсов (rtype, inst),
    исключая служебные заглушки и неидентифицирующие записи:
    - ресурсы с Instance ID == 0 (пустые указатели / заглушки)
    - T_NAME_MAP (0x0166038C) — создается Sims 4 Studio автоматически в каждом пакете
    - MANIFEST_TYPE (0x7FB6AD8A) — манифест объединения
    """
    res = set()
    for k in keys_iterable:
        if isinstance(k, (tuple, list)):
            if len(k) == 3:
                rtype, _, inst = k
            elif len(k) == 2:
                rtype, inst = k
            else:
                continue
            if inst != 0 and rtype != enums.T_NAME_MAP and rtype != MANIFEST_TYPE:
                res.add((rtype, inst))
    return res


class ModCheckState:
    def __init__(self):
        self.lock = threading.RLock()
        self.running = False
        self.status = 'idle'  # 'idle', 'scanning', 'finished', 'cancelled', 'error'
        self.has_past_scan = False
        self.last_scanned = 0.0
        self.last_scanned_formatted = ''
        self.total_files = 0
        self.merged_packages_count = 0
        self.merged_submods_count = 0
        self.scanned_files = 0
        self.percent = 0.0
        self.current_file = ''
        self.current_stage = ''
        self.issues: List[Dict[str, Any]] = []
        self._problem_mods: Set[str] = set()
        self._dup_mods: Set[str] = set()
        self._dup_groups: Set[str] = set()
        self._conflict_mods: Set[str] = set()
        self._mesh_mods: Set[str] = set()
        self._tex_mods: Set[str] = set()
        self._corrupt_mods: Set[str] = set()
        self._non_ts4_mods: Set[str] = set()
        self._script_mods: Set[str] = set()
        self._garbage_mods: Set[str] = set()
        self.stats = {
            'total_scanned': 0,
            'total_issues': 0,
            'duplicates_count': 0,
            'conflicts_count': 0,
            'missing_mesh_count': 0,
            'missing_tex_count': 0,
            'corrupt_count': 0,
            'non_ts4_count': 0,
            'script_issue_count': 0,
            'garbage_count': 0,
            'merged_packages_count': 0,
            'merged_submods_checked': 0,
        }
        self.error_message = None
        self.start_time = 0.0
        self.elapsed_time = 0.0
        self._cancel_requested = False
        self._submod_sizes_cache: Dict[Tuple[str, str], Tuple[int, str]] = {}
        self._post_load_enriched_ts: float = 0.0

    def recompute_stats(self):
        problem_mods = set()
        dup_mods = set()
        dup_groups = set()
        conflict_mods = set()
        mesh_mods = set()
        tex_mods = set()
        corrupt_mods = set()
        non_ts4_mods = set()
        script_mods = set()
        garbage_mods = set()

        for issue in self.issues:
            mod_id = f"{issue.get('file_path')}:::{issue.get('submod_name')}" if (issue.get('is_merged') and issue.get('submod_name')) else issue.get('file_path')
            if not mod_id:
                continue
            problem_mods.add(mod_id)
            t = issue.get('type')
            is_collision = issue.get('is_collision')
            if is_collision:
                conflict_mods.add(mod_id)
            elif t == 'duplicate':
                grp = issue.get('dup_group_id') or mod_id
                dup_groups.add(grp)
                dup_mods.add(mod_id)
            elif t == 'missing_mesh':
                mesh_mods.add(mod_id)
            elif t == 'missing_texture':
                tex_mods.add(mod_id)
            elif t == 'corrupt':
                corrupt_mods.add(mod_id)
            elif t == 'non_ts4':
                non_ts4_mods.add(mod_id)
            elif t == 'script_issue':
                script_mods.add(mod_id)
            elif t == 'garbage':
                garbage_mods.add(mod_id)

        self._problem_mods = problem_mods
        self._dup_mods = dup_mods
        self._dup_groups = dup_groups
        self._conflict_mods = conflict_mods
        self._mesh_mods = mesh_mods
        self._tex_mods = tex_mods
        self._corrupt_mods = corrupt_mods
        self._non_ts4_mods = non_ts4_mods
        self._script_mods = script_mods
        self._garbage_mods = garbage_mods

        self.stats['total_scanned'] = self.total_files
        non_dup_mods = (
            conflict_mods | mesh_mods | tex_mods |
            corrupt_mods | non_ts4_mods | script_mods |
            garbage_mods
        )
        self.stats['total_issues'] = len(non_dup_mods) + len(dup_groups)
        self.stats['duplicates_count'] = len(dup_groups)
        self.stats['conflicts_count'] = len(conflict_mods)
        self.stats['missing_mesh_count'] = len(mesh_mods)
        self.stats['missing_tex_count'] = len(tex_mods)
        self.stats['corrupt_count'] = len(corrupt_mods)
        self.stats['non_ts4_count'] = len(non_ts4_mods)
        self.stats['script_issue_count'] = len(script_mods)
        self.stats['garbage_count'] = len(garbage_mods)
        self.stats['merged_packages_count'] = self.merged_packages_count
        self.stats['merged_submods_checked'] = self.merged_submods_count

    def load_cached_scan(self):
        try:
            cached = cache_db.get_modcheck_last_scan()
            if cached and cached.get('last_scanned'):
                with self.lock:
                    self.has_past_scan = True
                    self.last_scanned = cached['last_scanned']
                    self.last_scanned_formatted = cached['last_scanned_formatted']
                    self.total_files = cached.get('total_files', 0)
                    self.merged_packages_count = cached.get('merged_packages_count', 0)
                    self.merged_submods_count = cached.get('merged_submods_count', 0)
                    self.stats = dict(cached.get('stats') or {})
                    self.stats['total_scanned'] = self.total_files
                    self.stats['merged_packages_count'] = self.merged_packages_count
                    self.stats['merged_submods_checked'] = self.merged_submods_count
                    self.elapsed_time = float(cached.get('elapsed_time') or self.stats.get('elapsed_time') or 0.0)
                    self.stats['elapsed_time'] = self.elapsed_time
                    self.issues = list(cached.get('issues') or [])
                    self.status = 'finished'
                    self._post_load_enriched_ts = 0.0
                    missing_tex_issues = [i for i in self.issues if i.get('type') == 'missing_texture' and not i.get('total_textures')]
                    if missing_tex_issues:
                        self._backfill_missing_texture_totals(missing_tex_issues)
                        try:
                            cache_db.save_modcheck_last_scan(
                                self.last_scanned,
                                self.total_files,
                                self.merged_packages_count,
                                self.merged_submods_count,
                                self.stats,
                                self.issues
                            )
                        except Exception as se:
                            print(f"[ModCheck] Error updating cached scan with total_textures: {se}")
                    self._prune_cached_false_positive_meshes()
                    self._migrate_cached_submod_dups()
                    self._prune_cached_false_positive_submod_dups()
                    self._enrich_cached_intra_pack_dups()
                    self._enrich_cached_collision_submods()
                    self._enrich_cached_submod_sizes()
                    self._enrich_cached_dup_types()
                    self.recompute_stats()
        except Exception as e:
            print(f"[ModCheck] Error loading cached scan: {e}")

    def _prune_cached_false_positive_meshes(self):
        try:
            if self.stats.get('pruned_fp_meshes'):
                return
            mm_issues = [i for i in self.issues if i.get('type') == 'missing_mesh']
            if not mm_issues:
                self.stats['pruned_fp_meshes'] = True
                return

            for idx_name in gameindex.INDEX_NAMES:
                try:
                    gameindex.reload(idx_name)
                except Exception:
                    pass

            candidate_dirs = []
            default_mods = os.path.join(os.path.expanduser('~'), 'Documents', 'Electronic Arts', 'The Sims 4', 'Mods')
            if os.path.isdir(default_mods):
                candidate_dirs.append(default_mods)

            try:
                from server import load_mods_dir
                md = load_mods_dir()
                if md and md not in candidate_dirs and os.path.isdir(md):
                    candidate_dirs.append(md)
            except Exception:
                pass

            if os.path.isfile(CONFIG_FILE):
                try:
                    with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                        cfg = json.load(f)
                        cfg_md = cfg.get('modsDir')
                        if cfg_md and cfg_md not in candidate_dirs and os.path.isdir(cfg_md):
                            candidate_dirs.append(cfg_md)
                except Exception:
                    pass

            if not candidate_dirs:
                return

            by_file = {}
            for iss in mm_issues:
                by_file.setdefault(iss.get('file_path'), []).append(iss)

            pruned_ids = set()
            for rp, iss_list in by_file.items():
                if not rp:
                    continue
                full_p = None
                for c_dir in candidate_dirs:
                    cand = os.path.join(c_dir, rp)
                    if os.path.isfile(cand):
                        full_p = cand
                        break
                if not full_p:
                    continue
                try:
                    pkg = open_package(full_p)
                    if not pkg:
                        continue
                    from ts4.modinfo import PackageInfo
                    info = PackageInfo(pkg, rp)
                    
                    parts_by_name = {}
                    parts_by_inst = {}
                    for p in info.parts:
                        p_name = getattr(getattr(p, 'part', None), 'name', '') or getattr(p, 'name', '')
                        p_inst = getattr(getattr(p, 'key', None), 'instance', 0)
                        if p_name:
                            parts_by_name[p_name] = p
                        if p_inst:
                            parts_by_inst[f'CASP_0x{p_inst:016X}'] = p

                    # Проверяем манифест объединенного пака на наличие парных меш-подмодов (Hair для Hat, Mesh для Recolor)
                    pkg_mesh_stems = set()
                    sub_name_to_stem = {}
                    try:
                        m_entries = pkg.by_type(MANIFEST_TYPE)
                        if m_entries:
                            raw_subs = parse_merge_manifest(pkg.read(m_entries[0]))
                            for s in raw_subs:
                                s_nm = s.get('name', '')
                                s_st = normalize_mod_stem(s_nm)
                                if s_st:
                                    sub_name_to_stem[s_nm] = s_st
                                    if any(k[0] == enums.T_GEOM or k[0] in (enums.T_MODL, enums.T_MLOD) for k in s.get('keys', [])):
                                        pkg_mesh_stems.add(s_st)
                    except Exception:
                        pass

                    for iss in iss_list:
                        # 0. Если подмод является парной перекраской/аксессуаром (например, Hat к Hair) и в этом паке есть меш
                        sub_n = iss.get('submod_name')
                        if sub_n and pkg_mesh_stems:
                            sub_st = sub_name_to_stem.get(sub_n) or normalize_mod_stem(sub_n)
                            if sub_st in pkg_mesh_stems:
                                pruned_ids.add(iss.get('id'))
                                continue

                        cas_name = iss.get('cas_part_name')
                        p = parts_by_name.get(cas_name) or parts_by_inst.get(cas_name)
                        combined_text = f"{sub_n or ''} {iss.get('file_name') or ''} {cas_name or ''}"

                        # 1. 2D наложения и аксессуары-оверлеи (перчатки, кружево, носки, колготки, ногти, нательные топы/сетка)
                        if p:
                            p_bt = getattr(p, 'body_type', 0)
                            p_btn = getattr(p, 'body_type_name', '') or ''
                            has_diff = bool(getattr(p, 'textures', {}).get('DiffuseMap'))
                            if has_diff and (p_bt in BODY_TEXTURE_OVERLAY_TYPES or p_btn in ('Gloves', 'Socks', 'Tights', 'Fingernails', 'Toenails') or OVERLAY_KEYWORDS_RE.search(combined_text)):
                                pruned_ids.add(iss.get('id'))
                                continue

                            # Если у CAS-части нет 3D геометрии на LOD 0 — это 2D оверлей
                            lod0_geoms = [
                                gk for m in getattr(p, 'meshes', [])
                                if m.get('level') == 0
                                for gk in m.get('keys', [])
                            ]
                            if not lod0_geoms:
                                pruned_ids.add(iss.get('id'))
                                continue
                        else:
                            # Если CAS-часть не была сопоставлена по имени/instance, но это явно оверлей по названию
                            if OVERLAY_KEYWORDS_RE.search(combined_text):
                                pruned_ids.add(iss.get('id'))
                                continue
                            continue

                        has_mesh = False
                        if hasattr(p, 'available_lod_levels'):
                            avail = p.available_lod_levels(pkg)
                            if avail:
                                has_mesh = True
                        elif hasattr(info, 'mesh_json') and info.mesh_json(p.index, 0):
                            has_mesh = True

                        if has_mesh:
                            pruned_ids.add(iss.get('id'))
                except Exception:
                    pass

            self.stats['pruned_fp_meshes'] = True
            if pruned_ids:
                print(f"[ModCheck] Pruned {len(pruned_ids)} false positive missing_mesh issues from cached scan.")
                self.issues = [i for i in self.issues if i.get('id') not in pruned_ids]
                self.recompute_stats()
            try:
                cache_db.save_modcheck_last_scan(
                    self.last_scanned,
                    self.total_files,
                    self.merged_packages_count,
                    self.merged_submods_count,
                    self.stats,
                    self.issues
                )
            except Exception as pe:
                print(f"[ModCheck] Error updating pruned scan: {pe}")
        except Exception as e:
            print(f"[ModCheck] Error pruning false positive missing meshes: {e}")

    def _migrate_cached_submod_dups(self):
        """Мигрирует ошибочные коллизии ID между одинаковыми подмодами в чистые записи дубликатов Merge-паков."""
        try:
            has_coll_to_migrate = False
            for iss in self.issues:
                if iss.get('is_collision'):
                    sub_a = iss.get('submod_name') or iss.get('file_name')
                    if sub_a:
                        sub_a = re.sub(r'\s*\((?:внутри|inside|в)\s+[^)]+\)', '', sub_a)
                    sub_b = iss.get('dup_target_submod') or iss.get('dup_target_name')
                    if sub_b:
                        sub_b = re.sub(r'\s*\((?:внутри|inside|в)\s+[^)]+\)', '', sub_b)
                    if sub_a and sub_b and _norm_sub_name(sub_a) == _norm_sub_name(sub_b):
                        has_coll_to_migrate = True
                        break

            if not has_coll_to_migrate:
                return

            same_submod_collisions = []
            retained_issues = []
            for iss in self.issues:
                if iss.get('is_collision'):
                    sub_a = iss.get('submod_name') or iss.get('file_name')
                    if sub_a:
                        sub_a = re.sub(r'\s*\((?:внутри|inside|в)\s+[^)]+\)', '', sub_a)
                    sub_b = iss.get('dup_target_submod') or iss.get('dup_target_name')
                    if sub_b:
                        sub_b = re.sub(r'\s*\((?:внутри|inside|в)\s+[^)]+\)', '', sub_b)
                    if sub_a and sub_b and _norm_sub_name(sub_a) == _norm_sub_name(sub_b):
                        same_submod_collisions.append(iss)
                        continue
                retained_issues.append(iss)

            submod_pairs: Dict[str, Dict[str, Any]] = {}
            for iss in same_submod_collisions:
                ns = _norm_sub_name(iss.get('submod_name') or iss.get('file_name'))
                fp = iss.get('file_path')
                if ns not in submod_pairs:
                    submod_pairs[ns] = {}
                if fp not in submod_pairs[ns]:
                    submod_pairs[ns][fp] = iss

            new_dup_issues = []
            for ns, files_dict in submod_pairs.items():
                file_list = list(files_dict.keys())
                if len(file_list) < 2:
                    sample = next(iter(files_dict.values()))
                    tgt = sample.get('dup_target_file')
                    if tgt and tgt not in file_list:
                        file_list.append(tgt)
                if len(file_list) < 2:
                    continue

                for f_idx, fp in enumerate(file_list):
                    sample = files_dict.get(fp)
                    partner_fp = file_list[0 if f_idx != 0 else 1]
                    partner_sample = files_dict.get(partner_fp)

                    is_merged_a = bool(sample.get('is_merged') if sample else (fp and '.merge' in fp.lower()))
                    orig_sub = sample.get('submod_name') if sample else None

                    is_merged_b = bool(partner_sample.get('is_merged') if partner_sample else (sample.get('dup_target_is_merged') if sample else False))
                    partner_sub = partner_sample.get('submod_name') if partner_sample else (sample.get('dup_target_submod') if sample else None)
                    partner_name = partner_sample.get('file_name', os.path.basename(partner_fp)) if partner_sample else os.path.basename(partner_fp)

                    if is_merged_a and is_merged_b:
                        title = 'Подмод дублируется в другом Merge-паке'
                        details = f'Подмод "{orig_sub or ns}" уже включен в другой объединенный пак: {partner_fp}'
                        res_type = 'Merged Submod'
                        disp_partner = f"{partner_sub or orig_sub or ns} (в {partner_name})"
                    elif is_merged_a and not is_merged_b:
                        title = 'Подмод из пака дублирует отдельный файл'
                        details = f'Подмод "{orig_sub or ns}" из этого пака уже установлен как отдельный файл: {partner_fp}'
                        res_type = 'Merged Submod'
                        disp_partner = partner_name
                    elif not is_merged_a and is_merged_b:
                        title = 'Файл дублируется внутри Merge-пака'
                        details = f'Этот файл уже упакован как подмод "{partner_sub or ns}" в пак: {partner_fp}'
                        res_type = 'Package'
                        disp_partner = f"{partner_sub or ns} (в {partner_name})"
                    else:
                        title = 'Файл дублирует другой мод'
                        details = f'Идентичный мод или переименованная копия файла: {partner_fp}'
                        res_type = 'Package'
                        disp_partner = partner_name

                    new_dup_issues.append({
                        'id': str(uuid.uuid4()),
                        'type': 'duplicate',
                        'severity': 'warning',
                        'file_path': fp,
                        'file_name': sample.get('file_name', os.path.basename(fp)) if sample else os.path.basename(fp),
                        'file_size': sample.get('file_size', 0) if sample else 0,
                        'file_size_formatted': sample.get('file_size_formatted', '') if sample else '',
                        'submod_size': sample.get('submod_size') if sample else None,
                        'submod_size_formatted': sample.get('submod_size_formatted') if sample else None,
                        'mtime': sample.get('mtime', 0) if sample else 0,
                        'mtime_formatted': sample.get('mtime_formatted', '') if sample else '',
                        'is_merged': is_merged_a,
                        'submod_name': orig_sub,
                        'merge_parent_path': fp if is_merged_a else None,
                        'title': title,
                        'details': details,
                        'resource_type': res_type,
                        'dup_group_id': f"dup_sub_{ns}",
                        'dup_target_file': partner_fp,
                        'dup_target_name': disp_partner,
                        'dup_target_is_merged': is_merged_b,
                        'dup_target_submod': partner_sub,
                        'can_delete_file': not is_merged_a,
                        'can_disable_file': not is_merged_a,
                        'can_delete_submod': bool(is_merged_a and orig_sub),
                    })

            print(f"[ModCheck] Migrated {len(same_submod_collisions)} false collision issues into {len(new_dup_issues)} clean duplicate issues.")
            self.issues = retained_issues + new_dup_issues
            self.recompute_stats()
            try:
                cache_db.save_modcheck_last_scan(
                    self.last_scanned,
                    self.total_files,
                    self.merged_packages_count,
                    self.merged_submods_count,
                    self.stats,
                    self.issues
                )
            except Exception as se:
                print(f"[ModCheck] Error updating migrated duplicate scan: {se}")
        except Exception as e:
            print(f"[ModCheck] Error migrating cached submod duplicates: {e}")

    def _prune_cached_false_positive_submod_dups(self):
        """
        Проверяет кэшированные дубликаты подмодов (внутри одного Merge-пака).
        Если подмоды с одинаковым или нормализованным именем имеют 0 общих ресурсов (TGIs),
        они представляют собой разные предметы и удаляются из списка дубликатов.
        """
        try:
            if self.stats.get('pruned_fp_submod_dups'):
                return
            intra_issues = [
                i for i in self.issues
                if (i.get('dup_group_id') or '').startswith('dup_intra_') or
                   i.get('title') == 'Дубликат внутри одного Merge-пака'
            ]
            if not intra_issues:
                self.stats['pruned_fp_submod_dups'] = True
                return

            candidate_dirs = []
            default_mods = os.path.join(os.path.expanduser('~'), 'Documents', 'Electronic Arts', 'The Sims 4', 'Mods')
            if os.path.isdir(default_mods):
                candidate_dirs.append(default_mods)
            try:
                from server import load_mods_dir
                md = load_mods_dir()
                if md and md not in candidate_dirs and os.path.isdir(md):
                    candidate_dirs.append(md)
            except Exception:
                pass
            if os.path.isfile(CONFIG_FILE):
                try:
                    with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                        cfg = json.load(f)
                        cfg_md = cfg.get('modsDir')
                        if cfg_md and cfg_md not in candidate_dirs and os.path.isdir(cfg_md):
                            candidate_dirs.append(cfg_md)
                except Exception:
                    pass

            if not candidate_dirs:
                return

            by_file = {}
            for iss in intra_issues:
                by_file.setdefault(iss.get('file_path'), []).append(iss)

            pruned_ids = set()
            for rp, iss_list in by_file.items():
                if not rp:
                    continue
                # Быстрая проверка: если имена подмодов имеют разную нормализацию (V1 != V2, Preset 1 != Preset 2 и т.д.)
                for iss in iss_list:
                    s1 = iss.get('submod_name')
                    s2 = iss.get('dup_target_submod')
                    if s1 and s2 and _norm_sub_name(s1) != _norm_sub_name(s2):
                        pruned_ids.add(iss.get('id'))

                full_p = None
                for c_dir in candidate_dirs:
                    cand = os.path.join(c_dir, rp)
                    if os.path.isfile(cand):
                        full_p = cand
                        break
                if not full_p:
                    continue

                try:
                    pkg = open_package(full_p)
                    m_entries = pkg.by_type(MANIFEST_TYPE)
                    if not m_entries:
                        continue
                    m_data = pkg.read(m_entries[0])
                    subs = parse_merge_manifest(m_data)

                    for iss in iss_list:
                        if iss.get('id') in pruned_ids:
                            continue
                        sub_name = iss.get('submod_name')
                        if not sub_name:
                            continue
                        norm_sub = _norm_sub_name(sub_name)
                        matching_subs = [s for s in subs if _norm_sub_name(s.get('name')) == norm_sub]
                        if len(matching_subs) < 2:
                            pruned_ids.add(iss.get('id'))
                            continue

                        has_overlap = False
                        for i in range(len(matching_subs)):
                            for j in range(i + 1, len(matching_subs)):
                                keys_i = _meaningful_res_keys(matching_subs[i].get('keys', set()))
                                keys_j = _meaningful_res_keys(matching_subs[j].get('keys', set()))
                                if keys_i and keys_j and (keys_i & keys_j):
                                    has_overlap = True
                                    break
                            if has_overlap:
                                break

                        if not has_overlap:
                            pruned_ids.add(iss.get('id'))
                except Exception:
                    pass

            self.stats['pruned_fp_submod_dups'] = True
            if pruned_ids:
                print(f"[ModCheck] Pruned {len(pruned_ids)} false positive intra-pack duplicate issues from cached scan.")
                self.issues = [i for i in self.issues if i.get('id') not in pruned_ids]
                self.recompute_stats()
            try:
                cache_db.save_modcheck_last_scan(
                    self.last_scanned,
                    self.total_files,
                    self.merged_packages_count,
                    self.merged_submods_count,
                    self.stats,
                    self.issues
                )
            except Exception as pe:
                print(f"[ModCheck] Error updating pruned scan: {pe}")
        except Exception as e:
            print(f"[ModCheck] Error pruning false positive submod duplicates: {e}")

    def _enrich_cached_intra_pack_dups(self):
        """
        Проверяет кэшированные дубликаты подмодов (внутри одного Merge-пака).
        Если в группе дубликата присутствует только одна копия, находит в манифесте
        Merge-пака остальные копии и создает для них парные записи issues, чтобы
        все дубликаты из одного пака выводились рядом и могли быть индивидуально отмечены.
        """
        try:
            intra_issues = [
                i for i in self.issues
                if (i.get('dup_group_id') or '').startswith('dup_intra_')
            ]
            if not intra_issues:
                return

            by_grp = {}
            for i in intra_issues:
                by_grp.setdefault(i.get('dup_group_id'), []).append(i)

            single_groups = {gid: iss_list for gid, iss_list in by_grp.items() if len(iss_list) == 1}
            if not single_groups:
                return

            candidate_dirs = []
            default_mods = os.path.join(os.path.expanduser('~'), 'Documents', 'Electronic Arts', 'The Sims 4', 'Mods')
            if os.path.isdir(default_mods):
                candidate_dirs.append(default_mods)
            try:
                from server import load_mods_dir
                md = load_mods_dir()
                if md and md not in candidate_dirs and os.path.isdir(md):
                    candidate_dirs.append(md)
            except Exception:
                pass
            if os.path.isfile(CONFIG_FILE):
                try:
                    with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                        cfg = json.load(f)
                        cfg_md = cfg.get('modsDir')
                        if cfg_md and cfg_md not in candidate_dirs and os.path.isdir(cfg_md):
                            candidate_dirs.append(cfg_md)
                except Exception:
                    pass

            if not candidate_dirs:
                return

            by_file = {}
            for gid, iss_list in single_groups.items():
                rp = iss_list[0].get('file_path')
                by_file.setdefault(rp, []).append(iss_list[0])

            new_companion_issues = []
            updated_count = 0

            for rp, file_issues in by_file.items():
                if not rp:
                    continue
                full_p = None
                for c_dir in candidate_dirs:
                    cand = os.path.join(c_dir, rp)
                    if os.path.isfile(cand):
                        full_p = cand
                        break
                if not full_p:
                    continue

                try:
                    pkg = open_package(full_p)
                    m_entries = pkg.by_type(MANIFEST_TYPE)
                    if not m_entries:
                        continue
                    subs = parse_merge_manifest(pkg.read(m_entries[0]))
                    entry_sizes = {entry.key.as_tuple(): entry.filesize for entry in pkg.entries}

                    subs_by_norm = {}
                    for s_idx, s in enumerate(subs):
                        ns = _norm_sub_name(s.get('name'))
                        subs_by_norm.setdefault(ns, []).append((s_idx, s))

                    for existing_iss in file_issues:
                        sub_name = existing_iss.get('submod_name')
                        norm_sub = _norm_sub_name(sub_name)
                        gid = existing_iss.get('dup_group_id')

                        matching = subs_by_norm.get(norm_sub, [])
                        if len(matching) < 2:
                            continue

                        first_idx, first_sub = matching[0]
                        second_idx, second_sub = matching[1]

                        first_sz = sum(entry_sizes.get(k, 0) for k in first_sub.get('keys', set())) or (existing_iss.get('submod_size') or 0)
                        second_sz = sum(entry_sizes.get(k, 0) for k in second_sub.get('keys', set())) or (existing_iss.get('submod_size') or 0)

                        existing_iss['submod_index'] = second_idx
                        existing_iss['submod_name'] = second_sub['name']
                        existing_iss['submod_size'] = second_sz
                        existing_iss['submod_size_formatted'] = format_file_size(second_sz)
                        existing_iss['dup_target_file'] = rp
                        existing_iss['dup_target_is_merged'] = True
                        existing_iss['dup_target_submod'] = first_sub['name']
                        existing_iss['dup_target_submod_index'] = first_idx
                        existing_iss['dup_target_name'] = f"{first_sub['name']} (в {existing_iss.get('file_name')})"
                        existing_iss['can_delete_submod'] = True

                        companion = {
                            'id': str(uuid.uuid4()),
                            'type': 'duplicate',
                            'severity': 'warning',
                            'file_path': rp,
                            'file_name': existing_iss.get('file_name'),
                            'file_size': existing_iss.get('file_size'),
                            'file_size_formatted': existing_iss.get('file_size_formatted'),
                            'submod_size': first_sz,
                            'submod_size_formatted': format_file_size(first_sz),
                            'mtime': existing_iss.get('mtime'),
                            'mtime_formatted': existing_iss.get('mtime_formatted'),
                            'is_merged': True,
                            'submod_name': first_sub['name'],
                            'submod_index': first_idx,
                            'merge_parent_path': rp,
                            'title': 'Дубликат внутри одного Merge-пака',
                            'details': f'Подмод "{first_sub["name"]}" повторно включен в этот объединенный пак.',
                            'resource_type': 'Merged Submod',
                            'dup_group_id': gid,
                            'dup_target_file': rp,
                            'dup_target_is_merged': True,
                            'dup_target_submod': second_sub['name'],
                            'dup_target_submod_index': second_idx,
                            'dup_target_name': f"{second_sub['name']} (в {existing_iss.get('file_name')})",
                            'can_delete_submod': True,
                        }
                        new_companion_issues.append(companion)
                        updated_count += 1
                except Exception as ex:
                    print(f"[ModCheck] Error enriching intra pack dups for {rp}: {ex}")

            if new_companion_issues:
                print(f"[ModCheck] Enriched {updated_count} existing intra-pack dups with {len(new_companion_issues)} paired companion issues.")
                self.issues.extend(new_companion_issues)
                self.recompute_stats()
                try:
                    cache_db.save_modcheck_last_scan(
                        self.last_scanned,
                        self.total_files,
                        self.merged_packages_count,
                        self.merged_submods_count,
                        self.stats,
                        self.issues
                    )
                except Exception as se:
                    print(f"[ModCheck] Error updating enriched intra scan: {se}")
        except Exception as e:
            print(f"[ModCheck] Error enriching cached intra-pack duplicates: {e}")

    def _enrich_cached_collision_submods(self):
        """
        Обогащает закэшированные коллизии ID названиями конкретных подмодов для Merge-паков
        (на основе данных submods_json из modcheck_pkg_cache или чтения заголовков Merge-паков).
        """
        try:
            coll_issues = [
                i for i in self.issues
                if i.get('is_collision') and (
                    (i.get('is_merged') and not i.get('submod_name')) or
                    (i.get('dup_target_is_merged') and not i.get('dup_target_submod')) or
                    (i.get('dup_target_submod') and '(в ' not in (i.get('dup_target_name') or ''))
                )
            ]
            if not coll_issues:
                return

            conn = cache_db.get_connection()
            rows = conn.execute("SELECT rel_path, submods_json FROM modcheck_pkg_cache WHERE is_merged = 1 AND submods_json != '[]'").fetchall()
            pkg_sub_maps = {}
            for rp, subs_json in rows:
                if not subs_json:
                    continue
                try:
                    subs = json.loads(subs_json)
                    inst_map = {}
                    for s in subs:
                        s_name = s.get('name')
                        for k in s.get('keys', []):
                            if len(k) >= 3:
                                inst_map[(k[0], k[2])] = s_name
                                inst_map[k[2]] = s_name
                    pkg_sub_maps[rp] = inst_map
                    pkg_sub_maps[os.path.basename(rp)] = inst_map
                except Exception:
                    pass

            enriched_count = 0
            for iss in coll_issues:
                hex_inst = iss.get('instance_hex') or iss.get('missing_key')
                if not hex_inst:
                    continue
                try:
                    inst = int(hex_inst, 16)
                except Exception:
                    continue

                # Обогащаем исходный файл (src_a)
                fp = iss.get('file_path')
                base_fp = os.path.basename(fp) if fp else ''
                sub_map = pkg_sub_maps.get(fp) or pkg_sub_maps.get(base_fp)
                if sub_map and not iss.get('submod_name'):
                    s_name = sub_map.get(inst)
                    if s_name:
                        iss['submod_name'] = s_name
                        iss['cas_part_name'] = s_name
                        iss['can_delete_submod'] = True
                        enriched_count += 1

                # Обогащаем партнерский файл (src_b)
                tfp = iss.get('dup_target_file')
                base_tfp = os.path.basename(tfp) if tfp else ''
                tgt_sub_map = pkg_sub_maps.get(tfp) or pkg_sub_maps.get(base_tfp)
                tgt_s = (tgt_sub_map.get(inst) if tgt_sub_map else None) or iss.get('dup_target_submod')
                if tgt_s and base_tfp and '(в ' not in (iss.get('dup_target_name') or ''):
                    iss['dup_target_submod'] = tgt_s
                    partner_display = f"{tgt_s} (в {base_tfp})"
                    iss['dup_target_name'] = partner_display
                    res_name = iss.get('resource_type') or 'Resource'
                    iss['title'] = f"Конфликт {res_name} ID с «{partner_display}»"
                    iss['details'] = f"Одинаковый {res_name} ID [{hex_inst}] найден также в моде: {tgt_s} (в {tfp}). Моды перезаписывают друг друга в игре."
                    enriched_count += 1

            if enriched_count > 0:
                print(f"[ModCheck] Enriched {enriched_count} cached collision issues with specific submod names.")
                self.recompute_stats()
                try:
                    cache_db.save_modcheck_last_scan(
                        self.last_scanned,
                        self.total_files,
                        self.merged_packages_count,
                        self.merged_submods_count,
                        self.stats,
                        self.issues
                    )
                except Exception as se:
                    print(f"[ModCheck] Error updating enriched collision scan: {se}")
        except Exception as e:
            print(f"[ModCheck] Error enriching cached collision submods: {e}")

    def _enrich_cached_submod_sizes(self):
        """
        Обогащает кэшированные проблемы подмодов (из merge-паков) размером конкретного подмода,
        если он не был сохранен ранее.
        """
        try:
            merged_issues = [
                i for i in self.issues
                if i.get('is_merged') and i.get('submod_name') and not i.get('submod_size')
            ]
            if not merged_issues:
                return

            dirs_to_try = []
            try:
                from server import load_mods_dir
                md = load_mods_dir()
                if md and os.path.isdir(md):
                    dirs_to_try.append(os.path.abspath(md))
            except Exception:
                pass
            if os.path.isfile(CONFIG_FILE):
                try:
                    with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                        cfg = json.load(f)
                        md = cfg.get('modsDir') or cfg.get('mods_dir')
                        if md and os.path.isdir(md) and os.path.abspath(md) not in dirs_to_try:
                            dirs_to_try.append(os.path.abspath(md))
                except Exception:
                    pass
            doc_mods = os.path.join(os.path.expanduser('~'), 'Documents', 'Electronic Arts', 'The Sims 4', 'Mods')
            if os.path.isdir(doc_mods) and doc_mods not in dirs_to_try:
                dirs_to_try.append(doc_mods)

            pkg_cache = {}
            updated = False

            for iss in merged_issues:
                rp = iss.get('file_path')
                sn = iss.get('submod_name')
                if not rp or not sn:
                    continue
                if rp not in pkg_cache:
                    sub_sizes = {}
                    for md in dirs_to_try:
                        full_p = os.path.join(md, rp)
                        if not os.path.isfile(full_p):
                            base = os.path.basename(rp)
                            full_p = os.path.join(md, base)
                        if os.path.isfile(full_p):
                            try:
                                pkg = open_package(full_p)
                                m_entries = pkg.by_type(MANIFEST_TYPE)
                                if m_entries:
                                    raw_m = pkg.read(m_entries[0])
                                    subs = parse_merge_manifest(raw_m)
                                    for s in subs:
                                        keys = s.get('keys', [])
                                        sz = sum(pkg.get_entry(ResourceKey(*k)).filesize for k in keys if pkg.get_entry(ResourceKey(*k)))
                                        sub_sizes[s['name']] = sz
                                break
                            except Exception:
                                pass
                    pkg_cache[rp] = sub_sizes

                sizes = pkg_cache.get(rp, {})
                sz = sizes.get(sn)
                if sz is None and sn:
                    norm_map = {_norm_sub_name(k): v for k, v in sizes.items()}
                    sz = norm_map.get(_norm_sub_name(sn))
                if sz is not None:
                    iss['submod_size'] = sz
                    iss['submod_size_formatted'] = format_file_size(sz)
                    updated = True

            if updated:
                try:
                    cache_db.save_modcheck_last_scan(
                        self.last_scanned,
                        self.total_files,
                        self.merged_packages_count,
                        self.merged_submods_count,
                        self.stats,
                        self.issues
                    )
                except Exception as se:
                    print(f"[ModCheck] Error updating cached scan with submod sizes: {se}")
        except Exception as e:
            print(f"[ModCheck] Error enriching cached submod sizes: {e}")

    def _enrich_cached_dup_types(self):
        """
        Обогащает дубликаты информацией о типе мода (CAS или BuildBuy),
        проверяя наличие ресурсов CASP (0x034AEECB) или OBJD/COBJ.
        """
        try:
            if self.stats.get('enriched_dup_types'):
                return
            dup_issues = [
                i for i in self.issues
                if i.get('type') == 'duplicate' and not i.get('is_collision') and not i.get('mod_type')
            ]
            if not dup_issues:
                self.stats['enriched_dup_types'] = True
                return

            dirs_to_try = []
            try:
                from server import load_mods_dir
                md = load_mods_dir()
                if md and os.path.isdir(md):
                    dirs_to_try.append(os.path.abspath(md))
            except Exception:
                pass
            if os.path.isfile(CONFIG_FILE):
                try:
                    with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                        cfg = json.load(f)
                        md = cfg.get('modsDir') or cfg.get('mods_dir')
                        if md and os.path.isdir(md) and os.path.abspath(md) not in dirs_to_try:
                            dirs_to_try.append(os.path.abspath(md))
                except Exception:
                    pass
            doc_mods = os.path.join(os.path.expanduser('~'), 'Documents', 'Electronic Arts', 'The Sims 4', 'Mods')
            if os.path.isdir(doc_mods) and doc_mods not in dirs_to_try:
                dirs_to_try.append(doc_mods)

            pkg_cache = {}
            updated = False
            needed_rps = {i.get('file_path') for i in dup_issues if i.get('file_path')}
            merged_rps = {i.get('file_path') for i in dup_issues if i.get('file_path') and i.get('is_merged')}
            try:
                conn = cache_db.get_connection()
                rows = conn.execute(
                    "SELECT rel_path, is_merged, "
                    "(casp_json IS NOT NULL AND casp_json != '' AND casp_json != '[]') AS has_casp, "
                    "(objd_json IS NOT NULL AND objd_json != '' AND objd_json != '[]') AS has_objd, "
                    "CASE WHEN is_merged = 1 THEN submods_json ELSE '' END AS submods_json "
                    "FROM modcheck_pkg_cache"
                ).fetchall()
                for row in rows:
                    rp_db = row[0]
                    if rp_db not in needed_rps:
                        continue
                    sub_types = {}
                    if row[4] and rp_db in merged_rps:
                        try:
                            subs = json.loads(row[4])
                            for s in subs:
                                s_cas = False
                                s_bb = False
                                for k in s.get('keys', []):
                                    rk_type = k[0] if isinstance(k, (tuple, list)) else getattr(k, 'type', 0)
                                    if rk_type == enums.T_CASP:
                                        s_cas = True
                                        break
                                    elif rk_type in (enums.T_OBJD, enums.T_COBJ):
                                        s_bb = True
                                        break
                                sub_types[s.get('name')] = 'cas' if s_cas else ('buildbuy' if s_bb else 'other')
                        except Exception:
                            pass
                    pkg_cache[rp_db] = {
                        'has_casp': bool(row[2]),
                        'has_objd': bool(row[3]),
                        'sub_types': sub_types,
                    }
            except Exception:
                pass

            uncached_opens = 0
            for iss in dup_issues:
                rp = iss.get('file_path')
                sn = iss.get('submod_name')
                is_merged = iss.get('is_merged')
                if not rp:
                    continue
                if rp not in pkg_cache:
                    casps = False
                    objds = False
                    sub_types = {}
                    if uncached_opens < 200:
                        uncached_opens += 1
                        for md in dirs_to_try:
                            full_p = os.path.join(md, rp)
                            if not os.path.isfile(full_p):
                                base = os.path.basename(rp)
                                full_p = os.path.join(md, base)
                            if os.path.isfile(full_p):
                                try:
                                    pkg = open_package(full_p)
                                    m_entries = pkg.by_type(MANIFEST_TYPE)
                                    if m_entries:
                                        raw_m = pkg.read(m_entries[0])
                                        subs = parse_merge_manifest(raw_m)
                                        for s in subs:
                                            s_cas = False
                                            s_bb = False
                                            for k in s.get('keys', []):
                                                rk_type = k[0] if isinstance(k, (tuple, list)) else k.type
                                                if rk_type == enums.T_CASP:
                                                    s_cas = True
                                                    break
                                                elif rk_type in (enums.T_OBJD, enums.T_COBJ):
                                                    s_bb = True
                                                    break
                                            sub_types[s.get('name')] = 'cas' if s_cas else ('buildbuy' if s_bb else 'other')
                                    casps = bool(pkg.by_type(enums.T_CASP))
                                    objds = bool(pkg.by_type(enums.T_OBJD) or pkg.by_type(enums.T_COBJ))
                                    break
                                except Exception:
                                    pass
                    pkg_cache[rp] = {
                        'has_casp': casps,
                        'has_objd': objds,
                        'sub_types': sub_types
                    }

                info = pkg_cache[rp]
                m_type = 'other'
                if is_merged and sn:
                    m_type = info['sub_types'].get(sn, 'other')
                    if m_type == 'other':
                        if info['has_casp']:
                            m_type = 'cas'
                        elif info['has_objd']:
                            m_type = 'buildbuy'
                else:
                    if info['has_casp']:
                        m_type = 'cas'
                    elif info['has_objd']:
                        m_type = 'buildbuy'

                if m_type != 'other' or not iss.get('mod_type'):
                    iss['mod_type'] = m_type
                    iss['is_cas'] = (m_type == 'cas')
                    iss['is_buildbuy'] = (m_type == 'buildbuy')
                    updated = True

            self.stats['enriched_dup_types'] = True
            if updated:
                try:
                    cache_db.save_modcheck_last_scan(
                        self.last_scanned,
                        self.total_files,
                        self.merged_packages_count,
                        self.merged_submods_count,
                        self.stats,
                        self.issues
                    )
                except Exception as se:
                    print(f"[ModCheck] Error updating cached scan with dup types: {se}")
        except Exception as e:
            print(f"[ModCheck] Error enriching cached dup types: {e}")


    def _backfill_missing_texture_totals(self, issues: List[Dict[str, Any]]):
        try:
            rel_paths = list({i.get('file_path') for i in issues if i.get('file_path')})
            counts_map = cache_db.get_modcheck_pkg_casp_counts(rel_paths)
            for iss in issues:
                rp = iss.get('file_path')
                sub = iss.get('submod_name')
                counts = counts_map.get(rp, {})
                tot = counts.get(sub) or counts.get('__total__')
                if tot:
                    iss['total_textures'] = tot
                else:
                    iss['total_textures'] = 1
        except Exception as e:
            print(f"[ModCheck] Error backfilling total_textures: {e}")

    def snapshot(self) -> Dict[str, Any]:
        with self.lock:
            if self.total_files > 0:
                if self.status == 'finished' or self.percent >= 100.0:
                    checked = self.total_files
                else:
                    checked = min(self.total_files, max(0, int(round((self.percent / 100.0) * self.total_files))))
                remaining = max(0, self.total_files - checked)
            else:
                checked = self.scanned_files
                remaining = 0

            return {
                'running': self.running,
                'status': self.status,
                'has_past_scan': self.has_past_scan,
                'last_scanned': self.last_scanned,
                'last_scanned_formatted': self.last_scanned_formatted,
                'total_files': self.total_files,
                'merged_packages_count': self.merged_packages_count,
                'merged_submods_count': self.merged_submods_count,
                'scanned_files': checked,
                'checked_files': checked,
                'remaining_files': remaining,
                'percent': round(self.percent, 1),
                'current_file': self.current_file,
                'current_stage': self.current_stage,
                'issues_count': len(self.issues),
                'stats': dict(self.stats),
                'error_message': self.error_message,
                'elapsed_time': round(time.time() - self.start_time, 1) if self.running else round(self.elapsed_time, 1),
            }

    def request_cancel(self):
        with self.lock:
            self._cancel_requested = True


STATE = ModCheckState()
# Загружаем сохраненный срез асинхронно в фоне, чтобы сервер поднимался мгновенно
_scan_preload_thread = threading.Thread(target=STATE.load_cached_scan, daemon=True)
_scan_preload_thread.start()
_check_thread: Optional[threading.Thread] = None


def get_state() -> Dict[str, Any]:
    if (not STATE.has_past_scan or STATE.last_scanned == 0.0) and not STATE.running:
        STATE.load_cached_scan()
    with STATE.lock:
        if not STATE.running:
            STATE._migrate_cached_submod_dups()
    return STATE.snapshot()


def get_results() -> Dict[str, Any]:
    if (not STATE.has_past_scan or STATE.last_scanned == 0.0) and not STATE.running:
        STATE.load_cached_scan()
    with STATE.lock:
        if not STATE.running and STATE._post_load_enriched_ts != STATE.last_scanned:
            STATE._migrate_cached_submod_dups()
            STATE._enrich_cached_intra_pack_dups()
            STATE._enrich_cached_submod_sizes()
            STATE._enrich_cached_dup_types()
            missing_tex_issues = [i for i in STATE.issues if i.get('type') == 'missing_texture' and not i.get('total_textures')]
            if missing_tex_issues:
                STATE._backfill_missing_texture_totals(missing_tex_issues)
                try:
                    cache_db.save_modcheck_last_scan(
                        STATE.last_scanned,
                        STATE.total_files,
                        STATE.merged_packages_count,
                        STATE.merged_submods_count,
                        STATE.stats,
                        STATE.issues
                    )
                except Exception as se:
                    print(f"[ModCheck] Error updating cached scan with total_textures in get_results: {se}")
            STATE._post_load_enriched_ts = STATE.last_scanned
        return {
            'status': STATE.status,
            'has_past_scan': STATE.has_past_scan,
            'last_scanned': STATE.last_scanned,
            'last_scanned_formatted': STATE.last_scanned_formatted,
            'total_files': STATE.total_files,
            'merged_packages_count': STATE.merged_packages_count,
            'merged_submods_count': STATE.merged_submods_count,
            'stats': dict(STATE.stats),
            'issues': list(STATE.issues),
            'total_issues': len(STATE.issues),
            'elapsed_time': round(STATE.elapsed_time, 1),
        }


def cancel_check() -> bool:
    STATE.request_cancel()
    return True


def reset_cached_state() -> None:
    """Полный сброс оперативного состояния диагностики после очистки кэша."""
    with STATE.lock:
        STATE._cancel_requested = True
        STATE.running = False
        STATE.status = 'idle'
        STATE.has_past_scan = False
        STATE.last_scanned = 0.0
        STATE._post_load_enriched_ts = 0.0
        STATE.last_scanned_formatted = ''
        STATE.total_files = 0
        STATE.merged_packages_count = 0
        STATE.merged_submods_count = 0
        STATE.scanned_files = 0
        STATE.percent = 0.0
        STATE.current_file = ''
        STATE.current_stage = ''
        STATE.issues.clear()
        STATE._problem_mods.clear()
        STATE._dup_mods.clear()
        STATE._dup_groups.clear()
        STATE._conflict_mods.clear()
        STATE._mesh_mods.clear()
        STATE._tex_mods.clear()
        STATE._corrupt_mods.clear()
        STATE._non_ts4_mods.clear()
        STATE._script_mods.clear()
        STATE._garbage_mods.clear()
        STATE._submod_sizes_cache.clear()
        STATE.stats = {
            'total_scanned': 0,
            'total_issues': 0,
            'duplicates_count': 0,
            'conflicts_count': 0,
            'missing_mesh_count': 0,
            'missing_tex_count': 0,
            'corrupt_count': 0,
            'non_ts4_count': 0,
            'script_issue_count': 0,
            'garbage_count': 0,
            'merged_packages_count': 0,
            'merged_submods_checked': 0,
        }
        STATE.error_message = None
        STATE.start_time = 0.0
        STATE.elapsed_time = 0.0


def format_file_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    elif size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    elif size_bytes < 1024 * 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.1f} MB"
    else:
        return f"{size_bytes / (1024 * 1024 * 1024):.2f} GB"


def _calc_fast_partial_hash(file_path: str, size: int) -> str:
    """Вычисляет быстрый хеш краевых срезов файла (первые 8 КБ + последние 8 КБ)."""
    try:
        with open(file_path, 'rb') as f:
            if size <= 16384:
                data = f.read(16384)
            else:
                head = f.read(8192)
                f.seek(size - 8192)
                tail = f.read(8192)
                data = head + tail
            return hashlib.blake2b(data, digest_size=16).hexdigest()
    except Exception:
        return ''


def _calc_file_md5(file_path: str, max_bytes: int = 64 * 1024 * 1024) -> str:
    """Вычисляет полный MD5 хеш файла (до max_bytes для ускорения)."""
    h = hashlib.md5()
    try:
        with open(file_path, 'rb') as f:
            read_so_far = 0
            while read_so_far < max_bytes:
                chunk = f.read(65536)
                if not chunk:
                    break
                h.update(chunk)
                read_so_far += len(chunk)
        return h.hexdigest()
    except Exception:
        return ''


def _inspect_single_package(item: Dict[str, Any]) -> Dict[str, Any]:
    """
    Парсит один .package файл и возвращает словарь с ресурсами, CASP, OBJD и манифестом.
    Предназначен для параллельного выполнения в ThreadPoolExecutor.
    """
    fpath = item['full_path']
    rel_p = item['rel_path']

    # 1. Проверяем заголовок DBPF
    try:
        with open(fpath, 'rb') as f:
            head = f.read(96)
    except Exception as e:
        return {
            'rel_path': rel_p,
            'is_corrupt': True,
            'is_non_ts4': False,
            'error_msg': f"Ошибка доступа к файлу: {e}",
            'is_merged': False,
            'submods': [],
            'casps': [],
            'objds': [],
            'resources': [],
        }

    if len(head) < 96 or head[:4] != b'DBPF':
        return {
            'rel_path': rel_p,
            'is_corrupt': True,
            'is_non_ts4': False,
            'error_msg': "Не является корректным DBPF архивом",
            'is_merged': False,
            'submods': [],
            'casps': [],
            'objds': [],
            'resources': [],
        }

    major, minor = struct.unpack_from('<II', head, 4)
    # The Sims 2 DBPF 1.x
    if major == 1:
        return {
            'rel_path': rel_p,
            'is_corrupt': False,
            'is_non_ts4': True,
            'error_msg': "Файл пакета The Sims 2 (DBPF 1.x). Несовместим с The Sims 4.",
            'is_merged': False,
            'submods': [],
            'casps': [],
            'objds': [],
            'resources': [],
        }

    # 2. Открываем пакет через парсер DBPF
    try:
        pkg = open_package(fpath)
    except Exception as pe:
        return {
            'rel_path': rel_p,
            'is_corrupt': True,
            'is_non_ts4': False,
            'error_msg': f"Невозможно прочесть DBPF заголовок: {pe}",
            'is_merged': False,
            'submods': [],
            'casps': [],
            'objds': [],
            'resources': [],
        }

    if pkg is None or not pkg.entries:
        return {
            'rel_path': rel_p,
            'is_corrupt': True,
            'is_non_ts4': False,
            'error_msg': "Пакет не содержит ни одной записи DBPF",
            'is_merged': False,
            'submods': [],
            'casps': [],
            'objds': [],
            'resources': [],
        }

    # The Sims 3 проверка (DBPF 2.0 с ресурсами TS3 VPXY / MODL и без типов TS4)
    ts3_marker_types = {0x736884F8, 0x01D10F34, 0x025ED6F4, 0x021D7E8C}
    pkg_entry_types = {e.type for e in pkg.entries}
    if major == 2 and minor == 0 and (pkg_entry_types & ts3_marker_types) and (enums.T_CASP not in pkg_entry_types):
        return {
            'rel_path': rel_p,
            'is_corrupt': False,
            'is_non_ts4': True,
            'error_msg': "Файл пакета The Sims 3 (DBPF 2.0). Несовместим с The Sims 4.",
            'is_merged': False,
            'submods': [],
            'casps': [],
            'objds': [],
            'resources': [],
        }

    # 3. Merged Manifest & 4-5. Сбор ресурсов, CASP и OBJD
    manifest_entries = pkg.by_type(MANIFEST_TYPE)
    sub_packages = []
    is_merged = bool(manifest_entries)
    resources = []
    objds = []
    casps = []

    with pkg.open_stream():
        if manifest_entries:
            try:
                m_data = pkg.read(manifest_entries[0])
                raw_subs = parse_merge_manifest(m_data)
                if raw_subs:
                    for s in raw_subs:
                        s_keys = [k for k in s.get('keys', ())]
                        s_size = 0
                        for k in s_keys:
                            rk = ResourceKey(k[0], k[1], k[2]) if isinstance(k, (tuple, list)) else k
                            e = pkg.get_entry(rk)
                            if e:
                                s_size += e.filesize
                        sub_packages.append({
                            'name': s.get('name', ''),
                            'keys': s_keys,
                            'size': s_size,
                            'size_formatted': format_file_size(s_size),
                        })
            except Exception:
                pass

        casp_entries = []
        for entry in pkg.entries:
            tup = (entry.type, entry.instance)
            resources.append(tup)
            if entry.type == enums.T_CASP:
                casp_entries.append(entry)
            elif entry.type in (enums.T_OBJD, enums.T_COBJ, T_TUNING, T_SIMDATA):
                objds.append(tup)

        casp_entries.sort(key=lambda e: e.offset)
        for c_entry in casp_entries:
            try:
                c_data = pkg.read(c_entry)
                c_part = casp.parse(c_data)
                if c_part and c_part.tgis:
                    lods = []
                    for lod_idx, lod in enumerate(c_part.lods):
                        geom_keys = []
                        for k_idx in lod.get('keys', []):
                            if 0 <= k_idx < len(c_part.tgis):
                                mk = c_part.tgis[k_idx]
                                if (mk.type == enums.T_GEOM or mk.type in (enums.T_MODL, enums.T_MLOD)) and mk.instance != 0:
                                    geom_keys.append((mk.type, mk.group, mk.instance))
                        if geom_keys:
                            lods.append({'lod': lod.get('level', lod_idx), 'geom_keys': geom_keys})

                    diff_key = None
                    diff_idx = getattr(c_part, 'diffuse_index', 255)
                    if 0 <= diff_idx < len(c_part.tgis):
                        tk = c_part.tgis[diff_idx]
                        if tk.instance != 0:
                            diff_key = (tk.type, tk.group, tk.instance)

                    emission_key = None
                    em_idx = getattr(c_part, 'emission_index', 255)
                    if 0 <= em_idx < len(c_part.tgis):
                        ek = c_part.tgis[em_idx]
                        if ek.instance != 0:
                            emission_key = (ek.type, ek.group, ek.instance)

                    casps.append({
                        'instance': c_entry.instance,
                        'key': (c_entry.type, c_entry.group, c_entry.instance),
                        'name': c_part.name or f"CASP_{c_entry.instance:016X}",
                        'body_type': getattr(c_part, 'body_type', 0) or 0,
                        'lods': lods,
                        'diff_key': diff_key,
                        'emission_key': emission_key,
                    })
            except Exception:
                pass

    return {
        'rel_path': rel_p,
        'is_corrupt': False,
        'is_non_ts4': False,
        'error_msg': '',
        'is_merged': is_merged,
        'submods': sub_packages,
        'casps': casps,
        'objds': objds,
        'resources': resources,
    }


def _run_diagnostics(mods_dir: str, game_dir: Optional[str] = None):
    STATE.start_time = time.time()
    with STATE.lock:
        STATE.running = True
        STATE.status = 'scanning'
        STATE.error_message = None
        STATE._cancel_requested = False
        STATE.issues = []
        STATE._problem_mods = set()
        STATE._dup_mods = set()
        STATE._dup_groups = set()
        STATE._conflict_mods = set()
        STATE._mesh_mods = set()
        STATE._tex_mods = set()
        STATE._corrupt_mods = set()
        STATE._non_ts4_mods = set()
        STATE._script_mods = set()
        STATE._garbage_mods = set()
        STATE.merged_packages_count = 0
        STATE.merged_submods_count = 0
        STATE.stats = {
            'total_scanned': 0,
            'total_issues': 0,
            'duplicates_count': 0,
            'conflicts_count': 0,
            'missing_mesh_count': 0,
            'missing_tex_count': 0,
            'corrupt_count': 0,
            'non_ts4_count': 0,
            'script_issue_count': 0,
            'garbage_count': 0,
            'merged_packages_count': 0,
            'merged_submods_checked': 0,
        }

    try:
        norm_mods = os.path.abspath(mods_dir)
        if not os.path.isdir(norm_mods):
            raise ValueError(f"Директория модов не найдена: {mods_dir}")

        # Автоматическое определение папки игры, если не передана явно
        if not game_dir:
            if os.path.isfile(CONFIG_FILE):
                try:
                    with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                        cfg = json.load(f)
                        game_dir = cfg.get('gameDir')
                except Exception:
                    pass
            if not game_dir:
                for candidate in (
                    r'C:\Program Files (x86)\Origin Games\The Sims 4',
                    r'C:\Program Files\EA Games\The Sims 4',
                    r'C:\Program Files (x86)\Steam\steamapps\common\The Sims 4',
                    r'C:\Games\The Sims 4',
                    r'D:\Games\The Sims 4',
                ):
                    if os.path.isdir(os.path.join(candidate, 'Data', 'Client')):
                        game_dir = candidate
                        break

        # Подгружаем индекс ресурсов оригинальной игры и внешних папок модов
        for idx_name in gameindex.INDEX_NAMES:
            try:
                gameindex.reload(idx_name)
            except Exception:
                pass

        # Если game еще не загружен, но папка игры найдена — инициируем индексацию и загрузку
        if not gameindex.get('game') and game_dir and os.path.isdir(game_dir):
            try:
                gameindex.ensure_indexed_async(game_dir, 'game')
                gameindex.reload('game')
            except Exception:
                pass

        # Если mods_default еще не загружен, проверяем наличие стандартной папки Mods
        try:
            default_mods_dir = os.path.join(os.path.expanduser('~'), 'Documents', 'Electronic Arts', 'The Sims 4', 'Mods')
            if os.path.isdir(default_mods_dir) and os.path.normcase(os.path.abspath(mods_dir)) != os.path.normcase(os.path.abspath(default_mods_dir)):
                if not gameindex.get('mods_default'):
                    gameindex.build_async(default_mods_dir, 'mods_default')
        except Exception:
            pass

        merged_pkgs_count = 0

        # =====================================================================
        # ФАЗА 1: Обход файловой системы и сбор файлов
        # =====================================================================
        with STATE.lock:
            STATE.current_stage = 'collecting_files'

        all_entries = []
        for root, dirs, files in os.walk(norm_mods):
            if STATE._cancel_requested:
                break
            rel_dir = os.path.relpath(root, norm_mods)
            depth = 0 if rel_dir == '.' else rel_dir.count(os.sep) + 1

            for name in files:
                full_p = os.path.join(root, name)
                rel_p = os.path.relpath(full_p, norm_mods).replace('\\', '/')
                ext = os.path.splitext(name)[1].lower()
                all_entries.append({
                    'full_path': full_p,
                    'rel_path': rel_p,
                    'name': name,
                    'ext': ext,
                    'depth': depth,
                })

        if STATE._cancel_requested:
            with STATE.lock:
                STATE.status = 'cancelled'
                STATE.running = False
                STATE.elapsed_time = time.time() - STATE.start_time
            return

        total_files = len(all_entries)
        with STATE.lock:
            STATE.total_files = total_files

        # =====================================================================
        # ФАЗА 2: Анализ файлов, архивов, мусора и скриптов
        # =====================================================================
        with STATE.lock:
            STATE.current_stage = 'analyzing_files'

        size_groups: Dict[int, List[Dict[str, Any]]] = {}
        package_entries = []
        script_entries = []

        for idx, item in enumerate(all_entries):
            if STATE._cancel_requested:
                break

            with STATE.lock:
                STATE.scanned_files = idx + 1
                STATE.percent = (idx + 1) / max(total_files, 1) * 35.0
                STATE.current_file = item['rel_path']

            fpath = item['full_path']
            ext = item['ext']
            fname_lower = item['name'].lower()

            try:
                st = os.stat(fpath)
                item['size'] = st.st_size
                item['mtime'] = st.st_mtime
                item['size_formatted'] = format_file_size(st.st_size)
                item['mtime_formatted'] = time.strftime('%Y-%m-%d %H:%M', time.localtime(st.st_mtime))
            except Exception as e:
                _add_issue({
                    'type': 'corrupt',
                    'severity': 'error',
                    'file_path': item['rel_path'],
                    'file_name': item['name'],
                    'file_size': 0,
                    'file_size_formatted': '0 B',
                    'mtime': 0,
                    'mtime_formatted': '',
                    'is_merged': False,
                    'title': 'Ошибка доступа к файлу',
                    'details': str(e),
                    'resource_type': 'File',
                })
                continue

            # 1. Забытые архивы .zip / .rar / .7z
            if ext in ARCHIVE_EXTENSIONS:
                _add_issue({
                    'type': 'garbage',
                    'severity': 'warning',
                    'file_path': item['rel_path'],
                    'file_name': item['name'],
                    'file_size': item['size'],
                    'file_size_formatted': item['size_formatted'],
                    'mtime': item['mtime'],
                    'mtime_formatted': item['mtime_formatted'],
                    'is_merged': False,
                    'title': 'Архив в папке Mods',
                    'details': 'Игра The Sims 4 не распаковывает архивы автоматически. Извлеките содержимое или удалите архив.',
                    'resource_type': 'Archive',
                    'can_delete_file': True,
                })
                continue

            # 2. Немодовый мусор (картинки, текстовики, логи, temp)
            if (ext in GARBAGE_EXTENSIONS or fname_lower in GARBAGE_EXACT_NAMES) and ext not in VALID_MOD_EXTENSIONS and ext not in VALID_SCRIPT_EXTENSIONS:
                is_cfg = False
                base_no_ext, _ = os.path.splitext(fname_lower)
                if ext in ('.txt', '.ini', '.cfg', '.json', '.xml', '.log', '.dat'):
                    if any(kw in base_no_ext for kw in CONFIG_KEYWORDS) or base_no_ext.startswith(('mc_', 'ww_', 'ts4_', 'mccc')):
                        is_cfg = True

                _add_issue({
                    'type': 'garbage',
                    'severity': 'warning' if is_cfg else 'info',
                    'file_path': item['rel_path'],
                    'file_name': item['name'],
                    'file_size': item['size'],
                    'file_size_formatted': item['size_formatted'],
                    'mtime': item['mtime'],
                    'mtime_formatted': item['mtime_formatted'],
                    'is_merged': False,
                    'is_config_file': is_cfg,
                    'title': 'Файл конфигурации/настроек мода' if is_cfg else 'Лишний файл в папке Mods',
                    'details': (
                        'Этот файл может содержать настройки или конфигурацию мода. Не удаляйте его, если не уверены, иначе настройки мода будут сброшены.'
                        if is_cfg else
                        'Изображения, документы и временные файлы не используются игрой, замедляют сканирование и занимают место на диске.'
                    ),
                    'resource_type': 'Config' if is_cfg else 'Garbage',
                    'can_delete_file': True,
                })
                continue

            # 3. Пустой файл (0 байт)
            if item['size'] == 0:
                _add_issue({
                    'type': 'corrupt',
                    'severity': 'error',
                    'file_path': item['rel_path'],
                    'file_name': item['name'],
                    'file_size': 0,
                    'file_size_formatted': '0 B',
                    'mtime': item['mtime'],
                    'mtime_formatted': item['mtime_formatted'],
                    'is_merged': False,
                    'title': 'Пустой файл (0 байт)',
                    'details': 'Файл поврежден или не загрузился до конца. Игра не сможет его прочесть.',
                    'resource_type': 'File',
                    'can_delete_file': True,
                    'can_disable_file': True,
                })
                continue

            # 4. Скрипты (.ts4script / .ts4scriptoff) — сохраняем для взаимной проверки на конфликты
            if ext in VALID_SCRIPT_EXTENSIONS:
                script_entries.append(item)
                if item['size'] > 512:
                    size_groups.setdefault(item['size'], []).append(item)
                continue

            # 5. Пакеты .package / .packageoff
            if ext in VALID_MOD_EXTENSIONS:
                package_entries.append(item)
                if item['size'] > 512:
                    size_groups.setdefault(item['size'], []).append(item)

        if STATE._cancel_requested:
            with STATE.lock:
                STATE.status = 'cancelled'
                STATE.running = False
                STATE.elapsed_time = time.time() - STATE.start_time
            return

        # =====================================================================
        # ФАЗА 2b: Проверка скриптов ТОЛЬКО на взаимные конфликты модулей
        # =====================================================================
        parsed_scripts = []
        for s_item in script_entries:
            if STATE._cancel_requested:
                break
            fpath = s_item['full_path']
            try:
                with zipfile.ZipFile(fpath, 'r') as zf:
                    modules = {}
                    for info in zf.infolist():
                        if info.is_dir():
                            continue
                        orig_name = info.filename.replace('\\', '/').strip('/')
                        orig_lower = orig_name.lower()
                        if orig_lower.endswith(('.pyc', '.py')):
                            mod_ident = re.sub(r'\.py[co]?$', '', orig_lower)
                            if mod_ident and mod_ident != '__init__':
                                modules[mod_ident] = orig_name
                    parsed_scripts.append({
                        'item': s_item,
                        'modules': modules
                    })
            except Exception as ze:
                _add_issue({
                    'type': 'corrupt',
                    'severity': 'error',
                    'file_path': s_item['rel_path'],
                    'file_name': s_item['name'],
                    'file_size': s_item['size'],
                    'file_size_formatted': s_item['size_formatted'],
                    'mtime': s_item['mtime'],
                    'mtime_formatted': s_item['mtime_formatted'],
                    'is_merged': False,
                    'title': 'Поврежденный скриптовый архив .ts4script',
                    'details': f'Невозможно открыть архив скрипта: {ze}',
                    'resource_type': 'Script',
                    'can_delete_file': True,
                    'can_disable_file': True,
                })

        # Поиск пересекающихся модулей между разными скриптовыми модами
        module_to_scripts: Dict[str, List[Tuple[Dict[str, Any], str]]] = {}
        for s in parsed_scripts:
            for mod_ident, orig_name in s['modules'].items():
                module_to_scripts.setdefault(mod_ident, []).append((s['item'], orig_name))

        pair_conflicts: Dict[Tuple[str, str], Set[str]] = {}
        for mod_ident, script_refs in module_to_scripts.items():
            if len(script_refs) < 2:
                continue
            for i in range(len(script_refs)):
                for j in range(i + 1, len(script_refs)):
                    item_a, orig_a = script_refs[i]
                    item_b, orig_b = script_refs[j]
                    if item_a['rel_path'] == item_b['rel_path']:
                        continue
                    # Исключаем полные дубликаты файла (они обрабатываются в секции дубликатов)
                    if item_a['size'] == item_b['size'] and _calc_file_md5(item_a['full_path']) == _calc_file_md5(item_b['full_path']):
                        continue
                    p_ab = (item_a['rel_path'], item_b['rel_path'])
                    p_ba = (item_b['rel_path'], item_a['rel_path'])
                    pair_conflicts.setdefault(p_ab, set()).add(orig_a)
                    pair_conflicts.setdefault(p_ba, set()).add(orig_b)

        script_items_map = {s['item']['rel_path']: s['item'] for s in parsed_scripts}
        script_pair_counter = 0
        seen_pairs = set()
        for (path_a, path_b), shared_modules in pair_conflicts.items():
            if (path_a, path_b) in seen_pairs:
                continue
            seen_pairs.add((path_a, path_b))
            item_a = script_items_map.get(path_a)
            item_b = script_items_map.get(path_b)
            if not item_a or not item_b:
                continue

            canonical_pair = tuple(sorted([path_a, path_b]))
            grp_id = f"script_conflict_{hashlib.md5((canonical_pair[0] + '::' + canonical_pair[1]).encode('utf-8')).hexdigest()[:10]}"
            shared_list = sorted(list(shared_modules))
            shared_count = len(shared_list)
            shared_str = ", ".join(shared_list[:4]) + ("..." if shared_count > 4 else "")

            _add_issue({
                'type': 'script_issue',
                'severity': 'error',
                'file_path': item_a['rel_path'],
                'file_name': item_a['name'],
                'file_size': item_a['size'],
                'file_size_formatted': item_a['size_formatted'],
                'mtime': item_a['mtime'],
                'mtime_formatted': item_a['mtime_formatted'],
                'is_merged': False,
                'title': f'Конфликт скрипта с «{item_b["name"]}»',
                'details': f'Обнаружен конфликт скриптовых модулей с модом «{item_b["name"]}» ({item_b["rel_path"]}). Одинаковые файлы/модули ({shared_count}): {shared_str}. Одновременная работа этих модов может приводить к сбоям или перезаписи логики в игре.',
                'resource_type': 'Script Conflict',
                'item_name': f'Модуль: {shared_list[0]}',
                'missing_key': ", ".join(shared_list[:3]),
                'dup_group_id': grp_id,
                'dup_target_file': item_b['rel_path'],
                'dup_target_name': item_b['name'],
                'can_delete_file': True,
                'can_disable_file': True,
            })

        # =====================================================================
        # ФАЗА 3: Многоуровневый поиск дубликатов (Срез + MD5)
        # =====================================================================
        with STATE.lock:
            STATE.current_stage = 'detecting_duplicates'

        dup_group_counter = 1
        for sz, candidates in size_groups.items():
            if STATE._cancel_requested:
                break
            if len(candidates) < 2:
                continue

            # Уровень 2: Быстрый хеш краевых срезов (head 8KB + tail 8KB)
            partial_map: Dict[str, List[Dict[str, Any]]] = {}
            for cand in candidates:
                ph = _calc_fast_partial_hash(cand['full_path'], sz)
                if ph:
                    partial_map.setdefault(ph, []).append(cand)

            # Уровень 3: Полный MD5 только для тех, у кого совпал краевой срез
            for ph, p_cand_list in partial_map.items():
                if len(p_cand_list) < 2:
                    continue

                md5_map: Dict[str, List[Dict[str, Any]]] = {}
                for cand in p_cand_list:
                    md5_val = _calc_file_md5(cand['full_path'])
                    if md5_val:
                        md5_map.setdefault(md5_val, []).append(cand)

                for md5_val, dup_list in md5_map.items():
                    if len(dup_list) > 1:
                        group_id = f"dup_md5_{dup_group_counter}"
                        dup_group_counter += 1

                        dup_list.sort(key=lambda x: (len(x['rel_path']), x['rel_path']))
                        for d_idx, item in enumerate(dup_list):
                            partner = dup_list[0 if d_idx != 0 else 1]
                            _add_issue({
                                'type': 'duplicate',
                                'severity': 'warning',
                                'file_path': item['rel_path'],
                                'file_name': item['name'],
                                'file_size': item['size'],
                                'file_size_formatted': item['size_formatted'],
                                'mtime': item['mtime'],
                                'mtime_formatted': item['mtime_formatted'],
                                'is_merged': False,
                                'title': 'Точная копия файла (100% MD5 дубликат)',
                                'details': f"Идентичен файлу: {partner['rel_path']}",
                                'resource_type': 'Package',
                                'dup_group_id': group_id,
                                'dup_target_file': partner['rel_path'],
                                'is_exact_md5': True,
                                'is_primary_clone': (d_idx == 0),
                                'can_delete_file': True,
                                'can_disable_file': True,
                            })

        if STATE._cancel_requested:
            with STATE.lock:
                STATE.status = 'cancelled'
                STATE.running = False
                STATE.elapsed_time = time.time() - STATE.start_time
            return

        # =====================================================================
        # ФАЗА 4: Разбор пакетов, SQLite Кэш и построение карты ресурсов
        # =====================================================================
        with STATE.lock:
            STATE.current_stage = 'inspecting_packages'

        # Пакетный запрос к SQLite кэшу диагностики
        cache_query_items = [(p['rel_path'], p['mtime'], p['size']) for p in package_entries]
        cached_data_map = cache_db.get_modcheck_cache_batch(cache_query_items)

        uncached_entries = []
        parsed_results_map: Dict[str, Dict[str, Any]] = {}

        # Сразу подсчитываем данные из SQLite кэша
        merged_pkgs_count = 0
        merged_submods_count = 0
        for p_item in package_entries:
            rp = p_item['rel_path']
            if rp in cached_data_map:
                c_data = cached_data_map[rp]
                parsed_results_map[rp] = c_data
                if c_data.get('is_merged'):
                    merged_pkgs_count += 1
                    merged_submods_count += len(c_data.get('submods', []))
            else:
                uncached_entries.append(p_item)

        with STATE.lock:
            STATE.merged_packages_count = merged_pkgs_count
            STATE.merged_submods_count = merged_submods_count
            STATE.stats['merged_packages_count'] = merged_pkgs_count
            STATE.stats['merged_submods_checked'] = merged_submods_count

        # Параллельный разбор некэшированных пакетов через ThreadPoolExecutor
        new_cache_rows = []
        if uncached_entries:
            num_workers = min(8, max(2, (os.cpu_count() or 4)))
            with concurrent.futures.ThreadPoolExecutor(max_workers=num_workers) as executor:
                futures = {executor.submit(_inspect_single_package, item): item for item in uncached_entries}
                done_count = 0
                total_uncached = len(uncached_entries)
                for future in concurrent.futures.as_completed(futures):
                    if STATE._cancel_requested:
                        break
                    res = future.result()
                    rp = res['rel_path']
                    parsed_results_map[rp] = res
                    if res.get('is_merged'):
                        merged_pkgs_count += 1
                        merged_submods_count += len(res.get('submods', []))

                    p_orig = futures[future]
                    now_ts = time.time()
                    new_cache_rows.append((
                        rp,
                        p_orig['mtime'],
                        p_orig['size'],
                        1 if res['is_corrupt'] else 0,
                        1 if res['is_merged'] else 0,
                        1 if res['is_non_ts4'] else 0,
                        res['error_msg'],
                        json.dumps(res['submods'], ensure_ascii=False),
                        json.dumps(res['casps'], ensure_ascii=False),
                        json.dumps(res['objds'], ensure_ascii=False),
                        json.dumps(res['resources'], ensure_ascii=False),
                        now_ts
                    ))
                    done_count += 1
                    if done_count % 15 == 0 or done_count == total_uncached or res.get('is_merged'):
                        with STATE.lock:
                            STATE.percent = 35.0 + (done_count / total_uncached) * 35.0
                            STATE.current_file = rp
                            STATE.merged_packages_count = merged_pkgs_count
                            STATE.merged_submods_count = merged_submods_count
                            STATE.stats['merged_packages_count'] = merged_pkgs_count
                            STATE.stats['merged_submods_checked'] = merged_submods_count

            # Сохраняем новые разобранные пакеты в SQLite кэш пачкой
            if new_cache_rows:
                cache_db.save_modcheck_cache_batch(new_cache_rows)
        else:
            with STATE.lock:
                STATE.percent = 70.0

        if STATE._cancel_requested:
            with STATE.lock:
                STATE.status = 'cancelled'
                STATE.running = False
                STATE.elapsed_time = time.time() - STATE.start_time
            return

        # Построение глобального индекса ресурсов для проверки мешей/текстур
        all_mod_resources: Set[Tuple[int, int]] = set()
        all_mod_geoms: Set[int] = set()
        all_mod_textures: Set[int] = set()
        mesh_items_by_stem: Dict[str, List[Dict[str, Any]]] = {}
        STATE._submod_sizes_cache = {}
        for rp, p_data in parsed_results_map.items():
            if p_data.get('is_merged'):
                for sub in p_data.get('submods', []):
                    s_name = sub.get('name')
                    s_sz = sub.get('size', 0)
                    s_fmt = sub.get('size_formatted', '')
                    if s_name:
                        STATE._submod_sizes_cache[(rp, s_name)] = (s_sz, s_fmt)
        merged_pkgs_count = sum(1 for p in parsed_results_map.values() if p.get('is_merged'))
        merged_submods_count = sum(len(p.get('submods', [])) for p in parsed_results_map.values() if p.get('is_merged'))
        with STATE.lock:
            STATE.merged_packages_count = merged_pkgs_count
            STATE.merged_submods_count = merged_submods_count
            STATE.stats['merged_packages_count'] = merged_pkgs_count
            STATE.stats['merged_submods_checked'] = merged_submods_count

        # Карта для обнаружения коллизий идентификаторов: (rtype, inst) -> list of sources
        instance_to_source: Dict[Tuple[int, int], List[Dict[str, Any]]] = {}

        standalone_files_map = {
            _norm_sub_name(os.path.basename(p['rel_path'])): p['rel_path']
            for p in package_entries
        }
        standalone_entries_map = {
            _norm_sub_name(os.path.basename(p['rel_path'])): p
            for p in package_entries
        }

        # Предварительное построение индекса подмодов всех Merge-паков для O(1) поиска дубликатов между паками
        all_merged_submods: Dict[str, List[Dict[str, Any]]] = {}
        for p_item in package_entries:
            rp = p_item['rel_path']
            p_data = parsed_results_map.get(rp)
            if p_data and p_data.get('is_merged'):
                seen_in_pkg = set()
                for sub in p_data.get('submods', []):
                    sub_name = sub.get('name')
                    if not sub_name:
                        continue
                    norm_sub = _norm_sub_name(sub_name)
                    if norm_sub not in seen_in_pkg:
                        seen_in_pkg.add(norm_sub)
                        all_merged_submods.setdefault(norm_sub, []).append({
                            'rel_path': rp,
                            'file_name': p_item['name'],
                            'p_item': p_item,
                            'sub_name': sub_name,
                            'keys': set(tuple(k) for k in sub.get('keys', [])),
                        })

        # Обработка результатов всех пакетов
        for p_item in package_entries:
            rp = p_item['rel_path']
            p_data = parsed_results_map.get(rp)
            if not p_data:
                continue

            # Обработка не-TS4 файлов (The Sims 2 / The Sims 3) -> отправляем в раздел "мусор"
            if p_data.get('is_non_ts4'):
                _add_issue({
                    'type': 'garbage',
                    'severity': 'error',
                    'file_path': rp,
                    'file_name': p_item['name'],
                    'file_size': p_item['size'],
                    'file_size_formatted': p_item['size_formatted'],
                    'mtime': p_item['mtime'],
                    'mtime_formatted': p_item['mtime_formatted'],
                    'is_merged': False,
                    'title': 'Пакет не от The Sims 4',
                    'details': p_data.get('error_msg') or 'Файл создан для другой игры линейки The Sims. Вызывает зависание или сбой при запуске.',
                    'resource_type': 'Non-TS4',
                    'can_delete_file': True,
                    'can_disable_file': True,
                })
                continue

            # Обработка поврежденных пакетов
            if p_data.get('is_corrupt'):
                _add_issue({
                    'type': 'corrupt',
                    'severity': 'error',
                    'file_path': rp,
                    'file_name': p_item['name'],
                    'file_size': p_item['size'],
                    'file_size_formatted': p_item['size_formatted'],
                    'mtime': p_item['mtime'],
                    'mtime_formatted': p_item['mtime_formatted'],
                    'is_merged': False,
                    'title': 'Поврежденный файл .package',
                    'details': p_data.get('error_msg') or 'Невозможно прочесть DBPF заголовок',
                    'resource_type': 'Package',
                    'can_delete_file': True,
                    'can_disable_file': True,
                })
                continue

            is_merged = p_data.get('is_merged', False)
            sub_packages = p_data.get('submods', [])

            # Наполнение глобального индекса ресурсов (включая обычные и объектные меши)
            for item in p_data.get('resources', []):
                r_type, r_inst = item[0], item[1]
                tup = (r_type, r_inst)
                all_mod_resources.add(tup)
                if r_type == enums.T_GEOM or r_type in (enums.T_MODL, enums.T_MLOD):
                    all_mod_geoms.add(r_inst)
                elif r_type in enums.TEXTURE_TYPES:
                    all_mod_textures.add(r_inst)

            # Наполнение из подмодов Merge-паков (манифест объединения)
            for sub in sub_packages:
                for k in sub.get('keys', []):
                    k_type = k[0]
                    k_inst = k[2]
                    if k_type == enums.T_GEOM or k_type in (enums.T_MODL, enums.T_MLOD):
                        all_mod_geoms.add(k_inst)
                    elif k_type in enums.TEXTURE_TYPES:
                        all_mod_textures.add(k_inst)

            # Регистрация элементов, содержащих 3D-меши, для сопоставления связей перекрасок и компаньонов
            if is_merged:
                for sub in sub_packages:
                    s_name = sub.get('name')
                    if not s_name:
                        continue
                    has_sub_geom = any(k[0] == enums.T_GEOM or k[0] in (enums.T_MODL, enums.T_MLOD) for k in sub.get('keys', []))
                    if has_sub_geom:
                        s_stem = normalize_mod_stem(s_name)
                        if s_stem and len(s_stem) >= 3:
                            mesh_items_by_stem.setdefault(s_stem, []).append({
                                'file_path': rp,
                                'file_name': p_item['name'],
                                'is_merged': True,
                                'submod_name': s_name,
                            })
            else:
                has_pkg_geom = any(r[0] == enums.T_GEOM or r[0] in (enums.T_MODL, enums.T_MLOD) for r in p_data.get('resources', []))
                if has_pkg_geom:
                    p_stem = normalize_mod_stem(p_item['name'])
                    if p_stem and len(p_stem) >= 3:
                        mesh_items_by_stem.setdefault(p_stem, []).append({
                            'file_path': rp,
                            'file_name': p_item['name'],
                            'is_merged': False,
                            'submod_name': None,
                        })

            # Проверка дубликатов подмодов в Merge-паках
            if is_merged:
                submod_name_seen_here: Dict[str, List[Dict[str, Any]]] = {}
                for sub_idx, sub in enumerate(sub_packages):
                    sub_name = sub['name']
                    norm_sub = _norm_sub_name(sub_name)
                    sub_keys = set(tuple(k) for k in sub.get('keys', []))
                    s_sz, s_fmt = STATE._submod_sizes_cache.get((rp, sub_name), (sub.get('size', 0), sub.get('size_formatted', '')))

                    # 1. Дубликат внутри одного Merge-пака (требуется фактическое пересечение ресурсных ключей)
                    prev_submods = submod_name_seen_here.get(norm_sub, [])
                    matching_prev = []
                    m_sub_keys = _meaningful_res_keys(sub_keys)
                    for prev_s in prev_submods:
                        m_prev_keys = _meaningful_res_keys(prev_s.get('keys', set()))
                        if m_sub_keys and m_prev_keys:
                            if bool(m_sub_keys & m_prev_keys):
                                matching_prev.append(prev_s)
                        elif not m_sub_keys and not m_prev_keys:
                            matching_prev.append(prev_s)

                    if matching_prev:
                        dup_grp_id = f"dup_intra_{rp}_{norm_sub}"
                        # Добавляем предыдущие экземпляры, если они еще не были добавлены как issue
                        for p_inst in matching_prev:
                            if not p_inst.get('issue_added'):
                                p_sz, p_fmt = STATE._submod_sizes_cache.get((rp, p_inst['name']), (p_inst.get('size', 0), p_inst.get('size_formatted', '')))
                                _add_issue({
                                    'type': 'duplicate',
                                    'severity': 'warning',
                                    'file_path': rp,
                                    'file_name': p_item['name'],
                                    'file_size': p_item['size'],
                                    'file_size_formatted': p_item['size_formatted'],
                                    'submod_size': p_sz,
                                    'submod_size_formatted': p_fmt,
                                    'mtime': p_item['mtime'],
                                    'mtime_formatted': p_item['mtime_formatted'],
                                    'is_merged': True,
                                    'submod_name': p_inst['name'],
                                    'submod_index': p_inst['index'],
                                    'merge_parent_path': rp,
                                    'title': 'Дубликат внутри одного Merge-пака',
                                    'details': f'Подмод "{p_inst["name"]}" повторно включен в этот объединенный пак.',
                                    'resource_type': 'Merged Submod',
                                    'dup_group_id': dup_grp_id,
                                    'dup_target_file': rp,
                                    'dup_target_is_merged': True,
                                    'dup_target_submod': sub_name,
                                    'dup_target_submod_index': sub_idx,
                                    'dup_target_name': f"{sub_name} (в {p_item['name']})",
                                    'can_delete_submod': True,
                                })
                                p_inst['issue_added'] = True

                        first_prev = matching_prev[0]
                        _add_issue({
                            'type': 'duplicate',
                            'severity': 'warning',
                            'file_path': rp,
                            'file_name': p_item['name'],
                            'file_size': p_item['size'],
                            'file_size_formatted': p_item['size_formatted'],
                            'submod_size': s_sz,
                            'submod_size_formatted': s_fmt,
                            'mtime': p_item['mtime'],
                            'mtime_formatted': p_item['mtime_formatted'],
                            'is_merged': True,
                            'submod_name': sub_name,
                            'submod_index': sub_idx,
                            'merge_parent_path': rp,
                            'title': 'Дубликат внутри одного Merge-пака',
                            'details': f'Подмод "{sub_name}" повторно включен в этот объединенный пак.',
                            'resource_type': 'Merged Submod',
                            'dup_group_id': dup_grp_id,
                            'dup_target_file': rp,
                            'dup_target_is_merged': True,
                            'dup_target_submod': first_prev['name'],
                            'dup_target_submod_index': first_prev['index'],
                            'dup_target_name': f"{first_prev['name']} (в {p_item['name']})",
                            'can_delete_submod': True,
                        })

                    submod_name_seen_here.setdefault(norm_sub, []).append({
                        'name': sub_name,
                        'keys': sub_keys,
                        'index': sub_idx,
                        'size': s_sz,
                        'size_formatted': s_fmt,
                        'issue_added': bool(matching_prev),
                    })

                    # 2. Подмод из пака дублирует отдельный файл
                    standalone_partner = standalone_files_map.get(norm_sub)
                    if standalone_partner and standalone_partner != rp:
                        st_item = standalone_entries_map.get(norm_sub)
                        st_data = parsed_results_map.get(standalone_partner) if standalone_partner else None
                        has_st_overlap = True
                        if st_data and sub_keys:
                            st_resources = _meaningful_res_keys(st_data.get('resources', []))
                            sub_res_pairs = _meaningful_res_keys(sub_keys)
                            if st_resources and sub_res_pairs:
                                has_st_overlap = bool(st_resources & sub_res_pairs)

                        if has_st_overlap:
                            dup_grp_id = f"dup_sub_{norm_sub}"
                            _add_issue({
                                'type': 'duplicate',
                                'severity': 'warning',
                                'file_path': rp,
                                'file_name': p_item['name'],
                                'file_size': p_item['size'],
                                'file_size_formatted': p_item['size_formatted'],
                                'mtime': p_item['mtime'],
                                'mtime_formatted': p_item['mtime_formatted'],
                                'is_merged': True,
                                'submod_name': sub_name,
                                'submod_index': sub_idx,
                                'merge_parent_path': rp,
                                'title': 'Подмод из пака дублирует отдельный файл',
                                'details': f'Подмод "{sub_name}" из этого пака уже установлен как отдельный файл: {standalone_partner}',
                                'resource_type': 'Merged Submod',
                                'dup_group_id': dup_grp_id,
                                'dup_target_file': standalone_partner,
                                'dup_target_name': os.path.basename(standalone_partner),
                                'dup_target_is_merged': False,
                                'dup_target_submod': None,
                                'can_delete_submod': True,
                            })
                            if st_item:
                                _add_issue({
                                    'type': 'duplicate',
                                    'severity': 'warning',
                                    'file_path': standalone_partner,
                                    'file_name': st_item['name'],
                                    'file_size': st_item['size'],
                                    'file_size_formatted': st_item['size_formatted'],
                                    'mtime': st_item['mtime'],
                                    'mtime_formatted': st_item['mtime_formatted'],
                                    'is_merged': False,
                                    'submod_name': None,
                                    'title': 'Файл дублируется внутри Merge-пака',
                                    'details': f'Этот файл уже упакован как подмод "{sub_name}" в пак: {rp}',
                                    'resource_type': 'Package',
                                    'dup_group_id': dup_grp_id,
                                    'dup_target_file': rp,
                                    'dup_target_name': f'{sub_name} (в {p_item["name"]})',
                                    'dup_target_is_merged': True,
                                    'dup_target_submod': sub_name,
                                    'can_delete_file': True,
                                })

                    # 3. Дубликат подмода между разными Merge-паками
                    other_merged = [m for m in all_merged_submods.get(norm_sub, []) if m['rel_path'] != rp]
                    for partner_m in other_merged:
                        partner_keys = partner_m.get('keys', set())
                        has_merge_overlap = True
                        if sub_keys and partner_keys:
                            m_sub_keys = _meaningful_res_keys(sub_keys)
                            m_partner_keys = _meaningful_res_keys(partner_keys)
                            if m_sub_keys and m_partner_keys:
                                has_merge_overlap = bool(m_sub_keys & m_partner_keys)
                        if has_merge_overlap:
                            dup_grp_id = f"dup_sub_{norm_sub}"
                            _add_issue({
                                'type': 'duplicate',
                                'severity': 'warning',
                                'file_path': rp,
                                'file_name': p_item['name'],
                                'file_size': p_item['size'],
                                'file_size_formatted': p_item['size_formatted'],
                                'mtime': p_item['mtime'],
                                'mtime_formatted': p_item['mtime_formatted'],
                                'is_merged': True,
                                'submod_name': sub_name,
                                'submod_index': sub_idx,
                                'merge_parent_path': rp,
                                'title': 'Подмод дублируется в другом Merge-паке',
                                'details': f'Подмод "{sub_name}" уже включен в другой объединенный пак: {partner_m["rel_path"]}',
                                'resource_type': 'Merged Submod',
                                'dup_group_id': dup_grp_id,
                                'dup_target_file': partner_m['rel_path'],
                                'dup_target_name': f'{partner_m["sub_name"]} (в {partner_m["file_name"]})',
                                'dup_target_is_merged': True,
                                'dup_target_submod': partner_m['sub_name'],
                                'can_delete_submod': True,
                            })
                            break

            # O(1) обратный индекс ключей подмодов для ускорения коллизий ID (CASP, OBJD, COBJ, Tuning)
            res_key_to_sub = {}
            res_type_inst_to_sub = {}
            inst_to_sub = {}
            if is_merged and sub_packages:
                for sub in sub_packages:
                    s_name = sub.get('name')
                    if not s_name:
                        continue
                    for k in sub.get('keys', []):
                        k_tup = tuple(k)
                        res_key_to_sub[k_tup] = s_name
                        if len(k) >= 3:
                            res_type_inst_to_sub[(k[0], k[2])] = s_name
                            inst_to_sub[k[2]] = s_name

            for c_info in p_data.get('casps', []):
                key = (enums.T_CASP, c_info['instance'])
                c_key = tuple(c_info['key']) if c_info.get('key') else None
                c_sub = None
                if is_merged:
                    c_sub = res_key_to_sub.get(c_key) or res_type_inst_to_sub.get(key) or inst_to_sub.get(c_info['instance'])
                instance_to_source.setdefault(key, []).append({
                    'rel_path': rp,
                    'file_name': p_item['name'],
                    'file_size': p_item['size'],
                    'file_size_formatted': p_item['size_formatted'],
                    'mtime': p_item['mtime'],
                    'mtime_formatted': p_item['mtime_formatted'],
                    'is_merged': is_merged,
                    'submod_name': c_sub,
                    'part_name': c_info.get('name') or c_sub,
                })

            for (o_type, o_inst) in p_data.get('objds', []):
                key = (o_type, o_inst)
                o_sub = None
                if is_merged:
                    o_sub = res_type_inst_to_sub.get(key) or inst_to_sub.get(o_inst)
                instance_to_source.setdefault(key, []).append({
                    'rel_path': rp,
                    'file_name': p_item['name'],
                    'file_size': p_item['size'],
                    'file_size_formatted': p_item['size_formatted'],
                    'mtime': p_item['mtime'],
                    'mtime_formatted': p_item['mtime_formatted'],
                    'is_merged': is_merged,
                    'submod_name': o_sub,
                    'part_name': o_sub,
                })

        # Поиск и регистрация коллизий идентификаторов между модами
        collision_pair_counter = 0
        pair_to_group_id = {}

        for (rtype, inst), sources in instance_to_source.items():
            unique_sources = []
            seen_source_keys = set()
            for src in sources:
                src_k = (src['rel_path'], src.get('submod_name') or '')
                if src_k not in seen_source_keys:
                    seen_source_keys.add(src_k)
                    unique_sources.append(src)

            if len(unique_sources) > 1:
                # Группируем уникальные источники по идентичности мода (подмода или отдельного файла)
                # Если все источники являются копиями одного и того же мода (дубликатами),
                # то это не коллизия идентификаторов разных модов, а полный дубликат мода.
                rep_sources = []
                seen_idents = set()
                for s in unique_sources:
                    ident = _norm_sub_name(s.get('submod_name')) if s.get('submod_name') else _norm_sub_name(os.path.basename(s.get('rel_path', '')))
                    if ident not in seen_idents:
                        seen_idents.add(ident)
                        rep_sources.append(s)

                if len(rep_sources) <= 1:
                    continue

                hex_inst = f"0x{inst:016X}"
                if rtype == enums.T_CASP:
                    res_name = 'CAS Part'
                elif rtype in (enums.T_OBJD, enums.T_COBJ):
                    res_name = 'Object (OBJD)'
                elif rtype == T_TUNING:
                    res_name = 'Tuning XML'
                else:
                    res_name = 'Resource'

                for s_idx, src_a in enumerate(rep_sources):
                    src_b = rep_sources[0 if s_idx != 0 else 1]
                    k_a = (src_a['rel_path'], src_a.get('submod_name') or '')
                    k_b = (src_b['rel_path'], src_b.get('submod_name') or '')
                    pair_key = tuple(sorted([k_a, k_b]))
                    if pair_key not in pair_to_group_id:
                        collision_pair_counter += 1
                        pair_to_group_id[pair_key] = f"dup_collision_{collision_pair_counter}"
                    grp_id = pair_to_group_id[pair_key]

                    partner_sub = src_b.get('submod_name')
                    partner_pack = src_b['file_name']
                    partner_file = src_b['rel_path']

                    if src_b.get('is_merged') and partner_sub:
                        partner_display = f"{partner_sub} (в {partner_pack})"
                        partner_details_target = f"{partner_sub} (в {partner_file})"
                    else:
                        partner_display = partner_sub or partner_pack
                        partner_details_target = partner_file

                    _add_issue({
                        'type': 'duplicate',
                        'is_collision': True,
                        'severity': 'warning',
                        'file_path': src_a['rel_path'],
                        'file_name': src_a['file_name'],
                        'file_size': src_a['file_size'],
                        'file_size_formatted': src_a['file_size_formatted'],
                        'mtime': src_a['mtime'],
                        'mtime_formatted': src_a['mtime_formatted'],
                        'is_merged': src_a['is_merged'],
                        'submod_name': src_a.get('submod_name'),
                        'merge_parent_path': src_a['rel_path'] if src_a['is_merged'] else None,
                        'title': f'Конфликт {res_name} ID с «{partner_display}»',
                        'details': f'Одинаковый {res_name} ID [{hex_inst}] найден также в моде: {partner_details_target}. Моды перезаписывают друг друга в игре.',
                        'resource_type': res_name,
                        'item_name': f'{res_name} {hex_inst}',
                        'cas_part_name': src_a.get('part_name') or f'{res_name} {hex_inst}',
                        'instance_hex': hex_inst,
                        'missing_key': hex_inst,
                        'dup_group_id': grp_id,
                        'dup_target_file': partner_file,
                        'dup_target_name': partner_display,
                        'dup_target_is_merged': bool(src_b['is_merged']),
                        'dup_target_submod': partner_sub,
                        'can_delete_file': not src_a['is_merged'],
                        'can_disable_file': not src_a['is_merged'],
                        'can_delete_submod': bool(src_a['is_merged'] and src_a.get('submod_name')),
                    })

        # =====================================================================
        # ФАЗА 5: Проверка отсутствующих мешей (GEOM) и текстур (Diffuse)
        # =====================================================================
        with STATE.lock:
            STATE.current_stage = 'checking_meshes_and_textures'

        # Подготовка быстрого набора внешних ресурсов из всех загруженных индексов игры и внешних модов
        external_geoms: Set[int] = set()
        external_textures: Set[int] = set()
        for idx in gameindex.indexes():
            if idx and idx.table is not None and len(idx.table) > 0:
                try:
                    g_mask = (idx.table['type'] == enums.T_GEOM) | (idx.table['type'] == enums.T_MODL) | (idx.table['type'] == enums.T_MLOD)
                    external_geoms.update(idx.table[g_mask]['instance'].tolist())
                    t_mask = np.isin(idx.table['type'], enums.TEXTURE_TYPES)
                    external_textures.update(idx.table[t_mask]['instance'].tolist())
                except Exception:
                    pass

        # Глобальный кэш валидных и отсутствующих ресурсов (мемоизация ускоряет проверку в 50-100 раз)
        known_valid_geoms: Set[int] = set(all_mod_geoms | external_geoms)
        known_missing_geoms: Set[int] = set()
        known_valid_textures: Set[int] = set(all_mod_textures | external_textures)
        known_missing_textures: Set[int] = set()

        total_pkgs = len(package_entries)
        for p_idx, p_item in enumerate(package_entries):
            if STATE._cancel_requested:
                break

            with STATE.lock:
                STATE.percent = 70.0 + (p_idx + 1) / max(total_pkgs, 1) * 30.0
                STATE.current_file = p_item['rel_path']

            rp = p_item['rel_path']
            p_data = parsed_results_map.get(rp)
            if not p_data or p_data.get('is_corrupt') or p_data.get('is_non_ts4'):
                continue

            casps = p_data.get('casps', [])
            if not casps:
                continue

            is_merged = p_data.get('is_merged', False)
            sub_packages = p_data.get('submods', [])
            pkg_res_set = {tuple(r) for r in p_data.get('resources', [])}
            pkg_mesh_instances = {r[1] for r in p_data.get('resources', []) if r[0] == enums.T_GEOM or r[0] in (enums.T_MODL, enums.T_MLOD)}
            pkg_tex_instances = {r[1] for r in p_data.get('resources', []) if r[0] in enums.TEXTURE_TYPES}

            # Также учитываем ключи подмодов этого Merge-пака
            for sub in sub_packages:
                for k in sub.get('keys', []):
                    if k[0] == enums.T_GEOM or k[0] in (enums.T_MODL, enums.T_MLOD):
                        pkg_mesh_instances.add(k[2])
                    elif k[0] in enums.TEXTURE_TYPES:
                        pkg_tex_instances.add(k[2])

            # O(1) обратный индекс ключей подмодов вместо O(N*M) вложенных циклов и миллионов временных множеств
            casp_key_to_submod: Dict[Tuple[int, int, int], str] = {}
            if is_merged and sub_packages:
                for sub in sub_packages:
                    s_name = sub.get('name')
                    for k in sub.get('keys', []):
                        casp_key_to_submod[tuple(k)] = s_name

            sub_casp_counts: Dict[Optional[str], int] = {}
            for c_info in casps:
                c_key = tuple(c_info['key']) if c_info.get('key') else None
                s_name = casp_key_to_submod.get(c_key) if (is_merged and c_key) else None
                c_info['_submod_name'] = s_name
                sub_casp_counts[s_name] = sub_casp_counts.get(s_name, 0) + 1

            for c_info in casps:
                submod_name = c_info.get('_submod_name')
                total_for_this = sub_casp_counts.get(submod_name) or len(casps)
                item_display_name = c_info.get('name') or f"CASP_0x{c_info['instance']:016X}"

                # 1. Проверка мешей (GEOM LODs)
                b_type = c_info.get('body_type', 0)
                has_missing_mesh = False
                missing_mesh_key_str = None
                missing_mesh_inst_hex = None

                if b_type not in TEXTURE_OVERLAY_BODY_TYPES:
                    lods = c_info.get('lods', [])
                    # Проверяем, объявлена ли 3D-геометрия на базовом уровне (LOD 0).
                    # В The Sims 4 уровень LOD 0 является фундаментальным для любого 3D-предмета.
                    # Если у предмета нет LOD 0 или у LOD 0 список геометрий пуст,
                    # предмет является 2D-наложением / текстурой на теле сима (перчатки-сетка,
                    # леггинсы, нательные топы под одежду, чулки и т.д.), а ключи в LOD 1-3 —
                    # лишь остаточные артефакты шаблона клонирования в Sims 4 Studio.
                    lod0_geoms = [
                        gk for lod_info in lods
                        if (lod_info.get('lod') == 0 or lod_info.get('level') == 0)
                        for gk in lod_info.get('geom_keys', [])
                    ]
                    if not lod0_geoms:
                        # Текстурный оверлей на тело или аксессуар без собственного 3D-меша
                        pass
                    else:
                        all_referenced_geoms = []
                        has_any_valid_mesh = False

                        for lod_info in lods:
                            for gk in lod_info.get('geom_keys', []):
                                m_type, m_group, m_inst = gk[0], gk[1], gk[2]
                                all_referenced_geoms.append(gk)
                                
                                # 1. Уже проверен и подтвержден как валидный меш?
                                if m_inst in known_valid_geoms:
                                    has_any_valid_mesh = True
                                    break
                                # 2. Уже проверен и подтвержден как отсутствующий?
                                if m_inst in known_missing_geoms:
                                    continue
                                # 3. Локально в пакете или других подмодах этого merge-пака?
                                if m_inst in pkg_mesh_instances or (m_type, m_inst) in pkg_res_set:
                                    known_valid_geoms.add(m_inst)
                                    has_any_valid_mesh = True
                                    break
                                # 4. В оригинальной игре или gameindex (по instance или полному ключу)?
                                if gameindex.has_instance(m_inst, (enums.T_GEOM, enums.T_MODL, enums.T_MLOD)) or \
                                   gameindex.has_key(ResourceKey(m_type, m_group, m_inst)) or \
                                   gameindex.has_key(ResourceKey(m_type, 0, m_inst)) or \
                                   gameindex.has_key(ResourceKey(enums.T_GEOM, m_group, m_inst)) or \
                                   gameindex.has_key(ResourceKey(enums.T_GEOM, 0, m_inst)):
                                    known_valid_geoms.add(m_inst)
                                    has_any_valid_mesh = True
                                    break

                                # Меш не найден в этой точке
                                known_missing_geoms.add(m_inst)

                            if has_any_valid_mesh:
                                break

                        # Если рабочий меш подтвержден, добавляем основу имени в mesh_items_by_stem
                        if has_any_valid_mesh:
                            item_ident = submod_name if (is_merged and submod_name) else p_item['name']
                            v_stem = normalize_mod_stem(item_ident)
                            if v_stem and len(v_stem) >= 3:
                                mesh_items_by_stem.setdefault(v_stem, []).append({
                                    'file_path': rp,
                                    'file_name': p_item['name'],
                                    'is_merged': is_merged,
                                    'submod_name': submod_name,
                                })

                        # Если прямой GEOM не найден, проверяем связь с парным меш-модом
                        # (связи Hair/Hat, Mesh/Recolor, Swatches, Accessory и т.д. в Mods и Merge-паках)
                        if all_referenced_geoms and not has_any_valid_mesh:
                            item_ident = submod_name if (is_merged and submod_name) else p_item['name']
                            cur_stem = normalize_mod_stem(item_ident)
                            has_companion_mesh = False

                            if cur_stem and cur_stem in mesh_items_by_stem:
                                for partner in mesh_items_by_stem[cur_stem]:
                                    is_self = (partner['file_path'] == rp and partner.get('submod_name') == submod_name)
                                    if not is_self:
                                        has_companion_mesh = True
                                        break

                            if not has_companion_mesh and c_info.get('name'):
                                casp_stem = normalize_mod_stem(c_info['name'])
                                if casp_stem and casp_stem in mesh_items_by_stem:
                                    for partner in mesh_items_by_stem[casp_stem]:
                                        is_self = (partner['file_path'] == rp and partner.get('submod_name') == submod_name)
                                        if not is_self:
                                            has_companion_mesh = True
                                            break

                            # Мод считается «Без мешей» ТОЛЬКО если у CAS-части есть заявленные 3D-меши на LOD 0,
                            # но ни одного рабочего меша ни в одном LOD не найдено ни в текущем файле,
                            # ни в других модах или Merge-паках папки Mods, ни в ресурсах базовой игры / DLC,
                            # в папке Mods отсутствует парный базовый меш-мод,
                            # и предмет не является 2D наложением / оверлеем текстуры на тело (перчатки, носки, колготки, ногти, сетка).
                            if not has_companion_mesh:
                                has_diff = bool(c_info.get('diff_key') or c_info.get('emission_key'))
                                combined_ident = f"{submod_name or ''} {p_item['name']} {item_display_name}"
                                is_body_overlay = has_diff and (
                                    b_type in BODY_TEXTURE_OVERLAY_TYPES or
                                    OVERLAY_KEYWORDS_RE.search(combined_ident)
                                )
                                if not is_body_overlay:
                                    has_missing_mesh = True
                                    sample_gk = all_referenced_geoms[0]
                                    missing_mesh_key_str = f"0x{sample_gk[0]:08X}:0x{sample_gk[1]:08X}:0x{sample_gk[2]:016X}"
                                    missing_mesh_inst_hex = f"0x{sample_gk[2]:016X}"

                if has_missing_mesh and missing_mesh_key_str:
                    _add_issue({
                        'type': 'missing_mesh',
                        'severity': 'error',
                        'file_path': rp,
                        'file_name': p_item['name'],
                        'file_size': p_item['size'],
                        'file_size_formatted': p_item['size_formatted'],
                        'mtime': p_item['mtime'],
                        'mtime_formatted': p_item['mtime_formatted'],
                        'is_merged': is_merged,
                        'submod_name': submod_name,
                        'merge_parent_path': rp if is_merged else None,
                        'title': 'Отсутствует базовый меш',
                        'details': f'Элемент "{item_display_name}" ссылается на меш {missing_mesh_key_str}, которого нет ни в пакете, ни в других модах или merge-паках, ни в файлах игры. Мод не будет отображаться.',
                        'resource_type': 'Mesh (GEOM)',
                        'instance_hex': missing_mesh_inst_hex,
                        'missing_key': missing_mesh_key_str,
                        'cas_part_name': item_display_name,
                        'can_delete_file': not is_merged,
                        'can_disable_file': not is_merged,
                        'can_delete_submod': is_merged,
                    })

                # 2. Проверка Diffuse текстуры (с исключением для светящихся модов с EmissionMap)
                em_key = tuple(c_info['emission_key']) if c_info.get('emission_key') else None
                has_valid_emission = False
                if em_key:
                    e_type, e_group, e_inst = em_key[0], em_key[1], em_key[2]
                    if e_inst in known_valid_textures or e_inst in pkg_tex_instances or (e_type, e_inst) in pkg_res_set:
                        has_valid_emission = True
                    elif gameindex.has_instance(e_inst, enums.TEXTURE_TYPES) or \
                         gameindex.has_key(ResourceKey(e_type, e_group, e_inst)) or \
                         gameindex.has_key(ResourceKey(e_type, 0, e_inst)):
                        known_valid_textures.add(e_inst)
                        has_valid_emission = True

                diff_key = tuple(c_info['diff_key']) if c_info.get('diff_key') else None
                if diff_key:
                    d_type, d_group, d_inst = diff_key[0], diff_key[1], diff_key[2]
                    is_valid_tex = False
                    
                    if d_inst in known_valid_textures or d_inst in pkg_tex_instances or (d_type, d_inst) in pkg_res_set:
                        is_valid_tex = True
                    elif d_inst in known_missing_textures:
                        is_valid_tex = False
                    elif gameindex.has_instance(d_inst, enums.TEXTURE_TYPES) or \
                         gameindex.has_key(ResourceKey(d_type, d_group, d_inst)) or \
                         gameindex.has_key(ResourceKey(d_type, 0, d_inst)):
                        known_valid_textures.add(d_inst)
                        is_valid_tex = True
                    else:
                        known_missing_textures.add(d_inst)
                        is_valid_tex = False

                    if not is_valid_tex and not has_valid_emission:
                        diff_key_str = f"0x{d_type:08X}:0x{d_group:08X}:0x{d_inst:016X}"
                        _add_issue({
                            'type': 'missing_texture',
                            'severity': 'error',
                            'file_path': rp,
                            'file_name': p_item['name'],
                            'file_size': p_item['size'],
                            'file_size_formatted': p_item['size_formatted'],
                            'mtime': p_item['mtime'],
                            'mtime_formatted': p_item['mtime_formatted'],
                            'is_merged': is_merged,
                            'submod_name': submod_name,
                            'merge_parent_path': rp if is_merged else None,
                            'title': 'Отсутствует основная текстура (Diffuse)',
                            'details': f'Элемент "{item_display_name}" ссылается на текстуру Diffuse {diff_key_str}, которая не найдена ни в паке, ни в других модах/merge-паках, ни в игре. Предмет будет отображаться с белой текстурой или знаками вопроса.',
                            'resource_type': 'Texture (Diffuse)',
                            'missing_key': diff_key_str,
                            'cas_part_name': item_display_name,
                            'total_textures': total_for_this,
                            'can_delete_file': not is_merged,
                            'can_disable_file': not is_merged,
                            'can_delete_submod': is_merged,
                        })
                elif not has_valid_emission and c_info.get('lods') and any(l.get('geom_keys') for l in c_info.get('lods', [])):
                    # У элемента есть 3D-меш, но вообще не задана текстура Diffuse
                    _add_issue({
                        'type': 'missing_texture',
                        'severity': 'error',
                        'file_path': rp,
                        'file_name': p_item['name'],
                        'file_size': p_item['size'],
                        'file_size_formatted': p_item['size_formatted'],
                        'mtime': p_item['mtime'],
                        'mtime_formatted': p_item['mtime_formatted'],
                        'is_merged': is_merged,
                        'submod_name': submod_name,
                        'merge_parent_path': rp if is_merged else None,
                        'title': 'Отсутствует основная текстура (Diffuse)',
                        'details': f'Элемент "{item_display_name}" содержит 3D-меш, но в нем отсутствует привязка к текстуре Diffuse. Предмет будет отображаться в игре белым.',
                        'resource_type': 'Texture (Diffuse)',
                        'missing_key': 'None',
                        'cas_part_name': item_display_name,
                        'total_textures': total_for_this,
                        'can_delete_file': not is_merged,
                        'can_disable_file': not is_merged,
                        'can_delete_submod': is_merged,
                    })

        now_ts = time.time()
        elapsed_sec = round(now_ts - STATE.start_time, 1)
        with STATE.lock:
            STATE.merged_packages_count = merged_pkgs_count
            STATE.merged_submods_count = merged_submods_count
            STATE.stats['merged_packages_count'] = merged_pkgs_count
            STATE.stats['merged_submods_checked'] = merged_submods_count
            STATE.stats['total_scanned'] = STATE.total_files
            STATE.stats['elapsed_time'] = elapsed_sec
            STATE.elapsed_time = elapsed_sec
            STATE._enrich_cached_dup_types()
            _recompute_stats_locked()
            issues_to_save = list(STATE.issues)
            stats_to_save = dict(STATE.stats)
            tot_files_to_save = STATE.total_files

        # Сохранение результатов в постоянную SQLite БД ДО того, как running=False
        try:
            cache_db.save_modcheck_last_scan(
                now_ts,
                tot_files_to_save,
                merged_pkgs_count,
                merged_submods_count,
                stats_to_save,
                issues_to_save
            )
        except Exception as se:
            print(f"[ModCheck] Error persisting scan to db: {se}")

        with STATE.lock:
            was_rescan = bool(STATE.has_past_scan)
            STATE.status = 'finished'
            STATE.running = False
            STATE.percent = 100.0
            STATE.elapsed_time = elapsed_sec
            STATE.has_past_scan = True
            STATE.last_scanned = now_ts
            STATE.last_scanned_formatted = time.strftime('%d.%m.%Y %H:%M', time.localtime(now_ts))
            STATE._post_load_enriched_ts = 0.0

        try:
            from ts4 import history
            history.log_action(
                action_type='modcheck_rescan' if was_rescan else 'modcheck_scan',
                category='tags',
                title='Пересканирование модов (Диагностика)' if was_rescan else 'Сканирование модов (Диагностика)',
                target_path=mods_dir,
                target_full_path=mods_dir,
                target_name=os.path.basename(mods_dir) or 'Mods',
                details={
                    'total_scanned': tot_files_to_save,
                    'total_issues': stats_to_save.get('total_issues', 0),
                    'duplicates': stats_to_save.get('duplicates', 0),
                    'elapsed_sec': round(elapsed_sec, 1),
                    'is_rescan': was_rescan,
                },
                status='success'
            )
        except Exception as he:
            print(f"[ModCheck] Warning: Failed to log scan history: {he}")

    except Exception as e:
        import traceback
        traceback.print_exc()
        with STATE.lock:
            STATE.status = 'error'
            STATE.running = False
            STATE.error_message = str(e)
            if STATE.issues or STATE.last_scanned > 0:
                STATE.has_past_scan = True
            STATE.elapsed_time = time.time() - STATE.start_time


def _recompute_stats_locked():
    STATE.recompute_stats()


def _add_issue(issue: Dict[str, Any]):
    issue['id'] = str(uuid.uuid4())
    if issue.get('is_merged') and issue.get('submod_name'):
        if not issue.get('submod_size') and hasattr(STATE, '_submod_sizes_cache'):
            sz_tuple = STATE._submod_sizes_cache.get((issue.get('file_path'), issue.get('submod_name')))
            if sz_tuple:
                issue['submod_size'] = sz_tuple[0]
                issue['submod_size_formatted'] = sz_tuple[1]
    mod_id = f"{issue.get('file_path')}:::{issue.get('submod_name')}" if (issue.get('is_merged') and issue.get('submod_name')) else issue.get('file_path')
    with STATE.lock:
        STATE.issues.append(issue)
        if mod_id:
            STATE._problem_mods.add(mod_id)
            t = issue.get('type')
            is_collision = issue.get('is_collision')
            if is_collision:
                STATE._conflict_mods.add(mod_id)
                STATE.stats['conflicts_count'] = len(STATE._conflict_mods)
            elif t == 'duplicate':
                grp = issue.get('dup_group_id') or mod_id
                STATE._dup_groups.add(grp)
                STATE._dup_mods.add(mod_id)
                STATE.stats['duplicates_count'] = len(STATE._dup_groups)
            elif t == 'missing_mesh':
                STATE._mesh_mods.add(mod_id)
                STATE.stats['missing_mesh_count'] = len(STATE._mesh_mods)
            elif t == 'missing_texture':
                STATE._tex_mods.add(mod_id)
                STATE.stats['missing_tex_count'] = len(STATE._tex_mods)
            elif t == 'corrupt':
                STATE._corrupt_mods.add(mod_id)
                STATE.stats['corrupt_count'] = len(STATE._corrupt_mods)
            elif t == 'non_ts4':
                STATE._non_ts4_mods.add(mod_id)
                STATE.stats['non_ts4_count'] = len(STATE._non_ts4_mods)
            elif t == 'script_issue':
                STATE._script_mods.add(mod_id)
                STATE.stats['script_issue_count'] = len(STATE._script_mods)
            elif t == 'garbage':
                STATE._garbage_mods.add(mod_id)
                STATE.stats['garbage_count'] = len(STATE._garbage_mods)

            non_dup_mods = (
                STATE._conflict_mods | STATE._mesh_mods | STATE._tex_mods |
                STATE._corrupt_mods | STATE._non_ts4_mods | STATE._script_mods |
                STATE._garbage_mods
            )
            STATE.stats['total_issues'] = len(non_dup_mods) + len(STATE._dup_groups)


def start_diagnostics_async(mods_dir: str, game_dir: Optional[str] = None) -> bool:
    global _check_thread
    with STATE.lock:
        if STATE.running:
            return False
        STATE.running = True
        STATE.status = 'scanning'
        STATE.percent = 0.0
        STATE.start_time = time.time()
        STATE.current_stage = 'collecting_files'
        STATE.current_file = ''
        STATE._cancel_requested = False
    _check_thread = threading.Thread(target=_run_diagnostics, args=(mods_dir, game_dir), daemon=True)
    _check_thread.start()
    return True


# =============================================================================
# Действия над модами (Удаление, Отключение, Удаление из Merge пака)
# =============================================================================

def _norm_rel_path(mods_dir: str, p: Optional[str]) -> str:
    if not p:
        return ''
    p_clean = p.replace('\\', '/')
    if (
        not p_clean.startswith('/')
        and (len(p_clean) < 2 or p_clean[1] != ':')
        and '..' not in p_clean
        and '/./' not in p_clean
        and not p_clean.startswith('./')
        and '//' not in p_clean
    ):
        return p_clean.strip('/')
    norm_mods = os.path.abspath(mods_dir)
    if os.path.isabs(p):
        full = os.path.abspath(p)
    else:
        full = os.path.abspath(os.path.join(norm_mods, p_clean))
    try:
        rel = os.path.relpath(full, norm_mods).replace('\\', '/')
        if rel.startswith('..'):
            return p_clean.strip('/')
        return rel
    except Exception:
        return p_clean.strip('/')


def _save_scan_snapshot_locked():
    issues_to_save = list(STATE.issues)
    stats_to_save = dict(STATE.stats)
    last_ts = STATE.last_scanned
    tot = STATE.total_files
    mpk = STATE.merged_packages_count
    msm = STATE.merged_submods_count
    try:
        cache_db.save_modcheck_last_scan(last_ts, tot, mpk, msm, stats_to_save, issues_to_save)
    except Exception as e:
        print(f"[ModCheck] Error saving scan snapshot: {e}")


def save_scan_snapshot():
    with STATE.lock:
        _recompute_stats_locked()
        _save_scan_snapshot_locked()


def _prune_issues_for_file_locked(mods_dir: str, norm_rel: str):
    _prune_deleted_items_locked(mods_dir, [{'file_path': norm_rel, 'is_merged': False}])


def _prune_issues_for_submod_locked(mods_dir: str, norm_rel: str, submod_name: str, submod_index: Optional[int] = None):
    _prune_deleted_items_locked(mods_dir, [{
        'file_path': norm_rel,
        'is_merged': True,
        'submod_name': submod_name,
        'submod_index': submod_index,
    }])


def _prune_deleted_items_locked(mods_dir: str, deleted_items: List[Dict[str, Any]]) -> None:
    """Single-pass batch pruning of STATE.issues (caller holds STATE.lock)."""
    if not deleted_items:
        return

    norm_cache: Dict[str, str] = {}

    def _fast_norm_lower(raw_path: Optional[str]) -> str:
        if not raw_path:
            return ''
        cached = norm_cache.get(raw_path)
        if cached is None:
            cached = _norm_rel_path(mods_dir, raw_path).lower()
            norm_cache[raw_path] = cached
        return cached

    del_standalone: Set[str] = set()
    del_sub_by_file: Dict[str, List[Tuple[str, Optional[int]]]] = {}

    for it in deleted_items:
        fp = it.get('file_path')
        if not fp:
            continue
        fp_low = _fast_norm_lower(fp)
        is_sub = bool(it.get('is_merged') and it.get('submod_name'))
        if is_sub:
            sub_low = (it.get('submod_name') or '').lower().strip()
            s_idx_raw = it.get('submod_index')
            s_idx = None
            if s_idx_raw is not None:
                try:
                    s_idx = int(s_idx_raw)
                except (ValueError, TypeError):
                    s_idx = None
            del_sub_by_file.setdefault(fp_low, []).append((sub_low, s_idx))
        else:
            del_standalone.add(fp_low)

    if not del_standalone and not del_sub_by_file:
        return

    def _matches_deleted(path_raw: Optional[str], sub_raw: Optional[str], idx_raw: Any) -> bool:
        np = _fast_norm_lower(path_raw)
        if not np:
            return False
        if np in del_standalone:
            return True
        sub_list = del_sub_by_file.get(np)
        if not sub_list:
            return False
        sub_low = (sub_raw or '').lower().strip()
        idx_val = None
        if idx_raw is not None:
            try:
                idx_val = int(idx_raw)
            except (ValueError, TypeError):
                idx_val = None
        for target_sub, target_idx in sub_list:
            if not target_sub or sub_low == target_sub:
                if target_idx is None or idx_val is None or idx_val == target_idx:
                    return True
        return False

    def _item_key(item: dict) -> str:
        fn = _fast_norm_lower(item.get('file_path'))
        if item.get('is_merged') and item.get('submod_name'):
            idx = item.get('submod_index')
            if idx is not None:
                return f"{fn}:::{item.get('submod_name', '').lower()}:::sub_{idx}"
            return f"{fn}:::{item.get('submod_name', '').lower()}:::iss_{item.get('id')}"
        return fn

    surviving: List[dict] = []
    affected_dup_groups: Set[str] = set()

    for iss in STATE.issues:
        is_direct = _matches_deleted(iss.get('file_path'), iss.get('submod_name'), iss.get('submod_index'))
        if is_direct:
            gid = iss.get('dup_group_id')
            if gid:
                affected_dup_groups.add(gid)
        else:
            surviving.append(iss)
            gid = iss.get('dup_group_id')
            if gid and iss.get('dup_target_file'):
                tgt_sub = iss.get('dup_target_submod') or iss.get('dup_target_name')
                if _matches_deleted(iss.get('dup_target_file'), tgt_sub, iss.get('dup_target_submod_index')):
                    affected_dup_groups.add(gid)

    solo_group_ids: Set[str] = set()
    if affected_dup_groups:
        grp_map: Dict[str, List[dict]] = {}
        for iss in surviving:
            gid = iss.get('dup_group_id')
            if gid in affected_dup_groups:
                grp_map.setdefault(gid, []).append(iss)

        for grp_id, grp_issues in grp_map.items():
            distinct_mods = {_item_key(i) for i in grp_issues}
            if len(distinct_mods) <= 1:
                solo_group_ids.add(grp_id)
            else:
                for iss in grp_issues:
                    tgt_sub = iss.get('dup_target_submod') or iss.get('dup_target_name')
                    if iss.get('dup_target_file') and _matches_deleted(iss.get('dup_target_file'), tgt_sub, iss.get('dup_target_submod_index')):
                        my_k = _item_key(iss)
                        partner = next((p for p in grp_issues if _item_key(p) != my_k), None)
                        if partner:
                            iss['dup_target_file'] = partner.get('file_path')
                            iss['dup_target_name'] = partner.get('submod_name') or partner.get('file_name')
                            iss['dup_target_is_merged'] = bool(partner.get('is_merged'))
                            iss['dup_target_submod'] = partner.get('submod_name')
                            iss['dup_target_submod_index'] = partner.get('submod_index')

    if solo_group_ids:
        STATE.issues = [i for i in surviving if i.get('dup_group_id') not in solo_group_ids]
    else:
        STATE.issues = surviving


def prune_deleted_items(mods_dir: str, deleted_items: List[Dict[str, Any]]) -> None:
    """Thread-safe single-pass batch pruning of STATE.issues after deleting multiple files or merge submods."""
    if not deleted_items:
        return
    with STATE.lock:
        _prune_deleted_items_locked(mods_dir, deleted_items)


def delete_mod_file(mods_dir: str, rel_path: str, backup_dir: Optional[str] = None, save_snapshot: bool = True, recompute_stats: bool = True, prune_state: bool = True) -> Dict[str, Any]:
    norm_rel = _norm_rel_path(mods_dir, rel_path)
    full_path = os.path.normpath(os.path.join(mods_dir, rel_path))
    if not os.path.isfile(full_path):
        full_path_alt = os.path.normpath(os.path.join(mods_dir, norm_rel))
        if os.path.isfile(full_path_alt):
            full_path = full_path_alt
        else:
            with STATE.lock:
                if prune_state:
                    _prune_issues_for_file_locked(mods_dir, norm_rel)
                if recompute_stats:
                    _recompute_stats_locked()
                if save_snapshot:
                    _save_scan_snapshot_locked()
            return {'success': True, 'backed_up': False, 'already_missing': True}

    try:
        import stat
        backed_up = False
        if backup_dir and os.path.isdir(backup_dir):
            try:
                dest_path = os.path.normpath(os.path.join(backup_dir, norm_rel))
                os.makedirs(os.path.dirname(dest_path), exist_ok=True)
                if os.path.exists(dest_path):
                    try:
                        os.chmod(dest_path, stat.S_IWRITE)
                    except Exception:
                        pass
                shutil.copy2(full_path, dest_path)
                backed_up = True
            except Exception as bke:
                print(f"[ModCheck] Backup error for {rel_path}: {bke}")
                return {'success': False, 'error': f'Ошибка создания резервной копии: {bke}'}

        from ts4.recycle import move_to_recycle_bin
        move_to_recycle_bin(full_path)
        with STATE.lock:
            if prune_state:
                _prune_issues_for_file_locked(mods_dir, norm_rel)
            if STATE.total_files > 0:
                STATE.total_files -= 1
            if recompute_stats:
                _recompute_stats_locked()
            if save_snapshot:
                _save_scan_snapshot_locked()
        return {'success': True, 'backed_up': backed_up, 'recycled': True}
    except Exception as e:
        return {'success': False, 'error': str(e)}


def toggle_disable_mod(mods_dir: str, rel_path: str) -> Dict[str, Any]:
    norm_rel = _norm_rel_path(mods_dir, rel_path)
    full_path = os.path.normpath(os.path.join(mods_dir, rel_path))
    if not os.path.isfile(full_path):
        full_path_alt = os.path.normpath(os.path.join(mods_dir, norm_rel))
        if os.path.isfile(full_path_alt):
            full_path = full_path_alt
        else:
            return {'success': False, 'error': 'Файл не найден'}

    try:
        base, ext = os.path.splitext(full_path)
        ext_lower = ext.lower()
        if ext_lower == '.package':
            new_path = base + '.packageoff'
        elif ext_lower == '.packageoff':
            new_path = base + '.package'
        elif ext_lower == '.ts4script':
            new_path = base + '.ts4scriptoff'
        elif ext_lower == '.ts4scriptoff':
            new_path = base + '.ts4script'
        else:
            return {'success': False, 'error': 'Неподдерживаемое расширение'}

        os.rename(full_path, new_path)
        new_rel = os.path.relpath(new_path, mods_dir).replace('\\', '/')
        norm_target_lower = new_rel.lower()

        with STATE.lock:
            for iss in STATE.issues:
                if _norm_rel_path(mods_dir, iss.get('file_path')).lower() == norm_target_lower:
                    iss['file_path'] = new_rel
                    iss['file_name'] = os.path.basename(new_path)
                elif iss.get('dup_target_file') and _norm_rel_path(mods_dir, iss.get('dup_target_file')).lower() == norm_target_lower:
                    iss['dup_target_file'] = new_rel
                    iss['dup_target_name'] = os.path.basename(new_path)
            _recompute_stats_locked()
            _save_scan_snapshot_locked()

        return {'success': True, 'new_rel_path': new_rel, 'is_disabled': new_path.endswith(('off', 'OFF'))}
    except Exception as e:
        return {'success': False, 'error': str(e)}


def delete_submod_from_merge(mods_dir: str, rel_path: str, submod_name: str, backup_dir: Optional[str] = None, submod_index: Optional[int] = None, save_snapshot: bool = True, recompute_stats: bool = True, prune_state: bool = True) -> Dict[str, Any]:
    norm_rel = _norm_rel_path(mods_dir, rel_path)
    full_path = os.path.normpath(os.path.join(mods_dir, rel_path))
    if not os.path.isfile(full_path):
        full_path_alt = os.path.normpath(os.path.join(mods_dir, norm_rel))
        if os.path.isfile(full_path_alt):
            full_path = full_path_alt
        else:
            with STATE.lock:
                if prune_state:
                    _prune_issues_for_submod_locked(mods_dir, norm_rel, submod_name, submod_index=submod_index)
                if recompute_stats:
                    _recompute_stats_locked()
                if save_snapshot:
                    _save_scan_snapshot_locked()
            return {'success': True, 'already_missing': True}

    try:
        import stat
        backed_up = False
        if backup_dir and os.path.isdir(backup_dir):
            try:
                dest_path = os.path.normpath(os.path.join(backup_dir, norm_rel))
                if not os.path.exists(dest_path):
                    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
                    shutil.copy2(full_path, dest_path)
                    backed_up = True
            except Exception as bke:
                print(f"[ModCheck] Backup error for merge pack {rel_path}: {bke}")
                return {'success': False, 'error': f'Ошибка создания резервной копии: {bke}'}

        try:
            os.chmod(full_path, stat.S_IWRITE)
        except Exception:
            pass

        sub_indices = [int(submod_index)] if (submod_index is not None and str(submod_index).isdigit()) else None
        res_del = delete_mods_from_package(full_path, [submod_name], norm_rel, submod_indices_to_delete=sub_indices)
        if res_del is False:
            with STATE.lock:
                if prune_state:
                    _prune_issues_for_submod_locked(mods_dir, norm_rel, submod_name, submod_index=submod_index)
                if recompute_stats:
                    _recompute_stats_locked()
                if save_snapshot:
                    _save_scan_snapshot_locked()
            return {'success': True, 'backed_up': False, 'already_missing': True}
        with STATE.lock:
            if prune_state:
                _prune_issues_for_submod_locked(mods_dir, norm_rel, submod_name, submod_index=submod_index)
            if STATE.merged_submods_count > 0:
                STATE.merged_submods_count -= 1
            if recompute_stats:
                _recompute_stats_locked()
            if save_snapshot:
                _save_scan_snapshot_locked()
        return {'success': True, 'backed_up': backed_up}
    except Exception as e:
        return {'success': False, 'error': str(e)}


def check_backup_disk_space(mods_dir: str, backup_dir: str, items: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Calculates unique backup size required on disk and checks free space in backup_dir."""
    clean_dir = (backup_dir or '').strip()
    if not clean_dir:
        return {
            'success': True,
            'has_dir': False,
            'exists': False,
            'enough': True,
            'required_bytes': 0,
            'total_source_bytes': 0,
            'free_bytes': 0,
            'total_bytes': 0,
            'drive': '',
            'same_drive': False,
            'files_count': 0,
            'has_merged_backup': False,
        }

    abs_backup = os.path.abspath(clean_dir)
    drive_raw = os.path.splitdrive(abs_backup)[0]
    drive_label = drive_raw or os.path.splitdrive(clean_dir)[0] or clean_dir

    if not os.path.isdir(abs_backup):
        return {
            'success': True,
            'has_dir': True,
            'exists': False,
            'enough': False,
            'required_bytes': 0,
            'total_source_bytes': 0,
            'free_bytes': 0,
            'total_bytes': 0,
            'drive': drive_label,
            'same_drive': False,
            'files_count': 0,
            'has_merged_backup': False,
        }

    try:
        usage = shutil.disk_usage(abs_backup)
        free_bytes = int(usage.free)
        total_bytes = int(usage.total)
    except Exception as exc:
        return {
            'success': False,
            'has_dir': True,
            'exists': False,
            'enough': False,
            'drive': drive_label,
            'error': str(exc),
        }

    same_drive = False
    if mods_dir and os.path.isdir(mods_dir):
        try:
            abs_mods = os.path.abspath(mods_dir)
            if os.name == 'nt':
                same_drive = os.path.splitdrive(abs_backup)[0].lower() == os.path.splitdrive(abs_mods)[0].lower()
            else:
                same_drive = os.stat(abs_backup).st_dev == os.stat(abs_mods).st_dev
        except Exception:
            same_drive = False

    seen_rel: Set[str] = set()
    required_bytes = 0
    total_source_bytes = 0
    files_count = 0
    has_merged_backup = False

    for item in (items or []):
        if not isinstance(item, dict):
            continue
        rel_path = (item.get('file_path') or '').strip()
        if not rel_path:
            continue
        is_sub = bool(item.get('is_merged') and item.get('submod_name'))
        if is_sub:
            has_merged_backup = True

        norm_rel = _norm_rel_path(mods_dir, rel_path) if mods_dir else rel_path.replace('\\', '/').lstrip('/')
        dedup_key = norm_rel.lower()
        if dedup_key in seen_rel:
            continue
        seen_rel.add(dedup_key)

        src_size = 0
        if mods_dir:
            full_path = os.path.normpath(os.path.join(mods_dir, rel_path))
            if not os.path.isfile(full_path):
                full_path_alt = os.path.normpath(os.path.join(mods_dir, norm_rel))
                if os.path.isfile(full_path_alt):
                    full_path = full_path_alt
            if os.path.isfile(full_path):
                try:
                    src_size = int(os.path.getsize(full_path))
                except OSError:
                    src_size = 0
        if src_size <= 0:
            try:
                src_size = max(0, int(item.get('file_size') or 0))
            except (ValueError, TypeError):
                src_size = 0

        if src_size <= 0:
            continue

        files_count += 1
        total_source_bytes += src_size

        dest_path = os.path.normpath(os.path.join(abs_backup, norm_rel))
        dest_size = 0
        if os.path.isfile(dest_path):
            try:
                dest_size = int(os.path.getsize(dest_path))
            except OSError:
                dest_size = 0

        if is_sub and os.path.exists(dest_path):
            extra_needed = 0
        elif dest_size > 0:
            extra_needed = max(0, src_size - dest_size)
        else:
            extra_needed = src_size

        required_bytes += extra_needed

    return {
        'success': True,
        'has_dir': True,
        'exists': True,
        'enough': free_bytes >= required_bytes,
        'required_bytes': required_bytes,
        'total_source_bytes': total_source_bytes,
        'free_bytes': free_bytes,
        'total_bytes': total_bytes,
        'shortfall_bytes': max(0, required_bytes - free_bytes),
        'drive': drive_label,
        'same_drive': same_drive,
        'files_count': files_count,
        'has_merged_backup': has_merged_backup,
    }


def get_missing_texture_sets() -> Tuple[Set[str], Set[str]]:
    """
    Возвращает (standalone_files_lower, submod_keys_lower) для модов,
    у которых Диагностика нашла отсутствующие Diffuse-текстуры.
    """
    if not STATE.has_past_scan and not STATE.running:
        STATE.load_cached_scan()
    files_lower: Set[str] = set()
    submods_lower: Set[str] = set()
    for mid in list(getattr(STATE, '_tex_mods', ()) or ()):
        if not mid:
            continue
        norm = str(mid).replace('\\', '/').strip().lower()
        if ':::' in norm:
            submods_lower.add(norm)
        else:
            files_lower.add(norm)
    return files_lower, submods_lower

# -*- coding: utf-8 -*-
"""
ts4.notes — Простое и надежное хранение текстовых заметок пользователя.
Хранит заметки в файле USER_DATA_DIR/notes.json с защитой от одновременной записи.
"""

import os
import json
import time
import uuid
import datetime
import threading
from typing import List, Dict, Any, Optional

from ts4.paths import USER_DATA_DIR

NOTES_FILE_PATH = os.path.join(USER_DATA_DIR, 'notes.json')
_notes_lock = threading.Lock()


def _load_notes_raw() -> List[Dict[str, Any]]:
    if not os.path.exists(NOTES_FILE_PATH):
        return []
    try:
        with open(NOTES_FILE_PATH, 'r', encoding='utf-8') as f:
            data = json.load(f)
            if isinstance(data, list):
                return data
            elif isinstance(data, dict) and 'notes' in data:
                return data['notes']
            return []
    except Exception as e:
        print(f"[Notes] Error reading {NOTES_FILE_PATH}: {e}")
        return []


def _save_notes_raw(notes: List[Dict[str, Any]]) -> bool:
    try:
        os.makedirs(os.path.dirname(NOTES_FILE_PATH), exist_ok=True)
        temp_path = NOTES_FILE_PATH + f".tmp.{os.getpid()}"
        with open(temp_path, 'w', encoding='utf-8') as f:
            json.dump(notes, f, ensure_ascii=False, indent=2)
        if os.path.exists(NOTES_FILE_PATH):
            os.replace(temp_path, NOTES_FILE_PATH)
        else:
            os.rename(temp_path, NOTES_FILE_PATH)
        return True
    except Exception as e:
        print(f"[Notes] Error writing {NOTES_FILE_PATH}: {e}")
        return False


def get_notes() -> List[Dict[str, Any]]:
    """Возвращает список всех заметок, отсортированных по дате обновления (новые сверху)."""
    with _notes_lock:
        notes = _load_notes_raw()
        # Сортировка: новые сверху
        notes.sort(key=lambda n: n.get('updated_at') or n.get('created_at') or '', reverse=True)
        return notes


def save_note(note_id: Optional[str], text: str) -> Optional[Dict[str, Any]]:
    """Создает новую или обновляет существующую заметку."""
    clean_text = (text or '').strip()
    if not clean_text:
        return None

    now_iso = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')

    with _notes_lock:
        notes = _load_notes_raw()
        target_note = None

        if note_id:
            for n in notes:
                if str(n.get('id')) == str(note_id):
                    target_note = n
                    break

        if target_note:
            target_note['text'] = clean_text
            target_note['updated_at'] = now_iso
            saved = target_note
        else:
            saved = {
                'id': f"note_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}",
                'text': clean_text,
                'created_at': now_iso,
                'updated_at': now_iso
            }
            notes.insert(0, saved)

        if _save_notes_raw(notes):
            return saved
        return None


def delete_note(note_id: str) -> bool:
    """Удаляет заметку по ID."""
    if not note_id:
        return False

    with _notes_lock:
        notes = _load_notes_raw()
        initial_len = len(notes)
        notes = [n for n in notes if str(n.get('id')) != str(note_id)]

        if len(notes) < initial_len:
            return _save_notes_raw(notes)
        return False


def get_note_by_id(note_id: str) -> Optional[Dict[str, Any]]:
    """Находит заметку по ID."""
    if not note_id:
        return None
    with _notes_lock:
        notes = _load_notes_raw()
        for n in notes:
            if str(n.get('id')) == str(note_id):
                return n
    return None


def export_note_to_file(note_id: str, file_path: str) -> bool:
    """Экспорт конкретной заметки в файл (.txt или .json)."""
    if not file_path:
        return False
    target = get_note_by_id(note_id)
    if not target:
        return False
    try:
        os.makedirs(os.path.dirname(os.path.abspath(file_path)), exist_ok=True)
        if file_path.lower().endswith('.json'):
            with open(file_path, 'w', encoding='utf-8') as f:
                json.dump(target, f, ensure_ascii=False, indent=2)
        else:
            with open(file_path, 'w', encoding='utf-8') as f:
                f.write(target.get('text', ''))
        return True
    except Exception as e:
        print(f"[Notes] Error exporting note to {file_path}: {e}")
        return False


def import_notes_from_text(content: str, is_json_hint: bool = False) -> List[Dict[str, Any]]:
    """Импортирует заметки из переданной текстовой строки (JSON или Plain Text)."""
    clean_text = (content or '').strip()
    if not clean_text:
        return []

    imported: List[Dict[str, Any]] = []
    # If it looks like JSON or hinted
    if is_json_hint or (clean_text.startswith('{') and clean_text.endswith('}')) or (clean_text.startswith('[') and clean_text.endswith(']')):
        try:
            parsed = json.loads(clean_text)
            if isinstance(parsed, dict):
                if 'notes' in parsed and isinstance(parsed['notes'], list):
                    for item in parsed['notes']:
                        if isinstance(item, dict) and item.get('text'):
                            res = save_note(None, item['text'])
                            if res:
                                imported.append(res)
                        elif isinstance(item, str) and item.strip():
                            res = save_note(None, item.strip())
                            if res:
                                imported.append(res)
                elif 'text' in parsed and isinstance(parsed['text'], str):
                    res = save_note(None, parsed['text'])
                    if res:
                        imported.append(res)
            elif isinstance(parsed, list):
                for item in parsed:
                    if isinstance(item, dict) and item.get('text'):
                        res = save_note(None, item['text'])
                        if res:
                            imported.append(res)
                    elif isinstance(item, str) and item.strip():
                        res = save_note(None, item.strip())
                        if res:
                            imported.append(res)
        except Exception:
            pass

    # If JSON parsing yielded nothing (or was plain text), save whole content as note
    if not imported and clean_text:
        res = save_note(None, clean_text)
        if res:
            imported.append(res)

    return imported


def import_notes_from_file(file_path: str) -> List[Dict[str, Any]]:
    """Читает файл с диска и создает заметки."""
    if not file_path or not os.path.exists(file_path):
        return []

    content = ""
    for enc in ('utf-8', 'utf-8-sig', 'cp1251', 'latin1'):
        try:
            with open(file_path, 'r', encoding=enc) as f:
                content = f.read()
            break
        except UnicodeDecodeError:
            continue
        except Exception:
            return []

    return import_notes_from_text(content, is_json_hint=file_path.lower().endswith('.json'))

# -*- coding: utf-8 -*-
"""
ts4.history — Журнал и аудит действий пользователя над файлами модов (SQLite).
Хранится персистентно в USER_DATA_DIR/history.db независимо от временного кэша.
"""

import os
import json
import sqlite3
import time
import datetime
import threading
from typing import Optional, Dict, Any, List

from ts4.paths import USER_DATA_DIR

HISTORY_DB_PATH = os.path.join(USER_DATA_DIR, 'history.db')

_local = threading.local()
_db_lock = threading.Lock()
MAX_HISTORY_ENTRIES = 5000  # Максимальное количество записей для защиты от разрастания базы


def _get_connection() -> sqlite3.Connection:
    """Возвращает потокобезопасное подключение к SQLite базе истории."""
    conn = getattr(_local, 'conn', None)
    if conn is None:
        os.makedirs(os.path.dirname(HISTORY_DB_PATH), exist_ok=True)
        conn = sqlite3.connect(HISTORY_DB_PATH, timeout=10.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
        except Exception:
            pass
        _ensure_schema(conn)
        _local.conn = conn
    return conn


def _ensure_schema(conn: sqlite3.Connection):
    """Инициализирует таблицы и индексы журнала истории."""
    with conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS action_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp REAL NOT NULL,
                action_type TEXT NOT NULL,
                category TEXT NOT NULL,
                title TEXT NOT NULL,
                target_path TEXT,
                target_full_path TEXT,
                target_name TEXT,
                status TEXT DEFAULT 'success',
                details_json TEXT,
                created_at TEXT
            );
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_hist_timestamp ON action_history(timestamp DESC);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_hist_category ON action_history(category);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_hist_action_type ON action_history(action_type);")


def log_action(
    action_type: str,
    category: str,
    title: str,
    target_path: Optional[str] = None,
    target_full_path: Optional[str] = None,
    target_name: Optional[str] = None,
    details: Optional[Dict[str, Any]] = None,
    status: str = 'success'
) -> bool:
    """
    Безопасно записывает действие в журнал истории.
    Никогда не выбрасывает исключений, чтобы не нарушать основную логику приложения.
    """
    try:
        now_ts = time.time()
        created_at = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        if not target_name and target_path:
            target_name = os.path.basename(target_path)
        elif not target_name and target_full_path:
            target_name = os.path.basename(target_full_path)

        details_str = json.dumps(details or {}, ensure_ascii=False, default=str)

        conn = _get_connection()
        with _db_lock, conn:
            conn.execute("""
                INSERT INTO action_history (
                    timestamp, action_type, category, title,
                    target_path, target_full_path, target_name,
                    status, details_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """, (
                now_ts, action_type, category, title,
                target_path or '', target_full_path or '', target_name or '',
                status, details_str, created_at
            ))

            # Ограничение размера таблицы (ротация старых записей сверх лимита)
            conn.execute(f"""
                DELETE FROM action_history
                WHERE id IN (
                    SELECT id FROM action_history
                    ORDER BY timestamp DESC
                    LIMIT -1 OFFSET {MAX_HISTORY_ENTRIES}
                );
            """)
        return True
    except Exception as e:
        print(f"[ActionHistory] Warning: Failed to log action: {e}")
        return False


def get_history(
    category: Optional[str] = None,
    search: Optional[str] = None,
    period: Optional[str] = None,
    limit: int = 50,
    offset: int = 0
) -> Dict[str, Any]:
    """
    Возвращает список записей истории с поддержкой фильтрации по категории, периоду, поиску и пагинации.
    """
    try:
        conn = _get_connection()
        conditions = []
        params = []

        if category and category.lower() != 'all':
            conditions.append("category = ?")
            params.append(category)

        if search and search.strip():
            like_term = f"%{search.strip()}%"
            conditions.append("(target_name LIKE ? OR target_path LIKE ? OR title LIKE ? OR details_json LIKE ?)")
            params.extend([like_term, like_term, like_term, like_term])

        now_ts = time.time()
        if period == 'today':
            # Начало текущего дня (локальное время)
            today_start = datetime.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
            conditions.append("timestamp >= ?")
            params.append(today_start)
        elif period == '7days':
            conditions.append("timestamp >= ?")
            params.append(now_ts - 7 * 86400)
        elif period == '30days':
            conditions.append("timestamp >= ?")
            params.append(now_ts - 30 * 86400)

        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""

        # Общее число соответствующих записей
        count_query = f"SELECT COUNT(*) AS total FROM action_history {where_clause};"
        cur = conn.cursor()
        cur.execute(count_query, params)
        total = cur.fetchone()['total']

        # Выборка записей с пагинацией
        select_query = f"""
            SELECT id, timestamp, action_type, category, title,
                   target_path, target_full_path, target_name,
                   status, details_json, created_at
            FROM action_history
            {where_clause}
            ORDER BY timestamp DESC
            LIMIT ? OFFSET ?;
        """
        select_params = list(params)
        select_params.extend([limit, offset])

        cur.execute(select_query, select_params)
        rows = cur.fetchall()

        items = []
        for r in rows:
            details_obj = {}
            if r['details_json']:
                try:
                    details_obj = json.loads(r['details_json'])
                except Exception:
                    details_obj = {'raw': r['details_json']}

            # Проверяем наличие файла на диске
            full_p = r['target_full_path']
            file_exists = False
            if full_p and os.path.exists(full_p):
                file_exists = True

            items.append({
                'id': r['id'],
                'timestamp': r['timestamp'],
                'action_type': r['action_type'],
                'category': r['category'],
                'title': r['title'],
                'target_path': r['target_path'],
                'target_full_path': r['target_full_path'],
                'target_name': r['target_name'],
                'status': r['status'],
                'details': details_obj,
                'created_at': r['created_at'],
                'file_exists': file_exists
            })

        return {'success': True, 'total': total, 'items': items}
    except Exception as e:
        print(f"[ActionHistory] Error getting history: {e}")
        return {'success': False, 'error': str(e), 'total': 0, 'items': []}


def clear_history(days: Optional[int] = None) -> bool:
    """
    Очищает журнал истории: полностью (days is None или <= 0) либо записи старше N дней.
    """
    try:
        conn = _get_connection()
        with _db_lock:
            with conn:
                if days is not None and days > 0:
                    cutoff_ts = time.time() - (days * 86400)
                    conn.execute("DELETE FROM action_history WHERE timestamp < ?;", (cutoff_ts,))
                else:
                    conn.execute("DELETE FROM action_history;")
            if not days or days <= 0:
                try:
                    conn.execute("VACUUM;")
                except Exception:
                    pass
        return True
    except Exception as e:
        print(f"[ActionHistory] Error clearing history: {e}")
        return False
        return False


def export_history_text() -> str:
    """
    Экспортирует всю историю в текстовый отчет.
    """
    try:
        conn = _get_connection()
        cur = conn.cursor()
        cur.execute("""
            SELECT created_at, action_type, category, title, target_name, target_path, status, details_json
            FROM action_history
            ORDER BY timestamp DESC;
        """)
        rows = cur.fetchall()

        lines = [
            "=" * 70,
            "               ZS SIMS 4 VIEWER - ЖУРНАЛ ДЕЙСТВИЙ ИЗМЕНЕНИЙ",
            f"               Экспортировано: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"               Всего записей: {len(rows)}",
            "=" * 70,
            ""
        ]

        for idx, r in enumerate(rows, 1):
            lines.append(f"#{idx} [{r['created_at']}] {r['title']} ({r['action_type'].upper()})")
            lines.append(f"   Файл / Объект: {r['target_name']}")
            if r['target_path']:
                lines.append(f"   Путь: {r['target_path']}")
            lines.append(f"   Статус: {r['status']}")

            if r['details_json']:
                try:
                    d = json.loads(r['details_json'])
                    if isinstance(d, dict):
                        for k, v in d.items():
                            lines.append(f"   • {k}: {v}")
                except Exception:
                    lines.append(f"   • Детали: {r['details_json']}")
            lines.append("-" * 50)

        return "\n".join(lines)
    except Exception as e:
        return f"Ошибка при экспорте истории: {e}"

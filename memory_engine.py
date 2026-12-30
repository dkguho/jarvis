import datetime
import sqlite3
import threading
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "jarvis_memory.db"


class LongTermMemory:
    """JARVIS Mark XI স্থায়ী মেমোরি (ব্যবহারকারীর পছন্দ, তথ্য ও সাম্প্রতিক কথোপকথন)।"""

    def __init__(self, db_path: Path = DB_PATH):
        self.db_path = db_path
        self._lock = threading.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self):
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS user_facts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    category TEXT NOT NULL DEFAULT 'general',
                    fact_key TEXT NOT NULL UNIQUE,
                    fact_value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS chat_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def remember(self, key: str, value: str, category: str = "general") -> tuple[bool, str]:
        k = (key or "").strip().lower()
        v = (value or "").strip()
        cat = (category or "general").strip().lower()
        if not k or not v:
            return False, "কী মনে রাখতে হবে তা পরিষ্কার হয়নি।"

        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO user_facts (category, fact_key, fact_value, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(fact_key) DO UPDATE SET
                    category = excluded.category,
                    fact_value = excluded.fact_value,
                    updated_at = excluded.updated_at
                """,
                (cat, k, v, now),
            )
            conn.commit()
        return True, f"মনে রাখলাম: {key} হলো {v}।"

    def forget(self, query: str) -> tuple[bool, str]:
        q = (query or "").strip().lower()
        if not q:
            return False, "কোন তথ্যটা মুছব বলো অন্তরা।"

        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM user_facts WHERE LOWER(fact_key) LIKE ? OR LOWER(fact_value) LIKE ?",
                (f"%{q}%", f"%{q}%"),
            )
            deleted = cur.rowcount
            conn.commit()

        if deleted > 0:
            return True, f"'{query}' সম্পর্কিত তথ্য স্মৃতি থেকে মুছে দিয়েছি।"
        return False, f"স্মৃতিতে '{query}' নামে কিছু খুঁজে পাইনি।"

    def get_fact(self, *possible_keys: str) -> str:
        low_keys = [k.strip().lower() for k in possible_keys if k.strip()]
        if not low_keys:
            return ""
        with self._lock, self._connect() as conn:
            for k in low_keys:
                row = conn.execute(
                    "SELECT fact_value FROM user_facts WHERE LOWER(fact_key) LIKE ? ORDER BY id DESC LIMIT 1",
                    (f"%{k}%",),
                ).fetchone()
                if row and row["fact_value"]:
                    return str(row["fact_value"]).strip()
        return ""

    def get_all_facts(self, limit: int = 25) -> list[dict]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT category, fact_key, fact_value, updated_at FROM user_facts ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def log_message(self, role: str, content: str):
        text = (content or "").strip()
        if role not in ("user", "assistant") or not text:
            return
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO chat_logs (role, content, created_at) VALUES (?, ?, ?)",
                (role, text[:500], now),
            )
            # ডেটাবেস হালকা রাখতে শেষ ৮০টি মেসেজ রাখা
            conn.execute(
                """
                DELETE FROM chat_logs
                WHERE id NOT IN (SELECT id FROM chat_logs ORDER BY id DESC LIMIT 80)
                """
            )
            conn.commit()

    def get_recent_history(self, limit: int = 6) -> list[dict]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT role, content FROM chat_logs ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]

    def build_long_term_context(self) -> str:
        facts = self.get_all_facts(limit=20)
        if not facts:
            return ""
        items = [f"{f['fact_key']}: {f['fact_value']}" for f in facts]
        return "- অন্তরার দীর্ঘমেয়াদী স্মৃতি: " + " | ".join(items)


ltm = LongTermMemory()
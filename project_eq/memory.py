import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .config import Config

CATEGORIES = [
    "关系背景", "沟通习惯", "情感需求", "沟通禁忌", "用户语言风格", "重要事件", "自定义规则",
]


class Store:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY, contact TEXT NOT NULL,
                    category TEXT NOT NULL, content TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS by_contact ON memories(contact);
                CREATE TABLE IF NOT EXISTS settings (
                    name TEXT PRIMARY KEY, value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS usage (
                    endpoint TEXT NOT NULL, model TEXT NOT NULL,
                    input INTEGER NOT NULL, output INTEGER NOT NULL,
                    PRIMARY KEY(endpoint, model)
                );
            """)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA secure_delete=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def list(self, contact="", query=""):
        with self.connect() as db:
            return [dict(row) for row in db.execute("""
                SELECT * FROM memories WHERE (? = '' OR contact = ?)
                AND (? = '' OR instr(contact || category || content, ?) > 0)
                ORDER BY contact, id
            """, (contact, contact, query, query))]

    def save(self, contact, category, content, entry_id=None):
        contact, content = contact.strip(), content.strip()
        if not contact or not content or category not in CATEGORIES:
            raise ValueError("请填写联系人及记忆内容，并选择分类")
        with self.connect() as db:
            if entry_id is None:
                return db.execute(
                    "INSERT INTO memories(contact,category,content) VALUES(?,?,?)",
                    (contact, category, content),
                ).lastrowid
            updated = db.execute(
                "UPDATE memories SET contact=?,category=?,content=? WHERE id=?",
                (contact, category, content, entry_id),
            )
            if updated.rowcount != 1:
                raise ValueError("该条记忆已不存在")
            return entry_id

    def delete(self, entry_id):
        with self.connect() as db:
            db.execute("DELETE FROM memories WHERE id=?", (entry_id,))

    def clear(self):
        with self.connect() as db:
            db.execute("DELETE FROM memories")
            db.execute("DELETE FROM usage")

    def config(self):
        with self.connect() as db:
            row = db.execute("SELECT value FROM settings WHERE name='config'").fetchone()
            return Config.model_validate_json(row[0]) if row else Config()

    def save_config(self, config):
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES ('config', ?)", (config.model_dump_json(),))

    def add_usage(self, endpoint, model, received, sent):
        with self.connect() as db:
            db.execute("""
                INSERT INTO usage VALUES(?,?,?,?)
                ON CONFLICT(endpoint, model) DO UPDATE SET
                input=input+excluded.input, output=output+excluded.output
            """, (endpoint, model, received, sent))

    def usage(self):
        with self.connect() as db:
            return [dict(row) for row in db.execute("SELECT * FROM usage ORDER BY endpoint, model")]

"""SQLite 저장소: 공지 분석 결과와 첨부파일(PDF·사진)을 저장하고 읽는다."""
import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))  # Render 서버는 UTC라서, 저장 시각은 한국 시간으로 맞춘다

SCHEMA = """
CREATE TABLE IF NOT EXISTS notices (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    title           TEXT NOT NULL,
    category        TEXT NOT NULL,
    summary         TEXT NOT NULL,          -- JSON 배열 (3줄 요약)
    deadline        TEXT,                   -- YYYY-MM-DD 또는 NULL
    deadline_note   TEXT NOT NULL DEFAULT '',
    target          TEXT NOT NULL DEFAULT '',
    documents       TEXT NOT NULL DEFAULT '[]',  -- JSON 배열
    how_to_apply    TEXT NOT NULL DEFAULT '',
    contact         TEXT NOT NULL DEFAULT '',
    original_text   TEXT NOT NULL,
    model           TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL,
    cautions        TEXT NOT NULL DEFAULT '[]',  -- JSON 배열 (놓치면 안 되는 주의사항)
    attachment_name TEXT NOT NULL DEFAULT '',
    attachment_mime TEXT NOT NULL DEFAULT '',
    attachment_data BLOB
);
"""

# 예전 버전 DB에 없던 칸 → 시작할 때 자동으로 추가 (기존 데이터 유지)
NEW_COLUMNS = {
    "cautions": "TEXT NOT NULL DEFAULT '[]'",
    "attachment_name": "TEXT NOT NULL DEFAULT ''",
    "attachment_mime": "TEXT NOT NULL DEFAULT ''",
    "attachment_data": "BLOB",
}

FIELDS = ("title", "category", "summary", "deadline", "deadline_note", "target", "documents",
          "how_to_apply", "contact", "original_text", "model", "cautions",
          "attachment_name", "attachment_mime", "attachment_data")
JSON_FIELDS = ("summary", "documents", "cautions")

# 목록·상세 화면에서는 첨부파일 내용(큰 데이터)을 읽지 않는다.
LIGHT_COLUMNS = "id, created_at, " + ", ".join(f for f in FIELDS if f != "attachment_data")


def connect(path):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def init(path, seed_rows=()):
    with connect(path) as conn:
        conn.executescript(SCHEMA)
        existing = {row["name"] for row in conn.execute("PRAGMA table_info(notices)")}
        for name, ddl in NEW_COLUMNS.items():
            if name not in existing:
                conn.execute(f"ALTER TABLE notices ADD COLUMN {name} {ddl}")
        empty = conn.execute("SELECT COUNT(*) FROM notices").fetchone()[0] == 0
    if empty:
        for row in seed_rows:
            insert(path, row)


def insert(path, data):
    defaults = {"deadline": None, "attachment_data": None}
    row = {f: data.get(f, defaults.get(f, "")) for f in FIELDS}
    for f in JSON_FIELDS:
        row[f] = json.dumps(data.get(f) or [], ensure_ascii=False)
    with connect(path) as conn:
        cur = conn.execute(
            f"INSERT INTO notices ({', '.join(FIELDS)}, created_at) "
            f"VALUES ({', '.join('?' * len(FIELDS))}, ?)",
            [*(row[f] for f in FIELDS), datetime.now(KST).replace(tzinfo=None).isoformat(timespec="seconds")],
        )
        return cur.lastrowid


def _to_dict(row):
    d = dict(row)
    for f in JSON_FIELDS:
        d[f] = json.loads(d[f])
    return d


def get(path, notice_id):
    with connect(path) as conn:
        row = conn.execute(f"SELECT {LIGHT_COLUMNS} FROM notices WHERE id = ?", (notice_id,)).fetchone()
    return _to_dict(row) if row else None


def get_attachment(path, notice_id):
    with connect(path) as conn:
        row = conn.execute(
            "SELECT attachment_name, attachment_mime, attachment_data FROM notices WHERE id = ?",
            (notice_id,),
        ).fetchone()
    return dict(row) if row and row["attachment_data"] else None


def all_notices(path):
    with connect(path) as conn:
        rows = conn.execute(f"SELECT {LIGHT_COLUMNS} FROM notices ORDER BY id DESC").fetchall()
    return [_to_dict(r) for r in rows]

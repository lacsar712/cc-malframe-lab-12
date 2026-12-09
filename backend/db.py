# -*- coding: utf-8 -*-
from __future__ import annotations
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DATA = Path(os.environ.get("MALFRAME_DATA") or "/data")
DB_PATH = DATA / "malframe.sqlite3"

SCHEMA = """

CREATE TABLE IF NOT EXISTS sample_inbound(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  sample_tag TEXT NOT NULL,
  blob_kind TEXT NOT NULL,
  size_bytes REAL NOT NULL,
  fixture_path TEXT,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS frame_parse(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  frame_no TEXT NOT NULL,
  sample_tag TEXT NOT NULL,
  magic_hex TEXT NOT NULL,
  payload_len REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS inflate_job(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_no TEXT NOT NULL,
  frame_no TEXT NOT NULL,
  algo TEXT NOT NULL,
  ratio REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS archive_expand(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  arc_no TEXT NOT NULL,
  job_no TEXT NOT NULL,
  inner_count REAL NOT NULL,
  depth REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS checksum_verify(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  chk_no TEXT NOT NULL,
  arc_no TEXT NOT NULL,
  algo TEXT NOT NULL,
  expect_hex TEXT NOT NULL,
  got_hex TEXT NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS fight_report(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  rpt_no TEXT NOT NULL,
  chk_no TEXT NOT NULL,
  score REAL NOT NULL,
  verdict TEXT NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS inflate_cooldown(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  cool_no TEXT NOT NULL,
  job_no TEXT NOT NULL UNIQUE,
  window_seconds INTEGER NOT NULL,
  opened_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS inflate_retry(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_no TEXT NOT NULL,
  cool_no TEXT,
  kind TEXT NOT NULL,
  accepted INTEGER NOT NULL,
  reason TEXT,
  actor TEXT,
  created_at TEXT
);

CREATE TABLE IF NOT EXISTS release_sign(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  rel_no TEXT NOT NULL,
  rpt_no TEXT NOT NULL,
  signer TEXT NOT NULL,
  seal TEXT NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE NOT NULL,
  password TEXT NOT NULL,
  role TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  table_name TEXT, row_id INTEGER, action TEXT, detail TEXT, actor TEXT, created_at TEXT
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    # 每次按当前环境变量解析，避免测试同进程切换 MALFRAME_DATA 时路径固化
    data_dir = Path(os.environ.get("MALFRAME_DATA") or DATA)
    db_path = data_dir / "malframe.sqlite3"
    data_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    # WAL + NORMAL：冷却窗高频排他写口下显著降低 fsync 尖峰，且读写可并发
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=5000")
    except sqlite3.DatabaseError:
        pass
    return conn


def ensure_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
        conn.commit()


def audit(table: str, row_id: int, action: str, detail: str, actor: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO audit_log(table_name, row_id, action, detail, actor, created_at) VALUES (?,?,?,?,?,?)",
            (table, row_id, action, detail, actor, now_iso()),
        )
        conn.commit()

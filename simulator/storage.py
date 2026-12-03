"""SQLiteによるプレイヤー成績と模擬対応の永続化。"""

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

from simulator.player import award_experience, career_progress


def database_path():
    default = Path(__file__).resolve().parents[1] / ".soc-data" / "career.sqlite3"
    return Path(os.environ.get("SOC_DB_PATH", default)).expanduser()


@contextmanager
def _transaction(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with closing(sqlite3.connect(path, timeout=5)) as db:
        db.execute("PRAGMA foreign_keys = ON")
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS players (
                id TEXT PRIMARY KEY, recovery_hash TEXT NOT NULL,
                experience INTEGER NOT NULL DEFAULT 0,
                rank TEXT NOT NULL DEFAULT 'Trainee'
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS attempts (
                player_id TEXT NOT NULL REFERENCES players(id),
                mode TEXT NOT NULL CHECK (mode IN ('MISSION', 'TRAINING')),
                attempt_id TEXT NOT NULL, payload TEXT NOT NULL,
                PRIMARY KEY (player_id, mode, attempt_id)
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS promotions (
                player_id TEXT NOT NULL REFERENCES players(id),
                threshold INTEGER NOT NULL, rank TEXT NOT NULL,
                mode TEXT NOT NULL, title TEXT NOT NULL,
                PRIMARY KEY (player_id, threshold)
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS incident_actions (
                player_id TEXT NOT NULL REFERENCES players(id),
                origin TEXT NOT NULL, target_id TEXT NOT NULL,
                sequence INTEGER NOT NULL, payload TEXT NOT NULL,
                PRIMARY KEY (player_id, origin, target_id, sequence)
            )""")
            yield db


def _digest(code):
    # 復元コードには暗号学的乱数の256ビット秘密値を使用する。
    return hashlib.sha256(code.encode("ascii")).hexdigest()


def create_player(path):
    player_id = uuid4().hex
    code = f"{player_id}.{secrets.token_urlsafe(32)}"
    with _transaction(path) as db:
        db.execute("INSERT INTO players (id, recovery_hash) VALUES (?, ?)", (player_id, _digest(code)))
    return player_id, code


def restore_player(path, code):
    code = code.strip()
    if len(code) != 76 or not code.isascii() or code[32] != ".":
        return None
    player_id = code[:32]
    with _transaction(path) as db:
        row = db.execute("SELECT recovery_hash FROM players WHERE id = ?", (player_id,)).fetchone()
        return player_id if row and hmac.compare_digest(row[0], _digest(code)) else None


class SessionRevoked(Exception):
    """復元コードが更新されたため、以前のセッションは利用できない。"""


def _require_session(db, player_id, code):
    row = db.execute("SELECT recovery_hash FROM players WHERE id = ?", (player_id,)).fetchone()
    if not row or not code or not code.isascii() or not hmac.compare_digest(row[0], _digest(code)):
        raise SessionRevoked


def validate_session(path, player_id, code):
    # 定期確認は書き込みトランザクションを取り合わず、DBがなければ失敗する。
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=5)) as db:
        _require_session(db, player_id, code)


def rotate_code(path, player_id, *, session_code=None):
    code = f"{player_id}.{secrets.token_urlsafe(32)}"
    with _transaction(path) as db:
        if session_code is not None:
            _require_session(db, player_id, session_code)
        cursor = db.execute("UPDATE players SET recovery_hash = ? WHERE id = ?", (_digest(code), player_id))
        if cursor.rowcount != 1:
            raise sqlite3.IntegrityError("unknown player")
    return code


def _attempts(db, player_id):
    missions, shifts = [], {}
    for mode, key, payload in db.execute(
        "SELECT mode, attempt_id, payload FROM attempts WHERE player_id = ? ORDER BY rowid", (player_id,),
    ):
        record = json.loads(payload)
        if mode == "MISSION":
            missions.append(record)
        else:
            shifts[key] = record
    return missions, shifts


def load_profile(path, player_id, *, session_code=None):
    with _transaction(path) as db:
        if session_code is not None:
            _require_session(db, player_id, session_code)
        return _attempts(db, player_id)


def load_actions(path, player_id, *, session_code=None):
    with _transaction(path) as db:
        if session_code is not None:
            _require_session(db, player_id, session_code)
        return [
            {"出所": origin, "対象": target, **json.loads(payload)}
            for origin, target, payload in db.execute(
                """SELECT origin, target_id, payload FROM incident_actions
                   WHERE player_id = ? ORDER BY rowid DESC""", (player_id,),
            )
        ]


def save_progress(path, player_id, missions, shifts, actions, *, session_code=None):
    """試行確定・EXP更新・対応記録を一括でコミットする。"""
    with _transaction(path) as db:
        if session_code is not None:
            _require_session(db, player_id, session_code)
        if not db.execute("SELECT 1 FROM players WHERE id = ?", (player_id,)).fetchone():
            raise sqlite3.IntegrityError("unknown player")
        stored_missions, stored_shifts = _attempts(db, player_id)
        by_id = {event["persistence_id"]: event for event in stored_missions}
        for event in missions:
            key = event["persistence_id"]
            if key in by_id:
                continue
            result = dict(event["result"])
            result["experience"] = award_experience(stored_missions, event["mission_id"], result["score"])
            record = {**event, "result": result}
            db.execute("INSERT INTO attempts VALUES (?, 'MISSION', ?, ?)", (
                player_id, key, json.dumps(record, ensure_ascii=False),
            ))
            stored_missions.append(record)
            by_id[key] = record

        for key, record in shifts.items():
            if key not in stored_shifts:
                db.execute("INSERT INTO attempts VALUES (?, 'TRAINING', ?, ?)", (
                    player_id, key, json.dumps(record, ensure_ascii=False),
                ))
                stored_shifts[key] = record

        db.executemany("INSERT OR IGNORE INTO incident_actions VALUES (?, ?, ?, ?, ?)", (
            (player_id, origin, target, sequence, json.dumps(entry, ensure_ascii=False))
            for origin, target, sequence, entry in actions
        ))
        career = career_progress(stored_missions, stored_shifts)
        db.execute("UPDATE players SET experience = ?, rank = ? WHERE id = ?", (
            career["experience"], career["rank"], player_id,
        ))
        db.executemany("""INSERT INTO promotions VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(player_id, threshold) DO UPDATE SET
                rank = excluded.rank, mode = excluded.mode, title = excluded.title""", (
            (player_id, threshold, name, mode, title)
            for name, threshold, mode, title in career["promotions"]
        ))
        return stored_missions, stored_shifts

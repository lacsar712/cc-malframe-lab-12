# -*- coding: utf-8 -*-
"""冷却窗 INF-COOL · 再解压倒排期与排他写口。

规则（单一事实源，三面只做渲染）：
1. 冷却窗未归零前，同 job_no 的再解写口整笔打回：只记影子账（inflate_retry,
   accepted=0），绝不写 inflate_job 正式行；
2. 归零后再解排他放行：进程锁 RLock + SQLite BEGIN IMMEDIATE 双保险，
   同冷却单双席并发只有一席成功，成功即重开同长冷却窗；
3. 对每个键 window_open 与 can_reinflate 严格互斥，徽标不可能并写。
"""
from __future__ import annotations

import threading
from datetime import datetime, timedelta
from typing import Any

from db import audit, connect, now_iso

DEFAULT_WINDOW_SECONDS = 300
_LOCK = threading.RLock()


# ---------- 时间 ----------

def _parse(ts: str) -> datetime:
    return datetime.fromisoformat(ts)


def _window_state(conn: Any, job_no: str, now: datetime | None = None) -> dict[str, Any]:
    """读取单个 job_no 的冷却态。window_open 与 can_reinflate 互斥。"""
    row = conn.execute(
        "SELECT * FROM inflate_cooldown WHERE job_no=?", (job_no,)
    ).fetchone()
    now = now or datetime.now().astimezone()
    if row is None:
        return {
            "job_no": job_no,
            "cool_no": None,
            "window_open": False,
            "can_reinflate": True,
            "remaining_seconds": 0,
            "window_seconds": DEFAULT_WINDOW_SECONDS,
            "expires_at": None,
            "opened_at": None,
            "status": "无冷却牌",
        }
    card = dict(row)
    expires = _parse(card["expires_at"])
    remaining = max(0, int(round((expires - now).total_seconds())))
    window_open = now < expires
    return {
        "job_no": job_no,
        "cool_no": card["cool_no"],
        "window_open": window_open,
        "can_reinflate": not window_open,  # 构造级互斥
        "remaining_seconds": remaining,
        "window_seconds": int(card["window_seconds"]),
        "expires_at": card["expires_at"],
        "opened_at": card["opened_at"],
        "status": card["status"] if window_open else "已归零",
        "note": card.get("note"),
    }


# ---------- 开窗 / 查询 ----------

def _all_job_nos(conn: Any) -> list[str]:
    rows = conn.execute(
        "SELECT job_no FROM inflate_cooldown UNION SELECT job_no FROM inflate_job "
        "UNION SELECT job_no FROM inflate_retry ORDER BY job_no"
    ).fetchall()
    return [r[0] for r in rows]

def open_window(job_no: str, window_seconds: int = DEFAULT_WINDOW_SECONDS,
                actor: str = "system", note: str = "") -> dict[str, Any]:
    """显式开（或重开）一张冷却牌。"""
    if not job_no:
        raise ValueError("job_no不能为空")
    window_seconds = max(1, int(window_seconds))
    now = datetime.now().astimezone()
    opened_iso = now.isoformat(timespec="seconds")
    expires_iso = (now + timedelta(seconds=window_seconds)).isoformat(timespec="seconds")
    cool_no = f"INF-COOL-{job_no}"
    with _LOCK:
        conn = connect()
        try:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE")
            exists = conn.execute(
                "SELECT id FROM inflate_cooldown WHERE job_no=?", (job_no,)
            ).fetchone()
            if exists:
                conn.execute(
                    "UPDATE inflate_cooldown SET cool_no=?, window_seconds=?, opened_at=?, "
                    "expires_at=?, status=?, note=?, actor=?, updated_at=? WHERE job_no=?",
                    (cool_no, window_seconds, opened_iso, expires_iso, "冷却中",
                     note, actor, now_iso(), job_no),
                )
            else:
                conn.execute(
                    "INSERT INTO inflate_cooldown(cool_no, job_no, window_seconds, opened_at, "
                    "expires_at, status, note, actor, created_at, updated_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (cool_no, job_no, window_seconds, opened_iso, expires_iso,
                     "冷却中", note, actor, now_iso(), now_iso()),
                )
            conn.commit()
        finally:
            conn.close()
    audit("inflate_cooldown", 0, "open_window", f"{cool_no} 开窗 {window_seconds}s", actor)
    with connect() as conn:
        return _window_state(conn, job_no)


def state_of(job_no: str) -> dict[str, Any]:
    with connect() as conn:
        state = _window_state(conn, job_no)
        state.update(_counters(conn, job_no))
    return state


def board() -> dict[str, Any]:
    """三面同亮的冷却锁数据源。"""
    with connect() as conn:
        job_nos = _all_job_nos(conn)
        keys = []
        for job_no in job_nos:
            st = _window_state(conn, job_no)
            st.update(_counters(conn, job_no))
            keys.append(st)
    open_n = sum(1 for k in keys if k["window_open"])
    return {
        "title": "冷却窗 INF-COOL",
        "default_window_seconds": DEFAULT_WINDOW_SECONDS,
        "open_windows": open_n,
        "total_keys": len(keys),
        "keys": keys,
    }


def _counters(conn, job_no: str) -> dict[str, int]:
    formal = conn.execute(
        "SELECT COUNT(*) AS c FROM inflate_retry WHERE job_no=? AND accepted=1", (job_no,)
    ).fetchone()["c"]
    shadow = conn.execute(
        "SELECT COUNT(*) AS c FROM inflate_retry WHERE job_no=? AND accepted=0", (job_no,)
    ).fetchone()["c"]
    last = conn.execute(
        "SELECT reason FROM inflate_retry WHERE job_no=? ORDER BY id DESC LIMIT 1", (job_no,)
    ).fetchone()
    return {
        "formal_retry_total": int(formal),
        "shadow_retry_total": int(shadow),
        "last_reason": last["reason"] if last else "",
    }


# ---------- 再解写口（排他） ----------

def try_reinflate(payload: dict[str, Any], actor: str, at: datetime | None = None) -> dict[str, Any]:
    """冷却窗保护下的再解写口。

    窗未满：整笔打回，落影子账，不写 inflate_job。
    已归零：排他放行，写正式 inflate_job 行并重开冷却窗。
    """
    data = dict(payload or {})
    job_no = str(data.get("job_no") or "").strip()
    if not job_no:
        raise ValueError("job_no不能为空")
    note = str(data.get("note") or "")
    now = at or datetime.now().astimezone()

    with _LOCK:
        conn = connect()
        try:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE")
            state = _window_state(conn, job_no, now=now)

            if state["window_open"]:
                reason = (
                    f"冷却窗未归零：{state['cool_no']} 剩余{state['remaining_seconds']}s，"
                    "再解写口整笔打回"
                )
                conn.execute(
                    "INSERT INTO inflate_retry(job_no, cool_no, kind, accepted, reason, actor, created_at) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (job_no, state["cool_no"], "shadow", 0, reason, actor,
                     now.isoformat(timespec="seconds")),
                )
                conn.commit()
                state.update(_counters(conn, job_no))
                return {
                    "accepted": False,
                    "http_status": 409,
                    "reason": reason,
                    "state": state,
                }

            # 归零放行：同事务写正式行 + 正式账 + 重开窗
            latest = conn.execute(
                "SELECT frame_no, algo, ratio FROM inflate_job WHERE job_no=? ORDER BY id DESC LIMIT 1",
                (job_no,),
            ).fetchone()
            frame_no = str(data.get("frame_no") or (latest["frame_no"] if latest else "")).strip()
            algo = str(data.get("algo") or (latest["algo"] if latest else "")).strip()
            ratio_raw = data.get("ratio")
            if ratio_raw in (None, "") and latest:
                ratio_raw = latest["ratio"]
            if not frame_no or not algo or ratio_raw in (None, ""):
                raise ValueError("frame_no/algo/ratio 无在册值可挂靠，无法再解")
            try:
                ratio = float(ratio_raw)
            except (TypeError, ValueError):
                raise ValueError("ratio必须为数值")
            status = str(data.get("status") or "正式")
            from services.policy import validate_status
            validate_status("inflate_job", status)
            ts = now.isoformat(timespec="seconds")
            cur = conn.execute(
                "INSERT INTO inflate_job(job_no, frame_no, algo, ratio, status, note, actor, "
                "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (job_no, frame_no, algo, ratio, status, note or "冷却窗放行再解", actor, ts, ts),
            )
            inflate_id = int(cur.lastrowid)
            window_seconds = state["window_seconds"] or DEFAULT_WINDOW_SECONDS
            expires_iso = (now + timedelta(seconds=window_seconds)).isoformat(timespec="seconds")
            cool_no = state["cool_no"] or f"INF-COOL-{job_no}"
            if state["cool_no"] is None:
                conn.execute(
                    "INSERT INTO inflate_cooldown(cool_no, job_no, window_seconds, opened_at, "
                    "expires_at, status, note, actor, created_at, updated_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (cool_no, job_no, window_seconds, ts, expires_iso, "冷却中",
                     "再解放行后自动重开", actor, ts, ts),
                )
            else:
                conn.execute(
                    "UPDATE inflate_cooldown SET window_seconds=?, opened_at=?, expires_at=?, "
                    "status=?, actor=?, updated_at=? WHERE job_no=?",
                    (window_seconds, ts, expires_iso, "冷却中", actor, ts, job_no),
                )
            conn.execute(
                "INSERT INTO inflate_retry(job_no, cool_no, kind, accepted, reason, actor, created_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (job_no, cool_no, "formal", 1, "冷却窗归零，排他放行", actor, ts),
            )
            # 审计同事务内联，避免再开连接带来的 fsync 尖峰
            conn.execute(
                "INSERT INTO audit_log(table_name, row_id, action, detail, actor, created_at) "
                "VALUES (?,?,?,?,?,?)",
                ("inflate_job", inflate_id, "reinflate", f"冷却窗归零放行再解 {job_no}", actor, ts),
            )
            row = conn.execute(
                "SELECT * FROM inflate_job WHERE id=?", (inflate_id,)
            ).fetchone()
            state = _window_state(conn, job_no, now=now)
            state.update(_counters(conn, job_no))
            conn.commit()
        finally:
            conn.close()
        return {
            "accepted": True,
            "http_status": 200,
            "reason": "冷却窗归零，再解已排他写入并重开窗",
            "item": dict(row),
            "state": state,
        }


def guard_generic_create(job_no: str) -> None:
    """通用解压写口的旁路防护：窗未满禁止借普通写口再解。"""
    if not job_no:
        return
    with connect() as conn:
        state = _window_state(conn, job_no)
    if state["window_open"]:
        raise ValueError(
            f"冷却窗未归零：{state['cool_no']} 剩余{state['remaining_seconds']}s，"
            "普通写口同受冷却锁拦截"
        )


# ---------- 对账 ----------

def reconcile() -> dict[str, Any]:
    """账实压迫：解压主计数 / 冷却窗边 / 影子账三方对账。"""
    mismatches: list[str] = []
    with connect() as conn:
        job_nos = _all_job_nos(conn)
        keys = []
        for job_no in job_nos:
            st = _window_state(conn, job_no)
            st.update(_counters(conn, job_no))
            # 不变量 1：互斥徽标，窗未满徽与可再解徽禁并写
            if st["window_open"] == st["can_reinflate"]:
                mismatches.append(f"{job_no}: window_open 与 can_reinflate 未互斥")
            # 不变量 2：开窗期内若有影子账，最后一笔必须携带再解拒因
            if st["window_open"] and st["shadow_retry_total"] and not st["last_reason"]:
                mismatches.append(f"{job_no}: 影子账缺少再解拒因")
            keys.append(st)
        inflate_total = conn.execute("SELECT COUNT(*) AS c FROM inflate_job").fetchone()["c"]
        formal_total = conn.execute(
            "SELECT COUNT(*) AS c FROM inflate_retry WHERE accepted=1"
        ).fetchone()["c"]
        shadow_total = conn.execute(
            "SELECT COUNT(*) AS c FROM inflate_retry WHERE accepted=0"
        ).fetchone()["c"]
        # 不变量 3：影子再解绝不当正式；主表只由正式写口增长
        if formal_total > inflate_total:
            mismatches.append("正式再解账多于 inflate_job 主表行数")
        # 不变量 4：主表增量必须等于正式再解笔数（影子零增量）
        main_rows_for_retry = conn.execute(
            "SELECT COUNT(*) AS c FROM inflate_job WHERE note='冷却窗放行再解'"
        ).fetchone()["c"]
        if main_rows_for_retry != formal_total:
            mismatches.append(
                f"再解主表挂靠行 {main_rows_for_retry} 与正式账 {formal_total} 不一致"
            )
        # 不变量 5：每笔影子账必须明确 accepted=0 且带拒因，绝无 accepted 二义
        bad_shadow = conn.execute(
            "SELECT COUNT(*) AS c FROM inflate_retry WHERE accepted=0 AND "
            "(reason IS NULL OR reason='')"
        ).fetchone()["c"]
        if bad_shadow:
            mismatches.append(f"{bad_shadow} 笔影子账缺拒因，账实不符")
    return {
        "title": "冷却窗账实对账",
        "inflate_main_total": int(inflate_total),
        "formal_retry_total": int(formal_total),
        "shadow_retry_total": int(shadow_total),
        "open_windows": sum(1 for k in keys if k["window_open"]),
        "consistent": not mismatches,
        "mismatches": mismatches,
        "keys": keys,
    }

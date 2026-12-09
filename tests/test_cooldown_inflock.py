# -*- coding: utf-8 -*-
"""冷却窗 INF-COOL 再解排他写口：失败测甲/乙、争用、假绿三面、内存红线。

运行：cd backend && MALFRAME_DATA=<tmp> python -m pytest ../tests
"""
import threading
from datetime import datetime, timedelta

import pytest


def _boot(monkeypatch, tmp_path):
    monkeypatch.setenv("MALFRAME_DATA", str(tmp_path))
    monkeypatch.setenv("MALFRAME_MEM_RED_MB", "256")
    import db
    import seed
    db.ensure_db()
    seed.seed_data()
    from services import cooldown_svc, mem_gate, inflate_svc, archives_svc, mal_gate
    return cooldown_svc, mem_gate, inflate_svc, archives_svc, mal_gate


# ---------- 失败测甲：窗未满再解不得出现正式主行 ----------

def test_jia_window_open_reinflate_is_shadow_only(monkeypatch, tmp_path):
    cd, _mem, infl, _arc, _gate = _boot(monkeypatch, tmp_path)
    before = len(infl.list_items())
    res = cd.try_reinflate({"job_no": "INF-01"}, "admin")
    # 整笔打回：409、不接受、只落影子账
    assert res["accepted"] is False and res["http_status"] == 409
    st = cd.state_of("INF-01")
    assert st["window_open"] is True and st["can_reinflate"] is False
    assert st["shadow_retry_total"] == 1 and st["formal_retry_total"] == 0
    # 失败测甲红线：再解主行不得在冷却牌未归零时增长
    assert len(infl.list_items()) == before
    # 影子账必须带可见拒因
    assert "冷却窗未归零" in st["last_reason"]


def test_generic_write_bypass_also_blocked(monkeypatch, tmp_path):
    cd, _mem, infl, _arc, _gate = _boot(monkeypatch, tmp_path)
    with pytest.raises(ValueError, match="冷却窗"):
        infl.create_item(
            {"job_no": "INF-01", "frame_no": "FRM-01", "algo": "zlib", "ratio": 1.0},
            "admin",
        )


# ---------- 失败测乙：归档侧栏不得把锁态抢解渲成可展开齐套 ----------

def test_yi_archive_prebind_blocked_and_sidebar_not_green(monkeypatch, tmp_path):
    cd, _mem, _infl, arc, gate = _boot(monkeypatch, tmp_path)
    with pytest.raises(ValueError, match="冷却窗"):
        arc.create_item(
            {"arc_no": "ARC-9", "job_no": "INF-01", "inner_count": 1, "depth": 1},
            "admin",
        )
    snap = gate.snapshot("INF-01")
    rows = [r for r in snap["pages"]["archives"] if r.get("job_no") == "INF-01"]
    # 侧栏对窗未满键只呈拒因，ready_to_expand 必须为 False
    for r in rows:
        lock = r["cooldown"]
        assert lock["window_open"] is True
        assert lock["ready_to_expand"] is False
        assert "禁止再解" in lock["reason"]
    triage = gate.triage()
    assert any(i["kind"] == "冷却锁" and i["ref"] == "INF-01" for i in triage["items"])


# ---------- 归零后排他放行 + 自动重开窗 ----------

def test_zeroed_reinflate_succeeds_and_reopens(monkeypatch, tmp_path):
    cd, _mem, infl, _arc, _gate = _boot(monkeypatch, tmp_path)
    future = datetime.now().astimezone() + timedelta(seconds=301)
    res = cd.try_reinflate({"job_no": "INF-01"}, "admin", at=future)
    assert res["accepted"] is True and res["http_status"] == 200
    assert res["item"]["job_no"] == "INF-01"
    st = cd.state_of("INF-01")
    # 重开窗：窗未满意图立即再点再解必须再被打回
    assert st["window_open"] is True and st["can_reinflate"] is False
    again = cd.try_reinflate({"job_no": "INF-01"}, "admin", at=future + timedelta(seconds=1))
    assert again["accepted"] is False and again["http_status"] == 409
    assert len(infl.list_items()) == 2  # 种子 1 行 + 正式再解 1 行


def test_new_key_without_card_starts_releasable(monkeypatch, tmp_path):
    cd, *_ = _boot(monkeypatch, tmp_path)
    res = cd.try_reinflate(
        {"job_no": "INF-NEW", "frame_no": "FRM-01", "algo": "zlib", "ratio": 2.0},
        "admin",
    )
    assert res["accepted"] is True
    assert res["state"]["window_open"] is True  # 放行即开窗


# ---------- 争用失败测：同冷却单双席并发仅一席成功 ----------

def test_two_seat_race_single_winner(monkeypatch, tmp_path):
    cd, *_ = _boot(monkeypatch, tmp_path)
    future = datetime.now().astimezone() + timedelta(seconds=301)
    results = []
    barrier = threading.Barrier(2)

    def seat():
        barrier.wait()
        results.append(cd.try_reinflate({"job_no": "INF-01"}, "seat", at=future))

    threads = [threading.Thread(target=seat) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    accepted = sorted(r["accepted"] for r in results)
    assert accepted == [False, True]
    st = cd.state_of("INF-01")
    assert st["formal_retry_total"] == 1  # 账册不偏
    assert st["shadow_retry_total"] == 1


def test_eight_seats_in_window_all_rejected(monkeypatch, tmp_path):
    cd, *_ = _boot(monkeypatch, tmp_path)
    results = []
    barrier = threading.Barrier(8)

    def seat():
        barrier.wait()
        results.append(cd.try_reinflate({"job_no": "INF-01"}, "seat"))

    threads = [threading.Thread(target=seat) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert all(r["accepted"] is False and r["http_status"] == 409 for r in results)
    assert cd.state_of("INF-01")["formal_retry_total"] == 0


# ---------- 假绿：三面徽标互斥，同键不得双边可推进 ----------

def test_badges_mutually_exclusive_on_three_surfaces(monkeypatch, tmp_path):
    cd, _mem, _infl, _arc, gate = _boot(monkeypatch, tmp_path)
    # 制造一个归零键和一个锁态键
    cd.try_reinflate(
        {"job_no": "INF-OPEN", "frame_no": "FRM-01", "algo": "zlib", "ratio": 1.0},
        "admin",
    )
    board = cd.board()
    by_job = {k["job_no"]: k for k in board["keys"]}
    for key in by_job.values():
        # 窗未满徽与可再解徽禁并写
        assert key["window_open"] != key["can_reinflate"]
    assert by_job["INF-01"]["window_open"] is True
    assert by_job["INF-OPEN"]["can_reinflate"] is False  # 刚放行已重开窗
    # 联读快照（解压列表 + 归档侧栏共用）同口径
    snap = gate.snapshot()
    for table in ("inflate", "archives"):
        for row in snap["pages"][table]:
            lock = row.get("cooldown")
            if lock:
                assert lock["window_open"] != lock["can_reinflate"]


# ---------- 内存红线：连续采样稳定，尖峰不得越线 ----------

def test_memory_probe_stays_under_red_line(monkeypatch, tmp_path):
    cd, mem, *_ = _boot(monkeypatch, tmp_path)
    sampler = mem.MemSampler(label="冷却窗再解拦截连续采样")
    with sampler:
        for i in range(40):
            cd.try_reinflate({"job_no": "INF-01"}, actor="mem-probe")
            sampler.sample(f"round-{i}")
    rep = sampler.report()
    assert rep["sample_count"] == 42
    assert rep["over_red_line"] is False
    assert rep["rss_peak_mb"] <= rep["red_mb"]
    assert all(p["rss_mb"] <= rep["red_mb"] for p in rep["samples"])
    # 探针读数结构供页面红线指示使用
    snap = mem.probe_snapshot()
    assert {"rss_mb", "red_mb", "over_red_line"} <= set(snap)


def test_red_line_trip_is_detectable(monkeypatch, tmp_path):
    _cd, mem, *_ = _boot(monkeypatch, tmp_path)
    sampler = mem.MemSampler(red_mb=0.001)
    sampler.sample("force-trip")
    assert sampler.over_red is True
    assert sampler.report()["over_red_line"] is True


# ---------- 账实对账：主计数 / 冷却窗边 / 影子账一致 ----------

def test_reconcile_consistent_under_reject_and_accept(monkeypatch, tmp_path):
    cd, mem, infl, _arc, _gate = _boot(monkeypatch, tmp_path)
    for _ in range(5):
        cd.try_reinflate({"job_no": "INF-01"}, "admin")  # 全影子
    future = datetime.now().astimezone() + timedelta(seconds=301)
    cd.try_reinflate({"job_no": "INF-01"}, "admin", at=future)  # 1 正式
    rec = cd.reconcile()
    assert rec["consistent"] is True, rec["mismatches"]
    assert rec["shadow_retry_total"] == 5
    assert rec["formal_retry_total"] == 1
    assert rec["inflate_main_total"] == len(infl.list_items())


# ---------- HTTP 层：409 整笔打回与只读账号 403 ----------

def test_http_reinflate_409_and_observer_403(monkeypatch, tmp_path):
    _boot(monkeypatch, tmp_path)
    import json as _json
    import http_core
    from auth import login

    admin_tok = login("admin", "admin123")
    st, body, _ct, _sc, _dc, _redir = http_core.handle(
        "POST", "/api/cooldown/reinflate", {"job_no": "INF-01"},
        {}, {"X-Malframe-Token": admin_tok},
    )
    assert st == 409
    payload = _json.loads(body)
    assert payload["accepted"] is False and "冷却窗未归零" in payload["reason"]

    obs_tok = login("observer", "admin123")
    st, body, *_ = http_core.handle(
        "POST", "/api/cooldown/reinflate", {"job_no": "INF-01"},
        {}, {"X-Malframe-Token": obs_tok},
    )
    assert st == 403

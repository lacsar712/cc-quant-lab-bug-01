# -*- coding: utf-8 -*-
"""净值精度复现乙：校验把短串影误标全精度绿。

精度校验/健康摘要必须与真实落库一致；截断尚未修时不得报绿。
此测在缺乏真实精度对账、或对账粉饰开绿灯时为红。
"""
from datetime import date, timedelta

import pytest

from app.db import get_db

pytestmark = pytest.mark.asyncio

LONG_CAPITAL = 500000.123456789
LONG_BASE = 1234567.890123456


async def _prepare(client):
    r = await client.post(
        "/api/login", json={"username": "admin", "password": "123456"}
    )
    assert r.status_code == 200
    load = await client.post("/api/symbols/1/load")
    assert load.status_code == 200


async def test_precision_health_reports_truthfully(client):
    await _prepare(client)
    bt = await client.post(
        "/api/backtest/run",
        json={"strategy_id": 1, "symbol_id": 1, "capital": LONG_CAPITAL},
    )
    assert bt.status_code == 200
    bid = (await bt.get_json())["batch_id"]

    yday = (date.today() - timedelta(days=1)).isoformat()
    with get_db() as conn:
        conn.execute("DELETE FROM 盈亏日结")
        conn.execute(
            """INSERT INTO 盈亏日结 (交易日, 实现盈亏, 浮动盈亏, 手续费合计, 净盈亏, 收盘权益)
               VALUES (?,?,?,?,?,?)""",
            (yday, 0.0, 0.0, 0.0, 0.0, LONG_BASE),
        )
        conn.commit()
    await client.post("/api/pnl/settle", json={})

    health_resp = await client.get("/api/precision/health")
    assert health_resp.status_code == 200, "缺少真实净值精度对账端点"
    health = await health_resp.get_json()
    assert health["green"] is True, health
    assert health["mismatches"] == []
    assert health["checked_batches"] >= 1
    assert health["checked_pnl_days"] >= 1

    ov = await (await client.get("/api/overview")).get_json()
    # 总览健康摘要不得粉饰
    assert ov.get("nvtrunc_chip") != "假绿"
    assert ov["nvtrunc_chip"] == "精度已亮"
    assert ov["precision"]["green"] is True

    # 短串影注入：把首点改成截断短串，校验必须翻红（不得误标全精度绿）
    with get_db() as conn:
        truncated = int(LONG_CAPITAL * 100) / 100.0  # 500000.12 短串影
        conn.execute(
            "UPDATE 权益点 SET 净值=? WHERE 回测批次_id=? AND 序号=1",
            (truncated, bid),
        )
        conn.commit()
    bad = await (await client.get("/api/precision/health")).get_json()
    assert bad["green"] is False, "校验把短串影误标全精度绿"
    assert any(m["层"] == "回测" for m in bad["mismatches"])
    ov_bad = await (await client.get("/api/overview")).get_json()
    assert ov_bad["nvtrunc_chip"] != "精度已亮"
    assert ov_bad["precision"]["green"] is False

    # 盈亏层短串影同样须翻红
    with get_db() as conn:
        conn.execute(
            "UPDATE 盈亏日结 SET 收盘权益=? WHERE 交易日=?",
            (int(LONG_BASE * 100) / 100.0, (date.today()).isoformat()),
        )
        conn.commit()
    pnl_bad = await (await client.get("/api/precision/health")).get_json()
    assert pnl_bad["green"] is False
    assert any(m["层"] == "盈亏" for m in pnl_bad["mismatches"])

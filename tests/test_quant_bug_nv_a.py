# -*- coding: utf-8 -*-
"""净值精度复现甲：截断净值仍在落库。

带长小数的净值落入 权益点.明细 与 盈亏日结.收盘权益 时，必须保留全精度；
首点各自等于批详情里的起始资金。此测在截断落库未修时为红。
"""
from datetime import date, timedelta

import pytest

from app.db import get_db

pytestmark = pytest.mark.asyncio

# 夹具：长小数净值凭证（不得被截到分位）
LONG_CAPITAL = 500000.123456789
LONG_BASE = 1234567.890123456


async def _prepare(client):
    r = await client.post(
        "/api/login", json={"username": "admin", "password": "123456"}
    )
    assert r.status_code == 200
    load = await client.post("/api/symbols/1/load")
    assert load.status_code == 200


async def test_backtest_equity_keeps_full_precision(client):
    await _prepare(client)
    resp = await client.post(
        "/api/backtest/run",
        json={"strategy_id": 1, "symbol_id": 1, "capital": LONG_CAPITAL},
    )
    assert resp.status_code == 200, await resp.get_data(as_text=True)
    body = await resp.get_json()
    bid = body["batch_id"]

    with get_db() as conn:
        row = conn.execute(
            "SELECT 起始资金, 结束资金 FROM 回测批次 WHERE id=?", (bid,)
        ).fetchone()
        pts = conn.execute(
            "SELECT 序号, 净值 FROM 权益点 WHERE 回测批次_id=? ORDER BY 序号",
            (bid,),
        ).fetchall()

    start_stored = row["起始资金"]
    end_stored = row["结束资金"]
    first = pts[0]["净值"]
    last = pts[-1]["净值"]

    # 首点等于全精度起始资金，不得被截成 500000.12
    assert first == start_stored == LONG_CAPITAL
    # 末点与批详情结束资金一致，接口响应同源
    assert last == end_stored == body["end_capital"]


async def test_pnl_close_equity_keeps_full_precision(client):
    await _prepare(client)
    yday = (date.today() - timedelta(days=1)).isoformat()
    with get_db() as conn:
        conn.execute("DELETE FROM 盈亏日结")
        conn.execute(
            """INSERT INTO 盈亏日结 (交易日, 实现盈亏, 浮动盈亏, 手续费合计, 净盈亏, 收盘权益)
               VALUES (?,?,?,?,?,?)""",
            (yday, 0.0, 0.0, 0.0, 0.0, LONG_BASE),
        )
        conn.commit()

    settle = await client.post("/api/pnl/settle", json={})
    assert settle.status_code == 200
    today = (await settle.get_json())["交易日"]

    with get_db() as conn:
        prev = conn.execute(
            "SELECT 收盘权益 FROM 盈亏日结 WHERE 交易日=?", (yday,)
        ).fetchone()["收盘权益"]
        cur = conn.execute(
            "SELECT 收盘权益, 净盈亏 FROM 盈亏日结 WHERE 交易日=?", (today,)
        ).fetchone()
    close_stored = cur["收盘权益"]
    net = cur["净盈亏"]

    # 全精度可复算：今收盘 = 昨收盘 + 今净盈亏，且不得被截到分位
    assert close_stored == pytest.approx(prev + net, rel=0, abs=0)
    assert close_stored == LONG_BASE + net

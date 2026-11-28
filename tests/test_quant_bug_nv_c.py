# -*- coding: utf-8 -*-
"""净值精度复现丙：双写净值互盖截断法。

两支并发回测各自写入净值；每批的曲线首点须等于本批起始资金、末点须等于
批详情结束资金与响应结束资金（影子回执与正式落库对账分流），且两批互不串写。
并发下若任一轨回落到截断法或互相覆盖，此测为红。
"""
import asyncio

import pytest

from app.db import get_db

pytestmark = pytest.mark.asyncio

CAP_A = 500000.123456789
CAP_B = 700000.987654321


async def _prepare(client):
    r = await client.post(
        "/api/login", json={"username": "admin", "password": "123456"}
    )
    assert r.status_code == 200
    load = await client.post("/api/symbols/1/load")
    assert load.status_code == 200


async def test_concurrent_backtests_do_not_clobber_precision(client):
    await _prepare(client)

    async def run(cap):
        return await client.post(
            "/api/backtest/run",
            json={"strategy_id": 1, "symbol_id": 1, "capital": cap},
        )

    rs = await asyncio.gather(run(CAP_A), run(CAP_B))
    bodies = []
    for r in rs:
        assert r.status_code == 200, await r.get_data(as_text=True)
        bodies.append(await r.get_json())

    by_start = {b["start_capital"]: b for b in bodies}
    assert set(by_start) == {CAP_A, CAP_B}

    with get_db() as conn:
        for cap in (CAP_A, CAP_B):
            b = by_start[cap]
            bid = b["batch_id"]
            detail = conn.execute(
                "SELECT 起始资金, 结束资金 FROM 回测批次 WHERE id=?", (bid,)
            ).fetchone()
            pts = conn.execute(
                "SELECT 序号, 净值 FROM 权益点 WHERE 回测批次_id=? ORDER BY 序号",
                (bid,),
            ).fetchall()
            # 起始资金全精度，未被另一支覆盖
            assert detail["起始资金"] == cap
            # 曲线首点 = 本批起始资金（互不覆盖）
            assert pts[0]["净值"] == cap
            # 曲线末点 = 批详情结束资金 = 响应结束资金（影子/正式对账一致）
            assert pts[-1]["净值"] == detail["结束资金"] == b["end_capital"]

    # 联查：两批各成一路，行数一致且互不串写
    with get_db() as conn:
        rows = conn.execute(
            """SELECT 回测批次_id, COUNT(*) c FROM 权益点
               WHERE 回测批次_id IN (?,?) GROUP BY 回测批次_id""",
            (by_start[CAP_A]["batch_id"], by_start[CAP_B]["batch_id"]),
        ).fetchall()
    assert len(rows) == 2
    assert rows[0]["c"] == rows[1]["c"] > 0

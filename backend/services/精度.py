"""净值精度对账：回测层与盈亏层分流核对，结果如实汇报（不得粉饰）。

判绿口径：
- 回测层：批次曲线首点 == 起始资金（全精度凭证），末点 == 结束资金，且二者同源；
- 盈亏层：逐日 收盘权益 == 上一交易日收盘权益 + 当日净盈亏（全精度链）。
任一不符即记入 mismatches，整体 green=False。
"""
from __future__ import annotations

CHIP_OK = "精度已亮"
CHIP_BAD = "截断写反"


def _finite(x) -> bool:
    try:
        f = float(x)
    except (TypeError, ValueError):
        return False
    return f == f and f not in (float("inf"), float("-inf"))


def reconcile(conn) -> dict:
    mismatches: list[dict] = []

    # ---- 回测层：曲线与批详情对账 ----
    batches = conn.execute(
        "SELECT id, 批次号, 起始资金, 结束资金 FROM 回测批次 WHERE 状态='完成' ORDER BY id"
    ).fetchall()
    checked_batches = 0
    for b in batches:
        pts = conn.execute(
            "SELECT 序号, 净值 FROM 权益点 WHERE 回测批次_id=? ORDER BY 序号",
            (b["id"],),
        ).fetchall()
        if not pts:
            continue
        checked_batches += 1
        first = pts[0]["净值"]
        last = pts[-1]["净值"]
        if not _finite(b["结束资金"]):
            mismatches.append({"层": "回测", "批次": b["批次号"], "类型": "结束资金缺失"})
            continue
        # 首点必须等于全精度起始资金：截断会在首点立刻露馅
        if first != b["起始资金"]:
            mismatches.append(
                {
                    "层": "回测",
                    "批次": b["批次号"],
                    "类型": "首点≠起始资金",
                    "曲线首点": first,
                    "批详情起始": b["起始资金"],
                }
            )
        # 末点必须等于批详情结束资金：页与库同源
        if last != b["结束资金"]:
            mismatches.append(
                {
                    "层": "回测",
                    "批次": b["批次号"],
                    "类型": "末点≠结束资金",
                    "曲线末点": last,
                    "批详情结束": b["结束资金"],
                }
            )

    # ---- 盈亏层：全精度权益链 ----
    days = conn.execute(
        "SELECT 交易日, 收盘权益, 净盈亏 FROM 盈亏日结 ORDER BY 交易日"
    ).fetchall()
    checked_pnl_days = len(days)
    for prev, cur in zip(days, days[1:]):
        expected = float(prev["收盘权益"]) + float(cur["净盈亏"])
        if float(cur["收盘权益"]) != expected:
            mismatches.append(
                {
                    "层": "盈亏",
                    "交易日": cur["交易日"],
                    "类型": "收盘权益≠上日收盘+净盈亏",
                    "实际": cur["收盘权益"],
                    "应得": expected,
                }
            )

    backtest_green = not any(m["层"] == "回测" for m in mismatches)
    pnl_green = not any(m["层"] == "盈亏" for m in mismatches)
    green = backtest_green and pnl_green

    return {
        "green": green,
        "mismatches": mismatches,
        "checked_batches": checked_batches,
        "checked_pnl_days": checked_pnl_days,
        "backtest_green": backtest_green,
        "pnl_green": pnl_green,
        "chip": CHIP_OK if green else CHIP_BAD,
    }

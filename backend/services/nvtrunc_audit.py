"""净值截断丢精度审计汇总。"""
from __future__ import annotations

from services import nvtrunc as core
from backend.services import nvtrunc_cutover as cut
from backend.services import nvtrunc_dualwrite as dual


def audit_summary():
    return {
        "core": core.dashboard(),
        "cutover": cut.board(),
        "dual": dual.dual_board(),
        "half": core.half_fix_display(),
    }

"""按店配试摆样报的回执入账与成效汇总。

规则要点：
- 统计单位是门店（一个店号一份报），不是回执张数；同店回执再多重放，占比也不被稀释。
- 同店两种答复都出现时属于分歧店：备报最多占一份，并进入待回访名单。
- 新旧版（edition + version）各算各的，回执幂等重放不重复产生待回访门店。
"""

from .domain import (
    ACCEPT,
    DECLINE,
    StoreState,
    apply_receipt,
    summarize,
    validate_receipt,
)

__all__ = [
    "ACCEPT",
    "DECLINE",
    "StoreState",
    "apply_receipt",
    "summarize",
    "validate_receipt",
]

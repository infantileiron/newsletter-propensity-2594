"""纯函数式领域规则：回执状态机与门店级成效汇总。

输入全部是普通 dict / 状态对象，不触碰数据库，方便单测与重放。
状态以「门店」为最小单位，回执只负责把门店状态沿状态机推进。
"""

from app.jsoncodec import object_value

ACCEPT = "accept"
DECLINE = "decline"
ANSWERS = frozenset((ACCEPT, DECLINE))

# 门店状态：还没有任何回执 / 只点选过 / 只谢绝过 / 两种答复都出现（分歧）。
PENDING = "pending"
ACCEPT_ONLY = "accept_only"
DECLINE_ONLY = "decline_only"
CONFLICTED = "conflicted"

# 回执答复到门店状态位的推进表。重复同答复保持原状态。
_TRANSITIONS = {
    PENDING: {ACCEPT: ACCEPT_ONLY, DECLINE: DECLINE_ONLY},
    ACCEPT_ONLY: {ACCEPT: ACCEPT_ONLY, DECLINE: CONFLICTED},
    DECLINE_ONLY: {ACCEPT: CONFLICTED, DECLINE: DECLINE_ONLY},
    CONFLICTED: {ACCEPT: CONFLICTED, DECLINE: CONFLICTED},
}


class StoreState:
    """一家门店在某一版（edition+version）下的可变入账状态。"""

    __slots__ = ("store_id", "state", "receipts")

    def __init__(self, store_id, state=PENDING, receipts=None):
        self.store_id = store_id
        self.state = state
        # 已入账回执号集合，用于幂等判定。
        self.receipts = set(receipts or ())


def _text(value, label, maximum=80):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum \
            or any(ord(ch) < 32 for ch in value):
        raise ValueError(f"{label} 须为 1–{maximum} 字的文本")
    return value.strip()


def validate_receipt(payload):
    """校验一张回执，返回规范化后的五元组。"""
    body = object_value(payload, "receipt")
    edition = _text(body.get("edition"), "edition")
    store_id = _text(body.get("store_id"), "store_id")
    receipt_id = _text(body.get("receipt_id"), "receipt_id", 120)
    version = body.get("version")
    if type(version) is not int or not 1 <= version <= 2**31 - 1:
        raise ValueError("version 须为不小于 1 的整数")
    answer = body.get("answer")
    if answer not in ANSWERS:
        raise ValueError("answer 须为 accept 或 decline")
    return edition, version, store_id, receipt_id, answer


def apply_receipt(stores, payload):
    """把一张回执推进门店状态机。

    stores 是 {store_id: StoreState}。返回 (store_state, changed, duplicate)：
    - changed 为 True 表示门店状态因此张回执发生变化；
    - duplicate 为 True 表示同一回执号此前已入账（幂等重放）。
    """
    edition, version, store_id, receipt_id, answer = validate_receipt(payload)
    state = stores.get(store_id)
    if state is None:
        state = StoreState(store_id)
        stores[store_id] = state
    if receipt_id in state.receipts:
        return state, False, True
    before = state.state
    state.receipts.add(receipt_id)
    state.state = _TRANSITIONS[state.state][answer]
    return state, state.state != before, False


def summarize(stores):
    """按门店（而非回执张数）汇总一版的成效。"""
    accept_only = conflicted = decline_only = 0
    copies = 0
    conflicted_stores = []
    for store_id in sorted(stores):
        state = stores[store_id].state
        if state == ACCEPT_ONLY:
            accept_only += 1
            copies += 1
        elif state == CONFLICTED:
            conflicted += 1
            # 分歧店仍有柜台愿意试摆，最多占一份。
            copies += 1
            conflicted_stores.append(store_id)
        elif state == DECLINE_ONLY:
            decline_only += 1
    total = len(stores)
    # 试摆门店占比：分母是看到这一版、有回执的不同门店数。
    accept_stores = accept_only + conflicted
    rate_bps = accept_stores * 10_000 // total if total else None
    return {
        "stores_total": total,
        "trial_stores": accept_stores,
        "copies_to_prepare": copies,
        "trial_store_rate_bps": rate_bps,
        "conflicted_stores": conflicted_stores,
        "follow_up_store_count": conflicted,
        "accept_only_stores": accept_only,
        "decline_only_stores": decline_only,
    }

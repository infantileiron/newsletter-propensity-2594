"""试摆回执的 SQLite 持久化与门店级汇总查询。

两张表：
- placement_receipts：每张回执一行，主键保证同版同回执号只入账一次；
- placement_store_states：每家门店每版一行，登记两类答复各出现过没有，
  汇总只扫这张小表，回执从 40 张涨到 1000 张也不拖慢查询。

WAL 模式下读不阻塞写：发行员入账回执期间，四名发行员仍可并发查汇总。
"""

from app.errors import BusinessError, Conflict, Missing
from app.jsoncodec import integer
from app.placement import domain
from app.placement.domain import ACCEPT

# 用 (accept_seen, decline_seen) 两位组合表示门店状态。
_STATE_KIND = {
    (1, 0): domain.ACCEPT_ONLY,
    (0, 1): domain.DECLINE_ONLY,
    (1, 1): domain.CONFLICTED,
}


def install(connection):
    """在已建库上追加试摆表（幂等）。"""
    connection.execute(
        "CREATE TABLE IF NOT EXISTS placement_receipts ("
        "edition TEXT NOT NULL, version INTEGER NOT NULL CHECK(version > 0), "
        "receipt_id TEXT NOT NULL, store_id TEXT NOT NULL, "
        "answer TEXT NOT NULL CHECK(answer IN ('accept','decline')), "
        "actor TEXT NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, "
        "PRIMARY KEY (edition, version, receipt_id))"
    )
    connection.execute(
        "CREATE TABLE IF NOT EXISTS placement_store_states ("
        "edition TEXT NOT NULL, version INTEGER NOT NULL CHECK(version > 0), "
        "store_id TEXT NOT NULL, "
        "accept_seen INTEGER NOT NULL DEFAULT 0 CHECK(accept_seen IN (0,1)), "
        "decline_seen INTEGER NOT NULL DEFAULT 0 CHECK(decline_seen IN (0,1)), "
        "PRIMARY KEY (edition, version, store_id))"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS placement_state_lookup "
        "ON placement_store_states(edition, version)"
    )


def record_receipt(db, payload, actor):
    """入账一张回执，整包在调用方的写事务内执行。

    同回执号重放且答复一致：幂等返回 recorded=False，状态不动。
    同回执号换了答复：拒绝（409），避免一张单子被改口复用。
    """
    edition, version, store_id, receipt_id, answer = _validated(payload)
    existing = db.execute(
        "SELECT answer, store_id FROM placement_receipts WHERE edition=? AND version=? AND receipt_id=?",
        (edition, version, receipt_id),
    ).fetchone()
    if existing is not None:
        if existing["answer"] != answer or existing["store_id"] != store_id:
            raise Conflict("回执号已用于不同答复或不同门店",
                           details={"receipt_id": receipt_id})
        return {"edition": edition, "version": version, "store_id": store_id,
                "receipt_id": receipt_id, "answer": answer, "recorded": False,
                "changed": False}

    db.execute(
        "INSERT INTO placement_receipts(edition,version,receipt_id,store_id,answer,actor) "
        "VALUES (?,?,?,?,?,?)",
        (edition, version, receipt_id, store_id, answer, actor),
    )
    db.execute(
        "INSERT INTO placement_store_states(edition,version,store_id) VALUES (?,?,?) "
        "ON CONFLICT(edition,version,store_id) DO NOTHING",
        (edition, version, store_id),
    )
    before = db.execute(
        "SELECT accept_seen, decline_seen FROM placement_store_states "
        "WHERE edition=? AND version=? AND store_id=?",
        (edition, version, store_id),
    ).fetchone()
    before_kind = _STATE_KIND.get((before["accept_seen"], before["decline_seen"]), domain.PENDING)
    column = "accept_seen" if answer == ACCEPT else "decline_seen"
    db.execute(
        f"UPDATE placement_store_states SET {column}=1 "
        "WHERE edition=? AND version=? AND store_id=?",
        (edition, version, store_id),
    )
    after = db.execute(
        "SELECT accept_seen, decline_seen FROM placement_store_states "
        "WHERE edition=? AND version=? AND store_id=?",
        (edition, version, store_id),
    ).fetchone()
    after_kind = _STATE_KIND[(after["accept_seen"], after["decline_seen"])]
    return {"edition": edition, "version": version, "store_id": store_id,
            "receipt_id": receipt_id, "answer": answer, "recorded": True,
            "changed": before_kind != after_kind}


def record_batch(db, receipts, actor):
    """批量入账；任一回执非法则整批回滚（由调用方事务保证）。"""
    if not isinstance(receipts, list) or not 1 <= len(receipts) <= 2000:
        raise BusinessError("receipts 须为 1–2000 条的数组")
    results = [record_receipt(db, item, actor) for item in receipts]
    return {"results": results,
            "recorded": sum(1 for item in results if item["recorded"]),
            "replayed": sum(1 for item in results if not item["recorded"])}


def _validated(payload):
    try:
        return domain.validate_receipt(payload)
    except ValueError as error:
        raise BusinessError(str(error)) from error


def summary(db, edition, version):
    """按门店汇总某一版的成效，只读、走小表索引。"""
    edition = _require_text(edition, "edition")
    version = integer(version, "version", 1)
    rows = db.execute(
        "SELECT store_id, accept_seen, decline_seen FROM placement_store_states "
        "WHERE edition=? AND version=? ORDER BY store_id",
        (edition, version),
    ).fetchall()
    stores = {}
    for row in rows:
        kind = _STATE_KIND.get((row["accept_seen"], row["decline_seen"]))
        if kind is None:
            continue
        stores[row["store_id"]] = kind

    accept_only = sum(1 for kind in stores.values() if kind == domain.ACCEPT_ONLY)
    decline_only = sum(1 for kind in stores.values() if kind == domain.DECLINE_ONLY)
    conflicted = [store_id for store_id, kind in stores.items() if kind == domain.CONFLICTED]
    total = len(stores)
    trial_stores = accept_only + len(conflicted)
    return {
        "edition": edition,
        "version": version,
        "stores_total": total,
        "trial_stores": trial_stores,
        # 愿意试摆的店（含仍有柜台愿意的分歧店）每店最多一份。
        "copies_to_prepare": trial_stores,
        "trial_store_rate_bps": trial_stores * 10_000 // total if total else None,
        "accept_only_stores": accept_only,
        "decline_only_stores": decline_only,
        # 待回访门店数必须与实际有分歧的店数相符。
        "follow_up_store_count": len(conflicted),
        "conflicted_stores": conflicted,
    }


def store_detail(db, edition, version, store_id):
    edition = _require_text(edition, "edition")
    version = integer(version, "version", 1)
    store_id = _require_text(store_id, "store_id")
    state = db.execute(
        "SELECT * FROM placement_store_states WHERE edition=? AND version=? AND store_id=?",
        (edition, version, store_id),
    ).fetchone()
    if state is None:
        raise Missing("该门店在此版本下没有回执")
    receipts = [dict(row) for row in db.execute(
        "SELECT receipt_id, answer, actor, created FROM placement_receipts "
        "WHERE edition=? AND version=? AND store_id=? ORDER BY created, receipt_id",
        (edition, version, store_id),
    )]
    kind = _STATE_KIND.get((state["accept_seen"], state["decline_seen"]), domain.PENDING)
    return {"edition": edition, "version": version, "store_id": store_id,
            "state": kind, "accept_seen": bool(state["accept_seen"]),
            "decline_seen": bool(state["decline_seen"]), "receipts": receipts}


def _require_text(value, label):
    if not isinstance(value, str) or not value.strip() or len(value) > 80:
        raise BusinessError(f"{label} 须为 1–80 字的文本")
    return value.strip()

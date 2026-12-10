from unittest import TestCase

from app.placement.domain import (
    ACCEPT,
    ACCEPT_ONLY,
    CONFLICTED,
    DECLINE,
    DECLINE_ONLY,
    PENDING,
    StoreState,
    apply_receipt,
    summarize,
    validate_receipt,
)

EDITION = "north-street-bulletin"


def receipt(store_id, receipt_id, answer, version=1):
    return {"edition": EDITION, "version": version, "store_id": store_id,
            "receipt_id": receipt_id, "answer": answer}


class StoreLevelRateTests(TestCase):
    def feed(self, rows):
        stores = {}
        for row in rows:
            apply_receipt(stores, row)
        return stores

    def test_story_one_rate_stays_store_level_when_receipts_grow_to_1000(self):
        # 40 家店：10 家点选、30 家谢绝，每店首单各一张。
        rows = [receipt(f"S-{i:02d}", f"R-{i:02d}-1", ACCEPT if i < 10 else DECLINE)
                for i in range(40)]
        stores = self.feed(rows)
        first = summarize(stores)
        self.assertEqual(first["stores_total"], 40)
        self.assertEqual(first["trial_stores"], 10)
        # 10/40 = 25%，以基点表示。
        self.assertEqual(first["trial_store_rate_bps"], 2500)
        self.assertEqual(first["copies_to_prepare"], 10)

        # 点选的 10 家反复领单，回执涨到 1000 张、张张照原意回点选，没有一家改口。
        rows = list(rows)
        next_no = 40
        while len(rows) < 1000:
            for i in range(10):
                rows.append(receipt(f"S-{i:02d}", f"R-{i:02d}-{len(rows)}", ACCEPT))
                next_no += 1
                if len(rows) == 1000:
                    break
        self.assertEqual(len(rows), 1000)
        grown = self.feed(rows)
        summary_grown = summarize(grown)
        # 回执张数层面的点选率虽达 970/1000=97%，门店占比仍是 25%。
        self.assertEqual(summary_grown["trial_store_rate_bps"], 2500)
        self.assertEqual(summary_grown["trial_stores"], 10)
        self.assertEqual(summary_grown["stores_total"], 40)
        self.assertEqual(summary_grown["copies_to_prepare"], 10)

    def test_duplicate_receipt_id_is_idempotent(self):
        stores = {}
        first, changed, duplicate = apply_receipt(stores, receipt("S-1", "R-1", ACCEPT))
        self.assertTrue(changed)
        self.assertFalse(duplicate)
        again, changed, duplicate = apply_receipt(stores, receipt("S-1", "R-1", ACCEPT))
        self.assertFalse(changed)
        self.assertTrue(duplicate)
        self.assertEqual(stores["S-1"].state, ACCEPT_ONLY)
        self.assertEqual(summarize(stores)["stores_total"], 1)

    def test_invalid_answer_and_shape_rejected(self):
        with self.assertRaises(ValueError):
            validate_receipt({"edition": EDITION, "version": 1, "store_id": "S-1",
                              "receipt_id": "R-1", "answer": "maybe"})
        with self.assertRaises(ValueError):
            validate_receipt({"edition": EDITION, "version": 0, "store_id": "S-1",
                              "receipt_id": "R-1", "answer": ACCEPT})
        with self.assertRaises(ValueError):
            validate_receipt({"edition": " ", "version": 1, "store_id": "S-1",
                              "receipt_id": "R-1", "answer": ACCEPT})


class ConflictedStoreTests(TestCase):
    def test_store_that_later_declines_keeps_one_copy_and_needs_follow_up(self):
        stores = {}
        apply_receipt(stores, receipt("S-7", "R-1", ACCEPT))
        # 两个柜台共用一个店号：随后在原单之外回了谢绝。
        apply_receipt(stores, receipt("S-7", "R-2", DECLINE))
        self.assertEqual(stores["S-7"].state, CONFLICTED)
        result = summarize(stores)
        # 仍有柜台愿意试摆：最多占一份；两种答复都出现：要回访。
        self.assertEqual(result["copies_to_prepare"], 1)
        self.assertEqual(result["follow_up_store_count"], 1)
        self.assertEqual(result["conflicted_stores"], ["S-7"])

    def test_follow_up_count_matches_distinct_conflicted_stores(self):
        stores = {}
        # S-1 分歧；S-2 只点选；S-3 只谢绝；S-4 多回执后也分歧。
        for row in (
            receipt("S-1", "R-1", ACCEPT), receipt("S-1", "R-2", DECLINE),
            receipt("S-2", "R-3", ACCEPT), receipt("S-2", "R-4", ACCEPT),
            receipt("S-3", "R-5", DECLINE),
            receipt("S-4", "R-6", DECLINE), receipt("S-4", "R-7", ACCEPT),
            receipt("S-4", "R-8", DECLINE),
        ):
            apply_receipt(stores, row)
        result = summarize(stores)
        self.assertEqual(result["follow_up_store_count"], 2)
        self.assertEqual(result["conflicted_stores"], ["S-1", "S-4"])
        # S-1、S-2、S-4 各一份；谢绝店 S-3 不送。
        self.assertEqual(result["copies_to_prepare"], 3)
        self.assertEqual(result["accept_only_stores"], 1)
        self.assertEqual(result["decline_only_stores"], 1)

    def test_decline_then_accept_also_conflicts(self):
        stores = {}
        apply_receipt(stores, receipt("S-9", "R-1", DECLINE))
        state, changed, _ = apply_receipt(stores, receipt("S-9", "R-2", ACCEPT))
        self.assertTrue(changed)
        self.assertEqual(state.state, CONFLICTED)
        self.assertEqual(summarize(stores)["follow_up_store_count"], 1)


class EditionIsolationTests(TestCase):
    def test_versions_are_counted_independently(self):
        # 纯领域层每次汇总传入独立的门店映射，版本/版次隔离由调用方（持久层按
        # edition+version 分区）保证；这里分别重放旧版与新版。
        old_stores, new_stores = {}, {}
        # 旧版：S-1 点选后又谢绝（旧版分歧）；S-2 的谢绝回执换版后才到，仍记旧版。
        apply_receipt(old_stores, receipt("S-1", "OLD-1", ACCEPT, version=1))
        apply_receipt(old_stores, receipt("S-1", "OLD-2", DECLINE, version=1))
        apply_receipt(old_stores, receipt("S-2", "OLD-3", DECLINE, version=1))
        # 新版：两家都只回了点选，按愿意试摆算，不继承旧版状态。
        apply_receipt(new_stores, receipt("S-1", "NEW-1", ACCEPT, version=2))
        apply_receipt(new_stores, receipt("S-2", "NEW-2", ACCEPT, version=2))

        old_summary = summarize(old_stores)
        new_summary = summarize(new_stores)
        self.assertEqual(old_summary["stores_total"], 2)
        self.assertEqual(old_summary["trial_stores"], 1)
        self.assertEqual(old_summary["follow_up_store_count"], 1)
        self.assertEqual(new_summary["trial_stores"], 2)
        self.assertEqual(new_summary["copies_to_prepare"], 2)
        self.assertEqual(new_summary["follow_up_store_count"], 0)
        # 旧单重试不重复增加待回访门店（同回执号幂等）。
        _, changed, duplicate = apply_receipt(old_stores, receipt("S-2", "OLD-3", DECLINE, version=1))
        self.assertTrue(duplicate)
        self.assertFalse(changed)
        self.assertEqual(summarize(old_stores)["follow_up_store_count"], 1)

    def test_pending_state_constant_exists(self):
        self.assertEqual(StoreState("S").state, PENDING)

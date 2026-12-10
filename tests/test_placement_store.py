import sqlite3
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

from app.access import Actor
from app.errors import BusinessError, Conflict, Missing
from app.service import CatalogService

EDITION = "north-street-bulletin"
DISTRIBUTOR = Actor("distributor-1", "viewer")


def receipt(store_id, receipt_id, answer, version=1, edition=EDITION):
    return {"edition": edition, "version": version, "store_id": store_id,
            "receipt_id": receipt_id, "answer": answer}


class PlacementStoreTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="placement-tests-")
        self.addCleanup(temporary.cleanup)
        self.database = Path(temporary.name) / "placement.sqlite3"
        self.service = CatalogService(self.database)

    def record(self, payload, key=None):
        return self.service.placement_record(
            DISTRIBUTOR, payload, key or f"key-{payload['receipt_id']}")

    def summary(self, version=1):
        return self.service.placement_summary(DISTRIBUTOR, EDITION, version)

    def test_story_one_store_level_rate_survives_receipt_growth(self):
        for i in range(40):
            self.record(receipt(f"S-{i:02d}", f"R-{i:02d}",
                                "accept" if i < 10 else "decline"))
        first = self.summary()
        self.assertEqual(first["stores_total"], 40)
        self.assertEqual(first["trial_stores"], 10)
        self.assertEqual(first["trial_store_rate_bps"], 2500)
        self.assertEqual(first["copies_to_prepare"], 10)

        # 点选店反复领单到 1000 张，全部仍回点选。
        count = 40
        i = 0
        while count < 1000:
            self.record(receipt(f"S-{i % 10:02d}", f"R-{count:04d}", "accept"))
            count += 1
            i += 1
        grown = self.summary()
        self.assertEqual(grown["trial_store_rate_bps"], 2500)
        self.assertEqual(grown["trial_stores"], 10)
        self.assertEqual(grown["stores_total"], 40)
        self.assertEqual(grown["copies_to_prepare"], 10)

    def test_replay_same_receipt_is_idempotent_including_retry_key(self):
        payload = receipt("S-1", "R-1", "accept")
        first = self.record(payload, "retry-key")
        self.assertTrue(first["recorded"])
        # 同一幂等键重放：直接读回缓存结果。
        again = self.record(payload, "retry-key")
        self.assertEqual(again, first)
        # 换幂等键但同一回执号：底层回执仍只入账一次。
        replayed = self.record(payload, "other-key")
        self.assertFalse(replayed["recorded"])
        summary = self.summary()
        self.assertEqual(summary["stores_total"], 1)
        self.assertEqual(summary["trial_stores"], 1)

    def test_same_receipt_id_with_changed_answer_is_rejected(self):
        self.record(receipt("S-1", "R-1", "accept"))
        with self.assertRaises(Conflict):
            self.record(receipt("S-1", "R-1", "decline"), "changed")
        # 状态未被污染：仍是只点选。
        detail = self.service.placement_store(DISTRIBUTOR, EDITION, 1, "S-1")
        self.assertEqual(detail["state"], "accept_only")

    def test_story_two_conflicted_store_one_copy_and_one_follow_up(self):
        self.record(receipt("S-7", "R-1", "accept"))
        self.record(receipt("S-7", "R-2", "decline"))
        result = self.summary()
        self.assertEqual(result["copies_to_prepare"], 1)
        self.assertEqual(result["follow_up_store_count"], 1)
        self.assertEqual(result["conflicted_stores"], ["S-7"])
        detail = self.service.placement_store(DISTRIBUTOR, EDITION, 1, "S-7")
        self.assertEqual(detail["state"], "conflicted")
        self.assertTrue(detail["accept_seen"])
        self.assertTrue(detail["decline_seen"])
        self.assertEqual(len(detail["receipts"]), 2)

    def test_follow_up_count_equals_distinct_conflicted_stores(self):
        rows = [
            receipt("S-1", "R-1", "accept"), receipt("S-1", "R-2", "decline"),
            receipt("S-2", "R-3", "accept"),
            receipt("S-3", "R-4", "decline"),
            receipt("S-4", "R-5", "decline"), receipt("S-4", "R-6", "accept"),
        ]
        for row in rows:
            self.record(row)
        result = self.summary()
        self.assertEqual(result["follow_up_store_count"], 2)
        self.assertEqual(result["conflicted_stores"], ["S-1", "S-4"])
        self.assertEqual(result["copies_to_prepare"], 3)
        with self.assertRaises(Missing):
            self.service.placement_store(DISTRIBUTOR, EDITION, 1, "S-999")

    def test_story_three_versions_count_independently(self):
        # 旧版：S-1 先点选后谢绝；S-2 谢绝（换版后才到也记旧版）。
        self.record(receipt("S-1", "OLD-1", "accept", version=1))
        self.record(receipt("S-1", "OLD-2", "decline", version=1))
        self.record(receipt("S-2", "OLD-3", "decline", version=1))
        # 旧单重试不重复增加待回访。
        self.record(receipt("S-2", "OLD-3", "decline", version=1), "old-retry")
        # 新版：S-1、S-2 都只回点选。
        self.record(receipt("S-1", "NEW-1", "accept", version=2))
        self.record(receipt("S-2", "NEW-2", "accept", version=2))

        old = self.summary(1)
        new = self.summary(2)
        self.assertEqual(old["follow_up_store_count"], 1)
        self.assertEqual(old["trial_stores"], 1)
        self.assertEqual(new["follow_up_store_count"], 0)
        self.assertEqual(new["trial_stores"], 2)
        self.assertEqual(new["copies_to_prepare"], 2)
        # 新版的 S-2 与旧版谢绝互不影响。
        detail = self.service.placement_store(DISTRIBUTOR, EDITION, 2, "S-2")
        self.assertEqual(detail["state"], "accept_only")

    def test_batch_is_atomic_and_replays_inside(self):
        good = [receipt("S-1", "B-1", "accept"), receipt("S-2", "B-2", "decline")]
        result = self.service.placement_batch(DISTRIBUTOR, {"receipts": good})
        self.assertEqual(result["recorded"], 2)
        # 含一条非法答复：整批回滚，新条目不留痕。
        bad = [receipt("S-3", "B-3", "accept"),
               {**receipt("S-4", "B-4", "accept"), "answer": "maybe"}]
        with self.assertRaises(BusinessError):
            self.service.placement_batch(DISTRIBUTOR, {"receipts": bad})
        self.assertEqual(self.summary()["stores_total"], 2)
        # 批次内重放已入账回执，计 replayed 不新增门店。
        replay = self.service.placement_batch(DISTRIBUTOR, {"receipts": good})
        self.assertEqual(replay["replayed"], 2)
        self.assertEqual(self.summary()["stores_total"], 2)

    def test_invalid_query_parameters_rejected(self):
        with self.assertRaises(BusinessError):
            self.service.placement_summary(DISTRIBUTOR, " ", 1)
        with self.assertRaises(BusinessError):
            self.service.placement_summary(DISTRIBUTOR, EDITION, 0)


class PlacementMigrationTests(unittest.TestCase):
    def test_v1_database_gains_placement_tables(self):
        temporary = tempfile.TemporaryDirectory(prefix="placement-migrate-")
        self.addCleanup(temporary.cleanup)
        path = Path(temporary.name) / "old.sqlite3"
        # 手工造一个 user_version=1 的旧库（只含旧表）。
        db = sqlite3.connect(path)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE documents (id TEXT PRIMARY KEY, sequence INTEGER, body TEXT, withdrawn INTEGER)")
        db.execute("PRAGMA user_version=1")
        db.commit()
        db.close()

        service = CatalogService(path)
        with service.store.transaction() as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 2)
            tables = {row[0] for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertIn("placement_receipts", tables)
        self.assertIn("placement_store_states", tables)
        # 迁移后可正常入账查询。
        service.placement_record(DISTRIBUTOR, receipt("S-1", "R-1", "accept"), "k")
        self.assertEqual(service.placement_summary(DISTRIBUTOR, EDITION, 1)["trial_stores"], 1)


class PlacementConcurrencyTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="placement-concurrent-")
        self.addCleanup(temporary.cleanup)
        self.database = Path(temporary.name) / "placement.sqlite3"
        self.service = CatalogService(self.database)

    def summary(self, version=1):
        return self.service.placement_summary(DISTRIBUTOR, EDITION, version)

    def seed_old_edition(self, receipts=1000, stores=400):
        rows = []
        for index in range(receipts):
            store = f"S-{index % stores:03d}"
            answer = "accept" if index % 4 == 0 else "decline"
            rows.append(receipt(store, f"R-{index:05d}", answer, version=1))
        # 分批提交，模拟持续入账。
        for start in range(0, len(rows), 100):
            self.service.placement_batch(DISTRIBUTOR, {"receipts": rows[start:start + 100]})
        return rows

    def test_four_readers_while_writes_land_under_180ms_p95(self):
        self.seed_old_edition()
        writer_count = 2
        reader_count = 4
        stop_at = time.monotonic() + 2.0
        latencies = []
        barrier = Barrier(reader_count + writer_count)

        def write_forever(worker):
            index = 10_000 + worker
            barrier.wait(timeout=5)
            while time.monotonic() < stop_at:
                try:
                    self.service.placement_record(
                        DISTRIBUTOR,
                        receipt(f"S-{index % 400:03d}", f"W-{worker}-{index}", "accept", version=1),
                        f"write-{worker}-{index}")
                except BusinessError:
                    pass
                index += writer_count

        def read_forever(_):
            barrier.wait(timeout=5)
            while time.monotonic() < stop_at:
                start = time.monotonic()
                result = self.summary()
                latencies.append((time.monotonic() - start) * 1000)
                # 读到的始终是门店级一致快照，不会出现占比越重放越低。
                self.assertEqual(result["stores_total"], 400)
                time.sleep(0)

        with ThreadPoolExecutor(max_workers=reader_count + writer_count) as pool:
            jobs = [pool.submit(read_forever, n) for n in range(reader_count)]
            jobs += [pool.submit(write_forever, n) for n in range(writer_count)]
            for job in jobs:
                job.result(timeout=10)

        self.assertGreater(len(latencies), 100)
        latencies.sort()
        p95 = latencies[int(len(latencies) * 0.95) - 1]
        self.assertLess(p95, 180.0, f"p95={p95:.1f}ms samples={len(latencies)}")

    def test_concurrent_identical_receipt_only_one_lands(self):
        workers = 4
        barrier = Barrier(workers)
        payload = receipt("S-1", "RACE-1", "accept")

        def post(_):
            barrier.wait(timeout=5)
            return self.service.placement_record(DISTRIBUTOR, payload, "shared-receipt-key")

        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(post, range(workers)))
        self.assertEqual(results, [results[0]] * workers)
        self.assertEqual(self.summary()["stores_total"], 1)
        with self.service.store.transaction() as db:
            count = db.execute(
                "SELECT COUNT(*) FROM placement_receipts WHERE receipt_id='RACE-1'").fetchone()[0]
        self.assertEqual(count, 1)


if __name__ == "__main__":
    unittest.main()

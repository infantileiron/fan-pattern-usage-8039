from collections import Counter

from app import inventory, policies, releases, usage
from app.domain.lexicon import phrase_index
from app.jsoncodec import load
from app.errors import Conflict
from app.releases import materialized
from tests.support import CatalogCase, PUBLISHER


class UsageDeltaTests(CatalogCase):
    def publish(self, events, revision=None, reason="publish"):
        with self.catalog.store.transaction(write=True) as db:
            if events:
                inventory.ingest(db, events)
            current = releases.active(db)
            revision = revision or current["revision"]
            result = releases.publish(db, revision, current["generation"], "test", reason)
            return result["generation"]

    def expected(self, generation):
        with self.catalog.store.transaction() as db:
            release = db.execute("SELECT revision FROM releases WHERE generation=?",
                                 (generation,)).fetchone()
            phrases = phrase_index(policies.get(db, release["revision"])["terms"])
            images, occurrences = Counter(), Counter()
            for _, _, record in materialized(db, generation):
                counts = usage.document_motifs(record, phrases)
                for motif, value in counts.items():
                    images[motif] += 1
                    occurrences[motif] += value
        return images, occurrences

    def board_map(self, generation):
        board = self.catalog.usage(PUBLISHER, generation)
        return ({item["motif"]: item["images"] for item in board["items"]},
                {item["motif"]: item["occurrences"] for item in board["items"]},
                board)

    def build_all(self, generation, batch=1):
        after = ""
        last = None
        for _ in range(10_000):
            last = self.catalog.build_usage(PUBLISHER, generation, batch=batch, after=after)
            after = last["next_after"]
            if last["status"] == "complete":
                return last
        raise AssertionError("usage build never completed")

    def test_delta_board_matches_full_recount_even_with_batches_of_one(self):
        first = self.seed()
        second = self.publish([
            {"id": "FS-200", "sequence": 1, "record": {"id": "FS-200", "title": "团花新稿"}},
            {"id": "FS-201", "sequence": 1, "record": {"id": "FS-201", "title": "描金留边"}},
        ])
        self.build_all(second, batch=1)
        images, occurrences = self.expected(second)
        board_images, board_occurrences, board = self.board_map(second)
        self.assertEqual(board["generation"], second)
        self.assertEqual(board_images, dict(images))
        self.assertEqual(board_occurrences, dict(occurrences))
        self.assertNotEqual(second, first)

    def test_retrying_the_same_batch_does_not_accumulate_twice(self):
        self.seed()
        second = self.publish([
            {"id": "FS-300", "sequence": 1, "record": {"id": "FS-300", "title": "团花描金"}},
            {"id": "FS-301", "sequence": 1, "record": {"id": "FS-301", "title": "留边新稿"}},
        ])
        first = self.catalog.build_usage(PUBLISHER, second, batch=1, after="")
        self.assertEqual(first["processed"], 1)
        # 停版重试：不带游标、带旧游标都只能从持久化位置继续，不能重复处理。
        retried = self.catalog.build_usage(PUBLISHER, second, batch=1, after="")
        self.assertEqual(retried["processed"], 1)
        retried_again = self.catalog.build_usage(PUBLISHER, second, batch=1, after=first["next_after"])
        self.assertEqual(retried_again["processed"], 0)
        self.assertEqual(retried_again["status"], "complete")
        images, occurrences = self.expected(second)
        board_images, board_occurrences, _ = self.board_map(second)
        self.assertEqual(board_images, dict(images))
        self.assertEqual(board_occurrences, dict(occurrences))

    def test_completed_board_is_idempotent(self):
        self.seed()
        second = self.publish([
            {"id": "FS-302", "sequence": 1, "record": {"id": "FS-302", "title": "团花"}},
        ])
        self.build_all(second)
        again = self.catalog.build_usage(PUBLISHER, second)
        self.assertEqual((again["status"], again["processed"]), ("complete", 0))
        images, _ = self.expected(second)
        board_images, _, board = self.board_map(second)
        self.assertEqual(board_images, dict(images))
        self.assertEqual(board["generation"], second)

    def test_partial_board_keeps_the_complete_parent_visible(self):
        parent = self.seed()
        second = self.publish([
            {"id": "FS-400", "sequence": 1, "record": {"id": "FS-400", "title": "团花"}},
            {"id": "FS-401", "sequence": 1, "record": {"id": "FS-401", "title": "流水"}},
        ])
        self.catalog.build_usage(PUBLISHER, second, batch=1)
        _, _, board = self.board_map(second)
        self.assertEqual(board["generation"], parent)
        self.assertEqual(board["status"], "complete")
        # 补完后整版切换，师傅不会看到半新半旧的榜。
        self.build_all(second, batch=1)
        _, _, board = self.board_map(second)
        self.assertEqual((board["generation"], board["status"]), (second, "complete"))

    def test_removed_motif_is_retired_when_sample_returns_to_original(self):
        first = self.seed()
        target = "FS-100"
        with self.catalog.store.transaction() as db:
            original = db.execute(
                "SELECT body FROM release_documents WHERE generation=? AND document_id=?",
                (first, target),
            ).fetchone()["body"]
        # 第一次改稿加入新纹样，第二次改稿又改回原样。
        second = self.publish([
            {"id": target, "sequence": 2,
             "record": {"id": target, "title": "夹纱纸团花折扇 描金 流水"}},
        ])
        self.build_all(second)
        third = self.publish([
            {"id": target, "sequence": 3, "record": load(original)},
        ])
        self.build_all(third)
        images, occurrences = self.expected(third)
        board_images, board_occurrences, board = self.board_map(third)
        self.assertEqual(board_images, dict(images))
        self.assertEqual(board_occurrences, dict(occurrences))
        # 改回原样后，第三版的整榜必须和第一版一模一样，临时加上去的用量不留痕。
        first_images, first_occurrences, _ = self.board_map(first)
        self.assertEqual(board_images, first_images)
        self.assertEqual(board_occurrences, first_occurrences)
        with self.catalog.store.transaction() as db:
            self.assertIsNone(db.execute(
                "SELECT 1 FROM usage_current WHERE document_id='FS-100' AND motif IN ('gold-outline','flowing-water')"
            ).fetchone())

    def test_withdrawn_document_removes_its_contribution(self):
        first = self.seed()
        target = "FS-100"
        second = self.publish([{"id": target, "sequence": 2, "withdrawn": True}])
        self.build_all(second, batch=1)
        with self.catalog.store.transaction() as db:
            self.assertIsNone(db.execute(
                "SELECT 1 FROM release_documents WHERE generation=? AND document_id=?",
                (second, target),
            ).fetchone())
        images, occurrences = self.expected(second)
        board_images, board_occurrences, _ = self.board_map(second)
        self.assertEqual(board_images, dict(images))
        self.assertEqual(board_occurrences, dict(occurrences))

    def test_board_is_ranked_by_image_count_then_occurrences(self):
        self.seed()
        second = self.publish([
            {"id": f"FS-5{i}", "sequence": 1,
             "record": {"id": f"FS-5{i}", "title": "团花 团花 描金"}}
            for i in range(3)
        ])
        self.build_all(second)
        _, _, board = self.board_map(second)
        ordered = [(item["motif"], item["images"], item["occurrences"]) for item in board["items"]]
        self.assertTrue(all(
            (left[1], left[2]) >= (right[1], right[2])
            for left, right in zip(ordered, ordered[1:])
        ))
        tuan = next(item for item in board["items"] if item["motif"] == "round-floral")
        self.assertGreaterEqual(tuan["images"], 3)
        self.assertEqual(tuan["occurrences"], tuan["images"] * 2)

    def test_resuming_with_a_skipping_cursor_is_rejected(self):
        self.seed()
        second = self.publish([
            {"id": "FS-600", "sequence": 1, "record": {"id": "FS-600", "title": "团花"}},
            {"id": "FS-601", "sequence": 1, "record": {"id": "FS-601", "title": "流水"}},
        ])
        self.catalog.build_usage(PUBLISHER, second, batch=1)
        with self.assertRaises(Conflict):
            self.catalog.build_usage(PUBLISHER, second, batch=1, after="ZZ-ZZ")

    def test_batch_never_touches_more_than_its_limit(self):
        self.seed()
        second = self.publish([
            {"id": f"FS-7{i:02d}", "sequence": 1,
             "record": {"id": f"FS-7{i:02d}", "title": "团花"}}
            for i in range(5)
        ])
        output = self.catalog.build_usage(PUBLISHER, second, batch=300)
        self.assertLessEqual(output["processed"], 300)
        self.assertEqual(output["processed"], 5)
        self.assertEqual(output["status"], "complete")

    def test_full_rebuild_still_reproduces_the_board(self):
        generation = self.seed()
        with self.catalog.store.transaction(write=True) as db:
            usage.build(db, generation, full=True)
        images, occurrences = self.expected(generation)
        board_images, board_occurrences, _ = self.board_map(generation)
        self.assertEqual(board_images, dict(images))
        self.assertEqual(board_occurrences, dict(occurrences))

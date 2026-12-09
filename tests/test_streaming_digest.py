from app import inventory, releases
from app.domain.contracts import RECORDS
from tests.support import CatalogCase, PUBLISHER


class StreamingDigestTests(CatalogCase):
    def test_head_stream_matches_materialized_digest(self):
        generation = self.seed()
        with self.catalog.store.transaction(write=True) as db:
            streamed = inventory.head_digest_stream(db)
            materialized = inventory.snapshot_digest(inventory.rows_at_head(db))
            self.assertEqual(streamed, materialized)
            # 与已发布版本记录的 checksum 一致，说明换版后校验口径没变。
            self.assertEqual(streamed, releases.get_release(db, generation)["checksum"])

    def test_digest_stays_equal_after_edits_and_rollback(self):
        first = self.seed()
        key = RECORDS[0]["id"]
        second = self.edit("ingest", {"events": [
            {"id": key, "sequence": 2, "record": {"id": key, "title": "团花 流水 改稿"}},
            {"id": "FS-NEW", "sequence": 1, "record": {"id": "FS-NEW", "title": "描金"}},
        ]}, "digest-edits")
        with self.catalog.store.transaction(write=True) as db:
            self.assertEqual(
                inventory.head_digest_stream(db),
                inventory.snapshot_digest(inventory.rows_at_head(db)),
            )
            current = releases.active(db)
            published = releases.publish(db, current["revision"], current["generation"], "test")
            self.assertEqual(published["checksum"],
                             inventory.snapshot_digest(inventory.rows_at_head(db)))
            rollback = releases.publish(db, current["revision"], published["generation"], "test",
                                        "rollback", first)
            template = releases.checked_snapshot(db, releases.get_release(db, first))
            current_by_id = {key: (sequence, body) for key, sequence, body in inventory.rows_at_head(db)}
            expected = inventory.snapshot_digest(
                [(doc_id, *current_by_id[doc_id]) for doc_id, _, _ in template
                 if doc_id in current_by_id]
            )
            self.assertEqual(rollback["checksum"], expected)

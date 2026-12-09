import threading

from app import inventory, releases, usage
from tests.support import CatalogCase, PUBLISHER, VIEWER


class ConcurrentBoardReadTests(CatalogCase):
    def publish(self, count):
        events = [
            {"id": f"FS-C{i:04d}", "sequence": 1,
             "record": {"id": f"FS-C{i:04d}",
                        "title": "团花 描金" if i % 2 else "流水 斜折 留边"}}
            for i in range(count)
        ]
        with self.catalog.store.transaction(write=True) as db:
            for start in range(0, len(events), 2000):
                inventory.ingest(db, events[start:start + 2000])
            current = releases.active(db)
            return releases.publish(db, current["revision"], current["generation"], "test")["generation"]

    def test_readers_always_see_a_complete_board_while_build_runs(self):
        first = self.seed()
        second = self.publish(4000)
        seen_generations = []
        stop = threading.Event()
        errors = []

        def reader():
            while not stop.is_set():
                try:
                    board = self.catalog.usage(VIEWER, second)
                    self.assertEqual(board["status"], "complete")
                    seen_generations.append(board["generation"])
                except Exception as error:  # pragma: no cover - 仅用于暴露并发问题
                    errors.append(error)

        thread = threading.Thread(target=reader)
        thread.start()
        try:
            after = ""
            for _ in range(100):
                output = self.catalog.build_usage(PUBLISHER, second, batch=137, after=after)
                after = output["next_after"]
                if output["status"] == "complete":
                    break
        finally:
            stop.set()
            thread.join(timeout=5)

        self.assertFalse(errors)
        self.assertTrue(seen_generations)
        # 补完前只能读到旧版一代；补完后允许读到新版，绝不会出现 partial。
        self.assertTrue(set(seen_generations) <= {first, second})
        self.assertIn(second, seen_generations)
        final = self.catalog.usage(VIEWER, second)
        self.assertEqual((final["generation"], final["status"]), (second, "complete"))

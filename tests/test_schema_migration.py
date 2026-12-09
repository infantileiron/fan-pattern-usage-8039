import sqlite3
import tempfile
import unittest
from pathlib import Path

from app import usage
from app.access import Actor
from app.db import Store
from app.schema import SCHEMA, VERSION
from app.service import CatalogService
from tests.support import PUBLISHER


# 去掉 usage_builds 的 cursor 列，复刻迁移前的第二版结构。
LEGACY_SCHEMA = SCHEMA.replace(
    "    cursor TEXT NOT NULL DEFAULT '',\n",
    "",
)


class SchemaMigrationTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "legacy.sqlite3"

    def build_legacy_database(self):
        db = sqlite3.connect(self.path)
        db.execute("PRAGMA journal_mode=WAL")
        for statement in LEGACY_SCHEMA.split(";"):
            if statement.strip():
                db.execute(statement)
        db.execute("PRAGMA user_version=2")
        db.commit()
        db.close()

    def test_v2_database_migrates_and_keeps_its_complete_board(self):
        self.build_legacy_database()
        service = CatalogService(self.path)
        generation = service.seed()["generation"]
        with service.store.transaction() as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], VERSION)
            columns = {row[1] for row in db.execute("PRAGMA table_info(usage_builds)")}
            self.assertIn("cursor", columns)
        board = service.usage(PUBLISHER, generation)
        self.assertEqual((board["generation"], board["status"]), (generation, "complete"))
        self.assertTrue(board["items"])

    def test_migrated_partial_build_can_resume_without_double_counting(self):
        self.build_legacy_database()
        service = CatalogService(self.path)
        publisher = Actor("legacy-publisher", "publisher")
        first = service.seed()["generation"]
        service.edit(
            publisher, "ingest",
            {"events": [
                {"id": "FS-MIG", "sequence": 1,
                 "record": {"id": "FS-MIG", "title": "团花 描金"}},
                {"id": "FS-MIG2", "sequence": 1,
                 "record": {"id": "FS-MIG2", "title": "流水 斜折"}},
            ]},
            "migrated-draft",
        )
        second = service.edit(
            publisher, "publish",
            {"expected_generation": first, "revision": 1}, "migrated-publish",
        )["generation"]
        # 补榜只跑第一批就中断，游标停在已提交位置，模拟夜里换版中途停版。
        service.build_usage(publisher, second, batch=1)
        with service.store.transaction() as db:
            state = db.execute("SELECT status,cursor FROM usage_builds WHERE generation=?",
                               (second,)).fetchone()
            self.assertEqual(state["status"], "partial")
            self.assertTrue(state["cursor"])
        # 续跑从持久化游标继续；整榜结果必须与整版重算完全一致，不得重复累加。
        service.build_usage(publisher, second)
        board = {item["motif"]: item["images"]
                 for item in service.usage(publisher, second)["items"]}
        with service.store.transaction(write=True) as db:
            usage.build(db, second, full=True)
        recounted = {item["motif"]: item["images"]
                     for item in service.usage(publisher, second)["items"]}
        self.assertEqual(board, recounted)

    def test_fresh_database_uses_current_version(self):
        path = Path(self.folder.name) / "fresh.sqlite3"
        store = Store(path)
        store.initialize()
        with store.transaction() as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], VERSION)

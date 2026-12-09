from collections import Counter

from app import policies, usage
from app.domain.lexicon import phrase_index
from app.releases import materialized
from tests.support import CatalogCase, PUBLISHER


class UsageTests(CatalogCase):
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

    def test_seed_board_matches_the_published_snapshot(self):
        generation = self.seed()
        board = self.catalog.usage(PUBLISHER, generation)
        images, occurrences = self.expected(generation)
        self.assertEqual({item["motif"]: item["images"] for item in board["items"]}, dict(images))
        self.assertEqual({item["motif"]: item["occurrences"] for item in board["items"]}, dict(occurrences))

    def test_full_rebuild_reproduces_the_board(self):
        generation = self.seed()
        with self.catalog.store.transaction(write=True) as db:
            usage.build(db, generation, full=True)
        images, occurrences = self.expected(generation)
        board = self.catalog.usage(PUBLISHER, generation)
        self.assertEqual({item["motif"]: item["images"] for item in board["items"]}, dict(images))
        self.assertEqual({item["motif"]: item["occurrences"] for item in board["items"]}, dict(occurrences))


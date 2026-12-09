import unittest

from app.domain.contracts import DEMOS, OTHER_POLICY, POLICY, RECORDS
from app.domain.engine import evaluate
from app.domain.lexicon import recognize
from app.domain.workflow import apply


class FanPatternSearch(unittest.TestCase):
    def test_workshop_demos(self):
        for query, expected in DEMOS:
            items = evaluate(query, RECORDS, POLICY, {})["items"]
            self.assertEqual(items[0]["id"] if items else None, expected)

    def test_pinyin_diacritics_and_script_equivalent(self):
        for phrase in ("TUÁN HUĀ", "团花", "Ｔｕａｎ　Ｈｕａ"):
            self.assertEqual(evaluate({"text": phrase}, RECORDS, POLICY, {})["items"][0]["id"], "FS-100")

    def test_longest_alias_recognized(self):
        terms, uncovered = recognize("留边 深描金", {"edge": ["留边"], "gold": ["描金"], "heavy-gold": ["深描金"]})
        self.assertEqual([term["term"] for term in terms], ["edge", "heavy-gold"])
        self.assertEqual(uncovered, [])

    def test_restricted_motif_never_leaked(self):
        out = evaluate({"text": "团花 描金 不对称"}, RECORDS, POLICY, {"role": "publisher"})
        self.assertTrue(out["items"])
        self.assertNotIn("FS-140", [row["id"] for row in out["items"]])

    def test_coverage_and_idempotent_lookup(self):
        payload = {"text": "团花 fleck contour", "lookup": "class-7"}
        result = apply("record_lookup", payload, RECORDS, POLICY, {})
        log = result["changes"][0]
        self.assertEqual(log["uncovered"], ["fleck contour"])
        repeated = apply("record_lookup", payload, RECORDS + [log], POLICY, {})
        self.assertNotIn("changes", repeated)

    def test_alias_conflict_and_activation(self):
        context = {"role": "editor"}
        with self.assertRaises(ValueError):
            apply("approve_alias", {"term": "diagonal", "alias": "TUÁN HUĀ"}, RECORDS, POLICY, context)
        result = apply("approve_alias", {"term": "diagonal", "alias": "角线折样"}, RECORDS, POLICY, context)
        after = evaluate({"text": "角线折样"}, RECORDS, result["policy"], {})
        self.assertEqual(after["items"][0]["reference_image_id"], "REF-YQ-110-02")

    def test_stricter_policy_and_material(self):
        self.assertEqual(evaluate({"text": "团花"}, RECORDS, OTHER_POLICY, {})["items"], [])
        self.assertEqual(evaluate({"text": "团花", "paper": "cotton"}, RECORDS, POLICY, {})["items"], [])

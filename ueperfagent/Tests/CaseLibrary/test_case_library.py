"""Stage23 — tests for the OptimizationCase library + retrieval.

Real assertions: contract validation, SHA verification (incl. tampering),
duplicate rejection, and retrieval across the 6 required query directions.
"""
import json
import os
import sys
import tempfile
import unittest

_DIR = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.abspath(os.path.join(_DIR, "..", ".."))
sys.path.insert(0, _TOOLS)

import case_library as cl


def _case(case_id, symptom="", measured=None, decision="", structural=None,
          pass_types=None, verified_root_cause=None):
    return {
        "caseId": case_id, "schemaVersion": 1,
        "sceneContext": {"level": "/Game/Levels/X"},
        "symptom": symptom, "userGoal": "goal",
        "renderingConfiguration": {"passTypes": pass_types or []},
        "measuredEvidence": measured or {},
        "structuralEvidence": structural or {},
        "suspectedRootCause": "suspected", "verifiedRootCause": verified_root_cause,
        "recommendation": "rec", "visualRisk": "risk",
        "executionStatus": "COMPLETED", "performanceOutcome": "MEASURED",
        "visualOutcome": "N/A", "decision": decision,
        "evidenceReferences": [], "lineage": {},
        "sha256": "", "knownLimitations": [],
    }


class ValidationTests(unittest.TestCase):
    def test_missing_key_invalid(self):
        c = _case("x")
        del c["symptom"]
        ok, problems = cl.validate_case(c)
        self.assertFalse(ok)
        self.assertTrue(any("symptom" in p for p in problems))

    def test_sha_mismatch_detected(self):
        c = _case("x")
        c["sha256"] = "0" * 64
        ok, problems = cl.validate_case(c)
        self.assertFalse(ok)
        self.assertTrue(any("sha256" in p for p in problems))

    def test_fact_hypothesis_conclusion_keys_separate(self):
        # verifiedRootCause (conclusion) must stay distinct from suspectedRootCause
        self.assertNotIn("suspectedRootCause", cl.CONCLUSION_KEYS)
        self.assertIn("verifiedRootCause", cl.CONCLUSION_KEYS)
        self.assertIn("suspectedRootCause", cl.HYPOTHESIS_KEYS)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.store = cl.CaseStore(self.dir)

    def test_add_and_sha(self):
        c = self.store.add(_case("a"))
        self.assertEqual(len(c["sha256"]), 64)
        self.assertEqual(cl.compute_case_sha(c), c["sha256"])

    def test_duplicate_rejected(self):
        self.store.add(_case("a"))
        with self.assertRaises(ValueError):
            self.store.add(_case("a"))

    def test_tampering_detected_on_load(self):
        self.store.add(_case("a"))
        # tamper the file on disk
        path = os.path.join(self.dir, "a.json")
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        data["symptom"] = "tampered"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        cases = self.store.load_all()
        # tampered case (sha mismatch) is skipped, not silently accepted
        self.assertEqual(cases, [])


class RetrievalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = [
            _case("shadow_wpo", symptom="WPO shadow caster VSM invalidation",
                  decision="INSUFFICIENT_EVIDENCE",
                  structural={"wpoCasterCount": 1},
                  pass_types=["VirtualShadowMap"]),
            _case("tsr_post", symptom="TSR and post-processing frame budget at high FPS",
                  decision="READ_ONLY_DIAGNOSIS",
                  measured={"gpuFrameMedianMs": 9.3},
                  pass_types=["TemporalSuperResolution", "PostProcessing"]),
            _case("water", symptom="SingleLayerWater ocean rendering cost",
                  decision="READ_ONLY_DIAGNOSIS",
                  pass_types=["SingleLayerWater"]),
            _case("budget_120", symptom="120 FPS frame budget over target",
                  decision="READ_ONLY_DIAGNOSIS",
                  measured={"frameTimeMedianMs": 9.86},
                  pass_types=["TemporalSuperResolution"]),
            _case("inconclusive_hist", symptom="historical castshadow optimization inconclusive",
                  decision="INSUFFICIENT_EVIDENCE",
                  pass_types=["Shadow"]),
        ]

    def _retrieve(self, query, **kw):
        return cl.retrieve_cases(query, self.cases, **kw)

    def test_shadow_wpo_query(self):
        hits = self._retrieve("shadow wpo caster")
        self.assertTrue(hits)
        self.assertEqual(hits[0][1]["caseId"], "shadow_wpo")

    def test_tsr_post_query(self):
        hits = self._retrieve("TSR post-processing")
        self.assertTrue(hits)
        self.assertEqual(hits[0][1]["caseId"], "tsr_post")

    def test_water_query(self):
        hits = self._retrieve("water rendering")
        self.assertTrue(hits)
        self.assertEqual(hits[0][1]["caseId"], "water")

    def test_120fps_query(self):
        hits = self._retrieve("120 FPS frame budget")
        self.assertTrue(hits)
        self.assertEqual(hits[0][1]["caseId"], "budget_120")

    def test_inconclusive_historical_query(self):
        hits = self._retrieve("inconclusive optimization castshadow", status_filter=["INSUFFICIENT_EVIDENCE"])
        self.assertTrue(hits)
        self.assertTrue(all(h[1]["decision"] == "INSUFFICIENT_EVIDENCE" for h in hits))

    def test_no_match_query(self):
        hits = self._retrieve("zzzzz no matching keyword here")
        self.assertEqual(hits, [])

    def test_hit_is_not_proof(self):
        hits = self._retrieve("shadow wpo")
        self.assertTrue(all("disclaimer" in cl.format_retrieval_hit(s, c) for s, c in hits))


class SuggestionTests(unittest.TestCase):
    CASES = [
        _case("shadow_wpo", symptom="WPO shadow caster VSM invalidation",
              decision="INSUFFICIENT_EVIDENCE", pass_types=["VirtualShadowMap"]),
        _case("tsr", symptom="TSR high cost", decision="READ_ONLY_DIAGNOSIS",
              pass_types=["TemporalSuperResolution"]),
    ]

    def test_suggestion_has_disclaimer_not_proof(self):
        s = cl.build_case_suggestions("shadow wpo", self.CASES, current_pass_families=["VirtualShadowMap"])
        self.assertTrue(s)
        self.assertTrue(all("disclaimer" in x for x in s))

    def test_no_benefit_prediction(self):
        s = cl.build_case_suggestions("shadow wpo", self.CASES)
        self.assertTrue(all("benefit" not in json.dumps(x).lower() or "no benefit" in x["disclaimer"] for x in s))

    def test_no_match_returns_empty(self):
        s = cl.build_case_suggestions("nothing matches", self.CASES)
        self.assertEqual(s, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)

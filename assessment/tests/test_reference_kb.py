"""Tests for the versioned reference-knowledge corpus and lexical baseline.

The real corpus contains (a) 16 atoms derived from the two curated FMEA chains
in ``reference_seed.json`` and (b) 8 paraphrase-summary atoms from three
verified CC BY 4.0 open-access articles. All non-corpus fixtures used in
rejection tests are SYNTHETIC TEST-ONLY mutations built in memory or temporary
directories; they are never written into ``assessment/knowledge/``.
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from assessment.contracts import ContractError
from assessment.reference_kb import (
    DEFAULT_CORPUS_PATH,
    RESEARCH_CONTENT_MODE,
    SUPPORTED_SCHEMA_VERSION,
    build_reference_corpus,
    corpus_content_hash,
    load_reference_corpus,
    main as reference_kb_main,
    search_reference_corpus,
)
from assessment.references import DEFAULT_SEED_PATH, load_reference_seed
from assessment.tests.helpers import REPO_ROOT

SCHEMA_PATH = REPO_ROOT / "assessment" / "knowledge" / "reference_corpus.schema.json"


def write_corpus(directory: str, corpus: dict, name: str = "corpus.json") -> Path:
    path = Path(directory) / name
    path.write_text(json.dumps(corpus, ensure_ascii=False), encoding="utf-8")
    return path


def run_cli(argv: list[str]) -> tuple[int, str, str]:
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = reference_kb_main(argv)
    return code, out.getvalue(), err.getvalue()


class RealCorpusTests(unittest.TestCase):
    def setUp(self):
        self.corpus = load_reference_corpus()
        self.seed = load_reference_seed(explicit=True)

    def test_real_corpus_loads_reference_only_without_formal_activation(self):
        corpus = self.corpus
        self.assertEqual(corpus["schema_version"], SUPPORTED_SCHEMA_VERSION)
        self.assertEqual(corpus["corpus_kind"], "reference_knowledge_corpus")
        self.assertTrue(corpus["corpus_version"])
        policy = corpus["usage_policy"]
        self.assertTrue(policy["reference_only"])
        self.assertTrue(policy["non_engineering"])
        self.assertFalse(policy["formal_clause_corpus"])
        self.assertTrue(policy["separate_from_formal_clauses"])
        self.assertFalse(policy["contains_formal_clauses"])
        self.assertFalse(policy["contains_rating_thresholds"])
        self.assertFalse(policy["contains_auto_recommendations"])
        self.assertTrue(policy["research_reference_layer"])
        self.assertEqual(policy["retrieval_mode"], "offline_lexical_baseline")
        self.assertEqual(len(corpus["atoms"]), 16)
        self.assertEqual(len(corpus["research_atoms"]), 8)
        for atom in corpus["atoms"] + corpus["research_atoms"]:
            self.assertIs(atom["reference_only"], True)
            self.assertIs(atom["formal_clause"], False)
        # Metro regulatory candidates and formal clauses are not ingested.
        raw = DEFAULT_CORPUS_PATH.read_text(encoding="utf-8")
        self.assertNotIn("metro_regulatory_candidates", raw)
        self.assertNotIn("metro_candidates", raw)
        self.assertNotIn('"CL-', raw)

    def test_schema_is_valid_and_accepts_real_and_built_corpora(self):
        try:
            import jsonschema
        except ImportError:  # pragma: no cover - optional dependency
            self.skipTest("jsonschema not installed")
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        jsonschema.Draft7Validator.check_schema(schema)
        validator = jsonschema.Draft7Validator(schema)
        validator.validate(self.corpus)
        validator.validate(build_reference_corpus())

    def test_provenance_links_seed_attribution_and_research_references(self):
        corpus = self.corpus
        seed_bytes = Path(DEFAULT_SEED_PATH).read_bytes()
        seed_hash = hashlib.sha256(seed_bytes).hexdigest()
        provenance = corpus["build_provenance"]
        self.assertEqual(provenance["seed_file"], "assessment/knowledge/reference_seed.json")
        self.assertEqual(provenance["seed_content_hash"], seed_hash)
        self.assertEqual(provenance["seed_schema_version"], self.seed["schema_version"])
        self.assertEqual(
            provenance["chain_ids"],
            ["FMEA-CRACK-CONC-STRUCT-01", "FMEA-LEAK-CONC-CRACK-01"],
        )
        self.assertEqual(provenance["source_ids"], ["SRC-AASHTO-DCRT-CH16-VIA-TUNNEL-DT2026"])
        self.assertEqual(provenance["builder"], "assessment/reference_kb.py")
        self.assertTrue(provenance["builder_version"])
        self.assertTrue(provenance["build_mode"])

        attribution = corpus["source_attribution"]
        self.assertEqual(len(attribution), 1)
        entry = attribution[0]
        self.assertEqual(entry["source_id"], "SRC-AASHTO-DCRT-CH16-VIA-TUNNEL-DT2026")
        self.assertEqual(entry["upstream_license"]["id"], "MIT")
        self.assertIn("Mengqi Huang", entry["upstream_license"]["copyright"])
        self.assertEqual(
            entry["upstream_commit"], "521b0a75945ca1b9a055a508b80dd2257b3fc16b"
        )
        self.assertEqual(
            entry["upstream_git_blob_sha"], "8135d4aaa1e1621f9d36db6939e5667bd27a1718"
        )
        self.assertTrue(entry["underlying_reference"])
        self.assertTrue(entry["adaptation_note"])

        reference_ids = {ref["source_id"] for ref in corpus["research_references"]}
        atom_research_source_ids = {
            sid for atom in corpus["research_atoms"] for sid in atom["source_ids"]
        }
        self.assertEqual(provenance["research_source_ids"], sorted(atom_research_source_ids))
        self.assertTrue(atom_research_source_ids <= reference_ids)
        # Provenance is not lost: every atom source id resolves to metadata.
        attributed_ids = {item["source_id"] for item in attribution}
        for atom in corpus["atoms"]:
            for source_id in atom["source_ids"]:
                self.assertIn(source_id, attributed_ids)
            self.assertEqual(atom["source_ids"], ["SRC-AASHTO-DCRT-CH16-VIA-TUNNEL-DT2026"])
        for atom in corpus["research_atoms"]:
            for source_id in atom["source_ids"]:
                self.assertIn(source_id, reference_ids)

    def test_fmea_atoms_cover_all_curated_seed_locations_and_derive_from_seed(self):
        expected_locations = set()
        for chain_id, chain in self.seed["chains"].items():
            expected_locations.add((chain_id, "component", chain["component"]["component_id"]))
            expected_locations.add((chain_id, "mechanism", chain["mechanism"]["mechanism_id"]))
            expected_locations.add((chain_id, "defect", chain["defect"]["defect_id"]))
            expected_locations.add((chain_id, "cause", chain["cause"]["cause_id"]))
            expected_locations.add(
                (
                    chain_id,
                    "intervention_reference",
                    chain["intervention_reference"]["intervention_id"],
                )
            )
            for indicator in chain["indicators"]:
                expected_locations.add((chain_id, "indicators", indicator["indicator_id"]))

        actual_locations = {
            (
                atom["locator"]["chain_id"],
                atom["locator"]["field"],
                atom["locator"]["item_id"],
            )
            for atom in self.corpus["atoms"]
        }
        self.assertEqual(actual_locations, expected_locations)

        chains = self.seed["chains"]
        for atom in self.corpus["atoms"]:
            locator = atom["locator"]
            chain = chains[locator["chain_id"]]
            field = locator["field"]
            item_id = locator["item_id"]
            content = atom["content"]
            self.assertIn(item_id, content, atom["atom_id"])
            self.assertTrue(atom["title"].strip())
            self.assertTrue(atom["keywords"])
            if field == "component":
                component = chain["component"]
                self.assertEqual(component["component_id"], item_id)
                self.assertIn(component["name"], content)
                self.assertIn(component["name_zh"], content)
            elif field == "mechanism":
                mechanism = chain["mechanism"]
                self.assertEqual(mechanism["mechanism_id"], item_id)
                self.assertIn(mechanism["summary_zh"], content)
                self.assertIn(mechanism["category"], content)
            elif field == "defect":
                defect = chain["defect"]
                self.assertEqual(defect["defect_id"], item_id)
                self.assertIn(defect["name"], content)
                self.assertIn(defect["summary_zh"], content)
            elif field == "indicators":
                indicator = next(
                    ind for ind in chain["indicators"] if ind["indicator_id"] == item_id
                )
                self.assertIn(indicator["name"], content)
                self.assertIn(indicator["name_zh"], content)
                self.assertIn(indicator["measurement_method"], content)
                for code in indicator.get("source_codes") or []:
                    self.assertIn(code["code"], content)
                    self.assertIn(code["term"], content)
                    self.assertIn(code["description"], content)
            elif field == "cause":
                cause = chain["cause"]
                self.assertEqual(cause["cause_id"], item_id)
                self.assertIn(cause["summary_zh"], content)
                for factor in cause["contributing_factors"]:
                    self.assertIn(factor, content)
            elif field == "intervention_reference":
                intervention = chain["intervention_reference"]
                self.assertEqual(intervention["intervention_id"], item_id)
                self.assertIn(intervention["name"], content)
                for caution in intervention["cautions"]:
                    self.assertIn(caution, content)

    def test_research_references_have_verified_cc_by_metadata(self):
        refs = self.corpus["research_references"]
        by_id = {ref["source_id"]: ref for ref in refs}
        self.assertEqual(
            sorted(by_id),
            [
                "SRC-RESEARCH-CHEN-2022-FRONTIERS",
                "SRC-RESEARCH-WANG-2020-APPLSCI",
                "SRC-RESEARCH-ZHANG-2019-CEJ",
            ],
        )
        expected = {
            "SRC-RESEARCH-CHEN-2022-FRONTIERS": (
                "10.3389/fmats.2022.1007855",
                "Frontiers in Materials",
                2022,
                "Numerical simulation and analysis of crack disease in tunnel lining structure",
            ),
            "SRC-RESEARCH-ZHANG-2019-CEJ": (
                "10.28991/cej-2019-03091316",
                "Civil Engineering Journal",
                2019,
                "Analysis and Study on Crack Characteristics of Highway Tunnel Lining",
            ),
            "SRC-RESEARCH-WANG-2020-APPLSCI": (
                "10.3390/app10238528",
                "Applied Sciences",
                2020,
                (
                    "Multiscale Analytical Method and Its Parametric Study for Lining "
                    "Joint Leakage of Shield Tunnel"
                ),
            ),
        }
        for source_id, (doi, journal, year, title) in expected.items():
            ref = by_id[source_id]
            self.assertEqual(ref["doi"], doi)
            self.assertEqual(ref["url"], f"https://doi.org/{doi}")
            self.assertEqual(ref["journal"], journal)
            self.assertEqual(ref["year"], year)
            self.assertEqual(ref["title"], title)
            self.assertEqual(ref["license"]["id"], "CC-BY-4.0")
            self.assertEqual(
                ref["license"]["url"], "https://creativecommons.org/licenses/by/4.0/"
            )
            self.assertTrue(ref["license"]["verification"])
            self.assertTrue(ref["authors"])
            self.assertEqual(ref["access_date"], "2026-12-28")
            self.assertEqual(ref["rights_status"], "open_access_cc_by_4_0_attributed")
            self.assertEqual(ref["usage_scope"], "reference_only_mechanism_context")
            self.assertIs(ref["verbatim_excerpts_stored"], False)
            self.assertIs(ref["numeric_thresholds_ingested"], False)
            self.assertTrue(ref["verified_locator"])
            self.assertTrue(ref["rights_notes"])

    def test_research_atoms_are_marked_summaries_without_numeric_content(self):
        reference_by_id = {
            ref["source_id"]: ref for ref in self.corpus["research_references"]
        }
        categories = {}
        for atom in self.corpus["research_atoms"]:
            self.assertEqual(atom["content_mode"], RESEARCH_CONTENT_MODE)
            self.assertIn(atom["category"], ("crack", "water"))
            locator = atom["locator"]
            self.assertIn(locator["source_id"], atom["source_ids"])
            self.assertIn(locator["source_id"], reference_by_id)
            self.assertTrue(locator["section"])
            self.assertTrue(locator["detail"])
            self.assertTrue(atom["keywords"])
            # No numeric thresholds, numbers, predictions or grading in summaries.
            self.assertIsNone(
                __import__("re").search(r"\d", atom["content"]), atom["atom_id"]
            )
            categories.setdefault(atom["category"], set()).add(locator["source_id"])
            # Source/category alignment: crack papers -> crack, leakage paper -> water.
            if "WANG-2020" in locator["source_id"]:
                self.assertEqual(atom["category"], "water")
            else:
                self.assertEqual(atom["category"], "crack")
        self.assertEqual(
            categories["crack"],
            {
                "SRC-RESEARCH-CHEN-2022-FRONTIERS",
                "SRC-RESEARCH-ZHANG-2019-CEJ",
            },
        )
        self.assertEqual(categories["water"], {"SRC-RESEARCH-WANG-2020-APPLSCI"})


class BuildAndRevisionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def test_deterministic_rebuild_matches_shipped_corpus_and_hash(self):
        shipped = load_reference_corpus()
        first = build_reference_corpus()
        second = build_reference_corpus(load_reference_seed(explicit=True))
        self.assertEqual(first, shipped)
        self.assertEqual(second, shipped)
        self.assertEqual(corpus_content_hash(first), corpus_content_hash(shipped))
        path = write_corpus(self._tmp.name, first, "rebuilt.json")
        reloaded = load_reference_corpus(path)
        self.assertEqual(reloaded, shipped)
        self.assertEqual(corpus_content_hash(reloaded), corpus_content_hash(shipped))

    def test_revision_changes_content_hash_and_version_is_echoed(self):
        shipped = load_reference_corpus()
        original_hash = corpus_content_hash(shipped)
        revised = copy.deepcopy(shipped)
        revised["corpus_version"] = "1.0.1"
        path = write_corpus(self._tmp.name, revised, "revised.json")
        loaded_rev = load_reference_corpus(path)
        revised_hash = corpus_content_hash(loaded_rev)
        self.assertNotEqual(revised_hash, original_hash)
        result = search_reference_corpus(loaded_rev, "裂缝")
        self.assertEqual(result["corpus_version"], "1.0.1")
        self.assertEqual(result["content_hash"], revised_hash)
        # The original in-memory corpus and search results are unchanged.
        self.assertEqual(corpus_content_hash(shipped), original_hash)
        self.assertEqual(
            search_reference_corpus(shipped, "裂缝")["content_hash"], original_hash
        )
        self.assertEqual(
            [hit["atom_id"] for hit in search_reference_corpus(shipped, "裂缝")["hits"]],
            [hit["atom_id"] for hit in result["hits"]],
        )

    def test_build_rejects_invalid_seed_reference(self):
        for bad in ({}, None, {"status": "unavailable"}, {"status": "loaded"}):
            if bad is None:
                continue
            with self.subTest(bad=bad):
                with self.assertRaises(ContractError) as ctx:
                    build_reference_corpus(bad)
                self.assertEqual(ctx.exception.code, "invalid_reference_corpus")

    def test_build_rejects_seed_hash_mismatch(self):
        reference = copy.deepcopy(load_reference_seed(explicit=True))
        reference["content_hash"] = "0" * 64
        with self.assertRaises(ContractError) as ctx:
            build_reference_corpus(reference)
        self.assertEqual(ctx.exception.code, "invalid_reference_corpus")


class RealQueryTests(unittest.TestCase):
    def setUp(self):
        self.corpus = load_reference_corpus()

    def test_crack_queries_return_traceable_fmea_hits(self):
        result = search_reference_corpus(self.corpus, "裂缝宽度")
        self.assertEqual(result["status"], "ok")
        self.assertGreater(result["match_count"], 0)
        self.assertEqual(result["query"], "裂缝宽度")
        self.assertEqual(
            result["corpus_version"], self.corpus["corpus_version"]
        )
        self.assertEqual(result["content_hash"], corpus_content_hash(self.corpus))
        top = result["hits"][0]
        self.assertEqual(top["atom_id"], "KB-LEAK-IND-LEAK-CRACK-WIDTH-01")
        self.assertEqual(top["origin"], "fmea_chain")
        self.assertEqual(top["source_ids"], ["SRC-AASHTO-DCRT-CH16-VIA-TUNNEL-DT2026"])
        self.assertEqual(top["locator"]["field"], "indicators")
        self.assertIs(top["reference_only"], True)
        self.assertIs(top["formal_clause"], False)
        self.assertTrue(top["matched_terms"])
        self.assertGreater(top["score"], 0)

        movement = search_reference_corpus(self.corpus, "crack movement")
        self.assertEqual(movement["status"], "ok")
        top_ids = [hit["atom_id"] for hit in movement["hits"][:3]]
        self.assertIn("KB-CRACK-IND-CRACK-MOVEMENT-01", top_ids)
        ids = {hit["atom_id"] for hit in movement["hits"]}
        self.assertIn("KB-CRACK-IND-CRACK-MOVEMENT-01", ids)

        # Case/full-width normalization and mixed-language queries.
        upper = search_reference_corpus(self.corpus, "CRACK MOVEMENT")
        fullwidth = search_reference_corpus(self.corpus, "ＣＲＡＣＫ ＭＯＶＥＭＥＮＴ")
        self.assertEqual(
            [hit["atom_id"] for hit in upper["hits"]],
            [hit["atom_id"] for hit in movement["hits"]],
        )
        self.assertEqual(
            [hit["atom_id"] for hit in fullwidth["hits"]],
            [hit["atom_id"] for hit in movement["hits"]],
        )
        mixed = search_reference_corpus(self.corpus, "crack 裂缝")
        self.assertEqual(mixed["status"], "ok")
        self.assertGreater(mixed["match_count"], 0)

    def test_leak_queries_return_traceable_hits(self):
        result = search_reference_corpus(self.corpus, "渗漏")
        self.assertEqual(result["status"], "ok")
        chain_ids = {hit["chain_id"] for hit in result["hits"] if hit["chain_id"]}
        self.assertIn("FMEA-LEAK-CONC-CRACK-01", chain_ids)
        for hit in result["hits"]:
            self.assertTrue(hit["source_ids"])
            self.assertIs(hit["reference_only"], True)
            self.assertIs(hit["formal_clause"], False)

        groundwater = search_reference_corpus(self.corpus, "地下水")
        self.assertEqual(groundwater["status"], "ok")
        self.assertTrue(
            any(hit["chain_id"] == "FMEA-LEAK-CONC-CRACK-01" for hit in groundwater["hits"])
        )

        grouting = search_reference_corpus(self.corpus, "注浆")
        self.assertEqual(grouting["status"], "ok")
        self.assertIn(
            "KB-LEAK-INT-01", {hit["atom_id"] for hit in grouting["hits"]}
        )

    def test_research_queries_return_research_reference_hits_with_locators(self):
        result = search_reference_corpus(self.corpus, "环向接缝")
        self.assertEqual(result["status"], "ok")
        top = result["hits"][0]
        self.assertEqual(top["atom_id"], "KB-RES-WANG-2020-JOINT-LEAKAGE-LOCATION")
        self.assertEqual(top["origin"], "research_reference")
        self.assertEqual(top["chain_id"], None)
        self.assertEqual(top["content_mode"], "paraphrase_summary")
        self.assertEqual(
            top["source_ids"], ["SRC-RESEARCH-WANG-2020-APPLSCI"]
        )
        self.assertEqual(top["locator"]["source_id"], "SRC-RESEARCH-WANG-2020-APPLSCI")
        self.assertEqual(top["locator"]["section"], "1. Introduction")

        stress = search_reference_corpus(self.corpus, "应力集中")
        self.assertEqual(stress["status"], "ok")
        self.assertEqual(
            stress["hits"][0]["atom_id"], "KB-RES-CHEN-2022-STRESS-CONCENTRATION"
        )
        self.assertEqual(
            stress["hits"][0]["source_ids"],
            ["SRC-RESEARCH-CHEN-2022-FRONTIERS"],
        )

        persson = search_reference_corpus(self.corpus, "Persson")
        self.assertEqual(persson["status"], "ok")
        self.assertTrue(
            any(
                hit["atom_id"] == "KB-RES-WANG-2020-MODEL-LIMITATIONS"
                for hit in persson["hits"]
            )
        )

    def test_unknown_queries_return_nothing_without_fabrication(self):
        for query in ("quantum flux", "石棉瓦", "unobtainium basalt", "火星岩石"):
            with self.subTest(query=query):
                result = search_reference_corpus(self.corpus, query)
                self.assertEqual(result["status"], "no_match")
                self.assertEqual(result["hits"], [])
                self.assertEqual(result["match_count"], 0)
                self.assertEqual(result["corpus_version"], self.corpus["corpus_version"])
                self.assertEqual(
                    result["content_hash"], corpus_content_hash(self.corpus)
                )

    def test_rejects_invalid_queries_and_limits(self):
        for bad_query in ("", "   ", None, 123, "!!!", "a b", "---"):
            with self.subTest(query=bad_query):
                with self.assertRaises(ContractError) as ctx:
                    search_reference_corpus(self.corpus, bad_query)
                self.assertEqual(ctx.exception.code, "invalid_query")
        for bad_limit in (0, -1, True, "5", 2.5):
            with self.subTest(limit=bad_limit):
                with self.assertRaises(ContractError) as ctx:
                    search_reference_corpus(self.corpus, "裂缝", limit=bad_limit)
                self.assertEqual(ctx.exception.code, "invalid_limit")

    def test_limit_determinism_and_no_mutation(self):
        snapshot = copy.deepcopy(self.corpus)
        full = search_reference_corpus(self.corpus, "裂缝")
        limited = search_reference_corpus(self.corpus, "裂缝", limit=3)
        again = search_reference_corpus(self.corpus, "裂缝", limit=3)
        self.assertEqual(limited, again)
        self.assertEqual(len(limited["hits"]), 3)
        self.assertEqual(limited["match_count"], 3)
        self.assertEqual(limited["hits"], full["hits"][:3])
        # Deterministic ordering by score desc then atom_id asc.
        keys = [(-hit["score"], hit["atom_id"]) for hit in full["hits"]]
        self.assertEqual(keys, sorted(keys))
        mutated = self.corpus
        self.assertEqual(mutated, snapshot)

    def test_search_revalidates_corpus_and_fails_closed(self):
        broken = copy.deepcopy(self.corpus)
        broken["atoms"][0]["formal_clause"] = True
        with self.assertRaises(ContractError) as ctx:
            search_reference_corpus(broken, "裂缝")
        self.assertEqual(ctx.exception.code, "invalid_reference_corpus")


class InvalidCorpusGateTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._counter = 0
        self.base = load_reference_corpus()

    def assert_invalid(self, corpus: dict, message_contains: str | None = None):
        self._counter += 1
        path = write_corpus(self._tmp.name, corpus, f"bad-{self._counter}.json")
        with self.assertRaises(ContractError) as ctx:
            load_reference_corpus(path)
        self.assertEqual(ctx.exception.code, "invalid_reference_corpus")
        if message_contains is not None:
            self.assertIn(message_contains, ctx.exception.message)

    def mutate(self, mutate):
        corpus = copy.deepcopy(self.base)
        mutate(corpus)
        return corpus

    def test_rejects_top_level_and_version_violations(self):
        for field in (
            "schema_version",
            "corpus_kind",
            "corpus_version",
            "last_updated",
            "usage_policy",
            "source_attribution",
            "research_references",
            "build_provenance",
            "atoms",
            "research_atoms",
        ):
            corpus = copy.deepcopy(self.base)
            del corpus[field]
            with self.subTest(missing=field):
                self.assert_invalid(corpus, "missing required field")
        self.assert_invalid(self.mutate(lambda c: c.update({"extra": 1})), "unknown field")
        self.assert_invalid(self.mutate(lambda c: c.update({"schema_version": "2.0.0"})))
        self.assert_invalid(self.mutate(lambda c: c.update({"corpus_kind": "reference_seed"})))
        for bad_version in ("", "  ", "bad version", 1, None):
            with self.subTest(corpus_version=bad_version):
                self.assert_invalid(self.mutate(lambda c: c.update({"corpus_version": bad_version})))
        for bad_date in ("2026-02-30", "2026/12/28", 20261228):
            with self.subTest(last_updated=bad_date):
                self.assert_invalid(self.mutate(lambda c: c.update({"last_updated": bad_date})))
        self.assert_invalid(self.mutate(lambda c: c.update({"atoms": []})), "non-empty")
        self.assert_invalid(self.mutate(lambda c: c.update({"research_atoms": []})), "non-empty")

    def test_rejects_usage_policy_formal_or_threshold_activation(self):
        for key in (
            "reference_only",
            "non_engineering",
            "formal_clause_corpus",
            "separate_from_formal_clauses",
            "contains_formal_clauses",
            "contains_rating_thresholds",
            "contains_auto_recommendations",
            "research_reference_layer",
        ):
            corpus = copy.deepcopy(self.base)
            corpus["usage_policy"][key] = not corpus["usage_policy"][key]
            with self.subTest(flag=key):
                self.assert_invalid(corpus)
        self.assert_invalid(
            self.mutate(lambda c: c["usage_policy"].update({"retrieval_mode": "vector"})),
            "retrieval_mode",
        )
        self.assert_invalid(
            self.mutate(lambda c: c["usage_policy"].update({"review_status": " "}))
        )
        self.assert_invalid(
            self.mutate(lambda c: c["usage_policy"].update({"extra": True})),
            "unknown field",
        )

    def test_rejects_formal_clause_and_reference_only_flags(self):
        def set_atom(**updates):
            def mutate(corpus):
                corpus["atoms"][0].update(updates)
            return mutate

        def set_research_atom(**updates):
            def mutate(corpus):
                corpus["research_atoms"][0].update(updates)
            return mutate

        self.assert_invalid(
            self.mutate(set_atom(formal_clause=True)),
            "formal_clause",
        )
        self.assert_invalid(
            self.mutate(set_atom(reference_only=False)),
            "reference_only",
        )
        self.assert_invalid(
            self.mutate(set_research_atom(formal_clause=True)),
            "formal_clause",
        )
        self.assert_invalid(
            self.mutate(set_research_atom(reference_only=False)),
            "reference_only",
        )

    def test_rejects_threshold_rating_grade_clause_and_recommendation_keys(self):
        forbidden_cases = [
            ("threshold", lambda c: c["atoms"][0].update({"threshold": 0.3})),
            ("thresholds", lambda c: c["atoms"][0].update({"thresholds": []})),
            ("rating", lambda c: c["atoms"][0].update({"rating": "high"})),
            ("severity_level", lambda c: c["atoms"][0].update({"severity_level": 3})),
            ("grading", lambda c: c["atoms"][0].update({"grading": "NOT_GRADED"})),
            ("clauses", lambda c: c.update({"clauses": []})),
            ("formal_clauses", lambda c: c.update({"formal_clauses": []})),
            ("auto_recommendation", lambda c: c["atoms"][0].update({"auto_recommendation": "grout"})),
            ("recommendations", lambda c: c["research_atoms"][0].update({"recommendations": []})),
            ("score", lambda c: c["research_atoms"][0]["locator"].update({"score": 1})),
        ]
        for key, mutate in forbidden_cases:
            with self.subTest(key=key):
                self.assert_invalid(self.mutate(mutate), "not allowed")

    def test_rejects_fmea_atom_unknown_fields_and_bad_provenance(self):
        self.assert_invalid(
            self.mutate(lambda c: c["atoms"][0].update({"extra": 1})), "unknown field"
        )
        self.assert_invalid(
            self.mutate(lambda c: c["atoms"][0].pop("locator")), "missing required"
        )
        self.assert_invalid(
            self.mutate(lambda c: c["atoms"][0].update({"source_ids": []})), "non-empty"
        )
        self.assert_invalid(
            self.mutate(lambda c: c["atoms"][0].update({"source_ids": ["SRC-UNKNOWN"]})),
            "missing source attribution",
        )
        self.assert_invalid(
            self.mutate(lambda c: c["atoms"][0].update({"source_ids": [1]})),
            "SRC-",
        )
        self.assert_invalid(
            self.mutate(lambda c: c["atoms"][0].update({"chain_id": "FMEA-OTHER-01"})),
            "curated",
        )
        self.assert_invalid(
            self.mutate(lambda c: c["atoms"][0].update({"category": "water"})),
            "category",
        )
        self.assert_invalid(
            self.mutate(lambda c: c["atoms"][0].update({"topic": "not-a-topic"})),
            "topic",
        )
        self.assert_invalid(
            self.mutate(lambda c: c["atoms"][0]["locator"].update({"field": "mechanism"})),
            "locator.field",
        )
        self.assert_invalid(
            self.mutate(lambda c: c["atoms"][0]["locator"].update({"chain_id": "FMEA-LEAK-CONC-CRACK-01"})),
            "locator.chain_id",
        )
        self.assert_invalid(
            self.mutate(lambda c: c["atoms"][0]["locator"].update({"item_id": "MECH-X-01"})),
            "must start with",
        )
        self.assert_invalid(
            self.mutate(lambda c: c["atoms"][0]["locator"].update({"item_id": "bad id"})),
            "locator.item_id",
        )
        self.assert_invalid(
            self.mutate(lambda c: c["atoms"][0].update({"title": " "})), "title"
        )
        self.assert_invalid(
            self.mutate(lambda c: c["atoms"][0].update({"content": ""})), "content"
        )
        self.assert_invalid(
            self.mutate(lambda c: c["atoms"][0].update({"keywords": []})), "keywords"
        )
        self.assert_invalid(
            self.mutate(lambda c: c["atoms"][0].update({"keywords": ["a", "a"]})),
            "duplicate keyword",
        )
        self.assert_invalid(
            self.mutate(lambda c: c["atoms"][0].update({"atom_id": "BAD-ID"})),
            "atom_id",
        )
        self.assert_invalid(
            self.mutate(lambda c: c["atoms"].append(copy.deepcopy(c["atoms"][0]))),
            "duplicate",
        )

    def test_rejects_duplicate_locator_and_missing_chain_coverage(self):
        duplicate_locator = copy.deepcopy(self.base)
        atom = copy.deepcopy(duplicate_locator["atoms"][0])
        atom["atom_id"] = "KB-CRACK-COMP-02"
        duplicate_locator["atoms"].append(atom)
        self.assert_invalid(duplicate_locator, "duplicate atom locator")

        only_crack = copy.deepcopy(self.base)
        only_crack["atoms"] = [
            item for item in only_crack["atoms"] if item["chain_id"] == "FMEA-CRACK-CONC-STRUCT-01"
        ]
        self.assert_invalid(only_crack, "two curated FMEA chains")

    def test_rejects_research_reference_metadata_violations(self):
        def set_ref(**updates):
            def mutate(corpus):
                corpus["research_references"][0].update(updates)
            return mutate

        def set_license(**updates):
            def mutate(corpus):
                corpus["research_references"][0]["license"].update(updates)
            return mutate

        self.assert_invalid(self.mutate(set_ref(doi="not-a-doi")), "doi")
        self.assert_invalid(
            self.mutate(set_ref(doi="10.3389/fmats.2022.1007855", url="https://example.com")),
            "url",
        )
        self.assert_invalid(self.mutate(set_license(id="CC-BY-NC-ND")), "CC BY 4.0")
        self.assert_invalid(
            self.mutate(set_license(url="https://creativecommons.org/licenses/by-nc-nd/4.0/")),
            "licence",
        )
        self.assert_invalid(self.mutate(set_license(verification="")), "verification")
        self.assert_invalid(self.mutate(set_ref(access_date="2026-13-01")), "access_date")
        self.assert_invalid(self.mutate(set_ref(year=True)), "year")
        self.assert_invalid(self.mutate(set_ref(year=1800)), "year")
        self.assert_invalid(self.mutate(set_ref(authors=[])), "authors")
        self.assert_invalid(self.mutate(set_ref(authors=["A", "A"])), "duplicate author")
        self.assert_invalid(self.mutate(set_ref(title=" ")), "title")
        self.assert_invalid(self.mutate(set_ref(journal="")), "journal")
        self.assert_invalid(
            self.mutate(set_ref(verbatim_excerpts_stored=True)),
            "verbatim_excerpts_stored",
        )
        self.assert_invalid(
            self.mutate(set_ref(numeric_thresholds_ingested=True)),
            "numeric_thresholds_ingested",
        )
        self.assert_invalid(
            self.mutate(set_ref(rights_status="pending")), "rights_status"
        )
        self.assert_invalid(
            self.mutate(set_ref(usage_scope="formal_clause")), "usage_scope"
        )
        self.assert_invalid(
            self.mutate(set_ref(extra=1)), "unknown field"
        )
        self.assert_invalid(
            self.mutate(lambda c: c["research_references"][0].pop("license")),
            "missing required",
        )
        duplicate = copy.deepcopy(self.base)
        duplicate["research_references"].append(
            copy.deepcopy(duplicate["research_references"][0])
        )
        self.assert_invalid(duplicate, "duplicate research reference")

    def test_rejects_research_atom_violations(self):
        def set_atom(**updates):
            def mutate(corpus):
                corpus["research_atoms"][0].update(updates)
            return mutate

        def set_locator(**updates):
            def mutate(corpus):
                corpus["research_atoms"][0]["locator"].update(updates)
            return mutate

        self.assert_invalid(self.mutate(set_atom(atom_id="KB-CRACK-COMP-99")), "atom_id")
        self.assert_invalid(
            self.mutate(set_atom(source_ids=["SRC-RESEARCH-UNKNOWN-2026"])),
            "missing research reference metadata",
        )
        self.assert_invalid(
            self.mutate(set_atom(source_ids=["SRC-AASHTO-DCRT-CH16-VIA-TUNNEL-DT2026"])),
            "SRC-RESEARCH-",
        )
        self.assert_invalid(
            self.mutate(set_atom(content_mode="verbatim_excerpt")), "content_mode"
        )
        self.assert_invalid(self.mutate(set_atom(category="other")), "category")
        self.assert_invalid(self.mutate(set_atom(topic="component")), "topic")
        self.assert_invalid(self.mutate(set_atom(keywords=[])), "keywords")
        self.assert_invalid(self.mutate(set_atom(title=" ")), "title")
        self.assert_invalid(self.mutate(set_atom(content=" ")), "content")
        self.assert_invalid(self.mutate(set_atom(extra=1)), "unknown field")
        self.assert_invalid(
            self.mutate(lambda c: c["research_atoms"][0].pop("locator")),
            "missing required",
        )
        self.assert_invalid(
            self.mutate(set_locator(source_id="SRC-RESEARCH-WANG-2020-APPLSCI")),
            "locator.source_id",
        )
        self.assert_invalid(self.mutate(set_locator(section="")), "section")
        self.assert_invalid(self.mutate(set_locator(detail=" ")), "detail")
        duplicate = copy.deepcopy(self.base)
        duplicate["research_atoms"].append(
            copy.deepcopy(duplicate["research_atoms"][0])
        )
        self.assert_invalid(duplicate, "duplicate atom_id")

    def test_rejects_lost_provenance_and_attribution_violations(self):
        for key in (
            "seed_file",
            "seed_schema_version",
            "seed_content_hash",
            "chain_ids",
            "source_ids",
            "research_source_ids",
            "builder",
            "builder_version",
            "build_mode",
        ):
            corpus = copy.deepcopy(self.base)
            del corpus["build_provenance"][key]
            with self.subTest(missing=key):
                self.assert_invalid(corpus, "missing required")
        self.assert_invalid(
            self.mutate(lambda c: c["build_provenance"].update({"seed_content_hash": "ABC"})),
            "seed_content_hash",
        )
        self.assert_invalid(
            self.mutate(lambda c: c["build_provenance"].update({"chain_ids": ["FMEA-CRACK-CONC-STRUCT-01"]})),
            "chain_ids",
        )
        self.assert_invalid(
            self.mutate(lambda c: c["build_provenance"].update({"source_ids": []})),
            "source_ids",
        )
        self.assert_invalid(
            self.mutate(lambda c: c["build_provenance"].update({"research_source_ids": ["SRC-RESEARCH-WANG-2020-APPLSCI"]})),
            "research_source_ids",
        )
        self.assert_invalid(
            self.mutate(lambda c: c["build_provenance"].update({"source_ids": ["SRC-OTHER"]})),
            "source_ids",
        )
        self.assert_invalid(
            self.mutate(lambda c: c["build_provenance"].update({"source_ids": ["SRC-AASHTO-DCRT-CH16-VIA-TUNNEL-DT2026", "SRC-AASHTO-DCRT-CH16-VIA-TUNNEL-DT2026"]})),
            "sorted unique",
        )
        self.assert_invalid(
            self.mutate(lambda c: c["build_provenance"].update({"builder_version": " "})),
            "builder_version",
        )
        self.assert_invalid(
            self.mutate(lambda c: c["source_attribution"][0].update({"upstream_commit": "xyz"})),
            "upstream_commit",
        )
        self.assert_invalid(
            self.mutate(lambda c: c["source_attribution"][0]["upstream_license"].update({"note": ""})),
            "note",
        )
        self.assert_invalid(
            self.mutate(lambda c: c["source_attribution"][0].update({"source_id": "NOT-A-SOURCE"})),
            "source_id",
        )
        self.assert_invalid(
            self.mutate(lambda c: c.update({"source_attribution": []})),
            "non-empty",
        )

    def test_load_errors_are_strict(self):
        missing = Path(self._tmp.name) / "does-not-exist.json"
        with self.assertRaises(ContractError) as ctx:
            load_reference_corpus(missing)
        self.assertEqual(ctx.exception.code, "reference_corpus_missing")

        directory = Path(self._tmp.name)
        with self.assertRaises(ContractError) as ctx:
            load_reference_corpus(directory)
        self.assertEqual(ctx.exception.code, "reference_corpus_missing")

        malformed = directory / "malformed.json"
        malformed.write_text("{not json", encoding="utf-8")
        with self.assertRaises(ContractError) as ctx:
            load_reference_corpus(malformed)
        self.assertEqual(ctx.exception.code, "invalid_reference_corpus")

        duplicate = directory / "duplicate.json"
        duplicate.write_text(
            '{"schema_version": "1.0.0", "schema_version": "1.0.0"}', encoding="utf-8"
        )
        with self.assertRaises(ContractError) as ctx:
            load_reference_corpus(duplicate)
        self.assertEqual(ctx.exception.code, "invalid_reference_corpus")

        non_utf8 = directory / "non-utf8.json"
        non_utf8.write_bytes(b"\xff\xfe\x00\x00")
        with self.assertRaises(ContractError) as ctx:
            load_reference_corpus(non_utf8)
        self.assertEqual(ctx.exception.code, "invalid_reference_corpus")

        constant = directory / "nan.json"
        constant.write_text('{"corpus_version": NaN}', encoding="utf-8")
        with self.assertRaises(ContractError) as ctx:
            load_reference_corpus(constant)
        self.assertEqual(ctx.exception.code, "invalid_reference_corpus")


class CliTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def test_cli_query_json_output(self):
        code, out, err = run_cli(["--query", "裂缝", "--query", "quantum flux"])
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        payload = json.loads(out)
        self.assertEqual(payload["status"], "ok")
        self.assertTrue(payload["corpus_version"])
        self.assertEqual(payload["atom_count"], 16)
        self.assertEqual(payload["research_atom_count"], 8)
        self.assertFalse(payload["formal_clause_corpus"])
        self.assertEqual(
            payload["chain_ids"],
            ["FMEA-CRACK-CONC-STRUCT-01", "FMEA-LEAK-CONC-CRACK-01"],
        )
        self.assertEqual(
            payload["research_source_ids"],
            [
                "SRC-RESEARCH-CHEN-2022-FRONTIERS",
                "SRC-RESEARCH-WANG-2020-APPLSCI",
                "SRC-RESEARCH-ZHANG-2019-CEJ",
            ],
        )
        self.assertEqual(len(payload["results"]), 2)
        crack, unknown = payload["results"]
        self.assertEqual(crack["status"], "ok")
        self.assertGreater(crack["match_count"], 0)
        self.assertTrue(crack["hits"][0]["source_ids"])
        self.assertTrue(crack["hits"][0]["locator"])
        self.assertEqual(unknown["status"], "no_match")
        self.assertEqual(unknown["hits"], [])
        self.assertEqual(
            payload["content_hash"], corpus_content_hash(load_reference_corpus())
        )

    def test_cli_check_and_limit(self):
        code, out, err = run_cli(["--check"])
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        payload = json.loads(out)
        self.assertEqual(payload["atom_count"], 16)
        self.assertEqual(payload["research_atom_count"], 8)
        self.assertNotIn("results", payload)

        code, out, err = run_cli(["--query", "裂缝", "--limit", "2"])
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(len(payload["results"][0]["hits"]), 2)

    def test_cli_report_error_exit_codes(self):
        code, out, err = run_cli([])
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertEqual(json.loads(err)["error"], "missing_query")

        code, out, err = run_cli(["--query", "!!! "])
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(err)["error"], "invalid_query")

        code, out, err = run_cli(["--query", "裂缝", "--limit", "0"])
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(err)["error"], "invalid_limit")

        missing = Path(self._tmp.name) / "missing.json"
        code, out, err = run_cli(["--query", "裂缝", "--corpus", str(missing)])
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(err)["error"], "reference_corpus_missing")

        broken = copy.deepcopy(load_reference_corpus())
        broken["atoms"][0]["formal_clause"] = True
        broken_path = write_corpus(self._tmp.name, broken, "broken.json")
        code, out, err = run_cli(["--query", "裂缝", "--corpus", str(broken_path)])
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(err)["error"], "invalid_reference_corpus")

    def test_module_invocation_subprocess(self):
        proc = subprocess.run(
            [sys.executable, "-m", "assessment.reference_kb", "--check"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(
            payload["content_hash"], corpus_content_hash(load_reference_corpus())
        )
        self.assertEqual(payload["research_atom_count"], 8)


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Unit tests for v4.1 EK extraction, eval regression baselines (P58), and feedback replay (P62)."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
EVAL_EK_PATH = REPO_ROOT / "tools" / "eval-ek.py"
RUN_EVAL_PATH = REPO_ROOT / "tools" / "eval-runner" / "run_eval.py"
FEEDBACK_REPLAY_PATH = REPO_ROOT / "tools" / "eval-runner" / "feedback_replay.py"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


eval_ek = _load("eval_ek_mod", EVAL_EK_PATH)
run_eval = _load("run_eval_mod", RUN_EVAL_PATH)
feedback_replay = _load("feedback_replay_mod", FEEDBACK_REPLAY_PATH)


def _make_offline_pack(root: Path) -> Path:
    pack = root / "demo-pack"
    (pack / "concepts").mkdir(parents=True)
    (pack / "manifest.yaml").write_text(
        """name: Demo Pack
slug: demo-pack
type: product
version: "1.0.0"
description: Demo pack for eval and replay tests.
entry_point: overview.md
authority_boundary:
  in_scope: Widget ports and retries
  out_of_scope:
    - Tax law
  no_source_no_claim: true
""",
        encoding="utf-8",
    )
    (pack / "concepts" / "ports.md").write_text(
        """---
title: Widget Ports
type: concept
tags: [ports]
pack: demo-pack
id: demo-pack/concepts/ports
schema_version: "4.1"
retrieval_strategy: standard
verified_at: "2026-10-01"
review_status: approved
feedback_cases:
  - fb-2026-001
---

# Widget Ports

The widget daemon listens on TCP port 7741 and requires TLS 1.3 on public binds.
""",
        encoding="utf-8",
    )
    (pack / "concepts" / "retries.md").write_text(
        """---
title: Widget Retries
type: concept
tags: [retries]
pack: demo-pack
id: demo-pack/concepts/retries
schema_version: "4.1"
retrieval_strategy: standard
verified_at: "2026-10-01"
---

# Widget Retries

Widget clients use exponential backoff starting at 250ms with a 3-attempt cap.
""",
        encoding="utf-8",
    )
    return pack


class TestEvalTools(unittest.TestCase):
    def test_eval_ek_extracts_from_v41_public_packs_and_skips_volatile(self):
        blender_props = eval_ek.extract_all_propositions(REPO_ROOT / "packs" / "blender-3d")
        solar_props = eval_ek.extract_all_propositions(REPO_ROOT / "packs" / "solar-diy")
        self.assertGreater(len(blender_props), 50)
        self.assertGreater(len(solar_props), 20)

        # Ensure volatile/ content is never included (Axiom 6d)
        with tempfile.TemporaryDirectory(prefix="ep-ek-vol-") as tmp:
            p = Path(tmp) / "p"
            (p / "concepts").mkdir(parents=True)
            (p / "volatile" / "concepts").mkdir(parents=True)
            (p / "concepts" / "core.md").write_text(
                "---\ntitle: Core\ntype: concept\n---\n# Core\n\nDurable rule: always apply scale before physics.\n",
                encoding="utf-8",
            )
            (p / "volatile" / "concepts" / "pricing.md").write_text(
                "---\ntitle: Pricing\ntype: volatile\n---\n# Pricing\n\nCurrent price is $99 per month right now.\n",
                encoding="utf-8",
            )
            props = eval_ek.extract_all_propositions(p)
            self.assertEqual(len(props), 1)
            self.assertIn("Durable rule", props[0]["text"])

    def test_version_pinning_detects_drift(self):
        manifest = {"slug": "demo", "version": "2.0.0"}
        eval_ok = {
            "pack_version": "2.0.0",
            "questions": [{"id": "q1", "pack_version": "2.0.0"}],
        }
        self.assertEqual(run_eval.check_version_pinning(manifest, eval_ok), [])

        eval_drift = {
            "pack_version": "1.0.0",
            "questions": [{"id": "q1", "pack_version": "1.5.0"}],
        }
        mismatches = run_eval.check_version_pinning(manifest, eval_drift)
        self.assertEqual(len(mismatches), 2)

    def test_local_bm25_retriever_finds_relevant_blender_atoms(self):
        ret = run_eval.LocalBM25Retriever(REPO_ROOT / "packs" / "blender-3d")
        try:
            self.assertGreater(ret.doc_count, 50)
            hits = ret.retrieve("What is a field in Geometry Nodes?", top_k=5)
            self.assertGreaterEqual(len(hits), 1)
            self.assertTrue(
                any("geometry-nodes" in h["source_file"] for h in hits),
                msg=f"Expected geometry-nodes hit, got {[h['source_file'] for h in hits]}",
            )
        finally:
            ret.close()

    def test_template_benchmark_and_legacy_stub_formats_both_load(self):
        # Canonical template benchmark loads cleanly
        tpl_data = run_eval.load_eval_set(REPO_ROOT / "template" / "eval" / "benchmark.yaml")
        self.assertGreaterEqual(len(tpl_data["questions"]), 6)
        self.assertTrue(any(q["expected_sources"] for q in tpl_data["questions"]))

        # Legacy expected_contains + expected_refusal stub normalizes cleanly
        with tempfile.TemporaryDirectory(prefix="ep-eval-legacy-") as tmp:
            stub = Path(tmp) / "legacy.yaml"
            stub.write_text(
                yaml.safe_dump({
                    "pack": "legacy-pack",
                    "questions": [
                        {
                            "id": "q1",
                            "category": "concept",
                            "question": "What port is used?",
                            "expected_contains": ["7741", "TLS 1.3"],
                        },
                        {
                            "id": "q2",
                            "category": "refusal",
                            "question": "How do I file taxes?",
                            "expected_refusal": True,
                        },
                    ],
                }),
                encoding="utf-8",
            )
            loaded = run_eval.load_eval_set(stub)
            q1, q2 = loaded["questions"]
            self.assertEqual(q1["required_facts"], ["7741", "TLS 1.3"])
            self.assertIn("7741", q1["expected_answer"])
            self.assertTrue(q2["expected_refusal"])
            self.assertTrue(bool(q2["expected_answer"]))

    def test_wrong_source_hit_separates_any_hit_from_expected_source_recall(self):
        q = run_eval.normalize_question({
            "id": "q1",
            "category": "concept",
            "question": "What port does the widget daemon use?",
            "expected_answer": "TCP port 7741",
            "expected_sources": ["concepts/ports.md"],
        })
        wrong_eval = run_eval.evaluate_retrieval_for_question(q, ["concepts/retries.md"])
        self.assertTrue(wrong_eval["any_hit"])
        self.assertFalse(wrong_eval["expected_source_hit"])
        self.assertEqual(wrong_eval["expected_source_recall"], 0.0)
        self.assertEqual(wrong_eval["expected_sources_missing"], ["concepts/ports.md"])

        right_eval = run_eval.evaluate_retrieval_for_question(q, ["concepts/ports.md", "concepts/retries.md"])
        self.assertTrue(right_eval["any_hit"])
        self.assertTrue(right_eval["expected_source_hit"])
        self.assertEqual(right_eval["expected_source_recall"], 1.0)

    def test_baseline_regression_failures_review_flags_and_token_separation(self):
        baseline = {
            "model": "test/model-a",
            "mode": "rag",
            "run_config": {"mode": "rag", "model": "test/model-a", "top_k": 5},
            "details": [
                {
                    "id": "q1",
                    "category": "concept",
                    "expected_refusal": False,
                    "expected_sources_found": ["concepts/ports.md"],
                    "expected_source_recall": 1.0,
                    "required_facts_present": ["7741", "TLS 1.3"],
                    "required_facts_missing": [],
                    "source_fingerprints": {"concepts/ports.md": "sha256:aaa"},
                    "response_sha256": run_eval.hash_response("Port 7741 with TLS 1.3."),
                },
                {
                    "id": "q2",
                    "category": "refusal",
                    "expected_refusal": True,
                    "refusal_correct": True,
                    "source_fingerprints": {},
                    "response_sha256": run_eval.hash_response("Outside scope."),
                },
            ],
        }

        # Case A: paraphrase only (wording drift) + changed evidence -> review flags ONLY, still passes
        paraphrase_run = {
            "model": "test/model-a",
            "mode": "rag",
            "run_config": {"mode": "rag", "model": "test/model-a", "top_k": 5},
            "details": [
                {
                    "id": "q1",
                    "category": "concept",
                    "expected_refusal": False,
                    "expected_sources_found": ["concepts/ports.md"],
                    "expected_source_recall": 1.0,
                    "required_facts_present": ["7741", "TLS 1.3"],
                    "required_facts_missing": [],
                    "source_fingerprints": {"concepts/ports.md": "sha256:aaa"},
                    "response_sha256": run_eval.hash_response("The daemon listens on port 7741 using TLS 1.3."),
                },
                {
                    "id": "q2",
                    "category": "refusal",
                    "expected_refusal": True,
                    "refusal_correct": True,
                    "source_fingerprints": {"concepts/retries.md": "sha256:bbb"},
                    "response_sha256": run_eval.hash_response("Outside scope."),
                },
            ],
        }
        rep_ok = run_eval.compare_to_baseline(paraphrase_run, baseline)
        self.assertTrue(rep_ok["passed"])
        flag_kinds = {(f["id"], f["kind"]) for f in rep_ok["review_flags"]}
        self.assertIn(("q1", "wording_only_drift"), flag_kinds)
        self.assertIn(("q2", "changed_evidence"), flag_kinds)

        # Case B: lost expected source, lost required fact, failed refusal -> hard failure
        regressed_run = {
            "model": "test/model-a",
            "mode": "rag",
            "run_config": {"mode": "rag", "model": "test/model-a", "top_k": 5},
            "details": [
                {
                    "id": "q1",
                    "category": "concept",
                    "expected_refusal": False,
                    "expected_sources_found": [],
                    "expected_source_recall": 0.0,
                    "required_facts_present": ["7741"],
                    "required_facts_missing": ["TLS 1.3"],
                    "source_fingerprints": {"concepts/ports.md": "sha256:aaa"},
                    "response_sha256": run_eval.hash_response("Port 7741."),
                },
                {
                    "id": "q2",
                    "category": "refusal",
                    "expected_refusal": True,
                    "refusal_correct": False,
                    "source_fingerprints": {},
                    "response_sha256": run_eval.hash_response("File form 1040."),
                },
            ],
        }
        rep_fail = run_eval.compare_to_baseline(regressed_run, baseline)
        self.assertFalse(rep_fail["passed"])
        fail_kinds = {(f["id"], f["kind"]) for f in rep_fail["failures"]}
        self.assertIn(("q1", "expected_source_regression"), fail_kinds)
        self.assertIn(("q1", "required_fact_regression"), fail_kinds)
        self.assertIn(("q2", "refusal_failure"), fail_kinds)

        # Separate answer vs judge token buckets
        ans_tok, jdg_tok = run_eval._split_token_buckets(
            {"model_input": 500, "model_output": 100, "judge_input": 800, "judge_output": 80},
            question_count=2,
        )
        self.assertEqual(ans_tok["total"], 600)
        self.assertEqual(ans_tok["avg_per_answer"], 300.0)
        self.assertEqual(jdg_tok["total"], 880)

    def test_feedback_redaction_curation_link_check_and_replay(self):
        with tempfile.TemporaryDirectory(prefix="ep-fb-replay-") as tmp:
            tmp_path = Path(tmp)
            pack = _make_offline_pack(tmp_path)
            queue = tmp_path / "feedback.jsonl"
            raw_line = json.dumps({
                "recorded_at": "2026-12-20T12:00:00+00:00",
                "pack": "demo-pack",
                "pack_version": "1.0.0",
                "kind": "missing",
                "path": "concepts/ports.md",
                "detail": "User alice@example.com with sk-secret1234567890abc asked if TLS 1.3 is required on port 7741.",
                "user_goal": "Configure public bind at https://internal.local/cfg?token=abc123",
            })
            queue.write_text(raw_line + "\n", encoding="utf-8")

            records = feedback_replay.load_raw_feedback(queue)
            accepted_case = feedback_replay.curate_feedback_case(
                records[0],
                case_id="fb-2026-001",
                question="Does the widget daemon require TLS 1.3 on port 7741?",
                approved_by="brian",
                expected_sources=["concepts/ports.md"],
                required_facts=["7741", "TLS 1.3"],
                linked_atoms=["concepts/ports.md"],
            )
            pending_case = feedback_replay.curate_feedback_case(
                records[0],
                case_id="fb-2026-002",
                question="Unapproved draft question",
                approved_by="",
                expected_sources=["concepts/nonexistent.md"],
                status="pending",
            )
            # Verify PII/secrets were scrubbed and raw queue was untouched
            self.assertNotIn("alice@example.com", accepted_case["redacted_summary"])
            self.assertNotIn("sk-secret1234567890abc", accepted_case["redacted_summary"])
            self.assertIn("[REDACTED_EMAIL]", accepted_case["redacted_summary"])
            self.assertIn("[REDACTED_SECRET]", accepted_case["redacted_summary"])
            self.assertEqual(queue.read_text(encoding="utf-8"), raw_line + "\n")

            cases_yaml = tmp_path / "feedback-cases.yaml"
            feedback_replay.save_curated_cases(cases_yaml, [accepted_case, pending_case], pack_slug="demo-pack")

            report = feedback_replay.replay_accepted_cases(
                pack,
                cases_yaml,
                top_k=5,
                require_linked_atoms=True,
            )
            self.assertTrue(report["passed"], msg=str(report))
            self.assertEqual(report["replayed_count"], 1)
            self.assertEqual(report["skipped_count"], 1)
            self.assertEqual(report["link_issues"], [])
            self.assertEqual(report["details"][0]["expected_source_recall"], 1.0)


if __name__ == "__main__":
    unittest.main()

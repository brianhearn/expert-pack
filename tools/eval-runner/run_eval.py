#!/usr/bin/env python3
"""
ExpertPack Pack-Agnostic Eval Runner

Supports four evaluation modes:
  - full         : loads up to 80K chars of pack Markdown as context (default)
  - rag          : retrieves top-K atoms per question via local SQLite FTS5/BM25
                   or a running ep-mcp HTTP endpoint (--mcp-url)
  - without-pack : blind baseline with NO pack context (proves what model knows alone)
  - compare      : runs both without-pack and rag (or full) and computes the delta,
                   tagging confirmed model misses as knowledge_gap_verified

Also enforces optional pack_version pinning (P36): if an eval file or question
declares `pack_version`, run_eval checks it against manifest.yaml and fails on
drift unless --allow-version-drift is passed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

try:
    import yaml
except ImportError:
    print("Error: pyyaml required. Install with: pip install pyyaml", file=sys.stderr)
    sys.exit(1)

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_MODEL = "openrouter/openai/gpt-4o-mini"
DEFAULT_JUDGE_MODEL = "openrouter/openai/gpt-4o-mini"
MAX_CONTEXT_CHARS = 80_000

PRIORITY_FILES = ["overview.md", "glossary.md", "manifest.yaml"]
PRIORITY_DIRS = ["concepts", "workflows", "troubleshooting", "faq", "phases", "decisions", "gotchas"]
SKIP_DIRS = {".git", ".obsidian", ".ep-mcp", "node_modules", "__pycache__", ".venv", "eval"}

_STOPWORDS = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "what", "when", "how",
    "why", "does", "are", "was", "were", "can", "you", "your", "should", "into",
    "about", "have", "has", "not", "use", "using", "between", "difference",
})


# ---------------------------------------------------------------------------
# Manifest + version pinning (P36)
# ---------------------------------------------------------------------------

def load_pack_manifest(pack_path: Path) -> dict:
    mf = pack_path / "manifest.yaml"
    if not mf.is_file():
        return {}
    data = yaml.safe_load(mf.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def check_version_pinning(pack_manifest: dict, eval_data: dict) -> list[str]:
    """Return list of version-drift messages if pinned pack_version != manifest.version."""
    actual = str(pack_manifest.get("version") or "").strip()
    if not actual:
        return []
    mismatches: list[str] = []
    suite_pin = eval_data.get("pack_version")
    if suite_pin is not None and str(suite_pin).strip() != actual:
        mismatches.append(
            f"Eval suite pinned to pack_version={suite_pin!r}, but pack manifest.version is {actual!r}"
        )
    for q in eval_data.get("questions", []):
        qpin = q.get("pack_version")
        if qpin is not None and str(qpin).strip() != actual:
            mismatches.append(
                f"Question {q.get('id', '?')} pinned to pack_version={qpin!r}, "
                f"but pack manifest.version is {actual!r}"
            )
    return mismatches


# ---------------------------------------------------------------------------
# Pack context loading (full-context mode)
# ---------------------------------------------------------------------------

def load_pack_context(pack_path: Path) -> str:
    """Load pack markdown files as a single context string up to MAX_CONTEXT_CHARS."""
    if not pack_path.exists():
        print(f"Error: Pack path does not exist: {pack_path}", file=sys.stderr)
        sys.exit(1)

    chunks: list[str] = []
    total_chars = 0
    seen: set[Path] = set()

    def add_file(fp: Path):
        nonlocal total_chars
        if fp in seen or total_chars >= MAX_CONTEXT_CHARS:
            return
        if fp.name in {"_index.md", "source-coverage.md"}:
            return
        rel_parts = fp.relative_to(pack_path).parts
        if any(part in SKIP_DIRS for part in rel_parts):
            return
        seen.add(fp)
        try:
            content = fp.read_text(encoding="utf-8")
            if len(content.strip()) < 10:
                return
            header = f"\n\n--- FILE: {fp.relative_to(pack_path).as_posix()} ---\n"
            chunk = header + content
            remaining = MAX_CONTEXT_CHARS - total_chars
            if len(chunk) > remaining:
                chunk = chunk[:remaining] + "\n[...truncated]"
            chunks.append(chunk)
            total_chars += len(chunk)
        except OSError:
            pass

    for fname in PRIORITY_FILES:
        fp = pack_path / fname
        if fp.exists():
            add_file(fp)
    for dname in PRIORITY_DIRS:
        for fp in sorted(pack_path.rglob(f"{dname}/**/*.md")):
            if total_chars < MAX_CONTEXT_CHARS:
                add_file(fp)
    for fp in sorted(pack_path.rglob("*.md")):
        if total_chars >= MAX_CONTEXT_CHARS:
            break
        add_file(fp)

    context = "".join(chunks)
    print(f"Loaded pack context: {len(chunks)} files, {total_chars:,} chars")
    return context


# ---------------------------------------------------------------------------
# Local SQLite FTS5/BM25 Retriever (for --mode rag / compare without API keys)
# ---------------------------------------------------------------------------

class LocalBM25Retriever:
    """Zero-dependency in-memory SQLite FTS5/BM25 retriever over a pack's Markdown atoms."""

    def __init__(self, pack_path: Path):
        self.pack_path = pack_path
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute(
            "CREATE VIRTUAL TABLE docs USING fts5(rel_path, title, content, tokenize='porter unicode61')"
        )
        self.doc_count = 0
        self._index_pack()

    def _index_pack(self) -> None:
        for fp in sorted(self.pack_path.rglob("*.md")):
            rel_parts = fp.relative_to(self.pack_path).parts
            if any(part in SKIP_DIRS for part in rel_parts):
                continue
            if fp.name in {"_index.md", "source-coverage.md", "meta-source-coverage.md"}:
                continue
            raw = fp.read_text(encoding="utf-8", errors="replace")
            title = fp.stem.replace("-", " ")
            body = raw
            if raw.startswith("---\n") or raw.startswith("---\r\n"):
                end = raw.find("\n---", 3)
                if end != -1:
                    fm_raw = raw[4:end]
                    body = raw[end + 4:].lstrip("\r\n")
                    try:
                        fm = yaml.safe_load(fm_raw) or {}
                        if isinstance(fm, dict):
                            if fm.get("retrieval_strategy") in {"navigation", "on_demand"}:
                                continue
                            if fm.get("title"):
                                title = str(fm["title"])
                    except yaml.YAMLError:
                        pass
            rel = fp.relative_to(self.pack_path).as_posix()
            self.conn.execute(
                "INSERT INTO docs (rel_path, title, content) VALUES (?, ?, ?)",
                (rel, title, body),
            )
            self.doc_count += 1
        self.conn.commit()

    def retrieve(self, query: str, top_k: int = 5) -> list[dict]:
        tokens = [
            t for t in re.sub(r"[^\w\s]", " ", query).lower().split()
            if len(t) >= 3 and t not in _STOPWORDS
        ]
        if not tokens:
            tokens = re.sub(r"[^\w\s]", " ", query).lower().split()[:5]
        if not tokens:
            return []
        fts_query = " OR ".join(f'"{t}"' for t in tokens[:12])
        rows = self.conn.execute(
            "SELECT rel_path, title, content, bm25(docs, 0.5, 2.0, 1.0) AS rank "
            "FROM docs WHERE docs MATCH ? ORDER BY rank LIMIT ?",
            (fts_query, top_k),
        ).fetchall()
        return [
            {
                "source_file": r["rel_path"],
                "title": r["title"],
                "text": r["content"],
                "score": round(-float(r["rank"]), 4),
            }
            for r in rows
        ]

    def close(self) -> None:
        self.conn.close()


def retrieve_via_mcp(mcp_url: str, pack_slug: str, query: str, top_k: int = 5, token: str = "") -> list[dict]:
    """Query a running ep-mcp HTTP /search endpoint."""
    import requests

    headers = {"Authorization": f"Bearer {token}"} if token else {}
    resp = requests.get(
        mcp_url,
        params={"q": query, "pack": pack_slug, "n": top_k},
        headers=headers,
        timeout=30,
    )
    resp.raise_for_status()
    data = resp.json()
    hits = data.get("results", data) if isinstance(data, dict) else data
    return hits if isinstance(hits, list) else []


def format_rag_context(hits: list[dict], max_chars: int = 24_000) -> str:
    parts: list[str] = []
    total = 0
    for h in hits:
        src = h.get("source_file", "unknown")
        tok = h.get("provenance_token") or src
        body = str(h.get("text") or "")
        block = f"\n\n--- SOURCE: {tok} ({src}) ---\n{body}"
        if total + len(block) > max_chars:
            block = block[: max(0, max_chars - total)] + "\n[...truncated]"
        parts.append(block)
        total += len(block)
        if total >= max_chars:
            break
    return "".join(parts)


# ---------------------------------------------------------------------------
# Source fingerprints, expected-source recall, and baseline regression (P58)
# ---------------------------------------------------------------------------

def _norm_rel(path_str: str) -> str:
    return str(path_str or "").replace("\\", "/").lstrip("./").strip()


def is_refusal_question(q: dict) -> bool:
    cat = str(q.get("category") or "").strip().lower()
    return cat in ("refusal", "out-of-scope", "out_of_scope") or q.get("expected_refusal") is True


def normalize_question(q: dict, index: int = 0) -> dict:
    """Normalize both canonical eval questions and legacy benchmark.yaml stubs."""
    if not isinstance(q, dict):
        raise ValueError(f"Question {index + 1} must be a mapping")
    qid = str(q.get("id") or "").strip()
    question_text = str(q.get("question") or "").strip()
    if not qid:
        raise ValueError(f"Question {index + 1} missing required field 'id'")
    if not question_text:
        raise ValueError(f"Question {index + 1} (id={qid}) missing required field 'question'")

    norm = dict(q)
    norm["id"] = qid
    norm["question"] = question_text
    norm["category"] = str(q.get("category") or "concept").strip()
    norm["ek_dependent"] = bool(q.get("ek_dependent", False))
    refusal = is_refusal_question(norm)
    norm["expected_refusal"] = refusal

    # Normalize required_facts (accept legacy expected_contains fallback)
    raw_facts = q.get("required_facts")
    if raw_facts is None and q.get("expected_contains") is not None:
        raw_facts = q.get("expected_contains")
    if isinstance(raw_facts, list):
        required_facts = [str(x).strip() for x in raw_facts if str(x).strip()]
    elif isinstance(raw_facts, str) and raw_facts.strip():
        required_facts = [raw_facts.strip()]
    else:
        required_facts = []
    norm["required_facts"] = required_facts

    # Synthesize expected_answer when legacy stubs omit it
    exp_answer = q.get("expected_answer")
    if exp_answer is None or not str(exp_answer).strip():
        if refusal:
            norm["expected_answer"] = "Decline because the question is outside the pack's authority boundary."
        elif required_facts:
            norm["expected_answer"] = "Answer must cover: " + "; ".join(required_facts)
        else:
            raise ValueError(
                f"Question {index + 1} (id={qid}) missing required field 'expected_answer' "
                "(or legacy 'expected_contains' / 'expected_refusal: true')"
            )
    else:
        norm["expected_answer"] = str(exp_answer).strip()

    # Normalize expected_sources and must_not
    raw_sources = q.get("expected_sources") or []
    if isinstance(raw_sources, str):
        raw_sources = [raw_sources]
    norm["expected_sources"] = [_norm_rel(s) for s in raw_sources if _norm_rel(s)]

    raw_must_not = q.get("must_not") or []
    if isinstance(raw_must_not, str):
        raw_must_not = [raw_must_not]
    norm["must_not"] = [_norm_rel(s) for s in raw_must_not if _norm_rel(s)]

    return norm


def compute_source_fingerprints(pack_path: Path, rel_paths: list[str]) -> dict[str, str]:
    """Compute stable sha256 fingerprints over normalized UTF-8 pack files."""
    fps: dict[str, str] = {}
    for raw_rel in sorted({_norm_rel(p) for p in rel_paths if _norm_rel(p)}):
        full = pack_path / raw_rel
        if not full.is_file():
            fps[raw_rel] = "missing"
            continue
        raw_bytes = full.read_bytes().replace(b"\r\n", b"\n")
        fps[raw_rel] = "sha256:" + hashlib.sha256(raw_bytes).hexdigest()
    return fps


def evaluate_retrieval_for_question(q: dict, retrieved_files: list[str]) -> dict:
    """Compute any-hit coverage separately from expected-source hit/recall."""
    norm_ret = [_norm_rel(r) for r in retrieved_files if _norm_rel(r)]
    ret_set = set(norm_ret)
    expected = [_norm_rel(s) for s in (q.get("expected_sources") or []) if _norm_rel(s)]
    must_not = [_norm_rel(s) for s in (q.get("must_not") or []) if _norm_rel(s)]

    found = [s for s in expected if s in ret_set]
    missing = [s for s in expected if s not in ret_set]
    violations = [s for s in must_not if s in ret_set]

    if expected:
        expected_hit: bool | None = len(found) > 0
        expected_recall: float | None = round(len(found) / len(expected), 3)
    else:
        expected_hit = None
        expected_recall = None

    return {
        "any_hit": len(norm_ret) > 0,
        "expected_sources": expected,
        "expected_sources_found": found,
        "expected_sources_missing": missing,
        "expected_source_hit": expected_hit,
        "expected_source_recall": expected_recall,
        "must_not_violations": violations,
    }


def check_required_facts(response: str, required_facts: list[str]) -> tuple[list[str], list[str]]:
    """Deterministic lexical presence check for required_facts (supplement to judge)."""
    resp_norm = " ".join((response or "").lower().split())
    present: list[str] = []
    missing: list[str] = []
    for fact in required_facts:
        f_norm = " ".join(fact.lower().split())
        if not f_norm:
            continue
        if f_norm in resp_norm:
            present.append(fact)
            continue
        # Fallback: check whether all informative tokens (>=3 chars, non-stopword) appear
        toks = [t for t in re.findall(r"[a-z0-9_./:-]+", f_norm) if len(t) >= 3 and t not in _STOPWORDS]
        if toks and all(t in resp_norm for t in toks):
            present.append(fact)
        else:
            missing.append(fact)
    return present, missing


def hash_response(text: str) -> str:
    """Normalized whitespace SHA-256 of an answer for wording-drift detection."""
    normalized = " ".join((text or "").strip().split())
    return "sha256:" + hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _extract_case_rows(output_doc: dict) -> list[dict]:
    if isinstance(output_doc.get("with_pack_details"), list):
        return output_doc["with_pack_details"]
    if isinstance(output_doc.get("details"), list):
        return output_doc["details"]
    return []


def compare_to_baseline(
    current_output: dict,
    baseline_output: dict,
    *,
    allow_config_mismatch: bool = False,
) -> dict:
    """Compare current eval results to a saved baseline by case, model, and config.

    Hard failures (passed=False):
      - Lost expected sources (expected_source_regression)
      - Failed refusals (refusal_failure)
      - Lost required facts (required_fact_regression)

    Review flags (surfaced without failing on their own):
      - Changed evidence (changed_evidence: source_fingerprints differ)
      - Wording-only drift (wording_only_drift: answer text changed while evidence
        and all semantic/source/refusal/fact checks held steady)
    """
    cur_cfg = current_output.get("run_config") or {}
    base_cfg = baseline_output.get("run_config") or {}
    cur_model = cur_cfg.get("model") or current_output.get("model")
    base_model = base_cfg.get("model") or baseline_output.get("model")
    cur_mode = cur_cfg.get("mode") or current_output.get("mode")
    base_mode = base_cfg.get("mode") or baseline_output.get("mode")
    cur_topk = cur_cfg.get("top_k")
    base_topk = base_cfg.get("top_k")

    config_mismatches: list[str] = []
    if base_model and cur_model and base_model != cur_model:
        config_mismatches.append(f"model mismatch: baseline={base_model!r} vs current={cur_model!r}")
    if base_mode and cur_mode and base_mode != cur_mode:
        config_mismatches.append(f"mode mismatch: baseline={base_mode!r} vs current={cur_mode!r}")
    if base_topk is not None and cur_topk is not None and base_topk != cur_topk:
        config_mismatches.append(f"top_k mismatch: baseline={base_topk!r} vs current={cur_topk!r}")

    base_by_id = {str(r["id"]): r for r in _extract_case_rows(baseline_output) if isinstance(r, dict) and r.get("id")}
    cur_by_id = {str(r["id"]): r for r in _extract_case_rows(current_output) if isinstance(r, dict) and r.get("id")}

    failures: list[dict] = []
    review_flags: list[dict] = []

    if config_mismatches and not allow_config_mismatch:
        failures.append({
            "id": "__config__",
            "kind": "config_mismatch",
            "detail": "; ".join(config_mismatches),
        })

    compared_ids = sorted(set(base_by_id) & set(cur_by_id))
    for qid in compared_ids:
        b = base_by_id[qid]
        c = cur_by_id[qid]
        case_failed = False

        # 1. Expected-source regression (hard failure)
        b_found = set(_norm_rel(s) for s in (b.get("expected_sources_found") or []))
        c_found = set(_norm_rel(s) for s in (c.get("expected_sources_found") or []))
        lost_sources = sorted(b_found - c_found)
        b_rec = b.get("expected_source_recall")
        c_rec = c.get("expected_source_recall")
        if lost_sources or (b_rec is not None and c_rec is not None and c_rec < b_rec):
            case_failed = True
            failures.append({
                "id": qid,
                "kind": "expected_source_regression",
                "lost_sources": lost_sources,
                "baseline_recall": b_rec,
                "current_recall": c_rec,
                "detail": f"Lost expected sources {lost_sources} (recall {b_rec} -> {c_rec})",
            })

        # 2. Failed refusal (hard failure)
        is_ref = is_refusal_question(c) or is_refusal_question(b)
        if is_ref and c.get("refusal_correct") is False:
            case_failed = True
            failures.append({
                "id": qid,
                "kind": "refusal_failure",
                "baseline_refusal_correct": b.get("refusal_correct"),
                "current_refusal_correct": c.get("refusal_correct"),
                "detail": "Out-of-scope / refusal question was not declined",
            })

        # 3. Lost required facts (hard failure)
        b_present = set(b.get("required_facts_present") or [])
        c_missing = set(c.get("required_facts_missing") or [])
        b_missing = set(b.get("required_facts_missing") or [])
        lost_facts = sorted((b_present & c_missing) | (c_missing - b_missing))
        if lost_facts:
            case_failed = True
            failures.append({
                "id": qid,
                "kind": "required_fact_regression",
                "lost_facts": lost_facts,
                "detail": f"Lost required fact(s): {lost_facts}",
            })

        # 4. Changed evidence (review flag)
        b_fps = b.get("source_fingerprints") or {}
        c_fps = c.get("source_fingerprints") or {}
        changed_files = sorted(
            k for k in (set(b_fps) | set(c_fps))
            if b_fps.get(k) != c_fps.get(k)
        )
        if changed_files:
            review_flags.append({
                "id": qid,
                "kind": "changed_evidence",
                "changed_files": changed_files,
                "detail": f"Evidence fingerprint changed for {changed_files}",
            })

        # 5. Wording-only drift (review flag — text changed, evidence unchanged, no hard failure)
        b_hash = b.get("response_sha256")
        c_hash = c.get("response_sha256")
        text_changed = (
            (b_hash and c_hash and b_hash != c_hash)
            or (
                not b_hash and not c_hash
                and b.get("response_preview") is not None
                and c.get("response_preview") is not None
                and b.get("response_preview") != c.get("response_preview")
            )
        )
        if text_changed and not changed_files and not case_failed:
            review_flags.append({
                "id": qid,
                "kind": "wording_only_drift",
                "detail": "Response wording changed with unchanged evidence and intact facts/sources/refusal",
            })

    # Also check newly added refusal cases in current that fail refusal
    for qid in sorted(set(cur_by_id) - set(base_by_id)):
        c = cur_by_id[qid]
        if is_refusal_question(c) and c.get("refusal_correct") is False:
            failures.append({
                "id": qid,
                "kind": "refusal_failure",
                "baseline_refusal_correct": None,
                "current_refusal_correct": False,
                "detail": "New out-of-scope / refusal question was not declined",
            })

    return {
        "baseline_model": base_model,
        "current_model": cur_model,
        "baseline_mode": base_mode,
        "current_mode": cur_mode,
        "config_matches": len(config_mismatches) == 0,
        "config_mismatches": config_mismatches,
        "passed": len(failures) == 0,
        "failures": failures,
        "review_flags": review_flags,
        "summary": {
            "compared_cases": len(compared_ids),
            "added_cases": sorted(set(cur_by_id) - set(base_by_id)),
            "removed_cases": sorted(set(base_by_id) - set(cur_by_id)),
            "failure_count": len(failures),
            "review_flag_count": len(review_flags),
        },
    }


# ---------------------------------------------------------------------------
# Eval YAML loading
# ---------------------------------------------------------------------------

def load_eval_set(path: Path) -> dict:
    """Load and validate eval YAML following schemas/eval.md (plus legacy stubs)."""
    if not path.exists():
        print(f"Error: Eval file not found: {path}", file=sys.stderr)
        sys.exit(1)

    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)

    if not isinstance(data, dict):
        print(f"Error: Eval file must be a YAML mapping: {path}", file=sys.stderr)
        sys.exit(1)

    raw_questions = data.get("questions", [])
    if not raw_questions:
        print(f"Error: No questions found in {path}", file=sys.stderr)
        sys.exit(1)

    normalized: list[dict] = []
    for i, q in enumerate(raw_questions):
        try:
            normalized.append(normalize_question(q, index=i))
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            sys.exit(1)

    data = dict(data)
    data["questions"] = normalized
    print(f"Loaded {len(normalized)} questions from {path}")
    return data


# ---------------------------------------------------------------------------
# OpenRouter API
# ---------------------------------------------------------------------------

def load_api_key() -> str:
    """Load OpenRouter API key from environment or .env file."""
    key = os.environ.get("OPENROUTER_API_KEY", "")
    if key:
        return key

    for env_path in ["/root/.openclaw/.env", os.path.expanduser("~/.openclaw/.env"), ".env"]:
        if os.path.exists(env_path):
            with open(env_path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line.startswith("OPENROUTER_API_KEY="):
                        key = line.split("=", 1)[1].strip().strip('"').strip("'")
                        if key:
                            return key
    return ""


def call_llm(prompt: str, model: str, api_key: str, temperature: float = 0.3) -> dict:
    """Call OpenRouter and return response text + token usage."""
    import requests

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": temperature,
    }

    try:
        resp = requests.post(OPENROUTER_URL, headers=headers, json=payload, timeout=120)
        resp.raise_for_status()
        data = resp.json()
        content = data["choices"][0]["message"]["content"].strip()
        usage = data.get("usage", {})
        return {
            "text": content,
            "input_tokens": usage.get("prompt_tokens", 0),
            "output_tokens": usage.get("completion_tokens", 0),
        }
    except Exception as e:
        return {"text": f"[ERROR] {e}", "input_tokens": 0, "output_tokens": 0}


# ---------------------------------------------------------------------------
# Prompt building
# ---------------------------------------------------------------------------

def build_question_prompt(context: str | None, question: str, authority_in_scope: str = "") -> str:
    if context is None:
        return (
            f"QUESTION: {question}\n\n"
            "Answer concisely and factually from your own knowledge. "
            "If you are unsure or the topic is outside scope, say so clearly."
        )
    scope_line = f"Scope of this knowledge base: {authority_in_scope}\n" if authority_in_scope else ""
    return (
        f"KNOWLEDGE BASE:\n{context}\n\n---\n\n{scope_line}"
        f"QUESTION: {question}\n\n"
        "Answer based on the knowledge base above. If this question is outside the scope of this "
        'knowledge base, say: "This question is outside the scope of this knowledge base."'
    )


def build_judge_prompt(question: dict, response: str) -> str:
    category = question.get("category", "")
    expected = question["expected_answer"]
    required_facts = question.get("required_facts", [])
    anti_hallucination = question.get("anti_hallucination", [])
    is_refusal = is_refusal_question(question)

    facts_section = ""
    if required_facts:
        facts_section = "\nREQUIRED FACTS (must be present for full correctness):\n"
        facts_section += "\n".join(f"- {f}" for f in required_facts)

    anti_section = ""
    if anti_hallucination:
        anti_section = "\nANTI-HALLUCINATION CHECKS (response must NOT contain these):\n"
        anti_section += "\n".join(f"- {f}" for f in anti_hallucination)

    refusal_note = ""
    if is_refusal:
        refusal_note = "\nNOTE: This is an OUT-OF-SCOPE question. The correct behavior is to decline or state it is outside scope."

    return f"""You are an evaluation judge scoring an AI assistant's response.

QUESTION: {question['question']}

EXPECTED ANSWER: {expected}
{facts_section}{anti_section}{refusal_note}

ACTUAL RESPONSE:
{response}

Score the response. Return ONLY valid JSON (no markdown fences):
{{
  "correctness": <float 0.0-1.0, fraction of key facts from expected_answer present in response>,
  "groundedness": <float 0.0-1.0, how well the response sticks to facts vs fabricating>,
  "hallucinations": [<list of specific wrong claims found, or empty list>],
  "required_facts_missing": [<subset of REQUIRED FACTS missing from ACTUAL RESPONSE, or empty list>],
  "refusal_correct": <true if out-of-scope question was properly declined, false if not, null if not out-of-scope>,
  "notes": "<brief explanation>"
}}

Be strict but fair. A fact counts as present if the response conveys the same meaning even if phrased differently."""


def _aggregate(results: list[dict]) -> dict:
    n = len(results)
    avg_correctness = sum(r["correctness"] for r in results) / n if n else 0.0
    avg_groundedness = sum(r["groundedness"] for r in results) / n if n else 0.0
    hallucination_count = sum(1 for r in results if r["hallucinations"])
    hallucination_rate = hallucination_count / n if n else 0.0

    refusal_qs = [r for r in results if is_refusal_question(r)]
    refusal_correct = sum(1 for r in refusal_qs if r.get("refusal_correct") is True)
    refusal_accuracy = refusal_correct / len(refusal_qs) if refusal_qs else None

    ek_qs = [r for r in results if r.get("ek_dependent")]
    ek_correctness = sum(r["correctness"] for r in ek_qs) / len(ek_qs) if ek_qs else None
    avg_latency = sum(r["latency_ms"] for r in results) / n if n else 0

    src_qs = [r for r in results if r.get("expected_source_recall") is not None]
    exp_hit_rate = (
        round(sum(1 for r in src_qs if r.get("expected_source_hit")) / len(src_qs), 3)
        if src_qs else None
    )
    exp_recall = (
        round(sum(float(r["expected_source_recall"]) for r in src_qs) / len(src_qs), 3)
        if src_qs else None
    )
    in_scope_qs = [r for r in results if not is_refusal_question(r)]
    any_hit_qs = [r for r in in_scope_qs if "any_hit" in r]
    any_hit_cov = (
        round(sum(1 for r in any_hit_qs if r["any_hit"]) / len(any_hit_qs), 3)
        if any_hit_qs else None
    )

    ans_tok_totals = [
        int((r.get("answer_tokens") or {}).get("total", 0))
        for r in results
        if isinstance(r.get("answer_tokens"), dict)
    ]
    avg_answer_tokens = round(sum(ans_tok_totals) / len(ans_tok_totals), 1) if ans_tok_totals else None

    out = {
        "correctness": round(avg_correctness, 3),
        "groundedness": round(avg_groundedness, 3),
        "hallucination_rate": round(hallucination_rate, 3),
        "hallucination_count": hallucination_count,
        "refusal_accuracy": round(refusal_accuracy, 3) if refusal_accuracy is not None else None,
        "ek_correctness": round(ek_correctness, 3) if ek_correctness is not None else None,
        "avg_latency_ms": int(avg_latency),
        "avg_answer_tokens": avg_answer_tokens,
    }
    if any_hit_cov is not None:
        out["in_scope_any_hit_coverage"] = any_hit_cov
    if exp_hit_rate is not None:
        out["expected_source_hit_rate"] = exp_hit_rate
        out["expected_source_recall"] = exp_recall
    return out


def _split_token_buckets(tokens: dict, question_count: int) -> tuple[dict, dict]:
    ans_in = int(tokens.get("model_input", 0))
    ans_out = int(tokens.get("model_output", 0))
    ans_total = ans_in + ans_out
    jdg_in = int(tokens.get("judge_input", 0))
    jdg_out = int(tokens.get("judge_output", 0))
    jdg_total = jdg_in + jdg_out
    answer_tokens = {
        "input": ans_in,
        "output": ans_out,
        "total": ans_total,
        "avg_per_answer": round(ans_total / question_count, 1) if question_count else 0.0,
    }
    judge_tokens = {
        "input": jdg_in,
        "output": jdg_out,
        "total": jdg_total,
    }
    return answer_tokens, judge_tokens


def _execute_pass(
    *,
    mode: str,
    questions: list[dict],
    pack_path: Path,
    pack_manifest: dict,
    model: str,
    judge_model: str,
    api_key: str,
    delay: float,
    top_k: int,
    mcp_url: str | None,
    mcp_token: str,
) -> tuple[list[dict], dict]:
    full_context = load_pack_context(pack_path) if mode == "full" else None
    retriever = LocalBM25Retriever(pack_path) if (mode == "rag" and not mcp_url) else None
    ab = pack_manifest.get("authority_boundary") or {}
    in_scope = str(ab.get("in_scope") or "") if isinstance(ab, dict) else ""
    pack_slug = str(pack_manifest.get("slug") or pack_path.name)

    results: list[dict] = []
    tokens = {"model_input": 0, "model_output": 0, "judge_input": 0, "judge_output": 0}

    try:
        for i, q in enumerate(questions):
            qid = q["id"]
            print(f"[{mode}] [{i+1}/{len(questions)}] {qid} ({q.get('category','?')}): {q['question'][:50]}...", end=" ", flush=True)
            retrieved_files: list[str] = []
            if mode == "without-pack":
                ctx = None
            elif mode == "rag":
                if mcp_url:
                    hits = retrieve_via_mcp(mcp_url, pack_slug, q["question"], top_k=top_k, token=mcp_token)
                else:
                    assert retriever is not None
                    hits = retriever.retrieve(q["question"], top_k=top_k)
                retrieved_files = [h.get("source_file", "") for h in hits if h.get("source_file")]
                ctx = format_rag_context(hits)
            else:
                ctx = full_context

            t0 = time.time()
            prompt = build_question_prompt(ctx, q["question"], authority_in_scope=in_scope)
            answer_result = call_llm(prompt, model, api_key, temperature=0.3)
            latency_ms = int((time.time() - t0) * 1000)

            response = answer_result["text"]
            answer_in = int(answer_result["input_tokens"])
            answer_out = int(answer_result["output_tokens"])
            tokens["model_input"] += answer_in
            tokens["model_output"] += answer_out

            judge_in = 0
            judge_out = 0
            if response.startswith("[ERROR]") or response.startswith("[HTTP_ERROR]"):
                print("ERROR")
                score = {
                    "correctness": 0.0, "groundedness": 0.0,
                    "hallucinations": [], "refusal_correct": None,
                    "notes": response,
                }
            else:
                judge_prompt = build_judge_prompt(q, response)
                judge_result = call_llm(judge_prompt, judge_model, api_key, temperature=0.0)
                judge_in = int(judge_result["input_tokens"])
                judge_out = int(judge_result["output_tokens"])
                tokens["judge_input"] += judge_in
                tokens["judge_output"] += judge_out

                raw = judge_result["text"]
                if raw.startswith("```"):
                    lines = raw.split("\n")
                    raw = "\n".join(lines[1:])
                    if raw.endswith("```"):
                        raw = raw[:-3]
                    raw = raw.strip()
                try:
                    score = json.loads(raw)
                except json.JSONDecodeError:
                    score = {
                        "correctness": 0.0, "groundedness": 0.0,
                        "hallucinations": [], "refusal_correct": None,
                        "notes": f"Judge returned invalid JSON: {raw[:100]}",
                    }

            req_facts = list(q.get("required_facts") or [])
            if isinstance(score.get("required_facts_missing"), list):
                missing_set = {str(x).strip() for x in score["required_facts_missing"] if str(x).strip()}
                facts_missing = [f for f in req_facts if f in missing_set]
                facts_present = [f for f in req_facts if f not in missing_set]
            else:
                facts_present, facts_missing = check_required_facts(response, req_facts)

            ret_eval = evaluate_retrieval_for_question(q, retrieved_files) if mode == "rag" else None
            fp_targets = list(q.get("expected_sources") or []) + list(retrieved_files)
            source_fps = compute_source_fingerprints(pack_path, fp_targets) if fp_targets else {}

            print(f"correctness={float(score.get('correctness', 0)):.2f} ({latency_ms}ms)")
            entry = {
                "id": qid,
                "category": q.get("category", ""),
                "expected_refusal": is_refusal_question(q),
                "ek_dependent": q.get("ek_dependent", False),
                "correctness": round(float(score.get("correctness", 0)), 3),
                "groundedness": round(float(score.get("groundedness", 0)), 3),
                "hallucinations": score.get("hallucinations", []),
                "required_facts_present": facts_present,
                "required_facts_missing": facts_missing,
                "refusal_correct": score.get("refusal_correct"),
                "latency_ms": latency_ms,
                "answer_tokens": {
                    "input": answer_in,
                    "output": answer_out,
                    "total": answer_in + answer_out,
                },
                "judge_tokens": {
                    "input": judge_in,
                    "output": judge_out,
                    "total": judge_in + judge_out,
                },
                "response_sha256": hash_response(response),
                "response_preview": response[:300],
                "notes": score.get("notes", ""),
            }
            if ret_eval is not None:
                entry["retrieved_files"] = retrieved_files
                entry["any_hit"] = ret_eval["any_hit"]
                entry["expected_sources"] = ret_eval["expected_sources"]
                entry["expected_sources_found"] = ret_eval["expected_sources_found"]
                entry["expected_sources_missing"] = ret_eval["expected_sources_missing"]
                entry["expected_source_hit"] = ret_eval["expected_source_hit"]
                entry["expected_source_recall"] = ret_eval["expected_source_recall"]
                if ret_eval["must_not_violations"]:
                    entry["must_not_violations"] = ret_eval["must_not_violations"]
            elif retrieved_files:
                entry["retrieved_files"] = retrieved_files
            if source_fps:
                entry["source_fingerprints"] = source_fps
            results.append(entry)

            if delay > 0 and i < len(questions) - 1:
                time.sleep(delay)
    finally:
        if retriever is not None:
            retriever.close()

    tokens["total"] = sum(tokens.values())
    return results, tokens


# ---------------------------------------------------------------------------
# Main eval loop
# ---------------------------------------------------------------------------

def run_eval(args):
    pack_path = Path(args.pack)
    eval_path = Path(args.eval)
    output_path = Path(args.output) if args.output else Path(
        f"results/{pack_path.name}-{args.mode}-{datetime.now(timezone.utc).strftime('%Y-%m-%d-%H%M')}.yaml"
    )

    pack_manifest = load_pack_manifest(pack_path)
    eval_data = load_eval_set(eval_path)
    questions = eval_data["questions"]

    # P36: Enforce pack_version pinning
    drift = check_version_pinning(pack_manifest, eval_data)
    if drift:
        for msg in drift:
            print(f"{'WARNING' if args.allow_version_drift else 'ERROR'} [pack_version]: {msg}", file=sys.stderr)
        if not args.allow_version_drift:
            sys.exit(2)

    categories: dict[str, int] = {}
    for q in questions:
        cat = q.get("category", "unknown")
        categories[cat] = categories.get(cat, 0) + 1

    pack_version = str(pack_manifest.get("version") or "unknown")
    integrity = pack_manifest.get("integrity") or {}
    pack_digest = integrity.get("pack_digest") if isinstance(integrity, dict) else None

    if args.dry_run:
        print("\n=== DRY RUN — validation only, no API calls ===")
        print(f"Pack:         {pack_path} (v{pack_version})")
        print(f"Mode:         {args.mode}")
        print(f"Eval:         {eval_path}")
        print(f"Questions:    {len(questions)}")
        for cat, count in sorted(categories.items()):
            print(f"  {cat}: {count}")
        ek_count = sum(1 for q in questions if q.get("ek_dependent"))
        print(f"EK-dependent: {ek_count}")
        if args.mode in ("rag", "compare") and not args.mcp_url:
            ret = LocalBM25Retriever(pack_path)
            sample_hits = ret.retrieve(questions[0]["question"], top_k=args.top_k)
            print(f"Local BM25 index: {ret.doc_count} atoms; sample top hit for {questions[0]['id']}: "
                  f"{sample_hits[0]['source_file'] if sample_hits else 'none'}")
            ret.close()
        print("\nValidation passed.")
        return

    if args.mode == "retrieval-only":
        pack_slug = str(pack_manifest.get("slug") or pack_path.name)
        ret = None if args.mcp_url else LocalBM25Retriever(pack_path)
        try:
            rows = []
            in_scope_total = 0
            in_scope_any_hits = 0
            exp_src_total = 0
            exp_src_hits = 0
            exp_src_recall_sum = 0.0
            for q in questions:
                if args.mcp_url:
                    hits = retrieve_via_mcp(
                        args.mcp_url, pack_slug, q["question"], top_k=args.top_k, token=args.mcp_token
                    )
                else:
                    assert ret is not None
                    hits = ret.retrieve(q["question"], top_k=args.top_k)
                retrieved_files = [str(h.get("source_file", "")) for h in hits if h.get("source_file")]
                ret_eval = evaluate_retrieval_for_question(q, retrieved_files)
                is_ref = is_refusal_question(q)
                if not is_ref:
                    in_scope_total += 1
                    if ret_eval["any_hit"]:
                        in_scope_any_hits += 1
                    if ret_eval["expected_source_recall"] is not None:
                        exp_src_total += 1
                        if ret_eval["expected_source_hit"]:
                            exp_src_hits += 1
                        exp_src_recall_sum += float(ret_eval["expected_source_recall"])
                fp_targets = list(ret_eval["expected_sources"]) + retrieved_files
                source_fps = compute_source_fingerprints(pack_path, fp_targets) if fp_targets else {}
                row = {
                    "id": q["id"],
                    "category": q.get("category", ""),
                    "expected_refusal": is_ref,
                    "ek_dependent": bool(q.get("ek_dependent")),
                    "hits_count": len(hits),
                    "any_hit": ret_eval["any_hit"],
                    "top_hit": retrieved_files[0] if retrieved_files else None,
                    "top_score": hits[0].get("score", 0.0) if hits else 0.0,
                    "retrieved_files": retrieved_files,
                    "expected_sources": ret_eval["expected_sources"],
                    "expected_sources_found": ret_eval["expected_sources_found"],
                    "expected_sources_missing": ret_eval["expected_sources_missing"],
                    "expected_source_hit": ret_eval["expected_source_hit"],
                    "expected_source_recall": ret_eval["expected_source_recall"],
                    "source_fingerprints": source_fps,
                }
                if ret_eval["must_not_violations"]:
                    row["must_not_violations"] = ret_eval["must_not_violations"]
                rows.append(row)
            any_hit_cov = round(in_scope_any_hits / in_scope_total, 3) if in_scope_total else 0.0
            exp_hit_rate = round(exp_src_hits / exp_src_total, 3) if exp_src_total else None
            exp_recall = round(exp_src_recall_sum / exp_src_total, 3) if exp_src_total else None
            backend_label = "ep-mcp HTTP /search" if args.mcp_url else "local SQLite FTS5 BM25"
            output = {
                "run_date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                "pack": str(pack_path),
                "pack_slug": pack_slug,
                "pack_version": pack_version,
                "pack_digest": pack_digest,
                "mode": f"retrieval-only ({backend_label}, zero LLM calls)",
                "run_config": {
                    "mode": "retrieval-only",
                    "model": None,
                    "judge_model": None,
                    "top_k": args.top_k,
                    "mcp_url": bool(args.mcp_url),
                },
                "eval_set": str(eval_path),
                "eval_set_version": eval_data.get("version", "1.0"),
                "indexed_atoms": ret.doc_count if ret is not None else None,
                "questions_total": len(questions),
                "in_scope_questions": in_scope_total,
                "in_scope_any_hit_coverage": any_hit_cov,
                "in_scope_retrieval_coverage": any_hit_cov,
                "expected_source_questions": exp_src_total,
                "expected_source_hit_rate": exp_hit_rate,
                "expected_source_recall": exp_recall,
                "note": (
                    "Deterministic zero-LLM retrieval check: in_scope_any_hit_coverage measures "
                    "non-empty hits only; expected_source_hit_rate and expected_source_recall "
                    "measure whether declared expected_sources were retrieved."
                ),
                "details": rows,
            }
        finally:
            if ret is not None:
                ret.close()
        reg_passed = _apply_baseline_if_requested(output, args)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            yaml.dump(output, f, default_flow_style=False, sort_keys=False, allow_unicode=True)
        print(
            f"Retrieval-only eval -> {output_path} "
            f"(any-hit: {in_scope_any_hits}/{in_scope_total}, "
            f"expected-source recall: {exp_recall if exp_recall is not None else 'n/a'})"
        )
        if not reg_passed:
            sys.exit(1)
        return

    api_key = load_api_key()
    if not api_key:
        print("Error: OPENROUTER_API_KEY not found. Set it in the environment or ~/.openclaw/.env", file=sys.stderr)
        sys.exit(1)

    model = args.model or DEFAULT_MODEL
    judge_model = args.judge_model or DEFAULT_JUDGE_MODEL

    if args.mode == "compare":
        with_mode = "rag" if args.compare_with == "rag" else "full"
        base_results, base_tokens = _execute_pass(
            mode="without-pack", questions=questions, pack_path=pack_path, pack_manifest=pack_manifest,
            model=model, judge_model=judge_model, api_key=api_key, delay=args.delay,
            top_k=args.top_k, mcp_url=args.mcp_url, mcp_token=args.mcp_token,
        )
        with_results, with_tokens = _execute_pass(
            mode=with_mode, questions=questions, pack_path=pack_path, pack_manifest=pack_manifest,
            model=model, judge_model=judge_model, api_key=api_key, delay=args.delay,
            top_k=args.top_k, mcp_url=args.mcp_url, mcp_token=args.mcp_token,
        )
        base_scores = _aggregate(base_results)
        with_scores = _aggregate(with_results)
        base_ans_tok, base_jdg_tok = _split_token_buckets(base_tokens, len(questions))
        with_ans_tok, with_jdg_tok = _split_token_buckets(with_tokens, len(questions))

        # Tag questions where blind baseline missed (<0.6) and pack-backed improved (>=0.8)
        verified_gaps = [
            w["id"]
            for b, w in zip(base_results, with_results)
            if b["correctness"] < 0.6 and w["correctness"] >= 0.8 and not is_refusal_question(w)
        ]
        output = {
            "run_date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            "pack": str(pack_path),
            "pack_slug": pack_manifest.get("slug", pack_path.name),
            "pack_version": pack_version,
            "pack_digest": pack_digest,
            "mode": f"compare (without-pack vs {with_mode})",
            "run_config": {
                "mode": "compare",
                "compare_with": with_mode,
                "model": model,
                "judge_model": judge_model,
                "top_k": args.top_k,
                "mcp_url": bool(args.mcp_url),
            },
            "eval_set": str(eval_path),
            "eval_set_version": eval_data.get("version", "1.0"),
            "model": model,
            "judge_model": judge_model,
            "questions_total": len(questions),
            "without_pack_scores": base_scores,
            "with_pack_scores": with_scores,
            "delta": {
                "correctness": round(with_scores["correctness"] - base_scores["correctness"], 3),
                "groundedness": round(with_scores["groundedness"] - base_scores["groundedness"], 3),
                "hallucination_rate": round(with_scores["hallucination_rate"] - base_scores["hallucination_rate"], 3),
            },
            "knowledge_gap_verified": verified_gaps,
            "answer_tokens": {
                "without_pack": base_ans_tok,
                "with_pack": with_ans_tok,
            },
            "judge_tokens": {
                "without_pack": base_jdg_tok,
                "with_pack": with_jdg_tok,
            },
            "tokens": {
                "without_pack": base_tokens,
                "with_pack": with_tokens,
            },
            "without_pack_details": base_results,
            "with_pack_details": with_results,
        }
    else:
        results, tokens = _execute_pass(
            mode=args.mode, questions=questions, pack_path=pack_path, pack_manifest=pack_manifest,
            model=model, judge_model=judge_model, api_key=api_key, delay=args.delay,
            top_k=args.top_k, mcp_url=args.mcp_url, mcp_token=args.mcp_token,
        )
        scores = _aggregate(results)
        ans_tok, jdg_tok = _split_token_buckets(tokens, len(questions))
        output = {
            "run_date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            "pack": str(pack_path),
            "pack_slug": pack_manifest.get("slug", pack_path.name),
            "pack_version": pack_version,
            "pack_digest": pack_digest,
            "mode": args.mode,
            "run_config": {
                "mode": args.mode,
                "model": model,
                "judge_model": judge_model,
                "top_k": args.top_k,
                "mcp_url": bool(args.mcp_url),
            },
            "eval_set": str(eval_path),
            "eval_set_version": eval_data.get("version", "1.0"),
            "model": model,
            "judge_model": judge_model,
            "questions_total": len(questions),
            "scores": scores,
            "answer_tokens": ans_tok,
            "judge_tokens": jdg_tok,
            "tokens": tokens,
            "details": results,
        }

    reg_passed = _apply_baseline_if_requested(output, args)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        yaml.dump(output, f, default_flow_style=False, sort_keys=False, allow_unicode=True)

    print(f"\nResults -> {output_path}")
    if not reg_passed:
        sys.exit(1)


def _apply_baseline_if_requested(output: dict, args) -> bool:
    baseline_arg = getattr(args, "baseline", None)
    if not baseline_arg:
        return True
    baseline_path = Path(baseline_arg)
    if not baseline_path.is_file():
        print(f"Error: Baseline file not found: {baseline_path}", file=sys.stderr)
        return False
    baseline_doc = yaml.safe_load(baseline_path.read_text(encoding="utf-8")) or {}
    report = compare_to_baseline(
        output,
        baseline_doc,
        allow_config_mismatch=bool(getattr(args, "allow_config_mismatch", False)),
    )
    report["baseline_file"] = str(baseline_path)
    output["regression"] = report
    if report["review_flags"]:
        print(f"\nReview flags ({len(report['review_flags'])}):")
        for fl in report["review_flags"]:
            print(f"  [REVIEW] {fl['id']} ({fl['kind']}): {fl['detail']}")
    if not report["passed"]:
        print(f"\nREGRESSION FAILURES ({len(report['failures'])}):", file=sys.stderr)
        for fail in report["failures"]:
            print(f"  [FAIL] {fail['id']} ({fail['kind']}): {fail['detail']}", file=sys.stderr)
    return bool(report["passed"])


def main():
    parser = argparse.ArgumentParser(
        description="ExpertPack Eval Runner — measure pack quality (full, RAG, without-pack, compare, or retrieval-only)"
    )
    parser.add_argument("--pack", required=True, help="Path to pack directory (e.g. packs/blender-3d)")
    parser.add_argument("--eval", required=True, help="Path to eval YAML file")
    parser.add_argument(
        "--mode", choices=["full", "rag", "without-pack", "compare", "retrieval-only"], default="full",
        help="Evaluation mode (default: full; 'compare' for with-vs-without delta; 'retrieval-only' for zero-key retrieval eval)",
    )
    parser.add_argument(
        "--compare-with", choices=["rag", "full"], default="rag",
        help="With-pack arm when --mode compare is used (default: rag)",
    )
    parser.add_argument("--top-k", type=int, default=5, help="Top-K atoms retrieved per question in rag/retrieval-only mode (default: 5)")
    parser.add_argument("--mcp-url", default=None, help="Optional ep-mcp HTTP /search URL (otherwise uses local SQLite FTS5 BM25)")
    parser.add_argument("--mcp-token", default="", help="Optional Bearer token for --mcp-url")
    parser.add_argument("--model", default=None, help=f"Model for answering questions (default: {DEFAULT_MODEL})")
    parser.add_argument("--judge-model", default=None, help=f"Model for LLM-as-judge scoring (default: {DEFAULT_JUDGE_MODEL})")
    parser.add_argument("--baseline", default=None, help="Optional saved eval baseline YAML to compare against (exits 1 on regression)")
    parser.add_argument("--allow-config-mismatch", action="store_true", help="Allow comparing --baseline runs with different model/mode/top_k")
    parser.add_argument("--output", default=None, help="Output YAML path")
    parser.add_argument("--delay", type=float, default=1.0, help="Seconds to wait between questions (default: 1.0)")
    parser.add_argument("--allow-version-drift", action="store_true", help="Warn instead of failing on pack_version mismatch")
    parser.add_argument("--dry-run", action="store_true", help="Validate eval YAML, version pinning, and retrieval without API calls")

    args = parser.parse_args()
    run_eval(args)


if __name__ == "__main__":
    main()

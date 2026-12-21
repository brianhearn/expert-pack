#!/usr/bin/env python3
"""Editor-approved feedback curation and replay for ExpertPack (P62).

Reads append-only JSONL records produced by ep-mcp's ``ep_feedback`` tool,
lets editors select and redact reports into a curated YAML case file, checks
``feedback_cases:`` lineage links on corrected atoms, and replays accepted
cases against the pack.

Safety invariants:
- NEVER modifies the raw append-only feedback JSONL file.
- NEVER auto-edits pack Markdown files.
- NEVER replays or publishes raw/unredacted or unapproved reports.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

_HERE = Path(__file__).resolve().parent

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_SECRET_RE = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{12,}|gh[pousr]_[A-Za-z0-9]{16,}|xox[baprs]-[A-Za-z0-9-]{10,}|Bearer\s+[A-Za-z0-9._~+/=-]{12,})\b",
    re.IGNORECASE,
)
_URL_QUERY_RE = re.compile(r"(https?://[^\s?#]+)\?[^\s#]+")
_PHONE_RE = re.compile(r"(?<!\w)(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}(?!\w)")
_FM_RE = re.compile(r"^---\r?\n(.*?)\r?\n---\r?\n?", re.DOTALL)


def _load_run_eval():
    spec = importlib.util.spec_from_file_location("ep_run_eval_mod", str(_HERE / "run_eval.py"))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def redact_text(text: str) -> str:
    """Scrub common PII and secret patterns from feedback prose."""
    out = str(text or "")
    out = _SECRET_RE.sub("[REDACTED_SECRET]", out)
    out = _EMAIL_RE.sub("[REDACTED_EMAIL]", out)
    out = _URL_QUERY_RE.sub(r"\1?[REDACTED_QUERY]", out)
    out = _PHONE_RE.sub("[REDACTED_PHONE]", out)
    return " ".join(out.split())


def load_raw_feedback(queue_path: Path) -> list[dict[str, Any]]:
    """Read an append-only ep_feedback JSONL file without modifying it."""
    if not queue_path.is_file():
        raise FileNotFoundError(f"Feedback queue file not found: {queue_path}")
    records: list[dict[str, Any]] = []
    with queue_path.open("r", encoding="utf-8") as fh:
        for idx, line in enumerate(fh):
            s = line.strip()
            if not s:
                continue
            obj = json.loads(s)
            if isinstance(obj, dict):
                obj = dict(obj)
                obj["_line_index"] = idx
                records.append(obj)
    return records


def curate_feedback_case(
    raw_record: dict[str, Any],
    *,
    case_id: str,
    question: str,
    approved_by: str,
    expected_sources: list[str] | None = None,
    required_facts: list[str] | None = None,
    linked_atoms: list[str] | None = None,
    category: str = "gotcha",
    expected_refusal: bool = False,
    expected_answer: str | None = None,
    summary_override: str | None = None,
    status: str = "accepted",
) -> dict[str, Any]:
    """Build one redacted, editor-approved feedback replay case from a raw report."""
    if status not in ("accepted", "pending", "rejected"):
        raise ValueError(f"Invalid status {status!r}; expected accepted | pending | rejected")
    editor = str(approved_by or "").strip()
    if status == "accepted" and not editor:
        raise ValueError("approved_by is required when status='accepted'")

    norm_sources = [str(s).replace("\\", "/").lstrip("./") for s in (expected_sources or []) if str(s).strip()]
    norm_linked = [str(s).replace("\\", "/").lstrip("./") for s in (linked_atoms or norm_sources) if str(s).strip()]
    norm_facts = [redact_text(f) for f in (required_facts or []) if str(f).strip()]
    redacted_q = redact_text(question)
    redacted_summary = redact_text(
        summary_override if summary_override is not None else str(raw_record.get("detail") or "")
    )
    redacted_answer = redact_text(expected_answer) if expected_answer else (
        "Decline because the question is outside scope."
        if expected_refusal
        else ("Answer must cover: " + "; ".join(norm_facts) if norm_facts else redacted_summary)
    )

    return {
        "id": str(case_id).strip(),
        "status": status,
        "redacted": True,
        "approved_by": editor,
        "approved_at": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "source_feedback": {
            "recorded_at": raw_record.get("recorded_at"),
            "kind": raw_record.get("kind"),
            "pack": raw_record.get("pack"),
            "pack_version": raw_record.get("pack_version"),
            "reported_path": raw_record.get("path"),
            "reported_id": raw_record.get("id"),
            "line_index": raw_record.get("_line_index"),
        },
        "redacted_summary": redacted_summary,
        "linked_atoms": norm_linked,
        "question": redacted_q,
        "category": category,
        "expected_refusal": bool(expected_refusal),
        "expected_sources": norm_sources,
        "required_facts": norm_facts,
        "expected_answer": redacted_answer,
        "ek_dependent": True,
    }


def save_curated_cases(cases_path: Path, cases: list[dict[str, Any]], *, pack_slug: str = "") -> None:
    """Persist curated cases to YAML (merges by case id, never stores raw unredacted text)."""
    existing: dict[str, dict[str, Any]] = {}
    if cases_path.is_file():
        doc = yaml.safe_load(cases_path.read_text(encoding="utf-8")) or {}
        if not pack_slug:
            pack_slug = str(doc.get("pack_slug") or "")
        for c in doc.get("cases") or []:
            if isinstance(c, dict) and c.get("id"):
                existing[str(c["id"])] = c
    for c in cases:
        existing[str(c["id"])] = c
    payload = {
        "schema": "expertpack.feedback_cases.v1",
        "pack_slug": pack_slug,
        "updated": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "cases": [existing[k] for k in sorted(existing)],
    }
    cases_path.parent.mkdir(parents=True, exist_ok=True)
    cases_path.write_text(
        yaml.safe_dump(payload, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )


def _read_atom_frontmatter(atom_path: Path) -> dict[str, Any]:
    text = atom_path.read_text(encoding="utf-8", errors="replace")
    m = _FM_RE.match(text)
    if not m:
        return {}
    try:
        fm = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError:
        return {}
    return fm if isinstance(fm, dict) else {}


def verify_case_links(pack_path: Path, cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Verify each accepted case's linked_atoms exist and reference the case ID in frontmatter."""
    issues: list[dict[str, Any]] = []
    for case in cases:
        if case.get("status") != "accepted" or case.get("redacted") is not True:
            continue
        cid = str(case.get("id") or "")
        linked = case.get("linked_atoms") or []
        if not linked:
            issues.append({
                "id": cid,
                "kind": "no_linked_atoms",
                "detail": f"Accepted case {cid!r} has no linked_atoms",
            })
            continue
        for rel in linked:
            norm = str(rel).replace("\\", "/").lstrip("./")
            full = pack_path / norm
            if not full.is_file():
                issues.append({
                    "id": cid,
                    "kind": "missing_atom",
                    "atom": norm,
                    "detail": f"Linked atom does not exist: {norm}",
                })
                continue
            fm = _read_atom_frontmatter(full)
            declared = fm.get("feedback_cases")
            if not isinstance(declared, list) or cid not in [str(x) for x in declared]:
                issues.append({
                    "id": cid,
                    "kind": "missing_backlink",
                    "atom": norm,
                    "detail": f"Atom {norm} frontmatter feedback_cases does not reference {cid!r}",
                })
    return issues


def replay_accepted_cases(
    pack_path: Path,
    cases_path: Path,
    *,
    top_k: int = 5,
    mcp_url: str | None = None,
    mcp_token: str = "",
    require_linked_atoms: bool = False,
) -> dict[str, Any]:
    """Replay ONLY accepted + redacted feedback cases against the pack (local BM25 or ep-mcp)."""
    doc = yaml.safe_load(cases_path.read_text(encoding="utf-8")) or {}
    all_cases = [c for c in (doc.get("cases") or []) if isinstance(c, dict)]

    accepted: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for c in all_cases:
        cid = str(c.get("id") or "?")
        if c.get("status") != "accepted":
            skipped.append({"id": cid, "reason": f"status={c.get('status')!r} (editor approval required)"})
            continue
        if c.get("redacted") is not True:
            skipped.append({"id": cid, "reason": "redacted!=true (raw reports cannot be replayed)"})
            continue
        if not str(c.get("approved_by") or "").strip():
            skipped.append({"id": cid, "reason": "missing approved_by"})
            continue
        accepted.append(c)

    link_issues = verify_case_links(pack_path, accepted)

    run_eval_mod = _load_run_eval()
    manifest = run_eval_mod.load_pack_manifest(pack_path)
    pack_slug = str(manifest.get("slug") or pack_path.name)
    retriever = None if mcp_url else run_eval_mod.LocalBM25Retriever(pack_path)

    results: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    try:
        for case in accepted:
            q = run_eval_mod.normalize_question(case)
            if mcp_url:
                hits = run_eval_mod.retrieve_via_mcp(
                    mcp_url, pack_slug, q["question"], top_k=top_k, token=mcp_token
                )
            else:
                assert retriever is not None
                hits = retriever.retrieve(q["question"], top_k=top_k)

            retrieved_files = [str(h.get("source_file", "")) for h in hits if h.get("source_file")]
            ret_eval = run_eval_mod.evaluate_retrieval_for_question(q, retrieved_files)
            combined_text = "\n\n".join(str(h.get("text") or "") for h in hits)
            facts_present, facts_missing = run_eval_mod.check_required_facts(
                combined_text, list(q.get("required_facts") or [])
            )
            fp_targets = list(ret_eval["expected_sources"]) + retrieved_files
            source_fps = run_eval_mod.compute_source_fingerprints(pack_path, fp_targets) if fp_targets else {}

            case_passed = True
            case_errors: list[str] = []
            if ret_eval["expected_sources"] and ret_eval["expected_sources_missing"]:
                case_passed = False
                case_errors.append(f"missing expected sources: {ret_eval['expected_sources_missing']}")
            if facts_missing and not q["expected_refusal"]:
                case_passed = False
                case_errors.append(f"missing required facts in retrieved evidence: {facts_missing}")
            if ret_eval["must_not_violations"]:
                case_passed = False
                case_errors.append(f"must_not source(s) retrieved: {ret_eval['must_not_violations']}")

            row = {
                "id": q["id"],
                "approved_by": case.get("approved_by"),
                "linked_atoms": case.get("linked_atoms") or [],
                "passed": case_passed,
                "errors": case_errors,
                "retrieved_files": retrieved_files,
                "expected_sources": ret_eval["expected_sources"],
                "expected_sources_found": ret_eval["expected_sources_found"],
                "expected_sources_missing": ret_eval["expected_sources_missing"],
                "expected_source_recall": ret_eval["expected_source_recall"],
                "required_facts_present": facts_present,
                "required_facts_missing": facts_missing,
                "source_fingerprints": source_fps,
            }
            results.append(row)
            if not case_passed:
                failures.append({"id": q["id"], "errors": case_errors})
    finally:
        if retriever is not None:
            retriever.close()

    if require_linked_atoms and link_issues:
        for li in link_issues:
            failures.append({"id": li["id"], "errors": [li["detail"]]})

    return {
        "pack": str(pack_path),
        "pack_slug": pack_slug,
        "cases_file": str(cases_path),
        "replayed_count": len(results),
        "skipped_count": len(skipped),
        "skipped": skipped,
        "link_issues": link_issues,
        "passed": len(failures) == 0,
        "failures": failures,
        "details": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Curate, redact, link, and replay editor-approved ep_feedback cases (P62)"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_cur = sub.add_parser("curate", help="Select and redact one raw JSONL feedback record into curated YAML")
    p_cur.add_argument("--queue", required=True, help="Path to append-only ep_feedback JSONL file")
    p_cur.add_argument("--index", type=int, required=True, help="0-based record index in the JSONL queue")
    p_cur.add_argument("--out", required=True, help="Path to curated feedback cases YAML")
    p_cur.add_argument("--case-id", required=True, help="Stable case ID (e.g. fb-2026-001)")
    p_cur.add_argument("--question", required=True, help="Redacted replay question")
    p_cur.add_argument("--approved-by", required=True, help="Editor approving this redacted case")
    p_cur.add_argument("--expected-source", action="append", default=[], help="Expected atom path (repeatable)")
    p_cur.add_argument("--required-fact", action="append", default=[], help="Required fact string (repeatable)")
    p_cur.add_argument("--linked-atom", action="append", default=[], help="Corrected atom path (repeatable)")
    p_cur.add_argument("--category", default="gotcha")
    p_cur.add_argument("--expected-refusal", action="store_true")

    p_rep = sub.add_parser("replay", help="Replay accepted + redacted cases against a pack")
    p_rep.add_argument("--pack", required=True, help="Path to pack directory")
    p_rep.add_argument("--cases", required=True, help="Path to curated feedback cases YAML")
    p_rep.add_argument("--top-k", type=int, default=5)
    p_rep.add_argument("--mcp-url", default=None, help="Optional ep-mcp HTTP /search URL")
    p_rep.add_argument("--mcp-token", default="", help="Optional Bearer token for --mcp-url")
    p_rep.add_argument("--require-linked-atoms", action="store_true", help="Fail if atom feedback_cases backlinks are missing")
    p_rep.add_argument("--output", default=None, help="Optional YAML report output path")

    args = parser.parse_args()
    if args.command == "curate":
        records = load_raw_feedback(Path(args.queue))
        if args.index < 0 or args.index >= len(records):
            print(f"Error: index {args.index} out of range (0..{len(records)-1})", file=sys.stderr)
            return 2
        rec = records[args.index]
        case = curate_feedback_case(
            rec,
            case_id=args.case_id,
            question=args.question,
            approved_by=args.approved_by,
            expected_sources=args.expected_source,
            required_facts=args.required_fact,
            linked_atoms=args.linked_atom or args.expected_source,
            category=args.category,
            expected_refusal=args.expected_refusal,
        )
        save_curated_cases(Path(args.out), [case], pack_slug=str(rec.get("pack") or ""))
        print(f"Curated redacted case {args.case_id} -> {args.out}")
        return 0

    report = replay_accepted_cases(
        Path(args.pack),
        Path(args.cases),
        top_k=args.top_k,
        mcp_url=args.mcp_url,
        mcp_token=args.mcp_token,
        require_linked_atoms=args.require_linked_atoms,
    )
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(yaml.safe_dump(report, sort_keys=False, allow_unicode=True), encoding="utf-8")
    print(
        f"Feedback replay: replayed={report['replayed_count']} "
        f"skipped={report['skipped_count']} "
        f"link_issues={len(report['link_issues'])} "
        f"passed={report['passed']}"
    )
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

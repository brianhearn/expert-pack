# ExpertPack Validator & Doctor

Two companion tools for validating and auto-fixing ExpertPack files. On
Windows, invoke them with `python` instead of `python3`.

## ep-validate.py

Runs structural, retrieval, provenance, and optional AKS export-readiness checks
across a pack and reports errors and warnings. Composite packs are auto-detected
and each sub-pack is validated in turn.

```bash
python3 ep-validate.py /path/to/your-pack
python3 ep-validate.py /path/to/your-pack --verbose
python3 ep-validate.py /path/to/your-pack --json
python3 ep-validate.py /path/to/your-pack --provenance
python3 ep-validate.py /path/to/your-pack --aks
python3 ep-validate.py /path/to/your-pack --strict
python3 ep-validate.py /path/to/your-pack --strict --security
python3 ep-validate.py /path/to/your-pack --strict --skillspector
python3 ep-validate.py /path/to/your-pack --strict --fail-on-warn
python3 ep-validate.py /path/to/your-pack --strict --ignore W-V41-01
```

### Default checks

Structural checks run by default and set the exit code (nonzero on any ERROR):
manifest presence/fields/type/slug/entry_point, duplicate basenames (reserved structural files `_index.md` and `meta/changelog.md` are exempt), directory
prefixes, required frontmatter fields (`title`, `type`, `tags`, `pack`),
type↔directory consistency, `_index.md` presence, broken/path-based `related:`,
broken `[[wikilinks]]`, markdown-vs-wikilinks, orphaned files, file size, the
`W-HUB-01` hub-density check, the `W-RETR-01` retrieval antipattern check, and
the `W-V4x` atomic-conceptual checks (active when the manifest declares
`schema_version >= 4.x`).

**Standing rule:** A pack must pass with **0 errors** before committing.

### Provenance and AKS readiness

Use `--provenance` to check stable citation/freshness fields:

| Check | Meaning |
|-------|---------|
| `W-PROV-01` | Content file missing `verified_at` (or an unparseable date) |
| `W-PROV-02` | Stored `content_hash` does not match the current body |
| `W-PROV-03` | `verified_at` older than `manifest.freshness.refresh_cycle` |
| `W-PROV-04` | Content file missing `id` |
| `W-PROV-05` | `valid_from` is later than `verified_at` |
| `W-PROV-06` | `confidence` is not `expert-verified` / `crawled` / `inferred` |
| `W-VOL-01` | Volatile file (`volatile/` or `type: volatile`) missing `refresh` or `expires_at` (history snapshots and index/navigation files exempt) — Core 4.2, always on |
| `W-VOL-02` | `expires_at` is in the past — Core 4.2, always on |
| `W-VOL-03` | Malformed `refresh` duration / `fetched_at` / `expires_at`, or `expires_at` < `fetched_at` — Core 4.2, always on |

Use `--aks` (implies `--provenance`) when a pack must produce complete compact
Agent Knowledge Schema JSONL for retrieval pipelines:

| Check | Meaning |
|-------|---------|
| `W-AKS-01` | File will be skipped by AKS export because it lacks stable `id` |
| `W-AKS-02` | AKS row will lack `verified_at` freshness metadata |
| `W-AKS-03` | Exporter can compute `content_hash`, but no stored frontmatter hash exists for drift detection |
| `W-AKS-04` | Exporter has weak `canonical_statement` fallback; add a retriever-anchored opening prose paragraph |

### Strict mode (the hard gate)

`--strict` turns the frontmatter contract into an enforceable gate. It implies
`--provenance` and promotes the following from WARN to ERROR so non-conforming
files fail before they can enter an index:

- missing frontmatter, or any required field (`title`, `type`, `tags`, `pack`)
- missing `id` / `verified_at` (`W-PROV-04` / `W-PROV-01`)
- missing `content_hash` / `schema_version` / `retrieval_strategy` (`strict-missing-field`)
- `content_hash` drift (`W-PROV-02`) and `valid_from` after `verified_at` (`W-PROV-05`)
- hidden/bidi/tag Unicode (`W-SEC-01`), leaked secrets (`W-SEC-03`), and `integrity.pack_digest` / `pack_version` mismatch (`W-INT-01`)
- concept files over the v4.1 token ceiling (`W-V41-01`), unless the file
  declares `retrieval_strategy: atomic` or `navigation`
- manifest missing `schema_version`

`--security` additionally promotes `W-SEC-02` (plain-language instruction override / outbound exfiltration directives), `W-SEC-04` (SkillSpector findings), `W-SEC-05` (unscoped oversight-loosening directives), and `W-INT-02` (unverifiable signature) to ERROR.

**Consumer posture ("warn but load, except integrity/security"):** Style, link, and advisory provenance warnings should never prevent a consumer from loading a pack; only integrity mismatches (`W-INT-01`/`W-INT-02`) and security findings (`W-SEC-01..05`) should block indexing or publishing.

`--skillspector` invokes the external `skillspector` scanner (if installed on `PATH`) after structural and security checks.

`--fail-on-warn` additionally fails the run if any warning remains.

`--ignore CODE` demotes a specific check code back to WARN so it does not fail
the run — useful for a tracked backlog. The public demo packs no longer need
`--ignore W-V41-01` after the 2026-08-17 concept-split sprint.

### Chunk sidecars (RFC-004)

For oversized files that intentionally stay whole (`retrieval_strategy: atomic`)
or reference-scoped files, chunk boundaries live in a `<name>.chunks.yaml`
sidecar generated by [`../chunker/ep-chunk-annotate.py`](../chunker/ep-chunk-annotate.py).
The validator adds (WARN):

| Code | Meaning |
|------|---------|
| `W-CHUNK-01` | Oversized atomic/reference file has no sidecar |
| `W-CHUNK-02` | Sidecar `content_hash` does not match the file body |
| `W-CHUNK-03` | `chunk_order` has gaps/duplicates, or a `chunk_id` is duplicated |

### Context tiers and retired graph (WARN)

| Code | Meaning |
|------|---------|
| `W-TIER-01` | `context.always` exceeds 5KB, or lists a directory instead of files |
| `W-TIER-02` | A navigation-shaped file (`_index.md`, `source-coverage.md`, `concept_scope: navigation`) is `standard` or `atomic` |
| `W-TIER-03` | A `volatile/` path is listed in `context.always` |
| `W-GRAPH-01` | Pack root still has `relations.yaml` (use `_graph.yaml` + `ontology.yaml`) |

### Authority boundary and refusal evals (WARN)

Not promoted under `--strict`. Existing packs can adopt the block without breaking CI.

| Code | Meaning |
|------|---------|
| `W-AUTH-01` | `manifest.yaml` has no `authority_boundary` |
| `W-AUTH-02` | `authority_boundary` is present but missing `in_scope` or `out_of_scope` |
| `W-EVAL-01` | `eval/benchmark.yaml` or `eval/questions.yaml` exists and has fewer than 3 `refusal` / `out-of-scope` questions |

### Pack-level integrity and security lint

Always active. Under `--strict`, `W-SEC-01`, `W-SEC-03`, and `W-INT-01` promote to ERROR; under `--security`, `W-SEC-02`, `W-SEC-04`, `W-SEC-05`, and `W-INT-02` also promote to ERROR. JSON output (`--json`) includes `integrity_status` (`unsigned` | `verified` | `unverifiable`).

> **Note:** `integrity_status: verified` proves only that the pack bytes match a signature from `signed_by`. It does **not** prove factual truth, completeness, or that any shipped embeddings match the Markdown text (consumers must always re-embed from Markdown).

| Code | Meaning |
|------|---------|
| `W-INT-01` | `manifest.yaml` declares `integrity`, but `pack_digest` or `pack_version` does not match current pack state |
| `W-INT-02` | `manifest.yaml` declares `integrity.signature`, but the signature is unverifiable or invalid |
| `W-SEC-01` | Hidden, zero-width, bidirectional override/isolate, or Unicode Tag characters outside code fences |
| `W-SEC-02` | Plain-language instruction-override or outbound data-exfiltration directives in prose or `mcp.instructions` / `activation` |
| `W-SEC-03` | Potential secret or credential leak (API keys, `sk-...`, `ghp_...`, `xoxb-...`, private keys) |
| `W-SEC-04` | External `skillspector` scanner reported findings or is missing when `--skillspector` was requested |
| `W-SEC-05` | Unscoped oversight-loosening directive (`--no-verify`, `--yes`, "without asking", "skip confirmation") in prose or workflow instructions without a scope/guard clause |

## ep-doctor.py

Auto-fixes mechanical issues found by the validator. Runs the sibling
`ep-validate.py` (with the current interpreter) before and after.

```bash
# Dry run (safe — shows what would change)
python3 ep-doctor.py /path/to/your-pack

# Apply fixes
python3 ep-doctor.py /path/to/your-pack --apply

# Scope to specific fix types
python3 ep-doctor.py /path/to/your-pack --fix hash --apply
```

### Fix Operations (`--fix`)

| Scope | What it does |
|-------|-------------|
| `all` | Everything below (default) |
| `links` | Path-based `related:` → bare filenames; markdown links → wikilinks; legacy verbatim↔summary and bidirectional `related:` |
| `fm` | Adds missing `title`/`type`/`tags`/`pack`; fixes legacy `canonical_verbatim` paths |
| `hash` | Backfills the `--strict` provenance contract (`id`, `schema_version`, `retrieval_strategy`, `verified_at`, `content_hash`) via minimal textual inserts, and refreshes `integrity.pack_digest` / `integrity.pack_version` if an `integrity:` block is present |
| `integrity` | Computes and writes (or refreshes) `integrity.pack_digest` and `integrity.pack_version` in `manifest.yaml` (can also be triggered via `--seal`) |
| `prefix` | Renames files to match the content-type prefix convention |

## Workflow

```bash
# 1. Validate first
python3 ep-validate.py /path/to/pack --strict

# 2. Dry-run doctor to preview fixes
python3 ep-doctor.py /path/to/pack --fix hash

# 3. Apply
python3 ep-doctor.py /path/to/pack --fix hash --apply

# 4. Validate again — must be 0 errors before committing
python3 ep-validate.py /path/to/pack --strict
```

## Requirements

- Python 3.8+
- `pyyaml` (`pip install pyyaml`)

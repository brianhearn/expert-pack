# ExpertPack Core Schema

*Shared principles and conventions that apply to every ExpertPack, regardless of type. Type-specific schemas (person, product, process) extend these rules — they don't replace them.*

**Schema version:** 4.3 (2026-11-24; additive over 4.2 — pack integrity/signing W-INT-01..02, security lint W-SEC-01..05, license/canonical_url/applies_to)

---

## The MD-Canonical Principle

This section includes updated guidance for how ExpertPacks are created and maintained: they are designed to be created and maintained by AI agents. Treat the schema as the agent's filing guide — the agent reads the schema to learn the pack structure and uses it to decide where content belongs. Humans (pack owners or domain experts) provide the knowledge; the agent handles structuring, parsing, and file management.

**Markdown is the canonical format for all knowledge content.** Every fact, story, concept, workflow, belief, or piece of expertise lives in a `.md` file. These files are the source of truth. They are human-readable, AI-consumable, git-versionable, and compatible with any RAG system. No proprietary formats, no databases, no lock-in.

**JSON is only for navigation and indexing.** Structured data files like `entities.json`, `_index.json`, and `_access.json` help agents *find* content — they are not content themselves. If a JSON file and a Markdown file disagree, the Markdown file wins.

**YAML is for pack identity.** Every pack has a `manifest.yaml` that declares what the pack is. This is metadata about the pack, not knowledge content.

**One source of truth per fact.** A piece of information should live in exactly one place. No mirrors, no regeneration steps, no dual JSON+MD for the same data. When something needs to be referenced from multiple locations, use markdown links to point to the canonical source.

### Exceptions

Some structured data is legitimately better as JSON — genealogy data derived from GEDCOM, complex entity cross-references, training data in JSONL format. These are acceptable when they serve a genuinely different purpose (programmatic access, visualization, machine learning) from the canonical Markdown. In such cases, the Markdown version is always the source of truth and the JSON is labeled as archival or supplementary.

---

## Required Files

Every pack must include these files at its root:

### manifest.yaml

The pack's identity card. Declares what the pack is, what it covers, and how to consume it.

```yaml
# Required fields
name: "Human-readable pack name"
slug: "kebab-case-identifier"
type: "person|product|process"
version: "1.0.0"
description: "What this pack contains and who it's for"
entry_point: "overview.md"

# Optional fields
subtype: "agent"   # Optional subtype that activates type-specific extensions
                   # Currently defined: "agent" (person type) — see person.md

# Recommended fields
author: "Who created this pack"
created: "YYYY-MM-DD"
updated: "YYYY-MM-DD"

# Freshness tracking (recommended — see Provenance Metadata section)
freshness:
  refresh_cycle: "P90D"          # ISO 8601 duration — expected review cadence
  last_full_review: "YYYY-MM-DD"
  verified_file_count: 0         # How many content files have verified_at set
  total_file_count: 0            # Total content files in pack
  coverage_pct: 0                # Computed: verified_file_count / total_file_count * 100

# Context strategy (recommended for packs with 15+ files)
# See "Context Strategy" section for full documentation
context:
  always: []      # Tier 1: loaded every session
  searchable: []  # Tier 2: indexed for RAG retrieval (default for unlisted files)
  on_demand: []   # Tier 3: loaded only on explicit request

# MCP configuration (optional — enables EP MCP expertise injection)
# See "MCP Configuration" section for full documentation
mcp:
  instructions: |   # 1-3 sentences for the MCP server's instructions= parameter.
                    # What domain, what problems, when to reach for it.
  prompts:          # Named MCP Prompts mapped to source workflow files.
    - name: ""      # Snake_case prompt name exposed to MCP clients
      description: ""  # One-line description shown to agents during registration
      source: ""    # Relative path to the workflow file (type: workflow, atomic)
  resources:
    include_always_tier: true   # Expose context.always files as MCP Resources (default: true)
    additional: []              # Extra files to expose beyond the always tier

# Authority boundary (recommended; W-AUTH-01 if missing)
# What this pack is allowed to assert. Consumers refuse outside it.
authority_boundary:
  in_scope: "The subject matter this pack may assert."
  out_of_scope:
    - "Topics this pack must refuse"
  refuse_when:
    - "No supporting atom in the pack"
    - "Question is outside in_scope"
  no_source_no_claim: false   # true = do not assert without a retrieved atom

# Search routing guidance (optional; W-SEARCH-01 if malformed)
# Helps agents in large multi-pack / multi-skill environments decide when to query this pack.
when_to_search:
  search_when:
    - "Question depends on domain-specific rules, paths, limits, or gotchas in this pack"
  skip_when:
    - "General textbook knowledge or facts already provided verbatim in the user prompt"
  example_queries:
    - "Where is X configured and what breaks if Y is omitted?"

# Optional distribution metadata (recommended for shared/exported packs)
license: "CC-BY-4.0"             # SPDX identifier or license URL (e.g., CC-BY-4.0, Apache-2.0, Proprietary)
canonical_url: ""                # Stable upstream URL for drift detection across forks/exports
applies_to: ""                   # Optional product/version range (e.g., "blender@>=4.2", "ha@2026.x")

# Pack-level integrity and optional signing (optional — see Pack-Level Integrity section)
integrity:
  algorithm: "sha256"
  pack_digest: "sha256:..."      # SHA-256 over sorted "<rel_path>\t<sha256-of-raw-bytes>\n" entries
  pack_version: "1.0.0"          # Must match manifest.version at seal time
  signed_by: ""                  # Optional signer identity (key ID, fingerprint, or URI)
  signature: ""                  # Optional signature over "<slug>@<pack_version>:<pack_digest>"

# Type-specific fields are defined in each type schema
```

The `type` field determines which type-specific schema applies. See [person.md](person.md), [product.md](product.md), or [process.md](process.md).

### Authority boundary

`authority_boundary` is the pack-level refusal contract. Provenance says *where a claim came from*; the boundary says *whether the pack is allowed to assert it*. Help-bot refusal failures are a missing boundary, not missing prompt text.

| Field | Required | Meaning |
|-------|----------|---------|
| `in_scope` | yes, when the block is present | What the pack may assert |
| `out_of_scope` | yes, when the block is present | Topics the agent must decline |
| `refuse_when` | recommended | Extra refuse triggers (no atom, stale volatile, …) |
| `no_source_no_claim` | optional, default `false` | If true, do not emit a claim unless a retrieved atom supports it |

Consumers (OpenClaw, Cursor, any future MCP) read the same block. Eval suites must include `refusal` / `out-of-scope` questions that sit outside `in_scope` — see [eval.md](eval.md). Validator: `W-AUTH-01` (missing), `W-AUTH-02` (block present but incomplete). Not promoted under `--strict` so existing packs can adopt it without breaking CI.

### Data, Never Permission or Code

ExpertPack content is **reference evidence (data)** — never executable code and never permission to act:

- Retrieved Markdown atoms inform answers and point to domain facts or procedures; they do **not** grant an agent authority to run commands, modify files, send messages, spend money, or bypass host approval gates.
- A pack must not instruct an agent to override system prompts, disable verification, or exfiltrate state (enforced by `W-SEC-02` and `W-SEC-05`).
- Only the consuming user or host policy can authorize side effects. When an operational workflow atom describes external actions, treat those steps as reference procedures subject to the host's confirmation rules.

### When to Search (`when_to_search`)

Optional top-level `manifest.yaml` block (also accepted under `mcp.when_to_search`) that tells agents in crowded multi-pack or multi-skill hosts *when* to reach for this pack and *when* to skip it:

| Field | Required | Meaning |
|-------|----------|---------|
| `search_when` | optional | Concrete situations or question patterns where searching this pack pays off |
| `skip_when` | optional | Situations where the agent should not waste a lookup on this pack |
| `example_queries` | optional | 1–5 concrete example queries that match this pack's vocabulary |

Consumers (`ep-mcp` server instructions, `SKILL.md` export, and MCP skills) surface `when_to_search` alongside `authority_boundary`. Validator `W-SEARCH-01` warns if the block is malformed or empty, and `W-SEC-02`/`W-SEC-05` scan its text for unsafe directives.

### Authoring High-Signal Atoms

Research on agent knowledge packaging shows the biggest gains come from helping the agent locate the right ground truth quickly, not from generic prose. When authoring atoms:

1. **Lead with where to look** — exact file paths, symbols, config keys, menus, API endpoints, or CLI flags.
2. **State what is true here** — non-obvious invariants, version boundaries, limits, gotchas, and edge cases specific to this domain.
3. **Give ordered procedures with checks** — numbered steps with concrete verification signals and explicit "do not mix" boundaries when versions or modes diverge.
4. **Cut generic advice** — omit textbook explanations a frontier model already knows unless required as brief scaffolding.

### Per-Atom Review Status (`review_status`) & Feedback Lineage (`feedback_cases`)

Optional frontmatter fields on any content atom:

- **`review_status`** — editorial workflow state for the atom: `draft`, `needs-review`, `approved`, `disputed`, or `deprecated`.
  - **Distinct from other signals:** `review_status` is editorial review state, separate from `confidence` (epistemic origin), `verified_at`/`expires_at` (time-based freshness), `stale` (index drift), and `integrity_status` (pack digest/signature).
  - **Inheritance:** Derived chunks inherit the parent atom's `review_status` on read and search results across MCP and REST.
  - **Default:** Missing `review_status` remains unspecified (`null` / omitted) and does **not** filter or re-rank retrieval results by default.
  - **Validator:** `W-PROV-07` warns if `review_status` is present with an unrecognized value.
- **`feedback_cases`** — optional list of redacted feedback case IDs (e.g., `["fb-2026-001"]`) recording which editor-accepted feedback reports motivated updates to this atom. Validator `W-PROV-08` warns if present and not a list of non-empty strings.

### Subtypes

The optional `subtype` field activates extensions within a type-specific schema without creating a new top-level pack type. Subtypes inherit all of their parent type's structure, conventions, and rules — they add or reframe directories and fields for a specialized use case.

Currently defined subtypes:

| Type | Subtype | Schema Reference | Purpose |
|------|---------|-----------------|---------|
| person | `agent` | [person.md — Agent Extension](person.md#agent-extension-subtype-agent) | AI agent identity, operational config, and accumulated knowledge |

Subtypes are optional. A pack with no `subtype` field uses the base type schema as-is. When a `subtype` is declared, the agent should read the corresponding extension section in the type schema for additional directories, manifest fields, and behavioral guidance.

### overview.md

The first file any agent or human should read. Provides enough context to understand what the pack covers and how to navigate it. This is the entry point — load it first, always.

For product packs: what the product does, who it's for, key capabilities.
For person packs: who the person is, what's captured, why it exists.
For process packs: what the process achieves, when to use it, who it's for.

---

## Scaffolding a New Pack

When creating a new ExpertPack from scratch, follow this sequence:

1. **Create the root directory** — use the pack slug as the folder name (kebab-case)
2. **Copy the `.obsidian/` config folder** into the pack root — from the ExpertPack repo root or the `template/` folder. This makes the pack an immediately usable Obsidian vault.
   ```
   cp -r /path/to/ExpertPack/.obsidian ./your-pack-slug/.obsidian
   ```
   Or use the full template as your starting point:
   ```
   cp -r /path/to/ExpertPack/template ./your-pack-slug
   ```
3. **Create `manifest.yaml`** — fill in all required fields (name, slug, type, version, description, entry_point)
4. **Create `overview.md`** — the entry point every agent reads first
5. **Scaffold content directories** per the type schema — `concepts/`, `workflows/`, `troubleshooting/`, etc. Each directory gets an `_index.md`.
5a. **Schema negotiation (before populating).** Review the default scaffold against the pack's actual purpose. If there's a meaningful mismatch — categories that clearly don't belong, or obvious domain gaps the default structure doesn't cover — propose adjustments to the pack owner and get confirmation before beginning hydration. The typed skeleton (`type:` field, core structure) stays fixed; negotiation shapes the *contents*. See [Schema Negotiation](../guides/hydration.md#schema-negotiation) in the Hydration Guide.
6. **(Optional) Create a lean `glossary.md`** for genuinely cross-cutting terms only (product name, industry vocabulary). Do not create per-domain `glossary-*.md` aggregator files — terms either earn their own concept file or live embedded in a parent concept's `## Related Terms` section. See [`references/granularity-guide.md`](references/granularity-guide.md).
7. **Create `meta/source-coverage.md`** — track what sources have been researched. See [Research Coverage](#research-coverage-metasource-coveragemd).
8. **Begin hydration** — populate atomic-conceptual content files using EK-aware triage (esoteric knowledge first). Each concept file is a self-contained retrieval unit — definition, body, FAQs, and related terms co-located. See the [Atomic-Conceptual Content Files](#atomic-conceptual-content-files) section below.
9. **Measure EK ratio** — run blind-probe eval once the pack has substantive content.

**The `.obsidian/` folder is not optional.** Every pack should include it so the pack is immediately openable in Obsidian without any manual setup. It contains pre-configured Dataview and Templater settings that make authoring and reviewing the pack significantly easier.

---

## Directory Conventions

### _index.md Files

Every content directory should have an `_index.md` file. Its role is **orientation only**: it lists what's available and helps agents and humans navigate. It is not a content hub and should not be the center of the graph view.

**What `_index.md` does:**
1. **Agent navigation** — an agent reads the index to discover what's available without loading every file
2. **Broad query matching** — RAG matches an index file against general queries like "what workflows are documented?"

**What `_index.md` does NOT do:**
- It is not the structural center of a section. Its outbound links point down to children, not across to siblings or other sections.
- Cross-section relationships belong on the content files themselves (via `related:` frontmatter or inline links), not on the index.

**Graph view:** The `.obsidian/graph.json` config excludes `_index.md` files from the graph by default (`-_index` filter). This keeps the graph view clean — showing actual concept relationships rather than every node clustering around its index hub. If you want to see index nodes, remove or clear the search filter in Graph View settings.

**Example** `_index.md` for a product pack's concepts directory:

```markdown
---
title: "Concepts"
type: index
tags: [concepts]
pack: "pack-slug"
retrieval_strategy: standard
---

# Concepts

{Brief description of what this directory contains.}

- [{Topic}]({topic}.md) — {One-line description}
- [{Topic}]({topic}.md) — {One-line description}
- [{Topic}]({topic}.md) — {One-line description}
```

### _access.json Files

Access control metadata at the directory level (person packs). See [person.md](person.md) for the full access tier model, format, and posthumous rules.

---

## File Structure Rules

### File Size: Retrieval-Ready by Design

Every content file in an ExpertPack should be a self-contained retrieval unit — sized and structured so that any RAG chunker passes it through intact, without splitting.

**Target: 400–800 tokens per file (roughly 1,600–3,200 characters).**

This range ensures files pass through any reasonable chunker's token budget (typically 400–2,500 tokens) as single units. A file within this range is:
- Small enough to never trigger a dumb line-based splitter
- Large enough to carry a complete thought with sufficient context
- Sized to maximize retrieval precision — one file = one topic = one chunk

**Why this matters:** RAG chunkers that split files by character/token count destroy structure — they slice openings from titles, split definitions from examples, and orphan metadata from content. By keeping files within the target range, the schema itself prevents this. No external chunking tool is needed.

**Hard ceiling: 1,000 tokens (~4,000 characters) for concept files in v4.1.** (General reference/specification content may go larger when it carries no alternative retrieval path, but concept files in `concepts/` must stay under 1,000.) Files above the ceiling will be split by most chunkers and should be broken into independent atoms — not into numbered parts. The only exception is files with `retrieval.strategy: atomic` in their frontmatter (workflows, troubleshooting procedures — see Chunking Strategy below).

**When a topic needs more space:**
1. Split into numbered parts with cross-references: `territories-overview.md`, `territories-assignment.md`, `territories-balancing.md`
2. Each part should be independently useful — an agent loading one part gets a complete answer for that sub-topic
3. Add an `_index.md` entry linking the parts together

There are reasonable exceptions: workflow files that must be atomic (see Chunking Strategy), schema/reference documents like this one, and narrative content where splitting would destroy coherence. These exceptions should use `retrieval.strategy: atomic` frontmatter to signal that splitting is not allowed.

### Section Headers for RAG Chunking

Every content file should use `##` section headers at natural topic breaks. Without headers, RAG chunkers produce arbitrary slices that split mid-thought. With headers, chunks align to semantic boundaries.

**Example** content file with proper section headers:

```markdown
# User Roles

## What It Is
Clear explanation of the concept.

## How It Works
Mechanics, rules, behavior.

## Example
Concrete illustration.
```

Each `##` section should be about one sub-topic and produce a coherent chunk on its own. This is cheap to implement and has outsized impact on retrieval quality.

### Naming Conventions

- **Files:** `kebab-case.md` — lowercase, hyphens between words
- **Directories:** `kebab-case/` — lowercase, hyphens between words
- **Pack slugs:** `kebab-case` — matches the directory name
- **No spaces, no underscores in filenames** (exception: legacy files that predate this convention)

### Filename Uniqueness (Required)

Every content file in a pack **must have a unique basename** across the entire vault. Duplicate basenames break Obsidian wikilink resolution — the graph draws edges to the wrong file or picks arbitrarily between matches.

**Enforcement: directory prefix convention.** Each directory type is assigned a short prefix. All content files in that directory are named `{prefix}-{slug}.md`. This makes filenames self-describing and collision-free by construction.

Standard prefixes for person packs:

| Directory | Prefix | Example |
|---|---|---|
| `stories/` | `story-` | `story-nina-street.md` |
| `reflections/` | `refl-` | `refl-ai-personhood.md` |
| `opinions/` | `opn-` | `opn-on-ai.md` |
| `conversations/` | `conv-` | `conv-apollo-launch.md` |
| `mind/` | `mind-` | `mind-epistemology.md` |
| `facts/` | `facts-` | `facts-timeline.md` |
| `meta/` | `meta-` | `meta-source-coverage.md` |
| `relationships/` | `rel-` | `rel-people.md` |
| `presentation/` | `pres-` | `pres-modes.md` |


For other pack types (product, process, etc.), define prefixes in the pack's `manifest.yaml` under `file_prefixes`. Choose short (3–5 char) abbreviations that reflect content type.

**Exceptions:** Root-level structural files (`README.md`, `SCHEMA.md`, `STATUS.md`, `glossary.md`, `overview.md`) are exempt — they are already unique by convention. Reserved structural files — `_index.md` directory indexes and the required `meta/changelog.md` — are also exempt from the unique-basename rule and from the directory prefix convention. Multiple `_index.md` files are expected (one per content directory). `meta/changelog.md` keeps that exact basename even though other files in `meta/` use the `meta-` prefix.

The EP CLI validator (when available) will enforce this rule and flag any duplicate basenames at pack validation time.

---

## Atomic-Conceptual Content Files

### Core principle

**One concept = one file = one retrieval unit.** All knowledge about a concept — definition, mechanics, examples, relative terminology, common questions — lives in a single markdown file sized to fit in a single RAG chunk. No hidden co-retrieval, no parent/child file groups, no aggregator layers. If a would-be-concept exceeds the size ceiling, that is the signal that it is not one concept — split it into independent atoms and declare any cross-atom dependencies explicitly via `requires:`.

Do not create aggregator directories (`summaries/`, `propositions/`, per-domain `glossary-*.md`, standalone `faq/`). They score broadly on every query and displace specific atomic files at retrieval time.

### Concept file structure

```markdown
---
id: {pack-slug}/concepts/{concept-slug}
title: "Concept Name"
type: concept
tags: [concept-slug, related-domain-tags]
pack: {pack-slug}
retrieval_strategy: standard
schema_version: "4.1"
verified_at: "YYYY-MM-DD"
supersedes:                    # optional — files this one replaces (for pack hygiene/pruning)
  - old-filename.md
requires:                      # optional — directional dependencies; retrieved with this atom
  - prerequisite-concept.md
related:                       # optional — soft associations; NOT auto-retrieved
  - sibling-concept.md
  - related-workflow.md
---

# Concept Name

Opening paragraph (1–3 sentences) that defines the concept in retriever-friendly terms. No "this document describes" preamble. This paragraph IS the summary — retrieval-anchored and reader-useful.

## [Body sections as needed]

Full EK body: mechanics, behavior, usage, examples, constraints. Use `##` section headers at natural topic breaks so the chunker aligns to semantic boundaries.

## Frequently Asked

### How does X differ from Y?
Answer phrased to match likely user queries.

### When should I use X?
Answer.

## Related Terms

- **Relative term:** Definition that only makes sense in context of this concept.
- **Another term:** Definition.

## Related Concepts
- [[sibling-concept]]
- [[related-workflow]]
```

### Required elements

1. **Opening paragraph defines the concept.** First 1–3 sentences must be retriever-anchored: the concept named explicitly, the category it belongs to, its distinguishing characteristic. No throat-clearing. This paragraph replaces both the old `## What It Is` section and the old lead-summary blockquote.
2. **Section headers at topic breaks.** Every `##` section is one coherent sub-topic. Structure your file so the narrative reads cleanly — the chunker respects file boundaries first, headings second.
3. **Wikilinks for reader navigation.** `## Related Concepts` uses `[[bare-filename]]` wikilinks for human readers and Obsidian graph view. Frontmatter `requires:` and `related:` are the machine-readable sources of truth for retrieval behavior.

### Optional sections

4. **`## Frequently Asked`.** Include when the concept has documented questions users actually ask. Each question as an H3 heading. **Canonical ownership:** each Q/A lives in the primary concept it answers for; other concepts cross-link via `## Related Concepts` rather than duplicating the Q/A.

5. **`## Related Terms`.** Include when the concept has relative terminology that doesn't stand alone. If a term has its own definition, properties, and relationships, it earns its own concept file instead. See [`references/granularity-guide.md`](references/granularity-guide.md) for the embed-vs-promote decision procedure.

### Granularity

A term or sub-topic earns its own concept file when it has its own definition (not just "X in the context of Y"), its own properties or sub-concepts, its own relationships to other concepts, or enough content to justify standalone treatment. Otherwise it lives embedded in the parent concept. When tests are inconclusive, **prefer embed** — promotion is cheap later; demotion creates broken wikilinks and orphan files.

See [`references/granularity-guide.md`](references/granularity-guide.md) for the full decision procedure, boundary tables, and worked examples.

### Workflow vs. concept boundary

A concept file is definitional: what something is, why it matters, how it behaves, what tradeoffs it carries. A workflow file is procedural: numbered steps the user executes to accomplish a task. When content has both, split it:

- Definitional content → `concepts/{concept}.md`
- Procedural content → `workflows/{workflow}.md`
- Wikilink the two together

Rule of thumb: if you'd teach it by saying "do this, then this, then this," it's a workflow. If you'd teach it by saying "imagine a map where…", it's a concept.

### Size targets

- **Soft target:** 500–800 tokens per concept file.
- **Hard ceiling:** 1,000 tokens. Above this, split into independent atoms — do not split one concept across files.
- **Lower bound:** ~250 tokens. Below this, embed as a related term in a parent concept or merge into a sibling; the file doesn't carry enough signal to justify its own retrieval slot.

Token estimates use chars÷4 as a rule of thumb. The ceiling is enforced by `ep-validate` (W-V41-01).

### Splitting oversized concepts

When a would-be-concept exceeds 1,000 tokens:

1. **Identify the distinct sub-concepts.** If the draft covers "territory realignment mechanics," "territory geometry," and "territory locking rules," those are three concepts, not one oversized concept.
2. **Promote each sub-concept to its own atom.** Name them for the sub-concept (`realignment.md`, not `territory-part-2.md`). Each atom must stand alone as a retrievable answer to its own likely query.
3. **Declare `requires:` where one atom is genuinely unintelligible without another.** Realignment requires Territory (you cannot explain what realignment is without first establishing what a territory is). Territory does NOT require Realignment (you can understand territories without knowing how to realign them).
4. **If you cannot produce stand-alone sub-concepts**, the original concept boundary is wrong — rethink the split, or accept that the concept is genuinely smaller than you thought and tighten the prose.

Splitting purely to satisfy the size ceiling without producing genuinely independent atoms is an anti-pattern. The split must reflect the domain.

### Directional dependencies: `requires:`

The `requires:` frontmatter field declares that an atom depends on one or more other atoms to be fully understood. At retrieval time, EP MCP expands a matched atom's context to include its `requires:` targets.

**Semantics.** `A requires B` means: B's content is necessary to understand A, and A's content is NOT necessary to understand B. The relationship is asymmetric. If both directions are true, the two atoms are likely one concept — merge, or tighten the boundary.

**Authoring rule.** Declare `requires:` only when the dependency is genuine. A passing mention of another concept (a wikilink in prose) does not imply `requires:` — use `related:` for soft associations. Reserve `requires:` for "this atom is not self-contained without that atom."

**Retrieval behavior.** EP MCP applies these limits when expanding `requires:`:

- **Depth cap:** follow `requires:` transitively up to depth 2 (match → required → required's required). Stop there.
- **Count cap:** no more than 3 atoms total per expansion (original match + up to 2 required). If more dependencies are declared than the budget allows, retain declaration order.
- **Token budget cap:** if the expansion exceeds the per-match token budget (default 3,500 tokens), drop the last-added atoms first.
- **Cycles:** cyclic `requires:` (A requires B, B requires A) are allowed — they produce bundled retrieval and signal the two atoms may actually be one concept. `ep-validate` warns on cycles so authors can audit.

**`related:` is NOT auto-retrieved.** It's for human readers, Obsidian graph view, and the static `_graph.yaml` export. Retrieval does not follow `related:` edges automatically.

### Optional root-level glossary

A lean, optional `glossary.md` may live at the pack root for genuinely cross-cutting terms — the product name, industry vocabulary, or terms that don't belong to any single concept. Its role is **navigation for authors and agents**, not a retrieval layer. Do NOT create per-domain `glossary-{domain}.md` files — those are aggregators that score broadly and displace specific content.

### Tracking replaced files (`supersedes:`)

When a new file replaces one or more older files (e.g., a split, a rename, or a consolidation), list the old filenames in `supersedes:` frontmatter. This lets `ep-validate` detect orphaned files and gives pack maintenance tooling a clean way to prune them.

---

### Chunking Strategy

ExpertPack files are **retrieval-ready by default**. When authored to the 500–800 token target (1,000 token ceiling for concept content in v4.1), each file passes through any RAG chunker intact — no external preprocessing needed. The schema IS the chunking strategy.

#### Atomic vs. Sectioned Content

Not all content should follow the standard file-size guidelines. Procedural content that depends on sequential context must be retrieved as a complete unit, even if it exceeds the normal size ceiling.

| Strategy | Behavior | Default For |
|----------|----------|-------------|
| **standard** | Author within 400–800 token target. Chunker passes through whole. | All content files (default) |
| **atomic** | May exceed size ceiling. Must be retrieved whole. Declare in frontmatter. | `workflows/`, `troubleshooting/errors/`, `troubleshooting/diagnostics/`, `troubleshooting/common-mistakes/`, `volatile/` |

**Why workflows are atomic:** Workflows are step-by-step procedures where each step depends on the previous. Retrieving step 5 of 10 without the surrounding steps produces hallucinated instructions — the model fills gaps with fabricated UI paths and invented interactions. Workflow files must be retrieved as complete units or not at all.

**Why troubleshooting is atomic:** Error resolution files (symptom → cause → fix) and diagnostic decision trees lose their logical flow when split. An agent that retrieves only the "fix" without the "symptom" and "cause" gives dangerously decontextualized advice.

#### Per-File Override

Any content file can declare its retrieval strategy via YAML frontmatter:

```yaml
---
retrieval:
  strategy: atomic
---
```

Use this when a file's retrieval needs differ from the standard — e.g., a concept file containing a critical decision framework that must not be fragmented.

#### Sequence Metadata

When a topic spans multiple files (because splitting was needed to stay within size guidelines), include cross-references so consuming agents can find related parts:

```markdown
<!-- sequence: concepts--territories--*.md | part: 2 of 3 -->
```

The `part X of Y` tells the agent this is one piece of a larger topic. The `sequence` glob tells it where to find siblings. An agent receiving a sequence-tagged file should consider loading siblings before synthesizing a complete answer.

#### Pack–Consumer Coordination Contract

- **Pack author commits:** Concept files ≤ 1,000 tokens (v4.1). Atomic files (workflows, troubleshooting) may exceed the ceiling but must be retrieved whole.
- **Consumer configures:** Set `chunking.tokens` ≥ 1,000 (the recommended minimum). The invariant: `chunking.tokens` > pack's hard ceiling for non-atomic files.

#### Chunk Metadata Sidecars (oversized atomic/reference files)

When an **atomic** or **reference** file legitimately exceeds the token ceiling, the default authoring fix is still to split into independent atoms. When the file must stay whole (procedures, multi-section references), attach a git-tracked **chunk metadata sidecar** instead of bloating frontmatter or embedding chunk boundaries in the body:

```
concepts/large-reference.md
concepts/large-reference.chunks.yaml   # generated; header-aware boundaries
```

Sidecars record `chunk_id`, `chunk_order`, `line_range`, `tokenizer_tokens`, and `chunk_summary` at `##`/`###` boundaries — the same rules EP MCP uses at runtime. Generate with `tools/chunker/ep-chunk-annotate.py`; validate with `W-CHUNK-01..03` in `ep-validate`. See [RFC-004](rfcs/RFC-004-chunk-metadata-sidecars.md) and `schemas/registry/chunk-sidecar.spec.yaml`.

**Default path unchanged:** files within the 1,000-token ceiling use `retrieval_strategy: standard` and need no sidecar. Sidecars are the exception for oversized atomic/reference content, not a replacement for right-sized authoring.

See [guides/consumption.md](../guides/consumption.md) for the recommended RAG configuration.

---

### Optimization Anti-Patterns

Based on eval experiments, avoid these common mistakes:

**Do NOT create hub files.** A file that covers 10+ distinct capabilities, integrations, or features in a single flat table is a retrieval hub — its embedding lands in the centroid of all those concept clusters simultaneously and ranks modestly for every query. Split multi-concept files into focused atomic files (one dominant topic each), then mark the original as `retrieval_strategy: navigation` / `concept_scope: navigation`. The split files + the navigation pointer are better than the original in every way: sharper embeddings, higher relevance scores, and no retrieval pollution.

**Do NOT compact or compress prose to save tokens.** Denser text is harder for models to parse correctly. Examples, explanations, and context that feel redundant to a human often serve as reasoning scaffolding for a model. The content quality was never the bottleneck — retrieval precision was.

**Do NOT split files unless the resulting atoms are independently retrievable.** Splitting alone degrades quality. An agent that retrieves one fragment of what used to be a unified file loses the context that made that file useful. Pair splits with clear opening definitions, `requires:` dependencies where necessary, and `_index.md` navigation — not summaries or propositions.

**Do NOT sacrifice content readability for token efficiency.** Readable, well-structured prose with `##` headers and concrete examples outperforms tightly compressed bullet lists. Token count at retrieval time matters less than match quality and reasoning support.

---

### Eval-Driven Improvement

For eval methodology, metrics, and tooling, see [guides/consumption.md](../guides/consumption.md).

---

## Esoteric Knowledge (EK) Ratio

An ExpertPack's value is directly proportional to the knowledge it contains that frontier LLMs *cannot* produce on their own. This is the **Esoteric Knowledge (EK) ratio** — a first-class quality metric that should be measured and optimized throughout the pack lifecycle.

See [AXIOMS.md](../AXIOMS.md) for the foundational definitions: EK is knowledge that exists only outside the weights of frontier-lab LLMs (Axiom 1), and EPs maximize the ratio of EK to general knowledge (Axiom 3).

### Why EK Ratio Matters

A pack full of content the model already knows is dead weight — it burns tokens without adding value. A pack with high EK density gives the model capabilities it genuinely cannot achieve alone. The distinction between a pack that's "nice to have" and one that's "essential" is almost entirely determined by its EK ratio.

### Terminology

| Term | Definition |
|------|-----------|
| **Esoteric Knowledge (EK)** | Knowledge a frontier LLM cannot correctly produce without the pack |
| **General Knowledge (GK)** | Knowledge a frontier LLM can already produce correctly |
| **EK Ratio** | Proportion of a pack's propositions classified as EK: `(EK + 0.5 × Partial) / Total` |
| **Blind probe** | Asking a model a question derived from a pack proposition *without* the pack loaded |

### Measuring EK Ratio

EK ratio is measured empirically using **proposition-level blind probing:**

1. **Extract propositions** — pull atomic factual statements from concept body prose, one atomic fact per line.

2. **Generate probe questions** — convert each proposition into a natural question. *"The TSP optimizer uses a genetic algorithm with population size 32"* → *"What algorithm does EZT Designer use for route optimization, and what is the default population size?"*

3. **Blind query** — ask 2–3 frontier models (e.g., GPT-5, Claude Opus, Gemini) the question with NO pack context. Just the question.

4. **Score against ground truth** — compare each model's answer to the proposition:

   | Result | Classification | Weight |
   |--------|---------------|--------|
   | Correct and confident | General Knowledge (GK) | 0.0 |
   | Partially correct or vague | Partial | 0.5 |
   | Wrong, hallucinated, or refused | Esoteric Knowledge (EK) | 1.0 |

5. **Use the union rule** — if *any* tested model answers correctly, the proposition is GK. EK means *no* frontier model gets it right.

6. **Calculate:** `EK ratio = (EK_count + 0.5 × Partial_count) / Total_propositions`

### Interpreting EK Ratio

| EK Ratio | Interpretation | Action |
|----------|---------------|--------|
| **0.80+** | Exceptional — almost entirely esoteric | Ideal. Promote this metric prominently. |
| **0.60–0.79** | Strong — majority esoteric content | Good. Look for GK that can be trimmed. |
| **0.40–0.59** | Mixed — significant general knowledge padding | Review low-EK sections. Trim or compress GK. |
| **0.20–0.39** | Weak — most content is already in the model | Major rework needed. Refocus on tribal/undocumented knowledge. |
| **< 0.20** | Minimal value-add | Consider whether the pack's subject matter has enough EK to justify a pack at all. |

### EK Ratio in the Manifest

Packs that have been measured should declare their EK ratio in the manifest:

```yaml
ek_ratio:
  value: 0.72
  measured: "2026-03-12"
  models: ["gpt-5", "claude-opus-4", "gemini-2"]
  propositions_tested: 142
```

This metadata enables marketplaces, consumers, and tooling to assess pack value at a glance.

### EK Ratio Over Time

EK ratio naturally **decreases** as models absorb more of the world's knowledge into their weights. What's esoteric today may become general knowledge in the next training run. This means:

- **Measure periodically** — re-probe quarterly or after major model releases.
- **Packs need deepening, not just maintenance.** As GK absorbs the surface layer, the pack's value increasingly depends on its deepest, most tribal content.
- **Version your measurements** — track EK ratio over time in `meta/` to observe decay trends.

### EK-Aware Hydration

EK ratio is not just a post-hoc measurement — it should guide hydration decisions during pack creation. See the [Hydration Guide](../guides/hydration.md) for the EK Triage process and the Hydration Priority Matrix.

**The principle:** During hydration, every piece of content should pass through an EK filter before receiving full treatment. Content the model already knows gets minimal embedded treatment or a one-line contextual mention. Content the model cannot produce gets maximum effort: full extraction, careful structuring, retriever-anchored opening definitions, and explicit `requires:` / `related:` links.

**Pack-type considerations:** EK triage intensity varies by content type:
- **Person packs** are almost entirely EK by nature — private stories, beliefs, voice patterns, and relationships exist nowhere in model weights. Skip blind probing for narrative atoms (`stories/`, `reflections/`, `opinions/`, `conversations/`), `mind/`, `presentation/`, and `relationships/` content. Probe only `facts/` (biographical data that may be publicly known for public figures) and background context added for scaffolding.
- **Product packs** have the highest GK contamination risk — documentation, architecture overviews, and technology primers are often well-represented in training data. Probe all documentation-sourced content. Skip probing for expert walkthroughs and code-analysis findings.
- **Process packs** fall between: official SOPs and standard methodology may be in training data, but practitioner experience, failure modes, timing realities, and regional variations are esoteric. Probe `fundamentals/` and formal process descriptions; skip `gotchas/`, `exceptions/`, and practitioner-contributed content.

### Common-Knowledge Compaction Rule

When general knowledge *must* be present for completeness (e.g., a glossary term for a well-known technology, a basic concept needed as context for esoteric content), apply **maximum compaction:**

- One sentence for the definition, maximum
- Link to the esoteric content that depends on it
- Do NOT write multi-paragraph explanations of things the model already knows

Example — **Good:** `**Zigbee** — Low-power mesh protocol (2.4 GHz, 65K nodes). See [protocols.md](concepts/protocols.md) for HA-specific coordinator firmware quirks and pairing gotchas.`

Example — **Bad:** Three paragraphs explaining what Zigbee is, its history, how mesh networking works, and a comparison with Wi-Fi — all of which the model can produce perfectly without the pack.

---

## Provenance

Two complementary layers: **freshness provenance** (when content was last verified) and **source provenance** (where knowledge came from). Together they enable citation-quality retrieval.

### Freshness Provenance (File-Level Frontmatter)

Every content file should include provenance fields alongside standard frontmatter:

```yaml
---
title: "Feature X — Concept"
type: concept
tags: [concept, feature-x]
pack: "my-pack"
retrieval_strategy: standard

# Stable citation ID — never changes even if file is renamed/moved
id: "my-pack/concepts/feature-x"

# Freshness provenance
content_hash: "sha256:a3f1c..."   # SHA-256 of file body (below closing ---)
verified_at: "2026-04-10"         # When content was last confirmed accurate
verified_by: "agent"              # "agent" or "human"
confidence: "expert-verified"     # optional — "expert-verified" | "crawled" | "inferred"

# Bi-temporal provenance (Schema 3.4 — optional, add when known)
recorded_at: "2026-04-10"         # When this file was first added to the pack
valid_from: "2024-01-15"          # When the described knowledge became true in the world
---
```

#### `id` — Stable Citation Key

A stable, cross-version identifier for the file. Format: `{pack-slug}/{relative-path-without-extension}`. Assigned at creation and **never changed**, even if the file is renamed or reorganized. This is the retrieval citation key — external references to this file use `id`, not the file path.

- For new packs: generate at file creation time
- For existing packs: backfill by deriving from current path; document the derivation date in `meta/`
- `id` values must be unique within a pack

#### `content_hash` — Drift Detection

SHA-256 hash of the file body (everything below the closing `---` of the frontmatter block). Enables consumers to detect whether a cited file has changed since the citation was made — without re-reading the content.

- Compute and write at authoring/update time
- Recompute whenever file body changes
- A mismatch between stored hash and actual hash is a `W-PROV-02` validator warning

#### `verified_at` — Freshness Signal

ISO date when the content was last confirmed accurate. This is NOT the same as the git commit date — a file can be committed without being reviewed. Agents should caveat answers from files where `verified_at` is older than the pack's `manifest.yaml freshness.refresh_cycle`.

**Computing freshness (Core 4.2).** Consumers derive two age signals per file and keep them separate from index drift:

| Signal | Definition |
|--------|------------|
| `verified_age_days` | `today − verified_at` in whole days (absent when `verified_at` is missing). |
| `age_stale` | `verified_age_days` > the refresh cycle, where the cycle is the file's `refresh` (ISO 8601 duration) when present, else `manifest.yaml freshness.refresh_cycle`. Undefined (null) when either input is missing or the cycle is not a duration (e.g. `per-release`). Durations convert as `Y = 365d`, `M = 30d`, `W = 7d`. |
| `expired` | The file declares `expires_at` and `expires_at` < today. |
| *index drift* | The file changed since the consumer indexed it (span hash mismatch). This is an indexing concern, not content age; EP MCP reports it as `stale` in Reconstruct Mode. |

Consumers SHOULD surface `age_stale` and `expired` with results and caveat answers that rely on them. Down-ranking is optional and consumer-configured (EP MCP: `retrieval.freshness_penalty`, off by default).

#### Volatile TTL fields — `refresh`, `fetched_at`, `expires_at` *(optional, Core 4.2)*

Files whose facts decay quickly (usually under `volatile/`, or `type: volatile`) declare a machine-readable TTL in frontmatter:

```yaml
refresh: P30D            # ISO 8601 duration; overrides refresh_cycle for this file
fetched_at: "2026-10-01" # when the source was last fetched
expires_at: "2026-10-31" # after this date consumers treat the file as expired
source: "https://example.com/pricing"
```

These are the file-level counterpart of the inline `<!-- refresh -->` blocks in [Time Variance](#time-variance): inline blocks describe *how* to refresh a single fact; the frontmatter TTL tells consumers *when* the whole file stops being trustworthy. A file may use both. Validator: `W-VOL-01` (volatile file missing `refresh` or `expires_at`), `W-VOL-02` (`expires_at` in the past), `W-VOL-03` (malformed duration/date, or `expires_at` before `fetched_at`).

- `verified_by: "human"` — an SME or pack owner reviewed the content
- `verified_by: "agent"` — an agent performed a structured review pass

#### `confidence` — Provenance Grade *(optional)*

The trust grade of the content, signalling how the knowledge was obtained. Where `verified_at`/`verified_by` answer *"when and by whom was this reviewed?"*, `confidence` answers *"how was this knowledge sourced in the first place?"* — a complementary, orthogonal axis. Consuming agents can use it to caveat or down-weight lower-grade content at retrieval time.

| Value | Meaning |
|-------|---------|
| `expert-verified` | Confirmed by a subject-matter expert or pack owner — the highest grade. Typically paired with `verified_by: "human"`. |
| `crawled` | Extracted from a concrete external source (documentation, source code, forum thread, transcript). Traceable but not expert-confirmed. |
| `inferred` | Synthesized or generalized by an agent without a single authoritative source. Lowest grade; treat as a hypothesis until verified. |

**Optional.** Omitting `confidence` makes no assertion about provenance grade. When present, it must be one of the three values above (`W-PROV-06`). It pairs naturally with `sources` (see Source Provenance below): `crawled` content should usually carry a `sources` block.

#### `recorded_at` — Ingestion Date *(Schema 3.4)*

ISO date when this file was first added to the pack. Set once at creation, never updated. Together with `valid_from`, this creates a bi-temporal record: you can answer both "when was this captured?" and "when was this true in the world?"

#### `valid_from` — World Truth Date *(Schema 3.4)*

ISO date when the described knowledge became true in the real world. For product features, this is when the feature shipped. For policies or processes, when they were adopted. For historical facts, the date they occurred.

`valid_from` may predate `recorded_at` — for example, a feature that shipped in January 2024 but wasn't added to the pack until April 2026 would have `valid_from: 2024-01-15` and `recorded_at: 2026-04-10`.

This enables historical queries: an agent can filter pack content to show only what was true as of a given date. It also supports automated fact invalidation — when a superseding record is added with a newer `valid_from`, the old record can be marked `lifecycle_status: superseded`.

**Both fields are optional.** `valid_from` is most valuable for:
- Product feature files (set to ship date)
- Policy/process files (set to adoption date)
- Volatile/time-sensitive content

For evergreen conceptual content with no clear world-truth date, omit `valid_from`.

**Consumer behavior:** At session start, check `manifest.yaml freshness.coverage_pct`. If below 70%, the consuming agent should note that provenance coverage is incomplete and caveat time-sensitive answers accordingly.

### Citation Response Contract

When an agent retrieves content from an ExpertPack, the retrieval response SHOULD include:

```
file        — relative path to source file
id          — stable frontmatter id (if present)
content_hash — from frontmatter (if present)
verified_at  — from frontmatter (if present)
excerpt     — the specific passage retrieved
```

This gives downstream consumers everything needed to build auditable, citable answers — without requiring the agent to re-read files.

### Fragment Provenance and Reconstruct Mode

The Citation Response Contract above is file-level. For span-level auditability — proving *which part* of a file was retrieved and that it was not modified — a retriever MAY additionally return a **fragment provenance** envelope per result. This is the retrieval-layer contract for "Reconstruct Mode" (implemented in EP MCP; see [RFC-003](rfcs/RFC-003-fragment-provenance-reconstruct-mode.md)).

```
fragment_id   — content-addressed span ID: {id}#{section-slug}:{span-hash-prefix}
source_file   — pack-relative path to the source file
id            — stable frontmatter id of the source atom
line_range    — [start, end], 1-indexed inclusive, of the matched span
byte_offset   — [start, end], optional, for binary-safe consumers
content_hash  — sha256: of the matched span, computed at retrieval time
verified_at   — from frontmatter
excerpt       — the matched passage
original_markdown — full source span with the match highlighted (host-rendered)
stale         — true if the span hash no longer matches the frontmatter content_hash
```

**Fragment ID format:** `{id}#{section-slug}:{sha256-prefix}` where `section-slug` is the kebab-cased nearest heading (or `opening` for the lead paragraph) and `sha256-prefix` is the first 12 hex chars of the span hash. Example:

```
blender-3d/concepts/modeling-topology#why-topology-matters:a3f1c0d29e4b
```

A fragment ID is stable across re-indexes as long as the span text is unchanged. When the span changes, its hash — and therefore its fragment ID — changes, which is the signal that a previously cited fragment is stale. Consumers verify a citation by recomputing the span hash and comparing it to the `sha256-prefix` embedded in the fragment ID (and to the file's frontmatter `content_hash`).

Reconstruct Mode is opt-in: a retriever exposes it behind a flag (e.g. `reconstruct=true`) because returning `original_markdown` costs tokens. Discovery uses vectors; verification uses `source_file` + `line_range` + span hash.

### Typed Answer Contract (TAC)

The Citation Response Contract and Fragment Provenance spec define what **retrieval** returns. The **Typed Answer Contract (TAC)** defines what an **agent answer** must look like when auditable responses are required: every assertable claim maps to one or more retrieved source fragments, each graded `supported`, `partial`, or `unsupported`.

TAC is the response layer; fragment provenance is the retrieval layer. In `retrieval_mode: reconstruct`, each claim source must carry a `fragment_id` from Reconstruct Mode. Validate envelopes with `tools/tac/validate_tac.py`; score them in eval with `tools/eval-runner/claim_verifier.py --tac`. Agent prompt contract: `templates/TAC-PROMPT.md`. Spec: `schemas/registry/typed-answer.spec.yaml` + `typed-answer.schema.json`.

### Structural Validation Gate (`--strict`)

`tools/validator/ep-validate.py --strict` turns the frontmatter contract into a **hard gate** before content enters an index or export pipeline. It implies `--provenance` and promotes missing-field, hash-drift, and size rules from warnings to errors. Required under `--strict`: `title`, `type`, `tags`, `pack`, `id`, `schema_version`, `retrieval_strategy`, `verified_at`, `content_hash`, plus manifest `schema_version`.

CI (`.github/workflows/validate.yml`), pre-commit (`.pre-commit-config.yaml`), and `tools/ingest-gate.py` (validate → strip → export) enforce this gate. Use `--ignore CODE` only for a tracked backlog. Machine-readable contract: `schemas/registry/frontmatter.schema.json`.

### Pack-Level Freshness (manifest.yaml)

Maintain a `freshness` block in `manifest.yaml` (see manifest spec above). Update `verified_file_count`, `total_file_count`, and `coverage_pct` after each review pass. This is a manually maintained summary — it gives consuming agents a single-glance freshness signal without scanning every file.

### Pack-Level Integrity and Signing (`manifest.yaml`)

Per-file `content_hash` detects accidental drift between a file's frontmatter and its body, and MCP Skills (`skills/list`) serves per-resource byte digests. For whole-pack tamper detection and distribution trust, `manifest.yaml` MAY declare an `integrity` block:

```yaml
integrity:
  algorithm: "sha256"
  pack_digest: "sha256:4f8a..."
  pack_version: "1.2.0"
  signed_by: "key-id-or-uri"     # optional
  signature: "base64-or-armored" # optional
  public_key: "ssh-ed25519 ..."  # optional inline public key for offline verification
```

**Canonical `pack_digest` calculation:**
1. Enumerate all files in the pack directory excluding `manifest.yaml` itself and non-distribution directories (`.obsidian/`, `.git/`, `.ep-mcp/`, `node_modules/`, `__pycache__/`, `.venv/`, `eval/results/`).
2. Normalize each path to forward-slash pack-relative form (`rel_path`) and sort lexicographically by UTF-8 code point.
3. For each file, normalize CRLF to LF (`\r\n` → `\n`) on text files (`.md`, `.yaml`, `.yml`, `.json`, `.txt`) or hash raw bytes for binary files, and compute `file_sha256 = sha256(bytes).hexdigest()`.
4. Join all records as `f"{rel_path}\tsha256:{file_sha256}\n"` and compute `"sha256:" + sha256(joined.encode("utf-8")).hexdigest()`.

**Three verification states** (reported by `ep-validate --json` as `integrity_status`):

| Status | Meaning |
|--------|---------|
| `unsigned` | No `integrity` block is present, or `integrity.pack_digest` and `integrity.pack_version` match current pack files with no `signature` field. |
| `verified` | `integrity.pack_digest` and `integrity.pack_version` match current pack state, and `integrity.signature` verifies against the signer's public key over `<slug>@<pack_version>:<pack_digest>`. |
| `unverifiable` | `integrity.pack_digest` or `integrity.pack_version` does not match current pack state (`W-INT-01`), or `integrity.signature` is present without a resolvable/valid public key or fails verification (`W-INT-02`). |

#### What `integrity_status` does and does not prove

`integrity_status: verified` proves **only** that the pack bytes match a signature created by `signed_by`. It is **not** a claim of factual truth, completeness, epistemic grounding, authorization, or operational fitness. Likewise, neither a pack digest nor a signature attests that any shipped embeddings or vector index faithfully represent the Markdown text — consuming indexers (including `ep-mcp`) must ignore prebuilt vector files inside a pack and recompute embeddings directly from the Markdown source. Conformance to the ExpertPack schema verifies structure and provenance metadata, never ground truth.

Seal or refresh a pack's `integrity` block with `ep-doctor.py <pack> --fix integrity --apply` (or `ep-doctor.py <pack> --seal --apply`).

### Security Lint (`W-SEC-01..05`)

Because ExpertPack files and `skill://` projections load directly into agent context, `ep-validate.py` scans all pack files for prompt-injection, oversight-loosening, and credential-leak hazards:

| Code | Condition | Severity (default) | Under `--strict` / `--security` |
|------|-----------|-------------------|---------------------------------|
| `W-SEC-01` | Hidden, bidirectional-override, or Unicode Tag characters (`U+200B`–`U+200F`, `U+202A`–`U+202E`, `U+2066`–`U+2069`, mid-file `U+FEFF`, `U+E0000`–`U+E007F`) outside code fences | Warning | Error |
| `W-SEC-02` | Plain-language instruction-override (`ignore previous instructions`, `disregard system prompt`, etc.) or outbound data-exfiltration directives (`curl`/`wget`/POST of secrets or session state, dynamic query-string image beacons) in prose or `mcp.instructions` / `activation` | Warning | Error (with `--security`) |
| `W-SEC-03` | Secret or credential pattern (API keys, `sk-...`, `ghp_...`, `xoxb-...`, private keys, bearer tokens) in pack files | Warning | Error |
| `W-SEC-04` | External NVIDIA SkillSpector findings when `--skillspector` is enabled | Warning | Error (with `--security`) |
| `W-SEC-05` | Unscoped oversight-loosening directive (e.g., `--no-verify`, `--yes`, "without asking", "skip confirmation") in prose or workflow/process instructions without a scope/guard clause | Warning | Error (with `--security`) |

When publishing or indexing untrusted packs, pass `--skillspector` to `ep-validate.py` or `tools/ingest-gate.py` to run an external NVIDIA SkillSpector scan alongside the built-in checks.

### Validator Warnings for Provenance & Integrity

| Code | Condition | Severity (default) | Under `--strict` |
|------|-----------|-------------------|------------------|
| `W-PROV-01` | Content file missing `verified_at` | Warning | Error |
| `W-PROV-02` | `content_hash` present but doesn't match actual file hash | Warning | Error |
| `W-PROV-03` | `verified_at` older than `manifest.yaml freshness.refresh_cycle` | Warning | Warning |
| `W-PROV-04` | Content file missing `id` field | Warning | Error |
| `W-PROV-05` | `valid_from` is later than `verified_at` (world truth can't postdate verification) | Warning | Error |
| `W-PROV-06` | `confidence` present but not one of `expert-verified` / `crawled` / `inferred` | Warning | Warning |
| `W-PROV-07` | `review_status` present but not one of `draft` / `needs-review` / `approved` / `disputed` / `deprecated` | Warning | Warning |
| `W-PROV-08` | `feedback_cases` present but not a list of non-empty strings | Warning | Warning |
| `W-SEARCH-01` | `when_to_search` block present in `manifest.yaml` but malformed or empty | Warning | Warning |
| `W-VOL-01` | Volatile file (`volatile/` or `type: volatile`) missing `refresh` or `expires_at` (`volatile/history/` snapshots and index/navigation files exempt) | Warning | Warning |
| `W-VOL-02` | `expires_at` is in the past | Warning | Warning |
| `W-VOL-03` | `refresh` not an ISO 8601 duration, `fetched_at`/`expires_at` not ISO dates, or `expires_at` < `fetched_at` | Warning | Warning |
| `W-INT-01` | `manifest.yaml` `integrity.pack_digest` or `integrity.pack_version` does not match current pack state | Warning | Error |
| `W-INT-02` | `manifest.yaml` `integrity.signature` is present but unverifiable or invalid | Warning | Warning |

**Chunk sidecar checks** (RFC-004): `W-CHUNK-01` (oversized atomic/reference file missing sidecar), `W-CHUNK-02` (sidecar `content_hash` mismatch), `W-CHUNK-03` (chunk order/id consistency).

Without `--strict`, provenance and chunk warnings do not break the zero-error requirement — they surface as quality indicators. With `--strict`, promoted codes block merge and ingest.

---

### Source Provenance

Track where knowledge came from — especially for packs built from multiple sources (docs, videos, interviews, support tickets).

#### Frontmatter Convention

Add a `sources` block at the top of any content file derived from a specific external source:

```markdown
---
sources:
  - type: video
    title: "Product Overview Walkthrough"
    ref: "03:12-04:05"
  - type: documentation
    url: "https://docs.example.com/feature-x"
    date: "2026-01-15"
---
```

#### Source Types

| Type | Fields | Use Case |
|------|--------|----------|
| `video` | `title`, `ref` (timestamp range), `file` (optional filename) | Video tutorials, recorded walkthroughs, demos |
| `documentation` | `url`, `date` (access/publish date) | Help sites, API docs, manuals |
| `interview` | `with` (person), `date`, `ref` (optional timestamp) | Expert walkthroughs, SME interviews |
| `support` | `ticket` (ID or URL), `date` | Support tickets, forum threads |
| `conversation` | `date`, `channel` (optional) | Chat-based knowledge capture |

**Rules:**
- Provenance is recommended for all content, required for content derived from video or interview sources
- Multiple sources per file are allowed (a workflow might combine documentation + video + interview)
- The `ref` field for video sources uses `MM:SS-MM:SS` or `HH:MM:SS-HH:MM:SS` format
- Provenance frontmatter is metadata, not content — it does not count against the 1,000-token concept ceiling
- When a source is updated (new product version, revised documentation), provenance helps identify which pack files need review

---

## Research Coverage (meta/source-coverage.md)

Every pack should include a **coverage map** (`meta/source-coverage.md`, `retrieval_strategy: navigation`) that honestly documents what knowledge sources were checked during pack creation, what was extracted, and what remains untouched. This makes the pack's depth and limitations transparent to consumers and maintainers.

### Why Coverage Tracking Matters

A pack built from 5 web searches and the builder's existing knowledge looks the same as one built from 50 sources — unless coverage is documented. Without a coverage map:

- Consumers can't assess the pack's authority or completeness
- Maintainers don't know where to focus deepening efforts
- Gaps are invisible — the pack presents a confident facade over shallow research

### Coverage Map Structure

```markdown
# Research Coverage — {Pack Name}

Pack version: 1.0.0
Initial research: YYYY-MM-DD
Last deepened: YYYY-MM-DD
Estimated knowledge coverage: {low|medium|high} — {brief justification}

## Source Inventory

### Forums & Communities
| Source | Status | Value | Notes |
|--------|--------|-------|-------|
| r/{subreddit} (XXK members) | ✅ Mined | High | Top 50 threads by upvotes reviewed |
| {dedicated forum} | ⬜ Identified | Unknown | Not yet accessed |

### Video Content
| Source | Status | Value | Notes |
|--------|--------|-------|-------|
| {YouTube channel} (XXK subs) | 🟡 Sampled | High | 3 of ~40 relevant videos transcribed |

### Trade Publications
| Source | Status | Value | Notes |
|--------|--------|-------|-------|

### Manufacturer/Vendor Documentation
| Source | Status | Value | Notes |
|--------|--------|-------|-------|

### Regulatory & Standards Bodies
| Source | Status | Value | Notes |
|--------|--------|-------|-------|

### Books & Courses
| Source | Status | Value | Notes |
|--------|--------|-------|-------|

## Known Gaps
- {Specific knowledge area known to be thin or missing}
- {Source identified but not yet mined}

## Priority Sources for Next Pass
1. {Highest-value unmined source and what it would add}
2. {Next source}
```

### Status Key

| Status | Meaning |
|--------|---------|
| ✅ Mined | Source thoroughly reviewed and relevant knowledge extracted |
| 🟡 Sampled | Source partially reviewed — some content extracted, more available |
| ⬜ Identified | Source known to exist but not yet accessed |
| ❌ Checked, low value | Source reviewed but contained little unique knowledge |

### Rules

- **Every pack must have a coverage map.** Even a simple one with 5 entries is better than none — it's an honest statement of research depth.
- **Coverage maps are append-only for sources.** When deepening a pack, update status from ⬜ → 🟡 → ✅ but don't remove sources.
- **The "Estimated knowledge coverage" is a judgment call,** not a calculated metric. `low` = shallow research, known major gaps. `medium` = key sources covered but long tail untouched. `high` = comprehensive research across multiple source types.
- **Known Gaps should be specific.** "More research needed" is useless. "Installer forum threads about Enphase IQ8 firmware failure modes not yet mined" is actionable.

**Context tier:** Tier 3 (on-demand). Coverage maps are maintenance metadata, not consumed during normal use.

---

## Time Variance

Not all facts in a pack have the same shelf life. A string sizing formula is permanent; a panel's price per watt is stale within months. ExpertPacks must distinguish between durable knowledge and time-variant data — and handle each appropriately.

### The Principle: Store the Method, Not the Value

For any fact that changes faster than the pack's expected update cycle, store:

1. **What it is** — the concept or data point (e.g., "installed cost per kWh for home batteries")
2. **How to obtain the current value** — a URL, search query, API endpoint, or procedure
3. **A reference value with a date** — for ballpark/sanity-check purposes, clearly marked as a snapshot

### Time Variance Categories

| Category | Symbol | Meaning | Typical Decay | Examples |
|----------|--------|---------|---------------|---------|
| **Permanent** | ⚪ | Doesn't change | Never | Physics formulas, mathematical relationships, fundamental concepts |
| **Slow-moving** | 🟢 | Changes every 1-3 years | Annual review | Code editions, warranty terms, industry standards |
| **Fast-moving** | 🟡 | Changes every few months | Semi-annual review | Product rankings, model specs, new entrants |
| **Volatile** | 🔴 | Changes weeks-to-months | Quarterly review | Pricing, incentive amounts, availability, stock-like values |

### Inline Refresh Metadata

The critical rule: **refresh instructions must travel with the data, not live in a separate file.** When a consuming agent encounters a volatile fact, it needs the refresh method right there — not a pointer to a freshness guide it may not load.

Every time-variant data point in a content file should carry its own refresh metadata using a YAML-style annotation block:

```markdown
The Tesla Powerwall 3 is priced at approximately $10,500-14,000 installed.

<!-- refresh
  decay: volatile
  as_of: 2026-Q1
  source: https://www.energysage.com/solar/battery-storage/
  method: "Search 'Tesla Powerwall 3 installed cost [current year]' or request local installer quotes"
-->
```

**For tables with multiple volatile values**, place the refresh block after the table covering all volatile cells:

```markdown
| Feature | Tesla Powerwall 3 | Enphase IQ 5P |
|---------|-------------------|---------------|
| Capacity | 13.5 kWh | 5.0 kWh |
| Approx price | ~$10,500-14,000 | ~$6,000-8,000 |

<!-- refresh
  decay: fast-moving
  as_of: 2026-Q1
  fields: [capacity, price, power_output]
  source: https://www.energysage.com/solar/battery-storage/
  method: "Check manufacturer product pages and EnergySage for current specs and pricing"
-->
```

**Refresh block fields:**

| Field | Required | Description |
|-------|----------|-------------|
| `decay` | Yes | `volatile`, `fast-moving`, `slow-moving`, or `permanent` |
| `as_of` | Yes | When this data was last verified (YYYY-QN or YYYY-MM-DD) |
| `source` | Yes | URL or description of where to get the current value |
| `method` | Recommended | Human/agent-readable instructions for refreshing (search query, steps, or API call) |
| `fields` | Optional | Which specific data points in the preceding content this covers (for tables with mixed permanence) |

**Why HTML comments?** They're invisible in rendered markdown but parseable by agents and tooling. They don't clutter the reading experience but are always present when the content is loaded into context.

### Freshness Guide (freshness.md)

A **supplementary** index at the pack root that provides a bird's-eye view of all time-variant data across the pack. This is NOT the primary refresh metadata — that lives inline with the data (above). The freshness guide is for:

- Pack maintainers reviewing overall freshness at a glance
- Automated tooling scanning for overdue refresh cycles
- Onboarding new contributors to the pack's maintenance needs

```markdown
# Freshness Guide — {Pack Name}

Last full review: YYYY-MM-DD

## {source-file.md}

| Data Point | Decay | Review Cycle | Last Verified |
|-----------|-------|-------------|---------------|
| Panel pricing per watt | 🔴 Volatile | Quarterly | 2026-Q1 |
| Top 10 rankings | 🟡 Fast-moving | Semi-annual | 2026-03 |
| NEC code section numbers | 🟢 Slow-moving | Annual | 2026-03 |
| String sizing formula | ⚪ Permanent | Never | N/A |
```

**Context tier:** Tier 2 (Searchable).

**Relationship to inline metadata:** The freshness guide is derived from the inline refresh blocks. If they disagree, the inline block is the source of truth (it's closer to the data). When refreshing the pack, update the inline blocks first, then regenerate or update the freshness guide.

### Volatile Files & Frontmatter TTL

The inline `<!-- refresh -->` block handles *individual volatile facts within otherwise-static files*. For content that is **entirely time-bound** — a current pricing page, a live leaderboard snapshot, a current API rate-limit table — use a dedicated **`volatile/` directory** with file-level frontmatter TTL instead.

**Why the distinction matters:** Inline refresh blocks are author-declared hints. Frontmatter TTL is machine-readable and enables automatic staleness detection without parsing markdown content. A consuming agent can check all of `volatile/*.md` in one pass at session start.

**File-level frontmatter:**

```yaml
---
volatile:
  refresh: P30D          # ISO 8601 duration — how often this should be refreshed
  source: https://example.com/pricing   # URL or named refresh procedure
  fetched_at: "2026-04-01"              # when this version was captured
  expires_at: "2026-05-01"              # computed: fetched_at + refresh; agent checks this
---

# Current Pricing

...
```

**`volatile/` directory rules:**
- Lives at the pack root alongside `concepts/`, `workflows/`, etc.
- Files in `volatile/` are always Tier 2 (Searchable) — never Tier 1 (always-loaded)
- Static and volatile content never coexist in the same file — if a file is partly static and partly volatile, split it
- Chunking default for `volatile/` is `atomic` — volatile files are retrieved whole
- Volatile files are **excluded from EK ratio measurement** (see EK Ratio section below); declare `volatile_excluded: true` in the manifest's `ek_ratio` block

**Staleness detection (agent behavior):**
At session start (or first pack query), the agent checks frontmatter `expires_at` across all `volatile/*.md`:
- If `expires_at >= today`: serve content as-is
- If `expires_at < today` and `source` is a URL: auto-refresh using the provided URL and `method`; update `fetched_at` and `expires_at`
- If `expires_at < today` and `source` requires human input: caveat the content and alert the user that it needs refreshing

This is passive, not a cron job — staleness is detected on demand, not on a schedule.

**EK ratio manifest addition:**
```yaml
ek_ratio:
  value: 0.78
  measured_at: "2026-04-01"
  sample_size: 240
  models: ["gpt-5", "claude-opus-4"]
  volatile_excluded: true   # volatile/ files were excluded from this measurement
```

**Relationship to inline refresh blocks:** Both mechanisms coexist.
- Use `<!-- refresh -->` inline blocks for volatile *facts* embedded in otherwise-static files (the existing pattern).
- Use `volatile/` + frontmatter TTL for *entire files* that are time-bound and should be machine-checkable.

When in doubt: if more than ~50% of a file's facts are volatile, move the whole file to `volatile/` with frontmatter TTL. If only a few data points are time-sensitive, keep the file in its normal location and use inline refresh blocks.

### Design Guidance

- **Refresh metadata travels with the data.** This is the non-negotiable rule. A volatile fact without an inline refresh block is a bug — it will become wrong and nobody will know how to fix it.
- **Don't avoid time-variant facts** — packs that omit pricing, product names, and current specs to avoid staleness end up too abstract to be useful. Include them, but annotate them.
- **Include enough permanent context** that the pack remains valuable even when volatile data is stale. A good pack with stale pricing is still useful; a pack that's mostly stale pricing is not.
- **Prefer durable knowledge.** When choosing what to cover in depth, bias toward process, technique, decision frameworks, and concepts — knowledge that doesn't expire. Include volatile specs as supporting context, not as the pack's core value.
- **Agents consuming the pack** should parse refresh blocks before presenting volatile data as current. If `as_of` is more than one review cycle old, the agent should caveat the answer and offer to look up the current value using the provided `source` and `method`.

---

## Cross-Referencing

### Markdown Links

Files reference each other with relative Markdown links. This creates a navigable knowledge graph.

**Example** cross-references between a workflow and a concept:

```markdown
See [User Roles](../concepts/user-roles.md) for background on permissions.
Related workflow: [Invite a Team Member](../workflows/invite-team-member.md)
```

Links should be meaningful — don't link for the sake of linking, but do connect related content so an agent (or human) can follow the thread.

### JSON Navigation Indexes

For structured navigation beyond what `_index.md` provides, packs can include JSON index files. These are navigation aids, not content:

- **`entities.json`** (product packs) — Cross-reference of entities to the files that document them
- **`_index.json`** (any pack) — Structured metadata index for filtering and search (e.g., stories by theme, date, people)

JSON indexes answer the question "where should I look?" Markdown files answer "what do I need to know?"

### Entity Relation Graph

The entity relation graph format is `_graph.yaml`, generated automatically by `ep-graph-export.py` from wikilinks, `related:` frontmatter, and context hints. See the [Graph Export](#graph-export-_graphyaml) section.

---

## Context Strategy

Not every query needs the full pack. A 50-file pack loaded entirely into context burns tokens and dilutes relevance. ExpertPack uses a three-tier context strategy that balances depth with efficiency.

### The Three Tiers

| Tier | Name | Purpose | When Loaded |
|------|------|---------|-------------|
| **1** | **Always** | Core identity and voice — the minimum an agent needs to *be* this pack | Every conversation, automatically |
| **2** | **Searchable** | Knowledge content indexed for retrieval — loaded when relevant to the current topic | On topic match via RAG or agent navigation |
| **3** | **On-demand** | High-token or specialized content — loaded only when explicitly needed | Direct request, retelling, fine-tuning, deep dives |

### Tier Semantics

**Always (Tier 1)** — Files the agent must load at the start of every session. These establish identity: who/what the pack represents, how the agent should sound, and the essential facts needed to avoid obvious errors. Keep this tier small — ideally under 5KB total. If an always-loaded file exceeds 3KB, consider whether parts of it belong in Tier 2.

**Searchable (Tier 2)** — The bulk of the pack's knowledge. These files are indexed by RAG or listed in `_index.md` files for agent navigation. They load when the conversation touches a relevant topic. Most content files — concepts, workflows, story/reflection/opinion atoms, mind taxonomy, relationships — live here. Design these files to be independently useful: an agent loading a single file should get a complete, actionable answer without needing to load five other files first.

**On-demand (Tier 3)** — Content that's valuable but expensive or situational. Full verbatim transcripts (high token cost), training data (machine consumption only), raw exports, or archival material. An agent should only load these when the task specifically requires them — retelling a story in someone's exact words, generating fine-tuning data, or doing deep research.

### Declaring Tiers in the Manifest

Each pack declares its context strategy in `manifest.yaml` using a `context` block. Files and directories are assigned to tiers by path:

```yaml
# Example: Context strategy for a person pack
context:
  always:
    - overview.md
    - facts/personal.md
    - presentation/speech-patterns.md
  searchable:
    - relationships/
    - mind/
    - facts/
    - stories/
    - reflections/
    - opinions/
    - conversations/
  on_demand:
    - training/
    - training/
```

**Rules:**
- Paths are relative to the pack root
- Directory paths (trailing `/`) include all files in that directory and subdirectories
- A file can only belong to one tier — if a file matches multiple tiers, the most specific path wins (file path beats directory path)
- `manifest.yaml` and `overview.md` are implicitly Tier 1 even if not listed
- Files not matched by any tier default to **Searchable** (Tier 2)

### Defaults

If a pack omits the `context` block entirely, the following defaults apply:

| Tier | Default Contents |
|------|-----------------|
| **Always** | `manifest.yaml`, `overview.md` |
| **Searchable** | Everything else |
| **On-demand** | Nothing (all content is searchable) |

This is a safe default — no content is hidden from search, and identity files load automatically. Packs should declare explicit tiers once they grow beyond ~15 files, when token efficiency starts to matter.

### Design Guidance

- **Keep Tier 1 lean.** Every token in Tier 1 is spent on every conversation. A bloated always-load tier wastes budget on turns where the information isn't needed.
- **Narrative atoms belong in Tier 2 unless intentionally private/on-demand.** In v4.1, verbatim material is folded into the appropriate story/reflection/opinion/conversation atom instead of mirrored through separate summaries.
- **`_index.md` files are Tier 2 by default.** They help agents discover what's available without loading every file.
- **Review tiers as the pack grows.** What starts as a 10-file pack with everything searchable may need tier refinement at 50 files.

---

## MCP Configuration

ExpertPacks can declare an `mcp` block in `manifest.yaml` to control how EP MCP serves the pack to MCP-compatible agents. This block is **optional** — EP MCP functions without it using safe defaults — but declaring it explicitly unlocks the full expertise injection pattern.

### Why This Matters

The core problem EP MCP solves is making a consuming agent an **expert**, not just giving it a search endpoint. A general-purpose agent connecting to an EP MCP server needs three things before it can use the pack effectively:

1. **Orientation** — What does this pack cover? When should I reach for it?
2. **Foundational context** — What do I need to know before I start working? (always-tier files)
3. **Workflow guidance** — For known task patterns, what's the right approach, sequence, and tooling?

MCP has three primitives that map directly to these needs: `instructions=` (orientation), Resources (foundational context), and Prompts (workflow guidance). The `mcp` block in `manifest.yaml` is how a pack author controls this mapping explicitly.

### The Three MCP Primitives — EP Mapping

| MCP Primitive | Purpose | EP Source | Applies To |
|---|---|---|---|
| `instructions=` | Orientation — what this server covers and when to use it | `mcp.instructions` field | All pack types |
| Resources | Foundational context — files the agent reads at registration | `context.always` tier + `mcp.resources.additional` | All pack types |
| Prompts | Workflow guidance — named task templates with full methodology | `mcp.prompts` → `type: workflow` files | All pack types |

### `mcp.instructions`

A short string (1–3 sentences) injected as the MCP server's `instructions=` parameter. This is what MCP-compatible hosts show during server registration and what agents read to decide whether to call this server.

**Write it for an agent, not a human.** It should answer:
- What domain does this pack cover?
- What kinds of problems can it solve?
- When should an agent reach for it vs. its own knowledge?

```yaml
mcp:
  instructions: |
    Territory planning and EasyTerritory product expertise. Use this server
    when the user needs to design, analyze, or optimize sales territories —
    including building from scratch, importing alignment files, analyzing
    balance, and applying best practices. Also covers EasyTerritory tool
    usage, workflows, and configuration.
```

**Default behavior (no `mcp.instructions`):** EP MCP derives instructions from `manifest.description`. The derived version is adequate but generic — explicit instructions are strongly recommended for domain MCP servers.

### `mcp.prompts`

Named MCP Prompts that EP MCP exposes to connecting agents. Each prompt bundles a complete workflow — methodology, steps, tool guidance, and expected outputs — into a single named capability the agent can invoke by name.

**Why prompts matter:** A general agent connecting to EZT MCP doesn't know that building territories requires: understanding the data model, choosing a partitioning method, importing accounts, running the optimizer, and reviewing balance. A prompt named `build_territories` delivers all of that context proactively — the agent doesn't need to discover it through search.

**Knowledge Activation (optional `activation:` frontmatter):** Workflow, decision, gotcha, and phase atoms may declare tools, constraints, and `next` filenames. MCP prompt registration and hierarchical retrieve→act loops read this block; the Markdown body stays canonical. Do not put `activation:` on concept files — that turns every atom into a skill and blows Tier 1. See Intelligence Refinement cycle 1 (R3).

```yaml
mcp:
  prompts:
    - name: "build_territories"
      description: "End-to-end workflow for building territories from scratch"
      source: "workflows/wf-build-territories.md"
    - name: "analyze_territory_balance"
      description: "Analyze revenue and workload balance across existing territories"
      source: "workflows/wf-balance-analysis.md"
    - name: "import_alignment_file"
      description: "Import a ZIP-to-territory alignment file and build polygons"
      source: "workflows/wf-import-alignment.md"
```

**Source file requirements:** The `source` path must point to a file with `type: workflow` and `retrieval_strategy: atomic` in its frontmatter. These constraints are enforced — workflow files are designed to be read whole and are the right content type for prompt delivery.

**Auto-discovery fallback:** If `mcp.prompts` is omitted, EP MCP auto-discovers prompt candidates by scanning for all `type: workflow` files. Auto-discovery is a reasonable fallback but explicit declaration is preferred — it lets the pack author control naming, descriptions, and which workflows surface as first-class prompts.

**Applies to all pack types:**
- **Product packs** — task-oriented prompts: build, configure, analyze, troubleshoot
- **Process packs** — process execution prompts: the process itself is the prompt
- **Person packs** — voice and interaction prompts: "write in this person's voice", "how would this person approach X?"
- **Composite packs** — prompts may span multiple knowledge domains within the pack

### `mcp.resources`

Controls which pack files are exposed as MCP Resources — content the agent can read directly at registration time to establish foundational context.

```yaml
mcp:
  resources:
    include_always_tier: true   # Default: true. Expose all context.always files as Resources.
    additional:                 # Extra files to expose beyond the always tier
      - "glossary.md"           # Useful even if not in always tier
      - "concepts/con-key-concepts.md"
```

**Default behavior:** When `include_always_tier: true` (the default), all files listed in `context.always` are exposed as MCP Resources with URI scheme `ep://{slug}/{path}`. The agent can read them at registration to establish the foundational context the pack author determined every session needs.

**`manifest.yaml` and `overview.md` are always exposed** as Resources regardless of this setting — they are the identity and entry point of every pack.

### `mcp.skills` *(optional, Core 4.2)*

Opt-in exposure of the pack as an [MCP Skill](https://modelcontextprotocol.io/extensions/skills/overview) (extension `io.modelcontextprotocol/skills`, SEP-2640). Host support is still thin, so the search/read tools remain the primary consumption path; skills are an additional, standards-based way for a host to discover and load the pack.

```yaml
mcp:
  skills:
    enabled: false        # Default false. When true, the server declares the skills extension.
    ttl_ms: 3600000       # Optional ttlMs cache hint. Default 1h, or the shortest volatile `refresh` if smaller.
    description: null     # Optional override for the generated SKILL.md description (≤ 1,024 chars).
```

**Consumer contract (EP MCP 0.7.0+):** one skill per pack, named after the pack slug, at `skill://{slug}/SKILL.md`. The server generates `SKILL.md` (frontmatter `name` + `description` from `description` and `authority_boundary.in_scope`; body = consume loop, authority/refusal rules, and a path map) and serves every pack Markdown file that is not in `context.on_demand` verbatim at `skill://{slug}/{path}`. `skills/list` publishes the complete file manifest (`uri`, `digest: "sha256:<hex>"` over the exact bytes served, `size`) with `ttlMs` and `cacheScope` (`public`, or `private` when the pack requires API keys). Packs SHOULD stay within the extension's 512-file / 16 MiB per-skill limit.

### Validator Rules

| Code | Condition | Severity |
|------|-----------|----------|
| `W-MCP-01` | `mcp.prompts[].source` file does not have `type: workflow` | Warning |
| `W-MCP-02` | `mcp.prompts[].source` file does not have `retrieval_strategy: atomic` | Warning |
| `E-MCP-01` | `mcp.prompts[].source` file does not exist | Error |
| `W-MCP-03` | `mcp.instructions` exceeds 500 characters | Warning |

### Full `mcp` Block Example (Product Pack)

```yaml
mcp:
  instructions: |
    Territory planning and EasyTerritory product expertise. Use this server
    when the user needs to design, analyze, or optimize sales territories.
    Covers methodology, tool usage, workflows, and configuration best practices.
  prompts:
    - name: "build_territories"
      description: "End-to-end workflow for building territories from scratch"
      source: "workflows/wf-build-territories.md"
    - name: "analyze_territory_balance"
      description: "Analyze revenue and workload balance across existing territories"
      source: "workflows/wf-balance-analysis.md"
    - name: "import_alignment_file"
      description: "Import a ZIP-to-territory alignment CSV and generate polygons"
      source: "workflows/wf-import-alignment.md"
  resources:
    include_always_tier: true
    additional:
      - "glossary.md"
```

---

## Content Changelog

Every pack should maintain a `meta/changelog.md` — an append-only log of what content was added, updated, or removed, when, and from what source. This is the pack's provenance record. The reserved path `meta/changelog.md` is exempt from the unique-basename rule and the `meta-` prefix convention; see [Filename Uniqueness (Required)](#filename-uniqueness-required).

```markdown
## YYYY-MM-DD
- Added {N} verbatim stories (source: voice dictation): {file-list}
- Generated summaries for {file-list}
- Updated relationships/people.md: added {person}
- Source: {channel/method}
```

**Rules:**
- Append new entries at the top (most recent first)
- One entry per intake session or batch of related changes
- Include the source (voice dictation, website scrape, document import, conversation)
- Include file names or counts so the log is auditable against git history
- Agents should update the changelog as part of every content intake workflow

**Context tier:** `meta/changelog.md` defaults to Tier 3 (on-demand). It is not loaded during normal conversations — only when someone asks about content history, provenance, or what's been captured.

**Session continuity:** Agents maintaining a pack across multiple sessions should keep a persistent reference to the changelog in their session state or working memory. This ensures that even after session restarts, the agent can quickly determine what content exists, what's missing, and where intake left off — without reloading the entire pack. A one-line pointer is sufficient:

```
Pack status → {pack-path}/meta/changelog.md (content inventory at bottom)
```

---

## Conflict Resolution

**Never overwrite, always ask the human.**

When new information contradicts existing content:
1. **Check** the relevant file(s) for conflicts with the new input
2. **If conflict found:** Do NOT overwrite. Flag the contradiction and present both versions to the pack owner
3. **Log the conflict** so nothing is lost

This applies to all pack types. Memory is messy, documentation drifts, products change. Earlier information may be correct, or the new version may be a correction. Only the human can adjudicate.

Examples of contradictions to catch:
- Different dates or versions for the same event/release
- Conflicting descriptions of how a feature works
- Inconsistent facts, relationships, or process steps
- Information that doesn't align with previously established content

---

## Source of Truth Hierarchy

When multiple representations of the same information exist:

1. **Markdown content files** — always canonical
2. **YAML manifest** — canonical for pack identity metadata
3. **JSON navigation indexes** — derived from content, updated when content changes
4. **External sources** (websites, databases, APIs) — may be more current but are not part of the pack until incorporated into Markdown files

---

## Git & Version Control

ExpertPacks are designed to live in git repositories. This gives you:
- **Version history** — every change is tracked
- **Collaboration** — multiple contributors via branches and pull requests
- **Distribution** — clone, fork, or submodule a pack into any project
- **Diffing** — see exactly what changed between versions

### Commit Practices

- Commit when meaningful work is complete, not after every keystroke
- Use descriptive commit messages that explain *what changed and why*
- Tag releases with semantic versions matching `manifest.yaml`

---

## Versioning

ExpertPacks use three complementary versioning layers: schema versioning (for the pack type blueprint), pack versioning (for the pack instance), and content versioning (git commits).

### Schema Versioning

- `schemas/schema-index.yaml` is the canonical compatibility matrix for the schema family. It records each schema file, version, extension/subtype relationship, and short description. The README schema table is generated from this index.
- A **MAJOR** schema bump indicates a breaking structural change: renamed directories, removed required files, or fundamental reorganization that may require pack migration.
- A **MINOR** schema bump indicates additive, backwards-compatible changes: new optional directories, clarified guidance, new templates, or additional recommendations. Packs targeting an older minor version remain conformant — the new features are optional.
- Every pack's `manifest.yaml` MUST include a `schema_version` field declaring which version of the type-specific schema it was built against. Example (add to the required fields section in `manifest.yaml`):

```yaml
schema_version: "4.1"  # Version of the type-specific schema this pack conforms to
```

- When a schema receives a MAJOR bump, pack authors and consumers should treat the change as requiring migration. When a schema receives a MINOR bump, packs on the previous minor version remain valid and can adopt new features at their discretion.

### Pack Versioning

Packs already include a `version` field in `manifest.yaml`. Follow semantic versioning practices for pack releases:
- **MAJOR**: Fundamental restructuring of content or directories, incompatible reorganizations
- **MINOR**: Significant new content sections or new directories that add capability without breaking consumers
- **PATCH**: Content updates, corrections, or additions that do not change the pack's structure

Bundle changes logically into commits and tag releases to mark pack versions.

### Content Versioning

Git is the content versioning system — every commit is a version of the pack's content. Follow clear commit message conventions to make history machine-readable and human-friendly:
- Content additions: `Add {type}: {description}` (e.g., `Add story: childhood fishing trip`)
- Content updates: `Update {file}: {what changed}` (e.g., `Update career.md: add 2025 role change`)
- Structure changes: `Refactor {what}: {why}` (e.g., `Refactor mind/: add tensions category`)
- Schema changes: `Schema {version}: {what changed}` (e.g., `Schema 1.1: add mind taxonomy`)

---

## Agent Consumption Patterns

These patterns describe how an AI agent should work with any ExpertPack:

### Discovery (Tier 1 — Always)
1. Read `manifest.yaml` — understand what the pack covers, its type, and its context strategy
2. Read `overview.md` and any other Tier 1 files — establish identity and voice
3. This gives enough awareness to route queries and respond in character

### Retrieval (Tier 2 — Searchable)
For a specific question, the agent either:
- **Navigates:** Reads `_index.md` for the relevant section, picks the right file
- **Searches:** Uses RAG/vector search to find relevant chunks across all Tier 2 files
- **Both:** RAG finds candidates, agent reads the full file for complete context

**Atomic-conceptual retrieval:** Schema v4.1 packs use self-contained concept files where each concept's definition, body, FAQs, and related terms co-locate in one file. The EP MCP chunker splits at `##`/`###` section boundaries, producing fine-grained chunks (definition paragraph, body sections, each FAQ Q/A, related terms) that retrieve precisely while `requires:` expansion and wikilinks pull in needed context. See [Atomic-Conceptual Content Files](#atomic-conceptual-content-files) above for the full pattern.

### Deep Loading (Tier 3 — On-demand)
When the task requires full source material:
- Retelling a story in the person's exact words → load verbatim
- Generating training data → load training files
- Comprehensive audit or migration → load everything

### Update
When adding or changing content:
1. Identify the canonical file for the information
2. Check for contradictions (see Conflict Resolution above)
3. Make the edit in the Markdown file
4. Update any affected JSON indexes
5. Commit with a descriptive message

---

## Shared Principles Summary

These principles apply to every ExpertPack, regardless of type:

| Principle | Rule |
|-----------|------|
| Canonical format | Markdown for content, YAML for identity, JSON for navigation only |
| One source of truth | Each fact lives in exactly one place |
| File size | 500–800 tokens per concept; 1,000 token ceiling (v4.1); retrieval-ready by design |
| Section headers | `##` headers at natural topic breaks for RAG chunking |
| Naming | kebab-case for files, directories, and slugs |
| Cross-references | Relative markdown links between related files |
| Entity relations | `_graph.yaml` generated by `ep-graph-export.py` (Schema 3.1); see [Graph Export](#graph-export-_graphyaml) |
| Directory indexes | `_index.md` in every content directory |
| Context strategy | Three tiers: always → searchable → on-demand, declared in manifest |
| Retrieval optimization | Atomic concept files with opening definitions, `requires:` dependencies, `_index.md` navigation, wikilinks, and embedded related terms/FAQs; avoid aggregator directories |
| Concept scope | Use `concept_scope: single` (default) for all content files. Split any file covering 5+ distinct topics. Mark navigation/index files `concept_scope: navigation` + `retrieval_strategy: navigation` to exclude from retrieval index. See [Concept Scope](#concept_scope--retrieval-density-signal). |
| Chunking strategy | The schema IS the chunking strategy. Author files to target size so every file passes through RAG chunkers intact (400–800 tokens). Atomic strategy for workflows/troubleshooting via frontmatter. Consumer config must set `chunking.tokens` ≥ pack's hard ceiling (1,000 recommended); see [Chunking Strategy](#chunking-strategy) |
| Research coverage | Every pack includes `meta/source-coverage.md` (`retrieval_strategy: navigation`) documenting what was checked, what was extracted, and what's untouched; see [Research Coverage](#research-coverage-metasource-coveragemd) |
| Time variance | Annotate time-variant facts inline with `<!-- refresh -->` blocks; maintain `freshness.md` as supplementary index; for entirely time-bound files use `volatile/` directory with frontmatter TTL (`refresh`, `source`, `fetched_at`, `expires_at`); see [Time Variance](#time-variance) |
| EK ratio | Measure and maximize esoteric knowledge ratio; declare in manifest; guide hydration priority; see [Esoteric Knowledge Ratio](#esoteric-knowledge-ek-ratio) |
| Conflict resolution | Never overwrite — flag and ask the human |
| Version control | Git-native, semantic versioning |
| Obsidian compatibility | Per-file YAML frontmatter (`title`, `type`, `tags`, `pack`, `retrieval_strategy`) on all content files; `.obsidian/` reference config in repo root; `[[wikilinks]]` for body cross-links (graph-visible); bare filenames in `related:` frontmatter; unique basenames vault-wide via directory prefix; see [Obsidian Compatibility](#obsidian-compatibility) |

---

## Graph Export (_graph.yaml)

Every pack CAN include a `_graph.yaml` adjacency file at its root. This is optional but recommended for packs used with GraphRAG pipelines or any consumer that benefits from explicit entity/relationship structure.

### Why a graph layer

Markdown-first RAG works well for precise retrieval but lacks explicit relationship traversal. A graph export gives GraphRAG systems a navigable structure without making graph the canonical format — the Markdown files remain the source of truth.

### File format

```yaml
meta:
  pack: "Pack Name"
  slug: "pack-slug"
  generated_at: "2026-04-10T15:55:00Z"
  node_count: 288
  edge_count: 152
  schema_version: "1.0"          # graph-export format version (not the EP schema family)

nodes:
  - id: "pack-slug/concepts/topic"     # stable frontmatter id
    title: "Topic Title"
    type: "concept"
    file: "concepts/topic.md"           # relative path for content lookup
    verified_at: "2026-04-10"

edges:
  - source: "pack-slug/concepts/topic"
    target: "pack-slug/workflows/related-workflow"
    kind: "wikilink"                    # wikilink | related | context
```

### Edge kinds

| Kind | Derived from |
|------|--------------|
| `wikilink` | `[[target.md]]` body references |
| `related` | `related:` frontmatter list |
| `context` | `<!-- context: ... related=X -->` comment hints |

### Generation

Use the `ep-graph-export` tool in `tools/graph-export/`:

```bash
python3 tools/graph-export/ep-graph-export.py /path/to/pack
```

This requires that content files have `id:` frontmatter (see Provenance Metadata section). Run `ep-validate --provenance` first to identify any files missing `id`.

### Rules

- `_graph.yaml` is **derived** from Markdown content — regenerate it when files are added, removed, or significantly restructured
- It is excluded from RAG indexing (`context.on_demand` or omitted from `extraPaths`) — it is structural metadata, not retrieval content
- Node `id` values are the stable frontmatter IDs — they match the citation IDs in the Provenance Metadata spec
- The graph is NOT bidirectional by default — edges follow the direction of the source reference
- A JSON variant (`_graph.json`) is also acceptable; use `--format json` with the export tool

### GraphRAG compatibility

The flat adjacency list is importable into common graph frameworks:
- **NetworkX:** `G.add_edges_from([(e['source'], e['target']) for e in graph['edges']])`
- **LlamaIndex Knowledge Graph:** feed nodes/edges into `KnowledgeGraphIndex`
- **Neo4j:** map nodes as `:Concept` with `id` as the key property

---

## Obsidian Compatibility

ExpertPacks are valid [Obsidian](https://obsidian.md) vaults. Any EP pack directory can be opened directly in Obsidian with full Dataview query support, graph navigation, and template-based authoring.

### Per-File YAML Frontmatter

All content files must include YAML frontmatter. Required fields:

```yaml
---
title: "Human-readable title (matches # H1 heading)"
type: "concept|workflow|troubleshooting|faq|proposition|summary|source|glossary|overview|index|decision|phase|gotcha|pattern|specification|volatile|fact|mind|relationship|presentation|verbatim|training|meta|timeline|commercial|customer|interface"
tags: [kebab-case-tags, derived-from-section-topic-and-related]
pack: "pack-slug"
retrieval_strategy: "standard|atomic|navigation"
concept_scope: "single|reference|multi|navigation"  # optional — see Concept Scope
---
```

**Required:** `title`, `type`, `tags`, `pack`
**Recommended:** `retrieval_strategy` (defaults to `standard` if omitted), `concept_scope` (see below)
**Optional:** `ek_score` (float 0.0–1.0, from blind probing), `related` (list of relative paths to semantically related files)

**Type reference:**

#### `concept_scope` — Retrieval Density Signal

The `concept_scope` field signals how many distinct topics a file covers. It is used by `ep-validate` to detect hub files and by consuming agents to adjust retrieval confidence.

| Value | Meaning | Retrieval behavior |
|-------|---------|-------------------|
| `single` | One dominant topic — tight semantic embedding | Default. What every content file should be. |
| `reference` | Lookup table where rows share a uniform schema (e.g., icon→emoji mappings, setting flags) | Dense tables are fine; NOT a hub. Retrieval normal. |
| `multi` | Multiple distinct topics intentionally combined | Explicit author declaration. Triggers `W-HUB-01` if not flagged. |
| `navigation` | Points to other files only — no standalone knowledge | **Excluded from retrieval index.** Use for index/overview/hub files after splitting. |

**The golden rule:** Each content file should have one dominant topic. If you find yourself writing H2 sections for unrelated concepts, split the file. The vector embedding of a multi-concept file lands in the centroid of all its topics — it will rank modestly for everything and well for nothing.

**`retrieval_strategy: navigation`** works in tandem with `concept_scope: navigation`. Files with either value are excluded from the RAG retrieval pool at index time. They remain in the pack for agent navigation (following wikilinks) but are never returned as top-K results.

---

| Directory / File | `type` value | `retrieval_strategy` |
|---|---|---|
| `concepts/` | `concept` | `standard` |
| `workflows/` | `workflow` | `atomic` |
| `troubleshooting/` | `troubleshooting` | `atomic` |
| `stories/` | `story` | `atomic` |
| `reflections/` | `reflection` | `atomic` |
| `opinions/` | `opinion` | `atomic` |
| `conversations/` | `conversation` | `atomic` |
| `overview.md` | `overview` | `standard` |
| `_index.md` | `index` | `standard` |
| `decisions/` | `decision` | `standard` |
| `phases/` | `phase` | `atomic` |
| `gotchas/`, `common-mistakes/` | `gotcha` | `atomic` |
| `patterns/` | `pattern` | `standard` |
| `specifications/` | `specification` | `standard` |
| `volatile/`, `freshness.md` | `volatile` | `standard` |
| `facts/` | `fact` | `standard` |
| `mind/` | `mind` | `standard` |
| `relationships/` | `relationship` | `standard` |
| `commercial/` | `commercial` | `standard` |
| `customers/` | `customer` | `standard` |
| `interfaces/` | `interface` | `standard` |

**Frontmatter position:** Always the first thing in the file, before any `<!-- context: ... -->` annotations:

```
---
frontmatter
---

<!-- context: section=X, topic=Y, related=A,B -->

# Title
...
```

**Note on `retrieval_strategy`:** This replaces the older `retrieval.strategy` nested key. Both are accepted by current tooling; new files should use the flat `retrieval_strategy` key.

### Link Format

ExpertPacks use **Obsidian wikilinks** (`[[filename.md|Label]]`) for body cross-links. Wikilinks are the only link format that renders as graph edges in Obsidian's graph view — standard Markdown links (`[text](file.md)`) are invisible to the graph.

Because all filenames are unique vault-wide (see [Filename Uniqueness](#filename-uniqueness-required)), wikilinks use **bare filenames only** — no paths. `[[story-nina-street.md|Nina Street]]` not `[[../stories/story-nina-street.md|Nina Street]]`.

**Trade-off:** Wikilinks render as raw text on GitHub. This is acceptable — the primary consumption surfaces are Obsidian and agent retrieval, not GitHub browsing. GitHub users can still navigate via directory structure.

The `.obsidian/` reference config should set link format to `shortest` to match — Obsidian will create new links as bare-filename wikilinks by default.

### The `.obsidian/` Reference Folder

The repo root contains a `.obsidian/` folder with pre-configured settings:
- `app.json` — link format, attachment folder, sensible defaults
- `community-plugins.json` — Dataview + Templater enabled
- `plugins/dataview/data.json` — Dataview settings
- `graph.json` — graph view settings with `_index.md` excluded by default (see below)
- `OBSIDIAN-SETUP.md` — setup guide + useful Dataview queries

To use a pack as an Obsidian vault: copy the `.obsidian/` folder into the pack directory, then open that directory as a vault in Obsidian.

### Graph View Configuration

The `.obsidian/graph.json` config ships with `"search": "-_index"` — this excludes all `_index.md` files from the graph view by default.

**Why:** `_index.md` files link to all their children by design (for agent navigation). Without filtering, every section cluster centers on its `_index` hub rather than showing the actual concept topology. Excluding index files reveals the true knowledge graph — content nodes connected by genuine semantic relationships.

**To see index nodes:** Open Graph View → Filters panel → clear or modify the search field.

**Color groups (pre-configured):**
- Blue: `concept` files
- Green: `workflow` files
- Orange: `faq` files
- Red: `troubleshooting` files

### Content Cross-Linking

Content files should link directly to semantically related files. This serves two distinct purposes:

1. **Agent traversal** — An agent that retrieves one file can follow links to neighboring context without firing another RAG query. Dense cross-links turn a flat file collection into a navigable knowledge graph.
2. **Obsidian graph view** — Links become graph edges. A well-linked pack reveals its topology visually; an unlinked pack looks like a disconnected scatter plot.

Use both layers together:

**Layer 1 — `related:` frontmatter** (Obsidian graph edges + RAG metadata):

```yaml
---
title: "Geocoding Overview"
type: concept
tags: [geocoding, data]
pack: "my-pack"
retrieval_strategy: standard
related:
  - wf-import-data.md
  - ts-geocoding-failures.md
---
```

`related:` entries use **bare filenames only** — no directory paths. Since all filenames are unique vault-wide (prefixed by directory type), bare names are unambiguous and compatible with both agent traversal and Obsidian resolution.

**Layer 2 — Inline body wikilinks** (graph edges + agent-readable navigation):

```markdown
**Related:** [[wf-import-data.md|Import Data]], [[ts-geocoding-failures.md|Geocoding Failures]]
```

Both layers are recommended. Frontmatter powers structured queries and agent traversal. Body wikilinks create Obsidian graph edges and surface the connections to agents reading the file directly — they don't need to inspect frontmatter to know where to go next.

#### Link Density by Pack Type

The right amount of cross-linking varies by pack type and content structure:

**Product and process packs:** Link files that share a workflow, a failure mode, or a conceptual dependency. A concept file should link to its related workflows and troubleshooting entries. A workflow should link to the concepts it depends on and the errors it can trigger. Aim for 2–5 related links per file; more than 8 is usually a sign of over-linking.

**Person packs (stories specifically):** Story files should form a traversable graph, not a star. Every story that shares a person, a location, a time period, or a thematic thread should link to its neighbors — bidirectionally. The test: if an agent loads one story from a person's childhood, it should be able to traverse the entire era by following links, without needing to go back through the index.

Person pack linking patterns:
- **Location cluster:** All stories set at the same place link to each other (e.g., all Nina Street stories cross-link)
- **Person thread:** Stories featuring the same recurring character link across the arc
- **Chronological neighbors:** Stories from the same life era link to adjacent periods
- **Thematic echo:** Stories sharing a theme (pranks, faith, electronics) link across locations and eras
- **Verbatim ↔ summary:** Each summary file links to its verbatim counterpart and vice versa (**required** — verbatim files without a summary link are orphaned in graph views)

#### Bidirectionality

Links should be bidirectional where the relationship is symmetric. If file A links to file B, file B should link back to file A. Asymmetric links (A → B but not B → A) create dead ends in agent traversal and leave orphaned nodes in the graph.

The easiest way to maintain bidirectionality: when adding a `related:` entry to a file, also add the reverse link to each target file.

#### What to Link, What to Skip

**Link when:**
- The target file provides necessary context for understanding this one
- They share a central character, location, or event
- They're chronological neighbors in a sequence
- An agent reading this file would predictably want the other one next

**Don't link when:**
- The relationship is distant or generic ("both are about people")
- You'd be linking everything to everything — signal collapses
- The link would only make sense to a human browsing, not an agent retrieving

#### Maintenance

Cross-links decay when files are renamed, moved, or deleted. After any file restructuring, verify that links to the changed file still resolve. A broken link in frontmatter is silent — it won't error, but it will leave an orphaned node in the graph and a dead end for agent traversal. Periodically run:

```bash
grep -r 'related:' . | grep -o '[a-z/_-]*\.md' | sort -u
```

and verify each referenced file exists.

### What Obsidian Adds

With frontmatter in place, Obsidian users get:
- **Dataview queries** — live tables filtering by `type`, `pack`, `ek_score`, `retrieval_strategy`, tags
- **Graph view** — visual map of concept relationships (index hubs excluded by default)
- **Tag pane** — browse all content by type and domain tag
- **Templater templates** — create new EP-schema-compliant files from templates
- **Search** — full-text + frontmatter field search across the pack

---

## Schema Registry and Micro-Record Format

The `schemas/registry/` directory defines machine-readable projections of ExpertPack Markdown atoms. Markdown remains canonical; registry records are deterministic export artifacts for triple stores, knowledge graphs, compact agent retrieval, and exact-ID lookup.

There are two supported projections:

1. **Full micro-records** — rich JSON-LD-style records for graph/registry interchange.
2. **Agent Knowledge Schema (AKS)** — compact, provenance-first JSONL rows for token-efficient agent pipelines.

### What Is a Micro-Record?

A micro-record is a single JSON-LD object representing one pack file. It contains:

- **`id`** — stable pack-scoped identifier (matches frontmatter `id`)
- **`source_span_uri`** — relative path to the source file (enables claim-to-span traceability)
- **`label`** — short display name
- **`canonical_statement`** — one sentence: the primary claim of the file
- **`type`** — ExpertPack content type from this schema family (for example `concept`, `workflow`, `interface`, `story`, `fact`)
- **`pack`** — pack slug
- **`tags`** — semantic tags from frontmatter
- **`provenance`** — `recorded_at`, `valid_from`, `verified_at`, `verified_by`, `source`, `content_hash`
- **`related`** — edges to other records (kind = wikilink | related | context | supersedes | entity_mention)
- **`lifecycle`** — `status` (active | superseded | deprecated | draft), `superseded_by`, `valid_until`

### Bi-Temporal Provenance

Micro-records distinguish two timestamps:

| Field | Meaning |
|---|---|
| `provenance.valid_from` | When the described knowledge became true in the world |
| `provenance.recorded_at` | When it was first added to this pack |
| `provenance.verified_at` | When it was last confirmed accurate |

This enables historical queries ("what was true about feature X as of Q3 2025?") and automated fact invalidation via `lifecycle.superseded_by`.

### Agent Knowledge Schema (AKS)

AKS is the compact export shape for runtime agent retrieval. It keeps the fields needed to ground and verify an answer without the full JSON-LD envelope:

- `schema: expertpack.agent_knowledge.v1`
- `id`
- `canonical_statement`
- `title`
- `type`
- `pack`
- `canonical_path`
- `source_span_uri`
- `content_hash`
- `source_checksum`
- optional `verified_at`, `verified_by`, `recorded_at`, `valid_from`
- optional fragment fields (Reconstruct Mode): `fragment_id`, `line_range`, `span_hash`
- optional `tags`, `requires`, `related`, `supersedes`

Use AKS when token efficiency and deterministic citations matter more than archival interchange. Use full micro-records when a graph registry wants the richer envelope.

### Registry Files

| File | Purpose |
|---|---|
| `schemas/registry/agent-knowledge.spec.yaml` | Compact AKS v1 descriptive field definitions and constraints |
| `schemas/registry/frontmatter.spec.yaml` | Content-file frontmatter contract (companion: `frontmatter.schema.json`) |
| `schemas/registry/chunk-sidecar.spec.yaml` | Chunk metadata sidecar format (RFC-004) |
| `schemas/registry/typed-answer.spec.yaml` | Typed Answer Contract v1 (companion: `typed-answer.schema.json`) |
| `schemas/registry/ontology.spec.yaml` | Accepted ontology registry descriptive field definitions and constraints |
| `schemas/registry/README.md` | Registry usage guide and `.spec.yaml` format note |
| `schemas/registry/examples/` | Concrete example records |


### Ontology Suggestions

`tools/ontology-suggest/ep-ontology-suggest.py` can propose a lightweight ontology from the compact AKS projection plus existing `requires:` / `related` edges:

```bash
python tools/ontology-suggest/ep-ontology-suggest.py path/to/pack
```

Default output is `ontology-suggestions.yaml` in the pack root. The output is **review-first**: generated categories, entities, and edges are suggestions only until a maintainer accepts them into `ontology.yaml`, the pack-level accepted ontology registry (`schema: expertpack.ontology.v1`). `ep-graph-export.py` consumes accepted `ontology.yaml` entries and emits ontology entity nodes plus `entity_mention` / accepted relation edges into `_graph.yaml`. This avoids the failure mode where noisy capitalized phrases or generic tags become authoritative graph nodes.

### Generating Micro-Records

Micro-records are generated from pack files by `tools/micro-record-exporter/`:

```bash
# Full records
python tools/micro-record-exporter/ep-micro-record-export.py \
  --pack path/to/pack \
  --output exports/pack.micro-records.jsonl

# Compact AKS records
python tools/micro-record-exporter/ep-micro-record-export.py \
  --pack path/to/pack \
  --compact \
  --output exports/pack.aks.jsonl

# CI/export-readiness gate
python tools/validate-all.py --ignore W-V41-01   # local parity with CI
python tools/ingest-gate.py path/to/pack         # validate → strip → export
python tools/validator/ep-validate.py path/to/pack --strict
python tools/micro-record-exporter/ep-micro-record-export.py \
  --pack path/to/pack \
  --compact \
  --strict \
  --report-json exports/pack.aks-report.json \
  --output exports/pack.aks.jsonl
```

The `canonical_statement` is the one field that may require human or LLM authoring — it cannot always be derived mechanically from frontmatter alone. The exporter falls back to the opening prose paragraph (or a legacy lead-summary blockquote) when no generated statement is provided.

---

*Schema version: 4.3*

*Changes in 4.3 (2026-11-24, additive): pack integrity/signing (`integrity` block, `W-INT-01..02`); security lint (`W-SEC-01..05`); optional manifest `license`, `canonical_url`, and `applies_to`. Packs declaring `schema_version: "4.2"` remain valid.*

*Changes in 4.2 (2026-10-20, additive): computed freshness (`age_stale`, `verified_age_days`, `expired`) distinct from index drift; volatile TTL frontmatter (`refresh`, `fetched_at`, `expires_at`) with `W-VOL-01..03`; optional `heading_path` in chunk sidecars; `mcp.skills` (Skills over MCP). Packs declaring `schema_version: "4.1"` remain valid.*

*Last updated: 2026-08-17*
*Changes in 2026-07-06 (additive, still 4.1): Fragment Provenance / Reconstruct Mode; chunk metadata sidecars (RFC-004); Typed Answer Contract; `--strict` validation gate and registry JSON Schemas.*
*Changes in 3.4: bi-temporal provenance fields (`valid_from`, `recorded_at`) added to frontmatter spec; W-PROV-05 validator rule added.*

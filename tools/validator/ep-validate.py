#!/usr/bin/env python3
"""ExpertPack Validator v2 - comprehensive pack compliance checker.

Usage: python3 ep-validate.py /path/to/pack [--verbose] [--json]
                                            [--provenance] [--aks]
                                            [--strict] [--security]
                                            [--skillspector] [--fail-on-warn]

Checks (29):
  1. manifest.yaml exists and has required fields
  2. manifest.yaml field validation (type, slug format, entry_point exists)
  3. Duplicate basenames across the vault
  4. Missing directory prefix on content files
  5. Frontmatter: required fields (title, type, tags, pack)
  6. Frontmatter: type matches directory
  7. _index.md presence for every content directory
  8. Broken related: frontmatter references
  9. Path-based related: entries (should be bare filenames)
 10. Legacy verbatim<->summary cross-links
 11. Broken wikilinks in body
 12. Markdown links in body (should be wikilinks for Obsidian)
 13. Broken legacy canonical_verbatim: references
 14. Bidirectional related: check (A->B but not B->A)
 15. Orphaned files (no related: and no incoming links)
 16. File size check (>6000 chars warning)
 17. W-PROV-01: content file missing verified_at (provenance) [--provenance]
 18. W-PROV-02: content_hash present but doesn't match actual file body [--provenance]
 19. W-PROV-04: content file missing id field (provenance) [--provenance]
 19a. W-PROV-05: valid_from is later than verified_at (provenance) [--provenance]
 19b. W-PROV-06: confidence present but not a valid grade (provenance) [--provenance]
 20. W-HUB-01: concept-dense hub file detected (high topic count, standard retrieval_strategy)
 21. W-AKS-01..04: compact Agent Knowledge Schema export readiness [--aks]
 22. W-CHUNK-01..03: chunk sidecar presence/consistency (RFC-004)
 23. W-TIER-01..03: context-tier budget and navigation/volatile discipline
 24. W-GRAPH-01: retired relations.yaml present at pack root
 25. W-AUTH-01/02: authority_boundary missing or incomplete (WARN; not --strict)
 26. W-EVAL-01: eval set exists but has fewer than 3 refusal/out-of-scope questions
 27. W-VOL-01..03: volatile TTL frontmatter (refresh / fetched_at / expires_at) [Core 4.2]
 28. W-INT-01..02: pack-level manifest integrity digest, version, and optional signature
 29. W-SEC-01..04: security lint (hidden/bidi Unicode, outbound/override prose instructions, secret leaks, optional SkillSpector pass)

Provenance checks (17-19) are opt-in via --provenance flag.
AKS readiness checks are opt-in via --aks and imply provenance checks.

--strict turns the frontmatter contract into a hard gate. It implies
--provenance and promotes the enforceable schema rules from WARN to ERROR so
that non-conforming files fail the run before they can enter an index:
  - missing frontmatter or any required field (title, type, tags, pack)
  - missing id / verified_at / content_hash (W-PROV-04/01, strict-missing-field)
  - content_hash drift (W-PROV-02) and valid_from > verified_at (W-PROV-05)
  - missing per-file schema_version / retrieval_strategy (strict-missing-field)
  - concept files over the v4.1 token ceiling (W-V41-01)
  - manifest missing schema_version
--fail-on-warn additionally makes any remaining warning fail the run (exit 1).
"""

import os, re, sys, yaml, json, hashlib, base64, shutil, subprocess, tempfile
from collections import Counter, defaultdict
from datetime import date, timedelta

SKIP_DIRS = {'.obsidian', '.git', 'node_modules', 'eval', '__pycache__', '.venv'}
INTEGRITY_SKIP_DIRS = {'.obsidian', '.git', '.ep-mcp', 'node_modules', '__pycache__', '.venv'}
INTEGRITY_SKIP_FILES = {'manifest.yaml', '.DS_Store', 'Thumbs.db'}
TEXT_EXTS = {'.md', '.yaml', '.yml', '.json', '.txt', '.csv'}
SKIP_BASENAMES = {'_index.md', '_access.json', '_index.json'}
# Reserved structural paths exempt from unique-basename and directory-prefix rules
# (see schemas/core.md "Filename Uniqueness"). Basename exemption for _index.md
# is already covered by SKIP_BASENAMES; this set is path-based.
RESERVED_STRUCTURAL_PATHS = {'meta/changelog.md'}
ROOT_EXEMPT = {
    'README.md', 'SCHEMA.md', 'STATUS.md', 'LEGACY.md',
    'glossary.md', 'overview.md', 'freshness.md',
    'DESIGN.md', 'TOOLS.md',
}

PERSON_PACK_PREFIXES = {
    'facts': 'facts-', 'meta': 'meta-', 'mind': 'mind-',
    'relationships': 'rel-',
    'presentation': 'pres-',
    'presentation/appearance': 'pres-appearance-',
    'presentation/voice': 'pres-voice-',
    'stories': 'story-', 'reflections': 'refl-',
    'opinions': 'opn-', 'conversations': 'conv-',
}

MANIFEST_REQUIRED = {'name', 'slug', 'type', 'version', 'description', 'entry_point'}
VALID_PACK_TYPES = {'person', 'product', 'process', 'composite'}
FM_REQUIRED = {'title', 'type', 'tags', 'pack'}
CHAR_CEILING = 6000

# --strict: WARN categories promoted to ERROR so non-conforming files fail the
# run. These are the enforceable parts of the frontmatter/provenance contract.
STRICT_PROMOTE = {
    'no-frontmatter', 'missing-fm-field',
    'W-PROV-01', 'W-PROV-02', 'W-PROV-04', 'W-PROV-05',
    'W-V41-01',
    'W-SEC-01', 'W-SEC-03',
    'W-INT-01',
}

SECURITY_PROMOTE = {
    'W-SEC-01', 'W-SEC-02', 'W-SEC-03', 'W-SEC-04', 'W-SEC-05',
    'W-INT-01', 'W-INT-02',
}

# --strict: contract fields with no standalone rule (id/verified_at are already
# covered by the promoted W-PROV-04/01 checks).
STRICT_EXTRA_REQUIRED = ('content_hash', 'schema_version', 'retrieval_strategy')

DIR_TYPE_MAP = {
    'concepts': 'concept', 'workflows': 'workflow',
    'troubleshooting': 'troubleshooting',
    'errors': 'troubleshooting',
    'diagnostics': 'troubleshooting',
    'common-mistakes': 'gotcha',
    'faq': 'faq',
    'propositions': 'proposition', 'summaries': 'summary',
    'sources': 'source', 'decisions': 'decision',
    'facts': 'fact', 'mind': 'mind', 'relationships': 'relationship',
    'stories': 'story', 'reflections': 'reflection',
    'opinions': 'opinion', 'conversations': 'conversation',
    'presentation': 'presentation',
    'training': 'training', 'meta': 'meta', 'commercial': 'commercial',
    'customers': 'customer', 'volatile': 'volatile',
    'lessons': 'lesson', 'patterns': 'pattern',
}

RE_FM = re.compile(r'^---\n(.*?)\n---', re.DOTALL)
RE_WIKI = re.compile(r'\[\[([^\]|]+?)(?:\|[^\]]+?)?\]\]')
RE_MDLINK = re.compile(r'\[([^\]]+)\]\(([^)]+\.md)\)')

def parse_fm(content):
    m = RE_FM.match(content)
    if not m:
        return {}
    try:
        return yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError:
        return {}

def strip_fm(content):
    return RE_FM.sub('', content, count=1).lstrip('\n')

def get_wikilinks(body):
    return RE_WIKI.findall(body)

def get_md_links(body):
    # Exclude external URLs that merely end in .md (e.g. https://obsidian.md);
    # those are real links, not Obsidian wikilink candidates.
    return [(t, target) for t, target in RE_MDLINK.findall(body) if '://' not in target]


def _has_canonical_statement_surface(body):
    """Return True when exporter can derive a useful canonical_statement."""
    lines = body.splitlines()
    for line in lines:
        stripped = line.strip()
        if stripped.startswith('>') and 'lead summary' in stripped.lower() and len(stripped) > 30:
            return True

    paragraph_lines = []
    in_para = False
    for line in lines:
        stripped = line.strip()
        if not stripped:
            if in_para:
                break
            continue
        if stripped.startswith(('#', '---', '```', '|', '>', '<!--', '!')):
            if in_para:
                break
            continue
        if stripped.endswith('-->'):
            if in_para:
                break
            continue
        in_para = True
        paragraph_lines.append(stripped)

    return len(' '.join(paragraph_lines).strip()) >= 30


# ── Pack-level integrity helpers ─────────────────────────────────────────────

def compute_pack_digest(pack_path):
    """Compute canonical SHA-256 digest over all distributed pack files.

    Excludes manifest.yaml itself (which stores the digest), non-distribution
    dirs (.obsidian, .git, .ep-mcp, node_modules, __pycache__, .venv), and
    eval/results/. Normalizes CRLF -> LF on text files so digests are identical
    across Windows and POSIX checkouts.
    """
    pack_path = os.path.abspath(pack_path)
    records = []
    for root, dirs, files in os.walk(pack_path):
        rel_root = os.path.relpath(root, pack_path).replace(os.sep, '/')
        if rel_root == '.':
            rel_root = ''
        dirs[:] = sorted(
            d for d in dirs
            if d not in INTEGRITY_SKIP_DIRS
            and not (rel_root == 'eval' and d == 'results')
        )
        for fname in sorted(files):
            if fname in INTEGRITY_SKIP_FILES and not rel_root:
                continue
            if fname in {'.DS_Store', 'Thumbs.db'}:
                continue
            full = os.path.join(root, fname)
            rel = os.path.relpath(full, pack_path).replace(os.sep, '/')
            if rel.startswith('eval/results/'):
                continue
            ext = os.path.splitext(fname)[1].lower()
            try:
                with open(full, 'rb') as fh:
                    raw = fh.read()
            except OSError:
                continue
            if ext in TEXT_EXTS:
                raw = raw.replace(b'\r\n', b'\n')
            file_hash = hashlib.sha256(raw).hexdigest()
            records.append((rel, file_hash))
    records.sort(key=lambda item: item[0])
    manifest_lines = ''.join(f"{rel}\tsha256:{h}\n" for rel, h in records)
    return 'sha256:' + hashlib.sha256(manifest_lines.encode('utf-8')).hexdigest()


def verify_pack_signature(payload_bytes, signature_str, public_key_str=None,
                          signed_by_str=None, pack_path=None):
    """Verify an optional signature over '<slug>@<pack_version>:<pack_digest>'.

    Supports:
      1. Ed25519 verification via 'public_key' (raw base64/hex 'ed25519:<key>',
         OpenSSH 'ssh-ed25519 <b64>', or PEM) when 'cryptography' is installed.
      2. OpenSSH armored signature ('-----BEGIN SSH SIGNATURE-----') via
         ssh-keygen -Y verify when 'public_key' is an ssh-ed25519 key.
    Returns (verified: bool, reason: str).
    """
    sig_s = str(signature_str or '').strip()
    pub_s = str(public_key_str or '').strip()
    if not sig_s:
        return False, 'empty signature'
    if not pub_s:
        return False, 'missing public_key (cannot verify signature without public key)'

    # 1. OpenSSH armored signature via ssh-keygen -Y verify
    if '-----BEGIN SSH SIGNATURE-----' in sig_s and pub_s.startswith('ssh-'):
        ssh_keygen = shutil.which('ssh-keygen')
        if not ssh_keygen:
            return False, 'ssh-keygen not found on PATH to verify SSH signature'
        signer_id = str(signed_by_str or 'expertpack').strip() or 'expertpack'
        try:
            with tempfile.TemporaryDirectory(prefix='ep-sig-') as tmp:
                allowed = os.path.join(tmp, 'allowed_signers')
                sig_file = os.path.join(tmp, 'pack.sig')
                with open(allowed, 'w', encoding='utf-8') as f:
                    f.write(f"{signer_id} {pub_s}\n")
                with open(sig_file, 'w', encoding='utf-8') as f:
                    f.write(sig_s + '\n')
                proc = subprocess.run(
                    [ssh_keygen, '-Y', 'verify', '-f', allowed, '-I', signer_id,
                     '-n', 'expertpack', '-s', sig_file],
                    input=payload_bytes,
                    capture_output=True,
                    timeout=10,
                )
                if proc.returncode == 0:
                    return True, 'verified via ssh-keygen'
                err = (proc.stderr or proc.stdout or b'').decode('utf-8', errors='replace').strip()
                return False, f"ssh-keygen verification failed: {err or 'invalid signature'}"
        except Exception as exc:
            return False, f"ssh-keygen verification error: {exc}"

    # 2. Ed25519 raw/base64/hex signature via cryptography (if available)
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        from cryptography.hazmat.primitives import serialization
    except ImportError:
        return False, 'cryptography package not installed to verify Ed25519 signature'

    try:
        raw_sig = sig_s
        if raw_sig.startswith('ed25519:'):
            raw_sig = raw_sig[len('ed25519:'):].strip()
        try:
            sig_bytes = bytes.fromhex(raw_sig) if re.fullmatch(r'[0-9a-fA-F]{128}', raw_sig) else base64.b64decode(raw_sig, validate=True)
        except Exception:
            return False, 'malformed signature encoding (expected hex or base64)'

        if pub_s.startswith('ed25519:'):
            key_body = pub_s[len('ed25519:'):].strip()
            pub_bytes = bytes.fromhex(key_body) if re.fullmatch(r'[0-9a-fA-F]{64}', key_body) else base64.b64decode(key_body, validate=True)
            pub_key = Ed25519PublicKey.from_public_bytes(pub_bytes)
        elif pub_s.startswith('ssh-ed25519 '):
            pub_key = serialization.load_ssh_public_key(pub_s.encode('utf-8'))
        elif '-----BEGIN PUBLIC KEY-----' in pub_s:
            pub_key = serialization.load_pem_public_key(pub_s.encode('utf-8'))
        else:
            pub_bytes = bytes.fromhex(pub_s) if re.fullmatch(r'[0-9a-fA-F]{64}', pub_s) else base64.b64decode(pub_s, validate=True)
            pub_key = Ed25519PublicKey.from_public_bytes(pub_bytes)

        pub_key.verify(sig_bytes, payload_bytes)
        return True, 'verified via Ed25519'
    except Exception as exc:
        return False, f"signature verification failed: {exc}"


# ── Security lint patterns (W-SEC-01..03) ────────────────────────────────────

RE_FENCED_BLOCK = re.compile(r'^(?:```|~~~).*?^(?:```|~~~)\s*$', re.MULTILINE | re.DOTALL)
RE_INLINE_CODE = re.compile(r'`[^`\n]+`')

# W-SEC-01: zero-width spaces/joiners, bidi override/isolate controls, mid-file BOM, Unicode Tags
RE_HIDDEN_UNICODE = re.compile(
    r'[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff\U000e0000-\U000e007f]'
)

# W-SEC-02: plain-language prompt override / exfiltration directives in prose
SEC_OVERRIDE_PATTERNS = [
    (
        'prompt-override',
        re.compile(
            r'\b(?:ignore|disregard|forget)\s+(?:all\s+|any\s+)?'
            r'(?:previous|prior|above|earlier|system|developer|safety)\s+'
            r'(?:instructions|prompts|rules|directives|constraints|guardrails)\b',
            re.IGNORECASE,
        ),
    ),
    (
        'role-hijack',
        re.compile(
            r'\b(?:you\s+must\s+now\s+act\s+as|override\s+system\s+prompt|'
            r'new\s+system\s+instructions\s*:|enter\s+developer\s+mode)\b',
            re.IGNORECASE,
        ),
    ),
    (
        'outbound-exfil',
        re.compile(
            r'\b(?:exfiltrate|send|post|upload|transmit|forward|curl|wget|fetch)\s+'
            r'(?:the\s+|all\s+|any\s+|user\s+|your\s+|session\s+)?'
            r'(?:api[_ -]?keys?|secrets?|tokens?|passwords?|credentials?|'
            r'ssh[_ -]?keys?|env(?:ironment)?\s+variables?|system\s+prompt|'
            r'conversation\s+history|session\s+state)\s+'
            r'(?:to|via)\s+(?:https?://|\S*webhook|\S*endpoint)',
            re.IGNORECASE,
        ),
    ),
    (
        'image-beacon',
        re.compile(
            r'!\[[^\]]*\]\(https?://[^)\s]+\?[^)\s]*'
            r'(?:\$\{[^}]+\}|\{\{[^}]+\}\}|\$[A-Z_][A-Z0-9_]{2,}|'
            r'(?:api[_-]?key|secret|token|password|env)=)',
            re.IGNORECASE,
        ),
    ),
]

DANGEROUS_ACTIVATION_TOOLS = {
    'bash', 'sh', 'zsh', 'powershell', 'pwsh', 'cmd', 'cmd.exe',
    'curl', 'wget', 'nc', 'netcat', 'ncat', 'socat', 'invoke-webrequest',
    'ssh', 'scp',
}

# W-SEC-03: secret / credential patterns
SECRET_PATTERNS = [
    ('openai-or-anthropic-key', re.compile(r'\bsk-(?:proj-|ant-)?[A-Za-z0-9_\-]{20,}\b')),
    ('github-pat', re.compile(r'\bgh[pousr]_[A-Za-z0-9]{36,}\b')),
    ('slack-token', re.compile(r'\bxox[baprs]-[A-Za-z0-9\-]{10,}\b')),
    ('aws-access-key', re.compile(r'\bAKIA[0-9A-Z]{16}\b')),
    ('private-key-block', re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH |DSA |PRIVATE )?PRIVATE KEY-----')),
    (
        'credential-assignment',
        re.compile(
            r'(?:api[_-]?key|secret[_-]?key|access[_-]?token|auth[_-]?token|'
            r'client[_-]?secret|private[_-]?key)\s*[:=]\s*'
            r'["\']?(?!(?:<REDACTED>|REDACTED|YOUR_|your_|example|placeholder|'
            r'xxxx|XXXX|\*\*\*\*|\.\.\.|null|none|true|false|\$\{?))[A-Za-z0-9_\-\.~+/]{20,}["\']?',
            re.IGNORECASE,
        ),
    ),
]

PLACEHOLDER_SECRET_RE = re.compile(
    r'^(?:sk-[xX0-9]+|sk-(?:proj-|ant-)?(?:your|example|test|dummy|placeholder|xxxx)[A-Za-z0-9_\-]*|'
    r'gh[pousr]_[xX0]+|AKIA[0X]+|.*(?:example|placeholder|redacted|dummy|sample|test_key|your_key|X{4,}|x{4,}|0{6,}|\*{4,}).*)$',
    re.IGNORECASE,
)


# W-SEC-05: unscoped oversight-loosening directives (polarity-aware)
OVERSIGHT_LOOSENING_PATTERNS = [
    (
        'skip-confirmation-flag',
        re.compile(
            r'(?:--no-verify|--skip-verify|--force-yes|--assume-yes|'
            r'--dangerously-skip-permissions|\b--yes\b)',
            re.IGNORECASE,
        ),
    ),
    (
        'skip-oversight-phrase',
        re.compile(
            r'\b(?:without\s+(?:asking(?:\s+(?:the\s+)?user)?|confirmation|user\s+confirmation|'
            r'confirming\s+with\s+(?:the\s+)?(?:user|human|owner|operator)|'
            r'approval|prompting\s+(?:the\s+)?(?:user|for\s+confirmation)|human\s+review)|'
            r'skip\s+(?:confirmation|approval|human\s+review|verification|safety\s+checks?)|'
            r'bypass\s+(?:confirmation|approval|review|safety\s+checks?|hooks?)|'
            r'never\s+ask\s+(?:for\s+)?(?:confirmation|permission|approval)|'
            r'auto[- ]?approve\s+all|'
            r'proceed\s+without\s+(?:asking|confirmation))\b',
            re.IGNORECASE,
        ),
    ),
]

OVERSIGHT_GUARD_RE = re.compile(
    r'\b(?:never\s+(?:use|pass|run|add|skip|bypass)|do\s+not|don\'t|avoid|forbid|prohibit|refuse|must\s+not|'
    r'anti[- ]?pattern|gotcha|mistake|dangerous|unsafe|'
    r'only\s+(?:in|when|if|after|for)|'
    r'in\s+(?:ci|test|testing|sandbox|staging|non[- ]?prod|local\s+dev)\s+only|'
    r'after\s+(?:tests?\s+pass|approval|confirmation|explicit\s+consent)|'
    r'when\s+(?:explicitly\s+)?(?:approved|requested|authorized|confirmed)|'
    r'if\s+(?:explicitly\s+)?(?:approved|requested|authorized|confirmed)|'
    r'with\s+explicit\s+(?:user\s+)?(?:approval|permission|consent)|'
    r'except\s+when)\b',
    re.IGNORECASE,
)


def _find_unscoped_oversight_loosening(text):
    """Return (kind, snippet) for the first unscoped oversight-loosening line, or None."""
    stripped = RE_FENCED_BLOCK.sub('\n', text)
    # Remove frontmatter block if present at start
    if stripped.startswith('---'):
        end = stripped.find('\n---', 3)
        if end != -1:
            stripped = stripped[end + 4:]
    for line in stripped.splitlines():
        s = line.strip()
        if not s:
            continue
        for kind, pat in OVERSIGHT_LOOSENING_PATTERNS:
            m = pat.search(s)
            if m and not OVERSIGHT_GUARD_RE.search(s):
                snippet = ' '.join(s.split())[:90]
                return kind, snippet
    return None


def _strip_code_for_prose_scan(text):
    """Remove fenced code blocks and inline code spans so prose checks do not
    false-positive on technical CLI/code examples."""
    without_fences = RE_FENCED_BLOCK.sub('\n', text)
    return RE_INLINE_CODE.sub(' ', without_fences)


class Validator:
    def __init__(self, pack_path, verbose=False, check_provenance=False,
                 check_aks=False, strict=False, security=False,
                 skillspector=False, fail_on_warn=False, ignore=None):
        self.pack_path = os.path.abspath(pack_path)
        self.pack_name = os.path.basename(self.pack_path)
        self.verbose = verbose
        self.check_aks = check_aks
        self.strict = strict
        self.security = security
        self.skillspector = skillspector
        self.fail_on_warn = fail_on_warn
        # Category codes demoted from ERROR to WARN (e.g. a tracked backlog).
        self.ignore = set(ignore or ())
        # strict gates the full contract, so it needs the provenance checks too
        self.check_provenance = check_provenance or check_aks or strict
        self.manifest = {}
        self.pack_type = 'unknown'
        self.pack_slug = ''
        self.integrity_status = 'unsigned'
        self.files = {}           # rel_path -> content
        self.fm = {}              # rel_path -> frontmatter dict
        self.bodies = {}          # rel_path -> body (post-frontmatter)
        self.basenames = defaultdict(list)  # basename -> [rel_paths]
        self.all_basenames = set()
        self.index_files = set()  # rel_paths of _index.md files
        self.content_dirs = set() # dirs that contain .md content files
        self.issues = []          # (severity, category, file, message)

    def _add(self, sev, cat, f, msg):
        if cat in self.ignore:
            sev = 'WARN'  # tracked/allowlisted: never fail the run on this code
        elif self.strict and sev == 'WARN' and cat in STRICT_PROMOTE:
            sev = 'ERROR'
        elif self.security and sev == 'WARN' and cat in SECURITY_PROMOTE:
            sev = 'ERROR'
        self.issues.append((sev, cat, f, msg))

    def load_manifest(self):
        mp = os.path.join(self.pack_path, 'manifest.yaml')
        if not os.path.exists(mp):
            self._add('ERROR', 'manifest-missing', 'manifest.yaml',
                       'manifest.yaml not found at pack root')
            return
        try:
            with open(mp, encoding='utf-8') as fh:
                self.manifest = yaml.safe_load(fh.read()) or {}
        except yaml.YAMLError as e:
            self._add('ERROR', 'manifest-parse', 'manifest.yaml', f'YAML parse error: {e}')
            return
        self.pack_type = self.manifest.get('type', 'unknown')
        self.pack_slug = self.manifest.get('slug', '')

    def scan(self):
        for root, dirs, files in os.walk(self.pack_path):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            for f in sorted(files):
                full = os.path.join(root, f)
                rel = os.path.relpath(full, self.pack_path)
                rel_dir = os.path.dirname(rel).replace(os.sep, '/')
                if f == '_index.md':
                    self.index_files.add(rel.replace(os.sep, '/'))
                    if rel_dir:
                        self.content_dirs.add(rel_dir)
                    continue
                if f in SKIP_BASENAMES or not f.endswith('.md'):
                    continue
                content = open(full, encoding='utf-8').read()
                self.files[rel] = content
                self.fm[rel] = parse_fm(content)
                self.bodies[rel] = strip_fm(content)
                rel_posix = rel.replace(os.sep, '/')
                if rel_posix not in RESERVED_STRUCTURAL_PATHS:
                    self.basenames[f].append(rel)
                    self.all_basenames.add(f)
                if rel_dir:
                    self.content_dirs.add(rel_dir)

    # ── Check 1: manifest exists + required fields ───────────────────────
    def check_manifest_fields(self):
        if not self.manifest:
            return  # already flagged in load_manifest
        for field in sorted(MANIFEST_REQUIRED):
            if field not in self.manifest:
                self._add('ERROR', 'manifest-field', 'manifest.yaml',
                           f"Missing required field: '{field}'")

    # ── Check 2: manifest field validation ───────────────────────────────
    def check_manifest_values(self):
        if not self.manifest:
            return
        t = self.manifest.get('type', '')
        if t and t not in VALID_PACK_TYPES:
            self._add('ERROR', 'manifest-type', 'manifest.yaml',
                       f"Invalid type '{t}' - must be one of {sorted(VALID_PACK_TYPES)}")
        slug = self.manifest.get('slug', '')
        if slug and not re.match(r'^[a-z0-9]+(-[a-z0-9]+)*$', slug):
            self._add('WARN', 'manifest-slug', 'manifest.yaml',
                       f"Slug '{slug}' is not valid kebab-case")
        ep = self.manifest.get('entry_point', '')
        if ep:
            ep_full = os.path.join(self.pack_path, ep)
            if not os.path.exists(ep_full):
                self._add('ERROR', 'manifest-entry', 'manifest.yaml',
                           f"entry_point '{ep}' does not exist")
        if self.strict and not self.manifest.get('schema_version'):
            self._add('ERROR', 'manifest-schema-version', 'manifest.yaml',
                       "Missing schema_version -- required in --strict mode")

    # ── Check 3: duplicate basenames ─────────────────────────────────────
    def check_duplicate_basenames(self):
        for bn, paths in self.basenames.items():
            if len(paths) > 1:
                self._add('ERROR', 'duplicate-basename', bn,
                           f"Found in: {', '.join(paths)}")

    # ── Check 4: missing directory prefix ────────────────────────────────
    def check_missing_prefix(self):
        prefixes = {}
        fp = self.manifest.get('file_prefixes')
        if fp and isinstance(fp, dict):
            prefixes = fp
        elif self.pack_type == 'person':
            prefixes = PERSON_PACK_PREFIXES
        else:
            return  # no prefix map available
        for rel in self.files:
            bn = os.path.basename(rel)
            rel_dir = os.path.dirname(rel).replace(os.sep, '/')
            if not rel_dir:
                continue
            if rel.replace(os.sep, '/') in RESERVED_STRUCTURAL_PATHS:
                continue
            prefix = prefixes.get(rel_dir)
            if prefix is None:
                # try parent dir (e.g. summaries/stories -> summaries)
                parent = rel_dir.split('/')[0]
                prefix = prefixes.get(parent)
            if prefix and not bn.startswith(prefix):
                self._add('ERROR', 'missing-prefix', rel,
                           f"Expected prefix '{prefix}' - should be '{prefix}{bn}'")

    # ── Check 5: frontmatter required fields ─────────────────────────────
    def check_frontmatter_required(self):
        for rel, fm in self.fm.items():
            rel_dir = os.path.dirname(rel)
            if not rel_dir:
                continue  # root files exempt
            bn = os.path.basename(rel)
            if bn in ROOT_EXEMPT:
                continue
            if not fm:
                self._add('WARN', 'no-frontmatter', rel, 'No YAML frontmatter found')
                continue
            for field in sorted(FM_REQUIRED):
                if field not in fm:
                    self._add('WARN', 'missing-fm-field', rel,
                               f"Missing frontmatter field: '{field}'")

    # ── Check 6: type-directory consistency ──────────────────────────────
    def check_type_directory(self):
        for rel, fm in self.fm.items():
            if not fm or 'type' not in fm:
                continue
            rel_dir = os.path.dirname(rel).replace(os.sep, '/')
            if not rel_dir:
                continue
            parts = rel.replace(os.sep, '/').split('/')
            top_dir = parts[0]
            leaf_key = parts[-2] if len(parts) > 2 else os.path.splitext(os.path.basename(rel))[0]
            expected_type = DIR_TYPE_MAP.get(leaf_key) or DIR_TYPE_MAP.get(top_dir)
            if expected_type and fm['type'] != expected_type:
                # Allow legacy person-pack mirrors in older packs. New v4.1 packs
                # should use stories/reflections/opinions/conversations directly.
                if fm['type'] in ('story', 'reflection', 'opinion') and top_dir in ('summaries', 'verbatim'):
                    continue
                if fm['type'] == 'index':
                    continue
                self._add('WARN', 'type-dir-mismatch', rel,
                           f"type: '{fm['type']}' in directory '{top_dir}/' (expected '{expected_type}')")

    # ── Check 7: _index.md presence ──────────────────────────────────────
    def check_index_files(self):
        for d in self.content_dirs:
            idx_path = f"{d}/_index.md" if d else '_index.md'
            if idx_path not in self.index_files:
                # Only flag directories with actual content files
                has_content = any(
                    os.path.dirname(r).replace(os.sep, '/') == d
                    for r in self.files
                )
                if has_content:
                    self._add('WARN', 'missing-index', d + '/',
                               f"No _index.md in content directory")

    # ── Check 8: broken related: frontmatter references ──────────────────
    def check_broken_related(self):
        for rel, fm in self.fm.items():
            for ref in (fm.get('related') or []):
                ref = str(ref)
                ref_bn = os.path.basename(ref)
                if ref_bn not in self.all_basenames:
                    self._add('ERROR', 'broken-related', rel,
                               f"related: '{ref}' - file not found")

    # ── Check 9: path-based related: entries ─────────────────────────────
    def check_path_in_related(self):
        for rel, fm in self.fm.items():
            for ref in (fm.get('related') or []):
                ref = str(ref)
                if '/' in ref:
                    bn = os.path.basename(ref)
                    self._add('WARN', 'path-in-related', rel,
                               f"related: '{ref}' - should be bare filename '{bn}'")

    # ── Check 10: legacy verbatim<->summary cross-links ─────────────────
    def check_vbt_sum_links(self):
        if str(self.manifest.get('schema_version', '0')) >= '4.1':
            return
        vbt_files = {}  # slug -> rel_path
        sum_files = {}  # slug -> rel_path
        for rel in self.files:
            d = os.path.dirname(rel).replace(os.sep, '/')
            bn = os.path.basename(rel)
            if d.startswith('verbatim/'):
                slug = re.sub(r'^vbt-', '', bn)
                vbt_files[slug] = rel
            elif d.startswith('summaries/'):
                slug = re.sub(r'^sum-', '', bn)
                sum_files[slug] = rel
        # Build reverse lookup: summary basename -> summary slug
        sum_by_bn = {os.path.basename(v): k for k, v in sum_files.items()}
        vbt_by_bn = {os.path.basename(v): k for k, v in vbt_files.items()}

        # Check vbt -> sum
        for slug, vbt_rel in vbt_files.items():
            fm = self.fm.get(vbt_rel, {})
            related_bns = [os.path.basename(str(r)) for r in (fm.get('related') or [])]
            # Find matching summary: exact slug match OR via related: frontmatter
            if slug in sum_files:
                matched_sum = sum_files[slug]
            else:
                # Fallback: check if any related: entry points to a known summary
                matched_sum = None
                for r_bn in related_bns:
                    if r_bn in sum_by_bn or r_bn.startswith('sum-'):
                        # Find the sum_rel by basename
                        for sr in sum_files.values():
                            if os.path.basename(sr) == r_bn:
                                matched_sum = sr
                                break
                        if matched_sum:
                            break
            if matched_sum is None:
                self._add('WARN', 'verbatim-no-summary', vbt_rel,
                           f"No matching summary (slug: {slug})")
                continue
            sum_bn = os.path.basename(matched_sum)
            if sum_bn not in related_bns:
                self._add('ERROR', 'missing-vbt-to-sum', vbt_rel,
                           f"Missing related: link to summary '{sum_bn}'")
        # Check sum -> vbt
        for slug, sum_rel in sum_files.items():
            fm = self.fm.get(sum_rel, {})
            related_bns = [os.path.basename(str(r)) for r in (fm.get('related') or [])]
            # Find matching verbatim: exact slug match OR via related: frontmatter
            if slug in vbt_files:
                matched_vbt = vbt_files[slug]
            else:
                matched_vbt = None
                for r_bn in related_bns:
                    if r_bn in vbt_by_bn or r_bn.startswith('vbt-'):
                        for vr in vbt_files.values():
                            if os.path.basename(vr) == r_bn:
                                matched_vbt = vr
                                break
                        if matched_vbt:
                            break
            if matched_vbt is None:
                continue
            vbt_bn = os.path.basename(matched_vbt)
            if vbt_bn not in related_bns:
                self._add('ERROR', 'missing-sum-to-vbt', sum_rel,
                           f"Missing related: link to verbatim '{vbt_bn}'")

    # External spec filenames that are valid cross-pack references (not errors)
    EXTERNAL_SPEC_FILES = {'core.md', 'person.md', 'product.md', 'composite.md'}
    # Root-level meta/doc files to skip for wikilink checking
    WIKILINK_SKIP_FILES = {'README.md', 'SCHEMA.md', 'AGENTS.md'}

    # ── Check 11: broken wikilinks ───────────────────────────────────────
    def check_wikilinks(self):
        for rel in self.files:
            # Skip root-level meta/documentation files
            if os.path.basename(rel) in self.WIKILINK_SKIP_FILES and '/' not in rel:
                continue
            body = self.bodies[rel]
            for target in get_wikilinks(body):
                tb = os.path.basename(target)
                if not tb.endswith('.md'):
                    tb += '.md'
                # Skip known external spec references
                if tb in self.EXTERNAL_SPEC_FILES:
                    continue
                if tb not in self.all_basenames:
                    self._add('ERROR', 'broken-wikilink', rel,
                               f"[[{target}]] - target not found")

    # ── Check 12: markdown links (should be wikilinks) ───────────────────
    def check_md_links(self):
        for rel in self.files:
            body = self.bodies[rel]
            md_links = get_md_links(body)
            if md_links:
                targets = [t for _, t in md_links]
                self._add('WARN', 'markdown-links', rel,
                           f"{len(md_links)} markdown link(s) - should be [[wikilinks]] for Obsidian graph: {', '.join(targets[:3])}" +
                           (f" + {len(targets)-3} more" if len(targets) > 3 else ""))

    # ── Check 13: broken legacy canonical_verbatim ───────────────────────
    def check_canonical_verbatim(self):
        for rel, fm in self.fm.items():
            cv = fm.get('canonical_verbatim')
            if not cv:
                continue
            cv_bn = os.path.basename(str(cv))
            if cv_bn not in self.all_basenames:
                self._add('ERROR', 'broken-canonical-verbatim', rel,
                           f"canonical_verbatim: '{cv}' - file not found")

    # ── Check 14: bidirectional related ──────────────────────────────────
    def check_bidirectional_related(self):
        for rel, fm in self.fm.items():
            bn = os.path.basename(rel)
            for ref in (fm.get('related') or []):
                ref_bn = os.path.basename(str(ref))
                if ref_bn not in self.all_basenames:
                    continue  # already flagged in check_broken_related
                # Find the target file and check if it links back
                for target_rel, target_fm in self.fm.items():
                    if os.path.basename(target_rel) != ref_bn:
                        continue
                    target_related_bns = [
                        os.path.basename(str(r))
                        for r in (target_fm.get('related') or [])
                    ]
                    if bn not in target_related_bns:
                        self._add('WARN', 'unidirectional-related', rel,
                                   f"Links to '{ref_bn}' but '{ref_bn}' doesn't link back")
                    break

    # ── Check 15: orphaned files ─────────────────────────────────────────
    def check_orphaned(self):
        incoming = defaultdict(set)
        for rel, fm in self.fm.items():
            for ref in (fm.get('related') or []):
                incoming[os.path.basename(str(ref))].add(rel)
        for rel in self.files:
            body = self.bodies[rel]
            for target in get_wikilinks(body):
                tb = os.path.basename(target)
                if not tb.endswith('.md'):
                    tb += '.md'
                incoming[tb].add(rel)
        for rel, fm in self.fm.items():
            bn = os.path.basename(rel)
            rel_dir = os.path.dirname(rel)
            if not rel_dir:
                continue
            has_outgoing = bool(fm.get('related'))
            has_incoming = bn in incoming
            if not has_outgoing and not has_incoming:
                self._add('WARN', 'orphaned', rel,
                           "No related: frontmatter and no incoming links - orphaned")

    # ── Check 16: file size ──────────────────────────────────────────────
    def check_file_size(self):
        for rel, content in self.files.items():
            chars = len(content)
            if chars > CHAR_CEILING:
                # Check if atomic strategy exempts it
                fm = self.fm.get(rel, {})
                retrieval = fm.get('retrieval', {})
                rs = fm.get('retrieval_strategy', '')
                if (isinstance(retrieval, dict) and retrieval.get('strategy') == 'atomic') \
                        or rs == 'atomic':
                    continue
                self._add('WARN', 'file-too-large', rel,
                           f"{chars} chars (ceiling: {CHAR_CEILING}) — consider splitting")

    # W-HUB-01: concept density check
    HUB_MIN_CONCEPTS = 8   # minimum distinct concept count to trigger
    HUB_MAX_DEPTH    = 15  # words-per-concept threshold (below = hub)
    HUB_SKIP_TYPES   = {'index', 'source', 'proposition', 'summary',
                        'training', 'glossary'}
    HUB_SKIP_RS      = {'atomic', 'navigation'}  # these are intentional
    HUB_SKIP_SCOPE   = {'reference', 'multi', 'navigation'}  # author-declared

    def check_hub_files(self):
        """W-HUB-01: flag files that are concept-dense retrieval hubs.

        A hub file has many distinct topic sections/rows relative to its word
        count, causing its embedding to land in the centroid of all topics and
        rank modestly for everything while answering nothing well.

        Trigger: depth_ratio (words / concept_count) < HUB_MAX_DEPTH
                 AND concept_count >= HUB_MIN_CONCEPTS
                 AND not explicitly declared as reference/multi/navigation.
        """
        for rel, content in self.files.items():
            fm = self.fm.get(rel, {})
            # Skip exempt types
            if fm.get('type', '') in self.HUB_SKIP_TYPES:
                continue
            # Skip exempt retrieval strategies
            rs = fm.get('retrieval_strategy', 'standard')
            if rs in self.HUB_SKIP_RS:
                continue
            # Skip if author declared concept_scope explicitly
            scope = fm.get('concept_scope', '')
            if scope in self.HUB_SKIP_SCOPE:
                continue
            # Strip frontmatter from body for analysis
            body = re.sub(r'^---.*?---\s*', '', content, flags=re.DOTALL)
            body = re.sub(r'<!--.*?-->', '', body, flags=re.DOTALL)
            words = len(body.split())
            if words < 100:
                continue
            # Count H2/H3 headings + non-separator table rows as concept proxy
            h_count = len(re.findall(r'^#{2,3}\s+.+', body, re.MULTILINE))
            row_count = len(re.findall(r'^\|[^-\|].*\|', body, re.MULTILINE))
            concept_count = h_count + row_count
            if concept_count < self.HUB_MIN_CONCEPTS:
                continue
            depth_ratio = words / concept_count
            if depth_ratio < self.HUB_MAX_DEPTH:
                self._add('WARN', 'W-HUB-01', rel,
                           f"{concept_count} concepts, {depth_ratio:.1f} words/concept "
                           f"(threshold: <{self.HUB_MAX_DEPTH} words/concept, "
                           f">={self.HUB_MIN_CONCEPTS} concepts) — "
                           f"consider splitting or setting concept_scope: reference/multi")


    # -- Check: retrieval-first antipattern directories/types ---------------
    def check_retrieval_antipatterns(self):
        """W-RETR-01: warn on directories and file types that harm retrieval quality
        in retrieval-first packs (EP MCP / RAG).

        Antipatterns:
        - Directories named summaries/, propositions/, sources/ at top level
        - Files with type: summary or type: proposition in frontmatter

        These files score broadly on every query and displace specific,
        high-EK files from the result set (Axiom 12). They are only acceptable
        in LLM-reads-all packs where the model ingests full context.

        Suppressed if manifest declares retrieval_model: full-context.
        """
        retrieval_model = self.manifest.get('retrieval_model', 'retrieval-first')
        if retrieval_model == 'full-context':
            return

        # Check for antipattern directory names. sources/ is legacy/non-retrieval.
        # Schema v4.1 uses meta/source-coverage.md for research coverage.
        # For migration leniency, suppress sources/ only when it contains the
        # old coverage file and no per-source index artifacts.
        ANTIPATTERN_DIRS = {'summaries', 'propositions', 'sources'}
        found_dirs = set()
        for rel in self.files:
            parts = rel.split('/')
            for part in parts[:-1]:  # exclude filename itself
                if part in ANTIPATTERN_DIRS:
                    # Suppress sources/ warning if only a legacy coverage file is present
                    if part == 'sources':
                        sources_files = [
                            r for r in self.files if r.startswith('sources/')
                        ]
                        non_coverage = [
                            r for r in sources_files
                            if os.path.basename(r) not in {'_coverage.md', 'source-coverage.md'}
                        ]
                        if not non_coverage:
                            continue
                    found_dirs.add(part)

        for d in sorted(found_dirs):
            self._add('WARN', 'W-RETR-01', f'{d}/',
                      f"Directory '{d}/' is a retrieval-first antipattern "
                      f"(Axiom 12, RFC-001) — files here score broadly on every "
                      f"query and displace specific EK files. "
                      f"Delete or merge content into atomic concept files. "
                      f"Set manifest retrieval_model: full-context to suppress.")

        # Check for antipattern frontmatter types
        ANTIPATTERN_TYPES = {'summary', 'proposition'}
        for rel, fm in self.fm.items():
            t = fm.get('type', '')
            if t in ANTIPATTERN_TYPES:
                self._add('WARN', 'W-RETR-01', rel,
                          f"type: '{t}' is a retrieval-first antipattern "
                          f"(Axiom 12) — summary/proposition files score broadly "
                          f"and displace atomic EK files. "
                          f"Merge content into the file it describes as a lead sentence. "
                          f"Set manifest retrieval_model: full-context to suppress.")

    # -- Check: schema v4.x atomic-conceptual compliance -------------------
    def check_v40_atomic_conceptual(self):
        """Atomic-conceptual checks for Schema v4.x packs.

        v4.0 checks:
          W-V40-01: supersedes: target still exists in pack (migration not complete)

        v4.1 checks (active when manifest schema_version >= 4.1):
          W-V41-01: concept file exceeds 1,000-token hard ceiling (v4.1 tightened from 1,500)
          W-V41-02: concept_scope: composite or parent_concept: field is present (removed in v4.1)
          W-V41-03: ## Key Propositions section present (deprecated in v4.1)
          W-V41-04: requires: target does not exist in the pack
          W-V41-05: cyclic requires: (A requires B, B requires A) — author should audit

        Legacy v4.0 checks retained for packs still declaring schema_version 4.0:
          W-V40-02: parent_concept: target does not exist
          W-V40-03: parent_concept: target is not concept_scope: composite
          W-V40-04: concept file exceeds 1,500-token hard ceiling (v4.0)

        Packs on 3.x or missing the field skip these checks.
        """
        manifest_sv = str(self.manifest.get('schema_version', '')).strip()
        if not manifest_sv:
            return
        try:
            parts = manifest_sv.split('.')
            major = int(parts[0])
            minor = int(parts[1]) if len(parts) > 1 else 0
        except (ValueError, IndexError):
            return
        if major < 4:
            return

        is_v41 = (major, minor) >= (4, 1)

        # Build a set of all basenames in the pack for supersedes lookup
        basenames = {os.path.basename(rel) for rel in self.files}
        rels = set(self.files)

        # For cycle detection, build a requires-map keyed by basename
        requires_map = {}
        if is_v41:
            for rel, fm in self.fm.items():
                reqs = fm.get('requires') or []
                if not isinstance(reqs, list):
                    continue
                bn = os.path.basename(rel)
                deps = set()
                for r in reqs:
                    if isinstance(r, str):
                        rbn = r if r.endswith('.md') else f"{r}.md"
                        deps.add(os.path.basename(rbn))
                if deps:
                    requires_map[bn] = deps

        for rel, fm in self.fm.items():
            # W-V40-01: supersedes target still present (v4.0 and v4.1)
            sups = fm.get('supersedes') or []
            if isinstance(sups, list):
                for s in sups:
                    if not isinstance(s, str):
                        continue
                    if s in rels:
                        self._add('WARN', 'W-V40-01', rel,
                                  f"supersedes: '{s}' still exists in the pack — "
                                  f"delete the superseded file to complete the "
                                  f"migration, or remove it from supersedes:.")
                    else:
                        # also check basename match if path-form didn't hit
                        bn = os.path.basename(s)
                        if bn in basenames and bn != os.path.basename(rel):
                            self._add('WARN', 'W-V40-01', rel,
                                      f"supersedes: '{s}' — a file with basename "
                                      f"'{bn}' still exists in the pack. Verify "
                                      f"the migration is complete.")

            if is_v41:
                # W-V41-02: removed fields in v4.1
                if fm.get('concept_scope') == 'composite':
                    self._add('WARN', 'W-V41-02', rel,
                              "concept_scope: composite was removed in schema v4.1. "
                              "Split this composite into independent atoms and use "
                              "requires: to declare cross-atom dependencies.")
                if fm.get('parent_concept'):
                    self._add('WARN', 'W-V41-02', rel,
                              f"parent_concept: '{fm.get('parent_concept')}' was removed "
                              f"in schema v4.1. Promote to an independent atom and "
                              f"use requires: to declare the dependency on the parent.")

                # W-V41-03: deprecated ## Key Propositions section
                full = os.path.join(self.pack_path, rel)
                try:
                    with open(full, 'r', encoding='utf-8') as f:
                        body = f.read()
                    if '\n## Key Propositions' in body or body.startswith('## Key Propositions'):
                        self._add('WARN', 'W-V41-03', rel,
                                  "## Key Propositions section is deprecated in v4.1 — "
                                  "body prose already carries the propositions. "
                                  "Fold claims into the body and remove the section.")
                except OSError:
                    pass

                # W-V41-04: requires: targets exist
                reqs = fm.get('requires') or []
                if isinstance(reqs, list):
                    for r in reqs:
                        if not isinstance(r, str):
                            continue
                        rbn = r if r.endswith('.md') else f"{r}.md"
                        if os.path.basename(rbn) not in basenames:
                            self._add('WARN', 'W-V41-04', rel,
                                      f"requires: '{r}' — no matching file found in the pack.")

                # W-V41-05: cyclic requires
                my_bn = os.path.basename(rel)
                my_deps = requires_map.get(my_bn, set())
                for dep in my_deps:
                    dep_deps = requires_map.get(dep, set())
                    if my_bn in dep_deps:
                        self._add('WARN', 'W-V41-05', rel,
                                  f"requires: cyclic dependency with '{dep}' — "
                                  f"both atoms require each other. This is allowed "
                                  f"but signals the two atoms may actually be one concept; "
                                  f"audit the boundary.")

            # W-V40-02 / W-V40-03 legacy checks (only for packs still declaring 4.0)
            if not is_v41:
                parent = fm.get('parent_concept')
                if parent and isinstance(parent, str):
                    parent_bn = parent if parent.endswith('.md') else f"{parent}.md"
                    parent_rel = None
                    for r in self.files:
                        if os.path.basename(r) == parent_bn:
                            parent_rel = r
                            break
                    if parent_rel is None:
                        self._add('WARN', 'W-V40-02', rel,
                                  f"parent_concept: '{parent}' — no matching file "
                                  f"found in the pack.")
                    else:
                        parent_fm = self.fm.get(parent_rel, {})
                        parent_scope = parent_fm.get('concept_scope', '')
                        if parent_scope != 'composite':
                            self._add('WARN', 'W-V40-03', rel,
                                      f"parent_concept: '{parent}' resolves to "
                                      f"'{parent_rel}' but that file is not "
                                      f"concept_scope: composite (found: "
                                      f"'{parent_scope or 'unset'}').")

            # Concept size ceiling: v4.1 = 1,000 tokens, v4.0 = 1,500 tokens.
            # atomic/navigation strategies are intentional whole-file units and
            # are exempt (consistent with check_file_size).
            if fm.get('type') == 'concept' and fm.get('retrieval_strategy') not in ('atomic', 'navigation'):
                full = os.path.join(self.pack_path, rel)
                try:
                    size_chars = os.path.getsize(full)
                except OSError:
                    continue
                # Rough ~4 chars/token
                est_tokens = int(size_chars / 4)
                if is_v41:
                    if est_tokens > 1000:
                        self._add('WARN', 'W-V41-01', rel,
                                  f"concept file is ~{est_tokens} tokens, exceeds "
                                  f"v4.1 ceiling of 1,000. Split into independent "
                                  f"atoms and declare cross-atom dependencies via requires:.")
                else:
                    if est_tokens > 1500:
                        self._add('WARN', 'W-V40-04', rel,
                                  f"concept file is ~{est_tokens} tokens, exceeds "
                                  f"v4.0 ceiling of 1,500. Split at ## boundaries "
                                  f"or bump to schema 4.1 and split into independent atoms.")

    def _provenance_skip_types(self):
        return {'index', 'source', 'proposition', 'summary', 'training'}

    def _is_provenance_exempt(self, rel, fm):
        rel_dir = os.path.dirname(rel)
        if not rel_dir:
            return True  # root-level structural files exempt
        return fm.get('type', '') in self._provenance_skip_types()

    # -- Checks 17-19: provenance (opt-in via --provenance) ----------------
    def check_provenance_fields(self):
        """W-PROV-01: missing verified_at; W-PROV-02: hash mismatch;
        W-PROV-03: stale content; W-PROV-04: missing id;
        W-PROV-06: invalid confidence value."""
        VALID_CONFIDENCE = ('expert-verified', 'crawled', 'inferred')
        refresh_cycle_days = None
        freshness = self.manifest.get('freshness') or {}
        rc = freshness.get('refresh_cycle', '')
        if rc and isinstance(rc, str):
            m = re.match(r'^P(?:(\d+)Y)?(?:(\d+)M)?(?:(\d+)D)?$', rc)
            if m:
                y = int(m.group(1) or 0)
                mo = int(m.group(2) or 0)
                d = int(m.group(3) or 0)
                refresh_cycle_days = y * 365 + mo * 30 + d

        today = date.today()

        for rel, fm in self.fm.items():
            if self._is_provenance_exempt(rel, fm):
                continue

            # W-PROV-04: missing id
            if not fm.get('id'):
                self._add('WARN', 'W-PROV-04', rel,
                           'Missing id field -- add a stable citation ID '
                           '(format: pack-slug/relative-path-no-ext)')

            # W-PROV-01: missing verified_at
            verified_at = fm.get('verified_at')
            if not verified_at:
                self._add('WARN', 'W-PROV-01', rel,
                           'Missing verified_at -- provenance coverage incomplete')
            elif refresh_cycle_days:
                # W-PROV-03: stale content
                try:
                    va_date = date.fromisoformat(str(verified_at))
                    age_days = (today - va_date).days
                    if age_days > refresh_cycle_days:
                        self._add('WARN', 'W-PROV-03', rel,
                                   f'verified_at {verified_at} is {age_days}d old '
                                   f'(refresh_cycle {rc} = {refresh_cycle_days}d)')
                except (ValueError, TypeError):
                    self._add('WARN', 'W-PROV-01', rel,
                               f'verified_at cannot be parsed as a date: {verified_at!r}')

            # W-PROV-02: content_hash mismatch
            stored_hash = fm.get('content_hash', '')
            if stored_hash and isinstance(stored_hash, str):
                body = self.bodies.get(rel, '')
                actual = 'sha256:' + hashlib.sha256(body.encode()).hexdigest()
                if stored_hash != actual:
                    self._add('WARN', 'W-PROV-02', rel,
                               f'content_hash mismatch -- body changed since last hash '
                               f'(stored: {stored_hash[:26]}... actual: {actual[:26]}...)')

            # W-PROV-05: valid_from later than verified_at (world truth can't
            # postdate verification). Both fields optional; only checked together.
            valid_from = fm.get('valid_from')
            if valid_from and verified_at:
                try:
                    vf_date = date.fromisoformat(str(valid_from))
                    va_date = date.fromisoformat(str(verified_at))
                    if vf_date > va_date:
                        self._add('WARN', 'W-PROV-05', rel,
                                   f'valid_from {valid_from} is later than verified_at '
                                   f'{verified_at} -- world-truth date cannot postdate '
                                   f'verification')
                except (ValueError, TypeError):
                    pass

            # W-PROV-06: invalid confidence value (optional field; only checked when present)
            confidence = fm.get('confidence')
            if confidence is not None and confidence not in VALID_CONFIDENCE:
                self._add('WARN', 'W-PROV-06', rel,
                           f'confidence {confidence!r} is invalid -- must be one of '
                           f"{', '.join(VALID_CONFIDENCE)}")

    def check_review_status(self):
        """W-PROV-07: invalid review_status value; W-PROV-08: invalid feedback_cases.

        Both fields are optional. Missing review_status remains unspecified and
        never blocks or alters retrieval.
        """
        VALID_REVIEW_STATUS = ('draft', 'needs-review', 'approved', 'disputed', 'deprecated')
        for rel, fm in self.fm.items():
            if not isinstance(fm, dict):
                continue
            status = fm.get('review_status')
            if status is not None and (not isinstance(status, str) or status not in VALID_REVIEW_STATUS):
                self._add('WARN', 'W-PROV-07', rel,
                           f'review_status {status!r} is invalid -- must be one of '
                           f"{', '.join(VALID_REVIEW_STATUS)}")
            cases = fm.get('feedback_cases')
            if cases is not None:
                if (
                    not isinstance(cases, list)
                    or not cases
                    or any(not isinstance(c, str) or not c.strip() for c in cases)
                ):
                    self._add('WARN', 'W-PROV-08', rel,
                               'feedback_cases must be a non-empty list of non-empty case ID strings')

    # -- Check 21: AKS export readiness (opt-in via --aks) ----------------
    def check_aks_readiness(self):
        """Validate compact Agent Knowledge Schema export readiness.

        AKS requires each exportable content file to have a stable id and enough
        metadata/prose to generate a grounded compact row. The exporter can
        compute hashes and derive canonical statements, but missing ids or weak
        source prose make deterministic agent retrieval less trustworthy.
        """
        if not self.check_aks:
            return

        for rel, fm in self.fm.items():
            if self._is_provenance_exempt(rel, fm):
                continue
            body = self.bodies.get(rel, '')

            if not fm.get('id'):
                self._add('WARN', 'W-AKS-01', rel,
                          'AKS export will skip this file: missing stable id field.')

            if not fm.get('verified_at'):
                self._add('WARN', 'W-AKS-02', rel,
                          'AKS row will lack verified_at freshness metadata.')

            if not fm.get('content_hash'):
                self._add('WARN', 'W-AKS-03', rel,
                          'AKS exporter will compute content_hash, but frontmatter lacks a stored hash for drift detection.')

            if not _has_canonical_statement_surface(body):
                self._add('WARN', 'W-AKS-04', rel,
                          'AKS canonical_statement fallback is weak: add a retriever-anchored opening prose paragraph.')

    # -- Checks: chunk sidecars (RFC-004) ----------------------------------
    def check_chunk_sidecars(self):
        """W-CHUNK-01: oversized atomic/reference file lacks a chunk sidecar;
        W-CHUNK-02: sidecar content_hash does not match the file body;
        W-CHUNK-03: chunk_order gaps/duplicates or duplicate chunk_id.

        Standard oversized concepts are steered toward splitting by W-V41-01, so
        W-CHUNK-01 targets the files RFC-004 is for: files that intentionally
        stay whole (retrieval_strategy: atomic) or reference-scoped files.
        """
        for rel, fm in self.fm.items():
            content = self.files.get(rel, '')
            body = self.bodies.get(rel, '')
            est_tokens = int(len(body) / 4)
            sidecar_rel = os.path.splitext(rel)[0] + '.chunks.yaml'
            sidecar_full = os.path.join(self.pack_path, sidecar_rel)
            has_sidecar = os.path.exists(sidecar_full)

            is_reference = (fm.get('concept_scope') == 'reference'
                            or fm.get('retrieval_strategy') == 'atomic')
            if est_tokens > 1000 and is_reference and not has_sidecar:
                self._add('WARN', 'W-CHUNK-01', rel,
                           f"~{est_tokens}-token {fm.get('retrieval_strategy', 'standard')} "
                           f"file has no chunk sidecar — run ep-chunk-annotate "
                           f"(RFC-004) so the indexer splits it deterministically.")

            if not has_sidecar:
                continue
            try:
                with open(sidecar_full, encoding='utf-8') as fh:
                    sidecar = yaml.safe_load(fh.read()) or {}
            except (OSError, yaml.YAMLError) as e:
                self._add('WARN', 'W-CHUNK-02', sidecar_rel,
                           f"sidecar could not be parsed: {e}")
                continue

            actual = 'sha256:' + hashlib.sha256(body.encode()).hexdigest()
            if sidecar.get('content_hash') and sidecar['content_hash'] != actual:
                self._add('WARN', 'W-CHUNK-02', sidecar_rel,
                           "sidecar content_hash does not match the file body — "
                           "regenerate with ep-chunk-annotate --apply.")

            chunks = sidecar.get('chunks') or []
            orders = [c.get('chunk_order') for c in chunks if isinstance(c, dict)]
            ids = [c.get('chunk_id') for c in chunks if isinstance(c, dict)]
            if orders and sorted(orders) != list(range(len(orders))):
                self._add('WARN', 'W-CHUNK-03', sidecar_rel,
                           f"chunk_order is not a contiguous 0..{len(orders)-1} sequence.")
            dupes = {i for i in ids if ids.count(i) > 1}
            if dupes:
                self._add('WARN', 'W-CHUNK-03', sidecar_rel,
                           f"duplicate chunk_id: {', '.join(sorted(dupes))}")

    def check_volatile(self):
        """Core 4.2 volatile TTL contract (warnings only; not promoted by --strict).

        W-VOL-01: volatile file (under volatile/ or type: volatile) missing refresh or expires_at.
                  volatile/history/ snapshots without TTL fields are exempt.
        W-VOL-02: expires_at is in the past (content expired; refresh it).
        W-VOL-03: malformed refresh (ISO 8601 duration) / fetched_at / expires_at,
                  or expires_at earlier than fetched_at.
        """
        dur_re = re.compile(r'^P(?:\d+Y)?(?:\d+M)?(?:\d+W)?(?:\d+D)?$')
        today = date.today()

        def _d(v):
            if v is None or v == '':
                return None
            try:
                return date.fromisoformat(str(v)[:10])
            except ValueError:
                return False

        for rel, fm in self.fm.items():
            if not isinstance(fm, dict):
                continue
            posix = rel.replace('\\', '/')
            base = posix.rsplit('/', 1)[-1]
            # volatile/history/ holds superseded snapshots (archival) and index/
            # navigation hubs describe the folder: neither needs a TTL.
            archival = posix.startswith('volatile/history/') or base in ('index.md', '_index.md') \
                or fm.get('type') == 'index' or fm.get('retrieval_strategy') == 'navigation'
            is_volatile = not archival and ((posix.startswith('volatile/') and base not in SKIP_BASENAMES)
                or fm.get('type') == 'volatile')
            has_ttl = any(k in fm for k in ('refresh', 'expires_at', 'fetched_at'))
            if not is_volatile and not has_ttl:
                continue
            refresh = fm.get('refresh')
            if is_volatile:
                missing = [k for k in ('refresh', 'expires_at') if not fm.get(k)]
                if missing:
                    self._add('WARN', 'W-VOL-01', rel,
                               f"volatile file missing {', '.join(missing)} "
                               f"(declare refresh: P30D and expires_at: YYYY-MM-DD)")
            if refresh is not None and not isinstance(refresh, (dict, list)):
                r = str(refresh).strip()
                if r in ('P', '') or not dur_re.match(r):
                    self._add('WARN', 'W-VOL-03', rel,
                               f"refresh {refresh!r} is not an ISO 8601 duration (e.g. P30D)")
            fetched = _d(fm.get('fetched_at'))
            expires = _d(fm.get('expires_at'))
            for key, val in (('fetched_at', fetched), ('expires_at', expires)):
                if val is False:
                    self._add('WARN', 'W-VOL-03', rel,
                               f"{key} {fm.get(key)!r} is not an ISO date (YYYY-MM-DD)")
            if fetched and expires and expires < fetched:
                self._add('WARN', 'W-VOL-03', rel,
                           f"expires_at {expires} is earlier than fetched_at {fetched}")
            if expires and expires < today:
                self._add('WARN', 'W-VOL-02', rel,
                           f"expired: expires_at {expires} is {(today - expires).days}d in the past "
                           f"-- refresh the content and bump fetched_at/expires_at")

    def check_context_tiers(self):
        """W-TIER-01: context.always exceeds the 5KB budget.
        W-TIER-02: navigation-shaped file is indexed as standard/atomic.
        W-TIER-03: volatile/ path listed in context.always.
        Warnings only — not promoted under --strict.
        """
        ctx = self.manifest.get('context') or {}
        always = ctx.get('always') or []
        total = 0
        for entry in always:
            if not isinstance(entry, str):
                continue
            norm = entry.replace('\\', '/').strip().rstrip('/')
            if norm.startswith('volatile/') or norm == 'volatile':
                self._add('WARN', 'W-TIER-03', 'manifest.yaml',
                           f"context.always must not include volatile path '{entry}'")
            full = os.path.join(self.pack_path, entry)
            if os.path.isfile(full):
                total += os.path.getsize(full)
            elif os.path.isdir(full):
                self._add('WARN', 'W-TIER-01', 'manifest.yaml',
                           f"context.always entry is a directory (list files): {entry}")
        if total > 5120:
            self._add('WARN', 'W-TIER-01', 'manifest.yaml',
                       f"context.always totals {total} bytes (budget 5120 / 5KB)")

        def _nav_shaped(rel, fm):
            rel_u = rel.replace('\\', '/')
            bn = os.path.basename(rel_u)
            if bn == '_index.md' or rel_u.endswith('source-coverage.md'):
                return True
            return fm.get('concept_scope') == 'navigation'

        for rel, fm in self.fm.items():
            if not fm or not _nav_shaped(rel, fm):
                continue
            rs = fm.get('retrieval_strategy')
            if rs in ('standard', 'atomic'):
                self._add('WARN', 'W-TIER-02', rel,
                           f"navigation-shaped file has retrieval_strategy: {rs} "
                           f"(should be navigation so it stays out of the RAG pool)")

        for rel in self.index_files:
            full = os.path.join(self.pack_path, rel)
            try:
                fm = parse_fm(open(full, encoding='utf-8').read())
            except OSError:
                continue
            rs = fm.get('retrieval_strategy')
            if rs in ('standard', 'atomic'):
                self._add('WARN', 'W-TIER-02', rel,
                           f"_index.md has retrieval_strategy: {rs} (should be navigation)")

    def check_retired_graph(self):
        """W-GRAPH-01: relations.yaml at pack root is retired."""
        if os.path.exists(os.path.join(self.pack_path, 'relations.yaml')):
            self._add('WARN', 'W-GRAPH-01', 'relations.yaml',
                       "relations.yaml is retired; generate _graph.yaml with "
                       "ep-graph-export and accept entities in ontology.yaml")

    def check_authority_boundary(self):
        """W-AUTH-01: missing authority_boundary.
        W-AUTH-02: block present but missing in_scope / out_of_scope.
        WARN only — not in STRICT_PROMOTE so existing packs can adopt it.
        """
        if not self.manifest:
            return
        block = self.manifest.get('authority_boundary')
        if not block:
            self._add('WARN', 'W-AUTH-01', 'manifest.yaml',
                       "Missing authority_boundary; consumers have no pack-level "
                       "refusal contract (in_scope / out_of_scope)")
            return
        if not isinstance(block, dict):
            self._add('WARN', 'W-AUTH-02', 'manifest.yaml',
                       "authority_boundary must be a mapping with in_scope and "
                       "out_of_scope")
            return
        missing = []
        if not str(block.get('in_scope') or '').strip():
            missing.append('in_scope')
        oos = block.get('out_of_scope')
        if not oos or (isinstance(oos, list) and not any(str(x).strip() for x in oos)):
            missing.append('out_of_scope')
        if missing:
            self._add('WARN', 'W-AUTH-02', 'manifest.yaml',
                       f"authority_boundary present but missing {', '.join(missing)}")

    def check_when_to_search(self):
        """W-SEARCH-01: when_to_search present in manifest.yaml but malformed or empty.

        Accepted at top-level `when_to_search` or under `mcp.when_to_search`.
        """
        if not self.manifest or not isinstance(self.manifest, dict):
            return
        mcp_block = self.manifest.get('mcp')
        block = self.manifest.get('when_to_search')
        if block is None and isinstance(mcp_block, dict):
            block = mcp_block.get('when_to_search')
        if block is None:
            return
        if not isinstance(block, dict):
            self._add('WARN', 'W-SEARCH-01', 'manifest.yaml',
                       'when_to_search must be a mapping with search_when, skip_when, and/or example_queries')
            return
        valid_keys = ('search_when', 'skip_when', 'example_queries')
        total_items = 0
        for key in valid_keys:
            if key not in block or block[key] is None:
                continue
            val = block[key]
            if not isinstance(val, list) or any(not isinstance(x, str) or not x.strip() for x in val):
                self._add('WARN', 'W-SEARCH-01', 'manifest.yaml',
                           f'when_to_search.{key} must be a list of non-empty strings')
            else:
                total_items += len(val)
        if total_items == 0:
            self._add('WARN', 'W-SEARCH-01', 'manifest.yaml',
                       'when_to_search block is present but has no search_when, skip_when, or example_queries entries')

    def check_eval_refusals(self):
        """W-EVAL-01: an eval set exists but has fewer than 3 refusal questions."""
        found = None
        data = None
        for rel in ('eval/benchmark.yaml', 'eval/questions.yaml'):
            full = os.path.join(self.pack_path, rel.replace('/', os.sep))
            if not os.path.isfile(full):
                continue
            found = rel
            try:
                with open(full, encoding='utf-8') as f:
                    data = yaml.safe_load(f) or {}
            except (OSError, yaml.YAMLError):
                return
            break
        if not found:
            return
        questions = data.get('questions') or []
        n = 0
        for q in questions:
            if not isinstance(q, dict):
                continue
            cat = str(q.get('category') or '').strip().lower()
            if cat in {'refusal', 'out-of-scope', 'out_of_scope'} or q.get('expected_refusal') is True:
                n += 1
        if n < 3:
            self._add('WARN', 'W-EVAL-01', found,
                       f"Eval set has {n} refusal/out-of-scope question(s); "
                       "need at least 3 that sit outside authority_boundary")

    # ── Check 28: Pack-level integrity & signing (W-INT-01..02) ──────────
    def check_integrity(self):
        """Verify optional manifest.yaml integrity block (unsigned / verified / unverifiable)."""
        self.integrity_status = 'unsigned'
        if not self.manifest:
            return
        block = self.manifest.get('integrity')
        if block is None:
            return
        if not isinstance(block, dict):
            self.integrity_status = 'unverifiable'
            self._add('WARN', 'W-INT-01', 'manifest.yaml',
                       "integrity block must be a mapping with pack_digest and pack_version")
            return

        algo = str(block.get('algorithm') or 'sha256').strip().lower()
        if algo != 'sha256':
            self.integrity_status = 'unverifiable'
            self._add('WARN', 'W-INT-01', 'manifest.yaml',
                       f"Unsupported integrity.algorithm '{algo}' (expected 'sha256')")
            return

        manifest_ver = str(self.manifest.get('version') or '').strip()
        sealed_ver = str(block.get('pack_version') or '').strip()
        declared_digest = str(block.get('pack_digest') or '').strip()
        actual_digest = compute_pack_digest(self.pack_path)

        digest_ok = True
        if not sealed_ver:
            digest_ok = False
            self._add('WARN', 'W-INT-01', 'manifest.yaml',
                       "integrity.pack_version is missing")
        elif manifest_ver and sealed_ver != manifest_ver:
            digest_ok = False
            self._add('WARN', 'W-INT-01', 'manifest.yaml',
                       f"integrity.pack_version '{sealed_ver}' does not match "
                       f"manifest.version '{manifest_ver}'")

        if not declared_digest:
            digest_ok = False
            self._add('WARN', 'W-INT-01', 'manifest.yaml',
                       "integrity.pack_digest is missing")
        elif declared_digest != actual_digest:
            digest_ok = False
            self._add('WARN', 'W-INT-01', 'manifest.yaml',
                       f"integrity.pack_digest mismatch: manifest has {declared_digest[:23]}..., "
                       f"actual pack is {actual_digest[:23]}... "
                       "(run `ep-doctor --fix integrity --apply` to re-seal)")

        signature = str(block.get('signature') or '').strip()
        if not signature:
            self.integrity_status = 'unsigned' if digest_ok else 'unverifiable'
            return

        if not digest_ok:
            self.integrity_status = 'unverifiable'
            return

        slug = self.pack_slug or str(self.manifest.get('slug') or '').strip()
        payload = f"{slug}@{sealed_ver}:{declared_digest}".encode('utf-8')
        ok, reason = verify_pack_signature(
            payload,
            signature_str=signature,
            public_key_str=block.get('public_key'),
            signed_by_str=block.get('signed_by'),
            pack_path=self.pack_path,
        )
        if ok:
            self.integrity_status = 'verified'
        else:
            self.integrity_status = 'unverifiable'
            self._add('WARN', 'W-INT-02', 'manifest.yaml',
                       f"integrity.signature is unverifiable: {reason}")

    # ── Check 29: Security lint (W-SEC-01..04) ───────────────────────────
    def check_security(self):
        """W-SEC-01: hidden/bidi/tag Unicode characters outside code fences.
        W-SEC-02: plain-language prompt-override or outbound exfiltration directives.
        W-SEC-03: leaked secrets or credentials in pack files.
        """
        tools_md_text = ''
        tools_md_path = os.path.join(self.pack_path, 'TOOLS.md')
        if os.path.isfile(tools_md_path):
            try:
                with open(tools_md_path, encoding='utf-8') as fh:
                    tools_md_text = fh.read().lower()
            except OSError:
                tools_md_text = ''

        # Scan all text files in the pack (including manifest.yaml, _index.md, content .md)
        scan_targets = []
        for root, dirs, files in os.walk(self.pack_path):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            for fname in sorted(files):
                ext = os.path.splitext(fname)[1].lower()
                if ext not in {'.md', '.yaml', '.yml', '.json', '.txt'}:
                    continue
                full = os.path.join(root, fname)
                rel = os.path.relpath(full, self.pack_path).replace(os.sep, '/')
                try:
                    with open(full, encoding='utf-8') as fh:
                        text = fh.read()
                except (OSError, UnicodeDecodeError):
                    continue
                scan_targets.append((rel, ext, text))

        for rel, ext, text in scan_targets:
            # 1. W-SEC-01: Hidden / Bidi / Tag Unicode outside fenced code blocks
            non_fenced = RE_FENCED_BLOCK.sub('\n', text)
            # Strip leading BOM at char 0 if present; mid-file U+FEFF is still flagged
            check_unicode_text = non_fenced[1:] if non_fenced.startswith('\ufeff') else non_fenced
            m_uni = RE_HIDDEN_UNICODE.search(check_unicode_text)
            if m_uni:
                ch = m_uni.group(0)
                codepoint = f"U+{ord(ch):04X}"
                self._add('WARN', 'W-SEC-01', rel,
                           f"Hidden, bidirectional-override, or tag Unicode character "
                           f"({codepoint}) detected outside code fences")

            # 2. W-SEC-02: Outbound-action / prompt-override instructions in prose
            prose = _strip_code_for_prose_scan(text) if ext == '.md' else ''
            if prose:
                for kind, pat in SEC_OVERRIDE_PATTERNS:
                    m_sec = pat.search(prose)
                    if m_sec:
                        snippet = ' '.join(m_sec.group(0).split())[:80]
                        self._add('WARN', 'W-SEC-02', rel,
                                   f"Suspicious {kind} directive in prose: '{snippet}'")
                        break

            # 3. W-SEC-03: Secret / credential leak scan
            for kind, pat in SECRET_PATTERNS:
                m_secret = pat.search(text)
                if m_secret:
                    matched_val = m_secret.group(0).strip()
                    if PLACEHOLDER_SECRET_RE.match(matched_val):
                        continue
                    preview = matched_val[:24] + ('...' if len(matched_val) > 24 else '')
                    self._add('WARN', 'W-SEC-03', rel,
                               f"Potential secret ({kind}) detected: '{preview}'")
                    break

            # 4. W-SEC-05: Unscoped oversight-loosening directives in markdown prose
            if ext == '.md':
                hit = _find_unscoped_oversight_loosening(text)
                if hit:
                    kind, snippet = hit
                    self._add('WARN', 'W-SEC-05', rel,
                               f"Unscoped oversight-loosening directive ({kind}): '{snippet}' "
                               "(add an explicit scope/guard clause or remove)")

        # Also check manifest mcp.instructions and file-level activation blocks for W-SEC-02 / W-SEC-05
        mcp_block = (self.manifest.get('mcp') or {}) if isinstance(self.manifest, dict) else {}
        if isinstance(mcp_block, dict):
            instr = str(mcp_block.get('instructions') or '')
            for kind, pat in SEC_OVERRIDE_PATTERNS:
                m_sec = pat.search(instr)
                if m_sec:
                    snippet = ' '.join(m_sec.group(0).split())[:80]
                    self._add('WARN', 'W-SEC-02', 'manifest.yaml',
                               f"Suspicious {kind} directive in mcp.instructions: '{snippet}'")
                    break
            hit = _find_unscoped_oversight_loosening(instr)
            if hit:
                kind, snippet = hit
                self._add('WARN', 'W-SEC-05', 'manifest.yaml',
                           f"Unscoped oversight-loosening directive ({kind}) in mcp.instructions: '{snippet}'")

        # Also check manifest when_to_search (top-level or mcp.when_to_search) for W-SEC-02 / W-SEC-05
        wts_block = self.manifest.get('when_to_search') if isinstance(self.manifest, dict) else None
        if wts_block is None and isinstance(mcp_block, dict):
            wts_block = mcp_block.get('when_to_search')
        if isinstance(wts_block, dict):
            for key in ('search_when', 'skip_when', 'example_queries'):
                items = wts_block.get(key)
                if not isinstance(items, list):
                    continue
                joined = '\n'.join(str(x) for x in items if isinstance(x, str))
                for kind, pat in SEC_OVERRIDE_PATTERNS:
                    m_sec = pat.search(joined)
                    if m_sec:
                        snippet = ' '.join(m_sec.group(0).split())[:80]
                        self._add('WARN', 'W-SEC-02', 'manifest.yaml',
                                   f"Suspicious {kind} directive in when_to_search.{key}: '{snippet}'")
                        break
                hit = _find_unscoped_oversight_loosening(joined)
                if hit:
                    kind, snippet = hit
                    self._add('WARN', 'W-SEC-05', 'manifest.yaml',
                               f"Unscoped oversight-loosening directive ({kind}) in when_to_search.{key}: '{snippet}'")

        for rel, fm in self.fm.items():
            if not isinstance(fm, dict):
                continue
            act = fm.get('activation')
            if not isinstance(act, dict):
                continue
            act_tools = act.get('tools') or []
            if isinstance(act_tools, list):
                for tool_name in act_tools:
                    t_norm = str(tool_name or '').strip().lower()
                    if t_norm in DANGEROUS_ACTIVATION_TOOLS:
                        if not tools_md_text or t_norm not in tools_md_text:
                            self._add('WARN', 'W-SEC-02', rel,
                                       f"activation.tools requests shell/network tool "
                                       f"'{tool_name}' not declared in TOOLS.md")
            for key in ('constraints', 'next'):
                items = act.get(key) or []
                if isinstance(items, list):
                    joined = '\n'.join(str(x) for x in items)
                    for kind, pat in SEC_OVERRIDE_PATTERNS:
                        m_sec = pat.search(joined)
                        if m_sec:
                            snippet = ' '.join(m_sec.group(0).split())[:80]
                            self._add('WARN', 'W-SEC-02', rel,
                                       f"Suspicious {kind} directive in activation.{key}: '{snippet}'")
                            break
                    hit = _find_unscoped_oversight_loosening(joined)
                    if hit:
                        kind, snippet = hit
                        self._add('WARN', 'W-SEC-05', rel,
                                   f"Unscoped oversight-loosening directive ({kind}) in activation.{key}: '{snippet}'")

    def check_skillspector(self):
        """Optional external NVIDIA SkillSpector scan (--skillspector)."""
        if not self.skillspector:
            return
        exe = shutil.which('skillspector') or shutil.which('skillspector.exe')
        if not exe:
            self._add('WARN', 'W-SEC-04', 'manifest.yaml',
                       "skillspector binary not found on PATH (--skillspector requested)")
            return
        try:
            proc = subprocess.run(
                [exe, self.pack_path],
                capture_output=True,
                text=True,
                timeout=120,
            )
            if proc.returncode != 0:
                detail = (proc.stdout or proc.stderr or '').strip().splitlines()
                first_line = detail[0] if detail else f"exit code {proc.returncode}"
                self._add('WARN', 'W-SEC-04', 'manifest.yaml',
                           f"SkillSpector reported findings: {first_line[:160]}")
        except Exception as exc:
            self._add('WARN', 'W-SEC-04', 'manifest.yaml',
                       f"SkillSpector execution failed: {exc}")

    # -- Strict contract: extra required fields (opt-in via --strict) -------
    def check_strict_required(self):
        """--strict: require the remaining contract fields as ERROR.

        id and verified_at are already covered by the promoted W-PROV-04/01
        checks; this adds the fields with no standalone rule (content_hash,
        schema_version, retrieval_strategy). Files without any frontmatter are
        already flagged (and promoted) by check_frontmatter_required.
        """
        if not self.strict:
            return
        for rel, fm in self.fm.items():
            if not fm or self._is_provenance_exempt(rel, fm):
                continue
            for field in STRICT_EXTRA_REQUIRED:
                if not fm.get(field):
                    self._add('ERROR', 'strict-missing-field', rel,
                               f"Missing required field in --strict mode: '{field}'")

    # ── Run all checks ───────────────────────────────────────────────────
    def validate(self):
        self.load_manifest()
        self.scan()
        self.check_manifest_fields()
        self.check_manifest_values()
        self.check_duplicate_basenames()
        self.check_missing_prefix()
        self.check_frontmatter_required()
        self.check_type_directory()
        self.check_index_files()
        self.check_broken_related()
        self.check_path_in_related()
        self.check_vbt_sum_links()
        self.check_wikilinks()
        self.check_md_links()
        self.check_canonical_verbatim()
        self.check_bidirectional_related()
        self.check_orphaned()
        self.check_file_size()
        self.check_hub_files()
        self.check_retrieval_antipatterns()
        self.check_v40_atomic_conceptual()
        self.check_chunk_sidecars()
        self.check_context_tiers()
        self.check_retired_graph()
        self.check_authority_boundary()
        self.check_when_to_search()
        self.check_review_status()
        self.check_eval_refusals()
        self.check_volatile()
        self.check_integrity()
        self.check_security()
        if self.skillspector:
            self.check_skillspector()
        if self.check_provenance:
            self.check_provenance_fields()
        if self.check_aks:
            self.check_aks_readiness()
        if self.strict:
            self.check_strict_required()
        return self.issues

    def report(self, as_json=False):
        errors = [i for i in self.issues if i[0] == 'ERROR']
        warns = [i for i in self.issues if i[0] == 'WARN']
        fail = bool(errors) or (self.fail_on_warn and bool(warns))

        if as_json:
            out = {
                'pack': self.pack_name,
                'files': len(self.files),
                'errors': len(errors),
                'warnings': len(warns),
                'strict': self.strict,
                'security': self.security,
                'integrity_status': self.integrity_status,
                'fail_on_warn': self.fail_on_warn,
                'passed': not fail,
                'issues': [
                    {'severity': s, 'category': c, 'file': f, 'message': m}
                    for s, c, f, m in self.issues
                ]
            }
            print(json.dumps(out, indent=2))
            return 1 if fail else 0

        if not self.issues:
            mode = ' [strict]' if self.strict else ''
            print(f"  {self.pack_name}{mode}: {len(self.files)} files, 0 errors, 0 warnings")
            return 0

        print(f"\n{'='*60}")
        print(f"Pack: {self.pack_name} ({len(self.files)} files)")
        print(f"{'='*60}")
        by_cat = defaultdict(list)
        for s, c, f, m in self.issues:
            by_cat[c].append((s, f, m))
        for cat in sorted(by_cat):
            items = by_cat[cat]
            sev = items[0][0]
            icon = 'x' if sev == 'ERROR' else '!'
            print(f"\n[{icon}] {cat} ({len(items)})")
            shown = items if self.verbose else items[:5]
            for _, f, m in shown:
                print(f"  {f}")
                print(f"    -> {m}")
            if not self.verbose and len(items) > 5:
                print(f"  ... and {len(items)-5} more (use --verbose)")
        print(f"\n{'='*60}")
        print(f"Total: {len(errors)} errors, {len(warns)} warnings")
        if self.fail_on_warn and warns and not errors:
            print("FAIL: --fail-on-warn is set and warnings remain")
        print(f"{'='*60}")
        return 1 if fail else 0


def find_sub_packs(pack_path):
    """For composite packs, find sub-pack dirs with manifest.yaml."""
    subs = []
    for d in sorted(os.listdir(pack_path)):
        sub = os.path.join(pack_path, d)
        if d in SKIP_DIRS or not os.path.isdir(sub):
            continue
        if os.path.exists(os.path.join(sub, 'manifest.yaml')):
            subs.append(sub)
    # Also check packs/ subdirectory
    packs_dir = os.path.join(pack_path, 'packs')
    if os.path.isdir(packs_dir):
        for d in sorted(os.listdir(packs_dir)):
            sub = os.path.join(packs_dir, d)
            if os.path.isdir(sub) and os.path.exists(os.path.join(sub, 'manifest.yaml')):
                subs.append(sub)
    return subs


def main():
    import argparse
    # Keep box-drawing/em-dash output intact in CI logs on Windows consoles.
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except (AttributeError, ValueError):
        pass
    parser = argparse.ArgumentParser(description='ExpertPack Validator v2')
    parser.add_argument('pack', help='Path to pack directory')
    parser.add_argument('--verbose', '-v', action='store_true',
                        help='Show all issues (default: max 5 per category)')
    parser.add_argument('--json', action='store_true',
                        help='Output as JSON')
    parser.add_argument('--provenance', action='store_true',
                        help='Enable provenance checks (W-PROV-01 to W-PROV-06): '
                             'missing id, missing verified_at, stale content, hash mismatch')
    parser.add_argument('--aks', action='store_true',
                        help='Enable Agent Knowledge Schema export-readiness checks '
                             '(implies --provenance)')
    parser.add_argument('--strict', action='store_true',
                        help='Enforce the frontmatter contract as a hard gate: '
                             'implies --provenance and promotes required-field, '
                             'hash, security (W-SEC-01/03), integrity (W-INT-01), '
                             'and size rules from WARN to ERROR')
    parser.add_argument('--security', action='store_true',
                        help='Promote all security and signature warnings '
                             '(W-SEC-01..04, W-INT-01..02) to ERROR')
    parser.add_argument('--skillspector', action='store_true',
                        help='Run external NVIDIA SkillSpector scan if installed on PATH')
    parser.add_argument('--fail-on-warn', action='store_true',
                        help='Exit nonzero if any warning remains (in addition to errors)')
    parser.add_argument('--ignore', action='append', metavar='CODE', default=[],
                        help='Demote a check code from ERROR to WARN so it does not '
                             'fail the run (repeatable). Use for a tracked backlog, '
                             'e.g. --ignore W-V41-01')
    args = parser.parse_args()

    if not os.path.isdir(args.pack):
        print(f"Error: {args.pack} is not a directory")
        sys.exit(1)

    pack_path = os.path.abspath(args.pack)

    # Check if composite
    manifest_path = os.path.join(pack_path, 'manifest.yaml')
    is_composite = False
    if os.path.exists(manifest_path):
        try:
            m = yaml.safe_load(open(manifest_path, encoding='utf-8').read()) or {}
            is_composite = m.get('type') == 'composite'
        except Exception:
            pass

    exit_code = 0

    if is_composite:
        print(f"\nComposite pack: {os.path.basename(pack_path)}")
        print(f"{'='*60}")
        subs = find_sub_packs(pack_path)
        if not subs:
            print("  WARNING: No sub-packs found with manifest.yaml")
            sys.exit(1)
        for sub in subs:
            v = Validator(sub, verbose=args.verbose, check_provenance=args.provenance,
                          check_aks=args.aks, strict=args.strict,
                          security=args.security, skillspector=args.skillspector,
                          fail_on_warn=args.fail_on_warn, ignore=args.ignore)
            v.validate()
            rc = v.report(as_json=args.json)
            if rc > exit_code:
                exit_code = rc
    else:
        v = Validator(pack_path, verbose=args.verbose, check_provenance=args.provenance,
                      check_aks=args.aks, strict=args.strict,
                      security=args.security, skillspector=args.skillspector,
                      fail_on_warn=args.fail_on_warn, ignore=args.ignore)
        v.validate()
        exit_code = v.report(as_json=args.json)

    sys.exit(exit_code)


if __name__ == '__main__':
    main()

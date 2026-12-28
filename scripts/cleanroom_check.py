#!/usr/bin/env python3
"""Repository-resident clean-room, asset, OG image, dist-HTML, and internal-link integrity gate.

Zero third-party dependencies (Python 3.9+ stdlib). Designed for both local verification
and GitHub Actions CI/Deploy gating. Never echoes matched secret/credential text in logs.
"""

from __future__ import annotations

import argparse
import json
import re
import struct
import sys
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1]

FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*(?:\n|$)", re.DOTALL)
ASSET_LINK_RE = re.compile(
    r"""(?:!\[[^\]]*\]\((/[^)\s#?]+)(?:[#?][^)\s]*)?(?:\s+"[^"]*")?\)|src=["'](/[^"'\s#?]+)["']|\]\((/(?:tools|og|diagrams)/[^)\s#?]+)(?:[#?][^)\s]*)?(?:\s+"[^"]*")?\))"""
)
POST_LINK_RE = re.compile(
    r"""(?:\]\(/posts/([a-zA-Z0-9_-]+)/?(?:[#?][^)\s]*)?(?:\s+"[^"]*")?\)|href=["']/posts/([a-zA-Z0-9_-]+)/?(?:[#?][^"']*)?["'])"""
)

# Generic public clean-room hygiene rules (zero sensitive literal names stored in public repo)
GLOBAL_RULES: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    (
        "local_home_path",
        re.compile(r"(?:/Users/[A-Za-z0-9._-]+|/home/[A-Za-z0-9._-]+|~/Projects/[A-Za-z0-9._/-]+|C:\\Users\\[A-Za-z0-9._-]+)"),
    ),
    (
        "private_network_ip",
        re.compile(
            r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}"
            r"|192\.168\.\d{1,3}\.\d{1,3}|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3})\b"
        ),
    ),
    (
        "credential_or_key",
        re.compile(r"(?:gh[pousr]_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY)"),
    ),
)

LOOPBACK_RULE = re.compile(r"\b(?:127\.0\.0\.1|localhost)\b", re.I)
# API-facing labs and pricing models must never serialize local loopback gateway endpoints
LOOPBACK_FORBID_PREFIXES = ("labs/blind-vote-lab/", "labs/llm-gate-lab/", "tools/tco-model/")


def _strip_yaml_scalar(raw: str) -> str:
    s = raw.strip()
    if not s:
        return ""
    if (s.startswith('"') and '"' in s[1:]) or (s.startswith("'") and "'" in s[1:]):
        q = s[0]
        end = s.find(q, 1)
        return s[1:end].strip()
    # Unquoted scalar: strip trailing inline `# comment`
    s = re.sub(r"\s+#.*$", "", s).strip()
    return s


def parse_frontmatter(text: str) -> Optional[Dict[str, str]]:
    m = FRONTMATTER_RE.match(text)
    if not m:
        return None
    meta: Dict[str, str] = {}
    for line in m.group(1).splitlines():
        if ":" not in line or line.startswith((" ", "\t", "-")):
            continue
        k, v = line.split(":", 1)
        k = k.strip().lower()
        val = _strip_yaml_scalar(v)
        if k and val:
            meta[k] = val
    return meta


def verify_png_dimensions(path: Path) -> Optional[Tuple[int, int]]:
    """Validate PNG signature, chunk CRCs, IHDR + non-empty IDAT + IEND structure, and return (w, h)."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if len(data) < 33 or data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    pos = 8
    dims: Optional[Tuple[int, int]] = None
    has_idat = False
    has_iend = False
    while pos + 12 <= len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        ctype = data[pos + 4 : pos + 8]
        chunk_end = pos + 8 + length
        crc_end = chunk_end + 4
        if crc_end > len(data):
            return None
        payload = data[pos + 8 : chunk_end]
        stored_crc = struct.unpack(">I", data[chunk_end:crc_end])[0]
        calc_crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        if stored_crc != calc_crc:
            return None
        if ctype == b"IHDR":
            if length != 13 or dims is not None:
                return None
            w, h = struct.unpack(">II", payload[:8])
            if w == 0 or h == 0:
                return None
            dims = (int(w), int(h))
        elif ctype == b"IDAT":
            if length > 0:
                has_idat = True
        elif ctype == b"IEND":
            if length != 0:
                return None
            has_iend = True
            pos = crc_end
            break
        pos = crc_end
    if dims is None or not has_idat or not has_iend or pos != len(data):
        return None
    return dims


def audit_dist_og_tags(dist_dir: Path, expected_site_prefix: str = "https://blog.tonyaeth.top/og/") -> List[str]:
    """Verify every rendered HTML page (except 404.html) carries absolute og:image & summary_large_image tags."""
    errors: List[str] = []
    if not dist_dir.is_dir():
        return [f"missing_dist_dir:{dist_dir}"]
    html_files = sorted(
        p for p in dist_dir.rglob("*.html")
        if p.name != "404.html" and "tools" not in p.relative_to(dist_dir).parts
    )
    if not html_files:
        return ["no_html_files_in_dist"]
    for hp in html_files:
        rel = str(hp.relative_to(dist_dir))
        txt = hp.read_text(encoding="utf-8", errors="replace")
        if f'property="og:image" content="{expected_site_prefix}' not in txt:
            errors.append(f"{rel}:missing_og_image")
        if 'name="twitter:card" content="summary_large_image"' not in txt:
            errors.append(f"{rel}:missing_twitter_large_card")
        if f'name="twitter:image" content="{expected_site_prefix}' not in txt:
            errors.append(f"{rel}:missing_twitter_image")
    return errors


def run_audit(repo_root: Path = REPO_ROOT, *, check_dist: bool = False) -> Dict[str, Any]:
    leaks: List[str] = []
    broken_assets: List[str] = []
    broken_post_links: List[str] = []
    og_errors: List[str] = []
    frontmatter_errors: List[str] = []
    bytecode_files: List[str] = []
    dist_errors: List[str] = []

    public_dir = repo_root / "public"
    posts_dir = repo_root / "src" / "content" / "posts"
    pages_dir = repo_root / "src" / "content" / "pages"

    # 1. Zero tracked or leftover Python bytecode in labs/tools/scripts
    for base_rel in ("labs", "tools", "scripts"):
        base = repo_root / base_rel
        if base.is_dir():
            for p in sorted(base.rglob("*")):
                if p.name == "__pycache__" or p.suffix == ".pyc":
                    bytecode_files.append(str(p.relative_to(repo_root)))

    # 2. Collect all nested post & page files; exclude draft: true from published slug index
    post_files = sorted(p for p in posts_dir.rglob("*") if p.is_file() and p.suffix in (".md", ".mdx")) if posts_dir.is_dir() else []
    page_files = sorted(p for p in pages_dir.rglob("*") if p.is_file() and p.suffix in (".md", ".mdx")) if pages_dir.is_dir() else []

    post_meta_map: Dict[Path, Optional[Dict[str, str]]] = {}
    valid_slugs: set[str] = set()
    for fp in post_files:
        fm = parse_frontmatter(fp.read_text(encoding="utf-8", errors="replace"))
        post_meta_map[fp] = fm
        is_draft = bool(fm and fm.get("draft", "").lower() == "true")
        if not is_draft:
            slug = str(fp.relative_to(posts_dir).with_suffix("")).replace("\\", "/")
            valid_slugs.add(slug)

    # 3. Validate default OG card (decodable 1200x630 PNG)
    default_og = public_dir / "og" / "default.png"
    if not default_og.is_file():
        og_errors.append("missing:/og/default.png")
    else:
        dims = verify_png_dimensions(default_og)
        if dims != (1200, 630):
            og_errors.append(f"invalid_og_png:/og/default.png({dims})")

    # 4. Validate frontmatter, OG images, internal asset links, and internal /posts/ links
    for fp in post_files + page_files:
        rel_p = str(fp.relative_to(repo_root))
        text = fp.read_text(encoding="utf-8", errors="replace")
        is_post = fp in post_meta_map
        fm = post_meta_map[fp] if is_post else parse_frontmatter(text)
        if is_post:
            if fm is None:
                frontmatter_errors.append(f"{rel_p}:missing_frontmatter")
            else:
                missing = [k for k in ("title", "published", "description") if not fm.get(k)]
                if missing:
                    frontmatter_errors.append(f"{rel_p}:missing({','.join(missing)})")
                og_rel = fm.get("ogimage")
                if og_rel:
                    if not og_rel.startswith("/") or og_rel.startswith("//"):
                        og_errors.append(f"{rel_p}:invalid_ogImage_path({og_rel})")
                    else:
                        og_target = public_dir / og_rel.lstrip("/")
                        if not og_target.is_file():
                            og_errors.append(f"{rel_p}:missing_ogImage({og_rel})")
                        else:
                            dims = verify_png_dimensions(og_target)
                            if dims != (1200, 630):
                                og_errors.append(f"{rel_p}:invalid_og_png({og_rel}={dims})")

        for m in ASSET_LINK_RE.finditer(text):
            rel = m.group(1) or m.group(2) or m.group(3) or ""
            if not rel or rel.startswith("//"):
                continue
            if rel.startswith(("/diagrams/", "/og/", "/icons/", "/fonts/", "/feeds/", "/images/", "/assets/", "/tools/")):
                target = public_dir / rel.lstrip("/")
                if not target.is_file():
                    broken_assets.append(f"{rel_p}->{rel}")

        for m in POST_LINK_RE.finditer(text):
            slug = m.group(1) or m.group(2) or ""
            if slug and slug not in valid_slugs:
                broken_post_links.append(f"{rel_p}->/posts/{slug}/")

    # 5. Clean-room text scan (recursive across content, diagrams, tools, labs, including .jsonl; NEVER echoes secrets)
    scan_targets: List[Path] = []
    for rel in ("src/content/posts", "src/content/pages", "public/diagrams", "public/tools"):
        d = repo_root / rel
        if d.is_dir():
            scan_targets.extend(sorted(p for p in d.rglob("*") if p.is_file() and p.suffix in (".md", ".mdx", ".svg", ".html")))
    for rel in ("labs", "tools"):
        d = repo_root / rel
        if d.is_dir():
            scan_targets.extend(
                sorted(
                    p for p in d.rglob("*")
                    if p.is_file()
                    and "__pycache__" not in p.parts
                    and p.suffix in (".py", ".md", ".json", ".jsonl", ".csv", ".svg", ".html", ".txt")
                )
            )
    for extra in ("src/config.ts", "README.md"):
        ep = repo_root / extra
        if ep.is_file():
            scan_targets.append(ep)

    for fp in scan_targets:
        rel_p = str(fp.relative_to(repo_root))
        lines = fp.read_text(encoding="utf-8", errors="replace").splitlines()
        for lineno, line in enumerate(lines, start=1):
            for rule_name, rx in GLOBAL_RULES:
                if rx.search(line):
                    # Report ONLY file:line:rule — NEVER echo raw matched secret/path into public CI logs
                    leaks.append(f"{rel_p}:{lineno}:{rule_name}")
            if rel_p.startswith(LOOPBACK_FORBID_PREFIXES) and LOOPBACK_RULE.search(line):
                leaks.append(f"{rel_p}:{lineno}:loopback_literal")

    if check_dist:
        dist_errors = audit_dist_og_tags(repo_root / "dist")

    problems = leaks + broken_assets + broken_post_links + og_errors + frontmatter_errors + bytecode_files + dist_errors
    return {
        "ok": len(problems) == 0,
        "post_count": len(valid_slugs),
        "scanned_files": len(scan_targets),
        "leaks": leaks,
        "broken_assets": broken_assets,
        "broken_post_links": broken_post_links,
        "og_errors": og_errors,
        "frontmatter_errors": frontmatter_errors,
        "bytecode_files": bytecode_files,
        "dist_errors": dist_errors,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Clean-room, OG card, asset, dist-HTML, and internal-link verifier")
    ap.add_argument("--repo", type=Path, default=REPO_ROOT)
    ap.add_argument("--check-dist", action="store_true", help="Also verify rendered dist/ HTML OG/Twitter tags")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = run_audit(args.repo, check_dist=args.check_dist)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        if res["ok"]:
            print(f"CLEANROOM_CI_PASS ({res['post_count']} published posts, {res['scanned_files']} files scanned, 0 problems)")
        else:
            print("CLEANROOM_CI_FAIL:")
            for key in ("leaks", "broken_assets", "broken_post_links", "og_errors", "frontmatter_errors", "bytecode_files", "dist_errors"):
                for item in res[key]:
                    print(f"  [{key}] {item}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

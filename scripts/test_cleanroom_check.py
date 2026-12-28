"""Offline unit tests for scripts/cleanroom_check.py."""

from __future__ import annotations

import json
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from cleanroom_check import run_audit, verify_png_dimensions


def _png_chunk(ctype: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)


def _make_valid_png(w: int, h: int) -> bytes:
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    # Minimal valid zlib-compressed payload (single dummy scanline sufficient for chunk/CRC validation)
    idat = zlib.compress(b"\x00\x00\x00\x00")
    return b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b"")


class TestCleanroomCheck(unittest.TestCase):
    def _seed_clean_repo(self, root: Path) -> None:
        (root / "src" / "content" / "posts").mkdir(parents=True)
        (root / "src" / "content" / "pages").mkdir(parents=True)
        (root / "public" / "og").mkdir(parents=True)
        (root / "public" / "diagrams").mkdir(parents=True)
        (root / "public" / "og" / "default.png").write_bytes(_make_valid_png(1200, 630))
        (root / "public" / "og" / "demo.png").write_bytes(_make_valid_png(1200, 630))
        (root / "public" / "diagrams" / "demo.svg").write_text("<svg/>", encoding="utf-8")
        (root / "src" / "content" / "posts" / "2026-12-28-demo.md").write_text(
            '---\ntitle: "Demo"\npublished: 2026-12-28\ndescription: "Clean demo"\nogImage: "/og/demo.png" # inline comment\n---\n\n'
            '![Chart](/diagrams/demo.svg)\n[Self](/posts/2026-12-28-demo/ "title")\n',
            encoding="utf-8",
        )

    def test_01_clean_repo_passes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self._seed_clean_repo(root)
            res = run_audit(root)
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["post_count"], 1)

    def test_02_rejects_protocol_relative_og_corrupt_png_and_draft_post_link(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self._seed_clean_repo(root)
            # Header-only truncated PNG must fail
            (root / "public" / "og" / "demo.png").write_bytes(b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", 1200, 630))
            # Draft post must NOT be linkable
            (root / "src" / "content" / "posts" / "2026-12-29-secret-draft.md").write_text(
                '---\ntitle: "Draft"\npublished: 2026-12-29\ndescription: "D"\ndraft: true\n---\n\nhi\n',
                encoding="utf-8",
            )
            (root / "src" / "content" / "posts" / "2026-12-28-demo.md").write_text(
                '---\ntitle: "Demo"\npublished: 2026-12-28\ndescription: "Bad"\nogImage: "//og/demo.png"\n---\n\n'
                '<a href="/posts/2026-12-29-secret-draft/">Draft</a>\n',
                encoding="utf-8",
            )
            res = run_audit(root)
            self.assertFalse(res["ok"])
            self.assertTrue(any("invalid_ogImage_path" in x for x in res["og_errors"]))
            self.assertTrue(any("2026-12-29-secret-draft" in x for x in res["broken_post_links"]))
            self.assertIsNone(verify_png_dimensions(root / "public" / "og" / "demo.png"))

    def test_03_detects_secrets_private_ips_jsonl_and_redacts_matches(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self._seed_clean_repo(root)
            (root / "labs" / "llm-gate-lab").mkdir(parents=True)
            fake_tok = "sk-" + "A" * 24
            (root / "labs" / "llm-gate-lab" / "cases.jsonl").write_text(
                json.dumps({"url": "http://localhost:8080", "ip": "10.0.1.5", "key": fake_tok}) + "\n",
                encoding="utf-8",
            )
            (root / "src" / "content" / "posts" / "2026-12-28-demo.md").write_text(
                '---\ntitle: "Demo"\npublished: 2026-12-28\ndescription: "Leak"\n---\n\n'
                'Linux path /home/devuser/proj and 172.16.0.9.\n',
                encoding="utf-8",
            )
            res = run_audit(root)
            self.assertFalse(res["ok"])
            dumped = json.dumps(res)
            self.assertNotIn(fake_tok, dumped)
            self.assertTrue(any("credential_or_key" in x for x in res["leaks"]))
            self.assertTrue(any("loopback_literal" in x for x in res["leaks"]))
            self.assertTrue(any("private_network_ip" in x for x in res["leaks"]))
            self.assertTrue(any("local_home_path" in x for x in res["leaks"]))

    def test_04_dist_og_tag_verification(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self._seed_clean_repo(root)
            (root / "dist").mkdir()
            (root / "dist" / "index.html").write_text(
                '<head><meta property="og:image" content="https://blog.tonyaeth.top/og/default.png">'
                '<meta name="twitter:card" content="summary_large_image">'
                '<meta name="twitter:image" content="https://blog.tonyaeth.top/og/default.png"></head>',
                encoding="utf-8",
            )
            self.assertTrue(run_audit(root, check_dist=True)["ok"])
            (root / "dist" / "index.html").write_text("<head></head>", encoding="utf-8")
            res_bad = run_audit(root, check_dist=True)
            self.assertFalse(res_bad["ok"])
            self.assertTrue(len(res_bad["dist_errors"]) >= 3)


if __name__ == "__main__":
    unittest.main()

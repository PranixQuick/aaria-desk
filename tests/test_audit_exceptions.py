"""The dependency audit (`make ci-deps`) passes over one advisory: AUDIT_IGNORE
in the Makefile. These tests keep the reason for that true and end the
exception when it can end.

GHSA-rr9w-vmjp-9cg9 (CVE-2026-137940): Pillow's ImageMath integer divide and
modulo crash on INT32_MIN and -1. When it was published (December 2026) no
fixed Pillow existed, so the pin could not move. Nothing in the brain uses
ImageMath, so it cannot be reached here.
"""

from __future__ import annotations

import ast
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PASSED_OVER = {"GHSA-rr9w-vmjp-9cg9"}
PILLOW_WITH_NO_FIX = "13.0.0"


def audit_ignore() -> set[str]:
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    lines = [line for line in makefile.splitlines() if line.startswith("AUDIT_IGNORE")]
    assert len(lines) == 1, "one AUDIT_IGNORE line in the Makefile"
    return set(re.findall(r"--ignore-vuln\s+(\S+)", lines[0]))


def uses_of_imagemath(path: Path) -> list[int]:
    """Lines that import or name PIL's ImageMath (strings and comments do not count)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    lines = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(a.name.endswith("ImageMath") for a in node.names):
            lines.append(node.lineno)
        elif isinstance(node, ast.ImportFrom) and (
            (node.module or "").endswith("ImageMath") or any(a.name == "ImageMath" for a in node.names)
        ):
            lines.append(node.lineno)
        elif isinstance(node, ast.Attribute) and node.attr == "ImageMath":
            lines.append(node.lineno)
        elif isinstance(node, ast.Name) and node.id == "ImageMath":
            lines.append(node.lineno)
    return sorted(set(lines))


def test_the_only_advisory_passed_over_is_the_pillow_imagemath_one():
    assert audit_ignore() == PASSED_OVER, (
        "a new entry needs its reason in the Makefile and a test here that keeps the reason true"
    )


def test_nothing_in_the_brain_or_its_scripts_uses_pillows_imagemath():
    files = sorted((ROOT / "src").rglob("*.py")) + sorted((ROOT / "scripts").rglob("*.py"))
    assert len(files) >= 80, f"scanned only {len(files)} files"
    found = {str(p.relative_to(ROOT)): n for p in files if (n := uses_of_imagemath(p))}
    assert found == {}, (
        f"ImageMath is used in {found}: GHSA-rr9w-vmjp-9cg9 can now be reached, "
        "so the audit may no longer pass over it (Makefile, AUDIT_IGNORE)"
    )


def test_the_check_sees_every_spelling(tmp_path):
    cases = {
        "from PIL import ImageMath\n": [1],
        "from PIL import Image, ImageMath as M\n": [1],
        "import PIL.ImageMath\n": [1],
        "from PIL.ImageMath import lambda_eval\n": [1],
        "import PIL\nx = PIL.ImageMath.lambda_eval\n": [2],
        'from PIL import Image\nnote = "ImageMath is not used"  # ImageMath\n': [],
    }
    for i, (code, want) in enumerate(cases.items()):
        p = tmp_path / f"c{i}.py"
        p.write_text(code)
        assert uses_of_imagemath(p) == want, code


def test_the_exception_ends_when_the_pillow_pin_moves():
    """A newer Pillow is the fix: when the pin moves, delete the AUDIT_IGNORE
    entry (and these tests) instead of carrying the exception along."""
    pins = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["dependencies"]
    pillow = [p for p in pins if p.lower().startswith("pillow==")]
    assert pillow == [f"pillow=={PILLOW_WITH_NO_FIX}"], (
        f"Pillow is now {pillow}: if that version fixes GHSA-rr9w-vmjp-9cg9, "
        "delete AUDIT_IGNORE's entry in the Makefile and this test file"
    )
    for lock in ("scripts/brain-lock.txt", "scripts/brain-lock-windows.txt"):
        text = (ROOT / lock).read_text(encoding="utf-8")
        assert re.findall(r"(?m)^pillow==(\S+)", text) == [PILLOW_WITH_NO_FIX], lock

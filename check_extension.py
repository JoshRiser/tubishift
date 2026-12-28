"""
check_extension.py — checks that the Chrome extension is complete and parses

    python check_extension.py

Needs Node.js for the syntax check. It finds broken files, not broken behaviour:
whether auto-advance works on tubitv.com has to be tested in the browser.
"""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

EXT_DIR = Path(__file__).resolve().parent / "tubishift-extension"

# Parses a file the way Chrome loads these scripts, as a classic script.
# "node --check" is more lenient: it accepts import and a top-level return.
PARSE_JS = (
    "const fs = require('fs'), vm = require('vm'), f = process.argv[1];"
    "new vm.Script(fs.readFileSync(f, 'utf8'), { filename: f });"
)


def strings_in(value):
    """Yield every string inside a nested JSON value."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, (dict, list)):
        for item in value.values() if isinstance(value, dict) else value:
            yield from strings_in(item)


def referenced_files(manifest: dict) -> set[str]:
    """Return every file the manifest names under any key, plus the scripts its pages load."""
    # URLs, match patterns and globs contain ":" or "*", so they do not match
    is_file_name = re.compile(r"[^:*]+\.(html|js|css|png|jpg|svg|json)")
    files = {s.lstrip("/") for s in strings_in(manifest) if is_file_name.fullmatch(s)}
    for page in [f for f in files if f.endswith(".html") and (EXT_DIR / f).is_file()]:
        html = (EXT_DIR / page).read_text(encoding="utf-8", errors="replace")
        files.update(re.findall(r"""<script[^>]+src=["']([^"':]+)["']""", html))
    return files


def check_script(node: str, path: Path) -> str | None:
    try:
        path.read_text(encoding="utf-8")
    except UnicodeDecodeError as e:
        return f"{path.name}: not saved as UTF-8, so Chrome refuses to load it ({e.reason})"
    result = subprocess.run(
        [node, "-e", PARSE_JS, str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if result.returncode != 0:
        return f"{path.name}: does not parse\n{result.stderr.strip()}"
    return None


def find_problems(node: str) -> list[str]:
    try:
        # Chrome accepts a byte order mark here, but json.loads does not
        manifest = json.loads((EXT_DIR / "manifest.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        return [f"manifest.json: {e}"]

    problems = [f"manifest.json: {key} is missing" for key in ("name", "version") if not manifest.get(key)]
    if manifest.get("manifest_version") != 3:
        problems.append("manifest.json: manifest_version must be 3")
    for name in sorted(referenced_files(manifest)):
        path = EXT_DIR / name
        if not path.is_file() or path.stat().st_size == 0:
            problems.append(f"{name}: used by the extension but missing or empty")
    problems += filter(None, (check_script(node, p) for p in sorted(EXT_DIR.rglob("*.js"))))
    return problems


def main() -> int:
    # Redirected output on Windows is usually cp1252, which cannot print every character
    sys.stdout.reconfigure(errors="backslashreplace")

    node = shutil.which("node")
    if node is None:
        print("Extension check failed: Node.js is not installed")
        return 1

    problems = find_problems(node)
    for problem in problems:
        print(problem)
    if problems:
        print(f"\nExtension check failed: {len(problems)} problem(s)")
        return 1
    print("Extension check passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())

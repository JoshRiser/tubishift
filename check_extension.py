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


def referenced_files(manifest: dict) -> set[str]:
    """Return every file the manifest lists, plus the scripts its popup loads."""
    files = set(manifest.get("icons", {}).values())
    files.add(manifest.get("background", {}).get("service_worker"))
    for script in manifest.get("content_scripts", []):
        files.update(script.get("js", []) + script.get("css", []))

    popup = manifest.get("action", {}).get("default_popup")
    files.add(popup)
    if popup and (EXT_DIR / popup).is_file():
        html = (EXT_DIR / popup).read_text(encoding="utf-8")
        files.update(re.findall(r'<script[^>]+src="([^":]+)"', html))

    files.discard(None)
    return files


def find_problems(node: str) -> list[str]:
    try:
        manifest = json.loads((EXT_DIR / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return [f"manifest.json: {e}"]

    problems = [
        f"{name}: listed in the extension but does not exist"
        for name in sorted(referenced_files(manifest)) if not (EXT_DIR / name).is_file()
    ]
    for path in sorted(EXT_DIR.rglob("*.js")):
        result = subprocess.run(
            [node, "-e", PARSE_JS, str(path)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if result.returncode != 0:
            problems.append(f"{path.name}: does not parse\n{result.stderr.strip()}")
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

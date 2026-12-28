# TubiShift

See README.md for architecture, API routes and how the extension works.

## Building

- `python build.py` creates `dist/TubiShift.exe`. It only works on Windows, because
  PyInstaller cannot cross-compile. On Linux or macOS it ends with a failure.
- The extension has no build step. `python check_extension.py` works on any OS with Node.js and
  checks the manifest, the files it lists, and the syntax of every script.
- `.github/workflows/build.yml` runs on a Windows runner for every branch push. It checks the
  extension, runs `pytest` and `build.py`, runs `smoke_test.py` against the exe, and uploads the exe and the
  extension as separate artifacts.

## Before calling a feature done

1. Run `python -m pytest`. Add tests to `test_server.py` for changes to `server.py` or
   `tubi_scraper.py`.
2. Push the branch.
3. Wait for the Build run of the pushed commit and confirm that it passed:
   `gh api "repos/JoshRiser/tubishift/actions/runs?head_sha=$(git rev-parse HEAD)" --jq '.workflow_runs[] | {status, conclusion, html_url}'`
4. If it failed, fix the cause. Do not weaken the tests, `build.py`, `smoke_test.py` or
   `check_extension.py` to get a pass.

A passing build proves that the app is packaged correctly, starts, and serves the dashboard
and the extension. The tests cover the API, queue logic and scraper with fake Tubi responses. Nothing
tests the dashboard's JavaScript or the extension's behaviour on tubitv.com, so check those in a browser.

## When adding things

- New Python dependency: add it to `requirements.txt`, regenerate `requirements-build.txt`
  with the command in `requirements-build.in`, and add the module to `REQUIRED_MODULES` in
  `build.py`.
- New files that the app reads at runtime must be under `static/` or `tubishift-extension/`,
  or have their own `--add-data` entry in `build.py`.

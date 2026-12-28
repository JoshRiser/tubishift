> [!Note]
> 90% of the code in this repo was written by AI. If you don't like that, don't download it.

# TubiShift

A custom TV channel builder for [Tubi](https://tubitv.com). Add shows to your personal channel, generate a randomized episode queue, and watch on Tubi with automatic episode-to-episode advancement.

```
tubishift/
├── server.py
├── tubi_scraper.py
├── tray.py
├── build.py
├── test_server.py
├── smoke_test.py
├── check_extension.py
├── requirements.txt
├── requirements-build.in
├── requirements-build.txt
├── static/
│   └── index.html
└── tubishift-extension/
    ├── manifest.json
    ├── navigate.js
    ├── player.js
    ├── background.js
    ├── popup.html
    └── popup.js
```

---

## How It Works

1. **Search** Tubi's library and add TV series to your channel
2. **Launch Channel** builds a randomized episode queue — episodes from each show are interleaved so shows rotate (e.g. S1E3 of show A → S2E7 of show B → S3E2 of show C → ...)
3. The **Now Playing** tab shows the current episode with a direct link to open it on Tubi
4. Clicking **Open on Tubi** launches the episode in a new tab and automatically enables auto-advance for that session
5. The **Chrome extension** advances to the next episode in your queue when the current one ends, and disables itself if you navigate away from the episode. If you pick another episode in the dashboard while one is playing, it comes next
6. Your queue position is saved to the database — close and reopen the app and it resumes exactly where you left off
7. Adding a show or changing the episodes-per-show number reshuffles only the episodes still to come. Removing a show takes its episodes out of the queue

---

## Running from Source

### Prerequisites

- Python 3.10+
- Google Chrome (for the extension)

### 1. Install Python dependencies

```bash
cd tubishift
pip install -r requirements.txt
```

### 2. Start the server

```bash
python server.py
```

Then open **http://localhost:5000** in your browser.

> The server stores `tubishift.db` and `cookies.txt` next to `server.py` when running from source.

### 3. Install the Chrome extension

From the **Get Extension** button in the app header, or manually:

1. Open Chrome and go to `chrome://extensions`
2. Enable **Developer mode** (toggle in the top-right)
3. Click **Load unpacked** and select the `tubishift-extension/` folder
4. The 📺 TubiShift icon will appear in your toolbar

---

## Authentication

No setup is needed. The app gets a guest token from Tubi by itself, the way tubitv.com does for a visitor who isn't logged in, and renews it when it expires after 24 hours.

This isn't an official API, so Tubi can change it. If Tubi refuses the guest token, the app asks for a cookie from your browser as a backup:

1. Go to [tubitv.com](https://tubitv.com) in Chrome and log in (or browse as guest)
2. Press `F12` → **Application** tab → **Cookies** → `https://tubitv.com`
3. Find the cookie named `at`, double-click its **Value** column to select it
4. Paste it into the cookie field in the app

Cookies are saved to `cookies.txt` (in `%APPDATA%\TubiShift\` when running as `.exe`, or next to `server.py` in dev). A guest cookie lasts about 24 hours. When it expires, the app asks for a new one.

---

## Building the Windows .exe

The app can be packaged into a single `TubiShift.exe` that users can run without installing Python.

On Windows (PyInstaller can't build a Windows `.exe` from another OS), with Python 3.13:

```bash
cd tubishift
pip install -r requirements-build.txt
python build.py
```

Output: `tubishift/dist/TubiShift.exe`

To check that the result starts and serves the app, quit TubiShift if it's running, then:

```bash
python smoke_test.py dist/TubiShift.exe
```

To run the offline tests for the server and scraper:

```bash
python -m pytest
```

The extension has no build step. To check it for missing files and syntax errors (needs Node.js):

```bash
python check_extension.py
```

**Automated builds:** every branch push runs these scripts on GitHub Actions (`.github/workflows/build.yml`). Open the run on the repo's **Actions** tab to download the results. Artifacts are kept for 14 days and need a GitHub login.

| Artifact | Contents |
|----------|----------|
| `TubiShift-<commit>` | `TubiShift.exe`, with the extension bundled inside |
| `tubishift-extension-<commit>` | The extension on its own. Extract it, then use **Load unpacked** on `chrome://extensions` |

**What the build does:**

- Bundles the Flask server, scraper, and all dependencies into one file via PyInstaller
- Embeds the `static/` web UI folder as a resource
- Embeds the `tubishift-extension/` folder so the in-app download button works
- Produces a windowed app (no console) with a system tray icon with a Launch at Login option

**User data when running as .exe:**

| File | Location |
|------|----------|
| `tubishift.db` | `%APPDATA%\TubiShift\tubishift.db` |
| `cookies.txt` | `%APPDATA%\TubiShift\cookies.txt` |

These persist across updates — replacing `TubiShift.exe` with a new build won't lose the user's channel or queue.

**Distributing:**

Ship `TubiShift.exe` as a standalone file. The extension is bundled inside and downloadable via the **Get Extension** button in the UI. Users do not need Python installed.

---

## Project Structure

### Server (`server.py`)

Flask app running on `localhost:5000`. Handles:

| Route | Method | Purpose |
|-------|--------|---------|
| `/api/channel` | GET | List all shows in the channel |
| `/api/channel/add` | POST | Add a show (fetches all episodes) |
| `/api/channel/remove/<id>` | DELETE | Remove a show |
| `/api/channel/clear` | DELETE | Remove all shows and reset queue |
| `/api/channel/queue` | GET | Load or build the episode queue |
| `/api/channel/queue/reset` | POST | Discard saved queue (next launch builds fresh) |
| `/api/channel/queue/position` | POST | Move to an episode picked in the dashboard |
| `/api/channel/advance` | POST | Move the queue to the episode to play next, return its URL |
| `/api/channel/extension/status` | GET | Current queue position and active state |
| `/api/channel/extension/active` | POST | Toggle auto-advance on/off |
| `/api/channel/extension/get_credits_secs` | POST | Credits timestamp for current video |
| `/api/auth/status` | GET | `authenticated` is false after Tubi refuses both the guest token and the cookie |
| `/api/auth/cookies` | POST | Save a backup cookie |
| `/api/extension/download` | GET | Download the extension as a `.zip` |

In a browser, only the dashboard and the extension can call the API. Requests from other websites get a 403.

### Scraper (`tubi_scraper.py`)

Talks to Tubi's production CDN APIs:

- **Search:** `https://search.production-public.tubi.io/api/v2/search`
- **Episodes:** `https://content-cdn.production-public.tubi.io/api/v2/content`

Both need a Bearer token: a guest token from `https://account.production-public.tubi.io`, or the `at` cookie as a backup. Can also be used as a CLI tool:

```bash
# Search
python tubi_scraper.py search "Futurama"

# Fetch all episodes for a series
python tubi_scraper.py episodes 300001234

# Save episodes to JSON
python tubi_scraper.py episodes 300001234 --out futurama.json

# Auto-extract cookies from your browser (requires browser-cookie3)
python tubi_scraper.py --get-cookies
```

### Tray app (`tray.py`)

Entry point for the `.exe`. Starts Flask in a daemon thread, patches all file paths to AppData, then runs a `pystray` system tray icon. Menu items: Open TubiShift, Launch at Login (checkable toggle), and Quit. Falls back gracefully if `pystray` isn't available.

When registered via Launch at Login, the exe is launched with `--silent` so the browser doesn't open automatically on startup.

### Database (`tubishift.db`)

SQLite with WAL mode. Three tables:

| Table | Contents |
|-------|----------|
| `shows` | Series added to the channel (id, title, poster) |
| `episodes` | All episodes for each show (title, season, episode, duration, credits timestamp, Tubi URL) |
| `queue_state` | Singleton row — the current queue JSON, position, and episodes-per-show setting |

### Chrome Extension (`tubishift-extension/`)

| File | Purpose |
|------|---------|
| `manifest.json` | MV3 manifest — permissions for tubitv.com and localhost:5000 |
| `navigate.js` | Runs at `document_idle` on all tubitv.com pages — detects launch from the TubiShift dashboard via `?tubishift=1`, reports page loads to `background.js`, and relays navigation events from `background.js` to `player.js` via CustomEvents |
| `player.js` | Runs at `document_idle` on all tubitv.com pages — on episode pages it watches `currentTime`, advances to the next queued episode at the stored credits timestamp, suppresses Tubi's autoplay overlay via CSS, and shows advance/end/re-enable banners |
| `background.js` | Service worker — proxies API requests from content scripts to the local server, tracks the active Tubi tab, and turns auto-advance off when that tab leaves its queue episode, whether in-page (`chrome.webNavigation.onHistoryStateUpdated`) or with a full page load |
| `popup.html/js` | Toolbar popup showing live queue status (polls every second) and an on/off toggle |
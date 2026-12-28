"""Offline tests for server.py and tubi_scraper.py. Run with: python -m pytest"""

import pytest
import requests

import server
import tubi_scraper

SITE = {"base_url": "http://localhost:5000"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(tubi_scraper, "COOKIES_FILE", tmp_path / "cookies.txt")
    monkeypatch.setattr(server, "_ext", {"active": False, "queue": [], "index": 0})
    tubi_scraper.SESSION.cookies.clear()
    tubi_scraper.SESSION.cookies.update({"at": "token"})
    server.init_db()
    yield server.app.test_client()
    tubi_scraper.SESSION.cookies.clear()


def tubi_answers(monkeypatch, series_id=1, episodes=3, status=200, extra=()):
    """Make Tubi's content API return a one-season series."""
    children = [
        {"type": "v", "id": int(series_id) * 100 + i, "title": f"Ep {i}", "episode_number": i,
         "credit_cuepoints": {"postlude": 1000 + i}}
        for i in range(episodes)
    ]
    resp = requests.Response()
    resp.status_code = status
    resp.json = lambda **_: {"type": "s", "children": [{"type": "a", "id": "1", "children": children + list(extra)}]}
    monkeypatch.setattr(tubi_scraper.requests, "get", lambda *a, **k: resp)


def add(client, monkeypatch, series_id, **tubi):
    tubi_answers(monkeypatch, series_id, **tubi)
    return client.post("/api/channel/add", json={"id": series_id, "title": f"Show {series_id}"}, **SITE)


def get_queue(client, query=""):
    return client.get(f"/api/channel/queue{query}", **SITE).json


def ids(queue):
    return [ep["content_id"] for ep in queue]


def play(client, content_id):
    return client.post("/api/channel/queue/position", json={"content_id": content_id}, **SITE)


# ─── ADDING SHOWS ─────────────────────────────────────────────────────────────

def test_episode_without_credits_time_is_still_added(client, monkeypatch):
    extra = [{"type": "v", "id": 8}, {"type": "v", "id": 9, "credit_cuepoints": None}]
    assert add(client, monkeypatch, 1, extra=extra).json["episode_count"] == 5
    credits = {ep["content_id"]: ep["credits_secs"] for ep in get_queue(client)["queue"]}
    assert credits["100"] == 1000 and credits["8"] is None and credits["9"] is None


@pytest.mark.parametrize("tubi, message", [
    ({"status": 401}, "cookie"),
    ({"status": 500}, "500"),
    ({"episodes": 0}, "no episodes"),
])
def test_failed_fetch_does_not_add_the_show(client, monkeypatch, tubi, message):
    resp = add(client, monkeypatch, 1, **tubi)
    assert resp.status_code == 502 and message in resp.json["error"]
    assert client.get("/api/channel", **SITE).json == {}
    assert add(client, monkeypatch, 1).json["status"] == "added"


def test_no_connection_and_no_cookie_are_reported(client, monkeypatch):
    def offline(*a, **k):
        raise requests.ConnectionError("offline")
    monkeypatch.setattr(tubi_scraper.requests, "get", offline)
    assert "reach Tubi" in client.post("/api/channel/add", json={"id": 1}, **SITE).json["error"]
    tubi_scraper.SESSION.cookies.clear()
    assert "cookie" in client.post("/api/channel/add", json={"id": 1}, **SITE).json["error"]


def test_show_stuck_at_zero_episodes_can_be_added_again(client, monkeypatch):
    server.db_add_show("1", "Stuck", "", [])
    assert add(client, monkeypatch, 1).json == {"status": "added", "id": "1", "episode_count": 3}
    assert add(client, monkeypatch, 1).json["status"] == "already_added"


# ─── QUEUE ────────────────────────────────────────────────────────────────────

def test_loading_the_queue_never_changes_auto_advance(client, monkeypatch):
    add(client, monkeypatch, 1)
    for query in ("", "", "?rebuild=true"):    # fresh, resumed, rebuilt
        get_queue(client, query)
        assert client.get("/api/channel/extension/status", **SITE).json["active"] is False


def test_added_show_is_mixed_into_upcoming_episodes_only(client, monkeypatch):
    add(client, monkeypatch, 1, episodes=6)
    before = ids(get_queue(client, "?eps_per_show=1")["queue"])
    play(client, before[2])
    add(client, monkeypatch, 2, episodes=3)

    after = get_queue(client)
    assert after["position"] == 2 and ids(after["queue"])[:3] == before[:3]
    assert sorted(ids(after["queue"])) == sorted(before + ["200", "201", "202"])
    assert [ep["show_id"] for ep in after["queue"][3:]] in (["1", "2"] * 3, ["2", "1"] * 3)


@pytest.mark.parametrize("current_show", ["1", "2"])
def test_removed_show_leaves_the_queue_and_position_follows(client, monkeypatch, current_show):
    add(client, monkeypatch, 1)
    add(client, monkeypatch, 2)
    queue = get_queue(client, "?eps_per_show=1")["queue"]
    index = next(i for i in (2, 3) if queue[i]["show_id"] == current_show)
    play(client, queue[index]["content_id"])
    client.delete("/api/channel/remove/1", **SITE)

    after = get_queue(client)
    assert ids(after["queue"]) == ids(ep for ep in queue if ep["show_id"] == "2")
    # The current episode, or the next one left if the current one was removed
    expected = next(ep for ep in queue[index:] if ep["show_id"] == "2")
    assert after["queue"][after["position"]]["content_id"] == expected["content_id"]
    assert client.get("/api/channel/extension/status", **SITE).json["current"]["content_id"] == expected["content_id"]


def test_removing_the_last_show_empties_the_queue(client, monkeypatch):
    add(client, monkeypatch, 1)
    play(client, get_queue(client)["queue"][2]["content_id"])
    client.delete("/api/channel/remove/1", **SITE)
    assert get_queue(client)["queue"] == []
    assert client.get("/api/channel/extension/status", **SITE).json["current"] is None


def test_new_eps_per_show_regroups_upcoming_and_keeps_position(client, monkeypatch):
    add(client, monkeypatch, 1, episodes=5)
    add(client, monkeypatch, 2, episodes=5)
    before = ids(get_queue(client, "?eps_per_show=1")["queue"])
    play(client, before[1])

    after = get_queue(client, "?eps_per_show=2")
    assert (after["position"], after["eps_per_show"], after["resumed"]) == (1, 2, True)
    assert ids(after["queue"])[:2] == before[:2] and sorted(ids(after["queue"])) == sorted(before)
    shows = [ep["show_id"] for ep in after["queue"][2:]]
    assert shows[0] == shows[1] != shows[2] == shows[3]
    assert get_queue(client) == after    # saved, and unchanged by a plain reload


def test_picked_episode_is_saved_and_advance_continues_from_it(client, monkeypatch):
    add(client, monkeypatch, 1, episodes=5)
    queue = ids(get_queue(client)["queue"])
    assert play(client, queue[2]).json["position"] == 2
    assert get_queue(client)["position"] == 2
    client.post("/api/channel/extension/active", json={"active": True}, **SITE)
    assert client.post("/api/channel/advance", json={}, **SITE).json["next_url"].endswith(queue[3])
    assert play(client, "999").status_code == 404 and get_queue(client)["position"] == 3


# ─── WHO MAY CALL THE API ─────────────────────────────────────────────────────

@pytest.mark.parametrize("url, headers, allowed", [
    ("http://localhost:5000", {}, True),                                  # curl
    ("http://localhost:5000", {"Sec-Fetch-Site": "same-origin"}, True),   # dashboard
    ("http://127.0.0.1:5000", {"Sec-Fetch-Site": "same-origin"}, True),
    ("http://localhost:5000", {"Sec-Fetch-Site": "none"}, True),          # extension
    ("http://localhost:5000", {"Sec-Fetch-Site": "cross-site"}, False),   # another website
    ("http://localhost:5000", {"Sec-Fetch-Site": "same-site"}, False),    # another localhost port
    ("http://evil.example:5000", {"Sec-Fetch-Site": "same-origin"}, False),    # DNS rebinding
])
def test_only_the_dashboard_and_extension_may_call_the_api(client, url, headers, allowed):
    resp = client.post("/api/channel/queue/reset", base_url=url, headers=headers)
    assert resp.status_code == (200 if allowed else 403)
    assert "Access-Control-Allow-Origin" not in resp.headers

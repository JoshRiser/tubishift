"""Offline tests for server.py and tubi_scraper.py. Run with: python -m pytest"""

import base64
import hashlib
from json import loads as parse_json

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
    monkeypatch.setitem(tubi_scraper.AUTH, "expires", 0)
    monkeypatch.setitem(tubi_scraper.AUTH, "ok", True)
    tubi_scraper.SESSION.cookies.clear()
    guest_login(monkeypatch)
    server.init_db()
    yield server.app.test_client()
    tubi_scraper.SESSION.cookies.clear()


def answer(status=200, data=None):
    resp = requests.Response()
    resp.status_code = status
    resp.json = lambda **_: data
    return resp


def guest_login(monkeypatch, status=200, token_reply=None):
    """Make Tubi's account API issue the tokens guest-1, guest-2... Returns the token requests it gets."""
    challenges, token_requests = [], []

    def post(url, json=None, data=None, params=None, **k):
        if url.endswith("/signing_key"):
            challenges.append(json["challenge"])
            return answer(status, {"id": "key-1", "key": base64.b64encode(b"secret").decode()})
        token_requests.append((data, params))
        verifier = parse_json(data)["verifier"]
        assert challenges[-1] == base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode()
        return answer(200, token_reply or {"access_token": f"guest-{len(token_requests)}", "expires_in": 86400})
    monkeypatch.setattr(tubi_scraper.requests, "post", post)
    return token_requests


def tubi_accepts(monkeypatch, *tokens, refusal=401):
    """Make Tubi's search API accept only these tokens. Returns the tokens it is sent."""
    sent = []

    def get(url, headers=None, **k):
        sent.append(headers["Authorization"].split("Bearer ")[1])
        show = {"id": 1, "type": "s", "title": "Show 1"}
        return answer(200, {"contents": {"01": show}}) if sent[-1] in tokens else answer(refusal)
    monkeypatch.setattr(tubi_scraper.requests, "get", get)
    return sent


def tubi_answers(monkeypatch, series_id=1, episodes=3, status=200, extra=()):
    """Make Tubi's content API return a one-season series."""
    children = [
        {"type": "v", "id": int(series_id) * 100 + i, "title": f"Ep {i}", "episode_number": i,
         "credit_cuepoints": {"postlude": 1000 + i}}
        for i in range(episodes)
    ]
    resp = answer(status, {"type": "s", "children": [{"type": "a", "id": "1", "children": children + list(extra)}]})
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


# ─── TUBI ACCESS ──────────────────────────────────────────────────────────────

def search(client):
    return client.get("/api/search?q=show", **SITE)


def test_guest_token_needs_no_cookie_and_is_reused_until_it_expires(client, monkeypatch):
    token_requests = guest_login(monkeypatch)
    sent = tubi_accepts(monkeypatch, "guest-1", "guest-2")
    now = tubi_scraper.time.time()
    monkeypatch.setattr(tubi_scraper.time, "time", lambda: now)
    assert search(client).json[0]["title"] == "Show 1"
    now += 86400 - 301
    search(client)
    now += 2
    search(client)
    assert sent == ["guest-1", "guest-1", "guest-2"] and len(token_requests) == 2


def test_token_request_is_signed_the_way_tubi_expects(client, monkeypatch):
    """The expected signature comes from code whose requests the real Tubi accepted on 2026-12-28."""
    token_requests = guest_login(monkeypatch)
    tubi_accepts(monkeypatch, "guest-1")
    monkeypatch.setattr(tubi_scraper.os, "urandom", bytes)
    monkeypatch.setattr(tubi_scraper.uuid, "uuid4", lambda: "device-1")
    monkeypatch.setattr(tubi_scraper.time, "gmtime", lambda: (2026, 12, 28, 1, 2, 3, 0, 362, 0))
    search(client)
    body, params = token_requests[0]
    assert parse_json(body) == {"device_id": "device-1", "platform": "web", "id": "key-1", "verifier": "0" * 32}
    assert params["X-Tubi-Date"] == "20261228T010203Z"
    assert params["X-Tubi-Signature"] == "5479c25b087dd575cb54bab0a810b8388a17bccfbddb3e644849b938fcd35e4d"


@pytest.mark.parametrize("login", [
    {"status": 403},
    {"token_reply": {"message": "changed"}},
    {},    # a token is issued, but the search API refuses it
])
def test_pasted_cookie_is_the_backup(client, monkeypatch, login):
    guest_login(monkeypatch, **login)
    sent = tubi_accepts(monkeypatch, "pasted", refusal=403)
    resp = search(client)
    assert resp.status_code == 502 and "cookie" in resp.json["error"]
    assert client.get("/api/auth/status", **SITE).json["authenticated"] is False

    assert client.post("/api/auth/cookies", json={"cookies": "at=eyJ\u2026"}, **SITE).status_code == 400
    client.post("/api/auth/cookies", json={"cookies": "at=pasted"}, **SITE)
    assert client.get("/api/auth/status", **SITE).json["authenticated"] is True
    sent.clear()
    assert search(client).json[0]["title"] == "Show 1"
    assert sent == (["pasted"] if login else ["guest-2", "pasted"])

    tubi_accepts(monkeypatch)    # the pasted cookie expires too
    assert search(client).status_code == 502
    assert client.get("/api/auth/status", **SITE).json["authenticated"] is False


def test_refused_guest_token_is_replaced_on_the_next_request(client, monkeypatch):
    sent = tubi_accepts(monkeypatch, "guest-2")
    assert search(client).status_code == 502
    assert search(client).status_code == 200 and sent == ["guest-1", "guest-2"]
    assert client.get("/api/auth/status", **SITE).json["authenticated"] is True


@pytest.mark.parametrize("cookies", [{}, {"at": "expired"}])
@pytest.mark.parametrize("host", ["account", "search"])
@pytest.mark.parametrize("failure, message", [
    (503, "503"), (429, "429"),
    (requests.ConnectionError(), "reach Tubi"), (requests.Timeout(), "reach Tubi"),
    (requests.exceptions.ChunkedEncodingError(), "reach Tubi"),
])
def test_outage_is_reported_and_does_not_ask_for_a_cookie(client, monkeypatch, cookies, host, failure, message):
    def fail(*a, **k):
        if isinstance(failure, int):
            return answer(failure)
        raise failure
    if host == "account":
        tubi_accepts(monkeypatch)
        monkeypatch.setattr(tubi_scraper.requests, "post", fail)
    else:
        refuse = answer(401)
        monkeypatch.setattr(tubi_scraper.requests, "get", lambda url, headers, **k:
                            refuse if "expired" in headers["Authorization"] else fail())
    tubi_scraper.SESSION.cookies.update(cookies)
    resp = search(client)
    assert resp.status_code == 502 and message in resp.json["error"]
    assert client.get("/api/auth/status", **SITE).json["authenticated"] is True


def test_reply_that_is_not_json_is_reported(client, monkeypatch):
    page = requests.Response()
    page.status_code, page._content = 200, b"<html>"
    monkeypatch.setattr(tubi_scraper.requests, "get", lambda *a, **k: page)
    assert "unexpected reply" in search(client).json["error"]


def advance(client, video_id):
    """What the extension does when video_id reaches its credits. Returns the next episode's id."""
    client.post("/api/channel/extension/active", json={"active": True}, **SITE)
    data = client.post("/api/channel/advance", json={"current_video_id": video_id}, **SITE).json
    return data["next_url"].rsplit("/", 1)[1] if data["status"] == "ok" else None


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
    assert advance(client, queue[2]) == queue[3]
    assert play(client, "999").status_code == 404 and get_queue(client)["position"] == 3


def test_episode_picked_while_another_one_plays_comes_next(client, monkeypatch):
    add(client, monkeypatch, 1, episodes=6)
    queue = ids(get_queue(client)["queue"])
    for picked in (4, 0, 5):                             # forwards, backwards, the last one
        play(client, queue[picked])
        assert advance(client, queue[2]) == queue[picked]
        assert get_queue(client)["position"] == picked
    assert advance(client, queue[5]) is None             # the last one was watched: queue ended


@pytest.mark.parametrize("video_id", ["999", None])     # not in the queue, not on an episode page
def test_unknown_video_advances_the_queue_instead_of_repeating_it(client, monkeypatch, video_id):
    add(client, monkeypatch, 1)
    queue = ids(get_queue(client)["queue"])
    assert [advance(client, video_id), advance(client, video_id)] == queue[1:3]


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

#!/usr/bin/env python3
"""Self-check for omagoocal. Runs offline: D-Bus and the Google API are stubbed.

    python3 test_backend.py
"""
import importlib.machinery, importlib.util, json, os, tempfile

spec = importlib.util.spec_from_loader(
    "gcal", importlib.machinery.SourceFileLoader(
        "gcal", os.path.join(os.path.dirname(os.path.abspath(__file__)), "omagoocal")))
gcal = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gcal)

gcal.STATE = tempfile.mkdtemp()          # mkdtemp is 0700 and ours: valid
gcal._state_cache = None
gcal.CONFIG = os.path.join(gcal.STATE, "config.json")
gcal.CACHE = os.path.join(gcal.STATE, "cache.json")
gcal.LAST_SYNC = os.path.join(gcal.STATE, "last-sync.json")

# -- Nothing below may reach D-Bus or the network. Both seams are stubbed
#    before any code path can use them; individual tests swap in richer fakes.
MANAGED = {"data": [{
    "/org/gnome/OnlineAccounts/Accounts/account_1": {
        "org.gnome.OnlineAccounts.Account": {
            "ProviderType": {"data": "google"},
            "PresentationIdentity": {"data": "a@b.com"},
            "Identity": {"data": "a@b.com"},
            "CalendarDisabled": {"data": False}}},
    "/org/gnome/OnlineAccounts/Accounts/account_2": {
        "org.gnome.OnlineAccounts.Account": {
            "ProviderType": {"data": "google"},
            "PresentationIdentity": {"data": "muted@b.com"},
            "CalendarDisabled": {"data": True}}},
    "/org/gnome/OnlineAccounts/Accounts/account_3": {
        "org.gnome.OnlineAccounts.Account": {
            "ProviderType": {"data": "imap_smtp"},
            "PresentationIdentity": {"data": "mail@b.com"},
            "CalendarDisabled": {"data": False}}},
    "/org/gnome/OnlineAccounts/Manager": {
        "org.gnome.OnlineAccounts.Manager": {}},
}]}
calls = []

def fake_busctl(*args):
    calls.append(args)
    if args[-1] == "GetManagedObjects":
        return MANAGED
    if args[-1] == "GetAccessToken":
        return {"data": ["ya29.token", 3599]}
    return {}

def unstubbed_api(*a, **k):
    raise AssertionError("api() reached before this test stubbed it — would have hit the network")

gcal.busctl = fake_busctl
gcal.api = unstubbed_api
gcal._accounts_cache = None
gcal._tokens.clear()

# -- config round-trip keeps defaults for untouched keys, and is chmod 600
gcal._write(gcal.CONFIG, {"notifyMinutes": 30})
assert gcal.load_config()["notifyMinutes"] == 30
assert gcal.load_config()["weekStart"] == gcal.DEFAULTS["weekStart"], "defaults fill in"
assert oct(os.stat(gcal.CONFIG).st_mode)[-3:] == "600"

# -- state I/O: random exclusive temp files, no stray .tmp, never through a symlink
assert not [f for f in os.listdir(gcal.STATE) if f.endswith(".tmp")], "temp file left behind"
link = os.path.join(gcal.STATE, "evil.json")
os.symlink("/dev/null", link)
try:
    gcal._write(link, {"x": 1})
    raise AssertionError("must refuse to write through a symlink")
except RuntimeError as exc:
    assert "symlink" in str(exc)
assert os.path.islink(link) and gcal._read(link, "fallback") == "fallback", "read must not follow it either"
os.unlink(link)

# -- a state directory that is a symlink is refused outright
real_state = gcal.STATE
gcal.STATE = tempfile.mkdtemp() + "/link"
os.symlink(real_state, gcal.STATE)
gcal._state_cache = None
try:
    gcal._state_fd()
    raise AssertionError("symlinked state dir must be refused")
except OSError:
    pass
gcal.STATE = real_state
gcal._state_cache = None

# -- bounded responses: one oversized body is an error, not a memory spike.
#    Patched at the opener, which is what request() actually goes through.
class _Resp:
    """A response body that is consumed as it is read, like a real socket."""
    def __init__(self, body): self.body = body; self.pos = 0
    def read(self, n=-1):
        end = len(self.body) if n < 0 else min(self.pos + n, len(self.body))
        chunk = self.body[self.pos:end]; self.pos = end
        return chunk
    def __enter__(self): return self
    def __exit__(self, *a): return False
real_open = gcal._opener.open
gcal._opener.open = lambda req, timeout=None: _Resp(b"x" * (gcal.MAX_RESPONSE_BYTES + 1))
try:
    gcal.request(gcal.API + "/big")
    raise AssertionError("oversized response must raise")
except RuntimeError as exc:
    assert "MiB" in str(exc)
gcal._opener.open = lambda req, timeout=None: _Resp(b'{"ok": true}')
assert gcal.request(gcal.API + "/small") == {"ok": True}
gcal._opener.open = real_open

# -- bounded pagination: an endless nextPageToken stops at the page ceiling
gcal.api = lambda account, path, params=None, payload=None, method=None, budget=None: {"items": [1], "nextPageToken": "again"}
try:
    gcal.api_items("a@b.com", "/endless", {})
    raise AssertionError("endless pagination must raise")
except RuntimeError as exc:
    assert "pages" in str(exc)
gcal.api = lambda account, path, params=None, payload=None, method=None, budget=None: {"items": [1] * 3000, "nextPageToken": "again"}
try:
    gcal.api_items("a@b.com", "/huge", {})
    raise AssertionError("aggregate item ceiling must raise")
except RuntimeError as exc:
    assert "items" in str(exc)

# -- ids from the API are quoted into the URL path, never concatenated raw
seen = []
gcal.api = lambda account, path, params=None, payload=None, method=None, budget=None: seen.append((method, path)) or {}
gcal._tokens["a@b.com"] = "t"
gcal.save({"id": "evil/../other?sendUpdates=all", "account": "a@b.com", "calendarId": "c@x",
           "title": "T", "start": "2026-01-01T09:00:00-06:00", "end": "2026-01-01T10:00:00-06:00"})
gcal.delete({"id": "a/b?c", "account": "a@b.com", "calendarId": "c@x"})
for method, path in seen:
    assert "/../" not in path and "?" not in path, (method, path)
    assert path.count("/") == 4, "id must be one path segment: " + path
assert seen[0][0] == "PATCH" and "evil%2F..%2Fother%3FsendUpdates%3Dall" in seen[0][1]
assert seen[1][0] == "DELETE" and path.endswith("a%2Fb%3Fc")
gcal._tokens.clear()                     # leave no seeded token for the GOA test below

# -- payloads arrive as one line on stdin; oversize or non-object is refused
import io, sys as _sys
_stdin = _sys.stdin
_sys.stdin = io.StringIO(json.dumps({"notifyMinutes": 42}) + "\n")
assert gcal.main(["setall"]) == {"ok": True} and gcal.load_config()["notifyMinutes"] == 42
_sys.stdin = io.StringIO("[1,2,3]\n")
try:
    gcal.main(["setall"]); raise AssertionError("non-object config must be refused")
except RuntimeError as exc:
    assert "object" in str(exc)
_sys.stdin = io.StringIO("x" * (gcal.MAX_PAYLOAD_BYTES + 10))
try:
    gcal._payload(["save"]); raise AssertionError("oversize payload must be refused")
except RuntimeError as exc:
    assert "KiB" in str(exc)
_sys.stdin = _stdin
# ...and a payload offered as an argument is refused, never read
try:
    gcal._payload(["save", '{"a": 1}']); raise AssertionError("argv payload must be refused")
except RuntimeError as exc:
    assert "stdin" in str(exc)

# -- the offline snapshot: absent reads as {}, kept only while the preference
#    is on, and removed the moment it is switched off
assert gcal.main(["snapshot"]) == {}, "no snapshot yet reads as empty"
gcal._write(gcal.LAST_SYNC, {"timeMin": "a", "timeMax": "b", "payload": {"events": [], "calendars": []}})
assert gcal.main(["snapshot"])["timeMin"] == "a"
_sys.stdin = io.StringIO(json.dumps({"snapshot": False}) + "\n")
gcal.main(["setall"])
assert not os.path.exists(gcal.LAST_SYNC), "turning the preference off must delete the snapshot"
assert gcal.main(["snapshot"]) == {}
_sys.stdin = io.StringIO(json.dumps({"snapshot": True}) + "\n")
gcal.main(["setall"])
_sys.stdin = _stdin

# -- a FIFO or a world-readable file in the state directory is refused, and a
#    FIFO must not block the read (O_NONBLOCK before the type check)
import time as _time
fifo = os.path.join(gcal.STATE, "fifo.json")
os.mkfifo(fifo, 0o600)
t0 = _time.monotonic()
assert gcal._read(fifo, "fallback") == "fallback"
assert _time.monotonic() - t0 < 1.0, "reading a FIFO must not block"
try:
    gcal._write(fifo, {"x": 1}); raise AssertionError("must refuse to replace a FIFO")
except RuntimeError as exc:
    assert "non-regular" in str(exc)
os.unlink(fifo)
loose = os.path.join(gcal.STATE, "loose.json")
with open(loose, "w") as fh: fh.write('{"x": 1}')
os.chmod(loose, 0o644)
assert gcal._read(loose, "fallback") == "fallback", "group/other-readable file is refused"
os.chmod(loose, 0o600)
assert gcal._read(loose, "fallback") == {"x": 1}
os.unlink(loose)

# -- schema: remote fields are coerced to type and size, never passed through
assert gcal._text("abc", 2) == "ab" and gcal._text(None, 5) == "" and gcal._text({"a": 1}, 5) == ""
assert len(gcal._text("x" * 20000, gcal.MAX_DESCRIPTION)) == gcal.MAX_DESCRIPTION

# -- the call attached to an event: both places Google says it, coerced to
#    the one shape the panel draws, with the URI as identity.
meet = gcal._conference({
    "hangoutLink": "https://meet.google.com/abc-defg-hij",
    "conferenceData": {
        "conferenceSolution": {"name": "Google Meet"},
        "entryPoints": [
            {"entryPointType": "video", "uri": "https://meet.google.com/abc-defg-hij"},
            {"entryPointType": "phone", "uri": "tel:+15550100", "label": "+1 555-0100",
             "pin": "123456789"},
            {"entryPointType": "more", "uri": "https://tel.meet/abc?pin=1"},
        ]}})
assert meet["name"] == "Google Meet"
assert [e["uri"] for e in meet["entries"]] == [
    "https://meet.google.com/abc-defg-hij", "tel:+15550100", "https://tel.meet/abc?pin=1"], \
    "hangoutLink and its entry point are one link, not two: " + repr(meet)
assert meet["entries"][1]["pin"] == "123456789", "a dial-in without its pin is useless"
assert gcal._conference({}) == {}, "no call, no box"
assert gcal._conference({"conferenceData": {"entryPoints": []}}) == {}

# junk in any field is coerced or dropped, never passed through
junk = gcal._conference({
    "hangoutLink": {"not": "a string"},
    "conferenceData": {
        "conferenceSolution": ["not", "a", "dict"],
        "entryPoints": [
            "not a dict",
            {"entryPointType": "video"},                        # no uri
            {"entryPointType": "carrier pigeon", "uri": "https://x.example/1"},
            {"entryPointType": "video", "uri": "https://ok.example/1\r\nInjected: yes",
             "label": {"nope": 1}, "pin": None},
        ]}})
assert junk["name"] == "", "a non-dict solution has no name"
assert [e["uri"] for e in junk["entries"]] == ["https://ok.example/1Injected: yes"], \
    "control characters never survive into a URI: " + repr(junk)
assert junk["entries"][0]["label"] == "" and junk["entries"][0]["pin"] == ""

flood = gcal._conference({"conferenceData": {"entryPoints": [
    {"entryPointType": "phone", "uri": "tel:+1555%04d" % i} for i in range(50)]}})
assert len(flood["entries"]) == gcal.MAX_CONFERENCE_ENTRIES, "entry points are capped"

# -- your own place on the guest list: only an invitation can be answered
guests = [{"email": "boss@x.com", "organizer": True, "responseStatus": "accepted"},
          {"email": "a@b.com", "self": True, "responseStatus": "tentative"}]
assert gcal._attendance({"attendees": guests}) == {"email": "a@b.com", "response": "tentative"}
assert gcal._attendance({}) == {}, "no guest list, nothing to answer"
assert gcal._attendance({"attendees": [guests[0]]}) == {}, "not on the list, nothing to answer"
assert gcal._attendance({"attendees": [{"email": "a@b.com", "self": True, "organizer": True}]}) == {}, \
    "your own event is not an invitation"
assert gcal._attendance({"attendees": [{"email": "a@b.com", "self": True}]})["response"] == "needsAction"
assert gcal._attendance({"attendees": [{"email": "a@b.com", "self": True,
                                        "responseStatus": "whatever"}]})["response"] == "needsAction"
assert gcal._attendance({"attendees": "nope"}) == {}
assert gcal._attendance({"attendees": [{"email": {"x": 1}, "self": True}]}) == {}

# -- answering sends only your own row, marked partial, and notifies
sent = []
gcal.api = lambda account, path, params=None, payload=None, method=None, budget=None: \
    sent.append((account, path, params, payload, method)) or {}
assert gcal.respond({"account": "a@b.com", "calendarId": "c@x", "id": "e/1",
                     "email": "a@b.com", "response": "declined"}) == {"ok": True}
account, path, params, payload, method = sent[0]
assert method == "PATCH" and path.endswith("/events/e%2F1"), path
assert params == {"sendUpdates": "all"}
assert payload == {"attendeesOmitted": True,
                   "attendees": [{"email": "a@b.com", "responseStatus": "declined"}]}, payload
for bad in ({"account": "a@b.com", "calendarId": "c", "id": "e", "email": "a@b.com", "response": "needsAction"},
            {"account": "a@b.com", "calendarId": "c", "id": "e", "email": "a@b.com", "response": "sure"},
            {"account": "a@b.com", "calendarId": "c", "id": "e", "response": "accepted"}):
    try:
        gcal.respond(bad); raise AssertionError("must refuse: " + repr(bad))
    except RuntimeError:
        pass
assert len(sent) == 1, "a refused answer never reaches the API"
gcal.api = unstubbed_api

# -- whole-result ceilings: total events across calendars, and total output
gcal.api = lambda account, path, params=None, payload=None, method=None, budget=None: (
    {"items": [{"id": "primary", "summary": "W", "accessRole": "owner"}]} if path.endswith("calendarList")
    else {"event": {}} if path == "/colors"
    else {"items": [{"id": "e%d" % i, "summary": {"not": "a string"}, "start": {"date": "2026-01-01"}, "end": {"date": "2026-01-02"}} for i in range(5)]})
gcal._tokens["a@b.com"] = "t"
gcal._accounts_cache = None
coerced = gcal.events("2026-01-01T00:00:00Z", "2026-01-08T00:00:00Z", fresh=True)
# the fake returns five events per enabled calendar; every title must be the
# placeholder, whatever the calendar count
assert coerced and all(e["title"] == "(no title)" for e in coerced), \
    "non-string summary becomes the placeholder: " + repr([e["title"] for e in coerced][:3])
assert all(isinstance(e["description"], str) and isinstance(e["link"], str) for e in coerced)
saved_total = gcal.MAX_TOTAL_EVENTS
gcal.MAX_TOTAL_EVENTS = 3
try:
    gcal.events("2026-01-01T00:00:00Z", "2026-01-08T00:00:00Z"); raise AssertionError("total-events ceiling must raise")
except RuntimeError as exc:
    # the shared budget trips while the page is landing, before the flatten
    # step's own belt-and-braces check could
    assert isinstance(exc, gcal.BudgetExceeded) and "events budget exhausted" in str(exc), str(exc)
gcal.MAX_TOTAL_EVENTS = saved_total
gcal._tokens.clear()
saved_out = gcal.MAX_OUTPUT_BYTES
gcal.MAX_OUTPUT_BYTES = 10
try:
    gcal.emit({"big": "x" * 100}); raise AssertionError("output ceiling must raise")
except RuntimeError as exc:
    assert "refusing to emit" in str(exc)
gcal.MAX_OUTPUT_BYTES = saved_out
assert gcal.emit({"ok": True}) == '{"ok":true}'

# -- http: only the Calendar API host, and a redirect is refused so the token
#    can never be forwarded
try:
    gcal.request("https://evil.invalid/x"); raise AssertionError("off-API URL must be refused")
except RuntimeError as exc:
    assert "outside the Calendar API" in str(exc)
class _Redirect:
    def __enter__(self): return self
    def __exit__(self, *a): return False
real_open = gcal._opener.open
def fake_open(req, timeout=None):
    raise gcal.urllib.error.HTTPError(req.full_url, 302, "redirect refused for a token-bearing request", {}, None)
gcal._opener.open = fake_open
try:
    gcal.request(gcal.API + "/calendars/x/events"); raise AssertionError("redirect must surface as an error")
except RuntimeError as exc:
    assert "302" in str(exc)
gcal._opener.open = real_open
assert isinstance(gcal._opener.handlers[0], gcal.urllib.request.BaseHandler)
assert any(isinstance(h, gcal._NoRedirect) for h in gcal._opener.handlers), "no-redirect handler installed"

# -- snapshot shape is validated on the way out
gcal._write(gcal.LAST_SYNC, {"timeMin": "a", "timeMax": "b", "payload": {"events": "not a list", "calendars": []}})
assert gcal.main(["snapshot"]) == {}, "malformed snapshot must read as empty"
gcal._write(gcal.LAST_SYNC, {"timeMin": "a", "timeMax": "b", "payload": {"events": [], "calendars": []}})
assert gcal.main(["snapshot"])["timeMin"] == "a"

# -- outgoing fields are capped and typed like incoming ones
big = gcal._body({"title": "t" * 5000, "start": "2026-01-01T09:00:00-06:00", "end": "2026-01-01T10:00:00-06:00",
                  "description": "d" * 9000, "colorId": "7; DROP"})
assert len(big["summary"]) == gcal.MAX_TITLE and len(big["description"]) == gcal.MAX_DESCRIPTION and big["colorId"] is None
assert gcal._body({"title": {"x": 1}, "start": "2026-01-01", "end": "2026-01-02", "allDay": True})["summary"] == "(no title)"

# -- the budget is enforced while fetching, across calendars, and cancels the
#    rest: with a global allowance of 100 items and 50 calendars each able to
#    return 5000, the fake API must be asked for only a handful of pages
gcal._write(gcal.CACHE, {})
gcal._accounts_cache = None
gcal._tokens["a@b.com"] = "t"
many_cals = [{"id": "cal%d" % i, "summary": "C%d" % i, "accessRole": "owner"} for i in range(50)]
page_calls = []
def greedy_api(account, path, params=None, payload=None, method=None, budget=None):
    if path.endswith("calendarList"):
        return {"items": many_cals}
    if path == "/colors":
        return {"event": {}}
    if budget:
        budget.check()
    page_calls.append(path)             # counted only if it would really fetch
    if budget:
        budget.charge(items=2500)       # what api_items would charge for this page
    return {"items": [{"id": "e", "start": {"date": "2026-01-01"}, "end": {"date": "2026-01-02"}}] * 2500,
            "nextPageToken": "more"}
gcal.api = greedy_api
saved = gcal.MAX_TOTAL_EVENTS
gcal.MAX_TOTAL_EVENTS = 100
try:
    gcal.events("2026-01-01T00:00:00Z", "2026-01-08T00:00:00Z", fresh=True)
    raise AssertionError("global budget must abort the sync")
except gcal.BudgetExceeded as exc:
    # whichever thread's exception reaches _gather first: the one that
    # exhausted the budget, or a sibling that found it already cancelled
    assert "budget" in str(exc), str(exc)
assert len(page_calls) <= 8 + 1, "work continued after exhaustion: %d pages fetched" % len(page_calls)
gcal.MAX_TOTAL_EVENTS = saved
gcal._tokens.clear()

# -- bytes are charged before a response is decoded
b = gcal.Budget(items=10, nbytes=5, what="t")
try:
    b.charge(nbytes=6); raise AssertionError("byte budget must trip")
except gcal.BudgetExceeded:
    pass
assert b.cancelled.is_set()
try:
    b.check(); raise AssertionError("a cancelled budget must refuse further work")
except gcal.BudgetExceeded:
    pass
class _Body:
    def __init__(self, body): self.body = body
    def read(self, n=-1): return self.body if n < 0 else self.body[:n]
    def __enter__(self): return self
    def __exit__(self, *a): return False
real_open = gcal._opener.open
gcal._opener.open = lambda req, timeout=None: _Body(b'{"items": []}')
b2 = gcal.Budget(items=10, nbytes=4, what="t")
try:
    gcal.request(gcal.API + "/x", budget=b2); raise AssertionError("bytes must be charged before decode")
except gcal.BudgetExceeded:
    pass
gcal._opener.open = real_open

# -- emit stops at the ceiling before the whole string exists
saved_out = gcal.MAX_OUTPUT_BYTES
gcal.MAX_OUTPUT_BYTES = 50
class _Huge:
    """An iterable the encoder walks lazily; materializing it fully would
    take far longer than the test allows, so reaching the ceiling early is
    observable as the test finishing at all."""
    def __init__(self): self.served = 0
    def __iter__(self):
        while True:
            self.served += 1
            yield "x" * 10
huge = _Huge()
try:
    gcal.emit({"list": list(_ for _ in range(0))}) ; gcal.emit(huge and {"a": ["x" * 10] * 1000})
    raise AssertionError("output ceiling must raise")
except RuntimeError as exc:
    assert "refusing to emit" in str(exc)
gcal.MAX_OUTPUT_BYTES = saved_out
assert gcal.emit({"ok": True}) == '{"ok":true}'
framed = gcal.emit({"events": [{"title": "t" * 1000, "description": "d" * 5000}] * 40})
assert framed.count("\n") >= 3, "a large result is framed into several lines"
assert max(len(l) for l in framed.split("\n")) <= gcal.OUTPUT_LINE_BYTES + gcal.MAX_DESCRIPTION + 64, "no line exceeds the frame by more than one token"
assert json.loads(framed)["events"][3]["title"] == "t" * 1000, "still one valid document"
assert json.loads(framed.replace("\n", "")) == json.loads(framed), "and the panel's newline-stripped join is identical"

# -- config schema: wrong types and out-of-range values fall back, unknown keys
#    are dropped, calendars must be a str->bool map
c = gcal._coerce_config({"notifyMinutes": "10", "weekStart": 9, "defaultView": "yesterday",
                         "hours12": 1, "calendars": [1, 2], "evil": "x", "refreshMinutes": 0})
assert c["notifyMinutes"] == 10 and c["weekStart"] == 1 and c["defaultView"] == "week"
assert c["hours12"] is False and c["calendars"] == {} and "evil" not in c and c["refreshMinutes"] == 5
c = gcal._coerce_config({"weekStart": 0, "calendars": {"a\tb": False, "c": "no"}, "snapshot": False})
assert c["weekStart"] == 0 and c["calendars"] == {"a\tb": False} and c["snapshot"] is False
assert gcal._coerce_config({"eventTimes": "always"})["eventTimes"] == "always"
assert gcal._coerce_config({"eventTimes": "sometimes"})["eventTimes"] == "auto"
assert gcal._coerce_config({})["calendarChips"] is False, "chips are opt-in"
assert gcal._coerce_config({"calendarChips": "yes"})["calendarChips"] is False
assert gcal._coerce_config({"calendarChips": True})["calendarChips"] is True

# -- the bar filter is a second map of the same shape, and independent of the
#    first: muting a calendar in the bar must not switch it off on the grid
c = gcal._coerce_config({"barCalendars": {"a\tb": False, "c\td": True, "e": 7}})
assert c["barCalendars"] == {"a\tb": False, "c\td": True}, "str->bool only"
assert c["calendars"] == {}, "the two maps do not leak into each other"
assert gcal.DEFAULTS["barCalendars"] == {}, "absent means shown, so the default is empty"
assert gcal._coerce_config({"barCalendars": "no"})["barCalendars"] == {}

# -- hour height is a pixel count with a floor that keeps a quarter hour legible
assert gcal._coerce_config({})["hourHeight"] == 64
assert gcal._coerce_config({"hourHeight": 88})["hourHeight"] == 88
assert gcal._coerce_config({"hourHeight": 12})["hourHeight"] == 64, "below the floor falls back"
assert gcal._coerce_config({"hourHeight": 5000})["hourHeight"] == 64, "and above the ceiling"
assert gcal._coerce_config({"hourHeight": True})["hourHeight"] == 64, "a bool is not a height"
assert gcal._coerce_config("garbage") == gcal.DEFAULTS
_sys.stdin = io.StringIO(json.dumps({"evil": 1, "dayStartHour": 99, "notifyMinutes": 15}) + "\n")
gcal.main(["setall"])
saved_cfg = gcal.load_config()
assert "evil" not in saved_cfg and saved_cfg["dayStartHour"] == 7 and saved_cfg["notifyMinutes"] == 15
_sys.stdin = _stdin

# -- save/delete refuse malformed payloads with a named field
for bad, field in (({"account": "a@b.com"}, "calendarId"),
                   ({"account": "a@b.com", "calendarId": "c", "title": "t"}, "start"),
                   ({"account": "a@b.com", "calendarId": "c", "start": "x", "end": ""}, "end")):
    try:
        gcal.save(bad); raise AssertionError("must refuse: " + field)
    except RuntimeError as exc:
        assert field in str(exc), str(exc)
try:
    gcal.delete({"account": "a@b.com", "calendarId": "c"}); raise AssertionError("delete needs an id")
except RuntimeError as exc:
    assert "id" in str(exc)

# -- state writes are bounded like state reads; reads cross chunk boundaries
saved_state = gcal.MAX_STATE_BYTES
gcal.MAX_STATE_BYTES = 100
try:
    gcal._write(gcal.CONFIG, {"x": "y" * 200}); raise AssertionError("oversize state write must refuse")
except RuntimeError as exc:
    assert "not written" in str(exc)
gcal.MAX_STATE_BYTES = saved_state
assert gcal.load_config()["notifyMinutes"] == 15, "a refused write leaves the old document intact"
bigdoc = {"blob": "z" * (gcal.READ_CHUNK * 3)}
gcal._write(gcal.CACHE, bigdoc)
assert gcal._read(gcal.CACHE, None) == bigdoc, "multi-chunk read reassembles"

# -- response bytes are charged per chunk: the budget trips mid-stream and the
#    body is never fully read
class _Drip:
    def __init__(self, n): self.left = n; self.served = 0
    def read(self, k=-1):
        take = self.left if k < 0 else min(k, self.left)
        self.left -= take; self.served += take
        return b"x" * take
    def __enter__(self): return self
    def __exit__(self, *a): return False
drip = _Drip(gcal.READ_CHUNK * 10)
real_open = gcal._opener.open
gcal._opener.open = lambda req, timeout=None: drip
b3 = gcal.Budget(items=10, nbytes=gcal.READ_CHUNK * 2 + 1, what="t")
try:
    gcal.request(gcal.API + "/x", budget=b3); raise AssertionError("budget must trip mid-stream")
except gcal.BudgetExceeded:
    pass
assert drip.served <= gcal.READ_CHUNK * 3, "reading stopped at the budget, served %d" % drip.served
gcal._opener.open = real_open

# -- one retry on a transient status, none on a second failure, and never a
#    retry of a write on a 5xx (the server may have acted on it)
class _Fail:
    def __init__(self, codes): self.codes = list(codes); self.calls = 0
    def __call__(self, req, timeout=None):
        self.calls += 1
        code = self.codes.pop(0)
        if code == 200: return _Resp(b'{"ok": true}')
        raise gcal.urllib.error.HTTPError(req.full_url, code, "nope", {}, io.BytesIO(b""))
real_open = gcal._opener.open; real_delay = gcal.RETRY_DELAY; gcal.RETRY_DELAY = 0
# -- a failure reads as Google's sentence, not its JSON
assert gcal._google_error('{"error": {"code": 404, "message": "Not Found"}}') == "Not Found"
assert gcal._google_error('{"error": "x"}') == '{"error": "x"}'
assert gcal._google_error("<html>\n" + "z" * 999) == "<html> " + "z" * 393
def _fail404(req, timeout=None):
    raise gcal.urllib.error.HTTPError(req.full_url, 404, "nope", {},
                                      io.BytesIO(b'{"error": {"code": 404, "message": "Not Found"}}'))
gcal._opener.open = _fail404
try:
    gcal.request(gcal.API + "/x"); raise AssertionError("404 must raise")
except RuntimeError as exc:
    assert str(exc) == "404 Not Found", str(exc)
f = _Fail([503, 200]); gcal._opener.open = f
assert gcal.request(gcal.API + "/x") == {"ok": True} and f.calls == 2, "one retry then success"
f = _Fail([429, 429]); gcal._opener.open = f
try:
    gcal.request(gcal.API + "/x"); raise AssertionError("second failure must stand")
except RuntimeError as exc:
    assert "429" in str(exc) and f.calls == 2, "exactly one retry"
f = _Fail([503, 200]); gcal._opener.open = f
try:
    gcal.request(gcal.API + "/x", data={"a": 1}, method="POST"); raise AssertionError("a write is not retried on 503")
except RuntimeError:
    assert f.calls == 1
f = _Fail([429, 200]); gcal._opener.open = f
assert gcal.request(gcal.API + "/x", data={"a": 1}, method="POST") == {"ok": True}, "a write IS retried on 429 (not acted on)"
gcal._opener.open = real_open; gcal.RETRY_DELAY = real_delay
assert gcal._tls.minimum_version == gcal.ssl.TLSVersion.TLSv1_2 and gcal._tls.check_hostname

# -- argv timestamps are validated before they reach a URL or the snapshot
for bad in ("2026-01-01", "yesterday", "2026-01-01T00:00:00", ""):
    try:
        gcal._stamp(bad, "timeMin"); raise AssertionError("must reject: " + repr(bad))
    except RuntimeError as exc:
        assert "timeMin" in str(exc)
assert gcal._stamp("2026-01-01T00:00:00-06:00", "t") and gcal._stamp("2026-01-01T00:00:00Z", "t")

# -- a calendar id with a control character cannot poison the config key
gcal._write(gcal.CACHE, {})
gcal._accounts_cache = None
gcal._tokens["a@b.com"] = "t"
gcal.api = lambda account, path, params=None, payload=None, method=None, budget=None: (
    {"items": [{"id": "good", "summary": "G", "accessRole": "owner"},
               {"id": "bad\tid", "summary": "B", "accessRole": "owner"},
               {"id": "", "summary": "E", "accessRole": "owner"}]} if path.endswith("calendarList") else {"items": []})
assert [c["id"] for c in gcal.calendar_list(fresh=True)] == ["good"]
gcal._tokens.clear()

# -- the CLI shebang names the isolated system interpreter
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "omagoocal")) as fh:
    assert fh.readline().rstrip() == "#!/usr/bin/python3 -IXutf8", "shebang must be the isolated, UTF-8 system interpreter"

# -- request bodies: all-day uses date, timed uses dateTime, blanks are dropped
timed = gcal._body({"title": "T", "start": "2026-01-01T09:00:00-06:00",
                    "end": "2026-01-01T10:00:00-06:00"})
assert "dateTime" in timed["start"] and "location" not in timed, "absent field is left alone"
cleared = gcal._body({"title": "T", "start": "2026-01-01T09:00:00-06:00",
                      "end": "2026-01-01T10:00:00-06:00", "location": "", "description": "", "colorId": ""})
assert cleared["location"] == "" and cleared["description"] == "" and cleared["colorId"] is None, "present-empty clears"
allday = gcal._body({"title": "T", "allDay": True,
                     "start": "2026-01-01", "end": "2026-01-02", "colorId": 5})
assert allday["start"] == {"date": "2026-01-01"} and allday["colorId"] == "5"

# -- new-event extras: Meet needs conferenceDataVersion, guests get mailed
extra, q = gcal._invite({"meet": True, "guests": ["A@x.com", "a@x.com", "b@y.org"]})
assert extra["conferenceData"]["createRequest"]["conferenceSolutionKey"] == {"type": "hangoutsMeet"}
assert q == {"conferenceDataVersion": 1, "sendUpdates": "all"}, q
assert extra["attendees"] == [{"email": "a@x.com"}, {"email": "b@y.org"}], "lower-cased, deduped"
assert gcal._invite({}) == ({}, {}), "nothing asked, nothing added"
assert gcal._invite({"meet": "yes", "guests": []}) == ({}, {}), "only a real true makes a call"
for bad in (["not-an-email"], ["a@b.com, c@d.com"], "a@b.com", ["x@y.com"] * 101):
    try:
        gcal._invite({"guests": bad})
        raise AssertionError("bad guests accepted: %r" % (bad,))
    except RuntimeError:
        pass

# -- contacts: vCards out of a CardDAV multiget, folded lines and all
reply = ("<d:multistatus><d:response><card:address-data>BEGIN:VCARD\r\nFN:Ana\\, K&amp;R\r\n"
         "item1.EMAIL;TYPE=INTERNET:Ana@X.com\r\nEMAIL:lo\r\n ng@y.org\r\nEMAIL:bogus\r\nEND:VCARD"
         "</card:address-data></d:response><d:response><card:address-data>BEGIN:VCARD\r\n"
         "FN:Phone Only\r\nTEL:123\r\nEND:VCARD</card:address-data></d:response></d:multistatus>")
assert gcal._vcards(reply) == [("Ana, K&R", "ana@x.com"), ("Ana, K&R", "long@y.org")], gcal._vcards(reply)
try:
    gcal.request("https://www.googleapis.com/carddav-evil/x")
    raise AssertionError("host allowlist must still refuse other paths")
except RuntimeError as exc:
    assert "Refusing" in str(exc)


# -- save(): Meet and guests ride on a create only, with the query switches
_sent = []
gcal.api = lambda account, path, params=None, payload=None, method=None, budget=None: \
    _sent.append((method, path, params, payload)) or {"id": "new"}
_base = {"account": "a@b.com", "calendarId": "primary", "title": "T",
         "start": "2026-01-01T09:00:00-06:00", "end": "2026-01-01T10:00:00-06:00"}
gcal.save(dict(_base, meet=True, guests=["X@y.com"]))
_m, _p, _q, _body = _sent[-1]
assert _m == "POST" and _q == {"conferenceDataVersion": 1, "sendUpdates": "all"}, _sent[-1]
assert _body["attendees"] == [{"email": "x@y.com"}] and "conferenceData" in _body and _body["summary"] == "T"
gcal.save(dict(_base))
assert _sent[-1][2] is None and "attendees" not in _sent[-1][3], "plain create adds nothing"
gcal.save(dict(_base, id="e1", meet=True, guests=["x@y.com"]))
assert _sent[-1][0] == "PATCH" and "attendees" not in _sent[-1][3] and "conferenceData" not in _sent[-1][3], \
    "an edit never touches the guest list or the call"
_a = gcal.save.__globals__["_invite"]({"meet": True})[0]["conferenceData"]["createRequest"]["requestId"]
_b = gcal.save.__globals__["_invite"]({"meet": True})[0]["conferenceData"]["createRequest"]["requestId"]
assert _a != _b, "each create asks for its own call"
try:
    gcal.save(dict(_base, guests=["ok@x.com", "bad"]))
    raise AssertionError("bad guest reached Google")
except RuntimeError:
    pass
_n = len(_sent)
assert _n and _sent[-1][3].get("summary") == "T"
gcal.api = unstubbed_api

# -- past guests: paged by hand, kept partial at the ceiling, self/rooms skipped
_pages = []
def _guest_pages(account, path, params=None, payload=None, method=None, budget=None):
    _pages.append(params.get("pageToken"))
    return {"items": [{"attendees": [{"email": "Me@x.com", "self": True},
                                     {"email": "room@resource.calendar.google.com", "resource": True},
                                     {"email": "Pal@x.com", "displayName": "Pal"},
                                     {"email": "junk"}, "junk"]}] * 3000,
            "nextPageToken": "more"}
gcal.api = _guest_pages
_g = gcal._past_guests("a@b.com")
assert _pages == [None, "more"], "stops once the ceiling is reached, does not raise"
assert set(_g) == {("Pal", "pal@x.com")} and len(_g) == gcal.MAX_ITEMS, len(_g)
gcal.api = lambda *a, **k: {"items": "not a list"}
assert gcal._past_guests("a@b.com") == []
gcal.api = unstubbed_api

# -- contacts(): merged, ranked, best effort, capped
_orig = (gcal._saved_contacts, gcal._past_guests)
gcal._accounts_cache = None
gcal._saved_contacts = lambda acc: [("Ana K", "ana@x.com"), ("bob@x.com", "bob@x.com"), ("Zed", "zed@x.com")]
gcal._past_guests = lambda acc: [("", "bob@x.com"), ("Ana Kar", "ana@x.com"), ("", "bob@x.com")]
_c = gcal.contacts()
assert [p["email"] for p in _c] == ["bob@x.com", "ana@x.com", "zed@x.com"], _c
assert _c[0]["name"] == "" and _c[1]["name"] == "Ana K", "an address is no name; the first real name stays"
def _boom(acc): raise RuntimeError("403 People API disabled")
gcal._saved_contacts = _boom
assert [p["email"] for p in gcal.contacts()] == ["bob@x.com", "ana@x.com"], "a failing source is skipped"
gcal._past_guests = lambda acc: [("", "p%d@x.com" % i) for i in range(gcal.MAX_CONTACTS + 50)] + [("", "p0@x.com")]
_c = gcal.contacts()
assert len(_c) == gcal.MAX_CONTACTS and _c[0]["email"] == "p0@x.com", "capped, and repeats still count"
gcal._saved_contacts, gcal._past_guests = _orig

# -- saved contacts over CardDAV: listing, batched multiget, token on every call
_dav = []
def _fake_request(url, data=None, headers=None, method=None, budget=None, _retried=False, raw_body=False):
    assert raw_body and url == gcal.CARDDAV + "/a@b.com/lists/default/", url
    assert headers["Authorization"] == "Bearer ya29.token"
    _dav.append((method, data.decode().count("<D:href>")))
    if method == "PROPFIND":
        return "<d:href>/carddav/v1/principals/a@b.com/lists/default/</d:href>" + \
               "".join("<d:href>/c/%d&amp;x</d:href>" % i for i in range(450))
    return "<card:address-data>BEGIN:VCARD\nFN:N\nEMAIL:n@x.com\nEND:VCARD</card:address-data>"
_real_request = gcal.request
gcal.request = _fake_request
_s = gcal._saved_contacts("a@b.com")
gcal.request = _real_request
assert _dav == [("PROPFIND", 0), ("REPORT", 200), ("REPORT", 200), ("REPORT", 50)], _dav
assert _s == [("N", "n@x.com")] * 3

# -- the CardDAV host is allowed, a look-alike prefix is not
for _bad in ("https://www.googleapis.com/carddav/v1/principalsX/a", "https://evil.example/carddav/v1/principals/a"):
    try:
        gcal.request(_bad)
        raise AssertionError("allowed: " + _bad)
    except RuntimeError as e:
        assert "Refusing" in str(e)

# -- GOA account discovery: only Google accounts, only with calendar enabled
gcal._accounts_cache = None
found = gcal.goa_accounts()
assert list(found) == ["a@b.com"], found
assert found["a@b.com"].endswith("account_1")
assert gcal.access_token("a@b.com") == "ya29.token"
try:
    gcal.access_token("nobody@b.com")
    raise AssertionError("unknown account must raise")
except RuntimeError as exc:
    assert "Not connected" in str(exc)

# -- GOA's Contacts switch off: the address book is not read for that account
acct1 = MANAGED["data"][0]["/org/gnome/OnlineAccounts/Accounts/account_1"]["org.gnome.OnlineAccounts.Account"]
acct1["ContactsDisabled"] = {"data": True}
gcal._accounts_cache = None
gcal._no_contacts.clear()
real_request = gcal.request
gcal.request = lambda *a, **k: (_ for _ in ()).throw(AssertionError("CardDAV read with Contacts off"))
assert list(gcal.goa_accounts()) == ["a@b.com"]           # still a calendar account
assert gcal._saved_contacts("a@b.com") == []
gcal.request = real_request
del acct1["ContactsDisabled"]
gcal._accounts_cache = None
gcal._no_contacts.clear()

# -- events(): disabled calendars are skipped, event colour beats calendar
#    colour, cancelled events drop out, all-day is detected from `date`.
#    Starts from an empty TTL cache: this test exercises fetch-then-cache
#    itself, and earlier tests left their own entries on disk.
gcal._write(gcal.CACHE, {})
gcal._accounts_cache = None
gcal._tokens.clear()
gcal._write(gcal.CONFIG, {"calendars": {"a@b.com\tmuted": False}})
CALS = [{"id": "primary", "summary": "Work", "backgroundColor": "#111111",
         "accessRole": "owner", "primary": True},
        {"id": "muted", "summary": "Noise", "backgroundColor": "#222222",
         "accessRole": "reader"}]
EVENTS = [{"id": "1", "summary": "Standup", "colorId": "3",
           "hangoutLink": "https://meet.google.com/abc-defg-hij",
           "start": {"dateTime": "2026-01-01T09:00:00Z"},
           "end": {"dateTime": "2026-01-01T09:15:00Z"}},
          {"id": "2", "summary": "Holiday", "start": {"date": "2026-01-02"},
           "end": {"date": "2026-01-03"}},
          {"id": "3", "summary": "Gone", "status": "cancelled",
           "start": {"date": "2026-01-02"}, "end": {"date": "2026-01-03"}}]
paths = []

def fake_api(account, path, params=None, payload=None, method=None, budget=None):
    paths.append(path)
    if path.endswith("calendarList"):
        return {"items": CALS}
    if path == "/colors":
        return {"event": {"3": {"background": "#ff0000"}}}
    # two pages, so pagination is exercised on every run
    if params and params.get("pageToken") == "p2":
        return {"items": EVENTS[2:]}
    return {"items": EVENTS[:2], "nextPageToken": "p2"}

gcal.api = fake_api
got = gcal.events("2026-01-01T00:00:00Z", "2026-01-08T00:00:00Z")
assert [e["title"] for e in got] == ["Standup", "Holiday"], got
assert got[0]["color"] == "#ff0000", "event colour must win"
assert got[1]["color"] == "#111111", "falls back to calendar colour"
assert got[1]["allDay"] is True and got[0]["allDay"] is False
assert got[0]["writable"] is True and got[0]["account"] == "a@b.com"
assert paths.count("/colors") == 1, "palette fetched once per account"
assert not any("muted" in p for p in paths), "disabled calendar was queried"
assert sum(1 for p in paths if p.endswith("/events")) == 2, "both pages fetched"
assert got[0]["conference"]["entries"][0]["uri"] == "https://meet.google.com/abc-defg-hij", \
    "the call travels with the event"
assert got[1]["conference"] == {}, "an event without one carries an empty field, not a missing one"

# -- the calendar list and palette come from the TTL cache on the second run
before = len(paths)
gcal.events("2026-01-01T00:00:00Z", "2026-01-08T00:00:00Z")
again = paths[before:]
assert not any(p.endswith("calendarList") for p in again), "calendarList should be cached"
assert "/colors" not in again, "palette should be cached"
assert sum(1 for p in again if p.endswith("/events")) == 2, "events are never cached"
gcal.events("2026-01-01T00:00:00Z", "2026-01-08T00:00:00Z", fresh=True)
assert any(p.endswith("calendarList") for p in paths[before + 2:]), "fresh bypasses the cache"

assert all(a[0] != "call" or a[1] == gcal.GOA for a in calls), "only GOA was ever addressed"

# -- forget clears the cache and spawns nothing: the sign-in window is the shell's job
_spawned = []
_real_popen = gcal.subprocess.Popen
gcal.subprocess.Popen = lambda *a, **k: (_spawned.append(a), _real_popen(*a, **k))[1]
try:
    gcal._write(gcal.CACHE, {"calendars": {"x@y": {"at": 1, "value": []}}})
    assert gcal.main(["forget"]) == {"ok": True}
    assert gcal._read(gcal.CACHE, None) == {}, "forget must empty the cache"
    assert _spawned == [], "forget must not start a process"
    assert not hasattr(gcal, "account_chooser") and not hasattr(gcal, "ACCOUNT_CHOOSERS")
finally:
    gcal.subprocess.Popen = _real_popen

# -- an account identity with control characters cannot poison the config key
_saved_busctl = gcal.busctl
gcal._accounts_cache = None
gcal.busctl = lambda *a: {"data": [{
    "/a": {"org.gnome.OnlineAccounts.Account": {"ProviderType": {"data": "google"},
             "PresentationIdentity": {"data": "bad\tname@example.com"}}},
    "/b": {"org.gnome.OnlineAccounts.Account": {"ProviderType": {"data": "google"},
             "PresentationIdentity": {"data": "\x00\x1f"}}},
}]}
try:
    accounts = gcal.goa_accounts()
    assert accounts == {"badname@example.com": "/a"}, accounts
finally:
    gcal.busctl = _saved_busctl
    gcal._accounts_cache = None

# -- a dead IPv6 route costs one connect attempt, not one per address, and the
#    family that worked is tried first on the next connection
_attempts = []
class _FakeSock:
    def __init__(self, af, kind, proto): self.af = af
    def settimeout(self, t): pass
    def close(self): pass
    def connect(self, sa):
        _attempts.append(sa[0])
        if ":" in sa[0]: raise OSError("unreachable")
_real_gai, _real_sock = gcal.socket.getaddrinfo, gcal.socket.socket
gcal.socket.getaddrinfo = lambda h, p, *a: (
    [(gcal.socket.AF_INET6, 1, 6, "", ("2001::%d" % n, p, 0, 0)) for n in range(8)]
    + [(gcal.socket.AF_INET, 1, 6, "", ("10.0.0.%d" % n, p)) for n in range(8)])
gcal.socket.socket = _FakeSock
try:
    gcal._good_family = None
    assert gcal._connect(("x", 443)).af == gcal.socket.AF_INET
    assert _attempts == ["2001::0", "10.0.0.0"], _attempts
    _attempts.clear()
    gcal._connect(("x", 443))
    assert _attempts == ["10.0.0.0"], _attempts
    assert isinstance(gcal._opener.handlers[0], gcal.urllib.request.BaseHandler)
    assert any(isinstance(h, gcal._Https) for h in gcal._opener.handlers), "fast-connect handler installed"
finally:
    gcal.socket.getaddrinfo, gcal.socket.socket = _real_gai, _real_sock
    gcal._good_family = None

# -- an unreachable network reads as one sentence, not a urlopen repr
_real = gcal._opener.open
def _offline(req, timeout=None):
    raise gcal.urllib.error.URLError(OSError(-3, "Temporary failure in name resolution"))
gcal._opener.open = _offline
try:
    gcal.request(gcal.API + "/x")
    raise AssertionError("offline request did not raise")
except RuntimeError as e:
    assert str(e) == "Can't reach Google Calendar: Temporary failure in name resolution", e
finally:
    gcal._opener.open = _real

# -- temp files orphaned by a deadline kill are swept on the next write; a
#    fresh one (a writer that may still be running) and other files are kept
_dfd = gcal._state_fd()
for _n, _age in ((".old.tmp", 3600), (".new.tmp", 0), ("keep.tmp", 3600)):
    _fd = os.open(_n, os.O_CREAT | os.O_WRONLY, 0o600, dir_fd=_dfd); os.close(_fd)
    _t = gcal.time.time() - _age
    os.utime(_n, (_t, _t), dir_fd=_dfd)
gcal._write(gcal.CACHE, {"ok": True})
_left = set(os.listdir(gcal.STATE))
assert ".old.tmp" not in _left and ".new.tmp" in _left and "keep.tmp" in _left, _left
print("all checks passed")

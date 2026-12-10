"""#33: the local server's security (src/clark/server.py; guarded). Rules: docs/handoff/design-33-builder.md.

Run: python3 dev/run_tests.py test_server
Each test talks to a real server on 127.0.0.1 (a free port) with http.client, so the Host header, the token and the body
are exactly what the test sends. The data is a fake store with one fictional project (#31 brings the real one). The browser
test needs Google Chrome and is required: it fails, never skips, without it.
"""
import ast
import contextlib
import http.client
import inspect
import io
import json
import os
import re
import select
import shutil
import socket
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import _routes as routes_expected
from _paths import ROOT, SRC

from clark import appfiles, idle, page, people as people_rules, server as sv
from run_support import chrome_command, chrome_path, remove_profile, start_chrome, stop_chrome

PROJECTS = [{"code": "DEMO", "name": "Demo programme", "client_name": "Not for the page", "week_ending": "2026-10-30"},
            {"code": "ABC", "name": None}]
DEMO = {"DEMO": {"name": "Demo programme", "actions": [{"id": "DEMO-A-001", "action": "Agree the plan"}]}}
CHROME = chrome_path() or ""        # CLARK_CHROME, then google-chrome / chromium / chromium-browser on the PATH, then the Mac app
SERVER_ERROR = "Something went wrong, and nothing was changed. Try again, or restart clark."   # the Head's ruling, word for word
SECURITY = [k for k, _ in sv.SECURITY_HEADERS if k != "Content-Security-Policy"] + ["Cache-Control"]


class StubPublisher:
    """Stands in for publish_flow.Publisher (#43): every publish route answers 200, and nothing is written anywhere."""

    def publish(self, body):
        return 200, {"ok": True}

    client_folder = publish

    def latest(self, code):
        return 200, {"ok": True, "latest": None}

    def preview(self, body):
        return 200, {"ok": True, "url": "/preview?id=none"}

    def section_file(self, body):
        return 200, {"ok": True}

    def export(self, code):
        return 404, {"ok": False, "code": "project_not_found", "message": "There is no project with that code."}

    def take_preview(self, nonce):
        return None


class Stoppable(sv.LocalServer):
    """#100: the server, which when stopped also drops the connections it has accepted. Chrome opens spare connections ahead of need
    and a thread goes on answering on one after the listening socket is closed (on Linux the page then still gets an answer);
    a stopped program would take them with it."""

    def __init__(self, *a, **kw):
        self.accepted = []
        self.serving = {}
        super().__init__(*a, **kw)

    def process_request(self, request, client_address):
        self.accepted.append(request)
        super().process_request(request, client_address)

    def process_request_thread(self, request, client_address):
        self.serving[threading.get_ident()] = request
        super().process_request_thread(request, client_address)

    def drop_connections(self, keep=None):
        """keep: the id of the handler thread whose connection is left to finish its reply (it is HTTP/1.0: it closes after the reply)."""
        for conn in self.accepted:
            if keep and conn is self.serving.get(keep):
                continue
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


class Running:
    """A server on a free port in a thread, stopped by close() (which also drops the connections it holds, as stopping would)."""

    def __init__(self, data_for=DEMO.get, page_html=None, projects=lambda archived=False: PROJECTS, change=None, undo=None, sneak=None,
                 publisher=StubPublisher(), section_body=None, activity=None):
        if section_body is None:
            section_body = change      # #273: a test that stands in for the change handler stands in for a section's content too (the page sends it to its own route)
        self.httpd = Stoppable((sv.HOST, 0), data_for=data_for, page_html=page_html, projects=projects, change=change,
                               undo=undo, sneak=sneak, publisher=publisher, section_body=section_body, activity=activity)
        self.port = self.httpd.server_port
        self.httpd.handle_error = self._quiet_when_the_client_leaves(self.httpd.handle_error)
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()   # shutdown() waits one poll: 0.5 s by default, a test file stops a server per test

    @staticmethod
    def _quiet_when_the_client_leaves(handle_error):
        """A client that hangs up mid-reply (the browser test closes Chrome) must not print a traceback into a green run."""
        def handle(request, client_address):
            if isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError)):
                return
            handle_error(request, client_address)
        return handle

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.httpd.drop_connections()

    def ask(self, method, path, headers=None, body=None, host="default"):
        """(status, headers message, body bytes). host=None sends no Host; "default" sends 127.0.0.1:<port>."""
        conn = http.client.HTTPConnection(sv.HOST, self.port, timeout=10)
        try:
            conn.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
            if host == "default":
                host = f"127.0.0.1:{self.port}"
            if host is not None:
                conn.putheader("Host", host)
            for k, v in (headers.items() if hasattr(headers, "items") else headers or ()):      # a list of pairs may repeat a name
                conn.putheader(k, v)
            try:
                conn.endheaders(body)
            except (BrokenPipeError, ConnectionResetError):
                pass                      # a request over its limit is refused from its length before all of it is sent; the answer is still there to read
            r = conn.getresponse()
            return r.status, r.msg, r.read()
        finally:
            conn.close()

    def api(self, method, path, body=None, ctype="application/json", token=None, extra=None, host="default"):
        h = {sv.TOKEN_HEADER: sv.TOKEN if token is None else token, **(extra or {})}
        if body is not None:
            h["Content-Type"] = ctype
            h["Content-Length"] = str(len(body))
        return self.ask(method, path, h, body, host=host)


PICTURE = b"\x89PNG\r\n\x1a\n" + b"fictional picture"       # what the tests' brand folder holds (#98)


def echo(handler, req):
    """A POST route for the tests (no POST route exists in #33 yet)."""
    return handler.send(200, {"ok": True, "got": req})


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.s = Running()
        self.addCleanup(self.s.close)

    def wait_until(self, read, want, what, limit=15.0):
        """Wait, up to `limit` seconds, for `read()` to equal `want`; fail with the last value read. The server sends a reply
        from inside run_route and only then leaves its `finally` (which takes the count down), so on a loaded machine the
        client can see the reply a moment before the count has moved (#358): the test waits for the condition, never for a time."""
        end = time.monotonic() + limit
        while True:
            seen = read()
            if seen == want:
                return
            if time.monotonic() >= end:
                self.fail(f"{what}: wanted {want!r}, still {seen!r} after {limit:g} s")
            time.sleep(0.01)

    def report(self, body, host="default", ctype="application/csp-report", extra=None):
        h = {"Content-Type": ctype, "Content-Length": str(len(body)), **(extra or {})}
        return self.s.ask("POST", sv.CSP_REPORT_ROUTE, h, body, host=host)


class Binding(ServerTest):
    """Test 1."""

    def test_it_listens_on_127_0_0_1(self):
        self.assertEqual(self.s.httpd.socket.getsockname()[0], "127.0.0.1")

    def test_any_other_address_is_refused(self):
        for address in ("0.0.0.0", "", "localhost", "::", lan_address() or "192.168.1.10"):
            with self.assertRaisesRegex(ValueError, "127.0.0.1 only"):
                sv.LocalServer((address, 0))

    def test_the_lan_address_is_not_answered(self):
        lan = lan_address()
        if not lan:
            self.skipTest("this machine has no LAN address")
        with self.assertRaises(OSError):
            socket.create_connection((lan, self.s.port), timeout=2).close()

    def test_binding_does_no_dns_lookup(self):
        code = ("import socket, sys\nsys.path.insert(0, sys.argv[1])\n"
                "def no_lookup(*a, **k):\n    raise AssertionError('getfqdn called at bind')\n"
                "socket.getfqdn = no_lookup\nfrom clark import server\n"
                "s = server.LocalServer(('127.0.0.1', 0))\n"
                "assert s.server_name == '127.0.0.1' and s.server_port > 0\ns.server_close()\nprint('ok')\n")
        r = subprocess.run([sys.executable, "-c", code, str(SRC)], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "ok"), r.stderr)


def lan_address():
    """This machine's LAN address, or None (no packet is sent: a UDP socket only picks its route)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            ip = s.getsockname()[0]
    except OSError:
        return None
    return None if ip.startswith("127.") else ip


class HostHeader(ServerTest):
    """Test 2."""

    def test_another_host_gets_403_everywhere(self):
        for host in ("evil.example", "127.0.0.1.evil.example", "localhost.evil.example", "LOCALHOST", "", None,
                     "127.0.0.2", "[::2]:80", "0.0.0.0", "127.0.0.1:abc", "localhost:80@evil",
                     "[::1]x", "127.0.0.1:99999", "127.0.0.1:0", "localhost:", "127.0.0.1:80:80",
                     "clark.localhost.evil.example", "evil.clark.localhost", "other.localhost", "clark.localhost:", "clark.localhost:99999", "CLARK.LOCALHOST"):
            for path in ("/", "/health", "/api/data?project=DEMO"):
                status, _, _ = self.s.ask("GET", path, {sv.TOKEN_HEADER: sv.TOKEN}, host=host)
                self.assertEqual(status, 403, f"{host!r} {path}")

    def test_this_machine_passes(self):
        for host in (f"localhost:{self.s.port}", f"127.0.0.1:{self.s.port}", f"[::1]:{self.s.port}", "localhost", f"clark.localhost:{self.s.port}", "clark.localhost"):
            self.assertEqual(self.s.ask("GET", "/health", host=host)[0], 200, host)


class ClarkLocalhostOrigin(unittest.TestCase):
    """Row 1076: a page opened at clark.localhost counts as a window of ours; a foreign site does not."""

    def test_the_origin_of_the_address_clark_opens_is_ours(self):
        for origin in ("http://clark.localhost:8766", "http://127.0.0.1:8766", "http://localhost:8766", None):
            self.assertTrue(sv.page_load_is_ours({"Origin": origin} if origin else {}, 8766), origin)
        for origin in ("http://clark.localhost:8767", "http://evil.clark.localhost:8766", "http://clark.localhost.evil.example:8766"):
            self.assertFalse(sv.page_load_is_ours({"Origin": origin}, 8766), origin)

    def test_the_csp_treats_clark_localhost_as_this_machine(self):
        self.assertIn("clark.localhost", sv.CSP_LOOPBACK)

    def test_a_report_naming_clark_localhost_is_classed_self_and_a_lookalike_external(self):
        self.assertEqual(sv.csp_kind("http://clark.localhost:8766/x.js"), "self")
        self.assertEqual(sv.csp_kind("http://evil.clark.localhost.example/x.js"), "external")
        self.assertEqual(sv.csp_kind("http://127.0.0.1:8766/x.js"), "self")


class Token(ServerTest):
    """Test 3: every /api/ route, from the route tables themselves."""

    def routes(self):
        yield from (("GET", r + ("?project=DEMO" if r == "/api/data" else "")) for r in sv.GET_ROUTES)
        yield from (("POST", r) for r in sv.POST_ROUTES)

    def test_no_wrong_or_old_token_gets_403_on_every_route(self):
        with mock.patch.dict(sv.POST_ROUTES, {"/api/echo": echo}):
            routes = list(self.routes())
            self.assertIn(("POST", "/api/echo"), routes)
            old = sv.TOKEN
            with mock.patch.object(sv, "TOKEN", "n" * len(old)):     # a restart: the page still has the old token
                for method, path in routes:
                    body = b"{}" if method == "POST" else None
                    for token in ("", "wrong", "x" * len(old), old, "tökén", sv.TOKEN.upper()):
                        status, _, data = self.s.api(method, path, body, token=token)
                        self.assertEqual(status, 403, f"{method} {path} with {token!r}")
                    self.assertTrue(json.loads(data).get("stale"))
                    if path == "/api/quit":      # #836: with the valid token it really stops this shared server; tests/test_quit.py covers it
                        continue
                    status = self.s.api(method, path, body)[0]
                    if path == "/api/echo":
                        self.assertEqual(status, 200, f"{method} {path} with the token")
                    else:       # /api/change and /api/undo (#65) answer an empty request in words (400 or 503), never 403
                        self.assertNotEqual(status, 403, f"{method} {path} with the token")

    def test_the_only_routes_without_a_token_are_the_listed_ones(self):
        """#98: a route that needs no token is on this list and nowhere else. Everything in the two route tables is under
        /api/ (so authorised() covers it, test above); the brand's picture is the one new GET without a token, and it is a
        fixed list of names, answered with the Host, Origin and Sec-Fetch-Site checks instead."""
        for r in [*sv.GET_ROUTES, *sv.POST_ROUTES]:
            self.assertTrue(r.startswith("/api/"), r)
        free = {("GET", "/health"), ("GET", "/"), ("POST", sv.CSP_REPORT_ROUTE),
                *(("GET", sv.BRAND_PREFIX + n) for n in page.PICTURES)}
        self.assertEqual(sorted(page.PICTURES), ["cover.jpeg", "cover.jpg", "cover.png", "cover.webp", "logo.png"])
        with mock.patch.object(self.s.httpd, "brand_picture", lambda name: (PICTURE, page.PICTURES[name])):
            for method, path in sorted(free):
                if method == "GET":
                    self.assertEqual(self.s.ask("GET", path)[0], 200, path)       # no token sent
                    self.assertEqual(self.s.ask("GET", path, host="evil.example")[0], 403, path)
                    self.assertEqual(self.s.api("POST", path, b"{}")[0], 404, f"{path} is GET only")

    def test_no_message_names_a_keyboard_shortcut(self):
        """A shortcut is wrong on other systems: plain words say 'Reload the page'."""
        for text in [sv.STALE_PAGE, *(m for m in sv.MESSAGES.values() if isinstance(m, str))]:
            self.assertNotRegex(text, r"Cmd|Ctrl|Control\+|\bF5\b|Command", text)
        self.assertIn("Reload the page", sv.STALE_PAGE)

    def test_a_missing_token_is_not_allowed_and_only_a_wrong_one_is_told_to_reload(self):
        status, _, data = self.s.ask("GET", "/api/data?project=DEMO")
        self.assertEqual((status, json.loads(data)), (403, sv.error_body("not_allowed")))
        self.assertEqual(json.loads(data)["code"], "not_allowed")
        status, _, data = self.s.api("GET", "/api/data?project=DEMO", token="wrong")
        body = json.loads(data)
        self.assertEqual((status, body["code"], body["message"], body["stale"]), (403, "stale", sv.STALE_PAGE, True))

    def test_the_token_comes_before_a_404_under_api(self):
        self.assertEqual(self.s.ask("GET", "/api/nothing")[0], 403)
        self.assertEqual(self.s.api("GET", "/api/nothing")[0], 404)
        self.assertEqual(self.s.ask("GET", "/nothing")[0], 404)

    def test_the_comparison_is_constant_time_on_bytes(self):
        src = (SRC / "clark" / "server.py").read_text(encoding="utf-8")
        self.assertIn('hmac.compare_digest((sent or "").encode("utf-8", "surrogatepass"), TOKEN.encode("ascii"))', src)
        self.assertNotRegex(src, r"[!=]= *TOKEN\b")

    def test_the_page_carries_the_token_in_a_data_block(self):
        status, _, data = self.s.ask("GET", "/")
        boot = re.search(r'<script type="application/json" id="clark-boot">(.*?)</script>', data.decode()).group(1)
        self.assertEqual(json.loads(boot), {"token": sv.TOKEN})
        self.assertNotIn(sv.csp_sha(boot), sv.csp_hashes(data.decode())["script"], "a data block is never run or hashed")

    def test_the_token_can_t_close_the_data_block(self):
        with mock.patch.object(sv, "TOKEN", "</script><script>alert(1)"):
            self.assertNotIn("</script><script>alert", sv.with_boot(sv.PLACEHOLDER))


class Saving(ServerTest):
    """#65: POST /api/change and /api/undo. The server imports no store: it hands the request to a seam, `change` or `undo`,
    and sends the (status, body) it returns. Everything before the seam is the one dispatcher's."""

    def seams(self):
        self.calls = []

        def change(req):
            self.calls.append(("change", req))
            return 200, {"ok": True, "got": req}

        def undo(req):
            self.calls.append(("undo", req))
            return 409, {"ok": False, "message": "That step has been undone already.", "code": "undone"}
        return Running(change=change, undo=undo)

    def test_the_post_routes_are_exactly_the_listed_ones(self):
        self.assertEqual(routes_expected.unplanned(sv), {}, "a route the tests were not told of, or one that has gone")     # tests/_routes.py
        self.assertEqual(sv.POST_ROUTES["/api/change"], sv.change_route)
        self.assertEqual(sv.POST_ROUTES["/api/undo"], sv.undo_route)
        self.assertEqual(sv.POST_ROUTES["/api/sneak/read"], sv.sneak_route)
        self.assertEqual(sv.POST_ROUTES["/api/word-import"], sv.word_import_route)
        self.assertEqual(sv.POST_ROUTES["/api/word-export"], sv.word_export_route)
        self.assertEqual(sv.POST_ROUTES["/api/section-image"], sv.section_image_route)
        self.assertEqual(sv.POST_ROUTES["/api/section-body"], sv.section_body_route)      # #273
        self.assertEqual(sv.POST_ROUTES["/api/excel-import"], sv.excel_import_route)      # #444
        self.assertEqual(sv.POST_ROUTES["/api/project"], sv.project_save_route)
        self.assertEqual(sv.ROUTE_BODY_LIMITS, {"/api/section-image": 14 * 1024 * 1024,     # #96 R1: one picture, shrunk by the page; row 1233: one gallery picture (10 MiB, 14 MiB as text)
                                                "/api/change": sv.CHANGE_BODY_LIMIT, "/api/section-body": sv.SECTION_BODY_LIMIT, "/api/undo": 8 * 1024, "/api/projects-overview": 8 * 1024, "/api/sneak/read": 4 * 1024, "/api/backups/preview": 1024,
                                                "/api/backups/restore": 1024, "/api/backups/copy-folder": 4096, "/api/preferences": sv.BODY_LIMIT, "/api/profile": 2 * 1024, "/api/page-error": 4 * 1024, "/api/logging": 1024, "/api/logging/open-folder": 1024, "/api/open-mail": 4096,     # item 110; row 1297
                                                 "/api/word-export": 1024,     # #111, #180; #48
                                                "/api/draft-email": 16 * 1024, "/api/draft-email/sent": 4 * 1024,     # #50
                                                "/api/ask-instructions": 24 * 1024,     # row 1294: 4,000 characters of any width, as text
                                                "/api/notices": 8192,     # row 1710: one path of up to 1,000 characters, as text
                                                "/api/ask-commands": 8 * 1024,     # row 1295: one slash command (name, menu line, 1,000 characters of text), as text
                                                "/api/word-import": (sv.WORD_FILE_MB * 4 // 3 + 1) * 1024 * 1024,
                                                "/api/excel-import": (sv.EXCEL_FILE_MB * 4 // 3 + 1) * 1024 * 1024,     # #444: a workbook as text
                                                "/api/project": 4 * 1024,                                               # #444
                                                "/api/demo/clear": 1024,                                               # #731
                                                "/api/ask-folders": 4096, "/api/ask-enabled": 1024, "/api/ask-connectors": 1024, "/api/ask-files": 1024, "/api/ask-new-projects": 1024, "/api/theme": 1024, "/api/providers/connect": 1024, "/api/providers/disconnect": 1024, "/api/providers/model": 1024, "/api/providers/size": 1024, "/api/providers/test": 1024, "/api/providers/verify": 1024, "/api/providers/place": 1024, "/api/providers/cancel": 1024,
                                                "/api/ask": 128 * 1024 + 5 * (10 * 1024 * 1024 * 4 // 3 + 1024), "/api/ask/start": 1024, "/api/ask/stop": 1024,
                                                "/api/ask/change/dry": 1024, "/api/ask/change/apply": 1024, "/api/ask/open-source": 1024,     # #47, #47e, #943
                                                "/api/section-file": 1024, "/api/section-file-drop": 25 * 1024 * 1024,     # row 1275: one dropped file's raw bytes
                                                "/api/ai/suggest": 80 * 1024, "/api/ai/live": 80 * 1024, "/api/ai/stop": 1024,     # #72, row 1425
                                                "/api/people": sv.PEOPLE_BODY_LIMIT, "/api/people/undo": 1024,     # #454: /api/people takes a paste of up to 500 rows (worked out in server.py)
                                                "/api/update/review": 1024, "/api/update/install": 1024, "/api/update/arm-undo": 1024, "/api/update/check": 1024, "/api/update/download": 1024, "/api/update/cancel": 1024,
                                                "/api/update/undo": 1024,
                                                "/api/brands/review": 1024, "/api/brands/install": 1024, "/api/brands/remove": 1024, "/api/brands/undo": 1024,     # #944
                                                "/api/publications/archive": 1024, "/api/publications/restore": 1024})     # #345: a project code and a number; #96: a project and a section only
        for route in ("/api/save", "/api/changes", "/api/change/", "/api/import", "/api/word-imports", "/api/word"):
            self.assertEqual(self.s.api("POST", route, b"{}")[0], 404, route)

    def test_the_people_body_limit_is_worked_out_from_the_field_caps_not_a_bare_number(self):
        """#454: the paste's limit is the 500-row cap times the worst row (every character a six-byte JSON escape), plus the request's
        envelope. The server copies the caps (it imports nothing from clark); they must stay equal to people.py's."""
        self.assertEqual((sv.PEOPLE_ROW_MAX, sv.PEOPLE_NAME_MAX, sv.PEOPLE_EMAIL_MAX, sv.PEOPLE_CELL_MAX),
                         (people_rules.ROW_LIMIT, people_rules.NAME_MAX, people_rules.EMAIL_MAX, people_rules.CELL_MAX))
        worst_row = (120 + 254 + 100 + 100) * 6 + 64
        self.assertEqual(sv.PEOPLE_ROW_BYTES, worst_row)
        self.assertEqual(sv.PEOPLE_BODY_LIMIT, 500 * worst_row + sv.REQUEST_ENVELOPE)
        self.assertEqual(sv.PEOPLE_BODY_LIMIT, 1758096)
        self.assertLess(sv.PEOPLE_BODY_LIMIT, sv.BODY_LIMIT)
        row = json.dumps({"name": "", "email": "", "organisation": "", "role": ""}) + ", "
        self.assertLessEqual(len(row), sv.PEOPLE_ROW_ENVELOPE)                       # the envelope covers a spaced writer too

    def test_no_seam_is_503(self):
        for route in ("/api/change", "/api/undo"):
            status, _, data = self.s.api("POST", route, b"{}")
            body = json.loads(data)
            self.assertEqual((status, body["message"], body["code"], body["ok"]), (503, sv.MESSAGES["saving_off"],
                                                                                  "saving_off", False), route)

    def test_a_seam_gets_the_request_and_its_answer_is_sent_as_it_is(self):
        running = self.seams()
        self.addCleanup(running.close)
        status, _, data = running.api("POST", "/api/change", b'{"project": "ABC", "op": "new"}')
        self.assertEqual((status, json.loads(data)), (200, {"ok": True, "got": {"project": "ABC", "op": "new"}}))
        status, _, data = running.api("POST", "/api/undo", b'{"apply_id": 3}')
        self.assertEqual((status, json.loads(data)["code"]), (409, "undone"))
        self.assertEqual(self.calls, [("change", {"project": "ABC", "op": "new"}), ("undo", {"apply_id": 3})])

    def test_the_dispatcher_checks_come_first_and_the_seam_is_never_called_for_them(self):
        running = self.seams()
        self.addCleanup(running.close)
        for route in ("/api/change", "/api/undo"):
            self.assertEqual(running.ask("POST", route, {"Content-Type": "application/json", "Content-Length": "2"}, b"{}")[0], 403)
            self.assertEqual(running.api("POST", route, b"{}", token="wrong")[0], 403)
            self.assertEqual(running.ask("POST", route, {sv.TOKEN_HEADER: sv.TOKEN, "Content-Type": "application/json",
                                                         "Content-Length": "2"}, b"{}", host="evil.example")[0], 403)
            self.assertEqual(running.api("POST", route, b"{}", ctype="text/plain")[0], 415)
            self.assertEqual(running.api("POST", route, b"{not json")[0], 400)
            self.assertEqual(running.ask("POST", route, {sv.TOKEN_HEADER: sv.TOKEN, "Content-Type": "application/json"})[0], 411)
            self.assertEqual(running.ask("OPTIONS", route)[0], 403)
        self.assertEqual(self.calls, [])

    def test_a_foreign_origin_or_a_cross_site_request_is_refused_before_the_seam_and_a_plain_client_is_not(self):
        running = self.seams()
        self.addCleanup(running.close)
        here = f":{running.port}"
        for route, ok in (("/api/change", 200), ("/api/undo", 409)):
            for host, extra in ((None, {}), (None, {"Origin": f"http://127.0.0.1{here}"}), (f"localhost{here}", {"Origin": f"http://localhost{here}"}),
                                (f"[::1]{here}", {"Origin": f"http://[::1]{here}"}),
                                (None, {"Sec-Fetch-Site": "same-origin"}), (None, {"Sec-Fetch-Site": "none"})):
                with self.subTest(route=route, host=host, extra=extra):      # no Origin, or this very Host and port
                    self.assertEqual(running.api("POST", route, b"{}", extra=extra, host=host or "default")[0], ok)
            before = len(self.calls)
            for extra in ({"Origin": "https://evil.example"}, {"Origin": "http://evil.example"}, {"Origin": "null"},
                          {"Origin": "http://127.0.0.1.evil.example"}, {"Origin": f"https://127.0.0.1{here}"},
                          {"Origin": "http://127.0.0.1:99999"}, {"Origin": "http://localhost@evil.example"},
                          {"Origin": f"http://localhost{here}"}, {"Origin": f"http://[::1]{here}"},      # another name for this machine: another origin
                          {"Origin": f"http://127.0.0.1:{running.port % 60000 + 1024}"}, {"Origin": "http://127.0.0.1"},    # another port, or none
                          {"Origin": f"http://127.0.0.1{here}/"}, {"Origin": f" http://127.0.0.1{here}x"},
                          {"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "Cross-Site"},
                          {"Origin": f"http://127.0.0.1{here}", "Sec-Fetch-Site": "cross-site"}):
                with self.subTest(route=route, extra=extra):
                    status, _, data = running.api("POST", route, b"{}", extra=extra)
                    self.assertEqual((status, json.loads(data)), (403, sv.error_body("not_allowed")))
            self.assertEqual(len(self.calls), before, "the seam was never called for a refused request")
            for host, origin in ((None, "http://localhost:" + str(running.port)),):        # a loopback name that is not the Host's own
                self.assertEqual(running.api("POST", route, b"{}", extra={"Origin": origin}, host=host or "default")[0], 403)

    def test_every_origin_and_every_sec_fetch_site_counts_not_only_the_first(self):
        running = self.seams()
        self.addCleanup(running.close)
        own, foreign = f"http://127.0.0.1:{running.port}", "https://evil.example"
        base = [(sv.TOKEN_HEADER, sv.TOKEN), ("Content-Type", "application/json"), ("Content-Length", "2")]
        for route in ("/api/change", "/api/undo"):
            before = len(self.calls)
            for extra in ([("Origin", own), ("Origin", foreign)], [("Origin", foreign), ("Origin", own)],
                          [("Origin", own), ("Origin", "null")], [("Sec-Fetch-Site", "same-origin"), ("Sec-Fetch-Site", "cross-site")],
                          [("Sec-Fetch-Site", "cross-site"), ("Sec-Fetch-Site", "same-origin")],
                          [("Sec-Fetch-Site", "same-origin, cross-site")], [("Sec-Fetch-Site", "cross-site , same-origin")]):      # one line, two values
                with self.subTest(route=route, extra=extra):
                    status, _, data = running.ask("POST", route, base + extra, b"{}")
                    self.assertEqual((status, json.loads(data)), (403, sv.error_body("not_allowed")))
            self.assertEqual(len(self.calls), before)
            self.assertIn(running.ask("POST", route, base + [("Origin", own), ("Origin", own)], b"{}")[0], (200, 409))   # all fine: fine

    def test_the_longest_tracker_the_checker_takes_goes_through_the_change_route_and_one_over_the_limit_gets_plain_words(self):
        from clark import section_bodies as sb
        running = self.seams()
        self.addCleanup(running.close)
        line = {"no": "9" * sb.TRACKER_NO_MAX, "text": "a" * sb.TRACKER_TEXT_MAX, "start": "2030-01-01", "end": "2030-02-01", "status": "inprogress",
                "weight": 1000, "planned": 1000, "achieved": 1000, "tasks": 99999, "agents": 99999, "workflows": 99999}
        per = [sb.TRACKER_MAX_LINES // sb.TRACKER_MAX_GROUPS + (k < sb.TRACKER_MAX_LINES % sb.TRACKER_MAX_GROUPS) for k in range(sb.TRACKER_MAX_GROUPS)]
        tracker = {"v": 1, "overall": {"actual": 1000, "planned": 1000, "health": "ontrack", "note": "a" * sb.TRACKER_NOTE_MAX},
                   "columns": {"tasks": True, "agents": True, "workflows": True},
                   "groups": [{"name": "a" * sb.TRACKER_NAME_MAX, "lines": [dict(line) for _ in range(n)]} for n in per]}
        body = json.dumps({"kind": "report_section", "op": "update", "id": "ABC-S-001",
                           "changes": {"body": sb.canonical(tracker)}}, separators=(",", ":")).encode("utf-8")
        self.assertLessEqual(len(body), sv.ROUTE_BODY_LIMITS["/api/change"])          # the checker's cap, not the route, is the limit
        self.assertEqual(running.api("POST", "/api/change", body)[0], 200)
        over = b'{"a": "' + b"x" * sv.ROUTE_BODY_LIMITS["/api/change"] + b'"}'
        status, _, data = running.api("POST", "/api/change", over)
        got = json.loads(data)
        self.assertEqual((status, got["code"], got["message"]), (400, "too_large", sv.MESSAGES["change_too_large"]))
        self.assertIn("Make the text shorter, or take some of the list out", got["message"])
        self.assertFalse(got["message"].startswith("clark"))
        status, _, data = running.api("POST", "/api/undo", b'{"a": "' + b"x" * 16 * 1024 + b'"}')
        self.assertEqual((status, json.loads(data)["message"]), (400, sv.MESSAGES["too_large"]))     # another route keeps the general words

    def test_the_section_body_route_limit_is_two_largest_sections_plus_4_kb_and_change_is_16_kb(self):
        # a section's body (a template's up to 64 KB; "Needs from you" and the tracker up to 256 KB, each quote and backslash escaped twice) arrives through /api/section-body (#273), so its limit is twice the largest body plus the request around it, worked out from the checker's own limits (#405); every other change keeps /api/change's 16 KB
        from clark import section_bodies, section_kinds
        self.assertEqual(sv.CHANGE_BODY_LIMIT, 16 * 1024)
        self.assertEqual(sv.SECTION_BODY_LIMIT, sv.ESCAPE_FACTOR * max(section_bodies.LIMITS[section_bodies.NEEDS], section_bodies.LIMITS[section_bodies.TRACKER], *(getattr(m, "TEXT_LIMIT", m.LIMIT) for m in section_bodies.TEMPLATES.values())) + sv.REQUEST_ENVELOPE)
        self.assertEqual(max(m.LIMIT for m in section_bodies.TEMPLATES.values() if not hasattr(m, "with_picture")), section_kinds.raid3.MANY * section_kinds.raid3.CARD_BYTES + 64)      # row 1270: the RAID cards hold up to eight cards (raid3.LIMIT = MANY * CARD_BYTES + 64, 96864), so the largest template is 96864 bytes; every other template is within 64 KB; the picture templates' pictures come in through /api/section-image
        self.assertEqual(sv.ROUTE_BODY_LIMITS["/api/change"], sv.CHANGE_BODY_LIMIT)
        self.assertEqual(sv.ROUTE_BODY_LIMITS["/api/section-body"], sv.SECTION_BODY_LIMIT)

    def test_the_undo_limit_sits_above_the_largest_batch_the_seam_accepts(self):
        """#268: 200 steps (twice the 100 a batch takes, the most the seam looks at) of 19 digits is a request the seam answers in
        words ("Choose 1 to 100 changes to undo."); the byte limit must not turn it into the general "too big" first."""
        from clark import store as clark_store
        running = self.seams()
        self.addCleanup(running.close)
        steps = [10 ** 18 + k for k in range(clark_store.MAX_UNDO_MANY * 2)]
        body = json.dumps({"project": "ABC", "steps": steps, "preview": False, "confirm": False}).encode("utf-8")
        self.assertGreater(len(body), 1024)
        self.assertLessEqual(len(body), sv.ROUTE_BODY_LIMITS["/api/undo"])
        status, _, data = running.api("POST", "/api/undo", body)
        self.assertEqual((status, json.loads(data)["code"]), (409, "undone"))      # it reached the seam, not the too-large reply
        self.assertEqual(self.calls, [("undo", {"project": "ABC", "steps": steps, "preview": False, "confirm": False})])

    def test_change_and_undo_limits_and_415(self):
        running = self.seams()
        self.addCleanup(running.close)
        for route, limit in (("/api/change", sv.CHANGE_BODY_LIMIT), ("/api/undo", 8 * 1024)):      # #96: twice the largest section content plus 4 KB
            over = {sv.TOKEN_HEADER: sv.TOKEN, "Content-Type": "application/json", "Content-Length": str(limit + 1)}
            status, _, data = running.ask("POST", route, over, b"{}")
            self.assertEqual((status, json.loads(data)["code"]), (400, "too_large"), route)       # refused from its length
            pad = limit - len(b'{"a": ""}')
            fits = b'{"a": "' + b"x" * pad + b'"}'
            self.assertEqual(len(fits), limit)
            self.assertIn(running.api("POST", route, fits)[0], (200, 409), route)
            self.assertEqual(running.api("POST", route, fits + b" ")[0], 400, route)
            self.assertEqual(running.api("POST", route, b"{}", ctype="application/x-www-form-urlencoded")[0], 415)

    def test_a_get_to_change_is_404_after_the_token(self):
        for route in ("/api/change", "/api/undo"):
            self.assertEqual(self.s.ask("GET", route)[0], 403)
            self.assertEqual(self.s.api("GET", route)[0], 404)

    def test_a_fault_in_a_seam_is_the_plain_500_without_a_class_or_text(self):
        def change(req):
            raise RuntimeError("/Users/someone/secret.db is locked")
        running = Running(change=change)
        self.addCleanup(running.close)
        with self.assertLogs("clark.server", "ERROR"):
            status, _, data = running.api("POST", "/api/change", b"{}")
        self.assertEqual((status, json.loads(data)["message"]), (500, SERVER_ERROR))
        self.assertNotIn(b"RuntimeError", data)
        self.assertNotIn(b"secret", data)

    def test_the_server_imports_no_store_or_changes_module(self):
        import ast
        tree = ast.parse((SRC / "clark" / "server.py").read_text(encoding="utf-8"))
        names = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names += [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names += [node.module or ""] + [f"{node.module}.{a.name}" for a in node.names]
        self.assertFalse([n for n in names if n.startswith("clark") or "sqlite" in n], names)


class RealSaving(unittest.TestCase):
    """#65 end to end: the real seams (clark.changes) on a real store, through the real server. Fictional data."""

    def setUp(self):
        from _demo import DemoStore
        from clark import changes
        self.demo = DemoStore()
        self.addCleanup(self.demo.close)
        path = self.demo.store.path
        self.s = Running(change=changes.make_change(path, [], "Demo User"), undo=changes.make_undo(path, [], "Demo User"))
        self.addCleanup(self.s.close)

    def post(self, route, request):
        status, _, data = self.s.api("POST", route, json.dumps(request).encode("utf-8"))
        return status, json.loads(data)

    def test_a_change_an_undo_and_a_refusal(self):
        change = {"project": "ABC", "kind": "report_sections", "op": "update", "id": "ABC-S-005", "changes": {"title": "Via HTTP"}}
        status, body = self.post("/api/change", change)
        self.assertEqual((status, body["ok"], body["ref"]), (200, True, "ABC-S-005"))
        self.assertEqual([r["title"] for r in body["sections"] if r["id"] == "ABC-S-005"], ["Via HTTP"])
        self.assertTrue(all("body" not in r for r in body["sections"]))
        status, body = self.post("/api/undo", {"project": "ABC", "apply_id": body["apply_id"]})
        self.assertEqual((status, body["ok"], body["skipped"]), (200, True, []))
        self.assertEqual(self.demo.store.read("report_sections", ref="ABC-S-005")["title"], "Next week")
        status, body = self.post("/api/change", {**change, "changes": {"hidden": True}})
        self.assertEqual((status, body["message"], body["code"]), (400, "That must be 0 or 1.", "refused"))
        status, body = self.post("/api/change", {**change, "id": "XYZ-S-001"})
        self.assertEqual((status, body["message"]), (400, "That section isn't in this project."))

    def old_project(self, code):
        """A project made before #65: no section rows."""
        from clark import store as store_module
        with mock.patch.dict(store_module.AFTER_NEW, clear=True):
            with self.demo.store.step("dashboard", "Demo User") as st:
                st.create("projects", {"code": code, "name": "Older Programme"})

    def sections(self, code):
        from clark import order
        return [r["title"] for r in order.in_order(self.demo.store.read("report_sections", code))]

    def test_undoing_the_first_add_on_an_old_project_over_http_leaves_the_starting_sections_and_the_others(self):
        self.old_project("OLD")
        made = []
        for title in ("x", "y", "Hello"):
            status, body = self.post("/api/change", {"project": "OLD", "kind": "report_sections", "op": "new", "values": {"title": title}})
            self.assertEqual(status, 200, body)
            made.append(body["apply_id"])
        self.assertEqual(len(self.sections("OLD")), 14)
        status, body = self.post("/api/undo", {"project": "OLD", "apply_id": made[0]})
        self.assertEqual((status, body["skipped"]), (200, []))
        titles = self.sections("OLD")
        self.assertEqual((len(titles), titles[:1], titles[-2:], "x" in titles), (13, ["Headline"], ["y", "Hello"], False))

    def test_a_second_undo_of_an_old_projects_first_change_over_http_is_409_undone_already(self):
        self.old_project("OLD")
        status, body = self.post("/api/change", {"project": "OLD", "kind": "report_sections", "op": "new", "values": {"title": "Hello"}})
        self.assertEqual(status, 200, body)
        self.assertEqual(self.post("/api/undo", {"project": "OLD", "apply_id": body["apply_id"]})[0], 200)
        steps = self.demo.store.con.execute("SELECT count(*) FROM applies").fetchone()[0]
        status, again = self.post("/api/undo", {"project": "OLD", "apply_id": body["apply_id"]})
        self.assertEqual((status, again.get("ok"), again.get("message"), again.get("code")), (409, False, "That step has been undone already.", "undone"))
        self.assertEqual(self.demo.store.con.execute("SELECT count(*) FROM applies").fetchone()[0], steps, "no step was written")
        self.assertEqual(len(self.sections("OLD")), 11, "the starting sections stay")

    def test_a_rename_that_seeded_and_is_undone_leaves_all_the_starting_sections(self):
        self.old_project("OLD")
        status, body = self.post("/api/change", {"project": "OLD", "kind": "report_sections", "op": "update", "id": "OLD-S-005",
                                                 "changes": {"title": "Renamed"}})
        self.assertEqual(status, 200)
        self.assertEqual(self.post("/api/undo", {"project": "OLD", "apply_id": body["apply_id"]})[0], 200)
        titles = self.sections("OLD")
        self.assertEqual((len(titles), titles[4]), (11, "Next week"))

    def test_two_first_adds_at_once_on_an_old_project_make_one_seed_and_two_steps(self):
        self.old_project("OLD")
        results, gate = [], threading.Barrier(2)

        def add(title):
            gate.wait(5)
            results.append(self.post("/api/change", {"project": "OLD", "kind": "report_sections", "op": "new", "values": {"title": title}}))
        threads = [threading.Thread(target=add, args=(t,)) for t in ("One", "Two")]
        for t in threads:
            t.start()
        for t in threads:
            t.join(20)
        self.assertEqual(sorted(r[0] for r in results), [200, 200], results)
        titles = self.sections("OLD")
        self.assertEqual((len(titles), sorted(titles[-2:])), (13, ["One", "Two"]))
        self.assertEqual(titles.count("Headline"), 1, "one seed")
        steps = {r[0] for r in self.demo.store.con.execute("SELECT DISTINCT apply_id FROM change_log WHERE item_id LIKE 'OLD-S-%'")}
        self.assertEqual(len(steps), 2, "one step each")
        self.assertEqual(len({r[1]["apply_id"] for r in results}), 2)

    def test_a_change_from_another_site_is_refused_and_not_made(self):
        change = {"project": "ABC", "kind": "report_sections", "op": "update", "id": "ABC-S-005", "changes": {"title": "From afar"}}
        steps = self.demo.store.con.execute("SELECT count(*) FROM applies").fetchone()[0]
        for extra in ({"Origin": "https://evil.example"}, {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"}):
            status, _, data = self.s.api("POST", "/api/change", json.dumps(change).encode("utf-8"), extra=extra)
            self.assertEqual((status, json.loads(data)["code"]), (403, "not_allowed"), extra)
        self.assertEqual(self.demo.store.read("report_sections", ref="ABC-S-005")["title"], "Next week")
        self.assertEqual(self.demo.store.con.execute("SELECT count(*) FROM applies").fetchone()[0], steps)
        status, _, data = self.s.api("POST", "/api/change", json.dumps(change).encode("utf-8"),
                                     extra={"Origin": f"http://127.0.0.1:{self.s.port}"})
        self.assertEqual(status, 200)                                   # the page's own Origin works

    def test_a_missing_database_is_503_in_words_and_no_empty_one_is_made(self):
        path = self.demo.store.path
        self.demo.store.close()
        for suffix in ("", "-wal", "-shm"):
            path.with_name(path.name + suffix).unlink(missing_ok=True)
        status, body = self.post("/api/change", {"project": "ABC", "kind": "report_sections", "op": "new"})
        self.assertEqual((status, body["message"]), (503, "clark's data can't be found."))
        self.assertFalse(path.exists())


class Preflight(ServerTest):
    """Test 4."""

    def test_every_options_gets_403(self):
        for path in ("/", "/health", "/api/data", "/csp-report"):
            self.assertEqual(self.s.ask("OPTIONS", path, {"Origin": "https://evil.example",
                                                          "Access-Control-Request-Method": "POST"})[0], 403, path)


class Headers(ServerTest):
    """Test 5: each security header once on every reply; the enforced policy on HTML."""

    def replies(self):
        with mock.patch.dict(sv.POST_ROUTES, {"/api/echo": echo}):
            yield "200 health", self.s.ask("GET", "/health")
            yield "200 page", self.s.ask("GET", "/")
            yield "200 api", self.s.api("GET", "/api/data?project=DEMO")
            with mock.patch.object(self.s.httpd, "brand_picture", lambda name: (PICTURE, "image/png")):
                yield "200 picture", self.s.ask("GET", "/assets/cover.png")
            yield "404 picture", self.s.ask("GET", "/assets/cover.png")
            yield "403", self.s.ask("GET", "/", host="evil.example")
            yield "404", self.s.ask("GET", "/nothing")
            yield "415", self.s.api("POST", "/api/echo", b"{}", ctype="text/plain")
            yield "400", self.s.api("POST", "/api/echo", b"{not json")
            yield "411", self.s.api("POST", "/api/echo", extra={"Content-Type": "application/json"})
            yield "204 report", self.report(b'{"csp-report": {"effective-directive": "script-src-elem", "blocked-uri": "inline"}}')
        with mock.patch.object(self.s.httpd, "data_for", side_effect=RuntimeError("/Users/someone/secret")), \
                self.assertLogs("clark.server", "ERROR"):          # the fault is logged on purpose: keep it out of the test output
            yield "500", self.s.api("GET", "/api/data?project=DEMO")
        yield "stdlib 431", raw_reply(self.s.port, b"GET / HTTP/1.1\r\nX-Long: " + b"a" * 70000 + b"\r\n\r\n")

    def test_every_reply_carries_each_security_header_once(self):
        seen = set()
        for name, (status, msg, _) in self.replies():
            seen.add(status)
            for header in SECURITY:
                self.assertEqual(len(msg.get_all(header) or []), 1, f"{name}: {header}")
            self.assertEqual(msg.get_all("Cache-Control"), ["no-store"], name)
            self.assertIn("frame-ancestors 'none'", msg.get_all("Content-Security-Policy"), name)
        self.assertEqual(seen, {200, 204, 400, 403, 404, 411, 415, 431, 500})

    def test_html_carries_both_policies_and_the_hashes_of_its_own_bytes(self):
        status, msg, data = self.s.ask("GET", "/")
        policies = msg.get_all("Content-Security-Policy")
        self.assertEqual(len(policies), 2)
        self.assertIn("frame-ancestors 'none'", policies)
        full = next(p for p in policies if p != "frame-ancestors 'none'")
        self.assertEqual(full, sv.csp_policy(data, f"127.0.0.1:{self.s.port}"))
        h = sv.csp_hashes(data.decode())
        self.assertEqual(len(h["script"]), 1)
        self.assertIn(f"script-src {h['script'][0]};", full)
        self.assertIn(f"style-src-elem 'self' {h['style'][0]};", full)
        self.assertIsNone(msg.get("Content-Security-Policy-Report-Only"), "no second, report-only header")

    def test_the_policy_allows_nothing_from_outside(self):
        policy = sv.csp_policy(sv.with_boot(sv.PLACEHOLDER))
        for outside in ("http:", "https:", "*", "unsafe-eval"):
            self.assertNotIn(outside, policy)
        script = re.search(r"script-src ([^;]*)", policy).group(1)
        self.assertNotIn("'self'", script, "the page is one file: script-src is hashes only")
        self.assertNotIn("unsafe-inline", script)
        self.assertIn("style-src-attr 'unsafe-inline'", policy, "Preact and Tiptap set style attributes")
        self.assertIn("report-uri /csp-report", policy)
        self.assertIn("worker-src 'self'", policy)
        self.assertNotIn("blob:", re.search(r"worker-src ([^;]*)", policy).group(1))

    def test_images_come_from_data_blob_and_the_brand_route_only(self):
        """#98: img-src has no 'self' (so no other path of this server is an image source), only the brand route and the app icons' folder, under the Host
        asked for; a Host that is not this machine's adds nothing."""
        html = sv.with_boot(sv.PLACEHOLDER)
        img = lambda p: re.search(r"img-src ([^;]*)", p).group(1)
        self.assertEqual(img(sv.csp_policy(html)), "data: blob:")
        self.assertEqual(img(sv.csp_policy(html, "127.0.0.1:8766")), "data: blob: http://127.0.0.1:8766/assets/ http://127.0.0.1:8766/app/")
        self.assertEqual(img(sv.csp_policy(html, "[::1]:9")), "data: blob: http://[::1]:9/assets/ http://[::1]:9/app/")
        for host in ("evil.example", "127.0.0.1:8766 https://evil.example", "127.0.0.1;x", "", None):
            self.assertEqual(img(sv.csp_policy(html, host)), "data: blob:", repr(host))
        for host in ("localhost", f"localhost:{self.s.port}", f"[::1]:{self.s.port}"):
            _, msg, _ = self.s.ask("GET", "/", host=host)
            policy = next(p for p in msg.get_all("Content-Security-Policy") if p != "frame-ancestors 'none'")
            self.assertEqual(img(policy), f"data: blob: http://{host}/assets/ http://{host}/app/")

    def test_a_500_names_only_the_kind_of_fault(self):
        with mock.patch.object(self.s.httpd, "data_for", side_effect=RuntimeError("/Users/someone/secret")), \
                self.assertLogs("clark.server", "ERROR"):
            status, _, data = self.s.api("GET", "/api/data?project=DEMO")
        self.assertEqual((status, json.loads(data)), (500, {"ok": False, "message": SERVER_ERROR, "code": "server_error"}))

    def test_a_500_never_shows_the_class_the_fault_or_a_path_and_the_log_has_them(self):
        with mock.patch.object(self.s.httpd, "data_for", side_effect=RuntimeError("/Users/someone/secret")), \
                self.assertLogs("clark.server", "ERROR") as logged:
            status, _, data = self.s.api("GET", "/api/data?project=DEMO")
        text = data.decode()
        self.assertEqual(status, 500)
        for leak in ("RuntimeError", "/Users", "secret", "Traceback", ".py"):
            self.assertNotIn(leak, text)
        self.assertEqual(json.loads(text)["message"], SERVER_ERROR)
        self.assertIn("RuntimeError", "\n".join(logged.output), "the log names the class and keeps the stack")
        self.assertIn("/Users/someone/secret", "\n".join(logged.output))

    def test_every_error_reply_has_a_plain_message_and_a_stable_code(self):
        asks = [
            ("not_allowed", self.s.ask("GET", "/", host="evil.example")),
            ("not_allowed", self.s.ask("GET", "/api/data?project=DEMO")),
            ("not_found", self.s.ask("GET", "/nothing")),
            ("picture_not_found", self.s.ask("GET", "/assets/cover.png")),
            ("send_json", self.s.api("POST", "/api/echo", b"{}", ctype="text/plain")),
            ("bad_request", self.s.api("POST", "/api/echo", b"{not json")),
            ("length_required", self.s.api("POST", "/api/echo", extra={"Content-Type": "application/json"})),
            ("too_large", self.s.api("POST", "/api/echo", extra={"Content-Type": "application/json",
                                                                      "Content-Length": str(sv.BODY_LIMIT + 1)})),
            ("bad_project_code", self.s.api("GET", "/api/data?project=x")),
            ("project_not_found", self.s.api("GET", "/api/data?project=NOPE")),
        ]
        for code, (status, _, data) in asks:
            body = json.loads(data)
            self.assertGreaterEqual(status, 400, code)
            self.assertEqual(body["code"], code)
            self.assertEqual(body["message"], sv.MESSAGES[code])
            for jargon in ("Not allowed", "Bad request", "Send JSON", "Clark", "report editor", "Exception", "Error"):
                self.assertNotIn(jargon, body["message"], code)

    def test_no_python_version_is_sent(self):
        _, msg, _ = self.s.ask("GET", "/health")
        self.assertEqual(msg.get("Server").strip(), "clark")


def raw_reply(port, raw):
    """Send raw bytes and read the reply as (status, headers, body)."""
    with socket.create_connection((sv.HOST, port), timeout=10) as s:
        s.sendall(raw)
        data = b""
        while chunk := s.recv(65536):
            data += chunk
    head, _, body = data.partition(b"\r\n\r\n")
    lines = head.decode("iso-8859-1").split("\r\n")
    msg = http.client.parse_headers(io.BytesIO(("\r\n".join(lines[1:]) + "\r\n\r\n").encode("iso-8859-1")))
    return int(lines[0].split()[1]), msg, body


class BodyAndType(ServerTest):
    """Test 7."""

    def setUp(self):
        super().setUp()
        p = mock.patch.dict(sv.POST_ROUTES, {"/api/echo": echo})
        p.start()
        self.addCleanup(p.stop)

    def test_json_only(self):
        self.assertEqual(self.s.api("POST", "/api/echo", b'{"a": 1}')[0], 200)
        self.assertEqual(self.s.api("POST", "/api/echo", b'{"a": 1}', ctype="application/json; charset=utf-8")[0], 200)
        for ctype in ("text/plain", "application/jsonx", "text/json", "application/x-www-form-urlencoded",
                      "multipart/form-data; boundary=x", ""):
            self.assertEqual(self.s.api("POST", "/api/echo", b"{}", ctype=ctype)[0], 415, ctype)

    def test_the_body_limit(self):
        over = {sv.TOKEN_HEADER: sv.TOKEN, "Content-Type": "application/json", "Content-Length": str(sv.BODY_LIMIT + 1)}
        self.assertEqual(self.s.ask("POST", "/api/echo", over, b"{}")[0], 400, "refused from its length, before reading")
        fits = b'{"a": "' + b"x" * (sv.BODY_LIMIT - 20) + b'"}'
        self.assertEqual(self.s.api("POST", "/api/echo", fits)[0], 200)

    def test_bad_json_or_length_is_400(self):
        self.assertEqual(self.s.api("POST", "/api/echo", b"{not json")[0], 400)
        h = {sv.TOKEN_HEADER: sv.TOKEN, "Content-Type": "application/json", "Content-Length": "abc"}
        self.assertEqual(self.s.ask("POST", "/api/echo", h, b"{}")[0], 400)

    def test_no_length_or_chunked_is_411(self):
        h = {sv.TOKEN_HEADER: sv.TOKEN, "Content-Type": "application/json"}
        self.assertEqual(self.s.ask("POST", "/api/echo", h)[0], 411)
        self.assertEqual(self.s.ask("POST", "/api/echo", {**h, "Transfer-Encoding": "chunked"}, b"2\r\n{}\r\n0\r\n\r\n")[0],
                         411)

    def test_an_unknown_post_route_is_404_after_the_checks(self):
        self.assertEqual(self.s.api("POST", "/api/nothing", b"{}")[0], 404)
        self.assertEqual(self.s.api("POST", "/api/nothing", b"{}", token="wrong")[0], 403)


class Health(ServerTest):
    """Test 8."""

    def test_health_says_only_ok(self):
        status, msg, data = self.s.ask("GET", "/health")
        self.assertEqual((status, data), (200, b'{"ok": true}'))

    def test_health_says_the_version_it_runs(self):
        """Issue 745: with a version given (as __main__ does), /health adds it and nothing else; the status and "ok" are as before."""
        with mock.patch.object(sv, "VERSION", "7.8.9"):
            status, _, data = self.s.ask("GET", "/health")
        self.assertEqual((status, json.loads(data)), (200, {"ok": True, "version": "7.8.9"}))

    def test_health_version_leaks_no_path(self):
        with mock.patch.object(sv, "VERSION", "7.8.9"), mock.patch.object(sv, "DATA_MARK", appfiles.data_mark("/some/folder")):
            data = self.s.ask("GET", "/health", {"X-Clark-Data": sv.DATA_MARK})[2].decode()
        self.assertEqual(set(json.loads(data)), {"ok", "version", "this_data"})
        self.assertNotIn("/some/folder", data)
        self.assertNotIn(str(ROOT), data)

    def test_main_gives_the_server_its_version(self):
        src = (ROOT / "src" / "clark" / "__main__.py").read_text(encoding="utf-8")
        self.assertIn("server.set_version(__version__)", src)


class OpenRoutes(ServerTest):
    """#71: exactly six fixed files answer without the token (design-71-launcher.md, section 1); everything else still needs it."""
    SIX = {"/manifest.webmanifest", "/sw.js", "/offline", "/app/icon-192.png", "/app/icon-512.png", "/app/icon-maskable-512.png"}

    def setUp(self):
        patch = mock.patch.dict(sv.OPEN_GET_ROUTES, appfiles.open_files())      # what __main__ gives the server
        patch.start()
        self.addCleanup(patch.stop)
        super().setUp()

    def test_the_server_alone_opens_nothing_and_main_gives_it_the_six(self):
        with mock.patch.dict(sv.OPEN_GET_ROUTES, clear=True):
            self.assertEqual(self.s.ask("GET", "/sw.js")[0], 404)
            sv.set_open_files(appfiles.open_files())
            self.assertEqual(set(sv.OPEN_GET_ROUTES), self.SIX)
        src = (ROOT / "src" / "clark" / "__main__.py").read_text(encoding="utf-8")
        self.assertIn("server.set_open_files(appfiles.open_files())", src)

    def test_open_routes_are_exactly_these(self):
        self.assertEqual(set(sv.OPEN_GET_ROUTES), self.SIX)
        for path in sorted(self.SIX):
            with self.subTest(path=path):
                status, msg, data = self.s.ask("GET", path)                    # no token at all
                self.assertEqual(status, 200)
                self.assertEqual(data, sv.OPEN_GET_ROUTES[path][0])
                self.assertEqual(self.s.ask("GET", path + "?v=1")[0], 200, "a query on an icon is dropped")
                self.assertEqual(self.s.ask("GET", path, host="evil.example")[0], 403, "the Host is checked")
                self.assertEqual(self.s.ask("GET", path, host=None)[0], 403)
                self.assertEqual(self.s.ask("OPTIONS", path)[0], 403)
                self.assertNotEqual(self.s.api("POST", path, b"{}")[0], 200, "GET only")
                self.assertEqual(self.s.ask("POST", path, {"Content-Type": "application/json", "Content-Length": "2"}, b"{}")[0], 403,
                                 "a POST without the token is refused as everywhere")
                for h in SECURITY:
                    self.assertEqual(len(msg.get_all(h) or []), 1, f"{h} once on {path}")

    def test_everything_else_still_needs_the_token(self):
        for path in ("/app/x", "/app/", "/app", "/app/../health", "/app/icon-192.png/", "/app/icon-192.png.bak", "/offline/", "/sw.js/",
                     "/OFFLINE", "/Sw.js", "/manifest.json", "/manifest.webmanifest/", "/%73w.js", "/sw.js%00",
                     "/app/%2e%2e/health", "/api/projects", "/api/data?project=DEMO", "/api/here", "/favicon.ico", "/app/sw.js"):
            with self.subTest(path=path):
                status, _, data = self.s.ask("GET", path)
                self.assertIn(status, (403, 404))
                self.assertNotIn(b"clark-boot", data)
                if path.startswith("/api/"):
                    self.assertEqual(status, 403, "an API path without the token is 403")
                else:
                    self.assertEqual(status, 404, "a path that is not one of the six is not found")
        self.assertEqual(self.s.api("GET", "/app/x")[0], 404, "a token does not make a path under /app/ a route")

    def test_open_routes_are_fixed_bytes(self):
        first = {p: self.s.ask("GET", p)[2] for p in self.SIX}
        with mock.patch.object(sv, "TOKEN", "n" * len(sv.TOKEN)):               # a restart
            second = {p: self.s.ask("GET", p, {sv.TOKEN_HEADER: "ignored"})[2] for p in self.SIX}
        self.assertEqual(first, second)
        for path, data in first.items():
            self.assertNotIn(sv.TOKEN.encode(), data, path)

    def test_types_and_the_workers_own_policy(self):
        types = {p: self.s.ask("GET", p)[1] for p in self.SIX}
        self.assertTrue(types["/manifest.webmanifest"]["Content-Type"].startswith("application/manifest+json"))
        self.assertTrue(types["/sw.js"]["Content-Type"].startswith("text/javascript"))
        self.assertTrue(types["/offline"]["Content-Type"].startswith("text/html"))
        self.assertTrue(types["/app/icon-512.png"]["Content-Type"].startswith("image/png"))
        self.assertIn("default-src 'none'; connect-src 'self'", types["/sw.js"].get_all("Content-Security-Policy"))
        self.assertIsNone(types["/sw.js"]["Service-Worker-Allowed"], "the worker's scope is / and cannot be wider")
        self.assertTrue(any(v.startswith("default-src 'self'") for v in types["/offline"].get_all("Content-Security-Policy")),
                        "the offline page carries the page policy")

    def test_a_fault_in_an_open_file_is_the_one_500(self):
        with mock.patch.dict(sv.OPEN_GET_ROUTES, {"/sw.js": (None, "text/javascript", {})}), self.assertLogs("clark.server", "ERROR"):
            self.assertEqual(self.s.ask("GET", "/sw.js")[0], 500)


class HealthMark(ServerTest):
    """#71: the data mark on /health, only when asked with X-Clark-Data (test 8 above is unchanged)."""

    def setUp(self):
        super().setUp()
        patch = mock.patch.object(sv, "DATA_MARK", appfiles.data_mark("/some/folder"))
        patch.start()
        self.addCleanup(patch.stop)

    def test_health_mark_only_when_asked(self):
        mark = appfiles.data_mark("/some/folder")
        for headers, want in (({}, {"ok": True}), ({"X-Clark-Data": ""}, {"ok": True}),
                              ({"X-Clark-Data": mark}, {"ok": True, "this_data": True}),
                              ({"X-Clark-Data": "0" * 16}, {"ok": True, "this_data": False}),
                              ({"X-Clark-Data": mark.upper()}, {"ok": True, "this_data": False})):
            with self.subTest(headers=headers):
                status, _, data = self.s.ask("GET", "/health", headers)
                self.assertEqual((status, json.loads(data)), (200, want))
        self.assertEqual(self.s.ask("GET", "/health")[2], b'{"ok": true}', "a plain call is exactly as before")

    def test_a_server_with_no_mark_never_says_yes(self):
        with mock.patch.object(sv, "DATA_MARK", None):
            self.assertEqual(json.loads(self.s.ask("GET", "/health", {"X-Clark-Data": "None"})[2]), {"ok": True, "this_data": False})
            self.assertEqual(json.loads(self.s.ask("GET", "/health", {"X-Clark-Data": "x"})[2])["this_data"], False)

    def test_the_mark_is_a_hash_and_the_host_is_still_checked(self):
        self.assertEqual(self.s.ask("GET", "/health", {"X-Clark-Data": sv.DATA_MARK}, host="evil.example")[0], 403)
        self.assertEqual(self.s.ask("OPTIONS", "/health", {"X-Clark-Data": sv.DATA_MARK})[0], 403)
        self.assertNotIn("/some/folder", self.s.ask("GET", "/health", {"X-Clark-Data": sv.DATA_MARK})[2].decode())

    def test_main_gives_the_server_the_mark_of_its_data_folder(self):
        src = (ROOT / "src" / "clark" / "__main__.py").read_text(encoding="utf-8")
        self.assertIn("server.set_data_mark(appfiles.data_mark(store.path.parent))", src)


def free_port():
    with socket.socket() as s:
        s.bind((sv.HOST, 0))
        return s.getsockname()[1]


class Here(ServerTest):
    """#71: POST /api/here and the idle stop. /api/here is outside POST_ROUTES (test_the_post_routes_are_exactly_the_listed_ones
    stays as it is), so the token checks the Token class makes for the table are made here for it."""

    def test_here_needs_the_token_and_the_dispatcher_checks(self):
        r = "/api/here"
        self.assertEqual(self.s.ask("POST", r, {"Content-Type": "application/json", "Content-Length": "2"}, b"{}")[0], 403)
        self.assertEqual(self.s.api("POST", r, b"{}", token="wrong")[0], 403)
        self.assertEqual(self.s.api("POST", r, b"{}", token="")[0], 403)
        old = sv.TOKEN
        with mock.patch.object(sv, "TOKEN", "n" * len(old)):
            status, _, data = self.s.api("POST", r, b"{}", token=old)
            self.assertEqual((status, json.loads(data)["code"]), (403, "stale"))
        self.assertEqual(self.s.api("POST", r, b"{}", host="evil.example")[0], 403)
        self.assertEqual(self.s.api("POST", r, b"{}", extra={"Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.s.api("POST", r, b"{}", ctype="text/plain")[0], 415)
        self.assertEqual(self.s.api("POST", r, b"{not json")[0], 400)
        self.assertEqual(self.s.ask("POST", r, {sv.TOKEN_HEADER: sv.TOKEN, "Content-Type": "application/json"})[0], 411)
        self.assertEqual(self.s.ask("OPTIONS", r)[0], 403)
        self.assertEqual(self.s.api("GET", r)[0], 404, "GET only: /api/here is not a GET route")
        self.assertEqual(self.s.api("POST", r, b"{}")[0], 200)
        self.assertEqual(json.loads(self.s.api("POST", r, b"{}")[2]), {"ok": True})

    def test_here_and_the_page_count_but_health_and_the_open_files_do_not(self):
        clock = [0.0]
        watch = idle.Idle(stop_after=60, clock=lambda: clock[0])
        with mock.patch.object(sv, "IDLE", watch), mock.patch.dict(sv.OPEN_GET_ROUTES, appfiles.open_files()):
            for do, counts in ((lambda: self.s.ask("GET", "/health"), False), (lambda: self.s.ask("GET", "/sw.js"), False),
                               (lambda: self.s.ask("GET", "/api/projects", {sv.TOKEN_HEADER: sv.TOKEN}), False),
                               (lambda: self.s.api("POST", "/api/here", b"{}"), True), (lambda: self.s.ask("GET", "/"), True)):
                clock[0] += 30
                watch.last = 0.0 if not counts else watch.last
                before = watch.last
                do()
                self.assertEqual(watch.last != before, counts)
                if counts:
                    self.assertEqual(watch.last, clock[0])

    def test_here_without_the_watch_is_fine_and_is_not_logged(self):
        seen = []
        handler = type("Seen", (__import__("logging").Handler,), {"emit": lambda self, record: seen.append(record.getMessage())})()
        sv.LOG.addHandler(handler)
        sv.LOG.setLevel("INFO")
        self.addCleanup(sv.LOG.removeHandler, handler)
        with mock.patch.object(sv, "IDLE", None):
            self.assertEqual(self.s.api("POST", "/api/here", b"{}")[0], 200)
            self.assertEqual(self.s.api("POST", "/api/change", b"{}")[0], 503)       # a call that is logged, so the handler works
        self.assertEqual(seen, ["POST /api/change"])

    def serving(self, watch, hold=None):
        """serve() in a thread on a free port with `watch`; (port, thread, output). `hold` is an extra POST route that waits."""
        port, out = free_port(), io.StringIO()
        p = mock.patch.object(sv, "IDLE", watch)
        p.start()
        self.addCleanup(p.stop)
        t = threading.Thread(target=lambda: self.codes.append(sv.serve(port=port, out=out, err=io.StringIO())), daemon=True)
        self.codes = []
        t.start()
        for _ in range(100):
            try:
                socket.create_connection((sv.HOST, port), timeout=1).close()
                break
            except OSError:
                time.sleep(0.05)
        return port, t, out

    def test_idle_stop(self):
        port, t, out = self.serving(idle.Idle(stop_after=0.4, check=0.05))
        t.join(10)
        self.assertFalse(t.is_alive(), "a launcher-started server stops when no page says it is here")
        self.assertEqual(self.codes, [0])
        self.assertIn("No clark window has been open", out.getvalue())

    def test_a_page_that_keeps_saying_here_keeps_it_running(self):
        port, t, _ = self.serving(idle.Idle(stop_after=0.5, check=0.05))
        end = time.time() + 1.5
        while time.time() < end:
            c = http.client.HTTPConnection(sv.HOST, port, timeout=5)
            c.request("POST", "/api/here", b"{}", {sv.TOKEN_HEADER: sv.TOKEN, "Content-Type": "application/json", "Content-Length": "2"})
            self.assertEqual(c.getresponse().status, 200)
            c.close()
            time.sleep(0.1)
        self.assertTrue(t.is_alive())
        t.join(10)
        self.assertFalse(t.is_alive(), "and it stops once the page stops")

    def test_idle_stop_waits_for_a_running_post(self):
        started, release = threading.Event(), threading.Event()

        def slow(handler, req):
            started.set()
            release.wait(10)
            return handler.send(200, {"ok": True})
        with mock.patch.dict(sv.POST_ROUTES, {"/api/slow": slow}):
            port, t, _ = self.serving(idle.Idle(stop_after=0.3, check=0.05))
            c = http.client.HTTPConnection(sv.HOST, port, timeout=15)
            threading.Thread(target=lambda: (c.request("POST", "/api/slow", b"{}", {sv.TOKEN_HEADER: sv.TOKEN, "Content-Type": "application/json",
                                                                                   "Content-Length": "2"}), c.getresponse().read()), daemon=True).start()
            self.assertTrue(started.wait(10))
            self.assertTrue(sv.busy())
            time.sleep(1.0)
            self.assertTrue(t.is_alive(), "a running job keeps the server up, quiet for longer than the limit")
            release.set()
            t.join(10)
            self.assertFalse(t.is_alive(), "and it stops after the job")
            self.assertFalse(sv.busy())

    def test_a_stranger_cannot_hold_off_the_stop_by_asking_for_the_page(self):
        clock = [0.0]
        watch = idle.Idle(stop_after=60, clock=lambda: clock[0])
        with mock.patch.object(sv, "IDLE", watch):
            for headers, counts in (({}, True), ({"Sec-Fetch-Site": "none"}, True), ({"Sec-Fetch-Site": "same-origin"}, True),
                                    ({"Sec-Fetch-Site": "cross-site"}, False), ({"Sec-Fetch-Site": "same-site"}, False),
                                    ({"Sec-Fetch-Site": ""}, False), ({"Sec-Fetch-Site": "  "}, False),
                                    ({"Origin": "https://evil.example"}, False),
                                    ({"Origin": "https://evil.example", "Sec-Fetch-Site": "same-origin"}, False),
                                    ({"Origin": f"http://127.0.0.1:{self.s.port}"}, True)):
                clock[0] += 30
                watch.last = 0.0
                status = self.s.ask("GET", "/", headers)[0]
                self.assertEqual(status, 200, headers)
                self.assertEqual(watch.last != 0.0, counts, headers)

    def test_stopping_waits_for_a_post_that_began_just_before(self):
        started, release = threading.Event(), threading.Event()

        def slow(handler, req):
            started.set()
            release.wait(10)
            return handler.send(200, {"ok": True})
        watch = idle.Idle(stop_after=0.3, check=0.05)
        gate = threading.Event()
        orig_due = watch.due

        def due(busy=False):         # the watch looked a moment before the job was counted: it sees "not busy"
            return orig_due(False) if gate.is_set() else False
        watch.due = due
        with mock.patch.dict(sv.POST_ROUTES, {"/api/slow": slow}):
            port, t, _ = self.serving(watch)
            c = http.client.HTTPConnection(sv.HOST, port, timeout=15)
            threading.Thread(target=lambda: (c.request("POST", "/api/slow", b"{}", {sv.TOKEN_HEADER: sv.TOKEN, "Content-Type": "application/json",
                                                                                   "Content-Length": "2"}), c.getresponse().read()), daemon=True).start()
            self.assertTrue(started.wait(10))
            gate.set()
            time.sleep(1.0)
            self.assertTrue(t.is_alive(), "the server does not leave while a job that began before the stop is still running")
            release.set()
            t.join(10)
            self.assertFalse(t.is_alive())
            self.assertEqual(self.codes, [0])

    def test_a_failing_post_is_not_left_counted(self):
        def broken(handler, req):
            raise RuntimeError("x")
        with mock.patch.dict(sv.POST_ROUTES, {"/api/broken": broken}), self.assertLogs("clark.server", "ERROR"):
            self.assertEqual(self.s.api("POST", "/api/broken", b"{}")[0], 500)
        self.wait_until(sv.busy, False, "a failing POST is not left counted as a running job")
        self.assertEqual(self.s.api("POST", "/api/here", b"{}")[0], 200)
        self.assertFalse(sv.busy(), "/api/here is not counted as a job")

    def test_hand_started_server_never_stops(self):
        port, t, _ = self.serving(None)
        time.sleep(1.0)
        self.assertTrue(t.is_alive())
        c = http.client.HTTPConnection(sv.HOST, port, timeout=5)
        c.request("GET", "/health")
        self.assertEqual(c.getresponse().status, 200)
        c.close()

    def test_main_starts_the_watch_only_when_launched(self):
        import clark.__main__ as cm
        seen = []
        with mock.patch.object(sv, "set_idle", side_effect=seen.append), tempfile.TemporaryDirectory() as tmp:
            for env, want in (({"CLARK_LAUNCHED": "1", "CLARK_STOP_AFTER": "7"}, True), ({}, False), ({"CLARK_LAUNCHED": "0"}, False),
                              ({"CLARK_LAUNCHED": "yes"}, False)):
                seen.clear()
                code = cm.main(["--demo", "--port", str(free_port())], out=io.StringIO(), err=io.StringIO(), environ=env, serve=lambda **kw: 0)
                self.assertEqual(code, 0)
                self.assertEqual(len(seen), 1)
                self.assertEqual(isinstance(seen[0], idle.Idle), want, env)
                if want:
                    self.assertEqual(seen[0].stop_after, 7.0)


class Data(ServerTest):
    def test_one_project(self):
        status, _, data = self.s.api("GET", "/api/data?project=DEMO")
        self.assertEqual((status, json.loads(data)), (200, {"ok": True, "project": "DEMO", "data": DEMO["DEMO"]}))

    def test_a_malformed_code_is_400_and_an_unknown_one_404(self):
        for code in ("", "DE", "demo", "DEMO1234", "DE-MO", "1DEMO", "DEMO%20"):
            self.assertEqual(self.s.api("GET", f"/api/data?project={code}")[0], 400, code)
        self.assertEqual(self.s.api("GET", "/api/data")[0], 400)
        self.assertEqual(self.s.api("GET", "/api/data?project=NOPE")[0], 404)


class ProjectList(ServerTest):
    """GET /api/projects: what the page needs to choose a project (the #36 finding)."""

    def test_the_list_has_only_a_code_and_a_name(self):
        status, msg, data = self.s.api("GET", "/api/projects")
        self.assertEqual((status, json.loads(data)), (200, {"ok": True, "projects": [
            {"code": "DEMO", "name": "Demo programme"}, {"code": "ABC", "name": "ABC"}]}))
        self.assertNotIn(b"client_name", data)
        self.assertEqual(msg.get_all("Cache-Control"), ["no-store"])

    def test_an_open_count_passes_through_only_as_a_plain_count(self):
        """#439: the switcher says how many work items are open. A count the list gives (a whole number, 0 or more) is passed on; anything
        else (text, a negative, a float, a bool) is left out, and nothing else of the row goes."""
        rows = [{"code": "AAA", "name": "A", "open": 3, "client_name": "no"}, {"code": "BBB", "name": "B", "open": 0},
                {"code": "CCC", "name": "C", "open": "7"}, {"code": "DDD", "name": "D", "open": -1}, {"code": "EEE", "name": "E", "open": 2.5},
                {"code": "FFF", "name": "F", "open": True}]
        s = Running(projects=lambda archived=False: rows)
        self.addCleanup(s.close)
        self.assertEqual(json.loads(s.api("GET", "/api/projects")[2])["projects"],
                         [{"code": "AAA", "name": "A", "open": 3}, {"code": "BBB", "name": "B", "open": 0}, {"code": "CCC", "name": "C"},
                          {"code": "DDD", "name": "D"}, {"code": "EEE", "name": "E"}, {"code": "FFF", "name": "F"}])

    def test_it_needs_the_token_and_this_machine(self):
        self.assertEqual(self.s.ask("GET", "/api/projects")[0], 403)
        self.assertEqual(self.s.api("GET", "/api/projects", token="wrong")[0], 403)
        self.assertEqual(self.s.api("GET", "/api/projects", extra={})[0], 200)
        status, _, _ = self.s.ask("GET", "/api/projects", {sv.TOKEN_HEADER: sv.TOKEN}, host="evil.example")
        self.assertEqual(status, 403)

    def test_odd_rows_are_skipped_and_the_list_is_capped(self):
        rows = [{"code": "OK1", "name": "Fine"}, {"code": "ab"}, {"code": "TOOLONG99", "name": "x"}, {"name": "no code"},
                "not a dict", None, {"code": "NONAME"}, {"code": "BAD-1", "name": "dash"}, {"code": "<B>", "name": "tag"}]
        s = Running(projects=lambda archived=False: rows)
        self.addCleanup(s.close)
        self.assertEqual(json.loads(s.api("GET", "/api/projects")[2])["projects"],
                         [{"code": "OK1", "name": "Fine"}, {"code": "NONAME", "name": "NONAME"}])
        many = [{"code": f"P{n:03d}", "name": f"Project {n}"} for n in range(800)]
        s2 = Running(projects=lambda archived=False: many)
        self.addCleanup(s2.close)
        got = json.loads(s2.api("GET", "/api/projects")[2])["projects"]
        self.assertEqual((len(got), got[0]["code"], got[-1]["code"]), (sv.PROJECT_LIST_LIMIT, "P000", "P499"))

    def test_a_name_is_text_and_at_most_200_characters(self):
        rows = [{"code": "LONG", "name": "n" * 500}, {"code": "NUM", "name": 12345}, {"code": "BLANK", "name": "   "},
                {"code": "LST", "name": ["a", "b"]}]
        s = Running(projects=lambda archived=False: rows)
        self.addCleanup(s.close)
        got = json.loads(s.api("GET", "/api/projects")[2])["projects"]
        self.assertEqual(got, [{"code": "LONG", "name": "n" * 200}, {"code": "NUM", "name": "NUM"},
                               {"code": "BLANK", "name": "BLANK"}, {"code": "LST", "name": "LST"}])

    def test_no_projects_is_an_empty_list(self):
        s = Running(projects=lambda archived=False: [])
        self.addCleanup(s.close)
        self.assertEqual(json.loads(s.api("GET", "/api/projects")[2]), {"ok": True, "projects": []})

    def test_a_fault_names_only_its_kind(self):
        def broken():
            raise RuntimeError("/Users/someone/secret")
        s = Running(projects=broken)
        self.addCleanup(s.close)
        with self.assertLogs("clark.server", "ERROR"):
            status, _, data = s.api("GET", "/api/projects")
        self.assertEqual((status, json.loads(data)), (500, {"ok": False, "message": SERVER_ERROR, "code": "server_error"}))

    def test_a_post_to_it_is_not_a_route(self):
        self.assertEqual(self.s.api("POST", "/api/projects", b"{}")[0], 404)


class CspReport(ServerTest):
    """/csp-report: creaite's limits, loopback only, and what is logged."""

    def test_a_report_is_logged_as_blocked_by_kind_only(self):
        body = b'{"csp-report": {"effective-directive": "script-src-elem", "blocked-uri": "https://evil.example/x.js"}}'
        with mock.patch.dict(sv.CSP_REPORTS, since=time.time(), n=0, dropped=0), \
                self.assertLogs("clark.server", "INFO") as logs:
            self.assertEqual(self.report(body)[0], 204)
        self.assertEqual(logs.output, ["INFO:clark.server:script policy blocked: script-src-elem external"])

    def test_limits(self):
        self.assertEqual((sv.CSP_REPORT_LIMIT, sv.CSP_REPORT_WINDOW, sv.CSP_REPORT_BYTES), (60, 60.0, 16 * 1024))
        self.assertEqual(self.report(b"{" + b" " * sv.CSP_REPORT_BYTES + b"}")[0], 413)
        self.assertEqual(self.report(b"{}", ctype="text/plain")[0], 415)
        self.assertEqual(self.report(b"{not json")[0], 400)
        with mock.patch.dict(sv.CSP_REPORTS, since=time.time(), n=0, dropped=0):
            self.assertEqual(sv.csp_take(59), 59)
            self.assertEqual(sv.csp_take(3), 1)
            self.assertEqual(sv.csp_take(1), 0)
            self.assertEqual(sv.CSP_REPORTS["dropped"], 3)

    def test_only_from_this_machine_s_page(self):
        body = b"{}"
        self.assertEqual(self.report(body, host="evil.example")[0], 403)
        self.assertEqual(self.report(body, extra={"Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.report(body, extra={"Sec-Fetch-Site": "cross-site"})[0], 403)
        self.assertEqual(self.report(body, extra={"Origin": f"http://127.0.0.1:{self.s.port}"})[0], 204)

    def test_chunked_is_411(self):
        h = {"Content-Type": "application/csp-report", "Transfer-Encoding": "chunked"}
        self.assertEqual(self.s.ask("POST", sv.CSP_REPORT_ROUTE, h, b"2\r\n{}\r\n0\r\n\r\n")[0], 411)


class RobustReplies(ServerTest):
    """The Full review's MEDIUM and LOWs: every bad request gets a reply with the headers, and nothing holds a thread."""

    def test_a_request_line_that_doesn_t_parse_gets_a_reply_with_the_headers(self):
        for raw in (b"GARBAGE\r\n\r\n", b"GET / HTTP/9.9\r\n\r\n", b"GET /" + b"a" * 70000 + b" HTTP/1.1\r\n\r\n",
                    b"GET / HTTP/1.1 extra\r\n\r\n"):
            status, msg, _ = raw_reply(self.s.port, raw)
            self.assertIn(status, (400, 414, 505), raw[:20])
            for header in SECURITY:
                self.assertEqual(len(msg.get_all(header) or []), 1, f"{raw[:20]}: {header}")

    def test_a_request_with_no_version_gets_a_reply_and_never_a_traceback(self):
        """`GET /` with no HTTP version has no parsed headers (Python 3.15 gives a dict): the Host check refuses it."""
        for raw in (b"GET /\r\n\r\n", b"GET /health\r\n\r\n", b"GET /api/data?project=DEMO\r\n\r\n"):
            with mock.patch("sys.stderr", io.StringIO()) as err:
                with socket.create_connection((sv.HOST, self.s.port), timeout=5) as c:
                    c.sendall(raw)
                    data = b""
                    while chunk := c.recv(65536):
                        data += chunk
            self.assertIn(b'"ok": false', data, raw)
            self.assertNotIn("Traceback", err.getvalue(), raw)
        self.assertEqual(self.s.ask("GET", "/health")[0], 200, "the server still answers")

    def test_deeply_nested_json_always_gets_a_reply(self):
        """16,000 levels: Python 3.9 raises RecursionError (answered 400); a newer decoder may read it (200). Never silence."""
        with mock.patch.dict(sv.POST_ROUTES, {"/api/echo": lambda h, r: h.send(200, {"ok": True})}):
            deep = b"[" * 16000 + b"]" * 16000
            status, msg, _ = self.s.api("POST", "/api/echo", deep)
            self.assertIn(status, (200, 400))
            self.assertEqual(msg.get_all("Cache-Control"), ["no-store"])
            self.assertIn(self.report(b'{"csp-report": ' + b"[" * 5000 + b"]" * 5000 + b"}")[0], (204, 400))

    def test_a_recursion_error_while_reading_json_is_400(self):
        with mock.patch.dict(sv.POST_ROUTES, {"/api/echo": echo}), \
                mock.patch.object(sv.json, "loads", side_effect=RecursionError):
            self.assertEqual(self.s.api("POST", "/api/echo", b"[[]]")[0], 400)
            self.assertEqual(self.report(b"[[]]", ctype="application/json")[0], 400)

    def test_a_second_host_or_content_length_is_400(self):
        raw = (f"GET /health HTTP/1.1\r\nHost: 127.0.0.1:{self.s.port}\r\nHost: evil.example\r\n\r\n").encode()
        self.assertEqual(raw_reply(self.s.port, raw)[0], 400)
        raw = (f"POST /api/echo HTTP/1.1\r\nHost: 127.0.0.1:{self.s.port}\r\n{sv.TOKEN_HEADER}: {sv.TOKEN}\r\n"
               "Content-Type: application/json\r\nContent-Length: 2\r\nContent-Length: 9\r\n\r\n{}").encode()
        self.assertEqual(raw_reply(self.s.port, raw)[0], 400)
        raw = (f"POST /csp-report HTTP/1.1\r\nHost: 127.0.0.1:{self.s.port}\r\nContent-Type: application/csp-report\r\n"
               "Content-Length: 2\r\nContent-Length: 2\r\n\r\n{}").encode()
        self.assertEqual(raw_reply(self.s.port, raw)[0], 400)

    def test_an_idle_connection_is_let_go_by_the_timeout(self):
        self.assertEqual(sv.Handler.timeout, 30)
        with mock.patch.object(sv.Handler, "timeout", 0.5), socket.create_connection((sv.HOST, self.s.port)) as c:
            c.sendall(b"POST /csp-report HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 50\r\n")   # half-sent
            c.settimeout(25)
            t0 = time.time()
            try:
                c.recv(65536)
            except ConnectionResetError:
                pass
            self.assertLess(time.time() - t0, 20, "the server let go well inside 25 s, far short of its 30 s default")


class Port(unittest.TestCase):
    def test_a_port_in_use_is_one_plain_line(self):
        with socket.socket() as taken:
            taken.bind((sv.HOST, 0))
            taken.listen()
            err = io.StringIO()
            self.assertEqual(sv.serve(port=taken.getsockname()[1], out=io.StringIO(), err=err), 1)
        self.assertEqual(err.getvalue(), sv.PORT_TAKEN + "\n")
        self.assertEqual(sv.PORT_TAKEN, "Nothing was started: clark is already open in another window, or another program is using the "
                                        "connection it needs. Close the other window or program, then start clark again.")
        self.assertNotIn("Port", err.getvalue())
        self.assertNotIn("--port", err.getvalue(), "no port number and no other command: one next step")

    def test_the_port_setting(self):
        with mock.patch.dict(os.environ, {"CLARK_PORT": ""}):
            self.assertEqual(sv.port_setting(), 8766)
        with mock.patch.dict(os.environ, {"CLARK_PORT": "9123"}):
            self.assertEqual(sv.port_setting(), 9123)


class Record(unittest.TestCase):
    """Test 9."""

    def test_the_copy_is_recorded(self):
        rows = [l for l in (ROOT / "docs" / "REUSE-FROM-CREAITE.md").read_text(encoding="utf-8").splitlines()
                if "live_server.py" in l and "v2.6.9 `db5adb2`" in l]
        self.assertEqual(len(rows), 1)
        for name in ("LocalServer", "host_name", "host_ok", "authorised", "do_OPTIONS", "SECURITY_HEADERS", "end_headers",
                     "send", "body", "csp_sha", "csp_hashes", "csp_policy", "csp_report_route", "/health",
                     "copied from report-only, sent enforced, worker-src cut"):
            self.assertIn(name, rows[0])


PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>Policy test</title></head><body>
<p id="own">waiting</p>
<script>
document.getElementById("own").textContent = "ran";
var s = document.createElement("script"); s.textContent = "window.injected = 1"; document.body.appendChild(s);
var t = document.createElement("script"); t.src = "https://example.com/outside.js"; document.body.appendChild(t);
</script>
<img src="data:," onerror="window.handler = 1" onload="window.handler = 1">
</body></html>"""


class RealBrowser(unittest.TestCase):
    """Test 6, required: in headless Chrome, the page's own script runs; an injected inline script, an outside script and
    an inline handler are blocked; and /csp-report hears of it. (#35 runs this again against the real bundle.)"""

    def test_the_policy_blocks_in_a_real_browser(self):
        self.assertTrue(Path(CHROME).is_file(), f"Chrome is needed for the required browser test: set CLARK_CHROME, or put google-chrome or chromium on the PATH ({CHROME!r})")
        s = Running(page_html=lambda: PAGE)
        self.addCleanup(s.close)
        blocked = []
        handler = _Collect(blocked)
        sv.LOG.addHandler(handler)
        sv.LOG.setLevel("INFO")
        self.addCleanup(sv.LOG.removeHandler, handler)
        with mock.patch.dict(sv.CSP_REPORTS, since=time.time(), n=0, dropped=0):
            with chrome() as cdp:
                tid = next(t["targetId"] for t in cdp.call("Target.getTargets")["targetInfos"] if t["type"] == "page")
                sid = cdp.call("Target.attachToTarget", {"targetId": tid, "flatten": True})["sessionId"]
                cdp.call("Page.navigate", {"url": f"http://127.0.0.1:{s.port}/"}, sid)
                state = wait(lambda: cdp.js("document.getElementById('own') && document.getElementById('own').textContent",
                                            sid) == "ran")
                self.assertTrue(state, "the page's own, hashed script ran")
                self.assertTrue(wait(lambda: len(blocked) >= 2, 10), f"reports reached /csp-report: {blocked}")
                found = cdp.js("[window.injected === undefined, window.handler === undefined]", sid)
        self.assertEqual(found, [True, True], "the injected script and the inline handler were blocked")
        self.assertTrue(any("script-src" in b and "inline" in b for b in blocked), blocked)
        self.assertTrue(any("external" in b for b in blocked), blocked)


class _Collect(__import__("logging").Handler):
    def __init__(self, into):
        super().__init__()
        self.into = into

    def emit(self, record):
        if "blocked" in record.getMessage():
            self.into.append(record.getMessage())


def wait(check, seconds=15):
    """True once check() is true, polling every 50 ms for up to `seconds`. A check that reads a page which is navigating at that
    moment gets Chrome's "Inspected target navigated or closed": that poll counts as not yet (a page that never settles still
    ends as False at the limit). Any other error is the test's and is raised."""
    t0 = time.time()
    while time.time() - t0 < seconds:
        try:
            if check():
                return True
        except RuntimeError as e:
            if "navigated or closed" not in str(e):
                raise
        time.sleep(0.05)       # was 0.2: a condition that turns true a moment after the first look cost a fifth of a second
    return False


def load_seconds(load=None, cpus=None):
    """The limit for a wait that starts Chrome or waits on a slide-in: 15 s on an idle box, 45 s when the 1-minute load is at the CPU count
    (row 1767). Pass it as wait(check, load_seconds()); wait's own default stays 15 s."""
    load = os.getloadavg()[0] if load is None else load
    return 15 + 30 * min(1.0, load / (cpus or os.cpu_count() or 1))


def restore_done(page, sid=None, seconds=15):
    """Wait until the router's place restore (router.js restore(), up to 120 frames after a hash move, puts the page back to its saved scroll
    and undoes a scroll the test made) has ended: it clears overflow-anchor on <html> when it is done. `page` is a cdp client (with its sid) or a
    page helper with .cdp and .sid (Pg in test_publish_dialog)."""
    cdp, sid = (page.cdp, page.sid) if sid is None else (page, sid)
    if not wait(lambda: cdp.js("document.documentElement.style.overflowAnchor === ''", sid), seconds):
        raise AssertionError("the page's place restore has finished: it had not after %s s" % seconds)


def wait_toast(read, seconds=10):
    """The text of the toast a page test is about to read: waits (up to `seconds`) for `read()` to give something, then returns the text
    that wait saw (not a second read, which could find the toast gone). A slow runner paints a toast late. Fails with a plain
    message if none appears. It does not tell an old toast from a new one: clear the old one first when that matters."""
    seen = []

    def check():
        text = read()
        if text:
            seen.append(text)
        return bool(text)

    if not wait(check, seconds):
        raise AssertionError(f"no toast appeared within {seconds} s")
    return seen[-1]


class WaitHelper(unittest.TestCase):
    def test_wait_limit_scales_with_load_and_default_is_15(self):
        import inspect
        self.assertEqual(inspect.signature(wait).parameters["seconds"].default, 15, "the default limit stays 15 s")
        self.assertEqual(load_seconds(load=0.0, cpus=8), 15, "idle box: 15 s")
        self.assertEqual(load_seconds(load=8.0, cpus=8), 45, "loaded box (load at the CPU count): 45 s")
        self.assertEqual(load_seconds(load=40.0, cpus=8), 45, "more load than that does not lengthen it")
        self.assertEqual(load_seconds(load=4.0, cpus=8), 30, "half loaded: halfway")


class WaitPolls(unittest.TestCase):
    """wait needs no browser: it is given the function that reads the page."""

    def test_a_poll_made_while_the_page_navigates_counts_as_not_yet(self):
        reads = iter([RuntimeError({"code": -32000, "message": "Inspected target navigated or closed"}), False, True])

        def check():
            r = next(reads)
            if isinstance(r, Exception):
                raise r
            return r
        self.assertTrue(wait(check, 5))

    def test_a_page_that_never_settles_ends_as_false_at_the_limit(self):
        def check():
            raise RuntimeError({"code": -32000, "message": "Inspected target navigated or closed"})
        self.assertFalse(wait(check, 0.3))

    def test_any_other_error_is_raised(self):
        def check():
            raise RuntimeError({"code": -32601, "message": "no such method"})
        with self.assertRaisesRegex(RuntimeError, "no such method"):
            wait(check, 5)

    def test_it_looks_again_within_a_tenth_of_a_second(self):
        # what is pinned is the pause wait asks for between two looks, not the wall clock (a loaded box can stretch any sleep past 0.15 s)
        reads, slept = iter([False, True]), []
        with mock.patch.object(time, "sleep", slept.append):
            self.assertTrue(wait(lambda: next(reads), 5))
        self.assertEqual(len(slept), 1, "one pause between the two looks")
        self.assertLess(slept[0], 0.1, "it looks again within a tenth of a second")


class WaitToast(unittest.TestCase):
    """wait_toast needs no browser: it is given the function that reads the toast."""

    def test_it_returns_the_text_the_wait_saw(self):
        reads = iter(["", "", "Saved.", ""])   # a fourth read would find the toast gone
        self.assertEqual(wait_toast(lambda: next(reads), 5), "Saved.")

    def test_no_toast_fails_with_a_plain_message(self):
        with self.assertRaisesRegex(AssertionError, "no toast appeared within 1 s"):
            wait_toast(lambda: "", 1)


PAUSED_900 = None      # ONE switch: set to a reason text and every 900 px case is skipped with it; None lets 900 px run (tests/test_paused_900.py tests it by mock)


_HIT_900 = [False]       # set when the running test reached a 900 px window
_IN_TEST = [False]       # a unittest test method is running (a script that borrows this pipe, as dev/tools/argos_shots.py does, is not paused)


def pause_900(method, params):
    """Skip the test when it is about to set a 900 px window (a pipe class that overrides call() calls this itself).
    A SkipTest raised inside a `with self.subTest(...)` skips only that sub-test and the test goes on, so the test is also marked here
    (see _call_with_900_pause): whatever the rest of it then fails on (a count short by the 900 half) is the pause, not a defect."""
    if PAUSED_900 and _IN_TEST[0] and method == "Emulation.setDeviceMetricsOverride" and (params or {}).get("width") == 900:
        _HIT_900[0] = True
        raise unittest.SkipTest(PAUSED_900)


_call_test_method = unittest.TestCase._callTestMethod


def _call_with_900_pause(self, method):
    _HIT_900[0], _IN_TEST[0] = False, True
    try:
        return _call_test_method(self, method)
    except unittest.SkipTest:
        raise
    except Exception:
        if _HIT_900[0]:
            raise unittest.SkipTest(PAUSED_900)       # it went on past a skipped 900 px half and failed on what that half would have done
        raise
    finally:
        _IN_TEST[0] = False


unittest.TestCase._callTestMethod = _call_with_900_pause


class _Pipe:
    """Chrome's --remote-debugging-pipe (as system/prototype/run_selftest.py): JSON messages ended by a NUL byte."""

    def __init__(self, w, r, proc=None, command=None):
        self.w, self.r, self.n, self.buf = w, r, 0, b""
        self.command = command                 # Chrome's launch command, only to name it in a stall message (row 1753)
        self.proc = proc                       # Chrome's process, only to name its state in a failure message (row 1625)
        self.events = []                       # every message that is not the answer to a call (page events), in order

    # Pages attached through this pipe get focus emulation. A test whose page behaviour assumes an UNFOCUSED page (a field's blur-save or
    # close-on-blur that real focus would add to) sets `cdp.FOCUS_EMULATION = False` on its own pipe before it navigates.
    FOCUS_EMULATION = True

    # A macOS runner can report prefers-reduced-motion: reduce, which switches off every rule under no-preference. Tests read the app as a
    # user with no motion setting (no-preference); a test that needs reduce emulates it itself after attach (that call passes through).
    MOTION_EMULATION = True
    NO_MOTION_SETTING = {"name": "prefers-reduced-motion", "value": "no-preference"}

    def with_motion_default(self, params):
        """The params of an Emulation.setEmulatedMedia call with the no-preference default added when the call does not name
        prefers-reduced-motion itself (the features are replaced per call, so a colour-scheme-only call would drop it). A copy."""
        params = dict(params or {})
        features = list(params.get("features") or [])
        if self.MOTION_EMULATION and not any(isinstance(f, dict) and f.get("name") == "prefers-reduced-motion" for f in features):
            features.append(dict(self.NO_MOTION_SETTING))
        params["features"] = features
        return params

    NAVIGATING = -32000           # CDP: "Inspected target navigated or closed", answered to an evaluate the page's own reload cut off
    NAVIGATION_WAIT = 30.0        # how long a poll waits out a page that is loading again (a slow runner loads twice, #1011)

    def call(self, method, params=None, session=None):
        """One CDP call. A Runtime.evaluate that meets a page navigating (error -32000) is asked again until NAVIGATION_WAIT passes:
        the page is between two loads, not wrong. Any other error, and any answer, comes straight back (an assertion in the page
        is a result, not an error, so it is never retried away)."""
        pause_900(method, params)                        # every browser test sets its width here, so this one place pauses all 900 px cases
        if method == "Target.attachToTarget":
            attached = self._call_once(method, params, session)
            # A headless page starts without page focus: focus, blur and hover tests read None or a stale state (macOS runners).
            # Every page a test attaches to gets focus emulation here, once, so no test file has to ask for it.
            sid = attached.get("sessionId") if isinstance(attached, dict) else None
            if sid and self.FOCUS_EMULATION:
                try:
                    self._call_once("Emulation.setFocusEmulationEnabled", {"enabled": True}, sid)
                except RuntimeError:
                    pass                    # a target without the Emulation domain simply stays as it was
            if sid and self.MOTION_EMULATION:
                try:
                    self._call_once("Emulation.setEmulatedMedia", {"features": [dict(self.NO_MOTION_SETTING)]}, sid)
                except RuntimeError:
                    pass
            return attached
        if method == "Emulation.setEmulatedMedia" and self.MOTION_EMULATION:
            params = self.with_motion_default(params)
        if method != "Runtime.evaluate":
            return self._call_once(method, params, session)
        end = time.monotonic() + self.NAVIGATION_WAIT
        while True:
            try:
                return self._call_once(method, params, session)
            except RuntimeError as e:
                err = e.args[0] if e.args else None
                if not (isinstance(err, dict) and err.get("code") == self.NAVIGATING) or time.monotonic() >= end:
                    raise
                time.sleep(0.05)

    def _call_once(self, method, params=None, session=None):
        self.n += 1
        msg = {"id": self.n, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = session
        raw_msg = json.dumps(msg).encode() + b"\0"
        os.write(self.w, raw_msg)
        began = time.monotonic()
        resends = self.SETUP_RESENDS if method in self.SETUP_METHODS else 0
        while True:
            self._deadline_check(began, method, session)
            while b"\0" not in self.buf:
                if resends and not self._stuck_check(method, params, session, began, min(self.SETUP_STUCK_AFTER, self.STUCK_AFTER), False):
                    resends -= 1
                    os.write(self.w, raw_msg)             # the same id again: row 1801
                    continue
                self._stuck_check(method, params, session, began)
                chunk = os.read(self.r, 1 << 16)
                if not chunk:
                    raise RuntimeError(f"Chrome closed the pipe; {self.machine_state()}")
                self.buf += chunk
            raw, self.buf = self.buf.split(b"\0", 1)
            m = json.loads(raw)
            if m.get("id") == self.n:
                if "error" in m:
                    raise RuntimeError(m["error"])
                return m["result"]
            if "method" in m:
                self.events.append(m)

    # Diagnostics only (row: settings_sidebar_1500 hit the 900 s file timeout in a blocking os_read on this pipe, run 45365455611). Chrome that never
    # answers one call used to hang the file until the runner killed it, with no word on WHICH call. After STUCK_AFTER seconds without a byte the
    # call fails with the method, its session and the last events instead. The limit is far above any real answer (30 s page waits are polls of
    # many short calls), so no passing test changes. Not on Windows (select does not take pipes there): it blocks as before.
    STUCK_AFTER = 300.0
    # The silence guard above never fires while Chrome keeps sending events that are not the answer (each event resets it), so a call could
    # still wait for ever. CALL_DEADLINE is the whole time one call may wait for its own answer, events or not; far above any real answer.
    CALL_DEADLINE = 600.0

    def machine_state(self):
        """Words for a failure message, row 1625: Chrome's proc.poll() (None = still running, else its exit code or minus the signal),
        how many Chrome processes the machine has, and its load. Message text only: it changes no wait and no limit."""
        poll = "unknown (no process given)"
        if self.proc is not None:
            try:
                poll = repr(self.proc.poll())
            except Exception as e:
                poll = f"unreadable ({e!r})"
        count = "not counted"
        try:
            out = subprocess.run(["ps", "-A", "-o", "comm="], capture_output=True, text=True, timeout=10).stdout
            count = str(sum(1 for line in out.splitlines() if "chrome" in line.lower()))
        except Exception as e:
            count = f"not counted ({e!r})"
        try:
            load = ", ".join(f"{x:.2f}" for x in os.getloadavg())
        except (AttributeError, OSError):
            load = "not available"
        return f"proc.poll {poll}; Chrome processes {count}; load {load}"

    def chrome_identity(self):
        """Words for a stall message, row 1753: the Chrome version (the launch binary run with --version, 10 s at most) and the launch
        command. Message text only: it changes no wait and no limit; with no command given both say so."""
        if not self.command:
            return "Chrome version unknown; launch command unknown (none given)"
        try:
            out = subprocess.run([self.command[0], "--version"], capture_output=True, text=True, timeout=10).stdout.strip()
            version = out or "unknown (no output)"
        except Exception as e:
            version = f"unknown ({e!r})"
        return f"Chrome version {version}; launch command {' '.join(map(str, self.command))}"

    def _deadline_check(self, began, method, session):
        if time.monotonic() - began > self.CALL_DEADLINE:
            last = [(m.get("method"), str(m.get("params"))[:120]) for m in self.events[-5:]]
            raise RuntimeError(f"Chrome gave no answer to call {self.n} {method} (session {session!r}) in {self.CALL_DEADLINE:.0f} s, "
                               f"though bytes kept coming; last events {last}")

    # Row 1801: on the macOS runners a fresh page sometimes never answered one of its first set-up calls (CI run 46049115841, shard 2/9: call 5
    # Page.enable of test_published_board_1533, call 5 Emulation.setDeviceMetricsOverride of test_use_cases_list; Chrome still running, no byte
    # buffered, load 38) and the file then sat the whole STUCK_AFTER (300 s). These set-up calls only switch a setting on, so asking
    # again with the SAME id is safe (Chrome answers one id once; a first answer that was only late is the one read). A set-up call that is silent
    # for SETUP_STUCK_AFTER seconds is sent again, up to SETUP_RESENDS times, before the 300 s guard counts. Whether a second ask wakes a
    # Chrome that is stuck for good is not proven off a Mac; it costs nothing when the answer comes.
    SETUP_METHODS = frozenset({"Page.enable", "Emulation.setDeviceMetricsOverride", "Emulation.setEmulatedMedia",
                               "Emulation.setFocusEmulationEnabled",
                               # Row 1609: the first hang of run 45403876632 was Target.attachToTarget; Target.getTargets only lists, so both
                               # are safe to ask again (a second attach of the same target gives another session id; the first answer read wins).
                               "Target.getTargets", "Target.attachToTarget"})
    SETUP_STUCK_AFTER = 30.0
    SETUP_RESENDS = 2

    def _stuck_check(self, method, params, session, began=None, wait=None, raise_on_silence=True):
        """True once a byte can be read. Silent for `wait` (default STUCK_AFTER): raises, or returns False when raise_on_silence is off."""
        wait = self.STUCK_AFTER if wait is None else wait
        if began is not None:
            wait = max(0.0, min(wait, began + self.CALL_DEADLINE - time.monotonic()))
        if os.name == "nt" or select.select([self.r], [], [], wait)[0]:
            return True
        if not raise_on_silence:
            return False
        if began is not None:
            self._deadline_check(began, method, session)
        last = [(m.get("method"), str(m.get("params"))[:120]) for m in self.events[-5:]]
        raise RuntimeError(f"Chrome gave no answer for {self.STUCK_AFTER:.0f} s to call {self.n} {method} (session {session!r}, params "
                           f"{str(params)[:200]}); buffered bytes {len(self.buf)}; last events {last}; {self.machine_state()}; {self.chrome_identity()}")

    def js(self, expr, session):
        """The value of the expression. A promise is waited for (awaitPromise), so `js("new Promise(r => setTimeout(r, 300))")` takes 300 ms (row 1622)."""
        return self.call("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True}, session)["result"].get("value")


CHROME_START_TRIES = 3          # a Chrome that closes its pipe before it has answered one call is started again, up to this many starts in all


def first_answer(pipe):
    """True when Chrome answers its first call; False when it closes the pipe before that (the one failure that is started again:
    CI runs 46374751333 and 46401684740 had `Chrome closed the pipe` on the first call of a fresh Chrome, in test_peek_fields, even alone).
    Any other error is raised as it is."""
    try:
        pipe.call("Browser.getVersion")
        return True
    except BrokenPipeError:               # Chrome was already gone when the call was written
        return False
    except RuntimeError as e:
        if "Chrome closed the pipe" in str(e):
            return False
        raise


@contextlib.contextmanager
def chrome():
    """Headless Chrome with a fresh profile, driven over its DevTools pipe. It is started and stopped through run_support
    (both keychain flags; stopped on exit, on SIGTERM and by the runner's group kill), so no dialog and no orphan (#104).
    A Chrome that closes its pipe before it answers its first call is stopped and started again (CHROME_START_TRIES starts in all);
    the last start is handed over as it is, so a Chrome that never starts still fails with its own message."""
    for start in range(1, CHROME_START_TRIES + 1):
        to_r, to_w = os.pipe()
        from_r, from_w = os.pipe()
        prof = tempfile.mkdtemp(prefix="clark-chrome-profile-")
        try:
            proc = start_chrome(chrome_command(CHROME, prof), to_r, from_w)
            command = list(proc.args) if isinstance(getattr(proc, "args", None), (list, tuple)) else None
            os.close(to_r)
            os.close(from_w)
            try:
                pipe = _Pipe(to_w, from_r, proc, command)
                if first_answer(pipe) or start == CHROME_START_TRIES:
                    yield pipe
                    return
                print(f"chrome start {start} of {CHROME_START_TRIES}: Chrome closed its pipe before its first answer, started again; {pipe.machine_state()}",
                      file=sys.stderr, flush=True)
            finally:
                stop_chrome(proc)                  # asked, waited for, killed if need be, reaped
                os.close(to_w)
                os.close(from_r)
        finally:
            remove_profile(prof)                   # not TemporaryDirectory: Chrome's helpers may still be writing (Linux)


class PipeStuck(unittest.TestCase):
    """A call Chrome never answers fails with the call named (no browser: a pipe nobody writes to)."""

    def test_a_silent_pipe_names_the_call(self):
        r, w = os.pipe()
        sink_r, sink_w = os.pipe()                       # what the test writes goes here, so it never comes back as an "answer"
        for fd in (r, w, sink_r, sink_w):
            self.addCleanup(os.close, fd)
        p = _Pipe(sink_w, r)
        p.STUCK_AFTER = 0.2
        p.events.append({"method": "Page.frameNavigated", "params": {"x": 1}})
        if os.name == "nt":
            self.skipTest("select does not take pipes on Windows")
        with self.assertRaises(RuntimeError) as cm:
            p.call("Emulation.setEmulatedMedia", {"features": []}, "S9")
        text = str(cm.exception)
        for part in ("call 1", "Emulation.setEmulatedMedia", "S9", "Page.frameNavigated"):
            self.assertIn(part, text)

    def test_a_stall_message_names_chrome_version_and_command_1753(self):
        """Row 1753: the stall names the Chrome version and the launch command; proc None works; the limits stay 300.0 and 600.0."""
        if os.name == "nt":
            self.skipTest("select does not take pipes on Windows")
        r, w = os.pipe()
        sink_r, sink_w = os.pipe()
        for fd in (r, w, sink_r, sink_w):
            self.addCleanup(os.close, fd)
        fake = os.path.join(tempfile.mkdtemp(prefix="clark-fake-chrome-"), "chrome")
        self.addCleanup(shutil.rmtree, os.path.dirname(fake), True)
        with open(fake, "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\necho Fake Chrome 123.4.5\n")
        os.chmod(fake, 0o755)
        p = _Pipe(sink_w, r, None, [fake, "--flag-1753"])
        p.STUCK_AFTER = 0.2
        with self.assertRaises(RuntimeError) as cm:
            p.call("Page.enable", {}, "S5")
        text = str(cm.exception)
        for part in ("Chrome version Fake Chrome 123.4.5", "launch command", "--flag-1753", "proc.poll"):
            self.assertIn(part, text)
        bare = _Pipe(sink_w, r)                          # no command given: still a message, naming that it is unknown
        bare.STUCK_AFTER = 0.2
        with self.assertRaises(RuntimeError) as cm:
            bare.call("Page.enable", {}, "S5")
        self.assertIn("launch command unknown", str(cm.exception))
        self.assertEqual((_Pipe.STUCK_AFTER, _Pipe.CALL_DEADLINE), (300.0, 600.0))

    def test_the_stall_and_the_closed_pipe_name_the_machine_state_1625(self):
        r, w = os.pipe()
        sink_r, sink_w = os.pipe()
        for fd in (r, w, sink_r, sink_w):
            self.addCleanup(os.close, fd)
        p = _Pipe(sink_w, r)
        if os.name != "nt":
            p.STUCK_AFTER = 0.2
            with self.assertRaises(RuntimeError) as cm:
                p.call("Page.enable", {}, "S3")
            for part in ("proc.poll", "Chrome processes", "load"):
                self.assertIn(part, str(cm.exception))
            self.assertEqual(p.STUCK_AFTER, 0.2)
        r2, w2 = os.pipe()
        os.close(w2)                                     # nobody can write: read returns no bytes
        self.addCleanup(os.close, r2)
        closed = _Pipe(sink_w, r2)
        with self.assertRaises(RuntimeError) as cm:
            closed.call("Page.enable", {}, "S3")
        for part in ("Chrome closed the pipe", "proc.poll", "Chrome processes", "load"):
            self.assertIn(part, str(cm.exception))
        self.assertEqual((_Pipe.STUCK_AFTER, _Pipe.CALL_DEADLINE), (300.0, 600.0))

    def test_events_that_never_answer_hit_the_call_deadline(self):
        if os.name == "nt":
            self.skipTest("select does not take pipes on Windows")
        r, w = os.pipe()
        sink_r, sink_w = os.pipe()
        for fd in (r, w, sink_r, sink_w):
            self.addCleanup(os.close, fd)
        p = _Pipe(sink_w, r)
        p.STUCK_AFTER = 5
        p.CALL_DEADLINE = 0.3
        stop = threading.Event()
        self.addCleanup(stop.set)

        def chatter():
            while not stop.is_set():
                try:
                    os.write(w, json.dumps({"method": "Page.frameNavigated", "params": {}}).encode() + b"\0")
                except OSError:
                    return
                time.sleep(0.02)
        threading.Thread(target=chatter, daemon=True).start()
        with self.assertRaises(RuntimeError) as cm:
            p.call("Page.enable", {}, "S7")
        for part in ("call 1", "Page.enable", "S7", "kept coming"):
            self.assertIn(part, str(cm.exception))

    def test_an_answer_in_time_is_returned(self):
        r, w = os.pipe()
        sink_r, sink_w = os.pipe()
        for fd in (r, w, sink_r, sink_w):
            self.addCleanup(os.close, fd)
        p = _Pipe(sink_w, r)
        p.STUCK_AFTER = 5
        os.write(w, json.dumps({"id": 1, "result": {"ok": 1}}).encode() + b"\0")
        self.assertEqual(p.call("Page.enable", {}, "S1"), {"ok": 1})


class SetupCallsAskAgain(unittest.TestCase):
    """Rows 1801 and 1766: a set-up call Chrome is silent on for SETUP_STUCK_AFTER (30 s) is asked again with the same id, at most
    SETUP_RESENDS (2) times; any other call is not. A fake clock stands in for the wall clock: a silent wait moves the clock on at
    once, so no test here waits for real time."""

    def setUp(self):
        if os.name == "nt":
            self.skipTest("select does not take pipes on Windows")

    def chrome_side(self, on_copy=None, at=None):
        """A _Pipe wired to a fake Chrome and a fake clock; returns (pipe, state). on_copy maps a copy number to the messages Chrome
        writes once that copy has arrived; at maps a clock time to the messages written when that time is reached. state holds
        the clock ("now"), the copies written so far ("copies") and the times they arrived at ("times")."""
        import array, fcntl, termios                 # not on Windows: setUp has skipped this class there
        r, w = os.pipe()
        sink_r, sink_w = os.pipe()
        for fd in (r, w, sink_r, sink_w):
            self.addCleanup(os.close, fd)
        os.set_blocking(sink_r, False)
        state = {"now": 1000.0, "copies": [], "times": []}
        on_copy, at = dict(on_copy or {}), dict(at or {})

        def say(messages):
            for m in messages:
                os.write(w, json.dumps(m).encode() + b"\0")

        def unread():                               # bytes Chrome has written that the pipe has not read yet
            buf = array.array("i", [0])
            fcntl.ioctl(r, termios.FIONREAD, buf)
            return buf[0] > 0

        def drain():
            try:
                raw = os.read(sink_r, 1 << 16)
            except BlockingIOError:
                return
            for copy in raw.split(b"\0")[:-1]:
                state["copies"].append(copy)
                state["times"].append(state["now"] - 1000.0)
                say(on_copy.get(len(state["copies"]), []))

        def fake_select(rlist, wlist, xlist, timeout=None):
            drain()
            if not unread():
                due = sorted(t for t in at if state["now"] - 1000.0 < t <= state["now"] - 1000.0 + timeout)
                if due:
                    state["now"] = 1000.0 + due[0]
                    say(at.pop(due[0]))
                else:
                    state["now"] += timeout          # a silent wait: the clock moves on, nothing really waits
                    return [], [], []
            return list(rlist), [], []

        p = _Pipe(sink_w, r)
        patches = (mock.patch.object(select, "select", fake_select), mock.patch.object(time, "monotonic", lambda: state["now"]))
        return p, state, patches

    def call(self, p, patches, method="Page.enable", params=None):
        with patches[0], patches[1]:
            return p.call(method, params or {}, "S1")

    def test_the_limits_are_30_and_2_and_the_stall_limits_do_not_change(self):
        self.assertEqual((_Pipe.SETUP_STUCK_AFTER, _Pipe.SETUP_RESENDS), (30.0, 2))
        self.assertEqual((_Pipe.STUCK_AFTER, _Pipe.CALL_DEADLINE), (300.0, 600.0))

    def test_the_re_ask_keeps_the_call_id(self):
        """Every copy carries call id 1 and the same bytes; the answer to the third copy is the call's result; no new call is made."""
        p, state, patches = self.chrome_side(on_copy={3: [{"id": 1, "result": {"ok": 3}}]})
        self.assertEqual(self.call(p, patches), {"ok": 3})
        self.assertEqual(p.n, 1, "the same id, not a new call")
        self.assertEqual(len(state["copies"]), 3)
        self.assertEqual({json.loads(c)["id"] for c in state["copies"]}, {1})
        self.assertEqual(len(set(state["copies"])), 1, "the same message each time")

    def test_a_silent_setup_call_is_sent_again_and_answered(self):
        """Kept under its old name (row 1766): the first send is silent, the third copy is answered, the answer is the call's result with the same id."""
        p, state, patches = self.chrome_side(on_copy={3: [{"id": 1, "result": {"ok": 3}}]})
        self.assertEqual(self.call(p, patches), {"ok": 3})
        self.assertEqual(p.n, 1, "the same id, not a new call")

    def test_a_silent_setup_call_is_sent_again_at_most_twice(self):
        """Kept under its old name (row 1766): SETUP_RESENDS is 2, so the call goes out 3 times in all (the first send and 2 more) and a fourth copy is never written."""
        p, state, patches = self.chrome_side()
        self.assertEqual(p.SETUP_RESENDS, 2)
        with self.assertRaises(RuntimeError):
            self.call(p, patches)
        self.assertEqual(len(state["copies"]), 3)
        self.assertEqual(len({c for c in state["copies"]}), 1, "the same message each time")

    def test_a_silent_setup_call_still_fails_after_the_resends(self):
        p, state, patches = self.chrome_side()
        with self.assertRaises(RuntimeError) as cm:
            self.call(p, patches)
        self.assertIn("gave no answer", str(cm.exception))

    def test_a_silent_setup_call_is_asked_again_at_most_twice(self):
        """SETUP_RESENDS is 2: the call goes out 3 times in all (the first send and 2 more), at 0 s, 30 s and 60 s, then the stall message."""
        p, state, patches = self.chrome_side()
        with self.assertRaises(RuntimeError) as cm:
            self.call(p, patches)
        self.assertEqual(state["times"], [0.0, 30.0, 60.0])
        self.assertIn("gave no answer for 300 s", str(cm.exception))
        self.assertIn("call 1 Page.enable", str(cm.exception))

    def test_a_late_first_answer_is_not_applied_twice(self):
        """The call is asked again, then Chrome's answer to the first copy AND the answer to the second come (both for id 1): the call
        returns once, with the first of them; the second is skipped, so the next call (id 2) gets its own answer and no event is made of it."""
        first, second = {"id": 1, "result": {"copy": 1}}, {"id": 1, "result": {"copy": 2}}
        p, state, patches = self.chrome_side(on_copy={2: [first, second], 3: [{"id": 2, "result": {"next": 1}}]})
        self.assertEqual(self.call(p, patches), {"copy": 1})
        self.assertEqual(len(state["copies"]), 2, "asked again once, not a third time")
        self.assertEqual(p.n, 1)
        self.assertEqual(self.call(p, patches, "Page.disable"), {"next": 1}, "the stale answer for id 1 is skipped")
        self.assertEqual(p.n, 2)
        self.assertEqual(p.events, [], "the late answer is not kept as an event")

    def test_an_answered_call_is_not_resent(self):
        """Answered at once, and answered at 29 s (before the 30 s limit): one copy is written, the clock never reaches 30 s."""
        p, state, patches = self.chrome_side(on_copy={1: [{"id": 1, "result": {"ok": 1}}]})
        self.assertEqual(self.call(p, patches), {"ok": 1})
        self.assertEqual(len(state["copies"]), 1)
        p, state, patches = self.chrome_side(at={29.0: [{"id": 1, "result": {"ok": 2}}]})
        self.assertEqual(self.call(p, patches), {"ok": 2})
        self.assertEqual(len(state["copies"]), 1)
        self.assertEqual(state["now"] - 1000.0, 29.0)

    def test_the_target_calls_are_sent_again_row_1609(self):
        if os.name == "nt":
            self.skipTest("select does not take pipes on Windows")
        for method in ("Target.getTargets", "Target.attachToTarget"):
            with self.subTest(method=method):
                p, state, patches = self.chrome_side(on_copy={2: [{"id": 1, "result": {"ok": 2}}]})
                with patches[0], patches[1]:
                    self.assertEqual(p._call_once(method, {}, None), {"ok": 2})
                self.assertEqual(p.n, 1, "the same id, not a new call")
                self.assertEqual(len(state["copies"]), 2)      # the first send and one more after 30 s
                self.assertEqual({json.loads(c)["method"] for c in state["copies"]}, {method})

    def test_another_call_is_not_sent_again(self):
        p, state, patches = self.chrome_side(on_copy={2: [{"id": 1, "result": {}}]})
        with self.assertRaises(RuntimeError) as cm:
            self.call(p, patches, "Runtime.evaluate", {"expression": "1"})
        self.assertIn("gave no answer", str(cm.exception))
        self.assertEqual(len(state["copies"]), 1, "written once, never again")

    def test_the_re_ask_tests_use_no_sleep_and_no_thread(self):
        """Row 1766: this class waits on no wall clock: no sleep call, no Thread, no select call that takes a timeout."""
        tree = ast.parse(textwrap.dedent(inspect.getsource(SetupCallsAskAgain)))
        found = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
            if name in ("sleep", "Thread") or (name == "select" and (len(node.args) > 3 or any(k.arg == "timeout" for k in node.keywords))):
                found.append((name, node.lineno))
        self.assertEqual(found, [])


class PipeFocus(unittest.TestCase):
    """Every page attached through the shared pipe gets focus emulation (no browser: a fake records the calls)."""

    def pipe(self):
        p = _Pipe(0, 0)
        p.sent = []

        def once(method, params=None, session=None):
            p.sent.append((method, session))
            return {"sessionId": "S1"} if method == "Target.attachToTarget" else {}
        p._call_once = once
        return p

    def test_attaching_turns_on_focus_emulation_for_that_session(self):
        p = self.pipe()
        p.call("Target.attachToTarget", {"targetId": "T", "flatten": True})
        self.assertEqual(p.sent, [("Target.attachToTarget", None), ("Emulation.setFocusEmulationEnabled", "S1"),
                                  ("Emulation.setEmulatedMedia", "S1")])

    def test_a_pipe_switched_off_leaves_the_page_unfocused(self):
        p = self.pipe()
        p.FOCUS_EMULATION = False
        p.call("Target.attachToTarget", {"targetId": "T", "flatten": True})
        self.assertEqual(p.sent, [("Target.attachToTarget", None), ("Emulation.setEmulatedMedia", "S1")])

    def test_other_calls_are_left_alone(self):
        p = self.pipe()
        p.call("Page.enable", {}, "S1")
        self.assertEqual(p.sent, [("Page.enable", "S1")])

    # mutation hunt (item 1211): the tests above pinned the method and the session, never the switch's value, the answer, or the odd answers
    def test_the_emulation_is_switched_on_not_off_and_the_attach_answer_comes_back(self):
        p = self.pipe()
        seen = []
        once = p._call_once

        def spy(method, params=None, session=None):
            seen.append((method, params))
            return once(method, params, session)
        p._call_once = spy
        got = p.call("Target.attachToTarget", {"targetId": "T", "flatten": True})
        self.assertEqual(got, {"sessionId": "S1"})
        self.assertEqual(seen[1], ("Emulation.setFocusEmulationEnabled", {"enabled": True}))

    def test_an_attach_answer_with_no_session_gets_no_emulation_call(self):
        for answer in ({}, None, "S1", {"sessionId": ""}):
            with self.subTest(answer=answer):
                p = self.pipe()
                p._call_once = lambda method, params=None, session=None, a=answer: p.sent.append((method, session)) or a
                self.assertEqual(p.call("Target.attachToTarget", {"targetId": "T"}), answer)
                self.assertEqual(p.sent, [("Target.attachToTarget", None)])

    def test_a_target_without_the_emulation_domain_still_attaches(self):
        p = self.pipe()

        def once(method, params=None, session=None):
            if method == "Emulation.setFocusEmulationEnabled":
                raise RuntimeError({"code": -32601, "message": "not found"})
            return {"sessionId": "S1"}
        p._call_once = once
        self.assertEqual(p.call("Target.attachToTarget", {"targetId": "T"}), {"sessionId": "S1"})

    def test_attaching_sets_no_preference_motion_for_that_session(self):
        p = self.pipe()
        seen = []
        once = p._call_once
        p._call_once = lambda m, params=None, session=None: seen.append((m, params, session)) or once(m, params, session)
        p.call("Target.attachToTarget", {"targetId": "T", "flatten": True})
        self.assertEqual(seen[-1], ("Emulation.setEmulatedMedia",
                                    {"features": [{"name": "prefers-reduced-motion", "value": "no-preference"}]}, "S1"))

    def test_a_pipe_with_motion_emulation_off_sends_no_motion_call(self):
        p = self.pipe()
        p.MOTION_EMULATION = False
        p.call("Target.attachToTarget", {"targetId": "T", "flatten": True})
        self.assertEqual(p.sent, [("Target.attachToTarget", None), ("Emulation.setFocusEmulationEnabled", "S1")])

    def test_a_target_without_the_emulation_domain_for_motion_still_attaches(self):
        p = self.pipe()

        def once(method, params=None, session=None):
            if method == "Emulation.setEmulatedMedia":
                raise RuntimeError({"code": -32601, "message": "not found"})
            return {"sessionId": "S1"}
        p._call_once = once
        self.assertEqual(p.call("Target.attachToTarget", {"targetId": "T"}), {"sessionId": "S1"})


class PipeMotionMerge(unittest.TestCase):
    """Emulation.setEmulatedMedia through the shared pipe keeps the no-preference motion default (no browser: a fake records)."""

    DEFAULT = {"name": "prefers-reduced-motion", "value": "no-preference"}

    def sent_params(self, params, off=False):
        p = _Pipe(0, 0)
        got = []
        p._call_once = lambda method, prm=None, session=None: got.append((method, prm, session)) or {}
        if off:
            p.MOTION_EMULATION = False
        p.call("Emulation.setEmulatedMedia", params, "S1")
        return got

    def test_a_colour_scheme_call_gets_the_default_appended(self):
        scheme = {"name": "prefers-color-scheme", "value": "dark"}
        self.assertEqual(self.sent_params({"features": [scheme]}),
                         [("Emulation.setEmulatedMedia", {"features": [scheme, self.DEFAULT]}, "S1")])

    def test_a_call_naming_reduced_motion_passes_through_unchanged(self):
        reduce = {"name": "prefers-reduced-motion", "value": "reduce"}
        scheme = {"name": "prefers-color-scheme", "value": "dark"}
        self.assertEqual(self.sent_params({"features": [scheme, reduce]})[0][1], {"features": [scheme, reduce]})

    def test_an_element_that_is_not_a_dict_names_nothing_and_stays(self):
        scheme = {"name": "prefers-color-scheme", "value": "dark"}
        odd = ["text", None, 7]
        self.assertEqual(self.sent_params({"features": [scheme] + odd})[0][1], {"features": [scheme] + odd + [self.DEFAULT]})

    def test_an_empty_features_list_gets_the_default(self):
        self.assertEqual(self.sent_params({"features": []})[0][1], {"features": [self.DEFAULT]})

    def test_a_call_with_other_params_keeps_them(self):
        self.assertEqual(self.sent_params({"media": "print", "features": []})[0][1], {"media": "print", "features": [self.DEFAULT]})

    def test_the_callers_params_are_not_changed(self):
        scheme = {"name": "prefers-color-scheme", "value": "dark"}
        params = {"features": [scheme]}
        self.sent_params(params)
        self.assertEqual(params, {"features": [{"name": "prefers-color-scheme", "value": "dark"}]})

    def test_with_motion_emulation_off_nothing_is_added(self):
        scheme = {"name": "prefers-color-scheme", "value": "dark"}
        self.assertEqual(self.sent_params({"features": [scheme]}, off=True)[0][1], {"features": [scheme]})
        self.assertEqual(self.sent_params({"features": []}, off=True)[0][1], {"features": []})


if __name__ == "__main__":
    unittest.main()

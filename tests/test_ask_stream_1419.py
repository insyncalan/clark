"""Row 1419 (slice 2, streaming): the command's answer text is handed on while the command still runs, the ask route can send its reply in
pieces (and still refuses a request without Content-Length with 411), and what is handed on holds only whole lines, no CITE, CHANGE or DRAFT
line and nothing that holds the private marker or looks like a key. The final answer is still read and checked whole, as before.

Run: python3 dev/run_tests.py test_ask_stream_1419
Fake command and a STUB provider (nothing here calls a model). Fictional data only.
"""
import http.client
import json
import time
import unittest
from dataclasses import replace

import _publish_fixture as plant   # noqa: F401  (the base builds the plant database)
from clark import ask, server as sv
from test_ask_claude import Fake
from test_ask_route import Base, CODE

NDJSON = "application/x-ndjson"


class Reading(Fake):
    EVENTS = [
        {"type": "system", "subtype": "init", "tools": [], "model": "m"},
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": "/x"}}]}},
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "banana apple cherry\n"}]}},
        {"type": "result", "subtype": "success", "is_error": False, "result": "banana apple cherry\n", "usage": {"input_tokens": 3, "output_tokens": 4}},
    ]

    def test_the_answer_text_is_handed_on_while_the_command_still_runs(self):
        self.mode("stream")
        self.put("stream", "\n".join(json.dumps(e) for e in self.EVENTS))
        self.put("gap", "0.3")
        self.put("streamcode", "0")
        got = []
        out = self.provider.ask(replace(self.request(), on_text=lambda t: got.append((t, time.monotonic()))))
        ended = time.monotonic()
        self.assertEqual(out.strip(), "banana apple cherry", "the final answer is still the result event, read whole")
        self.assertEqual([g[0] for g in got], ["banana apple cherry\n"], "the text of the assistant text block only: no tool name, no input, no result")
        self.assertLess(got[0][1], ended - 0.2, "the text came while the command still ran")
        # a fault in the text hook never ends or changes the run
        def boom(_t):
            raise RuntimeError("x")
        again = self.provider.ask(replace(self.request(), on_text=boom))
        self.assertEqual(again.strip(), "banana apple cherry")

    def test_the_other_provider_accepts_the_hook_and_passes_nothing_on(self):
        import inspect
        from clark import ai_codex
        self.assertIn("on_text", inspect.signature(ai_codex.CodexCommand.answer).parameters, "a question to it with the hook set still runs; it hands no text on")

    def request(self):
        return ask.build_request("What is the plan?", [ask.Passage("report: actions", "ABC-A-001 Send the plan | owner: Sam Lee")])


class Talking(ask.StubProvider):
    """A stub that hands text on the way the real command does while it works, then answers."""

    def __init__(self, pieces, **kw):
        super().__init__(**kw)
        self.pieces = pieces

    def ask(self, request):
        for piece in self.pieces:
            piece = piece.replace("@CANARY@", request.canary)
            if request.on_text is not None:
                request.on_text(piece)
        return super().ask(request)


class Server(Base):
    def post(self, body, accept=None, length=True, chunked=False):
        conn = http.client.HTTPConnection(sv.HOST, self.s.port, timeout=20)
        try:
            raw = json.dumps(body).encode()
            conn.putrequest("POST", "/api/ask", skip_host=True, skip_accept_encoding=True)
            conn.putheader("Host", f"127.0.0.1:{self.s.port}")
            conn.putheader(sv.TOKEN_HEADER, sv.TOKEN)
            conn.putheader("Content-Type", "application/json")
            if accept:
                conn.putheader("Accept", accept)
            if chunked:
                conn.putheader("Transfer-Encoding", "chunked")
            elif length:
                conn.putheader("Content-Length", str(len(raw)))
            conn.endheaders(raw)
            r = conn.getresponse()
            return r.status, r.getheader("Content-Type"), r.getheader("Content-Length"), r.read()
        finally:
            conn.close()

    def talk(self, pieces):
        self.provider = Talking(pieces, reply=self.reply)
        self.service.provider = self.provider
        return {"project": CODE, "question": "What is the state of the plan?"}

    def test_the_ask_reply_is_sent_in_pieces_and_ends_with_the_final_answer(self):
        body = self.talk(["The plan is ", "on track.\nand more", " here\nCITE: P1\n", 'CHANGE: {"op": "new"}\n', "key @CANARY@ end\n", "later line\n"])
        status, ctype, length, data = self.post(body, accept=NDJSON)
        self.assertEqual((status, ctype.split(";")[0], length), (200, NDJSON, None), "one streamed response, no Content-Length")
        lines = [json.loads(x) for x in data.decode().splitlines()]
        parts = [x["partial"] for x in lines[:-1]]
        self.assertTrue(parts and all(set(x) == {"partial"} for x in lines[:-1]), lines)
        sent = "".join(parts)
        self.assertEqual(sent, "The plan is on track.\nand more here\n", "whole lines only; no CITE or CHANGE line; nothing from the line that held the private marker or after it")
        self.assertNotIn("CITE", sent)
        self.assertNotIn("CHANGE", sent)
        last = lines[-1]
        self.assertEqual(set(last), {"final", "status"})
        self.assertEqual((last["status"], last["final"]["ok"]), (200, True), last)
        self.assertEqual(last["final"]["answer"], "The plan is on track.")
        # without the Accept header the reply is the one JSON body, as before; a reply with no text handed on is plain JSON too
        status, ctype, length, data = self.post(self.talk([]), accept=None)
        self.assertEqual((status, ctype.split(";")[0], bool(length)), (200, "application/json", True))
        self.assertTrue(json.loads(data)["ok"])
        status, ctype, length, data = self.post(self.talk([]), accept=NDJSON)
        self.assertEqual((status, ctype.split(";")[0]), (200, "application/json"), "nothing was streamed: the ordinary reply")

    def test_a_request_without_content_length_is_still_refused_with_411(self):
        body = self.talk(["text\n"])
        for kw in ({"length": False}, {"chunked": True}):
            status, _ctype, _length, data = self.post(body, accept=NDJSON, **kw)
            self.assertEqual(status, 411, kw)
            self.assertEqual(json.loads(data)["code"], "length_required")
        self.assertEqual(self.provider.sent, [], "nothing was asked")


if __name__ == "__main__":
    unittest.main()

"""Row 1419 (slice 1, real progress): clark records its own four stages of a question as each one finishes, a short start request returns the
run id at once, and a GET route answers the stages done so far while the question is out. The record holds stage ids and whole counts only.

Run: python3 dev/run_tests.py test_ask_progress_1419
Real server, real store, STUB provider (nothing here calls a model). Fictional data only.
"""
import re
import unittest
from unittest import mock

import _publish_fixture as plant   # noqa: F401  (the base builds the plant database)
from clark import ask, ask_service
from test_ask_route import Base, CODE

STAGES = ["passages", "folders", "sending", "checking"]
MARK = "ZQMARKER1419UNIQUE"


class Watching(ask.StubProvider):
    """A stub that, while the question is out, reads the progress route the way the page does and keeps what it said."""

    def __init__(self, api, **kw):
        super().__init__(**kw)
        self.api, self.run, self.seen = api, None, []

    def ask(self, request):
        self.seen.append(self.api("GET", "/api/ask/progress?run=" + self.run))
        return super().ask(request)


class Progress(Base):
    def start(self):
        return self.s.api("POST", "/api/ask/start", {})

    def test_the_stages_are_recorded_in_order_as_they_finish(self):
        run = self.start()[1]["run"]
        marked = []
        real = ask_service.Progress.done

        def spy(book, run_id, stage, count=None):
            marked.append(stage)
            return real(book, run_id, stage, count)

        with mock.patch.object(ask_service.Progress, "done", spy):
            status, got = self.question(run=run)
        self.assertEqual((status, got["ok"]), (200, True), got)
        self.assertEqual(marked, STAGES, "exactly 4 stages, in order, none for a step inside the model")
        self.assertEqual(self.provider.sent.__len__(), 1)

    def test_post_ask_start_returns_the_run_id_before_the_question_is_sent(self):
        status, got = self.start()
        self.assertEqual(status, 200)
        self.assertEqual(set(got), {"ok", "run"})
        self.assertIs(got["ok"], True)
        self.assertRegex(got["run"], r"^[0-9a-f]{16}$")
        self.assertEqual(self.provider.sent, [], "nothing was sent to the provider by the start request")
        self.assertNotEqual(self.start()[1]["run"], got["run"], "each start makes its own id on the server")
        self.assertEqual(self.s.api("POST", "/api/ask/start", {"run": "x"})[0], 400, "the page never makes the id")

    def test_post_ask_carries_the_run_id_from_post_ask_start(self):
        run = self.start()[1]["run"]
        watcher = Watching(self.s.api, reply=self.reply)
        watcher.run = run
        self.service.provider = watcher
        self.assertEqual(self.question(run=run)[0], 200)
        self.assertEqual(len(watcher.seen), 1, "the route knew the id the question carried")
        self.assertEqual(watcher.seen[0][0], 200)
        self.assertEqual(self.question(run=5)[0], 400, "a run id that is not text is a bad request")
        self.assertEqual(self.question(run="../x")[0], 400)

    def test_get_ask_progress_answers_the_stages_so_far_while_the_question_is_out(self):
        run = self.start()[1]["run"]
        self.assertEqual(self.s.api("GET", "/api/ask/progress?run=" + run), (200, {"ok": True, "run": run, "done": [], "steps": []}))
        watcher = Watching(self.s.api, reply=self.reply)
        watcher.run = run
        self.service.provider = watcher
        self.assertEqual(self.question(run=run)[0], 200)
        status, got = watcher.seen[0]
        self.assertEqual(status, 200)
        self.assertEqual([d["stage"] for d in got["done"]], ["passages", "folders"], "while the question is out, the two reading stages are done")
        self.assertTrue(all(isinstance(d.get("count"), int) for d in got["done"] if "count" in d))
        # hostile: an unknown run id, and a finished run, get the not-found style answer with no data
        for path in ("/api/ask/progress?run=" + "0" * 16, "/api/ask/progress?run=" + run, "/api/ask/progress", "/api/ask/progress?run=%00"):
            status, got = self.s.api("GET", path)
            self.assertEqual(status, 404, path)
            self.assertEqual((got["ok"], got["code"]), (False, "not_found"))
            self.assertNotIn("done", got)
            self.assertNotIn("run", got)

    def test_the_record_holds_no_text_of_the_question_or_the_passages(self):
        run = self.start()[1]["run"]
        watcher = Watching(self.s.api, reply=self.reply)
        watcher.run = run
        self.service.provider = watcher
        kept = []
        real = ask_service.Progress.done

        def spy(book, run_id, stage, count=None):
            kept.append((stage, count))
            return real(book, run_id, stage, count)

        with mock.patch.object(ask_service.Progress, "done", spy):
            self.assertEqual(self.question("What is " + MARK + " and the plan?", run=run)[0], 200)
        said = repr(watcher.seen) + repr(kept)
        self.assertNotIn(MARK, said)
        self.assertNotIn("ZQ", said, "no word of a passage")
        for stage, count in kept:
            self.assertIn(stage, STAGES)
            self.assertTrue(count is None or isinstance(count, int))
        for status, got in watcher.seen:
            self.assertTrue(re.fullmatch(r"[0-9a-f]{16}", got["run"]))

    def test_a_failed_send_does_not_mark_the_sending_stage(self):
        run = self.start()[1]["run"]
        marked = []
        real = ask_service.Progress.done

        def spy(book, run_id, stage, count=None):
            marked.append(stage)
            return real(book, run_id, stage, count)

        with mock.patch.object(ask_service.Progress, "done", spy), mock.patch.object(ask, "ask_provider", lambda *a, **k: ask.Failure("It did not answer.")):
            status, got = self.question(run=run)
        self.assertEqual((status, got["ok"]), (200, False), got)
        self.assertEqual(marked, ["passages", "folders"], "sending and checking are marked only for a send that worked")

    def test_a_full_book_drops_a_start_with_no_stage_before_a_run_that_is_under_way(self):
        book = ask_service.Progress()
        live = book.start()
        book.done(live, "passages", 3)                 # the oldest, but a stage of it is done
        idle = [book.start() for _ in range(ask_service.MAX_RUNS - 1)]
        newest = book.start()
        self.assertIsNotNone(book.read(live), "the run that is under way stays")
        self.assertIsNone(book.read(idle[0]), "the oldest start with no stage goes")
        self.assertIsNotNone(book.read(newest))
        self.assertEqual(len(book.runs), ask_service.MAX_RUNS)

    def test_a_question_that_ends_early_leaves_no_record(self):
        run = self.start()[1]["run"]
        self.set_switch(False)
        self.assertEqual(self.question(run=run)[0], 409)
        self.assertEqual(self.s.api("GET", "/api/ask/progress?run=" + run)[0], 404)


if __name__ == "__main__":
    unittest.main()

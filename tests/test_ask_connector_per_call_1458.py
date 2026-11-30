"""Row 1458: the Used line of an ask is kept per question (per call), not on the shared provider object, so two asks at once cannot read each
other's line. Form: the line is kept per thread (a question runs on one thread): the command keeps its own per thread and Chosen hands it back
with `take_line()`. Fictional data only.

Run: python3 dev/run_tests.py test_ask_connector_per_call_1458
"""
import threading
import types
import unittest

from _paths import SRC  # noqa: F401

from clark import ai_providers, ask
import test_ask_connector_chosen_1306 as chosen_1306


class PerThreadCommand:
    """Like ClaudeCommand: the line of the run is kept per thread. A question's text says which line it gets ("" gives no line)."""
    name = "fake"
    label = "Fake"

    def __init__(self, lines, inside):
        self.lines, self.inside = lines, inside
        self.mine = threading.local()
        self.command = self
        self.lock = threading.Lock()

    @property
    def last_line(self):
        return getattr(self.mine, "line", None)

    @last_line.setter
    def last_line(self, value):
        self.mine.line = value

    def status(self):
        return {"connected": True, "why": ""}

    def ask(self, request, model=None, prefer=False):
        self.last_line = self.lines[request.text]
        self.inside.wait(timeout=5)                  # both asks are inside at once
        return "an answer"


def mine(chosen):
    """The line of the question this thread just asked: take_line() of the new form, the shared field of the old one."""
    take = getattr(chosen, "take_line", None)
    return take() if take else chosen.last_line


class Two(unittest.TestCase):
    def run_two(self, lines):
        inside, done = threading.Barrier(2), threading.Barrier(2)
        command = PerThreadCommand(lines, inside)
        chosen = ai_providers.Chosen((command,), lambda: (command, None, False), "off")
        got = {}

        def one(text):
            self.assertEqual(chosen.ask(ask.Request(text=text, question=text)), "an answer")
            done.wait(timeout=5)                     # both asks are finished before either reads its line: the old shared field holds only the later one
            got[text] = mine(chosen)

        threads = [threading.Thread(target=one, args=(t,)) for t in lines]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
        return got

    def test_two_asks_at_once_each_get_their_own_used_line(self):
        lines = {"q1": types.SimpleNamespace(text="Used: Mail"), "q2": types.SimpleNamespace(text="Used: Calendar")}
        got = self.run_two(lines)
        crossed = [q for q in lines if got.get(q) is not lines[q]]
        self.assertEqual(crossed, [], got)

    def test_a_run_with_no_connector_gets_no_line_while_another_has_one(self):
        line = types.SimpleNamespace(text="Used: Mail")
        got = self.run_two({"with": line, "without": None})
        self.assertIs(got["with"], line)
        self.assertIsNone(got["without"])


class PerCall(unittest.TestCase):
    setUp = chosen_1306.Through.setUp
    turn_on = chosen_1306.Through.turn_on
    ask = chosen_1306.Through.ask

    def test_the_answer_notes_are_the_same_bytes_as_before(self):
        self.turn_on()
        body = self.ask()
        self.assertEqual(body["notes"], [chosen_1306.LINE])
        self.assertEqual(body["used"]["line"], chosen_1306.LINE)
        self.assertEqual(body["used"]["used"], ["Mail"])
        self.assertEqual(body["answer"], "The plan is on track.")


if __name__ == "__main__":
    unittest.main()

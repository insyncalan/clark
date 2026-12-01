"""Row 1865 (follow-up of 1474): the drop path of ask.build_request builds the request text a bounded number of times, not once per
dropped turn or passage, and gives the same request as the one-by-one loop it replaces. The reference below is a frozen copy of the old
build_request (the loop that rebuilt the whole request on every drop), kept here as an oracle. A call counter, no clock.

Run: python3 dev/run_tests.py test_ask_drop_path_1474
Fictional data only.
"""
import unittest
from unittest import mock

from _paths import SRC  # noqa: F401

from clark import ask


def old_build_request(question, passages, earlier=(), today="", partial=(), instructions=None, max_request=None, files=0, budget=None):
    """Frozen copy of build_request as it was before row 1865: _assemble once per dropped turn or passage."""
    budget = ask.BUDGET if budget is None else budget
    max_request = ask.MAX_REQUEST if max_request is None else max_request
    turns, gone = ask._trim(ask.check_question(question, earlier))
    chosen, kept, secret_out, left_out = [], [], 0, 0
    for n, p in enumerate(passages or ()):
        label, text = (p.label, p.text) if isinstance(p, ask.Passage) else (p[0], p[1])
        if len(text) > ask.MAX_PASSAGE:
            left_out += 1
            continue
        if ask._secret(text) or ask._secret(label):
            secret_out += 1
            continue
        chosen.append((label, text))
        kept.append(n)
    if len(chosen) > ask.MAX_PASSAGES or sum(len(t) for _l, t in chosen) > budget:
        keep, more = ask.choose(chosen, question, budget, ask.MAX_PASSAGES)
        left_out += more
        kept = [kept[i] for i in keep]
        chosen = [chosen[i] for i in keep]
    head = ask._head(today, partial)
    standing = ask._standing(instructions)
    dropped = 0
    while True:
        body, ids, hidden = ask._assemble(question, turns[dropped:], chosen, head, standing)
        if len(body) <= max_request:
            break
        if dropped < len(turns):
            dropped += 1
        elif len(chosen) > 1:
            ranked = ask._ranked(chosen, question)
            file_from = len(passages or ()) - files
            gone_at = next((i for i in reversed(ranked) if i and kept[i] < file_from), ranked[-1])
            del chosen[gone_at], kept[gone_at]
            left_out += 1
        else:
            raise ask.AskRefused(ask.TOO_MUCH)
    return ask.Request(text=body, question=question, passages=tuple(ids), hidden=hidden, dropped_turns=dropped + gone, left_out_secret=secret_out, kept=tuple(kept), left_out=left_out)


def counted():
    """(patcher, calls): a wrapper round _assemble that counts its calls."""
    real, calls = ask._assemble, []

    def wrap(*a, **k):
        calls.append(1)
        return real(*a, **k)
    return mock.patch.object(ask, "_assemble", wrap), calls


class Drop(unittest.TestCase):
    Q = "Where are we on the plan?"

    def setUp(self):
        for name, value in (("MAX_EARLIER_TURNS", 200), ("MAX_TURN", 400)):
            p = mock.patch.object(ask, name, value)
            p.start()
            self.addCleanup(p.stop)

    def turns(self, n, length=300):
        return [("user" if i % 2 == 0 else "assistant", (chr(65 + i % 26) + " ") * (length // 2)) for i in range(n)]

    def test_dropping_many_turns_builds_the_request_at_most_twice(self):
        turns = self.turns(200)
        patcher, calls = counted()
        with patcher:
            request = ask.build_request(self.Q, [("a.md", "alpha " * 20)], earlier=turns, max_request=400)
        self.assertEqual(request.dropped_turns, 200, "all 200 earlier turns had to go")
        self.assertLessEqual(len(calls), 2)

    def test_dropping_many_passages_builds_the_request_at_most_twice(self):
        passages = [(f"f{i}.md", f"word{i} " * 100) for i in range(120)]
        patcher, calls = counted()
        with patcher:
            request = ask.build_request(self.Q, passages, max_request=5000)
        self.assertGreater(request.left_out, 100)
        self.assertLessEqual(len(calls), 2)

    def test_the_request_is_the_same_as_the_one_by_one_loop_gives(self):
        cases = []
        for n_drop in (0, 1, 5, 200):         # the ceiling is set so that exactly about n_drop turns have to go
            turns = self.turns(200 if n_drop else 6)
            per_turn = len(ask._assemble(self.Q, turns, [("a.md", "alpha")])[0]) - len(ask._assemble(self.Q, turns[1:], [("a.md", "alpha")])[0])
            full = len(ask._assemble(self.Q, turns, [("a.md", "alpha")])[0])
            cases.append((turns, [("a.md", "alpha")], full - per_turn * n_drop if n_drop < 200 else 300, {}))
        # a fence word held only by the oldest turns: dropping them changes the fence, so the length is not a straight line
        turns = self.turns(30)
        turns[0] = ("user", "=====PASSAGE-BOUNDARY-0===== " * 10)
        turns[1] = ("assistant", "=====PASSAGE-BOUNDARY-1===== " * 10)
        full = len(ask._assemble(self.Q, turns, [("a.md", "alpha")])[0])
        for ceiling in range(full - 30, full - 3000, -97):
            cases.append((turns, [("a.md", "alpha")], ceiling, {}))
        # passages that go after the turns, files last, standing text, a head, hidden characters
        passages = [(f"f{i}.md", (f"word{i} " * 60) + ("​" * i)) for i in range(25)]
        for ceiling in (9000, 5000, 2500, 900):
            cases.append((self.turns(5), passages, ceiling, {"today": "01-12-2026", "instructions": {"all": "Be brief.", "project": "Use plain words."}}))
            cases.append((self.turns(5), passages, ceiling, {"files": 3}))
            cases.append((self.turns(0), passages, ceiling, {"files": 25}))
        self.assertGreater(len(cases), 20)
        for turns, passages, ceiling, extra in cases:
            try:
                old = old_build_request(self.Q, passages, earlier=turns, max_request=ceiling, **extra)
            except ask.AskRefused as e:
                with self.assertRaises(ask.AskRefused, msg=ceiling) as got:
                    ask.build_request(self.Q, passages, earlier=turns, max_request=ceiling, **extra)
                self.assertEqual(str(got.exception), str(e))
                continue
            new = ask.build_request(self.Q, passages, earlier=turns, max_request=ceiling, **extra)
            self.assertEqual(new, old, ceiling)
            self.assertEqual((new.text, new.passages, new.hidden, new.dropped_turns, new.left_out, new.kept), (old.text, old.passages, old.hidden, old.dropped_turns, old.left_out, old.kept))


if __name__ == "__main__":
    unittest.main()

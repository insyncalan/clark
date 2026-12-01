"""Row 1474: the passage caps are raised so the budget is reachable (ruling 28-11: MAX_PASSAGES 300, MAX_PASSAGE 4,000, 300 x 4,000 = BUDGET 1,200,000)."""
import unittest

from _paths import SRC  # noqa: F401

from clark import ask, ask_data


class TestThePassageCaps(unittest.TestCase):
    def test_the_passage_caps_can_reach_the_budget(self):
        self.assertEqual((ask.MAX_PASSAGES, ask.MAX_PASSAGE), (300, 4000))
        self.assertGreaterEqual(ask.MAX_PASSAGES * ask.MAX_PASSAGE, ask.BUDGET)

    def test_a_question_over_the_new_cap_keeps_the_cap_and_counts_one_left_out(self):
        many = [ask.Passage("p", f"{i} " + "x" * 50) for i in range(301)]
        kept, left = ask_data.choose(many, "q", ask.BUDGET, ask.MAX_PASSAGES)
        self.assertEqual((len(kept), left), (300, 1))
        built = ask.build_request("What is open?", many)
        self.assertEqual(built.left_out, 1)


if __name__ == "__main__":
    unittest.main()

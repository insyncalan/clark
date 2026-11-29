"""Row 1768: the click-and-wait helper the published use-case tests use (click_until in tests/test_glance_page.py).

Run: python3 dev/run_tests.py test_click_retry_1768
A load flake cannot be shown red by one run, so the helper itself is tested with a fake page: a click lost the first time is
repeated and the wait passes; a bar that is never clickable fails after the limit.
"""
import unittest

from test_glance_page import click_until, load_seconds


class FakePage:
    """Stands in for Pg: js() answers the three expressions click_until sends; the click is lost for the first `lose` clicks."""

    def __init__(self, test, present=True, lose=0, toggle=False, late=0):
        self.t, self.present, self.lose, self.clicks, self.opened = test, present, lose, 0, False
        self.toggle, self.late, self.polls, self.pending = toggle, late, 0, False      # toggle: a click flips the bar; late: it shows after this many OPEN polls

    def js(self, expr):
        if expr == "BAR":
            return self.present
        if expr == "CLICK":
            self.clicks += 1
            if self.clicks > self.lose:
                if self.toggle:
                    self.opened, self.pending, self.polls = (False, False, 0) if (self.opened or self.pending) else (not self.late, bool(self.late), 0)
                else:
                    self.opened = True
            return None
        if expr == "SHUT":
            return not (self.opened or self.pending)
        if expr == "OPEN":
            self.polls += 1
            if self.pending and self.polls > self.late:
                self.opened, self.pending = True, False
            return self.opened
        raise AssertionError(expr)


class ClickUntil(unittest.TestCase):
    def test_a_click_lost_the_first_time_is_repeated_and_the_wait_passes(self):
        p = FakePage(self, lose=2)
        click_until(p, "BAR", "CLICK", "OPEN", "opened", seconds=10, slice_seconds=0.2)
        self.assertTrue(p.opened)
        self.assertEqual(p.clicks, 3, "clicked again after each lost click, and not after it worked")

    def test_a_toggle_bar_that_opens_late_is_not_clicked_shut_again(self):
        p = FakePage(self, toggle=True, late=3)
        click_until(p, "BAR", "CLICK", "OPEN", "opened", seconds=10, slice_seconds=0.05, shut_expr="SHUT")
        self.assertTrue(p.opened)
        self.assertEqual(p.clicks, 1, "the bar was already opening: no second click that would shut it")

    def test_a_toggle_bar_without_the_guard_is_clicked_shut_which_is_why_the_guard_is_there(self):
        p = FakePage(self, toggle=True, late=3)
        with self.assertRaises(AssertionError):
            click_until(p, "BAR", "CLICK", "OPEN", "opened", seconds=0.3, slice_seconds=0.05)

    def test_a_toggle_bar_whose_first_click_is_lost_is_still_clicked_again(self):
        p = FakePage(self, toggle=True, lose=1)
        click_until(p, "BAR", "CLICK", "OPEN", "opened", seconds=10, slice_seconds=0.1, shut_expr="SHUT")
        self.assertEqual((p.opened, p.clicks), (True, 2))

    def test_a_bar_that_is_never_clickable_fails_after_the_limit(self):
        p = FakePage(self, present=False)
        with self.assertRaises(AssertionError) as caught:
            click_until(p, "BAR", "CLICK", "OPEN", "opened", seconds=0.3, slice_seconds=0.1)
        self.assertIn("opened", str(caught.exception))
        self.assertEqual(p.clicks, 0, "no click is sent at a bar that is not there")

    def test_a_click_that_never_opens_fails_after_the_limit_with_the_message(self):
        p = FakePage(self, lose=10 ** 6)
        with self.assertRaises(AssertionError) as caught:
            click_until(p, "BAR", "CLICK", "OPEN", "opened", seconds=0.5, slice_seconds=0.1)
        self.assertIn("opened", str(caught.exception))
        self.assertGreaterEqual(p.clicks, 2)

    def test_the_limit_is_20_s_idle_and_longer_when_the_box_is_loaded(self):
        self.assertEqual(load_seconds(load=0.0, cpus=16), 20)
        self.assertEqual(load_seconds(load=16.0, cpus=16), 45)
        self.assertEqual(load_seconds(load=8.0, cpus=16), 20 + 25 * 0.5)
        self.assertEqual(load_seconds(load=64.0, cpus=16), 45, "capped")


if __name__ == "__main__":
    unittest.main()

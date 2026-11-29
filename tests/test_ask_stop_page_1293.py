"""Row 1293 (delta 1772, AP7), Stop on the real page at 1400 and 900 in the Classic theme (prototype 2.0): a Stop pressed before the
provider is asked sends nothing and the page says so; a Stop pressed while the provider runs drops the late answer. A real browser,
the real page, the real Stop button and route; the answer comes from a STUB provider (nothing calls a model). Fictional data only.

Run: python3 dev/run_tests.py test_ask_stop_page_1293
"""
import threading
import unittest
from unittest import mock

from test_ask_change_page import Card
from test_ask_hidden_page_1293 import WAIT, at_rest, still_open
from test_server import chrome
from clark import ask, ask_data

LATE = "The plan is on track and the late answer says so.\nCITE: P1"
GATE = 30        # seconds a held server thread waits for the page; the test releases it long before


class Held(ask.StubProvider):
    """A provider that is running until the test lets it finish."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.running, self.go = threading.Event(), threading.Event()

    def ask(self, request):
        self.running.set()
        self.go.wait(GATE)
        return super().ask(request)


class StopOnThePage(Card):
    def stopped_signal(self):
        """An event set once the service has handled the Stop the page posted."""
        seen, real = threading.Event(), self.service.stop

        def stop_then_signal(*a, **k):
            try:
                return real(*a, **k)
            finally:
                seen.set()

        patch = mock.patch.object(self.service, "stop", stop_then_signal)
        patch.start()
        self.addCleanup(patch.stop)
        return seen

    def at(self, cdp, p, width):
        cdp.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": 900, "deviceScaleFactor": 1, "mobile": False}, p.sid)      # motion is already off: still_open pinned it before the load
        at_rest(p, "#ask-panel", f"the panel at {width}")

    def press_stop(self, p, handled):
        p.until("!!document.querySelector('#ask-stop')", "the Stop button is there", WAIT)
        at_rest(p, "#ask-stop", "the Stop button")
        self.assertTrue(p.js("(() => { const r = document.querySelector('#ask-stop').getBoundingClientRect(); return r.width > 0 && r.height > 0 && r.left >= 0 && r.right <= innerWidth; })()"), "Stop is whole on the page")
        p.js("document.querySelector('#ask-stop').click()")
        self.assertTrue(handled.wait(GATE), "the service took the Stop")

    def check_page(self, p, width):
        at_rest(p, "#ask-panel", f"the panel at {width}")
        self.assertTrue(p.js("document.documentElement.scrollWidth <= innerWidth"), f"{width}: no sideways scroll")
        panel = p.js("(() => { const r = document.querySelector('#ask-panel').getBoundingClientRect(); return {l: r.left, r: r.right}; })()")
        self.assertTrue(panel["l"] >= 0 and panel["r"] <= width, f"{width}: the panel is not clipped {panel}")

    def test_stop_before_the_provider_sends_nothing_at_1400_and_900(self):
        for width in (1400, 900):
            with self.subTest(width=width):
                self.provider.sent.clear()
                self.says("")
                self.provider.reply = LATE
                reading, go, handled = threading.Event(), threading.Event(), self.stopped_signal()
                real = ask_data.project_data

                def held_read(*a, **k):
                    reading.set()                          # the data is being read: the provider has not been asked yet
                    go.wait(GATE)
                    return real(*a, **k)

                with mock.patch.object(ask_data, "project_data", held_read), chrome() as cdp:
                    p = still_open(self, cdp)
                    self.at(cdp, p, width)
                    self.ask_it(p, "What is the state of the plan?")
                    self.assertTrue(reading.wait(GATE), "the data read began")
                    try:
                        self.press_stop(p, handled)
                    finally:
                        go.set()
                    p.until("document.querySelector('#ask-panel').innerText.includes(%r)" % ask.STOPPED, "the page says it stopped", WAIT)
                    text = p.js("document.querySelector('#ask-panel').innerText")
                    self.assertIn(ask.STOPPED, text, width)
                    self.assertNotIn("on track", text, f"{width}: no answer is shown")
                    self.assertEqual(self.provider.sent, [], f"{width}: nothing left the machine")
                    self.assertEqual(p.js("document.querySelectorAll('[data-role=assistant]:not(.problem)').length"), 0, width)
                    p.until("!document.querySelector('#ask-stop') && !!document.querySelector('#ask-send')", "the arrow is back", WAIT)
                    self.check_page(p, width)

    def test_a_late_answer_after_stop_is_not_shown_at_1400_and_900(self):
        for width in (1400, 900):
            with self.subTest(width=width):
                held = Held(reply=LATE)
                self.service.provider = held
                handled = self.stopped_signal()
                with chrome() as cdp:
                    p = still_open(self, cdp)
                    self.at(cdp, p, width)
                    self.ask_it(p, "What is the state of the plan?")
                    self.assertTrue(held.running.wait(GATE), "the provider is running")
                    try:
                        self.press_stop(p, handled)
                    finally:
                        held.go.set()                      # the provider now finishes with an answer after the Stop
                    p.until("document.querySelector('#ask-panel').innerText.includes(%r)" % ask.STOPPED, "the page says it stopped", WAIT)
                    text = p.js("document.querySelector('#ask-panel').innerText")
                    self.assertIn(ask.STOPPED, text, width)
                    self.assertNotIn("on track", text, f"{width}: nothing of the late answer is shown")
                    self.assertNotIn("late answer", text, width)
                    self.assertEqual(p.js("document.querySelectorAll('[data-ask-copy], [data-ask-used]').length"), 0, f"{width}: no answer card, copy or sources")
                    p.until("!document.querySelector('#ask-stop') && !!document.querySelector('#ask-send')", "the arrow is back", WAIT)
                    self.check_page(p, width)


if __name__ == "__main__":
    unittest.main()

"""Row 1293 (AP8, delta 1772), the kept dry run on the real page, in the Classic theme (prototype 2.0) at 1400 and 900: a dry run that
found the data busy shows its one plain line in the panel (no Apply, nothing saved) and leaves the reply usable: a second dry run of
the same reply works and gives the offer. A real browser, the real page and routes; the answer comes from a STUB provider. Fictional data only.

Run: python3 dev/run_tests.py test_ask_offer_kept_page_1293
"""
import unittest

from test_ask_hidden_page_1293 import WAIT, at_rest, still_open
from test_ask_rulings_page_1293 import Themed
from test_server import chrome
from clark import ask_apply

BUSY_LINE = ask_apply.BUSY
VIEW = ("(() => { const el = document.querySelector('[data-ask-refused]'); const r = el.getBoundingClientRect();"
        " return {left: r.left, right: r.right, w: r.width, clip: el.scrollWidth > el.clientWidth, scroll: document.documentElement.scrollWidth,"
        " inner: innerWidth, apply: document.querySelectorAll('[data-ask-apply]').length}; })()")
DRY = ("fetch('/api/ask/change/dry', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Clark-Token': "
       "JSON.parse(document.getElementById('clark-boot').textContent).token}, body: JSON.stringify({project: 'ABC', reply: %r})})"
       ".then(async (r) => ({status: r.status, body: await r.json()}))")


class OfferKeptPage(Themed):
    def test_a_failed_dry_run_leaves_the_reply_usable_at_1400_and_900(self):
        self.says(self.close_it())
        down = {"on": True}
        real = self.service.applier.ask_change

        def flaky(request, dry=True, expect=None):
            if down["on"] and dry is not False:
                return 503, {"ok": False, "code": "busy", "message": BUSY_LINE}
            return real(request, dry=dry, expect=expect)
        self.service.applier.ask_change = flaky
        with chrome() as cdp:
            p = still_open(self, cdp)
            self.ask_it(p)
            p.until("!!document.querySelector('[data-ask-change], [data-ask-refused]')", "the failed card appeared", WAIT)
            p.until("!!document.querySelector('[data-ask-refused]')", "the failed card shows its refusal line", WAIT)
            for width in (1400, 900):
                cdp.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": 900, "deviceScaleFactor": 1, "mobile": False}, p.sid)
                for scheme in ("light", "dark"):
                    p.js("document.documentElement.setAttribute('data-theme', %r)" % scheme)
                    tag = f"{scheme} {width}"
                    at_rest(p, "[data-ask-refused]", tag)
                    self.assertEqual(p.js("document.querySelector('[data-ask-refused]').textContent"), BUSY_LINE, tag)
                    got = p.js(VIEW)
                    self.assertEqual(got["apply"], 0, tag + ": nothing is offered while the dry run failed")
                    self.assertFalse(got["clip"], tag + ": the line is not clipped")
                    self.assertGreaterEqual(got["left"], 0, tag)
                    self.assertLessEqual(got["right"], got["inner"], tag)
                    self.assertLessEqual(got["scroll"], got["inner"], tag + ": no horizontal scroll")
            self.assertEqual(self.status(), "Open", "a failed dry run saved nothing")
            self.assertEqual(len(self.service.replies), 1, "the reply is still held")
            reply = next(iter(self.service.replies))
            down["on"] = False
            first = p.js(DRY % reply)
            self.assertEqual((first["status"], first["body"]["ok"], first["body"]["plans"][0]["ok"]), (200, True, True), "the same reply works now: " + str(first))
            self.assertEqual(first["body"]["plans"][0]["after"]["status"], "Closed")
            self.assertEqual(p.js(DRY % reply)["body"]["code"], "shown_already", "a dry run that worked is made once")
            self.assertEqual(self.status(), "Open", "a dry run saves nothing")


if __name__ == "__main__":
    unittest.main()

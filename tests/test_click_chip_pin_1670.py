"""Row 1670 AP3: the pin test for click_chip (tests/test_settings_head.py Head.click_chip, the person's click on a Settings menu chip).
The click waits until the chip takes pointer events: a chip with pointer-events none (as while the page is still settling) is not pressed;
the press comes after it does. The class borrows the helpers from Head and none of its tests, so the Head family is not run a second time.
Run: python3 dev/run_tests.py test_click_chip_pin_1670. Chrome is required: this test fails, never skips, without it."""
import unittest

from _paths import ROOT  # noqa: F401
from test_publish_dialog import Base
from test_server import chrome
import test_settings_head as _head      # the module, not the class: a Head imported by name is collected and run here too
from test_settings_head import FIRST, PAGES


class ClickChipPin(Base):
    open_settings = _head.Head.open_settings
    click_chip = _head.Head.click_chip
    trail = _head.Head.trail

    def test_C_the_menu_press_waits_until_the_chip_takes_pointer_events(self):
        """A chip that does not take pointer events yet (pointer-events none, as while the page is still settling) is not pressed; the press waits until it does, then the click reaches it."""
        with chrome() as cdp:
            p = self.page(cdp)
            self.open_settings(p, 1400, "light")
            name = next(n for sl, n, _ in PAGES if sl != FIRST)
            p.js("""(function(){ var chips = [...document.querySelectorAll('.set-nav .set-chip')]; window.__off = true; window.__peOn = null; window.__downWhileOff = null;
              chips.forEach(function(c){ c.style.setProperty('pointer-events', 'none'); });
              document.addEventListener('mousedown', function(){ if (window.__downWhileOff === null) window.__downWhileOff = window.__off; }, true);
              setTimeout(function(){ chips.forEach(function(c){ c.style.removeProperty('pointer-events'); }); window.__off = false; window.__peOn = performance.now(); }, 1500); })()""")
            self.click_chip(p, name)
            self.assertIsNotNone(p.js("window.__peOn"), "the press came only after the chip took pointer events (it was pressed while pointer-events was still none)")
            self.assertFalse(p.js("window.__downWhileOff"), "the button went down only after the chip took pointer events")


if __name__ == "__main__":
    unittest.main()

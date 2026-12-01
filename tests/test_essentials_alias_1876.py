"""Row 1876: Settings > Essentials has an Alias field under Your name. It holds one or more short names, comma separated, up to 100 characters in all;
it is saved, shown again after a reload, and empty is fine. Chrome is required: these tests fail, never skip, without it.
Run: python3 dev/run_tests.py test_essentials_alias_1876"""
import json
import unittest

import test_settings_head
from test_server import chrome, wait
from _new_page import reload_to_new_page

TYPE = """(() => { const b = document.getElementById('ess-alias'); b.focus(); b.value = %s; b.dispatchEvent(new Event('input', {bubbles: true}));
  b.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true, cancelable: true})); })()"""
DRAWN = "!!document.querySelector('#ess-alias') && !!document.querySelector('#essentials')"


class EssentialsAlias(test_settings_head.Head):
    # Head's own tests belong to test_settings_head; this file borrows only its helpers
    test_C_the_title_the_help_line_and_a_menu_item_for_each_page_that_exists = test_C_a_click_opens_the_page_and_marks_it_and_the_address_keeps_it = None
    test_C_keyboard_tab_to_a_menu_item_and_enter = test_C_the_list_is_at_the_left_at_900_and_wider_and_a_row_of_chips_below_900 = test_C_text_size_and_contrast_in_light_and_dark = None

    def saved(self):
        f = self.rig.data_dir / "settings.json"
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}

    def opened(self, cdp):
        p = self.page(cdp)
        self.open_settings(p, 1400, "light", page="profile")
        p.until(DRAWN, "Essentials drew its Alias row")
        return p

    def test_the_alias_row_is_right_under_your_name(self):
        with chrome() as cdp:
            p = self.opened(cdp)
            labels = p.js("[...document.querySelectorAll('#essentials .set-row .set-row-text label')].map(l => l.textContent)")
            self.assertEqual(labels[:2], ["Your name", "Alias"])
            self.assertEqual(p.js("document.getElementById('ess-alias').maxLength"), -1, "the limit is checked by clark, which says why")

    def test_a_value_is_saved_and_the_same_value_is_shown_after_a_reload(self):
        value = "Pat, PX, Patty"
        with chrome() as cdp:
            p = self.opened(cdp)
            p.js(TYPE % json.dumps(value))
            self.assertTrue(wait(lambda: self.saved().get("profile_alias") == value), "saved in settings.json")
            reload_to_new_page(p.js, "!!document.querySelector('#profile-btn')", "the page again (not the one being left)")
            p.until(DRAWN, "Essentials drew again")
            p.until(f"document.getElementById('ess-alias').value === {json.dumps(value)}", "the same value after the reload")

    def test_empty_is_fine(self):
        with chrome() as cdp:
            p = self.opened(cdp)
            p.js(TYPE % json.dumps("Pat, PX"))
            self.assertTrue(wait(lambda: self.saved().get("profile_alias") == "Pat, PX"))
            p.js(TYPE % json.dumps(""))
            self.assertTrue(wait(lambda: self.saved().get("profile_alias", None) == ""), "emptied and saved")
            self.assertFalse(p.js("!!document.getElementById('ess-alias-bad')"), "no refusal")
            reload_to_new_page(p.js, "!!document.querySelector('#profile-btn')", "the page again (not the one being left)")
            p.until(DRAWN, "Essentials drew again")
            self.assertEqual(p.js("document.getElementById('ess-alias').value"), "")

    def test_a_hundred_characters_are_kept_and_a_hundred_and_one_are_refused(self):
        with chrome() as cdp:
            p = self.opened(cdp)
            p.js(TYPE % json.dumps("A" * 100))
            self.assertTrue(wait(lambda: self.saved().get("profile_alias") == "A" * 100), "100 characters saved")
            p.js(TYPE % json.dumps("B" * 101))
            p.until("!!document.getElementById('ess-alias-bad')", "the refusal shows under the box")
            self.assertEqual(p.js("document.getElementById('ess-alias-bad').textContent"), "Your Alias is too long. Use 100 characters or fewer. Nothing was saved.")
            self.assertEqual(self.saved().get("profile_alias"), "A" * 100, "nothing was written")
            self.assertEqual(p.js("document.getElementById('ess-alias').value"), "B" * 101, "what was typed stays in the box")


if __name__ == "__main__":
    unittest.main()

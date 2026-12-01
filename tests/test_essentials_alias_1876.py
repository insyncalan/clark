"""Row 1876: Settings > Essentials has an Alias field under Your name. It holds one or more short names, comma separated, up to 100 characters in all;
it is saved, shown again after a reload, and empty is fine. Chrome is required: these tests fail, never skip, without it.
Run: python3 dev/run_tests.py test_essentials_alias_1876"""
import json
import threading
import time
import unittest

import test_settings_head
from test_server import chrome, wait
from _new_page import reload_to_new_page
from clark import changes, page, profile_settings, server as sv
from test_publish_route import EMPTY_BRANDING, USER

TYPE = """(() => { const b = document.getElementById('ess-alias'); b.focus(); b.value = %s; b.dispatchEvent(new Event('input', {bubbles: true}));
  b.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true, cancelable: true})); })()"""
BLUR = """(() => { const b = document.getElementById('%s'); b.focus(); b.value = %s; b.dispatchEvent(new Event('input', {bubbles: true}));
  b.dispatchEvent(new FocusEvent('blur')); })()"""      # headless Chrome's page has no focus, so a real blur never fires and is dispatched (as test_about_you does)
SETTLED = "!!document.querySelector('#ess-alias-bad') === %s"
LOOKS = ((1400, "light"), (1400, "dark"), (900, "light"), (900, "dark"))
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

    def test_the_alias_box_is_under_your_name(self):
        with chrome() as cdp:
            p = self.page(cdp)
            for w, mode in LOOKS:
                self.open_settings(p, w, mode, page="profile")
                p.until(DRAWN, "Essentials drew its Alias row")
                labels = p.js("[...document.querySelectorAll('#essentials .set-row .set-row-text label')].map(l => l.textContent)")
                self.assertEqual(labels[:2], ["Your name", "Alias"], f"{w} {mode}")
                self.assertEqual(p.js("document.getElementById('ess-alias').maxLength"), -1, "the limit is checked by clark, which says why")
                below = p.js("(() => { const n = document.getElementById('ess-name').getBoundingClientRect(), a = document.getElementById('ess-alias').getBoundingClientRect(); "
                             "return [a.top >= n.bottom - 1, a.width > 0, a.left >= 0, a.right <= window.innerWidth]; })()")
                self.assertEqual(below, [True, True, True, True], f"the Alias box is below the name box and inside the page at {w} {mode}")

    def test_the_alias_hint_shows_whole_in_the_box(self):
        # the hint is 15 px text, wider than the 16rem control cell of the other rows: it was cut off ("... or your ini") at 1400 and at 900
        measure = """(() => { const b = document.getElementById('ess-alias'), s = getComputedStyle(b), c = document.createElement('canvas').getContext('2d'); c.font = s.font;
          return [c.measureText(b.placeholder).width, b.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight)]; })()"""
        with chrome() as cdp:
            p = self.page(cdp)
            for w, mode in LOOKS:
                self.open_settings(p, w, mode, page="profile")
                p.until(DRAWN, "Essentials drew its Alias row")
                text, room = p.js(measure)
                self.assertGreater(room, 0)
                self.assertLessEqual(text, room, f"the Alias hint is {text:.0f} px wide in a box with {room:.0f} px of room at {w} {mode}")

    def test_many_names_comma_separated_are_saved_and_shown_again(self):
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

    def test_100_characters_save_and_101_are_refused(self):
        with chrome() as cdp:
            p = self.opened(cdp)
            p.js(TYPE % json.dumps("A" * 100))
            self.assertTrue(wait(lambda: self.saved().get("profile_alias") == "A" * 100), "100 characters saved")
            p.js(TYPE % json.dumps("B" * 101))
            p.until("!!document.getElementById('ess-alias-bad')", "the refusal shows under the box")
            self.assertEqual(p.js("document.getElementById('ess-alias-bad').textContent"), "Your Alias is too long. Use 100 characters or fewer. Nothing was saved.")
            self.assertEqual(self.saved().get("profile_alias"), "A" * 100, "nothing was written")
            self.assertEqual(p.js("document.getElementById('ess-alias').value"), "B" * 101, "what was typed stays in the box")
            # characters, not bytes: 100 of mixed one-, three- and four-byte characters save, 101 are refused
            many = ("é日😀" * 34)[:100]
            self.assertEqual(len(many), 100)
            p.js(TYPE % json.dumps(many))
            self.assertTrue(wait(lambda: self.saved().get("profile_alias") == many), "100 multibyte characters saved")
            p.until(SETTLED % "false", "the refusal went away")
            p.js(TYPE % json.dumps(many + "日"))
            p.until(SETTLED % "true", "101 multibyte characters are refused")
            self.assertEqual(p.js("document.getElementById('ess-alias-bad').textContent"), "Your Alias is too long. Use 100 characters or fewer. Nothing was saved.")
            self.assertEqual(self.saved().get("profile_alias"), many, "nothing was written")

    def test_the_alias_saves_on_blur_or_enter_and_a_refusal_stands(self):
        with chrome() as cdp:
            p = self.opened(cdp)
            p.js(TYPE % json.dumps("Pat, PX"))
            self.assertTrue(wait(lambda: self.saved().get("profile_alias") == "Pat, PX"), "Enter saved")
            p.js(BLUR % ("ess-alias", json.dumps("Patty")))
            self.assertTrue(wait(lambda: self.saved().get("profile_alias") == "Patty"), "a blur saved")
            p.js(BLUR % ("ess-alias", json.dumps("C" * 101)))
            p.until(SETTLED % "true", "a blur with 101 characters is refused")
            self.assertEqual(p.js("document.getElementById('ess-alias-bad').textContent"), "Your Alias is too long. Use 100 characters or fewer. Nothing was saved.")
            self.assertEqual(self.saved().get("profile_alias"), "Patty", "the refused text was not written")
            p.js("new Promise(r => setTimeout(r, 400))")
            self.assertTrue(p.js("!!document.getElementById('ess-alias-bad')"), "the refusal stands: nothing took it away")
            self.assertEqual(p.js("document.getElementById('ess-alias').getAttribute('aria-invalid')"), "true")
            self.assertEqual(p.js("document.getElementById('ess-alias').value"), "C" * 101, "what was typed stays in the box")
            self.assertEqual(self.saved().get("profile_alias"), "Patty")

    def test_essentials_and_about_you_show_the_same_alias(self):
        with chrome() as cdp:
            p = self.opened(cdp)
            self.assertTrue(p.js("!!document.getElementById('about-alias')"), "About you is on the same page")
            p.js(TYPE % json.dumps("Pat, PX"))
            self.assertTrue(wait(lambda: self.saved().get("profile_alias") == "Pat, PX"))
            self.assertEqual(p.js("document.getElementById('ess-alias').value"), "Pat, PX")
            reload_to_new_page(p.js, "!!document.querySelector('#profile-btn')", "the page again (not the one being left)")
            p.until(DRAWN + " && !!document.getElementById('about-alias')", "both drew again")
            p.until("document.getElementById('about-alias').value === 'Pat, PX'", "an Alias saved in Essentials shows in About you")
            p.js(BLUR % ("about-alias", json.dumps("Patty")))
            self.assertTrue(wait(lambda: self.saved().get("profile_alias") == "Patty"), "saved from About you")
            p.until("document.getElementById('ess-alias').value === 'Patty'", "an Alias saved in About you shows in Essentials")
            reload_to_new_page(p.js, "!!document.querySelector('#profile-btn')", "the page again (not the one being left)")
            p.until(DRAWN + " && !!document.getElementById('about-alias')", "both drew again")
            p.until("document.getElementById('about-alias').value === 'Patty' && document.getElementById('ess-alias').value === 'Patty'", "one value in both after a reload")

    def test_the_alias_survives_a_restart(self):
        with chrome() as cdp:
            p = self.opened(cdp)
            p.js(TYPE % json.dumps("Pat, PX"))
            self.assertTrue(wait(lambda: self.saved().get("profile_alias") == "Pat, PX"))
            self.restart_server()
            p = self.page(cdp)
            self.open_settings(p, 1400, "light", page="profile")
            p.until(DRAWN, "Essentials drew on the restarted server")
            p.until("document.getElementById('ess-alias').value === 'Pat, PX'", "the same Alias after a server restart")
            p.until("document.getElementById('about-alias').value === 'Pat, PX'", "and in About you")

    def restart_server(self):
        """Stop the test server and start a new one (new Profile object, new port) over the same data folder, as a restart of clark does."""
        rig = self.rig
        old = rig.httpd
        old.shutdown()
        old.server_close()
        rig.httpd = sv.LocalServer((sv.HOST, 0), data_for=rig.store.data_for, page_html=lambda: page.page_html(EMPTY_BRANDING),
                                   projects=lambda archived=False: [{"code": "PUB", "name": "Harbour Bridge Programme"}], publisher=rig.publisher,
                                   change=changes.make_change(rig.db, [], USER), undo=changes.make_undo(rig.db, [], USER),
                                   profile=profile_settings.Profile(rig.data_dir))
        rig.httpd.handle_error = lambda *a: None
        threading.Thread(target=rig.httpd.serve_forever, daemon=True).start()

    def test_saving_the_alias_leaves_name_and_email_alone(self):
        (self.rig.data_dir / "settings.json").write_text(json.dumps({"profile_name": "Sam Essential", "profile_email": "sam@example.test"}), encoding="utf-8")
        with chrome() as cdp:
            p = self.opened(cdp)
            p.until("document.getElementById('ess-name').value === 'Sam Essential'", "the name was read")
            p.js(TYPE % json.dumps("Pat, PX"))
            self.assertTrue(wait(lambda: self.saved().get("profile_alias") == "Pat, PX"))
            self.assertEqual((self.saved().get("profile_name"), self.saved().get("profile_email")), ("Sam Essential", "sam@example.test"), "the Alias save left name and email alone")
            self.assertEqual(p.js("[document.getElementById('about-name').value, document.getElementById('about-email').value]"), ["Sam Essential", "sam@example.test"])
            # the other way: a name saved leaves the Alias and the email alone
            p.js("""(() => { const b = document.getElementById('ess-name'); b.focus(); b.value = 'Sam Changed'; b.dispatchEvent(new Event('input', {bubbles: true}));
              b.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true, cancelable: true})); })()""")
            self.assertTrue(wait(lambda: self.saved().get("profile_name") == "Sam Changed"), "the name saved")
            self.assertEqual((self.saved().get("profile_alias"), self.saved().get("profile_email")), ("Pat, PX", "sam@example.test"), "the name save left Alias and email alone")
            self.assertEqual(p.js("document.getElementById('ess-alias').value"), "Pat, PX")

    def test_the_alias_row_has_no_overflow_at_900_and_1400(self):
        with chrome() as cdp:
            p = self.page(cdp)
            for w, mode in LOOKS:
                self.open_settings(p, w, mode, page="profile")
                p.until(DRAWN, "Essentials drew its Alias row")
                p.js(TYPE % json.dumps("D" * 101))
                p.until(SETTLED % "true", "the refusal shows")
                p.settled("the refusal finished drawing")
                look = p.js("""(() => { const e = document.documentElement, bad = document.getElementById('ess-alias-bad'), box = document.getElementById('ess-alias'),
                  row = box.closest('.set-row'), r = bad.getBoundingClientRect(), b = box.getBoundingClientRect();
                  return {page: e.scrollWidth <= window.innerWidth, row: row.scrollWidth <= row.clientWidth, line: bad.scrollWidth <= bad.clientWidth,
                    inside: r.left >= 0 && r.right <= window.innerWidth && b.left >= 0 && b.right <= window.innerWidth && r.width > 0 && r.height > 0,
                    whole: bad.textContent, shown: getComputedStyle(bad).overflow + '/' + getComputedStyle(bad).textOverflow}; })()""")
                where = f"at {w} {mode}: {look}"
                self.assertTrue(look["page"], "the page does not scroll sideways " + where)
                self.assertTrue(look["row"], "the Alias row does not scroll sideways " + where)
                self.assertTrue(look["line"], "the refusal line is not cut off " + where)
                self.assertTrue(look["inside"], "the refusal line and box are inside the window " + where)
                self.assertEqual(look["whole"], "Your Alias is too long. Use 100 characters or fewer. Nothing was saved.", where)
                self.assertNotIn("ellipsis", look["shown"], where)

    def test_an_about_you_save_never_writes_back_an_older_alias(self):
        # A: the Alias saved in Essentials stays when the name (then the email) is saved in About you afterwards.
        # Clark's answer to every save comes 0.4 s after the file is written, as on a slow computer (CI shard 3/10 of c3cbd2ccb): About you must not send the Alias it
        # had before Essentials' answer reached the page. Without the wait in Personal.jsx save() the name save writes the suggestion ('Sam, SE') over 'Pat, PX'.
        profile = self.rig.httpd.profile
        save = profile.save

        def slow_save(req):
            answer = save(req)
            time.sleep(0.4)
            return answer
        profile.save = slow_save
        self.addCleanup(setattr, profile, "save", save)
        with chrome() as cdp:
            p = self.opened(cdp)
            p.js(TYPE % json.dumps("Pat, PX"))
            self.assertTrue(wait(lambda: self.saved().get("profile_alias") == "Pat, PX"), "Essentials saved the Alias")
            p.js(BLUR % ("about-name", json.dumps("Sam Essential")))
            self.assertTrue(wait(lambda: self.saved().get("profile_name") == "Sam Essential"), "About you saved the name")
            self.assertEqual(self.saved().get("profile_alias"), "Pat, PX", "the name save wrote the Alias clark had when Settings opened over the new one")
            p.js(BLUR % ("about-email", json.dumps("sam@example.test")))
            self.assertTrue(wait(lambda: self.saved().get("profile_email") == "sam@example.test"), "About you saved the email")
            self.assertEqual(self.saved().get("profile_alias"), "Pat, PX", "the email save wrote an older Alias")
            p.js(TYPE % json.dumps("Patty"))
            self.assertTrue(wait(lambda: self.saved().get("profile_alias") == "Patty"))
            p.js(BLUR % ("about-name", json.dumps("Sam Changed")))
            self.assertTrue(wait(lambda: self.saved().get("profile_name") == "Sam Changed"))
            self.assertEqual(self.saved().get("profile_alias"), "Patty", "a second name save wrote an older Alias")

    ROW = """(() => { const r = document.querySelector(%s).closest('.set-row'), t = r.querySelector('.set-row-text').getBoundingClientRect(), c = r.querySelector('.set-row-ctl').getBoundingClientRect();
      return [Math.round(t.left), Math.round(t.width), Math.round(c.left), Math.round(c.width)]; })()"""

    def test_the_alias_row_is_laid_out_like_your_name(self):
        # B (AP1): same row style as Your name: the same label column and the same control column, and the hint still whole
        with chrome() as cdp:
            p = self.page(cdp)
            for w, mode in LOOKS:
                self.open_settings(p, w, mode, page="profile")
                p.until(DRAWN, "Essentials drew its Alias row")
                name = p.js(self.ROW % json.dumps("#ess-name"))
                alias = p.js(self.ROW % json.dumps("#ess-alias"))
                # the hint (279 px of 15 px text) needs a control column wider than Your name's 16rem, so the split of the row differs; everything else is the same
                self.assertEqual((alias[0], alias[2] + alias[3]), (name[0], name[2] + name[3]), f"[label left, control right] Alias {alias} vs Your name {name} at {w} {mode}")
                self.assertEqual(alias[0] + alias[1] + 16 - alias[2], name[0] + name[1] + 16 - name[2], f"the gap between the columns is the same at {w} {mode}")
                rows = p.js("(() => { const g = id => { const r = document.getElementById(id).closest('.set-row'), s = getComputedStyle(r); return [r.className, s.paddingTop, s.paddingBottom, s.columnGap]; }; return [g('ess-name'), g('ess-alias')]; })()")
                self.assertEqual(rows[0], rows[1], f"the Alias row has the row style of Your name at {w} {mode}")

    def test_the_refusal_stands_under_the_alias_box(self):
        # C (AP3, AP4): the refusal is under the BOX, in the box's column
        with chrome() as cdp:
            p = self.page(cdp)
            for w, mode in LOOKS:
                self.open_settings(p, w, mode, page="profile")
                p.until(DRAWN, "Essentials drew its Alias row")
                p.js(TYPE % json.dumps("D" * 101))
                p.until(SETTLED % "true", "the refusal shows")
                p.settled("the refusal finished drawing")
                b, m = p.js("""(() => { const f = e => { const r = document.getElementById(e).getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; }; return [f('ess-alias'), f('ess-alias-bad')]; })()""")
                self.assertGreaterEqual(m[1], b[3] - 1, f"the refusal top {m[1]:.0f} is under the box bottom {b[3]:.0f} at {w} {mode}")
                self.assertLessEqual(abs(m[0] - b[0]), 2, f"the refusal left {m[0]:.0f} is in the box column (left {b[0]:.0f}) at {w} {mode}")
                self.assertLessEqual(m[2], b[2] + 1, f"the refusal right {m[2]:.0f} stays inside the box column (right {b[2]:.0f}) at {w} {mode}")


if __name__ == "__main__":
    unittest.main()

"""Row 1115, S3: the Essentials card, first on the Settings Profile page, in a real browser at 1400 and 900 px, light and dark.
Run: python3 dev/run_tests.py test_settings_essentials_1115

Essentials holds nine settings on the shared setting row: Your name, Alias, Appearance, Spacing, Motion, Single-key slash commands, Backups, Publishing folder,
ask clark (a link that opens the All projects tab). The originals stay in their cards; each control here changes the same state. Chrome is required: these tests fail, never skip, without it."""
import unittest

import test_settings_head
from test_server import chrome
from _new_page import reload_to_new_page

WIDTHS = (1400, 900)
MODES = ("light", "dark")
NAMES = ["Your name", "Alias", "Appearance", "Spacing", "Motion", "Single-key slash commands", "Backups", "Publishing folder", "ask clark"]
ROWS = """[...document.querySelectorAll('#essentials .set-row')].map(r => r.querySelector('.set-row-text label').textContent)"""


# The test server has no backups to list and no asking switch, so the page's own fetch answers those routes, as test_backup_copy_focus and test_ask_settings do.
STUB = r"""(() => {
  const real = window.fetch.bind(window);
  const reply = (b) => new Response(JSON.stringify(b), { status: 200, headers: { "Content-Type": "application/json" } });
  let asking = true;
  window.fetch = (url, opts) => {
    if (String(url).startsWith("/api/ask-enabled")) {
      if (opts && opts.method === "POST") asking = JSON.parse(opts.body).enabled;
      else window.__askReads = (window.__askReads || 0) + 1;      // the reads the page has made, so a test can tell the row has asked again
      return Promise.resolve(reply({ ok: true, ask_enabled: asking, saved: true }));
    }
    if (String(url).startsWith("/api/backups/copy-folder")) return Promise.resolve(reply({ ok: true, folder: "/tmp/essentials-copy", message: "Saved." }));
    if (String(url).startsWith("/api/backups")) return Promise.resolve(reply({ ok: true, backups: [{ name: "b1", when: "today", kind_label: "Daily", size_text: "1 KB" }], status: "Fine.", newest_ok: true, keep: 5, keep_label: "Kept", keep_help: "h",
      copy_folder: "", copy_label: "Copy my backups to", copy_help: "Help.", copy_suggestions: [] }));
    return real(url, opts);
  };
})()"""


class Essentials(test_settings_head.Head):
    # Head's own tests belong to test_settings_head; this file borrows only its helpers
    test_C_the_title_the_help_line_and_a_menu_item_for_each_page_that_exists = test_C_a_click_opens_the_page_and_marks_it_and_the_address_keeps_it = None
    test_C_keyboard_tab_to_a_menu_item_and_enter = test_C_the_list_is_at_the_left_at_900_and_wider_and_a_row_of_chips_below_900 = test_C_text_size_and_contrast_in_light_and_dark = None

    def settings(self, cdp, w, mode):
        p = self.page(cdp, motion="no-preference")      # the Motion switch starts On: a Mac that reduces motion would start it Off
        p.js(STUB)      # the page is on the Dashboard: Settings draws afresh, and its cards read the stand-in
        self.open_settings(p, w, mode, page="profile")      # row 1024: Essentials is the first card of the Profile page
        self.drawn(p)
        return p

    def drawn(self, p):
        p.until("!!document.querySelector('#essentials') && document.querySelectorAll('#essentials .set-row').length === 9 && !!document.querySelector('#ess-safety-copy-box')",
                "Essentials drew its nine rows")

    def test_S3_essentials_is_the_first_card_of_the_profile_page(self):
        for w in WIDTHS:
            for mode in MODES:
                with self.subTest(width=w, mode=mode), chrome() as cdp:
                    p = self.settings(cdp, w, mode)
                    self.assertEqual(p.js("document.querySelector('.set-chip[aria-current]').textContent"), "Profile")
                    self.assertEqual(p.js("document.querySelector('.set-cards > section').id"), "essentials", "the first card")
                    self.assertEqual(p.js("document.querySelector('.set-cards > section h2').textContent"), "Essentials")
                    self.assertEqual(p.js("document.querySelector('.set-chip[aria-current]').getAttribute('aria-current')"), "page")
                    self.assertFalse(p.js("document.documentElement.scrollWidth > document.documentElement.clientWidth"), "no sideways scroll")

    def test_S3_the_eight_rows_are_there_on_the_shared_row_with_working_controls(self):
        for w in WIDTHS:
            for mode in MODES:
                with self.subTest(width=w, mode=mode), chrome() as cdp:
                    p = self.settings(cdp, w, mode)
                    self.assertEqual(p.js(ROWS), NAMES)
                    got = p.js("""[...document.querySelectorAll('#essentials .set-row')].map(r => { const c = r.querySelector('.set-row-ctl'), b = r.getBoundingClientRect(), k = c.getBoundingClientRect();
                        return [c.querySelector('input, button') !== null, k.right <= b.right + 1 && k.left >= b.left - 1]; })""")
                    self.assertTrue(all(g[0] and g[1] for g in got), f"each row has a control inside it: {got}")
                    # Appearance: Dark here is Dark in Personal too
                    p.js("document.querySelector('[data-ess-theme-pick=dark]').click()")
                    p.until("document.documentElement.dataset.theme === 'dark'", "Dark chosen from Essentials")
                    self.to_page(p, "appearance")
                    p.until("document.querySelector('[data-theme-pick=dark]').getAttribute('aria-checked') === 'true'", "Dark chosen from Essentials shows in Personal")
                    self.to_page(p, "profile")
                    p.js("document.querySelector('[data-ess-theme-pick=light]').click()")
                    p.until("!document.documentElement.dataset.theme", "Light")
                    self.to_page(p, "appearance")
                    p.until("document.querySelector('[data-theme-pick=light]').getAttribute('aria-checked') === 'true'", "Light shows in Personal")
                    self.to_page(p, "profile")
                    p.js("document.querySelector('[data-ess-theme-pick=system]').click()")
                    # Spacing
                    p.js("document.querySelector('[data-ess-density-pick=comfortable]').click()")
                    p.until("document.documentElement.dataset.density === 'comfortable'", "Spacing set from Essentials")
                    p.until("(document.querySelector('.toast .toast-text') || {}).textContent === 'Spacing: Comfortable.'", "Spacing set from Essentials saves at once with the same toast as Personal")
                    self.to_page(p, "appearance")
                    p.until("document.querySelector('input[name=density][value=comfortable]').checked", "Spacing set from Essentials shows in Personal")
                    self.to_page(p, "profile")
                    p.js("document.querySelector('[data-ess-density-pick=compact]').click()")
                    p.until("document.documentElement.dataset.density === 'compact'", "Compact again")
                    # Motion. A computer that asks for reduced motion (the Mac runner) loads with the switch off, so start from on
                    if p.js("document.querySelector('[data-ess-motion]').getAttribute('aria-checked')") != "true":
                        p.js("document.querySelector('[data-ess-motion]').click()")
                    p.until("document.querySelector('[data-ess-motion]').getAttribute('aria-checked') === 'true' && !document.documentElement.dataset.motion", "Motion starts on")
                    p.js("document.querySelector('[data-ess-motion]').click()")
                    p.until("document.documentElement.dataset.motion === 'reduce' && document.querySelector('[data-ess-motion]').getAttribute('aria-checked') === 'false'", "Motion off reduces motion")
                    p.js("document.querySelector('[data-ess-motion]').click()")
                    p.until("!document.documentElement.dataset.motion", "Motion on again")
                    # Single-key slash commands: the same switch as in Personal
                    p.js("document.querySelector('[data-ess-keys]').click()")
                    p.until("document.querySelector('[data-ess-keys]').getAttribute('aria-checked') === 'false'", "the keys switch is off")
                    self.to_page(p, "appearance")
                    p.until("document.querySelector('#personal .switch').getAttribute('aria-checked') === 'false'", "the keys switch is one state")
                    self.to_page(p, "profile")
                    p.js("document.querySelector('[data-ess-keys]').click()")
                    p.until("document.querySelector('[data-ess-keys]').getAttribute('aria-checked') === 'true'", "keys on again")
                    self.to_page(p, "appearance")
                    p.until("document.querySelector('#personal .switch').getAttribute('aria-checked') === 'true'", "keys on again in Personal")
                    self.to_page(p, "profile")
                    # Your name: saved, and About you shows it
                    p.js("""(() => { const b = document.getElementById('ess-name'); b.focus(); b.value = 'Sam Essential'; b.dispatchEvent(new Event('input', {bubbles: true})); b.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true, cancelable: true})); })()""")
                    p.until("document.getElementById('about-name').value === 'Sam Essential'", "the name saved from Essentials shows in About you")
                    # Backups: the copy-folder box and its Save are there
                    p.until("!!document.querySelector('#essentials [data-ess-copy-save]') && !!document.querySelector('#essentials #ess-safety-copy-box')", "the Backups row drew")      # the row draws after its list is read: a slow runner had not drawn it yet
                    self.assertTrue(p.js("!!document.querySelector('#essentials [data-ess-copy-save]') && !!document.querySelector('#essentials #ess-safety-copy-box')"))
                    p.js("""(() => { const b = document.getElementById('ess-safety-copy-box'); b.focus(); b.value = '/tmp/essentials-copy'; b.dispatchEvent(new Event('input', {bubbles: true})); document.querySelector('[data-ess-copy-save]').click(); })()""")
                    p.until("!!document.querySelector('#ess-safety-copy-said p.success')", "the copy folder saved from Essentials")
                    # Publishing folder: Choose folder is there (the project is open)
                    self.assertTrue(p.js("!!document.querySelector('#essentials [data-ess-choose-local]')"))
                    # ask clark: no switch here any more (row 1294); the one row opens the All projects tab of the ask clark page
                    self.assertFalse(p.js("!!document.querySelector('[data-ess-ask]') || /Asking on or off/.test(document.getElementById('essentials').textContent)"), "no asking switch on Essentials")
                    p.js("document.querySelector('[data-ess-ask-open]').click()")
                    p.until("!!document.querySelector('[data-ask-tab=all][aria-current=true]') && !!document.querySelector('#ai-settings')", "the link opened the All projects tab of ask clark")
                    self.to_page(p, "profile")
                    self.to_page(p, "profile")
                    self.assertFalse(p.js("document.documentElement.scrollWidth > document.documentElement.clientWidth"), "no sideways scroll")
                    self.assertEqual(p.js("[...document.querySelectorAll('[id]')].map(e => e.id).filter((id, i, a) => a.indexOf(id) !== i)"), [], "no id is on the page twice")

    def test_1294_the_ask_clark_row_is_a_link_to_the_all_projects_tab_in_the_approved_words(self):
        for w in WIDTHS:
            with self.subTest(width=w), chrome() as cdp:
                p = self.settings(cdp, w, "light")
                self.assertEqual(p.js("document.querySelector('#ess-ask').closest('.set-row').querySelector('.set-row-text label').textContent"), "ask clark")
                self.assertEqual(p.js("document.getElementById('ess-ask-line').textContent"), "Connections, model, folders, instructions and slash commands for every project")
                self.assertEqual(p.js("document.querySelector('[data-ess-ask-open]').textContent"), "Open All projects")
                self.assertEqual(p.js("document.querySelectorAll('#essentials [aria-pressed]').length"), 0, "no on/off switch for asking here")
                self.assertTrue(p.js("(() => { const r = document.querySelector('[data-ess-ask-open]').getBoundingClientRect(); return r.width > 0 && r.right <= window.innerWidth; })()"), f"the link is inside the page at {w}")
                self.assertFalse(p.js("document.documentElement.scrollWidth > document.documentElement.clientWidth"), f"no sideways scroll at {w}")
                p.js("document.querySelector('[data-ess-ask-open]').click()")
                p.until("(document.querySelector('.set-chip[aria-current]') || {}).textContent === 'Claude and AI' && !!document.querySelector('[data-ask-tab=all][aria-current=true]') && !!document.querySelector('#ai-settings')",
                        "the link opens the ask clark page on its All projects tab")
                self.assertFalse(p.js("!!document.querySelector('[data-ask-switch]')"), "the project's own parts are not shown: it is the All projects tab")

    def test_S3_motion_follows_the_computers_reduced_motion_setting_until_it_is_chosen(self):
        # (system asks to reduce?, remembered value, switch shown on?, page reduced?)
        for system, kept, shown, reduced in (("reduce", None, "false", True), ("no-preference", None, "true", False),
                                             ("reduce", "on", "true", False), ("no-preference", "off", "false", True)):
            with self.subTest(system=system, kept=kept), chrome() as cdp:
                p = self.page(cdp)
                cdp.call("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-motion", "value": system}]}, p.sid)
                p.js("localStorage.removeItem('clark.motion'); " + ("localStorage.setItem('clark.motion', %r); " % kept if kept else ""))
                reload_to_new_page(p.js, "document.readyState === 'complete'", "the page reloaded under the emulated setting")
                p.js(STUB)
                self.open_settings(p, 1400, "light", page="profile")
                self.drawn(p)
                self.assertEqual(p.js("document.querySelector('[data-ess-motion]').getAttribute('aria-checked')"), shown)
                self.assertEqual(p.js("document.documentElement.dataset.motion === 'reduce'"), reduced)

    def test_S3_the_originals_stay_in_their_cards_and_the_rows_are_searchable(self):
        with chrome() as cdp:
            p = self.settings(cdp, 1400, "light")
            for slug, sel in (("profile", "#about-name"), ("appearance", "[data-theme-pick=dark]"), ("appearance", "input[name=density]"), ("appearance", "#personal .switch"),
                              ("backups", "#safety-copy-box"), ("folder", "#local-folder [data-choose-local]"), ("claude", "[data-ask-switch]")):
                self.to_page(p, slug)
                p.until(f"!!document.querySelector({sel!r})", sel + " stays in its own card")
            self.to_page(p, "profile")
            p.js("""(() => { const b = document.getElementById('set-search-box'); b.focus(); b.value = 'motion'; b.dispatchEvent(new Event('input', {bubbles: true})); })()""")
            p.until("[...document.querySelectorAll('#essentials .set-row')].filter(r => !r.hidden).length === 1", "the Motion row is the one row left in Essentials")
            self.assertEqual(p.js("[...document.querySelectorAll('#essentials .set-row:not([hidden]) label')].map(l => l.textContent)"), ["Motion"])


if __name__ == "__main__":
    unittest.main()

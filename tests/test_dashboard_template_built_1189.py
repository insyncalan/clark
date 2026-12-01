"""Row 1189 (epic), PR-A: guards that are GREEN TODAY (pins, not red-first) and must stay green through the PRs that move the
Dashboard's built-in sections onto the template library. No browser (quick tier), no product code.

1. An older report keeps the sections it has (types glance, usecases, milestones, docs, current) with their titles: store and published file.
2. The Word and Excel exports of the milestones and use-cases sections say what the store tables say (ruling 5 A: data level).
3. The published file's data block carries the same section types and the same table rows as publish.select() (the view's input).

Entry points used: publish.select (what the view reads), publish.render and publish.data_block (the published file's data block),
docx_build.build (Word), excel_client.workbook_bytes (Excel). The store is the fictional DemoStore of tests/_demo.py; the plant is
tests/fixtures/publish-plant.json.

Run: python3 dev/run_tests.py test_dashboard_template_built_1189
"""
import io
import json
import re
import unittest

from _paths import ROOT, SRC   # noqa: F401

import _demo as _d
import _publish_fixture as fx
from openpyxl import load_workbook
from clark import docx_build, docx_read, excel_client, order, publish

OLD_TYPES = ("glance", "usecases", "milestones", "docs", "current")
PUBLISHED_OLD = ("current", "glance", "usecases", "milestones")      # the plant's published sections; select() leaves a docs section out, so it is pinned in the store only
SHELL = '<html lang="en-GB"><head><meta charset="utf-8"><title>x</title></head><body></body></html>'


def plant_published(extra=()):
    i = fx.inputs()
    i["sections"] = [x for x in i["sections"] if x["type"] in PUBLISHED_OLD] + list(extra)
    return publish.select(i)


def heads(pub):
    return [b["text"] for b in docx_read.read(docx_build.build(pub), "r.docx").blocks if b["kind"] == "heading"]


def sheet_rows(pub, name):
    ws = load_workbook(io.BytesIO(excel_client.workbook_bytes(pub)))[name]
    return [[c.value for c in r] for r in ws.iter_rows(min_row=5)]


class OlderTypesKeepTheirWords(unittest.TestCase):
    def test_existing_report_with_older_type_keeps_its_words(self):
        """Green on arrival (a pin, not a red-first). A report that holds each older type keeps its type and title, read from the
        store and, for the four types the published file carries, in the published sections in order."""
        demo = _d.DemoStore()
        self.addCleanup(demo.close)
        s = demo.store
        for t in OLD_TYPES:
            with s.step("dashboard", _d.USER) as st:
                st.create("report_sections", {"project": "ABC", "type": t, "title": "ZQ-Old " + t,
                                              "sort_order": order.end_slot(order.in_order(s.read("report_sections", "ABC")))})
        rows = order.in_order(s.read("report_sections", "ABC"))[-len(OLD_TYPES):]
        self.assertEqual([(r["type"], r["title"]) for r in rows], [(t, "ZQ-Old " + t) for t in OLD_TYPES])
        pub = plant_published()
        self.assertEqual([x["type"] for x in pub["sections"]], list(PUBLISHED_OLD))
        self.assertEqual([x["title"] for x in pub["sections"]], ["Current state", "At a glance", "Use cases", "Milestones"])


class ExportsMatchTheBuiltIns(unittest.TestCase):
    def test_word_and_excel_export_match_built_in(self):
        """Green on arrival (a pin, not a red-first). Word prints the headings of the built-in sections in order, with the kept use
        case; Excel's Milestones and Use cases sheets hold exactly the kept rows of the store tables, id and name. The section keeps
        its store type under every ruling, so these stay equal in PR-B to PR-D."""
        pub = plant_published()
        h = heads(pub)
        self.assertEqual([x for x in h if x in ("Current state", "At a glance", "Use cases", "Milestones")],
                         ["Current state", "At a glance", "Use cases", "Milestones"])
        self.assertIn("1.1 Passenger flow ZQ-KEEP-USECASE-1", h)
        ms = sheet_rows(pub, "Milestones")
        self.assertEqual([(r[0], r[1]) for r in ms], [(m["id"], m["name"]) for m in excel_client.rows_of(pub, "milestones")])
        self.assertEqual([r[0] for r in ms], ["PUB-M-001", "PUB-M-002"])
        uc = sheet_rows(pub, "Use cases")
        self.assertEqual([r[0] for r in uc], [u["id"] for u in excel_client.rows_of(pub, "use_cases")])
        self.assertEqual([r[0] for r in uc], ["PUB-U-001"])


class PublishedFileMatchesTheView(unittest.TestCase):
    def test_published_file_matches_view_for_templated_sections(self):
        """Green on arrival (a pin, not a red-first). The file's data block holds the same sections (type, title, order) and the
        same milestone and use-case rows as publish.select(), the input of the view."""
        pub = plant_published()
        text = publish.render(pub, SHELL, "2026-10-28", "t")
        block = json.loads(re.search(r'id="clark-data">(.*?)</script>', text, re.S).group(1))
        self.assertEqual([(x["type"], x["title"]) for x in block["sections"]], [(x["type"], x["title"]) for x in pub["sections"]])
        self.assertEqual([m["id"] for m in block["data"]["milestones"]], ["PUB-M-001", "PUB-M-002"])
        self.assertEqual([u["id"] for u in block["data"]["use_cases"]], ["PUB-U-001"])
        self.assertEqual(block["data"]["milestones"], json.loads(json.dumps(pub["data"]["milestones"])))
        self.assertEqual(block["data"]["use_cases"], json.loads(json.dumps(pub["data"]["use_cases"])))


PAGE = SRC / "clark" / "page" / "src"


def jsx(name):
    return (PAGE / "components" / name).read_text(encoding="utf-8")


def templates_entry(entry_id, store_type):
    text = (PAGE / "logic" / "templates.js").read_text(encoding="utf-8")
    block = text[text.index("export const TEMPLATES"):text.index("export const LATER")]
    return re.search(r'\{ id: "%s",[^\n]*?type: "%s"' % (entry_id, store_type), block)


class SupportingDocumentsFromTemplate(unittest.TestCase):
    def test_supporting_documents_comes_from_the_documents_and_links_template(self):
        """Row 1189 AP6: Section.jsx has no `docs` branch; the old docs section is drawn only by LegacySection.jsx; the library
        holds the Files and links template whose store type is doclinks."""
        self.assertIsNotNone(templates_entry("docs-links", "doclinks"))
        self.assertEqual(re.findall(r'section\.type === "docs"', jsx("Section.jsx")), [])
        self.assertEqual(len(re.findall(r'section\.type === "docs"', jsx("LegacySection.jsx"))), 1)


class AtAGlanceFromTemplate(unittest.TestCase):
    def test_at_a_glance_comes_from_the_glance_template(self):
        """Row 1189 AP4: Section.jsx has no `glance` branch; the old glance section is drawn only by LegacySection.jsx; the library
        holds glance-template whose store type is glancetemplate."""
        self.assertIsNotNone(templates_entry("glance-template", "glancetemplate"))
        self.assertEqual(re.findall(r'section\.type === "glance"', jsx("Section.jsx")), [])
        self.assertEqual(len(re.findall(r'section\.type === "glance"', jsx("LegacySection.jsx"))), 1)


class UseCasesFromTemplate(unittest.TestCase):
    def test_use_cases_comes_from_a_library_template(self):
        """Row 1189 AP2 (C1): Section.jsx and Dashboard.jsx's fileDraws have no usecases branch of their own; templateFor gives the
        usecases section its view and Configure parts (templates/index.js BUILT_IN_PARTS) and the Edit part comes from templateEdit.
        The TEMPLATES entry itself moves in C2."""
        self.assertEqual(re.findall(r'(?:section|s)\.type === "usecases"', jsx("Section.jsx")), [])
        self.assertEqual(re.findall(r's\.type === "usecases"', jsx("Dashboard.jsx")), [])
        idx = (PAGE / "templates" / "index.js").read_text(encoding="utf-8")
        self.assertIn("BUILT_IN_PARTS", idx)
        self.assertIn("Configure: usecases.Configure", idx)
        self.assertIn("BUILT_IN_EDITS", (PAGE / "edit" / "templates" / "index.js").read_text(encoding="utf-8"))

    def test_use_cases_is_a_templates_entry_not_a_built_in(self):
        """Row 1189 AP2 (C2): the use cases card is a TEMPLATES entry (type usecases, builtIn true, id built-in-usecases), not a BUILT_INS one;
        list offers it only while the report has no usecases section."""
        import shutil
        import subprocess
        script = (f'import * as T from {json.dumps((PAGE / "logic" / "templates.js").as_uri())}; const u = (a) => a.filter((x) => x.type === "usecases");'
                  'console.log(JSON.stringify({t: u(T.TEMPLATES).map((x) => [x.id, x.builtIn]), b: u(T.BUILT_INS).length,'
                  ' none: u(T.list({sections: []})).length, has: u(T.list({sections: [{id: "a", type: "usecases"}]})).length}));')
        got = subprocess.run([shutil.which("node"), "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertEqual(json.loads(got.stdout), {"t": [["built-in-usecases", True]], "b": 0, "none": 1, "has": 0})


class MilestonesFromTemplate(unittest.TestCase):
    def test_milestones_comes_from_a_library_template(self):
        """Row 1189 AP3 (D1): Section.jsx and Dashboard.jsx's fileDraws have no milestones branch of their own; templateFor gives the
        milestones section its view and Configure parts (templates/index.js BUILT_IN_PARTS) and the Edit part comes from templateEdit.
        The TEMPLATES entry itself moves in D2."""
        self.assertEqual(re.findall(r'(?:section|s)\.type === "milestones"', jsx("Section.jsx")), [])
        self.assertEqual(re.findall(r's\.type === "milestones"', jsx("Dashboard.jsx")), [])
        idx = (PAGE / "templates" / "index.js").read_text(encoding="utf-8")
        self.assertIn("milestones: Object.freeze({ view: milestones.View", idx)
        self.assertIn("Configure: milestones.Configure", idx)
        self.assertIn("milestones", (PAGE / "edit" / "templates" / "index.js").read_text(encoding="utf-8").split("BUILT_IN_EDITS = ")[1])


class LegacyModuleIsTheOnlyDrawer(unittest.TestCase):
    def test_legacy_section_is_the_only_file_that_draws_old_glance_and_docs(self):
        """Row 1189 R1 (legacy module): no other component draws a saved old glance or docs section, and Section.jsx calls the
        legacy module for them."""
        import glob
        import os
        for f in sorted(glob.glob(str(PAGE / "components" / "*.jsx"))):
            n = os.path.basename(f)
            if n in ("LegacySection.jsx", "Dashboard.jsx"):
                continue
            self.assertEqual(re.findall(r'\.type === "(?:glance|docs)"', open(f, encoding="utf-8").read()), [], n)
        sec = jsx("Section.jsx")
        self.assertIn('import { LegacySection, isLegacy } from "./LegacySection.jsx"', sec)
        self.assertIn("<LegacySection ", sec)
        leg = jsx("LegacySection.jsx")
        self.assertIn('new Set(["glance", "docs"])', leg)
        self.assertIn("<Glance ", leg)
        self.assertIn("<Documents />", leg)
        self.assertIn("<tools.DocumentsEdit ", leg)
        self.assertNotIn("<Glance ", sec)
        self.assertNotIn("<Documents ", sec)


def library_text():
    text = (PAGE / "logic" / "templates.js").read_text(encoding="utf-8")
    return text[text.index("export const TEMPLATES"):text.index("const missing")]      # TEMPLATES, LATER and BUILT_INS


def in_library(t):
    return bool(re.search(r'type: "%s"|builtIn\("%s"' % (t, t), library_text()))


class EveryDefaultTypeHasATemplate(unittest.TestCase):
    # Older types kept only so existing reports still open (ACCEPTS in templates.js); a new project starts with none of them.
    KEPT_OLDER = (
        "current",    # the old Current state text; "Header and Text" (type text) replaced it
        "glance",     # the old At a glance; glancetemplate replaced it, LegacySection.jsx draws it
        "docs",       # the old Supporting documents; doclinks replaced it, LegacySection.jsx draws it
    )

    def test_every_default_section_type_has_a_template(self):
        """Row 1189 case 6. Every type in default_sections.py has a TEMPLATES or BUILT_INS entry, or is a KEPT_OLDER type. Fails if a
        default section is added with a type no entry makes (e.g. a new {"type": "zqnew"} line in DEFAULTS), or if the entry of
        a default type is deleted from templates.js."""
        src = (SRC / "clark" / "default_sections.py").read_text(encoding="utf-8")
        types = set(re.findall(r'\{"type": "([a-z0-9]+)"', src))
        self.assertTrue({"text", "workitems", "doclinks"} <= types, types)
        for t in sorted(types):
            self.assertTrue(in_library(t) or t in self.KEPT_OLDER, t)
        # The list stays honest: each kept older type is still accepted by the page
        # (fails if a KEPT_OLDER name is dropped from ACCEPTS, which would stop old reports opening).
        accepts = re.search(r"export const ACCEPTS = \{[^\n]*", (PAGE / "logic" / "templates.js").read_text(encoding="utf-8")).group(0)
        for t in self.KEPT_OLDER:
            self.assertIn('"%s"' % t, accepts, t)


class BuiltInBranchRemovedWithItsTemplate(unittest.TestCase):
    def test_a_built_in_branch_is_removed_only_with_its_template(self):
        """Row 1189 case 1. For glance, usecases, milestones, docs: where Section.jsx has no branch, a library entry makes the type
        (usecases, milestones, docs) or LegacySection.jsx draws it (glance, docs); none is left drawn by neither. Fails if a branch
        is cut from Section.jsx while its TEMPLATES/BUILT_INS entry is deleted, or LegacySection.jsx loses its glance or docs branch."""
        sec = jsx("Section.jsx")
        leg = jsx("LegacySection.jsx")
        for t in ("glance", "usecases", "milestones", "docs"):
            if re.search(r'type === "%s"' % t, sec):
                continue      # still drawn by its own branch
            drawn = in_library(t) or bool(re.search(r'type === "%s"' % t, leg))
            self.assertTrue(drawn, t + " is drawn by no branch, no template and not the legacy module")
        self.assertTrue(in_library("usecases") and in_library("milestones"))


if __name__ == "__main__":
    unittest.main()

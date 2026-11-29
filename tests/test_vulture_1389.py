"""Row 1389 (delta 1785), AP4: vulture no longer reports `tools` (ai_menu.py) or `table_` (changes.py) as unused.
Run: python3 dev/run_tests.py test_vulture_1389
The AST rule is the one vulture applies (a name that is never read, or deleted, is unused); it runs everywhere. If vulture is importable it is also run."""
import ast
import subprocess
import sys
import unittest

from _paths import ROOT, SRC  # noqa: F401  (puts src/ on the path)
from clark import ai_menu


def find(tree, cls, name):
    scope = tree
    if cls:
        scope = next(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == cls)
    return next(n for n in ast.walk(scope) if isinstance(n, ast.FunctionDef) and n.name == name)


class Recorder(ai_menu.Provider):
    name = "TestAI"

    def __init__(self):
        self.calls = []

    def status(self):
        return "ready"

    def ask(self, prompt, tools=()):
        self.calls.append((prompt, tools))
        return "<<<SUGGESTION\nBetter text, 03-11-2026.\nSUGGESTION>>>"


class VultureNames(unittest.TestCase):
    def test_tools_is_not_reported_unused(self):
        path = ROOT / "src" / "clark" / "ai_menu.py"
        fn = find(ast.parse(path.read_text(encoding="utf-8")), "Provider", "ask")
        self.assertIn("tools", [a.arg for a in fn.args.args])
        used = [n for stmt in fn.body for n in ast.walk(stmt) if isinstance(n, ast.Name) and n.id == "tools" and isinstance(n.ctx, (ast.Load, ast.Del))]
        self.assertTrue(used, "`tools` is only a parameter of Provider.ask: vulture reports it unused")
        try:
            import vulture  # noqa: F401
        except ImportError:
            return
        out = subprocess.run([sys.executable, "-m", "vulture", str(path)], capture_output=True, text=True, timeout=120).stdout
        self.assertNotIn("unused variable 'tools'", out)

    def test_the_caller_still_passes_tools_by_keyword(self):
        prov = Recorder()
        ai_menu.suggest(prov, "rewrite", "Some text, due 03-11-2026.", "plain")
        self.assertEqual(len(prov.calls), 1)
        self.assertEqual(prov.calls[0][1], ())
        self.assertIsInstance(prov.calls[0][1], tuple)

    def test_the_base_ask_still_raises(self):
        with self.assertRaises(NotImplementedError):
            ai_menu.Provider().ask("x")
        with self.assertRaises(NotImplementedError):
            ai_menu.Provider().ask("x", tools=("a",))

    def test_table_is_not_reported_unused(self):
        tree = ast.parse((ROOT / "src" / "clark" / "changes.py").read_text(encoding="utf-8"))
        kept = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "kept" and 1800 <= n.lineno <= 1860]
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0].args.args[0].arg, "_table")


if __name__ == "__main__":
    unittest.main()

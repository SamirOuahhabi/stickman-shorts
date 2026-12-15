import ast
import unittest

from helpers import REPO
from stickman_shorts.config import STYLE_DEFAULTS


class ActingSyncTests(unittest.TestCase):
    def test_engine_acting_defaults_match_config(self):
        tree = ast.parse((REPO / "blender" / "engine.py").read_text())
        node = next(n for n in tree.body if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "ACTING" for t in n.targets))
        acting = {kw.arg: ast.literal_eval(kw.value) for kw in node.value.keywords}
        self.assertEqual(acting, STYLE_DEFAULTS["acting"])


if __name__ == "__main__":
    unittest.main()

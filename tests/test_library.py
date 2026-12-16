"""Asset library (SPEC 10.1, 10.4): index, validation, STICKMAN_LIBRARY_PATH, scaffolds, CLI, preview."""
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import REPO, cli
from stickman_shorts import library

LANDMARKS = {f"landmark_{k}" for k in "hospital civic tower school shop bank factory".split()}


def extra_root(td, kind="prop", aid="crate"):
    root = Path(td)
    library.scaffold(kind, aid, root=root)
    return root


class Index(unittest.TestCase):
    def test_builtin_assets_valid(self):
        index, problems = library.scan([REPO / "library"])
        self.assertEqual(problems, [])
        self.assertTrue(LANDMARKS | {"street"} <= set(index))
        self.assertTrue(index["street"]["meta"]["street"])
        self.assertEqual(sorted(index["street"]["meta"]["marks"]), ["centre", "left", "right"])

    def test_extra_root_discovered(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ, {"STICKMAN_LIBRARY_PATH": str(extra_root(td))}):
            index, problems = library.scan()
            self.assertEqual(problems, [])
            self.assertIn("crate", index)
            self.assertIn("street", index)

    def test_id_collision_with_builtin_is_error(self):
        with tempfile.TemporaryDirectory() as td:
            d = extra_root(td, "set", "clash") / "sets" / "clash"
            meta = json.loads((d / "asset.json").read_text())
            shutil.move(d, Path(td) / "sets" / "street")  # folder name = id, so rename both
            (Path(td) / "sets" / "street" / "asset.json").write_text(json.dumps(dict(meta, id="street")))
            with mock.patch.dict(os.environ, {"STICKMAN_LIBRARY_PATH": td}):
                index, problems = library.scan()
            self.assertTrue(any("already defined" in p and "street" in p for p in problems), problems)
            self.assertIn(REPO / "library", index["street"]["dir"].parents)  # the built-in kept the id

    def test_validation_catches_schema_errors(self):
        good = json.loads((REPO / "library/props/landmark_shop/asset.json").read_text())
        self.assertEqual(library.validate_meta(good, "prop", "landmark_shop"), [])
        bad = dict(good, id="Bad Id", params=dict(good["params"], x={"type": "enum", "values": ["a"], "default": "b"}, o={"type": "object", "default": {}}))
        errs = " | ".join(library.validate_meta(bad, "prop", "landmark_shop"))
        for frag in ("slug", "param 'x'", "only allowed on the street"):
            self.assertIn(frag, errs)
        self.assertTrue(any("establish" in e for e in library.validate_meta(dict(good, kind="set", tags=[]), "set", "landmark_shop")))

    def test_resolve_params(self):
        meta = json.loads((REPO / "library/props/landmark_shop/asset.json").read_text())
        ok, errs = library.resolve_params(meta, {"label": "BAKERY", "w": 12})
        self.assertEqual((errs, ok["label"], ok["w"], ok["color"]), ([], "BAKERY", 12, meta["params"]["color"]["default"]))
        _, errs = library.resolve_params(meta, {"nope": 1, "color": "red", "w": "wide"})
        self.assertEqual(len(errs), 3)

    def test_scaffold_refuses_existing_and_imports_without_bpy(self):
        with tempfile.TemporaryDirectory() as td:
            for kind in library.KINDS:
                library.scaffold(kind, "t_" + kind, root=td)
            index, problems = library.scan([td])
            self.assertEqual(problems, [])
            self.assertEqual([library.import_check(i) for i in index.values()], [None] * 3)
            with self.assertRaises(ValueError):
                library.scaffold("prop", "t_set", root=td)  # unique across kinds
            with self.assertRaises(ValueError):
                library.scaffold("set", "t_set", root=td)
            with self.assertRaises(ValueError):
                library.scaffold("set", "Not A Slug", root=td)

    def test_import_check_reports_module_level_bpy(self):
        with tempfile.TemporaryDirectory() as td:
            d = library.scaffold("prop", "needs_bpy", root=td)
            (d / "build.py").write_text("import bpy\n\ndef build(ctx, root, params):\n    return {}\n")
            msg = library.import_check(library.scan([td])[0]["needs_bpy"])
            self.assertIn("import failed", msg)


class Cli(unittest.TestCase):
    def test_check_list_show(self):
        self.assertEqual(cli("library", "check").returncode, 0)
        r = cli("library", "list", "--kind", "set")
        self.assertIn("street", r.stdout)
        self.assertNotIn("landmark_civic", r.stdout)
        self.assertIn("landmark_civic", cli("library", "list", "--tag", "landmark").stdout)
        self.assertEqual(json.loads(cli("library", "show", "street").stdout.split("\n# ")[0])["id"], "street")
        self.assertEqual(cli("library", "show", "nope").returncode, 2)

    def test_check_fails_on_broken_extra_root(self):
        with tempfile.TemporaryDirectory() as td:
            d = extra_root(td) / "props" / "crate"
            (d / "asset.json").write_text("{not json")
            r = cli_env(td, "library", "check")
            self.assertEqual(r.returncode, 2)
            self.assertIn("crate", r.stderr)


def cli_env(path, *args):
    with mock.patch.dict(os.environ, {"STICKMAN_LIBRARY_PATH": str(path)}):
        return cli(*args)


class LabelFontTests(unittest.TestCase):
    def test_first_existing_font_or_none(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "b.ttf"
            f.touch()
            with mock.patch.object(library, "LABEL_FONTS", (d + "/a.ttf", str(f))):
                self.assertEqual(library.label_font(), f)
            with mock.patch.object(library, "LABEL_FONTS", (d + "/a.ttf",)):
                self.assertIsNone(library.label_font())


@unittest.skipUnless(shutil.which("blender") and shutil.which("ffmpeg"), "blender/ffmpeg not on PATH")
class Preview(unittest.TestCase):
    def test_prop_and_scaffold_effect_previews(self):
        with tempfile.TemporaryDirectory() as td:
            root = extra_root(td, "effect", "pop")
            png = Path(td) / "shop.png"
            r = cli_env(root, "library", "preview", "landmark_shop", "--params", '{"label": "BAKERY"}', "--out", png)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertGreater(png.stat().st_size, 10_000)
            tiles = Path(td) / "tiles.png"
            r = cli_env(root, "library", "preview", "pop", "--out", tiles)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertGreater(tiles.stat().st_size, 10_000)


# ---------------------------------------------------------------- trust-boundary tests (asset.json written by people/agents)
def base_meta(kind="prop", aid="thing", **over):
    """minimal valid meta for validate_meta"""
    meta = dict(id=aid, kind=kind, version=1, label="Thing", tags=[], params={})
    if kind == "set":
        meta["cams"] = {"establish": "wide"}
    meta.update(over)
    return meta


def errors(meta, kind="prop", dirname="thing"):
    return " | ".join(library.validate_meta(meta, kind, dirname))


def param_meta(**spec):
    return dict(id="a1", params={"p": spec})


class ValidateMeta(unittest.TestCase):
    def test_minimal_valid(self):
        for kind in library.KINDS:
            self.assertEqual(library.validate_meta(base_meta(kind), kind, "thing"), [], kind)

    def test_bad_ids(self):
        for bad in ("Bad", "has space", "-x", "", "a" * 49, "ünï", None, 5):
            self.assertIn("slug", errors(base_meta(id=bad)), repr(bad))

    def test_id_folder_mismatch(self):
        self.assertIn("folder name", errors(base_meta(id="thing"), dirname="other"))

    def test_unknown_or_wrong_kind(self):
        self.assertIn("kind is", errors(base_meta(kind="widget")))
        self.assertIn("kind is", errors(base_meta(kind="set")))  # folder says prop

    def test_not_an_object(self):
        for v in ([], "x", None, 3):
            self.assertEqual(library.validate_meta(v, "prop", "x"), ["asset.json must be an object"])

    def test_top_level_fields(self):
        self.assertIn("version", errors(base_meta(version=0)))
        self.assertIn("version", errors(base_meta(version=True)))
        self.assertIn("label", errors(base_meta(label="  ")))
        self.assertIn("tags", errors(base_meta(tags="a")))
        self.assertIn("tags", errors(base_meta(tags=[1])))
        self.assertIn("params must be an object", errors(base_meta(params=[])))

    def test_param_defaults(self):
        P = lambda **s: errors(base_meta(params={"p": s}))
        self.assertIn("needs a default", P(type="int"))
        self.assertIn("needs a type", P(default=1))
        self.assertIn("needs a type", P(type="complex", default=1))
        self.assertIn("integer", P(type="int", default=1.5))
        self.assertIn("integer", P(type="int", default=True))
        self.assertIn("number", P(type="float", default="1"))
        self.assertIn("number", P(type="float", default=False))
        self.assertIn("range", P(type="int", default=11, min=0, max=10))
        self.assertIn("range", P(type="float", default=-0.1, min=0))
        self.assertEqual(P(type="float", default=10, min=0, max=10), "")  # boundaries inclusive; int ok for float
        for c in ("red", "#fff", "#12345g", "5fd3e6", "#5fd3e6ff", 5):
            self.assertIn("colour", P(type="color", default=c), repr(c))
        self.assertEqual(P(type="color", default="#5FD3e6"), "")
        self.assertIn("one of", P(type="enum", values=["a", "b"], default="c"))
        self.assertIn("non-empty values", P(type="enum", values=[], default="a"))
        self.assertIn("non-empty values", P(type="enum", default="a"))
        self.assertIn("true/false", P(type="bool", default=1))
        self.assertIn("string", P(type="str", default=1))
        self.assertIn("min is only for int/float", P(type="str", default="x", min=0))
        # BUG (library.py:45/89): non-numeric max crashes with TypeError instead of being reported
        self.assertIn("must be a number", P(type="int", default=1, max="9"))

    def test_param_name(self):
        self.assertIn("name must match", errors(base_meta(params={"Bad": {"type": "str", "default": ""}})))
        self.assertIn("name must match", errors(base_meta(params={"1x": {"type": "str", "default": ""}})))

    def test_object_param_only_on_street(self):
        spec = {"type": "object", "default": {}}
        self.assertIn("only allowed on the street", errors(base_meta(params={"o": spec})))
        self.assertIn("only allowed on the street", errors(base_meta("set", "other", params={"o": spec}), "set", "other"))
        self.assertNotIn("only allowed", errors(base_meta("set", "street", params={"o": spec}), "set", "street"))

    def test_set_needs_establish_cam(self):
        self.assertIn("establish", errors(base_meta("set", cams={}), "set"))
        self.assertIn("establish", errors(base_meta("set", cams={"wide": "x"}), "set"))
        m = base_meta("set")
        del m["cams"]
        self.assertIn("establish", errors(m, "set"))

    def test_marks_and_cams_shape(self):
        for key in ("marks", "cams"):
            for bad in ([], "x", None, {"a": 1}, {"a": None}, {"a": ["x"]}):
                self.assertIn(f"{key} must map", errors(base_meta("set", **{key: bad}), "set"), (key, bad))
        self.assertIn("not allowed on props", errors(base_meta(cams={"a": "b"})))
        self.assertIn("not allowed on effects", errors(base_meta("effect", marks={"a": "b"}), "effect"))
        self.assertEqual(errors(base_meta(marks={"seat": "a seat"})), "")

    def test_flags(self):
        self.assertIn("street", errors(base_meta(street=True)))  # not a set
        self.assertIn("street", errors(base_meta("set", street="yes"), "set"))
        self.assertIn("reveals", errors(base_meta(reveals=True)))
        self.assertEqual(errors(base_meta("effect", reveals=True), "effect"), "")


def write_asset(root, kind, aid, meta=None, text=None, code=None):
    """write a raw asset folder (bypasses scaffold so tests can make it invalid)"""
    sub, fname, fn = library.KINDS[kind]
    d = Path(root) / sub / aid
    d.mkdir(parents=True)
    (d / "asset.json").write_text(text if text is not None else json.dumps(meta))
    if code is not False:
        (d / fname).write_text(code or f"def {fn}(*a):\n    pass\n")
    return d


class Scan(unittest.TestCase):
    def scan(self, td):
        return library.scan([Path(td)])

    def test_malformed_json_is_a_problem_not_a_crash(self):
        for text in ("{not json", "", "\x00", "[1,2]", "null", '"str"'):
            with tempfile.TemporaryDirectory() as td:
                write_asset(td, "prop", "thing", text=text)
                index, problems = self.scan(td)
                self.assertEqual(index, {}, text)
                self.assertEqual(len(problems), 1, (text, problems))
                self.assertIn("thing", problems[0])

    # BUG (library.py:118): UnicodeDecodeError is not caught (only OSError/JSONDecodeError)
    def test_invalid_utf8_is_a_problem_not_a_crash(self):
        with tempfile.TemporaryDirectory() as td:
            d = write_asset(td, "prop", "thing", text="{}")
            (d / "asset.json").write_bytes(b"\xff\xfe{")
            index, problems = self.scan(td)
            self.assertEqual((index, len(problems)), ({}, 1))

    def test_missing_asset_json_and_missing_build_file(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "props" / "empty").mkdir(parents=True)
            write_asset(td, "prop", "thing", base_meta(), code=False)
            index, problems = self.scan(td)
            self.assertEqual(index, {})
            self.assertTrue(any("empty" in p and "asset.json" in p for p in problems), problems)
            self.assertTrue(any("build.py is missing" in p for p in problems), problems)

    def test_stray_files_ignored(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "props").mkdir()
            (Path(td) / "props" / "README.txt").write_text("hi")
            self.assertEqual(self.scan(td), ({}, []))

    def test_duplicate_ids_across_kinds_in_one_root(self):
        with tempfile.TemporaryDirectory() as td:
            write_asset(td, "prop", "dup", base_meta(aid="dup"))
            write_asset(td, "effect", "dup", base_meta("effect", "dup"))
            index, problems = self.scan(td)
            self.assertEqual(len(index), 1)
            self.assertEqual(len(problems), 1)
            self.assertIn("already defined", problems[0])

    def test_id_folder_mismatch_reported_via_scan(self):
        with tempfile.TemporaryDirectory() as td:
            write_asset(td, "prop", "folder", base_meta(aid="other"))
            index, problems = self.scan(td)
            self.assertEqual(index, {})
            self.assertTrue(any("folder name" in p for p in problems), problems)

    def test_unhashable_id_does_not_crash(self):
        # asset.json with "id": [..] / {..} must be a reported problem (trust boundary)
        for bad in ([1], {"a": 1}):
            with tempfile.TemporaryDirectory() as td:
                write_asset(td, "prop", "thing", base_meta(id=bad))
                index, problems = self.scan(td)
                self.assertEqual(index, {})
                self.assertTrue(any("slug" in p for p in problems), problems)

    def test_collision_names_both_paths(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            da = write_asset(a, "prop", "dup", base_meta(aid="dup"))
            db = write_asset(b, "prop", "dup", base_meta(aid="dup"))
            index, problems = library.scan([a, b])
            self.assertEqual(len(problems), 1)
            self.assertIn(str(da), problems[0])
            # BUG (library.py:128): the later asset is named only by its relative "props/dup", not its absolute path
            self.assertIn(str(db), problems[0])
            self.assertEqual(index["dup"]["dir"], da)  # first root wins


class Roots(unittest.TestCase):
    def roots(self, value):
        with mock.patch.dict(os.environ, {"STICKMAN_LIBRARY_PATH": value}):
            return library.roots()

    def test_builtin_first_then_extra_in_order(self):
        self.assertEqual(self.roots("/x/a:/x/b"), [REPO / "library", Path("/x/a"), Path("/x/b")])

    def test_empty_entries_ignored(self):
        self.assertEqual(self.roots(":/x/a::/x/b:"), [REPO / "library", Path("/x/a"), Path("/x/b")])
        self.assertEqual(self.roots(""), [REPO / "library"])

    def test_unset_means_builtin_only(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("STICKMAN_LIBRARY_PATH", None)
            self.assertEqual(library.roots(), [REPO / "library"])

    def test_nonexistent_root_silently_ignored(self):
        with tempfile.TemporaryDirectory() as td:
            index, problems = library.scan([Path(td) / "nope"])
            self.assertEqual((index, problems), ({}, []))

    def test_multiple_roots_and_collision_via_env(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            library.scaffold("prop", "one", root=a)
            library.scaffold("prop", "two", root=b)
            with mock.patch.dict(os.environ, {"STICKMAN_LIBRARY_PATH": f"{a}::{b}:/does/not/exist"}):
                index, problems = library.scan()
            self.assertEqual(problems, [])
            self.assertTrue({"one", "two", "street"} <= set(index))
            write_asset(b, "prop", "one", base_meta(aid="one"))
            with mock.patch.dict(os.environ, {"STICKMAN_LIBRARY_PATH": f"{a}:{b}"}):
                _, problems = library.scan()
            self.assertEqual(len(problems), 1)
            self.assertIn(str(Path(a) / "props" / "one"), problems[0])


class ResolveParams(unittest.TestCase):
    META = dict(id="a1", params={
        "i": {"type": "int", "default": 2, "min": 1, "max": 5},
        "f": {"type": "float", "default": 0.5, "min": 0.0, "max": 1.0},
        "c": {"type": "color", "default": "#aabbcc"},
        "e": {"type": "enum", "values": ["x", "y"], "default": "x"},
        "b": {"type": "bool", "default": False},
        "s": {"type": "str", "default": "hi"},
        "o": {"type": "object", "default": {}},
    })

    def r(self, **given):
        return library.resolve_params(self.META, given)

    def test_defaults_filled(self):
        out, errs = self.r()
        self.assertEqual(errs, [])
        self.assertEqual(out, {k: v["default"] for k, v in self.META["params"].items()})
        self.assertEqual(library.resolve_params(self.META, None)[1], [])

    def test_overrides_and_boundaries(self):
        out, errs = self.r(i=5, f=1, c="#FFFFFF", e="y", b=True, s="", o={"k": 1})
        self.assertEqual(errs, [])
        self.assertEqual((out["i"], out["f"], out["e"], out["b"], out["s"], out["o"]), (5, 1, "y", True, "", {"k": 1}))
        self.assertEqual(self.r(i=1, f=0.0)[1], [])

    def test_bad_values_rejected_and_named(self):
        bad = dict(i=[1.0, "2", True, None, 0, 6], f=["1", True, False, None, -0.01, 1.01], c=["red", "#abc", 3, None],
                   e=["z", 1, None], b=[1, 0, "true", None], s=[1, None], o=[[], "x", None])
        for name, values in bad.items():
            for v in values:
                out, errs = self.r(**{name: v})
                self.assertEqual(len(errs), 1, (name, v, errs))
                self.assertTrue(errs[0].startswith(f"a1.{name}:"), errs)
                self.assertEqual(out[name], self.META["params"][name]["default"])  # falls back to default

    def test_unknown_key(self):
        _, errs = self.r(nope=1)
        self.assertEqual(len(errs), 1)
        self.assertIn("a1", errs[0])
        self.assertIn("'nope'", errs[0])
        self.assertIn("have: i, f", errs[0])

    def test_unknown_key_with_no_params(self):
        _, errs = library.resolve_params(dict(id="z", params={}), {"x": 1})
        self.assertIn("have: none", errs[0])

    def test_errors_accumulate(self):
        self.assertEqual(len(self.r(nope=1, i="x", e="q")[1]), 3)


class Scaffold(unittest.TestCase):
    def test_each_kind_layout_and_check(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ, {"STICKMAN_LIBRARY_PATH": td}):
            for kind, (sub, fname, _) in library.KINDS.items():
                d = library.scaffold(kind, "new_" + kind, label="Custom label", root=td)
                self.assertEqual(d, Path(td) / sub / ("new_" + kind))
                self.assertTrue((d / fname).is_file())
                self.assertEqual(json.loads((d / "asset.json").read_text())["label"], "Custom label")
            r = cli("library", "check")  # uses env from os.environ
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("library ok", r.stdout)

    def test_bad_ids_and_kind_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            for bad in ("", "Up", "a b", "../evil", "a/b", "x" * 49, "_x"):
                with self.assertRaises(ValueError, msg=repr(bad)):
                    library.scaffold("prop", bad, root=td)
            with self.assertRaises(ValueError):
                library.scaffold("widget", "ok", root=td)
            self.assertEqual(list(Path(td).iterdir()), [])  # nothing written

    def test_refuses_existing_id_incl_builtin(self):
        with tempfile.TemporaryDirectory() as td:
            library.scaffold("prop", "mine", root=td)
            (Path(td) / "props" / "mine" / "build.py").write_text("# edited")
            with self.assertRaises(ValueError):
                library.scaffold("prop", "mine", root=td)
            self.assertEqual((Path(td) / "props" / "mine" / "build.py").read_text(), "# edited")
            with self.assertRaises(ValueError):
                library.scaffold("prop", "street", root=td)  # built-in id

    def test_refuses_existing_folder_even_if_unindexed(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "props" / "stub").mkdir(parents=True)
            with self.assertRaises(ValueError):
                library.scaffold("prop", "stub", root=td)

    def test_scaffolded_meta_valid_and_params_resolve(self):
        with tempfile.TemporaryDirectory() as td:
            for kind in library.KINDS:
                d = library.scaffold(kind, "s_" + kind, root=td)
                meta = json.loads((d / "asset.json").read_text())
                self.assertEqual(library.validate_meta(meta, kind, "s_" + kind), [])
                self.assertEqual(library.resolve_params(meta, {})[1], [])


class ReviewFixes(unittest.TestCase):
    def test_import_check_names_asset_and_full_path(self):
        with tempfile.TemporaryDirectory() as td:
            write_asset(td, "prop", "thing", base_meta(), code="def nope():\n    pass\n")
            info = library.scan([td])[0]["thing"]
            msg = library.import_check(info)
            self.assertIn("thing", msg)
            self.assertIn(str(info["file"]), msg)

    def test_landmark_footprint_not_range_limited(self):
        meta = json.loads((REPO / "library/props/landmark_shop/asset.json").read_text())
        _, errs = library.resolve_params(meta, {"w": 0.3, "d": 400, "h": 120})
        self.assertEqual(errs, [])

    def test_list_warns_about_broken_asset_and_continues(self):
        with tempfile.TemporaryDirectory() as td:
            write_asset(td, "prop", "broken", text="{nope")
            with mock.patch.dict(os.environ, {"STICKMAN_LIBRARY_PATH": td}):
                r = cli("library", "list")
        self.assertEqual(r.returncode, 0)
        self.assertIn("street", r.stdout)
        self.assertIn("broken", r.stderr)


class CliLibrary(unittest.TestCase):
    def test_list_filters_and_combination(self):
        r = cli("library", "list", "--kind", "prop")
        self.assertEqual(r.returncode, 0)
        self.assertIn("landmark_bank", r.stdout)
        self.assertNotIn("street", r.stdout)
        r = cli("library", "list", "--kind", "prop", "--tag", "nonexistent_tag")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, ""))
        self.assertEqual(cli("library", "list", "--kind", "widget").returncode, 2)  # argparse choices

    def test_show_unknown_id_is_helpful(self):
        r = cli("library", "show", "no_such_asset")
        self.assertEqual(r.returncode, 2)
        self.assertIn("no_such_asset", r.stderr)
        self.assertIn("library list", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_show_extra_root_asset(self):
        with tempfile.TemporaryDirectory() as td:
            extra_root(td)
            r = cli_env(td, "library", "show", "crate")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.loads(r.stdout.split("\n# ")[0])["id"], "crate")

    def test_new_via_cli_refusals(self):
        # `library new` always scaffolds into the built-in library/ (no root option), so only refusals are exercised here
        before = sorted(p.name for p in (REPO / "library").rglob("*") if p.is_dir())
        for args, frag in ((("prop", "street"), "street"), (("set", "landmark_civic"), "landmark_civic"), (("prop", "Bad Id"), "slug")):
            r = cli("library", "new", *args)
            self.assertEqual(r.returncode, 2, args)
            self.assertIn(frag, r.stderr)
            self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(before, sorted(p.name for p in (REPO / "library").rglob("*") if p.is_dir()))

    def test_check_reports_bpy_at_module_level(self):
        with tempfile.TemporaryDirectory() as td:
            d = extra_root(td) / "props" / "crate"
            (d / "build.py").write_text("import bpy\n\ndef build(ctx, root, params):\n    return {}\n")
            r = cli_env(td, "library", "check")
            self.assertEqual(r.returncode, 2)
            self.assertIn("import failed", r.stderr)
            self.assertIn("build.py", r.stderr)
            self.assertNotIn("Traceback", r.stderr)

    def test_check_reports_missing_function_and_syntax_error(self):
        for code, frag in (("x = 1\n", "no function build()"), ("def build(:\n", "import failed")):
            with tempfile.TemporaryDirectory() as td:
                (extra_root(td) / "props" / "crate" / "build.py").write_text(code)
                r = cli_env(td, "library", "check")
                self.assertEqual(r.returncode, 2, code)
                self.assertIn(frag, r.stderr)

    def test_list_with_broken_library_warns_and_continues(self):
        with tempfile.TemporaryDirectory() as td:
            write_asset(td, "prop", "thing", text="{oops")
            r = cli_env(td, "library", "list")
            self.assertEqual(r.returncode, 0)
            self.assertIn("warning", r.stderr)
            self.assertEqual(cli_env(td, "library", "preview", "street").returncode, 2)  # preview stays strict


@unittest.skipUnless(shutil.which("blender") and shutil.which("ffmpeg"), "blender/ffmpeg not on PATH")
class PreviewCivic(unittest.TestCase):
    def test_landmark_civic_png_is_1080x1920(self):
        import struct
        with tempfile.TemporaryDirectory() as td:
            png = Path(td) / "civic.png"
            r = cli("library", "preview", "landmark_civic", "--out", png)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            data = png.read_bytes()
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(struct.unpack(">II", data[16:24]), (1080, 1920))


if __name__ == "__main__":
    unittest.main()

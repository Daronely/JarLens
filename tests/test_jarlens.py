"""JarLens unit tests — `python3 -m unittest discover -s tests -v`."""

import base64
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import jarlens  # noqa: E402


def b64(data):
    return base64.b64encode(data).decode("ascii")


REPO = {
    "full_name": "Daronely/Demo", "description": "A demo repository",
    "default_branch": "main", "pushed_at": "2026-12-10T00:00:00Z",
    "stargazers_count": 7, "license": {"spdx_id": "MIT"},
    "archived": False,
}

TREE = [
    {"path": ".gitignore", "type": "blob", "sha": "1" * 40, "size": 20},
    {"path": "README.md", "type": "blob", "sha": "2" * 40, "size": 100},
    {"path": "src", "type": "tree"},
    {"path": "src/app.py", "type": "blob", "sha": "3" * 40, "size": 30},
    {"path": "src/logo.png", "type": "blob", "sha": "4" * 40, "size": 1000},
    {"path": "docs/notes.txt", "type": "blob", "sha": "5" * 40, "size": 40},
]

BLOBS = {
    "1" * 40: b"__pycache__/\n*.pyc\n",
    "2" * 40: b"# Demo\nread me\n",
    "3" * 40: b"print('hi')\n",
    "4" * 40: b"\x89PNG\r\n\x1a\n\x00\x01\x02",
    "5" * 40: b"caf\xe9 latin-1 note",
}


class FakeApi:
    def __init__(self):
        self.calls = []

    def get_json(self, path):
        self.calls.append(path)
        if path == "/repos/Daronely/Demo":
            return REPO
        if path == "/repos/Daronely/Demo/git/trees/HEAD?recursive=1":
            return {"tree": TREE, "truncated": False}
        if path == "/repos/Daronely/Demo/git/trees/dev?recursive=1":
            return {"tree": TREE[:2], "truncated": True}
        sha = path.rsplit("/", 1)[-1]
        if path.startswith("/repos/Daronely/Demo/git/blobs/") and sha in BLOBS:
            data = BLOBS[sha]
            return {"content": b64(data), "encoding": "base64", "size": len(data)}
        raise AssertionError(f"unexpected call {path}")


class TestLanguageAndGlobs(unittest.TestCase):
    def test_fence_for(self):
        self.assertEqual(jarlens.fence_for("src/app.py"), "python")
        self.assertEqual(jarlens.fence_for("README.md"), "markdown")
        self.assertEqual(jarlens.fence_for("Dockerfile"), "dockerfile")
        self.assertEqual(jarlens.fence_for("Makefile"), "makefile")
        self.assertEqual(jarlens.fence_for("build.gradle"), "groovy")
        self.assertEqual(jarlens.fence_for("a.json"), "json")
        self.assertEqual(jarlens.fence_for("weird.xyz"), "")

    def test_split_globs(self):
        self.assertEqual(jarlens.split_globs([]), [])
        self.assertEqual(jarlens.split_globs(None), [])
        self.assertEqual(jarlens.split_globs(["*.py, *.md", "src/*  tests/*"]),
                         ["*.py", "*.md", "src/*", "tests/*"])

    def test_path_matches(self):
        self.assertTrue(jarlens.path_matches("src/a.py", ["*.py"]))
        self.assertFalse(jarlens.path_matches("src/a.py", ["*.md"]))
        self.assertTrue(jarlens.path_matches("anything", []))
        self.assertTrue(jarlens.path_matches("src/logo.png", ["*.png"]))
        self.assertTrue(jarlens.path_matches("src/app.py", ["src/*"]))
        self.assertFalse(jarlens.path_matches("docs/a.py", ["src/*"]))


class TestDecode(unittest.TestCase):
    def test_utf8(self):
        self.assertEqual(jarlens.decode_text(b"plain ascii"), ("plain ascii", False))
        self.assertEqual(jarlens.decode_text("café".encode("utf-8")), ("café", False))

    def test_latin1_fallback(self):
        self.assertEqual(jarlens.decode_text(b"caf\xe9"), ("café", False))

    def test_binary(self):
        self.assertEqual(jarlens.decode_text(b"\x00\x01\x02"), ("", True))
        self.assertEqual(jarlens.decode_text(b"ok\x00"), ("", True))


class TestCollect(unittest.TestCase):
    def test_full_read(self):
        api = FakeApi()
        repo, entries, picked, files, truncated = jarlens.collect(api, "Daronely/Demo", "HEAD")
        self.assertFalse(truncated)
        self.assertEqual(repo["full_name"], "Daronely/Demo")
        self.assertEqual(len(entries), 6)
        self.assertEqual(len(picked), 5)
        self.assertEqual(len(files), 5)
        by_path = {f["path"]: f for f in files}
        self.assertEqual(by_path["src/app.py"]["content"], "print('hi')\n")
        self.assertFalse(by_path["src/app.py"]["binary"])
        self.assertTrue(by_path["src/logo.png"]["binary"])
        self.assertEqual(by_path["src/logo.png"]["content"], "")
        self.assertEqual(by_path["docs/notes.txt"]["content"], "café latin-1 note")
        self.assertFalse(by_path["docs/notes.txt"]["binary"])

    def test_ref_is_used_in_the_tree_call(self):
        api = FakeApi()
        _repo, entries, _picked, _files, truncated = jarlens.collect(
            api, "Daronely/Demo", "dev")
        self.assertTrue(truncated)
        self.assertEqual(len(entries), 2)
        self.assertTrue(any(p.endswith("/git/trees/dev?recursive=1") for p in api.calls))

    def test_exclude_and_include(self):
        api = FakeApi()
        _r, _e, picked, _f, _t = jarlens.collect(
            api, "Daronely/Demo", "HEAD", exclude=["*.png"])
        self.assertNotIn("src/logo.png", [f["path"] for f in picked])
        self.assertFalse(any("blobs/4" in c for c in api.calls))

        api = FakeApi()
        _r, _e, picked, _f, _t = jarlens.collect(
            api, "Daronely/Demo", "HEAD", include=["src/*"])
        self.assertEqual([f["path"] for f in picked], ["src/app.py", "src/logo.png"])

    def test_no_files_fetches_nothing(self):
        api = FakeApi()
        _r, _e, picked, files, _t = jarlens.collect(
            api, "Daronely/Demo", "HEAD", with_files=False)
        self.assertEqual(files, [])
        self.assertFalse(any("/git/blobs/" in c for c in api.calls))

    def test_truncation_marks_and_cuts(self):
        api = FakeApi()
        _r, _e, _p, files, _t = jarlens.collect(
            api, "Daronely/Demo", "HEAD", max_bytes=14)
        app = [f for f in files if f["path"] == "src/app.py"][0]
        self.assertFalse(app["truncated"])          # 13 bytes — fits
        self.assertEqual(app["content"], "print('hi')\n")
        readme = [f for f in files if f["path"] == "README.md"][0]
        self.assertTrue(readme["truncated"])          # 15 bytes — cut to 14
        self.assertEqual(readme["content"], "# Demo\nread me")
        self.assertEqual(readme["truncated_at"], 14)


class TestRenderMarkdown(unittest.TestCase):
    def _collect(self, **kw):
        api = FakeApi()
        return jarlens.collect(api, "Daronely/Demo", "HEAD", **kw)

    def test_markdown_report(self):
        repo, entries, _p, files, truncated = self._collect()
        md = jarlens.render_markdown(repo, "HEAD", entries, files, truncated)
        self.assertIn("# Daronely/Demo", md)
        self.assertIn("A demo repository", md)
        self.assertIn("## Tree", md)
        self.assertIn("f .gitignore", md)
        self.assertIn("d src", md)
        self.assertIn("### `src/app.py`", md)
        self.assertIn("```python\nprint('hi')\n```", md)
        self.assertIn("### `src/logo.png`", md)
        self.assertIn("[binary file — 1000 bytes, content skipped]", md)
        self.assertIn("*Generated by [JarLens](https://github.com/Daronely/JarLens)*", md)
        self.assertNotIn("\x00", md)

    def test_markdown_truncation_note(self):
        repo, entries, _p, files, truncated = self._collect(max_bytes=10)
        md = jarlens.render_markdown(repo, "HEAD", entries, files, truncated)
        self.assertIn("[... truncated at 10 bytes ...]", md)


class TestRenderJson(unittest.TestCase):
    def test_json_report(self):
        api = FakeApi()
        repo, entries, _p, files, truncated = jarlens.collect(api, "Daronely/Demo", "HEAD")
        data = json.loads(jarlens.render_json(repo, "HEAD", entries, files, truncated))
        self.assertEqual(data["repo"]["full_name"], "Daronely/Demo")
        self.assertEqual(data["ref"], "HEAD")
        self.assertFalse(data["truncated"])
        self.assertEqual(len(data["tree"]), 6)
        by_path = {f["path"]: f for f in data["files"]}
        self.assertTrue(by_path["src/logo.png"]["binary"])
        self.assertEqual(by_path["src/app.py"]["content"], "print('hi')\n")


class TestMain(unittest.TestCase):
    def test_main_writes_markdown_file(self):
        fd, out = tempfile.mkstemp(suffix=".md")
        os.close(fd)
        self.addCleanup(os.unlink, out)
        with contextlib.redirect_stderr(io.StringIO()):
            rc = jarlens.main(["Daronely/Demo", "--out", out], api=FakeApi())
        self.assertEqual(rc, 0)
        text = open(out, encoding="utf-8").read()
        self.assertIn("# Daronely/Demo", text)
        self.assertIn("```python", text)

    def test_main_json_to_stdout(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            rc = jarlens.main(["Daronely/Demo", "--json", "--quiet"], api=FakeApi())
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertEqual(data["repo"]["full_name"], "Daronely/Demo")


if __name__ == "__main__":
    unittest.main()

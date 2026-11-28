# -*- coding: utf-8 -*-
"""Every tracked Python file must parse.

A markdown fence leaked into search_util.py (```` ```python ```` at line 1)
and nothing caught it: the module is imported lazily, so the app silently
fell back to the slower SQL LIKE search instead of failing loudly. This test
makes that class of mistake impossible to merge.

Run: py tests/test_python_sources.py
"""
import ast
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, ".."))

SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", "backups", "build", "dist",
             "tests/dbs", "tests/browser_tmp"}


def python_sources(root):
    for dirpath, dirnames, filenames in os.walk(root):
        rel = os.path.relpath(dirpath, root).replace("\\", "/")
        if any(rel == d or rel.startswith(d + "/") for d in SKIP_DIRS):
            dirnames[:] = []
            continue
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            if name.endswith(".py"):
                yield os.path.join(dirpath, name), os.path.join(rel, name)


class TestPythonSources(unittest.TestCase):
    def test_every_python_file_parses(self):
        broken = []
        files = list(python_sources(APP))
        self.assertGreater(len(files), 10, "no sources found under %s" % APP)
        for path, rel in files:
            try:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    ast.parse(fh.read())
            except SyntaxError as exc:
                broken.append("%s: line %s: %s" % (rel, exc.lineno, exc.msg))
        self.assertEqual(broken, [], "unparsable Python sources:\n" + "\n".join(broken))

    def test_no_source_starts_with_a_markdown_fence(self):
        fenced = []
        for path, rel in python_sources(APP):
            with open(path, encoding="utf-8", errors="replace") as fh:
                first = fh.readline()
            if first.lstrip().startswith("```"):
                fenced.append(rel)
        self.assertEqual(fenced, [], "files starting with a markdown fence: %s" % fenced)


if __name__ == "__main__":
    unittest.main(verbosity=2)

"""Synthetic inputs only. No imports from the scanned product."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import review_constraints as review


class ReviewTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def tree(self, name, code):
        root = self.root / name
        (root / "src/colvia").mkdir(parents=True)
        (root / "distribution").mkdir()
        (root / "distribution/install.py").write_text("raise RuntimeError()\n")
        (root / review.PRESENTATION).write_text(
            "M = {'mapped-error': 'hint'}\nif code in ('known-code', 'other-case'): pass\n")
        (root / "src/colvia/a.py").write_text(code)
        return root

    def test_categories_and_redaction(self):
        src = self.tree("current", """
_WORK_IDLE_SECONDS = 240
start = time.monotonic() + 600
run(timeout=4 * 60)
def wait(seconds=8): pass
require(ok, 'mapped-error')
require(ok, 'known-code')
require(ok, '100755')
require(ok,
        'missing-hint')
raise RecordError('other-missing')
if result.stderr.strip() == b'Fake test message': pass
VERSION = '1.2.3'
if suffix not in {'.one', '.two'}: pass
ALLOWED = frozenset({'secret-example'})
""")
        data = review.report(src)
        counts = [r["kind"] for r in data["findings"]]
        self.assertEqual([counts.count(k) for k in (review.TIMER, review.ERROR, review.CLIENT, review.POLICY)],
                         [4, 2, 2, 2])
        for token in ("Fake test message", "missing-hint", "secret-example", str(src)):
            self.assertNotIn(token, json.dumps(data))
        self.assertFalse(list(src.rglob("__pycache__")))

    def test_cumulative_streams_and_call_counts(self):
        code = """_MAX_CALLS = 64
remaining_frames = 2048
require(len(self.calls) < _MAX_CALLS, 'stream-budget')
if 16 * 1024 * 1024 < total + len(piece): pass
if self.control_count == 256: pass
for i in range(TURN_ROW_LIMIT): pass
run_provider(output_limit=1024*1024)
PARALLEL_FRAME_LIMIT = 16 * 1024 * 1024
Queue(maxsize=1)
if len(items) > 0: pass
"""
        src = self.tree("current", code)
        prev = self.tree("prior", code.replace("256", "512"))
        hits = [r for r in review.report(src)["findings"] if r["kind"] == review.BUDGET]
        self.assertEqual([r["line"] for r in hits], list(range(1, 10)))
        delta = review.report(src, prev)
        self.assertCountEqual([(r["line"], r["status"]) for r in delta["findings"]],
                              [(5, "added"), (5, "removed")])
        self.assertNotIn("_MAX_CALLS", json.dumps(delta))

    def test_shift_changes_duplicates_and_mapping(self):
        old = self.tree("old", "def ask(timeout=3): pass\nrequire(True,'gone-code')\nx(timeout=3)\n")
        new = self.tree("new", "\n\ndef ask(timeout=4): pass\nrequire(True,'gone-code')\n"
                               "x(timeout=3)\nx(timeout=3)\n")
        with (new / review.PRESENTATION).open("a") as f:
            f.write("if code == 'gone-code': pass\n")
        rows = review.report(new, old)["findings"]
        self.assertEqual(sorted((r["kind"], r["status"]) for r in rows),
                         [(review.ERROR, "removed"), (review.TIMER, "added"),
                          (review.TIMER, "added"), (review.TIMER, "removed")])
        self.assertEqual(review.report(old, old)["findings"], [])

    def test_new_exception_to_an_unchanged_set(self):
        header = "ALLOWED = {b'foo'}\n"
        old = self.tree("old", header + "require(sig in ALLOWED and valid, 'mapped-error')")
        new = self.tree("new", header + "require(sig in ALLOWED or sig == b'bar', 'mapped-error')")
        rows = review.report(new, old)["findings"]
        self.assertEqual(sorted((r["kind"], r["status"]) for r in rows),
                         [(review.POLICY, "added"), (review.POLICY, "removed")])

    def test_incomplete_inputs(self):
        src = self.tree("current", "syntax ???")
        with self.assertRaises(SyntaxError):
            review.scan(src)
        (src / review.PRESENTATION).unlink()
        (src / "src/colvia/a.py").write_text("pass")
        with self.assertRaises(ValueError):
            review.scan(src)
        with self.assertRaises(ValueError):
            review.scan(self.root / "missing")

    def test_no_link_traversal(self):
        src = self.tree("current", "pass")
        try:
            (src / "distribution/link.py").symlink_to(src / review.PRESENTATION)
        except OSError:
            self.skipTest("symlink creation unavailable")
        with self.assertRaises(ValueError):
            review.scan(src)


if __name__ == "__main__":
    unittest.main()

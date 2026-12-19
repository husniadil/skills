#!/usr/bin/env python3
"""The parts of lspq on their own: message framing, URIs, the workspace walk and what it prints. test_lspq.py checks
the command line as a whole.

  python3 tests/lspq/test_units.py
"""
import contextlib
import io
import json
import os
import pathlib
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "plugins/husniadil-skills/skills/lspq/scripts"))
import lspq

# Minimal framed JSON-RPC server: echoes requests; on "noisy/echo" first emits a
# notification, an unrelated response, and a server->client request (which the
# client must answer) before the real response.
FAKE_SERVER = r"""
import sys, json

def read_msg():
    buf = b""
    while b"\r\n\r\n" not in buf:
        c = sys.stdin.buffer.read(1)
        if not c:
            sys.exit(0)
        buf += c
    head = buf.split(b"\r\n\r\n")[0]
    length = int([l for l in head.split(b"\r\n")
                  if l.lower().startswith(b"content-length")][0].split(b":")[1])
    return json.loads(sys.stdin.buffer.read(length))

def send(m):
    d = json.dumps(m).encode()
    sys.stdout.buffer.write(b"Content-Length: %d\r\n\r\n%s" % (len(d), d))
    sys.stdout.buffer.flush()

while True:
    m = read_msg()
    if m.get("method") == "exit":
        break
    if m.get("method") and "id" in m:
        if m["method"] == "noisy/echo":
            send({"jsonrpc": "2.0", "method": "window/logMessage", "params": {"message": "noise"}})
            send({"jsonrpc": "2.0", "id": 424242, "result": "unrelated"})
            send({"jsonrpc": "2.0", "id": 999, "method": "workspace/configuration",
                  "params": {"items": [{}]}})
        send({"jsonrpc": "2.0", "id": m["id"], "result": {"echo": m["method"]}})
"""


class LSPFramingTest(unittest.TestCase):
    def _client(self):
        return lspq.LSP([sys.executable, "-c", FAKE_SERVER], root=".", debug=False,
                        env=dict(os.environ))

    def test_request_roundtrip(self):
        lsp = self._client()
        try:
            self.assertEqual(lsp.request("foo/bar", {}, 10), {"echo": "foo/bar"})
            self.assertEqual(lsp.request("second", None, 10), {"echo": "second"})
        finally:
            lsp.shutdown()

    def test_interleaved_traffic_skipped_and_server_request_answered(self):
        lsp = self._client()
        try:
            self.assertEqual(lsp.request("noisy/echo", {}, 10), {"echo": "noisy/echo"})
            # connection still healthy after answering the server->client request
            self.assertEqual(lsp.request("after", {}, 10), {"echo": "after"})
        finally:
            lsp.shutdown()

    def test_shutdown_reaps_process(self):
        lsp = self._client()
        lsp.shutdown()
        self.assertIsNotNone(lsp.proc.poll())


class UriTest(unittest.TestCase):
    def test_uri_to_path_unquotes(self):
        self.assertEqual(lspq.uri_to_path("file:///tmp/my%20dir/a.py"), "/tmp/my dir/a.py")
        self.assertEqual(lspq.uri_to_path("untitled:Untitled-1"), "untitled:Untitled-1")

    def test_loc_str_relative_with_encoded_uri(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td).resolve()
            target = root / "my dir" / "a.py"
            loc = {"uri": target.as_uri(),  # as_uri percent-encodes the space
                   "range": {"start": {"line": 4, "character": 2}}}
            self.assertEqual(lspq.loc_str(loc, root), "my dir/a.py:5:3")


class WalkWorkspaceTest(unittest.TestCase):
    def _tree(self, root):
        for rel in ("src/a.py", "src/sub/b.py", "tests/test_a.py",
                    ".hidden/skip.py", "node_modules/dep/c.py", "src/.dotfile.py",
                    "src/notes.txt"):
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("")

    def test_prunes_excluded_and_hidden(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            self._tree(root)
            files = lspq.walk_workspace_files(root, "python", limit=100)
            rels = sorted(str(f.relative_to(root.resolve())) for f in files)
            self.assertEqual(rels, ["src/a.py", "src/sub/b.py", "tests/test_a.py"])

    def test_limit_truncation_warns(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            self._tree(root)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                files = lspq.walk_workspace_files(root, "python", limit=2)
            self.assertEqual(len(files), 2)
            self.assertIn("workspace-limit", err.getvalue())

    def test_root_under_hidden_dir_still_walked(self):
        # regression: rglob-based version excluded everything when the ROOT path
        # itself contained a hidden component (e.g. a project under ~/.claude/)
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td) / ".claude" / "proj"
            (root / "src").mkdir(parents=True)
            (root / "src/a.py").write_text("")
            files = lspq.walk_workspace_files(root, "python", limit=100)
            self.assertEqual(len(files), 1)


class HelpersTest(unittest.TestCase):
    def test_hover_text_shapes(self):
        self.assertEqual(lspq.hover_text({"contents": {"kind": "markdown", "value": "sig"}}), "sig")
        self.assertEqual(lspq.hover_text({"contents": [{"value": "a"}, "b"]}), "a\nb")
        self.assertEqual(lspq.hover_text(None), "(no hover info)")

    def test_project_root_marker(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td).resolve()
            (root / "go.mod").write_text("module x\n\ngo 1.22\n")
            sub = root / "internal" / "handler"
            sub.mkdir(parents=True)
            (sub / "h.go").write_text("package handler\n")
            self.assertEqual(lspq.project_root(sub / "h.go", "go", None), root)

    def test_print_locations_single_hit_warns(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td).resolve()
            f = root / "a.py"
            f.write_text("")
            loc = {"uri": f.as_uri(), "range": {"start": {"line": 0, "character": 0}}}
            err, out = io.StringIO(), io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
                lspq.print_locations("reference(s)", [loc], root,
                                     queried_path=str(f), warn_single=True)
            self.assertIn("intra-file", err.getvalue())
            # definition semantics: a lone same-file hit is normal -> no warning
            err2 = io.StringIO()
            with contextlib.redirect_stderr(err2), contextlib.redirect_stdout(io.StringIO()):
                lspq.print_locations("definition(s)", [loc], root, queried_path=str(f))
            self.assertEqual(err2.getvalue(), "")


if __name__ == "__main__":
    unittest.main()

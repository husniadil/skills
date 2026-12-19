#!/usr/bin/env python3
"""The lspq checks: pyright gets the project's venv, its settings pull is answered while lspq waits, LSPQ_GOFLAGS
wins over GOFLAGS, and an empty workspaceSymbol on Python says why.

  python3 tests/lspq/test_lspq.py

Most of them run the real command line against a stand-in language server that logs what it receives. The last one
needs pyright-langserver and is skipped without it.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[2] / "plugins/husniadil-skills/skills/lspq/scripts/lspq.py"
SCRIPT = Path(os.environ.get("LSPQ_UNDER_TEST", SCRIPT))

# Pulls its settings after "initialized", as pyright does, and logs every message in the order it arrives.
SERVER = r"""#!%s
import json, os, sys

def read():
    length = 0
    while (line := sys.stdin.buffer.readline()) not in (b"\r\n", b""):
        if line.lower().startswith(b"content-length:"):
            length = int(line.split(b":")[1])
    return json.loads(sys.stdin.buffer.read(length)) if length else None

def send(msg):
    data = json.dumps({"jsonrpc": "2.0", **msg}).encode()
    sys.stdout.buffer.write(b"Content-Length: %%d\r\n\r\n%%s" %% (len(data), data))
    sys.stdout.buffer.flush()

SECTIONS = ["python", "python.analysis", "python.missing.deeper", None]
while (msg := read()) is not None:
    with open(os.environ["SERVER_LOG"], "a") as log:
        log.write(json.dumps(msg) + "\n")
    if msg.get("method") == "initialized":
        items = [{"section": s} if s else {} for s in SECTIONS]
        send({"id": "pull", "method": "workspace/configuration", "params": {"items": items}})
    elif msg.get("method") == "exit":
        break
    elif "method" in msg and "id" in msg:
        send({"id": msg["id"], "result": [] if msg["method"] == "workspace/symbol" else None})
""" % sys.executable


def load():
    spec = importlib.util.spec_from_file_location("lspq_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    with mock.patch.object(sys, "dont_write_bytecode", True):
        spec.loader.exec_module(module)
    return module


class Project(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "project"
        (self.root / "app").mkdir(parents=True)
        (self.root / "pyproject.toml").touch()
        self.python = self.root / ".venv/bin/python"
        self.main = self.root / "app/main.py"
        self.main.write_text("value = 1\n")

    def lspq(self, *args, **env):
        return subprocess.run([sys.executable, SCRIPT, *map(str, args), "--root", self.root],
                              capture_output=True, text=True, timeout=90, env={**os.environ, **env})


class StandInServer(Project):
    def setUp(self):
        super().setUp()
        self.python.parent.mkdir(parents=True)
        self.python.touch()
        self.server = self.root.parent / "server"
        self.server.write_text(SERVER)
        self.server.chmod(0o755)
        self.log = self.root.parent / "log"

    def run_op(self, *args):
        run = self.lspq(*args, "--settle", "1", LSPQ_PYRIGHT_LANGSERVER=str(self.server), SERVER_LOG=str(self.log))
        self.assertEqual(run.returncode, 0, run.stderr)
        return run, [json.loads(line) for line in self.log.read_text().splitlines()]

    def test_settings_pull_gets_the_project_settings(self):
        _, received = self.run_op("hover", self.main, 1, 1)
        [answer] = [m["result"] for m in received if m.get("id") == "pull"]
        python, analysis, missing, everything = answer
        self.assertEqual(python["pythonPath"], str(self.python))
        self.assertEqual(analysis, python["analysis"])
        self.assertEqual(analysis["diagnosticMode"], "workspace")
        self.assertEqual(missing, {})
        self.assertEqual(everything, {"python": python})

    def test_settings_pull_is_answered_before_the_query(self):
        _, received = self.run_op("hover", self.main, 1, 1)
        order = [m.get("method", m.get("id")) for m in received]
        self.assertLess(order.index("pull"), order.index("textDocument/hover"), order)

    def test_empty_workspace_symbol_on_python_says_why(self):
        run, _ = self.run_op("workspaceSymbol", self.main, "--query", "value")
        self.assertEqual(run.stdout, "")
        self.assertIn("NOTE workspace/symbol returned nothing", run.stderr)


class GoFlags(Project):
    def flags(self, **env):
        clean = {k: v for k, v in os.environ.items() if k not in ("GOFLAGS", "LSPQ_GOFLAGS")}
        with mock.patch.dict(os.environ, {**clean, **env}, clear=True), mock.patch("sys.stderr"):
            return load().build_env("go", self.root).get("GOFLAGS")

    def test_lspq_goflags_wins_over_an_exported_goflags(self):
        self.assertEqual(self.flags(GOFLAGS="-mod=vendor", LSPQ_GOFLAGS="-mod=readonly"), "-mod=readonly")

    def test_exported_goflags_is_kept_and_vendor_sets_the_default(self):
        self.assertIsNone(self.flags())
        (self.root / "vendor").mkdir()
        self.assertEqual(self.flags(), "-mod=mod")
        self.assertEqual(self.flags(GOFLAGS="-mod=vendor"), "-mod=vendor")


@unittest.skipUnless(shutil.which("pyright-langserver") or os.environ.get("LSPQ_PYRIGHT_LANGSERVER"),
                     "needs pyright-langserver")
class RealPyright(Project):
    def test_type_from_a_package_only_the_venv_has(self):
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", self.root / ".venv"], check=True)
        [packages] = self.root.glob(".venv/lib/python*/site-packages")
        (packages / "venvonly").mkdir()
        (packages / "venvonly/py.typed").touch()
        (packages / "venvonly/__init__.py").write_text("def ping() -> int:\n    return 1\n")
        self.main.write_text("from venvonly import ping\n\nvalue = ping()\n")
        self.assertIn("value: int", self.lspq("hover", self.main, 3, 1).stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)

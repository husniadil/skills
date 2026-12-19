#!/usr/bin/env python3
"""The lspq checks: pyright gets the project's venv, its settings pull is answered while lspq waits, LSPQ_GOFLAGS
wins over GOFLAGS, an empty workspaceSymbol on Python says why, jdtls runs on a Java new enough for it, a server
that dies under --daemon is said at once, and a query dropped for a change in the server is asked again.

  python3 tests/lspq/test_lspq.py

Most of them run the real command line against a stand-in language server that logs what it receives. The last two
need pyright-langserver, and jdtls with Homebrew's openjdk 25 or newer. Each is skipped without them.
"""
import importlib.util
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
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

modified = int(os.environ.get("SERVER_MODIFIED", 0))
SECTIONS = ["python", "python.analysis", "python.missing.deeper", None]
while (msg := read()) is not None:
    with open(os.environ["SERVER_LOG"], "a") as log:
        log.write(json.dumps(msg) + "\n")
    if msg.get("method") == "initialized":
        items = [{"section": s} if s else {} for s in SECTIONS]
        send({"id": "pull", "method": "workspace/configuration", "params": {"items": items}})
    elif msg.get("method") == "exit":
        break
    elif modified and msg.get("method") == "textDocument/hover":
        modified -= 1
        send({"id": msg["id"], "error": {"code": -32801, "message": "content modified"}})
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

    def test_a_query_the_server_dropped_for_a_change_is_asked_again(self):
        with mock.patch.dict(os.environ, SERVER_MODIFIED="2"):
            run, received = self.run_op("hover", self.main, 1, 1)
        self.assertIn("(no hover info)", run.stdout)
        self.assertEqual([m.get("method") for m in received].count("textDocument/hover"), 3)

    def test_a_query_the_server_keeps_dropping_fails(self):
        run = self.lspq("hover", self.main, 1, 1, "--settle", "0", LSPQ_PYRIGHT_LANGSERVER=str(self.server),
                        SERVER_LOG=str(self.log), SERVER_MODIFIED="99")
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("content modified", run.stderr)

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


class ServerJava(unittest.TestCase):
    """Which JDK build_env picks, over stand-in installs whose java only reports its version."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.lspq = load()

    def jdk(self, path, major):
        home = self.tmp / path
        (home / "bin").mkdir(parents=True)
        (home / "bin/java").write_text(f"#!/bin/sh\necho 'openjdk version \"{major}.0.1\"' >&2\n")
        (home / "bin/java").chmod(0o755)
        return str(home)

    def pick(self, lang, **env):
        clean = {k: v for k, v in os.environ.items() if k not in ("JAVA_HOME", "LSPQ_JAVA_HOME")}
        with mock.patch.dict(os.environ, {**clean, **env}, clear=True), \
                mock.patch.object(self.lspq, "JAVA_ROOTS", [self.tmp / "mise"]), \
                mock.patch.object(self.lspq, "HOMEBREW_PREFIXES", [self.tmp / "brew"], create=True), \
                mock.patch("sys.stderr", io.StringIO()) as err:
            return self.lspq.build_env(lang, self.tmp).get("JAVA_HOME"), err.getvalue()

    def test_jdtls_skips_java_21_for_homebrews_newer_one(self):
        old = self.jdk("mise/21.0.2", 21)
        for keg in ("libexec/openjdk.jdk/Contents/Home", "libexec"):  # macOS, then Linux
            with self.subTest(keg):
                new = self.jdk(f"brew/opt/openjdk/{keg}", 27)
                self.assertEqual(self.pick("java", JAVA_HOME=old)[0], new)
                shutil.rmtree(self.tmp / "brew")

    def test_jdtls_takes_a_version_managers_java_before_homebrews(self):
        self.jdk("brew/opt/openjdk/libexec", 27)
        managed = self.jdk("mise/25.0.1", 25)
        self.assertEqual(self.pick("java")[0], managed)

    def test_a_java_home_that_is_new_enough_or_set_for_lspq_is_kept(self):
        self.jdk("brew/opt/openjdk/libexec", 27)
        new, old = self.jdk("ambient", 25), self.jdk("chosen", 21)
        self.assertEqual(self.pick("java", JAVA_HOME=new)[0], new)
        self.assertEqual(self.pick("java", JAVA_HOME=new, LSPQ_JAVA_HOME=old)[0], old)

    def test_kotlin_still_runs_on_java_21(self):
        self.jdk("brew/opt/openjdk/libexec", 27)
        old = self.jdk("ambient", 21)
        self.assertEqual(self.pick("kotlin", JAVA_HOME=old), (old, ""))

    def test_no_java_new_enough_is_said(self):
        old = self.jdk("ambient", 21)
        home, said = self.pick("java", JAVA_HOME=old)
        self.assertEqual(home, old)
        self.assertIn("WARN no Java 25+ found for jdtls", said)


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


# jdtls's part: it answers "initialize", says it is ready, and dies where SERVER_DIES says.
JDTLS = SERVER.replace(
    "SECTIONS =", r"""def die():
    open(os.environ["SERVER_LOG"] + ".log", "w").write(
        "!SESSION old\n!MESSAGE from an earlier session\n!SESSION new\njava.version=21.0.2\n"
        "!MESSAGE FrameworkEvent ERROR\n" + "  Unresolved requirement: Require-Bundle: org.example\n" * 300 +
        "  Unresolved requirement: Require-Capability: eclipse.platform; another machine\n"
        "  Unresolved requirement: Require-Capability: osgi.ee; JavaSE 25\n" * 2)
    sys.stderr.write("the reason on stderr\n" + "\tat java.base/Some.frame\n" * 40)
    sys.stdout.write("An error has occurred. See the log file\n" + os.environ["SERVER_LOG"] + ".log.\n")
    sys.stdout.flush()
    sys.exit(13)

if os.environ.get("SERVER_DIES") == "start":
    die()
SECTIONS =""").replace(
    """        send({"id": "pull\"""", """        send({"method": "language/status", "params": {"type": "ServiceReady"}})
        send({"id": "pull\"""").replace(
    """    elif msg.get("method") == "exit":""", """    elif msg.get("method") == os.environ.get("SERVER_DIES", "never"):
        die()
    elif msg.get("method") == "exit":""")


class Daemon(unittest.TestCase):
    """Runs under a HOME of its own in /tmp, since the daemon's socket lives there and its path has to stay short."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(dir="/tmp")).resolve()
        self.addCleanup(self.remove)
        self.source = self.home / "project/src/main/java/demo"
        self.source.mkdir(parents=True)
        (self.home / "project/pom.xml").write_text(
            "<project><modelVersion>4.0.0</modelVersion><groupId>d</groupId>"
            "<artifactId>d</artifactId><version>1</version></project>")
        (self.source / "A.java").write_text("package demo;\nclass A {\n  static int greet() { return 1; }\n}\n")
        (self.source / "B.java").write_text("package demo;\nclass B {\n  int x = A.greet();\n}\n")
        self.env = {**os.environ, "HOME": str(self.home)}
        self.env.pop("LSPQ_JAVA_HOME", None)

    def remove(self):
        """jdtls still writes its workspace for a moment after the daemon is told to stop."""
        self.lspq("--daemon-stop", "--root", self.home / "project", "--lang", "java")
        deadline = time.time() + 20
        while self.home.exists():
            shutil.rmtree(self.home, ignore_errors=time.time() < deadline)
            time.sleep(0.2)

    def lspq(self, *args, timeout=100, **env):
        return subprocess.run([sys.executable, SCRIPT, *map(str, args)], capture_output=True, text=True,
                              timeout=timeout, env={**self.env, **env})

    def references(self, **options):
        return self.lspq("references", self.source / "A.java", 3, 14, "--root", self.home / "project", "--daemon",
                         **options)


class DaemonServerDies(Daemon):
    def setUp(self):
        super().setUp()
        server = self.home / "jdtls"
        server.write_text(JDTLS)
        server.chmod(0o755)
        self.env.update(LSPQ_JDTLS=str(server), LSPQ_JAVA_HOME=str(self.home), SERVER_LOG=str(self.home / "log"))

    def test_the_reason_is_said_at_once(self):
        for when, said in (("start", "jdtls died while starting: exited with code 13"),
                           ("textDocument/didOpen", "server died: exited with code 13")):
            with self.subTest(when):
                run = self.references(SERVER_DIES=when, timeout=20)
                self.assertEqual((run.returncode, run.stdout), (1, ""))
                for line in (said, "the reason on stderr", "java.version=21.0.2"):
                    self.assertIn(line, run.stderr)
                self.assertEqual(run.stderr.count("osgi.ee; JavaSE 25"), 1, run.stderr)
                for noise in ("Some.frame", "Require-Bundle", "eclipse.platform", "!MESSAGE", "Traceback"):
                    self.assertNotIn(noise, run.stderr)

    def test_the_reason_is_logged_before_the_daemon_is_seen_gone(self):
        lspq, seen = load(), []
        project, log = self.home / "project", io.StringIO()
        with mock.patch.dict(os.environ, {**self.env, "SERVER_DIES": "start"}), \
                mock.patch.object(lspq, "DAEMON_DIR", self.home / "daemons"), \
                mock.patch.object(lspq, "jdtls_data_dir", lambda root: self.home), \
                mock.patch.object(lspq.LSP, "shutdown", lambda lsp: seen.append(log.getvalue())), \
                mock.patch("sys.stderr", log), self.assertRaises(SystemExit):
            lspq.run_daemon_serve(project, "java", False, 1)
        self.assertIn("the reason on stderr", seen[0])

    def test_a_server_that_cannot_run_is_said_at_once(self):
        (self.home / "jdtls").write_text("#!/nowhere/python\n")
        run = self.references(timeout=20)
        self.assertEqual(run.returncode, 1)
        self.assertIn("No such file or directory", run.stderr)

    def test_the_next_call_starts_afresh(self):
        self.assertEqual(self.references(SERVER_DIES="start", timeout=20).returncode, 1)
        self.assertEqual(self.references(timeout=20).returncode, 0)
        [pid] = (self.home / ".cache/lspq/daemons").glob("*.pid")
        os.kill(int(pid.read_text()), signal.SIGKILL)  # leaves its socket and pid files behind
        run = self.references(timeout=20)
        self.assertEqual(run.returncode, 0, run.stderr)


def homebrew_has_java_25():
    lspq = load()
    return any((lspq._java_major_version(home / "bin/java") or 0) >= 25
               for prefix in map(Path, ("/opt/homebrew", "/usr/local", "/home/linuxbrew/.linuxbrew"))
               for home in (prefix / "opt/openjdk/libexec/openjdk.jdk/Contents/Home", prefix / "opt/openjdk/libexec"))


@unittest.skipUnless(shutil.which("jdtls") and homebrew_has_java_25(), "needs jdtls and Homebrew's openjdk 25+")
class RealJdtls(Daemon):
    def test_references_with_java_21_as_java_home(self):
        (self.home / "java21/bin").mkdir(parents=True)
        (self.home / "java21/bin/java").write_text("#!/bin/sh\necho 'openjdk version \"21.0.2\"' >&2\n")
        (self.home / "java21/bin/java").chmod(0o755)
        run = self.references(JAVA_HOME=str(self.home / "java21"))
        self.assertIn("B.java:3:13", run.stdout, run.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)

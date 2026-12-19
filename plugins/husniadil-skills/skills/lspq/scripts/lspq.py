#!/usr/bin/env python3
"""lspq — one-shot LSP query client (stdlib only).

Spins up a language server over stdio, runs the JSON-RPC handshake
(initialize -> initialized -> didOpen -> <request> -> shutdown), prints the
result, and exits. No MCP. Supports TypeScript/JavaScript, Go, Python, Rust,
Java, and Kotlin (ts/go/python have cheap cold-start; rust-analyzer indexes
the whole workspace on init, and jdtls/kotlin-language-server both import the
whole Maven/Gradle project on init, so all three get longer settle/timeout
defaults below). One-shot by default for the first three; Rust also supports
--daemon to reuse a warm rust-analyzer across calls for the same project
root, and Java/Kotlin REQUIRE --daemon (one-shot is refused — the import
cost makes one-shot impractical). See --daemon-serve/--daemon-stop below.

Usage:
  lspq.py <op> <file> [line] [col] [options]

Ops:
  references | definition | implementation | hover   need line + col
  documentSymbol                                      file only
  workspaceSymbol --query <q>                         any project file + query

Options:
  --lang <ts|go|python|rust|java|kotlin>   override language (default: by extension)
  --root <dir>            project root (default: auto-detect)
  --query <q>             query for workspaceSymbol
  --timeout <sec>         response timeout (default: per-language)
  --settle <sec>          wait after didOpen before request (default: per-language)
  --debug                 stream server stderr + outgoing frames
  --daemon                Rust/Java/Kotlin only: reuse/spawn a warm server for this root (required for Java/Kotlin)
  --daemon-stop           stop the daemon for this root (needs --root or a file)
  --daemon-idle <sec>     daemon self-shutdown after N idle seconds (default 1800)

line/col are 1-based (editor style), same as the built-in LSP tool.

Binary resolution (portable): $LSPQ_<EXE> override -> PATH (skipping version-manager
shims) -> newest install under a version manager (mise/asdf). e.g. export
LSPQ_GOPLS=/path/to/gopls to point at a specific server on any setup.
"""
import argparse
import collections
import contextlib
import fcntl
import hashlib
import io
import json
import os
import pathlib
import queue
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse

HOME = pathlib.Path.home()
# Version-manager install roots (layout: <root>/<tool>/<version>/bin/<exe>).
TOOL_ROOTS = [HOME / ".local/share/mise/installs", HOME / ".asdf/installs"]

# --- Daemon mode (Rust-only, opt-in via --daemon). ---
# rust-analyzer has no cheap cold-start (see SERVERS["rust"] below), so a one-shot
# process pays full cargo-metadata + crate-graph + cache-priming cost on EVERY query.
# --daemon keeps that server warm in a background process, keyed by project root, and
# routes queries to it over a Unix socket. ts/go/python stay one-shot only — their
# cold-start is already cheap, so a daemon there would add complexity for no win.
DAEMON_DIR = HOME / ".cache/lspq/daemons"
DAEMON_IDLE_DEFAULT = 1800.0  # self-terminate after this long with no queries
DAEMON_SPAWN_POLL = 0.3
DAEMON_BIND_WAIT = 30.0  # max time to wait for a freshly-spawned daemon's socket to
                        # exist (JVM startup, not full LSP readiness) before giving up


def env_path(var):
    v = os.environ.get(var)
    return v if v and pathlib.Path(v).exists() else None


def which_real(exe):
    """shutil.which, but skip mise/asdf shims (they need a version pin and fail when run bare)."""
    p = shutil.which(exe)
    return None if (p and "/shims/" in p) else p


def lspq_env_var(exe):
    return "LSPQ_" + exe.upper().replace("-", "_")


def find_bin(exe):
    """Resolve a server binary: $LSPQ_<EXE> -> PATH (non-shim) -> newest version-manager install."""
    for cand in (env_path(lspq_env_var(exe)), which_real(exe)):
        if cand:
            return cand
    for root in TOOL_ROOTS:
        hits = sorted(pathlib.Path(root).glob(f"*/*/bin/{exe}")) if pathlib.Path(root).exists() else []
        if hits:
            return str(hits[-1])
    return None


# --- Per-language server config. settle/timeout in seconds. Binaries resolve lazily in main(). ---
SERVERS = {
    "ts":     {"exe": "typescript-language-server", "args": ["--stdio"], "langId": "typescript",
               "exts": [".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"], "timeout": 60, "settle": 2.5},
    "python": {"exe": "pyright-langserver", "args": ["--stdio"], "langId": "python",
               "exts": [".py", ".pyi"], "timeout": 60, "settle": 2.5},
    "go":     {"exe": "gopls", "args": [], "langId": "go", "exts": [".go"], "timeout": 60, "settle": 1.0},
    # rust-analyzer runs cargo metadata + full crate-graph indexing on init (no incremental
    # cache across one-shot runs), so it's slower than the others — give it more room.
    "rust":   {"exe": "rust-analyzer", "args": [], "langId": "rust", "exts": [".rs"],
               "timeout": 120, "settle": 60.0},  # settle is a ceiling here, not a flat sleep — see wait_for_indexing
    # jdtls imports the whole Maven/Gradle project on init — on a large multi-module
    # build this can take minutes, not seconds. Daemon-only (see DAEMON_ONLY_LANGS):
    # one-shot would re-pay that import on every single query, which defeats the point.
    # settle is a ceiling, not a flat sleep (see wait_for_java_ready) — 240s looked
    # generous against a small scratch project, but a real import
    # of one service plus shared libs from a large Gradle monorepo ran past 9 minutes and was
    # still actively importing, not stuck. Raised well past that observed floor.
    "java":   {"exe": "jdtls", "args": [], "langId": "java", "exts": [".java"],
               "timeout": 300, "settle": 900.0},
    # kotlin-language-server builds a full symbol index (stdlib + JDK + deps) on init,
    # same Gradle/Maven-import-cost shape as jdtls — daemon-only for the same reason.
    # Its own progress signal is much cleaner than jdtls's on a SMALL project — a
    # single "Kotlin: Indexing" token with proper begin/end (verified live) — but on
    # a large Gradle monorepo, `initialize` itself blocked with ZERO progress
    # notifications past the default 300s timeout, unlike jdtls (which answers
    # initialize fast and does the heavy work asynchronously afterward, visibly, via
    # progress). Whatever kotlin-language-server is doing during that block is
    # invisible to lspq until it either returns or the timeout below is raised past
    # it — timeout raised well past the observed floor as a result.
    "kotlin": {"exe": "kotlin-language-server", "args": [], "langId": "kotlin", "exts": [".kt", ".kts"],
               "timeout": 900, "settle": 900.0},
}
LANGID_BY_EXT = {".tsx": "typescriptreact", ".jsx": "javascriptreact",
                 ".js": "javascript", ".mjs": "javascript", ".cjs": "javascript"}
ROOT_MARKERS = {  # in priority order
    "ts":     ["tsconfig.json", "package.json"],
    "python": ["pyrightconfig.json", "pyproject.toml", "setup.py", "setup.cfg", "requirements.txt"],
    "go":     ["go.mod"],
    "rust":   ["Cargo.toml"],
    "java":   ["pom.xml", "settings.gradle", "settings.gradle.kts", "build.gradle", "build.gradle.kts"],
    "kotlin": ["pom.xml", "settings.gradle", "settings.gradle.kts", "build.gradle", "build.gradle.kts"],
}
# Languages --daemon works for at all, vs. languages that ONLY work via --daemon
# (one-shot is either unsupported or actively a bad idea for these — see per-entry
# comments in SERVERS above).
DAEMON_LANGS = {"rust", "java", "kotlin"}
DAEMON_ONLY_LANGS = {"java", "kotlin"}
SYMBOL_KINDS = {1: "File", 2: "Module", 3: "Namespace", 4: "Package", 5: "Class", 6: "Method",
                7: "Property", 8: "Field", 9: "Constructor", 10: "Enum", 11: "Interface",
                12: "Function", 13: "Variable", 14: "Constant", 23: "Struct", 26: "TypeParameter"}
POSITION_OPS = ("references", "definition", "implementation", "hover")


def python_init_options(root):
    """Point pyright at the project venv. Use workspace diagnosticMode (needed for cross-file
    references), but narrow `include` to source dirs so pyright doesn't crawl .venv into oblivion."""
    root = pathlib.Path(root)
    venv = root / ".venv/bin/python"
    src_dirs = [d.name for d in root.iterdir() if d.is_dir() and not d.name.startswith(".")
                and d.name not in ("node_modules", "__pycache__", "htmlcov", "build", "dist")]
    src_dirs = src_dirs or ["app", "src"]  # fallback if scan found nothing
    py = {
        "analysis": {
            "diagnosticMode": "workspace",
            "useLibraryCodeForTypes": False,  # don't deep-parse 3rd-party (faster)
            "include": src_dirs,
            "exclude": ["**/node_modules", "**/__pycache__", "**/.venv", "**/htmlcov", "**/build", "**/dist"],
        },
    }
    if venv.exists():
        py["pythonPath"] = py["defaultInterpreterPath"] = str(venv)
    return {"settings": {"python": py}}


INIT_OPTIONS = {"python": python_init_options}

# For `references` on Python/TS, the language server only indexes files that have
# been didOpen'd (pyright + tsserver are both VS Code-first; they don't workspace-
# scan eagerly). Pre-opening all source files before the query restores cross-file
# references — verified to lift one real service from 1 hit to 9.
WORKSPACE_EXTS = {
    "python": (".py", ".pyi"),
    "ts":     (".ts", ".tsx", ".js", ".jsx", ".cjs", ".mjs"),
    "go":     (),  # gopls handles workspace itself via go.mod
    "rust":   (),  # rust-analyzer handles workspace itself via Cargo.toml
    "java":   (),  # jdtls handles workspace itself via the Maven/Gradle project import
    "kotlin": (),  # kotlin-language-server builds its own full symbol index on init
}
WORKSPACE_EXCLUDE_DIRS = {"__pycache__", ".venv", "venv", "node_modules", "vendor",
                          "build", "dist", ".next", "htmlcov", ".pytest_cache",
                          ".tox", ".mypy_cache", ".ruff_cache", "__pypackages__"}


def walk_workspace_files(root, lang, limit):
    exts = WORKSPACE_EXTS.get(lang, ())
    if not exts:
        return []
    files = []
    for dirpath, dirnames, filenames in os.walk(pathlib.Path(root).resolve()):
        # Prune in place so excluded/hidden trees are never descended (rglob walked
        # them all and filtered after the fact — pathological in node_modules/.venv).
        dirnames[:] = sorted(d for d in dirnames
                             if d not in WORKSPACE_EXCLUDE_DIRS and not d.startswith("."))
        for name in sorted(filenames):
            if name.startswith(".") or os.path.splitext(name)[1] not in exts:
                continue
            files.append(pathlib.Path(dirpath) / name)
            if len(files) >= limit:
                sys.stderr.write(f"lspq: WARN workspace pre-open truncated at --workspace-limit "
                                 f"({limit}) — results may miss references; raise the limit to "
                                 "cover the whole project.\n")
                return files
    return files


GO_ROOTS = [HOME / ".local/share/mise/installs/go", HOME / ".asdf/installs/golang"]


def go_bin(root):
    """Bin dir of the Go toolchain matching the project's .tool-versions / go.mod.
    A monorepo may pin go per service, and gopls must run under a toolchain >= the module's
    `go` directive or it reports `no package metadata`."""
    root = pathlib.Path(root)
    want = None
    tv = root / ".tool-versions"
    if tv.exists():
        want = next((ln.split()[1] for ln in tv.read_text().splitlines()
                     if ln.split()[:1] in (["golang"], ["go"]) and len(ln.split()) > 1), None)
    if not want and (root / "go.mod").exists():
        want = next((ln.split()[1] for ln in (root / "go.mod").read_text().splitlines()
                     if ln.startswith("go ") and len(ln.split()) > 1), None)
    if not want:
        return None
    major_minor = ".".join(want.split(".")[:2])
    for base in GO_ROOTS:
        for pat in (want, f"{major_minor}.*", major_minor):
            for cand in (sorted(base.glob(pat)) if base.exists() else []):
                if (cand / "bin/go").exists():
                    return str(cand / "bin")
    return None


JAVA_ROOTS = [HOME / ".local/share/mise/installs/java", HOME / ".asdf/installs/java"]
HOMEBREW_PREFIXES = [pathlib.Path(p) for p in
                     (os.environ.get("HOMEBREW_PREFIX"), "/opt/homebrew", "/usr/local", "/home/linuxbrew/.linuxbrew") if p]
# The JDK each server itself runs on. jdtls 1.64.0 only checks for 21 in its wrapper, but its
# bundles need 25: under 21 it dies with "Unresolved requirement: org.eclipse.debug.core".
SERVER_MIN_JAVA = {"java": 25, "kotlin": 21}


def _java_major_version(java_bin):
    try:
        out = subprocess.run([str(java_bin), "-version"], capture_output=True, text=True, timeout=5).stderr
        m = re.search(r'version "(\d+)', out)
        return int(m.group(1)) if m else None
    except Exception:
        return None


def homebrew_java_homes():
    """JAVA_HOME of every Homebrew openjdk. A keg holds it under libexec, inside a .jdk bundle on macOS."""
    for prefix in HOMEBREW_PREFIXES:
        for keg in sorted(prefix.glob("opt/openjdk*"), reverse=True):
            yield keg / "libexec/openjdk.jdk/Contents/Home"
            yield keg / "libexec"


def jdtls_java_home(min_version):
    """jdtls itself needs a JDK >= min_version to RUN — completely independent of
    whatever (possibly much older) JDK the target project compiles against. A version
    manager's ambient $JAVA_HOME, activated for the project's own pin, can be — and on
    a service pinning e.g. Java 17 or 21, will be — too old for jdtls itself,
    which then refuses to start at all, not just slowly. Override via $LSPQ_JAVA_HOME;
    otherwise prefer the ambient JAVA_HOME if it's already new enough, else take the
    first install that qualifies from mise, asdf, then Homebrew."""
    override = env_path("LSPQ_JAVA_HOME")
    if override:
        return override
    ambient = os.environ.get("JAVA_HOME")
    if ambient and (pathlib.Path(ambient) / "bin/java").is_file():
        if (_java_major_version(pathlib.Path(ambient) / "bin/java") or 0) >= min_version:
            return ambient
    candidates = []
    for root in JAVA_ROOTS:
        if root.exists():
            candidates.extend(sorted(root.iterdir(), reverse=True))
    candidates.extend(homebrew_java_homes())
    for cand in candidates:
        java_bin = cand / "bin/java"
        if java_bin.is_file() and (_java_major_version(java_bin) or 0) >= min_version:
            return str(cand)
    return None


def build_env(lang, root):
    env = dict(os.environ)
    node_dir = os.path.dirname(find_bin("node") or "")  # so the servers' `#!/usr/bin/env node` resolves
    paths = [node_dir] if node_dir else []
    if lang in ("java", "kotlin"):
        # Same fix for the same reason as jdtls (see jdtls_java_home docstring):
        # kotlin-language-server's own wrapper also defaults to a modern JDK but only
        # if $JAVA_HOME is unset — an ambient one pinned old for the *project's*
        # toolchain would otherwise silently win. Whether its own minimum is below 21 is
        # untested.
        min_java = SERVER_MIN_JAVA[lang]
        jh = jdtls_java_home(min_java)
        exe = SERVERS[lang]["exe"]
        if jh and jh != env.get("JAVA_HOME"):
            sys.stderr.write(f"lspq: JAVA_HOME={jh} (ambient JAVA_HOME is unset or too old for "
                             f"{exe}, which needs {min_java}+; override via $LSPQ_JAVA_HOME)\n")
        if jh:
            env["JAVA_HOME"] = jh
            paths.insert(0, str(pathlib.Path(jh) / "bin"))
        else:
            sys.stderr.write(f"lspq: WARN no Java {min_java}+ found for {exe} itself (checked $JAVA_HOME, "
                             f"mise, asdf, Homebrew) — it will likely fail to start. Set $LSPQ_JAVA_HOME.\n")
    if lang == "go":
        gb = go_bin(root)
        if gb:
            paths.insert(0, gb)
            env["GOTOOLCHAIN"] = "local"  # use the resolved toolchain; don't auto-switch/download
        # vendor/modules.txt can be out of sync with go.mod.
        # `-mod=mod` makes gopls fall back to the module cache instead of failing with
        # "no package metadata" / "inconsistent vendoring". Only relevant when a vendor dir
        # exists — don't override module resolution elsewhere. LSPQ_GOFLAGS is an explicit
        # override, so it wins even when the shell already exports GOFLAGS.
        if os.environ.get("LSPQ_GOFLAGS"):
            env["GOFLAGS"] = os.environ["LSPQ_GOFLAGS"]
        elif "GOFLAGS" not in env and (pathlib.Path(root) / "vendor").exists():
            env["GOFLAGS"] = "-mod=mod"
            sys.stderr.write("lspq: GOFLAGS=-mod=mod (vendor/ present; set LSPQ_GOFLAGS to override)\n")
    if paths:
        env["PATH"] = os.pathsep.join([*paths, env.get("PATH", "")])
    return env


def uri(p):
    return pathlib.Path(p).resolve().as_uri()


def detect_lang(path, override):
    if override:
        return override
    ext = pathlib.Path(path).suffix
    for lang, cfg in SERVERS.items():
        if ext in cfg["exts"]:
            return lang
    sys.exit(f"lspq: cannot infer language for {path}; pass --lang")


def language_id(path, lang):
    return LANGID_BY_EXT.get(pathlib.Path(path).suffix, SERVERS[lang]["langId"])


def project_root(path, lang, override):
    if override:
        return pathlib.Path(override).resolve()
    start = pathlib.Path(path).resolve().parent
    ancestors = [start, *start.parents]
    for marker in ROOT_MARKERS.get(lang, []):
        for cur in ancestors:
            if (cur / marker).exists():
                return cur
    for cur in ancestors:
        if (cur / ".git").exists():
            return cur
    return start


# The server's state changed while it worked on the request, which rust-analyzer still does for a
# moment after it reports its indexing done. The answer is to ask again.
CONTENT_MODIFIED = -32801


class LSP:
    """Minimal stdio JSON-RPC LSP client: framed I/O on a reader thread, request/reply by id."""

    def __init__(self, cmd, root, debug, env):
        self.root = pathlib.Path(root)
        self.debug = debug
        self.q = queue.Queue()
        self._id = 0
        self._settings = {}
        self._unframed = b""  # stdout that was no LSP message, left over when the server stopped
        self._stderr = collections.deque(maxlen=15)
        self.proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=(None if debug else subprocess.PIPE), env=env,
            cwd=str(self.root))  # matters for rustup's toolchain proxy (picks up rust-toolchain.toml by cwd)
        threading.Thread(target=self._reader, daemon=True).start()
        self._stderr_reader = threading.Thread(target=self._read_stderr, daemon=True)
        self._stderr_reader.start()

    def _read_stderr(self):
        for line in self.proc.stderr or ():
            line = line.decode("utf-8", "replace").rstrip()
            if line and not re.match(r"\s+at ", line):  # a Java stack trace would push out its own message
                self._stderr.append(line)

    def last_words(self):
        """How the server ended and what it said, for a server that is gone."""
        try:
            how = f"exited with code {self.proc.wait(timeout=2)}"
        except subprocess.TimeoutExpired:
            how = "closed its output"
        self._stderr_reader.join(timeout=1)
        said = [*self._stderr, *self._unframed[-2000:].decode("utf-8", "replace").split("\n")]
        said = [line.rstrip()[:300] for line in said if line.strip()]
        return "\n  ".join([how, *said, *eclipse_log_reason("\n".join(said))])

    def _reader(self):
        buf = b""
        out = self.proc.stdout
        try:
            while True:
                while b"\r\n\r\n" not in buf:
                    chunk = out.read1(65536)  # read1: return what's available; read(n) would block for a full n
                    if not chunk:
                        self._unframed = buf
                        return self.q.put(None)
                    buf += chunk
                head, _, buf = buf.partition(b"\r\n\r\n")
                length = next((int(ln.split(b":", 1)[1]) for ln in head.split(b"\r\n")
                               if ln.lower().startswith(b"content-length:")), 0)
                while len(buf) < length:
                    chunk = out.read1(length - len(buf))
                    if not chunk:
                        return self.q.put(None)
                    buf += chunk
                body, buf = buf[:length], buf[length:]
                try:
                    self.q.put(json.loads(body.decode("utf-8", "replace")))
                except ValueError:
                    pass
        except Exception:
            self.q.put(None)

    def _send(self, msg):
        data = json.dumps(msg).encode("utf-8")
        self.proc.stdin.write(b"Content-Length: %d\r\n\r\n%s" % (len(data), data))
        self.proc.stdin.flush()
        if self.debug:
            sys.stderr.write(f">> {msg.get('method', msg.get('id'))}\n")

    def notify(self, method, params):
        self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def request(self, method, params, timeout, retries=10):
        self._id += 1
        rid = self._id
        self._send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
        deadline = time.time() + timeout
        while True:
            remaining = deadline - time.time()
            if remaining <= 0:
                raise TimeoutError(f"no response to {method} (id {rid}) within {timeout:.0f}s")
            try:
                msg = self.q.get(timeout=min(remaining, 1.0))
            except queue.Empty:
                continue
            if msg is None:
                raise EOFError("server closed connection")
            if "method" in msg and "id" in msg:      # server -> client request: must answer
                self._answer(msg)
            elif msg.get("id") == rid:               # our response
                if "error" in msg:
                    if msg["error"].get("code") == CONTENT_MODIFIED and retries:
                        time.sleep(0.5)
                        return self.request(method, params, deadline - time.time(), retries - 1)
                    raise RuntimeError(msg["error"])
                return msg.get("result")
            # else: notification or unrelated response -> ignore

    def _answer(self, msg):
        method = msg["method"]
        if method == "workspace/configuration":
            # pyright pulls its settings this way and ignores the didChangeConfiguration
            # push, so an empty answer here silently loses the project's venv.
            result = [self._resolve_section(item.get("section"))
                      for item in msg.get("params", {}).get("items", [])]
        elif method == "workspace/workspaceFolders":
            result = [{"uri": uri(self.root), "name": self.root.name}]
        else:
            result = None  # registerCapability, workDoneProgress/create, etc.
        self._send({"jsonrpc": "2.0", "id": msg["id"], "result": result})

    def _resolve_section(self, section):
        """The stored settings under a dotted section (e.g. "python.analysis"), or {}."""
        node = self._settings
        for part in section.split(".") if section else []:
            if not isinstance(node, dict) or part not in node:
                return {}
            node = node[part]
        return node

    def pump(self, duration):
        """Wait `duration` seconds while answering the server's requests. A bare sleep leaves
        its workspace/configuration pull unanswered, so pyright only starts analysing once the
        first query is already waiting on it."""
        deadline = time.time() + duration
        while (remaining := deadline - time.time()) > 0:
            try:
                msg = self.q.get(timeout=remaining)
            except queue.Empty:
                return
            if msg is None:
                return  # server closed connection; let the caller's next request surface it
            if "method" in msg and "id" in msg:
                self._answer(msg)

    def wait_for_indexing(self, max_wait):
        """rust-analyzer-specific: a flat sleep can't tell warm-cache (fast) apart from
        cold-cache (slow) indexing, so it's either wasteful or wrong. Instead pump the
        queue, tracking $/progress begin/end tokens.

        rust-analyzer runs this in phases over separate tokens — Fetching (cargo metadata),
        Building CrateGraph, Roots Scanned, then rustAnalyzer/cachePriming (observed as the
        actual final/heaviest phase on 1.96.1 — despite the name, it's what needs to finish
        before cross-file hover/references are accurate; older/newer versions may instead
        emit a token literally named Indexing). Returning on the first "nothing active" lull
        catches an inter-phase gap, not real completion, and queries land on a half-loaded
        workspace. So this only exits early once a token matching a known final-phase name
        has reached "end" and nothing else is active; if the server never emits one, it
        safely falls back to the full max_wait ceiling."""
        FINAL_PHASE_MARKERS = ("index", "cacheprim")
        deadline = time.time() + max_wait
        active = set()
        indexing_done = False
        while time.time() < deadline:
            remaining = deadline - time.time()
            try:
                msg = self.q.get(timeout=min(remaining, 0.5))
            except queue.Empty:
                continue
            if msg is None:
                return  # server closed connection; let the caller's next request surface it
            if "method" in msg and "id" in msg:
                self._answer(msg)
                continue
            if msg.get("method") == "$/progress":
                value = (msg.get("params") or {}).get("value") or {}
                token = (msg.get("params") or {}).get("token") or ""
                kind = value.get("kind")
                if self.debug:
                    sys.stderr.write(f"<< progress {token} {kind} {value.get('message', '')}\n")
                if kind == "begin":
                    active.add(token)
                elif kind == "end":
                    active.discard(token)
                    if any(marker in token.lower() for marker in FINAL_PHASE_MARKERS):
                        indexing_done = True
                    if indexing_done and not active:
                        return
            # else: unrelated notification -> ignore

    def wait_for_java_ready(self, max_wait, debug_log=None):
        """jdtls-specific readiness wait, combining two signals: $/progress begin/end
        (like rust-analyzer) and jdtls's own `language/status` notifications, whose
        `type: "ServiceReady"` is its explicit "fully started" signal.

        ServiceReady alone is NOT safe to trust instantly: verified live (jdtls 1.60.0)
        that a "Building"/"Searching..." progress pair can start immediately AFTER
        ServiceReady fires — the same premature-exit trap wait_for_indexing had before
        it required a specific final-phase name. jdtls has no equivalently reliable
        fixed final-phase name to key on (unverified across versions/project sizes),
        so instead this requires GRACE seconds of true silence — no new progress
        activity, nothing active — after the ready signal(s) appear, before trusting
        it. Falls back to the same grace-after-quiet logic even without ServiceReady
        (for jdtls configs that don't send it), and to the hard max_wait ceiling if it
        never goes quiet. debug_log collects raw signal names for a live run to
        confirm which one actually fired."""
        GRACE = 2.0
        deadline = time.time() + max_wait
        active = set()
        service_ready = False
        saw_progress = False
        quiet_since = None
        while time.time() < deadline:
            remaining = deadline - time.time()
            try:
                msg = self.q.get(timeout=min(remaining, 0.5))
            except queue.Empty:
                if (quiet_since is not None and (service_ready or saw_progress)
                        and time.time() - quiet_since >= GRACE):
                    return
                continue
            if msg is None:
                return
            if "method" in msg and "id" in msg:
                self._answer(msg)
                continue
            method = msg.get("method")
            if method == "$/progress":
                value = (msg.get("params") or {}).get("value") or {}
                token = (msg.get("params") or {}).get("token") or ""
                kind = value.get("kind")
                if self.debug:
                    sys.stderr.write(f"<< progress {token} {kind} {value.get('message', '')}\n")
                if debug_log is not None:
                    debug_log.append(f"progress {token} {kind}")
                if kind in ("begin", "report"):
                    # A bare "report" with no prior "begin" for its token is real,
                    # observed live against a slow Gradle monorepo import: jdtls sent
                    # two "report" lines minutes apart for the same token and NO
                    # "begin"/"end" at all in that window. Treating only "begin" as
                    # activity left that token permanently untracked, so a >GRACE gap
                    # between two reports read as "quiet" and returned early while
                    # jdtls was still deep in "Importing root project" — the query
                    # that followed then timed out waiting on a server that wasn't
                    # done. Any report now counts as "still working" too.
                    saw_progress = True
                    active.add(token)
                elif kind == "end":
                    active.discard(token)
            elif method == "language/status":
                params = msg.get("params") or {}
                status_type = str(params.get("type", ""))
                if self.debug:
                    sys.stderr.write(f"<< status {status_type} {params.get('message', '')}\n")
                if debug_log is not None:
                    debug_log.append(f"status {status_type}")
                if status_type.lower() == "serviceready":
                    service_ready = True
            quiet_since = time.time() if not active else None
            if (quiet_since is not None and (service_ready or saw_progress)
                    and time.time() - quiet_since >= GRACE):
                return
            # else: unrelated notification -> ignore

    def initialize(self, timeout, init_options=None):
        self.request("initialize", {
            "processId": os.getpid(),
            "rootUri": uri(self.root),
            "rootPath": str(self.root),
            "workspaceFolders": [{"uri": uri(self.root), "name": self.root.name}],
            "capabilities": {
                "workspace": {"configuration": True, "workspaceFolders": True,
                              "symbol": {"symbolKind": {"valueSet": list(range(1, 27))}}},
                "textDocument": {
                    "synchronization": {"dynamicRegistration": False},
                    "references": {}, "definition": {"linkSupport": True},
                    "implementation": {"linkSupport": True},
                    "hover": {"contentFormat": ["markdown", "plaintext"]},
                    "documentSymbol": {"hierarchicalDocumentSymbolSupport": True},
                },
                "window": {"workDoneProgress": True},
            },
            "initializationOptions": init_options or {},
        }, timeout)
        self._settings = (init_options or {}).get("settings", {})  # served on workspace/configuration pulls
        self.notify("initialized", {})
        if init_options and "settings" in init_options:
            self.notify("workspace/didChangeConfiguration", {"settings": init_options["settings"]})

    def did_open(self, path, langid):
        self.notify("textDocument/didOpen", {"textDocument": {
            "uri": uri(path), "languageId": langid, "version": 1,
            "text": pathlib.Path(path).read_text(encoding="utf-8", errors="replace")}})

    def shutdown(self):
        for step in (lambda: self.request("shutdown", None, 5),
                     lambda: self.notify("exit", None),
                     self.proc.terminate):
            try:
                step()
            except Exception:
                pass
        try:
            self.proc.wait(timeout=2)
        except Exception:
            self.proc.kill()
        for pipe in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            try:
                pipe.close()
            except Exception:
                pass


def eclipse_log_reason(said):
    """jdtls only says "An error has occurred. See the log file ...". That log runs to hundreds of
    lines: keep the capabilities nothing provided (the Java version its bundles need is one), which
    every other unresolved bundle follows from, or else its last messages. The launchers for other
    platforms never resolve, which is no reason."""
    m = re.search(r"See the log file\s+(/.+?\.log)\.?$", said, re.M)
    try:
        log = pathlib.Path(m.group(1)).read_text(encoding="utf-8", errors="replace").rpartition("!SESSION")[2]
    except (AttributeError, OSError):
        return []
    lines = [line.strip() for line in log.splitlines()]
    reason = [ln for ln in lines if ln.startswith("Unresolved requirement: Require-Capability")
              and "eclipse.platform" not in ln]
    reason = reason or [ln for ln in lines if ln.startswith("!MESSAGE")][-5:]
    return list(dict.fromkeys([ln for ln in lines if ln.startswith("java.version=")] + reason))


def root_key(root, lang):
    """Stable identifier for a (project root, language) pair, used to key per-root
    daemon files AND the jdtls per-project data dir. Hashes the full resolved path
    PLUS the language — jdtls's own default -data path only hashes the cwd's
    basename, which collides for same-named-but-different projects; we always pass
    -data explicitly instead. Language is part of the key because a project can
    mix languages that each need their own daemon at the same root — confirmed
    real: one service had both .java and .kt sources under one root,
    so a Java daemon and a Kotlin daemon for it must never share a socket."""
    return hashlib.sha256(f"{pathlib.Path(root).resolve()}\0{lang}".encode()).hexdigest()[:16]


def daemon_paths(root, lang):
    """Socket/lock/log/pid file paths for a (root, lang) daemon, keyed by a hash so
    different projects — or different languages at the same root — never collide."""
    DAEMON_DIR.mkdir(parents=True, exist_ok=True)
    base = DAEMON_DIR / root_key(root, lang)
    return {"sock": base.with_suffix(".sock"), "lock": base.with_suffix(".lock"),
            "log": base.with_suffix(".log"), "pid": base.with_suffix(".pid")}


def daemon_alive(paths):
    try:
        os.kill(int(paths["pid"].read_text()), 0)
    except (OSError, ValueError):  # no pid file, or a pid that is gone or somebody else's
        return False
    return True


def daemon_gone(root, lang, paths):
    """Exit saying why the daemon stopped, from what it logged since its last spawn."""
    log = paths["log"].read_text(encoding="utf-8", errors="replace") if paths["log"].exists() else ""
    said = log.rpartition("--- spawning ")[2].strip().splitlines()[1:][-25:]
    sys.exit("\n  ".join([f"lspq: the {lang} daemon for {root} stopped before it answered (log: {paths['log']})",
                          *said]))


def jdtls_data_dir(root):
    """jdtls needs a persistent per-project workspace-data dir (its own index/cache
    lives there). Unlike the daemon's sock/pid/log, this is NOT cleaned up when the
    daemon exits — keeping it lets a future cold start reuse jdtls's own on-disk
    cache instead of re-importing the project from scratch. Java-only (kotlin-
    language-server doesn't take a -data flag), so the key is pinned to "java" rather
    than threading lang through every caller for a single fixed use."""
    d = HOME / ".cache/lspq/jdtls-data" / root_key(root, "java")
    d.mkdir(parents=True, exist_ok=True)
    return d


def try_daemon_request(sock_path, req, timeout):
    """Send one request to a running daemon.

    Returns the response dict on success. Returns None ONLY when nothing is
    listening at all (no socket file, or connect itself is refused — a stale socket
    from a crashed daemon) — the actual "go ahead and spawn one" signal. Raises
    TimeoutError if a daemon IS listening (connect succeeded) but didn't respond in
    time — it's real and just busy, e.g. serializing behind another client's slow
    query for the same root, NOT grounds to spawn a duplicate. Confirmed live: with
    the old version (which treated both cases as "None"), two lspq calls overlapping
    while jdtls was still importing a large project spawned THREE separate jdtls
    processes all pointed at the same -data workspace dir at once."""
    if not sock_path.exists():
        return None
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.settimeout(timeout)
        s.connect(str(sock_path))
    except (ConnectionRefusedError, FileNotFoundError, OSError):
        s.close()
        return None  # stale socket file from a crashed daemon, or genuinely not up yet
    try:
        s.sendall(json.dumps(req).encode("utf-8"))
        s.shutdown(socket.SHUT_WR)
        buf = b""
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            buf += chunk
        return json.loads(buf.decode("utf-8"))
    except socket.timeout:
        raise TimeoutError(f"daemon at {sock_path} is running but didn't respond within {timeout}s")
    except (OSError, ValueError):
        # OSError: connection dropped mid-request. ValueError (json.JSONDecodeError
        # is a subclass): the daemon closed the connection having written zero or
        # partial bytes — confirmed live when a daemon's own lsp.initialize() timed
        # out and its process exited mid-request, leaving this end with an empty
        # buf that json.loads() choked on as a raw, unhandled traceback instead of
        # the same "treat as gone" outcome a plain dropped connection already gets.
        return None
    finally:
        s.close()


def spawn_daemon(root, lang, debug, idle):
    paths = daemon_paths(root, lang)
    logf = open(paths["log"], "ab")
    cmd = [sys.executable, str(pathlib.Path(__file__).resolve()),
           "--daemon-serve", "--root", str(root), "--lang", lang, "--daemon-idle", str(idle)]
    if debug:
        cmd.append("--debug")
    logf.write(f"\n--- spawning {time.strftime('%Y-%m-%d %H:%M:%S')}: {' '.join(cmd)} ---\n".encode())
    logf.flush()
    return subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=logf, stderr=logf,
                            start_new_session=True, close_fds=True)


def run_via_daemon(root, lang, req, debug, idle, spawn_timeout):
    """Client side of --daemon: reuse a live daemon for this root, or spawn one and
    wait for it. A lock file serializes concurrent SPAWNS for the same root (e.g. two
    lspq calls racing on a cold cache) so only one server process ever gets started —
    but the lock is released as soon as the new daemon's socket exists, NOT held
    until it finishes initializing. Confirmed live why that distinction matters:
    kotlin-language-server can block its own `initialize` response for 10+ minutes
    against a large project; the first version of this function held the lock the
    whole time it waited on that (via a shared probe() that treated any busy-timeout
    as fatal, even a quick 2s recheck), so when that daemon later died, every OTHER
    client was blocked from even attempting a fresh spawn until the first one's own
    multi-hundred-second timeout finally expired and released the lock."""
    paths = daemon_paths(root, lang)

    def quick_check(timeout):
        """Non-fatal probe for the fast initial/recheck calls: returns the response
        on success, None if busy-or-absent. A short busy-timeout here just means
        'not yet' — the caller decides what to do, it's never treated as final."""
        try:
            return try_daemon_request(paths["sock"], req, timeout)
        except TimeoutError:
            return None

    resp = quick_check(2.0)
    if resp is not None:
        return resp

    paths["lock"].touch(exist_ok=True)
    with open(paths["lock"], "w") as lock_f:
        fcntl.flock(lock_f, fcntl.LOCK_EX)
        try:
            resp = quick_check(2.0)  # recheck: did we lose the race, or is it now busy?
            if resp is not None:
                return resp
            # A daemon that was killed leaves its socket behind, so the file alone proves nothing.
            if not paths["sock"].exists() or not daemon_alive(paths):
                paths["sock"].unlink(missing_ok=True)
                sys.stderr.write(f"lspq: no daemon for root={root}, spawning "
                                 f"(cold import/index — first call here can take a while)...\n")
                daemon = spawn_daemon(root, lang, debug, idle)
                bind_deadline = time.time() + DAEMON_BIND_WAIT
                while time.time() < bind_deadline and not paths["sock"].exists():
                    if daemon.poll() is not None:
                        daemon_gone(root, lang, paths)
                    time.sleep(DAEMON_SPAWN_POLL)
                if not paths["sock"].exists():
                    sys.exit(f"lspq: daemon for {root} never created its socket within "
                             f"{DAEMON_BIND_WAIT}s (see {paths['log']})")
        finally:
            fcntl.flock(lock_f, fcntl.LOCK_UN)

    # Outside the lock: the socket exists now (ours or another client's) — wait for
    # the real response with the full budget. A timeout HERE is terminal: it means
    # busy for the entire budget, not just "hasn't started yet".
    deadline = time.time() + spawn_timeout
    while time.time() < deadline:
        try:
            resp = try_daemon_request(paths["sock"], req, max(1.0, deadline - time.time()))
        except TimeoutError as e:
            sys.exit(f"lspq: {e}")
        if resp is not None:
            return resp
        if not daemon_alive(paths):
            daemon_gone(root, lang, paths)
        time.sleep(DAEMON_SPAWN_POLL)
    sys.exit(f"lspq: daemon for {root} did not come up within {spawn_timeout}s "
             f"(see {paths['log']})")


def stop_daemon(root, lang):
    paths = daemon_paths(root, lang)
    try:
        resp = try_daemon_request(paths["sock"], {"cmd": "stop"}, timeout=5.0)
    except TimeoutError:
        # It's alive but stuck serializing behind a slow in-flight query (single
        # connection handled at a time) — "stop" queues the same as any other
        # request and won't jump the line. kill -9 the pid is the only prompt way
        # out; the daemon's own crash-cleanup path removes its socket/pid files.
        pid = paths["pid"].read_text().strip() if paths["pid"].exists() else None
        hint = f" kill it directly with: kill {pid}" if pid else ""
        sys.exit(f"lspq: daemon for {root} is busy with an in-flight query and didn't "
                 f"answer 'stop' within 5s (it will get to it eventually).{hint}")
    if resp is None:
        print(f"lspq: no daemon running for {root}")
    else:
        print(f"lspq: stopped daemon for {root}")


def uri_to_path(u):
    if u.startswith("file://"):
        return urllib.parse.unquote(urllib.parse.urlparse(u).path)
    return u


def loc_str(loc, root):
    u = loc.get("uri") or loc.get("targetUri") or ""
    rng = loc.get("range") or loc.get("targetSelectionRange") or loc.get("targetRange")
    p = uri_to_path(u)
    try:
        p = str(pathlib.Path(p).resolve().relative_to(root))
    except ValueError:
        pass
    if rng is None:
        # LSP 3.17 allows workspace/symbol to return a range-less "LocationUriOnly"
        # (just {uri}) for cheap results, resolved lazily via workspaceSymbol/resolve
        # if the client asks for it — lspq doesn't. Confirmed live against
        # kotlin-language-server, which always returns this lean form: printing a
        # fabricated 0:1 here would look like a real (wrong) position rather than
        # "not provided" — say so plainly instead.
        return f"{p}:? (no range returned by server)"
    start = rng.get("start", {})
    return f"{p}:{start.get('line', -1) + 1}:{start.get('character', 0) + 1}"


def print_locations(label, result, root, queried_path=None, warn_single=False):
    locs = result if isinstance(result, list) else ([result] if result else [])
    print(f"{len(locs)} {label}:")
    for loc in locs:
        print("  " + loc_str(loc, root))
    # Cross-file blind-spot guard: if every hit is in the queried file, the language
    # server likely missed cross-file usages (common in pyright cross-file, pure-JS
    # without jsconfig, or TS workspace-package boundaries). For references the
    # strongest signal is exactly ONE hit (the declaration itself) — warn_single
    # covers it; for definition/implementation a lone same-file hit is normal.
    if queried_path and len(locs) >= (1 if warn_single else 2):
        files = set()
        for loc in locs:
            p = uri_to_path(loc.get("uri") or loc.get("targetUri") or "")
            try:
                files.add(str(pathlib.Path(p).resolve()))
            except OSError:
                files.add(p)
        if files == {queried_path}:
            suffix = " (or the symbol is genuinely local/unused)" if len(locs) == 1 else ""
            sys.stderr.write(
                f"lspq: WARN all {len(locs)} hit(s) are intra-file — cross-file refs "
                f"likely missed{suffix} (verify with `grep -rln <Symbol>`).\n")


def print_symbols(syms, depth=0):
    for s in syms or []:
        rng = s.get("selectionRange") or s.get("range") or s.get("location", {}).get("range", {})
        line = rng.get("start", {}).get("line", -1) + 1
        print(f"  {'  ' * depth}{SYMBOL_KINDS.get(s.get('kind'), s.get('kind'))} {s.get('name')}  :{line}")
        print_symbols(s.get("children"), depth + 1)


def hover_text(result):
    contents = (result or {}).get("contents")
    if isinstance(contents, dict):
        contents = contents.get("value")
    elif isinstance(contents, list):
        contents = "\n".join(c.get("value", str(c)) if isinstance(c, dict) else str(c) for c in contents)
    return contents or "(no hover info)"


def dispatch_query(lsp, root, lang, path, op, pos, query, timeout):
    """The actual op -> LSP request -> printed result logic. Shared by one-shot main()
    and the daemon's per-connection handler so both paths behave identically."""
    td = {"textDocument": {"uri": uri(path)}}
    if op == "references":
        req = {**td, "position": pos, "context": {"includeDeclaration": True}}
        print_locations("reference(s)", lsp.request("textDocument/references", req, timeout), root,
                        queried_path=path, warn_single=True)
    elif op in ("definition", "implementation"):
        if op == "implementation" and lang == "kotlin":
            # kotlin-language-server doesn't implement textDocument/implementation at
            # all — confirmed live: it throws UnsupportedOperationException from the
            # lsp4j base class, not just an empty/unreliable result like tsserver.
            # There's nothing to retry differently here; skip straight to the working
            # fallback instead of surfacing a raw stack-trace-shaped LSP error.
            print("0 implementation(s):")
            sys.stderr.write("lspq: NOTE kotlin-language-server does not implement `textDocument/implementation` "
                             "at all (not flaky — unsupported); use `references` on the interface/supertype "
                             "NAME instead (not the method) to catch `class Foo : Greeter` supertype usages.\n")
            return
        result = lsp.request(f"textDocument/{op}", {**td, "position": pos}, timeout)
        print_locations(f"{op}(s)", result, root, queried_path=path)
        if op == "implementation" and lang == "ts" and not result:
            sys.stderr.write("lspq: NOTE tsserver `implementation` op is flaky in TS; "
                             "retry with `references` on the interface name to catch `implements <Name>`.\n")
    elif op == "hover":
        print(hover_text(lsp.request("textDocument/hover", {**td, "position": pos}, timeout)))
    elif op == "documentSymbol":
        print_symbols(lsp.request("textDocument/documentSymbol", td, timeout))
    elif op == "workspaceSymbol":
        syms = lsp.request("workspace/symbol", {"query": query}, timeout) or []
        for s in syms:
            kind = SYMBOL_KINDS.get(s.get("kind"), s.get("kind"))
            print(f"  {kind} {s.get('name')}  {loc_str(s.get('location', {}), root)}")
        if not syms and lang == "python":
            sys.stderr.write("lspq: NOTE workspace/symbol returned nothing, which is expected on Python: pyright "
                             "does not list project symbols by name here. Use `grep` to search by name, "
                             "`documentSymbol` to outline a file, or `references`/`definition` from a position.\n")
    else:
        sys.exit(f"lspq: unknown op: {op}")


def daemon_sync_file(lsp, path, state):
    """Keep the daemon's view of a file in sync with disk via mtime check: didOpen the
    first time, didChange (with a bumped version) if it changed since. Give the server
    a brief moment after either — full re-indexing already happened once at daemon
    startup, so incremental single-file reanalysis is fast, not another full wait."""
    mtime = os.path.getmtime(path)
    entry = state["opened"].get(path)
    if entry is None:
        lsp.did_open(path, language_id(path, state["lang"]))
        state["opened"][path] = {"mtime": mtime, "version": 1}
        time.sleep(0.5)
    elif entry["mtime"] != mtime:
        entry["version"] += 1
        entry["mtime"] = mtime
        lsp.notify("textDocument/didChange", {
            "textDocument": {"uri": uri(path), "version": entry["version"]},
            "contentChanges": [{"text": pathlib.Path(path).read_text(encoding="utf-8", errors="replace")}],
        })
        time.sleep(0.5)


def handle_query(lsp, root, state, req):
    """Daemon-side handler for one client request: sync the file, run the same
    dispatch_query() the one-shot path uses, and capture its stdout/stderr instead of
    letting them hit the daemon's own streams."""
    path = str(pathlib.Path(req["file"]).resolve())
    if not os.path.exists(path):
        return {"ok": False, "stdout": "", "stderr": f"lspq: no such file: {path}\n"}
    line, col = req.get("line"), req.get("col")
    pos = {"line": line - 1, "character": col - 1} if line and col else None
    op = req["op"]
    if op in POSITION_OPS and pos is None:
        return {"ok": False, "stdout": "", "stderr": f"lspq: {op} needs line and col\n"}
    if op == "workspaceSymbol" and not req.get("query"):
        return {"ok": False, "stdout": "", "stderr": "lspq: workspaceSymbol needs --query\n"}

    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            if not state["indexed"]:
                lsp.did_open(path, language_id(path, state["lang"]))
                state["opened"][path] = {"mtime": os.path.getmtime(path), "version": 1}
                sys.stderr.write(f"lspqd: waiting for {state['lang']} indexing (up to {state['settle']}s)...\n")
                if state["lang"] in ("java", "kotlin"):
                    lsp.wait_for_java_ready(state["settle"])
                else:
                    lsp.wait_for_indexing(state["settle"])
                state["indexed"] = True
            else:
                daemon_sync_file(lsp, path, state)
            dispatch_query(lsp, root, state["lang"], path, op, pos, req.get("query"),
                           req.get("timeout") or SERVERS[state["lang"]]["timeout"])
        return {"ok": True, "stdout": out.getvalue(), "stderr": err.getvalue()}
    except SystemExit as e:
        return {"ok": False, "stdout": out.getvalue(), "stderr": err.getvalue() + f"{e.code}\n"}
    except (EOFError, BrokenPipeError):
        # underlying rust-analyzer process died — surface it, then let the caller's
        # loop see fatal=True and shut the daemon down so the next client respawns fresh.
        return {"ok": False, "stdout": out.getvalue(), "stderr": err.getvalue() + f"lspq: server died: {lsp.last_words()}\n",
                "fatal": True}
    except Exception as e:
        return {"ok": False, "stdout": out.getvalue(), "stderr": err.getvalue() + f"lspq: error: {e}\n"}


def run_daemon_serve(root, lang, debug, idle):
    """Server side of --daemon: own one warm LSP session for this root, accept queries
    over a Unix socket until idle-timeout, a client sends {"cmd": "stop"}, or the
    underlying language server dies."""
    root = pathlib.Path(root).resolve()
    paths = daemon_paths(root, lang)
    cfg = SERVERS[lang]
    server_bin = find_bin(cfg["exe"])
    if not server_bin:
        sys.stderr.write(f"lspqd: server binary not found: {cfg['exe']}\n")
        sys.exit(1)

    # Refuse to start a second daemon for a root that already has a live one — don't
    # silently steal its socket. Confirmed live: three jdtls processes ended up
    # pointed at the same -data dir concurrently before run_via_daemon's busy/absent
    # fix existed, because each new daemon unconditionally unlinked+rebound the
    # previous (still-running, just busy) daemon's socket out from under it.
    if daemon_alive(paths):
        sys.stderr.write(f"lspqd: a daemon for {root} already appears to be running "
                         f"(pid {paths['pid'].read_text().strip()}); refusing to start a second one.\n")
        sys.exit(1)

    for p in (paths["sock"], paths["pid"]):
        with contextlib.suppress(FileNotFoundError):
            p.unlink()

    if lang == "java":
        # jdtls needs an explicit, stable -data dir per project (its default hashes
        # only the cwd's basename, which collides across same-named projects).
        cmd = [server_bin, "-data", str(jdtls_data_dir(root))]
    else:
        cmd = [server_bin, *cfg["args"]]
    lsp = LSP(cmd, root, debug, build_env(lang, root))
    server = None
    try:
        # Bind+listen BEFORE the (possibly very slow) LSP initialize — confirmed live
        # on a large Gradle monorepo: kotlin-language-server can block `initialize` itself for
        # 10+ minutes with zero progress notifications (unlike jdtls, which answers
        # initialize fast and does its slow work asynchronously afterward). Binding
        # first means the socket file exists immediately, so another lspq client
        # racing in during that window sees "connected but busy" (via
        # try_daemon_request's busy/absent distinction) instead of "nothing
        # listening" — which used to make it spawn a second daemon on top of a first
        # one that hadn't finished initializing yet.
        # The pid file comes first: a client that finds the socket reads it to tell busy from gone.
        paths["pid"].write_text(str(os.getpid()))
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(str(paths["sock"]))
        server.listen(8)
        server.settimeout(5.0)
        sys.stderr.write(f"lspqd: binding root={root} lang={lang} pid={os.getpid()} "
                         f"sock={paths['sock']} — starting {cfg['exe']}...\n")

        builder = INIT_OPTIONS.get(lang)
        try:
            lsp.initialize(cfg["timeout"], builder(root) if builder else None)
        except (EOFError, BrokenPipeError, TimeoutError, RuntimeError) as e:
            died = isinstance(e, (EOFError, BrokenPipeError))
            # Logged here and not by sys.exit, which prints only after the cleanup below: the
            # client reads the log as soon as the pid file is gone.
            sys.stderr.write(f"lspqd: {cfg['exe']} " + (f"died while starting: {lsp.last_words()}\n" if died
                                                       else f"did not start: {e}\n"))
            sys.exit(1)
        sys.stderr.write(f"lspqd: ready root={root} lang={lang} pid={os.getpid()} idle_timeout={idle}s\n")

        state = {"lang": lang, "opened": {}, "indexed": False, "settle": cfg["settle"]}
        last_activity = time.time()
        while True:
            try:
                conn, _ = server.accept()
            except socket.timeout:
                if time.time() - last_activity > idle:
                    sys.stderr.write(f"lspqd: idle {idle}s, shutting down\n")
                    return
                continue
            last_activity = time.time()
            with conn:
                try:
                    data = b""
                    while True:
                        chunk = conn.recv(65536)
                        if not chunk:
                            break
                        data += chunk
                    req = json.loads(data.decode("utf-8"))
                except (OSError, json.JSONDecodeError) as e:
                    sys.stderr.write(f"lspqd: bad request: {e}\n")
                    continue
                if req.get("cmd") == "stop":
                    with contextlib.suppress(OSError):
                        conn.sendall(json.dumps({"ok": True, "stdout": "", "stderr": ""}).encode())
                    sys.stderr.write("lspqd: stop requested\n")
                    return
                resp = handle_query(lsp, root, state, req)
                with contextlib.suppress(OSError):
                    conn.sendall(json.dumps(resp).encode("utf-8"))
                if resp.get("fatal"):
                    return
    finally:
        lsp.shutdown()
        for p in (paths["sock"], paths["pid"]):
            with contextlib.suppress(FileNotFoundError):
                p.unlink()
        if server is not None:
            with contextlib.suppress(OSError):
                server.close()


def main():
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("op", nargs="?")
    ap.add_argument("file", nargs="?")
    ap.add_argument("line", nargs="?", type=int)
    ap.add_argument("col", nargs="?", type=int)
    ap.add_argument("--lang")
    ap.add_argument("--root")
    ap.add_argument("--query")
    ap.add_argument("--timeout", type=float)
    ap.add_argument("--settle", type=float)
    ap.add_argument("--workspace", action="store_true",
                    help="pre-open all project files (for cross-file refs on python/ts; auto-enabled for references)")
    ap.add_argument("--no-workspace", action="store_true", help="disable workspace pre-open")
    ap.add_argument("--workspace-limit", type=int, default=500,
                    help="max files to pre-open (default 500)")
    ap.add_argument("--debug", action="store_true")
    ap.add_argument("--daemon", action="store_true",
                    help="Rust/Java/Kotlin only: reuse/spawn a warm daemon for this project root")
    ap.add_argument("--daemon-idle", type=float, default=DAEMON_IDLE_DEFAULT,
                    help=f"daemon self-shutdown after N idle seconds (default {DAEMON_IDLE_DEFAULT:.0f})")
    ap.add_argument("--daemon-stop", action="store_true", help="stop the daemon for this root, if any")
    ap.add_argument("--daemon-serve", action="store_true", help=argparse.SUPPRESS)  # internal: spawned by --daemon
    a = ap.parse_args()

    if a.daemon_serve:
        if not a.root:
            sys.exit("lspq: --daemon-serve needs --root")
        run_daemon_serve(a.root, a.lang or "rust", a.debug, a.daemon_idle)
        return

    if a.daemon_stop:
        # lang is part of the daemon's identity now (see root_key) — a project can
        # have separate Java and Kotlin daemons at the same root, so stopping "the"
        # daemon for a root needs to know which one.
        lang = a.lang or (detect_lang(a.file, None) if a.file else None)
        if not lang:
            sys.exit("lspq: --daemon-stop needs --lang (or a <file> to detect it from) "
                     "when used with --root directly")
        root = pathlib.Path(a.root).resolve() if a.root else project_root(
            str(pathlib.Path(a.file).resolve()), lang, None)
        stop_daemon(root, lang)
        return

    if not a.op or not a.file:
        sys.exit("lspq: need <op> <file> (or --daemon-stop / --daemon-serve)")

    path = str(pathlib.Path(a.file).resolve())
    if not os.path.exists(path):
        sys.exit(f"lspq: no such file: {path}")
    lang = detect_lang(path, a.lang)
    cfg = SERVERS[lang]
    root = project_root(path, lang, a.root)
    timeout = a.timeout if a.timeout is not None else cfg["timeout"]
    settle = a.settle if a.settle is not None else cfg["settle"]
    pos = {"line": a.line - 1, "character": a.col - 1} if a.line and a.col else None

    if a.op in POSITION_OPS and pos is None:
        sys.exit(f"lspq: {a.op} needs line and col")
    if a.op == "workspaceSymbol" and not a.query:
        sys.exit("lspq: workspaceSymbol needs --query")

    if lang in DAEMON_ONLY_LANGS and not a.daemon:
        sys.exit(f"lspq: {lang} only works via --daemon ({cfg['exe']} project import is too slow "
                f"for one-shot); rerun with --daemon.")

    if a.daemon:
        if lang not in DAEMON_LANGS:
            sys.stderr.write(f"lspq: --daemon isn't supported for lang={lang} "
                             f"(only {', '.join(sorted(DAEMON_LANGS))}); running one-shot instead.\n")
        else:
            req = {"op": a.op, "file": path, "line": a.line, "col": a.col,
                  "query": a.query, "timeout": timeout}
            spawn_timeout = cfg["timeout"] + settle + 30  # init + full cold import/index + margin
            resp = run_via_daemon(root, lang, req, a.debug, a.daemon_idle, spawn_timeout)
            sys.stdout.write(resp.get("stdout", ""))
            sys.stderr.write(resp.get("stderr", ""))
            sys.exit(0 if resp.get("ok") else 1)

    server_bin = find_bin(cfg["exe"])
    if not server_bin:
        sys.exit(f"lspq: server binary not found: {cfg['exe']} (set {lspq_env_var(cfg['exe'])} to override)")

    # Workspace pre-open: only auto-on for Python references. pyright doesn't workspace-index
    # eagerly (1->29 refs verified on one real service class).
    # Tsserver was tested at 1414 files and REGRESSED to 0 refs (overwhelmed), so it stays off
    # for TS — opt-in via --workspace if you need it on a small TS project.
    workspace = (a.workspace or (a.op == "references" and lang == "python")) and not a.no_workspace
    sys.stderr.write(f"lspq: lang={lang} root={root} timeout={timeout}s settle={settle}s workspace={workspace}\n")
    lsp = LSP([server_bin, *cfg["args"]], root, a.debug, build_env(lang, root))
    try:
        builder = INIT_OPTIONS.get(lang)
        lsp.initialize(timeout, builder(root) if builder else None)
        lsp.did_open(path, language_id(path, lang))
        if workspace:
            ws_files = walk_workspace_files(root, lang, a.workspace_limit)
            sys.stderr.write(f"lspq: pre-opening {len(ws_files)} workspace file(s)...\n")
            for wf in ws_files:
                if str(wf.resolve()) == path:  # already opened above
                    continue
                try:
                    lsp.did_open(str(wf), language_id(str(wf), lang))
                except Exception:
                    pass  # individual file failures shouldn't kill the run
            settle = max(settle, 4.0 + len(ws_files) * 0.02)  # scale settle with file count
        if settle and lang == "rust":
            sys.stderr.write(f"lspq: waiting for rust-analyzer indexing (up to {settle}s)...\n")
            lsp.wait_for_indexing(settle)
        elif settle:
            lsp.pump(settle)

        dispatch_query(lsp, root, lang, path, a.op, pos, a.query, timeout)
    finally:
        lsp.shutdown()


if __name__ == "__main__":
    main()

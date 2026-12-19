---
name: lspq
description: Semantic code navigation for TypeScript/JavaScript, Go, Python, Rust, Java, and Kotlin via a real language server (LSP) — find references, go-to-definition, implementations, hover/type info, and document/workspace symbol outlines. Use INSTEAD OF grep when you need type-accurate answers to "who calls X", "where is X defined/implemented", "what type is X", or "outline this file"'s symbols, in .ts/.tsx/.js/.go/.py/.rs/.java/.kt/.kts files. One-shot for the first three; Rust/Java/Kotlin are daemon-related (Java/Kotlin daemon-only) — see below.
---

# lspq — LSP-grade code navigation (TypeScript / Go / Python / Rust / Java / Kotlin)

A bundled one-shot LSP client. It boots the right language server (tsserver / gopls / pyright / rust-analyzer / jdtls / kotlin-language-server), runs the JSON-RPC handshake, answers ONE query, and exits. Results are **semantically resolved** (types, overloads, cross-file) — far more accurate than grep for "who calls / where defined / what type".

## When to use this skill

Reach for `lspq` instead of `grep`/`Grep` when the question is about code *meaning* in a TS/JS/Go/Python/Rust/Java/Kotlin file:

- "Who calls / what references this function/method/symbol?" → `references`
- "Where is this defined?" / "jump to definition" → `definition`
- "What implements this interface/abstract method?" → `implementation` (not supported by kotlin-language-server — see quirks)
- "What is the type / signature / doc of this symbol?" → `hover`
- "Outline the symbols (classes/functions/fields) in this file" → `documentSymbol`
- "Find a symbol by name across the project" → `workspaceSymbol`

Keep using grep when: you want text/string matching, or you're searching non-code. Java is fully supported via `lspq --daemon` — verified against a service in a large Gradle monorepo, not just a small Maven project. Kotlin is fully implemented and verified via `lspq --daemon` on a small Gradle project (all 6 ops, minus the always-unsupported `implementation`) — but **at large-monorepo scale, `kotlin-language-server`'s `initialize` call timed out after the full 900s (15 min) budget with zero progress signal**, confirmed live against that same service; treat Kotlin at that scale as currently broken, not just slow, and use graphify there instead until this is investigated further (a newer kotlin-language-server release, a smaller/scoped `--root`, or a different server entirely).

## Complement: graphify (per-service knowledge graph)

`lspq` and the `graphify` skill have non-overlapping strengths. If a service has `graphify-out/` already built, reach for graphify when:

| Question | Tool | Why |
|---|---|---|
| "Who calls method X" in **Kotlin in a large Gradle monorepo** | **graphify** | `lspq --daemon` works for Kotlin — fully verified on a small project — but against a real service in a large Gradle monorepo, `kotlin-language-server`'s `initialize` call timed out after the full 900s (15 min) budget with **zero** progress signal the whole time — confirmed live, not just slow like Java's jdtls (~15.5 min, completed). Treat Kotlin as currently broken at that scale, not merely expensive. |
| "What's the architecture of this service / god nodes" | **graphify** GRAPH_REPORT.md + communities | lspq is per-symbol, blind to overview |
| "What's impacted if I change X" (blast radius, BFS reverse) | **graphify** `affected` | lspq has no equivalent op |
| "What's around X" (neighborhood, depth-2 BFS) | **graphify** `query` | lspq gives single point answers |
| "Onboard to unfamiliar service quickly" | **graphify** first → lspq drill-down | graphify shows structure; lspq sharpens once you know what to look at |

Reach for `lspq` (not graphify) when:
- The question is **symbol-precise** ("exactly who calls X", "what's the type/signature of X", "find definition"). graphify matches by label so it false-positives on same-named symbols in different packages (demonstrated: three same-named constructors in one monorepo; lspq distinguished, graphify wouldn't).
- You need **type-aware** answers — overloads, hover, docstrings.
- The codebase is TS/Go/Python/Rust/Java/Kotlin (lspq covers all six natively, Java/Kotlin via `--daemon`; graphify is fallback, and currently the safer default for Kotlin in a large Gradle monorepo specifically — see above).

Both are **blind to runtime edges** (queue/HTTP/event between services). For those: grep + Read source + the services' config files.

## Discipline: when grep is OK vs not

Easy to lapse into grep because it's instant and lspq takes a few seconds — resist the lapse on **trace** tasks.

| Task | Tool | Why |
|---|---|---|
| **Trace** — "who calls this symbol", "where is X defined", "find impls", "propagation through layers" | **lspq** | Semantic resolution catches scope shadowing, overload resolution, cross-package symbols. grep matches strings — false positives on common names (`err`, `result`, `New`, `Repository`) and can't tell two same-named variables apart. |
| **Recon** — "what interfaces exist in this package", "list all `@PostMapping` routes", "find files containing pattern X", "scan unfamiliar layout" | grep | LSP doesn't have a "list all interfaces" or "find route literals" op. These are pattern hunts, not symbol queries. |
| Reading actual source around a hit | `Read` | lspq returns locations; you still need to see the code. Read after lspq locates. |

Rule of thumb: if the next step is "follow this symbol somewhere", start with `lspq`. If the next step is "find me anything matching this pattern", use `grep`.

## How to run

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/lspq.py <op> <file> [line] [col] [options]
```

`line`/`col` are **1-based** (the numbers shown in the editor / in `Read` output), same as the built-in LSP tool. Find a symbol's line/col first (e.g. from `Grep -n` or `documentSymbol`), then query it.

### Operations

| Op | Args | Returns |
|----|------|---------|
| `references` | file line col | every reference (incl. declaration), as `path:line:col` |
| `definition` | file line col | definition location(s) |
| `implementation` | file line col | implementors of an interface/abstract method |
| `hover` | file line col | type info / signature / docs |
| `documentSymbol` | file | hierarchical symbol outline of the file |
| `workspaceSymbol` | file `--query <name>` | symbols matching name across the project |

### Examples

```bash
# Who calls createOrder (defined at line 88, col 17 in order.service.ts)?
python3 ${CLAUDE_SKILL_DIR}/scripts/lspq.py references src/order.service.ts 88 17

# Where is the symbol under the cursor defined?
python3 ${CLAUDE_SKILL_DIR}/scripts/lspq.py definition internal/handler/http.go 42 20

# Outline a Python module's classes/functions
python3 ${CLAUDE_SKILL_DIR}/scripts/lspq.py documentSymbol app/services/router.py

# Find a symbol by name anywhere in the project (file just anchors lang/root detection)
python3 ${CLAUDE_SKILL_DIR}/scripts/lspq.py workspaceSymbol src/index.ts --query OrderService

# What implements this trait? (Rust)
python3 ${CLAUDE_SKILL_DIR}/scripts/lspq.py implementation src/ghostty/mod.rs 55 7

# What implements this interface? (Java, needs --daemon)
python3 ${CLAUDE_SKILL_DIR}/scripts/lspq.py implementation src/main/java/com/example/Greeter.java 4 13 --daemon

# Kotlin: implementation is unsupported by the server — use references on the supertype name instead
python3 ${CLAUDE_SKILL_DIR}/scripts/lspq.py references src/main/kotlin/com/example/Greeter.kt 3 12 --daemon
```

### Options

- `--lang ts|go|python|rust|java|kotlin` — override language detection (default: by file extension)
- `--root <dir>` — project root (default: auto-detected from tsconfig/package.json/go.mod/Cargo.toml/pom.xml/build.gradle/pyproject/etc.)
- `--timeout <sec>` / `--settle <sec>` — tune if a server is slow on cold start
- `--debug` — stream the server's stderr + outgoing frames (diagnosing a hang)
- `--daemon` — **Rust/Java/Kotlin only.** Reuse a warm server kept alive in a background process for this project root, instead of paying the full cold-start cost on every call. **Required** for Java and Kotlin (one-shot is refused outright — see below). See "Daemon mode" below.
- `--daemon-stop [--root <dir>]` — stop the daemon for a root, if one's running (needs `--lang` too if `--root` is given without a file, since a root can have separate daemons per language)
- `--daemon-idle <sec>` — daemon self-shutdown after this many idle seconds (default 1800)

### Daemon mode (Rust, Java, and Kotlin)

`rust-analyzer`, `jdtls`, and `kotlin-language-server` all have expensive cold-starts (see the quirks section below) — a one-shot call would re-pay full project import/indexing on *every single query*. `--daemon` amortizes that: the first call for a project root spawns the server in the background and waits for it to finish importing/indexing (same cost as one-shot would've been); every call after that, for that root, reuses the warm session over a Unix socket and comes back in well under a second.

For **Java and Kotlin, `--daemon` isn't optional** — project import is slow enough for both that one-shot mode is refused with an error telling you to add `--daemon`, rather than silently being unusably slow.

```bash
# First call: spawns the daemon, pays the import/index cost once
python3 ${CLAUDE_SKILL_DIR}/scripts/lspq.py hover src/app/actions.rs 2035 16 --daemon          # Rust
python3 ${CLAUDE_SKILL_DIR}/scripts/lspq.py hover src/main/java/com/example/Foo.java 4 16 --daemon   # Java
python3 ${CLAUDE_SKILL_DIR}/scripts/lspq.py hover src/main/kotlin/com/example/Foo.kt 8 10 --daemon   # Kotlin

# Every call after: same root, reuses the warm daemon (near-instant)
python3 ${CLAUDE_SKILL_DIR}/scripts/lspq.py references src/app/actions.rs 2035 16 --daemon

# Stop it when you're done (or just let it idle out)
python3 ${CLAUDE_SKILL_DIR}/scripts/lspq.py --daemon-stop --root /path/to/project --lang rust
```

Notes:
- Keyed by a hash of **project root AND language**, so different projects — or different languages at the *same* root — each get their own daemon under `~/.cache/lspq/daemons/` and never collide. Confirmed live this matters: a service that mixes `.java` and `.kt` sources under one root gets a Java daemon and a Kotlin daemon, which run independently and don't share a socket.
- Edited files are picked up automatically (mtime-checked per query; `didOpen`/`didChange` sent as needed) — no need to restart the daemon after editing, and this includes brand-new files created after the daemon started (verified for Java: adding a new interface file and querying it immediately, no restart, resolved correctly).
- Self-terminates after `--daemon-idle` seconds (default 30 min) with no queries. Also exits cleanly if the underlying server process dies (crash/OOM); the next `--daemon` call transparently respawns.
- A server that dies while starting is reported within seconds, with its exit code and what it said (for jdtls also the reason from the Eclipse log it points at). Read that reason before retrying: the same call fails the same way until its cause is fixed.
- Concurrent first-calls on a cold root are lock-serialized (`fcntl.flock` on a per-root+lang lock file) — only one server process gets spawned even if several queries race in at once. The lock is released as soon as the new daemon's **socket exists**, not once it's fully ready — confirmed live why that distinction matters: kotlin-language-server blocked its own `initialize` response for the full 900s budget with zero progress notifications against a large Gradle monorepo, and holding the lock for that whole window would've blocked every other client (including retries) from even attempting a fresh spawn once that daemon died from the timeout. The daemon now binds its socket **before** calling into the language server, specifically so other clients can see "busy" instead of "absent" from the very start.
- `--lang`/`--root` overrides still apply for the spawn; everything else about the query (ops, `--query`, position args) is identical to one-shot.
- ts/go/python don't support `--daemon` (already cheap cold-start; passing it is a no-op with a stderr note, falls back to one-shot).
- Java additionally gets a persistent per-project `-data` dir at `~/.cache/lspq/jdtls-data/<hash>` that survives daemon restarts (unlike the socket/pid/log files, which get cleaned up) — jdtls reuses its own on-disk project index from there, so even a "cold" respawn after a crash is faster than a true first-ever import. Kotlin has no equivalent (kotlin-language-server takes no `-data`-style flag).
- A daemon that's alive but still mid-import/indexing for a slow first query is reported as "daemon is running but didn't respond within Ns", never silently duplicated or mistaken for absent — confirmed against a real ~15-minute Java import (and against Kotlin's much longer one). Retry the query (or just wait longer); don't `--daemon-stop` and respawn, since `stop` queues behind the same in-flight work and won't answer any faster.

## Known quirks per server

- **tsserver `implementation` is unreliable in large TS projects.** It can return 0 even when classes clearly declare `implements MyInterface` — likely a lazy-load / structural-typing edge case. **Fallback: use `references` on the interface name** — every `implements MyInterface` shows up as a reference, plus all usage sites for bonus architectural context. If `implementation` returns 0 on a TS interface that should have impls, don't conclude "no impls"; retry with `references` (or grep `class.*implements <Name>` as last resort).
- **Pure-JS + CommonJS codebases (no tsconfig/jsconfig): `references` is INTRA-FILE only.** When a project is `.js` files using `require()` (legacy React apps, older Node services), tsserver has no project graph for the JS files and `references` returns only self-references in the same file — false-negative on every cross-file usage. **Always sanity-check JS results with grep**: `grep -rln <Symbol> --include='*.js'`. If the lspq count is suspiciously small (e.g. 3-4 hits, all in declaration's own file), assume cross-file refs were missed and switch to grep as primary tool for that codebase. Adding a minimal `jsconfig.json` at the project root can fix this, but don't make that change blindly.
- **gopls in a monorepo**: per-service Go version (from `.tool-versions` / `go.mod`) auto-resolved; vendor/modules.txt mismatch auto-bypassed via `GOFLAGS=-mod=mod` (set only when a `vendor/` dir exists; override with `LSPQ_GOFLAGS`, which wins over an exported `GOFLAGS`). If you see "no package metadata" anyway, check `go.mod` and that the service's pinned Go toolchain is installed under mise/asdf.
- **Cross-module Go via `replace` directive (shared libs in a monorepo):** point `--root <consumer-service>` (the module with the `replace` directive in its `go.mod`); gopls follows the replace and resolves references in **both** modules. Trying `--root <shared-lib-dir>` only sees within that lib. Bonus: gopls correctly distinguishes same-named functions across different packages (e.g. three same-named `NewSubscriber` functions, one in a shared lib and one in each of two services — gopls returns ONLY the real callers of the symbol you queried, not text matches; grep would lump all three).
- **TS cross-package references DON'T work** in an npm/yarn workspace (verified 2026-06-06 with a helper in a shared package used by three apps). The workspace symlinks its packages into `node_modules/@scope/*`, but tsserver treats `node_modules` as external deps and won't scan references there. Cross-package refs would need explicit tsconfig `references: [{path: "..."}]` or `paths` mapping at the root. Without those, for a TS cross-package trace, use grep.
- **Python cross-file references work via `--workspace` (auto-on for `references` op).** pyright is VS Code-first and only indexes files that have been `didOpen`'d — lspq walks the project (`<root>/**/*.py`) and pre-opens up to `--workspace-limit` files (default 500) before the query. Verified: a service class jumped from 1 (decl only) to 29 refs across src + tests. A stderr WARN is printed if the limit truncates the walk (raise `--workspace-limit` then). Disable with `--no-workspace` if you need to skip.
- **TS workspace pre-open does NOT work in a large app** (tested with 1414 files → tsserver overwhelmed, returned 0 refs — regression vs the 3-ref baseline). The fix is auto-off for TS. TS workspace-package cross-reference (a shared package → the apps that use it) stays grep territory; tsserver needs explicit `tsconfig.json references: [{path: "..."}]`.
- **pyright requires `<root>/.venv/bin/python`** for accurate types. Without venv, imports from 3rd-party packages won't resolve and references can miss results from those packages.
- **`workspaceSymbol` does not work on Python** (verified on pyright 1.1.410 and basedpyright 1.39.7). The server returns nothing whatever the query, also with every file opened first, and lspq prints a NOTE. An empty answer does not mean the symbol is missing. Use `grep` to search by name, `documentSymbol` to outline a file, or `references`/`definition`/`hover` once you have a position. Those all work on Python.
- **rust-analyzer is slower to become query-ready than the other three** (no persistent daemon here means every one-shot run re-does `cargo metadata` + crate-graph indexing + cache priming from scratch). lspq doesn't flat-sleep for it — it pumps `$/progress` and waits for the workspace's indexing/cache-priming phases to actually finish (whichever the server's version names them; verified against rust-analyzer 1.96.1's `cachePriming` token) before firing the query, capped at `--settle` (default 60s) as a safety ceiling. Expect low-single-digit-second warm runs and up to the ceiling on a cold/slow one; querying too early silently returns empty results instead of an error, so don't shorten `--settle` below what a first real run needed.
- **rust-analyzer resolves through `rustup`'s toolchain proxy when rustup manages it**, which reads `rust-toolchain.toml` relative to the *process's* cwd (not the LSP `rootUri`) — lspq sets the subprocess `cwd` to the detected project root to make that resolve correctly. If a project pins a toolchain that doesn't have the `rust-analyzer` component installed, you'll get a rustup error instead of LSP output; fix with `rustup component add rust-analyzer --toolchain <name>`.
- **Rust workspace-wide accuracy is automatic**, like gopls via `go.mod` — rust-analyzer resolves the whole crate graph from `Cargo.toml` itself, no `--workspace` pre-open needed or supported for `.rs`.
- **jdtls (Java) is daemon-only, and now verified end-to-end in a large Gradle monorepo**, not just a small Maven project. All 6 ops passed against a real Spring Boot service with shared-library dependencies: `documentSymbol`, `hover` (including full javadoc resolved out of `spring-boot-2.7.18.jar`), `references`, `definition`, `workspaceSymbol` (correctly cross-module into a shared library), and `implementation`. Cold `--daemon` spawn against it took **~15.5 minutes** — genuinely slow, not broken; every call after that against the warm daemon was sub-second. Treat the first `--daemon` call on any new service root in such a repo as a several-to-tens-of-minutes one-time cost.
- **`definition` returns 0 results for symbols defined in third-party JARs** (e.g. `SpringApplication.run` from `spring-boot-*.jar`) even though `hover` on the exact same position resolves fully — this is a jdtls/protocol limitation (JAR navigation needs a `jdt://` decompiled-source URI scheme lspq doesn't implement), not a bug. `definition` still works correctly for project-internal symbols; use `hover` for external-dependency symbols instead.
- **jdtls needs Java 25+ to run itself — independent of whatever (possibly much older) JDK the target project compiles against.** A version manager's ambient `$JAVA_HOME`, active because it's pinned for the *project's* toolchain (say, Java 21), is not new enough for jdtls and makes it fail outright rather than just run slowly — confirmed live on jdtls 1.64.0, whose wrapper still accepts 21 and then dies with `Unresolved requirement: Require-Bundle: org.eclipse.debug.core`. That reads like a broken install, and reinstalling does not help. lspq resolves a 25+ `JAVA_HOME` itself (ambient if already new enough, else the first qualifying install from mise, asdf, then Homebrew's `openjdk`); override via `$LSPQ_JAVA_HOME`, also to run an older jdtls on Java 21. The actual Gradle build evaluation (a *separate* Gradle Daemon process jdtls spawns) correctly keeps using whatever Java the project itself specifies — only jdtls's own runtime gets forced to 25+.
- **jdtls's `ServiceReady` status is NOT safe to trust by itself — confirmed live twice, at two different scales.** jdtls (1.60.0) fires `language/status type=ServiceReady` and THEN starts more progress phases (`Building` → `Searching...` → `Validate documents` → `Publish Diagnostics` on a small project; a multi-minute `Importing Gradle project(s)`/`Importing root project` phase in a large monorepo) — the same premature-exit trap `wait_for_indexing` had with rust-analyzer's inter-phase gaps. Two real bugs got caught here by directly observing jdtls's raw notification stream rather than trusting the heuristic on paper: (1) lspq requires a grace period of true silence after `ServiceReady` before trusting it, rather than returning the instant it fires; (2) that grace-period tracking only counted `$/progress` `begin`/`end` as "still active" — against the large monorepo, jdtls sent a `report` for the same import token with **no preceding `begin`**, so it was never marked active at all, and a plain multi-second gap *between two `report` lines of the same still-running import* read as "quiet" and returned early. A query sent right after then timed out waiting on a server that wasn't done. Fixed: `report` now also marks a token active, not just `begin`. `settle` (the readiness-wait ceiling) is 900s (15 min) for Java, raised from an initial 240s after that run needed nearly the full 15 minutes.
- **A daemon that's busy is not the same as a daemon that's absent — confirmed live as a real, impactful bug, not a theoretical one.** The client used to treat "connected but no response within the probe timeout" the same as "nothing listening," so a quick status probe against a daemon still deep in a slow Java import looked like "no daemon" and triggered a *second* spawn — happened for real: three separate jdtls processes ended up pointed at the same `-data` workspace dir simultaneously. Fixed on both sides: the client (`try_daemon_request`) now distinguishes "nothing listening" (safe to spawn) from "listening but slow to answer" (must NOT spawn a duplicate — wait on the existing one instead, surfacing a clear "daemon is running but didn't respond within Ns" error if it never does); and the server (`run_daemon_serve`) refuses to start at all if a live process already owns the pid file for that root, so even a client-side regression can't clobber a running daemon's socket out from under it. If you see "daemon is running but busy" for Java, that's expected the first time a heavy import is genuinely in flight — retry, don't `--daemon-stop` and re-spawn (stop itself queues behind the same in-flight query and won't jump the line either).
- **kotlin-language-server is daemon-only, fully verified on a small Gradle project (all 6 ops), but confirmed BROKEN (not just slow) in a large Gradle monorepo.** On the small project: documentSymbol, hover, references, definition, and workspaceSymbol all passed cleanly — including catching a real project-created-then-queried case with no daemon restart needed. Against a real service there, its `initialize` call blocked with **zero** progress notifications the entire time — no `$/progress`, no `language/status`, nothing observable via `--debug` — and never returned even after the full raised 900s (15 min) budget, versus jdtls completing the same kind of project in ~15.5 min with visible progress throughout. Along the way it spawned 7+ separate Gradle daemon processes (different gradle versions) with CPU activity that trailed off to near-zero well before the timeout, consistent with a genuine stall rather than merely being slow. Root cause unconfirmed (kotlin-language-server 1.3.13's own Gradle Tooling API integration choking on a multi-module build this large is the leading hypothesis, but unverified) — **use graphify for Kotlin at that scale**, not `lspq --daemon`, until this is investigated further (try a newer kotlin-language-server release, or scoping `--root` to a single module if that's even possible when the modules share one `settings.gradle`).
- **kotlin-language-server's `initialize` blocking with zero progress signal is itself a real gap in observability**, distinct from jdtls (which always answers `initialize` fast and does its slow work asynchronously afterward with visible progress). There is currently no way to tell "still working, be patient" apart from "hung" for Kotlin other than checking OS-level CPU activity on the underlying java process and any Gradle daemon children it spawns (`ps -o pid,%cpu,time -p <pid>` sampled a few seconds apart) — a flatlined CPU trend sustained for several minutes is the practical signal that it's stuck, not just slow.
- **kotlin-language-server does not implement `textDocument/implementation` — a hard protocol limitation, not flakiness.** It throws `UnsupportedOperationException` from the lsp4j base class (confirmed live) rather than returning an empty/unreliable result the way tsserver sometimes does. lspq catches this specifically for `lang=kotlin` and prints a clean `0 implementation(s):` plus a NOTE instead of the raw Java stack trace. **Fallback: `references` on the supertype/interface NAME** (e.g. `Greeter` in `class Foo : Greeter`), not the method — querying `references` on the interface *method* itself did not surface Kotlin's `override fun` relationship in testing, only the type-level `: Greeter` usage did.
- **`workspace/symbol` results can come back with no `range` at all** — confirmed live specifically against kotlin-language-server, which always returns the lean LSP 3.17 `WorkspaceSymbol` form (`location: {uri}` only, no position). lspq used to fabricate a `0:1` position in this case, which looked like a real (wrong) answer rather than "not provided" — it now prints `path:? (no range returned by server)` instead. The file and symbol name are still correct; use `documentSymbol` on that file to get a real line number if you need one.
- **kotlin-language-server runs on Java 21+, same fix and same reasoning as jdtls** (see the jdtls Java-25 bullet) — reuses the same `jdtls_java_home()` resolution in `build_env()`, since its own wrapper script has the identical "defaults to a modern JDK, but only if `$JAVA_HOME` isn't already set to something older" footgun.

- **One-shot**: each call re-inits the server. ts/go/python have cheap cold-start (a few seconds). Rust does not — see the rust-analyzer bullet above. For many queries in a row, expect that per-call cost every time. No daemon by default — Rust has an opt-in one via `--daemon` (see "Daemon mode" above) for exactly this case.
- **Python**: the script auto-points pyright at `<root>/.venv/bin/python`; analysis runs in workspace mode with `include` narrowed to the root's source dirs (so pyright doesn't crawl `.venv`/`node_modules`). If a project's venv lives elsewhere, results may be limited.
- **Cross-file accuracy varies by server**: gopls and rust-analyzer workspace-scan on their own (via `go.mod` / `Cargo.toml`); pyright needs the workspace pre-open (auto for `references`); tsserver follows imports from opened files only. Huge projects = slower init.
- **Binary resolution is portable**: `$LSPQ_<EXE>` env override → `PATH` (skipping version-manager shims) → newest install under mise/asdf. To force a specific server: `export LSPQ_GOPLS=/path/to/gopls` (also `LSPQ_TYPESCRIPT_LANGUAGE_SERVER`, `LSPQ_PYRIGHT_LANGSERVER`, `LSPQ_NODE`, `LSPQ_RUST_ANALYZER`, `LSPQ_JDTLS`, `LSPQ_KOTLIN_LANGUAGE_SERVER`, `LSPQ_JAVA_HOME` for the JDK jdtls/kotlin-language-server run under).
- **Java and Kotlin are both supported, both via `--daemon` only** — see the jdtls and kotlin-language-server quirks bullets above.

## If a query times out

1. Re-run with `--debug` to see the server's stderr.
2. Confirm the server binary resolves: it's printed implicitly via the `lspq: lang=… root=…` stderr line; a wrong `root=` is the usual cause — pass `--root` explicitly.
3. For Python, check the project actually has `.venv/bin/python`.
4. For Rust, check the pinned toolchain (`rust-toolchain.toml`) actually has the `rust-analyzer` component: `rustup component add rust-analyzer --toolchain <name>`. If it hangs specifically during the `Fetching`/`cargo metadata` progress phase (visible with `--debug`), that's networking, not lspq — check firewall/proxy blocking cargo's registry access.
5. For Java, confirm `jdtls` resolves (`which jdtls` / `$LSPQ_JDTLS`). One-shot is refused by design — always add `--daemon`. `$JAVA_HOME`/PATH don't need manual fixing for jdtls itself anymore (lspq forces a 25+ JDK regardless of the ambient/project-pinned one); if it still fails to start, check that a JDK 25+ is installed and `$LSPQ_JAVA_HOME` isn't pointing at something <25. If a cold `--daemon` spawn takes a long time, that's expected on a real multi-module gradle project — verified up to ~15.5 minutes on a real service — check progress with `--debug` (`language/status`/`$/progress` lines); a "daemon is running but didn't respond within Ns" error means it's alive and still working, not gone, so just retry rather than `--daemon-stop`.
6. For Kotlin, same binary/JAVA_HOME checks as Java (`which kotlin-language-server`, `$LSPQ_KOTLIN_LANGUAGE_SERVER`). `--debug` will show **nothing at all** while `initialize` is in flight — no progress notifications, unlike jdtls — so a long silent wait isn't itself a sign of a hang; check `ps` for CPU activity on the underlying java process (and any `org.gradle.launcher.daemon.bootstrap.GradleDaemon` children it spawns) to see if it's still working. That said: on a real service in a large Gradle monorepo, `initialize` ran the full 900s (15 min) budget and still timed out, with CPU activity trailing off to near-zero well before the end — so at that scale, don't assume it'll eventually succeed with more patience; use graphify for Kotlin there instead (see the quirks bullets above).

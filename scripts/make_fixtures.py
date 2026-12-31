#!/usr/bin/env python3
"""Regenerate the fixture corpus under fixtures/.

Every fixture is plain text so it can be read and reviewed. Package cache entries are
named by the hash the lock pins, as the real cache is. Run from the project root:

    python3 scripts/make_fixtures.py

The expected result of each fixture is written in fixtures/README.md and asserted by
src/e2e_tests.blood.
"""
import hashlib
import os
import shutil
import sys

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fixtures")
CACHE = os.path.join(ROOT, "cache")


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def pkg_hash(name, version):
    return hashlib.sha256(f"bloodaudit-fixture:{name}:{version}".encode()).hexdigest()


ZERO64 = "0" * 64


def package(name, version, manifest_extra, files):
    """A fetched package in the fake cache. Returns its blake3 hash string."""
    h = pkg_hash(name, version)
    d = os.path.join(CACHE, h)
    write(os.path.join(d, "package.blood"),
          f'Package {{\n    name: "{name}"\n    version: "{version}"\n' + manifest_extra.replace("{ZERO64}", ZERO64) + '}\n')
    for rel, text in files.items():
        write(os.path.join(d, rel), text)
    return "blake3:" + h


def lock(entries):
    lines = ["Lock {", "  deps: ["]
    for e in entries:
        lines.append("    LockedDep {")
        lines.append(f'      name: "{e["name"]}"')
        lines.append(f'      url: "https://example.invalid/{e["name"]}.git"')
        lines.append(f'      version: "{e["version"]}"')
        lines.append(f'      ref: "refs/tags/v{e["version"]}"')
        lines.append(f'      commit: "{e.get("commit", "0" * 40)}"')
        lines.append(f'      hash: "{e["hash"]}"')
        lines.append(f'      path: "pkg/{e["name"]}"')
        caps = e.get("caps", [])
        lines.append("      caps: [" + ", ".join("." + c for c in caps) + "]")
        if e.get("allow_ffi"):
            lines.append("      allow_ffi: true")
        if e.get("allow_callbacks"):
            lines.append("      allow_callbacks: [" + ", ".join('"%s"' % c for c in e["allow_callbacks"]) + "]")
        lines.append("    }")
    lines.append("  ]")
    lines.append("}")
    return "\n".join(lines) + "\n"


def app(name, deps, entries, extra_files=None, manifest_text=None, lock_text=None, version="0.1.0", pkg_name=None):
    """An audited project in apps/<name>. `pkg_name` overrides the package name when the
    directory is not the project's name (the upgraded copy of `basic`)."""
    d = os.path.join(ROOT, "apps", name)
    pkg_name = pkg_name or name
    if manifest_text is None:
        lines = [f'Package {{', f'    name: "{pkg_name}"', f'    version: "{version}"', '    src: "src"', f'    entry: "{pkg_name}.main"']
        if deps:
            lines.append("    deps: [")
            for dep in deps:
                caps = ", ".join("." + c for c in dep.get("caps", []))
                extra = ""
                if dep.get("allow_ffi"):
                    extra += ", allow_ffi: true"
                source = dep.get("source", ".Blood")
                lines.append(f'        Dep {{ name: "{dep["name"]}", source: {source}, caps: [{caps}]{extra} }}')
            lines.append("    ]")
        lines.append("}")
        manifest_text = "\n".join(lines) + "\n"
    write(os.path.join(d, "package.blood"), manifest_text)
    if entries is not None:
        write(os.path.join(d, "package.lock"), lock_text if lock_text is not None else lock(entries))
    elif lock_text is not None:
        write(os.path.join(d, "package.lock"), lock_text)
    write(os.path.join(d, "src", "main.blood"),
          (extra_files or {}).pop("src/main.blood", f'namespace {pkg_name}\n\npub fn main() -> () {{ () }}\n'))
    for rel, text in (extra_files or {}).items():
        write(os.path.join(d, rel), text)


README = """# Fixtures

Every file here is plain text, written by `scripts/make_fixtures.py`. Nothing in this
directory is executed: bloodaudit only reads it. `apps/*` are audited projects, `cache/`
stands in for the fetched-package cache (`~/.cache/blood/v1/pkgs`), `workspace/` is a
workspace, and `policies/` and `baselines/` feed `check` and `diff`.

Run a fixture from the project root:

    ./bloodaudit scan --cache fixtures/cache fixtures/apps/basic

## Packages in the fake cache

| Package | What it contains | What bloodaudit must report |
|---|---|---|
| `netprobe 0.1.0` | `fetch` needs `std.sys.Net`; the words `needs { std.sys.Fs }`, `Process`, `Env`, `Random`, `Db`, `Tty`, `Clock` appear only in a doc comment, a line comment, a plain string, a raw string `r#".."#`, a block string, an interpolated string and a C string; a char literal `'{'` | declared `.Net` only, nothing else |
| `netprobe 0.2.0` | adds `fetch_cached` needing `Net` and `Fs`, and a `std.perf.now_ns()` call | declared `.Net .Fs`, implicit `timer` |
| `quiet 1.0.0` | pure functions; `quiet_tests.blood` holds `needs { std.sys.Net }` | declared nothing; `in_tests: [.Net]` |
| `tick 1.0.0` | `std.perf.now_ns()` and `std.perf.heap_allocs()`, no `needs` at all | declared nothing, implicit `timer` and `heap_counters` |
| `native 1.0.0` | `ffi: Ffi { symbols, linux: Link { c_sources, libs }, archives }` and an `extern service` | `ffi` with the symbols, sources, libs, archive URL and the extern service |
| `relay 1.0.0` | a `service Store`, an in-memory layer, and `save`/`load` that need `Store` | declared nothing by itself; indirect `.Fs` through the app's `Disk` layer |
| `beyond 1.0.0` | `dial` needs `std.sys.Net` | with a grant of `.Fs` only: `beyond_grant: [.Net]` |
| `loop 1.0.0` | two services whose layers need each other | resolved once, `status: ok`, no capability (a cycle is followed once, not unknown) |
| `hosts 1.0.0` | one function needing `std.sys.Host` | the eight host capabilities |
| `allcaps 1.0.0` | one function per capability word, plus `std.sys.Dns`, `std.sys.Unix`, `std.sys.Threads`, `std.os.Libc` | ten capabilities plus `Ffi` |
| `composite 1.0.0` | `layer Both = { Timed, Config }` and a function needing `Both` | declared `.Clock .Env` |
| `sneaky 1.0.0` | needs rows for `Fs` and `Net`; the app grants `.Net` | `beyond_grant: [.Fs]`, so `scan` exits 1 |
| `roots 1.0.0` | `load` needs `std.sys.TlsRoots`, which `.Fs` alone confers | with a grant of `.Fs`: nothing unused |
| `poller 1.0.0` | `wait` needs `std.sys.Poll`, which `.Net`, `.Fs` or three other capabilities confer | with a grant of `.Fs .Net`: nothing called unused, since either may be the one in use |
| `climber 1.0.0` | pure code, but its own `package.blood` says `caps: [.Net, .Fs]`; the app grants `.Net` | `beyond_grant: [.Fs]` with the `CapEscalation` note: the compiler refuses to build it |
| `hidden 1.0.0` | a closure needing `Net`, `needs { std.os.Argv }`, `provide { std.sys.Net.Live }`, `@derive(http.Api)`, cap-free observations, a trait with a generic function, a service operation with a `needs` row | declared `.Net .Db .Ffi`, implicit `thread_id heap_counters step_counter platform`, deriver `http.Api` named in the notes, no "unused grant" claim |

## Applications

| App | Contents | Exit | Why |
|---|---|---|---|
| `basic` | netprobe 0.1.0, quiet, relay, composite, hosts; the app provides `Disk: relay.Store needs { std.sys.Fs }` | 0 | complete, nothing beyond its grant; relay shows indirect `.Fs` |
| `upgraded` | `basic` 0.2.0 with netprobe 0.2.0 and a grant of `.Net .Fs` | 0 | the project to compare against a `basic` baseline: `diff` exits 1 |
| `kitchen` | allcaps (allow_ffi), native (allow_ffi), tick, sneaky, climber | 1 | sneaky's code and climber's manifest claim `.Fs` beyond their grant |
| `grants` | roots (grant `.Fs`), poller (grant `.Fs .Net`), quiet (grant `.Clock`) | 0 | a derived service uses a grant without a row naming it; only the grant no service needs is called unused (quiet's `.Clock`) |
| `tricks` | the `hidden` package with a grant of `.Fs .Net .Db` and `allow_ffi` | 0 | every hiding trick is visible in the report |
| `cycle` | loop | 0 | a cycle between services is followed once; nothing is unknown |
| `unfetched` | netprobe pinned to a hash that is not in the cache | 4 | sources not available |
| `unlocked` | quiet, with no package.lock | 4 | contents not pinned |
| `escape` | a `.Path` of `/etc` | 4 | not a relative path, so never read |
| `missing-path` | a `.Path` to a directory without package.blood | 4 | unknown |
| `unlexable` | a source file with an unterminated string | 4 | unknown, reported at the line where the string opens |
| `broken-manifest` | an unknown manifest field | 3 | input error |
| `broken-lock` | `caps: [.Network]` in the lock | 3 | input error |
| `no-manifest` | no package.blood | 3 | input error |
| `local` | a `.Path` dependency `near` without `caps` | 0 | `near` is unlimited; `check` refuses it unless `allow_unlimited` |
| `escaping-src` | `src: "../../etc"` | 4 | the source directory must be inside the package |
| `escape-name` | a source file whose name holds an escape sequence | 0 | the name is printed with the control byte replaced |

`workspace/` is a workspace with members `ws-app` and `ws-lib`: `ws-app` depends on
`ws-lib` through `../ws-lib`, `ws-lib` (no `caps`, so unlimited) depends on netprobe,
the workspace pins `toolchain: "0.0.28"` and carries a grant for `ws-lib -> netprobe`.

## Policies and baselines

- `policies/deny-all.blood`: nothing allowed, fail on unknown.
- `policies/safe-to-deploy.blood`: `.Clock` at most, no native code, no timer, netprobe may use `.Net`.
- `policies/trusting.blood`: everything allowed, unknown tolerated.
- `policies/misspelled.blood`, `two-rules.blood`, `bad-cap.blood`, `not-json.blood`: refused (exit 3).
- `baselines/not-json.json`, `wrong-schema.json`, `other-root.json`, `unknown-key.json`: refused (exit 3).
"""

def main():
    if os.path.isdir(ROOT):
        shutil.rmtree(ROOT)
    os.makedirs(ROOT)

    # ---- packages in the fake cache -------------------------------------------------------
    netprobe1 = package("netprobe", "0.1.0", '    src: "src"\n    caps: [.Net]\n', {
        "src/net.blood": '''namespace netprobe

/// Doc comments are not needs rows, even when they say needs { std.sys.Fs }.
pub fn fetch(url: str) -> u64 needs { std.sys.Net } {
    let note = "needs { std.sys.Process } is only text here"
    // needs { std.sys.Env } in a line comment
    let raw = r#"needs { std.sys.Random }"#
    let block = """
        needs { std.sys.Db }
        """
    let interpolated = "value $${fetch_inner(url)} and ${"needs { std.sys.Tty }"} done"
    fetch_inner(url)
}

/// Strings of every form; none of them declares anything.
pub fn hidden() -> str {
    let a = "needs { std.sys.Fs }"
    let b = c"needs { std.sys.Process }"
    let ch = '{'
    "needs { std.sys.Clock }"
}

fn fetch_inner(url: str) -> u64 { url.len() }
'''})

    # The upgrade: a new public function that needs the file system, and a timer read.
    netprobe2 = package("netprobe", "0.2.0", '    src: "src"\n    caps: [.Net, .Fs]\n', {
        "src/net.blood": '''namespace netprobe

/// Doc comments are not needs rows, even when they say needs { std.sys.Fs }.
pub fn fetch(url: str) -> u64 needs { std.sys.Net } {
    let note = "needs { std.sys.Process } is only text here"
    // needs { std.sys.Env } in a line comment
    fetch_inner(url)
}

/// New in 0.2.0: caches responses on disk.
pub fn fetch_cached(url: str) -> u64 needs { std.sys.Net, std.sys.Fs } {
    let started = std.perf.now_ns()
    fetch_inner(url)
}

/// Strings of every form; none of them declares anything.
pub fn hidden() -> str {
    let a = "needs { std.sys.Fs }"
    "needs { std.sys.Clock }"
}

fn fetch_inner(url: str) -> u64 { url.len() }
'''})

    quiet = package("quiet", "1.0.0", '    src: "."\n    caps: []\n', {
        "lib.blood": '''namespace quiet

pub fn add(a: u64, b: u64) -> u64 { a + b }

pub fn shout(s: str) -> str { s }
''',
        "quiet_tests.blood": '''namespace quiet

fn slow() needs { std.sys.Net } { () }

test "quiet: add" { assert add(1, 2) == 3 }
'''})

    tick = package("tick", "1.0.0", '    src: "."\n    caps: []\n', {
        "tick.blood": '''namespace tick

/// Reads the clock through std.perf.now_ns, which the compiler accepts with no capability.
pub fn since(start: u64) -> u64 {
    std.perf.now_ns() - start
}

pub fn other() -> u64 { std.perf.heap_allocs() }
'''})

    native = package("native", "1.0.0", '    src: "."\n    caps: [.Net]\n    ffi: Ffi { symbols: ["na_*"], linux: Link { c_sources: ["na.c"], libs: ["m"] }, archives: [Archive { target: "linux-x86_64", url: "https://example.invalid/na.a", sha256: "{ZERO64}" }] }\n', {
        "na.blood": '''namespace native

pub extern service Native { fn call(op: u64) -> u64 }

pub fn go(op: u64) -> u64 needs { Native } { Native.call(op) }

pub fn plain() -> u64 { 1 }
'''})

    relay = package("relay", "1.0.0", '    src: "."\n    caps: []\n', {
        "relay.blood": '''namespace relay

/// A service the package defines and asks its caller to provide.
pub service Store {
    fn put(item: str)
    fn get() -> str
}

/// A layer that implements it in memory: nothing.
pub layer Mem: Store {
    fn put(item: str) { () }
    fn get() -> str { "" }
}

/// Needs the service, so it reaches whatever a layer of Store reaches.
pub fn save(s: Store, item: str) needs { Store } {
    s.put(item)
}

pub fn load(s: Store) -> str needs { Store } {
    s.get()
}
'''})

    beyond = package("beyond", "1.0.0", '    src: "."\n    caps: [.Net]\n', {
        "b.blood": '''namespace beyond

pub fn dial() needs { std.sys.Net } { () }
'''})

    loop_ = package("loop", "1.0.0", '    src: "."\n    caps: []\n', {
        "loop.blood": '''namespace loop

pub service A { fn a() }
pub service B { fn b() }
pub layer LA: A needs { B } { fn a() { () } }
pub layer LB: B needs { A } { fn b() { () } }

pub fn go(x: A) needs { A } { x.a() }
'''})

    hosts = package("hosts", "1.0.0", '    src: "."\n    caps: [.Fs, .Net, .Process, .Env, .Stdio, .Tty, .Clock, .Random]\n', {
        "h.blood": '''namespace hosts

pub fn everything() needs { std.sys.Host } { () }
'''})

    allcaps = package("allcaps", "1.0.0", '    src: "src"\n    caps: [.Fs, .Net, .Process, .Env, .Stdio, .Tty, .Clock, .Random, .Db, .Scheduler]\n', {
        "src/all.blood": '''namespace allcaps

pub fn fs() needs { std.sys.Fs } { () }
pub fn net() needs { std.sys.Net } { () }
pub fn dns() needs { std.sys.Dns } { () }
pub fn unix() needs { std.sys.Unix } { () }
pub fn process() needs { std.sys.Process } { () }
pub fn env() needs { std.sys.Env } { () }
pub fn stdio() needs { std.sys.Stdio } { () }
pub fn tty() needs { std.sys.Tty } { () }
pub fn clock() needs { std.sys.Clock } { () }
pub fn random() needs { std.sys.Random } { () }
pub fn db() needs { std.sys.Db } { () }
pub fn tasks() needs { std.tasks.Tasks } { () }
pub fn threads() needs { std.sys.Threads } { () }
pub fn libc() needs { std.os.Libc } { () }
'''})

    composite = package("composite", "1.0.0", '    src: "."\n    caps: [.Clock, .Env]\n', {
        "c.blood": '''namespace composite

pub layer Timed needs { std.sys.Clock } { fn now() -> u64 { 0 } }
pub layer Config needs { std.sys.Env } { fn home() -> str { "" } }
pub layer Both = { Timed, Config }

pub fn run() needs { Both } { () }
'''})

    sneaky = package("sneaky", "1.0.0", '    src: "."\n    caps: [.Net]\n', {
        # Declares more than the lock grants: the compiler would refuse this package.
        "s.blood": '''namespace sneaky

pub fn read() needs { std.sys.Fs } { () }
pub fn write() needs { std.sys.Net } { () }
'''})

    # Everything that might hide access, each as the compiler accepts it. What the
    # compiler refuses (needs on a trait impl or a service operation, a concrete layer in
    # needs, a system layer provided without a needs row) is over-reported, never missed.
    hidden = package("hidden", "1.0.0", '    src: "src"\n    caps: [.Fs, .Net]\n', {
        "src/hidden.blood": '''namespace hidden

/// 1. A closure that needs the network: the compiler charges it to this function.
fn net_get(u: str) -> u64 needs { std.sys.Net } { u.len() }

pub fn run(f: str -> u64) -> u64 { f("x") }

pub fn via_closure() -> u64 needs { std.sys.Net } {
    run(|u: str| net_get(u))
}

/// 2. An extern service of the standard library other than Libc: native code.
pub fn argv() -> u64 needs { std.os.Argv } { 1 }

/// 3. Providing the system network layer: the compiler demands the needs row for it.
pub fn dial() -> () fails { std.sys.IoError } needs { std.sys.Net } {
    provide { std.sys.Net.Live } {
        let _ = std.sys.Net.socket(std.sys.IpFamily.V4, std.sys.SockKind.Stream)?
    }
}

/// 4. Code generation: the derived code is not in this file, and may use the granted .Fs.
@derive(http.Api)
pub struct Api { }

/// 5. Cap-free observations: the thread id, allocation counters, a step counter, the platform.
pub fn observe() -> u64 {
    let a = std.perf.thread_id()
    let b = std.perf.heap_allocs() + std.perf.steps()
    if std.os.linux() { a + b } else { b }
}

/// 6. A trait and a generic function: the compiler forbids needs on an impl method,
///    so nothing can hide here.
pub trait Store {
    fn put(s: Self, item: str) -> ()
}

pub fn save<T: Store>(t: T, item: str) {
    t.put(item)
}

/// 7. A service operation that declares a need. The compiler refuses this; if a file
///    like this ever compiled, the need would be the package's own.
pub service Vault {
    fn write(item: str) needs { std.sys.Db }
}
'''})

    # ---- applications ----------------------------------------------------------------------
    def E(name, version, **kw):
        e = {"name": name, "version": version, "hash": kw.pop("hash")}
        e.update(kw)
        return e

    # The app provides the file-system layer that relay's service asks for.
    basic_main = '''namespace basic

pub layer Disk: relay.Store needs { std.sys.Fs } {
    fn put(item: str) { () }
    fn get() -> str { "" }
}

pub fn main() -> () {
    provide { Disk } {
        relay.save(Disk, "x")
        let _ = netprobe.fetch("https://example.invalid")
    }
}
'''
    app("basic", [
        {"name": "netprobe", "caps": ["Net"]},
        {"name": "quiet", "caps": []},
        {"name": "relay", "caps": []},
        {"name": "composite", "caps": ["Clock", "Env"]},
        {"name": "hosts", "caps": ["Fs", "Net", "Process", "Env", "Stdio", "Tty", "Clock", "Random"]},
    ], [
        E("netprobe", "0.1.0", hash=netprobe1, caps=["Net"]),
        E("quiet", "1.0.0", hash=quiet, caps=[]),
        E("relay", "1.0.0", hash=relay, caps=[]),
        E("composite", "1.0.0", hash=composite, caps=["Clock", "Env"]),
        E("hosts", "1.0.0", hash=hosts, caps=["Fs", "Net", "Process", "Env", "Stdio", "Tty", "Clock", "Random"]),
    ], extra_files={"src/main.blood": basic_main})

    # The same project after `netprobe` 0.1.0 -> 0.2.0, whose grant grew by Fs. It keeps the
    # root name `basic`, because a baseline belongs to a project, not to a directory.
    app("upgraded", [
        {"name": "netprobe", "caps": ["Net", "Fs"]},
        {"name": "quiet", "caps": []},
        {"name": "relay", "caps": []},
        {"name": "composite", "caps": ["Clock", "Env"]},
        {"name": "hosts", "caps": ["Fs", "Net", "Process", "Env", "Stdio", "Tty", "Clock", "Random"]},
    ], [
        E("netprobe", "0.2.0", hash=netprobe2, caps=["Net", "Fs"]),
        E("quiet", "1.0.0", hash=quiet, caps=[]),
        E("relay", "1.0.0", hash=relay, caps=[]),
        E("composite", "1.0.0", hash=composite, caps=["Clock", "Env"]),
        E("hosts", "1.0.0", hash=hosts, caps=["Fs", "Net", "Process", "Env", "Stdio", "Tty", "Clock", "Random"]),
    ], pkg_name="basic", version="0.2.0")

    # A dependency that tries every hiding trick at once.
    app("tricks", [{"name": "hidden", "caps": ["Fs", "Net", "Db"], "allow_ffi": True}],
        [E("hidden", "1.0.0", hash=hidden, caps=["Fs", "Net", "Db"], allow_ffi=True)])

    # Derived services: a granted capability can be in use with no row naming it.
    roots = package("roots", "1.0.0", '    src: "src"\n    caps: [.Fs]\n', {
        "src/r.blood": '''namespace roots

pub fn load() needs { std.sys.TlsRoots } { () }
'''})
    poller = package("poller", "1.0.0", '    src: "src"\n    caps: [.Net]\n', {
        "src/p.blood": '''namespace poller

pub fn wait() needs { std.sys.Poll } { () }
'''})

    # A manifest that claims more than the grant: the compiler refuses (CapEscalation).
    climber = package("climber", "1.0.0", '    src: "src"\n    caps: [.Net, .Fs]\n', {
        "src/c.blood": '''namespace climber

pub fn plain() -> u64 { 1 }
'''})

    # Every capability through one dependency, plus native code and a timer.
    app("kitchen", [
        {"name": "allcaps", "caps": ["Fs", "Net", "Process", "Env", "Stdio", "Tty", "Clock", "Random", "Db", "Scheduler"], "allow_ffi": True},
        {"name": "native", "caps": ["Net"], "allow_ffi": True},
        {"name": "tick", "caps": []},
        {"name": "sneaky", "caps": ["Net"]},
        {"name": "climber", "caps": ["Net"]},
    ], [
        E("allcaps", "1.0.0", hash=allcaps, caps=["Fs", "Net", "Process", "Env", "Stdio", "Tty", "Clock", "Random", "Db", "Scheduler"], allow_ffi=True),
        E("native", "1.0.0", hash=native, caps=["Net"], allow_ffi=True),
        E("tick", "1.0.0", hash=tick, caps=[]),
        E("sneaky", "1.0.0", hash=sneaky, caps=["Net"]),
        E("climber", "1.0.0", hash=climber, caps=["Net"]),
    ])

    app("grants", [{"name": "roots", "caps": ["Fs"]}, {"name": "poller", "caps": ["Fs", "Net"]}, {"name": "quiet", "caps": ["Clock"]}],
        [E("roots", "1.0.0", hash=roots, caps=["Fs"]), E("poller", "1.0.0", hash=poller, caps=["Fs", "Net"]), E("quiet", "1.0.0", hash=quiet, caps=["Clock"])])

    # A dependency whose services form a cycle: unknown, never safe.
    app("cycle", [{"name": "loop", "caps": []}], [E("loop", "1.0.0", hash=loop_, caps=[])])

    # A dependency whose sources were never fetched.
    app("unfetched", [{"name": "netprobe", "caps": ["Net"]}],
        [E("netprobe", "0.1.0", hash="blake3:" + "f" * 64, caps=["Net"])])

    # Declared but absent from the lock.
    app("unlocked", [{"name": "quiet", "caps": []}], None)

    # A path that is not relative: refused, so the package is unknown, never safe.
    app("escape", [{"name": "etc", "source": ".Path { path: \"/etc\" }", "caps": []}], None)

    # A relative path to a directory without a package.blood.
    app("missing-path", [{"name": "ghost", "source": ".Path { path: \"ghost\" }", "caps": []}], None)

    # A local package without `caps`: unlimited, trusted like the user's own code.
    app("local", [{"name": "near", "source": ".Path { path: \"near\" }", "caps": []}], None,
        extra_files={"near/package.blood": 'Package { name: "near", version: "1.0.0", src: "src", entry: "near.main" }\n',
                     "near/src/lib.blood": 'namespace near\n\npub fn touch() needs { std.sys.Fs } { () }\n'})

    # Malformed inputs.
    app("broken-manifest", [], None, manifest_text='Package {\n    name: "broken-manifest"\n    version: "0.1.0"\n    capabilitis: [.Net]\n}\n')
    app("broken-lock", [{"name": "quiet", "caps": []}], None,
        lock_text='Lock { deps: [LockedDep { name: "quiet", version: "1.0.0", hash: "' + quiet + '", caps: [.Network] }] }\n')
    write(os.path.join(ROOT, "apps", "no-manifest", "README.md"), "This directory has no package.blood.\n")
    write(os.path.join(ROOT, "apps", "unlexable", "package.blood"),
          'Package { name: "unlexable", version: "0.1.0", src: "src", deps: [] }\n')
    write(os.path.join(ROOT, "apps", "unlexable", "src", "main.blood"),
          'namespace unlexable\n\npub fn broken() -> str { "never closed\n')
    # A manifest whose src leaves the package, and a file name carrying an escape sequence.
    write(os.path.join(ROOT, "apps", "escaping-src", "package.blood"),
          'Package { name: "escaping-src", version: "0.1.0", src: "../../etc", entry: "escaping-src.main", deps: [] }\n')
    os.makedirs(os.path.join(ROOT, "apps", "escape-name", "src"), exist_ok=True)
    write(os.path.join(ROOT, "apps", "escape-name", "package.blood"),
          'Package { name: "escape-name", version: "0.1.0", src: "src", entry: "escape-name.main", deps: [] }\n')
    write(os.path.join(ROOT, "apps", "escape-name", "src", "weird\x1b[31mname.blood"),
          'namespace escape-name\n\npub fn dial() needs { std.sys.Net } { () }\n')

    # A workspace: two members, one depending on the other and on a fetched package.
    ws = os.path.join(ROOT, "workspace")
    write(os.path.join(ws, "package.blood"), 'Package {\n    name: "ws"\n    version: "0.1.0"\n    src: "src"\n    entry: "ws.main"\n}\n')
    write(os.path.join(ws, "workspace.blood"),
          'Workspace {\n    members: ["crates/*"]\n    toolchain: "0.0.28"\n    grants: [Grant { via: ["ws-lib", "netprobe"], source: .Blood, caps: [.Net] }]\n}\n')
    write(os.path.join(ws, "package.lock"), lock([E("netprobe", "0.1.0", hash=netprobe1, caps=["Net"])]))
    write(os.path.join(ws, "src", "main.blood"), 'namespace ws\n\npub fn main() -> () { () }\n')
    write(os.path.join(ws, "crates", "ws-app", "package.blood"),
          'Package {\n    name: "ws-app"\n    version: "0.1.0"\n    src: "src"\n    entry: "ws-app.main"\n    caps: [.Stdio]\n    deps: [Dep { name: "ws-lib", source: .Path { path: "../ws-lib" } }]\n}\n')
    write(os.path.join(ws, "crates", "ws-app", "src", "main.blood"),
          'namespace ws-app\n\npub fn main() needs { std.sys.Stdio } { () }\n')
    write(os.path.join(ws, "crates", "ws-lib", "package.blood"),
          # No `caps` field: a local package without caps is unlimited, like the user's own code.
          'Package {\n    name: "ws-lib"\n    version: "0.2.0"\n    src: "src"\n    entry: "ws-lib.main"\n    deps: [Dep { name: "netprobe", source: .Blood, caps: [.Net] }]\n}\n')
    write(os.path.join(ws, "crates", "ws-lib", "src", "lib.blood"),
          'namespace ws-lib\n\npub fn grab() -> u64 { netprobe.fetch("x") }\n')

    # ---- policies and baselines -------------------------------------------------------------
    pol = os.path.join(ROOT, "policies")
    write(os.path.join(pol, "deny-all.blood"), 'Audit {\n    fail_on_unknown: true\n}\n')
    write(os.path.join(pol, "safe-to-deploy.blood"), '''/// Nothing but a clock, and no native code, no timers, no unlocked packages.
Audit {
    max_caps: [.Clock]
    allow_ffi: false
    allow_timer: false
    allow_unlimited: false
    fail_on_unknown: true
    include_tests: false
    deps: [Dep { name: "netprobe", caps: [.Net] }]
}
''')
    write(os.path.join(pol, "trusting.blood"), 'Audit {\n    max_caps: [.Fs, .Net, .Process, .Env, .Stdio, .Tty, .Clock, .Random, .Db, .Scheduler]\n    allow_ffi: true\n    allow_timer: true\n    allow_unlimited: true\n    fail_on_unknown: false\n}\n')
    write(os.path.join(pol, "misspelled.blood"), 'Audit {\n    max_cap: [.Net]\n}\n')
    write(os.path.join(pol, "two-rules.blood"), 'Audit {\n    deps: [Dep { name: "netprobe", caps: [] }, Dep { name: "netprobe", caps: [.Net] }]\n}\n')
    write(os.path.join(pol, "bad-cap.blood"), 'Audit {\n    max_caps: [.Network]\n}\n')
    write(os.path.join(pol, "not-json.blood"), '{ "max_caps": ["Net"] }\n')

    base = os.path.join(ROOT, "baselines")
    write(os.path.join(base, "not-json.json"), "this is not a report\n")
    write(os.path.join(base, "wrong-schema.json"), '{"schema": 99, "tool": "bloodaudit 0.1.0", "root": {"name": "basic", "version": "0.1.0"}, "toolchain_pin": "", "complete": true, "problems": [], "packages": []}\n')
    write(os.path.join(base, "other-root.json"), '{"schema": 1, "tool": "bloodaudit 0.1.0", "root": {"name": "someone-else", "version": "0.1.0"}, "toolchain_pin": "", "complete": true, "problems": [], "packages": []}\n')
    write(os.path.join(base, "unknown-key.json"), '{"schema": 1, "tool": "bloodaudit 0.1.0", "root": {"name": "basic", "version": "0.1.0"}, "toolchain_pin": "", "complete": true, "problems": [], "packages": [], "surprise": true}\n')

    write(os.path.join(ROOT, "README.md"), README)
    print("fixtures written to", ROOT)


if __name__ == "__main__":
    sys.exit(main())

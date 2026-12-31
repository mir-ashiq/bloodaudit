# Design: bloodaudit

Working name checked on GitHub on 2026-12-31: no repository named `bloodaudit`.
Written in Blood 0.0.28. See RESEARCH.md for the facts this design rests on.

## 1. Purpose

Given a Blood project, show what each dependency can access and flag when an upgrade
gains new access. Four commands:

| Command | Question it answers |
|---|---|
| `scan` | Which dependencies do I have, direct and transitive, and what can each access? |
| `why <package> <capability>` | Where in the package does this capability come from? |
| `diff` | Compared with a saved baseline, what access is new? |
| `check` | Does the project satisfy my policy? |

## 2. Threat model

**Protected asset:** the host the application runs on. Its files, network, processes,
environment, secrets, and the integrity of its clock and random sources.

**Adversaries**

| Id | Adversary | Goal |
|---|---|---|
| A1 | Author of a malicious dependency | Gain host access the application's author did not intend, or hide access from review |
| A2 | Compromised dependency upgrade | Add access silently in a new version |
| A3 | The application author, by mistake | Over-grant capabilities, leave stale grants, accept an unsafe default |

**Out of scope:** a malicious application author; bugs in the compiler or its ownership
checker; attacks on the machine that runs bloodaudit; the behavior of native code.

**Security guarantee.** bloodaudit reads bytes. It never starts the `blood` compiler,
never builds, fetches or runs the audited project or any dependency, and writes nothing
inside the audited directory. This is stricter than running `blood check`: checking
ingests the project, interprets its `const` initializers and derive plans, and a
`toolchain:` pin in a hostile manifest can make the `blood` command download and start a
different compiler.

**Honesty guarantee.** Every package carries a status. When analysis is incomplete the
package is reported `unknown`, the whole report carries `complete: false`, and `check`
and `diff` do not return a passing exit code. Documentation, comments or names in the
audited code never lower a finding.

### Attacks and the response

| Attack | Response |
|---|---|
| Broad `caps` in the dependency's manifest, hoping for an auto-grant | The lock records the grant; `diff` reports every newly granted capability; `check` enforces the allowlist |
| Access hidden behind a user-defined service and a layer | Resolved through the service graph and reported as indirect access with the layer named |
| Native code with harmless-looking symbol names | Any `ffi` block, `extern service`, `allow_ffi` or `allow_callbacks` makes the package's native status `unknown`, never safe |
| Timer access without a capability (`std.perf.now_ns`) | Reported as implicit access; the policy refuses it unless acknowledged |
| A lock that grants more than the manifest | Reported as a problem |
| Hidden `needs` inside strings, comments, interpolation or nested closures | The lexer handles comments, all string forms and `${..}` interpolation; a construct the lexer cannot read marks the file `unknown` |
| Access added by `@derive` or `std.meta` at compile time | **Not detected.** Listed in section 8 |
| Hostile paths (absolute, `..`, symlinks) in a manifest or lock | Refused; the package becomes `unknown` |
| Very large or deeply nested input | Size and depth limits; exceeding one marks the file `unknown` |
| Non-ASCII or control characters in a package name | Refused; `unknown` |

## 3. Two numbers per package

A dependency has a **granted** ceiling and a **declared** demand. They answer different
questions and the report keeps them apart.

- **Granted** is what the root allows: `caps`, `allow_ffi` and `allow_callbacks` from
  the lock, or from a local package's own manifest. The compiler enforces it
  (RESEARCH.md section 2). It is complete whenever the lock and manifests are readable.
- **Declared** is what the package's own code asks for in `needs` rows: functions,
  layers and `impl` operations. It needs the package's source. Without source it is
  `unknown`.

From these the report derives:

- `beyond_grant`: declared but not granted, counting only what the package declares
  itself (its functions and its own layers; `Ffi` is granted through `allow_ffi`).
  Empty for anything the compiler accepted; non-empty means a refused package or a
  tampered lock. Indirect access never counts here: the compiler does not refuse it.
- `over_granted`: granted but nothing declares it. An unused power "is there for the next
  version, or for an attacker", so it is worth removing.
- `indirect`: capabilities behind a user-defined service the package asks for, found by
  taking the union over that service's layers. It is an upper bound: the application
  decides which layer to provide.
- `demands`: the user-defined services the package's functions need. This is authority
  the application hands over, outside `caps`.
- `implicit`: host access that needs no capability: `timer` for `std.perf.now_ns`,
  `thread_id`, `heap_counters` (`std.perf.heap_allocs`, `heap_bytes`), `step_counter`
  (`std.perf.steps`) and `platform` (`std.os.target_os`, `std.os.linux`).
- `derivers`: every `@derive(..)` applied outside test files. Any deriver other than the
  compiler's own trait derives (`Copy, Eq, Ord, Hash, Show, Default`) emits code this
  reader never sees, so `over_granted` is withheld and the deriver is named in a note.
- `over_granted`: granted capabilities that no `needs` row names and no derived service
  the package names needs. A derived service is conferred by any of its bases, so when a
  package names one, every granted base of it counts as in use; `tls` names
  `std.sys.TlsRoots`, which `.Fs` confers, and its `.Fs` grant is not called unused.
- `declared.indirect`: one entry per definition, capability, service and layer. A
  definition that reaches a capability through a service, however many services further
  down, has an entry naming the layer that needs the capability and the package that
  holds it; nothing is dropped because another definition reaches the same layer. (An
  earlier version dropped such entries: of `http`'s 335 definitions that reach a
  capability through a service, 3 were on record, and the route to native code through
  `tls.Tls` was shown for 57 definitions instead of 306.)
- `ffi`: native symbols, C sources, archives and `extern` services declared.

Local packages differ from fetched ones. A fetched package with no `caps` gets none; a
local package (a workspace member or a `.Path` dependency) with no `caps` has
everything. The report calls that `unlimited` and never renders it as "no access".

## 4. Data flow

```
package.blood, workspace.blood, package.lock        audited directory (read only)
        │  data-expression reader (strict; unknown fields refused)
        ▼
manifest + lock ──► dependency graph: direct, transitive, test-only, via chains
        │
        │  sources: member directories, .Path directories,
        │  fetched trees under the package cache (<hash>), when present
        ▼
Blood lexer ── comments, raw/block/byte/C strings, ${..} interpolation, tokens with lines
        ▼
declaration extractor ── namespace, fn, layer, service, extern service, impl,
        │                 ffi markers, @export/@c_fn/@indirect, call sites, provide, main
        ▼
package facts ── per package: declarations with needs rows, services, layers, sites
        ▼
capability resolver ── std service table, extern → Ffi, Host bundle,
        │                 user service → union over its layers (cycle safe), else unknown
        ▼
report ── granted, declared, indirect, demands, ffi, implicit, unknown, status
        │
        ├── scan   human table or JSON
        ├── why    evidence and call paths for one package and capability
        ├── diff   compare with a saved baseline report
        └── check  evaluate the policy file
```

## 5. Resolving a `needs` row to capabilities

A `needs` entry names a service. Resolution, in order:

1. A standard host service from the compiler's own table (RESEARCH.md section 2), such
   as `std.sys.Fs` → `Fs`, `std.sys.Dns` → `Net`, `std.tasks.Tasks` → `Scheduler`.
2. `std.sys.Host` → the whole lazy bundle: Fs, Net, Process, Env, Stdio, Tty, Clock,
   Random, Poll, TlsRoots, Signals.
3. A *derived* standard service: `std.sys.Poll` is covered by holding any of Net, Fs,
   Process, Tty or Ffi; `TlsRoots` by Fs; `Signals` by Process; `Caps` and
   `HostTelemetry` by Ffi (`widen_derived_caps` in `compiler/ir/sig.blood`). It adds no
   capability; the report lists it under `declared.derived`, and a package that holds
   none of its bases is named in `problems`, because the compiler refuses it.
4. `std.Unsafe` → `Unsafe`; `std.os.Libc` → `Ffi`.
5. A pure standard service (`std.Log`, `std.mem.Arena`, `std.sys.MemFs`, the sim
   layers): nothing.
6. A composite layer (`layer Q = { A, B }`): expand into its members.
7. A layer named directly: its own `needs`, resolved the same way.
8. A service declared anywhere in the dependency closure: a layer of a standard host
   service confers that service's capability; an `extern service` confers `Ffi`;
   otherwise the union over every layer that implements it, each layer's own `needs`
   resolved the same way. The result is *indirect* access: the package reaches it only
   through a layer its caller provides.
9. A name that resolves to nothing is `unknown`.

A name already being resolved on the current path is not entered again. A layer that
needs the service it implements (`layer ReadOnly: Db needs { Db }`, a wrapper) and a
cycle between two services' layers are therefore followed once, and the access is the
union of the layers on the path: it is well defined, not unknown.

A service no layer in the closure implements is a *demand* on the caller and reaches
nothing: the package's own code stays within its own `needs`, and no caller can provide
the service until it writes a layer, which is then read like any other source.

A bare name such as `needs { Sys }` is resolved against the declaring namespace, then
its parents, then as a global name. No match is `unknown`.

## 6. Output

### Exit codes

| Code | Meaning |
|---|---|
| 0 | ok. `scan`: complete and nothing beyond a grant. `why`: the package does not reach the capability. `diff`: no new access. `check`: policy satisfied. |
| 1 | findings. `scan`: a dependency declares access beyond its grant. `why`: the package reaches the capability. `diff`: new access. `check`: violations. |
| 2 | usage error: unknown command or flag, missing argument, unknown capability word. |
| 3 | input error: a manifest, lock, policy or baseline file is missing, unreadable or malformed; a package `why` does not know. |
| 4 | inconclusive: the analysis is incomplete, so no verdict is possible. `check` is inconclusive only when `fail_on_unknown` is set. |
| 5 | internal error in bloodaudit. A bug; please report it. |

Exit 4 wins over exit 1: a report that could not be completed must not pass as clean
because the part that was analyzed looked fine. `scan` exits 1 only for a package whose
own declarations exceed its grant; indirect access is information, not a finding,
because the compiler does not refuse it.

### `scan --json`

```json
{
  "schema": 1,
  "tool": "bloodaudit 0.1.0",
  "root": {"name": "basic", "version": "0.1.0"},
  "toolchain_pin": "",
  "complete": true,
  "problems": [],
  "packages": [
    {
      "name": "relay",
      "version": "1.0.0",
      "kind": "direct",
      "local": false,
      "source": {"kind": "blood", "url": "...", "rev": "...", "git_ref": "...", "hash": "blake3:...", "path": "pkg/relay"},
      "via": [["basic", "relay"]],
      "granted": {"unlimited": false, "caps": [], "allow_ffi": false, "allow_callbacks": [], "test_caps": [], "unlocked": false, "grant_via": []},
      "declared": {
        "status": "ok",
        "caps": [],
        "indirect": [{"cap": "Fs", "service": "relay.Store", "layer": "basic.Disk", "package": "basic", "def": "relay.save"}],
        "indirect_caps": ["Fs"],
        "demands": [{"service": "relay.Store", "layers": [{"layer": "basic.Disk", "package": "basic", "caps": ["Fs"]}]}],
        "derived": [],
        "rows": [{"def": "relay.save", "file": "relay.blood", "line": 16, "needs": ["Store"]}],
        "in_tests": [],
        "unknown": []
      },
      "ffi": null,
      "implicit": [],
      "has_main": false,
      "beyond_grant": [],
      "over_granted": [],
      "notes": []
    }
  ]
}
```

`kind` is `root`, `member`, `direct`, `transitive` or `test_only`. `declared.status`
is `ok`, or `unknown` with reasons in `declared.unknown`. `declared.caps` is what the
package's own code names (its layers included); `indirect` is what it reaches only
through a service it demands; `beyond_grant` is computed from `caps` alone. `rows`
lists every definition with a `needs` row so a finding can be checked against the
source. `ffi` is present only when the package declares or uses native code. Lists
are sorted and no absolute path, time or environment value appears, so two runs on
the same input produce the same bytes. Reading a baseline refuses unknown keys.

### `why <package> <capability> --json`

```json
{
  "schema": 1,
  "package": "relay",
  "capability": "Fs",
  "found": true,
  "evidence": [
    {"kind": "layer", "definition": "relay.save", "file": "relay.blood", "line": 16,
     "needs": ["Store"], "path": ["relay.save", "needs Store", "via layer basic.Disk", "Fs"], "callers": []}
  ],
  "unknown": []
}
```

`capability` is a capability word, `ffi` or one of the `implicit` names. `kind` is `declared` (a `needs`
row names the capability), `layer` (the row names a service whose layer needs it),
`implicit` (a cap-free call such as `std.perf.now_ns`), `ffi` (native code), or
`granted` (the lock allows it although nothing declares it). `callers` holds up to
three call paths from the package's public functions to the definition, found by
matching call sites in bodies against declared names: bare names within the caller's
namespace, longer names by their trailing segments. That graph is an upper bound.

### `diff --baseline FILE --json`

```json
{"schema": 1, "verdict": "new_access", "incomplete": [],
 "changes": [
   {"package": "netprobe", "kind": "declared_caps_added", "caps": ["Fs"], "from": "", "to": ""},
   {"package": "netprobe", "kind": "granted_caps_added", "caps": ["Fs"], "from": "", "to": ""},
   {"package": "netprobe", "kind": "implicit_added", "caps": [], "from": "", "to": "timer"},
   {"package": "netprobe", "kind": "version_changed", "caps": [], "from": "0.1.0", "to": "0.2.0"}
 ]}
```

Change kinds: `package_added`, `package_removed`, `version_changed`,
`granted_caps_added`, `granted_caps_removed`, `allow_ffi_enabled`, `callbacks_added`,
`declared_caps_added`, `declared_caps_removed`, `indirect_caps_added`, `implicit_added`,
`ffi_started`, `unlimited_started`. `verdict` is `clean`, `new_access` or
`incomplete`. Changes are sorted by package, kind and capability. The baseline must
carry the same root name and schema.

### `check --policy FILE --json`

```json
{"schema": 1, "verdict": "fail",
 "violations": [{"package": "relay", "rule": "cap_not_allowed", "caps": ["Fs"], "message": "relay may use .Clock but is granted or uses .Fs"}],
 "incomplete": [{"package": "ghost", "reasons": ["its sources are not in the package cache"]}]}
```

Rules: `cap_not_allowed` (granted or reached beyond the allowance; `Ffi` is allowed
through `allow_ffi`), `unlimited_not_allowed`, `ffi_not_allowed`,
`callbacks_not_allowed`, `timer_not_allowed`.

## 7. Policy file

A Blood data expression, `bloodaudit.blood`, so it supports `//` comments like a
manifest. Every field is optional and unknown fields are refused, because a misspelled
field must never weaken a policy.

```blood
Audit {
    // Capabilities any dependency may hold. Default: none.
    max_caps: [.Fs, .Clock]
    // Whether a dependency may run native code. Default: false.
    allow_ffi: false
    // Acknowledge that a dependency reads the cap-free clock or counters (thread id,
    // allocation and step counters). The platform is never a violation. Default: false.
    allow_timer: false
    // Whether a local `.Path` package without `caps` is acceptable. Default: false.
    allow_unlimited: false
    // Fail when a package could not be fully analyzed. Default: true.
    fail_on_unknown: true
    // Also judge dependencies reachable only through test_deps. Default: false.
    include_tests: false
    // A package named here uses this rule instead of max_caps and allow_ffi.
    deps: [
        Dep { name: "http", caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }
        Dep { name: "crypto.awslc", caps: [.Fs, .Random], allow_ffi: true }
    ]
}
```

The default allowance is empty, so an unwritten policy grants nothing. This follows
cargo-vet's `safe-to-run` idea: a dependency may only do what was explicitly listed.
The two cargo-vet criteria map onto the example policies in `examples/`:
`safe-to-run.blood` allows the clock and nothing else; `safe-to-deploy.blood` holds the
same line and names the few packages that may talk to the world; `allow-native.blood`
is for a project that has read the native code it links.

## 8. What bloodaudit can not detect

1. **Generated code.** Bodies produced by `@derive` or `std.meta` at compile time are not
   in the source text. A dependency can offer a deriver whose output has broad `needs`.
   The generated code lands in the application's package and runs with its authority.
   bloodaudit records every deriver a package applies in `derivers`, names each one other
   than the compiler's six trait derives in a note, and for such a package makes no
   `over_granted` claim, because generated code may use a grant without a `needs` row.
2. **Native behavior.** `ffi` is reported as native and unknown. What the native code
   does is not analyzed.
3. **Caller-passed authority.** A provided layer runs with the caller's authority.
   bloodaudit follows a demanded service through every layer of it in the closure,
   including layers the application writes, and reports what they need. A service no
   layer in the closure implements is listed as a demand and reaches nothing; a layer
   written later is read on the next run.
4. **Compiler and checker bugs.** The ownership checker has known gaps. If the compiler
   accepts a program it should not, no source tool sees it.
5. **Availability.** CPU, memory and allocation use, traps and hangs.
6. **Logic.** Cryptographic weakness, injection, protocol bugs. A capability report
   says what a package can touch, not whether it does so correctly.
7. **Exfiltration over allowed channels.** A package allowed both files and network can
   send what it reads. `scan` marks the combination `fs_and_net` so a reader notices it.
8. **A tampered package cache.** The declared view comes from cached sources, which
   bloodaudit does not verify against the lock's `hash`. The granted view is unaffected
   because it comes from the lock. One mismatch is reported: a cached manifest whose
   `caps` claim more than the lock grants, which the compiler refuses as `CapEscalation`
   (verified: `blood pkg lock` writes nothing and names the missing capability).
   Run `blood pkg fetch` from a trusted state first.
9. **Conditional code.** Code under `@target(os: ..)` or a feature-like condition is
   scanned on every branch. The result is an upper bound.
10. **Unfamiliar syntax.** The lexer knows Blood 0.0.28. Anything it can not read makes
    the file `unknown`, which fails closed but gives no detail.
11. **Another compiler version.** Every rule in section 5 was established against
    Blood 0.0.28 by running it and reading its `pkg.sig`. A later compiler may charge a
    service differently; bloodaudit never runs the compiler, so it cannot notice. `scan`
    marks a `toolchain` pin other than 0.0.28.
12. **A dependency run as a program.** The entry point of a package may provide system
    layers on its grant alone, with no `needs` row. Fetched as a dependency, the compiler
    refuses that (`service_wiring`, verified), so only running the package itself is
    affected; such packages carry the `main` flag and a note.

## 9. Verification

What was run, and what it showed (Blood 0.0.28, 2026-12-31):

- `blood check`, `blood test` and `blood lint` are clean: 126 tests, 0 lint findings.
- **On GitHub Actions**: the workflow passes on `ubuntu-latest`, with Blood installed by
  its own installer and Clang installed by the workflow itself.
- **Unit and property tests** for the data-expression reader (arbitrary bytes never
  trap), the lexer (no string or comment form leaks a token; whitespace never changes
  tokens), the declaration extractor, the resolver (resolved capabilities are canonical
  for arbitrary needs lists), the graph loader, diff, policy, the call graph, the
  renderer (pretty printing only adds whitespace, checked by decoding both forms) and
  the argument parser.
- **End-to-end tests** run every command in-process against `fixtures/` with captured
  output and assert the exit code of each: one fixture package per capability, hiding
  attempts (needs in comments, plain, raw, block, interpolated and C strings, and a
  character literal), transitive access through a service the app implements, an
  upgrade that adds access, an FFI package, the timer, a composite layer, a workspace,
  malformed manifests, locks, policies and baselines, unfetched and unlocked packages,
  an unlexable file, and an absolute `.Path`.
- **Against the compiler.** `scripts/check_against_compiler.py` compares the lock and
  manifest reading of a real project with `blood --json pkg info` for every package:
  16 packages, 0 differences in version, hash, path, url, caps and allow_ffi.
  `scripts/check_needs_against_sig.py` compares every public `fn` and `layer` with a
  `needs` row in the compiler's `pkg.sig` with bloodaudit's rows: 530 definitions, 0
  differences.
- **Real packages, checked by hand.** A project depending on `csv config bsqlite sql
  mcp.stdio tree_sitter tls.awslc http quic` and their transitive dependencies (16
  packages) scans complete. Spot checks against the sources: `quic` needs `Native`,
  `Net`, `Clock` and `Poll` and not `Fs`; `tls.io` reaches native code only indirectly
  through `tls.awslc.Live`; `schedule` declares exactly nine `std.sys.Clock` rows.
  Running on them found and fixed eleven defects, including a comparison `a < b` read as
  a generic argument list, raw identifiers, byte escapes, `provide { Layer(args) }`,
  namespace-qualified declarations, and transitive dependencies of fetched packages
  treated as workspace members.

- **Trying to fool it.** Each hiding route was written as a package and given to the
  compiler, then kept as `fixtures/apps/tricks` with an end-to-end test. A closure that
  needs `Net`: charged to the enclosing function. A function providing
  `std.sys.Net.Live`: refused without `needs { std.sys.Net }`; in the entry point of a
  fetched package, refused outright, and calling a package's `main` is refused too. A
  trait impl method or a service operation with a `needs` row: refused ("traits are
  strictly pure"). The twelve extern services of the standard library other than `Libc`
  (`std.os.Argv`, `std.os.ExitCleanup`, `FdAtSys`, `KqueueSys`, `UnameSys`, `EpollSys`,
  `RandomSys`, `std.sys.SleepSys`, `FsSys`, `EnvSys`, `ProcSys`, `std.test.TrapChild`):
  each is charged as `Ffi` and needs `allow_ffi`, so bloodaudit now classifies them as
  native code by name instead of leaving them unresolved. A fetched package whose
  manifest claims `caps` beyond its grant: `CapEscalation`, reported. A fetched package
  that declares `trust: .Std`: discarded by the compiler (`locked_cache.blood` forces
  `User`), so nothing to read. No route produced a false safe verdict. The one result
  of this round that changed behaviour beyond classification: `allow_timer: false`
  used to pass a package reading `std.perf.steps`, a counter as good as a clock for a
  side channel; it now refuses every counter. Running the finished tool on the real
  project again showed three faults a fixture had not: `@derive(Copy)` and `@derive(Eq)`
  (the compiler's own derives, written without `std.`) were taken for third-party
  derivers, which suppressed `over_granted` for almost every package; a package naming
  `std.sys.TlsRoots` was told its `.Fs` grant was unused although `.Fs` is what confers
  that service; and the human output repeated one `indirect` line per definition and one
  native source per build target. All three are fixed and pinned by `fixtures/apps/grants`.

Not verified: anything but Blood 0.0.28; Windows and macOS (only Linux x86_64 was
used); projects with `.Git` dependencies (the reader handles the shape, and a local
git-backed package was locked and checked by hand, but no remote one was audited); a
tampered package cache; and the workflow on any runner image other than `ubuntu-latest`.

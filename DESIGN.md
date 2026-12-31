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

- `beyond_grant`: declared but not granted. Empty for anything the compiler accepted;
  non-empty means a refused package or a tampered lock.
- `over_granted`: granted but nothing declares it. An unused power "is there for the next
  version, or for an attacker", so it is worth removing.
- `indirect`: capabilities behind a user-defined service the package asks for, found by
  taking the union over that service's layers. It is an upper bound: the application
  decides which layer to provide.
- `demands`: the user-defined services the package's functions need. This is authority
  the application hands over, outside `caps`.
- `implicit`: host access that needs no capability. Today `timer` for
  `std.perf.now_ns`.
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
3. `std.Unsafe` → `Unsafe`.
4. An `extern service` → `Ffi`. `std.os.Libc` is one.
5. Any other service: take the union over every layer that implements it, in the package
   or anywhere in the dependency closure, resolving each layer's own `needs` the same way.
   Cycles stop and mark the result `unknown`.
6. Otherwise `unknown`.

A bare name such as `needs { Sys }` is resolved against the declaring namespace, then
its parents, then as a global name. No match, or more than one match, is `unknown`.

Composite layers (`layer Q = { A, B }`) expand into their members.

## 6. Output

### Exit codes

| Code | Meaning |
|---|---|
| 0 | Success. For `check`: policy satisfied. For `diff`: no new access. |
| 1 | Findings. `check` found violations, or `diff` found new access. |
| 2 | Usage error: unknown command or flag, missing argument. |
| 3 | Input error: a manifest, lock, policy or baseline file is missing, unreadable or malformed. |
| 4 | Inconclusive: the analysis is incomplete, so no verdict is possible. |
| 5 | Internal error in bloodaudit. A bug; please report it. |

### `scan --json`

```json
{
  "schema": 1,
  "root": {"name": "app", "version": "0.1.0"},
  "complete": true,
  "problems": [],
  "packages": [
    {
      "name": "schedule",
      "version": "0.1.0",
      "kind": "direct",
      "source": {"kind": "blood", "url": "", "rev": "c3b7…", "hash": "blake3:…", "path": "pkg/schedule"},
      "via": [["app", "schedule"]],
      "granted": {"unlimited": false, "caps": ["Clock"], "allow_ffi": false, "allow_callbacks": []},
      "declared": {"status": "ok", "caps": ["Clock"], "unknown": []},
      "indirect": [],
      "demands": [],
      "ffi": null,
      "implicit": [],
      "test_caps": [],
      "has_main": false,
      "beyond_grant": [],
      "over_granted": []
    }
  ]
}
```

`kind` is `direct`, `transitive`, `test_only`, or `root` for the audited package itself.
`declared.status` is `ok`, or `unknown` with reasons in `declared.unknown`.
`source.kind` is `blood`, `git`, `path` or `workspace`. Lists are sorted. No absolute
path, time or environment value appears in the output, so two runs on the same input
produce the same bytes.

### `why <package> <capability> --json`

```json
{
  "schema": 1,
  "package": "schedule",
  "capability": "Clock",
  "found": true,
  "evidence": [
    {
      "kind": "declared",
      "definition": "schedule.retry",
      "file": "run.blood",
      "line": 42,
      "needs": ["std.sys.Clock"],
      "path": ["schedule.retry", "needs std.sys.Clock", "Clock"],
      "callers": [["schedule.run_all", "schedule.retry"]]
    }
  ]
}
```

`kind` is `declared` (a `needs` row names the capability), `layer` (a layer of a
demanded service needs it), `implicit` (a cap-free call such as `std.perf.now_ns`),
`ffi` (native code), or `granted` (the lock allows it although nothing declares it).
`callers` holds the shortest call paths from the package's public functions to the
definition, found by matching call sites in bodies against declared functions in the
same package. That graph is an upper bound: a call site is matched by name.

### `diff --baseline FILE --json`

```json
{
  "schema": 1,
  "verdict": "new_access",
  "changes": [
    {"package": "http", "kind": "granted_caps_added", "caps": ["Process"], "from": null, "to": "0.2.0"}
  ],
  "incomplete": []
}
```

Change kinds: `package_added`, `package_removed`, `version_changed`,
`granted_caps_added`, `granted_caps_removed`, `allow_ffi_enabled`,
`callbacks_added`, `declared_caps_added`, `declared_caps_removed`, `indirect_caps_added`,
`implicit_added`, `ffi_started`, `unlimited_started`.
`verdict` is `clean`, `new_access` or `incomplete`. Access-adding kinds exit 1.

### `check --policy FILE --json`

```json
{
  "schema": 1,
  "verdict": "fail",
  "violations": [
    {"package": "http", "rule": "cap_not_allowed", "caps": ["Process"], "message": "…"}
  ],
  "incomplete": []
}
```

Rules: `cap_not_allowed` (granted or declared beyond the allowance), `ffi_not_allowed`,
`callbacks_not_allowed`, `timer_not_allowed`. `verdict` is `pass`, `fail` or
`incomplete`.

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
    // Acknowledge that a dependency reads the cap-free timer. Default: false.
    allow_timer: false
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
The two cargo-vet criteria map onto two example policies in `examples/`:
`safe-to-run.blood` allows no native code and no network; `safe-to-deploy.blood` is
stricter and also refuses process, environment and timer access.

## 8. What bloodaudit can not detect

1. **Generated code.** Bodies produced by `@derive` or `std.meta` at compile time are not
   in the source text. A dependency can offer a deriver whose output has broad `needs`.
   The generated code lands in the application's package and runs with its authority.
2. **Native behavior.** `ffi` is reported as native and unknown. What the native code
   does is not analyzed.
3. **Caller-passed authority.** A callback or a provided layer runs with the caller's
   authority. bloodaudit lists the services a package demands; it does not know what the
   application provides for them.
4. **Compiler and checker bugs.** The ownership checker has known gaps. If the compiler
   accepts a program it should not, no source tool sees it.
5. **Availability.** CPU, memory and allocation use, traps and hangs.
6. **Logic.** Cryptographic weakness, injection, protocol bugs. A capability report
   says what a package can touch, not whether it does so correctly.
7. **Exfiltration over allowed channels.** A package allowed both files and network can
   send what it reads. `scan` marks the combination `fs_and_net` so a reader notices it.
8. **A tampered package cache.** The declared view comes from cached sources, which
   bloodaudit does not verify against the lock's tree hash. The granted view is
   unaffected because it comes from the lock.
9. **Conditional code.** Code under `@target(os: ..)` or a feature-like condition is
   scanned on every branch. The result is an upper bound.
10. **Unfamiliar syntax.** The lexer knows Blood 0.0.28. Anything it can not read makes
    the file `unknown`, which fails closed but gives no detail.

## 9. Verification plan

- Unit tests for the data-expression reader, the lexer, the declaration extractor and
  the resolver.
- Differential tests: the manifest and lock reader against `blood --json pkg info` and
  `pkg why`, run as part of development; the `needs` extractor against every line of
  the bundled `pkg.sig` and `std.sig`.
- Property tests with `std.Tape` seeds for the lexer (comment and string round trips
  never produce a token from inside a string or comment).
- End-to-end tests over the fixture workspace: one fixture per capability, a transitive
  case, an upgrade that adds access, malformed inputs and hiding attempts.
- The real packages `schedule`, `http` and `crypto.awslc` scanned from the package
  cache, with findings checked by hand against their sources.
- `blood check`, `blood test` and `blood lint` clean.

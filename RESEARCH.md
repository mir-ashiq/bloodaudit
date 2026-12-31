# Research: a capability auditor for Blood

Compiler studied and pinned: **blood 0.0.28** (`#de7e0ab5`, store vintage `#b6a0044a`),
Linux x86-64, glibc 2.41, Clang 19.1.7. Repository read at `anomalyco/blood` `dev`
(HEAD `e6c42dd`, 2026-12-31). Everything below was checked against the installed
compiler unless a sentence says otherwise. Blood is pre-alpha with no compatibility
promise, so re-verify before trusting this on another release.

## 1. Sources read

| Source | What it gave |
|---|---|
| [README](https://github.com/anomalyco/blood/blob/dev/README.md) | Effect system pitch, install, platform needs |
| [docs/guide/effects.md](https://github.com/anomalyco/blood/blob/dev/docs/guide/effects.md) | `needs`, `provide`, services, layers, callbacks, closure rules |
| [docs/guide/packages.md](https://github.com/anomalyco/blood/blob/dev/docs/guide/packages.md) | Manifest, `caps`, `Dep`, `Grant`, lock, toolchain pin |
| [docs/guide/ffi.md](https://github.com/anomalyco/blood/blob/dev/docs/guide/ffi.md) | `extern service`, `ffi: Ffi { .. }`, `@export`, `@c_fn`, `@indirect`, archives |
| [docs/guide/testing.md](https://github.com/anomalyco/blood/blob/dev/docs/guide/testing.md) | Test and property-test forms |
| [skills/blood/SKILL.md](https://github.com/anomalyco/blood/blob/dev/skills/blood/SKILL.md), `references/{language,traps}.md` | Syntax, idioms, pitfalls |
| [.github/SECURITY.md](https://github.com/anomalyco/blood/blob/dev/.github/SECURITY.md) | Stated trust boundaries and known gaps |
| [docs/blood-defaults.md](https://github.com/anomalyco/blood/blob/dev/docs/blood-defaults.md), [docs/invariants.md](https://github.com/anomalyco/blood/blob/dev/docs/invariants.md) | Defaults and trust boundaries |
| `compiler/ir/sig.blood`, `compiler/ir/trust.blood` | The compiler's own service-to-capability table |
| `compiler/check/provide/{reach,policy}.blood`, `cap_sandbox_tests.blood` | How authority is computed and what is enforced |
| `compiler/drive_core/workspace/lock.blood`, `manifest/parse.blood` | Lock and manifest schemas, grant validation |
| `compiler/eval/interp*.blood` | The compile-time evaluator and its host-op table |
| `pkg/*/package.blood`, `share/skill/pkg.sig` (1,510 lines with `needs`) | Real declarations |
| Examples: `apps/bhash`, `pkg/quic`, `pkg/crypto/awslc`, `pkg/http` | Real services, layers and FFI |

## 2. How services and `needs` work

- A function declares the services it uses: `fn f() -> U needs { S } fails { E }`.
  `needs` names services or composite layers, never a concrete layer, value or function.
- **`needs` is declared, not inferred.** The compiler refuses a helper that calls a host
  service without declaring it (`service_wiring`). Only tests infer their `fails` row.
- **Transitive calls are already closed.** If `g` needs `{ std.sys.Fs }` and `f` calls
  `g`, then `f` must also declare `needs { std.sys.Fs }`. So the `needs` row of a function
  is the complete set of host services its body can reach through calls.
- **Services are open interfaces.** Any package may declare `service S { fn op() .. }` and
  any package may write `layer L: S needs { .. } { .. }`. A function that declares
  `needs { S }` for a user service does not itself touch the host; it asks the caller to
  supply a layer. The host access then depends on which layer the application provides.
- **Caller-passed authority is outside `caps`.** From the packages guide: "`caps` does not
  block caller-passed `needs { std.sys.Env }`". A dependency can exercise any authority
  the root hands it through a callback or a provided layer.
- **Closures carry no `needs`.** An inline callback "inherits the caller's ambient `needs`
  and runs under the caller's `provide` stack". A stored `fn(..)` value carries no
  services at all. So a dependency's callback *parameters* run with the caller's authority.
- **Traits and `impl` blocks are pure**, but an `impl` op may declare `needs`
  (enforced: "an external package's impl op needs stay inside its granted caps").
- **Composite layers.** `layer Quiet = { std.sys.Clock.Fixed, Greeter.Plain }` groups
  layers; `needs { Quiet }` expands recursively. `needs { std.sys.Host }` is a bundle that
  is charged lazily per member and covers Fs, Clock, Process, Net, Unix, Dns, Poll,
  Signals, Env, Stdio, Tty, Random and TlsRoots.

### The compiler's own service-to-capability table

`compiler/ir/sig.blood` `service_cap` maps a needed service to capability bits:

| Needed service | Capability |
|---|---|
| `std.sys.Fs` | Fs |
| `std.sys.Net`, `std.sys.Dns`, `std.sys.Unix` | Net |
| `std.sys.Process` | Process |
| `std.sys.Env` | Env |
| `std.sys.Stdio` | Stdio |
| `std.sys.Tty` | Tty |
| `std.sys.Clock` | Clock |
| `std.sys.Random` | Random |
| `std.sys.Db` | Db |
| `std.tasks.Tasks`, `std.sys.Threads` | Scheduler |
| `std.sys.Poll` | Poll (derived; widened from Net, Fs, Process, Tty, Ffi) |
| `std.sys.TlsRoots` | TlsRoots (derived from Fs) |
| `std.sys.Signals` | Signals (derived from Process) |
| `std.sys.Caps`, `std.sys.HostTelemetry` | derived from Ffi |
| any `extern service` | Ffi |
| `std.Unsafe` | Unsafe |
| `std.Log`, `std.mem.Arena`, `std.sys.MemFs`, user services | none directly |

The manifest spells ten capabilities: `.Fs .Net .Process .Env .Stdio .Tty .Clock .Random
.Db .Scheduler`. `Poll`, `TlsRoots`, `Signals`, `Caps` and `HostTelemetry` are internal
derived bits, not manifest words. `Ffi` is granted through `allow_ffi`. `Unsafe` is only
for the standard library, the compiler and local packages that declare `ffi`.

### What the compiler enforces (verified live)

Experiment: a local Git repository `evil` added as an external dependency with
`caps: []`, with a function `needs { std.sys.Net }` and an unprovided layer
`Fetcher.Live: Fetcher needs { std.sys.Net }`. `blood check` refused both:

```
[check] rejected service_wiring: `evil.Fetcher.Live` needs `std.sys.Net` (`.Net`),
  which its external package was not granted: add `.Net` to its `Dep { caps: [...] }` ...
[check] rejected service_wiring: `evil.direct` needs `std.sys.Net` (`.Net`) ...
```

This matches the compiler's own tests "an external package's declared needs stay inside
its granted caps" and "an external package's impl op needs stay inside its granted caps".

**Consequence for an auditor:** for any dependency that passes `blood check`, every
declared `needs` resolves to capabilities inside what the lock grants it. The lock is a
trustworthy ceiling. The compiler's test file `cap_sandbox_tests.blood` (3,639 lines)
lists the enforced laws, including "a needs {} fn cannot read the process argv or
environment" and "raw filesystem operations require std.os.Libc".

### Cap-free access (verified live)

`std.perf.now_ns()` is an `@intrinsic` with no `needs`. An external package granted
`caps: []` compiled and ran it (`t=523586879497`). Other host-observing intrinsics
without a capability are `std.perf.thread_id`, `std.perf.heap_allocs`,
`std.perf.heap_bytes`, `std.perf.steps`, `std.os.target`, `std.os.target_os` and
`std.os.linux`. So a dependency with no capabilities can still read a
high-resolution timer, and the step counter is a clock of its own. `dbg` needs no
`.Stdio` but is refused in external packages (`dbg_in_external`).

### More of what the compiler enforces (verified live, 0.0.28)

Each row was a package given to `blood check` as a git-backed external dependency.

| Attempt | The compiler's answer |
|---|---|
| A closure with `needs { std.sys.Net }` inside a function with no row | refused; the need is charged to the enclosing function, so the row is on the function |
| `needs { std.sys.Net.Live }` (a concrete layer) | refused: a `needs` row names a service, never a layer |
| `fn f() { provide { std.sys.Net.Live } { .. } }` with no row | refused (`service_wiring`) until `needs { std.sys.Net }` is on `f` |
| A trait impl method with `needs { .. }` | refused: "traits are strictly pure — use a service and layer" |
| A service operation with `needs { .. }` | refused |
| `needs { std.os.Argv }` in a package with `caps: []` | refused like any capability; with `.Argv`'s cap absent from `caps` it is charged as `Ffi` and needs `allow_ffi` |
| The entry `main` of a fetched package doing `provide { std.sys.Net.Live } { .. }` | refused: "a fetched package uses the service its caller installed: only the project itself may wire `std.sys.Net.Live`" |
| A public function of a package calling its own `main` | refused: "`main` is a program root: calling it would reach the platform only a root may hold" |
| A fetched package whose manifest says `caps: [.Net, .Fs]` under a grant of `[.Net]` | `blood pkg lock`: `CapEscalation: Fs in e10dep`, "authority approval required (no files modified)" |
| A fetched package whose manifest says `trust: .Std` | read in the source: `locked_cache.blood` sets `manifest.trust = User` for every external package |

The extern services of the standard library, each charged as `Ffi`: `std.os.Libc`,
`std.os.Argv`, `std.os.ExitCleanup`, `std.os.FdAtSys`, `std.os.KqueueSys`,
`std.os.UnameSys`, `std.os.EpollSys`, `std.os.RandomSys`, `std.sys.SleepSys`,
`std.sys.FsSys`, `std.sys.EnvSys`, `std.sys.ProcSys`, `std.test.TrapChild`.

### Escape routes and limits of the effect system

| Route | Status |
|---|---|
| `ffi: Ffi { symbols, c_sources, libs, archives }` with `allow_ffi` | Native code, "trusted", "not a sandbox". Any capability. |
| `extern service` | Declared FFI import; costs `Ffi`. |
| `@export` / `@c_fn` callbacks, `allow_callbacks` | Native code calls back into Blood. |
| `@indirect fn` | Calls a function pointer; needs `std.Unsafe` for an extern target. |
| Caller-passed callbacks and layers | Authority comes from the caller, not from `caps`. |
| `@derive` and `std.meta` | Generate code at compile time; the generated bodies' `needs` are not in the source text. A source reader can list the derivers a package applies and withhold any "unused grant" claim when one is from outside the standard library. |
| `std.perf.now_ns` and friends | Host observation with no capability. |
| Ownership checker gaps | SECURITY.md: it "still accepts some unsafe programs". Out of scope for any source tool. |
| Compiler on untrusted source | Crashes are in the security policy's scope, so untrusted input is expected to be handled, but memory safety of the compiler itself is pre-alpha. |
| Build-time execution | Blood has no build scripts. The compile-time evaluator is a pure interpreter of linked BIR whose only host operations are `std.meta.*` (AST building), with step and depth limits. It interprets `const` initializers and derive plans from dependencies when the root uses them. |

## 3. How packages, versions and the lock are declared

- `package.blood` is a data expression: `Package { name, version, entry, deps, test_deps,
  grants, caps, test_caps, ffi, toolchain, src, batches, trust, unloaded, windows }`.
  Only `name` is required.
- Dependency edges: `Dep { name, source, caps, allow_ffi, allow_callbacks }` with source
  `.Blood` (the compiler's own release tag), `.Git { url, tag | branch | rev, path, hash,
  version }`, `.Path { path }`, or omitted for a workspace member.
- Transitive authority: `Grant { via: ["direct", ..., "target"], source, caps, allow_ffi,
  allow_callbacks }`. Direct dependencies cannot have a `Grant`. Fetched packages ignore
  their own `grants`, and their `test_deps` are not fetched.
- `package.lock` is `Lock { schema_version: 1, root_digest, deps: [LockedDep { name, url,
  version, ref, rev, commit, hash, path, deps, test_only, caps, allow_ffi,
  allow_callbacks }] }`, sorted by name, with canonical rendering. `hash` is
  `"blake3:"` plus 64 hex digits of the package tree (`blood.pkg.tree.v1`). The compiler
  refuses a lock that grants more than the manifest did.
- There is no central registry. `.Blood` resolves to `refs/tags/vX.Y.Z` of
  `anomalyco/blood`; everything else is a Git URL. A `toolchain: "X.Y.Z"` pin makes the
  `blood` command switch compilers, which matters for any tool that shells out to it.
- Sources of fetched packages live in `~/.cache/blood/v1/pkgs/<hash>` (overridable with
  `BLOOD_PKG_CACHE`). `blood pkg info --json` reports the path as `cache_path`.

## 4. What the compiler, language server and `.sig` files expose

| Interface | Finding |
|---|---|
| `blood --json pkg info NAME` | `name`, `version`, `source {kind,url,tag,rev,commit,path,hash}`, `test_only`, `deps`, `test_deps`, `caps`, `allow_ffi`, `cache_path`. Reads only the lock, workspace and cached manifests. |
| `blood --json pkg why NAME` | The same plus `chains [{nodes: ["app", "schedule"], hops}]`: every path from the root. |
| `blood --json map --sig 'pkg.*'` | Every public symbol with a compiler-rendered `sig` string. `needs { .. }` appears only inside that string, not as a field. Private definitions are omitted. Building the map ingests the sources. |
| `blood --json show --sig SYM`, `show --callers` | One signature, or direct callers. |
| `blood --json check` | Diagnostics as JSON; the refusals name the definition and the capability. This is the enforcement oracle, but it runs the compiler on the audited project. |
| `blood pkg add --dry-run` | Prints the capabilities a direct dependency requires before adding it. |
| `share/skill/pkg.sig`, `std.sig` | Plain-text indexes of public signatures (20,568 and 7,189 lines), bundled with the compiler. First-party packages only. Useful as a test oracle; not a reference. |
| Language server (`blood lsp --stdio`) | Not investigated beyond `--help`; the CLI JSON already covers the data this tool needs. |
| Compiler as a library | Not available. The compiler package is `trust: .Compiler` with `caps: [.Net]`, so user programs cannot import `blood.parse_data_expr` or the lock reader. |

**Decision.** The lock, manifests and `caps` can be read from data files with complete
fidelity, and the compiler's JSON is a differential test oracle for that reader. The
*declared* `needs` of a dependency are only available from source text or from running
the compiler. This tool reads source text and never runs the compiler on the audited
project, because `blood check`, `map` and `show` ingest the project and interpret its
`const` and derive code, and because a `toolchain:` pin in a hostile manifest could make
the `blood` command download and start another compiler.

## 5. Existing tools

Searched GitHub (repository name search for `bloodaudit`: 0 results; code search for
`source: .Blood` in `package.blood`: 8,208 files outside `anomalyco`) and the
`awesome-blood` lists (46 repositories; read `hashgraph-online`, `awesome-blood`,
`build-on-blood`, `neiii`, `rbobillot`, `TechDev009`). No list mentions a tool that
explains a capability with a call path.

| Tool | Language | Reads | Capability model | Call path | Baseline diff | Policy gate |
|---|---|---|---|---|---|---|
| [hashgraph-online/blood-scanner](https://github.com/hashgraph-online/blood-scanner) v0.17.0, 206 stars, Apache-2.0 | Blood | Files only; "never builds or runs the project" | Manifest `caps` per package ("Powers") plus lexical rules: `DEP_OVER_GRANTED`, `DEP_RISKY_CAPS`, `FFI_DEP`, `LIBC_BYPASS`, `UNSAFE_CODE` | No | `--diff-base DIR` puts new powers first | Score, severity and profiles (`strict-security`); GitHub Action, SARIF |
| [lestercrafton/blood-preflight](https://github.com/lestercrafton/blood-preflight) v0.5.0, pre-alpha, verified on 0.0.25 | Blood core, Python bridge | Files | Multi-file `audit_package`, `CAPS_OVERBROAD_UNUSED` | No | No | Least-privilege `caps:` gate |
| [AhmetSIRIM/tahlil](https://github.com/AhmetSIRIM/tahlil) | Go | "only reads manifests, lock files"; never builds or runs | Lock `caps` and `allow_ffi` | No | `permissions --json` reports `new_caps` and `new_allow_ffi` against an older tag, using GitHub | Exceptions for advisories; reports `cannot_tell` |
| [minpeter/blood-radar](https://github.com/minpeter/blood-radar), [liqdmetal/blood-probe](https://github.com/liqdmetal/blood-probe) | TypeScript, Python | GitHub telemetry, release probes | None | No | No | No |

**What none of them does.** None resolves a user-defined service through its layers to
the host capabilities behind it, none prints the path from a package's own code to a
capability, and none enforces a per-dependency capability allowlist offline.

**Is a good equivalent already available?** No. `blood-scanner` is the closest and is a
good general trust scanner; it is complementary, not a replacement, for the four commands
requested. `tahlil` is the `cargo-audit` analog and also worth using. If only one
existing tool may be adopted today, use `blood-scanner` in CI together with the
compiler's own `blood check`, which is the actual enforcement point.

## 6. Tools studied from other ecosystems

- [cargo-audit](https://github.com/rustsec/rust-audit): compares `Cargo.lock` against
  the RustSec advisory database. Its shape, a lock file as the unit of comparison and a
  non-zero exit on findings, is what `diff` borrows.
- [cargo-vet](https://github.com/mozilla/cargo-vet): human review records keyed by
  package, shared between projects, with a ratchet of exemptions. Its two built-in
  criteria are the model for this tool's policy. From the cargo-vet book:
  `safe-to-run` means a crate can be "compiled, run, and tested locally or in controlled
  automation without surprising consequences", such as "Reading or writing data from
  sensitive or unrelated parts of the filesystem" or "Connecting to untrusted network
  endpoints". `safe-to-deploy` means it "will not introduce a serious security
  vulnerability to production software exposed to untrusted input" and "implies
  `safe-to-run`". An auditor must "review enough to fully reason about the behavior of
  all unsafe blocks and usage of powerful imports".
- [Capslock](https://github.com/google/capslock) (Google, Go): reports which privileged
  operations a package can access by "following transitive calls to privileged standard
  library operations", and lists "alerting on unexpected capability changes" among its
  uses. A Rust port, [rustfoundation/cargo-capslock](https://github.com/rustfoundation/cargo-capslock),
  is experimental and "not currently written for production usage by others".
- cargo-geiger (RustSecure): counts `unsafe` usage across the dependency graph. Not
  fetched; described from prior knowledge, so treat this line as unverified.

Blood's effect system makes the capability question more answerable than in Rust or Go,
where tools must reconstruct a call graph. In Blood the compiler already forces every
function to declare its reachable host services.

## 7. Limits found during research

1. A source scan cannot see code that `@derive` or `std.meta` generates.
2. The cache that holds fetched sources is not verified against the lock's tree hash by
   this tool. A tampered cache can hide a declared need from the *declared* view; it
   cannot change the *granted* view, which comes from the lock.
3. Blood's name resolution for a service written as a bare name (`needs { Sys }`) depends
   on the namespace. The scanner resolves candidates by namespace and reports
   `unknown` when no candidate or more than one matches.
4. `std.json.decode` ignores unknown fields, so a policy must not be decoded with it.
5. The compiler's rendered signatures use the same `needs { .. }` shape as the source,
   which is what makes differential testing against `pkg.sig` possible.

## 10. Added while building: what the real packages taught

Running the finished reader on 16 first-party packages (`http`, `quic`, `tls.awslc`,
`tls`, `tls.io`, `bsqlite`, `sql`, `mcp.stdio`, `tree_sitter`, `config`, `csv`, `toml`,
`mcp`, `html`, `schedule`, `jsonrpc`) corrected several assumptions in sections 2 and 6.
Each was confirmed against the compiler's own data (`blood --json pkg info`,
`share/skill/pkg.sig`, `compiler/ir/sig.blood`).

- **Derived services.** `widen_derived_caps` (compiler/ir/sig.blood) turns the granted
  capabilities one-way into internal bits: Net, Fs, Process, Tty or Ffi confer `Poll`;
  Fs confers `TlsRoots`; Process confers `Signals`; Ffi confers `Caps` and
  `HostTelemetry`. `needs { std.sys.Poll }` therefore adds no capability of its own but
  needs one of those bases to be granted. `http` needs `Poll` in 60 public definitions.
- **Fetched packages' dependencies.** A package's manifest writes first-party
  dependencies as `Dep { name: "html" }` with no `source`; for a fetched package that
  means a `.Blood` dependency, not a workspace member. `package.lock` also records each
  package's `deps: [...]` names, and `blood pkg lock` refuses to write until the root
  grants every transitive capability (`Grant { via: ["http", "schedule"], caps: [.Clock] }`),
  which is the ceiling the whole design rests on.
- **Syntax a source reader must know.** Raw identifiers (`std.r#test.Asserts`, written
  `r#region`), byte escapes (`'\x0C'`), `provide { Layer(argument), Other } { .. }`,
  `pub shareable service SseHub default SseHub.None { .. }`, declarations written with
  their namespace (`layer http.Client.Live: Client`, `pub fn http.HostLookup.prewarm`),
  and methods whose first segment is a type (`fn Wire.close`). The compiler names a
  layer by its namespace and type: `http.Client.Live`.
- **Recursive layers are not cycles.** `sql` declares `layer ReadOnly: Db needs { Db }`,
  a wrapper over another `Db` layer. The access through a service is the union over
  its layers, followed once; reporting it as unknown would have made `sql` unauditable.
- **Services with no layer.** `http` declares `App`, `ClientStubCtrl` and others that
  only a caller implements. They are demands; a dependency reaches nothing through
  them until a layer exists, and that layer is then read like any other source.
- **Third-party derivers in real packages.** `@derive(http.Route)`, `@derive(sql.Table)`
  and `@derive(cli.Command)` emit declarations whose `needs` are checked against the
  grant but are invisible to a source reader. bloodaudit lists such derivers per
  package and makes no "granted but unused" claim for a package that uses one.
- **What `blood pkg search` publishes.** Each package's capability profile
  (`bsqlite [Clock, Fs, Random, Stdio]`, `tls.awslc [Fs, Random, ffi]`) is the grant
  `pkg add` requires, not what the code uses: `quic` is granted `.Fs` but no non-test
  source needs it, and `tls.io` reaches native code only through `tls.awslc.Live`.

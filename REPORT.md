# bloodaudit 0.1.0: final report

A capability auditor for Blood 0.0.28, written in Blood. It reads a project and reports,
for every dependency, what `package.blood` and `package.lock` let it do and what its
code actually requires, including access it reaches through a service it asks the
application to provide. It diffs against a saved baseline and fails CI on a policy.
It never runs the compiler or any audited code.

## What was built

| File | Role |
|---|---|
| `src/data.blood`, `lex.blood`, `decls.blood` | Strict data-expression reader; a Blood lexer that knows every string and comment form of 0.0.28; a declaration extractor (functions, layers, services, extern services, `needs`, `ffi`, call sites, `provide`) |
| `src/caps.blood`, `scan.blood` | The compiler's service → capability table, the derived services, and the resolver that follows a `needs` row through services and layers across the whole dependency closure |
| `src/manifest.blood`, `graph.blood` | Manifest, workspace and lock reader; the dependency graph (direct, transitive, test-only, workspace members, `.Path`, fetched) |
| `src/report.blood`, `diff.blood`, `policy.blood`, `why.blood` | The report model and JSON; baseline comparison; policy reading and check; evidence and call paths |
| `src/render.blood`, `main.blood` | Human output; the command line with exit codes 0–5 |
| `src/*_tests.blood` | 126 tests: unit, property (`std.Tape` seeds) and end-to-end with captured output |
| `fixtures/` | 16 fake packages and 17 audited projects, with `README.md` stating what each must produce |
| `scripts/` | Fixture generator and two differential checks against the compiler |
| `README.md`, `DESIGN.md`, `RESEARCH.md`, `LICENSE`, `.github/workflows/ci.yml`, `examples/` | Documentation, MIT license, CI, three policies |

Lines of Blood: about 5,850 in `src/` (1,800 of them tests).

## Tested, and the result

- `blood check` clean; `blood test`: **126 passed, 0 failed**; `blood lint`: **0 findings**.
- **From a fresh clone**, in an empty home directory, with Blood installed by its own
  installer from source control rather than a kept binary: build, all 126 tests, lint and
  the command-line assertions of the CI workflow pass. Every step of `.github/workflows/ci.yml`
  was run this way in order, on the final commit.
- **Exit codes** 0, 1, 2, 3 and 4 are each asserted end to end for the commands that
  produce them (exit 5 is the internal-error path and has no fixture).
- **On GitHub Actions**, on `ubuntu-latest` with Blood installed by its own installer:
  the workflow's nine steps pass (`ci.yml`: Clang, Blood, types and effects, tests,
  lint, build, and the command line against the fixtures).
- **The repository's history**: every commit is authored and committed under the
  GitHub no-reply address, and an accidentally committed core dump (the memory of a
  crashed test binary, holding the build machine's environment) was removed from every
  commit before the repository was made public.
- **Against the compiler, on a real project with 16 locked dependencies** (`csv`,
  `config`, `bsqlite`, `sql`, `mcp.stdio`, `tree_sitter`, `tls.awslc`, `http`, `quic`
  and their transitive packages): the lock and manifest reading agrees with
  `blood --json pkg info` for all 16 packages on version, hash, path, url, caps and
  `allow_ffi`; the `needs` rows agree with the compiler's `pkg.sig` for all 530 public
  definitions that have one. Scripts: `scripts/check_against_compiler.py`,
  `scripts/check_needs_against_sig.py`.
- **Real packages, checked by hand** against their sources: `schedule` declares exactly
  nine `std.sys.Clock` rows and nothing else; `quic` needs `Native`, `Net`, `Clock` and
  `Poll` and never `Fs`, although it is granted `.Fs`; `tls.io` reaches native code
  only indirectly, through the `tls.awslc.Live` layer of `tls.Tls`.
- **Hiding attempts** in the fixtures: `needs { .. }` inside a doc comment, a line
  comment, a plain, raw, block, interpolated and C string, and a character literal, none
  of which counts; the cap-free timer, which does; FFI through a manifest block and an
  `extern service`; a composite layer; a recursive layer; a cycle between services; a
  package declaring more than its grant.
- **Malformed input**: unknown manifest, lock and policy fields, a bad capability word,
  a lock from another schema, an unterminated string, an oversized file, a file that is
  not UTF-8, a FIFO, a symlink, 20,000 nested interpolations and 200,000 nested
  brackets: every one is either refused (exit 3) or reported unknown (exit 4); none
  crashes the tool or is reported as safe.
- **Determinism**: two scans of the same project produce identical bytes, and no
  absolute path appears in the output.
- **Trying to fool it.** Each route below was written as a package and given to the
  compiler as an external dependency; what it accepts is kept as
  `fixtures/apps/tricks`, with an end-to-end test.

  | Route | Result |
  |---|---|
  | A closure that needs `Net` | charged by the compiler to the enclosing function; the row is read |
  | A trait impl method, or a service operation, with a `needs` row | refused by the compiler ("traits are strictly pure") |
  | A generic function | cannot carry a `needs` row of its own; nothing to hide |
  | `provide { std.sys.Net.Live }` inside a function | refused without `needs { std.sys.Net }` |
  | The same in the entry point of a fetched package | refused outright (`service_wiring`); calling a package's `main` is refused too |
  | A standard-library extern service other than `Libc` (`std.os.Argv`, ...) | charged as native code, needs `allow_ffi`; reported by name |
  | A manifest claiming `caps` beyond the grant | `blood pkg lock` refuses (`CapEscalation`); bloodaudit reports it |
  | A manifest claiming `trust: .Std` | discarded by the compiler for fetched packages |
  | Cap-free counters (`std.perf.steps`, `thread_id`, `heap_allocs`) | listed as implicit; `allow_timer: false` refuses them |
  | A third-party deriver (`@derive(http.Api)`) | named in the report; no "unused grant" claim for that package |

  No route produced a false safe verdict.

## Found and fixed by this verification

Eleven defects that the unit tests alone did not catch: a comparison `a < b` read as a
generic argument list (made every file of `schedule` unknown); bare call names never
matched to definitions in `why`; `beyond_grant` counting indirect access; `Ffi` beyond a
grant ignoring `allow_ffi`; an `allow_ffi` policy still raising `cap_not_allowed`;
`package.blood` read as source code; dependencies of fetched packages treated as
workspace members; raw identifiers and byte escapes unlexable; `provide { Layer(args) }`;
namespace-qualified declarations named wrongly; cycles and layer-less services reported
as unknown. Also from the attacker review: control characters in file names are no
longer printed, and a manifest `src` that leaves the package is refused.

From the second round (trying to fool it, and running it on the real project again):

- The twelve extern services of the standard library other than `Libc` were not
  recognised: a package needing `std.os.Argv` was reported as unresolved rather than as
  native code. Now classified by name.
- `allow_timer: false` passed a package reading `std.perf.steps`, a counter that serves
  as a clock. The rule now covers every counter.
- `@derive(Copy)` and `@derive(Eq)`, the compiler's own derives, were taken for
  third-party code generation. That named them in a note on nearly every package and
  suppressed the "granted but unused" claim everywhere.
- A package naming `std.sys.TlsRoots` was told its `.Fs` grant was unused, although
  `.Fs` is what confers that service.
- The per-definition evidence of access through a service was incomplete: an entry
  was dropped whenever an earlier one had the same capability, service and layer,
  whoever it came from, and entries found one service further down were filed under
  the layer's name. Of `http`'s 335 definitions that reach a capability through a
  service, 3 were on record; the route to native code through `tls.Tls` was shown for
  57 definitions instead of 306. The set of capabilities was right throughout, which
  is why every earlier check passed. One entry is now kept per definition, and `why`
  names the layer and its package for each.
- The human output printed one `indirect` line per definition without saying which
  definition, and one native source per build target. Lines are now grouped with the
  number of definitions behind them, and native lists hold each name once.
- The note on a package with an entry point did not say that the compiler refuses a
  fetched package's entry point a system layer, which it does.

## Not tested

- Actions on a *private* repository: GitHub refused to start any job on this account
  for billing reasons while the repository was private, so the workflow has only run
  on the public repository.
- **Any compiler other than Blood 0.0.28**, on which every rule was established.
- Windows and macOS: only Linux on x86_64 was used.
- A remote `.Git` dependency: the reader handles the shape, and the fooling experiments
  locked and checked a local git-backed package, but no package fetched from a remote
  repository was audited.
- A tampered package cache (sources that do not match the lock's hash). The report
  would describe the tampered sources as the declared view; the granted view comes from
  the lock and is unaffected.
- Large real projects: the biggest audited project has 16 dependencies and 192 source
  files in one package; nothing with thousands of packages was tried.

## Limits worth knowing before relying on it

The declared view is an upper bound read from text: it cannot see generated code, and
what native code does is unknown by construction. A dependency whose sources are not in
the package cache is `UNKNOWN`, and so is anything the lexer cannot read; the tool
exits 4 rather than guessing. The baseline is the trust anchor for `diff`: review it
like code. The compiler's rules are those of a pre-alpha language and will change;
`RESEARCH.md` records exactly which version was observed, and `scan` marks a project
that pins another toolchain. The claims bloodaudit makes about grants are deliberately
narrow: "unused" means no `needs` row, no derived service the package names and no
recognised deriver accounts for the grant, and it is never made for a package with
native code.

## Decisions made along the way

- A cycle between services and a layer that needs the service it implements are
  followed once, not reported unknown: the access through a service is the union over
  its layers and is well defined.
- A service that no layer in the closure implements is a demand, not unknown access.
- `scan` exits 1 only when a dependency's own declarations exceed its grant; indirect
  access is reported but is not a finding, because the compiler does not refuse it.
  `check` is the command that judges indirect access.
- A `.Path` dependency may contain `..`, as the language guide documents; absolute
  paths are never followed.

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
| `src/*_tests.blood` | 121 tests: unit, property (`std.Tape` seeds) and end-to-end with captured output |
| `fixtures/` | 12 fake packages and 15 audited projects, with `README.md` stating what each must produce |
| `scripts/` | Fixture generator and two differential checks against the compiler |
| `README.md`, `DESIGN.md`, `RESEARCH.md`, `LICENSE`, `.github/workflows/ci.yml`, `examples/` | Documentation, MIT license, CI, three policies |

Lines of Blood: about 5,500 in `src/` (1,700 of them tests).

## Tested, and the result

- `blood check` clean; `blood test`: **121 passed, 0 failed**; `blood lint`: **0 findings**.
- **Exit codes** 0, 1, 2, 3 and 4 are each asserted end to end for the commands that
  produce them (exit 5 is the internal-error path and has no fixture).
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

## Not tested

- The GitHub Actions workflow was written but not run.
- Windows and macOS.
- A real `.Git` dependency: the reader handles the shape and no first-party package
  uses it, so nothing exercised it end to end.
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
`RESEARCH.md` records exactly which version was observed.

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

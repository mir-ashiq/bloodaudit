# bloodaudit

**What can each dependency of your Blood project do? And what did the last upgrade add?**

`bloodaudit` reads a Blood project and reports, for every package it depends on, which
host capabilities the package is *granted* (what `package.blood` and `package.lock` let
it use) and which its code actually *declares* through `needs { .. }`, including access
it reaches indirectly through a service it asks your code to provide. It compares a
project against a saved baseline, and fails CI when a dependency exceeds a policy.

It does this by reading files. It never runs the compiler, a build step, or any code
from the audited project or its dependencies.

```
$ bloodaudit scan --cache fixtures/cache fixtures/apps/basic
bloodaudit scan: basic 0.1.0
packages: 6 (5 dependencies, 1 audited package and workspace members)
complete: yes

PACKAGE             KIND         GRANTED      DECLARED   FLAGS
basic 0.1.0         root         (unlimited)  .Fs        UNLIMITED, main
netprobe 0.1.0      direct       .Net         .Net
quiet 1.0.0         direct       (none)       (none)
relay 1.0.0         direct       (none)       .Fs        indirect
composite 1.0.0     direct       .Env .Clock  .Env .Clock
hosts 1.0.0         direct       .Fs .Net .Process .Env .Stdio .Tty .Clock .Random  ...  fs+net
...
$ bloodaudit why relay Fs --cache fixtures/cache fixtures/apps/basic
FOUND [layer]  relay.save  relay.blood:16
    needs    Store
    chain    relay.save -> needs Store -> via layer basic.Disk -> Fs
```

`relay` is granted nothing, yet its `save` function can write files: it asks its caller
for a `Store`, and the app's own `Disk` layer of `Store` needs `std.sys.Fs`. The lock's
`caps` cannot express that, because the authority is the caller's. bloodaudit can.

## Install

You need Blood 0.0.28 and a C compiler (Blood links with one). From a checkout:

```
blood build -o bloodaudit
./bloodaudit --version
```

Put the binary on your `PATH`. There is no package yet; the tool is one Blood package
with no dependencies outside the standard library.

## Commands

| Command | What it does | Exit 0 | Exit 1 |
|---|---|---|---|
| `scan [PATH] [--json]` | Every package with granted and declared capabilities | report complete | a package declares access beyond its grant |
| `why <PACKAGE> <CAPABILITY> [PATH]` | The `needs` rows, layers and call paths by which a package reaches a capability | not reached | reached |
| `diff --baseline FILE [PATH] [--json]` | Compares with a baseline written by `scan --json` | nothing added | new access |
| `check --policy FILE [PATH] [--json]` | Judges every dependency against a policy file | policy holds | violations |

`PATH` is the project directory (default `.`). `--cache DIR` says where fetched packages
live (`BLOOD_PKG_CACHE`, else `~/.cache/blood/v1/pkgs`); a dependency whose sources are
not there is reported `UNKNOWN`, never as safe.

`CAPABILITY` is one of `Fs Net Process Env Stdio Tty Clock Random Db Scheduler`, `ffi`
(native code) or `timer` (`std.perf.now_ns`, which the compiler accepts with no
capability at all).

### Exit codes

| Code | Meaning |
|---|---|
| 0 | ok |
| 1 | findings: access beyond a grant, a reached capability, new access, policy violations |
| 2 | usage error |
| 3 | input error: a manifest, lock, policy or baseline file is missing, unreadable or malformed |
| 4 | inconclusive: the analysis is incomplete, so no verdict is possible |
| 5 | internal error in bloodaudit; please report it |

Exit 4 always wins over exit 1: a report that could not be completed must not be read
as a clean bill of health just because the part that was analyzed looked fine.

### Baselines

```
bloodaudit scan --json > bloodaudit-baseline.json      # commit this
git pull && blood pkg update
bloodaudit diff --baseline bloodaudit-baseline.json
```

`diff` names every change: `package_added`, `version_changed`, `granted_caps_added`,
`declared_caps_added`, `indirect_caps_added`, `implicit_added`, `ffi_started`,
`allow_ffi_enabled`, `callbacks_added`, `unlimited_started`, and the removals. A
baseline written for another project, with another schema, or with keys this version
does not know is refused (exit 3).

### Policies

A policy is a Blood data expression, like `package.blood`. Unknown fields are errors,
so a misspelling cannot weaken it. See `examples/`.

```
Audit {
    max_caps: [.Clock]              // what any dependency may hold
    allow_ffi: false                 // native code
    allow_timer: false               // std.perf.now_ns
    allow_unlimited: false           // local packages without caps
    fail_on_unknown: true            // exit 4 when a package could not be analyzed
    include_tests: false             // judge test-only dependencies too
    deps: [Dep { name: "http", caps: [.Clock, .Fs, .Net] }]   // exceptions by name
}
```

Rules: `cap_not_allowed`, `ffi_not_allowed`, `callbacks_not_allowed`,
`timer_not_allowed`, `unlimited_not_allowed`. The audited package and workspace members
are your own code and are never judged.

### JSON

Every command takes `--json`. The report is the same data the human output shows, plus
`declared.rows`: every definition with a `needs` row, its file and line, so a finding
can be checked against the source. Lists are sorted and no absolute path, time or
environment value appears, so two runs on the same project produce the same bytes.

## What it can and cannot detect

**Detects:** host capabilities a dependency's code requires (`std.sys.Fs`, `Net`,
`Process`, `Env`, `Stdio`, `Tty`, `Clock`, `Random`, `Db`, `std.tasks.Tasks`), the
`std.sys.Host` bundle, `std.os.Libc` and `std.Unsafe`, `extern service` declarations,
`ffi:` blocks with their symbols, C sources, libraries and archives, native callbacks a
grant allows, the cap-free timer, access through a service the dependency asks its
caller to provide (resolved through every layer of that service in the whole dependency
closure), packages that declare more than they are granted (which the compiler refuses),
and packages that could not be analyzed.

**Cannot detect:** what native code does; capabilities used only through code generation
or macros; access through a service no layer in the closure implements (reported as a
*demand*, with no capability); a dependency whose sources were never fetched; what
happens at runtime inside the layers *you* write, except that their `needs` are read
like any other source; timing or side channels; or anything in a package whose files
bloodaudit cannot read, which is why those packages are `UNKNOWN`. The call paths in
`why` are matched by name and are an upper bound.

`DESIGN.md` has the full threat model and the list with reasons.

## Development

```
blood check                 # types and effects
blood test                  # unit, property and end-to-end tests
blood lint                  # warnings fail; the tree is clean
python3 scripts/make_fixtures.py                       # regenerate fixtures/
python3 scripts/check_against_compiler.py PROJECT      # lock and manifests vs the compiler
python3 scripts/check_needs_against_sig.py PROJECT     # needs rows vs pkg.sig
```

The last two scripts run `blood` on a real project to confirm that bloodaudit reads
what the compiler reads; bloodaudit itself never does. On the 16 first-party packages
of the test project both report zero differences.

`fixtures/README.md` lists every fixture and what bloodaudit must report for it.

## License

MIT. Blood is pre-alpha and so is this; the compiler's rules are documented in
`RESEARCH.md` as observed in 0.0.28.

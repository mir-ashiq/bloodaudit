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
(native code), `timer` (`std.perf.now_ns`) or another observation a scan lists as
implicit: `thread_id`, `heap_counters`, `step_counter`, `platform`. The compiler accepts
those calls with no capability at all, so no grant shows them.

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
    allow_timer: false               // std.perf.now_ns and the thread-id, allocation and step counters
    allow_unlimited: false           // local packages without caps
    fail_on_unknown: true            // exit 4 when a package could not be analyzed
    include_tests: false             // judge test-only dependencies too
    deps: [Dep { name: "http", caps: [.Clock, .Fs, .Net] }]   // exceptions by name
}
```

Rules: `cap_not_allowed`, `ffi_not_allowed`, `callbacks_not_allowed`,
`timer_not_allowed`, `unlimited_not_allowed`. The audited package and workspace members
are your own code and are never judged. `timer_not_allowed` covers every counter that can
serve as a coarse clock; the platform is a constant of the binary and never violates.

### JSON

Every command takes `--json`. The report is the same data the human output shows, plus
`declared.rows`: every definition with a `needs` row, its file and line, so a finding
can be checked against the source. Lists are sorted and no absolute path, time or
environment value appears, so two runs on the same project produce the same bytes.

## What it can and cannot detect

**Detects:** host capabilities a dependency's code requires (`std.sys.Fs`, `Net`,
`Process`, `Env`, `Stdio`, `Tty`, `Clock`, `Random`, `Db`, `std.tasks.Tasks`), the
`std.sys.Host` bundle, `std.os.Libc`, `std.Unsafe` and every other extern service of the
standard library (`std.os.Argv`, `std.sys.ProcSys`, ...), all of which the compiler
charges as native code; `extern service` declarations of the package itself; `ffi:`
blocks with their symbols, C sources, libraries and archives; native callbacks a grant
allows; a manifest that claims more than its grant; the observations that need no
capability (the clock, the thread id, allocation and step counters, the platform); the
derivers a package applies, named in the report; access through a service the dependency
asks its caller to provide, resolved through every layer of that service in the whole
dependency closure; packages that declare more than they are granted (which the compiler
refuses); and packages that could not be analyzed.

**Grants nothing uses.** `scan` marks a package `over-granted` when its grant holds a
capability that no `needs` row names and no derived service it names needs
(`std.sys.TlsRoots`, for example, is conferred by `.Fs`). No such claim is made for a
package that runs native code or applies another deriver. The compiler may still demand
a grant when locking, so treat `unused` as a question for the package's maintainer, not
as a safe removal.

**Ways of hiding access that do not work.** Each was written against the 0.0.28 compiler
and is kept as a fixture (`fixtures/apps/tricks`):

- a closure that needs a capability: the compiler charges it to the enclosing function,
  whose `needs` row bloodaudit reads;
- a trait or a generic function: the compiler refuses `needs` on an impl method and on a
  service operation, so a dependency reaches a capability only through its own rows or
  through a service, and bloodaudit follows both;
- providing a system layer inside the package (`provide { std.sys.Net.Live }`): refused
  without a `needs` row for that system service, and refused outright in the entry point
  of a fetched package;
- a standard-library extern service other than `Libc`: charged as native code, so it
  needs `allow_ffi`, and reported by name;
- a manifest that claims a wider `caps` than the grant: the compiler refuses to lock
  the project (`CapEscalation`), and bloodaudit reports it the same way.

**Cannot detect:** what native code does; what a deriver generates (every deriver is
named; for any deriver other than the compiler's own trait derives — `Copy, Eq, Ord,
Hash, Show, Default` — bloodaudit withholds its "granted but unused" claim, because
generated code may use a grant without a `needs` row); access through a
service no layer in the closure implements (reported as a *demand*, with no capability);
a dependency whose sources were never fetched; what happens at runtime inside the layers
*you* write, except that their `needs` are read like any other source; a dependency that
you run as a program of its own (its entry point can use its grant without a `needs`
row; such packages are marked `main`); timing or side channels; or anything in a package
whose files bloodaudit cannot read, which is why those packages are `UNKNOWN`. The call
paths in `why` are matched by name and are an upper bound.

**Verified against Blood 0.0.28 only.** Every rule bloodaudit applies was established by
running that compiler and reading its `pkg.sig`: which service is charged as which
capability, that a closure's need is charged to its enclosing function, that an extern
service needs `allow_ffi`, that a fetched package's manifest cannot widen its grant.
Another version may change any of them, and bloodaudit cannot tell, because it never
runs the compiler. When a project pins another `toolchain`, `scan` says so under the pin.

**Tested on Linux x86_64 only.** Windows and macOS are untested (path handling and the
default cache location `~/.cache/blood/v1/pkgs` assume POSIX paths). Dependencies
fetched from git are read like any other package once they are in the cache, but the
test suite fetches none. bloodaudit does not re-verify that the files under the package
cache match the lock's `hash`.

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

`fixtures/README.md` lists every fixture and what bloodaudit must report for it,
including `fixtures/apps/tricks`, a dependency that tries every way of hiding access
the compiler accepts.

## License

MIT. Blood is pre-alpha and so is this; the compiler's rules are documented in
`RESEARCH.md` as observed in 0.0.28.

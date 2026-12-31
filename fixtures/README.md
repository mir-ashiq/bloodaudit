# Fixtures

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

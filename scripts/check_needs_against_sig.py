#!/usr/bin/env python3
"""Development check: compare bloodaudit's `needs` rows with the compiler's own
signature dump (`share/skill/pkg.sig`, written by the compiler for every first-party
package).

For every package of the audited project that appears in pkg.sig, each `fn` or `layer`
the compiler lists with a `needs { .. }` row must have a row in bloodaudit's report
with the same set of names, and bloodaudit must not report a row for a definition the
compiler lists without one. Run from the project root:

    python3 scripts/check_needs_against_sig.py /path/to/project [path/to/pkg.sig]

Exit status 0 when every public definition agrees, 1 otherwise. Differences are
printed; a difference is a bug in bloodaudit's extractor unless the definition lives
in a file the package excludes (`unloaded`) or in a test file.
"""
import glob
import json
import os
import re
import subprocess
import sys

ROW = re.compile(r'^(fn|layer)\s+(\S+?)(?:\(.*?\))?(?:\s*:\s*\S+)?(?:\s*->\s*[^{]*?)?\s*(?:needs\s*\{([^}]*)\})?(?:\s*fails\s*\{[^}]*\})?\s*$')


def catalog(text):
    """Every first-party package name, from the header comment's list."""
    header = []
    for line in text.splitlines():
        if not line.startswith("#"):
            break
        header.append(line)
    return set(re.findall(r"[a-z][a-z0-9_.]*", " ".join(header)[len("# Every public definition"):]))


def parse_sig(text, packages):
    """(kind, qualified name) -> set of needs names, for every definition."""
    rows = {}
    for line in text.splitlines():
        m = re.match(r'^(fn|layer)\s+([\w.#]+)', line)
        if not m:
            continue
        kind, name = m.group(1), m.group(2)
        needs = re.search(r'\bneeds\s*\{([^}]*)\}', line)
        names = set(n.strip() for n in needs.group(1).replace(",", " ").split()) if needs else set()
        rows[(kind, name)] = names
    return rows


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    project = sys.argv[1].rstrip("/")
    sig = sys.argv[2] if len(sys.argv) > 2 else glob.glob(os.path.expanduser(
        "~/.blood/toolchains/*/share/skill/pkg.sig"))[-1]
    report = json.loads(subprocess.run(["./bloodaudit", "scan", "--json", project],
                                       capture_output=True, text=True).stdout)
    packages = {p["name"]: p for p in report["packages"] if not p["local"]}
    text = open(sig).read()
    sig_rows = parse_sig(text, set(packages))
    all_packages = catalog(text)
    # The full catalog, early packages included, tells `mcp.events.*` from `mcp`'s own code.
    search = subprocess.run(["blood", "pkg", "search"], capture_output=True, text=True).stdout
    all_packages |= set(re.findall(r"^([a-z][a-z0-9_.]*)\s", search, re.M))
    bad = 0
    compared = 0
    for (kind, name), needs in sorted(sig_rows.items()):
        # The package is the longest first-party package name that prefixes the
        # definition's name (`tls.io.Wire.close` belongs to `tls.io`, not to `tls`), and
        # the definition is compared only when that package is in the audited project.
        owner = max((n for n in all_packages | set(packages) if name.startswith(n + ".")), key=len, default=None)
        if owner is None or owner not in packages:
            continue
        # A sub-package no catalog lists (`http.h3.*` under `http`) is not the audited
        # package's own definition: the segment after the owner names it.
        rest = name[len(owner) + 1:].split(".")
        if len(rest) >= 3 and rest[0][:1].islower():
            continue
        pkg = owner
        p = packages[pkg]
        if p["declared"]["status"] != "ok":
            continue
        mine = [r for r in p["declared"]["rows"] if r["def"] == name]
        if not mine and not needs:
            continue  # the compiler lists no needs and bloodaudit lists no row: agreement
        compared += 1
        if not mine:
            print(f"{kind} {name}: compiler needs {sorted(needs)}, bloodaudit has no row")
            bad += 1
            continue
        got = set(mine[0]["needs"])
        if got != needs:
            print(f"{kind} {name}: compiler needs {sorted(needs)} bloodaudit {sorted(got)} ({mine[0]['file']}:{mine[0]['line']})")
            bad += 1
    print(f"{len(sig_rows)} public definitions in pkg.sig for {len(packages)} packages, {compared} with needs, {bad} differences")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

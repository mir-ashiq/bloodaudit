#!/usr/bin/env python3
"""Development check: compare bloodaudit's reading of a project's lock and manifests
with the compiler's own (`blood --json pkg info NAME`).

bloodaudit itself never runs the compiler; this script does, once, while developing
it, to confirm that the two readers agree on every package's version, source hash,
path, granted capabilities and allow_ffi. Run from the project root:

    python3 scripts/check_against_compiler.py /path/to/project

Exit status 0 when every package agrees, 1 otherwise. Requires `blood` on PATH.
"""
import json
import re
import subprocess
import sys

ORDER = ["Fs", "Net", "Process", "Env", "Stdio", "Tty", "Clock", "Random", "Db", "Scheduler"]


def canon(caps):
    return sorted(caps, key=ORDER.index)


def main():
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    project = sys.argv[1].rstrip("/")
    lock = open(project + "/package.lock").read()
    names = re.findall(r'^\s*name:\s*"([^"]+)"', lock, re.M)
    report = json.loads(subprocess.run(["./bloodaudit", "scan", "--json", project],
                                       capture_output=True, text=True).stdout)
    mine = {p["name"]: p for p in report["packages"]}
    bad = 0
    for name in names:
        info = json.loads(subprocess.run(["blood", "--json", "pkg", "info", name],
                                         capture_output=True, text=True, cwd=project).stdout)
        if not info.get("ok"):
            print(f"{name}: compiler: {info.get('message')}")
            bad += 1
            continue
        p = mine.get(name)
        if p is None:
            print(f"{name}: bloodaudit has no such package")
            bad += 1
            continue
        checks = {
            "version": (p["version"], info["version"]),
            "hash": (p["source"]["hash"], info["source"].get("hash", "")),
            "path": (p["source"]["path"], info["source"].get("path", "")),
            "url": (p["source"]["url"], info["source"].get("url", "")),
            "caps": (canon(p["granted"]["caps"]), canon(info["caps"])),
            "allow_ffi": (p["granted"]["allow_ffi"], info["allow_ffi"]),
        }
        for field, (a, b) in checks.items():
            if a != b:
                print(f"{name}.{field}: bloodaudit={a!r} compiler={b!r}")
                bad += 1
    print(f"{len(names)} packages compared, {bad} differences")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

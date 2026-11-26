#!/usr/bin/env python3
"""lockwhy: say exactly why `npm ci` would reject package.json + package-lock.json, without installing anything."""
import argparse
import json
import re
import sys

__version__ = "0.1.0"

SECTIONS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")

# ---------- a small semver range checker (npm semantics for the common cases) ----------
_V = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$")


def parse_version(s):
    m = _V.match(s.strip())
    if not m:
        return None
    pre = m.group(4)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), tuple(pre.split(".")) if pre else ())


def _pre_key(pre):
    # a version without prerelease sorts after one with it
    if not pre:
        return (1,)
    return (0,) + tuple((0, int(p)) if p.isdigit() else (1, p) for p in pre)


def cmp_version(a, b):
    ka, kb = (a[0], a[1], a[2], _pre_key(a[3])), (b[0], b[1], b[2], _pre_key(b[3]))
    return (ka > kb) - (ka < kb)


_PART = r"(\d+|[xX*])"
_PARTIAL = re.compile(r"^v?" + _PART + r"(?:\." + _PART + r"(?:\." + _PART + r"(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?)?)?$")


def _partial(s):
    m = _PARTIAL.match(s.strip())
    if not m:
        return None
    nums = []
    for g in m.groups()[:3]:
        nums.append(None if g is None or g in "xX*" else int(g))
    return nums, m.group(4)


def _bound(nums, pre, op):
    """Turn a partial version with an operator into comparators [(op, version)]."""
    major, minor, patch = nums
    if major is None:
        return []  # matches anything
    lo = (major, minor or 0, patch or 0, tuple(pre.split(".")) if pre else ())
    if op in ("", "="):
        if minor is None:
            return [(">=", (major, 0, 0, ())), ("<", (major + 1, 0, 0, ("0",)))]
        if patch is None:
            return [(">=", (major, minor, 0, ())), ("<", (major, minor + 1, 0, ("0",)))]
        return [("=", lo)]
    if op == ">":
        if minor is None:
            return [(">=", (major + 1, 0, 0, ()))]
        if patch is None:
            return [(">=", (major, minor + 1, 0, ()))]
        return [(">", lo)]
    if op == ">=":
        return [(">=", lo)]
    if op == "<":
        return [("<", lo)]
    if op == "<=":
        if minor is None:
            return [("<", (major + 1, 0, 0, ("0",)))]
        if patch is None:
            return [("<", (major, minor + 1, 0, ("0",)))]
        return [("<=", lo)]
    if op == "~":
        if minor is None:
            return [(">=", (major, 0, 0, ())), ("<", (major + 1, 0, 0, ("0",)))]
        return [(">=", lo), ("<", (major, minor + 1, 0, ("0",)))]
    if op == "^":
        if minor is None:
            return [(">=", (major, 0, 0, ())), ("<", (major + 1, 0, 0, ("0",)))]
        if patch is None:
            if major > 0:
                return [(">=", (major, minor, 0, ())), ("<", (major + 1, 0, 0, ("0",)))]
            return [(">=", (major, minor, 0, ())), ("<", (major, minor + 1, 0, ("0",)))]
        if major > 0:
            return [(">=", lo), ("<", (major + 1, 0, 0, ("0",)))]
        if minor > 0:
            return [(">=", lo), ("<", (major, minor + 1, 0, ("0",)))]
        return [(">=", lo), ("<", (major, minor, patch + 1, ("0",)))]
    return None


def _comparators(chunk):
    chunk = chunk.strip()
    hy = re.match(r"^(\S+)\s+-\s+(\S+)$", chunk)
    if hy:
        a, b = _partial(hy.group(1)), _partial(hy.group(2))
        if not a or not b:
            return None
        return _bound(a[0], a[1], ">=") + _bound(b[0], b[1], "<=")
    chunk = re.sub(r"(>=|<=|>|<|=|~>|~|\^)\s+", r"\1", chunk)
    out = []
    for tok in chunk.split():
        m = re.match(r"^(>=|<=|>|<|=|~>|~|\^)?(.+)$", tok)
        op = m.group(1) or ""
        op = "~" if op == "~>" else op
        p = _partial(m.group(2))
        if not p:
            return None
        b = _bound(p[0], p[1], op)
        if b is None:
            return None
        out += b
    return out


def satisfies(version, rng):
    """True/False, or None when the range is not a plain semver range (tags, urls, aliases)."""
    v = parse_version(version)
    if v is None:
        return None
    rng = rng.strip()
    if rng in ("", "*", "x", "X"):
        return not v[3]
    alts = [a for a in rng.split("||")]
    anyknown = False
    for alt in alts:
        comps = _comparators(alt) if alt.strip() else []
        if comps is None:
            return None
        anyknown = True
        ok = True
        for op, cv in comps:
            c = cmp_version(v, cv)
            if not ((op == "=" and c == 0) or (op == ">" and c > 0) or (op == ">=" and c >= 0) or (op == "<" and c < 0) or (op == "<=" and c <= 0)):
                ok = False
                break
        # a prerelease only satisfies a range that names a prerelease on the same x.y.z
        if ok and v[3] and not any(cv[3] and cv[:3] == v[:3] for _, cv in comps):
            ok = False
        if ok:
            return True
    return False if anyknown else None


def is_registry_range(spec):
    s = spec.strip()
    if re.match(r"^[a-z][a-z0-9+.-]*:", s, re.I) or "/" in s:  # npm:, git+, file:, workspace:, github user/repo
        return False
    return not re.match(r"^[A-Za-z][A-Za-z0-9._-]*$", s)  # dist-tags like "latest" or "next"


# ---------- the check ----------
def check(pkg, lock):
    """Return (problems, notes). Each problem is a dict with kind, name, message."""
    problems, notes = [], []
    version = lock.get("lockfileVersion")
    packages = lock.get("packages")
    if not isinstance(packages, dict):
        notes.append("lockfileVersion %s has no \"packages\" map (npm 6 or older lock). Only lockfileVersion 2 and 3 are checked." % version)
        return problems, notes
    root = packages.get("", {})
    if pkg.get("workspaces"):
        notes.append("This project uses workspaces. Only the root package is checked; workspace packages are not.")
    if pkg.get("name") != root.get("name") and pkg.get("name") and root.get("name"):
        notes.append("Package name differs: package.json %r, lock root %r." % (pkg.get("name"), root.get("name")))
    for sec in SECTIONS:
        want = pkg.get(sec) or {}
        have = root.get(sec) or {}
        for name, rng in want.items():
            if name not in have:
                problems.append({"kind": "missing-in-lock-root", "name": name, "message": "%s: %s@%s is in package.json but not in the lock file's root entry." % (sec, name, rng)})
            elif have[name] != rng:
                problems.append({"kind": "range-changed", "name": name, "message": "%s: %s is %r in package.json but %r in the lock file." % (sec, name, rng, have[name])})
        for name, rng in have.items():
            if name not in want:
                problems.append({"kind": "extra-in-lock-root", "name": name, "message": "%s: %s@%s is in the lock file but no longer in package.json." % (sec, name, rng)})
    # does the installed entry satisfy the range?
    seen = set()
    for sec in SECTIONS:
        for name, rng in (pkg.get(sec) or {}).items():
            if (name, rng) in seen:
                continue
            seen.add((name, rng))
            entry = packages.get("node_modules/" + name)
            if entry is None:
                if sec in ("optionalDependencies", "peerDependencies"):
                    continue  # may legitimately be absent
                problems.append({"kind": "not-installed-in-lock", "name": name, "message": "%s@%s has no node_modules/%s entry in the lock file." % (name, rng, name)})
                continue
            if not is_registry_range(rng):
                notes.append("%s@%s is not a plain registry range (tag, URL, alias or path), so its version was not compared." % (name, rng))
                continue
            ver = entry.get("version")
            ok = satisfies(ver, rng) if ver else None
            if ok is False:
                problems.append({"kind": "version-out-of-range", "name": name, "message": "%s: lock has %s but package.json asks for %s." % (name, ver, rng)})
            elif ok is None:
                notes.append("Could not compare %s@%s against locked %s." % (name, rng, ver))
    return problems, notes


def main(argv=None):
    ap = argparse.ArgumentParser(prog="lockwhy", description="Explain why npm ci would say package.json and package-lock.json are not in sync.")
    ap.add_argument("package_json", nargs="?", default="package.json")
    ap.add_argument("package_lock", nargs="?", default="package-lock.json")
    ap.add_argument("--json", action="store_true", help="print machine-readable output")
    ap.add_argument("--version", action="version", version="lockwhy " + __version__)
    a = ap.parse_args(argv)
    try:
        with open(a.package_json, encoding="utf-8") as f:
            pkg = json.load(f)
        with open(a.package_lock, encoding="utf-8") as f:
            lock = json.load(f)
    except (OSError, ValueError) as e:
        print("lockwhy: %s" % e, file=sys.stderr)
        return 2
    problems, notes = check(pkg, lock)
    if a.json:
        print(json.dumps({"in_sync": not problems, "problems": problems, "notes": notes}, indent=2))
    else:
        if problems:
            print("Out of sync: %d problem%s. `npm ci` would fail. Run `npm install` to update the lock file." % (len(problems), "" if len(problems) == 1 else "s"))
            for p in problems:
                print("  - " + p["message"])
        else:
            print("In sync (for what lockwhy checks).")
        for n in notes:
            print("  note: " + n)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

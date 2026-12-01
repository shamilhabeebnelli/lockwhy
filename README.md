<p align="center"><img src="logo.svg" width="96" alt="lockwhy logo"></p>

# lockwhy

Tells you **why** `npm ci` says "package.json and package-lock.json are not in sync", before you push and wait for CI to fail. One Python file, no dependencies, nothing is installed and no network is used.

```
$ lockwhy
Out of sync: 5 problems. `npm ci` would fail. Run `npm install` to update the lock file.
  - dependencies: semver is '^7.6.0' in package.json but '~7.5.0' in the lock file.
  - dependencies: chalk@^4.0.0 is in package.json but not in the lock file's root entry.
  - devDependencies: is-odd@3.0.1 is in the lock file but no longer in package.json.
  - semver: lock has 7.5.4 but package.json asks for ^7.6.0.
  - chalk@^4.0.0 has no node_modules/chalk entry in the lock file.
```

(That output is from a real project edited by hand. `npm ci --dry-run` on the same folder reported the same root causes: `Missing: chalk@4.1.2 from lock file` and `Invalid: lock file's semver@7.5.4 does not satisfy semver@7.8.6`.)

## Use

```
python3 lockwhy.py                          # ./package.json and ./package-lock.json
python3 lockwhy.py path/package.json path/package-lock.json
python3 lockwhy.py --json                   # machine-readable
```

Exit code 0 means in sync for what is checked, 1 means problems found, 2 means a file could not be read. Handy as a pre-commit or CI step that runs before `npm ci`.

## What it checks

For `dependencies`, `devDependencies`, `optionalDependencies` and `peerDependencies` of the root package, in lockfileVersion 2 and 3 files:

- a dependency in package.json that is missing from the lock file's root entry
- a dependency still in the lock file but removed from package.json
- a range that differs between the two
- a locked version that does not satisfy the package.json range (own semver checker: `^ ~ x * >= < ||` and hyphen ranges, prerelease rules)
- a dependency with no `node_modules/<name>` entry in the lock file

## What it does not do

- It only checks the root package. `npm ci` also reports missing or invalid **transitive** packages; lockwhy will not list those, but fixing the root problems and running `npm install` regenerates them.
- Workspaces: only the root is checked, and a note says so.
- Ranges that are tags, URLs, git or `npm:` aliases are not compared. A note lists them instead of guessing.
- Lock files from npm 6 and older (no `packages` map) are not checked.
- It does not read yarn or pnpm lock files.

## Test

```
python3 -m unittest discover -s tests
```

## License

Fork-and-Use License (permission required to modify)

import json, os, subprocess, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import lockwhy as L

class Sat(unittest.TestCase):
    def test_table(self):
        cases = [("1.2.3", "^1.0.0", True), ("2.0.0", "^1.0.0", False), ("0.2.5", "^0.2.0", True), ("0.3.0", "^0.2.0", False),
                 ("0.0.3", "^0.0.3", True), ("0.0.4", "^0.0.3", False), ("1.2.9", "~1.2.3", True), ("1.3.0", "~1.2.3", False),
                 ("1.9.0", "1.x", True), ("2.0.0", "1.x", False), ("3.1.0", ">=3 <4", True), ("4.0.0", ">=3 <4", False),
                 ("1.0.0", "1.0.0 || 2.0.0", True), ("2.0.0", "1.0.0 || 2.0.0", True), ("3.0.0", "1.0.0 || 2.0.0", False),
                 ("1.5.0", "1.2.3 - 2.3.4", True), ("2.4.0", "1.2.3 - 2.3.4", False), ("1.0.0-beta.1", "^1.0.0", False),
                 ("1.0.0-beta.2", "^1.0.0-beta.1", True), ("5.0.0", "*", True), ("5.0.0", "", True), ("1.2.3", ">= 1.2.0", True),
                 ("18.2.0", "^18.0.0 || ^19.0.0", True), ("20.0.0", "^18.0.0 || ^19.0.0", False)]
        for v, r, want in cases:
            self.assertEqual(L.satisfies(v, r), want, (v, r))
    def test_unknown(self):
        self.assertIsNone(L.satisfies("1.0.0", "github:a/b"))
        self.assertFalse(L.is_registry_range("latest"))
        self.assertFalse(L.is_registry_range("npm:other@^1"))
        self.assertTrue(L.is_registry_range("^1.2.3"))

def lock(root, **pk):
    p = {"": root}
    p.update(pk)
    return {"lockfileVersion": 3, "packages": p}

class Check(unittest.TestCase):
    def test_in_sync(self):
        pkg = {"name": "a", "dependencies": {"x": "^1.0.0"}}
        probs, _ = L.check(pkg, lock({"name": "a", "dependencies": {"x": "^1.0.0"}}, **{"node_modules/x": {"version": "1.4.0"}}))
        self.assertEqual(probs, [])
    def test_each_kind(self):
        pkg = {"dependencies": {"new": "^1.0.0", "chg": "^2.0.0", "old": "^1.0.0"}, "devDependencies": {}}
        lk = lock({"dependencies": {"chg": "^1.0.0", "gone": "^1.0.0", "old": "^1.0.0"}},
                  **{"node_modules/old": {"version": "3.0.0"}, "node_modules/chg": {"version": "1.0.0"}})
        kinds = sorted(p["kind"] for p in L.check(pkg, lk)[0])
        self.assertEqual(kinds, ["extra-in-lock-root", "missing-in-lock-root", "not-installed-in-lock", "range-changed", "version-out-of-range", "version-out-of-range"])
    def test_old_lock(self):
        probs, notes = L.check({}, {"lockfileVersion": 1, "dependencies": {}})
        self.assertEqual(probs, []); self.assertTrue(notes)
    def test_non_registry_noted_not_failed(self):
        pkg = {"dependencies": {"g": "github:a/b"}}
        probs, notes = L.check(pkg, lock({"dependencies": {"g": "github:a/b"}}, **{"node_modules/g": {"version": "9.9.9"}}))
        self.assertEqual(probs, []); self.assertTrue(any("not a plain registry range" in n for n in notes))
    def test_optional_peer_may_be_absent(self):
        pkg = {"optionalDependencies": {"o": "^1.0.0"}, "peerDependencies": {"p": "^1.0.0"}}
        probs, _ = L.check(pkg, lock({"optionalDependencies": {"o": "^1.0.0"}, "peerDependencies": {"p": "^1.0.0"}}))
        self.assertEqual(probs, [])

class Cli(unittest.TestCase):
    def run_cli(self, pkg, lk, *extra):
        d = tempfile.mkdtemp()
        json.dump(pkg, open(os.path.join(d, "package.json"), "w")); json.dump(lk, open(os.path.join(d, "package-lock.json"), "w"))
        return subprocess.run([sys.executable, os.path.join(os.path.dirname(__file__), "..", "lockwhy.py"), *extra], cwd=d, capture_output=True, text=True)
    def test_exit_codes_and_json(self):
        r = self.run_cli({"dependencies": {"x": "^2.0.0"}}, lock({"dependencies": {"x": "^2.0.0"}}, **{"node_modules/x": {"version": "1.0.0"}}), "--json")
        self.assertEqual(r.returncode, 1); self.assertFalse(json.loads(r.stdout)["in_sync"])
        r = self.run_cli({}, lock({}))
        self.assertEqual(r.returncode, 0); self.assertIn("In sync", r.stdout)
    def test_missing_file(self):
        r = subprocess.run([sys.executable, os.path.join(os.path.dirname(__file__), "..", "lockwhy.py"), "/nonexistent.json"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)

if __name__ == "__main__":
    unittest.main()

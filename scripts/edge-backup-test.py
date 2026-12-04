#!/usr/bin/env python3
"""Renders the backup scripts and units with the instance's group_vars; runs the app-uid snapshot function against a tree
that mimics Docker's modes while a writer commits (root only; EDGE_BACKUP_TEST_REQUIRE_ROOT=1 turns a skip into a failure)."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import jinja2
import yaml

import instance
import tenant_test_vars
from child_env import child_env, isolate, caller_path, flag

isolate()  # in-process production code starts its children under the allow-list

tenant_test_vars.require_example()

ROOT = Path(__file__).resolve().parent.parent
APP_UID = 10001
AS_APP = f"setpriv --reuid={APP_UID} --regid={APP_UID} --clear-groups"
AS_APP_NO_GROUPS = AS_APP.split()
AS_APP_GROUP_ZERO = ["setpriv", f"--reuid={APP_UID}", f"--regid={APP_UID}", "--groups=0"]
OTHER_UID = 10002  # a tenant whose app runs as another uid
AS_ARG_UID = 'setpriv --reuid="$5" --regid="$5" --clear-groups'
SRC_DIR = "$vol_root/$1/_data"
# (Docker volume, database file, archive dir): each snapshotted as uid 10001 (the calls' fourth argument) by snapshot_as_app.
# The core's, written in the templates; the tenants' lines follow them, from the model (DATABASES below).
CORE_DATABASES = [("edge_authelia-data", "db.sqlite3", "authelia"), ("edge_lldap-data", "users.db", "lldap")]
APP_DATABASE = ("edge_ok-data", "ok.db", "ok")  # the root test's stand-in app: the example's tenant ok
SNAPSHOT_FN = [
    "snapshot_as_app() {",
    f'local src_dir="{SRC_DIR}" dir',
    'test -f "$src_dir/$2" || { echo "$3 database missing: $src_dir/$2" >&2; exit 1; }',
    'dir="$(mktemp -d "$snap/XXXXXX")"',
    'chown "$4:$4" "$dir"',
    "# shellcheck disable=SC2016  # $1-$5 expand in the inner sh",
    "unshare --mount --propagation private -- sh -c 'mount --bind \"$1\" \"$2\" && exec " + AS_ARG_UID
    + " sqlite3 \"$2/$4\" \".backup '\\''$3/$4'\\''\"' sh \"$src_dir\" \"$mnt\" \"$dir\" \"$2\" \"$4\"",
    "sqlite3 \"$dir/$2\" 'PRAGMA integrity_check;' | grep -qx ok",
    'mkdir -p "$work/$3"',
    'mv "$dir/$2" "$work/$3/"',
    'rmdir "$dir"',
    "}",
]


def load_vars():
    raw = {}
    for f in instance.edge_vars_files():
        raw.update(yaml.safe_load(f.read_text()) or {})
    env = jinja2.Environment(undefined=jinja2.StrictUndefined)
    def walk(v, ctx):  # edge_monitors' strings are templated where Ansible reads them
        if isinstance(v, str):
            return env.from_string(v).render(**ctx)
        return [walk(x, ctx) for x in v] if isinstance(v, list) else {k: walk(x, ctx) for k, x in v.items()} if isinstance(v, dict) else v

    resolved = dict(raw)
    for _ in range(10):  # values reference each other ("backup.{{ magicdns_base_domain }}")
        nxt = {k: walk(v, resolved) if k == "edge_monitors" or isinstance(v, str) else v for k, v in resolved.items()}
        if nxt == resolved:
            break
        resolved = nxt
    return resolved


V = tenant_test_vars.with_model(load_vars())
J = jinja2.Environment(undefined=jinja2.StrictUndefined)
TENANT_DATABASES = [(b["volume"], b["file"], b["tenant"]) for b in V["edge_tenant_model"]["backups"]]
DATABASES = CORE_DATABASES + TENANT_DATABASES


def render(text, vars=None):
    return J.from_string(text).render(**(V if vars is None else vars), ansible_managed="test")


BACKUP_RAW = (ROOT / "roles/backup/templates/edge-backup.sh.j2").read_text()
BACKUP = render(BACKUP_RAW)
VERIFY = render((ROOT / "roles/backup/templates/edge-backup-verify.sh.j2").read_text())
TASKS = yaml.safe_load((ROOT / "roles/backup/tasks/main.yml").read_text())
UNITS_TASK = next(t for t in TASKS if t.get("name") == "Systemd units")
UNITS = {i["name"]: render(i["content"]) for i in UNITS_TASK["loop"]}
GATUS = yaml.safe_load(render((ROOT / "roles/stack/templates/gatus-config.yaml.j2").read_text()))


def lines(text):
    return [ln.strip() for ln in text.splitlines()]


def snapshot_sections():
    """The rendered script's own lines: the temp-dir set-up (work=… through the chmod of $mnt) and the snapshot_as_app
    function (its definition through its closing brace)."""
    ls = BACKUP.splitlines()
    a0 = next(i for i, ln in enumerate(ls) if ln.startswith("work="))
    a1 = next(i for i, ln in enumerate(ls) if ln == 'chmod 0755 "$mnt"')
    b0 = next(i for i, ln in enumerate(ls) if ln == "snapshot_as_app() {")
    b1 = next(i for i, ln in enumerate(ls) if i > b0 and ln == "}")
    return "\n".join(ls[a0:a1 + 1]), "\n".join(ls[b0:b1 + 1])


def snapshot_fn():
    _, b = snapshot_sections()
    return lines(b)


def hours(interval):
    m = re.fullmatch(r"(\d+)([hm])", str(interval))
    return int(m.group(1)) / (1 if m.group(2) == "h" else 60)


class Structure(unittest.TestCase):
    def test_the_database_is_snapshotted_as_the_apps_uid(self):
        ls = lines(BACKUP)
        self.assertEqual(snapshot_fn(), SNAPSHOT_FN)
        calls = [ln for ln in ls if ln.startswith("snapshot_as_app ")]
        self.assertEqual(calls, [f"snapshot_as_app {v} {f} {d} {APP_UID}" for v, f, d in DATABASES])
        self.assertGreater(ls.index(calls[0]), ls.index("}"), "called after the definition")
        for vol, _, d in DATABASES:
            with self.subTest(d):
                for ln in ls:
                    if re.search(r"(^| )sqlite3 ", ln) and ("$src_dir" in ln or vol in ln):
                        self.assertIn(AS_ARG_UID + " sqlite3 ", ln)
                self.assertNotIn("docker", " ".join(ln for ln in ls if d in ln and "vol_root" not in ln))
        for gone in ("--groups=0", "dac_read_search", "caps"):
            self.assertNotIn(gone, BACKUP)
        self.assertIn('mnt="$(mktemp -d /run/edge-backup.XXXXXX)"', ls)
        self.assertIn('chmod 0755 "$mnt"', ls)
        self.assertTrue([ln for ln in ls if ln.startswith("trap ") and 'rmdir "$mnt"' in ln], "trap removes $mnt")
        self.assertIn('snap="$(mktemp -d)"', ls)
        self.assertIn('chmod 0711 "$snap"', ls)  # each call's own 0700 dir, owned by its uid, sits inside
        self.assertFalse([ln for ln in ls if ln.startswith("snap=") and "$work" in ln])
        self.assertTrue([ln for ln in ls if ln.startswith("trap ") and '"$work"' in ln and "snap" in ln], "trap removes $snap")
        self.assertNotIn("docker exec", BACKUP)

    def test_the_copy_is_integrity_checked_and_manifested(self):
        ls = lines(BACKUP)
        fn = snapshot_fn()
        check = "sqlite3 \"$dir/$2\" 'PRAGMA integrity_check;' | grep -qx ok"
        self.assertLess(fn.index(check), fn.index('mv "$dir/$2" "$work/$3/"'))
        manifest = [ln for ln in ls if "MANIFEST.sha256" in ln]
        self.assertEqual(len(manifest), 1)
        self.assertIn("find headscale " + " ".join(d for _, _, d in DATABASES) + " -type f", manifest[0])
        self.assertLess(ls.index(f"snapshot_as_app {' '.join(DATABASES[-1])} {APP_UID}"), ls.index(manifest[0]))
        header = next(ln for ln in BACKUP_RAW.splitlines()[:4] if ln.startswith("# ") and "->" in ln).lower()
        for _, _, d in CORE_DATABASES:
            self.assertIn(d, header)
        self.assertNotIn("Nightly", BACKUP_RAW)
        self.assertNotIn("notification.txt", BACKUP)
        self.assertNotIn("notification.txt", VERIFY)

    def test_the_drill_checks_the_restored_copy_and_prints_no_rows(self):
        ls = lines(VERIFY)
        sql = [ln for ln in ls if "sqlite3" in ln]
        self.assertEqual(len(sql), len(DATABASES), sql)
        manifest = next(i for i, ln in enumerate(ls) if "sha256sum -c MANIFEST.sha256" in ln)
        for (vol, db, d), ln in zip(DATABASES, sql):
            with self.subTest(d):
                named = f"{d} database" if (vol, db, d) in CORE_DATABASES else f"{d} database {db}"  # a tenant may list several files
                self.assertEqual(ln, f"sqlite3 \"$work/{d}/{db}\" 'PRAGMA integrity_check;' | grep -qx ok "
                                     f"|| {{ echo \"FAIL {named} integrity\"; exit 1; }}")
                self.assertLess(manifest, ls.index(ln))
                self.assertEqual(ls.count(f'echo "{named}: integrity ok"'), 1)
        for ln in (ln for ln in ls if "sqlite3" in ln or any(d in ln for _, _, d in DATABASES)):
            self.assertIsNone(re.search(r"select|\.dump|count|\.tables|\.schema", ln, re.I), ln)
        for needle in ("FAIL noise key differs", "persistent nodes missing", "restore drill OK"):
            self.assertIn(needle, VERIFY)

    def test_rendered_scripts_pass_shellcheck(self):
        if not shutil.which("shellcheck"):
            self.skipTest("shellcheck not installed")
        with tempfile.TemporaryDirectory() as d:
            # The verify script's existing `ls -1t` raises SC2012 (info); it is held to warnings.
            for name, text, severity in (("edge-backup", BACKUP, "style"), ("edge-backup-verify", VERIFY, "warning")):
                p = Path(d) / name
                p.write_text(text)
                r = subprocess.run(["shellcheck", "-s", "bash", "-S", severity, str(p)], capture_output=True, text=True, env=child_env())
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_the_timer_follows_the_schedule(self):
        self.assertEqual(V["backup_schedule"], "*-*-* 00,12:00:00 UTC")
        timer = lines(UNITS["edge-backup.timer"])
        self.assertIn(f"OnCalendar={V['backup_schedule']}", timer)
        self.assertIn("Persistent=true", timer)
        self.assertIn("RandomizedDelaySec=10m", timer)
        for unit in UNITS.values():
            self.assertNotIn("nightly", unit.split("[Unit]")[1].split("\n\n")[0].lower())
        if not shutil.which("systemd-analyze"):
            print("systemd-analyze not installed: calendar expansion not checked")
            return
        r = subprocess.run(["systemd-analyze", "calendar", "--iterations=4", V["backup_schedule"]],
                           capture_output=True, text=True, check=True, env=child_env())
        times = re.findall(r"(?:Next elapse|Iteration #\d+): \w+ \S+ (\d\d:\d\d:\d\d) UTC", r.stdout)
        self.assertEqual(sorted(set(times)), ["00:00:00", "12:00:00"], r.stdout)
        self.assertEqual(len(times), 4, r.stdout)

    def test_the_units_describe_every_database(self):
        for name, unit in UNITS.items():
            desc = next(ln for ln in lines(unit) if ln.startswith("Description="))
            for word in ["headscale"] + [d for _, _, d in DATABASES]:
                self.assertIn(word, desc.lower(), name)
            self.assertNotIn("nightly", desc.lower(), name)

    def test_changing_the_unit_restarts_the_timer(self):
        reg = UNITS_TASK.get("register")
        self.assertTrue(reg, "the units task registers its result")
        restart = [t for t in TASKS for mod in ("ansible.builtin.systemd_service", "ansible.builtin.systemd")
                   if isinstance(t.get(mod), dict) and t[mod].get("name") == "edge-backup.timer"
                   and t[mod].get("state") == "restarted"]
        self.assertEqual(len(restart), 1, "one restart task for the timer")
        when = " ".join(restart[0]["when"]) if isinstance(restart[0].get("when"), list) else restart[0].get("when", "")
        self.assertIn(reg, when)
        self.assertIn("edge-backup.timer", when)
        self.assertIn("changed", when)
        self.assertGreater(TASKS.index(restart[0]), TASKS.index(UNITS_TASK))

    def test_the_backup_heartbeat_keeps_its_name_and_covers_the_schedule(self):
        ext = [e for e in GATUS["external-endpoints"] if e["name"] == "nightly-backup"]
        self.assertEqual(len(ext), 1)
        self.assertEqual(ext[0]["group"], "edge")
        self.assertEqual(V["heartbeat_backup_interval"], "14h")
        self.assertTrue(13 <= hours(ext[0]["heartbeat"]["interval"]) <= 24, ext[0]["heartbeat"])

    def test_fixture_backup_line_is_rendered(self):
        def other_uid(m):
            m["backup"][0]["uid"] = OTHER_UID
        fv = tenant_test_vars.with_edited_fixtures(load_vars(), {"ok-files": other_uid})
        fixture = [("edge_ok-data", "ok.db", "ok"), ("ok-files_data", "ok-files.db", "ok-files")]
        ls = lines(render(BACKUP_RAW, fv))
        calls = [ln for ln in ls if ln.startswith("snapshot_as_app ")]
        self.assertEqual(calls, [f"snapshot_as_app {v} {f} {d} {APP_UID}" for v, f, d in CORE_DATABASES + fixture[:1]]
                         + [f"snapshot_as_app ok-files_data ok-files.db ok-files {OTHER_UID}"])
        manifest = next(ln for ln in ls if "MANIFEST.sha256" in ln)
        self.assertIn("find headscale " + " ".join(d for _, _, d in CORE_DATABASES + fixture) + " -type f", manifest)
        verify = lines(render((ROOT / "roles/backup/templates/edge-backup-verify.sh.j2").read_text(), fv))
        for _, db, d in fixture:
            with self.subTest(d):
                self.assertIn(f"sqlite3 \"$work/{d}/{db}\" 'PRAGMA integrity_check;' | grep -qx ok "
                              f"|| {{ echo \"FAIL {d} database {db} integrity\"; exit 1; }}", verify)
                self.assertEqual(verify.count(f'echo "{d} database {db}: integrity ok"'), 1)
        for name, item in ((i["name"], i) for i in UNITS_TASK["loop"]):
            desc = next(ln for ln in lines(render(item["content"], fv)) if ln.startswith("Description="))
            self.assertIn("lldap, ok, ok-files backup", desc, name)

    def test_platform_code_names_no_tenant(self):  # tenants come from the model only
        self.assertTrue(V["edge_tenant_model"]["backups"])
        for b in V["edge_tenant_model"]["backups"]:
            for path in ("roles/backup/templates/edge-backup.sh.j2", "roles/backup/templates/edge-backup-verify.sh.j2"):
                for name in (b["volume"], b["file"], f"$work/{b['tenant']}/"):
                    self.assertNotIn(name, (ROOT / path).read_text(), path)

    def test_local_only_backup_succeeds_without_a_remote(self):
        off = render(BACKUP_RAW, {**V, "backup_remote_enabled": False})
        self.assertNotIn("rsync", off)
        self.assertNotIn("ssh", off)
        self.assertNotIn(V.get("backup_tailnet_host", "no-such-host"), off)  # the trimmed example names no backup host
        for must in ("age -R /etc/edge-backup/recipients.txt", 'sha256sum "$archive"', "-mtime +", 'echo "backup ok: $archive"'):
            self.assertIn(must, off)
        self.assertIn("then restore drill", render(UNITS_TASK["loop"][0]["content"], {**V, "backup_remote_enabled": False}))
        self.assertNotIn("home backup host", render(UNITS_TASK["loop"][0]["content"], {**V, "backup_remote_enabled": False}))
        block = next(t for t in TASKS if t.get("name") == "Push to the backup host")
        self.assertEqual(block["when"], "backup_remote_enabled | bool")
        self.assertIn("SSH key for pushing to the backup host", [t["name"] for t in block["block"]])

    @unittest.skipUnless(shutil.which("systemd-analyze"), "systemd-analyze is required")
    def test_the_rendered_units_verify_with_the_remote_copy_off_and_on(self):
        for remote in (False, True):
            with self.subTest(remote=remote), tempfile.TemporaryDirectory() as d:
                names = []
                for item in UNITS_TASK["loop"]:
                    (Path(d) / item["name"]).write_text(render(item["content"], {**V, "backup_remote_enabled": remote}))
                    names.append(str(Path(d) / item["name"]))
                r = subprocess.run(["systemd-analyze", "verify", "--man=no", *names], capture_output=True, text=True,
                                   env=child_env(), check=False)
                # The scripts the units run are installed by other tasks, so they are absent here.
                problems = [ln for ln in r.stderr.splitlines() if ln and "is not executable: No such file" not in ln]
                self.assertEqual(problems, [])

    @tenant_test_vars.home_only
    def test_remote_backup_is_unchanged_when_enabled(self):
        on = render(BACKUP_RAW, {**V, "backup_remote_enabled": True})
        self.assertIn("rsync -a --chmod=F600", on)
        self.assertIn(f'"{V["backup_remote_user"]}@{V["backup_tailnet_host"]}:{V["backup_remote_path"]}/"', on)
        self.assertIn("home backup host", render(UNITS_TASK["loop"][0]["content"], {**V, "backup_remote_enabled": True}))

    @tenant_test_vars.home_only
    def test_known_hosts_is_pinned(self):
        self.assertRegex(V["backup_host_known_hosts"], rf"^{re.escape(V['backup_tailnet_host'])} ssh-ed25519 [A-Za-z0-9+/]{{40,}}$")
        self.assertIn("-o StrictHostKeyChecking={{ 'yes' if backup_host_known_hosts | default('') else 'accept-new' }}",
                      BACKUP_RAW)


CREATE = """
import sqlite3
c = sqlite3.connect("ok.db")
c.execute("PRAGMA journal_mode=WAL")
c.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
c.commit()
c.close()
"""
WRITER = """
import sqlite3, time
c = sqlite3.connect("ok.db", timeout=10)
i = 0
while True:
    i += 1
    c.execute("INSERT INTO t (id, v) VALUES (?, ?)", (i, "x" * 200))
    c.commit()
    print(i, flush=True)
    time.sleep(0.002)
"""
CLOSE = """
import sqlite3
c = sqlite3.connect("ok.db")
c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
c.close()
"""


SHIM = """#!/bin/sh
case "$*" in *.backup*)
  while read -r k v; do [ "$k" = CapEff: ] && cap=$v; done < /proc/self/status
  echo "uid=$(id -u) CapEff=$cap" >> {log};;
esac
exec {real} "$@"
"""


def mounted(path):
    return any(f" {path} " in ln for ln in Path("/proc/self/mountinfo").read_text().splitlines())


class Snapshot(unittest.TestCase):
    def setUp(self):
        missing = [t for t in ("setpriv", "sqlite3", "unshare", "mount") if not shutil.which(t)]
        if not missing and os.geteuid() == 0 and subprocess.run(["unshare", "--mount", "--propagation", "private", "true"], env=child_env()).returncode:
            missing = ["a private mount namespace"]
        if os.geteuid() != 0 or missing:
            msg = "SKIPPED (" + ("not root" if os.geteuid() != 0 else f"missing {', '.join(missing)}") + ")"
            print(msg)
            if flag("EDGE_BACKUP_TEST_REQUIRE_ROOT"):
                self.fail(msg + " but EDGE_BACKUP_TEST_REQUIRE_ROOT=1")
            self.skipTest(msg)
        self.base = Path(tempfile.mkdtemp(prefix="edge-backup-test-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.base, True)
        os.chmod(self.base, 0o755)
        self.volumes = self.base / "docker/volumes"
        self.data = self.volumes / "edge_ok-data/_data"
        self.data.mkdir(parents=True)
        os.chmod(self.base / "docker", 0o710)  # as /var/lib/docker: 0710 root:root
        os.chmod(self.volumes, 0o701)
        os.chmod(self.data.parent, 0o701)
        os.chown(self.data, APP_UID, APP_UID)
        os.chmod(self.data, 0o700)
        self.live = self.data / "ok.db"
        self.appdata = self.base / "appdata"  # the stand-in app's own /data, as a container mount gives it
        self.appdata.mkdir(mode=0o755)
        self.app([sys.executable, "-I", "-c", CREATE])
        # A second database whose file name differs from its dir, so one run calls snapshot_as_app twice.
        self.auth = self.volumes / f"{CORE_DATABASES[0][0]}/_data"
        self.auth.mkdir(parents=True)
        os.chmod(self.auth.parent, 0o701)
        subprocess.run(["sqlite3", str(self.auth / CORE_DATABASES[0][1]), "CREATE TABLE s (k TEXT); INSERT INTO s VALUES ('a');"],
                       check=True, env=child_env())
        for f in (self.auth, self.auth / CORE_DATABASES[0][1]):
            os.chown(f, OTHER_UID, OTHER_UID)
        os.chmod(self.auth, 0o700)
        self.tmp = self.base / "tmp"
        self.out = self.base / "out"
        self.tmp.mkdir(mode=0o711)
        os.chmod(self.tmp, 0o711)
        self.out.mkdir(mode=0o755)
        os.chmod(self.out, 0o755)
        self.caplog = self.out / "caps.log"
        self.caplog.touch(mode=0o666)
        os.chmod(self.caplog, 0o666)
        shim = self.base / "shim"
        shim.mkdir(mode=0o755)
        (shim / "sqlite3").write_text(SHIM.format(log=self.caplog, real=shutil.which("sqlite3")))
        os.chmod(shim / "sqlite3", 0o755)
        self.path = f"{shim}:{caller_path()}"

    def app(self, cmd, popen=False, env=None, **kw):
        """Runs cmd as uid 10001 with no capabilities, in /data bind-mounted from the volume (the container's view)."""
        argv = ["unshare", "--mount", "--propagation", "private", "--", "sh", "-c",
                'mount --bind "$1" "$2" && cd "$2" && shift 2 && exec ' + AS_APP + ' "$@"', "sh",
                str(self.data), str(self.appdata)] + cmd
        env = env or child_env()
        return subprocess.Popen(argv, env=env, **kw) if popen else subprocess.run(argv, check=True, env=env, **kw)

    def owners(self, data=None):
        return {p.name: (p.stat().st_uid, p.stat().st_gid) for p in (data or self.data).iterdir()}

    def run_snapshot(self):
        a, b = snapshot_sections()
        self.assertNotIn("/var/lib/docker", a + b)
        script = "\n".join([
            "#!/usr/bin/env bash", "set -euo pipefail", "umask 077", f"vol_root={self.volumes}", a,
            f'stat -c "%u %g %a" "$snap" > {self.out}/snapdir', f'echo "$mnt" > {self.out}/mnt', b,
            f"snapshot_as_app {' '.join(APP_DATABASE)} {APP_UID}", f"snapshot_as_app {' '.join(CORE_DATABASES[0])} {OTHER_UID}",
            f'cp -p "$work/ok/ok.db" {self.out}/',
            f'cp -p "$work/{CORE_DATABASES[0][2]}/{CORE_DATABASES[0][1]}" {self.out}/', ""])
        (self.base / "snapshot.sh").write_text(script)
        r = subprocess.run(["bash", str(self.base / "snapshot.sh")], capture_output=True, text=True,
                           env=child_env({"TMPDIR": str(self.tmp), "PATH": self.path}))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        mnt = (self.out / "mnt").read_text().strip()
        self.assertTrue(mnt.startswith("/run/edge-backup."), mnt)
        self.assertFalse(mounted(mnt), "the bind mount never shows outside the namespace")
        self.assertFalse(Path(mnt).exists(), "the mount point is removed on exit")
        self.assertFalse(mounted(self.data), "nothing stays mounted over the volume")
        cap = self.caplog.read_text().splitlines()
        self.caplog.write_text("")
        print(f"sqlite3 .backup ran as: {cap}")
        self.assertEqual(cap, [f"uid={uid} CapEff=0000000000000000" for uid in (APP_UID, OTHER_UID)])
        self.assertEqual((self.out / "snapdir").read_text().split(), ["0", "0", "711"])
        self.assertEqual(list(self.tmp.iterdir()), [], "both temp dirs are removed on exit")
        auth = self.out / CORE_DATABASES[0][1]
        ok = subprocess.run(["sqlite3", str(auth), "PRAGMA integrity_check;"], capture_output=True, text=True, check=True, env=child_env())
        self.assertEqual(ok.stdout.strip(), "ok")
        auth.unlink()
        self.assertEqual(self.owners(self.auth), {CORE_DATABASES[0][1]: (OTHER_UID, OTHER_UID)})
        copy = self.out / "ok.db"
        ok = subprocess.run(["sqlite3", str(copy), "PRAGMA integrity_check;"], capture_output=True, text=True, check=True, env=child_env())
        self.assertEqual(ok.stdout.strip(), "ok")
        top = subprocess.run(["sqlite3", str(copy), "SELECT max(id) FROM t;"], capture_output=True, text=True, check=True, env=child_env())
        copy.unlink()
        return int(top.stdout.strip() or 0)

    def cannot_reach(self, as_uid, label):
        probe = self.base / "probe"
        probe.mkdir(exist_ok=True)
        os.chown(probe, APP_UID, APP_UID)
        r = subprocess.run(as_uid + ["sqlite3", str(self.live), f".backup '{probe}/x.db'"], capture_output=True, text=True, env=child_env())
        print(f"{label} sqlite3: exit {r.returncode}: {r.stderr.strip()}")
        self.assertNotEqual(r.returncode, 0)
        s = subprocess.run(as_uid + ["stat", str(self.live)], capture_output=True, text=True, env=child_env())
        print(f"{label} stat: exit {s.returncode}: {s.stderr.strip()}")
        self.assertIn("Permission denied", s.stderr)

    def test_plain_clear_groups_cannot_reach_the_database(self):
        self.cannot_reach(AS_APP_NO_GROUPS, "--clear-groups")

    def test_group_zero_alone_cannot_traverse_the_volume_dir(self):
        # Group root matches the 0701 root:root volume dirs, so their group bits (none) apply, not o+x (R9 fails).
        self.cannot_reach(AS_APP_GROUP_ZERO, "--groups=0")

    def test_a_snapshot_during_writes_is_valid_and_leaves_nothing_owned_by_root(self):
        writer = self.app([sys.executable, "-I", "-u", "-c", WRITER], popen=True, stdout=subprocess.PIPE, text=True)
        self.addCleanup(writer.wait)
        self.addCleanup(writer.kill)
        self.addCleanup(writer.stdout.close)
        seen = 0
        while seen < 300:
            line = writer.stdout.readline()
            self.assertTrue(line, "writer died")
            seen = int(line)

        top = self.run_snapshot()
        print(f"writer had committed {seen} rows before the snapshot; the copy holds up to row {top}")
        self.assertGreaterEqual(top, seen)
        after = seen
        while after < seen + 50:
            line = writer.stdout.readline()
            self.assertTrue(line, "writer died after the snapshot")
            after = int(line)
        self.assertIsNone(writer.poll())
        owners = self.owners()
        print(f"source files after the snapshot (writer running): {owners}")
        self.assertTrue({"ok.db", "ok.db-wal", "ok.db-shm"} <= set(owners))
        self.assertEqual(set(owners.values()), {(APP_UID, APP_UID)})

        writer.kill()
        writer.wait()
        self.app([sys.executable, "-I", "-c", CLOSE])
        self.assertEqual(set(self.owners()), {"ok.db"}, "no -wal/-shm before the idle snapshot")
        self.assertGreaterEqual(self.run_snapshot(), after)
        owners = self.owners()
        print(f"source files after the snapshot (app stopped, no -wal/-shm before): {owners}")
        self.assertEqual(set(owners.values()), {(APP_UID, APP_UID)})


if __name__ == "__main__":
    unittest.main()

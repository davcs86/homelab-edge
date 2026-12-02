#!/usr/bin/env python3
"""Renders roles/monitoring's dead-man script and playbooks/diag-boot.yml's evidence script for the core project and
each tenant project, and runs the dead-man against a fake docker and curl."""
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

import jinja2
import yaml

import tenant_model
import tenant_test_vars

ROOT = Path(__file__).resolve().parent.parent
TASKS = yaml.safe_load((ROOT / "roles/monitoring/tasks/main.yml").read_text())
DEADMAN = next(t for t in TASKS if t.get("name") == "Dead-man check script")["ansible.builtin.copy"]["content"]
DIAG = yaml.safe_load((ROOT / "playbooks/diag-boot.yml").read_text())[0]
DIAG_SCRIPT = next(t for t in DIAG["tasks"] if t.get("name") == "Collect evidence")["ansible.builtin.shell"]
V = tenant_test_vars.with_model(tenant_model.load_vars(ROOT / "inventories/prod/group_vars/all"))
FV = tenant_test_vars.with_model(tenant_model.load_vars(ROOT / "inventories/prod/group_vars/all"), tenant_test_vars.FIXTURE_REGISTRY)
EMPTY = {**V, "edge_tenants": [], "edge_links": [], "edge_tenant_model": tenant_model.build({**V, "edge_tenants": [], "edge_links": []}, ROOT)}
J = jinja2.Environment(undefined=jinja2.StrictUndefined, trim_blocks=True)  # as Ansible templates module arguments

FAKE_DOCKER = """#!/bin/bash
# compose -f F config --services | compose -f F ps --status running --services | ps -q --filter label=...project=P ...
key() { echo "$1" | tr '/.' '__'; }
if [ "$1" = compose ]; then
  if [ -e "$STATE/$(key "$3").fail" ]; then echo "Error: docker raw failure" >&2; exit 1; fi
  case "$4" in
    config) cat "$STATE/$(key "$3").expected";;
    ps) cat "$STATE/$(key "$3").running";;
    *) exit 1;;
  esac
elif [ "$1" = ps ]; then
  p="${4#label=com.docker.compose.project=}"
  if [ -e "$STATE/ps.fail.$p" ]; then echo "Error: docker raw failure" >&2; exit 1; fi
  cat "$STATE/unhealthy.$p" 2>/dev/null || true
else
  exit 1
fi
"""
FAKE_CURL = '#!/bin/bash\necho "$@" >> "$STATE/pings"\n'


def deadman(vars, edge_root):
    return J.from_string(DEADMAN).render(**{**vars, "edge_root": str(edge_root)})


def projects(vars):
    """(project, compose file) pairs in the order the dead-man checks them."""
    root = vars["edge_root"]
    return [("edge", f"{root}/compose.yml")] + [(t["name"], f"{root}/tenants/{t['name']}/compose.yml")
                                                for t in vars["edge_tenant_model"]["tenants"]]


def tenant_lines(text, name):
    return [ln for ln in text.splitlines() if f"/tenants/{name}/" in ln or f"project={name} " in ln or ln.startswith(f'echo "{name} ')]


class Rendered(unittest.TestCase):
    def test_each_real_tenant_project_is_checked(self):
        text = deadman(V, "/opt/edge")
        for t in V["edge_tenant_model"]["tenants"]:
            with self.subTest(t["name"]):
                self.assertIn(f"f=/opt/edge/tenants/{t['name']}/compose.yml", text)
                self.assertIn(f"--filter label=com.docker.compose.project={t['name']} --filter health=unhealthy", text)

    def test_happybabytracker_is_checked(self):
        text = deadman(V, "/opt/edge")
        self.assertIn("f=/opt/edge/tenants/happybabytracker/compose.yml", text)
        self.assertIn("--filter label=com.docker.compose.project=happybabytracker --filter health=unhealthy", text)

    def test_an_empty_registry_renders_the_core_check_only(self):  # byte-identical to the script before tenants existed
        lines = deadman(EMPTY, "/opt/edge").splitlines()
        self.assertFalse([ln for ln in lines if "tenants/" in ln or "Tenant project" in ln or "{%" in ln], lines)
        at = next(i for i, ln in enumerate(lines) if ln.startswith('unhealthy="$(docker ps -q --filter label=com.docker.compose.project=edge'))
        self.assertEqual(lines[at + 1], 'if [ -n "$missing$unhealthy" ]; then')

    def test_a_fixture_registry_checks_each_tenant_project(self):
        text = deadman(FV, "/opt/edge")
        for name in ("ok", "ok-mcp", "ok-files"):
            with self.subTest(name):
                self.assertEqual(len(tenant_lines(text, name)), 2)  # its compose file and its unhealthy filter

    def test_the_scripts_pass_shellcheck(self):
        if not shutil.which("shellcheck"):
            self.skipTest("shellcheck not installed")
        with tempfile.TemporaryDirectory() as d:
            for name, text in (("deadman", deadman(FV, "/opt/edge")), ("diag", DiagBoot.render(FV))):
                p = Path(d) / name
                p.write_text("#!/usr/bin/env bash\n" + text if name == "diag" else text)
                r = subprocess.run(["shellcheck", "-s", "bash", "-S", "warning", str(p)], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, name + "\n" + r.stdout + r.stderr)


class DiagBoot(unittest.TestCase):
    @staticmethod
    def render(vars):
        ctx = {**vars, **{k: J.from_string(v).render(**vars) for k, v in DIAG["vars"].items()}}
        return J.from_string(DIAG_SCRIPT).render(**ctx)

    def test_every_project_is_listed_and_its_containers_inspected(self):
        for vars, names in ((V, [t["name"] for t in V["edge_tenant_model"]["tenants"]]), (FV, ["ok", "ok-mcp", "ok-files"]), (EMPTY, [])):
            with self.subTest(names):
                text = self.render(vars)
                root = vars["edge_root"]
                inspect = "".join(f"; docker compose -f {root}/tenants/{n}/compose.yml ps -a -q" for n in names)
                self.assertIn(f"for c in $(docker compose -f {root}/compose.yml ps -a -q{inspect}); do", text)
                for n in names:
                    self.assertIn(f'echo "{n} expected: $(docker compose -f {root}/tenants/{n}/compose.yml config --services', text)
                    self.assertIn(f'echo "{n} running:  $(docker compose -f {root}/tenants/{n}/compose.yml ps --status running', text)
                if not names:
                    self.assertNotIn("tenants/", text)

    def test_its_tenant_names_are_the_models(self):  # diag-boot reads the registry: it never builds the model, never fails
        names = [e["name"] for e in FV["edge_tenants"]]
        self.assertEqual(names, ["ok", "ok-mcp", "ok-files"])
        self.assertEqual(names, [t["name"] for t in FV["edge_tenant_model"]["tenants"]])


class Behaviour(unittest.TestCase):
    """The rule stays the core's: any expected service not running, or any unhealthy container, withholds the ping."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d)
        self.state, self.bin, self.edge = self.d / "state", self.d / "bin", self.d / "edge"
        for p in (self.state, self.bin, self.edge):
            p.mkdir()
        for name, text in (("docker", FAKE_DOCKER), ("curl", FAKE_CURL)):
            (self.bin / name).write_text(text)
            (self.bin / name).chmod(stat.S_IRWXU)
        (self.state / "notify.env").write_text("HC_PING_URL=https://hc.example/ping\n")

    def run_deadman(self, vars, services, running=None, unhealthy=None, absent=(), failing=(), ps_failing=()):
        vars = {**vars, "edge_root": str(self.edge)}
        key = lambda f: f.replace("/", "_").replace(".", "_")  # noqa: E731
        shutil.rmtree(self.edge)
        for old in [*self.state.glob("unhealthy.*"), *self.state.glob("*.fail"), *self.state.glob("ps.fail.*")]:
            old.unlink()
        for project, f in projects(vars):
            if project in absent:
                continue
            Path(f).parent.mkdir(parents=True, exist_ok=True)
            Path(f).write_text("")
            (self.state / f"{key(f)}.expected").write_text("".join(s + "\n" for s in services[project]))
            (self.state / f"{key(f)}.running").write_text("".join(s + "\n" for s in (running or services)[project]))
            if project in failing:
                (self.state / f"{key(f)}.fail").write_text("")
            if project in ps_failing:
                (self.state / f"ps.fail.{project}").write_text("")
        for project, ids in (unhealthy or {}).items():
            (self.state / f"unhealthy.{project}").write_text("".join(i + "\n" for i in ids))
        script = self.d / "edge-deadman"
        script.write_text(deadman(vars, self.edge).replace(". /etc/edge-notify.env", f". {self.state}/notify.env"))
        (self.state / "pings").unlink(missing_ok=True)
        r = subprocess.run(["bash", str(script)], capture_output=True, text=True,
                           env={**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}", "STATE": str(self.state)})
        return r.returncode, r.stderr.strip(), (self.state / "pings").exists()

    def test_core_only_behaves_as_before(self):
        core = {"edge": ["caddy", "headscale"]}
        self.assertEqual(self.run_deadman(EMPTY, core), (0, "", True))
        self.assertEqual(self.run_deadman(EMPTY, core, running={"edge": ["caddy"]}),
                         (1, "not running: headscale; unhealthy: none", False))
        self.assertEqual(self.run_deadman(EMPTY, core, unhealthy={"edge": ["abc123"]}), (1, "not running: none; unhealthy: abc123", False))

    def test_a_tenant_container_that_exited_or_is_unhealthy_withholds_the_ping(self):
        services = {"edge": ["caddy"], "ok": ["ok-api", "ok-ui"], "ok-mcp": ["ok-mcp-app"], "ok-files": ["ok-files-api"]}
        self.assertEqual(self.run_deadman(FV, services, running={**services, "ok": ["ok-ui"]}),
                         (1, "not running: ok-api; unhealthy: none", False))
        self.assertEqual(self.run_deadman(FV, services, unhealthy={"ok": ["def456"]}), (1, "not running: none; unhealthy: def456", False))
        self.assertEqual(self.run_deadman(FV, services, unhealthy={"other": ["0ff"]}), (0, "", True))  # not a project it checks

    def test_every_fixture_project_counts_and_a_missing_compose_file_withholds_the_ping(self):
        services = {"edge": ["caddy"], "ok": ["ok-api", "ok-ui"], "ok-mcp": ["ok-mcp-app"], "ok-files": ["ok-files-api"]}
        self.assertEqual(self.run_deadman(FV, services), (0, "", True))
        self.assertEqual(self.run_deadman(FV, services, running={**services, "ok-files": []}),
                         (1, "not running: ok-files-api; unhealthy: none", False))
        self.assertEqual(self.run_deadman(FV, services, absent=("ok-mcp",)),
                         (1, "not running: ok-mcp (no compose file); unhealthy: none", False))


    def test_a_tenant_whose_docker_calls_fail_is_reported_in_the_scripts_own_words(self):
        services = {"edge": ["caddy"], "ok": ["ok-api", "ok-ui"], "ok-mcp": ["ok-mcp-app"], "ok-files": ["ok-files-api"]}
        self.assertEqual(self.run_deadman(FV, services, failing=("ok-mcp",)),
                         (1, "not running: ok-mcp (docker compose failed); unhealthy: none", False))
        self.assertEqual(self.run_deadman(FV, services, ps_failing=("ok",)),
                         (1, "not running: ok (docker ps failed); unhealthy: none", False))


if __name__ == "__main__":
    unittest.main()

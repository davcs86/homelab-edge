#!/usr/bin/env python3
"""The platform tests bound to the owner's instance: the one stated exception to the platform's tests running on the
example, kept until the owner keeps, retires or generalises it (docs/decisions.md). Two tests' worth of behaviour:
- SmtpDelivery (SSO P5): Authelia's reset mail delivered through the pinned commsgun images on the rendered networks, on
  the sso-stack of scripts/sso-stack-test.py; it needs the real commsgun listener.
- HappybabytrackerStart: the pinned happybabytracker images start on a fresh volume once its first administrator is made
  with the app's CLI, and answer health in each auth mode; check-instance --start-images cannot run that CLI step, so CI
  passes it --start-skip for this tenant.
Run with PLATFORM_INSTANCE_DIR=instance EDGE_CHECK_INSTANCE=1; SSO_STACK_TEST_REQUIRE_DOCKER=1 makes a want of Docker a failure."""
import base64
import copy
import importlib.util
import json
import os
import shutil
import smtplib
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import tenant_model  # noqa: E402
import tenant_test_vars  # noqa: E402
from child_env import child_env, isolate  # noqa: E402

isolate()  # in-process production code starts its children under the allow-list

_spec = importlib.util.spec_from_file_location("sso_stack_test", ROOT / "scripts/sso-stack-test.py")
sso = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sso)
setUpModule, tearDownModule = sso.setUpModule, sso.tearDownModule

COMMSGUN = ("commsgun-api", "commsgun-ui")  # commsgun-admin is profiled, never started
CG = next((t for t in sso.RV["edge_tenant_model"]["tenants"] if t["name"] == "commsgun"), None)
HBT = next((t for t in sso.RV["edge_tenant_model"]["tenants"] if t["name"] == "happybabytracker"), None)
if tenant_test_vars.is_example() or CG is None or HBT is None or sso.LINK["tenant"] != "commsgun":
    sys.exit(f"{Path(sys.argv[0]).name}: runs on the owner's instance only (commsgun on Authelia's smtp link, happybabytracker)")
CG_API_ADDRESS = next(x for x in CG["services"] if x["key"] == "api")["addresses"]["default"]
CG_SMTP_ADDRESS, CG_SERVER_NAME = sso.LINK["address"], sso.SMTP_SERVER_NAME

TRICKY = "O'Brien \"Ops\" $HOME #1 <ops@example.com>"  # quote, double quotes, $ and # must survive
BACKSLASH = r'"Ops\\Team \'q\'" <team@example.com>'  # backslashes and a backslash before a quote
CG_SENDERS = {
    "xstockstrat": {"senders": ["Alerts <alerts@example.com>", TRICKY], "default_sender": "Alerts <alerts@example.com>"},
    "xstockstrat-staging": {"senders": ["Staging <staging@example.com>"], "default_sender": "Staging <staging@example.com>"},
    "ops": {"senders": [TRICKY, BACKSLASH], "default_sender": TRICKY},
    "authelia": {"senders": ["Authelia <auth@example.com>"], "default_sender": "Authelia <auth@example.com>"},
}
CG_APP_KEYS = ["commsgun_app_key_xstockstrat", "commsgun_app_key_xstockstrat_staging", "commsgun_app_key_ops", "commsgun_app_key_authelia"]


def commsgun_values(**over):
    """Fake secret values of the owner's commsgun tenant (moved from tenant-manifest-test.py's retired Commsgun class)."""
    pem = "-----BEGIN X-----\nAAAA\n-----END X-----\n"
    s = {k: f"fake-{k}-".ljust(48, "x") for k in ["commsgun_session_secret", "commsgun_admin_api_token", *CG_APP_KEYS,
                                                   "authelia_client_secret_commsgun"]}
    s |= {"resend_api_key": "re_fake_resend_key", "commsgun_senders": json.loads(json.dumps(CG_SENDERS)),
          "commsgun_smtp_tls_ca_crt": pem, "commsgun_smtp_tls_ca_key": pem, "commsgun_smtp_tls_server_crt": pem,
          "commsgun_smtp_tls_server_key": "-----BEGIN PRIVATE KEY-----\nBBBB\n-----END PRIVATE KEY-----\n"}
    s |= over
    return {k: v for k, v in s.items() if v is not None}


@unittest.skipUnless(sso.REQUIRE or sso.docker_ready(), "docker is required")
class SmtpDelivery(sso.SsoStack):
    """The core's pair and the commsgun tenant in one project, rendered by roles/tenant."""

    @classmethod
    def tenant(cls, s, pki):
        cg_values = commsgun_values(authelia_client_secret_commsgun=s["authelia_client_secret_commsgun"], **pki)
        s[sso.SMTP_PASSWORD_KEY] = cg_values[sso.SMTP_PASSWORD_KEY]
        tenant = cls.write_commsgun(cg_values)
        return {"services": tenant["services"], "networks": {CG["network"]: tenant["networks"][CG["network"]]},
                "volumes": {"data": None}}

    @classmethod
    def write_commsgun(cls, fixture_values):
        """The tenant role's env files, secret files and compose file; the only test changes are the fake provider, so
        nothing leaves the runner, and the project's own volume in place of the adopted one. Returns the compose file."""
        text, _ = sso.snapshot.environments({})
        ctx = {"authelia_public_hostname": sso.cfg.V["authelia_public_hostname"], "ansible_managed": "sso-stack-test"}
        rendered = sso.tenant_model.render(CG, fixture_values, sso.cfg.V)
        files = sso.snapshot.tenant_files(text, ctx, CG, rendered)
        assert files["commsgun-api.env"].count('"name":"resend"') == 1
        files["commsgun-api.env"] = files["commsgun-api.env"].replace('"name":"resend"', '"name":"fake"') + "COMMSGUN_ALLOW_FAKE='1'\n"
        tenant = yaml.safe_load(files.pop("compose.yml"))
        assert tenant["volumes"] == {"data": {"external": True, "name": "edge_commsgun-data"}}
        for name, content in files.items():
            cls.write_owner_only(cls.dir / name, content)
        for f in rendered["files"]:  # owner and mode as the role's "Secret files" task writes them
            (cls.dir / f["path"]).parent.mkdir(parents=True, exist_ok=True, mode=0o750)
            cls.write_owner_only(cls.dir / f["path"], f["content"])
            subprocess.run(["sudo", "-n", "chown", f"{f['uid']}:{f['uid']}", str(cls.dir / f["path"])], check=True, env=child_env())
            subprocess.run(["sudo", "-n", "chmod", f["mode"], str(cls.dir / f["path"])], check=True, env=child_env())
        return tenant

    def commsgun_up(self):
        """Every P5 check starts from Authelia and both commsgun containers up (another test may have taken the stack down)."""
        r = self.compose("up", "-d", "--wait", "--wait-timeout", "120", "authelia", *COMMSGUN, check=False)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr + self.compose("logs", "--no-color", check=False).stdout)

    def smtp_sessions(self):
        logs = self.compose("logs", "--no-color", "--no-log-prefix", "commsgun-api", check=False).stdout
        return [json.loads(line) for line in logs.splitlines() if '"msg":"smtp session"' in line]

    def test_p5_the_enqueue_publish_and_the_admin_path_reach_the_commsgun_network_listeners(self):
        self.commsgun_up()
        self.assertEqual(self.get("http://127.0.0.1:9200/healthz"), 200)  # the publish lands on the .10 listener (Assumption 6)
        self.assertEqual(self.get(f"http://{CG_API_ADDRESS}:9201/healthz"), 200)  # the host-network path
        nets = self.inspect("commsgun-api")["NetworkSettings"]["Networks"]
        self.assertEqual(nets[f"{sso.PROJECT}_commsgun"]["IPAddress"], CG_API_ADDRESS)
        self.assertEqual(nets[f"{sso.PROJECT}_authelia-smtp"]["IPAddress"], CG_SMTP_ADDRESS)
        self.assertEqual(nets[f"{sso.PROJECT}_commsgun"].get("GwPriority"), 1)
        self.assertEqual(self.inspect("commsgun-ui")["State"]["Health"]["Status"], "healthy")  # its import went through 9201

    def test_p5_authelia_reset_mail_is_accepted_by_commsguns_listener_over_starttls(self):
        self.commsgun_up()
        self.add_person("p5-mail", ["sso_people"])
        # the sync test counts sso_people members: leave the stack as this test found it
        self.addCleanup(lambda: self.lldap().gql("mutation($u: String!) { deleteUser(userId: $u) { ok } }", {"u": "p5-mail"}))
        before = len(self.smtp_sessions())
        req = urllib.request.Request(f"http://127.0.0.1:{sso.cfg.V['authelia_port']}/api/reset-password/identity/start", method="POST",
                                     data=json.dumps({"username": "p5-mail"}).encode(),
                                     headers={"Content-Type": "application/json", "Host": sso.cfg.AUTH, "X-Forwarded-Proto": "https"})
        with sso.NO_PROXY.open(req, timeout=30) as r:
            self.assertEqual(r.status, 200)
        deadline, done = time.monotonic() + 30, []
        while time.monotonic() < deadline and not done:
            done = [x for x in self.smtp_sessions()[before:] if x.get("outcome") == "authenticated"]
            time.sleep(1)
        logs = self.compose("logs", "--no-color", "authelia", "commsgun-api", check=False).stdout
        self.assertTrue(done, logs[-4000:])
        self.assertEqual({k: done[0].get(k) for k in ("app", "queued", "refused", "defects", "last_reply")},
                         {"app": "authelia", "queued": 1, "refused": 0, "defects": 0, "last_reply": 250}, logs[-4000:])
        api_logs = self.compose("logs", "--no-color", "commsgun-api", check=False).stdout  # commsgun Rule 4: ids and counts only
        for leak in ("p5-mail@example.test", self.secrets[sso.SMTP_PASSWORD_KEY]):
            self.assertNotIn(leak, api_logs)

    def test_p5_the_listener_refuses_mail_and_hides_auth_before_starttls(self):
        self.commsgun_up()
        addr, name = CG_SMTP_ADDRESS, CG_SERVER_NAME
        with smtplib.SMTP(addr, 9203, timeout=10) as s:
            s.ehlo()
            self.assertFalse(s.has_extn("auth"))
            self.assertEqual(s.docmd("MAIL FROM:<probe@example.test>")[0], 530)
        r = subprocess.run(["openssl", "s_client", "-starttls", "smtp", "-connect", f"{addr}:9203", "-servername", name,
                            "-verify_hostname", name, "-CAfile", str(self.smtp_ca), "-verify_return_error"],
                           input="", capture_output=True, text=True, timeout=30, env=child_env())
        self.assertIn("Verify return code: 0 (ok)", r.stdout, r.stdout[-2000:] + r.stderr[-2000:])
        self.assertRegex(r.stdout, r"Protocol\s*:\s*TLSv1\.[23]")

    def test_p5_authelia_reaches_only_the_smtp_port_of_commsgun(self):
        self.commsgun_up()
        api, smtp = CG_API_ADDRESS, CG_SMTP_ADDRESS
        for url in (f"http://{smtp}:9200/healthz", f"http://{smtp}:9201/healthz", f"http://{api}:9201/healthz", f"http://{api}:9200/healthz"):
            # busybox wget's -T does not bound a connect that is dropped (not refused); timeout(1) does
            r = self.compose("exec", "-T", "authelia", "timeout", "5", "wget", "-T", "3", "-q", "-O-", url, check=False)
            self.assertNotEqual(r.returncode, 0, url)

    def test_p5_the_admin_cli_runs_without_a_network(self):
        r = self.compose("run", "--rm", "-T", "commsgun-admin", "admin", "enable", "nosuchuser", check=False)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("no such user", r.stdout + r.stderr)
        self.assertEqual(self.docker("ps", "-aq", "--filter", f"label=com.docker.compose.project={sso.PROJECT}",
                                     "--filter", "label=com.docker.compose.service=commsgun-admin").stdout.strip(), "")

    def test_p5_the_dead_man_does_not_expect_the_cli_service(self):
        self.commsgun_up()
        self.compose("up", "-d", "--wait", "--wait-timeout", "120")
        expected = set(self.compose("config", "--services").stdout.split())
        running = set(self.compose("ps", "--status", "running", "--services").stdout.split())
        self.assertNotIn("commsgun-admin", expected)
        self.assertEqual(running, expected)  # roles/monitoring edge-deadman: config --services minus ps --status running



# ---------- happybabytracker: first start on a fresh volume (moved from tenant-stack-test.py's Happybabytracker) ----------
P256_ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
HBT_SECRETS = {"happybabytracker_internal_api_token": "fake-internal-api-token-".ljust(48, "x"),
               "happybabytracker_session_seal_key": "fake-session-seal-key-".ljust(48, "x"),
               "authelia_client_secret_happybabytracker": "fake-oidc-client-secret-".ljust(64, "x")}
HBT_API, HBT_UI = "happybabytracker-api", "happybabytracker-ui"


def run(*args, timeout=300, **kw):
    return subprocess.run(list(args), capture_output=True, text=True, timeout=timeout, env=child_env(), **kw)


def real_vapid_key():
    """A key the API accepts at start (a P-256 scalar), as init_secrets.py makes it."""
    while True:
        raw = os.urandom(32)
        if 1 <= int.from_bytes(raw, "big") < P256_ORDER:
            return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


@unittest.skipUnless(sso.REQUIRE or sso.docker_ready(), "docker is required")
class HappybabytrackerStart(unittest.TestCase):
    """The tenant as the registry and manifest render it through roles/tenant, on the project's own volume."""

    def files(self, tenant, secrets):
        text, _ = sso.snapshot.environments({})
        ctx = {"authelia_public_hostname": sso.cfg.V["authelia_public_hostname"], "ansible_managed": "owner-instance-test"}
        return sso.snapshot.tenant_files(text, ctx, tenant, tenant_model.render(tenant, secrets, sso.cfg.V))

    def test_the_pinned_images_answer_health_in_each_auth_mode(self):
        """A start-up refusal (partial OIDC set, short seal key, unknown AUTH_MODE) fails CI, not the deploy.
        The issuer is never contacted at start; the volume is the project's own, never the adopted one."""
        secrets = {**HBT_SECRETS, "happybabytracker_vapid_private_key": real_vapid_key()}
        for mode in ("local", "oidc", "both"):
            with self.subTest(mode=mode):
                t = copy.deepcopy(HBT)
                t["settings"]["auth_mode"] = mode
                d = Path(tempfile.mkdtemp())
                compose = ["docker", "compose", "-p", f"hbt-start-{os.getpid()}-{mode}", "-f", str(d / "compose.yml")]
                try:
                    files = self.files(t, secrets)
                    c = yaml.safe_load(files.pop("compose.yml"))
                    c["volumes"] = {"data": None}
                    del c["services"][HBT_UI]["ports"]  # nothing published on the runner
                    for name, text in files.items():
                        (d / name).write_text(text)
                    (d / "compose.yml").write_text(yaml.safe_dump(c))
                    # A fresh database has no admin and no env admin: the CLI creates it first (the runbook's § 1 step 4).
                    made = run(*compose, "run", "--rm", "-T", HBT_API, "admin", "create", "ci-admin",
                               input="ci-admin-password-0123456789\n")
                    self.assertEqual(made.returncode, 0, made.stdout + made.stderr)
                    up = run(*compose, "up", "-d", "--wait", "--wait-timeout", "90")
                    logs = run(*compose, "logs", "--no-color").stdout
                    self.assertEqual(up.returncode, 0, f"{up.stderr[-2000:]}\n{logs[-3000:]}")
                    probe = "Promise.all(['/healthz','/healthz/api'].map(p=>fetch('http://127.0.0.1:9212'+p).then(r=>r.status)))" \
                            ".then(c=>{console.log(c.join(' '));process.exit(c.every(x=>x===200)?0:1)},()=>process.exit(1))"
                    ok = None
                    for _ in range(30):  # the API's worker ticks within its first seconds
                        ok = run(*compose, "exec", "-T", HBT_UI, "node", "-e", probe)
                        if ok.returncode == 0:
                            break
                        time.sleep(2)
                    logs = run(*compose, "logs", "--no-color").stdout
                    self.assertEqual(ok.returncode, 0, f"health {ok.stdout.strip()} {ok.stderr[-500:]}\n{logs[-3000:]}")
                finally:
                    run(*compose, "down", "-v", "--remove-orphans")
                    shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()

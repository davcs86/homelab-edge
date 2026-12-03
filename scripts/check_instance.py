#!/usr/bin/env python3
"""scripts/check-instance.sh's Python steps, on the instance EDGE_INSTANCE_DIR names. Each compares the instance with
itself or with the code, never with a literal value, and prints key names and counts, never a secret value.

  check_instance.py fakes <out.json>       {"edge_secrets": ...}: a fake value of a usable shape for every key the
                                           instance's edge.sops.yaml holds (its key names are plaintext)
  check_instance.py secrets                decrypts the instance's SOPS files in memory (the key comes from the caller's
                                           SOPS_AGE_KEY_FILE or SOPS_AGE_SSH_PRIVATE_KEY_FILE) and checks every tenant's
                                           secrets against its manifest; exit 1 naming keys and problems
  check_instance.py start-images <dir>     starts each tenant's pinned images on its rendered compose file with fake
                                           secrets, waits for health, then removes the project; exit 1 naming the tenant"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import init_secrets  # noqa: E402
import instance  # noqa: E402
import tenant_model  # noqa: E402
from child_env import child_env  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PASSED_KEYS = ("SOPS_AGE_KEY_FILE", "SOPS_AGE_SSH_PRIVATE_KEY_FILE")


def model():
    v = tenant_model.load_vars(*instance.edge_vars_files())
    return v, tenant_model.build(v, instance.instance_dir())


def file_keys(name="edge.sops.yaml"):
    doc = yaml.safe_load((instance.secrets_dir() / name).read_text()) or {}
    return {k: v for k, v in doc.items() if k != "sops"}


def fake_value(key, held, m):
    """A value the instance's checks accept for this key's role, derived from the code's generators."""
    if key.endswith("_pbkdf2"):
        return init_secrets.pbkdf2_sha512_digest("fake-" + key)
    if key in init_secrets.GENERATED:
        return init_secrets.GENERATED[key]()
    if isinstance(held, dict):  # an owner map: keep its shape, fake each leaf
        return {k: fake_value(f"{key}.{k}", v, m) for k, v in held.items()}
    if isinstance(held, list):
        return [fake_value(f"{key}[{i}]", v, m) for i, v in enumerate(held)]
    if "." in key and key.rsplit(".", 1)[-1] in ("default_sender",) or "senders[" in key:
        return "Fake <fake@example.com>"
    return "fake-" + key.replace(".", "-").replace("[", "-").replace("]", "") + "-" + "x" * 32


def fakes(out):
    v, m = model()
    held = file_keys()
    s = {k: fake_value(k, val, m) for k, val in held.items()}
    for base, name in init_secrets.TENANT_TLS_SETS.items():
        if any(k in held for k in init_secrets.tenant_tls_keys(base)):
            s |= init_secrets.tls_set_pki(base, name)
    if "authelia_oidc_jwks_key" in held:
        s["authelia_oidc_jwks_key"] = init_secrets.rsa_private_key_pem()
    Path(out).unlink(missing_ok=True)
    with os.fdopen(os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        json.dump({"edge_secrets": s}, f)
    print(f"fake secrets: {len(s)} keys, the names of the instance's edge.sops.yaml")


def secrets():
    v, m = model()
    env = child_env({k: os.environ[k] for k in PASSED_KEYS if os.environ.get(k)})
    r = subprocess.run(["sops", "decrypt", "--output-type", "yaml", str(instance.secrets_dir() / "edge.sops.yaml")],
                       capture_output=True, env=env)
    if r.returncode:
        sys.exit("edge.sops.yaml: sops could not decrypt it with the given key")
    real = yaml.safe_load(r.stdout) or {}
    problems = [p for t in m["tenants"] for p in (f"{t['name']}: {x}" for x in tenant_model.secret_problems(t, real, v))]
    for p in problems:
        print(p)
    print(f"secrets: {len(real)} keys decrypted in memory; {len(m['tenants'])} tenants checked; {len(problems)} problems")
    sys.exit(1 if problems else 0)


def start_images(render_dir):
    """Each tenant's compose file as the deploy renders it, its env and secret files from fake values, started alone."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("tenant_snapshot", ROOT / "scripts/tenant-snapshot.py")
    snapshot = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(snapshot)
    v, m = model()
    fake = json.loads(Path(render_dir, "fake-secrets.json").read_text())["edge_secrets"]
    failed = []
    for t in m["tenants"]:
        problems = tenant_model.secret_problems(t, fake, v)
        if problems:
            print(f"SKIP: {t['name']}: no usable fake for {', '.join(problems)}")
            continue
        d = Path(tempfile.mkdtemp(prefix=f"start-{t['name']}-"))
        project = f"check-instance-{t['name']}-{os.getpid()}"
        compose = ["docker", "compose", "-p", project, "-f", str(d / "compose.yml")]
        try:
            text, _ = snapshot.environments({})
            rendered = tenant_model.render(t, fake, v)
            ctx = {"authelia_public_hostname": v["authelia_public_hostname"], "ansible_managed": "check-instance"}
            files = snapshot.tenant_files(text, ctx, t, rendered)
            for f in rendered["files"]:  # owner and mode as the role's "Secret files" task writes them
                p = d / f["path"]
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(f["content"])
                os.chown(p, f["uid"], f["uid"])
                p.chmod(int(f["mode"], 8))
            c = yaml.safe_load(files.pop("compose.yml"))
            c["volumes"] = {k: None for k in c.get("volumes", {})}  # the project's own volumes, never an adopted one
            c.pop("networks", None)
            for svc in c["services"].values():
                svc.pop("ports", None)  # nothing published on the runner
                svc.pop("networks", None)  # the project's default network: a link's core side is not here
            for name, content in files.items():
                p = d / name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content)
            (d / "compose.yml").write_text(yaml.safe_dump(c))
            up = subprocess.run([*compose, "up", "-d", "--wait", "--wait-timeout", "120"], capture_output=True, text=True,
                                env=child_env(), timeout=600)
            if up.returncode:
                logs = subprocess.run([*compose, "logs", "--no-color", "--tail", "20"], capture_output=True, text=True,
                                      env=child_env(), timeout=120).stdout
                print(f"FAIL: {t['name']}: its pinned images did not start healthy\n{up.stderr[-1500:]}\n{logs[-3000:]}")
                failed.append(t["name"])
            else:
                print(f"PASS: {t['name']}: its pinned images start healthy")
        finally:
            subprocess.run([*compose, "down", "-v", "--remove-orphans"], capture_output=True, env=child_env(), timeout=300)
            subprocess.run(["rm", "-rf", str(d)], env=child_env())
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    cmd, *args = sys.argv[1:] or ["help"]
    {"fakes": lambda: fakes(*args), "secrets": secrets, "start-images": lambda: start_images(*args)}.get(
        cmd, lambda: sys.exit(__doc__))()

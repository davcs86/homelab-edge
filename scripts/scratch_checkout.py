"""A throwaway checkout for tests that run workflow steps and plays with real sops: the platform copied from this repo,
and an instance (this one's inventory, tenants and policy, never its SOPS files) whose .sops.yaml keeps the real creation
rule but names a throwaway ssh-ed25519 key as the only recipient. The instance sits at the default place or outside."""
import re
import shutil
import subprocess
from pathlib import Path

import yaml

import instance
from child_env import child_env, isolate

isolate()  # in-process production code starts its children under the allow-list

ROOT = Path(__file__).resolve().parent.parent
PLATFORM = ("scripts", "schemas", "playbooks", "roles", "filter_plugins", "versions.yml", "ansible.cfg")


class Checkout:
    def __init__(self, base: Path, outside: bool):
        self.root = base / "checkout"
        self.root.mkdir(parents=True)
        for name in PLATFORM:
            src = ROOT / name
            if src.is_dir():
                shutil.copytree(src, self.root / name, symlinks=True, ignore=shutil.ignore_patterns("__pycache__"))
            else:
                shutil.copy2(src, self.root / name)
        if (ROOT / "collections").exists():
            (self.root / "collections").symlink_to((ROOT / "collections").resolve())
        self.outside = outside
        self.inst = base / "elsewhere" / "inst" if outside else self.root / instance.DEFAULT
        real = instance.instance_dir()
        for part in (instance.inventory_dir, instance.tenants_dir):
            shutil.copytree(part(real), part(self.inst))
        instance.policy_file(self.inst).parent.mkdir(parents=True)
        shutil.copy2(instance.policy_file(real), instance.policy_file(self.inst))
        instance.secrets_dir(self.inst).mkdir()
        self.key = base / "key"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "throwaway", "-f", str(self.key)], check=True, env=child_env())
        self.recipient = " ".join((base / "key.pub").read_text().split()[:2])
        rules = yaml.safe_load(instance.sops_config(real).read_text())
        for rule in rules["creation_rules"]:
            rule["age"] = self.recipient
        instance.sops_config(self.inst).write_text(yaml.safe_dump(rules, sort_keys=False))

    def env(self, **extra) -> dict:
        """What a workflow step sees after the setup action: the throwaway key, and for an instance outside the checkout
        the variable the job sets (the default instance needs none: each step sources scripts/instance.sh)."""
        env = child_env({"SOPS_AGE_SSH_PRIVATE_KEY_FILE": str(self.key)})
        env.update({"ANSIBLE_NOCOLOR": "1", "ANSIBLE_LOCALHOST_WARNING": "false"})
        if self.outside:
            env["PLATFORM_INSTANCE_DIR"] = str(self.inst)
            env["ANSIBLE_INVENTORY"] = str(instance.inventory_file(self.inst))
        return {**env, **extra}

    def secrets(self, name: str) -> Path:
        return instance.secrets_dir(self.inst) / name

    def sops(self, *args, cwd=None, stdin=None, check=True):
        return subprocess.run(["sops", *args], cwd=cwd or self.root, env=self.env(), input=stdin, capture_output=True, text=True,
                              check=check)

    def write(self, name: str, doc: dict) -> None:
        """Encrypt as an operator would by hand: from the instance directory, where sops finds its .sops.yaml."""
        path = self.secrets(name)
        out = self.sops("encrypt", "--input-type", "yaml", "--output-type", "yaml", "--filename-override",
                        str(path.relative_to(self.inst)), "/dev/stdin", cwd=self.inst, stdin=yaml.safe_dump(doc)).stdout
        path.write_text(out)

    def read(self, name: str) -> dict:
        return yaml.safe_load(self.sops("decrypt", "--output-type", "yaml", str(self.secrets(name))).stdout)

    def recipients(self, name: str) -> list[str]:
        return [a["recipient"] for a in yaml.safe_load(self.secrets(name).read_text())["sops"]["age"]]


def workflow_step(workflow: str, name: str) -> dict:
    doc = yaml.safe_load((ROOT / ".github/workflows" / f"platform-{workflow}.yml").read_text())
    return next(s for job in doc["jobs"].values() for s in job["steps"] if s.get("name") == name)


def step_script(step: dict) -> str:
    return re.sub(r"\$\{\{[^}]*\}\}", "X", step["run"])

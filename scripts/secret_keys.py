"""Which keys of the instance's core SOPS files the roles read, and which the committed file holds (key names are plaintext in SOPS files)."""
import re
from pathlib import Path

import yaml

import core_secret_keys
import instance
import tenant_model

ROOT = Path(__file__).resolve().parent.parent
DOTTED = re.compile(r"edge_secrets\.([a-z][a-z_0-9]*)")
SUBSCRIPT = re.compile(r"edge_secrets\[\s*['\"]([a-z][a-z_0-9]*)['\"]\s*\]")
INDIRECT = re.compile(r"edge_secrets\[\s*item\.key\s*\]")  # the loop items then carry `key: <name>`
LOOP_KEY = re.compile(r"\bkey:\s*([a-z][a-z_0-9]*)")
# The inventory names some SOPS keys indirectly: edge_secrets[item.password_key] (DB roles), edge_secrets[gate_sops_key] (app VMs).
PASSWORD_KEY = re.compile(r"""['"]?\b(?:password_key|gate_sops_key)['"]?:\s*['"]?([a-z][a-z_0-9]*)""")
# A template loop `{% for app in <registry> %}` reading edge_secrets[app.key]: the inventory list's items carry `key: <name>`.
REGISTRY_LOOP = re.compile(r"\{%-?\s*for\s+(\w+)\s+in\s+(\w+)")


def instance_files(inst: Path) -> list[Path]:
    """The inventory's YAML files and the tenant registry: where the instance can name a key."""
    files = sorted(f for f in instance.inventory_dir(inst).rglob("*") if f.is_file() and f.suffix in (".yml", ".yaml"))
    return files + [f for f in [instance.registry_file(inst)] if f.is_file()]


def inventory_lists(inst: Path) -> dict[str, list]:
    out: dict[str, list] = {}
    for f in instance_files(inst):
        doc = yaml.safe_load(f.read_text())
        for k, v in (doc.items() if isinstance(doc, dict) else ()):
            if isinstance(v, list):
                out.setdefault(k, []).extend(v)
    return out


def used_keys(root: Path = ROOT, inst: Path | None = None) -> set[str]:
    """The keys the roles and playbooks under root read, with those the instance (default: the resolved one) names."""
    inst = inst or instance.instance_dir()
    used: set[str] = set()
    registries = inventory_lists(inst)
    platform = [f for base in (root / "roles", root / "playbooks") for f in base.rglob("*")
                if f.is_file() and f.suffix in (".yml", ".yaml", ".j2")]
    for f in platform + instance_files(inst):
        text = f.read_text()
        used |= set(DOTTED.findall(text)) | set(SUBSCRIPT.findall(text)) | set(PASSWORD_KEY.findall(text))
        if INDIRECT.search(text):
            used |= set(LOOP_KEY.findall(text))
        for var, registry in REGISTRY_LOOP.findall(text):
            if re.search(rf"edge_secrets\[\s*{var}\.key\s*\]", text):
                used |= {i["key"] for i in registries.get(registry, []) if isinstance(i, dict) and isinstance(i.get("key"), str)}
    v = tenant_model.load_vars(*(f for f in instance.edge_vars_files(inst) if f.is_file()))
    used |= tenant_model.secret_keys(inst, v)
    # Read only inside a role or tasks the switch skips (the edge's repository, the DB host's side): not used while it is off.
    off = set(core_secret_keys.PGBACKREST_REPO_KEYS + core_secret_keys.PKI_KEYS + core_secret_keys.PGBACKREST_DB_KEYS)
    return used if v.get("pgbackrest_repo_enabled") else used - off


def file_keys(path: Path | None = None) -> set[str]:
    """The key names of one SOPS file, or of the instance's core files and its tenants' files (a tenant's under their flat names)."""
    if path:
        return set(yaml.safe_load(path.read_text())) - {"sops"}
    core = {k for f in instance.secret_files() for k in yaml.safe_load(f.read_text())} - {"sops"}
    files = {n: {k: None for k in yaml.safe_load(f.read_text()) if k != "sops"} for n, f in instance.tenant_secret_files().items()}
    v = tenant_model.load_vars(*(f for f in instance.edge_vars_files() if f.is_file()))
    return set(tenant_model.flatten_files(tenant_model.build(v, instance.instance_dir()), dict.fromkeys(core), files))

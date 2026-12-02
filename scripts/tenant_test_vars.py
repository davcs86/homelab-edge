#!/usr/bin/env python3
"""Template harnesses' vars: the inventory's plus edge_tenant_model, built from the real registry or, given a registry file
(scripts/tenant-fixtures/registry.yml), from its tenants, links and pins in place of the inventory's.

  tenant_test_vars.py [registry.yml]   prints {"edge_tenant_model": ...} as JSON, for `ansible ... -e @file`"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tenant_model  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FIXTURE_REGISTRY = ROOT / "scripts/tenant-fixtures/registry.yml"


def with_model(vars: dict, registry: Path | None = None) -> dict:
    root = ROOT
    if registry is not None:
        vars = {**vars, **yaml.safe_load(Path(registry).read_text())}
        root = Path(registry).parent
    return {**vars, "edge_tenant_model": tenant_model.build(vars, root)}


def with_edited_fixtures(vars: dict, manifests: dict | None = None, registry=None) -> dict:
    """with_model over a temporary copy of the fixtures after editing manifests ({tenant: fn(manifest)}) and the registry."""
    d = Path(tempfile.mkdtemp())
    try:
        shutil.copytree(FIXTURE_REGISTRY.parent, d, dirs_exist_ok=True)
        for name, edit in (manifests or {}).items():
            path = d / name / "manifest.yml"
            manifest = yaml.safe_load(path.read_text())
            edit(manifest)
            path.write_text(yaml.safe_dump(manifest, sort_keys=False))
        reg = yaml.safe_load((d / "registry.yml").read_text())
        if registry:
            registry(reg)
        (d / "registry.yml").write_text(yaml.safe_dump(reg, sort_keys=False))
        return with_model(vars, d / "registry.yml")
    finally:
        shutil.rmtree(d)


if __name__ == "__main__":
    model = with_model(tenant_model.load_vars(ROOT / "inventories/prod/group_vars/all"),
                       Path(sys.argv[1]) if len(sys.argv) > 1 else None)["edge_tenant_model"]
    print(json.dumps({"edge_tenant_model": model}))

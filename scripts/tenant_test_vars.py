#!/usr/bin/env python3
"""Template harnesses' vars: the inventory's plus edge_tenant_model, built from the real registry or, given a registry file
(scripts/tenant-fixtures/registry.yml), from its tenants, links and pins in place of the inventory's.

  tenant_test_vars.py --out FILE [registry.yml]   writes {"edge_tenant_model": ...} as JSON to FILE (mode 0600), for
                                                  `ansible ... -e @FILE`; prints nothing"""
import argparse
import json
import os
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


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("registry", nargs="?")
    args = ap.parse_args(argv)
    model = with_model(tenant_model.load_vars(ROOT / "inventories/prod/group_vars/all"),
                       Path(args.registry) if args.registry else None)["edge_tenant_model"]
    Path(args.out).unlink(missing_ok=True)
    with os.fdopen(os.open(args.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        json.dump({"edge_tenant_model": model}, f)


if __name__ == "__main__":
    main()

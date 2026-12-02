#!/usr/bin/env python3
"""Template harnesses' vars: the inventory's plus edge_tenant_model, built from the real registry or, given a registry file
(scripts/tenant-fixtures/registry.yml), from its tenants, links and pins in place of the inventory's (beside them with
--beside-real).

  tenant_test_vars.py --out FILE [--beside-real] [registry.yml]   writes {"edge_tenant_model": ...} as JSON to FILE
                                                  (mode 0600), for `ansible ... -e @FILE`; prints nothing"""
import argparse
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import instance  # noqa: E402
import tenant_model  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FIXTURE_REGISTRY = ROOT / "scripts/tenant-fixtures/registry.yml"
LDAP_FIXTURE_REGISTRY = ROOT / "scripts/tenant-fixtures/registry-ldap.yml"


def with_model(vars: dict, registry: Path | None = None) -> dict:
    root = instance.instance_dir()
    if registry is not None:
        vars = {**vars, **yaml.safe_load(Path(registry).read_text())}
        root = Path(registry).parent
    return {**vars, "edge_tenant_model": tenant_model.build(vars, root)}


def with_fixtures_beside_real(vars: dict, registry: Path) -> dict:
    """with_model over the real registry plus a fixture registry's tenants, links and pins, as one model in one tree."""
    d = Path(tempfile.mkdtemp())
    try:
        shutil.copytree(Path(registry).parent, d, dirs_exist_ok=True)
        if instance.tenants_dir().is_dir():
            shutil.copytree(instance.tenants_dir(), d / "tenants", dirs_exist_ok=True)
        fixture = yaml.safe_load(Path(registry).read_text())
        merged = {**vars, **fixture, **{k: (vars.get(k) or []) + (fixture.get(k) or []) for k in ("edge_tenants", "edge_links")}}
        return {**merged, "edge_tenant_model": tenant_model.build(merged, d)}
    finally:
        shutil.rmtree(d)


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
    ap.add_argument("--beside-real", action="store_true")
    ap.add_argument("registry", nargs="?")
    args = ap.parse_args(argv)
    if args.beside_real and not args.registry:
        ap.error("--beside-real needs a registry file")
    v = tenant_model.load_vars(*instance.edge_vars_files())
    built = with_fixtures_beside_real(v, Path(args.registry)) if args.beside_real else with_model(
        v, Path(args.registry) if args.registry else None)
    model = built["edge_tenant_model"]
    Path(args.out).unlink(missing_ok=True)
    with os.fdopen(os.open(args.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        json.dump({"edge_tenant_model": model}, f)


if __name__ == "__main__":
    main()

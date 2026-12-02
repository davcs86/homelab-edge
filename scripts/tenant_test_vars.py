#!/usr/bin/env python3
"""Template harnesses' vars: the inventory's plus edge_tenant_model, built from the real registry or, given a registry file
(scripts/tenant-fixtures/registry.yml), from its tenants, links and pins in place of the inventory's.

  tenant_test_vars.py [registry.yml]   prints {"edge_tenant_model": ...} as JSON, for `ansible ... -e @file`"""
import json
import sys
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


if __name__ == "__main__":
    model = with_model(tenant_model.load_vars(ROOT / "inventories/prod/group_vars/all"),
                       Path(sys.argv[1]) if len(sys.argv) > 1 else None)["edge_tenant_model"]
    print(json.dumps({"edge_tenant_model": model}))

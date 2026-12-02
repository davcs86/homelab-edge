"""Ansible filters over scripts/tenant_model.py: tenant_model builds the model, tenant_render one tenant's env and files."""
import sys
from pathlib import Path

from ansible.errors import AnsibleFilterError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import tenant_model as _model  # noqa: E402


def tenant_model(variables, root):
    try:
        return _model.build(variables, Path(root))
    except _model.TenantError as e:
        raise AnsibleFilterError(f"tenant model: {e}") from None


def tenant_render(tenant, secrets, variables):
    try:
        return _model.render(tenant, secrets, variables)
    except _model.TenantError as e:
        raise AnsibleFilterError(f"tenant render: {e}") from None


class FilterModule:
    def filters(self):
        return {"tenant_model": tenant_model, "tenant_render": tenant_render}

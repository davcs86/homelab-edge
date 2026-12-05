"""Ansible filters over scripts/tenant_model.py: tenant_model builds the model, tenant_render one tenant's env and files,
tenant_secret_problems what render would refuse in its secrets and settings, by key and setting path."""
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


def tenant_flat_secrets(tenant, tenant_file, secrets):
    return _model.flat_secrets(tenant, tenant_file or {}, secrets)


def tenant_render(tenant, secrets, variables):
    try:
        return _model.render(tenant, secrets, variables)
    except _model.TenantError as e:
        raise AnsibleFilterError(f"tenant render: {e}") from None


def tenant_secret_problems(tenant, secrets, variables):
    return _model.secret_problems(tenant, secrets, variables)


class FilterModule:
    def filters(self):
        return {"tenant_model": tenant_model, "tenant_flat_secrets": tenant_flat_secrets, "tenant_render": tenant_render, "tenant_secret_problems": tenant_secret_problems}

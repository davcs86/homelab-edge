"""The environment a test hands any child process: an allow-list, never the caller's, so no credential reaches Ansible.
DIGITALOCEAN_TOKEN is set empty on purpose: do_infra reads it from the environment."""
import atexit
import os
import shutil
import tempfile

PASSED = ("PATH", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "VIRTUAL_ENV", "TMPDIR")
_home = []


def child_env(extra=None):
    if not _home:
        _home.append(tempfile.mkdtemp(prefix="test-home-"))
        atexit.register(shutil.rmtree, _home[0], True)
    env = {k: os.environ[k] for k in PASSED if k in os.environ}
    env.update(HOME=_home[0], DIGITALOCEAN_TOKEN="")
    env.update(extra or {})
    return env

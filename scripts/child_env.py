"""The environment a test hands any child process: an allow-list, never the caller's, so no credential reaches Ansible.
DIGITALOCEAN_TOKEN is set empty on purpose: do_infra reads it from the environment.

  child_env.py [NAME=VALUE | NAME]...   prints that environment NUL-separated, for scripts/child_env.sh (NAME: the caller's)"""
import atexit
import os
import shutil
import sys
import tempfile

PASSED = ("PATH", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "VIRTUAL_ENV", "TMPDIR")
_home = []


def child_env(extra=None):
    extra = extra or {}
    if extra.get("DIGITALOCEAN_TOKEN"):
        raise ValueError("child_env: DIGITALOCEAN_TOKEN must stay empty")
    for key, value in extra.items():
        if key.endswith(("_TOKEN", "_KEY", "_SECRET", "_PASSWORD")) and value and value == os.environ.get(key):
            raise ValueError(f"child_env: {key} is the caller's own value")
    if not _home:
        _home.append(tempfile.mkdtemp(prefix="test-home-"))
        atexit.register(shutil.rmtree, _home[0], True)
    env = {k: os.environ[k] for k in PASSED if k in os.environ}
    env.update(HOME=_home[0], DIGITALOCEAN_TOKEN="")
    env.update(extra)
    return env


if __name__ == "__main__":
    pairs = [a.split("=", 1) if "=" in a else (a, os.environ.get(a)) for a in sys.argv[1:]]
    env = child_env({k: v for k, v in pairs if v is not None})
    sys.stdout.write("".join(f"{k}={v}\0" for k, v in env.items()))

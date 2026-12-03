"""The environment a test hands any child process: an allow-list, never the caller's, so no credential reaches Ansible.
DIGITALOCEAN_TOKEN is set empty on purpose: do_infra reads it from the environment.

  child_env.py [NAME=VALUE | NAME]...   prints that environment NUL-separated, for scripts/child_env.sh (NAME: the caller's)
  child_env.py --names                  prints the names child_env() sets, space-separated"""
import atexit
import os
import shutil
import subprocess
import sys
import tempfile

PASSED = ("PATH", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "VIRTUAL_ENV", "TMPDIR")
SET = ("HOME", "DIGITALOCEAN_TOKEN")
RERUN = "--child-env"  # marks the re-run; it is honoured only in an environment of allow-listed names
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


def rerun(argv, extra=None):
    """Runs this script again, once, under child_env(extra) and exits with its status; in that re-run, drops RERUN from
    argv and returns. RERUN in any other environment exits 2, naming the unexpected variables."""
    extra = extra or {}
    if argv[1:2] == [RERUN]:
        unexpected = sorted(set(os.environ) - {*PASSED, *SET, *extra})
        if unexpected:
            print(f"{RERUN} is for the re-run only; unexpected variables: {' '.join(unexpected)}", file=sys.stderr)
            sys.exit(2)
        del argv[1]
        return
    sys.exit(subprocess.run([sys.executable, argv[0], RERUN, *argv[1:]], env=child_env(extra)).returncode)


if __name__ == "__main__" and sys.argv[1:] == ["--names"]:
    print(" ".join((*PASSED, *SET)))
elif __name__ == "__main__":
    pairs = [a.split("=", 1) if "=" in a else (a, os.environ.get(a)) for a in sys.argv[1:]]
    env = child_env({k: v for k, v in pairs if v is not None})
    sys.stdout.write("".join(f"{k}={v}\0" for k, v in env.items()))

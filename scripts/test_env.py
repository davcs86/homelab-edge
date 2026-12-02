"""The environment tests hand to a child process that runs Ansible, a workflow step or a script against a copied tree: an
allow-list, never the caller's environment, so no credential of the session reaches a play or a step. DIGITALOCEAN_TOKEN
is set empty on purpose: roles/do_infra asserts a token before its first API call, so a provision play stops there."""
import atexit
import os
import shutil
import tempfile

ALLOWED = ("PATH", "LANG", "LANGUAGE", "TZ", "TMPDIR", "TMP", "TEMP", "VIRTUAL_ENV",
           "HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "NO_PROXY", "no_proxy",
           "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE")
_home = None


def scratch_home() -> str:
    """One empty HOME per test process: no ssh keys, ssh config, gh or cloud credentials of the session's user."""
    global _home
    if _home is None:
        _home = tempfile.mkdtemp(prefix="edge-test-home-")
        atexit.register(shutil.rmtree, _home, True)
    return _home


def safe_env(**extra) -> dict:
    env = {k: v for k, v in os.environ.items() if k in ALLOWED or k.startswith("LC_")}
    env["HOME"] = scratch_home()
    env.update(extra)
    env["DIGITALOCEAN_TOKEN"] = ""
    return env

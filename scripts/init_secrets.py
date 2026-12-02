#!/usr/bin/env python3
"""Generate secrets/edge.sops.yaml without plaintext ever touching disk.

Operator-chosen values come from the environment (GitHub environment secrets in CI):
  DESEC_TOKEN, HC_PING_URL, ADMIN_CONSOLE_PASSWORD, NTFY_DAVID_PASSWORD
Everything else (ntfy publisher credentials, Gatus heartbeat tokens, database role passwords, pgBackRest mTLS PKI,
the database host's TLS CA, commsgun's SMTP TLS set, the Authelia and lldap secrets, the OIDC client secrets with their pbkdf2
hashes, the OIDC JWKS key, and what the tenant manifests declare as generated, with their OIDC client pairs) is generated here.
Usage: init_secrets.py <edge-tls-hostname> <output.sops.yaml>   (needs: sops, openssl, python bcrypt)
       init_secrets.py --fill-missing <existing.sops.yaml>      adds only the generated credentials the file lacks; the
                                                                 file is decrypted in memory and nothing existing changes
"""
import base64
import hashlib
import os
import secrets
import string
import subprocess
import sys
import tempfile
from pathlib import Path

import bcrypt
import yaml

import tenant_model

ROOT = Path(__file__).resolve().parent.parent

REQUIRED = ["DESEC_TOKEN", "HC_PING_URL", "ADMIN_CONSOLE_PASSWORD", "NTFY_DAVID_PASSWORD"]


def run(*cmd: str, stdin: bytes | None = None) -> bytes:
    return subprocess.run(cmd, input=stdin, check=True, capture_output=True).stdout


def ntfy_token() -> str:
    alphabet = string.ascii_lowercase + string.digits
    return "tk_" + "".join(secrets.choice(alphabet) for _ in range(29))


def bcrypt_hash(pw: str) -> str:
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt(rounds=10)).decode()


P256_ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551


def generate_vapid_private_key() -> str:
    """Raw P-256 scalar d, 1 <= d < n, as unpadded base64url (43 characters)."""
    while True:
        raw = secrets.token_bytes(32)
        if 1 <= int.from_bytes(raw, "big") < P256_ORDER:
            return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def pbkdf2_sha512_digest(secret: str, salt: bytes | None = None, iterations: int = 310000) -> str:
    """Authelia's `$pbkdf2-sha512$<iterations>$<salt>$<digest>`, in adapted base64 (`+` as `.`, no padding)."""
    salt = secrets.token_bytes(16) if salt is None else salt
    digest = hashlib.pbkdf2_hmac("sha512", secret.encode(), salt, iterations, dklen=64)
    b64 = lambda b: base64.b64encode(b).decode().rstrip("=").replace("+", ".")  # noqa: E731
    return f"$pbkdf2-sha512${iterations}${b64(salt)}${b64(digest)}"


def rsa_private_key_pem() -> str:
    return run("openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048").decode()


# Plain credentials that can be added to an existing file without touching anything else.
CORE_GENERATED = {
    "ntfy_alerts_password_bcrypt": lambda: bcrypt_hash(secrets.token_urlsafe(32)),
    "ntfy_alerts_token": ntfy_token,
    "gatus_heartbeat_pve_token": lambda: secrets.token_urlsafe(32),
    "gatus_heartbeat_backup_token": lambda: secrets.token_urlsafe(32),
    "gatus_heartbeat_db_token": lambda: secrets.token_urlsafe(32),
    "gatus_heartbeat_pgbackrest_token": lambda: secrets.token_urlsafe(32),
    "db_role_admin_password": lambda: secrets.token_urlsafe(32),
    "db_role_superadmin_password": lambda: secrets.token_urlsafe(32),
    "db_role_xstockstrat_production_password": lambda: secrets.token_urlsafe(32),
    "db_role_xstockstrat_staging_password": lambda: secrets.token_urlsafe(32),
    **{k: lambda: secrets.token_urlsafe(36) for k in (
        "commsgun_session_secret", "commsgun_admin_api_token",
        "commsgun_app_key_xstockstrat", "commsgun_app_key_xstockstrat_staging", "commsgun_app_key_ops", "commsgun_app_key_authelia",
        "happybabytracker_internal_api_token", "happybabytracker_session_seal_key")},
    "happybabytracker_vapid_private_key": generate_vapid_private_key,
    **{k: lambda: secrets.token_urlsafe(48) for k in (
        "authelia_session_secret", "authelia_storage_encryption_key", "authelia_reset_password_jwt_secret", "authelia_oidc_hmac_secret",
        "authelia_ldap_bind_password", "lldap_jwt_secret", "lldap_key_seed", "lldap_admin_password")},
    "authelia_oidc_jwks_key": rsa_private_key_pem,
}
# Each is created whole with its `<key>_pbkdf2` hash (Authelia's copy); fill-missing refuses half a pair.
CORE_OIDC_CLIENT_KEYS = ["authelia_client_secret_xstockstrat_web", "authelia_client_secret_xstockstrat_staging_web",
                         "authelia_client_secret_commsgun", "authelia_client_secret_happybabytracker"]
OPERATOR_KEYS = ["desec_token", "healthchecks_ping_url", "admin_console_password_hash", "ntfy_david_password_bcrypt"]
PKI_KEYS = [f"pgbackrest_tls_{n}_{k}" for n in ("ca", "server", "client") for k in ("crt", "key")]
# Values the owner adds with `sops set` (gate public keys, Resend key, sender map); neither mode writes them, fill-missing
# does not require them, and overwrite drops them (add them again).
CORE_HAND_KEYS = [f"app_gate_xstockstrat_{env}_public_key" for env in ("staging", "production")] + ["resend_api_key", "commsgun_senders"]
# Sets that are created whole, never completed: the TLS CA of the database host, and the certs the pull direction adds.
DB_TLS_KEYS = [f"db_tls_{n}_{k}" for n in ("ca", "server") for k in ("crt", "key")]
# commsgun's SMTP listener: its CA (trusted by Authelia's notifier) and server cert, created whole.
SMTP_TLS_KEYS = [f"commsgun_smtp_tls_{n}_{k}" for n in ("ca", "server") for k in ("crt", "key")]
PGBACKREST_DB_KEYS = ["pgbackrest_db_server_crt", "pgbackrest_db_server_key", "pgbackrest_edge_client_crt", "pgbackrest_edge_client_key"]


def token(length: int) -> str:
    return secrets.token_urlsafe(-(-3 * length // 4))[:length]


def key_sets(model: dict) -> dict:
    """GENERATED, OIDC_CLIENT_KEYS and HAND_KEYS: the core's plus the tenant model's; TENANT_TLS_SETS: base key -> server name."""
    generated, tls_sets = dict(CORE_GENERATED), {}
    for g in model["generated_secrets"]:
        if g["kind"] == "tls_set":
            tls_sets[g["key"]] = g["params"]["server_name"]
        elif g["kind"] == "p256_scalar":
            generated[g["key"]] = generate_vapid_private_key
        elif "length" not in g["params"]:
            sys.exit(f"tenant secret {g['key']} is a token without a length; the manifest must state one")
        else:
            generated[g["key"]] = lambda n=g["params"]["length"]: token(n)
    return {"GENERATED": generated, "OIDC_CLIENT_KEYS": CORE_OIDC_CLIENT_KEYS + model["oidc_pairs"],
            "HAND_KEYS": CORE_HAND_KEYS + model["owner_secrets"], "TENANT_TLS_SETS": tls_sets}


_KEY_SETS = key_sets(tenant_model.build(tenant_model.load_vars(ROOT / "inventories/prod/group_vars/all"), ROOT))
GENERATED, OIDC_CLIENT_KEYS = _KEY_SETS["GENERATED"], _KEY_SETS["OIDC_CLIENT_KEYS"]
HAND_KEYS, TENANT_TLS_SETS = _KEY_SETS["HAND_KEYS"], _KEY_SETS["TENANT_TLS_SETS"]


def tenant_tls_keys(base: str) -> list[str]:
    return [f"{base}_{m}" for m in tenant_model.TLS_MEMBERS]


def oidc_client_pairs(keys: list[str] | None = None) -> dict:
    out = {}
    keys = OIDC_CLIENT_KEYS if keys is None else keys
    for k in keys:
        out[k] = secrets.token_urlsafe(48)
        out[f"{k}_pbkdf2"] = pbkdf2_sha512_digest(out[k])
    return out


def inventory_var(name: str) -> str:
    return str(yaml.safe_load((ROOT / "inventories/prod/group_vars/all/main.yml").read_text())[name])


def encrypt_to(doc: dict, out: str) -> None:
    plaintext = yaml.safe_dump(doc, sort_keys=True).encode()
    encrypted = run("sops", "encrypt", "--input-type", "yaml", "--output-type", "yaml",
                    "--filename-override", out, "/dev/stdin", stdin=plaintext)
    tmp = out + ".tmp"
    try:
        with open(tmp, "wb") as f:
            f.write(encrypted)
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def fill_missing(path: str) -> None:
    current = yaml.safe_load(run("sops", "decrypt", "--output-type", "yaml", path)) or {}
    cannot = [k for k in OPERATOR_KEYS + PKI_KEYS if k not in current]
    if cannot:
        sys.exit(f"{path} lacks keys this mode cannot create: {', '.join(cannot)} "
                 "(operator values come from environment secrets and the PKI is generated as one set; regenerate with overwrite)")
    for group in (DB_TLS_KEYS, PGBACKREST_DB_KEYS, SMTP_TLS_KEYS, *map(tenant_tls_keys, TENANT_TLS_SETS)):
        have = [k for k in group if k in current]
        if have and len(have) != len(group):
            sys.exit(f"{path} holds only part of the set {', '.join(group)}; a certificate set is created whole, so fix it by hand or regenerate with overwrite")
    for k in OIDC_CLIENT_KEYS:
        if (k in current) != (f"{k}_pbkdf2" in current):
            sys.exit(f"{path} holds only half of the client secret pair {k}, {k}_pbkdf2; a pair is created whole, so fix it by hand or regenerate with overwrite")
    new = {k: GENERATED[k]() for k in GENERATED if k not in current}
    new |= oidc_client_pairs([k for k in OIDC_CLIENT_KEYS if k not in current])
    if not all(k in current for k in DB_TLS_KEYS):
        new |= db_tls_pki()
    if not all(k in current for k in SMTP_TLS_KEYS):
        new |= smtp_tls_pki()
    for base, server_name in TENANT_TLS_SETS.items():
        if not all(k in current for k in tenant_tls_keys(base)):
            new |= tls_set_pki(base, server_name)
    if not all(k in current for k in PGBACKREST_DB_KEYS):
        new |= pgbackrest_db_pki(current["pgbackrest_tls_ca_crt"], current["pgbackrest_tls_ca_key"])
    if not new:
        print("nothing to add")
        return
    encrypt_to({**current, **new}, path)
    print(f"added {', '.join(new)} to {path}")


def pki(edge_host: str, client_cn: str) -> dict:
    """Private CA plus server/client certs for pgBackRest mutual TLS (ECDSA P-256 for broad TLS 1.2 support; 10y CA, 3y leaves)."""
    with tempfile.TemporaryDirectory() as d:
        p = lambda n: os.path.join(d, n)  # noqa: E731
        run("openssl", "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", p("ca.key"))
        run("openssl", "req", "-x509", "-new", "-key", p("ca.key"), "-days", "3650",
            "-subj", "/CN=homelab-pgbackrest-ca", "-out", p("ca.crt"))
        for name, cn, ext in (
            ("server", edge_host, f"subjectAltName=DNS:{edge_host}\nextendedKeyUsage=serverAuth"),
            ("client", client_cn, "extendedKeyUsage=clientAuth"),
        ):
            run("openssl", "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", p(f"{name}.key"))
            run("openssl", "req", "-new", "-key", p(f"{name}.key"), "-subj", f"/CN={cn}", "-out", p(f"{name}.csr"))
            with open(p(f"{name}.ext"), "w") as f:
                f.write(ext + "\n")
            run("openssl", "x509", "-req", "-in", p(f"{name}.csr"), "-CA", p("ca.crt"), "-CAkey", p("ca.key"),
                "-CAcreateserial", "-days", "1095", "-extfile", p(f"{name}.ext"), "-out", p(f"{name}.crt"))
        read = lambda n: open(p(n)).read()  # noqa: E731
        return {
            "pgbackrest_tls_ca_crt": read("ca.crt"),
            "pgbackrest_tls_ca_key": read("ca.key"),
            "pgbackrest_tls_server_crt": read("server.crt"),
            "pgbackrest_tls_server_key": read("server.key"),
            "pgbackrest_tls_client_crt": read("client.crt"),
            "pgbackrest_tls_client_key": read("client.key"),
        }


def issue(ca_crt: str, ca_key: str, cn: str, ext: str) -> tuple[str, str]:
    """ECDSA P-256 leaf signed by a CA given as PEM text, with a random serial (3y)."""
    with tempfile.TemporaryDirectory() as d:
        p = lambda n: os.path.join(d, n)  # noqa: E731
        for name, pem in (("ca.crt", ca_crt), ("ca.key", ca_key)):
            fd = os.open(p(name), os.O_WRONLY | os.O_CREAT, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(pem)
        run("openssl", "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", p("leaf.key"))
        run("openssl", "req", "-new", "-key", p("leaf.key"), "-subj", f"/CN={cn}", "-out", p("leaf.csr"))
        with open(p("leaf.ext"), "w") as f:
            f.write(ext + "\n")
        run("openssl", "x509", "-req", "-in", p("leaf.csr"), "-CA", p("ca.crt"), "-CAkey", p("ca.key"),
            "-set_serial", "0x" + secrets.token_hex(8), "-days", "1095", "-extfile", p("leaf.ext"), "-out", p("leaf.crt"))
        return Path(p("leaf.crt")).read_text(), Path(p("leaf.key")).read_text()


def db_host() -> str:
    return f"db.{inventory_var('magicdns_base_domain').replace('{{ domain }}', inventory_var('domain'))}"


def db_tls_pki() -> dict:
    """Separate private CA (10y) and a server cert for PostgreSQL and PgBouncer; not shared with the pgBackRest PKI."""
    with tempfile.TemporaryDirectory() as d:
        run("openssl", "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", os.path.join(d, "ca.key"))
        run("openssl", "req", "-x509", "-new", "-key", os.path.join(d, "ca.key"), "-days", "3650",
            "-subj", "/CN=homelab-db-tls-ca", "-out", os.path.join(d, "ca.crt"))
        ca_crt, ca_key = Path(d, "ca.crt").read_text(), Path(d, "ca.key").read_text()
    host = db_host()
    crt, key = issue(ca_crt, ca_key, host, f"subjectAltName=DNS:{host}\nextendedKeyUsage=serverAuth")
    return {"db_tls_ca_crt": ca_crt, "db_tls_ca_key": ca_key, "db_tls_server_crt": crt, "db_tls_server_key": key}


def tls_set_pki(base: str, server_name: str, ca_cn: str | None = None) -> dict:
    """Private CA (10y) and a server cert (3y) for server_name, as <base>_ca_crt, _ca_key, _server_crt, _server_key."""
    with tempfile.TemporaryDirectory() as d:
        run("openssl", "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", os.path.join(d, "ca.key"))
        run("openssl", "req", "-x509", "-new", "-key", os.path.join(d, "ca.key"), "-days", "3650",
            "-subj", f"/CN={ca_cn or 'homelab-' + base.replace('_', '-') + '-ca'}", "-out", os.path.join(d, "ca.crt"))
        ca_crt, ca_key = Path(d, "ca.crt").read_text(), Path(d, "ca.key").read_text()
    crt, key = issue(ca_crt, ca_key, server_name, f"subjectAltName=DNS:{server_name}\nextendedKeyUsage=serverAuth")
    return {f"{base}_ca_crt": ca_crt, f"{base}_ca_key": ca_key, f"{base}_server_crt": crt, f"{base}_server_key": key}


def smtp_tls_pki() -> dict:
    """The STARTTLS set of commsgun's SMTP listener, named as Authelia's tls.server_name."""
    return tls_set_pki("commsgun_smtp_tls", inventory_var("commsgun_smtp_tls_server_name"), "homelab-commsgun-smtp-ca")


def pgbackrest_db_pki(ca_crt: str, ca_key: str) -> dict:
    """The database host's pgBackRest server cert and the edge's client cert, from the existing pgBackRest CA."""
    host = db_host()
    server = issue(ca_crt, ca_key, host, f"subjectAltName=DNS:{host}\nextendedKeyUsage=serverAuth")
    client = issue(ca_crt, ca_key, inventory_var("pgbackrest_edge_client_cn"), "extendedKeyUsage=clientAuth")
    return {"pgbackrest_db_server_crt": server[0], "pgbackrest_db_server_key": server[1],
            "pgbackrest_edge_client_crt": client[0], "pgbackrest_edge_client_key": client[1]}


def main() -> None:
    if len(sys.argv) == 3 and sys.argv[1] == "--fill-missing":
        fill_missing(sys.argv[2])
        return
    edge_host, out, client_cn = sys.argv[1], sys.argv[2], (sys.argv[3] if len(sys.argv) > 3 else "db-pgbackrest")
    missing = [k for k in REQUIRED if not os.environ.get(k)]
    if missing:
        sys.exit(f"missing environment: {', '.join(missing)}")
    if len(os.environ["ADMIN_CONSOLE_PASSWORD"]) < 16 or len(os.environ["NTFY_DAVID_PASSWORD"]) < 16:
        sys.exit("ADMIN_CONSOLE_PASSWORD and NTFY_DAVID_PASSWORD must be at least 16 characters")

    doc = {
        "desec_token": os.environ["DESEC_TOKEN"],
        "healthchecks_ping_url": os.environ["HC_PING_URL"],
        "admin_console_password_hash": run("openssl", "passwd", "-6", "-stdin",
                                           stdin=os.environ["ADMIN_CONSOLE_PASSWORD"].encode()).decode().strip(),
        "ntfy_david_password_bcrypt": bcrypt_hash(os.environ["NTFY_DAVID_PASSWORD"]),
        **{k: gen() for k, gen in GENERATED.items()},
        **oidc_client_pairs(),
        **(base := pki(edge_host, client_cn)),
        **db_tls_pki(),
        **smtp_tls_pki(),
        **{k: v for base, name in TENANT_TLS_SETS.items() for k, v in tls_set_pki(base, name).items()},
        **pgbackrest_db_pki(base["pgbackrest_tls_ca_crt"], base["pgbackrest_tls_ca_key"]),
    }
    encrypt_to(doc, out)
    print(f"wrote {out} ({len(doc)} keys)")


if __name__ == "__main__":
    main()

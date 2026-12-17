"""Kit-specific notes that seed the notes part of each kit's README.md.

gen_readmes.py uses these only when a README has no notes block yet. After that the block in
README.md is the place to edit: regenerating keeps it. Each entry is a list of bullet texts.
"""

from __future__ import annotations

# Notes for tools in toolkit/tools, by tool name.
NOTES: dict[str, list[str]] = {
    "duckdb": [
        "**Read-only:** the file is opened read-only, so it never changes and can be checked "
        "while another process holds it read-only, but not while a writer holds the lock.",
        "**MotherDuck:** use an `md:` path and set `DUCKDB_MOTHERDUCK_TOKEN`.",
        "**Version mismatch:** a file written by a newer DuckDB cannot be opened by an older one; "
        "the error names both storage versions.",
    ],
    "mssql": [
        "**Encryption:** `request` (default) encrypts when the server supports it; Azure SQL "
        "needs `require`.",
        "**Named instances:** set `MSSQL_INSTANCE`; without a port the SQL Browser (UDP 1434) "
        "must answer.",
        "**Windows logins** use `DOMAIN\\\\user` (NTLM). Kerberos is not supported by this driver.",
        "**Error 18456** is a failed login; the server log has the state that says why.",
        "**Linux packages** carry pymssql 2.3 (the last manylinux2014 wheel).",
    ],
    "mysql": [
        "**TLS:** `MYSQL_SSL=off` (default), `on` (encrypt without checking the certificate) or "
        "`verify`. Servers with `require_secure_transport` refuse plain connections (error "
        "3159).",
        "**caching_sha2_password** over plain connections needs TLS or the server's RSA key; "
        "use `MYSQL_SSL=on` when the login fails with an auth plugin error.",
        "**Host not allowed (1130):** the account exists but not for this client's host.",
        "**MariaDB, TiDB, SingleStore, Aurora** speak the same protocol.",
    ],
    "postgres": [
        "**DSN or fields:** `PG_DSN` (URI or `key=value`) or host, port, database and user. "
        "Passwords inside the DSN are scrubbed from output.",
        "**TLS:** libpq's default `prefer` encrypts when possible but does not check the "
        "certificate. Use `verify-full` with `PG_SSLROOTCERT` to check it.",
        "**pg_hba.conf** errors (`no pg_hba.conf entry`) mean the server refuses this client "
        "address, user or database; exit 3.",
        "**CockroachDB, YugabyteDB, Greenplum, AlloyDB, Aurora** work as is.",
    ],
    "sqlite": [
        "**Read-only:** the file is opened with `mode=ro`, so nothing changes.",
        "**Access checks** open the file for reading and writing without changing it, and "
        "create a temporary file in the folder, so Windows permissions are honoured.",
        "**Network shares:** SQLite locking is unreliable on SMB/NFS; checks pass but "
        "concurrent writers can corrupt the file.",
    ],
}

# Notes for utilities in toolkit/utils, same rules as NOTES.
UTIL_NOTES: dict[str, list[str]] = {}

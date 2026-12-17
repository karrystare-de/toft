"""Kit-specific notes that seed the notes part of each kit's README.md.

gen_readmes.py uses these only when a README has no notes block yet. After that the block in
README.md is the place to edit: regenerating keeps it. Each entry is a list of bullet texts.
"""

from __future__ import annotations

# Notes for tools in toolkit/tools, by tool name.
NOTES: dict[str, list[str]] = {
    "clickhouse": [
        "**HTTP interface:** port 8123 (plain) or 8443 (TLS, `CLICKHOUSE_SECURE=1`). The native "
        "port 9000/9440 is not used.",
        "**ClickHouse Cloud:** TLS on port 8443, user `default` unless you created others.",
        "**Grants:** `SHOW GRANTS` lists the user's own grants; role grants show under roles.",
    ],
    "db2": [
        "**No client install:** the `ibm-db` wheel ships its own CLI driver.",
        "**SSL:** Db2 on Cloud uses port 50001 with `DB2_SSL=1`; on-premises servers often need "
        "`DB2_SSL_CA` pointing at the server's `.arm` certificate.",
        "**SQL30082N reason 24** is a wrong user or password; **reason 1** is an expired password.",
        "**Windows:** ibm-db needs the Microsoft Visual C++ Redistributable (x64).",
    ],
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
    "oracle": [
        "**Thin by default:** no Oracle client needed for 12.1+ databases. Older databases, "
        "native network encryption and 10G password verifiers need thick mode "
        "(`kit bundle oracle --mode package --with-client`).",
        "**Service vs SID:** set `ORACLE_SERVICE` for a service name and `ORACLE_SID` for a "
        "SID; ORA-12514 / ORA-12505 say which one is wrong.",
        "**Autonomous Database:** unzip the wallet and set `ORACLE_WALLET_DIR` (and its "
        "password) or use a TLS connect string.",
        "**ORA-28002** (password expires soon) is a warning, not a failure.",
        "**Instant Client on Linux:** `run.sh` puts the bundled `instantclient/` on "
        "`LD_LIBRARY_PATH`, but the system still needs `libaio` (package `libaio1`, or "
        "`libaio1t64` on Ubuntu 24.04, where `libaio.so.1t64` must be linked to "
        "`libaio.so.1`). Instant Client is under Oracle's own licence, shown the first time "
        "`kit` downloads it and included in the bundle.",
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
    "presto": [
        "**Not Athena.** Amazon Athena has its own API; this tool is for Presto servers.",
        "**HTTPS:** password login needs `PRESTO_HTTPS=1`; Presto refuses passwords over HTTP.",
        "**User** is required even without a password; it is the identity Presto runs as.",
    ],
    "snowflake": [
        "**Account identifier:** `orgname-accountname` (or the legacy locator with region), "
        "without `.snowflakecomputing.com`.",
        "**Logins:** password, key pair (`SNOWFLAKE_PRIVATE_KEY_FILE`), OAuth token or "
        "programmatic access token. Accounts with MFA enforced reject plain passwords.",
        "**Network policies** reject unknown client IPs with error 390422.",
        "**Warehouse:** `SELECT 1` needs no running warehouse.",
    ],
    "sqlite": [
        "**Read-only:** the file is opened with `mode=ro`, so nothing changes.",
        "**Access checks** open the file for reading and writing without changing it, and "
        "create a temporary file in the folder, so Windows permissions are honoured.",
        "**Network shares:** SQLite locking is unreliable on SMB/NFS; checks pass but "
        "concurrent writers can corrupt the file.",
    ],
    "trino": [
        "**HTTPS is needed for passwords and JWT;** Trino refuses credentials over HTTP.",
        "**Starburst Galaxy:** port 443, user `email/role`, HTTPS on.",
        "**Catalogs** listed are those the user may see; access control can hide others.",
    ],
}

# Notes for utilities in toolkit/utils, same rules as NOTES.
UTIL_NOTES: dict[str, list[str]] = {}

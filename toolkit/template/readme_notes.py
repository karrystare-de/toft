"""Kit-specific notes that seed the notes part of each kit's README.md.

gen_readmes.py uses these only when a README has no notes block yet. After that the block in
README.md is the place to edit: regenerating keeps it. Each entry is a list of bullet texts.
"""

from __future__ import annotations

# Notes for tools in toolkit/tools, by tool name.
NOTES: dict[str, list[str]] = {
    "azureblob": [
        "**Which login wins?** A connection string first, then account key, then SAS, then Entra "
        "ID (client secret, or the default credential chain: Azure CLI, managed identity...).",
        "**SAS tokens** must allow `list` (container) or `list` on the service to list "
        "containers; a SAS scoped to one container cannot list the account.",
        "**ADLS Gen2:** use the `blob.core.windows.net` endpoint, not `dfs.core.windows.net`.",
        "**Azurite:** set `AZBLOB_CONNECTION_STRING=UseDevelopmentStorage=true` or the full "
        "emulator string.",
        "**Firewall:** a storage account with selected networks answers 403 "
        "`AuthorizationFailure` even with a valid key; the fix is on the account's networking "
        "page.",
    ],
    "bigquery": [
        "**Cost:** `SELECT 1` processes no bytes, so the probe is free. Listing datasets and "
        "`testIamPermissions` are free metadata calls.",
        "**Credentials:** `BIGQUERY_CREDENTIALS` points at a service account JSON key. Empty uses "
        "Application Default Credentials (`gcloud auth application-default login`, workload "
        "identity, or the metadata server).",
        "**Location:** jobs run in the location of `BIGQUERY_LOCATION` (default: US/multi-region "
        "rules). A dataset in `europe-west1` needs that location for queries against it.",
        "**403 `bigquery.jobs.create`:** the identity needs BigQuery Job User on the project that "
        "runs the job, which can differ from the project that holds the data.",
    ],
    "cassandra": [
        "**Astra:** set `CASSANDRA_BUNDLE` to the secure connect bundle zip and use the token as "
        "the password (user `token`).",
        "**Amazon Keyspaces:** port 9142, TLS on, service-specific credentials; Keyspaces "
        "reports a fixed `system.local` and no roles.",
        "**ScyllaDB:** works as is; shard-aware drivers are not needed for a probe.",
        "**`AuthenticationFailed` vs `NoHostAvailable`:** the first is a wrong login (exit 3); "
        "the second usually hides a network or TLS problem, and the message lists each host.",
    ],
    "clickhouse": [
        "**HTTP interface:** port 8123 (plain) or 8443 (TLS, `CLICKHOUSE_SECURE=1`). The native "
        "port 9000/9440 is not used.",
        "**ClickHouse Cloud:** TLS on port 8443, user `default` unless you created others.",
        "**Grants:** `SHOW GRANTS` lists the user's own grants; role grants show under roles.",
    ],
    "cosmosdb": [
        "**Only the NoSQL API.** For the MongoDB API use `mongodb`, for Cassandra use "
        "`cassandra`; their endpoints differ.",
        "**Entra ID** needs a Cosmos DB data-plane role (Built-in Data Reader or Contributor) "
        "assigned with `az cosmosdb sql role assignment create`; Azure RBAC Reader alone is not "
        "enough.",
        "**Emulator:** set `COSMOS_VERIFY=0` or point `COSMOS_CA` at the emulator certificate.",
    ],
    "couchbase": [
        "**Capella:** use `couchbases://cb.<id>.cloud.couchbase.com` and allow your IP in the "
        "Capella allowed list.",
        "**Waits for readiness:** the SDK waits up to `COUCHBASE_TIMEOUT` for the cluster; a "
        "timeout here usually means a node address the cluster advertises is not reachable from "
        "this machine (alternate addresses).",
        "**`SELECT 1` fails but login works:** the query service may not run on any node.",
    ],
    "databricks": [
        "**A stopped warehouse starts** when the probe connects, which can take minutes and "
        "costs DBUs. Use `DATABRICKS_TIMEOUT` (default 120 s) to bound the wait.",
        "**HTTP path:** copy it from the warehouse's Connection details "
        "(`/sql/1.0/warehouses/<id>`).",
        "**Service principals** (OAuth M2M) need workspace access and `CAN USE` on the warehouse.",
    ],
    "db2": [
        "**No client install:** the `ibm-db` wheel ships its own CLI driver.",
        "**SSL:** Db2 on Cloud uses port 50001 with `DB2_SSL=1`; on-premises servers often need "
        "`DB2_SSL_CA` pointing at the server's `.arm` certificate.",
        "**SQL30082N reason 24** is a wrong user or password; **reason 1** is an expired password.",
        "**Windows:** ibm-db needs the Microsoft Visual C++ Redistributable (x64).",
    ],
    "duckdb": [
        "**Read-only:** the file is opened read-only, so it never changes and can be probed "
        "while another process holds it read-only, but not while a writer holds the lock.",
        "**MotherDuck:** use an `md:` path and set `DUCKDB_MOTHERDUCK_TOKEN`.",
        "**Version mismatch:** a file written by a newer DuckDB cannot be opened by an older one; "
        "the error names both storage versions.",
    ],
    "dynamodb": [
        "**Credentials order:** keys in `.env`, then `DYNAMODB_PROFILE`, then the AWS default "
        "chain (environment, `~/.aws`, SSO, instance role).",
        "**Region matters:** tables are regional; an empty table list often means the wrong "
        "region.",
        "**DynamoDB Local:** set `DYNAMODB_ENDPOINT=http://localhost:8000` and any keys.",
    ],
    "elasticsearch": [
        "**OpenSearch** works with basic auth. Amazon OpenSearch with IAM (SigV4) is not "
        "supported here; use `httpapi` with `API_AUTH=aws`.",
        "**Elastic Cloud:** set `ES_CLOUD_ID` instead of `ES_URL`.",
        "**Users in the URL are refused:** put them in `ES_USER` / `ES_PASSWORD`, so they are "
        "never printed.",
        "**403 on `_security/user/_has_privileges`:** shown as not visible; the login still "
        "passed.",
    ],
    "ftp": [
        "**Default is explicit FTPS** (`AUTH TLS` on port 21). Implicit FTPS uses port 990.",
        "**Plain FTP with a password is refused** unless `FTP_ALLOW_PLAIN=1`, because the "
        "password crosses the network in clear.",
        "**Listing hangs or fails after login:** the data connection is blocked. Passive mode "
        "(default) needs the server's passive port range open; try `FTP_PASSIVE=0` only on a "
        "LAN.",
        "**`522 Data connections must be encrypted`** means the server wants protected data "
        "channels; the tool already sends `PROT P` with TLS.",
    ],
    "gcs": [
        "**Credentials:** a service account key (`GCS_KEY_FILE`) or Application Default "
        "Credentials.",
        "**Uniform bucket-level access** hides object ACLs; permissions come from IAM only.",
        "**fake-gcs-server:** set `GCS_ENDPOINT=http://localhost:4443` and any project.",
    ],
    "hana": [
        "**HANA Cloud** needs `HANA_ENCRYPT=1` and port 443.",
        "**Tenant databases:** connect to the tenant's SQL port (3<instance>15 for the first "
        "tenant), not the system database port, unless you mean SYSTEMDB.",
        "**Error 10 / 414:** wrong password, or the user must change the password at first logon.",
    ],
    "hiveserver2": [
        "**Auth modes:** NOSASL, NONE, PLAIN, LDAP, KERBEROS and JWT; they must match "
        "`hive.server2.authentication` on the server, or the connection hangs or closes.",
        "**HTTP transport** (`HIVE_HTTP=1`, often behind Knox) needs `HIVE_HTTP_PATH`, usually "
        "`cliservice`.",
        "**Kerberos** needs `kinit` first and the `gssapi` package: "
        "`uv run --with gssapi hiveserver2.py`.",
        "**Impala** (21050) and **Spark Thrift Server** (10000) speak the same protocol.",
    ],
    "influxdb": [
        "**Versions:** 1.x uses user and password, 2.x and Cloud use a token and an org, 3.x "
        "Core/Enterprise uses a token and runs `SELECT 1`.",
        "**Users in the URL** are scrubbed from the output; prefer `INFLUX_USER` / `INFLUX_TOKEN`.",
        "**401 with a valid token:** the token may belong to another org; set `INFLUX_ORG`.",
    ],
    "mongodb": [
        "**URI or fields:** `MONGO_URI` (with `mongodb+srv://` for Atlas) or host, user and "
        "password. The URI is treated as a secret and scrubbed from output.",
        "**authSource:** users usually live in `admin`; a wrong authSource gives "
        "`Authentication failed` even with the right password.",
        "**Atlas IP access list** blocks unknown clients with a timeout, not an auth error.",
        "**DocumentDB** needs TLS with the Amazon RDS CA bundle and `retryWrites=false`.",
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
    "neo4j": [
        "**Schemes:** `neo4j://` routes across a cluster, `bolt://` talks to one server; add "
        "`+s` for TLS (Aura uses `neo4j+s://`).",
        "**Users in the URI are refused;** use `NEO4J_USER` / `NEO4J_PASSWORD`.",
        "**Community edition** has no roles or privileges to show; they appear as not visible.",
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
    "redshift": [
        "**IAM login:** `REDSHIFT_AUTH=iam` gets temporary credentials for the cluster or "
        "workgroup; the caller needs `redshift:GetClusterCredentials` or "
        "`redshift-serverless:GetCredentials`.",
        "**Port 5439** by default; publicly accessible clusters still need a security group "
        "rule for this client.",
        "**Serverless:** use the workgroup endpoint as host.",
    ],
    "s3": [
        "**Credentials order:** keys in `.env`, then `S3_PROFILE`, then the AWS default chain.",
        "**S3-compatible stores** (MinIO, Ceph, R2, Wasabi): set `S3_ENDPOINT` and usually "
        "`S3_PATH_STYLE=1`.",
        "**403 on listing but object reads work:** the policy allows `s3:GetObject` but not "
        "`s3:ListBucket` on the bucket ARN (without `/*`).",
        "**Write test** uploads and deletes `<prefix>.toft-kit-<time>.tmp`. On a versioned "
        "bucket a delete marker and the old version remain; a refused delete is reported with "
        "the object name.",
    ],
    "sftp": [
        "**Host keys are checked** against `~/.ssh/known_hosts`, `SFTP_KNOWN_HOSTS` or "
        "`SFTP_FINGERPRINT`. `accept-new` trusts a first-seen key for this run only.",
        "**Key files:** OpenSSH and PEM keys work; PuTTY `.ppk` files must be converted "
        "(`puttygen key.ppk -O private-openssh -o key`).",
        "**Keyboard-interactive** (common with MFA-less corporate servers) is tried after a "
        "password is refused.",
        "**Chrooted accounts** may not see `/`; set `SFTP_PATH` to their folder.",
    ],
    "smb": [
        "**SMB 2 and 3 only;** SMB 1 is not supported (and should be off on the server).",
        "**Kerberos:** with `SMB_AUTH=kerberos` and an empty user, Windows uses your logon; "
        "elsewhere run `kinit` first.",
        "**Azure Files:** port 445 must be open outbound (many ISPs block it); user "
        "`localhost\\\\<account>` or `AZURE\\\\<account>`, the storage key as password, and "
        "`SMB_ENCRYPT=1`.",
        "**Write test** writes and deletes a small file; a refused delete is reported.",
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
        "**Access probes** open the file for reading and writing without changing it, and "
        "create a temporary file in the folder, so Windows permissions are honoured.",
        "**Network shares:** SQLite locking is unreliable on SMB/NFS; probes pass but "
        "concurrent writers can corrupt the file.",
    ],
    "teradata": [
        "**Logon mechanisms:** TD2 (default), LDAP, KRB5, TDNEGO and JWT, set with "
        "`TERADATA_LOGMECH`.",
        "**TLS:** `TERADATA_SSLMODE` from DISABLE to VERIFY-FULL; Vantage Cloud usually needs "
        "REQUIRE or stronger.",
        "**Error 8017** is a wrong user or password; **3032** a locked user.",
    ],
    "trino": [
        "**HTTPS is needed for passwords and JWT;** Trino refuses credentials over HTTP.",
        "**Starburst Galaxy:** port 443, user `email/role`, HTTPS on.",
        "**Catalogs** listed are those the user may see; access control can hide others.",
    ],
    "vertica": [
        "**TLS modes:** disable, prefer (default), require, verify-ca, verify-full.",
        "**Connection load balancing** may move the session to another node; that node must be "
        "reachable too.",
        "**Error 28000** is an authentication failure (wrong password or client auth rules).",
    ],
    "webhdfs": [
        "**HA NameNodes:** list both URLs; the probe finds the active one and warns about the "
        "standby.",
        "**Writes go to DataNodes:** the write test follows the redirect to a DataNode, so "
        "DataNode ports (9864) must be reachable too. Through HttpFS or Knox they are not "
        "needed.",
        "**Security:** `simple` sends the user name; Kerberos (`SPNEGO`) needs `kinit`. "
        "Delegation tokens in URLs are scrubbed from output.",
    ],
}

# Notes for utilities in toolkit/utils, same rules as NOTES.
UTIL_NOTES: dict[str, list[str]] = {}

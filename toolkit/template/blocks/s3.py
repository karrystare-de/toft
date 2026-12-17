"""The s3 block: a boto3 S3 client from the S3_ settings the s3 connection probe reads, and
helpers for buckets, sizes and listing. The S3 utilities carry it.

A carrier imports nothing more for it.
"""

from __future__ import annotations

from typing import Any

from kit_util import (
    EXIT_FAILED,
    EXIT_INPUT,
    EXIT_REFUSED,
    Env,
    Rule,
    bad_input,
    need,
    network_hint,
    re,
    url_login,
)

# --- s3 block: begin (from template/blocks/s3.py; do not edit) ---
# The settings use the S3_ names of the s3 connection probe, so one .env serves all of them;
# presign, which signs for three clouds, reads them as PRESIGN_S3_... and passes that prefix.


def s3_rules(prefix: str = "S3") -> tuple[Rule, ...]:
    """What S3 and botocore say, as codes, with hints naming the <prefix>_ settings."""
    return (
        (r"InvalidAccessKeyId|InvalidClientTokenId|SignatureDoesNotMatch|ExpiredToken|"
         r"RequestExpired|InvalidToken", "LOGIN_FAILED", EXIT_REFUSED,
         "S3 refused the credentials.",
         f"Check {prefix}_ACCESS_KEY_ID and {prefix}_SECRET_ACCESS_KEY."),
        (r"NoSuchBucket", "NO_BUCKET", EXIT_INPUT, "The bucket does not exist.",
         f"Check the bucket name and {prefix}_ENDPOINT."),
        (r"AuthorizationHeaderMalformed|PermanentRedirect|IllegalLocationConstraint",
         "WRONG_REGION", EXIT_INPUT, "The bucket lives in another region.",
         f"Set {prefix}_REGION to its region."),
        (r"AccessDenied|\(403\)|Forbidden|not authorized", "DENIED", EXIT_REFUSED,
         "The credentials may not do this.", "Check the IAM and bucket policies."),
        (r"NoCredentialsError|Unable to locate credentials|PartialCredentialsError",
         "NO_CREDENTIALS", EXIT_INPUT, "No AWS credentials were found.",
         f"Set {prefix}_ACCESS_KEY_ID and {prefix}_SECRET_ACCESS_KEY, or {prefix}_PROFILE."),
        (r"ProfileNotFound|config profile .* could not be found", "NO_PROFILE", EXIT_INPUT,
         "The AWS profile does not exist.", f"Check {prefix}_PROFILE against ~/.aws/config."),
        (r"SSLError|CERTIFICATE_VERIFY_FAILED", "TLS_FAILED", EXIT_INPUT,
         "The TLS connection failed.", f"Check {prefix}_ENDPOINT (http or https) and {prefix}_CA."),
        (r"EndpointConnectionError|Could not connect to the endpoint|ConnectTimeout|ReadTimeout"
         r"|ProxyConnectionError|Failed to connect to proxy",
         "UNREACHABLE", EXIT_FAILED, "S3 did not answer.", network_hint(f"{prefix}_ENDPOINT")),
    )  # fmt: skip


def s3_errors(prefix: str = "S3") -> tuple[tuple[str, int, str, str], ...]:
    """The block's rows for the carrier's ERRORS table: ERRORS = (..., *S3_ERRORS), or
    *s3_errors("PRESIGN_S3") for other settings."""
    return (
        *((code, exit_code, meaning, hint)
          for _, code, exit_code, meaning, hint in s3_rules(prefix)),
        ("FILE_NOT_FOUND", EXIT_INPUT, f"{prefix}_CA names a file that does not exist.",
         f"Check the path in {prefix}_CA."),
    )  # fmt: skip


S3_RULES = s3_rules()
S3_ERRORS = s3_errors()


def s3_client(env: Env, prefix: str = "S3") -> Any:
    """A boto3 S3 client from the <prefix>_ACCESS_KEY_ID, ... settings."""
    boto3, config_module = need("boto3"), need("botocore.config")
    key, secret = env.get(f"{prefix}_ACCESS_KEY_ID"), env.secret(f"{prefix}_SECRET_ACCESS_KEY")
    if bool(key) != bool(secret):
        raise bad_input(
            "MISSING_SETTING", f"Set both {prefix}_ACCESS_KEY_ID and {prefix}_SECRET_ACCESS_KEY."
        )
    endpoint = env.get(f"{prefix}_ENDPOINT")
    if endpoint and not re.match(r"https?://[^/]+", endpoint, re.IGNORECASE):
        raise bad_input("BAD_SETTING", f"{prefix}_ENDPOINT must look like https://host:9000.")
    if endpoint and url_login(endpoint)[0]:
        raise bad_input(
            "BAD_SETTING",
            f"{prefix}_ENDPOINT holds a user or password; S3 signs each request with keys.",
            f"Leave the login out of {prefix}_ENDPOINT and set {prefix}_ACCESS_KEY_ID and "
            f"{prefix}_SECRET_ACCESS_KEY.",
        )
    session_args: dict[str, Any] = {"region_name": env.get(f"{prefix}_REGION")}
    if key:
        session_args.update(aws_access_key_id=key, aws_secret_access_key=secret,
                            aws_session_token=env.secret(f"{prefix}_SESSION_TOKEN"))  # fmt: skip
    else:
        session_args["profile_name"] = env.get(f"{prefix}_PROFILE")
    timeout = env.seconds(f"{prefix}_TIMEOUT", 15.0)
    path_style = env.boolean(f"{prefix}_PATH_STYLE", bool(endpoint))
    config = config_module.Config(
        connect_timeout=timeout, read_timeout=timeout, user_agent_extra="toft-kit",
        signature_version="s3v4",
        retries={"max_attempts": 3, "mode": "standard"},
        s3={"addressing_style": "path" if path_style else "auto"})  # fmt: skip
    ca = env.path(f"{prefix}_CA", must_exist=True)
    session = boto3.Session(**session_args)
    return session.client("s3", endpoint_url=endpoint or None, config=config,
                          verify=str(ca) if ca else None)  # fmt: skip


# --- s3 block: end ---

"""The s3 block: a boto3 S3 client from the S3_ settings the s3 connection probe reads, and
helpers for buckets, sizes and listing. The S3 utilities carry it.

A carrier imports nothing more for it.
"""

from __future__ import annotations

from typing import Any

from kit_util import EXIT_FAILED, EXIT_INPUT, EXIT_REFUSED, Env, bad_input, need, network_hint, re

# --- s3 block: begin (from template/blocks/s3.py; do not edit) ---
# The settings use the S3_ names of the s3 connection probe, so one .env serves all of them
# (presign, which signs for three clouds, reads them as PRESIGN_S3_...).
S3_RULES = (
    (r"InvalidAccessKeyId|InvalidClientTokenId|SignatureDoesNotMatch|ExpiredToken|"
     r"RequestExpired|InvalidToken", "LOGIN_FAILED", EXIT_REFUSED,
     "S3 refused the credentials.", "Check S3_ACCESS_KEY_ID and S3_SECRET_ACCESS_KEY."),
    (r"NoSuchBucket", "NO_BUCKET", EXIT_INPUT, "The bucket does not exist.",
     "Check the bucket name and S3_ENDPOINT."),
    (r"AuthorizationHeaderMalformed|PermanentRedirect|IllegalLocationConstraint", "WRONG_REGION",
     EXIT_INPUT, "The bucket lives in another region.", "Set S3_REGION to its region."),
    (r"AccessDenied|\(403\)|Forbidden|not authorized", "DENIED", EXIT_REFUSED,
     "The credentials may not do this.", "Check the IAM and bucket policies."),
    (r"NoCredentialsError|Unable to locate credentials|PartialCredentialsError",
     "NO_CREDENTIALS", EXIT_INPUT, "No AWS credentials were found.",
     "Set S3_ACCESS_KEY_ID and S3_SECRET_ACCESS_KEY, or S3_PROFILE."),
    (r"ProfileNotFound|config profile .* could not be found", "NO_PROFILE", EXIT_INPUT,
     "The AWS profile does not exist.", "Check S3_PROFILE against ~/.aws/config."),
    (r"SSLError|CERTIFICATE_VERIFY_FAILED", "TLS_FAILED", EXIT_INPUT,
     "The TLS connection failed.", "Check S3_ENDPOINT (http or https) and S3_CA."),
    (r"EndpointConnectionError|Could not connect to the endpoint|ConnectTimeout|ReadTimeout",
     "UNREACHABLE", EXIT_FAILED, "S3 did not answer.", network_hint("S3_ENDPOINT")),
)  # fmt: skip
# The block's rows for the carrier's ERRORS table: ERRORS = (..., *S3_ERRORS).
S3_ERRORS = (
    *((code, exit_code, meaning, hint) for _, code, exit_code, meaning, hint in S3_RULES),
    ("FILE_NOT_FOUND", 2, "S3_CA names a file that does not exist.", "Check the path in S3_CA."),
)
UNITS = {"": 1, "B": 1, "K": 1024, "KB": 1024, "M": 1024**2, "MB": 1024**2, "G": 1024**3,
         "GB": 1024**3, "T": 1024**4, "TB": 1024**4}  # fmt: skip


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


def split_target(text: str) -> tuple[str, str]:
    """``s3://bucket/some/prefix`` or ``bucket/some/prefix`` -> ("bucket", "some/prefix")."""
    rest = re.sub(r"^s3a?://", "", text.strip(), flags=re.IGNORECASE)
    bucket, _, prefix = rest.partition("/")
    if not bucket:
        raise bad_input("BAD_INPUT", f"{text!r} names no bucket.", "Use s3://bucket/prefix.")
    return bucket, prefix


def objects(client: Any, bucket: str, prefix: str) -> Any:
    """Every object under the prefix, one page of 1000 at a time."""
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        yield from page.get("Contents") or []


def parse_size(text: str) -> int:
    match = re.fullmatch(r"\s*([0-9]+(?:\.[0-9]+)?)\s*([KMGT]?B?)\s*", text.upper())
    if not match:
        raise bad_input("BAD_INPUT", f"{text!r} is not a size like 500, 20MB or 1.5GB.")
    return int(float(match.group(1)) * UNITS[match.group(2)])


def human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


# --- s3 block: end ---

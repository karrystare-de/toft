"""What S3 and botocore say when they refuse, for the utilities that carry the s3 block
(template/blocks/s3.py). Each text echoes the secret key, which must never show.

Each utility's tests name the codes they try, so the kit contract sees them:

    @pytest.mark.parametrize("code", ["LOGIN_FAILED", "NO_BUCKET", ...])
    def test_refusals_by_s3(code, monkeypatch, capsys):
        monkeypatch.setattr(module, "s3_client", refusing_client(code))
        ...
"""

from __future__ import annotations

from typing import Any

SECRET_KEY = "s3-" + "Secret/Key+1"
SAYS = {
    "LOGIN_FAILED": ("An error occurred (SignatureDoesNotMatch) when calling ListBuckets", 3),
    "NO_BUCKET": ("An error occurred (NoSuchBucket) when calling GetBucketPolicy", 2),
    "WRONG_REGION": ("An error occurred (AuthorizationHeaderMalformed) when calling HeadBucket",
                     2),
    "DENIED": ("An error occurred (AccessDenied) when calling ListBuckets", 3),
    "NO_CREDENTIALS": ("NoCredentialsError: Unable to locate credentials", 2),
    "NO_PROFILE": ("ProfileNotFound: The config profile (ops) could not be found", 2),
    "TLS_FAILED": ("SSLError: [SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed", 2),
    "UNREACHABLE": ('Could not connect to the endpoint URL: "https://s3.example/"', 1),
}  # fmt: skip
S3_ENV = {"S3_ACCESS_KEY_ID": "AKIAKIT", "S3_SECRET_ACCESS_KEY": SECRET_KEY,
          "S3_REGION": "us-east-1"}  # fmt: skip


class Refused(Exception):
    """A botocore error as text, with its error code where S3 gives one."""

    def __init__(self, text: str) -> None:
        super().__init__(f"{text} (signed with {SECRET_KEY})")
        code = text.partition("(")[2].partition(")")[0]
        self.response = {"Error": {"Code": code}} if " error occurred (" in text else {}


def refusing_client(code: str) -> Any:
    """A stand-in for s3_client(env): every call on the client fails as S3 does for ``code``."""
    text = SAYS[code][0]

    class Client:
        def __getattr__(self, name: str) -> Any:
            def call(*args: Any, **kwargs: Any) -> Any:
                raise Refused(text)

            return call

    def make(env: Any, prefix: str = "S3") -> Any:
        env.secret(f"{prefix}_SECRET_ACCESS_KEY")  # read as the real s3_client reads it
        return Client()

    return make


def exit_for(code: str) -> int:
    return SAYS[code][1]

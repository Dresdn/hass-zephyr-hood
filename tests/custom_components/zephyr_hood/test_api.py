"""Tests for the Zephyr API client's error handling and input validation."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import botocore.exceptions
from pycognito.exceptions import SMSMFAChallengeException
import pytest

from custom_components.zephyr_hood.api import (
    ZephyrAuthError,
    ZephyrClient,
    ZephyrConnectionError,
    is_https_url,
)

MOCK_USERNAME = "someone@example.com"


def _client_error(code: str, operation: str = "InitiateAuth") -> Exception:
    """Build a botocore ClientError carrying the given AWS error code."""
    error: Exception = botocore.exceptions.ClientError(
        {"Error": {"Code": code, "Message": "boom"}}, operation
    )
    return error


def _authenticate(
    *, sign_in_error: Exception | None = None, identity_error: Exception | None = None
) -> ZephyrClient:
    """Run ``ZephyrClient.authenticate`` against mocked Cognito services."""
    cognito = MagicMock()
    cognito.id_token = "id-token"
    if sign_in_error is not None:
        cognito.authenticate.side_effect = sign_in_error

    identity = MagicMock()
    identity.get_id.return_value = {"IdentityId": "identity-id"}
    identity.get_credentials_for_identity.return_value = {
        "Credentials": {
            "AccessKeyId": "access",
            "SecretKey": "secret",
            "SessionToken": "session",
        }
    }
    if identity_error is not None:
        identity.get_id.side_effect = identity_error

    client = ZephyrClient(MOCK_USERNAME, "pw")
    with (
        patch("custom_components.zephyr_hood.api.Cognito", return_value=cognito),
        patch("custom_components.zephyr_hood.api.boto3.client", return_value=identity),
    ):
        client.authenticate()
    return client


def test_authenticate_success() -> None:
    """A clean sign-in raises nothing."""
    _authenticate()


@pytest.mark.parametrize(
    "error",
    [
        _client_error("NotAuthorizedException"),
        _client_error("UserNotFoundException"),
        _client_error("UserNotConfirmedException"),
        _client_error("PasswordResetRequiredException"),
        SMSMFAChallengeException("MFA required", {}),
    ],
)
def test_sign_in_credential_problems_are_auth_errors(error: Exception) -> None:
    """Only failures Cognito blames on the credentials trigger reauth."""
    with pytest.raises(ZephyrAuthError):
        _authenticate(sign_in_error=error)


@pytest.mark.parametrize(
    "error",
    [
        _client_error("TooManyRequestsException"),
        _client_error("InternalErrorException"),
        botocore.exceptions.EndpointConnectionError(endpoint_url="https://x"),
        botocore.exceptions.ConnectionClosedError(endpoint_url="https://x"),
        botocore.exceptions.SSLError(endpoint_url="https://x", error="tls"),
        botocore.exceptions.ReadTimeoutError(endpoint_url="https://x"),
        RuntimeError("something unexpected"),
    ],
)
def test_sign_in_transient_problems_are_connection_errors(error: Exception) -> None:
    """Throttling, outages and network blips must not ask for the password."""
    with pytest.raises(ZephyrConnectionError):
        _authenticate(sign_in_error=error)


def test_credential_exchange_rejection_is_auth_error() -> None:
    """A rejected ID token during the AWS credential exchange triggers reauth."""
    with pytest.raises(ZephyrAuthError):
        _authenticate(identity_error=_client_error("NotAuthorizedException", "GetId"))


@pytest.mark.parametrize(
    "error",
    [
        _client_error("TooManyRequestsException", "GetId"),
        _client_error("InternalErrorException", "GetId"),
        botocore.exceptions.ConnectionClosedError(endpoint_url="https://x"),
    ],
)
def test_credential_exchange_transient_problems_are_connection_errors(
    error: Exception,
) -> None:
    """Transient failures in the AWS credential exchange are retried."""
    with pytest.raises(ZephyrConnectionError):
        _authenticate(identity_error=error)


@pytest.mark.parametrize(
    "error",
    [_client_error("NotAuthorizedException"), RuntimeError("something unexpected")],
)
def test_error_messages_do_not_contain_the_username(error: Exception) -> None:
    """The account e-mail address must not end up in logs via error text."""
    with pytest.raises((ZephyrAuthError, ZephyrConnectionError)) as excinfo:
        _authenticate(sign_in_error=error)
    assert MOCK_USERNAME not in str(excinfo.value)


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://zephyr-prod-app.gemteks.com/prod", True),
        ("http://zephyr-prod-app.gemteks.com/prod", False),
        ("zephyr-prod-app.gemteks.com/prod", False),
        ("https://", False),
        ("", False),
    ],
)
def test_is_https_url(url: str, expected: bool) -> None:
    """Only absolute https:// URLs are accepted."""
    assert is_https_url(url) is expected


def test_client_rejects_plain_http_base_url() -> None:
    """The client refuses to send the ID token over plain HTTP."""
    with pytest.raises(ValueError, match="https://"):
        ZephyrClient(MOCK_USERNAME, "pw", gemteks_base_url="http://example.com/prod")

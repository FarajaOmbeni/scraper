from __future__ import annotations

import json
import os
import tempfile
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, cast
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


class JumiaApiError(RuntimeError):
    """A secret-safe Jumia Vendor API failure."""


@dataclass(frozen=True)
class HttpResponse:
    status: int
    body: bytes


class HttpTransport(Protocol):
    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        data: bytes | None,
        timeout_seconds: int,
    ) -> HttpResponse: ...


class UrllibHttpTransport:
    """Small synchronous transport so the authentication spike adds no runtime dependency."""

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        data: bytes | None,
        timeout_seconds: int,
    ) -> HttpResponse:
        request = Request(url, data=data, headers=headers, method=method)
        try:
            with urlopen(request, timeout=timeout_seconds) as response:
                return HttpResponse(status=response.status, body=response.read())
        except HTTPError as error:
            return HttpResponse(status=error.code, body=error.read())
        except (TimeoutError, URLError) as error:
            raise JumiaApiError("Jumia Vendor API could not be reached") from error


@dataclass(frozen=True)
class AccessToken:
    value: str
    expires_in_seconds: int | None
    refresh_token: str | None


@dataclass(frozen=True)
class JumiaConnectionResult:
    authenticated: bool
    shop_count: int
    business_client_codes: tuple[str, ...]
    active_country_codes: tuple[str, ...]
    kenya_available: bool
    token_expires_in_seconds: int | None
    refresh_token_persisted: bool


def persist_refresh_token(path: Path, refresh_token: str) -> None:
    """Atomically persist a rotated token in a user-only local file."""
    token = refresh_token.strip()
    if not token:
        raise JumiaApiError("Jumia returned an empty refresh token")

    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=".refresh-token-", dir=path.parent)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            descriptor = -1
            handle.write(token)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_name, path)
        os.chmod(path, 0o600)
    except OSError as error:
        raise JumiaApiError("Could not safely persist Jumia's rotated refresh token") from error
    finally:
        if descriptor >= 0:
            os.close(descriptor)
        with suppress(FileNotFoundError):
            os.unlink(temporary_name)


class JumiaApiClient:
    """OAuth refresh and read-only shop diagnostic for Jumia Vendor Center."""

    def __init__(
        self,
        *,
        base_url: str,
        client_id: str,
        refresh_token: str,
        client_secret: str = "",
        timeout_seconds: int = 30,
        transport: HttpTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._client_id = client_id.strip()
        self._refresh_token = refresh_token.strip()
        self._client_secret = client_secret.strip()
        self._timeout_seconds = timeout_seconds
        self._transport = transport or UrllibHttpTransport()

        if not self._client_id:
            raise ValueError("JUMIA_API_CLIENT_ID is required")
        if not self._refresh_token:
            raise ValueError("JUMIA_API_REFRESH_TOKEN or its local token file is required")

    def check_connection(self, *, refresh_token_path: Path) -> JumiaConnectionResult:
        token = self._exchange_refresh_token()
        refresh_token_persisted = False
        if token.refresh_token:
            persist_refresh_token(refresh_token_path, token.refresh_token)
            refresh_token_persisted = True

        response = self._transport.request(
            "GET",
            f"{self._base_url}/shops",
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {token.value}",
                "User-Agent": "JumiaSellerPlatform/0.1",
            },
            data=None,
            timeout_seconds=self._timeout_seconds,
        )
        payload = self._decode_response(response, operation="shop request")
        shops_value: object
        if isinstance(payload, dict):
            shops_value = cast(dict[str, object], payload).get("shops")
        else:
            shops_value = payload
        if not isinstance(shops_value, list):
            raise JumiaApiError("Jumia shop response did not contain a shops list")
        shops = cast(list[object], shops_value)

        business_codes: set[str] = set()
        active_country_codes: set[str] = set()
        kenya_available = False
        for shop_value in shops:
            shop = cast(dict[str, object], shop_value) if isinstance(shop_value, dict) else None
            if not isinstance(shop, dict):
                continue
            clients = shop.get("businessClients")
            if not isinstance(clients, list):
                continue
            for client_value in cast(list[object], clients):
                if not isinstance(client_value, dict):
                    continue
                client = cast(dict[str, object], client_value)
                code = client.get("code")
                country_code = client.get("countryCode")
                status = client.get("status")
                if isinstance(code, str) and code.strip():
                    business_codes.add(code.strip())
                if (
                    isinstance(country_code, str)
                    and country_code.strip()
                    and isinstance(status, str)
                    and status.upper() == "ACTIVE"
                ):
                    normalized_country = country_code.strip().upper()
                    active_country_codes.add(normalized_country)
                    if normalized_country == "KE":
                        kenya_available = True

        return JumiaConnectionResult(
            authenticated=True,
            shop_count=len(shops),
            business_client_codes=tuple(sorted(business_codes)),
            active_country_codes=tuple(sorted(active_country_codes)),
            kenya_available=kenya_available,
            token_expires_in_seconds=token.expires_in_seconds,
            refresh_token_persisted=refresh_token_persisted,
        )

    def _exchange_refresh_token(self) -> AccessToken:
        form = {
            "client_id": self._client_id,
            "grant_type": "refresh_token",
            "refresh_token": self._refresh_token,
        }
        if self._client_secret:
            form["client_secret"] = self._client_secret

        response = self._transport.request(
            "POST",
            f"{self._base_url}/token",
            headers={
                "Accept": "application/json",
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": "JumiaSellerPlatform/0.1",
            },
            data=urlencode(form).encode(),
            timeout_seconds=self._timeout_seconds,
        )
        payload = self._decode_response(response, operation="token request")
        if not isinstance(payload, dict):
            raise JumiaApiError("Jumia token response did not contain a JSON object")
        token_payload = cast(dict[str, object], payload)
        access_token = token_payload.get("access_token")
        if not isinstance(access_token, str) or not access_token.strip():
            raise JumiaApiError("Jumia token response did not contain an access token")

        token_type = token_payload.get("token_type")
        if isinstance(token_type, str) and token_type.lower() != "bearer":
            raise JumiaApiError("Jumia token response used an unsupported token type")

        refresh_token_value = token_payload.get("refresh_token")
        refresh_token = (
            refresh_token_value.strip()
            if isinstance(refresh_token_value, str) and refresh_token_value.strip()
            else None
        )
        expires_value = token_payload.get("expires_in")
        expires_in = expires_value if isinstance(expires_value, int) and expires_value > 0 else None
        return AccessToken(
            value=access_token.strip(),
            expires_in_seconds=expires_in,
            refresh_token=refresh_token,
        )

    @staticmethod
    def _decode_response(response: HttpResponse, *, operation: str) -> object:
        try:
            decoded_value: object = json.loads(response.body)
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            if 200 <= response.status < 300:
                raise JumiaApiError(f"Jumia {operation} returned invalid JSON") from error
            raise JumiaApiError(f"Jumia {operation} failed with HTTP {response.status}") from error

        if not 200 <= response.status < 300:
            decoded = (
                cast(dict[str, object], decoded_value) if isinstance(decoded_value, dict) else {}
            )
            error_code = decoded.get("error")
            safe_code = (
                error_code
                if isinstance(error_code, str)
                and error_code
                and len(error_code) <= 80
                and all(character.isalnum() or character in "._-" for character in error_code)
                else "request_rejected"
            )
            raise JumiaApiError(
                f"Jumia {operation} failed with HTTP {response.status} ({safe_code})"
            )
        return decoded_value

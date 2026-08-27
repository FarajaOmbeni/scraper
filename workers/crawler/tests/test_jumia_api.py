from __future__ import annotations

import json
import stat
from pathlib import Path
from urllib.parse import parse_qs

import pytest
from jumia_scraper.jumia_api import (
    HttpResponse,
    JumiaApiClient,
    JumiaApiError,
    persist_refresh_token,
)


class FakeTransport:
    def __init__(self, responses: list[HttpResponse]) -> None:
        self.responses = responses
        self.calls: list[dict[str, object]] = []

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        data: bytes | None,
        timeout_seconds: int,
    ) -> HttpResponse:
        self.calls.append(
            {
                "method": method,
                "url": url,
                "headers": headers,
                "data": data,
                "timeout_seconds": timeout_seconds,
            }
        )
        return self.responses.pop(0)


def response(status: int, payload: object) -> HttpResponse:
    return HttpResponse(status=status, body=json.dumps(payload).encode())


def test_connection_refreshes_token_and_returns_only_safe_shop_metadata(tmp_path: Path) -> None:
    transport = FakeTransport(
        [
            response(
                200,
                {
                    "access_token": "access-secret",
                    "expires_in": 43_200,
                    "refresh_token": "rotated-refresh-secret",
                    "token_type": "bearer",
                },
            ),
            response(
                200,
                {
                    "shops": [
                        {
                            "id": "private-shop-id",
                            "email": "seller@example.test",
                            "businessClients": [
                                {
                                    "code": "jumia-ke",
                                    "countryCode": "KE",
                                    "status": "ACTIVE",
                                },
                                {
                                    "code": "jumia-ug",
                                    "countryCode": "UG",
                                    "status": "INACTIVE",
                                },
                            ],
                        }
                    ]
                },
            ),
        ]
    )
    token_path = tmp_path / "secrets" / "refresh_token"
    client = JumiaApiClient(
        base_url="https://vendor-api.example.test/",
        client_id="client-id",
        client_secret="client-secret",
        refresh_token="original-refresh-secret",
        timeout_seconds=17,
        transport=transport,
    )

    result = client.check_connection(refresh_token_path=token_path)

    assert result.authenticated is True
    assert result.shop_count == 1
    assert result.business_client_codes == ("jumia-ke", "jumia-ug")
    assert result.active_country_codes == ("KE",)
    assert result.kenya_available is True
    assert result.token_expires_in_seconds == 43_200
    assert result.refresh_token_persisted is True
    assert token_path.read_text().strip() == "rotated-refresh-secret"
    assert stat.S_IMODE(token_path.stat().st_mode) == 0o600

    token_call, shop_call = transport.calls
    assert token_call["url"] == "https://vendor-api.example.test/token"
    token_data = token_call["data"]
    assert isinstance(token_data, bytes)
    assert parse_qs(token_data.decode()) == {
        "client_id": ["client-id"],
        "client_secret": ["client-secret"],
        "grant_type": ["refresh_token"],
        "refresh_token": ["original-refresh-secret"],
    }
    shop_headers = shop_call["headers"]
    assert isinstance(shop_headers, dict)
    assert shop_headers["Authorization"] == "Bearer access-secret"
    assert shop_call["method"] == "GET"
    assert shop_call["data"] is None


def test_self_authorization_omits_empty_client_secret(tmp_path: Path) -> None:
    transport = FakeTransport(
        [
            response(200, {"access_token": "access", "token_type": "bearer"}),
            response(200, {"shops": []}),
        ]
    )
    client = JumiaApiClient(
        base_url="https://vendor-api.example.test",
        client_id="client-id",
        refresh_token="refresh-token",
        transport=transport,
    )

    result = client.check_connection(refresh_token_path=tmp_path / "refresh_token")

    token_data = transport.calls[0]["data"]
    assert isinstance(token_data, bytes)
    assert "client_secret" not in parse_qs(token_data.decode())
    assert result.refresh_token_persisted is False


def test_connection_accepts_live_top_level_shops_array(tmp_path: Path) -> None:
    transport = FakeTransport(
        [
            response(200, {"access_token": "access", "token_type": "bearer"}),
            response(
                200,
                [
                    {
                        "businessClients": [
                            {
                                "code": "jumia-ke",
                                "countryCode": "KE",
                                "status": "ACTIVE",
                            }
                        ]
                    }
                ],
            ),
        ]
    )
    client = JumiaApiClient(
        base_url="https://vendor-api.example.test",
        client_id="client-id",
        refresh_token="refresh-token",
        transport=transport,
    )

    result = client.check_connection(refresh_token_path=tmp_path / "refresh_token")

    assert result.shop_count == 1
    assert result.business_client_codes == ("jumia-ke",)
    assert result.kenya_available is True


def test_token_exchange_rejects_top_level_array(tmp_path: Path) -> None:
    transport = FakeTransport([response(200, [])])
    client = JumiaApiClient(
        base_url="https://vendor-api.example.test",
        client_id="client-id",
        refresh_token="refresh-token",
        transport=transport,
    )

    with pytest.raises(JumiaApiError, match="token response did not contain a JSON object"):
        client.check_connection(refresh_token_path=tmp_path / "refresh_token")


def test_read_capability_audit_uses_only_bounded_get_requests(tmp_path: Path) -> None:
    transport = FakeTransport(
        [
            response(
                200,
                {
                    "access_token": "access-secret",
                    "refresh_token": "rotated-refresh",
                    "token_type": "bearer",
                },
            ),
            response(200, []),
            response(200, {"categories": []}),
            response(200, {"products": []}),
            response(200, {"products": []}),
            response(200, {"orders": []}),
        ]
    )
    client = JumiaApiClient(
        base_url="https://vendor-api.example.test",
        client_id="client-id",
        refresh_token="refresh-token",
        transport=transport,
    )

    result = client.audit_read_capabilities(refresh_token_path=tmp_path / "refresh_token")

    assert result.authenticated is True
    assert result.all_read_capabilities_available is True
    assert result.refresh_token_persisted is True
    assert [check.capability for check in result.checks] == [
        "shop_read",
        "catalog_category_read",
        "product_qc_price_read",
        "stock_read",
        "order_read",
    ]
    assert all(check.status == "available" for check in result.checks)
    read_calls = transport.calls[1:]
    assert all(call["method"] == "GET" and call["data"] is None for call in read_calls)
    assert read_calls[1]["url"] == "https://vendor-api.example.test/catalog/categories?page=1"
    assert read_calls[2]["url"] == "https://vendor-api.example.test/catalog/products?size=1"
    assert read_calls[3]["url"] == "https://vendor-api.example.test/catalog/stock?size=1"
    assert read_calls[4]["url"] == (
        "https://vendor-api.example.test/orders?country=KE&createdAfter=2000-01-01&"
        "createdBefore=2000-01-02&size=1"
    )


def test_read_capability_audit_reports_denied_scope_without_response_body(
    tmp_path: Path,
) -> None:
    transport = FakeTransport(
        [
            response(200, {"access_token": "access", "token_type": "bearer"}),
            response(200, {"shops": []}),
            response(200, {"categories": []}),
            response(200, {"products": []}),
            response(403, {"error": "forbidden", "detail": "private-detail"}),
            response(200, {"orders": []}),
        ]
    )
    client = JumiaApiClient(
        base_url="https://vendor-api.example.test",
        client_id="client-id",
        refresh_token="refresh-token",
        transport=transport,
    )

    result = client.audit_read_capabilities(refresh_token_path=tmp_path / "refresh_token")

    assert result.all_read_capabilities_available is False
    assert result.checks[3].status == "forbidden"
    assert result.checks[3].http_status == 403
    assert "private-detail" not in repr(result)


def test_api_error_exposes_allowlisted_code_but_not_response_description(tmp_path: Path) -> None:
    transport = FakeTransport(
        [
            response(
                400,
                {
                    "error": "invalid_grant",
                    "error_description": "refresh-secret-do-not-print",
                },
            )
        ]
    )
    client = JumiaApiClient(
        base_url="https://vendor-api.example.test",
        client_id="client-id",
        refresh_token="refresh-secret-do-not-print",
        transport=transport,
    )

    with pytest.raises(JumiaApiError) as captured:
        client.check_connection(refresh_token_path=tmp_path / "refresh_token")

    message = str(captured.value)
    assert "invalid_grant" in message
    assert "refresh-secret-do-not-print" not in message


def test_invalid_success_payload_fails_closed(tmp_path: Path) -> None:
    transport = FakeTransport([HttpResponse(status=200, body=b"not-json")])
    client = JumiaApiClient(
        base_url="https://vendor-api.example.test",
        client_id="client-id",
        refresh_token="refresh-token",
        transport=transport,
    )

    with pytest.raises(JumiaApiError, match="invalid JSON"):
        client.check_connection(refresh_token_path=tmp_path / "refresh_token")


def test_persist_refresh_token_rejects_empty_value(tmp_path: Path) -> None:
    with pytest.raises(JumiaApiError, match="empty refresh token"):
        persist_refresh_token(tmp_path / "refresh_token", "  ")

from __future__ import annotations

import asyncio

import httpx
import pytest

from airkorea._http import HttpClient
from airkorea.exceptions import (
    AirKoreaAuthError,
    AirKoreaNetworkError,
    AirKoreaNoDataError,
    AirKoreaParseError,
    AirKoreaRateLimitError,
    AirKoreaRequestError,
    AirKoreaServerError,
)
from tests.conftest import AsyncFakeSession, FakeResponse, FakeSession, error_payload, payload


class TimeoutSession:
    async def get(self, url, *, params, timeout):  # type: ignore[no-untyped-def]
        raise httpx.TimeoutException("slow")


class AsyncTimeoutSession:
    async def get(self, url, *, params, timeout):  # type: ignore[no-untyped-def]
        raise httpx.TimeoutException("slow")


async def test_request_adds_common_params() -> None:
    session = FakeSession([FakeResponse(json_data=payload([]))])
    client = HttpClient("decoded-key", session=session, retries=0)

    body = (await client.get_body("https://example.test/base", "endpoint", {"pageNo": 1}))

    assert body["items"] == []
    assert session.last_call.url == "https://example.test/base/endpoint"
    assert session.last_call.params["serviceKey"] == "decoded-key"
    assert session.last_call.params["returnType"] == "json"
    assert session.last_call.params["pageNo"] == 1


async def test_service_key_strips_pasted_whitespace() -> None:
    session = FakeSession([FakeResponse(json_data=payload([]))])
    client = HttpClient(" decoded-\nkey\t ", session=session, retries=0)

    (await client.get_body("https://example.test/base", "endpoint", {}))

    assert session.last_call.params["serviceKey"] == "decoded-key"


async def test_request_can_override_common_param_names() -> None:
    session = FakeSession([FakeResponse(json_data=payload([]))])
    client = HttpClient("decoded-key", session=session, retries=0)

    (await client.get_body(
        "https://example.test/base",
        "endpoint",
        {},
        service_key_param="ServiceKey",
        format_param="type",
        format_value="JSON",
    ))

    assert session.last_call.params["ServiceKey"] == "decoded-key"
    assert session.last_call.params["type"] == "JSON"
    assert "serviceKey" not in session.last_call.params
    assert "returnType" not in session.last_call.params


def test_missing_service_key_is_auth_error() -> None:
    with pytest.raises(AirKoreaAuthError):
        HttpClient("")


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (401, AirKoreaAuthError),
        (403, AirKoreaAuthError),
        (404, AirKoreaRequestError),
        (429, AirKoreaRateLimitError),
        (500, AirKoreaServerError),
    ],
)
async def test_http_status_mapping(status: int, expected: type[Exception]) -> None:
    session = FakeSession([FakeResponse(json_data={}, status_code=status, text="error")])
    client = HttpClient("KEY", session=session, retries=0)

    with pytest.raises(expected):
        (await client.get_body("https://example.test", "endpoint", {}))


async def test_5xx_retries_then_succeeds() -> None:
    session = FakeSession(
        [
            FakeResponse(status_code=500, text="server down"),
            FakeResponse(json_data=payload([]), status_code=200),
        ]
    )
    client = HttpClient("KEY", session=session, retries=1, retry_backoff=0)

    assert (await client.get_body("https://example.test", "endpoint", {}))["items"] == []
    assert len(session.calls) == 2


async def test_network_timeout_maps_to_network_error() -> None:
    client = HttpClient("KEY", session=TimeoutSession(), retries=0)

    with pytest.raises(AirKoreaNetworkError):
        (await client.get_body("https://example.test", "endpoint", {}))


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("03", AirKoreaNoDataError),
        ("20", AirKoreaAuthError),
        ("22", AirKoreaRateLimitError),
        ("30", AirKoreaAuthError),
        ("31", AirKoreaAuthError),
        ("04", AirKoreaServerError),
        ("99", AirKoreaServerError),
        ("12", AirKoreaRequestError),
    ],
)
async def test_result_code_mapping(code: str, expected: type[Exception]) -> None:
    session = FakeSession([FakeResponse(json_data=error_payload(code, "ERROR"))])
    client = HttpClient("KEY", session=session, retries=0)

    with pytest.raises(expected):
        (await client.get_body("https://example.test", "endpoint", {}))


async def test_plain_text_service_key_error_maps_to_auth() -> None:
    session = FakeSession(
        [
            FakeResponse(
                json_error=True,
                text="<OpenAPI_ServiceResponse>SERVICE_KEY_IS_NOT_REGISTERED_ERROR</OpenAPI_ServiceResponse>",
            )
        ]
    )
    client = HttpClient("KEY", session=session, retries=0)

    with pytest.raises(AirKoreaAuthError):
        (await client.get_body("https://example.test", "endpoint", {}))


async def test_json_parse_failure_maps_to_parse_error() -> None:
    session = FakeSession([FakeResponse(json_error=True, text="not json")])
    client = HttpClient("KEY", session=session, retries=0)

    with pytest.raises(AirKoreaParseError):
        (await client.get_body("https://example.test", "endpoint", {}))


@pytest.mark.parametrize(
    "json_data",
    [
        [],
        {"response": []},
        {"response": {"header": []}},
        {"response": {"header": {"resultCode": "00"}, "body": []}},
    ],
)
async def test_malformed_envelope_raises_parse_error(json_data: object) -> None:
    session = FakeSession([FakeResponse(json_data=json_data)])
    client = HttpClient("KEY", session=session, retries=0)

    with pytest.raises(AirKoreaParseError):
        (await client.get_body("https://example.test", "endpoint", {}))


def test_async_request_adds_common_params() -> None:
    async def run() -> None:
        session = AsyncFakeSession([FakeResponse(json_data=payload([]))])
        client = HttpClient("decoded-key", session=session, retries=0)

        body = await client.get_body("https://example.test/base", "endpoint", {"pageNo": 1})

        assert body["items"] == []
        assert session.last_call.url == "https://example.test/base/endpoint"
        assert session.last_call.params["serviceKey"] == "decoded-key"
        assert session.last_call.params["returnType"] == "json"
        assert session.last_call.params["pageNo"] == 1

    asyncio.run(run())


def test_async_5xx_retries_then_succeeds() -> None:
    async def run() -> None:
        session = AsyncFakeSession(
            [
                FakeResponse(status_code=500, text="server down"),
                FakeResponse(json_data=payload([]), status_code=200),
            ]
        )
        client = HttpClient("KEY", session=session, retries=1, retry_backoff=0)

        assert (await client.get_body("https://example.test", "endpoint", {}))["items"] == []
        assert len(session.calls) == 2

    asyncio.run(run())


def test_async_network_timeout_maps_to_network_error() -> None:
    async def run() -> None:
        client = HttpClient("KEY", session=AsyncTimeoutSession(), retries=0)

        with pytest.raises(AirKoreaNetworkError):
            await client.get_body("https://example.test", "endpoint", {})

    asyncio.run(run())


async def test_default_httpx_client_follows_redirects() -> None:
    client = HttpClient("KEY", retries=0)
    try:
        assert isinstance(client._session, httpx.AsyncClient)
        assert client._session.follow_redirects is True
    finally:
        await client.aclose()


async def test_3xx_response_raises_request_error_and_records_exchange() -> None:
    session = FakeSession(
        [
            FakeResponse(
                status_code=302,
                text="redirecting with SECRET+KEY",
                headers={"Location": "https://example.test/next?serviceKey=SECRET+KEY"},
            )
        ]
    )
    client = HttpClient("SECRET+KEY", session=session, retries=0)

    with pytest.raises(AirKoreaRequestError):
        await client.get_body("https://example.test", "endpoint", {})

    assert client.last_exchange is not None
    assert client.last_exchange.status_code == 302
    assert "SECRET+KEY" not in client.last_exchange.response_text
    assert "SECRET+KEY" not in client.last_exchange.response_headers["Location"]


async def test_4xx_5xx_failure_records_exchange_with_scrubbed_headers() -> None:
    session = FakeSession(
        [
            FakeResponse(
                status_code=500,
                text="boom SECRET_KEY_123",
                headers={"X-Echo": "SECRET_KEY_123"},
            )
        ]
    )
    client = HttpClient("SECRET_KEY_123", session=session, retries=0)

    with pytest.raises(AirKoreaServerError):
        await client.get_body("https://example.test", "endpoint", {})

    assert client.last_exchange is not None
    assert client.last_exchange.status_code == 500
    assert "SECRET_KEY_123" not in client.last_exchange.response_text
    assert client.last_exchange.response_headers["X-Echo"] == "<REDACTED>"


@pytest.mark.parametrize(
    ("code", "auth_msg", "expected"),
    [
        ("03", "NODATA_ERROR", AirKoreaNoDataError),
        ("22", "LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS_ERROR", AirKoreaRateLimitError),
        ("32", "UNREGISTERED_IP_ERROR", AirKoreaAuthError),
        ("33", "UNSIGNED_CALL_ERROR", AirKoreaAuthError),
        ("01", "APPLICATION_ERROR", AirKoreaServerError),
        ("02", "DB_ERROR", AirKoreaServerError),
        ("05", "SERVICETIME_OUT", AirKoreaServerError),
        ("12", "NO_OPENAPI_SERVICE_ERROR", AirKoreaRequestError),
    ],
)
async def test_xml_gateway_fault_maps_to_typed_exception(
    code: str, auth_msg: str, expected: type[Exception]
) -> None:
    xml_body = (
        "<OpenAPI_ServiceResponse><cmmMsgHeader>"
        f"<errMsg>SERVICE ERROR</errMsg>"
        f"<returnAuthMsg>{auth_msg}</returnAuthMsg>"
        f"<returnReasonCode>{code}</returnReasonCode>"
        "</cmmMsgHeader></OpenAPI_ServiceResponse>"
    )
    session = FakeSession([FakeResponse(json_error=True, text=xml_body)])
    client = HttpClient("KEY", session=session, retries=0)

    with pytest.raises(expected):
        await client.get_body("https://example.test", "endpoint", {})


@pytest.mark.parametrize("text", ["unlimited html error page", "comma-delimited response"])
async def test_plain_text_does_not_false_positive_on_limit_substrings(text: str) -> None:
    session = FakeSession([FakeResponse(json_error=True, text=text)])
    client = HttpClient("KEY", session=session, retries=0)

    with pytest.raises(AirKoreaParseError):
        await client.get_body("https://example.test", "endpoint", {})


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("01", AirKoreaServerError),
        ("02", AirKoreaServerError),
        ("05", AirKoreaServerError),
        ("32", AirKoreaAuthError),
        ("33", AirKoreaAuthError),
    ],
)
async def test_additional_result_code_mappings(code: str, expected: type[Exception]) -> None:
    session = FakeSession([FakeResponse(json_data=error_payload(code, "ERROR"))])
    client = HttpClient("KEY", session=session, retries=0)

    with pytest.raises(expected):
        await client.get_body("https://example.test", "endpoint", {})


async def test_exchange_scrubs_service_key_in_response_json() -> None:
    session = FakeSession(
        [
            FakeResponse(
                json_data=payload(
                    [{"stationName": "종로구", "echo": "raw=MY_SECRET/KEY enc=MY_SECRET%2FKEY"}]
                )
            )
        ]
    )
    client = HttpClient("MY_SECRET/KEY", session=session, retries=0)

    await client.get_body("https://example.test", "endpoint", {})

    assert client.last_exchange is not None
    dumped = str(client.last_exchange.response_json)
    assert "MY_SECRET/KEY" not in dumped
    assert "MY_SECRET%2FKEY" not in dumped

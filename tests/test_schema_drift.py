"""원천 응답 형식 변경(schema drift) 감지 회귀 테스트."""

from __future__ import annotations

import json
import logging
import warnings
from collections.abc import Awaitable, Callable
from datetime import date, datetime
from pathlib import Path
from typing import Any, get_args

import pytest

from airkorea import AirKoreaSchemaDriftError, AirKoreaSchemaDriftWarning
from airkorea._schema import (
    ENDPOINT_SCHEMAS,
    MEASUREMENT_DEFAULT_VER,
    EndpointSchema,
    check_schema_drift,
    find_missing_fields,
    measurement_schema,
)
from airkorea.client import AirKoreaClient
from airkorea.debug import build_error
from airkorea.exceptions import AirKoreaParseError
from tests.conftest import FakeResponse, FakeSession, payload

LIVE_SAMPLES = Path(__file__).parent / "data" / "live_samples_2026-12-02.json"

Call = Callable[[AirKoreaClient], Awaitable[list[Any]]]

# endpoint 표 이름 → 그 endpoint를 부르는 공개 메서드.
CALLS: dict[str, Call] = {
    "getMsrstnAcctoRltmMesureDnsty": lambda c: c.station_measurements("종로구"),
    "getCtprvnRltmMesureDnsty": lambda c: c.sido_measurements("서울"),
    "getUnityAirEnvrnIdexSnstiveAboveMsrstnList": lambda c: c.unhealthy_stations(),
    "getMinuDustFrcstDspth": lambda c: c.forecast_notices(),
    "getMinuDustWeekFrcstDspth": lambda c: c.weekly_forecasts(),
    "getMsrstnList": lambda c: c.stations(),
    "getNearbyMsrstnList": lambda c: c.nearby_stations(tm_x=1.0, tm_y=2.0),
    "getTMStdrCrdnt": lambda c: c.tm_coordinates("혜화동"),
    "getCtprvnMesureLIst": lambda c: c.sido_average_stats(item_code="PM10"),
    "getCtprvnMesureSidoLIst": lambda c: c.city_average_stats("서울"),
    "getMsrstnAcctoRDyrg": lambda c: c.station_daily_stats("20260401", "20260402"),
    "getMsrstnAcctoRMmrg": lambda c: c.station_monthly_stats("20260401", "20260402"),
    "getOzAdvsryOccrrncInfo": lambda c: c.ozone_advisories(),
    "getYlwsndAdvsryOccrrncInfo": lambda c: c.yellow_dust_advisories(),
    "getUlfptcaAlarmInfo": lambda c: c.dust_alarms(2026),
    "getSvckeyDalyStats": lambda c: c.traffic_stats("2026-04-30"),
    "getMinuDustFrcstDspth50Over": lambda c: c.high_pm25_forecasts("2026-04-30"),
    "getMsrstnKhaiRltmDnsty": lambda c: c.cai_measurements(),
    "arpltsNtnBkgrDnstSyrdt/getList": lambda c: c.background_concentrations("20260401", "백령도"),
    "atmstMsrstnRltmInfo/getList": lambda c: c.english_measurements(),
    "atmstMsrstnInfoEngNm/getList": lambda c: c.english_stations(),
}
MEASUREMENT_ENDPOINTS = ("getMsrstnAcctoRltmMesureDnsty", "getCtprvnRltmMesureDnsty")


def _schema(endpoint: str) -> Any:
    if endpoint in MEASUREMENT_ENDPOINTS:
        return measurement_schema(endpoint, MEASUREMENT_DEFAULT_VER)
    return ENDPOINT_SCHEMAS[endpoint]


def _client(rows: Any, *, mode: str = "raise") -> AirKoreaClient:
    session = FakeSession([FakeResponse(json_data=payload(rows))])
    return AirKoreaClient(
        service_key="KEY",
        session=session,
        retries=0,
        schema_drift=mode,  # type: ignore[arg-type]
    )


def _sample_value(model: Any, field: str) -> str:
    annotation = model.model_fields[field].annotation
    types = set(get_args(annotation)) or {annotation}
    if datetime in types:
        return "2026-04-30 13:00"
    if date in types:
        return "2026-04-30"
    if float in types or "Mapping" in str(annotation):
        return "1.5"
    if int in types:
        return "2"
    return "x"


#: live 표본이 없어(이 키로 403) ``verified=False``인 endpoint. 표본을 남기고 검증으로
#: 올리면 여기서도 뺀다(_schema.py 머리말의 승격 절차).
UNVERIFIED_ENDPOINTS = frozenset(
    {
        "getCtprvnMesureLIst",
        "getCtprvnMesureSidoLIst",
        "getMsrstnAcctoRDyrg",
        "getMsrstnAcctoRMmrg",
        "getOzAdvsryOccrrncInfo",
        "getYlwsndAdvsryOccrrncInfo",
        "getUlfptcaAlarmInfo",
        "getSvckeyDalyStats",
        "getMinuDustFrcstDspth50Over",
        "getMsrstnKhaiRltmDnsty",
        "arpltsNtnBkgrDnstSyrdt/getList",
        "atmstMsrstnRltmInfo/getList",
        "atmstMsrstnInfoEngNm/getList",
    }
)


def test_verified_flag_matches_live_samples() -> None:
    """live 표본이 있는 endpoint만 검증이고, 나머지 13개는 미검증이다."""

    live = set(json.loads(LIVE_SAMPLES.read_text("utf-8"))["endpoints"])
    for endpoint in CALLS:
        schema = _schema(endpoint)
        verified = schema.verified
        assert verified == (endpoint not in UNVERIFIED_ENDPOINTS), endpoint
        assert verified == (endpoint in live), endpoint


async def test_unverified_field_missing_only_warns_even_in_raise_mode() -> None:
    row = {"msrstnNm": "백령도", "msrmtYmd": "20260401", "so2Value": "0.001", "coValue": "0.2",
           "o3Value": "0.03", "no2Value": "0.004", "pm10Value": "20"}
    row["pm25Renamed"] = "9"
    expected = r"pm25_value\(pm25Value\|pm25Vl\)\[미검증\]"
    with pytest.warns(AirKoreaSchemaDriftWarning, match=expected):
        rows = await CALLS["arpltsNtnBkgrDnstSyrdt/getList"](_client([row]))
    assert rows[0].pm25_value is None


def test_verified_and_unverified_missing_together_raises() -> None:
    schema = EndpointSchema(
        expected={"a": ("a",), "b": ("b",)}, unverified=frozenset({"b"})
    )
    with pytest.raises(AirKoreaSchemaDriftError) as caught:
        check_schema_drift([{"c": 1}], schema, endpoint="e")
    assert caught.value.unverified_fields == ("b",)
    assert "b(b)[미검증]" in str(caught.value)


def test_every_typed_endpoint_has_a_schema() -> None:
    assert set(CALLS) == set(ENDPOINT_SCHEMAS) | set(MEASUREMENT_ENDPOINTS)


def test_live_samples_match_current_schema() -> None:
    """2026-12-02 실제 응답 키 집합이 표와 어긋나지 않는다(krex 같은 진행형 사고 탐지)."""

    samples = json.loads(LIVE_SAMPLES.read_text(encoding="utf-8"))["endpoints"]
    assert samples
    for endpoint, sample in samples.items():
        rows = [dict.fromkeys(sample["key_counts"], "1")]
        assert find_missing_fields(rows, _schema(endpoint).expected) == (), endpoint


LIVE_ENDPOINTS = sorted(json.loads(LIVE_SAMPLES.read_text("utf-8"))["endpoints"])


@pytest.mark.parametrize("endpoint", LIVE_ENDPOINTS)
async def test_live_sample_rows_parse_without_drift(endpoint: str) -> None:
    samples = json.loads(LIVE_SAMPLES.read_text(encoding="utf-8"))["endpoints"]
    rows = await CALLS[endpoint](_client([samples[endpoint]["sample_row"]]))
    assert len(rows) == 1


@pytest.mark.parametrize("endpoint", sorted(CALLS))
async def test_every_alias_in_table_is_read_by_parser(endpoint: str) -> None:
    """표의 alias마다 파서가 실제로 그 키를 읽는지(표와 파서가 어긋나지 않는지) 확인한다."""

    schema = _schema(endpoint)
    base_rows = await CALLS[endpoint](_client([_full_row(schema, None)]))
    model = type(base_rows[0])
    for name, aliases in schema.expected.items():
        for alias in aliases:
            row = _full_row(schema, model)
            for other in aliases:
                row.pop(other, None)
            row[alias] = _sample_value(model, name)
            parsed = (await CALLS[endpoint](_client([row])))[0]
            value = getattr(parsed, name)
            assert value not in (None, {}), f"{endpoint}.{name} <- {alias}"


def _full_row(schema: Any, model: Any) -> dict[str, Any]:
    row: dict[str, Any] = {}
    for name, aliases in schema.expected.items():
        row[aliases[0]] = "x" if model is None else _sample_value(model, name)
    if model is None:
        # 모델을 아직 모를 때는 타입 오류가 나지 않게 빈 값으로 채운다.
        row = dict.fromkeys(row, "")
        if "stationName" in row:
            row["stationName"] = "종로구"
    return row


async def test_renamed_field_raises_drift_error_without_values() -> None:
    """krex 사고 재현: 원천이 키 이름을 바꾸면 조용히 None이 아니라 실패한다."""

    row = {"stationName": "중구", "addr": "서울 비밀주소 1", "year": "1995", "mangName": "도시대기",
           "item": "PM10", "dmY": "126.9"}
    row["latitudeNew"] = row.pop("dmX", "37.5")
    with pytest.raises(AirKoreaSchemaDriftError) as caught:
        await _client([row, dict(row)]).stations()
    error = caught.value
    assert isinstance(error, AirKoreaParseError)
    assert error.endpoint == "getMsrstnList"
    assert error.missing_fields == (("lat", ("dmX",)),)
    assert error.unexpected_keys == ("latitudeNew",)
    assert "비밀주소" not in str(error)
    assert "37.5" not in str(error)


async def test_sparse_and_empty_values_are_not_drift() -> None:
    full = {"stationName": "종로구", "addr": "", "tm": None}
    sparse = {"stationName": "중구", "tm": "1.2"}
    rows = await _client([full, sparse]).nearby_stations(tm_x=1.0, tm_y=2.0)
    assert [row.addr for row in rows] == [None, None]


async def test_empty_response_is_not_drift() -> None:
    assert await _client([]).stations() == []


async def test_warn_mode_returns_rows_and_warns() -> None:
    with pytest.warns(AirKoreaSchemaDriftWarning, match="getNearbyMsrstnList"):
        rows = await _client([{"stationName": "종로구", "addr": "x"}], mode="warn").nearby_stations(
            tm_x=1.0, tm_y=2.0
        )
    assert rows[0].distance_km is None


def test_invalid_mode_is_rejected() -> None:
    with pytest.raises(ValueError, match="schema_drift"):
        AirKoreaClient(service_key="KEY", session=FakeSession([]), schema_drift="off")  # type: ignore[arg-type]


async def test_measurement_version_fields_only_checked_for_default_ver() -> None:
    schema = measurement_schema("getMsrstnAcctoRltmMesureDnsty", "1.0")
    legacy = {aliases[0]: "1" for aliases in schema.expected.values()}
    legacy["dataTime"] = "2026-04-30 13:00"
    rows = await _client([legacy]).station_measurements("종로구", ver="1.0")
    assert rows[0].pm25_value is None
    with pytest.raises(AirKoreaSchemaDriftError, match="pm25Value"):
        await _client([legacy]).station_measurements("종로구")


def test_check_schema_drift_helper_direct() -> None:
    schema = ENDPOINT_SCHEMAS["getNearbyMsrstnList"]
    check_schema_drift([], schema, endpoint="e")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        check_schema_drift([{"stationName": "a", "addr": "b", "tm": "1"}], schema, endpoint="e")


async def test_items_missing_with_positive_total_count_is_parse_error() -> None:
    session = FakeSession(
        [
            FakeResponse(
                json_data={
                    "response": {
                        "header": {"resultCode": "00"},
                        "body": {"totalCount": 3, "pageNo": 1},
                    }
                }
            )
        ]
    )
    client = AirKoreaClient(service_key="KEY", session=session, retries=0)
    with pytest.raises(AirKoreaParseError, match="items is missing"):
        await client.stations()


async def test_items_missing_with_zero_total_count_is_empty() -> None:
    session = FakeSession(
        [FakeResponse(json_data={"response": {"header": {"resultCode": "00"}, "body": {}}})]
    )
    client = AirKoreaClient(service_key="KEY", session=session, retries=0)
    assert await client.stations() == []


async def test_missing_body_with_success_code_is_parse_error() -> None:
    session = FakeSession([FakeResponse(json_data={"response": {"header": {"resultCode": "00"}}})])
    client = AirKoreaClient(service_key="KEY", session=session, retries=0)
    with pytest.raises(AirKoreaParseError, match="body object is missing"):
        await client.stations()


async def test_o3_season_forecast_fields_are_unverified_and_only_warn() -> None:
    """겨울 PM 표본으로만 확인한 통보문에서 오존철 필드가 빠지면 경고만 낸다."""

    sample = json.loads(LIVE_SAMPLES.read_text("utf-8"))["endpoints"]["getMinuDustFrcstDspth"]
    row = dict(sample["sample_row"])
    row.pop("actionKnack")
    with pytest.warns(AirKoreaSchemaDriftWarning, match=r"action\(actionKnack\)\[미검증\]"):
        notices = await _client([row]).forecast_notices()
    assert notices[0].action is None
    row.pop("informOverall")
    with pytest.raises(AirKoreaSchemaDriftError, match="overall"):
        await _client([row]).forecast_notices()


async def test_every_drift_is_logged_in_both_modes(caplog: pytest.LogCaptureFixture) -> None:
    row = {"stationName": "중구", "addr": "x"}
    caplog.set_level(logging.WARNING, logger="airkorea")
    with pytest.raises(AirKoreaSchemaDriftError):
        await _client([row]).nearby_stations(tm_x=1.0, tm_y=2.0)
    for _ in range(2):
        with pytest.warns(AirKoreaSchemaDriftWarning):
            await _client([row], mode="warn").nearby_stations(tm_x=1.0, tm_y=2.0)
    records = [r for r in caplog.records if r.name == "airkorea" and "distance_km" in r.message]
    assert len(records) == 3


def test_debug_error_maps_drift_error_to_parse_by_hierarchy() -> None:
    error = AirKoreaSchemaDriftError("getMsrstnList", (("lat", ("dmX",)),))
    assert build_error(error)["failure_kind"] == "parse"


async def test_unhealthy_station_blank_name_rows_are_skipped_with_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rows = [
        {"stationName": "종로구", "addr": "서울 종로구"},
        {"stationName": "", "addr": "비공개 주소"},
    ]
    caplog.set_level(logging.WARNING, logger="airkorea")
    with pytest.warns(UserWarning, match="1개를 건너뜀"):
        stations = await _client(rows).unhealthy_stations()
    assert [station.station_name for station in stations] == ["종로구"]
    assert all("비공개 주소" not in record.message for record in caplog.records)


async def test_raw_call_also_rejects_missing_items_with_positive_total() -> None:
    """envelope 강화는 raw call()/iter_pages()에도 적용된다(동작 변경)."""

    session = FakeSession(
        [FakeResponse(json_data={"response": {"header": {"resultCode": "00"},
                                              "body": {"totalCount": 2}}})]
    )
    client = AirKoreaClient(service_key="KEY", session=session, retries=0)
    with pytest.raises(AirKoreaParseError, match="items is missing"):
        await client.call("MsrstnInfoInqireSvc", "getMsrstnList")

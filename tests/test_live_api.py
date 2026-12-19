from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime

import pytest

from airkorea import AirKoreaClient, AirKoreaNoDataError, SidoName
from airkorea._convert import KST
from airkorea.metadata import load_service_key

pytestmark = pytest.mark.integration


def _require_live() -> None:
    if os.getenv("AIRKOREA_RUN_LIVE") != "1":
        pytest.skip("set AIRKOREA_RUN_LIVE=1 to run live AirKorea API tests")
    if not load_service_key():
        pytest.skip("DATA_GO_KR_SERVICE_KEY is not set")


async def test_live_station_measurements_and_latest() -> None:
    _require_live()

    async with AirKoreaClient() as air:
        rows = await air.station_measurements("종로구", num_of_rows=1)
        latest = await air.latest_station_measurement("종로구")

    assert isinstance(rows, list)
    assert rows, "live station response must contain observations"
    assert rows[0].station_name
    assert rows[0].raw
    assert latest is not None
    assert latest.station_name


async def test_live_sido_measurements_seoul_and_nationwide() -> None:
    _require_live()

    async with AirKoreaClient() as air:
        seoul = await air.sido_measurements(SidoName.SEOUL, num_of_rows=2)
        nationwide = await air.sido_measurements("전국", num_of_rows=2)

    assert seoul
    assert seoul[0].station_name
    assert nationwide
    assert nationwide[0].station_name


async def test_live_unhealthy_stations() -> None:
    _require_live()

    async with AirKoreaClient() as air:
        rows = await air.unhealthy_stations(num_of_rows=5)

    assert isinstance(rows, list)
    if rows:
        assert rows[0].station_name


async def test_live_forecast_notices_and_weekly_forecasts() -> None:
    _require_live()
    today = datetime.now(KST).date()

    async with AirKoreaClient() as air:
        notices = await air.forecast_notices(search_date=today, num_of_rows=2)
        weekly = await air.weekly_forecasts(search_date=today, num_of_rows=2)

    assert isinstance(notices, list)
    assert isinstance(weekly, list)
    if notices:
        assert notices[0].raw
    if weekly:
        assert weekly[0].raw


async def test_live_station_metadata_nearby_and_tm_coordinates() -> None:
    _require_live()

    async with AirKoreaClient() as air:
        stations = await air.stations(addr="서울", num_of_rows=2)
        nearby = await air.nearby_stations(lat=37.5665, lon=126.9780)
        tm_rows = await air.tm_coordinates("혜화동", num_of_rows=2)

    assert stations
    assert stations[0].station_name
    assert nearby
    assert nearby[0].station_name
    assert tm_rows
    assert tm_rows[0].tm_x is not None
    assert tm_rows[0].tm_y is not None


async def test_live_measurement_near_chains_wgs84_to_latest() -> None:
    _require_live()

    async with AirKoreaClient() as air:
        measurement = await air.measurement_near(lat=37.5665, lon=126.9780)

    assert measurement is not None
    assert measurement.station_name
    assert measurement.raw


async def test_live_call_and_iter_pages_pagination() -> None:
    _require_live()

    async with AirKoreaClient() as air:
        first_page = await air.call(
            "MsrstnInfoInqireSvc",
            "getMsrstnList",
            {"addr": "서울"},
            page_no=1,
            num_of_rows=2,
        )
        pages = [
            page
            async for page in air.iter_pages(
                "MsrstnInfoInqireSvc",
                "getMsrstnList",
                {"addr": "서울"},
                num_of_rows=2,
                max_pages=2,
            )
        ]

    assert first_page.items
    assert "serviceKey" not in first_page.request_params
    assert len(pages) >= 1
    assert all("serviceKey" not in page.request_params for page in pages)
    if len(pages) == 2:
        assert pages[0].page_no == 1
        assert pages[1].page_no == 2


async def test_live_no_data_or_empty_list_for_unknown_station() -> None:
    _require_live()

    async with AirKoreaClient() as air:
        try:
            rows = await air.station_measurements("__NO_SUCH_STATION_999999__", num_of_rows=1)
        except AirKoreaNoDataError:
            return
    assert rows == []


def test_live_cli_station_smoke() -> None:
    _require_live()
    key = load_service_key() or ""

    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "airkorea.cli",
            "station",
            "--station-name",
            "종로구",
            "--num-of-rows",
            "1",
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    parsed = json.loads(completed.stdout)
    assert isinstance(parsed, list)
    assert parsed
    assert parsed[0]["station_name"]
    if key:
        assert key not in completed.stdout
        assert key not in completed.stderr

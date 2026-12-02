"""원천 응답 형식 변경(schema drift) 감지 표와 검사 헬퍼.

파서는 ``row.get(key)``로 읽고 값이 없으면 ``None``을 넣는다. 원천이 필드
이름을 바꾸면 오류 없이 모든 행이 ``None``이 되므로, endpoint마다 "원천이
보내는 필드 → 파서가 읽는 alias" 표를 두고 응답(페이지) 단위로 검사한다.

- 값이 빈 것(``""``, null)은 정상 결측이다. 키 자체가 없을 때만 본다.
- 일부 행에서만 없는 것은 희소 필드로 정상이다. 행이 1개 이상인데 모든
  행에서 alias가 하나도 없을 때만 형식 변경으로 본다.
- 알려진 alias 밖의 새 키는 실패 사유가 아니다. 실패할 때 메시지에만 싣는다.

표의 키는 모델 필드 이름이고, alias 순서는 파서가 읽는 순서와 같다.

## 검증된 필드와 미검증 필드

- 검증(``verified=True``, 기본): 실제 응답 표본으로 키가 온다는 것을 확인한 필드.
  사라지면 클라이언트 모드(기본 ``schema_drift="raise"``)를 따른다.
- 미검증(``verified=False`` 또는 ``unverified``에 든 필드): 이 저장소의 키로 호출하지
  못해(403) 파서 alias·원천 문서로만 아는 필드. 추측이 틀렸을 수 있으므로 사라져도
  모드와 무관하게 ``AirKoreaSchemaDriftWarning`` 경고만 낸다. 검증된 필드가 함께
  사라지면 예외 메시지에 ``[미검증]`` 표시와 같이 실린다.

미검증 필드를 검증으로 올리는 법:

1. 그 서비스가 승인된 키로 읽기 전용 GET을 한두 번 해 실제 응답을 뜬다(키는 출력하지 않는다).
2. endpoint의 키 집합과 첫 행을 ``tests/data/live_samples_<YYYY-MM-DD>.json``의
   ``endpoints.<endpoint>``에 남긴다(``key_counts``·``sample_row``).
3. 이 표에서 그 endpoint의 ``verified=False``(또는 ``unverified``의 필드)를 지우고, 실측과
   다른 alias는 실측에 맞춘다. 원천이 통째로 안 보내는 필드는 ``optional``로 옮긴다.
4. ``tests/test_schema_drift.py``의 ``test_live_samples_match_current_schema``가 새 표본을
   읽는지, ``UNVERIFIED_ENDPOINTS``에서 그 endpoint를 뺐는지 확인한다.
"""

from __future__ import annotations

import logging
import warnings
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from airkorea.exceptions import AirKoreaSchemaDriftError, AirKoreaSchemaDriftWarning

SchemaDriftMode = Literal["raise", "warn"]
SCHEMA_DRIFT_MODES: tuple[SchemaDriftMode, ...] = ("raise", "warn")

FieldAliases = Mapping[str, tuple[str, ...]]

_MAX_UNEXPECTED_KEYS = 10

#: 형식 변경은 ``warnings``(기본 필터는 같은 위치 경고를 한 번만 보여 준다)와 별도로
#: 이 logger에 매번 WARNING으로 남긴다(값 없는 같은 메시지). 장기 수집기는 이 logger를 본다.
logger = logging.getLogger("airkorea")


@dataclass(frozen=True)
class EndpointSchema:
    """endpoint 하나의 필드 표.

    ``expected``는 원천이 늘 보내는 필드(검사 대상), ``optional``은 파서가
    읽지만 원천이 통째로 안 보낼 수 있는 필드(검사 제외, 알려진 키로만 쓴다).
    """

    expected: FieldAliases
    optional: FieldAliases = field(default_factory=dict)
    #: False면 ``expected`` 전부가 미검증이다(live 표본 없음).
    verified: bool = True
    #: ``verified=True``인 표에서 개별로 미검증인 필드 이름.
    unverified: frozenset[str] = frozenset()

    def is_verified(self, name: str) -> bool:
        return self.verified and name not in self.unverified

    def known_keys(self) -> frozenset[str]:
        keys: set[str] = set()
        for aliases in (*self.expected.values(), *self.optional.values()):
            keys.update(aliases)
        return frozenset(keys)


def validate_schema_drift_mode(mode: str) -> SchemaDriftMode:
    if mode == "raise":
        return "raise"
    if mode == "warn":
        return "warn"
    raise ValueError(f"schema_drift must be one of {SCHEMA_DRIFT_MODES}, got {mode!r}")


def find_missing_fields(
    rows: Iterable[Mapping[str, Any]],
    expected: FieldAliases,
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """모든 행에서 alias 키가 하나도 없는 필드를 반환한다(행이 없으면 빈 tuple)."""

    present: set[str] = set()
    seen_row = False
    for row in rows:
        seen_row = True
        present.update(str(key) for key in row)
    if not seen_row:
        return ()
    return tuple(
        (name, aliases)
        for name, aliases in expected.items()
        if not any(alias in present for alias in aliases)
    )


def check_schema_drift(
    rows: list[Mapping[str, Any]],
    schema: EndpointSchema,
    *,
    endpoint: str,
    mode: SchemaDriftMode = "raise",
) -> None:
    """응답 행 묶음에서 형식 변경을 찾으면 예외(기본) 또는 경고를 낸다."""

    missing = find_missing_fields(rows, schema.expected)
    if not missing:
        return
    known = schema.known_keys()
    unexpected = sorted({str(key) for row in rows for key in row} - known)
    unverified = tuple(name for name, _ in missing if not schema.is_verified(name))
    error = AirKoreaSchemaDriftError(
        endpoint,
        missing,
        tuple(unexpected[:_MAX_UNEXPECTED_KEYS]),
        unverified_fields=unverified,
    )
    # 미검증 필드만 사라졌으면 표가 틀렸을 수 있으므로 모드와 무관하게 경고만 낸다.
    logger.warning(str(error))
    if mode == "warn" or len(unverified) == len(missing):
        warnings.warn(str(error), AirKoreaSchemaDriftWarning, stacklevel=3)
        return
    raise error


# --- endpoint 표 --------------------------------------------------------------
# 근거: 2026-12-02 live 응답 표본(tests/data/live_samples_2026-12-02.json)으로 확인한
# endpoint는 "검증", 이 저장소의 키로 403이라 표본이 없는 endpoint는 ``verified=False``
# (미검증)다. 미검증 endpoint는 파서 alias를 기대값으로 두되 사라져도 경고만 낸다.

_MEASUREMENT_BASE: FieldAliases = {
    "data_time": ("dataTime",),
    "khai_value": ("khaiValue",),
    "khai_grade": ("khaiGrade",),
    "so2_value": ("so2Value",),
    "co_value": ("coValue",),
    "o3_value": ("o3Value",),
    "no2_value": ("no2Value",),
    "pm10_value": ("pm10Value",),
    "so2_grade": ("so2Grade",),
    "co_grade": ("coGrade",),
    "o3_grade": ("o3Grade",),
    "no2_grade": ("no2Grade",),
    "pm10_grade": ("pm10Grade",),
}
# ver 파라미터로 늘어나는 필드. ver=1.3(기본값)일 때만 검사한다.
_MEASUREMENT_V13: FieldAliases = {
    "mang_name": ("mangName",),
    "pm10_value_24h": ("pm10Value24",),
    "pm25_value": ("pm25Value",),
    "pm25_value_24h": ("pm25Value24",),
    "pm25_grade": ("pm25Grade",),
    "pm10_grade_1h": ("pm10Grade1h",),
    "pm25_grade_1h": ("pm25Grade1h",),
}
MEASUREMENT_DEFAULT_VER = "1.3"


def measurement_schema(endpoint: str, ver: str | None) -> EndpointSchema:
    """측정 endpoint 표. ver가 기본값이 아니면 버전 의존 필드는 검사하지 않는다."""

    expected = dict(_MEASUREMENT_BASE)
    optional: dict[str, tuple[str, ...]] = {}
    if ver == MEASUREMENT_DEFAULT_VER:
        expected.update(_MEASUREMENT_V13)
    else:
        optional.update(_MEASUREMENT_V13)
    if endpoint == "getCtprvnRltmMesureDnsty":
        # 검증: 시도별 응답은 행마다 측정소·시도 이름을 싣는다.
        expected["station_name"] = ("stationName",)
        expected["sido_name"] = ("sidoName",)
    else:
        # 검증: 측정소별 응답은 stationName·sidoName을 싣지 않는다(요청값으로 채움).
        optional["station_name"] = ("stationName",)
        optional["sido_name"] = ("sidoName",)
    return EndpointSchema(expected=expected, optional=optional)


ENDPOINT_SCHEMAS: dict[str, EndpointSchema] = {
    # 검증: 통합대기환경지수 나쁨 이상 측정소는 stationName·addr만 보낸다(UnhealthyStation).
    "getUnityAirEnvrnIdexSnstiveAboveMsrstnList": EndpointSchema(
        expected={"station_name": ("stationName",), "addr": ("addr",)},
    ),
    # 검증(겨울 PM10·PM2.5 통보문만). 오존(O3) 통보문은 4~10월에만 나와 표본이 없으므로
    # 행동요령·원인·등급은 오존철 응답으로 확인하기 전까지 미검증이다.
    "getMinuDustFrcstDspth": EndpointSchema(
        expected={
            "data_time": ("dataTime",),
            "inform_code": ("informCode",),
            "inform_data": ("informData",),
            "overall": ("informOverall", "infornOverall"),
            "cause": ("informCause",),
            "grade": ("informGrade",),
            "action": ("actionKnack",),
        },
        # 이미지 개수는 통보문마다 다르다(imageUrl1..9).
        optional={"image_urls": tuple(f"imageUrl{index}" for index in range(1, 10))},
        unverified=frozenset({"action", "cause", "grade"}),
    ),
    # 검증.
    "getMinuDustWeekFrcstDspth": EndpointSchema(
        expected={
            "presented_at": ("presnatnDt", "presentnDt"),
            "first_date": ("frcstOneDt",),
            "first_content": ("frcstOneCn",),
            "second_date": ("frcstTwoDt",),
            "second_content": ("frcstTwoCn",),
            "third_date": ("frcstThreeDt",),
            "third_content": ("frcstThreeCn",),
            "fourth_date": ("frcstFourDt",),
            "fourth_content": ("frcstFourCn",),
        },
    ),
    # 검증.
    "getMsrstnList": EndpointSchema(
        expected={
            "station_name": ("stationName",),
            "addr": ("addr",),
            "year": ("year",),
            "mang_name": ("mangName",),
            "item": ("item",),
            "lat": ("dmX",),
            "lon": ("dmY",),
        },
    ),
    # 검증.
    "getNearbyMsrstnList": EndpointSchema(
        expected={
            "station_name": ("stationName",),
            "addr": ("addr",),
            "distance_km": ("tm",),
        },
    ),
    # 검증.
    "getTMStdrCrdnt": EndpointSchema(
        expected={
            "sido_name": ("sidoName",),
            "sgg_name": ("sggName",),
            "umd_name": ("umdName",),
            "tm_x": ("tmX",),
            "tm_y": ("tmY",),
        },
    ),
}

_STAT_VALUES: FieldAliases = {
    "so2_value": ("so2Value",),
    "co_value": ("coValue",),
    "o3_value": ("o3Value",),
    "no2_value": ("no2Value",),
    "pm10_value": ("pm10Value",),
    "pm25_value": ("pm25Value",),
}
REGION_KEYS: tuple[str, ...] = (
    "seoul",
    "busan",
    "daegu",
    "incheon",
    "gwangju",
    "daejeon",
    "ulsan",
    "gyeonggi",
    "gangwon",
    "chungbuk",
    "chungnam",
    "jeonbuk",
    "jeonnam",
    "gyeongbuk",
    "gyeongnam",
    "jeju",
    "sejong",
)
# 통계 4개 endpoint는 파서 하나를 같이 쓴다. 파서가 읽는 모든 alias를 알려진 키로 둔다.
_STAT_ALL: FieldAliases = {
    "data_time": ("dataTime",),
    "measurement_date": ("msurDt", "msrmtYmd", "dataDate"),
    "station_name": ("msrstnName", "stationName", "msrstnNm"),
    "sido_name": ("sidoName", "sidoNm"),
    "city_name": ("cityName", "sggName", "districtName"),
    "item_code": ("itemCode",),
    "data_gubun": ("dataGubun",),
    **_STAT_VALUES,
    "region_values": REGION_KEYS,
}


def _stat_schema(*expected_fields: str, values: bool = True) -> EndpointSchema:
    names = set(expected_fields) | (set(_STAT_VALUES) if values else set())
    return EndpointSchema(
        expected={name: aliases for name, aliases in _STAT_ALL.items() if name in names},
        optional={name: aliases for name, aliases in _STAT_ALL.items() if name not in names},
        # 통계 4개 endpoint는 모두 미검증(403)이다.
        verified=False,
    )


ENDPOINT_SCHEMAS.update(
    {
        # 미검증: 시도별 평균은 항목 하나(itemCode)의 시도 열(seoul..sejong)을 보낸다.
        "getCtprvnMesureLIst": _stat_schema(
            "data_time", "item_code", "data_gubun", "region_values", values=False
        ),
        # 미검증: 시군구별 평균.
        "getCtprvnMesureSidoLIst": _stat_schema("data_time", "sido_name", "city_name"),
        # 미검증: 측정소별 일평균.
        "getMsrstnAcctoRDyrg": _stat_schema("measurement_date", "station_name"),
        # 미검증: 측정소별 월평균. 월 단위 날짜 키 이름을 확인하지 못해 날짜는 검사하지 않는다.
        "getMsrstnAcctoRMmrg": _stat_schema("station_name"),
        # 미검증: 오존·황사 주의보. 두 서비스가 같은 파서를 쓰고 일부 열(moveName·
        # maxVal·issueLvl·sn)은 한쪽에만 있을 수 있어 공통 열만 검사한다.
        "getOzAdvsryOccrrncInfo": EndpointSchema(
            expected={
                "data_date": ("dataDate", "issueDate"),
                "district_name": ("districtName",),
                "issue_time": ("issueTime",),
                "issue_value": ("issueVal",),
            },
            optional={
                "serial_number": ("sn",),
                "move_name": ("moveName",),
                "clear_time": ("clearTime",),
                "clear_value": ("clearVal",),
                "max_value": ("maxVal",),
                "issue_level": ("issueLvl",),
            },
            verified=False,
        ),
        # 미검증: 미세먼지 경보 발령 현황.
        "getUlfptcaAlarmInfo": EndpointSchema(
            expected={
                "data_date": ("dataDate",),
                "district_name": ("districtName",),
                "move_name": ("moveName",),
                "item_code": ("itemCode",),
                "issue_gbn": ("issueGbn",),
                "issue_date": ("issueDate",),
                "issue_time": ("issueTime",),
                "issue_value": ("issueVal",),
                "clear_date": ("clearDate",),
                "clear_time": ("clearTime",),
                "clear_value": ("clearVal",),
            },
            optional={"serial_number": ("sn",)},
            verified=False,
        ),
        # 미검증: 서비스키 일별 트래픽 통계.
        "getSvckeyDalyStats": EndpointSchema(
            expected={
                "connection_date": ("conectDe", "connectDe", "searchDate"),
                "service_name": ("conectOprtinNm", "connectOprtinNm"),
                "count": ("conectCo", "connectCo"),
            },
            verified=False,
        ),
        # 미검증: 고농도 PM2.5 예보.
        "getMinuDustFrcstDspth50Over": EndpointSchema(
            expected={
                "data_time": ("dataTime",),
                "inform_data": ("informData", "searchDate"),
                "overall": ("informOverall", "infornOverall"),
            },
            optional={
                "cause": ("informCause",),
                "grade": ("informGrade",),
            },
            verified=False,
        ),
        # 미검증: 실시간 통합대기환경지수(CAI).
        "getMsrstnKhaiRltmDnsty": EndpointSchema(
            expected={
                "station_name": ("stationName", "msrstnName", "msrstnNm"),
                "data_time": ("dataTime", "msurDt"),
                "khai_value": ("khaiValue",),
                "khai_grade": ("khaiGrade",),
            },
            optional={
                "station_code": ("stationCode", "msrstnCode", "msrstnCd"),
                "mang_name": ("mangName",),
                "main_pollutant": ("mainPollutant", "mainPollutantName"),
            },
            verified=False,
        ),
    }
)
# 오존·황사는 같은 파서·같은 표를 쓴다.
ENDPOINT_SCHEMAS["getYlwsndAdvsryOccrrncInfo"] = ENDPOINT_SCHEMAS["getOzAdvsryOccrrncInfo"]

# endpoint 이름이 모두 "getList"인 영문·배경농도 서비스는 "서비스/getList"로 적는다.
ENDPOINT_SCHEMAS.update(
    {
        # 미검증: 국가배경농도 합성데이터.
        "arpltsNtnBkgrDnstSyrdt/getList": EndpointSchema(
            expected={
                "measurement_date": ("msrmtYmd", "msurDt", "dataDate"),
                "station_name": ("msrstnNm", "msrstnName", "stationName"),
                "so2_value": ("so2Value", "so2Vl"),
                "co_value": ("coValue", "coVl"),
                "o3_value": ("o3Value", "o3Vl"),
                "no2_value": ("no2Value", "no2Vl"),
                "pm10_value": ("pm10Value", "pm10Vl"),
                "pm25_value": ("pm25Value", "pm25Vl"),
            },
            optional={"measurement_time": ("msrmtTm", "msrmtHr", "dataTime")},
            verified=False,
        ),
        # 미검증: 영문 실시간 측정정보.
        "atmstMsrstnRltmInfo/getList": EndpointSchema(
            expected={
                "station_name": ("msrstnNm", "stationName"),
                "station_name_english": ("msrstnEngNm", "stationNameEng", "engName"),
                "data_time": ("dataTime", "msurDt"),
                **_STAT_VALUES,
            },
            optional={
                "mang_name": ("mangName",),
                "station_code": ("stationCode", "msrstnCode", "msrstnCd"),
                "khai_value": ("khaiValue",),
                "khai_grade": ("khaiGrade",),
            },
            verified=False,
        ),
        # 미검증: 영문 측정소 정보.
        "atmstMsrstnInfoEngNm/getList": EndpointSchema(
            expected={
                "station_name": ("msrstnNm", "stationName"),
                "station_name_english": ("msrstnEngNm", "stationNameEng", "engName"),
                "road_address": ("roadNmAddr", "addr"),
                "lat": ("dmX", "lat"),
                "lon": ("dmY", "lon"),
            },
            optional={"road_address_english": ("roadNmAddrEng", "addrEng")},
            verified=False,
        ),
    }
)

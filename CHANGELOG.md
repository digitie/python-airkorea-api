# Changelog

## 2026-12-02 — 형식 변경 감지

타입 메서드가 응답마다 endpoint별 "모델 필드 → 원천 alias" 표로 형식 변경을 검사한다. 원천이
보내던 필드가 모든 행에서 키째로 사라지면 조용히 `None`을 채우지 않고 `AirKoreaSchemaDriftError`
(`AirKoreaParseError` 하위)를 낸다. 값이 빈 것·희소 필드·새 키 추가는 실패가 아니다.
`AirKoreaClient(schema_drift="warn")`으로 경고(`AirKoreaSchemaDriftWarning`)만 받을 수 있다(기본 raise).
정상 resultCode인데 `body`가 없거나 `items` 없이 `totalCount>0`이면 빈 목록 대신 `AirKoreaParseError`.
2026-12-02 실제 응답 표본(8개 endpoint)을 `tests/data/`에 남겼다. 표본이 없는 13개 endpoint는
`verified=False`(미검증)로 표시해 필드가 사라져도 경고만 낸다. 표본을 얻으면 검증으로 올린다
(`src/airkorea/_schema.py` 머리말). `getMinuDustFrcstDspth`의 오존철 필드(`actionKnack`·`informCause`·
`informGrade`)도 겨울 표본뿐이라 미검증이다. 형식 변경은 매번 `logging.getLogger("airkorea")` WARNING으로도
남는다(값 없음).

**동작 변경:** envelope 검사(`body` 없음, `items` 없이 `totalCount>0` → `AirKoreaParseError`)는 raw
`call()`/`iter_pages()`에도 적용된다. 전에는 빈 페이지를 돌려줬다.

**호환성 깨짐:** `unhealthy_stations()`가 `list[AirQualityMeasurement]` 대신 새 모델
`list[UnhealthyStation]`(`station_name`, `addr`, `raw`)을 반환한다. 이 endpoint는 원천이 측정소 이름과
주소만 보내므로 이전 반환값의 측정값·등급 필드는 늘 `None`이었다. 측정값이 필요하면
`station_measurements(station_name)`으로 따로 조회한다. `stationName`이 빈 행은 목록 전체를 실패시키지 않고 경고와 함께
건너뛴다.

## 2026-10-23 — 원문 재해석 API 공개

기존 파서를 `parse_measurement`로 공개하고 HTTP client도 같은 함수를 사용한다.
DTO·raw·코드·시각·기존 오류 의미를 유지하며 네트워크 호출은 추가하지 않는다.
[단일 행/장소 계약과 신뢰 경계](docs/raw-replay.md)를 명시하고 오프라인 회귀를 추가했다.


## [Unreleased]

- Python 기준을 3.12로 올렸다(`requires-python >=3.12`). 쓰는 앱이 모두 3.12다. CI도 3.12 하나로 돌린다. 공개 API와 해석 결과는 그대로다.

### Changed
- AirKoreaClient를 async 전용으로 통합하고 모든 네트워크 조회·debug 호출과 페이지 순회를 비동기로 제공한다.
- aio()/aio_from_env()/AsyncAirKoreaClient 및 동기 close()/with를 제거한다. aclose()/async with로 이전한다.
- 공통 AsyncTokenBucket으로 서비스·재시도·redirect별 TPS와 공유 quota를 제어한다.

## Unreleased

- `AirKoreaClient.call()` raw endpoint 호출과 `iter_pages()` 페이지 순회를 추가했습니다.
- `AirKoreaPage`, `AirKoreaCallContext`로 원본 item, page metadata, sanitized request context를 보존합니다.
- `sanitize_request_params()`, `make_cache_key()` 등 인증키 제거 metadata helper를 공개했습니다.
- PEP 561 `py.typed` marker가 배포 산출물에 포함되도록 package-data 설정을 명시했습니다.

## 0.4.0

- 응답 모델을 dataclass에서 Pydantic v2 `BaseModel` 기반으로 전환했습니다.
- 모든 응답 모델이 `model_dump()`, `model_dump_json()`, `model_validate()`를 지원합니다.
- 모델 불변성은 Pydantic `ConfigDict(frozen=True)`로 유지합니다.
- CLI JSON 직렬화가 Pydantic 모델을 인식하도록 보강했습니다.
- `pydantic>=2.7` 런타임 의존성을 추가했습니다.

## 0.3.0

- 외부 프로그램 연동을 위해 `DataTerm`, `InformCode`, `Pollutant`, `SidoName`, `StatsDataGubun`, `StatsSearchCondition`, `AirQualityGrade` enum을 추가했습니다.
- `LatLon`, `TmPoint`, `coerce_latlon`, `coerce_tm_point`, `resolve_airkorea_tm`으로 좌표 입력을 표준화했습니다.
- `nearby_stations()`와 `measurement_near()`가 좌표 값 객체, tuple, mapping 입력을 받을 수 있게 했습니다.
- 응답 모델에 `khai_grade_enum`, `item_code_enum`, `inform_code_enum`, `coordinates` property를 추가했습니다.
- 외부 라이브러리 사용 지침 문서 `docs/library-surface.md`를 추가했습니다.

## 0.2.0

- AirKorea 계열 OpenAPI 11개 서비스군 전체 목록을 `SUPPORTED_ENDPOINTS`로 문서화했습니다.
- 대기오염통계, 오존황사 발생정보, 미세먼지 경보, 사용자 지원, 고농도 PM2.5 예보, CAI, 국가배경농도 합성데이터, 영문 측정정보, 영문 측정소정보 API를 추가했습니다.
- 신규 모델 `AirQualityStat`, `AdvisoryOccurrence`, `DustAlarm`, `TrafficStat`, `HighPm25Forecast`, `CaiMeasurement`, `BackgroundConcentration`, `EnglishAirQualityMeasurement`, `EnglishStation`을 추가했습니다.
- `ServiceKey`처럼 서비스별 인증키 파라미터명이 다른 경우를 HTTP helper에서 지원합니다.
- 누락 방지 테스트와 반복 실수 방지 문서를 강화했습니다.

## 0.1.0

- 초기 패키지 구조를 작성했습니다.
- AirKorea 대기오염정보 API와 측정소정보 API의 핵심 메서드를 구현했습니다.
- HTTP/result-code 예외 매핑을 추가했습니다.
- WGS84와 AirKorea TM 좌표 변환 helper를 추가했습니다.
- README, API 명세, 테스트 원칙, 반복 실수 방지 문서를 작성했습니다.

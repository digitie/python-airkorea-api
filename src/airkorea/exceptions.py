"""airkorea 예외 계층."""

from __future__ import annotations


class AirKoreaError(Exception):
    """모든 airkorea 오류의 기본 예외."""


class AirKoreaAuthError(AirKoreaError):
    """인증이 실패했거나 서비스키가 없거나 올바르지 않습니다."""


class AirKoreaRequestError(AirKoreaError):
    """요청 파라미터가 올바르지 않거나 API가 요청을 거절했습니다."""


class AirKoreaNoDataError(AirKoreaError):
    """API가 데이터 없음 결과 코드(resultCode=03)를 반환했습니다.

    요청 자체는 유효하며 단순히 일치하는 결과가 없다는 뜻이므로
    `AirKoreaRequestError`(잘못된 요청)의 하위 클래스가 아닙니다.
    일부 엔드포인트/상황은 동일한 '결과 없음'을 예외 대신 빈 list로
    반환하므로, 호출부는 두 경우를 모두 처리해야 합니다.
    """


class AirKoreaRateLimitError(AirKoreaRequestError):
    """쿼터 또는 호출 제한 때문에 API가 요청을 거절했습니다."""


class AirKoreaNetworkError(AirKoreaError):
    """AirKorea 호출 중 네트워크 오류가 발생했습니다."""


class AirKoreaServerError(AirKoreaError):
    """AirKorea가 서버 측 또는 일시적 실패를 반환했습니다."""


class AirKoreaParseError(AirKoreaError):
    """AirKorea 응답을 기대한 구조로 파싱할 수 없습니다."""


class AirKoreaSchemaDriftError(AirKoreaParseError):
    """원천이 보내던 필드가 응답의 모든 행에서 통째로 사라졌습니다(형식 변경).

    값이 빈 것(``""``/null)은 정상 결측이고, 키 자체가 한 행에도 없을 때만
    형식 변경으로 본다. 메시지·속성에는 키 이름만 담고 값은 담지 않는다.
    """

    def __init__(
        self,
        endpoint: str,
        missing_fields: tuple[tuple[str, tuple[str, ...]], ...],
        unexpected_keys: tuple[str, ...] = (),
        *,
        unverified_fields: tuple[str, ...] = (),
    ) -> None:
        self.endpoint = endpoint
        self.missing_fields = missing_fields
        self.unexpected_keys = unexpected_keys
        #: live 표본으로 확인하지 못한 필드(표가 틀렸을 수 있음). 이것만 사라지면 경고다.
        self.unverified_fields = unverified_fields
        missing = ", ".join(
            f"{field}({'|'.join(aliases)})" + ("[미검증]" if field in unverified_fields else "")
            for field, aliases in missing_fields
        )
        message = f"AirKorea {endpoint} 응답 형식 변경 의심: 모든 행에 키 없음 — {missing}"
        if unexpected_keys:
            message += f"; 처음 보는 키: {', '.join(unexpected_keys)}"
        super().__init__(message)


class AirKoreaSchemaDriftWarning(UserWarning):
    """``schema_drift="warn"``일 때 형식 변경을 예외 대신 경고로 알립니다."""

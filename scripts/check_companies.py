"""대상 회사 8곳이 DART에서 제대로 조회되는지 확인한다.

종목코드로 고유번호를 찾고, 2025년 사업보고서의 연결 기준 매출액·영업이익·당기순이익을 출력한다.
실행: python scripts/check_companies.py
"""

from dart_qa.companies import TARGETS
from dart_qa.dart import DartClient

YEAR = 2025
ACCOUNTS = ["매출액", "영업이익", "당기순이익"]


def to_eok(won: int | None) -> str:
    """원 → 억 원"""
    return "-" if won is None else f"{won / 100_000_000:,.0f}억"


def main() -> None:
    with DartClient() as dart:
        for t in TARGETS:
            found = dart.find_company(t.stock_code)
            if len(found) != 1:
                print(f"[확인 필요] {t.name}: 종목코드 {t.stock_code}로 찾은 회사 {len(found)}곳")
                continue
            company = found[0]
            rows = [r for r in dart.key_accounts(company.corp_code, YEAR) if r["basis"] == "연결"]
            values = []
            for account in ACCOUNTS:
                # '당기순이익(손실)'처럼 이름 뒤에 말이 붙기도 해서 앞부분으로 찾는다.
                row = next((r for r in rows if (r["account"] or "").startswith(account)), None)
                values.append(f"{account} {to_eok(row['current']) if row else '없음'}")
            name_note = "" if company.name == t.name else f" (DART 이름: {company.name})"
            print(f"{t.name}{name_note} [{company.corp_code}, {t.industry}] " + " · ".join(values))


if __name__ == "__main__":
    main()

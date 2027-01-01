"""Claude API 호출이 사용자가 직접 고쳐야 하는 이유(인증, 크레딧, 지출 한도)로 실패했을 때 보여 줄 안내문.

scripts/ask.py와 scripts/chat.py가 같이 쓴다.
"""

from __future__ import annotations

import anthropic


def explain(error: BaseException) -> str | None:
    """사용자가 고쳐야 하는 오류면 안내문을, 그 밖의 오류면 None을 돌려준다."""
    text = str(error)
    if isinstance(error, TypeError) and "authentication method" in text:  # 인증 정보가 하나도 없을 때 SDK가 낸다
        return "Claude API 인증 정보가 없습니다. `ant auth login`으로 로그인하거나 .env에 ANTHROPIC_API_KEY를 넣어 주세요."
    if isinstance(error, anthropic.CredentialsError):
        return "ant 로그인 정보를 읽지 못했습니다. `ant auth login`을 다시 실행해 주세요."
    if isinstance(error, anthropic.AuthenticationError):
        return "Claude API 인증 정보가 잘못됐습니다. 로그인이나 API 키를 확인해 주세요."
    if isinstance(error, anthropic.PaymentRequiredError):
        return "Claude API 크레딧이 없습니다. Claude Console의 Billing에서 충전해 주세요."
    if isinstance(error, anthropic.BadRequestError) and "usage limits" in text:  # Console에서 직접 정한 월 지출 한도
        return (
            "설정한 월 지출 한도에 도달했습니다. 오류가 풀리는 시각은 아래 메시지에 있습니다.\n"
            "더 쓰려면 Claude Console의 Spend limits에서 한도를 올려 주세요.\n" + text
        )
    if isinstance(error, anthropic.BadRequestError) and "credit balance" in text:
        return "Claude API 크레딧이 부족합니다. Claude Console의 Billing에서 충전해 주세요."
    return None

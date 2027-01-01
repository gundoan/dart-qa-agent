import anthropic
import httpx

from dart_qa.api_errors import explain


def bad_request(message):
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    return anthropic.BadRequestError(message, response=httpx.Response(400, request=request), body=None)


def test_problems_the_user_must_fix_get_a_guide():
    assert "ant auth login" in explain(TypeError('Could not resolve authentication method. Expected either api_key or auth_token to be set.'))
    assert "지출 한도" in explain(bad_request("You have reached your specified API usage limits."))
    assert "크레딧" in explain(bad_request("Your credit balance is too low to access the Anthropic API."))


def test_other_errors_are_left_to_the_caller():
    assert explain(bad_request("messages.1.content: Field required")) is None
    assert explain(TypeError("unexpected keyword argument")) is None
    assert explain(RuntimeError("연결이 끊겼다")) is None

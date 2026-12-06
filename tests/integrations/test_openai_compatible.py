import responses
import pytest

from app.integrations.ai.openai_compatible import OpenAICompatibleAIClient
from app.integrations.ai.ninerouter import NineRouterAI


def test_deprecated_ai_name_remains_compatible():
    assert NineRouterAI is OpenAICompatibleAIClient


@responses.activate
def test_new_chat_policy_makes_one_attempt_without_fallback():
    client = OpenAICompatibleAIClient(
        "key", "primary", "image", base_url="https://ai.test/v1", fallback_text_model="fallback"
    )
    responses.add(responses.POST, "https://ai.test/v1/chat/completions", json={"error": "rate limited"}, status=429)
    with pytest.raises(Exception):
        client.chat([{"role": "user", "content": "hello"}])
    assert len(responses.calls) == 1
    assert b'"model": "primary"' in responses.calls[0].request.body


@responses.activate
def test_chat_returns_tool_calls_without_requiring_text():
    client = OpenAICompatibleAIClient("key", "model", "image", base_url="https://ai.test/v1")
    responses.add(responses.POST, "https://ai.test/v1/chat/completions", json={"choices": [{"message": {"content": None, "tool_calls": [{"id": "1"}]}}]}, status=200)
    assert client.chat([{"role": "user", "content": "hello"}], tools=[])["tool_calls"][0]["id"] == "1"


@responses.activate
def test_chat_includes_json_response_format_when_requested():
    client = OpenAICompatibleAIClient("key", "model", "image", base_url="https://ai.test/v1")
    responses.add(
        responses.POST,
        "https://ai.test/v1/chat/completions",
        json={"choices": [{"message": {"content": "{}"}}]},
        status=200,
    )

    client.chat(
        [{"role": "user", "content": "hello"}],
        tools=[],
        response_format={"type": "json_object"},
    )

    assert b'"response_format": {"type": "json_object"}' in responses.calls[0].request.body


@responses.activate
def test_chat_with_meta_retains_finish_reason_usage_and_model():
    client = OpenAICompatibleAIClient("key", "requested", "image", base_url="https://ai.test/v1")
    responses.add(
        responses.POST,
        "https://ai.test/v1/chat/completions",
        json={"model": "actual", "usage": {"completion_tokens": 7}, "choices": [
            {"finish_reason": "length", "message": {"content": "Partial story"}}
        ]},
        status=200,
    )
    outcome = client.chat_with_meta([{"role": "user", "content": "Tell a story"}])
    assert (outcome.content, outcome.model, outcome.finish_reason) == ("Partial story", "actual", "length")
    assert outcome.usage == {"completion_tokens": 7}


@responses.activate
def test_chat_with_meta_applies_optional_output_budget():
    client = OpenAICompatibleAIClient(api_key="test", text_model="custom-model", image_model="image", base_url="http://test/v1")
    responses.add(responses.POST, "http://test/v1/chat/completions", json={
        "choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}],
    })
    client.chat_with_meta([{"role": "user", "content": "short"}], max_output_tokens=80)
    import json
    assert json.loads(responses.calls[0].request.body)["max_tokens"] == 80


@responses.activate
def test_chat_with_meta_retains_usage_when_response_is_empty():
    from app.integrations.ai.openai_compatible import AIEmptyResponseError
    import pytest
    client = OpenAICompatibleAIClient(api_key="test", text_model="deepseek-flash", image_model="image", base_url="http://test/v1")
    responses.add(responses.POST, "http://test/v1/chat/completions", json={
        "model": "deepseek-flash", "choices": [{"message": {"content": ""}, "finish_reason": "length"}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 2048},
    })
    with pytest.raises(AIEmptyResponseError) as caught:
        client.chat_with_meta([{"role": "user", "content": "JSON"}], thinking={"type": "disabled"})
    assert caught.value.usage["completion_tokens"] == 2048
    import json
    assert json.loads(responses.calls[0].request.body)["thinking"] == {"type": "disabled"}

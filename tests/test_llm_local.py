"""The format rules of the local model. No model is loaded."""

import pytest

from scoped_analyst.agent import make_llm
from scoped_analyst.llm_local import parse_reply, to_chat_messages

CALL = '<tool_call>\n{"name": "run_sql", "arguments": {"sql": "SELECT 1", "purpose": "p"}}\n</tool_call>'


def test_a_tool_call_is_read():
    reply = parse_reply(CALL, cut=False)
    assert reply.stop_reason == "tool_use"
    assert reply.tool_calls[0].input == {"sql": "SELECT 1", "purpose": "p"}
    assert reply.content["tool_calls"][0]["function"]["name"] == "run_sql"


def test_text_without_a_call_is_the_answer():
    reply = parse_reply("You spent 5 EUR.", cut=False)
    assert reply.stop_reason == "end_turn" and reply.text == "You spent 5 EUR."


@pytest.mark.parametrize("body", [
    "not json", '{"name": "run_sql"}', '{"name": "drop", "arguments": {}}', "[1]",
])
def test_a_bad_call_gets_an_empty_input(body):
    reply = parse_reply(f"<tool_call>{body}</tool_call>", cut=False)
    assert reply.stop_reason == "tool_use" and reply.tool_calls[0].input == {}


def test_a_cut_reply_runs_no_tool():
    reply = parse_reply(CALL, cut=True)
    assert reply.stop_reason == "max_tokens" and reply.tool_calls == ()


def test_history_for_the_chat_template():
    history = [
        {"role": "user", "content": "Q"},
        {"role": "assistant", "content": parse_reply(CALL, cut=False).content},
        {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "a", "content": "BAD", "is_error": True},
        ]},
    ]
    chat = to_chat_messages("S", history)
    assert [m["role"] for m in chat] == ["system", "user", "assistant", "tool"]
    assert chat[2]["tool_calls"] and chat[3]["content"] == "Error: BAD"


def test_unknown_backend():
    with pytest.raises(ValueError, match="LLM_BACKEND"):
        make_llm({"LLM_BACKEND": "other"})

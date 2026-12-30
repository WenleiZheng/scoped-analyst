"""The agent with a scripted model. No API key is needed."""

from datetime import date
from types import SimpleNamespace

import pytest

from conftest import token_for
from scoped_analyst.agent import AnalystAgent, AnthropicLLM, Reply, ToolCall


class ScriptedLLM:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []

    def complete(self, system, messages, tools):
        self.requests.append((system, [dict(m) for m in messages], tools))
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]


def use(sql: str, call_id: str = "call_1") -> Reply:
    return Reply("tool_use", tool_calls=(ToolCall(call_id, {"sql": sql, "purpose": "test"}),),
                 content=[{"type": "tool_use", "id": call_id}])


def done(text: str) -> Reply:
    return Reply("end_turn", text=text)


def ask(gateway, llm, member_id=102, **options):
    agent = AnalystAgent(gateway, llm, today=date(2026, 12, 30), **options)
    return agent.ask(token_for(member_id), "How much did I spend?")


def test_agent_recovers_from_an_error(gateway):
    llm = ScriptedLLM(
        use("SELECT counterparty_iban FROM transactions", "a"),
        use("SELECT count(*) FROM transactions", "b"),
        done("You have some transactions."),
    )
    answer = ask(gateway, llm)
    assert answer.text == "You have some transactions."
    assert answer.queries[0].error.startswith("PERMISSION_DENIED")
    assert answer.queries[1].result.rows[0][0] > 0
    last_messages = llm.requests[-1][1]
    first_result, second_result = last_messages[2]["content"][0], last_messages[4]["content"][0]
    assert first_result["is_error"] is True and first_result["tool_use_id"] == "a"
    assert "is_error" not in second_result


def test_all_results_go_in_one_message(gateway):
    two = Reply("tool_use", content=[], tool_calls=(
        ToolCall("a", {"sql": "SELECT count(*) FROM transactions", "purpose": "one"}),
        ToolCall("b", {"sql": "SELECT count(*) FROM members", "purpose": "two"}),
    ))
    llm = ScriptedLLM(two, done("ok"))
    ask(gateway, llm)
    assert [r["tool_use_id"] for r in llm.requests[-1][1][-1]["content"]] == ["a", "b"]


def test_employee_prompt_has_no_hidden_names(gateway):
    llm = ScriptedLLM(done("ok"))
    ask(gateway, llm)
    system = llm.requests[0][0]
    assert "Today is 2026-12-30." in system
    assert "counterparty_iban" not in system and "bank_accounts" not in system


def test_step_limit_stops_a_tool_loop(gateway):
    llm = ScriptedLLM(use("SELECT count(*) FROM transactions"))
    answer = ask(gateway, llm, max_steps=3)
    assert len(llm.requests) == 3 and len(answer.queries) == 3
    assert "3 steps" in answer.text


def test_a_cut_reply_runs_no_tool(gateway):
    cut = Reply("max_tokens", tool_calls=(ToolCall("a", {"sql": "SELECT 1"}),))
    answer = ask(gateway, ScriptedLLM(cut))
    assert answer.queries == [] and "max_tokens" in answer.text


def test_refusal(gateway):
    assert ask(gateway, ScriptedLLM(Reply("refusal"))).text == "The model declined this request."


def test_bad_tool_input(gateway):
    bad = Reply("tool_use", content=[], tool_calls=(ToolCall("a", {"sql": 7}),))
    answer = ask(gateway, ScriptedLLM(bad, done("ok")))
    assert answer.queries[0].error.startswith("INVALID_QUERY")


@pytest.mark.parametrize("member_id, note", [
    (101, None),
    (103, "Based only on the records of your team."),
    (102, "Based only on your own records."),
])
def test_the_code_states_the_limit_of_the_data(gateway, member_id, note):
    answer = ask(gateway, ScriptedLLM(done("The revenue was 5 EUR.")), member_id)
    assert answer.note == note and answer.text == "The revenue was 5 EUR."


class FakeClient:
    """Stands in for the SDK client and records the request."""

    def __init__(self):
        self.request = None
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **request):
        self.request = request
        call = SimpleNamespace(type="tool_use", id="t1", input={"sql": "SELECT 1", "purpose": "p"})
        return SimpleNamespace(stop_reason="tool_use", content=[call])


@pytest.mark.parametrize("model, fallback", [("claude-opus-5-6", True), ("claude-haiku-5-5", False)])
def test_the_api_wrapper_reads_a_tool_call(model, fallback):
    client = FakeClient()
    reply = AnthropicLLM(model, client=client).complete("s", [], [])
    assert reply.tool_calls == (ToolCall("t1", {"sql": "SELECT 1", "purpose": "p"}),)
    assert client.request["model"] == model
    assert ("fallbacks" in client.request) == fallback

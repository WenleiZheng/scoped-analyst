"""Run the agent with an open model on Apple silicon (MLX). No API key is needed."""

import json
import re

from .agent import Reply, ToolCall

DEFAULT_LOCAL_MODEL = "mlx-community/Qwen2.5-7B-Instruct-4bit"
MAX_TOKENS = 1024
TOOL_CALL = re.compile(r"<tool_call>(.*?)</tool_call>", re.DOTALL)


def to_chat_messages(system: str, messages: list[dict]) -> list[dict]:
    """Turn the agent history into the format of a chat template."""
    chat = [{"role": "system", "content": system}]
    for message in messages:
        content = message["content"]
        if message["role"] == "assistant":
            chat.append({"role": "assistant", **content})
        elif isinstance(content, str):
            chat.append({"role": "user", "content": content})
        else:
            for result in content:
                prefix = "Error: " if result.get("is_error") else ""
                chat.append({"role": "tool", "content": prefix + result["content"]})
    return chat


def parse_reply(text: str, cut: bool, call_prefix: str = "call") -> Reply:
    """Read the tool calls from the model text.

    A call that is not valid JSON keeps an empty input. The agent then returns an
    error to the model, and the model can try again.
    """
    calls, history = [], []
    for index, match in enumerate(TOOL_CALL.finditer(text)):
        try:
            data = json.loads(match.group(1).strip())
            name, arguments = data["name"], data["arguments"]
            if name != "run_sql" or not isinstance(arguments, dict):
                arguments = {}
        except (json.JSONDecodeError, KeyError, TypeError):
            arguments = {}
        calls.append(ToolCall(f"{call_prefix}_{index}", arguments))
        history.append(
            {"type": "function", "function": {"name": "run_sql", "arguments": arguments}}
        )
    answer = TOOL_CALL.sub("", text).strip()
    if cut:
        return Reply("max_tokens", text=answer)
    if not calls:
        return Reply("end_turn", text=answer)
    return Reply(
        "tool_use",
        text=answer,
        tool_calls=tuple(calls),
        content={"content": answer, "tool_calls": history},
    )


class LocalLLM:
    """Greedy decoding, so the same prompt gives the same answer."""

    def __init__(self, model: str | None = None):
        try:
            from mlx_lm import load
        except ImportError as error:
            raise RuntimeError('Install the local model support: pip install -e ".[local]"') from error
        self.model = model or DEFAULT_LOCAL_MODEL
        self._model, self._tokenizer = load(self.model)
        self._requests = 0

    def complete(self, system: str, messages: list[dict], tools: list[dict]) -> Reply:
        from mlx_lm import stream_generate

        functions = [
            {
                "type": "function",
                "function": {
                    "name": tool["name"],
                    "description": tool["description"],
                    "parameters": tool["input_schema"],
                },
            }
            for tool in tools
        ]
        prompt = self._tokenizer.apply_chat_template(
            to_chat_messages(system, messages), tools=functions, add_generation_prompt=True
        )
        text, finish = "", None
        for piece in stream_generate(self._model, self._tokenizer, prompt, max_tokens=MAX_TOKENS):
            text += piece.text
            finish = piece.finish_reason
        self._requests += 1
        return parse_reply(text, cut=finish == "length", call_prefix=f"call_{self._requests}")

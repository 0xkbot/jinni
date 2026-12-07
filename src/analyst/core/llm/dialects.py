import json
from collections.abc import AsyncIterator

import json_repair

from analyst.core.llm.contract import (
    FINISH_LENGTH,
    ROLE_ASSISTANT,
    ROLE_HISTORY,
    ROLE_SYSTEM,
    ROLE_TOOL,
    ROLE_USER,
)
from analyst.core.llm.prompt import render_history_summary, render_json_output_protocol
from analyst.core.settings import (
    DIALECT_DEEPSEEK,
    DIALECT_GENERIC,
    DIALECT_GLM,
    DIALECT_OPENAI,
    DIALECT_QWEN,
    REASONING_EFFORT_OFF,
)

_REASONING_OFF_PARAMETERS: dict[str, dict[str, object]] = {
    DIALECT_OPENAI: {},
    DIALECT_DEEPSEEK: {"reasoning_effort": "none"},
    DIALECT_QWEN: {"enable_thinking": False},
    DIALECT_GLM: {"thinking": {"type": "disabled"}},
    DIALECT_GENERIC: {},
}
_USAGE_CACHED_INPUT_PATHS: dict[str, tuple[str, ...]] = {
    DIALECT_OPENAI: ("prompt_tokens_details", "cached_tokens"),
    DIALECT_DEEPSEEK: ("prompt_cache_hit_tokens",),
    DIALECT_QWEN: ("prompt_tokens_details", "cached_tokens"),
    DIALECT_GLM: ("prompt_tokens_details", "cached_tokens"),
    DIALECT_GENERIC: ("prompt_tokens_details", "cached_tokens"),
}
_REASONING_CONTENT_KEYS: dict[str, str | None] = {
    DIALECT_OPENAI: None,
    DIALECT_DEEPSEEK: "reasoning_content",
    DIALECT_QWEN: "reasoning_content",
    DIALECT_GLM: "reasoning_content",
    DIALECT_GENERIC: None,
}
_REASONING_PRESERVE_PARAMETERS: dict[str, dict[str, object]] = {
    DIALECT_OPENAI: {},
    DIALECT_DEEPSEEK: {},
    DIALECT_QWEN: {"preserve_thinking": True},
    DIALECT_GLM: {"thinking": {"type": "enabled", "clear_thinking": False}},
    DIALECT_GENERIC: {},
}
CONTEXT_EXCEEDED_ERROR_CODE = "context_length_exceeded"

_TRUNCATED_ARGUMENTS_REASON = (
    "the reply was cut off at the output limit (finish_reason length); its tool calls were not executed"
)


def build_chat_body(turns: list[dict], tools: list[dict[str, object]],
                    settings: dict[str, object]) -> dict[str, object]:
    reasoning_key = _REASONING_CONTENT_KEYS[settings["dialect"]]
    body: dict[str, object] = {
        "model": settings["model_name"],
        "messages": [_build_wire_message(turn, reasoning_key) for turn in turns],
        **_build_stream_parameters(settings),
        **_build_reasoning_parameters(settings, _REASONING_PRESERVE_PARAMETERS[settings["dialect"]]),
    }
    if tools:
        body["tools"] = [{"type": "function", "function": entry} for entry in tools]
    return body


def build_json_body(system_prompt: str, user_content: str, json_schema: dict[str, object],
                    settings: dict[str, object]) -> dict[str, object]:
    return {
        "model": settings["model_name"],
        "messages": [
            {"role": ROLE_SYSTEM, "content": system_prompt},
            {"role": ROLE_USER, "content": user_content + "\n\n" + render_json_output_protocol(json_schema)},
        ],
        "response_format": {"type": "json_object"},
        **_build_stream_parameters(settings),
        **_build_reasoning_parameters(settings, {}),
    }


def _build_stream_parameters(settings: dict[str, object]) -> dict[str, object]:
    return {"stream": True, "stream_options": {"include_usage": True}} if settings["stream"] else {}


def _build_reasoning_parameters(settings: dict[str, object],
                                preserve_fields: dict[str, object]) -> dict[str, object]:
    if settings["reasoning_effort"] == REASONING_EFFORT_OFF:
        parameters: dict[str, object] = {}
        dialect_fields = _REASONING_OFF_PARAMETERS[settings["dialect"]]
    else:
        parameters = {"reasoning_effort": settings["reasoning_effort"]}
        dialect_fields = preserve_fields
    # 方言字段多数不在 SDK create() 的签名里，直接作关键字参数会抛 TypeError；extra_body 把它们并入请求体顶层。
    if dialect_fields:
        parameters["extra_body"] = dialect_fields
    return parameters


def _build_wire_message(turn: dict, reasoning_key: str | None) -> dict[str, object]:  # TranscriptMessage
    role = turn["role"]
    if role == ROLE_TOOL:
        return {"role": ROLE_TOOL, "content": turn["content"], "tool_call_id": turn["provider_call_id"]}
    if role == ROLE_HISTORY:
        return {"role": ROLE_USER, "content": render_history_summary(turn)}
    message: dict[str, object] = {"role": role, "content": turn["content"]}
    if role != ROLE_ASSISTANT:
        return message
    if reasoning_key is not None and "reasoning" in turn:
        message[reasoning_key] = turn["reasoning"]
    wire_calls = [(call, json.dumps(call["raw_input"], ensure_ascii=False)) for call in turn["tool_calls"]]
    wire_calls += [(call, call["arguments"]) for call in turn["malformed_tool_calls"]]
    if wire_calls:
        message["tool_calls"] = [
            {"id": call["provider_call_id"], "type": "function",
             "function": {"name": call["tool_name"], "arguments": arguments}}
            for call, arguments in wire_calls
        ]
    return message


async def collect_stream_response(chunks: AsyncIterator[dict], settings: dict[str, object]) -> dict:
    # Collect the wire response first; both transports share build_completion and its tool/usage handling.
    reasoning_key = _REASONING_CONTENT_KEYS[settings["dialect"]]
    content_parts: list[str] = []
    reasoning_parts: list[str] = []
    calls: dict[int, dict] = {}
    choice: dict = {"message": {}}
    response: dict = {"choices": [choice]}
    async for chunk in chunks:
        # Usage may accompany a choice or arrive in a separate chunk with choices=[].
        if chunk.get("usage") is not None:
            response["usage"] = chunk["usage"]
        for item in chunk["choices"]:
            if item.get("finish_reason") is not None:
                choice["finish_reason"] = item["finish_reason"]
            delta = item["delta"]
            if delta.get("content") is not None:
                content_parts.append(delta["content"])
            if reasoning_key is not None and delta.get(reasoning_key) is not None:
                reasoning_parts.append(delta[reasoning_key])
            for part in delta.get("tool_calls") or []:
                call = calls.setdefault(part["index"], {"function": {"name": [], "arguments": []}})
                if part.get("id") is not None:
                    call["id"] = part["id"]
                function = part.get("function") or {}
                for field in ("name", "arguments"):
                    if function.get(field) is not None:
                        call["function"][field].append(function[field])
    message = choice["message"]
    message["content"] = "".join(content_parts)
    if reasoning_key is not None:
        message[reasoning_key] = "".join(reasoning_parts)
    message["tool_calls"] = [
        {**calls[index], "function": {field: "".join(parts) for field, parts in calls[index]["function"].items()}}
        for index in sorted(calls)
    ]
    return response


def _build_tool_calls(raw_calls: list[dict], finish: str) -> tuple[list[dict], list[dict]]:
    tool_calls: list[dict] = []  # ToolCall
    malformed_tool_calls: list[dict] = []  # MalformedToolCall
    for call in raw_calls:
        # 请求只声明 function 工具，type 判别出的 custom 调用不会出现。
        identity = {"provider_call_id": call["id"], "tool_name": call["function"]["name"]}
        arguments = call["function"]["arguments"]
        if finish == FINISH_LENGTH:
            malformed_tool_calls.append({**identity, "arguments": arguments, "reason": _TRUNCATED_ARGUMENTS_REASON})
            continue
        load_error = ""
        try:
            raw_input = json.loads(arguments)
        except json.JSONDecodeError as exception:
            # json_repair.loads swallows the strict parser's message, so json.loads runs first to keep it.
            load_error = f"{exception}; "
            raw_input = json_repair.loads(arguments)
        # 模型写的参数可以是任意 JSON 值；只有对象能作为工具参数收下。
        if isinstance(raw_input, dict):
            tool_calls.append({**identity, "raw_input": raw_input})
        else:
            malformed_tool_calls.append({**identity, "arguments": arguments,
                                         "reason": f"{load_error}the arguments did not parse as a JSON object; rewrite them per the tool schema"})
    return tool_calls, malformed_tool_calls


def build_completion(response: dict, llm_call_number: int, attempt: int, duration_ms: int,
                     settings: dict[str, object]) -> dict[str, object]:  # Completion
    message = response["choices"][0]["message"]
    finish = response["choices"][0]["finish_reason"]
    content = message.get("content")
    usage = response["usage"]
    tool_calls, malformed_tool_calls = _build_tool_calls(message.get("tool_calls") or [], finish)

    cached_path = _USAGE_CACHED_INPUT_PATHS[settings["dialect"]]
    cached_input_tokens = usage
    for name in cached_path:
        if cached_input_tokens is None:
            break
        cached_input_tokens = cached_input_tokens.get(name)
    input_tokens, output_tokens = usage["prompt_tokens"], usage["completion_tokens"]
    # provider 没报缓存命中数时没有缓存信息，输入全部按未命中计价，用量里不写这个计数。
    priced_cached_tokens = 0 if cached_input_tokens is None else cached_input_tokens

    total = ((input_tokens - priced_cached_tokens) * settings["price_input_milli_per_million_tokens"]
             + priced_cached_tokens * settings["price_cached_input_milli_per_million_tokens"]
             + output_tokens * settings["price_output_milli_per_million_tokens"])
    cost_milli = -(-total // 1_000_000)
    reasoning_key = _REASONING_CONTENT_KEYS[settings["dialect"]]
    reasoning = message.get(reasoning_key) if reasoning_key is not None else None
    completion = {
        "text": content or "",
        # 推理原文只供审计；缺席或为空时不记，也不因此判响应违约。
        **({"reasoning": reasoning} if reasoning else {}),
        "tool_calls": tool_calls,
        "malformed_tool_calls": malformed_tool_calls,
        "usage": {"input_tokens": input_tokens, "output_tokens": output_tokens,
                  **({"cached_input_tokens": cached_input_tokens} if cached_input_tokens is not None else {})},
        "finish": finish,
        "llm_call": {"llm_call_number": llm_call_number, "model": settings["model_name"],
                     "input_tokens": input_tokens, "output_tokens": output_tokens, "cost_milli": cost_milli,
                     "duration_ms": duration_ms, "attempt": attempt},
    }
    return completion

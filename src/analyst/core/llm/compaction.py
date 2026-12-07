from itertools import pairwise

from analyst.core.contract import ISSUE_KIND_ERROR, ISSUE_KIND_WARN
from analyst.core.llm.client import LlmClient
from analyst.core.llm.contract import (
    CALL_STATUS_COMPLETED,
    CALL_STATUS_CONTEXT_EXCEEDED,
    COMPACTION_STATUS_COMPLETED,
    COMPACTION_STATUS_CONTEXT_OVERFLOW,
    COMPACTION_STATUS_FAILED,
    ROLE_ASSISTANT,
    ROLE_HISTORY,
)
from analyst.core.llm.prompt import render_history_compaction_input, render_history_compaction_instructions
from analyst.core.llm.tool import Tool

_HISTORY_SUMMARY_SCHEMA = {
    "type": "object",
    "properties": {"cumulative_summary": {"type": "string"}},
    "required": ["cumulative_summary"],
    "additionalProperties": False,
}
# ladder stages of one main-line round, in the only order they may be entered
_STAGE_NONE, _STAGE_REGULAR_EVICTION, _STAGE_FULL_EVICTION = range(3)


class Compactor:
    def __init__(self, llm_client: LlmClient, settings: dict[str, object]) -> None:
        self.llm_client = llm_client
        self.settings = settings
        self._last_input_tokens: int | None = None

    async def complete_round(self, transcript_turns: list[dict], footer_turns: list[dict],
                             tools: tuple[Tool, ...]) -> dict[str, object]:  # Result
        stage = _STAGE_NONE
        if (self._last_input_tokens is not None and self._last_input_tokens * 100
                >= self.settings["eviction_trigger_percent"] * self.settings["working_context_tokens"]):
            await self._evict_history(transcript_turns, False)
            stage = _STAGE_REGULAR_EVICTION
        provider_tools = tuple({"name": tool.name, "description": tool.description, "parameters": tool.parameters}
                               for tool in tools)
        while True:
            result = await self.llm_client.complete_chat([*transcript_turns, *footer_turns],
                                                         provider_tools, ISSUE_KIND_ERROR)
            if result["status"] != CALL_STATUS_CONTEXT_EXCEEDED:
                break
            compacted = False
            while not compacted and stage < _STAGE_FULL_EVICTION:
                stage += 1
                compacted = await self._evict_history(transcript_turns, stage == _STAGE_FULL_EVICTION)
            if not compacted:
                return {"status": COMPACTION_STATUS_CONTEXT_OVERFLOW,
                        "detail": f"regular eviction and full-history eviction are both exhausted, and the provider still rejects this round's main request as exceeding the context: {result['detail']}"}
        if result["status"] != CALL_STATUS_COMPLETED:
            return {**result, "status": COMPACTION_STATUS_FAILED}
        completion = result["completion"]
        self._last_input_tokens = completion["usage"]["input_tokens"]
        return {"status": COMPACTION_STATUS_COMPLETED, "completion": completion}

    async def _evict_history(self, transcript_turns: list[dict], evict_all: bool) -> bool:
        assistant_indexes = [index for index, turn in enumerate(transcript_turns) if turn["role"] == ROLE_ASSISTANT]
        round_groups = list(pairwise([*assistant_indexes, len(transcript_turns)]))
        evicted_groups = round_groups if evict_all else round_groups[:max(1, len(round_groups) // 2)]
        prefix_end = round_groups[0][0] if round_groups else len(transcript_turns)
        stop = evicted_groups[-1][1] if evicted_groups else prefix_end
        if all(turn["role"] == ROLE_HISTORY for turn in transcript_turns[1:stop]):
            return False
        # input units: the prefix before the first evicted assistant (first user, old history, inserted users), then each round group
        units = [transcript_turns[1:prefix_end]] if prefix_end > 1 else []
        units += [transcript_turns[group_start:group_end] for group_start, group_end in evicted_groups]
        summary_turns: list[dict] = []
        position, batch_size = 0, len(units)
        while position < len(units):
            batch_turns = [turn for unit in units[position:position + batch_size] for turn in unit]
            result = await self.llm_client.complete_json(render_history_compaction_instructions(),
                                                         render_history_compaction_input([*summary_turns, *batch_turns]),
                                                         _HISTORY_SUMMARY_SCHEMA, ISSUE_KIND_WARN)
            if result["status"] == CALL_STATUS_CONTEXT_EXCEEDED and batch_size > 1:
                batch_size = 1 if position == 0 else batch_size // 2
                continue
            if result["status"] != CALL_STATUS_COMPLETED:
                return False
            summary_turns = [{"role": ROLE_HISTORY, **result["value"]}]
            position += batch_size
            batch_size = len(units) - position
        transcript_turns[1:stop] = summary_turns
        return True


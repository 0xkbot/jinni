import json
import os
import re
from collections.abc import Callable
from pathlib import Path

from analyst.core.contract import ROOT_TASK_ID, TASK_ID_PREFIX, AnalysisId, CallId, TaskId, build_id, read_id_number
from analyst.core.llm.contract import (
    LLM_LINE_KIND_JSON_REQUEST,
    LLM_LINE_KIND_REQUEST,
)
from analyst.core.runtime.contract import USER_MESSAGES_LINE_KIND
from analyst.core.store.content import (
    build_analysis_dir,
    build_task_llm_log_path,
    build_tools_log_path,
)
from analyst.web.contract import SERVICE_STATUS_OK, build_invalid_result, build_not_found_result

_LOG_CHUNK_TARGET_BYTES = 1048576
_SCAN_BLOCK_BYTES = 65536
_TASK_LOG_NAME_PATTERN = re.compile(r"task-([0-9a-f]+)\.[a-z]+\.jsonl")


def _find_line_end(descriptor: int, position: int, file_size: int) -> int | None:
    while position < file_size:
        block = os.pread(descriptor, min(_SCAN_BLOCK_BYTES, file_size - position), position)
        newline = block.find(b"\n")
        if newline >= 0:
            return position + newline + 1
        position += len(block)
    return None


def _find_line_start(descriptor: int, position: int) -> int:
    while position > 0:
        block_start = max(0, position - _SCAN_BLOCK_BYTES)
        newline = os.pread(descriptor, position - block_start, block_start).rfind(b"\n")
        if newline >= 0:
            return block_start + newline + 1
        position = block_start
    return 0


def _read_line(descriptor: int, start: int, end: int) -> dict:
    return json.loads(os.pread(descriptor, end - start, start))


def _check_line_start(descriptor: int, position: int, file_size: int, name: str) -> list[str]:
    if position > file_size:
        return [f"{name}={position} 超出本次日志大小 {file_size}。"]
    if position > 0 and os.pread(descriptor, 1, position - 1) != b"\n":
        return [f"{name}={position} 不在行首。"]
    return []


def _read_log(log_path: Path, read_records: Callable[[int, int], dict[str, object]]) -> dict[str, object]:  # Result
    try:
        descriptor = os.open(log_path, os.O_RDONLY)
    except FileNotFoundError:
        return build_not_found_result([f"日志 {log_path.name} 不存在。"])
    try:
        return read_records(descriptor, os.fstat(descriptor).st_size)
    finally:
        os.close(descriptor)


def _collect_forward(descriptor: int, file_size: int, cursor: int, limit: int) -> dict[str, object]:  # LogChunk Result
    messages = _check_line_start(descriptor, cursor, file_size, "cursor")
    if messages:
        return build_invalid_result(messages)
    items = []
    position = cursor
    while len(items) < limit and position - cursor < _LOG_CHUNK_TARGET_BYTES:
        end = _find_line_end(descriptor, position, file_size)
        if end is None:
            break
        items.append({"offset": position, "line": _read_line(descriptor, position, end)})
        position = end
    return {"status": SERVICE_STATUS_OK, "items": items, "next_cursor": position, "file_size": file_size}


def _collect_backward(descriptor: int, file_size: int, before: int, limit: int) -> dict[str, object]:  # LogChunk Result
    boundary = _find_line_start(descriptor, min(before, file_size))
    items = []
    position = boundary
    while position > 0 and len(items) < limit and boundary - position < _LOG_CHUNK_TARGET_BYTES:
        start = _find_line_start(descriptor, position - 1)
        items.append({"offset": start, "line": _read_line(descriptor, start, position)})
        position = start
    items.reverse()
    return {"status": SERVICE_STATUS_OK, "items": items, "next_cursor": boundary, "file_size": file_size}


def _read_line_at(log_path: Path, offset: int, check_line: Callable[[dict], bool]) -> dict[str, object]:  # Result：ok → {line}
    def read_records(descriptor: int, file_size: int) -> dict[str, object]:
        messages = _check_line_start(descriptor, offset, file_size, "offset")
        if messages:
            return build_invalid_result(messages)
        end = _find_line_end(descriptor, offset, file_size)
        if end is None:
            return build_not_found_result([f"{log_path.name} 在 offset={offset} 处没有完整记录。"])
        line = _read_line(descriptor, offset, end)
        if not check_line(line):
            return build_not_found_result([f"{log_path.name} 在 offset={offset} 处的记录不属于所请求的对象。"])
        return {"status": SERVICE_STATUS_OK, "line": line}

    return _read_log(log_path, read_records)


def _parse_task_log_name(file_name: str) -> TaskId:
    return build_id(TASK_ID_PREFIX, int(_TASK_LOG_NAME_PATTERN.fullmatch(file_name)[1], 16))


def list_logged_task_ids(data_root: Path, analysis_id: AnalysisId) -> list[TaskId]:
    logs_dir = build_tools_log_path(build_analysis_dir(data_root, analysis_id)).parent
    task_ids = {_parse_task_log_name(path.name) for suffix in ("llm", "diagnostic")
                for path in logs_dir.glob(f"task-*.{suffix}.jsonl")}
    return sorted(task_ids, key=lambda task_id: read_id_number(task_id))


def load_llm_record_chunk(data_root: Path, analysis_id: AnalysisId, task_id: TaskId,
                          cursor: int, limit: int) -> dict[str, object]:  # Result
    log_path = build_task_llm_log_path(build_analysis_dir(data_root, analysis_id), task_id)
    return _read_log(log_path, lambda descriptor, file_size: _collect_forward(descriptor, file_size, cursor, limit))


def load_tool_record_chunk(data_root: Path, analysis_id: AnalysisId,
                           cursor: int, limit: int) -> dict[str, object]:  # Result
    log_path = build_tools_log_path(build_analysis_dir(data_root, analysis_id))
    return _read_log(log_path, lambda descriptor, file_size: _collect_forward(descriptor, file_size, cursor, limit))


def load_llm_record_chunk_before(data_root: Path, analysis_id: AnalysisId, task_id: TaskId,
                                 before: int, limit: int) -> dict[str, object]:  # Result
    log_path = build_task_llm_log_path(build_analysis_dir(data_root, analysis_id), task_id)
    return _read_log(log_path, lambda descriptor, file_size: _collect_backward(descriptor, file_size, before, limit))


def load_tool_record_chunk_before(data_root: Path, analysis_id: AnalysisId,
                                  before: int, limit: int) -> dict[str, object]:  # Result
    log_path = build_tools_log_path(build_analysis_dir(data_root, analysis_id))
    return _read_log(log_path, lambda descriptor, file_size: _collect_backward(descriptor, file_size, before, limit))


def find_interaction_start(data_root: Path, analysis_id: AnalysisId, cursor: int,
                           after_llm_call_number: int = 0) -> dict[str, object]:  # Result
    log_path = build_task_llm_log_path(build_analysis_dir(data_root, analysis_id), ROOT_TASK_ID)

    def read_records(descriptor: int, file_size: int) -> dict[str, object]:
        position = cursor
        last_call_number = after_llm_call_number
        while (end := _find_line_end(descriptor, position, file_size)) is not None:
            line = _read_line(descriptor, position, end)
            if line["kind"] == USER_MESSAGES_LINE_KIND:
                return {"status": SERVICE_STATUS_OK,
                        "start": {"offset": position, "occurred_at": line["occurred_at"],
                                  "after_llm_call_number": last_call_number},
                        "next_cursor": end, "after_llm_call_number": last_call_number}
            detail = line.get("detail", {})
            if "llm_call_number" in detail:
                last_call_number = max(last_call_number, detail["llm_call_number"])
            position = end
        return {"status": SERVICE_STATUS_OK, "start": None, "next_cursor": position,
                "after_llm_call_number": last_call_number}

    return _read_log(log_path, read_records)


def build_task_session_head(data_root: Path, analysis_id: AnalysisId, task_id: TaskId) -> dict[str, object]:  # Result
    log_path = build_task_llm_log_path(build_analysis_dir(data_root, analysis_id), task_id)
    first = _read_line_at(log_path, 0, lambda line: line["kind"] in (LLM_LINE_KIND_REQUEST, LLM_LINE_KIND_JSON_REQUEST))
    if first["status"] != SERVICE_STATUS_OK:
        return build_not_found_result([f"Task {task_id} 没有首次 LLM 请求。"])
    request = first["line"]["detail"]["request"]
    if first["line"]["kind"] == LLM_LINE_KIND_JSON_REQUEST:
        return {"status": SERVICE_STATUS_OK, "system": request["system_prompt"], "first_turn": request["user_content"]}
    return {"status": SERVICE_STATUS_OK,
            "system": next(turn["content"] for turn in request["turns"] if turn["role"] == "system"),
            "first_turn": next(turn["content"] for turn in request["turns"] if turn["role"] == "user")}


def list_ai_log_records_of_call(data_root: Path, analysis_id: AnalysisId, task_id: TaskId,
                                llm_call_number: int, offsets: tuple[int, ...]) -> dict[str, object]:  # Result
    log_path = build_task_llm_log_path(build_analysis_dir(data_root, analysis_id), task_id)
    records = []
    for offset in sorted(offsets):
        read = _read_line_at(log_path, offset, lambda line: line["detail"].get("llm_call_number") == llm_call_number)
        if read["status"] != SERVICE_STATUS_OK:
            return read
        records.append(read["line"])
    return {"status": SERVICE_STATUS_OK, "records": records}


def get_tool_result(data_root: Path, analysis_id: AnalysisId, task_id: TaskId,
                    call_id: CallId, offset: int) -> dict[str, object]:  # Result
    log_path = build_tools_log_path(build_analysis_dir(data_root, analysis_id))
    read = _read_line_at(log_path, offset, lambda line: line["task_id"] == task_id and line["call_id"] == call_id)
    if read["status"] != SERVICE_STATUS_OK:
        return read
    return {"status": SERVICE_STATUS_OK, "tool_result": read["line"]}

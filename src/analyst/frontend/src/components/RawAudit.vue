<script setup>
import { computed, ref, watch } from "vue";
import {
  use_requests,
  request_json,
  build_analysis_path,
  build_query_path,
  describe_error,
} from "../api.js";
import StructuredValue from "./StructuredValue.vue";
import ToolArguments from "./ToolArguments.vue";
import ToolCallView from "./ToolCallView.vue";
import TranscriptView from "./TranscriptView.vue";
import NoticeStack from "./NoticeStack.vue";
const props = defineProps({
  analysis_id: String,
  task_id: String,
  call_number: Number,
  offsets: Array,
  recordOffset: { type: Number, default: null },
  tool: { default: null },
});
const requests = use_requests(),
  records = ref(null),
  errors = ref([]),
  opened = ref({});
const byteSize = computed(() =>
  records.value === null
    ? null
    : new TextEncoder().encode(JSON.stringify(records.value)).length,
);
const rawOpen = ref({});
const toolResult = computed(() => {
  if (!props.tool || records.value === null) return null;
  const metadata = [
    "occurred_at",
    "kind",
    "task_id",
    "llm_call_number",
    "call_id",
    "source",
    "arguments",
  ];
  return Object.fromEntries(
    Object.entries(records.value).filter(([key]) => !metadata.includes(key)),
  );
});
function is_section_open(document, key) {
  return (
    opened.value[`${document.key}:${key}`] ??
    ((document.original.kind === "llm_response" &&
      key !== "tool_calls" &&
      (key === "text" || document.partitions[key].length > 0)) ||
      key === "llm_failure" ||
      key === "llm_retry")
  );
}
const labels = {
  system: "系统输入",
  initial: "首轮输入",
  history_summary: "累计总结",
  history: "历史交换",
  other_history: "其他历史",
  new_input: "本轮新增输入",
  tools: "工具声明",
  json_schema: "JSON Schema",
  text: "模型正文",
  reasoning: "思考过程",
  tool_calls: "模型提出的工具调用",
  malformed_tool_calls: "未形成有效参数的调用",
};
function partition_request(line) {
  const request = line.detail.request;
  if (line.kind === "llm_json_request")
    return {
      system: request.system_prompt,
      initial: request.user_content,
      json_schema: request.json_schema,
    };
  const groups = {
    system: [],
    initial: [],
    history_summary: [],
    history: [],
    other_history: [],
    new_input: [],
    tools: request.tools,
  };
  const turns = request.turns;
  const firstAssistant = turns.findIndex((item) => item.role === "assistant");
  let newStart = turns.length;
  if (firstAssistant !== -1) {
    while (
      newStart > firstAssistant &&
      ["user", "history"].includes(turns[newStart - 1].role)
    )
      newStart--;
  } else {
    const userIndexes = turns
      .map((item, index) => (item.role === "user" ? index : -1))
      .filter((index) => index !== -1);
    if (userIndexes.length) newStart = userIndexes.at(-1);
  }
  const partitions = new Map();
  let round = [];
  function flush_round() {
    for (const index of round) partitions.set(index, "history");
    round = [];
  }
  for (let index = 0; index < turns.length; index++) {
    const message = turns[index];
    if (message.role === "system") {
      partitions.set(index, "system");
      continue;
    }
    if (message.role === "history") {
      partitions.set(index, "history_summary");
      continue;
    }
    if (index >= newStart) {
      flush_round();
      partitions.set(index, "new_input");
      continue;
    }
    if (message.role === "assistant") {
      flush_round();
      round.push(index);
    } else if (round.length) round.push(index);
    else
      partitions.set(
        index,
        message.role === "user" ? "initial" : "other_history",
      );
  }
  flush_round();
  // 分类后按请求的原顺序收集，避免独立累计总结越过同分区的历史轮。
  turns.forEach((message, index) =>
    groups[partitions.get(index)].push(message),
  );
  return Object.fromEntries(
    Object.entries(groups).filter(
      ([key, value]) => key === "tools" || value.length,
    ),
  );
}
const documents = computed(() => {
  if (props.tool || !records.value) return [];
  return records.value.map((line, index) => {
    if (["llm_request", "llm_json_request"].includes(line.kind))
      return {
        key: index,
        original: line,
        title: `Request · ${line.kind}`,
        partitions: partition_request(line),
      };
    if (line.kind === "llm_response")
      return {
        key: index,
        original: line,
        title: "Response",
        partitions: {
          text: line.detail.response.text,
          ...("reasoning" in line.detail.response
            ? { reasoning: line.detail.response.reasoning }
            : {}),
          tool_calls: line.detail.response.tool_calls,
          malformed_tool_calls: line.detail.response.malformed_tool_calls,
        },
      };
    return {
      key: index,
      original: line,
      title:
        line.kind === "llm_call"
          ? "实际结算"
          : line.kind === "llm_failure"
            ? "失败现场"
            : line.kind === "llm_retry"
              ? "重试现场"
              : line.kind,
      partitions: { [line.kind]: line.detail },
    };
  });
});
async function load_records() {
  records.value = null;
  errors.value = [];
  try {
    records.value = await requests.run_request("raw", async (signal) => {
      if (props.tool)
        return request_json(
          "GET",
          build_query_path(
            build_analysis_path(
              props.analysis_id,
              `/tasks/${encodeURIComponent(props.tool.task_id)}/tool-results/${encodeURIComponent(props.tool.call_id)}`,
            ),
            { offset: props.tool.offset },
          ),
          { signal },
        );
      if (props.recordOffset !== null) {
        const chunk = await request_json(
          "GET",
          build_query_path(
            build_analysis_path(
              props.analysis_id,
              `/tasks/${encodeURIComponent(props.task_id)}/llm-records`,
            ),
            { cursor: props.recordOffset, limit: 1 },
          ),
          { signal },
        );
        return chunk.items.map((item) => item.line);
      }
      const response = await request_json(
        "GET",
        build_query_path(
          build_analysis_path(
            props.analysis_id,
            `/tasks/${encodeURIComponent(props.task_id)}/ai-log/${props.call_number}`,
          ),
          { offsets: props.offsets.join(",") },
        ),
        { signal },
      );
      return response.records;
    });
  } catch (error) {
    if (error.name !== "AbortError") errors.value = describe_error(error);
  }
}
watch(
  () => [
    [
      props.analysis_id,
      props.task_id,
      props.call_number,
      props.tool?.task_id,
      props.tool?.call_id,
      props.recordOffset,
    ].join("|"),
    props.offsets?.join(","),
    props.tool?.offset,
  ],
  (current, previous) => {
    if (previous && current.every((value, index) => value === previous[index]))
      return;
    const [identity] = current;
    if (identity !== previous?.[0]) {
      opened.value = {};
      rawOpen.value = {};
    }
    load_records();
  },
  { immediate: true },
);
</script>
<template>
  <NoticeStack :messages="errors" />
  <p v-if="records === null && !errors.length" class="wire-empty">
    正在回读原始归档…
  </p>
  <template v-if="records !== null"
    ><small class="raw-size">当前原记录 {{ byteSize }} UTF-8 字节</small>
    <section v-if="tool" class="wire-document wire-tool-document">
      <header>
        <strong>{{ records.source }}</strong
        ><span>{{ records.status }} · {{ records.call_id }}</span>
      </header>
      <div class="wire-sections">
        <section class="wire-section">
          <header>调用参数 · arguments</header>
          <div class="wire-structured">
            <ToolArguments
              :tool-name="records.source"
              :arguments="records.arguments"
            />
          </div>
        </section>
        <section class="wire-section">
          <header>执行结果</header>
          <div class="wire-structured">
            <StructuredValue :value="toolResult" :expand-items="true" />
          </div>
        </section>
      </div>
      <details
        class="raw-original"
        :open="rawOpen.tool ?? false"
        @toggle.self="rawOpen.tool = $event.target.open"
      >
        <summary>完整原始归档记录</summary>
        <div v-if="rawOpen.tool" class="wire-structured">
          <StructuredValue :value="records" :expand-items="false" />
        </div>
      </details>
    </section>
    <section
      v-else
      v-for="document in documents"
      :key="document.key"
      class="wire-document"
    >
      <header>
        <strong>{{ document.title }}</strong>
      </header>
      <p
        v-if="document.original.kind === 'llm_response' && !Object.hasOwn(document.original.detail.response, 'reasoning')"
        class="wire-reasoning-absence"
      >本次调用未归档思考内容。</p>
      <div class="wire-sections">
        <details
          v-for="(value, key) in document.partitions"
          :key="key"
          class="wire-section"
          :class="`wire-section--${key}`"
          :open="is_section_open(document, key)"
          @toggle.self="opened[`${document.key}:${key}`] = $event.target.open"
        >
          <summary>
            <strong>{{ labels[key] || key }}</strong
            ><span>{{ key }}</span>
          </summary>
          <div v-if="is_section_open(document, key)" class="wire-structured">
            <TranscriptView
              v-if="
                document.original.kind === 'llm_request' &&
                [
                  'system',
                  'initial',
                  'history_summary',
                  'history',
                  'other_history',
                  'new_input',
                ].includes(key)
              "
              :messages="value"
            />
            <template
              v-else-if="['tool_calls', 'malformed_tool_calls'].includes(key)"
            >
              <p v-if="!value.length" class="wire-empty">
                本次回复没有此类工具调用。
              </p>
              <ToolCallView
                v-for="(call, index) in value"
                :key="index"
                :call="call"
                :malformed="key === 'malformed_tool_calls'"
              />
            </template>
            <StructuredValue
              v-else
              :value="value"
              :text-format="
                key === 'text' ||
                (document.original.kind === 'llm_json_request' &&
                  ['system', 'initial'].includes(key))
                  ? 'markdown'
                  : 'plain'
              "
              :expand-items="!['tools', 'json_schema'].includes(key)"
            />
          </div>
        </details>
      </div>
      <details
        class="raw-original"
        :open="rawOpen[document.key] ?? false"
        @toggle.self="rawOpen[document.key] = $event.target.open"
      >
        <summary>完整原始归档记录</summary>
        <div v-if="rawOpen[document.key]" class="wire-structured">
          <StructuredValue :value="document.original" :expand-items="false" />
        </div>
      </details>
    </section>
  </template>
</template>
<style scoped>
.wire-document {
  overflow: hidden;
  border: 1px solid var(--border);
  border-radius: 7px;
  margin-top: 1rem;
}

.wire-document > header {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 0.4rem;
  padding: .7rem .85rem;
  background: rgb(148 163 184 / .06);
  font-size: .74rem;
}

.wire-sections {
  display: grid;
  gap: 0.4rem;
  padding: .65rem .8rem;
}

.wire-section {
  border: 1px solid var(--border);
  border-left: 2px solid var(--sky);
  border-radius: 6px;
  margin-top: .55rem;
}

.wire-section--system {
  border-left-color: #a78bfa;
}

.wire-section--history_summary,
.wire-section--malformed_tool_calls {
  border-left-color: var(--warn);
}

.wire-section--text,
.wire-section--tool_calls {
  border-left-color: var(--good);
}

.wire-section > summary,
.wire-section > header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  padding: .7rem .75rem;
  cursor: pointer;
  font-size: .73rem;
}

.wire-section > summary > span {
  color: var(--subtle);
  font-size: var(--font-size-small);
}

.raw-original > summary {
  padding: 0.5rem 0.6rem;
  color: var(--muted);
  font-size: var(--font-size-small);
  cursor: pointer;
}

.raw-size {
  display: block;
  margin: 0 0 .8rem;
  font-size: var(--font-size-small);
  color: var(--muted);
}

.wire-document > header strong {
  font-weight: 550;
}

.wire-section:first-child {
  margin-top: 0;
}

.wire-section > .wire-structured {
  padding: .8rem .85rem;
}

.wire-section--reasoning {
  border-left-color: #a78bfa;
}

.wire-reasoning-absence {
  margin: .8rem .85rem .2rem;
  color: var(--muted);
  font-size: var(--font-size-small);
}

.raw-original {
  padding: .75rem .85rem;
  border-top: 1px solid var(--border);
  font-size: var(--font-size-small);
}

.raw-original > .wire-structured {
  margin-top: .8rem;
}
</style>

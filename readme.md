<div align="center">

<img src="assets/readme/banner.svg" alt="jinni · 本地 AI 恶意样本分析框架" width="100%">

<p><strong>面向恶意样本研判与逆向调查的本地 AI 分析框架</strong></p>
<p>自动解析与解包 · 工具驱动的逆向调查 · 文件与载荷关系追踪 · 报告与威胁情报输出</p>

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![Ubuntu 24.04 x86_64](https://img.shields.io/badge/Ubuntu-24.04%20x86__64-E95420?logo=ubuntu&logoColor=white)](OPS.md)

[项目介绍](#项目介绍) · [功能特性](#功能特性) · [支持格式](#支持格式) · [界面预览](#界面预览) · [开始使用](#开始使用) · [部署与反馈](#部署与反馈)

</div>

## 项目介绍

**jinni** 将文件解析、解包、反编译与大模型调查整合到同一个分析工作区。上传样本后，框架先用确定性工具取得文件结构、代码和派生材料，再由大模型调用 IDA、Windows 代码仿真、脚本及各领域工具调查行为，汇总风险判定、分析报告、MITRE ATT&CK 技术与 IOC。

面对压缩包中的程序、文档内嵌对象或多阶段载荷，框架记录**原始样本 → 解包与转换产物 → 后续派生对象**之间的关系，并结合各对象的调查结果形成整体结论。你可以从报告回到文件关系、模型交换和工具调用，继续追踪某段代码、某个指标或某份材料的来源。

项目适用于可疑文件研判、恶意代码逆向辅助和多文件攻击链梳理，由个人维护，部署在本地或自有服务器，通过浏览器使用。

[**开始使用 →**](#开始使用) · [部署说明](OPS.md) · [问题反馈](https://github.com/0xkbot/jinni/issues)

[![分析结果：主报告与 MITRE ATT&CK、IOC 并排展示](assets/readme/screenshots/analysis-result.png)](assets/readme/screenshots/analysis-result.png)

<p align="center"><sub>分析结果工作区：集中阅读报告、风险判定、ATT&CK 技术与 IOC。点击图片查看原图。</sub></p>

## 功能特性

| 能力 | 你可以做什么 |
|---|---|
| **自动解析与解包** | 按文件类型解析结构、展开压缩包与安装器，抽取文档内嵌对象、资源和载荷，执行适用的脱壳、去混淆与反编译。 |
| **工具驱动的 AI 调查** | 由大模型调用 IDA、Windows x86/x64 代码仿真和分析脚本，结合代码、工具结果与派生材料调查样本行为。 |
| **文件与载荷关系追踪** | 浏览原始文件、形态变化与派生对象，查看各节点的静态信息、专项结论，并下载对应材料。 |
| **分析过程回看** | 按分析任务查看模型交换、工具参数与调用结果，了解结论所依据的调查过程。 |
| **报告与威胁情报输出** | 阅读风险判定与行为报告，查看 ATT&CK 技术、IOC 及来源文件，导出 Markdown 报告或批量 HTML 离线报告。 |
| **基于上下文继续交流** | 在分析结束后追问行为与证据，沿用已有分析上下文调用工具继续调查。 |
| **模型请求恢复** | 流式与非流式请求遇到临时通信或服务错误时自动重试，最多请求四次；可在分析过程查看重试现场和实际尝试次数。 |

## 工作原理

```mermaid
flowchart LR
    A[上传样本] --> B[类型识别与结构解析]
    B --> C[解包、提取与反编译]
    C --> D[AI 调用领域工具调查]
    D --> E[汇总报告、ATT&CK 与 IOC]
    C --> F[文件关系与派生材料]
    D --> F
    F --> D
```

**工具提供事实，模型组织调查。** 确定性处理准备可读取的文件、代码与结构信息；AI 根据材料选择调查动作，追踪派生对象并汇总专项结论。文件关系保留对象的来源和形态，分析过程保留模型与工具的交互记录。

## 支持格式

不同类型使用对应的解析与调查工具，具体处理范围由格式和可取得的材料决定。

| 类型 | 主要处理能力 |
|---|---|
| **原生程序与代码**：PE、ELF、Mach-O、NativeAOT、Shellcode | 结构解析、IDA 反汇编与逆向调查；Windows x86/x64 代码仿真。 |
| **托管程序**：.NET | 程序集解析、去混淆、反编译与托管代码调查。 |
| **容器与安装包**：压缩包、安装器、磁盘映像 | 成员盘点、解包、分区提取与派生对象分析。 |
| **文档**：Office、HWP、PDF、RTF | 正文、代码和内嵌对象抽取，文档行为调查。 |
| **Java 与 Android**：class、DEX、JAR、APK | 字节码解析、反编译与清单、资源抽取。 |
| **脚本与快捷方式**：脚本、PYC、LNK | 脚本调查、Python 字节码反编译与快捷方式命令、载荷解析。 |
| **邮件与媒体**：MIME、MHTML、PNG、JPEG、BMP | 邮件与网页归档部件抽取，适用图片格式的隐藏内容与尾随载荷提取。 |

## 界面预览

分析结果、调查过程、文件关系与后续交流围绕同一份样本组织。以下为项目界面截图，点击可查看原图。

<table>
  <tr>
    <th width="50%">分析过程</th>
    <th width="50%">文件关系</th>
  </tr>
  <tr>
    <td><a href="assets/readme/screenshots/analysis-process.png"><img src="assets/readme/screenshots/analysis-process.png" alt="分析过程：查看任务、模型交换与工具调用" width="100%"></a><br><sub>按任务回看模型交换、工具参数与调用结果。</sub></td>
    <td><a href="assets/readme/screenshots/file-graph.png"><img src="assets/readme/screenshots/file-graph.png" alt="文件关系：浏览样本的派生对象与节点详情" width="100%"></a><br><sub>沿文件树查看派生对象、形态变化与专项结论。</sub></td>
  </tr>
</table>

<details>
<summary><strong>分析文件</strong>：浏览分析材料与工作文件</summary>

![分析文件](assets/readme/screenshots/analysis-files.png)

</details>

<details>
<summary><strong>交流与分析</strong>：基于已有上下文继续追问</summary>

![交流与分析](assets/readme/screenshots/conversation.png)

</details>

## 开始使用

可以在运行机器上安装源码，也可以在准备机器上构建部署包后搬到目标机。两种方式使用相同的分析功能与数据目录。

| 方式 | 适用场景 | 说明 |
|---|---|---|
| [源码安装](OPS.md#源码安装) | 在运行机器安装 Python 依赖并构建前端 | 需要 Python 3.12、Node.js 和 npm |
| [部署包安装](OPS.md#部署包安装) | 在准备机器构建，目标机直接安装 | 目标机无需 Node.js、JDK、.NET SDK 或组件编译工具链 |

### 环境要求

- Ubuntu 24.04 x86_64、Python 3.12+；前端构建需要 Node.js / npm。
- IDA Pro / IDALib、有效许可证及已接受 EULA 的用户配置。
- 支持工具调用、JSON 模式和用量返回的 OpenAI 兼容模型服务。

配套工具、规则库和运行时位于 `runtime-deps/tools/`。IDA Pro / IDALib 需要自行安装并配置个人许可证；先按 [部署说明](OPS.md#运行组件与-ida) 准备 IDA、所需仿真映像与宿主依赖，再安装项目。

### 安装与启动

```bash
git clone https://github.com/0xkbot/jinni.git
cd jinni
python3.12 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m pip install runtime-deps/tools/ida/idalib/python/idapro-*.whl
npm --prefix src/analyst/frontend ci
npm --prefix src/analyst/frontend run build
```

完成运行资产配置后，创建账号并启动服务：

```bash
.venv/bin/python -m analyst.web.cli create-user --data-root "$PWD/data" --username admin
.venv/bin/python -m analyst.web --serve --data-root "$PWD/data" --host 127.0.0.1 --port 8080
```

1. 打开 <http://127.0.0.1:8080>，使用创建的账号登录。
2. 在“设置 → LLM 接入配置”保存模型地址、名称、密钥与协议方言，并配置模型上下文和计价参数。
3. 上传样本，在“分析过程”查看调查进展，完成后阅读“分析结果”和“文件关系”。
4. 通过“交流与分析”继续追问，或导出报告用于复盘与分享。

**数据与模型接入**：样本与分析归档保存在部署机器；调查所需的材料和工具结果会发送至你配置的模型服务。本地部署仍需按所选模型服务的方式完成接入。

## 部署与反馈

| 入口 | 内容 |
|---|---|
| [部署说明](OPS.md) | 环境准备、外部工具与运行资产配置、安装与服务管理。 |
| [问题反馈](https://github.com/0xkbot/jinni/issues) | 反馈使用问题、格式处理缺口与功能建议。 |

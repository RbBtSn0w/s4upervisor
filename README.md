# s4upervisor

一个基于本地 CLI agent 的 supervisor 项目。

当前实现不是直接调用 OpenAI API key，而是把本机已经登录的 `codex`、`gemini`、`copilot`
接进作为 submodule 管理的 `openai-agents-python` fork，再由一个 supervisor agent 统一调度。

## 重要说明

本项目**必须**依赖仓库内的 [openai-agents-python](./openai-agents-python) 源码版本。
这个目录现在以 git submodule 方式管理。

这不是未修改的官方 upstream，而是一个 fork 出来的特殊版本，额外包含了本项目依赖的能力：

- 原生 `cli/...` provider
- `codex` / `gemini` / `copilot` 本地 CLI 接入
- `ACP` transport
- 公开 `CLITransport` 配置面
- 与本项目 supervisor 适配的 CLI runtime 行为

不要把它理解成“任意 `openai-agents==0.13.2` 都可以替代”。即使版本号相同，PyPI 上的官方包也不等价。
本项目运行时应当明确使用当前仓库里的这个 fork 源码。

## 目录

1. 项目结构
2. 运行前提
3. 安装与初始化
4. 角色分工
5. `execution_mode` 与 `transport`
6. 兼容矩阵
7. `.env` 配置说明
8. 常用运行方式
9. 推荐搭配
10. 排障

## 项目结构

- [s4.py](./s4.py)
  外层 supervisor 应用入口。
- [.env.example](./.env.example)
  项目级环境变量样例。
- [pyproject.toml](./pyproject.toml)
  根项目依赖配置，强制把 submodule 里的 fork 作为 editable 源码依赖安装。
- [.gitmodules](./.gitmodules)
  根项目对子模块的声明，固定 `openai-agents-python` 的来源。
- [openai-agents-python](./openai-agents-python)
  以 submodule 管理的 `openai-agents-python` fork，已经原生支持 `cli/...` provider、ACP、公开
  `CLITransport` 配置面。

## 运行前提

本项目默认要求：

- 本机安装并已登录 `codex`
- 本机安装并已登录 `gemini`
- 本机安装并已登录 `copilot`
  或至少安装 `gh`，让 SDK 走 `gh copilot --` fallback
- Python `>= 3.13`
- 建议使用项目内 `.venv`

当前项目设计为“本地 CLI 登录态优先”，所以默认不需要 `OPENAI_API_KEY`。

## 安装与初始化

第一次进入项目，建议按这个顺序执行：

```bash
cd /path/to/s4upervisor
git submodule update --init --recursive
python3 -m venv .venv
source .venv/bin/activate
uv sync --active
```

这一步很关键：根项目的 [pyproject.toml](./pyproject.toml) 已经把 `openai-agents` 指向
`./openai-agents-python`，而这个目录本身又是 fork submodule。也就是说，这里安装的是
当前仓库里声明的 fork 源码，不是从 PyPI 下载一个“看起来版本号一样”的官方包。

如果只想确保 vendored SDK 被当前虚拟环境使用，也可以执行：

```bash
./.venv/bin/pip install -e ./openai-agents-python
```

确认 `agents` 导入的是 vendored SDK：

```bash
./.venv/bin/python - <<'PY'
import agents
print(agents.__file__)
PY
```

预期输出应该指向：

```text
.../openai-agents-python/src/agents/__init__.py
```

如果输出落在 `site-packages/agents/...`，说明你当前环境没有正确依赖这个 fork，项目行为就不可信。

复制环境变量样例：

```bash
cp .env.example .env
```

## 角色分工

当前 supervisor 会调度三个 specialist。

- `Codex Specialist`
  适合本地工作区相关任务：读代码、调试、修改实现、分析 shell 输出、落地修复。
- `Gemini Specialist`
  适合只读分析：总结、规划、对比方案、整理思路、二次解释。
- `Copilot Specialist`
  适合 review 和交叉验证：代码审查、GitHub 相关分析、补充第二意见。

默认分工不是硬限制，但这是最稳的搭配方式。

## `execution_mode` 与 `transport`

### `execution_mode`

- `sdk_controlled`
  SDK 继续掌控 tool/handoff 执行。CLI 只负责输出结构化结果。
- `cli_autonomous`
  CLI 使用自己的原生 agent 能力。SDK 只编排和记录 transcript，不重复执行 provider-native tool。

### `transport`

- `auto`
  使用该 vendor 的默认桥接方式。
- `acp`
  使用 ACP over stdio。当前只适合 `gemini` 和 `copilot`。
- `json`
  单次 JSON 响应。主要用于 Gemini 的 `sdk_controlled`。
- `jsonl`
  行分隔 JSON 事件流。主要用于 Copilot。
- `stream_json`
  Gemini CLI 的原生 `stream-json` 事件流。

## 兼容矩阵

下表是当前项目和 SDK 都支持的组合。

| Vendor | `sdk_controlled` | `cli_autonomous` | 说明 |
| --- | --- | --- | --- |
| `codex` | `auto` | `auto` | `codex` 只支持 `transport=auto` |
| `gemini` | `auto`, `json` | `auto`, `stream_json`, `acp` | `auto` 在 autonomous 下会落到 `stream_json` |
| `copilot` | `auto`, `jsonl` | `auto`, `jsonl`, `acp` | `auto` 会落到 `jsonl` |

项目层额外约束：

- `SUPERVISOR_EXECUTION_MODE` 必须是 `sdk_controlled`
  原因：supervisor 依赖 SDK 的 tool delegation
- `SUPERVISOR_CODEX_TRANSPORT` 必须是 `auto`
- `SUPERVISOR_TRANSPORT` 的合法值还取决于 `SUPERVISOR_MODEL` 选的 vendor

## `.env` 配置说明

项目启动时会自动读取根目录 `.env`。

最小可用配置通常只需要：

```dotenv
SUPERVISOR_MODEL=cli/copilot
SUPERVISOR_WORKDIR=.
SUPERVISOR_DISABLE_TRACING=1
```

完整配置项如下。

### Supervisor

```dotenv
SUPERVISOR_MODEL=cli/copilot
SUPERVISOR_EXECUTION_MODE=sdk_controlled
SUPERVISOR_TRANSPORT=auto
SUPERVISOR_WORKDIR=.
SUPERVISOR_DISABLE_TRACING=1
```

说明：

- `SUPERVISOR_MODEL`
  允许 `cli/copilot[:MODEL]`、`cli/gemini[:MODEL]`、`cli/codex[:MODEL]`
- `SUPERVISOR_EXECUTION_MODE`
  必须是 `sdk_controlled`
- `SUPERVISOR_TRANSPORT`
  要和 supervisor model 的 vendor 匹配

### Codex Specialist

```dotenv
SUPERVISOR_CODEX_EXECUTION_MODE=cli_autonomous
SUPERVISOR_CODEX_TRANSPORT=auto
SUPERVISOR_CODEX_MODEL=gpt-5.4
```

说明：

- 如果你希望 Codex 更像本地 agent，自主读写文件，保持 `cli_autonomous`
- `codex` 当前只能用 `auto`

### Gemini Specialist

```dotenv
SUPERVISOR_GEMINI_EXECUTION_MODE=cli_autonomous
SUPERVISOR_GEMINI_TRANSPORT=auto
SUPERVISOR_GEMINI_MODEL=gemini-2.5-pro
SUPERVISOR_GEMINI_TIMEOUT_SECONDS=120
```

说明：

- 稳定优先：`SUPERVISOR_GEMINI_TRANSPORT=auto`
- 想要 ACP：`SUPERVISOR_GEMINI_TRANSPORT=acp`
- Gemini ACP 某些环境可能握手超时，这种情况下建议切回 `auto` 或 `stream_json`

### Copilot Specialist

```dotenv
SUPERVISOR_COPILOT_EXECUTION_MODE=cli_autonomous
SUPERVISOR_COPILOT_TRANSPORT=auto
SUPERVISOR_COPILOT_MODEL=gpt-4.1
```

说明：

- Copilot ACP 当前是可用的，但默认还是建议先用 `auto`
- `auto` 在 Copilot 上会走 `jsonl`

## 常用运行方式

### 直接传 prompt

```bash
./.venv/bin/python s4.py "帮我分析当前仓库结构"
```

### 从 stdin 读取

```bash
echo "请比较 Codex 和 Gemini 对这个项目初始化方案的建议" | ./.venv/bin/python s4.py
```

### 指定 Gemini 使用 ACP

```bash
cat > .env <<'EOF'
SUPERVISOR_MODEL=cli/copilot
SUPERVISOR_WORKDIR=.
SUPERVISOR_GEMINI_EXECUTION_MODE=cli_autonomous
SUPERVISOR_GEMINI_TRANSPORT=acp
SUPERVISOR_DISABLE_TRACING=1
EOF

./.venv/bin/python s4.py "让 Gemini 只做只读分析"
```

### 让 Copilot 做更强的 review/验证

```bash
cat > .env <<'EOF'
SUPERVISOR_MODEL=cli/copilot
SUPERVISOR_WORKDIR=.
SUPERVISOR_COPILOT_EXECUTION_MODE=cli_autonomous
SUPERVISOR_COPILOT_TRANSPORT=acp
SUPERVISOR_DISABLE_TRACING=1
EOF

./.venv/bin/python s4.py "请重点做代码审查和交叉验证"
```

## 推荐搭配

### 1. 默认稳妥型

适合大多数日常使用。

```dotenv
SUPERVISOR_MODEL=cli/copilot
SUPERVISOR_EXECUTION_MODE=sdk_controlled
SUPERVISOR_TRANSPORT=auto
SUPERVISOR_CODEX_EXECUTION_MODE=cli_autonomous
SUPERVISOR_CODEX_TRANSPORT=auto
SUPERVISOR_GEMINI_EXECUTION_MODE=cli_autonomous
SUPERVISOR_GEMINI_TRANSPORT=auto
SUPERVISOR_COPILOT_EXECUTION_MODE=cli_autonomous
SUPERVISOR_COPILOT_TRANSPORT=auto
```

用途：

- `codex` 负责本地工作区
- `gemini` 负责总结和规划
- `copilot` 负责 review 和二次验证

### 2. Gemini ACP 优先型

适合你明确要测试 Gemini ACP。

```dotenv
SUPERVISOR_GEMINI_EXECUTION_MODE=cli_autonomous
SUPERVISOR_GEMINI_TRANSPORT=acp
```

风险：

- 某些本地环境 Gemini ACP 会握手超时
- 出现超时时先切回 `auto`

### 3. Review 强化型

适合“Codex 改，Copilot 审，Gemini 总结”。

```dotenv
SUPERVISOR_MODEL=cli/copilot
SUPERVISOR_CODEX_EXECUTION_MODE=cli_autonomous
SUPERVISOR_COPILOT_EXECUTION_MODE=cli_autonomous
SUPERVISOR_COPILOT_TRANSPORT=acp
SUPERVISOR_GEMINI_EXECUTION_MODE=cli_autonomous
SUPERVISOR_GEMINI_TRANSPORT=auto
```

## 排障

### 1. `Could not import the local 'agents' SDK`

说明根虚拟环境还没装 vendored fork SDK。

执行：

```bash
uv sync --active
```

或者：

```bash
./.venv/bin/pip install -e ./openai-agents-python
```

### 2. `Required command not found in PATH`

说明缺少对应 CLI。

- `codex` 和 `gemini` 必须直接在 `PATH` 中
- `copilot` 允许走 `gh copilot --` fallback

### 3. Gemini ACP 超时

优先改成：

```dotenv
SUPERVISOR_GEMINI_TRANSPORT=auto
```

或者：

```dotenv
SUPERVISOR_GEMINI_TRANSPORT=stream_json
```

不要指望项目静默 fallback；当前实现是 fail-fast。

### 4. `SUPERVISOR_*_TRANSPORT` 不合法

看上面的兼容矩阵。最常见错误：

- `codex` 配成 `acp`
- `copilot` 在 `sdk_controlled` 下配成 `acp`
- `gemini` 在 `sdk_controlled` 下配成 `stream_json`

### 5. `OPENAI_API_KEY` 未设置

当前项目默认不需要。

如果你看到了这类报错，通常说明：

- 你没有走本项目的 CLI provider 路径
- 或当前环境导入了错误的 `openai-agents` 副本，而不是这个 fork

先确认：

```bash
./.venv/bin/python - <<'PY'
import agents
print(agents.__file__)
PY
```

### 6. 如何验证当前配置真的生效

先运行单测：

```bash
./.venv/bin/python -m unittest tests.test_s4 -v
```

再跑一次最小 smoke：

```bash
env -u OPENAI_API_KEY ./.venv/bin/python s4.py "只回答 OK"
```

## SDK 侧补充文档

如果你要看更底层的 SDK 说明，可以继续看：

- [models/index.md](./openai-agents-python/docs/models/index.md)
- [examples/model_providers/cli_provider.py](./openai-agents-python/examples/model_providers/cli_provider.py)
- [examples/model_providers/README.md](./openai-agents-python/examples/model_providers/README.md)

这三个文件更偏 SDK 使用方式；本 README 更偏“这个项目怎么搭起来并稳定使用”。

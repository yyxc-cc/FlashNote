# 从 FlashNote 到 AI 全栈：个人开发路线图

> 目标：在现有的本地桌面客户端基础上，自己动手一步步补齐 **LLM 接入 → RAG 知识库 → FastAPI 后端 → 多端与插件化**，把 FlashNote 做成一个能拿得出手的 AI 全栈项目。
>
> 原则：**每个版本只打通一个最小闭环**，先能跑，再优化；每一块都尽量自己写，卡住了再查资料或问人。

## 0. 当前基线

| 已有能力 | 对应文件 | 说明 |
| --- | --- | --- |
| 桌面窗口 + JS Bridge | `app.py` | pywebview + WebView2，前端通过 `window.pywebview.api` 调 Python |
| Markdown 编辑器 | `ui/app.js`、`ui/index.html` | Vditor IR + 源码模式 + `marked` 只读阅读 |
| 本地数据层 | `store.py` | FlashPad 兼容格式、回收站、搜索 |
| 加密云同步 | `sync.py` | WebDAV、DPAPI、PBKDF2、AES-256-GCM |
| 安装与构建 | `installer.py`、`build.spec` | 单文件 exe、用户级安装卸载 |
| 测试与 CI | `tests/`、`.github/workflows/ci.yml` | unittest + Windows 构建 |

**已经具备的全栈底子**：前端、后端逻辑、持久化、网络同步、加解密、打包发布都有。下一步缺的是 **AI 能力层** 和 **服务端/多端形态**。

## 1. 目标架构

```text
v0.7 本地 AI 助手
┌────────────┐   JS Bridge   ┌─────────────────────────────┐
│  ui/ 前端   │ ───────────► │ app.py → ai/provider.py      │ ──► LLM API / Ollama
│  AI 侧栏    │ ◄─────────── │ ai/service.py（提示词/上下文）│
└────────────┘   流式/结果    └─────────────────────────────┘

v0.9 云端服务
┌────────────┐   HTTPS/SSE   ┌─────────────────────────────┐
│ 桌面端 / Web │ ───────────► │ FastAPI（auth / notes / ai）  │ ──► PostgreSQL + 向量库
└────────────┘               └─────────────────────────────┘
```

## 2. 版本里程碑

### v0.7 · AI 写作助手（2–3 周）

**目标**：在笔记页面里接入一个大模型，选中/整篇笔记可以「总结、润色、续写、提取待办」，结果先预览、确认后再写回。

建议拆解：

1. **配置层**：设置页新增「AI」分区 —— Base URL、API Key、模型名、Stream 开关。API Key 用 `sync.py` 里现成的 `dpapi_encrypt/decrypt` 保存，不写明文。
2. **Provider 层**：新建 `ai/provider.py`，实现一个最小 OpenAI-compatible 客户端（`POST {base_url}/chat/completions`），同时兼容 Ollama 的 `/v1` 接口；先支持非流式，跑通后再加 `stream=True` 逐块返回。
3. **Service 层**：新建 `ai/service.py` + `ai/prompts.py`，定义 4 个动作：`summarize` / `polish` / `continue` / `extract_todos`。输入为 `{title, body, selection}`，输出为纯文本或 Markdown。
4. **Bridge 层**：在 `app.py` 的 `Api` 里加 `ai_run(action, pid, selection)`；Key 不出 Python 侧。
5. **前端**：顶栏加一个 ✨ 按钮，点击打开右侧抽屉；先展示结果预览，按钮「替换选区 / 追加到文末 / 复制」。
6. **验收**：断网时给出清晰错误；没有配置 Key 时引导去设置；日志里不打印 Key。

**你会练到**：HTTP API 调用、配置与密钥管理、前后端 Bridge、流式响应、提示词组织。

### v0.8 · 本地知识库 RAG（2–3 周）

**目标**：基于全部笔记回答问题，并给出引用来源（哪篇笔记、哪段内容）。

1. **分块与索引**：`ai/indexer.py` 把每篇笔记按段落/标题切成 chunk，记录 `pid + start + text`。
2. **向量存储**：优先用 SQLite（`sqlite-vec` 扩展）或轻量级 `numpy` 余弦检索；笔记几千条以内完全够用。索引文件放 `%APPDATA%/FlashNote/`，不要污染 `Data/`。
3. **Embedding**：先调用远程 Embedding API；想省钱/离线时再换 Ollama 的 `bge-m3` / `nomic-embed-text`。
4. **检索问答**：`ai/rag.py` 做 top-k 检索 → 拼 system prompt（要求只依据给定片段回答并标注 `[1]`）→ 调用聊天模型 → 前端把引用渲染成可点击跳转。
5. **增量更新**：保存笔记时判断正文哈希是否变化，只重建变化页面的 chunk。

**你会练到**：文本分块、Embedding、向量检索、Prompt 上下文预算、引用溯源。

### v0.9 · FastAPI 服务端（2–3 周）

**目标**：把「笔记 + AI」搬到一个真正的后端服务，桌面端和 Web 端共用。

1. **后端骨架**：`server/main.py`（FastAPI）、`server/models.py`（SQLModel/SQLAlchemy）、`server/auth.py`（注册 / 登录 / JWT）。
2. **核心接口**：
   - `POST /auth/register`、`POST /auth/login`
   - `GET/POST/PATCH/DELETE /notes`
   - `POST /ai/chat`（返回 `text/event-stream` 实现 SSE 流式）
   - `POST /ai/summarize`、`POST /ai/embed`
3. **数据库**：本地用 SQLite 或 Docker 里跑 PostgreSQL；迁移用 Alembic。笔记正文可继续用 Markdown 原文存储。
4. **桌面端接入**：在设置里增加「云端模式」，桌面端通过 `requests` 调服务端；保留本地模式，离线可用。
5. **部署**：`Dockerfile` + `docker-compose.yml`（api + db），环境变量管理密钥，`.env.example` 入仓，`.env` 必须进 `.gitignore`。
6. **可观测性**：请求日志、耗时、token 用量记录（只在本地/服务端日志，不收集用户内容）。

**你会练到**：REST API 设计、鉴权、数据库建模与迁移、SSE 流式、容器化部署。

### v1.0 · 多端与插件机制（持续）

- Web 客户端（可复用 `ui/` 的逻辑，改用 fetch/SSE 调服务端）
- 插件 API：让笔记动作可扩展（自定义 prompt、导出格式、同步后端）
- 评测：准备 20 条固定问题，比较不同 prompt / 模型的效果和成本
- 发布：版本 tag → GitHub Actions 自动构建 Windows 安装包 + Release Notes

## 3. 「自己写」的行动节奏

1. **每次只开一个小口**：比如今天只写 `ai/provider.py` 的 `chat()` 函数和一条 unittest，不顺手重构整个应用。
2. **先写接口，再写实现**：先在 `docs/` 或纸上写下函数签名和返回结构，再填代码。
3. **每完成一步手动验收一次**：`python app.py` 跑起来，确认原有笔记功能没坏。
4. **提交记录保持干净**：Conventional Commits（`feat:` / `fix:` / `docs:` / `test:`），一个提交只做一件事。
5. **卡住超过 30 分钟就拆问题**：把报错全文、复现步骤、已尝试方法整理出来再问，比直接要答案学得快。

## 4. 推荐补充的基础知识

| 方向 | 需要掌握的最小集合 |
| --- | --- |
| Python | 类型标注、`async/await`、`requests` / `httpx`、上下文管理器、unittest |
| FastAPI | 路由、Pydantic 模型、依赖注入、JWT、`StreamingResponse` |
| 数据库 | SQL 基础、索引、事务、SQLAlchemy/SQLModel、Alembic 迁移 |
| RAG | Embedding、向量相似度、chunk 策略、上下文拼接、引用与评测 |
| 部署 | Docker、docker-compose、环境变量、反向代理、GitHub Actions |
| 提示词 | system/user/assistant 角色、少样本示例、输出格式约束、失败重试 |

## 5. 建议目录（v0.7 完成后）

```text
FlashNote/
  app.py
  store.py
  sync.py
  installer.py
  ai/
    __init__.py
    provider.py
    prompts.py
    service.py
  ui/
    index.html
    app.js
    app.css
    md.css
    vendor/
  tests/
  docs/
  .github/workflows/ci.yml
```

先按这个顺序推进，不急着一次全上。做完 v0.7 后，再决定下一步是优先做 RAG（v0.8）还是直接上 FastAPI（v0.9）。
# 架构说明

本文档描述 KANO 闪记（FlashNote）的模块边界、关键数据流和扩展点，方便后续继续迭代。

## 1. 总览

```text
┌──────────────────────────── WebView2 ────────────────────────────┐
│  ui/index.html + ui/app.css + ui/md.css                          │
│  ui/app.js  ── 状态管理 / 交互 / Vditor IR / marked 阅读          │
└───────────────────────────────┬──────────────────────────────────┘
                                │ window.pywebview.api.<method>(...)
┌───────────────────────────────▼──────────────────────────────────┐
│  app.py  Api                                                     │
│  ├─ 配置读写（%APPDATA%/FlashNote/config.json）                   │
│  ├─ 页面 CRUD / 搜索 / 回收站                                     │
│  ├─ 同步配置与状态                                                │
│  └─ 窗口、全局热键、托盘、单实例                                   │
├───────────────────────┬──────────────────────────────────────────┤
│  store.py             │  sync.py                                 │
│  FlashPad 数据层       │  WebDAV + 加密同步引擎                    │
└───────────┬───────────┴─────────────────────┬────────────────────┘
            │                                 │
      Data/*.txt                        WebDAV 服务器
   （UTF-16 LE，兼容原版）        （可选 AES-256-GCM 密文）
```

前端只负责渲染与交互，所有文件读写、网络请求和 Windows API 调用都在 Python 侧完成，通过 pywebview 的 JS Bridge 暴露为 `Api` 方法。

## 2. 前端（`ui/`）

- **入口**：`ui/index.html` 加载 `app.css`、`md.css`、`marked.min.js`、Vditor 运行时以及 `app.js`。
- **状态**：`app.js` 里的 `S` 保存页面列表、当前选中页、冲突/脏标记等；`ED` 管理 Vditor 实例与编辑同步。
- **编辑**：Vditor IR 模式负责即时渲染；源码模式使用 `<textarea>`；两者通过 `setView()` / `pushEditor()` 同步内容。
- **只读阅读**：`marked` 渲染外部 `.md`，链接通过 `open_external` 交给系统浏览器。
- **浏览器预览**：`window.pywebview` 不存在时使用内置 `MOCK` 数据，便于直接打开页面调样式（演示数据均为中性占位，不含真实笔记）。

## 3. 数据层（`store.py`）

- **文件格式**：每个页面一个 `Data/{GUID}.txt`，内容为 `BOM(FF FE) + UTF-16 LE`，行结构：

  ```text
  第 1 行 滚动位置
  第 2 行 页面标题
  第 3 行 保留字段
  第 4 行 空行
  第 5 行起 正文（CRLF）
  ```

- **原子写入**：`save()` 先写 `*.fp2tmp` 再 `os.replace()`，避免写一半损坏原文件。
- **顺序**：`Data/.fp2_order.json` 记录页面顺序；新页面按修改时间追加。
- **回收站**：移动文件到 `Data.recycle/` 并维护 `index.ini`（UTF-8 BOM）。
- **搜索**：线性扫描标题和正文，返回带上下文的片段。

## 4. 同步引擎（`sync.py`）

### 4.1 远端布局

```text
<remote_dir>/
  _sync_meta.json       {"version": 1, "salt": "<base64>"}
  Data/*
  Data.recycle/*
  Config.ini            默认不同步（可由 synced 配置开启）
```

### 4.2 凭据与加密

- WebDAV 应用密码：`dpapi_encrypt()` 后存为 `pass_enc`，仅在当前 Windows 用户下可解密。
- 加密密码：同样经 DPAPI 保存；若配置了加密密码，首次同步生成 16 字节 salt 写入 `_sync_meta.json`。
- 密钥派生：`PBKDF2-HMAC-SHA256(passphrase, salt, 200_000)` → 32 字节 AES 密钥。
- 密文格式：`FPS1` + 12 字节 nonce + ciphertext + 16 字节 GCM tag。解密失败的文件会被跳过并记录日志。

### 4.3 同步流程

1. 扫描本地 `Data/`、`Data.recycle/`（可选 `Config.ini`），忽略隐藏文件和刚修改不到 1.2 秒的文件。
2. 列出远端文件并下载解密，计算 SHA-256。
3. 以 `sync_state.json` 中的 `files` 记录上次同步哈希；本地消失的条目记入 `tomb`（墓碑），防止被远端旧副本复活。
4. 按文件对比：单边变化直接推/拉；双边变化按修改时间较新者胜，并记入 `conflicts`。
5. 首次同步（状态为空）默认只推不拉，避免把别的目录数据灌进来。

## 5. 窗口、热键与安装

- `app.py` 负责创建 pywebview 窗口、注册 `Global\FlashPad2.SingleInstance` 互斥体、托盘图标与全局热键线程。
- 热键注册/注销都放在同一个轮询消息循环线程中，符合 Win32 对 `RegisterHotKey` 的线程要求。
- `installer.py` 用 `IShellLinkW` + `IPersistFile` 生成本用户快捷方式，写 `HKCU` 的 `Run` 与 `Uninstall` 注册表项；卸载时通过 detached `cmd` 在进程退出后清理自身目录。

## 6. 扩展点：接入 AI

推荐把 AI 能力封装在独立的 Python 模块（例如 `ai/`）中，而不是直接写进 `app.py`：

```text
ai/
  __init__.py
  provider.py      # OpenAI-compatible / Ollama 客户端，统一 chat/stream 接口
  prompts.py       # 总结、润色、续写、提取待办等提示词模板
  service.py       # 组织上下文、调用 provider、返回可应用的结果
```

前端通过 `Api` 新增方法（如 `ai_complete(pid, action)`）调用；API Key 沿用 DPAPI 加密保存到配置中。详细迭代顺序见 [AI-ROADMAP.md](AI-ROADMAP.md)。

## 7. 测试与构建

- 单元测试：`python -m unittest discover -s tests -v`（不依赖 GUI / Windows，可在 CI 中运行）。
- 构建：`python -m PyInstaller build.spec --noconfirm --clean`，`build.spec` 将 `ui/` 与 `app.ico` 打入单文件 exe。
- CI：`.github/workflows/ci.yml` 在 Windows runner 上测试 + 构建；推送 `v*` 标签自动创建 Release。
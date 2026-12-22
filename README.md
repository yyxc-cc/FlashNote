<div align="center">
  <img src="icon_preview.png" width="112" alt="KANO 闪记图标" />
  <h1>KANO 闪记 · FlashNote</h1>
  <p><strong>按下热键就能写的本地优先 Markdown 速记客户端</strong></p>
  <p>兼容 FlashPad 1.7.x 数据 · AES-256-GCM 加密 WebDAV 同步 · Typora 风格即时渲染</p>

  [![CI](https://github.com/yyxc-cc/FlashNote/actions/workflows/ci.yml/badge.svg)](https://github.com/yyxc-cc/FlashNote/actions/workflows/ci.yml)
  [![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
  [![Platform](https://img.shields.io/badge/Platform-Windows-0078D6?logo=windows&logoColor=white)](#)
  [![License](https://img.shields.io/badge/License-MIT-22C55E)](LICENSE)
  [![Version](https://img.shields.io/badge/Version-0.6.0-6E9BFF)](#)
</div>

![KANO 闪记主界面](docs/screenshot.png)

## 为什么是 KANO 闪记

- **快**：常驻托盘，全局热键随叫随到；没有启动页、登录页和云端等待，打开就写。
- **稳**：笔记直接落盘为 UTF-16 LE 文本，和 FlashPad 1.7.x 字节级互通，随时可以切回原版。
- **私密**：本地优先，无遥测；WebDAV 同步前在本地加密（AES-256-GCM），应用密码用 Windows DPAPI 保护。

## 特性

### 写作体验

- Typora 风格即时渲染（Vditor IR），标题、列表、引用、表格、代码块边写边成形
- 顶部「文档 | MD」一键切换即时渲染 / Markdown 源码（`Ctrl+E`）
- 卡片式笔记列表、标题与正文全局搜索、回收站
- 任意 `.md` 文件只读沉浸阅读（`Ctrl+O`）
- 深色优先的双主题，跟随系统 / 手动切换

### 数据与同步

- 原生 FlashPad 数据格式：`Data/{GUID}.txt` = `BOM + UTF-16 LE`，零迁移直接打开旧目录
- WebDAV 同步（坚果云 / Nextcloud / 群晖），按 SHA-256 做增量对比
- 可选端到端加密：PBKDF2-SHA256（200,000 次迭代）派生密钥 + AES-256-GCM
- 删除墓碑防复活、冲突按修改时间取新、换目录首次同步只推不拉
- 凭据不落明文：WebDAV 应用密码与加密密码均由 Windows DPAPI 加密保存

### 桌面集成

- 全局热键唤出 / 收起，可在设置里直接录制新组合键
- 托盘常驻、单实例、自启、开始菜单与「设置 → 应用」规范卸载
- 单文件 `FlashNote.exe`，内置全部前端运行时，离线可用

## 界面预览

| 主界面 | 沉浸阅读 |
| --- | --- |
| ![主界面](docs/screenshot.png) | ![Markdown 阅读](docs/md-reader.png) |

## 快速开始

**要求**：Windows 10/11（自带 WebView2 Runtime）· Python 3.10+

```bash
git clone https://github.com/yyxc-cc/FlashNote.git
cd FlashNote
pip install -r requirements.txt
python app.py
```

首次启动会自动寻找 FlashPad 数据目录；找不到就在「设置 → 数据目录」里手动选择。笔记数据默认仍在原来的 FlashPad 目录中，不会另存一份。

### 打包与安装

```bash
pip install -r requirements-dev.txt
python -m PyInstaller build.spec --noconfirm --clean
# 产物：dist/FlashNote.exe（约 24 MB）
```

```powershell
.\dist\FlashNote.exe --install              # 安装到当前用户：开始菜单 + 桌面 + 开机自启 + 卸载入口
.\dist\FlashNote.exe --install --no-desktop # 只要开始菜单
.\dist\FlashNote.exe --uninstall            # 卸载程序（保留 %APPDATA%\FlashNote 笔记与配置）
```

安装与卸载都在当前用户下完成，不需要管理员权限。

## 架构总览

```mermaid
flowchart LR
  subgraph UI["前端 · WebView2 (HTML / CSS / JS)"]
    A["Vditor 即时渲染"] --> B["app.js 状态管理"]
    M["marked 只读预览"] --> B
  end

  Bridge["pywebview JS Bridge"]

  subgraph Core["Python 核心"]
    C["app.py<br/>窗口 / 热键 / Api"]
    D["store.py<br/>FlashPad 数据层"]
    E["sync.py<br/>WebDAV 同步引擎"]
  end

  Data[("Data/*.txt<br/>UTF-16 LE")]
  WebDAV[("WebDAV 云盘<br/>AES-256-GCM 密文")]

  B <--> Bridge <--> C
  C --> D --> Data
  C --> E <--> WebDAV
```

| 文件 | 职责 |
| --- | --- |
| `app.py` | 应用入口、pywebview 窗口、全局热键、托盘、对前端暴露的 `Api` |
| `store.py` | FlashPad 数据格式解析 / 序列化、页面顺序、回收站、搜索 |
| `sync.py` | WebDAV 客户端、DPAPI 凭据保护、AES-256-GCM 加解密、同步状态机 |
| `installer.py` | 当前用户级安装 / 卸载、快捷方式、注册表项 |
| `ui/` | 前端页面、样式、交互逻辑与本地化依赖（Vditor / marked） |
| `tests/` | 数据层、加解密与同步基础逻辑的单元测试 |
| `docs/` | 架构说明、AI 全栈路线图、图标设计记录 |

更多细节见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

## 隐私与安全模型

- **Local-first**：默认不联网；只有开启并触发 WebDAV 同步时才会访问你配置的服务器。
- **无遥测**：应用不会收集、上传任何使用数据。
- **传输前加密**：可选端到端加密，密文格式为 `FPS1 + nonce(12B) + ciphertext + tag(16B)`。
- **系统级凭据保护**：WebDAV 应用密码和加密密码通过 Windows DPAPI 保护，换 Windows 用户或换机器无法解密。
- **注意**：加密密码一旦丢失，云端数据无法恢复；所有设备必须使用同一个密码。不要和原版 FlashPad 同时打开同一个数据目录。

## 快捷键

| 操作 | 按键 |
| --- | --- |
| 唤出 / 收起窗口 | 全局热键（默认 `Alt+Z`，可在设置中修改） |
| 新建页面 | `Ctrl+N` |
| 搜索 | `Ctrl+K`（`Esc` 收起） |
| 即时渲染 / 源码模式 | `Ctrl+E` |
| 撤销 / 重做 | `Ctrl+Z` / `Ctrl+Y` |
| 收起 / 展开侧栏 | `Ctrl+\` |
| 打开 `.md` 文件（只读） | `Ctrl+O` |
| 删除当前页 | `Ctrl+W` |
| 立即保存 | `Ctrl+S` |
| 退出源码 / 阅读 / 搜索 / 收起 | `Esc` |

## 数据格式

```text
Data/{GUID}.txt = BOM(FF FE) + UTF-16 LE
  第 1 行  滚动位置
  第 2 行  页面标题
  第 3 行  保留字段（写入时保持原值）
  第 4 行  空行
  之后     正文，全部以 CRLF 结尾
```

`Data.recycle/index.ini` 是 UTF-8 BOM 的明文 INI；`Config.ini` 与原版共用，同步时默认排除。

## 路线图：从本地客户端到 AI 全栈

接下来按「每个版本只打通一个闭环」推进，完整学习与开发路线见 [docs/AI-ROADMAP.md](docs/AI-ROADMAP.md)：

- [ ] **v0.7 · AI 写作助手**：OpenAI-compatible / Ollama 接入，总结、润色、续写、提取待办，预览后再应用
- [ ] **v0.8 · 本地知识库**：笔记分块 + 向量检索（RAG），回答带出处引用
- [ ] **v0.9 · FastAPI 服务端**：账号、笔记同步 API、SSE 流式输出、Docker Compose
- [ ] **v1.0 · 多端与插件机制**：Web 客户端、插件 API、评测与可观测性

## 开发与测试

```bash
python -m unittest discover -s tests -v
```

CI（GitHub Actions）会在 Windows 上自动跑单元测试并用 PyInstaller 构建 `FlashNote.exe`；打 `v*` 标签时自动创建 Release。

## 第三方运行时

以下依赖已内嵌在 `ui/vendor/`，离线可用：Vditor / Lute (MIT)、marked (MIT)、highlight.js (BSD-3-Clause)。图标与界面生成脚本见 `make_icon.py` 和 [docs/图标设计思路.md](docs/图标设计思路.md)。

## License

[MIT](LICENSE)
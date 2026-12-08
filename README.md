# 闪记 · FlashNote

一款兼容 [FlashPad](https://www.haoxg.net) 1.7.x 数据格式的轻量笔记工具，**内置 WebDAV 云同步**。

原版 FlashPad 好用但没有同步，这个版本重写了界面与同步，数据格式保持完全互通 —— 可以直接打开原版的 `Data` 目录，也可以随时换回原版。

![界面](docs/screenshot.png)

## 特性

- **数据零迁移**：直接读写 `Data\{GUID}.txt`（UTF-16 LE + BOM），与原版字节级一致
- **内置云同步**：WebDAV（坚果云 / Nextcloud / 群晖），AES-256-GCM 加密后上传
- **Markdown 阅读器**：`Ctrl+E` 原地预览当前页，`Ctrl+O` 直接打开外部 `.md`，排版对齐 Typora
- **全局热键**：默认 `Alt+Z` 唤出/收起，可在设置里录制更换
- **多页 + 全局搜索 + 回收站**：交互对齐原版习惯
- **托盘常驻、单实例**：不占任务栏
- **明暗双主题**，跟随系统
- 单文件 exe，无需安装 Python

## Markdown

笔记本身就是 Markdown，不用另开编辑器：

![Markdown 阅读模式](docs/md-reader.png)

- `Ctrl+E` —— 当前页在「编辑 / 预览」之间切换，源码同一份，预览不改数据
- `Ctrl+O`，或点左栏标题右边的文件夹图标 —— 打开任意 `.md` 文件，进沉浸阅读模式（收起侧栏与标题栏，正文整幅居中）
- `Esc` —— 逐层退出：阅读 → 编辑 → 收窗口
- 预览里的 http(s) 链接交给系统浏览器，不会把应用自己导航走
- 取消文件选择会有「已取消」提示；对话框打不开时直接把原因显示在窗口里，不静默失败

排版规则写在 `ui/md.css`，对齐 Typora 的默认观感：正文 16px / 行高 1.75、h1/h2 带下边框、
代码块浅底无框、引用只留左侧竖线、表格细线、阅读列 `max-width: 46em` 居中。明暗主题各一套变量。
Markdown 解析用 [marked](https://marked.js.org) 12.0.2，已内置在 `ui/vendor/`，不联网。

## 快捷键

| 操作 | 按键 |
|---|---|
| 唤出 / 收起窗口 | `Alt+Z`（可改） |
| 新建页面 | `Ctrl+N` |
| 搜索 | `Ctrl+K` |
| Markdown 预览 | `Ctrl+E` |
| 打开 .md 文件 | `Ctrl+O` |
| 删除当前页 | `Ctrl+W` |
| 立即保存 | `Ctrl+S` |
| 退出阅读 / 搜索 / 收起 | `Esc` |

## 从源码运行

```bash
pip install pywebview requests cryptography pystray pillow
python app.py
```

首次启动会自动寻找 FlashPad 数据目录；找不到就到「设置 → 数据目录」手动指定。

## 打包

```bash
pip install pyinstaller
python -m PyInstaller build.spec --noconfirm --clean
# 产物 dist/FlashNote.exe（约 25 MB，Python 运行时 + WebView2 桥接占大头）
```

## 安装到本机

exe 本身是绿色的，双击就能用。想让它进开始菜单、开机自启、并且在「设置 → 应用」里能正常卸载，跑一次：

```powershell
.\dist\FlashNote.exe --install
```

全部在当前用户下完成，**不弹 UAC**：

| 动作 | 位置 |
|---|---|
| 复制程序 | `%LOCALAPPDATA%\Programs\FlashNote\FlashNote.exe` |
| 开始菜单 | `%APPDATA%\Microsoft\Windows\Start Menu\Programs\闪记 FlashNote.lnk` |
| 桌面图标 | `%USERPROFILE%\Desktop\闪记 FlashNote.lnk` |
| 开机自启 | `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\FlashNote` |
| 卸载入口 | `HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\FlashNote` |

只要开始菜单、不占桌面：

```powershell
.\dist\FlashNote.exe --install --no-desktop
```

卸载（等价于「设置 → 应用 → 闪记 FlashNote」）：

```powershell
& "$env:LOCALAPPDATA\Programs\FlashNote\FlashNote.exe" --uninstall
```

卸载只删程序目录、快捷方式和注册表项，**`%APPDATA%\FlashNote` 里的配置与笔记原样保留**。
exe 没法删掉自己，所以最后一步交给一个 detached 的 `cmd`：等本进程退出、文件锁释放后清空安装目录并自毁脚本。

`install.ps1` 是同样流程的 PowerShell 外壳（复制 exe，再把参数递给 exe 自己处理——快捷方式必须由 `IShellLink` 生成，PowerShell 造出来的系统不认）：

```powershell
powershell -ExecutionPolicy Bypass -File install.ps1
powershell -ExecutionPolicy Bypass -File install.ps1 -NoDesktop
powershell -ExecutionPolicy Bypass -File install.ps1 -Uninstall
```

## 图标

图标由 `make_icon.py` 生成，按尺寸分级（16–24px 用简化版，32px 以上用完整版），
十档尺寸打进 `app.ico`。设计过程与调研见 [docs/图标设计思路.md](docs/图标设计思路.md)。

同一脚本可重出图：

```bash
python make_icon.py    # -> app.ico, icon_master.png, icon_preview.png
```

## 数据格式

```
Data/{GUID}.txt = BOM(FF FE) + UTF-16 LE
  第1行  滚动位置
  第2行  页面标题
  第3行  0（保持原值）
  第4行  空行
  之后   正文，全部以 CRLF 结尾
```

空页固定 28 字节。`Data.recycle/index.ini` 是 UTF-8 BOM 的明文 INI。
`Config.ini` 与原版共用，默认不参与同步（窗口坐标、热键是每台机器自己的事）。

## 注意

- 不要和原版 FlashPad **同时**打开同一个数据目录，会互相覆盖。
- 加密密码一旦丢失，云端数据无法恢复；所有设备必须用同一个密码。
- WebDAV 应用密码用 Windows DPAPI 加密存储，换用户/换机器无法解密。

## License

MIT

"""FlashPad 2 · 轻记

一个兼容 FlashPad 1.7.x 数据的笔记工具，内置云同步。
窗口用 WebView2 渲染，逻辑在 Python 侧。
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import glob
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback

# WebView2 在受限环境里（沙箱、远程桌面、部分虚拟机、老显卡驱动）会白屏：
# 控制器建起来了、页面也导航了，但合成器不出像素。关掉 GPU 合成最稳。
# 沙箱环境还要补 --no-sandbox，否则 Chromium 子进程起不来。
_ARGS = os.environ.get("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "")
if "--disable-gpu" not in _ARGS:
    _ARGS = (_ARGS + " --disable-gpu").strip()
if "--no-sandbox" not in _ARGS and any(k.startswith("CODEBUDDY_") for k in os.environ):
    _ARGS += " --no-sandbox"
os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = _ARGS

import webview

from store import Store, new_guid
import sync as syncmod

APP_NAME = "闪记 FlashNote"
VERSION = "0.3.3"
EXE_NAME = "FlashNote"
CONF_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "FlashNote")
OLD_CONF_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "FlashPad2")
CONF_PATH = os.path.join(CONF_DIR, "config.json")
LOG_PATH = os.path.join(CONF_DIR, "app.log")

APP_DIR = os.path.dirname(os.path.abspath(__file__))
UI_PATH = os.path.join(APP_DIR, "ui", "index.html")
ICO_PATH = os.path.join(APP_DIR, "app.ico")


def _resolve(path: str) -> str:
    if os.path.exists(path):
        return path
    return os.path.join(getattr(sys, "_MEIPASS", APP_DIR), os.path.basename(path))


ICO_PATH = _resolve(ICO_PATH)

WIN: webview.Window | None = None
STORE: Store | None = None
SYNCER = None  # 由 sync 模块注入
HOTKEY: "HotkeyManager | None" = None
QUITTING = {"flag": False}
HIDDEN = {"flag": False}

DEFAULT_CONF = {
    "data_root": "",
    "hotkey": "alt+z",
    "theme": "auto",
    "auto_sync": False,
    "sync": {
        "url": "",
        "user": "",
        "pass": "",
        "remote_dir": "flashpad",
        "crypto": "",
        "interval": 60,
        "synced": {"Config.ini": False},
    },
}


# ---------------------------------------------------------------- utilities
def log(msg: str) -> None:
    try:
        os.makedirs(CONF_DIR, exist_ok=True)
        line = time.strftime("[%Y-%m-%d %H:%M:%S] ") + msg + "\n"
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass



def migrate_old_conf() -> None:
    """从旧目录 FlashPad2 迁移配置（改名后用户不必重填 WebDAV）。"""
    if os.path.isfile(os.path.join(CONF_DIR, "config.json")):
        return
    if not os.path.isdir(OLD_CONF_DIR):
        return
    try:
        os.makedirs(CONF_DIR, exist_ok=True)
        for fn in ("config.json", "sync_state.json"):
            src = os.path.join(OLD_CONF_DIR, fn)
            if os.path.isfile(src):
                shutil.copy2(src, os.path.join(CONF_DIR, fn))
        log("已从 FlashPad2 迁移配置文件")
    except Exception as e:
        log(f"迁移配置失败: {e}")


def load_conf() -> dict:
    conf = json.loads(json.dumps(DEFAULT_CONF))
    try:
        with open(CONF_PATH, "r", encoding="utf-8") as f:
            conf.update(json.load(f))
    except Exception:
        pass
    if not conf.get("data_root"):
        conf["data_root"] = autodetect_root() or ""
    return conf


def save_conf(conf: dict) -> None:
    os.makedirs(CONF_DIR, exist_ok=True)
    tmp = CONF_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(conf, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONF_PATH)


def autodetect_root() -> str | None:
    """找 FlashPad 数据目录。装了多个版本时，选内容最多的那个（页数优先）。"""
    home = os.path.expanduser("~")
    patterns = [
        os.path.join(home, "Downloads", "flashpad*", "FlashPad*"),
        os.path.join(home, "Downloads", "FlashPad*"),
        os.path.join(home, "Desktop", "flashpad*", "FlashPad*"),
        os.path.join(home, "Documents", "flashpad*", "FlashPad*"),
        r"D:\FlashPad*",
        r"D:\软件\FlashPad*",
    ]
    best: tuple[int, int, str] | None = None
    seen: set[str] = set()
    for pat in patterns:
        for p in glob.glob(pat):
            low = os.path.basename(p).lower()
            if "-backup-" in low or "-quarantine-" in low or low.startswith(("fp_c_", "fp_pull_", "fp_test_")):
                continue
            data = os.path.join(p, "Data")
            if not os.path.isdir(data) or p in seen:
                continue
            seen.add(p)
            try:
                names = [n for n in os.listdir(data) if n.lower().endswith(".txt")]
                pages = len(names)
                size = sum(os.path.getsize(os.path.join(data, n)) for n in names)
            except Exception:
                continue
            if best is None or (pages, size) > (best[0], best[1]):
                best = (pages, size, p)
    return best[2] if best else None


def ensure_store() -> Store | None:
    global STORE
    conf = load_conf()
    root = conf.get("data_root") or ""
    if not root or not os.path.isdir(os.path.join(root, "Data")):
        return None
    if STORE is None or os.path.abspath(STORE.root) != os.path.abspath(root):
        STORE = Store(root)
    return STORE


# -------------------------------------------------------------------- api
class Api:
    """暴露给前端的接口。返回值必须是 JSON 可序列化的。"""

    def boot(self):
        conf = load_conf()
        store = ensure_store()
        sync_conf = conf.get("sync", {})
        data = {
            "version": VERSION,
            "conf": {
                "data_root": conf.get("data_root", ""),
                "theme": conf.get("theme", "auto"),
                "auto_sync": bool(conf.get("auto_sync")),
                "hotkey": conf.get("hotkey", "alt+z"),
                "md_preview_default": bool(conf.get("md_preview_default")),
                "hotkey_display": display_hotkey(conf.get("hotkey", "alt+z")),
                "sync": {
                    "url": sync_conf.get("url", ""),
                    "user": sync_conf.get("user", ""),
                    "remote_dir": sync_conf.get("remote_dir", "flashpad"),
                    "pass": bool(sync_conf.get("pass_enc")),
                    "crypto": bool(sync_conf.get("crypto_enc")),
                },
            },
            "pages": [],
            "recycle": [],
            "sync": self.sync_status(),
            "ok": bool(store),
        }
        if store:
            for p in store.list_pages():
                data["pages"].append(
                    {
                        "id": p.pid,
                        "title": p.title,
                        "excerpt": p.excerpt,
                        "body": p.body,
                        "updated": p.mtime,
                    }
                )
            data["recycle"] = store.recycle_list()
        return data

    def ready(self, info: str = ""):
        log(f"前端就绪 {info}")
        return {"ok": True}

    def save_page(self, pid: str, title: str, body: str):
        store = ensure_store()
        if not store:
            return {"ok": False, "error": "未设置数据目录"}
        p = store.save(pid, title, body)
        return {"ok": True, "updated": p.mtime, "title": p.title, "excerpt": p.excerpt}

    def create_page(self, title: str = "新建项"):
        store = ensure_store()
        if not store:
            return {"ok": False, "error": "未设置数据目录"}
        p = store.create(title)
        return {"ok": True, "page": {"id": p.pid, "title": p.title, "excerpt": "", "body": ""}}

    def delete_page(self, pid: str):
        store = ensure_store()
        if not store:
            return {"ok": False}
        store.delete(pid)
        return {"ok": True, "recycle": store.recycle_list()}

    def restore_page(self, pid: str):
        store = ensure_store()
        if not store:
            return {"ok": False}
        ok = store.restore(pid)
        return {"ok": ok, "recycle": store.recycle_list()}

    def search(self, q: str):
        store = ensure_store()
        if not store:
            return []
        return store.search(q)

    def choose_dir(self):
        try:
            res = WIN.create_file_dialog(webview.FOLDER_DIALOG)
        except Exception:
            res = None
        if not res:
            return {"ok": False}
        path = res[0] if isinstance(res, (list, tuple)) else res
        # 允许用户选到 Data 目录本身
        if os.path.basename(os.path.normpath(path)) == "Data":
            path = os.path.dirname(os.path.normpath(path))
        if not os.path.isdir(os.path.join(path, "Data")):
            return {"ok": False, "error": "这个目录下没有 Data 文件夹，不像是 FlashPad 目录"}
        conf = load_conf()
        conf["data_root"] = path
        save_conf(conf)
        global STORE
        STORE = Store(path)
        return {"ok": True, "data_root": path}

    def open_md(self):
        """打开外部 Markdown 文件，只读返回内容。"""
        log("[open_md] 请求打开对话框")
        try:
            res = WIN.create_file_dialog(
                webview.OPEN_DIALOG, allow_multiple=False,
                file_types=("Markdown (*.md;*.markdown;*.mdown)", "文本 (*.txt)", "所有文件 (*.*)"))
        except Exception as e:
            log("[open_md] 对话框异常: " + traceback.format_exc(limit=3))
            return {"ok": False, "error": f"打开对话框失败：{e}"}
        if not res:
            log("[open_md] 用户取消或对话框没返回路径")
            return {"ok": False}
        path = res[0] if isinstance(res, (list, tuple)) else res
        log("[open_md] 选中 " + str(path))
        try:
            raw = open(path, "rb").read()
        except Exception as e:
            return {"ok": False, "error": f"读取失败：{e}"}
        text = None
        for enc in ("utf-8-sig", "utf-8", "gbk", "utf-16"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            text = raw.decode("utf-8", "replace")
        return {"ok": True, "name": os.path.basename(path), "text": text, "path": path}

    def open_external(self, url: str):
        """预览里的链接用系统浏览器打开。"""
        try:
            if url and url.lower().startswith(("http://", "https://")):
                import webbrowser
                webbrowser.open(url)
                return {"ok": True}
        except Exception:
            pass
        return {"ok": False}

    def open_data_dir(self):
        store = ensure_store()
        if store:
            subprocess.Popen(["explorer", store.root])
        return {"ok": True}

    def hide_window(self):
        do_hide()
        return {"ok": True}

    # ------------------------------------------------------------- sync
    def sync_status(self):
        if SYNCER is None:
            return {"configured": False, "state": "off", "text": "未开启同步"}
        return SYNCER.status()

    def sync_now(self):
        if SYNCER is None:
            return {"ok": False, "error": "同步未配置"}
        return SYNCER.sync_now()

    def set_sync(self, patch: dict):
        conf = load_conf()
        s = conf.setdefault("sync", {})
        for k, v in (patch or {}).items():
            if k == "pass":
                if v:
                    s["pass_enc"] = syncmod.dpapi_encrypt(v)
            elif k == "crypto":
                if v:
                    s["crypto_enc"] = syncmod.dpapi_encrypt(v)
            else:
                s[k] = v
        save_conf(conf)
        if SYNCER:
            SYNCER.reload_conf()
        return {"ok": True}

    def set_hotkey(self, spec: str):
        spec = (spec or "").strip().lower()
        if not any(k in spec for k in ("ctrl", "alt", "shift", "win")):
            return {"ok": False, "error": "至少要有 Ctrl / Alt / Shift / Win 之一"}
        mods, vk = _parse_hotkey(spec)
        if not mods or not vk:
            return {"ok": False, "error": "组合键不完整"}
        old = load_conf().get("hotkey", "alt+z")
        if HOTKEY:
            HOTKEY.set(spec)
            time.sleep(0.45)
            if not HOTKEY.ok:
                HOTKEY.set(old)
                return {"ok": False, "error": HOTKEY.error or "这个组合被占用了"}
        conf = load_conf()
        conf["hotkey"] = spec
        save_conf(conf)
        log(f"热键改为 {spec}")
        return {"ok": True, "hotkey": spec, "display": display_hotkey(spec)}

    def set_conf(self, patch: dict):
        conf = load_conf()
        for k in ("theme", "hotkey", "auto_sync", "data_root", "md_preview_default"):
            if k in (patch or {}):
                conf[k] = patch[k]
        save_conf(conf)
        if "auto_sync" in (patch or {}) and SYNCER:
            SYNCER.reload_conf()
        return {"ok": True}

    def test_sync(self):
        if SYNCER is None:
            return {"ok": False, "error": "同步未配置"}
        return SYNCER.test()

    def quit(self):
        QUITTING["flag"] = True
        if WIN:
            WIN.destroy()
        return {"ok": True}


# ------------------------------------------------------------ window logic
def do_hide() -> None:
    if WIN and not HIDDEN["flag"]:
        HIDDEN["flag"] = True
        try:
            WIN.hide()
        except Exception:
            pass


def do_show() -> None:
    if not WIN:
        return
    HIDDEN["flag"] = False
    try:
        WIN.show()
        WIN.restore()
        # 拉到前台
        hwnd = _hwnd()
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            ctypes.windll.user32.SetForegroundWindow(hwnd)
    except Exception:
        log("show 失败: " + traceback.format_exc(limit=2))


def _hwnd() -> int | None:
    try:
        native = WIN.native
        return int(native.Handle) if hasattr(native, "Handle") else None
    except Exception:
        return None


def toggle_window() -> None:
    if HIDDEN["flag"]:
        do_show()
    else:
        do_hide()


# --------------------------------------------------------------- hotkey
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
WM_HOTKEY = 0x0312


def _parse_hotkey(spec: str) -> tuple[int, int]:
    parts = [p.strip().lower() for p in (spec or "alt+z").split("+") if p.strip()]
    mods = 0
    vk = 0
    for p in parts:
        if p in ("alt",): mods |= MOD_ALT
        elif p in ("ctrl", "control"): mods |= MOD_CONTROL
        elif p in ("shift",): mods |= MOD_SHIFT
        elif p in ("win", "meta"): mods |= MOD_WIN
        elif len(p) == 1:
            vk = ord(p.upper())
        elif p.startswith("f") and p[1:].isdigit():
            vk = 0x70 + int(p[1:]) - 1
    return mods | MOD_NOREPEAT, vk or ord("Z")


HOTKEY_ID = 1
PM_REMOVE = 0x0001


def display_hotkey(spec: str) -> str:
    parts = [p.strip() for p in (spec or "").split("+") if p.strip()]
    nice = {"alt": "Alt", "ctrl": "Ctrl", "shift": "Shift", "win": "Win"}
    out = []
    for p in parts:
        k = p.lower()
        if k in nice:
            out.append(nice[k])
        elif len(p) == 1:
            out.append(p.upper())
        else:
            out.append(p.upper())
    return " + ".join(out)


class HotkeyManager:
    """全局热键。注册/注销必须在同一线程，所以用一个轮询消息循环的线程统一管。"""

    def __init__(self, spec: str):
        self.spec = spec or "alt+z"
        self.ok = False
        self.error = ""
        self._pending = threading.Event()
        self._pending.set()
        self._stop = threading.Event()
        threading.Thread(target=self._loop, daemon=True, name="hotkey").start()

    def set(self, spec: str) -> None:
        self.spec = spec or "alt+z"
        self._pending.set()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        user32 = ctypes.windll.user32
        registered = False
        msg = wt.MSG()
        while not self._stop.is_set():
            if self._pending.is_set():
                if registered:
                    user32.UnregisterHotKey(None, HOTKEY_ID)
                    registered = False
                mods, vk = _parse_hotkey(self.spec)
                if user32.RegisterHotKey(None, HOTKEY_ID, mods, vk):
                    registered, self.ok, self.error = True, True, ""
                    log(f"热键已注册 {self.spec}")
                else:
                    self.ok, self.error = False, "注册失败，可能被其他程序占用"
                    log(f"热键注册失败 {self.spec}")
                self._pending.clear()
            while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
                if msg.message == WM_HOTKEY:
                    try:
                        toggle_window()
                    except Exception:
                        log(traceback.format_exc(limit=2))
            time.sleep(0.04)


# ---------------------------------------------------------------- tray
def make_tray_image():
    """托盘用 app.ico 里 64px 那一版"""
    try:
        from PIL import Image

        im = Image.open(ICO_PATH)
        return im.resize((64, 64), Image.LANCZOS).convert("RGBA")
    except Exception:
        from PIL import Image, ImageDraw

        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([2, 2, 61, 61], radius=14, fill=(79, 70, 229, 255))
        d.rounded_rectangle([16, 14, 44, 50], radius=4, fill=(255, 255, 255, 255))
        d.rounded_rectangle([22, 32, 38, 37], radius=2, fill=(79, 70, 229, 255))
        return img


def start_tray() -> None:
    try:
        import pystray
    except Exception:
        log("pystray 不可用，跳过托盘")
        return

    def on_show(icon, item):
        do_show()

    def on_hide(icon, item):
        do_hide()

    def on_sync(icon, item):
        if SYNCER:
            threading.Thread(target=SYNCER.sync_now, daemon=True).start()

    def on_quit(icon, item):
        QUITTING["flag"] = True
        try:
            icon.stop()
        except Exception:
            pass
        if WIN:
            try:
                WIN.destroy()
            except Exception:
                pass

    menu = pystray.Menu(
        pystray.MenuItem("显示 / 隐藏", on_show, default=True),
        pystray.MenuItem("立即同步", on_sync),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("退出", on_quit),
    )
    icon = pystray.Icon("flashpad2", make_tray_image(), APP_NAME, menu)
    threading.Thread(target=icon.run, daemon=True, name="tray").start()


# ------------------------------------------------------------ single inst
def already_running() -> bool:
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW(None, False, "Global\\FlashPad2.SingleInstance")
    return kernel32.GetLastError() == 183  # ERROR_ALREADY_EXISTS


# ------------------------------------------------------------------ main
def on_closing():
    if QUITTING["flag"]:
        return True
    do_hide()
    return False  # 阻止真正关闭，收进托盘



def probe(win):
    """调试：把窗口里的真实状态打到日志里"""
    time.sleep(4)
    if "--open-settings" in sys.argv:
        try:
            win.evaluate_js("document.querySelector('#btnSettings').click()")
            time.sleep(1.2)
        except Exception:
            pass
    if "--preview-file" in sys.argv:
        # 验收用：直接把一个 .md 塞进阅读模式，跳过文件对话框
        try:
            path = sys.argv[sys.argv.index("--preview-file") + 1]
            text = open(path, "rb").read().decode("utf-8-sig", "replace")
            js = ("MD.reader = {name: %s, text: %s}; setView('reader');"
                  % (json.dumps(os.path.basename(path), ensure_ascii=False),
                     json.dumps(text, ensure_ascii=False)))
            win.evaluate_js(js)
            time.sleep(1.5)
            log("[probe] PREVIEW ok=%d chars" % len(text))
        except Exception as e:
            log("[probe] PREVIEW 失败: %s" % e)
    if "--editor-preview" in sys.argv:
        try:
            win.evaluate_js("document.querySelector('#btnPreview').click()")
            time.sleep(1.2)
        except Exception as e:
            log("[probe] EDITOR-PREVIEW 失败: %s" % e)
    for expr, tag in [
        ("document.title", "TITLE"),
        ("document.readyState", "READY"),
        ("document.body ? document.body.innerText.slice(0,120) : '(no body)'", "TEXT"),
        ("typeof window.pywebview + '|' + Object.keys(window.pywebview||{}).join(',')", "BRIDGE"),
        ("""(() => { const f=document.querySelector('.side-foot'); const sd=document.querySelector('#side');
           const l=document.querySelector('#list');
           return JSON.stringify({foot: f ? f.getBoundingClientRect() : null,
             side: sd ? sd.getBoundingClientRect() : null,
             list: l ? l.getBoundingClientRect() : null,
             footDisplay: f ? getComputedStyle(f).display : 'none',
             footText: f ? Array.prototype.join.call(f.innerText.split(String.fromCharCode(10)), "|") : '',
             footOp: f ? getComputedStyle(f).opacity + '/' + getComputedStyle(f).visibility : '',
             dpr: window.devicePixelRatio, vh: window.innerHeight, vw: window.innerWidth}); })()""", "GEOM"),
    ]:
        try:
            log(f"[probe] {tag} = {win.evaluate_js(expr)}")
        except Exception as e:
            log(f"[probe] {tag} 失败: {e}")


def main():
    if "--install" in sys.argv or "--uninstall" in sys.argv:
        import installer
        installer.cli(sys.argv)
        return

    migrate_old_conf()
    os.makedirs(CONF_DIR, exist_ok=True)
    global WIN

    if "--reset" in sys.argv:
        try:
            os.remove(CONF_PATH)
        except Exception:
            pass

    if already_running():
        print("FlashPad 2 已在运行（托盘里）")
        return

    conf = load_conf()
    save_conf(conf)

    api = Api()
    WIN = webview.create_window(
        APP_NAME,
        UI_PATH,
        js_api=api,
        width=1040,
        height=700,
        min_size=(760, 520),
        background_color="#FFFFFF",
        text_select=True,
    )
    WIN.events.closing += on_closing

    global SYNCER
    SYNCER = syncmod.SyncEngine(CONF_DIR, load_conf,
                                lambda: (ensure_store().root if ensure_store() else ""))
    SYNCER.start_auto()

    global HOTKEY
    HOTKEY = HotkeyManager(conf.get("hotkey", "alt+z"))
    start_tray()

    log(f"启动 v{VERSION} data_root={conf.get('data_root')}")
    webview.start(probe if "--probe" in sys.argv else None, args=(WIN,),
                  debug="--debug" in sys.argv, private_mode=True, icon=ICO_PATH)


if __name__ == "__main__":
    main()

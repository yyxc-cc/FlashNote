"""当前用户级安装 / 卸载：快捷方式、开机自启、卸载入口。

只用 Win32 COM（IShellLink + IPersistFile）生成 .lnk —— 手拼二进制那套
Windows 不认（IPersistFile::Load 返回 S_FALSE，双击没反应），必须让系统自己写。
"""
from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
from ctypes import POINTER, byref, c_void_p, c_uint32, c_uint16, c_ubyte, c_wchar_p
from ctypes import wintypes

APP_NAME = "KANO闪记"
EXE_NAME = "FlashNote.exe"
VERSION = "0.6.0"
LEGACY_NAMES = ("闪记 FlashNote",)
PUBLISHER = "yyxc-cc"

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
UNINST_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\FlashNote"


class GUID(ctypes.Structure):
    _fields_ = [("Data1", c_uint32), ("Data2", c_uint16), ("Data3", c_uint16),
                ("Data4", c_ubyte * 8)]


def _guid(text: str) -> GUID:
    g = GUID()
    ctypes.windll.ole32.CLSIDFromString(c_wchar_p(text), byref(g))
    return g


CLSID_SHELLLINK = _guid("{00021401-0000-0000-C000-000000000046}")
IID_SHELLLINKW = _guid("{000214F9-0000-0000-C000-000000000046}")
IID_PERSISTFILE = _guid("{0000010B-0000-0000-C000-000000000046}")

# IShellLinkW 的 vtable 偏移（前面 3 个是 IUnknown）
SL_SET_DESC, SL_SET_WORKDIR, SL_SET_SHOWCMD, SL_SET_ICON, SL_SET_PATH = 7, 9, 15, 17, 20
PF_LOAD, PF_SAVE = 5, 6   # IUnknown x3 + GetClassID + IsDirty 之后


def _cast(obj, index: int, restype, *argtypes):
    vtbl = ctypes.cast(obj, POINTER(POINTER(c_void_p))).contents
    proto = ctypes.WINFUNCTYPE(restype, c_void_p, *argtypes)
    return proto(vtbl[index])


def _hr(hr: int) -> int:
    return hr & 0xFFFFFFFF


def create_shortcut(lnk_path: str, target: str, workdir: str, desc: str = "") -> str:
    """用系统接口生成 .lnk，返回 '' 表示成功，否则是错误说明。"""
    ole32 = ctypes.windll.ole32
    ole32.CoInitialize(None)
    p = c_void_p()
    hr = _hr(ole32.CoCreateInstance(byref(CLSID_SHELLLINK), None, 1,
                                    byref(IID_SHELLLINKW), byref(p)))
    if hr != 0:
        return f"CoCreateInstance 0x{hr:08x}"

    _cast(p, SL_SET_PATH, ctypes.c_long, c_wchar_p, wintypes.DWORD)(p, target, 0)
    _cast(p, SL_SET_WORKDIR, ctypes.c_long, c_wchar_p)(p, workdir)
    if desc:
        _cast(p, SL_SET_DESC, ctypes.c_long, c_wchar_p)(p, desc)
    _cast(p, SL_SET_ICON, ctypes.c_long, c_wchar_p, ctypes.c_int)(p, target, 0)
    _cast(p, SL_SET_SHOWCMD, ctypes.c_long, ctypes.c_int)(p, 1)  # SW_SHOWNORMAL

    pf = c_void_p()
    hr = _hr(_cast(p, 0, ctypes.c_long, POINTER(GUID), POINTER(c_void_p))(
        p, byref(IID_PERSISTFILE), byref(pf)))
    if hr != 0:
        return f"QueryInterface 0x{hr:08x}"

    os.makedirs(os.path.dirname(lnk_path), exist_ok=True)
    hr = _hr(_cast(pf, PF_SAVE, ctypes.c_long, c_wchar_p, wintypes.BOOL)(pf, lnk_path, True))
    if hr != 0:
        return f"Save 0x{hr:08x}"

    # 复核：让系统把这枚 .lnk 读回来，路径对不上就算失败
    back = c_void_p()
    ole32.CoCreateInstance(byref(CLSID_SHELLLINK), None, 1, byref(IID_SHELLLINKW), byref(back))
    bpf = c_void_p()
    _cast(back, 0, ctypes.c_long, POINTER(GUID), POINTER(c_void_p))(back, byref(IID_PERSISTFILE), byref(bpf))
    if _hr(_cast(bpf, PF_LOAD, ctypes.c_long, c_wchar_p, wintypes.DWORD)(bpf, lnk_path, 0)) != 0:
        return "复核失败：系统读不回这个 .lnk"
    buf = ctypes.create_unicode_buffer(1024)
    _cast(back, 3, ctypes.c_long, c_wchar_p, ctypes.c_int, c_void_p, wintypes.DWORD)(
        back, buf, 1024, None, 0)
    if os.path.normcase(buf.value) != os.path.normcase(target):
        return f"复核失败：指向 {buf.value!r}"
    return ""


def _paths():
    install_dir = os.path.join(os.environ["LOCALAPPDATA"], "Programs", "FlashNote")
    return {
        "dir": install_dir,
        "exe": os.path.join(install_dir, EXE_NAME),
        "start_menu": os.path.join(os.environ["APPDATA"], "Microsoft", "Windows",
                                   "Start Menu", "Programs", APP_NAME + ".lnk"),
        "desktop": os.path.join(os.path.expanduser("~"), "Desktop", APP_NAME + ".lnk"),
    }


def install(source_exe: str | None = None, desktop_shortcut: bool = True) -> list[str]:
    """复制自身到 LOCALAPPDATA、建快捷方式、开机自启、写卸载入口。返回日志行。"""
    logs: list[str] = []
    P = _paths()
    os.makedirs(P["dir"], exist_ok=True)

    src = source_exe or sys.executable
    if os.path.normcase(src) != os.path.normcase(P["exe"]):
        if os.path.exists(P["exe"]):
            try:
                os.remove(P["exe"])
            except OSError:
                logs.append("旧版本正在运行，先退出再覆盖（已跳过复制）")
                return logs
        shutil.copy2(src, P["exe"])
        logs.append(f"已复制到 {P['exe']}")

    err = create_shortcut(P["start_menu"], P["exe"], P["dir"], "按下 Alt+Z 就能写的速记窗口")
    logs.append("开始菜单：" + (P["start_menu"] if not err else "失败 " + err))

    if desktop_shortcut:
        err = create_shortcut(P["desktop"], P["exe"], P["dir"], "按下 Alt+Z 就能写的速记窗口")
        logs.append("桌面图标：" + (P["desktop"] if not err else "失败 " + err))

    # 改名前的旧快捷方式顺手清掉（仍指向同一个 exe）
    legacy_dirs = (os.path.dirname(P["start_menu"]), os.path.dirname(P["desktop"]))
    for old in LEGACY_NAMES:
        for d in legacy_dirs:
            lp = os.path.join(d, old + ".lnk")
            try:
                if os.path.isfile(lp):
                    os.remove(lp)
                    logs.append("已移除旧快捷方式 " + lp)
            except OSError:
                pass

    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        winreg.SetValueEx(k, "FlashNote", 0, winreg.REG_SZ, f'"{P["exe"]}"')
    logs.append("开机自启：HKCU\\...\\Run\\FlashNote")

    size = os.path.getsize(P["exe"]) // 1024
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNINST_KEY) as k:
        winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
        winreg.SetValueEx(k, "DisplayVersion", 0, winreg.REG_SZ, VERSION)
        winreg.SetValueEx(k, "Publisher", 0, winreg.REG_SZ, PUBLISHER)
        winreg.SetValueEx(k, "DisplayIcon", 0, winreg.REG_SZ, P["exe"])
        winreg.SetValueEx(k, "InstallLocation", 0, winreg.REG_SZ, P["dir"])
        winreg.SetValueEx(k, "UninstallString", 0, winreg.REG_SZ, f'"{P["exe"]}" --uninstall')
        winreg.SetValueEx(k, "QuietUninstallString", 0, winreg.REG_SZ, f'"{P["exe"]}" --uninstall')
        winreg.SetValueEx(k, "EstimatedSize", 0, winreg.REG_DWORD, size)
        winreg.SetValueEx(k, "NoModify", 0, winreg.REG_DWORD, 1)
        winreg.SetValueEx(k, "NoRepair", 0, winreg.REG_DWORD, 1)
    logs.append("卸载入口：设置 → 应用 → " + APP_NAME)
    return logs


def uninstall() -> list[str]:
    logs: list[str] = []
    P = _paths()
    import winreg
    for p in (P["start_menu"], P["desktop"]):
        if os.path.exists(p):
            try:
                os.remove(p)
                logs.append("已删除 " + p)
            except OSError as e:
                logs.append(f"删不掉 {p}: {e}")
    for key in (UNINST_KEY,):
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
            logs.append("已移除卸载入口")
        except FileNotFoundError:
            pass
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, "FlashNote")
            logs.append("已取消开机自启")
    except FileNotFoundError:
        pass
    # 先把自己能删的都删了，确保目录里只剩正在运行的 exe
    if os.path.isdir(P["dir"]):
        shutil.rmtree(P["dir"], ignore_errors=True)

    if os.path.isdir(P["dir"]):
        # exe 删不掉自己，而且 taskkill /IM 会把当前进程一起杀掉（后面全断）。
        # 所以把收尾交给一个 detached 的 .bat：等本进程退出、文件锁释放后再删目录。
        bat = os.path.join(os.environ.get("TEMP", "."), f"flashnote_uninstall_{os.getpid()}.bat")
        try:
            with open(bat, "w", encoding="mbcs", errors="replace") as f:
                f.write("@echo off\r\n")
                f.write("ping -n 3 127.0.0.1 >nul\r\n")
                f.write(f"taskkill /IM {EXE_NAME} /F >nul 2>&1\r\n")
                f.write("ping -n 2 127.0.0.1 >nul\r\n")
                f.write(f'rmdir /s /q "{P["dir"]}" >nul 2>&1\r\n')
                f.write('del /f /q "%~f0" >nul 2>&1\r\n')
            DETACHED, NO_WINDOW = 0x00000008, 0x08000000
            subprocess.Popen(["cmd", "/c", bat], creationflags=DETACHED | NO_WINDOW,
                             close_fds=True, cwd=os.environ.get("TEMP", "."))
            logs.append("安装目录将在 2 秒后清掉（exe 不能删自己，交给后台收尾）")
        except OSError as e:
            logs.append(f"后台清理没起来（{e}），请手动删除 {P['dir']}")
    else:
        logs.append("已删除 " + P["dir"])
    logs.append("笔记数据与配置未动：%APPDATA%\\FlashNote")
    return logs


def _out(line: str) -> None:
    """窗口子系统的 exe 从「设置 → 应用」启动时没有控制台，stdout 可能是 None。"""
    try:
        print(line)
        sys.stdout.flush()
    except Exception:
        pass


def cli(argv: list[str]) -> int:
    if "--uninstall" in argv:
        for line in uninstall():
            _out(line)
        return 0
    if "--install" in argv:
        src = None
        if "--from" in argv:
            src = argv[argv.index("--from") + 1]
        for line in install(src, desktop_shortcut="--no-desktop" not in argv):
            _out(line)
        return 0
    return 1

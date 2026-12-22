"""FlashPad 2 的云同步引擎

与 flashpad_sync 的远端格式完全兼容（同样的 `_sync_meta.json`、同样的 `FPS1` 加密头），
所以以前同步上去的数据可以直接读，两边的设备也能混用。

同步的是「文件镜像」：Data/*.txt、Data.recycle/*、Config.ini，按 SHA-256 增量比对。
"""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes as wt
import hashlib
import json
import os
import threading
import time
from email.utils import parsedate_to_datetime
from urllib.parse import quote
from xml.etree import ElementTree as ET

import requests
from Cryptodome.Cipher import AES
from Cryptodome.Hash import SHA256
from Cryptodome.Protocol.KDF import PBKDF2

MAGIC = b"FPS1"
REMOTE_META = "_sync_meta.json"
SETTLE_SECONDS = 1.2
STATE_NAME = "sync_state.json"


def _log(msg: str) -> None:
    try:
        import app  # 复用主程序日志

        app.log("[sync] " + msg)
    except Exception:
        pass


# ------------------------------------------------------------------ DPAPI
class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(data: bytes) -> _DATA_BLOB:
    buf = ctypes.create_string_buffer(data, len(data))
    return _DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))


def dpapi_encrypt(text: str) -> str:
    if not text:
        return ""
    try:
        crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
        bi, bo = _blob(text.encode("utf-8")), _DATA_BLOB()
        if not crypt32.CryptProtectData(ctypes.byref(bi), None, None, None, None, 0, ctypes.byref(bo)):
            return ""
        data = ctypes.string_at(bo.pbData, bo.cbData)
        kernel32.LocalFree(bo.pbData)
        return base64.b64encode(data).decode("ascii")
    except Exception:
        return ""


def dpapi_decrypt(enc: str) -> str:
    if not enc:
        return ""
    try:
        crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
        bi, bo = _blob(base64.b64decode(enc)), _DATA_BLOB()
        if not crypt32.CryptUnprotectData(ctypes.byref(bi), None, None, None, None, 0, ctypes.byref(bo)):
            return ""
        data = ctypes.string_at(bo.pbData, bo.cbData)
        kernel32.LocalFree(bo.pbData)
        return data.decode("utf-8", "replace")
    except Exception:
        return ""


# ------------------------------------------------------------------ WebDAV
class WebDAV:
    def __init__(self, base_url: str, user: str, pwd: str, remote_dir: str = ""):
        u = (base_url or "").strip()
        if not u.endswith("/"):
            u += "/"
        if remote_dir:
            u += quote(remote_dir.strip("/"), safe="") + "/"
        self.root = u
        self.session = requests.Session()
        self.session.auth = (user, pwd)
        self.session.headers["User-Agent"] = "FlashPad2/0.1"

    def _url(self, path: str) -> str:
        return self.root + quote(path, safe="/")

    def test(self) -> tuple[bool, str]:
        try:
            r = self.session.request("PROPFIND", self.root, headers={"Depth": "0"}, timeout=20)
            if r.status_code in (207, 200):
                return True, "连接成功"
            if r.status_code == 401:
                return False, "认证失败 401：账号或应用密码不对"
            if r.status_code == 404:
                return True, "目录还不存在，同步时会自动创建"
            return False, f"HTTP {r.status_code}"
        except Exception as e:
            return False, f"连接失败：{e}"

    def mkcol(self, path: str) -> bool:
        try:
            return self.session.request("MKCOL", self._url(path), timeout=20).status_code in (201, 200, 405)
        except Exception:
            return False

    def ensure_root(self) -> None:
        try:
            r = self.session.request("PROPFIND", self.root, headers={"Depth": "0"}, timeout=20)
            if r.status_code == 404:
                self.mkcol("")
        except Exception:
            pass

    def listdir(self, path: str = "") -> dict:
        try:
            r = self.session.request(
                "PROPFIND", self._url(path),
                headers={"Depth": "1", "Content-Type": "application/xml"},
                data=b'<?xml version="1.0"?><d:propfind xmlns:d="DAV:"><d:prop>'
                     b'<d:getcontentlength/><d:getlastmodified/><d:resourcetype/></d:prop></d:propfind>',
                timeout=30,
            )
        except Exception as e:
            _log(f"PROPFIND {path} 失败 {e}")
            return {}
        if r.status_code not in (207, 200):
            return {}
        out = {}
        ns = {"d": "DAV:"}
        last = self.root.rstrip("/").split("/")[-1]
        try:
            for resp in ET.fromstring(r.content).findall("d:response", ns):
                href = resp.find("d:href", ns)
                if href is None:
                    continue
                name = requests.utils.unquote(href.text or "").rstrip("/").split("/")[-1]
                if not name or name == last or name == path.strip("/").split("/")[-1]:
                    continue
                prop = resp.find("d:propstat/d:prop", ns)
                if prop is None:
                    continue
                is_dir = prop.find("d:resourcetype/d:collection", ns) is not None
                sz = prop.find("d:getcontentlength", ns)
                mt = prop.find("d:getlastmodified", ns)
                mtime = 0.0
                if mt is not None and mt.text:
                    try:
                        mtime = parsedate_to_datetime(mt.text).timestamp()
                    except Exception:
                        pass
                out[name] = {
                    "is_dir": is_dir,
                    "size": int(sz.text) if sz is not None and sz.text else 0,
                    "mtime": mtime,
                }
        except Exception as e:
            _log(f"解析 PROPFIND 失败 {e}")
        return out

    def get(self, path: str):
        try:
            r = self.session.get(self._url(path), timeout=60)
            if r.status_code == 200:
                return r.content
        except Exception as e:
            _log(f"GET {path} 失败 {e}")
        return None

    def put(self, path: str, data: bytes) -> bool:
        try:
            code = self.session.put(self._url(path), data=data, timeout=120).status_code
            if code in (200, 201, 204):
                return True
            _log(f"PUT {path} -> HTTP {code}")
        except Exception as e:
            _log(f"PUT {path} 失败 {e}")
        return False


def derive_key(passphrase: str, salt: bytes) -> bytes:
    return PBKDF2(passphrase.encode("utf-8"), salt, dkLen=32, count=200_000,
                  hmac_hash_module=SHA256)


def encrypt_bytes(data: bytes, key: bytes) -> bytes:
    nonce = os.urandom(12)
    cipher = AES.new(key, AES.MODE_GCM, nonce=nonce)
    ct, tag = cipher.encrypt_and_digest(data)
    return MAGIC + nonce + ct + tag


def decrypt_bytes(blob: bytes, key: bytes) -> bytes:
    if blob[:4] != MAGIC:
        return blob
    nonce, ct, tag = blob[4:16], blob[16:-16], blob[-16:]
    cipher = AES.new(key, AES.MODE_GCM, nonce=nonce)
    return cipher.decrypt_and_verify(ct, tag)


# ------------------------------------------------------------------ engine
class SyncEngine:
    """把 Store 目录镜像到 WebDAV。"""

    def __init__(self, conf_dir: str, get_conf, get_root):
        self.conf_dir = conf_dir
        self.get_conf = get_conf      # () -> 完整 config dict
        self.get_root = get_root      # () -> 本地 FlashPad 目录（Data 的父目录）
        self.state_path = os.path.join(conf_dir, STATE_NAME)
        self.state = {"files": {}, "pair": "", "tomb": {}}
        self.lock = threading.Lock()
        self.ui_state = "off"
        self.last_text = "未同步"
        self._auto = None
        self._stop = threading.Event()
        self._load_state()

    # ---------------------------------------------------------- state
    def _load_state(self) -> None:
        try:
            with open(self.state_path, "r", encoding="utf-8") as f:
                self.state.update(json.load(f))
        except Exception:
            pass

    def _save_state(self) -> None:
        try:
            os.makedirs(self.conf_dir, exist_ok=True)
            tmp = self.state_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.state, f, ensure_ascii=False)
            os.replace(tmp, self.state_path)
        except Exception:
            pass

    def _pair_key(self) -> str:
        cfg = self.get_conf()
        s = cfg.get("sync", {})
        local = os.path.normcase(os.path.abspath(self.get_root() or ""))
        remote = f"{s.get('url','')}|{s.get('remote_dir','')}"
        return hashlib.sha1((local + "::" + remote).encode("utf-8")).hexdigest()

    def _ensure_pair(self) -> None:
        key = self._pair_key()
        if self.state.get("pair") != key:
            _log("目录或远端变化，重置同步状态")
            self.state = {"files": {}, "pair": key, "tomb": {}}
            self._save_state()

    # ---------------------------------------------------------- public
    def configured(self) -> bool:
        s = self.get_conf().get("sync", {})
        return bool(s.get("url") and s.get("user") and s.get("pass_enc"))

    def status(self) -> dict:
        return {
            "configured": self.configured(),
            "state": self.ui_state,
            "text": self.last_text,
        }

    def reload_conf(self) -> None:
        self._restart_auto()

    def test(self) -> dict:
        if not self.configured():
            return {"ok": False, "error": "还没填 WebDAV 地址 / 账号 / 应用密码"}
        s = self.get_conf()["sync"]
        dav = WebDAV(s["url"], s["user"], dpapi_decrypt(s.get("pass_enc", "")), s.get("remote_dir", ""))
        ok, msg = dav.test()
        return {"ok": ok, "message": msg, "error": None if ok else msg}

    def sync_now(self) -> dict:
        if not self.configured():
            return {"ok": False, "error": "同步未配置"}
        try:
            rep = self.sync()
        except Exception as e:
            self.ui_state, self.last_text = "err", "同步失败"
            _log(f"同步异常 {e}")
            return {"ok": False, "error": str(e)}
        if rep["errors"]:
            self.ui_state, self.last_text = "err", "同步失败"
            return {"ok": False, "error": rep["errors"][0], "report": rep}
        self.ui_state = "ok"
        self.last_text = "已同步 " + time.strftime("%H:%M")
        return {"ok": True, "report": rep}

    def start_auto(self) -> None:
        if self._auto and self._auto.is_alive():
            return
        self._stop.clear()

        def loop():
            while not self._stop.is_set():
                cfg = self.get_conf()
                if cfg.get("auto_sync") and self.configured():
                    try:
                        self.sync()
                    except Exception as e:
                        _log(f"自动同步失败 {e}")
                self._stop.wait(int(cfg.get("sync", {}).get("interval", 60) or 60))

        self._auto = threading.Thread(target=loop, daemon=True, name="autosync")
        self._auto.start()

    def stop_auto(self) -> None:
        self._stop.set()

    def _restart_auto(self) -> None:
        self.stop_auto()
        time.sleep(0.05)
        self.start_auto()

    def _wanted(self, name: str) -> bool:
        """哪些东西参与同步。Config.ini 默认不参与：窗口坐标、热键是每台机器的事。"""
        synced = (self.get_conf().get("sync", {}) or {}).get("synced", {}) or {}
        return bool(synced.get(name, name != "Config.ini"))

    # ---------------------------------------------------------- 文件清单
    def _local_files(self) -> dict:
        root = self.get_root()
        out = {}
        if not root:
            return out
        items = [("Data", os.path.join(root, "Data")),
                 ("Data.recycle", os.path.join(root, "Data.recycle"))]
        for name, path in items:
            if not os.path.isdir(path):
                continue
            for fn in os.listdir(path):
                if fn.startswith("."):
                    continue
                fp = os.path.join(path, fn)
                if not os.path.isfile(fp):
                    continue
                try:
                    if time.time() - os.path.getmtime(fp) < SETTLE_SECONDS:
                        continue
                    data = open(fp, "rb").read()
                except Exception:
                    continue
                out[f"{name}/{fn}"] = {
                    "abs": fp,
                    "hash": hashlib.sha256(data).hexdigest(),
                    "mtime": os.path.getmtime(fp),
                    "size": len(data),
                }
        cfg_ini = os.path.join(root, "Config.ini")
        if os.path.isfile(cfg_ini) and self._wanted("Config.ini"):
            try:
                data = open(cfg_ini, "rb").read()
                out["Config.ini"] = {
                    "abs": cfg_ini,
                    "hash": hashlib.sha256(data).hexdigest(),
                    "mtime": os.path.getmtime(cfg_ini),
                    "size": len(data),
                }
            except Exception:
                pass
        return out

    def _crypto_key(self, dav: WebDAV):
        s = self.get_conf()["sync"]
        pass_ = dpapi_decrypt(s.get("crypto_enc", ""))
        if not pass_:
            return None
        raw = dav.get(REMOTE_META)
        salt = None
        if raw:
            try:
                salt = base64.b64decode(json.loads(raw.decode("utf-8"))["salt"])
            except Exception:
                salt = None
        if salt is None:
            salt = os.urandom(16)
            dav.put(REMOTE_META, json.dumps(
                {"version": 1, "salt": base64.b64encode(salt).decode()}).encode())
        return derive_key(pass_, salt)

    def _remote_files(self, dav: WebDAV, key) -> dict:
        out = {}
        for name in ("Data", "Data.recycle"):
            for fn, info in dav.listdir(name + "/").items():
                if info["is_dir"] or fn.startswith("."):
                    continue
                raw = dav.get(f"{name}/{fn}")
                if raw is None:
                    continue
                try:
                    plain = decrypt_bytes(raw, key) if key else raw
                except Exception as e:
                    _log(f"解密失败 {name}/{fn}: {e}")
                    continue
                out[f"{name}/{fn}"] = {
                    "hash": hashlib.sha256(plain).hexdigest(),
                    "mtime": info["mtime"], "size": len(plain), "raw": plain,
                }
        raw = dav.get("Config.ini") if self._wanted("Config.ini") else None
        if raw is not None:
            try:
                plain = decrypt_bytes(raw, key) if key else raw
            except Exception:
                plain = None
            if plain:
                out["Config.ini"] = {"hash": hashlib.sha256(plain).hexdigest(),
                                     "mtime": 0.0, "size": len(plain), "raw": plain}
        return out

    # ---------------------------------------------------------- 主流程
    def sync(self, direction: str = "both") -> dict:
        with self.lock:
            self.ui_state, self.last_text = "busy", "同步中"
            rep = {"pushed": [], "pulled": [], "conflicts": [], "skipped": [], "errors": []}
            root = self.get_root()
            if not root or not os.path.isdir(os.path.join(root, "Data")):
                rep["errors"].append("本地数据目录无效")
                return rep
            s = self.get_conf()["sync"]
            dav = WebDAV(s.get("url", ""), s.get("user", ""),
                         dpapi_decrypt(s.get("pass_enc", "")), s.get("remote_dir", ""))
            dav.ensure_root()
            for n in ("Data", "Data.recycle"):
                dav.mkcol(n)
            self._ensure_pair()
            try:
                key = self._crypto_key(dav)
            except Exception as e:
                rep["errors"].append(f"加密密钥初始化失败：{e}")
                return rep

            local = self._local_files()
            remote = self._remote_files(dav, key)
            st = self.state.setdefault("files", {})

            # 换目录后的第一次同步只推不拉，避免把别的目录数据灌进来
            if not st and local and direction == "both":
                _log("首次同步，仅推送不拉取")
                direction = "push"

            tomb = self.state.setdefault("tomb", {})
            # 本地删掉的文件（上次有、这次没了）记成墓碑，免得下次同步又把它拉回来
            for rel, old_hash in list(st.items()):
                if rel not in local:
                    tomb[rel] = old_hash
                    st.pop(rel, None)
            for rel in list(tomb):
                if rel in local:
                    tomb.pop(rel, None)

            names = set(local) | set(remote)
            for rel in sorted(names):
                lf, rf = local.get(rel), remote.get(rel)
                prev = st.get(rel)
                if lf is None and rf is not None and rel in tomb:
                    # 本地主动删过，且远端还是删之前那份 —— 不要复活它
                    rep["skipped"].append(rel)
                    continue
                try:
                    if lf and not rf:
                        if direction in ("both", "push") and self._put(dav, rel, lf, key):
                            rep["pushed"].append(rel)
                            st[rel] = lf["hash"]
                        continue
                    if rf and not lf:
                        if direction in ("both", "pull") and self._get(rel, rf, root):
                            rep["pulled"].append(rel)
                            st[rel] = rf["hash"]
                        continue
                    if lf["hash"] == rf["hash"]:
                        st[rel] = lf["hash"]
                        rep["skipped"].append(rel)
                        continue
                    lchg = prev != lf["hash"]
                    rchg = prev != rf["hash"]
                    if lchg and not rchg:
                        if self._put(dav, rel, lf, key):
                            rep["pushed"].append(rel)
                            st[rel] = lf["hash"]
                    elif rchg and not lchg:
                        if self._get(rel, rf, root):
                            rep["pulled"].append(rel)
                            st[rel] = rf["hash"]
                    else:
                        # 两边都动过：时间新者胜
                        if lf["mtime"] >= rf["mtime"]:
                            if self._put(dav, rel, lf, key):
                                rep["pushed"].append(rel)
                                st[rel] = lf["hash"]
                        else:
                            if self._get(rel, rf, root):
                                rep["pulled"].append(rel)
                                st[rel] = rf["hash"]
                        rep["conflicts"].append(rel)
                except Exception as e:
                    rep["errors"].append(f"{rel}: {e}")
            self._save_state()
            _log(f"同步完成 push={len(rep['pushed'])} pull={len(rep['pulled'])} "
                 f"conflict={len(rep['conflicts'])} err={len(rep['errors'])}")
            if not rep["errors"]:
                self.ui_state = "ok"
                self.last_text = "已同步 " + time.strftime("%H:%M")
            else:
                self.ui_state, self.last_text = "err", "同步失败"
            return rep

    def _put(self, dav: WebDAV, rel: str, lf: dict, key) -> bool:
        try:
            data = open(lf["abs"], "rb").read()
        except Exception:
            return False
        if key:
            data = encrypt_bytes(data, key)
        return dav.put(rel, data)

    def _get(self, rel: str, rf: dict, root: str) -> bool:
        data = rf.get("raw")
        if data is None:
            return False
        dst = os.path.join(root, *rel.split("/"))
        try:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            tmp = dst + ".fp2sync"
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, dst)
            return True
        except Exception as e:
            _log(f"写入 {rel} 失败 {e}")
            return False

"""FlashPad 2 数据层

与 FlashPad 1.7.x 的 Data 目录 **完全兼容**：
  文件 = BOM(FF FE) + "滚动位置\r\n标题\r\n0\r\n\r\n正文"，全部 CRLF 结尾。
所以新程序可以直接打开原版的数据目录，原版也能打开新程序写的文件（不保证页序）。
"""

from __future__ import annotations

import configparser
import json
import os
import re
import shutil
import time
import uuid
from dataclasses import dataclass, field

CRLF = "\r\n"
GUID_RE = re.compile(
    r"^\{[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}\}\.txt$"
)
ORDER_NAME = ".fp2_order.json"
RECYCLE_INDEX = "index.ini"


def new_guid() -> str:
    return "{%s}" % str(uuid.uuid4()).upper()


@dataclass
class Page:
    pid: str
    title: str = "新建项"
    body: str = ""
    scroll: int = 0
    extra: int = 0
    mtime: float = 0.0
    size: int = 0

    @property
    def excerpt(self) -> str:
        for line in self.body.split("\n"):
            s = line.strip()
            if s:
                return s[:120]
        return ""


def _decode(raw: bytes) -> str:
    try:
        return raw.decode("utf-16")
    except UnicodeDecodeError:
        # 原版遇到过 utf-8 外部文件，容错
        return raw.decode("utf-8", "replace")


def parse_page(pid: str, raw: bytes) -> Page:
    text = _decode(raw)
    lines = text.split(CRLF)
    # 只砍掉分结尾产生的最后一个空串，正文末尾的空行必须保留
    if lines and lines[-1] == "":
        lines.pop()
    head = (lines + ["", "", "", ""])[:4]
    try:
        scroll = int(head[0].strip() or 0)
    except ValueError:
        scroll = 0
    try:
        extra = int(head[2].strip() or 0)
    except ValueError:
        extra = 0
    body_lines = lines[4:]
    return Page(
        pid=pid,
        title=head[1] or "新建项",
        body="\n".join(body_lines),
        scroll=scroll,
        extra=extra,
    )


def serialize_page(page: Page) -> bytes:
    """序列化回原版格式。空正文时结果固定 28 字节，与原版一致。"""
    parts = [str(int(page.scroll)), page.title, str(int(page.extra)), ""]
    body = page.body.replace("\r\n", "\n").replace("\r", "\n")
    if body:
        parts.extend(body.split("\n"))
    return (CRLF.join(parts) + CRLF).encode("utf-16")


class Store:
    """一个 FlashPad 数据目录（Data/ 与 Data.recycle/ 的父目录）。"""

    def __init__(self, root: str):
        self.root = os.path.abspath(root)
        self.data_dir = os.path.join(self.root, "Data")
        self.recycle_dir = os.path.join(self.root, "Data.recycle")
        self._order: list[str] | None = None

    # ---------------------------------------------------------------- paths
    @property
    def valid(self) -> bool:
        return os.path.isdir(self.data_dir)

    def page_path(self, pid: str) -> str:
        return os.path.join(self.data_dir, pid)

    def _ensure_dirs(self) -> None:
        os.makedirs(self.data_dir, exist_ok=True)
        os.makedirs(self.recycle_dir, exist_ok=True)

    # ----------------------------------------------------------------- order
    def _order_path(self) -> str:
        return os.path.join(self.data_dir, ORDER_NAME)

    def load_order(self) -> list[str]:
        if self._order is not None:
            return self._order
        order: list[str] = []
        try:
            with open(self._order_path(), "r", encoding="utf-8") as f:
                order = [x for x in json.load(f) if isinstance(x, str)]
        except Exception:
            order = []
        self._order = order
        return order

    def save_order(self, order: list[str]) -> None:
        self._order = list(order)
        try:
            with open(self._order_path(), "w", encoding="utf-8") as f:
                json.dump(order, f, ensure_ascii=False, indent=1)
        except Exception:
            pass

    # ------------------------------------------------------------------ read
    def list_pages(self) -> list[Page]:
        self._ensure_dirs()
        names = [n for n in os.listdir(self.data_dir) if GUID_RE.match(n)]
        pages: dict[str, Page] = {}
        for n in names:
            p = os.path.join(self.data_dir, n)
            try:
                with open(p, "rb") as f:
                    raw = f.read()
                page = parse_page(n, raw)
                st = os.stat(p)
                page.mtime = st.st_mtime
                page.size = st.st_size
                pages[n] = page
            except Exception:
                continue

        order = self.load_order()
        ordered = [pages[k] for k in order if k in pages]
        rest = [pages[k] for k in pages if k not in set(order)]
        # 新页（原版建的、或我们还没记录过的）按修改时间排到后面
        rest.sort(key=lambda x: x.mtime)
        result = ordered + rest
        if [p.pid for p in result] != order:
            self.save_order([p.pid for p in result])
        return result

    def get(self, pid: str) -> Page | None:
        p = self.page_path(pid)
        if not os.path.isfile(p):
            return None
        with open(p, "rb") as f:
            page = parse_page(pid, f.read())
        page.mtime = os.path.getmtime(p)
        page.size = os.path.getsize(p)
        return page

    # ----------------------------------------------------------------- write
    def save(self, pid: str, title: str, body: str, scroll: int | None = None) -> Page:
        self._ensure_dirs()
        old = self.get(pid)
        page = Page(
            pid=pid,
            title=title if title.strip() else "新建项",
            body=body,
            scroll=(old.scroll if old else 0) if scroll is None else int(scroll),
            extra=old.extra if old else 0,
        )
        target = self.page_path(pid)
        tmp = target + ".fp2tmp"
        with open(tmp, "wb") as f:
            f.write(serialize_page(page))
        os.replace(tmp, target)
        page.mtime = os.path.getmtime(target)
        page.size = os.path.getsize(target)
        return page

    def create(self, title: str = "新建项") -> Page:
        self._ensure_dirs()
        pid = new_guid() + ".txt"
        page = self.save(pid, title, "")
        order = self.load_order()
        order.append(pid)
        self.save_order(order)
        return page

    def rename(self, pid: str, title: str) -> None:
        old = self.get(pid)
        if old:
            self.save(pid, title, old.body)

    # --------------------------------------------------------------- recycle
    def delete(self, pid: str, hard: bool = False) -> None:
        src = self.page_path(pid)
        if not os.path.isfile(src):
            return
        page = self.get(pid)
        order = [x for x in self.load_order() if x != pid]
        self.save_order(order)
        if hard:
            os.remove(src)
            return

        self._ensure_dirs()
        dst = os.path.join(self.recycle_dir, pid)
        shutil.move(src, dst)
        self._append_recycle_index(pid, page)

    def _append_recycle_index(self, pid: str, page: Page | None) -> None:
        ini_path = os.path.join(self.recycle_dir, RECYCLE_INDEX)
        cp = configparser.ConfigParser(interpolation=None)
        cp.optionxform = str  # 保持大小写
        if os.path.isfile(ini_path):
            try:
                cp.read(ini_path, encoding="utf-8-sig")
            except Exception:
                cp = configparser.ConfigParser(interpolation=None)
                cp.optionxform = str
        if not cp.has_section("Recycle"):
            cp.add_section("Recycle")
        count = int(cp.get("Recycle", "Count", fallback="0") or 0)
        idx = count
        # 兼容原版：Item0..ItemN 递增，Count 是已用数量
        while cp.has_section(f"Item{idx}"):
            idx += 1
        sec = f"Item{idx}"
        cp.add_section(sec)
        order = self.load_order()
        cp.set(sec, "RecycleId", pid)
        cp.set(sec, "FileName", pid)
        cp.set(sec, "Title", page.title if page else "")
        cp.set(sec, "DeletedAt", time.strftime("%Y-%m-%d %H:%M:%S"))
        cp.set(sec, "OriginalIndex", str(order.index(pid)) if pid in order else "")
        cp.set("Recycle", "Count", str(idx + 1))
        with open(ini_path, "w", encoding="utf-8-sig") as f:
            cp.write(f)

    def recycle_list(self) -> list[dict]:
        ini_path = os.path.join(self.recycle_dir, RECYCLE_INDEX)
        if not os.path.isfile(ini_path):
            return []
        cp = configparser.ConfigParser(interpolation=None)
        cp.optionxform = str
        try:
            cp.read(ini_path, encoding="utf-8-sig")
        except Exception:
            return []
        items = []
        for sec in cp.sections():
            if not sec.startswith("Item"):
                continue
            items.append(
                {
                    "section": sec,
                    "pid": cp.get(sec, "RecycleId", fallback=""),
                    "title": cp.get(sec, "Title", fallback=""),
                    "deleted_at": cp.get(sec, "DeletedAt", fallback=""),
                }
            )
        items.sort(key=lambda x: x["deleted_at"], reverse=True)
        return items

    def restore(self, pid: str) -> bool:
        src = os.path.join(self.recycle_dir, pid)
        if not os.path.isfile(src):
            return False
        self._ensure_dirs()
        dst = self.page_path(pid)
        shutil.move(src, dst)
        ini_path = os.path.join(self.recycle_dir, RECYCLE_INDEX)
        if os.path.isfile(ini_path):
            cp = configparser.ConfigParser(interpolation=None)
            cp.optionxform = str
            cp.read(ini_path, encoding="utf-8-sig")
            for sec in list(cp.sections()):
                if sec.startswith("Item") and cp.get(sec, "RecycleId", fallback="") == pid:
                    cp.remove_section(sec)
            with open(ini_path, "w", encoding="utf-8-sig") as f:
                cp.write(f)
        order = self.load_order()
        if pid not in order:
            order.append(pid)
            self.save_order(order)
        return True

    # --------------------------------------------------------------- search
    def search(self, q: str, limit: int = 200) -> list[dict]:
        q = q.strip().lower()
        if not q:
            return []
        out = []
        for page in self.list_pages():
            hay = (page.title + "\n" + page.body).lower()
            pos = hay.find(q)
            if pos < 0:
                continue
            start = max(0, pos - 40)
            snippet = (page.title + "\n" + page.body)[start : pos + 80].replace("\n", " ")
            out.append({"id": page.pid, "title": page.title, "snippet": snippet})
            if len(out) >= limit:
                break
        return out

"""FlashPad 兼容数据层单元测试。"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from store import Store, parse_page, serialize_page, Page  # noqa: E402


class StoreTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = Store(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_empty_page_roundtrip_keeps_bom_and_crlf(self) -> None:
        raw = serialize_page(Page(pid="x.txt", title="", body=""))
        self.assertTrue(raw.startswith(b"\xff\xfe"))
        text = raw.decode("utf-16")
        self.assertTrue(text.endswith("\r\n"))
        page = parse_page("x.txt", raw)
        self.assertEqual(page.title, "新建项")
        self.assertEqual(page.body, "")

    def test_create_save_and_reload(self) -> None:
        page = self.store.create("第一条笔记")
        self.assertTrue(page.pid.endswith(".txt"))
        self.store.save(page.pid, "标题", "第一行\n- 列表项\n\n最后一行")
        loaded = self.store.get(page.pid)
        assert loaded is not None
        self.assertEqual(loaded.title, "标题")
        self.assertEqual(loaded.body, "第一行\n- 列表项\n\n最后一行")
        self.assertEqual(loaded.scroll, 0)

        # 重新构造 Store（模拟重启）后仍按保存顺序读出
        reopened = Store(self._tmp.name)
        pages = reopened.list_pages()
        self.assertEqual([p.pid for p in pages], [page.pid])
        self.assertEqual(pages[0].title, "标题")

    def test_recycle_and_restore(self) -> None:
        page = self.store.create("待删除")
        self.store.save(page.pid, "待删除", "正文内容")
        self.store.delete(page.pid)

        self.assertIsNone(self.store.get(page.pid))
        recycle = self.store.recycle_list()
        self.assertEqual(len(recycle), 1)
        self.assertEqual(recycle[0]["title"], "待删除")

        self.assertTrue(self.store.restore(page.pid))
        restored = self.store.get(page.pid)
        assert restored is not None
        self.assertEqual(restored.title, "待删除")
        self.assertEqual(self.store.recycle_list(), [])

    def test_search_matches_title_and_body(self) -> None:
        a = self.store.create("菜谱")
        self.store.save(a.pid, "菜谱", "番茄炒蛋要加一点糖")
        b = self.store.create("会议记录")
        self.store.save(b.pid, "会议记录", "下周一同步进度")

        hits = self.store.search("番茄")
        self.assertEqual([h["id"] for h in hits], [a.pid])
        self.assertEqual(self.store.search("  "), [])

    def test_order_survives_rename_and_reorder(self) -> None:
        p1 = self.store.create("A")
        p2 = self.store.create("B")
        self.assertEqual([p.pid for p in self.store.list_pages()], [p1.pid, p2.pid])

        self.store.save_order([p2.pid, p1.pid])
        pages = Store(self._tmp.name).list_pages()
        self.assertEqual([p.pid for p in pages], [p2.pid, p1.pid])


if __name__ == "__main__":
    unittest.main()
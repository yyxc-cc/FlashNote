"""同步加密基础逻辑单元测试。"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sync import (  # noqa: E402
    MAGIC,
    decrypt_bytes,
    derive_key,
    encrypt_bytes,
)


class SyncCryptoTest(unittest.TestCase):
    def test_derive_key_is_deterministic_and_salted(self) -> None:
        salt = b"0123456789abcdef"
        k1 = derive_key("correct horse battery staple", salt)
        k2 = derive_key("correct horse battery staple", salt)
        k3 = derive_key("correct horse battery staple", b"fedcba9876543210")
        self.assertEqual(len(k1), 32)
        self.assertEqual(k1, k2)
        self.assertNotEqual(k1, k3)

    def test_encrypt_roundtrip_and_wire_format(self) -> None:
        key = derive_key("passphrase", os.urandom(16))
        plaintext = "你好，FlashNote！\n- item 1\n- item 2".encode("utf-8")
        blob = encrypt_bytes(plaintext, key)
        self.assertTrue(blob.startswith(MAGIC))
        self.assertEqual(len(blob), len(plaintext) + 4 + 12 + 16)
        self.assertEqual(decrypt_bytes(blob, key), plaintext)

    def test_ciphertext_differs_each_time(self) -> None:
        key = derive_key("passphrase", os.urandom(16))
        a = encrypt_bytes(b"same content", key)
        b = encrypt_bytes(b"same content", key)
        self.assertNotEqual(a, b)

    def test_decrypt_plaintext_passthrough(self) -> None:
        # 远端没有 FPS1 头的旧数据按明文原样返回，保持兼容
        self.assertEqual(decrypt_bytes(b"plain text", b"k" * 32), b"plain text")

    def test_wrong_key_raises(self) -> None:
        key = derive_key("right", os.urandom(16))
        wrong = derive_key("wrong", os.urandom(16))
        blob = encrypt_bytes(b"secret", key)
        with self.assertRaises(Exception):
            decrypt_bytes(blob, wrong)


if __name__ == "__main__":
    unittest.main()
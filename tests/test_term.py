"""Testes do conversor imagem -> terminal (não precisam de GPU nem de som)."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pulso.term import GLYPH, GLYPH_N, Terminal  # noqa: E402


class Fake(Terminal):
    def __init__(self):
        self.prev, self.bytes, self.sent = None, 0, b""

    def write(self, data):
        self.sent = bytes(data)


class TermTest(unittest.TestCase):
    def test_glyphs(self):
        chars = [bytes(GLYPH[i][:GLYPH_N[i]]).decode() for i in range(64)]
        self.assertEqual(len(set(chars)), 64)
        self.assertEqual((chars[0], chars[21], chars[42], chars[63]), (" ", "▌", "▐", "█"))
        self.assertEqual((chars[1], chars[62]), ("\U0001FB00", "\U0001FB3B"))

    def test_half_cell(self):
        img = np.zeros((3, 2, 3), np.uint8)
        img[:, 0] = (255, 0, 0)
        t = Fake(); t.frame(img, [])
        self.assertIn(b"\x1b[001;001H\x1b[38;2;255;000;000m\x1b[48;2;000;000;000m" + "▌".encode(), t.sent)

    def test_only_sends_changes(self):
        img = np.zeros((9, 20, 3), np.uint8)
        t = Fake(); t.frame(img, [])
        t.sent = b""; t.frame(img, [])
        self.assertEqual(t.sent, b"")
        img[3:6, 8:10] = 200
        t.frame(img, [])
        self.assertEqual(t.sent.count(b"H"), 1)
        self.assertIn(b"\x1b[002;005H", t.sent)

    def test_text(self):
        t = Fake(); t.frame(np.zeros((12, 60, 3), np.uint8), ["olá 音楽"])
        self.assertIn("olá", t.sent.decode())
        self.assertIn("音楽", t.sent.decode())


if __name__ == "__main__":
    unittest.main()

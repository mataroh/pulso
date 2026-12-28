"""Saida no terminal: cada caractere vira 2x3 pixels (sextantes Unicode) com duas cores."""
import fcntl, os, select, struct, sys, termios, time, unicodedata
import numpy as np


def _glyphs():
    b, n = np.zeros((64, 4), np.uint8), np.zeros(64, np.uint8)
    for i in range(64):
        c = {0: " ", 21: "▌", 42: "▐", 63: "█"}.get(i) or chr(0x1FB00 + i - 1 - (i > 21) - (i > 42))
        e = c.encode(); b[i, :len(e)] = list(e); n[i] = len(e)
    return b, n


GLYPH, GLYPH_N = _glyphs()
DIGITS = np.array([list(b"%03d" % i) for i in range(1000)], np.uint8)
MOVE = np.frombuffer(b"\x1b[000;000H", np.uint8)
FG = np.frombuffer(b"\x1b[38;2;000;000;000m", np.uint8)
BG = np.frombuffer(b"\x1b[48;2;000;000;000m", np.uint8)
KEYS = {b"A": 0x40000052, b"B": 0x40000051, b"C": 0x4000004F, b"D": 0x40000050}


class TermText:
    """Mesma interface do Text da janela, mas com letras de verdade do terminal."""
    def __init__(self):
        self.until = 0.; self.alpha = 0.; self.lines = []
        self.tex = None; self.size = (1., 1.)

    def show(self, big, small, now, secs, h):
        self.lines = ([big] if big else []) + small.split("\n")
        self.until = now + secs


class Terminal:
    def __init__(self):
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            sys.exit("pulso: preciso de um terminal (ou usa: pulso --janela)")
        self.fd, self.out = sys.stdin.fileno(), sys.stdout.fileno()
        self.old = None
        self.prev = None
        self.bytes = 0

    def open(self):
        self.old = termios.tcgetattr(self.fd)
        a = termios.tcgetattr(self.fd)
        a[3] &= ~(termios.ICANON | termios.ECHO)
        a[6][termios.VMIN], a[6][termios.VTIME] = 1, 0
        a[6][termios.VSUSP] = b"\0"             # ctrl+z deixaria a tela baguncada
        termios.tcsetattr(self.fd, termios.TCSADRAIN, a)
        self.write(b"\x1b[?1049h\x1b[?25l\x1b[?7l\x1b]0;pulso\x07\x1b[2J")

    def close(self):
        if self.old:
            try:
                self.write(b"\x1b[0m\x1b[?2026l\x1b[?7h\x1b[?25h\x1b[?1049l")
                termios.tcsetattr(self.fd, termios.TCSAFLUSH, self.old)
            except (OSError, termios.error):
                pass                            # terminal ja foi fechado
            self.old = None

    def write(self, data):
        data = memoryview(data)
        self.bytes += len(data)
        while data:
            data = data[os.write(self.out, data):]

    def size(self):
        """colunas, linhas, proporcao altura/largura da celula"""
        r, c, x, y = struct.unpack("4H", fcntl.ioctl(self.out, termios.TIOCGWINSZ, bytes(8)))
        r, c = min(r or 24, 999), min(c or 80, 999)
        ratio = (y / r) / (x / c) if x and y else 2.
        return c, r, min(3., max(1.2, ratio))

    def keys(self):
        out = []
        while select.select([self.fd], [], [], 0)[0]:
            d = os.read(self.fd, 256)
            if not d:
                return [ord("q")]
            i = 0
            while i < len(d):
                if d[i] == 27 and d[i + 1:i + 2] in (b"[", b"O"):
                    j = i + 2
                    while j < len(d) and not 0x40 <= d[j] <= 0x7E:
                        j += 1
                    if d[i + 2:j + 1] in KEYS:
                        out.append(KEYS[d[i + 2:j + 1]])
                    i = j + 1
                else:
                    out.append(ord(chr(d[i]).lower())); i += 1
        return out

    def frame(self, img, lines):
        """img: (linhas*3, colunas*2, 3) uint8, de cima pra baixo"""
        H, W = img.shape[0] // 3, img.shape[1] // 2
        p = img.reshape(H, 3, W, 2, 3).transpose(0, 2, 1, 3, 4).reshape(H, W, 6, 3).astype(np.float32)
        lum = p @ np.array([.35, .5, .15], np.float32)
        lo, hi = lum.min(2), lum.max(2)
        on = lum > ((lo + hi) / 2)[..., None]
        on &= (hi - lo > 5)[..., None]
        n = on.sum(2)[..., None]
        s = (p * on[..., None]).sum(2)
        bg = (p.sum(2) - s) / (6 - n)
        fg = np.where(n > 0, s / np.maximum(n, 1), bg)
        code = on @ (1 << np.arange(6))
        ch, cn = GLYPH[code], GLYPH_N[code]
        fg, bg = np.rint(fg).astype(np.int16), np.rint(bg).astype(np.int16)

        for k, line in enumerate(lines):
            y, x = H - 1 - len(lines) + k, 3
            if y < 0:
                continue
            for c in unicodedata.normalize("NFC", line):
                if unicodedata.combining(c) or not c.isprintable():
                    continue
                w = 2 if unicodedata.east_asian_width(c) in "WF" else 1
                if x + w > W - 1:
                    break
                e = c.encode()
                ch[y, x, :len(e)] = list(e); cn[y, x] = len(e)
                if w == 2:
                    cn[y, x + 1] = 0
                bg[y, x:x + w] = bg[y, x:x + w] * .35
                fg[y, x:x + w] = 255 if k == 0 else 205
                x += w

        # so manda o que mudou de verdade
        ch[np.arange(4) >= cn[..., None]] = 0
        if self.prev is None or self.prev[0].shape != ch.shape:
            dirty = np.ones((H, W), bool)
            self.prev = [ch.copy(), fg.copy(), bg.copy()]
        else:
            pc, pf, pb = self.prev
            dirty = (pc != ch).any(2) | (np.abs(pb - bg).max(2) > 3) | (
                (np.abs(pf - fg).max(2) > 3) & (code + cn != 1))
            pc[dirty], pf[dirty], pb[dirty] = ch[dirty], fg[dirty], bg[dirty]
        ys, xs = np.nonzero(dirty)
        if not len(ys):
            return
        c_, f_, b_, n_ = ch[ys, xs], fg[ys, xs], bg[ys, xs], cn[ys, xs]
        m = len(ys)
        jump, nf, nb = np.ones(m, bool), np.ones(m, bool), np.ones(m, bool)
        jump[1:] = (ys[1:] != ys[:-1]) | (xs[1:] != xs[:-1] + 1)
        nf[1:] = (f_[1:] != f_[:-1]).any(1)
        nb[1:] = (b_[1:] != b_[:-1]).any(1)
        a, b, c = len(MOVE), len(FG), len(BG)
        rec = np.empty((m, a + b + c + 4), np.uint8)
        rec[:, :a] = MOVE; rec[:, 2:5] = DIGITS[ys + 1]; rec[:, 6:9] = DIGITS[xs + 1]
        for o, t, v in ((a, FG, f_), (a + b, BG, b_)):
            rec[:, o:o + b] = t
            for i in range(3):
                rec[:, o + 7 + 4 * i:o + 10 + 4 * i] = DIGITS[v[:, i]]
        rec[:, a + b + c:] = c_
        keep = np.empty(rec.shape, bool)
        keep[:, :a] = jump[:, None]
        keep[:, a:a + b] = nf[:, None]
        keep[:, a + b:a + b + c] = nb[:, None]
        keep[:, a + b + c:] = np.arange(4) < n_[:, None]
        self.write(b"\x1b[?2026h" + rec[keep].tobytes() + b"\x1b[?2026l")

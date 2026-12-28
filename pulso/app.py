"""pulso - visualizador de música no terminal, desenhado na GPU (PipeWire + SDL2 + OpenGL)."""
import argparse, atexit, colorsys, ctypes as C, io, math, os, signal, subprocess, sys, threading, time
import urllib.parse, urllib.request
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from .term import Terminal, TermText
from .shaders import VERT, COMMON, SCENES, DOWN, UP, FINAL

SPEED = {2: 24}     # linhas de historico por segundo em cada cena (padrao 60); menor = mais devagar
RATE, BANDS, HIST, WAVE = 48000, 128, 256, 1024
PALETTES = [
    ("capa do álbum", None),
    ("neon",    [(1.0, .10, .55), (.45, .15, 1.0), (.05, .80, 1.0)]),
    ("brasa",   [(1.0, .75, .15), (1.0, .25, .05), (.70, .02, .25)]),
    ("aurora",  [(.10, 1.0, .55), (.05, .55, .95), (.60, .15, .95)]),
    ("ácido",   [(.75, 1.0, .05), (.05, .95, .45), (.95, .05, .80)]),
    ("gelo",    [(.85, .97, 1.0), (.20, .60, 1.0), (.12, .15, .75)]),
]
HELP_TERM = ("1–5 / espaço  cena    C  cores    A  troca automática\n"
             "setas  sensibilidade    T  música    Q  sair")
HELP = ("1–5 / espaço  cena      C  cores      F  tela cheia\n"
        "setas  sensibilidade      A  troca automática      T  música      Q  sair")


# ---------------------------------------------------------------- audio
class Audio:
    """Captura o que sai na caixa de som padrao."""
    def __init__(self, demo=False):
        self.buf = np.zeros((16384, 2), np.float32)
        self.pos = 0
        self.lock = threading.Lock()
        self.proc = None
        self.alive = True
        self.demo = demo
        if not demo:
            threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        cmd = ["pw-record", "-P", "{ stream.capture.sink=true node.name=pulso }", "--raw",
               "--rate", str(RATE), "--channels", "2", "--format", "f32", "--latency", "10ms", "-"]
        while self.alive:
            try:
                self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            except OSError as e:
                print("pulso: não consegui abrir o pw-record:", e, file=sys.stderr)
                return
            rest = b""
            while self.alive:
                d = os.read(self.proc.stdout.fileno(), 65536)
                if not d:
                    break
                d = rest + d
                n = len(d) // 8 * 8
                rest = d[n:]
                if n:
                    self.push(np.frombuffer(d[:n], np.float32).reshape(-1, 2))
            self.proc.wait()
            if self.alive:
                time.sleep(1)

    def push(self, a):
        a = np.nan_to_num(a[-len(self.buf):])
        with self.lock:
            idx = (self.pos + np.arange(len(a))) % len(self.buf)
            self.buf[idx] = a
            self.pos = (self.pos + len(a)) % len(self.buf)

    def last(self, n):
        with self.lock:
            return self.buf[(self.pos - n + np.arange(n)) % len(self.buf)]

    def synth(self, t, dt):
        """Musica falsa pro modo --demo."""
        n = max(1, int(dt * RATE))
        x = t + np.arange(n) / RATE
        b = x % .5
        s = .7 * np.sin(2 * np.pi * (50 * b + 6 * (1 - np.exp(-b * 25)))) * np.exp(-b * 9)
        note = np.array([110, 131, 165, 98])[(x // 1).astype(int) % 4]
        for k in range(1, 14):
            s += .16 / k * np.sin(2 * np.pi * note * k * x + k) * (.6 + .4 * np.sin(x * 2 + k))
        for i, f in enumerate((880, 1320, 1760, 2640)):
            s += .06 * np.sin(2 * np.pi * f * x) * (np.sin(x * (3 + i)) > 0)
        h = np.random.randn(n) * .12 * np.exp(-(x % .25) * 30)
        self.push(np.stack([s + h, s * .9 - h], 1).astype(np.float32) * .6)

    def close(self):
        self.alive = False
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()


class Analyzer:
    def __init__(self):
        f = np.geomspace(38, 15000, BANDS + 1)
        self.fc = np.sqrt(f[1:] * f[:-1])
        self.wins = {n: np.hanning(n).astype(np.float32) for n in (8192, 2048)}
        self.edges = {n: f * n / RATE for n in self.wins}
        self.tilt = 3.6 * np.log2(self.fc / 1000)   # musica cai ~ -3..4 dB/oitava
        self.mix = np.clip((np.log2(self.fc) - np.log2(220)) / 1.2, 0, 1)
        self.v = np.zeros(BANDS); self.vel = np.zeros(BANDS)
        self.pk = np.zeros(BANDS); self.hold = np.zeros(BANDS)
        self.ref = -30.
        self.wpk = .1
        self.sens = 1.
        self.bass = self.mid = self.treb = self.beat = 0.
        self.prev_low = self.flux_avg = 0.
        self.last_beat = 0.
        self.level = 0.

    def spec(self, mono, n):
        w = self.wins[n]
        m = np.abs(np.fft.rfft(mono[-n:] * w)) * 2 / w.sum()
        e = self.edges[n]
        out = np.interp((e[1:] + e[:-1]) / 2, np.arange(len(m)), m)
        lo, hi = np.ceil(e[:-1]).astype(int), np.floor(e[1:]).astype(int)
        for i in np.nonzero(hi >= lo)[0]:
            out[i] = max(out[i], m[lo[i]:hi[i] + 1].max())
        return out

    def update(self, st, now, dt):
        mono = st.mean(1)
        a = self.spec(mono, 8192) * (1 - self.mix) + self.spec(mono, 2048) * self.mix
        db = 20 * np.log10(a + 1e-7) + self.tilt
        top = np.percentile(db, 97)
        # ganho automatico: sobe rapido, desce devagar
        k = 6. if top > self.ref else .12
        self.ref = max(-58., self.ref + (top - self.ref) * (1 - math.exp(-dt * k)))
        x = np.clip((db - (self.ref - 34)) / 38, 0, 1.15) ** 1.7 * self.sens
        if top < -72:
            x[:] = 0
        x = np.convolve(np.pad(x, 1, "edge"), (.2, .6, .2), "valid")
        x = np.minimum(x, 1.15)

        up = x > self.v
        self.v[up] += (x[up] - self.v[up]) * (1 - math.exp(-dt * 38))
        self.vel[up] = 0
        dn = ~up
        self.vel[dn] += 5.5 * dt
        self.v[dn] = np.maximum(x[dn], self.v[dn] - self.vel[dn] * dt)

        new = self.v >= self.pk
        self.pk[new] = self.v[new]; self.hold[new] = .35
        self.hold -= dt
        fall = self.hold < 0
        self.pk[fall] = np.maximum(self.v[fall], self.pk[fall] + self.hold[fall] * dt * 2.2)

        low = x[self.fc < 130].mean()
        flux = max(0., low - self.prev_low)
        self.prev_low += (low - self.prev_low) * (1 - math.exp(-dt * 18))
        self.flux_avg += (flux - self.flux_avg) * (1 - math.exp(-dt * 1.2))
        self.beat *= math.exp(-dt * 5.5)
        hit = flux > max(.10, self.flux_avg * 2.2) and now - self.last_beat > .24
        if hit:
            self.last_beat = now
            self.beat = 1.
        self.bass = float(self.v[self.fc < 160].mean())
        self.mid = float(self.v[(self.fc >= 160) & (self.fc < 2500)].mean())
        self.treb = float(self.v[self.fc >= 2500].mean())
        self.level = .5 * self.bass + .35 * self.mid + .15 * self.treb

        # onda: trava no cruzamento por zero pra nao tremer
        w = mono[-4096:]
        z = np.nonzero((w[:1500] <= 0) & (w[1:1501] > 0))[0]
        s = int(z[0]) if len(z) else 0
        seg = st[-4096:][s:s + 2048:2]
        p = float(np.abs(seg).max())
        self.wpk = max(p, self.wpk * math.exp(-dt * .5), .01)
        return hit, (seg / self.wpk * min(1.4, .4 + self.sens * .6)).astype(np.float32)


# ---------------------------------------------------------------- musica atual (MPRIS)
class NowPlaying(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.track = None       # (titulo, artista)
        self.colors = None
        self.start()

    def run(self):
        try:
            from gi.repository import Gio, GLib
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except Exception:
            return

        def call(dest, path, iface, meth, args=None):
            return bus.call_sync(dest, path, iface, meth, args, None, 0, 800, None).unpack()

        art_seen = None
        while True:
            try:
                names = call("org.freedesktop.DBus", "/org/freedesktop/DBus",
                             "org.freedesktop.DBus", "ListNames")[0]
                for n in names:
                    if not n.startswith("org.mpris.MediaPlayer2.") or n.endswith("playerctld"):
                        continue
                    try:
                        p = call(n, "/org/mpris/MediaPlayer2", "org.freedesktop.DBus.Properties",
                                 "GetAll", GLib.Variant("(s)", ("org.mpris.MediaPlayer2.Player",)))[0]
                    except GLib.Error:
                        continue
                    if p.get("PlaybackStatus") != "Playing":
                        continue
                    m = p.get("Metadata", {})
                    title = m.get("xesam:title") or ""
                    artist = m.get("xesam:artist") or ""
                    if not isinstance(artist, str):
                        artist = ", ".join(artist)
                    art = m.get("mpris:artUrl") or ""
                    if art != art_seen:
                        art_seen = art
                        self.colors = self.extract(art) if art else None
                    if title:
                        self.track = (title, artist)
                    break
            except Exception:
                pass
            time.sleep(1.5)

    @staticmethod
    def extract(url):
        try:
            if url.startswith("file://"):
                f = urllib.parse.unquote(urllib.parse.urlparse(url).path)
            elif url.startswith("https://"):
                with urllib.request.urlopen(url, timeout=6) as r:
                    f = io.BytesIO(r.read(8 << 20))
            else:
                return None
            im = Image.open(f).convert("RGB").resize((72, 72))
            q = im.quantize(14)
            pal = np.array(q.getpalette()[:42]).reshape(-1, 3) / 255
            cand = []
            for cnt, i in q.getcolors():
                h, s, v = colorsys.rgb_to_hsv(*pal[i])
                if s > .18 and v > .15:
                    cand.append((s * v * cnt ** .4, h, s))
            cand.sort(reverse=True)
            out = []
            for _, h, s in cand:
                if all(min(abs(h - o), 1 - abs(h - o)) > .07 for o, _ in out):
                    out.append((h, s))
                if len(out) == 3:
                    break
            if not out:
                return None
            while len(out) < 3:           # capa monocromatica: varia em volta do tom
                h, s = out[0]
                out.append(((h + (.09 if len(out) == 1 else -.09)) % 1, s))
            return [colorsys.hsv_to_rgb(h, min(1, .45 + s * .6), 1) for h, s in out]
        except Exception:
            return None


# ---------------------------------------------------------------- SDL / GL via ctypes
sdl = C.CDLL("libSDL2-2.0.so.0")
for n in ("SDL_CreateWindow", "SDL_GL_CreateContext", "SDL_GL_GetProcAddress"):
    getattr(sdl, n).restype = C.c_void_p
sdl.SDL_GetError.restype = C.c_char_p
sdl.SDL_CreateWindow.argtypes = [C.c_char_p] + [C.c_int] * 4 + [C.c_uint32]
sdl.SDL_GL_CreateContext.argtypes = sdl.SDL_GL_SwapWindow.argtypes = [C.c_void_p]
sdl.SDL_DestroyWindow.argtypes = sdl.SDL_GL_DeleteContext.argtypes = [C.c_void_p]
sdl.SDL_GL_GetProcAddress.argtypes = [C.c_char_p]
sdl.SDL_GL_GetDrawableSize.argtypes = [C.c_void_p, C.POINTER(C.c_int), C.POINTER(C.c_int)]
sdl.SDL_SetWindowFullscreen.argtypes = [C.c_void_p, C.c_uint32]
sdl.SDL_PollEvent.argtypes = [C.c_void_p]
sdl.SDL_SetHint.argtypes = [C.c_char_p, C.c_char_p]

I, U, F, V, S = C.c_int, C.c_uint, C.c_float, C.c_void_p, C.c_char_p
PROTO = dict(
    CreateShader=(U, U), ShaderSource=(None, U, I, C.POINTER(S), V), CompileShader=(None, U),
    GetShaderiv=(None, U, U, V), GetShaderInfoLog=(None, U, I, V, V), CreateProgram=(U,),
    AttachShader=(None, U, U), LinkProgram=(None, U), GetProgramiv=(None, U, U, V),
    GetProgramInfoLog=(None, U, I, V, V), UseProgram=(None, U), GetUniformLocation=(I, U, S),
    Uniform1i=(None, I, I), Uniform1f=(None, I, F), Uniform2f=(None, I, F, F),
    Uniform3f=(None, I, F, F, F), GenVertexArrays=(None, I, V), BindVertexArray=(None, U),
    DrawArrays=(None, U, I, I), GenTextures=(None, I, V), DeleteTextures=(None, I, V),
    BindTexture=(None, U, U), ActiveTexture=(None, U), TexParameteri=(None, U, U, I),
    TexImage2D=(None, U, I, I, I, I, I, U, U, V),
    TexSubImage2D=(None, U, I, I, I, I, I, U, U, V), PixelStorei=(None, U, I),
    GenFramebuffers=(None, I, V), DeleteFramebuffers=(None, I, V), BindFramebuffer=(None, U, U),
    FramebufferTexture2D=(None, U, U, U, U, I), Viewport=(None, I, I, I, I), Enable=(None, U),
    Disable=(None, U), BlendFunc=(None, U, U), ClearColor=(None, F, F, F, F), Clear=(None, U),
    ReadPixels=(None, I, I, I, I, U, U, V), Finish=(None,))


class GL:
    def load(self):
        for n, (res, *args) in PROTO.items():
            p = sdl.SDL_GL_GetProcAddress(b"gl" + n.encode())
            if not p:
                sys.exit("pulso: falta gl" + n)
            setattr(self, n, C.CFUNCTYPE(res, *args)(p))


gl = GL()
T2D, FB = 0x0DE1, 0x8D40
RGBA, RED, RG, FLOAT, UBYTE = 0x1908, 0x1903, 0x8227, 0x1406, 0x1401
RGBA8, RGBA16F, RG32F = 0x8058, 0x881A, 0x8230


def gen(fn):
    x = U(); fn(1, C.byref(x)); return x.value


def make_tex(w, h, ifmt, fmt, typ, data=None, repeat_y=False):
    t = gen(gl.GenTextures)
    gl.BindTexture(T2D, t)
    gl.TexImage2D(T2D, 0, ifmt, w, h, 0, fmt, typ, data)
    for k, v in ((0x2801, 0x2601), (0x2800, 0x2601), (0x2802, 0x812F),
                 (0x2803, 0x2901 if repeat_y else 0x812F)):
        gl.TexParameteri(T2D, k, v)
    return t


class Target:
    def __init__(self, w, h):
        self.w, self.h = max(1, w), max(1, h)
        self.tex = make_tex(self.w, self.h, RGBA16F, RGBA, FLOAT)
        self.fbo = gen(gl.GenFramebuffers)
        gl.BindFramebuffer(FB, self.fbo)
        gl.FramebufferTexture2D(FB, 0x8CE0, T2D, self.tex, 0)
        self.clear()

    def bind(self):
        gl.BindFramebuffer(FB, self.fbo); gl.Viewport(0, 0, self.w, self.h)

    def clear(self):
        self.bind(); gl.ClearColor(0, 0, 0, 1); gl.Clear(0x4000)

    def free(self):
        gl.DeleteFramebuffers(1, C.byref(U(self.fbo))); gl.DeleteTextures(1, C.byref(U(self.tex)))


class Program:
    def __init__(self, name, frag):
        self.id = gl.CreateProgram()
        for kind, src in ((0x8B31, VERT), (0x8B30, frag)):
            s = gl.CreateShader(kind)
            gl.ShaderSource(s, 1, C.byref(S(src.encode())), None)
            gl.CompileShader(s)
            self.check(name, s, gl.GetShaderiv, 0x8B81, gl.GetShaderInfoLog)
            gl.AttachShader(self.id, s)
        gl.LinkProgram(self.id)
        self.check(name, self.id, gl.GetProgramiv, 0x8B82, gl.GetProgramInfoLog)
        self.loc = {}

    @staticmethod
    def check(name, obj, get, what, log):
        ok = I(); get(obj, what, C.byref(ok))
        if not ok.value:
            b = C.create_string_buffer(8192); log(obj, 8192, None, b)
            sys.exit(f"pulso: erro no shader {name}:\n{b.value.decode()}")

    def draw(self, texs=(), **u):
        gl.UseProgram(self.id)
        for i, (n, t) in enumerate(texs):
            gl.ActiveTexture(0x84C0 + i); gl.BindTexture(T2D, t)
            u[n] = i
        for n, v in u.items():
            if n not in self.loc:
                self.loc[n] = gl.GetUniformLocation(self.id, n.encode())
            l = self.loc[n]
            if l < 0: continue
            if isinstance(v, int): gl.Uniform1i(l, v)
            elif isinstance(v, float): gl.Uniform1f(l, v)
            elif len(v) == 2: gl.Uniform2f(l, *v)
            else: gl.Uniform3f(l, *v)
        gl.DrawArrays(4, 0, 3)


# ---------------------------------------------------------------- texto
def font(size, bold):
    try:
        f = subprocess.run(["fc-match", "-f", "%{file}", "Ubuntu:" + ("bold" if bold else "regular")],
                           capture_output=True, text=True, timeout=3).stdout
        return ImageFont.truetype(f, size)
    except Exception:
        return ImageFont.load_default(size)


class Text:
    def __init__(self):
        self.tex = make_tex(1, 1, RGBA8, RGBA, UBYTE, bytes(4))
        self.size = (1., 1.)
        self.until = 0.; self.alpha = 0.
        self.fonts = {}

    def show(self, big, small, now, secs, h):
        k = max(.6, h / 1080)
        if k not in self.fonts:
            self.fonts[k] = font(int(40 * k), True), font(int(23 * k), False)
        fb, fs = self.fonts[k]
        if len(big) > 60: big = big[:58] + "…"
        if len(small) > 200: small = small[:198] + "…"
        d = ImageDraw.Draw(Image.new("L", (1, 1)))
        b1, b2 = d.textbbox((0, 0), big, fb), d.multiline_textbbox((0, 0), small, fs, spacing=8)
        gap = int(54 * k) if big else 0
        w, h2 = int(max(b1[2], b2[2])) + 8, gap + int(b2[3]) + 12
        im = Image.new("L", (w, h2))
        d = ImageDraw.Draw(im)
        d.text((2, 0), big, 255, fb)
        d.multiline_text((2, gap), small, 185, fs, spacing=8)
        a = np.repeat(np.asarray(im)[::-1, :, None], 4, 2).copy()
        gl.BindTexture(T2D, self.tex)
        gl.TexImage2D(T2D, 0, RGBA8, w, h2, 0, RGBA, UBYTE, a.ctypes.data)
        self.size = (float(w), float(h2))
        self.until = now + secs


# ---------------------------------------------------------------- app
def main():
    ap = argparse.ArgumentParser(prog="pulso", description="visualizador de música no terminal", epilog=HELP,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-c", "--cena", type=int, default=3, choices=range(1, len(SCENES) + 1))
    ap.add_argument("-j", "--janela", action="store_true", help="abre em janela própria, em vez do terminal")
    ap.add_argument("-f", "--fullscreen", action="store_true", help="janela em tela cheia")
    ap.add_argument("-a", "--auto", action="store_true", help="troca de cena sozinho")
    ap.add_argument("--demo", action="store_true", help="usa um som sintético")
    ap.add_argument("--shot", metavar="PREFIXO", help=argparse.SUPPRESS)
    ap.add_argument("--size", default="1280x720", help="tamanho da janela (padrão 1280x720)")
    o = ap.parse_args()
    ww, wh = map(int, o.size.split("x"))
    term = None if o.janela or o.fullscreen or o.shot else Terminal()
    help_ = HELP_TERM if term else HELP

    sdl.SDL_SetHint(b"SDL_VIDEO_X11_WMCLASS", b"pulso")
    sdl.SDL_SetHint(b"SDL_APP_ID", b"pulso")
    if sdl.SDL_Init(0x20):
        sys.exit("pulso: " + sdl.SDL_GetError().decode())
    for k, v in ((17, 3), (18, 3), (21, 1), (5, 1)):    # GL 3.3 core, double buffer
        sdl.SDL_GL_SetAttribute(k, v)
    flags = 0x2 | 0x20 | 0x2000 | (0x8 if o.shot or term else 0)
    win = sdl.SDL_CreateWindow(b"pulso", 0x2FFF0000, 0x2FFF0000, ww, wh, flags)
    ctx = win and sdl.SDL_GL_CreateContext(win)
    if not ctx:
        sys.exit("pulso: " + sdl.SDL_GetError().decode())
    gl.load()
    sdl.SDL_GL_SetSwapInterval(0 if o.shot or term else 1)
    if o.fullscreen:
        sdl.SDL_SetWindowFullscreen(win, 0x1001); sdl.SDL_ShowCursor(0)

    gl.BindVertexArray(gen(gl.GenVertexArrays))
    gl.PixelStorei(0x0CF5, 1)
    progs = [Program(n, COMMON + src) for n, src in SCENES]
    down, up, final = Program("down", DOWN), Program("up", UP), Program("final", FINAL)
    hist = np.zeros((HIST, BANDS, 2), np.float32)
    t_hist = make_tex(BANDS, HIST, RG32F, RG, FLOAT, hist.ctypes.data, True)
    t_spec = make_tex(BANDS, 1, RG32F, RG, FLOAT, hist.ctypes.data)
    t_wave = make_tex(WAVE, 1, RG32F, RG, FLOAT)
    text = TermText() if term else Text()
    grid = None; grid_size = None; next_t = 0.
    no_text = make_tex(1, 1, RGBA8, RGBA, UBYTE, bytes(4))

    audio, an = Audio(o.demo or bool(o.shot)), Analyzer()
    music = None if o.shot else NowPlaying()

    st = dict(run=True, scene=o.cena - 1, next=None, pal=0, full=o.fullscreen, auto=o.auto, track=True)
    signal.signal(signal.SIGINT, lambda *_: st.update(run=False))
    signal.signal(signal.SIGHUP, lambda *_: st.update(run=False))
    signal.signal(signal.SIGTERM, lambda *_: st.update(run=False))
    cur = np.array(PALETTES[1][1])
    quality = 1.; slow = 0.; dbg = os.environ.get('PULSO_DEBUG')
    size = None; ping = []; bloom = []
    fade = 0.; head = 0; acc = 0.; energy = 0.; last_track = None; scene_t = 0.
    peak_row = np.zeros((BANDS, 2), np.float32)
    ev = (C.c_uint8 * 128)()
    if term:
        atexit.register(term.close); term.open()
    t0 = tp = time.perf_counter(); now = 0.; frame = 0; frame_ms = []

    def go(i):
        st["next"] = i % len(SCENES)

    while st["run"]:
        if o.shot:
            dt = 1 / 60; now += dt
        else:
            t = time.perf_counter(); dt = min(.1, t - tp); tp = t; now = t - t0
        W, H = I(), I()
        sdl.SDL_GL_GetDrawableSize(win, C.byref(W), C.byref(H)); W, H = max(1, W.value), max(1, H.value)

        if term:
            cols, rows, ratio = term.size()
            W, H = max(2, round(rows * 6 * cols / rows / ratio)), rows * 6
        keys = term.keys() if term else []
        while sdl.SDL_PollEvent(ev):
            et = C.cast(ev, C.POINTER(C.c_uint32))[0]
            if et == 0x100:
                st["run"] = False
            elif et == 0x401 and ev[16] == 1 and ev[18] == 2:     # duplo clique
                keys.append(ord("f"))
            elif et == 0x300:
                key = C.cast(C.byref(ev, 20), C.POINTER(C.c_int32))[0]
                if not ev[13] or key in (0x40000052, 0x40000051):  # so as setas repetem
                    keys.append(key)
        for key in keys:
            base = st["scene"] if st["next"] is None else st["next"]
            if key == ord("q"): st["run"] = False
            elif key == 27:
                if st["full"]: key = ord("f")
                else: st["run"] = False
            if ord("1") <= key < ord("1") + len(SCENES): go(key - ord("1"))
            elif key in (32, 0x4000004F): go(base + 1)
            elif key == 0x40000050: go(base - 1)
            elif key == ord("c"):
                st["pal"] = (st["pal"] + 1) % len(PALETTES)
                text.show("", "cores: " + PALETTES[st["pal"]][0], now, 1.5, H)
            elif key == ord("a"):
                st["auto"] = not st["auto"]; scene_t = now
                text.show("", "troca automática " + ("ligada" if st["auto"] else "desligada"), now, 1.5, H)
            elif key == ord("t"):
                st["track"] = not st["track"]
                if st["track"] and last_track: text.show(*last_track, now, 5, H)
                else: text.show("", "nome da música " + ("ligado" if st["track"] else "desligado"), now, 1.5, H)
            elif key in (0x40000052, 0x40000051):
                an.sens = float(np.clip(an.sens * (1.1 if key == 0x40000052 else 1 / 1.1), .3, 3))
                text.show("", f"sensibilidade {an.sens * 100:.0f}%", now, 1.2, H)
            elif key == ord("h"): text.show("", help_, now, 7, H)
            elif key == ord("f") and not term:
                st["full"] = not st["full"]
                sdl.SDL_SetWindowFullscreen(win, 0x1001 if st["full"] else 0)
                sdl.SDL_ShowCursor(0 if st["full"] else 1)

        if audio.demo:
            audio.synth(now, dt)
        hit, wave = an.update(audio.last(8192), now, dt)
        energy += dt * (.25 + an.level * 1.6 + an.beat * .8)

        # troca de cena com fade
        if st["auto"] and st["next"] is None and now - scene_t > 25 and (hit or now - scene_t > 32):
            go(st["scene"] + 1)
        if st["next"] is not None:
            fade -= dt * 5
            if fade <= 0:
                st["scene"], st["next"] = st["next"], None
                scene_t = now
                for p in ping: p.clear()
        else:
            fade = min(1., fade + dt * 3)

        if music and music.track and music.track != last_track:
            last_track = music.track
            if st["track"]: text.show(*last_track, now, 7, H)
        elif frame == 3 and not (music and music.track):
            text.show("pulso", help_, now, 7, H)
        text.alpha += ((1. if now < text.until else 0.) - text.alpha) * (1 - math.exp(-dt * 6))

        want = PALETTES[st["pal"]][1] or (music and music.colors) or PALETTES[1][1]
        cur += (np.array(want) - cur) * (1 - math.exp(-dt * 2.5))

        # texturas de audio
        row = np.stack([an.v, an.pk], 1).astype(np.float32)
        gl.BindTexture(T2D, t_spec); gl.TexSubImage2D(T2D, 0, 0, 0, BANDS, 1, RG, FLOAT, row.ctypes.data)
        peak_row = np.maximum(peak_row, row)      # nao perde batida entre uma linha e outra
        acc += dt * SPEED.get(st["scene"], 60)
        while acc >= 1:
            acc -= 1; head = (head + 1) % HIST
            gl.BindTexture(T2D, t_hist)
            gl.TexSubImage2D(T2D, 0, 0, head, BANDS, 1, RG, FLOAT, peak_row.ctypes.data)
            peak_row = row
        wave = np.ascontiguousarray(wave)
        gl.BindTexture(T2D, t_wave); gl.TexSubImage2D(T2D, 0, 0, 0, WAVE, 1, RG, FLOAT, wave.ctypes.data)

        # render interno limitado a ~1080p pra nao fritar a GPU
        # e reduz sozinho se a placa nao segurar ~60 fps
        if not o.shot and not term and now > 2:
            slow += ((1. if dt > 1 / 50 else 0.) - slow) * (1 - math.exp(-dt))
            if slow > .6 and quality > .5:
                quality *= .85; slow = 0.
        if size != (W, H, quality):
            size = (W, H, quality)
            for t in ping + bloom: t.free()
            k = min(1., 1080 / min(W, H)) * quality
            rw, rh = int(W * k), int(H * k)
            ping = [Target(rw, rh), Target(rw, rh)]
            bloom = [Target(rw >> i, rh >> i) for i in range(1, 7)]

        ping.reverse()
        dst, prev = ping
        dst.bind()
        progs[st["scene"]].draw(
            (("uSpec", t_spec), ("uHist", t_hist), ("uWave", t_wave), ("uPrev", prev.tex)),
            R=(float(dst.w), float(dst.h)), T=now, DT=dt, EN=energy, bass=an.bass, mid=an.mid,
            treb=an.treb, beat=an.beat, head=float(head), frac=acc,
            c0=tuple(cur[0]), c1=tuple(cur[1]), c2=tuple(cur[2]))
        src = dst
        for b in bloom:
            b.bind(); down.draw((("uTex", src.tex),), px=(1 / src.w, 1 / src.h)); src = b
        gl.Enable(0x0BE2); gl.BlendFunc(1, 1)
        for i in range(len(bloom) - 1, 0, -1):
            s, d = bloom[i], bloom[i - 1]
            d.bind(); up.draw((("uTex", s.tex),), px=(1 / s.w, 1 / s.h))
        gl.Disable(0x0BE2)
        if term:
            if grid_size != (cols, rows):
                if grid: grid.free()
                grid, grid_size = Target(cols * 2, rows * 3), (cols, rows)
            grid.bind(); fw, fh = grid.w, grid.h
        else:
            gl.BindFramebuffer(FB, 0); gl.Viewport(0, 0, W, H); fw, fh = W, H
        final.draw((("uTex", dst.tex), ("uBloom", bloom[0].tex), ("uText", text.tex or no_text)),
                   R=(float(fw), float(fh)), T=now, beat=an.beat, fade=float(max(0, fade)),
                   fringe=0. if term else 1., textSize=text.size, textA=float(text.alpha))

        frame += 1
        if dbg and frame % 60 == 0:
            print(f"{1 / max(dt, 1e-4):.0f}fps q={quality:.2f} {W}x{H} ref={an.ref:.1f} bass={an.bass:.2f} "
                  f"mid={an.mid:.2f} peak={np.abs(audio.last(8192)).max():.5f} "
                  f"musica={bool(music and music.track)} capa={bool(music and music.colors)} "
                  f"t={now:.2f} frame={frame} MB={term.bytes / 1e6 if term else 0:.2f}",
                  file=open(dbg, "a") if term else sys.stdout, flush=True)
        if o.shot:
            gl.Finish()
            t = time.perf_counter(); frame_ms.append((t - tp) * 1000); tp = t
            if frame % 150 == 0:
                a = np.zeros((H, W, 4), np.uint8)
                gl.ReadPixels(0, 0, W, H, RGBA, UBYTE, a.ctypes.data)
                i = frame // 150
                Image.fromarray(a[::-1, :, :3]).save(f"{o.shot}{i}.png")
                print(SCENES[st["scene"]][0], f"{np.median(frame_ms):.1f} ms/frame", W, H, flush=True)
                frame_ms.clear()
                if i == len(SCENES): break
                go(st["scene"] + 1)
                tp = time.perf_counter()
        elif term:
            a = np.empty((fh, fw, 4), np.uint8)
            gl.ReadPixels(0, 0, fw, fh, RGBA, UBYTE, a.ctypes.data)
            term.frame(a[::-1, :, :3], text.lines if now < text.until else [])
            next_t = max(next_t + 1 / 60, time.perf_counter() - 1 / 60)
            time.sleep(max(0, next_t - time.perf_counter()))
        else:
            sdl.SDL_GL_SwapWindow(win)
            spent = time.perf_counter() - tp
            if spent < .004:            # janela escondida / sem vsync: nao gira a toa
                time.sleep(.012)
    if term: term.close()
    audio.close()
    sdl.SDL_GL_DeleteContext(ctx); sdl.SDL_DestroyWindow(win); sdl.SDL_Quit()


if __name__ == "__main__":
    main()

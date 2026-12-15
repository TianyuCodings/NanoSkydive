#!/usr/bin/env python3
"""promo: render the nanodive promo videos from the demo clips in assets/. Offline: no screen, no models.

    uv run --with imageio-ffmpeg demo/promo.py                    # all four: promo.mp4, promo-square.mp4, promo.gif, promo-poster.png
    uv run --with imageio-ffmpeg demo/promo.py --only wide gif    # some of: wide square gif poster
    uv run --with imageio-ffmpeg demo/promo.py --url github.com/you/nanodive     # put a link on the last card
    uv run --with imageio-ffmpeg demo/promo.py --stills wide 3,20.5             # PNGs of single frames, for checking

Every word on screen is in TEXT below: change one there and run the first command again (under a minute).
The only numbers are measured ones (see the notes beside them), and the line counts, which are counted
from the files at build time. Clips shown faster or slower than real time say so on screen.

Clips (assets/*.mp4, 20 fps) are read with ffmpeg; frames are drawn with Pillow and encoded with ffmpeg
(libx264, 30 fps, silent). Fonts: SF Pro and SF Mono from /System/Library/Fonts (Helvetica Neue and Menlo
if those are missing).
"""
import argparse, functools, math, os, re, shutil, subprocess, sys, tempfile, time

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, 'assets')
URL = ''           # e.g. 'github.com/you/nanodive'; shown on the last card when set (or pass --url)
FPS, SRC_FPS = 30, 20

# --------------------------------------------------------------------------------------- every word
TEXT = dict(
    # hook: assets/calendar.mp4, request 1 of 5 (measured in that take: first action 1.07 s, done 5.20 s)
    say='Say it.',
    does='It does it.',
    hook_request='“move my creative review to tomorrow at 2 pm”',
    hook_first='first action 1.1 s',
    hook_done='done 5.2 s',
    hook_note='Real macOS Calendar. Real time, one take.',
    # title
    name='nanodive',
    tagline='a nano Skydive',
    title_line='Two off-the-shelf vision models. One small loop. Nothing trained. No app.',
    # how it works (the diagram)
    how=['One look: the decision model gets a screenshot.',
         'It writes commands, one per line. Each line runs the moment it is written.',
         'An instruction model checks the result and plans the next step in words. It never writes coordinates.',
         'Look, act, check, until it says done.'],
    how_dec=('decision model', 'looks, writes commands'),
    how_ins=('instruction model', 'checks, plans in words'),
    how_env=('environment', 'observe() · act()'),
    how_tape='its reply, line by line',
    how_look='one look', how_fresh='a fresh look', how_next='next step, in words',
    # proof: (kicker, big number, caption, footnote); all measured in real runs
    reminders=('Safari → Reminders', '5.9 s',
               'All 8 ingredients of a recipe, added to a shopping list.', ''),
    freeform=('Freeform, plan-first mode', '55 s',
              'Drew a Look → Decide → Act flowchart with arrows.', ''),
    robot=('MuJoCo robot arm', '≈ 1 s',
           'of thinking to sort three blocks onto their pads. 20\u00a0of\u00a020 tasks solved.',
           'The arm moves at simulated speed; the world waits while the models think.'),
    speed=('Ten targets, one still screen', '0.25 s',
           'Ten clicks from one look.',
           '363 clicks a minute on synthetic circles. 1.1\u00a0to\u00a01.3\u00a0s a look when every click needs a fresh one.'),
    real_time='REAL TIME', replay='REPLAY · 4× SLOWER',
    # small
    lines_head='The core: {core} lines.',
    lines_core='core',
    freefall='Freefall, the first open Skydive clone',
    freefall_n='about 21,000 lines · Python + a Swift app',
    files=[('nano.py', 'the loop: two models, the parser, the log'),
           ('desktop.py', 'eyes and hands on macOS and Linux'),
           ('robot.py', 'a MuJoCo robot arm'),
           ('targets.py', 'numbered circles'),
           ('demo/playground.py', 'a web page in headless Chrome')],
    # easy to extend
    extend_head='Easy to extend.',
    extend_side=['An environment is one class.', 'observe() returns an image.',
                 'act() runs a command and returns one line of feedback.',
                 'targets.py is a complete one: about {targets} lines.'],
    extend_cmds=['# any environment', '$ uv run nano.py --env targets "click the circles in order"',
                 '# any vision model, by name', '$ uv run nano.py --decide anthropic/claude-haiku-5.5 "..."'],
    same_loop='The same loop drives a desktop, a web page and a robot.',
    tiles=[('desktop.py', 'a real Mac: Calendar'), ('a web page', 'the playground, in Safari'),
           ('robot.py', 'a MuJoCo arm')],
    # close
    close_line='No app. No training. Fork it.',
    command='uv run nano.py "move my creative review to tomorrow at 2 pm"',
    square_lines='Core under {core} lines. Freefall: about 21,000.',
)

# ------------------------------------------------------------------------------------------- style
BG, BG2 = (9, 13, 24), (14, 20, 36)
CARD, CARD_EDGE = (18, 25, 44), (44, 56, 86)
WHITE, SOFT, DIM, FAINT = (245, 247, 251), (200, 208, 224), (138, 148, 168), (90, 100, 122)
BLUE, BLUE_SOFT = (91, 140, 255), (143, 179, 255)
MINT, AMBER, PINK = (61, 220, 151), (255, 194, 75), (255, 122, 162)
CODE = dict(kw=(198, 146, 255), fn=(120, 186, 255), str=(158, 230, 160), com=(110, 122, 146), txt=(225, 230, 240))

SANS = '/System/Library/Fonts/SFNS.ttf'
MONO = '/System/Library/Fonts/SFNSMono.ttf'


@functools.lru_cache(maxsize=None)
def font(size, weight=400, mono=False):
    size = round(size)
    try:
        if mono:
            f = ImageFont.truetype(MONO, size)
            f.set_variation_by_name({300: 'Light', 400: 'Regular', 500: 'Medium', 600: 'Semibold'}.get(weight, 'Bold'))
        else:
            f = ImageFont.truetype(SANS, size)
            f.set_variation_by_axes([100, max(17, min(96, size)), 400, weight])
        return f
    except OSError:
        if mono:
            return ImageFont.truetype('/System/Library/Fonts/Menlo.ttc', size, index=1 if weight >= 600 else 0)
        return ImageFont.truetype('/System/Library/Fonts/HelveticaNeue.ttc', size, index=1 if weight >= 600 else 0)


def wrap(s, f, width):
    out = []
    for para in s.split('\n'):
        line = ''
        for word in para.split(' '):
            trial = f'{line} {word}' if line else word
            if not line or f.getlength(trial) <= width:
                line = trial
            else:
                out.append(line)
                line = word
        out.append(line)
    return out


@functools.lru_cache(maxsize=8192)
def text(s, size, weight=400, color=WHITE, mono=False, width=None, lh=1.22, align='left'):
    """A block of text as an RGBA image; wrapped to `width` if given (centred text: in lines of even length)."""
    f = font(size, weight, mono)
    lines = wrap(s, f, width) if width else s.split('\n')
    if width and align == 'center' and len(lines) > 1:
        lo, hi = width // 3, width                          # the narrowest width that needs no extra line
        while hi - lo > 4:
            mid = (lo + hi) // 2
            lo, hi = (lo, mid) if len(wrap(s, f, mid)) <= len(lines) else (mid, hi)
        lines = wrap(s, f, hi)
    asc, desc = f.getmetrics()
    step = round(size * lh)
    w = width if (width and align != 'left') else math.ceil(max(f.getlength(l) for l in lines))
    im = Image.new('RGBA', (w + 4, step * (len(lines) - 1) + asc + desc + 4), color + (0,))
    d = ImageDraw.Draw(im)
    for i, l in enumerate(lines):
        x = 0 if align == 'left' else (w - f.getlength(l)) / (2 if align == 'center' else 1)
        d.text((x, i * step), l, font=f, fill=color)
    return im


@functools.lru_cache(maxsize=4096)
def runs(parts, size, weight=400, mono=False):
    """One line in several colours: parts is ((text, colour), ...)."""
    f = font(size, weight, mono)
    asc, desc = f.getmetrics()
    w = math.ceil(sum(f.getlength(s) for s, _ in parts))
    im = Image.new('RGBA', (w + 4, asc + desc + 4), (0, 0, 0, 0))
    d, x = ImageDraw.Draw(im), 0
    for s, c in parts:
        d.text((x, 0), s, font=f, fill=c)
        x += f.getlength(s)
    return im


def blit(canvas, im, x, y, op=1.0):
    if op <= 0.003:
        return
    mask = im.getchannel('A')
    if op < 0.997:
        mask = mask.point(lambda v: int(v * op))
    canvas.paste(im, (round(x), round(y)), mask)


@functools.lru_cache(maxsize=512)
def shape(w, h, r, fill=None, outline=None, width=2, ss=3):
    """A rounded rectangle as an antialiased RGBA sprite (drawn large, scaled down)."""
    w, h = max(1, round(w)), max(1, round(h))
    im = Image.new('RGBA', (w * ss, h * ss), (0, 0, 0, 0))
    ImageDraw.Draw(im).rounded_rectangle((0, 0, w * ss - 1, h * ss - 1), r * ss, fill=fill, outline=outline,
                                         width=round(width * ss) if outline else 0)
    return im.resize((w, h), Image.LANCZOS)


@functools.lru_cache(maxsize=64)
def shadow(w, h, r, blur=26, alpha=150):
    pad = blur * 3
    im = Image.new('RGBA', (round(w) + 2 * pad, round(h) + 2 * pad), (0, 0, 0, 0))
    ImageDraw.Draw(im).rounded_rectangle((pad, pad, pad + w, pad + h), r, fill=(0, 0, 0, alpha))
    return im.filter(ImageFilter.GaussianBlur(blur)), pad


@functools.lru_cache(maxsize=64)
def dot(d, color, ss=4):
    im = Image.new('RGBA', (d * ss, d * ss), (0, 0, 0, 0))
    ImageDraw.Draw(im).ellipse((0, 0, d * ss - 1, d * ss - 1), fill=color)
    return im.resize((d, d), Image.LANCZOS)


@functools.lru_cache(maxsize=64)
def ring(d, color, width, ss=4):
    im = Image.new('RGBA', (d * ss, d * ss), (0, 0, 0, 0))
    ImageDraw.Draw(im).ellipse((0, 0, d * ss - 1, d * ss - 1), outline=color, width=width * ss)
    return im.resize((d, d), Image.LANCZOS)


@functools.lru_cache(maxsize=64)
def chip(label, size, fg, bg, outline=False):
    t = text(label, size, 700, fg)
    ph, pv = round(size * 0.7), round(size * 0.42)
    w, h = t.width + 2 * ph, round(size * 1.18) + 2 * pv
    im = shape(w, h, h / 2, fill=None if outline else bg + (255,), outline=bg + (255,) if outline else None, width=3).copy()
    im.alpha_composite(t, (ph, (h - t.height) // 2 + round(size * 0.04)))
    return im


@functools.lru_cache(maxsize=8)
def pointer(h, color=BLUE):
    """A mouse pointer, the logo's mark."""
    ss, pts = 4, [(0, 0), (0, 15.5), (4.1, 11.9), (6.8, 18), (9.3, 16.9), (6.7, 11), (12, 10.6)]
    k = h * ss / 18
    im = Image.new('RGBA', (round(12.4 * k), round(18.4 * k)), (0, 0, 0, 0))
    ImageDraw.Draw(im).polygon([(x * k + ss, y * k + ss) for x, y in pts], fill=color)
    return im.resize((im.width // ss, im.height // ss), Image.LANCZOS)


def ease(p):
    p = min(1.0, max(0.0, p))
    return 1 - (1 - p) ** 3


def ease_io(p):
    p = min(1.0, max(0.0, p))
    return 3 * p * p - 2 * p * p * p


def appear(t, t0, d=0.4):
    """Opacity and a small upward slide for an element that appears at t0."""
    if t < t0:
        return 0.0, 0.0
    e = ease((t - t0) / d)
    return e, (1 - e) * 22


def window(t, t0, t1, d=0.25):
    """Opacity of an element shown from t0 to t1, fading in and out."""
    if t < t0 or t > t1:
        return 0.0
    return min(1.0, (t - t0) / d, (t1 - t) / d) if d else 1.0


def bezier(p0, p1, p2, s):
    u = 1 - s
    return (u * u * p0[0] + 2 * u * s * p1[0] + s * s * p2[0], u * u * p0[1] + 2 * u * s * p1[1] + s * s * p2[1])


@functools.lru_cache(maxsize=4)
def background(W, H):
    im = Image.new('RGB', (W, H), BG)
    n = 256                                                 # a soft round glow, zero at its rim
    glow = Image.new('L', (n, n))
    glow.putdata([int(255 * max(0.0, 1 - math.hypot(x - n / 2, y - n / 2) / (n / 2)) ** 2) for y in range(n) for x in range(n)])
    glow = glow.resize((round(W * 1.3), round(W * 1.3)), Image.BICUBIC)
    for (cx, cy, col, strength) in ((0.12, 0.05, BLUE, 0.22), (0.95, 1.0, (120, 80, 220), 0.14)):
        layer = Image.new('RGB', glow.size, col)
        mask = glow.point(lambda v: int(v * strength))
        im.paste(layer, (round(cx * W - glow.width / 2), round(cy * H - glow.height / 2)), mask)
    return im


def wc(path):
    with open(os.path.join(ROOT, path), 'rb') as f:
        return f.read().count(b'\n')


def ffmpeg():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        exe = shutil.which('ffmpeg')
        if not exe:
            sys.exit('needs ffmpeg: run with `uv run --with imageio-ffmpeg demo/promo.py`')
        return exe


FF = ffmpeg()


# -------------------------------------------------------------------------------------------- clips
@functools.lru_cache(maxsize=None)
def probe(path):
    info = subprocess.run([FF, '-hide_banner', '-i', path], capture_output=True, text=True).stderr
    w, h = re.search(r'Video:.*?, (\d{2,5})x(\d{2,5})', info).groups()
    return int(w), int(h)


class Clip:
    """One of assets/*.mp4, fitted into a box and read in order through ffmpeg (seeks only when it must)."""

    def __init__(self, name, box, radius=18):
        self.path = os.path.join(ASSETS, name + '.mp4')
        w, h = probe(self.path)
        bw, bh = box[2] - box[0], box[3] - box[1]
        s = min(bw / w, bh / h)
        self.w, self.h = round(w * s / 2) * 2, round(h * s / 2) * 2
        self.x, self.y = box[0] + (bw - self.w) // 2, box[1] + (bh - self.h) // 2
        self.radius, self.proc, self.idx, self.frame = radius, None, None, None
        self.mask = shape(self.w, self.h, radius, fill=(255, 255, 255, 255)).getchannel('A')
        self.edge = shape(self.w, self.h, radius, outline=(255, 255, 255, 34), width=1.5)

    def _open(self, idx):
        self.close()
        self.proc = subprocess.Popen([FF, '-v', 'error', '-ss', f'{max(0, idx - 0.25) / SRC_FPS:.4f}', '-i', self.path,
                                      '-vf', f'scale={self.w}:{self.h}:flags=lanczos', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'],
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.idx = idx - 1

    def get(self, src_t):
        idx = max(0, round(src_t * SRC_FPS))
        if self.proc is None or idx < self.idx or idx - self.idx > 120:
            self._open(idx)
        n = self.w * self.h * 3
        while self.idx < idx:
            b = self.proc.stdout.read(n)
            if len(b) < n:              # past the end: keep the last frame
                break
            self.frame, self.idx = Image.frombytes('RGB', (self.w, self.h), b), self.idx + 1
        return self.frame

    def draw(self, canvas, src_t, op=1.0, dy=0.0):
        sh, pad = shadow(self.w, self.h, self.radius)
        blit(canvas, sh, self.x - pad, self.y - pad + 14 + dy, op * 0.9)
        frame = self.get(src_t)
        if frame is not None:
            mask = self.mask if op >= 0.997 else self.mask.point(lambda v: int(v * op))
            canvas.paste(frame, (self.x, round(self.y + dy)), mask)
        blit(canvas, self.edge, self.x, self.y + dy, op)

    def close(self):
        if self.proc:
            self.proc.kill()
            self.proc.wait()
            self.proc = None


def play(segments, t):
    """segments: [(scene_t0, scene_t1, src_t0, src_t1, label)]; -> (src_t, label) at scene time t."""
    for a, b, s0, s1, label in segments:
        if t < b or (a, b, s0, s1, label) == segments[-1]:
            p = min(1.0, max(0.0, (t - a) / (b - a))) if b > a else 1.0
            return s0 + (s1 - s0) * p, label
    return segments[-1][3], segments[-1][4]


# ------------------------------------------------------------------------------------------- scenes
class Scene:
    dur, fade_in, fade_out = 4.0, 0.25, 0.2

    def __init__(self, W, H):
        self.W, self.H, self.sq = W, H, W == H
        self.bg = background(W, H)
        self.clips = []

    def clip(self, *a, **k):
        c = Clip(*a, **k)
        self.clips.append(c)
        return c

    def frame(self, t):
        c = self.bg.copy()
        self.draw(c, t)
        return c

    def close(self):
        for c in self.clips:
            c.close()


def column(canvas, items, x, y_mid, t):
    """Stack text images vertically, centred on y_mid; items: (image, gap_after, appear_at)."""
    total = sum(im.height + gap for im, gap, _ in items) - items[-1][1]
    y = y_mid - total / 2
    for im, gap, t0 in items:
        op, dy = appear(t, t0)
        blit(canvas, im, x, y + dy, op)
        y += im.height + gap


class Hook(Scene):
    """Say it. It does it. Real Calendar take, real time."""
    fade_in = 0.0

    def __init__(self, W, H, dur=7.0, poster=False):
        super().__init__(W, H)
        self.dur, self.poster = dur, poster
        self.start = 1.5                                    # the request is typed at 1.46 s in calendar.mp4, the next at 8.96 s
        if self.sq:
            self.cal = self.clip('calendar', (40, 300, 1040, 1045))
        else:
            self.cal = self.clip('calendar', (840, 60, 1860, 1020))

    def draw(self, c, t):
        T = 1e9 if self.poster else t
        self.cal.draw(c, self.start + t)
        if self.sq:
            say = runs(((TEXT['say'] + ' ', WHITE), (TEXT['does'], BLUE)), 84, 800)
            op2 = appear(T, 1.3)[0]
            if op2 < 1:                                     # "It does it." arrives later, in place
                blit(c, text(TEXT['say'], 84, 800), (self.W - say.width) / 2, 46, 1)
                blit(c, text(TEXT['does'], 84, 800, BLUE), (self.W - say.width) / 2 + say.width - text(TEXT['does'], 84, 800, BLUE).width, 46, op2)
            else:
                blit(c, say, (self.W - say.width) / 2, 46)
            req = text(TEXT['hook_request'], 38, 500, SOFT)
            blit(c, req, (self.W - req.width) / 2, 160)
            stat = runs(((TEXT['hook_first'], MINT), ('   ·   ', FAINT), (TEXT['hook_done'], MINT)), 36, 600)
            op = appear(T, 5.2)[0]
            first = runs(((TEXT['hook_first'], MINT),), 36, 600)
            x = (self.W - stat.width) / 2
            blit(c, first, x, 222, appear(T, 1.05)[0] * (1 - op))
            blit(c, stat, x, 222, op)
            return
        x, w = 110, 680
        size = 112 if self.poster else 132
        while text(TEXT['does'], size, 800).width > w:
            size -= 4
        if self.poster:                                     # the name on top, the numbers on one line
            blit(c, pointer(70), x, 112)
            blit(c, text(TEXT['name'], 96, 800), x + 70, 92)
            blit(c, text(TEXT['tagline'], 48, 500, BLUE_SOFT), x + 4, 218)
            y0 = 340
        else:
            blit(c, chip(TEXT['real_time'], 28, MINT, MINT, outline=True), x, 120)
            y0 = 230
        blit(c, text(TEXT['say'], size, 800), x, y0)        # on screen from the first frame, as is the request
        blit(c, text(TEXT['hook_request'], 44, 500, SOFT, width=w), x, y0 + size * 1.25)
        op, dy = appear(T, 1.3)
        blit(c, text(TEXT['does'], size, 800, BLUE), x, y0 + size * 1.25 + 150 + dy, op)
        y = y0 + size * 2.5 + 170
        if self.poster:
            blit(c, runs(((TEXT['hook_first'], MINT), ('  ·  ', FAINT), (TEXT['hook_done'], MINT)), 44, 600), x, y - 10)
        else:
            op, dy = appear(T, 1.05)
            blit(c, text(TEXT['hook_first'], 46, 600, MINT), x, y + dy, op)
            op, dy = appear(T, 5.2)
            blit(c, text(TEXT['hook_done'], 46, 600, MINT), x, y + 62 + dy, op)
        blit(c, text(TEXT['hook_note'], 30, 400, DIM), x, 960)


class Title(Scene):
    def __init__(self, W, H, dur=3.8):
        super().__init__(W, H)
        self.dur = dur

    def draw(self, c, t):
        k = 0.62 if self.sq else 1.0
        name = text(TEXT['name'], 190 * k, 800)
        ptr = pointer(round(150 * k))
        wide = ptr.width + 26 * k + name.width
        x0, y = (self.W - wide) / 2, self.H / 2 - 230 * k
        op, dy = appear(t, 0.0)
        blit(c, ptr, x0, y + 28 * k + dy, op)
        blit(c, name, x0 + ptr.width + 26 * k, y + dy, op)
        tag = text(TEXT['tagline'], 76 * k, 500, BLUE_SOFT)
        op, dy = appear(t, 0.3)
        blit(c, tag, (self.W - tag.width) / 2, y + 250 * k + dy, op)
        line = text(TEXT['title_line'], 54 * k if not self.sq else 44, 500, SOFT, width=1300 if not self.sq else 900, align='center')
        op, dy = appear(t, 0.7)
        blit(c, line, (self.W - line.width) / 2, y + 390 * k + dy, op)


class How(Scene):
    """The idea as one animated diagram: look, write lines that run at once, check, plan, repeat."""

    def __init__(self, W, H, pace=1.0):
        super().__init__(W, H)
        self.p = pace
        self.dur = 13.0 * pace
        if self.sq:
            k = 0.8
            self.DEC, self.TAPE, self.ENV, self.INS = (40, 110, 520, 290), (80, 330, 540, 620), (580, 110, 1040, 620), (130, 665, 860, 860)
            self.APP = (610, 230, 1010, 590)
            self.arcs = dict(a=((660, 110), (560, 20), (460, 110)), d=((960, 620), (960, 762), (860, 762)),
                             e=((130, 762), (40, 762), (60, 290)))
            self.cap_box = (40, 890, 1040, 1060)
        else:
            k = 1.0
            self.DEC, self.TAPE, self.ENV, self.INS = (110, 140, 610, 340), (670, 140, 1250, 480), (1310, 140, 1810, 480), (560, 560, 1360, 790)
            self.APP = (1340, 280, 1780, 462)
            self.arcs = dict(a=((1370, 140), (960, 0), (550, 140)), d=((1560, 480), (1560, 675), (1360, 675)),
                             e=((560, 675), (360, 675), (360, 340)))
            self.cap_box = (110, 860, 1810, 1040)
        self.k = k
        a = self.APP
        aw, ah = a[2] - a[0], a[3] - a[1]
        self.field = (a[0] + 0.06 * aw, a[1] + 0.58 * ah, a[0] + 0.66 * aw, a[1] + 0.84 * ah)
        self.button = (a[0] + 0.70 * aw, a[1] + 0.58 * ah, a[0] + 0.94 * aw, a[1] + 0.84 * ah)
        cx = lambda r: (r[0] + r[2]) / 2
        cy = lambda r: (r[1] + r[3]) / 2
        to_px = lambda r: (round((cx(r) - a[0]) / aw * 1280), round((cy(r) - a[1]) / ah * 800))   # in a 1280x800 screenshot
        f, b = to_px(self.field), to_px(self.button)
        P = pace
        self.lines1 = [(f'click {f[0]} {f[1]}', 2.5 * P, 3.15 * P), ('type "hello"', 3.25 * P, 3.85 * P),
                       ('press enter', 3.95 * P, 4.5 * P), ('ok', 4.6 * P, 4.75 * P)]
        self.lines2 = [(f'click {b[0]} {b[1]}', 9.3 * P, 9.9 * P), ('ok', 10.0 * P, 10.15 * P)]
        self.ins1 = ('do "click the blue Send button"', 6.45 * P, 7.75 * P)
        self.ins2 = ('done "Sent hello."', 11.05 * P, 11.6 * P)
        self.looks = [('a', 0.45 * P, 1.75 * P), ('d', 5.25 * P, 6.1 * P), ('a', 8.65 * P, 9.2 * P), ('d', 10.3 * P, 10.9 * P)]
        self.do_pill = (7.85 * P, 8.6 * P)
        self.clear_tape = 8.65 * P
        self.caps = [(0, 2.35 * P), (2.35 * P, 5.9 * P), (5.9 * P, 10.2 * P), (10.2 * P, 13.0 * P)]
        self.click1 = self.lines1[0][2] + 0.25 * P
        self.typed = self.lines1[1][2] + 0.25 * P
        self.enter = self.lines1[2][2] + 0.25 * P
        self.click2 = self.lines2[0][2] + 0.25 * P
        self.static = self._static()

    def _static(self):
        """Cards, arcs and their labels: drawn once."""
        k = self.k
        layer = Image.new('RGBA', (self.W, self.H), (0, 0, 0, 0))
        for r, (title, sub), col in ((self.DEC, TEXT['how_dec'], BLUE), (self.INS, TEXT['how_ins'], PINK),
                                     (self.ENV, TEXT['how_env'], MINT)):
            w, h = r[2] - r[0], r[3] - r[1]
            layer.alpha_composite(shape(w, h, 22, fill=CARD + (255,), outline=CARD_EDGE + (255,), width=2), (r[0], r[1]))
            layer.alpha_composite(dot(round(18 * k), col + (255,)), (r[0] + round(28 * k), r[1] + round(40 * k)))
            layer.alpha_composite(text(title, 42 * k, 700), (r[0] + round(60 * k), r[1] + round(26 * k)))
            layer.alpha_composite(text(sub, 30 * k, 400, DIM, mono=sub.startswith('observe')), (r[0] + round(60 * k), r[1] + round(84 * k)))
        r = self.TAPE
        layer.alpha_composite(shape(r[2] - r[0], r[3] - r[1], 22, fill=(12, 17, 30, 255), outline=CARD_EDGE + (160,), width=2), (r[0], r[1]))
        layer.alpha_composite(text(TEXT['how_tape'], 28 * k, 500, DIM), (r[0] + round(26 * k), r[1] + round(20 * k)))
        # arcs, drawn large for smooth curves
        ss = 2
        big = Image.new('RGBA', (self.W * ss, self.H * ss), (0, 0, 0, 0))
        d = ImageDraw.Draw(big)
        for name, (p0, p1, p2) in self.arcs.items():
            pts = [bezier(p0, p1, p2, i / 60) for i in range(61)]
            d.line([(x * ss, y * ss) for x, y in pts], fill=FAINT + (255,), width=3 * ss, joint='curve')
            (x1, y1), (x2, y2) = pts[-4], pts[-1]
            ang = math.atan2(y2 - y1, x2 - x1)
            L = 16 * ss
            d.polygon([(x2 * ss, y2 * ss), (x2 * ss - L * math.cos(ang - 0.45), y2 * ss - L * math.sin(ang - 0.45)),
                       (x2 * ss - L * math.cos(ang + 0.45), y2 * ss - L * math.sin(ang + 0.45))], fill=FAINT + (255,))
        # decision -> tape, tape -> environment
        y = (self.DEC[1] + self.DEC[3]) // 2 if not self.sq else self.TAPE[1] + 60
        if self.sq:
            d.line([(300 * ss, 290 * ss), (300 * ss, 330 * ss)], fill=FAINT + (255,), width=3 * ss)
        else:
            d.line([(610 * ss, y * ss), (662 * ss, y * ss)], fill=FAINT + (255,), width=3 * ss)
        layer.alpha_composite(big.resize((self.W, self.H), Image.LANCZOS))
        labels = dict(a=TEXT['how_look'], d=TEXT['how_fresh'], e=TEXT['how_next'])
        for name, (p0, p1, p2) in self.arcs.items():
            mx, my = bezier(p0, p1, p2, 0.5)
            im = text(labels[name], 30 * k, 500, DIM)
            if name == 'a':
                pos = (mx - im.width / 2, my - im.height - 6)
            elif name == 'd':
                pos = (mx + 18, my - im.height / 2) if not self.sq else (874, 790)
            else:
                pos = (max(20, mx - im.width - 14), my) if not self.sq else (90, 626)
            layer.alpha_composite(im, (max(0, round(pos[0])), max(0, round(pos[1]))))
        return layer

    def app(self, t, scale=1.0):
        """The environment's screen: a message box with a blue Send button."""
        a = self.APP
        aw, ah = round((a[2] - a[0]) * scale), round((a[3] - a[1]) * scale)
        im = shape(aw, ah, 14 * scale, fill=(236, 239, 245, 255)).copy()
        d = ImageDraw.Draw(im)
        s = lambda r: tuple(round((v - o) * scale) for v, o in zip(r, (a[0], a[1], a[0], a[1])))
        for i, col in enumerate(((255, 95, 87), (254, 188, 46), (40, 200, 64))):
            d.ellipse(s((a[0] + 14 + 18 * i, a[1] + 12, a[0] + 24 + 18 * i, a[1] + 22)), fill=col)
        k = self.k
        sent = t >= self.click2
        focus = t >= self.click1 and not sent
        f = s(self.field)
        im.alpha_composite(shape(f[2] - f[0], f[3] - f[1], 10 * scale, fill=(255, 255, 255, 255),
                                 outline=(BLUE if focus else (200, 205, 215)) + (255,), width=3 if focus else 1.5), (f[0], f[1]))
        typed = '' if sent else 'hello'[:max(0, min(5, int((t - self.typed) / 0.05)))] if t >= self.typed else ''
        fs = round(30 * k * scale)
        if typed or not focus:
            label = text(typed or 'Message', fs, 400, (30, 34, 44) if typed else (150, 156, 170))
            im.alpha_composite(label, (f[0] + round(14 * scale), (f[1] + f[3] - label.height) // 2 + 2))
        if focus and int(t * 2.5) % 2 == 0:
            x = f[0] + round(14 * scale) + (text(typed, fs, 400, (30, 34, 44)).width - 4 if typed else 0)
            d.line((x + 2, f[1] + 0.25 * (f[3] - f[1]), x + 2, f[3] - 0.25 * (f[3] - f[1])), fill=BLUE, width=max(1, round(2 * scale)))
        b = s(self.button)
        flash = sent and t < self.click2 + 0.9
        im.alpha_composite(shape(b[2] - b[0], b[3] - b[1], 10 * scale, fill=((52, 199, 89) if flash else (10, 122, 255)) + (255,)), (b[0], b[1]))
        label = text('Sent' if flash else 'Send', fs, 600, WHITE)
        im.alpha_composite(label, ((b[0] + b[2] - label.width) // 2, (b[1] + b[3] - label.height) // 2 + 2))
        if sent:                                            # the message, sent
            bub = text('hello', fs, 500, WHITE)
            bw, bh = bub.width + round(30 * scale), bub.height + round(14 * scale)
            x, y = aw - bw - round(20 * scale), round(ah * 0.2)
            op = ease((t - self.click2) / 0.3)
            bb = shape(bw, bh, bh / 2, fill=(10, 122, 255, 255)).copy()
            bb.alpha_composite(bub, (round(15 * scale), round(5 * scale)))
            im.alpha_composite(bb if op >= 1 else _fade(bb, op), (x, y))
        return im

    def draw(self, c, t):
        k, P = self.k, self.p
        op_static = ease(t / 0.5)
        blit(c, self.static, 0, 0, op_static)
        # the environment's screen
        app = self.app(t)
        blit(c, app, self.APP[0], self.APP[1], op_static)
        for t0, r in ((self.click1, self.field), (self.click2, self.button)):   # click ripples
            if t0 <= t < t0 + 0.6:
                p = (t - t0) / 0.6
                dd = round(20 + 70 * ease(p))
                blit(c, ring(dd, BLUE + (255,), 4), (r[0] + r[2]) / 2 - dd / 2, (r[1] + r[3]) / 2 - dd / 2, 1 - p)
        if self.enter <= t < self.enter + 0.7:
            key = chip('⏎ enter', round(24 * k), WHITE, (60, 70, 92))
            blit(c, key, self.field[0], self.field[1] - key.height - 10, 1 - (t - self.enter) / 0.7)
        # glows on the active node
        for r, col, spans in ((self.DEC, BLUE, [(self.looks[0][2] - 0.1, self.lines1[-1][2]), (self.do_pill[1], self.lines2[-1][2])]),
                              (self.INS, PINK, [(self.looks[1][2] - 0.1, self.ins1[2] + 0.3), (self.looks[3][2] - 0.1, self.dur)]),
                              (self.ENV, MINT, [(self.click1 - 0.1, self.enter + 0.4), (self.click2 - 0.1, self.click2 + 0.5)])):
            g = max((window(t, a, b, 0.2) for a, b in spans), default=0)
            if g:
                blit(c, shape(r[2] - r[0] + 8, r[3] - r[1] + 8, 26, outline=col + (255,), width=3), r[0] - 4, r[1] - 4, g)
        # looks travelling along the arcs: a small copy of the screen
        for arc, t0, t1 in self.looks:
            if t0 <= t <= t1:
                p0, p1, p2 = self.arcs[arc]
                x, y = bezier(p0, p1, p2, ease_io((t - t0) / (t1 - t0)))
                thumb = self.app(t0, scale=0.38)
                frame = shape(thumb.width + 8, thumb.height + 8, 8, fill=WHITE + (255,)).copy()
                frame.alpha_composite(thumb, (4, 4))
                blit(c, frame, x - frame.width / 2, y - frame.height / 2, min(1, (t - t0) / 0.12, (t1 - t) / 0.12 + 0.3))
        # the decision model's reply, line by line; each line runs the moment it is complete
        tx, ty = self.TAPE[0] + round(30 * k), self.TAPE[1] + round(78 * k)
        step = round(64 * k)
        fade_old = 1 - ease((t - self.clear_tape) / 0.3) if t >= self.clear_tape else 1
        for group, op_g in ((self.lines1, fade_old), (self.lines2, 1.0)):
            if group is self.lines2 and t < self.clear_tape:
                continue
            for i, (s, t0, t1) in enumerate(group):
                if t < t0:
                    continue
                n = len(s) if t >= t1 else max(1, round(len(s) * (t - t0) / (t1 - t0)))
                col = DIM if s == 'ok' else WHITE
                im = text(s[:n], 36 * k, 500, col, mono=True)
                y = ty + i * step
                blit(c, im, tx, y, op_g)
                if t < t1 and int(t * 6) % 2 == 0:
                    blit(c, shape(round(18 * k), round(36 * k), 2, fill=BLUE + (255,)), tx + im.width + 2, y + 4, op_g)
                if s != 'ok' and t >= t1:                   # off it goes: a pulse to the environment, then "ran"
                    run = t1 + 0.25 * P
                    if t < run:
                        p = (t - t1) / (run - t1)
                        x0, x1 = tx + im.width + 20, self.ENV[0] + 10
                        blit(c, dot(round(16 * k), MINT + (255,)), x0 + (x1 - x0) * ease_io(p), y + 14 * k, op_g)
                    else:
                        tag = text('✓ ran', 28 * k, 600, MINT)
                        blit(c, tag, self.TAPE[2] - tag.width - 26 * k, y + 6 * k, op_g * appear(t, run, 0.2)[0])
        # the instruction model writes words, never coordinates
        ix, iy = self.INS[0] + round(34 * k), self.INS[1] + round(140 * k)
        for (s, t0, t1), until, col in ((self.ins1, self.looks[3][1], AMBER), (self.ins2, 1e9, MINT)):
            if t0 <= t < until:
                n = len(s) if t >= t1 else max(1, round(len(s) * (t - t0) / (t1 - t0)))
                op = 1 if until > 1e8 else window(t, t0, until, 0.15)
                blit(c, text(s[:n], 36 * k, 500, col, mono=True), ix, iy, op)
        a, b = self.do_pill
        if a <= t <= b:                                    # the next step travels back to the decision model
            p0, p1, p2 = self.arcs['e']
            x, y = bezier(p0, p1, p2, ease_io((t - a) / (b - a)))
            pill = chip('do "…"', round(26 * k), (30, 22, 4), AMBER)
            blit(c, pill, x - pill.width / 2, y - pill.height / 2, min(1, (b - t) / 0.12 + 0.2))
        # captions
        x0, y0, x1, y1 = self.cap_box
        for i, (a, b) in enumerate(self.caps):
            op = window(t, a, b if i < 3 else 1e9, 0.2)
            if op:
                im = text(TEXT['how'][i], 60 if not self.sq else 44, 600, WHITE, width=x1 - x0, align='center')
                blit(c, im, x0, (y0 + y1 - im.height) / 2, op)


def _fade(im, op):
    im = im.copy()
    im.putalpha(im.getchannel('A').point(lambda v: int(v * op)))
    return im


class Proof(Scene):
    """A real clip on one side, one honest caption on the other."""
    fade_in, fade_out = 0.0, 0.0

    def __init__(self, W, H, name, key, segments, dur=None, note_at=None):
        super().__init__(W, H)
        self.key, self.segments = key, segments
        self.dur = dur or segments[-1][1]
        self.note_at = note_at
        self.c = self.clip(name, (40, 300, 1040, 1045) if self.sq else (60, 60, 1190, 1020))

    def draw(self, c, t):
        src, label = play(self.segments, t)
        self.c.draw(c, src)
        kicker, stat, caption, note = TEXT[self.key]
        real = label == TEXT['real_time']
        ch = chip(label, 30 if not self.sq else 26, MINT if real else (30, 22, 4), MINT if real else AMBER, outline=real)
        if self.sq:
            blit(c, ch, 40, 40)
            blit(c, text(kicker, 34, 600, BLUE_SOFT), 40 + ch.width + 22, 40 + (ch.height - 42) / 2, appear(t, 0.05)[0])
            big = text(stat, 104, 800)
            op, dy = appear(t, 0.15)
            blit(c, big, 40, 108 + dy, op)
            cap = text(caption, 38, 500, SOFT, width=1000 - big.width - 50)
            op, dy = appear(t, 0.3)
            blit(c, cap, 40 + big.width + 40, 108 + (big.height - cap.height) / 2 + 8 + dy, op)
            return
        x, w = 1250, 610
        items = [(ch, 34, 0.0), (text(kicker, 40, 600, BLUE_SOFT, width=w), 18, 0.05), (text(stat, 160, 800), 26, 0.15),
                 (text(caption, 54, 500, WHITE, width=w), 36, 0.3)]
        if note:
            items.append((text(note, 32, 400, DIM, width=w), 0, self.note_at or 0.6))
        column(c, items, x, 540, t)


class Lines(Scene):
    """Small: the file list with line counts, next to Freefall."""

    def __init__(self, W, H, dur=6.0):
        super().__init__(W, H)
        self.dur = dur
        self.counts = [(p, wc(p), d) for p, d in TEXT['files']]
        self.core = self.counts[0][1] + self.counts[1][1]

    def draw(self, c, t):
        core = 'under 1,000' if self.core < 1000 else f'about {round(self.core, -2):,}'
        op, dy = appear(t, 0.0)
        blit(c, text(TEXT['lines_head'].format(core=core), 84, 800), 110, 80 + dy, op)
        y, step = 245, 66
        rows = self.counts[:2] + [None] + self.counts[2:]
        for i, row in enumerate(rows):
            op, dy = appear(t, 0.25 + 0.12 * i)
            if row is None:                                 # the core subtotal
                blit(c, shape(640, 3, 1, fill=FAINT + (255,)), 110, y + 4, op)
                blit(c, text(TEXT['lines_core'], 40, 700, BLUE_SOFT, mono=True), 110, y + 16 + dy, op)
                n = text(f'{self.core:,}', 40, 700, BLUE_SOFT, mono=True)
                blit(c, n, 750 - n.width, y + 16 + dy, op)
                y += step + 18
                continue
            path, n, desc = row
            blit(c, text(path, 40, 500, WHITE, mono=True), 110, y + dy, op)
            num = text(f'{n:,}', 40, 500, WHITE, mono=True)
            blit(c, num, 750 - num.width, y + dy, op)
            blit(c, text(desc, 36, 400, DIM), 800, y + 4 + dy, op)
            y += step
        # the bars, to scale
        grow = ease((t - 1.3) / 1.4)
        full = 1640
        for j, (label, n, col, value) in enumerate(((f'nanodive {TEXT["lines_core"]}', self.core, BLUE, f'{self.core:,} lines'),
                                                     (TEXT['freefall'], 21000, (92, 104, 132), TEXT['freefall_n']))):
            yb = 790 + j * 125
            op = appear(t, 1.1 + 0.15 * j)[0]
            blit(c, text(label, 34, 600, SOFT), 110, yb - 50, op)
            wbar = max(6, full * n / 21000 * grow)
            blit(c, shape(wbar, 40, 8, fill=col + (255,)), 110, yb, op)
            v = text(value, 34, 700, BLUE_SOFT if j == 0 else SOFT)
            if j == 0:
                blit(c, v, 110 + wbar + 22, yb + 1, op * min(1, grow * 3))
            else:
                blit(c, v, 110 + 1640 - v.width, yb - 50, op * min(1, grow * 2))


def highlight(line):
    """Just enough Python colouring for the code card."""
    if line.lstrip().startswith('#') or line.startswith('$'):
        if line.startswith('$'):
            return (('$ ', CODE['com']), (line[2:], CODE['txt']))
        return ((line, CODE['com']),)
    code, _, com = line.partition('#')
    out = []
    for tok in re.split(r"(\bclass\b|\bdef\b|\breturn\b|'[^']*'|\"[^\"]*\"|(?<=def )\w+|(?<=class )\w+)", code):
        if not tok:
            continue
        kind = 'kw' if tok in ('class', 'def', 'return') else 'str' if tok[0] in '\'"' else 'fn' if re.fullmatch(r'\w+', tok) and out and out[-1][0] in ('def ', 'class ') else 'txt'
        out.append((tok, CODE[kind]))
    if com:
        out.append(('#' + com, CODE['com']))
    return tuple(out)


class Extend(Scene):
    def __init__(self, W, H, dur=6.2):
        super().__init__(W, H)
        self.dur = dur
        n = wc('targets.py')
        self.side = [s.format(targets=round(n, -1)) for s in TEXT['extend_side']]
        self.code = ['class Targets:              # targets.py',
                     '    def observe(self):',
                     '        ...                 # draw the circles',
                     '        return jpeg         # what the model sees',
                     '    def act(self, verb, args):',
                     '        ...                 # hit or miss?',
                     "        return 'ok: hit circle 3'"]

    def draw(self, c, t):
        op, dy = appear(t, 0.0)
        blit(c, text(TEXT['extend_head'], 84, 800), 110, 70 + dy, op)
        op, dy = appear(t, 0.2)
        blit(c, shape(1010, 470, 22, fill=CARD + (255,), outline=CARD_EDGE + (255,), width=2), 110, 200 + dy, op)
        for i, line in enumerate(self.code):
            blit(c, runs(highlight(line), 30, 500, mono=True), 150, 242 + i * 58 + dy, op)
        x, y = 1180, 225
        for i, s in enumerate(self.side):
            op, dy = appear(t, 0.5 + 0.35 * i)
            im = text(s, 46 if i == 0 else 38, 700 if i == 0 else 500, WHITE if i == 0 else SOFT, width=640)
            blit(c, im, x, y + dy, op)
            y += im.height + (30 if i == 0 else 22)
        op, dy = appear(t, 1.6)
        blit(c, shape(1700, 300, 22, fill=(8, 12, 22, 255), outline=CARD_EDGE + (255,), width=2), 110, 710 + dy, op)
        for i, line in enumerate(TEXT['extend_cmds']):
            op, dy = appear(t, 1.7 + 0.45 * (i // 2))
            blit(c, runs(highlight(line), 34, 500, mono=True), 150, 740 + i * 64 + dy, op)


class Tiles(Scene):
    """The same loop: desktop, web page, robot, side by side, all at real speed."""

    def __init__(self, W, H, dur=4.2):
        super().__init__(W, H)
        self.dur = dur
        tw, gap = 540, 50
        x0 = (W - 3 * tw - 2 * gap) // 2
        self.tiles = [(self.clip(name, (x0 + i * (tw + gap), 230, x0 + i * (tw + gap) + tw, 800), radius=14), start)
                      for i, (name, start) in enumerate((('calendar', 9.0), ('desktop', 8.3), ('robot', 14.9)))]
        self.x0, self.tw, self.gap = x0, tw, gap

    def draw(self, c, t):
        head = text(TEXT['same_loop'], 62, 800, WHITE, width=1700, align='center')
        op, dy = appear(t, 0.0)
        blit(c, head, (self.W - head.width) / 2, 80 + dy, op)
        for i, (clip, start) in enumerate(self.tiles):
            op, dy = appear(t, 0.15 + 0.12 * i)
            clip.draw(c, start + t, op, dy)
            a, b = TEXT['tiles'][i]
            x = self.x0 + i * (self.tw + self.gap)
            blit(c, text(a, 38, 600, WHITE, mono=a.endswith('.py')), x, 850 + dy, op)
            blit(c, text(b, 34, 400, DIM), x, 905 + dy, op)


class Close(Scene):
    fade_out = 0.0

    def __init__(self, W, H, dur=5.0, url='', square_lines=False):
        super().__init__(W, H)
        self.dur, self.url, self.square_lines = dur, url, square_lines
        self.core = wc('nano.py') + wc('desktop.py')

    def draw(self, c, t):
        k = 0.6 if self.sq else 1.0
        name = text(TEXT['name'], 170 * k, 800)
        ptr = pointer(round(134 * k))
        items = [(None, 0.0, 50 * k),
                 (text(TEXT['tagline'] + '.', 72 * k if not self.sq else 52, 500, BLUE_SOFT), 0.25, 30 * k),
                 (text(TEXT['close_line'], 72 * k if not self.sq else 52, 700, WHITE), 0.6, 70 * k)]
        if self.square_lines:
            core = '1,000' if self.core < 1000 else f'{round(self.core, -2) + 100:,}'
            items.append((text(TEXT['square_lines'].format(core=core), 36, 500, DIM), 1.0, 46))
        cmd = runs((('$ ', DIM), (TEXT['command'], MINT)), 38 if not self.sq else 25, 500, mono=True)
        box = shape(cmd.width + 80 * k + 20, cmd.height + 50 * k, 18, fill=(8, 12, 22, 255), outline=CARD_EDGE + (255,), width=2)
        items.append((box, 1.1, 40 * k))
        if self.url:
            items.append((text(self.url, 46 * k if not self.sq else 34, 600, WHITE), 1.4, 0))
        heights = [name.height if im is None else im.height for im, _, _ in items]
        y = (self.H - sum(heights) - sum(g for _, _, g in items[:-1])) / 2
        for (im, t0, gap), h in zip(items, heights):
            op, dy = appear(t, t0)
            if im is None:                                  # the name, with its pointer
                x0 = (self.W - ptr.width - 24 * k - name.width) / 2
                blit(c, ptr, x0, y + 26 * k + dy, op)
                blit(c, name, x0 + ptr.width + 24 * k, y + dy, op)
            else:
                blit(c, im, (self.W - im.width) / 2, y + dy, op)
                if im is box:
                    blit(c, cmd, (self.W - im.width) / 2 + 40 * k + 10, y + 25 * k + 2 + dy, op)
            y += h + gap


class Card(Scene):
    """A short end card for the GIF."""

    def __init__(self, W, H, dur=1.7):
        super().__init__(W, H)
        self.dur = dur

    def draw(self, c, t):
        name = text(TEXT['name'], 170, 800)
        ptr = pointer(134)
        wide = ptr.width + 24 + name.width
        x0 = (self.W - wide) / 2
        op, dy = appear(t, 0.0, 0.3)
        blit(c, ptr, x0, 330 + 26 + dy, op)
        blit(c, name, x0 + ptr.width + 24, 330 + dy, op)
        for i, (s, col, wgt) in enumerate(((TEXT['tagline'] + '.', BLUE_SOFT, 500), (TEXT['close_line'], WHITE, 700))):
            im = text(s, 72, wgt, col)
            op, dy = appear(t, 0.15 + 0.15 * i, 0.3)
            blit(c, im, (self.W - im.width) / 2, 580 + i * 110 + dy, op)


# -------------------------------------------------------------------------------------- the cuts
def wide(W=1920, H=1080, url=''):
    R, X = TEXT['real_time'], lambda n: f'{n}× SPEED'
    return [
        Hook(W, H, 7.0),
        Title(W, H, 3.8),
        How(W, H),
        # request at 1.46 s in shopping.mp4, finished 5.91 s later: real time
        Proof(W, H, 'shopping', 'reminders', [(0, 6.6, 1.3, 7.9, R)]),
        # request at 1.46 s, finished at 56.4 s: shown at 8x, then the last frame held
        Proof(W, H, 'freeform', 'freeform', [(0, 6.9, 1.3, 56.5, X(8)), (6.9, 7.6, 56.5, 56.5, X(8))]),
        # sort the blocks: request at 1.55 s, done at about 10 s (the arm's moves at simulated speed): 2x
        Proof(W, H, 'robot', 'robot', [(0, 4.8, 1.3, 10.9, X(2)), (4.8, 5.6, 10.9, 10.9, X(2))], note_at=1.6),
        # Aim: the burst of ten clicks is at 4.56-4.83 s in speed.mp4; real time, then the burst again 4x slower
        Proof(W, H, 'speed', 'speed', [(0, 3.4, 3.2, 6.6, R), (3.4, 5.8, 4.45, 5.05, TEXT['replay']),
                                       (5.8, 6.8, 5.05, 5.05, TEXT['replay'])], note_at=2.2),
        Lines(W, H, 6.0),
        Extend(W, H, 6.2),
        Tiles(W, H, 4.2),
        Close(W, H, 5.0, url),
    ]


def square(S=1080, url=''):
    R, X = TEXT['real_time'], lambda n: f'{n}× SPEED'
    return [
        Hook(S, S, 6.6),
        How(S, S, pace=0.88),
        Proof(S, S, 'shopping', 'reminders', [(0, 6.6, 1.3, 7.9, R)]),
        Proof(S, S, 'freeform', 'freeform', [(0, 4.6, 1.3, 56.5, X(12)), (4.6, 5.2, 56.5, 56.5, X(12))]),
        Proof(S, S, 'robot', 'robot', [(0, 3.2, 1.3, 10.9, X(3)), (3.2, 3.8, 10.9, 10.9, X(3))]),
        Proof(S, S, 'speed', 'speed', [(0, 3.4, 3.2, 6.6, R), (3.4, 4.0, 6.6, 6.6, R)]),
        Close(S, S, 5.0, url, square_lines=True),
    ]


def gif(W=1920, H=1080):
    R, X = TEXT['real_time'], lambda n: f'{n}× SPEED'
    return [
        Hook(W, H, 6.0),
        Proof(W, H, 'robot', 'robot', [(0, 3.2, 1.3, 10.9, X(3)), (3.2, 3.5, 10.9, 10.9, X(3))], note_at=9),
        Proof(W, H, 'speed', 'speed', [(0, 3.4, 3.2, 6.6, R)], note_at=9),
        Card(W, H, 1.8),
    ]


def frames(scenes, fps):
    """Every frame of a cut, in order, with fades between scenes."""
    total = sum(s.dur for s in scenes)
    n = round(total * fps)
    i, t0 = 0, 0.0
    for f in range(n):
        t = f / fps
        while t >= t0 + scenes[i].dur and i < len(scenes) - 1:
            scenes[i].close()
            t0 += scenes[i].dur
            i += 1
        s, lt = scenes[i], t - t0
        img = s.frame(lt)
        a = 1.0
        if s.fade_in and lt < s.fade_in:
            a = lt / s.fade_in
        if s.fade_out and lt > s.dur - s.fade_out:
            a = min(a, (s.dur - lt) / s.fade_out)
        if a < 1:
            img = Image.blend(s.bg, img, max(0.0, a))
        yield img
    scenes[i].close()


def encode(scenes, out, size, fps=FPS):
    W, H = size
    cmd = [FF, '-y', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(fps), '-i', '-',
           '-vf', 'scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709',
           '-c:v', 'libx264', '-preset', 'slow',
           '-crf', '18', '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709',
           '-movflags', '+faststart', '-an', out]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    t = time.time()
    for k, img in enumerate(frames(scenes, fps)):
        p.stdin.write(img.tobytes())
        if k % 150 == 0:
            print(f'  {os.path.basename(out)}: frame {k}  ({time.time() - t:.0f} s)', flush=True)
    p.stdin.close()
    if p.wait():
        sys.exit(f'ffmpeg failed on {out}')


def make_gif(scenes, out, fps=10, width=960):
    tmp = os.path.join(tempfile.mkdtemp(), 'gif.mp4')
    W, H = 1920, 1080
    p = subprocess.Popen([FF, '-y', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(fps),
                          '-i', '-', '-vf', f'scale={width}:-2:flags=lanczos', '-c:v', 'libx264', '-crf', '8',
                          '-pix_fmt', 'yuv444p', tmp], stdin=subprocess.PIPE)
    for img in frames(scenes, fps):
        p.stdin.write(img.tobytes())
    p.stdin.close()
    p.wait()
    subprocess.run([FF, '-y', '-v', 'error', '-i', tmp, '-vf',
                    'split[a][b];[a]palettegen=max_colors=160:stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle',
                    '-loop', '0', out], check=True)
    os.remove(tmp)


def main():
    ap = argparse.ArgumentParser(description='render the nanodive promo videos')
    ap.add_argument('--only', nargs='*', default=['wide', 'square', 'gif', 'poster'], choices=['wide', 'square', 'gif', 'poster'])
    ap.add_argument('--url', default=URL, help='a link for the last card, e.g. github.com/you/nanodive')
    ap.add_argument('--stills', nargs=2, metavar=('CUT', 'TIMES'), help='save PNGs of a cut (wide, square or gif) at these comma-separated times')
    ap.add_argument('--out', help='where the files go (default: assets/; for --stills, this folder)')
    a = ap.parse_args()
    a.out = a.out or (os.getcwd() if a.stills else ASSETS)
    cuts = dict(wide=lambda: wide(url=a.url), square=lambda: square(url=a.url), gif=gif)
    if a.stills:
        scenes = cuts[a.stills[0]]()
        for want in [float(x) for x in a.stills[1].split(',')]:
            t0 = 0.0
            for s in scenes:
                if want < t0 + s.dur or s is scenes[-1]:
                    path = os.path.join(a.out, f'still-{a.stills[0]}-{want:05.1f}.png')
                    s.frame(want - t0).save(path)
                    s.close()
                    print(path)
                    break
                t0 += s.dur
        return
    os.makedirs(a.out, exist_ok=True)
    if 'wide' in a.only:
        encode(wide(url=a.url), os.path.join(a.out, 'promo.mp4'), (1920, 1080))
    if 'square' in a.only:
        encode(square(url=a.url), os.path.join(a.out, 'promo-square.mp4'), (1080, 1080))
    if 'gif' in a.only:
        make_gif(gif(), os.path.join(a.out, 'promo.gif'))
    if 'poster' in a.only:
        h = Hook(1920, 1080, poster=True)
        h.frame(5.8).save(os.path.join(a.out, 'promo-poster.png'))
        h.close()
    for name in ('promo.mp4', 'promo-square.mp4', 'promo.gif', 'promo-poster.png'):
        path = os.path.join(a.out, name)
        if os.path.exists(path):
            print(f'{path}  {os.path.getsize(path) / 1e6:.1f} MB')


if __name__ == '__main__':
    main()

#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pillow>=11", "numpy>=2", "imageio-ffmpeg>=0.5"]
# ///
"""promo: the NanoSkydive promo videos, cut to an original soundtrack, rendered from the demo clips in assets/.

    uv run demo/promo.py                         # all four: promo.mp4 and promo-square.mp4 (with sound), promo.gif, promo-poster.png
    uv run demo/promo.py --only wide gif         # some of: wide square gif poster
    uv run demo/promo.py --url github.com/you/NanoSkydive        # put a link on the last card
    uv run demo/promo.py --stills wide 3,20.5 --out /tmp/x       # single frames as PNG, for checking
    uv run demo/promo.py --track --out /tmp/x                    # only the soundtracks (WAV), with their levels

Offline: no screen, no models, no network, no samples. The music is synthesized here from sine waves, saws and
noise. Every word on screen is in TEXT; change one and run the first command again (about a minute).

How the edit and the music fit together: the tempo is 120 BPM, so a beat is 0.5 s and a bar is 2 s. Every
scene lasts a whole number of beats and every pop, reveal and cut inside a scene is placed on a beat or an
eighth, so they all land on the music. The soundtrack is built from the same scene list: each scene has an
energy (intro, verse, groove, drop, peak, break, outro) that chooses the drum, bass and chord patterns, and
each cut has a transition (whip, rise, zoom, wipe, cut) that chooses its sound (a whoosh, a riser and an
impact, a crash). Change the edit and the music follows.

Honesty rules kept on screen: clips played at their own speed say REAL TIME; clips played faster or slower
say so (8× SPEED, REPLAY · 4× SLOWER); the diagram is an illustration; the only numbers are measured ones
(see the notes beside them) and line counts read from the files at build time.
"""
import argparse, functools, math, os, re, shutil, subprocess, sys, tempfile, time, wave

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, 'assets')
URL = 'github.com/TianyuCodings/NanoSkydive'   # e.g. 'github.com/you/NanoSkydive': shown on the last card when set (or pass --url)
FPS, SRC_FPS = 30, 20
BPM = 120
BEAT = 60 / BPM     # 0.5 s
BAR = 4 * BEAT      # 2 s

# --------------------------------------------------------------------------------------- every word
TEXT = dict(
    name=('Nano', 'Skydive'),                      # the wordmark, in two colours
    tagline='An open, tiny Skydive.',
    prompt='nanoskydive> ',
    request='move my creative review to tomorrow at 2 pm',
    # hook: assets/calendar.mp4, request 1 of 5 (measured in that take: first action 1.07 s, done 5.20 s)
    say='Say it.',
    does='It does it.',
    hook_first=('1.1 s', 'first action'),
    hook_done=('5.2 s', 'done'),
    hook_note='Real macOS Calendar. Real time, one take.',
    # title
    pills=['Two off-the-shelf vision models', 'One small loop', 'Nothing trained', 'No app'],
    # how it works (the diagram is an illustration, not a recording)
    how=['One look: the decision model gets a screenshot.',
         'It writes commands, one per line. Each line runs the moment it is written.',
         'An instruction model checks the result and plans the next step in words. It never writes coordinates.',
         'Look, act, check, until it says done.'],
    how_tag='ILLUSTRATION',
    how_dec=('decision model', 'looks, writes commands'),
    how_ins=('instruction model', 'checks, plans in words'),
    how_env=('environment', 'observe() · act()'),
    how_tape='its reply, line by line',
    how_look='one look', how_fresh='a fresh look', how_next='next step, in words',
    # proof: (kicker, big number, caption, footnote); all measured in real runs
    real_words=['Real', 'apps.'],
    reminders=('Safari → Reminders', '5.9 s', 'All 8 ingredients of a recipe, added to a shopping list.', ''),
    freeform=('Freeform, plan-first mode', '55 s', 'Drew a Look → Decide → Act flowchart with arrows.', ''),
    robot=('MuJoCo robot arm', '≈ 1 s', 'of thinking to sort three blocks onto their pads. 20 of 20 tasks solved.',
           'The arm moves at simulated speed; the world waits while the models think.'),
    speed=('Ten targets, one still screen', '0.25 s', 'Ten clicks from one look.',
           '363 clicks a minute on synthetic circles. 1.1 to 1.3 s a look when every click needs a fresh one.'),
    real_time='REAL TIME', replay='REPLAY · 4× SLOWER', real_clips='REAL CLIPS · 1×',
    # montage
    same_loop='The same loop drives a desktop, a web page and a robot.',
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
    # close
    close_words=['No app.', 'No training.', 'Fork it.'],
    command='uv run nano.py "move my creative review to tomorrow at 2 pm"',
    square_lines='Core under {core} lines. Freefall: about 21,000.',
)

# ------------------------------------------------------------------------------------------- style
BG = (246, 244, 239)                                  # warm off-white
INK, INK2, INK3 = (16, 18, 24), (84, 90, 104), (150, 156, 168)
LINE, DOTS = (225, 221, 212), (221, 216, 207)
CARD, TAPE = (255, 255, 255), (243, 241, 236)
BLUE, CORAL, GREEN, AMBER = (37, 86, 255), (255, 84, 51), (13, 150, 84), (255, 190, 40)
DARK = (19, 21, 28)                                   # the terminal card
CODE = dict(kw=(124, 58, 237), fn=(37, 99, 235), str=(21, 128, 61), com=(138, 143, 153), txt=(30, 33, 40))
TERM = dict(com=(120, 128, 146), txt=(232, 236, 244), prompt=(120, 128, 146), cmd=(90, 214, 150))

SANS = '/System/Library/Fonts/SFNS.ttf'
MONO = '/System/Library/Fonts/SFNSMono.ttf'


@functools.lru_cache(maxsize=None)
def font(size, weight=400, mono=False):
    size = max(6, round(size))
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
def text(s, size, weight=400, color=INK, mono=False, width=None, lh=1.2, align='left'):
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


def blit_scaled(canvas, im, x, y, scale=1.0, op=1.0, anchor='c'):
    """Blit with a scale around an anchor: 'c' centre at (x, y), 'l' left-middle at (x, y)."""
    if op <= 0.003:
        return
    if abs(scale - 1) > 0.002:
        im = im.resize((max(1, round(im.width * scale)), max(1, round(im.height * scale))), Image.BICUBIC)
    if anchor == 'c':
        blit(canvas, im, x - im.width / 2, y - im.height / 2, op)
    else:
        blit(canvas, im, x, y - im.height / 2, op)


@functools.lru_cache(maxsize=768)
def shape(w, h, r, fill=None, outline=None, width=2, ss=3):
    """A rounded rectangle as an antialiased RGBA sprite (drawn large, scaled down)."""
    w, h = max(1, round(w)), max(1, round(h))
    im = Image.new('RGBA', (w * ss, h * ss), (0, 0, 0, 0))
    ImageDraw.Draw(im).rounded_rectangle((0, 0, w * ss - 1, h * ss - 1), r * ss, fill=fill, outline=outline,
                                         width=round(width * ss) if outline else 0)
    return im.resize((w, h), Image.LANCZOS)


@functools.lru_cache(maxsize=256)
def shadow(w, h, r, blur=28, alpha=46):
    pad = blur * 3
    im = Image.new('RGBA', (round(w) + 2 * pad, round(h) + 2 * pad), (0, 0, 0, 0))
    ImageDraw.Draw(im).rounded_rectangle((pad, pad, pad + w, pad + h), r, fill=(40, 34, 20, alpha))
    return im.filter(ImageFilter.GaussianBlur(blur)), pad


def card(canvas, x, y, w, h, r=24, op=1.0, fill=CARD, edge=LINE, lift=18):
    """A white card with a soft shadow."""
    sh, pad = shadow(round(w), round(h), r)
    blit(canvas, sh, x - pad, y - pad + lift, op)
    blit(canvas, shape(w, h, r, fill=fill + (255,), outline=edge + (255,) if edge else None, width=1.5), x, y, op)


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


def label_chip(label, size):
    """REAL TIME in green; anything not real time in amber."""
    if label in (TEXT['real_time'], TEXT['real_clips']):
        return chip(label, size, (255, 255, 255), GREEN)
    return chip(label, size, INK, AMBER)


@functools.lru_cache(maxsize=16)
def pointer(h, color=BLUE):
    """A mouse pointer, the logo's mark."""
    ss, pts = 4, [(0, 0), (0, 15.5), (4.1, 11.9), (6.8, 18), (9.3, 16.9), (6.7, 11), (12, 10.6)]
    k = h * ss / 18
    im = Image.new('RGBA', (round(12.4 * k), round(18.4 * k)), (0, 0, 0, 0))
    ImageDraw.Draw(im).polygon([(x * k + ss, y * k + ss) for x, y in pts], fill=color)
    return im.resize((im.width // ss, im.height // ss), Image.LANCZOS)


@functools.lru_cache(maxsize=16)
def wordmark(size):
    """The pointer and NanoSkydive, as one image."""
    a, b = TEXT['name']
    name = runs(((a, INK), (b, BLUE)), size, 900)
    ptr = pointer(round(size * 0.78))
    gap = round(size * 0.14)
    im = Image.new('RGBA', (ptr.width + gap + name.width, max(ptr.height, name.height)), (0, 0, 0, 0))
    im.alpha_composite(ptr, (0, round(size * 0.16)))
    im.alpha_composite(name, (ptr.width + gap, 0))
    return im


# ------------------------------------------------------------------------------------------- motion
def clamp(p):
    return min(1.0, max(0.0, p))


def ease(p):
    return 1 - (1 - clamp(p)) ** 3


def ease_io(p):
    p = clamp(p)
    return 3 * p * p - 2 * p * p * p


def back(p, s=1.9):
    """Ease out with an overshoot: the 'pop'."""
    p = clamp(p) - 1
    return 1 + (s + 1) * p ** 3 + s * p ** 2


def pop(t, t0, d=0.3, start=0.6):
    """Opacity and scale of an element that pops in at t0 (a beat)."""
    if t < t0:
        return 0.0, start
    return clamp((t - t0) / 0.07), start + (1 - start) * back((t - t0) / d)


def rise(t, t0, d=0.35, dist=36):
    """Opacity and upward slide of an element that rises in at t0."""
    if t < t0:
        return 0.0, dist
    e = ease((t - t0) / d)
    return e, (1 - e) * dist


def window(t, t0, t1, d=0.2):
    if t < t0 or t > t1:
        return 0.0
    return min(1.0, (t - t0) / d, (t1 - t) / d) if d else 1.0


def pulse(tg, depth=0.012):
    """A small swell on every beat (tg: time in the whole cut)."""
    return 1 + depth * math.exp(-(tg % BEAT) / 0.09)


def keys(t, frames):
    """Interpolate keyframes [(t, (values...)), ...] with eased steps."""
    if t <= frames[0][0]:
        return frames[0][1]
    for (t0, a), (t1, b) in zip(frames, frames[1:]):
        if t <= t1:
            e = ease_io((t - t0) / (t1 - t0)) if t1 > t0 else 1
            return tuple(x + (y - x) * e for x, y in zip(a, b))
    return frames[-1][1]


def bezier(p0, p1, p2, s):
    u = 1 - s
    return (u * u * p0[0] + 2 * u * s * p1[0] + s * s * p2[0], u * u * p0[1] + 2 * u * s * p1[1] + s * s * p2[1])


@functools.lru_cache(maxsize=4)
def background(W, H):
    """Off-white, two soft colour glows, and a faint dot grid like a whiteboard."""
    im = Image.new('RGB', (W, H), BG)
    n = 256
    glow = Image.new('L', (n, n))
    glow.putdata([int(255 * max(0.0, 1 - math.hypot(x - n / 2, y - n / 2) / (n / 2)) ** 2) for y in range(n) for x in range(n)])
    for cx, cy, col, strength, size in ((0.06, 0.02, BLUE, 0.10, 1.1), (0.98, 1.0, CORAL, 0.08, 0.9)):
        g = glow.resize((round(W * size), round(W * size)), Image.BICUBIC)
        im.paste(Image.new('RGB', g.size, col), (round(cx * W - g.width / 2), round(cy * H - g.height / 2)), g.point(lambda v: int(v * strength)))
    step = 36 if W > H else 34
    tile = Image.new('RGBA', (step * 4, step * 4), (0, 0, 0, 0))
    ImageDraw.Draw(tile).ellipse((step * 2 - 6, step * 2 - 6, step * 2 + 6, step * 2 + 6), fill=DOTS + (255,))
    tile = tile.resize((step, step), Image.LANCZOS)
    for y in range(0, H, step):
        for x in range(0, W, step):
            im.paste(tile, (x, y), tile)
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
            sys.exit('needs ffmpeg: run with `uv run demo/promo.py`')
        return exe


FF = ffmpeg()


# -------------------------------------------------------------------------------------------- clips
@functools.lru_cache(maxsize=None)
def probe(path):
    info = subprocess.run([FF, '-hide_banner', '-i', path], capture_output=True, text=True).stderr
    w, h = re.search(r'Video:.*?, (\d{2,5})x(\d{2,5})', info).groups()
    return int(w), int(h)


class Clip:
    """One of assets/*.mp4 in a box, read in order through ffmpeg at full size, so a zoom stays sharp."""

    def __init__(self, name, box, radius=22):
        self.path = os.path.join(ASSETS, name + '.mp4')
        self.sw, self.sh = probe(self.path)
        bw, bh = box[2] - box[0], box[3] - box[1]
        s = min(bw / self.sw, bh / self.sh)
        self.w, self.h = round(self.sw * s), round(self.sh * s)
        self.x, self.y = box[0] + (bw - self.w) // 2, box[1] + (bh - self.h) // 2
        self.radius, self.proc, self.idx, self.frame = radius, None, None, None

    def _open(self, idx):
        self.close()
        self.proc = subprocess.Popen([FF, '-v', 'error', '-ss', f'{max(0, idx - 0.25) / SRC_FPS:.4f}', '-i', self.path,
                                      '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.idx = idx - 1

    def get(self, src_t):
        idx = max(0, round(src_t * SRC_FPS))
        if self.proc is None or idx < self.idx or idx - self.idx > 160:
            self._open(idx)
        n = self.sw * self.sh * 3
        while self.idx < idx:
            b = self.proc.stdout.read(n)
            if len(b) < n:                                   # past the end: keep the last frame
                break
            self.frame, self.idx = Image.frombytes('RGB', (self.sw, self.sh), b), self.idx + 1
        return self.frame

    def draw(self, canvas, src_t, zoom=1.0, fx=0.5, fy=0.5, op=1.0, dx=0.0, dy=0.0, scale=1.0):
        """zoom > 1 crops into the frame around (fx, fy), as fractions of its width and height."""
        frame = self.get(src_t)
        w, h = round(self.w * scale), round(self.h * scale)
        x, y = self.x + (self.w - w) / 2 + dx, self.y + (self.h - h) / 2 + dy
        sh, pad = shadow(w, h, self.radius, 30, 60)
        blit(canvas, sh, x - pad, y - pad + 22, op)
        if frame is not None:
            cw, ch = self.sw / zoom, self.sh / zoom
            cx = min(max(fx * self.sw, cw / 2), self.sw - cw / 2)
            cy = min(max(fy * self.sh, ch / 2), self.sh - ch / 2)
            img = frame.crop((round(cx - cw / 2), round(cy - ch / 2), round(cx + cw / 2), round(cy + ch / 2))).resize((w, h), Image.BICUBIC)
            mask = shape(w, h, self.radius, fill=(255, 255, 255, 255)).getchannel('A')
            if op < 0.997:
                mask = mask.point(lambda v: int(v * op))
            canvas.paste(img, (round(x), round(y)), mask)
        blit(canvas, shape(w, h, self.radius, outline=(0, 0, 0, 30), width=1.5), x, y, op)

    def close(self):
        if self.proc:
            self.proc.kill()
            self.proc.wait()
            self.proc = None


def play(segments, t):
    """segments: [(scene_t0, scene_t1, src_t0, src_t1, label)] -> (src_t, label) at scene time t."""
    for seg in segments:
        a, b, s0, s1, label = seg
        if t < b or seg is segments[-1]:
            p = clamp((t - a) / (b - a)) if b > a else 1.0
            return s0 + (s1 - s0) * p, label
    return segments[-1][3], segments[-1][4]


# ------------------------------------------------------------------------------------------- scenes
class Scene:
    """A stretch of the cut. energy picks the music under it; trans is how it enters (and the sound of that)."""
    dur, energy, trans, build, hit = 4.0, 'groove', 'cut', 0.0, False

    def __init__(self, W, H, dur=None):
        self.W, self.H, self.sq = W, H, W == H
        self.k = 1.0 if W > H else 0.62
        self.bg = background(W, H)
        self.clips, self.start = [], 0.0
        if dur:
            self.dur = dur
        self.sfx = []                                       # (scene time, kind): small sounds on the beat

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


class Intro(Scene):
    """Frame 0 is the README hero: Say it., and a prompt the request is typed into, then Enter."""
    energy, dur = 'intro', 2.0

    def __init__(self, W, H, dur=None):
        super().__init__(W, H, dur)
        self.sfx = [(1.5, 'enter')]

    def draw(self, c, t):
        sq = self.sq
        blit(c, wordmark(round(44 if not sq else 34)), 90 if not sq else 50, 64 if not sq else 50)
        say = text(TEXT['say'], 250 if not sq else 190, 900)
        blit_scaled(c, say, self.W / 2, (420 if not sq else 390), pulse(self.start + t))
        f = 40 if not sq else 27
        pw, ph = (1500 if not sq else 980), (150 if not sq else 120)
        x, y = (self.W - pw) / 2, (660 if not sq else 630)
        entered = t >= 1.5
        card(c, x, y, pw, ph, 30, edge=BLUE if entered else LINE)
        n = max(0, min(len(TEXT['request']), int((t - 0.25) / 1.15 * len(TEXT['request'])))) if t > 0.25 else 0
        line = runs(((TEXT['prompt'], INK3), (TEXT['request'][:n], INK)), f, 500, mono=True)
        tx, ty = x + 50 * (1 if not sq else 0.7), y + (ph - line.height) / 2 + 2
        blit(c, line, tx, ty)
        if not entered and int(t * 4) % 2 == 0:              # the caret blinks on the eighths
            blit(c, shape(round(f * 0.55), round(f * 1.15), 3, fill=BLUE + (255,)), tx + line.width + 2, ty + f * 0.08)
        if entered:
            op, s = pop(t, 1.5, 0.25)
            key = chip('⏎ enter', round(f * 0.8), (255, 255, 255), BLUE)
            blit_scaled(c, key, self.W / 2, y + ph + 30 + key.height / 2, s, op)


class Hook(Scene):
    """The real Calendar take, in real time, with a punch-in while the event moves."""
    energy, trans, build, hit = 'groove', 'rise', 2.0, True
    SRC = 1.46                                              # the request is typed at 1.46 s in calendar.mp4; the next at 8.96 s

    def __init__(self, W, H, dur=6.0):
        super().__init__(W, H, dur)
        self.cal = self.clip('calendar', (40, 330, 1040, 1050) if self.sq else (850, 50, 1860, 1030))
        self.sfx = [(1.5, 'ding'), (2.0, 'blip'), (5.5, 'ding')]
        # zoom on Wednesday while the event moves, back out to show the clock at 'finished'
        self.zoom = [(0, (1.0, 0.5, 0.5)), (1.0, (1.0, 0.5, 0.5)), (1.5, (1.25, 0.53, 0.58)), (4.75, (1.25, 0.53, 0.58)),
                     (5.25, (1.0, 0.5, 0.5))]

    def draw(self, c, t):
        z, fx, fy = keys(t, self.zoom)
        self.cal.draw(c, self.SRC + t, z, fx, fy)
        rt = label_chip(TEXT['real_time'], 28 if not self.sq else 24)
        if self.sq:
            blit(c, rt, 40, 40)
            blit(c, text(f'“{TEXT["request"]}”', 30, 500, INK2), 40 + rt.width + 20, 46)
            op, s = pop(t, 1.5)
            blit_scaled(c, text(TEXT['does'], 96, 900, BLUE), 40, 160, s, op, anchor='l')
            for i, ((num, lab), t0) in enumerate(((TEXT['hook_first'], 2.0), (TEXT['hook_done'], 5.5))):
                op, s = pop(t, t0)
                im = runs(((num + ' ', INK), (lab, INK2)), 40, 700)
                blit_scaled(c, im, 40 + i * 400, 262, s, op, anchor='l')
            return
        x, w = 110, 660
        blit(c, rt, x, 110)
        blit(c, text(f'“{TEXT["request"]}”', 46, 500, INK2, width=w), x, 200)
        op, s = pop(t, 1.5)
        blit_scaled(c, text(TEXT['does'], 128, 900, BLUE), x, 440, s, op, anchor='l')
        for i, ((num, lab), t0) in enumerate(((TEXT['hook_first'], 2.0), (TEXT['hook_done'], 5.5))):
            op, s = pop(t, t0)
            blit_scaled(c, text(num, 110, 800, INK), x, 640 + i * 160, s, op, anchor='l')
            op2, dy = rise(t, t0 + 0.1)
            blit(c, text(lab, 38, 600, INK2), x + text(num, 110, 800).width + 24, 640 + i * 160 - 4 + dy, op2)
        blit(c, text(TEXT['hook_note'], 30, 500, INK3), x, 960)


class Title(Scene):
    energy, trans, build, hit = 'drop', 'zoom', 0.0, True

    def __init__(self, W, H, dur=6.0):
        super().__init__(W, H, dur)

    def draw(self, c, t):
        k, sq = self.k, self.sq
        op, s = pop(t, 0.0, 0.35, 0.5)
        blit_scaled(c, wordmark(round(210 * k)), self.W / 2, 330 * (1 if not sq else 1.05), s * pulse(self.start + t, 0.008), op)
        op, dy = rise(t, 1.0)
        tag = text(TEXT['tagline'], 70 * k if not sq else 46, 600, INK2)
        blit(c, tag, (self.W - tag.width) / 2, (500 if not sq else 430) + dy, op)
        pills = [self.pill(p, i) for i, p in enumerate(TEXT['pills'])]
        rows = [pills[:2], pills[2:]] if not sq else [pills[:1], pills[1:2], pills[2:]]
        y = 640 if not sq else 560
        n = 0
        for row in rows:
            gap = 28
            wsum = sum(p.width for p in row) + gap * (len(row) - 1)
            x = (self.W - wsum) / 2
            for p in row:
                op, s = pop(t, 2.0 + 0.5 * n)
                blit_scaled(c, p, x + p.width / 2, y + p.height / 2, s, op)
                x += p.width + gap
                n += 1
            y += row[0].height + 26

    @functools.lru_cache(maxsize=8)
    def pill(self, s, i):
        f = 44 if not self.sq else 36
        t = text(s, f, 700, INK)
        col = (BLUE, CORAL, GREEN, AMBER)[i % 4]
        d = round(f * 0.5)
        w, h = t.width + d + 3 * round(f * 0.55), round(f * 1.9)
        im = Image.new('RGBA', (w + 60, h + 60), (0, 0, 0, 0))
        sh, pad = shadow(w, h, h / 2, 16, 40)
        im.alpha_composite(sh.crop((pad - 30, pad - 30 - 10, pad - 30 + w + 60, pad - 30 - 10 + h + 60)))
        im.alpha_composite(shape(w, h, h / 2, fill=CARD + (255,), outline=LINE + (255,), width=1.5), (30, 30))
        im.alpha_composite(dot(d, col + (255,)), (30 + round(f * 0.55), 30 + (h - d) // 2))
        im.alpha_composite(t, (30 + round(f * 0.55) * 2 + d, 30 + (h - t.height) // 2 + 2))
        return im


class How(Scene):
    """The idea as one animated diagram (an illustration): look, write lines that run at once, check, plan, repeat."""
    energy, trans = 'verse', 'whip'

    def __init__(self, W, H, dur=12.0):
        super().__init__(W, H, dur)
        if self.sq:
            k = 0.8
            self.DEC, self.TAPE, self.ENV, self.INS = (40, 120, 520, 300), (80, 340, 540, 630), (580, 120, 1040, 630), (130, 675, 860, 870)
            self.APP = (610, 240, 1010, 600)
            self.arcs = dict(a=((660, 120), (560, 30), (460, 120)), d=((960, 630), (960, 772), (860, 772)),
                             e=((130, 772), (40, 772), (60, 300)))
            self.cap_box = (40, 895, 1040, 1065)
        else:
            k = 1.0
            self.DEC, self.TAPE, self.ENV, self.INS = (110, 150, 610, 350), (670, 150, 1250, 490), (1310, 150, 1810, 490), (560, 570, 1360, 800)
            self.APP = (1340, 290, 1780, 472)
            self.arcs = dict(a=((1370, 150), (960, 10), (550, 150)), d=((1560, 490), (1560, 685), (1360, 685)),
                             e=((560, 685), (360, 685), (360, 350)))
            self.cap_box = (110, 860, 1810, 1050)
        self.hk = k
        a = self.APP
        aw, ah = a[2] - a[0], a[3] - a[1]
        self.field = (a[0] + 0.06 * aw, a[1] + 0.58 * ah, a[0] + 0.66 * aw, a[1] + 0.84 * ah)
        self.button = (a[0] + 0.70 * aw, a[1] + 0.58 * ah, a[0] + 0.94 * aw, a[1] + 0.84 * ah)
        to_px = lambda r: (round(((r[0] + r[2]) / 2 - a[0]) / aw * 1280), round(((r[1] + r[3]) / 2 - a[1]) / ah * 800))
        f, b = to_px(self.field), to_px(self.button)          # in a 1280x800 screenshot
        # everything on the beat (0.5 s) or the eighth (0.25 s)
        self.lines1 = [(f'click {f[0]} {f[1]}', 2.0, 2.5), ('type "hello"', 2.5, 3.0), ('press enter', 3.0, 3.5), ('ok', 3.5, 3.625)]
        self.lines2 = [(f'click {b[0]} {b[1]}', 8.5, 9.0), ('ok', 9.0, 9.125)]
        self.ins1 = ('do "click the blue Send button"', 6.0, 7.0)
        self.ins2 = ('done "Sent hello."', 10.5, 11.0)
        self.looks = [('a', 0.5, 1.5), ('d', 4.5, 5.25), ('a', 7.75, 8.25), ('d', 10.0, 10.5)]
        self.do_pill, self.clear_tape = (7.0, 7.75), 7.75
        self.caps = [(0, 2.0), (2.0, 6.0), (6.0, 10.0), (10.0, 99)]
        self.click1, self.typed, self.enter = 2.75, 3.25, 3.75
        self.click2 = 9.25
        self.sfx = [(2.75, 'blip'), (3.25, 'blip'), (3.75, 'blip'), (9.25, 'blip'), (11.0, 'ding')]
        self.static = self._static()

    def _static(self):
        """Cards, arcs and their labels: drawn once."""
        k = self.hk
        layer = Image.new('RGBA', (self.W, self.H), (0, 0, 0, 0))
        for r, (title, sub), col in ((self.DEC, TEXT['how_dec'], BLUE), (self.INS, TEXT['how_ins'], CORAL),
                                     (self.ENV, TEXT['how_env'], GREEN)):
            w, h = r[2] - r[0], r[3] - r[1]
            sh, pad = shadow(w, h, 22, 22, 34)
            layer.alpha_composite(sh, (r[0] - pad, r[1] - pad + 12))
            layer.alpha_composite(shape(w, h, 22, fill=CARD + (255,), outline=LINE + (255,), width=1.5), (r[0], r[1]))
            layer.alpha_composite(dot(round(18 * k), col + (255,)), (r[0] + round(28 * k), r[1] + round(40 * k)))
            layer.alpha_composite(text(title, 42 * k, 800, INK), (r[0] + round(60 * k), r[1] + round(26 * k)))
            layer.alpha_composite(text(sub, 30 * k, 500, INK2, mono=sub.startswith('observe')), (r[0] + round(60 * k), r[1] + round(84 * k)))
        r = self.TAPE
        layer.alpha_composite(shape(r[2] - r[0], r[3] - r[1], 22, fill=TAPE + (255,), outline=LINE + (255,), width=1.5), (r[0], r[1]))
        layer.alpha_composite(text(TEXT['how_tape'], 28 * k, 600, INK3), (r[0] + round(26 * k), r[1] + round(20 * k)))
        ss = 2
        big = Image.new('RGBA', (self.W * ss, self.H * ss), (0, 0, 0, 0))
        d = ImageDraw.Draw(big)
        col = (176, 170, 160, 255)
        for p0, p1, p2 in self.arcs.values():
            pts = [bezier(p0, p1, p2, i / 60) for i in range(61)]
            d.line([(x * ss, y * ss) for x, y in pts], fill=col, width=3 * ss, joint='curve')
            (x1, y1), (x2, y2) = pts[-4], pts[-1]
            ang, L = math.atan2(y2 - y1, x2 - x1), 16 * ss
            d.polygon([(x2 * ss, y2 * ss), (x2 * ss - L * math.cos(ang - 0.45), y2 * ss - L * math.sin(ang - 0.45)),
                       (x2 * ss - L * math.cos(ang + 0.45), y2 * ss - L * math.sin(ang + 0.45))], fill=col)
        if self.sq:
            d.line([(300 * ss, 300 * ss), (300 * ss, 340 * ss)], fill=col, width=3 * ss)
        else:
            y = (self.DEC[1] + self.DEC[3]) // 2
            d.line([(610 * ss, y * ss), (668 * ss, y * ss)], fill=col, width=3 * ss)
        layer.alpha_composite(big.resize((self.W, self.H), Image.LANCZOS))
        labels = dict(a=TEXT['how_look'], d=TEXT['how_fresh'], e=TEXT['how_next'])
        for name, (p0, p1, p2) in self.arcs.items():
            mx, my = bezier(p0, p1, p2, 0.5)
            im = text(labels[name], 30 * k, 600, INK2)
            if name == 'a':
                pos = (mx - im.width / 2, my - im.height - 6)
            elif name == 'd':
                pos = (mx + 18, my - im.height / 2) if not self.sq else (874, 800)
            else:
                pos = (max(20, mx - im.width - 14), my) if not self.sq else (90, 636)
            layer.alpha_composite(im, (max(0, round(pos[0])), max(0, round(pos[1]))))
        tag = chip(TEXT['how_tag'], round(22 * k), INK2, LINE)
        layer.alpha_composite(tag, (self.W - tag.width - (40 if self.sq else 110), round(40 if self.sq else 40)))
        return layer

    def app(self, t, scale=1.0):
        """The environment's screen: a message box with a blue Send button."""
        a = self.APP
        aw, ah = round((a[2] - a[0]) * scale), round((a[3] - a[1]) * scale)
        im = shape(aw, ah, 14 * scale, fill=(236, 239, 245, 255), outline=(214, 218, 226, 255), width=1.5).copy()
        d = ImageDraw.Draw(im)
        s = lambda r: tuple(round((v - o) * scale) for v, o in zip(r, (a[0], a[1], a[0], a[1])))
        for i, col in enumerate(((255, 95, 87), (254, 188, 46), (40, 200, 64))):
            d.ellipse(s((a[0] + 14 + 18 * i, a[1] + 12, a[0] + 24 + 18 * i, a[1] + 22)), fill=col)
        k = self.hk
        sent = t >= self.click2
        focus = t >= self.click1 and not sent
        f = s(self.field)
        im.alpha_composite(shape(f[2] - f[0], f[3] - f[1], 10 * scale, fill=(255, 255, 255, 255),
                                 outline=(BLUE if focus else (200, 205, 215)) + (255,), width=3 if focus else 1.5), (f[0], f[1]))
        typed = '' if sent else 'hello'[:max(0, min(5, int((t - self.typed) / 0.04)))] if t >= self.typed else ''
        fs = round(30 * k * scale)
        if typed or not focus:
            label = text(typed or 'Message', fs, 400, (30, 34, 44) if typed else (150, 156, 170))
            im.alpha_composite(label, (f[0] + round(14 * scale), (f[1] + f[3] - label.height) // 2 + 2))
        if focus and int(t * 4) % 2 == 0:
            x = f[0] + round(14 * scale) + (text(typed, fs, 400, (30, 34, 44)).width - 4 if typed else 0)
            d.line((x + 2, f[1] + 0.25 * (f[3] - f[1]), x + 2, f[3] - 0.25 * (f[3] - f[1])), fill=BLUE, width=max(1, round(2 * scale)))
        b = s(self.button)
        flash = sent and t < self.click2 + 0.75
        im.alpha_composite(shape(b[2] - b[0], b[3] - b[1], 10 * scale, fill=((52, 199, 89) if flash else (10, 122, 255)) + (255,)), (b[0], b[1]))
        label = text('Sent' if flash else 'Send', fs, 600, (255, 255, 255))
        im.alpha_composite(label, ((b[0] + b[2] - label.width) // 2, (b[1] + b[3] - label.height) // 2 + 2))
        if sent:
            bub = text('hello', fs, 500, (255, 255, 255))
            bw, bh = bub.width + round(30 * scale), bub.height + round(14 * scale)
            bb = shape(bw, bh, bh / 2, fill=(10, 122, 255, 255)).copy()
            bb.alpha_composite(bub, (round(15 * scale), round(5 * scale)))
            op = ease((t - self.click2) / 0.25)
            if op < 1:
                bb.putalpha(bb.getchannel('A').point(lambda v: int(v * op)))
            im.alpha_composite(bb, (aw - bw - round(20 * scale), round(ah * 0.2)))
        return im

    def draw(self, c, t):
        k = self.hk
        op_static = ease(t / 0.4)
        blit(c, self.static, 0, 0, op_static)
        blit(c, self.app(t), self.APP[0], self.APP[1], op_static)
        for t0, r in ((self.click1, self.field), (self.click2, self.button)):
            if t0 <= t < t0 + 0.5:
                p = (t - t0) / 0.5
                dd = round(20 + 70 * ease(p))
                blit(c, ring(dd, BLUE + (255,), 4), (r[0] + r[2]) / 2 - dd / 2, (r[1] + r[3]) / 2 - dd / 2, 1 - p)
        if self.enter <= t < self.enter + 0.6:
            key = chip('⏎ enter', round(24 * k), (255, 255, 255), INK2)
            blit(c, key, self.field[0], self.field[1] - key.height - 10, 1 - (t - self.enter) / 0.6)
        for r, col, spans in ((self.DEC, BLUE, [(self.looks[0][2] - 0.1, self.lines1[-1][2]), (self.do_pill[1], self.lines2[-1][2])]),
                              (self.INS, CORAL, [(self.looks[1][2] - 0.1, self.ins1[2] + 0.3), (self.looks[3][2] - 0.1, self.dur)]),
                              (self.ENV, GREEN, [(self.click1 - 0.1, self.enter + 0.4), (self.click2 - 0.1, self.click2 + 0.5)])):
            g = max((window(t, a, b, 0.15) for a, b in spans), default=0)
            if g:
                blit(c, shape(r[2] - r[0] + 8, r[3] - r[1] + 8, 26, outline=col + (255,), width=3.5), r[0] - 4, r[1] - 4, g)
        for arc, t0, t1 in self.looks:                       # a look: a small copy of the screen travels the arc
            if t0 <= t <= t1:
                p0, p1, p2 = self.arcs[arc]
                x, y = bezier(p0, p1, p2, ease_io((t - t0) / (t1 - t0)))
                thumb = self.app(t0, scale=0.38)
                frame = shape(thumb.width + 10, thumb.height + 10, 9, fill=(255, 255, 255, 255), outline=LINE + (255,), width=1.5).copy()
                frame.alpha_composite(thumb, (5, 5))
                sh, pad = shadow(frame.width, frame.height, 9, 12, 60)
                blit(c, sh, x - frame.width / 2 - pad, y - frame.height / 2 - pad + 8)
                blit(c, frame, x - frame.width / 2, y - frame.height / 2)
        tx, ty = self.TAPE[0] + round(30 * k), self.TAPE[1] + round(78 * k)
        step = round(64 * k)
        fade_old = 1 - ease((t - self.clear_tape) / 0.25) if t >= self.clear_tape else 1
        for group, op_g in ((self.lines1, fade_old), (self.lines2, 1.0)):
            if group is self.lines2 and t < self.clear_tape:
                continue
            for i, (s, t0, t1) in enumerate(group):
                if t < t0:
                    continue
                n = len(s) if t >= t1 else max(1, round(len(s) * (t - t0) / (t1 - t0)))
                im = text(s[:n], 36 * k, 600, INK3 if s == 'ok' else INK, mono=True)
                y = ty + i * step
                blit(c, im, tx, y, op_g)
                if t < t1 and int(t * 8) % 2 == 0:
                    blit(c, shape(round(18 * k), round(36 * k), 2, fill=BLUE + (255,)), tx + im.width + 2, y + 4, op_g)
                if s != 'ok' and t >= t1:                     # off it goes, then "ran"
                    run = t1 + 0.25
                    if t < run:
                        p = (t - t1) / (run - t1)
                        x0, x1 = tx + im.width + 20, self.ENV[0] + 10
                        blit(c, dot(round(16 * k), GREEN + (255,)), x0 + (x1 - x0) * ease_io(p), y + 14 * k, op_g)
                    else:
                        op, s2 = pop(t, run, 0.25)
                        tag = text('✓ ran', 28 * k, 700, GREEN)
                        blit_scaled(c, tag, self.TAPE[2] - tag.width / 2 - 26 * k, y + 6 * k + tag.height / 2, s2, op * op_g)
        ix, iy = self.INS[0] + round(34 * k), self.INS[1] + round(140 * k)
        for (s, t0, t1), until, col in ((self.ins1, self.looks[3][1], CORAL), (self.ins2, 1e9, GREEN)):
            if t0 <= t < until:
                n = len(s) if t >= t1 else max(1, round(len(s) * (t - t0) / (t1 - t0)))
                op = 1 if until > 1e8 else window(t, t0, until, 0.15)
                blit(c, text(s[:n], 36 * k, 600, col, mono=True), ix, iy, op)
        a, b = self.do_pill
        if a <= t <= b:
            p0, p1, p2 = self.arcs['e']
            x, y = bezier(p0, p1, p2, ease_io((t - a) / (b - a)))
            pill = chip('do "…"', round(26 * k), (255, 255, 255), CORAL)
            blit(c, pill, x - pill.width / 2, y - pill.height / 2)
        x0, y0, x1, y1 = self.cap_box
        for i, (a, b) in enumerate(self.caps):
            if a <= t < b:
                op, s = pop(t, a, 0.3, 0.9)
                im = text(TEXT['how'][i], 58 if not self.sq else 44, 800, INK, width=x1 - x0, align='center')
                blit_scaled(c, im, (x0 + x1) / 2, (y0 + y1) / 2, s, op)


class Words(Scene):
    """Big single words, full screen, one per beat, on colour."""
    energy, trans, hit = 'drop', 'cut', True

    def __init__(self, W, H, words, dur=1.0, color=BLUE):
        super().__init__(W, H, dur)
        self.words, self.color = words, color
        self.bg = Image.new('RGB', (W, H), color)

    def draw(self, c, t):
        f = 300 if not self.sq else 230
        ims = [text(w, f, 900, (255, 255, 255)) for w in self.words]
        total = sum(im.height for im in ims) - 40 * (len(ims) - 1)
        y = (self.H - total) / 2
        for i, im in enumerate(ims):
            op, s = pop(t, i * BEAT, 0.25, 0.4)
            blit_scaled(c, im, self.W / 2, y + im.height / 2, s * pulse(self.start + t, 0.02), op)
            y += im.height - 40


class Proof(Scene):
    """A real clip on one side, one honest caption on the other, with a punch-in on the beat."""
    energy, trans = 'drop', 'whip'

    def __init__(self, W, H, name, key, segments, zoom=None, note_at=2.0, trans=None):
        super().__init__(W, H, segments[-1][1])
        self.key, self.segments, self.note_at = key, segments, note_at
        self.zoom = zoom or [(0, (1.0, 0.5, 0.5))]
        if trans:
            self.trans = trans
        self.c = self.clip(name, (40, 330, 1040, 1050) if self.sq else (60, 60, 1190, 1020))
        self.sfx = [(0.5, 'ding')]

    def draw(self, c, t):
        src, label = play(self.segments, t)
        z, fx, fy = keys(t, self.zoom)
        self.c.draw(c, src, z, fx, fy)
        kicker, stat, caption, note = TEXT[self.key]
        ch = label_chip(label, 30 if not self.sq else 24)
        if self.sq:
            blit(c, ch, 40, 40)
            blit(c, text(kicker, 34, 700, BLUE), 40 + ch.width + 22, 40 + (ch.height - 42) / 2)
            big = text(stat, 108, 900, INK)
            op, s = pop(t, 0.5)
            blit_scaled(c, big, 40, 112 + big.height / 2, s, op, anchor='l')
            cap = text(caption, 36, 600, INK2, width=1000 - big.width - 50)
            op, dy = rise(t, 1.0)
            blit(c, cap, 40 + big.width + 40, 112 + (big.height - cap.height) / 2 + 8 + dy, op)
            return
        x, w = 1250, 610
        items = [(ch, 34, 0.0, 'chip'), (text(kicker, 40, 700, BLUE, width=w), 18, 0.0, 'rise'),
                 (text(stat, 170, 900, INK), 26, 0.5, 'pop'), (text(caption, 52, 600, INK, width=w), 34, 1.0, 'rise')]
        if note:
            items.append((text(note, 32, 500, INK2, width=w), 0, self.note_at, 'rise'))
        total = sum(im.height + gap for im, gap, _, _ in items) - items[-1][1]
        y = 540 - total / 2
        for im, gap, t0, kind in items:
            if kind == 'pop':
                op, s = pop(t, t0, 0.3, 0.5)
                blit_scaled(c, im, x, y + im.height / 2, s, op, anchor='l')
            elif kind == 'chip':
                blit(c, im, x, y)
            else:
                op, dy = rise(t, t0)
                blit(c, im, x, y + dy, op)
            y += im.height + gap


class Montage(Scene):
    """Real clips, one per beat, each at its own speed."""
    energy, trans, build, hit = 'peak', 'zoom', 2.0, True
    FLASHES = [('calendar', 10.6, 'Calendar'), ('shopping', 4.2, 'Reminders'), ('freeform', 44.0, 'Freeform'),
               ('desktop', 9.6, 'Safari'), ('robot', 5.6, 'Robot'), ('speed', 4.5, 'Aim'),
               ('desktop', 16.4, 'Calculator'), ('calendar', 26.6, 'Settings')]

    def __init__(self, W, H, dur=4.0):
        super().__init__(W, H, dur)
        box = (40, 130, 1040, 870) if self.sq else (150, 115, 1770, 875)
        n = int(round(self.dur / BEAT))
        self.flashes = [(self.clip(name, box, 24), src, label) for name, src, label in self.FLASHES[:n]]

    def draw(self, c, t):
        i = min(len(self.flashes) - 1, int(t / BEAT))
        clip, src, label = self.flashes[i]
        lt = t - i * BEAT
        s = 1.06 - 0.06 * ease(lt / 0.2)
        clip.draw(c, src + lt, 1.0, 0.5, 0.5, 1.0, scale=s)
        rc = label_chip(TEXT['real_clips'], 28 if not self.sq else 22)
        blit(c, rc, (150 if not self.sq else 40), (36 if not self.sq else 40))
        op, sc = pop(lt, 0, 0.2, 0.7)
        lab = text(label, 60 if not self.sq else 44, 900, INK)
        blit_scaled(c, lab, (1770 if not self.sq else 1040) - lab.width / 2, (64 if not self.sq else 62), sc, op)
        n = len(self.flashes)                                 # one dot per beat
        for j in range(n):
            col = BLUE if j <= i else LINE
            blit(c, dot(18 if not self.sq else 14, col + (255,)), self.W / 2 - (n * 32) / 2 + j * 32, (78 if not self.sq else 72))
        cap = text(TEXT['same_loop'], 58 if not self.sq else 42, 800, INK, width=1700 if not self.sq else 1000, align='center')
        op, s = pop(t, 0, 0.3, 0.9)
        blit_scaled(c, cap, self.W / 2, (960 if not self.sq else 965), s, op)


class Lines(Scene):
    """Small: the file list with line counts, next to Freefall."""
    energy, trans = 'break', 'whip'

    def __init__(self, W, H, dur=6.0):
        super().__init__(W, H, dur)
        self.counts = [(p, wc(p), d) for p, d in TEXT['files']]
        self.core = self.counts[0][1] + self.counts[1][1]
        self.sfx = [(3.0, 'ding')]

    def draw(self, c, t):
        core = 'under 1,000' if self.core < 1000 else f'about {round(self.core, -2):,}'
        op, s = pop(t, 0.0, 0.3, 0.8)
        blit_scaled(c, text(TEXT['lines_head'].format(core=core), 90, 900, INK), 110, 135, s, op, anchor='l')
        y, step = 250, 66
        rows = self.counts[:2] + [None] + self.counts[2:]
        for i, row in enumerate(rows):
            op, dy = rise(t, 0.5 + 0.25 * i)
            if row is None:
                blit(c, shape(640, 3, 1, fill=LINE + (255,)), 110, y + 4, op)
                blit(c, text(TEXT['lines_core'], 40, 700, BLUE, mono=True), 110, y + 16 + dy, op)
                n = text(f'{self.core:,}', 40, 700, BLUE, mono=True)
                blit(c, n, 750 - n.width, y + 16 + dy, op)
                y += step + 18
                continue
            path, n, desc = row
            blit(c, text(path, 40, 600, INK, mono=True), 110, y + dy, op)
            num = text(f'{n:,}', 40, 600, INK, mono=True)
            blit(c, num, 750 - num.width, y + dy, op)
            blit(c, text(desc, 36, 500, INK2), 800, y + 4 + dy, op)
            y += step
        grow = ease((t - 2.0) / 1.0)
        full = 1640
        a, b = TEXT['name']
        for j, (label, n, col, value) in enumerate(((f'{a}{b} {TEXT["lines_core"]}', self.core, BLUE, f'{self.core:,} lines'),
                                                     (TEXT['freefall'], 21000, (196, 189, 176), TEXT['freefall_n']))):
            yb = 800 + j * 125
            op = rise(t, 1.5 + 0.25 * j)[0]
            blit(c, text(label, 34, 700, INK2), 110, yb - 50, op)
            wbar = max(6, full * n / 21000 * grow)
            blit(c, shape(wbar, 44, 10, fill=col + (255,)), 110, yb, op)
            v = text(value, 34, 800, BLUE if j == 0 else INK2)
            op2, s = pop(t, 3.0, 0.3, 0.6)
            if j == 0:
                blit_scaled(c, v, 110 + wbar + 22, yb + 22, s, op2, anchor='l')
            else:
                blit(c, v, 110 + full - v.width, yb - 50, op2)


def highlight(line, theme):
    """Just enough Python colouring for the code cards."""
    if line.startswith('$'):
        return (('$ ', theme['com']), (line[2:], theme.get('cmd', theme['txt'])))
    if line.lstrip().startswith('#'):
        return ((line, theme['com']),)
    code, _, com = line.partition('#')
    out = []
    for tok in re.split(r"(\bclass\b|\bdef\b|\breturn\b|'[^']*'|\"[^\"]*\"|(?<=def )\w+|(?<=class )\w+)", code):
        if not tok:
            continue
        kind = 'kw' if tok in ('class', 'def', 'return') else 'str' if tok[0] in '\'"' else 'fn' if re.fullmatch(r'\w+', tok) and out and out[-1][0] in ('def ', 'class ') else 'txt'
        out.append((tok, theme[kind]))
    if com:
        out.append(('#' + com, theme['com']))
    return tuple(out)


class Extend(Scene):
    energy, trans = 'groove', 'whip'

    def __init__(self, W, H, dur=6.0):
        super().__init__(W, H, dur)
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
        op, s = pop(t, 0.0, 0.3, 0.8)
        blit_scaled(c, text(TEXT['extend_head'], 90, 900, INK), 110, 120, s, op, anchor='l')
        op, dy = rise(t, 0.25)
        card(c, 110, 205 + dy, 1010, 470, 24, op)
        for i, line in enumerate(self.code):
            blit(c, runs(highlight(line, CODE), 30, 500, mono=True), 150, 247 + i * 58 + dy, op)
        x, y = 1180, 230
        for i, s_ in enumerate(self.side):
            op, dy = rise(t, 0.5 + 0.5 * i)
            im = text(s_, 46 if i == 0 else 38, 800 if i == 0 else 600, INK if i == 0 else INK2, width=640)
            blit(c, im, x, y + dy, op)
            y += im.height + (30 if i == 0 else 22)
        op, dy = rise(t, 2.0)
        card(c, 110, 720 + dy, 1700, 300, 24, op, fill=DARK, edge=None)
        for i, line in enumerate(TEXT['extend_cmds']):
            op, dy = rise(t, 2.0 + 0.5 * (i // 2))
            blit(c, runs(highlight(line, TERM), 34, 500, mono=True), 150, 752 + i * 64 + dy, op)


class Close(Scene):
    energy, trans, build, hit = 'outro', 'zoom', 2.0, True

    def __init__(self, W, H, dur=6.0, url='', square_lines=False):
        super().__init__(W, H, dur)
        self.url, self.square_lines = url, square_lines
        self.core = wc('nano.py') + wc('desktop.py')
        self.sfx = [(2.0, 'ding')]

    def draw(self, c, t):
        sq, k = self.sq, self.k
        op, s = pop(t, 0.0, 0.35, 0.5)
        y = (380 if not sq else 330) - (50 if self.url else 0)
        blit_scaled(c, wordmark(round(170 * k)), self.W / 2, y, s * pulse(self.start + t, 0.008), op)
        words = TEXT['close_words']
        ims = [text(w, 84 if not sq else 60, 900, BLUE if i == len(words) - 1 else INK) for i, w in enumerate(words)]
        gap = 34 if not sq else 22
        wsum = sum(im.width for im in ims) + gap * (len(ims) - 1)
        x = (self.W - wsum) / 2
        y += (200 if not sq else 150)
        for i, im in enumerate(ims):                         # one word group per beat
            op, s = pop(t, 1.0 + 0.5 * i, 0.3, 0.5)
            blit_scaled(c, im, x + im.width / 2, y, s, op)
            x += im.width + gap
        y += 70 if not sq else 50
        if self.square_lines:
            core = '1,000' if self.core < 1000 else f'{round(self.core, -2) + 100:,}'
            im = text(TEXT['square_lines'].format(core=core), 34, 600, INK2)
            op, dy = rise(t, 2.0)
            blit(c, im, (self.W - im.width) / 2, y + dy, op)
            y += 70
        cmd = runs((('$ ', TERM['com']), (TEXT['command'], TERM['cmd'])), 38 if not sq else 25, 500, mono=True)
        bw, bh = cmd.width + (100 if not sq else 60), cmd.height + (54 if not sq else 40)
        op, dy = rise(t, 2.5)
        bx = (self.W - bw) / 2
        card(c, bx, y + 30 + dy, bw, bh, 18, op, fill=DARK, edge=None)
        blit(c, cmd, bx + (bw - cmd.width) / 2, y + 30 + (bh - cmd.height) / 2 + 2 + dy, op)
        if self.url:
            u = text(self.url, 48 if not sq else 34, 700, INK)
            op, dy = rise(t, 3.0)
            blit(c, u, (self.W - u.width) / 2, y + 30 + bh + 40 + dy, op)


class Card(Scene):
    """The GIF's end card."""
    energy, trans, hit = 'outro', 'zoom', True

    def __init__(self, W, H, dur=1.5):
        super().__init__(W, H, dur)

    def draw(self, c, t):
        op, s = pop(t, 0.0, 0.3, 0.5)
        blit_scaled(c, wordmark(170), self.W / 2, 420, s, op)
        words = TEXT['close_words']
        ims = [text(w, 84, 900, BLUE if i == len(words) - 1 else INK) for i, w in enumerate(words)]
        wsum = sum(im.width for im in ims) + 34 * (len(ims) - 1)
        x = (self.W - wsum) / 2
        for i, im in enumerate(ims):
            op, s = pop(t, 0.25 + 0.25 * i, 0.25, 0.5)
            blit_scaled(c, im, x + im.width / 2, 640, s, op)
            x += im.width + 34


# -------------------------------------------------------------------------------------- the cuts
def wide(W=1920, H=1080, url=''):
    R, X = TEXT['real_time'], lambda n: f'{n}× SPEED'
    return [
        Intro(W, H, 2.0),
        Hook(W, H, 6.0),
        Title(W, H, 6.0),
        How(W, H, 12.0),
        Words(W, H, TEXT['real_words'], 1.0),
        # request at 1.46 s in shopping.mp4, finished 5.91 s later: real time; punch in on the list, out for the clock
        Proof(W, H, 'shopping', 'reminders', [(0, 6.5, 1.35, 7.85, R)], trans='cut',
              zoom=[(0, (1.0, .5, .5)), (1.0, (1.0, .5, .5)), (1.5, (1.28, .80, .52)), (5.0, (1.28, .80, .52)), (5.5, (1.0, .5, .5))]),
        # request at 1.46 s, finished at 56.4 s: shown at 8x
        Proof(W, H, 'freeform', 'freeform', [(0, 7.0, 1.3, 57.3, X(8))],
              zoom=[(0, (1.0, .5, .5)), (0.5, (1.0, .5, .5)), (1.0, (1.3, .6, .55)), (6.0, (1.3, .6, .55)), (6.5, (1.0, .5, .5))]),
        # sort the blocks: request at 1.55 s, done at about 10 s, the arm's moves at simulated speed: 2x
        Proof(W, H, 'robot', 'robot', [(0, 4.5, 1.5, 10.5, X(2))], note_at=1.5,
              zoom=[(0, (1.0, .5, .5)), (0.5, (1.0, .5, .5)), (1.0, (1.22, .36, .41)), (3.5, (1.22, .36, .41)), (4.0, (1.0, .5, .5))]),
        # Aim: the burst of ten clicks is at 4.56-4.83 s in speed.mp4; real time, then the burst again 4x slower
        Proof(W, H, 'speed', 'speed', [(0, 3.0, 3.4, 6.4, R), (3.0, 5.0, 4.5, 5.0, TEXT['replay'])], note_at=2.0,
              zoom=[(0, (1.0, .5, .5)), (3.0, (1.0, .5, .5)), (3.25, (1.25, .42, .55))]),
        Montage(W, H, 4.0),
        Lines(W, H, 6.0),
        Extend(W, H, 6.0),
        Close(W, H, 6.0, url),
    ]


def square(S=1080, url=''):
    R, X = TEXT['real_time'], lambda n: f'{n}× SPEED'
    return [
        Intro(S, S, 2.0),
        Hook(S, S, 6.0),
        How(S, S, 12.0),
        Proof(S, S, 'shopping', 'reminders', [(0, 6.5, 1.35, 7.85, R)], trans='wipe',
              zoom=[(0, (1.0, .5, .5)), (1.0, (1.0, .5, .5)), (1.5, (1.25, .80, .52)), (5.0, (1.25, .80, .52)), (5.5, (1.0, .5, .5))]),
        Proof(S, S, 'freeform', 'freeform', [(0, 5.0, 1.3, 61.3, X(12))],
              zoom=[(0, (1.0, .5, .5)), (0.5, (1.25, .6, .55)), (4.5, (1.25, .6, .55)), (5.0, (1.0, .5, .5))]),
        Proof(S, S, 'robot', 'robot', [(0, 3.5, 1.3, 11.8, X(3))]),
        Proof(S, S, 'speed', 'speed', [(0, 3.0, 3.4, 6.4, R)]),
        Montage(S, S, 2.0),
        Close(S, S, 4.5, url, square_lines=True),
    ]


def gif(W=1920, H=1080):
    R = TEXT['real_time']
    return [
        Intro(W, H, 2.0),
        Hook(W, H, 6.0),
        Montage(W, H, 2.0),
        Proof(W, H, 'speed', 'speed', [(0, 3.0, 3.4, 6.4, R)], note_at=9),
        Card(W, H, 1.5),
    ]


# ------------------------------------------------------------------------------------- transitions
TRANS = dict(whip=0.3, rise=0.35, zoom=0.3, wipe=0.4)


def transition(kind, prev, cur, t, W, H, bg):
    """The first moments of a scene: how it replaces the last frame of the one before."""
    p = t / TRANS[kind]
    if kind in ('whip', 'rise'):
        e = ease_io(p)
        out = bg.copy()
        if kind == 'whip':
            out.paste(prev, (round(-W * e), 0))
            out.paste(cur, (round(W * (1 - e)), 0))
            blur = out.resize((W // 12, H), Image.BILINEAR).resize((W, H), Image.BILINEAR)
        else:
            out.paste(prev, (0, round(-H * e)))
            out.paste(cur, (0, round(H * (1 - e))))
            blur = out.resize((W, H // 12), Image.BILINEAR).resize((W, H), Image.BILINEAR)
        return Image.blend(out, blur, 0.85 * math.sin(math.pi * p))
    if kind == 'zoom':
        e = ease(p)
        s = 1.12 - 0.12 * e
        big = cur.resize((round(W * s), round(H * s)), Image.BILINEAR)
        x, y = (big.width - W) // 2, (big.height - H) // 2
        return Image.blend(Image.new('RGB', (W, H), (255, 255, 255)), big.crop((x, y, x + W, y + H)), 0.35 + 0.65 * e)
    if kind == 'wipe':
        out = (prev if p < 0.5 else cur).copy()
        d = ImageDraw.Draw(out)
        if p < 0.5:
            edge = W * ease_io(p * 2)
            d.rectangle((0, 0, edge, H), fill=BLUE)
            d.rectangle((edge - 26, 0, edge, H), fill=CORAL)
        else:
            edge = W * ease_io((p - 0.5) * 2)
            d.rectangle((edge, 0, W, H), fill=BLUE)
            d.rectangle((edge, 0, edge + 26, H), fill=CORAL)
        return out
    return cur


def frames(scenes, fps):
    """Every frame of a cut, in order, with the transitions between scenes."""
    t0, prev, last = 0.0, None, None
    for s in scenes:
        s.start = t0
        n0, n1 = round(t0 * fps), round((t0 + s.dur) * fps)
        for f in range(n0, n1):
            t = f / fps - t0
            img = s.frame(t)
            if prev is not None and s.trans in TRANS and t < TRANS[s.trans]:
                img = transition(s.trans, prev, img, t, s.W, s.H, s.bg)
            last = img
            yield img
        prev = last
        s.close()
        t0 += s.dur


def check_beats(scenes):
    for s in scenes:
        if abs(s.dur / BEAT - round(s.dur / BEAT)) > 1e-6:
            print(f'warning: {type(s).__name__} lasts {s.dur} s, not a whole number of beats; the cuts will drift off the beat')


# ------------------------------------------------------------------------------------------- music
SR = 44100
RNG = np.random.default_rng(7)
PROG = [(57, 60, 64), (53, 57, 60), (55, 60, 64), (55, 59, 62)]          # Am  F  C/G  G
ROOTS = [33, 29, 36, 31]                                                  # A1  F1  C2  G1
ARPS = [(69, 72, 76, 81), (65, 69, 72, 77), (67, 72, 76, 79), (67, 71, 74, 79)]
ARP_ORDER = [0, 2, 1, 3, 2, 1, 3, 2]


def hz(m):
    return 440.0 * 2 ** ((m - 69) / 12)


def tax(dur):
    return np.arange(int(dur * SR)) / SR


def bandpass(x, lo=None, hi=None, order=2):
    """Zero-phase filter on a one-shot (Butterworth-shaped magnitude), padded so the tail does not wrap."""
    n = len(x)
    pad = int(0.15 * SR)
    X = np.fft.rfft(np.concatenate([x, np.zeros((pad,) + x.shape[1:])]), axis=0)
    f = np.fft.rfftfreq(n + pad, 1 / SR)
    H = np.ones_like(f)
    if hi:
        H /= np.sqrt(1 + (f / hi) ** (2 * order))
    if lo:
        H /= np.sqrt(1 + (lo / np.maximum(f, 1e-3)) ** (2 * order))
    y = np.fft.irfft(X * (H[:, None] if x.ndim == 2 else H), n + pad, axis=0)
    return y[:n]


def saw(f, t, phase=0.0):
    return 2 * ((f * t + phase) % 1.0) - 1


def norm(x, peak=1.0):
    m = np.max(np.abs(x))
    return x * (peak / m) if m > 0 else x


@functools.lru_cache(maxsize=None)
def kick():
    t = tax(0.5)
    f = 46 + 120 * np.exp(-t / 0.032)
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.17) * np.minimum(1, t / 0.0015)
    click = bandpass(RNG.standard_normal(len(t)) * np.exp(-t / 0.004), lo=1800) * 0.25
    return norm(np.tanh(1.7 * (body + click)), 0.95)


@functools.lru_cache(maxsize=None)
def clap():
    t = tax(0.45)
    e = np.zeros_like(t)
    for d in (0.0, 0.011, 0.023):
        m = t >= d
        e[m] += np.exp(-(t[m] - d) / 0.005)
    m = t >= 0.03
    e[m] += 0.7 * np.exp(-(t[m] - 0.03) / 0.12)
    return norm(bandpass(RNG.standard_normal(len(t)) * e, lo=900, hi=5500))


@functools.lru_cache(maxsize=None)
def hat(open_=False):
    t = tax(0.45 if open_ else 0.09)
    x = bandpass(RNG.standard_normal(len(t)), lo=7000, hi=12500, order=3) * np.exp(-t / (0.12 if open_ else 0.014))
    return norm(x)


@functools.lru_cache(maxsize=None)
def snare():
    t = tax(0.3)
    tone = np.sin(2 * np.pi * 190 * t) * np.exp(-t / 0.05)
    noise = bandpass(RNG.standard_normal(len(t)), lo=1200, hi=8000) * np.exp(-t / 0.09)
    return norm(0.5 * tone + norm(noise))


@functools.lru_cache(maxsize=None)
def crash():
    t = tax(2.2)
    L = bandpass(RNG.standard_normal(len(t)), lo=3500, hi=11000) * np.exp(-t / 0.75)
    R = bandpass(RNG.standard_normal(len(t)), lo=3500, hi=11000) * np.exp(-t / 0.75)
    return norm(np.stack([L, R], 1))


@functools.lru_cache(maxsize=None)
def impact():
    t = tax(1.8)
    f = 34 + 50 * np.exp(-t / 0.08)
    boom = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.55)
    thud = bandpass(RNG.standard_normal(len(t)), hi=500) * np.exp(-t / 0.2)
    return norm(np.tanh(1.4 * (boom + 0.5 * norm(thud))))


@functools.lru_cache(maxsize=None)
def riser(dur):
    t = tax(dur)
    ramp = (t / dur) ** 2.2
    L = bandpass(RNG.standard_normal(len(t)), lo=1200, hi=9000)
    R = bandpass(RNG.standard_normal(len(t)), lo=1200, hi=9000)
    sweep = np.sin(2 * np.pi * np.cumsum(220 * 8 ** (t / dur)) / SR) * 0.35
    gate = 0.6 + 0.4 * (np.sin(2 * np.pi * np.cumsum(4 + 12 * t / dur) / SR) > 0)   # a tremolo that speeds up
    x = np.stack([norm(L) + sweep, norm(R) + sweep], 1) * (ramp * gate)[:, None]
    return norm(x)


@functools.lru_cache(maxsize=None)
def whoosh(dur=0.5):
    t = tax(dur)
    env = np.sin(np.pi * np.clip(t / dur, 0, 1) ** 0.7) ** 2
    n = bandpass(RNG.standard_normal(len(t)), lo=500, hi=5000)
    pan = np.clip(t / dur, 0, 1)
    return norm(np.stack([n * env * np.cos(pan * np.pi / 2), n * env * np.sin(pan * np.pi / 2)], 1))


@functools.lru_cache(maxsize=None)
def ding():
    t = tax(0.9)
    x = (np.sin(2 * np.pi * hz(88) * t) + 0.5 * np.sin(2 * np.pi * hz(95) * t) + 0.2 * np.sin(2 * np.pi * hz(100) * t))
    return norm(x * np.exp(-t / 0.3) * np.minimum(1, t / 0.003))


@functools.lru_cache(maxsize=None)
def blip():
    t = tax(0.2)
    return norm((np.sin(2 * np.pi * hz(84) * t) + 0.3 * np.sin(2 * np.pi * hz(96) * t)) * np.exp(-t / 0.045) * np.minimum(1, t / 0.002))


@functools.lru_cache(maxsize=None)
def enter_key():
    t = tax(0.15)
    return norm(np.sin(2 * np.pi * 170 * t) * np.exp(-t / 0.03) + 0.4 * bandpass(RNG.standard_normal(len(t)), hi=2500) * np.exp(-t / 0.008))


@functools.lru_cache(maxsize=None)
def bass(m, dur, bright):
    t = tax(dur + 0.04)
    f = hz(m)
    x = 0.55 * saw(f, t) + 0.9 * np.sin(2 * np.pi * f * t)
    x = bandpass(x, hi=bright)
    env = np.minimum(1, t / 0.004) * np.exp(-t / 0.4) * np.clip((dur + 0.04 - t) / 0.03, 0, 1)
    return norm(x * env)


@functools.lru_cache(maxsize=None)
def pad(chord, dur, cutoff):
    t = tax(dur + 0.9)
    L = np.zeros_like(t)
    R = np.zeros_like(t)
    rng = np.random.default_rng(sum(chord))
    for m in chord:
        for det in (-0.10, 0.0, 0.09):
            L += saw(hz(m + det), t, rng.random())
            R += saw(hz(m - det), t, rng.random())
    x = bandpass(np.stack([L, R], 1), hi=cutoff)
    env = np.minimum(1, t / 0.35) * np.clip((dur + 0.9 - t) / 0.85, 0, 1)
    return norm(x * env[:, None])


@functools.lru_cache(maxsize=None)
def stab(chord, cutoff=2600):
    t = tax(0.32)
    x = sum(saw(hz(m + d), t, 0.3 * i) for i, m in enumerate(chord) for d in (-0.07, 0.07))
    x = bandpass(x, hi=cutoff) * np.exp(-t / 0.085) * np.minimum(1, t / 0.002)
    return norm(x)


@functools.lru_cache(maxsize=None)
def pluck(m, bright=3600):
    t = tax(0.4)
    f = hz(m)
    x = 0.7 * saw(f, t) + 0.3 * np.sign(np.sin(2 * np.pi * f * t))
    y = bandpass(x, hi=bright) * np.exp(-t / 0.06) * 0.8 + bandpass(x, hi=1000) * np.exp(-t / 0.2) * 0.5
    return norm(y * np.minimum(1, t / 0.002))


def put(bus, sample, t, gain=1.0, pan=0.0):
    """Add a one-shot into a stereo bus at time t (seconds), with constant-power pan for mono samples."""
    i = int(round(t * SR))
    s = sample if sample.ndim == 2 else np.stack([sample * math.cos((pan + 1) * math.pi / 4),
                                                  sample * math.sin((pan + 1) * math.pi / 4)], 1) * math.sqrt(2)
    if i < 0:
        s, i = s[-i:], 0
    j = min(len(bus), i + len(s))
    if j > i:
        seg = s[:j - i] * gain
        m = min(220, len(seg))                               # a 5 ms fade at the end: no clicks
        seg[-m:] *= np.linspace(1, 0, m)[:, None]
        bus[i:j] += seg


def loudness(x):
    """Integrated loudness in LUFS (ITU-R BS.1770 style: K-weighting, 400 ms blocks, the two gates)."""
    n = len(x)
    X = np.fft.rfft(x, axis=0)
    f = np.fft.rfftfreq(n, 1 / SR)
    shelf = 1 + (10 ** (4 / 20) - 1) * f ** 2 / (f ** 2 + 1500 ** 2)
    hp = f ** 2 / (f ** 2 + 38 ** 2)
    y = np.fft.irfft(X * (shelf * hp)[:, None], n, axis=0)
    blk, hop = int(0.4 * SR), int(0.1 * SR)
    ms = np.array([np.mean(y[i:i + blk] ** 2, axis=0).sum() for i in range(0, n - blk, hop)])
    lk = -0.691 + 10 * np.log10(np.maximum(ms, 1e-12))
    g = ms[lk > -70]
    if not len(g):
        return -99.0
    rel = -0.691 + 10 * np.log10(np.mean(g)) - 10
    g = ms[(lk > -70) & (lk > rel)]
    return -0.691 + 10 * np.log10(np.mean(g))


def limit(x, ceiling=0.89, look=0.005, release=0.08):
    """A look-ahead peak limiter: gain per 64-sample block, smoothed, never above the ceiling."""
    blk = 64
    n = len(x)
    nb = -(-n // blk)
    pk = np.max(np.abs(np.pad(x, ((0, nb * blk - n), (0, 0)))).reshape(nb, blk, 2), axis=(1, 2))
    ahead = max(1, int(look * SR / blk))
    pk = np.max(np.stack([np.roll(pk, -i) for i in range(ahead + 1)]), axis=0)
    want = np.minimum(1.0, ceiling / np.maximum(pk, 1e-9))
    g = np.empty_like(want)
    a = math.exp(-blk / (release * SR))
    cur = 1.0
    for i, w in enumerate(want):
        cur = w if w < cur else w + (cur - w) * a
        g[i] = cur
    gain = np.interp(np.arange(n), np.arange(nb) * blk + blk / 2, g)
    y = x * gain[:, None]
    return np.clip(y, -ceiling, ceiling)


def soundtrack(scenes):
    """The music under a cut, built from its scenes: energy -> patterns; transitions -> risers, impacts, whooshes."""
    total = sum(s.dur for s in scenes)
    n = int(round(total * SR))
    drums, music, fx, send = (np.zeros((n, 2)) for _ in range(4))
    starts = np.cumsum([0] + [s.dur for s in scenes])
    kicks = []

    def at(t):
        i = int(np.searchsorted(starts, t + 1e-6, side='right')) - 1
        i = min(i, len(scenes) - 1)
        return scenes[i], starts[i]

    for k in range(int(round(total / BEAT))):
        t = k * BEAT
        sc, st = at(t)
        e = sc.energy
        kb = int(round((t - st) / BEAT))                     # beat within the scene
        left = int(round(sc.dur / BEAT)) - kb                # beats left in the scene, this one included
        bar, pos = divmod(k, 4)
        ci = bar % 4
        chord, root, arp = PROG[ci], ROOTS[ci], ARPS[ci]
        tail = e == 'outro' and kb >= 8
        if e == 'outro' and sc.dur <= 4.6:
            tail = kb >= 4
        # drums
        kick_on = e in ('verse', 'groove', 'drop', 'peak') or (e == 'break' and kb >= 4) or (e == 'outro' and not tail)
        if kick_on:
            put(drums, kick(), t, 0.55)
            kicks.append(t)
        if kick_on and e != 'verse' and pos in (1, 3):
            put(drums, clap(), t, 0.5)
            put(send, clap(), t, 0.16)
        if e == 'verse' and pos == 3:
            put(drums, clap(), t, 0.32)
            put(send, clap(), t, 0.12)
        if e == 'intro':
            for s16 in range(4):
                put(drums, hat(), t + s16 * BEAT / 4, 0.08 + (0.05 if s16 == 2 else 0), pan=0.3)
        elif not tail:
            put(drums, hat(), t + BEAT / 2, 0.22, pan=0.25)
            if e in ('groove', 'drop', 'peak', 'outro'):
                for s16 in (1, 3):
                    put(drums, hat(), t + s16 * BEAT / 4, 0.09, pan=-0.25)
            if e in ('drop', 'peak'):
                put(drums, hat(True), t + BEAT / 2, 0.14, pan=0.2)
        if e == 'peak' and left <= 2:                        # a snare roll into the next scene
            for s16 in range(4 if left == 2 else 8):
                put(drums, snare(), t + s16 * BEAT / (4 if left == 2 else 8), 0.12 + 0.1 * (2 - left + s16 / 8))
        # bass
        if e in ('verse',) and not tail:
            for half in (0, 1):
                put(music, bass(root + 12 * half, 0.2, 600), t + half * BEAT / 2, 0.17)
        elif e in ('groove', 'drop', 'peak', 'outro') and not tail or (e == 'break' and kb >= 4):
            put(music, bass(root + (12 if pos == 3 else 0), 0.2, 900 if e != 'groove' else 700), t + BEAT / 2, 0.24)
            if pos == 3:
                put(music, bass(root + 12, 0.1, 900), t + 3 * BEAT / 4, 0.15)
        # chords: a pad every bar, stabs on syncopated sixteenths, an arpeggio in the drops
        if pos == 0:
            cut = {'intro': 900, 'verse': 1600, 'break': 1300, 'outro': 2200}.get(e, 2000)
            lvl = {'intro': 0.6, 'verse': 0.45, 'break': 0.62, 'outro': 0.6}.get(e, 0.36)
            dur = BAR * (2 if tail else 1)
            put(music, pad(chord, dur, cut), t, lvl)
            put(send, pad(chord, dur, cut), t, lvl * 0.5)
        if e in ('groove', 'drop', 'peak') and not tail:
            for at16 in ((0.75, 1.5, 2.75) if e != 'groove' else (1.5, 3.5)):
                if int(at16) == pos:
                    put(music, stab(chord), t + (at16 - pos) * BEAT, 0.34, pan=0.1)
                    put(send, stab(chord), t + (at16 - pos) * BEAT, 0.12)
        if e in ('drop', 'peak', 'break') and not tail:
            for s16 in range(4):
                idx = ARP_ORDER[(pos * 4 + s16) % 8]
                note = arp[idx] + (12 if e == 'peak' else 0)
                g = (0.22 if s16 == 0 else 0.16) * (0.75 if e == 'break' else 1)
                ts = t + s16 * BEAT / 4
                pan = 0.35 if s16 % 2 else -0.35
                put(music, pluck(note, 2200 if e == 'break' else 3600), ts, g, pan)
                put(send, pluck(note), ts, g * 0.6)
                put(music, pluck(note), ts + 0.375, g * 0.35, -pan)       # a dotted-eighth echo
        if e == 'verse' and pos in (0, 2) and not tail:
            put(music, pluck(arp[pos // 2 * 2], 1800), t, 0.14, -0.3)
    # transitions and the small sounds on the beat
    for s, st in zip(scenes, starts):
        if st > 0:
            if s.trans in ('whip', 'rise'):
                put(fx, whoosh(0.5), st - 0.18, 0.32 if s.trans == 'whip' else 0.22)
            if s.build or s.trans in ('zoom', 'wipe'):
                d = s.build or (2.0 if s.trans == 'zoom' else 1.0)
                put(fx, riser(d), st - d, 0.22)
            if s.hit or s.trans in ('zoom', 'wipe'):
                put(fx, crash(), st, 0.2)
                put(send, crash(), st, 0.05)
                if s.trans == 'zoom' or s.hit:
                    put(fx, impact(), st, 0.3)
                    put(send, impact(), st, 0.1)
        for ts, kind in s.sfx:
            snd, g = dict(ding=(ding(), 0.15), blip=(blip(), 0.1), enter=(enter_key(), 0.3))[kind]
            put(fx, snd, st + ts, g, 0.15)
            put(send, snd, st + ts, g * 0.6)
    # sidechain: the chords and bass duck under every kick
    duck = np.ones(n)
    shape_ = 1 - 0.6 * (1 - np.exp(-tax(0.4) / 0.004)) * np.exp(-tax(0.4) / 0.14)
    for tk in kicks:
        i = int(round(tk * SR))
        j = min(n, i + len(shape_))
        duck[i:j] = np.minimum(duck[i:j], shape_[:j - i])
    music *= duck[:, None]
    # a room: convolution with decaying noise, a little darker
    ir_t = tax(1.6)
    ir = np.stack([RNG.standard_normal(len(ir_t)), RNG.standard_normal(len(ir_t))], 1) * np.exp(-ir_t / 0.45)[:, None]
    ir = bandpass(ir, lo=200, hi=6000) * 0.02
    size = 1 << int(math.ceil(math.log2(n + len(ir))))
    wet = np.stack([np.fft.irfft(np.fft.rfft(send[:, c], size) * np.fft.rfft(ir[:, c], size), size)[:n] for c in (0, 1)], 1)
    mix = drums + music + fx + wet
    mix = bandpass(mix, lo=28)                               # nothing below the speakers
    # master: loudness to about -14 LUFS, gentle saturation, a look-ahead limiter at -1 dBFS, fades
    mix *= 10 ** ((-13.6 - loudness(mix)) / 20)
    mix = np.tanh(mix * 1.1) / 1.1
    fade = np.ones(n)
    fi, fo = int(0.25 * SR), int(1.8 * SR)
    fade[:fi] = np.sin(np.linspace(0, np.pi / 2, fi)) ** 2
    fade[-fo:] = np.cos(np.linspace(0, np.pi / 2, fo)) ** 2
    mix *= fade[:, None]
    return limit(mix)


def describe(x):
    """Levels and balance of a track, as numbers (it cannot be listened to here)."""
    peak = 20 * np.log10(np.max(np.abs(x)) + 1e-12)
    up = np.fft.irfft(np.fft.rfft(x, axis=0), 4 * len(x), axis=0) * 4                 # 4x oversampled, for true peak
    tpk = 20 * np.log10(np.max(np.abs(up)) + 1e-12)
    lufs = loudness(x)
    rms = 20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-12)
    X = np.abs(np.fft.rfft(x.mean(1))) ** 2
    f = np.fft.rfftfreq(len(x), 1 / SR)
    bands = [(20, 60, 'sub'), (60, 250, 'low'), (250, 2000, 'mid'), (2000, 6000, 'high-mid'), (6000, 20000, 'air')]
    tot = X[(f >= 20) & (f < 20000)].sum()
    share = ', '.join(f'{name} {100 * X[(f >= a) & (f < b)].sum() / tot:.0f}%' for a, b, name in bands)
    clipped = int(np.sum(np.abs(x) >= 0.999))
    sec = [20 * np.log10(np.sqrt(np.mean(x[i:i + SR] ** 2)) + 1e-12) for i in range(0, len(x) - SR, SR)]
    return (f'peak {peak:.1f} dBFS, true peak {tpk:.1f} dBTP, loudness {lufs:.1f} LUFS, RMS {rms:.1f} dBFS, '
            f'crest {peak - rms:.1f} dB, clipped samples {clipped}; energy {share}; '
            f'loudest second {max(sec):.1f} dBFS RMS, quietest {min(sec):.1f}')


def write_wav(path, x):
    y = x + (RNG.random(x.shape) - RNG.random(x.shape)) / 32768          # TPDF dither
    data = np.clip(np.round(y * 32767), -32768, 32767).astype('<i2')
    with wave.open(path, 'wb') as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(data.tobytes())


# ------------------------------------------------------------------------------------------ output
def encode(scenes, out, size, fps=FPS, audio=None):
    W, H = size
    cmd = [FF, '-y', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(fps), '-i', '-']
    if audio:
        cmd += ['-i', audio, '-map', '0:v', '-map', '1:a', '-c:a', 'aac', '-b:a', '192k', '-shortest']
    cmd += ['-vf', 'scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709',
            '-c:v', 'libx264', '-preset', 'slow', '-crf', '18', '-movflags', '+faststart']
    cmd += [] if audio else ['-an']
    p = subprocess.Popen(cmd + [out], stdin=subprocess.PIPE)
    t = time.time()
    for k, img in enumerate(frames(scenes, fps)):
        p.stdin.write(img.tobytes())
        if k % 300 == 0:
            print(f'  {os.path.basename(out)}: frame {k}  ({time.time() - t:.0f} s)', flush=True)
    p.stdin.close()
    if p.wait():
        sys.exit(f'ffmpeg failed on {out}')


def make_gif(scenes, out, fps=20, width=960):
    tmp = os.path.join(tempfile.mkdtemp(), 'gif.mp4')
    p = subprocess.Popen([FF, '-y', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', '1920x1080', '-r', str(fps),
                          '-i', '-', '-vf', f'scale={width}:-2:flags=lanczos', '-c:v', 'libx264', '-crf', '8',
                          '-pix_fmt', 'yuv444p', tmp], stdin=subprocess.PIPE)
    for img in frames(scenes, fps):
        p.stdin.write(img.tobytes())
    p.stdin.close()
    p.wait()
    subprocess.run([FF, '-y', '-v', 'error', '-i', tmp, '-vf',
                    'split[a][b];[a]palettegen=max_colors=192:stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle',
                    '-loop', '0', out], check=True)
    os.remove(tmp)


def poster(path, W=1920, H=1080):
    """A still for the README and link previews: the name, the promise, the real result."""
    c = background(W, H).copy()
    x = 110
    blit(c, wordmark(96), x, 96)
    blit(c, text(TEXT['tagline'], 44, 600, INK2), x + 4, 230)
    blit(c, text(TEXT['say'], 120, 900, INK), x, 330)
    blit(c, text(f'“{TEXT["request"]}”', 42, 500, INK2, width=660), x, 480)
    blit(c, text(TEXT['does'], 120, 900, BLUE), x, 600)
    (n1, l1), (n2, l2) = TEXT['hook_first'], TEXT['hook_done']
    blit(c, runs(((n1 + ' ', INK), (l1, INK2), ('   ·   ', INK3), (n2 + ' ', INK), (l2, INK2)), 46, 800), x, 780)
    blit(c, label_chip(TEXT['real_time'], 26), x, 870)
    blit(c, text(TEXT['hook_note'], 30, 500, INK3), x, 948)
    clip = Clip('calendar', (850, 50, 1860, 1030))
    clip.draw(c, Hook.SRC + 6.2)
    clip.close()
    c.save(path)


def main():
    ap = argparse.ArgumentParser(description='render the NanoSkydive promo videos and their soundtrack')
    ap.add_argument('--only', nargs='*', default=['wide', 'square', 'gif', 'poster'], choices=['wide', 'square', 'gif', 'poster'])
    ap.add_argument('--url', default=URL, help='a link for the last card, e.g. github.com/you/NanoSkydive')
    ap.add_argument('--stills', nargs=2, metavar=('CUT', 'TIMES'), help='save PNGs of a cut (wide, square or gif) at these comma-separated times')
    ap.add_argument('--track', action='store_true', help='only the soundtracks, as WAV files, with their levels')
    ap.add_argument('--out', help='where the files go (default: assets/; for --stills and --track, this folder)')
    a = ap.parse_args()
    a.out = a.out or (os.getcwd() if (a.stills or a.track) else ASSETS)
    os.makedirs(a.out, exist_ok=True)
    cuts = dict(wide=lambda: wide(url=a.url), square=lambda: square(url=a.url), gif=gif)
    if a.stills:
        scenes = cuts[a.stills[0]]()
        starts = np.cumsum([0] + [s.dur for s in scenes])
        for s, st in zip(scenes, starts):
            s.start = st
        for want in [float(x) for x in a.stills[1].split(',')]:
            i = min(int(np.searchsorted(starts, want, side='right')) - 1, len(scenes) - 1)
            path = os.path.join(a.out, f'still-{a.stills[0]}-{want:05.2f}.png')
            scenes[i].frame(want - starts[i]).save(path)
            scenes[i].close()
            print(path)
        return
    if a.track:
        for name in ('wide', 'square'):
            x = soundtrack(cuts[name]())
            path = os.path.join(a.out, f'promo-{name}.wav')
            write_wav(path, x)
            print(f'{path}  {len(x) / SR:.1f} s: {describe(x)}')
        return
    tmp = tempfile.mkdtemp()
    for name, out, size in (('wide', 'promo.mp4', (1920, 1080)), ('square', 'promo-square.mp4', (1080, 1080))):
        if name in a.only:
            scenes = cuts[name]()
            check_beats(scenes)
            x = soundtrack(scenes)
            wav = os.path.join(tmp, f'{name}.wav')
            write_wav(wav, x)
            print(f'{out} soundtrack, {len(x) / SR:.1f} s: {describe(x)}')
            encode(scenes, os.path.join(a.out, out), size, audio=wav)
    if 'gif' in a.only:
        scenes = gif()
        check_beats(scenes)
        make_gif(scenes, os.path.join(a.out, 'promo.gif'))
    if 'poster' in a.only:
        poster(os.path.join(a.out, 'promo-poster.png'))
    for name in ('promo.mp4', 'promo-square.mp4', 'promo.gif', 'promo-poster.png'):
        path = os.path.join(a.out, name)
        if os.path.exists(path):
            print(f'{path}  {os.path.getsize(path) / 1e6:.1f} MB')


if __name__ == '__main__':
    main()

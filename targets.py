"""targets: a synthetic screen for tests and timing. Numbered circles; click them in order.

It needs no display, no permissions and no simulator (only Pillow), so it runs anywhere, and it knows
the ground truth: every click is a hit or a miss. Two modes:

    all   every circle is visible from the start, so one look can plan many clicks
    one   only the next circle is visible, so every click needs a fresh look (a reaction test)

    uv run nano.py --env targets --instruct none "click the circles in order"
"""
import io
import random

from PIL import Image, ImageDraw, ImageFont


class Targets:
    world = 'a canvas'

    def __init__(self, cfg=None, n=8, mode='all'):
        side, n, mode = getattr(cfg, 'max_side', 1280), getattr(cfg, 'n', n), getattr(cfg, 'mode', mode)
        self.size = (side, round(side * 0.625))             # 16:10, like a laptop screen
        self.n, self.mode, self.r, self.dry = n, mode, max(12, side // 46), False
        self.seed = getattr(cfg, 'seed', 0)
        self.reset()
        self.help = ('Blue circles carry numbers. Click them in ascending order, starting with the lowest number '
                     'that is still blue; each click must land inside its circle. Green circles are already done.'
                     + (' Only one blue circle is visible at a time; the next appears after a hit.' if mode == 'one' else ''))

    def reset(self, task=None):
        self.hit, self.misses, self.at, rng = 0, 0, [], random.Random(self.seed)
        while len(self.at) < self.n:                        # scatter the circles so that none overlap
            x, y = rng.randint(2 * self.r, self.size[0] - 2 * self.r), rng.randint(2 * self.r, self.size[1] - 2 * self.r)
            if all((x - a) ** 2 + (y - b) ** 2 > (3 * self.r) ** 2 for a, b in self.at):
                self.at.append((x, y))

    def observe(self):
        img = Image.new('RGB', self.size, (242, 242, 245))
        draw, font = ImageDraw.Draw(img), ImageFont.load_default(size=self.r)
        for i, (x, y) in enumerate(self.at):
            if i > self.hit and self.mode == 'one':
                continue                                    # not shown yet
            fill = (60, 170, 90) if i < self.hit else (40, 90, 220)
            draw.ellipse((x - self.r, y - self.r, x + self.r, y + self.r), fill=fill)
            draw.text((x, y), str(i + 1), fill='white', font=font, anchor='mm')
        buf = io.BytesIO()
        img.save(buf, 'JPEG', quality=80)
        return buf.getvalue()

    def act(self, verb, args):
        if verb in ('move', 'point'):
            return 'ok'
        if verb != 'click':
            return f'error: {verb} does nothing here, only click'
        if self.hit < self.n:
            x, y = self.at[self.hit]
            if (args[0] - x) ** 2 + (args[1] - y) ** 2 <= self.r ** 2:
                self.hit += 1
                return f'ok: hit circle {self.hit}'
        self.misses += 1
        return f'error: missed, that is not circle {min(self.hit + 1, self.n)}'

    def done(self):
        return self.hit >= self.n

    def state(self):
        """Ground truth for the run log, never shown to the models: every circle's centre and radius in pixels, hits, misses."""
        return {'at': [list(p) for p in self.at], 'r': self.r, 'hit': self.hit, 'misses': self.misses}

    def close(self):
        pass

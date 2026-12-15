"""robot: a tabletop pick-and-place world in MuJoCo, seen through one top-down camera.

Three blocks and three pads (red, green, blue) lie at random places on a table. The models get a 512x512
orthographic top view, so a pixel maps to a table point by a straight line, and they reuse the desktop verbs:
`drag X1 Y1 X2 Y2` picks up the block under the first pixel and sets it down at the second (on top of a block
if one is there, otherwise on the table or a pad); `click X Y` only hovers.

What is real and what is not: the blocks are free bodies that fall, settle and stack under physics. The gripper
is not: it is a kinematic gantry of three mocap bodies (a palm and two fingers) that collides with nothing, and
the grasp is suction-style: a held block is simply pinned under the palm while the fingers close for show.
The simulator advances only inside act(), so the world waits while the models think.

    uv run --extra robot nano.py --env robot "put the red block on the blue pad"
    uv run --extra robot nano.py --env robot --seed 3 --set video=sort.gif "sort the blocks onto their pads"
"""
import io, os, random, re, sys, time
if sys.platform == 'linux':
    os.environ.setdefault('MUJOCO_GL', 'egl')               # headless (apt install libegl1); read once, when mujoco is imported
import mujoco
import numpy as np
from PIL import Image, ImageDraw, ImageFont

W = H = 512                    # the image the models see, in pixels
EXT = 0.6                      # metres of table that image spans: 1.17 mm per pixel
S, PAD = 0.02, 0.055           # half a block (blocks are 4 cm cubes) and the radius of a pad
PALM, OPEN = 0.006, 0.064      # half the thickness of the palm, and the gap between the open fingers
HIGH = 0.2                     # palm height while travelling: a held block clears a tower of three
PARK = (0.0, 0.37, HIGH)       # where the gripper rests: just outside the top view, so it hides nothing
SPEED = 0.8                    # metres per simulated second, on average
LEAN = 0.008                   # a stacked block sits this far off centre, or the top view would hide the one below
COLOURS = {'red': ('.85 .1 .1', '1 .62 .6'), 'green': ('.1 .6 .15', '.6 .88 .62'), 'blue': ('.1 .25 .85', '.62 .74 1')}  # block, pad
CLAUSE = re.compile(r'(red|green|blue)(?: block)? (?:on|onto|on top of|to) (?:the )?(red|green|blue) (pad|block)')


def xy(u, v):
    """Image pixel -> table point in metres. Exact, because the camera is orthographic."""
    return np.array([(u + .5) / W - .5, .5 - (v + .5) / H]) * EXT


def scene(seed):
    """The MJCF, written by hand. The seed scatters three blocks and three pads, no two closer than 14 cm. The look is
    flat on purpose: light falls along the top camera's axis and nothing shines, so there each colour is one even patch."""
    rng, at = random.Random(seed), []
    while len(at) < 6:
        p = np.array([rng.uniform(-.21, .21), rng.uniform(-.21, .21)])
        if all(np.linalg.norm(p - q) > .14 for q in at):
            at.append(p)
    blocks = ''.join(f'<body name="{c}" pos="{x:.3f} {y:.3f} {S}"><freejoint name="{c}"/>'
                     f'<geom name="{c}" type="box" size="{S} {S} {S}" rgba="{rgb} 1"/></body>'
                     for (c, (rgb, _)), (x, y) in zip(COLOURS.items(), at))
    pads = ''.join(f'<geom name="{c} pad" class="ghost" type="cylinder" pos="{x:.3f} {y:.3f} .001" size="{PAD} .001" rgba="{rgb} 1"/>'
                   for (c, (_, rgb)), (x, y) in zip(COLOURS.items(), at[3:]))
    return f"""<mujoco>
  <option noslip_iterations="3"/>  <!-- or an off-centre stack creeps apart, a centimetre in ten seconds -->
  <visual><global offwidth="{W}" offheight="{H}"/><headlight ambient=".5 .5 .5" diffuse=".2 .2 .2" specular="0 0 0"/></visual>
  <default><default class="ghost"><geom contype="0" conaffinity="0" rgba=".2 .2 .23 1"/></default></default>
  <worldbody>
    <light directional="true" pos="0 0 1.5" dir="0 0 -1" diffuse=".3 .3 .3" specular="0 0 0"/>
    <camera name="top" pos="0 0 1.5" xyaxes="1 0 0 0 1 0" projection="orthographic" fovy="{EXT}"/>
    <camera name="side" pos="0 -.8 .64" xyaxes="1 0 0 0 .61 .79" fovy="42"/>
    <geom name="floor" type="plane" size="0 0 1" pos="0 0 -.02" rgba=".42 .44 .48 1"/>
    <geom name="table" type="box" size=".31 .31 .01" pos="0 0 -.01" rgba=".94 .94 .92 1"/>
    {pads}{blocks}
    <body name="palm" mocap="true" childclass="ghost"><geom type="box" size=".036 .014 {PALM}"/>
      <geom type="cylinder" fromto="0 0 0 0 0 .7" size=".007"/></body>
    <body name="left" mocap="true" childclass="ghost"><geom type="box" size=".004 .012 .018"/></body>
    <body name="right" mocap="true" childclass="ghost"><geom type="box" size=".004 .012 .018"/></body>
  </worldbody>
</mujoco>"""


class Robot:
    world = 'a robot arm over a table, seen from above'
    help = ('The image is a camera looking straight down at the table. The three small solid squares are blocks (one red, one green, '
            'one blue); the three large pale discs are pads in the same colours. A block resting on another block sits a little off '
            'centre, so the block below still shows along two of its edges.\n'
            'drag X1 Y1 X2 Y2 is pick and place: it lifts the block at the first point and sets it down at the second, on a pad, on the '
            'bare table, or on top of the block that is there. Aim at centres. Only the top block of a stack can be lifted. To put A '
            'on B, leave B where it is and move A onto it; build a stack from the bottom up.\n'
            'click X Y only hovers the gripper over a point and touches nothing. There is no keyboard and nothing to wait for: never '
            'use type, press, scroll or wait. A step in words reads like do "move the red block onto the blue pad".')
    size, dry = (W, H), False

    def __init__(self, cfg=None):
        self.m = mujoco.MjModel.from_xml_string(scene(getattr(cfg, 'seed', 0)))
        self.d, self.r, self.video, self.film = mujoco.MjData(self.m), mujoco.Renderer(self.m, H, W), getattr(cfg, 'video', None), []
        self.reset()

    def reset(self, task=None):
        """Back to the seed's layout. Plain rules turn the task into the goal: triples (block, colour, 'pad' or 'block')
        that must all hold, one per clause like "the red block on the blue pad"; sorting is each block on its own pad."""
        mujoco.mj_resetData(self.m, self.d)
        self.p, self.gap, self.held, self.ticks, self.task, self.note = np.array(PARK), OPEN, None, -1, task or '', task or ''
        self.goal = [(c, c, 'pad') for c in COLOURS] if re.search('sort|match', self.task.lower()) else CLAUSE.findall(self.task.lower())
        self._step()

    def _step(self):
        """One tick of the world: the gripper is where it was told to be, a held block rides under the palm."""
        side = self.gap / 2 + .004                          # the fingers hang from the palm, one on each side
        self.d.mocap_pos[:] = self.p + [[0, 0, 0], [-side, 0, -.024], [side, 0, -.024]]
        if self.held:                                       # pinned, upright and still: no physics while it is held
            self.d.joint(self.held).qpos[:], self.d.joint(self.held).qvel[:] = [*(self.p - [0, 0, PALM + S]), 1, 0, 0, 0], 0
        mujoco.mj_step(self.m, self.d)
        self.ticks += 1
        if self.video and self.ticks % 25 == 0:             # 25 ticks of 2 ms: 20 frames per simulated second
            self.film.append((self.d.qpos.copy(), self.d.mocap_pos.copy(), self.note, time.perf_counter()))

    def _glide(self, *path, gap=None):
        """Move the palm through the points, and the fingers to a gap, on a smoothstep: slow start, slow stop."""
        for to in path:
            p0, g0, to = self.p, self.gap, np.array(to, float)
            n = int(max(np.linalg.norm(to - p0) / SPEED, .15) / self.m.opt.timestep)
            for i in range(1, n + 1):
                s = (i / n) ** 2 * (3 - 2 * i / n)
                self.p, self.gap = p0 + s * (to - p0), g0 + s * ((g0 if gap is None else gap) - g0)
                self._step()

    def _under(self, at, skip=None):
        """The block nearest to a table point, if its centre is within a block width on both axes (exactly when a
        block set down there would touch it). If blocks are stacked on it, the top one."""
        far = lambda c, p: np.abs(self.d.body(c).xpos[:2] - p).max() if c != skip else 1
        near = min(COLOURS, key=lambda c: far(c, at))
        stack = [c for c in COLOURS if far(c, self.d.body(near).xpos[:2]) < S]
        return max(stack, key=lambda c: self.d.body(c).xpos[2]) if far(near, at) < 2 * S else None

    def _drag(self, a, b):
        block = self._under(a)
        if block is None:
            return 'error: no block at the first point'
        below = self._under(b, skip=block)                  # a block there? then go on top of it, a little off centre
        (x, y, z), (bx, by, bz) = self.d.body(block).xpos, self.d.body(below).xpos + [LEAN, -LEAN, S] if below else (*b, 0)
        self._glide((x, y, HIGH), (x, y, z + S + PALM))                                 # over the block, down onto it
        self._glide(self.p, gap=2 * S)                      # the fingers close; what holds is the palm (suction)
        self.held = block
        self._glide((x, y, HIGH), (bx, by, HIGH), (bx, by, bz + 2 * S + PALM + .002))  # up, across, down to 2 mm above
        self.held = None                                    # let go: from here on the block is plain physics again
        self._glide(self.p, gap=OPEN)
        self._glide((bx, by, HIGH), PARK)
        return f'ok: moved the {block} block' + (f' onto the {below} block' if below else '')

    def act(self, verb, args):
        self.note = f'{self.task}   >   {verb} ' + ' '.join(map(str, args))            # the film's caption
        if verb == 'drag':                                  # a block is set down well inside the image
            return self._drag(xy(*args[:2]), np.clip(xy(*args[2:]), 2.5 * S - EXT / 2, EXT / 2 - 2.5 * S))
        if verb in ('click', 'move', 'point'):
            self._glide((*xy(*args), HIGH))
            return 'ok: the gripper hovers there and touched nothing; use drag to pick and place'
        return f'error: {verb} does nothing here; only drag (pick and place) and click (hover) exist'

    def done(self):
        """True or False for a recognised goal, else None. On a pad: over the disc. On a block: resting on top of it."""
        def on(a, b, kind):
            gap = self.d.body(a).xpos - (self.m.geom(b + ' pad').pos if kind == 'pad' else self.d.body(b).xpos)
            return np.hypot(*gap[:2]) < PAD if kind == 'pad' else np.hypot(*gap[:2]) < S and abs(gap[2] - 2 * S) < S / 2
        return bool(all(on(*g) for g in self.goal)) if self.goal else None

    def state(self):
        """Ground truth for the run log, never shown to the models: the centre of every block and pad, in metres."""
        return {n: (self.m.geom(n).pos if 'pad' in n else self.d.body(n).xpos).round(4).tolist() for c in COLOURS for n in (c, c + ' pad')}

    def _render(self, camera):
        self.r.scene.flags[mujoco.mjtRndFlag.mjRND_SHADOW] = camera != 'top'            # shadows only in the film
        self.r.update_scene(self.d, camera)
        return self.r.render()

    def observe(self):
        buf = io.BytesIO()
        Image.fromarray(self._render('top')).save(buf, 'JPEG', quality=90)
        return buf.getvalue()

    def close(self):
        """With --set video=FILE.gif, write the film: an angled view beside the models' view, the arm at simulated speed,
        a still for as long as the models really took to answer. Rendered only now, from snapshots: filming is free."""
        frames, strip, font = [], np.full((40, 2 * W, 3), 255, np.uint8), self.film and ImageFont.load_default(size=20)
        for qpos, mocap, note, _ in self.film:
            self.d.qpos[:], self.d.mocap_pos[:] = qpos, mocap
            mujoco.mj_forward(self.m, self.d)
            frame = Image.fromarray(np.vstack([np.hstack([self._render('side'), self._render('top')]), strip]))
            ImageDraw.Draw(frame).text((12, H + 8), note, fill='black', font=font)
            frames.append(frame.resize((720, 388)))
        if frames:                                          # 50 ms a frame, or the real pause; the last frame lingers
            waits = [int(min(max(50, (b[3] - a[3]) * 1e3), 5000)) for a, b in zip(self.film, self.film[1:])]
            frames[0].save(self.video, save_all=True, append_images=frames[1:], loop=0, duration=waits + [2500])
        self.r.close()

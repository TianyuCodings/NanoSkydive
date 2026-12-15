"""film: make the demo videos in assets/ from real runs of nano.py.

    uv run --with imageio-ffmpeg demo/film.py desktop               # the Skydive-style tour on the real Safari window
    uv run --with imageio-ffmpeg demo/film.py speed                 # Aim: ten targets in one burst, then one at a time
    uv run --with imageio-ffmpeg --extra robot demo/film.py robot   # the tabletop: sort, then stack
    uv run --with imageio-ffmpeg demo/film.py render runs/film-...  # render a recorded desktop take again

desktop and speed run nano.py's own main() with `--live --app Safari --region R` at its prompt (one task
after another, as a person would type them; the tasks are handed to its input()). A recorder grabs only
that region, 20 times a second, with the pointer position (screen grabs on macOS never contain the
pointer, so it is drawn where it was). Both live in this one process because macOS stalls a screen grab
for 30 s when two processes grab at once; here nano.py's looks and the recorder's grabs take turns on a
lock, which can delay a look by one grab (about 20 ms). Nothing is staged: every action on screen is
nano.py's. Before the take nano.py itself clicks Reset and Home (not filmed). Afterwards each task's
events.jsonl puts the request, a clock and the commands on the frames at the moment they happened (the
clock's zero is the moment the task was handed to input()), and the page title (its state as JSON) is
checked after every task. A take with a failed task is kept in runs/film-* but not rendered (--force).

robot runs nano.py's loop in this process on robot.py's world, keeps the world's snapshots, and renders
them larger, with the request, a real-time clock and the commands. The simulator waits while the models
think, so those pauses are real time; the arm's moves are shown at their simulated speed and labelled so.

Safari must show demo/playground.html at the region (default 10,172,1220,738; see demo/README.md).
Only System Events is asked about the window (never Safari itself), and only the region is captured.
"""
import argparse, glob, json, os, queue, subprocess, sys, threading, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, 'assets')
REGION = '10,172,1220,738'
FPS = 20
MODEL = 'openai/gpt-6.1-terra'

TOUR = [   # (what is typed at the prompt, what the page title must say afterwards)
    ('where do I turn on dark mode? point at it', lambda s: s.get('hover') == 'dark' and s.get('dark') is False),
    ('turn on dark mode', lambda s: s.get('dark') is True),
    ('go to the calculator and work out 12 times 7', lambda s: s.get('result') == 84),
    ('turn on do not disturb and switch the sound off',     # (the to-do list was tried first: in Safari, Enter after typing
     lambda s: 'quiet' in s.get('on', []) and 'sound' not in s.get('on', [])),   # did not add, and the reviewer needed 13 s to repair it)
    ('go to Aim and click the targets in order', lambda s: s.get('done') is True and s.get('misses') == 0),
]
SETUP = ['click the Reset button in the top bar', 'click Home in the top bar']   # Reset reloads the page
SPEED = [
    ('go to Aim and click the targets in order', lambda s: s.get('mode') == 'all' and s.get('done') is True and s.get('misses') == 0),
    ('click One at a time, then click the targets in order', lambda s: s.get('mode') == 'one' and s.get('done') is True and s.get('misses') == 0),
]


# ------------------------------------------------------------------------------------------- the stage
def page_state():
    """The page's state, from Safari's window title, asked of System Events (never of Safari itself)."""
    out = subprocess.run(['osascript', '-e', 'tell application "System Events" to tell process "Safari" to get name of window 1'],
                         capture_output=True, text=True, timeout=15).stdout
    return json.loads(out[out.find('{'):out.rfind('}') + 1] or 'null')


def window():
    out = subprocess.run(['osascript', '-e', 'tell application "System Events" to tell process "Safari" to get {position, size} of window 1'],
                         capture_output=True, text=True, timeout=15).stdout
    return [int(v) for v in out.replace(' ', '').strip().split(',')]


GRAB = threading.Lock()   # macOS stalls a screen grab for 30 s when two run at once: nano.py's looks and the recorder take turns


class Recorder:
    """Grab one rectangle of the screen FPS times a second, with the pointer position, into numbered JPEGs."""

    def __init__(self, box, folder):
        import mss
        self.mss, self.box, self.folder, self.index = mss, box, folder, []
        self.stop, self.q = threading.Event(), queue.Queue(maxsize=600)
        os.makedirs(folder, exist_ok=True)
        self.writers = [threading.Thread(target=self.write, daemon=True) for _ in range(2)]
        self.grabber = threading.Thread(target=self.grab, daemon=True)

    def write(self):
        from PIL import Image
        while (item := self.q.get()) is not None:
            i, size, raw = item
            Image.frombytes('RGB', size, raw, 'raw', 'BGRX').save(os.path.join(self.folder, f'{i:05d}.jpg'), quality=92)

    def grab(self):
        from pynput.mouse import Controller
        mouse = Controller()
        with self.mss.MSS() as sct:
            nxt, i = time.time(), 0
            while not self.stop.is_set():
                with GRAB:
                    t = time.time()
                    shot = sct.grab(self.box)
                    t = (t + time.time()) / 2
                x, y = mouse.position
                self.q.put((i, shot.size, shot.bgra))
                self.index.append([i, round(t, 4), round(x, 1), round(y, 1)])
                i += 1
                nxt = max(nxt + 1 / FPS, time.time())
                time.sleep(max(0.0, nxt - time.time()))

    def __enter__(self):
        for t in self.writers + [self.grabber]:
            t.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.grabber.join()
        for _ in self.writers:
            self.q.put(None)
        for t in self.writers:
            t.join()


class Prompt:
    """nano.py's own main(), at its prompt, in this process: tasks are handed to its input() one at a time.
    (In this process because its screen grabs and the recorder's must take turns.)"""

    def __init__(self, args, log):
        import builtins
        sys.path[:0] = [ROOT]
        import nano, desktop

        class Filmed(desktop.Desktop):
            def grab(self):
                with GRAB:
                    return super().grab()

        nano.make_env = lambda cfg: Filmed(cfg)
        self.tasks, self.ready, self.log = queue.Queue(), threading.Semaphore(0), open(log, 'w')
        out = sys.stdout

        class Tee:
            def write(_, text):
                out.write(text)
                self.log.write(text)
                self.log.flush()

            def flush(_):
                out.flush()

        sys.stdout = Tee()

        def ask(prompt=''):
            print(prompt, end='')
            self.ready.release()                            # nano.py finished the last task and waits for the next
            task = self.tasks.get()
            print(task)
            return task

        builtins.input = ask
        os.chdir(ROOT)
        self.thread = threading.Thread(target=nano.main, args=(args,), daemon=True)
        self.thread.start()

    def wait_prompt(self, timeout=180):
        return self.ready.acquire(timeout=timeout)

    def send(self, task):
        self.tasks.put(task)

    def close(self):
        self.send('quit')
        self.thread.join(10)


def run_dir_for(task, after):
    """The run folder nano.py made for this task: the newest desktop run that started after `after`."""
    for d in sorted(glob.glob(os.path.join(ROOT, 'runs', '*-desktop-*')), key=os.path.getmtime, reverse=True):
        if os.path.getmtime(d) + 2 < after:
            break
        try:
            first = json.loads(open(os.path.join(d, 'events.jsonl')).readline())
        except (OSError, ValueError):
            continue
        if first.get('task') == task:
            return d
    return None


def take(plan, name, region, extra=()):
    """Record one take: every task of the plan at one nano.py prompt. Returns the take folder."""
    x, y, w, h = map(int, region.split(','))
    pos_size = window()
    state = page_state()
    print(f'Safari window {pos_size}, page view {state and state.get("view")}')
    if state is None or state.get('view') != [w, h]:
        raise SystemExit(f'the page does not fill the region {region}: is demo/playground.html showing in Safari?')
    folder = os.path.join(ROOT, 'runs', time.strftime('film-%Y%m%d-%H%M%S-') + name)
    os.makedirs(folder)
    args = ['--live', '--app', 'Safari', '--region', region, *extra]
    nano = Prompt(args, os.path.join(folder, 'nano.txt'))
    if not nano.wait_prompt(60):
        raise SystemExit('nano.py did not reach its prompt')
    for step in SETUP:                                       # not filmed: back to a fresh page, done by nano.py itself
        nano.send(step)
        nano.wait_prompt(90)
        time.sleep(1.0)
    state = page_state()
    print('before the take:', json.dumps(state))
    if state.get('scene') != 'home' or state.get('dark') or state.get('clicks', 0) > 1:
        nano.close()
        raise SystemExit('the setup did not bring the page back to a fresh home screen')
    time.sleep(1.0)
    tasks = []
    with Recorder(dict(left=x, top=y, width=w, height=h), os.path.join(folder, 'frames')) as rec:
        time.sleep(1.5)
        for i, (task, check) in enumerate(plan, 1):
            t_send = time.time()
            nano.send(task)
            finished = nano.wait_prompt(150)
            t_back = time.time()
            time.sleep(0.3)
            state = page_state()
            ok = bool(finished and state and check(state))
            tasks.append(dict(task=task, t_send=round(t_send, 4), t_back=round(t_back, 4), state=state, ok=ok,
                              run=run_dir_for(task, t_send)))
            print(f'{"OK  " if ok else "FAIL"} {task!r} in {t_back - t_send:.2f}s -> {json.dumps(state)[:300]}')
            if not ok:
                break
            time.sleep(1.2)                                  # a beat to see the result before the next request
        time.sleep(1.0)
    nano.close()
    json.dump(dict(region=[x, y, w, h], window=pos_size, args=args, tasks=tasks, frames=rec.index,
                   models=MODEL), open(os.path.join(folder, 'take.json'), 'w'), indent=1)
    print(f'take: {folder}  ({len(rec.index)} frames, {"all tasks passed" if all(t["ok"] for t in tasks) and len(tasks) == len(plan) else "FAILED"})')
    return folder


# ------------------------------------------------------------------------------------------- drawing
def font(size, bold=False, mono=False):
    from PIL import ImageFont
    path = '/System/Library/Fonts/Menlo.ttc' if mono else '/System/Library/Fonts/Helvetica.ttc'
    try:
        return ImageFont.truetype(path, int(size), index=1 if bold else 0)
    except OSError:
        return ImageFont.load_default(size=int(size))


POINTER = [(2, 2), (2, 22), (7.5, 17), (11.1, 25.6), (14.7, 24), (11.1, 15.6), (19, 15.6)]   # the page's own pointer shape


def draw_pointer(d, x, y, k):
    s = 1.35 * k
    pts = [(x + (px - 2) * s, y + (py - 2) * s) for px, py in POINTER]
    d.polygon(pts, fill='#111111', outline='white', width=max(2, int(1.6 * k)))


def fit(d, text, f, width, sep='   '):
    """Drop whole items from the left until the line fits (the newest commands are at the right)."""
    items = text.split(sep)
    while len(items) > 1 and d.textlength('... ' + sep.join(items), font=f) > width:
        items.pop(0)
    line = sep.join(items)
    return line if line == text else '...' + sep + line


def events_of(run):
    return [json.loads(line) for line in open(os.path.join(run, 'events.jsonl'))] if run else []


class Encoder:
    """Raw frames into an MP4 (sharp) and a lossless half-rate copy at GIF width (turned into the GIF at the end)."""

    def __init__(self, path, size, mp4_width, gif_width=960):
        import imageio_ffmpeg
        self.ff, self.path, self.size, self.n = imageio_ffmpeg.get_ffmpeg_exe(), path, size, 0
        raw = [self.ff, '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{size[0]}x{size[1]}', '-r', str(FPS), '-i', '-']
        self.mp4 = subprocess.Popen(raw + ['-vf', f'scale={mp4_width}:-2:flags=lanczos', '-c:v', 'libx264', '-preset', 'slow',
                                           '-crf', '20', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', path + '.mp4'], stdin=subprocess.PIPE)
        self.tmp = path + '.gif-src.mkv'
        self.gw = gif_width
        raw_half = [a if a != str(FPS) else str(FPS / 2) for a in raw]
        self.lossless = subprocess.Popen(raw_half + ['-vf', f'scale={gif_width}:-2:flags=lanczos', '-c:v', 'libx264rgb', '-qp', '0',
                                                     '-preset', 'ultrafast', self.tmp], stdin=subprocess.PIPE)

    def add(self, img):
        data = img.convert('RGB').tobytes()
        self.mp4.stdin.write(data)
        if self.n % 2 == 0:
            self.lossless.stdin.write(data)
        self.n += 1

    def close(self, colours=128):
        for p in (self.mp4, self.lossless):
            p.stdin.close()
            p.wait()
        pal = self.path + '.palette.png'
        subprocess.run([self.ff, '-v', 'error', '-y', '-i', self.tmp, '-vf', f'palettegen=max_colors={colours}:stats_mode=diff', pal], check=True)
        subprocess.run([self.ff, '-v', 'error', '-y', '-i', self.tmp, '-i', pal, '-lavfi',
                        'paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle', self.path + '.gif'], check=True)
        os.remove(self.tmp)
        os.remove(pal)
        for ext in ('.mp4', '.gif'):
            print(f'{self.path + ext}: {os.path.getsize(self.path + ext) / 1e6:.1f} MB')


def status_at(evs, t, t_end):
    """What the loop is doing at run time t, in words, from the run log."""
    if t_end is not None and t >= t_end:
        return None
    plan = None
    for e in evs:
        if e['type'] == 'line' and e['role'] == 'instruct' and e['t'] <= t and e['raw'].startswith('do '):
            plan = e['raw']
    for e in evs:
        if e['type'] == 'call' and e['t_req'] is not None and e['t_req'] <= t <= e['t_end']:
            if e['role'] == 'decide':
                return 'decision model: looking at the page and writing commands' + (f'   (step: {plan[3:]})' if plan else '')
            return 'instruction model: checking the result'
    return 'acting'


def render_desktop(folder, out, title, footer, force=False):
    from PIL import Image, ImageDraw
    take = json.load(open(os.path.join(folder, 'take.json')))
    tasks = take['tasks']
    if not force and not all(t['ok'] for t in tasks):
        raise SystemExit('this take has a failed task: not rendered (pass --force to render it anyway)')
    rx, ry, rw, rh = take['region']
    frames = take['frames']
    first = Image.open(os.path.join(folder, 'frames', f'{frames[0][0]:05d}.jpg'))
    k = first.size[0] / rw                                  # 2 on a Retina screen
    top, bottom = int(92 * k), int(112 * k)
    W, H = first.size[0], first.size[1] + top + bottom
    stories = []
    for t in tasks:
        evs = events_of(t['run'])
        end = next((e for e in evs if e['type'] == 'end'), None)
        size = next((e['size'] for e in evs if e['type'] == 'frame'), [rw, rh])
        stories.append(dict(t, evs=evs, end=end, size=size))
    f_req, f_small, f_clock, f_cmd, f_status = font(30 * k, True), font(15 * k), font(40 * k, True, True), font(18 * k, mono=True), font(19 * k)
    size = 14 * k
    while ImageDraw.Draw(first).textlength(footer, font=font(size)) > W - 40 * k:
        size -= 0.5
    f_foot = font(size)
    enc = Encoder(out, (W, H), mp4_width=min(W, 1920))
    t_first, t_last = frames[0][1], frames[-1][1]
    j, cache = 0, {}
    for n in range(int((t_last - t_first) * FPS)):
        T = t_first + n / FPS
        while j + 1 < len(frames) and frames[j + 1][1] <= T:
            j += 1
        i, _, px, py = frames[j]
        if i not in cache:
            cache.clear()
            cache[i] = Image.open(os.path.join(folder, 'frames', f'{i:05d}.jpg')).convert('RGB')
        canvas = Image.new('RGB', (W, H), '#0f1115')
        canvas.paste(cache[i], (0, top))
        d = ImageDraw.Draw(canvas)
        story = None
        for s in stories:
            if s['t_send'] <= T:
                story = s
        # top bar: the request and the clock
        if story is None:
            d.text((20 * k, 14 * k), title, font=f_small, fill='#9aa3b2')
            d.text((20 * k, 38 * k), 'waiting for a request', font=f_req, fill='#5d6675')
        else:
            t = T - story['t_send']
            end = story['end']
            t_end = end['t'] if end else story['t_back'] - story['t_send']
            idx = stories.index(story) + 1
            d.text((20 * k, 12 * k), f'request {idx} of {len(take["tasks"])}, typed at the nanoskydive> prompt', font=f_small, fill='#9aa3b2')
            d.text((20 * k, 36 * k), f'"{story["task"]}"', font=f_req, fill='white')
            shown = min(t, t_end)
            d.text((W - 20 * k, 10 * k), f'{shown:5.2f} s', font=f_clock, fill='#ffd75e' if t < t_end else '#7ee08a', anchor='ra')
            d.text((W - 20 * k, 60 * k), 'since the request' if t < t_end else 'finished', font=f_small, fill='#9aa3b2', anchor='ra')
            # stage: rings where clicks landed, for half a second
            iw, ih = story['size']
            for e in story['evs']:
                if e['type'] == 'act' and e['cmd'].split()[0] in ('click', 'double') and 0 <= t - e['t_start'] < 0.5:
                    cx, cy = (float(v) for v in e['cmd'].split()[1:3])
                    cx, cy = (cx + 0.5) * W / iw, top + (cy + 0.5) * (H - top - bottom) / ih
                    r = (10 + 40 * (t - e['t_start'])) * k
                    d.ellipse((cx - r, cy - r, cx + r, cy + r), outline='#ff4f8b', width=int(3 * k))
            # bottom bar: the commands as they ran, then what the loop is doing
            y0 = top + (H - top - bottom)
            acts = [e for e in story['evs'] if e['type'] == 'act' and e['t_start'] <= t]
            line = '   '.join(f'{e["t_start"]:.2f}s {e["cmd"]}' for e in acts) or '(no command yet)'
            d.text((20 * k, y0 + 12 * k), 'ran:', font=f_cmd, fill='#9aa3b2')
            d.text((72 * k, y0 + 12 * k), fit(d, line, f_cmd, W - 92 * k), font=f_cmd, fill='#e8ecf2')
            st = status_at(story['evs'], t, t_end)
            if st is None and end:
                first_act = end.get('first_action_s')
                last_act = max((e['t'] for e in story['evs'] if e['type'] == 'act'), default=0)
                summary = end['status'].removeprefix('done: ')
                st = (f'{end["actions"]} actions: first at {first_act:.2f} s, last done at {last_act:.2f} s; checked and finished at {t_end:.2f} s'
                      + (f'   "{summary}"' if not end['status'].startswith('done: the environment') else ''))
                colour = '#7ee08a'
            else:
                colour = '#8fc7ff'
            d.text((20 * k, y0 + 44 * k), fit(d, st or '', f_status, W - 40 * k), font=f_status, fill=colour)
        d.text((20 * k, H - 28 * k), footer, font=f_foot, fill='#7b8494')
        if rx <= px < rx + rw and ry <= py < ry + rh:
            draw_pointer(d, (px - rx) * k, top + (py - ry) * k, k)
        enc.add(canvas)
    enc.close()


# ------------------------------------------------------------------------------------------- the robot
def robot_take(task, seed, lead):
    sys.path[:0] = [ROOT]
    import nano, robot
    kept = []

    class Filmed(robot.Robot):
        def reset(self, task=None):
            self.t_reset = time.perf_counter()
            super().reset(task)

        def close(self):                                     # keep the snapshots and the renderer for the film
            kept.append(self)

    nano.make_env = lambda cfg: Filmed(cfg)
    summary = nano.main(['--env', 'robot', '--seed', str(seed), '--lead', lead, '--set', 'video=1', task])
    env = kept[0]
    evs = events_of(summary['dir'])
    t0 = env.t_reset - evs[0]['t']
    return env, evs, summary, t0


def render_robot(shots, out):
    """shots: (task, env, evs, summary, t0). Real time while the models think; the arm at simulated speed."""
    import mujoco
    import numpy as np
    from PIL import Image, ImageDraw
    SW, SH, TV = 880, 660, 380
    W, top, bottom = 10 + SW + 10 + TV + 10, 92, 112
    H = top + SH + bottom
    f_req, f_small, f_clock, f_cmd, f_status, f_foot = (font(28, True), font(15), font(40, True, True), font(18, mono=True), font(19), font(14))
    enc = Encoder(out, (W, H), mp4_width=W)
    for n_shot, (task, label, env, evs, summary, t0) in enumerate(shots, 1):
        env.m.vis.global_.offwidth, env.m.vis.global_.offheight = max(SW, 640), max(SH, 640)
        big = mujoco.Renderer(env.m, SH, SW)
        cam = mujoco.MjvCamera()                            # closer than robot.py's own angled camera
        cam.lookat[:], cam.distance, cam.azimuth, cam.elevation = [0, 0.04, 0], 0.9, 90, -42
        film = env.film                                     # (qpos, mocap, note, perf_counter)
        acts = [e for e in evs if e['type'] == 'act']
        end = next(e for e in evs if e['type'] == 'end')
        t_end = end['t']
        # the film's timeline: (snapshot, real seconds at its start and end, simulated motion or not, its length on film)
        segs = []
        for a, b in zip(film, film[1:] + [None]):
            ta = a[3] - t0
            tb = (b[3] - t0) if b else t_end
            if b is None:
                segs.append((a, ta, tb, False, max(tb - ta, 0) + 3.0))
            elif tb - ta > 0.05:
                segs.append((a, ta, tb, False, tb - ta))     # the world waits while the models think: real time
            else:
                segs.append((a, ta, tb, True, 0.05))         # one snapshot every 50 simulated ms
        lead = [(film[0], -1.5, 0.0, False, 1.5)]             # the scene before the request
        last_img = None
        motion_total = sum(s[4] for s in segs if s[3])
        for shot, ta, tb, moving, length in lead + segs:
            env.d.qpos[:], env.d.mocap_pos[:] = shot[0], shot[1]
            mujoco.mj_forward(env.m, env.d)
            big.update_scene(env.d, cam)
            side = Image.fromarray(big.render())
            topv = Image.fromarray(env._render('top')).resize((TV, TV), Image.LANCZOS)
            frames_here = max(1, round(length * FPS))
            for q in range(frames_here):
                t = ta + (tb - ta) * q / frames_here if moving else ta + q / FPS    # real seconds since the request
                canvas = Image.new('RGB', (W, H), '#0f1115')
                canvas.paste(side, (10, top))
                canvas.paste(topv, (10 + SW + 10, top + 30))
                d = ImageDraw.Draw(canvas)
                d.text((10 + SW + 10, top + 6), "the models' camera, straight down", font=f_small, fill='#9aa3b2')
                d.text((10 + SW + 10, top + 30 + TV + 8), 'they get one 512x512 picture per look', font=f_small, fill='#7b8494')
                d.text((10 + SW + 10, top + 30 + TV + 30), 'and answer with drag X1 Y1 X2 Y2', font=f_small, fill='#7b8494')
                d.text((20, 12), f'robot, task {n_shot} of {len(shots)}: {label}', font=f_small, fill='#9aa3b2')
                if t >= 0:
                    d.text((20, 36), f'"{task}"', font=f_req, fill='white')
                    shown = min(t, t_end)
                    done = t >= t_end
                    d.text((W - 20, 10), f'{shown:5.2f} s', font=f_clock, fill='#7ee08a' if done else '#ffd75e', anchor='ra')
                    d.text((W - 20, 60), 'real time since the request' if not done else 'finished (real time)', font=f_small, fill='#9aa3b2', anchor='ra')
                    if moving:
                        d.rounded_rectangle((20, top + 14, 470, top + 48), 8, fill='#0f1115')
                        d.text((32, top + 20), 'arm moving: shown at simulated speed', font=f_status, fill='#ffd75e')
                    y0 = top + SH
                    ran = '   '.join(f'{e["t_start"]:.2f}s {e["cmd"]}' for e in acts if e['t_start'] <= t) or '(no command yet)'
                    d.text((20, y0 + 12), 'ran:', font=f_cmd, fill='#9aa3b2')
                    d.text((72, y0 + 12), fit(d, ran, f_cmd, W - 92), font=f_cmd, fill='#e8ecf2')
                    if done:
                        st, colour = (f'{"done" if end["success"] else "NOT done"}: {end["actions"]} drags, first after {end["first_action_s"]:.2f} s, '
                                      f'all in {t_end:.2f} s real time; the arm moves took {motion_total:.1f} s simulated'), '#7ee08a'
                    elif moving:
                        st, colour = 'the arm carries out each drag the moment its line arrives', '#8fc7ff'
                    else:
                        st, colour = (status_at(evs, t, t_end) or '').replace('the page', 'the top view'), '#8fc7ff'
                    d.text((20, y0 + 44), fit(d, st, f_status, W - 40), font=f_status, fill=colour)
                else:
                    d.text((20, 36), 'waiting for a request', font=f_req, fill='#5d6675')
                d.text((20, H - 28), f'Real run of nano.py, {MODEL} for both roles via OpenRouter. Clock and pauses: real time. '
                                     'Arm motion: simulated speed (the simulator waits while the models think).', font=f_foot, fill='#7b8494')
                enc.add(canvas)
        big.close()
    enc.close(colours=160)


# ------------------------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('what', choices=['desktop', 'speed', 'robot', 'render'])
    ap.add_argument('folder', nargs='?', help='render: a take folder (runs/film-...)')
    ap.add_argument('--region', default=REGION)
    ap.add_argument('--force', action='store_true', help='render a take even if a task failed')
    ap.add_argument('--out', default=ASSETS)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    tour_foot = ('Real time, one continuous take, no cuts. Real Safari on macOS; the real pointer, drawn where it was '
                 f'(screen grabs carry none). {MODEL} decides and reviews, via OpenRouter.')
    if a.what in ('desktop', 'speed'):
        plan, name = (TOUR, 'desktop') if a.what == 'desktop' else (SPEED, 'speed')
        folder = take(plan, name, a.region, () if a.what == 'desktop' else ('--instruct', 'none'))
        a.folder = folder
        if not all(t['ok'] for t in json.load(open(os.path.join(folder, 'take.json')))['tasks']) and not a.force:
            raise SystemExit(1)
        a.what = 'render'
    if a.what == 'render':
        take_ = json.load(open(os.path.join(a.folder, 'take.json')))
        speed = '--instruct' in take_['args']
        name = 'speed' if speed else 'desktop'
        foot = tour_foot if not speed else tour_foot.replace('decides and reviews', 'alone (--instruct none)')
        render_desktop(a.folder, os.path.join(a.out, name), 'NanoSkydive on a real Mac: the Safari window below is all the models see', foot, a.force)
    if a.what == 'robot':
        shots = []
        for task, seed, lead in [('sort the blocks: put every block on the pad of its own colour', 3, 'decide'),
                                 ('stack the green block on the blue block and the red block on the green block', 1, 'instruct')]:
            for attempt in range(3):                         # a failed attempt is reported, not filmed
                env, evs, summary, t0 = robot_take(task, seed, lead)
                print(f'{task!r} seed {seed} attempt {attempt + 1}:', json.dumps(summary))
                if summary['success']:
                    break
            else:
                raise SystemExit(f'{task!r} failed three times: nothing rendered')
            label = f'MuJoCo tabletop, seed {seed}, --lead {lead}' + (' (the instruction model plans first)' if lead == 'instruct' else ' (the default)')
            shots.append((task, label, env, evs, summary, t0))
        render_robot(shots, os.path.join(a.out, 'robot'))


if __name__ == '__main__':
    main()

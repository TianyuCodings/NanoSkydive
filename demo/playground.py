"""playground: demo/playground.html in a headless Chrome, driven by NanoSkydive's own commands.

No window, no real mouse, no permissions, no network: Chrome runs headless with a profile of its own and takes
real input events (the same hit-testing as a real click) over its DevTools pipe. So this is the safe place to try
prompts and models on a real user interface. It knows the ground truth, because the page keeps its state as JSON
in its title, and with a goal it can tell nano.py when the task is done, which the real desktop never can:

    uv run nano.py --env playground --set scene=aim/one "click the targets in order"
    uv run nano.py --env playground --set scene=settings --set 'goal={"dark": true}' "turn on dark mode"

Options, each with --set:
    scene     which scene to open: home, settings, settings/appearance, aim, aim/one, form, todo, calc
    query     the page's own options, e.g. n=20&seed=3 (without a seed there, nano.py's --seed picks the aim layout)
    goal      JSON; the task is done when the page's title holds every one of these values
    keep=1    do not reload the page between tasks, so that one session can go from task to task like a film
    record    a folder; one picture after every action, named by the milliseconds since this environment started
"""
import base64, json, os, pathlib, select, shutil, subprocess, sys, tempfile, time

PAGE = pathlib.Path(__file__).resolve().with_name('playground.html')
BROWSERS = ('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '/Applications/Chromium.app/Contents/MacOS/Chromium',
            'google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser')
# Chrome wants its pipe on file descriptors 3 and 4 exactly: a throwaway python puts them there, then becomes Chrome.
MOVE = ('import os, sys; r, w = os.dup(int(sys.argv[1])), os.dup(int(sys.argv[2])); os.dup2(r, 3); os.dup2(w, 4); '
        'os.set_inheritable(3, True); os.set_inheritable(4, True); os.execv(sys.argv[3], sys.argv[3:])')
KEYS = {'enter': ('Enter', 13, '\r'), 'tab': ('Tab', 9, ''), 'esc': ('Escape', 27, ''), 'backspace': ('Backspace', 8, ''),
        'delete': ('Delete', 46, ''), 'space': (' ', 32, ' '), 'up': ('ArrowUp', 38, ''), 'down': ('ArrowDown', 40, ''),
        'left': ('ArrowLeft', 37, ''), 'right': ('ArrowRight', 39, ''), 'home': ('Home', 36, ''), 'end': ('End', 35, ''),
        'pageup': ('PageUp', 33, ''), 'pagedown': ('PageDown', 34, '')}          # name: (key, virtual key code, text it types)
MODS = {'alt': 1, 'ctrl': 2, 'cmd': 4, 'shift': 8}


class Chrome:
    """A headless Chrome on its DevTools pipe: JSON messages, each ending in a zero byte."""

    def __init__(self, width, height):
        binary = next(filter(None, map(shutil.which, BROWSERS)), None)
        if not binary:
            raise SystemExit('playground: needs Google Chrome or Chromium and found neither (on macOS it looks in /Applications, '
                             'elsewhere for google-chrome or chromium on the PATH)')
        self.profile = tempfile.mkdtemp(prefix='nanoskydive-chrome-')    # never the profile of the user's own browser
        (down, self.w), (self.r, up) = os.pipe(), os.pipe()
        # Off the network (the third line): left alone, Chrome wakes the user's Google updater and, from a fresh profile,
        # fetches models, updates and a new-tab page. The page is a local file, so no host name needs to resolve.
        flags = ['--headless=new', '--remote-debugging-pipe', f'--user-data-dir={self.profile}', f'--window-size={width},{height}',
                 '--no-first-run', '--hide-scrollbars',
                 '--disable-updater-scheduler', '--host-resolver-rules=MAP * ~NOTFOUND'] + (['--no-sandbox'] if os.geteuid() == 0 else [])
        self.proc = subprocess.Popen([sys.executable, '-c', MOVE, str(down), str(up), binary, *flags], pass_fds=(down, up),
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        os.close(down), os.close(up)
        self.buf, self.n, self.session = b'', 0, None
        target = self.call('Target.createTarget', url='about:blank')['targetId']
        self.session = self.call('Target.attachToTarget', targetId=target, flatten=True)['sessionId']
        self.call('Emulation.setDeviceMetricsOverride', width=width, height=height, deviceScaleFactor=1, mobile=False)

    def call(self, method, **params):
        self.n += 1
        message = {'id': self.n, 'method': method, 'params': params, **({'sessionId': self.session} if self.session else {})}
        os.write(self.w, json.dumps(message).encode() + b'\0')
        while True:                                                   # the reply carries our id; events in between are skipped
            while b'\0' not in self.buf:
                if not select.select([self.r], [], [], 30)[0]:
                    raise RuntimeError(f'Chrome did not answer {method}')
                chunk = os.read(self.r, 1 << 16)
                if not chunk:
                    raise RuntimeError('Chrome went away')
                self.buf += chunk
            raw, _, self.buf = self.buf.partition(b'\0')
            reply = json.loads(raw)
            if reply.get('id') == self.n:
                if 'error' in reply:
                    raise RuntimeError(f"{method}: {reply['error'].get('message')}")
                return reply['result']

    def js(self, expression):
        return self.call('Runtime.evaluate', expression=expression, returnByValue=True)['result'].get('value')

    def close(self):
        if self.w is None:
            return                                                    # closed already
        self.session = None                                           # Browser.close belongs to the browser, not to the page
        try:
            self.call('Browser.close')
            self.proc.wait(5)
        except Exception:                                             # it had gone, or would not go
            self.proc.kill()
            self.proc.wait()
        os.close(self.r), os.close(self.w)
        self.w = None
        shutil.rmtree(self.profile, ignore_errors=True)


class Playground:
    world = 'a web page in a browser window'
    help = 'To submit or confirm, write press enter; type never presses enter. The page is a demo: every control on it is safe to use.'

    def __init__(self, cfg=None, scene='home', query='', goal=None, record=None, width=1280, height=800):
        opt = lambda name, default: getattr(cfg, name, default)
        self.size, self.dry = (opt('width', width), opt('height', height)), False
        self.scene, self.query, self.record, goal = opt('scene', scene), opt('query', query), opt('record', record), opt('goal', goal)
        self.goal, self.keep, self.seed = json.loads(goal) if isinstance(goal, str) else goal, opt('keep', 0), opt('seed', 1)
        self.chrome, self.t0 = Chrome(*self.size), time.perf_counter()
        self.load()

    def reset(self, task=None):
        if not (self.fresh or self.keep):                             # an untouched page needs no reload: a task starts at once
            self.load()

    def load(self):
        url = PAGE.as_uri() + f'?{self.query}&seed={self.seed}#{self.scene}'   # the page reads the first seed: the query's wins
        # By way of a blank page: a change of hash alone would not reload. The page is ready when it has a title.
        for address, ready in (('about:blank', 'location.href == "about:blank"'), (url, 'document.title[0] == "{"')):
            self.chrome.call('Page.navigate', url=address)
            for _ in range(250):
                if self.chrome.js(ready):
                    break
                time.sleep(0.02)
            else:
                raise RuntimeError(f'{address} did not load')
        self.fresh = True
        self.snap()

    def state(self):
        """What the page says about itself: the JSON it keeps in its title."""
        for _ in range(100):                                          # while it reloads (its Reset button) there is none
            try:
                return json.loads(self.chrome.js('document.title'))
            except (ValueError, TypeError, RuntimeError):
                time.sleep(0.02)
        raise RuntimeError(f'{PAGE.name} has lost its title')

    def observe(self):
        return base64.b64decode(self.chrome.call('Page.captureScreenshot', format='jpeg', quality=80)['data'])

    def snap(self):
        if self.record:
            os.makedirs(self.record, exist_ok=True)
            with open(os.path.join(self.record, f'{round((time.perf_counter() - self.t0) * 1000):07d}.jpg'), 'wb') as f:
                f.write(self.observe())

    def mouse(self, kind, x, y, **more):
        self.chrome.call('Input.dispatchMouseEvent', type=kind, x=x, y=y, **more)

    def key(self, key, code=0, text='', mods=0):
        self.chrome.call('Input.dispatchKeyEvent', type='keyDown', key=key, windowsVirtualKeyCode=code, text=text, modifiers=mods)
        self.chrome.call('Input.dispatchKeyEvent', type='keyUp', key=key, windowsVirtualKeyCode=code, modifiers=mods)

    def act(self, verb, args):
        self.fresh = False
        if verb in ('click', 'double', 'right', 'move', 'point', 'drag', 'scroll'):
            x, y = args[:2]
            self.mouse('mouseMoved', x, y)                            # the pointer arrives first, as on a real desktop
        if verb in ('click', 'double', 'right'):
            button = 'right' if verb == 'right' else 'left'
            for count in (1, 2) if verb == 'double' else (1,):
                self.mouse('mousePressed', x, y, button=button, clickCount=count)
                self.mouse('mouseReleased', x, y, button=button, clickCount=count)
        elif verb == 'drag':
            x1, y1 = args[2:4]
            self.mouse('mousePressed', x, y, button='left', clickCount=1)
            for i in range(1, 9):                                     # glide: a slider follows the moves, not the release
                self.mouse('mouseMoved', x + (x1 - x) * i / 8, y + (y1 - y) * i / 8, button='left', buttons=1)
            self.mouse('mouseReleased', x1, y1, button='left', clickCount=1)
        elif verb == 'scroll':
            self.mouse('mouseWheel', x, y, deltaX=0, deltaY=50 * args[2])    # one unit is about one wheel notch, as on the desktop
            time.sleep(0.05)                                          # a wheel scrolls one frame later
        elif verb == 'type':
            if '\n' in args[0]:                                       # the desktop refuses this too, in the same words
                return 'error: refused to type that (write press enter instead of a newline)'
            for ch in args[0]:
                self.key(ch, 0, ch)
        elif verb == 'press':
            mods = sum(MODS.get(k, 0) for k in args)
            for k in args:
                if k not in MODS:
                    name, code, text = KEYS.get(k, (k if len(k) == 1 else k.upper(), 0, k if len(k) == 1 else ''))
                    self.key(name, code, '' if mods & 7 else text.upper() if mods else text, mods)
        elif verb not in ('move', 'point'):
            return f'error: {verb} does nothing here'
        self.snap()
        return 'ok'                                                   # like the desktop, it does not say what the click did

    def done(self):
        state = self.state()
        if self.goal is None:                                         # only the aim scene knows by itself when it is over
            return state.get('done') if self.scene.startswith('aim') else None
        return all(state.get(k) == v for k, v in self.goal.items())

    def close(self):
        self.chrome.close()


if __name__ == '__main__':                                            # self-test: open a scene, look once, click once
    env = Playground(scene=sys.argv[1] if len(sys.argv) > 1 else 'aim')
    try:
        t = time.perf_counter()
        frame = env.observe()
        look = (time.perf_counter() - t) * 1e3
        t = time.perf_counter()
        env.act('click', [env.size[0] // 2, env.size[1] // 2])
        print(f'{env.size[0]}x{env.size[1]} view, {len(frame) // 1024} KB JPEG in {look:.0f} ms, a click in {(time.perf_counter() - t) * 1e3:.0f} ms')
        print(json.dumps(env.state()))
    finally:
        env.close()

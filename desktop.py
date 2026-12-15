"""desktop: the real screen, mouse and keyboard, on macOS and on Linux (X11).

Eyes are mss (a screen grab in about 20 ms); hands are pynput on macOS and xdotool on Linux, the input path every X11 app
accepts. Nothing is posted without --live (the screen is still sent to the models). Staying in charge, in guard() and act():
your mouse moving, or the pointer in a corner of any screen, stops a run; --app NAME (macOS) acts only on that app and,
without --region X,Y,W,H, shows the models only its front window; a known macOS permission, password or Touch ID prompt
is never clicked or typed into; two deny lists are a tripwire. On Linux the fence is a private display (./run_x.sh).
"""
import atexit, ctypes.util, io, math, os, re, shutil, subprocess, sys, time

import mss
from PIL import Image

MAC = sys.platform == 'darwin'
# A tripwire, not a sandbox: text not to type and shortcuts not to press. --set yolo=1 lifts both, never the system-dialog rule.
DENY_TEXT = re.compile(r'\b(sudo|doas|pkexec)\b|\brm\s(.*\s)?-(\w*[rf]|-recursive|-force)|\bfind\b.*\s-delete\b|\bmkfs|\bdd\s.*\b[io]f=|:\(\)\s*\{'
                       r'|(curl|wget)\b.*\|\s*(sudo\s+)?\w*(sh|python[\d.]*|perl|ruby|node)\b|[<$]\(\s*(curl|wget)\b|>\s*/dev/(sd|disk|rdisk|nvme)', re.I)
DENY_KEYS = [{'cmd', 'q'}, {'cmd', 'delete'}, {'cmd', 'backspace'}, {'cmd', 'alt', 'esc'}, {'ctrl', 'alt', 'delete'}, {'ctrl', 'alt', 'backspace'}]
DENY_KEYS += [] if MAC else [{'ctrl', 'q'}, {'alt', 'f4'}]           # quit and close, where shortcuts use ctrl
# What shows macOS permission, password and Touch ID prompts, and keeps passwords: by bundle id, as names are translated.
SYSTEM_UI = {'SecurityAgent', 'coreautha', *('com.apple.' + n for n in (
    'SecurityAgent LocalAuthentication.UIAgent tcc.AuthorizationPromptService UserNotificationCenter coreservices.uiagent loginwindow '
    'systempreferences accessibility.universalAccessAuthWarn authkit.AuthKitHeadlessUIHelper NetAuthAgent wifi.WiFiAgent Passwords '
    'keychainaccess installer').split())}
POINTER, CLICKS = ('click', 'double', 'right', 'move', 'point', 'scroll', 'drag'), ('click', 'double', 'right', 'drag')
KEYBOARD = {}                                                # macOS: the user's input source, and the Latin layout picked instead
atexit.register(lambda: KEYBOARD and latin_keyboard(False))  # given back even when close() is never reached


def latin_keyboard(on):
    """macOS, at each live task: select a Latin layout, keeping the user's input source; on=False: give it back unless the user has
    picked another since. An input method (Pinyin, Kana) swallows typed letters, and Enter only commits them to the field."""
    tis = ctypes.CDLL(ctypes.util.find_library('Carbon'))   # a source is always the same object, so CFEqual compares them
    tis.TISCopyCurrentKeyboardInputSource.restype = tis.TISCopyCurrentASCIICapableKeyboardLayoutInputSource.restype = ctypes.c_void_p
    tis.TISSelectInputSource.argtypes, tis.CFEqual.argtypes = [ctypes.c_void_p], [ctypes.c_void_p] * 2
    now = tis.TISCopyCurrentKeyboardInputSource()
    if on and now and not tis.CFEqual(now, latin := tis.TISCopyCurrentASCIICapableKeyboardLayoutInputSource()):
        KEYBOARD.update(user=now, ours=latin)                # we only ever select `latin`, so what is on now is the user's
        tis.TISSelectInputSource(latin)
    elif not on and KEYBOARD:
        if now and tis.CFEqual(now, KEYBOARD['ours']):       # still the layout we picked: the user's own again
            tis.TISSelectInputSource(KEYBOARD['user'])
        KEYBOARD.clear()


def owner(w):                                                # (name, bundle id, pid): the id is the same in every language
    from AppKit import NSRunningApplication
    pid, name = int(w.get('kCGWindowOwnerPID', 0)), str(w.get('kCGWindowOwnerName', ''))
    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    return name, str(app and app.bundleIdentifier() or name), pid


class MacHands:
    """pynput: real pointer and key events; text goes in as Unicode characters (tried live with ASCII text only)."""

    def __init__(self):
        from pynput import keyboard, mouse
        self.m, self.k, self.B, K = mouse.Controller(), keyboard.Controller(), mouse.Button, keyboard.Key
        self.names = {n: getattr(K, n.replace('page', 'page_')) for n in ('cmd ctrl alt shift enter esc tab space backspace delete up down '
                      'left right home end pageup pagedown f1 f2 f3 f4 f5 f6 f7 f8 f9 f10 f11 f12').split()}   # pynput: page_up

    def where(self):
        return self.m.position

    def move(self, x, y):
        self.m.position = (x, y)

    def click(self, right=False, count=1):
        self.m.click(self.B.right if right else self.B.left, count)

    def hold(self, down):
        (self.m.press if down else self.m.release)(self.B.left)

    def scroll(self, notches):                               # pynput counts up as positive, 10 pixels a unit
        self.m.scroll(0, -5 * notches)

    def type(self, text):
        self.k.type(text)

    def keys(self, names):
        keys = [self.names.get(n, n) for n in names]
        try:
            for key in keys:
                self.k.press(key)
        finally:                                             # never leave a modifier held down
            for key in reversed(keys):
                self.k.release(key)


class XHands:
    """xdotool: pynput would type through XSendEvent, which xterm and others ignore, and needs a compiler to install."""
    names = {'enter': 'Return', 'esc': 'Escape', 'backspace': 'BackSpace', 'delete': 'Delete', 'tab': 'Tab', 'cmd': 'super',
             'up': 'Up', 'down': 'Down', 'left': 'Left', 'right': 'Right', 'home': 'Home', 'end': 'End',
             'pageup': 'Prior', 'pagedown': 'Next', **{f'f{i}': f'F{i}' for i in range(1, 13)}}

    def run(self, *args):
        done = subprocess.run(['xdotool', *map(str, args)], capture_output=True, text=True)
        if done.returncode:                                  # Desktop.act turns this into "error: ...": a failed injection is no "ok"
            raise RuntimeError(f'xdotool {args[0]} failed: {done.stderr.strip()[:200] or done.returncode}')
        return done.stdout

    def where(self):
        x, y = re.findall(r'[xy]:(-?\d+)', self.run('getmouselocation'))[:2]
        return int(x), int(y)

    def move(self, x, y):                                    # no --sync: Ubuntu's xdotool waits 15 s when the pointer is already there
        self.run('mousemove', round(x), round(y))

    def click(self, right=False, count=1):
        self.run('click', '--repeat', count, '--delay', 10, 3 if right else 1)

    def hold(self, down):
        self.run('mousedown' if down else 'mouseup', 1)

    def scroll(self, notches):                               # wheel buttons: 5 is down, 4 is up
        if notches:
            self.run('click', '--repeat', abs(notches), '--delay', 10, 5 if notches > 0 else 4)

    def type(self, text):
        self.run('type', '--delay', 12, '--', text)          # "--": text may start with a dash

    def keys(self, names):                                   # "-" is no key name to xdotool (it would skip it, exit 0); U2D is
        self.run('key', '--', '+'.join(self.names.get(n) or (n if n.isascii() and n.isalnum() else f'U{ord(n):X}') for n in names))


class Desktop:
    world = 'a computer'

    def __init__(self, cfg):
        self.dry, self.app, self.yolo = not cfg.live, getattr(cfg, 'app', None), getattr(cfg, 'yolo', 0)
        if not MAC and (not os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')):
            raise SystemExit('desktop: needs an X11 display, and a Wayland session cannot be captured. Run inside ./run_x.sh')
        if not MAC and not shutil.which('xdotool'):
            raise SystemExit('desktop: xdotool is missing: sudo apt-get install -y xdotool (./run_x.sh --check lists everything)')
        if not MAC and self.app:
            raise SystemExit('desktop: --app is macOS only; nothing on Linux would enforce it. The private display of ./run_x.sh is the fence')
        if MAC:                                              # ask macOS up front: a missing permission fails silently
            cg = ctypes.CDLL(ctypes.util.find_library('CoreGraphics'))
            for fn, what in (('CGPreflightScreenCaptureAccess', 'Screen Recording'), ('CGPreflightPostEventAccess', 'Accessibility')):
                getattr(cg, fn).restype = ctypes.c_bool
                if not getattr(cg, fn)() and (what == 'Screen Recording' or cfg.live):
                    raise SystemExit(f'desktop: allow {what} for your terminal app in System Settings > Privacy & Security, then restart it')
        self.sct = mss.MSS()
        self.screens = self.sct.monitors[1:]                 # every display: left, top, width, height in points
        self.screen = self.box = self.screens[0]             # the main display is what the agent sees, unless --region or --app say less
        if getattr(cfg, 'region', None):
            self.box = dict(zip(('left', 'top', 'width', 'height'), map(int, cfg.region.split(','))))
        self.follow = MAC and self.app and not getattr(cfg, 'region', None)   # --app alone: the box follows its window (observe)
        self.hands = MacHands() if MAC else XHands()
        self.max_side, self.size, self.acted, self.left_at, self.changed, self.typed = cfg.max_side, (0, 0), False, None, 0.0, ''
        mod, own = 'cmd' if MAC else 'ctrl', os.environ.get('NANOSKYDIVE_X')   # NANOSKYDIVE_X: run_x.sh made this display, nobody else uses it
        self.help = (f"This is {'macOS' if MAC else 'Linux'}: shortcuts use {mod} ({mod}+c, {mod}+v, {mod}+a"
                     + (', cmd+space opens Spotlight to launch an app' if MAC else '') + '). '
                     + 'To submit or confirm, write press enter; type never presses enter. '
                     + (f'Work only inside {self.app}, which is in front.' if self.app else
                        'An empty desktop has a menu on right-click of its background; "Terminal emulator" in it opens a terminal.' if own else
                        'The terminal that started you may be in front: bring the app you need to the front before typing.'))
        if not self.dry and not self.app and not own:
            print('live in 3 seconds. Move the mouse to stop it.')
            time.sleep(3)

    def reset(self, task=None):
        if self.dry:
            return
        if self.app and MAC:
            subprocess.run(['open', '-a', self.app], check=False)
            for _ in range(30):                              # a cold start takes a moment
                if self.front()[0].casefold() == self.app.casefold() and (not self.follow or self.window()):
                    break
                time.sleep(0.1)
        if MAC:
            latin_keyboard(True)                             # at every task, after the app is in front: the user may have switched back
        self.left_at = self.hands.where()                    # from the start: a task that begins with keys is stopped by the mouse too

    def front(self):
        """macOS: (name, bundle id, pid) of the app the keys go to. Not frontmostApplication(): it repeats its first answer until a
        run loop turns, and ours never does; activeApplication() asks afresh."""
        from AppKit import NSWorkspace
        a = NSWorkspace.sharedWorkspace().activeApplication() or {}
        return str(a.get('NSApplicationName')), str(a.get('NSApplicationBundleIdentifier')), int(a.get('NSApplicationProcessIdentifier') or 0)

    def windows(self):
        """macOS: the windows on the screens, front to back: their bounds and owners, no pixels."""
        import Quartz
        return Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements, 0) or []

    def owner_at(self, x, y):
        """macOS: who takes a click at a screen point: the first normal window there, unless a system dialog floats above it."""
        from AppKit import NSScreen
        h = NSScreen.screens()[0].frame().size.height        # the menu-bar screen (not mainScreen(), the one with the focus): Cocoa's y=0
        if not any(v.origin.x <= x < v.origin.x + v.size.width and h - v.origin.y - v.size.height <= y < h - v.origin.y
                   for v in (s.visibleFrame() for s in NSScreen.screens())):
            return 'the Dock or the menu bar', '', 0         # they float above every window
        for w in self.windows():                             # front to back; a window behind the one hit does not count
            b = w['kCGWindowBounds']
            if w['kCGWindowLayer'] >= 0 and b['X'] <= x < b['X'] + b['Width'] and b['Y'] <= y < b['Y'] + b['Height']:
                who = owner(w)
                if w['kCGWindowLayer'] == 0 or who[1] in SYSTEM_UI:
                    return who
        return 'the desktop', '', 0

    def window(self):
        """--app without --region: the box around the app's front window and its windows that overlap it (a popover, a sheet)."""
        mine = [(b['X'], b['Y'], b['X'] + b['Width'], b['Y'] + b['Height']) for w in self.windows() for b in [w['kCGWindowBounds']]
                if w['kCGWindowLayer'] == 0 and min(b['Width'], b['Height']) > 40              # not a helper speck
                and str(w.get('kCGWindowOwnerName')).casefold() == self.app.casefold()]
        if not mine:
            return None
        near = [r for r in mine if r[0] < mine[0][2] and mine[0][0] < r[2] and r[1] < mine[0][3] and mine[0][1] < r[3]]
        x0, y0 = min(r[0] for r in near), min(r[1] for r in near)
        return dict(left=round(x0), top=round(y0), width=round(max(r[2] for r in near) - x0), height=round(max(r[3] for r in near) - y0))

    def grab(self):
        shot = self.sct.grab(self.box)
        return Image.frombytes('RGB', shot.size, shot.bgra, 'raw', 'BGRX')

    def observe(self):
        self.box = self.window() if self.follow else self.box   # --app alone: read again at every look; only that window is sent
        if not self.box:
            raise InterruptedError(f'{self.app} shows no window to look at')
        img, last, deadline = self.grab(), None, time.perf_counter() + 0.6 * self.acted
        while time.perf_counter() < deadline and (thumb := img.resize((64, 40)).tobytes()) != last:   # after an action, wait
            last = thumb                                     # until the screen stops changing
            time.sleep(0.04)
            img = self.grab()
        self.acted = False
        w, h = img.size
        side = min(max(max(w, h), 768), self.max_side)       # shrink a big screen, enlarge a small region: models read tiny images badly
        if side != max(w, h):                                # one known size: the models answer in pixels of this image
            w, h = (side, round(h * side / w)) if w >= h else (round(w * side / h), side)
            img = img.resize((w, h), Image.BILINEAR)
        self.size = (w, h)
        buf = io.BytesIO()
        img.save(buf, 'JPEG', quality=70)
        return buf.getvalue()

    def to_screen(self, x, y):
        """A pixel of the image the model saw -> a point on the screen (the centre of that pixel)."""
        return (self.box['left'] + (x + 0.5) * self.box['width'] / self.size[0],
                self.box['top'] + (y + 0.5) * self.box['height'] / self.size[1])

    def guard(self):
        """The kill switch, checked before every action: a corner of any screen, or any mouse movement by the user, stops the run."""
        x, y = self.hands.where()
        if any(abs(x - cx) <= 3 and abs(y - cy) <= 3 for s in self.screens
               for cx in (s['left'], s['left'] + s['width'] - 1) for cy in (s['top'], s['top'] + s['height'] - 1)):
            raise InterruptedError('the pointer is in a screen corner')
        if self.left_at and abs(x - self.left_at[0]) + abs(y - self.left_at[1]) > 6:
            raise InterruptedError('you moved the mouse')

    def act(self, verb, args):
        if self.dry:
            return 'ok (dry run)'
        pointer = verb in POINTER
        spots = [self.to_screen(*args[i:i + 2]) for i in range(0, 4 if verb == 'drag' else 2, 2)] if pointer else []
        floating = [owner(w) for w in self.windows() if w['kCGWindowLayer'] > 0] if MAC and not pointer else []
        who = (({self.owner_at(*spot) for spot in spots} if pointer else         # keys: the app in front, and any prompt floating anywhere
                {self.front()} | {o for o in floating if o[1] in SYSTEM_UI}) if MAC else set())   # only macOS can tell whose window is where
        names = sorted({name for name, _, _ in who})
        if {ident for _, ident, _ in who} & SYSTEM_UI:      # permission and password prompts are the user's to answer, yolo or not
            return 'error: a system dialog is there; only the user may answer it'
        if self.app and [n.casefold() for n in names] != [self.app.casefold()]:   # "--app safari" is Safari
            return f'error: that would act on {", ".join(names)}, not {self.app}'
        control = verb == 'type' and re.search(r'[\x00-\x08\x0a-\x1f\x7f]', args[0])   # the hands would turn \n or \r into Enter
        if control or verb == 'type' and not self.yolo and DENY_TEXT.search(self.typed + args[0]):   # also a command typed in pieces
            return 'error: refused to type that' + (' (write press enter instead of a newline)' if control else '')
        if verb == 'press' and not self.yolo and any(combo <= set(args) for combo in DENY_KEYS):
            return 'error: refused to press that'
        if verb == 'press' and self.app and {'tab', 'space'} & set(args) and 'cmd' in args:
            return f'error: stay inside {self.app}'           # no app switcher, no Spotlight
        if MAC and verb in CLICKS and (back := {pid for _, _, pid in who if pid} - {self.front()[2]}):
            from AppKit import NSRunningApplication          # a first click on an app in the back only brings it forward: do that first
            for pid in back:
                (app := NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)) and app.activateWithOptions_(0)
            time.sleep(0.2)
        if verb in ('type', 'press'):                        # keys right after a click or an enter: give the app time to
            time.sleep(max(0.0, self.changed + 0.2 - time.perf_counter()))   # open the field or row they are meant for
        h = self.hands
        try:
            self.guard()                                     # after any wait: the user's hand wins
            if pointer:
                self.left_at = spots[-1]                     # where WE put the pointer (reading it back can lag behind)
                h.move(*spots[0])
                time.sleep(0.02)                             # let the app see the pointer arrive before the button
            if verb in ('click', 'double', 'right'):
                h.click(right=verb == 'right', count=2 if verb == 'double' else 1)
            elif verb == 'point':                            # "circle the button": show where, without clicking
                (cx, cy) = spots[0]
                for i in range(41):
                    h.move(cx + 18 * math.cos(i * math.pi / 10), cy + 18 * math.sin(i * math.pi / 10))
                    time.sleep(0.015)
                h.move(cx, cy)
            elif verb == 'scroll':
                h.scroll(args[2])                            # DY > 0 scrolls down, one unit is about one wheel notch
            elif verb == 'drag':
                (x0, y0), (x1, y1) = spots
                h.hold(True)
                try:
                    for i in range(1, 13):                   # glide: apps ignore a drag that teleports
                        h.move(x0 + (x1 - x0) * i / 12, y0 + (y1 - y0) * i / 12)
                        time.sleep(0.02)
                finally:
                    h.hold(False)
            elif verb == 'type':
                h.type(args[0])
            elif verb == 'press':
                h.keys(args)
        except RuntimeError as error:                        # xdotool said no: the action did not happen
            return f'error: {error}'
        if verb in CLICKS or (verb == 'press' and 'enter' in args):
            self.changed = time.perf_counter()
        self.typed = (self.typed + args[0])[-200:] if verb == 'type' else ''
        self.acted = True
        return 'ok'

    def done(self):
        return None                                          # a real desktop does not know when the task is done

    def close(self):
        if KEYBOARD:
            latin_keyboard(False)                            # the user's own input method again
        self.sct.close()


if __name__ == '__main__':                                   # self-test: one capture, no input (research/linux.md uses it)
    import types
    d, t = Desktop(types.SimpleNamespace(live=False, max_side=1280)), time.perf_counter()
    kb = len(d.observe()) // 1024
    print(f"{sys.platform}: screen {d.screen['width']}x{d.screen['height']} -> image {d.size[0]}x{d.size[1]}, {kb} KB JPEG in "
          f'{(time.perf_counter() - t) * 1e3:.0f} ms; pointer at {tuple(round(v) for v in d.hands.where())}; front app: {d.front()[0] if MAC else None}')

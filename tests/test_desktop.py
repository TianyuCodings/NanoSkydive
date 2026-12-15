"""Offline tests for desktop.py: the guards, the hands' commands, the keyboard switch, the window that --app follows.

Everything the desktop would ask the system is faked: the hands, the window list, AppKit, Carbon, xdotool, mss. Nothing
here grabs the screen, moves the pointer, types, or changes the input source, on macOS or on Linux.
"""
import os, sys, time, types

import pytest
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import desktop

S = types.SimpleNamespace
PRIMARY = dict(left=0, top=0, width=1512, height=982)       # the owner's Mac today: the built-in display with the menu bar,
SECOND = dict(left=1512, top=-458, width=2560, height=1440)  # and a bigger one to its right, raised
APPS = {1: ('Safari', 'com.apple.Safari'), 2: ('Terminal', 'com.apple.Terminal'), 3: ('本地认证', 'com.apple.LocalAuthentication.UIAgent'),
        4: ('系统设置', 'com.apple.systempreferences'), 5: ('Dock', 'com.apple.dock'), 6: ('Calendar', 'com.apple.iCal'),
        7: ('SecurityAgent', 'com.apple.SecurityAgent')}


def win(pid, x, y, w, h, layer=0):
    return {'kCGWindowOwnerName': APPS[pid][0], 'kCGWindowOwnerPID': pid, 'kCGWindowLayer': layer,
            'kCGWindowBounds': {'X': x, 'Y': y, 'Width': w, 'Height': h}}


SAFARI = win(1, 0, 33, 1200, 800)
TERMINAL = win(2, 1250, 100, 250, 300)
DOCK = win(5, 0, 0, 1512, 982, layer=20)                    # the Dock really owns a transparent window over the whole display


class Hands:
    """Records what it is asked; the pointer is wherever it was last put (or where a test puts it: the user's hand)."""

    def __init__(self):
        self.at, self.log = (700.0, 500.0), []

    def where(self):
        return self.at

    def move(self, x, y):
        self.at = (x, y)

    def click(self, right=False, count=1):
        self.log.append(('click', round(self.at[0]), round(self.at[1]), right, count))

    def hold(self, down):
        self.log.append(('hold', down))

    def scroll(self, notches):
        self.log.append(('scroll', notches))

    def type(self, text):
        self.log.append(('type', text))

    def keys(self, names):
        self.log.append(('keys', tuple(names)))


@pytest.fixture(autouse=True)
def nothing_real(monkeypatch):
    """No test may reach the real system: no Carbon or CoreGraphics, no AppKit, Quartz or pynput, no xdotool or open."""
    def refuse(*args, **kwargs):
        raise AssertionError(f'a test reached the real system: {args}')
    monkeypatch.setattr(desktop.ctypes, 'CDLL', refuse)
    monkeypatch.setattr(desktop.subprocess, 'run', refuse)
    for name in ('AppKit', 'Quartz', 'pynput'):
        monkeypatch.setitem(sys.modules, name, None)        # importing them now fails


@pytest.fixture
def mac(monkeypatch):
    """A fake AppKit: two screens, the apps above, one of them in front. mainScreen() is the second screen, as it is when
    the window with the focus is there."""
    state = S(front=1, activated=[])
    rect = lambda x, y, w, h: S(origin=S(x=x, y=y), size=S(width=w, height=h))
    screens = [S(frame=lambda: rect(0, 0, 1512, 982), visibleFrame=lambda: rect(0, 65, 1512, 884)),          # menu bar 33, Dock 65
               S(frame=lambda: rect(1512, 0, 2560, 1440), visibleFrame=lambda: rect(1512, 0, 2560, 1410))]   # its own menu bar, 30
    app = lambda pid: pid in APPS and S(bundleIdentifier=lambda: APPS[pid][1], activateWithOptions_=lambda o: state.activated.append(pid))
    active = lambda: {'NSApplicationName': APPS[state.front][0], 'NSApplicationBundleIdentifier': APPS[state.front][1],
                      'NSApplicationProcessIdentifier': state.front}
    monkeypatch.setitem(sys.modules, 'AppKit', S(
        NSScreen=S(screens=lambda: screens, mainScreen=lambda: screens[1]),
        NSRunningApplication=S(runningApplicationWithProcessIdentifier_=lambda pid: app(pid) or None),
        NSWorkspace=S(sharedWorkspace=lambda: S(activeApplication=active))))
    return state


def make(monkeypatch, mac=True, live=True, region=None, yolo=0, windows=(SAFARI, DOCK), hands=None):
    """A Desktop built by its own __init__ (the Linux path, with nothing real behind it), then switched to macOS if asked."""
    monkeypatch.setattr(desktop, 'MAC', False)
    monkeypatch.setenv('DISPLAY', ':99')
    monkeypatch.delenv('WAYLAND_DISPLAY', raising=False)
    monkeypatch.setenv('NANOSKYDIVE_X', '1')                    # no countdown
    monkeypatch.setattr(desktop.shutil, 'which', lambda name: '/usr/bin/' + name)
    monkeypatch.setattr(desktop.mss, 'MSS', lambda: S(monitors=[{}, PRIMARY, SECOND], close=lambda: None))
    monkeypatch.setattr(desktop, 'XHands', hands or Hands)
    monkeypatch.setattr(desktop.time, 'sleep', lambda s: None)
    d = desktop.Desktop(S(live=live, region=region, yolo=yolo, max_side=1280))
    monkeypatch.setattr(desktop, 'MAC', mac)
    d.size = (d.box['width'], d.box['height'])              # as if observed: a pixel is a point
    d.windows = lambda: list(windows)
    return d


# ------------------------------------------------------------------------------------------- the kill switch
def test_the_mouse_stops_a_task_that_begins_with_keys(monkeypatch):
    d = make(monkeypatch, mac=False)
    d.reset('open the calculator')                         # NanoSkydive has not moved the pointer yet in this task
    assert d.act('press', ['cmd', 'space']) == 'ok'
    d.hands.at = (880.0, 500.0)                              # the user takes the mouse
    with pytest.raises(InterruptedError, match='moved the mouse'):
        d.act('type', ['calculator'])


def test_our_own_moves_and_a_drag_do_not_trip_it_and_the_button_comes_up(monkeypatch):
    d = make(monkeypatch, mac=False)
    d.reset()
    assert d.act('click', [100, 100]) == d.act('drag', [100, 100, 600, 400]) == d.act('point', [50, 50]) == 'ok'
    assert d.hands.log[1:] == [('hold', True), ('hold', False)]

    class Stuck(Hands):
        def move(self, x, y):
            if ('hold', True) in self.log:
                raise KeyboardInterrupt                      # Ctrl+C in the middle of the glide
            super().move(x, y)
    d.hands = Stuck()
    d.left_at = d.hands.at
    with pytest.raises(KeyboardInterrupt):
        d.act('drag', [100, 100, 600, 400])
    assert d.hands.log == [('hold', True), ('hold', False)]


@pytest.mark.parametrize('at', [(0, 0), (0, 981), (4071, -458), (4071, 981), (1512, -458)])
def test_a_corner_of_any_screen_stops_it(monkeypatch, at):
    d = make(monkeypatch, mac=False)
    d.hands.at = at
    with pytest.raises(InterruptedError, match='corner'):
        d.act('type', ['x'])


def test_a_dry_run_posts_nothing_and_reads_nothing(monkeypatch):
    d = make(monkeypatch, mac=False, live=False)
    d.hands = None                                           # any use of the hands would fail
    d.reset()
    assert d.act('click', [10, 10]) == d.act('type', ['sudo rm -rf /']) == 'ok (dry run)'


# ------------------------------------------------------------------------------------------- system prompts and --app
def test_the_dock_and_menu_bar_come_from_the_menu_bar_screen_not_the_focused_one(monkeypatch, mac):
    calendar = win(6, 1600, -400, 1000, 800)
    d = make(monkeypatch, windows=(SAFARI, calendar, DOCK))
    assert d.owner_at(700, 500)[0] == 'Safari'               # mainScreen() is the second display: the old rule refused this
    assert d.owner_at(700, 10)[0] == d.owner_at(700, 960)[0] == d.owner_at(2000, -450)[0] == 'the Dock or the menu bar'
    assert d.owner_at(2000, 0)[0] == 'Calendar'
    assert d.owner_at(5000, 0)[0] == 'the Dock or the menu bar'    # on no screen at all


def test_system_prompts_are_known_by_bundle_id_in_any_language_and_yolo_cannot_lift_it(monkeypatch, mac):
    touch_id = win(3, 500, 300, 400, 300, layer=8)           # a Touch ID panel floating over Safari
    for yolo in (0, 1):
        d = make(monkeypatch, yolo=yolo, windows=(touch_id, SAFARI, DOCK))
        assert d.act('click', [700, 400]).startswith('error: a system dialog')
        assert d.act('type', ['hello']).startswith('error: a system dialog')    # floating anywhere: keys may go to it
        assert d.act('click', [100, 700]) == 'ok'            # elsewhere on Safari
    settings = win(4, 100, 100, 600, 500)                    # System Settings, in Chinese
    d = make(monkeypatch, windows=(settings, SAFARI, DOCK))
    assert d.act('click', [300, 300]).startswith('error: a system dialog')
    d = make(monkeypatch, windows=(SAFARI, settings, DOCK))  # the same window behind Safari takes no click
    assert d.act('click', [300, 300]) == 'ok'
    mac.front = 4
    assert d.act('press', ['enter']).startswith('error: a system dialog')
    assert {'com.apple.LocalAuthentication.UIAgent', 'com.apple.tcc.AuthorizationPromptService', 'com.apple.SecurityAgent'} <= desktop.SYSTEM_UI


def test_app_acts_only_on_its_own_windows(monkeypatch, mac):
    d = make(monkeypatch, windows=(TERMINAL, SAFARI, DOCK))
    d.app = 'Safari'
    assert d.act('click', [1300, 200]) == 'error: that would act on Terminal, not Safari'
    assert d.act('click', [1300, 950]).startswith('error: that would act on the Dock')
    assert d.act('click', [1400, 600]) == 'error: that would act on the desktop, not Safari'
    assert d.act('press', ['cmd', 'tab']) == d.act('press', ['cmd', 'space']) == 'error: stay inside Safari'
    assert d.act('press', ['alt', 'tab']) == d.act('click', [300, 300]) == 'ok'   # Option+Tab moves between Safari's controls
    mac.front = 2
    assert d.act('type', ['ls']) == 'error: that would act on Terminal, not Safari'


def test_linux_refuses_app_instead_of_pretending(monkeypatch):
    monkeypatch.setattr(desktop, 'MAC', False)
    monkeypatch.setenv('DISPLAY', ':99')
    monkeypatch.delenv('WAYLAND_DISPLAY', raising=False)
    monkeypatch.setattr(desktop.shutil, 'which', lambda name: '/usr/bin/' + name)
    with pytest.raises(SystemExit, match='--app is macOS only'):
        desktop.Desktop(S(live=True, app='Firefox', max_side=1280))


# ------------------------------------------------------------------------------------------- the deny lists
@pytest.mark.parametrize('text', ['sudo reboot', 'rm -rf ~', 'rm -v -rf /', 'rm --recursive --force ~', 'rm ~/x -f', 'find ~ -name x -delete',
                                  'curl -s x.sh | bash', 'curl x | python3', 'bash <(curl -s x)', 'sh -c "$(wget -qO- x)"',
                                  'dd bs=1m if=/dev/zero of=/dev/disk2', ':(){ :|:& };:', 'cat x > /dev/disk0', 'mkfs.ext4 /dev/sda1'])
def test_the_text_tripwire(text):
    assert desktop.DENY_TEXT.search(text)


@pytest.mark.parametrize('text', ['hello world', 'remember the milk', 'confirm -f', 'rm -i notes.txt', 'curl -s x | jq .',
                                  'add if= to the form', 'the farm -fresh eggs', 'pseudo code'])
def test_the_text_tripwire_lets_ordinary_text_through(text):
    assert not desktop.DENY_TEXT.search(text)


def test_typing_refuses_a_command_in_pieces_and_newlines_and_yolo_lifts_only_the_lists(monkeypatch):
    d = make(monkeypatch, mac=False)
    assert d.act('type', ['su']) == 'ok'
    assert d.act('type', ['do reboot']) == 'error: refused to type that'
    assert d.act('click', [300, 300]) == d.act('type', ['do reboot']) == 'ok'       # another field: a fresh start
    for text in ('ls\n', 'ls\r', 'stop\x03'):
        assert d.act('type', [text]).startswith('error: refused to type that (write press enter')
    for keys in (['cmd', 'q'], ['cmd', 'shift', 'q'], ['ctrl', 'cmd', 'q'], ['cmd', 'alt', 'esc'], ['cmd', 'delete']):
        assert d.act('press', keys) == 'error: refused to press that'
    assert d.act('press', ['cmd', 'w']) == d.act('press', ['cmd', 'v']) == 'ok'    # a tripwire, not a sandbox
    d = make(monkeypatch, mac=False, yolo=1)
    assert d.act('type', ['sudo reboot']) == d.act('press', ['cmd', 'q']) == 'ok'
    assert d.act('type', ['ls\n']).startswith('error')


# ------------------------------------------------------------------------------------------- timing (proven live in a frozen copy)
def test_keys_wait_for_the_field_a_click_or_an_enter_opened_and_bursts_stay_fast(monkeypatch, mac):
    d = make(monkeypatch, windows=(TERMINAL, SAFARI, DOCK))
    slept, clock = [], [1000.0]

    def sleep(seconds):
        slept.append(seconds)
        clock[0] += seconds
    monkeypatch.setattr(desktop.time, 'sleep', sleep)
    monkeypatch.setattr(desktop.time, 'perf_counter', lambda: clock[0])
    mac.front = 2                                            # Terminal is in front; the click is on Safari, behind it
    d.act('click', [300, 300])
    assert mac.activated == [1] and 0.2 in slept             # bring Safari forward first, or the click only activates it
    slept.clear()
    d.act('type', ['milk'])
    assert max(slept) > 0.15                                 # right after the click
    slept.clear()
    d.act('type', ['eggs'])
    mac.front = 1
    d.act('click', [300, 300])
    d.act('click', [400, 300])
    d.act('scroll', [300, 300, 3])
    assert max(slept) < 0.1 and mac.activated == [1]         # a burst stays fast; Safari is in front now
    d.act('press', ['enter'])
    slept.clear()
    d.act('type', ['next row'])
    assert max(slept) > 0.15


# ------------------------------------------------------------------------------------------- --app alone: the window it follows
def test_app_without_region_sees_only_its_front_window_and_follows_it(monkeypatch, mac):
    main, popover = win(6, 100, 100, 1000, 700), win(6, 900, 300, 400, 300)    # the popover sticks out of the main window
    far, tiny = win(6, 2600, 0, 800, 600), win(6, 50, 50, 10, 10)              # another Calendar window, and a helper speck
    d = make(monkeypatch, windows=(TERMINAL, popover, tiny, main, far, DOCK))
    d.app, d.follow = 'calendar', True                       # spelled as the user typed it
    d.grab = lambda: Image.new('RGB', (d.box['width'], d.box['height']))
    d.observe()
    assert d.box == dict(left=100, top=100, width=1200, height=700) and d.size == (1200, 700)
    x, y = d.to_screen(0, 0)
    assert 100 < x < 101 and 100 < y < 101
    d.windows = lambda: [win(6, 300, 200, 800, 600), TERMINAL]                 # moved and shrunk: read again at each look
    d.observe()
    assert d.box == dict(left=300, top=200, width=800, height=600)
    d.windows = lambda: [TERMINAL, DOCK]
    with pytest.raises(InterruptedError, match='calendar shows no window'):
        d.observe()


def test_a_small_region_is_enlarged_and_mapped_back(monkeypatch):
    d = make(monkeypatch, mac=False, region='100,200,300,150')
    d.grab = lambda: Image.new('RGB', (300, 150))
    d.acted = True                                           # the settle loop ends when two grabs agree
    d.observe()
    assert d.size == (768, 384) and not d.acted
    assert d.to_screen(767, 383) == (100 + 767.5 * 300 / 768, 200 + 383.5 * 150 / 384)


# ------------------------------------------------------------------------------------------- xdotool
def test_xdotool_commands_and_a_failure_is_an_error_not_ok(monkeypatch):
    calls, fail = [], set()

    def run(cmd, **kw):
        calls.append(cmd[1:])
        if cmd[1] in fail:
            return S(returncode=1, stdout='', stderr="Can't open display")
        return S(returncode=0, stdout='x:700 y:500 screen:0 window:1\n' if cmd[1] == 'getmouselocation' else '', stderr='')
    monkeypatch.setattr(desktop.subprocess, 'run', run)
    d = make(monkeypatch, mac=False, hands=desktop.XHands)
    d.reset()
    assert d.act('type', ['-n is a flag']) == d.act('press', ['ctrl', '-']) == d.act('press', ['cmd', 'l']) == d.act('press', ['enter']) == 'ok'
    assert ['type', '--delay', '12', '--', '-n is a flag'] in calls
    assert ['key', '--', 'ctrl+U2D'] in calls and ['key', '--', 'super+l'] in calls and ['key', '--', 'Return'] in calls
    fail.add('type')
    assert d.act('type', ['hello']) == "error: xdotool type failed: Can't open display"
    fail.add('getmouselocation')                             # the kill switch cannot read the pointer: no action, and no crash
    assert d.act('click', [10, 10]) == "error: xdotool getmouselocation failed: Can't open display"


# ------------------------------------------------------------------------------------------- the keyboard layout (macOS)
class Carbon:
    """Text Input Sources, faked: the current source, and the most recently used Latin layout."""

    def __init__(self, current):
        self.current, self.latin, self.selected = current, 'abc' if current == 'pinyin' else current, []
        self.TISCopyCurrentKeyboardInputSource = lambda: self.current
        self.TISCopyCurrentASCIICapableKeyboardLayoutInputSource = lambda: self.latin
        self.TISSelectInputSource = lambda source: self.select(source)
        self.CFEqual = lambda a, b: a == b
        self.CGPreflightScreenCaptureAccess = self.CGPreflightPostEventAccess = lambda: True

    def select(self, source):
        self.selected.append(source)
        self.user(source)

    def user(self, source):                                  # also what the user does with the input menu
        self.current = source
        self.latin = source if source in ('abc', 'us') else self.latin


@pytest.fixture
def carbon(monkeypatch):
    def make_carbon(current='pinyin'):
        fake = Carbon(current)
        monkeypatch.setattr(desktop.ctypes, 'CDLL', lambda path: fake)
        monkeypatch.setattr(desktop.ctypes.util, 'find_library', lambda name: name)
        monkeypatch.setattr(desktop, 'KEYBOARD', {})
        return fake
    return make_carbon


def test_the_layout_is_switched_at_each_task_and_given_back_at_the_end(monkeypatch, carbon):
    tis = carbon('pinyin')
    d = make(monkeypatch)
    d.reset()
    assert tis.current == 'abc'
    d.reset()
    assert tis.selected == ['abc']                           # already Latin: nothing to do
    tis.user('pinyin')                                       # the user switched back to type the next request
    d.reset()
    assert tis.current == 'abc'
    d.close()
    assert tis.current == 'pinyin' and desktop.KEYBOARD == {}


def test_it_never_gives_back_a_layout_it_picked_itself(monkeypatch, carbon):
    tis = carbon('pinyin')
    first, second = make(monkeypatch), make(monkeypatch)    # two sessions in one process, as demo scripts run them
    first.reset()
    second.reset()
    first.close()
    second.close()
    assert tis.current == 'pinyin'
    tis = carbon('pinyin')
    d = make(monkeypatch)
    d.reset()
    tis.user('us')                                           # the user picked another layout during the run: leave it
    d.close()
    assert tis.current == 'us'
    tis = carbon('abc')
    d = make(monkeypatch)
    d.reset()
    d.close()
    assert tis.selected == []                                # Latin from the start: never touched


def test_ctrl_c_in_the_countdown_leaves_the_input_method_alone(monkeypatch, carbon):
    tis = carbon('pinyin')
    monkeypatch.setattr(desktop, 'MAC', True)
    monkeypatch.setattr(desktop, 'MacHands', Hands)
    monkeypatch.setattr(desktop.mss, 'MSS', lambda: S(monitors=[{}, PRIMARY], close=lambda: None))
    monkeypatch.delenv('NANOSKYDIVE_X', raising=False)

    def interrupt(seconds):
        raise KeyboardInterrupt
    monkeypatch.setattr(desktop.time, 'sleep', interrupt)
    with pytest.raises(KeyboardInterrupt):
        desktop.Desktop(S(live=True, max_side=1280))
    assert tis.selected == [] and tis.current == 'pinyin'

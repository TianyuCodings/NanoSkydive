"""check: play every scene of the playground with scripted commands and compare what the title says.

No model, no network, no window: playground.py runs the page in a headless Chrome. Every step is one of
NanoSkydive's commands (click X Y, type "text", press KEY, drag ...) aimed at the centre of a control, which the
page is asked for by the control's data-id. A pass means the page can be operated with NanoSkydive's verbs and
that its title tells the truth about what happened.

    uv run demo/check.py                        # one line per check; exit status 1 if any failed
    uv run demo/check.py research/playground    # and save a picture of every scene into that folder
"""
import atexit, base64, itertools, math, os, shutil, subprocess, sys, time

from playground import Playground

env, failed = Playground(), []
atexit.register(env.close)                                           # also when a check blows up half way
shots = sys.argv[1] if len(sys.argv) > 1 else None


def scene(name, query=''):
    env.scene, env.query = name, query
    env.load()


def js(expression):
    return env.chrome.js(expression)


def at(data_id):
    """Centre of a control in pixels of the view, as a model would have to find it by looking."""
    spot = js(f'(r => r && r.width ? [Math.round(r.x + r.width / 2), Math.round(r.y + r.height / 2)] : null)'
              f'((document.querySelector(\'[data-id="{data_id}"]\') || {{getBoundingClientRect() {{}}}}).getBoundingClientRect())')
    assert spot, f'no control {data_id!r} on screen'
    return spot


def click(data_id):
    assert env.act('click', at(data_id)) == 'ok'


def check(what, ok):
    print(('ok    ' if ok else 'FAIL  ') + what)
    if not ok:
        failed.append(what)


def shot(name):
    if shots:
        os.makedirs(shots, exist_ok=True)
        with open(os.path.join(shots, name + '.png'), 'wb') as f:
            f.write(base64.b64decode(env.chrome.call('Page.captureScreenshot', format='png')['data']))


# ------------------------------------------------------------------------------------------- home and the frame
scene('home')
shot('home')
s = env.state()
check('home: the title is JSON and reports the view', s['scene'] == 'home' and s['view'] == list(env.size))
click('card-calc')
check('home: a card opens its scene', env.state()['scene'] == 'calc')
click('nav-todo')
check('bar: a button on top switches the scene', env.state()['scene'] == 'todo')
env.act('click', [1000, 700])
env.act('right', [640.5, 400.5])                                     # the centre of a pixel, where desktop.py aims
s = env.state()
check('input: the title counts clicks and names the pixel the last one fell in', s['clicks'] == 4 and s['at'] == [640, 400])
scene('home')
env.act('type', ['abc'])
check('input: the title counts keys', env.state()['keys'] == 3)

# ------------------------------------------------------------------------------------------- settings
scene('settings')
shot('settings')
s = env.state()
check('settings: opens on General, light, Dark mode out of sight',
      s['tab'] == 'general' and not s['dark'] and js('document.querySelector("[data-id=dark]").offsetWidth') == 0)
env.act('move', at('tab-appearance'))
check('settings: hover names the control under the pointer', env.state()['hover'] == 'tab-appearance')
click('tab-appearance')
env.act('point', at('dark'))
s = env.state()
check('settings: pointing at Dark mode shows where it is and switches nothing',
      s['tab'] == 'appearance' and s['hover'] == 'dark' and not s['dark'] and s['clicks'] == 1)
shot('settings-appearance')
click('dark')
s = env.state()
dark = js('getComputedStyle(document.body).backgroundColor')
check(f'settings: a click on Dark mode really darkens the page ({dark})', s['dark'] and 'dark' in s['on'] and dark == 'rgb(13, 16, 22)')
shot('settings-dark')
click('accent-orange')
check('settings: the accent colour changes',
      env.state()['accent'] == 'orange' and js('getComputedStyle(document.querySelector("#tabs .here")).backgroundColor') == 'rgb(194, 65, 12)')
click('dark')
click('tab-notifications')
click('quiet')
s = env.state()
check('settings: switches flip one at a time', not s['dark'] and s['on'] == ['login', 'updates', 'extensions', 'notify', 'sound', 'quiet'])
x, y, w = js('(r => [r.x, r.y + r.height / 2, r.width])(document.querySelector("#volume").getBoundingClientRect())')
env.act('drag', [round(x + 13 + 0.4 * (w - 26)), round(y), round(x + 13 + 0.8 * (w - 26)), round(y)])
check(f"settings: dragging the slider sets the volume ({env.state()['volume']})", env.state()['volume'] == 80)
shot('settings-notifications')
scene('settings/appearance', 'dark=1')
s = env.state()
check('settings: #settings/appearance and ?dark=1 start there', s['tab'] == 'appearance' and s['dark'])
for _ in range(20):                                                  # Tab walks over the controls; Space flips the one in focus
    if env.state()['focus'] == 'dark':
        break
    env.act('press', ['tab'])
env.act('press', ['space'])
check('settings: the keyboard reaches a switch too (Tab, then Space; Safari wants Option+Tab)',
      env.state()['focus'] == 'dark' and not env.state()['dark'])
theme = js('document.documentElement.className')
js('location.hash = "#aim/one"')
time.sleep(0.1)
s = env.state()
check('a new hash from outside switches the scene and keeps the state',
      s['scene'] == 'aim' and s['mode'] == 'one' and s['clicks'] == 0 and js('document.documentElement.className') == theme)

# ------------------------------------------------------------------------------------------- aim, all at once
scene('aim')
shot('aim')
spots = [at(f't{i}') for i in range(1, 11)]
env.act('click', spots[0])
env.act('click', spots[1])
env.act('click', spots[5])                                           # out of order
box = js('(r => [r.x, r.y])(document.querySelector("#arena").getBoundingClientRect())')
env.act('click', [round(box[0]) + 8, round(box[1]) + 8])             # empty space
env.act('click', [spots[2][0] + 29, spots[2][1]])                    # one pixel outside the next circle
s = env.state()
check('aim: hits count in order, anything else is a miss', s['hits'] == 2 and s['misses'] == 3 and not s['done'] and env.done() is False)
first = env.observe()
time.sleep(0.4)
check('aim: nothing on the page moves between clicks', env.observe() == first)
shot('aim-playing')
env.act('click', [spots[2][0] + 27, spots[2][1]])                    # just inside the circle
for spot in spots[3:]:
    env.act('click', spot)
s = env.state()
check(f"aim: ten hits end the round and are timed ({s['ms'][-1]} ms, {s['cpm']} clicks per minute)",
      s['hits'] == 10 and s['misses'] == 3 and s['done'] and env.done() is True and len(s['ms']) == 10 and s['ms'][0] == 0
      and s['ms'] == sorted(s['ms']) and s['cpm'] == round(60000 * 9 / s['ms'][-1]))
shot('aim-done')
click('restart')
s = env.state()
check('aim: Restart starts over with the next layout', s['hits'] == 0 and s['ms'] == [] and s['seed'] == 2 and at('t1') != spots[0])
click('mode-one')
check('aim: the mode can be switched on the page', env.state()['mode'] == 'one' and js('document.querySelectorAll(".target").length') == 1)

# ------------------------------------------------------------------------------------------- aim, one at a time
scene('aim/one', 'n=6&seed=3')
shot('aim-one')
alone = True
for i in range(1, 7):
    alone = alone and js('[...document.querySelectorAll(".target")].map(t => t.dataset.id).join()') == f't{i}'
    click(f't{i}')
s = env.state()
check('aim/one: only the next target is ever shown, and the round ends',
      alone and s['mode'] == 'one' and s['n'] == 6 and s['hits'] == 6 and s['done'] and s['hover'] == 'arena')
scene('aim', 'n=30&seed=7')
dots = js('[...document.querySelectorAll(".target")].map(t => (r => [r.x + 28, r.y + 28])(t.getBoundingClientRect()))')
x, y, w, h = js('(r => [r.x, r.y, r.width, r.height])(document.querySelector("#arena").getBoundingClientRect())')
check('aim: thirty targets fit without touching each other, the edge or the caption',
      len(dots) == 30 and all(math.dist(a, b) > 84 for a, b in itertools.combinations(dots, 2))
      and all(x + 28 <= a <= x + w - 28 and y + 28 <= b <= y + h - 48 - 28 for a, b in dots))
shot('aim-30')
scene('aim', 'clock=live')
click('t1')
time.sleep(0.3)
check('aim: ?clock=live lets the clock tick', js('document.querySelector("#clock").textContent') != '0.00 s')

# ------------------------------------------------------------------------------------------- form
scene('form')
shot('form')
click('send')
s = env.state()
check('form: an empty form is not sent and says why', not s['sent'] and s['errors'] == ['name', 'email', 'topic', 'message'])
click('name')
env.act('type', ['Ada Lovelace'])
env.act('press', ['tab'])
check('form: Tab moves to the next box', env.state()['focus'] == 'email')
env.act('type', ['ada@example'])
check('form: a bad address stays an error', env.state()['errors'] == ['email', 'topic', 'message'])
env.act('type', ['.com'])
click('topic')
shot('form-menu')
open_ = env.state()['menu']
env.act('press', ['esc'])
shut = not env.state()['menu']
click('topic')
click('topic-bug')
check('form: the dropdown opens on a click, closes on Escape, and a choice closes it too',
      open_ and shut and not env.state()['menu'] and env.state()['topic'] == 'Bug report')
click('message')
env.act('type', ['The export button does nothing.'])
env.act('press', ['enter'])                                          # in the message box Enter starts a new line
env.act('type', ['It worked last week.'])
s = env.state()
check('form: typed text arrives in the right boxes',
      (s['name'], s['email'], s['topic'], s['message']) == ('Ada Lovelace', 'ada@example.com', 'Bug report', 'The export button does nothing.\nIt worked last week.')
      and s['errors'] == [] and not s['sent'] and s['focus'] == 'message')
click('send')
check('form: Send shows a confirmation on the page', env.state()['sent'] and js('document.querySelector("#sent").offsetWidth') > 0)
shot('form-sent')
click('another')
s = env.state()
check('form: "Write another message" clears it', not s['sent'] and s['name'] == s['message'] == s['topic'] == '')
click('name')
env.act('type', ['Bo'])
env.act('press', ['enter'])
check('form: Enter in a one-line box tries to send', env.state()['errors'] == ['email', 'topic', 'message'])

# ------------------------------------------------------------------------------------------- to-do
scene('todo')
check('todo: the box is ready to type into', env.state()['focus'] == 'new-task')
env.act('type', ['milk'])
check('todo: the title shows what is being typed', env.state()['draft'] == 'milk')
env.act('press', ['enter'])
env.act('type', ['eggs'])
click('add')
env.act('type', ['bread'])
env.act('press', ['enter'])
env.act('press', ['enter'])                                          # nothing in the box: nothing is added
s = env.state()
check('todo: Enter and the Add button both add, and the box keeps the focus',
      s['open'] == ['Buy stamps', 'Water the plants', 'Call the dentist', 'milk', 'eggs', 'bread'] and s['draft'] == '' and s['focus'] == 'new-task')
click('check:milk')
click('delete:Buy stamps')
s = env.state()
check('todo: items can be checked and deleted', s['checked'] == ['milk'] and s['open'] == ['Water the plants', 'Call the dentist', 'eggs', 'bread'])
shot('todo')
click('check:milk')
click('check:eggs')
click('clear-done')
s = env.state()
check('todo: unchecking works, and Clear done removes what is checked',
      s['checked'] == [] and s['open'] == ['Water the plants', 'Call the dentist', 'milk', 'bread'])
env.act('type', ['lost'])                                            # the click on a button took the focus out of the box
check('todo: text typed with the focus elsewhere goes nowhere, and the title shows why', env.state()['draft'] == '' and env.state()['focus'] != 'new-task')
click('new-task')
for word in ('one', 'two', 'three', 'four', 'five', 'six'):
    env.act('type', [word])
    env.act('press', ['enter'])
check('todo: type refuses a newline, as the desktop does', env.act('type', ['seven\n']).startswith('error') and env.state()['draft'] == '')
env.act('scroll', at('new-task')[:1] + [400, -6])
top = js('document.querySelector("#items").scrollTop')
env.act('scroll', at('new-task')[:1] + [400, 2])
check('todo: a long list scrolls inside its panel',
      top == 0 and js('document.querySelector("#items").scrollTop') == 100 and js('document.querySelector("main").scrollHeight') <= 800)
click('reset')
for _ in range(100):                                                 # a reload takes a moment
    if env.state()['clicks'] == 0:
        break
    time.sleep(0.02)
s = env.state()
check('bar: Reset reloads the page: same scene, everything as it was at the start',
      s['scene'] == 'todo' and len(s['open']) == 3 and s['clicks'] == 0 and s['focus'] == 'new-task')

# ------------------------------------------------------------------------------------------- calculator
scene('calc')
for k in '12*7=':
    click('key:' + k)
s = env.state()
check('calc: 12 x 7 = 84 with the mouse', (s['display'], s['expr'], s['result']) == ('84', '12*7', 84))
shot('calc')
env.act('type', ['+1='])
check('calc: an operator carries on from the answer', env.state()['result'] == 85)
env.act('press', ['esc'])
env.act('type', ['2+3*4'])
env.act('press', ['enter'])
check('calc: the keyboard works and multiplication goes first', env.state()['result'] == 14)
env.act('type', ['0.1+0.2='])
check('calc: 0.1 + 0.2 = 0.3', env.state()['display'] == '0.3')
env.act('type', ['129'])
env.act('press', ['backspace'])
env.act('type', ['/0='])
s = env.state()
check('calc: Backspace deletes, and dividing by zero is an error, not a number', (s['expr'], s['display'], s['result']) == ('12/0', 'Error', None))
env.act('type', ['5-8=*2='])
check('calc: negative answers carry on', env.state()['result'] == -6)

# ------------------------------------------------------------------------------------------- the environment itself
scene('settings/appearance')
js('window.marker = 1')
env.reset('a task')                                                  # untouched since it loaded: no reload
untouched = js('window.marker') == 1
env.keep, env.goal = 1, {'dark': True}
before = env.done()
click('dark')
env.reset('the next task')                                           # keep=1: the page carries on
kept = env.state()['dark'] and env.done() is True
env.keep, env.goal = 0, None
env.reset('another task')                                            # touched and not kept: starts over
check('playground.py: reset reloads only a page that was touched, never with keep=1; a goal decides done()',
      untouched and before is False and kept and not env.state()['dark'] and js('window.marker') is None and env.done() is None)
env.seed = 0                                                         # nano.py's --seed is the page's seed, unless the query names one
scene('aim')
zero = env.state()['seed'] == 0 and at('t1') != spots[0]
scene('aim', 'seed=5')
check('playground.py: --seed picks the aim layout (0 is a layout too), and a seed in the query wins', zero and env.state()['seed'] == 5)
env.seed = 1

# ------------------------------------------------------------------------------------------- options and sizes
scene('aim', 'pointer=1')
env.act('click', at('t1'))
check('?pointer=1 draws a pointer, and a ring where the click fell',
      js('["#pointer", "#ring"].map(q => document.querySelector(q).hidden).concat(document.querySelector("#ring").className)') == [False, False, 'yes'])
shot('aim-pointer')
for width, height in ((1280, 720), (1024, 660)):                     # a smaller view (Safari, a small screen): nothing may be cut off
    env.chrome.call('Emulation.setDeviceMetricsOverride', width=width, height=height, deviceScaleFactor=1, mobile=False)
    fits = []
    for name in ('home', 'settings/appearance', 'aim', 'form', 'todo', 'calc'):
        scene(name)
        fits.append(js('(m => m.scrollHeight <= m.clientHeight && m.scrollWidth <= m.clientWidth)(document.querySelector("main"))'))
    check(f'every scene fits a {width}x{height} view without scrolling', all(fits))

# ------------------------------------------------------------------------------------------- the network
ps = [list(map(int, row.split())) for row in subprocess.run(['ps', '-Ao', 'pid=,ppid='], capture_output=True, text=True).stdout.splitlines()]
tree = {env.chrome.proc.pid}
for _ in range(3):                                                   # Chrome, its helpers, and theirs
    tree |= {pid for pid, parent in ps if parent in tree}
if shutil.which('lsof'):                                             # every internet socket of those processes, if any
    sockets = subprocess.run(['lsof', '-nP', '-i', '-a', '-p', ','.join(map(str, tree))], capture_output=True, text=True).stdout
    check(f'Chrome opened no internet connection ({len(tree)} processes, {time.perf_counter() - env.t0:.0f} s)', sockets == '')

print(f'{len(failed)} failed' if failed else 'all passed')
sys.exit(1 if failed else 0)

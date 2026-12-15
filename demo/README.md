# demo: a stage for NanoSkydive

NanoSkydive moves the real mouse and types on the real keyboard. To test it, and to film it, it needs
something to act on that is harmless, shows nothing private, reads well on video, and can say whether
the task worked without a model having to look. That is `playground.html`.

![the home screen and the five scenes](playground.png)

| file | what it is |
| --- | --- |
| `playground.html` | the page: five scenes in one file, no network, nothing stored |
| `playground.py` | the same page in a headless Chrome, as a NanoSkydive environment: no window, no real mouse |
| `check.py` | plays every scene with scripted commands and compares what the title says |
| `playground.png` | the picture above: six screenshots from `playground.py` |

## The page

Open a scene by its hash. The bar on top and the home screen lead to the same scenes.

| hash | scene |
| --- | --- |
| `#home` | five cards, one per scene |
| `#settings` | switches on three tabs. It opens on General; Dark mode is one click away, under Appearance, and really darkens the page. Appearance also has four accent colours, Notifications a volume slider |
| `#settings/appearance` | the same, opened on the tab that holds Dark mode (also `/general`, `/notifications`) |
| `#aim` | numbered targets, all visible at once: click them in order. One look can plan every click |
| `#aim/one` | only the next target is visible: every click needs a fresh look. This is the reaction test |
| `#form` | name, email, a dropdown, a message and Send, which only shows a confirmation on the page |
| `#todo` | add tasks, check them off, delete them |
| `#calc` | a calculator with large keys; the keyboard works too (`12*7` then Enter) |

Options go before the hash, e.g. `playground.html?n=20&seed=3#aim/one`:

| option | meaning |
| --- | --- |
| `n=10` | aim: how many targets, 2 to 30 |
| `seed=1` | aim: which layout. The same seed in a window of the same size gives the same layout; Restart moves on to the next seed |
| `dark=1` | start in dark mode |
| `clock=live` | aim: let the clock tick between hits (for a human player) |
| `pointer=1` | draw a pointer, and a ring where the last click fell (for a headless recording, which has no cursor) |

Three things are deliberate:

- **The page never moves by itself.** No animation, no transition, and the aim clock only advances when a
  target is hit. A driver that waits for the screen to settle (desktop.py does) loses no time, and the same
  input always gives the same pixels. In Chrome even the text cursor holds still; in a browser that does not
  know `caret-animation` it blinks, and that is the only thing that does.
- **Reloading resets everything**, and so does the Reset button. Nothing is kept between visits.
- **It is closed.** Send sends nothing, a right click opens no browser menu, and the form's boxes are built
  so that a browser's autofill should not offer your real name and address (not tried with a real profile).

## What the title says

`document.title` is always one line of JSON about the scene on screen, and it changes with every click and
key. Read it instead of looking. The line at the bottom of the page says the same in words.

| scene | keys |
| --- | --- |
| every scene | `scene`; then the scene's own keys; then `view` [width, height of the page in CSS pixels], `clicks` and `keys` (how many arrived since the page loaded), `at` [x, y: the pixel of the page the last click fell in] or null, `hover` and `focus` (the `data-id` of the control under the pointer, and of the one that has the keyboard, or "") |
| `settings` | `tab` general, appearance or notifications; `dark` true or false; `on` the ids of every switch that is on, from `login updates tips usage dark wallpaper extensions notify sound quiet`; `accent` blue, purple, orange or teal; `volume` 0 to 100 in steps of 5 |
| `aim` | `mode` all or one; `n`; `seed`; `hits`; `misses` (a click in the arena that is not inside the next target); `ms` the time of every hit in milliseconds since the first one, so `ms[0]` is 0; `cpm` clicks per minute = 60000 x (hits - 1) / ms of the last hit, or null; `done` |
| `form` | `name`, `email`, `topic`, `message` as they stand (each cut at 200 characters); `menu`, whether the dropdown is open; `sent`; `errors`, the fields a refused Send complained about |
| `todo` | `open` and `checked`, the texts in list order; `draft`, what is in the box and not yet added |
| `calc` | `display`, the big line; `expr`, what was typed in plain characters, e.g. `12*7`; `result`, a number after `=`, else null |

Three real ones, from a scripted run: after pointing at the Dark mode switch, after clicking it, and after
five targets clicked a quarter of a second apart (`?n=5`):

```json
{"scene":"settings","tab":"appearance","dark":false,"on":["login","updates","extensions","notify","sound"],"accent":"blue","volume":40,"view":[1280,800],"clicks":0,"keys":0,"at":null,"hover":"dark","focus":""}
{"scene":"settings","tab":"appearance","dark":true,"on":["login","updates","dark","extensions","notify","sound"],"accent":"blue","volume":40,"view":[1280,800],"clicks":1,"keys":0,"at":[760,293],"hover":"dark","focus":"dark"}
{"scene":"aim","mode":"all","n":5,"seed":1,"hits":5,"misses":0,"ms":[0,268,534,795,1064],"cpm":226,"done":true,"view":[1280,800],"clicks":5,"keys":0,"at":[463,667],"hover":"t5","focus":""}
```

`hover` is how a script sees pointing: after "where do I turn on dark mode?" the pointer should rest on the
switch (`"hover":"dark"`) with `"dark":false` and no new click. `at` is how to check a driver's aim without
a model: tell it to click a known pixel and compare. With a view 1280 wide and nano.py's default
`--max-side 1280`, one pixel of the image the model sees is one CSS pixel of the page.

## Without a screen

`playground.py` runs the page in a headless Chrome with a profile of its own and feeds it real input events
over the DevTools pipe (standard library only; needs Google Chrome or Chromium installed). Nothing appears
on your screen and your mouse stays yours, and Chrome stays off the network: it resolves no host name and
does not wake Google's updater (the last check confirms with lsof that it opened no internet connection).

```bash
uv run demo/check.py                        # 52 checks in about 5 seconds, no model, no network
uv run demo/check.py research/playground    # the same, and a picture of every scene into that folder
uv run demo/playground.py aim               # one look and one click, with their timings
```

It follows the environment protocol, and nano.py drives it with `--env playground`:

```bash
uv run nano.py --env playground --set scene=aim/one --instruct none "click the targets in order"
uv run nano.py --env playground --set scene=settings --set 'goal={"dark": true}' "turn on dark mode"
uv run nano.py --env playground --set scene=aim --set 'query=n=20&pointer=1' --set record=runs/film "click the targets in order"
```

`goal` is JSON that must all be in the title for the task to count as done (the aim scenes know by
themselves). `record` saves one JPEG after every action, named by the milliseconds since the environment
started: because the page never moves by itself, those pictures are the whole film. A page that was touched
is reloaded when the next task starts; `--set keep=1` keeps it, so one session at the `nanoskydive>` prompt can
go from task to task like the real desktop does. nano.py's `--seed` becomes the page's `seed`, the layout of
the aim scenes, unless `query` names one.

Like the desktop, this environment answers every command with a plain `ok` (it does not tell the model
whether a click hit), refuses a newline inside `type`, and counts a scroll in wheel notches. That keeps a
rehearsal here honest about what the real screen will be like. What it cannot rehearse is the wait:
a look takes about 40 ms and a click about 10 ms here.

## On the real desktop

Nothing in this section was run while the page was built (the rule was: no visible windows). The
AppleScript was compiled with `osacompile`, which checks it against Chrome's and Safari's dictionaries
without running it. Try it once by hand before you rely on it. The page itself was checked in two engines
without a window: Chrome (all 50 checks) and Safari's WebKit (49; the 50th is Safari's habit of skipping
buttons on Tab). Firefox has not been checked.

### macOS

```bash
cd /path/to/NanoSkydive
open -na "Google Chrome" --args --app="file://$PWD/demo/playground.html#settings" --window-size=1280,800 --window-position=0,40
```

`--app` gives a window with a title bar and nothing else: no tabs, no address bar. If Chrome was already
running it may ignore the size and position, so place the window by script, then ask where it is and
what it says (y = 40 clears the menu bar, which is 24 points high, or about 38 beside a notch; keep the
window clear of the Dock too, because with `--app` desktop.py refuses to click under either):

```bash
pg() {    # pg place: put the window at 0,40 and make it 1280x800.  pg: print "left top right bottom title"
  osascript - "$@" <<'EOF'
on run argv
  tell application "Google Chrome"
    repeat with w in windows
      if URL of active tab of w contains "playground.html" then
        if (count of argv) > 0 and item 1 of argv is "place" then set bounds of w to {0, 40, 1280, 840}
        set {x1, y1, x2, y2} to bounds of w
        return (x1 as text) & " " & y1 & " " & x2 & " " & y2 & " " & title of active tab of w
      end if
    end repeat
  end tell
  error "no Chrome window shows playground.html"
end run
EOF
}
pg place
```

The page sits at the bottom of the window, below the title bar, and the title carries its size in `view`.
So the rectangle NanoSkydive should see and act in (and the one to record) is:

```bash
region() { pg | python3 -c "
import json, sys
left, top, right, bottom, title = sys.stdin.read().split(' ', 4)
w, h = json.loads(title)['view']
print(f'{left},{int(bottom) - h},{w},{h}')"; }
state() { pg | cut -d' ' -f5-; }

uv run nano.py --live --app "Google Chrome" --region "$(region)" "turn on dark mode"
state | python3 -m json.tool          # "dark": true
```

Keep Chrome's zoom at 100% (cmd+0), or `view` is not in screen points. To start a take again:
`osascript -e 'tell application "Google Chrome" to reload active tab of front window'`. To switch scene
without a click: `... to set URL of active tab of front window to "file:///ABSOLUTE/demo/playground.html#aim"`
(a new hash switches the scene and keeps the state; a reload resets it).

Safari works too, as an ordinary window: `open -a Safari "file://$PWD/demo/playground.html#aim"`, then
`tell application "Safari" to get name of front document` for the title and `bounds of front window` for
the rectangle, and give nano.py `--app Safari`. The page fits a view as small as 1024x660.

If Chrome's own AppleScript does not list the app window, System Events does (it needs the Accessibility
permission that `--live` needs anyway): `tell application "System Events" to tell process "Google Chrome"
to get {position, size, title} of front window`. A window title can carry more than the page's (a profile
name, " - Chromium"): keep what is between the first `{` and the last `}`.

### Linux

Inside `run_x.sh` the display is 1280x800 and belongs to the agent. A kiosk window fills it, so no region
is needed and one pixel of the image is one pixel of the page:

```bash
./run_x.sh -- bash -c '
  chromium --no-first-run --kiosk "file://$PWD/demo/playground.html#aim" &    # or google-chrome, or firefox --kiosk; add --no-sandbox as root
  sleep 3
  uv run nano.py --live --instruct none "click the targets in order"
  xdotool search --name "\"scene\"" getwindowname | head -1 | sed -E "s/^[^{]*//; s/[^}]*\$//"
'
```

## Things to ask

Say it the way a person would. The last column is what the title should hold afterwards.

| scene | say | check |
| --- | --- | --- |
| `#settings/appearance` | "where do I turn on dark mode?" | `"hover":"dark"`, `"dark":false`, `clicks` unchanged: it pointed and did not click |
| | "turn on dark mode" | `"dark":true` |
| `#settings` | "turn on dark mode" (now it has to find the tab first) | `"tab":"appearance"`, `"dark":true` |
| | "stop the automatic updates" | `on` has no `updates` |
| | "make the accent colour orange" | `"accent":"orange"` |
| `#settings/notifications` | "turn on do not disturb and switch the sound off" | `on` has `quiet` and no `sound` |
| | "set the volume to about 80" | `volume` between 75 and 85 (a drag) |
| `#aim` | "click the targets in order" | `"done":true`, `"misses":0`; `ms` and `cpm` are the speed |
| `#aim/one` | "click the targets in order" | the same; the gaps in `ms` are reaction times |
| `#form` | "tell them I am Ada Lovelace, ada@example.com, and report a bug: the export button does nothing. Send it." | `name`, `email`, `"topic":"Bug report"`, `message`, `"sent":true` |
| | "fill in the form for a refund but do not send it yet" | `"topic":"Refund"`, `"sent":false` |
| `#todo` | "add milk and eggs to the list and check off milk" | `open` ends with `eggs`, `"checked":["milk"]` |
| | "delete call the dentist" | `open` has no `Call the dentist` |
| | "check off everything, then clear what is done" | `"open":[]`, `"checked":[]` |
| `#calc` | "compute 12 times 7", or "what is 12 times 7?" | `"result":84` |
| | "what is 1250 divided by 8, plus 3?" | `"result":159.25` |
| `#home` | "open the calculator" | `"scene":"calc"` |
| `#home` | "turn on dark mode, then add feed the cat to the to-do list" | across scenes: `"scene":"todo"`, `open` ends with `feed the cat`, and the page is dark (`"dark":true` once you are back on settings) |

## Filming

- Record the page's rectangle (the `region` above), not the whole window: in app mode the title bar shows the JSON.
- The form is the one place where a browser could offer saved data. Watch the first take.
- Without a screen, `--set record=DIR` together with `query=pointer=1` gives pictures with a pointer and a ring
  on every click. Hold each one until the time in the next one's name and you have the film in real time.
- For a human in the film, `clock=live` makes the aim clock tick. Do not use it with NanoSkydive on the real
  desktop: a screen that never settles costs it up to 0.6 s at every look.

## How the videos were made

The clips in `../assets/` (shown in the main README) were made on 2026-12-15 by `film.py` in this folder,
with nano.py's default models, on the Safari stage described above.

```bash
uv run --with imageio-ffmpeg demo/film.py desktop                  # the tour on the real Safari window, about 1 minute
uv run --with imageio-ffmpeg demo/film.py speed                    # Aim, all at once and one at a time (--instruct none)
uv run --with imageio-ffmpeg --extra robot demo/film.py robot      # the tabletop; no screen needed
uv run --with imageio-ffmpeg demo/film.py render runs/film-...     # draw a recorded take again
```

The stage: Safari showing `playground.html`, its window at (10, 40) and 1220x870 points, which puts the
page at the region `10,172,1220,738`. film.py reads the title through System Events and refuses to start
unless it says `"view":[1220,738]`; give `--region` if your window is elsewhere.

A desktop take, step by step:

- film.py runs nano.py's own `main()` with `--live --app Safari --region 10,172,1220,738` and hands it the
  tasks through `input()`, as if they were typed at the `nanoskydive>` prompt one after another. Before the
  take nano.py itself clicks Reset and then Home, so every take starts from a fresh page (not filmed).
- A recorder grabs only the region, 20 times a second, with mss at screen points, and reads the pointer
  position with pynput at each grab. Nothing else of the screen is captured.
- Both run in one process, because when two processes grab the screen at the same time macOS stalls the
  grab for 30 s (the first take ran into it; two plain mss loops reproduce it). In one process they take
  turns on a lock, so one of nano.py's looks can wait for one recorder grab, about 20 ms.
- After each task the page's title is read and checked against what the task should have done. A take
  with a failed check is kept in `runs/film-*` and not rendered.
- Rendering: each output frame is the latest grab, with the pointer drawn at its recorded position (screen
  grabs carry no pointer), and the request, the clock, the commands, what the loop is doing and a ring on
  each click taken from the task's `events.jsonl`. The clock's zero is the moment the task was handed to
  `input()`; nano.py's own run clock starts within a millisecond of it. The MP4 is encoded by the ffmpeg
  that imageio-ffmpeg ships; the GIF is made from a lossless copy at 960 px wide and 10 frames a second.

The robot clips run nano.py's `main()` in the same way on `robot.py`'s world, subclassed only to keep the
snapshots it already takes for `--set video` (one every 50 simulated ms) and its renderer. They are drawn
with a closer angled camera next to the models' top view. While the models think, the world waits and the
film holds the frame for the real time; the arm's moves, which the simulator computes in a few
milliseconds, are played at their simulated speed, and the clip says so whenever the arm moves.

The takes behind the clips:

| clip | takes | what happened |
| --- | --- | --- |
| desktop | 5 | Take 1: the recorder ran in its own process, every grab of both stalled 30 s, and the first task hit nano.py's time limit. Takes 2 to 4 passed every check, but the to-do task went wrong each time and was repaired by the instruction model in 13 to 20 s: "add milk and eggs" (and "bread and coffee") typed the item and pressed Enter at once, the Enter did not add it, and the second item was typed onto the first ("milkeggs", "breadcoffee"); with "... with the Add button" one item came out as "breade". So the tour uses "turn on do not disturb and switch the sound off" instead. Take 5 is the clip. |
| speed | 1 | clean |
| robot | 2 | both tasks succeeded at the first attempt both times; the second take only moved the camera closer |

Known limits of the clips: the pointer jumps from place to place because desktop.py moves it that way; the
page appears about one frame (50 ms) after an action, so a ring can show a frame before the page changes;
at 20 frames a second the burst of ten clicks spans about five frames; the grabs are in screen points, so
the MP4 is 1220 px wide, not Retina sharp. Why Enter in the to-do box failed in Safari is not known yet
(a guess, untested: macOS inline predictive text takes the Enter).

## Real apps

The `calendar`, `shopping` and `freeform` videos in `../assets/` were recorded live on macOS with throwaway
demo data (a demo calendar with fake events, a throwaway Reminders list, a new Freeform board), with only the
app windows recorded.

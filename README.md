# NanoSkydive

English | [简体中文](README.zh-CN.md)

![NanoSkydive: one tiny loop driving macOS apps, a browser page, and a MuJoCo robot](assets/promo.gif)

A nano version of [OpenAI Skydive](https://openai.com/index/meet-skydive/) (launched 2026-12-14 in the ChatGPT
Mac app): you say what you want, and a vision model watching your screen clicks, types, and navigates.
([1-minute overview MP4](assets/promo.mp4) · [square MP4](assets/promo-square.mp4))

- **Tiny and readable** — about 900 lines of core Python ([`nano.py`](nano.py) + [`desktop.py`](desktop.py)), no app, nothing trained (Freefall, the first open Skydive clone, is ~21,000 lines of Python + Swift).
- **Any vision model** — two off-the-shelf models behind one OpenAI-compatible streaming endpoint: first action in ~1–1.5 s, ~$0.01–$0.02 per real-app request on the default priority tier.
- **macOS and Linux** — one codebase drives a real Mac (`mss` + `pynput`) or a Linux desktop (`mss` + `xdotool`, in a private Xvfb display via [`run_x.sh`](run_x.sh), or in Docker); the browser and robot environments run headless on both. CI runs the tests on both macOS and Ubuntu.
- **Desktop, browser, and robot under one loop** — an environment is one small Python class (`observe()` + `act()`), driving macOS/Linux screens, headless Chrome, MuJoCo, or your own world.

## Quick start

Requires [uv](https://docs.astral.sh/uv/) (plus Google Chrome or Chromium for `--env playground`).

```bash
git clone https://github.com/TianyuCodings/NanoSkydive.git && cd NanoSkydive
echo 'OPENROUTER_API_KEY=sk-or-...' > .env
uv run nano.py --env playground --set scene=calc --set 'goal={"result": 84}' "what is 12 times 7? use the calculator"   # a headless page, touches nothing of yours
uv run --extra robot nano.py --env robot "sort the blocks: put every block on the pad of its own colour"
uv run nano.py --live --app Calculator "work out 12 times 7"      # macOS: the real app; only its window is seen and touched
uv run nano.py --live                                              # a nanoskydive> prompt: one task after another; quit, exit or ctrl+d to leave
```

Without `--live`, the desktop runs dry: it still sends a screenshot to the model, prints what it would do,
and posts no input. On macOS, your terminal app needs **Screen Recording** and **Accessibility** permissions;
NanoSkydive tells you which is missing.

On **Linux**, [`run_x.sh`](run_x.sh) launches a private Xvfb display so NanoSkydive never touches the desktop you
are using (Wayland sessions cannot be driven directly; add `libegl1` for the robot):

```bash
sudo apt-get install -y xvfb openbox xdotool xterm x11vnc libxcb1 libxcb-randr0 libxcb-render0 libxcb-shm0 libxcb-xfixes0
./run_x.sh --check
./run_x.sh --vnc -- uv run nano.py --live "open the terminal and type hello"
```

## Demos

Every clip is a real run in real time (unless labelled) with the default models (`openai/gpt-6.1-terra` on
OpenAI's priority tier, reasoning off). How they were filmed: [demo/README.md](demo/README.md).

### macOS Calendar — five requests in one take ([MP4](assets/calendar.mp4))

![NanoSkydive driving macOS Calendar across five requests](assets/calendar.gif)

Live on a throwaway demo calendar, all five correct:
*"move my creative review to tomorrow at 2 pm"* (first action 1.1 s, done 5.2 s) ·
*"Sam asked to move our 1:1 to Friday at 10 am"* (5.7 s) ·
*"what's on my calendar tomorrow?"* (answers in 3.1 s) ·
*"where do I set the week to start on Monday? point at it"* (opens settings and circles the control, 6.7 s) ·
*"set the week to start on Monday, then close the settings window"* (4.2 s).

### Safari + Reminders side by side ([MP4](assets/shopping.mp4))

![NanoSkydive copying pancake ingredients from Safari into Reminders](assets/shopping.gif)

*"add the ingredients of this pancake recipe to my shopping list"* (all 8 added in 5.9 s), followed by
*"I already have eggs and milk, check them off"* (2.9 s).

| Freeform flowchart ([MP4](assets/freeform.mp4)) | MuJoCo robot arm ([MP4](assets/robot.mp4)) |
| --- | --- |
| ![Freeform flowchart](assets/freeform.gif) | ![MuJoCo robot arm](assets/robot.gif) |
| *"draw a flowchart of how it works: three boxes Look, Decide, Act, joined by arrows"* in Freeform, plan-first mode (`--lead instruct`), 55 s ($0.16). | Sorts three blocks onto their pads, then stacks them. Clock and pauses are real time; the arm's moves play at simulated speed, as labelled in the clip. |
| **Safari playground ([MP4](assets/desktop.mp4))** | **Click speed ([MP4](assets/speed.mp4))** |
| ![Safari web playground](assets/desktop.gif) | ![Ten targets burst and reaction test](assets/speed.gif) |
| Web playground in real Safari: point at the dark-mode switch, turn it on, `12 × 7` on a calculator, settings, ten targets. | Ten targets clicked within 0.25 s from one look; then one target at a time, about 1.2 s each (`--instruct none`). |

## How it works

```
                 screenshot                  streams line by line
   environment ─────────────▶ decision model ────────────────────▶ environment
    observe()                 click 640 360                         act() runs each line
        ▲                     type "hello"                          as its newline arrives
        │                     ok                                            │
        └──────────── instruction model ◀──────── fresh screenshot ─────────┘
                      done "..."  |  do "next step in words"  |  press / type / wait / say
```

Two off-the-shelf vision models run over one OpenAI-compatible streaming endpoint (OpenRouter by default;
both roles default to `openai/gpt-6.1-terra@none@openai/fast`, the model Skydive itself runs):

| Role | What it sees & writes |
| --- | --- |
| **Decision model** | Gets one screenshot and one instruction; writes `click X Y`, `double X Y`, `right X Y`, `move X Y`, `point X Y` (circles the pointer to show where something is), `drag X1 Y1 X2 Y2`, `scroll X Y DY`, `type "text"`, `press KEY+KEY`, `wait MS`, `ok`, `fail "why"`. Each line runs the moment it is written — the loop itself costs milliseconds, so the first action runs within ~0.05 s of the model's first token. |
| **Instruction model** | Never writes coordinates. Looks at the result and either says `done "..."`, plans the next step in words (`do "click the blue Send button"`), or directly issues `press`, `type`, `wait`, `say`. |

By default (`--lead decide`), the decision model acts on your task at once and the instruction model reviews
afterwards. `--lead instruct` plans first (the careful order used for the Freeform flowchart); `--instruct none`
runs the decision model alone.

Skydive streams live video into a model OpenAI serves for it; NanoSkydive looks at one screenshot per step, so a
static screen runs at 320–360 clicks/min while a screen that changes after every click costs about one second
per look.

## Extend it

### 1. Build a new environment in ~25 lines

An environment is one small class: `observe()` returns JPEG bytes, `act(verb, args)` runs one command and
returns a feedback line starting with `ok` or `error`, plus `world`, `help`, `size`, and optional
`reset(task)`, `done()`, `state()`, `close()`. Put `dot.py` next to `nano.py` and add `'dot'` to `--env`
choices in [`nano.py`](nano.py):

```python
import io
from PIL import Image, ImageDraw

class Dot:
    world, size, help = 'a canvas', (640, 400), 'Click inside the blue dot.'

    def __init__(self, cfg=None):
        self.x, self.y, self.r, self.hit = 420, 220, 28, False

    def observe(self):
        img = Image.new('RGB', self.size, (242, 242, 245))
        fill = (60, 170, 90) if self.hit else (40, 90, 220)
        ImageDraw.Draw(img).ellipse((self.x - self.r, self.y - self.r, self.x + self.r, self.y + self.r), fill=fill)
        img.save(buf := io.BytesIO(), 'JPEG', quality=80)
        return buf.getvalue()

    def act(self, verb, args):
        if verb != 'click':
            return f'error: {verb} does nothing here, only click'
        self.hit = (args[0] - self.x) ** 2 + (args[1] - self.y) ** 2 <= self.r ** 2
        return 'ok: hit' if self.hit else 'error: missed'

    def done(self):
        return self.hit

    def close(self):
        pass
```

Read [`targets.py`](targets.py) (71 lines, a complete benchmark world with `reset()` and `state()` ground
truth) and [`robot.py`](robot.py) (184 lines, MuJoCo tabletop reusing `drag X1 Y1 X2 Y2` for pick-and-place).
Any `--set key=value` flag is attached directly to `cfg`.

### 2. Swap models with one string

Pass `vendor/model@effort@host` to `--decide` or `--instruct` (effort defaults to `none`; host selects the
OpenRouter provider; Gemini models' 0–1000 coordinate grid is converted automatically). Set `NANOSKYDIVE_BASE_URL`
with `NANOSKYDIVE_API_KEY` to point at any other OpenAI-compatible server such as Ollama:

```bash
uv run nano.py --decide anthropic/claude-haiku-5.5 --instruct openai/gpt-6.2-sol@none@openai/fast "..."
NANOSKYDIVE_BASE_URL=http://localhost:11434/v1 uv run nano.py --instruct none --decide qwen3-vl:8b "..."
```

### 3. Add a command

In [`nano.py`](nano.py), register the verb in `NUMERIC` (coordinate pairs are bounds-checked and rescaled
automatically) or `QUOTED`, add it to `ACTIONS` (decision model) or `DIRECT` (instruction model), add one line
to `decide_prompt()`, and handle the verb in `env.act(verb, args)`.

### 4. Experiment knobs and run logs

- **Knobs**: `--lead decide|instruct`, `--instruct none`, `--dispatch stream|turn` (act per streamed line vs.
  after the full turn), `--max-cmds`, `--max-looks`, `--max-side`, `--save-frames`, and the two model specs
  (their model, reasoning effort, and host).
- **Run logs**: every run writes `runs/<time>-<env>-*/events.jsonl` next to `nano.py` — every look, every model
  call (sent, first token, end, tokens, USD cost), every streamed line and action with timestamps, the run
  options, and `state()` ground truth for environments that know it (`robot`, `playground`, `targets`).

## Environments & measured numbers

| Environment | What it drives | Measured results (default models unless noted) |
| --- | --- | --- |
| `desktop` (default) | Real macOS (`mss` + `pynput`) or Linux (`mss` + `xdotool` via `run_x.sh`) | macOS live, real time: Calendar 5/5 in one take (first action 1.0–1.5 s, each done in 3–7 s); Reminders 8 ingredients in 5.9 s; Freeform flowchart 55 s (`--lead instruct`). Ubuntu 24.04 sandbox (`run_x.sh`): typed into `xterm` in 3.8 s (first action 1.5 s). |
| `playground` | [`demo/playground.html`](demo/playground.html) in headless Chrome | 18/18 tasks across 6 scenes (aim, one-at-a-time aim, dark mode, calculator, to-do, contact form); 52 offline checks pass on macOS and Ubuntu 24.04 with Google Chrome. |
| `robot` | MuJoCo tabletop seen from above (`--extra robot`) | 20/20 tasks across 4 goals (put on a pad, sort, stack, three-block tower), each in one look (~1–1.5 s); 4/4 on Ubuntu 24.04 with EGL rendering. |
| `targets` | Synthetic numbered circles (Pillow) | ~320–360 clicks/min when one look carries many clicks; ~57/min (Terra) to 92/min (Haiku) when every click needs its own look. |

| Decision model (macOS Calculator, window only, & synthetic circles) | Result |
| --- | --- |
| `openai/gpt-6.1-terra` (default for both roles, priority tier) | Accurate on Calculator (~50/54 tasks); ~$0.01–$0.02 per real-app request ($0.16 for the Freeform flowchart) |
| `openai/gpt-6.2-sol` | Accurate on Calculator (37/38 tasks) |
| `anthropic/claude-haiku-5.5` | First token ~0.6 s; fine on large clear targets (92 clicks/min reaction), 1/8 alone on Calculator |
| `openai/gpt-6-luna` · `google/gemini-3.5-flash-lite` | 0/8 alone on Calculator (Gemini's 0–1000 grid handled automatically) |

## Safety

- **Opt-in live control**: NanoSkydive moves your real pointer and types on your real keyboard; nothing is posted without `--live`.
- **Instant kill switch**: moving the mouse stops a run (including before its first action), and so does parking the pointer in a corner of any display.
- **Window & dialog guards (macOS)**: `--app NAME` brings that app forward, clicks only on its windows, types only while it is in front, and without `--region` shows the models only its front window. macOS permission, password, and sign-in prompts (recognised by bundle ID) are never clicked or typed into. Live runs switch to a Latin keyboard layout and restore your input method at the end.
- **Tripwires & caps**: typing refuses a short list of dangerous shell commands and shortcuts (`sudo`, `rm -rf` and similar, `curl` piped to a shell, `cmd+q`, ...) and never types a newline — a tripwire, not a sandbox. Every run enforces `--max-steps`, `--max-seconds`, and `--max-cost`.
- **Keys & screenshots**: screenshots go to the model provider you chose; `OPENROUTER_API_KEY` in `.env` goes only to `openrouter.ai` over HTTPS.

## Files & tests

```
nano.py        two-model streaming loop, parser, OpenAI-compatible client, run log   559 lines
desktop.py     macOS & Linux screen capture, input injection, and safety guards      330 lines
robot.py       MuJoCo tabletop pick-and-place environment                            184 lines
bench.py       clicks-per-minute benchmark for any decision model                     99 lines
targets.py     synthetic numbered-circles environment                                 71 lines
run_x.sh       private Xvfb + openbox + optional VNC display on Linux                 70 lines
demo/          playground.html, headless Chrome environment, 52 checks, filming tools
tests/         208 offline tests (fake models, no key, no screen)
```

Run the 208 offline tests (takes about 3 seconds, no API key or display needed):

```bash
uv run --extra robot --extra dev pytest
```

## Credits & license

The line-per-command idea and details about clicking on a Mac came from reading
[Freefall](https://github.com/walidboulanouar/freefall) (MIT). MIT License, see [LICENSE](LICENSE).

#!/usr/bin/env python3
"""NanoSkydive: a nano version of OpenAI Skydive. Two off-the-shelf models, one tiny loop, nothing trained.

    decision model      called at every look            turns one instruction plus the newest view into commands
    instruction model   called between instructions     looks at the result, says done or writes the next steps
    environment         plain code, not a model         runs each command the moment its line is complete

By default your task is the first instruction and the instruction model reviews what happened (--lead decide);
--lead instruct plans first, and --instruct none runs the decision model alone. Both roles default to the same model.

    uv run nano.py "open the calculator and compute 12*7"            # desktop, dry run: seen by the models, no input posted
    uv run nano.py --live "open the calculator and compute 12*7"     # really moves your mouse and keyboard
    uv run nano.py --env targets "click the circles in order"        # a synthetic screen, for tests and timing
    uv run --extra robot nano.py --env robot "put the red block on the blue pad"

Both models are reached through one OpenAI-compatible streaming endpoint (OpenRouter by default), so any
vision model works. Put OPENROUTER_API_KEY in .env. Everything a run did, with timestamps, lands in runs/.
"""
import argparse, base64, contextlib, http.client, json, os, re, sys, tempfile, threading, time, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))

# ------------------------------------------------------------------------------------------- commands
# The whole protocol is text, one command per line. Coordinates are pixels of the image the model was shown.
#   decision model:     click X Y | double X Y | right X Y | move X Y | point X Y | drag X1 Y1 X2 Y2
#                       scroll X Y DY | type "text" | press KEY+KEY | wait MS | ok | fail "why"
#   instruction model:  do "step in words" | press KEY+KEY | type "text" | wait MS | say "text" | done "summary"
NUMERIC = {'click': 2, 'double': 2, 'right': 2, 'move': 2, 'point': 2, 'drag': 4, 'scroll': 3, 'wait': 1}
QUOTED = ('type', 'do', 'say', 'done', 'fail')
ACTIONS = ('click', 'double', 'right', 'move', 'point', 'drag', 'scroll', 'type', 'press', 'wait')  # decision model
DIRECT = ('press', 'type', 'wait', 'say')            # what the instruction model may run without pointing
ALIAS = {'doubleclick': 'double', 'double_click': 'double', 'rightclick': 'right', 'right_click': 'right',
         'left_click': 'click', 'tap': 'click', 'hover': 'move', 'mouse_move': 'move', 'hotkey': 'press',
         'key': 'press', 'keypress': 'press', 'sleep': 'wait', 'write': 'type', 'finish': 'done'}
KEYS = {'command': 'cmd', 'meta': 'cmd', 'super': 'cmd', 'win': 'cmd', 'control': 'ctrl', 'option': 'alt',
        'opt': 'alt', 'return': 'enter', 'escape': 'esc', 'del': 'delete', 'spacebar': 'space',
        'arrowup': 'up', 'arrowdown': 'down', 'arrowleft': 'left', 'arrowright': 'right',
        'page_up': 'pageup', 'page_down': 'pagedown', 'pgup': 'pageup', 'pgdn': 'pagedown'}
KEYNAMES = {'cmd', 'ctrl', 'alt', 'shift', 'enter', 'esc', 'tab', 'space', 'backspace', 'delete', 'up', 'down',
            'left', 'right', 'home', 'end', 'pageup', 'pagedown', *(f'f{i}' for i in range(1, 13))}


def parse(line, size=None, grid=False):
    """'click 10 20' -> ('click', [10, 20]).  Prose or a blank line -> None.  A bad command -> ('error', [why]).

    Models decorate their output (bullets, numbering, backticks, click(10, 20)); all of that is accepted.
    With grid=True the numbers are on a 0-1000 grid (Gemini-family models) and are converted to pixels."""
    s = re.sub(r'^\s*(?:[-*>]+|\d+[.)])\s+', '', line).strip().strip('`').strip()
    m = re.match(r'([A-Za-z_]+)\b\s*[(:]?\s*(.*)$', s)
    if not m:
        return None
    verb, rest = m.group(1).lower(), m.group(2).strip()
    verb = ALIAS.get(verb, verb)
    if verb == 'ok':
        return ('ok', []) if len(rest) < 3 else None
    if verb in QUOTED:
        if rest[:1] in '“”':                              # curly delimiters; inside straight quotes they are text
            rest = rest.replace('“', '"').replace('”', '"')
        if not rest.strip('.!'):                          # "done", "Done." and "done!" alike
            return (verb, ['']) if verb in ('done', 'fail') else None
        if rest[0] != '"':
            return None                                   # an unquoted argument is prose, not a command
        end = rest.rindex('"')
        try:
            return (verb, [json.loads(rest[:end + 1])])
        except ValueError:                                # a bare \ or ": as written, up to the last quote
            return (verb, [rest[1:end or None]])
    if verb == 'press':
        keys = [KEYS.get(k, k) for k in re.split(r'\s+|\+(?=.)', rest.lower().strip('"\' )')) if k]
        plain = [k for k in keys if k not in ('cmd', 'ctrl', 'alt', 'shift')]   # "press tab x 3" is three presses, not a chord
        return ('press', keys) if keys and len(plain) < 2 and all(len(k) == 1 or k in KEYNAMES for k in keys) else None
    if verb in NUMERIC:
        nums = [float(n) for n in re.findall(r'-?\d+(?:\.\d+)?', rest)]
        if len(nums) < NUMERIC[verb] or re.search(r'[a-z]{4,}|\bup\b', rest, re.I):
            return None                                   # "click the 3rd button" and "scroll 640 400 up 3" are prose
        if len(nums) > NUMERIC[verb] and verb not in ('scroll', 'wait'):
            return ('error', [f'{verb} takes {NUMERIC[verb]} numbers, not {len(nums)}'])   # "click 3 313 0": which two?
        a = nums[-1:] if verb == 'wait' else nums[:2] + nums[-1:] if verb == 'scroll' else nums
        for i in range(0, len(a) - 1, 2) if size else ():   # each X Y pair (not scroll's DY, not wait's MS)
            W, H = (1000, 1000) if grid else size
            if not (0 <= a[i] <= W and 0 <= a[i + 1] <= H):
                return ('error', [f'{verb}: ({a[i]:g}, {a[i + 1]:g}) is outside the {W}x{H} image'])
            a[i], a[i + 1] = min(a[i] * size[0] / W, size[0] - 1), min(a[i + 1] * size[1] / H, size[1] - 1)
        return (verb, [int(round(v)) for v in a])
    return None


def fmt(cmd):
    """The canonical text of a parsed command, as shown back to the models."""
    verb, args = cmd
    if verb in QUOTED:
        return f'{verb} {json.dumps(args[0], ensure_ascii=False)}'
    return f'{verb} ' + ('+'.join(args) if verb == 'press' else ' '.join(map(str, args)))


def lines(chunks, streaming=True, model=None):
    """Text deltas in, whole lines out, each one the moment its newline arrives (that is the speed-up)."""
    buf = ''
    for chunk in chunks:
        buf += chunk
        while streaming and '\n' in buf:
            line, buf = buf.split('\n', 1)
            yield line
    if model is not None and model.last.get('finish') in ('length', 'content_filter'):
        buf = buf.rpartition('\n')[0]                      # cut off by max_tokens or a filter: drop the unfinished line
    yield from buf.split('\n') if buf else ()


# ------------------------------------------------------------------------------------------- models
class Model:
    """One vision model behind an OpenAI-compatible endpoint, streamed over a connection that stays open.

    Name it 'vendor/model', 'vendor/model@effort' or 'vendor/model@effort@host+host'. effort is the reasoning
    effort (default 'none': thinking costs seconds). The hosts pin who serves the model on OpenRouter, which
    matters: the same model can be ten times slower elsewhere, and 'openai/fast' is OpenAI's priority tier.
    Pass fake=callable(system, text, image) -> iterable of text chunks to run without a network."""

    def __init__(self, spec, max_tokens=300, fake=None):
        self.name, effort, hosts = (spec.split('@') + ['', ''])[:3]
        self.effort, self.max_tokens, self.fake = effort or 'none', max_tokens, fake
        self.hosts = hosts.split('+') if hosts else None
        self.grid = 'gemini' in self.name                 # Gemini-family models answer on a 0-1000 grid
        url = os.environ.get('NANOSKYDIVE_BASE_URL') or 'https://openrouter.ai/api/v1'
        self.url = urllib.parse.urlsplit(url.rstrip('/'))
        self.conn, self.lock, self.last = None, threading.Lock(), {}

    def warm(self):
        """Open the TLS connection ahead of time, so the next request does not pay for the handshake."""
        with self.lock:
            if self.conn is None and not self.fake:
                kind = http.client.HTTPSConnection if self.url.scheme == 'https' else http.client.HTTPConnection
                conn = kind(self.url.netloc, timeout=60)
                try:
                    conn.connect()
                    self.conn = conn
                except OSError:
                    pass                                   # the real request will report the problem

    def _drop(self):
        """Give up on a half-read reply: close the connection and warm a fresh one in the background."""
        with self.lock:
            if self.conn is not None:
                self.conn.close()
            self.conn = None
        threading.Thread(target=self.warm, daemon=True).start()

    def stream(self, system, text, image=None, deadline=float('inf')):
        """Yield the reply as text deltas; any failure is a RuntimeError. Timing and usage of the call go to self.last."""
        self.last = {'model': self.name, 't_req': time.perf_counter()}
        if self.fake:
            for chunk in self.fake(system, text, image):
                self.last.setdefault('t_first', time.perf_counter())
                yield chunk
            self.last['t_end'] = time.perf_counter()
            return
        vendor = {'openrouter.ai': 'OPENROUTER_API_KEY', 'api.openai.com': 'OPENAI_API_KEY'}.get(self.url.hostname, 'NANOSKYDIVE_API_KEY')
        safe = self.url.scheme == 'https'                 # a vendor's key goes to that vendor only, and never in the clear
        key = (os.environ.get('NANOSKYDIVE_API_KEY') or safe and os.environ.get(vendor) or '').strip()
        if not key and safe:
            raise SystemExit(f'No API key. Put {vendor}=... in .env (see README).')
        content = [{'type': 'text', 'text': text}]
        if image:
            data = 'data:image/jpeg;base64,' + base64.b64encode(image).decode()
            content.append({'type': 'image_url', 'image_url': {'url': data, 'detail': 'high'}})
        body = {'model': self.name, 'stream': True, 'max_tokens': self.max_tokens,
                'messages': [{'role': 'system', 'content': system}, {'role': 'user', 'content': content}]}
        headers = {'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'}
        finished = False
        try:
            for attempt in (1, 2, 3):
                if self.url.hostname == 'openrouter.ai':
                    body.update(reasoning={'effort': self.effort}, usage={'include': True})
                    if self.hosts or self.name.startswith('openai/'):   # Azure rescales the image, so its coordinates are off
                        body['provider'] = {'only': self.hosts} if self.hosts else {'ignore': ['azure']}
                else:
                    body.update(reasoning_effort=self.effort, stream_options={'include_usage': True})
                self.warm()
                if self.conn is None:
                    raise RuntimeError(f'cannot connect to {self.url.netloc}')
                try:
                    self.conn.request('POST', self.url.path + '/chat/completions', json.dumps(body), headers)
                    resp = self.conn.getresponse()
                except (http.client.HTTPException, OSError) as error:   # a kept-alive connection can have gone stale
                    self.conn = None
                    if attempt == 3 or isinstance(error, TimeoutError):  # a timeout is not staleness: no paying twice
                        raise
                    continue
                if resp.status == 200:
                    break
                detail = resp.read().decode('utf-8', 'replace').replace(key or '\0', '<key>')[:300]
                if attempt < 3 and resp.status == 400 and self.effort == 'none' and 'reason' in detail.lower():
                    self.effort = 'low'                    # some models cannot switch reasoning off: use the least
                elif attempt < 3 and resp.status == 429:   # rate limited: wait as told, then ask again
                    wait = resp.getheader('Retry-After') or '1'
                    time.sleep(min(float(wait) if wait.replace('.', '', 1).isdigit() else 1, 10))
                else:
                    raise RuntimeError(f'{self.name}: HTTP {resp.status} {detail}')
            for raw in resp:
                if time.perf_counter() > deadline:         # a stalled reply must not hold the run past --max-seconds
                    raise RuntimeError(f'{self.name}: the time limit came mid-reply')
                if not raw.startswith(b'data:'):
                    continue
                if raw[5:].strip() == b'[DONE]':
                    self.last.setdefault('finish', 'stop')     # for servers that send no finish reason
                    continue
                try:
                    event = json.loads(raw[5:])
                except ValueError:
                    continue                               # a broken line in the stream is not worth a crash
                if event.get('error'):
                    raise RuntimeError(f"{self.name}: {str(event['error']).replace(key or chr(0), '<key>')[:300]}")
                if event.get('usage'):
                    self.last['usage'] = event['usage']
                for choice in event.get('choices') or ():
                    if choice.get('finish_reason'):
                        self.last['finish'] = choice['finish_reason']
                    piece = (choice.get('delta') or {}).get('content')
                    if piece:
                        self.last.setdefault('t_first', time.perf_counter())
                        yield piece
            if 'finish' not in self.last:                  # closed mid-reply: http.client calls that a normal end
                raise RuntimeError(f'{self.name}: the reply was cut off')
            finished = True
        except (http.client.HTTPException, OSError) as error:   # the network failed: a failure like an HTTP error
            raise RuntimeError(f'{self.name}: {error!r}') from error
        finally:
            self.last['t_end'] = time.perf_counter()
            if not finished:                               # the caller stopped reading early (or an error)
                self._drop()


def instruct_prompt(env):
    return f"""You direct a fast assistant that operates {env.world}. You see the current view as an image.
Write the next steps, one per line, and nothing else:
  do "step"          one concrete action on things visible now; name each target so it cannot be confused
                     (its label, colour, position). Several clicks in the same view can share one step.
  press KEY+KEY      a key or shortcut you can issue yourself, e.g. press enter
  type "text"        text typed into whatever has focus
  wait MS            pause, e.g. while an app opens
  say "text"         tell the user something (an answer, what you found)
  done "summary"     the task is complete, as the current view shows
Rules: never write coordinates. Write only steps you can justify from this view, at most 6; you will see the
new view afterwards. Prefer the keyboard when it is faster. If the task asks where something is, use
do "point at ...". If the view already shows the task is complete, reply with done only.
{env.help}"""


def decide_prompt(env, grid=False, max_cmds=12):
    w, h = (1000, 1000) if grid else env.size
    return f"""You operate {env.world} by writing commands, one per line, and nothing else.
There are no tools to call: a program reads your reply and runs each line the moment you finish it.
The image is the current view. Coordinates are {'on a 0-1000 grid over' if grid else 'pixels of'} this image, {w}x{h}, origin top-left.
  click X Y | double X Y | right X Y | move X Y       mouse actions at the centre of the target
  point X Y                                            show the user where something is, without clicking
  drag X1 Y1 X2 Y2                                     press at the first point, release at the second
  scroll X Y DY                                        scroll at a point; DY > 0 scrolls down
  type "text" | press KEY+KEY | wait MS                keyboard and pauses
  ok                                                   the instruction is now done
  fail "why"                                           the instruction cannot be done from this view
Rules: do exactly what the instruction says and nothing more, in at most {max_cmds} commands with no blank lines.
Never explain and never answer in prose. When you have written every command the instruction needs,
write ok as the last line of the same reply; the result is checked afterwards. Stop without ok only when
your next command depends on what the screen shows after these; you then get a new view. If the view
shows the instruction is already done, reply ok alone.
{env.help}"""


# ------------------------------------------------------------------------------------------- the loop
class Stop(Exception):
    """A limit was reached. (An environment stops a run, e.g. its kill switch, by raising InterruptedError.)"""


class Run:
    """One task: the log, the limits, and the two nested loops."""

    def __init__(self, env, instruct, decide, cfg):
        self.env, self.instruct, self.decide, self.cfg = env, instruct, decide, cfg
        self.t0, self.events, self.steps, self.cost, self.frames, self.failed = time.perf_counter(), [], 0, 0.0, 0, 0
        self.dir = None
        if cfg.out:
            os.makedirs(cfg.out, exist_ok=True)
            self.dir = tempfile.mkdtemp(prefix=time.strftime('%Y%m%d-%H%M%S') + f'-{cfg.env}-', dir=cfg.out)   # never shared by two runs
            if cfg.save_frames:
                os.mkdir(os.path.join(self.dir, 'frames'))
            self.file = open(os.path.join(self.dir, 'events.jsonl'), 'w')

    def log(self, kind, **fields):
        event = {'t': round(time.perf_counter() - self.t0, 4), 'type': kind, **fields}
        self.events.append(event)
        if self.dir:
            self.file.write(json.dumps(event, ensure_ascii=False) + '\n')
            self.file.flush()

    def look(self):
        self.limit()                                       # a run that only looks and talks must end too
        t = time.perf_counter()
        frame = self.env.observe()
        self.frames += 1
        if self.dir and self.cfg.save_frames:
            with open(os.path.join(self.dir, 'frames', f'{self.frames:05d}.jpg'), 'wb') as f:
                f.write(frame)
        truth = self.env.state() if hasattr(self.env, 'state') else None     # simulated worlds label every frame
        self.log('frame', i=self.frames, size=list(self.env.size), bytes=len(frame), ms=round((time.perf_counter() - t) * 1e3, 1), state=truth)
        return frame

    @contextlib.contextmanager
    def call(self, model, role, system, text, frame, past):
        """One model call: `with self.call(...) as reply` gives the lines of the reply as they arrive.

        A failed call is forgiven once: what ran, ran; `past` gets a note and the caller looks again. A second failure
        in a row, or any in a dry run (which never looks twice), ends the task, and main() reports it. Either way the
        call is logged: when it was sent, its first token, its end, what it cost. First the reply is given a moment to
        finish by itself, because one read to its end keeps the connection open and carries the token usage."""
        stream = model.stream(system, text, frame, self.t0 + self.cfg.max_seconds)
        try:
            yield lines(stream, self.cfg.dispatch == 'stream', model)
            self.failed = 0
        except RuntimeError as error:
            self.failed += 1
            if self.failed > 1 or getattr(self.env, 'dry', False):
                raise
            past.append(('(the model call failed)', f'error: {str(error)[:120]}'))
        finally:
            t = time.perf_counter()
            with contextlib.suppress(RuntimeError):        # an error in the unread tail changes nothing
                for _ in stream:
                    if time.perf_counter() - t > 0.2:
                        break
            stream.close()
            usage, at = model.last.get('usage') or {}, lambda k: round(model.last[k] - self.t0, 4) if k in model.last else None
            self.cost += usage.get('cost') or 0
            self.log('call', role=role, model=model.name, t_req=at('t_req'), t_first=at('t_first'), t_end=at('t_end'),
                     tokens_in=usage.get('prompt_tokens'), tokens_out=usage.get('completion_tokens'), cost=usage.get('cost'))

    def limit(self, acting=False):
        """Raise Stop when a limit is reached. Asked before every look and every action."""
        cfg, elapsed = self.cfg, time.perf_counter() - self.t0
        if (acting and self.steps >= cfg.max_steps) or elapsed > cfg.max_seconds or self.cost > cfg.max_cost:
            raise Stop(f'limit reached ({self.steps} actions, {elapsed:.0f}s, ${self.cost:.3f})')

    def execute(self, cmd, role):
        """Run one command in the environment. Every action passes through here, so the limits live here."""
        self.limit(acting=True)
        self.steps += 1
        verb, args = cmd
        t, feedback = time.perf_counter(), 'ok'
        if verb == 'wait':
            time.sleep(max(0, min(args[0], 5000)) / 1000)
        elif verb == 'say':
            print(f'  say: {args[0]}')
        else:
            feedback = self.env.act(verb, args) or 'ok'
        self.log('act', role=role, cmd=fmt(cmd), feedback=feedback, t_start=round(t - self.t0, 4))
        if not self.cfg.quiet:
            print(f'  {time.perf_counter() - self.t0:6.2f}s  {fmt(cmd)}' + ('' if feedback == 'ok' else f'   -> {feedback}'))
        return feedback

    def act_on(self, instruction, whole=False):
        """The fast loop: look, let the decision model write commands, run each line as it arrives.

        whole=True means nobody reviews the result (--instruct none): the look budget is the run's own,
        and an "ok" that follows actions is believed only on one more look."""
        env, model, cfg, did, start, empty, last = self.env, self.decide, self.cfg, [], self.steps, 0, ''
        for _ in range(cfg.max_steps if whole else cfg.max_looks):
            frame, n, verdict, before = self.look(), 0, None, len(did)
            text = f'Instruction: {instruction}\n'
            if did:
                text += 'Already executed for this instruction:\n' + ''.join(f'- {c} -> {f}\n' for c, f in did[-20:])
            with self.call(model, 'decide', decide_prompt(env, model.grid, cfg.max_cmds), text, frame, did) as reply:
                for line in reply:
                    cmd = parse(line, env.size, model.grid)
                    self.log('line', role='decide', raw=line, ok=cmd is not None and cmd[0] != 'error')
                    if cmd is None:
                        if n:                              # after commands, a blank line or stray words end the reply
                            verdict = 'ok' if line.strip().lower().startswith('ok') else None   # "okly", "ok angall"
                            break
                        continue
                    verb, args = cmd
                    if verb in ('ok', 'fail', 'done'):
                        verdict = f'fail: {args[0]}' if verb == 'fail' else 'ok'
                        break
                    if verb == 'error':
                        did.append((line.strip(), f'rejected: {args[0]}'))
                        break                              # like a miss: the rest was meant to follow it
                    if verb in ACTIONS:
                        feedback = self.execute(cmd, 'decide')
                        did.append((fmt(parse(line) if model.grid else cmd), feedback))   # a grid model sees its own numbers
                        n += 1
                        if n >= cfg.max_cmds or feedback.startswith('error'):
                            break
            last = f' ({did[-1][0]} -> {did[-1][1]})' if did and not whole else ''   # for the instruction model
            if env.done():
                return 'ok' + last
            if getattr(env, 'dry', False):
                return 'dry run: stopped after the first reply' + last     # another look would see the same view
            recheck = whole and cfg.verify and verdict == 'ok' and n   # no reviewer: an "ok" after actions needs a fresh look
            if verdict and not recheck:
                return verdict + last
            empty = 0 if len(did) > before else empty + 1
            if empty >= (2 if whole else 1):
                break                                      # nothing at all: up to the planner; alone, one more try
        ran = self.steps - start                           # not len(did): it also lists rejected lines and failed calls
        return (f'unconfirmed: ran {ran} commands, the result was not checked' if ran else 'fail: wrote no usable command') + last

    def run(self, task):
        """The slow loop: the instruction model looks, then says done or writes steps; a do step goes to the fast loop.
        By default (--lead decide) the fast loop goes first, on the task itself, and this loop reviews its work."""
        env, model, cfg = self.env, self.instruct, self.cfg
        self.log('start', task=task, env=cfg.env, instruct=model and model.name, decide=self.decide.name,
                 options={k: v for k, v in vars(cfg).items() if k != 'task'})   # every knob, to compare runs later
        if hasattr(env, 'reset'):
            env.reset(task)                                # simulated worlds start over and read their goal
        if model is None:                                  # --instruct none: the task itself is the instruction
            return self.act_on(task, whole=True)
        history, idle = [], 0
        if cfg.lead == 'decide':                           # act first on the task itself; the instruction model reviews
            history.append((f'do {json.dumps(task, ensure_ascii=False)}', self.act_on(task)))
            if env.done():
                return 'done: the environment reports success'
        while True:
            frame, acted = self.look(), False
            text = f'Task: {task}\n'
            if history:
                text += 'Steps so far:\n' + ''.join(f'- {c} -> {f}\n' for c, f in history[-20:])
            with self.call(model, 'instruct', instruct_prompt(env), text, frame, history) as reply:
                for line in reply:
                    cmd = parse(line)
                    self.log('line', role='instruct', raw=line, ok=cmd is not None)
                    if cmd is None:
                        continue
                    verb, args = cmd
                    if verb == 'done':
                        if acted and cfg.verify:
                            break                          # believe "done" only on a view taken after the actions
                        return f'done: {args[0]}'
                    ran = self.steps
                    if verb == 'do':
                        if not cfg.quiet:
                            print(f'  {time.perf_counter() - self.t0:6.2f}s  do {args[0]!r}')
                        feedback = self.act_on(args[0])
                    elif verb in DIRECT:
                        feedback = self.execute(cmd, 'instruct')
                    else:
                        continue
                    history.append((fmt(cmd), feedback))
                    acted = acted or (verb != 'say' and self.steps > ran)   # only a command that ran changes the view
                    if env.done():
                        return 'done: the environment reports success'
                    if not feedback.startswith('ok'):
                        break                              # something went wrong: plan again from a fresh view
            idle = 0 if acted else idle + 1
            if getattr(env, 'dry', False):
                return 'dry run: stopped after the first plan'
            if idle >= 2:
                return 'stuck: two plans in a row ran no command'

    def finish(self, status):
        acts = [e for e in self.events if e['type'] == 'act']
        calls = [e for e in self.events if e['type'] == 'call']
        ttft = sorted(e['t_first'] - e['t_req'] for e in calls if e['role'] == 'decide' and e['t_first'] is not None) or [0]
        summary = {'status': status, 'success': self.env.done(), 'wall_s': round(time.perf_counter() - self.t0, 2),
                   'actions': len(acts), 'first_action_s': acts[0]['t_start'] if acts else None,
                   'looks': sum(e['role'] == 'decide' for e in calls), 'plans': sum(e['role'] == 'instruct' for e in calls),
                   'decide_ttft_median_s': round(ttft[len(ttft) // 2], 3), 'cost_usd': round(self.cost, 5),
                   'unpriced_calls': sum(e['cost'] is None for e in calls), 'dir': self.dir}   # cut short, or no cost sent
        self.log('end', **summary)
        if self.dir:
            self.file.close()
        return summary


def load_env_file():
    path = os.path.join(HERE, '.env')                      # this project's file only, never another directory's
    if os.path.exists(path):
        for line in open(path):
            name, eq, value = line.strip().removeprefix('export ').partition('=')
            if eq and not name.startswith('#'):
                os.environ.setdefault(name.strip(), value.strip().strip('"\''))


def make_env(cfg):
    """--env NAME is the class Name in NAME.py, imported only when asked for (playground.py lives in demo/)."""
    sys.path.append(os.path.join(HERE, 'demo'))
    return getattr(__import__(cfg.env), cfg.env.capitalize())(cfg)


def options(argv=None):
    """The command line, parsed. bench.py calls this too, so the defaults live in one place."""
    ap = argparse.ArgumentParser(description='NanoSkydive: a nano version of OpenAI Skydive', epilog='With no task, NanoSkydive reads tasks from a prompt.')
    ap.add_argument('task', nargs='*', help='what to do, in plain words')
    ap.add_argument('--env', default='desktop', choices=['desktop', 'robot', 'targets', 'playground'])
    ap.add_argument('--instruct', default='openai/gpt-6.1-terra@none@openai/fast', help="instruction model, or 'none' for one model")
    ap.add_argument('--decide', default='openai/gpt-6.1-terra@none@openai/fast', help='decision model')
    ap.add_argument('--lead', default='decide', choices=['decide', 'instruct'],
                    help='who moves first: the decision model acts at once and the instruction model reviews (quick), or the instruction model plans first (careful)')
    ap.add_argument('--live', action='store_true', help='desktop: really post mouse and keyboard input')
    ap.add_argument('--app', help='desktop, macOS: bring this app to the front and refuse to act in any other; without --region the models see only its front window')
    ap.add_argument('--region', help='desktop: X,Y,W,H in screen points; see and act only inside it')
    ap.add_argument('--max-side', type=int, default=1280, help='longest side of the image sent to the models')
    ap.add_argument('--dispatch', default='stream', choices=['stream', 'turn'], help='run each line as it arrives, or after the whole reply')
    ap.add_argument('--no-verify', dest='verify', action='store_false', help='accept "done" without a fresh look')
    ap.add_argument('--max-steps', type=int, default=40)
    ap.add_argument('--max-seconds', type=float, default=120)
    ap.add_argument('--max-cost', type=float, default=0.50, help='US dollars per task')
    ap.add_argument('--max-looks', type=int, default=6, help='decision-model looks per instruction before the instruction model steps in')
    ap.add_argument('--max-cmds', type=int, default=12, help='commands taken from one decision reply')
    ap.add_argument('--save-frames', action='store_true', help='keep every frame the models saw (private on a real desktop)')
    ap.add_argument('--out', default=os.path.join(HERE, 'runs'), help="where run logs go (default: runs/ beside nano.py); '' for none")
    ap.add_argument('--seed', type=int, default=0)
    ap.add_argument('--set', action='append', default=[], metavar='KEY=VALUE', help='an option for the environment, e.g. --set mode=one')
    ap.add_argument('--quiet', action='store_true')
    cfg = ap.parse_args(argv)
    for item in cfg.set:
        name, _, value = item.partition('=')
        setattr(cfg, name, int(value) if value.lstrip('-').isdigit() else value)
    return cfg


def main(argv=None):
    cfg = options(argv)
    load_env_file()
    instruct = None if cfg.instruct == 'none' else Model(cfg.instruct, max_tokens=400)
    decide = Model(cfg.decide, max_tokens=200)
    for model in (instruct, decide):
        if model:
            threading.Thread(target=model.warm, daemon=True).start()
    env = make_env(cfg)
    tasks = [' '.join(cfg.task)] if cfg.task else iter(lambda: input('nanoskydive> ').strip(), None)   # till quit, exit, q, ctrl+d
    summary = None
    try:
        for task in tasks:
            if task.lower() in ('quit', 'exit', 'q'):       # leaving must never become a task for a live desktop
                break
            if not task:
                continue
            run = Run(env, instruct, decide, cfg)
            try:
                status = run.run(task)
            except (Stop, InterruptedError) as stop:
                status = f'stopped: {stop}'
            except KeyboardInterrupt:
                status = 'stopped: interrupted'
            except (RuntimeError, OSError) as error:        # the endpoint refused or the network failed: this task ends, the session lives
                status = f'error: {error}'
            summary = run.finish(status)
            first, unpriced = summary['first_action_s'], summary['unpriced_calls']
            print(f"{status}\n  {summary['actions']} actions in {summary['wall_s']}s" + (f', first after {first:.2f}s' if first is not None else '') +
                  f" | {summary['looks']} looks (first token {summary['decide_ttft_median_s']}s), {summary['plans']} plans | ${summary['cost_usd']}"
                  + (f' (+{unpriced} calls without a price)' if unpriced else '')
                  + (f" | success: {summary['success']}" if summary['success'] is not None else ''))
    except (EOFError, KeyboardInterrupt):
        print()
    finally:
        env.close()
    return summary


if __name__ == '__main__':
    main()

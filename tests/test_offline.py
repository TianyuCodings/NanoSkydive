"""Offline tests: no screen, no key, no network. The models are fakes; the HTTP tests talk to a server on 127.0.0.1.

    uv run --extra dev pytest tests/test_offline.py

Several rows are regression tests for defects found in review; each is named after the behaviour it pins.
Nothing in this file tests desktop.py: its guards have no offline test yet.
"""
import contextlib, functools, http.server, itertools, json, os, socket, sys, threading, types

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))    # the flat files live one level up
import nano
from targets import Targets

SIZE, KEY = (1280, 800), 'not-a-real-key-0123456789abcdef'

# ------------------------------------------------------------------------------------------- parse and fmt
WRITTEN = [                                               # (the command, the ways a model may write it); None: prose, never a command
    (('click', [10, 20]), ['click 10 20', '- click 10 20', '* click 10 20', '> click 10 20', '3. click 10 20', '3) click 10 20', '`click 10 20`',
                           '- `Click(10, 20)`', 'click: 10, 20', 'click x=10 y=20', '  CLICK 10.4 19.6\r', 'left_click 10 20', 'tap 10 20']),
    (('double', [10, 20]), ['double 10 20', 'double_click 10 20', 'doubleclick(10, 20)']),
    (('right', [10, 20]), ['right 10 20', 'right_click 10 20', 'rightclick 10 20']),
    (('move', [10, 20]), ['move 10 20', 'hover 10 20', 'mouse_move 10 20']), (('point', [10, 20]), ['point 10 20']),
    (('drag', [1, 2, 3, 4]), ['drag 1 2 3 4', 'drag 1 2 to 3 4', 'drag (1, 2) (3, 4)']),
    (('scroll', [10, 20, -3]), ['scroll 10 20 -3', 'scroll(10, 20, -3)']), (('wait', [250]), ['wait 250', 'sleep 250ms']),
    (('type', ['hello']), ['type "hello"', 'type “hello”', 'write("hello")', 'type "hello" into the search box',
                           'type "hello']),                # a quote that never closes is forgiven
    (('type', ['C:\\Users\\me']), ['type "C:\\Users\\me" into the path box']), (('type', ['echo "hi"']), ['type "echo "hi""']),   # not JSON
    (('type', ['a "b"\n\\c é']), ['type "a \\"b\\"\\n\\\\c é"', 'type "a \\"b\\"\\n\\\\c \\u00e9"']),          # JSON escapes
    (('press', ['cmd', 'space']), ['press cmd+space', 'press Command + Space', 'hotkey("cmd+space")', 'key meta+spacebar']),
    (('press', ['enter']), ['press Return', 'keypress ENTER', "press 'enter'"]),
    (('press', ['ctrl', 'alt', 'pagedown']), ['press Control+Option+PgDn', 'press ctrl+opt+page_down']),
    (('press', ['f5']), ['press F5']), (('press', ['a']), ['press A']),
    (('ok', []), ['ok', 'OK.', '- ok', '`ok`']), (('fail', ['no such button']), ['fail "no such button"', 'fail: “no such button”']),
    (('fail', ['']), ['fail', 'fail.']), (('do', ['click the blue "Send" button']), ['do "click the blue \\"Send\\" button"']),
    (('say', ['it is 84']), ['say "it is 84"']), (('done', ['sent']), ['done "sent"', 'finish "sent"']), (('done', ['']), ['done', 'Done.', 'done!']),
    (None, ['Click the 3rd button', 'Type the query into the box', 'ok then I will click', 'I will click 10 20', 'Press the Enter key',
            'wait 2 seconds', 'Scroll down a little', 'click 10', 'type hello', 'done with step 1', 'Step 1: click 10 20', 'okay', '```', '', '   ',
            'Text "Send" is visible', 'press tab x 3', 'press up up up', 'scroll 640 400 up 3']),
]


@pytest.mark.parametrize('cmd, line', [(cmd, line) for cmd, ways in WRITTEN for line in ways] + [
    (('press', ['+']), 'press +'), (('type', ['他说“你好”']), 'type "他说“你好”"')])     # the plus key; curly quotes inside the text
def test_parse_reads_what_models_write_and_fmt_writes_it_back(cmd, line):
    assert nano.parse(line, SIZE) == cmd and (cmd is None or nano.parse(nano.fmt(cmd), SIZE) == cmd)


def test_parse_checks_and_converts_coordinates():
    for line in ('click 1281 5', 'click 5 801', 'click -1 5', 'drag 5 5 1300 5', 'scroll 2000 5 3', 'click 3 313 0', 'drag 1 2 3 4 5'):
        verb, (why,) = nano.parse(line, SIZE)
        assert verb == 'error' and why                    # outside the image: the reason is fed back to the model
    assert nano.parse('click 1280 800', SIZE) == ('click', [1279, 799])             # the far edge lands on the last pixel
    assert nano.parse('click 5000 5') == ('click', [5000, 5])                       # no size given: nothing to check against
    grid = lambda line: nano.parse(line, SIZE, grid=True)                           # Gemini-family: numbers on a 0-1000 grid
    assert grid('click 500 500') == ('click', [640, 400]) and grid('drag 0 0 1000 1000') == ('drag', [0, 0, 1279, 799])
    assert grid('scroll 500 250 3') == ('scroll', [640, 200, 3]) and grid('wait 2000') == ('wait', [2000])   # not coordinates
    assert grid('click 1001 5') == ('error', ['click: (1001, 5) is outside the 1000x1000 image'])               # its own numbers, its own grid


# ------------------------------------------------------------------------------------------- lines
def test_lines_are_whole_wherever_the_deltas_are_cut():
    reply = 'click 10 20\ntype "a b"\n\nclick 30 4'
    whole, cut = (types.SimpleNamespace(last={'finish': reason}) for reason in ('stop', 'length'))
    for size in range(1, len(reply) + 1):                 # deltas of every length, so a cut falls at every position
        deltas = [reply[i:i + size] for i in range(0, len(reply), size)]
        for streaming in (True, False):
            assert list(nano.lines(deltas, streaming, whole)) == reply.split('\n')
            assert list(nano.lines(deltas, streaming, cut)) == reply.split('\n')[:-1]     # max_tokens hit: the last line is a stump


@pytest.mark.parametrize('streaming, order', [(True, ['in', 'in', 'click 10 20', 'in', 'type "x"', 'in', 'ok']),
                                              (False, ['in', 'in', 'in', 'in', 'click 10 20', 'type "x"', 'ok'])])   # the "turn" setting
def test_lines_come_out_the_moment_their_newline_arrives(streaming, order):
    log = []
    def deltas():
        for delta in ('cli', 'ck 10 20\nty', 'pe "x"\n', 'ok'):
            log.append('in')
            yield delta
    for line in nano.lines(deltas(), streaming):
        log.append(line)
    assert log == order


# ------------------------------------------------------------------------------------------- the loops, with fake models
def world(blind=False, dry=False, **over):
    """A small Targets canvas (three circles, all visible) and the options a Run reads, fixed here so no test moves with a default.
    blind: it cannot tell when the task is done, like the desktop. dry: nothing really happens, like the desktop without --live."""
    cfg = types.SimpleNamespace(env='targets', out='', save_frames=False, quiet=True, dispatch='stream', verify=True, lead='instruct',
                                max_steps=40, max_seconds=120, max_cost=0.5, max_looks=3, max_cmds=6, max_side=320, n=3, mode='all', seed=0)
    vars(cfg).update(over)
    env = Targets(cfg)
    if blind:
        env.done = lambda: None
    if dry:
        env.dry, env.act = True, lambda verb, args: 'ok (dry run)'
    return cfg, env


def fake(*replies):
    """A model with scripted replies, one per call, the last one repeated; an exception in the script is a failed call.
    It keeps what it was asked in .asked; every call costs $0.001, and thirty calls are a runaway."""
    script, asked = itertools.chain(replies, itertools.repeat(replies[-1])), []
    def reply(system, text, image):
        asked.append(text)
        assert len(asked) < 30, 'thirty calls later the run is still going'
        model.last['usage'] = {'cost': 0.001}
        if isinstance(reply := next(script), Exception):
            raise reply
        return reply.splitlines(keepends=True)            # one delta per line; an empty reply has none
    model = nano.Model('fake/model', fake=reply)
    model.asked = asked
    return model


C1, C2, C3 = ('click %d %d\n' % at for at in world()[1].at)                           # a hit on each circle of world()
ALL, MISS, STEP, TALK = C1 + C2 + C3, 'click 0 0\n', 'do "click circle 1"\n', 'I will click the first circle now.\nClick the 3rd button\n'
FAIL = RuntimeError('fake/model: HTTP 502')
RULES = [   # what the row shows, world options, plans (None: one model), decision replies -> how it ends, commands run, model calls
    ('one reply can do the whole task', {}, None, [ALL + 'ok\n'], 'ok', 3, 1),
    ('one circle visible at a time: a look per click', {'mode': 'one'}, None, [C1, C2, C3], 'ok', 3, 3),
    ('a reply is cut after max_cmds commands', {'max_cmds': 2}, None, [ALL, C3], 'ok', 3, 2),
    ('a reply is cut at a blank line', {}, None, [C1 + '\n' + C2, C2 + C3], 'ok', 3, 2),
    ('a miss ends the batch and the model looks again', {}, None, [MISS + ALL, ALL], 'ok', 4, 2),
    ('"ok" after actions is believed only on a fresh look', {}, None, [C1 + 'ok\n', 'ok\n'], 'ok', 1, 2),
    ('... unless --no-verify', {'verify': False}, None, [C1 + 'ok\n'], 'ok', 1, 1),
    ('the model gives up', {}, None, ['fail "no circles here"\n'], 'fail: no circles here', 0, 1),
    ('a model that only talks gets one more look, then the task ends', {}, None, [TALK], 'fail', 0, 2),
    ('an empty reply is a look too', {}, None, [''], 'fail', 0, 2),
    ('a failed call is forgiven once: the model looks again', {}, None, [FAIL, ALL], 'ok', 3, 2),
    ('two failed calls in a row end the task', {}, None, [FAIL], 'RuntimeError', 0, 2),
    ('max_steps raises Stop', {'max_steps': 2}, None, [ALL], 'Stop', 2, 1),
    ('max_seconds raises Stop', {'max_seconds': 0}, None, [C1], 'Stop', 0, None),
    ('max_cost raises Stop', {'max_cost': 0.0015, 'mode': 'one'}, None, [C1, C2, C3], 'Stop', 2, None),
    ('two models: env.done() ends the run', {}, [STEP], [ALL], 'done', 3, 2),
    ('"done" after actions needs a fresh look too', {'blind': True}, [STEP + 'done "early"\n', 'done "seen"\n'], [C1 + 'ok\n'], 'done: seen', 1, 3),
    ('... unless --no-verify', {'blind': True, 'verify': False}, [STEP + 'done "early"\n'], [C1 + 'ok\n'], 'done: early', 1, 2),
    ('a failed step is planned again from a fresh look', {}, [STEP + 'do "click circle 2"\n', 'do "all"\n'], [MISS, MISS, MISS, ALL], 'done', 6, 6),
    ('the decision model may lead, the other reviews', {'lead': 'decide', 'blind': True}, ['done "seen"\n'], [ALL + 'ok\n'], 'done: seen', 3, 2),
    ('max_looks 1: the planner confirms what ran', {'lead': 'decide', 'max_looks': 1, 'blind': True}, ['done "seen"\n'], [ALL], 'done: seen', 3, 2),
    ('the planner may pause and speak by itself', {'blind': True}, ['wait 1\nsay "hm"\ndone "early"\n', 'done "seen"\n'], [C1], 'done: seen', 2, 2),
    ('a dry run stops after the first plan', {'dry': True}, [STEP], [C1 + 'ok\n'], 'dry run', 1, 2),
    ('a dry run with the defaults: one reply on the task, one plan, one reply on its step', {'dry': True, 'lead': 'decide'}, [STEP], [C1], 'dry run', 2, 3),
    ('a dry run with one model: one look', {'dry': True}, None, [ALL + 'ok\n'], 'dry run', 3, 1),
    ('a dry run ends at its first failed call, and says so', {'dry': True}, None, [FAIL], 'RuntimeError', 0, 1),
    ('a plan that is only talk: stuck', {}, [TALK], [TALK], 'stuck', 0, 2),
    ('plans whose steps run nothing: stuck after two', {}, [STEP], ['fail "no circles"\n'], 'stuck', 0, 4),
    ('a rejected command ends the reply: the "ok" after it is not believed', {}, None, ['click 9999 5\nok\n', 'fail "far"\n'], 'fail: far', 0, 2),
    ('"wait 5-10" reads as wait -10, which is no wait at all', {}, None, ['wait 5-10\n' + ALL], 'ok', 4, 1),
    ('lead=decide: a world that reports success needs no review', {'lead': 'decide'}, ['done "seen"\n'], [ALL], 'done', 3, 1),
    ('"done" right after say needs no fresh look: talk changes nothing', {'blind': True}, ['say "hi"\ndone "said"\n'], [C1], 'done', 1, 1),
]


@pytest.mark.parametrize('shows, over, plans, replies, status, steps, calls', RULES)
def test_the_rules_of_the_loops(shows, over, plans, replies, status, steps, calls):
    cfg, env = world(**over)
    run = nano.Run(env, plans and fake(*plans), fake(*replies), cfg)
    try:
        ended = run.run('click the circles in order')
    except (nano.Stop, RuntimeError) as stop:
        ended = type(stop).__name__
    summary = run.finish(ended)
    assert ended.startswith(status) and steps in (summary['actions'], None)
    assert calls is None or run.frames == summary['looks'] + summary['plans'] == calls   # every look is one model call


def test_each_model_is_told_what_happened_so_far():
    cfg, env = world(blind=True)
    planner, clicker = fake(STEP, 'done "enough"\n'), fake(MISS + C1, 'click 99999 5\n', 'fail "it moved"\n')
    assert nano.Run(env, planner, clicker, cfg).run('click the circles in order') == 'done: enough'
    assert 'click 0 0' in clicker.asked[1] and 'missed' in clicker.asked[1]          # a command, and what the world said to it
    assert 'click 99999 5' in clicker.asked[2]                                       # a line that was rejected
    assert 'click circle 1' in planner.asked[1] and 'it moved' in planner.asked[1]   # a step, and how it ended


def test_a_grid_model_sees_its_own_numbers_and_a_rejected_line_is_logged_as_one():
    cfg, env = world(blind=True)
    clicker = fake('move 500 500\nclick 2000 5\n', 'fail "enough"\n')
    clicker.grid = True                                   # it writes 0-1000 on both axes, whatever the image
    run = nano.Run(env, None, clicker, cfg)
    assert run.run('click the circles') == 'fail: enough' and '- move 500 500 -> ok' in clicker.asked[1]
    assert [e['ok'] for e in run.events if e['type'] == 'line'] == [True, False, True]


@pytest.mark.parametrize('dispatch, planned, seen', [('stream', [0, 2], [0, 1, 2]), ('turn', [0, 0], [0, 0, 2])])
def test_commands_run_while_the_models_are_still_writing(tmp_path, dispatch, planned, seen):
    cfg, env = world(dispatch=dispatch, out=str(tmp_path), save_frames=True)
    wrote = {'plan': [], 'decide': []}                    # how many commands had already run each time a model wrote a line
    def plan(system, text, image):
        for step in ('circles 1 and 2', 'circle 3'):
            wrote['plan'].append(run.steps)
            yield f'do "click {step}"\n'
    def decide(system, text, image):
        for click in ((C1, C2) if 'circles 1 and 2' in text else (C3,)):
            wrote['decide'].append(run.steps)
            yield click
        yield 'ok\n'
    run = nano.Run(env, nano.Model('fake/instruct', fake=plan), nano.Model('fake/decide', fake=decide), cfg)
    summary = run.finish(run.run('click the circles'))
    assert wrote == {'plan': planned, 'decide': seen}     # streamed: step 2 was still unwritten when step 1 had been carried out
    assert (summary['plans'], summary['looks'], summary['actions'], summary['success']) == (1, 2, 3, True)
    with open(os.path.join(run.dir, 'events.jsonl')) as f:                           # the run log is the research hook
        assert [json.loads(line) for line in f] == run.events
    assert [e['state']['hit'] for e in run.events if e['type'] == 'frame'] == [0, 0, 2]          # and every frame carries the truth
    assert run.events[0]['options']['dispatch'] == dispatch                         # and the start, every option of the run
    saved = [os.path.getsize(os.path.join(run.dir, 'frames', name)) for name in sorted(os.listdir(os.path.join(run.dir, 'frames')))]
    assert saved == [e['bytes'] for e in run.events if e['type'] == 'frame'] and len(saved) == 3     # every image a model saw


def test_every_run_gets_its_own_directory(tmp_path):
    cfg, env = world(out=str(tmp_path))
    first, second = nano.Run(env, None, fake(C1), cfg), nano.Run(env, None, fake(C1), cfg)
    assert first.finish('unused')['dir'] != second.finish('unused')['dir']


# ------------------------------------------------------------------------------------------- Model.stream over HTTP
def sse(*pieces, usage={'cost': 0}, error=None):
    """One streamed chat completion as bytes: keep-alive comments, text deltas, then the finish reason and usage, or an error."""
    events = [{'choices': [{'delta': {'content': piece}}]} for piece in pieces]
    events += [{'error': {'message': error}}] if error else [{'choices': [{'delta': {}, 'finish_reason': 'stop'}]}, {'choices': [], 'usage': usage}]
    return b''.join(b': OPENROUTER PROCESSING\n\ndata: ' + json.dumps(event).encode() + b'\n\n' for event in events) + b'data: [DONE]\n\n'


@pytest.fixture
def api(monkeypatch):
    """A fake chat-completions endpoint on 127.0.0.1. Set api.reply(body) -> (status, bytes); what was asked is in api.requests."""
    class Endpoint(http.server.BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'                     # keep the connection open between requests, as the real one does

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            server.requests.append(body | {'peer': self.client_address, 'auth': self.headers['Authorization']})
            status, payload = server.reply(body)
            self.send_response(status)
            self.send_header('Content-Length', str(len(payload)))
            self.send_header('Retry-After', '0')           # read only after a 429: try again at once
            self.end_headers()
            self.wfile.write(payload)

    with http.server.ThreadingHTTPServer(('127.0.0.1', 0), Endpoint) as server:
        server.requests, server.reply = [], lambda body: (200, sse('ok'))
        threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True).start()
        monkeypatch.setenv('NANOSKYDIVE_BASE_URL', f'http://127.0.0.1:{server.server_port}/v1')
        monkeypatch.setenv('NANOSKYDIVE_API_KEY', KEY)
        monkeypatch.setattr(nano, 'load_env_file', lambda: None)                     # the real .env stays out of this
        yield server
        server.shutdown()


def test_stream_reads_server_sent_events_and_keeps_the_connection(api):
    api.reply = lambda body: (200, sse('click 1', '0 20\n', 'ok', usage={'prompt_tokens': 7, 'completion_tokens': 3, 'cost': 0.25}))
    model = nano.Model('test/model')
    assert list(model.stream('system', 'user', b'jpeg')) == ['click 1', '0 20\n', 'ok']       # comments and [DONE] are not text
    assert model.last['finish'] == 'stop' and model.last['usage']['cost'] == 0.25
    assert model.last['t_req'] <= model.last['t_first'] <= model.last['t_end']
    assert ''.join(model.stream('system', 'user')) == 'click 10 20\nok'
    first, second = api.requests
    assert first['peer'] == second['peer'] and first['auth'] == f'Bearer {KEY}'                # one connection served both calls
    assert (first['model'], first['stream'], first['reasoning_effort']) == ('test/model', True, 'none')
    assert [part['type'] for part in first['messages'][1]['content']] == ['text', 'image_url']


def test_stream_recovers_from_a_reply_that_did_not_end_well(api):
    model = nano.Model('test/model')
    api.reply = lambda body: (200, sse('click 1 2\n', 'click 3 4\n'))
    stream = model.stream('system', 'user')
    assert next(stream) == 'click 1 2\n'
    stream.close()                                        # the caller stops reading, as after a miss: the connection is dropped
    api.reply = lambda body: (200, sse('click 1 2\n', error='upstream died'))
    with pytest.raises(RuntimeError, match='upstream died'):
        list(model.stream('system', 'user'))              # an error event in the stream raises, and drops the connection too
    api.reply = lambda body: (200, sse('ok'))
    assert list(model.stream('system', 'user')) == ['ok']
    assert len({request['peer'] for request in api.requests}) == 3                # so each call had to open its own connection


def test_a_reply_cut_off_or_past_the_time_limit_is_a_failed_call(api):
    piece = b'data: ' + json.dumps({'choices': [{'delta': {'content': 'click 1 2\nclick 3'}}]}).encode() + b'\n\n'
    model, got = nano.Model('test/model'), []
    api.reply = lambda body: (200, piece)                 # no finish reason, no [DONE]: the server went away mid-line
    with pytest.raises(RuntimeError, match='cut off'):
        got.extend(nano.lines(model.stream('system', 'user'), True, model))
    assert got == ['click 1 2']                           # the stump "click 3" never runs
    api.reply = lambda body: (200, piece + b'data: [DONE]\n\n')                      # [DONE] alone is a proper end
    assert list(nano.lines(model.stream('system', 'user'), True, model)) == ['click 1 2', 'click 3']
    with pytest.raises(RuntimeError, match='time limit'):  # a stalled reply ends; then the run's own limit stops the task
        list(model.stream('system', 'user', None, deadline=0))


@pytest.mark.parametrize('answer', [b'<html>502 Bad Gateway</html>\r\n',             # not HTTP at all
                                    b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n80\r\ndata: {"choices": []}\n'])   # cut inside a chunk
def test_a_network_failure_is_a_failed_call_not_a_crash(monkeypatch, answer):
    with socket.create_server(('127.0.0.1', 0)) as server:
        def serve():
            with contextlib.suppress(OSError):
                while True:
                    conn, _ = server.accept()
                    conn.recv(1 << 16), conn.sendall(answer), conn.close()
        threading.Thread(target=serve, daemon=True).start()
        monkeypatch.setenv('NANOSKYDIVE_BASE_URL', f'http://127.0.0.1:{server.getsockname()[1]}/v1')
        with pytest.raises(RuntimeError):                 # the kind of failure the loops forgive once and main() reports
            list(nano.Model('test/model').stream('system', 'user'))


def test_stream_asks_again_after_a_refused_setting_or_a_rate_limit(api):
    api.reply = lambda body: (200, sse('ok')) if body['reasoning_effort'] != 'none' else (400, b'{"error": "reasoning is mandatory"}')
    model = nano.Model('test/thinker')                    # it cannot switch reasoning off: the least effort is used, and remembered
    assert list(model.stream('system', 'user')) == list(model.stream('system', 'user')) == ['ok']
    assert [request['reasoning_effort'] for request in api.requests] == ['none', 'low', 'low']
    answers = iter([(429, b'slow down'), (200, sse('ok'))])                          # rate limited: wait as told (0 s here), ask again
    api.reply = lambda body: next(answers)
    assert list(model.stream('system', 'user')) == ['ok'] and len(api.requests) == 5


@pytest.mark.parametrize('status, key', [
    (401, KEY), (200, KEY), (401, KEY + '\n')])         # an HTTP error body, an error event, a key with a stray newline
def test_stream_errors_never_show_the_key(api, monkeypatch, status, key):
    monkeypatch.setenv('NANOSKYDIVE_API_KEY', key)
    echo = f'no credit left on {KEY}'                     # a server that repeats the key it was given
    api.reply = lambda body: (status, sse(error=echo) if status == 200 else json.dumps({'error': echo}).encode())
    with pytest.raises(Exception) as error:
        list(nano.Model('test/model').stream('system', 'user'))
    assert 'no credit' in str(error.value) and KEY not in str(error.value)


def test_a_vendor_key_goes_to_that_vendor_only(api, monkeypatch):
    monkeypatch.delenv('NANOSKYDIVE_API_KEY')
    monkeypatch.delenv('OPENROUTER_API_KEY', raising=False)
    monkeypatch.setenv('OPENAI_API_KEY', KEY)             # the only key around, and this endpoint is not OpenAI
    with contextlib.suppress(SystemExit):                 # "no key for this endpoint" would be an honest answer too
        list(nano.Model('test/model').stream('system', 'user'))
    assert not any(KEY in request['auth'] for request in api.requests)


def test_with_no_key_nano_names_the_one_to_set(monkeypatch):
    monkeypatch.setenv('NANOSKYDIVE_BASE_URL', 'https://example.invalid/v1/')
    monkeypatch.delenv('NANOSKYDIVE_API_KEY', raising=False)
    model = nano.Model('test/model')
    with pytest.raises(SystemExit, match='NANOSKYDIVE_API_KEY'):                   # an OpenRouter key would not help here
        next(model.stream('system', 'user'))
    assert model.url.path == '/v1'                        # a trailing slash would make //chat/completions


def test_run_logs_go_beside_nano_py_wherever_it_is_started(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    assert nano.options([]).out == os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'runs')


@pytest.mark.parametrize('word', ['quit', 'Exit', 'q'])
def test_leaving_the_prompt_is_never_a_task(api, monkeypatch, word):
    monkeypatch.setattr('builtins.input', lambda prompt: word)
    assert nano.main(['--env', 'targets', '--out', '', '--quiet']) is None and not api.requests


@pytest.mark.parametrize('status, says', [(200, 'stopped: the pointer is in a screen corner'), (502, 'HTTP 502')])
def test_main_ends_the_task_when_the_world_or_a_model_gives_up(api, monkeypatch, capsys, status, says):
    def corner(self, verb, args):
        raise InterruptedError('the pointer is in a screen corner')                 # what the desktop's kill switch raises
    monkeypatch.setattr(Targets, 'act', corner)
    api.reply = lambda body: (status, sse('click 5 5\n', 'ok', usage={'cost': 0.002}))
    summary = nano.main(['--env', 'targets', '--instruct', 'none', '--out', '', '--quiet', 'click the circles in order'])
    assert says in summary['status'] and says in capsys.readouterr().out
    assert (summary['actions'], summary['cost_usd']) == (0, 0.002 * (status == 200))            # the reply was still read to its end
    assert summary['unpriced_calls'] == 2 * (status == 502)                         # two failed calls, and no price for them

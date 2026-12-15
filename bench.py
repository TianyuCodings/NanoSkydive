#!/usr/bin/env python3
"""bench: how fast is a decision model in the real loop, and does it hit? One repeatable table per machine.

For every model and image size, two tasks on the synthetic screen of targets.py, a few times each:

    all   eight numbered circles are visible at once, so one look can carry several clicks (the best case)
    one   only the next circle is visible, so every click needs its own look (a reaction test)

    uv run bench.py --models openai/gpt-6.1-terra@none@openai/fast,anthropic/claude-haiku-5.5 --repeats 3
    uv run bench.py --models fake                  # no network: a perfect model, shows what the loop itself costs

Seconds per click is wall time over hits, so misses and wasted looks count against a model. The rows also land in
runs/bench-<time>.json. A model is named as in nano.py ('vendor/model', 'vendor/model@effort@host').
"""
import argparse, json, os, statistics, time

import nano
from targets import Targets

TASK = 'click the circles in order'


def perfect(env):
    """A scripted stand-in for a model: it clicks every circle that is visible, exactly, with no delay."""
    def reply(system, text, image):
        shown = env.at[env.hit:env.hit + 1] if env.mode == 'one' else env.at[env.hit:]
        yield ''.join(f'click {x} {y}\n' for x, y in shown[:6]) + 'ok\n'
    return reply


def once(spec, model, cfg):
    """One task from start to finish -> what happened, with the time to first token of every look."""
    env = Targets(cfg)
    if spec == 'fake':
        model = nano.Model('fake', fake=perfect(env))
    run, t = nano.Run(env, None, model, cfg), time.perf_counter()
    try:
        status = run.run(TASK)
    except (nano.Stop, InterruptedError) as stop:
        status = f'stopped: {stop}'
    except (RuntimeError, OSError) as error:                # the endpoint refused or the network failed: keep benchmarking
        status = f'error: {error}'[:200]
    seconds, summary = time.perf_counter() - t, run.finish(status)
    calls = [e for e in run.events if e['type'] == 'call' and e['t_first'] is not None]
    return {'hits': env.hit, 'misses': env.misses, 'seconds': seconds, 'looks': summary['looks'], 'status': status,
            'first_action_s': summary['first_action_s'], 'cost': summary['cost_usd'], 'ttft': [e['t_first'] - e['t_req'] for e in calls]}


def bench(spec, side, mode, repeats, n):
    model = None if spec == 'fake' else nano.Model(spec, max_tokens=200)
    if model:
        model.warm()                                        # the handshake is not the model's fault: keep it out of the clock
    runs = []
    for seed in range(repeats):                             # the same layouts for every model, a new one per repeat
        cfg = nano.options(['--env', 'targets', '--instruct', 'none', '--out', '', '--quiet', '--max-seconds', '60', '--max-cost', '0.05',
                            '--max-side', str(side), '--seed', str(seed), '--set', f'mode={mode}', '--set', f'n={n}'])
        runs.append(once(spec, model, cfg))
    hits, seconds = sum(r['hits'] for r in runs), sum(r['seconds'] for r in runs)
    ttft = [t for r in runs for t in r['ttft']]
    firsts = [r['first_action_s'] for r in runs if r['first_action_s'] is not None]
    return {'model': spec, 'side': side, 'task': mode, 'runs': repeats, 'hits': hits, 'misses': sum(r['misses'] for r in runs),
            'wanted': repeats * n, 'looks': sum(r['looks'] for r in runs), 'seconds': round(seconds, 2),
            's_per_click': round(seconds / hits, 3) if hits else None, 'clicks_per_min': round(60 * hits / seconds) if hits and seconds else 0,
            'first_token_ms': round(statistics.median(ttft) * 1e3) if ttft else None,
            'first_action_ms': round(statistics.median(firsts) * 1e3) if firsts else None,
            'cost_usd': round(sum(r['cost'] for r in runs), 5), 'problems': sorted({r['status'] for r in runs if r['status'] != 'ok'})}


def main():
    ap = argparse.ArgumentParser(description='NanoSkydive bench: clicks per minute of a decision model in the real loop')
    ap.add_argument('--models', default='openai/gpt-6.1-terra@none@openai/fast', help="comma-separated decision models; 'fake' needs no network")
    ap.add_argument('--sides', default='1280', help='comma-separated longest image sides')
    ap.add_argument('--tasks', default='all,one', help="'all' circles at once, 'one' at a time, or both")
    ap.add_argument('--repeats', type=int, default=3)
    ap.add_argument('--n', type=int, default=8, help='circles per task')
    ap.add_argument('--out', default=os.path.join(nano.HERE, 'runs'))          # beside nano.py, wherever bench is started
    a = ap.parse_args()
    nano.load_env_file()
    head = f"{'model':40s} {'side':>5s} {'task':>4s} {'hits':>7s} {'miss':>4s} {'looks':>5s} {'s/click':>8s} {'clicks/min':>10s} {'first token':>11s} {'first action':>12s}"
    print(head + '\n' + '-' * len(head))
    rows = []
    for spec in a.models.split(','):
        for side in map(int, a.sides.split(',')):
            for mode in a.tasks.split(','):
                row = bench(spec, side, mode, a.repeats, a.n)
                rows.append(row)
                ms = lambda v: f'{v} ms' if v is not None else '-'
                print(f"{spec:40s} {side:5d} {mode:>4s} {row['hits']:3d}/{row['wanted']:<3d} {row['misses']:4d} {row['looks']:5d} "
                      f"{row['s_per_click'] or 0:8.2f} {row['clicks_per_min']:10d} {ms(row['first_token_ms']):>11s} {ms(row['first_action_ms']):>12s}"
                      + (f"   {'; '.join(row['problems'])[:80]}" if row['problems'] else ''), flush=True)
    os.makedirs(a.out, exist_ok=True)
    path = os.path.join(a.out, time.strftime('bench-%Y%m%d-%H%M%S.json'))
    with open(path, 'w') as f:
        json.dump({'at': time.strftime('%Y-%m-%d %H:%M:%S'), 'repeats': a.repeats, 'n': a.n, 'rows': rows}, f, indent=1)
    print(f"\n{path}   total ${sum(r['cost_usd'] for r in rows):.4f}")


if __name__ == '__main__':
    main()

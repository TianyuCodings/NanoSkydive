"""Tests for the robot world: no models, no network, no window. They need the robot extra:

    uv run --extra robot --extra dev pytest tests/test_robot.py
"""
import io, json, os, re, sys, time, types

import pytest

mujoco = pytest.importorskip('mujoco')                      # skipped when the robot extra is not installed
import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import robot
from robot import COLOURS, EXT, LEAN, PAD, S, H, W, Robot, scene, xy


def make(seed=0, **more):
    return Robot(types.SimpleNamespace(seed=seed, **more))


def px(x, y):
    """Table point in metres -> image pixel: the inverse of robot.xy."""
    return (x / EXT + .5) * W - .5, (.5 - y / EXT) * H - .5


def at(env, name):
    """Ground truth: where a block (or a pad, e.g. 'red pad') is, in metres."""
    return (env.m.geom(name).pos if name.endswith('pad') else env.d.body(name).xpos).copy()


def pixel(env, name, du=0, dv=0):
    """The pixel a model would have to name to hit a block or a pad, optionally aimed a little off."""
    u, v = px(*at(env, name)[:2])
    return [round(u) + du, round(v) + dv]


def masks(env):
    """Segmentation of the top view: for every geom name, the pixels that show it. No colour thresholds."""
    env.r.enable_segmentation_rendering()
    env.r.update_scene(env.d, 'top')
    seg = env.r.render()
    env.r.disable_segmentation_rendering()
    names = [c for c in COLOURS] + [c + ' pad' for c in COLOURS]
    return {n: (seg[..., 0] == env.m.geom(n).id) & (seg[..., 1] == int(mujoco.mjtObj.mjOBJ_GEOM)) for n in names}


def shrink(mask, n):
    """Erode a mask by n pixels, to stay clear of anti-aliased and JPEG-blurred edges."""
    for _ in range(n):
        mask = mask[1:-1, 1:-1] & mask[:-2, 1:-1] & mask[2:, 1:-1] & mask[1:-1, :-2] & mask[1:-1, 2:]
        mask = np.pad(mask, 1)
    return mask


# ------------------------------------------------------------------------------------------- seeing
def test_protocol():
    env = make()
    assert env.size == (W, H) == (512, 512) and env.dry is False
    assert isinstance(env.world, str) and 'drag' in env.help and 'keyboard' in env.help
    frame = env.observe()
    assert frame[:2] == b'\xff\xd8' and Image.open(io.BytesIO(frame)).size == env.size
    assert env.done() is None                               # no task yet, so no ground truth to report
    truth = json.loads(json.dumps(env.state()))             # labels for the run log: plain numbers, in metres
    assert set(truth) == {*COLOURS, *(c + ' pad' for c in COLOURS)} and np.allclose(truth['red'], at(env, 'red'), atol=1e-4)
    source = open(robot.__file__).read()
    assert not re.search(r'^\s*(import|from)\s+nano', source, re.M)
    env.close()


@pytest.mark.parametrize('seed', [0, 1, 2, 3])
def test_pixel_mapping_is_exact(seed):
    env = make(seed)
    for name, mask in masks(env).items():
        vs, us = np.nonzero(mask)
        want = (2 * S * W / EXT) ** 2 if name in COLOURS else np.pi * (PAD * W / EXT) ** 2
        assert abs(len(us) - want) < 0.06 * want, f'{name}: {len(us)} pixels, expected about {want:.0f}'
        u, v = px(*at(env, name)[:2])
        assert abs(us.mean() - u) < 1 and abs(vs.mean() - v) < 1, f'{name}: centroid is not at its body'
        assert np.abs(xy(us.mean(), vs.mean()) - at(env, name)[:2]).max() < EXT / W
    assert np.allclose(px(*xy(123, 45)), (123, 45)) and np.allclose(xy(255.5, 255.5), 0)
    env.close()


def test_the_look_is_flat():
    """Every block and pad is one uniform patch of its own colour, in the raw render and after JPEG."""
    env = make(2)
    raw = env._render('top').astype(int)
    seen = np.asarray(Image.open(io.BytesIO(env.observe())).convert('RGB')).astype(int)
    for name, mask in masks(env).items():
        nominal = np.array(env.m.geom(name).rgba[:3]) * 255
        inside = shrink(mask, 1)
        assert inside.sum() > 0.8 * mask.sum()
        assert np.abs(raw[inside] - nominal).max() <= 2, f'{name} is shaded in the top view'
        assert np.abs(seen[shrink(mask, 4)] - nominal).max() <= 20, f'{name} is not flat after JPEG'
    env.close()


def test_same_seed_same_scene():
    a, b, c = make(3), make(3), make(4)
    assert np.array_equal(a.d.qpos, b.d.qpos) and a.observe() == b.observe()
    assert not np.array_equal(a.d.qpos, c.d.qpos) and a.observe() != c.observe()
    first = a.observe()
    assert a.act('drag', pixel(a, 'red') + pixel(a, 'green pad')).startswith('ok')
    assert a.observe() != first
    a.reset('anything')                                     # a new run starts from the seed's layout again
    assert np.allclose(a.d.qpos, b.d.qpos) and a.observe() == first
    [env.close() for env in (a, b, c)]


def test_layouts_do_not_overlap():
    for seed in range(60):
        m = mujoco.MjModel.from_xml_string(scene(seed))
        pts = [m.body(c).pos[:2] for c in COLOURS] + [m.geom(c + ' pad').pos[:2] for c in COLOURS]
        gaps = [np.linalg.norm(p - q) for i, p in enumerate(pts) for q in pts[:i]]
        assert min(gaps) > 0.139 and np.abs(pts).max() <= 0.21, f'seed {seed}'


# ------------------------------------------------------------------------------------------- acting
@pytest.mark.parametrize('seed', [0, 1, 2])
def test_drag_moves_the_right_block(seed):
    env = make(seed)
    before = {c: at(env, c) for c in COLOURS}
    target = pixel(env, 'blue pad')
    feedback = env.act('drag', pixel(env, 'red', 14, -12) + target)      # picked 2 cm off centre: it still snaps
    assert feedback == 'ok: moved the red block'
    assert np.linalg.norm(at(env, 'red')[:2] - xy(*target)) < 0.01 and abs(at(env, 'red')[2] - S) < 0.002
    for c in ('green', 'blue'):
        assert np.linalg.norm(at(env, c) - before[c]) < 0.001, f'the {c} block should not have moved'
    assert np.allclose(env.p, robot.PARK) and env.held is None           # the gripper is parked out of view
    env.close()


def test_drag_to_bare_table_and_edges():
    env = make(1)
    assert env.act('drag', pixel(env, 'green') + [256, 256]).startswith('ok')
    assert np.linalg.norm(at(env, 'green')[:2] - xy(256, 256)) < 0.01
    assert env.act('drag', [256, 256, 0, 511]).startswith('ok')            # a corner: kept inside the image
    assert np.abs(at(env, 'green')[:2]).max() <= EXT / 2 - 2 * S and abs(at(env, 'green')[2] - S) < 0.002
    env.close()


def test_stacking():
    env = make(0)
    assert env.act('drag', pixel(env, 'green') + pixel(env, 'red', 9, 7)) == 'ok: moved the green block onto the red block'
    step = np.array([LEAN, -LEAN])                                               # each level sits a little off centre
    assert np.linalg.norm(at(env, 'green')[:2] - at(env, 'red')[:2] - step) < 0.003
    assert abs(at(env, 'green')[2] - 3 * S) < 0.002
    assert env.act('drag', pixel(env, 'blue') + pixel(env, 'red')) == 'ok: moved the blue block onto the green block'
    assert abs(at(env, 'blue')[2] - 5 * S) < 0.003 and abs(at(env, 'red')[2] - S) < 0.002   # a tower of three stands
    seen = masks(env)                                       # and the top view shows all three, not only the top one
    assert seen['blue'].sum() > 1000 and all(120 < seen[c].sum() < 600 for c in ('red', 'green'))
    before = {c: at(env, c) for c in COLOURS}
    for _ in range(5000):                                   # ten simulated seconds later it has not crept
        env._step()
    assert all(np.linalg.norm(at(env, c) - before[c]) < 0.001 for c in COLOURS)
    tower = pixel(env, 'red')
    assert env.act('drag', tower + pixel(env, 'red pad')) == 'ok: moved the blue block'       # only the top one lifts
    assert abs(at(env, 'blue')[2] - S) < 0.002 and abs(at(env, 'green')[2] - 3 * S) < 0.002
    env.close()


def test_a_block_is_never_set_down_half_on_another():
    env = make(4)
    red = at(env, 'red')
    env.act('drag', pixel(env, 'green') + pixel(env, 'red', 30, 30))    # footprints would overlap: stack instead
    assert np.linalg.norm(at(env, 'green')[:2] - red[:2] - [LEAN, -LEAN]) < 0.003 and abs(at(env, 'green')[2] - 3 * S) < 0.002
    env.act('drag', pixel(env, 'blue') + pixel(env, 'red', -40, 0))     # 4.7 cm away: beside it, on the table
    assert abs(at(env, 'blue')[2] - S) < 0.002 and abs(at(env, 'blue')[0] - red[0] + 40 * EXT / W) < 0.003
    assert np.linalg.norm(at(env, 'red') - red) < 0.001               # and nothing was knocked
    env.close()


def test_error_feedback():
    env = make(0)
    before = env.d.qpos.copy()
    said = [env.act('type', ['hello']), env.act('press', ['cmd', 'space']), env.act('scroll', [10, 10, 3]),
            env.act('double', [100, 100]), env.act('right', [100, 100])]
    assert all(s.startswith('error') for s in said)
    assert env.act('drag', [5, 5, 300, 300]) == 'error: no block at the first point'
    assert np.allclose(env.d.qpos[:21], before[:21], atol=1e-3)          # nothing was touched
    for verb in ('click', 'move', 'point'):
        spot = pixel(env, 'red')
        feedback = env.act(verb, spot)
        assert feedback.startswith('ok') and np.allclose(env.p[:2], xy(*spot))
        said.append(feedback)
    assert np.allclose(env.d.qpos[:21], before[:21], atol=1e-3)          # hovering moves no block
    said.append(env.act('drag', pixel(env, 'red') + pixel(env, 'blue pad')))
    assert not any(re.search(r'\d', s) for s in said), 'feedback must never carry coordinates'
    env.close()


def test_the_world_waits():
    env = make(0)
    t = env.d.time
    env.observe(), env.done(), env.observe()
    assert env.d.time == t                                  # looking does not advance the simulator
    env.act('click', [200, 200])
    assert env.d.time > t
    env.close()


# ------------------------------------------------------------------------------------------- goals
def test_goal_rules():
    env = make()

    def goal(task):
        env.reset(task)
        return env.goal
    assert goal('put the red block on the blue pad') == [('red', 'blue', 'pad')]
    assert goal('Stack the RED block on top of the green block.') == [('red', 'green', 'block')]
    two = [('green', 'green', 'pad'), ('blue', 'red', 'pad')]                    # clauses can be joined: all must hold
    assert goal('move the green block onto the green pad, then the blue block to the red pad') == two
    tower = [('green', 'blue', 'block'), ('red', 'green', 'block')]
    assert goal('stack the green block on the blue block and the red block on the green block') == tower
    assert goal('sort the blocks by colour') == goal('match every block to its pad') == [(c, c, 'pad') for c in COLOURS]
    assert not goal('wave hello') and not goal(None) and not goal('point at the red block')
    assert not goal('put the red block next to the blue pad') and not goal('put the red block on its own pad')
    env.close()


def test_goal_pad():
    env = make(1)
    env.reset('put the red block on the blue pad')
    assert env.done() is False
    env.act('drag', pixel(env, 'red') + pixel(env, 'red pad'))
    assert env.done() is False                              # the wrong pad
    env.act('drag', pixel(env, 'green') + pixel(env, 'blue pad', 0, 60))
    assert env.done() is False                              # the wrong block, and it missed the disc
    env.act('drag', pixel(env, 'red') + pixel(env, 'blue pad', 20, -20))
    assert env.done() is True                               # anywhere on the disc counts
    env.close()


def test_goal_sort():
    env = make(2)
    env.reset('sort the blocks: put every block on the pad of its own colour')
    for c in COLOURS:
        assert env.done() is False
        env.act('drag', pixel(env, c) + pixel(env, c + ' pad'))
    assert env.done() is True
    env.act('drag', pixel(env, 'red') + [256, 256])
    assert env.done() is False
    env.close()


def test_goal_stack():
    env = make(3)
    env.reset('stack the red block on the green block')
    assert env.done() is False
    env.act('drag', pixel(env, 'green') + pixel(env, 'red'))
    assert env.done() is False                              # upside down: green is on red
    env.act('drag', pixel(env, 'green') + [256, 256])
    env.act('drag', pixel(env, 'red') + pixel(env, 'green'))
    assert env.done() is True
    env.reset('do a little dance')
    assert env.done() is None
    env.close()


def test_goal_tower():
    env = make(5)
    env.reset('stack the green block on the blue block and the red block on the green block')
    env.act('drag', pixel(env, 'blue') + pixel(env, 'green'))
    env.act('drag', pixel(env, 'red') + pixel(env, 'green'))
    assert env.done() is False                              # three high, but green and blue are the wrong way round
    env.act('drag', pixel(env, 'blue') + [120, 120])        # aimed at the tower: red comes off first, then blue
    env.act('drag', pixel(env, 'blue') + [400, 400])
    env.act('drag', pixel(env, 'green') + pixel(env, 'blue'))
    assert env.done() is False                              # one clause of two holds
    env.act('drag', [120, 120] + pixel(env, 'green'))
    assert env.done() is True and abs(at(env, 'red')[2] - 5 * S) < 0.003
    env.close()


# ------------------------------------------------------------------------------------------- filming
def test_video(tmp_path):
    path = str(tmp_path / 'run.gif')
    env = make(0, video=path)
    env.reset('put the red block on the blue pad')
    time.sleep(0.3)                                         # a model thinking
    env.act('drag', pixel(env, 'red') + pixel(env, 'blue pad'))
    seconds = env.d.time
    env.close()
    film, shown = Image.open(path), []
    assert film.size == (720, 388) and film.n_frames > 20
    for i in range(film.n_frames):
        film.seek(i)
        shown.append(film.info['duration'])
    *moving, pause = sorted(shown[:-1])
    assert 300 <= pause < 1000 and shown[-1] == 2500        # the real pause before the first move; the closing still
    assert moving[len(moving) // 2] == 50 and abs(sum(moving) / 1000 - seconds) < 0.5   # 20 frames a simulated second

# NanoSkydive

[English](README.md) | 简体中文

![NanoSkydive：一个小循环驱动 macOS 应用、网页和 MuJoCo 机器人](assets/promo.gif)

[OpenAI Skydive](https://openai.com/index/meet-skydive/)（2026-12-14 随 ChatGPT Mac 应用发布）的极简版：你说出想做的事，
一个看着屏幕的视觉模型替你点击、输入、切换应用。
（[1 分钟介绍视频 MP4](assets/promo.mp4) · [方形版 MP4](assets/promo-square.mp4)）

- **小而易读**：核心 Python 代码约 900 行（[`nano.py`](nano.py) + [`desktop.py`](desktop.py)），不做 app，不训练任何模型。作为对比，第一个开源 Skydive 克隆 Freefall 约 21000 行（Python + Swift）。
- **任何视觉模型都能用**：两个现成模型，通过一个 OpenAI 兼容的流式接口调用。首个动作约 1–1.5 秒；按默认的优先档，真实应用上每个请求约 0.01–0.02 美元。
- **同时支持 macOS 和 Linux**：同一套代码既能驱动真实的 Mac（`mss` + `pynput`），也能驱动 Linux 桌面（`mss` + `xdotool`，通过 [`run_x.sh`](run_x.sh) 在独立的 Xvfb 虚拟显示器里运行，也可以用 Docker）；浏览器和机器人环境在两个系统上都能无头运行。CI 在 macOS 和 Ubuntu 上都会跑测试。
- **桌面、浏览器、机器人共用一个循环**：一个环境就是一个小的 Python 类（`observe()` + `act()`），可以驱动 macOS/Linux 屏幕、无头 Chrome、MuJoCo，或者你自己的世界。

## 快速上手

需要 [uv](https://docs.astral.sh/uv/)（用 `--env playground` 时还需要 Google Chrome 或 Chromium）。

```bash
git clone https://github.com/TianyuCodings/NanoSkydive.git && cd NanoSkydive
echo 'OPENROUTER_API_KEY=sk-or-...' > .env
uv run nano.py --env playground --set scene=calc --set 'goal={"result": 84}' "what is 12 times 7? use the calculator"   # 无头网页，不碰你的任何东西
uv run --extra robot nano.py --env robot "sort the blocks: put every block on the pad of its own colour"
uv run nano.py --live --app Calculator "work out 12 times 7"      # macOS 真实应用：只看、只操作它的窗口
uv run nano.py --live                                              # nanoskydive> 提示符，一个任务接一个；输入 quit、exit 或按 ctrl+d 退出
```

不加 `--live` 时桌面以 dry run 方式运行：照样把截图发给模型，打印它打算做什么，但不发送任何鼠标键盘输入。
在 macOS 上，你的终端应用需要"屏幕录制"和"辅助功能"权限，缺哪个 NanoSkydive 会直接告诉你。

在 **Linux** 上，[`run_x.sh`](run_x.sh) 会启动一个独立的 Xvfb 虚拟显示器，NanoSkydive 永远不会碰你正在用的桌面
（Wayland 会话无法直接驱动；机器人演示另需 `libegl1`）：

```bash
sudo apt-get install -y xvfb openbox xdotool xterm x11vnc libxcb1 libxcb-randr0 libxcb-render0 libxcb-shm0 libxcb-xfixes0
./run_x.sh --check
./run_x.sh --vnc -- uv run nano.py --live "open the terminal and type hello"
```

## 演示

除非特别标注，每段都是实时的真实运行，使用默认模型（`openai/gpt-6.1-terra`，OpenAI 优先档，关闭推理）。
拍摄方法见 [demo/README.md](demo/README.md)。

### macOS 日历：一条镜头完成五个请求（[MP4](assets/calendar.mp4)）

![NanoSkydive 在 macOS 日历上完成五个请求](assets/calendar.gif)

在一个临时的演示日历上实时运行，五个请求全部正确：
*"move my creative review to tomorrow at 2 pm"*（首个动作 1.1 秒，5.2 秒完成）·
*"Sam asked to move our 1:1 to Friday at 10 am"*（5.7 秒）·
*"what's on my calendar tomorrow?"*（3.1 秒给出回答）·
*"where do I set the week to start on Monday? point at it"*（打开设置并圈出控件，6.7 秒）·
*"set the week to start on Monday, then close the settings window"*（4.2 秒）。

### Safari 与提醒事项并排（[MP4](assets/shopping.mp4)）

![NanoSkydive 把 Safari 里的松饼配料加进提醒事项](assets/shopping.gif)

*"add the ingredients of this pancake recipe to my shopping list"*（8 种配料 5.9 秒全部加入），接着
*"I already have eggs and milk, check them off"*（2.9 秒）。

| Freeform 流程图（[MP4](assets/freeform.mp4)） | MuJoCo 机械臂（[MP4](assets/robot.mp4)） |
| --- | --- |
| ![Freeform 流程图](assets/freeform.gif) | ![MuJoCo 机械臂](assets/robot.gif) |
| 在 Freeform 里执行 *"draw a flowchart of how it works: three boxes Look, Decide, Act, joined by arrows"*，先规划模式（`--lead instruct`），55 秒（0.16 美元）。 | 把三个积木分别放到同色的垫子上，再叠起来。时钟和停顿是实时的；机械臂的动作按仿真速度播放，片中已标注。 |
| **Safari 里的演示网页（[MP4](assets/desktop.mp4)）** | **点击速度（[MP4](assets/speed.mp4)）** |
| ![Safari 演示网页](assets/desktop.gif) | ![连点十个靶子与反应测试](assets/speed.gif) |
| 在真实 Safari 里操作演示网页：指出暗色模式开关、打开它、用计算器算 `12 × 7`、改设置、点十个靶子。 | 看一眼截图后 0.25 秒内点完十个靶子；之后靶子逐个出现，每个约 1.2 秒（`--instruct none`）。 |

## 工作原理

```
                 screenshot                  streams line by line
   environment ─────────────▶ decision model ────────────────────▶ environment
    observe()                 click 640 360                         act() runs each line
        ▲                     type "hello"                          as its newline arrives
        │                     ok                                            │
        └──────────── instruction model ◀──────── fresh screenshot ─────────┘
                      done "..."  |  do "next step in words"  |  press / type / wait / say
```

两个现成的视觉模型通过同一个 OpenAI 兼容的流式接口运行（默认走 OpenRouter；两个角色默认都是
`openai/gpt-6.1-terra@none@openai/fast`，也就是 Skydive 自己用的模型）：

| 角色 | 看到什么、写什么 |
| --- | --- |
| **决策模型** | 拿到一张截图和一条指令，写出 `click X Y`、`double X Y`、`right X Y`、`move X Y`、`point X Y`（用指针绕圈，指给你看某个东西在哪）、`drag X1 Y1 X2 Y2`、`scroll X Y DY`、`type "text"`、`press KEY+KEY`、`wait MS`、`ok`、`fail "why"`。每写完一行就立即执行。循环本身只花几毫秒，首个动作在模型吐出第一个 token 后约 0.05 秒内就会执行。 |
| **指令模型** | 从不写坐标。它看执行结果，要么说 `done "..."`，要么用文字规划下一步（`do "click the blue Send button"`），要么直接发出 `press`、`type`、`wait`、`say`。 |

默认（`--lead decide`）由决策模型直接对你的任务动手，指令模型事后复核。`--lead instruct` 先规划再动手
（更稳妥的顺序，Freeform 流程图用的就是它）；`--instruct none` 只用决策模型一个。

Skydive 把实时视频流送进一个 OpenAI 专门为它部署的模型；NanoSkydive 每一步只看一张截图。所以画面静止时可以
达到每分钟 320–360 次点击，而每点一下画面都会变的场景，每看一次约需一秒。

## 扩展它

### 1. 约 25 行写一个新环境

一个环境就是一个小类：`observe()` 返回 JPEG 字节，`act(verb, args)` 执行一条命令并返回一行以 `ok` 或 `error`
开头的反馈，再加上 `world`、`help`、`size`，以及可选的 `reset(task)`、`done()`、`state()`、`close()`。
把 `dot.py` 放在 `nano.py` 旁边，再在 [`nano.py`](nano.py) 的 `--env` 选项里加上 `'dot'`：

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

可以再读读 [`targets.py`](targets.py)（71 行，一个完整的基准环境，带 `reset()` 和 `state()` 真实状态）和
[`robot.py`](robot.py)（184 行，MuJoCo 桌面，复用 `drag X1 Y1 X2 Y2` 来抓取和放置）。
任何 `--set key=value` 参数都会直接挂到 `cfg` 上。

### 2. 换模型只改一个名字

给 `--decide` 或 `--instruct` 传 `vendor/model@effort@host`（effort 默认 `none`；host 指定 OpenRouter 上由哪家
服务商提供；Gemini 系列的 0–1000 坐标网格会自动换算）。要接其他 OpenAI 兼容的服务（比如 Ollama），设置
`NANOSKYDIVE_BASE_URL` 和 `NANOSKYDIVE_API_KEY`：

```bash
uv run nano.py --decide anthropic/claude-haiku-5.5 --instruct openai/gpt-6.2-sol@none@openai/fast "..."
NANOSKYDIVE_BASE_URL=http://localhost:11434/v1 uv run nano.py --instruct none --decide qwen3-vl:8b "..."
```

### 3. 加一条新命令

在 [`nano.py`](nano.py) 里把动词登记进 `NUMERIC`（坐标会自动做越界检查和缩放）或 `QUOTED`，再加进 `ACTIONS`
（决策模型可用）或 `DIRECT`（指令模型可用），在 `decide_prompt()` 里补一行说明，最后在环境的
`act(verb, args)` 里处理它。

### 4. 实验开关与运行日志

- **开关**：`--lead decide|instruct`、`--instruct none`、`--dispatch stream|turn`（逐行执行，还是等整段回复写完再执行）、
  `--max-cmds`、`--max-looks`、`--max-side`、`--save-frames`，以及两个模型的规格（模型、推理强度、服务商）。
- **运行日志**：每次运行都会在 `nano.py` 旁边写入 `runs/<time>-<env>-*/events.jsonl`，记录每次看图、每次模型调用
  （发出、首个 token、结束、token 数、美元花费）、每条流式输出的行和每个动作的时间戳、运行参数，以及知道真实状态的
  环境（`robot`、`playground`、`targets`）每一帧的 `state()`。

## 环境与实测数字

| 环境 | 驱动什么 | 实测结果（除注明外均为默认模型） |
| --- | --- | --- |
| `desktop`（默认） | 真实的 macOS（`mss` + `pynput`）或 Linux（`mss` + `xdotool`，经 `run_x.sh`） | macOS 实时：日历一条镜头 5/5（首个动作 1.0–1.5 秒，每个请求 3–7 秒完成）；提醒事项 8 种配料 5.9 秒；Freeform 流程图 55 秒（`--lead instruct`）。Ubuntu 24.04 沙箱（`run_x.sh`）：在 `xterm` 里输入命令 3.8 秒（首个动作 1.5 秒）。 |
| `playground` | 无头 Chrome 里的 [`demo/playground.html`](demo/playground.html) | 6 个场景（点靶子、逐个点靶子、暗色模式、计算器、待办、联系表单）共 18/18；在 macOS 和装了 Google Chrome 的 Ubuntu 24.04 上，52 项离线检查全部通过。 |
| `robot` | 俯视的 MuJoCo 桌面（`--extra robot`） | 4 类目标（放到垫子上、分类、叠放、三层塔）共 20/20，每个都只看一次（约 1–1.5 秒）；Ubuntu 24.04 上用 EGL 渲染 4/4。 |
| `targets` | 合成的编号圆圈（Pillow） | 看一眼带多次点击时约每分钟 320–360 次；每次点击都要重新看图时，约每分钟 57 次（Terra）到 92 次（Haiku）。 |

| 决策模型（macOS 计算器窗口与合成圆圈） | 结果 |
| --- | --- |
| `openai/gpt-6.1-terra`（两个角色的默认，优先档） | 计算器上点得准（约 50/54 个任务）；真实应用每个请求约 0.01–0.02 美元（Freeform 流程图 0.16 美元） |
| `openai/gpt-6.2-sol` | 计算器上点得准（37/38 个任务） |
| `anthropic/claude-haiku-5.5` | 首个 token 约 0.6 秒；大而清楚的目标没问题（反应测试每分钟 92 次），单独用在计算器上 1/8 |
| `openai/gpt-6-luna` · `google/gemini-3.5-flash-lite` | 单独用在计算器上 0/8（Gemini 的 0–1000 网格已自动处理） |

## 安全

- **需要明确开启才会真操作**：NanoSkydive 会移动你真实的鼠标、在你真实的键盘上输入；不加 `--live` 什么都不会发出。
- **随时急停**：动一下鼠标就会停止运行（包括第一个动作之前），把指针移到任意显示器的角落也会停止。
- **窗口与对话框保护（macOS）**：`--app NAME` 会把该应用切到前台，只点击它的窗口，只在它位于前台时输入；不给 `--region` 时，模型只看得到它最前面的那个窗口。macOS 的权限、密码、登录弹窗（按 bundle ID 识别）永远不会被点击或输入。真实运行时会切换到拉丁键盘布局，结束后恢复你的输入法。
- **绊线与上限**：输入时会拒绝一小组危险的 shell 命令和快捷键（`sudo`、`rm -rf` 之类、用管道把 `curl` 交给 shell、`cmd+q` 等），也从不输入换行。这是绊线，不是沙箱。每次运行都受 `--max-steps`、`--max-seconds` 和 `--max-cost` 限制。
- **密钥与截图**：截图只发给你选的模型服务商；`.env` 里的 `OPENROUTER_API_KEY` 只会通过 HTTPS 发往 `openrouter.ai`。

## 文件与测试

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

运行 208 个离线测试（约 3 秒，不需要 API key，也不需要显示器）：

```bash
uv run --extra robot --extra dev pytest
```

## 致谢与许可

"每行一条命令"的思路，以及在 Mac 上点击的一些细节，来自阅读 [Freefall](https://github.com/walidboulanouar/freefall)（MIT）。
本项目采用 MIT 许可证，见 [LICENSE](LICENSE)。

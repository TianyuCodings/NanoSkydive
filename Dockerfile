# NanoSkydive on Linux in a container: Ubuntu, a private X11 display (run_x.sh), xterm to act on, EGL for the robot.
#
#   docker build -t nanoskydive .
#   docker run --rm -it --env-file .env nanoskydive -- uv run nano.py --live "open the terminal and type hello"
#   docker run --rm -it --env-file .env -p 127.0.0.1:5900:5900 nanoskydive --vnc -- uv run nano.py --live "..."
#   docker run --rm -it --env-file .env nanoskydive -- uv run nano.py --env robot "put the red block on the blue pad"
#
# With --vnc, point a VNC viewer at localhost:5900. Keep the 127.0.0.1 in -p: the view has no password unless
# you add -e VNC_PASSWORD=... Add -v "$PWD/runs:/nanoskydive/runs" to keep the run logs. No command: a shell.
ARG UBUNTU=26.04
FROM ubuntu:${UBUNTU}
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /usr/local/bin/
# The display and its window manager, the hands (xdotool), a viewer, something to act on, the libraries mss loads
# through ctypes, and EGL so that MuJoCo renders off screen (Mesa, on the CPU). No compiler: every wheel is prebuilt.
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        ca-certificates xvfb openbox xdotool x11vnc xterm \
        libxcb1 libxcb-randr0 libxcb-render0 libxcb-shm0 libxcb-xfixes0 libegl1 \
    && rm -rf /var/lib/apt/lists/*
# uv brings its own Python 3.12. VNC_BIND=all: a published port cannot reach the container's own localhost.
ENV UV_PYTHON=3.12 UV_PYTHON_PREFERENCE=only-managed LANG=C.UTF-8 VNC_BIND=all
WORKDIR /nanoskydive
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-cache --compile-bytecode --extra robot
# Only the code: .env, runs/ and research/ never enter the image. The key comes in at run time (--env-file .env).
COPY *.py run_x.sh ./
EXPOSE 5900
ENTRYPOINT ["bash", "run_x.sh"]

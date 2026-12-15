#!/usr/bin/env bash
# run_x.sh: give NanoSkydive its own X11 display on Linux (Xvfb + openbox) and run one command inside it.
#
#   ./run_x.sh --check                                     what is installed, what is missing, the apt line that fixes it
#   ./run_x.sh -- uv run nano.py --live "open the terminal and type hello"
#   ./run_x.sh -- sh -c 'xterm & uv run nano.py --live "type hello into the terminal"'       with an app already open
#   ./run_x.sh --vnc -- uv run nano.py --live "..."        also shows the screen to a VNC viewer on localhost:5900
#   ./run_x.sh                                             a shell inside the display (start apps by hand: xterm &)
#
# Why not your real desktop: a Wayland session (the only GNOME session on Ubuntu 26.04) gives black screenshots
# through XWayland, and injected input does not reliably reach its windows. A private display behaves the same on
# a desktop, a server and in Docker, and the agent cannot touch your own windows. The empty desktop has a menu on
# right-click (it opens a terminal). Ctrl+C in this terminal stops a run.
# Knobs: SCREEN=1280x800x24 (the size), VNC_PASSWORD=... (some viewers refuse a server that has none).
set -u
[ "$(uname)" = Linux ] || { echo "run_x.sh is for Linux; on macOS run nano.py directly" >&2; exit 2; }
NEED=(Xvfb:xvfb openbox:openbox xdotool:xdotool libxcb.so:libxcb1 libxcb-randr.so:libxcb-randr0
      libxcb-render.so:libxcb-render0 libxcb-shm.so:libxcb-shm0 libxcb-xfixes.so:libxcb-xfixes0)
NICE=(x11vnc:x11vnc xterm:xterm libEGL.so:libegl1)

probe() {                                    # name:package ... -> one line each; missing packages pile up in $miss
  for item; do
    if command -v "${item%:*}" >/dev/null || grep -q "${item%:*}" <<<"$libs"; then echo "  ok       ${item%:*}"
    else echo "  MISSING  ${item%:*}"; miss="$miss ${item#*:}"; fi
  done
}

check() {                                    # succeeds when nothing needed is missing
  libs=$(/sbin/ldconfig -p 2>/dev/null) miss=""
  echo "needed: the display, the window manager, the hands, the libraries mss loads"; probe "${NEED[@]}"; need=$miss
  echo "optional: --vnc, an app to act on, the robot demo"; probe "${NICE[@]}"
  [ -z "$miss" ] || echo "install what is missing:  sudo apt-get install -y$miss"
  [ -z "$need" ]
}

vnc="" pids=""
[ "${1:-}" = --check ] && { check; exit; }
[ "${1:-}" = --vnc ] && { vnc=1; shift; }
case ${1:-} in --) shift ;; -*) echo "usage: $0 [--check] [--vnc] [-- command ...]" >&2; exit 2 ;; esac
[ $# -gt 0 ] || set -- "${SHELL:-bash}"      # no command: a shell inside the display
check >/dev/null || { check; exit 1; }

tmp=$(mktemp -d)
# shellcheck disable=SC2086                  # $pids is a list on purpose
trap 'kill $pids 2>/dev/null; rm -rf "$tmp"' EXIT
n=99; while [ -e "/tmp/.X$n-lock" ] || [ -e "/tmp/.X11-unix/X$n" ]; do n=$((n + 1)); done    # a free display number
# NANOSKYDIVE_X tells the code inside that this is the private display. The rest keeps apps and the clipboard off a
# real Wayland desktop; unsetting WAYLAND_DISPLAY alone would not do, GTK then falls back to the socket wayland-0.
export DISPLAY=":$n" XAUTHORITY="$tmp/Xauthority" NANOSKYDIVE_X=1 XDG_SESSION_TYPE=x11 GDK_BACKEND=x11 QT_QPA_PLATFORM=xcb
unset WAYLAND_DISPLAY SESSION_MANAGER
xauth add "$DISPLAY" . "$(mcookie)" 2>/dev/null   # a cookie, so that other users of this machine cannot connect
Xvfb "$DISPLAY" -screen 0 "${SCREEN:-1280x800x24}" -nolisten tcp -noreset -auth "$XAUTHORITY" 2>"$tmp/xvfb.log" & pids=$!
for _ in $(seq 100); do                      # up to ten seconds: ready when the tool that will act can connect
  if xdotool getmouselocation >/dev/null 2>&1 || ! kill -0 "$pids" 2>/dev/null; then break; fi
  sleep 0.1
done
xdotool getmouselocation >/dev/null || { echo "display $DISPLAY did not come up. Xvfb said:" >&2; cat "$tmp/xvfb.log" >&2; exit 1; }
# A window manager, or no window gets the keyboard. One desktop instead of openbox's four: otherwise a scroll
# over the empty background switches to the next one, and every window seems to vanish.
openbox --sm-disable --startup "xdotool set_num_desktops 1" >"$tmp/openbox.log" 2>&1 & pids="$pids $!"
if [ -n "$vnc" ]; then                       # this machine only, and viewers can only watch
  only=-localhost; [ "${VNC_BIND:-}" = all ] && only=""           # in a container, publish the port on 127.0.0.1 instead
  pass=-nopw; [ -n "${VNC_PASSWORD:-}" ] && { echo "$VNC_PASSWORD" >"$tmp/vncpw"; pass="-passwdfile $tmp/vncpw"; }
  # shellcheck disable=SC2086
  x11vnc -display "$DISPLAY" $only $pass -rfbport 5900 -viewonly -forever -shared -quiet >"$tmp/x11vnc.log" 2>&1 & pids="$pids $!"
  sleep 1; kill -0 $! 2>/dev/null || { echo "x11vnc did not start:" >&2; cat "$tmp/x11vnc.log" >&2; }
  echo "watch: point a VNC viewer at localhost:5900 (from another machine, first: ssh -L 5900:localhost:5900 HOST)"
fi
disown -a                                    # or bash reports each helper it stops at exit as "Terminated"
"$@"

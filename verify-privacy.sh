#!/bin/bash
# Check that unhindered talks to nothing but this machine. Runs it for a while under strace,
# which sees every network call, also from MediaPipe's native code that the Python guard cannot
# see, and lists every address it tried to reach. Needs the camera uncovered.
# Runs: the headless tracker, then the app (Qt window with the tracker inside) on an invisible
# virtual display (xvfb-run, with a throwaway config), then the packaged app if built; all with udp output (no mouse). Your settings are
# only read (headless run) or not used at all (app run).
here="$(cd "$(dirname "$0")" && pwd)"
secs=${1:-20}
py="${UNHINDERED_PYTHON:-$here/.venv/bin/python}"     # (another interpreter: a dependency update tried first)
if pgrep -f "^$here/.venv/bin/python -m unhindered( |\$)" >/dev/null || pgrep -x unhindered >/dev/null; then
  echo "unhindered (the app or the tracker) is running; this test needs the camera. Quit it first (unhindered --stop)." >&2
  exit 1
fi
status=0
# the camera from your own settings (number 0 can be a virtual one, and then the tracker would not start)
camera=$(grep -oE '^camera = [0-9]+' "${XDG_CONFIG_HOME:-$HOME/.config}/unhindered/config.toml" 2>/dev/null)
camera=${camera:-camera = 0}

started() {   # $1 = name, $2 = the app's log: without the tracker MediaPipe never ran, and the run says nothing
  if grep -q "could not be opened" "$2" 2>/dev/null; then
    echo "[$1] WARNING: the camera could not be opened, so the tracker did not run: this run proves nothing."; status=1
  elif ! grep -q "face model running" "$2" 2>/dev/null; then   # (a slow first start: MediaPipe never got going)
    echo "[$1] WARNING: the face model did not run within the time, so this run proves nothing (try a longer run:"
    echo "  ./verify-privacy.sh 60)."; status=1
  fi
}

check() {   # $1 = name, $2 = strace log
  local inet blocked
  inet=$(grep -oE 'inet_addr\("[^"]+"\)|inet_pton\(AF_INET6, "[^"]+"' "$2" | grep -oE '"[^"]+"' | tr -d '"' | sort | uniq -c)
  blocked=$(grep -cE 'socket\(AF_INET6?, .*= -1 EACCES' "$2")
  echo "[$1] Internet addresses used (should only be 127.0.0.1 / ::1):"
  echo "${inet:-  none}"
  echo "[$1] Internet sockets refused by the kernel lock (attempts by libraries): $blocked"
  if echo "$inet" | awk '{print $2}' | grep -vqE '^(127\.0\.0\.1|::1|)$'; then
    echo "[$1] WARNING: non-local address found - see $2"; status=1; return
  fi
  echo "[$1] OK: nothing left this machine. ($(grep -c . "$2") network-related calls checked)"
  rm -f "$2"
}

trace="strace -f -qq -e trace=socket,connect,sendto,sendmsg,sendmmsg,bind"
log=$(mktemp)
echo "Running the headless tracker for $secs s (udp output) under strace..."
cd "$here" && timeout -s INT "$secs" $trace -o "$log" "$py" -m unhindered --headless --output udp >/dev/null 2>&1
check headless "$log"

if command -v xvfb-run >/dev/null; then
  log=$(mktemp)
  cfgdir=$(mktemp -d)              # the app reads its own settings: a throwaway config with udp output
  mkdir -p "$cfgdir/unhindered"
  # voice commands on too (voice.py: the microphone is opened inside the same network lock)
  printf '%s\noutput = "udp"\nstart_tracking = true\nvoice_on = true\nintro_done = true\nwizard_done = true\n' "$camera" > "$cfgdir/unhindered/config.toml"
  echo "Running the app for $secs s (udp output, voice commands on, invisible display) under strace..."
  cd "$here" && XDG_CONFIG_HOME="$cfgdir" XDG_CACHE_HOME="$cfgdir" timeout -s INT "$secs" xvfb-run -a $trace -o "$log" "$py" -m unhindered >/dev/null 2>&1
  started app "$cfgdir/unhindered.log"
  rm -rf "$cfgdir"
  check app "$log"
  packaged="$here/build/dist/unhindered/unhindered"   # the installer's program (packaging/build-linux.sh)
  if [ -x "$packaged" ]; then
    log=$(mktemp)
    cfgdir=$(mktemp -d)
    mkdir -p "$cfgdir/unhindered"
    printf '%s\noutput = "udp"\nstart_tracking = true\nvoice_on = true\nintro_done = true\nwizard_done = true\n' "$camera" > "$cfgdir/unhindered/config.toml"
    echo "Running the packaged app for $secs s (same settings) under strace..."
    XDG_CONFIG_HOME="$cfgdir" XDG_CACHE_HOME="$cfgdir" XDG_DATA_HOME="$cfgdir" timeout -s INT "$secs" xvfb-run -a $trace -o "$log" "$packaged" >/dev/null 2>&1
    started packaged "$cfgdir/unhindered.log"
    rm -rf "$cfgdir"
    check packaged "$log"
  fi
else
  echo "[app] skipped: xvfb-run is not installed (sudo apt install xvfb)"
fi
exit $status

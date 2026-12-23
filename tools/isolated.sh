#!/bin/sh
# No inherited desktop, user bus or default Wine prefix. Limit temporary data to this test.
set -eu
cd "$(dirname "$0")/.."
umask 077
root=$(mktemp -d /tmp/winharbor-qa.XXXXXXXX)
export WINHARBOR_LANG=ja
export WINHARBOR_TEST_ROOT="$root"
export HOME="$root/検証 Home" XDG_RUNTIME_DIR="$root/runtime"
export XDG_DATA_HOME="$HOME/.local/share" XDG_STATE_HOME="$HOME/.local/state"
export XDG_CONFIG_HOME="$HOME/.config" XDG_CACHE_HOME="$HOME/.cache"
export GSETTINGS_BACKEND=memory GDK_BACKEND=x11 GSK_RENDERER=cairo
export XDG_CURRENT_DESKTOP=GNOME XDG_SESSION_TYPE=x11 LC_ALL=C.UTF-8
export XDG_DATA_DIRS=/usr/local/share:/usr/share GIO_USE_VFS=local
unset DISPLAY WAYLAND_DISPLAY SESSION_MANAGER DBUS_SESSION_BUS_ADDRESS XAUTHORITY
unset WINEPREFIX WINESERVER WINELOADER WINEARCH WINEDEBUG WINEDLLOVERRIDES
mkdir -p "$HOME" "$XDG_RUNTIME_DIR" "$XDG_CONFIG_HOME"
printf 'Test home: %s\n' "$root"
timeout 600s xvfb-run -a -s "-screen 0 1720x1152x24 -nolisten tcp" \
    dbus-run-session -- /usr/bin/python3 -I -X faulthandler "$@"
/usr/bin/python3 -I -c 'import shutil,sys; shutil.rmtree(sys.argv[1])' "$root"

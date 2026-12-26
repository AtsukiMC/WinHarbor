#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
mkdir -p build/fixtures
cd build/fixtures
for bits in 64 32; do
    case "$bits" in
        64) cc=x86_64-w64-mingw32-gcc; out=probe.exe ;;
        32) cc=i686-w64-mingw32-gcc; out=helper.exe ;;
    esac
    if ! command -v "$cc" >/dev/null; then cc="$cc-posix"; fi
    "$cc" -O2 -Wall -Wextra -Werror -municode -s -o "$out" ../../tests/fixtures/probe.c -ladvapi32 -luser32
    "$cc" -O2 -Wall -Wextra -Werror -municode -s -o "type$bits.exe" ../../tests/fixtures/type.c -lgdi32
    "$cc" -O2 -Wall -Wextra -Werror -municode -s -o "dwrite$bits.exe" ../../tests/fixtures/directwrite.c -ldwrite -lgdi32 -luuid
    "$cc" -O2 -Wall -Wextra -Werror -municode -s -o "window$bits.exe" ../../tests/fixtures/window.c -luser32
    if [ "$bits" = 64 ]; then
        "$cc" -O2 -Wall -Wextra -Werror -s -o diskspd-probe.exe ../../tests/fixtures/diskspd.c
        "$cc" -O2 -Wall -Wextra -Werror -s -o fileio.exe ../../tests/fixtures/fileio.c
        "$cc" -O2 -Wall -Wextra -Werror -municode -s -o arguments.exe ../../tests/fixtures/arguments.c
        "$cc" -O2 -Wall -Wextra -Werror -municode -mwindows -s -o graphical.exe ../../tests/fixtures/arguments.c
        "$cc" -O2 -Wall -Wextra -Werror -municode -s -o setup.exe ../../tests/fixtures/setup.c -lmsi
    fi
done
for source in package menu paths; do
    target=$source
    if [ "$source" = package ]; then target=probe; fi
    cp "../../tests/fixtures/$source.wxs" .
    wixl -o "$target.msi" "$source.wxs"
done

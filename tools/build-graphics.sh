#!/bin/sh
# Native PE probes for both architectures. No game files are required.
set -eu
cd "$(dirname "$0")/.."
mkdir -p build/graphics
for target in i686 x86_64; do
    cc="$target-w64-mingw32-gcc"
    if ! command -v "$cc" >/dev/null; then cc="$cc-posix"; fi
    for version in 8 9 10 11 12; do
        case "$version" in
            8) set -- ;;
            *) set -- "-ld3d$version" ;;
        esac
        "$cc" -Wall -Wextra -Werror -O2 -s "-DD3D=$version" tests/fixtures/graphics.c \
            -o "build/graphics/$target-d3d$version.exe" "$@" -ldxgi -ldxguid -luuid
    done
done

#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
mkdir -p build/fixtures
"${MCS:-mcs}" -target:winexe -platform:x86 -warnaserror -r:System.Windows.Forms -r:System.Drawing \
    -out:build/fixtures/Managed.exe tests/fixtures/Managed.cs

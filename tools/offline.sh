#!/bin/sh
# Linux / Ubuntu QA only. Run real Windows processes without network or the caller's HOME.
set -eu
[ "$(id -u)" -ne 0 ]
mode=${1:-}
input=${2:-}
if [ -n "$input" ]; then input=$(realpath "$input"); fi
wine_root=
case "$mode" in
    wayland|games|games-local|games-portable|heroic|mono|mono-ui|discord|line|line-client|fonts|directwrite|font-ui|editor|ime|sakura-ime|sakura-clipboard|sakura|sakura-library|sakura-setup|sakura-kde|choose|choose-*|catalog|readers|office|login-chrome) if [ -n "${3:-}" ]; then wine_root=$(realpath "$3"); fi ;;
esac
cd "$(dirname "$0")/.."
umask 077
locale_name=C.UTF-8
path=/usr/bin:/bin
root=/tmp/winharbor-qa.offline
home=$root/home
screen="-screen 0 1366x900x24 -extension GLX -nolisten tcp"
case "$mode" in
    links|portal|tray)
        # Only reuse the verified, newly created MSIX test installation. An
        # arbitrary HOME must never be mounted in the browser test.
        root=$(realpath "${WINHARBOR_TEST_ROOT:?Run make test-links}")
        case "$root" in
            /tmp/winharbor-qa.????????) ;;
            *) echo "Unexpected test root." >&2; exit 2 ;;
        esac
        home="$root/検証 Home"
        [ "$input" = "$home" ] && [ -f "$root/verified-for-browser" ] || exit 2
        locale_name=ja_JP.UTF-8
        testfile=browser_flow.py
        mkdir -p build
        output=$(mktemp -d "$PWD/build/browser.XXXXXXXX")
        printf 'Evidence: %s\n' "$output"
        set -- --bind "$home" "$home" --bind "$output" /evidence \
            --ro-bind /sys /sys \
            --ro-bind /etc/machine-id /etc/machine-id --ro-bind /etc/os-release /etc/os-release \
            --ro-bind /etc/ssl /etc/ssl --tmpfs /dev/shm \
            --setenv XDG_CURRENT_DESKTOP GNOME --setenv XDG_SESSION_TYPE x11 \
            --setenv GIO_USE_VFS local --setenv GSETTINGS_BACKEND memory --setenv GTK_A11Y none
        if [ "$mode" = tray ]; then
            testfile=tray_flow.py
            if [ "${WINHARBOR_TEST_REPEAT_TRAY:-0}" = 1 ]; then
                set -- "$@" --setenv WINHARBOR_TEST_REPEAT_TRAY 1
            fi
            set -- "$@" --ro-bind "$PWD/tests/gtk_flow.py" /project/tests/gtk_flow.py \
                --ro-bind "$PWD/tests/browser_flow.py" /project/tests/browser_flow.py \
                --bind "$output" /project/build/ui --setenv GDK_BACKEND x11 --setenv GSK_RENDERER cairo
            if [ "${WINHARBOR_TEST_GNOME_TRAY:-0}" = 1 ]; then
                screen="-screen 0 1366x900x24 +extension GLX -nolisten tcp"
                set -- "$@" --ro-bind /etc/xdg /etc/xdg --ro-bind /etc/dbus-1 /etc/dbus-1 \
                    --setenv WINHARBOR_TEST_GNOME_TRAY 1 --setenv XDG_CURRENT_DESKTOP ubuntu:GNOME \
                    --setenv LIBGL_ALWAYS_SOFTWARE 1 \
                    --setenv __EGL_VENDOR_LIBRARY_FILENAMES /usr/share/glvnd/egl_vendor.d/50_mesa.json
            elif [ -n "${WM_STAGE:-}" ]; then
                set -- "$@" --ro-bind "$(realpath "$WM_STAGE")" /opt/test-wm
            else
                set -- "$@" --ro-bind /etc/xdg/openbox /etc/xdg/openbox
            fi
        else
            [ -x /opt/google/chrome/chrome ] || { echo "Google Chrome is required." >&2; exit 2; }
            set -- "$@" --ro-bind /opt/google/chrome /opt/google/chrome
        fi
        if [ "$mode" = portal ]; then
            # Allow activation on the *private* session bus, still offline.
            set -- "$@" --ro-bind /etc/dbus-1 /etc/dbus-1 --setenv WINHARBOR_TEST_PORTAL 1
        elif [ "$mode" != tray ] || [ "${WINHARBOR_TEST_GNOME_TRAY:-0}" != 1 ]; then
            set -- "$@" --tmpfs /usr/share/dbus-1/services
        fi
        ;;
    fonts|directwrite)
        testfile=${mode}_flow.py
        locale_name=ja_JP.UTF-8
        mkdir -p build
        output=$(mktemp -d "$PWD/build/fonts.XXXXXXXX")
        printf 'Evidence: %s\n' "$output"
        set -- --bind "$output" /evidence --ro-bind "$PWD/build/fixtures" /project/build/fixtures
        if [ -n "$input" ]; then
            set -- "$@" --tmpfs /usr/share/fonts/opentype --tmpfs /usr/share/fonts/truetype
            if [ "$mode" = directwrite ]; then
                file=fonts-noto-cjk_20230817+repack1-3_all.deb
                set -- "$@" --ro-bind "$input/$file" "/inputs/$file"
            else
                for file in fonts-ipafont-gothic_00303-21ubuntu1_all.deb fonts-ipafont-mincho_00303-21ubuntu1_all.deb; do
                    set -- "$@" --ro-bind "$input/$file" "/inputs/$file"
                done
            fi
        elif [ -d /usr/local/share/fonts ]; then
            set -- "$@" --ro-bind /usr/local/share/fonts /usr/local/share/fonts
        fi
        ;;
    font-ui)
        testfile=font_ui.py
        file=fonts-noto-cjk_20230817+repack1-3_all.deb
        [ -n "$input" ] || { echo "Set FONTS_DIR. See docs/TESTING.md." >&2; exit 2; }
        mkdir -p build
        output=$(mktemp -d "$PWD/build/font-ui.XXXXXXXX")
        printf 'Evidence: %s\n' "$output"
        locale_name=ja_JP.UTF-8
        set -- --ro-bind "$input/$file" "/inputs/$file" --bind "$output" /project/build/ui \
            --ro-bind "$PWD/tests/gtk_flow.py" /project/tests/gtk_flow.py \
            --ro-bind /etc/machine-id /etc/machine-id --ro-bind /etc/os-release /etc/os-release \
            --tmpfs /usr/share/fonts/opentype/noto --setenv XDG_CURRENT_DESKTOP GNOME \
            --setenv GIO_USE_VFS local --setenv GSETTINGS_BACKEND memory --setenv GTK_A11Y none \
            --setenv GDK_BACKEND x11 --setenv GSK_RENDERER cairo
        ;;
    diskmark)
        testfile=diskmark_flow.py
        wine_root=$input
        [ -f "${CDM_DIR:-}/DiskMark64.exe" ] || { echo "Set CDM_DIR" >&2; exit 2; }
        mkdir -p build
        output=$(mktemp -d "$PWD/build/diskmark.XXXXXXXX")
        printf 'Evidence: %s\n' "$output"
        set -- --ro-bind /sys/devices/system /sys/devices/system \
            --ro-bind "$CDM_DIR/DiskMark64.exe" /inputs/DiskMark64.exe \
            --ro-bind "$CDM_DIR/CdmResource" /inputs/CdmResource --bind "$output" /evidence
        ;;
    diskspd)
        testfile=diskspd_flow.py
        wine_root=$input
        [ -f "${DISKSPD_EXE:-}" ] || { echo "Set DISKSPD_EXE. See docs/TESTING.md." >&2; exit 2; }
        mkdir -p build
        output=$(mktemp -d "$PWD/build/diskspd.XXXXXXXX")
        printf 'Evidence: %s\n' "$output"
        # The bundled DiskSpd needs the CPU topology even when only reading a file.
        set -- --ro-bind /sys/devices/system /sys/devices/system \
            --ro-bind "$PWD/build/fixtures/diskspd-probe.exe" /project/build/fixtures/diskspd-probe.exe \
            --ro-bind "$DISKSPD_EXE" /inputs/DiskSpd64.exe --ro-bind "$PWD/tests/fileio_flow.py" /project/tests/fileio_flow.py \
            --bind "$output" /evidence
        ;;
    fileio)
        testfile=fileio_flow.py
        wine_root=$input
        mkdir -p build
        output=$(mktemp -d "$PWD/build/io.XXXXXXXX")
        printf 'Evidence: %s\n' "$output"
        set -- --ro-bind "$PWD/build/fixtures/fileio.exe" /project/build/fixtures/fileio.exe \
            --bind "$output" /evidence
        ;;
    wine|mixed|stop|xbox-cmd)
        testfile=real_wine.py
        if [ "$mode" = stop ]; then testfile=stop_flow.py; fi
        if [ "$mode" = xbox-cmd ]; then testfile=xbox_cmd.py; fi
        wine_root=$input
        set -- --ro-bind "$PWD/build/fixtures" /project/build/fixtures
        if [ "$mode" = mixed ] && [ -z "$wine_root" ]; then
            echo "test-mixed requires WINE_ROOT." >&2; exit 2
        fi
        ;;
    line|line-client)
        testfile=line_flow.py
        if [ ! -f "$input" ] || [ ! -f "${LINE_BOOTSTRAP:-}" ]; then
            echo "Set LINE_BOOTSTRAP and LINE_FULL. See docs/TESTING.md." >&2
            exit 2
        fi
        locale_name=ja_JP.UTF-8
        mkdir -p build
        output=$(mktemp -d "$PWD/build/$mode.XXXXXXXX")
        printf 'Evidence: %s\n' "$output"
        set -- --bind "$output" /project/build/ui \
            --ro-bind "$LINE_BOOTSTRAP" /inputs/bootstrap.exe --ro-bind "$input" /inputs/LineInst.exe \
            --ro-bind "$PWD/tests/gtk_flow.py" /project/tests/gtk_flow.py \
            --setenv GDK_BACKEND x11 --setenv GSK_RENDERER cairo --setenv GTK_A11Y none \
            --setenv GSETTINGS_BACKEND memory --setenv GIO_USE_VFS local
        if [ "$mode" = line-client ]; then
            : "${LINE_BIN:?Set LINE_BIN to the directory containing LineLauncher.exe}"
            testfile=line_client_flow.py
            set -- "$@" --ro-bind "$LINE_BIN/LineLauncher.exe" /inputs/LineLauncher.exe \
                --ro-bind "$LINE_BIN/26.7.0.4043/LINE.exe" /inputs/LINE.exe
        fi
        ;;
    mono|mono-ui|discord)
        testfile=mono_flow.py
        [ -n "$input" ] || { echo "Set MONO_DIR. See docs/TESTING.md." >&2; exit 2; }
        mkdir -p build
        output=$(mktemp -d "$PWD/build/$mode.XXXXXXXX")
        printf 'Evidence: %s\n' "$output"
        if locale -a | grep -qi '^ja_JP\.utf8$'; then locale_name=ja_JP.UTF-8; fi
        set -- --bind "$output" /evidence
        if [ "$mode" = discord ]; then
            testfile=discord_flow.py
            [ -f "${DISCORD_SETUP:-}" ] || { echo "Set DISCORD_SETUP. See docs/TESTING.md." >&2; exit 2; }
            screen="-screen 0 1366x900x24 +extension GLX -nolisten tcp"
            set -- "$@" --ro-bind "$DISCORD_SETUP" /inputs/DiscordSetup.exe --tmpfs /dev/shm \
                --ro-bind /sys /sys --ro-bind /etc/machine-id /etc/machine-id --setenv LIBGL_ALWAYS_SOFTWARE 1 \
                --setenv __EGL_VENDOR_LIBRARY_FILENAMES /usr/share/glvnd/egl_vendor.d/50_mesa.json
        else
            set -- "$@" --ro-bind "$PWD/build/fixtures/Managed.exe" "/inputs/日本語 Forms.exe"
            if [ "$mode" = mono-ui ]; then testfile=mono_ui.py; fi
        fi
        if [ "$mode" != mono ]; then
            set -- "$@" --bind "$output" /project/build/ui \
                --ro-bind "$PWD/tests/gtk_flow.py" /project/tests/gtk_flow.py \
                --setenv GDK_BACKEND x11 --setenv GSK_RENDERER cairo --setenv GTK_A11Y none \
                --setenv GSETTINGS_BACKEND memory --setenv GIO_USE_VFS local
        fi
        for file in "$input"/wine-mono-*-x86.msi; do
            [ -f "$file" ] || { echo "No Wine Mono MSI in MONO_DIR." >&2; exit 2; }
            set -- "$@" --ro-bind "$file" "/inputs/${file##*/}"
        done
        ;;
    readers|catalog|office|login-chrome)
        testfile=${mode}_flow.py
        if [ "$mode" != login-chrome ] && [ -z "$input" ]; then
            echo "Set READERS_DIR, CATALOG_DIR or OFFICE_DIR. See docs/TESTING.md." >&2; exit 2
        fi
        locale_name=ja_JP.UTF-8
        mkdir -p build
        output=$(mktemp -d "$PWD/build/$mode.XXXXXXXX")
        printf 'Evidence: %s\n' "$output"
        set -- --bind "$output" /evidence --setenv LP_NUM_THREADS 2 \
            --ro-bind "$PWD/tests/desktop_session.py" /project/tests/desktop_session.py
        if [ -n "${WM_STAGE:-}" ]; then
            set -- "$@" --ro-bind "$(realpath "$WM_STAGE")" /opt/test-wm
        else
            [ -x /usr/bin/openbox ] || { echo "Openbox is required for test-$mode." >&2; exit 2; }
            set -- "$@" --ro-bind /etc/xdg/openbox /etc/xdg/openbox
        fi
        if [ "$mode" = login-chrome ]; then
            testfile=login_chrome.py
            [ -x /opt/google/chrome/chrome ] || { echo "Google Chrome is required." >&2; exit 2; }
            set -- "$@" --ro-bind /opt/google/chrome /opt/google/chrome \
                --ro-bind "$PWD/build/fixtures/probe.exe" /project/build/fixtures/probe.exe \
                --ro-bind /sys /sys --ro-bind /etc/machine-id /etc/machine-id \
                --ro-bind /etc/os-release /etc/os-release --tmpfs /dev/shm --tmpfs /usr/share/dbus-1/services \
                --setenv XDG_CURRENT_DESKTOP GNOME --setenv XDG_SESSION_TYPE x11 \
                --setenv GIO_USE_VFS local --setenv GSETTINGS_BACKEND memory --setenv GTK_A11Y none
        elif [ "$mode" = office ]; then
            filename=LibreOffice_26.8.3_Win_x86-64.msi
            [ -f "$input/$filename" ] || { echo "Missing $filename" >&2; exit 2; }
            set -- "$@" --ro-bind "$input/$filename" "/inputs/$filename" --ro-bind /etc/libreoffice /etc/libreoffice
        else
            for file in SumatraPDF-3.6.1-64.zip qView-7.1-win64.zip vlc-3.0.24-win64.zip; do
                [ -f "$input/$file" ] || { echo "Missing $file" >&2; exit 2; }
                set -- "$@" --ro-bind "$input/$file" "/inputs/$file"
            done
            if [ "$mode" = catalog ]; then
                file=npp.8.9.9.1.portable.x64.zip
                [ -f "$input/$file" ] || { echo "Missing $file" >&2; exit 2; }
                set -- "$@" --ro-bind "$input/$file" "/inputs/$file" --bind "$output" /project/build/ui \
                    --ro-bind /etc/dbus-1 /etc/dbus-1 --ro-bind /etc/machine-id /etc/machine-id \
                    --ro-bind /etc/os-release /etc/os-release --tmpfs /dev/shm --tmpfs /usr/share/dbus-1/services \
                    --setenv GDK_BACKEND x11 --setenv GSK_RENDERER cairo --setenv GTK_A11Y none \
                    --setenv GIO_USE_VFS local --setenv GSETTINGS_BACKEND memory
                for helper in gtk_flow editor_flow readers_flow; do
                    set -- "$@" --ro-bind "$PWD/tests/$helper.py" "/project/tests/$helper.py"
                done
            fi
        fi
        ;;
    sakura|sakura-library|sakura-setup|sakura-kde|choose|choose-*)
        locale_name=ja_JP.UTF-8
        screen="-screen 0 1720x1152x24 -extension GLX -nolisten tcp"
        testfile=choose_flow.py
        case "$mode" in
            choose|choose-kde|choose-zip|choose-once|choose-dual|choose-manager) file=Notepad4_ja_x64_v26.12r6496.zip ;;
            choose-x86) file=Notepad4_ja_Win32_v26.12r6496.zip ;;
            choose-image|choose-manager-image) file=JPEGView_1.3.46.zip ;;
            choose-msi|choose-setup) input=$PWD/build/fixtures; file=menu.msi ;;
            choose-*) echo "Unsupported chooser test: $mode" >&2; exit 2 ;;
            sakura*)
                testfile=sakura_flow.py
                kind=Exe
                if [ "$mode" = sakura-setup ]; then kind=Installer; fi
                file=sakura-tag-v2.4.3-build2916-fe1a4a281-Win32-Release-$kind.zip
                ;;
        esac
        if [ -z "$input" ] || [ ! -f "$input/$file" ]; then
            echo "Missing $file. See docs/TESTING.md." >&2
            exit 2
        fi
        mkdir -p build
        output=$(mktemp -d "$PWD/build/$mode.XXXXXXXX")
        printf 'Evidence: %s\n' "$output"
        set -- --ro-bind "$input/$file" "/inputs/$file" --bind "$output" /project/build/desktop \
            --ro-bind "$PWD/tests/desktop_support.py" /project/tests/desktop_support.py \
            --ro-bind /etc/dbus-1 /etc/dbus-1 --ro-bind /etc/machine-id /etc/machine-id \
            --ro-bind /etc/os-release /etc/os-release --tmpfs /dev/shm \
            --setenv XDG_CONFIG_HOME "$home/.config" --setenv XDG_DATA_HOME "$home/.local/share" \
            --setenv XDG_CURRENT_DESKTOP GNOME --setenv XDG_SESSION_TYPE x11 \
            --setenv GIO_USE_VFS local --setenv GSETTINGS_BACKEND memory \
            --setenv GDK_BACKEND x11 --setenv GSK_RENDERER cairo --setenv GTK_A11Y atspi \
            --setenv LANGUAGE en
        if [ "$testfile" = choose_flow.py ]; then
            set -- "$@" --setenv WINHARBOR_CHOOSER "$mode" --setenv LANGUAGE ja
            case "$mode" in
                choose-setup) set -- "$@" --ro-bind "$PWD/build/fixtures/setup.exe" /opt/setup.exe ;;
                choose-dual) set -- "$@" --ro-bind "$PWD/build/fixtures/arguments.exe" /opt/arguments.exe ;;
            esac
        else
            set -- "$@" --setenv WINHARBOR_TEST_SAKURA "$kind"
        fi
        if [ "$mode" = sakura-library ]; then
            set -- "$@" --setenv WINHARBOR_TEST_LIBRARY 1
        fi
        if [ "$mode" = sakura-kde ] || [ "$mode" = choose-kde ]; then
            set -- "$@" --setenv WINHARBOR_TEST_DOLPHIN 1 \
                --ro-bind "$PWD/tests/dolphin_flow.py" /project/tests/dolphin_flow.py
            if [ -n "${KDE_STAGE:-}" ]; then
                set -- "$@" --ro-bind "$(realpath "$KDE_STAGE")" /opt/test-kde --setenv KDE_STAGE /opt/test-kde
            fi
        fi
        ;;
    editor|ime|sakura-ime|sakura-clipboard)
        [ -n "$input" ] || { echo "Provide the editor ZIP directory. See docs/TESTING.md." >&2; exit 2; }
        locale_name=ja_JP.UTF-8
        mkdir -p build
        output=$(mktemp -d "$PWD/build/editor.XXXXXXXX")
        printf 'Evidence: %s\n' "$output"
        set -- --bind "$output" /evidence
        if [ "$mode" = editor ] || [ "$mode" = sakura-clipboard ]; then
            set -- "$@" --setenv GSK_RENDERER cairo --setenv GTK_A11Y none \
                --setenv GTK_IM_MODULE gtk-im-context-simple
        else
            # The daemon and input method only see the private display, bus and HOME.
            set -- "$@" --ro-bind /etc/machine-id /etc/machine-id --ro-bind /etc/os-release /etc/os-release \
                --setenv WINHARBOR_TEST_IME 1 --setenv XMODIFIERS @im=ibus --setenv LANG "$locale_name" \
                --setenv XDG_SESSION_TYPE x11 --setenv GIO_USE_VFS local --setenv GSETTINGS_BACKEND memory
        fi
        case "$mode" in
            sakura-ime|sakura-clipboard)
                testfile=sakura_input.py
                file=sakura-tag-v2.4.3-build2916-fe1a4a281-Win32-Release-Exe.zip
                [ -f "$input/$file" ] || { echo "Missing $file" >&2; exit 2; }
                set -- "$@" --ro-bind "$PWD/tests/editor_flow.py" /project/tests/editor_flow.py \
                    --ro-bind "$input/$file" "/inputs/$file"
                ;;
            *)
                testfile=editor_flow.py
                for file in npp.8.9.9.1.portable.x64.zip npp.8.9.9.1.portable.zip; do
                    [ -f "$input/$file" ] || { echo "Missing $file" >&2; exit 2; }
                    set -- "$@" --ro-bind "$input/$file" "/inputs/$file"
                done
                ;;
        esac
        ;;
    sevenzip)
        testfile=sevenzip.py
        [ -n "$input" ] || { echo "SEVENZIP_DIR is required. See docs/TESTING.md." >&2; exit 2; }
        (
            cd "$input"
            sha256sum -c - <<'HASHES'
6dc822569e777d9a3ecd5ffcbc22b55600af87e6c5d9810a64e8566cf5a4af9f  7z2606-x64.msi
5e38f80c3752de43887e7a99ad10668c14bf64dcc929a636510b54616ea7dec7  7z2606.exe
HASHES
        )
        # The only writable host path is a newly created evidence directory.
        mkdir -p build
        output=$(mktemp -d "$PWD/build/7zip.XXXXXXXX")
        printf 'Evidence: %s\n' "$output"
        if locale -a | grep -qi '^ja_JP\.utf8$'; then locale_name=ja_JP.UTF-8; fi
        printf 'Locale: %s\n' "$locale_name"
        set -- --ro-bind "$input/7z2606-x64.msi" /inputs/7z2606-x64.msi \
            --ro-bind "$input/7z2606.exe" /inputs/7z2606.exe --bind "$output" /evidence
        ;;
    heroic|heroic-proton)
        testfile=heroic_flow.py
        if [ -z "$input" ] || [ -z "${HEROIC_DEB:-}" ] || { [ "$mode" = heroic ] && [ -z "$wine_root" ]; }; then
            echo "Set HEROIC_DEB, GAMES_DIR and the correct runtime. See docs/TESTING.md." >&2; exit 2
        fi
        mkdir -p build
        output=$(mktemp -d "$PWD/build/heroic.XXXXXXXX")
        printf 'Evidence: %s\n' "$output"
        if locale -a | grep -qi '^ja_JP\.utf8$'; then locale_name=ja_JP.UTF-8; fi
        set -- --bind "$output" /evidence --ro-bind "$HEROIC_DEB" /inputs/Heroic.deb \
            --symlink /tmp/client/opt/Heroic /opt/Heroic --ro-bind /etc/ssl /etc/ssl \
            --ro-bind "$PWD/tests/games_flow.py" /project/tests/games_flow.py \
            --ro-bind /etc/os-release /etc/os-release --ro-bind /sys /sys \
            --ro-bind /etc/machine-id /etc/machine-id --tmpfs /dev/shm \
            --setenv XDG_CURRENT_DESKTOP GNOME --setenv XDG_SESSION_TYPE x11
        if [ "$mode" = heroic-proton ]; then
            # Use Mesa in this virtual display. The host may have vendor drivers
            # for hardware that isn't available inside the test environment.
            screen="-screen 0 1366x900x24 -nolisten tcp"
            locale_name=ja_JP.UTF-8
            [ -n "${PROTON_DIR:-}" ] || { echo "Set PROTON_DIR. See docs/TESTING.md." >&2; exit 2; }
            vendor=/usr/share/glvnd/egl_vendor.d
            vulkan=/usr/share/vulkan/icd.d
            set -- "$@" --setenv WINHARBOR_TEST_PROTON 1 --ro-bind /etc/vulkan /etc/vulkan \
                --tmpfs "$vendor" --ro-bind "$vendor/50_mesa.json" "$vendor/50_mesa.json" \
                --tmpfs "$vulkan" --ro-bind "$vulkan/lvp_icd.json" "$vulkan/lvp_icd.json" \
                --symlink /tmp/toolset/umu/umu-run /usr/local/bin/umu-run
            for file in umu-launcher-1.4.4-zipapp.tar GE-Proton11-19-x86_64.tar.gz SteamLinuxRuntime_4.tar.xz; do
                set -- "$@" --ro-bind "$PROTON_DIR/$file" "/inputs/$file"
            done
        fi
        for file in openttd-15.3-windows-win64.zip opengfx-8.0-all.zip; do
            set -- "$@" --ro-bind "$input/$file" "/inputs/$file"
        done
        ;;
    games|games-local|games-portable)
        testfile=games_flow.py
        if [ -z "$input" ] || [ -z "${DIRECTX_DIR:-}" ]; then
            echo "Set GAMES_DIR and DIRECTX_DIR. See docs/TESTING.md." >&2; exit 2;
        fi
        mkdir -p build
        output=$(mktemp -d "$PWD/build/games.XXXXXXXX")
        printf 'Evidence: %s\n' "$output"
        if locale -a | grep -qi '^ja_JP\.utf8$'; then locale_name=ja_JP.UTF-8; fi
        # Wine needs GLX for the display surface, even with Vulkan rendering.
        screen="-screen 0 1366x900x24 -nolisten tcp"
        set -- --bind "$output" /evidence --ro-bind /sys /sys --ro-bind /etc/vulkan /etc/vulkan \
            --setenv __GLX_VENDOR_LIBRARY_NAME mesa --setenv LIBGL_ALWAYS_SOFTWARE 1 \
            --setenv LP_NUM_THREADS 2 --setenv GALLIUM_DRIVER llvmpipe
        for device in /dev/dri/renderD* /dev/nvidia[0-9]* /dev/nvidiactl /dev/nvidia-uvm /dev/nvidia-modeset; do
            if [ -c "$device" ]; then set -- "$@" --dev-bind "$device" "$device"; fi
        done
        for file in openttd-15.3-windows-win64.zip opengfx-8.0-all.zip SuperTux-v0.7.0.1-win32-portable.zip; do
            set -- "$@" --ro-bind "$input/$file" "/inputs/$file"
        done
        for file in dxvk-3.2.1.tar.gz vkd3d-proton-3.2.tar.zst; do
            set -- "$@" --ro-bind "$DIRECTX_DIR/$file" "/inputs/$file"
        done
        if [ "$mode" = games-portable ]; then
            set -- "$@" --setenv TEST_PORTABLE_GAMES 1
        fi
        if [ "$mode" = games-local ]; then
            set -- "$@" --unshare-user --disable-userns --assert-userns-disabled --setenv TEST_LOCAL_DLLS 1
        fi
        ;;
    wayland)
        testfile=wayland_flow.py
        if locale -a | grep -qi '^ja_JP\.utf8$'; then locale_name=ja_JP.UTF-8; fi
        mkdir -p build
        output=$(mktemp -d "$PWD/build/wayland.XXXXXXXX")
        printf 'Evidence: %s\n' "$output"
        set -- --bind "$output" /evidence
        if [ -n "$input" ]; then
            [ -x "$input/usr/bin/weston" ] || { echo "Missing Weston in WESTON_ROOT." >&2; exit 2; }
            set -- "$@" --ro-bind "$input/usr" /opt/weston
        fi
        ;;
    *) echo "Usage: $0 wine|mixed|fileio|diskspd|diskmark|fonts|directwrite|font-ui|stop|mono|mono-ui|discord|line|line-client|xbox-cmd|editor|ime|sakura-ime|sakura-clipboard|sakura|sakura-library|sakura-setup|sakura-kde|choose|choose-x86|choose-kde|choose-image|choose-zip|choose-msi|choose-setup|choose-once|choose-dual|choose-manager|choose-manager-image|catalog|readers|office|login-chrome|sevenzip|games|games-local|games-portable|heroic|heroic-proton|wayland|links|portal|tray [directory] [wine-root]" >&2; exit 2 ;;
esac
if [ -n "$wine_root" ]; then
    if [ ! -x "$wine_root/bin/wine" ] || [ ! -x "$wine_root/bin/wineserver" ]; then
        echo "WINE_ROOT must contain bin/wine and bin/wineserver." >&2; exit 2
    fi
    set -- "$@" --ro-bind "$wine_root" /opt/test-wine
    if [ "$mode" = mixed ]; then
        set -- "$@" --setenv WINHARBOR_TEST_WINE /opt/test-wine/bin/wine
    else
        path=/opt/test-wine/bin:$path
    fi
fi
set -- "$@" --chdir /project /usr/bin/xvfb-run -a -s "$screen"
case "$mode" in
    heroic|heroic-proton|tray|ime|sakura-ime|catalog|sakura|sakura-library|sakura-setup|sakura-kde|choose|choose-*|font-ui|discord|line|line-client|login-chrome) set -- "$@" /usr/bin/dbus-run-session -- ;;
esac
timeout 420s bwrap --die-with-parent --unshare-all --new-session \
    --ro-bind /usr /usr --tmpfs /usr/local --symlink usr/lib /lib --symlink usr/bin /bin \
    --symlink usr/lib64 /lib64 --symlink usr/sbin /sbin --proc /proc --dev /dev \
    --ro-bind /etc/fonts /etc/fonts --ro-bind /etc/alternatives /etc/alternatives \
    --ro-bind /etc/ld.so.cache /etc/ld.so.cache --ro-bind /etc/passwd /etc/passwd \
    --ro-bind /etc/group /etc/group --ro-bind /etc/localtime /etc/localtime \
    --tmpfs /tmp --tmpfs /run --perms 0700 --dir "$home" --perms 0700 --dir /tmp/runtime --dir /var/cache \
    --dir /var/lib/xkb --ro-bind /etc/X11 /etc/X11 \
    --ro-bind "$PWD/dist/winharbor" /project/dist/winharbor \
    --ro-bind "$PWD/tests/$testfile" "/project/tests/$testfile" \
    --clearenv --setenv LC_ALL "$locale_name" --setenv XDG_RUNTIME_DIR /tmp/runtime \
    --setenv HOME "$home" --setenv WINHARBOR_TEST_ROOT "$root" \
    --setenv PATH "$path" --setenv USER "$(id -un)" --setenv LOGNAME "$(id -un)" "$@" \
    /usr/bin/python3 -I "tests/$testfile"

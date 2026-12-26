PYTHON ?= /usr/bin/python3
RUFF ?= ruff
SHELLCHECK ?= shellcheck
CHOOSER_TESTS := test-choose test-choose-x86 test-choose-kde test-choose-image test-choose-zip \
                 test-choose-msi test-choose-setup test-choose-once test-choose-dual \
                 test-choose-manager test-choose-manager-image

.PHONY: build deb rpm arch check lint test test-everyday fixtures test-wine test-linux-wine test-offline test-mixed test-ui test-background test-desktop test-actions test-first-run \
        test-kde test-package test-sevenzip test-wayland test-graphics test-game-install test-games \
        test-pc test-xbox test-msix test-links test-portal test-games-local test-games-portable test-upgrade test-upgrade-links test-mono test-mono-ui \
        test-redistributables test-xbox-cmd test-login-ui test-login-window test-login-chrome test-fileio test-stop test-stop-ui test-folders test-fonts test-directwrite test-font-ui test-game-ui test-heroic test-heroic-proton test-diskspd test-diskmark \
        test-chooser-ui $(CHOOSER_TESTS) \
        test-editor test-ime test-readers test-office test-portable test-downloads test-catalog test-sakura test-sakura-library test-sakura-setup test-sakura-kde test-sakura-ime test-sakura-clipboard \
        test-window-ui test-tray test-tray-repeat test-tray-gnome test-discord test-line test-line-desktop test-line-client test-library install uninstall

build:
	$(PYTHON) -I tools/build.py
	dist/winharbor --version

deb rpm arch: build
	$(PYTHON) -I tools/native.py $@

check: lint test

lint:
	$(RUFF) check --isolated --no-cache winharbor tests tools __main__.py
	$(SHELLCHECK) tools/*.sh

test: build
	WINHARBOR_LANG=ja $(PYTHON) -m unittest discover -s tests -p 'test_*.py' -v

fixtures:
	sh tools/build-fixtures.sh

test-linux-wine: build fixtures
	test -d "$(WINE_PACKAGES)"
	sh tools/isolated.sh tests/linux_wine.py "$(WINE_PACKAGES)"

test-wine: build fixtures
	sh tools/isolated.sh tests/real_wine.py

test-fonts: build fixtures
	sh tools/offline.sh fonts "$(FONTS_DIR)" "$(WINE_ROOT)"

test-directwrite: build fixtures
	sh tools/offline.sh directwrite "$(FONTS_DIR)" "$(WINE_ROOT)"

test-font-ui: build
	sh tools/offline.sh font-ui "$(FONTS_DIR)" "$(WINE_ROOT)"

test-game-ui: build fixtures
	sh tools/isolated.sh tests/play_ui.py

test-library: build fixtures
	sh tools/isolated.sh tests/library_flow.py

test-folders: build fixtures
	sh tools/isolated.sh tests/folders_ui.py

test-stop-ui: build fixtures
	sh tools/isolated.sh tests/stop_ui.py

test-window-ui: build fixtures
	sh tools/isolated.sh tests/stop_ui.py --with-wm

test-stop: build fixtures
	sh tools/offline.sh stop "$(WINE_ROOT)"

test-diskmark: build
	CDM_DIR="$(CDM_DIR)" sh tools/offline.sh diskmark "$(WINE_ROOT)"

test-diskspd: build fixtures
	DISKSPD_EXE="$(DISKSPD_EXE)" sh tools/offline.sh diskspd "$(WINE_ROOT)"

test-portable: build fixtures
	sh tools/isolated.sh tests/portable_ui.py

test-downloads: build fixtures
	sh tools/isolated.sh tests/downloads_ui.py

test-catalog: build
	WM_STAGE="$(WM_STAGE)" sh tools/offline.sh catalog "$(CATALOG_DIR)" "$(WINE_ROOT)"

test-chooser-ui: build fixtures
	sh tools/isolated.sh tests/chooser_ui.py
	sh tools/isolated.sh tests/chooser_types.py

test-choose-msi test-choose-setup test-choose-dual: fixtures

$(CHOOSER_TESTS): build
	KDE_STAGE="$(KDE_STAGE)" sh tools/offline.sh $(patsubst test-%,%,$@) "$(CHOOSER_DIR)" "$(WINE_ROOT)"

test-sakura test-sakura-library test-sakura-setup test-sakura-kde test-sakura-ime test-sakura-clipboard: build
	KDE_STAGE="$(KDE_STAGE)" sh tools/offline.sh $(patsubst test-%,%,$@) "$(SAKURA_DIR)" "$(WINE_ROOT)"

test-readers: build
	WM_STAGE="$(WM_STAGE)" sh tools/offline.sh readers "$(READERS_DIR)" "$(WINE_ROOT)"

test-office: build
	WM_STAGE="$(WM_STAGE)" sh tools/offline.sh office "$(OFFICE_DIR)" "$(WINE_ROOT)"

test-editor test-ime: build
	sh tools/offline.sh $(patsubst test-%,%,$@) "$(EDITOR_DIR)" "$(WINE_ROOT)"

test-fileio: build fixtures
	sh tools/offline.sh fileio "$(WINE_ROOT)"

test-offline: build fixtures
	sh tools/offline.sh wine "$(WINE_ROOT)"

test-mixed: build fixtures
	sh tools/offline.sh mixed "$(WINE_ROOT)"

test-ui: build fixtures
	sh tools/isolated.sh tests/gtk_flow.py

test-everyday: build fixtures
	WINHARBOR_TEST_SCALE=1 sh tools/isolated.sh tests/keyboard_ui.py
	WINHARBOR_TEST_SCALE=1.25 sh tools/isolated.sh tests/keyboard_ui.py
	sh tools/isolated.sh tests/launch_choices_ui.py
	sh tools/isolated.sh tests/app_rows_ui.py
	sh tools/isolated.sh tests/everyday_ui.py
	sh tools/isolated.sh tests/setup_result_ui.py
	sh tools/isolated.sh tests/update_ui.py
	sh tools/isolated.sh tests/recovery_ui.py

test-background: build
	sh tools/isolated.sh tests/background_ui.py

test-login-ui: build fixtures
	sh tools/isolated.sh tests/login_ui.py

test-login-window: build fixtures
	sh tools/isolated.sh tests/login_ui.py --with-wm

test-login-chrome: build fixtures
	WM_STAGE="$(WM_STAGE)" sh tools/offline.sh login-chrome "" "$(WINE_ROOT)"

test-game-install: build fixtures
	COMPONENT_DIR="$(COMPONENT_DIR)" sh tools/isolated.sh tests/gtk_flow.py --game-install

test-desktop: build fixtures
	sh tools/isolated.sh tests/nautilus_flow.py

test-actions: build fixtures
	sh tools/isolated.sh tests/desktop_actions.py

test-first-run: build
	sh tools/isolated.sh tests/first_run.py

test-kde: build fixtures
	sh tools/isolated.sh tests/dolphin_flow.py

test-package: build fixtures
	sh tools/isolated.sh tests/portable.py

test-upgrade: build fixtures
	PREVIOUS="$(PREVIOUS)" sh tools/isolated.sh tests/upgrade_flow.py

test-upgrade-links: build fixtures
	PREVIOUS="$(PREVIOUS)" sh tools/isolated.sh tests/upgrade_flow.py --temporary

test-sevenzip: build
	sh tools/offline.sh sevenzip "$(SEVENZIP_DIR)"

test-line-desktop: build
	sh tools/isolated.sh tests/nautilus_flow.py --line "$(LINE_BOOTSTRAP)"

test-line: build
	LINE_BOOTSTRAP="$(LINE_BOOTSTRAP)" sh tools/offline.sh line "$(LINE_FULL)" "$(WINE_ROOT)"

test-line-client: build
	LINE_BOOTSTRAP="$(LINE_BOOTSTRAP)" LINE_BIN="$(LINE_BIN)" sh tools/offline.sh line-client "$(LINE_FULL)" "$(WINE_ROOT)"

test-discord: build
	DISCORD_SETUP="$(DISCORD_SETUP)" sh tools/offline.sh discord "$(MONO_DIR)" "$(WINE_ROOT)"

test-mono test-mono-ui: build
	MCS="$(MCS)" sh tools/build-mono.sh
	sh tools/offline.sh $(patsubst test-%,%,$@) "$(MONO_DIR)" "$(WINE_ROOT)"

test-redistributables: build
	COMPONENT_DIR="$(COMPONENT_DIR)" sh tools/isolated.sh tests/verify_redistributables.py

test-wayland: build
	sh tools/offline.sh wayland "$(WESTON_ROOT)" "$(WINE_ROOT)"

test-graphics: build
	sh tools/build-graphics.sh
	WINE_ROOT="$(WINE_ROOT)" DIRECTX_DIR="$(DIRECTX_DIR)" VULKAN_DIR="$(VULKAN_DIR)" sh tools/isolated.sh tests/graphics_flow.py

test-heroic: build
	HEROIC_DEB="$(HEROIC_DEB)" sh tools/offline.sh heroic "$(GAMES_DIR)" "$(WINE_ROOT)"

test-heroic-proton: build
	HEROIC_DEB="$(HEROIC_DEB)" PROTON_DIR="$(PROTON_DIR)" sh tools/offline.sh heroic-proton "$(GAMES_DIR)"

test-games: build
	DIRECTX_DIR="$(DIRECTX_DIR)" sh tools/offline.sh games "$(GAMES_DIR)" "$(WINE_ROOT)"

test-games-portable: build
	DIRECTX_DIR="$(DIRECTX_DIR)" sh tools/offline.sh games-portable "$(GAMES_DIR)" "$(WINE_ROOT)"

test-games-local: build
	DIRECTX_DIR="$(DIRECTX_DIR)" sh tools/offline.sh games-local "$(GAMES_DIR)" "$(WINE_ROOT)"

test-pc: build fixtures
	sh tools/build-test-iso.sh
	TPM_DIR="$(TPM_DIR)" sh tools/isolated.sh tests/pc_flow.py

test-xbox: build
	$(PYTHON) -I tests/xbox_flow.py

test-xbox-cmd: build fixtures
	sh tools/offline.sh xbox-cmd "$(WINE_ROOT)"

test-msix: build
	COMPONENT_DIR="$(COMPONENT_DIR)" CLAUDE_MSIX="$(CLAUDE_MSIX)" CLAUDE_SETUP="$(CLAUDE_SETUP)" \
		sh tools/isolated.sh tests/msix_flow.py

test-links: build
	COMPONENT_DIR="$(COMPONENT_DIR)" CLAUDE_MSIX="$(CLAUDE_MSIX)" CLAUDE_SETUP="$(CLAUDE_SETUP)" \
		sh tools/isolated.sh tests/msix_flow.py --offline-browser

test-tray: export WINHARBOR_TEST_REPEAT_TRAY = 0
test-tray-repeat: export WINHARBOR_TEST_REPEAT_TRAY = 1
test-tray-gnome: export WINHARBOR_TEST_GNOME_TRAY = 1
test-tray test-tray-repeat: export WINHARBOR_TEST_GNOME_TRAY = 0
test-tray test-tray-repeat test-tray-gnome: build
	COMPONENT_DIR="$(COMPONENT_DIR)" CLAUDE_MSIX="$(CLAUDE_MSIX)" CLAUDE_SETUP="$(CLAUDE_SETUP)" \
		WM_STAGE="$(WM_STAGE)" sh tools/isolated.sh tests/msix_flow.py --offline-tray

test-portal: build
	COMPONENT_DIR="$(COMPONENT_DIR)" CLAUDE_MSIX="$(CLAUDE_MSIX)" CLAUDE_SETUP="$(CLAUDE_SETUP)" \
		sh tools/isolated.sh tests/msix_flow.py --offline-portal

install: build
	dist/winharbor install

uninstall:
	$(PYTHON) -I . uninstall

.PHONY: test-report-ui
test-report-ui: build
	sh tools/isolated.sh tests/report_ui.py

.PHONY: test-presentation
test-presentation: build
	sh tools/isolated.sh tests/presentation.py

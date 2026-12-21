"""Local Xbox routes never implicitly open a web service or execute an installer."""

import subprocess
from unittest.mock import patch

from support import ARCHIVE, Case, pe

from winharbor import games, pc
from winharbor.common import Problem
from winharbor.xbox import STORE, Xbox

PRODUCT = "9NKX70BBCDRN"
TITLE = "https://www.xbox.com/ja-jp/games/store/forza-horizon-5-standard-edition/" + PRODUCT


class XboxPC(Case):
    def test_accept_only_product_pages_and_remove_tracking(self):
        for page in (TITLE, TITLE.replace("www.", ""), STORE + PRODUCT.lower(), STORE + PRODUCT + "/"):
            self.assertEqual(Xbox(PRODUCT), Xbox.request(page + "?a=not-stored#log"))
        for page in (TITLE.replace("/store/", "/launch/"), "https://apps.microsoft.com.evil/detail/" + PRODUCT,
                     TITLE.replace("www.", "user:pw@www."), "file:///tmp/foo", PRODUCT, "",
                     TITLE.replace("forza-horizon-5-standard-edition", ".."), TITLE.replace("forza-", "%2F"),
                     TITLE + "\nicon=evil", TITLE + "%0d", TITLE + "/more", "https://[error/",
                     TITLE.replace("https:", "http:"), STORE + "NO", STORE + "0" * 13, STORE + "A" * 11 + "０"):
            with self.subTest(page=page), self.assertRaises(Problem):
                Xbox.request(page)
        for value in ("--invalid", "9NKX70BBCDRN\r\n", 0, None, "9NKX70BBCDR&"):
            with self.subTest(value=value), self.assertRaises(Problem):
                Xbox(value)

    def test_guest_launcher_has_no_user_arguments_or_remote_download(self):
        (name, data), = Xbox.request(None).disc_files().items()
        self.assertEqual("Xbox.cmd", name)
        self.assertNotIn(b"\n", data.replace(b"\r\n", b""))
        self.assertIn(b"Microsoft.GamingApp_8wekyb3d8bbwe", data)
        for unsafe in (b"http:", b"https:", b"executionpolicy", b"invoke-expression", b"runas", b"%*", b"%1"):
            self.assertNotIn(unsafe, data.lower())
        self.assertEqual({"Store.url": b"[InternetShortcut]\r\nURL=ms-windows-store://pdp/?ProductId=9NKX70BBCDRN\r\n"},
                         Xbox.request(TITLE).disc_files())

    def test_installed_game_title_is_data_not_a_command_or_path(self):
        title = "日本語 & $(テスト) %PATH% | 'x' !2!"
        request = Xbox(title=title)
        files = request.disc_files()
        self.assertEqual({"Title.txt", "Play.cmd"}, set(files))
        self.assertEqual(title.encode(), files["Title.txt"])
        self.assertEqual(Xbox(title="other").disc_files()["Play.cmd"], files["Play.cmd"])
        self.assertNotIn(b"%1", files["Play.cmd"])
        with self.assertRaises(Problem):
            Xbox(product=PRODUCT, title=title)
        for invalid in ("title\nTwo", " " * 3, "x" * 121, None):
            with self.subTest(invalid=invalid), self.assertRaises(Problem):
                Xbox(title=invalid)
        with self.assertRaises(Problem):
            games.bookmark(self.store, title, TITLE, installed=True)
        with patch.object(pc.Machine, "xbox", autospec=True) as local, patch.object(games, "_browser") as web:
            saved = games.bookmark(self.store, title, None, installed=True)
            games.run_saved(self.store, saved["id"])
            self.assertEqual(request, local.call_args.args[1])
            web.assert_not_called()

    def test_store_and_default_xbox_paths_do_not_open_a_browser(self):
        with (patch.object(pc.Machine, "xbox", autospec=True) as local,
              patch.object(games, "_browser") as web, patch.object(games, "steam_clients", return_value={})):
            games.launch(self.store, "xbox")
            self.assertEqual(Xbox(), local.call_args.args[1])
            saved = games.bookmark(self.store, "レース", TITLE + "?token=not-saved#example")
            self.assertEqual(STORE + PRODUCT, saved["target"])
            games.run_saved(self.store, saved["id"])
            self.assertEqual(Xbox(PRODUCT), local.call_args.args[1])
            local.side_effect = Problem("Windows")
            with self.assertRaisesRegex(Problem, "Windows"):
                games.run_saved(self.store, saved["id"])
            web.assert_not_called()

    def test_installer_name_is_only_a_hint(self):
        exe = pe(self.folder / "XboxInstaller.exe")
        result = subprocess.run([ARCHIVE, "open", exe], check=False, capture_output=True, text=True, timeout=15)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("games xbox", result.stderr)
        self.assertFalse(self.jobs.list())
        self.assertFalse(pc.Machine(self.store).directory.exists())

    def test_transfer_validates_input_before_changing_media(self):
        with self.assertRaises(Problem), pc._handoff(self.folder, self.exe, xbox=Xbox()):
            self.fail("Cannot bundle a selected EXE with the trusted launcher")
        with self.assertRaisesRegex(Problem, "コピー中"), pc._source(self.exe):
            self.exe.write_bytes(b"changed")
        self.assertEqual([], list(self.folder.glob("cd-*")))

    def test_occupied_or_unknown_discs_are_protected(self):
        machine = pc.Machine(self.store)
        with (patch.object(machine, "_state", return_value="実行中"), patch.object(pc, "_monitor") as qmp,
              patch.object(pc, "_handoff") as handoff):
            for blocks in ([], [{}], [{"qdev": "other", "removable": True}],
                           [{"qdev": pc.TRAY, "removable": True, "inserted": {"ro": True}}],
                           [{"qdev": pc.TRAY, "removable": True, "locked": True, "tray_open": True}]):
                qmp.return_value = blocks
                with self.subTest(blocks=blocks), self.assertRaises(Problem):
                    machine.send(self.exe)
            handoff.assert_not_called()
            self.assertTrue(all(c.args[1] == "query-block" for c in qmp.call_args_list))

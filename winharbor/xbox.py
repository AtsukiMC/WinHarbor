"""Local Xbox requests contain a Store ID or Start menu title, never a command."""

import re
from dataclasses import dataclass
from importlib.resources import files
from urllib.parse import unquote, urlsplit

from .common import Problem, label

STORE = "https://apps.microsoft.com/detail/"
START = "start:"
PRODUCT = re.compile(r"[0-9A-Za-z]{12}")
INVALID = "Xbox または Microsoft Store の商品ページを指定してください。"


@dataclass(frozen=True)
class Xbox:
    product: str = ""
    title: str = ""

    def __post_init__(self):
        if self.product != "" and (not isinstance(self.product, str) or not PRODUCT.fullmatch(self.product)):
            raise Problem(INVALID)
        if self.title != "" and (self.product or not isinstance(self.title, str) or label(self.title) != self.title):
            raise Problem("Windows のスタートメニューに表示されるゲーム名を指定してください。")

    @classmethod
    def from_saved(cls, value):
        if value.startswith(START):
            return cls(title=label(value[len(START):]))
        return cls.from_url(value)

    @classmethod
    def from_url(cls, value):
        """Retain only a Store ID. Do not send a copied URL or its query to the guest."""
        if not value or len(value) > 2048 or not value.isprintable():
            return None
        try:
            url = urlsplit(value.strip())
            path = unquote(url.path.rstrip("/"), errors="strict")
        except ValueError:
            return None
        if url.scheme != "https" or any(p in (".", "..") for p in path.split("/")):
            return None
        if url.netloc.lower() == "apps.microsoft.com":
            match = re.fullmatch(r"/detail/([0-9A-Za-z]{12})", path)
        elif url.netloc.lower() in ("www.xbox.com", "xbox.com"):
            match = re.fullmatch(r"(?:/[a-zA-Z]{2}-[a-zA-Z]{2})?/games/store/[\w.-]+/([0-9A-Za-z]{12})", path)
        else:
            return None
        return cls(match[1].upper()) if match else None

    @classmethod
    def request(cls, value):
        if value is None:
            return cls()
        item = cls.from_url(value)
        if not item:
            raise Problem(INVALID)
        return item

    @property
    def hint(self):
        if self.title:
            return ("Windows のエクスプローラーで「WINHARBOR」の「Play」を開いてください。"
                    f"スタートメニューに「{self.title}」が 1 件だけある場合に起動します。")
        if self.product:
            return ("Windows のエクスプローラーで「WINHARBOR」の「Store」を開いてください。"
                    "Microsoft Store で PC 版の対応状況と利用条件を確認できます。")
        return ("Windows のエクスプローラーで「WINHARBOR」の「Xbox」を開いてください。"
                "Xbox が未導入の場合は Microsoft Store が開きます。")

    def disc_files(self):
        if self.product:
            # Only a validated alphanumeric ID can enter this Internet Shortcut.
            url = "ms-windows-store://pdp/?ProductId=" + self.product
            return {"Store.url": f"[InternetShortcut]\r\nURL={url}\r\n".encode("ascii")}
        name = "Play.cmd" if self.title else "Xbox.cmd"
        launcher = files("winharbor").joinpath("assets", name).read_text(encoding="ascii")
        disc = {name: launcher.replace("\n", "\r\n").encode("ascii")}
        if self.title:
            disc["Title.txt"] = self.title.encode("utf-8")
        return disc

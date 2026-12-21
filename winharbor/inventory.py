"""Read-only inventory of Windows uninstall entries and local install attempts."""

import re

from .environments import Environments
from .jobs import Jobs

_SECTION = re.compile(
    r"^\[Software\\\\(?:Wow6432Node\\\\)?Microsoft\\\\Windows\\\\CurrentVersion"
    r"\\\\Uninstall\\\\[^\\\]]+\]", re.IGNORECASE)
_FIELD = re.compile(r'^"(DisplayName|DisplayVersion|Publisher)"="(.*)"$')
_ESCAPE = re.compile(r'\\(?:x([0-9a-fA-F]{1,4})|(.))')


def _decode(value):
    def decode(match):
        number, char = match.groups()
        return chr(int(number, 16)) if number else char
    text = _ESCAPE.sub(decode, value)
    # Wine serializes some UTF-16 code units separately.
    text = text.encode("utf-16le", "surrogatepass").decode("utf-16le", "replace")
    return "".join(c for c in text if c.isprintable())[:512]


def packages(path):
    current = None
    with path.open(encoding="utf-8", errors="replace") as reg:
        for line in reg:
            if line.startswith("["):
                if current and current.get("DisplayName"):
                    yield current
                current = {} if _SECTION.match(line) else None
            elif current is not None and (field := _FIELD.match(line)):
                current[field[1]] = _decode(field[2])
        if current and current.get("DisplayName"):
            yield current


def inventory(store, env):
    history = Jobs(store).list(environment=env["id"], dependencies=True)
    registered = []
    prefix = Environments(store).prefix(env)
    if prefix and env["phase"] == "ready":
        for name in ("system.reg", "user.reg"):
            registered.extend(packages(prefix / name))
    return {"registered": registered, "history": history}

# WinHarbor translations

WinHarbor uses Japanese source strings and GNU gettext catalogs. The packaged
app follows the desktop language. Other languages fall back to English. The
C/POSIX locale retains the original Japanese CLI output for compatibility.

Select **Settings → Display language** and restart WinHarbor to override the
desktop language. For a single launch, use `WINHARBOR_LANG=en` or
`WINHARBOR_LANG=ja`. These settings do not change the locale of Windows apps.

## Editing English text

Use `tr("起動")` for messages and `tr("{0} を起動しました", name)` for interpolated
values. Keep user input, file names, persistent identifiers and commands out of
the catalog. Preserve all numbered fields including any format specifiers.

From the repository root with GNU gettext installed, update the catalog when
source strings change and review all new or fuzzy entries in `po/en.po`.

```sh
mkdir -p build
xgettext --language=Python --from-code=UTF-8 --keyword=tr --sort-output \
    -o build/winharbor.pot winharbor/*.py
msgmerge --update --backup=none --no-location --sort-output po/en.po build/winharbor.pot
make build
WINHARBOR_LANG=en dist/winharbor --help
python3 -m unittest discover -s tests -p test_i18n.py
```

The build checks the catalog and embeds the compiled file in the executable.
For an English preview when running directly from the Python source tree,
compile it locally with these commands.

```sh
mkdir -p winharbor/locale/en/LC_MESSAGES
msgfmt --check -o winharbor/locale/en/LC_MESSAGES/winharbor.mo po/en.po
```

/* Capture a fixed launcher's argument boundaries in a disposable Wine drive. */
#include <stdio.h>
#include <stdlib.h>
#include <wchar.h>
#include <windows.h>

static int write_field(FILE *out, const wchar_t *value) {
    size_t count = wcslen(value) + 1;
    return fwrite(value, sizeof(wchar_t), count, out) == count;
}

int wmain(int argc, wchar_t **argv) {
    if (argc == 2 && !wcscmp(argv[1], L"--check-dialog-handles")) {
        HANDLE error = GetStdHandle(STD_ERROR_HANDLE);
        return !error || error == INVALID_HANDLE_VALUE ? 7 : 99;
    }
    const wchar_t *title = _wgetenv(L"WH_TITLE");
    FILE *out = _wfopen(L"C:\\arguments.bin", L"wb");
    if (!out) return 1;
    int ok = write_field(out, title ? title : L"");
    for (int i = 1; ok && i < argc; i++)
        ok = write_field(out, argv[i]);
    return fclose(out) == 0 && ok ? 0 : 2;
}

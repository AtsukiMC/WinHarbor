/* Offline fixture. The selected document must never be passed to setup. */
#include <windows.h>
#include <msi.h>

int wmain(int argc, wchar_t **argv) {
    (void)argv;
    if (argc != 1) return 41;
    return MsiInstallProductW(L"Z:\\inputs\\menu.msi", L"") == ERROR_SUCCESS ? 0 : 42;
}

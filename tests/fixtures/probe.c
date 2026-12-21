/* Benign integration fixture. All markers and state live on Wine's C: and HKCU.
 * The parent exits without waiting. Its 32-bit helper later runs cmd and a grandchild.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <wchar.h>

static const wchar_t *key = L"Software\\WinHarborProbe";
static const wchar_t *nonce = L"共有テスト 123";

static int mark(const wchar_t *path, const wchar_t *value) {
    FILE *file = _wfopen(path, L"wb");
    if (!file) return 21;
    size_t size = wcslen(value);
    int ok = fwrite(value, sizeof(wchar_t), size, file) == size;
    return fclose(file) == 0 && ok ? 0 : 22;
}

static int shared(void) {
    wchar_t data[80] = {0};
    DWORD size = sizeof(data);
    return RegGetValueW(HKEY_CURRENT_USER, key, L"Test", RRF_RT_REG_SZ, NULL, data, &size)
               == ERROR_SUCCESS && wcscmp(data, nonce) == 0
           && GetFileAttributesW(L"C:\\parent.txt") != INVALID_FILE_ATTRIBUTES;
}

/* Compare actual Windows file selection with the Linux-side path lookup.
 * Each named test file contains one ASCII byte identifying the original. */
static int open_names(int count, wchar_t **names) {
    wchar_t results[65] = {0};
    if (count < 1 || count > 64) return 53;
    for (int i = 0; i < count; ++i) {
        HANDLE file = CreateFileW(names[i], GENERIC_READ, FILE_SHARE_READ, NULL,
                                  OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
        if (file == INVALID_HANDLE_VALUE) {
            if (GetLastError() != ERROR_FILE_NOT_FOUND) return 54;
            results[i] = L'-';
            continue;
        }
        unsigned char letter;
        DWORD read;
        BOOL ok = ReadFile(file, &letter, 1, &read, NULL);
        CloseHandle(file);
        if (!ok || read != 1) return 55;
        results[i] = letter;
    }
    return mark(L"C:\\lookup.txt", results);
}

/* Ask the running Windows process which loader it actually received. */
static int runtime_version(void) {
    typedef const char *(__cdecl *WineVersion)(void);
    WineVersion version = (WineVersion)(void (*)(void))
        GetProcAddress(GetModuleHandleW(L"ntdll.dll"), "wine_get_version");
    wchar_t data[128];
    if (!version || !MultiByteToWideChar(CP_UTF8, 0, version(), -1, data, 128)) return 33;
    return mark(L"C:\\runtime.txt", data);
}

static int spawn(wchar_t *command, int wait) {
    STARTUPINFOW start = {0};
    PROCESS_INFORMATION child = {0};
    start.cb = sizeof(start);
    if (!CreateProcessW(NULL, command, NULL, NULL, FALSE, CREATE_NO_WINDOW,
                        NULL, NULL, &start, &child)) {
        fprintf(stderr, "CreateProcessW: %lu\n", GetLastError());
        return 23;
    }
    CloseHandle(child.hThread);
    DWORD status = 0;
    if (wait && (WaitForSingleObject(child.hProcess, 30000) != WAIT_OBJECT_0
                 || !GetExitCodeProcess(child.hProcess, &status))) status = 24;
    CloseHandle(child.hProcess);
    return (int)status;
}

/* A URL Protocol created by an actual Windows application. The callback
 * can signal this event only in the waiting application's wineserver. */
static int register_protocol(void) {
    const wchar_t *root = L"Software\\Classes\\winharbor-demo";
    const wchar_t *open = L"Software\\Classes\\winharbor-demo\\shell\\open\\command";
    wchar_t path[1024], command[1100];
    DWORD length = GetModuleFileNameW(NULL, path, 1024);
    if (!length || length >= 1024) return 41;
    int n = swprintf(command, 1100, L"\"%ls\" -- \"%%1\"", path);
    if (n < 0 || RegSetKeyValueW(HKEY_CURRENT_USER, root, L"URL Protocol", REG_SZ,
                                 L"", sizeof(wchar_t)) != ERROR_SUCCESS) return 42;
    return RegSetKeyValueW(HKEY_CURRENT_USER, open, NULL, REG_SZ, command,
                           (DWORD)((n + 1) * sizeof(wchar_t))) == ERROR_SUCCESS ? 0 : 43;
}

static int receive_protocol(void) {
    HANDLE event = CreateEventW(NULL, TRUE, FALSE, L"WinHarborDemoCallback");
    if (!event || mark(L"C:\\waiting.txt", L"ready")) return 44;
    DWORD result = WaitForSingleObject(event, 45000);
    CloseHandle(event);
    if (result != WAIT_OBJECT_0) return 45;
    return mark(L"C:\\received.txt", L"ok");
}

/* A minimized receiver. It never calls ShowWindow or SetForegroundWindow after
 * delivery so a focus change must come from the desktop integration. */
static int receive_in_window(void) {
    HANDLE event = CreateEventW(NULL, TRUE, FALSE, L"WinHarborDemoCallback");
    if (!event) return 49;
    HWND window = CreateWindowW(L"STATIC", L"WinHarbor QA login", WS_OVERLAPPEDWINDOW | WS_VISIBLE,
                                10, 10, 390, 140, NULL, NULL, GetModuleHandleW(NULL), NULL);
    int status = 50;
    if (window && !mark(L"C:\\waiting.txt", L"ready")) {
        ULONGLONG limit = GetTickCount64() + 75000;
        int received = 0;
        while (GetTickCount64() < limit && IsWindow(window)) {
            MSG msg;
            while (PeekMessageW(&msg, NULL, 0, 0, PM_REMOVE)) {
                TranslateMessage(&msg);
                DispatchMessageW(&msg);
            }
            if (!received && WaitForSingleObject(event, 0) == WAIT_OBJECT_0) {
                if (mark(L"C:\\received.txt", L"ok") || mark(L"C:\\holding.txt", L"ok")) break;
                received = 1;
            }
            if (GetFileAttributesW(L"C:\\finish") != INVALID_FILE_ATTRIBUTES) {
                status = received ? 0 : 51;
                break;
            }
            Sleep(35);
        }
    }
    if (window && IsWindow(window)) DestroyWindow(window);
    CloseHandle(event);
    return status;
}

static int deliver_protocol(const wchar_t *value) {
    if (wcscmp(value, L"winharbor-demo://auth/callback?test=HELLO%2BQA%3D&mode=local")) return 46;
    HANDLE event = OpenEventW(EVENT_MODIFY_STATE, FALSE, L"WinHarborDemoCallback");
    if (!event) return 47;
    BOOL ok = SetEvent(event);
    CloseHandle(event);
    return ok ? 0 : 48;
}

int wmain(int argc, wchar_t **argv) {
    const wchar_t *role = argc > 1 ? argv[1] : L"direct";
    const wchar_t *bits = sizeof(void *) == 8 ? L"x64" : L"x86";
    if (!wcscmp(role, L"version")) return runtime_version();
    if (!wcscmp(role, L"open-names")) return open_names(argc - 2, argv + 2);
    if (!wcscmp(role, L"register-protocol")) return register_protocol();
    if (!wcscmp(role, L"restart-for-protocol")) {
        wchar_t path[1024], command[1100];
        DWORD length = GetModuleFileNameW(NULL, path, 1024);
        if (!length || length >= 1024 ||
            swprintf(command, 1100, L"\"%ls\" wait-for-protocol", path) < 0) return 52;
        return spawn(command, 0);
    }
    if (!wcscmp(role, L"wait-for-protocol")) return receive_protocol();
    if (!wcscmp(role, L"wait-in-window")) return receive_in_window();
    if (!wcscmp(role, L"wait-and-hold")) {
        int status = receive_protocol();
        if (status) return status;
        role = L"hold"; /* Keep the original window's session alive for the GTK test. */
    }
    if (argc == 3 && !wcscmp(role, L"--")) return deliver_protocol(argv[2]);
    if (!wcscmp(role, L"parent")) {
        if (RegSetKeyValueW(HKEY_CURRENT_USER, key, L"Test", REG_SZ, nonce,
                            (DWORD)((wcslen(nonce) + 1) * sizeof(wchar_t))) != ERROR_SUCCESS) return 25;
        if (mark(L"C:\\parent.txt", bits)) return 26;
        wchar_t command[] = L"helper.exe child";
        return spawn(command, 0);
    }
    if (!wcscmp(role, L"child")) {
        if (!shared() || mark(L"C:\\child.txt", bits)) return 27;
        for (int i = 0; i < 900; i++) {
            if (GetFileAttributesW(L"C:\\release") != INVALID_FILE_ATTRIBUTES) {
                wchar_t command[] = L"cmd.exe /d /c helper.exe grandchild";
                return spawn(command, 1);
            }
            Sleep(100);
        }
        return 28;
    }
    if (!wcscmp(role, L"grandchild"))
        return shared() ? mark(L"C:\\grandchild.txt", bits) : 29;
    if (!wcscmp(role, L"isolated")) {
        if (shared()) return 30;
        return mark(L"C:\\isolated.txt", bits);
    }
    if (!wcscmp(role, L"hold")) {
        if (mark(L"C:\\holding.txt", bits)) return 31;
        for (int i = 0; i < 900; i++) {
            if (GetFileAttributesW(L"C:\\finish") != INVALID_FILE_ATTRIBUTES) return 0;
            Sleep(100);
        }
        return 32;
    }
    if (!wcscmp(role, L"exit7")) return 7;
    if (argc == 3 && !wcscmp(role, L"argument")) return mark(L"C:\\argument.txt", argv[2]);
    return mark(L"C:\\direct.txt", bits);
}

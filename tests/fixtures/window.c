/* A small editable Win32 window. Two launches of the same image must never
 * close one another. "busy" simulates a document waiting for user input. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <wchar.h>

static const wchar_t *name;
static int busy;

static void mark(const wchar_t *suffix) {
    wchar_t path[96];
    swprintf(path, 96, L"C:\\%ls.%ls", name, suffix);
    HANDLE file = CreateFileW(path, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, 0, NULL);
    if (file != INVALID_HANDLE_VALUE) CloseHandle(file);
}

static LRESULT CALLBACK handler(HWND window, UINT message, WPARAM wparam, LPARAM lparam) {
    switch (message) {
    case WM_CLOSE:
        mark(L"requested");
        if (busy) return 0;
        if (!wcscmp(name, L"tray")) {
            ShowWindow(window, SW_HIDE);
            mark(L"hidden");
            return 0;
        }
        break;
    case WM_DESTROY:
        mark(L"closed");
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcW(window, message, wparam, lparam);
}

/* Simulate a launcher that transfers its window to a new instance of itself. */
static int restart(void) {
    wchar_t path[32768], command[] = L"window.exe restarted";
    DWORD length = GetModuleFileNameW(NULL, path, 32768);
    if (!length || length >= 32768) return 5;
    STARTUPINFOW startup = {0};
    PROCESS_INFORMATION child;
    startup.cb = sizeof(startup);
    if (!CreateProcessW(path, command, NULL, NULL, FALSE, 0, NULL, NULL, &startup, &child)) return 6;
    CloseHandle(child.hThread);
    CloseHandle(child.hProcess);
    return 0;
}

int wmain(int count, wchar_t **args) {
    if (count != 2 || wcslen(args[1]) > 32 ||
        wcsspn(args[1], L"abcdefghijklmnopqrstuvwxyz") != wcslen(args[1])) return 2;
    name = args[1];
    if (!wcscmp(name, L"restart")) return restart();
    busy = !wcscmp(name, L"busy");
    WNDCLASSW klass = {0};
    klass.lpfnWndProc = handler;
    klass.hInstance = GetModuleHandleW(NULL);
    klass.lpszClassName = L"WinHarborWindow";
    if (!RegisterClassW(&klass)) return 3;
    HWND window = CreateWindowW(klass.lpszClassName, name, WS_OVERLAPPEDWINDOW,
                                0, 0, 320, 190, NULL, NULL, klass.hInstance, NULL);
    if (!window) return 4;
    ShowWindow(window, SW_SHOWNORMAL);
    UpdateWindow(window);
    mark(L"visible");
    if (!wcscmp(name, L"prompt")) {
        MessageBoxW(window, L"Waiting for input", L"WinHarbor QA prompt", MB_OKCANCEL | MB_ICONQUESTION);
        mark(L"answered");
    }
    MSG message;
    while (GetMessageW(&message, NULL, 0, 0) > 0) {
        TranslateMessage(&message);
        DispatchMessageW(&message);
    }
    return 0;
}

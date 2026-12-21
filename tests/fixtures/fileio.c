/* Compare Windows no-buffering requests on an ordinary, disposable file.
 * No volume handles, global cache changes or configurable write destinations. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>

enum { BLOCK = 1024 * 1024, BLOCKS = 16, PASSES = 8 };

int main(void) {
    unsigned char *block = VirtualAlloc(NULL, BLOCK, MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE);
    if (!block) return 1;
    HANDLE input = CreateFileW(L"sample.bin", GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING,
                               FILE_FLAG_NO_BUFFERING, NULL);
    HANDLE output = CreateFileW(L"copy.bin", GENERIC_WRITE, 0, NULL, CREATE_NEW,
                                FILE_FLAG_NO_BUFFERING | FILE_FLAG_WRITE_THROUGH, NULL);
    if (input == INVALID_HANDLE_VALUE || output == INVALID_HANDLE_VALUE) return 2;
    DWORD count;
    for (int pass = 0; pass < PASSES; ++pass) {
        if (SetFilePointer(input, 0, NULL, FILE_BEGIN) != 0) return 3;
        for (int i = 0; i < BLOCKS; ++i) {
            if (!ReadFile(input, block, BLOCK, &count, NULL) || count != BLOCK ||
                block[0] != i + 1 || block[BLOCK - 1] != i + 1) return 4;
        }
    }
    if (!WriteFile(output, block, BLOCK, &count, NULL) || count != BLOCK || !FlushFileBuffers(output))
        return 5;
    /* Keep both descriptors open just long enough to inspect their Linux flags. */
    HANDLE marker = CreateFileW(L"ready", GENERIC_WRITE, 0, NULL, CREATE_NEW, 0, NULL);
    if (marker == INVALID_HANDLE_VALUE) return 6;
    CloseHandle(marker);
    for (int i = 0; i < 200; ++i) {
        if (GetFileAttributesW(L"finish") != INVALID_FILE_ATTRIBUTES) {
            CloseHandle(output);
            CloseHandle(input);
            VirtualFree(block, 0, MEM_RELEASE);
            return 0;
        }
        Sleep(50);
    }
    return 7;
}

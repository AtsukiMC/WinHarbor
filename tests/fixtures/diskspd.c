/* Read-only invocation of the CDM 9.0.3 backend. Both paths are fixed by
 * tools/offline.sh. No raw device or user-supplied command can be selected. */
#include <windows.h>
#include <stdio.h>

int main(void) {
    const char image[] = "Z:\\inputs\\DiskSpd64.exe";
    const unsigned pid = (unsigned)GetCurrentProcessId();
    char mapping_name[64], command[256];
    snprintf(mapping_name, sizeof(mapping_name), "CrystalDiskMark%08X", pid);
    HANDLE mapping = CreateFileMappingA(INVALID_HANDLE_VALUE, NULL, PAGE_READWRITE, 0, 4096, mapping_name);
    if (!mapping) return 1;

    /* One thread, one outstanding 1 MiB read. CDM passes its PID to the
     * bundled DiskSpd, which writes latency to the mapping and returns
     * throughput in its exit value (see CrystalDiskMark/DiskBench.cpp). */
    snprintf(command, sizeof(command),
             "\"%s\" -b1024K -o1 -t1 -W0 -S -w0 -d2 -A%u -L \"Z:\\evidence\\sample.bin\"", image, pid);
    STARTUPINFOA startup = {0};
    startup.cb = sizeof(startup);
    PROCESS_INFORMATION process = {0};
    DWORD score = 0;
    if (CreateProcessA(image, command, NULL, NULL, FALSE, CREATE_NO_WINDOW, NULL, NULL, &startup, &process)) {
        if (WaitForSingleObject(process.hProcess, 25000) == WAIT_OBJECT_0)
            GetExitCodeProcess(process.hProcess, &score);
        CloseHandle(process.hThread);
        CloseHandle(process.hProcess);
    }
    CloseHandle(mapping);
    if (!score) return 2;
    printf("DiskSpd %.2f MB/s\n", (double)score / 10000);
    return 0;
}

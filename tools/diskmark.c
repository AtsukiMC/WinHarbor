/* CrystalDiskMark's DiskSpd uses positioned I/O. Wine 9/11 do not translate
 * FILE_FLAG_NO_BUFFERING to O_DIRECT. Only change the benchmark file itself. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/magic.h>
#include <stdio.h>
#include <string.h>
#include <strings.h>
#include <sys/stat.h>
#include <sys/vfs.h>
#include <unistd.h>

static int test_name(const char *name, const char *suffix)
{
    const char prefix[] = "CrystalDiskMark";
    if (strncasecmp(name, prefix, sizeof(prefix) - 1)) return 0;
    name += sizeof(prefix) - 1;
    return strspn(name, "0123456789ABCDEFabcdef") == 8 && !strcasecmp(name + 8, suffix);
}

static int test_file(int fd)
{
    char link[64], path[4096];
    snprintf(link, sizeof(link), "/proc/self/fd/%d", fd);
    ssize_t length = readlink(link, path, sizeof(path));
    if (length < 0 || (size_t)length == sizeof(path)) return 0;
    path[length] = 0;
    char *file = strrchr(path, '/');
    if (!file || !test_name(file + 1, ".tmp")) return 0;
    *file = 0;
    char *folder = strrchr(path, '/');
    if (!folder || !test_name(folder + 1, "")) return 0;

    struct stat st;
    if (fstat(fd, &st) || !S_ISREG(st.st_mode) || st.st_nlink != 1) return 0;
    char name[32] = {0};
    int comm = open("/proc/self/comm", O_RDONLY | O_CLOEXEC);
    if (comm < 0) return 0;
    ssize_t n = read(comm, name, sizeof(name) - 1);
    close(comm);
    return n > 0 && !strcasecmp(name, "DiskSpd64.exe\n");
}

/* Report only the first complete request on a newly configured descriptor.
 * F_SETFL alone also succeeds on tmpfs, and even before an unaligned I/O
 * that will fail. Neither is evidence of a disk transfer. */
static int direct(int fd)
{
    int saved = errno;
    int flags = fcntl(fd, F_GETFL);
    int requested = 0;
    if (flags >= 0 && !(flags & O_DIRECT) && test_file(fd)) {
        if (fcntl(fd, F_SETFL, flags | O_DIRECT) == -1) {
            int error = errno;
            fputs("[WinHarbor] 直接 I/O を有効にできません。測定値は使用しないでください。\n", stderr);
            errno = error;
            return -1;
        }
        requested = 1;
    }
    errno = saved;
    return requested;
}

static ssize_t checked(int fd, int requested, ssize_t result, size_t count, int writing)
{
    if (!count || (!requested && result >= 0 && (size_t)result == count)) return result;
    int saved = errno;
    if (result < 0 || (size_t)result != count) {
        if (requested || test_file(fd))
            fputs("[WinHarbor] 測定ファイルの読み書きに失敗しました。測定値は使用しないでください。\n", stderr);
    } else {
        struct statfs fs;
        int flags = fcntl(fd, F_GETFL);
        if (flags < 0 || !(flags & O_DIRECT) || fstatfs(fd, &fs) < 0)
            fputs("[WinHarbor] 直接 I/O の状態を確認できません。\n", stderr);
        else if (fs.f_type == TMPFS_MAGIC || fs.f_type == RAMFS_MAGIC)
            fputs("[WinHarbor] 測定先はメモリー上にあります。SSD や HDD の速度は測れません。\n", stderr);
        else
            fputs(writing ? "[WinHarbor] DiskSpd: O_DIRECT（書き込み）\n"
                          : "[WinHarbor] DiskSpd: O_DIRECT（読み取り）\n", stderr);
    }
    errno = saved;
    return result;
}

/* On Linux x86-64 the large-file entry points have the same offset width. */
ssize_t pread(int fd, void *buf, size_t count, off_t offset)
{
    int requested = count ? direct(fd) : 0;
    if (requested < 0) return -1;
    return checked(fd, requested, pread64(fd, buf, count, offset), count, 0);
}

ssize_t pwrite(int fd, const void *buf, size_t count, off_t offset)
{
    int requested = count ? direct(fd) : 0;
    if (requested < 0) return -1;
    return checked(fd, requested, pwrite64(fd, buf, count, offset), count, 1);
}

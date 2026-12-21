/* Linux-only probe for the packaged preload library. The Python test chooses
 * the process name and creates a temporary file of exactly one block. */
#define _GNU_SOURCE
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

int main(int argc, char **argv)
{
    if (argc != 3) return 1;
    int fd = open(argv[1], O_RDONLY | O_NOFOLLOW);
    if (fd < 0) return 2;
    _Alignas(4096) char buffer[4096];
    if (pread(fd, buffer, 0, 0) || (fcntl(fd, F_GETFL) & O_DIRECT)) return 5;
    int eof = !strcmp(argv[2], "eof");
    ssize_t n = pread(fd, buffer, sizeof(buffer), eof ? sizeof(buffer) : 0);
    int flags = fcntl(fd, F_GETFL);
    close(fd);
    if (flags < 0 || n != (eof ? 0 : (ssize_t)sizeof(buffer))) return 3;
    if (!eof && (buffer[0] != 'a' || buffer[sizeof(buffer) - 1] != 'z')) return 4;
    puts((flags & O_DIRECT) ? "direct" : "ordinary");
    return 0;
}

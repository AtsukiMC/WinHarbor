/* Wine 11 resolves API-set imports against System32 before consulting the
 * application directory. Supply the verified CRT only for the Wine server's
 * read of this prefix's 64-bit runtime. Never change a write or a host file. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdlib.h>
#include <string.h>

int open(const char *path, int flags, ...)
{
    mode_t mode = 0;
    if ((flags & O_CREAT) || (flags & O_TMPFILE) == O_TMPFILE) {
        va_list args;
        va_start(args, flags);
        mode = va_arg(args, mode_t);
        va_end(args);
    }
    if (flags == (O_RDONLY | O_NONBLOCK) &&
        (!strcmp(program_invocation_short_name, "wineserver") ||
         !strcmp(program_invocation_short_name, "wineserver64"))) {
        const char *prefix = getenv("WINEPREFIX");
        const char *runtime = getenv("WINHARBOR_RESOLVE_CRT");
        if (prefix && *prefix == '/' && runtime && *runtime == '/') {
            size_t len = strlen(prefix);
            if (!strncmp(path, prefix, len) &&
                !strcmp(path + len, "/dosdevices/c:/windows/system32/ucrtbase.dll"))
                return openat(AT_FDCWD, runtime, flags | O_NOFOLLOW);
        }
    }
    return openat(AT_FDCWD, path, flags, mode);
}

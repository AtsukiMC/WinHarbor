/* File managers identify this zipapp as an executable. Python reads the ZIP
 * appended by tools/build.py. The CLI and job workers share the same code. */
#include <limits.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

int manage_windows(bool present, bool single);
int present_program(const char *program, const char *marker, bool adjust, bool controls);

int main(int argc, char **argv) {
    if (argc == 4 && strcmp(argv[1], "_program-windows") == 0)
        return present_program(argv[2], argv[3], true, true);
    if (argc == 4 && strcmp(argv[1], "_program-auto") == 0)
        return present_program(argv[2], argv[3], true, false);
    if (argc == 4 && strcmp(argv[1], "_program-icons") == 0)
        return present_program(argv[2], argv[3], false, false);
    if (argc == 2 && strcmp(argv[1], "_close-windows") == 0)
        return manage_windows(false, false);
    if (argc == 2 && strcmp(argv[1], "_close-document") == 0)
        return manage_windows(false, true);
    if (argc == 2 && strcmp(argv[1], "_present-window") == 0)
        return manage_windows(true, false);
    char program[PATH_MAX + 1];
    ssize_t length = readlink("/proc/self/exe", program, PATH_MAX);
    if (length < 0 || length == PATH_MAX || argc < 1) {
        fputs("WinHarbor: cannot locate the program file\n", stderr);
        return EXIT_FAILURE;
    }
    program[length] = '\0';

    /* Keep each argument intact, including empty strings. No shell or PATH lookup. */
    char **command = calloc((size_t)argc + 3, sizeof(*command));
    if (!command) {
        perror("WinHarbor");
        return EXIT_FAILURE;
    }
    command[0] = "/usr/bin/python3";
    command[1] = "-I";
    command[2] = program;
    for (int i = 1; i < argc; ++i)
        command[i + 2] = argv[i];

    execv(command[0], command);
    perror("WinHarbor: /usr/bin/python3");
    free(command);
    return EXIT_FAILURE;
}

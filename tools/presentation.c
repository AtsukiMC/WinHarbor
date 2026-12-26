/* Apply a program's own icon to its Wine windows, including late-created ones.
 * Keep Xlib and the X connection out of the supervisor. */
#include <X11/Xatom.h>
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <errno.h>
#include <poll.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

enum { SIZE = 64, PIXELS = SIZE * SIZE };
static unsigned long icon[2 + PIXELS] = {SIZE, SIZE};
static Atom pid_atom, motif, icon_atom, clients, types, normal;
static int has_icon, custom_frame;

static int gone(Display *d, XErrorEvent *event)
{
    (void)d;
    (void)event;
    return 0;
}

static unsigned long *property(Display *d, Window w, Atom key, Atom expected,
                               long limit, unsigned long *count)
{
    Atom type;
    int format;
    unsigned long extra;
    unsigned char *data = NULL;
    if (XGetWindowProperty(d, w, key, 0, limit, False, expected, &type,
                           &format, count, &extra, &data) == Success &&
        type == expected && format == 32 && *count && !extra)
        return (unsigned long *)data;
    XFree(data);
    return NULL;
}

static int belongs(unsigned long pid, const char *marker)
{
    char path[64], exe[4096];
    snprintf(path, sizeof path, "/proc/%lu/exe", pid);
    ssize_t n = readlink(path, exe, sizeof exe - 1);
    if (n < 1) return 0;
    exe[n] = 0;
    const char *name = strrchr(exe, '/');
    if (!name || (strcmp(name, "/wine") && strcmp(name, "/wine64") &&
                  strcmp(name, "/wine-preloader") && strcmp(name, "/wine64-preloader"))) return 0;
    snprintf(path, sizeof path, "/proc/%lu/environ", pid);
    FILE *stream = fopen(path, "re");
    if (!stream) return 0;
    int match = 0;
    char *value = NULL;
    size_t capacity = 0;
    while (getdelim(&value, &capacity, 0, stream) > 0) {
        if (!strcmp(value, marker)) {
            match = 1;
            break;
        }
    }
    free(value);
    fclose(stream);
    return match;
}

static void apply(Display *d, Window w, const char *program, const char *marker)
{
    if (w == DefaultRootWindow(d)) return;
    /* A new top-level can be mapped before Wine publishes its class or PID.
     * Subscribe before querying so a late property cannot slip through. */
    if (custom_frame) XSelectInput(d, w, PropertyChangeMask);
    XClassHint hint = {0};
    if (!XGetClassHint(d, w, &hint)) return;
    int matches = hint.res_class && !strcasecmp(hint.res_class, program);
    XFree(hint.res_class);
    XFree(hint.res_name);
    if (!matches) {
        if (custom_frame) XSelectInput(d, w, NoEventMask);
        return;
    }
    unsigned long n;
    unsigned long *pid = property(d, w, pid_atom, XA_CARDINAL, 1, &n);
    if (!pid) return;
    int owned = belongs(*pid, marker);
    XFree(pid);
    if (!owned) {
        if (custom_frame) XSelectInput(d, w, NoEventMask);
        return;
    }
    if (!custom_frame) XSelectInput(d, w, PropertyChangeMask);
    /* Wine may publish its small icon after mapping. Ignore our own events. */
    if (has_icon) {
        unsigned long *current = property(d, w, icon_atom, XA_CARDINAL, PIXELS + 2, &n);
        /* Xlib can sign-extend 32-bit ARGB pixels when long is 64 bits.
         * Compare the wire values or each icon update triggers another. */
        int same = current && n == PIXELS + 2;
        for (unsigned long i = 0; same && i < n; ++i)
            same = (uint32_t)current[i] == icon[i];
        XFree(current);
        if (!same)
            XChangeProperty(d, w, icon_atom, XA_CARDINAL, 32, PropModeReplace,
                        (unsigned char *)icon, PIXELS + 2);
    }
    Window parent;
    XWindowAttributes a;
    if (!custom_frame || XGetTransientForHint(d, w, &parent)) return;
    /* Watch for the initial resize only. Normal editor resizes should not
     * re-read the process environment and icon for every pointer motion. */
    XSelectInput(d, w, PropertyChangeMask | StructureNotifyMask);
    if (!XGetWindowAttributes(d, w, &a) || a.width < 640 || a.height < 400) return;
    XSelectInput(d, w, PropertyChangeMask);
    if (a.override_redirect) return;
    unsigned long *kind = property(d, w, types, XA_ATOM, 16, &n);
    int main_window = !kind || kind[0] == normal;
    XFree(kind);
    if (!main_window) return;
    /* Suppress only the extra desktop frame, preserving resize and close. */
    unsigned long flags[5] = {0};
    unsigned long *old = property(d, w, motif, motif, 5, &n);
    if (old) memcpy(flags, old, n * sizeof *old);
    XFree(old);
    if ((flags[0] & 2) && !flags[2]) return;
    flags[0] |= 2;
    flags[2] = 0;
    XChangeProperty(d, w, motif, motif, 32, PropModeReplace, (unsigned char *)flags, 5);
}

int present_program(const char *program, const char *marker, bool use_frame)
{
    uint32_t data[PIXELS];
    if (fread(data, sizeof *data, PIXELS, stdin) != PIXELS) return 1;
    for (int i = 0; i < PIXELS; i++) {
        icon[i+2] = data[i];
        if (data[i]) has_icon = 1;
    }
    /* Discord under Wine can rely entirely on the desktop's close button. */
    custom_frame = use_frame && !strcasecmp(program, "Resolve.exe");
    if (!has_icon && !custom_frame) return 0;
    Display *d = XOpenDisplay(NULL);
    if (!d) return 1;
    XSetErrorHandler(gone);
    Window root = DefaultRootWindow(d);
    pid_atom = XInternAtom(d, "_NET_WM_PID", False);
    motif = XInternAtom(d, "_MOTIF_WM_HINTS", False);
    icon_atom = XInternAtom(d, "_NET_WM_ICON", False);
    clients = XInternAtom(d, "_NET_CLIENT_LIST", False);
    types = XInternAtom(d, "_NET_WM_WINDOW_TYPE", False);
    normal = XInternAtom(d, "_NET_WM_WINDOW_TYPE_NORMAL", False);
    XSelectInput(d, root, PropertyChangeMask | SubstructureNotifyMask);
    struct pollfd fds[] = {{ConnectionNumber(d), POLLIN, 0}, {STDIN_FILENO, POLLIN, 0}};
    int refresh = 1;
    for (;;) {
        if (refresh) {
            unsigned long count;
            unsigned long *list = property(d, root, clients, XA_WINDOW, 4096, &count);
            if (list) for (unsigned long i = 0; i < count; ++i) apply(d, list[i], program, marker);
            XFree(list);
            refresh = 0;
        }
        if (!XPending(d)) {
            int rc = poll(fds, 2, -1);
            if (rc < 0 && errno == EINTR) continue;
            if (rc < 0 || fds[1].revents || (fds[0].revents & (POLLERR | POLLHUP))) break;
        }
        while (XPending(d)) {
            XEvent e;
            XNextEvent(d, &e);
            if (e.type == PropertyNotify && e.xproperty.atom == clients) refresh = 1;
            if (e.type == PropertyNotify) {
                Atom key = e.xproperty.atom;
                if (key == icon_atom || key == motif || (custom_frame &&
                    (key == XA_WM_CLASS || key == pid_atom || key == XA_WM_TRANSIENT_FOR || key == types)))
                    apply(d, e.xproperty.window, program, marker);
            }
            if (e.type == MapNotify) apply(d, e.xmap.window, program, marker);
            /* A small placeholder can become the editor in place, even after
             * the desktop has reparented it. Ignore unrelated root events. */
            if (custom_frame && e.type == ConfigureNotify &&
                e.xconfigure.event == e.xconfigure.window &&
                e.xconfigure.width >= 640 && e.xconfigure.height >= 400)
                apply(d, e.xconfigure.window, program, marker);
        }
    }
    XCloseDisplay(d);
    return 0;
}

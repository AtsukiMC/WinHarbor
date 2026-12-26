/* Apply a program's own icon to its Wine windows, including late-created ones.
 * Keep Xlib and the X connection out of the supervisor. */
#include <X11/Xatom.h>
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <X11/extensions/Xdamage.h>
#include <dlfcn.h>
#include <errno.h>
#include <poll.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

enum { SIZE = 64, PIXELS = SIZE * SIZE };
static unsigned long icon[2 + PIXELS] = {SIZE, SIZE};
static Atom pid_atom, motif, icon_atom, clients, types, normal;
static int has_icon;
static bool match_frame, app_controls;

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

bool match_sizing_frame(Display *d, Window w, XRectangle *interior);

/* Keep the launcher usable even on minimal systems without libXdamage.
 * The library must stay loaded until XCloseDisplay runs its extension hooks. */
static int damage_event;
static __typeof__(XDamageCreate) *damage_create;
static __typeof__(XDamageDestroy) *damage_destroy;
static __typeof__(XDamageSubtract) *damage_subtract;

static void init_damage(Display *d)
{
    void *lib = dlopen("libXdamage.so.1", RTLD_NOW | RTLD_LOCAL);
    if (!lib) return;
    __typeof__(XDamageQueryExtension) *query = dlsym(lib, "XDamageQueryExtension");
    __typeof__(XDamageQueryVersion) *version = dlsym(lib, "XDamageQueryVersion");
    damage_create = dlsym(lib, "XDamageCreate");
    damage_destroy = dlsym(lib, "XDamageDestroy");
    damage_subtract = dlsym(lib, "XDamageSubtract");
    int base, error, major, minor;
    if (query && version && damage_create && damage_destroy && damage_subtract &&
        query(d, &base, &error) && version(d, &major, &minor))
        damage_event = base + XDamageNotify;
}

/* Keep independent deadlines for multiple windows, without idle polling. */
struct frame {
    Window window;
    int64_t due;
    bool settled;
    Damage damage;
    XRectangle interior;
    unsigned long cleared;
    struct frame *next;
};
static struct frame *frames;

static int64_t now_ms(void)
{
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (int64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

static struct frame *find_frame(Window w)
{
    for (struct frame *f = frames; f; f = f->next)
        if (f->window == w) return f;
    return NULL;
}

static void unwatch(Display *d, Window w)
{
    struct frame **link = &frames;
    while (*link && (*link)->window != w) link = &(*link)->next;
    if (*link) {
        struct frame *old = *link;
        *link = old->next;
        if (old->damage) damage_destroy(d, old->damage);
        free(old);
    }
}

static void schedule(struct frame *f)
{
    if (!f->due || f->settled) f->due = now_ms() + 16;
    f->settled = false;
}

static void watch_frame(Display *d, Window w)
{
    struct frame *f = calloc(1, sizeof(*f));
    if (!f) return;
    f->window = w;
    f->next = frames;
    frames = f;
    XSelectInput(d, w, PropertyChangeMask | ExposureMask | FocusChangeMask |
                      SubstructureNotifyMask | StructureNotifyMask);
    schedule(f);
}

static int update_frames(Display *d)
{
    if (!frames) return -1;
    int64_t now = now_ms(), next = 0;
    for (struct frame *f = frames; f; f = f->next) {
        if (!f->due) continue;
        if (now >= f->due) {
            bool separate = match_sizing_frame(d, f->window, &f->interior);
            if (f->damage && !separate) {
                damage_destroy(d, f->damage);
                f->damage = None;
            } else if (separate && damage_event && !f->damage) {
                f->damage = damage_create(d, f->window, XDamageReportBoundingBox);
            }
            if (f->damage) {
                /* Ignore notifications queued by our own fills. Requests
                 * after this clear can include fresh damage from Wine. */
                f->cleared = NextRequest(d);
                damage_subtract(d, f->damage, None, None);
            }
            f->due = f->settled ? 0 : now + 250;
            f->settled = true;
        }
        if (f->due && (!next || f->due < next)) next = f->due;
    }
    return next ? (int)(next - now) : -1;
}

static void apply(Display *d, Window w, const char *program, const char *marker)
{
    if (w == DefaultRootWindow(d)) return;
    unwatch(d, w);
    /* A new top-level can be mapped before Wine publishes its class or PID.
     * Subscribe before querying so a late property cannot slip through. */
    if (match_frame) XSelectInput(d, w, PropertyChangeMask);
    XClassHint hint = {0};
    if (!XGetClassHint(d, w, &hint)) return;
    int matches = hint.res_class && !strcasecmp(hint.res_class, program);
    XFree(hint.res_class);
    XFree(hint.res_name);
    if (!matches) {
        if (match_frame) XSelectInput(d, w, NoEventMask);
        return;
    }
    unsigned long n;
    unsigned long *pid = property(d, w, pid_atom, XA_CARDINAL, 1, &n);
    if (!pid) return;
    int owned = belongs(*pid, marker);
    XFree(pid);
    if (!owned) {
        if (match_frame) XSelectInput(d, w, NoEventMask);
        return;
    }
    if (!match_frame) XSelectInput(d, w, PropertyChangeMask);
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
    if (!match_frame || XGetTransientForHint(d, w, &parent)) return;
    /* Watch for the initial resize only. Normal window resizes should not
     * re-read the process environment and icon for every pointer motion. */
    XSelectInput(d, w, PropertyChangeMask | StructureNotifyMask);
    if (!XGetWindowAttributes(d, w, &a) || a.width < 320 || a.height < 180) return;
    XSelectInput(d, w, PropertyChangeMask);
    if (a.override_redirect) return;
    unsigned long *kind = property(d, w, types, XA_ATOM, 16, &n);
    int main_window = !kind || kind[0] == normal;
    XFree(kind);
    if (!main_window) return;
    unsigned long flags[5] = {0};
    unsigned long *old = property(d, w, motif, motif, 5, &n);
    if (old) memcpy(flags, old, n * sizeof *old);
    XFree(old);
    if (n >= 3 && (flags[0] & 2) && !flags[2]) {
        watch_frame(d, w);
        return;
    }
    /* A normal desktop title bar may provide the only close control.
     * Only the explicit application-controls mode can suppress it. */
    if (!app_controls || a.width < 640 || a.height < 400) {
        if (app_controls) XSelectInput(d, w, PropertyChangeMask | StructureNotifyMask);
        return;
    }
    flags[0] |= 2;
    flags[2] = 0;
    XChangeProperty(d, w, motif, motif, 32, PropModeReplace, (unsigned char *)flags, 5);
}

int present_program(const char *program, const char *marker, bool adjust, bool controls)
{
    uint32_t data[PIXELS];
    if (fread(data, sizeof *data, PIXELS, stdin) != PIXELS) return 1;
    for (int i = 0; i < PIXELS; i++) {
        icon[i+2] = data[i];
        if (data[i]) has_icon = 1;
    }
    match_frame = adjust;
    app_controls = controls;
    if (!has_icon && !match_frame) return 0;
    Display *d = XOpenDisplay(NULL);
    if (!d) return 1;
    XSetErrorHandler(gone);
    if (match_frame) init_damage(d);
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
        int delay = update_frames(d);
        if (!XPending(d)) {
            int rc = poll(fds, 2, delay);
            if (rc < 0 && errno == EINTR) continue;
            if (rc < 0 || fds[1].revents || (fds[0].revents & (POLLERR | POLLHUP))) break;
        }
        while (XPending(d)) {
            XEvent e;
            XNextEvent(d, &e);
            if (damage_event && e.type == damage_event) {
                XDamageNotifyEvent *change = (XDamageNotifyEvent *)&e;
                struct frame *f = find_frame(change->drawable);
                if (f && f->damage == change->damage && change->serial >= f->cleared) {
                    /* Let damage inside the child accumulate. Its bounding
                     * box can grow to the client edge without waking us on
                     * every video frame. Only redraw for an actual spill. */
                    XRectangle r = change->area, c = f->interior;
                    if (r.x < c.x || r.y < c.y || r.x + r.width > c.x + c.width ||
                        r.y + r.height > c.y + c.height) schedule(f);
                }
                continue;
            }
            if (e.type == PropertyNotify && e.xproperty.atom == clients) refresh = 1;
            if (e.type == PropertyNotify) {
                Atom key = e.xproperty.atom;
                if (key == icon_atom || key == motif || (match_frame &&
                    (key == XA_WM_CLASS || key == pid_atom ||
                     key == XA_WM_TRANSIENT_FOR || key == types)))
                    apply(d, e.xproperty.window, program, marker);
            }
            if (e.type == DestroyNotify) unwatch(d, e.xdestroywindow.window);
            if (e.type == MapNotify && e.xmap.event == root) apply(d, e.xmap.window, program, marker);
            if (!match_frame || e.type == PropertyNotify || e.xany.window == root) continue;
            struct frame *f = find_frame(e.xany.window);
            if (f) schedule(f);
            else if (e.type == ConfigureNotify && e.xconfigure.event == e.xconfigure.window &&
                     e.xconfigure.width >= 320 && e.xconfigure.height >= 180)
                apply(d, e.xconfigure.window, program, marker);
        }
    }
    while (frames) unwatch(d, frames->window);
    XCloseDisplay(d);
    return 0;
}

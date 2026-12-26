/* Xvfb fixture. Build as "wine" to exercise the helper's process checks. */
#include <X11/Xatom.h>
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <unistd.h>

static Display *display;
static Atom motif;

static void decorate(Window w)
{
    unsigned long hints[] = {2, 0, 1, 0, 0};
    XChangeProperty(display, w, motif, motif, 32, PropModeReplace,
                    (unsigned char *)hints, 5);
    XFlush(display);
}

static void identify(Window w, char *name)
{
    XClassHint hint = {name, name};
    XSetClassHint(display, w, &hint);
    unsigned long pid = getpid();
    XChangeProperty(display, w, XInternAtom(display, "_NET_WM_PID", False), XA_CARDINAL,
                    32, PropModeReplace, (unsigned char *)&pid, 1);
}

static Window window(char *name, int width, Window parent)
{
    Window w = XCreateSimpleWindow(display, DefaultRootWindow(display), 0, 0,
                                   width, 500, 0, 0, 0);
    if (name) identify(w, name);
    if (parent) XSetTransientForHint(display, w, parent);
    decorate(w);
    XMapWindow(display, w);
    return w;
}

static int decorated(Window w)
{
    Atom type;
    int format;
    unsigned long count, extra;
    unsigned char *data = NULL;
    if (XGetWindowProperty(display, w, motif, 0, 5, False, motif, &type, &format,
                           &count, &extra, &data) || count != 5 || format != 32)
        exit(2);
    int value = ((unsigned long *)data)[2];
    XFree(data);
    return value;
}

/* Wait for the helper to process the window before checking its frame. */
static int icon_ready(Window w, Atom icon)
{
    Atom type;
    int format;
    unsigned long count, extra;
    unsigned char *data = NULL;
    int result = XGetWindowProperty(display, w, icon, 0, 2, False, XA_CARDINAL,
                                    &type, &format, &count, &extra, &data);
    int ok = result == Success && type == XA_CARDINAL && format == 32 &&
             count == 2 && extra == 64 * 64 * 4 &&
             ((unsigned long *)data)[0] == 64 && ((unsigned long *)data)[1] == 64;
    XFree(data);
    return ok;
}

static int wait_for_window(Window w, Atom icon, int expect_frame)
{
    for (int i = 0; i < 100; i++) {
        if (icon_ready(w, icon) && decorated(w) == expect_frame) return 1;
        usleep(20000);
    }
    return 0;
}

static int editor_transitions(char *name, Atom icon, Window manager)
{
    /* The project manager is already visible. Wine maps new surfaces before
     * their final geometry and type are known. No new client list is sent. */
    Window editor = window(NULL, 320, None);
    XDeleteProperty(display, manager, icon);
    if (!wait_for_window(manager, icon, 0)) return 0;
    identify(editor, name);
    if (!wait_for_window(editor, icon, 1)) return 0;
    /* Round-trip via the manager so the initial map and icon events have
     * drained before changing only the geometry. */
    XDeleteProperty(display, manager, icon);
    if (!wait_for_window(manager, icon, 0)) return 0;
    XResizeWindow(display, editor, 1400, 800);
    if (!wait_for_window(editor, icon, 0)) return 0;

    Window transient = window(name, 900, manager);
    if (!wait_for_window(transient, icon, 1)) return 0;
    XDeleteProperty(display, transient, XA_WM_TRANSIENT_FOR);
    if (!wait_for_window(transient, icon, 0)) return 0;

    Window loading = window(name, 320, None);
    Atom types = XInternAtom(display, "_NET_WM_WINDOW_TYPE", False);
    Atom dialog = XInternAtom(display, "_NET_WM_WINDOW_TYPE_DIALOG", False);
    Atom normal = XInternAtom(display, "_NET_WM_WINDOW_TYPE_NORMAL", False);
    XChangeProperty(display, loading, types, XA_ATOM, 32, PropModeReplace,
                    (unsigned char *)&dialog, 1);
    XResizeWindow(display, loading, 1400, 800);
    if (!wait_for_window(loading, icon, 1)) return 0;
    XChangeProperty(display, loading, types, XA_ATOM, 32, PropModeReplace,
                    (unsigned char *)&normal, 1);
    return wait_for_window(loading, icon, 0);
}

static int pixel(Window w, int x, int y, unsigned long color)
{
    XImage *image = XGetImage(display, w, x, y, 1, 1, AllPlanes, ZPixmap);
    int matches = image && XGetPixel(image, 0, 0) == color;
    if (image) XDestroyImage(image);
    return matches;
}

static int wait_for_edge(Window w, unsigned long color)
{
    for (int i = 0; i < 100; ++i) {
        if (pixel(w, 0, 100, color)) return 1;
        usleep(10000);
    }
    return 0;
}

static void app_controls(Window w)
{
    unsigned long hints[] = {3, 0x3e, 0, 0, 0};
    XChangeProperty(display, w, motif, motif, 32, PropModeReplace, (unsigned char *)hints, 5);
}

static int sizing_frames(char *name, Atom icon, const char *mode)
{
    const unsigned long white = 0xffffff, blue = 0x254a73, orange = 0xe05103;
    int forced = !strcmp(mode, "_program-windows");
    Window w = window(name, 960, None);
    XSetWindowBackground(display, w, white);
    XClearWindow(display, w);
    if (!wait_for_window(w, icon, !forced) || !pixel(w, 0, 100, white)) return 0;

    Window client = XCreateSimpleWindow(display, w, 8, 7, 944, 485, 0, 0, blue);
    XMapWindow(display, client);
    XSync(display, False);
    if (!forced) {
        usleep(100000);
        if (!pixel(w, 0, 100, white) || !decorated(w)) return 0;
    }
    /* The app can switch to its own controls after mapping the window.
     * No title or particular executable name should be required. */
    app_controls(w);
    if (!strcmp(mode, "_program-icons")) {
        usleep(300000);
        return pixel(w, 0, 100, white);
    }
    if (!wait_for_edge(w, blue) || !pixel(w, 959, 100, blue) || !pixel(w, 500, 6, blue) ||
        !pixel(w, 500, 499, blue) || !pixel(client, 0, 0, blue)) return 0;

    /* A restored window has no top margin. Simulate a delayed Wine redraw
     * that writes pixels without generating Expose. */
    XSetWindowBackground(display, client, orange);
    XClearWindow(display, client);
    XMoveResizeWindow(display, client, 4, 0, 952, 496);
    XSync(display, False);
    usleep(50000);
    XClearWindow(display, w);
    if (!wait_for_edge(w, orange) || !pixel(client, 951, 0, orange)) return 0;

    /* Wine can redraw just the parent long after a restore, without
     * changing geometry, title or focus. Leave the top of the client intact. */
    usleep(360000);
    XClearWindow(display, w);
    XSync(display, False);
    if (!wait_for_edge(w, orange) || !pixel(client, 951, 0, orange)) return 0;

    /* A second visible pane must prevent painting, even on a watched window. */
    Window pane = XCreateSimpleWindow(display, w, 12, 22, 300, 100, 0, 0, blue);
    XMapWindow(display, pane);
    XClearWindow(display, w);
    XSync(display, False);
    usleep(300000);
    if (!pixel(w, 0, 100, white)) return 0;
    XUnmapWindow(display, pane);
    if (!wait_for_edge(w, orange)) return 0;

    /* A smaller pane does not identify a sizing border. */
    XResizeWindow(display, client, 700, 410);
    XClearArea(display, w, 0, 0, 0, 0, True);
    XSync(display, False);
    usleep(300000);
    return pixel(w, 0, 100, white);
}

static int stock_frame(char *name, Atom icon)
{
    Window w = window(name, 640, None);
    XSetWindowBackground(display, w, 0x632870);
    XClearWindow(display, w);
    GC gc = XCreateGC(display, w, 0, NULL);
    const unsigned long bevel[] = {0xe3e3e3, 0xffffff, 0xffffff, 0xf5f5f5};
    for (int i = 0; i < 4; i++) {
        XSetForeground(display, gc, bevel[i]);
        XDrawLine(display, w, gc, i, i, i, 495);
        XDrawLine(display, w, gc, i, i, 3, i);
    }
    /* A plain white line at the opposite edge belongs to the app. */
    XSetForeground(display, gc, 0xffffff);
    XFillRectangle(display, w, gc, 636, 0, 4, 500);
    XFreeGC(display, gc);
    app_controls(w);
    return wait_for_window(w, icon, 0) && wait_for_edge(w, 0x632870) &&
           pixel(w, 0, 0, 0x632870) && pixel(w, 3, 3, 0x632870) &&
           pixel(w, 639, 0, 0xffffff) && pixel(w, 639, 100, 0xffffff);
}

int main(int argc, char **argv)
{
    if (argc != 3 || !(display = XOpenDisplay(NULL))) return 2;
    motif = XInternAtom(display, "_MOTIF_WM_HINTS", False);
    Window main_window = window(argv[1], 960, None);
    Window small = window(argv[1], 320, None);
    Window dialog = window(argv[1], 840, main_window);
    Window other = window("editor.exe", 920, None);
    Window windows[] = {main_window, small, dialog, other};
    XChangeProperty(display, DefaultRootWindow(display),
                    XInternAtom(display, "_NET_CLIENT_LIST", False), XA_WINDOW,
                    32, PropModeReplace, (unsigned char *)windows, 4);
    Atom icon = XInternAtom(display, "_NET_WM_ICON", False);
    XSelectInput(display, main_window, PropertyChangeMask);
    int expect_frame = strcmp(argv[2], "_program-windows") != 0;
    for (int round = 0; round < 2; round++) {
        decorate(main_window);
        XDeleteProperty(display, main_window, icon);
        if (!wait_for_window(main_window, icon, expect_frame) ||
            !decorated(small) || !decorated(dialog) || !decorated(other)) return 1;
    }
    /* A 32-bit ARGB icon must not keep rewriting itself on a 64-bit Xlib. */
    XSync(display, True);
    usleep(100000);
    XSync(display, False);
    XEvent event;
    int writes = 0;
    while (XCheckTypedWindowEvent(display, main_window, PropertyNotify, &event))
        if (event.xproperty.atom == icon) writes++;
    if (writes > 1) {
        fprintf(stderr, "Unexpected icon feedback: %d rewrites\n", writes);
        return 1;
    }
    if (!expect_frame && !editor_transitions(argv[1], icon, main_window)) return 1;
    if (!sizing_frames(argv[1], icon, argv[2]) ||
        (!strcmp(argv[2], "_program-auto") && !stock_frame(argv[1], icon))) {
        fprintf(stderr, "Unexpected sizing frame for %s %s\n", argv[1], argv[2]);
        return 1;
    }
    printf("PASS %s %s: frames, transitions, icons and dialogs\n", argv[1], argv[2]);
    XCloseDisplay(display);
    return 0;
}

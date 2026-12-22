/* Xvfb fixture. Build as "wine" to exercise the helper's process checks. */
#include <X11/Xatom.h>
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <stdio.h>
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

static Window window(char *name, int width, Window parent)
{
    Window w = XCreateSimpleWindow(display, DefaultRootWindow(display), 0, 0,
                                   width, 500, 0, 0, 0);
    XClassHint hint = {name, name};
    XSetClassHint(display, w, &hint);
    if (parent) XSetTransientForHint(display, w, parent);
    unsigned long pid = getpid();
    XChangeProperty(display, w, XInternAtom(display, "_NET_WM_PID", False), XA_CARDINAL,
                    32, PropModeReplace, (unsigned char *)&pid, 1);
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

int main(int argc, char **argv)
{
    if (argc != 2 || !(display = XOpenDisplay(NULL))) return 2;
    motif = XInternAtom(display, "_MOTIF_WM_HINTS", False);
    Window main_window = window(argv[1], 960, None);
    Window small = window(argv[1], 320, None);
    Window dialog = window(argv[1], 840, main_window);
    Window other = window("editor.exe", 920, None);
    Window windows[] = {main_window, small, dialog, other};
    XChangeProperty(display, DefaultRootWindow(display),
                    XInternAtom(display, "_NET_CLIENT_LIST", False), XA_WINDOW,
                    32, PropModeReplace, (unsigned char *)windows, 4);
    for (int round = 0; round < 2; round++) {
        decorate(main_window);
        for (int i = 0; i < 100 && decorated(main_window); i++) usleep(20000);
        if (decorated(main_window) || !decorated(small) || !decorated(dialog) ||
            !decorated(other)) return 1;
    }
    printf("PASS %s: main window, repeated decorations, small window, dialog and other class\n", argv[1]);
    XCloseDisplay(display);
    return 0;
}

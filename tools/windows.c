/* Keep the X connection out of the GUI process. The supervisor verifies the
 * launch identity before passing us a list of candidate Wine processes. */
#include <X11/Xatom.h>
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>

enum { MAX_WINDOWS = 4096, DIALOG_PENDING = 3, MULTIPLE_DOCUMENTS = 4 };

struct request {
    Atom pid, protocols, close, window_type, dialog, wm_state;
    unsigned long pids[256];
    Window clients[MAX_WINDOWS], prompt, prompt_root;
    int count, sent, remaining, clients_found;
    bool single, probe;
};

/* It is normal for a window to disappear during enumeration. */
static int window_gone(Display *display, XErrorEvent *event) {
    (void)display;
    (void)event;
    return 0;
}

static bool targeted(Display *display, Window window, const struct request *request) {
    Atom type;
    int format;
    unsigned long size, extra;
    unsigned char *data = NULL;
    bool match = false;
    if (XGetWindowProperty(display, window, request->pid, 0, 1, False, XA_CARDINAL,
                           &type, &format, &size, &extra, &data) == Success &&
        type == XA_CARDINAL && format == 32 && size == 1 && !extra && data) {
        for (int i = 0; i < request->count; ++i)
            if (*(unsigned long *)data == request->pids[i]) match = true;
    }
    if (data) XFree(data);
    return match;
}

static bool is_dialog(Display *display, Window window, const struct request *request) {
    Atom type;
    int format;
    unsigned long size, extra;
    unsigned char *data = NULL;
    bool dialog = false;
    if (XGetWindowProperty(display, window, request->window_type, 0, 1, False, XA_ATOM,
                           &type, &format, &size, &extra, &data) == Success &&
        type == XA_ATOM && format == 32 && size == 1 && data)
        dialog = *(Atom *)data == request->dialog;
    if (data) XFree(data);
    return dialog;
}

/* A minimized client can still handle WM_DELETE_WINDOW or have a pending
 * save dialog. Unmapped tray and helper windows must stay out of the list. */
static bool is_minimized(Display *display, Window window, const struct request *request) {
    Atom type;
    int format;
    unsigned long size, extra;
    unsigned char *data = NULL;
    bool iconic = false;
    if (XGetWindowProperty(display, window, request->wm_state, 0, 2, False, request->wm_state,
                           &type, &format, &size, &extra, &data) == Success &&
        type == request->wm_state && format == 32 && size == 2 && !extra && data)
        iconic = *(unsigned long *)data == IconicState;
    if (data) XFree(data);
    return iconic;
}

/* Classify the whole launch before sending a single WM_DELETE_WINDOW. Wine
 * can mark a prompt as a transient dialog without setting _NET_WM_STATE_MODAL. */
static void collect(Display *display, Window window, struct request *request) {
    XWindowAttributes attrs;
    Window parent;
    if (!XGetWindowAttributes(display, window, &attrs) || attrs.override_redirect ||
        (!request->single && attrs.map_state != IsViewable && !is_minimized(display, window, request))) return;
    if (XGetTransientForHint(display, window, &parent)) {
        if (parent && targeted(display, parent, request) && is_dialog(display, window, request)) {
            request->prompt = window;
            request->prompt_root = attrs.root;
        }
        return;
    }
    if (request->clients_found < MAX_WINDOWS)
        request->clients[request->clients_found++] = window;
}

static void request_close(Display *display, Window window, struct request *request) {
    XWindowAttributes attrs;
    Window parent;
    if (!targeted(display, window, request) ||
        !XGetWindowAttributes(display, window, &attrs) || attrs.override_redirect ||
        (attrs.map_state != IsViewable && !is_minimized(display, window, request)) ||
        XGetTransientForHint(display, window, &parent)) return;
    Atom *protocols = NULL;
    int count;
    if (!XGetWMProtocols(display, window, &protocols, &count)) return;
    for (int i = 0; i < count; ++i) {
        if (protocols[i] != request->close) continue;
        XEvent event = {0};
        event.xclient.type = ClientMessage;
        event.xclient.window = window;
        event.xclient.message_type = request->protocols;
        event.xclient.format = 32;
        event.xclient.data.l[0] = (long)request->close;
        event.xclient.data.l[1] = CurrentTime;
        if (XSendEvent(display, window, False, NoEventMask, &event)) request->sent++;
        break;
    }
    XFree(protocols);
}

/* Window managers may reparent clients into a frame. Never descend into a
 * matched client: its controls are not independent application windows. */
static void visit(Display *display, Window parent, int depth, struct request *request) {
    Window root, ancestor, *children = NULL;
    unsigned int count;
    if (!XQueryTree(display, parent, &root, &ancestor, &children, &count)) return;
    for (unsigned int i = 0; i < count && request->remaining-- > 0; ++i) {
        if (targeted(display, children[i], request))
            collect(display, children[i], request);
        else if (depth > 0)
            visit(display, children[i], depth - 1, request);
    }
    if (children) XFree(children);
}

static bool activate(Display *display, Window root, Window window) {
    Atom active = XInternAtom(display, "_NET_ACTIVE_WINDOW", True);
    if (!active) return false;
    XEvent event = {0};
    event.xclient.type = ClientMessage;
    event.xclient.window = window;
    event.xclient.message_type = active;
    event.xclient.format = 32;
    event.xclient.data.l[0] = 2;  /* User chose a window from a task list. */
    event.xclient.data.l[1] = CurrentTime;
    return XSendEvent(display, root, False, SubstructureRedirectMask | SubstructureNotifyMask, &event);
}

/* The stacking list includes minimized windows. For an application hosting
 * several documents in one process, count all of them before closing any.
 * Only a window manager can reliably distinguish these from hidden controls. */
static bool managed_windows(Display *display, Window root, struct request *request) {
    Atom stacking = XInternAtom(display, "_NET_CLIENT_LIST_STACKING", True);
    if (!stacking) return false;

    Atom type;
    int format;
    unsigned long size, extra;
    unsigned char *data = NULL;
    bool success = false;
    if (XGetWindowProperty(display, root, stacking, 0, MAX_WINDOWS, False, XA_WINDOW,
                           &type, &format, &size, &extra, &data) == Success &&
        type == XA_WINDOW && format == 32 && !extra && data) {
        /* A complete list with no matching clients is the only positive
         * evidence of a hidden app. A missing WM or truncated list is not. */
        success = request->probe;
        Window *windows = (Window *)data;
        for (unsigned long i = size; i > 0; --i) {
            Window window = windows[i - 1];
            if (!targeted(display, window, request)) continue;
            if (request->probe) {
                success = false;
                break;
            }
            if (request->single) {
                collect(display, window, request);
            } else {
                success = activate(display, root, window);
                break;
            }
        }
    }
    if (data) XFree(data);
    return success;
}

int manage_windows(const char *action) {
    bool present = strcmp(action, "_present-window") == 0;
    bool single = strcmp(action, "_close-document") == 0;
    bool probe = strcmp(action, "_windows-hidden") == 0;
    if (!present && !single && !probe && strcmp(action, "_close-windows") != 0)
        return -1;
    struct request request = { .remaining = MAX_WINDOWS, .single = single, .probe = probe };
    unsigned long pid;
    while (scanf("%lu", &pid) == 1) {
        if (pid <= 1 || pid > 0x7fffffff || request.count == 256) return 2;
        request.pids[request.count++] = pid;
    }
    if (!request.count || !feof(stdin)) return 2;
    Display *display = XOpenDisplay(NULL);
    if (!display) return 1;
    XSetErrorHandler(window_gone);
    request.wm_state = XInternAtom(display, "WM_STATE", False);
    request.pid = XInternAtom(display, "_NET_WM_PID", False);
    request.protocols = XInternAtom(display, "WM_PROTOCOLS", False);
    request.close = XInternAtom(display, "WM_DELETE_WINDOW", False);
    request.window_type = XInternAtom(display, "_NET_WM_WINDOW_TYPE", False);
    request.dialog = XInternAtom(display, "_NET_WM_WINDOW_TYPE_DIALOG", False);
    for (int s = 0; s < ScreenCount(display); ++s) {
        Window root = RootWindow(display, s);
        if (probe) {
            if (!managed_windows(display, root, &request)) {
                XCloseDisplay(display);
                return 1;
            }
        } else if (!present && !single) {
            visit(display, root, 3, &request);
        } else if (managed_windows(display, root, &request)) {
            request.sent++;
            break;
        }
    }
    if (request.prompt) {
        if (targeted(display, request.prompt, &request))
            activate(display, request.prompt_root, request.prompt);
        XCloseDisplay(display);
        return DIALOG_PENDING;
    }
    if (single && request.clients_found > 1) {
        XCloseDisplay(display);
        return MULTIPLE_DOCUMENTS;
    }
    for (int i = 0; i < request.clients_found; ++i)
        request_close(display, request.clients[i], &request);
    XCloseDisplay(display);
    return probe || request.sent ? 0 : 1;
}

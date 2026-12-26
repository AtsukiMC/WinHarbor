/* Wine X11 sizing frames. Never resize the window, change its input region
 * or write a palette into a prefix shared by other applications. */
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <stdbool.h>
#include <stdint.h>

/* Read only a small swatch at the inside edge, never the desktop. Do not
 * copy text or images into a border if the edge isn't a flat colour. */
static bool edge_colour(Display *d, Window w, int x, int y, unsigned long *colour)
{
    XImage *sample = XGetImage(d, w, x, y, 16, 1, AllPlanes, ZPixmap);
    if (!sample) return false;
    unsigned long base = XGetPixel(sample, 0, 0);
    bool flat = sample->depth == 24 || (base >> 24) == 255;
    for (int i = 1; flat && i < sample->width; i++) {
        unsigned long pixel = XGetPixel(sample, i, 0);
        if ((pixel >> 24) != (base >> 24)) flat = false;
        for (int shift = 0; shift < 24; shift += 8) {
            int delta = (int)((pixel >> shift) & 255) - (int)((base >> shift) & 255);
            if (delta < -8 || delta > 8) flat = false;
        }
    }
    XDestroyImage(sample);
    *colour = base | 0xff000000UL;
    return flat;
}

/* GDI may draw the client and resize handle on one surface. Only touch
 * intact runs of the stock Wine raised bevel. A plain white edge, a
 * different theme or a partially redrawn strip is not sufficient. */
static bool stock_bevel(Display *d, Window w, XRectangle r, int width, int height)
{
    static const uint32_t light[] = {0xe3e3e3, 0xffffff, 0xffffff, 0xf5f5f5};
    static const uint32_t shadow[] = {0x6a6a6a, 0xa6a6a6, 0xffffff, 0xf5f5f5};
    XImage *strip = XGetImage(d, w, r.x, r.y, r.width, r.height, AllPlanes, ZPixmap);
    if (!strip) return false;
    bool matches = true;
    for (int y = 0; matches && y < r.height; y++) {
        for (int x = 0; x < r.width; x++) {
            /* Wine paints the shadow last where the two bevels meet. */
            int left = r.x + x, top = r.y + y;
            int right = width - 1 - left, bottom = height - 1 - top;
            int bright = left < top ? left : top;
            int dark = right < bottom ? right : bottom;
            uint32_t expected = bright < dark ? light[bright] : shadow[dark];
            unsigned long pixel = XGetPixel(strip, x, y);
            if ((strip->depth == 32 && (pixel >> 24) != 255) ||
                (pixel & 0xffffff) != expected) {
                matches = false;
                break;
            }
        }
    }
    XDestroyImage(strip);
    return matches;
}

static int gdi_frame(Display *d, Window w, int width, int height, XRectangle *strips,
                     unsigned long *colour)
{
    XRectangle edges[] = {
        {0, 4, 4, height - 8}, {width - 4, 4, 4, height - 8},
        {4, 0, width - 8, 4}, {4, height - 4, width - 8, 4}
    };
    int count = 0;
    for (int i = 0; i < 4; i++)
        if (stock_bevel(d, w, edges[i], width, height)) strips[count++] = edges[i];
    if (!count || !edge_colour(d, w, 8, 5, colour)) return 0;
    for (int i = 0; i < 4; i++) {
        XRectangle corner = {i & 1 ? width - 4 : 0, i & 2 ? height - 4 : 0, 4, 4};
        if (stock_bevel(d, w, corner, width, height)) strips[count++] = corner;
    }
    return count;
}

static bool rgb_surface(const XWindowAttributes *a)
{
    return (a->depth == 24 || a->depth == 32) && a->visual->class == TrueColor &&
           a->visual->red_mask == 0xff0000 && a->visual->green_mask == 0xff00 &&
           a->visual->blue_mask == 0xff;
}

/* Return the client area we can safely ignore in damage notifications.
 * On single-surface GDI windows the frame has no separate boundary. */
bool match_sizing_frame(Display *d, Window w, XRectangle *interior)
{
    Window root, parent, *children = NULL;
    unsigned int n;
    XWindowAttributes a;
    if (!XGetWindowAttributes(d, w, &a) || a.map_state != IsViewable || a.override_redirect ||
        a.width < 320 || a.height < 180 || a.width > 32767 || a.height > 32767 ||
        !rgb_surface(&a)) return false;
    if (!XQueryTree(d, w, &root, &parent, &children, &n)) return false;
    if (n > 32) {
        XFree(children);
        return false;
    }
    Window client = None;
    XWindowAttributes c;
    for (unsigned int i = 0; i < n; ++i) {
        XWindowAttributes child;
        if (!XGetWindowAttributes(d, children[i], &child)) {
            XFree(children);
            return false;
        }
        if (child.class == InputOnly || child.map_state != IsViewable) continue;
        if (client) {
            XFree(children);
            return false;
        }
        client = children[i];
        c = child;
    }
    XFree(children);
    XRectangle strips[8];
    unsigned long colour;
    int count;
    if (client) {
        /* Wine places an OpenGL client at the offset of the Windows client
         * rectangle. Exclude panels, menu bars and intermediate layouts. */
        if (c.border_width || !rgb_surface(&c)) return false;
        int edge = c.x;
        if (edge < 1 || edge > 16 || c.y < 0 || c.y > edge ||
            a.width != c.width + 2 * edge || a.height != c.height + c.y + edge) return false;
        *interior = (XRectangle){c.x, c.y, c.width, c.height};
        if (!edge_colour(d, client, c.width / 2 - 8, 1, &colour)) return true;
        strips[0] = (XRectangle){0, 0, edge, a.height};
        strips[1] = (XRectangle){a.width - edge, 0, edge, a.height};
        strips[2] = (XRectangle){edge, 0, c.width, c.y};
        strips[3] = (XRectangle){edge, a.height - edge, c.width, edge};
        count = 4;
    } else if (!n) {
        count = gdi_frame(d, w, a.width, a.height, strips, &colour);
        if (!count) return false;
    } else return false;

    /* Xlib's ClipByChildren also protects a moving client. */
    XGCValues values = {.foreground = colour};
    GC gc = XCreateGC(d, w, GCForeground, &values);
    if (gc) {
        XFillRectangles(d, w, gc, strips, count);
        XFreeGC(d, gc);
    }
    return client != None;
}

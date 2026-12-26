/* A simulated two-monitor desktop for the native helper. Window handles point
 * to small numbered slots. The test only loads this library in a subprocess. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int slots[11] = {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10};
typedef struct Node { int *data; struct Node *next, *prev; } Node;
static Node windows[10];
#define LOGIN (!strcmp(getenv("TEST_PHASE"), "login"))
#define AFTER (!strcmp(getenv("TEST_PHASE"), "after"))

/* Return an integer property from a simulated object.
 * Parameters: object - simulated handle.
 * Returns: the requested property. */
#define INTEGER(name, expression) int name(int *object) { \
    fprintf(stderr, #name " object=%d\n", *object); \
    int value = (expression); fprintf(stderr, "%d\n", value); return value; }
INTEGER(gdk_display_get_n_monitors, 2)
INTEGER(wnck_window_is_skip_tasklist, *object == 7)
INTEGER(wnck_window_is_maximized, (*object == 9 && !AFTER) || (*object == 1 && AFTER))
INTEGER(wnck_window_is_fullscreen, *object == 3 && !LOGIN)
INTEGER(wnck_window_get_pid, AFTER && *object == 6 ? 999 : 300 + *object)
INTEGER(wnck_window_get_window_type, 0)
INTEGER(wnck_workspace_get_number, *object)

/* Retrieve a borrowed desktop object or property.
 * Parameters: object - simulated handle.
 * Returns: the requested property or handle. */
#define PROPERTY(type, name, expression) type name(int *object) { \
    fprintf(stderr, #name " object=%d\n", *object); type result = (expression); \
    fprintf(stderr, "result=<redacted>\n"); return result; }
PROPERTY(unsigned long, wnck_window_get_xid, *object)
PROPERTY(const char *, wnck_window_get_name, "secret title")
PROPERTY(const char *, wnck_window_get_class_group_name, "app")
PROPERTY(const char *, wnck_window_get_class_instance_name, "app")
PROPERTY(const char *, wnck_window_get_role, NULL)
PROPERTY(int *, wnck_window_get_workspace, slots)
PROPERTY(int *, wnck_window_get_transient, *object == 3 ? slots : NULL)

/* Refuse to start a non-X11 or scaled simulation.
 * Parameters: argc - unused argument count; argv - unused arguments.
 * Returns: true for the expected environment. */
int gtk_init_check(int *argc, char ***argv) {
    fprintf(stderr, "argc=%p argv=%p\n", (void*)argc, (void*)argv);
    int ok = !strcmp(getenv("GDK_SCALE"), "1") && !strcmp(getenv("GDK_BACKEND"), "x11");
    fprintf(stderr, "%d\n", ok);
    return ok;
}

/* Return the sole desktop.
 * Parameters: none.
 * Returns: default object handle. */
#define DEFAULT(name) int *name(void) { fprintf(stderr, #name " parameters=none\nresult=0\n"); return slots; }
DEFAULT(wnck_screen_get_default)
DEFAULT(gdk_display_get_default)

/* Look up a numbered workspace or monitor.
 * Parameters: object - simulated handle; i - zero-based index.
 * Returns: indexed handle. */
#define INDEX(name) int *name(int *object, int i) { \
    fprintf(stderr, #name " object=%d i=%d\nresult=%d\n", *object, i, i); return slots+i; }
INDEX(gdk_display_get_monitor)
INDEX(wnck_screen_get_workspace)

/* Describe the requested monitor.
 * Parameters: object - monitor; rect - output coordinates and dimensions.
 * Returns: None. */
void gdk_monitor_get_geometry(int *object, int *rect) {
    fprintf(stderr, "object=%d rect=%p\n", *object, (void*)rect);
    rect[0] = 1920 * *object; rect[1] = 0; rect[2] = 1920; rect[3] = 1080;
    fprintf(stderr, "None\n");
}

/* Publish windows, dropping one after standby.
 * Parameters: screen - simulated screen.
 * Returns: the linked list of window handles. */
Node *wnck_screen_get_windows(int *screen) {
    fprintf(stderr, "screen=%d\n", *screen);
    Node *head = NULL;
    for (int i = LOGIN ? 3 : 10; i; i--) {
        if (AFTER && i == 5) continue;
        windows[i-1] = (Node){slots+i, head, NULL};
        head = windows+i-1;
    }
    fprintf(stderr, "head=%p\n", (void*)head);
    return head;
}

/* Simulate standby displacing selected windows.
 * Parameters: win - window; x - left; y - top; w - width; h - height.
 * Returns: None. */
void wnck_window_get_geometry(int *win, int *x, int *y, int *w, int *h) {
    fprintf(stderr, "win=%d x=%p y=%p w=%p h=%p\n", *win, (void*)x, (void*)y, (void*)w, (void*)h);
    int moved = AFTER && *win != 4 && *win != 10;
    *x = moved ? 50 : LOGIN || *win == 8 ? 100 : 2000;
    *y = moved ? 70 : LOGIN ? 100 : *win * 50;
    *w = 800; *h = 600;
    fprintf(stderr, "None\n");
}

/* Simulate a single-handle operation.
 * Parameters: object - desktop object.
 * Returns: None. */
#define OP(name, label) void name(int *object) { \
    fprintf(stderr, label " %d\nNone\n", *object); }
OP(gdk_display_sync, "sync")
OP(wnck_screen_force_update, "update")
OP(wnck_window_maximize, "action maximize")
OP(wnck_window_unmaximize, "action unmaximize")

/* Record workspace changes.
 * Parameters: win - window; workspace - target desktop.
 * Returns: None. */
void wnck_window_move_to_workspace(int *win, int *workspace) {
    fprintf(stderr, "action workspace %d %d\nNone\n", *win, *workspace);
}

/* Record fullscreen changes.
 * Parameters: win - window; flag - requested state.
 * Returns: None. */
void wnck_window_set_fullscreen(int *win, int flag) {
    fprintf(stderr, "action fullscreen %d %d\nNone\n", *win, flag);
}

/* Verify absolute coordinates and record the requested frame.
 * Parameters: win - window; gravity - static positioning; mask - geometry flags;
 * x - left; y - top; w - width; h - height.
 * Returns: None. */
void wnck_window_set_geometry(int *win, int gravity, int mask, int x, int y, int w, int h) {
    fprintf(stderr, "action frame %d %d %d %d %d\ngravity=%d mask=%d\n", *win, x, y, w, h, gravity, mask);
    if (gravity != 10 || mask != 15) abort();
    fprintf(stderr, "None\n");
}

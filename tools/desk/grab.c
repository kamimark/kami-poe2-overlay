/* One window as raw pixels on stdout, straight from KWin (ScreenShot2.CaptureWindow): ~20x faster than Spectacle, and
 * nothing that lies over the window is in the picture.
 * Output: "width height stride format\n", then stride * height bytes. Usage: poe2-grab <window id: KWin's internalId>
 *        poe2-grab x y width height   (that part of the screen, with everything on it)
 * KWin only serves programs whose .desktop file asks for the interface; tools/grab.py builds and registers this. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <systemd/sd-bus.h>

int main(int argc, char **argv) {
    if (argc != 2 && argc != 5) return 2;
    int fd[2];
    sd_bus *bus = NULL;
    sd_bus_message *m = NULL, *reply = NULL;
    sd_bus_error err = SD_BUS_ERROR_NULL;
    if (pipe(fd) || sd_bus_open_user(&bus) < 0) return 3;
    if (sd_bus_message_new_method_call(bus, &m, "org.kde.KWin", "/org/kde/KWin/ScreenShot2",
                                       "org.kde.KWin.ScreenShot2", argc == 2 ? "CaptureWindow" : "CaptureArea") < 0)
        return 3;
    if ((argc == 5 ? sd_bus_message_append(m, "iiuua{sv}h", atoi(argv[1]), atoi(argv[2]), (unsigned)atoi(argv[3]),
                                           (unsigned)atoi(argv[4]), 1, "include-cursor", "b", 0, fd[1]) :
        sd_bus_message_append(m, "sa{sv}h", argv[1], 3, "include-cursor", "b", 0, "include-decoration", "b", 0,
                              "include-shadow", "b", 0, fd[1])) < 0)
        return 3;
    if (sd_bus_call(bus, m, 5000000, &err, &reply) < 0) {
        fprintf(stderr, "%s: %s\n", err.name ? err.name : "?", err.message ? err.message : "?");
        return 4;
    }
    sd_bus_message_unref(m); /* holds a copy of the pipe's write end */
    close(fd[1]);
    unsigned width = 0, height = 0, stride = 0, format = 0;
    if (sd_bus_message_enter_container(reply, 'a', "{sv}") < 0) return 5;
    while (sd_bus_message_enter_container(reply, 'e', "sv") > 0) {
        const char *key, *type;
        sd_bus_message_read(reply, "s", &key);
        sd_bus_message_peek_type(reply, NULL, &type);
        unsigned *to = !strcmp(key, "width") ? &width : !strcmp(key, "height") ? &height
                     : !strcmp(key, "stride") ? &stride : !strcmp(key, "format") ? &format : NULL;
        if (to && !strcmp(type, "u")) sd_bus_message_read(reply, "v", "u", to);
        else sd_bus_message_skip(reply, "v");
        sd_bus_message_exit_container(reply);
    }
    printf("%u %u %u %u\n", width, height, stride, format);
    fflush(stdout);
    static char buf[1 << 20];
    size_t left = (size_t)stride * height;
    while (left) {
        ssize_t n = read(fd[0], buf, left < sizeof buf ? left : sizeof buf);
        if (n <= 0) return 6;
        if (fwrite(buf, 1, n, stdout) != (size_t)n) return 7;
        left -= n;
    }
    return 0;
}

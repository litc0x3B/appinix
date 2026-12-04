/* Minimal ELF stub for $APPIMAGE in appinix compat mode.
 * Launches AppRun directly when already inside this app's FHS ($APPDIR),
 * or enters the bwrap FHS wrapper when invoked externally.
 */
#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#ifndef BWRAP_PATH
#error "BWRAP_PATH must be defined"
#endif
#ifndef APPRUN_PATH
#error "APPRUN_PATH must be defined"
#endif
#ifndef CONTENTS_DIR
#error "CONTENTS_DIR must be defined"
#endif
#ifndef SELF_APPIMAGE
#error "SELF_APPIMAGE must be defined"
#endif

int main(int argc, char *argv[]) {
    const char *appdir = getenv("APPDIR");
    (void)argc;

    if (appdir != NULL && strcmp(appdir, CONTENTS_DIR) == 0) {
        argv[0] = (char *)APPRUN_PATH;
        execv(APPRUN_PATH, argv);
        perror("appinix-stub: execv AppRun");
        return 127;
    }

    const char *appimage = getenv("APPIMAGE");
    if (appimage == NULL || appimage[0] == '\0') {
        if (setenv("APPIMAGE", SELF_APPIMAGE, 1) != 0) {
            perror("appinix-stub: setenv APPIMAGE");
            return 127;
        }
    }

    argv[0] = (char *)BWRAP_PATH;
    execv(BWRAP_PATH, argv);
    perror("appinix-stub: execv bwrap");
    return 127;
}

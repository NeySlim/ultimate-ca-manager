/* A PKCS#11 module that answers like the one it relays to, only late. The directory named by
 * SLOW_PKCS11_DIR drives it: a file named after a function (C_OpenSession, C_Login, C_Sign) holds the
 * seconds that function sleeps, in C, before it runs. The file "log" there receives one line per login and,
 * as the caller initialized the module without locking, one "OVERLAP" line per call made during another.
 */
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

typedef unsigned long rv;
enum { LAST = 68, OPEN_SESSION = 13, LOGIN = 19, SIGN = 44 };
static void *table[LAST + 1];
static rv (*open_session)(rv, rv, void *, void *, void *);
static rv (*login)(rv, rv, unsigned char *, rv);
static rv (*sign)(rv, unsigned char *, rv, unsigned char *, rv *);
static int inside;

static void note(const char *line)
{
    char path[4096];
    FILE *out;
    snprintf(path, sizeof path, "%s/log", getenv("SLOW_PKCS11_DIR"));
    if ((out = fopen(path, "a"))) { fprintf(out, "%s\n", line); fclose(out); }
}

static void enter(const char *name)
{
    char path[4096];
    double seconds = 0;
    FILE *in;
    if (__atomic_fetch_add(&inside, 1, __ATOMIC_SEQ_CST)) note("OVERLAP");
    snprintf(path, sizeof path, "%s/%s", getenv("SLOW_PKCS11_DIR"), name);
    if ((in = fopen(path, "r"))) { if (fscanf(in, "%lf", &seconds) != 1) seconds = 0; fclose(in); }
    if (seconds > 0) {
        struct timespec left = { (time_t) seconds, (long) ((seconds - (time_t) seconds) * 1e9) };
        while (nanosleep(&left, &left)) ;
    }
}

static rv leave(rv value) { __atomic_fetch_sub(&inside, 1, __ATOMIC_SEQ_CST); return value; }

static rv slow_open(rv slot, rv flags, void *app, void *notify, void *handle)
{
    enter("C_OpenSession");
    return leave(open_session(slot, flags, app, notify, handle));
}

static rv slow_login(rv session, rv user, unsigned char *pin, rv length)
{
    rv result;
    char line[64];
    enter("C_Login");
    result = leave(login(session, user, pin, length));
    snprintf(line, sizeof line, "login 0x%lx", result);
    note(line);
    return result;
}

static rv slow_sign(rv session, unsigned char *data, rv length, unsigned char *out, rv *size)
{
    enter("C_Sign");
    return leave(sign(session, data, length, out, size));
}

rv C_GetFunctionList(void **list)
{
    void *real = dlopen(getenv("SLOW_PKCS11_MODULE"), RTLD_NOW);
    rv (*get)(void **) = real ? (rv (*)(void **)) dlsym(real, "C_GetFunctionList") : NULL;
    void **functions;
    rv result = get ? get((void **) &functions) : 5 /* CKR_GENERAL_ERROR */;
    if (result) return result;
    memcpy(table, functions, sizeof table);
    open_session = table[OPEN_SESSION]; table[OPEN_SESSION] = slow_open;
    login = table[LOGIN]; table[LOGIN] = slow_login;
    sign = table[SIGN]; table[SIGN] = slow_sign;
    *list = table;
    return 0;
}

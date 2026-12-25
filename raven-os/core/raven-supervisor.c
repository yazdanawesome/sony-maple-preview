#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define MAX_SERVICES 24
#define NAME_LEN 48
#define CMD_LEN 384
#define LINE_LEN 512
#define STOP_GRACE_MS 2000

typedef struct {
    char name[NAME_LEN], command[CMD_LEN];
    int restart, limit, attempts, enabled;
    pid_t pid, pgid;
    long long retry_at;
} service_t;

static service_t svcs[MAX_SERVICES];
static size_t count;
static volatile sig_atomic_t stopping;

static void signal_handler(int sig) { (void)sig; stopping = 1; }

static long long now_ms(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts)) return 0;
    return (long long)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

static void pause_ms(long ms) {
    struct timespec ts = {ms / 1000, (ms % 1000) * 1000000};
    nanosleep(&ts, NULL);
}

static void log_line(const char *level, const char *name, const char *msg) {
    time_t t = time(NULL);
    struct tm tmv;
    char stamp[32] = "unknown-time";
    if (gmtime_r(&t, &tmv)) strftime(stamp, sizeof stamp, "%Y-%m-%dT%H:%M:%SZ", &tmv);
    printf("%s [%s] [%s] %s\n", stamp, level, name ? name : "raven", msg);
    fflush(stdout);
}

static int load_config(const char *path) {
    FILE *f = fopen(path, "r");
    char line[LINE_LEN];
    unsigned long ln = 0;
    if (!f) { perror("config open"); return -1; }
    while (fgets(line, sizeof line, f)) {
        ln++;
        size_t n = strlen(line);
        if (n == sizeof line - 1 && line[n-1] != '\n') goto invalid;
        while (n && (line[n-1] == '\n' || line[n-1] == '\r')) line[--n] = '\0';
        if (!n || line[0] == '#') continue;
        if (count >= MAX_SERVICES) goto invalid;
        char *fields[4] = {line, NULL, NULL, NULL};
        for (int i = 1; i < 4; i++) {
            char *p = strchr(fields[i-1], '|');
            if (!p) goto invalid;
            *p = '\0';
            fields[i] = p+1;
        }
        char *name = fields[0], *cmd = fields[1], *flag = fields[2], *lim = fields[3];
        if (!*name || !*cmd || !*lim || strchr(lim, '|') ||
            strlen(name) >= NAME_LEN || strlen(cmd) >= CMD_LEN ||
            strspn(name, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-") != strlen(name) ||
            (strcmp(flag, "0") && strcmp(flag, "1")) ||
            strspn(lim, "0123456789") != strlen(lim)) goto invalid;
        errno = 0;
        char *end;
        long limit = strtol(lim, &end, 10);
        if (errno || *end || limit > 20) goto invalid;
        for (size_t i = 0; i < count; i++) if (!strcmp(name, svcs[i].name)) goto invalid;
        service_t *s = &svcs[count++];
        snprintf(s->name, sizeof s->name, "%s", name);
        snprintf(s->command, sizeof s->command, "%s", cmd);
        s->restart = flag[0] == '1';
        s->limit = (int)limit;
        s->enabled = 1;
    }
    if (ferror(f)) goto invalid;
    fclose(f);
    if (!count) { fprintf(stderr, "empty service configuration\n"); return -1; }
    return 0;
invalid:
    fprintf(stderr, "invalid config line %lu\n", ln);
    fclose(f);
    return -1;
}

static int start_service(service_t *s) {
    pid_t p = fork();
    if (p < 0) { log_line("ERROR", s->name, "fork failed"); return -1; }
    if (!p) {
        struct sigaction sa = {0};
        sa.sa_handler = SIG_DFL;
        sigemptyset(&sa.sa_mask);
        sigaction(SIGTERM, &sa, NULL);
        sigaction(SIGINT, &sa, NULL);
        if (setpgid(0, 0)) _exit(126);
        execl("/bin/sh", "sh", "-c", s->command, (char *)NULL);
        _exit(127);
    }
    /* Child and parent both set the group to close the fork/exec race. */
    if (setpgid(p, p) && errno != EACCES && errno != ESRCH) {
        kill(p, SIGKILL);
        while (waitpid(p, NULL, 0) < 0 && errno == EINTR) {}
        log_line("ERROR", s->name, "setpgid failed");
        return -1;
    }
    s->pid = s->pgid = p;
    char b[80];
    snprintf(b, sizeof b, "started pid=%ld", (long)p);
    log_line("INFO", s->name, b);
    return 0;
}

static void signal_group(service_t *s, int sig) {
    if (s->pgid > 1 && kill(-s->pgid, sig) && errno != ESRCH)
        log_line("WARN", s->name, "process group signal failed");
}

static void reap(int shutting_down) {
    for (;;) {
        int status = 0;
        pid_t p = waitpid(-1, &status, WNOHANG);
        if (p <= 0) {
            if (p < 0 && errno != ECHILD && errno != EINTR) {
                log_line("ERROR", NULL, "waitpid failure");
                stopping = 1;
            }
            return;
        }
        for (size_t i = 0; i < count; i++) {
            service_t *s = &svcs[i];
            if (s->pid != p) continue;
            s->pid = 0;
            char b[100];
            if (WIFEXITED(status))
                snprintf(b, sizeof b, "child exited status=%d", WEXITSTATUS(status));
            else
                snprintf(b, sizeof b, "child terminated signal=%d", WIFSIGNALED(status) ? WTERMSIG(status) : 0);
            log_line("WARN", s->name, b);
            if (!shutting_down) {
                /* A leader dying must not leave processes alive before restart. */
                signal_group(s, SIGKILL);
                s->pgid = 0;
                if (s->enabled && s->restart && s->attempts < s->limit && !stopping) {
                    s->attempts++;
                    s->retry_at = now_ms() + 250;
                } else {
                    s->enabled = 0;
                    if (s->restart) log_line("WARN", s->name, "restart budget exhausted");
                }
            }
            break;
        }
    }
}

static int group_exists(service_t *s) {
    return s->pgid > 1 && (!kill(-s->pgid, 0) || errno == EPERM);
}

static int any_live(void) {
    for (size_t i = 0; i < count; i++) if (group_exists(&svcs[i])) return 1;
    return 0;
}

static void stop_services(void) {
    for (size_t i = 0; i < count; i++) signal_group(&svcs[i], SIGTERM);
    long long deadline = now_ms() + STOP_GRACE_MS;
    do { reap(1); if (!any_live()) return; pause_ms(25); } while (now_ms() < deadline);
    log_line("WARN", NULL, "shutdown grace expired; terminating remaining groups");
    for (size_t i = 0; i < count; i++) signal_group(&svcs[i], SIGKILL);
    deadline = now_ms() + 500;
    do { reap(1); if (!any_live()) return; pause_ms(25); } while (now_ms() < deadline);
    if (any_live()) log_line("ERROR", NULL, "process groups remain after SIGKILL");
}

int main(int argc, char **argv) {
    if (argc != 2) { fprintf(stderr, "usage: %s services.conf\n", argv[0]); return 2; }
    if (load_config(argv[1])) return 2;
    if (prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0)) { perror("subreaper"); return 1; }
    struct sigaction sa = {0};
    sa.sa_handler = signal_handler;
    sigemptyset(&sa.sa_mask);
    if (sigaction(SIGINT, &sa, NULL) || sigaction(SIGTERM, &sa, NULL)) return 1;
    log_line("INFO", NULL, "Raven userspace supervisor 0.3 starting");
    for (size_t i = 0; i < count && !stopping; i++) {
        if (start_service(&svcs[i])) { stop_services(); return 1; }
    }
    while (!stopping) {
        reap(0);
        for (size_t i = 0; i < count && !stopping; i++) {
            service_t *s = &svcs[i];
            if (s->enabled && !s->pid && s->retry_at && now_ms() >= s->retry_at) {
                s->retry_at = 0;
                if (start_service(s)) {
                    s->enabled = 0;
                    log_line("ERROR", s->name, "restart failed; disabled");
                }
            }
        }
        pause_ms(25);
    }
    log_line("INFO", NULL, "shutdown requested");
    stop_services();
    log_line("INFO", NULL, "shutdown complete");
    return any_live() ? 1 : 0;
}

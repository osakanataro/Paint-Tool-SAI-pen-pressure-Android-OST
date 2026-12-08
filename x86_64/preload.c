/* SAI Pen, x86_64: libsaipen-preload.so, preloaded into Wine (LD_PRELOAD).
 * Two things Android forbids an app's programs that Wine (and the GNU C
 * library under it) do on this processor. On arm64 neither comes up.
 *
 * 1. Making a written-to file mapping executable
 *
 * Wine maps a Windows program's sections from its file, private and
 * writable, writes into them (relocations, imports) and then makes the code
 * executable with mprotect. Android's SELinux policy does not let an app do
 * that to a file mapping it has written to ("execmod"): mprotect fails with
 * EACCES and Wine cannot start any program. (On arm64 Box64 translates the
 * code instead of running it.)
 *
 * So when mprotect is refused that way, the pages become anonymous memory
 * holding the same bytes, which may be made executable ("execmem", which
 * apps have for their JIT compilers). To the program it is the same thing:
 * its private copy. Only then, and only those pages: a mapping Wine merely
 * reads stays the file's, and so goes on showing what others write to the
 * file. Wine's server shares its tables of windows and message queues with
 * its programs that way; copied at mapping time (as this file once did) they
 * went stale, and no window could be made.
 *
 * 2. The old system calls
 *
 * Android's seccomp filter for apps allows the system calls Android's own C
 * library makes. On x86_64 that leaves out old ones the GNU C library still
 * uses there: access, readlink, rename, mkdir and others (arm64 never had
 * them). The filter answers them with SIGSYS, which ends the program.
 *
 * So SIGSYS is caught here and the call is made in its newer form
 * (access -> faccessat, and so on), its result put where the program
 * expects it. A program's own SIGSYS handler (Wine has one for Windows
 * programs that make system calls themselves) still gets every SIGSYS that
 * is not the filter's.
 *
 * 3. System V shared memory
 *
 * Wine hands the screen's pixels to the X server (the app) in a System V
 * shared memory segment (MIT-SHM). Android has none: an app's programs get
 * shared memory from the app instead. Winlator's server for that
 * (SysVSharedMemoryComponent, at $ANDROID_SYSVSHM_SERVER) gives out
 * segments by number, and the X server in the app knows the same numbers.
 * On arm64 Winlator's own C library asks it; on x86_64 the C library is
 * Termux's, so shmget, shmat, shmdt and shmctl ask it here.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stddef.h>
#include <string.h>
#include <pthread.h>
#include <stdlib.h>
#include <sys/ipc.h>
#include <sys/mman.h>
#include <sys/shm.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>
#include <sys/time.h>
#include <time.h>
#include <ucontext.h>
#include <sys/syscall.h>
#include <sys/types.h>

/* ---- 1. making a written-to file mapping executable ------------------ */

static long raw(long n, long a, long b, long c, long d, long e, long f);

/* What protection the pages a..b have now, from /proc/self/maps: one entry
 * for each stretch with its own. The count, or -1 when it cannot be told
 * (the file cannot be read, a gap in a..b, more stretches than max). */
struct stretch { unsigned long from, to; int prot; };

static int protection_now(unsigned long a, unsigned long b, struct stretch *out, int max) {
    long fd = raw(SYS_openat, AT_FDCWD, (long)"/proc/self/maps", O_RDONLY | O_CLOEXEC, 0, 0, 0);
    if (fd < 0) return -1;
    char buf[4096];
    unsigned long from = 0, to = 0, covered = a;
    int n = 0, field = 0, at = 0, prot = 0, done = 0;
    while (!done) {
        long r = raw(SYS_read, fd, (long)buf, sizeof buf, 0, 0, 0);
        if (r == -EINTR) continue;
        if (r <= 0) break;
        for (long i = 0; i < r && !done; i++) {
            char c = buf[i];
            int hex = c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : -1;
            if (c == '\n') {
                /* the file is in address order */
                if (from >= b) done = 1;
                else if (to > a) {
                    if (from > covered || n == max) { n = -1; done = 1; }
                    else {
                        out[n].from = from > a ? from : a;
                        out[n].to = to < b ? to : b;
                        out[n].prot = prot;
                        covered = out[n].to;
                        n++;
                    }
                }
                from = to = 0; field = at = prot = 0;
            }
            else if (field == 0) { if (hex >= 0) from = from << 4 | (unsigned long)hex; else field = 1; }
            else if (field == 1) { if (hex >= 0) to = to << 4 | (unsigned long)hex; else field = 2; }
            else if (field == 2) {
                if (at == 0 && c == 'r') prot |= PROT_READ;
                if (at == 1 && c == 'w') prot |= PROT_WRITE;
                if (at == 2 && c == 'x') prot |= PROT_EXEC;
                if (++at == 4) field = 3;
            }
        }
    }
    raw(SYS_close, fd, 0, 0, 0, 0, 0);
    return n > 0 && covered >= b ? n : -1;
}

static void protect_as(const struct stretch *was, int n) {
    for (int i = 0; i < n; i++)
        raw(SYS_mprotect, (long)was[i].from, (long)(was[i].to - was[i].from), was[i].prot, 0, 0, 0);
}

/* The pages addr..addr+len become anonymous memory with the same bytes, and
 * get the protection asked for. Wine asks for whole pages of one view that
 * it has mapped itself, with its own lock held; other threads may be reading
 * or running those pages meanwhile. So the copy is made and protected
 * elsewhere and then moved over them in one step (mremap): at no time do they
 * hold anything but their bytes. When it cannot be done the pages are as they
 * were, bytes and protection: Wine is told no and goes on believing what it
 * believed. If what they were cannot be told, nothing is touched. */
static int make_anonymous(void *addr, size_t len, int prot) {
    struct stretch was[64];
    int n = protection_now((unsigned long)addr, (unsigned long)addr + len, was, 64);
    if (n < 0) return -1;
    /* readable for the copy, and no write may be lost between copy and move */
    if (raw(SYS_mprotect, (long)addr, (long)len, PROT_READ, 0, 0, 0) < 0) return -1;
    long copy = raw(SYS_mmap, 0, (long)len, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (copy < 0 && copy > -4096) {
        protect_as(was, n);
        return -1;
    }
    memcpy((void *)copy, addr, len);
    if (raw(SYS_mprotect, copy, (long)len, prot, 0, 0, 0) < 0
        || raw(SYS_mremap, copy, (long)len, (long)len, MREMAP_MAYMOVE | MREMAP_FIXED, (long)addr, 0) != (long)addr) {
        /* a move that fails late has already cleared the place it was to
         * go to (the kernel unmaps the destination first): then the pages
         * are put back from the copy, as they were but for the file behind
         * them. If even that cannot be done the copy is kept: it is all
         * that is left of them. */
        struct stretch still[64];
        if (protection_now((unsigned long)addr, (unsigned long)addr + len, still, 64) < 0) {
            long back = raw(SYS_mmap, (long)addr, (long)len, PROT_READ | PROT_WRITE,
                            MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED, -1, 0);
            if (back != (long)addr) return -1;
            memcpy(addr, (void *)copy, len);
        }
        raw(SYS_munmap, copy, (long)len, 0, 0, 0, 0);
        protect_as(was, n);
        return -1;
    }
    return 0;
}

int mprotect(void *addr, size_t len, int prot) {
    long r = raw(SYS_mprotect, (long)addr, (long)len, prot, 0, 0, 0);
    if (r == 0) return 0;
    if (r == -EACCES && (prot & PROT_EXEC) && make_anonymous(addr, len, prot) == 0) return 0;
    errno = (int)-r;
    return -1;
}


/* ---- 2. the old system calls ---------------------------------------- */

/* a system call that leaves errno alone: the result is -errno, as the kernel gives it */
static inline long sc6(long n, long a, long b, long c, long d, long e, long f) {
    long ret;
    register long r10 __asm__("r10") = d;
    register long r8 __asm__("r8") = e;
    register long r9 __asm__("r9") = f;
    __asm__ volatile("syscall" : "=a"(ret) : "a"(n), "D"(a), "S"(b), "d"(c), "r"(r10), "r"(r8), "r"(r9)
                     : "rcx", "r11", "memory");
    return ret;
}
#define sc(n, a, b, c, d, e) sc6((n), (long)(a), (long)(b), (long)(c), (long)(d), (long)(e), 0)

static long raw(long n, long a, long b, long c, long d, long e, long f) {
    return sc6(n, a, b, c, d, e, f);
}

#ifndef SYS_SECCOMP
#define SYS_SECCOMP 1
#endif

/* the program's own SIGSYS handler, kept here instead of installed */
static struct sigaction theirs;
static int have_theirs;

/* The old call's number and arguments -> its result. *known = 0 for a call
 * that is not one of these. */
static long old_call(long nr, long a, long b, long c, long d, long e, int *known) {
    *known = 1;
    switch (nr) {
        case SYS_open: return sc(SYS_openat, AT_FDCWD, a, b, c, 0);
        case SYS_creat: return sc(SYS_openat, AT_FDCWD, a, O_CREAT | O_WRONLY | O_TRUNC, b, 0);
        case SYS_stat: return sc(SYS_newfstatat, AT_FDCWD, a, b, 0, 0);
        case SYS_lstat: return sc(SYS_newfstatat, AT_FDCWD, a, b, AT_SYMLINK_NOFOLLOW, 0);
        case SYS_access: return sc(SYS_faccessat, AT_FDCWD, a, b, 0, 0);
        case SYS_readlink: return sc(SYS_readlinkat, AT_FDCWD, a, b, c, 0);
        case SYS_rename: return sc(SYS_renameat, AT_FDCWD, a, AT_FDCWD, b, 0);
        case SYS_mkdir: return sc(SYS_mkdirat, AT_FDCWD, a, b, 0, 0);
        case SYS_rmdir: return sc(SYS_unlinkat, AT_FDCWD, a, AT_REMOVEDIR, 0, 0);
        case SYS_unlink: return sc(SYS_unlinkat, AT_FDCWD, a, 0, 0, 0);
        case SYS_link: return sc(SYS_linkat, AT_FDCWD, a, AT_FDCWD, b, 0);
        case SYS_symlink: return sc(SYS_symlinkat, a, AT_FDCWD, b, 0, 0);
        case SYS_chmod: return sc(SYS_fchmodat, AT_FDCWD, a, b, 0, 0);
        case SYS_chown: return sc(SYS_fchownat, AT_FDCWD, a, b, c, 0);
        case SYS_lchown: return sc(SYS_fchownat, AT_FDCWD, a, b, c, AT_SYMLINK_NOFOLLOW);
        case SYS_mknod: return sc(SYS_mknodat, AT_FDCWD, a, b, c, 0);
        case SYS_pipe: return sc(SYS_pipe2, a, 0, 0, 0, 0);
        case SYS_dup2:
            if ((int)a == (int)b) {
                long r = sc(SYS_fcntl, (int)a, F_GETFD, 0, 0, 0);
                return r < 0 ? r : (int)b;
            }
            return sc(SYS_dup3, (int)a, (int)b, 0, 0, 0);
        case SYS_epoll_create: return (int)a > 0 ? sc(SYS_epoll_create1, 0, 0, 0, 0, 0) : -EINVAL;
        case SYS_epoll_wait: return sc6(SYS_epoll_pwait, a, b, c, d, 0, 8);
        case SYS_inotify_init: return sc(SYS_inotify_init1, 0, 0, 0, 0, 0);
        case SYS_eventfd: return sc(SYS_eventfd2, a, 0, 0, 0, 0);
        case SYS_signalfd: return sc(SYS_signalfd4, a, b, c, 0, 0);
        case SYS_getpgrp: return sc(SYS_getpgid, 0, 0, 0, 0, 0);
        case SYS_fork:
        case SYS_vfork: /* as fork: the child runs on in this handler's frame, which a shared stack would not survive */
            return sc(SYS_clone, SIGCHLD, 0, 0, 0, 0);
        case SYS_pause: return sc(SYS_ppoll, 0, 0, 0, 0, 0);
        case SYS_poll: {
            struct timespec ts, *p = NULL;
            int ms = (int)c; /* an int: only the low half of the register is the argument */
            if (ms >= 0) { ts.tv_sec = ms / 1000; ts.tv_nsec = (ms % 1000) * 1000000L; p = &ts; }
            return sc(SYS_ppoll, a, b, p, 0, 8);
        }
        case SYS_select: {
            struct timeval *tv = (struct timeval *)e;
            struct timespec ts, *p = NULL;
            if (tv) { ts.tv_sec = tv->tv_sec; ts.tv_nsec = tv->tv_usec * 1000L; p = &ts; }
            long r = sc6(SYS_pselect6, a, b, c, d, (long)p, 0);
            /* select leaves the time not waited in the caller's timeout; the
             * kernel has put it into ts, as it does for this call itself */
            if (tv) { tv->tv_sec = ts.tv_sec; tv->tv_usec = ts.tv_nsec / 1000L; }
            return r;
        }
        case SYS_time: {
            struct timespec ts;
            long r = sc(SYS_clock_gettime, CLOCK_REALTIME, &ts, 0, 0, 0);
            if (r < 0) return r;
            if (a) *(time_t *)a = ts.tv_sec;
            return ts.tv_sec;
        }
        case SYS_alarm: {
            struct itimerval nv = {{0, 0}, {(unsigned int)a, 0}}, ov;
            long r = sc(SYS_setitimer, ITIMER_REAL, &nv, &ov, 0, 0);
            if (r < 0) return 0;
            return ov.it_value.tv_sec + (ov.it_value.tv_usec >= 500000 || (!ov.it_value.tv_sec && ov.it_value.tv_usec) ? 1 : 0);
        }
        case SYS_utime: {
            const long *t = (const long *)b; /* struct utimbuf {actime, modtime} */
            struct timespec ts[2];
            if (t) { ts[0].tv_sec = t[0]; ts[0].tv_nsec = 0; ts[1].tv_sec = t[1]; ts[1].tv_nsec = 0; }
            return sc(SYS_utimensat, AT_FDCWD, a, b ? ts : NULL, 0, 0);
        }
        case SYS_utimes:
        case SYS_futimesat: {
            long dirfd = nr == SYS_utimes ? AT_FDCWD : a;
            long path = nr == SYS_utimes ? a : b;
            const struct timeval *tv = (const struct timeval *)(nr == SYS_utimes ? b : c);
            struct timespec ts[2];
            if (tv) {
                ts[0].tv_sec = tv[0].tv_sec; ts[0].tv_nsec = tv[0].tv_usec * 1000L;
                ts[1].tv_sec = tv[1].tv_sec; ts[1].tv_nsec = tv[1].tv_usec * 1000L;
            }
            return sc(SYS_utimensat, dirfd, path, tv ? ts : NULL, 0, 0);
        }
    }
    *known = 0;
    return -ENOSYS;
}

static void say(const char *s, long n) {
    char buf[96];
    size_t len = 0;
    while (s[len] && len < 64) { buf[len] = s[len]; len++; }
    char digits[20];
    int k = 0;
    if (n == 0) digits[k++] = '0';
    while (n > 0 && k < 20) { digits[k++] = (char)('0' + n % 10); n /= 10; }
    while (k > 0) buf[len++] = digits[--k];
    buf[len++] = '\n';
    sc(SYS_write, 2, buf, len, 0, 0);
}

static void on_sigsys(int sig, siginfo_t *info, void *context) {
    ucontext_t *uc = context;
    if (info->si_code != SYS_SECCOMP) {
        /* not the filter's: the program's own handler (Wine's, for Windows
         * programs that make system calls themselves) */
        if (have_theirs && (theirs.sa_flags & SA_SIGINFO) && theirs.sa_sigaction) theirs.sa_sigaction(sig, info, context);
        else if (have_theirs && theirs.sa_handler != SIG_DFL && theirs.sa_handler != SIG_IGN) theirs.sa_handler(sig);
        return;
    }
    greg_t *r = uc->uc_mcontext.gregs;
    int known;
    long nr = info->si_syscall;
    long result = old_call(nr, r[REG_RDI], r[REG_RSI], r[REG_RDX], r[REG_R10], r[REG_R8], &known);
    if (!known) say("saipen-preload: system call not allowed by Android and not known here: ", nr);
    r[REG_RAX] = result;
}

static void install(void) {
    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_sigaction = on_sigsys;
    /* SA_ONSTACK: Wine's own handlers run on the signal stack it gives each
     * thread, and its SIGSYS handler is called from ours; without a signal
     * stack the kernel uses the current one, as before */
    sa.sa_flags = SA_SIGINFO | SA_NODEFER | SA_RESTART | SA_ONSTACK;
    sigemptyset(&sa.sa_mask);
    /* the kernel's sigaction itself: ours below would only note it down */
    struct { void *handler; unsigned long flags; void *restorer; unsigned long mask; } ksa;
    extern void saipen_restore_rt(void);
    ksa.handler = (void *)on_sigsys;
    ksa.flags = (unsigned long)sa.sa_flags | 0x04000000UL /* SA_RESTORER */;
    ksa.restorer = (void *)saipen_restore_rt;
    ksa.mask = 0;
    sc(SYS_rt_sigaction, SIGSYS, &ksa, 0, 8, 0);
}

__asm__(".text\n.globl saipen_restore_rt\n.hidden saipen_restore_rt\n.type saipen_restore_rt,@function\n"
        "saipen_restore_rt:\n  mov $15, %rax\n  syscall\n");

__attribute__((constructor)) static void saipen_preload_init(void) {
    install();
}

/* The program installing its own SIGSYS handler: noted, and called from ours. */
int sigaction(int sig, const struct sigaction *act, struct sigaction *old) {
    if (sig == SIGSYS) {
        if (old) {
            if (have_theirs) *old = theirs;
            else memset(old, 0, sizeof(*old));
        }
        if (act) { theirs = *act; have_theirs = 1; }
        return 0;
    }
    extern int __sigaction(int, const struct sigaction *, struct sigaction *);
    return __sigaction(sig, act, old);
}


/* ---- 3. System V shared memory -------------------------------------- */

/* Winlator's requests (com.winlator.sysvshm.RequestCodes): one byte and a
 * 32-bit number, in this processor's byte order */
enum { REQ_SHMGET = 0, REQ_GET_FD = 1, REQ_DELETE = 2 };

#define SEGMENTS 256
static struct { int id; size_t size; } known[SEGMENTS];   /* what shmget here was asked for */
static struct { void *addr; size_t size; int id; } attached[SEGMENTS];
static pthread_mutex_t shm_lock = PTHREAD_MUTEX_INITIALIZER;

static int shm_connect(void) {
    const char *path = getenv("ANDROID_SYSVSHM_SERVER");
    struct sockaddr_un sa;
    if (!path || strlen(path) >= sizeof(sa.sun_path)) { errno = ENOSYS; return -1; }
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0) return -1;
    memset(&sa, 0, sizeof(sa));
    sa.sun_family = AF_UNIX;
    strcpy(sa.sun_path, path);
    if (connect(fd, (struct sockaddr *)&sa, sizeof(sa)) < 0) {
        int e = errno;
        close(fd);
        errno = e;
        return -1;
    }
    return fd;
}

static int shm_send(int fd, unsigned char code, unsigned int value) {
    unsigned char req[5];
    req[0] = code;
    memcpy(req + 1, &value, 4);
    size_t done = 0;
    while (done < sizeof(req)) {
        ssize_t n = send(fd, req + done, sizeof(req) - done, MSG_NOSIGNAL);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) return -1;
        done += (size_t)n;
    }
    return 0;
}

/* the answer: len bytes and, if wanted, the descriptor that came with them */
static int shm_receive(int fd, void *buf, size_t len, int *passed) {
    size_t done = 0;
    if (passed) *passed = -1;
    while (done < len) {
        char control[CMSG_SPACE(sizeof(int))];
        struct iovec iov = {(char *)buf + done, len - done};
        struct msghdr msg;
        memset(&msg, 0, sizeof(msg));
        msg.msg_iov = &iov;
        msg.msg_iovlen = 1;
        msg.msg_control = control;
        msg.msg_controllen = sizeof(control);
        ssize_t n = recvmsg(fd, &msg, MSG_CMSG_CLOEXEC);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) return -1;
        for (struct cmsghdr *c = CMSG_FIRSTHDR(&msg); c; c = CMSG_NXTHDR(&msg, c)) {
            if (c->cmsg_level != SOL_SOCKET || c->cmsg_type != SCM_RIGHTS) continue;
            int got;
            memcpy(&got, CMSG_DATA(c), sizeof(got));
            if (passed && *passed < 0) *passed = got;
            else close(got);
        }
        done += (size_t)n;
    }
    return 0;
}

int shmget(key_t key, size_t size, int flags) {
    (void)key; (void)flags;   /* Wine and Xlib make private segments only */
    if (size == 0 || size > 0xffffffffUL) { errno = EINVAL; return -1; }
    int fd = shm_connect();
    if (fd < 0) return -1;
    int id = -1;
    if (shm_send(fd, REQ_SHMGET, (unsigned int)size) < 0 || shm_receive(fd, &id, 4, NULL) < 0) id = -1;
    close(fd);
    if (id < 0) { errno = ENOMEM; return -1; }
    pthread_mutex_lock(&shm_lock);
    for (int i = 0; i < SEGMENTS; i++) {
        if (known[i].size) continue;
        known[i].id = id;
        known[i].size = size;
        break;
    }
    pthread_mutex_unlock(&shm_lock);
    return id;
}

static size_t shm_size(int id, int fd) {
    size_t size = 0;
    pthread_mutex_lock(&shm_lock);
    for (int i = 0; i < SEGMENTS; i++) if (known[i].size && known[i].id == id) size = known[i].size;
    pthread_mutex_unlock(&shm_lock);
    if (size) return size;
    /* made by another program: ask the region (ASHMEM_GET_SIZE), then the file */
    long n = raw(SYS_ioctl, fd, 0x7704, 0, 0, 0, 0);
    if (n > 0) return (size_t)n;
    struct stat st;
    return fstat(fd, &st) == 0 && st.st_size > 0 ? (size_t)st.st_size : 0;
}

#ifndef MAP_FIXED_NOREPLACE
#define MAP_FIXED_NOREPLACE 0x100000
#endif
#define RESERVED ((void *)-1)   /* a place in attached[] taken before the mapping is made */

void *shmat(int id, const void *addr, int flags) {
    int fixed = 0;
    if (addr) {
        /* as System V: a place given must be a page's start (or is rounded
         * down to one), and takes over what is mapped there only if asked */
        if ((unsigned long)addr & 4095UL) {
            if (!(flags & SHM_RND)) { errno = EINVAL; return (void *)-1; }
            addr = (const void *)((unsigned long)addr & ~4095UL);
        }
        fixed = (flags & SHM_REMAP) ? MAP_FIXED : MAP_FIXED_NOREPLACE;
    }
    /* a place to remember it by first: one that is not remembered could
     * never be detached */
    int slot = -1;
    pthread_mutex_lock(&shm_lock);
    for (int i = 0; i < SEGMENTS && slot < 0; i++) {
        if (attached[i].addr) continue;
        attached[i].addr = RESERVED;
        attached[i].id = -1;
        slot = i;
    }
    pthread_mutex_unlock(&shm_lock);
    if (slot < 0) { errno = ENOMEM; return (void *)-1; }

    int e = EINVAL, fd = -1;
    void *p = MAP_FAILED;
    size_t size = 0;
    int sock = shm_connect();
    if (sock >= 0) {
        unsigned char ok;
        if (shm_send(sock, REQ_GET_FD, (unsigned int)id) < 0 || shm_receive(sock, &ok, 1, &fd) < 0) fd = -1;
        close(sock);
    }
    else e = errno;
    if (fd >= 0) {
        size = shm_size(id, fd);
        if (size) {
            p = mmap((void *)addr, size, (flags & SHM_RDONLY) ? PROT_READ : PROT_READ | PROT_WRITE, MAP_SHARED | fixed, fd, 0);
            if (p == MAP_FAILED) e = errno == EEXIST ? EINVAL : errno;
            else if (addr && p != addr) {
                /* a kernel that does not know MAP_FIXED_NOREPLACE put it elsewhere */
                munmap(p, size);
                p = MAP_FAILED;
            }
        }
        close(fd);
    }
    pthread_mutex_lock(&shm_lock);
    if (p == MAP_FAILED) attached[slot].addr = NULL;
    else {
        if (flags & SHM_REMAP) {
            /* it took the place of what was attached there: those are
             * remembered only as far as they still reach */
            /* in whole pages, as the kernel mapped them */
            char *from = p, *to = from + ((size + 4095UL) & ~4095UL);
            for (int i = 0; i < SEGMENTS; i++) {
                char *a = attached[i].addr;
                if (i == slot || !a || a == RESERVED) continue;
                char *b = a + ((attached[i].size + 4095UL) & ~4095UL);
                if (b <= from || a >= to) continue;
                if (a < from) attached[i].size = (size_t)(from - a);
                else if (b > to) { attached[i].addr = to; attached[i].size = (size_t)(b - to); }
                else attached[i].addr = NULL;
            }
        }
        attached[slot].addr = p;
        attached[slot].size = size;
        attached[slot].id = id;
    }
    pthread_mutex_unlock(&shm_lock);
    if (p == MAP_FAILED) { errno = e; return (void *)-1; }
    return p;
}

int shmdt(const void *addr) {
    size_t size = 0;
    pthread_mutex_lock(&shm_lock);
    for (int i = 0; i < SEGMENTS; i++) {
        if (attached[i].addr != addr || !addr || addr == RESERVED) continue;
        size = attached[i].size;
        attached[i].addr = NULL;
        break;
    }
    pthread_mutex_unlock(&shm_lock);
    if (!size) { errno = EINVAL; return -1; }
    return munmap((void *)addr, size);
}

int shmctl(int id, int cmd, struct shmid_ds *buf) {
    if (cmd == IPC_RMID) {
        /* System V keeps a removed segment for those attached to it; so does
         * the app: it closes its descriptor, the mappings stay */
        int sock = shm_connect();
        if (sock < 0) return -1;
        int r = shm_send(sock, REQ_DELETE, (unsigned int)id);
        close(sock);
        pthread_mutex_lock(&shm_lock);
        for (int i = 0; i < SEGMENTS; i++) if (known[i].size && known[i].id == id) known[i].size = 0;
        pthread_mutex_unlock(&shm_lock);
        if (r < 0) { errno = EINVAL; return -1; }
        return 0;
    }
    if (cmd == IPC_STAT && buf) {
        memset(buf, 0, sizeof(*buf));
        pthread_mutex_lock(&shm_lock);
        for (int i = 0; i < SEGMENTS; i++) {
            if (known[i].size && known[i].id == id) buf->shm_segsz = known[i].size;
            if (attached[i].addr && attached[i].addr != RESERVED && attached[i].id == id) { buf->shm_nattch++; buf->shm_segsz = attached[i].size; }
        }
        pthread_mutex_unlock(&shm_lock);
        buf->shm_perm.mode = 0600;
        return 0;
    }
    errno = EINVAL;
    return -1;
}

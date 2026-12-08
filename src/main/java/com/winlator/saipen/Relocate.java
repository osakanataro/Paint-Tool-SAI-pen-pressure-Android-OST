package com.winlator.saipen;

import android.system.Os;
import android.util.Log;

import java.io.File;
import java.io.RandomAccessFile;
import java.nio.charset.StandardCharsets;

/**
 * x86_64 only: the Linux files where this Android user has them.
 *
 * The x86_64 rootfs (tools/make_rootfs_x64.py) has its own place written
 * into its programs and libraries: /data/data/sai.penpress/files/rootfs, in
 * the dynamic loader's name in Wine's programs and in the C library's and
 * X libraries' paths. That is where the first Android user's apps are. Any
 * other user's are in /data/user/N/sai.penpress, and may not even look into
 * /data/data: Googlebook OS runs every app as user 10 (found 2026-12-07 on
 * a Surface Pro 7: Wine never started, "Permission denied").
 *
 * So before Wine starts, those paths become this user's. A path written
 * into a program cannot grow, and /data/user/10/... is longer, so two short
 * links stand in: files/r for files/rootfs and files/t for its tmp, and the
 * rest of the length is filled with slashes, which a path may have any
 * number of ("/data////user/10/sai.penpress/files/r").
 *
 * Done once: afterwards Wine's own program no longer holds the old path,
 * which is what is looked at on every start (so a rootfs unpacked again by
 * an update is done again).
 */
public final class Relocate {
    private static final String TAG = "SaiPen";
    private static final String FIRST_USER = "/data/data/sai.penpress/files";

    private Relocate() {}

    /** from -> to, each pair the same length; null if this user's path does not fit. */
    static byte[][] pairs(String filesDir) {
        String[][] p = {
            {FIRST_USER + "//rootfs", filesDir + "/r"},   /* Termux's libraries (make_rootfs_x64.py) */
            {FIRST_USER + "/rootfs", filesDir + "/r"},    /* the loader's name in Wine's programs, Winlator's files */
            {FIRST_USER + "/x.tmp", filesDir + "/t"},     /* Termux's libraries: temporary files, the X socket */
        };
        byte[][] out = new byte[p.length * 2][];
        for (int i = 0; i < p.length; i++) {
            String to = pad(p[i][1], p[i][0].length());
            if (to == null) return null;
            out[i * 2] = p[i][0].getBytes(StandardCharsets.US_ASCII);
            out[i * 2 + 1] = to.getBytes(StandardCharsets.US_ASCII);
        }
        return out;
    }

    /** path made length long with slashes after its first part; null if it is longer already. */
    static String pad(String path, int length) {
        if (path.length() > length || !path.startsWith("/")) return null;
        int second = path.indexOf('/', 1);
        if (second < 0) return null;
        StringBuilder b = new StringBuilder(path.substring(0, second));
        for (int i = path.length(); i < length; i++) b.append('/');
        return b.append(path.substring(second)).toString();
    }

    /** Every from in data becomes its to. Returns how many. */
    static int replace(byte[] data, byte[][] pairs) {
        int count = 0;
        for (int i = 0; i + 1 < pairs.length; i += 2) {
            byte[] from = pairs[i], to = pairs[i + 1];
            int last = data.length - from.length;
            for (int at = 0; at <= last; at++) {
                if (data[at] != from[0]) continue;
                int k = 1;
                while (k < from.length && data[at + k] == from[k]) k++;
                if (k < from.length) continue;
                System.arraycopy(to, 0, data, at, to.length);
                at += to.length - 1;
                count++;
            }
        }
        return count;
    }

    private static boolean holds(File file, byte[] what) {
        try (RandomAccessFile f = new RandomAccessFile(file, "r")) {
            byte[] data = new byte[(int)Math.min(f.length(), 1 << 20)];
            f.readFully(data);
            byte[] copy = data.clone();
            return replace(copy, new byte[][]{what, what}) > 0;
        }
        catch (Exception e) {
            return false;
        }
    }

    private static void link(String target, File link) {
        try {
            try {
                if (target.equals(Os.readlink(link.getPath()))) return;
            }
            catch (Exception notALink) {}
            link.delete();
            Os.symlink(target, link.getPath());
        }
        catch (Exception e) {
            Log.e(TAG, "relocate: link " + link, e);
        }
    }

    /** False when the file could not be read or written: it is then as it was, or half done. */
    private static boolean patch(File f, byte[][] pairs, int[] totals) {
        long length = f.length();
        if (!f.isFile() || length < 16 || length > (256L << 20)) return true;
        boolean writable = f.canWrite();
        try {
            if (!writable) f.setWritable(true, true);
            /* in place: the file keeps its mode (programs stay executable) */
            try (RandomAccessFile raf = new RandomAccessFile(f, "rw")) {
                byte[] data = new byte[(int)length];
                raf.readFully(data);
                int n = replace(data, pairs);
                if (n > 0) {
                    raf.seek(0);
                    raf.write(data);
                    totals[0]++;
                    totals[1] += n;
                }
            }
            return true;
        }
        catch (Exception e) {
            Log.e(TAG, "relocate: " + f, e);
            return false;
        }
        finally {
            if (!writable) f.setWritable(false, true);
        }
    }

    private static boolean walk(File dir, File except, byte[][] pairs, int[] totals) {
        File[] files = dir.listFiles();
        if (files == null) return false;
        boolean all = true;
        for (File f : files) {
            try {
                if (android.system.OsConstants.S_ISLNK(Os.lstat(f.getPath()).st_mode)) continue;
            }
            catch (Exception e) {
                continue;
            }
            if (f.isDirectory()) all &= walk(f, except, pairs, totals);
            else if (!f.equals(except)) all &= patch(f, pairs, totals);
        }
        return all;
    }

    /** Before Wine starts. rootDir: files/rootfs, as the app's context names it. */
    public static void run(File rootDir) {
        if (!Arch.X86_64) return;
        File filesDir = rootDir.getParentFile();
        String files = filesDir.getPath();
        link(rootDir.getPath(), new File(filesDir, "r"));
        link(rootDir.getPath() + "/tmp", new File(filesDir, "t"));
        if (files.equals(FIRST_USER) || files.equals("/data/user/0/sai.penpress/files")) return;

        File wine = new File(rootDir, "opt/wine/bin/wine");
        if (!holds(wine, (FIRST_USER + "/rootfs").getBytes(StandardCharsets.US_ASCII))) return;
        byte[][] pairs = pairs(files);
        if (pairs == null) {
            Log.e(TAG, "relocate: " + files + " is too long for the paths in the rootfs");
            return;
        }
        long t0 = android.os.SystemClock.uptimeMillis();
        /* Wine's own program last: it is the mark that this was done */
        int[] totals = new int[2];
        if (!walk(rootDir, wine, pairs, totals)) {
            /* the mark stays: the next start does the files again (those
             * done hold no old path any more and are left as they are) */
            Log.e(TAG, "relocate: not every file could be changed (see above); tried again at the next start");
            return;
        }
        patch(wine, pairs, totals);
        Log.i(TAG, "relocate: to " + files + ", " + totals[1] + " path(s) in " + totals[0] + " file(s), "
                + (android.os.SystemClock.uptimeMillis() - t0) + " ms");
    }
}

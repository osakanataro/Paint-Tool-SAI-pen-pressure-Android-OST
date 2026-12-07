package com.winlator.saipen;

import android.content.Context;
import android.util.Log;

import com.winlator.core.TarCompressorUtils;

import java.io.BufferedReader;
import java.io.File;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;

/**
 * x86_64 only: Winlator's rootfs made the x86_64 one, right after it is
 * unpacked (RootFSInstaller).
 *
 * The APK holds Winlator's rootfs once, as for arm64: Wine in it is x86_64
 * code on both processors, only the Linux libraries under it (and Box64)
 * are arm64. For x86_64 the APK also holds the difference
 * (tools/make_rootfs_x64.py): REMOVE, the paths to delete (the arm64
 * binaries, the links to them, and what the overlay replaces), and OVERLAY,
 * Termux's glibc x86_64 libraries and Wine's programs with their loader's
 * name set. An APK built for arm64 alone has neither file and never gets
 * here on an x86_64 device.
 *
 * Removing comes first: Winlator's unpacker writes a file through a link
 * that is in its place.
 */
public final class X64Rootfs {
    private static final String TAG = "SaiPen";
    public static final String OVERLAY = "saipen/x86_64/rootfs-overlay.tzst";
    public static final String REMOVE = "saipen/x86_64/rootfs-remove.txt";

    private X64Rootfs() {}

    /** A path of the remove list that may be deleted: inside the rootfs, nothing climbing out. */
    static boolean safe(String path) {
        if (path.isEmpty() || path.startsWith("/")) return false;
        for (String part : path.split("/")) if (part.isEmpty() || part.equals("..") || part.equals(".")) return false;
        return true;
    }

    /** True when there was nothing to do (not x86_64) or all of it was done. */
    public static boolean apply(Context context, File rootDir) {
        if (!Arch.X86_64) return true;
        long t0 = android.os.SystemClock.uptimeMillis();
        int removed = 0;
        try (InputStream in = context.getAssets().open(REMOVE);
             BufferedReader r = new BufferedReader(new InputStreamReader(in, StandardCharsets.UTF_8))) {
            String line;
            while ((line = r.readLine()) != null) {
                if (!safe(line)) continue;
                File f = new File(rootDir, line);
                /* a link itself, never what it points at; folders stay */
                if (java.nio.file.Files.isSymbolicLink(f.toPath()) || f.isFile()) {
                    if (f.delete()) removed++;
                }
            }
        }
        catch (Exception e) {
            Log.e(TAG, "x86_64 rootfs: no remove list in this APK", e);
            return false;
        }
        if (!TarCompressorUtils.extract(TarCompressorUtils.Type.ZSTD, context, OVERLAY, rootDir)) {
            Log.e(TAG, "x86_64 rootfs: the overlay did not unpack");
            return false;
        }
        Log.i(TAG, "x86_64 rootfs: " + removed + " arm64 path(s) removed, overlay unpacked, "
                + (android.os.SystemClock.uptimeMillis() - t0) + " ms");
        return true;
    }
}

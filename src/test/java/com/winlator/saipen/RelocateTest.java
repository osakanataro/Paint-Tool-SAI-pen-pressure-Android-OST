package com.winlator.saipen;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;

import org.junit.Test;

import java.nio.charset.StandardCharsets;

public class RelocateTest {
    private static byte[] b(String s) {
        return s.getBytes(StandardCharsets.ISO_8859_1);
    }

    @Test
    public void padKeepsTheLengthWithSlashes() {
        assertEquals("/data///user/10/sai.penpress/files/r", Relocate.pad("/data/user/10/sai.penpress/files/r", 36));
        assertEquals("/data/user/10/x", Relocate.pad("/data/user/10/x", 15));
        assertNull(Relocate.pad("/data/user/10/sai.penpress/files/r", 20));
    }

    @Test
    public void everyPathOfTheRootfsFitsForUsersUpToThreeDigits() {
        for (String user : new String[]{"10", "11", "999"}) {
            byte[][] pairs = Relocate.pairs("/data/user/" + user + "/sai.penpress/files");
            for (int i = 0; i < pairs.length; i += 2) assertEquals(pairs[i].length, pairs[i + 1].length);
        }
        assertNull(Relocate.pairs("/data/user/9999/sai.penpress/files"));   /* files/t no longer fits */
    }

    @Test
    public void replacesAllThreeKindsAndNothingElse() {
        byte[][] pairs = Relocate.pairs("/data/user/10/sai.penpress/files");
        String in = "\0/data/data/sai.penpress/files//rootfs/usr/lib\0"
                + "/data/data/sai.penpress/files/rootfs/usr/lib/ld-linux-x86-64.so.2\0"
                + "/data/data/sai.penpress/files/x.tmp/.X11-unix\0/data/data/sai.penpress/cache\0";
        String out = "\0/data////user/10/sai.penpress/files/r/usr/lib\0"
                + "/data///user/10/sai.penpress/files/r/usr/lib/ld-linux-x86-64.so.2\0"
                + "/data//user/10/sai.penpress/files/t/.X11-unix\0/data/data/sai.penpress/cache\0";
        byte[] data = b(in);
        assertEquals(3, Relocate.replace(data, pairs));
        assertArrayEquals(b(out), data);
        assertEquals(0, Relocate.replace(data, pairs));
    }
}

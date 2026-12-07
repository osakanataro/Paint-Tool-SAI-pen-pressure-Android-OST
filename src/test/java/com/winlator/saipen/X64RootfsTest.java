package com.winlator.saipen;

import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class X64RootfsTest {
    @Test
    public void onlyPathsInsideTheRootfsAreRemoved() {
        assertTrue(X64Rootfs.safe("usr/lib/libc.so.6"));
        assertTrue(X64Rootfs.safe("usr/local/bin/box64"));
        assertFalse(X64Rootfs.safe(""));
        assertFalse(X64Rootfs.safe("/etc/passwd"));
        assertFalse(X64Rootfs.safe("usr/../../shared_prefs/x.xml"));
        assertFalse(X64Rootfs.safe("../files/id"));
        assertFalse(X64Rootfs.safe("usr//lib"));
        assertFalse(X64Rootfs.safe("./usr/lib"));
    }
}

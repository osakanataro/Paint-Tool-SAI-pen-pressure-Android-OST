package com.winlator.saipen;

/** Which processor this process runs on. On x86_64 SAI's code is the
 * processor's own: Wine starts directly, with no Box64 in between, and the
 * ARM-only parts of Winlator (Vortek, Turnip, MIDI) are left out. */
public final class Arch {
    private Arch() {}

    public static final boolean X86_64 = "x86_64".equals(System.getProperty("os.arch"));
}

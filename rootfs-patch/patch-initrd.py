#!/usr/bin/env python3
"""Patch the autologin hook inside a DawnOS initrd without root.

The initrd is: an uncompressed newc archive (firmware) followed by one
gzip-compressed newc archive (the real initramfs). We only rewrite one
regular file entry in the gzip part and keep every other byte/owner intact.
"""
import gzip
import os
import sys


def scan_cpio(data):
    off = 0
    while off + 110 <= len(data) and data[off:off + 6] in (b"070701", b"070702"):
        hdr = data[off:off + 110]
        fields = [int(hdr[6 + i * 8:6 + (i + 1) * 8], 16) for i in range(13)]
        size, namesize = fields[6], fields[11]
        name = data[off + 110:off + 110 + namesize - 1].decode("utf-8", "replace")
        dataoff = (off + 110 + namesize + 3) & ~3
        end = (dataoff + size + 3) & ~3
        yield off, name, fields, dataoff, end
        off = end
        if name == "TRAILER!!!":
            return
    raise ValueError("not a newc cpio archive at %d" % off)


def main():
    src, hook, dst = sys.argv[1:4]
    blob = open(src, "rb").read()
    # first archive is uncompressed, find its end and the following gzip magic
    first_end = None
    for _off, name, _fields, _doff, end in scan_cpio(blob):
        if name == "TRAILER!!!":
            first_end = end
            break
    gz_off = blob.index(b"\x1f\x8b\x08", first_end)
    raw = gzip.decompress(blob[gz_off:])
    new_hook = open(hook, "rb").read()
    found = False
    out = bytearray()
    consumed = 0
    for off, name, fields, dataoff, end in scan_cpio(raw):
        consumed = end
        if name == "scripts/casper-bottom/16dawnos-autologin":
            newdata = new_hook
            if not newdata.endswith(b"\n"):
                newdata += b"\n"
            hdr = bytearray(raw[off:off + 110])
            hdr[54:62] = ("%08x" % len(newdata)).encode("ascii")
            out += hdr
            ns = fields[11]
            out += raw[off + 110:off + 110 + ns]
            out += b"\x00" * ((4 - (len(out) % 4)) % 4)
            out += newdata
            out += b"\x00" * ((4 - (len(out) % 4)) % 4)
            found = True
        else:
            out += raw[off:end]
        if name == "TRAILER!!!":
            break
    if not found:
        raise SystemExit("hook entry not found in initrd")
    out += raw[consumed:]          # should be empty for this image
    new_gz = gzip.compress(bytes(out), compresslevel=9, mtime=0)
    os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
    with open(dst, "wb") as f:
        f.write(blob[:gz_off])
        f.write(new_gz)
    print("patched initrd:", dst, len(blob), "->", os.path.getsize(dst))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Restore numeric ownership of original r2 paths before packing r3.

Run under fakeroot. Files created by the package installation are actually
owned by uid/gid 1000 on the host and are reported as 0:0 by a fresh fakeroot
session, i.e. root:root in the resulting squashfs. Original non-root entries
come from the r2 archive listing (original-nonroot-owners.tsv).
"""
import os
import sys

root = os.path.abspath(sys.argv[1])
tsv = sys.argv[2]
restored = missing = 0
for line in open(tsv, encoding="utf-8"):
    uid, gid, _kind, rel = line.rstrip("\n").split("\t", 3)
    path = os.path.join(root, rel)
    if not os.path.lexists(path):
        missing += 1
        continue
    os.lchown(path, int(uid), int(gid))
    restored += 1

# New files whose group is not root after package postinst.
extras = [
    ("usr/bin/ssh-agent", 0, 105),
    ("var/log/apt/history.log", 0, 4),
    ("var/log/apt/term.log", 0, 4),
]
for rel, uid, gid in extras:
    path = os.path.join(root, rel)
    if os.path.lexists(path):
        os.lchown(path, uid, gid)
        restored += 1
print(f"ownership restored: {restored}, original paths not present anymore: {missing}")

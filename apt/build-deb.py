#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build DawnOS .deb packages with only the Python standard library.

Works on Windows (for offline packaging) as well as Linux.  The output is a
normal Debian ar archive containing debian-binary, control.tar.gz and
data.tar.gz, accepted by dpkg/apt on Ubuntu 26.04.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import os
import shutil
import sys
import tarfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APT_DIR = Path(__file__).resolve().parent
DEFAULT_OUT = APT_DIR / "dist"

SPECS = {
    "dawnos-island": {
        "upstream": "1.0.0beta1+r5",
        "architecture": "all",
        "section": "utils",
        "priority": "optional",
        "depends": "python3, python3-pyqt6, python3-dbus, python3-psutil, python3-yaml, python3-pil",
        "recommends": "fonts-noto-cjk, network-manager, pulseaudio-utils | pipewire-pulse, rfkill, util-linux",
        "description": "Dawn Island dynamic status capsule for DawnOS",
        "long_description":
            "The DawnOS top status island: CPU, memory and network rates, MPRIS\n"
            " media controls, volume, radios, removable drives and calendar themes.\n"
            " This package owns the Linux port under /opt/dawnos/island and its\n"
            " desktop launcher. Updating it through the DawnOS APT repository\n"
            " replaces the application files in place without reinstalling DawnOS.",
    },
    "dawnos-taskmanager": {
        "upstream": "1.1.0+prism1",
        "architecture": "all",
        "section": "utils",
        "priority": "optional",
        "depends": "python3, python3-pyqt6, python3-psutil",
        "recommends": "fonts-noto-cjk",
        "description": "DawnOS task manager with live system performance overview",
        "long_description":
            "A modern PyQt6 task manager for DawnOS with a Vantage-style overview,\n"
            " a KDE-like process page, dark and light themes, binary and decimal\n"
            " units, live CPU/memory/disk/swap charts, process details and a\n"
            " guarded terminate-task action. Replaces the earlier standalone\n"
            " taskmanager.py with a packaged desktop application.",
    },
}

LAUNCHER_ISLAND = ROOT / "island" / "packaging-dawn-island.launcher"
DESKTOP_ISLAND = ROOT / "island" / "packaging-dawn-island.desktop"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def control_text(spec: dict, version: str, installed_kib: int) -> str:
    lines = [
        f"Package: {spec['package']}",
        f"Version: {version}",
        f"Architecture: {spec['architecture']}",
        "Maintainer: DawnOS Team <dawnos@localhost>",
        f"Installed-Size: {installed_kib}",
        f"Depends: {spec['depends']}",
    ]
    if spec.get("recommends"):
        lines.append(f"Recommends: {spec['recommends']}")
    lines += [
        f"Section: {spec['section']}",
        f"Priority: {spec['priority']}",
        "Homepage: https://dawnos.invalid/",
        f"Description: {spec['description']}",
    ]
    lines += [" " + ln.strip() for ln in spec["long_description"].splitlines() if ln.strip()]
    return "\n".join(lines) + "\n"


def copy_payload_file(src: Path, data: Path, rel: str) -> None:
    dst = data / Path(rel)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)


def write_text(data: Path, rel: str, text: str) -> None:
    dst = data / Path(rel)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(text.replace("\r\n", "\n").encode("utf-8"))


def stage_island(name: str, stage: Path) -> set[str]:
    data = stage / "data"
    src = ROOT / "island"
    dst = data / "opt/dawnos/island"
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", ".git", "packaging-*")
    shutil.copytree(src, dst, ignore=ignore)
    copy_payload_file(LAUNCHER_ISLAND, data, "usr/local/bin/dawn-island")
    copy_payload_file(DESKTOP_ISLAND, data, "usr/share/applications/dawn-island.desktop")
    copy_payload_file(src / "assets/app.png", data,
                      "usr/share/icons/hicolor/256x256/apps/dawn-island.png")
    # Keep the original source requirements next to the runtime for reference.
    executable = {"usr/local/bin/dawn-island", "opt/dawnos/island/dawn_island.py"}
    for py in dst.rglob("*.py"):
        rel = py.relative_to(data).as_posix()
        if py.name == "dawn_island.py" or py.name.startswith("check_") or py.name.startswith("fetch_"):
            executable.add(rel)
    for sh in dst.rglob("*.sh"):
        executable.add(sh.relative_to(data).as_posix())
    return executable


def stage_taskmanager(name: str, stage: Path) -> set[str]:
    data = stage / "data"
    src = ROOT / "taskmanager"
    copy_payload_file(src / "taskmanager.py", data, "opt/dawnos/taskmanager/taskmanager.py")
    copy_payload_file(src / "assets/dawnos-taskmanager.svg", data,
                      "opt/dawnos/taskmanager/assets/dawnos-taskmanager.svg")
    copy_payload_file(src / "assets/dawnos-taskmanager.svg", data,
                      "usr/share/icons/hicolor/scalable/apps/dawnos-taskmanager.svg")
    copy_payload_file(src / "README.md", data,
                      "usr/share/doc/dawnos-taskmanager/README.md")
    wrapper = (
        "#!/bin/sh\n"
        "# DawnOS packaged launcher (system python3 has PyQt6 and psutil).\n"
        "exec /usr/bin/python3 /opt/dawnos/taskmanager/taskmanager.py \"$@\"\n"
    )
    write_text(data, "usr/bin/dawnos-taskmanager", wrapper)
    desktop = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=DawnOS Task Manager\n"
        "Name[zh_CN]=DawnOS 任务管理器\n"
        "GenericName=Task Manager\n"
        "GenericName[zh_CN]=任务管理器\n"
        "Comment=Inspect processes and system resource usage\n"
        "Comment[zh_CN]=查看进程与系统资源占用\n"
        "Exec=/usr/bin/dawnos-taskmanager\n"
        "Icon=dawnos-taskmanager\n"
        "Terminal=false\n"
        "Categories=System;Monitor;Utility;\n"
        "Keywords=task;process;cpu;memory;monitor;任务管理器;进程;\n"
        "StartupWMClass=dawnos-taskmanager\n"
        "StartupNotify=true\n"
    )
    write_text(data, "usr/share/applications/dawnos-taskmanager.desktop", desktop)
    return {"usr/bin/dawnos-taskmanager"}


MAINTAINER_SCRIPTS = {
    "postinst": """#!/bin/sh
set -e
if [ "$1" = "configure" ]; then
    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database -q /usr/share/applications >/dev/null 2>&1 || true
    fi
    if command -v gtk-update-icon-cache >/dev/null 2>&1; then
        gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor >/dev/null 2>&1 || true
    fi
fi
exit 0
""",
}


def add_bytes_tar(tar: tarfile.TarFile, arcname: str, data: bytes, mode: int) -> None:
    info = tarfile.TarInfo(arcname)
    info.size = len(data)
    info.mode = mode
    info.uid = info.gid = 0
    info.uname = info.gname = "root"
    info.mtime = 0
    tar.addfile(info, io.BytesIO(data))


def add_tree_to_tar(tar: tarfile.TarFile, data: Path, executable: set[str]) -> dict[str, bytes]:
    hashes: dict[str, bytes] = {}
    info = tarfile.TarInfo("./")
    info.type = tarfile.DIRTYPE
    info.mode = 0o755
    info.uid = info.gid = 0
    info.uname = info.gname = "root"
    info.mtime = 0
    tar.addfile(info)
    for path in sorted(data.rglob("*"), key=lambda p: p.relative_to(data).as_posix()):
        rel = path.relative_to(data).as_posix()
        if path.is_symlink():
            ti = tarfile.TarInfo("./" + rel)
            ti.type = tarfile.SYMTYPE
            ti.linkname = os.readlink(path)
            ti.mode = 0o777
            ti.uid = ti.gid = 0
            ti.uname = ti.gname = "root"
            ti.mtime = 0
            tar.addfile(ti)
        elif path.is_dir():
            ti = tarfile.TarInfo("./" + rel)
            ti.type = tarfile.DIRTYPE
            ti.mode = 0o755
            ti.uid = ti.gid = 0
            ti.uname = ti.gname = "root"
            ti.mtime = 0
            tar.addfile(ti)
        elif path.is_file():
            body = path.read_bytes()
            ti = tarfile.TarInfo("./" + rel)
            ti.size = len(body)
            ti.mode = 0o755 if rel in executable or rel.endswith(".sh") else 0o644
            ti.uid = ti.gid = 0
            ti.uname = ti.gname = "root"
            ti.mtime = 0
            tar.addfile(ti, io.BytesIO(body))
            hashes[rel] = hashlib.md5(body).digest()
    return hashes


def tar_gz_bytes(data: Path, executable: set[str]) -> tuple[bytes, dict[str, bytes]]:
    tar_buf = io.BytesIO()
    with tarfile.open(fileobj=tar_buf, mode="w", format=tarfile.GNU_FORMAT) as tar:
        hashes = add_tree_to_tar(tar, data, executable)
    gz_buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=gz_buf, mtime=0, compresslevel=9) as gz:
        gz.write(tar_buf.getvalue())
    return gz_buf.getvalue(), hashes


def control_tar_gz(fields: str, md5s: dict[str, bytes]) -> bytes:
    md5_text = "".join(f"{digest.hex()}  {rel}\n" for rel, digest in sorted(md5s.items()))
    members = [("control", fields.encode("utf-8"), 0o644),
               ("md5sums", md5_text.encode("utf-8"), 0o644)]
    for name, body in MAINTAINER_SCRIPTS.items():
        members.append((name, body.replace("\r\n", "\n").encode("utf-8"), 0o755))
    tb = io.BytesIO()
    with tarfile.open(fileobj=tb, mode="w", format=tarfile.GNU_FORMAT) as tar:
        root = tarfile.TarInfo("./")
        root.type = tarfile.DIRTYPE
        root.mode = 0o755
        root.mtime = 0
        tar.addfile(root)
        for name, body, mode in sorted(members):
            add_bytes_tar(tar, "./" + name, body, mode)
    gb = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=gb, mtime=0, compresslevel=9) as gz:
        gz.write(tb.getvalue())
    return gb.getvalue()


def ar_member(name: str, body: bytes, mtime: int) -> bytes:
    header = (
        f"{name:<16}{mtime:<12}{0:<6}{0:<6}{'100644':<8}{len(body):<10}`\n"
    ).encode("ascii")
    assert len(header) == 60
    return header + body + (b"\n" if len(body) % 2 else b"")


def build_ar(members: list[tuple[str, bytes]]) -> bytes:
    now = int(os.environ.get("SOURCE_DATE_EPOCH", str(int(time.time()))))
    out = bytearray(b"!<arch>\n")
    for name, body in members:
        out += ar_member(name, body, now)
    return bytes(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build DawnOS standalone .deb packages")
    ap.add_argument("--package", choices=[*SPECS, "all"], default="all")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--revision", default=os.environ.get("DAWNOS_APT_REVISION", "1"),
                    help="Debian revision appended after '-' (increase to publish an update)")
    ap.add_argument("--island-version", help="Override full Debian version for dawnos-island")
    ap.add_argument("--taskmanager-version", help="Override full Debian version for dawnos-taskmanager")
    args = ap.parse_args(argv)
    names = list(SPECS) if args.package == "all" else [args.package]
    args.out.mkdir(parents=True, exist_ok=True)
    build_root = APT_DIR / "build"
    build_root.mkdir(exist_ok=True)
    result = []
    for name in names:
        spec = dict(SPECS[name])
        spec["package"] = name
        ver = args.island_version if name == "dawnos-island" else args.taskmanager_version
        if not ver:
            ver = f"{spec['upstream']}-{args.revision}"
        stage = build_root / name
        if stage.exists():
            shutil.rmtree(stage)
        data = stage / "data"
        data.mkdir(parents=True)
        executable = stage_island(name, stage) if name == "dawnos-island" else stage_taskmanager(name, stage)
        data_gz, md5s = tar_gz_bytes(data, executable)
        total = sum((data / rel).stat().st_size for rel in md5s)
        installed_kib = (total + 1023) // 1024
        control = control_text(spec, ver, installed_kib)
        control_gz = control_tar_gz(control, md5s)
        ar = build_ar([("debian-binary", b"2.0\n"), ("control.tar.gz", control_gz), ("data.tar.gz", data_gz)])
        deb = args.out / f"{name}_{ver}_{spec['architecture']}.deb"
        deb.write_bytes(ar)
        (stage / "control.txt").write_text(control, encoding="utf-8")
        print(f"{deb}  {len(ar)} bytes  sha256={hashlib.sha256(ar).hexdigest()}")
        result.append(deb)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

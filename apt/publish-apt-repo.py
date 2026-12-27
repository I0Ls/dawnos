#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build/sign a tiny Debian APT repository for DawnOS packages.

Layout produced under --repo:
  pool/main/d/<package>/<package>_<version>_all.deb
  dists/stable/main/binary-amd64/Packages(.gz)
  dists/stable/Release, InRelease, Release.gpg
  dawnos-archive-keyring.gpg / .asc

The repository root can be served statically by nginx or by the OTA portal's
public /apt/ route. No external apt-ftparchive/reprepro is required.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import lzma
import os
import shutil
import subprocess
import sys
import tarfile
import time
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path

APT_DIR = Path(__file__).resolve().parent


def read_ar(path: Path) -> dict[str, bytes]:
    blob = path.read_bytes()
    if not blob.startswith(b"!<arch>\n"):
        raise ValueError(f"{path}: not an ar archive")
    pos = 8
    members: dict[str, bytes] = {}
    while pos + 60 <= len(blob):
        header = blob[pos:pos + 60]
        name = header[:16].decode("ascii", "replace").strip()
        try:
            size = int(header[48:58].decode("ascii").strip())
        except ValueError as exc:
            raise ValueError(f"{path}: invalid ar header at {pos}") from exc
        pos += 60
        body = blob[pos:pos + size]
        pos += size + (size % 2)
        if name.startswith("#1/"):
            n = int(name[3:])
            name, body = body[:n].decode("utf-8"), body[n:]
        members[name.rstrip("/")] = body
    return members


def deb_control(path: Path) -> str:
    members = read_ar(path)
    ctl = members.get("control.tar.gz")
    if ctl is not None:
        tar_bytes = gzip.decompress(ctl)
    elif (name := next((x for x in members if x.startswith("control.tar.")), None)):
        raw = members[name]
        if name.endswith(".xz"):
            tar_bytes = lzma.decompress(raw)
        elif name.endswith(".zst"):
            import zstandard
            tar_bytes = zstandard.ZstdDecompressor().decompress(raw, max_output_size=256 * 1024 * 1024)
        else:
            tar_bytes = raw
    else:
        raise ValueError(f"{path}: no control.tar.* member")
    with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:") as tf:
        member = next((m for m in tf.getmembers() if m.name.lstrip("./") == "control"), None)
        if member is None:
            raise ValueError(f"{path}: no control file")
        return tf.extractfile(member).read().decode("utf-8")


def parse_control(text: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    current: str | None = None
    for line in text.splitlines():
        if line[:1] in (" ", "\t") and current:
            fields[current] += "\n" + line
        elif ":" in line:
            key, value = line.split(":", 1)
            current = key.strip()
            fields[current] = value.strip()
    return fields


def sha(data: bytes, algo: str) -> str:
    h = hashlib.new(algo)
    h.update(data)
    return h.hexdigest()


def gzip_bytes(data: bytes) -> bytes:
    b = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=b, mtime=0, compresslevel=9) as gz:
        gz.write(data)
    return b.getvalue()


def find_gpg(explicit: str | None) -> Path | None:
    if explicit:
        return Path(explicit)
    which = shutil.which("gpg")
    if which:
        return Path(which)
    for cand in (Path(r"C:\Program Files\Git\usr\bin\gpg.exe"), Path("/usr/bin/gpg")):
        if cand.exists():
            return cand
    return None


def run_gpg(gpg: Path, key: str, *args: str, capture: bool = True) -> bytes:
    cmd = [str(gpg), "--batch", "--yes", "--local-user", key, *args]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE if capture else None,
                          stderr=subprocess.PIPE, check=False)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", "replace") if proc.stderr else ""
        raise RuntimeError(f"gpg failed ({proc.returncode}): {' '.join(args)}\n{err}")
    return proc.stdout or b""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build and sign the DawnOS APT repository")
    ap.add_argument("--repo", type=Path, default=APT_DIR / "repo")
    ap.add_argument("--debs", nargs="*", type=Path,
                    help=".deb files to add; default: all apt/dist/*.deb")
    ap.add_argument("--suite", default="stable")
    ap.add_argument("--codename", default="prism")
    ap.add_argument("--arch", default="amd64")
    ap.add_argument("--gpg-key", default=os.environ.get("DAWNOS_APT_GPG_KEY", ""))
    ap.add_argument("--gpg", default=None)
    ap.add_argument("--gnupghome", default=None)
    ap.add_argument("--no-sign", action="store_true", help="test-only unsigned repository")
    args = ap.parse_args(argv)
    repo: Path = args.repo.resolve()
    pool = repo / "pool/main"
    distdir = repo / "dists" / args.suite
    binary = distdir / "main" / f"binary-{args.arch}"
    pool.mkdir(parents=True, exist_ok=True)
    binary.mkdir(parents=True, exist_ok=True)
    debs = args.debs if args.debs else sorted((APT_DIR / "dist").glob("*.deb"))
    for src in debs:
        src = src.resolve()
        if not src.is_file():
            raise SystemExit(f"not found: {src}")
        ctrl = parse_control(deb_control(src))
        pkg = ctrl["Package"]
        if any(ch not in "abcdefghijklmnopqrstuvwxyz0123456789+-." for ch in pkg):
            raise SystemExit(f"bad package name: {pkg}")
        dst = pool / pkg[0] / pkg / src.name
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists() and dst.read_bytes() == src.read_bytes():
            print(f"= {dst.relative_to(repo)} (already present)")
        else:
            shutil.copyfile(src, dst)
            print(f"+ {dst.relative_to(repo)}")
    stanzas: list[str] = []
    for deb in sorted(pool.rglob("*.deb")):
        raw_ctrl = deb_control(deb).rstrip()
        ctrl = parse_control(raw_ctrl)
        if ctrl.get("Architecture") not in ("all", args.arch):
            continue
        body = deb.read_bytes()
        rel = deb.relative_to(repo).as_posix()
        stanza = (raw_ctrl + "\n"
                  f"Filename: {rel}\n"
                  f"Size: {len(body)}\n"
                  f"SHA256: {sha(body, 'sha256')}\n")
        stanzas.append(stanza)
    packages = "\n".join(stanzas).encode("utf-8")
    packages_gz = gzip_bytes(packages)
    (binary / "Packages").write_bytes(packages)
    (binary / "Packages.gz").write_bytes(packages_gz)
    now = int(os.environ.get("SOURCE_DATE_EPOCH", str(int(time.time()))))
    date = format_datetime(datetime.fromtimestamp(now, tz=timezone.utc), usegmt=True)
    relpaths = [f"main/binary-{args.arch}/Packages", f"main/binary-{args.arch}/Packages.gz"]
    checksums = []
    for label, algo in (("MD5Sum", "md5"), ("SHA1", "sha1"), ("SHA256", "sha256"), ("SHA512", "sha512")):
        rows = [f"{sha(data, algo)} {len(data):8d} {rel}"
                for data, rel in ((packages, relpaths[0]), (packages_gz, relpaths[1]))]
        checksums.append(label + ":\n" + "\n".join(" " + r for r in rows))
    release = (
        "Origin: DawnOS\n"
        "Label: DawnOS\n"
        f"Suite: {args.suite}\n"
        f"Codename: {args.codename}\n"
        f"Date: {date}\n"
        f"Architectures: {args.arch}\n"
        "Components: main\n"
        "Description: DawnOS 1.0.0beta (Prism) package repository\n"
        + "\n".join(checksums) + "\n"
    ).encode("utf-8")
    release_path = distdir / "Release"
    release_path.write_bytes(release)
    for old in ("InRelease", "Release.gpg"):
        (distdir / old).unlink(missing_ok=True)
    if args.no_sign:
        print("WARNING: unsigned repository (--no-sign); clients need [trusted=yes]")
        key_info = "unsigned"
    else:
        if not args.gpg_key:
            raise SystemExit("--gpg-key or DAWNOS_APT_GPG_KEY is required unless --no-sign")
        gpg = find_gpg(args.gpg)
        if gpg is None:
            raise SystemExit("gpg not found; pass --gpg or install GnuPG")
        old_home = os.environ.get("GNUPGHOME")
        if args.gnupghome:
            os.environ["GNUPGHOME"] = str(Path(args.gnupghome).resolve())
        try:
            run_gpg(gpg, args.gpg_key, "--armor", "--detach-sign", "--output", str(distdir / "Release.gpg"), str(release_path))
            run_gpg(gpg, args.gpg_key, "--armor", "--clearsign", "--output", str(distdir / "InRelease"), str(release_path))
            (repo / "dawnos-archive-keyring.gpg").write_bytes(run_gpg(gpg, args.gpg_key, "--export", args.gpg_key))
            (repo / "dawnos-archive-keyring.asc").write_bytes(run_gpg(gpg, args.gpg_key, "--armor", "--export", args.gpg_key))
        finally:
            if args.gnupghome:
                if old_home is None:
                    os.environ.pop("GNUPGHOME", None)
                else:
                    os.environ["GNUPGHOME"] = old_home
        key_info = f"signed with {args.gpg_key}"
    print(f"indexed {len(stanzas)} package(s); {key_info}")
    for deb in sorted(pool.rglob("*.deb")):
        ctrl = parse_control(deb_control(deb))
        print(f"  {deb.relative_to(repo)}  {ctrl['Version']}  {deb.stat().st_size} bytes")
    print(f"  {release_path.relative_to(repo)}  ({len(release)} bytes)")
    print(f"  {binary / 'Packages.gz'}  ({len(packages_gz)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

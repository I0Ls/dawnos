#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Independent acceptance checks for the DawnOS APT repository.

This intentionally does not import the builder or publisher. It reads the
resulting files, unpacks every .deb itself, and cross-checks the metadata:

  .deb ar members -> control/data tarballs -> md5sums against payload
  Packages(+.gz)  -> each listed .deb's size/SHA-256 against the pool
  Release         -> MD5/SHA1/SHA256/SHA512 of every index file
  InRelease + Release.gpg -> valid OpenPGP signatures using only the key
                             shipped in the repository (not the private home)
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

APT_DIR = Path(__file__).resolve().parent
EXPECTED_KEY = "23CE94A6B2F562FAD362EEDE526BAF0BE95C1856"
REQUIRED = {
    "dawnos-island": {
        "./opt/dawnos/island/dawn_island.py",
        "./opt/dawnos/island/assets/app.png",
        "./opt/dawnos/island/luguan/__init__.py",
        "./usr/local/bin/dawn-island",
        "./usr/share/applications/dawn-island.desktop",
        "./usr/share/icons/hicolor/256x256/apps/dawn-island.png",
    },
    "dawnos-taskmanager": {
        "./opt/dawnos/taskmanager/taskmanager.py",
        "./opt/dawnos/taskmanager/assets/dawnos-taskmanager.svg",
        "./usr/share/doc/dawnos-taskmanager/README.md",
        "./usr/bin/dawnos-taskmanager",
        "./usr/share/applications/dawnos-taskmanager.desktop",
        "./usr/share/icons/hicolor/scalable/apps/dawnos-taskmanager.svg",
    },
}
EXECUTABLE = {
    "dawnos-island": {"./usr/local/bin/dawn-island", "./opt/dawnos/island/dawn_island.py"},
    "dawnos-taskmanager": {"./usr/bin/dawnos-taskmanager"},
}


def norm(name: str) -> str:
    while name.startswith("./"):
        name = name[2:]
    return name.rstrip("/")


def read_ar_ordered(raw: bytes) -> list[tuple[str, bytes]]:
    if not raw.startswith(b"!<arch>\n"):
        raise AssertionError("missing !<arch> magic")
    pos, out = 8, []
    while pos < len(raw):
        if pos + 60 > len(raw):
            raise AssertionError("truncated ar header")
        header = raw[pos:pos + 60]
        if header[58:60] != b"`\n":
            raise AssertionError(f"bad ar end marker at {pos}")
        name = header[:16].decode("ascii").strip().rstrip("/")
        size = int(header[48:58].decode("ascii").strip())
        pos += 60
        body = raw[pos:pos + size]
        if len(body) != size:
            raise AssertionError(f"{name}: truncated member")
        out.append((name, body))
        pos += size + (size & 1)
    if pos != len(raw):
        raise AssertionError("ar length mismatch")
    return out


def parse_fields(text: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    current = None
    for line in text.splitlines():
        if line[:1] in (" ", "\t") and current is not None:
            fields[current] += "\n" + line
        elif ":" in line:
            key, value = line.split(":", 1)
            current = key.strip()
            fields[current] = value.strip()
    return fields


def verify_deb(path: Path, check_payload: bool = True) -> dict[str, str]:
    raw = path.read_bytes()
    members = read_ar_ordered(raw)
    names = [n for n, _ in members]
    assert names == ["debian-binary", "control.tar.gz", "data.tar.gz"], f"ar order/members {names}"
    assert dict(members)["debian-binary"] == b"2.0\n"

    ctl_tar = tarfile.open(fileobj=io.BytesIO(gzip.decompress(dict(members)["control.tar.gz"])), mode="r:")
    data_tar = tarfile.open(fileobj=io.BytesIO(gzip.decompress(dict(members)["data.tar.gz"])), mode="r:")
    cm = {norm(m.name): m for m in ctl_tar.getmembers() if m.isfile()}
    assert {"control", "md5sums", "postinst"} <= set(cm), f"control files: {sorted(cm)}"
    control = parse_fields(ctl_tar.extractfile(cm["control"]).read().decode("utf-8"))
    pkg = control["Package"]
    assert pkg in REQUIRED, f"unexpected package {pkg}"
    for key in ("Package", "Version", "Architecture", "Maintainer", "Depends", "Description"):
        assert control.get(key), f"{path.name}: control missing {key}"
    assert control["Architecture"] == "all"
    prefix = f"{pkg}_{control['Version']}_"
    assert path.name == prefix + "all.deb", f"filename/control mismatch: {path.name} vs {control['Version']}"
    assert len(control["Description"]) > 10
    assert control["Description"].splitlines()[0].strip(), "missing synopsis"

    files: dict[str, tarfile.TarInfo] = {}
    for m in data_tar.getmembers():
        n = norm(m.name)
        if not n or n == ".":
            continue
        assert not n.startswith(".") and ".." not in n.split("/")
        if m.isfile():
            assert n.startswith(("opt/", "usr/")), f"unexpected payload file {n}"
            files["./" + n] = m
    assert REQUIRED[pkg] <= set(files), f"{pkg}: missing {sorted(REQUIRED[pkg] - set(files))}"
    for n in EXECUTABLE[pkg]:
        assert files[n].mode & 0o111, f"{n} is not executable (mode {oct(files[n].mode)})"

    md5s: dict[str, str] = {}
    for line in ctl_tar.extractfile(cm["md5sums"]).read().decode("utf-8").splitlines():
        digest, rel = line.split(None, 1)
        md5s[norm(rel)] = digest
    actual = {norm(n): hashlib.md5(data_tar.extractfile(m).read()).hexdigest() for n, m in files.items()}
    assert md5s == actual, f"{pkg}: md5sums mismatch ({len(md5s)} listed, {len(actual)} actual)"
    assert len(files) >= (30 if pkg == "dawnos-island" else 5), f"{pkg}: suspiciously few files"

    if check_payload:
        postinst = ctl_tar.extractfile(cm["postinst"]).read().decode("utf-8")
        assert postinst.startswith("#!/bin/sh") or postinst.startswith("#!/bin/bash")
        if pkg == "dawnos-island":
            launcher = data_tar.extractfile(files["./usr/local/bin/dawn-island"]).read().decode("utf-8")
            assert "/usr/bin/python3 /opt/dawnos/island/dawn_island.py" in launcher
            assert 'QT_QPA_PLATFORM="${QT_QPA_PLATFORM:-xcb}"' in launcher
        else:
            wrapper = data_tar.extractfile(files["./usr/bin/dawnos-taskmanager"]).read().decode("utf-8")
            assert "/usr/bin/python3" in wrapper and "/opt/dawnos/taskmanager/taskmanager.py" in wrapper
            desktop = data_tar.extractfile(files["./usr/share/applications/dawnos-taskmanager.desktop"]).read().decode("utf-8")
            assert "Exec=/usr/bin/dawnos-taskmanager" in desktop
    print(f"  OK deb {path.name}: {len(files)} payload files, {len(md5s)} md5sums, control version {control['Version']}")
    return control


def parse_stanzas(blob: bytes) -> list[dict[str, str]]:
    text = blob.decode("utf-8")
    return [parse_fields(block) for block in re.split(r"\n\s*\n", text.strip()) if block.strip()]


def verify_release(repo: Path, suite: str) -> None:
    dist = repo / "dists" / suite
    packages = (dist / "main/binary-amd64/Packages").read_bytes()
    packages_gz = (dist / "main/binary-amd64/Packages.gz").read_bytes()
    assert gzip.decompress(packages_gz) == packages, "Packages.gz does not decompress to Packages"
    stanzas = parse_stanzas(packages)
    assert stanzas, "Packages is empty"
    current = {p.name for p in (APT_DIR / "dist").glob("*.deb")}
    pool_names = {p.name for p in (repo / "pool").rglob("*.deb")}
    assert current <= pool_names, f"current dist packages missing from pool: {sorted(current - pool_names)}"
    retained = pool_names - current
    print(f"  current packages in dist: {len(current)}; retained older versions: {len(retained)}")

    seen_pairs = set()
    package_versions: dict[str, list[str]] = {}
    indexed_names = set()
    for st in stanzas:
        pkg = st["Package"]
        version = st.get("Version", "")
        key = (pkg, version)
        assert key not in seen_pairs, f"duplicate package/version {key}"
        seen_pairs.add(key)
        package_versions.setdefault(pkg, []).append(version)
        for key in ("Package", "Version", "Architecture", "Description", "Filename", "Size", "SHA256"):
            assert st.get(key), f"Packages stanza missing {key}"
        target = (repo / st["Filename"]).resolve()
        target.relative_to(repo.resolve())
        assert target.is_file(), f"missing pool file {st['Filename']}"
        body = target.read_bytes()
        assert int(st["Size"]) == len(body), f"{pkg}: Size mismatch"
        assert st["SHA256"] == hashlib.sha256(body).hexdigest(), f"{pkg}: SHA256 mismatch"
        ctl = verify_deb(target)
        assert ctl["Version"] == st["Version"] and ctl["Package"] == pkg
        assert st["Depends"] == ctl["Depends"]
        indexed_names.add(target.name)
        print(f"  OK Packages -> {st['Filename']} ({len(body)} bytes, {ctl['Version']})")
    assert set(package_versions) == set(REQUIRED), f"indexed packages {sorted(package_versions)}"
    assert indexed_names == pool_names, (
        f"pool files not indexed: {sorted(pool_names - indexed_names)}; "
        f"indexed but missing: {sorted(indexed_names - pool_names)}")
    for pkg, versions in sorted(package_versions.items()):
        print(f"  OK versions {pkg}: {', '.join(sorted(versions))}")

    release = (dist / "Release").read_bytes()
    fields = parse_fields(release.decode("utf-8"))
    for key in ("Origin", "Suite", "Codename", "Date", "Architectures", "Components"):
        assert fields.get(key), f"Release missing {key}"
    assert fields["Suite"] == suite and fields["Codename"] == "prism"
    listed = set()
    for label, algo in (("MD5Sum", "md5"), ("SHA1", "sha1"), ("SHA256", "sha256"), ("SHA512", "sha512")):
        rows = [ln.strip() for ln in fields[label].splitlines() if ln.strip()]
        assert len(rows) == 2, f"{label}: expected Packages and Packages.gz, got {len(rows)}"
        for row in rows:
            digest, size, rel = row.split(None, 2)
            body = (dist / rel).read_bytes()
            assert len(digest) == hashlib.new(algo).digest_size * 2
            assert digest == hashlib.new(algo, body).hexdigest(), f"{label} mismatch for {rel}"
            assert int(size) == len(body), f"{label} size mismatch for {rel}"
            listed.add(rel)
        print(f"  OK Release {label}: {len(rows)} index files")
    assert listed == {"main/binary-amd64/Packages", "main/binary-amd64/Packages.gz"}


def verify_gpg(repo: Path, suite: str, fingerprint: str) -> None:
    dist = repo / "dists" / suite
    keyring = repo / "dawnos-archive-keyring.gpg"
    asc = repo / "dawnos-archive-keyring.asc"
    assert keyring.is_file() and asc.is_file()
    gpg = shutil.which("gpg") or shutil.which("gpg.exe")
    gpgv = shutil.which("gpgv") or shutil.which("gpgv.exe")
    if not gpg:
        for cand in (r"C:\Program Files\Git\usr\bin\gpg.exe", "/usr/bin/gpg"):
            if Path(cand).is_file():
                gpg = cand
                break
    if not gpgv:
        cand = Path(gpg).with_name("gpgv.exe" if os.name == "nt" else "gpgv")
        if cand.is_file():
            gpgv = str(cand)
    assert gpg and gpgv, "gpg/gpgv not found"
    env = dict(os.environ)
    env.pop("GNUPGHOME", None)  # verify with the repo's exported key only

    def gpath(p: Path) -> str:
        # Git-for-Windows gpg is an MSYS binary: it needs /e/... for E:\...
        s = p.resolve().as_posix()
        if os.name == "nt" and re.match(r"^[A-Za-z]:/", s):
            return "/" + s[0].lower() + s[2:]
        return s

    kpath = gpath(keyring)

    # Read the public key fingerprint straight from the shipped keyring.
    # --show-keys reads the exported file directly. (A second temporary
    # keyring import would be possible too, but this avoids trusting the
    # optional keybox daemon state in the caller's GnuPG installation.)
    proc = subprocess.run([gpg, "--batch", "--show-keys", "--with-colons", "--fingerprint", kpath],
                          capture_output=True, env=env)
    assert proc.returncode == 0, f"gpg cannot read repo keyring: {proc.stderr.decode('utf-8', 'replace')}"
    fprs = [ln.split(":")[9] for ln in proc.stdout.decode().splitlines() if ln.startswith("fpr:")]
    assert fprs == [fingerprint], f"unexpected signing key(s) in repo keyring: {fprs}"
    for args in ([gpath(dist / "InRelease")], [gpath(dist / "Release.gpg"), gpath(dist / "Release")]):
        proc = subprocess.run([gpgv, "--keyring", kpath, *args], capture_output=True, env=env)
        out = (proc.stdout + proc.stderr).decode("utf-8", "replace")
        assert proc.returncode == 0, f"BAD signature for {args}:\n{out}"
        assert "Good signature" in out or "GOODSIG" in out, out
        assert fingerprint.replace(" ", "") in out.replace(" ", ""), out
        print(f"  OK gpgv {Path(args[0]).name}: " + " | ".join(
            ln.strip() for ln in out.splitlines() if "signature" in ln.lower())[:230])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", type=Path, default=APT_DIR / "repo")
    ap.add_argument("--suite", default="stable")
    ap.add_argument("--fingerprint", default=EXPECTED_KEY)
    ap.add_argument("--no-gpg", action="store_true", help="skip signature checks")
    args = ap.parse_args(argv)
    repo = args.repo.resolve()
    print(f"Repository: {repo}")
    print("== package payloads ==")
    deb_names = sorted(p.name for p in (APT_DIR / "dist").glob("*.deb"))
    assert len(deb_names) == 2, f"expected exactly 2 dist debs, got {deb_names}"
    for name in deb_names:
        verify_deb(APT_DIR / "dist" / name)
    print("== Packages/Release indexes ==")
    verify_release(repo, args.suite)
    if not args.no_gpg:
        print("== OpenPGP signatures ==")
        verify_gpg(repo, args.suite, args.fingerprint)
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

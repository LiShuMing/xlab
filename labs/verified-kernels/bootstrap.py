#!/usr/bin/env python3
"""Fetch a verified official Rust Debian Bookworm OCI rootfs without a Docker daemon."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import ssl
import stat
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

REGISTRY = "https://public.ecr.aws"
REPOSITORY = "docker/library/rust"
TAG = "1-bookworm"
READY_MARKER = ".vk-lab-ready"
DEFAULT_CA_CANDIDATES = (
    Path("/etc/pki/tls/certs/ca-bundle.crt"),
    Path("/etc/ssl/certs/ca-certificates.crt"),
)
ACCEPT = ", ".join(
    [
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    ]
)


def default_ca_bundle() -> Path:
    """Return the first existing standard host CA bundle path."""
    for candidate in DEFAULT_CA_CANDIDATES:
        if candidate.is_file():
            return candidate
    return DEFAULT_CA_CANDIDATES[0]


class Registry:
    """Minimal OCI distribution v2 client with TLS and SHA-256 verification."""

    def __init__(self, ca: Path, *, use_proxy: bool = True):
        self.context = ssl.create_default_context(cafile=str(ca))
        handlers: list[urllib.request.BaseHandler] = []
        if not use_proxy:
            handlers.append(urllib.request.ProxyHandler({}))
        handlers.append(urllib.request.HTTPSHandler(context=self.context))
        self.opener = urllib.request.build_opener(*handlers)
        self.token: str | None = None

    def open(self, url: str, *, _retried: bool = False):
        headers = {"Accept": ACCEPT, "User-Agent": "xlab-verified-kernels/1"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        try:
            return self.opener.open(urllib.request.Request(url, headers=headers), timeout=60)
        except urllib.error.HTTPError as error:
            if error.code != 401 or _retried:
                raise
            auth_header = error.headers.get("www-authenticate", "")
            fields = dict(re.findall(r'(\w+)="([^"]+)"', auth_header))
            realm = fields.pop("realm")
            token_url = realm + "?" + urllib.parse.urlencode(fields)
            with self.opener.open(token_url, timeout=60) as response:
                token_data = json.load(response)
            self.token = token_data.get("token") or token_data["access_token"]
            return self.open(url, _retried=True)

    def manifest(self, ref: str) -> tuple[dict, str]:
        with self.open(f"{REGISTRY}/v2/{REPOSITORY}/manifests/{ref}") as response:
            content = response.read()
        digest = "sha256:" + hashlib.sha256(content).hexdigest()
        if ref.startswith("sha256:") and digest != ref:
            raise ValueError("OCI manifest digest mismatch")
        return json.loads(content), digest

    def blob(self, digest: str, destination: Path) -> None:
        if destination.exists() and sha256(destination) == digest:
            return
        partial = destination.with_suffix(".partial")
        for attempt in range(3):
            try:
                with (
                    self.open(f"{REGISTRY}/v2/{REPOSITORY}/blobs/{digest}") as response,
                    partial.open("wb") as output,
                ):
                    shutil.copyfileobj(response, output, 1024 * 1024)
                if sha256(partial) != digest:
                    raise ValueError("OCI layer digest mismatch")
                partial.replace(destination)
                return
            except (OSError, urllib.error.URLError):
                if attempt == 2:
                    raise
                time.sleep(2)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return "sha256:" + digest.hexdigest()


def _ensure_owner_writable(path: Path) -> None:
    """Ensure unprivileged extraction can write into directories with restrictive modes."""
    if path.exists() and not path.is_symlink():
        mode = path.stat().st_mode
        if not (mode & stat.S_IWUSR):
            path.chmod(stat.S_IMODE(mode) | stat.S_IWUSR)


def extract_layer(blob: Path, root: Path) -> None:
    """Keep every extracted path and link inside this private rootfs."""
    root = root.resolve()
    with tarfile.open(blob) as archive:
        for member in archive:
            relative = Path(member.name)
            if relative == Path(".") and member.isdir():
                continue
            if relative.is_absolute() or ".." in relative.parts:
                raise ValueError(f"Unsafe layer member: {member.name}")
            target = root / relative
            parent_resolved = target.parent.resolve()
            if not parent_resolved.is_relative_to(root):
                raise ValueError(f"Layer parent escapes rootfs: {member.name}")
            _ensure_owner_writable(parent_resolved)
            if target.name == ".wh..wh..opq":
                for child in target.parent.iterdir():
                    if child.is_dir() and not child.is_symlink():
                        shutil.rmtree(child)
                    else:
                        child.unlink()
                continue
            if target.name.startswith(".wh."):
                removed_name = target.name[4:]
                if removed_name in {"", ".", ".."}:
                    raise ValueError(f"Unsafe whiteout: {member.name}")
                removed = target.with_name(removed_name)
                if removed.is_dir() and not removed.is_symlink():
                    shutil.rmtree(removed)
                else:
                    removed.unlink(missing_ok=True)
                continue
            if member.issym():
                link_target = (
                    root / member.linkname.lstrip("/")
                    if member.linkname.startswith("/")
                    else target.parent / member.linkname
                )
                if not link_target.resolve().is_relative_to(root):
                    raise ValueError(f"Layer symlink escapes rootfs: {member.name}")
                # Relative links have identical semantics after chroot and stay safe on host.
                member.linkname = os.path.relpath(link_target, target.parent)
            elif member.islnk():
                link_rel = Path(member.linkname.lstrip("/"))
                if ".." in link_rel.parts:
                    raise ValueError(f"Layer hardlink escapes rootfs: {member.name}")
                if not (root / link_rel).resolve().is_relative_to(root):
                    raise ValueError(f"Layer hardlink escapes rootfs: {member.name}")
            elif not (member.isfile() or member.isdir()):
                raise ValueError(f"Unsupported layer member: {member.name}")
            if target.is_symlink() or (
                target.exists() and not target.is_dir() and not member.isdir()
            ):
                target.unlink()
            elif target.exists() and target.is_dir() and not member.isdir():
                shutil.rmtree(target)
            archive.extract(member, root, set_attrs=True)
            if member.isdir():
                _ensure_owner_writable(target)


def verify_ready(root: Path, lock_file: Path) -> str:
    """Refuse stale runtime provenance without deleting an existing environment."""
    marker = root / READY_MARKER
    if not marker.is_file() or not lock_file.is_file():
        raise SystemExit("Rootfs or image.lock.json missing; run python3 bootstrap.py first")
    expected = str(json.loads(lock_file.read_text(encoding="utf-8"))["manifest_digest"])
    actual = marker.read_text(encoding="utf-8").strip()
    if actual != expected:
        raise SystemExit(
            "Rootfs image differs from image.lock.json; preserve and inspect it before rebuilding"
        )
    return actual


def write_bazelrc(
    local_dir: Path,
    *,
    cpus: int = 8,
    heap_gb: int = 8,
    idle_secs: int = 1800,
) -> Path:
    """Write isolated Bazel resource guardrails under `.local/bazelrc` and `.local/home/.bazelrc`."""
    local_dir.mkdir(parents=True, exist_ok=True)
    home_dir = local_dir / "home"
    home_dir.mkdir(parents=True, exist_ok=True)
    bazelrc = local_dir / "bazelrc"
    content = "\n".join(
        [
            "# Auto-generated by labs/verified-kernels (bootstrap.py / env.sh).",
            "# Keeps Bazel caches, JVM heap, idle lifetime, and parallelism strictly bounded.",
            "startup --output_user_root=/lab/.local/bazel-cache",
            f"startup --max_idle_secs={idle_secs}",
            f"startup --host_jvm_args=-Xmx{heap_gb}g",
            "common --repository_cache=/lab/.local/bazel-repo-cache",
            f"build --jobs={cpus}",
            f"build --local_resources=cpu={cpus}",
            "",
        ]
    )
    bazelrc.write_text(content, encoding="utf-8")
    (home_dir / ".bazelrc").write_text("import /lab/.local/bazelrc\n", encoding="utf-8")
    return bazelrc


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--ca",
        type=Path,
        default=default_ca_bundle(),
        help="Path to trusted CA bundle file for TLS verification.",
    )
    parser.add_argument(
        "--no-proxy",
        action="store_true",
        help="Ignore HTTP_PROXY/HTTPS_PROXY environment variables when fetching public ECR.",
    )
    parser.add_argument(
        "--bazelisk",
        type=Path,
        default=None,
        help="Optional path to a static bazelisk binary to install into .local/bin/bazel.",
    )
    parser.add_argument(
        "--cpus",
        type=int,
        default=8,
        help="Default CPU budget written into .local/bazelrc (default: 8).",
    )
    args = parser.parse_args(argv)

    project = Path(__file__).resolve().parent
    local = project / ".local"
    root = local / "rootfs"
    lock_file = project / "image.lock.json"
    marker = root / READY_MARKER

    for subdir in (
        "home",
        "tmp",
        "logs",
        "bench",
        "bazel-cache",
        "bazel-repo-cache",
        "cargo-home",
        "bin",
    ):
        (local / subdir).mkdir(parents=True, exist_ok=True)
    write_bazelrc(local, cpus=max(1, args.cpus))

    if args.bazelisk is not None:
        if not args.bazelisk.is_file():
            raise SystemExit(f"Bazelisk binary not found: {args.bazelisk}")
        dest = local / "bin" / "bazel"
        shutil.copyfile(args.bazelisk, dest)
        dest.chmod(0o755)

    if marker.exists():
        verify_ready(root, lock_file)
        print(f"Rootfs ready: {root}", flush=True)
        return
    if root.exists():
        raise SystemExit(f"Incomplete rootfs retained at {root}; inspect it before retrying.")

    registry = Registry(args.ca, use_proxy=not args.no_proxy)
    if lock_file.exists():
        lock = json.loads(lock_file.read_text(encoding="utf-8"))
        manifest, digest = registry.manifest(lock["manifest_digest"])
    else:
        manifest, digest = registry.manifest(TAG)
        if "manifests" in manifest:
            selected = next(
                item
                for item in manifest["manifests"]
                if item.get("platform", {}).get("os") == "linux"
                and item.get("platform", {}).get("architecture") == "amd64"
            )
            manifest, digest = registry.manifest(selected["digest"])
        lock = {
            "registry": REGISTRY,
            "repository": REPOSITORY,
            "tag": TAG,
            "manifest_digest": digest,
            "layers": manifest["layers"],
        }
        lock_file.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8")

    blobs = local / "oci-blobs"
    blobs.mkdir(parents=True, exist_ok=True)
    for layer in manifest["layers"]:
        path = blobs / layer["digest"].split(":")[1]
        print(f"Fetch layer {path.name[:12]} ({layer['size'] / 1024**2:.1f} MiB)", flush=True)
        registry.blob(layer["digest"], path)

    root.mkdir()
    for layer in manifest["layers"]:
        layer_path = blobs / layer["digest"].split(":")[1]
        print(f"Extract layer {layer_path.name[:12]}", flush=True)
        extract_layer(layer_path, root)

    for directory in ("lab", "proc", "dev", "tmp"):
        (root / directory).mkdir(exist_ok=True)
    if Path("/etc/resolv.conf").is_file():
        shutil.copyfile("/etc/resolv.conf", root / "etc/resolv.conf")
    ca_dest = root / "etc/ssl/certs/ca-certificates.crt"
    if not ca_dest.is_file():
        ca_dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(args.ca, ca_dest)

    marker.write_text(digest + "\n", encoding="utf-8")
    print(f"Rootfs ready: {root}", flush=True)


if __name__ == "__main__":
    main()

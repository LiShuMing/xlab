#!/usr/bin/env python3
"""Host, OCI rootfs, Rattle binary, and Docker fallback readiness checker for `labs/verified-kernels`."""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

LAB_ROOT = Path(__file__).resolve().parents[1]
SOURCE_REF_PATH = LAB_ROOT / "source-reference.json"
IMAGE_LOCK_PATH = LAB_ROOT / "image.lock.json"
READY_MARKER = ".vk-lab-ready"

MIN_RAM_RUN_GIB = 16.0
MIN_RAM_BOOTSTRAP_GIB = 32.0
MIN_DISK_BASIC_GIB = 10.0
MIN_DISK_FULL_GIB = 100.0
MIN_HOST_GLIBC = (2, 28)
MIN_HOST_BASH = (4, 4)
MIN_HOST_COREUTILS = (8, 31)


@dataclass(frozen=True)
class HostSnapshot:
    arch: str
    system: str
    cores: int
    ram_total_gib: float
    ram_avail_gib: float
    disk_avail_gib: float
    has_avx2: bool
    has_avx512: bool
    glibc_version: tuple[int, int] | None
    bash_version: tuple[int, int] | None
    coreutils_version: tuple[int, int] | None
    unshare_available: bool
    taskset_available: bool
    chroot_available: bool
    rootfs_ready: bool
    rootfs_digest: str | None
    pinned_image_digest: str
    bazelrc_present: bool
    bazel_in_local_bin: bool
    docker_available: bool
    docker_version: str | None
    image_present: bool
    rattle_cloned: bool
    rattle_head: str | None
    pinned_commit: str
    rattle_binary_available: bool = False
    runtime_dir_kind: str = "lab-local"


@dataclass(frozen=True)
class DoctorReport:
    ready_for_oci_rootfs: bool
    ready_for_docker: bool
    ready_for_container: bool
    native_host_compatible: bool
    container_required_reasons: list[str]
    blockers: list[str]
    warnings: list[str]
    snapshot: HostSnapshot


def resolve_runtime_dir(lab_root: Path = LAB_ROOT) -> tuple[Path, str]:
    """Locate runtime dir: explicit RATTLE_HOME > lab `.local` > `~/xwork/rattle` > `.local`."""
    env_home = os.environ.get("RATTLE_HOME", "").strip()
    if env_home:
        candidate = Path(env_home).expanduser()
        if candidate.is_dir():
            return candidate, "env:RATTLE_HOME"

    local_dir = lab_root / ".local"
    if (local_dir / "rootfs" / READY_MARKER).is_file() or (local_dir / "rattle" / ".git").exists():
        return local_dir, "lab-local"

    xwork_rattle = Path.home() / "xwork" / "rattle"
    if (xwork_rattle / "rootfs" / READY_MARKER).is_file() or (
        xwork_rattle / "src" / ".git"
    ).exists():
        return xwork_rattle, "external:~/xwork/rattle"

    return local_dir, "lab-local"


def resolve_rattle_repo(runtime_dir: Path) -> Path:
    """Return the upstream Rattle git checkout under `runtime_dir`."""
    for rel in ("src", "rattle"):
        candidate = runtime_dir / rel
        if (candidate / ".git").exists():
            return candidate
    return runtime_dir / "rattle"


def resolve_rattle_binary(lab_root: Path = LAB_ROOT) -> Path | None:
    """Return an executable `rattle` compiler from PATH or runtime directories."""
    on_path = shutil.which("rattle")
    if on_path:
        return Path(on_path)
    runtime_dir, _ = resolve_runtime_dir(lab_root)
    repo = resolve_rattle_repo(runtime_dir)
    for candidate in (runtime_dir / "bin" / "rattle", repo / "rattle" / "build" / "rattle"):
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    return None


def resolve_rattle_stdlib(lab_root: Path = LAB_ROOT) -> Path | None:
    """Return the Rattle standard library root (`.../rattle/library`)."""
    env_stdlib = os.environ.get("RATTLE_STDLIB", "").strip()
    if env_stdlib:
        candidate = Path(env_stdlib).expanduser()
        if (candidate / "core" / "src" / "lib.rt").is_file():
            return candidate
    runtime_dir, _ = resolve_runtime_dir(lab_root)
    repo = resolve_rattle_repo(runtime_dir)
    candidate = repo / "rattle" / "library"
    if (candidate / "core" / "src" / "lib.rt").is_file():
        return candidate
    return None


def parse_major_minor(text: str, pattern: str) -> tuple[int, int] | None:
    match = re.search(pattern, text)
    if not match:
        return None
    return int(match.group(1)), int(match.group(2))


def _run_cmd(args: list[str], timeout: int = 8) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return 127, ""
    out = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
    return proc.returncode, out.strip()


def load_source_reference(path: Path = SOURCE_REF_PATH) -> dict:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def load_image_lock(path: Path = IMAGE_LOCK_PATH) -> dict:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _read_proc_meminfo() -> tuple[float, float]:
    meminfo = Path("/proc/meminfo")
    if not meminfo.is_file():
        return 0.0, 0.0
    total_kib = 0
    avail_kib = 0
    for line in meminfo.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("MemTotal:"):
            total_kib = int(line.split()[1])
        elif line.startswith("MemAvailable:"):
            avail_kib = int(line.split()[1])
    return round(total_kib / (1024 * 1024), 1), round(avail_kib / (1024 * 1024), 1)


def _read_cpu_flags() -> tuple[bool, bool]:
    cpuinfo = Path("/proc/cpuinfo")
    if not cpuinfo.is_file():
        return False, False
    text = cpuinfo.read_text(encoding="utf-8", errors="replace")
    flags_line = ""
    for line in text.splitlines():
        if line.lower().startswith("flags"):
            flags_line = line
            break
    tokens = set(flags_line.split())
    return "avx2" in tokens, "avx512f" in tokens


def collect_host_snapshot(lab_root: Path = LAB_ROOT) -> HostSnapshot:
    ref = load_source_reference(lab_root / "source-reference.json")
    image_tag = str(ref["container"]["image_tag"])
    pinned_commit = str(ref["commit"])

    lock_path = lab_root / "image.lock.json"
    pinned_image_digest = (
        str(load_image_lock(lock_path)["manifest_digest"]) if lock_path.is_file() else ""
    )

    ram_total_gib, ram_avail_gib = _read_proc_meminfo()
    has_avx2, has_avx512 = _read_cpu_flags()

    target_for_disk = lab_root if lab_root.exists() else Path.cwd()
    disk_avail_gib = round(shutil.disk_usage(target_for_disk).free / (1024**3), 1)

    _, ldd_out = _run_cmd(["ldd", "--version"])
    glibc_ver = parse_major_minor(ldd_out, r"(\d+)\.(\d+)")

    _, bash_out = _run_cmd(["bash", "--version"])
    bash_ver = parse_major_minor(bash_out, r"version\s+(\d+)\.(\d+)")

    _, stat_out = _run_cmd(["stat", "--version"])
    coreutils_ver = parse_major_minor(stat_out, r"coreutils\)\s+(\d+)\.(\d+)")

    unshare_rc, _ = _run_cmd(
        ["unshare", "--user", "--map-root-user", "--mount", "--pid", "--fork", "true"]
    )
    unshare_ok = unshare_rc == 0
    taskset_ok = shutil.which("taskset") is not None
    chroot_ok = shutil.which("chroot") is not None or Path("/usr/sbin/chroot").is_file()

    runtime_dir, runtime_kind = resolve_runtime_dir(lab_root)
    marker_path = runtime_dir / "rootfs" / READY_MARKER
    rootfs_digest = (
        marker_path.read_text(encoding="utf-8").strip() if marker_path.is_file() else None
    )
    rootfs_ready = bool(
        rootfs_digest and pinned_image_digest and rootfs_digest == pinned_image_digest
    )
    bazelrc_present = (runtime_dir / "bazelrc").is_file() or (
        lab_root / ".local" / "bazelrc"
    ).is_file()
    bazel_in_local_bin = (runtime_dir / "bin" / "bazel").is_file() or (
        lab_root / ".local" / "bin" / "bazel"
    ).is_file()

    docker_rc, docker_out = _run_cmd(["docker", "info", "--format", "{{.ServerVersion}}"])
    docker_ok = docker_rc == 0 and bool(docker_out.strip())
    docker_ver = docker_out.splitlines()[0].strip() if docker_ok else None

    image_present = False
    if docker_ok:
        img_rc, _ = _run_cmd(["docker", "image", "inspect", image_tag])
        image_present = img_rc == 0

    rattle_dir = resolve_rattle_repo(runtime_dir)
    rattle_cloned = (rattle_dir / ".git").exists()
    rattle_head: str | None = None
    if rattle_cloned:
        head_rc, head_out = _run_cmd(["git", "-C", str(rattle_dir), "rev-parse", "HEAD"])
        if head_rc == 0:
            rattle_head = head_out.splitlines()[0].strip()

    rattle_bin_ok = resolve_rattle_binary(lab_root) is not None

    return HostSnapshot(
        arch=platform.machine(),
        system=platform.system(),
        cores=os.cpu_count() or 1,
        ram_total_gib=ram_total_gib,
        ram_avail_gib=ram_avail_gib,
        disk_avail_gib=disk_avail_gib,
        has_avx2=has_avx2,
        has_avx512=has_avx512,
        glibc_version=glibc_ver,
        bash_version=bash_ver,
        coreutils_version=coreutils_ver,
        unshare_available=unshare_ok,
        taskset_available=taskset_ok,
        chroot_available=chroot_ok,
        rootfs_ready=rootfs_ready,
        rootfs_digest=rootfs_digest,
        pinned_image_digest=pinned_image_digest,
        bazelrc_present=bazelrc_present,
        bazel_in_local_bin=bazel_in_local_bin,
        docker_available=docker_ok,
        docker_version=docker_ver,
        image_present=image_present,
        rattle_cloned=rattle_cloned,
        rattle_head=rattle_head,
        pinned_commit=pinned_commit,
        rattle_binary_available=rattle_bin_ok,
        runtime_dir_kind=runtime_kind,
    )


def evaluate_snapshot(snap: HostSnapshot) -> DoctorReport:
    blockers: list[str] = []
    warnings: list[str] = []
    container_reasons: list[str] = []

    if snap.system != "Linux" or snap.arch != "x86_64":
        blockers.append(
            f"Rattle requires x86_64 Linux (found {snap.system}/{snap.arch}); "
            "offline tests still work."
        )
    if not snap.has_avx2:
        blockers.append("CPU does not advertise AVX2 (required by Rattle toolchain).")
    if not snap.has_avx512:
        warnings.append("CPU lacks AVX-512 (optional; only needed for AVX-512 zlib demo kernels).")

    if snap.ram_total_gib < MIN_RAM_RUN_GIB:
        blockers.append(
            f"RAM {snap.ram_total_gib} GiB < {MIN_RAM_RUN_GIB} GiB minimum to run compiler."
        )
    elif snap.ram_total_gib < MIN_RAM_BOOTSTRAP_GIB:
        warnings.append(
            f"RAM {snap.ram_total_gib} GiB < {MIN_RAM_BOOTSTRAP_GIB} GiB recommended for bootstrap."
        )

    if snap.disk_avail_gib < MIN_DISK_BASIC_GIB:
        blockers.append(f"Free disk {snap.disk_avail_gib} GiB < {MIN_DISK_BASIC_GIB} GiB minimum.")
    elif snap.disk_avail_gib < MIN_DISK_FULL_GIB:
        warnings.append(
            f"Free disk {snap.disk_avail_gib} GiB < {MIN_DISK_FULL_GIB} GiB "
            "recommended for full proof/test suites."
        )

    if snap.glibc_version is not None and snap.glibc_version < MIN_HOST_GLIBC:
        container_reasons.append(
            f"host glibc {snap.glibc_version[0]}.{snap.glibc_version[1]} < "
            f"{MIN_HOST_GLIBC[0]}.{MIN_HOST_GLIBC[1]}"
        )
    if snap.bash_version is not None and snap.bash_version < MIN_HOST_BASH:
        container_reasons.append(
            f"host bash {snap.bash_version[0]}.{snap.bash_version[1]} < "
            f"{MIN_HOST_BASH[0]}.{MIN_HOST_BASH[1]}"
        )
    if snap.coreutils_version is not None and snap.coreutils_version < MIN_HOST_COREUTILS:
        container_reasons.append(
            f"host coreutils {snap.coreutils_version[0]}.{snap.coreutils_version[1]} < "
            f"{MIN_HOST_COREUTILS[0]}.{MIN_HOST_COREUTILS[1]}"
        )

    oci_capable = snap.unshare_available and snap.taskset_available and snap.chroot_available
    native_compatible = not blockers and not container_reasons

    if container_reasons and not oci_capable and not snap.docker_available:
        blockers.append(
            "Host userland is too old for native bootstrap ("
            + ", ".join(container_reasons)
            + ") and neither unshare OCI rootfs nor Docker daemon is available."
        )
    elif not oci_capable:
        warnings.append(
            "Unprivileged unshare/taskset/chroot OCI rootfs unavailable; "
            "falling back to Docker workflow if installed."
        )

    if oci_capable:
        if snap.rootfs_digest and snap.pinned_image_digest and not snap.rootfs_ready:
            warnings.append(
                f"rootfs digest {snap.rootfs_digest[:19]} differs from image.lock.json "
                f"{snap.pinned_image_digest[:19]}; inspect before rebuilding."
            )
        elif not snap.rootfs_ready:
            warnings.append(
                "OCI rootfs not bootstrapped yet; run `python3 labs/verified-kernels/bootstrap.py`."
            )
        if not snap.bazelrc_present:
            warnings.append(
                "bazelrc guardrail not generated yet; run `bootstrap.py` or `./env.sh`."
            )

    if not snap.rattle_cloned:
        warnings.append(
            "Rattle source not cloned; run `make -C labs/verified-kernels clone-rattle`."
        )
    elif snap.rattle_head and snap.rattle_head != snap.pinned_commit:
        warnings.append(
            f"Rattle repo HEAD {snap.rattle_head[:12]} differs from pinned "
            f"{snap.pinned_commit[:12]}."
        )

    ready_for_oci_rootfs = not blockers and oci_capable
    ready_for_docker = not blockers and snap.docker_available
    ready_for_container = ready_for_oci_rootfs or ready_for_docker
    return DoctorReport(
        ready_for_oci_rootfs=ready_for_oci_rootfs,
        ready_for_docker=ready_for_docker,
        ready_for_container=ready_for_container,
        native_host_compatible=native_compatible,
        container_required_reasons=container_reasons,
        blockers=blockers,
        warnings=warnings,
        snapshot=snap,
    )


def format_report(report: DoctorReport) -> str:
    s = report.snapshot
    lines = [
        "=== labs/verified-kernels doctor ===",
        f"Host:       {s.system}/{s.arch}, {s.cores} cores, "
        f"RAM {s.ram_total_gib} GiB (avail {s.ram_avail_gib} GiB), "
        f"Disk avail {s.disk_avail_gib} GiB",
        f"CPU SIMD:   AVX2={'yes' if s.has_avx2 else 'no'}, "
        f"AVX-512={'yes' if s.has_avx512 else 'no'}",
        f"Userland:   glibc={s.glibc_version}, bash={s.bash_version}, "
        f"coreutils={s.coreutils_version}",
        f"Runtime:    source={s.runtime_dir_kind}, rattle_bin={'yes' if s.rattle_binary_available else 'no'}",
        f"OCI Rootfs: unshare={'yes' if s.unshare_available else 'no'}, "
        f"taskset={'yes' if s.taskset_available else 'no'}, "
        f"chroot={'yes' if s.chroot_available else 'no'}, "
        f"ready={'yes' if s.rootfs_ready else 'no'}, "
        f"bazelrc={'yes' if s.bazelrc_present else 'no'}, "
        f"local_bazel={'yes' if s.bazel_in_local_bin else 'no'}",
        f"Docker:     {'ok (' + str(s.docker_version) + ')' if s.docker_available else 'unavailable'}"
        f" (fallback), image_built={'yes' if s.image_present else 'no'}",
        f"Rattle src: cloned={'yes' if s.rattle_cloned else 'no'}, "
        f"head={s.rattle_head[:12] if s.rattle_head else 'none'}, "
        f"pinned={s.pinned_commit[:12]}",
        f"Mode:       {'isolation-required' if report.container_required_reasons else 'native-or-isolated'}",
        f"Ready:      oci_rootfs={'YES' if report.ready_for_oci_rootfs else 'NO'}, "
        f"docker_fallback={'YES' if report.ready_for_docker else 'NO'}",
    ]
    if report.container_required_reasons:
        lines.append("Isolation reasons: " + "; ".join(report.container_required_reasons))
    for item in report.blockers:
        lines.append(f"[BLOCKER] {item}")
    for item in report.warnings:
        lines.append(f"[WARN]    {item}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check labs/verified-kernels readiness.")
    parser.add_argument("--json", action="store_true", help="Emit structured JSON report.")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero if any blocker OR warning (e.g. rootfs/clone missing) is present.",
    )
    args = parser.parse_args(argv)

    report = evaluate_snapshot(collect_host_snapshot())
    if args.json:
        print(json.dumps(asdict(report), indent=2))
    else:
        print(format_report(report))

    if args.strict and (report.blockers or report.warnings):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

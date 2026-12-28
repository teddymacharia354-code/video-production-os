"""Read coordinator limits and headroom without adding a monitoring service."""
import os
from pathlib import Path
import shutil


def snapshot(directory):
    mem = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        name, _, value = line.partition(":")
        if name in {"MemTotal", "MemAvailable", "SwapTotal", "SwapFree"}:
            mem[name] = int(value.split()[0]) * 1024
    disk = shutil.disk_usage(directory)
    inodes = os.statvfs(directory)
    cgroup = {}
    for control in ("memory.current", "memory.max", "memory.swap.current", "memory.swap.max"):
        path = Path("/sys/fs/cgroup") / control
        if path.is_file():
            value = path.read_text().strip()
            cgroup[control] = int(value) if value.isdigit() else value
    reasons = []
    if disk.free < 450 * 1024**2 or inodes.f_favail < 8000:
        reasons.append("workspace disk or inode headroom")
    if mem["MemAvailable"] < 80 * 1024**2 and mem["SwapFree"] < 128 * 1024**2:
        reasons.append("coordinator RAM and swap headroom")
    current, limit = cgroup.get("memory.current"), cgroup.get("memory.max")
    if isinstance(current, int) and isinstance(limit, int) and limit - current < 24 * 1024**2:
        reasons.append("container memory headroom")
    return {"memory_bytes": mem, "disk_free_bytes": disk.free, "inodes_free": inodes.f_favail,
            "cpu_load": os.getloadavg(), "container_memory": cgroup, "dispatch_ready": not reasons, "blocked_by": reasons}

"""Standalone macOS launcher for backup rsync processes."""

import os
import subprocess
import sys
from typing import Optional

DIAGNOSTIC_PREFIX = "agsekit:rsync-limit: "
TARGET = 65536


def kernel_max() -> Optional[int]:
    try:
        output = subprocess.check_output(
            ["/usr/sbin/sysctl", "-n", "kern.maxfilesperproc"],
            stderr=subprocess.DEVNULL,
            timeout=2,
        )
        return int(output)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def adjust_limit(debug: bool, warning: str) -> None:
    import resource

    def log(message: str) -> None:
        print(DIAGNOSTIC_PREFIX + message, file=sys.stderr, flush=True)

    try:
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        maximum = kernel_max()
        if debug:
            soft_text = "unlimited" if soft == resource.RLIM_INFINITY else soft
            hard_text = "unlimited" if hard == resource.RLIM_INFINITY else hard
            log(f"[DEBUG] rsync RLIMIT_NOFILE: soft={soft_text}, hard={hard_text}, kernel_max={maximum}")
        if soft == resource.RLIM_INFINITY or soft >= TARGET:
            return
        target = TARGET
        if hard != resource.RLIM_INFINITY:
            target = min(target, hard)
        if maximum is not None:
            target = min(target, maximum)
        if target <= soft:
            log(warning)
            return
        fallback = min(16384, target // 2)
        if fallback <= soft:
            fallback = (target + soft) // 2
        for candidate in (target, fallback):
            if candidate <= soft:
                break
            try:
                resource.setrlimit(resource.RLIMIT_NOFILE, (candidate, hard))
            except (OSError, ValueError, OverflowError):
                continue
            if debug:
                applied = resource.getrlimit(resource.RLIMIT_NOFILE)[0]
                log(f"[DEBUG] rsync RLIMIT_NOFILE: increased soft limit to {applied}")
            return
    except (OSError, ValueError, OverflowError):
        pass
    log(warning)


def main() -> None:
    debug_flag, warning_text, *command = sys.argv[1:]
    adjust_limit(debug_flag == "1", warning_text)
    os.execvp(command[0], command)


if __name__ == "__main__":
    main()

import os
import platform
import subprocess
import logging
from typing import Optional, Tuple

logger = logging.getLogger("harika.tools.process_verifier")


def _name_of(pid: int) -> Optional[str]:
    """The name of the running process with this PID, or None."""
    import psutil
    try:
        return psutil.Process(pid).name()
    except psutil.NoSuchProcess:
        return None


def verify_os_process(process_name: str, pid: Optional[int] = None, pid_only: bool = False) -> Tuple[bool, Optional[int], Optional[str], Optional[str]]:
    """
    Queries OS process table to verify whether a process is actively running.
    Returns: (verified: bool, pid: Optional[int], process_name: Optional[str], error: Optional[str])
    """
    clean_name = process_name.strip().lower()

    if platform.system().lower() == "windows":
        exec_name = clean_name if clean_name.endswith(".exe") else f"{clean_name}.exe"
        # Read in-process rather than by running tasklist: the installed app's stderr handle can go
        # stale, and Windows then refuses to start any helper program that would inherit it.
        import psutil
        try:
            if pid_only and pid:
                name = _name_of(pid)
                if name:
                    return True, pid, name, None
                return False, None, exec_name, f"Process '{exec_name}' with PID {pid} was not found in active OS task list."
            for proc in psutil.process_iter(["name"]):
                if (proc.info["name"] or "").lower() == exec_name:
                    logger.info(f"[ProcessVerifier] Verified OS process '{proc.info['name']}' running with PID {proc.pid}.")
                    return True, proc.pid, proc.info["name"], None
            name = _name_of(pid) if pid else None
            if name:
                return True, pid, name, None
        except Exception as e:
            logger.warning(f"[ProcessVerifier] Reading the process table failed for '{exec_name}': {e}")
            return False, pid, exec_name, f"OS process table query failed: {str(e)}"

        return False, None, exec_name, f"Process '{exec_name}' was not found in active OS task list."

    else:
        # Linux / Darwin (macOS) fallback
        try:
            out = subprocess.check_output(["pgrep", "-f", clean_name], text=True)
            pids = [int(p.strip()) for p in out.strip().split() if p.strip().isdigit()]
            if pids:
                logger.info(f"[ProcessVerifier] Verified POSIX process '{clean_name}' running with PID {pids[0]}.")
                return True, pids[0], clean_name, None
        except Exception as e:
            logger.warning(f"[ProcessVerifier] pgrep query failed for '{clean_name}': {e}")

        return False, None, clean_name, f"Process '{clean_name}' was not found in active OS process table."


def is_process_running(process_name: str, pid: Optional[int] = None) -> bool:
    verified, _, _, _ = verify_os_process(process_name, pid=pid)
    return verified

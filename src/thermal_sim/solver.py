"""Run the CalculiX (``ccx``) steady-state thermal solver as a subprocess.

This module never invents an executable location: it discovers ``ccx`` from
``PATH`` and the known FreeCAD macOS bundle (the same discovery the environment
probe uses), or accepts an explicit path. It always calls the solver with an
argument list (never a shell string), enforces an explicit timeout, captures the
combined stdout/stderr to a log file next to the deck, preserves the run
directory, and scans the log for the failure signatures that CalculiX can emit
even when the process exits ``0`` (``*ERROR``, non-convergence, singular matrix,
non-positive Jacobian). A run is only reported ``ok`` when the deck actually
finished and none of those signatures appeared.
"""

from __future__ import annotations

import datetime
import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from . import environment

# ccx command names, newest first, plus generic fall-backs.
_CCX_COMMANDS: Sequence[str] = (
    "ccx",
    "ccx_2.23",
    "ccx_2.22",
    "ccx_2.21",
    "ccx_2.20",
    "CalculiX",
    "calculix",
)
_CCX_LIKELY_LOCATIONS: Sequence[Path] = (
    Path("/usr/bin/ccx"),
    Path("/usr/local/bin/ccx"),
    Path("/opt/homebrew/bin/ccx"),
)

# Log signatures that mean the solve failed or is non-physical, even at exit 0.
#
# Note: CalculiX prints the phrase "no convergence" (and later "convergence")
# once *per Newton iteration* -- for the nonlinear contact benchmark the first
# iteration always reports "no convergence" before the second converges -- so
# that phrase is NOT a failure signature. A genuine divergence/abort is instead
# reported via ``*ERROR`` and, decisively, by the absence of the "Job finished"
# marker (handled in :func:`run_ccx`).
_ERROR_PATTERNS: Sequence[re.Pattern] = (
    re.compile(r"\*ERROR", re.IGNORECASE),
    re.compile(r"\bsingular matrix\b", re.IGNORECASE),
    re.compile(r"non-?positive jacobian", re.IGNORECASE),
    re.compile(r"negative jacobian", re.IGNORECASE),
    re.compile(r"\bNaN\b"),
)
_WARNING_PATTERN = re.compile(r"\*WARNING", re.IGNORECASE)
_JOB_FINISHED_PATTERN = re.compile(r"Job finished", re.IGNORECASE)

_DEFAULT_TIMEOUT_S = 1800.0


@dataclass
class SolverResult:
    """Structured outcome of a single ``ccx`` invocation."""

    jobname: str
    executable: str
    command: List[str]
    run_dir: Path
    inp_path: Path
    log_path: Path
    returncode: Optional[int]
    runtime_s: float
    timed_out: bool
    job_finished: bool
    converged: bool
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    dat_path: Optional[Path] = None
    frd_path: Optional[Path] = None
    sta_path: Optional[Path] = None
    cvg_path: Optional[Path] = None

    @property
    def ok(self) -> bool:
        """True only when the solve finished cleanly and produced results."""

        return (
            not self.timed_out
            and self.job_finished
            and self.converged
            and not self.errors
            and self.dat_path is not None
        )


def find_ccx_executable(explicit: Optional[Path] = None) -> Path:
    """Return a usable ``ccx`` executable path or raise ``FileNotFoundError``."""

    if explicit is not None:
        candidate = Path(explicit)
        if not candidate.is_file():
            raise FileNotFoundError(f"ccx executable not found: {candidate}")
        return candidate

    likely = list(_CCX_LIKELY_LOCATIONS) + environment.discover_mac_app_bundle_executables(["ccx"])
    for candidate in environment.discover_family_paths(list(_CCX_COMMANDS), likely):
        if candidate.is_file():
            return candidate

    raise FileNotFoundError(
        "no CalculiX (ccx) executable found on PATH or known bundle locations; "
        "run scripts/check_environment.py to inspect the toolchain"
    )


def scan_log(text: str) -> Dict[str, object]:
    """Scan combined solver output for finish/error/warning signatures."""

    errors: List[str] = []
    warnings: List[str] = []
    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        if _WARNING_PATTERN.search(line):
            warnings.append(line.strip())
            continue
        for pattern in _ERROR_PATTERNS:
            if pattern.search(line):
                errors.append(line.strip())
                break
    return {
        "errors": errors,
        "warnings": warnings,
        "job_finished": bool(_JOB_FINISHED_PATTERN.search(text)),
    }


def _step_completed(sta_path: Optional[Path]) -> bool:
    """True if the ``.sta`` summary shows at least one completed increment."""

    if sta_path is None or not sta_path.is_file():
        return False
    for line in sta_path.read_text(encoding="utf-8", errors="replace").splitlines():
        parts = line.split()
        if len(parts) >= 4 and parts[0].isdigit():
            return True
    return False


def _optional(path: Path) -> Optional[Path]:
    return path if path.is_file() else None


def run_ccx(
    inp_path: Path,
    executable: Optional[Path] = None,
    timeout_s: float = _DEFAULT_TIMEOUT_S,
    num_threads: Optional[int] = None,
    extra_env: Optional[Dict[str, str]] = None,
) -> SolverResult:
    """Run ``ccx`` on ``inp_path`` in its own directory and return a result.

    CalculiX is invoked as ``ccx <jobname>`` (no ``.inp`` extension) with the
    deck's directory as the working directory, so all solver artifacts land next
    to the input deck. The combined stdout/stderr is written to
    ``<jobname>_ccx.log`` for reproducibility.
    """

    inp_path = Path(inp_path).resolve()
    if not inp_path.is_file():
        raise FileNotFoundError(f"input deck not found: {inp_path}")

    run_dir = inp_path.parent
    jobname = inp_path.stem
    exe = find_ccx_executable(executable)
    command = [str(exe), jobname]

    env = dict(os.environ)
    if num_threads is not None:
        env["OMP_NUM_THREADS"] = str(int(num_threads))
    if extra_env:
        env.update(extra_env)

    log_path = run_dir / f"{jobname}_ccx.log"
    started_at = datetime.datetime.now(datetime.timezone.utc)
    start = time.monotonic()
    timed_out = False
    returncode: Optional[int]
    try:
        completed = subprocess.run(
            command,
            cwd=str(run_dir),
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            env=env,
        )
        returncode = completed.returncode
        stdout, stderr = completed.stdout, completed.stderr
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        returncode = None
        stdout = _as_text(exc.stdout)
        stderr = _as_text(exc.stderr)
    runtime_s = time.monotonic() - start

    log_text = _compose_log(command, run_dir, started_at, returncode, runtime_s, timed_out, stdout, stderr)
    log_path.write_text(log_text, encoding="utf-8")

    scan = scan_log(f"{stdout}\n{stderr}")
    errors = list(scan["errors"])  # type: ignore[arg-type]
    warnings = list(scan["warnings"])  # type: ignore[arg-type]
    job_finished = bool(scan["job_finished"])
    if timed_out:
        errors.append(f"solver timed out after {timeout_s:.0f}s")
    elif not job_finished:
        errors.append(
            "solver did not finish (no 'Job finished' marker) -- likely "
            "non-convergence or an aborted step"
        )

    sta_path = _optional(run_dir / f"{jobname}.sta")
    converged = job_finished and _step_completed(sta_path) and not errors

    return SolverResult(
        jobname=jobname,
        executable=str(exe),
        command=command,
        run_dir=run_dir,
        inp_path=inp_path,
        log_path=log_path,
        returncode=returncode,
        runtime_s=runtime_s,
        timed_out=timed_out,
        job_finished=job_finished,
        converged=converged,
        errors=errors,
        warnings=warnings,
        dat_path=_optional(run_dir / f"{jobname}.dat"),
        frd_path=_optional(run_dir / f"{jobname}.frd"),
        sta_path=sta_path,
        cvg_path=_optional(run_dir / f"{jobname}.cvg"),
    )


def _as_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def _compose_log(
    command: Sequence[str],
    run_dir: Path,
    started_at: datetime.datetime,
    returncode: Optional[int],
    runtime_s: float,
    timed_out: bool,
    stdout: str,
    stderr: str,
) -> str:
    header = [
        "# CalculiX solver run",
        f"# command: {' '.join(command)}",
        f"# cwd: {run_dir}",
        f"# started: {started_at.isoformat()}",
        f"# returncode: {returncode}",
        f"# runtime_s: {runtime_s:.3f}",
        f"# timed_out: {timed_out}",
        "",
        "===== STDOUT =====",
        stdout.rstrip("\n"),
        "",
        "===== STDERR =====",
        stderr.rstrip("\n"),
        "",
    ]
    return "\n".join(header)

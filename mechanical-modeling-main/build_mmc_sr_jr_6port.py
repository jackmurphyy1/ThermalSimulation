"""
6-port MMC Sr-to-Jr Adapter — FreeCAD Generator
================================================

Thin wrapper around ``build_mmc_sr_jr_4port.build`` using the same
geometry-preserving BRep slice/repeat workflow, but with six repeated ports.

Source:
    docs/2-port MMC Sr-Jr.FCStd

Output:
    output/MMC_Sr-Jr_6port.FCStd
"""

from __future__ import annotations

import os
from pathlib import Path

from build_mmc_sr_jr_4port import build as _build_multiport


PROJECT_ROOT = Path(__file__).resolve().parent
# Per-part layout (projects/mmc_sr_jr/output/) -- section 19.
import project_paths
DEFAULT_OUTPUT = Path(project_paths.output_path("mmc_sr_jr", "MMC_Sr-Jr_6port.FCStd"))


def build(
    *,
    document_name: str = "MMC_Sr_Jr_6port",
    source_path: str | os.PathLike[str] | None = None,
    output_path: str | os.PathLike[str] | None = DEFAULT_OUTPUT,
    close_doc: bool = False,
):
    """Build the 6-port MMC Sr-to-Jr adapter."""
    kwargs = {
        "document_name": document_name,
        "output_path": output_path,
        "target_port_count": 6,
        "close_doc": close_doc,
    }
    if source_path is not None:
        kwargs["source_path"] = source_path
    return _build_multiport(**kwargs)


if __name__ == "__main__":
    build(output_path=DEFAULT_OUTPUT, close_doc=True)
    print(f"[build_mmc_sr_jr_6port] Wrote: {DEFAULT_OUTPUT}")


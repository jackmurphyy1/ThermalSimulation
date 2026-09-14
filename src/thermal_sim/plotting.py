"""Optional Matplotlib plots for the thermal workflow.

Matplotlib is an optional dependency; importing it is deferred into each
function so the rest of the package works without it. Plots are always written
with the ``Agg`` backend (no display required) into a generated run directory.
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Sequence, Tuple


def _pyplot():
    try:
        import matplotlib
    except ImportError as exc:  # pragma: no cover - exercised only without mpl
        raise RuntimeError(
            "matplotlib is required for plotting; install it into the project venv"
        ) from exc
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    return plt


def plot_mesh_convergence(
    entries: Sequence[Tuple[str, float, float]],
    output_path: Path,
    ylabel: str,
    reference: float = None,
    xlabel: str = "number of nodes",
    title: str = "Mesh convergence",
) -> Path:
    """Plot a quantity vs mesh size. ``entries`` = [(label, n_nodes, value), ...]."""

    plt = _pyplot()
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    xs = [e[1] for e in entries]
    ys = [e[2] for e in entries]
    labels = [e[0] for e in entries]

    fig, ax = plt.subplots(figsize=(6.0, 4.0))
    ax.plot(xs, ys, "o-", color="C0")
    for x, y, label in zip(xs, ys, labels):
        ax.annotate(label, (x, y), textcoords="offset points", xytext=(6, 6), fontsize=8)
    if reference is not None:
        ax.axhline(reference, color="C3", linestyle="--", label=f"analytical = {reference:.4g}")
        ax.legend()
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    ax.set_title(title)
    ax.grid(True, alpha=0.3)
    fig.tight_layout()
    fig.savefig(output_path, dpi=150)
    plt.close(fig)
    return output_path


def plot_power_sweep(
    points: Sequence[Tuple[float, float]],
    output_path: Path,
    *,
    fit_slope_k_per_w: float = None,
    design_power_w: float = None,
    xlabel: str = "block power (W)",
    ylabel: str = "hotspot rise above thermal ground (K)",
    title: str = "Hotspot temperature rise vs power",
) -> Path:
    """Plot temperature rise vs power. ``points`` = [(power_w, delta_t_k), ...].

    When ``fit_slope_k_per_w`` is given, a straight line through the origin with
    that slope (the total thermal resistance, delta_T = R * Q) is overlaid to
    show the expected linear conduction behaviour. ``design_power_w`` marks the
    nominal operating point with a vertical guide line.
    """

    plt = _pyplot()
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    ordered = sorted(points, key=lambda p: p[0])
    xs = [p[0] for p in ordered]
    ys = [p[1] for p in ordered]

    fig, ax = plt.subplots(figsize=(6.0, 4.0))
    if fit_slope_k_per_w is not None:
        x_max = max(xs) if xs else 0.0
        ax.plot(
            [0.0, x_max],
            [0.0, fit_slope_k_per_w * x_max],
            "--",
            color="C3",
            label=f"linear fit: {fit_slope_k_per_w:.4g} K/W",
        )
    ax.plot(xs, ys, "o-", color="C0", label="simulated")
    if design_power_w is not None:
        ax.axvline(design_power_w, color="C2", linestyle=":", label=f"design = {design_power_w:.4g} W")
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    ax.set_title(title)
    ax.grid(True, alpha=0.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(output_path, dpi=150)
    plt.close(fig)
    return output_path


def plot_temperature_field(
    coordinates: dict,
    temperatures: dict,
    output_path: Path,
    slice_axis: str = "y",
    slice_value: float = None,
    slice_tol_mm: float = 1.0,
    units_label: str = "degC",
) -> Path:
    """Render the solved temperature field as a picture.

    Left panel: a 3-D scatter of every node coloured by temperature. Right
    panel: a 2-D slice through ``slice_axis`` (default the y mid-plane) showing
    the through-thickness gradient and the interface jump.
    """

    plt = _pyplot()
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    nodes = [n for n in temperatures if n in coordinates]
    xs = [coordinates[n][0] for n in nodes]
    ys = [coordinates[n][1] for n in nodes]
    zs = [coordinates[n][2] for n in nodes]
    ts = [temperatures[n] for n in nodes]
    tmin, tmax = min(ts), max(ts)

    axis_index = {"x": 0, "y": 1, "z": 2}[slice_axis]
    if slice_value is None:
        vals = [xs, ys, zs][axis_index]
        slice_value = 0.5 * (min(vals) + max(vals))

    fig = plt.figure(figsize=(11.0, 4.6))

    ax3d = fig.add_subplot(1, 2, 1, projection="3d")
    p = ax3d.scatter(xs, ys, zs, c=ts, cmap="inferno", s=6, vmin=tmin, vmax=tmax)
    ax3d.set_xlabel("x (mm)")
    ax3d.set_ylabel("y (mm)")
    ax3d.set_zlabel("z (mm)")
    ax3d.set_title("Temperature field (all nodes)")
    fig.colorbar(p, ax=ax3d, shrink=0.6, label=units_label)

    other = [i for i in (0, 1, 2) if i != axis_index]
    coord_arr = list(zip(xs, ys, zs))
    sx, sy, st = [], [], []
    for c, t in zip(coord_arr, ts):
        if abs(c[axis_index] - slice_value) <= slice_tol_mm:
            sx.append(c[other[0]])
            sy.append(c[other[1]])
            st.append(t)
    ax2d = fig.add_subplot(1, 2, 2)
    labels = ["x (mm)", "y (mm)", "z (mm)"]
    if sx:
        s = ax2d.scatter(sx, sy, c=st, cmap="inferno", s=14, vmin=tmin, vmax=tmax)
        fig.colorbar(s, ax=ax2d, label=units_label)
    ax2d.set_xlabel(labels[other[0]])
    ax2d.set_ylabel(labels[other[1]])
    ax2d.set_aspect("equal", adjustable="box")
    ax2d.set_title(f"Slice at {slice_axis} = {slice_value:.1f} mm")

    fig.suptitle(f"T range {tmin:.2f}-{tmax:.2f} {units_label}")
    fig.tight_layout()
    fig.savefig(output_path, dpi=150)
    plt.close(fig)
    return output_path


def plot_centerline_profile(
    coordinates: dict,
    temperatures: dict,
    output_path: Path,
    axis_x_mm: float,
    axis_y_mm: float,
    radius_mm: float = 3.0,
    interface_z_mm: float = None,
    units_label: str = "degC",
) -> Path:
    """Plot temperature vs height (z) along a vertical line through the part.

    Nodes within ``radius_mm`` of the (x, y) axis are shown as T-vs-z points,
    making the through-thickness conduction slopes and the interface jump
    (a horizontal step) directly visible.
    """

    plt = _pyplot()
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    r2 = radius_mm * radius_mm
    zs, ts = [], []
    for n, t in temperatures.items():
        if n not in coordinates:
            continue
        x, y, z = coordinates[n]
        if (x - axis_x_mm) ** 2 + (y - axis_y_mm) ** 2 <= r2:
            zs.append(z)
            ts.append(t)

    fig, ax = plt.subplots(figsize=(5.2, 5.2))
    ax.scatter(ts, zs, s=12, color="C1", alpha=0.7)
    if interface_z_mm is not None:
        ax.axhline(interface_z_mm, color="C3", linestyle="--", label=f"interface z={interface_z_mm:.0f} mm")
        ax.legend(loc="lower right")
    ax.set_xlabel(f"temperature ({units_label})")
    ax.set_ylabel("z (mm)")
    ax.set_title(f"Centerline profile at x={axis_x_mm:.0f}, y={axis_y_mm:.0f} mm")
    ax.grid(True, alpha=0.3)
    fig.tight_layout()
    fig.savefig(output_path, dpi=150)
    plt.close(fig)
    return output_path

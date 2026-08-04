"""
Generates the two illustrative bar charts embedded in the Word documentation
(sample "Leave Balance by Type" and "Headcount by Department" visuals,
matching the shape of the real HR Analytics dashboard). Data here is
fictional/illustrative - never real employee data.

Follows the dataviz skill's rules for a magnitude-comparison bar chart:
sequential single hue (more-is-darker), thin bars with gaps, recessive
hairline gridlines, direct value labels at the bar tip, no legend (single
series), text in ink tones never the series color.
"""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch
import matplotlib.font_manager as fm
import os

OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_chart_assets")
os.makedirs(OUT_DIR, exist_ok=True)

# Sequential blue ramp (light mode), lightest -> darkest (references/palette.md)
SEQ_RAMP = ["#9ec5f4", "#6da7ec", "#3987e5", "#2a78d6", "#1c5cab", "#104281"]
INK_PRIMARY = "#0b0b0b"
INK_SECONDARY = "#52514e"
INK_MUTED = "#898781"
GRID = "#e1e0d9"
BASELINE = "#c3c2b7"
SURFACE = "#fcfcfb"

plt.rcParams["font.family"] = "sans-serif"
plt.rcParams["font.sans-serif"] = ["Segoe UI", "DejaVu Sans", "Arial"]


def _shade_for(value, vmax):
    """More-is-darker: map a value's relative magnitude onto the sequential ramp."""
    idx = min(len(SEQ_RAMP) - 1, max(0, round((value / vmax) * (len(SEQ_RAMP) - 1))))
    return SEQ_RAMP[int(idx)]


def bar_chart(categories, values, title, subtitle, filename, unit=""):
    fig, ax = plt.subplots(figsize=(7.2, 3.6), dpi=220)
    fig.patch.set_facecolor(SURFACE)
    ax.set_facecolor(SURFACE)

    vmax = max(values)
    x = range(len(categories))
    bar_width = 0.5

    for xi, val in zip(x, values):
        color = _shade_for(val, vmax)
        # Rounded-top bar via FancyBboxPatch (approximates the skill's
        # "4px rounded data-end, square at the baseline" bar spec).
        pad = 0.02
        box = FancyBboxPatch(
            (xi - bar_width / 2, 0), bar_width, val,
            boxstyle=f"round,pad=0,rounding_size=0.05",
            linewidth=0, facecolor=color, mutation_aspect=1.0,
            zorder=3,
        )
        ax.add_patch(box)
        ax.text(
            xi, val + vmax * 0.035, f"{val}{unit}",
            ha="center", va="bottom", fontsize=10.5, color=INK_PRIMARY, fontweight="medium",
            zorder=4,
        )

    ax.set_xlim(-0.6, len(categories) - 0.4)
    ax.set_ylim(0, vmax * 1.22)

    # Recessive horizontal gridlines, hairline, behind the bars.
    ax.yaxis.grid(True, color=GRID, linewidth=1, zorder=0)
    ax.set_axisbelow(True)

    # Baseline only (no left/top/right spine).
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(BASELINE)
    ax.spines["bottom"].set_linewidth(1)

    ax.set_xticks(list(x))
    ax.set_xticklabels(categories, fontsize=10.5, color=INK_SECONDARY)
    ax.set_yticks([])
    ax.tick_params(axis="x", length=0)

    ax.set_title(title, fontsize=13.5, color=INK_PRIMARY, fontweight="bold", loc="left", pad=18)
    ax.text(0, 1.02, subtitle, transform=ax.transAxes, fontsize=9.5, color=INK_MUTED, ha="left")

    fig.tight_layout(rect=[0, 0, 1, 0.94])
    out_path = os.path.join(OUT_DIR, filename)
    fig.savefig(out_path, facecolor=SURFACE, bbox_inches="tight")
    plt.close(fig)
    print("Wrote", out_path)
    return out_path


if __name__ == "__main__":
    bar_chart(
        categories=["Earned\nLeave", "Casual\nLeave", "Sick\nLeave", "Comp-\nOff"],
        values=[12, 8, 6, 3],
        title="Sample: Leave Balance by Type",
        subtitle="Illustrative example data, not a real employee record — mirrors the chat/dashboard leave-balance view.",
        filename="leave_balance_chart.png",
        unit=" days",
    )
    bar_chart(
        categories=["Engineering", "Sales", "Operations", "Finance", "HR"],
        values=[18, 12, 9, 6, 5],
        title="Sample: Headcount by Department",
        subtitle="Illustrative example data — mirrors the admin HR Analytics dashboard's headcount chart.",
        filename="headcount_chart.png",
    )

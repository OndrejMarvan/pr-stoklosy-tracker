"""Turn the collected samples (home <-> P+R Stokłosy) into charts and a Markdown summary.

Outputs (in reports/):
    heatmap_to_pr.png, heatmap_to_home.png   median minutes, weekday x 10-min slot
    profile_to_pr.png, profile_to_home.png   median per weekday + typical band
    routes_to_pr.png, routes_to_home.png     main route variants compared (Mon-Fri)
    classic/*.png                              the same charts in the original
                                               blue + categorical colours
    summary.md                                 best departure times, routes, rain effect

The main charts use the fastest route at each moment (route_rank 0).

Usage: python -m commute.analyze
"""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap

from commute.calendar_pl import day_flags

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("COMMUTE_DATA_DIR", ROOT / "data"))
REPORT_DIR = Path(os.environ.get("COMMUTE_REPORT_DIR", ROOT / "reports"))

WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
WORKDAYS = WEEKDAYS[:5]
DIRECTIONS = {
    "to_pr": {"label": "Morning, home -> P+R Stokłosy", "window": ("05:00", "11:00")},
    "to_home": {"label": "Afternoon/evening, P+R Stokłosy -> home", "window": ("13:00", "21:00")},
}

# Two looks, both rendered on every run:
#   viridis - main charts in reports/ (perceptually uniform, colorblind-friendly;
#             weekday lines sample 0.0-0.85 so none is pale yellow on white)
#   classic - the original look in reports/classic/ (blue heatmap ramp and
#             distinct categorical colours per weekday)
_VIRIDIS = matplotlib.colormaps["viridis"]
THEMES = {
    "viridis": {
        "dir": "",
        "cmap": _VIRIDIS,
        "series": [matplotlib.colors.to_hex(_VIRIDIS(v)) for v in np.linspace(0, 0.85, 5)],
    },
    "classic": {
        "dir": "classic",
        "cmap": LinearSegmentedColormap.from_list(
            "seq_blue",
            ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"],
        ),
        "series": ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac"],
    },
}
INK, INK_2, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"


def load() -> pd.DataFrame:
    files = sorted(DATA_DIR.glob("*.csv"))
    if not files:
        raise SystemExit("No data yet in data/*.csv")
    df = pd.concat((pd.read_csv(f) for f in files), ignore_index=True)
    df["date"] = pd.to_datetime(df["date"]).dt.date
    if "route_rank" not in df:
        df["route_rank"] = 0
    df["route_rank"] = df["route_rank"].fillna(0).astype(int)
    flags = pd.DataFrame.from_dict(day_flags(df["date"]), orient="index")
    df = df.join(flags, on="date")
    # holidays and bridge days behave like weekends, keep them out of weekday stats
    df["is_off_day"] = df["is_holiday"] | df["is_bridge_day"]
    return df


def stats(df: pd.DataFrame) -> pd.DataFrame:
    clean = df[~df["is_off_day"]]
    g = clean.groupby(["direction", "weekday", "slot"])["travel_min"]
    out = g.agg(
        median="median",
        p25=lambda s: s.quantile(0.25),
        p75=lambda s: s.quantile(0.75),
        p90=lambda s: s.quantile(0.90),
        n="count",
    ).reset_index()
    return out


def _style(ax):
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(AXIS)
    ax.tick_params(colors=INK_2, labelsize=9)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def _out_dir(theme: str) -> Path:
    path = REPORT_DIR / THEMES[theme]["dir"]
    path.mkdir(parents=True, exist_ok=True)
    return path


def _slots(window: tuple[str, str]) -> list[str]:
    start = pd.Timestamp(f"2000-01-01 {window[0]}")
    end = pd.Timestamp(f"2000-01-01 {window[1]}")
    return [t.strftime("%H:%M") for t in pd.date_range(start, end, freq="10min")]


def heatmap(st: pd.DataFrame, direction: str, theme: str = "viridis") -> Path:
    cfg = DIRECTIONS[direction]
    slots = _slots(cfg["window"])
    pivot = (
        st[st["direction"] == direction]
        .pivot(index="weekday", columns="slot", values="median")
        .reindex(index=WEEKDAYS, columns=slots)
    )
    fig, ax = plt.subplots(figsize=(12, 3.6), dpi=150)
    cmap = THEMES[theme]["cmap"].copy()
    cmap.set_bad("#f3f3f3")
    im = ax.imshow(pivot.values, aspect="auto", cmap=cmap)
    ax.set_yticks(range(len(WEEKDAYS)), WEEKDAYS)
    ticks = [i for i, s in enumerate(slots) if s.endswith(":00") or s.endswith(":30")]
    ax.set_xticks(ticks, [slots[i] for i in ticks], rotation=0)
    ax.tick_params(colors=INK_2, labelsize=9, length=0)
    for spine in ax.spines.values():
        spine.set_visible(False)
    # white gaps between cells
    ax.set_xticks(np.arange(-0.5, len(slots), 1), minor=True)
    ax.set_yticks(np.arange(-0.5, len(WEEKDAYS), 1), minor=True)
    ax.grid(which="minor", color="#ffffff", linewidth=1.5)
    ax.tick_params(which="minor", length=0)
    cbar = fig.colorbar(im, ax=ax, pad=0.01, fraction=0.03)
    cbar.set_label("median minutes", color=INK_2, fontsize=9)
    cbar.ax.tick_params(colors=INK_2, labelsize=8)
    cbar.outline.set_visible(False)
    ax.set_title(f"{cfg['label']}: median travel time by departure (10-min slots)",
                 loc="left", color=INK, fontsize=11)
    path = _out_dir(theme) / f"heatmap_{direction}.png"
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
    return path


def profile(st: pd.DataFrame, df: pd.DataFrame, direction: str, theme: str = "viridis") -> Path:
    cfg = DIRECTIONS[direction]
    slots = _slots(cfg["window"])
    x = np.arange(len(slots))
    fig, ax = plt.subplots(figsize=(12, 4.5), dpi=150)
    _style(ax)

    # typical band across all workdays (p25-p75)
    wd = df[(df["direction"] == direction) & df["weekday"].isin(WORKDAYS) & ~df["is_off_day"]]
    band = (wd.groupby("slot")["travel_min"].quantile([0.25, 0.75]).unstack()
            .reindex(index=slots, columns=[0.25, 0.75]))  # no workday data yet -> empty band
    ax.fill_between(x, band[0.25], band[0.75], color="#e7e7e7", linewidth=0,
                    label="Mon-Fri middle 50%")

    for color, day in zip(THEMES[theme]["series"], WORKDAYS):
        s = st[(st["direction"] == direction) & (st["weekday"] == day)].set_index("slot")
        y = s["median"].reindex(slots)
        ax.plot(x, y, color=color, linewidth=2, label=day)

    ticks = [i for i, s in enumerate(slots) if s.endswith(":00") or s.endswith(":30")]
    ax.set_xticks(ticks, [slots[i] for i in ticks])
    ax.set_xlim(0, len(slots) - 1)
    ax.set_ylim(bottom=0)
    ax.set_ylabel("minutes (median)", color=INK_2, fontsize=9)
    ax.set_title(f"{cfg['label']}: travel time by departure, per weekday",
                 loc="left", color=INK, fontsize=11, pad=30)
    ax.legend(frameon=False, ncol=6, fontsize=9, loc="lower left",
              bbox_to_anchor=(0, 1.0), labelcolor=INK_2, borderaxespad=0.3)
    path = _out_dir(theme) / f"profile_{direction}.png"
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
    return path


def routes(all_routes: pd.DataFrame, direction: str, theme: str = "viridis",
           top: int = 3, min_samples: int = 30) -> tuple[Path | None, pd.DataFrame]:
    """Median travel time per route variant (Mon-Fri, by departure slot)."""
    cfg = DIRECTIONS[direction]
    slots = _slots(cfg["window"])
    d = all_routes[
        (all_routes["direction"] == direction)
        & all_routes["weekday"].isin(WORKDAYS)
        & ~all_routes["is_off_day"]
        & all_routes["slot"].isin(slots)
        & all_routes["route_label"].fillna("").ne("")
    ]
    counts = d["route_label"].value_counts()
    labels = list(counts[counts >= min_samples].index[:top])
    table = (
        d[d["route_label"].isin(labels)]
        .groupby("route_label")
        .agg(median_min=("travel_min", "median"), p90_min=("travel_min", lambda s: s.quantile(0.9)),
             km=("length_km", "median"), samples=("travel_min", "size"),
             fastest_share=("route_rank", lambda r: (r == 0).mean()))
        .reindex(labels)
    )
    if not labels:
        return None, table

    x = np.arange(len(slots))
    fig, ax = plt.subplots(figsize=(12, 4.5), dpi=150)
    _style(ax)
    for color, label in zip(THEMES[theme]["series"][::2] + THEMES[theme]["series"][1::2], labels):
        y = d[d["route_label"] == label].groupby("slot")["travel_min"].median().reindex(slots)
        ax.plot(x, y, color=color, linewidth=2, label=label)
    ticks = [i for i, s in enumerate(slots) if s.endswith(":00") or s.endswith(":30")]
    ax.set_xticks(ticks, [slots[i] for i in ticks])
    ax.set_xlim(0, len(slots) - 1)
    ax.set_ylim(bottom=0)
    ax.set_ylabel("minutes (median, Mon-Fri)", color=INK_2, fontsize=9)
    ax.set_title(f"{cfg['label']}: route variants by departure", loc="left", color=INK,
                 fontsize=11, pad=30)
    ax.legend(frameon=False, ncol=3, fontsize=9, loc="lower left", bbox_to_anchor=(0, 1.0),
              labelcolor=INK_2, borderaxespad=0.3)
    path = _out_dir(theme) / f"routes_{direction}.png"
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
    return path, table


def rain_effect(main: pd.DataFrame, direction: str) -> dict | None:
    """Median Mon-Fri travel time in the 1-hour peak, dry vs wet vs snow."""
    if "precip_mm" not in main or main["precip_mm"].isna().all():
        return None
    cfg = DIRECTIONS[direction]
    d = main[(main["direction"] == direction) & main["weekday"].isin(WORKDAYS)
             & ~main["is_off_day"] & main["slot"].isin(_slots(cfg["window"]))]
    rolling = d.groupby("slot")["travel_min"].median().rolling(6, center=True).mean().dropna()
    if rolling.empty:  # under an hour of Mon-Fri slots so far
        return None
    peak = rolling.idxmax()
    centre = pd.Timestamp(f"2000-01-01 {peak}")
    window = (centre - pd.Timedelta(minutes=30), centre + pd.Timedelta(minutes=20))
    peak_slots = [t.strftime("%H:%M") for t in pd.date_range(*window, freq="10min")]
    d = d[d["slot"].isin(peak_slots)]
    snow = d["snow_cm"].fillna(0) > 0
    wet = (d["precip_mm"].fillna(0) >= 0.1) & ~snow
    groups = {"dry": d[~wet & ~snow], "rain": d[wet], "snow": d[snow]}
    return {
        "peak": f"{peak_slots[0]}-{peak_slots[-1]}",
        **{k: (g["travel_min"].median(), len(g)) for k, g in groups.items()},
    }


def summary(st: pd.DataFrame, df: pd.DataFrame, route_tables: dict, rain: dict) -> Path:
    main_rows = df[df["route_rank"] == 0]
    lines = ["# P+R Stokłosy commute summary", ""]
    lines.append(
        f"Data: {df['date'].min()} to {df['date'].max()}, "
        f"{len(main_rows)} samples (fastest route), {df['date'].nunique()} days. "
        f"Polish public holidays and bridge days are left out of the stats. Generated {date.today()}."
    )
    lines.append("")
    for direction, cfg in DIRECTIONS.items():
        slots = _slots(cfg["window"])
        lines += [f"## {cfg['label']}", ""]
        lines.append(f"![heatmap](heatmap_{direction}.png)")
        lines.append("")
        lines.append(f"![profile](profile_{direction}.png)")
        lines.append("")
        lines.append(
            f"Original colours: [heatmap](classic/heatmap_{direction}.png), "
            f"[profile](classic/profile_{direction}.png)"
            + (f", [routes](classic/routes_{direction}.png)" if direction in route_tables else "")
        )
        lines.append("")
        lines.append("| Day | Fastest slot | Median | Slowest slot | Median | p90 at slowest | Samples |")
        lines.append("|---|---|---|---|---|---|---|")
        for day in WEEKDAYS:
            s = st[(st["direction"] == direction) & (st["weekday"] == day) & st["slot"].isin(slots)]
            if s.empty:
                continue
            best = s.loc[s["median"].idxmin()]
            worst = s.loc[s["median"].idxmax()]
            lines.append(
                f"| {day} | {best['slot']} | {best['median']:.0f} min | {worst['slot']} | "
                f"{worst['median']:.0f} min | {worst['p90']:.0f} min | {int(s['n'].sum())} |"
            )
        lines.append("")

        table = route_tables.get(direction)
        if table is not None and not table.empty:
            lines += ["### Route variants (Mon-Fri, whole window)", ""]
            lines.append(f"![routes](routes_{direction}.png)")
            lines.append("")
            lines.append("| Route (main roads) | Median | p90 | km | Fastest share | Samples |")
            lines.append("|---|---|---|---|---|---|")
            for label, r in table.iterrows():
                lines.append(f"| {label} | {r['median_min']:.0f} min | {r['p90_min']:.0f} min | "
                             f"{r['km']:.1f} | {r['fastest_share']:.0%} | {int(r['samples'])} |")
            lines.append("")

        w = rain.get(direction)
        if w:
            lines += [f"### Weather in the peak ({w['peak']}, Mon-Fri)", ""]
            lines.append("| Conditions | Median | Samples |")
            lines.append("|---|---|---|")
            for k in ("dry", "rain", "snow"):
                med, n = w[k]
                lines.append(f"| {k} | {'-' if n == 0 else f'{med:.0f} min'} | {n} |")
            lines.append("")
    path = REPORT_DIR / "summary.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def main() -> None:
    REPORT_DIR.mkdir(exist_ok=True)
    df = load()
    main_rows = df[df["route_rank"] == 0]
    st = stats(main_rows)
    route_tables, rain = {}, {}
    for theme in THEMES:
        for direction in DIRECTIONS:
            heatmap(st, direction, theme)
            profile(st, main_rows, direction, theme)
            path, table = routes(df, direction, theme)
            if path is not None:
                route_tables[direction] = table
    for direction in DIRECTIONS:
        rain[direction] = rain_effect(main_rows, direction)
    print(f"Wrote {summary(st, df, route_tables, rain)}")


if __name__ == "__main__":
    main()

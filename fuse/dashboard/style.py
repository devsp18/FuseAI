"""Chart colours and Plotly layout shared by the dashboard.

Values come from a validated categorical palette (see ARCHITECTURE.md):
departments own fixed slots so a colour always means the same department,
whatever the filter. Light and dark modes use separately stepped colours.
"""

from __future__ import annotations

from typing import Any

from fuse.datagen.spec import DEPARTMENTS

SLOTS = {
    "light": ["#2a78d6", "#eb6834", "#1baf7a", "#eda100"],
    "dark": ["#3987e5", "#d95926", "#199e70", "#c98500"],
}
INK = {
    "light": {"primary": "#1d1c1a", "secondary": "#52514e", "muted": "#898781", "grid": "#e1e0d9",
              "axis": "#c3c2b7", "neutral": "#b9b7af", "surface": "#fcfcfb"},
    "dark": {"primary": "#f0efec", "secondary": "#c3c2b7", "muted": "#898781", "grid": "#2c2c2a",
             "axis": "#383835", "neutral": "#6b6a64", "surface": "#1a1a19"},
}  # fmt: skip
# Diverging: under budget (favourable) = blue arm, over budget = red arm, grey midpoint.
DIVERGING = {
    "light": ["#1c5cab", "#5598e7", "#9ec5f4", "#f0efec", "#fea79f", "#f45956", "#b0081d"],
    "dark": ["#5598e7", "#256abf", "#184f95", "#383835", "#941724", "#b53a3e", "#e76767"],
}
OVER = {"light": "#f45956", "dark": "#e76767"}
UNDER = {"light": "#5598e7", "dark": "#5598e7"}


def dept_colors(mode: str) -> dict[str, str]:
    slots = SLOTS.get(mode, SLOTS["light"])
    return {d.name: slots[i] for i, d in enumerate(DEPARTMENTS)}


def base_layout(mode: str, height: int = 340, **extra: Any) -> dict[str, Any]:
    ink = INK.get(mode, INK["light"])
    axis = {
        "showgrid": True,
        "gridcolor": ink["grid"],
        "gridwidth": 1,
        "zeroline": False,
        "linecolor": ink["axis"],
        "tickfont": {"color": ink["muted"], "size": 12},
        "title": {"font": {"color": ink["secondary"], "size": 12}},
    }
    layout: dict[str, Any] = {
        "height": height,
        "margin": {"l": 8, "r": 8, "t": 36, "b": 8},
        "paper_bgcolor": "rgba(0,0,0,0)",
        "plot_bgcolor": "rgba(0,0,0,0)",
        "font": {"family": "IBM Plex Sans, sans-serif", "color": ink["secondary"], "size": 13},
        "xaxis": {**axis, "showgrid": False},
        "yaxis": dict(axis),
        "legend": {
            "orientation": "h",
            "yanchor": "bottom",
            "y": 1.02,
            "x": 0,
            "font": {"color": ink["secondary"], "size": 12},
            "title": {"text": ""},
        },
        "hoverlabel": {"font": {"family": "IBM Plex Sans, sans-serif", "size": 12}},
        "hovermode": "x unified",
    }
    layout.update(extra)
    return layout

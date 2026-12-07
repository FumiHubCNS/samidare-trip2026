"""Render unchanged catm_lib pad geometry against a pandas mapping table.

Dependencies: numpy, pandas, plotly; pyarrow for Parquet. No Spark required.
One call renders one detector in a chosen physical projection.
"""
from html import escape
from pathlib import Path

import numpy as np
import pandas as pd
from pandas.api.types import is_bool_dtype, is_numeric_dtype
import plotly.graph_objects as go
from plotly.colors import sample_colorscale


GET_COLUMNS = ["category_id", "pad_id", "max_channel", "cobo_id",
               "asad_id", "aget_id", "get_channel"]


def load_map_table(source, *, csv_options=None):
    """Copy a DataFrame, or read Parquet (file/directory), CSV, TSV or GET .map.

    GET .map is whitespace-separated, seven integer columns, with # comments.
    max_channel is retained verbatim, not interpreted as a SAMIDARE channel.
    CSV callers should supply dtype for serial numbers with leading zeros.
    """
    if isinstance(source, pd.DataFrame):
        return source.copy()
    path = Path(source).expanduser()
    suffix = path.suffix.lower()
    if path.is_dir() or suffix in (".parquet", ".pq"):
        return pd.read_parquet(path)
    if suffix == ".map":
        records = []
        for number, line in enumerate(path.read_text().splitlines(), 1):
            fields = line.split("#", 1)[0].split()
            if not fields:
                continue
            if len(fields) != 7:
                raise ValueError(f"{path}:{number}: expected seven integer columns")
            try:
                records.append([int(v) for v in fields])
            except ValueError as error:
                raise ValueError(f"{path}:{number}: expected integers") from error
        return pd.DataFrame(records, columns=GET_COLUMNS)
    if suffix in (".csv", ".tsv"):
        options = {"sep": "\t" if suffix == ".tsv" else ","}
        options.update(csv_options or {})
        return pd.read_csv(path, **options)
    raise ValueError("Expected DataFrame, Parquet file/directory, CSV, TSV or GET .map")


def plot_map_table(pad_array, table, color, *, pad_id="pad_id",
                   filters=None, color_mode="auto", hover_columns=None,
                   colorscale="Turbo", category_order=None,
                   category_colors=None, color_range=None,
                   missing_color="#bdbdbd", check_id=False, plane="xz",
                   theme="light", width=1000, height=800, title=None,
                   csv_options=None):
    """Return a Figure; join table to geometry by ID, never by row position.

    filters: equality filters applied before validation, e.g. category_id=51.
    color_mode: auto (numeric continuous, other categorical), continuous, categorical.
    hover_columns: None means every column; [] means ID and color only.
    category_order: explicit category values, including absent values if desired;
      otherwise sorted by type and string representation, independent of row order.
    category_colors: mapping from original category values to Plotly colors.
      Supply this or category_order for stable colors across filtered calls.
    color_range: finite (min, max) for comparable continuous plots; values clip.

    Missing rows and null color values stay gray. Duplicate/null/unknown IDs
    raise errors. Use filters to select a detector before joining: different
    detectors reuse local pad IDs. Geometry and the input DataFrame are untouched.
    """
    data = load_map_table(table, csv_options=csv_options)
    if not data.columns.is_unique:
        raise ValueError("Table column names must be unique")
    for column, value in (filters or {}).items():
        data = data.loc[data[column].eq(value)].copy()
    requested = list(data.columns) if hover_columns is None else list(hover_columns)
    columns = list(dict.fromkeys([pad_id, color, *requested]))
    absent = [c for c in columns if c not in data.columns]
    if absent:
        raise ValueError(f"Missing columns: {absent}")
    ids = list(pad_array.ids)
    if len(set(ids)) != len(ids) or len(ids) != len(pad_array.pads):
        raise ValueError("Geometry requires unique IDs and one polygon per ID")
    if data[pad_id].isna().any() or data[pad_id].duplicated().any():
        raise ValueError("Table requires non-null, unique pad IDs after filtering")
    unknown = data.loc[~data[pad_id].isin(ids), pad_id].tolist()
    if unknown:
        raise ValueError(f"Unknown pad IDs (check ID types and detector filter): {unknown[:10]}")
    if (len(plane) != 2 or plane[0] == plane[1]
            or any(c not in pad_array.mapping for c in plane)):
        raise ValueError("plane must contain two distinct axes from x, y, z")
    if theme not in ("light", "dark"):
        raise ValueError("theme must be light or dark")
    if color_mode == "auto":
        color_mode = ("continuous" if is_numeric_dtype(data[color])
                      and not is_bool_dtype(data[color]) else "categorical")
    if color_mode not in ("continuous", "categorical"):
        raise ValueError("color_mode must be auto, continuous or categorical")
    joined = data.set_index(pad_id).reindex(ids)
    values = joined[color]
    palette = {}
    limits = None
    if color_mode == "continuous":
        values = pd.to_numeric(values, errors="raise")
        finite = values.dropna().astype(float)
        if not np.isfinite(finite.to_numpy()).all():
            raise ValueError("Continuous colors must be finite or null")
        if color_range is not None:
            lo, hi = map(float, color_range)
            if not np.isfinite([lo, hi]).all() or lo >= hi:
                raise ValueError("color_range must have finite min < max")
            limits = lo, hi
        elif len(finite):
            lo, hi = float(finite.min()), float(finite.max())
            if lo == hi:
                delta = max(abs(lo) * .01, .5)
                lo, hi = lo - delta, hi + delta
            limits = lo, hi
    else:
        present = list(pd.unique(values.dropna()))
        categories = (list(category_order) if category_order is not None else
                      sorted(present, key=lambda v: (type(v).__name__, str(v))))
        if len(set(categories)) != len(categories) or any(pd.isna(v) for v in categories):
            raise ValueError("category_order must contain unique, non-null scalar values")
        if any(v not in categories for v in present):
            raise ValueError("category_order must include every observed category")
        colors = sample_colorscale(colorscale,
            [.5] if len(categories) == 1 else
            [i / max(1, len(categories) - 1) for i in range(len(categories))]) if categories else []
        palette = dict(zip(categories, colors))
        palette.update(category_colors or {})

    a, b = [pad_array.mapping[c] for c in plane]
    fig = go.Figure()
    seen = set()
    centers = []
    present_ids = set(data[pad_id])
    def display(value):
        null = pd.isna(value)
        return escape("(missing)" if np.isscalar(null) and bool(null) else str(value))

    for i, (identity, vertices) in enumerate(zip(ids, pad_array.pads)):
        vertices = np.asarray(vertices, dtype=float)
        if vertices.ndim != 2 or vertices.shape[0] < 3 or vertices.shape[1] != 3 or not np.isfinite(vertices).all():
            raise ValueError(f"Invalid polygon for pad {identity}")
        center = vertices.mean(axis=0)
        centers.append(center)
        value = values.iloc[i]
        missing = pd.isna(value)
        fill = missing_color
        if not missing:
            if color_mode == "categorical":
                fill = palette[value]
            elif limits is not None:
                lo, hi = limits
                fill = sample_colorscale(colorscale, [float(np.clip((float(value)-lo)/(hi-lo), 0, 1))])[0]
        fields = [f"{escape(str(pad_id))}: {display(identity)}",
                  f"map row: {'present' if identity in present_ids else 'unmapped'}"]
        for column in columns:
            if column != pad_id:
                fields.append(f"{escape(str(column))}: {display(joined.iloc[i][column])}")
        legend_key = ("missing",) if missing else ("value", value)
        showlegend = (missing or color_mode == "categorical") and legend_key not in seen
        seen.add(legend_key)
        group = "missing" if missing else f"category-{categories.index(value)}" if color_mode == "categorical" else "continuous"
        fig.add_trace(go.Scatter(
            x=vertices[:, a].tolist() + [vertices[0, a]],
            y=vertices[:, b].tolist() + [vertices[0, b]],
            mode="lines", fill="toself", fillcolor=fill,
            line=dict(color="#888888", width=.5),
            name="(missing / unmapped)" if missing else str(value),
            legendgroup=group, showlegend=showlegend,
            hoveron="fills+points", hovertemplate="<br>".join(fields) + "<extra></extra>",
        ))
    if color_mode == "continuous" and limits is not None:
        fig.add_trace(go.Scatter(x=[None, None], y=[None, None], mode="markers",
            marker=dict(color=list(limits), cmin=limits[0], cmax=limits[1],
                        colorscale=colorscale, showscale=True,
                        colorbar=dict(title=dict(text=str(color)))),
            showlegend=False, hoverinfo="skip"))
    if check_id and centers:
        fig.add_trace(go.Scatter(x=[v[a] for v in centers], y=[v[b] for v in centers],
            mode="text", text=[str(v) for v in ids], textfont=dict(size=8),
            hoverinfo="skip", showlegend=False))
    fig.update_layout(template="plotly_dark" if theme == "dark" else "plotly_white",
        width=width, height=height, title=title,
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        legend=dict(title=dict(text=str(color)), groupclick="togglegroup"),
        meta=dict(color_mode=color_mode, mapped_pads=len(data), total_pads=len(ids)))
    fig.update_xaxes(title_text=f"{plane[0]} position [mm]", showgrid=False, zeroline=False)
    fig.update_yaxes(title_text=f"{plane[1]} position [mm]", scaleanchor="x",
                     scaleratio=1, showgrid=False, zeroline=False)
    return fig

"""Plotly adapter for unchanged catm_lib.readoutpad.basepad objects.

Place this module in the consuming repository's src/develop directory.
No monkey patching or inheritance is required. Always returns a Figure.
"""
import plotly.graph_objects as go


def show_pads(
    pad_array, plane="xz", plot_type="hit", ref=None, color_map=None,
    check_id=False, check_data=None, check_size=8, tracks=None,
    xrange=None, yrange=None, *, fig=None, row=None, col=None,
    theme="light", title=None, show_axes=True,
    xaxis_title=None, yaxis_title=None, width=None, height=None,
):
    """Render the same geometry and hit/map colors as basepad.show_pads.

    color_map and check_data follow pad order, not pad ID. ref contains IDs.
    check_size is in Plotly pixels. tracks use the original format:
    ['line', [slope, intercept], [y_min, y_max], optional [width, color]].
    Pass fig,row,col to add to an existing Cartesian make_subplots Figure.
    Theme, title and dimensions affect the whole Figure; axes affect only
    the selected panel. None leaves an existing title/dimensions unchanged.
    Backgrounds are transparent. Pass theme=mo.app_meta().theme in marimo.
    Call fig.show(), fig.write_html(), or fig.write_image() separately.
    """
    if theme not in ("light", "dark"):
        raise ValueError("theme must be 'light' or 'dark'")
    if (len(plane) != 2 or plane[0] == plane[1]
            or any(axis not in pad_array.mapping for axis in plane)):
        raise ValueError("plane must contain two distinct axes from x, y, z")
    if (row is None) != (col is None):
        raise ValueError("Provide both row and col")
    if row is not None and fig is None:
        raise ValueError("Provide a make_subplots Figure with row and col")
    n = len(pad_array.pads)
    if len(pad_array.ids) != n or len(pad_array.centers) != n:
        raise ValueError("pads, ids and centers must have matching lengths")
    for name, values in (("color_map", color_map), ("check_data", check_data)):
        if values is not None and len(values) != n:
            raise ValueError(f"{name} must have one entry per pad")

    fig = go.Figure() if fig is None else fig
    target = {} if row is None else dict(row=row, col=col)
    if row is None:
        xref = "x"
    else:
        panel = fig.get_subplot(row, col)
        if panel is None or not hasattr(panel, "xaxis"):
            raise ValueError("Target subplot must be Cartesian (type='xy')")
        xref = panel.xaxis.plotly_name.replace("axis", "")
    a, b = (pad_array.mapping[axis] for axis in plane)
    dark = theme == "dark"
    foreground = "#e5e7eb" if dark else "#222222"
    edge = "#9ca3af" if dark else "#222222"
    default_fill = "#4b5563" if dark else "#d3d3d3"
    selected = None if ref is None else set(ref)

    for i, vertices in enumerate(pad_array.pads):
        xs = [v[a] for v in vertices]
        ys = [v[b] for v in vertices]
        fill = default_fill
        if plot_type == "hit" and selected is not None:
            if pad_array.ids[i] in selected:
                fill = "#33b5b1"
        elif plot_type == "map" and color_map is not None:
            fill = color_map[i]
        fig.add_trace(go.Scatter(
            x=xs + xs[:1], y=ys + ys[:1], mode="lines",
            fill="toself", fillcolor=fill, line=dict(color=edge, width=0.5),
            name=str(pad_array.ids[i]), showlegend=False,
            hoveron="fills", hoverinfo="text",
            hovertext=f"pad = {pad_array.ids[i]}",
        ), **target)

    if check_id:
        labels = pad_array.ids if check_data is None else check_data
        fig.add_trace(go.Scatter(
            x=[c[a] for c in pad_array.centers],
            y=[c[b] for c in pad_array.centers],
            mode="text", text=[str(v) for v in labels],
            textfont=dict(size=check_size, color=foreground),
            hoverinfo="skip", showlegend=False,
        ), **target)

    # Draw tracks once per panel (the original draws them inside the pad loop).
    if tracks is not None:
        for track in tracks:
            if track[0] != "line":
                continue
            slope, intercept = track[1]
            ys = list(track[2])
            lw, color = track[3] if len(track) > 3 else (2, "red")
            fig.add_trace(go.Scatter(
                x=[slope * y + intercept for y in ys], y=ys, mode="lines",
                line=dict(width=lw, color=color),
                hoverinfo="skip", showlegend=False,
            ), **target)

    layout = dict(
        template="plotly_dark" if dark else "plotly_white",
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color=foreground),
    )
    if title is not None:
        layout["title"] = dict(text=title)
    if width is not None:
        layout["width"] = width
    if height is not None:
        layout["height"] = height
    fig.update_layout(**layout)
    xsettings = dict(
        title_text=f"{plane[0]} position [mm]" if xaxis_title is None else xaxis_title,
        visible=show_axes, color=foreground, showgrid=False, zeroline=False,
    )
    ysettings = dict(
        title_text=f"{plane[1]} position [mm]" if yaxis_title is None else yaxis_title,
        visible=show_axes, color=foreground, showgrid=False, zeroline=False,
        scaleanchor=xref, scaleratio=1,
    )
    if xrange is not None:
        xsettings.update(range=list(xrange), autorange=False)
    if yrange is not None:
        ysettings.update(range=list(yrange), autorange=False)
    if row is None:
        # update_layout targets only the primary axes in a supplied Figure.
        fig.update_layout(xaxis=xsettings, yaxis=ysettings)
    else:
        fig.update_xaxes(**xsettings, **target)
        fig.update_yaxes(**ysettings, **target)
    return fig


show_pads_plotly = show_pads


def check_pad_view_plotly(pad="recoil-tpc", plane="xz", **kwargs):
    """Generate catm geometry and forward rendering options to show_pads."""
    from catm_lib.readoutpad import catm

    factories = {
        "beam-tpc": catm.get_beam_tpc_array,
        "recoil-tpc": catm.get_recoil_tpc_array,
        "ssd": catm.get_ssd_array,
    }
    if pad not in factories:
        raise ValueError(f"Unknown pad type: {pad!r}")
    return show_pads(factories[pad](), plane, **kwargs)

from __future__ import annotations

from pyspark.sql import DataFrame, functions as F
from pyspark.sql.window import Window

import marimo_lib.util as molib

import numpy as np
import plotly.graph_objects as go

from plotly.subplots import make_subplots
from plotly.colors import sample_colorscale
from pyspark.sql import functions as F


def plot_samidare_boards(
    board_ip_map,
    data_by_ip,
    *,
    bins=(24, 100),
    xrange=(0, 24),
    yrange=(0, 1025),
    logz_option=True,
    rows=4,
    cols=8,
    vertical_spacing=0.04,
    horizontal_spacing=0.01,
    height=500,
    width=900,
    title="Samidare (Recoil TPC)",
):
    sorted_boards = sorted(
        board_ip_map.items(),
        key=lambda x: x[0],
    )

    subplot_titles = [
        board_id
        for board_id, ip in sorted_boards
    ]

    fig = molib.plot.get_subplots_object(
        rows=rows,
        cols=cols,
        vertical_spacing=vertical_spacing,
        horizontal_spacing=horizontal_spacing,
        subplot_titles=subplot_titles,
    )

    for k, (board_id, ip) in enumerate(sorted_boards):
        i = k // cols + 1
        j = k % cols + 1

        if ip not in data_by_ip:
            continue

        molib.plot.add_sub_plot(
            fig,
            i,
            j,
            data=[
                data_by_ip[ip]["inds"],
                data_by_ip[ip]["vals"],
            ],
            axes_title=[None, None],
            func=molib.plot.go_Heatmap,
            bins=list(bins),
            xrange=list(xrange),
            yrange=list(yrange),
            logz_option=logz_option,
            showscale=False,
            dataname=ip,
        )

        aid = k + 1
        xax = "xaxis" if aid == 1 else f"xaxis{aid}"
        yax = "yaxis" if aid == 1 else f"yaxis{aid}"

        fig.layout[xax].showticklabels = (i == rows)
        fig.layout[yax].showticklabels = (j == 1)

    fig.update_traces(
        showscale=False,
        selector=dict(type="heatmap"),
    )

    for ann, subplot_title in zip(
        fig.layout.annotations,
        subplot_titles,
    ):
        ann.text = subplot_title
        ann.font.size = 8

    fig.update_layout(
        height=height,
        width=width,
        showlegend=False,
        title_text=title,
    )

    return fig


def get_complete_timestamps(
    df,
    n_chips: int = 4,
) -> list[int]:

    rows = (
        df
        .groupBy("timestamp")
        .agg(
            F.countDistinct("chip").alias("n_chips")
        )
        .filter(F.col("n_chips") == n_chips)
        .orderBy("timestamp")
        .select("timestamp")
        .collect()
    )

    return [row["timestamp"] for row in rows]


def plot_pulse_timestamp(
    df,
    timestamp: int,
    *,
    adc_range=(0, 1025),
    width: int = 900,
    height: int = 600,
):

    rows = (
        df
        .filter(F.col("timestamp") == timestamp)
        .select(
            "board_id",
            "chip",
            "channel",
            "pulse_raw",
        )
        .orderBy("chip", "channel")
        .collect()
    )

    if not rows:
        raise ValueError(
            f"No pulse data found for timestamp={timestamp}"
        )

    board_ids = {
        row["board_id"]
        for row in rows
    }

    board_id_text = ", ".join(sorted(board_ids))

    fig = make_subplots(
        rows=2,
        cols=2,
        subplot_titles=[
            "chip 0",
            "chip 1",
            "chip 2",
            "chip 3",
        ],
        horizontal_spacing=0.1,
        vertical_spacing=0.16,
    )

    colors = sample_colorscale(
        "Turbo",
        [i / 31 for i in range(32)],
    )

    for row in rows:

        chip = int(row["chip"])
        channel = int(row["channel"])
        pulse = np.asarray(row["pulse_raw"])

        subplot_row = chip // 2 + 1
        subplot_col = chip % 2 + 1

        fig.add_trace(
            go.Scatter(
                x=np.arange(len(pulse)),
                y=pulse,
                mode="lines",
                line=dict(
                    color=colors[channel],
                    width=1,
                ),
                name=f"ch {channel}",
                legendgroup=f"ch{channel}",
                showlegend=(chip == 0),
                customdata=np.full(
                    len(pulse),
                    channel,
                ),
                hovertemplate=(
                    "sample=%{x}<br>"
                    "ADC=%{y}<br>"
                    "channel=%{customdata}"
                    "<extra></extra>"
                ),
            ),
            row=subplot_row,
            col=subplot_col,
        )

    fig.update_xaxes(
        title_text="sample index",
    )

    fig.update_yaxes(
        title_text="ADC",
        range=list(adc_range),
    )

    fig.update_layout(
        width=width,
        height=height,
        title=(
            f"timestamp = {timestamp} | "
            f"board id: {board_id_text}"
        ),
        showlegend=True,
    )

    return fig


def build_event_index(
    df: DataFrame,
    *,
    event_time_gap: int = 300,
) -> DataFrame:
    """
    timestamp の隣接差が event_time_gap を超えたところで
    新しいイベントとして map_event_index を付与する。

    必須カラム:
        timestamp
        pad_id
    """

    timestamp_df = (
        df
        .filter(F.col("pad_id").isNotNull())
        .select("timestamp")
        .distinct()
    )

    w = Window.orderBy("timestamp")

    timestamp_df = (
        timestamp_df
        .withColumn(
            "prev_timestamp",
            F.lag("timestamp").over(w),
        )
        .withColumn(
            "new_event",
            F.when(
                F.col("prev_timestamp").isNull()
                | (
                    (
                        F.col("timestamp")
                        - F.col("prev_timestamp")
                    )
                    > event_time_gap
                ),
                1,
            ).otherwise(0),
        )
    )

    w_cumsum = (
        Window
        .orderBy("timestamp")
        .rowsBetween(
            Window.unboundedPreceding,
            Window.currentRow,
        )
    )

    timestamp_df = (
        timestamp_df
        .withColumn(
            "map_event_index",
            F.sum("new_event").over(w_cumsum) - 1,
        )
        .select(
            "timestamp",
            "map_event_index",
        )
    )

    return (
        df
        .filter(F.col("pad_id").isNotNull())
        .join(
            timestamp_df,
            on="timestamp",
            how="inner",
        )
    )


def get_event_bounds(
    df: DataFrame,
) -> list[tuple[int, int]]:
    """
    map_event_index ごとの timestamp 最小値・最大値を取得する。

    戻り値:
        [
            (timestamp_min, timestamp_max),
            ...
        ]
    """

    rows = (
        df
        .groupBy("map_event_index")
        .agg(
            F.min("timestamp").alias("timestamp_min"),
            F.max("timestamp").alias("timestamp_max"),
        )
        .orderBy("map_event_index")
        .collect()
    )

    return [
        (
            row["timestamp_min"],
            row["timestamp_max"],
        )
        for row in rows
    ]


def find_nearest_event_index(
    event_bounds: list[tuple[int, int]],
    ref_timestamp: int | float,
) -> int:
    """
    ref_timestamp に最も近いイベントを返す。
    各イベントの timestamp 範囲の中心値で比較する。
    """

    if not event_bounds:
        return 0

    return min(
        range(len(event_bounds)),
        key=lambda i: abs(
            (
                event_bounds[i][0]
                + event_bounds[i][1]
            )
            / 2
            - ref_timestamp
        ),
    )


def get_pad_counts(
    df: DataFrame,
    event_index: int,
    *,
    pulse_threshold: float = 250,
    n_pads: int = 4048,
) -> list[int]:
    """
    指定された map_event_index の中で、
    pulse_max > pulse_threshold の hit 数を
    pad_id ごとに数える。

    戻り値:
        長さ n_pads の list
        index = pad_id
        value = hit count
    """

    rows = (
        df
        .filter(
            (F.col("map_event_index") == event_index)
            & (F.col("pulse_max") > pulse_threshold)
        )
        .select("pad_id")
        .groupBy("pad_id")
        .count()
        .collect()
    )

    counts = [0] * n_pads

    for row in rows:
        pad_id = row["pad_id"]

        if pad_id is None:
            continue

        pad_id = int(pad_id)

        if not 0 <= pad_id < n_pads:
            raise ValueError(
                f"pad_id out of range: {pad_id}"
            )

        counts[pad_id] = int(row["count"])

    return counts


def get_pad_pulse_heights(
    df: DataFrame,
    event_index: int,
    *,
    n_pads: int = 4048,
) -> list[float]:
    """
    指定された1イベントについて、
    pad_id ごとの最大 pulse_max を取得する。

    戻り値:
        長さ n_pads の list
        index = pad_id
        value = pulse_max
    """

    rows = (
        df
        .filter(
            F.col("map_event_index") == event_index
        )
        .filter(
            F.col("pad_id").isNotNull()
        )
        .groupBy("pad_id")
        .agg(
            F.max("pulse_max").alias("pulse_max")
        )
        .collect()
    )

    pulse_heights = [0.0] * n_pads

    for row in rows:
        pad_id = int(row["pad_id"])

        if not 0 <= pad_id < n_pads:
            raise ValueError(
                f"pad_id out of range: {pad_id}"
            )

        pulse_heights[pad_id] = float(
            row["pulse_max"]
        )

    return pulse_heights

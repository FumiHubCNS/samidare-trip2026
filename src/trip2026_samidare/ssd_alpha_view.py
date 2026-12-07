"""marimo: create controls once, then call draw(counts, controls) in a downstream cell."""
from numbers import Integral

LABELS = ("LTU", "LTM", "LTD", "LBU", "LBM", "LBD",
          "RTU", "RTM", "RTD", "RBU", "RBM", "RBD")
GROUPS = ("LU", "LD", "RU", "RD")
SSD_COLORS = ("#56b4e9", "#e69f00", "#84cc75", "#cc79a7", "#f0e442", "#8594fa",
              "#43cfbb", "#ff856c", "#c6a6ff", "#bd9c77", "#ffb7cd", "#cad5df")
# FPC path numbers are logical identifiers in the baseline wiring.
def make_controls():
    import marimo as mo
    fields = {}
    rows = []
    for side in ("L", "R"):
        for stage, name in (("a", "adaptor → FPC経路"), ("z", "FPC経路 → ZAP CI")):
            key = side + stage
            fields[key] = mo.ui.text(value="1 2 3 4 5 6")
            fields[key+"r"] = mo.ui.multiselect(options=[str(i) for i in range(1,7)])
            rows.append(f"| {side} | {name} | {{{key}}} | {{{key}r}} |")
    form = mo.md(
        "各行は入力1〜6の順に接続先を指定。adaptor入力は TU, TM, TD, BU, BM, BD の順。"
        " FPC番号は基準配線の論理経路。反転はその行の入力番号で指定。\n\n"
        "| 側 | ケーブル区間 | 接続先の順 | 8ストリップを反転する入力 |\n"
        "|---|---|---|---|\n" + "\n".join(rows)
    ).batch(**fields).form(submit_button_label="配線を適用")
    prev = mo.ui.button(label="◀ 前の反転候補", value=0, on_click=lambda n:n+1)
    nxt = mo.ui.button(label="次の反転候補 ▶", value=0, on_click=lambda n:n+1)
    return form, prev, nxt


def control_panel(controls):
    import marimo as mo
    form, prev, nxt = controls
    return mo.vstack([form, mo.hstack([prev, nxt], justify="start")])


def cable_paths(values, step=0):
    """Compose stage permutations and signal-order reversals for fixed SSDs."""
    ids, routes = [], []
    # Gray order changes just one SSD's effective strip direction per click.
    rank = step % 4096
    mask = rank ^ (rank >> 1)
    for half, side in enumerate(("L","R")):
        stages, flips = {}, {}
        for stage in ("a","z"):
            key = side + stage
            try:
                stages[stage] = [int(x) for x in values.get(key,"1 2 3 4 5 6").replace(","," ").split()]
            except ValueError:
                raise ValueError(f"{key} の接続先を1〜6の整数で入力してください。") from None
            if sorted(stages[stage]) != list(range(1,7)):
                raise ValueError(f"{key} の接続先は1〜6を各1回ずつ指定してください。")
            flips[stage] = set(map(int,values.get(key+"r",[])))
        for i in range(6):
            block = 6*half+i
            path = stages["a"][i]
            ci = stages["z"][path-1]
            first_rev = (i+1 in flips["a"]) ^ bool(mask & (1 << block))
            second_rev = path in flips["z"]
            reverse = first_rev ^ second_rev
            offsets = range(7,-1,-1) if reverse else range(8)
            ids.extend(half*48+(ci-1)*8+k for k in offsets)
            routes.append((LABELS[block],side,path,ci,first_rev,second_rev,reverse))
    return ids,routes


def collect_counts(alpha_df):
    """Use the same preselected Spark rows as the existing alpha histogram."""
    counts = [0] * 96
    for row in alpha_df.groupBy("pad_id").count().collect():
        p = row["pad_id"]
        if p is None:
            continue
        if not isinstance(p, Integral) or not 0 <= p < 96:
            raise ValueError(f"SSD pad_id の範囲外または整数型以外: {p!r}")
        counts[p] = int(row["count"])
    return counts


def draw(counts, controls):
    import marimo as mo
    import plotly.graph_objects as go
    from plotly.colors import sample_colorscale
    from plotly.subplots import make_subplots

    form, prev, nxt = controls
    step = (nxt.value - prev.value) % 4096
    try:
        ids, _ = cable_paths(form.value or {}, step)
    except ValueError as e:
        return mo.md(str(e))
    if len(counts) != 96:
        raise ValueError("counts は pad_id 0〜95 の順の96要素で指定してください。")
    y = [int(counts[p]) for p in ids]
    fig = make_subplots(rows=2, cols=1, row_heights=[0.42,0.58], vertical_spacing=0.14,
                        subplot_titles=("pad_id ごとのαカウント", "上流から見たSSD配置（模式図）"))
    for i, label in enumerate(LABELS):
        start = 8 * i
        stop = start + 8
        fig.add_trace(go.Bar(
            x=list(range(start, stop)), y=y[start:stop], width=0.96,
            customdata=ids[start:stop], name=label, marker_color=SSD_COLORS[i],
            hovertemplate=label + " · pad %{x} ← 元 %{customdata}<br>%{y} counts<extra></extra>",
        ), row=1, col=1)
    for x in range(8,96,8):
        fig.add_vline(x=x-0.5, line_width=1.4 if x%24==0 else 0.6,
                      line_color="#8693a1",row=1,col=1)
    # Same color limits for all candidates since permutations preserve max(counts).
    high = max(1,max(y))
    for p, n in enumerate(y):
        g, k = divmod(p,24)
        side = -1 if g<2 else 1
        vertical = 1 if g%2==0 else -1
        def edge(t):
            return side*(30-t), vertical*(5+0.25*(24-t))
        a = k + (0.12 if k%8==0 else 0)
        b = k+1 - (0.12 if k%8==7 else 0)
        x1,h1=edge(a)
        x2,h2=edge(b)
        base=vertical*0.28
        fig.add_trace(go.Scatter(x=[x1,x2,x2,x1,x1],y=[base,base,h2,h1,base],
                                 mode="lines",line=dict(width=0.65,color="#afbac8"),
                                 fill="toself",fillcolor=sample_colorscale("Viridis",[n/high])[0],
                                 hoveron="fills",name=f"{LABELS[p//8]} · pad {p} ← 元 {ids[p]} · {n} counts",
                                 showlegend=False),row=2,col=1)
    for i, label in enumerate(LABELS):
        g,slot=divmod(i,3)
        fig.add_annotation(x=(-1 if g<2 else 1)*(26-8*slot),
                           y=(1 if g%2==0 else -1)*12.4, text=label,
                           showarrow=False,row=2,col=1)
    fig.add_trace(go.Scatter(x=[None,None],y=[None,None],mode="markers",showlegend=False,
                             marker=dict(color=[0,high],cmin=0,cmax=high,colorscale="Viridis",
                                         showscale=True,colorbar=dict(title="counts",len=0.44,y=0.24))),
                  row=2,col=1)
    fig.update_xaxes(title_text="pad_id",range=[-1,96],dtick=8,row=1,col=1)
    fig.update_yaxes(title_text="counts",range=[0,1.08*high],row=1,col=1)
    fig.update_xaxes(visible=False,range=[-32,32],row=2,col=1)
    fig.update_yaxes(visible=False,range=[-14,14],row=2,col=1)
    fig.update_layout(template="plotly_dark",height=770,barmode="overlay",bargap=0.04,
                      margin=dict(l=52,r=78,t=90,b=24),legend=dict(orientation="h",yanchor="bottom",y=1.08))
    return mo.ui.plotly(fig)


# Original J-wiring / CI-ascending map, indexed by the original pad_id.
BASE_MAP = (
    ('2F2BFA0C2A', 1, 20),
    ('2F2BFA0C2A', 1, 14),
    ('2F2BFA0C2A', 1, 8),
    ('2F2BFA0C2A', 1, 2),
    ('2F2BFA0C2A', 0, 28),
    ('2F2BFA0C2A', 0, 22),
    ('2F2BFA0C2A', 0, 16),
    ('2F2BFA0C2A', 0, 10),
    ('2F2BFA0C2A', 0, 11),
    ('2F2BFA0C2A', 0, 17),
    ('2F2BFA0C2A', 0, 23),
    ('2F2BFA0C2A', 0, 29),
    ('2F2BFA0C2A', 1, 3),
    ('2F2BFA0C2A', 1, 9),
    ('2F2BFA0C2A', 1, 15),
    ('2F2BFA0C2A', 1, 21),
    ('2F2BFA0C2A', 3, 20),
    ('2F2BFA0C2A', 3, 14),
    ('2F2BFA0C2A', 3, 8),
    ('2F2BFA0C2A', 3, 2),
    ('2F2BFA0C2A', 2, 28),
    ('2F2BFA0C2A', 2, 22),
    ('2F2BFA0C2A', 2, 16),
    ('2F2BFA0C2A', 2, 10),
    ('2F2BFA0C2A', 2, 11),
    ('2F2BFA0C2A', 2, 17),
    ('2F2BFA0C2A', 2, 23),
    ('2F2BFA0C2A', 2, 29),
    ('2F2BFA0C2A', 3, 3),
    ('2F2BFA0C2A', 3, 9),
    ('2F2BFA0C2A', 3, 15),
    ('2F2BFA0C2A', 3, 21),
    ('2F2BFA0C16', 1, 20),
    ('2F2BFA0C16', 1, 14),
    ('2F2BFA0C16', 1, 8),
    ('2F2BFA0C16', 1, 2),
    ('2F2BFA0C16', 0, 28),
    ('2F2BFA0C16', 0, 22),
    ('2F2BFA0C16', 0, 16),
    ('2F2BFA0C16', 0, 10),
    ('2F2BFA0C16', 0, 11),
    ('2F2BFA0C16', 0, 17),
    ('2F2BFA0C16', 0, 23),
    ('2F2BFA0C16', 0, 29),
    ('2F2BFA0C16', 1, 3),
    ('2F2BFA0C16', 1, 9),
    ('2F2BFA0C16', 1, 15),
    ('2F2BFA0C16', 1, 21),
    ('2F1ABF565E', 1, 20),
    ('2F1ABF565E', 1, 14),
    ('2F1ABF565E', 1, 8),
    ('2F1ABF565E', 1, 2),
    ('2F1ABF565E', 0, 28),
    ('2F1ABF565E', 0, 22),
    ('2F1ABF565E', 0, 16),
    ('2F1ABF565E', 0, 10),
    ('2F1ABF565E', 0, 11),
    ('2F1ABF565E', 0, 17),
    ('2F1ABF565E', 0, 23),
    ('2F1ABF565E', 0, 29),
    ('2F1ABF565E', 1, 3),
    ('2F1ABF565E', 1, 9),
    ('2F1ABF565E', 1, 15),
    ('2F1ABF565E', 1, 21),
    ('2F1ABF565E', 3, 20),
    ('2F1ABF565E', 3, 14),
    ('2F1ABF565E', 3, 8),
    ('2F1ABF565E', 3, 2),
    ('2F1ABF565E', 2, 28),
    ('2F1ABF565E', 2, 22),
    ('2F1ABF565E', 2, 16),
    ('2F1ABF565E', 2, 10),
    ('2F1ABF565E', 2, 11),
    ('2F1ABF565E', 2, 17),
    ('2F1ABF565E', 2, 23),
    ('2F1ABF565E', 2, 29),
    ('2F1ABF565E', 3, 3),
    ('2F1ABF565E', 3, 9),
    ('2F1ABF565E', 3, 15),
    ('2F1ABF565E', 3, 21),
    ('2F2BFA0B58', 1, 20),
    ('2F2BFA0B58', 1, 14),
    ('2F2BFA0B58', 1, 8),
    ('2F2BFA0B58', 1, 2),
    ('2F2BFA0B58', 0, 28),
    ('2F2BFA0B58', 0, 22),
    ('2F2BFA0B58', 0, 16),
    ('2F2BFA0B58', 0, 10),
    ('2F2BFA0B58', 0, 11),
    ('2F2BFA0B58', 0, 17),
    ('2F2BFA0B58', 0, 23),
    ('2F2BFA0B58', 0, 29),
    ('2F2BFA0B58', 1, 3),
    ('2F2BFA0B58', 1, 9),
    ('2F2BFA0B58', 1, 15),
    ('2F2BFA0B58', 1, 21),
)

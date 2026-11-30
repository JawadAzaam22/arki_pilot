import plotly.graph_objects as go


def build_ndvi_chart(
    weeks: list[str],
    ndvi_series: list[float],
    field_name: str,
    gov: str,
) -> go.Figure:
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=weeks,
            y=ndvi_series,
            mode="lines+markers",
            name="Smoothed NDVI",
            line=dict(color="#185A4D", width=2.5),
            marker=dict(
                size=7,
                color="#FFFFFF",
                line=dict(color="#185A4D", width=2.4),
            ),
            fill="tozeroy",
            fillcolor="rgba(24, 90, 77, 0.12)",
            hovertemplate="<b>%{x}</b><br>• Smoothed NDVI: <b>%{y:.2f}</b><extra></extra>",
        )
    )
    fig.update_layout(
        title=dict(
            text=f"NDVI Trajectory — {field_name} ({gov})",
            font=dict(size=14, color="#111827"),
            x=0.0,
        ),
        hoverlabel=dict(
            bgcolor="#144D42",
            bordercolor="#144D42",
            font=dict(color="#FFFFFF", size=11),
        ),
        yaxis=dict(range=[0, 1.05], gridcolor="#EEF2F0", zeroline=False),
        xaxis=dict(showgrid=False),
        plot_bgcolor="#FFFFFF",
        paper_bgcolor="#FFFFFF",
        height=265,
        margin=dict(t=44, b=26, l=36, r=16),
    )
    return fig


def build_suitability_donut(factors: dict[str, float]) -> go.Figure:
    labels = list(factors.keys()) + ["Canopy Buffer"]
    raw_vals = [max(0.05, float(v)) for v in factors.values()]
    total = sum(raw_vals) or 1.0
    weights = [round((v / total) * 85, 1) for v in raw_vals] + [15.0]
    palette = ["#177E6E", "#5EC4B6", "#134E45", "#BCEAE3"]

    fig = go.Figure(
        data=[
            go.Pie(
                labels=labels,
                values=weights,
                hole=0.0,
                marker=dict(
                    colors=palette[: len(labels)],
                    line=dict(color="#FFFFFF", width=2),
                ),
                textinfo="none",
                hovertemplate="<b>%{label}</b>: %{value}% share<extra></extra>",
            )
        ]
    )
    fig.update_layout(
        title=dict(
            text="Suitability Factors",
            font=dict(size=14, color="#111827"),
            x=0.0,
        ),
        showlegend=True,
        legend=dict(
            orientation="h",
            yanchor="top",
            y=-0.08,
            xanchor="center",
            x=0.5,
            font=dict(size=11, color="#374151"),
        ),
        plot_bgcolor="#FFFFFF",
        paper_bgcolor="#FFFFFF",
        height=265,
        margin=dict(t=44, b=52, l=10, r=10),
    )
    return fig
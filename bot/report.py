"""Small helpers to build self-contained HTML research reports."""
from __future__ import annotations

import base64
import io

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

INK, ACCENT, GREY, RED, GREEN = "#101418", "#1f6feb", "#9aa6b1", "#c2271b", "#0f7a4a"


def fig_to_img(fig) -> str:
    """Turn a matplotlib chart into an embedded image for the HTML report."""
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=130, bbox_inches="tight")
    plt.close(fig)
    return f'<img src="data:image/png;base64,{base64.b64encode(buf.getvalue()).decode()}">'


def table(d, fmt="{:,.2f}") -> str:
    """Turn a table into HTML for the report."""
    return pd.DataFrame(d).to_html(float_format=lambda x: fmt.format(x), border=0, classes="t", na_rep="–")


def page(title: str, body: str) -> str:
    """Wrap report sections in a styled HTML page."""
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title><style>
body{{font:16px/1.55 system-ui,sans-serif;color:{INK};max-width:1000px;margin:0 auto;padding:24px}}
h1{{font-size:34px;margin:0 0 8px}}h2{{margin-top:40px;border-top:2px solid {INK};padding-top:16px}}
img{{max-width:100%}}table.t{{border-collapse:collapse;font-size:14px;margin:8px 0 16px;display:block;overflow-x:auto}}
.t td,.t th{{padding:4px 10px;border-bottom:1px solid #e3e6e9;text-align:right}}.note{{color:#5b6670;font-size:14px}}
.verdict{{background:#ffd84a;padding:10px 14px;border-radius:8px;font-weight:600}}
</style></head><body><h1>{title}</h1>
<p class="note">Research only, not financial advice. Past results do not predict future results.</p>
{body}</body></html>"""

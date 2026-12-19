"""PDF and CSV exports built from an analysis result (the dictionary returned by
analysis_service.run_analysis)."""
import csv
import io
from xml.sax.saxutils import escape

from reportlab.graphics.charts.lineplots import LinePlot
from reportlab.graphics.shapes import Drawing, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

VIOLET = colors.HexColor("#6d5bff")
INK = colors.HexColor("#14121f")
MUTED = colors.HexColor("#6b6880")


def esc(x) -> str:
    """Make any value safe inside a ReportLab Paragraph (which parses a small XML/HTML markup):
    '&', '<' and '>' in names or messages would otherwise crash the PDF or inject markup."""
    return escape("" if x is None else str(x))


# Spreadsheet apps run a cell that starts with these as a formula ("CSV injection").
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def csv_cell(v):
    """Neutralize text cells that a spreadsheet would treat as a formula. Numbers are left alone,
    so negative returns like -0.031 stay numeric."""
    if isinstance(v, str) and v.startswith(_FORMULA_START):
        return "'" + v
    return v


def pct(x, d=2):
    return "n/a" if x is None else f"{x * 100:.{d}f}%"


def inr(x):
    return "n/a" if x is None else f"Rs {x:,.0f}"


def _table(rows, widths=None, header=True):
    t = Table(rows, colWidths=widths, hAlign="LEFT")
    style = [("FONT", (0, 0), (-1, -1), "Helvetica", 8.5), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
             ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#dddbe8")),
             ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]
    if header:
        style += [("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8.5), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#efedfb"))]
    t.setStyle(TableStyle(style))
    return t


def _value_chart(result, width=170 * mm, height=55 * mm):
    vals = [v for v in result["value_history"]["values"] if v is not None]
    d = Drawing(width, height)
    if len(vals) < 2:
        return d
    step = max(1, len(vals) // 300)
    pts = [(i, v) for i, v in enumerate(vals[::step])]
    lp = LinePlot()
    lp.x, lp.y, lp.width, lp.height = 30, 15, width - 40, height - 25
    lp.data = [pts]
    lp.lines[0].strokeColor = VIOLET
    lp.lines[0].strokeWidth = 1.4
    lp.xValueAxis.visibleLabels = False
    lp.yValueAxis.labelTextFormat = lambda v: f"{v / 1e5:.1f}L"
    lp.yValueAxis.labels.fontSize = 7
    d.add(lp)
    d.add(String(30, 2, f"{result['value_history']['dates'][0]}  to  {result['value_history']['dates'][-1]}", fontSize=7, fillColor=MUTED))
    return d


def build_pdf(result: dict) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
                            title=f"Risk report - {result['portfolio']['name']}")   # PDF metadata, not parsed as markup
    ss = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=ss["Title"], alignment=0, fontSize=18, textColor=INK, spaceAfter=4)
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], fontSize=12, textColor=INK, spaceBefore=10, spaceAfter=4)
    body = ParagraphStyle("b", parent=ss["BodyText"], fontSize=9, leading=12.5)
    small = ParagraphStyle("s", parent=body, fontSize=7.5, textColor=MUTED)
    warn = ParagraphStyle("w", parent=body, textColor=colors.HexColor("#b42318"), fontName="Helvetica-Bold")

    m, s, sc = result["metrics"], result["summary"], result["score"]
    story = [Paragraph(f"Portfolio risk report: {esc(result['portfolio']['name'])}", h1),
             Paragraph(f"Generated {result['generated_at'][:16].replace('T', ' ')} UTC. Analysis period {m['start']} to {m['end']} "
                       f"({m['observations']} trading days). Prices converted to INR.", small)]
    if result.get("is_demo"):
        story.append(Spacer(1, 4))
        story.append(Paragraph("WARNING: some prices in this report are DEMONSTRATION data because live data could not be downloaded. "
                               "Do not use these numbers for real decisions.", warn))
    story += [Paragraph("Summary", h2), _table([
        ["Portfolio value", inr(s["total_value"]), "Risk score", f"{sc['score']} / 100 ({sc['category']} risk)" if sc["score"] is not None else "n/a"],
        ["Annualized volatility", pct(m["volatility"]), "Maximum drawdown", pct(m["max_drawdown"])],
        ["95% one-day VaR", pct(m["var95"]), "95% CVaR (expected shortfall)", pct(m["cvar95"])],
        ["Beta vs Nifty 50", "n/a" if m["beta"] is None else f"{m['beta']:.2f}", "Return over period", pct(m["cumulative_return"])],
    ], [42 * mm, 40 * mm, 50 * mm, 42 * mm], header=False), Spacer(1, 6), _value_chart(result)]

    story.append(Paragraph("Why the score is what it is", h2))
    rows = [["Component", "Value", "Sub-score", "Weight used", "Points"]]
    for c in sc["components"]:
        rows.append([c["label"], pct(c["value"]) if c["available"] else "not available",
                     f"{c['sub_score']:.0f}" if c["available"] else "-", f"{c['effective_weight'] * 100:.0f}%",
                     f"{c['contribution']:.1f}" if c["available"] else "-"])
    story.append(_table(rows, [55 * mm, 30 * mm, 25 * mm, 30 * mm, 25 * mm]))
    for r in sc.get("reasons", []):
        story.append(Paragraph("- " + esc(r), body))
    if sc.get("note"):
        story.append(Paragraph(esc(sc["note"]), small))

    story.append(Paragraph("Holdings", h2))
    rows = [["Symbol", "Name", "Qty", "Price", "Value", "Weight", "P/L"]]
    for h in result["holdings"]:
        rows.append([h["ticker"], (h["name"] or "")[:28], f"{h['quantity']:,.2f}", inr(h["price"]), inr(h["value"]), pct(h["weight"], 1), pct(h["pl_pct"], 1)])
    story.append(_table(rows, [26 * mm, 50 * mm, 18 * mm, 22 * mm, 24 * mm, 16 * mm, 18 * mm]))

    story.append(Paragraph("Risk by asset", h2))
    rows = [["Symbol", "Volatility", "Max DD", "VaR 95%", "CVaR 95%", "Beta", "Risk share"]]
    for a in result["assets"]:
        rows.append([a["ticker"], pct(a["volatility"], 1), pct(a["max_drawdown"], 1), pct(a["var95"]), pct(a["cvar95"]),
                     "n/a" if a["beta"] is None else f"{a['beta']:.2f}", pct(a["risk_contribution"], 1)])
    story.append(_table(rows))

    story.append(Paragraph("Forecasts (experimental)", h2))
    g, dp = result["garch"], result["drop"]
    if g.get("available"):
        story.append(Paragraph(f"GARCH(1,1) expects daily volatility of {pct(g['forecast'][0]['daily_vol'])} tomorrow and "
                               f"{pct(g['five_day_vol'])} over the next 5 days. Persistence (alpha + beta) = {g['params']['persistence']:.3f}.", body))
    else:
        story.append(Paragraph(f"GARCH not available: {esc(g.get('reason'))}", body))
    if dp.get("available"):
        ev = dp["evaluation"]
        story.append(Paragraph(f"5-day drop probability: {pct(dp['probability'], 1)} for the target \"{esc(dp['target'])}\" "
                               f"(historical frequency {pct(dp['historical_frequency'], 1)}). Test-period Brier score "
                               f"{ev.get('brier_score', float('nan')):.3f} vs {ev.get('brier_baseline', float('nan')):.3f} for always predicting the base rate.", body))
    else:
        story.append(Paragraph(f"Drop probability not available: {esc(dp.get('reason'))}", body))

    story.append(Paragraph("Recent unusual movements", h2))
    rows = [["Date", "Symbol", "Return", "Method", "Severity"]]
    for a in result["anomalies"][:15]:
        rows.append([a["date"], a["symbol"], pct(a["return"]), a["method"], a["severity"]])
    story.append(_table(rows) if len(rows) > 1 else Paragraph("None detected.", body))

    story.append(Paragraph("Alerts and observations", h2))
    for al in result["alerts"]:
        story.append(Paragraph(f"<b>{esc(al['title'])}.</b> {esc(al['message'])} <i>{esc(al['tip'])}</i>", body))
    story += [Spacer(1, 10), Paragraph("This report describes historical risk for education. It is not financial advice and does not "
                                       "predict future prices. Forecasts are statistical estimates with large uncertainty.", small)]
    doc.build(story)
    return buf.getvalue()


def build_csv(result: dict, kind: str) -> str:
    out = io.StringIO()
    raw = csv.writer(out)

    class _Safe:                       # every row goes through csv_cell()
        @staticmethod
        def writerow(row):
            raw.writerow([csv_cell(v) for v in row])
    w = _Safe
    if kind == "holdings":
        w.writerow(["ticker", "name", "currency", "quantity", "price_inr", "value_inr", "cost_inr", "pl_inr", "weight", "day_change"])
        for h in result["holdings"]:
            w.writerow([h["ticker"], h["name"], h["currency"], h["quantity"], round(h["price"], 4), round(h["value"], 2),
                        round(h["cost"], 2), round(h["pl"], 2), round(h["weight"], 6), h["day_change"]])
    elif kind == "metrics":
        w.writerow(["ticker", "weight", "volatility", "max_drawdown", "var95", "cvar95", "beta", "risk_contribution", "cumulative_return"])
        m = result["metrics"]
        w.writerow(["PORTFOLIO", 1, m["volatility"], m["max_drawdown"], m["var95"], m["cvar95"], m["beta"], 1, m["cumulative_return"]])
        for a in result["assets"]:
            w.writerow([a["ticker"], a["weight"], a["volatility"], a["max_drawdown"], a["var95"], a["cvar95"], a["beta"], a["risk_contribution"], a["cumulative_return"]])
    elif kind == "anomalies":
        w.writerow(["date", "symbol", "return", "zscore", "method", "direction", "severity", "explanation"])
        for a in result["anomalies"]:
            w.writerow([a["date"], a["symbol"], a["return"], round(a["zscore"], 3), a["method"], a["direction"], a["severity"], a["explanation"]])
    elif kind == "prices":
        tick = list(result["asset_prices"])
        w.writerow(["date"] + tick + ["portfolio_value"])
        for i, d in enumerate(result["asset_dates"]):
            w.writerow([d] + [result["asset_prices"][t][i] for t in tick] + [result["value_history"]["values"][i]])
    else:
        raise ValueError("Unknown export type")
    return out.getvalue()

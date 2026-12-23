from __future__ import annotations

import html
import io
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Image,
    KeepInFrame,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


ROOT = Path(__file__).resolve().parent
OUT = ROOT / "outputs"
PDF_PATH = OUT / "report.pdf"
PAGE_SIZE = landscape(A4)

font_path = Path(matplotlib.get_data_path()) / "fonts" / "ttf" / "DejaVuSans.ttf"
bold_font_path = Path(matplotlib.get_data_path()) / "fonts" / "ttf" / "DejaVuSans-Bold.ttf"
pdfmetrics.registerFont(TTFont("DejaVu", str(font_path)))
pdfmetrics.registerFont(TTFont("DejaVu-Bold", str(bold_font_path)))

styles = getSampleStyleSheet()
styles.add(ParagraphStyle(
    name="MainTitle", parent=styles["Title"], fontName="DejaVu-Bold", fontSize=21,
    leading=26, alignment=TA_CENTER, spaceAfter=8,
))
styles.add(ParagraphStyle(
    name="SubTitle", parent=styles["Normal"], fontName="DejaVu", fontSize=9,
    leading=13, alignment=TA_CENTER, textColor=colors.HexColor("#52627c"), spaceAfter=18,
))
styles.add(ParagraphStyle(
    name="Section", parent=styles["Heading2"], fontName="DejaVu-Bold",
    fontSize=13, leading=17, textColor=colors.HexColor("#12305b"),
    spaceBefore=10, spaceAfter=6, keepWithNext=True,
))
styles.add(ParagraphStyle(
    name="BodyD", parent=styles["BodyText"], fontName="DejaVu", fontSize=8.5,
    leading=12, spaceAfter=5,
))
styles.add(ParagraphStyle(
    name="SmallD", parent=styles["BodyText"], fontName="DejaVu", fontSize=6.8,
    leading=9, spaceAfter=1,
))
styles.add(ParagraphStyle(
    name="CellD", parent=styles["BodyText"], fontName="DejaVu", fontSize=7.0,
    leading=9,
))
styles.add(ParagraphStyle(
    name="CellHeadD", parent=styles["BodyText"], fontName="DejaVu-Bold", fontSize=7.0,
    leading=9, textColor=colors.white,
))
styles.add(ParagraphStyle(
    name="CodeD", parent=styles["Code"], fontName="DejaVu", fontSize=6.2,
    leading=8, wordWrap="CJK",
))


def p(value: object, style: str = "CellD") -> Paragraph:
    escaped = html.escape("" if pd.isna(value) else str(value)).replace("\n", "<br/>")
    return Paragraph(escaped, styles[style])


def make_table(frame: pd.DataFrame, columns: list[str], widths: list[float]) -> Table:
    rows = [[p(column, "CellHeadD") for column in columns]]
    for record in frame[columns].itertuples(index=False, name=None):
        rows.append([p(value) for value in record])
    table = Table(rows, colWidths=widths, repeatRows=1, hAlign="LEFT")
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#14274a")),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#d7dfea")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f4f7fb")]),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    return table


def chart_image(kind: str) -> Image:
    fig, ax = plt.subplots(figsize=(7.2, 3.1), dpi=150)
    if kind == "city":
        city = pd.read_csv(OUT / "night_margin_by_city.csv").sort_values("cm_per_night_order")
        ax.bar(city["city"], city["cm_per_night_order"], color=["#ff6b35", "#ff9b62", "#62a7df", "#2c7fb8"])
        ax.axhline(0, color="#283449", lw=0.8)
        ax.set_title("Night contribution margin per order by city")
        ax.set_ylabel("INR per night order")
        ax.tick_params(axis="x", rotation=10)
    elif kind == "forecast":
        frame = pd.read_csv(OUT / "night_demand_forecast.csv", parse_dates=["date"])
        ax.fill_between(frame["date"], frame["lower_95_rough"], frame["upper_95_rough"], color="#75b7e5", alpha=0.3, label="Rough range")
        ax.plot(frame["date"], frame["predicted_night_orders"], color="#1463a5", lw=2, label="Weekday baseline")
        ax.set_title("Night order forecast: 23 Nov–20 Dec 2026")
        ax.set_ylabel("Orders per day")
        ax.legend(frameon=False)
    elif kind == "experiment":
        frame = pd.read_csv(OUT / "weekly_experiment.csv")
        frame = frame.drop_duplicates("week").sort_values("week")
        ax.plot(frame["week"], frame["night_orders_lift_pct"], marker="o", color="#ef6c35")
        ax.axhline(0, color="#283449", lw=0.8)
        ax.set_title("Free-delivery night-order lift by launch week")
        ax.set_xlabel("Launch week")
        ax.set_ylabel("Relative lift (%)")
    fig.tight_layout()
    stream = io.BytesIO()
    fig.savefig(stream, format="png", bbox_inches="tight")
    plt.close(fig)
    stream.seek(0)
    return Image(stream, width=175 * mm, height=75 * mm)


def footer(canvas, doc) -> None:
    canvas.saveState()
    canvas.setFont("DejaVu", 7)
    canvas.setFillColor(colors.HexColor("#68758a"))
    canvas.drawString(18 * mm, 10 * mm, "Zippto Night Owl | Data Analyst (Gen AI) Build")
    canvas.drawRightString(PAGE_SIZE[0] - 18 * mm, 10 * mm, f"Page {doc.page}")
    canvas.restoreState()


answers = pd.read_csv(OUT / "answers.csv")
quality = pd.read_csv(OUT / "data_quality.csv")
margin = pd.read_csv(OUT / "margin_breakdown.csv")
city = pd.read_csv(OUT / "city_decision_scenario.csv")
experiment = pd.read_csv(OUT / "experiment_summary.csv")
day_compare = pd.read_csv(OUT / "daytime_by_night_user.csv")
backtest = pd.read_csv(OUT / "forecast_backtest.csv")

story = [
    Paragraph("Zippto Night Owl", styles["MainTitle"]),
    Paragraph("Night unit economics, delivery-fee experiment, data quality, and a four-week demand forecast", styles["SubTitle"]),
    Paragraph("Executive summary", styles["Section"]),
    p("Cleaned delivered orders: 316,981. Since launch, night orders are 16.89% of delivered orders. Night contribution margin is −₹21.52/order after all enabled-store-night costs, including zero-order store-nights; day margin is +₹97.17/order. Free delivery lifts night frequency by 14.85% but lowers contribution margin per assigned user by ₹7.26.", "BodyD"),
    Paragraph("The 12 business questions", styles["Section"]),
    make_table(answers[["measure", "answer"]].rename(columns={"measure": "Question", "answer": "Answer"}),
               ["Question", "Answer"], [63 * mm, 112 * mm]),
    Spacer(1, 6),
    Paragraph("Data quality audit", styles["Section"]),
    make_table(quality, ["issue", "before_count", "after_count", "fix"], [39 * mm, 20 * mm, 20 * mm, 96 * mm]),
    PageBreak(),
    Paragraph("Unit economics and city decisions", styles["Section"]),
    p("Revenue uses 22% of GMV after discounts plus delivery fees. Rider and packaging costs are deducted. Contribution margin excludes refunds because no refund recovery or reverse-logistics cost was supplied; refunded GMV is included in net GMV and refund rates.", "BodyD"),
    make_table(margin, ["segment", "orders", "gmv", "discounts", "net_revenue", "rider_cost", "packaging_cost", "night_store_cost", "contribution_margin", "margin_per_order"],
               [17*mm, 15*mm, 20*mm, 20*mm, 22*mm, 18*mm, 20*mm, 21*mm, 23*mm, 20*mm]),
    Spacer(1, 5),
    chart_image("city"),
    make_table(city, ["city", "orders", "night_store_cost", "cm_per_night_order", "decision_scenario"],
               [22*mm, 18*mm, 25*mm, 23*mm, 108*mm]),
    Paragraph("Experiment readout", styles["Section"]),
    make_table(experiment, ["metric", "free_value", "control_value", "difference_free_minus_control", "ci95_low", "ci95_high", "welch_p_value"],
               [55*mm, 21*mm, 21*mm, 29*mm, 20*mm, 20*mm, 18*mm]),
    Spacer(1, 5),
    chart_image("experiment"),
    Paragraph("Bonus analysis", styles["Section"]),
    make_table(day_compare, ["period", "night_users_day_orders_per_user", "no_night_users_day_orders_per_user", "difference", "ci95_low", "ci95_high", "welch_p_value"],
               [22*mm, 31*mm, 34*mm, 22*mm, 21*mm, 21*mm, 19*mm]),
    p("Daytime order frequency is a descriptive comparison of customers grouped by observed night-order status; it does not establish a causal effect.", "SmallD"),
    Paragraph("Forecast backtest", styles["Section"]),
    p(
        f"Fit weekday means on launch weeks 1–6 and held out weeks 7–8. MAE: {backtest['error_actual_minus_predicted'].abs().mean():.1f} orders/day; "
        f"RMSE: {(backtest['error_actual_minus_predicted'].pow(2).mean() ** 0.5):.1f}. "
        "The forecast range is based on holdout error and assumes the recent weekday pattern continues.",
        "BodyD",
    ),
    chart_image("forecast"),
    PageBreak(),
]

memo = (ROOT / "cfo_memo.md").read_text(encoding="utf-8").splitlines()
memo_story = []
memo_rows = []

def append_memo_table(rows):
    table_rows = [
        [Paragraph(html.escape(cell), styles["CellHeadD"] if row_index == 0 else styles["CellD"]) for cell in row]
        for row_index, row in enumerate(rows)
    ]
    table = Table(table_rows, colWidths=[39 * mm, 34 * mm, 117 * mm], repeatRows=1, hAlign="LEFT")
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#14274a")),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#d7dfea")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f4f7fb")]),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    memo_story.append(table)

for line in memo:
    stripped = line.strip()
    if not stripped:
        if memo_rows:
            append_memo_table(memo_rows)
            memo_rows = []
        memo_story.append(Spacer(1, 3))
    elif stripped.startswith("# "):
        if memo_rows:
            append_memo_table(memo_rows)
            memo_rows = []
        memo_story.append(Paragraph(html.escape(stripped[2:]), styles["Section"]))
    elif stripped.startswith("## "):
        if memo_rows:
            append_memo_table(memo_rows)
            memo_rows = []
        memo_story.append(Paragraph(html.escape(stripped[3:]), styles["Heading3"]))
    elif stripped.startswith("|"):
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if cells and all(set(cell) <= set("-: ") for cell in cells):
            continue
        memo_rows.append(cells)
    else:
        if memo_rows:
            append_memo_table(memo_rows)
            memo_rows = []
        clean = re.sub(r"\*\*(.*?)\*\*", r"<b>\1</b>", html.escape(stripped))
        memo_story.append(Paragraph(clean, styles["BodyD"]))
if memo_rows:
    append_memo_table(memo_rows)
story.append(KeepInFrame(261 * mm, 177 * mm, memo_story, mode="shrink"))

story.append(PageBreak())
story.append(Paragraph("SQL appendix", styles["Section"]))
story.append(p("These are the executable DuckDB queries run by run_sql.py after 00_staging.sql creates the cleaned views.", "BodyD"))
sql_source = (ROOT / "answer_queries.sql").read_text(encoding="utf-8")
parts = re.split(r"(?m)^-- Q(\d+)\s*$", sql_source)
for i in range(1, len(parts), 2):
    number = int(parts[i])
    sql = re.sub(r"(?m)^--.*$", "", parts[i + 1]).strip()
    story.append(KeepTogether([
        Paragraph(f"Q{number}", styles["Heading3"]),
        Paragraph(html.escape(sql).replace("\n", "<br/>"), styles["CodeD"]),
        Spacer(1, 5),
    ]))

for section_name in ("ai_judgment.md",):
    story.append(PageBreak())
    for line in (ROOT / section_name).read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped:
            story.append(Spacer(1, 3))
        elif stripped.startswith("# "):
            story.append(Paragraph(html.escape(stripped[2:]), styles["Section"]))
        else:
            clean = re.sub(r"\*\*(.*?)\*\*", r"<b>\1</b>", html.escape(stripped))
            story.append(Paragraph(clean, styles["BodyD"]))

doc = SimpleDocTemplate(
    str(PDF_PATH), pagesize=PAGE_SIZE, rightMargin=18*mm, leftMargin=18*mm,
    topMargin=15*mm, bottomMargin=18*mm, title="Zippto Night Owl Analysis",
    author="Zippto Night Owl Data Analyst Build",
)
doc.build(story, onFirstPage=footer, onLaterPages=footer)
print(f"Created {PDF_PATH} ({PDF_PATH.stat().st_size:,} bytes)")


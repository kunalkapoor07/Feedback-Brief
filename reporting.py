"""Non-persistent exports with spreadsheet formula injection protection."""
from io import BytesIO
import re
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle


def safe_cell(value):
    if isinstance(value, str) and re.match(r"^[\s\uFEFF]*[=+\-@\uFF1D\uFF0B\uFF0D\uFF20]|^[\t\r\n]", value):
        return "'" + value
    return value


def xlsx_report(analysis):
    book = Workbook()
    sheet = book.active
    sheet.title = "Summary"
    sheet.append(["Metric", "Value"])
    sheet.append(["Total feedback", analysis["total"]])
    for label, count in analysis["sentiment"].items():
        sheet.append([label.title(), count])
    if analysis.get("rating"):
        sheet.append(["Average rating", analysis["rating"]["average"]])
    sheet.append(["Coverage", "All records in selected scope; heuristic labels"])
    themes = book.create_sheet("Themes")
    themes.append(["Theme", "Records", "Users", "Positive", "Negative", "Neutral", "Mixed", "Priority score", "Priority", "Evidence IDs"])
    for row in analysis["themes"]:
        themes.append([safe_cell(row["name"]), row["count"], row["users"], row["positive"], row["negative"],
                       row["neutral"], row["mixed"], row["priority_score"], row["priority"],
                       safe_cell(", ".join(row["citations"]))])
    record = book.create_sheet("Records")
    record.append(["Record ID", "Topic", "Team", "Sentiment", "Theme", "Priority score", "Original feedback", "Rating", "Date"])
    for row in analysis["records"]:
        record.append([safe_cell(row.get(key, "")) for key in ("id", "topic", "team", "sentiment", "theme", "priority_score", "text", "rating", "date")])
    if analysis.get("trend"):
        trend = book.create_sheet("Trend")
        trend.append(["Period", "Records", "Positive", "Negative", "Neutral", "Mixed", "Average rating"])
        for row in analysis["trend"]["periods"]:
            trend.append([row[key] for key in ("period", "count", "positive", "negative", "neutral", "mixed", "average_rating")])
    for tab in book:
        tab.freeze_panes = "A2"
        tab.auto_filter.ref = tab.dimensions
        for cell in tab[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="244FBA")
            cell.alignment = Alignment(wrap_text=True)
        for i, column in enumerate(tab.columns, 1):
            tab.column_dimensions[get_column_letter(i)].width = min(48, max(14, max(len(str(c.value or "")) for c in column) + 3))
    result = BytesIO()
    book.save(result)
    return result.getvalue()


def pdf_report(analysis):
    result = BytesIO()
    doc = SimpleDocTemplate(result, pagesize=A4, rightMargin=42, leftMargin=42, topMargin=40, bottomMargin=40,
                            title="Feedback Brief Analytics")
    styles = getSampleStyleSheet()
    title = styles["Title"]
    title.textColor = colors.HexColor("#244FBA")
    normal = styles["BodyText"]
    story = [Paragraph("Feedback Brief · Analytics report", title),
             Paragraph("All records in the selected scope. Sentiment and priority labels are transparent heuristic estimates, not verified customer intent.", normal),
             Spacer(1, 12)]
    rows = [["Total feedback", str(analysis["total"])]] + [
        [label.title(), str(count)] for label, count in analysis["sentiment"].items()]
    if analysis.get("rating"):
        rows.append(["Average rating", str(analysis["rating"]["average"])])
    table = Table(rows, colWidths=[260, 160])
    table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EAF0FF")),
                               ("GRID", (0, 0), (-1, -1), .3, colors.HexColor("#CCD7E5")),
                               ("VALIGN", (0, 0), (-1, -1), "TOP"), ("PADDING", (0, 0), (-1, -1), 8)]))
    story += [table, Spacer(1, 16), Paragraph("Theme priorities", styles["Heading2"])]
    for row in analysis["themes"]:
        story += [Paragraph(escape(str(row["name"])) + " · " + escape(str(row["priority"])), styles["Heading3"]),
                  Paragraph(f"Records: {row['count']} · Negative: {row['negative']} · Priority score: {row['priority_score']}", normal),
                  Paragraph("Evidence IDs: " + escape(", ".join(row["citations"])), normal), Spacer(1, 8)]
    doc.build(story)
    return result.getvalue()

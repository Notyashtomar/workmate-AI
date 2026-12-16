"""Excel and PDF deliverables built only from tool results."""

from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

INK = "1F4B46"
HEADER_FILL = PatternFill("solid", fgColor=INK)
HEADER_FONT = Font(color="FFFFFF", bold=True, name="Calibri", size=11)
TITLE_FONT = Font(color=INK, bold=True, name="Calibri", size=16)


def _safe_sheet(name: str, used: set[str]) -> str:
    cleaned = "".join(character if character.isalnum() or character in " -" else " " for character in name).strip() or "Sheet"
    cleaned = cleaned[:31]
    candidate = cleaned
    counter = 2
    while candidate in used:
        suffix = f" {counter}"
        candidate = f"{cleaned[:31 - len(suffix)]}{suffix}"
        counter += 1
    used.add(candidate)
    return candidate


def write_excel(path: Path, title: str, sections: list[dict]) -> None:
    workbook = Workbook()
    summary = workbook.active
    summary.title = "Summary"
    summary["A1"] = title
    summary["A1"].font = TITLE_FONT
    summary.merge_cells("A1:D1")
    row_index = 3
    for section in sections:
        summary.cell(row_index, 1, section.get("title") or "Section").font = Font(bold=True, color=INK)
        row_index += 1
        for item in section.get("metrics") or []:
            summary.cell(row_index, 1, str(item.get("label", "")))
            value = item.get("value")
            unit = item.get("unit") or ""
            summary.cell(row_index, 2, value if not isinstance(value, str) else f"{value}{unit}" if False else f"{value}{(' ' + unit) if unit else ''}")
            row_index += 1
        narrative = section.get("narrative")
        if narrative:
            summary.cell(row_index, 1, narrative[:2000])
            summary.cell(row_index, 1).alignment = Alignment(wrap_text=True)
            row_index += 2
        else:
            row_index += 1
    summary.column_dimensions["A"].width = 42
    summary.column_dimensions["B"].width = 28
    used = {"Summary"}
    chart_anchor_used = False
    for section in sections:
        for grid in section.get("tables") or []:
            rows = grid.get("rows") or []
            columns = grid.get("columns") or (list(rows[0].keys()) if rows else [])
            if not columns:
                continue
            sheet = workbook.create_sheet(_safe_sheet(grid.get("title") or "Table", used))
            for column_index, name in enumerate(columns, start=1):
                cell = sheet.cell(1, column_index, str(name))
                cell.fill = HEADER_FILL
                cell.font = HEADER_FONT
            for row_number, record in enumerate(rows, start=2):
                for column_index, name in enumerate(columns, start=1):
                    sheet.cell(row_number, column_index, record.get(name))
            for column_index in range(1, len(columns) + 1):
                sheet.column_dimensions[get_column_letter(column_index)].width = 22
            sheet.auto_filter.ref = sheet.dimensions
            sheet.freeze_panes = "A2"
            numeric_column = next((index for index, name in enumerate(columns, start=1) if rows and isinstance(rows[0].get(name), (int, float))), None)
            if numeric_column and len(rows) > 1 and not chart_anchor_used:
                chart = BarChart()
                chart.type = "col"
                chart.title = grid.get("title") or title
                chart.y_axis.title = None
                data = Reference(sheet, min_col=numeric_column, min_row=1, max_row=min(len(rows) + 1, 13))
                categories = Reference(sheet, min_col=1, min_row=2, max_row=min(len(rows) + 1, 13))
                chart.add_data(data, titles_from_data=True)
                chart.set_categories(categories)
                chart.shape = 4
                chart.legend = None
                sheet.add_chart(chart, "E2")
                chart_anchor_used = True
    method = workbook.create_sheet("Methodology")
    method["A1"] = "Methodology and assumptions"
    method["A1"].font = TITLE_FONT
    line = 3
    for section in sections:
        for note in (section.get("methodology") or []) + (section.get("assumptions") or []) + (section.get("warnings") or []):
            method.cell(line, 1, f"{section.get('title', '')}: {note}")
            line += 1
    method.column_dimensions["A"].width = 120
    path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)


def _pdf_chart(chart: dict) -> Drawing | None:
    points = [point for point in chart.get("points") or [] if isinstance(point.get("value"), (int, float))][:12]
    if not points:
        return None
    drawing = Drawing(460, 180)
    plot = VerticalBarChart()
    plot.x = 40
    plot.y = 30
    plot.height = 120
    plot.width = 400
    plot.data = [[float(point["value"]) for point in points]]
    plot.categoryAxis.categoryNames = [str(point["label"])[:12] for point in points]
    plot.categoryAxis.labels.angle = 30
    plot.categoryAxis.labels.fontSize = 7
    plot.bars[0].fillColor = colors.HexColor("#1F4B46")
    plot.valueAxis.valueMin = min(0, min(point["value"] for point in points))
    drawing.add(plot)
    return drawing


def write_pdf(path: Path, title: str, sections: list[dict], organisation_name: str) -> None:
    styles = getSampleStyleSheet()
    heading = ParagraphStyle("WorkmateHeading", parent=styles["Heading2"], textColor=colors.HexColor("#1F4B46"), spaceBefore=8, spaceAfter=4)
    body = ParagraphStyle("WorkmateBody", parent=styles["BodyText"], fontSize=9, leading=12)
    story = [
        Paragraph(organisation_name, styles["Italic"]),
        Paragraph(title, styles["Title"]),
        Spacer(1, 4 * mm),
    ]
    for section in sections:
        story.append(Paragraph(section.get("title") or "Section", heading))
        if section.get("narrative"):
            story.append(Paragraph(str(section["narrative"]).replace("\n", "<br/>")[:4000], body))
        metrics = section.get("metrics") or []
        if metrics:
            data = [["Measure", "Value"]] + [[str(item.get("label")), f"{item.get('value')} {item.get('unit') or ''}".strip()] for item in metrics[:12]]
            grid = Table(data, colWidths=[90 * mm, 70 * mm])
            grid.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F4B46")),
                        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                        ("FONTNAME", (0, 0), (-1, 0), "Times-Bold"),
                        ("FONTSIZE", (0, 0), (-1, -1), 8),
                        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#D9D9D4")),
                        ("BACKGROUND", (0, 1), (-1, -1), colors.HexColor("#F7F7F5")),
                        ("LEFTPADDING", (0, 0), (-1, -1), 4),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                        ("TOPPADDING", (0, 0), (-1, -1), 3),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                    ]
                )
            )
            story.append(Spacer(1, 2 * mm))
            story.append(grid)
        for chart in (section.get("charts") or [])[:1]:
            drawing = _pdf_chart(chart)
            if drawing:
                story.append(Spacer(1, 3 * mm))
                story.append(Paragraph(str(chart.get("title") or "Chart"), body))
                story.append(drawing)
        for note in (section.get("warnings") or [])[:6]:
            story.append(Paragraph(f"Note: {note}", body))
        for source in (section.get("sources") or [])[:8]:
            story.append(Paragraph(f"Source: {source.get('title', '')} — {source.get('url', '')}", body))
    path.parent.mkdir(parents=True, exist_ok=True)
    document = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=16 * mm, bottomMargin=16 * mm, title=title)
    document.build(story)

from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


MONTHS = (
    "janeiro", "fevereiro", "março", "abril", "maio", "junho",
    "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
)


def duration_text(seconds):
    hours, remainder = divmod(seconds, 3600)
    minutes = remainder // 60
    return f"{hours:02d}:{minutes:02d}"


def total_charge(activities, hourly_rate):
    return sum(
        (_activity_charge(activity["worked_seconds"], hourly_rate) for activity in activities),
        Decimal("0.00"),
    )


def export_excel(path, year, month, activities, hourly_rate, profile=None, exported_at=None):
    profile = profile or {}
    exported_at = exported_at or datetime.now().astimezone()
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Memória de cálculo"
    sheet.merge_cells("A1:G1")
    sheet["A1"] = "MEMÓRIA DE CÁLCULO | OLIEPLAN"
    sheet["A1"].font = Font(name="Aptos Display", size=18, bold=True, color="FFFFFF")
    sheet["A1"].fill = PatternFill("solid", fgColor="173B3F")
    sheet["A1"].alignment = Alignment(vertical="center")
    sheet.row_dimensions[1].height = 34
    sheet.merge_cells("A2:G2")
    sheet["A2"] = f"DETALHAMENTO DE HORAS — {MONTHS[month - 1].upper()} DE {year}"
    sheet["A2"].font = Font(size=12, bold=True, color="173B3F")
    sheet["A2"].alignment = Alignment(vertical="center")

    profile_rows = (
        (
            "Prestador / MEI", profile.get("provider_name", ""),
            "CPF/CNPJ do prestador", profile.get("provider_document", ""),
        ),
        (
            "Empresa contratante", profile.get("company_name", ""),
            "CNPJ da contratante", profile.get("company_document", ""),
        ),
        (
            "Colaborador", profile.get("collaborator_name", ""),
            "Data de exportação", exported_at.astimezone().strftime("%d/%m/%Y %H:%M"),
        ),
    )
    for row_number, values in enumerate(profile_rows, start=4):
        sheet.cell(row_number, 1, values[0])
        sheet.cell(row_number, 2, values[1] or "—")
        sheet.merge_cells(start_row=row_number, start_column=2, end_row=row_number, end_column=3)
        sheet.cell(row_number, 4, values[2])
        sheet.cell(row_number, 5, values[3] or "—")
        sheet.merge_cells(start_row=row_number, start_column=5, end_row=row_number, end_column=7)
        for column in (1, 4):
            sheet.cell(row_number, column).font = Font(bold=True, color="385351")

    sheet.merge_cells("A7:G7")
    sheet["A7"] = "Cálculo: valor da atividade = horas trabalhadas × valor por hora."
    sheet["A7"].font = Font(italic=True, color="54716D")

    header_row = 9
    for column, title in enumerate(
        [
            "Início", "Término", "Duração", "Atividade / descrição",
            "Observações", "Valor por hora", "Valor calculado",
        ],
        start=1,
    ):
        cell = sheet.cell(header_row, column, title)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="173B3F")
        cell.alignment = Alignment(vertical="center")
    sheet.row_dimensions[header_row].height = 24

    total_seconds = 0
    for row_number, activity in enumerate(activities, start=header_row + 1):
        worked_seconds = activity["worked_seconds"]
        total_seconds += worked_seconds
        calculated_value = _activity_charge(worked_seconds, hourly_rate)
        values = (
            _excel_datetime(activity["report_started_at"]),
            _excel_datetime(activity["report_ended_at"]),
            worked_seconds / 86400,
            activity["description"],
            activity["observations"],
            float(hourly_rate),
            float(calculated_value),
        )
        for column, value in enumerate(values, start=1):
            cell = sheet.cell(
                row_number,
                column,
                value if value is not None else "",
            )
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            if column in (1, 2):
                cell.number_format = "dd/mm/yyyy hh:mm"
            elif column == 3:
                cell.number_format = "[h]:mm"
            elif column in (6, 7):
                cell.number_format = '"R$" #,##0.00'
            if row_number % 2 == 0:
                cell.fill = PatternFill("solid", fgColor="F3F7F6")

    summary_row = header_row + len(activities) + 2
    total_value = total_charge(activities, hourly_rate)
    sheet.merge_cells(start_row=summary_row, start_column=1, end_row=summary_row, end_column=2)
    sheet.cell(summary_row, 1, "Total de horas trabalhadas")
    sheet.cell(summary_row, 3, total_seconds / 86400)
    sheet.cell(summary_row, 3).number_format = "[h]:mm"
    sheet.merge_cells(start_row=summary_row, start_column=4, end_row=summary_row, end_column=6)
    sheet.cell(summary_row, 4, "Total a receber")
    sheet.cell(
        summary_row,
        7,
        float(total_value),
    )
    sheet.cell(summary_row, 7).number_format = '"R$" #,##0.00'
    for cell in sheet[summary_row]:
        cell.font = Font(bold=True, color="173B3F")
        cell.fill = PatternFill("solid", fgColor="E5EFEC")
    sheet.merge_cells(start_row=summary_row + 1, start_column=1, end_row=summary_row + 1, end_column=7)
    sheet.cell(
        summary_row + 1,
        1,
        "Os horários e a duração consideram somente o período trabalhado dentro do mês selecionado.",
    )
    sheet.cell(summary_row + 1, 1).font = Font(italic=True, color="54716D")

    widths = {"A": 22, "B": 22, "C": 14, "D": 38, "E": 42, "F": 18, "G": 20}
    for column, width in widths.items():
        sheet.column_dimensions[column].width = width
    for row in sheet.iter_rows(min_row=1, max_row=summary_row + 1):
        for cell in row:
            if cell.value is not None and cell.alignment.vertical is None:
                cell.alignment = Alignment(vertical="top", wrap_text=True)
    sheet.freeze_panes = f"A{header_row + 1}"
    sheet.auto_filter.ref = f"A{header_row}:G{header_row + len(activities)}"
    sheet.sheet_view.showGridLines = False
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.print_title_rows = f"1:{header_row}"
    sheet.print_area = f"A1:G{summary_row + 1}"
    workbook.save(Path(path))


def export_pdf(path, year, month, activities, hourly_rate, profile=None, exported_at=None):
    profile = profile or {}
    exported_at = exported_at or datetime.now().astimezone()
    total_seconds = sum(activity["worked_seconds"] for activity in activities)
    total_value = total_charge(activities, hourly_rate)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "ReportTitle", parent=styles["Title"], fontName="Helvetica-Bold",
        fontSize=18, leading=22, textColor=colors.white, alignment=TA_LEFT,
    )
    brand_style = ParagraphStyle(
        "ReportBrand", parent=styles["BodyText"], fontName="Helvetica",
        fontSize=8, leading=10, textColor=colors.HexColor("#D8E9E5"),
    )
    cell_style = ParagraphStyle(
        "Cell", parent=styles["BodyText"], fontName="Helvetica", fontSize=8,
        leading=10, alignment=TA_LEFT,
    )
    label_style = ParagraphStyle(
        "MetaLabel", parent=cell_style, fontName="Helvetica-Bold",
        fontSize=7, textColor=colors.HexColor("#54716D"),
    )
    value_style = ParagraphStyle(
        "MetaValue", parent=cell_style, fontName="Helvetica-Bold",
        fontSize=9, textColor=colors.HexColor("#203536"),
    )
    story = [
        Table(
            [[
                Paragraph("RELATÓRIO DE HORAS TRABALHADAS", title_style)
            ], [
                Paragraph("OLIEPLAN  |  DOCUMENTO PARA CONFERÊNCIA E APROVAÇÃO", brand_style)
            ]],
            colWidths=[landscape(A4)[0] - 24 * mm],
            style=TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#173B3F")),
                    ("LEFTPADDING", (0, 0), (-1, -1), 12),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 12),
                    ("TOPPADDING", (0, 0), (-1, -1), 12),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 12),
                    ("TOPPADDING", (0, 1), (-1, 1), 0),
                ]
            ),
        ),
        Spacer(1, 3 * mm),
        Paragraph(
            f"RELATÓRIO MENSAL — {MONTHS[month - 1].capitalize()} de {year}",
            ParagraphStyle("ReportPeriod", parent=styles["Heading2"], textColor=colors.HexColor("#173B3F")),
        ),
        Paragraph(
            "Documento destinado à conferência das horas e aprovação dos serviços prestados.",
            ParagraphStyle("Purpose", parent=styles["BodyText"], textColor=colors.HexColor("#54716D")),
        ),
        Spacer(1, 2 * mm),
    ]
    metadata = [
        [
            Paragraph(label, label_style),
            Paragraph(_escape(profile.get(field)) or "—", value_style),
            Paragraph(second_label, label_style),
            Paragraph(_escape(profile.get(second_field)) or "—", value_style),
        ]
        for label, field, second_label, second_field in (
            ("Prestador / MEI", "provider_name", "CPF/CNPJ do prestador", "provider_document"),
            ("Empresa contratante", "company_name", "CNPJ da contratante", "company_document"),
        )
    ]
    metadata.append(
        [
            Paragraph("Colaborador", label_style),
            Paragraph(_escape(profile.get("collaborator_name")) or "—", value_style),
            Paragraph("Data de exportação", label_style),
            Paragraph(exported_at.astimezone().strftime("%d/%m/%Y %H:%M"), value_style),
        ]
    )
    metadata_table = Table(metadata, colWidths=[48 * mm, 82 * mm, 48 * mm, 95 * mm])
    metadata_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F3F7F6")),
                ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#D7E0DE")),
                ("INNERGRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#D7E0DE")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.extend(
        [
            metadata_table,
            Spacer(1, 5 * mm),
            Paragraph(
                f"Valor por hora: {_currency_text(hourly_rate)}",
                ParagraphStyle("Rate", parent=styles["BodyText"], textColor=colors.HexColor("#54716D")),
            ),
            Spacer(1, 2 * mm),
        ]
    )
    rows = [["Início", "Fim", "Duração", "Descrição", "Observações"]]
    for activity in activities:
        rows.append(
            [
                _paragraph(_format_datetime(activity["report_started_at"]), cell_style),
                _paragraph(_format_datetime(activity["report_ended_at"]), cell_style),
                duration_text(activity["worked_seconds"]),
                _paragraph(activity["description"], cell_style),
                _paragraph(activity["observations"], cell_style),
            ]
        )
    table = Table(
        rows, colWidths=[40 * mm, 40 * mm, 28 * mm, 75 * mm, 90 * mm],
        repeatRows=1, hAlign="LEFT",
    )
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#173B3F")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#D7E0DE")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3F7F6")]),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.extend(
        [
            table,
            Spacer(1, 5 * mm),
            KeepTogether(
                [
                    Table(
                        [[
                            Paragraph(
                                f"TOTAL DE HORAS<br/><b>{duration_text(total_seconds)}</b>",
                                ParagraphStyle(
                                    "HoursSummary", parent=styles["BodyText"],
                                    alignment=TA_CENTER, fontSize=10,
                                ),
                            ),
                            Paragraph(
                                f"VALOR POR HORA<br/><b>{_currency_text(hourly_rate)}</b>",
                                ParagraphStyle(
                                    "RateSummary", parent=styles["BodyText"],
                                    alignment=TA_CENTER, fontSize=10,
                                ),
                            ),
                            Paragraph(
                                f"TOTAL A RECEBER<br/><b>{_currency_text(total_value)}</b>",
                                ParagraphStyle(
                                    "TotalSummary", parent=styles["BodyText"],
                                    alignment=TA_CENTER, fontSize=12,
                                    textColor=colors.HexColor("#173B3F"),
                                ),
                            ),
                        ]],
                        colWidths=[91 * mm, 91 * mm, 91 * mm],
                        style=TableStyle(
                            [
                                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#E5EFEC")),
                                ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#D7E0DE")),
                                ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#D7E0DE")),
                                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                ("TOPPADDING", (0, 0), (-1, -1), 10),
                                ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
                            ]
                        ),
                    ),
                    Spacer(1, 14 * mm),
                    Table(
                        [
                            ["", ""],
                            ["Prestador de serviços", "Responsável pela aprovação"],
                            ["Data: ____/____/______", "Data: ____/____/______"],
                        ],
                        colWidths=[136 * mm, 136 * mm],
                        rowHeights=[12 * mm, 6 * mm, 8 * mm],
                        style=TableStyle(
                            [
                                ("LINEBELOW", (0, 0), (-1, 0), 0.7, colors.HexColor("#69807D")),
                                ("ALIGN", (0, 1), (-1, -1), "CENTER"),
                                ("TEXTCOLOR", (0, 1), (-1, -1), colors.HexColor("#54716D")),
                                ("FONTSIZE", (0, 1), (-1, -1), 8),
                            ]
                        ),
                    ),
                ]
            ),
        ]
    )
    document = SimpleDocTemplate(
        str(path), pagesize=landscape(A4), rightMargin=12 * mm,
        leftMargin=12 * mm, topMargin=12 * mm, bottomMargin=12 * mm,
    )
    document.build(story, onFirstPage=_draw_page_number, onLaterPages=_draw_page_number)


def _format_datetime(value):
    return value.astimezone().strftime("%d/%m/%Y %H:%M")


def _excel_datetime(value):
    return value.astimezone().replace(tzinfo=None)


def _currency_text(value):
    amount = f"{value:,.2f}"
    return "R$ " + amount.replace(",", "_").replace(".", ",").replace("_", ".")


def _activity_charge(worked_seconds, hourly_rate):
    return (hourly_rate * Decimal(worked_seconds) / 3600).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )


def _escape(value):
    return str(value or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _paragraph(value, style):
    return Paragraph(_escape(value).replace("\n", "<br/>"), style)


def _draw_page_number(canvas, document):
    canvas.saveState()
    canvas.setStrokeColor(colors.HexColor("#D7E0DE"))
    canvas.line(12 * mm, 11 * mm, landscape(A4)[0] - 12 * mm, 11 * mm)
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(colors.HexColor("#69807D"))
    canvas.drawRightString(landscape(A4)[0] - 12 * mm, 6 * mm, f"Página {document.page}")
    canvas.restoreState()

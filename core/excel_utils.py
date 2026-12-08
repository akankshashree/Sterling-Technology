"""
Reusable openpyxl Excel export builder.
"""
import io
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


def build_excel_buffer(sheets):
    """
    sheets: list of dicts {'title': str, 'headers': list[str], 'rows': list[list]}
    Returns BytesIO buffer.
    """
    wb = Workbook()
    # remove default sheet after creating first
    default_ws = wb.active
    header_fill = PatternFill(start_color='0B1F4B', end_color='0B1F4B', fill_type='solid')
    header_font = Font(name='Calibri', size=11, bold=True, color='FFFFFF')
    body_font = Font(name='Calibri', size=10, color='1F2937')

    for idx, sheet in enumerate(sheets):
        ws = default_ws if idx == 0 else wb.create_sheet()
        ws.title = sheet['title'][:31]
        headers = sheet['headers']
        ws.append(headers)
        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal='left', vertical='center')

        for row in sheet['rows']:
            ws.append(list(row))

        for r_idx in range(2, ws.max_row + 1):
            for c_idx in range(1, len(headers) + 1):
                ws.cell(row=r_idx, column=c_idx).font = body_font

        for col_idx in range(1, len(headers) + 1):
            col_letter = get_column_letter(col_idx)
            max_len = max(
                (len(str(ws.cell(row=r, column=col_idx).value or '')) for r in range(1, ws.max_row + 1)),
                default=10,
            )
            ws.column_dimensions[col_letter].width = min(max(max_len + 4, 12), 45)
        ws.freeze_panes = 'A2'

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf

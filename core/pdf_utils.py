"""
Reusable ReportLab PDF builder with Sterling AI Academy branding.
"""
import io
from pathlib import Path
from django.conf import settings
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

NAVY = colors.HexColor('#0B1F4B')
GOLD = colors.HexColor('#C9A227')
TEAL = colors.HexColor('#2BB5B0')
SLATE = colors.HexColor('#1F2937')
MUTED = colors.HexColor('#6B7280')
BORDER = colors.HexColor('#E5E7EB')
BG_LIGHT = colors.HexColor('#F7F8FA')


def build_pdf_response_buffer(title, subtitle, elements_builder):
    """
    Create a branded PDF in memory and return BytesIO buffer.
    elements_builder(styles) should return a list of ReportLab flowables.
    """
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=title,
        author='Sterling AI Technologies',
    )

    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(
        name='AcademyTitle',
        fontName='Helvetica-Bold',
        fontSize=15,
        textColor=NAVY,
        spaceAfter=2,
    ))
    styles.add(ParagraphStyle(
        name='AcademySubtitle',
        fontName='Helvetica',
        fontSize=9.5,
        textColor=MUTED,
        spaceAfter=6,
    ))
    styles.add(ParagraphStyle(
        name='SectionHeading',
        fontName='Helvetica-Bold',
        fontSize=11,
        textColor=NAVY,
        spaceBefore=10,
        spaceAfter=6,
    ))
    styles.add(ParagraphStyle(
        name='CellText',
        fontName='Helvetica',
        fontSize=8.5,
        textColor=SLATE,
        leading=11,
    ))
    styles.add(ParagraphStyle(
        name='CellBold',
        fontName='Helvetica-Bold',
        fontSize=8.5,
        textColor=SLATE,
        leading=11,
    ))

    story = []
    logo_path = Path(settings.BASE_DIR) / 'static' / 'img' / 'logo.png'
    header_cells = []
    if logo_path.exists():
        img = Image(str(logo_path), width=14 * mm, height=16.5 * mm)
        header_cells.append(img)
    else:
        header_cells.append(Paragraph('<b>SA</b>', styles['AcademyTitle']))

    title_block = [
        Paragraph('Sterling AI Academy', styles['AcademyTitle']),
        Paragraph(f'Sterling AI Technologies • {title}', styles['AcademySubtitle']),
    ]
    if subtitle:
        title_block.append(Paragraph(subtitle, styles['AcademySubtitle']))

    now_str = timezone.localtime(timezone.now()).strftime('%d-%m-%Y %H:%M IST')
    meta_block = Paragraph(f'<font size="8" color="#6B7280">Generated:<br/>{now_str}</font>', styles['Normal'])

    header_table = Table([[header_cells[0], title_block, meta_block]], colWidths=[18 * mm, 120 * mm, 40 * mm])
    header_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('ALIGN', (2, 0), (2, 0), 'RIGHT'),
        ('LINEBELOW', (0, 0), (-1, 0), 1.5, GOLD),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 8),
    ]))
    story.append(header_table)
    story.append(Spacer(1, 8 * mm))

    story.extend(elements_builder(styles))

    doc.build(story)
    buffer.seek(0)
    return buffer


def styled_data_table(data, col_widths=None, right_align_cols=None):
    """Build a clean ReportLab table matching the academy palette."""
    table = Table(data, colWidths=col_widths, repeatRows=1)
    style_cmds = [
        ('BACKGROUND', (0, 0), (-1, 0), NAVY),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 8.5),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 7),
        ('TOPPADDING', (0, 0), (-1, 0), 7),
        ('FONTNAME', (0, 1), (-1, -1), 'Helvetica'),
        ('FONTSIZE', (0, 1), (-1, -1), 8.5),
        ('TEXTCOLOR', (0, 1), (-1, -1), SLATE),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, BG_LIGHT]),
        ('GRID', (0, 0), (-1, -1), 0.5, BORDER),
        ('TOPPADDING', (0, 1), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 1), (-1, -1), 5),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
    ]
    if right_align_cols:
        for col in right_align_cols:
            style_cmds.append(('ALIGN', (col, 0), (col, -1), 'RIGHT'))
    table.setStyle(TableStyle(style_cmds))
    return table

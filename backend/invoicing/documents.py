"""Fixed-layout private invoice rendering. Document text and images are supplied as data."""

import logging
import re
from functools import lru_cache
from io import BytesIO
from itertools import groupby, zip_longest
from math import ceil
from pathlib import Path
from unicodedata import bidirectional, category

from bidi import algorithm
from PIL import Image as Raster
from pypdf import PdfReader, PdfWriter, Transformation
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import ShapedStr, TTFont, shapeStr
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import CondPageBreak, Flowable, LongTable, PageBreak, SimpleDocTemplate, Spacer, Table, TableStyle

from .composition import net_subtotal, terms_text
from .errors import InvoiceError
from .models import MAX_PDF_BYTES, Mode
from .presentation import display_number, display_rate


logger = logging.getLogger(__name__)
FONT_ROOT = Path("/usr/share/fonts/truetype")
FONT_FILES = {
    "Invoice": "dejavu/DejaVuSans.ttf",
    "InvoiceBold": "dejavu/DejaVuSans-Bold.ttf",
    "InvoiceCJK": "droid/DroidSansFallbackFull.ttf",
    "InvoiceDevanagari": "noto/NotoSansDevanagari-Regular.ttf",
    "InvoiceThai": "noto/NotoSansThai-Regular.ttf",
    "InvoiceBengali": "noto/NotoSansBengali-Regular.ttf",
}
INK = colors.HexColor("#182536")
RULE = colors.HexColor("#d7dfe8")
MARGIN = 42
WIDTH = letter[0] - 2 * MARGIN - 12  # Default frame padding.


@lru_cache(maxsize=1)
def register_fonts():
    for name, path in FONT_FILES.items():
        pdfmetrics.registerFont(TTFont(name, str(FONT_ROOT / path)))


def font_for(character, preferred):
    for name in (preferred, "Invoice", "InvoiceCJK", "InvoiceDevanagari", "InvoiceThai", "InvoiceBengali"):
        if ord(character) in pdfmetrics.getFont(name).face.charWidths:
            return name, character
    return preferred, "□"


def visual_runs(text, preferred):
    if not any(bidirectional(ch) in {"R", "AL", "AN"} for ch in text):
        for font, chars in groupby((font_for(ch, preferred) for ch in text), key=lambda entry: entry[0]):
            yield font, "".join(character for _, character in chars)
        return

    # Use the Unicode bidi algorithm for run order. Shape logical RTL run text with HarfBuzz.
    storage = algorithm.get_empty_storage()
    storage["base_level"] = algorithm.get_base_level(text)
    storage["base_dir"] = ("L", "R")[storage["base_level"]]
    algorithm.get_embedding_levels(text, storage)
    for index, entry in enumerate(storage["chars"]):
        entry["index"] = index
    algorithm.explicit_embed_and_overrides(storage)
    algorithm.resolve_weak_types(storage)
    algorithm.resolve_neutral_types(storage, False)
    algorithm.resolve_implicit_levels(storage, False)
    algorithm.reorder_resolved_levels(storage, False)
    algorithm.apply_mirroring(storage, False)
    for (level, font), entries in groupby(
        storage["chars"], key=lambda entry: (entry["level"], font_for(entry["ch"], preferred)[0]),
    ):
        logical = sorted(entries, key=lambda entry: entry["index"])
        # HarfBuzz mirrors RTL punctuation itself.
        yield font, "".join(font_for(text[entry["index"]] if level % 2 else entry["ch"], font)[1] for entry in logical)


class DocumentText(Flowable):
    """Wrap literal text and draw supported scripts with embedded local fonts."""

    def __init__(self, text, style, wrapped=None):
        super().__init__()
        self.style = style
        self.text = "".join(ch for ch in str(text).replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
                            if ch == "\n" or category(ch) not in {"Cc", "Cs", "Cf"} or ch in "\u200c\u200d")
        self.wrapped = wrapped

    def wrap(self, width, height):
        if self.wrapped is None:
            font, size = self.style.fontName, self.style.fontSize
            lines = []
            for paragraph in self.text.split("\n"):
                line, used = "", 0
                for token in re.findall(r"\S+|[^\S\n]+", paragraph):
                    glyphs = [(ch, pdfmetrics.stringWidth(display, face, size))
                              for ch in token for face, display in [font_for(ch, font)]]
                    length = sum(advance for _, advance in glyphs)
                    if used + length > width and line:
                        lines.append(line.rstrip())
                        line, used = "", 0
                    if length <= width:
                        if line or token.strip():
                            line += token
                            used += length
                        continue
                    for ch, advance in glyphs:
                        if used + advance > width and line:
                            lines.append(line)
                            line, used = "", 0
                        line += ch
                        used += advance
                lines.append(line.rstrip())
            self.wrapped = lines
        self.width = width
        self.height = len(self.wrapped) * self.style.leading
        return width, self.height

    def split(self, width, height):
        count = int(height / self.style.leading)
        if count < 1:
            return []
        return [DocumentText("", self.style, part) for part in (self.wrapped[:count], self.wrapped[count:]) if part]

    def draw(self):
        size = self.style.fontSize
        y = self.height - size
        self.canv.setFillColor(INK)
        for line in self.wrapped:
            shaped = []
            for font, run in visual_runs(line, self.style.fontName):
                text = shapeStr(run, font, size)
                width = (sum(glyph.x_advance for glyph in text.__shapeData__) * size / 1000
                         if isinstance(text, ShapedStr) else pdfmetrics.stringWidth(text, font, size))
                shaped.append((font, text, width))
            x = 0
            if self.style.alignment:
                remaining = self.width - sum(run[2] for run in shaped)
                x = remaining / 2 if self.style.alignment == 1 else remaining
            for font, text, width in shaped:
                self.canv.setFont(font, size)
                self.canv.drawString(x, y, text)
                x += width
            y -= self.style.leading


class InvoiceItemsTable(LongTable):
    def split(self, width, height):
        parts = super().split(width, height)
        if len(parts) == 2:
            # The continuation includes a repeated header and must start on a new page.
            return [parts[0], PageBreak(), parts[1]]
        return parts


class BoundedPDF(BytesIO):
    def write(self, data):
        if self.tell() + len(data) > MAX_PDF_BYTES:
            raise InvoiceError("invoice_pdf_too_large")
        return super().write(data)


class Graphic(Flowable):
    def __init__(self, content):
        super().__init__()
        with Raster.open(BytesIO(content)) as image:
            image.thumbnail((600, 240))
            self.image = ImageReader(image.copy())
            self.width, self.height = (dimension / 3 for dimension in image.size)

    def draw(self):
        self.canv.drawImage(self.image, 0, 0, self.width, self.height, mask="auto")


def watermark(canvas, width, height, mark):
    canvas.saveState()
    canvas.translate(width / 2, height / 2)
    canvas.rotate(38)
    canvas.setFillGray(0)
    canvas.setFillAlpha(0.17)
    font_size = min(width, height) * 0.17
    canvas.setFont("InvoiceBold", font_size)
    canvas.drawCentredString(0, -font_size * 0.35, mark)
    canvas.restoreState()


def party_content(party, *names):
    address = party.get("address", {})
    return [
        *(party.get(name) for name in names), address.get("line1"), address.get("line2"),
        " ".join(address[field] for field in ("locality", "region", "postal_code") if address.get(field)),
        address.get("country"), party.get("phone"), party.get("email"),
    ]


def invoice_information(invoice, number, regular, bold):
    metadata = [DocumentText(f"Invoice number: {number}", bold)] if number else []
    metadata.extend(DocumentText(f"{label}: {value}", regular) for label, value in (
        ("Invoice date", invoice.invoice_date), ("Reference", invoice.reference_number),
        ("Terms", terms_text(invoice.terms)), ("Due date", invoice.due_date),
    ) if value)
    columns = [metadata]
    for label, values in (
        ("From", party_content(invoice.letterhead, "business_name")),
        ("Bill to", party_content(invoice.bill_to, "name", "company_name")),
    ):
        columns.append([DocumentText(label, bold), *(DocumentText(value, regular) for value in values if value)])

    # Give the contact columns more room and let unusually tall headers break between text lines.
    widths = [WIDTH * 0.30, WIDTH * 0.35, WIDTH * 0.35]
    gutter = 12
    wrapped_columns = []
    for column, width, padding in zip(columns, widths, (gutter, gutter, 0)):
        wrapped = []
        for field in column:
            field.wrap(width - padding, 0)
            wrapped.extend(DocumentText("", field.style, [line]) for line in field.wrapped)
        wrapped_columns.append(wrapped)
    rows = list(zip_longest(*wrapped_columns, fillvalue=""))
    return Table(rows, colWidths=widths, style=TableStyle([
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (1, -1), gutter),
        ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("NOSPLIT", (0, 0), (-1, min(1, len(rows) - 1))),
    ]))


def render(invoice, lines, *, draft=False):
    try:
        register_fonts()
        return _render(invoice, lines, draft)
    except InvoiceError:
        raise
    except Exception:
        # Some renderer exceptions contain document text.
        logger.error("Invoice PDF rendering failed.")
        raise InvoiceError("invoice_pdf_failed") from None


def financial_summary(invoice, has_line_discounts, regular, bold, numeric, numeric_label):
    subtotal = [("Gross subtotal" if has_line_discounts else "Subtotal", invoice.subtotal)]
    if has_line_discounts:
        subtotal.extend([
            ("Total line discounts", -invoice.line_discount_total),
            ("Net subtotal", net_subtotal(invoice)),
        ])
    if invoice.discount_amount:
        label = "Invoice-wide discount"
        if invoice.discount_mode == Mode.PERCENTAGE:
            label += f" ({display_rate(invoice.discount_value)}%)"
        subtotal.extend([
            (label, -invoice.discount_amount),
            ("Discounted subtotal", invoice.discounted_subtotal),
        ])

    tax = []
    if invoice.tax_mode == Mode.FIXED:
        tax_label = f"Tax (manual fixed override, ${invoice.tax_value:,.2f})"
    else:
        if invoice.taxable_subtotal is not None:
            tax.append(("Taxable net subtotal", net_subtotal(invoice, "taxable_net_subtotal")))
            if invoice.discount_amount:
                tax.extend([
                    ("Taxable portion of invoice-wide discount", -invoice.taxable_discount),
                    ("Taxable amount after discounts", invoice.discounted_taxable_subtotal),
                ])
        rate_name = invoice.tax_profile["name"] if invoice.tax_profile else "Custom rate"
        tax_label = f"Tax ({rate_name}, {display_rate(invoice.tax_value)}%)"
    tax.append((tax_label, invoice.tax_amount))

    due = [(f"Total due ({invoice.currency})", invoice.total_due)]
    rows = []
    rules = [
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]
    for heading, amounts in (("Invoice subtotal", subtotal), ("Tax calculation", tax), ("Amount due", due)):
        start = len(rows)
        rows.append([DocumentText(heading, bold), ""])
        for label, amount in amounts:
            money = f"${abs(amount):,.2f}"
            emphasized = heading == "Amount due"
            rows.append([
                DocumentText(label, bold if emphasized else regular),
                DocumentText(f"-{money}" if amount < 0 else money, numeric_label if emphasized else numeric),
            ])
        rules.extend([
            ("LINEABOVE", (0, start), (-1, start), 0.8, RULE),
            ("TOPPADDING", (0, start), (-1, start), 3),
            ("NOSPLIT", (0, start), (-1, len(rows) - 1)),
        ])
    # Keep large amounts intact, including the bold total, while preserving the summary's right edge.
    amount_width = max(
        pdfmetrics.stringWidth(cell.text, cell.style.fontName, cell.style.fontSize)
        for _, cell in rows if cell
    )
    amount_column = max(114, ceil(amount_width) + 12)  # Includes both cell paddings.
    return Table(rows, colWidths=[364 - amount_column, amount_column], hAlign="RIGHT", style=TableStyle(rules))


def _render(invoice, lines, draft):
    regular = ParagraphStyle("InvoiceBody", fontName="Invoice", fontSize=9, leading=13)
    bold = ParagraphStyle("InvoiceLabel", parent=regular, fontName="InvoiceBold")
    numeric = ParagraphStyle("InvoiceNumbers", parent=regular, alignment=2)
    numeric_label = ParagraphStyle("InvoiceNumericLabel", parent=bold, alignment=2)
    taxable_label = ParagraphStyle("InvoiceTaxableLabel", parent=numeric_label, alignment=1)
    taxable_mark = ParagraphStyle("InvoiceTaxableMark", parent=numeric, alignment=1)
    title = ParagraphStyle("InvoiceTitle", parent=bold, fontSize=24, leading=31)
    number = display_number(invoice.number) if invoice.number else None
    pdf_title = "Draft Invoice" if draft else f"Invoice {number}"
    story = [DocumentText("Invoice", title)]
    if invoice.graphic:
        story.append(Graphic(invoice.graphic))
    story.extend([Spacer(1, 8), invoice_information(invoice, number, regular, bold)])

    has_line_discounts = any(line["discount_value"] for line in lines)
    if lines:
        rows = [[
            DocumentText("Description", bold),
            DocumentText("Taxable", taxable_label),
            *([DocumentText("Discount", numeric_label)] if has_line_discounts else []),
            DocumentText("Quantity", numeric_label),
            DocumentText("Unit price", numeric_label),
            *([DocumentText("Total", numeric_label)] if has_line_discounts else []),
            DocumentText("Amount", numeric_label),
        ]]
        for line in lines:
            description = " ".join(line["description"].split())
            taxable = line["taxable"]
            row = [
                DocumentText(description, regular),
                DocumentText("✓" if taxable else "–" if taxable is False else "", taxable_mark),
            ]
            if has_line_discounts:
                discount = line["discount_value"]
                label = "–"
                if discount:
                    percentage = f"{discount:.2f}".rstrip("0").rstrip(".")
                    label = f"${discount:,.2f}" if line["discount_mode"] == Mode.FIXED else f"{percentage}%"
                row.append(DocumentText(label, numeric))
            rows.append(row + [
                DocumentText(format(line["quantity"], ".3f").rstrip("0").rstrip("."), numeric),
                DocumentText(f'${line["unit_price"]:,.2f}', numeric),
                *([DocumentText(f'${line["extended_amount"]:,.2f}', numeric)] if has_line_discounts else []),
                DocumentText(f'${line["net_extended_amount"]:,.2f}', numeric),
            ])
        text_widths = [
            max(pdfmetrics.stringWidth(cell.text, cell.style.fontName, cell.style.fontSize) for cell in column)
            for column in zip(*(row[1:] for row in rows))
        ]
        # Large monetary values must fit without squeezing out the description or wrapping a price.
        available = WIDTH - 90 - 9 * len(text_widths)
        scale = min(1, available / sum(text_widths))
        if scale < 1:
            compact_styles = {
                style.name: ParagraphStyle(style.name, parent=style, fontSize=style.fontSize * scale)
                for style in (numeric, numeric_label, taxable_label, taxable_mark)
            }
            for row in rows:
                for cell in row[1:]:
                    cell.style = compact_styles[cell.style.name]
        other_widths = [8 + ceil(width * scale) for width in text_widths]
        # Prefer breaks between rows, but allow long descriptions to continue below repeated headers.
        items = InvoiceItemsTable(
            rows, colWidths=[WIDTH - sum(other_widths), *other_widths], repeatRows=1, splitInRow=1,
        )
        items.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#edf2f7")),
            ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING", (0, 1), (-1, -1), 1), ("BOTTOMPADDING", (0, 1), (-1, -1), 2),
            ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -1), 0.4, RULE),
        ]))
        story.extend([Spacer(1, 14), items])
    story.extend([Spacer(1, 12), financial_summary(invoice, has_line_discounts, regular, bold, numeric, numeric_label)])
    if draft and invoice.taxability_review_required:
        story.append(DocumentText("Line taxability must be reviewed before this draft can be issued.", regular))
    for label, value in (("Notes", invoice.notes), ("Payment instructions", invoice.payment_instructions)):
        if value.strip():
            story.extend([
                Spacer(1, 12), CondPageBreak(bold.leading + regular.leading),
                DocumentText(label, bold), DocumentText(value, regular),
            ])

    def page(canvas, document):
        canvas.setTitle(pdf_title)
        canvas.setFillColor(INK)
        canvas.setFont("Invoice", 8)
        canvas.drawRightString(letter[0] - MARGIN, 24, f"Page {document.page}")
        if draft:
            watermark(canvas, *letter, "DRAFT")

    output = BoundedPDF()
    document = SimpleDocTemplate(
        output, pagesize=letter, topMargin=48, leftMargin=MARGIN, rightMargin=MARGIN, bottomMargin=42,
        pageCompression=1,
    )
    document.build(story, onFirstPage=page, onLaterPages=page)
    return output.getvalue()


def mark_void(content):
    try:
        register_fonts()
        writer = PdfWriter(clone_from=BytesIO(content))
        # Transparency requires PDF 1.4 even when the stored original predates it.
        if writer.pdf_header in {"%PDF-1.0", "%PDF-1.1", "%PDF-1.2", "%PDF-1.3"}:
            writer.pdf_header = "%PDF-1.4"
        title = writer.metadata.title if writer.metadata else None
        writer.add_metadata({"/Title": f"{title or 'Invoice'} — Void"})
        overlays = {}
        for page in writer.pages:
            # Draw in visible coordinates, then map back into the original crop box.
            box = page.cropbox
            width, height = float(box.width), float(box.height)
            rotation = page.rotation % 360
            size = (height, width) if rotation in {90, 270} else (width, height)
            dx, dy = {0: (0, 0), 90: (width, 0), 180: (width, height), 270: (0, height)}[rotation]
            if size not in overlays:
                layer = BytesIO()
                canvas = Canvas(layer, pagesize=size)
                watermark(canvas, *size, "VOID")
                canvas.save()
                overlays[size] = PdfReader(layer).pages[0]
            transform = Transformation().rotate(rotation).translate(float(box.left) + dx, float(box.bottom) + dy)
            page.merge_transformed_page(overlays[size], transform)
        result = BoundedPDF()
        writer.write(result)
        return result.getvalue()
    except InvoiceError:
        raise
    except Exception:
        logger.error("Invoice PDF derivation failed.")
        raise InvoiceError("invoice_pdf_failed") from None

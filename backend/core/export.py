import io
import re


def clean_text(value):
    # Keep text compatible with both PostgreSQL and Office XML.
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", "", value)


def append_row(sheet, values):
    # openpyxl rejects control characters as soon as the cell is created.
    sheet.append([clean_text(v) if isinstance(v, str) else v for v in values])


def xlsx_bytes(book):
    """Keep text such as '=1+1' and '#N/A' literal. Our reports contain no formulas or error cells."""
    for sheet in book.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                if cell.data_type in ("f", "e"):
                    cell.data_type = "s"
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()

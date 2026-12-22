from io import BytesIO

import pytest
from pypdf import PdfReader
from pypdf.generic import ByteStringObject, TextStringObject

from app.backend.app.services.pdf_service import (
    generate_comparison_report_pdf,
    generate_report_pdf,
)


def _drawn_devanagari_glyphs(page, weight):
    """Read the glyphs selected by the PDF's text-show operators in drawing order."""
    fonts = page["/Resources"]["/Font"]
    encoding = {}
    drawn = []
    for operands, operator in page.get_contents().operations:
        if operator == b"Tf":
            font = fonts[operands[0]]
            encoding = {}
            if font["/BaseFont"].endswith(f"+NotoSansDevanagari-{weight}"):
                for entry in font["/Encoding"]["/Differences"]:
                    if isinstance(entry, int):
                        code = entry
                    else:
                        encoding[code] = entry
                        code += 1
        elif operator == b"TJ" and encoding:
            for item in operands[0]:
                if isinstance(item, (TextStringObject, ByteStringObject)):
                    drawn.extend(encoding[code] for code in item.original_bytes)
    return drawn


def _pages_with_project_name(report, name):
    project = {"project_name": name}
    if report == "project":
        content = generate_report_pdf(project, {}, [{"payload": {"project": project}}])
        pages_with_name = (0, 3)  # summary heading and revision history
    else:
        content = generate_comparison_report_pdf({"projects": [project]})
        pages_with_name = (0, 1, 2)  # overview table, heading, shared insights table

    pages = PdfReader(BytesIO(content)).pages
    return [pages[index] for index in pages_with_name]


@pytest.mark.parametrize("report", ["project", "comparison"])
def test_pdf_draws_shaped_devanagari_in_headings_and_tables(report):
    weights = ("Bold", "Regular") if report == "project" else ("Regular", "Bold", "Regular")
    for page, weight in zip(_pages_with_project_name(report, "Тест/हिन्दी Café"), weights, strict=True):
        # Short i precedes ha visually, and na + virama becomes the half form n.
        assert _drawn_devanagari_glyphs(page, weight) == [
            "/iMatra-deva.03", "/ha-deva", "/n-deva", "/da-deva", "/iiMatra-deva",
        ]


@pytest.mark.parametrize("report", ["project", "comparison"])
def test_pdf_preserves_literal_currency_in_project_names(report):
    name = "Spend $5 to $10"
    for page in _pages_with_project_name(report, name):
        assert name in " ".join(page.extract_text().split())

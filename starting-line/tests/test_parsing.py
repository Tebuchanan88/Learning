from __future__ import annotations

import io
from email.message import EmailMessage

import pytest

from app.parsing import ParseError, parse_file, strip_html


def make_pdf(pages: list[str]) -> bytes:
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for text in pages:
        y = 800
        for line in text.split("\n"):
            c.drawString(72, y, line)
            y -= 16
        c.showPage()
    c.save()
    return buf.getvalue()


def make_docx(paragraphs: list[str], table: list[list[str]] | None = None) -> bytes:
    import docx
    document = docx.Document()
    for p in paragraphs:
        document.add_paragraph(p)
    if table:
        t = document.add_table(rows=len(table), cols=len(table[0]))
        for r, row in enumerate(table):
            for c, cell in enumerate(row):
                t.cell(r, c).text = cell
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


def make_eml(html: bool = False, plain: bool = True, attachment: bool = False) -> bytes:
    msg = EmailMessage()
    msg["From"] = "Priya Shah <priya@example.com>"
    msg["To"] = "pm@example.com"
    msg["Date"] = "Tue, 03 Nov 2026 09:15:00 +0000"
    msg["Subject"] = "Rota tool: what we promised the wards"
    if plain:
        msg.set_content("We told the wards the new rota view ships by March.\n\nPriya")
    if html:
        body = "<html><head><style>p{color:red}</style></head><body><p>We told the wards <b>March</b>.</p><script>x()</script><p>Priya</p></body></html>"
        msg.add_alternative(body, subtype="html") if plain else msg.set_content(body, subtype="html")
    if attachment:
        msg.add_attachment(b"%PDF-1.4", maintype="application", subtype="pdf", filename="plan.pdf")
    return msg.as_bytes()


def test_text_files():
    p = parse_file("notes.txt", "Line one\r\nLine two  \r\n".encode())
    assert p.text == "Line one\nLine two" and p.title == "notes" and p.kind == ""
    assert parse_file("a.md", b"\xef\xbb\xbf# Heading").text == "# Heading"
    assert parse_file("a.txt", "caf\xe9".encode("cp1252")).text == "café"
    vtt = parse_file("standup.vtt", b"WEBVTT\n\n00:01.000 --> 00:04.000\nSam: we hold it steady until September")
    assert vtt.kind == "meeting" and "hold it steady" in vtt.text
    assert parse_file("call.srt", b"1\n00:00:01,000 --> 00:00:02,000\nHello there").kind == "meeting"


def test_eml_keeps_headers_and_prefers_plain_text():
    p = parse_file("mail.eml", make_eml(html=True))
    assert p.kind == "email"
    assert p.title == "Rota tool: what we promised the wards"
    assert p.author == "Priya Shah <priya@example.com>"
    assert p.occurred_on == "2026-11-03"
    assert p.text.startswith("From: Priya Shah <priya@example.com>\nTo: pm@example.com\nDate: ")
    assert "Subject: Rota tool" in p.text
    assert "ships by March" in p.text and "<b>" not in p.text


def test_eml_html_only_is_stripped():
    p = parse_file("mail.eml", make_eml(html=True, plain=False))
    assert "We told the wards March." in p.text
    assert "color:red" not in p.text and "x()" not in p.text and "<p>" not in p.text


def test_eml_names_attachments_it_did_not_read():
    p = parse_file("mail.eml", make_eml(attachment=True))
    assert "plan.pdf" in p.note and "not read" in p.note


def test_strip_html():
    assert strip_html("<div>One</div><div>Two &amp; three</div>") == "One\n\nTwo & three"


def test_pdf():
    p = parse_file("strategy.pdf", make_pdf(["Grow the product in the north region", "Second page: budget round in September"]))
    assert "Grow the product in the north region" in p.text
    assert "budget round in September" in p.text
    assert p.note == ""


def test_pdf_says_which_pages_had_no_text():
    p = parse_file("scan.pdf", make_pdf(["Readable page", ""]))
    assert "Readable page" in p.text
    assert "page 2 of 2" in p.note


def test_pdf_with_no_text_fails():
    with pytest.raises(ParseError, match="scan"):
        parse_file("scan.pdf", make_pdf(["", ""]))


def test_docx_paragraphs_and_tables_in_order():
    p = parse_file("plan.docx", make_docx(["We will not build a mobile app this year.", "Owners below."], [["Area", "Owner"], ["Billing", "Dana Okoro"]]))
    assert p.text.index("We will not build") < p.text.index("Owners below.") < p.text.index("Billing | Dana Okoro")
    assert "Area | Owner" in p.text


@pytest.mark.parametrize("name,data,match", [
    ("photo.png", b"\x89PNG", "not a type that can be read"),
    ("empty.txt", b"", "is empty"),
    ("blank.txt", b"   \n\n ", "No text could be read"),
    ("binary.txt", b"abc\x00\x00\x01def", "does not look like a text file"),
    ("broken.pdf", b"this is not a pdf", "could not be read as a PDF"),
    ("broken.docx", b"this is not a docx", "could not be read as a Word document"),
])
def test_unreadable_files_fail_with_a_clear_message(name, data, match):
    with pytest.raises(ParseError, match=match):
        parse_file(name, data)


def test_filename_cannot_carry_a_path():
    p = parse_file("../../etc/passwd.txt", b"hello")
    assert p.title == "passwd"

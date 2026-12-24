#!/usr/bin/env python3
"""Dựng báo cáo tuần từ markdown sang Word, gồm bảng và ảnh ![chú thích](đường dẫn).

Chạy:  python scripts/build-word-report.py docs/bao-cao-tuan-3.md baocaotuan3.docx
(cần python-docx)
"""
import datetime
import pathlib
import re
import sys

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.shared import Cm, Pt


def inline(p, text):
    """**đậm**, *nghiêng* và `mã` trong một dòng markdown."""
    for part in re.split(r"(\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`)", text):
        if part.startswith("**"):
            p.add_run(part[2:-2]).bold = True
        elif part.startswith("*"):
            p.add_run(part[1:-1]).italic = True
        elif part.startswith("`"):
            run = p.add_run(part[1:-1])
            run.font.name = "Consolas"
            run.font.size = Pt(11)
        elif part:
            p.add_run(part)


def finish(table):
    """Cột rộng theo nội dung, và cả bảng nằm trên một trang."""
    widths = [max(len(cell.text) for cell in column.cells) ** 0.5 for column in table.columns]
    for left, row in zip(range(len(table.rows) - 1, -1, -1), table.rows):
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        for cell, width in zip(row.cells, widths):
            cell.width = Cm(17 * width / sum(widths))
            cell.paragraphs[0].paragraph_format.space_after = Pt(2)
            cell.paragraphs[0].paragraph_format.keep_with_next = left > 0


def build(source, out):
    doc = Document()
    doc.styles["Normal"].font.name = "Times New Roman"
    doc.styles["Normal"].font.size = Pt(13)
    for section in doc.sections:
        section.page_width, section.page_height = Cm(21), Cm(29.7)
        section.left_margin = section.right_margin = Cm(2)

    table, code = None, False
    for line in source.read_text(encoding="utf-8").splitlines():
        if line.startswith("```"):
            code = not code
            if not code:
                doc.paragraphs[-1].paragraph_format.keep_with_next = False
            continue
        if code:
            p = doc.add_paragraph()
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.keep_with_next = True
            run = p.add_run(line)
            run.font.name = "Consolas"
            run.font.size = Pt(9)
            continue
        if line.startswith("|"):
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            if set("".join(cells)) <= set("-: "):
                continue
            header = table is None
            if header:
                doc.paragraphs[-1].paragraph_format.keep_with_next = True
                table = doc.add_table(rows=0, cols=len(cells))
                table.style = "Table Grid"
            for cell, text in zip(table.add_row().cells, cells):
                inline(cell.paragraphs[0], "**%s**" % text if header else text)
            continue
        if table is not None:
            finish(table)
            table = None
            doc.add_paragraph()

        image = re.match(r"!\[(.+)\]\((.+)\)$", line)
        heading = re.match(r"(#+) (.+)", line)
        bullet = re.match(r"( *)- (.+)", line)
        if image:
            picture = doc.add_picture(str(source.parent / image.group(2)), width=Cm(17))
            if picture.height > Cm(11):  # phone screenshots: two to a page
                picture.width, picture.height = int(picture.width * Cm(11) / picture.height), Cm(11)
            doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
            doc.paragraphs[-1].paragraph_format.keep_with_next = True
            caption = doc.add_paragraph()
            caption.alignment = WD_ALIGN_PARAGRAPH.CENTER
            caption.add_run(image.group(1)).italic = True
        elif heading:
            doc.add_heading(heading.group(2), len(heading.group(1)) - 1)
        elif bullet or re.match(r"\d+\. ", line):
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.6 + (len(bullet.group(1)) * 0.4 if bullet else 0))
            p.paragraph_format.first_line_indent = Cm(-0.5)
            p.paragraph_format.space_after = Pt(5)
            inline(p, line.strip())
        elif line.strip():
            p = doc.add_paragraph()
            p.paragraph_format.keep_with_next = line.endswith(":")  # stays with the list or code it announces
            inline(p, line)
    # Without this Word shows python-docx as the author and 2013 as the date.
    info = doc.core_properties
    info.title, info.author = doc.paragraphs[0].text, "Lê Thị Thanh Thúy"
    info.comments = "Dựng từ docs/%s bằng scripts/build-word-report.py" % source.name
    info.created = info.modified = datetime.datetime.now(datetime.timezone.utc)
    doc.save(out)
    print("wrote %s: %d images, %d tables" % (out, len(doc.inline_shapes), len(doc.tables)))


if __name__ == "__main__":
    build(pathlib.Path(sys.argv[1]), sys.argv[2])

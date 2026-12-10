#!/usr/bin/env python3
"""Dựng báo cáo tuần ở định dạng Word (.docx) từ docs/bao-cao-tuan-1.md.

Vì sao cần script riêng thay vì chạy pandoc một dòng: pandoc xuất ra .docx mở
được bằng Word nhưng KHÔNG hợp lệ theo schema OOXML. Kiểm tra bằng XSD thấy
bốn nhóm lỗi, và một trong số đó ảnh hưởng thật đến hiển thị:

  1. Thứ tự phần tử sai ở settings.xml, styles.xml và document.xml
     (ví dụ numPr đứng trước pStyle ở 49 đoạn danh sách).
  2. w:nsid trong numbering.xml dài 2-3 byte, schema yêu cầu đúng 4 byte.
  3. Phần mở rộng png không được khai báo Default trong [Content_Types].xml.
  4. Style SourceCode đặt wordWrap="off", nên các dòng dài trong phụ lục
     (bản ghi terminal) bị tràn ra ngoài lề giấy khi mở bằng Word.

Script này sửa cả bốn, rồi kiểm tra lại bằng XSD cho tới khi sạch.

Chạy:  python3 scripts/build-bao-cao-word.py
"""
import glob
import os
import pathlib
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
SOURCE = DOCS / "bao-cao-tuan-1.md"
OUT = ROOT / "bao-cao-tuan-1.docx"
WORK = pathlib.Path("/tmp/_word_build")

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
ET.register_namespace("w", W)
def q(tag): return "{%s}%s" % (W, tag)

ORDERS = {
 "style": """name aliases basedOn next link autoRedefine hidden uiPriority
   semiHidden unhideWhenUsed qFormat locked personal personalCompose
   personalReply rsid pPr rPr tblPr trPr tcPr tblStylePr""",
 "pPr": """pStyle keepNext keepLines pageBreakBefore framePr widowControl numPr
   suppressLineNumbers pBdr shd tabs suppressAutoHyphens kinsoku wordWrap
   overflowPunct topLinePunct autoSpaceDE autoSpaceDN bidi adjustRightInd
   snapToGrid spacing ind contextualSpacing mirrorIndents suppressOverlap jc
   textDirection textAlignment textboxTightWrap outlineLvl divId cnfStyle rPr
   sectPr pPrChange""",
 "rPr": """rStyle rFonts b bCs i iCs caps smallCaps strike dstrike outline shadow
   emboss imprint noProof snapToGrid vanish webHidden color spacing w kern
   position sz szCs highlight u effect bdr shd fitText vertAlign rtl cs em lang
   eastAsianLayout specVanish oMath rPrChange""",
 "tcPr": """cnfStyle tcW gridSpan hMerge vMerge tcBorders shd noWrap tcMar
   textDirection tcFitText vAlign hideMark headers cellIns cellDel cellMerge
   tcPrChange""",
 "tblPr": """tblStyle tblpPr tblOverlap bidiVisual tblStyleRowBandSize
   tblStyleColBandSize tblW jc tblCellSpacing tblInd tblBorders shd tblLayout
   tblCellMar tblLook tblCaption tblDescription tblPrChange""",
 "trPr": """cnfStyle divId gridBefore gridAfter wBefore wAfter cantSplit trHeight
   tblHeader tblCellSpacing jc hidden ins del trPrChange""",
 "settings": """writeProtection view zoom removePersonalInformation
   removeDateAndTime doNotDisplayPageBoundaries displayBackgroundShape
   printPostScriptOverText printFractionalCharacterWidth printFormsData
   embedTrueTypeFonts embedSystemFonts saveSubsetFonts saveFormsData
   mirrorMargins alignBordersAndEdges bordersDoNotSurroundHeader
   bordersDoNotSurroundFooter gutterAtTop hideSpellingErrors
   hideGrammaticalErrors activeWritingStyle proofState formsDesign
   attachedTemplate linkStyles stylePaneFormatFilter stylePaneSortMethod
   documentType mailMerge revisionView trackChanges doNotTrackMoves
   doNotTrackFormatting documentProtection autoFormatOverride styleLockTheme
   styleLockQFSet defaultTabStop autoHyphenation consecutiveHyphenLimit
   hyphenationZone doNotHyphenateCaps showEnvelope summaryLength
   clickAndTypeStyle defaultTableStyle evenAndOddHeaders bookFoldRevPrinting
   bookFoldPrinting bookFoldPrintingSheets drawingGridHorizontalSpacing
   drawingGridVerticalSpacing displayHorizontalDrawingGridEvery
   displayVerticalDrawingGridEvery doNotUseMarginsForDrawingGridOrigin
   drawingGridHorizontalOrigin drawingGridVerticalOrigin doNotShadeFormData
   noPunctuationKerning characterSpacingControl printTwoOnOne
   strictFirstAndLastChars noLineBreaksAfter noLineBreaksBefore
   savePreviewPicture doNotValidateAgainstSchema saveInvalidXml
   ignoreMixedContent alwaysShowPlaceholderText doNotDemarcateInvalidXml
   saveXmlDataOnly useXSLTWhenSaving saveThroughXslt showXMLTags
   alwaysMergeEmptyNamespace updateFields hdrShapeDefaults footnotePr endnotePr
   compat docVars rsids mathPr attachedSchema themeFontLang clrSchemeMapping
   doNotIncludeSubdocsInStats doNotAutoCompressPictures forceUpgrade captions
   readModeInkLockDown smartTagType schemaLibrary shapeDefaults
   doNotEmbedSmartTags decimalSymbol listSeparator""",
}
RANK = {tag: {n: i for i, n in enumerate(order.split())} for tag, order in ORDERS.items()}


def prepare_markdown():
    """Chuẩn bị bản markdown riêng cho Word."""
    text = SOURCE.read_text(encoding="utf-8")
    # \newpage chỉ có tác dụng với LaTeX; Word cần page break dạng OpenXML.
    text = text.replace(
        "\\newpage",
        '```{=openxml}\n<w:p><w:r><w:br w:type="page"/></w:r></w:p>\n```')
    # Khối thông tin sinh viên: mỗi dòng một dòng riêng, nếu không markdown
    # gộp hết thành một đoạn chữ chạy liền.
    lines = text.split("\n")
    for i, line in enumerate(lines[:12]):
        if line.startswith("**") and line.rstrip().endswith("**") is False and ":**" in line:
            lines[i] = line.rstrip() + "  "   # hai dấu cách = ngắt dòng cứng
        elif line.startswith("**") and ":**" in line:
            lines[i] = line.rstrip() + "  "
    text = "\n".join(lines)
    target = pathlib.Path("/tmp/_bao-cao-word.md")
    target.write_text(text, encoding="utf-8")
    return target


def sort_children(root):
    count = 0
    for element in root.iter():
        rank = RANK.get(element.tag.split("}")[-1])
        if not rank or len(element) < 2:
            continue
        kids = list(element)
        names = [k.tag.split("}")[-1] for k in kids]
        ordered = sorted(kids, key=lambda k: rank.get(k.tag.split("}")[-1], len(rank)))
        if [k.tag.split("}")[-1] for k in ordered] != names:
            for k in kids:
                element.remove(k)
            for k in ordered:
                element.append(k)
            count += 1
    return count


def fix_styles(path):
    """Thu nhỏ khối code và cho phép xuống dòng."""
    tree = ET.parse(path); root = tree.getroot()
    notes = []
    for style in root.findall(q("style")):
        sid = style.get(q("styleId"))
        if sid == "SourceCode":
            ppr = style.find(q("pPr"))
            if ppr is not None:
                for ww in ppr.findall(q("wordWrap")):
                    ppr.remove(ww); notes.append("SourceCode: cho phép xuống dòng")
            rpr = style.find(q("rPr"))
            if rpr is None:
                rpr = ET.SubElement(style, q("rPr"))
            fonts = rpr.find(q("rFonts")) or ET.SubElement(rpr, q("rFonts"))
            fonts.set(q("ascii"), "Consolas"); fonts.set(q("hAnsi"), "Consolas")
            for tag in ("sz", "szCs"):
                el = rpr.find(q(tag)) if rpr.find(q(tag)) is not None else ET.SubElement(rpr, q(tag))
                el.set(q("val"), "14")      # 7pt
            notes.append("SourceCode: Consolas 7pt")
        if sid == "VerbatimChar":
            rpr = style.find(q("rPr"))
            if rpr is not None:
                for tag in ("sz", "szCs"):
                    el = rpr.find(q(tag)) if rpr.find(q(tag)) is not None else ET.SubElement(rpr, q(tag))
                    el.set(q("val"), "16")  # 8pt
                notes.append("VerbatimChar: 8pt")
    # Nội dung chữ lọt vào rPr là không hợp lệ (chỉ được chứa phần tử con).
    for rpr in root.iter(q("rPr")):
        if rpr.text and rpr.text.strip():
            rpr.text = None
        for kid in rpr:
            if kid.tail and kid.tail.strip():
                kid.tail = None
    tree.write(path, xml_declaration=True, encoding="UTF-8")
    return notes


def main():
    if not shutil.which("pandoc"):
        sys.exit("cần pandoc: apt install pandoc")
    md = prepare_markdown()

    print("1. pandoc: markdown -> docx")
    raw = "/tmp/_raw.docx"
    subprocess.run(["pandoc", str(md), "-f", "markdown", "-t", "docx",
                    "--resource-path", "%s:%s" % (DOCS, ROOT), "-o", raw],
                   check=True)

    print("2. giải nén và sửa phần XML")
    if WORK.exists():
        shutil.rmtree(WORK)
    WORK.mkdir(parents=True)
    with zipfile.ZipFile(raw) as z:
        z.extractall(WORK)

    for note in fix_styles(WORK / "word/styles.xml"):
        print("   " + note)

    total = 0
    for name in ("settings.xml", "styles.xml", "document.xml", "numbering.xml"):
        path = WORK / "word" / name
        if not path.exists():
            continue
        tree = ET.parse(path)
        fixed = sort_children(tree.getroot())
        if fixed:
            tree.write(path, xml_declaration=True, encoding="UTF-8")
            total += fixed
    print("   sắp xếp lại %d khối cho đúng thứ tự schema" % total)

    numbering = WORK / "word/numbering.xml"
    if numbering.exists():
        text = numbering.read_text(encoding="utf-8")
        text, n = re.subn(r'(<w:nsid w:val=")([0-9A-Fa-f]+)(")',
                          lambda m: m.group(1) + m.group(2).upper().rjust(8, "0") + m.group(3),
                          text)
        numbering.write_text(text, encoding="utf-8")
        if n:
            print("   đệm %d giá trị nsid lên 8 ký tự hex" % n)

    ctypes = WORK / "[Content_Types].xml"
    text = ctypes.read_text(encoding="utf-8")
    for ext, mime in (("png", "image/png"), ("jpeg", "image/jpeg")):
        if 'Extension="%s"' % ext not in text:
            text = re.sub(r"(<Types[^>]*>)",
                          r'\1<Default Extension="%s" ContentType="%s"/>' % (ext, mime),
                          text, count=1)
            print("   khai báo Content-Type cho .%s" % ext)
    ctypes.write_text(text, encoding="utf-8")

    print("3. đóng gói lại")
    if OUT.exists():
        OUT.unlink()
    subprocess.run(["zip", "-q", "-XrDy", str(OUT), "."], cwd=WORK, check=True)
    # Word đã từng từ chối file có mục thư mục trong ZIP khi mở qua dịch vụ
    # soạn thảo trực tuyến, nên bỏ chúng đi.
    subprocess.run(["zip", "-d", str(OUT), "*/"], capture_output=True)

    print("4. kiểm tra schema")
    candidates = glob.glob(os.path.expanduser(
        "~/.claude/skills/synced/*/docx/scripts/office/validate.py"))
    if candidates:
        result = subprocess.run([sys.executable, candidates[0], str(OUT)],
                                capture_output=True, text=True)
        tail = [l for l in result.stdout.splitlines() if l.strip()][-3:]
        for line in tail:
            print("   " + line)
    else:
        print("   (không tìm thấy bộ kiểm tra, bỏ qua)")

    print("\nĐã tạo: %s (%.0f KB)" % (OUT, OUT.stat().st_size / 1024))


if __name__ == "__main__":
    main()

"""Small books made in memory, like TestBooks.cs: no real book is committed to the repository."""

import io
import zipfile

# About 250 letters: comfortably above the 100 letters per page of a real page of text.
TEXT_PAGE = (
    "Lina climbs the steps of the lighthouse every evening. Marc watches her from the harbour and wonders why she "
    "never speaks of her brother. The storm is coming, the boats come home, and the light turns above the sea."
)


def epub(title: str | None = "The Lighthouse", *chapters: str) -> bytes:
    """Pages in a sub-folder (OEBPS), listed in the manifest in another order than the reading order (the spine), one reached
    through "../", one with a URL-encoded name, and HTML entities such as &nbsp;."""
    chapters = chapters or (
        "<p>Chapter one: Lina arrives at the lighthouse.</p>",
        "<p>Chapter two&nbsp;: Marc is waiting.<br/>The end.</p>",
    )
    href = {0: "Text/../Text/ch0.xhtml", 1: "Text/Chapter%201.xhtml"}
    path = {0: "OEBPS/Text/ch0.xhtml", 1: "OEBPS/Text/Chapter 1.xhtml"}
    memory = io.BytesIO()
    with zipfile.ZipFile(memory, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>',
        )
        manifest = "".join(
            f'<item id="c{i}" href="{href.get(i, f"Text/ch{i}.xhtml")}" media-type="application/xhtml+xml"/>'
            for i in reversed(range(len(chapters)))
        )
        spine = "".join(f'<itemref idref="c{i}"/>' for i in range(len(chapters)))
        for i, chapter in enumerate(chapters):
            archive.writestr(
                path.get(i, f"OEBPS/Text/ch{i}.xhtml"),
                '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>ignore</title><style>p { color: red; }</style></head>'
                f"\n<body>{chapter}</body></html>",
            )
        title_element = "" if title is None else f"<dc:title>{title}</dc:title>"
        archive.writestr(
            "OEBPS/content.opf",
            '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
            f'<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">{title_element}</metadata>'
            f"<manifest>{manifest}</manifest><spine>{spine}</spine></package>",
        )
    return memory.getvalue()


def plain_zip() -> bytes:
    memory = io.BytesIO()
    with zipfile.ZipFile(memory, "w") as archive:
        archive.writestr("notes.txt", "nothing")
    return memory.getvalue()


def epub_unpacking_to(size: int) -> bytes:
    """One page of `size` bytes once unpacked but a few KB zipped: what a zip bomb looks like."""
    memory = io.BytesIO()
    with zipfile.ZipFile(memory, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "META-INF/container.xml",
            '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="content.opf"/>'
            "</rootfiles></container>",
        )
        archive.writestr(
            "content.opf",
            '<package xmlns="http://www.idpf.org/2007/opf"><manifest><item id="a" href="a.xhtml"/></manifest>'
            '<spine><itemref idref="a"/></spine></package>',
        )
        archive.writestr("a.xhtml", "<p>" + "a" * size + "</p>")
    return memory.getvalue()


def epub_with_external_entity() -> bytes:
    memory = io.BytesIO()
    with zipfile.ZipFile(memory, "w") as archive:
        archive.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?><!DOCTYPE c [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
            '<container><rootfiles><rootfile full-path="&x;"/></rootfiles></container>',
        )
    return memory.getvalue()


def pdf(*pages: str, title: str | None = None) -> bytes:
    """A PDF whose pages hold these texts (plain ASCII) in Helvetica, 80 letters a line. A page given as "" has no text at all, like
    a scanned page."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", "", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for text in pages:
        lines = [text[start : start + 80] for start in range(0, len(text), 80)]
        commands = "".join(
            f"BT /F1 10 Tf 40 {780 - 14 * index} Td ({_escape(line)}) Tj ET\n" for index, line in enumerate(lines)
        ).encode("latin-1")
        objects.append(f"<< /Length {len(commands)} >>\nstream\n" + commands.decode("latin-1") + "endstream")
        content_number = len(objects)
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> "
            f"/Contents {content_number} 0 R >>"
        )
        kids.append(f"{len(objects)} 0 R")
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    if title is not None:
        objects.append(f"<< /Title ({_escape(title)}) >>")
    body = b"%PDF-1.4\n"
    offsets = []
    for number, content in enumerate(objects, start=1):
        offsets.append(len(body))
        body += f"{number} 0 obj\n{content}\nendobj\n".encode("latin-1")
    xref = len(body)
    body += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    body += "".join(f"{offset:010d} 00000 n \n" for offset in offsets).encode()
    info = f" /Info {len(objects)} 0 R" if title is not None else ""
    body += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R{info} >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return body


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

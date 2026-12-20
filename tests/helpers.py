"""测试用的工具：构造 EPUB、假的大模型、ECDICT 小样本。"""
import zipfile
from pathlib import Path

XHTML = ('<?xml version="1.0" encoding="utf-8"?>\n'
         '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">'
         '<head><title>t</title></head><body>{body}</body></html>')


def make_epub(path: Path, docs: dict[str, str], toc: list[tuple[str, str]], title: str = 'Test Book',
              author: str = 'Jane Doe', images: dict[str, bytes] | None = None) -> Path:
    """docs：文件名 → <body> 里的 HTML（按 spine 顺序）；toc：[(标签, href)]，href 相对 OEBPS/。"""
    images = images or {}
    manifest = ['<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>']
    spine = []
    for i, name in enumerate(docs):
        manifest.append(f'<item id="d{i}" href="{name}" media-type="application/xhtml+xml"/>')
        spine.append(f'<itemref idref="d{i}"/>')
    for i, name in enumerate(images):
        manifest.append(f'<item id="i{i}" href="{name}" media-type="image/png"/>')
    opf = ('<?xml version="1.0" encoding="utf-8"?>\n'
           '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
           '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">x</dc:identifier>'
           f'<dc:title>{title}</dc:title><dc:creator>{author}</dc:creator><dc:language>en</dc:language></metadata>'
           f'<manifest>{"".join(manifest)}</manifest><spine>{"".join(spine)}</spine></package>')
    lis = ''.join(f'<li><a href="{h}">{lab}</a></li>' for lab, h in toc)
    nav = XHTML.format(body=f'<nav epub:type="toc"><ol>{lis}</ol></nav>')
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('mimetype', 'application/epub+zip')
        z.writestr('META-INF/container.xml',
                   '<?xml version="1.0"?><container version="1.0" '
                   'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
                   '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
                   '</rootfiles></container>')
        z.writestr('OEBPS/content.opf', opf)
        z.writestr('OEBPS/nav.xhtml', nav)
        for name, body in docs.items():
            z.writestr(f'OEBPS/{name}', XHTML.format(body=body))
        for name, data in images.items():
            z.writestr(f'OEBPS/{name}', data)
    return path

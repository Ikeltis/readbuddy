"""EPUB 只读访问（裁剪自缮本 epub_typesetter/book.py：只保留读取、manifest/spine、目录）。

包内文件统一用「zip 内路径」寻址（如 OEBPS/Text/c01.xhtml）。
"""
from __future__ import annotations

import posixpath
import re
import zipfile
import zlib
from dataclasses import dataclass, field
from html.entities import name2codepoint
from urllib.parse import unquote

from lxml import etree

NS = {
    'container': 'urn:oasis:names:tc:opendocument:xmlns:container',
    'opf': 'http://www.idpf.org/2007/opf',
    'dc': 'http://purl.org/dc/elements/1.1/',
    'xhtml': 'http://www.w3.org/1999/xhtml',
    'epub': 'http://www.idpf.org/2007/ops',
    'ncx': 'http://www.daisy.org/z3986/2005/ncx/',
}
XHTML_TYPES = {'application/xhtml+xml'}
_ENTITY = re.compile(rb'&([A-Za-z][A-Za-z0-9]*);')
_XML_ENTITIES = {'amp', 'lt', 'gt', 'quot', 'apos'}
MAX_ENTRY = 200 * 1024 * 1024                   # 单个文件解压后的上限（防 zip 炸弹）
MAX_TOTAL = 1024 * 1024 * 1024                  # 全部文件解压后的上限


class EpubError(Exception):
    """无法当作 EPUB 读取（不是 zip、缺 OPF、有 DRM 等）。"""


def _reason(e: Exception) -> str:
    """出错原因；OSError 的文字里常带绝对路径（如网页上传的临时文件），换成笼统说法。"""
    return '读取文件失败' if isinstance(e, OSError) else str(e)


@dataclass
class ManifestItem:
    id: str
    path: str
    media_type: str
    properties: set[str] = field(default_factory=set)
    linear: bool = True


def _fix_entities(data: bytes) -> bytes:
    """把 &nbsp; 这类 HTML 实体换成数字引用，XML 解析器才认识。"""
    def rep(m: re.Match) -> bytes:
        name = m.group(1).decode()
        if name in _XML_ENTITIES:
            return m.group(0)
        cp = name2codepoint.get(name)
        return f'&#{cp};'.encode() if cp else m.group(0)
    return _ENTITY.sub(rep, data)


def parse_xml(data: bytes) -> etree._Element:
    data = _fix_entities(data)
    try:
        return etree.fromstring(data, etree.XMLParser(resolve_entities=False, no_network=True))
    except etree.XMLSyntaxError:
        root = etree.fromstring(data, etree.XMLParser(resolve_entities=False, no_network=True, recover=True))
        if root is None:
            raise EpubError('有文件无法解析为 XML') from None
        return root


class Epub:
    def __init__(self, files: dict[str, bytes]):
        self.files = files
        self._trees: dict[str, etree._Element] = {}
        self.opf_path = self._find_opf()
        self.opf = self.tree(self.opf_path)

    @classmethod
    def load(cls, path) -> 'Epub':
        try:
            z = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError) as e:
            raise EpubError(f'不是有效的 EPUB：{_reason(e)}') from e
        files: dict[str, bytes] = {}
        with z:
            sizes = [i.file_size for i in z.infolist() if not i.is_dir()]
            if sum(sizes) > MAX_TOTAL or any(n > MAX_ENTRY for n in sizes):
                raise EpubError('EPUB 解压后太大')
            for info in z.infolist():
                if info.is_dir():
                    continue
                if info.flag_bits & 0x1:
                    raise EpubError(f'条目已加密（可能有 DRM）：{info.filename}')
                try:
                    files[info.filename] = z.read(info)
                except (zipfile.BadZipFile, zlib.error, OSError, EOFError, NotImplementedError) as e:
                    raise EpubError(f'EPUB 文件已损坏，读不出 {info.filename}：{_reason(e)}') from None
        return cls(files)

    def _find_opf(self) -> str:
        raw = self.files.get('META-INF/container.xml')
        if raw is not None:
            for rf in parse_xml(raw).iter(f'{{{NS["container"]}}}rootfile'):
                p = unquote(rf.get('full-path', ''))
                if p in self.files:
                    return p
        opfs = [p for p in self.files if p.lower().endswith('.opf')]
        if len(opfs) == 1:
            return opfs[0]
        raise EpubError('找不到 OPF 文件')

    @staticmethod
    def resolve(base_path: str, href: str) -> str:
        """把相对 base_path 的 href 解析为 zip 内路径（去掉 #片段、解码 %xx）。"""
        href = unquote(href.split('#', 1)[0])
        if not href:
            return base_path
        return posixpath.normpath(posixpath.join(posixpath.dirname(base_path), href))

    def tree(self, path: str) -> etree._Element:
        if path not in self._trees:
            if path not in self.files:
                raise EpubError(f'EPUB 里缺少文件：{path}（OPF 里列了，但包里没有）')
            self._trees[path] = parse_xml(self.files[path])
        return self._trees[path]

    def _meta(self, tag: str) -> str:
        el = self.opf.find(f'opf:metadata/dc:{tag}', NS)
        return ' '.join(''.join(el.itertext()).split()) if el is not None else ''

    @property
    def title(self) -> str:
        return self._meta('title')

    @property
    def author(self) -> str:
        return self._meta('creator')

    def manifest(self) -> list[ManifestItem]:
        return [ManifestItem(id=el.get('id', ''), path=self.resolve(self.opf_path, el.get('href', '')),
                             media_type=el.get('media-type', ''),
                             properties=set((el.get('properties') or '').split()))
                for el in self.opf.iterfind('opf:manifest/opf:item', NS)]

    def spine(self) -> list[ManifestItem]:
        by_id = {i.id: i for i in self.manifest()}
        out = []
        for ref in self.opf.iterfind('opf:spine/opf:itemref', NS):
            it = by_id.get(ref.get('idref', ''))
            if it is not None:
                it.linear = ref.get('linear', 'yes') != 'no'
                out.append(it)
        return out

    def _target(self, base: str, href: str) -> tuple[str, str]:
        frag = unquote(href.split('#', 1)[1]) if '#' in href else ''
        return self.resolve(base, href), frag

    def toc(self) -> list[tuple[str, str, str]]:
        """目录，按文档顺序展平：[(标签, zip 内路径, 片段 id)]。优先 EPUB3 nav，没有再用 NCX。"""
        out: list[tuple[str, str, str]] = []
        nav = next((i for i in self.manifest() if 'nav' in i.properties and i.path in self.files), None)
        if nav is not None:
            for n in self.tree(nav.path).iter(f'{{{NS["xhtml"]}}}nav'):
                if 'toc' in (n.get(f'{{{NS["epub"]}}}type') or '').split():
                    for a in n.iter(f'{{{NS["xhtml"]}}}a'):
                        if a.get('href'):
                            out.append((' '.join(''.join(a.itertext()).split()), *self._target(nav.path, a.get('href'))))
                    break
        if out:
            return out
        ncx = next((i for i in self.manifest() if i.media_type == 'application/x-dtbncx+xml' and i.path in self.files), None)
        if ncx is not None:
            for np in self.tree(ncx.path).iter(f'{{{NS["ncx"]}}}navPoint'):
                label = np.find('ncx:navLabel/ncx:text', NS)
                content = np.find('ncx:content', NS)
                if content is not None and content.get('src'):
                    text = ' '.join(''.join(label.itertext()).split()) if label is not None else ''
                    out.append((text, *self._target(ncx.path, content.get('src'))))
        return out

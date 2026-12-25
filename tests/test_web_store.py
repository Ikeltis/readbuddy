"""网页书架存储：编号、封面、meta、删除、打包。"""
import io
import os
import zipfile

import pytest
from helpers import make_epub

from readbuddy.epub import Epub
from readbuddy.web.store import Store, find_cover

DOC = {'a.xhtml': '<h2>One</h2><p>Hello there.</p>'}


def _upload(store, tmp_path, name='x.epub', **kw):
    src = make_epub(tmp_path / f'src-{len(os.listdir(tmp_path))}.epub', DOC, [('One', 'a.xhtml')], **kw)
    tmp = store.root / '.upload-test.part'
    tmp.write_bytes(src.read_bytes())
    return store.create(tmp, name)


def test_ids_from_title_and_dedupe(tmp_path):
    s = Store(tmp_path / 'data')
    assert _upload(s, tmp_path, title='The War Diary')['id'] == 'the-war-diary'
    assert _upload(s, tmp_path, title='The War Diary')['id'] == 'the-war-diary-2'
    assert _upload(s, tmp_path, title='The War Diary')['id'] == 'the-war-diary-3'
    assert _upload(s, tmp_path, 'My File.epub', title='战时日记')['id'] == 'my-file'      # 书名没有英文：用文件名
    assert _upload(s, tmp_path, '日记.epub', title='日记')['id'] == 'book'
    long = _upload(s, tmp_path, title='A' * 100)['id']
    assert long == 'a' * 60
    assert not list(s.root.glob('*.part'))


def test_meta_fields_and_update(tmp_path):
    s = Store(tmp_path / 'data')
    m = _upload(s, tmp_path, 'evil/../name.epub', title='T', author='Jane')
    assert (m['title'], m['author'], m['filename'], m['status'], m['kind']) == ('T', 'Jane', 'name.epub', 'preparing', 'analyze')
    assert s.path(m['id'], 'source.epub').is_file()
    s.update(m['id'], status='ready', total=3)
    s.add_usage(m['id'], {'calls': 2, 'input_tokens': 10, 'output_tokens': 5, 'cost': 0.25, 'cached': 9})
    s.add_usage(m['id'], {'calls': 1, 'cost': 0.5})
    m2 = s.read_meta(m['id'])
    assert m2['status'] == 'ready' and m2['total'] == 3
    assert m2['usage'] == {'calls': 3, 'input_tokens': 10, 'output_tokens': 5, 'cost': 0.75}
    assert [x['id'] for x in s.list()] == [m['id']]


@pytest.mark.parametrize('bad', ['', '../x', 'A', 'a/b', 'a_b', '-a', 'a' * 70, 'a..b', 'a\n', None])
def test_bad_ids_rejected(tmp_path, bad):
    s = Store(tmp_path / 'data')
    with pytest.raises(KeyError):
        s.path(bad)
    assert not s.exists(bad)


def test_read_meta_missing_book(tmp_path):
    with pytest.raises(KeyError):
        Store(tmp_path / 'data').read_meta('nope')


@pytest.mark.parametrize('style', ['epub3', 'epub2'])
def test_cover_found(tmp_path, style):
    epub = make_epub(tmp_path / 'c.epub', DOC, [], images={'img/c.jpg': b'JPG', 'img/b.png': b'PNG'},
                     cover='img/c.jpg', cover_style=style)
    assert find_cover(Epub.load(epub)) == ('jpg', b'JPG')
    s = Store(tmp_path / 'data')
    m = _upload(s, tmp_path, images={'img/c.jpg': b'JPG'}, cover='img/c.jpg', cover_style=style)
    assert m['cover'] == 'cover.jpg' and s.cover(m['id']).read_bytes() == b'JPG'


def test_no_cover_and_svg_ignored(tmp_path):
    assert find_cover(Epub.load(make_epub(tmp_path / 'n.epub', DOC, [], images={'img/a.png': b'P'}))) is None
    svg = make_epub(tmp_path / 's.epub', DOC, [], images={'img/c.svg': b'<svg/>'}, cover='img/c.svg')
    assert find_cover(Epub.load(svg)) is None
    s = Store(tmp_path / 'data')
    m = _upload(s, tmp_path)
    assert m['cover'] == '' and s.cover(m['id']) is None


def test_mark_interrupted(tmp_path):
    s = Store(tmp_path / 'data')
    ids = [_upload(s, tmp_path, title=f'B{i}')['id'] for i in range(5)]
    for bid, st in zip(ids, ['queued', 'preparing', 'running', 'paused', 'done']):
        s.update(bid, status=st)
    assert sorted(s.mark_interrupted()) == sorted(ids[:3])
    assert [s.read_meta(b)['status'] for b in ids] == ['interrupted'] * 3 + ['paused', 'done']


def test_zip_site_skips_symlinks_and_delete(tmp_path):
    s = Store(tmp_path / 'data')
    bid = _upload(s, tmp_path)['id']
    assert s.zip_site(bid) is None                                    # 还没有阅读页
    site = s.site_dir(bid)
    (site / 'assets').mkdir(parents=True)
    (site / 'index.html').write_text('<p>i</p>')
    (site / 'assets' / 'reader.js').write_text('//')
    secret = tmp_path / 'secret.txt'
    secret.write_text('secret')
    os.symlink(secret, site / 'leak.txt')
    os.symlink(tmp_path, site / 'leakdir')
    z = zipfile.ZipFile(io.BytesIO(s.zip_site(bid)))
    assert sorted(z.namelist()) == [f'{bid}/assets/reader.js', f'{bid}/index.html']
    s.delete(bid)
    assert not s.path(bid).exists() and secret.exists() and s.list() == []
    with pytest.raises(KeyError):
        s.delete(bid)


def test_zip_site_with_audio(tmp_path):
    s = Store(tmp_path / 'data')
    bid = _upload(s, tmp_path)['id']
    site = s.site_dir(bid)
    (site / 'audio').mkdir(parents=True)
    (site / 'index.html').write_text('<p>i</p>')
    for f in ('c1.js', 'c1.mp3', 'c2.js', 'book.m4b', 'c3.mp3.1.tmp'):           # c2 缺 mp3：不成对，不带
        (site / 'audio' / f).write_bytes(b'x')
    names = lambda audio: sorted(zipfile.ZipFile(io.BytesIO(s.zip_site(bid, audio))).namelist())
    assert names(False) == [f'{bid}/index.html']
    assert names(True) == [f'{bid}/audio/c1.js', f'{bid}/audio/c1.mp3', f'{bid}/index.html']


def test_list_skips_newline_id_dir(tmp_path):
    s = Store(tmp_path / 'data')
    (s.root / 'a\n').mkdir()
    (s.root / 'a\n' / 'meta.json').write_text('{"id": "a\\n"}')
    assert s.list() == []


def test_create_failure_cleans_up(tmp_path, monkeypatch):
    s = Store(tmp_path / 'data')
    src = make_epub(tmp_path / 'src.epub', DOC, [('One', 'a.xhtml')])
    tmp = s.root / '.upload-fail.part'
    tmp.write_bytes(src.read_bytes())

    def boom(*a, **k):
        raise OSError('disk full')
    monkeypatch.setattr(s, 'write_meta', boom)
    with pytest.raises(OSError):
        s.create(tmp, 'x.epub')
    assert not tmp.exists()
    assert list(s.root.iterdir()) == []


def test_zip_site_ignores_symlinked_dirs(tmp_path):
    s = Store(tmp_path / 'data')
    real = tmp_path / 'outside'
    (real / 'site').mkdir(parents=True)
    (real / 'site' / 'index.html').write_text('secret')
    os.symlink(real, s.root / 'linkbook')                      # 书目录是软链接
    assert s.zip_site('linkbook') is None
    m = _upload(s, tmp_path, title='Real')
    os.symlink(real / 'site', s.path(m['id'], 'site'))         # site/ 是软链接
    assert s.zip_site(m['id']) is None


def test_zip_site_tolerates_vanishing_file(tmp_path, monkeypatch):
    s = Store(tmp_path / 'data')
    m = _upload(s, tmp_path, title='Vanish')
    site = s.path(m['id'], 'site')
    site.mkdir()
    (site / 'index.html').write_text('hi')
    (site / 'gone.html').write_text('x')
    real = zipfile.ZipFile.write

    def flaky(self, filename, *a, **k):
        if str(filename).endswith('gone.html'):
            raise FileNotFoundError(filename)
        return real(self, filename, *a, **k)
    monkeypatch.setattr(zipfile.ZipFile, 'write', flaky)
    data = s.zip_site(m['id'])
    assert zipfile.ZipFile(io.BytesIO(data)).namelist() == [f"{m['id']}/index.html"]


def test_cover_ignores_tampered_meta(tmp_path):
    s = Store(tmp_path / 'data')
    m = _upload(s, tmp_path, title='Tamper')
    (s.root / 'x').write_bytes(b'x')
    s.update(m['id'], cover='../x')
    assert s.cover(m['id']) is None

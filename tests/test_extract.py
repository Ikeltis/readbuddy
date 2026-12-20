from helpers import make_epub

from readbuddy.epub import Epub
from readbuddy.extract import extract


def test_split_by_toc_anchors_and_skip_boilerplate(tmp_path):
    body = ('<section id="pg-header"><p>Project Gutenberg license blah.</p></section>'
            '<h2 id="ch1">CHAPTER I.</h2><p>It is a truth universally acknowledged.</p><p>However little known.</p>'
            '<h2 id="ch2">CHAPTER II.</h2><p>Mr. Bennet was among the earliest.</p>')
    p = make_epub(tmp_path / 'b.epub', {'text.xhtml': body},
                  [('Chapter I', 'text.xhtml#ch1'), ('Chapter II', 'text.xhtml#ch2')])
    book, images = extract(Epub.load(p))
    assert [c.title for c in book.chapters] == ['Chapter I', 'Chapter II']
    assert [c.id for c in book.chapters] == ['c1', 'c2']
    assert [x.en for x in book.chapters[0].paras] == ['It is a truth universally acknowledged.', 'However little known.']
    assert book.chapters[1].paras[0].id == 'c2-p1'
    assert images == {}


def test_front_matter_dropped_doc_level_toc(tmp_path):
    docs = {'title.xhtml': '<h1>Pride</h1><p>by Jane Austen</p>',
            'c1.xhtml': '<h1>Chapter 1</h1><p>Para one.</p>',
            'c2.xhtml': '<h1>Chapter 2</h1><p>Para two.</p>'}
    p = make_epub(tmp_path / 'b.epub', docs, [('Chapter 1', 'c1.xhtml'), ('Chapter 2', 'c2.xhtml')])
    book, _ = extract(Epub.load(p))
    assert [(c.title, [x.en for x in c.paras]) for c in book.chapters] == [
        ('Chapter 1', ['Para one.']), ('Chapter 2', ['Para two.'])]


def test_images_noterefs_footnotes_nested(tmp_path):
    body = ('<h1>One</h1><p><img src="img/a.png" alt=""/></p>'
            '<p>Text <a epub:type="noteref" href="#n1">1</a> here.</p>'
            '<aside epub:type="footnote" id="n1"><p>Note.</p></aside>'
            '<div><p>Nested <i>para</i>.</p></div><p>* * *</p>')
    p = make_epub(tmp_path / 'b.epub', {'c1.xhtml': body}, [('One', 'c1.xhtml')], images={'img/a.png': b'PNG'})
    book, images = extract(Epub.load(p))
    paras = book.chapters[0].paras
    assert [(x.id, x.kind) for x in paras] == [('c1-p1', 'image'), ('c1-p2', 'text'), ('c1-p3', 'text')]
    assert paras[0].src == 'images/a.png' and images == {'images/a.png': b'PNG'}
    assert paras[1].en == 'Text here.' and paras[2].en == 'Nested para.'


def test_no_toc_falls_back_to_documents(tmp_path):
    docs = {'a.xhtml': '<h2>The Start</h2><p>Alpha.</p>', 'b.xhtml': '<p>Beta.</p>'}
    book, _ = extract(Epub.load(make_epub(tmp_path / 'b.epub', docs, [])))
    assert [c.title for c in book.chapters] == ['The Start', 'Part 2']
    assert book.title == 'Test Book' and book.author == 'Jane Doe'


def test_mixed_content_in_containers_kept(tmp_path):
    body = ('<h1>One</h1><div>Intro text <i>here</i><p>Para.</p>tail words</div>'
            '<ul><li>Item<ul><li>Sub</li></ul></li></ul>')
    p = make_epub(tmp_path / 'b.epub', {'c1.xhtml': body}, [('One', 'c1.xhtml')])
    book, _ = extract(Epub.load(p))
    assert [x.en for x in book.chapters[0].paras] == ['Intro text here', 'Para.', 'tail words', 'Item', 'Sub']


def test_toc_entry_on_skipped_content_ignored(tmp_path):
    docs = {'title.xhtml': '<section epub:type="titlepage" id="tp"><h1>Pride</h1></section>',
            'c1.xhtml': '<p>Epigraph line.</p><h2 id="ch1">Chapter 1</h2><p>Body.</p>'}
    p = make_epub(tmp_path / 'b.epub', docs, [('Titlepage', 'title.xhtml#tp'), ('Chapter 1', 'c1.xhtml#ch1')])
    book, _ = extract(Epub.load(p))
    assert [(c.title, [x.en for x in c.paras]) for c in book.chapters] == [('Chapter 1', ['Body.'])]


def test_empty_document_toc_entry_ignored(tmp_path):
    docs = {'blank.xhtml': '<p>* * *</p>', 'c1.xhtml': '<p>Body.</p>'}
    p = make_epub(tmp_path / 'b.epub', docs, [('Blank', 'blank.xhtml')])
    book, _ = extract(Epub.load(p))
    assert [c.title for c in book.chapters] == ['Part 1']


def test_heading_after_leading_image_stripped(tmp_path):
    body = '<p><img src="img/a.png"/></p><h2>CHAPTER I.</h2><p>Text.</p>'
    p = make_epub(tmp_path / 'b.epub', {'c1.xhtml': body}, [('Chapter I', 'c1.xhtml')], images={'img/a.png': b'PNG'})
    book, _ = extract(Epub.load(p))
    paras = book.chapters[0].paras
    assert [x.kind for x in paras] == ['image', 'text'] and [x.en for x in paras if x.kind == 'text'] == ['Text.']


def test_missing_fragment_falls_back_to_document(tmp_path):
    docs = {'c1.xhtml': '<p>One.</p>', 'c2.xhtml': '<p>Two.</p>'}
    p = make_epub(tmp_path / 'b.epub', docs, [('Chapter 1', 'c1.xhtml#gone'), ('Chapter 2', 'c2.xhtml')])
    book, _ = extract(Epub.load(p))
    assert [(c.title, [x.en for x in c.paras]) for c in book.chapters] == [
        ('Chapter 1', ['One.']), ('Chapter 2', ['Two.'])]


def test_linked_image_in_container_kept(tmp_path):
    body = '<h1>One</h1><div><a href="x"><img src="img/a.png"/></a><p>Hello there.</p></div>'
    p = make_epub(tmp_path / 'b.epub', {'c1.xhtml': body}, [('One', 'c1.xhtml')], images={'img/a.png': b'PNG'})
    book, _ = extract(Epub.load(p))
    assert [x.kind for x in book.chapters[0].paras] == ['image', 'text']


def test_inline_wrapping_blocks_split(tmp_path):
    body = '<h1>One</h1><span><p>A.</p><p>B.</p></span>'
    p = make_epub(tmp_path / 'b.epub', {'c1.xhtml': body}, [('One', 'c1.xhtml')])
    book, _ = extract(Epub.load(p))
    assert [x.en for x in book.chapters[0].paras] == ['A.', 'B.']


def test_no_space_inside_word_split_by_inline_tag(tmp_path):
    body = '<h1>One</h1><div>Truly un<b>believ</b>able.<p>Next.</p></div>'
    p = make_epub(tmp_path / 'b.epub', {'c1.xhtml': body}, [('One', 'c1.xhtml')])
    book, _ = extract(Epub.load(p))
    assert [x.en for x in book.chapters[0].paras] == ['Truly unbelievable.', 'Next.']


def test_missing_fragment_in_empty_document_ignored(tmp_path):
    docs = {'blank.xhtml': '<p>* * *</p>', 'c2.xhtml': '<p>Two.</p>'}
    p = make_epub(tmp_path / 'b.epub', docs, [('Chapter 2', 'c2.xhtml'), ('Blank', 'blank.xhtml#gone')])
    book, _ = extract(Epub.load(p))
    assert [c.title for c in book.chapters] == ['Chapter 2']


def test_clean_title():
    from readbuddy.extract import _clean_title
    assert _clean_title('I hope Mr. Bingley will like it. CHAPTER II.') == 'CHAPTER II.'
    assert _clean_title('He rode a black horse. CHAPTER III.') == 'CHAPTER III.'
    assert _clean_title('Chapter I.') == 'Chapter I.'
    assert _clean_title('The Ball') == 'The Ball'
    assert _clean_title('PRIDE. and PREJUDICE') == 'PRIDE. and PREJUDICE'


def test_toc_label_with_caption_cleaned(tmp_path):
    body = ('<h2 id="ch3">CHAPTER III.</h2><p>Not all that Mrs. Bennet could do.</p>')
    p = make_epub(tmp_path / 'b.epub', {'text.xhtml': body},
                  [('He rode a black horse. CHAPTER III.', 'text.xhtml#ch3')])
    book, _ = extract(Epub.load(p))
    assert [c.title for c in book.chapters] == ['CHAPTER III.']


def test_spine_item_missing_from_zip_is_epuberror(tmp_path):
    import zipfile

    import pytest

    from readbuddy.epub import EpubError
    src = make_epub(tmp_path / 'a.epub', {'a.xhtml': '<p>Hi there.</p>', 'b.xhtml': '<p>Gone.</p>'}, [])
    dst = tmp_path / 'b.epub'
    with zipfile.ZipFile(src) as zi, zipfile.ZipFile(dst, 'w') as zo:
        for info in zi.infolist():
            if info.filename != 'OEBPS/b.xhtml':
                zo.writestr(info, zi.read(info))
    with pytest.raises(EpubError, match='b.xhtml'):
        extract(Epub.load(dst))


def _chapters(p):
    book, _ = extract(Epub.load(p))
    return book, [(c.title, [x.en for x in c.paras]) for c in book.chapters]


def test_skip_doc_by_mark(tmp_path):
    docs = {'c1.xhtml': '<p>Body one.</p>',
            'legal.xhtml': '<section epub:type="copyright-page"><p>Some legal words here.</p></section>'}
    book, chs = _chapters(make_epub(tmp_path / 'b.epub', docs, [('One', 'c1.xhtml'), ('Legal', 'legal.xhtml')]))
    assert chs == [('One', ['Body one.'])]
    assert book.skipped_docs == [('legal.xhtml', '标记（copyright-page）')]


def test_skip_doc_by_file_name_and_toc_label(tmp_path):
    docs = {'c1.xhtml': '<p>Body one.</p>',
            '02_eCopyright.xhtml': '<p>Bloomsbury Children’s Books.</p>',
            'extra.xhtml': '<p>More from this author.</p>',
            '66_BM.xhtml': '<p>If you’d like to help, Bloomsbury invites readers to support the work.</p>'}
    toc = [('One', 'c1.xhtml'), ('eCopyright', '02_eCopyright.xhtml'), ('Also by Jane Doe', 'extra.xhtml')]
    book, chs = _chapters(make_epub(tmp_path / 'b.epub', docs, toc))
    assert chs == [('One', ['Body one.'])]                       # 广告不再混进前一章
    assert book.skipped_docs == [('02_eCopyright.xhtml', '名称（copyright）'), ('extra.xhtml', '名称（alsoby）'),
                                 ('66_BM.xhtml', '名称（bm）')]


def test_short_names_only_match_whole(tmp_path):
    docs = {'c1.xhtml': '<p>Body one.</p>', 'bmw_road.xhtml': '<p>Road trip.</p>', 'c03_ad.xhtml': '<p>Advent.</p>'}
    book, chs = _chapters(make_epub(tmp_path / 'b.epub', docs, [('One', 'c1.xhtml'), ('Road', 'bmw_road.xhtml'),
                                                                ('Advent', 'c03_ad.xhtml')]))
    assert [t for t, _ in chs] == ['One', 'Road', 'Advent'] and book.skipped_docs == []


def test_skip_doc_by_content_signals(tmp_path):
    imprint = ('<p>First published 2022 by Example Publishing Plc</p><p>Text © 2022 A. Author</p>'
               '<p>Cover © 2022 B. Artist</p><p>ISBN: 978-1-0000-0000-0</p>')
    docs = {'c1.xhtml': '<p>Body one.</p>', 'x9.xhtml': imprint}
    book, chs = _chapters(make_epub(tmp_path / 'b.epub', docs, [('One', 'c1.xhtml'), ('Info', 'x9.xhtml')]))
    assert chs == [('One', ['Body one.'])]
    assert book.skipped_docs == [('x9.xhtml', '内容特征（ISBN、©×2、出版社）')]


def test_content_signals_need_two_and_short_doc(tmp_path):
    thanks = ('<p>Thanks to everyone at Example Press for their help.</p>'
              '<p>And to my family, always.</p>')
    long_doc = '<p>' + 'word ' * 420 + 'ISBN 1 © ©</p>'
    docs = {'ack.xhtml': thanks, 'long.xhtml': long_doc}
    book, chs = _chapters(make_epub(tmp_path / 'b.epub', docs, [('Acknowledgments', 'ack.xhtml'),
                                                                ('Long', 'long.xhtml')]))
    assert [t for t, _ in chs] == ['Acknowledgments', 'Long'] and book.skipped_docs == []


def test_toc_label_with_fragment_does_not_skip_doc(tmp_path):
    docs = {'doc.xhtml': '<h2 id="c1">Chapter 1</h2><p>First.</p><h2 id="c9">Copyright</h2><p>Nine.</p>'}
    book, chs = _chapters(make_epub(tmp_path / 'b.epub', docs, [('Chapter 1', 'doc.xhtml#c1'),
                                                                ('Copyright', 'doc.xhtml#c9')]))
    assert [t for t, _ in chs] == ['Chapter 1', 'Copyright'] and book.skipped_docs == []


def test_name_matching_is_word_level():
    from readbuddy.extract import _label_hit, _stem_hit
    for label in ['Imprinting', 'Ad Astra', 'AD 79', 'Mother Books', 'Also Byron', 'Copyrighted Love']:
        assert _label_hit(label) == '', label
    for label in ['Copyright', 'Also by Jane Doe', 'About the Publisher']:
        assert _label_hit(label), label
    for stem in ['02_eCopyright', 'imprint', '66_BM']:
        assert _stem_hit(stem), stem
    for stem in ['chapter_ad', 'bmw_road', 'imprinting']:
        assert _stem_hit(stem) == '', stem


def test_content_signals_need_a_strong_one(tmp_path):
    ack = '<p>Thanks to Penguin Press for their help. See www.author.com for more.</p>'
    rights = '<p>All rights reserved.</p><p>ISBN 978-1-0000-0000-0</p>'
    marks = '<p>© 2022 Author. Art © 2022 Artist.</p><p>Visit www.example.com</p>'
    docs = {'ack.xhtml': ack, 'r.xhtml': rights, 'm.xhtml': marks}
    book, chs = _chapters(make_epub(tmp_path / 'b.epub', docs, [('Acknowledgments', 'ack.xhtml'),
                                                                ('R', 'r.xhtml'), ('M', 'm.xhtml')]))
    assert [t for t, _ in chs] == ['Acknowledgments']
    assert [f for f, _ in book.skipped_docs] == ['r.xhtml', 'm.xhtml']


def test_title_paragraph_removed_and_subtitle(tmp_path):
    day6 = ('<p class="C271"><span id="page_79"/>Day 6</p>'
            '<p class="C278"><em>A Beautiful Dream • A Terrible Bit of News • Our Flat is Gone</em></p>'
            '<p>I had a wonderful dream last night.</p>')
    bday = '<p><em><span id="page_21"/>My Birthday • My Life</em></p><p>I wake up early.</p>'
    docs = {'22_Day_6.xhtml': day6, '09_b.xhtml': bday}
    book, chs = _chapters(make_epub(tmp_path / 'b.epub', docs, [('Day 6', '22_Day_6.xhtml'),
                                                                ('My Birthday • My Life', '09_b.xhtml')]))
    assert chs == [('Day 6', ['I had a wonderful dream last night.']), ('My Birthday • My Life', ['I wake up early.'])]
    assert book.chapters[0].subtitle == 'A Beautiful Dream • A Terrible Bit of News • Our Flat is Gone'
    assert book.chapters[1].subtitle == ''


def test_title_paragraph_different_from_toc_kept(tmp_path):
    docs = {'c1.xhtml': '<p>Day Six</p><p><em>A dream</em></p><p>Body.</p>'}
    book, chs = _chapters(make_epub(tmp_path / 'b.epub', docs, [('Day 6', 'c1.xhtml')]))
    assert chs == [('Day 6', ['Day Six', 'A dream', 'Body.'])]          # 章名没认出来 → 也不找副标题
    assert book.chapters[0].subtitle == ''


def test_subtitle_conditions(tmp_path):
    cases = {
        'long': '<p><em>' + 'word ' * 26 + '</em></p>',                 # 超过 25 个词
        'plain': '<p>A Beautiful Dream</p>',                              # 不在强调标签里
        'mixed': '<p><em>A Beautiful</em> Dream</p>',                     # 只有一部分在强调标签里
        'period': '<p><em>It was a dream.</em></p>',                      # 句号结尾
        'ellipsis': '<p><em>It was a dream…</em></p>',                    # 省略号结尾
        'colon': '<p><em>General note on the diary:</em></p>',            # 冒号结尾（引出下文）
        'caps': '<p><strong><small>COUNTDOWN TO WAR</small></strong></p>',  # 全大写（新闻标题）
    }
    docs = {f'{k}.xhtml': f'<p>{k}</p>{v}<p>Body.</p>' for k, v in cases.items()}
    docs['ok.xhtml'] = '<h2>ok</h2><p><b>Horror • <i>War</i></b></p><p>Body.</p>'      # h 标签章名后也认副标题
    docs['last.xhtml'] = '<p>last</p><p><em>For Granny</em></p>'                       # 后面没有正文：不当副标题
    book, _ = extract(Epub.load(make_epub(tmp_path / 'b.epub', docs, [(k[:-6], k) for k in docs])))
    subs = {c.title: c.subtitle for c in book.chapters}
    assert subs == {**{k: '' for k in cases}, 'ok': 'Horror • War', 'last': ''}
    assert [x.en for x in book.chapters[-1].paras] == ['For Granny']


def test_title_only_section_page_kept(tmp_path):
    docs = {'07_BEFORE.xhtml': '<p><span>BEFORE</span></p>', 'c1.xhtml': '<p>Day 1</p><p>Body.</p>'}
    _, chs = _chapters(make_epub(tmp_path / 'b.epub', docs, [('BEFORE', '07_BEFORE.xhtml'), ('Day 1', 'c1.xhtml')]))
    assert chs == [('BEFORE', []), ('Day 1', ['Body.'])]                  # 分部页保持一章一页，只是没有正文段落


def test_subtitle_must_follow_title_directly(tmp_path):
    body = ('<p>IRELAND</p><div><p><img src="img/map.png"/></p><p><strong>Key</strong></p>'
            '<p><img src="img/car.png"/> <strong>Car</strong></p></div><p>Body.</p>')
    p = make_epub(tmp_path / 'b.epub', {'c1.xhtml': body}, [('IRELAND', 'c1.xhtml')],
                  images={'img/map.png': b'PNG', 'img/car.png': b'PNG2'})
    book, _ = extract(Epub.load(p))
    ch = book.chapters[0]
    assert ch.subtitle == '' and [x.en for x in ch.paras if x.kind == 'text'] == ['Key', 'Car', 'Body.']

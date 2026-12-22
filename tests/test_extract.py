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


DIARY = ('<p>Day 1</p>'
         '<p>Kharkiv<sup><a href="notes.xhtml#id_103"><span id="id_102">1</span></a></sup> has loads of places.</p>'
         '<p>Okhtyrka <sup><a href="notes.xhtml#id_68"><span id="id_67">2</span></a></sup> was hit by a bomb '
         '<sup><a href="notes.xhtml#id_66"><span id="id_65">3</span></a></sup></p>'
         '<p>See page <a href="notes.xhtml#id_66">12</a> and <a href="http://example.com/#x">4</a>.</p>')
NOTES = ('<p>Notes</p>'
         '<p class="C355"><a href="d1.xhtml#id_102"><span id="id_103">1</span></a>. Kharkiv is the second-largest city.</p>'
         '<p class="C355"><a href="d1.xhtml#id_67"><span id="id_68">2</span></a>. Okhtyrka is a Hero City.</p>'
         '<p class="C355"><a href="d1.xhtml#id_65"><span id="page_232"/><span id="id_66">3</span></a>. A vacuum bomb.</p>')


def _diary_book(tmp_path, diary=DIARY, notes=NOTES):
    p = make_epub(tmp_path / 'b.epub', {'d1.xhtml': diary, 'notes.xhtml': notes},
                  [('Day 1', 'd1.xhtml'), ('Notes', 'notes.xhtml')])
    return extract(Epub.load(p))[0]


def test_footnote_refs_removed_from_text_with_offsets(tmp_path):
    book = _diary_book(tmp_path)
    p1, p2, p3 = book.chapters[0].paras
    assert p1.en == 'Kharkiv has loads of places.'
    assert [(r.start, r.label, r.target) for r in p1.refs] == [(7, '1', 'c2-p1')]
    assert p2.en == 'Okhtyrka was hit by a bomb'                     # 编号前的空格一起去掉，不留双空格
    assert [(r.start, r.label, r.target) for r in p2.refs] == [(8, '2', 'c2-p2'), (len(p2.en), '3', 'c2-p3')]
    assert p3.en == 'See page 12 and 4.' and p3.refs == []           # 不在 sup 里、目标也不链回来：普通数字链接
    assert '1' not in p1.en and all(r.start <= len(p.en) for p in (p1, p2) for r in p.refs)


def test_notes_strip_leading_number_and_backlink(tmp_path):
    notes = _diary_book(tmp_path).chapters[1]
    assert notes.title == 'Notes'
    assert [(x.en, x.backref, x.refs) for x in notes.paras] == [
        ('Kharkiv is the second-largest city.', 'c1-p1', []),
        ('Okhtyrka is a Hero City.', 'c1-p2', []),
        ('A vacuum bomb.', 'c1-p2', [])]


def test_backlinked_ref_without_sup_counts(tmp_path):
    diary = '<p>Day 1</p><p>Sumy<a id="r4" href="notes.xhtml#n4">4</a> is near.</p>'
    notes = '<p>Notes</p><p id="n4"><a href="d1.xhtml#r4">4</a> Sumy is a city.</p>'
    book = _diary_book(tmp_path, diary, notes)
    p = book.chapters[0].paras[0]
    assert (p.en, [(r.start, r.label, r.target) for r in p.refs]) == ('Sumy is near.', [(4, '4', 'c2-p1')])
    assert [(x.en, x.backref) for x in book.chapters[1].paras] == [('Sumy is a city.', 'c1-p1')]


def test_sup_link_rules(tmp_path):
    diary = ('<p>Day 1</p><p>A<sup><a href="notes.xhtml#n1">*</a></sup> b<sup><a href="notes.xhtml#n1">1234</a></sup>'
             ' c<sup><a href="notes.xhtml#n1">ab</a></sup> d<sup><a href="notes.xhtml">5</a></sup>.</p>')
    book = _diary_book(tmp_path, diary, '<p>Notes</p><p id="n1">A note.</p>')
    p = book.chapters[0].paras[0]
    # * 算；超过 3 个字符、不是数字和符号、没有锚点的都不算
    assert p.en == 'A b1234 cab d5.' and [(r.label, r.target) for r in p.refs] == [('*', 'c2-p1')]


def test_ref_target_missing_keeps_label_out(tmp_path):
    diary = '<p>Day 1</p><p>Text<sup><a href="notes.xhtml#gone">7</a></sup> here.</p>'
    book = _diary_book(tmp_path, diary, '<p>Notes</p><p>Nothing.</p>')
    p = book.chapters[0].paras[0]
    assert p.en == 'Text here.' and [(r.start, r.label, r.target) for r in p.refs] == [(4, '7', '')]


def test_ref_into_skipped_document_has_no_target(tmp_path):
    diary = '<p>Day 1</p><p>Text<sup><a href="copyright.xhtml#c1">1</a></sup> here.</p>'
    p = make_epub(tmp_path / 'b.epub', {'d1.xhtml': diary, 'copyright.xhtml': '<p id="c1">All rights reserved.</p>'},
                  [('Day 1', 'd1.xhtml')])
    para = extract(Epub.load(p))[0].chapters[0].paras[0]
    assert para.en == 'Text here.' and [(r.label, r.target) for r in para.refs] == [('1', '')]


def test_noteref_typed_recorded_and_mixed_container(tmp_path):
    body = ('<h1>One</h1><p>Text <a epub:type="noteref" href="#n1">1</a> here.</p>'
            '<aside epub:type="footnote" id="n1"><p>Note.</p></aside>'
            '<div>Mixed<sup><a href="#m1">2</a></sup> words<p id="m1">Target para.</p></div>')
    p = make_epub(tmp_path / 'b.epub', {'c1.xhtml': body}, [('One', 'c1.xhtml')])
    paras = extract(Epub.load(p))[0].chapters[0].paras
    assert [(x.en, [(r.start, r.label, r.target) for r in x.refs]) for x in paras] == [
        ('Text here.', [(4, '1', '')]),                     # 脚注本身被跳过 → 找不到目标
        ('Mixed words', [(5, '2', 'c1-p3')]),
        ('Target para.', [])]


def _no_refs(paras):
    return [(x.en, x.refs, x.backref) for x in paras]


def test_cross_referenced_paragraphs_are_not_footnotes(tmp_path):
    body = ('<h1>Rules</h1><p id="p5">Rule five, see para <a href="#p12">12</a> below.</p>'
            '<p id="p12">Rule twelve, as in para <a href="#p5">5</a> above.</p>')
    p = make_epub(tmp_path / 'b.epub', {'c1.xhtml': body}, [('Rules', 'c1.xhtml')])
    assert _no_refs(extract(Epub.load(p))[0].chapters[0].paras) == [
        ('Rule five, see para 12 below.', [], ''), ('Rule twelve, as in para 5 above.', [], '')]


def test_cross_referenced_list_items_are_not_footnotes(tmp_path):
    body = ('<h1>Steps</h1><ol><li id="s1">Step one, then go to <a href="#s3">3</a>.</li>'
            '<li id="s2">Step two.</li><li id="s3">Step three, back to <a href="#s1">1</a>.</li></ol>')
    p = make_epub(tmp_path / 'b.epub', {'c1.xhtml': body}, [('Steps', 'c1.xhtml')])
    assert _no_refs(extract(Epub.load(p))[0].chapters[0].paras) == [
        ('Step one, then go to 3.', [], ''), ('Step two.', [], ''), ('Step three, back to 1.', [], '')]


def test_contents_page_linked_both_ways_is_not_footnotes(tmp_path):
    contents = '<p>Contents</p><p id="t1"><a href="c1.xhtml#c1">1</a> The Storm begins</p>'
    c1 = '<p id="c1"><a href="contents.xhtml#t1">1</a> The Storm begins</p><p>It rained.</p>'
    p = make_epub(tmp_path / 'b.epub', {'contents.xhtml': contents, 'c1.xhtml': c1},
                  [('Contents', 'contents.xhtml'), ('Chapter 1', 'c1.xhtml')])
    book = extract(Epub.load(p))[0]
    assert _no_refs(book.chapters[0].paras) == [('1 The Storm begins', [], '')]
    assert _no_refs(book.chapters[1].paras) == [('1 The Storm begins', [], ''), ('It rained.', [], '')]


def test_paragraph_starting_with_footnote_ref_keeps_it(tmp_path):
    diary = '<p>Day 1</p><p><sup><a id="r1" href="notes.xhtml#n1">1</a></sup> Starting line here.</p>'
    notes = '<p>Notes</p><p id="n1"><a href="d1.xhtml#r1">1</a>. A note.</p>'
    book = _diary_book(tmp_path, diary, notes)
    p = book.chapters[0].paras[0]
    assert (p.en, [(r.start, r.label, r.target) for r in p.refs], p.backref) == (
        'Starting line here.', [(0, '1', 'c2-p1')], '')
    assert [(x.en, x.backref) for x in book.chapters[1].paras] == [('A note.', 'c1-p1')]


def test_target_in_dropped_block_at_document_end_not_next_document(tmp_path):
    diary = '<p>Day 1</p><p>Text<sup><a href="notes.xhtml#n1">1</a></sup> here.</p>'
    p = make_epub(tmp_path / 'b.epub', {'d1.xhtml': diary, 'notes.xhtml': '<p>Notes</p><p id="n1">1.</p>',
                                        'd2.xhtml': '<p>Other text.</p>'},
                  [('Day 1', 'd1.xhtml'), ('Notes', 'notes.xhtml')])
    book = extract(Epub.load(p))[0]
    assert [x.en for x in book.chapters[1].paras] == ['Other text.']
    assert [(r.label, r.target) for r in book.chapters[0].paras[0].refs] == [('1', '')]


def _sumy(tmp_path, diary, notes):
    book = _diary_book(tmp_path, diary, notes)
    return book.chapters[0].paras[0], [(x.en, x.refs, x.backref) for x in book.chapters[1].paras]


SUMY = '<p>Day 1</p><p>Sumy<sup><a id="r" href="notes.xhtml#n">4</a></sup> is near.</p>'


def test_note_starting_with_sup_backlink_is_backlink(tmp_path):
    body, notes = _sumy(tmp_path, SUMY, '<p>Notes</p><p id="n"><sup><a href="d1.xhtml#r">4</a></sup> Sumy note.</p>')
    assert (body.en, [(r.start, r.label, r.target) for r in body.refs]) == ('Sumy is near.', [(4, '4', 'c2-p1')])
    assert notes == [('Sumy note.', [], 'c1-p1')]


def test_note_starting_with_sup_backlink_id_on_link(tmp_path):
    body, notes = _sumy(tmp_path, SUMY, '<p>Notes</p><p><sup><a id="n" href="d1.xhtml#r">4</a></sup> Sumy note.</p>')
    assert [(r.label, r.target) for r in body.refs] == [('4', 'c2-p1')]
    assert notes == [('Sumy note.', [], 'c1-p1')]


def test_note_backlink_to_paragraph_of_ref_without_id(tmp_path):
    diary = '<p>Day 1</p><p id="p3">Sumy<sup><a href="notes.xhtml#n">4</a></sup> is near.</p>'
    body, notes = _sumy(tmp_path, diary, '<p>Notes</p><p id="n"><a href="d1.xhtml#p3">4</a>. Sumy note.</p>')
    assert (body.en, [(r.label, r.target) for r in body.refs]) == ('Sumy is near.', [('4', 'c2-p1')])
    assert notes == [('Sumy note.', [], 'c1-p1')]


def test_trailing_backlink_glyph_in_aside(tmp_path):
    diary = '<p>Day 1</p><p>Sumy<a id="r" href="notes.xhtml#n">4</a> is near.</p>'
    body, notes = _sumy(tmp_path, diary, '<p>Notes</p><aside id="n"><p>Sumy note.</p><a href="d1.xhtml#r">↩</a></aside>')
    assert (body.en, [(r.label, r.target) for r in body.refs]) == ('Sumy is near.', [('4', 'c2-p1')])
    assert notes == [('Sumy note.', [], 'c1-p1')]


def test_trailing_backlink_glyph_in_list_item(tmp_path):
    notes = '<p>Notes</p><ol><li id="n"><p>Sumy note. <a href="d1.xhtml#r">↩</a></p></li></ol>'
    body, notes = _sumy(tmp_path, SUMY, notes)
    assert [(r.label, r.target) for r in body.refs] == [('4', 'c2-p1')]
    assert notes == [('Sumy note.', [], 'c1-p1')]


def test_mutual_glyph_links_do_not_recurse(tmp_path):
    body = '<h1>One</h1><p>Go top <a id="b" href="#t">↑</a></p><p>Top para <a id="t" href="#b">↑</a></p>'
    p = make_epub(tmp_path / 'b.epub', {'c1.xhtml': body}, [('One', 'c1.xhtml')])
    assert _no_refs(extract(Epub.load(p))[0].chapters[0].paras) == [('Go top ↑', [], ''), ('Top para ↑', [], '')]


def test_mutual_glyph_links_across_documents_do_not_recurse(tmp_path):
    p = make_epub(tmp_path / 'b.epub', {'a.xhtml': '<p>Text <a id="x" href="b.xhtml#y">back</a></p>',
                                        'b.xhtml': '<p>More <a id="y" href="a.xhtml#x">back</a></p>'},
                  [('A', 'a.xhtml'), ('B', 'b.xhtml')])
    book = extract(Epub.load(p))[0]
    assert [_no_refs(c.paras) for c in book.chapters] == [[('Text back', [], '')], [('More back', [], '')]]


def test_trailing_glyph_with_text_after_is_kept(tmp_path):
    notes = '<p>Notes</p><ol><li id="n"><p>Sumy note. <a href="d1.xhtml#r">↩</a> More.</p></li></ol>'
    body, notes = _sumy(tmp_path, SUMY, notes)
    assert [(r.label, r.target) for r in body.refs] == [('4', 'c2-p1')]
    assert notes == [('Sumy note. ↩ More.', [], '')]


def test_trailing_glyph_pointing_at_non_ref_is_kept(tmp_path):
    diary = '<p>Day 1</p><p id="p">Sumy<sup><a id="r" href="notes.xhtml#n">4</a></sup> is near.</p>'
    notes = '<p>Notes</p><ol><li id="n"><p>Sumy note. <a href="d1.xhtml#p">↩</a></p></li></ol>'
    body, notes = _sumy(tmp_path, diary, notes)
    assert [(r.label, r.target) for r in body.refs] == [('4', 'c2-p1')]
    assert notes == [('Sumy note. ↩', [], '')]


def test_many_endnotes_with_trailing_glyph_are_fast(tmp_path):
    # 性能护栏：2000 条注释，每条末尾一个 ↩。阈值故意放宽（3 秒），只防按整篇文档扫描那种退化。
    import time
    n = 2000
    diary = '<p>Day 1</p>' + ''.join(
        f'<p>Line {i}<sup><a id="r{i}" href="notes.xhtml#n{i}">{i % 900 + 1}</a></sup>.</p>' for i in range(n))
    notes = '<p>Notes</p><ol>' + ''.join(
        f'<li id="n{i}"><p>Note {i}. <a href="d1.xhtml#r{i}">↩</a></p></li>' for i in range(n)) + '</ol>'
    p = make_epub(tmp_path / 'b.epub', {'d1.xhtml': diary, 'notes.xhtml': notes},
                  [('Day 1', 'd1.xhtml'), ('Notes', 'notes.xhtml')])
    ep = Epub.load(p)
    t0 = time.perf_counter()
    book = extract(ep)[0]
    elapsed = time.perf_counter() - t0
    assert sum(len(x.refs) for x in book.chapters[0].paras) == n
    assert all(x.backref for x in book.chapters[1].paras) and len(book.chapters[1].paras) == n
    assert elapsed < 3, f'extract took {elapsed:.1f}s'


# ---- 性能护栏（阈值故意放宽，只防平方级退化）：一个 div 里几千条用 <br/> 隔开的条目 ----

def _timed_extract(p):
    import time
    ep = Epub.load(p)
    t0 = time.perf_counter()
    book = extract(ep)[0]
    return book, time.perf_counter() - t0


def test_perf_many_links_in_one_block_are_fast(tmp_path):
    n = 3000
    index = '<p>Index</p><div>' + ''.join(f'term, <a href="#n{i}">{i % 999 + 1}</a><br/>' for i in range(n)) + '</div>'
    index += ''.join(f'<p id="n{i}">Target {i}.</p>' for i in range(n))
    book, elapsed = _timed_extract(make_epub(tmp_path / 'b.epub', {'ix.xhtml': index}, [('Index', 'ix.xhtml')]))
    assert len(book.chapters[0].paras) == n + 1
    assert elapsed < 2, f'extract took {elapsed:.1f}s'


def test_perf_endnotes_in_one_div_are_fast(tmp_path):
    n = 3000
    diary = '<p>Day 1</p>' + ''.join(
        f'<p>Line {i}<sup><a id="r{i}" href="notes.xhtml#n{i}">{i % 999 + 1}</a></sup>.</p>' for i in range(n))
    notes = '<p>Notes</p><div>' + ''.join(
        f'<a id="n{i}" href="d1.xhtml#r{i}">{i % 999 + 1}</a>. Note {i}.<br/>' for i in range(n)) + '</div>'
    book, elapsed = _timed_extract(make_epub(tmp_path / 'b.epub', {'d1.xhtml': diary, 'notes.xhtml': notes},
                                             [('Day 1', 'd1.xhtml'), ('Notes', 'notes.xhtml')]))
    assert sum(len(x.refs) for x in book.chapters[0].paras) == n
    assert elapsed < 2, f'extract took {elapsed:.1f}s'


def test_title_paragraph_kept_when_heading_stripped(tmp_path):
    poem = ('<h2>712</h2><p>Because I could not stop for Death –</p><p>He kindly stopped for me –</p>')
    book, chs = _chapters(make_epub(tmp_path / 'b.epub', {'p712.xhtml': poem},
                                    [('Because I could not stop for Death', 'p712.xhtml')]))
    assert chs == [('Because I could not stop for Death',
                    ['Because I could not stop for Death –', 'He kindly stopped for me –'])]


def test_exact_stem_rule_only_for_files_not_in_toc(tmp_path):
    docs = {'c1.xhtml': '<p>Body one.</p>', 'bm01.xhtml': '<p>1. A note.</p>',
            '66_BM.xhtml': '<p>Bloomsbury invites readers to support the work.</p>'}
    book, chs = _chapters(make_epub(tmp_path / 'b.epub', docs, [('One', 'c1.xhtml'), ('Notes', 'bm01.xhtml')]))
    assert [t for t, _ in chs] == ['One', 'Notes']
    assert book.skipped_docs == [('66_BM.xhtml', '名称（bm）')]


def test_linked_doc_not_skipped_by_content(tmp_path):
    diary = '<p>Day 1</p><p>Sumy<sup><a id="r1" href="notes.xhtml#n1">1</a></sup> is near.</p>'
    notes = ('<p>Notes</p><p id="n1"><a href="d1.xhtml#r1">1</a>. See ISBN 978-1-0000-0000-0 '
             'and www.example.com.</p>')
    book = _diary_book(tmp_path, diary, notes)
    assert book.skipped_docs == []
    p = book.chapters[0].paras[0]
    assert (p.en, [(r.label, r.target) for r in p.refs]) == ('Sumy is near.', [('1', 'c2-p1')])


def test_subtitle_candidate_with_footnote_ref_stays_body(tmp_path):
    diary = '<h2>Day 1</h2><p><em>A dream<sup><a id="r1" href="notes.xhtml#n1">1</a></sup></em></p><p>Body.</p>'
    book = _diary_book(tmp_path, diary, '<p>Notes</p><p id="n1">A note.</p>')
    ch = book.chapters[0]
    assert ch.subtitle == ''
    assert [(x.en, [(r.label, r.target) for r in x.refs]) for x in ch.paras] == [
        ('A dream', [('1', 'c2-p1')]), ('Body.', [])]


def test_styled_title_paragraph_removed_after_heading(tmp_path):
    doc = '<h2>Chapter 1</h2><p><b>The Beginning</b></p><p>Body text here.</p>'
    book, chs = _chapters(make_epub(tmp_path / 'b.epub', {'c1.xhtml': doc}, [('The Beginning', 'c1.xhtml')]))
    assert chs == [('The Beginning', ['Body text here.'])]
    assert book.chapters[0].subtitle == ''


def test_short_title_paragraph_removed_after_bare_heading(tmp_path):
    doc = '<h2>1</h2><p>The Beginning</p><p>Body text here.</p>'
    book, chs = _chapters(make_epub(tmp_path / 'b.epub', {'c1.xhtml': doc}, [('The Beginning', 'c1.xhtml')]))
    assert chs == [('The Beginning', ['Body text here.'])]
    assert book.chapters[0].subtitle == ''


def test_whole_file_links_from_contents_do_not_protect_doc(tmp_path):
    docs = {'cont.xhtml': '<h1>Contents</h1><p><a href="c1.xhtml">One</a></p><p><a href="info.xhtml">Info</a></p>',
            'c1.xhtml': '<h2>One</h2><p>Body.</p>',
            'info.xhtml': '<p>Copyright 2020 Jane Doe. All rights reserved. ISBN 978-1-0000-0000-0. '
                          'Published by Foo Press.</p>'}
    book, chs = _chapters(make_epub(tmp_path / 'b.epub', docs, [('One', 'c1.xhtml')]))
    assert chs == [('One', ['Body.'])]
    assert [n for n, _ in book.skipped_docs] == ['info.xhtml']


def test_only_image_files_are_copied(tmp_path):
    p = make_epub(tmp_path / 'b.epub', {'a.xhtml': '<p>Hello there.</p><p><img src="evil.html"/></p>'
                                        '<p><img src="ok.png"/></p><p>More text here.</p>'},
                  [('One', 'a.xhtml')], images={'evil.html': b'<script>alert(1)</script>', 'ok.png': b'PNG'})
    book, images = extract(Epub.load(p))
    assert list(images) == ['images/ok.png']
    assert [q.src for ch in book.chapters for q in ch.paras if q.kind == 'image'] == ['images/ok.png']


def test_drop_cap_letter_spliced_back(tmp_path):
    body = ('<h2>CHAPTER III.</h2><p class="nind"><span class="letra">\n<img alt="N" src="img/n.png"/></span>OT all that '
            'Mrs. Bennet could ask was sufficient.</p>'
            '<p><img alt="M" src="img/m.png"/></p>'                                     # 只有图：照旧是插图
            '<p>The sign <img alt="x" src="img/x.png"/> means stop.</p>')                 # 不在段首：照旧是插图
    p = make_epub(tmp_path / 'b.epub', {'c1.xhtml': body}, [('Chapter III', 'c1.xhtml')],
                  images={'img/n.png': b'N', 'img/m.png': b'M', 'img/x.png': b'X'})
    book, images = extract(Epub.load(p))
    paras = book.chapters[0].paras
    assert [(x.kind, x.en or x.src) for x in paras] == [
        ('text', 'NOT all that Mrs. Bennet could ask was sufficient.'), ('image', 'images/m.png'),
        ('image', 'images/x.png'), ('text', 'The sign means stop.')]
    assert set(images) == {'images/m.png', 'images/x.png'}                             # 首字母图不再拷进阅读页


def test_drop_cap_with_opening_quote(tmp_path):
    """首字母前带开引号：引号写在替代文字里（<img alt="“I">）或写在图片前面（“<img alt="M">）。"""
    body = ('<h2>CHAPTER XIII</h2><p class="nind"><span class="letra">\n<img alt="“I" src="img/i.png"/></span>\n'
            'hope, my dear,” said Mr. Bennet.</p>'
            '<p class="nind"><span class="letra">\n“<img alt="M" src="img/m.png"/></span>Y dear Lizzy, where?”</p>')
    p = make_epub(tmp_path / 'b.epub', {'c1.xhtml': body}, [('Chapter XIII', 'c1.xhtml')],
                  images={'img/i.png': b'I', 'img/m.png': b'M'})
    book, images = extract(Epub.load(p))
    assert [x.en for x in book.chapters[0].paras] == ['“I hope, my dear,” said Mr. Bennet.', '“MY dear Lizzy, where?”']
    assert not images

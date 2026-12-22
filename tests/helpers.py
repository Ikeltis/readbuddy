"""测试用的工具：构造 EPUB、假的大模型、ECDICT 小样本。"""
import csv
import re
import zipfile
from pathlib import Path

XHTML = ('<?xml version="1.0" encoding="utf-8"?>\n'
         '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">'
         '<head><title>t</title></head><body>{body}</body></html>')


def make_epub(path: Path, docs: dict[str, str], toc: list[tuple[str, str]], title: str = 'Test Book',
              author: str = 'Jane Doe', images: dict[str, bytes] | None = None, cover: str = '',
              cover_style: str = 'epub3') -> Path:
    """docs：文件名 → <body> 里的 HTML（按 spine 顺序）；toc：[(标签, href)]，href 相对 OEBPS/。
    cover：images 里哪张是封面；cover_style='epub3' 用 properties="cover-image"，'epub2' 用 <meta name="cover">。"""
    images = images or {}
    manifest = ['<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>']
    spine = []
    for i, name in enumerate(docs):
        manifest.append(f'<item id="d{i}" href="{name}" media-type="application/xhtml+xml"/>')
        spine.append(f'<itemref idref="d{i}"/>')
    cover_meta = ''
    for i, name in enumerate(images):
        mt = 'image/jpeg' if name.endswith('.jpg') else 'image/svg+xml' if name.endswith('.svg') else 'image/png'
        props = ' properties="cover-image"' if name == cover and cover_style == 'epub3' else ''
        manifest.append(f'<item id="i{i}" href="{name}" media-type="{mt}"{props}/>')
        if name == cover and cover_style == 'epub2':
            cover_meta = f'<meta name="cover" content="i{i}"/>'
    opf = ('<?xml version="1.0" encoding="utf-8"?>\n'
           '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
           '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">x</dc:identifier>'
           f'<dc:title>{title}</dc:title><dc:creator>{author}</dc:creator><dc:language>en</dc:language>{cover_meta}</metadata>'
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


# word, phonetic, translation, tag, bnc, frq, exchange（和真 ECDICT 一样，释义里的换行是字面的 \n）
ECDICT_ROWS = [
    ('truth', 'tru:θ', 'n. 真理；事实', 'zk gk cet4', 1000, 900, 's:truths'),
    ('Truth', '', 'n. 真理（大写）', '', 0, 0, ''),
    ('fortune', 'fɔ:tʃən', 'n. 财富；运气\\n[网络] 福气', 'gk cet4 cet6 ky', 2000, 2100, 's:fortunes'),
    ('acknowledge', "ək'nɒlidʒ", 'vt. 承认；致谢', 'cet4 cet6 ky ielts', 3000, 3100,
     'd:acknowledged/p:acknowledged/3:acknowledges/i:acknowledging'),
    ('acknowledged', '', '', '', 0, 0, '0:acknowledge/1:p'),
    ('universally', "ju:ni'və:səli", 'adv. 普遍地；全体地', 'ky toefl gre', 9000, 9500, ''),
    ('rightful', "'raitful", 'adj. 合法的；正当的', 'ky', 15000, 16000, ''),
    ('chaise', 'ʃeiz', 'n. 轻便马车', '', 40000, 45000, 's:chaises'),
    ('put', 'put', 'vt. 放；安置', 'zk gk cet4', 100, 120, 'd:put/p:put/3:puts/i:putting'),
    ('putting', '', '', '', 0, 0, '0:put/1:i'),
    ('root', 'ru:t', 'n. 根', 'zk gk cet4', 800, 900, 's:roots'),
    ('down', 'daun', 'adv. 向下', 'zk gk', 50, 60, ''),
    ('the', 'ðə', 'art. 这；那', 'zk gk', 1, 1, ''),
    ('okay', '', 'int. 好', '', 3000, 3000, ''),
    ('impatiently', "im'peiʃəntli", 'adv. 不耐烦地', 'cet4', 9000, 9000, ''),
    ('let', 'let', 'vt. 让；出租', 'zk gk cet4', 100, 100, ''),
    ('good', 'gud', 'adj. 好的', 'zk gk', 80, 90, ''),
    ('aback', "ə'bæk", 'adv. 向后地；朝后地', '', 11826, 12786, ''),
    ('universal', '', 'a. 宇宙的, 全世界的, 普遍的, 一般的, 普通的, 全体的\\n[医] 通用的', 'gk cet4 cet6 ky toefl ielts',
     2968, 2642, 's:universals'),
    ('hastily', '', 'adv. 不耐烦, 忍受不了, 急躁, [表]急欲, 迫切', '', 0, 0, ''),
    ('generic', '', 'n. [医] 通用的, 万能的', '', 0, 0, ''),
    ('wordy', '', 'n. 一二三四五六七八九十, 甲乙丙丁戊己庚辛壬癸, 子丑寅卯辰巳午未申酉, 天地玄黄宇宙洪荒', '', 0, 0, ''),
    ('possession', "pə'zeʃən", 'n. 拥有；财产', 'cet4 cet6 ky', 4000, 4100, 's:possessions'),
    # 多词词条（候选短语）：后四条分别因为数字、[法] 开头、大写、连字符被过滤掉
    ('take possession of', '', '占有, 占领', '', 0, 0, ''),
    ('take part in', '', '参与, 参加\\n[经] 参加, 参与', '', 0, 0, ''),
    ('in possession of', '', '拥有, 占有', '', 0, 0, ''),
    ('in want of', '', '需要,缺少', '', 0, 0, ''),
    ('put down', '', '放下, 镇压\\n[法] 放下', '', 0, 0, ''),
    ('be fond of', '', '喜欢', '', 0, 0, ''),
    ('take 5', '', '休息五分钟', '', 0, 0, ''),
    ('single man', '', '[法] 独身男子', '', 0, 0, ''),
    ('I dare say', '', '我想, 大概', '', 0, 0, ''),
    ('take a well-earned rest', '', '好好休息', '', 0, 0, ''),
    # 动词隔词只限「动词 + 宾语 + 小品词」；虚词过滤：前五条留下，后四条丢掉
    ('have no objection to', '', '不反对', '', 0, 0, ''),
    ('give of', '', '献出', '', 0, 0, ''),
    ('be delighted with', '', '对…感到高兴', '', 0, 0, ''),
    ('at last', '', '最后, 终于', '', 0, 0, ''),
    ('as soon as', '', '一…就…', '', 0, 0, ''),
    ('have been', '', '去过', '', 0, 0, ''),
    ('he is', '', '他是', '', 0, 0, ''),
    ('such a', '', '这样的', '', 0, 0, ''),
    ('to be', '', '将来的', '', 0, 0, ''),
    # v1.3：没有名次的词靠牛津 3000 / 柯林斯星级定级（星级见 ECDICT_STARS）；多词性的词按词性挑行；缩写；单字母
    ('cannot', '', 'aux. 无法, 不能', '', 0, 0, ''),
    ('a.m.', '', '上午, 午前', '', 0, 0, ''),
    ('e.g.', '', '举例来说', '', 0, 0, ''),
    ('U.S.', '', '美国\\n[经] 美国', '', 0, 0, ''),
    ('perchance', '', 'adv. 或许, 偶然', '', 0, 0, ''),
    ('can', 'kæn', 'vt. 装罐\\nn. 罐头, 容器\\naux. 能, 可以\\n[计] 作废字符', 'zk gk toefl', 35, 37, ''),
    ('address', "ə'dres", 'n. 住址, 演说, 举止, 灵巧, 求爱\\nvt. 发表(演说或讲话), 对付, 写地址\\n[计] 地址, 寻址',
     'zk gk cet4', 1522, 1028, 'd:addressed/p:addressed/3:addresses/i:addressing'),
    ('addressed', '', '', '', 0, 0, '0:address/1:p/1:d'),
    ('say', 'sei', 'vt. 说, 讲, 念\\nvi. 说, 讲\\nn. 意见, 发言权', 'zk gk', 32, 19, 'p:said/d:said'),
    ('house', 'haus', 'n. 房子, 住宅, 家庭, 议院\\nvt. 给…房子住', 'zk gk', 200, 210, ''),
    ('grow', 'grəu', 'n. 生长期\\nvt. 种植, 使生长, 发展\\nvi. 生长, 成长, 增长', 'zk gk', 300, 310, ''),
    ('sail', 'seil', 'v. 航行, 启航, 驾驶\\nn. 帆, 帆船', 'zk gk', 1800, 1900, ''),
    ('consider', '', 'vt. 考虑, 认为, 照顾, 体谅, 尊重, 细想, 打算, 看待\\nvi. 考虑, 细想, 深思熟虑, 仔细思考', 'zk gk', 400, 410, ''),
    ('quickly', "'kwikli", 'adv. 快速地', 'zk gk', 900, 950, ''),
    ('m', '', '[计] 尾数, 主要', '', 34055, 4442, ''),
    # 定级用（和真 ECDICT 一致）：没有标签的变形（comes、rang、getting、shelling）、名词化的 -ing 词、新词
    ('cute', '', 'a. 可爱的, 聪明的', 'ielts', 11929, 4345, 't:cutest/r:cuter'),
    ('excited', '', 'a. 兴奋的, 激动的', '', 4106, 3426, 'd:excited/0:excited/1:dp/p:excited'),
    ('come', '', 'vi. 过来, 来, 到达', 'zk gk ielts', 65, 70, 'p:came/i:coming/3:comes/d:come/0:come/1:d'),
    ('comes', '', 'v. 来自；从…来（come的三单形式）', '', 0, 0, '0:come/1:3'),
    ('ring', '', 'n. 环, 铃\\nv. 按铃, 打电话', 'zk gk toefl', 1305, 1678, 'p:rang/s:rings/i:ringing/d:rung/3:rings'),
    ('rang', '', 'ring的过去式', '', 0, 0, '0:ring/1:pd'),
    ('get', '', 'vt. 得到, 获得, 变成', 'zk gk ielts', 41, 39, 'd:got/p:got/i:getting/3:gets'),
    ('getting', '', 'n. 采煤, 采掘；获得', '', 0, 0, '0:get/1:i'),
    ('shell', '', 'n. 贝壳, 炮弹\\nvt. 去壳, 炮击', 'cet4 cet6 ky toefl ielts gre', 2687, 2560,
     's:shells/i:shelling/d:shelled/p:shelled/3:shells'),
    ('shelling', '', 'n. 去壳, 炮轰', '', 17534, 16755, '0:shell/1:i/i:shelling'),
    ('long', '', 'a. 长的, 长久的\\nvi. 渴望', 'zk gk toefl', 217, 254, 'r:longer/t:longest/p:longed/i:longing/d:longed'),
    ('longing', '', 'n. 渴望, 热望\\na. 渴望的', 'cet6 toefl gre', 8159, 8143, '0:long/1:i/i:longing/s:longings'),
    # 本身也是一个词的变形（rose 是玫瑰，也是 rise 的过去式）
    ('rose', '', 'n. 玫瑰, 蔷薇\\nrise的过去式', 'zk gk cet4 cet6 ky', 23633, 2179, '0:rise/1:pd/s:roses'),
    ('rise', '', 'n. 上升, 增加\\nvi. 升起, 起身', 'zk gk cet4 cet6 ky', 727, 644, 'p:rose/i:rising/d:risen/s:rises/3:rises'),
]
# CEFR-J 词表小样本（和 v1.5 的格式一样；bogus 那行是 C1，不认）
CEFRJ_CSV = ('headword,pos,CEFR,CoreInventory 1,CoreInventory 2,Threshold\n'
             'come,verb,A1,,,\ncute,adjective,A1,,,\nexcited,adjective,A1,,,\nOK/okay,adjective,A1,,,\n'
             'OK/okay,adverb,A1,,,\nimpatiently,adverb,B2,,,\nshell,noun,A2,,,\nshell,verb,B2,,,\n'
             'truth,noun,A2,"News, lifestyles and current affairs",,\nbogus,adjective,C1,,,\n')
# 柯林斯星级、牛津 3000（只列有的）：word → (collins, oxford)
ECDICT_STARS = {'cannot': ('', '1'), 'a.m.': ('2', ''), 'e.g.': ('2', ''), 'perchance': ('1', ''), 'can': ('2', '1'),
                'address': ('4', '1'), 'say': ('5', '1'), 'house': ('5', '1')}


def write_ecdict_csv(path) -> None:
    with open(path, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['word', 'phonetic', 'definition', 'translation', 'pos', 'collins', 'oxford', 'tag',
                    'bnc', 'frq', 'exchange', 'detail', 'audio'])
        for word, ph, tr, tag, bnc, frq, ex in ECDICT_ROWS:
            collins, oxford = ECDICT_STARS.get(word, ('', ''))
            w.writerow([word, ph, '', tr, '', collins, oxford, tag, bnc, frq, ex, '', ''])


def write_legacy_db(path):
    """v1.3 之前的建库方式：没有 oxford、collins 两列（用来测旧库兼容）。"""
    import sqlite3
    con = sqlite3.connect(path)
    con.execute('CREATE TABLE d (k TEXT PRIMARY KEY, word TEXT, phonetic TEXT, translation TEXT, '
                'tag TEXT, frq INTEGER, bnc INTEGER, exchange TEXT)')
    con.executemany('INSERT OR IGNORE INTO d VALUES (?,?,?,?,?,?,?,?)',
                    [(w.lower(), w, ph, tr, tag, frq, bnc, ex) for w, ph, tr, tag, bnc, frq, ex in ECDICT_ROWS])
    con.commit()
    con.close()
    return path


IDS = re.compile(r'^\[(c\d+-p\d+)\]$', re.M)


class Cached:
    """responder 返回 Cached(结果) 表示「这次是缓存命中」（只在 use_cache=True 时算数）。"""

    def __init__(self, value):
        self.value = value


class FakeLLM:
    """假的大模型：responder(tier, content, schema, use_cache) 返回结果；返回异常实例则抛出；
    返回 Cached(结果) 模拟缓存命中（填 meta['cached']=True）。"""

    def __init__(self, responder):
        from readbuddy.llm import Usage
        self.responder = responder
        self.usage = Usage()
        self.calls: list[tuple] = []

    def ask(self, tier, system, content, schema, max_tokens=8000, use_cache=True, cache_key=None, meta=None):
        self.calls.append((tier, content, schema.__name__, use_cache, cache_key))
        r = self.responder(tier, content, schema, use_cache)
        cached = isinstance(r, Cached)
        if cached:
            r = r.value
        if meta is not None:
            meta['cached'] = cached and use_cache
        if isinstance(r, Exception):
            raise r
        return r


def make_phrase_doc(rows: list[tuple[str, str, str]]) -> bytes:
    """仿 PHRASE List 的 Word 97 .doc：表格单元格之间是不可打印字节（\\x07 是 Word 的单元格结束符），
    抽文本后每个单元格各占一行；单个字符的单元格（X）会被丢掉，和真文件一样。"""
    head = (b'\xd0\xcf\x11\xe0\x00\x00Integrated        \rList \rRank\x07Phrase\x07Frequency\r(per 100 million)'
            b'\x07Spoken general\x07Example\x07')
    body = b''.join(b'\x07'.join([r.encode(), p.encode(), f.encode(), b'* * *', b'* ', b'X',
                                  b'An example sentence.']) + b'\x07' for r, p, f in rows)
    return head + body + b'\x00\x00'


# ---------- 网页界面测试用：三章的小书 + 假大模型的回答 ----------
WEB_ZH = '这是一段足够长的中文译文，用来通过长度检查，确保不会被判为可疑的段落。'
WEB_BODY = ('<h2 id="ch1">CHAPTER I.</h2><p>It is a truth universally acknowledged, that Mr. Bennet went to London '
            'with a good fortune.</p><p>She was putting down roots.</p>'
            '<h2 id="ch2">CHAPTER II.</h2><p>Mr. Bennet was among the earliest.</p>'
            '<h2 id="ch3">CHAPTER III.</h2><p>Mr. Bennet went home at last.</p>')
WEB_TOC = [('Chapter I', 'text.xhtml#ch1'), ('Chapter II', 'text.xhtml#ch2'), ('Chapter III', 'text.xhtml#ch3')]


def web_responder(tier, content, schema, use_cache):
    """术语表、标题、正文、长难句都给出合格的回答（正文每段一个词条 universally）。"""
    from readbuddy.glossary import NameOut, NamesOut, TitleOut, TitlesOut
    from readbuddy.longsent import LongOut
    from readbuddy.translate import BatchOut, NoteOut, ParaOut
    if schema is LongOut:
        return long_answer(content)
    if schema is NamesOut:
        return NamesOut(items=[NameOut(term=t, is_name=True, zh='某名', note='')
                               for t in re.findall(r'^(.+?) ｜ \d+ ｜', content, re.M)])
    if schema is TitlesOut:
        return TitlesOut(items=[TitleOut(id=i, zh=f'第{i[1:]}章') for i in re.findall(r'^(c\d+) ｜', content, re.M)])
    return BatchOut(paras=[ParaOut(id=i, zh=WEB_ZH, notes=[NoteOut(text='universally', lemma='universally',
                                                                   kind='word', gloss='普遍地')])
                           for i in IDS.findall(content)])


# ---------- 长难句测试用：带一句真长难句的小书 + 假主模型的解析 ----------
PRIDE_LONG = ('However little known the feelings or views of such a man may be on his first entering a neighbourhood, '
              'this truth is so well fixed in the minds of the surrounding families, that he is considered as the '
              'rightful property of some one or other of their daughters.')
LONG_BODY = ('<h2 id="ch1">CHAPTER I.</h2><p>It is a truth universally acknowledged.</p><p>' + PRIDE_LONG + '</p>'
             '<h2 id="ch2">CHAPTER II.</h2><p>Mr. Bennet was among the earliest.</p>'
             '<h2 id="ch3">CHAPTER III.</h2><p>Mr. Bennet went home. ' + PRIDE_LONG + '</p>')
LONG_SENT = re.compile(r'^\[(c\d+-p\d+-s\d+)\]\n(.+)$', re.M)


def long_answer(content: str):
    """主模型的长难句回答：每句都值得解析，整句作为一块主干。"""
    from readbuddy.longsent import ChunkOut, LayerOut, LongOut, SentOut
    return LongOut(items=[SentOut(id=i, worth=True, level=4, tags=['让步倒装'], chunks=[ChunkOut(text=t, role='main')],
                                  trunk_en='this truth is fixed', trunk_zh='这条真理扎根',
                                  layers=[LayerOut(en='However …', zh='不管', role='让步')], point='难点', how='读法')
                          for i, t in LONG_SENT.findall(content)])

"""book.json 的数据模型。①~④ 步的全部结果都在这里，⑤ 只读它生成网页。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

# 英文单词：字母开头，可带撇号（don't、Bennet's）。连字符、数字处断开。
# 缩写（a.m.、e.g.、U.S.）算一个词：单个字母 +（点 + 单个字母）若干次 + 可选的点，后面不能紧跟字母。
WORD_RE = re.compile(r"[A-Za-z](?:\.[A-Za-z])+\.?(?![A-Za-z])|[A-Za-z]+(?:['’][A-Za-z]+)*")


class Part(BaseModel):
    """短语里的难词（子条目）。start 是在段落 en 里的字符偏移。级别按 ECDICT 定，释义用 AI 给的语境释义。"""
    text: str
    start: int
    lemma: str
    level: int
    gloss: str
    pos: str = ''


class Note(BaseModel):
    """一条难词/短语词条。start 是在段落 en 里的字符偏移，由程序定位（不信 AI 给的位置）。"""
    text: str                      # 原文里的样子（putting down roots）
    start: int
    lemma: str                     # 词头：单词用词典原形，短语用 AI 给的原形（put down roots）
    kind: Literal['word', 'phrase']
    level: int                     # 2~7，见 ecdict.LEVEL_NAMES
    gloss: str                     # 语境释义
    pos: str = ''
    key: bool = False              # 重点表达（必有 usage 和例句）
    rare: bool = False             # 熟词僻义
    usage: str = ''
    example_en: str = ''
    example_zh: str = ''
    parts: list[Part] = []         # 短语的子条目（落在短语范围里的难词），按 start 排序

    def max_level(self) -> int:
        """难度筛选用的级别：短语级别和最高子词级别中较大的那个。"""
        return max([self.level] + [x.level for x in self.parts])


class NameRef(BaseModel):
    text: str
    start: int
    ref: str                       # Book.glossary 的键


class PhraseCand(BaseModel):
    """程序找出的候选短语（只在翻译时用，不写进 book.json）。start/end 是在段落 en 里的字符偏移。"""
    start: int
    end: int
    lemma: str                     # 词表里的原形（take possession of）
    src: Literal['list', 'ecdict', 'prt']   # PHRASE List / ECDICT 多词词条 / 依存分析的动词+小品词
    rank: int = 0                  # PHRASE List 名次，其他来源为 0


class NoteRef(BaseModel):
    """脚注引用。脚注编号不在 en 里；start 是编号在 en 里的位置（紧跟的那个字符之后，即编号原来所在处）。"""
    start: int
    label: str                     # 脚注编号（22、*）
    target: str = ''               # 注释所在段落的 id；找不到时留空（网页只显示上标，点了没反应）


class Para(BaseModel):
    id: str                        # c{n}-p{m}
    kind: Literal['text', 'image'] = 'text'
    en: str = ''
    zh: str = ''
    src: str = ''                  # kind=image：输出目录里的相对路径（images/xxx.png）
    notes: list[Note] = []
    names: list[NameRef] = []
    sents: list[tuple[int, int]] = []   # 句子起止偏移（spaCy 断句），留给第二版长难句解析
    lem: list[tuple[int, str]] = []     # [单词起始偏移, 词典词头]，只记和原文小写不同的
    wpos: list[tuple[int, str]] = []    # [单词起始偏移, spaCy 词性]，只记词性能让弹窗换一行释义打头的（can 作 AUX）
    status: Literal['new', 'ok', 'pending', 'suspect'] = 'new'
    refs: list[NoteRef] = []       # 段落里的脚注引用，按 start 排序
    backref: str = ''              # 注释段落：引用它的正文段落 id（网页在段首显示 ↩）
    phrases: list[PhraseCand] = Field(default_factory=list, exclude=True)   # 候选短语，nlp.analyze 填
    tokpos: list[tuple[int, str]] = Field(default_factory=list, exclude=True)   # [词起始偏移, spaCy 词性]，nlp.analyze 填


class Chapter(BaseModel):
    id: str                        # c{n}
    title: str
    title_zh: str = ''
    subtitle: str = ''             # 章名下面的副标题（照常翻译，不算正文段落）
    subtitle_zh: str = ''
    paras: list[Para] = []


class GlossEntry(BaseModel):
    zh: str
    note: str = ''


class Book(BaseModel):
    title: str
    author: str = ''
    slug: str = ''   # 书的标识（网页里按它记阅读进度），translate 时定下
    glossary: dict[str, GlossEntry] = {}
    chapters: list[Chapter] = []
    dictionary: dict[str, tuple[str, str]] = {}   # 本书小词典：词头 → (音标, 短释义)
    skipped_docs: list[tuple[str, str]] = Field(default_factory=list, exclude=True)   # extract 跳过的文档：(文件名, 原因)

    def save(self, path: str | Path) -> None:
        Path(path).write_text(self.model_dump_json(indent=1), encoding='utf-8')

    @classmethod
    def load(cls, path: str | Path) -> 'Book':
        return cls.model_validate_json(Path(path).read_text(encoding='utf-8'))

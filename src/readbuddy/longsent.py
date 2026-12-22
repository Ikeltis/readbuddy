"""③′ 长难句的 AI 判定和讲解：候选句按章分批交给主模型（配置了 Jev 时先由 Jev 逐句判定，主模型讲解时仍可以说「否」），
校验后写进 Para.analyses，并把章节标记为做过（Chapter.long_done）。每章、每本书都不设数量上限。"""
from __future__ import annotations

import re
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from pydantic import BaseModel

from .ecdict import LEVEL_NAMES
from .jev import JEV_DOWN, LONG_MIN_LEVEL
from .llm import ContentBlocked
from .model import Analysis, Chapter, Chunk, Layer, LongCand, Para

MAX_LONG_BATCH = 8             # 每批最多几句
LONG_MAX_TOKENS = 16000
ROLES = ('main', 'sub', 'mod', 'ins')

_RULES = """读者是母语为中文、英语水平在六级左右的成年人，在读英文原著。

【输出】每个句子输出一项，id 原样照抄。值得解析的句子（worth=true）还要给出：
- level：语法结构的难度，3=六级，4=考研，5=雅思/托福，6=GRE，7=超纲（值得解析的句子最低算六级）；
- tags：结构标签（如 让步倒装、否定倒装、虚拟倒装、强调句、独立主格、前置分词状语、长主语、插入语隔断、多层嵌套、
  比较结构、so/such…that 结果状语）。优先沿用程序给的，可以修正或补充，最多 3 个；
- chunks：把**整句原文**按顺序切成若干块，拼起来必须和原句一字不差（标点跟着前一块）。每块的 role 是
  main（主干：主语、谓语和必要的宾语、表语）、sub（从句）、mod（修饰成分：介词短语、分词短语、状语等）、
  ins（插入语）之一；
- trunk_en：主干的英文骨架（去掉修饰，可以用括号保留关键小词，如 this truth is (so well) fixed）；trunk_zh：主干的中文意思；
- layers：按阅读顺序逐层拆开（2~5 层），每层 en 是原文片段（中间可以用 … 省略），zh 是这一层的中文意思，
  role 是这一层在句中的作用，2~4 个字（如 让步、时间、条件、原因、主干、结果、插入）。zh 里只写意思，不写作用，
  也不要用破折号、括号补充作用（例：en「However little known … may be」，zh「不管他的心思多么不为人知」，role「让步」）；
- point：难点（不超过 80 字），说清楚为什么第一遍读不顺；
- how：怎么读懂（不超过 80 字），给出读这类句子的顺序或方法。
不值得解析的句子只回答 worth=false，其他字段留空。所有说明用简体中文，引号用弯引号“”。"""

_NOT_HARD = """- 只是长、但结构平铺的句子（并列、列举、一串经历）不解析；对话里口语化的长句一般不解析；
- 只靠一个词组或固定说法卡住的句子（如 not half so … as「远不如」）不算长难句，查一下这个说法就懂，交给边注的重点表达。"""

SYSTEM_JUDGE = """你在给一本英文书挑长难句并讲解。

【判定】先逐句判断值不值得解析，宁缺毋滥：
- 只有六级左右的中文读者第一遍读不顺结构的句子才值得解析（倒装、长主语、多层从句嵌套、插入语把主谓隔开等）；
""" + _NOT_HARD + """
- 程序给的指标和结构标签只是提示，可能不准；
- 一批里没有值得解析的句子，就全部回答 worth=false，不要为了凑数而解析。

""" + _RULES

SYSTEM_EXPLAIN = """你在给一本英文书讲解长难句。下面每一句都已经初步判定为值得解析、难度也已定好，请回答 worth=true 并给出解析。
如果你认为某句其实不值得解析，就回答 worth=false、其他字段留空，这句不会显示：
""" + _NOT_HARD + """

""" + _RULES


class ChunkOut(BaseModel):
    text: str
    role: str = 'mod'


class LayerOut(BaseModel):
    en: str
    zh: str
    role: str = ''


class SentOut(BaseModel):
    id: str
    worth: bool
    level: int = 0
    tags: list[str] = []
    chunks: list[ChunkOut] = []
    trunk_en: str = ''
    trunk_zh: str = ''
    layers: list[LayerOut] = []
    point: str = ''
    how: str = ''


class LongOut(BaseModel):
    items: list[SentOut]


@dataclass
class Item:
    p: Para
    c: LongCand
    level: int = 0             # Jev 定的等级；0 = 由主模型定

    @property
    def id(self) -> str:
        """给大模型看的句子编号（只在提示词和回答里用）。"""
        return f'{self.p.id}-s{self.c.sent}'

    @property
    def key(self) -> tuple[str, int]:
        return self.p.id, self.c.sent

    @property
    def text(self) -> str:
        a, b = self.p.sents[self.c.sent]
        return self.p.en[a:b].strip()


def chapter_items(ch: Chapter) -> list[Item]:
    """一章的候选句（按书中顺序）。候选的句子下标超出 p.sents 的跳过。"""
    return [Item(p, c) for p in ch.paras if p.kind == 'text' for c in p.lscand if 0 <= c.sent < len(p.sents)]


def metrics_line(c: LongCand) -> str:
    return f'{c.words} 词，从句 {c.clauses} 个，嵌套 {c.depth} 层，主语 {c.subj} 词，主语到谓语隔 {c.gap} 词'


def build_long_prompt(items: list[Item], with_zh: bool = True) -> str:
    """with_zh=False：不附段落译文（缓存键用，只由本批原文和程序指标决定）。"""
    lines: list[str] = []
    for it in items:
        lines.append(f'[{it.id}]')
        lines.append(it.text)
        if with_zh and it.p.zh:
            lines.append(f'（所在段落的译文）{it.p.zh}')
        lines.append(f'程序指标：{metrics_line(it.c)}')
        if it.c.tags:
            lines.append('程序识别的结构：' + '，'.join(it.c.tags))
        if it.level:
            lines.append(f'难度（已定）：{LEVEL_NAMES[it.level]}')
        lines.append('')
    return '\n'.join(lines).strip()


def _norm(s: str) -> str:
    """比对用：去掉空白和标点（含引号、破折号、省略号）。"""
    return re.sub(r'[\W_]+', '', s)


def chunks_match(chunks: list[ChunkOut], text: str) -> bool:
    return bool(chunks) and _norm(''.join(c.text for c in chunks)) == _norm(text)


def make_analysis(it: Item, o: SentOut) -> Analysis | None:
    """校验一项：chunks 拼起来必须等于原句（忽略空白和标点），否则丢弃。level 截到 3~7（最低六级：难度选四级、六级时长难句全显示），未知 role 当 mod。"""
    text = it.text
    if not chunks_match(o.chunks, text):
        return None
    level = it.level or min(7, max(LONG_MIN_LEVEL, o.level or LONG_MIN_LEVEL))
    chunks = [Chunk(text=c.text.strip(), role=c.role if c.role in ROLES else 'mod') for c in o.chunks if c.text.strip()]
    tags = [t.strip() for t in o.tags if t.strip()][:3] or list(it.c.tags[:3])
    return Analysis(sent=it.c.sent, level=level, tags=tags, words=it.c.words, chunks=chunks,
                    trunk_en=o.trunk_en.strip(), trunk_zh=o.trunk_zh.strip(),
                    layers=[Layer(en=x.en.strip(), zh=x.zh.strip(), role=x.role.strip())
                            for x in o.layers if x.en.strip() or x.zh.strip()],
                    point=o.point.strip(), how=o.how.strip())


def _norm_id(i: str) -> str:
    return i.strip().strip('[]').strip()


class LongAnalyzer:
    def __init__(self, llm, judge=None, stop: threading.Event | None = None,
                 notice: Callable[[str], None] | None = None):
        """judge：JevJudge 或 None（不用 Jev）；stop：外部的停止标志；notice(文字)：要提示用户的事（只会是 JEV_DOWN）。"""
        self.llm, self.judge, self.stop, self.notice = llm, judge, stop, notice

    def halted(self) -> bool:
        return self.stop is not None and self.stop.is_set()

    def _ask(self, items: list[Item], explain: bool) -> dict[tuple[str, int], Analysis]:
        """一批：问主模型，返回 {(段落 id, 句子下标): 解析}（只含值得解析、且通过校验的）。拿不到合格回答时重问一次（不走缓存）。"""
        system = SYSTEM_EXPLAIN if explain else SYSTEM_JUDGE
        content, key = build_long_prompt(items), build_long_prompt(items, with_zh=False)
        out = None
        for use_cache in (True, False):
            meta: dict = {}
            try:
                out = self.llm.ask('heavy', system, content, LongOut, max_tokens=LONG_MAX_TOKENS, use_cache=use_cache,
                                   cache_key=key, meta=meta)
            except ContentBlocked:
                return {}
            if isinstance(out, LongOut) or meta.get('cached'):
                break
        if not isinstance(out, LongOut):
            return {}
        by_id = {it.id: it for it in items}
        found: dict[tuple[str, int], Analysis] = {}
        for o in out.items:
            it = by_id.get(_norm_id(o.id))
            if it is None or it.key in found or not o.worth:    # 讲解时主模型也可以说「否」
                continue
            a = make_analysis(it, o)
            if a is not None:
                found[it.key] = a
        return found

    def analyze_chapter(self, ch: Chapter) -> bool:
        """判定并讲解一章的候选句。做完返回 True（写入 p.analyses、ch.long_done=True）；中途被 stop 停下返回 False，什么都不改。"""
        items = chapter_items(ch)
        explain: list[Item] = []
        rest = items
        if self.judge is not None and items and not self.halted():
            verdicts = self.judge.judge_many([it.text for it in items])
            if self.judge.take_notice() and self.notice is not None:
                self.notice(JEV_DOWN)
            rest = []
            for it, v in zip(items, verdicts):
                if v is None:
                    rest.append(it)                  # Jev 没判出来：交给主模型判定
                elif v.worth:
                    it.level = v.level
                    explain.append(it)
        found: dict[tuple[str, int], Analysis] = {}
        for group, is_explain in ((explain, True), (rest, False)):
            for i in range(0, len(group), MAX_LONG_BATCH):
                if self.halted():
                    return False
                found.update(self._ask(group[i:i + MAX_LONG_BATCH], is_explain))
        by_para: dict[str, list[Analysis]] = {}
        for (pid, _), a in found.items():
            by_para.setdefault(pid, []).append(a)
        for p in ch.paras:
            if p.kind == 'text':
                p.analyses = sorted(by_para.get(p.id, []), key=lambda a: a.sent)
        ch.long_done = True
        return True


def analyze_chapters(chapters: list[Chapter], llm, *, judge=None, workers: int = 1,
                     stop: threading.Event | None = None, progress: Callable[[Chapter], None] | None = None,
                     notice: Callable[[str], None] | None = None) -> None:
    """各章并行做长难句（最多 workers 章同时做）。progress(章)：每做完一章调一次（可能从多个线程同时调用）。
    LLMError 照常抛出（和翻译一样让整次运行停下），已做完的章节保留结果。"""
    an = LongAnalyzer(llm, judge, stop, notice)
    failed = threading.Event()

    def one(ch: Chapter) -> None:
        if failed.is_set() or an.halted():
            return
        try:
            done = an.analyze_chapter(ch)
        except BaseException:
            failed.set()
            raise
        if done and progress is not None:
            progress(ch)

    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        futs = [ex.submit(one, ch) for ch in chapters]
        errors = []
        for f in futs:
            try:
                f.result()
            except BaseException as e:              # noqa: BLE001  先等所有章停下，再抛第一个错误
                errors.append(e)
        if errors:
            raise errors[0]

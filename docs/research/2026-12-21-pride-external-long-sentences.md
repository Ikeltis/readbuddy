# 《傲慢与偏见》长难句的外部参考：调研与校准建议（2026-12-21）

目的：给 readbuddy 的长难句判定（`avg = (worth_p + level_score/4)/2 ≥ 0.50`，见 `2026-12-21-long-sentence-judging.md`）找一份**不是我们自己定的**外部参考，用来校准阈值。本次只读网页和本地数据，没有调用任何付费 API，仓库代码没有改动。

## 结论先说

- **有一份可用的外部参考**：微信公众号「喜乐成长路」的《精读〈傲慢与偏见〉》系列（同步发在博客 blog.y9i.cc，掘金也有转载）。它把原著**连续、不跳段**地切成小段，每段给出原文、翻译、词汇和一个固定的「长难句解析」栏目。目前有 54 期，**完整覆盖 Chapter I–IX**（共 682 个 5 词以上的句子，逐句核对过，只有 1 句对不上），第 X 章只覆盖了开头。
- 第 I–IX 章一共标了 **105 个不重复的长难句**，每章 6~18 句。这超过了「连续章节里 ≥20 句」的门槛。
- **但它不是严格意义上的「难度判定」**，有三个先天的偏差：
  1. **配额制**：54 期里 51 期正好标 2 句，2 期标 3 句，1 期标 1 句。一段里难句多也只标 2 句，没有难句也要凑 2 句（比如 9 词的口语句 “Jane was so admired, nothing could be like it.”）。所以「没被标」**不能**当成「不难」。
  2. **讲语法点，不只讲结构难度**：105 句里有 24 句不到 20 词（虚拟语气、too…to、动名词复合结构这类「考点」）。这和我们「宁缺毋滥、只解析结构真难的句子」的定位不同。
  3. **AI 辅助生成**：第 1~13 期页尾写着「本文内容由 AI 辅助生成，并经过人工整理与审校」，后面的期没有写，但格式一样（第 14 期起栏目改成带 📌/🔍 的列表，像换了生成方式）。所以它不是纯人工判断，可信度按「有人审过的 AI 教学稿」看待。
  4. 没有难度等级，只有「标 / 不标」。
- 其他来源（知乎/简书 Declan W. 精读笔记、EnglishSky 高中讲义、Juan Wang 2017 论文、Study.com 等）都**太零散**：要么只有第 1 章的两三句，要么是逐句讲语法点、没有「难不难」的取舍。它们只能当旁证。可可英语、沪江、新东方、扇贝、有道没有搜到《傲慢与偏见》的长难句精读页；市面上的英汉对照注释本（海豚「振宇书虫」、中译「英汉对照注释·听读版」等）只注生词和文化背景，没有长难句解析。
- **和我们实验的交叉**：实验里《傲慢与偏见》的 36 句全都落在这个系列覆盖的段落里，其中 15 句被它标为长难句。我们的规则（avg ≥ 0.50）在这 36 句上通过 11 句，其中 9 句它也标了：**精确率 9/11 = 82%，召回率 9/15 = 60%**。漏掉的 6 句里，5 句是我们 Opus 参考判「否」或「模糊」的（S01、S06、S09、S13、S32），也就是它标了、而我们按宁缺毋滥刻意不要的「考点句」；真正的漏报只有 S29（Opus 判「难」，avg 0.479）。更重要的是**排序高度一致**：它标的 15 句 avg 全部 ≥ 0.45，它没标的 21 句里只有 S26、S18 超过 0.45。分歧在阈值的松紧，不在排序。
- **建议**：把第 I–IX 章当校准集，但**不要直接拿「标 / 不标」算精确率**。主指标用「段内排序」（每期是一段，看它标的 2 句是不是排在我们这一段 avg 的前面），辅以「长句子集的召回」。见 §5。

## 1. 来源一览

| # | 来源 | 作者 / 机构 | 覆盖范围 | 是否给难度等级 | 可信度 | 获取 |
|---|---|---|---|---|---|---|
| A | [精读《傲慢与偏见》系列](https://blog.y9i.cc/pride-prejudice-close-reading-01-famous-opening/)（54 期，2026-06-30 至 2026-08-21；[标签页](https://blog.y9i.cc/tag/pride-and-prejudice/)；[掘金转载示例](https://juejin.cn/post/7657474252384337920)） | 个人公众号「喜乐成长路」（微信号 xilechengzhanglu） | Chapter I–IX 全文逐段，X 章开头；每段固定「长难句解析」栏目，共 107 句（I–IX 为 105 句） | 无，只有标 / 不标，外加结构拆解 | 中：面向想读原著的中文读者，讲解基本正确；但每段配额 2 句，前 13 期自述 AI 辅助 + 人工审校 | 免费公开；阅读测验答案要去公众号回复口令才给，长难句部分不受影响 |
| B | [《傲慢与偏见》英文原版精读笔记 - 第1章](https://www.linkedin.com/pulse/%E5%82%B2%E6%85%A2%E4%B8%8E%E5%81%8F%E8%A7%81%E8%8B%B1%E6%96%87%E5%8E%9F%E7%89%88%E7%B2%BE%E8%AF%BB%E7%AC%94%E8%AE%B0-%E7%AC%AC1%E7%AB%A0-alice-ma)（同文也在[知乎 p/50325854](https://zhuanlan.zhihu.com/p/50325854)、[简书](https://www.jianshu.com/p/c03626b686d0)；第 2 章在[知乎 p/50914723](https://zhuanlan.zhihu.com/p/50914723)） | 原作者 Declan W.（「英文经典悦读」），LinkedIn 由 Alice Ma 转发 | 第 1 章明确拆了 3 个长句：S01、S02、S09；第 2 章据搜索摘要讲了 S16（ladies 的 astonishment） | 无 | 中，人工写作 | 知乎、简书对抓取返回 403，只能通过搜索摘要和 LinkedIn 镜像读到 |
| C | [EnglishSky「高中英语读写拓展之英文原版书精读讲义」](http://www.en-sky.com/post/900.html)（[ch2](http://www.en-sky.com/post/901.html)、[ch3](http://www.en-sky.com/post/902.html)、[ch4](http://www.en-sky.com/post/903.html)、[ch5](http://www.en-sky.com/post/904.html)） | 站点 EnglishSky，发布账号 pavestone，2023-04 | Chapter I–V，逐段给【词语】【语法分析】【翻译】。不叫「长难句」，是给高中生讲语法点 | 无 | 中低：语法点讲解（连 one day / some day 都讲），不做难度取舍 | 免费 |
| D | Juan Wang, “Appreciation of Literary Language of *Pride and Prejudice*”, ICELAIC 2017, Atlantis Press（[PDF](https://www.atlantis-press.com/article/25886346.pdf)） | 湖北中医药大学外国语学院 | 只把第 3 章那句 91 词的 S27 当成长句范例（沿用 Norman Page 的拆分），还说它「虽有 91 词，意思仍然清楚」；另举两个短句当对照 | 无 | 学术文体学，讲修辞不讲学习难度 | 开放获取 |
| E | [Study.com Ch.1](https://study.com/academy/lesson/pride-and-prejudice-chapter-1-summary-analysis.html)、[englishliterature.info](https://www.englishliterature.info/2023/07/pride-and-prejudice-chapter-1.html) | 英文学习站 | 只把首句和 S09 当「名句」讨论 | 无 | 只是名句赏析 | 部分付费 |
| F | 计算语言学研究：DH 会议 “From Jane Austen’s original *Pride and Prejudice* to a graded reader”（[摘要](https://dh-abstracts.library.virginia.edu/works/3955)），TextProject 教学材料 | 学术 | 全书级统计：原著平均句长约 24 词（分级读物 16.2），节选 Lexile 1140 | 无逐句标注 | 高，但用不上 | 免费 |
| — | 可可英语、沪江、新东方、扇贝、有道、B 站 | — | 没有搜到《傲慢与偏见》的逐句长难句精读 | — | — | — |
| — | 英汉对照注释本（海豚「振宇书虫」2 册，中译「英汉对照注释·听读版」，世图中英对照本，中央编译英文注释本） | 出版社 | 据书目介绍，只注生词、难词和文化背景，没有长难句栏目 | — | 不能核实正文 | 付费纸书 |

另外，`blog.fishedee.com` 有一篇 2019 年的《〈傲慢与偏见〉双语阅读之一》，据搜索摘要列了第 2、3 章的「重点句」（包括 S31 那个双重否定），但域名已经解析不到，读不到原文。

## 2. 来源 A 的格式和怎么对上原文

- 每期结构：`## English Text`（这一段的完整原文）→ 中文翻译 → 阅读提示 → 重点词汇 → `## 长难句解析`（1~3 句，原句 + 结构拆解）→ 测验。
- 用脚本把 54 期的「English Text」和「长难句解析」都抽了出来，再用实验的 `all_sents.json`（我们自己的分句）去对：
  - 覆盖率：Chapter I–IX 682 个 5 词以上的句子，681 句能在它的原文段里找到（Chapter I 有一句没对上，应该是版本差异）。第 X 章只有 18/113。
  - 长难句：107 句全部对上了书里的句子（有 7 句它删掉了对话引导语或只截了一半，用模糊匹配对上）。有几处它只解析了我们分句里的一个分句，比如 B023 实际讲的是 S32 分号后面那半句 “Catherine and Lydia had been fortunate enough…”。
- 105 句（I–IX）的分布：Ⅰ 7、Ⅱ 6、Ⅲ 14、Ⅳ 8、Ⅴ 8、Ⅵ 15、Ⅶ 18、Ⅷ 16、Ⅸ 13。按我们的分句算，词数中位数 30，63 句 ≥ 25 词，24 句 < 20 词。
- **我们的初筛（`sentences.py`）只选中了其中 63 句**，另外 42 句不是候选。这 42 句里 30 句不到 25 词，大多是它讲语法点的短句；但也有 12 句 ≥ 25 词，比如 S21（首字母图片 bug，见实验报告 §6）、S36、B073 “That she should have walked three miles…”（主语从句）、B077 “To the civil inquiries which then poured in…”（介词短语前置）、B105。拿它当校准集时，应该在全部句子上跑判官，不能只跑候选。

## 3. 来源之间的一致性（说明「外部参考」本身有多软）

- 来源 A 和 C 在 Chapter I–V 都有：A 标了 43 句，C 带【语法分析】并能对上具体句子的有 27 句，**两者都标的只有 11 句**。两份「外部参考」之间的重合率很低，因为两者都是「挑来讲语法」，不是「判难度」。
- A 和 B 在第 1 章一致：S01、S02、S09 两家都讲了。A 还多标了 S06 和三句短句。
- D 认为 S27 虽然 91 词，但「meaning is still distinct」（意思仍然清楚）。A 把它标为长难句，我们的 Opus 参考判「难」。这说明母语读者觉得清楚，不代表中文学习者觉得容易。
- **没有任何来源明确说某句「简单、不必解析」**。唯一接近的是 A 在 B025（9 词）和 B107（4 词，第 X 章）上自己写了「更接近人物口语」「句子很短」，反而说明这两句是凑配额。

## 4. 和我们 59 句实验的交叉

实验里《傲慢与偏见》的 36 句（Ⅰ 9 句、Ⅱ 11 句、Ⅲ 14 句，含 S21；Ⅳ 2 句 S35、S36）全在来源 A 覆盖的段落里。日记的 23 句没有外部来源。

| 实验 id | 章 | 来源 A | 来源 B/C/D | 我们的 Opus 参考 | avg(V02) | 规则（≥0.50） | 说明 |
|---|---|---|---|---|---|---|---|
| S02 | Ⅰ | 标 | B | 难 | 0.633 | 过 | 一致 |
| S21 | Ⅲ | 标 | C | 难 | 0.617 | 过 | 一致（初筛因首字母 bug 漏掉） |
| S36 | Ⅳ | 标 | C | 难 | 0.613 | 过 | 一致（初筛没选中） |
| S31 | Ⅲ | 标 | fishedee（未核实） | 难 | 0.603 | 过 | 一致 |
| S10 | Ⅱ | 标 | C | 模糊 | 0.566 | 过 | 一致 |
| S23 | Ⅲ | 标 | — | 难 | 0.542 | 过 | 一致 |
| S16 | Ⅱ | 标 | B（第 2 章）、C | 难 | 0.526 | 过 | 一致 |
| S27 | Ⅲ | 标 | C、D | 难 | 0.518 | 过 | 一致 |
| S30 | Ⅲ | 标 | — | 否 | 0.571 | 过 | 实验里算误报，但 A 也标了，说明「误报」可能并不离谱 |
| S26 | Ⅲ | 没标（同段标的是 S27、S29） | — | 难 | 0.546 | 过 | 配额挤掉的可能性大 |
| S18 | Ⅱ | 没标 | — | 否 | 0.512 | 过 | 两边都认为不是，属于我们的误报 |
| S29 | Ⅲ | 标 | — | 难 | 0.479 | 不过 | **真漏**：表语前置的全倒装，A 也专门讲了倒装 |
| S06 | Ⅰ | 标（还说「句子长，但主干很清楚」） | C | 模糊 | 0.490 | 不过 | 边缘句 |
| S13 | Ⅱ | 标（讲的是 depend on + 动名词复合结构） | C（讲 No more have I 倒装） | 否 | 0.490 | 不过 | 考点句，按宁缺毋滥不解析没问题 |
| S32 | Ⅲ | 标（讲后半句 which 指代） | — | 否 | 0.471 | 不过 | 考点句 |
| S09 | Ⅰ | 标 | B、E | 否 | 0.470 | 不过 | 名句，so odd a mixture…that 可顺读；三家都讲了，是最值得让用户亲自看的一句 |
| S01 | Ⅰ | 标 | B、C、D、E | 模糊 | 0.451 | 不过 | 名句，形式主语；所有来源都讲，但主要因为它是开篇名句 |
| 其余 19 句 | | 没标 | | 否 | ≤ 0.49 | 不过 | 一致 |

在这 36 句上（把来源 A 当标准答案），不同阈值的结果：

| 阈值 | 通过 | TP | FP | FN | 精确率 | 召回率 |
|---|---|---|---|---|---|---|
| 0.50（推荐值） | 11 | 9 | 2（S26、S18） | 6 | 82% | 60% |
| 0.48 | 13 | 11 | 2 | 4（S29、S32、S09、S01） | 85% | 73% |
| 0.47 | 16 | 14 | 2 | 1（S01） | 88% | 93% |
| 0.45 | 17 | 15 | 2 | 0 | 88% | 100% |

有意思的是：来源 A 标的 15 句，avg 全部 ≥ 0.45；它没标的 21 句，除了 S26、S18，其余都 ≤ 0.432。也就是说，**我们的 avg 排序和来源 A 很一致**（在这 36 句上几乎可以完全分开）。差别只在阈值：来源 A 偏宽，会把 S09、S13、S32、S01 这种「可顺读但有语法点」的句子也拿来讲；我们 0.50 的阈值是按宁缺毋滥、对照 Opus 参考定的，所以会刻意不要它们。要不要放宽到 0.47~0.48，取决于用户想不想看这类句子，外部参考替用户回答不了这个问题。

> 36 句是实验当时挑出来的（Ⅲ 章 25 个候选里只挑了 11 句，另加非候选句），不是随机样本，上面的数字只能当参考。

## 5. 能不能当校准集，怎么用

**能用，范围是 Chapter I–IX（682 句，105 句外部标注），但要按它的性质来用：**

1. **主指标用段内排序，不用「标 / 不标」的精确率。** 来源 A 每期是一段原文（6~30 句），配额 2 句。对每期算：我们 avg 排第 1、2 的句子里，有几句是它标的（hit@2），以及它标的句子在段内的平均排名。这样可以消掉配额带来的偏差（段里没有难句时它也得挑 2 句，那 2 句一般也是段里最复杂的）。
2. **召回看「长且是结构问题」的子集。** 105 句里 ≥ 25 词的 63 句，大致是「结构难」而不是「语法考点」。统计这 63 句里 avg ≥ 0.50 的比例。如果明显低于 60%，再考虑把阈值降到 0.48。短的 42 句（< 25 词）不算漏报，宁缺毋滥本来就不要它们。
3. **精确率只做人工抽查。** 我们通过、它没标的句子，挑出来给用户看（实验里的 S26 就是这种：它没标，是因为同一段已经标了 S27、S29）。不要自动算成误报。
4. **判官要在全部句子上跑，不能只跑候选。** 105 句里有 42 句不是初筛候选。如果只跑候选，测到的是「初筛 × 判官」的联合召回，没法单独调阈值。顺便也能量出初筛对外部参考的召回（现在是 63/105）。
5. **费用**：Jev V02 每千句约 $0.024，第 I–IX 章 682 句全跑一遍约 $0.017，跑两遍测稳定性也不到 $0.04。这次按要求没有跑，需要用户同意再跑。
6. **旁证**：Chapter I–V 可以再加上来源 C，作为第二个标注者。两家都标的至少 12 句（脚本对上 11 句：S01、S06、S10、S16、S21、S27、S36、B011、B017、B032、B039；人工核对再加 S13）可以当「强正例」，要求规则一句不漏地通过（短的 B011、B017 除外）。
7. **最后仍然要用户亲自过一眼。** 两家外部来源彼此的重合也很低（43 句对 27 句只重合 11 句），外部参考解决的是「有没有明显漏掉大家都会讲的句子」，阈值最终还是要看用户读「刚过 / 刚不过」（avg 0.45~0.55）那些句子时的感受。可以优先给用户看 S29、S09、S26、S30 这几句分歧句。

## 6. 文件

- 本文附录是来源 A 的全部 107 句（含第 X 章 2 句）。
- 抓取和中间结果在 `/tmp/pp-ext/`（不在仓库里，会丢）：`raw/ep*.html|txt`（54 期原文）、`eps.json`（解析结果）、`picks.json`（对齐到 `all_sents.json` 的 pid）、`ensky/`、`ensky_flags.json`（来源 C 对上的 27 句）、`scripts/`（parse.py、analyze.py、ensky.py、ensky_map.py、table.py）。如果要跑校准，建议把 `picks.json` 复制进仓库的测试数据目录。

## 附录：来源 A 标注的长难句（共 107 句）

- 「章」是原著章号；「期」是系列期号，对应 `https://blog.y9i.cc/` 下的 `pride-prejudice-close-reading-NN-…`。
- 「词数」「初筛候选」按我们自己的分句（`all_sents.json`）算。来源只解析了半句时，句子列给的是整句。
- 「en-sky 也注」= 来源 C 的【语法分析】也讲到这句。「实验参考 / avg / 规则」只对实验里的 36 句有值。
- 「来源说明」是它解析的第一句话，原文摘录。

| 编号 | 章 | 期 | 词数 | 初筛候选 | en-sky 也注 | 实验 id | 实验参考 / avg / 规则 | 句子（开头） | 来源说明（摘要） |
|---|---|---|---|---|---|---|---|---|---|
| B001 | 1 | 1 | 23 | 是 | ✓ | S01 | 模糊 / 0.451 / 不过 | IT is a truth universally acknowledged, that a single man in possession of a … | 这是一个 形式主语 结构：It 先占住主语位置，真正的内容放在后面的 that 从句里。 |
| B002 | 1 | 1 | 48 | 是 |  | S02 | 难 / 0.633 / 过 | However little known the feelings or views of such a man may be on … | 这个句子由一个让步状语从句和一个结果状语从句组成。 |
| B003 | 1 | 2 | 39 | 否 |  |  |  | You and the girls may go—or you may send them by themselves, which perhaps … | 这里的 for 表示原因，相当于 because； |
| B004 | 1 | 3 | 49 | 是 | ✓ | S06 | 模糊 / 0.490 / 不过 | I dare say Mr. Bingley will be very glad to see you; and I … | 这句话长，但主干很清楚：I will send a few lines。 |
| B005 | 1 | 3 | 28 | 否 |  |  |  | Lizzy is not a bit better than the others: and I am sure she … | not half so ... as ... 不是字面上的“不到一半”，而是强调“远不如……”。 |
| B006 | 1 | 4 | 13 | 否 |  |  |  | I have heard you mention them with consideration these twenty years at least.” | 这里的 have heard 是现在完成时，和 these twenty years at least 搭配，表示“至少这二十年来一直如此” |
| B007 | 1 | 4 | 33 | 是 |  | S09 | 否 / 0.470 / 不过 | Mr. Bennet was so odd a mixture of quick parts, sarcastic humour, reserve, and … | 这是 so ... that ... 结构，不过写法是 so odd a mixture，相当于 “such an odd mixture” |
| B008 | 2 | 5 | 35 | 是 | ✓ | S10 | 模糊 / 0.566 / 过 | He had always intended to visit him, though to the last always assuring his … | 主干是 He had always intended to visit him。 |
| B009 | 2 | 5 | 22 | 是 |  | S13 | 否 / 0.490 / 不过 | “No more have I,” said Mr. Bennet; “and I am glad to find that … | 这里的 depend on 后面接动名词结构 her serving you。 |
| B010 | 2 | 6 | 18 | 否 |  |  |  | For you are a young lady of deep reflection, I know, and read great … | What say you? 是一种较旧式、较文学化的倒装问法，相当于 What do you say?。 |
| B011 | 2 | 6 | 16 | 否 | ✓ |  |  | If I had known as much this morning, I certainly would not have called … | 这是典型的第三类条件句，表示与过去事实相反的假设。 |
| B012 | 2 | 7 | 41 | 是 | ✓ | S16 | 难 / 0.526 / 过 | The astonishment of the ladies was just what he wished—that of Mrs. Bennet perhaps … | 这里 that 用来代替前面的 astonishment，避免重复。 |
| B013 | 2 | 7 | 14 | 否 |  |  |  | I was sure you loved your girls too well to neglect such an acquaintance. | too ... to ... 常译为“太……以至于不能……”。 |
| B014 | 3 | 8 | 31 | 否 | ✓ | S21 | 难 / 0.617 / 过 | OT all that Mrs. Bennet, however, with the assistance of her five daughters, could … | 这句话的主干是：Not all ... was sufficient to draw ...。 |
| B015 | 3 | 8 | 23 | 否 |  |  |  | To be fond of dancing was a certain step towards falling in love; and … | 前半句用 To be fond of dancing 作主语，意思是“喜欢跳舞这件事”。 |
| B016 | 3 | 9 | 32 | 是 |  | S23 | 难 / 0.542 / 过 | An invitation to dinner was soon afterwards despatched; and already had Mrs. Bennet planned … | 这句话用分号连接两个动作：请柬送出； |
| B017 | 3 | 9 | 13 | 否 | ✓ |  |  | Lady Lucas quieted her fears a little by starting the idea of his | 主干是 Lady Lucas quieted her fears。 |
| B018 | 3 | 10 | 91 | 是 | ✓ | S27 | 难 / 0.518 / 过 | The gentlemen pronounced him to be a fine figure of a man, the ladies … | 这句话的前半部分是三个并列评价：男士称赞、女士称赞、众人仰慕。 |
| B019 | 3 | 10 | 28 | 是 |  | S29 | 难 / 0.479 / 不过 | Amongst the most violent against him was Mrs. Bennet, whose dislike of his general … | 句首 Amongst the most violent against him 提前，后面用倒装 was Mrs. Bennet，强调贝内特 |
| B020 | 3 | 11 | 56 | 是 |  | S30 | 否 / 0.571 / 过 | Elizabeth Bennet had been obliged, by the scarcity of gentlemen, to sit down for … | 这句话分成两层。 |
| B021 | 3 | 11 | 26 | 是 |  | S31 | 难 / 0.603 / 过 | Your sisters are engaged, and there is not another woman in the room whom … | 这句话看起来绕，是因为用了双重否定。 |
| B022 | 3 | 12 | 17 | 否 |  |  |  | Jane was as much gratified by this as her mother could be, though in … | as much... as... 表示程度相同。 |
| B023 | 3 | 12 | 43 | 是 |  | S32 | 否 / 0.471 / 不过 | Mary had heard herself mentioned to Miss Bingley as the most accomplished girl in … | 主句是：凯瑟琳和莉迪亚足够幸运，一直不缺舞伴。 |
| B024 | 3 | 12 | 33 | 否 |  |  |  | With a book, he was regardless of time; and on the present occasion he … | 分号前后是两个并列分句。 |
| B025 | 3 | 13 | 9 | 否 |  |  |  | Jane was so admired, nothing could be like it. | 这句话更接近人物口语，而不是冷静书面叙述。 |
| B026 | 3 | 13 | 20 | 是 |  |  |  | “If he had had any compassion for me,” cried her husband impatiently, “he would … | 这是与过去事实相反的虚拟语气。 |
| B027 | 3 | 13 | 27 | 否 |  |  |  | She was therefore obliged to seek another branch of the subject, and related, with … | 主语是 She，两个主要动作是 was obliged to seek 和 related。 |
| B028 | 4 | 14 | 30 | 是 |  |  |  | But to be candid without ostentation or design,—to take the good of everybody’s character … |  这是一个主语非常长的句子。 |
| B029 | 4 | 14 | 14 | 否 |  |  |  | “I was very much flattered by his asking me to dance a second time. |  这句话中使用了动名词短语 'his asking me...' 作为介词 'by' 的宾语。 |
| B030 | 4 | 15 | 32 | 是 |  |  |  | They were of a respectable family in the north of England; a circumstance more … |  分号后是一个名词性短语作为补充说明。 |
| B031 | 4 | 15 | 30 | 否 |  |  |  | Mr. Bingley inherited property to the amount of nearly a hundred thousand pounds from … |  这是一个包含非限制性定语从句的复合句。 |
| B032 | 4 | 16 | 62 | 是 | ✓ |  |  | His sisters were very anxious for his having an estate of his own; but … |  这是一个否定词位于句首引起的倒装句。 |
| B033 | 4 | 16 | 34 | 否 | ✓ | S36 | 难 / 0.613 / 过 | Bingley was endeared to Darcy by the easiness, openness, and ductility of his temper, … |  这句话包含一个被动语态的主句和一个让步状语从句。 |
| B034 | 4 | 17 | 37 | 是 |  |  |  | Darcy, on the contrary, had seen a collection of people in whom there was … |  这句话包含三个并列的定语从句，用来修饰 'collection of people'（这群人）。 |
| B035 | 4 | 17 | 24 | 是 |  |  |  | Miss Bennet was therefore established as a sweet girl; and their brother felt authorized … |  这是一个并列复合句。 |
| B036 | 5 | 18 | 21 | 是 |  |  |  | For, though elated by his rank, it did not render him supercilious; on the … | 说明：这是一个包含让步状语的复合句。 |
| B037 | 5 | 18 | 16 | 否 |  |  |  | The eldest of them, a sensible, intelligent young woman, about twenty-seven, was Elizabeth’s intimate … | 说明：这句话的主语很长，包含多个同位语成分来修饰 'The eldest of them'。 |
| B038 | 5 | 19 | 31 | 是 |  |  |  | To be sure that did seem as if he admired her—indeed, I rather believe … | 说明：这句话表达了推测。 |
| B039 | 5 | 19 | 32 | 是 | ✓ |  |  | Mr. Robinson’s asking him how he liked our Meryton assemblies, and whether he did … | 说明：这是一个省略了主谓部分的句子，实际上是Charlotte在补充说明“You mean...”的内容。 |
| B040 | 5 | 20 | 36 | 是 |  |  |  | “I beg you will not put it into Lizzy’s head to be vexed by … | 说明：这是一个长难句。 |
| B041 | 5 | 20 | 14 | 否 |  |  |  | If he had been so very agreeable, he would have talked to Mrs. Long. | 说明：这是一个典型的虚拟语气（Subjunctive Mood）句子，表示与过去事实相反的假设（Third Conditional）。 |
| B042 | 5 | 21 | 22 | 是 |  |  |  | One cannot wonder that so very fine a young man, with family, fortune, everything … | 说明：这是一个包含宾语从句的复合句。 |
| B043 | 5 | 21 | 19 | 否 |  |  |  | “That is very true,” replied Elizabeth, “and I could easily forgive his pride, if … | 说明：这是一个混合虚拟语气的句子。 |
| B044 | 6 | 22 | 94 | 是 |  |  |  | It was generally evident, whenever they met, that he did admire her; and to … | 说明：这是一个包含非限制性定语从句的复合句。 |
| B045 | 6 | 23 | 39 | 是 |  |  |  | If a woman conceals her affection with the same skill from the object of … | 说明：这是一个包含条件状语从句的复合句。 |
| B046 | 6 | 23 | 22 | 否 |  |  |  | There is so much of gratitude or vanity in almost every attachment, that it … | 说明：这是一个包含 'so... that...'（如此...以至于...）结构的因果复句。 |
| B047 | 6 | 24 | 37 | 是 |  |  |  | Had she merely dined with him, she might only have discovered whether he had … | 说明：这是一个省略了if的虚拟语气条件句（倒装结构）。 |
| B048 | 6 | 24 | 38 | 是 |  |  |  | They always continue to grow sufficiently unlike afterwards to have their share of vexation; … | 说明：这是一个包含形式主语和定语从句的长句。 |
| B049 | 6 | 25 | 30 | 是 |  |  |  | Occupied in observing Mr. Bingley’s attention to her sister, Elizabeth was far from suspecting … | 说明：句首的 'Occupied in...' 是过去分词短语作状语，表示伴随状态或原因，修饰主语 Elizabeth。 |
| B050 | 6 | 25 | 41 | 是 |  |  |  | But no sooner had he made it clear to himself and his friends that … | 说明：这是一个经典的 'No sooner... than...' 句型，意为'刚……就……'。 |
| B051 | 6 | 26 | 40 | 是 |  |  |  | On his approaching them soon afterwards, though without seeming to have any intention of … | 说明：这句话包含了一个时间状语结构和一个让步插入语。 |
| B052 | 6 | 26 | 38 | 是 |  |  |  | If my vanity had taken a musical turn, you would have been invaluable; but … | 说明：前半部分是一个虚拟语气条件句，表示与过去或现在的某种情况相反的假设（如果我的虚荣心在于音乐...）。 |
| B053 | 6 | 27 | 55 | 是 |  |  |  | After a song or two, and before she could reply to the entreaties of … | 说明：这是一个包含复杂插入语的长句。 |
| B054 | 6 | 27 | 37 | 是 |  |  |  | Mary had neither genius nor taste; and though vanity had given her application, it … | 说明：这里使用了which引导的非限制性定语从句，修饰前面的pedantic air and conceited manner。 |
| B055 | 6 | 28 | 35 | 是 |  |  |  | And, taking her hand, he would have given it to Mr. Darcy, who, though … | 说明：这是一个包含插入语、定语从句和时间状语从句的复杂句。 |
| B056 | 6 | 28 | 18 | 否 |  |  |  | I entreat you not to suppose that I moved this way in order to … | 说明：这句话展示了正式的请求句型以及目的状语。 |
| B057 | 6 | 29 | 17 | 否 |  |  |  | The insipidity, and yet the noise—the nothingness, and yet the self-importance, of all these … | 说明：这是一个省略句（感叹句），省略了主语和谓语（如'It is...'），强调名词短语的对比。 |
| B058 | 6 | 29 | 19 | 否 |  |  |  | A lady’s imagination is very rapid; it jumps from admiration to love, from love … | 说明：这句话使用了分号连接两个分句，后半句运用了排比结构增强节奏感。 |
| B059 | 7 | 30 | 49 | 是 |  |  |  | R. BENNET’S property consisted almost entirely in an estate of two thousand a year, … | 说明：主句是"财产几乎全在一处庄园里"； |
| B060 | 7 | 30 | 65 | 是 |  |  |  | The two youngest of the family, Catherine and Lydia, were particularly frequent in these … | 说明：冒号前陈述现象（两个小女儿跑得最勤），冒号后解释原因（脑子空、需要消遣），冒号在这里等于"因为"。 |
| B061 | 7 | 31 | 34 | 是 |  |  |  | They could talk of nothing but officers; and Mr. Bingley’s large fortune, the mention … | 说明：主干很短——“宾利先生的财产……一文不值”。 |
| B062 | 7 | 31 | 41 | 是 |  |  |  | Catherine was disconcerted, and made no answer; but Lydia, with perfect indifference, continued to … | 说明：一个分号加一个 but，把两姐妹的反应并排放。 |
| B063 | 7 | 32 | 20 | 是 |  |  |  | “I am astonished, my dear,” said Mrs. Bennet, “that you should be so ready … | 说明：这里的 should 不表"应该"，而表惊讶、不以为然的语气； |
| B064 | 7 | 32 | 27 | 是 |  |  |  | I had hoped that our sentiments coincided in every particular, but I must so … | 说明：前半用过去完成时 had hoped，表示"过去曾抱有、如今已落空"的期望，是贝内特先生反讽的口气。 |
| B065 | 7 | 33 | 28 | 否 |  |  |  | Mrs. Bennet was prevented replying by the entrance of the footman with a note … | 说明：这是一个被动句。 |
| B066 | 7 | 33 | 47 | 是 |  |  |  | “If you are not so compassionate as to dine to-day with Louisa and me, … | 说明：核心是 so + 形容词 + as to + do 结构，意为"到了……的程度以至于……"。 |
| B067 | 7 | 34 | 13 | 否 |  |  |  | “They are wanted in the farm much oftener than I can get them.” | 说明：贝内特先生这句是全段最干的冷幽默。 |
| B068 | 7 | 34 | 39 | 是 |  |  |  | She did at last extort from her father an acknowledgment that the horses were … | 说明：这句用了强调句式和同位语从句。 |
| B069 | 7 | 35 | 20 | 是 |  |  |  | “I find myself very unwell this morning, which, I suppose, is to be imputed … | 说明：which 引导一个非限制性定语从句，指代前面"我今早很不舒服"这整件事，而不是某个名词。 |
| B070 | 7 | 35 | 47 | 是 |  |  |  | “Well, my dear,” said Mr. Bennet, when Elizabeth had read the note aloud, “if … | 说明：句首的 It 是形式主语，真正的主语是后面的不定式 to know that...（得知……这件事）。 |
| B071 | 7 | 36 | 28 | 是 |  |  |  | Elizabeth, feeling really anxious, determined to go to her, though the carriage was not … | 说明：主干是 Elizabeth determined to go to her（伊丽莎白下定决心要去看她）。 |
| B072 | 7 | 36 | 12 | 否 |  |  |  | The distance is nothing, when one has a motive; only three miles. | 说明：主句 The distance is nothing（距离算不了什么），when 引导条件/时间状语从句 when one has a |
| B073 | 7 | 37 | 40 | 否 |  |  |  | That she should have walked three miles so early in the day in such … | 说明：这是一个主语从句。 |
| B074 | 7 | 37 | 28 | 是 |  |  |  | The former was divided between admiration of the brilliancy which exercise had given to … | 说明：divided between A and B = 在 A 与 B 之间两分、拿不定主意。 |
| B075 | 7 | 38 | 42 | 是 |  |  |  | Elizabeth was glad to be taken to her immediately; and Jane, who had only … | 说明：主干其实很短——"Jane was delighted at her entrance"（简见她进来很高兴）。 |
| B076 | 7 | 38 | 47 | 是 |  |  |  | Miss Bingley offered her the carriage, and she only wanted a little pressing to … | 说明：这句是本段的转折枢纽。 |
| B077 | 8 | 39 | 32 | 否 |  |  |  | To the civil inquiries which then poured in, and amongst which she had the … | 说明：这句把介词短语 To the civil inquiries... 整段提到句首，正常语序其实是"She could not make |
| B078 | 8 | 39 | 54 | 是 |  |  |  | Miss Bingley was engrossed by Mr. Darcy, her sister scarcely less so; and as … | 说明：主句很短——"he was an indolent man"； |
| B079 | 8 | 40 | 30 | 是 |  |  |  | “You observed it, Mr. Darcy, I am sure,” said Miss Bingley; “and I am … | 说明：宾利小姐用这句话给达西设套。 |
| B080 | 8 | 40 | 19 | 否 |  |  |  | It seems to me to show an abominable sort of conceited independence, a most … | 说明：这是宾利小姐对伊丽莎白徒步的"定性"，也是全段的判词。 |
| B081 | 8 | 41 | 20 | 否 |  |  |  | But with such a father and mother, and such low connections, I am afraid … | 说明：赫斯特太太先用一长串 with 引导的介词短语，把"这样的父母""这样低微的亲戚"一口气摆在前面，最后才落到主句"恐怕没什么指望"。 |
| B082 | 8 | 41 | 20 | 是 |  |  |  | “If they had uncles enough to fill all Cheapside,” cried Bingley, “it would not … | 说明：这是一个与现在事实相反的虚拟条件句（第二类条件句）。 |
| B083 | 8 | 42 | 44 | 是 |  |  |  | She was still very poorly, and Elizabeth would not quit her at all, till … | 说明：这是一个用 it 作形式主语的句子，真正的主语是后面的 that 从句。 |
| B084 | 8 | 42 | 51 | 是 |  |  |  | On entering the drawing-room, she found the whole party at loo, and was immediately … | 说明：句首 Suspecting ... 是现在分词短语作原因状语，playing high 指赌注下得很大。 |
| B085 | 8 | 43 | 18 | 否 |  |  |  | “I am astonished,” said Miss Bingley, “that my father should have left so small … | 说明：that 引导宾语从句，从句里用 should have left 表达"惊讶、本不该如此"的情绪； |
| B086 | 8 | 43 | 18 | 否 |  |  |  | “Upon my word, Caroline, I should think it more possible to get Pemberley by … | 说明：这里用了 think it + 形容词 + to do 的结构，it 是形式宾语，真正的宾语是后面的不定式 to get Pember |
| B087 | 8 | 44 | 44 | 是 |  |  |  | Elizabeth was so much caught by what passed, as to leave her very little … | 说明：这是 “so ... as to ...” 结构，表示“如此……以至于……”。 |
| B088 | 8 | 44 | 34 | 是 |  |  |  | I scarcely know any one who cannot do all this; and I am sure … | 说明：这是 “never ... without ...” 双重否定，用来表达强烈的“每一次都……”。 |
| B089 | 8 | 45 | 23 | 是 |  |  |  | “Oh, certainly,” cried his faithful assistant, “no one can be really esteemed accomplished who … | 说明：这是“no one ... who does not ...”的双重否定，等于“只有远远胜过常人的，才配称才女”。 |
| B090 | 8 | 45 | 15 | 否 |  |  |  | I never saw such capacity, and taste, and application, and elegance, as you describe, … | 说明：句子用“such ... as ...”结构（这样的……正如你们所描述的那样）； |
| B091 | 8 | 46 | 52 | 是 |  |  |  | “Eliza Bennet,” said Miss Bingley, when the door was closed on her, “is one … | 说明：这句话的主干是 “Eliza Bennet is one of those young ladies”，后面跟一个由 who 引导的定 |
| B092 | 8 | 46 | 15 | 否 |  |  |  | Miss Bingley was not so entirely satisfied with this reply as to continue the … | 说明：这是 “not so ... as to ...” 结构，意思是“没有……到足以做某事的地步”。 |
| B093 | 9 | 47 | 46 | 是 |  |  |  | Had she found Jane in any apparent danger, Mrs. Bennet would have been very … | 说明：as 在这里引导原因状语从句（因为……）。 |
| B094 | 9 | 48 | 21 | 否 |  |  |  | It does not necessarily follow that a deep, intricate character is more or less … | 说明：这是全段最关键的一句，用了形式主语。 |
| B095 | 9 | 48 | 14 | 否 |  |  |  | I do not know a place in the country that is equal to Netherfield. | 说明：这是贝内特太太奉承话里的一句，带一个定语从句。 |
| B096 | 9 | 49 | 15 | 否 |  |  |  | “The country,” said Darcy, “can in general supply but few subjects for such a … | 说明：这里的 but 不是"但是"，而是副词，等于 only（仅仅、只）。 |
| B097 | 9 | 49 | 21 | 否 |  |  |  | “I cannot see that London has any great advantage over the country, for my … | 说明：for my part 是插入语，意思是"就我而言、依我看"； |
| B098 | 9 | 50 | 12 | 否 |  |  |  | Nothing but concern for Elizabeth could enable Bingley to keep his countenance. | 说明：Nothing but... 是"除了……之外没有别的"，等于强调"只有……才"。 |
| B099 | 9 | 50 | 24 | 否 |  |  |  | That is my idea of good breeding; and those persons who fancy themselves very … | 说明：主干是 those persons ... quite mistake the matter； |
| B100 | 9 | 51 | 38 | 是 |  |  |  | When she was only fifteen there was a gentleman at my brother Gardiner’s in … | 说明：这是一个 so ... that ... "如此……以至于……"的结果状语从句：so much in love（爱得如此之深）引出结果 |
| B101 | 9 | 51 | 23 | 是 |  |  |  | But if it be only a slight, thin sort of inclination, I am convinced … | 说明：if it be 用的是较古旧的虚拟语气（今天通常说 if it is / if it were），表示假设、未定的情形，语气比 if |
| B102 | 9 | 52 | 20 | 是 |  |  |  | Darcy only smiled; and the general pause which ensued made Elizabeth tremble lest her … | 说明：主干是 the pause made Elizabeth tremble（冷场让伊丽莎白发抖）。 |
| B103 | 9 | 52 | 35 | 否 |  |  |  | She had high animal spirits, and a sort of natural self-consequence, which the attentions … | 说明：这是给莉迪亚“立传”的核心句。 |
| B104 | 9 | 53 | 29 | 是 |  |  |  | “I am perfectly ready, I assure you, to keep my engagement; and, when your … | 说明：主句是 you shall name the very day of the ball（就由你来定舞会的日子）。 |
| B105 | 9 | 53 | 57 | 否 |  |  |  | Mrs. Bennet and her daughters then departed, and Elizabeth returned instantly to Jane, leaving … | 说明：这是一个非限制性定语从句。 |
| B106 | 10 | 54 | 49 | 是 |  |  |  | The perpetual commendations of the lady either on his hand-writing, or on the evenness … | 说明：这是一个主语非常复杂的句子。 |
| B107 | 10 | 54 | 4 | 否 |  |  |  | He made no answer. | 说明：句子很短，却是人物态度。 |

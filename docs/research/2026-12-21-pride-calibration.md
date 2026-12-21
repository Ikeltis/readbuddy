# 《傲慢与偏见》第 I–IX 章长难句阈值校准（2026-12-21）

问题：用户已经决定阈值往宽里放，目标定在 0.47：能顺着读、但有值得一讲的语法点的句子也要。这次用外部参考检验这个数，看要不要微调。判定沿用 `2026-12-21-long-sentence-judging.md` 推荐的 V02 请求：worth 用朴素的 W0，level 用分级描述的 L2；`avg = (worth_p + score/4)/2`，`level = clamp(2 + round(score), 2, 7)`。

## 结论先说

- **阈值建议用 0.46，比原定的 0.47 再松一档。** 数据上的拐点在 0.46：
  - 0.47 降到 0.46，多通过 11 句，其中 4 句是外部标过的 25 词以上长句（例如 “Elizabeth was so much caught by what passed, as to leave…”，“If you are not so compassionate as to…”）。外部长句的召回从 51/63（81%）升到 55/63（87%）。
  - 再降到 0.45，又多 14 句，外部长句一句也没多抓到（仍是 55/63）。所以 0.46 以下只会多出噪声。
  - 0.47 正好压在 3 句外部标过的句子上：S09 “Mr. Bennet was so odd a mixture…” avg = 0.470，S32 那句 0.471，“She was therefore obliged…” 0.471。同一请求重复跑，avg 最多相差约 0.026，所以这 3 句在 0.47 会随机翻转。0.46 给它们留了一点余量。
  - 如果坚持「宁缺毋滥」，0.47 也说得过去，两者只差 11 句，差别不大。**不要用 0.48 及以上**：0.48 时外部长句召回掉到 73%，0.50 时掉到 67%。
- **排序和外部参考一致。** 按「期」（外部系列每期是一段原文）看，外部标的句子在我们这一段里的排名中位数是第 2，平均 3.3（每段平均 12.8 句；相对名次 0.19，随机是 0.5）。我们每段前 m 名（m = 外部在这段标的句数）命中了 59/105 句，随机期望约 19 句。53 期里有 44 期至少命中 1 句。AUC（外部标的对没标的）：全部 0.84，只看 25 词以上 0.76。
- **通过的量**：只看判官，0.46 时 682 句里过 142 句（21%），外部标了 105 句。真实流程是「初筛 → 判官」，按现在的初筛是 97 句（14%），按下面建议改过的初筛是 112 句。第 Ⅵ 章明显偏多（108 句里过 37 句），这一章是卢卡斯家聚会和夏洛特谈婚姻的对话，警句和倒装多，外部在这章只标了 15 句（配额制）。
- **初筛会丢掉不少判官认为该讲的句子。** 0.47 时判官通过 131 句，其中 40 句（31%）不是初筛候选：18 句不到 20 词，7 句 20~24 词，15 句 25 词以上。这 15 句里有 8 句是外部标过的。漏掉的长句大多只有 1 个从句、嵌套 1 层，现在的规则要求 20 词以上且至少 2 个从句，所以过不了。**最小改动：加一条「≥ 25 词且 ≥ 1 个从句」。** 第 I–IX 章候选从 181 增加到 212（+17%），全书从 1919 增加到 2170（+13%，判官多花约 $0.006）。判官通过的 25 词以上的句子，初筛保住的比例从 84/99 升到 96/99；外部标过的从 43/51 升到 49/51。另外首字母图片的 bug 害得 S21（“OT all that…”）没成为候选，章首的 “LIZABETH…”“HEN Jane…”也受影响。这个修好以后能再收回 1 句。
- **两家外部来源都标的「强正例」**（第 I–V 章 11 句）：0.46 和 0.47 都过 7/11，25 词以上的过 7/8。唯一漏掉的长句是 “Mr. Robinson’s asking him…”（avg 0.383）。它是被分句切出来的半句，没有谓语，判官看不到上下文（见 §5 第 4 条）。另外 3 句是短句：S01（0.451）、“If I had known as much…”（虚拟语气，16 词），还有一个被分句切断的残句 “Lady Lucas quieted her fears a little by starting the idea of his”。
- **等级几乎没有区分度。** 0.46 时通过的 142 句里，139 句是 4 级（考研），5 级 2 句，3 级 2 句。L2 的 score 在通过的句子里只落在 1.32~2.64。如果想让等级有点用，可以考虑上次实验提过的 `2 + round(score + 0.3)`：结果是 4 级 118 句、5 级 25 句。外部标的句子在这个公式下是 48 句 4 级、17 句 5 级。这次没有参考等级，不建议据此定稿。
- **花费**：Jev 新调用 646 次（另外 36 句命中上次的缓存），**$0.0151**，平均每句 557 个输入 token。Claude **$0**：§5 的翻译和讲解是我直接写的，没有调用 Sonnet。

## 1. 做法

- 句子：`all_sents.json` 里《傲慢与偏见》第 I–IX 章（文件里是 ch 2~10）所有 ≥ 5 词的句子，共 682 句。不管是不是初筛候选，全部都跑判官。
- 判官：`judges.py` 里的 `W0` 和 `L2` 原样放进同一个请求，state 只放句子原文。用的是 `lib.jev`，缓存槽和上次实验的 `V02#0` 相同，所以上次测过的 36 句直接命中缓存。
- 外部参考 A：「喜乐成长路」精读系列，第 I–IX 章标了 105 句（`2026-12-21-pride-external-picks.json`）。期和段的对应关系用 `/tmp/pp-ext/eps.json` 每期的英文原文重新匹配，682 句里只有 1 句没归到任何一期。外部标注句如果被匹配到别的期，按它被标的那一期算。
- 外部参考 C：EnglishSky 第 I–V 章的 27 句（`/tmp/pp-ext/ensky_flags.json`），当作第二个标注者。两家都标的 11 句算「强正例」。
- 脚本和结果在 `/home/ops/.claude/jobs/69eee5d4/tmp/judge-exp/calib/`：`run_jev.py` → `jev_pride19.json`；`analyze.py` → `an.json`；`lists.py`、`prefilter.py`、`tables.py`。运行方式同上次：`docker compose -f compose.dev.yml run --rm -v <judge-exp>:/exp dev python /exp/calib/run_jev.py`，分析脚本在宿主机用 python3 跑。仓库代码没有改动。

## 2. 阈值扫描

「外部标注 ≥25 词的召回」是主指标，因为外部 105 句里不到 25 词的多半是讲语法考点的短句。「通过句里外部也标的比例」不能当精确率看：外部每段有配额，一段最多只标 2 句。

| 阈值 | 通过句数 | 其中是初筛候选 | 外部标注 ≥25 词的召回 | 外部 <25 词 | 外部全部 | 通过句里外部也标的比例 | 两家都标（强正例） | 强正例 ≥25 词 | EnglishSky 全部 |
|---|---|---|---|---|---|---|---|---|---|
| 0.44 | 165 | 107 | 56/63 = 89% | 16/42 | 72/105 = 69% | 44% | 8/11 | 7/8 | 12/27 |
| 0.45 | 156 | 104 | 55/63 = 87% | 12/42 | 67/105 = 64% | 43% | 8/11 | 7/8 | 12/27 |
| 0.46 | 142 | 97 | 55/63 = 87% | 10/42 | 65/105 = 62% | 46% | 7/11 | 7/8 | 9/27 |
| 0.47 | 131 | 91 | 51/63 = 81% | 9/42 | 60/105 = 57% | 46% | 7/11 | 7/8 | 9/27 |
| 0.48 | 120 | 83 | 46/63 = 73% | 9/42 | 55/105 = 52% | 46% | 7/11 | 7/8 | 9/27 |
| 0.49 | 107 | 77 | 45/63 = 71% | 7/42 | 52/105 = 50% | 49% | 7/11 | 7/8 | 9/27 |
| 0.50 | 96 | 67 | 42/63 = 67% | 4/42 | 46/105 = 44% | 48% | 6/11 | 6/8 | 8/27 |
| 0.51 | 87 | 61 | 39/63 = 62% | 3/42 | 42/105 = 40% | 48% | 6/11 | 6/8 | 8/27 |
| 0.52 | 74 | 53 | 36/63 = 57% | 2/42 | 38/105 = 36% | 51% | 5/11 | 5/8 | 6/27 |

阈值附近 3 档的句子，看了全文：

- **[0.47, 0.48)** 11 句，外部标了 5 句：S29（表语前置的全倒装）、S09、S32、“She was therefore obliged…”、“She did at last extort…”。没标的 6 句：“To this discovery succeeded…”（8 词，全倒装）、Robinson 那句的后半句，另外 4 句是普通的对话长句。
- **[0.46, 0.47)** 11 句，外部标了 5 句（4 句 ≥ 25 词）。没标的 6 句里有 3 句有明显的语法点：“All this she must possess”（宾语前置）、“nor did Sir William…”（nor 倒装）、“all that his library afforded”（省略）。剩下的是普通叙述（Mr. Philips 那句）、短感叹句和对话。用户想要「能顺读但有语法点」的句子，这一档正好合适。
- **[0.45, 0.46)** 14 句，外部只标了 2 句短句（S01 名句、“That is my idea of good breeding…”）。其余多是对话里的普通长句（Charlotte 和 Elizabeth 论婚姻、Mrs. Bennet 训 Lizzy 等），讲了用处不大。

## 3. 每章通过句数

只看判官，不经过初筛。

| 阈值 | Ⅰ | Ⅱ | Ⅲ | Ⅳ | Ⅴ | Ⅵ | Ⅶ | Ⅷ | Ⅸ | 合计 |
|---|---|---|---|---|---|---|---|---|---|---|
| 5 词以上句数 | 53 | 49 | 82 | 50 | 49 | 108 | 90 | 100 | 101 | 682 |
| 外部标注数 | 7 | 6 | 14 | 8 | 8 | 15 | 18 | 16 | 13 | 105 |
| ≥0.44 | 6 | 8 | 16 | 11 | 11 | 40 | 21 | 28 | 24 | 165 |
| ≥0.45 | 6 | 7 | 15 | 11 | 10 | 40 | 18 | 25 | 24 | 156 |
| ≥0.46 | 5 | 6 | 13 | 11 | 8 | 37 | 15 | 25 | 22 | 142 |
| ≥0.47 | 4 | 5 | 13 | 11 | 8 | 36 | 13 | 21 | 20 | 131 |
| ≥0.48 | 3 | 5 | 10 | 11 | 7 | 33 | 12 | 21 | 18 | 120 |
| ≥0.49 | 2 | 4 | 10 | 11 | 6 | 27 | 12 | 20 | 15 | 107 |
| ≥0.50 | 1 | 3 | 9 | 11 | 5 | 26 | 12 | 15 | 14 | 96 |
| ≥0.51 | 1 | 3 | 9 | 9 | 4 | 25 | 11 | 11 | 14 | 87 |
| ≥0.52 | 1 | 2 | 6 | 8 | 4 | 22 | 11 | 7 | 13 | 74 |

## 4. 段内排序（外部每期一段）

共 53 期有外部标注。我们前 m 名命中 59/105（随机期望约 19）；固定取前 2 名的口径是 59/103。外部标注句在段内的平均排名 3.30（中位数 2），相对名次 0.19（随机是 0.5）。44/53 期至少命中 1 句，16/53 期全部命中。

| 期 | 章 | 段内句数 | 外部标注数 m | 我们前 m 名命中 | 外部标注句在段内的排名 |
|---|---|---|---|---|---|
| 1 | Ⅰ | 9 | 2 | 2 | 1, 2 |
| 2 | Ⅰ | 16 | 1 | 1 | 1 |
| 3 | Ⅰ | 11 | 2 | 1 | 1, 8 |
| 4 | Ⅰ | 16 | 2 | 2 | 1, 2 |
| 5 | Ⅱ | 19 | 2 | 2 | 1, 2 |
| 6 | Ⅱ | 17 | 2 | 1 | 2, 5 |
| 7 | Ⅱ | 13 | 2 | 1 | 1, 4 |
| 8 | Ⅲ | 11 | 2 | 2 | 1, 2 |
| 9 | Ⅲ | 8 | 2 | 1 | 1, 5 |
| 10 | Ⅲ | 10 | 2 | 1 | 2, 3 |
| 11 | Ⅲ | 18 | 2 | 2 | 1, 2 |
| 12 | Ⅲ | 9 | 3 | 2 | 1, 2, 5 |
| 13 | Ⅲ | 27 | 3 | 2 | 1, 2, 12 |
| 14 | Ⅳ | 27 | 2 | 1 | 1, 19 |
| 15 | Ⅳ | 6 | 2 | 0 | 3, 5 |
| 16 | Ⅳ | 11 | 2 | 2 | 1, 2 |
| 17 | Ⅳ | 6 | 2 | 2 | 1, 2 |
| 18 | Ⅴ | 9 | 2 | 0 | 3, 5 |
| 19 | Ⅴ | 9 | 2 | 1 | 2, 5 |
| 20 | Ⅴ | 15 | 2 | 1 | 1, 4 |
| 21 | Ⅴ | 16 | 2 | 1 | 1, 7 |
| 22 | Ⅵ | 6 | 1 | 1 | 1 |
| 23 | Ⅵ | 14 | 2 | 1 | 1, 3 |
| 24 | Ⅵ | 15 | 2 | 1 | 1, 4 |
| 25 | Ⅵ | 6 | 2 | 1 | 1, 4 |
| 26 | Ⅵ | 17 | 2 | 2 | 1, 2 |
| 27 | Ⅵ | 9 | 2 | 1 | 1, 4 |
| 28 | Ⅵ | 15 | 2 | 1 | 1, 3 |
| 29 | Ⅵ | 26 | 2 | 0 | 12, 17 |
| 30 | Ⅶ | 6 | 2 | 2 | 1, 2 |
| 31 | Ⅶ | 9 | 2 | 1 | 1, 5 |
| 32 | Ⅶ | 10 | 2 | 0 | 3, 9 |
| 33 | Ⅶ | 12 | 2 | 2 | 1, 2 |
| 34 | Ⅶ | 11 | 2 | 1 | 1, 4 |
| 35 | Ⅶ | 12 | 2 | 1 | 2, 3 |
| 36 | Ⅶ | 12 | 2 | 1 | 1, 3 |
| 37 | Ⅶ | 7 | 2 | 2 | 1, 2 |
| 38 | Ⅶ | 11 | 2 | 1 | 1, 3 |
| 39 | Ⅷ | 8 | 2 | 1 | 1, 3 |
| 40 | Ⅷ | 18 | 2 | 0 | 5, 6 |
| 41 | Ⅷ | 12 | 2 | 1 | 1, 6 |
| 42 | Ⅷ | 12 | 2 | 2 | 1, 2 |
| 43 | Ⅷ | 13 | 2 | 1 | 1, 7 |
| 44 | Ⅷ | 15 | 2 | 0 | 3, 4 |
| 45 | Ⅷ | 13 | 2 | 0 | 4, 7 |
| 46 | Ⅷ | 9 | 2 | 0 | 5, 7 |
| 47 | Ⅸ | 8 | 1 | 1 | 1 |
| 48 | Ⅸ | 22 | 2 | 1 | 1, 13 |
| 49 | Ⅸ | 22 | 2 | 0 | 7, 9 |
| 50 | Ⅸ | 16 | 2 | 1 | 2, 3 |
| 51 | Ⅸ | 16 | 2 | 1 | 2, 4 |
| 52 | Ⅸ | 10 | 2 | 1 | 1, 4 |
| 53 | Ⅸ | 6 | 2 | 2 | 1, 2 |

## 5. 分歧句

### 5.1 avg ≥ 0.47 通过、外部没标的 71 句

外部按配额每段只标约 2 句，所以这些句子不能直接当成误报。「段内排名」是这句在本段按 avg 排的名次。

| avg | 等级 | 章 | 词数 | 初筛 | 段内排名 | 句子 |
|---|---|---|---|---|---|---|
| 0.642 | 4 | Ⅳ | 62 | 是 | 1/6 | Mr. Bingley intended it likewise, and sometimes made choice of his county; but, as he was now provided with a good house and the liberty … |
| 0.634 | 4 | Ⅵ | 28 | 否 | 2/15 | If the dispositions of the parties are ever so well known to each other, or ever so similar beforehand, it does not advance their felicit… |
| 0.616 | 4 | Ⅵ | 54 | 是 | 2/6 | By Jane this attention was received with the greatest pleasure; but Elizabeth still saw superciliousness in their treatment of everybody,… |
| 0.601 | 4 | Ⅳ | 54 | 是 | 2/6 | Elizabeth listened in silence, but was not convinced: their behaviour at the assembly had not been calculated to please in general; and w… |
| 0.598 | 4 | Ⅷ | 38 | 否 | 1/15 | The word is applied to many a woman who deserves it no otherwise than by netting a purse or covering a screen; but I am very far from agr… |
| 0.595 | 4 | Ⅸ | 60 | 是 | 2/22 | “I am sure,” she added, “if it was not for such good friends, I do not know what would become of her, for she is very ill indeed, and suf… |
| 0.590 | 4 | Ⅸ | 8 | 否 | 1/16 | “Of a fine, stout, healthy love it may. |
| 0.590 | 4 | Ⅵ | 45 | 是 | 2/9 | Mr. Darcy stood near them in silent indignation at such a mode of passing the evening, to the exclusion of all conversation, and was too … |
| 0.583 | 4 | Ⅸ | 27 | 是 | 1/16 | Elizabeth, for the sake of saying something that might turn her mother’s thoughts, now asked her if Charlotte Lucas had been at Longbourn… |
| 0.581 | 4 | Ⅵ | 53 | 是 | 2/6 | Though he had detected with a critical eye more than one failure of perfect symmetry in her form, he was forced to acknowledge her figure… |
| 0.581 | 4 | Ⅷ | 32 | 是 | 2/8 | His anxiety for Jane was evident, and his attentions to herself most pleasing; and they prevented her feeling herself so much an intruder… |
| 0.578 | 4 | Ⅵ | 67 | 是 | 3/9 | Elizabeth, easy and unaffected, had been listened to with much more pleasure, though not playing half so well; and Mary, at the end of a … |
| 0.573 | 4 | Ⅶ | 39 | 是 | 1/12 | They insist also on my seeing Mr. Jones—therefore do not be alarmed if you should hear of his having been to me—and, excepting a sore thr… |
| 0.571 | 4 | Ⅵ | 35 | 是 | 3/15 | “Yes: these four evenings have enabled them to ascertain that they both like Vingt-un better than Commerce, but with respect to any other… |
| 0.562 | 4 | Ⅴ | 18 | 否 | 1/9 | “Perhaps you mean what I overheard between him and Mr. Robinson: did not I mention it to you? |
| 0.560 | 4 | Ⅶ | 17 | 否 | 1/10 | If I wished to think slightingly of anybody’s children, it should not be of my own, however.” |
| 0.559 | 4 | Ⅵ | 29 | 是 | 3/6 | Of this she was perfectly unaware: to her he was only the man who made himself agreeable nowhere, and who had not thought her handsome en… |
| 0.557 | 4 | Ⅸ | 54 | 是 | 2/8 | LIZABETH passed the chief of the night in her sister’s room, and in the morning had the pleasure of being able to send a tolerable answer… |
| 0.555 | 4 | Ⅴ | 66 | 是 | 1/9 | It had given him a disgust to his business and to his residence in a small market town; and, quitting them both, he had removed with his …（EnglishSky 标） |
| 0.555 | 4 | Ⅶ | 30 | 是 | 2/11 | She was not equal, however, to much conversation; and when Miss Bingley left them together, could attempt little beside expressions of gr… |
| 0.554 | 4 | Ⅷ | 8 | 否 | 1/13 | I rather wonder now at your knowing any.” |
| 0.547 | 4 | Ⅵ | 10 | 否 | 1/26 | What would I give to hear your strictures on them!” |
| 0.547 | 4 | Ⅸ | 25 | 是 | 1/22 | “Certainly, my dear, nobody said there were; but as to not meeting with many people in this neighbourhood, I believe there are few neighb… |
| 0.546 | 4 | Ⅲ | 52 | 是 | 1/10 | His brother-in-law, Mr. Hurst, merely looked the gentleman; but his friend Mr. Darcy soon drew the attention of the room by his fine, tal… |
| 0.545 | 4 | Ⅵ | 19 | 否 | 2/14 | If I can perceive her regard for him, he must be a simpleton indeed not to discover it too.” |
| 0.544 | 4 | Ⅸ | 21 | 是 | 3/22 | “I wish I might take this for a compliment; but to be so easily seen through, I am afraid, is pitiful.” |
| 0.542 | 4 | Ⅵ | 26 | 否 | 2/26 | “You are considering how insupportable it would be to pass many evenings in this manner,—in such society; and, indeed, I am quite of your… |
| 0.542 | 4 | Ⅶ | 65 | 是 | 2/10 | I remember the time when I liked a red coat myself very well—and, indeed, so I do still at my heart; and if a smart young colonel, with f… |
| 0.536 | 4 | Ⅳ | 29 | 是 | 2/27 | HEN Jane and Elizabeth were alone, the former, who had been cautious in her praise of Mr. Bingley before, expressed to her sister how ver… |
| 0.536 | 4 | Ⅵ | 25 | 否 | 3/26 | “He is, indeed: but considering the inducement, my dear Miss Eliza, we cannot wonder at his complaisance; for who would object to such a … |
| 0.529 | 4 | Ⅸ | 13 | 否 | 3/16 | “There has been many a one, I fancy, overcome in the same way. |
| 0.526 | 4 | Ⅷ | 16 | 否 | 2/13 | “Are you so severe upon your own sex as to doubt the possibility of all this?” |
| 0.525 | 4 | Ⅲ | 55 | 是 | 3/18 | “Which do you mean?” and turning round, he looked for a moment at Elizabeth, till, catching her eye, he withdrew his own, and coldly said… |
| 0.524 | 4 | Ⅵ | 45 | 是 | 4/26 | “You excel so much in the dance, Miss Eliza, that it is cruel to deny me the happiness of seeing you; and though this gentleman dislikes … |
| 0.524 | 4 | Ⅷ | 40 | 是 | 1/9 | This she would not hear of; but she was not so unwilling to comply with their brother’s proposal; and it was settled that Mr. Jones shoul… |
| 0.521 | 4 | Ⅵ | 24 | 否 | 5/26 | Her resistance had not injured her with the gentleman, and he was thinking of her with some complacency, when thus accosted by Miss Bingl… |
| 0.516 | 4 | Ⅵ | 41 | 是 | 2/15 | He paused in hopes of an answer: but his companion was not disposed to make any; and Elizabeth at that instant moving towards them, he wa… |
| 0.512 | 4 | Ⅱ | 20 | 是 | 2/13 | “I do not know how you will ever make him amends for his kindness; or me either, for that matter. |
| 0.512 | 4 | Ⅳ | 22 | 否 | 3/11 | Mr. Bingley had not been of age two years when he was tempted, by an accidental recommendation, to look at Netherfield House.（EnglishSky 标） |
| 0.512 | 4 | Ⅷ | 25 | 是 | 2/9 | “Undoubtedly,” replied Darcy, to whom this remark was chiefly addressed, “there is meanness in all the arts which ladies sometimes condes… |
| 0.512 | 4 | Ⅷ | 39 | 是 | 3/9 | They solaced their wretchedness, however, by duets after supper; while he could find no better relief to his feelings than by giving his … |
| 0.511 | 4 | Ⅷ | 34 | 是 | 1/18 | “Yes, and her petticoat; I hope you saw her petticoat, six inches deep in mud, I am absolutely certain, and the gown which had been let d… |
| 0.511 | 4 | Ⅸ | 29 | 是 | 3/8 | In spite of this amendment, however, she requested to have a note sent to Longbourn, desiring her mother to visit Jane, and form her own … |
| 0.510 | 4 | Ⅲ | 38 | 否 | 2/8 | The girls grieved over such a number of ladies; but were comforted the day before the ball by hearing that, instead of twelve, he had bro… |
| 0.510 | 4 | Ⅷ | 21 | 否 | 2/15 | I cannot boast of knowing more than half-a-dozen in the whole range of my acquaintance that are really accomplished.” |
| 0.509 | 4 | Ⅵ | 27 | 是 | 3/17 | “Did not you think, Mr. Darcy, that I expressed myself uncommonly well just now, when I was teasing Colonel Forster to give us a ball at … |
| 0.502 | 4 | Ⅷ | 33 | 是 | 4/9 | Bingley urged Mr. Jones’s being sent for immediately; while his sisters, convinced that no country advice could be of any service, recomm… |
| 0.501 | 4 | Ⅳ | 16 | 否 | 3/27 | With your good sense, to be so honestly blind to the follies and nonsense of others! |
| 0.501 | 4 | Ⅷ | 54 | 否 | 3/13 | A woman must have a thorough knowledge of music, singing, drawing, dancing, and the modern languages, to deserve the word; and, besides a… |
| 0.500 | 4 | Ⅳ | 18 | 否 | 4/11 | On the strength of Darcy’s regard, Bingley had the firmest reliance, and of his judgment the highest opinion. |
| 0.496 | 4 | Ⅷ | 17 | 否 | 4/8 | Their brother, indeed, was the only one of the party whom she could regard with any complacency. |
| 0.496 | 4 | Ⅵ | 30 | 是 | 6/26 | He listened to her with perfect indifference, while she chose to entertain herself in this manner; and as his composure convinced her tha… |
| 0.495 | 4 | Ⅸ | 28 | 是 | 4/8 | She would not listen, therefore, to her daughter’s proposal of being carried home; neither did the apothecary, who arrived about the same… |
| 0.494 | 4 | Ⅴ | 34 | 是 | 2/9 | That the Miss Lucases and the Miss Bennets should meet to talk over a ball was absolutely necessary; and the morning after the assembly b… |
| 0.494 | 4 | Ⅷ | 46 | 是 | 5/13 | Mrs. Hurst and Miss Bingley both cried out against the injustice of her implied doubt, and were both protesting that they knew many women… |
| 0.489 | 4 | Ⅵ | 37 | 是 | 4/17 | And gravely glancing at Mr. Darcy, “There is a very fine old saying, which everybody here is of course familiar with—‘Keep your breath to… |
| 0.486 | 4 | Ⅸ | 25 | 否 | 5/8 | After sitting a little while with Jane, on Miss Bingley’s appearance and invitation, the mother and three daughters all attended her into… |
| 0.485 | 4 | Ⅵ | 46 | 是 | 3/6 | Miss Bennet’s pleasing manners grew on the good-will of Mrs. Hurst and Miss Bingley; and though the mother was found to be intolerable, a… |
| 0.485 | 4 | Ⅵ | 18 | 否 | 5/15 | As yet she cannot even be certain of the degree of her own regard, nor of its reasonableness. |
| 0.483 | 4 | Ⅱ | 43 | 是 | 1/17 | But if we do not venture, somebody else will; and after all, Mrs. Long and her nieces must stand their chance; and, therefore, as she wil… |
| 0.483 | 4 | Ⅵ | 9 | 否 | 7/26 | and pray when am I to wish you joy?” |
| 0.483 | 4 | Ⅸ | 19 | 否 | 4/22 | You will not think of quitting it in a hurry, I hope, though you have but a short lease.” |
| 0.483 | 4 | Ⅸ | 42 | 是 | 2/10 | The two girls had been whispering to each other during the whole visit; and the result of it was, that the youngest should tax Mr. Bingle… |
| 0.481 | 4 | Ⅰ | 10 | 否 | 2/11 | “It is more than I engage for, I assure you.” |
| 0.480 | 4 | Ⅷ | 24 | 否 | 3/12 | With a renewal of tenderness, however, they repaired to her room on leaving the dining-parlour, and sat with her till summoned to coffee. |
| 0.478 | 4 | Ⅴ | 24 | 否 | 3/9 | and his answering immediately to the last question, ‘Oh, the eldest Miss Bennet, beyond a doubt: there cannot be two opinions on that poi… |
| 0.478 | 4 | Ⅸ | 40 | 是 | 3/10 | She was very equal, therefore, to address Mr. Bingley on the subject of the ball, and abruptly reminded him of his promise; adding, that … |
| 0.475 | 4 | Ⅸ | 29 | 是 | 2/22 | He only meant that there was not such a variety of people to be met with in the country as in town, which you must acknowledge to be true.” |
| 0.473 | 4 | Ⅵ | 30 | 是 | 4/15 | “Your friend performs delightfully,” he continued, after a pause, on seeing Bingley join the group; “and I doubt not that you are an adep… |
| 0.473 | 4 | Ⅵ | 34 | 是 | 5/15 | “I had once some thoughts of fixing in town myself, for I am fond of superior society; but I did not feel quite certain that the air of L… |
| 0.470 | 3 | Ⅵ | 8 | 否 | 5/6 | To this discovery succeeded some others equally mortifying. |

### 5.2 外部标过、≥ 25 词、avg < 0.47 的 12 句

其中 0.46~0.47 之间有 4 句，阈值降到 0.46 就能收回。

| avg | 等级 | 章 | 词数 | 初筛 | 段内排名 | EnglishSky | 句子 |
|---|---|---|---|---|---|---|---|
| 0.464 | 4 | Ⅶ | 47 | 是 | 1/12 |  | “If you are not so compassionate as to dine to-day with Louisa and me, we shall be in danger of hating each other for the rest of our liv… |
| 0.463 | 4 | Ⅰ | 39 | 否 | 1/16 |  | You and the girls may go—or you may send them by themselves, which perhaps will be still better; for as you are as handsome as any of the… |
| 0.463 | 4 | Ⅸ | 29 | 是 | 2/6 |  | “I am perfectly ready, I assure you, to keep my engagement; and, when your sister is recovered, you shall, if you please, name the very d… |
| 0.460 | 4 | Ⅷ | 44 | 是 | 4/15 |  | Elizabeth was so much caught by what passed, as to leave her very little attention for her book; and, soon laying it wholly aside, she dr… |
| 0.441 | 4 | Ⅶ | 47 | 是 | 3/12 |  | “Well, my dear,” said Mr. Bennet, when Elizabeth had read the note aloud, “if your daughter should have a dangerous fit of illness—if she… |
| 0.429 | 3 | Ⅳ | 30 | 否 | 5/6 |  | Mr. Bingley inherited property to the amount of nearly a hundred thousand pounds from his father, who had intended to purchase an estate,… |
| 0.429 | 4 | Ⅶ | 28 | 是 | 1/12 |  | Elizabeth, feeling really anxious, determined to go to her, though the carriage was not to be had: and as she was no horsewoman, walking … |
| 0.412 | 3 | Ⅶ | 41 | 是 | 5/9 |  | Catherine was disconcerted, and made no answer; but Lydia, with perfect indifference, continued to express her admiration of Captain Cart… |
| 0.383 | 4 | Ⅴ | 32 | 是 | 5/9 | 标 | Mr. Robinson’s asking him how he liked our Meryton assemblies, and whether he did not think there were a great many pretty women in the r… |
| 0.344 | 3 | Ⅶ | 28 | 否 | 2/12 |  | Mrs. Bennet was prevented replying by the entrance of the footman with a note for Miss Bennet; it came from Netherfield, and the servant … |
| 0.329 | 3 | Ⅷ | 30 | 是 | 6/18 |  | “You observed it, Mr. Darcy, I am sure,” said Miss Bingley; “and I am inclined to think that you would not wish to see your sister make s… |
| 0.284 | 3 | Ⅰ | 28 | 否 | 8/11 |  | Lizzy is not a bit better than the others: and I am sure she is not half so handsome as Jane, nor half so good-humoured as Lydia. |
### 5.3 最有信息量的 6 句（给用户看的版本，同 calib-review.md）

1. 我们判要讲、外部没标（avg 0.634，4 级；初筛也没选中它）
If the dispositions of the parties are ever so well known to each other, or ever so similar beforehand, it does not advance their felicity in the least.
译：婚前双方就算对彼此的脾气摸得再透、性情再相近，也丝毫不会让婚后更幸福。
说明：句子不长，结构就是「if 从句 + 主句」。难在 ever so 是旧式说法，意思是「再怎么」，不是「永远」；if 在这里也要读成「即使」。不知道这一点就会读成「如果双方永远这么了解」，意思正好反了。卡住的是一个固定说法，不是句子结构。

2. 我们判要讲、外部没标（avg 0.642，4 级；是本段我们排第一的句子，外部在这段标了别的句子）
Mr. Bingley intended it likewise, and sometimes made choice of his county; but, as he was now provided with a good house and the liberty of a manor, it was doubtful to many of those who best knew the easiness of his temper, whether he might not spend the remainder of his days at Netherfield, and leave the next generation to purchase.
译：宾利先生也有置产的打算，有时连在哪个郡买都挑好了；可如今他已经有了一所好房子，又能在庄园里随意打猎，所以很多深知他性子随和的人都拿不准：他会不会就在内瑟菲尔德住一辈子，把买庄园的事留给下一代去办。
说明：后半句开头的 it 是个空位，真正的内容是隔了十几个词才出现的 whether 从句（「他会不会……」），中间还夹着一个修饰「那些人」的 who 从句。另外 whether he might not 意思是「会不会」，不是「会不会不」。这是典型的形式主语加插入成分，读者得停下来找主干。

3. 我们判要讲、外部没标（avg 0.590，4 级；只有 8 个词，初筛不会选它）
"Of a fine, stout, healthy love it may."
译：（诗）对一份健壮结实的爱情，也许倒是养料。
说明：这是伊丽莎白接达西的话。达西刚说「诗是爱情的食粮」，她回「对健壮的爱情也许是」。原句把 of 短语提到了句首，又把 be the food 整个省掉了，只剩 it may。单看这一句没法懂，要回到上一句把省掉的部分补回来。句子短，但确实会卡住。

4. 外部两家都标、我们没过（avg 0.383，4 级；是初筛候选）
Mr. Robinson's asking him how he liked our Meryton assemblies, and whether he did not think there were a great many pretty women in the room, and which he thought the prettiest?
译：（你是说）鲁宾逊先生问他喜不喜欢我们梅里顿的舞会，问他是不是觉得舞厅里漂亮姑娘很多，还问他觉得哪一位最漂亮？
说明：整句没有谓语动词，是「鲁宾逊先生的询问」这个名词短语，后面挂了 how、whether、which 三个并列问句。它接的是上一句的「你是说……」，后面一句「and his answering …」才是另一半。我们把它切成了单独一句，判官看不到上下文。三个问句的内容都简单，难点只在「找不到动词」这一下。

5. 外部标了、我们没过（avg 0.441，4 级；是初筛候选）
"Well, my dear," said Mr. Bennet, when Elizabeth had read the note aloud, "if your daughter should have a dangerous fit of illness—if she should die—it would be a comfort to know that it was all in pursuit of Mr. Bingley, and under your orders."
译：伊丽莎白把信念完后，班内特先生说：「好啊，亲爱的，万一你女儿得了重病，万一她死了，想到这全是为了追宾利先生，而且是奉你的命令，倒也算是个安慰。」
说明：语法点有两个：should 表示「万一」；it would be a comfort to know that… 里 it 是空位，真正的主语是 to know that…。两者都是常见句型，读起来基本是顺的。真正要读懂的是班内特先生在说反话，这属于理解语气，不是解析结构。

6. 外部标了、我们没过（avg 0.284，3 级；初筛也没选中）
Lizzy is not a bit better than the others: and I am sure she is not half so handsome as Jane, nor half so good-humoured as Lydia.
译：丽萃一点也不比别的几个强；我敢说，她论模样远不如简，论脾气也远不如莉迪亚。
说明：结构就是两个并列的比较，从左往右读下去就行。外部挑它是因为 not half so … as … 这个说法：意思是「远不如」，不是字面上的「不到一半」。这是词组问题，查一下就懂，用不着拆结构。

## 6. 初筛（规格 §3.3）的损失和最小改动

0.47 时判官通过 131 句，其中 40 句不是初筛候选：

| 词数 | 通过但不是候选 | 其中外部标过 |
|---|---|---|
| < 20 | 18 | 2（“Nothing but concern for Elizabeth…”、“I entreat you not to suppose…”） |
| 20~24 | 7 | 2 |
| ≥ 25 | 15 | 8 |

25 词以上丢掉的 15 句，spaCy 特征几乎都是「1 个从句、嵌套 1 层、没有标签」。现在的规则要「≥ 20 词且 ≥ 2 个从句」，或者「≥ 40 词且并列比 < 0.15」，这两条都过不了。另外 2 句是首字母图片 bug 造成的（S21 的「OT all that」，从句数被分析成 0）。

各种改法模拟的结果（第 I–IX 章 682 句，全书 5756 个 ≥ 5 词的句子；阈值 0.47）：

| 初筛改法 | 第 I–IX 章候选 | 全书候选 | 判官通过的 131 句里保住 | 通过且 ≥ 25 词的 99 句里保住 | 外部标过、≥ 25 词且通过的 51 句里保住 |
|---|---|---|---|---|---|
| 现状 | 181 | 1919 | 91 | 84 | 43 |
| **A：加一条「≥ 25 词且 ≥ 1 个从句」** | **212** | **2170** | **103** | **96** | **49** |
| B：长句门槛 40 → 30 | 195 | 2023 | 97 | 90 | 47 |
| C：平铺比 0.15 → 0.20 | 183 | 1928 | 93 | 86 | 45 |
| D：加一条「≥ 20 词且 ≥ 1 个从句」 | 242 | 2396 | 110 | 96 | 49 |
| A+B | 214 | 2186 | 104 | 97 | 50 |

建议：

1. **采用 A。** 改动只有 `is_candidate` 里一行，全书多 251 个候选，Jev 多花约 $0.006。25 词以上该讲的句子几乎都能保住（96/99）。D 多出来的候选全是 20~24 词的句子，判官通过的长句一句也没多保住，不划算。
2. **修首字母图片的 bug**（上次实验 §6 已经提过）。S21 是外部两家都标的强正例，判官给了 0.617，现在却因为这个 bug 没进候选。
3. **25 词以下的句子不必为了它们改初筛。** 判官给它们打分偏高（“Of a fine, stout, healthy love it may.” 0.590，“I rather wonder now at your knowing any.” 0.554），但大多是对话里的短句，要靠上下文才能懂（省略、前置）。spec 的定位是长难句，这部分丢了可以接受。如果以后想收「短但有倒装」的句子，可以给初筛加一个「句首介词短语或表语，后面跟动词再跟主语」的全倒装标签，放进 STRONG（例如 “To this discovery succeeded…”、“Amongst the most violent against him was…”）。现在不必做。
4. 分句也有问题，会切出半句：“Mr. Robinson’s asking him … the prettiest?”，以及 “Lady Lucas quieted her fears a little by starting the idea of his”（后半截被切掉了）。这类句子判官判不准。属于 spaCy 分句问题，影响不大，记一笔就够了。

## 7. 等级分布

| 等级（2 + round(score)） | 0.46 通过（142） | 0.47 通过（131） | 全部 682 句 |
|---|---|---|---|
| 2 四级 | 0 | 0 | 192 |
| 3 六级 | 2 | 2 | 315 |
| 4 考研 | 139 | 127 | 173 |
| 5 雅思/托福 | 2 | 2 | 2 |

5 级的 2 句是 “But no sooner had he made it clear…”（no sooner 倒装）和 “On his approaching them soon afterwards, though without seeming…”。3 级的 2 句是 “To this discovery succeeded…”和 “She did at last extort…”。如果改用 `2 + round(score + 0.3)`，0.46 时是 4 级 118 句、5 级 25 句。外部标过的通过句里，是 4 级 48 句、5 级 17 句，5 级大多是倒装或多层嵌套的叙述长句，看起来更合理。不过这次没有等级的参考标注，建议实测时让用户看几句 5 级的再定。

## 8. 最终建议

1. 判定阈值：**`avg ≥ 0.46`**（一个常量）。理由见「结论先说」：0.46 是外部长句召回的拐点（87%，再往下降不再增加），又避开了 0.47 正好压着 3 句外部标过的句子、会随机翻转的问题。按真实流程（改过的初筛 + 0.46），第 I–IX 章大约解析 112 句，平均每章 12 句，第 Ⅵ 章最多（29 句）。
2. 初筛加一条「≥ 25 词且 ≥ 1 个从句」，并修首字母图片的 bug。
3. 等级先保持 `2 + round(score)`。等级分布几乎全是 4 级，界面上显示等级的意义不大。`+0.3` 的偏移留到用户实测后再定。
4. §5 里的 6 句分歧句已经整理成 `/home/ops/.claude/jobs/69eee5d4/tmp/calib-review.md`，请用户看过后回答：第 1~3 条（我们判要讲、外部没标），他是想看讲解还是嫌多余？第 4~6 条（外部标了、我们没过），他是否需要？如果用户觉得 1~3 条多余，阈值回到 0.47~0.48；如果觉得 5、6 条也要，说明用户要的是「语法考点」，那就不是调阈值能解决的，需要在 worth 问题里加上考点。

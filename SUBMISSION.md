# 阅读01｜科研 PDF 文档解析 — 提交说明

## 好任务：为什么值得做

一道"读论文并回答"的题，真正的失败点不在模型会不会推理，而在**它读到的到底是不是论文本身**。

PDF 不是字符串。它是一堆带坐标的字形，加上一条内容流；而内容流的顺序经常和人阅读的顺序无关。双栏论文里，`extract_text()` 会把左右栏交错吐出来：

```
… measurement of the catalyst was | S02 The shift is reproducible … | taken after each cycle …
```

这不是排版噪音，是一句**原文里不存在的话**，而且会被自信地引用、标注、写进答案。评审要去核对，就得自己重新读一遍 PDF；到那一步，"可核验"已经名存实亡。

所以这道题值得做的地方是：把"读到了什么"变成可指认的结构——每段文字带着页码和坐标，读不出的部分明确标成读不出。**提得全、排得对、拆得清、核得回**这四件事，前三件是手段，第四件才是目的。

## 好作品：怎么用

一个 Agent 可直接加载的 Skill，入口是 `scripts/pdfparse.py`，无模型、确定性输出。

```bash
python scripts/pdfparse.py --doctor                    # 这台机器实际能做什么
python scripts/pdfparse.py paper.pdf --out parse/ \
       --case-json /input/case.json                    # case_id 直通到结果
python scripts/selfcheck.py parse/result.json          # 先验证据库，再写答案
```

产出 `result.json`（status / 章节树 / blocks / 表格 / 公式 / 题注 / 脚注 / 参考文献 / provenance / uncertainty）、`text.md`（带块号的阅读序正文）、`sections.json`、`tables/*.csv|md`、`evidence_map.json`。

关键流程（细节见 `docs/METHOD.md`）：

1. **按几何定顺序，不按内容流。** 先用窄行找栏缝（全宽标题会把栏缝盖住，所以宽行不参与搜索），跨栏缝的行是全宽元素——作为硬分隔切带；带内先读左栏到底、再读右栏。这是把交错彻底消掉的那一步。
2. **页眉页脚先剔除再成句。** 顶部/底部 8.5% 边带内、数字折叠后形状在多页重复的行判为书眉；剔除记录连同页码和判据一起留在 `running_heads_removed[]`。
3. **成段用三个信号**：字号/字重变化、局部行距基线之上的间隔、缩进方向（向右=新段起，向左=缩进段回行）。对称的"左边缘相同"判据会把每个缩进段粘到上一段，这是实测踩到的坑。
4. **公式与编号按基线合并**，`[2]` 这类右对齐编号不会再变成孤立单字块；表格按 `find_tables` 出网格，表内文字从正文流中移出并注明移了几行，避免重复计数；参考文献**逐行**切分（跨页块里常有上一条的尾和下一条的头）。
5. **读不出就说读不出。** 无文字层且无 OCR → 该页不进 `blocks`，进 `uncertainty[]`（severity high）。`status` 由这些决定，informational 级别的提示不会把整体降级——否则表格页全都标 partial，字段就没人看了。

答案层（`/app/output/result.json`）与证据层（`parse/result.json`）分离：引用必须指向真实存在的块号，`quote` 必须是该块 `text` 的子串，填不出的契约字段写 `null` 并附不确定性原因，不写空串、不猜。

## 好效果：对照与数字

同 PDF、同机器，只差是否加载本 Skill。基线就是 Agent 最常做的动作：`page.get_text("text")`（另附 `sort=True` 变体，避免只挑弱基线）。

| 维度 | 基线 `get_text` | 本 Skill |
|---|---|---|
| 双栏阅读序，逆序对（越少越好） | 4 | **0** |
| 跨栏拼接错误（把两段拼成一句） | 5 | **0** |
| 完全正确的段落序 | 0/1 | **1/1** |
| 书眉混进正文 | 是 | **否** |
| 表格单元格网格（合并双层表头） | 无网格，只有散字符串 | **30/30 = 100%，`header_rows: 2`** |
| 公式与编号同处一体 | 0/3（公式文字 3/3 可见，编号永远另起一行） | **3/3** |
| 章节树 | 无结构 | **6/6，层级逐项一致** |
| 参考文献条目 | 无（一坨文本） | **4/4，含年份** |
| 脚注对象 | 0 | **1/1** |
| 纯图片页 | 0 字符，且**什么都不说** | 0 字符 + 显式 `no-text-layer`（high） |

最后一行是这次对照里最说明问题的：两边都吐 0 个字符，区别在于基线让 Agent 从空字符串里编答案，而 Skill 把这一页写进 `uncertainty`，Agent 只能如实报告读不到。

复现：`python src/reproduce.py`（约 13 秒，含语料生成、5 个案例解析、自检、对照），`python bench/evaluate.py` 出表。原始数字在 `bench/report/benchmark.json`。

合成语料之外，我也用两篇真实公开论文做了结构体检（不计分，只做可用性核对）：

| | `arXiv:1512.03385v1`（ResNet / CVPR） | `arXiv:1706.03762v7`（Transformer / NeurIPS） |
|---|---|---|
| 状态 / 页数 | success，12 页 | success，15 页 |
| 识别为双栏的页 | 12 页中 10 页 | 15 页中 0 页（该文全文单栏，这是正确结果） |
| 标题 | Deep Residual Learning for Image Recognition | Attention Is All You Need |
| 作者 | 4 人全中 | 8 人全中，`∗`/`†` 标记保留 |
| 章节 / 层级跳级 | 19 / 1 处 | 25 / 0 处 |
| 参考文献 | 50 | 40 |
| 自检 5 项 | 全过 | 全过 |

这一步抓出四个合成语料没暴露的问题，都已修：标题被 arXiv 侧边戳抢走；含行内公式的行被逐个判成粗体（导致段落无法合并）；同一视觉行被拆成多个文本对象（"…dimensions). So"）；以及**严格"空栏缝"检测在真实页面上几乎必然失败**——一个跨栏题注就能把栏缝封死，ResNet 有 9 页因此被误读成单栏。现在改成覆盖率扫描 + 6% 跨栏容忍。复现：`python bench/real_world_check.py <任意论文.pdf>`。

**必须说清的边界**（`docs/BENCHMARK.md` 有完整版）：

- 语料是我自己合成的 5 个案例，真值由我写定；它证明这些失效模式被处理了，**不证明**未见过的期刊 PDF 一定正确。平台的三个正式案例我没有见过。
- 每项样本量 n=1，100% 不等于"总是"。
- 基线是常见默认路径，不是天花板；手写 XY-cut 会更强，但这个对照要说明的是默认路径的问题，不是极限。
- 合成页的内容流被刻意写成"逐行跨页"（row-major），这确实是真实生产者会出现的行为，但不是唯一一种；若内容流本就是列优先，基线得分会更好、增益会更小。
- 不计时。两个耗时数字含义不同，别混着引用：`execution/run.json` 的 `wall_time_s`（≈14.5 s）是**复现一次**的耗时，含 5 个 PDF 的现场生成；打包清单 `arm_manifest.json` 里的 `execution.wall_time_s`（≈2046 s）是 **trace 的时间跨度**，即整个构建会话的长度。两个都不是效率结论。

## 提交材料清单

| 材料 | 位置 |
|---|---|
| Skill 本体 | `SKILL.md`（YAML frontmatter：name/description/version/entry） |
| 运行脚本 | `scripts/pdfparse.py`、`scripts/selfcheck.py`、`src/reproduce.py`、`bench/make_cases.py`、`bench/evaluate.py` |
| 规则文档 | `rules/answer_contract.md` |
| 使用与方法说明 | `docs/USAGE.md`、`docs/METHOD.md`、`docs/LIMITS.md`、`docs/BENCHMARK.md` |
| 最小调用示例 | `examples/case.json`、`examples/result.json`（已标注为示例，非正式案例结果） |
| 运行证据 | `execution/run_log.md`、`execution/run.json`、`results/*/result.json`、`characterization.json`、`trace/trace.jsonl` |
| GitHub | `GITHUB_URL.txt` |

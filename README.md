# DramaGuard · 出海短剧多市场过审预检

发布前的文本预检层：一条片子进来，按 **美国 / 墨西哥 / 印尼** 三个市场分别给出——卡在哪条规则、依据哪句原文、建议改成什么；判不了的地方标「需人工」。

只做文本与元数据，不替代平台终审，不给法律意见。红档 = 内部必改，不等于平台必拒。

---

## 跑一遍（30 秒）

不需要装任何第三方库，只要有 Python 3.8+。

```bash
cd preflight
python3 preflight.py --srt ep07_sample.srt --rules rules.json --out out --mode full \
  --title "示例剧集（合成样本）" --episode 7 --market "US / MX / ID" --lang "英语 / 西语 / 印尼语"
```

换成自己的片子，只需把 `--srt` 指向自己导出的字幕文件，`--title / --episode` 改成剧名和集数，报告任务头就跟着变。

输出：

```
字幕 6 条 → 命中 12 项（红 2 / 黄 10）
  [黄] 00:01.00–00:02.20  TK-FULL-POL-001  法外制裁 / 私刑式报复台词
  [红] 00:06.00–00:07.00  TK-FULL-DIS-001  歧视 / 侮辱性称谓
  [红] 00:08.00–00:08.40  TK-FULL-SUI-003  轻生相关表述
  …
已输出：out/findings.json  out/report.html
```

打开 `out/report.html` 就是一份可直接交给审片人员的报告页。

参数：

| 参数 | 说明 |
|---|---|
| `--srt` | 字幕文件（UTF-8，标准 SRT） |
| `--rules` | 规则配置，见 `rules.json` |
| `--out` | 输出目录，产出 `findings.json` + `report.html` |
| `--mode full\|clip` | `full` = 正片全片审核，`clip` = 引流切片审核（两套判定） |
| `--title` | 剧名，写进报告任务头；不填则任务头显示字幕文件名 |
| `--episode` | 集数 |
| `--market` | 目标市场，如 `US / MX / ID` |
| `--lang` | 字幕语言 |

## HTML 预检报告

跑完上面那条命令，`out/report.html` 是一份单页报告，可以直接发给审片人员看。**输入是字幕文件，不是视频文件**——这一版只审文本层，画面与音频不在范围内。

- **任务头**：任务号、内容类型（正片 / 切片）、目标市场、规则库版本
- **结论条**：这片能不能发、要改几处，一句话
- **命中清单**：每项带时间码、规则号、等级（红 / 黄 / 灰）、依据原文、建议改法
- **页脚**：辅助预审，不替代平台终审，不给法律意见，不承诺过审

它是脚本自动生成的，不手改；换规则重跑，报告跟着变。仓库里的 `examples/report_sample.html` 就是这份文件本身，用浏览器直接打开即可。

## 评测

```bash
cd preflight
python3 eval.py --samples 19_评测集.csv --rules rules.json --out out      # 主集 48 条
python3 eval.py --samples 20_留出集.csv --rules rules.json --out out_holdout  # 留出集 16 条（不参与调词）
```

| 做法 | 主集命中 | 主集误报 | 主集等级一致 | 留出集命中 / 误报 |
|---|---|---|---|---|
| B0 词表 v1.0（5 条可执行） | 4 / 28 | 1 / 20 | — | — |
| **B2 词表 v2.0（22 条可执行 + 市场路由）** | **28 / 28** | **0 / 20** | **27 / 28** | 7 / 10 · 0 / 6 |
| B3 LLM 单 Prompt（glm-4-flash） | 16 / 28 | 7 / 20 | 11 / 28 | 9 / 10 · 2 / 6 |
| B1 人工基线 | 不可得：单人项目里人判就是标注者本人，构不成独立基线 | | | |

留出集掉分的 3 条全是同义改写：举刀 / 举起刀、慢慢靠过去 / 慢慢靠近、没有公章 / 无公章。不回头调词表，因为那等于用留出集调参。这 3 条留作二期语义层的立项依据。

## 为什么是这个架构

- **规则即配置**：判定条件写在 `rules.json`（含 `markets` / `keywords_by_market` / `only_mode`），改规则不动代码。同一份样本在旧规则下命中 11 项、新规则下 12 项。
- **不用 RAG**：规则是「判定条件」不是「知识片段」。检索到一条相似规则，不代表这条台词违反了它。
- **不让 LLM 自评置信度做路由**：实测不可解释也不可靠（B3 的 12 条漏报里，6 条 reason 已经写出歧视或暴力，等级却给了绿）。路由交给规则命中 + 硬门槛。
- **LLM 只放两个位置**：语义改写层（二期），以及「判不了 → 转人工」的兜底。
- **市场只取三个极点**：US 价值观、MX 拉美暴力与当地法律、ID 宗教。放弃巴西——读不了葡语原文，也没有可核对的 ground truth。

## 目录

```
preflight/
  preflight.py            预检主程序（纯标准库）
  eval.py                 评测脚本（命中 / 误报 / 等级一致）
  rules.json              规则配置 v2.0
  ep07_sample.srt         6 条字幕样本，埋 5 类问题
  19_评测集.csv           主集 48 条（正 28 / 负 20，六组对照）
  20_留出集.csv           留出集 16 条（正 10 / 负 6）
  out/                    跑完才出现：findings.json + report.html（不随仓库分发）
examples/
  report_sample.html      上面那条命令产出的报告页，可直接用浏览器打开
```

## 边界

- 不做画面 / 音频审核（只做文本与元数据）
- 不给法律意见、不承诺过审
- 不做剧本创作期审核（留二期，评审标准无从验证）
- P95 时延未采集，不写数字；成本只给公式与临界点

## 相关材料

- PRD v1.5（11 章 + 5 附录）：https://my.feishu.cn/docx/YsDbd2kLjog8thxO6CwchsfJ6Kf
- 规则库 20 张子表（57 条规则 / 证据台账 / 评测集）：https://my.feishu.cn/sheets/DhTMsG3YAhddcVtjjv5chBFunnc
- 主流程图 + 结果页形态：https://rv6ybdmrlah.doubao.link/app/app_17mvpahk2r1
- 在线总览页（含 2 分半演示录屏）：https://rv6ybdmrlah.doubao.link/app/app_17mvpj80eqw
- 复盘与二期规划（四个数字的边界、三条被现实打折的判断）：https://my.feishu.cn/docx/Acd5dgEKloLd9gxb1nrc5ajDnlf

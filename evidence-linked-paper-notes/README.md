# 证据链接的文献笔记

这个 Skill 帮助 Agent 把实际提供的论文整理成按原文章节组织、可检索的结构化笔记。每条笔记都带可复核的来源锚点（页码、块编号、精确引文），并显式记录未覆盖范围与不确定项。Agent 负责阅读、归纳和科学判断；随附脚本只负责建立来源清单、组织工作文件、检查锚点、渲染与检索，**不判断结论是否正确**。

## 依赖

- Python 3.9+
- 首选 PDF 提取需要 PyMuPDF；备选路径需要 `pdfplumber`（本地测试 0.11.9）
- 其余脚本只使用 Python 标准库
- 不需要联网；扫描件需环境已具备的 OCR 工具

## 使用

1. 先读案例的 `case.json`、`task.md` 和实际材料，确认范围与输出契约
2. 建立来源清单（PDF 走 PyMuPDF 或 pdfplumber，纯文本直接建清单）
3. `prepare_notes.py` 生成逐节工作文件
4. Agent 按章节填写 `sections`、`fields`、`notes`、`uncertainties`，每条笔记附**从原文复制**的精确引文
5. `audit_notes.py` 对照独立清单校验锚点、页码、引文和数字
6. `render_notes.py` 输出可读 Markdown，`search_notes.py` 按词检索

## 命令

命令统一写作 `python3`；若环境只提供 `python`，先用 `command -v python3 || command -v python` 确认实际名称再替换，两者都不存在时报缺少运行时，不要静默安装。以下路径为示例，按案例实际文件替换。

```bash
python3 scripts/extract_pymupdf_map.py INPUT.pdf --out work/source_map.json --pages 1-3
python3 scripts/build_source_map.py INPUT.txt --type text --out work/source_map.json
python3 scripts/prepare_notes.py work/source_map.json --out work/notes.json
python3 scripts/audit_notes.py work/source_map.json work/notes.json --out work/audit.json
python3 scripts/render_notes.py work/source_map.json work/notes.json --out work/notes.md
python3 scripts/search_notes.py work/source_map.json work/notes.json --query term
```

`prepare_notes.py --resume` 只在来源清单未变时保留已有工作文件；来源变化时旧笔记会保留并列入待核对项。

## 产物

| 文件 | 内容 |
|---|---|
| `notes.json` | 工作文件：`paper`、`scope`、有序 `sections`、`fields`、`notes`、`uncertainties` |
| `audit.json` | 锚点、页码、引文、数字与覆盖情况的检查结果 |
| `notes.md` | 与原文结构对应的可读笔记 |
| `visibility.json` | 可选，二次提取对照，仅说明“某段文字是否被另一路径看到” |

## 边界与核查口径

- 来源清单只覆盖**已提取**的文本，无法证明原 PDF 无漏字或缺页；跨页、跨栏和表格需对照原页
- `seen` 只表示二次提取命中，不代表内容可见或笔记成立；`not_seen`、`partial`、`outside_page` 必须回原页确认
- 两条路径都用 PyMuPDF 时不算独立校验
- 自动检查是复核线索，不是结论；数字可能被合法改写或由原文推导
- 900 秒预算内应先保存诚实的部分结果，并把未处理页写进覆盖范围

## 来源

内容依据本目录 `SKILL.md` 与实际脚本行为整理，无外部数据依赖。

# 证据链接的科研阅读 Skills

三个可直接交给 Agent 加载的 Skill，主题都是「读论文要有出处」：把结论、笔记、论断和关系都指回原文的页、块与引文，并显式标注未覆盖与不确定的部分。脚本只做清单、组织、检查和导出，科学判断由 Agent 完成。

| 目录 | Skill | 用途 |
|---|---|---|
| [evidence-linked-paper-notes](evidence-linked-paper-notes/) | `evidence-linked-paper-notes` | 把论文整理成按章节组织、可检索的结构化笔记，每条笔记带来源锚点 |
| [evidence-nanopublication](evidence-nanopublication/) | `evidence-nanopublication` | 抽取原子化科学论断，附精确证据与出处，导出未发布的 nanopublication 草稿 |
| [evidence-literature-graph](evidence-literature-graph/) | `evidence-literature-graph` | 构建并按方向查询文献知识图谱，跨文献对齐保持保守 |

## 共同约定

- 依赖 Python 3.9+；PDF 提取首选 PyMuPDF，备选 `pdfplumber`（本地测试 0.11.9），其余脚本只用标准库
- 文档中的命令统一写作 `python3`；若环境只提供 `python`，先用 `command -v python3 || command -v python` 确认实际名称
- 不联网、不安装、不签名、不上链；不提交预制答案，正式案例与评分由平台提供
- 三个 Skill 各自独立，可单独取用，互不依赖

## 目录结构

每个子目录都是一份完整的 Skill：`SKILL.md`（入口与流程）、`README.md`（依赖、命令、产物、边界）、`scripts/`（可执行脚本）、`references/`（方法说明）、`examples/`（合成示例，不是正式案例结果）。

## 使用

把需要的子目录整个复制到 Agent 的 Skill 目录（或平台的 `/skills/` 下），读 `SKILL.md` 即可。每个子目录的 README 里有完整的调用顺序与产物清单。

## 许可与来源

内容由作者撰写，示例材料为合成数据，不含第三方受限论文全文。

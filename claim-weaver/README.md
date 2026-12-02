# Claim Weaver — 原子断言与可回溯证据

独立设计的 Nanopublication Skill，服务于玻尔 [阅读14｜Nanopublication](https://play.bohrium.com/challenge/product-arena-09-0e8befd4)。Agent 从实际论文中拆出独立断言，保留条件与否定，绑定原文精确片段，再导出 JSON、JSONL 和未发布 TriG 草稿。所有实现、说明和教学样例在本项目独立编写，没有复制或修改工作区已有参赛实现。

版本：1.0.0。发布日期：2026-12-02。维护方式：通过本公开仓库的版本记录维护；核心逻辑与字段规范同时更新。平台正式案例和公平对照由主办方运行，本项目不包含其预制答案或伪造分数。

## 设计重点

- **一条可判断的结论一张卡**：主体—关系—对象与条件一起保存；估计值和区间不强行拆开。
- **证据绑定可检查**：原始文件 SHA-256、来源映射 SHA-256、块 ID、字符区间和精确原文共同定位。
- **科学判断单独记录**：原子性、主体方向、否定、数值单位、适用范围、证据充分性分别复核。
- **不同层面的结论不混淆**：结构合法、引文匹配、语义支持、任务完成分别记录；脚本不声称能证明科学蕴含。
- **输出保留上下文**：TriG 使用带限定条件和极性的重述语句，避免把局部结果导出为无条件事实。

## 安装与依赖

复制整个 `claim-weaver` 文件夹到支持 `SKILL.md` 的 Agent 技能目录。Codex 可放到 `~/.codex/skills/claim-weaver`，也可直接让 Agent 读取本目录的 `SKILL.md`。Harbor 提交时 ZIP 解压根目录应直接看到 `SKILL.md`；平台会安装到 `/skills/weekly-skill`，无需修改技能名称。

Python 3.9+。文本映射、证据审计、JSON/JSONL/TriG 导出只使用标准库。需要 PDF 时安装 PyMuPDF；需要 JSON Schema 校验时安装 jsonschema；独立 RDF 解析测试使用 rdflib。可选环境准备：

```bash
python -m pip install -r requirements-optional.txt
```

比赛运行时优先使用已提供的环境，勿因可选依赖缺失反复联网安装。兼容范围见依赖文件，实际验证版本见 `VALIDATION.md`。核心过程无需联网，无密钥、个人路径或其他 Skill 依赖。

## 最小完整调用

在本目录运行：

```bash
python examples/demo.py ../demo-run
```

该命令会创建明确标为虚构的原文、来源映射、工作台账和 20 条演示断言，然后执行真实审计与导出。`demo-run` 必须是新建或空目录。预期为 20 条结构化记录，其中 16 条为满足该演示审查条件的本地草稿，另外 4 条分别保留推论、不支持、反证、不确定状态。它是接口与脚本示例，**不是模型自动抽取能力测试或官方案例成绩**。

示意输出（节选，完整结果由命令生成）：

```json
{
  "case_id": "synthetic-claim-weaver-20",
  "status": "success",
  "claims": [
    {
      "id": "C01",
      "text": "At 25 °C, catalyst L raised conversion from 42% to 61% compared with the uncatalysed reaction.",
      "relation": "increases",
      "status": "supported"
    },
    {
      "id": "C15",
      "text": "The material density was 3.1 g/cm³.",
      "status": "unsupported"
    }
  ]
}
```

这里的 `success` 仅表示完整处理了“包括反例在内的 20 条演示卡”任务，不表示 C15 为真；省略字段只为展示简洁，不能将这段节选作为正式输出。

真实使用：让 Agent 按 `SKILL.md` 阅读输入、生成映射和空台账、实际填写断言与证据、执行审计，并适配真实案例契约。示例指令：

> 使用 $claim-weaver 读取本次 case.json、task.md 和论文。按要求拆分结论，保留所有限定条件，逐条附原文位置与来源，区分直接支持、推论、反证和无法判断，生成契约要求的 result.json 与可复用草稿。

## 文件与输出

| 路径 | 用途 |
|---|---|
| `SKILL.md` | 触发条件、执行流程、工具调用和异常处理 |
| `references/fields.md` | 输入台账字段、状态与关系词表 |
| `references/extraction.md` | 断言粒度、证据充分性、冲突与科学边界 |
| `references/output.md` | 输出契约适配与 RDF 含义 |
| `scripts/claim_weaver.py` | 统一 CLI：map / init / audit / export / validate-result |
| `examples/cards.json` | 20 条跨材料、环境、计算领域的虚构教学卡 |
| `examples/demo.py` | 可运行的完整调用示例 |
| `tests/test_pipeline.py` | 错误引文、版本漂移、冲突、降级、契约和 RDF 等回归检查 |

运行后产生 `result.json`（结构化结果）、`claims.jsonl`（每行带所需来源）、`nanopublications.trig`（本地草稿）、`audit.json`、`ledger.snapshot.json`、`review.md`。正式运行最终结果放在 `/app/output/result.json`，字段和类型必须符合实际 `output_contract`。

## 自查与限制

```bash
python -m unittest discover -s tests -v
```

可选依赖缺失时相关测试会明确跳过；跳过不算通过该能力验证。请查看完整输出。

源映射不是 OCR 真值；多栏顺序、符号、图表、扫描页仍需视觉核对。自动精确引文门槛仅覆盖文本证据，图像专属证据必须标注为手工/Agent 视觉核验。缺少语义复核不能导出 supported 草稿；填入复核文字也不等于独立验证已经发生。来源元数据缺失保留 unknown，并阻止通用结果被标为完整。冲突和不可判断内容不能靠填写“已检查”绕过硬校验。

TriG 是未签名、未发布的本地结构，SHA-256 URN 不是 Trusty URI。工具不会访问 Nanopublication 发布网络。对真实未知案例不承诺满分、固定提取数量或既定质量增益。

## 设计来源

采用公开 Nanopublication 四图模型，并参考通用 Skill 的按需加载与原文定位思想；具体说明见 `DESIGN.md`。参考资料不是运行依赖。代码与本项目虚构样例按 MIT 开源；输入论文及其引文不因使用本项目而改变原有权利。

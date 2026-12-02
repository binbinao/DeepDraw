# DeepDraw

DFM-Copilot Squad 的领域语言：从源图纸到 DFM 审核与工艺计划。术语用英文 canonical term，定义用中文；本文件只放术语，不放实现细节。

## Language

**Drawing**:
客户提供的源图纸文件（PDF 或 DXF），系统唯一的外部输入。
_Avoid_: 图纸文件, drawing file, source file

**Parsed intermediate**:
解析器从 Drawing 得到的文本、页面图像与 CAD 实体表示，不是 Drawing 本身。
_Avoid_: parsed drawing, extracted text, intermediate drawing

**Drawing spec**:
从标题栏与订单提取的零件规格：材料、板厚、批量、表面处理、原始要求。
_Avoid_: order, requirements, spec blob

**Drawing error**:
Drawing Auditor 发现的一类会阻塞制造的问题：缺尺寸、视图不一致、公差冲突、不可制造特征、基准歧义、表面处理冲突。
_Avoid_: defect, issue, problem, bug

**Process plan**:
当前轮推荐的工艺步骤序列。
_Avoid_: process, routing, plan

**Process plan history**:
每轮 reflection 的 Process plan revision 列表，用于追踪计划如何演化。
_Avoid_: plan log, versions

**Reflection iteration**:
Chief Verifier 对四个上游 Agent 输出的一次校验轮次；每次 +1，上限 3。
_Avoid_: loop, round, retry

**Verification note**:
一条校验结论（category、severity、description、recommendation），或一条 Agent 降级记录。
_Avoid_: warning, comment, finding

**BOM**:
从 Drawing 提取的物料清单：零件编号、名称、数量、单位。
_Avoid_: parts list, parts

**NG drawing**:
Ground truth 集中当年被判不合格的图纸；复放它用于衡量 AI 能否检出人工已知的错误。
_Avoid_: bad drawing, failed drawing, defect drawing

**Ground truth**:
当年人工审图记录，包含人工自身的漏检，因此不是绝对正确的标签。
_Avoid_: oracle, label, expected output

**DFM**:
Design for Manufacturing：在制造前审查设计是否可制造。
_Avoid_: manufacturability check

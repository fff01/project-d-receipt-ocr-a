# 项目 D｜AI 智能票据识别与记账系统

本仓库是课程《人工智能基础（A）》项目 D 的仓库，目前仅有 A 成员独立交付模块，负责：

- 用开源 RapidOCR 识别中英文票据；
- 将 PDF/JPG 转成 OCR 可处理的图片并做 EXIF 旋转、尺寸限制和轻量增强；
- 从 OCR 文本行中抽取商户、交易日期、最终金额、币种和粗粒度消费类别；
- 保留 OCR 坐标、文字置信度、字段证据和字段置信度；
- 为 20 张中英文票据提供人工标准答案审计、自动准确率和错误分析；
- 给出模糊、倾斜、低分辨率压力测试结果，便于报告撰写和后续系统整合。

该模块不训练 OCR 模型。RapidOCR 使用预训练的 PP-OCRv6-small 检测/识别
模型，完全离线推理，不需要 API Key。

## 1. 已实现结果

测试环境：Windows 11、Python 3.14.3、CPU、
RapidOCR 3.10.1、ONNX Runtime 1.32.0。

20 张票据的正式结果见 [evaluation/METRICS.md](evaluation/METRICS.md)：

| 指标 | 结果 |
|---|---:|
| OCR 成功 | 20/20 |
| 平均文本行置信度 | 0.9807 |
| 商户精确匹配 | 18/20 = 90.0% |
| 交易日期 | 20/20 = 100% |
| 最终金额 | 20/20 = 100% |
| 整单同时正确 | 18/20 = 90.0% |
| 商户相似度 ≥ 0.80 | 19/20 = 95.0% |
| 币种（选做） | 19/20 = 95.0% |
| 消费类别（选做） | 19/20 = 95.0% |

最终只有两个字段错误，均为商户名称：

- `003`：小字“悠唐店”被 OCR 识别为“悠店店”；
- `018`：装饰字体 `SPACE NEEDLE` 被识别成 `ipace Needle General Admission`。

详细原因、已经处理的金额/日期陷阱，以及 6 个模糊/倾斜/低分辨率压力
测试见 [evaluation/ERROR_ANALYSIS.md](evaluation/ERROR_ANALYSIS.md)。

原始人工表存在 6 张票据共 8 个字段的错填、漏填或拼写错误。原 Excel
没有被覆盖，修订过程全部记录在
[evaluation/LABEL_AUDIT.md](evaluation/LABEL_AUDIT.md) 和
`config/label_audit.csv`。

## 2. 处理流程

```text
PDF / JPG / PNG
    ↓
prepare_receipt_image：PDF 220 DPI 渲染、EXIF 旋转、最长边限制 2400
    ↓
RapidOCR（PP-OCRv6-small / ONNX Runtime）
    ↓
文字 + 坐标 + 每行置信度
    ↓
灰度增强候选（仅在质量评分更高时采用）
    ↓
字段规则抽取
    ↓
商户 / 日期 / 最终金额 / 币种 / 类别 + 证据 + 置信度
```

RapidOCR 只负责通用 OCR。商户、日期、金额的结构化规则属于本项目自行
实现；这正是项目 D 需要展示的业务逻辑。OCR 文本置信度和字段置信度
不是经过概率校准的“准确率”，正式记账前仍需允许用户修改。

## 3. 仓库结构

```text
receipt-ocr-project-d/
├── config/
│   ├── evaluation_sources.csv     # 20 张票据的唯一源文件映射
│   └── label_audit.csv            # 人工标签修订及票面依据
├── database/
│   ├── README.md
│   ├── my-receipts/               # 完整 1,252 个公开 PDF（CC0）
│   └── select/                    # A 初选的 88 个 PDF/JPG
├── evaluation/
│   ├── ground_truth.csv           # 审计后的正式标准答案
│   ├── images/001.png ... 020.png # 统一预处理后的票据图
│   ├── ocr/001.json ... 020.json  # RapidOCR 原始文字、坐标和置信度
│   ├── results/
│   │   ├── predictions.csv        # 字段预测、证据与置信度
│   │   ├── field_results.csv      # 每张票据的逐字段对错
│   │   ├── errors.csv             # 错误样本
│   │   └── metrics.json           # 正式准确率汇总
│   ├── results_original_annotation/ # 使用原始 Excel 的对比结果
│   └── robustness/                # 受控模糊/倾斜/低分辨率测试
├── scripts/
│   ├── build_ground_truth.py
│   ├── run_evaluation.py
│   ├── run_single.py
│   ├── evaluate_predictions.py
│   └── run_robustness_check.py
├── src/receipt_ocr/
│   ├── preprocess.py              # PDF/图片预处理
│   ├── ocr_engine.py              # RapidOCR 适配器
│   ├── field_extractor.py         # 金额/日期/商户/币种/类别规则
│   ├── normalize.py               # 日期、金额、商户和币种标准化
│   ├── pipeline.py                # 预处理、OCR、增强候选和字段抽取流程
│   └── evaluator.py               # 准确率与分语言统计
├── tests/                         # 标准化与字段规则单元测试
├── requirements.txt
└── pyproject.toml
```

## 4. 环境配置

### 4.1 创建虚拟环境

Windows PowerShell：

```powershell
Set-Location <仓库目录>
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
```

如果 PowerShell 阻止激活脚本，可以只对当前终端临时放开：

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

macOS / Linux：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
```

### 4.2 安装依赖

```powershell
python -m pip install -r requirements.txt
python -m pip install -e . --no-deps
```

版本已经在 `requirements.txt` 和 `pyproject.toml` 固定。RapidOCR 3.10.1
wheel 中包含本次实测使用的 PP-OCRv6-small、方向分类器和识别模型；安装完成
后不需要 API Key，也不需要运行时下载模型。

如果网络访问 PyPI 较慢，可以使用镜像：

```powershell
python -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
python -m pip install -e . --no-deps
```

### 4.3 验证安装

```powershell
python -m unittest discover -s tests -v
```

测试覆盖金额、日期、商户、币种的标准化，以及小计/税/小费/Total 混排时
的金额选择规则。

## 5. 调用说明

### 5.1 识别单张票据

输入可以是 PDF、JPG、PNG、BMP、TIFF 或 WebP：

```powershell
python scripts/run_single.py `
  "database/select/us/wholefood_20240528_003.pdf" `
  --output-dir outputs/single
```

输出目录包含：

- 预处理后的 PNG；
- 完整 OCR JSON；
- 控制台打印的结构化字段 JSON。

如果不需要灰度增强候选，可加 `--no-enhanced-fallback` 减少约一半 CPU
时间：

```powershell
python scripts/run_single.py receipt.jpg --no-enhanced-fallback
```

### 5.2 作为 Python 模块整合

安装 `pyproject.toml` 后可在 FastAPI Worker 中直接调用：

```python
from receipt_ocr import RapidOcrEngine, extract_fields, prepare_receipt_image

prepared = prepare_receipt_image("receipt.pdf", dpi=220, max_side=2400)
engine = RapidOcrEngine()
ocr = engine.recognize(prepared.image)
fields = extract_fields(ocr)

result = {
    "merchant": fields.merchant.value,
    "merchant_confidence": fields.merchant.confidence,
    "date": fields.transaction_date.value,
    "date_confidence": fields.transaction_date.confidence,
    "amount": fields.amount.value,
    "amount_confidence": fields.amount.confidence,
    "currency": fields.currency.value,
    "category": fields.category.value,
    "raw_text": ocr.full_text(),
    "ocr_segments": [segment.to_dict() for segment in ocr.segments],
}
```

建议其他组员在数据库保存：

- `merchant/date/amount/currency/category`：用于查询、统计；
- `amount_confidence/date_confidence/merchant_confidence`：用于低置信度提示；
- `amount_evidence/date_evidence/merchant_evidence`：用于说明为何得到该字段；
- OCR JSON 或原始文字：用于人工修改和错误追溯；
- OCR 引擎名和版本：用于复现实验。

字段置信度低于约 0.55 时，建议 GUI 标黄；商户名称无论如何都应允许人工
修改，因为开放式商户字符串最容易出现 OCR 错字或后缀差异。

### 5.3 重新生成标准答案

```powershell
python scripts/build_ground_truth.py
```

该命令读取：

- `evaluation/source_annotation/票据人工标注表_已填写.xlsx`；
- `config/evaluation_sources.csv` 的唯一源文件映射；
- `config/label_audit.csv` 的审计修订。

输出 `evaluation/ground_truth.csv`。如需查看完全不应用审计修订的原始值：

```powershell
python scripts/build_ground_truth.py `
  --no-audit `
  --output evaluation/source_annotation/ground_truth_original.csv
```

### 5.4 复现 20 张完整评估

在普通 CPU 上，20 张票据的原图 + 增强两套候选约需 3–4 分钟：

```powershell
python scripts/run_evaluation.py
```

主要输出：

- `evaluation/images/001.png ... 020.png`
- `evaluation/ocr/001.json ... 020.json`
- `evaluation/results/predictions.csv`
- `evaluation/results/field_results.csv`
- `evaluation/results/errors.csv`
- `evaluation/results/metrics.json`

已经保存 OCR JSON 时，只修改字段规则后可秒级重新抽取和统计：

```powershell
python scripts/run_evaluation.py --reuse-ocr
```

也可以对已有预测文件单独重算指标：

```powershell
python scripts/evaluate_predictions.py
```

### 5.5 复现模糊/倾斜/低分辨率测试

```powershell
python scripts/run_robustness_check.py
```

该脚本只读取已生成的 `evaluation/images/001.png` 和 `016.png`，生成受控退化
图，不修改原始 20 张测试集。输出在 `evaluation/robustness/`。

## 6. 字段规则和准确率口径

### 商户

- 优先票据顶部短行、含“店/公司/餐厅/Hotel/Market/Factory”等线索的行；
- 过滤 `Receipt/Total/MasterCard/销售方信息/物流状态/订单状态` 等非商户行；
- 合并被 OCR 拆开的英文店名或“英文品牌 + 中文分店”；
- 比较前去空格、标点、大小写，并做有限繁简归一化。

### 日期

- 支持 `YYYY-MM-DD`、`YYYY/MM/DD`、中文年月日、英文月名及两位年份；
- 处理 `201914:35:42` 等日期时间粘连、`2018 1019` 等分隔符丢失；
- 优先开票/交易/支付/下单日期，排除 Arrival、Departure、有效期、发货时间；
- 歧义 `10/11/2018` 结合币种和 AM/PM 等票据语境决定月日顺序。

### 最终金额

- 优先“价税合计/小写/Total/Grand Total/合计/总计/实付”；
- 对小计、税、小费、折扣、现金、找零、余额和授权金额降权；
- 对“支出”语境中的负数金额取绝对值；
- 只有金额的行只绑定上一行标签，避免把下一行 Total 误归给 Tip/Tax；
- 金额比较允许 `128.5` 与 `128.50` 等价，数值误差不超过 0.01。

### 整单正确

仅当商户、日期、最终金额三个必做字段全部正确时，`whole_correct=true`。
币种和类别是选做功能，不参与整单核心判定。

## 7. 数据集说明

来源：Kaggle `jenswalter/receipts`，许可证 CC0；原数据按年份和国家目录
保存，共 1,252 个 PDF。`database/select/` 是 A 从完整语料初选的 88 个
中英文候选文件；最终评估集中每个编号对应
`config/evaluation_sources.csv` 中唯一的一条相对路径，避免多个国家的同名
PDF 混淆。

仓库不包含私人票据，不包含同名的 176 MiB ZIP 单文件，因为超过 GitHub
普通仓库单文件限制；完整解压内容 `database/my-receipts/` 已保留。

## 8. 已知限制与后续整合建议

1. 20 张原票大多是清晰扫描件；真实模糊、强阴影、大角度透视样本不足，
   当前结果不能外推到所有手机拍摄场景。
2. 商户名称错误全部来自单字识别或装饰字体；GUI 必须允许人工修改。
3. 类别和币种属于选做字段，当前规则版本不是分类模型。
4. 新票据版式明显不同（例如多页账单、复杂表格）时，应先在开发验证集
   补充规则，不能修改测试集标准答案来迁就预测。
5. 后续若改用 PaddleOCR 或其他引擎，只需替换
   `src/receipt_ocr/ocr_engine.py` 的适配器，保留 `OcrResult` 输出结构，
   字段抽取和统计脚本无需改动。

AI 辅助使用及人工验收范围记录在 [docs/AI_USE_LOG.md](docs/AI_USE_LOG.md)。

---

## 9. 后端与界面（成员 B / C 贡献）

本仓库同时包含 B 的后端与 C 的界面初版；A 的识别模块 `src/receipt_ocr` 与评估产物保持原样，
未做任何修改。接口清单见 [docs/API.md](docs/API.md)，测试与联调记录见
[docs/测试记录.md](docs/测试记录.md)。

```
api.py / worker.py / backend/     后端：接口、任务队列、SQLite、多用户隔离
ui.py / ui_api.py                 界面：Streamlit，只通过 HTTP 调后端
ocr_extract.py                    A 的模块适配层（自动把 src/ 加入导入路径）
tests/ scripts/ docs/             自动化测试、初始化与演示脚本、文档
```

快速启动（依赖已合并进 requirements.txt，一条命令装完）：

```powershell
python -m pip install -r requirements.txt
python scripts/init_db.py                 # 建表 + 三个测试用户
uvicorn api:app --port 8000               # 终端 1：后端 http://127.0.0.1:8000/docs
python worker.py                          # 终端 2：识别 Worker（调用 A 的 OCR）
streamlit run ui.py                       # 终端 3：界面 http://127.0.0.1:8501
python -m pytest -q                       # 后端、界面与 A 的规则测试
```

数据默认落在 `data/`（SQLite 与上传图片），已被 `.gitignore` 排除，首次运行自动生成。

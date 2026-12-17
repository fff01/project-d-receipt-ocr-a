# database 目录说明

本目录只包含项目 D 使用的公开票据数据，不包含其他桌面文件或私人资料。

- `my-receipts/`：完整公开票据语料，共 1,252 个 PDF，来源为 Kaggle
  `jenswalter/receipts`，许可证为 CC0。
- `select/`：A 成员从完整语料中初选的 88 个中英文票据 PDF/图片。
- `../config/evaluation_sources.csv`：最终进入 20 张评估集的唯一文件映射。

原始归档 `my-receipts.zip` 约 176 MiB，超过 GitHub 普通仓库单文件 100 MB
限制，因此不上传到 Git；`my-receipts/` 中包含从该归档完整解压出的 PDF，
不影响复现和评估。

数据集页面：

- <https://www.kaggle.com/datasets/jenswalter/receipts>
- <https://github.com/JensWalter/my-receipts>


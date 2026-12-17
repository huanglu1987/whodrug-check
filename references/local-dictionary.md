# 本地词典与命令

## 用哪一版文件

从 UMC Download Area 取得研究实际采用的发行版和语言。2026 年 9 月 1 日版的中文和英文完整 ZIP 各自包含 B3 和 C3。脚本读取选定语言的 ZIP，使用 `Version.csv` 核发行日及格式，通过 ATC 文本核语言。C3 归档表从同版附加包读取。也可使用已经解压的标准 CSV 目录，在子命令前传入 `--b3 "$b3_dir"` 和可选的 `--c3 "$c3_dir"`。

ZIP 的内层压缩包只在查询期间暂存。常规审核使用 B3，需要产品级证据才加 `--with-c3`。指定其他发行版时先运行 `verify`，再抽查多成分、多 ATC 和产品 RID。词典的原始来源由使用者确认。

官方来源

- [UMC Download Area](https://downloadarea.who-umc.org/)
- [UMC CSV、B3、C3 和版本文件规格](https://who-umc.org/whodrug/documentation/file-descriptions/whodrug-global-csv-file-descriptions/)
- [WHODrug 用户指南第 6、9、10 节](https://who-umc.org/media/ebtbw4jm/whodrug-user-guide-september-2026.pdf)
- [UMC 编码最佳实践第 4.4.2 节](https://who-umc.org/media/q1kdtecs/whodrug-best-practices-vers-7-0.pdf#page=21)

## 脚本读取范围

| 格式 | 文件 | 审核用途 |
| --- | --- | --- |
| B3 | `Version.csv` | 记录发行日和原始版本名称 |
| B3 | `DD.csv` | 由 6、2、3 字符字段组成 Drug Code，关联词典药名 |
| B3 | `ING.csv`、`BNA.csv` | 按前 8 字符和 CAS 关联成分名称，保留成分候选 |
| B3 | `DDA.csv`、`INA.csv` | 按前 8 字符查询 ATC 挂接，并核 ATC 名称、层级和分配来源 |
| C3 | `Version.csv`、`MP.csv`、`ThG.csv`、`ATC.csv` | 通过 RID 查具体用药产品与产品级分类 |
| C3 | `PF.csv`、`STR.csv`、`CCode.csv`、`ORG.csv` | 提供剂型、规格、上市国家和持有人 |
| C3 | `Archived Record.csv`，如有 | 标出已归档 RID，缺文件时显示归档状态未核查 |

B3 基础 ATC 使用标准 `DDA.csv`。如需比较 DDA Exclusive 或历史增删改，应按该发行版附加文件规格另行核对。B3 的成分比对使用该组 CAS 所关联的名称，比较时忽略成分顺序和文本宽窄差异。盐型、复方组分、通用名与商品名应以源资料核定。

## 输入与输出

- 必需列为 `row_ref`、`verbatim`、`drug_code`、`coded_name`、`ingredients`、`atc_code`。列值可按实际记录留空，`row_ref` 应非空且唯一。`row_ref` 填原工作表与实际物理行号。多个成分用 `;` 或 `；` 分隔。额外列原样带入报告。
- 可选列为 `atc_name`、`route`、`indication`、`dose_form`、`strength`、`rid`、`dictionary`。`atc_code` 填需要核对的单个所选 ATC。药码保留 11 字符字母数字和前导零，接受按 `6 2 3` 分组的显示形式。若输入 `dictionary`，使用研究原始版本名或 `YYYY-MM-DD`。
- `verify` 核验已指定的版本、语言与列结构，并输出记录数。`lookup` 输出 JSON，精确药名查询可有多条结果。`check` 统计输入行并新建 UTF-8 CSV，含发行日、语言、B3 证据、差异标记和可用的 C3 证据。用 Excel 打开 CSV 时，请按文本方式导入药码、RID 和原始文字列。
- 输出中的多个 ATC 或多条 RID 是待结合原始信息判定的证据。缺失的用药信息、未知归档状态以及上位类与实际药码挂接的差别需如实记录。

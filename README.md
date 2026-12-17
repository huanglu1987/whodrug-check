# whodrug-check

用于 Codex 审核临床试验既往与合并用药的 WHODrug 编码。可按官方词典批量核对药码、标准名称、成分和 ATC，按需查询 C3 的剂型、规格、上市地区、持有人和产品级 ATC。程序输出证据和待核标记，审核人员结合原始用药信息判断。

## 部门公用 Mac 一键安装

把两份 2026 年 9 月 1 日版官方 ZIP 原样放在公用 Mac 的桌面。用平时运行 Codex 的 macOS 账户登录，再把下面这句话发给**运行在该电脑上的智能体**。

```text
请在这台公用 Mac 上安装并验证这个 Skill。
https://github.com/huanglu1987/whodrug-check
```

智能体按 [安装说明](AGENTS.md) 从仓库执行 `python3 -B install.py`。它会找到桌面上的两份 ZIP，核对版本与语言，安装技能并记录词典路径。使用时直接读取桌面文件。安装后在 Codex 调用 `$whodrug-check`。

需要 Git、Python 3.10 或更新版，以及组织许可覆盖的词典来源。词典 ZIP 由机构订阅授权提供。本仓库提供技能实现、输入模板和合成测试。关于订阅和文件交付，见 [UMC 下载区说明](https://who-umc.org/whodrug/whodrug-global/applications-and-services/download-area/)。

| 语言 | 桌面上的文件名 |
| --- | --- |
| 中文 | `WHODrug Global Chinese 2026 Sep 1.zip` |
| 英文 | `WHODrug Global 2026 Sep 1.zip` |

两包都含 B3 和 C3。共用同一个 macOS 账户时安装一次即可。也可以在公用 Mac 上直接运行以下命令。

```bash
git clone https://github.com/huanglu1987/whodrug-check.git
cd whodrug-check
python3 -B install.py
```

## 使用其他词典目录

如两包在本机下载目录、机构共享目录或 Google Drive 桌面目录，可以显式指定 `--source-dir`。例如 `python3 -B install.py --source-dir "$HOME/Downloads" --mode stream`。显式指定目录且省略 `--mode` 时，词典副本默认存于 `~/.local/share/whodrug-check/2026-09-01/`。可用 `--skills-dir` 或 `--data-dir` 指定安装与存放路径。

## 从 Google Drive 直接读取

将官方 ZIP 放到机构许可允许存储词典的私有 Google Drive 文件夹或受限共享云端硬盘。使用已登录的 Google Drive for desktop，选择流式访问，再把 Finder 或文件资源管理器中显示的实际目录传给安装器。

```bash
python3 install.py --source-dir "$drive_dictionary_folder" --mode stream
```

此模式保存词典路径。审核时从该路径打开所选语言的 ZIP，Drive for desktop 会按需获取文件并可能留有客户端缓存。技能使用临时文件读取所需的内层 ZIP，查询结束后自动释放。运行时需能访问该路径。桌面同步和流式方式见 [Google Drive 官方说明](https://support.google.com/drive/answer/13401938)。

现有使用者也可以直接指定 ZIP，路径可以是本机文件或流式目录中的文件。

```bash
python3 scripts/whodrug.py --package "$dictionary_zip" --release 2026-09-01 verify
```

## 使用

在 Codex 中调用 `$whodrug-check`，指定待审文件和研究词典版本。例如可以说“用 2026-09-01 中文版 WHODrug 核对这份既往与合并用药表，保留行号，列出药码、成分和 ATC 差异”。

也可以运行命令行。以下路径以默认 Codex 安装目录为例，每个研究应使用其实际锁定的版本。

```bash
skill_dir="${CODEX_HOME:-$HOME/.codex}/skills/whodrug-check"
python3 "$skill_dir/scripts/whodrug.py" --release 2026-09-01 verify
python3 "$skill_dir/scripts/whodrug.py" --release 2026-09-01 lookup --name "在这里填词典药名"
python3 "$skill_dir/scripts/whodrug.py" --release 2026-09-01 check 待核查.csv --out 核查结果.csv
```

默认查中文 B3。切换英文时在子命令前加 `--language en`，需要产品级信息时加 `--with-c3`。输入字段见 [CSV 模板](assets/check-input.csv)，词典文件与证据含义见 [词典与命令](references/local-dictionary.md)。

## 测试

```bash
python3 -m unittest discover -s tests
```

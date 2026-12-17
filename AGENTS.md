# 通过智能体安装 whodrug-check

用户要求安装此仓库时，按以下步骤执行并验证。此流程适用于部门公用 Mac。每个使用 Codex 的 macOS 账户都有自己的技能安装目录。

1. 确认当前终端对应用户要安装的 Mac 和 macOS 账户。使用本机已有的 Python 3.10 或更新版本。在拉取的仓库根目录执行 `python3 -B install.py`。
2. 安装程序会在该用户的 `~/Desktop` 查找同版的官方中文和英文 ZIP，验证发行日与语言，安装到 `$CODEX_HOME/skills/whodrug-check`，默认是 `~/.codex/skills/whodrug-check`。自动安装默认直接引用桌面 ZIP。已有可用安装时，程序会验证并保留现有配置。
3. 根据安装输出设置 `skill_dir` 和 `release`，用同一个 Python 运行以下核验命令。两个命令均成功后，告诉用户安装位置、实际词典来源和调用方式 `$whodrug-check`。

   ```bash
   python3 -B "$skill_dir/scripts/whodrug.py" --release "$release" verify
   python3 -B "$skill_dir/scripts/whodrug.py" --release "$release" --language en verify
   ```

4. 如果安装程序报告桌面缺少 ZIP，请列出缺失文件。若用户给出另一处已授权的本机或挂载目录，使用 `python3 -B install.py --source-dir "<目录>" --mode stream`。保留用户提供的原始 ZIP 和任何现有配置。官方词典由机构订阅授权提供，仓库只分发技能代码。

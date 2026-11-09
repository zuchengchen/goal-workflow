# 安装、更新与迁移

本文是 `goal-workflow` 唯一的详细安装说明。README 只提供快速入口；安装路径、版本固定、迁移和排错以本文为准。

## 安装标识

| 项目 | 值 |
| --- | --- |
| 仓库 | `https://github.com/zuchengchen/goal-workflow` |
| 安装/更新 URL | `https://github.com/zuchengchen/goal-workflow` |
| moving ref | `master` |
| 仓库内精确 path | `skills/goal-workflow` |
| skill 名称 | `goal-workflow` |
| 更新器默认目标 | `${CODEX_HOME:-$HOME/.codex}/skills/goal-workflow` |

在 Windows 上，上表中的默认目标等价于
`%USERPROFILE%\.codex\skills\goal-workflow`；也可以通过 PowerShell 的
`$env:CODEX_HOME` 覆盖。Linux/macOS 使用 `$HOME/.codex` 规则。

仓库根 URL 是本项目约定的安装/更新请求入口。仓库内部的实际维护源仍是
`skills/goal-workflow/`；不要再把 nested path URL 交给任何安装器，也不要修改 Codex
自带的 `skill-installer`。本项目提供 `scripts/update-installed-skill.py`，负责下载或
复用 source checkout、校验 canonical bundle、替换唯一用户级目标并按需清理重复副本。
本仓库的 moving ref 是 `master`。

为保证可复现，正式环境和团队配置可以把仓库根 URL 替换为已发布 tag 或完整 commit SHA：

```text
https://github.com/zuchengchen/goal-workflow/tree/v0.2.0
https://github.com/zuchengchen/goal-workflow/tree/<full-commit-sha>
```

只有确实希望自动跟随最新提交时才使用 `master`。版本 tag 必须已经发布；发布前请固定到实际存在的完整 commit SHA。

## 前置条件

需要支持 Agent Skills 的 Codex。skill 本身是自包含的，不依赖 `$define-goal`、`$brainstorming` 或任何 npm、pip、Go、Rust 包。

项目更新器使用 Python 3.10 或更高版本，且不依赖 Bash；因此 Linux、macOS 和 Windows
原生环境都可以执行更新器。Git 只用于从仓库取得 source checkout；如果已经有 checkout，
可以直接使用 `--source-dir`。

如果 `/goal` 不可用，启用 Goal mode 后重启 Codex：

```bash
codex features enable goals
```

只有手动 clone、检出固定版本或从 Git 更新源仓库时才需要 Git：

```bash
git --version
```

## 方法一：使用项目更新器（推荐）

安装和更新都使用同一个仓库根 URL。这两行是给 Codex 的请求写法；实际执行时由本
项目更新器完成，不需要改动 Codex 的系统安装器：

```text
安装 skill https://github.com/zuchengchen/goal-workflow
更新 skill https://github.com/zuchengchen/goal-workflow
```

在 shell 中，先 clone 一份 source checkout，再调用项目更新器。更新器默认只删除能
确认身份的其他可见副本，从而保证 Codex 最终只看到用户级目标这一份；如果需要保守
模式，可显式传入 `--keep-duplicates`：

```bash
tmp_dir="$(mktemp -d)"
trap 'rm -rf -- "$tmp_dir"' EXIT
git clone --depth 1 https://github.com/zuchengchen/goal-workflow "$tmp_dir/goal-workflow"
python3 "$tmp_dir/goal-workflow/scripts/update-installed-skill.py" \
  --source-dir "$tmp_dir/goal-workflow"
```

Windows PowerShell 使用等价流程。`python` 也可以替换为 `py -3`：

```powershell
$source_dir = Join-Path $env:TEMP ("goal-workflow-" + [guid]::NewGuid())
git clone --depth 1 https://github.com/zuchengchen/goal-workflow $source_dir
try {
    python (Join-Path $source_dir "scripts/update-installed-skill.py") `
        --source-dir $source_dir
} finally {
    Remove-Item -Recurse -Force $source_dir
}
```

若要固定版本，将 clone 后的 checkout 切换到已存在的 tag 或完整 commit SHA；不要改成
nested `skills/goal-workflow` URL：

```text
https://github.com/zuchengchen/goal-workflow/tree/v0.2.0
```

更新器从 URL 或 source checkout 得到：

- 仓库：`zuchengchen/goal-workflow`
- ref：版本 tag、完整 commit SHA 或 moving ref `master`
- 发布入口：仓库内 `skills/goal-workflow/` 的 canonical bundle
- 目标：`${CODEX_HOME:-$HOME/.codex}/skills/goal-workflow`

安装命令只创建目标目录；更新命令验证目标身份后直接替换同一个目录，不保留备份。
不要同时把相同 skill 安装到 `$HOME/.agents/skills/goal-workflow` 或项目级
`.agents/skills/goal-workflow`；更新器默认会清理这类已确认的重复来源。若要保留它们，
使用 `--keep-duplicates`，但这会放弃“只保留一份”的保证。

仓库根 URL 是唯一公开安装入口；固定版本也只改变根 URL 的 ref，不改变 path。更新器
不修改 Codex 的系统 skill-installer。

对生产或团队部署，建议使用完整 commit SHA，并要求更新器拒绝 moving ref：

```bash
python3 /path/to/goal-workflow-source/scripts/update-installed-skill.py \
  --url https://github.com/zuchengchen/goal-workflow \
  --ref <full-commit-sha> --require-immutable-ref
```

更新器不会执行下载仓库中的 Python 脚本；它只读取并检查 canonical bundle 的结构、
frontmatter 和 agent metadata。下载采用分块读取和有限重试；压缩包与解压后总内容均不
超过 64 MiB，压缩包最多包含 4096 个条目。元数据支持单行字符串；含 YAML 特殊语法
或类似布尔值、数字的字符串须加引号。更新过程使用跨平台锁；异常中断后的
staging/replacement 残留会在锁内恢复或清理，无法确认身份的残留会停止并要求人工检查。

Shell 安装、卸载与 Python 更新器共用同一事务锁。锁的检查和回收由操作系统文件锁
保护；安装父目录中的隐藏文件 `.goal-workflow.update.guard` 会保留以维持锁文件身份，
它不是 skill 副本或备份，进程退出时系统自动释放其文件锁。不要在安装或卸载进行中
删除这个文件。

锁持有进程已退出时，下一次更新或卸载会立即回收锁；尚未写完的锁信息有 5 秒初始化
宽限期，仍在运行或无法确认已退出的进程不会仅因锁存在时间长而被驱逐。Windows 使用
只读的进程句柄状态检查。重复副本清理会保留指向目标目录本身的父目录别名，仅移除
独立的副本或链接。如果新版本已经安装成功、但旧目录清理失败，脚本返回非零并报告
残留路径，同时保留完整的新版本；不要将已经部分删除的旧目录用于回滚。

安装完成后启动新的 Codex 会话。已打开的会话可能仍保留旧的 skill 上下文。

## 方法二：保留 source clone 后重复更新

下面的命令从仓库根 clone，再用项目更新器从维护源 `skills/goal-workflow/` 发布到唯一
用户级目标。更新时复用同一个目标，不保留备份。

```bash
install_root="${CODEX_HOME:-$HOME/.codex}/skills"
dest="$install_root/goal-workflow"
tmp_dir="$(mktemp -d)"
source_dir="$tmp_dir/goal-workflow"

cleanup() {
  rm -rf -- "$tmp_dir"
}
trap cleanup EXIT

git clone https://github.com/zuchengchen/goal-workflow.git "$source_dir"
git -C "$source_dir" checkout --detach master
python3 "$source_dir/scripts/update-installed-skill.py" \
  --source-dir "$source_dir" --dest "$dest"
```

若要固定版本，把 `git checkout --detach master` 替换为已存在的 tag 或完整 commit SHA。若要保留一个正常 clone 作为后续更新源，请使用固定路径代替临时目录并省略清理命令。安装目录本身只包含 canonical skill 文件，不应包含仓库根 README、历史 goal 或 `.git`。

## 方法三：复制到项目仓库

项目级安装会引入第二个 skill 来源，不属于本项目的推荐路径。若确实需要项目级安装，必须先卸载用户级副本，并始终只保留一个目标。先 clone 并检出所需版本：

```bash
git clone https://github.com/zuchengchen/goal-workflow.git /path/to/goal-workflow-source
git -C /path/to/goal-workflow-source checkout --detach v0.2.0
```

然后用跨平台项目更新器把 canonical skill 复制到目标项目。脚本会验证 source 和目标路径，
并在更新时直接替换，不保留备份：

```bash
target_project="/path/to/target-project"
dest="$target_project/.agents/skills/goal-workflow"

python3 /path/to/goal-workflow-source/scripts/update-installed-skill.py \
  --source-dir /path/to/goal-workflow-source --dest "$dest"
```

Linux/macOS 也可以使用仓库内的 `install-local.sh` POSIX 辅助脚本；Windows 原生环境请
使用上面的 Python 更新器。

不要把整个 `goal-workflow` 仓库作为长期 `.agents/skills/goal-workflow` 安装，也不要与用户级目标并存。仓库根兼容镜像用于保留根 URL 的兼容入口；本地安装脚本仍只发布 `skills/goal-workflow/` 的运行文件。

## 从本地仓库直接复制

如果当前工作目录就是本仓库根，Linux/macOS 可使用 POSIX 辅助脚本安装到用户目录：

```bash
scripts/install-local.sh
```

复制到另一个项目：

```bash
scripts/install-local.sh --dest "/path/to/target-project/.agents/skills/goal-workflow"
```

脚本只接受名为 `goal-workflow` 且直接位于非根 `skills` 目录中的目标，避免写入错误位置。目标已存在时使用 `--replace` 直接更新，不创建持久备份。

Windows 原生环境从当前仓库安装或更新时，使用：

```powershell
python scripts/update-installed-skill.py --source-dir .
```

## 验证安装

用户级安装：

```bash
dest="${CODEX_HOME:-$HOME/.codex}/skills/goal-workflow"
test -f "$dest/SKILL.md"
test -f "$dest/agents/openai.yaml"
```

项目级安装（从目标项目根执行）：

```bash
test -f .agents/skills/goal-workflow/SKILL.md
test -f .agents/skills/goal-workflow/agents/openai.yaml
```

随后启动一个新的 Codex 会话，输入 `$` 确认列表中存在 `goal-workflow`，或直接运行：

```text
$goal-workflow 把这个任务整理成可执行 Goal
```

再用 `/goal` 检查 Goal mode。仓库中的 `tests/` 和 CI 会验证 canonical skill 的结构、行为不变量和场景契约 schema；模型级前向测试仍需由人工或 agent harness 执行。开发测试不需要复制到安装目录。

## 同名冲突

项目更新器只管理 `${CODEX_HOME:-$HOME/.codex}/skills/goal-workflow` 这一份用户级副本。
更新时验证目标身份并直接替换，不创建或保留备份目录；默认清理其他可见的、已确认的
同名副本。使用 `--keep-duplicates` 可关闭自动清理。

先确认现有目录来源：

```bash
dest="${CODEX_HOME:-$HOME/.codex}/skills/goal-workflow"
find "$dest" -maxdepth 2 -type f -print
git -C "$dest" remote -v 2>/dev/null || true
```

发现旧副本时不要重命名成备份；确认它是本 skill 后直接删除，再执行唯一的安装命令：

```bash
dest="${CODEX_HOME:-$HOME/.codex}/skills/goal-workflow"
rm -rf -- "$dest"
```

然后重新运行项目更新器并验证。完成后只保留
`${CODEX_HOME:-$HOME/.codex}/skills/goal-workflow`。

项目级 `.agents/skills/goal-workflow` 和 `$HOME/.agents/skills/goal-workflow` 都是重复来源。不要与用户级副本并存；若存在，确认用途后删除其中的 skill 副本。

## 更新

### 项目更新器或复制安装

保留 source checkout 时，使用项目更新器直接替换。脚本会验证 source 和现有 skill
身份、先校验 staging，再替换唯一目标目录，不保留旧目录备份：

```bash
dest="${CODEX_HOME:-$HOME/.codex}/skills/goal-workflow"
python3 /path/to/goal-workflow-source/scripts/update-installed-skill.py \
  --source-dir /path/to/goal-workflow-source --dest "$dest"
```

脚本不会创建或打印备份路径。验证通过后重启 Codex，使会话只加载更新后的唯一副本。

如果只有 Git 而没有 source checkout，重新 clone 后执行“方法一”的更新命令。无需
修改 Codex 的系统安装器，也不要先创建备份目录。

项目级安装同理，只需把 `dest` 改为：

```bash
dest="/path/to/target-project/.agents/skills/goal-workflow"
```

### 更新 source clone

如果保留了独立的 source clone：

```bash
git -C /path/to/goal-workflow-source fetch --tags origin
git -C /path/to/goal-workflow-source checkout --detach v0.2.0
```

然后按复制步骤更新安装目录。跟随 moving ref 时可以改为：

```bash
git -C /path/to/goal-workflow-source checkout master
git -C /path/to/goal-workflow-source pull --ff-only origin master
```

## 从 0.1.x 仓库根安装迁移

0.1.x 允许把整个仓库根直接安装成 skill。现在仓库根 URL 仍是唯一公开安装入口，内部维护源位于 `skills/goal-workflow/`。迁移时只保留一个用户级安装目录，不保留旧目录备份。

常见旧目录包括：

```text
${CODEX_HOME:-$HOME/.codex}/skills/goal-workflow
$HOME/.agents/skills/goal-workflow
<project>/.agents/skills/goal-workflow
```

迁移用户级旧安装：

```bash
new_dest="${CODEX_HOME:-$HOME/.codex}/skills/goal-workflow"
legacy_dest="$HOME/.agents/skills/goal-workflow"

if [ -e "$legacy_dest" ] && [ "$legacy_dest" != "$new_dest" ]; then
  rm -rf -- "$legacy_dest"
fi
```

随后使用仓库根 URL 更新，并按“验证安装”检查。旧 Git clone 不作为 Codex skill 来源；项目级旧安装也应直接删除，确保最后只存在用户级目标目录。

### Goal 文件位置迁移

0.2.0 为避免污染仓库根目录，把新 goal 文件的默认位置改为项目根 `.codex/goals/`；无法确定项目根时使用当前工作目录下的 `.codex/goals/`。旧 goal 文件不会自动移动。

需要整理已有 goal 时，可在确认文件用途后手动移动：

```bash
mkdir -p .codex/goals
git mv path/to/existing-goal-file.md .codex/goals/
```

未被 Git 跟踪的文件使用 `mv`。是否纳入版本控制由项目决定：

- 个人工作用 goal：通常在 `.gitignore` 中加入 `.codex/goals/`。
- 团队共享 goal：不要忽略该目录，审阅后显式提交所需文件。
- `docs/history/` 保存本仓库的历史 goal 文档，不属于运行时安装内容。

## 卸载

有 source checkout 时，先 dry-run，再使用跨平台、经过路径和 skill 身份校验的卸载器：

```bash
python3 /path/to/goal-workflow-source/scripts/uninstall-installed-skill.py --dry-run
python3 /path/to/goal-workflow-source/scripts/uninstall-installed-skill.py
```

项目级安装传入明确目标：

```bash
dest="/path/to/target-project/.agents/skills/goal-workflow"
python3 /path/to/goal-workflow-source/scripts/uninstall-installed-skill.py --dest "$dest" --dry-run
python3 /path/to/goal-workflow-source/scripts/uninstall-installed-skill.py --dest "$dest"
```

Windows PowerShell 将 `python3` 替换为 `python` 或 `py -3`。Linux/macOS 仍可使用
`uninstall-local.sh` 这个 POSIX 辅助脚本。

若卸载在删除部分文件后失败，脚本会保留 `.goal-workflow.uninstall.*` 隔离残留并报告
确切路径。该目录可能不完整；排除权限等问题后清理报告的残留，不要将它移回正式安装
路径。需要重新安装时可直接运行项目更新器。

没有 source checkout 时，用户级手工回退为：

```bash
dest="${CODEX_HOME:-$HOME/.codex}/skills/goal-workflow"
if test -f "$dest/SKILL.md" && grep -q '^name: goal-workflow$' "$dest/SKILL.md"; then
  rm -rf -- "$dest"
else
  printf '无法确认 skill 身份，保留目录：%s\n' "$dest" >&2
  false
fi
```

旧的用户级兼容目录（仅在你确认其中是本 skill 后执行）：

```bash
dest="$HOME/.agents/skills/goal-workflow"
if test -f "$dest/SKILL.md" && grep -q '^name: goal-workflow$' "$dest/SKILL.md"; then
  rm -rf -- "$dest"
else
  printf '无法确认 skill 身份，保留目录：%s\n' "$dest" >&2
  false
fi
```

项目级安装（从目标项目根执行）：

```bash
dest=".agents/skills/goal-workflow"
if test -f "$dest/SKILL.md" && grep -q '^name: goal-workflow$' "$dest/SKILL.md"; then
  rm -rf -- "$dest"
else
  printf '无法确认 skill 身份，保留目录：%s\n' "$dest" >&2
  false
fi
```

卸载或更新后重启 Codex。本文不假定或宣称任何系统级 skills 目录；管理员部署应以所用 Codex 版本和组织配置的明确文档为准。

## 排错

### 更新器寻找 `main` 或找不到 `SKILL.md`

确认使用的是仓库根 URL，而不是 nested path URL：

```text
https://github.com/zuchengchen/goal-workflow
```

固定版本时只把仓库根 URL 的 ref 改成 tag 或完整 commit SHA。

### `$goal-workflow` 没有出现

确认安装目录顶层存在 `SKILL.md` 和 `agents/openai.yaml`，然后启动新 Codex 会话。项目级安装要求从目标项目或其子目录启动 Codex。

### `$goal-workflow` 出现，但 `/goal` 不可用

```bash
codex features enable goals
```

重启 Codex 后再检查。

### 更新后仍看到旧行为

检查是否同时存在 `${CODEX_HOME:-$HOME/.codex}/skills/goal-workflow`、`$HOME/.agents/skills/goal-workflow` 和项目级 `.agents/skills/goal-workflow`。只保留 `${CODEX_HOME:-$HOME/.codex}/skills/goal-workflow`，删除其他已确认的 `goal-workflow` 副本，然后重启新会话；不要重命名成备份。

### Goal 启动后显示 `Waiting for agents`

这是运行时等待 child agent 的状态，不是本 skill 的状态机状态。若 goal 的 `Subagent Options` 为 `enabled: true`，先检查当前 Goal 的 pending handles、它们是否属于当前批次，以及运行时是否达到并发上限；只有所有 child 返回后父 Goal 才能合并和验证。长时间不变通常还可能是子任务工具调用未返回、失败信号未送达，或恢复 Goal 后的 stale dispatcher/UI 状态。

若 `enabled: false` 却仍显示该状态，检查是否存在旧的 active Goal 或运行时残留 agent；没有当前 pending handle 时不要重复创建 Goal，改用当前工具实际支持的取消操作或 `/goal` lifecycle 命令，并报告运行时不一致。默认尽量使用可用并发容量，模型和 reasoning depth 继承父代理；只有用户明确覆盖时才传递运行时 schema 接受的覆盖值。

### 是否需要安装 `$define-goal`

不需要。0.2.0 起 `goal-workflow` 自包含目标质量标准和完整工作流，不读取或调用外部 `$define-goal`。

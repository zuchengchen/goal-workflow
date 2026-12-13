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

正式部署建议用完整 commit SHA 固定技能版本。仅在需要跟随最新提交时才使用
`master`。固定旧版本时保留当前的工具代码，见下文“固定技能版本”。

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

安装和更新都使用同一个仓库根 URL。下面两行可直接发给 Codex，实际执行时由本项目更新器完成。

```text
安装 skill https://github.com/zuchengchen/goal-workflow
更新 skill https://github.com/zuchengchen/goal-workflow
```

安装最新版本时在 Bash 中运行下面的命令。临时目录只用于取得当前工具和技能包。
更新器会直接替换已确认的目标安装，不保留备份。若目标是源码仓库或含有个人文件，
请先阅读迁移说明。仅首次安装时可加 `--no-replace`，遇到已有安装会停止。

```bash
(
  set -euo pipefail
  tmp_dir="$(mktemp -d)"
  trap 'rm -rf -- "$tmp_dir"' EXIT
  git clone --depth 1 https://github.com/zuchengchen/goal-workflow "$tmp_dir/goal-workflow"
  python3 "$tmp_dir/goal-workflow/scripts/update-installed-skill.py" \
    --source-dir "$tmp_dir/goal-workflow"
)
```

Windows PowerShell 使用等价流程。`python` 也可以替换为 `py -3`。

```powershell
$source_dir = Join-Path $env:TEMP ("goal-workflow-" + [guid]::NewGuid())
git clone --depth 1 https://github.com/zuchengchen/goal-workflow $source_dir
if ($LASTEXITCODE -ne 0) { throw "克隆失败" }
try {
    python (Join-Path $source_dir "scripts/update-installed-skill.py") `
        --source-dir $source_dir
    if ($LASTEXITCODE -ne 0) { throw "安装或更新失败" }
} finally {
    Remove-Item -Recurse -Force $source_dir
}
```

### 自动去重和中断恢复

更新器默认扫描用户目录、当前工作目录及其祖先的 `.agents/skills/goal-workflow`。
只有能锁定、身份明确、没有额外文件的独立副本才允许清理。源码、父目录别名、
含额外文件的副本及无法锁定、发生变化或无法确认的候选会保留并提示。
若独立的末级符号链接指向安装目标，只解除链接，保留目标目录。`--prune-duplicates` 显式请求
相同策略，`--keep-duplicates` 则保留全部副本。保留副本时请检查 Codex 实际加载的来源。

更新器只读取下载版本的技能包，检查文件结构、非空正文、frontmatter 和 agent metadata。
元数据使用单行字符串，键与值之间的冒号后要有空格。类似布尔值、数字或含 YAML
特殊语法的字符串须加引号。下载有分块读取和有限重试，压缩包与解压后的总内容均不
超过 64 MiB，压缩包最多包含 4096 个条目。更新中断时，只在锁内恢复或清理可确认归属
的残留。不要仅凭 `.goal-workflow.install.*` 名称判断某目录可以删除。

Shell 安装、卸载与 Python 更新器共用同一事务锁。锁的检查和回收由操作系统文件锁
保护；安装父目录中的隐藏文件 `.goal-workflow.update.guard` 会保留以维持锁文件身份，
它不是 skill 副本或备份，进程退出时系统自动释放其文件锁。不要在安装或卸载进行中
删除这个文件。

锁持有进程已退出时，下一次更新或卸载会立即回收锁；尚未写完的锁信息有 5 秒初始化
宽限期，仍在运行或无法确认已退出的进程不会仅因锁存在时间长而被驱逐。Windows 使用
只读的进程句柄状态检查。如果新版本已经安装成功、但旧目录清理失败，脚本返回非零并报告
残留路径，同时保留完整的新版本；不要将已经部分删除的旧目录用于回滚。

安装完成后启动新的 Codex 会话。已打开的会话可能仍保留旧的 skill 上下文。

## 方法二：保留独立的工具仓库

安装、更新、迁移和卸载均可使用同一份当前工具。将 `GOAL_WORKFLOW_TOOLS` 指向
可信、完整且独立于安装目录的本仓库 checkout。没有现成的工具时，可以在空路径上
运行以下命令。克隆失败时先解决错误，确认来源和代码后再执行工具。

```bash
export GOAL_WORKFLOW_TOOLS="$HOME/src/goal-workflow"
git clone --branch master https://github.com/zuchengchen/goal-workflow "$GOAL_WORKFLOW_TOOLS"
```

执行以下命令安装工具仓库当前检出的版本。

```bash
python3 "${GOAL_WORKFLOW_TOOLS:?请指定当前工具目录}/scripts/update-installed-skill.py" \
  --source-dir "$GOAL_WORKFLOW_TOOLS"
```

### 固定技能版本

在运行以下命令前将 `GOAL_WORKFLOW_SHA` 设置为已核实的 40 位完整提交哈希。
`--require-immutable-ref` 要求完整哈希，只适用于 URL 模式。旧版本可能没有更新器，
例如发布提交 `786108aca471075ab93e67d51269d744cf06fd85`。始终运行当前可信工具，
让旧提交只提供技能文件。不要把工具仓库切换到旧版本。

```bash
python3 "${GOAL_WORKFLOW_TOOLS:?请指定当前工具目录}/scripts/update-installed-skill.py" \
  --url https://github.com/zuchengchen/goal-workflow \
  --ref "${GOAL_WORKFLOW_SHA:?请指定完整提交哈希}" --require-immutable-ref
```

### 从本地历史安装

离线安装时，方法二的完整仓库中必须已有目标提交。方法一的浅克隆通常缺少旧版本。
下面的 Bash 命令在独立临时目录中检出技能文件。提交无效或缺失时停止，保留原安装。
此例使用小写的 40 位完整 SHA，并用 `--keep-duplicates` 保留其他副本，便于核对。

```bash
(
  set -euo pipefail
  : "${GOAL_WORKFLOW_TOOLS:?请指定当前工具目录}"
  : "${GOAL_WORKFLOW_SHA:?请指定完整提交哈希}"
  [[ "$GOAL_WORKFLOW_SHA" =~ ^[0-9a-f]{40}$ ]]
  tmp_dir="$(mktemp -d)"
  trap 'rm -rf -- "$tmp_dir"' EXIT
  git clone --no-checkout -- "$GOAL_WORKFLOW_TOOLS" "$tmp_dir/source"
  git -C "$tmp_dir/source" checkout --detach "$GOAL_WORKFLOW_SHA"
  test "$(git -C "$tmp_dir/source" rev-parse HEAD)" = "$GOAL_WORKFLOW_SHA"
  python3 "$GOAL_WORKFLOW_TOOLS/scripts/update-installed-skill.py" \
    --source-dir "$tmp_dir/source" --keep-duplicates
)
```

## 方法三：复制到项目仓库

若仅供一个项目使用，先检查已有的用户级安装，避免同时加载多个来源。将
`GOAL_WORKFLOW_PROJECT` 设为目标项目的绝对路径，再使用方法二的当前工具。

```bash
python3 "${GOAL_WORKFLOW_TOOLS:?请指定当前工具目录}/scripts/update-installed-skill.py" \
  --source-dir "$GOAL_WORKFLOW_TOOLS" \
  --dest "${GOAL_WORKFLOW_PROJECT:?请指定目标项目}/.agents/skills/goal-workflow"
```

若要安装固定版本，将相同的 `--dest` 参数加到“固定技能版本”的 URL 命令。
安装器只发布 `skills/goal-workflow/`，请勿把整个仓库克隆到安装目录。
`--dest` 不能传空字符串或使用指向其他目录的父目录别名。只有省略该参数才使用默认目标。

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

发现同名目录时先检查实际路径、Skill 身份和用户文件。保留来源不明、含 `.git`
或有个人改动的目录，由所有者将需要的内容迁出技能发现路径。不要仅凭目录名
或正文中的 `name` 示例决定删除。对确定不再使用的标准安装，按下文“卸载”处理。

## 更新

跟随最新提交时，可以重新执行方法一。若使用方法二保留的独立工具仓库，
在干净的 `master` 分支上执行 `git -C "$GOAL_WORKFLOW_TOOLS" pull --ff-only origin master`，
成功并检查变更后再运行安装命令。固定版本时重新运行“固定技能版本”的命令。
项目级安装要保留原先的 `--dest`，更新后检查实际加载路径并重启 Codex。

## 从 0.1.x 仓库根安装迁移

0.1.x 可能直接把整个仓库作为 Skill 安装。先检查下列位置是否为同一目录的别名，
检查旧目录中是否有源码、Git 历史、未提交改动或 Goal 文件。

```text
${CODEX_HOME:-$HOME/.codex}/skills/goal-workflow
$HOME/.agents/skills/goal-workflow
<project>/.agents/skills/goal-workflow
```

若标准目标已有安装，请先确认它的用途。旧仓库需由所有者完整迁出技能发现路径，
保留历史和个人文件。使用方法二取得的独立工具执行以下命令。它只向空缺的目标
安装，并保留其他可见副本。若旧路径和目标指向同一现有目录，命令会拒绝替换。

```bash
python3 "${GOAL_WORKFLOW_TOOLS:?请指定当前工具目录}/scripts/update-installed-skill.py" \
  --source-dir "$GOAL_WORKFLOW_TOOLS" --no-replace --keep-duplicates
```

验证新安装后，如果另有不再需要的独立标准副本，可使用下方的卸载器。
不要对指向新安装的别名执行卸载。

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

使用方法二的独立当前工具。若没有工具仓库，先按方法二获取并核对。
以下每组命令请分开运行。先执行第一条预览，核对输出的实际路径和文件归属。
只有预览成功、目标正确且不含用户文件时，才执行第二条。预览失败时保留现场。
卸载器会拒绝含 `.git` 或额外内容的非标准安装。遇到父目录别名时先核对实际目标。
不可把正文示例当作元数据，或绕过卸载器直接递归删除目录。

### 卸载用户级安装

```bash
python3 "${GOAL_WORKFLOW_TOOLS:?请指定当前工具目录}/scripts/uninstall-installed-skill.py" --dry-run
```

```bash
python3 "${GOAL_WORKFLOW_TOOLS:?请指定当前工具目录}/scripts/uninstall-installed-skill.py"
```

### 卸载旧用户级独立副本

```bash
python3 "${GOAL_WORKFLOW_TOOLS:?请指定当前工具目录}/scripts/uninstall-installed-skill.py" \
  --dest "${HOME:?请检查用户目录}/.agents/skills/goal-workflow" --dry-run
```

```bash
python3 "${GOAL_WORKFLOW_TOOLS:?请指定当前工具目录}/scripts/uninstall-installed-skill.py" \
  --dest "${HOME:?请检查用户目录}/.agents/skills/goal-workflow"
```

### 卸载项目级安装

```bash
python3 "${GOAL_WORKFLOW_TOOLS:?请指定当前工具目录}/scripts/uninstall-installed-skill.py" \
  --dest "${GOAL_WORKFLOW_PROJECT:?请指定目标项目}/.agents/skills/goal-workflow" --dry-run
```

```bash
python3 "${GOAL_WORKFLOW_TOOLS:?请指定当前工具目录}/scripts/uninstall-installed-skill.py" \
  --dest "${GOAL_WORKFLOW_PROJECT:?请指定目标项目}/.agents/skills/goal-workflow"
```

Windows PowerShell 可从独立工具仓库根目录运行 `python scripts/uninstall-installed-skill.py --dry-run`，
项目级安装加上明确的 `--dest` 路径，确认后去掉 `--dry-run`。Linux/macOS 也可用
`scripts/uninstall-local.sh`。若部分删除失败，检查报错中给出的
`.goal-workflow.uninstall.*` 隔离残留，切勿将残缺目录移回正式安装路径。
卸载或更新后重启 Codex。

## 排错

### 更新器寻找 `main` 或找不到 `SKILL.md`

确认使用的是仓库根 URL，而不是 nested path URL：

```text
https://github.com/zuchengchen/goal-workflow
```

固定版本时按“固定技能版本”向当前工具传入目标提交的完整 SHA。

### `$goal-workflow` 没有出现

确认安装目录顶层存在 `SKILL.md` 和 `agents/openai.yaml`，然后启动新 Codex 会话。项目级安装要求从目标项目或其子目录启动 Codex。

### `$goal-workflow` 出现，但 `/goal` 不可用

```bash
codex features enable goals
```

重启 Codex 后再检查。

### 更新后仍看到旧行为

检查是否同时存在用户、项目或祖先目录下的 Skill 副本。确认同名目录的实际来源，
按“同名冲突”和“卸载”处理，之后重启 Codex。

### Goal 启动后显示 `Waiting for agents`

先区分是在等待空闲容量，还是已有本次任务的句柄等候结果。若名额已满且没有派发任务，
应等候容量。已有任务时，核对句柄属于当前 Goal 和批次，收齐并检查结果后再合并。
若没有待处理任务且并非等待容量，报告运行时状态不一致。不要盲目轮询、重复创建 Goal
或擅自更改模型和推理强度。`enabled: false` 时禁止派发。

### 是否需要安装 `$define-goal`

不需要。0.2.0 起 `goal-workflow` 自包含目标质量标准和完整工作流，不读取或调用外部 `$define-goal`。

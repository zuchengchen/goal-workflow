# Goal Workflow

`goal-workflow` 是一个自包含的 Codex skill：它通过逐步访谈把粗略任务整理成可执行、可验证的 Goal mode prompt，展示完整内容和保存路径后，一次确认即可保存并启动，也可选择仅保存。默认启用尽可能多的 subagent，用满独立任务和运行时允许的并发容量；模型与推理强度默认继承父代理，无需逐项确认。

```text
$goal-workflow 重构这个项目的认证模块
```

它适合目标模糊、存在多种方案，或需要明确范围、风险、验证、发布与停止条件的任务。skill 自带目标质量检查和方案探索流程，不依赖外部 `$define-goal` 或 `$brainstorming` skill，也没有 npm、pip 等包管理器依赖。

## 安装和更新

安装时使用仓库根 URL。

```text
安装 skill https://github.com/zuchengchen/goal-workflow
```

更新同一个安装，不保留旧目录备份：

```text
更新 skill https://github.com/zuchengchen/goal-workflow
```

这两行是本项目约定的 Codex 请求。不要再使用 `/tree/.../skills/goal-workflow`
这种 nested URL，也不要修改 Codex 自带的
`skill-installer`。当前系统安装器对 GitHub 根 URL 的参数要求和已有目录更新策略
可能不同；本仓库用自己的 `scripts/update-installed-skill.py` 处理这两种请求。

下面的 Bash 示例安装最新版本，更新时直接替换目标目录，不保留备份。默认自动清理
可锁定且没有额外文件的独立副本。源码、父目录别名、无法锁定或确认的候选会
保留并提示。传入 `--keep-duplicates` 可禁用清理。旧安装含源码或个人文件时，
先按 [迁移说明](INSTALL.md#从-01x-仓库根安装迁移) 整理。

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

Windows 原生环境使用 PowerShell 和 Python 3.10+，不需要 Bash。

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

唯一推荐的用户级目标是 `${CODEX_HOME:-$HOME/.codex}/skills/goal-workflow`（Windows 对应
`%USERPROFILE%\.codex\skills\goal-workflow`）；更新完成后
查看保留副本的提示，确认来源，再重启 Codex。详细步骤见 [INSTALL.md](INSTALL.md)。

固定版本时保留当前可信更新器，通过 `--url`、`--ref` 和 `--require-immutable-ref`
指定目标的完整 commit SHA。旧版本可能没有更新器。更新器下载的版本仅提供技能内容，
下载和解压有大小限制，安装入口共用并发锁和中断恢复机制。

当前 source 版本为 `0.2.0`。手动 clone、项目级复制、验证、卸载、重复副本清理和迁移步骤统一见 [INSTALL.md](INSTALL.md)。

## 工作流摘要

- 根据任务复杂度选择适当的访谈深度，一次只问一个问题。
- 在需要时检查项目上下文、比较 2-3 个方案并确认方向。
- 覆盖目标、范围、约束、兼容性、安全、测试、发布、回滚和停止条件。
- 将每项自动验证视为需要校准的判定器，保留生产命令退出码、使用当前运行证据，并防止文本扫描的假阳性和假阴性。
- 在 investigating 阶段检查 subagent 能力与容量，默认保存 `enabled: true`、`parallelism: max_available`、`model: inherit` 和 `reasoning_effort: inherit`；实际调用省略模型和推理覆盖参数，并使用保留父代理设置的上下文模式。
- 尽量填满可用代理槽位，并在回收结果后补充新的独立任务；若并发上限包含父代理和其他已运行代理，先扣除它们的占用。例如总上限为 4、只有父代理占用时，最多同时使用 3 个子代理。没有足够独立任务时按实际任务数派发，不创建重复或空任务。
- 用户可明确关闭 subagent、降低并发上限，或指定运行时支持的模型与推理强度；默认值随完整草案一起审阅，不再单独询问。缺少覆盖参数不影响继承；无法派发、汇总或继承时说明限制，并默认在草案中记录串行回退。
- 父 Goal 负责共享文件、合并和最终验证；subagent 只处理有明确边界的独立批次，不能创建重复 Goal 或修改共享状态。
- 起草后一次确认“保存并启动”或“仅保存”；保存并读回校验成功后，按已选意图继续，不再重复询问启动。
- 保存失败或读回不一致时不启动。重试先核对已有文件，发现外部修改时保留原件。内容或路径改变后重新确认。选择“仅保存”时停在已保存状态，直到用户明确要求启动。
- 默认将 goal 文件保存到项目根的 `.codex/goals/`；无法确定项目根时使用当前工作目录下的 `.codex/goals/`。

是否提交 `.codex/goals/` 由项目决定：个人 goal 通常应加入 `.gitignore`，团队共享的 goal 可以显式纳入版本控制。

## `Waiting for agents` 的含义

这是运行时的等待提示。所有名额被占用而尚未派发任务时，父代理等待可用容量。
已经派发任务时，父代理核对本次 Goal 和批次的任务与句柄，收齐有效结果后再合并。
等待过久时，检查排队、工具调用、子任务失败和恢复会话后的过期状态。

若没有本次待处理的任务，也没有等待容量的依据，应报告运行时状态不一致。
`enabled: false` 时禁止派发。只使用运行时确实支持的状态和生命周期操作，
不要通过反复轮询、重复创建 Goal 或切换模型来消除等待。

## 要求

- 支持 Agent Skills 的 Codex。
- 可用的 Goal mode；如果 `/goal` 不可用，可运行 `codex features enable goals` 后重启 Codex。
- 项目更新器需要 Python 3.10+；仅在 clone、更新或检出固定版本时需要 Git。
- Linux/macOS 的 `.sh` 文件是辅助脚本；Windows 原生环境使用 Python 更新器，不需要 Bash。

## 仓库布局

```text
goal-workflow/
├── skills/goal-workflow/   # canonical 可安装 skill
├── SKILL.md + agents/      # 与 canonical 同步的旧安装兼容镜像
├── scripts/                # 安装、卸载、烟测和结构验证
├── tests/                  # 行为与结构测试
├── .github/workflows/      # CI 验证
├── docs/history/           # 历史 goal 文档
├── INSTALL.md              # 完整安装与迁移说明
├── CHANGELOG.md
├── VERSION
└── LICENSE
```

仓库内的可安装内容仍由 `skills/goal-workflow/` 维护，根目录 `SKILL.md` 和 `agents/`
是兼容镜像。项目更新器只从仓库根 URL 取得 source，再将 canonical bundle 发布为唯一的
`goal-workflow` 目录，不会同时注册根镜像和 nested canonical 目录。

发布历史见 [CHANGELOG.md](CHANGELOG.md)。

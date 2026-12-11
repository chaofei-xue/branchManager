# Dreo Branch Manager
[飞书文档-Dreo App 分支集成管理脚本使用指南](https://hesung2020.feishu.cn/wiki/I1aGwRYGkiCfLykx2Imcfi8mnth)

`Dreo Branch Manager` 是一套用于 Git 分支流转管理的脚本，包含 3 个核心文件：

- [dreo_branch_install.py](./dreo_branch_install.py)
- [dreo_branch_manager.py](./dreo_branch_manager.py)
- [dreo_branch_operate.py](./dreo_branch_operate.py)

适用场景：

- 创建开发分支：`feature_*` / `bugfix_*`
- 创建与更新集成分支：`dev_*` / `release_*`
- 合并 `master` 到当前分支
- 合并集成分支到 `master`
- 生成分支处理报告
- 交互式使用，或在 Jenkins / CI 中参数化调用

## 目录说明

- [dreo_branch_manager.py](./dreo_branch_manager.py)
  交互式主脚本，适合日常人工操作。
- [dreo_bm/](./dreo_bm/)
  业务代码包（UI、Git 操作、各菜单流程、报告数据等），由安装器一并安装。
- [dreo_branch_operate.py](./dreo_branch_operate.py)
  参数化入口，适合 Jenkins、CI 或脚本集成。
- [dreo_branch_install.py](./dreo_branch_install.py)
  安装器，负责安装、更新、卸载脚本。

## 安装

在脚本目录执行：

```bash
python3 ./dreo_branch_install.py
```

安装器会提示你选择：

1. 安装：把脚本安装到用户目录
2. 更新：更新已安装脚本
3. 卸载：移除已安装脚本与 PATH 配置

安装后默认会生成这些命令：

```bash
dreo_branch_manager
branch
dbm
dreo_branch_operate
```

如果当前终端还没生效，可以执行：

```bash
source ~/.zshrc
```

或者重新打开终端。

## 交互式使用

运行：

```bash
branch
```

当前主菜单功能如下：

- 开发分支
  1. 创建开发分支（feature / bugfix）
  2. 查看开发分支（描述与所属集成分支）
- 集成分支
  3. 创建集成分支
  4. 添加新的开发分支到集成分支
  5. 更新集成分支（同步已集成分支新提交）
  6. 查看集成分支（描述与已集成的开发分支）
  7. 合并 `release` 分支到 `master`
- 通用
  8. 合并 `master` 到当前分支
  9. 拉取远端分支到本地
  10. 删除分支（仅本地 / 本地 + 云端）
- 工具
  11. 生成分支处理报告
  12. 更新脚本

主菜单顶部会根据当前分支显示集成关系：开发分支显示它已被哪些集成分支集成，集成分支显示它当前记录了哪些开发分支。

### 常用流程

#### 1. 创建开发分支

适合新功能或缺陷修复。

- 支持 `feature` / `bugfix`
- 支持基于 `master` 或当前分支创建
- 输入分支名后会要求输入「版本描述」(不可为空)；会写入一条 `[DREO-DESC]<描述>` 空提交，用于后续感知该分支的用途
- 成功后可选择是否推送远端

#### 2. 创建集成分支

用于提测、联调或准备发布。

- 支持 `dev` / `release`
- `dev` 分支只输入描述，版本号自动取**远端**版本号最大的 Tag：
  - 分支名为 `dev_<最新版本>_<描述>_<日期>`，如远端最新 Tag 为 `3.0.0`、描述输入 `login`，得到 `dev_3.0.0_login_20261209`
  - 描述只能包含字母、数字和连字符，不能以连字符开头或结尾
  - 只认 `数字.数字.数字` 格式的 Tag（不带前导零），按数字比较（`3.10.0` > `3.9.0`）；本地未推送的 Tag 不参与
- `release` 分支只输入版本号，不能带描述：
  - 输入前会提示远端当前最新版本号，方便确定下一个版本
  - 分支名为 `release_<版本>_<日期>`，如 `release_3.0.0_20261209`
  - 版本号必须是 `数字.数字.数字`（不带前导零）；远端或本地已有同名 Tag 时拒绝（该版本已发布过）
- 未配置远端、读取远端 Tag 失败、远端没有版本 Tag（仅 dev）时都会报错，不创建分支
- 会先同步最新 `master`
- 可直接把多个开发分支集成进去
- 创建 `release` 分支时，如果存在 `dev` 集成分支，会让用户选择：
  - **手动选择开发分支** — 和 `dev` 流程一样
  - **从已有 dev 集成分支继承** — 自动识别该 `dev` 分支的开发分支列表，直接用于 release 集成
- 集成完成后会读取每个开发分支最近的 `[DREO-DESC]` 描述，原样拼接并用逗号隔开，写入一条 `[DREO-DESC]<描述1>,<描述2>,...` 空提交；所选分支均无描述时跳过该提交

#### 3. 更新集成分支

用于同步已集成开发分支的新提交。

- 会先同步目标集成分支到远端最新
- 再基于已记录的集成关系更新开发分支
- 最后同步最新 `master`
- 更新时优先使用远端开发分支
- 已删除的历史开发分支只会提示警告，不会导致整个流程失败

#### 4. 查看集成分支

在主菜单选择「查看集成分支」，选中后显示：

- 集成分支的描述（最新一条 `[DREO-DESC]`）
- 已集成的开发分支列表，并标注每个分支在本地 / 远端 / 已不存在
- 本地有未推送的提交时按本地显示，并提示未推送的提交数

#### 5. 查看开发分支

在主菜单选择「查看开发分支」，选中后显示：

- 开发分支的描述（最新一条 `[DREO-DESC]`）
- 集成了该开发分支、且仍存在于本地或远端的集成分支，并标注位置；已删除的集成分支不显示
- 本地有未推送的提交时按本地显示，并提示未推送的提交数

#### 6. 生成分支处理报告

会在当前 Git 仓库生成：

- `branch_merge_report.html`
- `branch_merge_report.md`

HTML 报告包含：

- 时间线
- 分支流转图
- 追踪提交信息

## 参数化使用

运行：

```bash
dreo_branch_operate --help
```

适合 Jenkins、CI、自动化脚本调用。

### 常用示例

创建开发分支：

```bash
dreo_branch_operate 1 feature test1 master
```

带版本描述创建开发分支（`--desc` 必填，会写入 `[DREO-DESC]登录开发` 空提交）：

```bash
dreo_branch_operate 1 feature login master --desc 登录开发
```

创建 dev 集成分支（只传描述，版本号自动取远端最新版本 Tag，如得到 `dev_3.6.0_login_20260415`）：

```bash
dreo_branch_operate 2 1 dev login feature_a_20260415 feature_b_20260415
```

从已有 dev 分支继承创建 release 分支：

```bash
dreo_branch_operate 2 1 release 3.6.0 --from-dev dev_3.6.0_20260415
```

手动指定开发分支创建 release 分支：

```bash
dreo_branch_operate 2 1 release 3.6.0 feature_a_20260415 feature_b_20260415
```

更新集成分支：

```bash
dreo_branch_operate 2 2 dev_3.6.0_20260415
```

更新集成分支并推送：

```bash
dreo_branch_operate 2 2 dev_3.6.0_20260415 --push
```

追加新的开发分支到集成分支：

```bash
dreo_branch_operate 2 3 dev_3.6.0_20260415 feature_c_20260415
```

合并 `master` 到当前分支：

```bash
dreo_branch_operate 4 --push
```

合并发布分支到 `master`：

```bash
dreo_branch_operate 5 release_3.6.0_20260415 --push --delete-related
```

合并成功后会从分支名中提取版本号（如 `3.6.0`），创建同名 Git Tag。使用 `--push` 时，`master` 与 Tag 会通过原子推送一并更新到远端；不使用 `--push` 时，两者仅保留在本地。
只有远端原子推送成功后才会执行 `--delete-related`，Tag 创建或远端发布失败时会保留关联开发分支。

删除本地 + 云端分支：

```bash
dreo_branch_operate 7 2 feature_test1_20260415 feature_test2_20260415
```

### 参数模式返回结果

参数模式结束时，最后会固定输出：

```text
执行结果: 成功
DREO_RESULT=SUCCESS
```

或者：

```text
执行结果: 失败
DREO_RESULT=FAILED
```

可用于 Jenkins / CI 判断任务是否继续执行。

## Jenkins 示例

```bash
git reset --hard
git clean -df
git checkout -B "${branch#origin/}" "origin/${branch#origin/}"

set +e
operate_output=$("$HOME/.local/bin/dreo_branch_operate" 2 2 "${branch#origin/}" --push 2>&1)
operate_code=$?
set -e

echo "${operate_output}"

operate_result=$(printf '%s\n' "${operate_output}" | tail -n 1)

if [ ${operate_code} -ne 0 ] || [ "${operate_result}" != "DREO_RESULT=SUCCESS" ]; then
  echo "dreo_branch_operate 执行失败，终止 Jenkins 任务。"
  exit 1
fi
```

## 更新脚本

有两种方式：

### 方式 1：通过安装器更新

```bash
python3 ./dreo_branch_install.py
```

选择：

```text
2. 更新
```

### 方式 2：通过主菜单更新

运行：

```bash
branch
```

然后选择：

```text
6. 更新脚本
```

主脚本会自动：

- 从脚本关联的 Git 仓库拉取最新代码
- 调用安装器更新本地已安装脚本

## 版本号

版本来源：

- [dreo_bm/app_version.py](./dreo_bm/app_version.py) 中的 `APP_VERSION`

例如：

```python
APP_VERSION = "1.0.0"
```

如果你要升级版本，只需要修改这行，然后执行一次安装器更新即可。

## 注意事项

- 建议在干净工作区使用。
- 脚本会自动开启当前仓库的 `rerere`，帮助复用冲突解决方案。
- 集成分支更新时默认优先使用远端开发分支。
- 参数模式下如果发生冲突，会自动 `git merge --abort` 并返回失败。
- 交互模式更适合人工处理冲突，参数模式更适合自动化流程。

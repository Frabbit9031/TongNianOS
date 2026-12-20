# 系统更新（应用包）发布手册

记录如何把前端改动做成掌机能检测到的系统更新，并推送到 GitHub。
适用于 `TongNianOS` 仓库的 `projects/ROCKNIX/storage-prep`。

## 概念

掌机上的「系统更新」只更新前端程序，不刷整机镜像。它依赖 GitHub 的 `app-latest` 标签：

```text
https://github.com/Frabbit9031/TongNianOS/releases/download/app-latest/app-release.json
```

`app-release.json` 里的 `version` 大于掌机本地 `app/app-version.json` 的 `version`，
掌机才会提示更新。

整机镜像（内核、驱动、模拟器二进制）仍然靠刷机，不在本流程内。

## 目录约定

| 路径 | 用途 |
|---|---|
| `D:\Work\Trae Files\temp_fe\r50x-frontend` | 前端工作副本（改代码的地方） |
| `storage-prep\release\` | 更新包与 `app-release.json` 输出目录 |
| `storage-prep\frontend-src\` | 本次改动源码留档副本 |
| `storage-prep\r50x-frontend.tar.gz.001/.002` | 镜像用的前端分卷 |

## 步骤

### 1. 改代码

在工作副本里改，改完先本地验证（`python -m py_compile`）。
如果改了 `app/` 下的文件，记得同步到 `storage-prep\frontend-src\app\` 留档。

### 2. 确认版本号

新版本必须比线上大，例如线上是 `2026.12.20.5`，下一版就是 `2026.12.20.6`。
同一版本号重复发布时，已经装过的掌机不会再次提示。

### 3. 打更新包（累积包）

```powershell
cd "D:\Work\Trae Files\TongNianOS\projects\ROCKNIX\storage-prep"
python mkapp-release.py `
  --version 2026.12.20.6 `
  --out release `
  --new-frontend "D:\Work\Trae Files\temp_fe\r50x-frontend" `
  --notes "1. 第一条更新说明
2. 第二条更新说明"
```

`mkapp-release.py` 会先把 `r50x-frontend.tar.gz.001/.002` 拼回一个 gzip、解出**镜像内置前端**当基线，再调用底层打包器算差异。打包过程会临时改写工作副本的 `app-version.json`，结束后自动还原。

**为什么基线不用「上一版」**：更新包是差异包，只含 base→new 之间的改动。若 base 取上一版，停留在更老版本的用户装完只得到少数新文件，版本号却显示最新，形成新旧混合的前端，极难排查。改用镜像基线后，任何刷过当前镜像的用户装最新包都得到「镜像基线 + 全部前端改动」。

**基线随镜像自动前进**：重打分卷后，下一次出包的基线就是新镜像里的前端，不需要维护快照目录。包体积只随「改动过的文件」增长，同一文件只保留最新一份，压缩后通常几百 KB 到 1～2 MB。

**跨镜像代的边界**：比当前镜像还老的机器（例如镜像内置 20.5、用户停在 20.4），前端更新无法补齐镜像级改动，正确做法是刷镜像。

底层工具 `mkapp-package.py` 仍可单独使用（需要自备基线目录时）：

```powershell
python "D:\Work\Trae Files\TongNianOS\projects\ROCKNIX\storage-prep\mkapp-package.py" `
  --version 2026.12.20.6 `
  --base-frontend "<基线前端根目录>" `
  --new-frontend "D:\Work\Trae Files\temp_fe\r50x-frontend" `
  --out "D:\Work\Trae Files\TongNianOS\projects\ROCKNIX\storage-prep\release" `
  --notes "1. 第一条更新说明"
```

- `--notes` 会显示在掌机确认页，最多 6 行、240 字，建议写成 `1. …` 条目。
- 脚本会自动把 `--version` 写进包内 `app/app-version.json`，不需要手改。

产物：

```text
release\TongNianOS-app-2026.12.20.6.zip
release\app-release.json
```

### 4. 重打镜像分卷（要出整机镜像时）

```powershell
cd "D:\Work\Trae Files\TongNianOS\projects\ROCKNIX\storage-prep"
python repack-frontend.py `
  --source "D:\Work\Trae Files\temp_fe\r50x-frontend" `
  --previous r50x-frontend.tar.gz.001 r50x-frontend.tar.gz.002 `
  --out "." --version 0.8.8.2-emmc
```

`--version` 必须与前端 `main.py` 的 `VERSION` 一致，否则开机校验不过。

### 5. 发布到 GitHub

首次创建（仓库里还没有 `app-latest` 时）：

```powershell
cd "D:\Work\Trae Files\TongNianOS\projects\ROCKNIX\storage-prep"
gh release create app-latest --title "app-latest" `
  --notes "Latest app update package." --latest=false `
  release/app-release.json release/TongNianOS-app-2026.12.20.6.zip
```

以后每次覆盖：

```powershell
gh release upload app-latest --repo Frabbit9031/TongNianOS --clobber `
  release/app-release.json release/TongNianOS-app-2026.12.20.6.zip
```

### 6. 提交并构建

```powershell
cd "D:\Work\Trae Files\TongNianOS"
git add -A
git commit -m "feat: 本次改动摘要"
git push
```

`git push` 只会自动跑 dtbselect 和手册任务，**主镜像需要手动触发**：

```powershell
gh workflow run build-nightly.yml -f RK356X=true
```

这台掌机（RK3562）对应仓库里的 `devices\RK356X`。
构建基于刚推送的 commit，如果分卷里还是旧版本，镜像刷完会提示更新。

### 7. 验证

掌机：设置 → 系统 → 系统更新 → 下载 → 重启安装 → 查看「版本与关于」的功能版本。

## 踩过的坑

1. **版本文件不一致**：包内 `app-version.json` 必须等于 `--version`。
   脚本已自动写入；如果手工改包，记得同步。
2. **清单校验失败**：手工覆盖设备上 `app/*.py` 后，必须重算
   `emmc-installed.json` 的文件哈希，否则前端启动时校验失败并回退黑屏。
   正式发布走更新包时由 `apply-update.py` 自动重算，不要手工拷文件。
3. **分卷上传慢**：两个分卷共约 340 MB，`git push` 可能超时，
   放后台执行，确认 `main -> main` 成功即可。
4. **GitHub 中文参数**：PowerShell 下 `gh` 参数里不要用中文引号，会解析失败。
5. **基线取错版本**：用「上一版」当 base 打差异包，老版本用户装完会变成新旧混合的前端
   （版本号是新的、行为是旧的）。默认用 `mkapp-release.py`，基线固定取镜像分卷。

## 快速检查清单

- [ ] 版本号比线上大
- [ ] 用 `mkapp-release.py` 出包（基线自动取镜像分卷）
- [ ] `app-version.json` 与 `--version` 一致
- [ ] 更新说明 6 行以内
- [ ] `gh release upload --clobber` 成功
- [ ] `git push` 成功
- [ ] 需要镜像时手动 `gh workflow run build-nightly.yml -f RK356X=true`
- [ ] 掌机验证版本与功能

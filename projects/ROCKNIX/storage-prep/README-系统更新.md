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

### 3. 打更新包

```powershell
python "D:\Work\Trae Files\TongNianOS\projects\ROCKNIX\storage-prep\mkapp-package.py" `
  --version 2026.12.20.6 `
  --base-frontend "C:\Users\<用户>\AppData\Local\Temp\r50x-base\r50x-frontend" `
  --new-frontend "D:\Work\Trae Files\temp_fe\r50x-frontend" `
  --out "D:\Work\Trae Files\TongNianOS\projects\ROCKNIX\storage-prep\release" `
  --notes "1. 第一条更新说明
2. 第二条更新说明"
```

- `--base-frontend` 是上一版前端副本，用于计算差异；缺失时可以临时解包上一版分卷。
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

## 快速检查清单

- [ ] 版本号比线上大
- [ ] `app-version.json` 与 `--version` 一致
- [ ] 更新说明 6 行以内
- [ ] `gh release upload --clobber` 成功
- [ ] `git push` 成功
- [ ] 需要镜像时手动 `gh workflow run build-nightly.yml -f RK356X=true`
- [ ] 掌机验证版本与功能

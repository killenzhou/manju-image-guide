# 本机已确认的工作流

## 路径与客户端

- 资产目标：`Y:\TX\Assets`。
- `subst` 输出：`Y:\: => F:\alienbrainWork`。所以 `F:\alienbrainWork\TX\Assets` 是同一目标。
- 中影年年客户端为 Nteam/Zynn（`zynnMain.exe`）；已安装管线辅助模块 `G:\dlss\zynn_pipeline\zynn_updater_runner.py` 提供活跃登录会话、`ZynnTaskApiClient` 和 `ZynnTransferDispatcher`。
- 传输程序：`%APPDATA%\zynn\zynnMain\main\resources\app\transfer\TransferClient.exe`；本机传输服务 `ws://127.0.0.1:7601`。
- Alienbrain Designer Client 也在运行，但它当前窗口可能打开其他项目。不得把其当前目录当作 TX 的服务器查询范围。
- 旧 `Y:\TX\AI\TX_Assets_Design_JPG\manifest.csv` 有964条JPG导出记录。它是旧的设计图导出副本，不是服务器实时清单，不应据此判定最新缺失，也不默认重新导出它。

## 只读服务器记录

当前管线默认API基址由辅助模块管理：`http://papi.cgyear.com.cn/taskapi`。沿用安装客户端的会话和原有传输通道；不在技能内保存凭据，不改变其通讯配置。

- `/project/fetchListByEnName`：TX映射为项目ID 8。
- `/projectFileDir/getByPathAndProjectId`：`projectId=8, path=Assets`；当前根目录ID 1322。
- `/projectFileDir/prlist`：指定项目和父目录ID，只返回直接子目录。根目录与类别ID不能直接代表递归全部文件。
- `/projectFile/listPageByDirIds`：`projectId, dirIdList, pageNum, pageSize`，按返回total完整分页。
- 文件记录的 `packageName` 是项目内路径，例 `Assets/Character/LuYin/Design/LuYin.jpg`。
- `file` 包含 `fileId, serverPath, urlPath, size, mtime`；mtime沿用客户端秒单位。仅明确命名的md5/sha256字段作为内容校验，不猜测fileId就是哈希。
- 删除记录跳过；路径越界、重复路径内容冲突、分页重复或空页未达到total应停止并保留诊断。

## 原生下载与记录

向传输客户端发送既有 `addDownFile` 指令，传递 `id, localPath, serverPath, serverCode, size, mtime`。localPath必须是本次暂存文件；校验完成后原子替换符合更新条件的目标旧图，不保留旧图副本，不调用视频更新器主流程（其规则跳过缺失视频，与本技能不同）。

每次记录：

- `server_directories.json`、`server_records.json`：本次服务器目录及美术图片记录，无会话凭据。
- `local_before.json`、`local_after.json`：目标原有全部文件的路径、大小与纳秒修改时间。
- `plan.json`：missing、existing、needs_update、local_newer四类。
- `created.json`：实际新增文件、SHA-256、图片尺寸和来源。
- `updated.json`：实际替换的旧图及替换后SHA-256；`updated_before.json`仅含旧图哈希、大小、时间，不保存旧图内容。
- `summary.json`、`report.md`：结果与边界；相同元数据仅表示没有检测到元数据差异。
- `error.json`、`pending.json`：出现故障时记录原因与未到齐列表。
- `rollback_preview.json` 或 `rollback_applied.json`：新增文件的撤销结果；替换图保留新版，因为未保存旧图副本。

目录或API发生变更时，根据当前客户端和本地辅助模块修正映射并运行测试；不要凭旧ID访问其他项目。

## 当前默认规则

2026-10-19用户明确要求服务器有新版时直接更新本地旧图，不保留旧图片。默认--apply执行补齐和覆盖；只有本地文件时间更新时跳过降级。旧的missing_only运行记录继续遵守当次模式，新的运行使用update_newer。

## 首次落地核对（2026-10-19，历史快照）

- 首次补齐529张（2352170214字节）；服务器设计图片1502张，随后实时复核缺失0张。
- 已有7张尺寸/时间差异保留；本地独有设计图2张保留。此数字不是未来运行的判断基线。
- 完整服务器记录与本地文件清单：`Y:\TX\AI\output\asset-image-sync\20261019-180533-093fdb` 中的server_records.json、local_before.json、local_after.json、plan.json。
- 可复用技能脚本已通过12项隔离测试；新增图逐一SHA-256复核。最终核验见同目录verification.json，撤销入口为rollback.ps1。
- 继续任务时复用同目录staging和已保存的记录；新的更新任务必须重新查询当前服务器。

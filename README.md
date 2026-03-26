# PRRelink v1.3.0

`PRRelink` 是一个用于 Adobe Premiere `.prproj` 工程文件处理的本地桌面工具。

## 功能

- 支持批量处理多个 Premiere 工程文件
- 支持将 `.prproj` 工程直接拖放到窗口中加入处理列表
- 支持统一的“路径切换”能力，可在一次执行中串联“路径切换 + 修改版本”
- 支持预设切换：在 macOS 和 Windows 路径之间一键切换
- 支持手动切换：分别指定新素材路径和新工程路径后，以“修改前 / 修改后”路径对照方式确认候选
- 支持将工程版本修改为 `PR2019`、`PR2020`、`PR2021`、`PR2022`
- 默认输出新工程文件，不直接覆盖原文件

## 说明

- `PR2020` 等“修改版本”功能本质上是版本门槛改写，不是严格意义上的无损降级
- 图形界面支持同一批文件同时执行“路径切换 + 修改版本”
- 手动切换模式会根据你填写的新素材路径 / 新工程路径，分析工程内的 `01_Data` 和 `02_剪辑目录` 旧路径候选，并支持多选后一起执行
- 执行过程中，“执行”按钮会切换成“停止”；点击后会停止剩余队列，并尽量中断当前步骤
- 某些工程在 Premiere Pro 2020 中首次打开时，可能会出现一次“需要修复”或“看起来已损坏”的提示
- 如果 Premiere 可以继续打开并在保存后恢复正常，这属于当前实现方式下的预期现象

## 运行

```bash
cd /Users/admin/Documents/MRH/CodeBuddyCN/06-PRRelink
python3 main.py
```

也可以直接双击启动：

```bash
/Users/admin/Documents/MRH/CodeBuddyCN/06-PRRelink/PRRelink.command
```

## 测试

```bash
cd /Users/admin/Documents/MRH/CodeBuddyCN/06-PRRelink
python3 -m unittest discover -s tests -v
```

## 打包 App

```bash
cd /Users/admin/Documents/MRH/CodeBuddyCN/06-PRRelink
./scripts/build_app.sh
```

打包完成后会生成：

```text
dist/PRRelink-v1.3.0.app
```

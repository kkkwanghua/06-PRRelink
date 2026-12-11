# Changelog

## v1.4.0 - 2026-12-11

### 修复（P0 / P1）
- 修复 XML 实体二次转义损坏路径的问题：改用 `html.unescape()` 完整解码 `&quot;`、`&apos;`、`&#39;` 等实体，支持含引号/撇号路径往返转换不损坏
- 修复 Windows 扩展长路径（`\\?\T:\...`、`\\?\UNC\...`）在手动重链模式被误判为 UNC 导致静默跳过的问题
- 修复 `convert_path_to_mac()` 在 `mac_root` 为空时损坏路径的问题；Windows 盘符/UNC 路径改为不区分大小写匹配并按最长前缀优先；`is_mac_path()` 扩展支持 `/Users/...` 等常规 POSIX 路径与 Unicode NFC 归一化
- 修复 GUI `refresh_manual_candidates()` 先覆盖候选列表再读旧选中索引导致 `IndexError` 崩溃的问题；修复清空勾选后点执行被强行重新全选、重复目录名重复计数以及“源=目标仍预览将修改”的问题
- 修复 GUI 丢弃 `OperationReport` 的变更数、未配置根与警告信息的问题；串联模式改为内存单遍 `process_project()` 流水线（消除中间临时文件与双遍 level 9 gzip 压缩），写入改为原子替换，兼容未压缩 XML `.prproj` 与 UTF-8 BOM
- 修复 `PROJECT_TAG_RE` 对 `<Project>` 属性顺序敏感及降级提示硬编码 `"Premiere Pro 2020"` 的问题，新增 `PR2023` / `PR2024` 规则与反向降级预警
- 修复设置页无法真正删除默认映射或清空字段重启后复活的问题（引入 `schema_version: 2` 与「恢复默认」按钮），并修复 `defaults.py` 中 `r"T:\\"` 双反斜杠 Bug
- 移除 `tkinterdnd2` 及其 69 个跨平台原生二进制依赖，全面改用纯标准库 macOS 原生拖放（`prrelink/drop_target.py`），兼容 Tk 8.6 / Tk 9.0 及 Intel / Apple Silicon，同时支持将文件夹直接拖入手动路径栏
- 修复 `scripts/build_app.sh` 路径顺序并补齐 ad-hoc 签名；修复 `scripts/package_release.py` 导入路径及漏打文档；改进 `PRRelink.command` 跳过 macOS 系统自带 Tk 8.5

### 新增与优化
- 手动重链候选分析改为后台异步扫描并覆盖批量全部工程；新增自定义输出目录、「打开输出目录」按钮、列表水平滚动条与单窗口表单式映射编辑器
- 扩充单元测试覆盖长路径、XML 实体往返、未压缩 `.prproj`/BOM、盘符模式、大小写匹配、空 `mac_root`、取消回调、设置持久化及 GUI 候选刷新回归

## v1.3.0 - 2026-03-26

- 将手动切换模式重构为双目标路径：分别指定新素材路径和新工程路径，不再依赖内置映射去猜目标服务器
- 手动切换现仅处理 `01_Data` 和 `02_剪辑目录` 两类路径，并在路径对照中分别展示修改前后结果
- 更新 README 与中文 HTML/PDF 使用教程，使文档与新的手动切换逻辑保持一致

## v1.2.1 - 2026-03-26

- 将手动切换模式收敛为仅改写 `01_Data` 目录下的路径，避免误改工程路径和其他非素材路径
- 支持将 `养丰人1号`、`养丰人3号` 等不同素材盘中的 `01_Data` 路径统一迁移到同一个目标项目目录，例如 `R02`
- 新增中文 HTML/PDF 使用教程，并移除其中的“常见问题”和“文件位置”章节

## v1.2.0 - 2026-03-26

- 将手动切换的“旧项目根”列表升级为“修改前路径 / 修改后路径”左右对照表
- 优化手动切换界面布局，合并相关选项行并为路径对照区释放更多空间
- 移除“追加工程”“分析首个工程”“分析旧路径”等冗余按钮，保留自动刷新路径对照
- 新增手动切换预览逻辑和对应测试，确保界面展示与实际改写规则一致

## v1.1.6 - 2026-03-26

- 修正手动切换在多旧项目根场景下的目标路径路由，不再把素材盘错误改到工程盘
- 识别并规范化 `\\?\\UNC\\...`、`\\?\\T:\\...` 这类 Windows 扩展路径前缀
- 对无法安全推断目标盘的来源根保持不动，并在报告里给出 warning

## v1.1.5 - 2026-03-26

- 新增拖放导入，可直接将 `.prproj` 工程拖到窗口或工程列表中
- 打包时将 `tkdnd` 拖放依赖一起带入 `.app`，保证打包后仍可使用拖放

## v1.1.4 - 2026-03-26

- 修正本地配置与默认映射的合并逻辑，旧配置不再整段覆盖新版默认映射
- 已保存的旧配置现在会自动补齐新增默认映射，以及缺失的 Windows 盘符默认值
- 保留用户已手动修改过的映射值，不强行覆盖已有自定义路径

## v1.1.3 - 2026-03-26

- 扩充默认映射，新增 `养丰人音乐音效`、`yfr工程盘`、`yfr素材盘`、`养丰人1号工程盘`、`养丰人1号素材盘`
- 为 `养丰人3号工程盘` 和 `养丰人3号素材盘` 默认补齐 Windows 盘符映射 `T:`、`U:`

## v1.1.2 - 2026-03-26

- 缩小“工程文件”列表高度，释放更多主界面空间
- 将独立“执行进度”区域并入“日志 / 报告”顶部，提升日志可视面积

## v1.1.1 - 2026-03-26

- 手动切换的“旧项目根”改为可多选，支持同时替换 UNC 与盘符等多套旧路径
- 手动切换候选列表默认全选，便于整体迁移场景一次改全

## v1.1.0 - 2026-03-26

- 将“平台切换”收敛为统一的“路径切换”模式
- 新增“手动切换”能力，可根据新项目路径分析旧项目根候选并批量改写路径
- 保留预设切换作为快捷模式，并继续支持与“修改版本”串联执行

## v1.0.2 - 2026-03-26

- 去掉“平台切换”和“修改版本”下拉选项中的括号说明
- 修正 macOS 图标底色，改为与 `02-mediascan` 一致的深蓝底色
- 保持橙色链条图标方案，并继续输出带版本号的 `.app`

## v1.0.1 - 2026-03-26

- 将 README 改为中文版
- 增加 macOS `.app` 打包脚本
- 调整忽略规则，忽略 `build/`、`dist/` 和 `*.spec`

## v1.0.0 - 2026-03-26

- Initial public release of `PRRelink`.
- Added batch processing for multiple Premiere `.prproj` files.
- Added chained execution for platform switching plus version rewrite.
- Added Windows/macOS root-path relinking with configurable mappings.
- Added version rewrite targets for `PR2019`, `PR2020`, `PR2021`, and `PR2022`.
- Added progress display and stop control for long-running batches.
- Added local settings persistence for Windows output style and root mappings.

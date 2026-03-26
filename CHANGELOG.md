# Changelog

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

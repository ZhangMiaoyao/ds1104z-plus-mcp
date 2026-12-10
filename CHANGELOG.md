# Changelog

本项目遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 的
组织方式；版本号在正式发布前保持 `0.x`。

## [0.2.0] - 2026-12-10

首个公开版本：包含 M0–M6 架构重构、严格的传输/持久化契约、LAN/USB
真机矩阵和完整的 MCP/CLI 工具面。此前 `0.1.0` 为内部开发快照。


### Added

- M4b 完整域拆分：trigger、LA/acquisition、record/playback、math/mask/ref 抽出
  `instrument/` 模块；`core.py` 只保留 facade、system/capture/setup 与跨域协调。
- M5 显式传输能力：`TransportCapabilities` 与 socket/VXI-11/USBTMC 三个实例
  能力对象；动态 VXI-11 上限仍由 `_effective_chunk_limit` 计算，`usb-bench`
  覆盖保持实例隔离。
- M6 发行物：`python -m build` 生成 wheel/sdist，CI 增加 package job；
  `scripts/check_personal_info.py` 作为公开前的 IP/序列号/用户路径检查；
  USB PnP 默认改为 VID/PID 通配符并支持 `DS1104Z_USB_INSTANCE_ID` 覆盖。

### Fixed

- Windows GitHub Actions：测试子进程打印锁超时中文异常时强制 UTF-8，
  避免 cp1252 `UnicodeEncodeError` 让 CI 失败；无运行时行为变化。
- 长采集首次下载在首帧读取后、发布进度前持久化完整签名（IDN/帧间隔/
  采样率/preamble）；缺少签名的 legacy partial capture 现在拒绝自动续传。
- 全部帧已 checkpoint、尚未 finalize 的续传分支现在同样校验点数、采样率、
  x/y 缩放签名，校验失败拒绝 finalize，避免新旧录制数据混合。
- VXI-11 能力对象恢复实例级 `waveform_chunk_limit` 覆盖；能力对象中的
  waveform 字典改为不可变映射，避免跨实例串改。
- `configure_acquisition` 在写入失败时也会尽力恢复 LA 和数字触发源；录制
  计时改用 monotonic，手工 STOP 不再覆盖已完成的 elapsed。
- strict mock 对 MASK/高级触发未知寄存器后缀直接失败；脱敏扫描补 JSON
  双反斜杠 Windows 路径和 Codex 路径检查。
- 真机矩阵新增测量 NaN/Inf/9.9E37 哨兵检查、24M 点数强断言、恢复后状态
  回读校验；RDEL/FDEL 哨兵值单独记录为 unsupported。
- 长采集后台取消现在在每帧/每块之间检查，单帧 24M 下载可在数秒内停止，
  不再等整帧读完。
- 跨进程采集索引：文件锁保护 index 读-改-写，采集目录分配支持并发重试。
- 高级触发存储深度：统计 RUNT/WINDOW/TIMEOUT/PATTERN/DELAY/SHOLD/NEDGE/
  RS232/IIC/SPI 的多路源；LA 切换后恢复全部数字触发源并回读校验；
  DURATION 源不可查询时保守拒绝深度变更。
- 数字事件与 HTML 导出增加聚合上限与输入去重（总 run 预算、通道/采集数）。
- 边沿比较增加候选扫描预算，防止大容差 + 密集边沿退化为 O(n×m)。
- 软件 SPI 解码支持 `spi_roles` 显式命名 SCLK/MOSI/MISO/CS（CLI `--spi-roles`）。
- 软件解码支持 `start/stop` 采样窗口和 `thresholds` 每信号独立阈值（CLI `--start/--stop/--thresholds`）。
- 新增长采集故障注入测试：中途失败后续传、全部帧已 checkpoint 但未 finalize、
  帧间隔/采样率/设备 IDN/垂直缩放不匹配拒绝、完成后幂等；
  VXI-11 OSError/超时断链测试。
- 后台任务引入 `JobManager` 仪器租约：任务返回 queued 前即占用仪器，
  修掉 queued→running 窗口内前台操作可插入的问题；线程启动失败/取消/异常
  统一释放。
- 帧栈续传/下载增加 `<capture>/.capture.lock` 跨进程排他租约，防止两个
  进程同时写同一 `frames.npy` 和 checkpoint。
- 收窄 `_safe()`：默认传播连接/超时/协议错误；仅显式 `optional=True` 的
  已知可选查询把超时记为 warnings；`system_status` 增加 `warnings/degraded`。
- `meta.json` 读取增加持久化契约校验：schema_version、capture_id、kind、
  必填字段，以及 voltage/bitmap NPY 实际长度/维度、codes 形状、已完成帧栈
  签名；未来版本直接拒绝。M1 将其抽到 `storage_schema.py`，仍写 v1，
  旧/新 reader 双向兼容。
- 增量审核 P1：前台 `call()` 在 session 锁内复查后台租约，修掉“等待锁期间
  后台启动”的竞态；首次帧栈下载在发布 index 前取得 capture 租约，防止另一
  进程发现 partial capture 后并发 resume。
- 后台线程构造失败也回滚 active/busy；POSIX 文件锁支持 timeout；`system_status`
  在 optional 查询超时关链后停止并返回 `incomplete`；移除 `_threads` 残留。
- M2 strict mock：未知 SCPI/通道子项导致连接失败，新增命令 transcript 与负向测试。
- M3 共享应用命令层：software decode/measure/stats/trigger edge/capture 的
  MCP 与 CLI 入口共用 request + execute；修复 measure-statistics 的
  allow_acquire 未透传。
- M4a instrument 包化：`instrument/` facade + `core.py` + `tables.py`，
  旧导入路径保持；静态表从驱动实现中分离。
- M4b 域拆分：helpers、channel、timebase、measurement、display/cursor、
  decoder/event table、trigger、LA/acquisition、record/playback、math/mask/ref
  移到模块函数，DS1104Z 保留同签名薄包装；上下文使用实时 facade + Protocol。
- 软件解码对恒定/偏置信号报告阈值不确定性。
- 触发源设置前置校验：目标通道未显示时固件会静默忽略，改为明确报错。
- 修正 SETUPHOLD 触发 `type` 取值：SETUP/HOLD/SETHOLD（原错误地按 GREATER/LESS 校验）。
- 真机验证高级触发矩阵：PULSE/WINDOW/TIMEOUT/NTHEDGE/SLOPE/SETUPHOLD 均 TD。
- 补充统计/频率计隐式 RUN 与录制开启拒绝的回归测试。
- 软件解码支持数字采集 bitmap：按 capture 的 `Dn` 提取逻辑电平，不能与模拟混用。

### Tests

- 197 项 pytest 通过，ruff 无告警；wheel 与 sdist 均在全新隔离 venv 中安装验证。
- 重构后 USB 真机矩阵 73/73 通过（含 1.2M 点/276 s 长采集）；LAN/VXI-11
  核心矩阵 75/75、MCP 82/82 工具（152 次调用）、CLI 198/198 检查通过，
  含 MCP/CLI 24M 点采集。记录见 `docs/notes/hw-refactor-matrix-20261210.md`。
- 修复 autoscale 在 00.04.05.SP2 上约 20 s 同步占用导致默认 15 s 查询超时、
  VXI-11 断链的问题；改为最长 45 s 等待并回读状态。
- 发布 wheel 改从干净 sdist 构建，移除旧构建目录残留的
  `ds1104z_mcp/instrument.py`；旧包运行时仍通过 `instrument/` 包导入，
  但新发行物不再夹带重构前文件。

### Documentation

- README / README.en 改用同一组真实 RAW 三通道采集生成主图
  （CH1/CH2 1 kHz 正交正弦、CH3 TTL），替换三张查看器截图；截图保留为链接。
- 新增 `docs/release.md`：记录 v0.2.0 发行物、验证范围、README 示例数据来源、
  发布校验清单和已知限制。
- README 的“当前状态”改为产品能力/验证/限制；脱敏历史、内部记录边界等
  维护者说明移至 `CONTRIBUTING.md`。
- 公开仓库：<https://github.com/ZhangMiaoyao/ds1104z-plus-mcp>。

## [0.1.0] - 2026-12-08

### Added

- MCP 服务（82 个工具）与 `ds1104z-cli`（78 个子命令）。
- LAN 采集：VXI-11 默认、原始 Socket 可选；RAW 全采样点读取（最高 24 Mpts）。
- 模拟四通道、数字 LA（16 路）、触发、测量、统计、MATH/FFT、显示、光标。
- MASK、REF、录制/回放、分段长采集下载（`frames.npy` + 元数据）。
- 串行解码与事件表、数字 runs/edges/bus、参考边沿对比。
- 自包含 HTML 查看器：模拟多 lane 交互视图、数字跳变 RLE 视图。
- USB USBTMC 实验性传输与软件 USB/LAN 切换。
- 文档：需求、架构、SCPI 覆盖、真机清单、开源对比、会话记录。
- 自动化测试 129 项，ruff 无告警。

### Known limitations

- 不支持连续无死区流式采集；录制帧间有空洞。
- USB 传输不稳定：模拟/数字 RAW 单次上限 489 点（512 字节 USBTMC 包边界），
  24 M 全量约 5 小时；截图/错误队列在 USB 下不可用；`usb-recover` 的
  Disable→Enable 可能导致示波器死机（2026-12-09 实测），卡死请物理拔插。
  远程正式采集请用 LAN。
- IIC/SPI 真实总线、双源测量仍待补测；完整 5197 帧长采集已跑通，
  但长耗时下载中断后需要手工重试。
- 许可证：MIT。

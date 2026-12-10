# 真机联调清单（DS1104Z-Plus）

按顺序执行；每一步记录结果。真机信息建议写回本文件底部。

## 0. 准备

- [ ] 示波器已开机，自检完成
- [ ] 网线接后面板 LAN，电脑与示波器同网段
- [ ] 电脑主网段：`ipconfig` 确认（当前 `192.168.1.50/24`）
- [ ] 示波器 `Utility → IO Setting → LAN Conf.`：
  - [ ] DHCP 或静态 IP 已配置
  - [ ] 记下 IP / 掩码 / 网关
  - [ ] LXI 页面可打开：`http://<IP>`（可选）
- [ ] `ping <IP>` 通
- [ ] 端口可达：`Test-NetConnection <IP> -Port 5555`（PowerShell）

> 若 USB Device 接着电脑，LAN 可能被置为 OFF；先拔掉 USB 或把
> `Utility → IO Setting → USB Device` 设为非 Computer，再启用 LAN。

## 1. 发现与连接

```bash
cd C:\Users\<user>\Project\20261207_DS1104Z_Plus_MCP
ds1104z-cli discover
ds1104z-cli info   --host <IP>
ds1104z-cli status --host <IP>
```

- [ ] `discover` 返回示波器 IP，IDN 含 `DS1104Z`
- [ ] `info` 的序列号/固件与面板 `Utility → System → System Info` 一致
- [ ] `status` 不超时；四通道、时基、采样率、存储深度合理
- [ ] `ds1104z-cli errors --host <IP>` 返回 `No error`

记录：

| 项 | 值 |
|---|---|
| IP | |
| IDN | |
| 序列号 | |
| 固件 | |
| 存储深度（当前） | |
| 采样率 | |

## 2. 基础控制

```bash
ds1104z-cli channel   --host <IP> --channel 1 --display --scale 0.5 --offset 0 --coupling DC --probe 10
ds1104z-cli timebase  --host <IP> --scale 0.001 --offset 0
ds1104z-cli trigger-edge --host <IP> --source 1 --level 0 --slope POS
ds1104z-cli acquisition --host <IP> --type NORMAL --memory-depth 12000
ds1104z-cli measure   --host <IP> --channel 1 --items VPP,FREQ
ds1104z-cli screenshot --host <IP> --out captures\check.png
```

- [ ] 面板显示与 CLI 回读一致
- [ ] 截图能打开，画面与屏幕一致
- [ ] 测量值与面板读数一致（允许量程/阈值差异）

## 3. 触发与单次采集

把探头接到示波器自身的 1 kHz 方波补偿端（或信号源）：

```bash
ds1104z-cli trigger-edge --host <IP> --source 1 --level 0.5 --slope POS
ds1104z-cli capture --host <IP> --channels 1 --acquire --max-points 12000 --preview
```

- [ ] `scope_wait_trigger`/`--acquire` 在超时内完成
- [ ] 返回点数 = 12000（或当前存储深度）
- [ ] `first_samples` 中能看到方波边沿
- [ ] `.npy` 可加载，统计 VPP 与面板一致

## 4. 深存储逐级验证

从 12k 开始，逐步增大，观察耗时和错误：

```bash
ds1104z-cli acquisition --host <IP> --type NORMAL --memory-depth 120000
ds1104z-cli capture --host <IP> --channels 1 --max-points 120000

ds1104z-cli acquisition --host <IP> --memory-depth 1200000
ds1104z-cli capture --host <IP> --channels 1 --csv

# 单通道 24 Mpts（确认当前只有 CH1 启用）
ds1104z-cli acquisition --host <IP> --memory-depth 24000000
time ds1104z-cli capture --host <IP> --channels 1
```

- [ ] 120k 一次块完成
- [ ] 1.2M 分 5 个 BYTE 块（250k）连续
- [ ] 24M 分 96 个 BYTE 块，点数正好 24,000,000
- [ ] 块边界附近无跳变/重复
- [ ] 时间轴 `duration_s ≈ 24M / 采样率`
- [ ] 记录 24M 全量传输耗时：______ 秒

> 双通道时存储深度上限变为 12 Mpts/通道，三/四通道 6 Mpts/通道；
> 驱动会按启用通道数校验，若报错请先 `scope_status` 看哪些通道开着。
> 该固件在 STOP 下写 `:ACQuire:MDEPth` 可能只是排队，下一次 RUN 也可能仍选较小档位；
> 若返回 `pending=true`，请在 RUN 状态下重设深度，再 STOP 并用 `acquisition()` 回读确认。

## 5. 多通道与触发联合

```bash
ds1104z-cli channel --host <IP> --channel 2 --display --scale 0.5
ds1104z-cli capture --host <IP> --channels 1,2 --acquire --max-points 100000
ds1104z-cli captures list
```

- [ ] 同一 `group_id` 下两个 capture
- [ ] 两通道时间轴起点/增量一致
- [ ] 触发位置附近两通道边沿对齐

## 6. 测量/统计/MATH/FFT

```bash
ds1104z-cli measure --host <IP> --channel 1 --items VPP,VMAX,VMIN,VAVG,VRMS,FREQ,PER,RTIM,FTIM,PDUT
ds1104z-cli measure-stats --host <IP> --channel 1 --items VPP,FREQ --stat MAX
ds1104z-cli math --host <IP> --display --operator FFT --source1 1
ds1104z-cli fft  --host <IP> --source 1 --window HANN --unit DB --mode TRACE
ds1104z-cli math-status --host <IP>
```

- [ ] 37 项中常用项返回数值，不是 `9.9E+37`
- [ ] 统计值随信号变化
- [ ] FFT 面板出现频谱

## 7. 离线分析对照

对同一段 1 kHz 方波：

```bash
ds1104z-cli capture --host <IP> --channels 1 --acquire --analyze --ops stats,frequency,duty_cycle,rise_fall,fft
```

- [ ] `frequency_hz ≈ 1000`
- [ ] `duty_high_percent ≈ 50`
- [ ] `fft.fundamental_hz ≈ 1000`
- [ ] `rise_fall` 与面板测量同数量级

## 8. 设置保存/恢复（可选）

```bash
ds1104z-cli save-setup --host <IP> --out captures\setup.bin
ds1104z-cli restore-setup --host <IP> captures\setup.bin
ds1104z-cli status --host <IP>
```

- [ ] 保存文件非空
- [ ] 恢复后设置回到保存时状态
- [ ] 若固件不接受回传格式，记录错误并保持该功能为“实验性”

## 9. 逻辑分析仪 / 数字通道（MSO）

把 RPL1116 的 D0 信号钩接到前面板探头补偿端子（1 kHz / 3 Vpp），
D0 地线接接地端子。

```python
# MCP 工具（下一会话重启后可用）
scope_la_config(state=True, pod1_threshold_v=1.4)
scope_digital_channel_config(channels=[0], display=True, label="CAL")
scope_digital_capture(source="D0", acquire=True)
scope_read_capture(capture_id="...", start=0, count=100)
```

或使用库脚本：

```bash
python scripts/hw_digital_capture.py <IP>
```

- [ ] `scope_la_status`：state=True，D0–D7 display=1，D8–D15 display=0
- [ ] 开 D0–D7 后 CH4 自动关闭；屏幕出现 8 条数字通道
- [ ] 数字触发源 D0 可触发（`:TRIG:EDG:SOUR D0`）
- [ ] D0 RAW 占空比约 50%，边沿间隔约 500k 点 @1 GSa/s（1 kHz）
- [ ] 24 Mpts 数字全量约 59 s，落盘 `bitmap.npy`
- [ ] `scope_read_capture` 返回 `kind=digital`、`bitmap_hex`、8 路 0/1
- [ ] `scope_export_capture` 生成 `time_s + D0..D7` CSV
- [ ] 上组 D8 可读（group_base=8），关闭后恢复
- [ ] 注意：`:LA:AUTosort?` 无查询形式，查询会超时

## 10. MASK / REF / 光标 / 高级触发 / 录制 / 解码

```python
scope_mask_config(enable=True, source=1, x_div=0.2, y_div=1.0,
                  message_display=True, create=True, operate="RUN")
scope_mask_status()
scope_mask_config(operate="STOP", reset=True, enable=False)

scope_reference_config(reference=1, display=True, enable=True, source=1,
                       save=True, color="GREEN")
scope_reference_status(1)

scope_cursor_track(source1=1, source2=1, ax=100, bx=300)
scope_cursor_auto(item="ITEM1")
scope_cursor_xy(ax=100, bx=200, ay=150, by=250)   # 需 XY 时基

scope_trigger_params("RUNT", {"source":1, "polarity":"NEG",
                              "when":"GREATER", "lower":1e-6})
scope_trigger_params_status("RUNT")

scope_record_config(enable=True, frames=2, interval_s=0.01, prompt=False)
scope_record_control("RUN")
scope_playback_config(start_frame=1, end_frame=2, mode="SINGLE")
scope_playback_frame(1)
scope_read_recorded_frame(source="D0", frame=1)   # 回放期间保持 REC 使能
scope_record_control("STOP")
scope_record_config(enable=False, prompt=True)

scope_decoder_config(1, mode="UART", display=True, format="HEX",
                     params={"tx":"D0","rx":"D1","baud":115200})
scope_decoder_status(1)
```

- [ ] MASK 在 500 µs/div 下可启用，pass/fail/total 会变化
- [ ] MASK 在 200 ms/div 下被驱动拒绝（“慢扫描无效”）
- [ ] REF 保存/显示/颜色/复位正常；voffset 可能被示波器自动调整
- [ ] TRACK/AUTO 光标位置与测量值可回读
- [ ] XY 光标在 MAIN 时基下返回 warning；切到 XY 后生效
- [ ] RUNT 参数可写；`when` 只接受 NONE/GREATER/LESS/GLESS
- [ ] 录制 2 帧（24M）或更多（低深度）可完成；回放帧可读
- [ ] 数字帧 RAW 读取 xinc=1 ns（24M/1 GSa/s 时）
- [ ] 分段长采集：20 帧 × 6k 点批量下载，frames.npy 形状正确
- [ ] UART 解码配置后 `DISPlay=True`；PAR 同样可显示
- [ ] MATH 选项：start/end/threshold/FX 生效；AND 下 sensitivity、DIFF 下 distance 生效

## 故障排查

| 现象 | 排查 |
|---|---|
| `无法连接 ...:5555` | IP/网段/网线；LAN 是否 ON；USB Device 是否抢占；防火墙；`ping` |
| 连接成功但查询超时 | 端口被其他程序占用；重启 MCP 会话；`SCOPE_TIMEOUT` 调大 |
| `RAW 波形只能在 STOP 状态读取` | 先 `ds1104z-cli stop`，或 `capture --acquire` |
| `memory_depth 只能是 ...` | 关闭多余通道，或改用 AUTO |
| 波形块长度不符 | 线缆/网络丢包；降低块大小（驱动内部 `chunk_points`）或重试；检查错误队列 |
| 5555 能连上但 `*IDN?` 无响应，LXI/VXI-11 正常 | 仪器端残留半关闭 Socket 会话；驱动已用 RST 关闭。仍卡住时在面板上关闭/开启 LAN，或断电重启 |
| 24 M pts 设置后回读仍是 AUTO | 触发源与显示通道不同，按两个通道计算深度；把触发源改成被测通道 |
| 24 M pts 只有 250 MSa/s | 时基太慢；设 500 µs/div 可同时得到 1 GSa/s |
| 24M 读取很慢 | 正常；100 Mbps LAN；避免同时跑大流量 |
| 截图/波形数据错位 | 确认没有用 `scope_scpi` 读二进制命令 |
| 设置恢复失败 | 固件版本差异；先用 `:SYST:SETup?` 原始流做对照 |

## 2026-12-07 实测记录

- 设备：`192.168.1.50`，`DS1104Z Plus`，SN `DS1Z00000000`，固件 `00.04.05.SP2`
  （官方最新为 v00.04.05.02.07/02.08，属同一 00.04.05 SP2 线，无需升级）。
  LXI 欢迎页显示 `DS1Z00000001`/`172.18.8.39`/`00.04.04.SP4`，是静态占位，不可信。
- CH4 接校准信号：1 kHz / 3.04 Vpp / 1 ms / 500 µs 正脉宽 / 50% 占空比
- 截图：成功
- RAW 单通道：3,000,000 点（AUTO 深度，500 MSa/s，6 ms）成功落盘；频率 999.9964 Hz，
  占空比 50.04%，上升约 8.95 µs，下降约 20.6 µs
- 真机发现：
  - 查询超时后若只用 FIN 关闭，DS1000Z 的 5555 服务会被半关闭会话卡住；
    已改为 TCP RST（`SO_LINGER=0`），并让会话在超时后丢弃连接。
  - 触发源未显示也占存储深度名额：CH4 显示 + 触发源 CH1 时 24M 被忽略；
    触发源改 CH4 后 24M 生效。
- 24M 正确组合：`500 µs/div` + 触发源 CH4 + `24000000` 点 → 1 GSa/s、24 ms 记录
  （VXI-11 已验证 preamble：`0,2,24000000,1,1e-09,-1.2e-02,...`）
- MCP 通过 5555 原始 Socket 完成 24M 采集：24,000,000 点 / 1 GSa/s / 24 ms，
  95 个 250k 块边界最大跳变 = 1 个 ADC LSB，与局部跳变一致。
- 传输切换：VXI-11 在 5555 卡死期间一直可用；VXI-11 读 1M 点/块约 2 秒，
  24M 全量 CLI 实测 **54.5 秒**，23 个 1M 块边界连续。请求 4M 单块返回空并可能
  触发面板“波形读取空间”提示，驱动已限制 1M。
- 5555 原始 Socket 在 `:SYST:ERR?` 超时后会卡住；已改为默认 VXI-11，
  保留 `SCOPE_TRANSPORT=socket` 可选。蜂鸣器保持开启。
- 待完成：重启 Claude Code 加载 VXI-11 传输，做 MCP 侧 24M 全量采集（约 55 秒）。

### 真机验证矩阵（2026-12-07）

| 项目 | 结果 |
|---|---|
| VXI-11 连接 / IDN / 状态 | 通过 |
| 5555 原始 Socket | 超时后卡死；已改为 VXI-11 默认，RST 兜底 |
| 24M 单通道（MCP + VXI-11） | 通过，24,000,000 点 / 1 GSa/s / 24 ms / ~54 s |
| 24M 块边界 | 1M 块 23 个边界，最大跳变 = 1 LSB，与局部一致 |
| BYTE/WORD/ASCII | 通过；ASCII 真机 TMC 头已剥离 |
| NORMAL 屏幕 1200 点 | 通过 |
| 多通道 CH3+CH4（500 MSa/s） | 各 1,000,000 点，同 group；动态 500k 块 |
| 截图 PNG | 通过（仅文档/人工核对） |
| 自动测量 / 统计 / 频率计 | 通过；统计需启用+0.6 s，频率计 999.994 Hz |
| MATH FFT / 光标 | 通过，FFT 谐波与光标 ΔX/ΔY 正确 |
| 自检 / 错误队列 | `*TST?`=0，队列空 |
| CSV 导出 | 通过（12k ASCII，346 KB，12,001 行） |
| `scope_discover`（5555 卡死时） | 端口可达即报告，`idn:null`；随后 VXI-11 连接 |
| 4M 单块读取 | 返回空块并可能弹“波形读取空间”；已限制 |
| 全部 4 通道 | CH1–CH4 各 1,000,000 点、同 group、6M/250MSa/s；CH1–3 浮空噪声 |
| 采集类型 | NORMAL / AVERAGE / PEAK / HIGH_RESOLUTION 均实采 100k 点 |
| 37 项测量 | 2026-12-09 干净正弦 **37/37** 有效；TTL 方波 35/37（RTIM/FTIM 返回 measure error）；双源 RDEL/RPHA/FDEL/FPHA 通过；RPHA/FPHA 短名固件不认，驱动映射 RPHase/FPHase |
| 15 种触发模式 | 全部可切换；2026-12-09 真机：EDGE/PULSE(CH3)/NTHEDGE(CH3)/WINDOW/TIMEOUT/DELAY/UART 均 TD；SLOPE 与 SETUP/HOLD 初次参数下 WAIT，后于正弦矩阵用 PLES 1 ms / HOLD 1 ms 复测 TD；CH3 作触发源必须先显示 |
| 17 种 MATH 运算 | 全部可切换并回读（ADD…FILTER） |
| 显示 / 光标 | VECT/DOTS、FULL/HALF/NONE、余晖、亮度、手动 X/Y 光标均通过；2026-12-09 手动 X Δt 3 ms/333.3 Hz、Y ΔV -4 V、TRACK 通过；AUTO 启用 VPP 后正常 |
| 统计 5 类型 | MAX/MIN/CURR/AVER/DEV 全部返回；统计需 RUN 累计，驱动已自动 RUN/STOP |
| 测量配置 | 阈值、全测量、统计模式、双源、频率计均通过；频率计需 RUN，驱动已自动 RUN/STOP |
| 频率计实测 | CH1 997.97 Hz、CH3 1000.01 Hz；100 kHz 时计数器 100.62 kHz |
| 截图格式 | PNG/BMP24/BMP8/JPEG/TIFF 全部有效（57 KB/1.15 MB/385 KB/116 KB/64 KB） |
| 模拟分段录制 | 3 帧 × 3000（500 kSa/s）、3 帧 × 12000（2 MSa/s）、3 帧 × 120000（10 MSa/s）均通过；3 帧互异，complete=true；12k 容量 5197 帧、120k 容量 523 帧 |
| 24M 真实信号 | CH1 1 kHz 正弦、24M/1 GSa/s，VXI-11 63 s，Vpp 5.65 V，24 个周期；Schmitt 上限已改为按高/低连续段计数，普通方波不再误触 4M 上限 |
| 发生器扫描 | 频率 1k/10k/100k 测量精确；幅度 1/2/5 V→1.28/2.28/5.24 Vpp；相位 0/45/90/180°→0/41.4/88.2/176.4° |
| 设置保存/恢复 | 保存 2085 字节成功；VXI-11 回传被固件拒绝（Parameter error），标记实验性 |
| 未封装功能 | 校准、内置信号源、USB 存储、`:MEASure:CLEar/RECover`、Aux Out/Trigger Out（无 SCPI）；可用 `scope_scpi` 访问 |
| 长窗口采集 | `100 ms/div + 1.2 Mpts` → 1 MSa/s、1.2 s、1 kHz 正常；`1 s/div` Roll 只返回约 946 点/100 Sa/s，不可用 |
| MCP 长窗口回归 | 1,200,000 点 / 1 MSa/s / 1.2 s，频率 999.994 Hz、占空比 50.018%、1199 边沿 |
| 连续流式 | 不支持；每次 RAW 读取是 buffer 快照，读完才能重采 |
| VUP 回归 | MCP 重启后 `VUP`=2.850958 V 通过 |
| 2026-12-07 当时状态（历史） | CH4、24M、1 GSa/s、500 µs/div、TD；截图 `captures/screenshots/final_24M_ready.png` |
| 固件能力探测 | 117 条只读查询：110 响应、7 超时；MASK/REF/录制回放/TRACK-AUTO-XY/高级触发参数均有响应；固件探测结果已并入本表与 SCPI 覆盖表 |
| 录制容量 | 24 Mpts 时 FMAX=FEND=2（仅 2 帧）；降低存储深度可增加帧数 |
| 未确认 | DURATION 参数查询超时、PATTERN:LEVel 超时（TIMEOUT:LEVel 手册无此命令） |
| LA / 数字通道 | **通过**：LA 开关、D0/D8 两组 RAW、数字触发源 D0、24M 全量（58.7 s，1 GSa/s，D0 占空比 49.97%） |
| 数字时间轴 | 前导 `XINCREMENT` 固定 5 µs（固件错误）；驱动用 `1/:ACQuire:SRATe?`，1 kHz 实测吻合 |
| `:LA:AUTosort?` | 无查询形式，真机超时；驱动不查询 |
| MASK | 通过：宽掩码 348 pass/0 fail、紧掩码 0 pass/24 fail；`:MASK:CREate` 必须在 enable+operate STOP 时执行；200 ms/div 被驱动拒绝 |
| REFerence | 通过：REF1–10 逐号保存/显示/复位；voffset 被示波器自动调整 |
| 光标 TRACK/AUTO | 通过；XY 需 XY 时基 |
| 高级触发参数 | 通过：RUNT 写/读；WHEN 只接受 NONE/GREATER/LESS/GLESS |
| 高级触发多源 | 通过：RUNT/WINDOW/TIMEOUT/PATTERN/DELAY/SHOLD/NEDGE/RS232/IIC/SPI 源查询；DEL 的 SA/SB、IIC/SPI 的 SCL/SDA、SHOL 的 DSrc/CSrc 均可读 |
| 高级触发真机矩阵 | 通过：CH1/CH2 1 kHz 正弦下 EDGE、PULSE PGR 100 µs、WINDOW ENTER、TIMEOUT 100 µs、NTHEDGE 2、SLOPE PLES 1 ms、SETUP-HOLD HOLD 1 ms 均达到 TD；真机触发矩阵脚本 |
| 隐藏触发源计数 | 通过：CH4 设为 DEL/A/B 或 PATT 后隐藏，`active_analog_channels` 仍计为 4；PATT 隐藏后 20 字段图样在 LA OFF→ON 后恢复 |
| 未显示通道作触发源 | 固件静默忽略（EDGE/RUNT/DELAY/VIDEO 实测）；驱动写前报错，要求先显示通道 |
| 录制/回放 | 通过：24M 2 帧录制、帧切换、数字帧 RAW 读取 |
| 串行解码 | UART：0x55/0xA5 与 8E2 0x5A，示波器+RAW 均通过，RS232 DATA 触发通过；I2C：写 0x50/0xA5、读 0x50/0x3C，示波器+RAW 均通过；SPI：真实 SCLK/MOSI 0x5A（CPOL0/CPHA0）RAW 软件解码通过；**示波器 PAR/SPI 硬件解码未验证**（需要 CS/MISO 或并行总线接线） |
| 软件协议解码 | 新增 `scope_software_decode` / CLI `software-decode`；直接从 RAW 采样点解 UART/I2C/SPI，176 项测试通过 |
| 数字测量源/频率计 | 通过：D0 FREQ=999.9999 Hz、PER=1 ms、PDUT=0.5；VPP 不适用；计数器约 1014 Hz |
| 解码事件表 | 通过：PAR 下配置显示/格式/视图/列，DATA 返回 124 字节文本表 |
| MATH 复合运算选项 | 通过：窗口/反相/自动缩放/阈值/FX 源与操作；灵敏度仅逻辑运算、距离仅微分运算生效 |
| 模拟通道 TCAL | 命令可发；该固件写入后回读仍为 0（固件忽略） |
| MATH FILTER | 通过：BPASS、W1/W2 写入；示波器自动调整到有效值 |
| XY 时基/光标 | 通过：XY 模式、四光标位置 100/200/150/250；200 µs/div 下 CH1/CH2 90° 显示稳定圆 |
| 延迟时基 | `DELay:ENABle ON/OFF` 生效；STOP 下 `SCALe/OFFSet` 回读未应用（固件限制） |
| 模拟分段长采集 | 通过：2 帧 × 12k 点 float32 批量下载 |
| 500 帧录制压力 | 通过：500 帧 7.24 s 录制；旧逐帧路径下载 414.8 s |
| 帧下载加速 | 100 帧 × 12k 点 50.4 s（0.504 s/帧）；满 5197 帧实测 45 min 5 s |
| 满容量 5197 帧 | 通过：5197×12000 uint8，5167/5197 帧互异；录制约 70 s（本次 elapsed 69.7 s），下载 45 min 5 s |
| 完整续传 | 通过：20/5197 取消后从第 21 帧续传，44 min 55.8 s 完成，complete=true，4433/5197 帧互异；恢复前新增帧间隔/采样率一致性校验 |
| USB TMC | 文本/波形可用；模拟+数字单块上限 489 点（WORD 244；512 字节包边界）；截图/错误队列不可用；失败后需物理拔插 |
| USB 数字 489 点分块 | 通过：custom/library 两路径一致（480/481/488/489 OK，490 超时）；12,000 点采集按 489 分块约 9 s |
| USB 模拟 489 点分块 | 通过：12k 约 9 s；100k 74 s；120k 88 s；1.2M 275 s；2026-12-10 24M 实测 5477 s（1 GSa/s、24 ms、49,079 个 489 点边界） |
| USB 死机事件 | 2026-12-09：截图超时 + 连续读取后链路卡死；`usb-recover` Disable→Enable 使面板冻结、设备 phantom；断电重启恢复；已禁用该恢复路径 |
| 双源测量 | 通过：1 kHz 下 RDEL 235 µs、RPHA 84.6°、FDEL 265 µs、FPHA 95.4°；10 kHz RPHA 88.2°/RDEL 24.5 µs；100 kHz 86.4°/2.4 µs |
| 任意波 UART | 通过：FY6300 `DDS_WAVE1` 上传、WMW34；10 kHz/711 采样位→115200；示波器解码 55/A5，RAW 自解 4 帧一致；RS232 DATA 触发 TD |
| 任意波 I2C | 通过：CH1=SCL/CH2=SDA，地址字节 0xA0（7-bit 0x50+W）；示波器解码与 RAW 自解均为 0x50/0xA5、ACK 0 |
| 任意波槽位 | CH1 WMW34=槽1、WMW35=槽2；CH2 WFW33=槽1、WFW34=槽2（实测） |
| 发生器 TTL_IO→CH3 | 通过：3.41 Vpp、1 kHz 方波；CH1/CH2 约 5 Vpp |
| USB/LAN 软件切换 | 通过：2026-12-10 Disable-PnpDevice → LAN SCPI；Enable → USB SCPI，双向均正常 |
| HTML viewer / 数字事件流 | 通过：模拟 1.1MB 自包含 HTML；3 通道模拟 537KB；24M 数字采集导出约 13KB（跳变 RLE + 总线 lane）；runs/edges/bus、边沿对比通过 |
| 16 通道数字 | 通过：D8 开启后 12 Mpts / 500 MSa/s，D0/D8 两组各 1000 点 |
| 16 路两组同快照 | 通过：`sources=["D0","D8"]` 各 2000 点，两个 capture 同 group_id；HTML 显示 16 lane |
| 外部信号源 | 建议 CH1 1 kHz 正弦 1 Vpp、CH2 1 kHz 方波、D0 3.3 V 同步；接好后重做截图与双源测量 |
| USB 分块诊断/恢复 | `usb-bench` 可用；`usb-recover` 的 Disable→Enable 会死机，已标注危险，恢复只物理拔插 |
| CLI 完整性 | 78 个子命令；la-status、digital-capture、long-capture、export-html 链路真机抽测通过 |
| 设置恢复复核 | VXI-11 带/不带 TMC 头仍 Parameter error；raw socket 5555 被卡住未复测 |
| DURATION 写 | 写命令接受（source/type/when/lower），参数查询仍超时 |

## 联调结论

- [x] 连接/状态：通过
- [x] 基础控制：通过
- [x] 触发/单次：通过
- [x] 120k/1.2M/24M 全量：通过
- [x] 多通道：通过
- [x] 测量/FFT：通过
- [x] 分析：通过
- [x] 分段长采集（5197 帧）：通过
- [x] 设置保存/恢复：保存通过，恢复实验性

备注：最终公开发布物、验证范围和已知限制见 [release.md](release.md)（v0.2.0，
2026-12-10）；本项目已收口暂停，后续可选事项见该文件。

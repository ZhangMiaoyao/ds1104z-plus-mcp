# SCPI 命令覆盖表

基准文档：`docs/vendor/DS1000Z_ProgrammingGuide_EN.pdf`
（MSO1000Z/DS1000Z Programming Guide，PGA19108-1110，软件 00.04.03.SP2）。
这是 RIGOL 官网当前提供的**最新英文编程手册**（页面标注 2021-10-26），**没有
00.04.05 固件专用新版**。官网中文手册为 PGA19010-1110（2019-05，同一
00.04.03.SP2 软件版本），文档修订号更旧，命令内容与英文版对应。
所有命令语法/范围按最新英文手册核对；页码为手册页眉页码。

真机固件：`00.04.05.SP2`（官方最新 00.04.05 线）。手册落后于固件，以下差异
来自 DS104Z-Plus 真机实测，视为本项目的行为基准：

| 项目 | 真机行为 |
|---|---|
| ASCII `:WAV:DATA?` | 仍带 TMC 头 `#9xxxxxxxxx`，头后紧接第一个电压，需先剥离 |
| VXI-11 波形块 | 约 1 ms 采样缓冲：1 GSa/s→1M 点、500 MSa/s→500k、250 MSa/s→250k；低采样率下限 250k |
| 存储深度 | 触发源通道未显示也占一个通道名额（CH4 显示 + CH1 触发时 24M 被忽略） |
| `ACQuire:MDEPth` | STOP 状态下可能只排队，下一次 RUN/采集才生效 |
| 测量统计 | 需先开 `:MEAS:STAT:DISPLAY` 并启用测量项；首次可能 9.9E37 |
| 频率计 | 切换源后需约 0.6 s 门控，首次可能读到旧值 |
| 设置恢复 | VXI-11 回传 `:SYSTem:SETup` 被拒（Parameter error）；保存正常 |
| Roll/慢扫描 | `1 s/div` 等慢时基 RAW 只返回屏幕速率（约 946 点/100 Sa/s） |
| 数字通道 RAW | 前导 `XINCREMENT` 固定返回 `5e-6`（错误）；真实间隔须用 `1/:ACQuire:SRATe?` |
| `:LA:AUTosort?` | 手册只有设置形式、无查询形式；真机查询超时，不可用于状态回读 |
| LXI 网页 | 可能是静态占位（DS1Z00000001/172.18.8.39/00.04.04.SP4），不可信 |

图例：✅ 已封装为驱动方法 + MCP 工具；🟡 部分封装/仅全局设置；⬜ 未封装（可用 `scope_scpi`）。

## 1. 运行与采集

| 命令组 | 手册页 | 实现 | 说明 |
|---|---|---|---|
| `:RUN` / `:STOP` / `:SINGle` / `:TFORce` / `:AUToscale` / `:CLEar` | 2-2 ~ 2-3 | ✅ | `scope_run/stop/single/force_trigger/autoscale` |
| `:ACQuire:TYPE` | 2-6 | ✅ | NORM/AVER/PEAK/HRES |
| `:ACQuire:AVERages` | 2-4 | ✅ | 2..1024，2 的幂校验 |
| `:ACQuire:MDEPth` | 2-5 | ✅ | AUTO 或按启用通道数校验的离散值 |
| `:ACQuire:SRATe?` | 2-7 | ✅ | 只读 |

## 2. 垂直通道

| 命令组 | 手册页 | 实现 | 说明 |
|---|---|---|---|
| `:CHANnel<n>:DISPlay` | 2-10 | ✅ | |
| `:CHANnel<n>:SCALe` | 2-14 | ✅ | V/div |
| `:CHANnel<n>:RANGe` | 2-12 | ✅ | 与 SCALe 二选一 |
| `:CHANnel<n>:OFFSet` | 2-11 | ✅ | V |
| `:CHANnel<n>:COUPling` | 2-10 | ✅ | AC/DC/GND |
| `:CHANnel<n>:PROBe` | 2-14 | ✅ | 0.01..1000 离散值校验 |
| `:CHANnel<n>:BWLimit` | 2-9 | ✅ | `20M` / `OFF` |
| `:CHANnel<n>:INVert` | 2-11 | ✅ | |
| `:CHANnel<n>:UNITs` | 2-15 | ✅ | VOLT/WATT/AMP/UNKN |
| `:CHANnel<n>:VERNier` | 2-15 | ✅ | 垂直细调 |
| `:CHANnel<n>:TCAL` | 2-13 | 🟡 | 命令可发，但该固件写入后回读仍为 0（固件忽略） |

## 3. 水平时基

| 命令组 | 手册页 | 实现 | 说明 |
|---|---|---|---|
| `:TIMebase:MODE` | 2-157 | ✅ | MAIN/XY/ROLL |
| `:TIMebase[:MAIN]:SCALe` | 2-157 | ✅ | |
| `:TIMebase[:MAIN]:OFFSet` | 2-156 | ✅ | |
| `:TIMebase:DELay:ENABle` | 2-153 | ✅ | |
| `:TIMebase:DELay:SCALe` | 2-155 | ✅ | |
| `:TIMebase:DELay:OFFSet` | 2-154 | ✅ | |

## 4. 触发

| 命令组 | 手册页 | 实现 | 说明 |
|---|---|---|---|
| `:TRIGger:MODE` | 2-158 | ✅ | 可切全部模式 |
| `:TRIGger:COUPling` | 2-159 | ✅ | AC/DC/LFR/HFR |
| `:TRIGger:STATus?` | 2-159 | ✅ | |
| `:TRIGger:SWEep` | 2-159 | ✅ | AUTO/NORM/SING |
| `:TRIGger:HOLDoff` | 2-160 | ✅ | 16ns..10s |
| `:TRIGger:NREJect` | 2-160 | ✅ | |
| `:TRIGger:POSition?` | 2-161 | ✅ | 只读 |
| `:TRIGger:EDGe:SOURce/SLOPe/LEVel` | 2-162 | ✅ | 源含 AC 与 D0..D15（D0 实测触发） |
| `:TRIGger:PULSe:SOURce/WHEN/WIDTh/UWIDth/LWIDth/LEVel` | 2-164 ~ 2-167 | ✅ | 6 种条件 |
| `:TRIGger:SLOPe:SOURce/WHEN/TIME/TUPPer/TLOWer/WINDow/ALEVel/BLEVel` | 2-168 ~ 2-172 | ✅ | 双电平/窗口 |
| `:TRIGger:VIDeo:SOURce/POLarity/MODE/LINE/STANdard/LEVel` | 2-173 ~ 2-175 | ✅ | NTSC/PAL/480P/576P |
| `:TRIGger:PATTern:*` | 2-176 | ✅ | `scope_trigger_params(mode="PATTERN")`；LEVel 查询会超时 |
| `:TRIGger:DURATion:*` | 2-179 | ✅/🟡 | 写命令已实测接受；参数查询在该固件超时，状态查询自动跳过 |
| `:TRIGger:TIMeout:*` | 2-183 | ✅ | 通用工具；选项功能 |
| `:TRIGger:RUNT:*` | 2-185 | ✅ | 通用工具；选项功能 |
| `:TRIGger:WINDows:*` | 2-189 | ✅ | 通用工具；选项功能 |
| `:TRIGger:DELay:*` | 2-192 | ✅ | 通用工具；选项功能 |
| `:TRIGger:SHOLd:*` | 2-196 | ✅ | 通用工具；选项功能 |
| `:TRIGger:NEDGe:*` | 2-199 | ✅ | 通用工具；选项功能 |
| `:TRIGger:RS232/IIC/SPI:*` | 2-201 ~ 2-215 | ✅ | 通用工具；选项功能 |

> 2026-12-07 真机只读探测：除 **DURATION 参数查询超时**、**PATTERN:LEVel 超时**
> 外，RUNT/WINDOW/TIMEOUT/PATTERN/DELAY/SHOLD/NEDGE/RS232/IIC/SPI 的参数查询
> 均有响应，说明命令集存在（部分为选件）。这些模式现已统一由
> `scope_trigger_params` / `scope_trigger_params_status` 封装；
> 固件差异已并入本表。

## 5. 自动测量

| 命令组 | 手册页 | 实现 | 说明 |
|---|---|---|---|
| `:MEASure:ITEM?` | 2-125 | ✅ | 37 项；双源 RDEL/FDEL/RPHA/FPHA |
| `:MEASure:STATistic:ITEM?` | 2-124 | ✅ | MAX/MIN/CURR/AVER/DEV |
| `:MEASure:SOURce` | 2-116 | ✅ | |
| `:MEASure:ADISplay` | 2-118 | ✅ | 全测量 |
| `:MEASure:AMSource` | 2-118 | ✅ | 全测量多源 |
| `:MEASure:SETup:MAX/MID/MIN` | 2-119 ~ 2-120 | ✅ | 10%/50%/90% 阈值 |
| `:MEASure:SETup:PSA/PSB/DSA/DSB` | 2-120 ~ 2-122 | ✅ | 双源 |
| `:MEASure:STATistic:DISPlay/MODE/RESet` | 2-122 ~ 2-123 | ✅（RESet 未单独暴露） | |
| `:MEASure:COUNter:SOURce/VALue?` | 2-116 ~ 2-117 | ✅ | 频率计 |
| `:MEASure:CLEar/RECover` | 2-117 | ✅ | `measurement-config --clear/--recover` |
| `:MEASure:SETup:PSA/PSB` 之外的门控 | — | ⬜ | 本版手册未提供门控区命令 |

> **双源测量实测（2026-12-09）**：RDEL/RPHA/FDEL/FPHA 在 CH1/CH2 双源下均可用
> （235 µs / 84.6° / 265 µs / 95.4°）。该固件**不接受 `RPHA`/`FPHA` 短名**
> （查询会超时），必须发 `RPHase`/`FPHase`；驱动在命令层自动映射，API 仍可用短名。
> 双源查询首次可能 >5 s，驱动超时设为 30 s。
>
> **存储深度**：00.04.05.SP2 只在**采集运行中**接受 `:ACQuire:MDEPth` 修改；
> STOP 状态下写入会被忽略。需要改深度时先 `:RUN`，设完再 `:STOP`。

## 6. MATH / FFT

| 命令组 | 手册页 | 实现 | 说明 |
|---|---|---|---|
| `:MATH:DISPlay` | 2-90 | ✅ | |
| `:MATH:OPERator` | 2-90 | ✅ | 代数/逻辑/FFT/函数/滤波 |
| `:MATH:SOURce1/SOURce2` | 2-91 ~ 2-92 | ✅ | |
| `:MATH:LSOUrce1/LSOUrce2` | 2-92 ~ 2-93 | ✅ | 逻辑运算源 |
| `:MATH:SCALe/OFFSet/INVert` | 2-93 ~ 2-94 | ✅ | |
| `:MATH:FFT:SOURce/WINDow/SPLit/UNIT/HSCale/HCENter/MODE` | 2-95 ~ 2-98 | ✅ | |
| `:MATH:FILTer:*` | 2-99 ~ 2-101 | ✅ | `scope_math_config` 支持 FILTER 类型与 W1/W2 |
| `:MATH:OPTion:*`（运算窗口/阈值/灵敏度/距离/复合运算） | 2-101 ~ 2-106 | ✅ | `scope_math_option_status/config` |

## 7. 显示 / 光标

| 命令组 | 手册页 | 实现 | 说明 |
|---|---|---|---|
| `:DISPlay:DATA?` | 2-63 | ✅ | PNG/BMP/JPEG/TIFF 截图 |
| `:DISPlay:TYPE` | 2-64 | ✅ | VECT/DOTS |
| `:DISPlay:GRADing:TIME` | 2-65 | ✅ | 余晖 MIN..INF |
| `:DISPlay:WBRightness` | 2-65 | ✅ | 0..100 |
| `:DISPlay:GRID` | 2-66 | ✅ | FULL/HALF/NONE |
| `:DISPlay:GBRightness` | 2-66 | ✅ | 0..100 |
| `:DISPlay:CLEar` | 2-62 | ✅ | |
| `:CURSor:MODE` | 2-16 | ✅ | OFF/MAN/TRAC/AUTO/XY |
| `:CURSor:MANual:TYPE/SOURce/TUNit/VUNit/AX/BX/AY/BY` | 2-17 ~ 2-20 | ✅ | 结构化源只支持 CH1–4；MATH/D0–D15 可用 raw SCPI |
| `:CURSor:MANual:AXValue?/AYValue?/BXValue?/BYValue?/XDELta?/IXDELta?/YDELta?` | 2-21 ~ 2-23 | ✅ | |
| `:CURSor:TRACk/AUTO/XY` 详细参数 | 2-24 ~ 2-36 | ✅ | `scope_cursor_track/auto/xy`；XY 需 XY 时基，AUTO 的 AX/BX 只读 |

## 8. 波形读取（核心）

| 命令组 | 手册页 | 实现 | 说明 |
|---|---|---|---|
| `:WAVeform:SOURce` | 2-217 | 🟡 | 命令支持 CH1..4/MATH/D0..D15；结构化模拟采集仅 CH1..4，MATH 无专用 reader |
| `:WAVeform:MODE` | 2-218 | ✅ | NORM/MAX/RAW；RAW 需 STOP |
| `:WAVeform:FORMat` | 2-218 | ✅ | BYTE/WORD/ASCII |
| `:WAVeform:DATA?` | 2-219 | ✅ | 单次上限 250k/125k/15.6k |
| `:WAVeform:XINCrement?` / `XORigin?` / `XREFerence?` | 2-222 ~ 2-223 | ✅（经 PREamble） | |
| `:WAVeform:YINCrement?` / `YORigin?` / `YREFerence?` | 2-223 ~ 2-224 | ✅（经 PREamble） | |
| `:WAVeform:STARt/STOP` | 2-224 ~ 2-225 | ✅ | 1 基、含端点 |
| `:WAVeform:PREamble?` | 2-226 | ✅ | 10 字段 |

## 9. 系统 / IEEE-488.2

| 命令组 | 手册页 | 实现 | 说明 |
|---|---|---|---|
| `*IDN?` | 2-80 | ✅ | 启动/连接时缓存 |
| `*CLS` | 2-79 | ✅ | `clear_status`（未单独工具） |
| `*ESR?` / `*STB?` / `*OPC?` / `*TST?` | 2-79 ~ 2-81 | ✅ | `scope_system_status` / `scope_self_test` |
| `:SYSTem:ERRor?` | 2-145 | ✅ | `scope_error_queue` |
| `:SYSTem:PON/RAM/GAM/LOCKed/AUToscale/BEEPer/LANGuage` | 2-144 ~ 2-146 | 🟡 | 多数 setter 未结构化，可用 `scope_scpi` |
| `:SYSTem:SETup?` / `:SYSTem:SETup <stream>` | 2-147 | 🟡 | 保存 ✅；恢复 ❌（VXI-11 Parameter error，raw socket 未复测） |
| `:SYSTem:OPTion:INSTall/UNINSTall` | 2-146 | ⬜ | raw SCPI（授权操作） |

## 10. 逻辑分析仪（LA / 数字通道）

2026-12-07 晚真机实测（RPL1116 探头 + MSO 升级）：

| 命令组 | 手册页 | 实现 | 说明 |
|---|---|---|---|
| `:LA:STATe` | 2-87 | ✅ | `scope_la_config(state=...)` |
| `:LA:SIZE` | 2-86 | ✅ | SMAL/LARG，LARG 最多 8 路 |
| `:LA:ACTive` | 2-82 | ✅ | D0..D15 / GROUP1..4 / NONE |
| `:LA:AUTosort` | 2-83 | ✅（只写） | **无查询形式**，真机 `?` 超时 |
| `:LA:DIGital<n>:DISPlay/LABel/POSition` | 2-83 ~ 2-84 | ✅ | `scope_digital_channel_config` |
| `:LA:DISPlay` | 2-85 | 🟡 | 可用 raw SCPI；按 POD 开关有 `:LA:POD<n>:DISPlay` |
| `:LA:POD<n>:DISPlay/THReshold` | 2-86 | ✅（THReshold）/ 🟡（DISPlay） | `scope_la_config` |
| `:LA:TCALibrate` | 2-88 | ✅ | -100..100 ns |
| 数字 RAW 波形 | 2-217 ~ 2-221 | ✅ | `scope_digital_capture`；24M 全量实测约 59 s；16ch 下 12M/500MSa/s 已验证 |
| 数字触发源 `D0..D15` | 2-162 等 | ✅ | EDGE 模式 D0 实测触发正常 |
| 数字测量源/频率计 | 2-116 | ✅ | `scope_measure`/`scope_measure_statistics`/`scope_frequency_counter` 支持 D0..D15 |
| `:DECoder<n>:*` | 2-37 ~ 2-76 | ✅（命令封装） | `scope_decoder_config/status`；UART/IIC 硬件解码已真机验证（IIC 与 RAW 软件解码对照）；**PAR/SPI 硬件解码未验证**；阈值目前只有 AUTO |
| `:ETABle<n>:*` | 2-77 ~ 2-78 | ✅ | `scope_event_table_status/config/data` |

## 11. MASK（通过/失败模板测试）

| 命令组 | 手册页 | 实现 | 说明 |
|---|---|---|---|
| `:MASK:ENABle/SOURce/OPERate` | 2-107 ~ 2-108 | ✅ | `scope_mask_config` |
| `:MASK:MDISplay/SOOutput/OUTPut` | 2-109 ~ 2-110 | ✅ | 统计显示、失败停止、蜂鸣 |
| `:MASK:X/Y` | 2-110 | ✅ | X 0.02..4 step 0.02；Y 0.04..5.12 step 0.04 |
| `:MASK:CREate/RESet` | 2-110 ~ 2-111 | ✅ | 创建模板/清零计数 |
| `:MASK:PASSed?/FAILed?/TOTal?` | 2-111 | ✅ | 真机实测 passed/failed/total |

> MASK 在 XY/ROLL、≥200 ms/div 慢扫描、波形录制期间无效；驱动会提前校验。

## 12. REFerence（参考波形）

| 命令组 | 手册页 | 实现 | 说明 |
|---|---|---|---|
| `:REFerence:DISPlay` | 2-126 | ✅ | 全局显示 |
| `:REFerence<n>:ENABle/SOURce/VSCale/VOFFset` | 2-126 ~ 2-128 | ✅ | 1..10 号；源支持 CH1–4/MATH/D0–D15 |
| `:REFerence<n>:RESet/SAVe/CURRent/COLor` | 2-128 ~ 2-129 | ✅ | 保存、复位、颜色（GRAY/GREEN/LBLUE/MAGENTA/ORANGE） |

## 13. 波形录制 / 回放

| 命令组 | 手册页 | 实现 | 说明 |
|---|---|---|---|
| `:FUNCtion:WRECord:*` | 2-71 ~ 2-73 | ✅ | 帧数/间隔/提示音/开关/启停；要求 YT 且 <200 ms/div |
| `:FUNCtion:WREPlay:*` | 2-74 ~ 2-78 | ✅ | 起止帧/间隔/单次循环/方向/播放/当前帧 |
| 录制帧 RAW 读取 | — | ✅ | `scope_read_recorded_frame`；回放时必须保持 REC 使能 |
| 分段长采集 | — | ✅ | `scope_long_capture_start/download`：批量下载为 frames.npy（帧×点） |

> FMAX 约 62 Mpts 总容量：12k→5197 帧、120k→523、1.2M→52、24M→2。
> 帧间隔受采集开销限制，实测约 7.9 ms/帧；LA 开启时存储深度修改会被忽略，
> 需要先关 LA 设深度再开 LA。

## 14. 未封装的功能域

以下与“采全点”主流程无关，保留 `scope_scpi` 作为逃生口：

- `[:SOURce]` / `[:TRACe]` 内置信号源（仅 -S 型号）
- `:STORage:IMAGe:*` 存储到 USB（截图走 `:DISP:DATA?`）
- `:CALibrate:*` 自校准

## 校验记录

- 手册：PGA19108-1110（2015-12），软件 00.04.03.SP2
- 单次波形上限：2-219 表格
- 前导 10 字段：2-226
- 存储深度/通道数：2-5
- 触发模式回读值：2-158
- 带宽限制参数：2-9
- 测量项 37 个：2-112 ~ 2-115、2-124 ~ 2-125

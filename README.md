# 环队（ringfifo）观测台

同步环形 FIFO：写口入队 / 读口出队 / 满空与水位；**几乎满线、几乎空线支持运行时改线**，
全链路（RTL 比较 → 波迹 → 队册 → 水位牌 → 导出 → 演阵 → 综合门）同轮同票自洽。

## 改线语义（红绿两态）

| 阶段 | 动作 | 比较结果按谁走 |
| --- | --- | --- |
| 红单待生效 | `POST /api/config/request` 只登记请求 | 仍按已生效旧线，半拍都不混 |
| 绿单已生效 | 下轮仿真空态 `cfg_valid` 原子装载后转绿 | 按新线；波迹装载拍起恒为新线 |

- 合法区间：`0 ≤ 几乎空线 < 几乎满线 ≤ 深度`，越界或 `ae >= af` 返回 400。
- 装载只在空态发生（测试台 `do_load` 强制 `empty`），装载脉冲与指针同沿、各自独立锁存。
- 每轮仿真都是全新 iverilog 进程，后端会把「红单 + 非缺省绿单」全部以 plusarg
  重新装载进硬件，故多轮之间绿线持续保持，票号每轮递增且贯穿四视图。
- 三实例（R08/R16/R32）各持独立线值寄存器，`cfg_id` 选中才装载，邻档不串。

## 目录

- `rtl/ring_fifo.v`：阈值寄存器 `af_line_r/ae_line_r` + 回读 `af_line/ae_line`，比较只认寄存器。
- `rtl/ring_fifo_top.v`：三实例封装，`cfg_valid/cfg_id/cfg_af/cfg_ae` 装载口，`active_af/active_ae` 回读。
- `tb/tb_ring_fifo.v`：plusarg 驱动（`af8/ae8/af16/ae16/af32/ae32/ticket`），
  内置 Verilog 影子模型逐拍对拍；打印 `ROW`（含 `afl/ael` 线值）、`EDGE`（置灭沿）、
  `CREQ`（红单）、`CLOAD`（绿单装载，含旧线→新线）、`TICKET`。
- `backend/app/config_store.py`：红绿状态机、合法性、票号、沿革（红绿同票号、时间戳可分）。
- `backend/app/workspace.py`：跑仿真/综合；Python 影子模型 `_shadow_verify` 独立重放，
  不轻信测试台自检；装载成功且双绿才把红单转绿。
- `backend/app/main.py`：接口与六门（进程异常 / 仿真对拍 / 线值同票 / 锁存告警 / 仿真耗时 / 综合耗时）。
- `backend/tests/`：两条验收路径、半满保持、邻档隔离、红绿时间戳、变异负例、门闩与计数。

## 接口

| 方法 路径 | 说明 |
| --- | --- |
| `POST /api/config/request` | 登记红单 `{实例, 几乎满线, 几乎空线}` |
| `GET  /api/config` | 已生效 / 待生效 / 沿革 / 当前票号 |
| `GET  /api/catalog` | 队册：每实例已生效绿线、待生效红单 |
| `POST /api/sim/run` | 仿真（自动转绿），返回波迹、置灭沿、装载事件、影子复核 |
| `GET  /api/wave` | 波迹（逐拍线值列即接口比较口径） |
| `GET  /api/level` | 水位牌末态（含末态线值与票号） |
| `POST /api/synth/run` | yosys 综合，锁存计数须为 0 |
| `GET  /api/export/summary` | 摘要导出，含装载前后 `旧/新 →` 勾稽与红绿沿革条数 |
| `POST /api/drill/run[-all]` | 演阵核对 |

## 验收

```bash
cd backend
python -m pytest tests/ -q          # 15 项，含两条端到端路径与两个变异负例
```

关键不变量（均有测试守护）：

1. 比较结果必须跟**已生效**配置线值一致；未生效前全程旧线，无半拍新旧混比。
2. 队册廊线值、波迹置灭沿线值、水位牌末态线、导出生效线四者同轮同票。
3. 只改展示不改比较（变异 RTL 或变异波迹）必被测试台/影子模型/线值同票门判红，红单不得假转绿。
4. 装载前后线值在导出里以 `旧/新 →` 勾稽；红绿沿革时间戳可分。
5. 邻档装载互不串改；机况异常计数为 0；单次耗时不破预算；每轮仿真/综合/演阵计数递增。

## 本地无 root 的工具链

容器（`backend/Dockerfile`）内 `apt install iverilog yosys` 即可。
本机若没有 root，可把 bookworm 的 deb 解包到用户目录，并用 `-B/-M` 指向 ivl 模块目录；
`workspace.py` 会自动探测该目录，探测不到则走系统默认路径，容器内行为不变。

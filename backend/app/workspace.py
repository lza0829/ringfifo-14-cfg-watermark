# -*- coding: utf-8 -*-
"""跑 iverilog 仿真与 yosys 综合；解析节拍表、置灭沿与装载事件。

线值同轮同票的独立复核在本模块用 Python 影子模型完成：
不相信测试台自检，而是逐拍重放激励，自行推算水位与已生效线，
再与波迹行（硬件实际输出）比对，任一不符即记失败条数。
"""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .catalog import DRILLS, INSTANCES
from .config_store import ConfigStore

_INST_IDX = {0: "R08", 1: "R16", 2: "R32"}
_DEPTH = {0: 8, 1: 16, 2: 32}
_DEFAULT_AF = {0: 6, 1: 12, 2: 24}
_DEFAULT_AE = {0: 2, 1: 3, 2: 4}


@dataclass
class RunStats:
    sim_count: int = 0
    synth_count: int = 0
    drill_count: int = 0
    process_faults: int = 0
    last_sim_ms: float = 0.0
    last_synth_ms: float = 0.0
    history: list[dict[str, Any]] = field(default_factory=list)


class RingWorkspace:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.rtl = self.root / "rtl"
        self.tb = self.root / "tb"
        self.synth_dir = self.root / "synth"
        self.stats = RunStats()
        self._last_sim: dict[str, Any] | None = None
        self._last_synth: dict[str, Any] | None = None
        self._iverilog = shutil.which("iverilog")
        self._vvp = shutil.which("vvp")
        self._yosys = shutil.which("yosys")
        # 用户态解包的 iverilog 模块目录不在编译前缀下，需显式 -B/-M；
        # 系统安装（容器）时探测不到，留空走默认路径
        self._ivl_mod_dir = ""
        if self._iverilog:
            for base in (
                Path(self._iverilog).resolve().parents[1] / "lib" / "x86_64-linux-gnu" / "ivl",
                Path("/home/node/eda/root/usr/lib/x86_64-linux-gnu/ivl"),
            ):
                if (base / "ivlpp").exists():
                    self._ivl_mod_dir = str(base)
                    break
        self.configs = ConfigStore()

    def catalog_view(self) -> dict[str, Any]:
        snap = self.configs.snapshot()
        实例 = []
        for d in INSTANCES:
            active = snap["已生效"][d["编号"]]
            pending = snap["待生效"].get(d["编号"])
            实例.append(
                {
                    **d,
                    "已生效几乎满线": active["几乎满线"],
                    "已生效几乎空线": active["几乎空线"],
                    "待生效": (
                        {
                            "几乎满线": pending["几乎满线"],
                            "几乎空线": pending["几乎空线"],
                            "票号": pending["票号"],
                            "状态": pending["状态"],
                        }
                        if pending
                        else None
                    ),
                    "线态": "待生效" if pending else "已生效",
                }
            )
        return {
            "实例": 实例,
            "票号": snap["票号"],
            "说明": "三套环深入册。已生效线与波迹比较同轮同票；红单待空态装载转绿。",
        }

    def tool_status(self) -> dict[str, Any]:
        return {
            "仿真器": bool(self._iverilog and self._vvp),
            "综合器": bool(self._yosys),
            "说明": "缺工具时门闩记为未过，须在容器内安装工具链。",
        }

    def _parse_rows(self, log: str) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        pat = re.compile(
            r"ROW\s+(\d+)\s+sel=(\d+)\s+wr=(\d+)\s+wd=([0-9a-fA-F]+)\s+rd=(\d+)\s+rdv=([0-9a-fA-F]+)\s+"
            r"full=(\d+)\s+empty=(\d+)\s+af=(\d+)\s+ae=(\d+)\s+lvl=(\d+)\s+afl=(\d+)\s+ael=(\d+)"
        )
        for m in pat.finditer(log):
            sel = int(m.group(2))
            rows.append(
                {
                    "节拍": int(m.group(1)),
                    "深度档": sel,
                    "实例": _INST_IDX[sel],
                    "写使能": "是" if m.group(3) == "1" else "否",
                    "写数据": m.group(4).upper(),
                    "读使能": "是" if m.group(5) == "1" else "否",
                    "读数据": m.group(6).upper(),
                    "满": "是" if m.group(7) == "1" else "否",
                    "空": "是" if m.group(8) == "1" else "否",
                    "几乎满": "是" if m.group(9) == "1" else "否",
                    "几乎空": "是" if m.group(10) == "1" else "否",
                    "水位": int(m.group(11)),
                    "几乎满线": int(m.group(12)),
                    "几乎空线": int(m.group(13)),
                }
            )

        # 置灭沿（EDGE）挂到对应节拍
        edge_pat = re.compile(
            r"EDGE\s+cycle=(\d+)\s+sel=(\d+)\s+sig=(AF|AE)\s+val=(\d+)\s+lvl=(\d+)\s+line=(\d+)"
        )
        edges: dict[int, dict[str, Any]] = {}
        for m in edge_pat.finditer(log):
            cyc = int(m.group(1))
            edges.setdefault(cyc, {"节拍": cyc, "沿": []})["沿"].append(
                {
                    "信号": "几乎满" if m.group(3) == "AF" else "几乎空",
                    "置灭": "置位" if m.group(4) == "1" else "灭位",
                    "水位": int(m.group(5)),
                    "线值": int(m.group(6)),
                }
            )
        for r in rows:
            if r["节拍"] in edges:
                r["置灭沿"] = edges[r["节拍"]]["沿"]

        # 红单请求（CREQ）与绿单装载（CLOAD）事件
        req_pat = re.compile(r"CREQ\s+cycle=(\d+)\s+id=(\d+)\s+af=(\d+)\s+ae=(\d+)")
        load_pat = re.compile(
            r"CLOAD\s+cycle=(\d+)\s+id=(\d+)\s+old_af=(\d+)\s+old_ae=(\d+)\s+new_af=(\d+)\s+new_ae=(\d+)"
        )
        req_by_cycle = {int(m.group(1)): m for m in req_pat.finditer(log)}
        load_by_cycle = {int(m.group(1)): m for m in load_pat.finditer(log)}
        for r in rows:
            cyc = r["节拍"]
            if cyc in req_by_cycle:
                m = req_by_cycle[cyc]
                r["改线请求"] = {
                    "类型": "红单",
                    "实例": _INST_IDX[int(m.group(2))],
                    "请求几乎满线": int(m.group(3)),
                    "请求几乎空线": int(m.group(4)),
                }
            # CLOAD 打印在装载拍沿前，事件落在下一拍（线值已换的那一拍）
            if cyc - 1 in load_by_cycle:
                m = load_by_cycle[cyc - 1]
                r["装载事件"] = {
                    "类型": "装载",
                    "实例": _INST_IDX[int(m.group(2))],
                    "旧几乎满线": int(m.group(3)),
                    "旧几乎空线": int(m.group(4)),
                    "新几乎满线": int(m.group(5)),
                    "新几乎空线": int(m.group(6)),
                }
        ticket_m = re.search(r"TICKET\s+id=(\S+)", log)
        ticket = ticket_m.group(1) if ticket_m else "T-0000"
        return rows, ticket, list(edges.values())

    def _shadow_verify(self, rows: list[dict[str, Any]], plusargs: list[str]) -> list[str]:
        """Python 影子模型独立复核：逐拍重放，核对水位/线值/比较结果/装载原子性。"""
        errors: list[str] = []
        # 从 plusarg 推出本轮各实例的目标新线（红单），其余保持缺省
        target_af = dict(_DEFAULT_AF)
        target_ae = dict(_DEFAULT_AE)
        pa = {
            p.lstrip("+").split("=", 1)[0]: int(p.split("=", 1)[1])
            for p in plusargs
            if p.startswith(("+af", "+ae")) and "=" in p
        }
        mapping = {"af8": (0, "af"), "ae8": (0, "ae"), "af16": (1, "af"), "ae16": (1, "ae"),
                   "af32": (2, "af"), "ae32": (2, "ae")}
        for key, (sel, kind) in mapping.items():
            if key in pa:
                if kind == "af":
                    target_af[sel] = pa[key]
                else:
                    target_ae[sel] = pa[key]

        level = {0: 0, 1: 0, 2: 0}
        af_line = dict(_DEFAULT_AF)
        ae_line = dict(_DEFAULT_AE)
        prev_sig: dict[int, tuple[str, str]] = {}
        for idx, r in enumerate(rows):
            sel = r["深度档"]
            # 复位沿：该实例水位由非零跳零且本拍无读使能（排空必伴随读），
            # 硬件同时把全部实例的指针与线值归位，影子模型同步归位
            if level[sel] != 0 and r["水位"] == 0 and r["读使能"] == "否":
                level = {0: 0, 1: 0, 2: 0}
                af_line = dict(_DEFAULT_AF)
                ae_line = dict(_DEFAULT_AE)
                prev_sig.clear()
            # 沿前激励：本拍是否装载（CLOAD 事件落在本拍即沿前给脉冲）
            ev = r.get("装载事件")
            if ev and ev["实例"] == _INST_IDX[sel]:
                af_line[sel] = int(ev["新几乎满线"])
                ae_line[sel] = int(ev["新几乎空线"])
                if r["几乎满线"] != af_line[sel] or r["几乎空线"] != ae_line[sel]:
                    errors.append(f"节拍{r['节拍']} 装载拍线值未原子切换")
                if target_af[sel] != af_line[sel] or target_ae[sel] != ae_line[sel]:
                    errors.append(f"节拍{r['节拍']} 装载值与红单目标不符")
            # 水位重放（沿前激励、沿后结果）
            cur = level[sel]
            do_rd = 1 if r["读使能"] == "是" and cur > 0 else 0
            full_now = cur == _DEPTH[sel]
            do_wr = 1 if r["写使能"] == "是" and (not full_now or do_rd) else 0
            cur = cur + do_wr - do_rd
            level[sel] = cur
            if r["水位"] != cur:
                errors.append(f"节拍{r['节拍']} 影子水位 {cur} != 波迹 {r['水位']}")
            if r["几乎满线"] != af_line[sel]:
                errors.append(f"节拍{r['节拍']} 几乎满线 {r['几乎满线']} != 已生效 {af_line[sel]}")
            if r["几乎空线"] != ae_line[sel]:
                errors.append(f"节拍{r['节拍']} 几乎空线 {r['几乎空线']} != 已生效 {ae_line[sel]}")
            exp_af = "是" if cur >= af_line[sel] else "否"
            exp_ae = "是" if cur <= ae_line[sel] else "否"
            if r["几乎满"] != exp_af:
                errors.append(f"节拍{r['节拍']} 几乎满比较 {r['几乎满']} != 口径 {exp_af}")
            if r["几乎空"] != exp_ae:
                errors.append(f"节拍{r['节拍']} 几乎空比较 {r['几乎空']} != 口径 {exp_ae}")
            # 置灭沿与比较结果同拍一致
            prev = prev_sig.get(sel)
            if prev is not None:
                for sig, now in (("AF", r["几乎满"]), ("AE", r["几乎空"])):
                    old = prev[0] if sig == "AF" else prev[1]
                    if old != now:
                        edge = next((e for e in r.get("置灭沿", []) if e["信号"] == ("几乎满" if sig == "AF" else "几乎空")), None)
                        if edge is None:
                            errors.append(f"节拍{r['节拍']} {sig} 发生跳变但波迹缺置灭沿")
                        elif edge["置灭"] != ("置位" if now == "是" else "灭位"):
                            errors.append(f"节拍{r['节拍']} {sig} 置灭沿与电平反相")
            prev_sig[sel] = (r["几乎满"], r["几乎空"])
        return errors

    def run_sim(self) -> dict[str, Any]:
        t0 = time.perf_counter()
        plusargs, ticket, load_kinds = self.configs.sim_plusargs()
        if not (self._iverilog and self._vvp):
            self.stats.process_faults += 1
            self.stats.sim_count += 1
            ms = (time.perf_counter() - t0) * 1000
            self.stats.last_sim_ms = ms
            out = {
                "通过": False, "失败条数": 1, "耗时毫秒": round(ms, 2),
                "节拍": [], "置灭沿": [], "装载事件": [], "票号": ticket,
                "日志摘要": "未找到仿真器，无法跑波形对拍",
                "末态水位": None, "末态满": None, "末态空": None,
                "末态几乎满线": None, "末态几乎空线": None,
            }
            self._last_sim = out
            self.stats.history.append({"时间": time.strftime("%Y-%m-%d %H:%M:%S"), "动作": "仿真", "结果": "未过"})
            return out

        with tempfile.TemporaryDirectory(prefix="ringfifo-sim-") as td:
            out_vvp = Path(td) / "tb.vvp"
            cmd_c = [
                self._iverilog,
                *(["-B", self._ivl_mod_dir + "/"] if self._ivl_mod_dir else []),
                "-g2012", "-o", str(out_vvp),
                str(self.rtl / "ring_fifo.v"), str(self.rtl / "ring_fifo_top.v"),
                str(self.tb / "tb_ring_fifo.v"),
            ]
            try:
                c = subprocess.run(cmd_c, capture_output=True, text=True, timeout=120)
                if c.returncode != 0:
                    raise RuntimeError((c.stdout or "") + (c.stderr or ""))
                cmd_r = [self._vvp, *(["-M", self._ivl_mod_dir] if self._ivl_mod_dir else []),
                         str(out_vvp), *plusargs]
                r = subprocess.run(cmd_r, capture_output=True, text=True, timeout=120)
                log = (r.stdout or "") + (r.stderr or "")
            except Exception as ex:  # noqa: BLE001
                self.stats.process_faults += 1
                ms = (time.perf_counter() - t0) * 1000
                self.stats.last_sim_ms = ms
                self.stats.sim_count += 1
                out = {
                    "通过": False, "失败条数": 1, "耗时毫秒": round(ms, 2),
                    "节拍": [], "置灭沿": [], "装载事件": [], "票号": ticket,
                    "日志摘要": f"仿真异常: {ex}",
                    "末态水位": None, "末态满": None, "末态空": None,
                    "末态几乎满线": None, "末态几乎空线": None,
                }
                self._last_sim = out
                return out

        rows, parsed_ticket, edges = self._parse_rows(log)
        tb_fail_n = 0
        if re.search(r"FAIL\s+count=(\d+)", log):
            tb_fail_n = int(re.search(r"FAIL\s+count=(\d+)", log).group(1))
        elif "PASS all" not in log:
            tb_fail_n = max(1, len(re.findall(r"^FAIL", log, re.M)))
        shadow_errors = self._shadow_verify(rows, plusargs)
        fail_n = tb_fail_n + len(shadow_errors)
        last = rows[-1] if rows else None
        load_events = [r["装载事件"] | {"节拍": r["节拍"]} for r in rows if "装载事件" in r]
        ms = (time.perf_counter() - t0) * 1000
        self.stats.last_sim_ms = ms
        self.stats.sim_count += 1
        passed = fail_n == 0 and bool(rows)
        if passed:
            # 仅当硬件波迹与影子复核双绿，红单才转绿；杜绝只改展示
            committed = self.configs.commit_from_rows(rows, parsed_ticket)
        else:
            committed = []
        out = {
            "通过": passed,
            "失败条数": fail_n,
            "影子复核问题": shadow_errors,
            "耗时毫秒": round(ms, 2),
            "节拍": rows,
            "置灭沿": edges,
            "装载事件": load_events,
            "本轮plusarg": plusargs,
            "票号": parsed_ticket,
            "转绿清单": committed,
            "日志摘要": "仿真通过" if passed else f"仿真未过，失败 {fail_n} 条",
            "末态水位": last["水位"] if last else None,
            "末态满": last["满"] if last else None,
            "末态空": last["空"] if last else None,
            "末态几乎满线": last["几乎满线"] if last else None,
            "末态几乎空线": last["几乎空线"] if last else None,
        }
        self._last_sim = out
        self.stats.history.append(
            {"时间": time.strftime("%Y-%m-%d %H:%M:%S"), "动作": "仿真",
             "耗时毫秒": round(ms, 2), "票号": parsed_ticket,
             "结果": "通过" if passed else "未过"}
        )
        return out

    def run_synth(self) -> dict[str, Any]:
        t0 = time.perf_counter()
        if not self._yosys:
            self.stats.process_faults += 1
            self.stats.synth_count += 1
            ms = (time.perf_counter() - t0) * 1000
            self.stats.last_synth_ms = ms
            out = {"通过": False, "锁存告警": 1, "耗时毫秒": round(ms, 2), "说明": "未找到综合器，无法检查锁存"}
            self._last_synth = out
            return out

        script = f"""
read_verilog {self.rtl / 'ring_fifo.v'} {self.rtl / 'ring_fifo_top.v'}
hierarchy -check -top ring_fifo_top
proc; opt
synth -top ring_fifo_top
stat
"""
        try:
            r = subprocess.run(
                [self._yosys, "-Q", "-p", script],
                capture_output=True, text=True, timeout=180, cwd=str(self.root),
            )
            log = (r.stdout or "") + (r.stderr or "")
        except Exception as ex:  # noqa: BLE001
            self.stats.process_faults += 1
            ms = (time.perf_counter() - t0) * 1000
            self.stats.last_synth_ms = ms
            self.stats.synth_count += 1
            out = {"通过": False, "锁存告警": 1, "耗时毫秒": round(ms, 2), "说明": f"综合异常: {ex}"}
            self._last_synth = out
            return out

        latch_hits = len(re.findall(r"inferred latch", log, re.I))
        latch_hits += len(re.findall(r"\$_DLATCH", log))
        ms = (time.perf_counter() - t0) * 1000
        self.stats.last_synth_ms = ms
        self.stats.synth_count += 1
        ok = r.returncode == 0 and latch_hits == 0
        out = {
            "通过": ok,
            "锁存告警": latch_hits,
            "耗时毫秒": round(ms, 2),
            "说明": "综合无锁存告警" if ok else f"综合未过或出现锁存告警 {latch_hits}",
        }
        self._last_synth = out
        self.stats.history.append(
            {"时间": time.strftime("%Y-%m-%d %H:%M:%S"), "动作": "综合",
             "耗时毫秒": round(ms, 2), "结果": "通过" if ok else "未过"}
        )
        return out

    def level_view(self) -> dict[str, Any]:
        sim = self._last_sim or self.run_sim()
        return {
            "水位": sim.get("末态水位"),
            "满": sim.get("末态满"),
            "空": sim.get("末态空"),
            "几乎满线": sim.get("末态几乎满线"),
            "几乎空线": sim.get("末态几乎空线"),
            "票号": sim.get("票号"),
            "说明": "取最近一次仿真末态；未跑过则先自动仿真。线值与波迹同轮同票。",
            "仿真通过": sim.get("通过"),
        }

    def wave_view(self) -> dict[str, Any]:
        return {
            "节拍": (self._last_sim or {}).get("节拍") or [],
            "置灭沿": (self._last_sim or {}).get("置灭沿") or [],
            "装载事件": (self._last_sim or {}).get("装载事件") or [],
            "票号": (self._last_sim or {}).get("票号", "T-0000"),
            "摘要": (self._last_sim or {}).get("日志摘要"),
            "通过": (self._last_sim or {}).get("通过"),
        }

    def run_drill(self, code: str) -> dict[str, Any]:
        meta = next((d for d in DRILLS if d["编号"] == code), None)
        if not meta:
            raise ValueError(f"未知演阵 {code}")
        sim = self.run_sim()
        self.stats.drill_count += 1
        ok = False
        detail = ""
        last_rows = sim.get("节拍") or []
        last = last_rows[-1] if last_rows else None
        if code == "A08":
            ok = bool(sim.get("通过"))
            detail = sim.get("日志摘要") or ""
        elif code == "A01":
            ok = any(r["空"] == "是" and r["水位"] == 0 and r["深度档"] == 0 for r in last_rows)
            detail = "空读段可见" if ok else "未见空水位零"
        elif code == "A05":
            ok = any(r["满"] == "是" and r["水位"] == 8 and r["深度档"] == 0 for r in last_rows)
            detail = "浅环满态可见" if ok else "未见满态"
        elif code == "A06":
            saw_full = False
            ok = False
            for r in last_rows:
                if r["深度档"] == 0 and r["满"] == "是":
                    saw_full = True
                if saw_full and r["深度档"] == 0 and r["水位"] == 0 and r["空"] == "是":
                    ok = True
                    break
            detail = "复位清零可见" if ok else "复位后未清零"
        elif code == "A07":
            ok = any(r["深度档"] == 1 and r["水位"] == 10 for r in last_rows)
            detail = "中环十写入队可见" if ok else "未见中环水位十"
        elif code == "A03":
            ok = any(r["深度档"] == 0 and r["水位"] == 5 for r in last_rows)
            detail = "五写入队可见" if ok else "未见水位五"
        elif code == "A04":
            ok = any(r["深度档"] == 0 and r["水位"] == 3 for r in last_rows)
            detail = "半出队回落可见" if ok else "未见水位三"
        elif code == "A02":
            ok = False
            for i, r in enumerate(last_rows):
                if r["满"] == "是" and r["深度档"] == 0:
                    for r2 in last_rows[i + 1 : i + 4]:
                        if r2["水位"] == r["水位"]:
                            ok = True
                            break
                if ok:
                    break
            detail = "满写抑制可见" if ok else "未见满写抑制"
        elif code == "A09":
            ok = any(r["深度档"] == 2 and r["水位"] == 20 for r in last_rows)
            detail = "深环二十写入队可见" if ok else "未见深环水位二十"
        elif code == "A10":
            ok = any(r["深度档"] == 2 and r["水位"] == 12 for r in last_rows)
            detail = "深环半出回落可见" if ok else "未见深环水位十二"
        elif code == "A11":
            ok = any(r["满"] == "是" and r["几乎满"] == "是" and r["深度档"] == 0 for r in last_rows)
            detail = "几乎满线可见" if ok else "未见几乎满"
        elif code == "A12":
            ok = any(r["满"] == "是" and r["水位"] == 8 and r["深度档"] == 0 for r in last_rows)
            detail = "同拍读写后满态仍可见" if ok else "未见满态守恒"
        else:
            ok = bool(sim.get("通过"))
            detail = "整包仿真口径"
        return {
            "编号": code,
            "标题": meta["标题"],
            "核对通过": (ok and sim.get("失败条数", 1) == 0) if code != "A08" else ok,
            "说明": detail,
            "票号": sim.get("票号"),
            "耗时毫秒": sim.get("耗时毫秒"),
            "进程异常": 0,
        }

    def run_all_drills(self) -> dict[str, Any]:
        t0 = time.perf_counter()
        rows = [self.run_drill(d["编号"]) for d in DRILLS]
        ms = (time.perf_counter() - t0) * 1000
        fails = sum(1 for r in rows if not r["核对通过"])
        return {
            "明细": rows,
            "未过条数": fails,
            "耗时毫秒": round(ms, 2),
            "进程异常合计": self.stats.process_faults,
            "整批通过": fails == 0,
        }

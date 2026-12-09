# -*- coding: utf-8 -*-
"""改线配置库：待生效（红）/ 已生效（绿）状态机与沿革。

语义：
- 改线请求只写「待生效」红单，绝不触碰已生效线，比较结果仍按旧线；
- 仿真把红单在空态装载后转「已生效」绿单，装载前后两条沿革均留痕、时间戳可分；
- 每个实例独立持单，邻档不串；票号单调递增，同轮四视图（队册/波迹/水位牌/导出）同票。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from threading import Lock
from typing import Any

from .catalog import INSTANCES


def _meta(inst_id: str) -> dict[str, Any]:
    m = next((d for d in INSTANCES if d["编号"] == inst_id), None)
    if m is None:
        raise ValueError(f"未知实例 {inst_id}")
    return m


class ConfigStore:
    def __init__(self) -> None:
        self._lock = Lock()
        self._ticket_seq = 0
        # 已生效绿线：复位缺省线即初始绿单
        self._active: dict[str, dict[str, int]] = {
            d["编号"]: {"几乎满线": d["几乎满线"], "几乎空线": d["几乎空线"]} for d in INSTANCES
        }
        # 待生效红单：每实例至多一张
        self._pending: dict[str, dict[str, Any]] = {}
        # 沿革（红/绿全留痕）
        self._history: list[dict[str, Any]] = []
        for d in INSTANCES:
            self._history.append(
                {
                    "票号": 0,
                    "实例": d["编号"],
                    "阶段": "初始绿单",
                    "几乎满线": d["几乎满线"],
                    "几乎空线": d["几乎空线"],
                    "时间戳": time.strftime("%Y-%m-%d %H:%M:%S"),
                }
            )

    def validate(self, inst_id: str, af: int, ae: int) -> None:
        m = _meta(inst_id)
        depth = int(m["深度"])
        if not isinstance(af, int) or not isinstance(ae, int):
            raise ValueError("线值须为整数")
        if af < 0 or ae < 0 or af > depth or ae > depth:
            raise ValueError(f"线值越界：须落在 0..{depth}")
        if ae >= af:
            raise ValueError("几乎空线须严格小于几乎满线")

    def request(self, inst_id: str, af: int, ae: int) -> dict[str, Any]:
        """红单：登记待生效请求，不改已生效线。"""
        self.validate(inst_id, af, ae)
        with self._lock:
            self._ticket_seq += 1
            ticket = self._ticket_seq
            ts = time.strftime("%Y-%m-%d %H:%M:%S")
            cur = dict(self._active[inst_id])
            red = {
                "票号": ticket,
                "实例": inst_id,
                "几乎满线": af,
                "几乎空线": ae,
                "请求时间戳": ts,
                "状态": "待生效",
                "旧几乎满线": cur["几乎满线"],
                "旧几乎空线": cur["几乎空线"],
            }
            self._pending[inst_id] = red
            self._history.append(
                {
                    "票号": ticket,
                    "实例": inst_id,
                    "阶段": "红单待生效",
                    "几乎满线": af,
                    "几乎空线": ae,
                    "时间戳": ts,
                }
            )
            return dict(red)

    def sim_plusargs(self) -> tuple[list[str], str, dict[str, str]]:
        """每轮仿真的完整硬件重建方案。

        全新仿真进程从缺省线起手，故每轮都要把目标配置重新装载进硬件：
        - 有待生效红单的实例，目标取红单值（本轮波迹装载后转绿）；
        - 已生效绿单且不同于缺省线的实例，目标取绿单值（复演，不再写沿革）；
        - 其余实例保持缺省线，不下发。
        票号每轮必下发，波迹 TICKET 行即本轮权威票号。
        返回 (plusarg 列表, 票号, {实例: '新转绿'|'复演'})。
        """
        idx = {"R08": "8", "R16": "16", "R32": "32"}
        default_line = {d["编号"]: (d["几乎满线"], d["几乎空线"]) for d in INSTANCES}
        args: list[str] = []
        kinds: dict[str, str] = {}
        with self._lock:
            self._ticket_seq += 1
            ticket = f"T-{self._ticket_seq:04d}"
            self._current_ticket = ticket
            for d in INSTANCES:
                inst_id = d["编号"]
                red = self._pending.get(inst_id)
                if red is not None:
                    af, ae = red["几乎满线"], red["几乎空线"]
                    kinds[inst_id] = "新转绿"
                else:
                    af, ae = self._active[inst_id]["几乎满线"], self._active[inst_id]["几乎空线"]
                    if (af, ae) == default_line[inst_id]:
                        continue
                    kinds[inst_id] = "复演"
                k = idx[inst_id]
                args.append(f"+af{k}={af}")
                args.append(f"+ae{k}={ae}")
            args.append(f"+ticket={ticket}")
        return args, ticket, kinds

    def pending_plusargs(self) -> list[str]:
        # 兼容旧调用方，只取 plusarg 部分
        return self.sim_plusargs()[0]

    def current_ticket(self) -> str:
        with self._lock:
            return getattr(self, "_current_ticket", "T-0000")

    def commit_from_rows(self, rows: list[dict[str, Any]], ticket: str) -> list[dict[str, Any]]:
        """仿真成功后按波迹 CLOAD 事实转绿单；返回本次转绿清单。

        只认波迹里实际发生的装载，禁止只改展示。
        """
        loaded: dict[str, dict[str, int]] = {}
        for r in rows:
            ev = r.get("装载事件")
            if ev and ev.get("类型") == "装载":
                loaded[ev["实例"]] = {
                    "几乎满线": int(ev["新几乎满线"]),
                    "几乎空线": int(ev["新几乎空线"]),
                }
        committed: list[dict[str, Any]] = []
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        with self._lock:
            for inst_id, red in list(self._pending.items()):
                if inst_id not in loaded:
                    continue
                got = loaded[inst_id]
                if got != {"几乎满线": red["几乎满线"], "几乎空线": red["几乎空线"]}:
                    raise ValueError(
                        f"{inst_id} 波迹装载值与红单不符：{got} != {red['几乎满线']}/{red['几乎空线']}"
                    )
                self._active[inst_id] = dict(got)
                self._history.append(
                    {
                        "票号": red["票号"],
                        "实例": inst_id,
                        "阶段": "绿单已生效",
                        "几乎满线": got["几乎满线"],
                        "几乎空线": got["几乎空线"],
                        "时间戳": ts,
                        "波迹票号": ticket,
                    }
                )
                committed.append(
                    {"实例": inst_id, "票号": red["票号"], **got, "生效时间戳": ts, "波迹票号": ticket}
                )
                self._pending.pop(inst_id)
        return committed

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "票号": getattr(self, "_current_ticket", "T-0000"),
                "已生效": {k: dict(v) for k, v in self._active.items()},
                "待生效": {k: dict(v) for k, v in self._pending.items()},
                "沿革": [dict(h) for h in self._history],
            }

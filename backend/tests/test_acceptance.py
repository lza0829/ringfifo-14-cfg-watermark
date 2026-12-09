# -*- coding: utf-8 -*-
"""环队改线验收套件。

两条验收主路径：
- Path A：仿真起手 → 队册廊 → 波迹 → 水位牌 → 导出 → 综合
- Path B：导出起手 → 仿真 → 综合 → 波迹 → 队册廊
另含：半满保持旧线、空态装载跨新线、红绿时间戳、邻档隔离、
两个负例（只改展示 / 导出勾稽不符）、门闩/异常/耗时/计数。
"""
from __future__ import annotations

import shutil

import pytest
from fastapi.testclient import TestClient

from app import main
from app.workspace import RingWorkspace


@pytest.fixture()
def client(tmp_path):
    if not (shutil.which("iverilog") and shutil.which("vvp") and shutil.which("yosys")):
        pytest.skip("iverilog/vvp/yosys 未就绪")
    main.ws = RingWorkspace(tmp_path)
    # 让新 workspace 指向仓库内真实 RTL/TB
    main.ws.root = main.ROOT
    main.ws.rtl = main.ROOT / "rtl"
    main.ws.tb = main.ROOT / "tb"
    main.ws.synth_dir = main.ROOT / "synth"
    with TestClient(main.app) as c:
        yield c


def _rows_of(wave: dict, inst: str) -> list[dict]:
    return [r for r in wave["节拍"] if r["实例"] == inst]


def test_path_A_sim_first(client: TestClient):
    """验收一：仿真起手，接队册廊、波迹、水位牌、导出、综合；同轮同票。"""
    # 0) 先登记红单（浅环 6/2 → 5/1，两个方向都能区分新旧线行为）
    red = client.post("/api/config/request", json={"实例": "R08", "几乎满线": 5, "几乎空线": 1}).json()
    assert red["红单"]["状态"] == "待生效"

    # 1) 仿真起手：红单转绿
    sim = client.post("/api/sim/run").json()["仿真"]
    ticket = sim["票号"]
    assert sim["通过"] is True and sim["失败条数"] == 0
    assert sim["影子复核问题"] == []
    assert {c["实例"] for c in sim["转绿清单"]} == {"R08"}
    load = sim["装载事件"][0]
    assert (load["旧几乎满线"], load["旧几乎空线"]) == (6, 2)
    assert (load["新几乎满线"], load["新几乎空线"]) == (5, 1)

    # 2) 队册廊：已生效线即新线，红单消失
    cat = client.get("/api/catalog").json()
    r08 = next(p for p in cat["实例"] if p["编号"] == "R08")
    assert (r08["已生效几乎满线"], r08["已生效几乎空线"]) == (5, 1)
    assert r08["待生效"] is None

    # 3) 波迹：装载拍前恒旧线、装载拍起恒新线，置灭沿齐全
    wave = client.get("/api/wave").json()
    assert wave["票号"] == ticket
    rows = _rows_of(wave, "R08")
    load_cycle = load["节拍"]
    assert all((r["几乎满线"], r["几乎空线"]) == (6, 2) for r in rows if r["节拍"] < load_cycle)
    assert all(r["几乎满线"] == 5 and r["几乎空线"] == 1 for r in rows if r["节拍"] >= load_cycle)
    edge_cycles = {e["节拍"] for e in wave["置灭沿"]}
    assert load_cycle in edge_cycles or any(r.get("置灭沿") for r in rows if r["节拍"] > load_cycle)

    # 4) 水位牌：末态线与波迹末拍（末段所属实例）同票同值
    lvl = client.get("/api/level").json()
    last_all = wave["节拍"][-1]
    assert lvl["票号"] == ticket
    assert (lvl["几乎满线"], lvl["几乎空线"]) == (last_all["几乎满线"], last_all["几乎空线"])
    assert lvl["水位"] == last_all["水位"]

    # 5) 综合门须绿
    synth = client.post("/api/synth/run").json()["综合"]
    assert synth["通过"] is True and synth["锁存告警"] == 0

    # 6) 导出：勾稽装载前后线值变化，同票
    exp = client.get("/api/export/summary").json()
    assert exp["票号"] == ticket and exp["整包通过"] is True
    body = exp["正文"]
    assert "6/2 → 5/1" in body
    assert "几乎满线 5 · 几乎空线 1" in body

    # 7) 综合哨六门全绿、异常零、耗时不破预算
    gates = client.get("/api/limits").json()["门槛"]
    assert all(g["通过"] for g in gates.values())
    st = client.get("/api/status").json()
    assert st["进程异常"] == 0
    assert sim["耗时毫秒"] <= gates["仿真耗时"]["上限毫秒"]
    assert synth["耗时毫秒"] <= gates["综合耗时"]["上限毫秒"]


def test_path_B_export_first(client: TestClient):
    """验收二：导出起手（自动仿真+综合），接仿真、综合、波迹、队册廊。"""
    # 0) 导出起手：无红单，自动跑缺省线仿真与综合
    exp0 = client.get("/api/export/summary").json()
    t1 = exp0["票号"]
    assert "本轮无装载" in exp0["正文"]

    # 1) 登记中环红单并仿真转绿
    client.post("/api/config/request", json={"实例": "R16", "几乎满线": 10, "几乎空线": 2})
    sim = client.post("/api/sim/run").json()["仿真"]
    t2 = sim["票号"]
    assert t2 != t1 and sim["通过"] is True
    assert any(c["实例"] == "R16" for c in sim["转绿清单"])

    # 2) 综合
    synth = client.post("/api/synth/run").json()["综合"]
    assert synth["锁存告警"] == 0

    # 3) 波迹：票号 t2，中环装载后为新线
    wave = client.get("/api/wave").json()
    assert wave["票号"] == t2
    r16 = _rows_of(wave, "R16")
    load_cycle = next(e["节拍"] for e in sim["装载事件"] if e["实例"] == "R16")
    assert all(r["几乎满线"] == 10 and r["几乎空线"] == 2 for r in r16 if r["节拍"] >= load_cycle)
    assert all(r["几乎满线"] == 12 and r["几乎空线"] == 3 for r in r16 if r["节拍"] < load_cycle)

    # 4) 队册廊
    cat = client.get("/api/catalog").json()
    p16 = next(p for p in cat["实例"] if p["编号"] == "R16")
    assert (p16["已生效几乎满线"], p16["已生效几乎空线"]) == (10, 2)

    # 5) 再导出：同轮同票，装载勾稽可查
    exp1 = client.get("/api/export/summary").json()
    assert exp1["票号"] == t2 and exp1["整包通过"] is True
    assert "12/3 → 10/2" in exp1["正文"]
    # 四视图票号一致
    assert client.get("/api/level").json()["票号"] == t2
    assert client.get("/api/catalog").json()["票号"] == t2


def test_half_full_request_keeps_old_line(client: TestClient):
    """半满改线：红单后、空态装载前，波迹必须全程旧线，不得半拍新旧混比。"""
    client.post("/api/config/request", json={"实例": "R08", "几乎满线": 5, "几乎空线": 1})
    sim = client.post("/api/sim/run").json()["仿真"]
    assert sim["通过"] is True
    rows = _rows_of({"节拍": sim["节拍"]}, "R08")
    load_cycle = sim["装载事件"][0]["节拍"]
    # 红单请求事件留痕
    assert any(r.get("改线请求", {}).get("实例") == "R08" for r in rows)
    # 装载前绝不能出现新线
    pre = [r for r in rows if r["节拍"] < load_cycle]
    assert pre and all(r["几乎满线"] == 6 and r["几乎空线"] == 2 for r in pre)
    # 装载拍原子切换，之后恒新线
    post = [r for r in rows if r["节拍"] >= load_cycle]
    assert all(r["几乎满线"] == 5 and r["几乎空线"] == 1 for r in post)


def test_negative_display_only_change_caught(client: TestClient):
    """负例一：只改展示不改比较结果必被抓——新线下比较结果必须真的换口径。

    旧线 6/2、新线 5/1：
    - 水位 5 时旧线几乎满=否、新线几乎满=是；
    - 水位 2 时旧线几乎空=是、新线几乎空=否。
    """
    client.post("/api/config/request", json={"实例": "R08", "几乎满线": 5, "几乎空线": 1})
    sim = client.post("/api/sim/run").json()["仿真"]
    assert sim["通过"] is True and sim["影子复核问题"] == []
    rows = _rows_of({"节拍": sim["节拍"]}, "R08")
    load_cycle = sim["装载事件"][0]["节拍"]
    post = [r for r in rows if r["节拍"] >= load_cycle]
    at5 = next(r for r in post if r["水位"] == 5)
    assert at5["几乎满"] == "是" and at5["几乎满线"] == 5
    at2 = next(r for r in post if r["水位"] == 2)
    assert at2["几乎空"] == "否" and at2["几乎空线"] == 1
    # 装载前同水位行为相反，证明比较确实跟随已生效线
    pre5 = next(r for r in rows if r["节拍"] < load_cycle and r["水位"] == 5)
    assert pre5["几乎满"] == "否"


def test_negative_export_mismatch_caught(client: TestClient):
    """负例二：装载前后线值在导出里必须对得上，且波迹/队册/导出三处同值。"""
    client.post("/api/config/request", json={"实例": "R32", "几乎满线": 20, "几乎空线": 3})
    sim = client.post("/api/sim/run").json()["仿真"]
    assert sim["通过"] is True
    client.post("/api/synth/run")
    exp = client.get("/api/export/summary").json()
    assert exp["整包通过"] is True
    assert "24/4 → 20/3" in exp["正文"]
    cat = client.get("/api/catalog").json()
    p32 = next(p for p in cat["实例"] if p["编号"] == "R32")
    assert (p32["已生效几乎满线"], p32["已生效几乎空线"]) == (20, 3)
    wave = client.get("/api/wave").json()
    last32 = [r for r in wave["节拍"] if r["实例"] == "R32"][-1]
    assert (last32["几乎满线"], last32["几乎空线"]) == (20, 3)


def test_red_green_timestamps_distinct(client: TestClient):
    """红态与绿态都留痕，时间戳可分，同票号可勾。"""
    r = client.post("/api/config/request", json={"实例": "R08", "几乎满线": 5, "几乎空线": 1}).json()
    ticket_no = r["红单"]["票号"]
    client.post("/api/sim/run")
    cfg = client.get("/api/config").json()
    reds = [h for h in cfg["沿革"] if h["票号"] == ticket_no and h["阶段"] == "红单待生效"]
    greens = [h for h in cfg["沿革"] if h["票号"] == ticket_no and h["阶段"] == "绿单已生效"]
    assert len(reds) == 1 and len(greens) == 1
    assert reds[0]["时间戳"] and greens[0]["时间戳"]


def test_neighbor_isolation(client: TestClient):
    """邻档禁串：浅环装载不得串改深/中环，反之亦然。"""
    client.post("/api/config/request", json={"实例": "R08", "几乎满线": 5, "几乎空线": 1})
    client.post("/api/sim/run")
    cat = client.get("/api/catalog").json()
    by_id = {p["编号"]: p for p in cat["实例"]}
    assert (by_id["R16"]["已生效几乎满线"], by_id["R16"]["已生效几乎空线"]) == (12, 3)
    assert (by_id["R32"]["已生效几乎满线"], by_id["R32"]["已生效几乎空线"]) == (24, 4)

    client.post("/api/config/request", json={"实例": "R32", "几乎满线": 20, "几乎空线": 3})
    client.post("/api/sim/run")
    cat2 = client.get("/api/catalog").json()
    by_id2 = {p["编号"]: p for p in cat2["实例"]}
    assert (by_id2["R08"]["已生效几乎满线"], by_id2["R08"]["已生效几乎空线"]) == (5, 1)
    assert (by_id2["R16"]["已生效几乎满线"], by_id2["R16"]["已生效几乎空线"]) == (12, 3)
    assert (by_id2["R32"]["已生效几乎满线"], by_id2["R32"]["已生效几乎空线"]) == (20, 3)
    # 波迹里中环全程缺省线
    wave = client.get("/api/wave").json()
    r16 = _rows_of(wave, "R16")
    assert all(r["几乎满线"] == 12 and r["几乎空线"] == 3 for r in r16)


def test_counters_increase_each_round(client: TestClient):
    """每轮结束，机况里仿真/综合/演阵次数须上升。"""
    s0 = client.get("/api/status").json()
    client.post("/api/sim/run")
    s1 = client.get("/api/status").json()
    assert s1["仿真次数"] == s0["仿真次数"] + 1
    client.post("/api/synth/run")
    s2 = client.get("/api/status").json()
    assert s2["综合次数"] == s1["综合次数"] + 1
    client.post("/api/drill/run", json={"编号": "A03"})
    s3 = client.get("/api/status").json()
    assert s3["演阵次数"] == s2["演阵次数"] + 1
    assert s3["进程异常"] == 0


def test_drill_batch_all_green(client: TestClient):
    """演阵几乎满/空核对：整批零失败且六门同轮全绿。"""
    batch = client.post("/api/drill/run-all").json()
    assert batch["未过条数"] == 0 and batch["整批通过"] is True
    assert all(g["通过"] for g in batch["门槛"].values())


def test_invalid_config_rejected(client: TestClient):
    """半满改线须按已生效口径合法：越界与 ae>=af 一律拒绝，已生效线不动。"""
    assert client.post("/api/config/request",
                       json={"实例": "R08", "几乎满线": 9, "几乎空线": 1}).status_code == 400
    assert client.post("/api/config/request",
                       json={"实例": "R08", "几乎满线": 3, "几乎空线": 3}).status_code == 400
    cat = client.get("/api/catalog").json()
    r08 = next(p for p in cat["实例"] if p["编号"] == "R08")
    assert (r08["已生效几乎满线"], r08["已生效几乎空线"]) == (6, 2)


def test_edge_events_align_with_levels(client: TestClient):
    """波迹置灭沿与比较结果同拍一致，综合哨不得与波迹反相。"""
    client.post("/api/config/request", json={"实例": "R08", "几乎满线": 5, "几乎空线": 1})
    sim = client.post("/api/sim/run").json()["仿真"]
    by_cycle = {r["节拍"]: r for r in sim["节拍"]}
    for edge_group in sim["置灭沿"]:
        row = by_cycle[edge_group["节拍"]]
        for e in edge_group["沿"]:
            sig_val = row["几乎满"] if e["信号"] == "几乎满" else row["几乎空"]
            assert sig_val == ("是" if e["置灭"] == "置位" else "否")
            assert e["线值"] == (row["几乎满线"] if e["信号"] == "几乎满" else row["几乎空线"])

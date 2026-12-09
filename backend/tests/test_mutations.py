# -*- coding: utf-8 -*-
"""变异负例：主动注入题面禁止的缺陷，验证门闩必然报红。

负例一：只改队册展示 / 线值列，比较结果仍按旧常量 —— 影子模型与线值同票门须抓。
负例二：装载前后线值在导出里对不上 —— 线值同票门须红、导出整包不通过。
"""
from __future__ import annotations

import shutil

import pytest
from fastapi.testclient import TestClient

from app import main
from app.main import _line_consistency
from app.workspace import RingWorkspace


@pytest.fixture()
def ws(client):
    return main.ws


@pytest.fixture()
def client(tmp_path):
    if not (shutil.which("iverilog") and shutil.which("vvp") and shutil.which("yosys")):
        pytest.skip("iverilog/vvp/yosys 未就绪")
    obj = RingWorkspace(tmp_path)
    obj.root = main.ROOT
    obj.rtl = main.ROOT / "rtl"
    obj.tb = main.ROOT / "tb"
    obj.synth_dir = main.ROOT / "synth"
    main.ws = obj
    with TestClient(main.app) as c:
        yield c


def test_mutated_rtl_display_only_change_fails(client, ws, tmp_path, monkeypatch):
    """硬件级负例：把 RTL 比较偷改回写死常量（只留线值回读换新线），
    仿真必须被测试台自检或 Python 影子模型判负，红单不得转绿。"""
    # 先在正常硬件上登记红单
    client.post("/api/config/request", json={"实例": "R08", "几乎满线": 5, "几乎空线": 1})

    # 制造变异 RTL 目录：top 原样，ring_fifo 的比较偷接回常量 6/2
    mut_rtl = tmp_path / "rtl_mut"
    mut_rtl.mkdir()
    shutil.copy(ws.rtl / "ring_fifo_top.v", mut_rtl / "ring_fifo_top.v")
    mutated = (ws.rtl / "ring_fifo.v").read_text(encoding="utf-8")
    mutated = mutated.replace(
        "assign almost_full  = (level >= af_line_r);",
        "assign almost_full  = (level >= 6);   // 变异：只改展示，比较偷回旧常量",
    ).replace(
        "assign almost_empty = (level <= ae_line_r);",
        "assign almost_empty = (level <= 2);   // 变异：只改展示，比较偷回旧常量",
    )
    assert "level >= 6" in mutated and "level <= 2" in mutated
    (mut_rtl / "ring_fifo.v").write_text(mutated, encoding="utf-8")
    monkeypatch.setattr(ws, "rtl", mut_rtl)

    sim = client.post("/api/sim/run").json()["仿真"]
    # 变异硬件下仿真必须不通过（tb 自检或影子复核至少一处抓出）
    assert sim["通过"] is False and sim["失败条数"] > 0
    # 红单必须保持待生效，绝不允许假转绿
    cat = client.get("/api/catalog").json()
    r08 = next(p for p in cat["实例"] if p["编号"] == "R08")
    assert r08["待生效"] is not None
    assert (r08["已生效几乎满线"], r08["已生效几乎空线"]) == (6, 2)
    # 门闩同步变红
    gates = client.get("/api/limits").json()["门槛"]
    assert gates["仿真对拍"]["通过"] is False


def test_shadow_catches_display_only_rows(ws):
    """数据级负例：波迹线值列显示新线，比较标志却照旧线，影子模型逐条抓。"""
    # 先取一组真实通过的波迹作为底（无红单，全程缺省线 6/2）
    plusargs, _, _ = ws.configs.sim_plusargs()
    good = ws.run_sim()
    assert good["通过"] is True
    rows = [dict(r) for r in good["节拍"]]
    # 变异：R08 段线值列全部改成 5/1，并伪造装载事件让影子采信新线，
    # 但几乎满/几乎空标志保持旧线 6/2 的结果不动 —— 典型“只改展示不改比较”
    first_r08 = next(i for i, r in enumerate(rows) if r["实例"] == "R08")
    rows[first_r08]["装载事件"] = {
        "类型": "装载", "实例": "R08",
        "旧几乎满线": 6, "旧几乎空线": 2,
        "新几乎满线": 5, "新几乎空线": 1,
    }
    for r in rows:
        if r["实例"] == "R08":
            r["几乎满线"], r["几乎空线"] = 5, 1
    errors = ws._shadow_verify(rows, plusargs)
    assert errors, "影子模型必须抓住线值与比较结果反相"
    assert any("比较" in e for e in errors), f"应报比较反相，实际：{errors[:3]}"


def test_line_consistency_gate_red_on_export_mismatch(client, ws):
    """负例二：队册绿线与波迹末拍脱节时，线值同票门红、导出整包不通过。"""
    client.post("/api/config/request", json={"实例": "R08", "几乎满线": 5, "几乎空线": 1})
    sim = client.post("/api/sim/run").json()["仿真"]
    assert sim["通过"] is True
    client.post("/api/synth/run")

    # 正常状态下线值同票门应为绿
    ok, note = _line_consistency()
    assert ok is True, note

    # 注入脱节：把队册已生效线偷偷改成与波迹不一致的值
    ws.configs._active["R08"] = {"几乎满线": 7, "几乎空线": 0}
    ok2, note2 = _line_consistency()
    assert ok2 is False and "不符" in note2

    exp = client.get("/api/export/summary").json()
    assert exp["整包通过"] is False
    gates = client.get("/api/limits").json()["门槛"]
    assert gates["线值同票"]["通过"] is False


def test_pending_red_never_leaks_into_wave(client):
    """红单在仿真失败保留期间，任何视图都不得把红单值当作已生效线展示。"""
    client.post("/api/config/request", json={"实例": "R16", "几乎满线": 9, "几乎空线": 1})
    sim = client.post("/api/sim/run").json()["仿真"]
    assert sim["通过"] is True
    # 转绿前的波迹行（中环装载拍之前）必须全是旧线 12/3
    pre = [r for r in sim["节拍"] if r["实例"] == "R16" and r["几乎满线"] == 12]
    assert pre and all(r["几乎空线"] == 3 for r in pre)
    # 队册在转绿前一刻（红单刚登记、未仿真）的展示口径
    client.post("/api/config/request", json={"实例": "R32", "几乎满线": 21, "几乎空线": 2})
    cat = client.get("/api/catalog").json()
    p32 = next(p for p in cat["实例"] if p["编号"] == "R32")
    # 已生效线仍是旧线，红单只出现在待生效区
    assert (p32["已生效几乎满线"], p32["已生效几乎空线"]) == (24, 4)
    assert p32["待生效"]["几乎满线"] == 21

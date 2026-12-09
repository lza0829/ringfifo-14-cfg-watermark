`timescale 1ns/1ps

// 环队验收测试台
// 段次：浅环经典演阵 -> 浅环改线（半满请求红/空态装载绿/跨新线置灭沿）
//       -> 中环经典与改线 -> 深环经典与改线 -> 邻档隔离核对
// 影子模型逐拍核对：水位、已生效线值回读、几乎满/几乎空比较结果
// 改线值由 plusarg 下发（af8/ae8、af16/ae16、af32/ae32、ticket）
module tb_ring_fifo;
    reg clk = 0;
    reg rst_n = 0;
    reg [1:0] depth_sel = 0;
    reg wr_en = 0;
    reg [7:0] wr_data = 0;
    reg rd_en = 0;
    reg cfg_valid = 0;
    reg [1:0] cfg_id = 0;
    reg [5:0] cfg_af = 0;
    reg [5:0] cfg_ae = 0;
    wire full, almost_full, empty, almost_empty;
    wire [7:0] rd_data;
    wire [5:0] level;
    wire [5:0] active_af, active_ae;

    always #5 clk = ~clk;

    ring_fifo_top dut (
        .clk(clk), .rst_n(rst_n), .depth_sel(depth_sel),
        .wr_en(wr_en), .wr_data(wr_data), .full(full), .almost_full(almost_full),
        .rd_en(rd_en), .rd_data(rd_data), .empty(empty), .almost_empty(almost_empty),
        .level(level),
        .cfg_valid(cfg_valid), .cfg_id(cfg_id), .cfg_af(cfg_af), .cfg_ae(cfg_ae),
        .active_af(active_af), .active_ae(active_ae)
    );

    integer cycle;
    integer fail;
    integer i;
    integer lvl;                       // 影子水位（当前选中实例）
    reg [5:0] exp_af [0:2];            // 影子已生效几乎满线
    reg [5:0] exp_ae [0:2];            // 影子已生效几乎空线
    reg prev_af, prev_ae;
    integer do8, n_af8, n_ae8;
    integer do16, n_af16, n_ae16;
    integer do32, n_af32, n_ae32;
    reg [255:0] ticket;

    task check_fail(input integer cond, input [255:0] msg);
        begin
            if (cond) begin
                $display("FAIL %0s @cycle=%0d sel=%0d", msg, cycle, depth_sel);
                fail = fail + 1;
            end
        end
    endtask

    // 单拍：先按沿前激励算影子水位与线值，沿后核对全部对外口径
    // load_id>=0 表示本拍沿前给出装载脉冲，影子模型在沿前先换线，杜绝沿序竞态
    task tick_load(input integer load_id, input integer load_af, input integer load_ae);
        integer e_rd, e_wr;
        begin
            if (!rst_n) begin
                lvl = 0;
            end else begin
                e_rd = rd_en && (empty == 1'b0);          // 空读抑制：空态读不下水
                e_wr = wr_en && ((full == 1'b0) || e_rd);
                lvl = lvl + e_wr - e_rd;
                if (load_id >= 0) begin
                    exp_af[load_id] = load_af[5:0];
                    exp_ae[load_id] = load_ae[5:0];
                end
            end
            @(posedge clk);
            #1;
            cycle = cycle + 1;
            check_fail(level !== lvl[5:0], "level-mismatch");
            check_fail(active_af !== exp_af[depth_sel], "af-line-mismatch");
            check_fail(active_ae !== exp_ae[depth_sel], "ae-line-mismatch");
            check_fail(almost_full !== (lvl >= exp_af[depth_sel]), "almost-full-cmp");
            check_fail(almost_empty !== (lvl <= exp_ae[depth_sel]), "almost-empty-cmp");
            if (almost_full !== prev_af)
                $display("EDGE cycle=%0d sel=%0d sig=AF val=%0d lvl=%0d line=%0d",
                         cycle, depth_sel, almost_full, lvl, exp_af[depth_sel]);
            if (almost_empty !== prev_ae)
                $display("EDGE cycle=%0d sel=%0d sig=AE val=%0d lvl=%0d line=%0d",
                         cycle, depth_sel, almost_empty, lvl, exp_ae[depth_sel]);
            prev_af = almost_full;
            prev_ae = almost_empty;
            $display("ROW %0d sel=%0d wr=%0d wd=%02h rd=%0d rdv=%02h full=%0d empty=%0d af=%0d ae=%0d lvl=%0d afl=%0d ael=%0d",
                cycle, depth_sel, wr_en, wr_data, rd_en, rd_data, full, empty,
                almost_full, almost_empty, level, active_af, active_ae);
        end
    endtask

    task tick;
        begin
            tick_load(-1, 0, 0);
        end
    endtask

    task do_reset;
        begin
            rst_n = 0; wr_en = 0; rd_en = 0; cfg_valid = 0;
            tick;
            rst_n = 1;
            lvl = 0;
            exp_af[0] = 6;  exp_ae[0] = 2;
            exp_af[1] = 12; exp_ae[1] = 3;
            exp_af[2] = 24; exp_ae[2] = 4;
            prev_af = 1'b0; prev_ae = 1'b1;
            tick;
        end
    endtask

    // 红：改线请求留痕，不发装载脉冲（半满时硬件线值必须保持旧线）
    task mark_req(input [1:0] id, input integer af, input integer ae);
        begin
            $display("CREQ cycle=%0d id=%0d af=%0d ae=%0d", cycle, id, af, ae);
        end
    endtask

    // 绿：空态装载脉冲，整拍原子换线；影子模型沿前同拍更新
    task do_load(input [1:0] id, input integer af, input integer ae);
        begin
            check_fail(empty !== 1'b1, "load-not-empty");
            check_fail(lvl !== 0, "load-level-not-zero");
            $display("CLOAD cycle=%0d id=%0d old_af=%0d old_ae=%0d new_af=%0d new_ae=%0d",
                     cycle, id, exp_af[id], exp_ae[id], af, ae);
            cfg_valid = 1; cfg_id = id; cfg_af = af[5:0]; cfg_ae = ae[5:0];
            tick_load(id, af, ae);
            cfg_valid = 0; cfg_id = 0; cfg_af = 0; cfg_ae = 0;
            check_fail(active_af !== exp_af[depth_sel], "post-load-af-line");
            check_fail(active_ae !== exp_ae[depth_sel], "post-load-ae-line");
        end
    endtask

    task wr_n(input integer n, input integer base);
        begin
            for (i = 0; i < n; i = i + 1) begin
                wr_en = 1; wr_data = base[7:0] + i[7:0]; tick;
            end
            wr_en = 0; tick;
        end
    endtask

    task rd_n(input integer n);
        begin
            for (i = 0; i < n; i = i + 1) begin
                rd_en = 1; tick;
            end
            rd_en = 0; tick;
        end
    endtask

    initial begin
        cycle = 0; fail = 0; lvl = 0;
        exp_af[0] = 6;  exp_ae[0] = 2;
        exp_af[1] = 12; exp_ae[1] = 3;
        exp_af[2] = 24; exp_ae[2] = 4;
        prev_af = 1'b0; prev_ae = 1'b1;
        do8 = 0; n_af8 = 5; n_ae8 = 1;
        do16 = 0; n_af16 = 10; n_ae16 = 2;
        do32 = 0; n_af32 = 20; n_ae32 = 3;
        if ($value$plusargs("af8=%d", n_af8)) do8 = 1;
        if ($value$plusargs("ae8=%d", n_ae8)) do8 = 1;
        if ($value$plusargs("af16=%d", n_af16)) do16 = 1;
        if ($value$plusargs("ae16=%d", n_ae16)) do16 = 1;
        if ($value$plusargs("af32=%d", n_af32)) do32 = 1;
        if ($value$plusargs("ae32=%d", n_ae32)) do32 = 1;
        if ($value$plusargs("ticket=%s", ticket))
            $display("TICKET id=%0s", ticket);
        $display("BEGIN ringfifo tb");

        // ---------- 段一：浅环经典演阵（缺省线 6/2） ----------
        do_reset;
        rd_en = 1; tick; rd_en = 0; check_fail(lvl !== 0, "empty-read");
        if (!empty) begin $display("FAIL empty-flag"); fail = fail + 1; end
        wr_n(5, 'h10);                                   // 水位 5
        rd_n(2);                                         // 水位 3
        wr_n(5, 'hA0);                                   // 水位 8 满
        if (!full) begin $display("FAIL full-flag"); fail = fail + 1; end
        if (!almost_full) begin $display("FAIL default-af"); fail = fail + 1; end
        begin : full_inhibit
            integer seen;
            seen = lvl;
            wr_en = 1; wr_data = 'hFF; tick; wr_en = 0; tick;
            check_fail(lvl !== seen, "full-write-inhibit");
        end
        wr_en = 1; wr_data = 'h55; rd_en = 1; tick;     // 同拍读写守恒
        wr_en = 0; rd_en = 0; tick;
        check_fail(lvl !== 8, "concurrent-level");
        if (!full) begin $display("FAIL full-after-concurrent"); fail = fail + 1; end

        // ---------- 段二：浅环改线（红请求 -> 保旧线 -> 绿装载 -> 跨新线） ----------
        if (do8) begin
            do_reset;
            wr_n(4, 'h20);                               // 半满水位 4
            mark_req(0, n_af8, n_ae8);                   // 红：请求留痕，不装载
            wr_n(4, 'h30);                               // 继续到满；波迹须仍按旧线 6/2
            check_fail(exp_af[0] !== 6, "half-request-changed-af");
            check_fail(active_af !== 6, "half-request-hw-af");
            rd_n(8);                                     // 抽空；全程旧线
            check_fail(active_af !== 6, "preload-hw-af");
            check_fail(active_ae !== 2, "preload-hw-ae");
            do_load(0, n_af8, n_ae8);                    // 绿：空态原子装载
            wr_n(2, 'h40);                               // 先推到水位 2
            // 水位 2 拍几乎空须按已生效空线判定（新 ae=1 时灭，旧 ae=2 时亮）
            check_fail(almost_empty !== (2 <= exp_ae[0]), "new-ae-level2-cmp");
            // 新线必须真的改变了比较口径：新 ae=1 时水位 2 几乎空灭
            if (n_ae8 == 1)
                check_fail(almost_empty !== 1'b0, "new-ae-not-cleared");
            for (i = 0; i < 4; i = i + 1) begin
                wr_en = 1; wr_data = 'h42 + i; tick;
            end
            wr_en = 0; tick;                             // 推到水位 6，跨新几乎满线
        end

        // ---------- 段三：中环经典演阵与改线 ----------
        // 不做全局复位：浅环装载后的新线须一直保持，便于核对邻档隔离
        if (!do8) do_reset;             // 未跑浅环装载时，先复位抽空再切档
        depth_sel = 2'd1; lvl = 0;
        prev_af = almost_full; prev_ae = almost_empty;
        wr_n(10, 'h00);                                  // 水位 10
        // 相对已生效空线核对，不写死常量
        check_fail(almost_empty !== (10 <= exp_ae[1]), "r16-ae-should-clear");
        for (i = 0; i < 4; i = i + 1) begin
            wr_en = 1; wr_data = 'h30 + i; tick; wr_en = 0; tick;
            rd_en = 1; tick; rd_en = 0; tick;
        end
        check_fail(lvl !== 10, "r16-interleave");
        rd_n(7);                                         // 水位 3
        check_fail(almost_empty !== (3 <= exp_ae[1]), "r16-ae");
        if (do16) begin
            rd_n(3);                                     // 抽空后装载
            do_load(1, n_af16, n_ae16);
            wr_n(12, 'h60);                              // 跨新线推水位
        end

        // ---------- 邻档隔离（一）：中环装载不得串改浅环 ----------
        depth_sel = 2'd0; lvl = do8 ? 6 : 0;
        prev_af = almost_full; prev_ae = almost_empty;
        tick;
        if (do8) begin
            check_fail(active_af !== n_af8[5:0], "isolation-r08-af-lost");
            check_fail(active_ae !== n_ae8[5:0], "isolation-r08-ae-lost");
        end else begin
            check_fail(active_af !== 6, "isolation-r08-default-af");
            check_fail(active_ae !== 2, "isolation-r08-default-ae");
        end

        // ---------- 段四：深环经典演阵与改线 ----------
        // 不做全局复位：中环/浅环已装载线须原样保留，隔离核对才有意义；
        // 深环自段一复位后从未被选中，仍为空态缺省线，直接切档即可
        depth_sel = 2'd2; lvl = 0;
        prev_af = almost_full; prev_ae = almost_empty;
        wr_n(20, 'h40);                                  // 水位 20
        rd_n(8);                                         // 水位 12
        check_fail(lvl !== 12, "r32-level");
        if (do32) begin
            rd_n(12);                                    // 抽空后装载
            do_load(2, n_af32, n_ae32);
            wr_n(24, 'h70);                              // 跨新线推水位
        end

        // ---------- 邻档隔离（二）：深环装载不得串改浅/中环 ----------
        depth_sel = 2'd0; lvl = do8 ? 6 : 0;
        prev_af = almost_full; prev_ae = almost_empty;
        tick;
        if (do8) begin
            check_fail(active_af !== n_af8[5:0], "isolation2-r08-af-lost");
            check_fail(active_ae !== n_ae8[5:0], "isolation2-r08-ae-lost");
        end else begin
            check_fail(active_af !== 6, "isolation2-r08-default-af");
            check_fail(active_ae !== 2, "isolation2-r08-default-ae");
        end
        depth_sel = 2'd1; lvl = do16 ? 12 : 3;
        prev_af = almost_full; prev_ae = almost_empty;
        tick;
        // 浅环装载不影响中环：中环保持其自身装载值或缺省线
        if (do16) begin
            check_fail(active_af !== n_af16[5:0], "isolation2-r16-af-lost");
            check_fail(active_ae !== n_ae16[5:0], "isolation2-r16-ae-lost");
        end else begin
            check_fail(active_af !== 12, "isolation2-r16-default-af");
            check_fail(active_ae !== 3, "isolation2-r16-default-ae");
        end
        depth_sel = 2'd2; lvl = do32 ? 24 : 12;
        prev_af = almost_full; prev_ae = almost_empty;
        tick;
        if (do32) begin
            check_fail(active_af !== n_af32[5:0], "isolation2-r32-af-lost");
            check_fail(active_ae !== n_ae32[5:0], "isolation2-r32-ae-lost");
        end

        if (fail == 0) $display("PASS all");
        else $display("FAIL count=%0d", fail);
        $display("END ringfifo tb");
        $finish;
    end
endmodule

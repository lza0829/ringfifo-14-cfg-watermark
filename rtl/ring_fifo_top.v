// 多深度实例封装，方便队册廊与演阵切换
// 三实例各自持有独立线值寄存器：cfg_id 选中的实例才会收到装载脉冲，
// 邻档（浅/中/深环）线值互不串改；active_af/active_ae 回读当前选中实例
// 已生效的线值，供外部与波迹逐拍勾稽。
module ring_fifo_top (
    input  wire       clk,
    input  wire       rst_n,
    input  wire [1:0] depth_sel, // 0:8  1:16  2:32
    input  wire       wr_en,
    input  wire [7:0] wr_data,
    output wire       full,
    output wire       almost_full,
    input  wire       rd_en,
    output wire [7:0] rd_data,
    output wire       empty,
    output wire       almost_empty,
    output wire [5:0] level,
    // 改线口：cfg_valid 与 cfg_id 同拍给出，仅命中实例装载
    input  wire       cfg_valid,
    input  wire [1:0] cfg_id,
    input  wire [5:0] cfg_af,
    input  wire [5:0] cfg_ae,
    output wire [5:0] active_af,
    output wire [5:0] active_ae
);
    wire full8, af8, empty8, ae8;
    wire full16, af16, empty16, ae16;
    wire full32, af32, empty32, ae32;
    wire [3:0] lvl8;
    wire [4:0] lvl16;
    wire [5:0] lvl32;
    wire [7:0] rd8, rd16, rd32;
    wire [3:0] af_line8, ae_line8;
    wire [4:0] af_line16, ae_line16;
    wire [5:0] af_line32, ae_line32;

    wire load8  = cfg_valid && (cfg_id == 2'd0);
    wire load16 = cfg_valid && (cfg_id == 2'd1);
    wire load32 = cfg_valid && (cfg_id == 2'd2);

    ring_fifo #(.DEPTH(8),  .WIDTH(8), .ALMOST_FULL(6),  .ALMOST_EMPTY(2)) u8 (
        .clk(clk), .rst_n(rst_n),
        .wr_en(wr_en && depth_sel==2'd0), .wr_data(wr_data),
        .full(full8), .almost_full(af8),
        .rd_en(rd_en && depth_sel==2'd0), .rd_data(rd8),
        .empty(empty8), .almost_empty(ae8), .level(lvl8),
        .cfg_valid(load8), .cfg_af(cfg_af[3:0]), .cfg_ae(cfg_ae[3:0]),
        .af_line(af_line8), .ae_line(ae_line8)
    );
    ring_fifo #(.DEPTH(16), .WIDTH(8), .ALMOST_FULL(12), .ALMOST_EMPTY(3)) u16 (
        .clk(clk), .rst_n(rst_n),
        .wr_en(wr_en && depth_sel==2'd1), .wr_data(wr_data),
        .full(full16), .almost_full(af16),
        .rd_en(rd_en && depth_sel==2'd1), .rd_data(rd16),
        .empty(empty16), .almost_empty(ae16), .level(lvl16),
        .cfg_valid(load16), .cfg_af(cfg_af[4:0]), .cfg_ae(cfg_ae[4:0]),
        .af_line(af_line16), .ae_line(ae_line16)
    );
    ring_fifo #(.DEPTH(32), .WIDTH(8), .ALMOST_FULL(24), .ALMOST_EMPTY(4)) u32 (
        .clk(clk), .rst_n(rst_n),
        .wr_en(wr_en && depth_sel==2'd2), .wr_data(wr_data),
        .full(full32), .almost_full(af32),
        .rd_en(rd_en && depth_sel==2'd2), .rd_data(rd32),
        .empty(empty32), .almost_empty(ae32), .level(lvl32),
        .cfg_valid(load32), .cfg_af(cfg_af[5:0]), .cfg_ae(cfg_ae[5:0]),
        .af_line(af_line32), .ae_line(ae_line32)
    );

    assign full = (depth_sel==2'd0) ? full8 : (depth_sel==2'd1) ? full16 : full32;
    assign almost_full = (depth_sel==2'd0) ? af8 : (depth_sel==2'd1) ? af16 : af32;
    assign empty = (depth_sel==2'd0) ? empty8 : (depth_sel==2'd1) ? empty16 : empty32;
    assign almost_empty = (depth_sel==2'd0) ? ae8 : (depth_sel==2'd1) ? ae16 : ae32;
    assign rd_data = (depth_sel==2'd0) ? rd8 : (depth_sel==2'd1) ? rd16 : rd32;
    assign level = (depth_sel==2'd0) ? {2'b0, lvl8} : (depth_sel==2'd1) ? {1'b0, lvl16} : lvl32;
    // 已生效线按选中实例回读，与比较结果同源同拍
    assign active_af = (depth_sel==2'd0) ? {2'b0, af_line8}
                     : (depth_sel==2'd1) ? {1'b0, af_line16} : af_line32;
    assign active_ae = (depth_sel==2'd0) ? {2'b0, ae_line8}
                     : (depth_sel==2'd1) ? {1'b0, ae_line16} : ae_line32;
endmodule

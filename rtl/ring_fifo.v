// 同步环形 FIFO：写口入队 / 读口出队 / 满空与水位
// 几乎满 / 几乎空线为运行时可装载配置：
//   - 复位后取参数缺省线；
//   - cfg_valid 拍入时整拍原子换线，比较逻辑只认已锁存的线值寄存器，
//     未装载前全程旧线，不存在半拍新旧混比；
//   - af_line / ae_line 回读当前已生效线，供外部逐拍勾稽。
module ring_fifo #(
    parameter DEPTH = 8,
    parameter WIDTH = 8,
    parameter ALMOST_FULL = 6,
    parameter ALMOST_EMPTY = 2,
    parameter TH_W = $clog2(DEPTH + 1)
) (
    input  wire             clk,
    input  wire             rst_n,
    input  wire             wr_en,
    input  wire [WIDTH-1:0] wr_data,
    output wire             full,
    output wire             almost_full,
    input  wire             rd_en,
    output reg  [WIDTH-1:0] rd_data,
    output wire             empty,
    output wire             almost_empty,
    output wire [TH_W-1:0]  level,
    // 改线口：cfg_valid 为一拍脉冲，cfg_af/cfg_ae 当拍锁存
    input  wire             cfg_valid,
    input  wire [TH_W-1:0]  cfg_af,
    input  wire [TH_W-1:0]  cfg_ae,
    output wire [TH_W-1:0]  af_line,
    output wire [TH_W-1:0]  ae_line
);
    localparam PTR_W = $clog2(DEPTH);

    reg [WIDTH-1:0] mem [0:DEPTH-1];
    reg [PTR_W:0] wr_ptr;
    reg [PTR_W:0] rd_ptr;

    // 已生效线值寄存器：复位回缺省，装载脉冲原子更新
    reg [TH_W-1:0] af_line_r;
    reg [TH_W-1:0] ae_line_r;

    wire [PTR_W:0] wr_ptr_next = wr_ptr + {{PTR_W{1'b0}}, 1'b1};
    wire [PTR_W:0] rd_ptr_next = rd_ptr + {{PTR_W{1'b0}}, 1'b1};

    // 同拍既写又读时水位不变；满态同拍读出后写口仍可入队；空态禁止空读
    wire do_rd = rd_en && !empty;
    wire do_wr = wr_en && (!full || do_rd);

    assign level = wr_ptr - rd_ptr;
    assign empty = (level == 0);
    assign full  = (level == DEPTH);
    // 比较结果只跟已生效线值寄存器走，绝不引用参数常量
    assign almost_full  = (level >= af_line_r);
    assign almost_empty = (level <= ae_line_r);
    assign af_line = af_line_r;
    assign ae_line = ae_line_r;

    integer i;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wr_ptr <= 0;
            rd_ptr <= 0;
            rd_data <= 0;
            af_line_r <= ALMOST_FULL;
            ae_line_r <= ALMOST_EMPTY;
            for (i = 0; i < DEPTH; i = i + 1)
                mem[i] <= 0;
        end else begin
            // 线值装载与指针同沿、各自独立锁存，整拍切换，无组合混比
            if (cfg_valid) begin
                af_line_r <= cfg_af;
                ae_line_r <= cfg_ae;
            end
            if (do_wr) begin
                mem[wr_ptr[PTR_W-1:0]] <= wr_data;
                wr_ptr <= wr_ptr_next;
            end
            if (do_rd) begin
                rd_data <= mem[rd_ptr[PTR_W-1:0]];
                rd_ptr <= rd_ptr_next;
            end
        end
    end
endmodule

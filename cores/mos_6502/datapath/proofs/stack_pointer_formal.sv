// Properties of the stack pointer, checked on every metaclock edge. A disabled
// SB or ADL port drives all ones, releasing the bus.
module stack_pointer_formal (
    input metaclock,
    input phi2,
    input sb_s,
    input s_s,
    input s_sb,
    input s_adl,
    input [7:0] sb_in,
    input [7:0] adl_in
);
    wire [7:0] sb_out;
    wire [7:0] adl_out;

    stack_pointer dut (
        .phi2(phi2),
        .signal_S_SB(s_sb),
        .signal_S_ADL(s_adl),
        .signal_SB_S(sb_s),
        .signal_S_S(s_s),
        .bus_SB_in(sb_in),
        .bus_SB_out(sb_out),
        .bus_ADL_in(adl_in),
        .bus_ADL_out(adl_out),
        .metaclock(metaclock)
    );

    // A model of the two stages, both powering up as 0. On each metaclock
    // edge, the input latch takes SB while SB/S is high. Otherwise, while S/S
    // is high, it takes the output latch's node: the output latch, wired-ANDed
    // with SB while S/SB joins them and with ADL while S/ADL does. The output
    // latch takes the input latch's old value while Phi2 is high.
    reg [7:0] f_input = 8'b0;
    reg [7:0] f_output = 8'b0;
    wire [7:0] f_node = f_output & (s_sb ? sb_in : 8'hff) & (s_adl ? adl_in : 8'hff);
    always @(posedge metaclock) begin
        if (sb_s) f_input <= sb_in;
        else if (s_s) f_input <= f_node;
        if (phi2) f_output <= f_input;
    end

    always @* begin
        check_sb: assert (sb_out == (s_sb ? f_output : 8'hff));
        check_adl: assert (adl_out == (s_adl ? f_output : 8'hff));
    end

    reg f_past_valid = 1'b0;
    always @(posedge metaclock) f_past_valid <= 1'b1;

    always @(posedge metaclock) begin
        if (f_past_valid) begin
            // A value loaded from SB reaches the outputs during a later Phi2
            reach_load: cover (!$past(sb_s) && $past(phi2) && s_adl
                && adl_out != 8'b0 && adl_out != 8'hff);
            // JSR: S keeps driving its old value onto ADL while it loads a
            // new one
            reach_old_while_loading: cover ($past(sb_s) && !$past(phi2) && s_adl
                && adl_out != 8'hff && adl_out != f_input);
            reach_sb_only: cover (s_sb && !s_adl && sb_out != 8'hff);
            // The refresh keeps S's value while S drives no bus
            reach_refresh: cover ($past(s_s) && !$past(s_sb) && !$past(s_adl)
                && $past(phi2) && s_adl && adl_out != 8'b0 && adl_out != 8'hff);
            // LAS: the refresh takes S AND the rest of SB back into S
            reach_refresh_through_sb: cover ($past(s_s) && $past(s_sb)
                && $past(sb_in) != 8'hff && f_input != $past(f_output)
                && f_input != 8'b0);
        end
    end
endmodule

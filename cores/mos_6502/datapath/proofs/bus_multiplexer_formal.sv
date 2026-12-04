// Properties of the bus multiplexer, for every possible input at one
// instant. Each drive_* input is every driver of that bus already ANDed
// together by the datapath, so a 1 means nothing pulls that bit low.
//
// The model is written in terms of what pulls each bit low. A bit of a bus
// reads 0 exactly when something on the node it belongs to pulls it low:
// its own drivers, its open drain MOSFETs, or any bus the pass MOSFETs join
// it to. SB/DB and SB/ADH join SB to DB and ADH, and DL/DB, DL/ADH and
// DL/ADL join the data input latch's own node (drive_dl) to DB, ADH and ADL,
// so buses can also be joined through SB or through the latch's node.
module bus_multiplexer_formal (
    input [7:0] drive_sb,
    input [7:0] drive_db,
    input [7:0] drive_adh,
    input [7:0] drive_adl,
    input [7:0] drive_dl,
    input sb_db,
    input sb_adh,
    input dl_db,
    input dl_adh,
    input dl_adl,
    input zero_adl0,
    input zero_adl1,
    input zero_adl2,
    input zero_adh0,
    input zero_adh_1_7
);
    wire [7:0] bus_sb;
    wire [7:0] bus_db;
    wire [7:0] bus_adh;
    wire [7:0] bus_adl;

    bus_multiplexer dut (
        .drive_SB(drive_sb),
        .drive_DB(drive_db),
        .drive_ADH(drive_adh),
        .drive_ADL(drive_adl),
        .drive_DL(drive_dl),
        .connect_SB_DB(sb_db),
        .connect_SB_ADH(sb_adh),
        .connect_DL_DB(dl_db),
        .connect_DL_ADH(dl_adh),
        .connect_DL_ADL(dl_adl),
        .clear_0_ADL0(zero_adl0),
        .clear_0_ADL1(zero_adl1),
        .clear_0_ADL2(zero_adl2),
        .clear_0_ADH0(zero_adh0),
        .clear_0_ADH_1_7(zero_adh_1_7),
        .bus_SB(bus_sb),
        .bus_DB(bus_db),
        .bus_ADH(bus_adh),
        .bus_ADL(bus_adl)
    );

    // The bits each bus's own drivers and open drain MOSFETs pull low
    wire [7:0] low_sb = ~drive_sb;
    wire [7:0] low_db = ~drive_db;
    wire [7:0] low_adh = ~drive_adh | {{7{zero_adh_1_7}}, zero_adh0};
    wire [7:0] low_adl = ~drive_adl | {5'b0, zero_adl2, zero_adl1, zero_adl0};
    wire [7:0] low_dl = ~drive_dl;

    // The five nodes, {latch, ADL, ADH, DB, SB}, and the five pass MOSFETs,
    // {DL/ADL, DL/ADH, DL/DB, SB/ADH, SB/DB}
    wire [39:0] f_low = {low_dl, low_adl, low_adh, low_db, low_sb};
    wire [4:0] f_on = {dl_adl, dl_adh, dl_db, sb_adh, sb_db};
    // One round of sharing: each node takes the bits pulled low on every
    // node a pass MOSFET that's on joins it to. Five nodes are at most four
    // MOSFETs apart, so four rounds leave each node with every bit pulled
    // low anywhere on the nodes joined to it.
    function [39:0] share(input [39:0] low, input [4:0] on);
        share = {
            low[39:32] | (on[2] ? low[15:8] : 8'b0) | (on[3] ? low[23:16] : 8'b0)
                | (on[4] ? low[31:24] : 8'b0),
            low[31:24] | (on[4] ? low[39:32] : 8'b0),
            low[23:16] | (on[1] ? low[7:0] : 8'b0) | (on[3] ? low[39:32] : 8'b0),
            low[15:8] | (on[0] ? low[7:0] : 8'b0) | (on[2] ? low[39:32] : 8'b0),
            low[7:0] | (on[0] ? low[15:8] : 8'b0) | (on[1] ? low[23:16] : 8'b0)};
    endfunction
    wire [39:0] f_low_node = share(share(share(share(f_low, f_on), f_on), f_on), f_on);

    always @* begin
        check_sb: assert (bus_sb == ~f_low_node[7:0]);
        check_db: assert (bus_db == ~f_low_node[15:8]);
        check_adh: assert (bus_adh == ~f_low_node[23:16]);
        check_adl: assert (bus_adl == ~f_low_node[31:24]);

        // A bus joined to SB through a pass MOSFET always reads the same as
        // SB, so DB and ADH are joined through SB when both are on
        if (sb_db) check_sb_db_joined: assert (bus_db == bus_sb);
        if (sb_adh) check_sb_adh_joined: assert (bus_adh == bus_sb);
        // Two buses joined to the latch's node read the same
        if (dl_db && dl_adh) check_db_adh_joined: assert (bus_db == bus_adh);
        if (dl_db && dl_adl) check_db_adl_joined: assert (bus_db == bus_adl);
        if (dl_adh && dl_adl) check_adh_adl_joined: assert (bus_adh == bus_adl);
        // Only the latch's node reaches ADL from another bus
        if (!dl_adl) check_adl_isolated: assert (bus_adl == (drive_adl
            & {5'h1f, ~zero_adl2, ~zero_adl1, ~zero_adl0}));
        // The latch reaches no bus while its pass MOSFETs are off
        if (!dl_db && !dl_adh && !dl_adl) check_latch_isolated: assert (
            bus_sb == ~(low_sb | (sb_db ? low_db : 8'b0) | (sb_adh ? low_adh : 8'b0)));

        // Every bus idle: all precharged
        reach_idle: cover (bus_sb == 8'hff && bus_db == 8'hff
            && bus_adh == 8'hff && bus_adl == 8'hff && !sb_db && !sb_adh);
        // The open drain MOSFETs alone form the low byte of the NMI vector
        // (0xFFFA) and a zero page high byte
        reach_nmi_vector: cover (drive_adl == 8'hff && bus_adl == 8'hfa);
        reach_zero_page: cover (drive_adh == 8'hff && !sb_adh
            && bus_adh == 8'h00);
        // Something on DB pulls SB low through SB/DB
        reach_db_into_sb: cover (sb_db && !sb_adh && low_sb == 8'b0
            && bus_sb != 8'hff);
        // ADH pulls DB low through SB, with both pass MOSFETs on
        reach_adh_into_db: cover (sb_db && sb_adh && low_sb == 8'b0
            && low_db == 8'b0 && bus_db != 8'hff);
        // DB stays apart from SB while SB/DB is off
        reach_isolated: cover (!sb_db && bus_db != bus_sb);
        // DB pulls ADH low through the latch's node (PCL during a reset hold)
        reach_db_into_adh: cover (dl_db && dl_adh && !sb_db && !sb_adh
            && low_adh == 8'b0 && low_dl == 8'b0 && bus_adh != 8'hff);
        // The latch reaches SB through DB
        reach_latch_into_sb: cover (sb_db && dl_db && !sb_adh && !dl_adh
            && !dl_adl && low_sb == 8'b0 && low_db == 8'b0 && bus_sb != 8'hff);
        // SB reaches ADL through ADH and the latch's node, three pass
        // MOSFETs away
        reach_sb_into_adl: cover (sb_adh && dl_adh && dl_adl && !sb_db && !dl_db
            && low_adh == 8'b0 && low_dl == 8'b0 && low_adl == 8'b0
            && bus_adl != 8'hff);
    end
endmodule

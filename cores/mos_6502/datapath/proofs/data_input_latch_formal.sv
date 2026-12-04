// Properties of the data input latch, checked on every metaclock edge. The
// pass MOSFETs that join it to DB, ADH and ADL are the bus multiplexer's, so
// the latch only outputs its value.
module data_input_latch_formal (
    input metaclock,
    input load,
    input [7:0] data_in
);
    wire [7:0] data_out;

    data_input_latch dut (
        .load(load),
        .data_in(data_in),
        .data_out(data_out),
        .metaclock(metaclock)
    );

    // A model of the latch: it powers up as 0, takes the data pins on each
    // metaclock edge while load (Phi2) is high, and holds otherwise
    reg [7:0] f_value = 8'b0;
    always @(posedge metaclock) begin
        if (load) f_value <= data_in;
    end

    always @* begin
        check_value: assert (data_out == f_value);
    end

    reg f_past_valid = 1'b0;
    always @(posedge metaclock) f_past_valid <= 1'b1;

    always @(posedge metaclock) begin
        if (f_past_valid) begin
            reach_load: cover ($past(load) && data_out != 8'b0
                && data_out == $past(data_in));
            // The latch keeps the value from the end of Phi2 while the pins
            // change
            reach_hold: cover (!$past(load) && data_out != 8'b0
                && data_out != $past(data_in));
        end
    end
endmodule

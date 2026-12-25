    // Included inside tt_um_lanes for the formal run only.
    // SRAM read ports are unconstrained. Only the first edge requires reset.
    reg past_valid = 0, two_edges = 0, past_clear;
    reg [7:0] past_data, past_enable;
    always @(posedge clk) begin
        past_valid <= 1;
        two_edges <= past_valid;
        past_clear <= clear;
        past_data <= uio_out;
        past_enable <= uio_oe;
    end
    always @* begin
        if (!past_valid) assume(!rst_n);
        if (past_valid) begin
            assert(!(run && image));
            if (past_clear) assert(!run && uio_oe == 0);
            if (!run) assert(uio_oe == 0);
            assert(((uio_out[6:0] ^ {7{reply}}) & uio_oe[6:0] & owned) == 0);
            assert((uio_oe[6:0] & owned) == (owned & {7{driving}}));
        end
        if (two_edges) assert(((past_data ^ uio_out) & past_enable & ~uio_oe) == 0);
    end

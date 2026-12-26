    // Compare the permission bit with independent state predicates. Track
    // the previous cycle to check the actual registered RUN and pin behavior.
    reg last_denied, last_permit, last_running;
    wire guard_conditions = crc_digits == 4 && !malformed_crc &&
                            has_payload && expected_crc == image_crc;
    always @(posedge clk) begin
        last_denied <= !clear && start && !run && !starting;
        last_permit <= !clear && start && image && guard_conditions;
        last_running <= run;
    end
    always @* if (past_valid) begin
        assert(!crc_ready || guard_conditions);
        if (last_denied) assert(rejected_start && !run && uio_oe == 0);
        if (run && !last_running) assert(last_permit);
        if (rejected_start) assert(!run && uio_oe == 0);
    end

    // Candidate only. BEGIN, four command nibbles 4x (MSB first), image
    // bytes, START. The command prefix also works on the slow strobe port.
    // Once the first payload byte arrives, changing the checksum is illegal.
    function automatic [15:0] crc_byte(input [15:0] state, input [7:0] value);
        integer k;
        reg [15:0] v;
        begin
            v = state ^ {value, 8'b0};
            for (k = 0; k < 8; k = k + 1)
                v = {v[14:0], 1'b0} ^ (v[15] ? 16'h1021 : 16'h0000);
            crc_byte = v;
        end
    endfunction
    reg [15:0] image_crc, expected_crc;
    reg [2:0] crc_digits;
    reg malformed_crc, rejected_start, has_payload;
    wire crc_ready = has_payload && !malformed_crc && crc_digits == 4 &&
                     image_crc == expected_crc;
    wire starting = start && !run && image && configured && |loaded &&
                    header == 0 && part == 0 && profile_ok && crc_ready;
    always @(posedge clk) begin
        if (clear || new_image) begin
            image_crc <= 16'hffff;
            expected_crc <= 0;
            crc_digits <= 0;
            malformed_crc <= 0;
            rejected_start <= 0;
            has_payload <= 0;
        end else if (!run && start) begin
            rejected_start <= !starting;
        end else if (image && fresh) begin
            if (is_data) begin
                has_payload <= 1;
                image_crc <= crc_byte(image_crc, ui_in);
                if (crc_digits != 4) malformed_crc <= 1;
            end else if (code[7:4] == 4'h4) begin
                if (has_payload || crc_digits == 4) malformed_crc <= 1;
                else begin
                    expected_crc <= {expected_crc[11:0], code[3:0]};
                    crc_digits <= crc_digits + 1'b1;
                end
            end else if (code != 0 && code[7:3] != 5'b01110)
                malformed_crc <= 1;
        end
    end

    // This experiment uses the spare MSB of the three-group lane-count byte.
    // All seven input pins share the policy. Never branch off the first flop.
    reg qualify_four;
    reg [PINS-1:0] prior1, prior2, prior3;
    wire [PINS-1:0] four_high = synced & prior1 & prior2 & prior3;
    wire [PINS-1:0] any_high = synced | prior1 | prior2 | prior3;
    wire [PINS-1:0] sensed = qualify_four ? four_high | (earlier & any_high) : synced;
    always @(posedge clk) begin
        prior1 <= synced;
        prior2 <= prior1;
        prior3 <= prior2;
        if (clear || new_image) qualify_four <= 0;
        else if (payload && where == 6'h20 && part == 2) qualify_four <= ui_in[7];
    end

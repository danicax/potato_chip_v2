"""Generate a write-through version while keeping the nine original maps reproducible."""


def source(text):
    def edit(old, new):
        nonlocal text
        if text.count(old)!=1:
            raise ValueError("unexpected context for mirror")
        text = text.replace(old, new)

    edit('input wire rx, input wire [7:0] din,\n    output wire enabled',
         '''input wire rx, input wire [7:0] din,
    input wire commit, input wire [3:0] entry, input wire [7:0] new_data,
    output wire enabled''')
    edit('4: if (TABLE) bytes', '4: if (TABLE && !enabled) bytes')
    edit('                5: control <= value;\n                default: begin end\n            endcase',
         '''                5: control <= value;
                default: begin end
            endcase
            // Commit on the same edge as the SRAM store. A matching sample
            // on that edge reads the prior value. No forwarding dependency.
            if (commit && enabled) bytes[entry] <= new_data;''')
    edit('.value(value), .rx(rx), .din(command), .enabled(enabled)',
         '''.value(value), .rx(rx), .din(command),
            .commit(store && !load && (&addr[7:3])), .entry({~addr[2:0], store_high}),
            .new_data(store_value[7:0]), .enabled(enabled)''')
    return text

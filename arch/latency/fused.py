"""A lane ISA trial with one implicit output port, PUT 7.

The original opcodes, turn schedule, single-ported SRAM and instruction
decoder remain in use. Operands follow S13 conventions. These new words use
bits [25:20] for opcode and [19:18] for the destination register R.

41 RXALU R, X, fn    R <- input fn X, waiting for input
42 TXALU R, X, fn    R <- old R fn X
43 RXIF  R, X, L     R <- input, branch to L if input & X is nonzero
44 RXLD  R, base, M  R <- SRAM16[(base + (input & M)) mod 256]

RXALU, TXALU and RXLD copy the result to PUT 7 if bit 14 is set. The ALU
function [13:12] selects ADD/AND/OR/XOR. X is a register or 12-bit literal.
RXIF uses the standard IF label and mask encoding. RXLD's 8-bit mask M
occupies [7:0] and base in [17:16] names A, B, S or constant zero. Access
and arrival use the existing LD pipeline, including single-lane stalls.
No new ALU operation is specific to a particular pin protocol.
"""
from pathlib import Path

from chip import asm

LANE = Path(__file__).resolve().parents[2] / 'chip' / 'rtl' / 'lane_group.sv'
RXALU, TXALU, RXIF, RXLD = 41, 42, 43, 44


def source():
    text = LANE.read_text()

    def edit(before, after):
        nonlocal text
        if text.count(before) != 1:
            raise ValueError(f'expected one site for {before!r}')
        text = text.replace(before, after)

    edit('UNTIL=40,', 'UNTIL=40, RXALU=41, TXALU=42, RXIF=43, RXLD=44,')
    edit('wire no_word = op == TAKE && !sent_valid;', '''wire receive_word = op == TAKE || op == RXALU || op == RXIF || op == RXLD;
    wire no_word = receive_word && !sent_valid;
    wire fused = op == RXALU || op == TXALU;
    wire [15:0] lhs = op == RXALU ? sent_word : r;
    reg [15:0] fused_value;
    always @* begin
        case (word[13:12])
            2'd0: fused_value = lhs + x;
            2'd1: fused_value = lhs & x;
            2'd2: fused_value = lhs | x;
            default: fused_value = lhs ^ x;
        endcase
    end''')
    edit(' // `take` is the only instruction that waits for something outside','')
    edit('wire taken = op == GOTO', 'wire taken = (op == RXIF && |(sent_word & x)) || op == GOTO')
    edit('op >= DRIVE && op <= UNTIL', 'op >= DRIVE && op <= RXLD')
    edit('TAKE: result = sent_word;', '''TAKE, RXIF: result = sent_word;
            RXALU, TXALU: result = fused_value;''')
    edit('|| op == IN)) || arrives;', '|| op == IN || fused || op == RXIF)) || arrives;')
    edit('wire [7:0] data_addr = base + word[7:0];', '''wire [7:0] data_addr = base + (op == RXLD ? (sent_word[7:0] & word[7:0]) : word[7:0]);
    reg [LANES-1:0] reply_on_load;
    wire load_reply = run && arrives && reply_on_load[cur];
    wire forward = load_reply || (issue && fused && flag);''')
    edit('assign share_put = issue && op == PUT;', 'assign share_put = forward || (issue && op == PUT);')
    edit('assign share_index = word[2:0];', "assign share_index = forward ? 3'd7 : word[2:0];")
    edit('assign share_value = r;', 'assign share_value = forward ? written : r;')
    edit('assign sent_take = issue && op == TAKE;', 'assign sent_take = issue && receive_word;')
    edit('arrive[i] <= 0;', 'arrive[i] <= 0;\n                reply_on_load[i] <= 0;')
    edit('(op >= IFEQ && op <= WAITT) ?', '((op >= IFEQ && op <= WAITT) || op == RXIF) ?')
    edit('LD, ST: access[i] <= 1;', '''LD, ST, RXLD: begin
                                access[i] <= 1;
                                reply_on_load[i] <= op == RXLD && flag;
                            end''')
    edit('target[i] <= op == LD || op == ST ?', 'target[i] <= op == LD || op == ST || op == RXLD ?')
    return '\n'.join(line.rstrip() for line in text.splitlines()) + '\n'


def alu(op, dest, fn, x, send=True):
    """Emit encoded receive/ordinary ALU words, optionally transmitting the result."""
    if op not in (RXALU, TXALU):
        raise ValueError(op)
    func = ('add', 'and', 'or', 'xor').index(fn)
    operands = asm.encode('add', (dest, x), 1)
    return op << 20 | operands | func << 12 | int(send) << 14


def rxif(dest, mask, label):
    fields = asm.encode('if', (dest, '&', mask, label), 1)
    return RXIF << 20 | (fields & ~(63 << 20))


def rxld(dest, base, mask, send=True):
    if not 0 <= mask <= 255:
        raise ValueError(mask)
    fields = asm.encode('ld', (dest, base, mask), 1)
    return RXLD << 20 | (fields & ~(63 << 20)) | int(send) << 14


def words(name):
    def encode(op, *args):
        return asm.encode(op, args, 1)

    # PC 0 dispatches lane 0 to PC 1, the rest to the unmodified busy loop.
    again = encode('goto', 1)
    if name == 'echo':
        body = [alu(RXALU, 'A', 'xor', 0), again]
    elif name == 'xor':
        body = [alu(RXALU, 'A', 'xor', 0xa5), again]
    elif name == 'state':
        body = [alu(RXALU, 'B', 'add', 'B'), again]
    elif name == 'register':
        body = [rxif('A', 128, 4), alu(TXALU, 'A', 'add', 'B'), again,
                alu(TXALU, 'A', 'and', 127), encode('mov', 'B', 'A'), again]
    elif name == 'lookup':
        body = [rxld('A', 0, 15), again]
    else:
        raise ValueError(name)
    background = len(body) + 1
    return [encode('if', 'B', '!=', 0, background), *body,
            encode('put', 'B', 6), encode('goto', background), asm.OPS['halt'] << 20]

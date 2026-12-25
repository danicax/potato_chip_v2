# Latency-first hybrid boundary

Each implementation exposes the same synthesis interface. Compile one bridge at a time.

```verilog
module bridge(input wire clk, run, input wire rx, input wire [7:0] din,
              output wire valid, output wire [7:0] word, input wire take,
              input wire tx, input wire [7:0] result, input wire grant,
              output wire send, output wire [7:0] dout, output wire overflow);
```

Both directions have an ordered queue with two slots. Sample all signals immediately before the rising edge. With run low, disable valid and send, then clear occupancy and overflow at the edge.

- RX accepts a byte on each rx pulse. Pop when valid and take are both high.
- TX accepts a byte on each tx pulse. Pop when send and grant are both high.
- The consumer may assert readiness on an empty queue. Retain the oldest offered byte during a stall. When full, a simultaneous pop frees room for the new byte. Without a pop, discard the incoming byte and set a sticky overflow flag shared by both directions.
- A bypass presents an arrival immediately on an empty queue. Consume it on that edge if the consumer is ready. Otherwise, store it. A registered direction always waits until the following cycle.

| Design | Empty RX | Empty TX |
|---|---|---|
| queued | register | register |
| rx | fall through | register |
| tx | register | fall through |
| both | fall through | fall through |

All designs see the same command receiver and response shifter, including two synchronization stages and one registered output. Check complete bytes before comparing worst-case latency across all lane phases and workloads. Record late or missing replies separately.

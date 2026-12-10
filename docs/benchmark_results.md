# Benchmark results

- Measured: 2026-12-07 22:25  ·  target: server on the same laptop (separate process, loopback network)
- Machine: Windows 10, AMD64 Family 21 Model 96 Stepping 1, AuthenticAMD, Python 3.14.6

## 1. Latency (direct message, sender -> receiver, 290 messages)

| Protocol | Average | Median | 95th percentile | Max |
|---|---|---|---|---|
| json | 9.38 ms | 7.257 ms | 16.393 ms | 158.166 ms |
| binary | 5.309 ms | 4.876 ms | 8.28 ms | 16.262 ms |

## 2. Protocol comparison: frame size

| Message | JSON bytes | Binary bytes | Binary saves |
|---|---|---|---|
| send (30-char text) | 142 | 84 | 41% |
| msg (30-char text) | 190 | 110 | 42% |
| ack | 87 | 43 | 51% |
| ping | 40 | 28 | 30% |
| presence (4 users) | 59 | 36 | 39% |

Encode / decode cost of one `msg` (Python, average of 20,000 runs):

| Protocol | Encode | Decode |
|---|---|---|
| json | 20.94 µs | 11.4 µs |
| binary | 20.86 µs | 18.11 µs |

## Matched comparison: direct chat vs two-member group (290 samples each)

| Protocol | Direct mean | Group mean |
|---|---|---|
| json | 9.38 ms | 7.487 ms |
| binary | 5.309 ms | 8.362 ms |

## 3. Throughput, loss and duplicates (1000 messages sent back-to-back + 50 deliberate resends)

| Protocol | Time | Messages/s | Received | Lost | Duplicates shown |
|---|---|---|---|---|---|
| json | 7.131 s | 140 | 1000 | 0 | 0 |
| binary | 7.52 s | 133 | 1000 | 0 | 0 |

## 4. Scalability: group fan-out latency (until the LAST member receives)

| Group members | Average | Median | 95th percentile |
|---|---|---|---|
| 2 | 11.564 ms | 12.108 ms | 13.865 ms |
| 4 | 15.742 ms | 14.95 ms | 18.992 ms |
| 8 | 9.934 ms | 9.765 ms | 13.99 ms |
| 16 | 8.999 ms | 9.374 ms | 11.292 ms |
| 32 | 14.491 ms | 14.483 ms | 17.596 ms |
| 64 | 23.494 ms | 23.246 ms | 27.771 ms |

## 5. History download on a new device (1000 stored messages)

| Protocol | Messages | Time | Complete |
|---|---|---|---|
| json | 1000 | 171.8 ms | yes |
| binary | 1000 | 191.3 ms | yes |

## 6. Offline catch-up (100 messages missed while offline)

| Protocol | Missed | Received on reconnect | Time | All present | Duplicates |
|---|---|---|---|---|---|
| json | 100 | 100 | 22.5 ms | yes | 0 |
| binary | 100 | 100 | 21.7 ms | yes | 0 |

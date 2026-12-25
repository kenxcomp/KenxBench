# Parse leaderboard

- Generated: 2026-12-25T17:08:55Z
- Harness version: 2
- Accuracy threshold: 85.0%
- List prices: per 1M tokens

## Kenotex parse

Cases: 15. Rounds: 3. Digest: cd5fec8f323f.

| Model | ID | Accuracy % | p50 ms | avg ms | p95 ms | USD per 1k | Estimated | Usage missing | Requests | Successes | Error rate | Valid schema | Bare JSON | Intent % | Field % | Hallucination | Strict schema | Leak gate | Threshold | Pareto | Input USD | Output USD | Priced |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Claude Haiku 5.5 | anthropic-claude-haiku-5.5 | 94.77 | 1642 | 1737 | 2299 | 1.442371 | no | no | 45 | 45 | 0.0000 | 1.0000 | 0.9333 | - | - | - | - | yes | yes | no | 0.1 | 0.5 | 2026-12-24 |
| DeepSeek Flash (V4.1) | deepseek-flash | 100.00 | 676 | 714 | 959 | 2.849580 | no | no | 45 | 45 | 0.0000 | 1.0000 | 1.0000 | - | - | - | - | yes | yes | yes | 0.3 | 1.2 | 2026-12-24 |
| Gemini 3.5 Flash-Lite | google-gemini-3.5-flash-lite | 93.46 | 2068 | 2040 | 2234 | 3.241929 | no | no | 45 | 44 | 0.0222 | 0.9778 | 0.1778 | - | - | - | - | yes | yes | no | 0.3 | 2.5 | 2026-12-24 |
| Gemini 3.8 Flash | google-gemini-3.8-flash | 99.35 | 3887 | 4776 | 8161 | 7.742850 | no | no | 45 | 45 | 0.0000 | 1.0000 | 0.6889 | - | - | - | - | yes | yes | no | 0.75 | 3.75 | 2026-12-25 |
| MiniMax M3.1 Flash | minimax-m3.1-flash | 95.42 | 2252 | 2180 | 3076 | 1.456370 | no | no | 45 | 45 | 0.0000 | 1.0000 | 1.0000 | - | - | - | - | yes | yes | no | 0.15 | 0.6 | 2026-12-24 |
| GPT-6 Luna | openai-gpt-6-luna | 99.35 | 2579 | 2649 | 3380 | 0.946891 | no | no | 45 | 45 | 0.0000 | 1.0000 | 1.0000 | - | - | - | - | yes | yes | yes | 0.1 | 0.5 | 2026-12-24 |
| Hunyuan Hy4.1 Flash | tencent-hy4-flash | 96.08 | 1425 | 1543 | 2510 | 0.701481 | no | no | 45 | 45 | 0.0000 | 1.0000 | 1.0000 | - | - | - | - | yes | yes | yes | 0.074593 | 0.298374 | 2026-12-25 |
| Doubao Seed 2.1 Lite | volcengine-doubao-seed-2.1-lite | 97.39 | 2380 | 2449 | 3154 | 1.194387 | no | no | 45 | 45 | 0.0000 | 1.0000 | 1.0000 | - | - | - | - | yes | yes | yes | 0.11935 | 0.402805 | 2026-12-24 |
| MiMo V2.6 Flash | xiaomi-mimo-v2.6-flash | 100.00 | 2584 | 2701 | 4331 | 1.324736 | no | no | 45 | 45 | 0.0000 | 1.0000 | 1.0000 | - | - | - | - | yes | yes | yes | 0.14 | 0.28 | 2026-12-25 |
| GLM-5.3 Flash | zhipu-glm-5.3-flash | 98.04 | 2103 | 2294 | 3626 | 1.370732 | no | no | 45 | 45 | 0.0000 | 1.0000 | 1.0000 | - | - | - | - | yes | yes | yes | 0.15 | 0.5 | 2026-12-24 |

## KenLedger parse

Cases: 31. Rounds: 3. Digest: 32bacb3b813b.

| Model | ID | Accuracy % | p50 ms | avg ms | p95 ms | USD per 1k | Estimated | Usage missing | Requests | Successes | Error rate | Valid schema | Bare JSON | Intent % | Field % | Hallucination | Strict schema | Leak gate | Threshold | Pareto | Input USD | Output USD | Priced |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Claude Haiku 5.5 | anthropic-claude-haiku-5.5 | 100.00 | 1586 | 1652 | 2037 | 0.416568 | no | no | 93 | 93 | 0.0000 | 1.0000 | 1.0000 | 100.00 | 100.00 | 0.0000 | 1.0000 | - | yes | no | 0.1 | 0.5 | 2026-12-24 |
| DeepSeek Flash (V4.1) | deepseek-flash | 100.00 | 446 | 475 | 638 | 0.789706 | no | no | 93 | 93 | 0.0000 | 1.0000 | 1.0000 | 100.00 | 100.00 | 0.0000 | 1.0000 | - | yes | yes | 0.3 | 1.2 | 2026-12-24 |
| Gemini 3.5 Flash-Lite | google-gemini-3.5-flash-lite | 99.60 | 1724 | 1722 | 1814 | 0.889009 | no | no | 93 | 93 | 0.0000 | 1.0000 | 1.0000 | 100.00 | 99.66 | 0.0101 | 0.9892 | - | yes | no | 0.3 | 2.5 | 2026-12-24 |
| Gemini 3.8 Flash | google-gemini-3.8-flash | 100.00 | 2787 | 3890 | 9780 | 2.206379 | no | no | 93 | 93 | 0.0000 | 1.0000 | 1.0000 | 100.00 | 100.00 | 0.0000 | 1.0000 | - | yes | no | 0.75 | 3.75 | 2026-12-25 |
| MiniMax M3.1 Flash | minimax-m3.1-flash | 99.80 | 1403 | 1715 | 3682 | 0.428485 | no | no | 93 | 93 | 0.0000 | 1.0000 | 1.0000 | 100.00 | 99.66 | 0.0000 | 1.0000 | - | yes | no | 0.15 | 0.6 | 2026-12-24 |
| GPT-6 Luna | openai-gpt-6-luna | 100.00 | 1674 | 1733 | 2243 | 0.272099 | no | no | 93 | 93 | 0.0000 | 1.0000 | 1.0000 | 100.00 | 100.00 | 0.0000 | 1.0000 | - | yes | yes | 0.1 | 0.5 | 2026-12-24 |
| Hunyuan Hy4.1 Flash | tencent-hy4-flash | 99.40 | 867 | 1048 | 2282 | 0.193911 | no | no | 93 | 93 | 0.0000 | 1.0000 | 1.0000 | 100.00 | 98.98 | 0.0000 | 1.0000 | - | yes | yes | 0.074593 | 0.298374 | 2026-12-25 |
| Doubao Seed 2.1 Lite | volcengine-doubao-seed-2.1-lite | 99.60 | 1579 | 1641 | 2544 | 0.329313 | no | no | 93 | 93 | 0.0000 | 1.0000 | 1.0000 | 100.00 | 100.00 | 0.0000 | 0.9892 | - | yes | yes | 0.11935 | 0.402805 | 2026-12-24 |
| MiMo V2.6 Flash | xiaomi-mimo-v2.6-flash | 100.00 | 1085 | 1164 | 2133 | 0.370442 | no | no | 93 | 93 | 0.0000 | 1.0000 | 1.0000 | 100.00 | 100.00 | 0.0000 | 1.0000 | - | yes | yes | 0.14 | 0.28 | 2026-12-25 |
| GLM-5.3 Flash | zhipu-glm-5.3-flash | 99.80 | 1152 | 1195 | 1751 | 0.387179 | no | no | 93 | 93 | 0.0000 | 1.0000 | 1.0000 | 100.00 | 99.66 | 0.0000 | 1.0000 | - | yes | no | 0.15 | 0.5 | 2026-12-24 |

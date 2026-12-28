### Automated LLM & RAG Benchmark (`golden_dataset.json` v1.0.0)

| Model | Extraction Category Acc | Structured Field Acc | HITL / Guardrail Acc | Tool Routing Acc | RAG Grounding & Citations | Avg Latency | P95 Latency | Est. Cost / 1k Calls |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `gemini-3.5-flash-lite` | 100.0% (8/8) | 100.0% (8/8) | 100.0% (8/8) | 100.0% (5/5) | 100.0% (5/5) | 5896 ms | 18125 ms | $0.2236 |
| `gemini-3.1-flash-lite` | 100.0% (8/8) | 100.0% (8/8) | 100.0% (8/8) | 100.0% (5/5) | 80.0% (4/5) | 3452 ms | 15473 ms | $0.2103 |

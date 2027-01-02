# SelfHostCalc — Open-Source AI Self-Hosting Hardware & VRAM Benchmarks

> **Live Interactive Calculators & Docker Compose Generator:** [https://super-cz.github.io/selfhost-ai-calc/](https://super-cz.github.io/selfhost-ai-calc/)  
> **Live LLM API Cost & Latency Matrix:** [https://super-cz.github.io/selfhost-ai-calc/llm-pricing/](https://super-cz.github.io/selfhost-ai-calc/llm-pricing/)

Automated daily benchmarks sizing real-world **RAM, vCPU, NVMe storage, and GPU VRAM** for self-hosted AI Agents, MCP Servers, Workflow Engines, RAG Databases, and Local LLM Runners — paired with hardened `docker-compose.yml` generators and daily US-node API pricing probes.

---

## Verified Self-Hosting Sizing Matrix (35 Tools)

| Tool Calculator | Category | Min RAM | Base CPU | GPU Needed | Cheapest Matched Host | Interactive Tool |
| :--- | :--- | ---: | ---: | :--- | :--- | :--- |
| [`n8n`](https://super-cz.github.io/selfhost-ai-calc/tools/n8n/) | Workflow Automation | 2.0 GB | 2 vCPU | Optional | $4.59/mo (Hetzner CX22) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/n8n/) |
| [`ollama`](https://super-cz.github.io/selfhost-ai-calc/tools/ollama/) | LLM Inference | 16.0 GB | 4 vCPU | Yes (6GB+) | $158.00/mo (Vast.ai RTX 3090 (24GB)) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/ollama/) |
| [`dify`](https://super-cz.github.io/selfhost-ai-calc/tools/dify/) | AI Agents | 8.0 GB | 4 vCPU | Optional | $8.49/mo (Hetzner CX32) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/dify/) |
| [`open-webui`](https://super-cz.github.io/selfhost-ai-calc/tools/open-webui/) | AI Agents | 4.0 GB | 2 vCPU | Optional | $4.59/mo (Hetzner CX22) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/open-webui/) |
| [`vllm`](https://super-cz.github.io/selfhost-ai-calc/tools/vllm/) | LLM Inference | 32.0 GB | 8 vCPU | Yes (8GB+) | $158.00/mo (Vast.ai RTX 3090 (24GB)) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/vllm/) |
| [`worldmonitor`](https://super-cz.github.io/selfhost-ai-calc/tools/worldmonitor/) | MCP Servers | 4.0 GB | 2 vCPU | Optional | $4.59/mo (Hetzner CX22) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/worldmonitor/) |
| [`crawl4ai`](https://super-cz.github.io/selfhost-ai-calc/tools/crawl4ai/) | MCP Servers | 4.0 GB | 2 vCPU | Optional | $4.59/mo (Hetzner CX22) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/crawl4ai/) |
| [`litellm`](https://super-cz.github.io/selfhost-ai-calc/tools/litellm/) | AI Gateway | 2.0 GB | 2 vCPU | Optional | $4.59/mo (Hetzner CX22) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/litellm/) |
| [`trendradar`](https://super-cz.github.io/selfhost-ai-calc/tools/trendradar/) | MCP Servers | 2.0 GB | 2 vCPU | Optional | $4.59/mo (Hetzner CX22) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/trendradar/) |
| [`nanobot`](https://super-cz.github.io/selfhost-ai-calc/tools/nanobot/) | AI Agents | 2.0 GB | 2 vCPU | Optional | $4.59/mo (Hetzner CX22) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/nanobot/) |
| [`tooljet`](https://super-cz.github.io/selfhost-ai-calc/tools/tooljet/) | Workflow Automation | 4.0 GB | 2 vCPU | Optional | $4.59/mo (Hetzner CX22) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/tooljet/) |
| [`next-ai-draw-io`](https://super-cz.github.io/selfhost-ai-calc/tools/next-ai-draw-io/) | MCP Servers | 2.0 GB | 2 vCPU | Optional | $4.59/mo (Hetzner CX22) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/next-ai-draw-io/) |
| [`qdrant`](https://super-cz.github.io/selfhost-ai-calc/tools/qdrant/) | RAG & Vector DB | 2.0 GB | 2 vCPU | Optional | $4.59/mo (Hetzner CX22) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/qdrant/) |
| [`activepieces`](https://super-cz.github.io/selfhost-ai-calc/tools/activepieces/) | MCP Servers | 4.0 GB | 2 vCPU | Optional | $4.59/mo (Hetzner CX22) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/activepieces/) |
| [`toonflow-app`](https://super-cz.github.io/selfhost-ai-calc/tools/toonflow-app/) | Workflow Automation | 4.0 GB | 4 vCPU | Optional | $8.49/mo (Hetzner CX32) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/toonflow-app/) |
| [`autoclip`](https://super-cz.github.io/selfhost-ai-calc/tools/autoclip/) | MCP Servers | 4.0 GB | 4 vCPU | Optional | $8.49/mo (Hetzner CX32) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/autoclip/) |
| [`ffmpeg-skill`](https://super-cz.github.io/selfhost-ai-calc/tools/ffmpeg-skill/) | MCP Servers | 4.0 GB | 4 vCPU | Optional | $8.49/mo (Hetzner CX32) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/ffmpeg-skill/) |
| [`trail-code`](https://super-cz.github.io/selfhost-ai-calc/tools/trail-code/) | MCP Servers | 2.0 GB | 2 vCPU | Optional | $4.59/mo (Hetzner CX22) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/trail-code/) |
| [`arcreel`](https://super-cz.github.io/selfhost-ai-calc/tools/arcreel/) | AI Agents | 4.0 GB | 2 vCPU | Optional | $4.59/mo (Hetzner CX22) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/arcreel/) |
| [`skillhub`](https://super-cz.github.io/selfhost-ai-calc/tools/skillhub/) | AI Agents | 8.0 GB | 4 vCPU | Optional | $8.49/mo (Hetzner CX32) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/skillhub/) |
| [`edgeever`](https://super-cz.github.io/selfhost-ai-calc/tools/edgeever/) | AI Agents | 2.0 GB | 2 vCPU | Optional | $4.59/mo (Hetzner CX22) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/edgeever/) |
| [`thesvg`](https://super-cz.github.io/selfhost-ai-calc/tools/thesvg/) | MCP Servers | 4.0 GB | 2 vCPU | Optional | $4.59/mo (Hetzner CX22) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/thesvg/) |
| [`kordoc`](https://super-cz.github.io/selfhost-ai-calc/tools/kordoc/) | MCP Servers | 2.0 GB | 2 vCPU | Optional | $4.59/mo (Hetzner CX22) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/kordoc/) |
| [`gortex`](https://super-cz.github.io/selfhost-ai-calc/tools/gortex/) | MCP Servers | 4.0 GB | 2 vCPU | Optional | $4.59/mo (Hetzner CX22) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/gortex/) |
| [`mediary-scout`](https://super-cz.github.io/selfhost-ai-calc/tools/mediary-scout/) | AI Agents | 4.0 GB | 2 vCPU | Optional | $4.59/mo (Hetzner CX22) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/mediary-scout/) |
| [`memory-os`](https://super-cz.github.io/selfhost-ai-calc/tools/memory-os/) | RAG & Vector DB | 4.0 GB | 2 vCPU | Optional | $4.59/mo (Hetzner CX22) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/memory-os/) |
| [`crucible`](https://super-cz.github.io/selfhost-ai-calc/tools/crucible/) | MCP Servers | 4.0 GB | 2 vCPU | Optional | $4.59/mo (Hetzner CX22) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/crucible/) |
| [`rome`](https://super-cz.github.io/selfhost-ai-calc/tools/rome/) | AI Agents | 4.0 GB | 4 vCPU | Optional | $8.49/mo (Hetzner CX32) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/rome/) |
| [`shopkeeper-agent`](https://super-cz.github.io/selfhost-ai-calc/tools/shopkeeper-agent/) | RAG & Vector DB | 8.0 GB | 4 vCPU | Optional | $8.49/mo (Hetzner CX32) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/shopkeeper-agent/) |
| [`aide`](https://super-cz.github.io/selfhost-ai-calc/tools/aide/) | AI Agents | 4.0 GB | 2 vCPU | Optional | $4.59/mo (Hetzner CX22) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/aide/) |
| [`molio`](https://super-cz.github.io/selfhost-ai-calc/tools/molio/) | MCP Servers | 4.0 GB | 2 vCPU | Optional | $4.59/mo (Hetzner CX22) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/molio/) |
| [`flowplan`](https://super-cz.github.io/selfhost-ai-calc/tools/flowplan/) | Workflow Automation | 4.0 GB | 2 vCPU | Optional | $4.59/mo (Hetzner CX22) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/flowplan/) |
| [`rokbot`](https://super-cz.github.io/selfhost-ai-calc/tools/rokbot/) | AI Agents | 4.0 GB | 4 vCPU | Optional | $8.49/mo (Hetzner CX32) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/rokbot/) |
| [`gaia`](https://super-cz.github.io/selfhost-ai-calc/tools/gaia/) | Workflow Automation | 8.0 GB | 4 vCPU | Optional | $8.49/mo (Hetzner CX32) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/gaia/) |
| [`loom`](https://super-cz.github.io/selfhost-ai-calc/tools/loom/) | MCP Servers | 8.0 GB | 4 vCPU | Optional | $8.49/mo (Hetzner CX32) | [Open Calculator](https://super-cz.github.io/selfhost-ai-calc/tools/loom/) |

## Head-to-Head Comparisons

- [n8n vs dify](https://super-cz.github.io/selfhost-ai-calc/comparisons/n8n-vs-dify/) — RAM, GPU & TCO Matrix
- [open-webui vs dify](https://super-cz.github.io/selfhost-ai-calc/comparisons/open-webui-vs-dify/) — RAM, GPU & TCO Matrix
- [ollama vs litellm](https://super-cz.github.io/selfhost-ai-calc/comparisons/ollama-vs-litellm/) — RAM, GPU & TCO Matrix
- [qdrant vs dify](https://super-cz.github.io/selfhost-ai-calc/comparisons/qdrant-vs-dify/) — RAM, GPU & TCO Matrix
- [n8n vs crawl4ai](https://super-cz.github.io/selfhost-ai-calc/comparisons/n8n-vs-crawl4ai/) — RAM, GPU & TCO Matrix
- [flowplan vs gaia](https://super-cz.github.io/selfhost-ai-calc/comparisons/flowplan-vs-gaia/) — RAM, GPU & TCO Matrix
- [flowplan vs n8n](https://super-cz.github.io/selfhost-ai-calc/comparisons/flowplan-vs-n8n/) — RAM, GPU & TCO Matrix
- [flowplan vs tooljet](https://super-cz.github.io/selfhost-ai-calc/comparisons/flowplan-vs-tooljet/) — RAM, GPU & TCO Matrix
- [flowplan vs toonflow-app](https://super-cz.github.io/selfhost-ai-calc/comparisons/flowplan-vs-toonflow-app/) — RAM, GPU & TCO Matrix
- [gaia vs n8n](https://super-cz.github.io/selfhost-ai-calc/comparisons/gaia-vs-n8n/) — RAM, GPU & TCO Matrix
- [gaia vs tooljet](https://super-cz.github.io/selfhost-ai-calc/comparisons/gaia-vs-tooljet/) — RAM, GPU & TCO Matrix
- [gaia vs toonflow-app](https://super-cz.github.io/selfhost-ai-calc/comparisons/gaia-vs-toonflow-app/) — RAM, GPU & TCO Matrix

## Latest Daily LLM API Benchmark Snapshot (`2027-01-02`)

| Model ID | Input / 1M Tokens | Output / 1M Tokens | Context Window |
| :--- | ---: | ---: | ---: |
| `mistralai/mistral-nemo` | $0.029 | $0.030 | 131,072 |
| `mistralai/mistral-nemo:tee` | $0.030 | $0.030 | 131,072 |
| `google/gemma-3-4b-it` | $0.040 | $0.050 | 131,072 |
| `openai/gpt-oss-20b:batch` | $0.024 | $0.112 | 131,072 |
| `qwen/qwen4-35b-a3b` | $0.020 | $0.150 | 1,048,576 |
| `google/gemma-4-26b-a4b-it:tee` | $0.032 | $0.117 | 262,144 |

---

## Automated Architecture

1. **Daily Upstream Collector (`scripts/collect_queue.py`)**: Queries OpenRouter pricing + US API edge latencies and inspects trending self-hosted AI repositories (`Dockerfile`, `docker-compose.yml`, dependency manifests).
2. **Strict Schema & Content Gate (`scripts/validate_and_build.py`)**: Enforces numeric sizing coherence, valid YAML compose templates, verified troubleshooting signatures, and zero-placeholder editorial quality before publishing.
3. **Static Output & AI Search Indexing**: Generates zero-backend interactive HTML calculators, `sitemap.xml`, `llms.txt`, and submits IndexNow updates automatically.

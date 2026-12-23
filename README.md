# LLM Cost Radar

**Live, 100% auto-updating LLM API pricing tracker & monthly cost calculator.**

- **Live Dashboard:** https://adrotto2008.github.io/llm-cost-radar/
- **Free LLM APIs Page:** https://adrotto2008.github.io/llm-cost-radar/free-models.html
- **JSON Dataset:** https://adrotto2008.github.io/llm-cost-radar/api/prices.json
- **Last Updated:** `2026-12-23 14:28 UTC` (488 models tracked, 18 free)

---

## Top 10 Free LLM APIs Today

| # | Model ID | Name | Context | Input / Output (1M) |
|---|----------|------|---------|---------------------|
| 1 | `google/lyria-3-clip-preview` | Google: Lyria 3 Clip Preview | 1M | $0.00 / $0.00 |
| 2 | `google/lyria-3-pro-preview` | Google: Lyria 3 Pro Preview | 1M | $0.00 / $0.00 |
| 3 | `google/lyria-4` | Google: Lyria 4 | 1M | $0.00 / $0.00 |
| 4 | `particle-ai/particle-1:free` | Particle AI: Particle-1 (free) | 1M | $0.00 / $0.00 |
| 5 | `prime-intellect/intellect-4:free` | Prime Intellect: INTELLECT-4 (free) | 1M | $0.00 / $0.00 |
| 6 | `z-ai/glm-5.3:free` | Z.ai: GLM 5.3 (free) | 1M | $0.00 / $0.00 |
| 7 | `~z-ai/glm-latest:free` | Z.ai: GLM Latest (free) | 1M | $0.00 / $0.00 |
| 8 | `nvidia/nemotron-3-ultra-550b-a55b:free` | NVIDIA: Nemotron 3 Ultra (free) | 1M | $0.00 / $0.00 |
| 9 | `nvidia/nemotron-3.5-lightning:free` | NVIDIA: Nemotron 3.5 Lightning (free) | 1M | $0.00 / $0.00 |
| 10 | `nvidia/nemotron-3.5-super-vl:free` | NVIDIA: Nemotron 3.5 Super VL (free) | 1M | $0.00 / $0.00 |

## Top 10 Cheapest Paid LLM APIs Today

| # | Model ID | Name | Context | Input / Output (1M) |
|---|----------|------|---------|---------------------|
| 1 | `mistralai/mistral-nemo` | Mistral: Mistral Nemo | 131K | $0.029 / $0.030 |
| 2 | `scaledown/extract` | ScaleDown: Extract | 1M | $0.040 / $0.00 |
| 3 | `scaledown/summarize` | ScaleDown: Summarize | 1M | $0.040 / $0.00 |
| 4 | `z-ai/glm-5.3-flash:batch` | Z.ai: GLM 5.3 Flash (batch) | 1M | $0.023 / $0.068 |
| 5 | `~deepseek/deepseek-flash-latest` | DeepSeek: DeepSeek Flash Latest | 1M | $0.020 / $0.100 |
| 6 | `deepseek/deepseek-v4.1-flash-1214` | DeepSeek: DeepSeek V4.1 Flash 1214 | 1M | $0.020 / $0.100 |
| 7 | `deepseek/deepseek-v4.1-flash-1214:batch` | DeepSeek: DeepSeek V4.1 Flash 1214 (batch) | 1M | $0.024 / $0.091 |
| 8 | `sao10k/l3-lunaris-8b` | Sao10K: Llama 3 8B Lunaris | 8K | $0.040 / $0.050 |
| 9 | `nvidia/nemotron-3.5-lightning` | NVIDIA: Nemotron 3.5 Lightning | 262K | $0.025 / $0.100 |
| 10 | `openai/gpt-oss-20b:batch` | OpenAI: gpt-oss-20b (batch) | 131K | $0.024 / $0.112 |

---

## How It Works

1. **Zero-dependency Python builder (`build.py`)** fetches live pricing from OpenRouter (`https://openrouter.ai/api/v1/models`).
2. **Rolling 30-day history (`data/history.json`)** detects new models and 24h price drops/increases.
3. **Static site (`docs/`)** is generated with an interactive monthly cost calculator, filters, 30 model SEO pages, JSON API, RSS feed, and XML sitemap.
4. **GitHub Actions (`.github/workflows/daily-update.yml`)** runs every day at `07:00 UTC` and commits updated prices automatically.

## Local Development

```bash
python build.py
python -m http.server 8000 --directory docs
```

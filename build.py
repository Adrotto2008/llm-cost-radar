#!/usr/bin/env python3
"""
LLM Cost Radar - Static Site & Data Pipeline Builder
Uses only Python standard library. Forces UTF-8 everywhere for Windows compatibility.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

ROOT_DIR = Path(__file__).resolve().parent
DATA_DIR = ROOT_DIR / "data"
DOCS_DIR = ROOT_DIR / "docs"
MODELS_DIR = DOCS_DIR / "models"
API_DIR = DOCS_DIR / "api"
ASSETS_DIR = DOCS_DIR / "assets"

OPENROUTER_API_URL = "https://openrouter.ai/api/v1/models"
MONETIZATION_FILE = ROOT_DIR / "monetization.json"
HISTORY_FILE = DATA_DIR / "history.json"
README_FILE = ROOT_DIR / "README.md"

MAX_HISTORY_DAYS = 30
SEO_MODEL_COUNT = 30


def load_monetization() -> dict[str, Any]:
    """Load monetization & site configuration from monetization.json."""
    default_cfg: dict[str, Any] = {
        "site_url": "https://adrotto2008.github.io/llm-cost-radar",
        "gumroad_pro_url": "https://gumroad.com/l/llm-cost-radar-pro-placeholder",
        "gumroad_pro_title": "LLM Cost Radar Pro Toolkit ($7)",
        "gumroad_pro_description": "Download historical CSV datasets, prompt cost-optimization templates, and budget alert scripts.",
        "sponsor_url": "https://example.com/sponsor-llm-cost-radar",
        "sponsor_title": "Sponsor LLM Cost Radar",
        "sponsor_description": "Reach AI engineers and founders comparing LLM API pricing every day.",
        "affiliates": [],
    }
    if MONETIZATION_FILE.exists():
        data = json.loads(MONETIZATION_FILE.read_text(encoding="utf-8"))
        default_cfg.update(data)

    # Auto-detect GitHub Pages URL when running in GitHub Actions if placeholder is still set
    gh_repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if gh_repo and "/" in gh_repo and "example.github.io" in default_cfg.get("site_url", ""):
        owner, repo = gh_repo.split("/", 1)
        default_cfg["site_url"] = f"https://{owner}.github.io/{repo}"

    default_cfg["site_url"] = default_cfg["site_url"].rstrip("/")
    return default_cfg


def fetch_openrouter_models() -> list[dict[str, Any]]:
    """Fetch live model catalog and pricing from OpenRouter without authentication."""
    req = urllib.request.Request(
        OPENROUTER_API_URL,
        headers={
            "User-Agent": "LLMCostRadar/1.0 (+https://github.com/llm-cost-radar)",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read().decode("utf-8")
    payload = json.loads(raw)
    models = payload.get("data", [])
    if not isinstance(models, list) or not models:
        raise RuntimeError("OpenRouter API returned empty or invalid 'data' list.")
    return models


def safe_float(value: Any, default: float = -1.0) -> float:
    """Safely convert pricing strings/numbers to float."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def make_slug(model_id: str, used_slugs: set[str]) -> str:
    """Create a unique URL-safe slug from a model ID."""
    base = re.sub(r"[^a-z0-9]+", "-", model_id.lower()).strip("-") or "model"
    slug = base
    idx = 2
    while slug in used_slugs:
        slug = f"{base}-{idx}"
        idx += 1
    used_slugs.add(slug)
    return slug


def normalize_models(raw_models: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalize raw OpenRouter model objects into a clean, consistent schema."""
    used_slugs: set[str] = set()
    normalized: list[dict[str, Any]] = []

    for m in raw_models:
        model_id = str(m.get("id", "")).strip()
        if not model_id:
            continue

        provider = model_id.split("/", 1)[0] if "/" in model_id else "other"
        name = str(m.get("name") or model_id).strip()
        description = str(m.get("description") or "").strip()
        context_length = int(m.get("context_length") or 0)

        top_provider = m.get("top_provider") or {}
        max_completion = int(top_provider.get("max_completion_tokens") or 0)

        pricing = m.get("pricing") or {}
        prompt_raw = safe_float(pricing.get("prompt"), -1.0)
        completion_raw = safe_float(pricing.get("completion"), -1.0)

        is_variable = prompt_raw < 0 or completion_raw < 0
        input_per_1m = round(prompt_raw * 1_000_000, 6) if not is_variable else None
        output_per_1m = round(completion_raw * 1_000_000, 6) if not is_variable else None

        is_free = model_id.endswith(":free") or (
            not is_variable and input_per_1m == 0.0 and output_per_1m == 0.0
        )
        if is_free:
            input_per_1m = 0.0
            output_per_1m = 0.0
            is_variable = False

        arch = m.get("architecture") or {}
        input_modalities = arch.get("input_modalities") or []
        if not isinstance(input_modalities, list):
            input_modalities = []
        modality_str = str(arch.get("modality") or "").lower()
        is_vision = (
            "image" in [str(x).lower() for x in input_modalities]
            or "image" in modality_str
            or "vision" in name.lower()
        )
        if not input_modalities:
            input_modalities = ["text", "image"] if is_vision else ["text"]

        blended_per_1m: float | None = None
        if not is_variable and input_per_1m is not None and output_per_1m is not None:
            # 3:1 input-to-output blended benchmark
            blended_per_1m = round((input_per_1m * 0.75) + (output_per_1m * 0.25), 6)

        slug = make_slug(model_id, used_slugs)

        normalized.append(
            {
                "id": model_id,
                "slug": slug,
                "name": name,
                "provider": provider,
                "description": description,
                "context_length": context_length,
                "max_completion_tokens": max_completion,
                "input_per_1m": input_per_1m,
                "output_per_1m": output_per_1m,
                "blended_per_1m": blended_per_1m,
                "is_free": is_free,
                "is_variable": is_variable,
                "is_vision": is_vision,
                "modalities": [str(x) for x in input_modalities],
                "has_seo_page": False,
            }
        )

    # Sort default list: free first (by context desc), then cheapest blended paid, then variable
    normalized.sort(
        key=lambda x: (
            1 if x["is_variable"] else 0,
            0 if x["is_free"] else 1,
            -(x["context_length"]) if x["is_free"] else (x["blended_per_1m"] or 999999.0),
            x["name"].lower(),
        )
    )
    return normalized


def update_history_and_compute_radar(
    models: list[dict[str, Any]], now_utc: dt.datetime
) -> dict[str, Any]:
    """Save 30-day rolling snapshot to data/history.json and compute daily radar diffs."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    today_str = now_utc.strftime("%Y-%m-%d")
    updated_iso = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")

    history: dict[str, Any] = {"snapshots": []}
    if HISTORY_FILE.exists():
        try:
            loaded = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("snapshots"), list):
                history = loaded
        except (json.JSONDecodeError, OSError):
            history = {"snapshots": []}

    snapshots: list[dict[str, Any]] = history["snapshots"]

    current_map = {
        m["id"]: {
            "name": m["name"],
            "in": m["input_per_1m"],
            "out": m["output_per_1m"],
            "ctx": m["context_length"],
        }
        for m in models
    }

    # Find most recent snapshot from a previous day for comparison
    prev_snapshot: dict[str, Any] | None = None
    for snap in reversed(snapshots):
        if snap.get("date") != today_str:
            prev_snapshot = snap
            break

    new_models: list[dict[str, Any]] = []
    price_changes: list[dict[str, Any]] = []

    if prev_snapshot is not None:
        prev_models: dict[str, Any] = prev_snapshot.get("models", {})
        for m in models:
            mid = m["id"]
            if mid not in prev_models:
                new_models.append(
                    {
                        "id": mid,
                        "name": m["name"],
                        "provider": m["provider"],
                        "is_free": m["is_free"],
                        "input_per_1m": m["input_per_1m"],
                        "output_per_1m": m["output_per_1m"],
                        "context_length": m["context_length"],
                    }
                )
            else:
                old = prev_models[mid]
                old_in = old.get("in")
                old_out = old.get("out")
                new_in = m["input_per_1m"]
                new_out = m["output_per_1m"]
                if (
                    old_in is not None
                    and old_out is not None
                    and new_in is not None
                    and new_out is not None
                ):
                    if abs(old_in - new_in) > 1e-6 or abs(old_out - new_out) > 1e-6:
                        old_sum = old_in + old_out
                        new_sum = new_in + new_out
                        direction = "drop" if new_sum < old_sum else "increase"
                        price_changes.append(
                            {
                                "id": mid,
                                "name": m["name"],
                                "provider": m["provider"],
                                "old_in": old_in,
                                "new_in": new_in,
                                "old_out": old_out,
                                "new_out": new_out,
                                "direction": direction,
                            }
                        )

    # Update or append today's snapshot
    today_entry = {
        "date": today_str,
        "updated_at": updated_iso,
        "models": current_map,
    }
    if snapshots and snapshots[-1].get("date") == today_str:
        snapshots[-1] = today_entry
    else:
        snapshots.append(today_entry)

    # Keep last 30 days
    snapshots = snapshots[-MAX_HISTORY_DAYS:]
    history["snapshots"] = snapshots
    HISTORY_FILE.write_text(
        json.dumps(history, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    free_models = sorted(
        [m for m in models if m["is_free"]],
        key=lambda x: (-x["context_length"], x["name"].lower()),
    )

    return {
        "has_previous_snapshot": prev_snapshot is not None,
        "previous_date": prev_snapshot.get("date") if prev_snapshot else None,
        "new_models": new_models,
        "price_changes": price_changes,
        "free_models": free_models,
    }


def select_seo_models(models: list[dict[str, Any]], count: int = SEO_MODEL_COUNT) -> list[dict[str, Any]]:
    """Select top 30 popular/flagship & cheapest models for dedicated static SEO pages."""
    priority_patterns = [
        "openai/gpt-4o",
        "openai/gpt-4.1",
        "openai/gpt-5",
        "openai/o3",
        "openai/o4-mini",
        "anthropic/claude-3.5",
        "anthropic/claude-3.7",
        "anthropic/claude-sonnet-4",
        "anthropic/claude-opus-4",
        "google/gemini-2.5",
        "google/gemini-2.0",
        "deepseek/deepseek-r1",
        "deepseek/deepseek-chat",
        "deepseek/deepseek-v3",
        "meta-llama/llama-3.3",
        "meta-llama/llama-4",
        "mistralai/mistral",
        "qwen/qwen-2.5",
        "qwen/qwen3",
        "x-ai/grok",
    ]

    selected: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    # 1. Priority flagship & popular models
    for pat in priority_patterns:
        for m in models:
            if m["id"].startswith(pat) and m["id"] not in seen_ids and not m["is_variable"]:
                selected.append(m)
                seen_ids.add(m["id"])
                break
        if len(selected) >= count:
            break

    # 2. Top free models by context length
    if len(selected) < count:
        free_sorted = sorted(
            [m for m in models if m["is_free"]],
            key=lambda x: (-x["context_length"], x["name"].lower()),
        )
        for m in free_sorted:
            if m["id"] not in seen_ids:
                selected.append(m)
                seen_ids.add(m["id"])
            if len(selected) >= count:
                break

    # 3. Cheapest paid models
    if len(selected) < count:
        paid_sorted = sorted(
            [m for m in models if not m["is_free"] and not m["is_variable"]],
            key=lambda x: (x["blended_per_1m"] or 999999.0, -x["context_length"]),
        )
        for m in paid_sorted:
            if m["id"] not in seen_ids:
                selected.append(m)
                seen_ids.add(m["id"])
            if len(selected) >= count:
                break

    for m in selected:
        m["has_seo_page"] = True
    return selected


def fmt_price(val: float | None) -> str:
    """Format $/1M price cleanly."""
    if val is None:
        return "Variable"
    if val == 0:
        return "$0.00"
    if val < 0.01:
        return f"${val:.4f}"
    if val < 1:
        return f"${val:.3f}"
    return f"${val:.2f}"


def fmt_ctx(ctx: int) -> str:
    """Format context window length cleanly."""
    if ctx <= 0:
        return "—"
    if ctx >= 1_000_000:
        val = ctx / 1_000_000
        return f"{val:.1f}M".replace(".0M", "M")
    if ctx >= 1_000:
        return f"{ctx // 1000}K"
    return str(ctx)


def render_monetization_section(cfg: dict[str, Any]) -> str:
    """Render clean monetization boxes (Pro Toolkit, Sponsor, Recommended Stack)."""
    gumroad_url = html.escape(cfg["gumroad_pro_url"])
    gumroad_title = html.escape(cfg["gumroad_pro_title"])
    gumroad_desc = html.escape(cfg["gumroad_pro_description"])
    sponsor_url = html.escape(cfg["sponsor_url"])
    sponsor_title = html.escape(cfg["sponsor_title"])
    sponsor_desc = html.escape(cfg["sponsor_description"])

    aff_cards = []
    for aff in cfg.get("affiliates", [])[:3]:
        aff_cards.append(
            f"""
            <a class="aff-card" href="{html.escape(aff.get('url', '#'))}" target="_blank" rel="sponsored noopener">
              <div class="aff-top">
                <span class="aff-title">{html.escape(aff.get('title', ''))}</span>
                <span class="badge badge-accent">{html.escape(aff.get('badge', 'Partner'))}</span>
              </div>
              <p class="aff-desc">{html.escape(aff.get('description', ''))}</p>
              <span class="aff-link">Explore &rarr;</span>
            </a>"""
        )

    return f"""
    <section class="monetization-grid" aria-label="Resources and Partners">
      <div class="card pro-card">
        <div class="card-header-row">
          <span class="badge badge-pro">PRO TOOLKIT</span>
          <span class="price-tag">$7 one-time</span>
        </div>
        <h3>{gumroad_title}</h3>
        <p>{gumroad_desc}</p>
        <a class="btn btn-primary" href="{gumroad_url}" target="_blank" rel="noopener">Get Pro Toolkit &rarr;</a>
      </div>

      <div class="card sponsor-card">
        <div class="card-header-row">
          <span class="badge badge-sponsor">SPONSORED SLOT</span>
        </div>
        <h3>{sponsor_title}</h3>
        <p>{sponsor_desc}</p>
        <a class="btn btn-secondary" href="{sponsor_url}" target="_blank" rel="sponsored noopener">Book Sponsor Slot &rarr;</a>
      </div>
    </section>

    <section class="stack-section" aria-label="Recommended AI Stack">
      <div class="section-head">
        <h2>Recommended AI Infrastructure Stack</h2>
        <span class="muted">Partner tools for building &amp; scaling LLM apps</span>
      </div>
      <div class="aff-grid">
        {''.join(aff_cards)}
      </div>
    </section>
    """


def write_styles_and_js() -> None:
    """Write clean, zero-dependency dark-mode SaaS CSS and vanilla JS to docs/assets/."""
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)

    css = """/* LLM Cost Radar - Dark Mode SaaS Stylesheet */
:root {
  --bg: #09090b;
  --bg-elevated: #111114;
  --bg-card: #141418;
  --bg-hover: #1b1b21;
  --border: rgba(255, 255, 255, 0.08);
  --border-strong: rgba(255, 255, 255, 0.16);
  --text: #fafafa;
  --text-muted: #a1a1aa;
  --text-dim: #71717a;
  --accent: #10b981;
  --accent-soft: rgba(16, 185, 129, 0.14);
  --cyan: #06b6d4;
  --cyan-soft: rgba(6, 182, 212, 0.14);
  --violet: #8b5cf6;
  --violet-soft: rgba(139, 92, 246, 0.14);
  --amber: #f59e0b;
  --amber-soft: rgba(245, 158, 11, 0.14);
  --rose: #f43f5e;
  --rose-soft: rgba(244, 63, 94, 0.14);
  --radius: 12px;
  --radius-sm: 8px;
  --font: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
  --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
}

* { box-sizing: border-box; }
html, body {
  margin: 0;
  padding: 0;
  background: var(--bg);
  color: var(--text);
  font-family: var(--font);
  line-height: 1.5;
  -webkit-font-smoothing: antialiased;
}

a { color: inherit; text-decoration: none; }
code, .mono { font-family: var(--mono); }
.num { font-variant-numeric: tabular-nums; }
.muted { color: var(--text-muted); font-size: 0.9rem; }

.container {
  max-width: 1280px;
  margin: 0 auto;
  padding: 0 20px 64px;
}

/* Top Nav */
.topbar {
  position: sticky;
  top: 0;
  z-index: 40;
  background: rgba(9, 9, 11, 0.85);
  backdrop-filter: blur(12px);
  border-bottom: 1px solid var(--border);
}
.topbar-inner {
  max-width: 1280px;
  margin: 0 auto;
  padding: 14px 20px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}
.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  font-weight: 700;
  font-size: 1.05rem;
  letter-spacing: -0.02em;
}
.brand-dot {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: var(--accent);
  box-shadow: 0 0 12px var(--accent);
}
.nav-links {
  display: flex;
  align-items: center;
  gap: 16px;
  flex-wrap: wrap;
  font-size: 0.9rem;
  color: var(--text-muted);
}
.nav-links a:hover, .nav-links a.active {
  color: var(--text);
}

/* Hero */
.hero {
  padding: 36px 0 24px;
  display: flex;
  justify-content: space-between;
  align-items: flex-end;
  gap: 24px;
  flex-wrap: wrap;
}
.hero h1 {
  margin: 10px 0 8px;
  font-size: clamp(1.75rem, 3.2vw, 2.5rem);
  letter-spacing: -0.03em;
  line-height: 1.15;
}
.hero p {
  margin: 0;
  color: var(--text-muted);
  max-width: 660px;
}
.status-pill {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 5px 12px;
  border-radius: 999px;
  background: var(--accent-soft);
  color: var(--accent);
  font-size: 0.8rem;
  font-weight: 600;
  border: 1px solid rgba(16, 185, 129, 0.25);
}
.hero-stats {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
}
.stat-box {
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  padding: 12px 16px;
  min-width: 120px;
}
.stat-val {
  font-size: 1.35rem;
  font-weight: 700;
  display: block;
}
.stat-lbl {
  font-size: 0.78rem;
  color: var(--text-muted);
}

/* Badges & Buttons */
.badge {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 0.72rem;
  font-weight: 600;
  letter-spacing: 0.02em;
}
.badge-free { background: var(--accent-soft); color: var(--accent); }
.badge-vision { background: var(--cyan-soft); color: var(--cyan); }
.badge-pro { background: var(--violet-soft); color: #c4b5fd; }
.badge-sponsor { background: var(--amber-soft); color: var(--amber); }
.badge-accent { background: var(--cyan-soft); color: var(--cyan); }
.badge-drop { background: var(--accent-soft); color: var(--accent); }
.badge-up { background: var(--rose-soft); color: var(--rose); }

.btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 9px 14px;
  border-radius: var(--radius-sm);
  font-size: 0.875rem;
  font-weight: 600;
  border: 1px solid var(--border);
  background: var(--bg-elevated);
  color: var(--text);
  cursor: pointer;
  transition: background 0.15s, border-color 0.15s;
}
.btn:hover { background: var(--bg-hover); border-color: var(--border-strong); }
.btn-primary {
  background: var(--accent);
  color: #042f2e;
  border-color: transparent;
}
.btn-primary:hover { background: #34d399; }
.btn-secondary {
  background: rgba(255, 255, 255, 0.06);
}
.btn-sm {
  padding: 5px 10px;
  font-size: 0.78rem;
}

/* Cards & Radar */
.card {
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 20px;
}
.radar-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
  gap: 16px;
  margin-bottom: 24px;
}
.radar-card h2 {
  margin: 0 0 12px;
  font-size: 1rem;
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.radar-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.radar-list li {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  font-size: 0.86rem;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--border);
}
.radar-list li:last-child { border-bottom: none; padding-bottom: 0; }

/* Calculator */
.calc-panel {
  margin-bottom: 24px;
}
.calc-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 16px;
}
.calc-header h2 { margin: 0; font-size: 1.15rem; }
.presets {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.preset-btn.active {
  background: var(--accent-soft);
  color: var(--accent);
  border-color: rgba(16, 185, 129, 0.4);
}
.calc-inputs {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 14px;
  margin-bottom: 14px;
}
.field label {
  display: block;
  font-size: 0.8rem;
  color: var(--text-muted);
  margin-bottom: 6px;
}
.field input, .field select {
  width: 100%;
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  color: var(--text);
  padding: 10px 12px;
  font-size: 0.95rem;
  outline: none;
}
.field input:focus, .field select:focus {
  border-color: var(--accent);
}
.calc-summary {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  padding-top: 12px;
  border-top: 1px solid var(--border);
  font-size: 0.88rem;
  color: var(--text-muted);
}

/* Filters */
.toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 14px;
}
.filter-pills {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.filter-pill {
  padding: 7px 13px;
  border-radius: 999px;
  font-size: 0.84rem;
  font-weight: 500;
  background: var(--bg-card);
  border: 1px solid var(--border);
  color: var(--text-muted);
  cursor: pointer;
}
.filter-pill.active {
  background: var(--text);
  color: var(--bg);
  border-color: var(--text);
}
.search-group {
  display: flex;
  gap: 8px;
  flex: 1;
  max-width: 460px;
  min-width: 240px;
}
.search-group input {
  flex: 1;
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  color: var(--text);
  padding: 8px 12px;
  font-size: 0.9rem;
  outline: none;
}
.search-group input:focus { border-color: var(--accent); }

/* Table */
.table-wrap {
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  overflow-x: auto;
  margin-bottom: 32px;
}
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.9rem;
}
th, td {
  padding: 12px 14px;
  text-align: left;
  border-bottom: 1px solid var(--border);
  white-space: nowrap;
}
th {
  font-size: 0.78rem;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--text-muted);
  background: rgba(255, 255, 255, 0.02);
  cursor: pointer;
  user-select: none;
}
th:hover { color: var(--text); }
tr:hover td { background: var(--bg-hover); }
tr:last-child td { border-bottom: none; }

.model-cell {
  white-space: normal;
  min-width: 240px;
}
.model-name {
  font-weight: 600;
  color: var(--text);
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.model-name a:hover { color: var(--accent); text-decoration: underline; }
.model-id-row {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 3px;
  font-size: 0.78rem;
  color: var(--text-dim);
}
.copy-btn {
  background: transparent;
  border: 1px solid var(--border);
  color: var(--text-muted);
  border-radius: 4px;
  padding: 1px 6px;
  font-size: 0.7rem;
  cursor: pointer;
}
.copy-btn:hover { color: var(--text); border-color: var(--border-strong); }

.monthly-cost {
  font-weight: 700;
  color: var(--text);
}
.monthly-cost.free { color: var(--accent); }

/* Monetization */
.monetization-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
  gap: 16px;
  margin-bottom: 28px;
}
.card-header-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 10px;
}
.price-tag { font-weight: 700; color: #c4b5fd; font-size: 0.9rem; }
.pro-card h3, .sponsor-card h3 { margin: 0 0 8px; font-size: 1.1rem; }
.pro-card p, .sponsor-card p { margin: 0 0 16px; color: var(--text-muted); font-size: 0.9rem; }

.stack-section { margin-bottom: 36px; }
.section-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 14px;
}
.section-head h2 { margin: 0; font-size: 1.15rem; }
.aff-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(250px, 1fr));
  gap: 14px;
}
.aff-card {
  display: flex;
  flex-direction: column;
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 18px;
  transition: border-color 0.15s, transform 0.15s;
}
.aff-card:hover {
  border-color: var(--border-strong);
  transform: translateY(-2px);
}
.aff-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 8px;
}
.aff-title { font-weight: 700; font-size: 1rem; }
.aff-desc { margin: 0 0 12px; color: var(--text-muted); font-size: 0.87rem; flex: 1; }
.aff-link { font-size: 0.84rem; font-weight: 600; color: var(--cyan); }

/* Model Detail Page */
.breadcrumb {
  padding: 20px 0 8px;
  font-size: 0.85rem;
  color: var(--text-muted);
}
.breadcrumb a:hover { color: var(--text); }
.spec-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 12px;
  margin: 20px 0 24px;
}
.spec-item {
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  padding: 14px;
}
.spec-item .lbl { font-size: 0.78rem; color: var(--text-muted); display: block; margin-bottom: 4px; }
.spec-item .val { font-size: 1.1rem; font-weight: 700; }

.footer {
  border-top: 1px solid var(--border);
  padding: 24px 0 40px;
  color: var(--text-dim);
  font-size: 0.84rem;
  display: flex;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
}
.footer a:hover { color: var(--text-muted); }

@media (max-width: 640px) {
  .container { padding: 0 14px 48px; }
  th, td { padding: 10px; }
}
"""
    (ASSETS_DIR / "style.css").write_text(css, encoding="utf-8")

    app_js = r"""// LLM Cost Radar - Interactive Calculator & Filter Engine
(function () {
  const dataEl = document.getElementById("models-data");
  if (!dataEl) return;

  const models = JSON.parse(dataEl.textContent || "[]");
  const tbody = document.getElementById("models-tbody");
  const inInput = document.getElementById("calc-in");
  const outInput = document.getElementById("calc-out");
  const reqInput = document.getElementById("calc-req");
  const searchInput = document.getElementById("search-input");
  const summaryEl = document.getElementById("calc-summary-text");
  const countEl = document.getElementById("visible-count");
  const shareBtn = document.getElementById("copy-share-btn");
  const exportBtn = document.getElementById("export-csv-btn");

  const PRESETS = {
    chatbot: { in: 1000, out: 400, req: 100 },
    coding: { in: 12000, out: 2500, req: 80 },
    rag: { in: 25000, out: 800, req: 50 },
  };

  let activeFilter = document.body.dataset.defaultFilter || "all";
  let sortKey = "monthly";
  let sortDir = 1; // 1 = asc, -1 = desc

  // Load URL params (?in=2000&out=500&req=100)
  const params = new URLSearchParams(window.location.search);
  if (params.has("in")) inInput.value = Math.max(0, Number(params.get("in")) || 0);
  if (params.has("out")) outInput.value = Math.max(0, Number(params.get("out")) || 0);
  if (params.has("req")) reqInput.value = Math.max(0, Number(params.get("req")) || 0);
  if (params.has("q") && searchInput) searchInput.value = params.get("q") || "";

  function calcMonthly(m, inTok, outTok, reqDay) {
    if (m.v) return null; // variable pricing
    if (m.f) return 0;
    const monthlyReqs = reqDay * 30;
    const inCost = ((inTok * monthlyReqs) / 1e6) * m.i;
    const outCost = ((outTok * monthlyReqs) / 1e6) * m.o;
    return inCost + outCost;
  }

  function fmtMoney(val) {
    if (val === null || val === undefined) return "Variable";
    if (val === 0) return "$0.00";
    if (val < 0.01) return "$" + val.toFixed(4);
    if (val < 10) return "$" + val.toFixed(2);
    return "$" + val.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function fmtPrice1M(val) {
    if (val === null || val === undefined) return "Variable";
    if (val === 0) return "$0.00";
    if (val < 0.01) return "$" + val.toFixed(4);
    if (val < 1) return "$" + val.toFixed(3);
    return "$" + val.toFixed(2);
  }

  function fmtCtx(ctx) {
    if (!ctx) return "—";
    if (ctx >= 1000000) return (ctx / 1000000).toFixed(1).replace(/\.0$/, "") + "M";
    if (ctx >= 1000) return Math.round(ctx / 1000) + "K";
    return String(ctx);
  }

  function escHtml(s) {
    return String(s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function syncUrl(inTok, outTok, reqDay) {
    const url = new URL(window.location.href);
    url.searchParams.set("in", String(inTok));
    url.searchParams.set("out", String(outTok));
    url.searchParams.set("req", String(reqDay));
    window.history.replaceState({}, "", url.toString());
  }

  function getFilteredAndSorted() {
    const inTok = Math.max(0, Number(inInput.value) || 0);
    const outTok = Math.max(0, Number(outInput.value) || 0);
    const reqDay = Math.max(0, Number(reqInput.value) || 0);
    const query = (searchInput ? searchInput.value : "").trim().toLowerCase();

    const rows = [];
    for (const m of models) {
      if (activeFilter === "free" && !m.f) continue;
      if (activeFilter === "budget" && (m.v || m.f || m.b >= 1.0)) continue;
      if (activeFilter === "vision" && !m.vis) continue;
      if (query) {
        const hay = (m.n + " " + m.id + " " + m.p).toLowerCase();
        if (!hay.includes(query)) continue;
      }
      const monthly = calcMonthly(m, inTok, outTok, reqDay);
      rows.push({ m, monthly });
    }

    rows.sort((a, b) => {
      let va, vb;
      if (sortKey === "monthly") {
        va = a.monthly === null ? 1e12 : a.monthly;
        vb = b.monthly === null ? 1e12 : b.monthly;
      } else if (sortKey === "in") {
        va = a.m.i === null ? 1e12 : a.m.i;
        vb = b.m.i === null ? 1e12 : b.m.i;
      } else if (sortKey === "out") {
        va = a.m.o === null ? 1e12 : a.m.o;
        vb = b.m.o === null ? 1e12 : b.m.o;
      } else if (sortKey === "ctx") {
        va = a.m.c;
        vb = b.m.c;
      } else {
        va = a.m.n.toLowerCase();
        vb = b.m.n.toLowerCase();
      }
      if (va < vb) return -1 * sortDir;
      if (va > vb) return 1 * sortDir;
      return b.m.c - a.m.c;
    });

    return { rows, inTok, outTok, reqDay };
  }

  function render() {
    const { rows, inTok, outTok, reqDay } = getFilteredAndSorted();
    syncUrl(inTok, outTok, reqDay);

    if (summaryEl) {
      const mIn = ((inTok * reqDay * 30) / 1e6).toFixed(2);
      const mOut = ((outTok * reqDay * 30) / 1e6).toFixed(2);
      summaryEl.textContent = `Monthly volume: ${mIn}M input + ${mOut}M output tokens (${(reqDay * 30).toLocaleString()} requests/mo)`;
    }
    if (countEl) {
      countEl.textContent = `${rows.length} models shown`;
    }

    if (!rows.length) {
      tbody.innerHTML = '<tr><td colspan="6" class="muted">No models match your current filters.</td></tr>';
      return;
    }

    const htmlParts = [];
    for (const { m, monthly } of rows) {
      const nameHtml = m.seo
        ? `<a href="models/${escHtml(m.s)}.html">${escHtml(m.n)}</a>`
        : escHtml(m.n);
      const freeBadge = m.f ? '<span class="badge badge-free">FREE</span>' : "";
      const visBadge = m.vis ? '<span class="badge badge-vision">Vision</span>' : "";
      const costClass = m.f ? "monthly-cost free num" : "monthly-cost num";

      htmlParts.push(`<tr>
        <td class="model-cell">
          <div class="model-name">${nameHtml} ${freeBadge} ${visBadge}</div>
          <div class="model-id-row">
            <span class="mono">${escHtml(m.id)}</span>
            <button type="button" class="copy-btn" data-copy="${escHtml(m.id)}">Copy</button>
          </div>
        </td>
        <td>${escHtml(m.p)}</td>
        <td class="num">${fmtCtx(m.c)}</td>
        <td class="num">${fmtPrice1M(m.i)}</td>
        <td class="num">${fmtPrice1M(m.o)}</td>
        <td class="${costClass}">${fmtMoney(monthly)}/mo</td>
      </tr>`);
    }
    tbody.innerHTML = htmlParts.join("");
  }

  // Event listeners
  [inInput, outInput, reqInput].forEach((el) => {
    if (el) el.addEventListener("input", () => {
      document.querySelectorAll(".preset-btn").forEach((b) => b.classList.remove("active"));
      render();
    });
  });

  if (searchInput) searchInput.addEventListener("input", render);

  document.querySelectorAll(".preset-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const p = PRESETS[btn.dataset.preset];
      if (!p) return;
      inInput.value = p.in;
      outInput.value = p.out;
      reqInput.value = p.req;
      document.querySelectorAll(".preset-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      render();
    });
  });

  document.querySelectorAll(".filter-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      activeFilter = btn.dataset.filter || "all";
      document.querySelectorAll(".filter-pill").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      render();
    });
  });

  document.querySelectorAll("th[data-sort]").forEach((th) => {
    th.addEventListener("click", () => {
      const key = th.dataset.sort;
      if (sortKey === key) {
        sortDir *= -1;
      } else {
        sortKey = key;
        sortDir = key === "ctx" ? -1 : 1;
      }
      render();
    });
  });

  document.addEventListener("click", (e) => {
    const btn = e.target.closest(".copy-btn");
    if (!btn) return;
    const text = btn.getAttribute("data-copy");
    if (!text) return;
    navigator.clipboard.writeText(text).then(() => {
      const old = btn.textContent;
      btn.textContent = "Copied!";
      setTimeout(() => { btn.textContent = old; }, 1200);
    });
  });

  if (shareBtn) {
    shareBtn.addEventListener("click", () => {
      navigator.clipboard.writeText(window.location.href).then(() => {
        const old = shareBtn.textContent;
        shareBtn.textContent = "Link Copied!";
        setTimeout(() => { shareBtn.textContent = old; }, 1500);
      });
    });
  }

  if (exportBtn) {
    exportBtn.addEventListener("click", () => {
      const { rows } = getFilteredAndSorted();
      const header = ["id", "name", "provider", "context_length", "input_per_1m_usd", "output_per_1m_usd", "monthly_cost_usd", "is_free", "is_vision"];
      const lines = [header.join(",")];
      for (const { m, monthly } of rows) {
        const row = [
          `"${m.id.replace(/"/g, '""')}"`,
          `"${m.n.replace(/"/g, '""')}"`,
          `"${m.p}"`,
          m.c,
          m.i === null ? "" : m.i,
          m.o === null ? "" : m.o,
          monthly === null ? "" : monthly.toFixed(4),
          m.f,
          m.vis,
        ];
        lines.push(row.join(","));
      }
      const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "llm-cost-radar.csv";
      a.click();
      URL.revokeObjectURL(url);
    });
  }

  render();
})();
"""
    (ASSETS_DIR / "app.js").write_text(app_js, encoding="utf-8")


def compact_models_json(models: list[dict[str, Any]]) -> str:
    """Serialize compact model array for embedded client-side calculator."""
    compact = [
        {
            "id": m["id"],
            "s": m["slug"],
            "n": m["name"],
            "p": m["provider"],
            "c": m["context_length"],
            "i": m["input_per_1m"],
            "o": m["output_per_1m"],
            "b": m["blended_per_1m"],
            "f": m["is_free"],
            "v": m["is_variable"],
            "vis": m["is_vision"],
            "seo": m["has_seo_page"],
        }
        for m in models
    ]
    # Escape </script> safely
    return json.dumps(compact, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def render_topbar(prefix: str, active: str) -> str:
    return f"""
    <header class="topbar">
      <div class="topbar-inner">
        <a class="brand" href="{prefix}index.html">
          <span class="brand-dot" aria-hidden="true"></span>
          <span>LLM Cost Radar</span>
        </a>
        <nav class="nav-links" aria-label="Primary">
          <a href="{prefix}index.html" class="{'active' if active == 'home' else ''}">Calculator &amp; All Models</a>
          <a href="{prefix}free-models.html" class="{'active' if active == 'free' else ''}">Free LLM APIs</a>
          <a href="{prefix}api/prices.json">JSON API</a>
          <a href="{prefix}rss.xml">RSS Feed</a>
        </nav>
      </div>
    </header>
    """


def render_footer(prefix: str, updated_display: str) -> str:
    return f"""
    <footer class="container footer">
      <div>LLM Cost Radar &middot; Auto-updated daily from live OpenRouter pricing &middot; Last update: {html.escape(updated_display)}</div>
      <div>
        <a href="{prefix}index.html">Calculator</a> &middot;
        <a href="{prefix}free-models.html">Free Models</a> &middot;
        <a href="{prefix}api/prices.json">JSON</a> &middot;
        <a href="{prefix}rss.xml">RSS</a> &middot;
        <a href="{prefix}sitemap.xml">Sitemap</a>
      </div>
    </footer>
    """


def generate_index_html(
    models: list[dict[str, Any]],
    radar: dict[str, Any],
    cfg: dict[str, Any],
    now_utc: dt.datetime,
) -> None:
    updated_display = now_utc.strftime("%Y-%m-%d %H:%M UTC")
    total_count = len(models)
    free_models = radar["free_models"]
    free_count = len(free_models)
    site_url = cfg["site_url"]

    # Today's Radar cards
    if not radar["has_previous_snapshot"]:
        new_html = '<li class="muted">Baseline snapshot saved today. New models will appear on the next daily update.</li>'
        changes_html = '<li class="muted">Price change tracking starts after the second daily snapshot.</li>'
    else:
        if radar["new_models"]:
            new_items = []
            for nm in radar["new_models"][:6]:
                price_lbl = (
                    '<span class="badge badge-free">FREE</span>'
                    if nm["is_free"]
                    else f'<span class="num muted">{fmt_price(nm["input_per_1m"])}/{fmt_price(nm["output_per_1m"])}</span>'
                )
                new_items.append(
                    f'<li><span>{html.escape(nm["name"])}</span>{price_lbl}</li>'
                )
            new_html = "".join(new_items)
        else:
            new_html = '<li class="muted">No new models added since yesterday.</li>'

        if radar["price_changes"]:
            chg_items = []
            for pc in radar["price_changes"][:6]:
                b_cls = "badge-drop" if pc["direction"] == "drop" else "badge-up"
                b_txt = "DROP" if pc["direction"] == "drop" else "UP"
                chg_items.append(
                    f'<li><span>{html.escape(pc["name"])}</span><span class="badge {b_cls}">{b_txt} {fmt_price(pc["old_in"])}&rarr;{fmt_price(pc["new_in"])}</span></li>'
                )
            changes_html = "".join(chg_items)
        else:
            changes_html = '<li class="muted">No price changes detected in the last 24h.</li>'

    top_free_html = "".join(
        f'<li><span>{html.escape(fm["name"])}</span><span class="badge badge-free num">{fmt_ctx(fm["context_length"])} ctx</span></li>'
        for fm in free_models[:6]
    )

    monetization_html = render_monetization_section(cfg)
    embedded_json = compact_models_json(models)

    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>LLM Cost Radar — Live LLM API Pricing Calculator &amp; Free Models ({total_count}+ Models)</title>
  <meta name="description" content="Compare live API pricing across {total_count}+ LLMs including {free_count} free models. Calculate monthly AI costs for Chatbots, Coding Agents, and RAG pipelines.">
  <link rel="canonical" href="{html.escape(site_url)}/">
  <link rel="alternate" type="application/rss+xml" title="LLM Cost Radar RSS" href="rss.xml">
  <meta property="og:title" content="LLM Cost Radar — Live LLM API Pricing &amp; Cost Calculator">
  <meta property="og:description" content="Real-time comparison of {total_count}+ LLM APIs and {free_count} free models, updated daily.">
  <meta property="og:type" content="website">
  <meta property="og:url" content="{html.escape(site_url)}/">
  <link rel="stylesheet" href="assets/style.css">
</head>
<body data-default-filter="all">
  {render_topbar("", "home")}

  <main class="container">
    <section class="hero">
      <div>
        <span class="status-pill">&#9679; Auto-updated {html.escape(updated_display)}</span>
        <h1>LLM API Cost Radar</h1>
        <p>Live pricing comparison and interactive monthly cost calculator across {total_count}+ language models. Track free APIs, price drops, and context windows every day.</p>
      </div>
      <div class="hero-stats">
        <div class="stat-box">
          <span class="stat-val num">{total_count}</span>
          <span class="stat-lbl">Live Models</span>
        </div>
        <div class="stat-box">
          <span class="stat-val num" style="color: var(--accent);">{free_count}</span>
          <span class="stat-lbl">100% Free APIs</span>
        </div>
      </div>
    </section>

    <section class="radar-grid" aria-label="Today's Radar">
      <div class="card radar-card">
        <h2>Today's New Models <span class="badge badge-accent">{len(radar['new_models'])}</span></h2>
        <ul class="radar-list">{new_html}</ul>
      </div>
      <div class="card radar-card">
        <h2>Price Changes (24h) <span class="badge badge-sponsor">{len(radar['price_changes'])}</span></h2>
        <ul class="radar-list">{changes_html}</ul>
      </div>
      <div class="card radar-card">
        <h2>Top Free by Context <a href="free-models.html" class="muted" style="font-size:0.8rem;">View all &rarr;</a></h2>
        <ul class="radar-list">{top_free_html}</ul>
      </div>
    </section>

    <section class="card calc-panel" aria-label="Monthly Cost Calculator">
      <div class="calc-header">
        <h2>Monthly Cost Calculator</h2>
        <div class="presets">
          <button type="button" class="btn btn-sm preset-btn active" data-preset="chatbot">Chatbot</button>
          <button type="button" class="btn btn-sm preset-btn" data-preset="coding">Coding Agent</button>
          <button type="button" class="btn btn-sm preset-btn" data-preset="rag">RAG / Documents</button>
          <button type="button" class="btn btn-sm" id="copy-share-btn">Share URL</button>
        </div>
      </div>
      <div class="calc-inputs">
        <div class="field">
          <label for="calc-in">Avg Input Tokens / Request</label>
          <input id="calc-in" type="number" min="0" step="100" value="1000">
        </div>
        <div class="field">
          <label for="calc-out">Avg Output Tokens / Request</label>
          <input id="calc-out" type="number" min="0" step="50" value="400">
        </div>
        <div class="field">
          <label for="calc-req">Requests / Day</label>
          <input id="calc-req" type="number" min="0" step="10" value="100">
        </div>
      </div>
      <div class="calc-summary">
        <span id="calc-summary-text">Calculating monthly token volume...</span>
        <span id="visible-count" class="num"></span>
      </div>
    </section>

    <div class="toolbar">
      <div class="filter-pills" role="group" aria-label="Quick Filters">
        <button type="button" class="filter-pill active" data-filter="all">All Models</button>
        <button type="button" class="filter-pill" data-filter="free">Free Only ({free_count})</button>
        <button type="button" class="filter-pill" data-filter="budget">Budget (&lt;$1/1M)</button>
        <button type="button" class="filter-pill" data-filter="vision">Vision / Multimodal</button>
      </div>
      <div class="search-group">
        <input id="search-input" type="search" placeholder="Search model or provider (e.g. gemini, claude, deepseek)..." aria-label="Search models">
        <button type="button" class="btn" id="export-csv-btn">Export CSV</button>
      </div>
    </div>

    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th data-sort="name">Model &amp; ID &#8597;</th>
            <th>Provider</th>
            <th data-sort="ctx">Context &#8597;</th>
            <th data-sort="in">Input / 1M &#8597;</th>
            <th data-sort="out">Output / 1M &#8597;</th>
            <th data-sort="monthly">Est. Monthly Cost &#8597;</th>
          </tr>
        </thead>
        <tbody id="models-tbody"></tbody>
      </table>
    </div>

    {monetization_html}
  </main>

  {render_footer("", updated_display)}

  <script id="models-data" type="application/json">{embedded_json}</script>
  <script src="assets/app.js"></script>
</body>
</html>
"""
    (DOCS_DIR / "index.html").write_text(page, encoding="utf-8")


def generate_free_models_html(
    models: list[dict[str, Any]],
    radar: dict[str, Any],
    cfg: dict[str, Any],
    now_utc: dt.datetime,
) -> None:
    updated_display = now_utc.strftime("%Y-%m-%d %H:%M UTC")
    free_models = radar["free_models"]
    site_url = cfg["site_url"]
    monetization_html = render_monetization_section(cfg)
    embedded_json = compact_models_json(free_models)

    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Free LLM APIs Today ({len(free_models)} Models) — LLM Cost Radar</title>
  <meta name="description" content="Live list of {len(free_models)} 100% free LLM APIs ranked by context length, updated daily. Includes Gemini, DeepSeek, Llama, Qwen, and Mistral free tiers.">
  <link rel="canonical" href="{html.escape(site_url)}/free-models.html">
  <meta property="og:title" content="Free LLM APIs Today ({len(free_models)} Models) — LLM Cost Radar">
  <meta property="og:description" content="Updated daily: {len(free_models)} free LLM APIs ranked by context window.">
  <meta property="og:type" content="website">
  <link rel="stylesheet" href="assets/style.css">
</head>
<body data-default-filter="free">
  {render_topbar("", "free")}

  <main class="container">
    <section class="hero">
      <div>
        <span class="status-pill">&#9679; Updated {html.escape(updated_display)}</span>
        <h1>100% Free LLM APIs Today</h1>
        <p>Live ranking of {len(free_models)} zero-cost language model endpoints sorted by context window. Copy any OpenRouter model ID and start building for $0/month.</p>
      </div>
      <div class="hero-stats">
        <div class="stat-box">
          <span class="stat-val num" style="color: var(--accent);">{len(free_models)}</span>
          <span class="stat-lbl">Free Endpoints</span>
        </div>
      </div>
    </section>

    <section class="card calc-panel" style="display:none;" aria-hidden="true">
      <input id="calc-in" type="number" value="1000">
      <input id="calc-out" type="number" value="400">
      <input id="calc-req" type="number" value="100">
    </section>

    <div class="toolbar">
      <div class="filter-pills">
        <button type="button" class="filter-pill active" data-filter="free">All Free ({len(free_models)})</button>
        <button type="button" class="filter-pill" data-filter="vision">Free Vision</button>
        <span id="visible-count" class="muted" style="align-self:center;margin-left:8px;"></span>
      </div>
      <div class="search-group">
        <input id="search-input" type="search" placeholder="Filter free models (e.g. llama, gemini, qwen)..." aria-label="Search free models">
        <button type="button" class="btn" id="export-csv-btn">Export CSV</button>
      </div>
    </div>

    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th data-sort="name">Model &amp; ID &#8597;</th>
            <th>Provider</th>
            <th data-sort="ctx">Context &#8597;</th>
            <th data-sort="in">Input / 1M &#8597;</th>
            <th data-sort="out">Output / 1M &#8597;</th>
            <th data-sort="monthly">Monthly Cost &#8597;</th>
          </tr>
        </thead>
        <tbody id="models-tbody"></tbody>
      </table>
    </div>

    {monetization_html}
  </main>

  {render_footer("", updated_display)}

  <script id="models-data" type="application/json">{embedded_json}</script>
  <script src="assets/app.js"></script>
</body>
</html>
"""
    (DOCS_DIR / "free-models.html").write_text(page, encoding="utf-8")


def generate_model_seo_pages(
    seo_models: list[dict[str, Any]],
    cfg: dict[str, Any],
    now_utc: dt.datetime,
) -> None:
    """Generate 30 pre-rendered static SEO pages under docs/models/<slug>.html."""
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    # Clean old model pages so stale slugs don't linger
    for old_file in MODELS_DIR.glob("*.html"):
        old_file.unlink()

    updated_display = now_utc.strftime("%Y-%m-%d %H:%M UTC")
    site_url = cfg["site_url"]
    monetization_html = render_monetization_section(cfg)

    for idx, m in enumerate(seo_models):
        slug = m["slug"]
        title_name = html.escape(m["name"])
        model_id_esc = html.escape(m["id"])
        provider_esc = html.escape(m["provider"])
        ctx_str = fmt_ctx(m["context_length"])
        max_out_str = fmt_ctx(m["max_completion_tokens"])
        in_str = fmt_price(m["input_per_1m"])
        out_str = fmt_price(m["output_per_1m"])
        modalities_str = html.escape(", ".join(m["modalities"]))
        raw_desc = m["description"] or f"{m['name']} API pricing, context window ({ctx_str}), and monthly cost calculator."
        meta_desc = html.escape(raw_desc[:155].replace("\n", " "))
        canonical = f"{site_url}/models/{slug}.html"

        in_val = m["input_per_1m"] if m["input_per_1m"] is not None else 0.0
        out_val = m["output_per_1m"] if m["output_per_1m"] is not None else 0.0

        # Precompute 3 workload examples
        def workload_cost(in_t: int, out_t: int, req_d: int) -> str:
            if m["is_free"]:
                return "$0.00/mo"
            total = ((in_t * req_d * 30) / 1e6) * in_val + ((out_t * req_d * 30) / 1e6) * out_val
            return f"${total:.2f}/mo"

        # Related links (next 4 models)
        related = [seo_models[(idx + j) % len(seo_models)] for j in range(1, 5)]
        related_html = "".join(
            f'<a class="btn btn-sm" href="{html.escape(r["slug"])}.html">{html.escape(r["name"])} ({fmt_price(r["input_per_1m"])}/1M)</a>'
            for r in related
        )

        ld_json = json.dumps(
            {
                "@context": "https://schema.org",
                "@type": "WebPage",
                "name": f"{m['name']} API Pricing & Cost Calculator",
                "description": raw_desc[:200],
                "url": canonical,
                "dateModified": now_utc.strftime("%Y-%m-%d"),
            },
            ensure_ascii=False,
        )

        page = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title_name} API Pricing &amp; Monthly Cost Calculator — LLM Cost Radar</title>
  <meta name="description" content="{meta_desc}">
  <link rel="canonical" href="{html.escape(canonical)}">
  <meta property="og:title" content="{title_name} API Pricing — {in_str} / {out_str} per 1M tokens">
  <meta property="og:description" content="{meta_desc}">
  <meta property="og:type" content="article">
  <meta property="og:url" content="{html.escape(canonical)}">
  <link rel="stylesheet" href="../assets/style.css">
  <script type="application/ld+json">{ld_json}</script>
</head>
<body>
  {render_topbar("../", "")}

  <main class="container">
    <div class="breadcrumb">
      <a href="../index.html">All Models</a> / <span>{provider_esc}</span> / <span>{title_name}</span>
    </div>

    <section class="hero" style="padding-top:12px;">
      <div>
        <span class="status-pill">&#9679; Verified {html.escape(updated_display)}</span>
        <h1>{title_name} API Pricing</h1>
        <p>{html.escape(raw_desc[:320])}</p>
        <div style="margin-top:12px; display:flex; gap:8px; align-items:center; flex-wrap:wrap;">
          <code class="mono" style="background:var(--bg-card);padding:6px 10px;border-radius:6px;border:1px solid var(--border);">{model_id_esc}</code>
          <button type="button" class="btn btn-sm" id="copy-model-id" data-copy="{model_id_esc}">Copy Model ID</button>
        </div>
      </div>
    </section>

    <section class="spec-grid" aria-label="Technical Specifications">
      <div class="spec-item"><span class="lbl">Provider</span><span class="val">{provider_esc}</span></div>
      <div class="spec-item"><span class="lbl">Input / 1M Tokens</span><span class="val num">{in_str}</span></div>
      <div class="spec-item"><span class="lbl">Output / 1M Tokens</span><span class="val num">{out_str}</span></div>
      <div class="spec-item"><span class="lbl">Context Window</span><span class="val num">{ctx_str}</span></div>
      <div class="spec-item"><span class="lbl">Max Output</span><span class="val num">{max_out_str}</span></div>
      <div class="spec-item"><span class="lbl">Input Modalities</span><span class="val">{modalities_str}</span></div>
    </section>

    <section class="card calc-panel" aria-label="Dedicated Cost Calculator">
      <div class="calc-header">
        <h2>{title_name} Monthly Cost Calculator</h2>
        <div class="presets">
          <button type="button" class="btn btn-sm m-preset" data-in="1000" data-out="400" data-req="100">Chatbot ({workload_cost(1000, 400, 100)})</button>
          <button type="button" class="btn btn-sm m-preset" data-in="12000" data-out="2500" data-req="80">Coding Agent ({workload_cost(12000, 2500, 80)})</button>
          <button type="button" class="btn btn-sm m-preset" data-in="25000" data-out="800" data-req="50">RAG ({workload_cost(25000, 800, 50)})</button>
        </div>
      </div>
      <div class="calc-inputs">
        <div class="field">
          <label for="m-in">Avg Input Tokens / Request</label>
          <input id="m-in" type="number" min="0" value="1000">
        </div>
        <div class="field">
          <label for="m-out">Avg Output Tokens / Request</label>
          <input id="m-out" type="number" min="0" value="400">
        </div>
        <div class="field">
          <label for="m-req">Requests / Day</label>
          <input id="m-req" type="number" min="0" value="100">
        </div>
      </div>
      <div class="calc-summary">
        <span id="m-result" style="font-size:1.1rem;font-weight:700;color:var(--accent);">Estimated Monthly Cost: {workload_cost(1000, 400, 100)}</span>
        <a class="btn btn-sm" href="../index.html">Compare against 400+ models &rarr;</a>
      </div>
    </section>

    <section class="card" style="margin-bottom:28px;">
      <h2 style="margin-top:0;font-size:1.05rem;">Compare Similar Models</h2>
      <div style="display:flex;gap:8px;flex-wrap:wrap;">
        {related_html}
      </div>
    </section>

    {monetization_html}
  </main>

  {render_footer("../", updated_display)}

  <script>
    (function () {{
      const IN_PRICE = {in_val};
      const OUT_PRICE = {out_val};
      const inEl = document.getElementById("m-in");
      const outEl = document.getElementById("m-out");
      const reqEl = document.getElementById("m-req");
      const resEl = document.getElementById("m-result");

      function update() {{
        const i = Math.max(0, Number(inEl.value) || 0);
        const o = Math.max(0, Number(outEl.value) || 0);
        const r = Math.max(0, Number(reqEl.value) || 0);
        const monthly = (((i * r * 30) / 1e6) * IN_PRICE) + (((o * r * 30) / 1e6) * OUT_PRICE);
        resEl.textContent = "Estimated Monthly Cost: $" + monthly.toFixed(2) + "/mo";
      }}
      [inEl, outEl, reqEl].forEach(el => el.addEventListener("input", update));
      document.querySelectorAll(".m-preset").forEach(btn => {{
        btn.addEventListener("click", () => {{
          inEl.value = btn.dataset.in;
          outEl.value = btn.dataset.out;
          reqEl.value = btn.dataset.req;
          update();
        }});
      }});
      const copyBtn = document.getElementById("copy-model-id");
      if (copyBtn) {{
        copyBtn.addEventListener("click", () => {{
          navigator.clipboard.writeText(copyBtn.dataset.copy).then(() => {{
            copyBtn.textContent = "Copied!";
            setTimeout(() => {{ copyBtn.textContent = "Copy Model ID"; }}, 1200);
          }});
        }});
      }}
      update();
    }})();
  </script>
</body>
</html>
"""
        (MODELS_DIR / f"{slug}.html").write_text(page, encoding="utf-8")


def generate_api_and_feeds(
    models: list[dict[str, Any]],
    radar: dict[str, Any],
    seo_models: list[dict[str, Any]],
    cfg: dict[str, Any],
    now_utc: dt.datetime,
) -> None:
    """Write docs/api/prices.json, docs/rss.xml, docs/sitemap.xml, docs/robots.txt."""
    API_DIR.mkdir(parents=True, exist_ok=True)
    site_url = cfg["site_url"]
    updated_iso = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    rfc822 = now_utc.strftime("%a, %d %b %Y %H:%M:%S +0000")
    today_str = now_utc.strftime("%Y-%m-%d")

    # 1. api/prices.json
    api_payload = {
        "updated_at": updated_iso,
        "source": OPENROUTER_API_URL,
        "total_models": len(models),
        "free_models_count": len(radar["free_models"]),
        "radar": {
            "new_models": radar["new_models"],
            "price_changes": radar["price_changes"],
        },
        "models": models,
    }
    (API_DIR / "prices.json").write_text(
        json.dumps(api_payload, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # 2. rss.xml
    summary_parts = [
        f"Tracked {len(models)} live LLM APIs ({len(radar['free_models'])} free).",
        f"New models today: {len(radar['new_models'])}.",
        f"Price changes today: {len(radar['price_changes'])}.",
    ]
    rss_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>LLM Cost Radar — Daily LLM API Pricing Updates</title>
    <link>{xml_escape(site_url)}/</link>
    <description>Daily automated tracking of LLM API prices, free models, and price drops.</description>
    <lastBuildDate>{rfc822}</lastBuildDate>
    <item>
      <title>LLM Cost Radar Update — {today_str}</title>
      <link>{xml_escape(site_url)}/?date={today_str}</link>
      <guid isPermaLink="false">llm-cost-radar-{today_str}</guid>
      <pubDate>{rfc822}</pubDate>
      <description>{xml_escape(' '.join(summary_parts))}</description>
    </item>
  </channel>
</rss>
"""
    (DOCS_DIR / "rss.xml").write_text(rss_xml, encoding="utf-8")

    # 3. sitemap.xml
    urls = [
        f"{site_url}/",
        f"{site_url}/free-models.html",
    ] + [f"{site_url}/models/{m['slug']}.html" for m in seo_models]

    url_entries = "\n".join(
        f"  <url><loc>{xml_escape(u)}</loc><lastmod>{today_str}</lastmod><changefreq>daily</changefreq></url>"
        for u in urls
    )
    sitemap_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
{url_entries}
</urlset>
"""
    (DOCS_DIR / "sitemap.xml").write_text(sitemap_xml, encoding="utf-8")

    # 4. robots.txt
    robots_txt = f"""User-agent: *
Allow: /

Sitemap: {site_url}/sitemap.xml
"""
    (DOCS_DIR / "robots.txt").write_text(robots_txt, encoding="utf-8")


def update_readme(
    models: list[dict[str, Any]],
    radar: dict[str, Any],
    cfg: dict[str, Any],
    now_utc: dt.datetime,
) -> None:
    """Write/update root README.md with Top 10 Free & Top 10 Cheapest Paid APIs Today."""
    site_url = cfg["site_url"]
    updated_display = now_utc.strftime("%Y-%m-%d %H:%M UTC")

    top_free = radar["free_models"][:10]
    free_rows = "\n".join(
        f"| {i+1} | `{m['id']}` | {m['name']} | {fmt_ctx(m['context_length'])} | $0.00 / $0.00 |"
        for i, m in enumerate(top_free)
    )

    paid_models = sorted(
        [m for m in models if not m["is_free"] and not m["is_variable"]],
        key=lambda x: (x["blended_per_1m"] or 999999.0, -x["context_length"]),
    )[:10]
    paid_rows = "\n".join(
        f"| {i+1} | `{m['id']}` | {m['name']} | {fmt_ctx(m['context_length'])} | {fmt_price(m['input_per_1m'])} / {fmt_price(m['output_per_1m'])} |"
        for i, m in enumerate(paid_models)
    )

    readme = f"""# LLM Cost Radar

**Live, 100% auto-updating LLM API pricing tracker & monthly cost calculator.**

- **Live Dashboard:** {site_url}/
- **Free LLM APIs Page:** {site_url}/free-models.html
- **JSON Dataset:** {site_url}/api/prices.json
- **Last Updated:** `{updated_display}` ({len(models)} models tracked, {len(radar['free_models'])} free)

---

## Top 10 Free LLM APIs Today

| # | Model ID | Name | Context | Input / Output (1M) |
|---|----------|------|---------|---------------------|
{free_rows}

## Top 10 Cheapest Paid LLM APIs Today

| # | Model ID | Name | Context | Input / Output (1M) |
|---|----------|------|---------|---------------------|
{paid_rows}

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
"""
    README_FILE.write_text(readme, encoding="utf-8")


def main() -> None:
    now_utc = dt.datetime.now(dt.timezone.utc)
    DOCS_DIR.mkdir(parents=True, exist_ok=True)

    print("Loading monetization.json...")
    cfg = load_monetization()

    print(f"Fetching live models from {OPENROUTER_API_URL}...")
    raw_models = fetch_openrouter_models()
    models = normalize_models(raw_models)
    print(f"Normalized {len(models)} models.")

    print("Updating 30-day history and computing Today's Radar...")
    radar = update_history_and_compute_radar(models, now_utc)
    print(
        f"Free models: {len(radar['free_models'])} | "
        f"New today: {len(radar['new_models'])} | "
        f"Price changes: {len(radar['price_changes'])}"
    )

    print(f"Selecting {SEO_MODEL_COUNT} models for static SEO pages...")
    seo_models = select_seo_models(models, SEO_MODEL_COUNT)

    print("Writing CSS/JS assets and HTML pages...")
    write_styles_and_js()
    generate_index_html(models, radar, cfg, now_utc)
    generate_free_models_html(models, radar, cfg, now_utc)
    generate_model_seo_pages(seo_models, cfg, now_utc)
    generate_api_and_feeds(models, radar, seo_models, cfg, now_utc)
    update_readme(models, radar, cfg, now_utc)

    print("Build complete! Output ready in docs/, data/, and README.md.")


if __name__ == "__main__":
    main()

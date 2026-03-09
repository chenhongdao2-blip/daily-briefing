# Daily Briefing / 每日行业简报

Config-driven daily news briefing engine. Fetches market data, news from RSS/Apify/Perplexity, generates AI summaries, and pushes to Telegram / ServerChan / Email.

配置驱动的每日新闻推送引擎。支持多行业（医药、宏观、房地产等），可自定义数据源和推送渠道。

## Features / 功能

- **Multi-industry profiles** — pharma, macro, real estate, or custom / 多行业模板
- **Multiple data sources** — yfinance, RSS, Apify actors, Perplexity, Yahoo Finance / 多数据源
- **AI-powered summaries** — works with any OpenAI-compatible API (GPT, DeepSeek, Moonshot, Claude via relay) / AI 摘要
- **Two-step classification** — auto-classify news by category and importance / 两步分类
- **Multi-channel push** — Telegram, ServerChan (Server酱), Email / 多渠道推送
- **Optional extras** — Apify for web scraping, Perplexity for real-time search / 可选增强

## Quick Start / 快速开始

```bash
# 1. Clone
git clone https://github.com/YOUR_USERNAME/daily-briefing.git
cd daily-briefing

# 2. Install dependencies
pip install -r requirements.txt

# 3. Interactive setup (creates ~/.daily-briefing/config.json)
python3 setup.py

# 4. Test run
python3 ~/.daily-briefing/daily_briefing.py --test

# 5. Full run
python3 ~/.daily-briefing/daily_briefing.py
```

## Profiles / 行业模板

| Profile | Description |
|---------|-------------|
| `pharma.json` | Biotech/pharma: CMSI coverage stocks, Fierce Biotech RSS, HLTH, FDA catalysts |
| `macro.json` | Macro: global indices, commodities, FX, central bank news |
| `realestate.json` | Real estate: REITs, homebuilders, housing data |
| `_template.json` | Blank template for custom industries |

## Configuration / 配置说明

Config is stored at `~/.daily-briefing/config.json` (chmod 600). Key sections:

```jsonc
{
  "name": "My Briefing",        // Display name
  "language": "zh",              // "zh" or "en"
  "messages": [                  // Each message = one push
    {
      "name": "Market Brief",
      "watchlist": {"Group": ["TICKER1", "TICKER2"]},
      "rss_feeds": [{"name": "...", "url": "..."}],
      "apify_actors": [{"actor_id": "...", "input": {}, "label": "..."}],
      "yahoo_news_tickers": ["TICKER"],
      "perplexity_query": "...",
      "classify_categories": ["【Cat1】", "【Cat2】"],
      "two_step_classify": true,
      "summary_prompt_extra": "..."
    }
  ],
  "delivery": {
    "telegram_enabled": true,
    "telegram_bot_token": "...",
    "telegram_chat_id": "...",
    "serverchan_key": "...",
    "email": {"enabled": false, "to": "", "...": "..."}
  },
  "api": {
    "base_url": "https://api.openai.com/v1",  // Any OpenAI-compatible endpoint
    "api_key": "sk-...",
    "model": "gpt-4o"
  },
  "perplexity_key": "",          // Optional
  "apify_token": "",             // Optional
  "proxy": ""                    // Optional, e.g. "http://127.0.0.1:7897"
}
```

## Usage / 使用方式

```bash
# Test mode (print only, no push)
python3 ~/.daily-briefing/daily_briefing.py --test

# Fetch only (no AI summary, useful for debugging data sources)
python3 ~/.daily-briefing/daily_briefing.py --fetch

# Full run (fetch + summarize + push)
python3 ~/.daily-briefing/daily_briefing.py

# Use a different config file
python3 ~/.daily-briefing/daily_briefing.py --config /path/to/config.json
```

## Cron / 定时任务

The setup script can auto-add a cron job. Or manually:

```bash
crontab -e
# Add:
0 8 * * * cd ~/.daily-briefing && python3 daily_briefing.py >> logs/cron.log 2>&1
```

## Optional: Apify

[Apify](https://apify.com) actors enhance news fetching for sites that need JS rendering or structured scraping. Get a free API token at apify.com.

Used actors:
- `lukaskrivka~article-extractor-smart` — extracts articles from any URL (used for HLTH digital health news)
- `constant_quadruped~fda-catalyst-alerts` — FDA PDUFA dates, Phase 3 readouts (pharma profile)

## License

MIT

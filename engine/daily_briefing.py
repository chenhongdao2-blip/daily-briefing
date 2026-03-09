#!/usr/bin/env python3
"""
daily_briefing.py -- Config-driven daily news briefing engine
=============================================================
Fetches market data, news from RSS/Apify/Perplexity, generates AI summaries,
and pushes to Telegram / ServerChan / Email.

Usage:
    python3 daily_briefing.py                          # Run with default config
    python3 daily_briefing.py --config my_config.json  # Use custom config
    python3 daily_briefing.py --test                   # Test mode (print only)
    python3 daily_briefing.py --fetch                  # Fetch only, no AI summary
"""

import argparse
import json
import logging
import smtplib
import ssl
import subprocess
import sys
import time
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr, formatdate
from pathlib import Path

try:
    import feedparser
except ImportError:
    feedparser = None

try:
    import requests
except ImportError:
    print("ERROR: requests is required. Run: pip install requests")
    sys.exit(1)

try:
    import yfinance as yf
except ImportError:
    yf = None

try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None

# ─── Logging ──────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("daily_briefing")

# ─── Constants ────────────────────────────────────────────
DEFAULT_CONFIG_PATH = Path.home() / ".daily-briefing" / "config.json"
NO_PROXY = {"http": None, "https": None}


# ─── Config ───────────────────────────────────────────────

def load_config(path: Path) -> dict:
    """Load and validate config file."""
    if not path.exists():
        print(f"ERROR: Config not found: {path}")
        print("Run setup.py first, or specify --config path.")
        sys.exit(1)
    with open(path) as f:
        return json.load(f)


def get_proxy(config: dict) -> dict | None:
    """Return proxy dict from config, or None."""
    p = config.get("proxy", "")
    if p:
        return {"http": p, "https": p}
    return None


# ─── Data Fetching ────────────────────────────────────────

def fetch_watchlist(watchlist: dict, proxy: dict | None) -> str:
    """Fetch quotes for a watchlist group using yfinance."""
    if not yf:
        return "(yfinance not installed, skipping watchlist)"
    lines = []
    for group_name, tickers in watchlist.items():
        group_lines = []
        for ticker in tickers:
            try:
                t = yf.Ticker(ticker)
                info = t.fast_info
                price = getattr(info, "last_price", None)
                prev = getattr(info, "previous_close", None)
                if price and prev and prev != 0:
                    change_pct = (price - prev) / prev * 100
                    arrow = "▲" if change_pct >= 0 else "▼"
                    group_lines.append(f"  {ticker}: ${price:.2f} {arrow}{abs(change_pct):.2f}%")
                else:
                    group_lines.append(f"  {ticker}: N/A")
            except Exception as e:
                group_lines.append(f"  {ticker}: error ({e})")
        lines.append(f"[{group_name}]")
        lines.extend(group_lines)
        lines.append("")
    return "\n".join(lines)


def fetch_rss(feeds: list[dict]) -> str:
    """Fetch RSS feeds. Each feed: {"name": ..., "url": ...}."""
    if not feedparser:
        return "(feedparser not installed, skipping RSS)"
    all_entries = []
    for feed_cfg in feeds:
        name = feed_cfg.get("name", "RSS")
        url = feed_cfg.get("url", "")
        if not url:
            continue
        try:
            feed = feedparser.parse(url)
            for entry in feed.entries[:5]:
                title = entry.get("title", "")
                if BeautifulSoup and "<" in title:
                    title = BeautifulSoup(title, "html.parser").get_text(strip=True)
                published = entry.get("published", "")
                all_entries.append(f"- {title} ({published})")
        except Exception as e:
            log.warning(f"RSS fetch failed ({name}): {e}")
    if not all_entries:
        return "RSS: no data"
    return "\n".join(all_entries[:15])


def fetch_yahoo_news(tickers: list[str]) -> str:
    """Fetch Yahoo Finance news for given tickers."""
    if not yf or not tickers:
        return ""
    items = []
    for ticker in tickers:
        try:
            t = yf.Ticker(ticker)
            news = t.news
            if news:
                for item in news[:3]:
                    content = item.get("content", {})
                    title = content.get("title", "")
                    if title:
                        items.append(f"- [{ticker}] {title}")
        except Exception as e:
            log.warning(f"Yahoo news failed ({ticker}): {e}")
    if not items:
        return ""
    return "\n".join(items[:10])


def fetch_perplexity(api_key: str, query: str, proxy: dict | None) -> str:
    """Search Perplexity for latest news."""
    if not api_key:
        return "Perplexity: API key not configured"
    today = datetime.now().strftime("%Y-%m-%d")
    query = query.replace("{today}", today)
    try:
        resp = requests.post(
            "https://api.perplexity.ai/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={"model": "sonar-pro", "messages": [{"role": "user", "content": query}], "max_tokens": 1000},
            proxies=proxy, timeout=30,
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]
    except Exception as e:
        log.warning(f"Perplexity failed: {e}")
        return "Perplexity: failed"


def run_apify_actor(actor_id: str, run_input: dict, token: str, proxy: dict | None, timeout: int = 120) -> list | None:
    """Run an Apify Actor and return dataset items."""
    if not token:
        return None
    try:
        resp = requests.post(
            f"https://api.apify.com/v2/acts/{actor_id}/run-sync-get-dataset-items",
            params={"token": token},
            json=run_input,
            proxies=proxy, timeout=timeout,
        )
        resp.raise_for_status()
        return resp.json()
    except Exception as e:
        log.warning(f"Apify Actor {actor_id} failed: {e}")
        return None


def fetch_apify_sources(actors: list[dict], token: str, proxy: dict | None) -> str:
    """Fetch data from configured Apify actors."""
    if not token or not actors:
        return ""
    all_lines = []
    for actor_cfg in actors:
        actor_id = actor_cfg.get("actor_id", "")
        label = actor_cfg.get("label", actor_id)
        run_input = actor_cfg.get("input", {})
        if not actor_id:
            continue
        items = run_apify_actor(actor_id, run_input, token, proxy)
        if not items:
            continue
        lines = []
        for item in items[:10]:
            title = item.get("title", item.get("description", ""))
            date = item.get("date", item.get("catalystDate", ""))[:10] if item.get("date") or item.get("catalystDate") else ""
            if title:
                lines.append(f"- {title} ({date})" if date else f"- {title}")
        if lines:
            all_lines.append(f"[{label}]")
            all_lines.extend(lines)
            all_lines.append("")
    return "\n".join(all_lines)


# ─── Pharma Coverage (optional) ──────────────────────────

def parse_pharma_coverage(md_path: str) -> list[dict]:
    """Parse pharma_coverage.md, return stock list."""
    path = Path(md_path).expanduser()
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8")
    stocks = []
    current = None
    for line in text.split("\n"):
        line = line.strip()
        if line.startswith("## ") and not line.startswith("## Team") and not line.startswith("## Coverage"):
            if current:
                stocks.append(current)
            current = {"ticker_raw": line[3:].strip()}
        elif current and line.startswith("- "):
            kv = line[2:]
            if ": " in kv:
                key, val = kv.split(": ", 1)
                key, val = key.strip(), val.strip()
                if key == "中文名":
                    current["name_cn"] = val
                elif key == "English":
                    current["name_en"] = val
                elif key == "Market":
                    current["market"] = val
                elif key == "Rating":
                    current["rating"] = val.split(" / ")[1] if " / " in val else val
                elif key == "Target Price":
                    current["target_price"] = val
    if current:
        stocks.append(current)
    for s in stocks:
        raw = s["ticker_raw"]
        parts = raw.split()
        if len(parts) == 2:
            code, market = parts
            if market == "HK":
                s["yf_ticker"] = f"{code.zfill(4)}.HK"
            elif market == "US":
                s["yf_ticker"] = code
            elif market == "CH":
                s["yf_ticker"] = f"{code}.SS" if code.startswith("688") else f"{code}.SZ"
            else:
                s["yf_ticker"] = code
        else:
            s["yf_ticker"] = raw
    return stocks


def fetch_pharma_quotes(stocks: list[dict]) -> str:
    """Fetch and format CMSI coverage stock quotes."""
    if not yf or not stocks:
        return ""
    log.info(f"Fetching pharma quotes ({len(stocks)} stocks)...")
    results = []
    for s in stocks:
        ticker = s["yf_ticker"]
        try:
            t = yf.Ticker(ticker)
            info = t.fast_info
            price = getattr(info, "last_price", None)
            prev = getattr(info, "previous_close", None)
            if price and prev and prev != 0:
                change_pct = (price - prev) / prev * 100
            else:
                price, change_pct = None, 0.0
        except Exception:
            price, change_pct = None, 0.0
        results.append({**s, "price": price, "change_pct": change_pct})
    results.sort(key=lambda x: x["change_pct"], reverse=True)

    lines = []
    for q in results:
        name = q.get("name_cn", q["ticker_raw"])
        rating = q.get("rating", "")
        tp = q.get("target_price", "")
        if q["price"] is not None:
            pct = q["change_pct"]
            arrow = "▲" if pct >= 0 else "▼"
            mark = " !!" if abs(pct) >= 5 else (" !" if abs(pct) >= 3 else "")
            lines.append(f"  {q['yf_ticker']} {name} ({rating} TP:{tp}): ${q['price']:.2f} {arrow}{abs(pct):.2f}%{mark}")
        else:
            lines.append(f"  {q['yf_ticker']} {name} ({rating} TP:{tp}): N/A")
    return "\n".join(lines)


# ─── AI Summary ──────────────────────────────────────────

def _call_openai_compatible(prompt: str, base_url: str, api_key: str, model: str, proxy: dict | None) -> str | None:
    """Call OpenAI-compatible API (works with Hajimi, DeepSeek, Moonshot, GPT, etc.)."""
    for attempt in range(2):
        try:
            resp = requests.post(
                f"{base_url}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": 4000},
                proxies=proxy, timeout=120,
            )
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"]
        except Exception as e:
            log.warning(f"AI call failed (attempt {attempt+1}/2): {e}")
            if attempt == 0:
                time.sleep(3)
    return None


def _classify_news(raw_data: str, categories: list[str], config: dict, proxy: dict | None) -> str:
    """Step 1: Classify and tag news items."""
    if not categories:
        return ""
    log.info("Classifying news (Step 1)...")
    cats = "".join(categories)
    lang = config.get("language", "zh")
    if lang == "zh":
        prompt = f"""你是新闻编辑。请对以下原始新闻数据中的每条新闻进行分类和重要性标注。
注意：行情数据（股价涨跌）不需要分类，只对新闻/事件类内容分类。

对每条新闻：
1. 加分类前缀，从以下选择：{cats}
2. 标注重要性：HIGH（重大）MED（关注）LOW（参考）
3. 一句话概括

输出格式（每行一条）：
分类前缀 | 重要性 | 概括

原始数据：
{raw_data}"""
    else:
        prompt = f"""You are a news editor. Classify each news item below.
Categories: {cats}
Importance: HIGH / MED / LOW
Format per line: Category | Importance | One-line summary

Raw data:
{raw_data}"""

    api = config.get("api", {})
    return _call_openai_compatible(prompt, api["base_url"], api["api_key"], api["model"], proxy) or ""


def generate_summary(raw_data: str, config: dict, msg_cfg: dict, proxy: dict | None, classified: str = "") -> dict:
    """Generate AI summary in configured language. Returns {text, markdown, html}."""
    topic = msg_cfg.get("name", "News")
    extra = msg_cfg.get("summary_prompt_extra", "")
    lang = config.get("language", "zh")
    today_str = datetime.now().strftime("%Y-%m-%d")

    if lang == "zh":
        today_display = datetime.now().strftime("%Y年%m月%d日")
        classify_ref = ""
        if classified:
            classify_ref = f"\n参考以下分类结果，确保每条新闻前面都有分类前缀：\n{classified}\n"
        prompt = f"""你是一位专业的分析师助理。以下是今日（{today_display}）的{topic}原始数据。

请生成一份简洁的中文快报。要求：
- 全部使用中文，公司名后可括注英文 ticker
- 重要程度用标记：🔴重大 🟡关注 🟢参考
- 每个要点简洁有力
{classify_ref}{extra}

原始数据：
{raw_data}

请输出三个版本：
1. 纯文本版本（用 ===TEXT=== 开头和结尾包裹）— 简洁纯文本，适合 Telegram
2. Markdown 版本（用 ===MARKDOWN=== 开头和结尾包裹）— 适合手机阅读
3. HTML 版本（用 ===HTML=== 开头和结尾包裹）— 用内联样式，适合邮件"""
    else:
        classify_ref = ""
        if classified:
            classify_ref = f"\nRefer to these classifications:\n{classified}\n"
        prompt = f"""You are a professional analyst assistant. Below is raw data for {topic} on {today_str}.

Generate a concise briefing. Requirements:
- Use importance markers: 🔴 Major 🟡 Watch 🟢 FYI
- Be concise and actionable
{classify_ref}{extra}

Raw data:
{raw_data}

Output three versions:
1. Plain text (wrapped with ===TEXT===) — for Telegram
2. Markdown (wrapped with ===MARKDOWN===) — for mobile
3. HTML (wrapped with ===HTML===) — inline styles for email"""

    api = config.get("api", {})
    content = _call_openai_compatible(prompt, api["base_url"], api["api_key"], api["model"], proxy)

    if not content:
        fallback = "⚠️ AI summary failed, raw data below:\n\n" if lang == "en" else "⚠️ AI 摘要生成失败，以下为原始数据：\n\n"
        return {"text": fallback + raw_data, "markdown": fallback + raw_data, "html": f"<pre>{fallback}{raw_data}</pre>"}

    return _parse_versions(content)


def _parse_versions(content: str) -> dict:
    """Parse ===TEXT=== / ===MARKDOWN=== / ===HTML=== sections."""
    def _extract(tag: str) -> str:
        if tag not in content:
            return ""
        parts = content.split(tag)
        if len(parts) >= 3:
            return parts[1].strip()
        elif len(parts) == 2:
            remainder = parts[1]
            for other_tag in ["===TEXT===", "===MARKDOWN===", "===HTML==="]:
                if other_tag != tag and other_tag in remainder:
                    remainder = remainder.split(other_tag)[0]
            return remainder.strip()
        return ""

    text = _extract("===TEXT===") or content
    md = _extract("===MARKDOWN===") or text
    html = _extract("===HTML===") or f"<pre style='font-family: sans-serif; line-height: 1.6;'>{text}</pre>"
    return {"text": text, "markdown": md, "html": html}


# ─── Push Channels ───────────────────────────────────────

def push_serverchan(key: str, title: str, content: str) -> bool:
    """Push via ServerChan (Server酱)."""
    if not key:
        return False
    log.info(f"ServerChan push: {title}")
    try:
        resp = requests.post(f"https://sctapi.ftqq.com/{key}.send",
                             data={"title": title, "desp": content},
                             proxies=NO_PROXY, timeout=15)
        resp.raise_for_status()
        if resp.json().get("code") == 0:
            log.info("ServerChan push OK")
            return True
        log.error(f"ServerChan push failed: {resp.json()}")
        return False
    except Exception as e:
        log.error(f"ServerChan push failed: {e}")
        return False


def push_telegram(bot_token: str, chat_id: str, text: str, proxy: str = "") -> bool:
    """Push via Telegram Bot."""
    if not bot_token or not chat_id:
        return False
    log.info("Telegram push...")
    try:
        if len(text) > 4000:
            text = text[:3997] + "..."
        proxies = {"https": proxy, "http": proxy} if proxy else None
        resp = requests.post(
            f"https://api.telegram.org/bot{bot_token}/sendMessage",
            json={"chat_id": chat_id, "text": text, "disable_web_page_preview": True},
            proxies=proxies, timeout=15,
        )
        resp.raise_for_status()
        if resp.json().get("ok"):
            log.info("Telegram push OK")
            return True
        log.error(f"Telegram push failed: {resp.json()}")
        return False
    except Exception as e:
        log.error(f"Telegram push failed: {e}")
        return False


def push_email_smtp(to: str, subject: str, html: str, text: str,
                    smtp_host: str, smtp_port: int, sender: str, password: str,
                    sender_name: str = "Daily Briefing") -> bool:
    """Push via SMTP email."""
    if not to or not password:
        return False
    log.info(f"Email push: {subject}")
    try:
        msg = MIMEMultipart("alternative")
        msg["From"] = formataddr((sender_name, sender))
        msg["To"] = to
        msg["Subject"] = subject
        msg["Date"] = formatdate(localtime=True)
        msg.attach(MIMEText(text, "plain", "utf-8"))
        msg.attach(MIMEText(html, "html", "utf-8"))
        context = ssl.create_default_context()
        with smtplib.SMTP_SSL(smtp_host, smtp_port, context=context, timeout=30) as server:
            server.login(sender, password)
            server.sendmail(sender, [to], msg.as_string())
        log.info("Email push OK")
        return True
    except Exception as e:
        log.error(f"Email push failed: {e}")
        return False


def push_all(config: dict, title: str, summary: dict) -> dict:
    """Push to all configured channels."""
    delivery = config.get("delivery", {})
    results = {}

    sc_key = delivery.get("serverchan_key", "")
    if sc_key:
        results["serverchan"] = push_serverchan(sc_key, title, summary.get("markdown", summary["text"]))

    if delivery.get("telegram_enabled"):
        results["telegram"] = push_telegram(
            delivery.get("telegram_bot_token", ""),
            delivery.get("telegram_chat_id", ""),
            f"{title}\n\n{summary['text']}",
            delivery.get("telegram_proxy", ""),
        )

    email_cfg = delivery.get("email", {})
    if email_cfg.get("enabled") and email_cfg.get("to"):
        results["email"] = push_email_smtp(
            email_cfg["to"], title, summary["html"], summary["text"],
            email_cfg.get("smtp_host", "smtp.gmail.com"),
            email_cfg.get("smtp_port", 465),
            email_cfg.get("sender", ""),
            email_cfg.get("password", ""),
            config.get("name", "Daily Briefing"),
        )

    return results


# ─── Main ─────────────────────────────────────────────────

def build_message_data(msg_cfg: dict, config: dict, proxy: dict | None) -> str:
    """Fetch all data sources for a single message, return raw text."""
    sections = []

    # Watchlist quotes
    watchlist = msg_cfg.get("watchlist", {})
    if watchlist:
        sections.append(fetch_watchlist(watchlist, proxy))

    # Pharma coverage (optional, pharma profile only)
    pharma_path = msg_cfg.get("pharma_coverage_path", "")
    if pharma_path:
        stocks = parse_pharma_coverage(pharma_path)
        if stocks:
            sections.append(fetch_pharma_quotes(stocks))

    # RSS feeds
    rss = msg_cfg.get("rss_feeds", [])
    if rss:
        sections.append(fetch_rss(rss))

    # Apify actors
    apify_actors = msg_cfg.get("apify_actors", [])
    apify_token = config.get("apify_token", "")
    if apify_actors and apify_token:
        sections.append(fetch_apify_sources(apify_actors, apify_token, proxy))

    # Yahoo news tickers
    yahoo_tickers = msg_cfg.get("yahoo_news_tickers", [])
    if yahoo_tickers:
        yahoo = fetch_yahoo_news(yahoo_tickers)
        if yahoo:
            sections.append(yahoo)

    # Perplexity search
    pplx_query = msg_cfg.get("perplexity_query", "")
    pplx_key = config.get("perplexity_key", "")
    if pplx_query and pplx_key:
        sections.append(fetch_perplexity(pplx_key, pplx_query, proxy))

    return "\n\n".join(s for s in sections if s)


def main():
    parser = argparse.ArgumentParser(description="Daily Briefing Engine")
    parser.add_argument("--config", type=str, default=str(DEFAULT_CONFIG_PATH), help="Config file path")
    parser.add_argument("--test", action="store_true", help="Test mode: print only, no push")
    parser.add_argument("--fetch", action="store_true", help="Fetch only, no AI summary")
    args = parser.parse_args()

    config = load_config(Path(args.config))
    proxy = get_proxy(config)
    today = datetime.now().strftime("%Y-%m-%d")
    messages_cfg = config.get("messages", [])

    log.info("=" * 60)
    log.info(f"Daily Briefing [{config.get('name', 'default')}] starting")
    log.info("=" * 60)

    all_results = {}

    for i, msg_cfg in enumerate(messages_cfg):
        msg_name = msg_cfg.get("name", f"Message {i+1}")
        log.info(f"-- {msg_name} --")

        # Fetch raw data
        raw_data = build_message_data(msg_cfg, config, proxy)

        if args.fetch:
            print(f"\n{'='*60}\n[{msg_name}]\n{'='*60}")
            print(raw_data)
            continue

        # Two-step classify if enabled
        classified = ""
        if msg_cfg.get("two_step_classify"):
            categories = msg_cfg.get("classify_categories", [])
            if i > 0:
                log.info("Waiting 5s before classification...")
                time.sleep(5)
            classified = _classify_news(raw_data, categories, config, proxy)
            log.info("Waiting 5s before summary...")
            time.sleep(5)
        elif i > 0:
            log.info("Waiting 5s before summary...")
            time.sleep(5)

        # Generate summary
        summary = generate_summary(raw_data, config, msg_cfg, proxy, classified)
        title = f"{msg_name} {today}"

        if args.test:
            print(f"\n{'='*60}\n[{msg_name} - TEXT]\n{'='*60}")
            print(summary["text"])
            print(f"\n{'='*60}\n[{msg_name} - MARKDOWN]\n{'='*60}")
            print(summary.get("markdown", "(not generated)"))
            continue

        # Push
        log.info(f"-- Pushing {msg_name} --")
        results = push_all(config, title, summary)
        all_results[msg_name] = results

    if args.fetch or args.test:
        if args.test:
            print(f"\n{'='*60}\nTest mode, not pushing.\n{'='*60}")
        return

    # Summary
    log.info("=" * 60)
    log.info("Push results:")
    for msg_name, results in all_results.items():
        for ch, ok in results.items():
            log.info(f"  [{msg_name}] {ch}: {'OK' if ok else 'FAILED'}")
    log.info("=" * 60)

    # Save log
    log_dir = Path(args.config).parent / "logs"
    log_dir.mkdir(exist_ok=True)
    with open(log_dir / f"briefing_{today}.json", "w") as f:
        json.dump({"date": today, "results": {k: v for k, v in all_results.items()},
                    "timestamp": datetime.now().isoformat()}, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()

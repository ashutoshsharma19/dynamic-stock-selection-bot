import json
import logging
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd
import pandas_market_calendars as mcal
import requests
import yfinance as yf
from dotenv import load_dotenv
from openai import OpenAI
from ta.momentum import RSIIndicator
from ta.trend import MACD, SMAIndicator
from ta.volatility import AverageTrueRange

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)
logger = logging.getLogger("dynamic-stock-bot")


class ConfigError(Exception):
    pass


class DynamicStockBot:
    def __init__(self) -> None:
        # Files
        self.master_universe_file = Path(os.getenv("MASTER_UNIVERSE_FILE", "master_universe.txt"))
        self.universe_file = Path(os.getenv("UNIVERSE_FILE", "universe.txt"))
        self.output_dir = Path(os.getenv("OUTPUT_DIR", "reports"))
        self.output_dir.mkdir(parents=True, exist_ok=True)

        # API / model config
        self.openai_api_key = os.getenv("OPENAI_API_KEY")
        self.news_api_key = os.getenv("NEWSAPI_KEY")
        self.openai_model = os.getenv("OPENAI_MODEL", "gpt-5.4-mini")

        # Screening config
        self.min_price = float(os.getenv("MIN_PRICE", "50"))
        self.min_avg_volume = float(os.getenv("MIN_AVG_VOLUME", "500000"))
        self.max_news_candidates = int(os.getenv("MAX_NEWS_CANDIDATES", "20"))
        self.daily_selection_count = int(os.getenv("DAILY_SELECTION_COUNT", "20"))
        self.final_pick_count = int(os.getenv("FINAL_PICK_COUNT", "10"))
        self.history_period = os.getenv("HISTORY_PERIOD", "6mo")
        self.history_interval = os.getenv("HISTORY_INTERVAL", "1d")

        self.openai_client = OpenAI(api_key=self.openai_api_key) if self.openai_api_key else None

        if not self.master_universe_file.exists():
            raise ConfigError(
                f"Master universe file not found: {self.master_universe_file}. "
                f"Run refresh_master_universe.py first."
            )

    # ---------------------------------------------------------------------
    # File handling
    # ---------------------------------------------------------------------
    def load_symbols_from_file(self, file_path: Path) -> List[str]:
        symbols: List[str] = []
        with file_path.open("r", encoding="utf-8") as f:
            for line in f:
                symbol = line.strip()
                if symbol and not symbol.startswith("#"):
                    symbols.append(symbol)

        if not symbols:
            raise ConfigError(f"Universe file is empty: {file_path}")
        return symbols

    def load_master_universe(self) -> List[str]:
        return self.load_symbols_from_file(self.master_universe_file)

    def load_daily_universe(self) -> List[str]:
        return self.load_symbols_from_file(self.universe_file)

    def write_daily_universe(self, symbols: List[str]) -> None:
        if not symbols:
            raise ConfigError("Cannot write empty daily universe.")
        self.universe_file.write_text("\n".join(symbols) + "\n", encoding="utf-8")
        logger.info("Updated %s with %d symbols", self.universe_file, len(symbols))

    # ---------------------------------------------------------------------
    # Market context
    # ---------------------------------------------------------------------
    def get_market_status(self) -> Dict[str, Any]:
        now = datetime.now()
        cal = mcal.get_calendar("XNSE")
        schedule = cal.schedule(
            start_date=now.date().isoformat(),
            end_date=now.date().isoformat()
        )
        is_open_day = not schedule.empty

        return {
            "date": now.date().isoformat(),
            "market_open_today": is_open_day,
            "market_day_type": "Trading Day" if is_open_day else "Non-Trading Day",
            "guidance": (
                "Market is open today. Treat picks as active candidates."
                if is_open_day
                else "Market is closed today. Treat picks as watchlist candidates for the next open session."
            ),
        }

    def get_market_overview(self) -> Dict[str, Any]:
        indices = {
            "NIFTY50": "^NSEI",
            "BANKNIFTY": "^NSEBANK",
            "SENSEX": "^BSESN",
        }
        output: Dict[str, Any] = {"indices": {}, "market_bias": "Sideways"}
        pct_changes: List[float] = []

        for label, symbol in indices.items():
            try:
                hist = yf.Ticker(symbol).history(period="5d", interval="1d", auto_adjust=False)
                if hist.empty or len(hist) < 2:
                    output["indices"][label] = {"status": "data unavailable"}
                    continue

                last_close = float(hist["Close"].iloc[-1])
                prev_close = float(hist["Close"].iloc[-2])
                change_pct = ((last_close - prev_close) / prev_close) * 100

                output["indices"][label] = {
                    "symbol": symbol,
                    "last_close": round(last_close, 2),
                    "change_pct": round(change_pct, 2),
                }
                pct_changes.append(change_pct)
            except Exception as exc:
                logger.warning("Failed market overview for %s: %s", label, exc)
                output["indices"][label] = {"status": "data unavailable"}

        if pct_changes:
            avg_change = sum(pct_changes) / len(pct_changes)
            if avg_change > 0.4:
                output["market_bias"] = "Bullish"
            elif avg_change < -0.4:
                output["market_bias"] = "Bearish"
            else:
                output["market_bias"] = "Sideways"

        return output

    # ---------------------------------------------------------------------
    # Price / indicators
    # ---------------------------------------------------------------------
    def fetch_price_history(self, symbol: str) -> Optional[pd.DataFrame]:
        try:
            hist = yf.Ticker(symbol).history(
                period=self.history_period,
                interval=self.history_interval,
                auto_adjust=False
            )
            if hist.empty or len(hist) < 60:
                return None
            return hist
        except Exception as exc:
            logger.warning("History fetch failed for %s: %s", symbol, exc)
            return None

    def compute_indicators(self, hist: pd.DataFrame) -> Dict[str, Any]:
        close = hist["Close"]
        high = hist["High"]
        low = hist["Low"]
        volume = hist["Volume"]

        rsi = RSIIndicator(close=close, window=14).rsi()
        macd_obj = MACD(close=close, window_slow=26, window_fast=12, window_sign=9)
        atr = AverageTrueRange(high=high, low=low, close=close, window=14).average_true_range()
        sma20 = SMAIndicator(close=close, window=20).sma_indicator()
        sma50 = SMAIndicator(close=close, window=50).sma_indicator()

        latest_close = float(close.iloc[-1])
        latest_volume = float(volume.iloc[-1])
        avg20_volume = float(volume.tail(20).mean())

        latest_rsi = float(rsi.iloc[-1])
        latest_macd = float(macd_obj.macd().iloc[-1])
        latest_macd_signal = float(macd_obj.macd_signal().iloc[-1])
        latest_atr = float(atr.iloc[-1])

        latest_sma20 = float(sma20.iloc[-1])
        latest_sma50 = float(sma50.iloc[-1])

        trend = "Sideways"
        if latest_close > latest_sma20 > latest_sma50:
            trend = "Uptrend"
        elif latest_close < latest_sma20 < latest_sma50:
            trend = "Downtrend"

        return {
            "latest_close": round(latest_close, 2),
            "latest_volume": int(latest_volume),
            "avg20_volume": int(avg20_volume),
            "volume_ratio": round(latest_volume / avg20_volume, 2) if avg20_volume else 1.0,
            "rsi": round(latest_rsi, 2),
            "macd": round(latest_macd, 4),
            "macd_signal": round(latest_macd_signal, 4),
            "atr": round(latest_atr, 2),
            "support": round(float(low.tail(20).min()), 2),
            "resistance": round(float(high.tail(20).max()), 2),
            "trend": trend,
        }

    def initial_filter(self, indicators: Dict[str, Any]) -> bool:
        if indicators["latest_close"] < self.min_price:
            return False
        if indicators["avg20_volume"] < self.min_avg_volume:
            return False
        return True

    def score_technical(self, indicators: Dict[str, Any]) -> float:
        score = 50.0

        if indicators["trend"] == "Uptrend":
            score += 15
        elif indicators["trend"] == "Downtrend":
            score -= 12

        rsi = indicators["rsi"]
        if 52 <= rsi <= 68:
            score += 12
        elif 45 <= rsi < 52:
            score += 5
        elif 68 < rsi <= 75:
            score += 2
        elif rsi > 75:
            score -= 8
        elif rsi < 35:
            score -= 6

        if indicators["macd"] > indicators["macd_signal"]:
            score += 10
        else:
            score -= 5

        vr = indicators["volume_ratio"]
        if vr >= 1.8:
            score += 12
        elif vr >= 1.3:
            score += 7
        elif vr >= 1.1:
            score += 3

        atr_ratio = indicators["atr"] / indicators["latest_close"] if indicators["latest_close"] else 0
        if atr_ratio > 0.05:
            score -= 8
        elif atr_ratio > 0.03:
            score -= 3

        price = indicators["latest_close"]
        support = indicators["support"]
        resistance = indicators["resistance"]
        if support < price < resistance:
            range_pos = (price - support) / max((resistance - support), 1e-9)
            if 0.45 <= range_pos <= 0.85:
                score += 4

        return round(max(1, min(99, score)), 1)

    # ---------------------------------------------------------------------
    # News / enrichment
    # ---------------------------------------------------------------------
    def fetch_news(self, query: str, page_size: int = 3) -> List[Dict[str, Any]]:
        if not self.news_api_key:
            return []

        url = "https://newsapi.org/v2/everything"
        params = {
            "q": query,
            "language": "en",
            "sortBy": "publishedAt",
            "pageSize": page_size,
            "apiKey": self.news_api_key,
        }

        try:
            response = requests.get(url, params=params, timeout=20)
            response.raise_for_status()
            data = response.json()
            return data.get("articles", [])[:page_size]
        except Exception as exc:
            logger.warning("News fetch failed for %s: %s", query, exc)
            return []

    def score_news_sentiment(self, news_items: List[Dict[str, Any]]) -> float:
        if not news_items:
            return -1.0

        joined = " ".join((item.get("title") or "").lower() for item in news_items)

        positive_terms = [
            "beats", "growth", "surge", "wins", "record", "strong",
            "upgrade", "expands", "profit rises", "bullish"
        ]
        negative_terms = [
            "misses", "falls", "drops", "loss", "probe", "fraud",
            "downgrade", "weak", "cuts", "decline", "bearish"
        ]

        score = 0.0
        for term in positive_terms:
            if term in joined:
                score += 2
        for term in negative_terms:
            if term in joined:
                score -= 2

        return max(-8, min(8, score))

    def classify_trade_type(self, indicators: Dict[str, Any], total_score: float) -> str:
        price = indicators["latest_close"]
        atr_ratio = indicators["atr"] / price if price else 0
        support = indicators["support"]
        resistance = indicators["resistance"]
        range_width = max(resistance - support, 1e-9)
        range_position = (price - support) / range_width

        momentum_setup = (
            indicators["volume_ratio"] >= 1.8
            or indicators["rsi"] >= 68
            or range_position >= 0.82
            or atr_ratio > 0.035
        )
        trend_setup = (
            indicators["trend"] == "Uptrend"
            and 50 <= indicators["rsi"] <= 68
            and indicators["macd"] > indicators["macd_signal"]
            and atr_ratio <= 0.035
        )

        if total_score >= 75 and momentum_setup:
            return "Short-term"
        if total_score >= 62 and trend_setup:
            return "Positional"
        return "Long-term"

    def risk_level(self, indicators: Dict[str, Any]) -> str:
        price = indicators["latest_close"]
        atr_ratio = indicators["atr"] / price if price else 0
        if atr_ratio > 0.03:
            return "High"
        if atr_ratio > 0.018:
            return "Medium"
        return "Low"

    def build_trade_levels(self, indicators: Dict[str, Any], trade_type: str) -> Dict[str, float]:
        close = indicators["latest_close"]
        atr = max(indicators["atr"], close * 0.01)

        if trade_type == "Short-term":
            target = close + 1.8 * atr
            stop = close - 1.1 * atr
        elif trade_type == "Positional":
            target = close + 3.0 * atr
            stop = close - 1.6 * atr
        else:
            target = close + 5.0 * atr
            stop = close - 2.2 * atr

        return {
            "entry": round(close, 2),
            "target": round(target, 2),
            "stop_loss": round(stop, 2),
        }

    # ---------------------------------------------------------------------
    # Universe scanning / ranking
    # ---------------------------------------------------------------------
    def scan_universe(self, symbols: List[str]) -> List[Dict[str, Any]]:
        screened: List[Dict[str, Any]] = []

        for idx, symbol in enumerate(symbols, start=1):
            logger.info("Scanning %s (%d/%d)", symbol, idx, len(symbols))
            hist = self.fetch_price_history(symbol)
            if hist is None:
                continue

            indicators = self.compute_indicators(hist)
            if not self.initial_filter(indicators):
                continue

            tech_score = self.score_technical(indicators)
            screened.append({
                "symbol": symbol,
                "indicators": indicators,
                "technical_score": tech_score,
            })

        screened.sort(key=lambda x: x["technical_score"], reverse=True)
        return screened

    def build_daily_universe_from_master(self, master_symbols: List[str]) -> List[Dict[str, Any]]:
        screened = self.scan_universe(master_symbols)
        if not screened:
            raise ConfigError("No stocks passed the initial screening from master universe.")

        selected = screened[:self.daily_selection_count]
        selected_symbols = [item["symbol"] for item in selected]
        self.write_daily_universe(selected_symbols)
        return selected

    def enrich_shortlist(self, screened: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        shortlist = screened[:self.max_news_candidates]
        enriched: List[Dict[str, Any]] = []

        for item in shortlist:
            symbol = item["symbol"]
            company_hint = symbol.replace(".NS", "")
            news_items = self.fetch_news(f'"{company_hint}" AND (India OR NSE OR BSE)', page_size=3)
            news_score = self.score_news_sentiment(news_items)
            total_score = round(max(1, min(99, item["technical_score"] + news_score)), 1)
            indicators = item["indicators"]
            trade_type = self.classify_trade_type(indicators, total_score)

            enriched.append({
                "symbol": symbol,
                "indicators": indicators,
                "technical_score": item["technical_score"],
                "news_score": news_score,
                "total_score": total_score,
                "trade_type": trade_type,
                "risk_level": self.risk_level(indicators),
                "trade_levels": self.build_trade_levels(indicators, trade_type),
                "news": [
                    {
                        "title": n.get("title"),
                        "source": (n.get("source") or {}).get("name"),
                        "publishedAt": n.get("publishedAt"),
                        "url": n.get("url"),
                    }
                    for n in news_items
                ],
            })

        enriched.sort(key=lambda x: x["total_score"], reverse=True)
        return enriched[:self.final_pick_count]

    # ---------------------------------------------------------------------
    # Reporting
    # ---------------------------------------------------------------------
    def build_prompt(self, payload: Dict[str, Any]) -> str:
        return f"""
Act as a disciplined Indian equities research assistant focused on NSE-listed stocks.

Your job is to analyze stocks every single day, including weekends and exchange holidays.

Core objective:
From the dynamically shortlisted candidates in the input JSON, identify the strongest opportunities for the day or next trading session.

Important operating rules:
1. Do not skip analysis on non-trading days.
2. If today is a non-trading day, produce a "Next Session Watchlist Report".
3. On non-trading days, entry, target, and stop-loss are watchlist levels for the next open market session.
4. Be practical and risk-aware. Avoid hype.
5. Do not invent facts. If data is missing, say "data unavailable".

Output structure:
# NSE Equity Watchlist Report

## Market Snapshot
- Date
- Trading Day / Non-Trading Day
- Market bias
- Index summary
- Preparation note

## Top 3 High-Conviction Picks

## Remaining Opportunities

For each stock include:
- Symbol
- Trade Type
- Probability Score
- Risk Level
- Entry / Target / Stop Loss
- Trend
- RSI interpretation
- MACD interpretation
- Volume interpretation
- Support / Resistance
- News summary in 1 line
- Analyst-style insight in 2 to 3 lines

## Market Risk Summary

## Disclaimer
"For informational purposes only, not financial advice."

Tone:
- Crisp
- Professional
- Brokerage-style
- No filler

Use total_score as the probability basis.

Input JSON:
{json.dumps(payload, indent=2)}
""".strip()

    def generate_llm_report(self, payload: Dict[str, Any]) -> str:
        if not self.openai_client:
            raise ConfigError("OPENAI_API_KEY not set.")

        prompt = self.build_prompt(payload)
        response = self.openai_client.responses.create(
            model=self.openai_model,
            input=prompt,
        )
        return response.output_text

    def normalize_report_text(self, report_text: str) -> str:
        replacements = {
            "## A. Header": "# NSE Equity Watchlist Report\n\n## Market Snapshot",
            "# A. Header": "# NSE Equity Watchlist Report\n\n## Market Snapshot",
            "## B. Top 3 High-Conviction Picks": "## Top 3 High-Conviction Picks",
            "## C. Remaining Opportunities": "## Remaining Opportunities",
            "## D. Market Risk Summary": "## Market Risk Summary",
            "## E. Disclaimer": "## Disclaimer",
        }

        normalized = report_text
        for old, new in replacements.items():
            normalized = normalized.replace(old, new)
        return normalized

    def generate_fallback_report(self, payload: Dict[str, Any]) -> str:
        market_status = payload["market_status"]
        market_overview = payload["market_overview"]
        stocks = payload["stocks"]

        lines: List[str] = []
        lines.append("# Dynamic Stock Selection Report")
        lines.append("")
        lines.append(f"**Date:** {market_status['date']}")
        lines.append(f"**Market Day Type:** {market_status['market_day_type']}")
        lines.append(f"**Market Bias:** {market_overview.get('market_bias', 'data unavailable')}")
        lines.append(f"**Note:** {market_status['guidance']}")
        lines.append("")

        lines.append("## Index Summary")
        for index_name, index_data in market_overview.get("indices", {}).items():
            if "last_close" in index_data:
                lines.append(
                    f"- **{index_name}**: {index_data['last_close']} "
                    f"({index_data['change_pct']}%)"
                )
            else:
                lines.append(f"- **{index_name}**: data unavailable")
        lines.append("")

        lines.append("## Top Opportunities")
        lines.append("")
        for idx, stock in enumerate(stocks, start=1):
            indicators = stock["indicators"]
            levels = stock["trade_levels"]
            news_titles = [n["title"] for n in stock.get("news", []) if n.get("title")]
            news_line = news_titles[0] if news_titles else "No meaningful recent news found."

            lines.append(f"### {idx}. {stock['symbol']}")
            lines.append(f"- **Trade Type:** {stock['trade_type']}")
            lines.append(f"- **Probability Score:** {stock['total_score']}%")
            lines.append(f"- **Risk Level:** {stock['risk_level']}")
            lines.append(
                f"- **Entry / Target / Stop Loss:** "
                f"{levels['entry']} / {levels['target']} / {levels['stop_loss']}"
            )
            lines.append(f"- **Trend:** {indicators['trend']}")
            lines.append(f"- **RSI:** {indicators['rsi']}")
            lines.append(
                f"- **MACD vs Signal:** {indicators['macd']} vs {indicators['macd_signal']}"
            )
            lines.append(f"- **Volume Ratio:** {indicators['volume_ratio']}")
            lines.append(
                f"- **Support / Resistance:** {indicators['support']} / {indicators['resistance']}"
            )
            lines.append(f"- **News Summary:** {news_line}")
            lines.append("")

        lines.append("## Disclaimer")
        lines.append("For informational purposes only, not financial advice.")
        lines.append("")

        return "\n".join(lines)

    def generate_report(self, payload: Dict[str, Any]) -> str:
        if self.openai_client:
            try:
                return self.normalize_report_text(self.generate_llm_report(payload))
            except Exception as exc:
                logger.warning("LLM report generation failed, using fallback report: %s", exc)

        return self.normalize_report_text(self.generate_fallback_report(payload))

    def markdown_inline_to_reportlab(self, text: str) -> str:
        escaped = (
            text.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )
        return re.sub(r"\*\*(.*?)\*\*", r"<b>\1</b>", escaped)

    def export_report_pdf(self, report_text: str, pdf_path: Path) -> None:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.lib.units import inch
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

        styles = getSampleStyleSheet()
        styles["Title"].fontName = "Helvetica-Bold"
        styles["Title"].fontSize = 18
        styles["Title"].leading = 22
        styles["Heading2"].fontSize = 14
        styles["Heading2"].leading = 18
        styles["Heading3"].fontSize = 11
        styles["Heading3"].leading = 15
        styles["BodyText"].fontSize = 9
        styles["BodyText"].leading = 12
        styles["BodyText"].spaceAfter = 4

        doc = SimpleDocTemplate(
            str(pdf_path),
            pagesize=A4,
            rightMargin=0.55 * inch,
            leftMargin=0.55 * inch,
            topMargin=0.5 * inch,
            bottomMargin=0.5 * inch,
            title="NSE Equity Watchlist Report",
        )

        story: List[Any] = []
        for raw_line in report_text.splitlines():
            line = raw_line.strip()
            if not line:
                story.append(Spacer(1, 6))
                continue
            if line == "---":
                story.append(Spacer(1, 8))
                continue

            if line.startswith("# "):
                story.append(Paragraph(self.markdown_inline_to_reportlab(line[2:]), styles["Title"]))
            elif line.startswith("## "):
                story.append(Paragraph(self.markdown_inline_to_reportlab(line[3:]), styles["Heading2"]))
            elif line.startswith("### "):
                story.append(Paragraph(self.markdown_inline_to_reportlab(line[4:]), styles["Heading3"]))
            elif line.startswith("- "):
                story.append(
                    Paragraph(
                        self.markdown_inline_to_reportlab(line[2:]),
                        styles["BodyText"],
                        bulletText="•",
                    )
                )
            else:
                story.append(Paragraph(self.markdown_inline_to_reportlab(line), styles["BodyText"]))

        doc.build(story)

    def save_outputs(self, payload: Dict[str, Any], report_text: str) -> Dict[str, str]:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        json_path = self.output_dir / f"dynamic_stock_payload_{ts}.json"
        report_path = self.output_dir / f"NSE_Equity_Watchlist_Report_{ts}.md"
        pdf_path = report_path.with_suffix(".pdf")

        json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        report_path.write_text(report_text, encoding="utf-8")
        self.export_report_pdf(report_text, pdf_path)

        return {
            "payload_json": str(json_path),
            "report_markdown": str(report_path),
            "report_pdf": str(pdf_path),
            "daily_universe_file": str(self.universe_file),
        }

    # ---------------------------------------------------------------------
    # Main run flow
    # ---------------------------------------------------------------------
    def run(self) -> Dict[str, Any]:
        master_symbols = self.load_master_universe()
        market_status = self.get_market_status()
        market_overview = self.get_market_overview()

        # Step 1: daily shortlist from master universe -> universe.txt
        selected_for_today = self.build_daily_universe_from_master(master_symbols)

        # Step 2: enrich/analyze selected shortlist
        final_picks = self.enrich_shortlist(selected_for_today)
        if not final_picks:
            return {"status": "empty", "message": "No stocks qualified after enrichment."}

        payload = {
            "generated_at": datetime.now().isoformat(),
            "market_status": market_status,
            "market_overview": market_overview,
            "master_universe_size": len(master_symbols),
            "daily_universe_size": len(selected_for_today),
            "final_pick_count": len(final_picks),
            "stocks": final_picks,
        }

        report_text = self.generate_report(payload)
        files = self.save_outputs(payload, report_text)

        return {
            "status": "success",
            "files": files,
            "top_symbols": [x["symbol"] for x in final_picks[:3]],
            "market_day_type": market_status["market_day_type"],
            "daily_universe_updated": True,
        }


if __name__ == "__main__":
    bot = DynamicStockBot()
    result = bot.run()
    print(json.dumps(result, indent=2))

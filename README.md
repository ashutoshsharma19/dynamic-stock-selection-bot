Here is your **ready-to-use `README.md` file** — you can copy-paste this directly into your project:

---

# 🚀 Dynamic Stock Selection Bot

An automated NSE stock analysis system that dynamically builds a daily trading universe, performs technical screening, enriches with news sentiment, and generates structured research reports.

---

## 🧠 Architecture Overview

This bot follows a **2-level stock selection pipeline**:

### 🔹 Master Universe (Weekly)

* Source: NSE Nifty 200 (auto-downloaded)
* File: `master_universe.txt`
* Refresh: Weekly

### 🔹 Daily Universe (Auto-generated)

* Derived from master universe via technical screening
* File: `universe.txt`
* Updated: Daily

### 🔹 Flow

```
master_universe.txt
        ↓ (weekly refresh)
bot.py → scan + rank
        ↓
universe.txt (top stocks)
        ↓
technical + news analysis
        ↓
reports/
```

---

## 📂 Project Structure

```
dynamic_stock_selection_bot/
│
├── bot.py
├── refresh_master_universe.py
├── scheduler.py
├── master_universe.txt
├── universe.txt
├── reports/
├── .env
├── requirements.txt
└── README.md
```

---

## ⚙️ Setup Instructions

### 1. Install Python

* Python **3.10+**

---

### 2. Create Virtual Environment

```
python -m venv venv
```

Activate:

```
venv\Scripts\activate
```

---

### 3. Install Dependencies

```
pip install -r requirements.txt
```

---

### 4. Create `.env` File

```
OPENAI_API_KEY=your_openai_key
NEWSAPI_KEY=your_newsapi_key

OPENAI_MODEL=gpt-5.4-mini

MASTER_UNIVERSE_FILE=master_universe.txt
UNIVERSE_FILE=universe.txt
OUTPUT_DIR=reports

MIN_PRICE=50
MIN_AVG_VOLUME=500000
DAILY_SELECTION_COUNT=20
MAX_NEWS_CANDIDATES=20
FINAL_PICK_COUNT=10

HISTORY_PERIOD=6mo
HISTORY_INTERVAL=1d
```

---

## ▶️ How to Run

### Step 1: Refresh Master Universe (First Time / Weekly)

```
python refresh_master_universe.py
```

---

### Step 2: Run Daily Bot

```
python bot.py
```

---

## 📊 What Happens When You Run `bot.py`

* Reads `master_universe.txt`
* Scans all stocks
* Selects top candidates
* Updates `universe.txt`
* Performs:

  * Technical analysis
  * News sentiment analysis
* Generates reports

---

## 📁 Output

Inside `reports/`:

* `dynamic_stock_payload_*.json`
* `dynamic_stock_report_*.md`

Also:

* `universe.txt` → updated daily shortlist

---

## ⏰ Automation

### Option 1: Using Python Scheduler

```
python scheduler.py
```

Runs:

* Daily → 08:45 AM IST
* Weekly → Sunday 07:30 AM IST

⚠️ Requires system to stay ON

---

### Option 2: Windows Task Scheduler (Recommended)

#### Daily Task

* Time: 08:45 AM
* Command:

```
python bot.py
```

#### Weekly Task

* Time: Sunday 07:30 AM
* Command:

```
python refresh_master_universe.py
```

---

## 🧠 Features

* Technical Indicators:

  * RSI
  * MACD
  * SMA (20/50)
  * Volume Breakouts
  * ATR (Volatility)

* Market Context:

  * Nifty / Bank Nifty trend
  * Trading day detection

* News Sentiment Analysis

* Trade Levels:

  * Entry
  * Target
  * Stop-loss

* AI-powered Report Generation (with fallback support)

---

## ⚠️ Important Notes

* `universe.txt` is auto-generated → do NOT edit manually

* Minimum 60 days data required per stock

* Internet required for:

  * Market data
  * News API
  * OpenAI API

* If OpenAI fails → fallback report is generated

---

## 📌 Disclaimer

This project is for **educational purposes only**.
It does **not provide financial advice**.
Always perform your own research before investing.

---

## 🔮 Future Enhancements

* Sector-based ranking
* Backtesting engine
* Telegram alerts
* Portfolio tracking
* Intraday strategy support

---

## ✅ Summary

| Component       | Frequency | Purpose          |
| --------------- | --------- | ---------------- |
| Master Universe | Weekly    | Full NSE list    |
| Daily Universe  | Daily     | Top stocks       |
| Analysis        | Daily     | Trading insights |
| Reports         | Daily     | Output           |

---

Built for **systematic, data-driven stock selection** 📈

---

If you want next level polish, I can:

* Add **GitHub badges**
* Add **sample report screenshot**
* Add **“How it works internally” diagram**
* Or convert this into a **portfolio-grade project README** for job interviews

<img src=".github/banner.svg" width="100%" alt="GPT Trading Agent: A team of LLM agents that debates a gold trade before one supervisor decides.">

# GPT Trading Agent

A multi-agent prototype for gold on MetaTrader 5. Each agent looks at one part of the picture and gives a recommendation with a confidence level. The orchestrator weighs the votes, and the supervisor makes the call.

## The agents

| Agent | Looks at | Vote |
| :-- | :-- | --: |
| News strategy | Market news from Telegram | 40% |
| Risk supervisor | Exposure, daily loss, open trades | 30% |
| Technical analyst | Price and indicators | 25% |
| Market regime | Trending or ranging market | 3% |
| Scalping specialist | Short-term entries | 2% |

```mermaid
flowchart LR
  N[News] --> O[Orchestrator]
  R[Risk] --> O
  T[Technical] --> O
  G[Regime] --> O
  S[Scalping] --> O
  O --> V[Supervisor] --> L{{Risk limits}} --> M[MetaTrader 5]
```

## Default limits

2 open positions, 8 trades a day, $500 daily loss, 2% risk per trade and a minimum reward-to-risk of 2.5. All are set through environment variables.

## Quick start

Needs Windows with a MetaTrader 5 terminal, an OpenAI key and Telegram API credentials.

```bash
pip install -r requirements.txt
copy .env.example .env
python src/telegram_news/scripts/authenticate_telegram.py
python src/main_multi_agent.py
```

> [!WARNING]
> This program can place orders on the connected account. Use a demo account only.

## Project layout

| Path | What it does |
| :-- | :-- |
| `src/llm_agents.py`, `src/llm_orchestrator.py` | LLM agents and the voting flow |
| `src/agents/` | Specialist agents used by the main program |
| `src/enhanced_tools.py` | Market and order tools the agents can call |
| `src/risk_manager.py` | Position and loss limits |
| `src/telegram_news/` | Telegram news reader |

## Status

Prototype. It has no published backtest, and the vote weights are hand-picked.

## Disclaimer

Research and educational code, not financial advice. Trading can lose money. Use a demo account.

---

Built by [Filopater Hany](https://github.com/FiloHany) · [LinkedIn](https://linkedin.com/in/filo-hany)

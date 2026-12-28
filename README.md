# GPT trading agent

A multi-agent trading prototype for gold on MetaTrader 5. LLM agents read technical, news and risk context, and an orchestrator combines their recommendations.

- `src/llm_agents.py`, `src/llm_orchestrator.py`: agents and decision flow
- `src/enhanced_tools.py`: MT5 and analysis tools the agents call
- `src/risk_manager.py`: position and loss limits
- `src/telegram_news/`: Telegram news input

Copy `.env.example` to `.env` and install `requirements.txt` first. Status: prototype. Use a demo account only.

"""
Core Telegram News Bot Implementation
"""

from .telegram_news_bot import TelegramNewsBot
from .interfaces import (
    INewsAnalyzer,
    IMessageHandler,
    ISessionManager,
    IConfigProvider,
    NewsMessage,
    AnalysisResult,
    TradingDecision,
    ImpactLevel
)

__all__ = [
    'TelegramNewsBot',
    'INewsAnalyzer',
    'IMessageHandler',
    'ISessionManager',
    'IConfigProvider',
    'NewsMessage',
    'AnalysisResult',
    'TradingDecision',
    'ImpactLevel'
]
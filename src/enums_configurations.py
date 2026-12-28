"""
Enhanced Trading Configuration with Multi-Agent Support
Refactored for v5.0 Multi-Agent System
"""
import os
import sys
import MetaTrader5 as mt5
from typing import Dict, List
from dataclasses import dataclass, field
from enum import Enum

# Conditional import for news integration]
try:
    from telegram_news.core.telegram_news_bot import TelegramNewsBot
    NEWS_AVAILABLE = True
except ImportError:
    NEWS_AVAILABLE = False
    print("⚠️  Warning: news_telegram module not found. News integration disabled.")


class OrderType(Enum):
    """Order type enumeration"""
    BUY = "BUY"
    SELL = "SELL"


class TradeStatus(Enum):
    """Trade status enumeration"""
    PENDING = "pending"
    EXECUTED = "executed"
    CLOSED = "closed"
    FAILED = "failed"


class MarketBias(Enum):
    """Market bias enumeration"""
    BULLISH = "BULLISH"
    BEARISH = "BEARISH"
    NEUTRAL = "NEUTRAL"


class MarketRegime(Enum):
    """Market regime classification"""
    TRENDING = "TRENDING"
    RANGING = "RANGING"
    CHOPPY = "CHOPPY"
    BREAKOUT = "BREAKOUT"
    UNKNOWN = "UNKNOWN"


class TradingSession(Enum):
    """Trading session enumeration"""
    ASIAN = "ASIAN"
    LONDON = "LONDON"
    NEW_YORK = "NEW_YORK"
    OVERLAP = "OVERLAP"
    UNKNOWN = "UNKNOWN"


@dataclass
class TradingConfig:
    """
    Enhanced Trading Configuration for Multi-Agent System v5.0
    
    Comprehensive configuration with validation and intelligent defaults
    Supports all features: multi-agent, news, scalping, risk management
    """

    # ========================================================================
    # MT5 CONNECTION (REQUIRED)
    # ========================================================================
    account: int
    password: str
    server: str
    
    # ========================================================================
    # TRADING PARAMETERS
    # ========================================================================
    symbol: str = 'XAUUSD'
    symbols: List[str] = field(default_factory=list)
    timeframe: int = mt5.TIMEFRAME_M15  # Primary timeframe for entries
    magic_number: int = 123456
    telegram_magic_number: int = 987654  # For Telegram-origin trades
       
    # ========================================================================
    # RISK MANAGEMENT (CORE)
    # ========================================================================
    risk_percent: float = 2.0  # Risk per trade (% of balance)
    max_daily_loss: float = 500.0  # Circuit breaker threshold
    max_daily_trades: int = 10  # Quality over quantity
    max_position_size: float = 1.0  # Maximum lot size
    min_risk_reward: float = 2.5  # Minimum R:R ratio
    rr_tolerance: float = 0.01  # R:R calculation tolerance
    max_open_positions: int = 2  # Base position limit
    max_consecutive_losses: int = 3  # Trigger cooldown after N losses
    drawdown_cooldown_minutes: int = 45  # Cooldown duration
    min_risk_scale: float = 0.3  # Minimum risk scaling (30%)
    loss_scaling_step: float = 0.2  # Risk reduction per loss (20%)
    
    # Circuit Breaker
    circuit_breaker_drawdown: float = 0.30  # 30% drawdown triggers emergency stop
    circuit_breaker_cooldown_hours: int = 4  # Manual review required

    # ========================================================================
    # MULTI-AGENT SYSTEM CONFIGURATION
    # ========================================================================
    
    # Orchestrator Settings
    consensus_threshold: float = 0.65  # 65% agreement required to execute
    analysis_interval: float = 60.0  # Decision cycle frequency (seconds)
    position_monitor_interval: float = 1.0  # Position management frequency
    
    # Agent Weights (must sum to ~1.0 for voting agents)
    risk_supervisor_weight: float = 0.40  # 40% - Highest authority
    technical_analyst_weight: float = 0.30  # 30% - Core analysis
    news_strategy_weight: float = 0.20  # 20% - Event-driven
    market_regime_weight: float = 0.05  # 5% - Context provider
    scalping_specialist_weight: float = 0.05  # 5% - Opportunistic
    
    # Agent-Specific Settings
    min_confluence_score: int = 70  # Technical Analyst minimum
    news_impact_threshold: float = 0.7  # News Strategy minimum

    # ========================================================================
    # MULTI-TIMEFRAME ANALYSIS
    # ========================================================================
    analysis_timeframes: List[int] = field(default_factory=lambda: [
        mt5.TIMEFRAME_M15,  # Entry precision
        mt5.TIMEFRAME_H1,   # Confirmation
        mt5.TIMEFRAME_H4,   # Direction
        mt5.TIMEFRAME_D1    # Trend context
    ])
    min_timeframe_confluence: int = 3  # Minimum TFs that must align

    # ========================================================================
    # OPENAI CONFIGURATION
    # ========================================================================
    openai_api_key: str = ""
    model: str = 'gpt-4o-mini'
    temperature: float = 0.1
    max_tokens: int = 1000
    request_timeout: int = 60
    
    # ========================================================================
    # POSITION MANAGEMENT (DYNAMIC STOPS)
    # ========================================================================
    
    # Breakeven Settings
    breakeven_enabled: bool = True
    breakeven_trigger_pips: float = 10.0  # Move to BE at +N pips
    breakeven_buffer_pips: float = 2.0  # Keep SL N pips in profit
    
    # Trailing Stop Settings
    trailing_stop_enabled: bool = True
    trailing_stop_start_pips: float = 60.0  # Start trailing after N pips
    trailing_stop_step_pips: float = 50.0  # Move SL every N pips
    
    # Partial Close Settings
    partial_close_enabled: bool = True
    partial_close_levels: List[tuple] = field(default_factory=lambda: [
        (1.0, 0.33),  # Close 33% at 1R
        (2.0, 0.33),  # Close 33% at 2R
        (3.0, 0.34)   # Close 34% at 3R
    ])
    
    # Time-based Management
    enforce_max_trade_duration: bool = True
    max_trade_duration_minutes: int = 240  # 4 hours (short-term focus)

    # ========================================================================
    # NEWS INTEGRATION
    # ========================================================================
    use_news_integration: bool = True
    
    # News Trading Overrides (allows extra positions)
    news_extra_positions: int = 2  # +2 positions for high-impact news
    telegram_extra_positions: int = 2  # +2 positions for Telegram signals
    
    # News Trade Sizing
    news_trade_lot: float = 5.0  # Fixed lot for news-aligned trades
    news_counter_trade_lot: float = 7.0  # Larger lot for counter-trend
    news_sl_pips: float = 50.0  # SL distance for news trades
    news_tp_rr: float = 2.0  # Take profit R:R multiplier
    
    # News Strategy
    news_contradiction_close: bool = True  # Close conflicting positions
    use_sr_for_news: bool = True  # Use S/R for news SL/TP
    sr_buffer_pips_for_news: float = 10.0  # S/R buffer
    atr_multiplier_for_news: float = 1.5  # ATR-based SL sizing
    
    # Post-News Strategy
    enable_liquidity_withdrawal: bool = True
    liquidity_withdrawal_delay_seconds: int = 90  # Wait after news
    liquidity_withdrawal_pips: float = 25.0  # SL distance
    liquidity_withdrawal_tp_pips: float = 40.0  # TP distance
    liquidity_withdrawal_lot: float = 3.0  # Position size
    news_cooldown_seconds: int = 300  # 5min quiet period
    
    # Liquidity Analysis
    liquidity_structure_timeframe: int = mt5.TIMEFRAME_M5
    liquidity_atr_period: int = 14
    liquidity_atr_multiplier: float = 1.3
    liquidity_rr: float = 1.6
    liquidity_buffer_pips: float = 6.0

    # ========================================================================
    # SCALPING CONFIGURATION
    # ========================================================================
    enable_scalping: bool = True
    scalping_timeframe: int = mt5.TIMEFRAME_M1
    
    # Scalping Indicators
    scalping_fast_ema: int = 9
    scalping_slow_ema: int = 21
    scalping_rsi_period: int = 14
    scalping_atr_period: int = 14
    
    # Scalping Filters
    scalping_rsi_buy: float = 60.0  # RSI must be > N for buy
    scalping_rsi_sell: float = 40.0  # RSI must be < N for sell
    scalping_min_ema_gap_points: float = 0.15  # Minimum EMA separation
    scalping_dynamic_rsi_margin: float = 2.5  # RSI adjustment margin
    
    # Scalping Risk
    scalping_sl_pips: float = 15.0
    scalping_tp_pips: float = 30.0
    scalping_lot: float = 0.3
    scalping_symbol_lot_overrides: Dict[str, float] = field(default_factory=dict)
    
    # Volatility Filters
    scalping_low_vol_pips: float = 8.0  # Minimum volatility
    scalping_high_vol_pips: float = 25.0  # Maximum volatility

    # ========================================================================
    # DATABASE & LOGGING
    # ========================================================================
    db_path: str = "smc_trades.db"
    log_dir: str = "logs"
    log_level: str = "INFO"  # DEBUG, INFO, WARNING, ERROR, CRITICAL
    
    # Performance Tracking
    track_agent_performance: bool = True
    agent_performance_window: int = 100  # Last N decisions
    
    # ========================================================================
    # ADVANCED FEATURES
    # ========================================================================
    
    # Correlation Management
    max_correlation: float = 0.7  # Avoid highly correlated positions
    check_symbol_correlation: bool = True
    
    # Market Regime Adaptation
    adapt_to_regime: bool = True
    regime_lookback_bars: int = 50  # Bars for regime classification
    
    # ATR-Based Adjustments
    use_atr_position_sizing: bool = True
    atr_period: int = 14
    atr_multiplier_sl: float = 2.0  # SL = Entry ± (ATR × multiplier)
    atr_multiplier_tp: float = 4.0  # TP = Entry ± (ATR × multiplier)
    
    # Session-Based Trading
    enable_session_filters: bool = False
    allowed_sessions: List[TradingSession] = field(default_factory=lambda: [
        TradingSession.LONDON,
        TradingSession.NEW_YORK,
        TradingSession.OVERLAP
    ])

    # ========================================================================
    # EXPERIMENTAL FEATURES (USE WITH CAUTION)
    # ========================================================================
    
    # Martingale Recovery (NOT RECOMMENDED - Disabled by default)
    enable_martingale: bool = False
    martingale_multiplier: float = 1.5
    martingale_max_cycles: int = 3
    
    # Grid Trading (NOT RECOMMENDED - Disabled by default)
    enable_grid_trading: bool = False
    grid_levels: int = 5
    grid_spacing_pips: float = 10.0
    
    # ========================================================================
    # VALIDATION & POST-INIT
    # ========================================================================

    def __post_init__(self):
        """Comprehensive validation and intelligent defaults"""
        
        # 1. OpenAI API Key
        if not self.openai_api_key:
            self.openai_api_key = os.getenv('OPENAI_API_KEY', "REDACTED")
        
        if not self.openai_api_key:
            raise ValueError(
                "OpenAI API key is required. Set OPENAI_API_KEY environment variable "
                "or provide in config."
            )
        
        # 2. Risk Parameters Validation
        if not (0 < self.risk_percent <= 10):
            raise ValueError(f"Risk percent must be between 0 and 10, got {self.risk_percent}")
        
        if self.max_daily_loss <= 0:
            raise ValueError(f"Max daily loss must be positive, got {self.max_daily_loss}")
        
        if self.max_open_positions < 1:
            raise ValueError(f"Max open positions must be at least 1, got {self.max_open_positions}")
        
        if self.min_risk_reward < 1.0:
            raise ValueError(f"Minimum R:R must be ≥1.0, got {self.min_risk_reward}")
        
        # 3. Agent Weights Validation
        total_weight = (
            self.risk_supervisor_weight +
            self.technical_analyst_weight +
            self.news_strategy_weight +
            self.market_regime_weight +
            self.scalping_specialist_weight
        )
        
        if not (0.95 <= total_weight <= 1.05):  # Allow 5% tolerance
            raise ValueError(
                f"Agent weights should sum to ~1.0, got {total_weight:.2f}\n"
                f"Risk: {self.risk_supervisor_weight}, "
                f"Technical: {self.technical_analyst_weight}, "
                f"News: {self.news_strategy_weight}, "
                f"Regime: {self.market_regime_weight}, "
                f"Scalping: {self.scalping_specialist_weight}"
            )
        
        # 4. Consensus Threshold Validation
        if not (0.5 <= self.consensus_threshold <= 1.0):
            raise ValueError(
                f"Consensus threshold must be between 0.5 and 1.0, got {self.consensus_threshold}"
            )
        
        # 5. Symbol List Normalization
        if not self.symbols:
            self.symbols = [self.symbol]
        else:
            normalized = []
            for sym in [self.symbol] + list(self.symbols):
                if sym and sym not in normalized:
                    normalized.append(sym.upper())
            self.symbols = normalized
            self.symbol = self.symbols[0]

        # 6. Timeframe Validation
        valid_timeframes = [
            mt5.TIMEFRAME_M1, mt5.TIMEFRAME_M5, mt5.TIMEFRAME_M15,
            mt5.TIMEFRAME_M30, mt5.TIMEFRAME_H1, mt5.TIMEFRAME_H4,
            mt5.TIMEFRAME_D1, mt5.TIMEFRAME_W1
        ]
        
        if self.timeframe not in valid_timeframes:
            raise ValueError(f"Invalid primary timeframe: {self.timeframe}")
        
        for tf in self.analysis_timeframes:
            if tf not in valid_timeframes:
                raise ValueError(f"Invalid analysis timeframe: {tf}")


        # 7. News Integration
        if self.use_news_integration and not NEWS_AVAILABLE:
            print("⚠️  Warning: News integration requested but module not available. Disabling.")
            self.use_news_integration = False
        
        # 8. Interval Validation
        if self.analysis_interval < 10.0:
            print(f"⚠️  Warning: Analysis interval {self.analysis_interval}s is very short. "
                  f"Increasing to 15s to prevent API overuse.")
            self.analysis_interval = 15.0
        
        if self.position_monitor_interval < 0.5:
            print(f"⚠️  Warning: Position monitor interval {self.position_monitor_interval}s "
                  f"is too short. Setting to 1.0s.")
            self.position_monitor_interval = 1.0
        
        # 9. Experimental Features Warning
        if self.enable_martingale:
            print("⚠️  WARNING: Martingale is EXTREMELY RISKY and NOT RECOMMENDED!")
            print("⚠️  Use at your own risk. Can lead to account wipeout.")
        
        if self.enable_grid_trading:
            print("⚠️  WARNING: Grid trading requires careful management.")
            print("⚠️  Ensure you understand the risks before enabling.")
        
        # 10. Success Message
        print("\n" + "="*80)
        print("✅ CONFIGURATION VALIDATED SUCCESSFULLY")
        print("="*80)
        print(f"Symbol: {self.symbol} ({len(self.symbols)} total)")
        print(f"Risk: {self.risk_percent}% per trade | Max Daily Loss: ${self.max_daily_loss}")
        print(f"Max Positions: {self.max_open_positions} (base) + "
              f"{self.news_extra_positions} (news) + {self.telegram_extra_positions} (telegram)")
        print(f"Analysis Interval: {self.analysis_interval}s | Position Monitor: {self.position_monitor_interval}s")
        print(f"Multi-Timeframe: {len(self.analysis_timeframes)} timeframes")
        print(f"Consensus Threshold: {self.consensus_threshold*100:.0f}%")
        print(f"News Integration: {'ENABLED' if self.use_news_integration else 'DISABLED'}")
        print(f"Scalping: {'ENABLED' if self.enable_scalping else 'DISABLED'}")
        print(f"Trailing Stops: {'ENABLED' if self.trailing_stop_enabled else 'DISABLED'}")
        print(f"Partial Closes: {'ENABLED' if self.partial_close_enabled else 'DISABLED'}")
        print("="*80 + "\n")

    # ========================================================================
    # HELPER METHODS
    # ========================================================================
    
    def get_agent_weights(self) -> Dict[str, float]:
        """Get all agent weights as dictionary"""
        return {
            "RiskSupervisor": self.risk_supervisor_weight,
            "TechnicalAnalyst": self.technical_analyst_weight,
            "NewsStrategy": self.news_strategy_weight,
            "MarketRegime": self.market_regime_weight,
            "ScalpingSpecialist": self.scalping_specialist_weight
        }
    
    def to_dict(self) -> Dict:
        """Convert config to dictionary"""
        return {
            "symbol": self.symbol,
            "symbols": self.symbols,
            "risk_percent": self.risk_percent,
            "max_daily_loss": self.max_daily_loss,
            "max_open_positions": self.max_open_positions,
            "consensus_threshold": self.consensus_threshold,
            "agent_weights": self.get_agent_weights(),
            "news_integration": self.use_news_integration,
            "scalping_enabled": self.enable_scalping,
            "liquidity_withdrawal" : self.enable_liquidity_withdrawal
        }

    def validate_runtime(self) -> tuple[bool, str]:
        """Runtime validation check"""
        try:
            # Check critical parameters
            if self.max_daily_loss <= 0:
                return False, "Max daily loss must be positive"
            
            if self.consensus_threshold < 0.5:
                return False, "Consensus threshold too low - dangerous"
            
            if self.risk_percent > 10:
                return False, "Risk percent exceeds safe limit (10%)"
            
            return True, "Runtime validation passed"
            
        except Exception as e:
            return False, f"Runtime validation error: {e}"


# ========================================================================
# PRESET CONFIGURATIONS
# ========================================================================

def create_conservative_config(**kwargs) -> TradingConfig:
    """Conservative configuration for capital preservation"""
    defaults = {
        "risk_percent": 1.0,
        "max_daily_loss": 200.0,
        "max_daily_trades": 5,
        "min_risk_reward": 3.0,
        "consensus_threshold": 0.70,
        "max_open_positions": 1,
        "enable_scalping": False,
        "news_extra_positions": 1,
        "partial_close_enabled": True
    }
    defaults.update(kwargs)
    return TradingConfig(**defaults)


def create_aggressive_config(**kwargs) -> TradingConfig:
    """Aggressive configuration for growth"""
    defaults = {
        "risk_percent": 3.0,
        "max_daily_loss": 800.0,
        "max_daily_trades": 15,
        "min_risk_reward": 2.0,
        "consensus_threshold": 0.60,
        "max_open_positions": 3,
        "enable_scalping": True,
        "news_extra_positions": 3,
        "trailing_stop_enabled": True
    }
    defaults.update(kwargs)
    return TradingConfig(**defaults)


def create_scalping_config(**kwargs) -> TradingConfig:
    """Scalping-focused configuration"""
    defaults = {
        "risk_percent": 1.5,
        "max_daily_loss": 400.0,
        "max_daily_trades": 20,
        "min_risk_reward": 2.0,
        "consensus_threshold": 0.60,
        "max_open_positions": 2,
        "enable_scalping": True,
        "scalping_specialist_weight": 0.20,  # Higher weight
        "technical_analyst_weight": 0.25,
        "analysis_interval": 30.0,  # Faster cycles
        "partial_close_enabled": False  # Quick in/out
    }
    defaults.update(kwargs)
    return TradingConfig(**defaults)


# ========================================================================
# MODULE EXPORTS
# ========================================================================

__all__ = [
    'TradingConfig',
    'OrderType',
    'TradeStatus',
    'MarketBias',
    'MarketRegime',
    'TradingSession',
    'create_conservative_config',
    'create_aggressive_config',
    'create_scalping_config',
    'NEWS_AVAILABLE'
]
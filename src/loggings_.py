"""
Enhanced Logging System for Multi-Agent Trading System v5.0
Provides comprehensive logging with colored output, structured formats, and performance tracking
"""

import logging
import sys
import json
from pathlib import Path
from datetime import datetime
from typing import Optional, Dict, Any
import traceback


class ColoredFormatter(logging.Formatter):
    """Enhanced colored log formatter with emojis and better readability"""
    
    # ANSI color codes
    COLORS = {
        'DEBUG': '\033[36m',      # Cyan
        'INFO': '\033[32m',       # Green
        'WARNING': '\033[33m',    # Yellow
        'ERROR': '\033[31m',      # Red
        'CRITICAL': '\033[35m',   # Magenta
        'RESET': '\033[0m'
    }
    
    # Emoji indicators
    EMOJIS = {
        'DEBUG': '🔍',
        'INFO': 'ℹ️ ',
        'WARNING': '⚠️ ',
        'ERROR': '❌',
        'CRITICAL': '🛑'
    }
    
    def format(self, record):
        """Format log record with colors and emojis"""
        # Add color to level name
        levelname = record.levelname
        color = self.COLORS.get(levelname, self.COLORS['RESET'])
        emoji = self.EMOJIS.get(levelname, '')
        
        record.levelname = f"{color}{emoji} {levelname}{self.COLORS['RESET']}"
        
        # Add component identifier if available
        if hasattr(record, 'component'):
            record.component_str = f"[{record.component}]"
        else:
            record.component_str = ""
        
        return super().format(record)


class StructuredFormatter(logging.Formatter):
    """JSON-structured formatter for machine parsing"""
    
    def format(self, record):
        """Format log record as JSON"""
        log_data = {
            'timestamp': datetime.fromtimestamp(record.created).isoformat(),
            'level': record.levelname,
            'logger': record.name,
            'function': record.funcName,
            'line': record.lineno,
            'message': record.getMessage()
        }
        
        # Add exception info if present
        if record.exc_info:
            log_data['exception'] = {
                'type': record.exc_info[0].__name__,
                'message': str(record.exc_info[1]),
                'traceback': traceback.format_exception(*record.exc_info)
            }
        
        # Add extra fields
        if hasattr(record, 'extra_data'):
            log_data.update(record.extra_data)
        
        return json.dumps(log_data, default=str)


class PerformanceFilter(logging.Filter):
    """Filter to add performance metrics to log records"""
    
    def __init__(self):
        super().__init__()
        self.last_log_time = datetime.now()
    
    def filter(self, record):
        """Add time since last log"""
        now = datetime.now()
        record.time_since_last = (now - self.last_log_time).total_seconds()
        self.last_log_time = now
        return True


class AgentLoggerAdapter(logging.LoggerAdapter):
    """
    Logger adapter for agent-specific logging
    Automatically adds agent name to all log messages
    """
    
    def __init__(self, logger, agent_name: str):
        super().__init__(logger, {'agent_name': agent_name})
        self.agent_name = agent_name
    
    def process(self, msg, kwargs):
        """Add agent name prefix to messages"""
        return f"[{self.agent_name}] {msg}", kwargs


def setup_logging(
    log_dir: str = "logs",
    log_level: str = "INFO",
    enable_structured: bool = False,
    enable_performance: bool = False
) -> logging.Logger:
    """
    Setup comprehensive logging system
    
    Args:
        log_dir: Directory for log files
        log_level: Minimum log level (DEBUG, INFO, WARNING, ERROR, CRITICAL)
        enable_structured: Enable JSON structured logging
        enable_performance: Add performance metrics to logs
    
    Returns:
        Configured logger instance
    """
    
    # Create log directory
    log_path = Path(log_dir)
    log_path.mkdir(exist_ok=True)
    
    # Get or create logger
    logger = logging.getLogger("MultiAgentTradingSystem")
    logger.setLevel(getattr(logging, log_level.upper(), logging.INFO))
    logger.handlers.clear()  # Clear any existing handlers
    
    # Timestamp for log files
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    
    # ========================================================================
    # FILE HANDLER - Main Log (All levels)
    # ========================================================================
    main_log_file = log_path / f"trading_system_{timestamp}.log"
    file_handler = logging.FileHandler(main_log_file, encoding='utf-8')
    file_handler.setLevel(logging.DEBUG)  # Capture everything
    
    file_formatter = logging.Formatter(
        fmt='%(asctime)s | %(name)s | %(levelname)-8s | %(funcName)s:%(lineno)d | %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    file_handler.setFormatter(file_formatter)
    logger.addHandler(file_handler)
    
    # ========================================================================
    # CONSOLE HANDLER - Colored Output
    # ========================================================================
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(getattr(logging, log_level.upper(), logging.INFO))
    
    console_formatter = ColoredFormatter(
        fmt='%(asctime)s | %(levelname)s %(component_str)s | %(message)s',
        datefmt='%H:%M:%S'
    )
    console_handler.setFormatter(console_formatter)
    logger.addHandler(console_handler)
    
    # ========================================================================
    # ERROR FILE HANDLER - Error Log Only
    # ========================================================================
    error_log_file = log_path / "errors.log"
    error_handler = logging.FileHandler(error_log_file, encoding='utf-8')
    error_handler.setLevel(logging.ERROR)
    
    error_formatter = logging.Formatter(
        fmt='%(asctime)s | %(name)s | %(levelname)s | %(funcName)s:%(lineno)d | %(message)s\n'
            '%(pathname)s\n'
            '%(exc_info)s\n' + '-'*80,
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    error_handler.setFormatter(error_formatter)
    logger.addHandler(error_handler)
    
    # ========================================================================
    # AGENT ACTIVITY LOG - Agent-specific actions
    # ========================================================================
    agent_log_file = log_path / f"agent_activity_{timestamp}.log"
    agent_handler = logging.FileHandler(agent_log_file, encoding='utf-8')
    agent_handler.setLevel(logging.INFO)
    
    # Filter for agent messages only
    agent_handler.addFilter(lambda record: 'Agent' in record.name or hasattr(record, 'agent_name'))
    
    agent_formatter = logging.Formatter(
        fmt='%(asctime)s | %(message)s',
        datefmt='%H:%M:%S'
    )
    agent_handler.setFormatter(agent_formatter)
    logger.addHandler(agent_handler)
    
    # ========================================================================
    # TRADE LOG - Execution and position management
    # ========================================================================
    trade_log_file = log_path / f"trades_{timestamp}.log"
    trade_handler = logging.FileHandler(trade_log_file, encoding='utf-8')
    trade_handler.setLevel(logging.INFO)
    
    # Filter for trade-related messages
    def trade_filter(record):
        msg = record.getMessage().lower()
        return any(keyword in msg for keyword in [
            'trade', 'position', 'order', 'executed', 'closed',
            'profit', 'loss', 'sl', 'tp', 'breakeven', 'trailing'
        ])
    
    trade_handler.addFilter(trade_filter)
    
    trade_formatter = logging.Formatter(
        fmt='%(asctime)s | %(levelname)s | %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    trade_handler.setFormatter(trade_formatter)
    logger.addHandler(trade_handler)
    
    # ========================================================================
    # STRUCTURED LOG (Optional) - JSON format for analysis
    # ========================================================================
    if enable_structured:
        structured_log_file = log_path / f"structured_{timestamp}.jsonl"
        structured_handler = logging.FileHandler(structured_log_file, encoding='utf-8')
        structured_handler.setLevel(logging.INFO)
        structured_handler.setFormatter(StructuredFormatter())
        logger.addHandler(structured_handler)
    
    # ========================================================================
    # PERFORMANCE FILTER (Optional)
    # ========================================================================
    if enable_performance:
        perf_filter = PerformanceFilter()
        for handler in logger.handlers:
            handler.addFilter(perf_filter)
    
    # ========================================================================
    # STARTUP MESSAGE
    # ========================================================================
    logger.info("="*80)
    logger.info("📝 LOGGING SYSTEM INITIALIZED")
    logger.info("="*80)
    logger.info(f"Log Directory: {log_path.absolute()}")
    logger.info(f"Log Level: {log_level}")
    logger.info(f"Main Log: {main_log_file.name}")
    logger.info(f"Error Log: {error_log_file.name}")
    logger.info(f"Agent Log: {agent_log_file.name}")
    logger.info(f"Trade Log: {trade_log_file.name}")
    if enable_structured:
        logger.info(f"Structured Log: {structured_log_file.name}")
    logger.info("="*80)
    
    return logger


def create_agent_logger(base_logger: logging.Logger, agent_name: str) -> AgentLoggerAdapter:
    """
    Create agent-specific logger
    
    Args:
        base_logger: Base logger instance
        agent_name: Name of the agent
    
    Returns:
        Agent-specific logger adapter
    """
    return AgentLoggerAdapter(base_logger, agent_name)


class LogContext:
    """
    Context manager for structured logging with extra data
    
    Usage:
        with LogContext(logger, component='RiskManager', trade_id=12345):
            logger.info("Processing trade")
            # Log will include component and trade_id
    """
    
    def __init__(self, logger: logging.Logger, **extra_data):
        self.logger = logger
        self.extra_data = extra_data
        self.old_factory = None
    
    def __enter__(self):
        # Save old factory
        self.old_factory = logging.getLogRecordFactory()
        
        # Create new factory that adds extra data
        def record_factory(*args, **kwargs):
            record = self.old_factory(*args, **kwargs)
            record.extra_data = self.extra_data
            return record
        
        logging.setLogRecordFactory(record_factory)
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        # Restore old factory
        if self.old_factory:
            logging.setLogRecordFactory(self.old_factory)


def log_trade_execution(
    logger: logging.Logger,
    action: str,
    symbol: str,
    order_type: str,
    volume: float,
    entry: float,
    sl: float,
    tp: float,
    ticket: Optional[int] = None,
    reason: str = "",
    extra: Optional[Dict[str, Any]] = None
):
    """
    Structured trade execution logging
    
    Args:
        logger: Logger instance
        action: Action taken (OPEN, CLOSE, MODIFY)
        symbol: Trading symbol
        order_type: BUY or SELL
        volume: Lot size
        entry: Entry price
        sl: Stop loss
        tp: Take profit
        ticket: Trade ticket number
        reason: Reason for trade
        extra: Additional metadata
    """
    
    trade_data = {
        'action': action,
        'symbol': symbol,
        'type': order_type,
        'volume': volume,
        'entry': entry,
        'sl': sl,
        'tp': tp,
        'ticket': ticket,
        'reason': reason,
        'timestamp': datetime.now().isoformat()
    }
    
    if extra:
        trade_data.update(extra)
    
    # Calculate R:R
    risk = abs(entry - sl)
    reward = abs(tp - entry)
    rr = reward / risk if risk > 0 else 0
    trade_data['risk_reward'] = round(rr, 2)
    
    # Format message
    msg = (
        f"🔔 TRADE {action}: {order_type} {symbol} "
        f"| Vol: {volume} | Entry: {entry} | SL: {sl} | TP: {tp} "
        f"| R:R: 1:{rr:.2f}"
    )
    
    if ticket:
        msg += f" | Ticket: {ticket}"
    
    if reason:
        msg += f" | Reason: {reason}"
    
    logger.info(msg, extra={'trade_data': trade_data})


def log_agent_decision(
    logger: logging.Logger,
    agent_name: str,
    decision: str,
    confidence: float,
    reasoning: str,
    metadata: Optional[Dict] = None
):
    """
    Structured agent decision logging
    
    Args:
        logger: Logger instance
        agent_name: Name of the agent
        decision: Decision made (BUY, SELL, HOLD, VETO)
        confidence: Confidence level (0-1)
        reasoning: Reasoning for decision
        metadata: Additional decision metadata
    """
    
    decision_data = {
        'agent': agent_name,
        'decision': decision,
        'confidence': confidence,
        'reasoning': reasoning,
        'timestamp': datetime.now().isoformat()
    }
    
    if metadata:
        decision_data['metadata'] = metadata
    
    # Choose emoji based on decision
    emoji_map = {
        'BUY': '🟢',
        'SELL': '🔴',
        'HOLD': '⚪',
        'VETO': '🛑'
    }
    emoji = emoji_map.get(decision, '❓')
    
    msg = (
        f"{emoji} AGENT DECISION: [{agent_name}] {decision} "
        f"(confidence: {confidence:.2%}) - {reasoning[:100]}"
    )
    
    logger.info(msg, extra={'decision_data': decision_data})


def log_performance_metrics(
    logger: logging.Logger,
    metrics: Dict[str, Any],
    component: str = "System"
):
    """
    Log performance metrics
    
    Args:
        logger: Logger instance
        metrics: Dictionary of metrics
        component: Component name
    """
    
    logger.info(f"📊 PERFORMANCE METRICS [{component}]:")
    for key, value in metrics.items():
        if isinstance(value, float):
            logger.info(f"  {key}: {value:.4f}")
        else:
            logger.info(f"  {key}: {value}")


# ========================================================================
# EXCEPTION LOGGING DECORATOR
# ========================================================================

def log_exceptions(logger: logging.Logger):
    """
    Decorator to automatically log exceptions
    
    Usage:
        @log_exceptions(logger)
        def my_function():
            # Function code
    """
    def decorator(func):
        def wrapper(*args, **kwargs):
            try:
                return func(*args, **kwargs)
            except Exception as e:
                logger.error(
                    f"Exception in {func.__name__}: {e}",
                    exc_info=True,
                    extra={
                        'function': func.__name__,
                        'args': str(args)[:200],  # Truncate long args
                        'kwargs': str(kwargs)[:200]
                    }
                )
                raise
        return wrapper
    return decorator


# ========================================================================
# MODULE EXPORTS
# ========================================================================

__all__ = [
    'setup_logging',
    'create_agent_logger',
    'log_trade_execution',
    'log_agent_decision',
    'log_performance_metrics',
    'log_exceptions',
    'LogContext',
    'ColoredFormatter',
    'StructuredFormatter',
    'AgentLoggerAdapter'
]

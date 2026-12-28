"""
Enhanced MT5 Tools Library
===========================

Complete tool library for multi-agent trading system.
Each tool is properly documented and categorized.

Tool Categories:
- Connection & Account Management
- Market Data & Analysis
- Technical Analysis
- Market Structure (SMC)
- Risk Management
- Trade Execution
- Position Management
- News Integration
- Multi-timeframe Analysis
"""

import json
import logging
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Any, Tuple
import MetaTrader5 as mt5
import pandas as pd
import numpy as np

from enums_configurations import TradingConfig, TradeStatus, MarketBias
from risk_manager import RiskManager
from trading_db import TradingDatabase


class TradingToolsLibrary:
    """
    Complete trading tools library for multi-agent system.
    
    Tools are organized by category and can be selectively
    assigned to agents based on their roles.
    """
    
    def __init__(
        self,
        config: TradingConfig,
        risk_manager: RiskManager,
        db: TradingDatabase
    ):
        self.config = config
        self.risk_manager = risk_manager
        self.db = db
        self.logger = logging.getLogger(f"{__name__}.TradingTools")
        
        self.symbol = config.symbol
        self.timeframe = config.timeframe
        self.connected = False
        
        # Position tracking
        self.managed_positions: Dict[int, float] = {}
        
        # News integration callbacks (set by agent)
        self.get_recent_news_impact = None
        self.mark_news_processed = None
        
        self.logger.info("✅ Trading Tools Library initialized")

    # ========================================================================
    # CONNECTION & ACCOUNT MANAGEMENT
    # ========================================================================
    
    def connect_mt5(self, _input: str = "") -> str:
        """
        Connect to MetaTrader 5 platform
        
        Category: Connection
        Required by: All agents
        
        Returns:
            JSON string with connection status
        """
        try:
            if self.connected:
                return json.dumps({
                    "status": "already_connected",
                    "message": "Already connected to MT5"
                })
            
            if not mt5.initialize(
                login=self.config.account,
                password=self.config.password,
                server=self.config.server
            ):
                error = mt5.last_error()
                self.logger.error(f"MT5 initialization failed: {error}")
                return json.dumps({
                    "status": "error",
                    "message": f"Failed to connect: {error}"
                })
            
            self.connected = True
            account_info = mt5.account_info()
            
            self.logger.info(f"✅ Connected to MT5: {account_info.login}")
            
            return json.dumps({
                "status": "success",
                "message": "Connected to MT5",
                "account": account_info.login,
                "server": account_info.server,
                "balance": account_info.balance,
                "equity": account_info.equity
            })
            
        except Exception as e:
            self.logger.error(f"Connection error: {e}")
            return json.dumps({
                "status": "error",
                "message": str(e)
            })
        
    
    def get_account_info(self, _input: str = "") -> str:
        """
        Get current account information
        
        Category: Account Management
        Required by: RiskSupervisor, all agents
        
        Returns:
            JSON with balance, equity, margin, positions, etc.
        """
        try:
            if not self.connected:
                return json.dumps({
                    "status": "error",
                    "message": "Not connected to MT5"
                })
            
            account = mt5.account_info()
            positions = mt5.positions_get()
            
            # Get risk manager status
            rm = self.risk_manager
            
            return json.dumps({
                "status": "success",
                "balance": account.balance,
                "equity": account.equity,
                "margin": account.margin,
                "free_margin": account.margin_free,
                "margin_level": account.margin_level,
                "profit": account.profit,
                "open_positions": len(positions) if positions else 0,
                "max_positions": rm.max_open_positions,
                "daily_profit": rm.daily_profit,
                "daily_trades": rm.daily_trades,
                "max_daily_trades": rm.max_daily_trades,
                "max_daily_loss": rm.max_daily_loss,
                "can_trade": rm.can_trade(),
                "trading_allowed": account.trade_allowed
            })
            
        except Exception as e:
            self.logger.error(f"Error getting account info: {e}")
            return json.dumps({
                "status": "error",
                "message": str(e)
            })
    
    def get_market_data(self, _input: str = "") -> str:
        """
        Get current market data for active symbol
        
        Category: Market Data
        Required by: All trading agents
        
        Returns:
            JSON with current price, spread, time, etc.
        """
        try:
            if not self.connected:
                return json.dumps({
                    "status": "error",
                    "message": "Not connected to MT5"
                })
            
            symbol = self._resolve_symbol_from_input(_input) or self.symbol
            
            tick = mt5.symbol_info_tick(symbol)
            symbol_info = mt5.symbol_info(symbol)
            
            if not tick or not symbol_info:
                return json.dumps({
                    "status": "error",
                    "message": f"Failed to get data for {symbol}"
                })
            
            spread_pips = (tick.ask - tick.bid) / (symbol_info.point * 10)
            
            return json.dumps({
                "status": "success",
                "symbol": symbol,
                "time": datetime.now().isoformat(),
                "bid": tick.bid,
                "ask": tick.ask,
                "last": tick.last,
                "spread": spread_pips,
                "volume": tick.volume,
                "trading_allowed": symbol_info.trade_mode == mt5.SYMBOL_TRADE_MODE_FULL
            })
            
        except Exception as e:
            self.logger.error(f"Error getting market data: {e}")
            return json.dumps({
                "status": "error",
                "message": str(e)
            })
        
    def get_historical_data(
        self,
        symbol: Optional[str] = None,
        timeframe: Optional[int] = None,
        bars: int = 100
    ) -> Optional[pd.DataFrame]:
        """
        Get historical price data
        
        Category: Market Data
        Required by: TechnicalAnalyst, MarketRegime
        
        Returns:
            DataFrame with OHLCV data
        """
        try:
            if not self.connected:
                return None
            
            symbol = symbol or self.symbol
            timeframe = timeframe or self.timeframe
            
            rates = mt5.copy_rates_from_pos(symbol, timeframe, 0, bars)
            
            if rates is None or len(rates) == 0:
                return None
            
            df = pd.DataFrame(rates)
            df['time'] = pd.to_datetime(df['time'], unit='s')
            
            return df
        except Exception as e:
            self.logger.error(f"Error getting historical data: {e}")
            return None
        
    # ========================================================================
    # TECHNICAL INDICATORS
    # ========================================================================
    
    def calculate_rsi(self, df: pd.DataFrame, period: int = 14) -> pd.Series:
        """
        Calculate RSI indicator
        
        Category: Technical Analysis
        Required by: TechnicalAnalyst
        """
        try:
            delta = df['close'].diff()
            gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
            loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
            
            rs = gain / loss
            rsi = 100 - (100 / (1 + rs))
            
            return rsi

        except Exception as e:
            self.logger.error(f"RSI calculation error: {e}")
            return pd.Series()
        
    def calculate_macd(
        self,
        df: pd.DataFrame,
        fast: int = 12,
        slow: int = 26,
        signal: int = 9
    ) -> Dict[str, pd.Series]:
        """
        Calculate MACD indicator
        
        Category: Technical Analysis
        Required by: TechnicalAnalyst
        """
        try:
            exp1 = df['close'].ewm(span=fast, adjust=False).mean()
            exp2 = df['close'].ewm(span=slow, adjust=False).mean()
            
            macd = exp1 - exp2
            signal_line = macd.ewm(span=signal, adjust=False).mean()
            histogram = macd - signal_line
            
            return {
                'macd': macd,
                'signal': signal_line,
                'histogram': histogram
            }
            
        except Exception as e:
            self.logger.error(f"MACD calculation error: {e}")
            return {}
    
    def calculate_ema(
        self,
        df: pd.DataFrame,
        period: int,
        column: str = 'close'
    ) -> pd.Series:
        """
        Calculate EMA
        
        Category: Technical Analysis
        Required by: TechnicalAnalyst, ScalpingSpecialist
        """
        try:
            return df[column].ewm(span=period, adjust=False).mean()
        except Exception as e:
            self.logger.error(f"EMA calculation error: {e}")
            return pd.Series()
    
    def calculate_atr(self, df: pd.DataFrame, period: int = 14) -> float:
        """
        Calculate Average True Range
        
        Category: Technical Analysis
        Required by: RiskSupervisor, TechnicalAnalyst
        """
        try:
            high = df['high']
            low = df['low']
            close = df['close']
            prev_close = close.shift(1)
            
            tr1 = (high - low).abs()
            tr2 = (high - prev_close).abs()
            tr3 = (low - prev_close).abs()
            
            tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
            atr = tr.rolling(window=period).mean().iloc[-1]
            
            return float(atr) if not pd.isna(atr) else 0.0
            
        except Exception as e:
            self.logger.error(f"ATR calculation error: {e}")
            return 0.0
    
    def calculate_bollinger_bands(
        self,
        df: pd.DataFrame,
        period: int = 20,
        std_dev: float = 2.0
    ) -> Dict[str, pd.Series]:
        """
        Calculate Bollinger Bands
        
        Category: Technical Analysis
        Required by: TechnicalAnalyst
        """
        try:
            sma = df['close'].rolling(window=period).mean()
            std = df['close'].rolling(window=period).std()
            
            upper = sma + (std * std_dev)
            lower = sma - (std * std_dev)
            
            return {
                'upper': upper,
                'middle': sma,
                'lower': lower
            }
            
        except Exception as e:
            self.logger.error(f"Bollinger Bands error: {e}")
            return {}
    
    # ========================================================================
    # MARKET STRUCTURE ANALYSIS (SMC)
    # ========================================================================
    
    def analyze_market_structure(self, _input: str = "") -> str:
        """
        Analyze market structure using Smart Money Concepts
        
        Category: Market Structure
        Required by: TechnicalAnalyst
        
        Returns:
            JSON with trend, bias, support/resistance, order blocks, etc.
        """
        try:
            if not self.connected:
                return json.dumps({
                    "status": "error",
                    "message": "Not connected"
                })
            
            symbol = self._resolve_symbol_from_input(_input) or self.symbol
            
            # Get data
            df = self.get_historical_data(symbol, bars=200)
            if df is None or len(df) < 50:
                return json.dumps({
                    "status": "error",
                    "message": "Insufficient data"
                })
            
            # Detect structure
            structure = self._detect_market_structure(df)
            order_blocks = self._detect_order_blocks(df, structure)
            fvgs = self._detect_fair_value_gaps(df)
            liquidity = self._detect_liquidity_zones(df)
            
            # Technical indicators
            rsi = self.calculate_rsi(df)
            macd_data = self.calculate_macd(df)
            atr = self.calculate_atr(df)
            
            # Support/Resistance
            recent_lows = df['low'].tail(50)
            recent_highs = df['high'].tail(50)
            support = float(recent_lows.min())
            resistance = float(recent_highs.max())
            
            current_price = float(df['close'].iloc[-1])
            
            return json.dumps({
                "status": "success",
                "symbol": symbol,
                "current_price": current_price,
                "trend": structure.get('trend', 'NEUTRAL'),
                "bias": structure.get('bias', 'NEUTRAL'),
                "support": support,
                "resistance": resistance,
                "rsi": float(rsi.iloc[-1]) if len(rsi) > 0 else 50.0,
                "macd": {
                    "macd": float(macd_data['macd'].iloc[-1]) if 'macd' in macd_data else 0.0,
                    "signal": float(macd_data['signal'].iloc[-1]) if 'signal' in macd_data else 0.0,
                    "histogram": float(macd_data['histogram'].iloc[-1]) if 'histogram' in macd_data else 0.0
                },
                "atr": atr,
                "order_blocks": order_blocks,
                "fair_value_gaps": fvgs,
                "liquidity_zones": liquidity,
                "structure_breaks": structure.get('breaks', [])
            })
            
        except Exception as e:
            self.logger.error(f"Market structure analysis error: {e}")
            return json.dumps({
                "status": "error",
                "message": str(e)
            })
    
    def _detect_market_structure(self, df: pd.DataFrame) -> dict:
        """Detect market structure: trend, higher highs/lows, etc."""
        try:
            # Simple trend detection using price action
            close = df['close']
            
            # Short-term trend (20 periods)
            short_sma = close.rolling(20).mean()
            # Long-term trend (50 periods)
            long_sma = close.rolling(50).mean()
            
            current_price = close.iloc[-1]
            short_trend = short_sma.iloc[-1]
            long_trend = long_sma.iloc[-1]
            
            # Determine trend
            if current_price > short_trend > long_trend:
                trend = "UPTREND"
                bias = "BULLISH"
            elif current_price < short_trend < long_trend:
                trend = "DOWNTREND"
                bias = "BEARISH"
            else:
                trend = "RANGING"
                bias = "NEUTRAL"
            
            # Detect structure breaks (simplified)
            highs = df['high'].tail(20)
            lows = df['low'].tail(20)
            
            breaks = []
            if current_price > highs.max():
                breaks.append("BULLISH_BREAK")
            if current_price < lows.min():
                breaks.append("BEARISH_BREAK")
            
            return {
                "trend": trend,
                "bias": bias,
                "breaks": breaks,
                "short_ma": float(short_trend),
                "long_ma": float(long_trend)
            }
            
        except Exception as e:
            self.logger.error(f"Structure detection error: {e}")
            return {"trend": "NEUTRAL", "bias": "NEUTRAL", "breaks": []}
        
    
    def _detect_order_blocks(self, df: pd.DataFrame, structure: dict) -> dict:
        """Detect order blocks (institutional supply/demand zones)"""
        try:
            # Simplified order block detection
            # Look for strong moves followed by consolidation
            
            df_tail = df.tail(50).copy()
            df_tail['body'] = abs(df_tail['close'] - df_tail['open'])
            df_tail['wick_up'] = df_tail['high'] - df_tail[['open', 'close']].max(axis=1)
            df_tail['wick_down'] = df_tail[['open', 'close']].min(axis=1) - df_tail['low']
            
            # Find bullish order blocks (strong up move)
            bullish_obs = []
            for i in range(len(df_tail) - 5, len(df_tail)):
                if df_tail['close'].iloc[i] > df_tail['open'].iloc[i]:  # Bullish candle
                    if df_tail['body'].iloc[i] > df_tail['body'].mean() * 1.5:
                        bullish_obs.append({
                            "price": float(df_tail['low'].iloc[i]),
                            "strength": "STRONG" if df_tail['body'].iloc[i] > df_tail['body'].mean() * 2 else "MODERATE"
                        })
            
            # Find bearish order blocks (strong down move)
            bearish_obs = []
            for i in range(len(df_tail) - 5, len(df_tail)):
                if df_tail['close'].iloc[i] < df_tail['open'].iloc[i]:  # Bearish candle
                    if df_tail['body'].iloc[i] > df_tail['body'].mean() * 1.5:
                        bearish_obs.append({
                            "price": float(df_tail['high'].iloc[i]),
                            "strength": "STRONG" if df_tail['body'].iloc[i] > df_tail['body'].mean() * 2 else "MODERATE"
                        })
            
            return {
                "bullish": bullish_obs[-3:] if bullish_obs else [],
                "bearish": bearish_obs[-3:] if bearish_obs else []
            }
            
        except Exception as e:
            self.logger.error(f"Order block detection error: {e}")
            return {"bullish": [], "bearish": []}
    
    def _detect_fair_value_gaps(self, df: pd.DataFrame) -> dict:
        """Detect Fair Value Gaps (imbalances)"""
        try:
            gaps = []
            
            df_tail = df.tail(50)
            
            for i in range(2, len(df_tail)):
                prev = df_tail.iloc[i-2]
                current = df_tail.iloc[i]
                
                # Bullish FVG: current low > previous high
                if current['low'] > prev['high']:
                    gaps.append({
                        "type": "BULLISH",
                        "high": float(current['low']),
                        "low": float(prev['high']),
                        "size": float(current['low'] - prev['high'])
                    })
                
                # Bearish FVG: current high < previous low
                if current['high'] < prev['low']:
                    gaps.append({
                        "type": "BEARISH",
                        "high": float(prev['low']),
                        "low": float(current['high']),
                        "size": float(prev['low'] - current['high'])
                    })
            
            return {"gaps": gaps[-5:] if gaps else []}  # Return last 5 gaps
            
        except Exception as e:
            self.logger.error(f"FVG detection error: {e}")
            return {"gaps": []}
    
    def _detect_liquidity_zones(self, df: pd.DataFrame) -> dict:
        """Detect liquidity zones (stop loss clusters)"""
        try:
            df_tail = df.tail(50)
            
            # Find equal highs (liquidity above)
            highs = df_tail['high']
            equal_highs = []
            
            for i in range(len(df_tail) - 10, len(df_tail)):
                similar = highs[highs.between(
                    highs.iloc[i] * 0.999,
                    highs.iloc[i] * 1.001
                )]
                if len(similar) >= 2:
                    equal_highs.append(float(highs.iloc[i]))
            
            # Find equal lows (liquidity below)
            lows = df_tail['low']
            equal_lows = []
            
            for i in range(len(df_tail) - 10, len(df_tail)):
                similar = lows[lows.between(
                    lows.iloc[i] * 0.999,
                    lows.iloc[i] * 1.001
                )]
                if len(similar) >= 2:
                    equal_lows.append(float(lows.iloc[i]))
            
            return {
                "equal_highs": list(set(equal_highs))[-3:],  # Last 3 unique
                "equal_lows": list(set(equal_lows))[-3:]
            }
            
        except Exception as e:
            self.logger.error(f"Liquidity detection error: {e}")
            return {"equal_highs": [], "equal_lows": []}
        

    # ========================================================================
    # SCALPING ANALYSIS
    # ========================================================================
    
    def analyze_scalping_setup(self, _input: str = "") -> str:
        """
        Analyze short-term scalping opportunities
        
        Category: Scalping
        Required by: ScalpingSpecialist
        
        Returns:
            JSON with fast EMA, slow EMA, RSI, momentum signals
        """
        try:
            if not self.connected:
                return json.dumps({
                    "status": "error",
                    "message": "Not connected"
                })
            
            symbol = self._resolve_symbol_from_input(_input) or self.symbol
            
            # Get M5 data for scalping
            df = self.get_historical_data(symbol, mt5.TIMEFRAME_M5, bars=100)
            if df is None or len(df) < 50:
                return json.dumps({
                    "status": "error",
                    "message": "Insufficient data"
                })
            
            # Calculate scalping indicators
            fast_ema = self.calculate_ema(df, 9)
            slow_ema = self.calculate_ema(df, 21)
            rsi = self.calculate_rsi(df, 14)
            
            current_price = float(df['close'].iloc[-1])
            current_fast = float(fast_ema.iloc[-1])
            current_slow = float(slow_ema.iloc[-1])
            current_rsi = float(rsi.iloc[-1])
            
            # Determine momentum
            if current_fast > current_slow and current_rsi > 50:
                momentum = "BULLISH"
                signal = "BUY" if 50 < current_rsi < 70 else "NEUTRAL"
            elif current_fast < current_slow and current_rsi < 50:
                momentum = "BEARISH"
                signal = "SELL" if 30 < current_rsi < 50 else "NEUTRAL"
            else:
                momentum = "NEUTRAL"
                signal = "HOLD"
            
            # Crossover detection
            prev_fast = float(fast_ema.iloc[-2])
            prev_slow = float(slow_ema.iloc[-2])
            
            crossover = "NONE"
            if prev_fast <= prev_slow and current_fast > current_slow:
                crossover = "BULLISH"
            elif prev_fast >= prev_slow and current_fast < current_slow:
                crossover = "BEARISH"
            
            return json.dumps({
                "status": "success",
                "symbol": symbol,
                "timeframe": "M5",
                "current_price": current_price,
                "fast_ema": current_fast,
                "slow_ema": current_slow,
                "rsi": current_rsi,
                "momentum": momentum,
                "signal": signal,
                "crossover": crossover,
                "spread": self._get_current_spread(symbol)
            })
            
        except Exception as e:
            self.logger.error(f"Scalping analysis error: {e}")
            return json.dumps({
                "status": "error",
                "message": str(e)
            })


    # ========================================================================
    # MULTI-TIMEFRAME ANALYSIS
    # ========================================================================
    
    def get_multi_timeframe_confluence(self, _input: str = "") -> str:
        """
        Get multi-timeframe trend confluence
        
        Category: Market Regime
        Required by: MarketRegimeAgent
        
        Returns:
            JSON with trends across M15, H1, H4, D1
        """
        try:
            if not self.connected:
                return json.dumps({
                    "status": "error",
                    "message": "Not connected"
                })
            
            symbol = self._resolve_symbol_from_input(_input) or self.symbol
            
            timeframes = {
                "M15": mt5.TIMEFRAME_M15,
                "H1": mt5.TIMEFRAME_H1,
                "H4": mt5.TIMEFRAME_H4,
                "D1": mt5.TIMEFRAME_D1
            }
            
            confluence = {}
            
            for name, tf in timeframes.items():
                df = self.get_historical_data(symbol, tf, bars=100)
                if df is not None and len(df) >= 50:
                    structure = self._detect_market_structure(df)
                    confluence[name] = {
                        "trend": structure['trend'],
                        "bias": structure['bias']
                    }
                else:
                    confluence[name] = {
                        "trend": "UNKNOWN",
                        "bias": "NEUTRAL"
                    }
            
            # Calculate overall confluence
            bullish_count = sum(1 for tf in confluence.values() if tf['bias'] == 'BULLISH')
            bearish_count = sum(1 for tf in confluence.values() if tf['bias'] == 'BEARISH')
            
            if bullish_count >= 3:
                overall = "STRONG_BULLISH"
            elif bearish_count >= 3:
                overall = "STRONG_BEARISH"
            elif bullish_count > bearish_count:
                overall = "BULLISH"
            elif bearish_count > bullish_count:
                overall = "BEARISH"
            else:
                overall = "NEUTRAL"
            
            return json.dumps({
                "status": "success",
                "symbol": symbol,
                "timeframes": confluence,
                "overall_bias": overall,
                "bullish_count": bullish_count,
                "bearish_count": bearish_count,
                "confluence_strength": max(bullish_count, bearish_count) / 4.0
            })
            
        except Exception as e:
            self.logger.error(f"MTF confluence error: {e}")
            return json.dumps({
                "status": "error",
                "message": str(e)
            })

    # ========================================================================
    # NEWS INTEGRATION
    # ========================================================================
    
    def get_recent_news_impact(
        self,
        include_processed: bool = False
    ) -> Optional[Dict]:
        """
        Get recent news data (if news integration enabled)
        
        Category: News
        Required by: NewsStrategyAgent
        """
        if self.get_recent_news_impact:
            try:
                return self.get_recent_news_impact(
                    include_processed=include_processed
                )
            except Exception as e:
                self.logger.error(f"News fetch error: {e}")
        return None
    
    # ========================================================================
    # POSITION MANAGEMENT
    # ========================================================================
    
    def get_open_positions(self, _input: str = "") -> str:
        """
        Get all open positions
        
        Category: Position Management
        Required by: RiskSupervisor, all trading agents
        
        Returns:
            JSON with list of open positions
        """
        try:
            if not self.connected:
                return json.dumps({
                    "status": "error",
                    "message": "Not connected"
                })
            
            symbol = self._resolve_symbol_from_input(_input) or self.symbol
            
            positions = mt5.positions_get(symbol=symbol)
            
            if positions is None:
                return json.dumps({
                    "status": "success",
                    "count": 0,
                    "positions": [],
                    "total_profit": 0.0
                })
            
            pos_list = []
            total_profit = 0.0
            
            for pos in positions:
                pos_dict = {
                    "ticket": pos.ticket,
                    "symbol": pos.symbol,
                    "type": "BUY" if pos.type == mt5.ORDER_TYPE_BUY else "SELL",
                    "volume": pos.volume,
                    "price_open": pos.price_open,
                    "price_current": pos.price_current,
                    "profit": pos.profit,
                    "sl": pos.sl,
                    "tp": pos.tp,
                    "time": datetime.fromtimestamp(pos.time).isoformat(),
                    "comment": pos.comment
                }
                pos_list.append(pos_dict)
                total_profit += pos.profit
            
            return json.dumps({
                "status": "success",
                "count": len(positions),
                "positions": pos_list,
                "total_profit": total_profit
            })
            
        except Exception as e:
            self.logger.error(f"Get positions error: {e}")
            return json.dumps({
                "status": "error",
                "message": str(e)
            })
    
    def close_position(self, ticket: int) -> Dict[str, Any]:
        """
        Close a specific position
        
        Category: Position Management
        Required by: RiskSupervisor
        """
        try:
            if not self.connected:
                return {"success": False, "message": "Not connected"}
            
            position = mt5.positions_get(ticket=ticket)
            if not position:
                return {"success": False, "message": "Position not found"}
            
            position = position[0]
            
            # Determine close order type
            if position.type == mt5.ORDER_TYPE_BUY:
                order_type = mt5.ORDER_TYPE_SELL
                price = mt5.symbol_info_tick(position.symbol).bid
            else:
                order_type = mt5.ORDER_TYPE_BUY
                price = mt5.symbol_info_tick(position.symbol).ask
            
            request = {
                "action": mt5.TRADE_ACTION_DEAL,
                "symbol": position.symbol,
                "volume": position.volume,
                "type": order_type,
                "position": ticket,
                "price": price,
                "deviation": 20,
                "magic": self.config.magic_number,
                "comment": "Close by agent",
                "type_time": mt5.ORDER_TIME_GTC,
                "type_filling": mt5.ORDER_FILLING_IOC
            }
            
            result = mt5.order_send(request)
            
            if result.retcode == mt5.TRADE_RETCODE_DONE:
                self.logger.info(f"✅ Closed position {ticket}")
                return {
                    "success": True,
                    "ticket": ticket,
                    "profit": position.profit
                }
            else:
                return {
                    "success": False,
                    "message": f"Close failed: {result.retcode}"
                }
            
        except Exception as e:
            self.logger.error(f"Close position error: {e}")
            return {"success": False, "message": str(e)}
    
    def close_all_positions(self) -> Dict[str, Any]:
        """
        Close all open positions
        
        Category: Position Management
        Required by: RiskSupervisor
        """
        try:
            positions = mt5.positions_get()
            if not positions:
                return {"success": True, "closed": 0, "message": "No positions to close"}
            
            closed = 0
            failed = 0
            
            for pos in positions:
                result = self.close_position(pos.ticket)
                if result.get('success'):
                    closed += 1
                else:
                    failed += 1
            
            return {
                "success": True,
                "closed": closed,
                "failed": failed,
                "total": len(positions)
            }
            
        except Exception as e:
            self.logger.error(f"Close all error: {e}")
            return {"success": False, "message": str(e)}


    # ========================================================================
    # TRADE EXECUTION
    # ========================================================================
    
    def execute_trade(self, order_json: str) -> str:
        """
        Execute a trade with full risk management
        
        Category: Trade Execution
        Required by: All trading agents
        
        Args:
            order_json: JSON with order_type, lot_size (optional), comment
        
        Returns:
            JSON with execution result
        """
        try:
            if not self.connected:
                return json.dumps({
                    "success": False,
                    "message": "Not connected to MT5"
                })
            
            # Parse order
            try:
                order = json.loads(order_json)
            except:
                return json.dumps({
                    "success": False,
                    "message": "Invalid JSON format"
                })
            
            order_type = order.get('order_type', '').upper()
            if order_type not in ['BUY', 'SELL']:
                return json.dumps({
                    "success": False,
                    "message": "Invalid order_type. Must be BUY or SELL"
                })
            
            # Check risk manager
            if not self.risk_manager.can_trade():
                return json.dumps({
                    "success": False,
                    "message": "Trading not allowed by risk manager"
                })
            
            # Get lot size
            lot_size = order.get('lot_size')
            if lot_size is None:
                lot_size = self.risk_manager.calculate_position_size(
                    symbol=self.symbol,
                    stop_loss_pips=50  # Default SL
                )
            
            # Prepare execution
            symbol_info = mt5.symbol_info(self.symbol)
            if not symbol_info:
                return json.dumps({
                    "success": False,
                    "message": f"Symbol {self.symbol} not found"
                })
            
            tick = mt5.symbol_info_tick(self.symbol)
            
            if order_type == 'BUY':
                trade_type = mt5.ORDER_TYPE_BUY
                price = tick.ask
            else:
                trade_type = mt5.ORDER_TYPE_SELL
                price = tick.bid
            
            # Calculate SL/TP (simplified)
            point = symbol_info.point
            sl_pips = 50
            tp_pips = 100
            
            if order_type == 'BUY':
                sl = price - (sl_pips * point * 10)
                tp = price + (tp_pips * point * 10)
            else:
                sl = price + (sl_pips * point * 10)
                tp = price - (tp_pips * point * 10)
            
            # Build request
            request = {
                "action": mt5.TRADE_ACTION_DEAL,
                "symbol": self.symbol,
                "volume": float(lot_size),
                "type": trade_type,
                "price": price,
                "sl": sl,
                "tp": tp,
                "deviation": 20,
                "magic": self.config.magic_number,
                "comment": order.get('comment', 'Agent trade'),
                "type_time": mt5.ORDER_TIME_GTC,
                "type_filling": mt5.ORDER_FILLING_IOC
            }
            
            # Send order
            result = mt5.order_send(request)
            
            if result.retcode == mt5.TRADE_RETCODE_DONE:
                # Update risk manager
                self.risk_manager.record_trade(
                    symbol=self.symbol,
                    order_type=order_type,
                    volume=lot_size,
                    profit=0.0  # Will be updated on close
                )
                
                # Log to database
                self.db.log_trade(
                    symbol=self.symbol,
                    order_type=order_type,
                    entry_price=result.price,
                    volume=lot_size,
                    sl=sl,
                    tp=tp,
                    status=TradeStatus.OPEN
                )
                
                self.logger.info(f"✅ Trade executed: {order_type} {lot_size} lots at {result.price}")
                
                return json.dumps({
                    "success": True,
                    "ticket": result.order,
                    "price": result.price,
                    "volume": lot_size,
                    "sl": sl,
                    "tp": tp,
                    "message": "Trade executed successfully"
                })
            else:
                return json.dumps({
                    "success": False,
                    "message": f"Order failed: {result.retcode} - {result.comment}"
                })
            
        except Exception as e:
            self.logger.error(f"Trade execution error: {e}")
            return json.dumps({
                "success": False,
                "message": str(e)
            })
    
    # ========================================================================
    # NEWS & TELEGRAM TRADE TRACKING
    # ========================================================================
    
    def count_news_trades(self) -> int:
        """Count currently open positions tagged as news trades"""
        try:
            if not self.connected:
                return 0
            positions = mt5.positions_get(symbol=self.symbol)
            if not positions:
                return 0
            count = 0
            for pos in positions:
                comment = getattr(pos, 'comment', '') or ''
                if '[NEWS' in comment.upper():
                    count += 1
            return count
        except Exception:
            return 0
    
    def has_recent_news_trade(self, within_seconds: int = 60) -> bool:
        """Check if a news position was opened within the last N seconds"""
        try:
            if not self.connected:
                return False
            positions = mt5.positions_get(symbol=self.symbol)
            if not positions:
                return False
            now = datetime.utcnow().timestamp()
            for pos in positions:
                comment = getattr(pos, 'comment', '') or ''
                if '[NEWS' in comment.upper():
                    open_ts = float(getattr(pos, 'time', 0) or 0)
                    if open_ts and (now - open_ts) <= within_seconds:
                        return True
            return False
        except Exception:
            return False
    
    def count_telegram_trades(self) -> int:
        """Count currently open positions tagged as Telegram trades"""
        try:
            if not self.connected:
                return 0
            positions = mt5.positions_get(symbol=self.symbol)
            if not positions:
                return 0
            count = 0
            for pos in positions:
                comment = getattr(pos, 'comment', '') or ''
                magic = int(getattr(pos, 'magic', 0))
                if '[TELEGRAM' in comment.upper() or magic == int(getattr(self.config, 'telegram_magic_number', 987654)):
                    count += 1
            return count
        except Exception:
            return 0
    
    # ========================================================================
    # POSITION CONFLICT DETECTION
    # ========================================================================
    
    def has_conflicting_positions(self, desired_order_type: int) -> bool:
        """Check if any open position conflicts with desired order type"""
        try:
            if not self.connected:
                return False
            positions = mt5.positions_get(symbol=self.symbol)
            if not positions:
                return False
            for pos in positions:
                if int(pos.type) != int(desired_order_type):
                    return True
            return False
        except Exception:
            return False
    
    def close_conflicting_positions(self, desired_order_type: int) -> int:
        """Close all positions that conflict with desired order type"""
        closed = 0
        try:
            if not self.connected:
                return 0
            positions = mt5.positions_get(symbol=self.symbol)
            if not positions:
                return 0
            for pos in positions:
                if int(pos.type) != int(desired_order_type):
                    result = self.close_position(int(pos.ticket))
                    if result and result.get('status') == 'closed':
                        closed += 1
            return closed
        except Exception as e:
            self.logger.error(f"Error closing conflicting positions: {e}")
            return closed
    
    def close_all_buy_positions(self) -> int:
        """Close all BUY positions"""
        closed = 0
        try:
            if not self.connected:
                return 0
            positions = mt5.positions_get(symbol=self.symbol)
            if not positions:
                return 0
            for pos in positions:
                if pos.type == mt5.ORDER_TYPE_BUY:
                    result = self.close_position(int(pos.ticket))
                    if result and result.get('status') == 'closed':
                        closed += 1
            return closed
        except Exception as e:
            self.logger.error(f"Error closing buy positions: {e}")
            return closed
    
    def close_all_sell_positions(self) -> int:
        """Close all SELL positions"""
        closed = 0
        try:
            if not self.connected:
                return 0
            positions = mt5.positions_get(symbol=self.symbol)
            if not positions:
                return 0
            for pos in positions:
                if pos.type == mt5.ORDER_TYPE_SELL:
                    result = self.close_position(int(pos.ticket))
                    if result and result.get('status') == 'closed':
                        closed += 1
            return closed
        except Exception as e:
            self.logger.error(f"Error closing sell positions: {e}")
            return closed
    
    def compute_news_sl_tp(self, order_type: str) -> Optional[Dict[str, float]]:
        """Compute SL/TP levels for news trades using ATR and support/resistance"""
        try:
            if not self.connected:
                return None
            
            # Get recent price data
            bars = mt5.copy_rates_from_pos(self.symbol, self.config.timeframe, 0, 100)
            if not bars or len(bars) < 30:
                return None
            
            df = pd.DataFrame(bars)
            df['close'] = df['close'].astype(float)
            df['high'] = df['high'].astype(float)
            df['low'] = df['low'].astype(float)
            
            # Get current price
            tick = mt5.symbol_info_tick(self.symbol)
            if not tick:
                return None
            
            current_price = tick.ask if order_type.upper() == 'BUY' else tick.bid
            
            # Calculate ATR and support/resistance
            atr = self.calculate_atr(df)
            highs = df['high'].tail(30).values
            lows = df['low'].tail(30).values
            
            resistance = float(highs.max())
            support = float(lows.min())
            
            # Calculate SL and TP
            symbol_info = mt5.symbol_info(self.symbol)
            if not symbol_info:
                return None
            
            point = symbol_info.point
            atr_pips = atr / point
            
            if order_type.upper() == 'BUY':
                sl = max(support - (0.5 * atr), current_price - (2 * atr))
                tp = current_price + (3 * atr)
            else:
                sl = min(resistance + (0.5 * atr), current_price + (2 * atr))
                tp = current_price - (3 * atr)
            
            return {
                'sl': float(sl),
                'tp': float(tp),
                'atr': float(atr),
                'support': float(support),
                'resistance': float(resistance)
            }
        except Exception as e:
            self.logger.error(f"Error computing news SL/TP: {e}")
            return None
    
    # ========================================================================
    # HELPER METHODS
    # ========================================================================
    
    def _resolve_symbol_from_input(self, input_str: str) -> Optional[str]:
        """Extract symbol from JSON input or return None"""
        if not input_str:
            return None
        
        try:
            data = json.loads(input_str)
            return data.get('symbol', '').upper() or None
        except:
            return input_str.strip().upper() or None
    
    def _get_current_spread(self, symbol: Optional[str] = None) -> float:
        """Get current spread in pips"""
        try:
            symbol = symbol or self.symbol
            tick = mt5.symbol_info_tick(symbol)
            symbol_info = mt5.symbol_info(symbol)
            
            if tick and symbol_info:
                return (tick.ask - tick.bid) / (symbol_info.point * 10)
            return 0.0
        except:
            return 0.0


# ============================================================================
# TOOL CATEGORIES FOR AGENT ASSIGNMENT
# ============================================================================

def get_tools_for_agent(agent_role: str, tools_library: TradingToolsLibrary) -> List:
    """
    Get appropriate tools for each agent role
    
    Args:
        agent_role: Agent role name
        tools_library: Instance of TradingToolsLibrary
        
    Returns:
        List of tools for that agent
    """
    from langchain.tools import Tool
    
    # Define tool sets by agent role
    tool_sets = {
        "RiskSupervisor": [
            Tool(name="connect_mt5", func=tools_library.connect_mt5, 
                 description="Connect to MT5 platform"),
            Tool(name="get_account_info", func=tools_library.get_account_info,
                 description="Get account balance, equity, margin, positions"),
            Tool(name="get_open_positions", func=tools_library.get_open_positions,
                 description="Get all open positions with P/L"),
            Tool(name="close_position", func=lambda x: json.dumps(tools_library.close_position(int(x))),
                 description="Close specific position by ticket"),
            Tool(name="close_all_positions", func=lambda x: json.dumps(tools_library.close_all_positions()),
                 description="Close all open positions (emergency)"),
        ],
        
        "TechnicalAnalyst": [
            Tool(name="connect_mt5", func=tools_library.connect_mt5,
                 description="Connect to MT5"),
            Tool(name="get_market_data", func=tools_library.get_market_data,
                 description="Get current price and spread"),
            Tool(name="analyze_market_structure", func=tools_library.analyze_market_structure,
                 description="Analyze SMC structure: trend, order blocks, FVGs"),
            Tool(name="get_account_info", func=tools_library.get_account_info,
                 description="Get account info and trading status"),
        ],
        
        "NewsStrategy": [
            Tool(name="connect_mt5", func=tools_library.connect_mt5,
                 description="Connect to MT5"),
            Tool(name="get_market_data", func=tools_library.get_market_data,
                 description="Get current market data"),
            Tool(name="get_account_info", func=tools_library.get_account_info,
                 description="Get account info"),
            Tool(name="get_open_positions", func=tools_library.get_open_positions,
                 description="Get open positions"),
            Tool(name="get_recent_news_impact", func=lambda x: json.dumps(tools_library.get_recent_news_impact() or {}),
                 description="Get recent news impact data"),
        ],
        
        "MarketRegime": [
            Tool(name="connect_mt5", func=tools_library.connect_mt5,
                 description="Connect to MT5"),
            Tool(name="get_market_data", func=tools_library.get_market_data,
                 description="Get current market data"),
            Tool(name="get_mtf_confluence", func=tools_library.get_multi_timeframe_confluence,
                 description="Get multi-timeframe trend confluence M15/H1/H4/D1"),
        ],
        
        "ScalpingSpecialist": [
            Tool(name="connect_mt5", func=tools_library.connect_mt5,
                 description="Connect to MT5"),
            Tool(name="get_market_data", func=tools_library.get_market_data,
                 description="Get current price"),
            Tool(name="analyze_scalping_setup", func=tools_library.analyze_scalping_setup,
                 description="Analyze M5 scalping setup with EMA and RSI"),
            Tool(name="get_account_info", func=tools_library.get_account_info,
                 description="Get account info"),
        ],
        
        # NEW AGENTS
        "NewsTradeExecution": [
            Tool(name="connect_mt5", func=tools_library.connect_mt5,
                 description="Connect to MT5"),
            Tool(name="get_market_data", func=tools_library.get_market_data,
                 description="Get current market data"),
            Tool(name="count_news_trades", func=lambda x: json.dumps({"count": tools_library.count_news_trades()}),
                 description="Count open news trades"),
            Tool(name="has_recent_news_trade", func=lambda x: json.dumps({"has_recent": tools_library.has_recent_news_trade(60)}),
                 description="Check if recent news trade exists"),
            Tool(name="compute_news_sl_tp", func=lambda x: json.dumps(tools_library.compute_news_sl_tp(x or "BUY") or {}),
                 description="Compute SL/TP for news trades"),
            Tool(name="execute_trade", func=tools_library.execute_trade,
                 description="Execute news trade"),
            Tool(name="close_conflicting_positions", func=lambda x: json.dumps({"closed": tools_library.close_conflicting_positions(int(x) if x else mt5.ORDER_TYPE_BUY)}),
                 description="Close positions that conflict with news direction"),
        ],
        
        "TelegramTradeExecution": [
            Tool(name="connect_mt5", func=tools_library.connect_mt5,
                 description="Connect to MT5"),
            Tool(name="get_market_data", func=tools_library.get_market_data,
                 description="Get current market data"),
            Tool(name="count_telegram_trades", func=lambda x: json.dumps({"count": tools_library.count_telegram_trades()}),
                 description="Count open telegram trades"),
            Tool(name="get_account_info", func=tools_library.get_account_info,
                 description="Get account info"),
            Tool(name="execute_trade", func=tools_library.execute_trade,
                 description="Execute telegram trade"),
            Tool(name="close_position", func=lambda x: json.dumps(tools_library.close_position(int(x)) or {}),
                 description="Close specific position"),
        ],
        
        "MultiTimeframeAnalyzer": [
            Tool(name="connect_mt5", func=tools_library.connect_mt5,
                 description="Connect to MT5"),
            Tool(name="get_multi_timeframe_confluence", func=tools_library.get_multi_timeframe_confluence,
                 description="Analyze M15/H1/H4/D1 confluence"),
            Tool(name="get_market_data", func=tools_library.get_market_data,
                 description="Get current market data"),
            Tool(name="analyze_market_structure", func=tools_library.analyze_market_structure,
                 description="Analyze market structure on multiple timeframes"),
        ],
        
        "Supervisor": [
            # Supervisor has access to ALL tools for coordination
            Tool(name="connect_mt5", func=tools_library.connect_mt5,
                 description="Connect to MT5"),
            Tool(name="get_account_info", func=tools_library.get_account_info,
                 description="Get full account information"),
            Tool(name="get_open_positions", func=tools_library.get_open_positions,
                 description="Get all positions"),
            Tool(name="execute_trade", func=tools_library.execute_trade,
                 description="Execute trade with JSON: {\"order_type\":\"BUY/SELL\", \"comment\":\"...\"}"),
            Tool(name="close_position", func=lambda x: json.dumps(tools_library.close_position(int(x))),
                 description="Close specific position"),
            Tool(name="close_all_positions", func=lambda x: json.dumps(tools_library.close_all_positions()),
                 description="Close all positions"),
        ]
    }
    
    return tool_sets.get(agent_role, [])


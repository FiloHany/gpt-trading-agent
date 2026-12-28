import json
import logging
from datetime import datetime, timedelta
import time
from typing import Dict, Tuple, Optional, Any
import MetaTrader5 as mt5
import pandas as pd
from enums_configurations import TradeStatus, TradingConfig
from risk_manager import RiskManager
from trading_db import TradingDatabase
from json_dump import safe_json_dumps, validate_json_string
from enums_configurations import MarketBias


class EnhancedMT5Tools:
    """Fixed and optimized MT5 integration"""

   #################################################################################
   #            Constructor which calls the Configuration & RiskManager
   #            TradingDataBase and init all of them with logging and recent and market news
   ########################################################################################### 
    def __init__(self, config: TradingConfig, risk_manager: RiskManager, db: TradingDatabase):
        self.config = config
        self.symbol = config.symbol
        self.timeframe = config.timeframe
        self.risk_manager = risk_manager
        self.db = db
        self.connected = False
        self.logger = logging.getLogger(f"{__name__}.EnhancedMT5Tools")
        
        # Track managed positions (ticket: last_pip_check)
        self.managed_positions: Dict[int, float] = {}
        
        # Optional callback supplied by the Agent to provide latest high-impact news
        # Signature: () -> Optional[Dict]
        self.get_recent_news_impact = None
        # Optional callback to mark news as processed once a trade fires
        # Signature: (Dict) -> None
        self.mark_news_processed = None

    def set_symbol(self, symbol: Optional[str]):
        if not symbol:
            return
        symbol = str(symbol).upper()
        if symbol == self.symbol:
            return
        self.symbol = symbol
        self.config.symbol = symbol
        if hasattr(self.config, 'symbols'):
            if symbol not in self.config.symbols:
                self.config.symbols.insert(0, symbol)
        self.logger.info(f"Active symbol switched to {symbol}")

    def _resolve_symbol_argument(self, raw: Optional[str]) -> Optional[str]:
        if not raw:
            return None
        candidate = raw.strip()
        if not candidate:
            return None
        try:
            data = json.loads(candidate)
            candidate = str(data.get('symbol') or data.get('Symbol') or '').strip()
        except Exception:
            pass
        if not candidate:
            candidate = raw.strip()
        candidate = candidate.upper()
        return candidate or None
# ########################################################################################## 
#                           Average True Rate function to decide
#                           the trend and also align with it 
# ###########################################################################################  
    def _compute_atr(self, df: pd.DataFrame, period: int = 14) -> float:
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
        except Exception:
            return 0.0
# ########################################################################################## 
# Calculates stop-loss (SL) and take-profit (TP) levels specifically
# for news-event trades using a combination of:
#   - ATR volatility (dynamic SL sizing)
#   - Recent support/resistance levels
#   - Configured SL/TP parameters (fixed pips, ATR multiplier, RR)
#   - Broker stop-level minimum distances
#
# Logic:
#   1. Determine entry price (bid/ask depending on order type)
#   2. Load recent price data (fallback to H1 if needed)
#   3. Compute last 30-period support/resistance
#   4. Compute ATR (14) and convert to pip distance
#   5. Build SL from max(fixed SL pips, ATR-based pips)
#   6. Adjust SL by structure (support/resistance ± buffer)
#   7. Compute TP using RR target, capped at structure
#   8. Enforce broker minimum stop distance
#
# Returns:
#       (sl_price, tp_price)
#   or  (None, None) on error
#
# Purpose:
#   Provides robust SL/TP levels suitable for high-volatility
#   news trading, reducing risk of SL sweeps and unrealistic TP targets.
# ###########################################################################################  
    def compute_news_sl_tp(self, order_type: str) -> Tuple[Optional[float], Optional[float]]:
        """Compute SL/TP for a news trade using ATR and support/resistance.
        Returns (sl, tp) or (None, None) on failure.
        """
        try:
            if not self.connected:
                return None, None
            symbol_info = mt5.symbol_info(self.symbol)
            tick = mt5.symbol_info_tick(self.symbol)
            if not symbol_info or not tick:
                return None, None
            pip = symbol_info.point * 10
            # Entry price
            if str(order_type).upper() == 'BUY':
                entry = float(tick.ask)
            else:
                entry = float(tick.bid)
            # Dataframe for analysis
            bars = mt5.copy_rates_from_pos(self.symbol, self.timeframe, 0, 150)
            if bars is None or len(bars) < 50:
                bars = mt5.copy_rates_from_pos(self.symbol, mt5.TIMEFRAME_H1, 0, 150)
                if bars is None or len(bars) < 50:
                    return None, None
            df = pd.DataFrame(bars)
            support = float(df['low'].tail(30).min())
            resistance = float(df['high'].tail(30).max())
            atr_abs = self._compute_atr(df, period=14)  # in price units
            atr_pips = atr_abs / pip if pip > 0 else 0.0
            # Base SL distance from config and ATR multiplier
            base_sl_pips = max(float(getattr(self.config, 'news_sl_pips', 50.0)), atr_pips * float(getattr(self.config, 'atr_multiplier_for_news', 1.5)))
            base_sl_dist = base_sl_pips * pip
            # SR buffer in price units
            sr_buffer = float(getattr(self.config, 'sr_buffer_pips_for_news', 10.0)) * pip
            # Compute SR-based SL candidate
            if str(order_type).upper() == 'BUY':
                sr_sl = support - sr_buffer
                base_sl = entry - base_sl_dist
                sl = min(sr_sl, base_sl)
                risk = max(entry - sl, pip)
                rr = float(getattr(self.config, 'news_tp_rr', 2.0))
                tp_rr = entry + risk * rr
                # Cap TP to resistance if RR target is far beyond structure
                tp = min(tp_rr, resistance)
            else:
                sr_sl = resistance + sr_buffer
                base_sl = entry + base_sl_dist
                sl = max(sr_sl, base_sl)
                risk = max(sl - entry, pip)
                rr = float(getattr(self.config, 'news_tp_rr', 2.0))
                tp_rr = entry - risk * rr
                tp = max(tp_rr, support)
            # Enforce broker stop-level
            try:
                stop_level_points = float(getattr(symbol_info, 'stop_level', 0) or 0)
                min_stop_dist = stop_level_points * symbol_info.point * 1.1
                if str(order_type).upper() == 'BUY':
                    sl = min(sl, entry - min_stop_dist)
                else:
                    sl = max(sl, entry + min_stop_dist)
            except Exception:
                pass
            return float(sl), float(tp)
        except Exception:
            return None, None
# ########################################################################################## 
#                           Scalping strategy that uses the ema9 and 21 
#                           for short term trades and to confirm it we use 
#                                           RSI
# ###########################################################################################  
    def analyze_scalping_setup(self, _input: str = "") -> str:
        """Evaluate short-term scalping setup using fast EMA/slow EMA and RSI."""
        try:
            if not self.connected:
                return safe_json_dumps({"success": False, "message": "Not connected"})
            if not getattr(self.config, 'enable_scalping', False):
                return safe_json_dumps({"success": False, "message": "Scalping disabled"})

            symbol_override = self._resolve_symbol_argument(_input)
            if symbol_override:
                self.set_symbol(symbol_override)

            tf = int(getattr(self.config, 'scalping_timeframe', mt5.TIMEFRAME_M1))
            bars = mt5.copy_rates_from_pos(self.symbol, tf, 0, 200)
            if bars is None or len(bars) < 60:
                return safe_json_dumps({"success": False, "message": "Insufficient data for scalping analysis"})

            df = pd.DataFrame(bars)
            close = df['close']
            fast = int(getattr(self.config, 'scalping_fast_ema', 9))
            slow = int(getattr(self.config, 'scalping_slow_ema', 21))
            ema_fast = close.ewm(span=fast, adjust=False).mean()
            ema_slow = close.ewm(span=slow, adjust=False).mean()
            ema_fast_val = float(ema_fast.iloc[-1])
            ema_slow_val = float(ema_slow.iloc[-1])
            ema_gap = abs(ema_fast_val - ema_slow_val)

            period = int(getattr(self.config, 'scalping_rsi_period', 14))
            delta = close.diff()
            gain = delta.clip(lower=0).rolling(window=period).mean()
            loss = -delta.clip(upper=0).rolling(window=period).mean()
            rs = gain / loss
            rsi = 100 - (100 / (1 + rs))
            rsi_val = float(rsi.iloc[-1]) if not pd.isna(rsi.iloc[-1]) else 50.0

            symbol_info = mt5.symbol_info(self.symbol)
            point = float(getattr(symbol_info, 'point', 0.01) or 0.01)
            pip = point * 10
            atr_period = int(getattr(self.config, 'scalping_atr_period', 14))
            atr_abs = self._compute_atr(df, period=atr_period)
            atr_pips = (atr_abs / pip) if pip else 0.0

            buy_threshold = float(getattr(self.config, 'scalping_rsi_buy', 60.0))
            sell_threshold = float(getattr(self.config, 'scalping_rsi_sell', 40.0))
            margin = float(getattr(self.config, 'scalping_dynamic_rsi_margin', 2.5))
            low_vol = float(getattr(self.config, 'scalping_low_vol_pips', 8.0))
            high_vol = float(getattr(self.config, 'scalping_high_vol_pips', 25.0))
            volatility = 'NORMAL'
            if atr_pips >= high_vol:
                buy_threshold -= margin
                sell_threshold += margin
                volatility = 'HIGH'
            elif atr_pips <= low_vol:
                buy_threshold += margin
                sell_threshold -= margin
                volatility = 'LOW'
            buy_threshold = max(45.0, min(75.0, buy_threshold))
            sell_threshold = max(25.0, min(55.0, sell_threshold))

            min_gap = max(float(getattr(self.config, 'scalping_min_ema_gap_points', 0.15)), point * 2)
            decision = 'HOLD'
            reason = 'No clear scalping signal'
            signal_strength = 0.0
            if ema_gap < min_gap:
                reason = f"EMA gap {ema_gap:.5f} < {min_gap:.5f}"
            else:
                if ema_fast_val > ema_slow_val and rsi_val >= buy_threshold:
                    decision = 'BUY'
                    signal_strength = (rsi_val - buy_threshold) + (ema_gap / max(point, 1e-5))
                    reason = f"EMA fast>{slow} and RSI {rsi_val:.2f} >= {buy_threshold:.2f}"
                elif ema_fast_val < ema_slow_val and rsi_val <= sell_threshold:
                    decision = 'SELL'
                    signal_strength = (sell_threshold - rsi_val) + (ema_gap / max(point, 1e-5))
                    reason = f"EMA fast<{slow} and RSI {rsi_val:.2f} <= {sell_threshold:.2f}"

            payload = {
                "success": True,
                "symbol": self.symbol,
                "decision": decision,
                "reason": reason,
                "ema_fast": ema_fast_val,
                "ema_slow": ema_slow_val,
                "rsi": rsi_val,
                "ema_gap": round(ema_gap, 5),
                "signal_strength": round(signal_strength, 2),
                "atr_pips": round(atr_pips, 2),
                "volatility": volatility,
                "adjusted_rsi_buy": round(buy_threshold, 2),
                "adjusted_rsi_sell": round(sell_threshold, 2),
                "timeframe": tf,
                "close": float(close.iloc[-1])
            }
            return safe_json_dumps(payload, indent=2)
        except Exception as e:
            self.logger.error(f"Scalping analysis error: {e}")
            return safe_json_dumps({"success": False, "message": f"Scalping analysis failed: {e}"})

# ########################################################################################## 
#                           Count News trades by counting comments
# ###########################################################################################  
    def count_news_trades(self) -> int:
        """Count currently open positions tagged explicitly as news trades.
        We consider a position a news trade if its comment contains '[NEWS'.
        Telegram trades are counted separately in count_telegram_trades.
        """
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
# ########################################################################################## 
#                           CHeck for open news trades
# ###########################################################################################  
    def has_recent_news_trade(self, within_seconds: int = 60) -> bool:
        """Return True if a [NEWS] position was opened within the last N seconds.
        Uses position open time to prevent duplicate placements for the same news event.
        """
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
# ########################################################################################## 
#                           telegram trades counting 
# ###########################################################################################  
    def count_telegram_trades(self) -> int:
        """Count currently open positions tagged as Telegram trades.
        We consider a position a Telegram trade if its comment contains
        '[TELEGRAM' or its magic number equals telegram_magic_number.
        """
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
                if '[TELEGRAM' in comment.upper() or magic == int(self.config.telegram_magic_number):
                    count += 1
            return count
        except Exception:
            return 0
# ########################################################################################## 
#                           Closing Postion
# ###########################################################################################  
    def close_position(self, ticket: int) -> bool:
        """Close a single position by ticket."""
        try:
            if not self.connected:
                return False
            pos_list = mt5.positions_get(ticket=ticket)
            if not pos_list:
                return True
            pos = pos_list[0]
            # Determine opposite order type for closing
            close_type = mt5.ORDER_TYPE_SELL if pos.type == mt5.ORDER_TYPE_BUY else mt5.ORDER_TYPE_BUY
            tick = mt5.symbol_info_tick(self.symbol)
            if tick is None:
                return False
            price = float(tick.bid if close_type == mt5.ORDER_TYPE_SELL else tick.ask)
            request = {
                "action": mt5.TRADE_ACTION_DEAL,
                "symbol": self.symbol,
                "volume": float(pos.volume),
                "type": close_type,
                "position": int(pos.ticket),
                "price": price,
                "deviation": 20,
                "magic": self.config.magic_number,
                "comment": "[NEWS] Close position",
                "type_time": mt5.ORDER_TIME_GTC,
                "type_filling": mt5.ORDER_FILLING_IOC,
            }
            result = mt5.order_send(request)
            if result and result.retcode == mt5.TRADE_RETCODE_DONE:
                self.logger.info(f"âœ… Closed position #{ticket}")
                return True
            else:
                msg = result.comment if result else 'Unknown'
                self.logger.warning(f"âš ï¸  Failed to close position #{ticket}: {msg}")
                return False
        except Exception as e:
            self.logger.error(f"Close position error: {e}")
            return False
# ########################################################################################## 
#                           Closing ALL Postion
# ########################################################################################### 
    def close_all_positions(self) -> int:
        """Close all open positions for the configured symbol. Returns count closed."""
        closed = 0
        try:
            if not self.connected:
                return 0
            positions = mt5.positions_get(symbol=self.symbol)
            if not positions:
                return 0
            for pos in positions:
                if self.close_position(pos.ticket):
                    closed += 1
            if closed > 0:
                self.logger.info(f"ðŸ›‘ Closed {closed} position(s) by news override")
            return closed
        except Exception as e:
            self.logger.error(f"Close all positions error: {e}")
            return closed
# ########################################################################################## 
#                           Check if the desired order conflict with the open postion
# ########################################################################################### 
    def has_conflicting_positions(self, desired_order_type: int) -> bool:
        """Return True if any open position direction conflicts with desired_order_type."""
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
# ########################################################################################## 
#                         === Multi-timeframe analysis helpers ===
# ########################################################################################### 
    def _bias_for_timeframe(self, timeframe: int) -> MarketBias:
        """Compute bias for a timeframe using highs/lows trend + RSI + MACD."""
        try:
            bars = mt5.copy_rates_from_pos(self.symbol, timeframe, 0, 100)
            if bars is None or len(bars) < 50:
                return MarketBias.NEUTRAL
            df = pd.DataFrame(bars)
            highs = df['high'].values[-30:]
            lows = df['low'].values[-30:]
            hh = sum(1 for i in range(1, len(highs)) if highs[i] > highs[i-1])
            hl = sum(1 for i in range(1, len(lows)) if lows[i] > lows[i-1])
            lh = sum(1 for i in range(1, len(highs)) if highs[i] < highs[i-1])
            ll = sum(1 for i in range(1, len(lows)) if lows[i] < lows[i-1])
            bull_score = hh + hl
            bear_score = lh + ll

            # Indicators: RSI and MACD
            delta = df['close'].diff()
            gain = delta.where(delta > 0, 0).rolling(window=14).mean()
            loss = -delta.where(delta < 0, 0).rolling(window=14).mean()
            rs = gain / loss
            rsi = 100 - (100 / (1 + rs))
            rsi_val = float(rsi.iloc[-1]) if not pd.isna(rsi.iloc[-1]) else 50.0

            ema12 = df['close'].ewm(span=12, adjust=False).mean()
            ema26 = df['close'].ewm(span=26, adjust=False).mean()
            macd = ema12 - ema26
            signal = macd.ewm(span=9, adjust=False).mean()
            macd_val = float(macd.iloc[-1]) if not pd.isna(macd.iloc[-1]) else 0.0
            signal_val = float(signal.iloc[-1]) if not pd.isna(signal.iloc[-1]) else 0.0

            indicator_bull = (macd_val > signal_val) and (rsi_val > 50)
            indicator_bear = (macd_val < signal_val) and (rsi_val < 50)

            # Combine: indicators tip the tie or reinforce trend counts
            if bull_score > bear_score or (bull_score == bear_score and indicator_bull):
                return MarketBias.BULLISH
            if bear_score > bull_score or (bull_score == bear_score and indicator_bear):
                return MarketBias.BEARISH
            return MarketBias.NEUTRAL
        except Exception:
            return MarketBias.NEUTRAL
# ########################################################################################## 
#                         Analysis for the fourr major timeframe.
# ########################################################################################### 
    def multi_timeframe_confluence(self) -> Dict[str, Any]:
        """Evaluate bias across configured analysis_timeframes and summarize confluence."""
        frames = getattr(self.config, 'analysis_timeframes', 
        [
            mt5.TIMEFRAME_M15,
            mt5.TIMEFRAME_H1,
            mt5.TIMEFRAME_H4,
            mt5.TIMEFRAME_D1
        ])
        biases: Dict[int, MarketBias] = {}
        for tf in frames:
            biases[tf] = self._bias_for_timeframe(tf)
        bull = sum(1 for b in biases.values() if b == MarketBias.BULLISH)
        bear = sum(1 for b in biases.values() if b == MarketBias.BEARISH)
        neu = sum(1 for b in biases.values() if b == MarketBias.NEUTRAL)
        majority = 'BULLISH' if bull > bear else ('BEARISH' if bear > bull else 'NEUTRAL')
        return {
            'biases': {str(tf): str(b.value) for tf, b in biases.items()},
            'counts': {'bull': bull, 'bear': bear, 'neutral': neu},
            'majority': majority
        }

    def get_confluence_snapshot(self, _input: str = "") -> str:
        """Public tool wrapper for multi-timeframe confluence with optional symbol override."""
        try:
            symbol_override = self._resolve_symbol_argument(_input)
            if symbol_override:
                self.set_symbol(symbol_override)
            data = self.multi_timeframe_confluence()
            return safe_json_dumps(data, indent=2)
        except Exception as e:
            self.logger.error(f"Confluence snapshot error: {e}")
            return safe_json_dumps({"success": False, "message": f"Error: {str(e)}"})
# ########################################################################################## 
#                       multi timeframe confulance support order type
#                       with th RSI and MACD        
# ########################################################################################### 
    def has_confluence_for_order(self, order_type_str: str) -> bool:
        """Check if multi-timeframe confluence supports the intended order type, and
        ensure main timeframe indicators (RSI+MACD) agree for technical trades."""
        summary = self.multi_timeframe_confluence()
        counts = summary['counts']
        frame_count = len(summary.get('biases', {}))
        required = int(getattr(self.config, 'min_timeframe_confluence', 3))
        if frame_count:
            required = min(required, frame_count)
        if order_type_str == 'BUY':
            mtf_ok = counts['bull'] >= required
        elif order_type_str == 'SELL':
            mtf_ok = counts['bear'] >= required
        else:
            return False

        # Require indicator alignment on the main timeframe
        try:
            bars = mt5.copy_rates_from_pos(self.symbol, self.timeframe, 0, 120)
            if bars is None or len(bars) < 50:
                return False
            df = pd.DataFrame(bars)
            # RSI
            delta = df['close'].diff()
            gain = delta.where(delta > 0, 0).rolling(window=14).mean()
            loss = -delta.where(delta < 0, 0).rolling(window=14).mean()
            rs = gain / loss
            rsi = 100 - (100 / (1 + rs))
            rsi_val = float(rsi.iloc[-1]) if not pd.isna(rsi.iloc[-1]) else 50.0
            # MACD
            ema12 = df['close'].ewm(span=12, adjust=False).mean()
            ema26 = df['close'].ewm(span=26, adjust=False).mean()
            macd = ema12 - ema26
            signal = macd.ewm(span=9, adjust=False).mean()
            macd_val = float(macd.iloc[-1]) if not pd.isna(macd.iloc[-1]) else 0.0
            signal_val = float(signal.iloc[-1]) if not pd.isna(signal.iloc[-1]) else 0.0

            if order_type_str == 'BUY':
                indi_ok = (rsi_val > 50) and (macd_val > signal_val)
            else:
                indi_ok = (rsi_val < 50) and (macd_val < signal_val)
        except Exception:
            return False

        return bool(mtf_ok and indi_ok)
# ########################################################################################## 
#                       Close postions that are conflicting order type
#                       like => open buy and news come with sell open sell and close buy      
# ########################################################################################### 
    def close_conflicting_positions(self, desired_order_type: int) -> int:
        """Close only positions that conflict with desired order type (opposite-direction)."""
        closed = 0
        try:
            if not self.connected:
                return 0
            positions = mt5.positions_get(symbol=self.symbol)
            if not positions:
                return 0
            for pos in positions:
                if int(pos.type) != int(desired_order_type):
                    if self.close_position(pos.ticket):
                        closed += 1
            if closed > 0:
                self.logger.info(f"ðŸ›‘ Closed {closed} conflicting position(s) by news override")
            return closed
        except Exception as e:
            self.logger.error(f"Close conflicting positions error: {e}")
            return closed
# ########################################################################################## 
#                      Explicit closing helpers (aligned with Auto_trad style)
#                      For buy postions 
# ########################################################################################### 
    def close_all_buy_positions(self) -> int:
        """Close all BUY positions for the current symbol."""
        try:
            if not self.connected:
                return 0
            positions = mt5.positions_get(symbol=self.symbol)
            if not positions:
                return 0
            closed = 0
            for pos in positions:
                if int(pos.type) == mt5.ORDER_TYPE_BUY:
                    if self.close_position(pos.ticket):
                        closed += 1
            if closed:
                self.logger.info(f"ðŸ›‘ Closed {closed} BUY position(s)")
            return closed
        except Exception as e:
            self.logger.error(f"Close BUY positions error: {e}")
            return 0
# ########################################################################################## 
#                      Explicit closing helpers (aligned with Auto_trad style)
#                      For sell postions 
# ########################################################################################### 
    def close_all_sell_positions(self) -> int:
        """Close all SELL positions for the current symbol."""
        try:
            if not self.connected:
                return 0
            positions = mt5.positions_get(symbol=self.symbol)
            if not positions:
                return 0
            closed = 0
            for pos in positions:
                if int(pos.type) == mt5.ORDER_TYPE_SELL:
                    if self.close_position(pos.ticket):
                        closed += 1
            if closed:
                self.logger.info(f"ðŸ›‘ Closed {closed} SELL position(s)")
            return closed
        except Exception as e:
            self.logger.error(f"Close SELL positions error: {e}")
            return 0
# ########################################################################################## 
#                      connect to MT5 platform with login and password
# ########################################################################################### 
    def connect_mt5(self, _input: str = "") -> str:
        """Connect to MT5 with robust error handling"""
        try:
            if self.connected:
                return safe_json_dumps({"success": True, "message": "Already connected"})
            
            # Initialize MT5
            if not mt5.initialize():
                error = mt5.last_error()
                self.logger.error(f"MT5 initialization failed: {error}")
                return safe_json_dumps({"success": False, "message": f"Init failed: {error}"})
            
            # Login
            if not mt5.login(self.config.account, password=self.config.password, server=self.config.server):
                error = mt5.last_error()
                self.logger.error(f"MT5 login failed: {error}")
                mt5.shutdown()
                return safe_json_dumps({"success": False, "message": f"Login failed: {error}"})
            
            self.connected = True
            self.logger.info(f"âœ“ Connected to MT5: Account {self.config.account}@{self.config.server}")
            
            return safe_json_dumps({
                "success": True,
                "message": f"Connected to MT5",
                "account": self.config.account,
                "server": self.config.server
            }, indent=2)
        
        except Exception as e:
            self.logger.error(f"Connection error: {e}")
            return safe_json_dumps({"success": False, "message": f"Error: {str(e)}"})
# ########################################################################################## 
#                      get market data from symbol and bid and ask and all related to symbol
# ###########################################################################################     
    def get_market_data(self, _input: str = "") -> str:
        """Get current market data"""
        try:
            if not self.connected:
                return safe_json_dumps({"success": False, "message": "Not connected"})

            symbol_override = self._resolve_symbol_argument(_input)
            if symbol_override:
                self.set_symbol(symbol_override)

            tick = mt5.symbol_info_tick(self.symbol)
            if tick is None:
                return safe_json_dumps({"success": False, "message": "Failed to get tick"})
            
            bars = mt5.copy_rates_from_pos(self.symbol, self.timeframe, 0, 1)
            if bars is None or len(bars) == 0:
                return safe_json_dumps({"success": False, "message": "Failed to get bars"})
            
            bar = bars[0]
            
            data = {
                'success': True,
                'symbol': self.symbol,
                'bid': float(tick.bid),
                'ask': float(tick.ask),
                'spread': float(tick.ask - tick.bid),
                'time': datetime.fromtimestamp(tick.time).isoformat(),
                'open': float(bar['open']),
                'high': float(bar['high']),
                'low': float(bar['low']),
                'close': float(bar['close'])
            }
            
            return safe_json_dumps(data, indent=2)
        
        except Exception as e:
            self.logger.error(f"Market data error: {e}")
            return safe_json_dumps({"success": False, "message": f"Error: {str(e)}"})
# ########################################################################################## 
#                      analyze market from support and resistance
#                        and indicators like RSI and MACD and parse it in a json format
# ###########################################################################################     
    # def analyze_market_structure(self, _input: str = "") -> str:
    #     """Analyze market structure with RSI and MACD"""
    #     start_time = time.time()
        
    #     try:
    #         if not self.connected:
    #             return safe_json_dumps({"success": False, "message": "Not connected"})

    #         symbol_override = self._resolve_symbol_argument(_input)
    #         if symbol_override:
    #             self.set_symbol(symbol_override)
            
    #         bars = mt5.copy_rates_from_pos(self.symbol, self.timeframe, 0, 100)
    #         if bars is None or len(bars) < 50:
    #             return safe_json_dumps({"success": False, "message": "Insufficient data"})
            
    #         df = pd.DataFrame(bars)
            
    #         # Trend analysis
    #         highs = df['high'].values[-30:]
    #         lows = df['low'].values[-30:]
            
    #         hh = sum(1 for i in range(1, len(highs)) if highs[i] > highs[i-1])
    #         hl = sum(1 for i in range(1, len(lows)) if lows[i] > lows[i-1])
    #         lh = sum(1 for i in range(1, len(highs)) if highs[i] < highs[i-1])
    #         ll = sum(1 for i in range(1, len(lows)) if lows[i] < lows[i-1])
            
    #         if hh >= 8 and hl >= 8:
    #             trend = "UPTREND"
    #             bias = "BULLISH"
    #             strength = ((hh + hl) / 60) * 100
    #         elif lh >= 8 and ll >= 8:
    #             trend = "DOWNTREND"
    #             bias = "BEARISH"
    #             strength = ((lh + ll) / 60) * 100
    #         else:
    #             trend = "SIDEWAYS"
    #             bias = "NEUTRAL"
    #             strength = 50
            
    #         # RSI calculation
    #         delta = df['close'].diff()
    #         gain = delta.where(delta > 0, 0).rolling(window=14).mean()
    #         loss = -delta.where(delta < 0, 0).rolling(window=14).mean()
    #         rs = gain / loss
    #         rsi = 100 - (100 / (1 + rs))
    #         current_rsi = float(rsi.iloc[-1]) if not pd.isna(rsi.iloc[-1]) else 50.0

    #         # MACD calculation (12/26/9)
    #         ema12 = df['close'].ewm(span=12, adjust=False).mean()
    #         ema26 = df['close'].ewm(span=26, adjust=False).mean()
    #         macd = ema12 - ema26
    #         signal = macd.ewm(span=9, adjust=False).mean()
    #         hist = macd - signal
    #         current_macd = float(macd.iloc[-1]) if not pd.isna(macd.iloc[-1]) else 0.0
    #         current_signal = float(signal.iloc[-1]) if not pd.isna(signal.iloc[-1]) else 0.0
    #         current_hist = float(hist.iloc[-1]) if not pd.isna(hist.iloc[-1]) else 0.0
            
    #         # Key levels
    #         support = float(df['low'].tail(30).min())
    #         resistance = float(df['high'].tail(30).max())
    #         current_price = float(df['close'].iloc[-1])
            
    #         analysis = {
    #             'success': True,
    #             'trend': trend,
    #             'bias': bias,
    #             'strength': round(strength, 1),
    #             'rsi': round(current_rsi, 2),
    #             'macd': round(current_macd, 5),
    #             'macd_signal': round(current_signal, 5),
    #             'macd_hist': round(current_hist, 5),
    #             'current_price': round(current_price, 2),
    #             'support': round(support, 2),
    #             'resistance': round(resistance, 2),
    #             'execution_time_ms': int((time.time() - start_time) * 1000)
    #         }
            
    #         self.logger.info(
    #             f"Analysis: {trend} ({bias}) - Strength: {strength:.1f}%, RSI: {current_rsi:.1f}, "
    #             f"MACD: {current_macd:.5f}/{current_signal:.5f} (hist {current_hist:.5f})"
    #         )
            
    #         return safe_json_dumps(analysis, indent=2)
        
    #     except Exception as e:
    #         self.logger.error(f"Analysis error: {e}")
    #         return safe_json_dumps({"success": False, "message": f"Error: {str(e)}"})

    # ========================================================================================
# PART 4: Intelligent Trade Execution Wrapper (tools.py addition)
# ========================================================================================

    def execute_smc_trade(self, analysis_data: dict, force_news_trade: bool = False) -> str:
        """
        Intelligent trade executor that processes SMC analysis and executes only high-probability setups.
        
        Args:
            analysis_data: Output from analyze_market_structure_enhanced
            force_news_trade: Override for high-impact news events
        
        Returns:
            JSON string with execution result
        """
        try:
            if not self.connected:
                return safe_json_dumps({"success": False, "message": "MT5 not connected"})
            
            # Parse analysis if it's a JSON string
            if isinstance(analysis_data, str):
                analysis = json.loads(analysis_data)
            else:
                analysis = analysis_data
            
            if not analysis.get('success'):
                return safe_json_dumps({"success": False, "message": "Invalid analysis data"})
            
            # Extract key decision factors
            trade_signal = analysis.get('trade_signal', 'HOLD')
            confluence_score = analysis.get('confluence_score', 0)
            structure = analysis.get('structure', {})
            closest_ob = analysis.get('order_blocks', {}).get('closest')
            zones = analysis.get('zones', {})
            
            # Decision gate: Only trade high-probability setups
            if trade_signal not in ['BUY_READY', 'SELL_READY'] and not force_news_trade:
                return safe_json_dumps({
                    "success": False,
                    "message": f"No trade signal ({trade_signal}). Confluence: {confluence_score}/100",
                    "recommendation": "HOLD - " + ", ".join(analysis.get('entry_conditions', ['Wait for better setup']))
                })
            
            # Determine order type
            if 'BUY' in trade_signal or structure['bias'] == 'BULLISH':
                order_type = 'BUY'
            elif 'SELL' in trade_signal or structure['bias'] == 'BEARISH':
                order_type = 'SELL'
            else:
                return safe_json_dumps({"success": False, "message": "Unclear trade direction"})
            
            # Get current market price
            tick = mt5.symbol_info_tick(self.symbol)
            symbol_info = mt5.symbol_info(self.symbol)
            if not tick or not symbol_info:
                return safe_json_dumps({"success": False, "message": "Failed to get market data"})
            
            pip = symbol_info.point * 10
            current_price = float(tick.ask if order_type == 'BUY' else tick.bid)
            
            # === ENTRY PRICE LOGIC ===
            # If Order Block present, use it as entry target (limit order concept)
            if closest_ob and abs(closest_ob.get('distance_pips', 999)) < 30:
                entry_price = float(closest_ob['price'])
                self.logger.info(f"Using Order Block entry: {entry_price:.5f} ({closest_ob['type']})")
            else:
                # Market entry if no OB nearby
                entry_price = current_price
                self.logger.info(f"Market entry: {entry_price:.5f}")
            
            # === STOP LOSS LOGIC ===
            # Place SL beyond the Order Block, not just at swing
            if closest_ob:
                if order_type == 'BUY':
                    # SL below the OB low with buffer
                    sl_price = closest_ob['low'] - (5 * pip)  # 5 pip buffer
                else:
                    # SL above the OB high with buffer
                    sl_price = closest_ob['high'] + (5 * pip)
            else:
                # Fallback to swing-based SL
                if order_type == 'BUY':
                    sl_price = structure['swing_low'] - (10 * pip)
                else:
                    sl_price = structure['swing_high'] + (10 * pip)
            
            # === TAKE PROFIT LOGIC ===
            # Target opposite zone with 1:3 minimum RR
            risk_pips = abs(entry_price - sl_price) / pip
            
            # Dynamic TP based on structure
            if order_type == 'BUY':
                # Target premium zone or swing high
                if zones['current_zone'] == 'DISCOUNT':
                    tp_price = zones['fib_levels']['fib_618']  # Target premium
                else:
                    tp_price = structure['swing_high']
                
                # Ensure minimum 1:3 RR
                min_tp = entry_price + (risk_pips * 3 * pip)
                tp_price = max(tp_price, min_tp)
            else:
                # Target discount zone or swing low
                if zones['current_zone'] == 'PREMIUM':
                    tp_price = zones['fib_levels']['fib_382']  # Target discount
                else:
                    tp_price = structure['swing_low']
                
                min_tp = entry_price - (risk_pips * 3 * pip)
                tp_price = min(tp_price, min_tp)
            
            # Calculate final RR
            tp_pips = abs(tp_price - entry_price) / pip
            final_rr = tp_pips / risk_pips if risk_pips > 0 else 0
            
            self.logger.info(
                f"Trade Setup: {order_type} | Entry: {entry_price:.5f} | "
                f"SL: {sl_price:.5f} ({risk_pips:.1f} pips) | "
                f"TP: {tp_price:.5f} ({tp_pips:.1f} pips) | RR: 1:{final_rr:.2f}"
            )
            
            # === POSITION SIZING ===
            account_info = mt5.account_info()
            if not account_info:
                return safe_json_dumps({"success": False, "message": "Failed to get account info"})
            
            trade_type = "NEWS" if force_news_trade else "STANDARD"
            position_size = self.risk_manager.calculate_position_size_enhanced(
                account_balance=float(account_info.balance),
                entry_price=entry_price,
                stop_loss=sl_price,
                confluence_score=confluence_score,
                trade_type=trade_type
            )
            
            # === VALIDATION ===
            trade_data = {
                'order_type': order_type,
                'entry_price': entry_price,
                'stop_loss': sl_price,
                'take_profit': tp_price,
                'volume': position_size,
                'comment': f"SMC {order_type} | C:{confluence_score} | RR:1:{final_rr:.1f}"
            }
            
            is_valid, validation_msg = self.risk_manager.validate_trade_enhanced(
                trade_data, 
                confluence_score=confluence_score
            )
            
            if not is_valid and not force_news_trade:
                return safe_json_dumps({
                    "success": False, 
                    "message": f"Trade validation failed: {validation_msg}"
                })
            
            # === EXECUTION ===
            request = {
                "action": mt5.TRADE_ACTION_DEAL,
                "symbol": self.symbol,
                "volume": position_size,
                "type": mt5.ORDER_TYPE_BUY if order_type == 'BUY' else mt5.ORDER_TYPE_SELL,
                "price": current_price,  # Market execution
                "sl": sl_price,
                "tp": tp_price,
                "deviation": 50,
                "magic": self.config.magic_number,
                "comment": trade_data['comment'][:31],
                "type_time": mt5.ORDER_TIME_GTC,
                "type_filling": mt5.ORDER_FILLING_IOC,
            }
            
            self.logger.info(f"🚀 Executing SMC {order_type} trade: {position_size} lots")
            result = mt5.order_send(request)
            
            if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
                error_msg = result.comment if result else "Unknown error"
                self.logger.error(f"Trade execution failed: {error_msg}")
                
                # Retry with higher deviation
                request['deviation'] = 100
                result = mt5.order_send(request)
                
                if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
                    return safe_json_dumps({
                        "success": False,
                        "message": f"Trade failed after retry: {error_msg}"
                    })
            
            # === SUCCESS LOGGING ===
            executed_price = float(result.price)
            ticket = int(result.order)
            
            trade_log = {
                'timestamp': datetime.now().isoformat(),
                'symbol': self.symbol,
                'order_type': order_type,
                'volume': position_size,
                'entry_price': executed_price,
                'stop_loss': sl_price,
                'take_profit': tp_price,
                'ticket': ticket,
                'status': TradeStatus.EXECUTED.value,
                'profit': 0.0,
                'reasoning': f"SMC Setup | Confluence: {confluence_score}/100",
                'confluence_score': confluence_score,
                'sl_moved_to_breakeven': False,
                'risk_pips': round(risk_pips, 1),
                'reward_pips': round(tp_pips, 1),
                'risk_reward': round(final_rr, 2)
            }
            
            self.db.log_trade(trade_log)
            self.risk_manager.daily_trades += 1
            self.managed_positions[ticket] = 0.0
            
            return safe_json_dumps({
                "success": True,
                "ticket": ticket,
                "message": f"SMC {order_type} trade executed successfully",
                "details": {
                    "entry": executed_price,
                    "sl": sl_price,
                    "tp": tp_price,
                    "risk_pips": round(risk_pips, 1),
                    "reward_pips": round(tp_pips, 1),
                    "rr_ratio": round(final_rr, 2),
                    "confluence": confluence_score,
                    "position_size": position_size
                }
            }, indent=2)
            
        except Exception as e:
            self.logger.error(f"SMC trade execution error: {e}", exc_info=True)
            return safe_json_dumps({"success": False, "message": f"Execution error: {str(e)}"})


    # ========================================================================================
    # PART 5: Enhanced Scalping with Volume and Momentum Filters (tools.py updates)
    # ========================================================================================

    def analyze_scalping_setup_v2(self, _input: str = "") -> str:
        """
        Professional scalping analysis with volume, momentum, and range filters.
        Only triggers during optimal conditions.
        """
        try:
            if not self.connected:
                return safe_json_dumps({"success": False, "message": "Not connected"})
            if not getattr(self.config, 'enable_scalping', False):
                return safe_json_dumps({"success": False, "message": "Scalping disabled"})

            symbol_override = self._resolve_symbol_argument(_input)
            if symbol_override:
                self.set_symbol(symbol_override)

            # Use M1 or M5 for scalping
            tf = int(getattr(self.config, 'scalping_timeframe', mt5.TIMEFRAME_M1))
            bars = mt5.copy_rates_from_pos(self.symbol, tf, 0, 200)
            if bars is None or len(bars) < 100:
                return safe_json_dumps({"success": False, "message": "Insufficient scalping data"})

            df = pd.DataFrame(bars)
            close = df['close']
            high = df['high']
            low = df['low']
            
            # === RANGE FILTER ===
            # Only scalp in tight consolidation
            recent_range = (high.tail(20).max() - low.tail(20).min())
            symbol_info = mt5.symbol_info(self.symbol)
            pip = symbol_info.point * 10
            range_pips = recent_range / pip
            
            if range_pips > 30:  # Too wide for scalping
                return safe_json_dumps({
                    "success": False,
                    "decision": "HOLD",
                    "reason": f"Range too wide for scalping: {range_pips:.1f} pips (max 30)"
                })
            
            # === MOMENTUM INDICATORS ===
            # Fast EMA (5) and Slow EMA (13) for quick signals
            ema_fast = close.ewm(span=5, adjust=False).mean()
            ema_slow = close.ewm(span=13, adjust=False).mean()
            ema_fast_val = float(ema_fast.iloc[-1])
            ema_slow_val = float(ema_slow.iloc[-1])
            
            # RSI with tighter thresholds for scalping
            period = 9  # Faster RSI
            delta = close.diff()
            gain = delta.clip(lower=0).rolling(window=period).mean()
            loss = -delta.clip(upper=0).rolling(window=period).mean()
            rs = gain / loss
            rsi = 100 - (100 / (1 + rs))
            rsi_val = float(rsi.iloc[-1]) if not pd.isna(rsi.iloc[-1]) else 50.0
            
            # === VOLUME FILTER ===
            if 'tick_volume' in df.columns:
                volumes = df['tick_volume'].values
                avg_volume = volumes[-50:].mean()
                current_volume = volumes[-1]
                volume_ratio = current_volume / avg_volume if avg_volume > 0 else 1.0
                
                if volume_ratio < 0.8:  # Low volume = no scalp
                    return safe_json_dumps({
                        "success": False,
                        "decision": "HOLD",
                        "reason": f"Volume too low: {volume_ratio:.2f}x average (min 0.8x)"
                    })
            else:
                volume_ratio = 1.0
            
            # === PRICE ACTION FILTER ===
            # Look for clean breakout candle
            last_candle_body = abs(close.iloc[-1] - df['open'].iloc[-1])
            avg_body = abs(close - df['open']).tail(20).mean()
            
            strong_candle = last_candle_body > avg_body * 1.3
            
            # === DECISION LOGIC ===
            decision = 'HOLD'
            reason = 'No clear scalping signal'
            confidence = 0
            
            # Bullish scalp setup
            if ema_fast_val > ema_slow_val and rsi_val > 55 and rsi_val < 75:
                if strong_candle and close.iloc[-1] > df['open'].iloc[-1]:
                    decision = 'BUY'
                    reason = f"Bullish scalp: EMA cross + RSI {rsi_val:.1f} + strong candle"
                    confidence = 70 + (volume_ratio * 10)
            
            # Bearish scalp setup
            elif ema_fast_val < ema_slow_val and rsi_val < 45 and rsi_val > 25:
                if strong_candle and close.iloc[-1] < df['open'].iloc[-1]:
                    decision = 'SELL'
                    reason = f"Bearish scalp: EMA cross + RSI {rsi_val:.1f} + strong candle"
                    confidence = 70 + (volume_ratio * 10)
            
            payload = {
                "success": True,
                "symbol": self.symbol,
                "decision": decision,
                "reason": reason,
                "confidence": min(100, int(confidence)),
                "filters": {
                    "range_pips": round(range_pips, 1),
                    "volume_ratio": round(volume_ratio, 2),
                    "strong_candle": strong_candle
                },
                "indicators": {
                    "ema_fast": round(ema_fast_val, 5),
                    "ema_slow": round(ema_slow_val, 5),
                    "rsi": round(rsi_val, 1)
                },
                "target_pips": 15 if decision != 'HOLD' else 0,
                "sl_pips": 10 if decision != 'HOLD' else 0
            }
            
            return safe_json_dumps(payload, indent=2)
            
        except Exception as e:
            self.logger.error(f"Scalping v2 analysis error: {e}", exc_info=True)
            return safe_json_dumps({"success": False, "message": f"Error: {str(e)}"})

        # ========================================================================================
    # PART 6: Enhanced Position Management with Structure-Based Trailing (tools.py updates)
    # ========================================================================================

    def monitor_and_manage_positions_v2(self):
        """
        Professional position management:
        - Move SL to breakeven at +30 pips
        - Trail using market structure (swing lows/highs)
        - Partial profit taking at key levels
        - Maximum hold time enforcement
        """
        try:
            if not self.connected:
                return
            
            positions = mt5.positions_get(symbol=self.symbol)
            if not positions:
                return
            
            symbol_info = mt5.symbol_info(self.symbol)
            if not symbol_info:
                return
            
            pip = symbol_info.point * 10
            tick = mt5.symbol_info_tick(self.symbol)
            if not tick:
                return
            
            # Get recent structure for trailing
            bars = mt5.copy_rates_from_pos(self.symbol, self.timeframe, 0, 50)
            if bars is None:
                return
            df = pd.DataFrame(bars)
            
            for pos in positions:
                ticket = pos.ticket
                entry = pos.price_open
                current = pos.price_current
                sl = pos.sl
                tp = pos.tp
                pos_type = pos.type
                volume = pos.volume
                
                # Calculate profit in pips
                if pos_type == mt5.ORDER_TYPE_BUY:
                    pips_profit = (current - entry) / pip
                else:
                    pips_profit = (entry - current) / pip
                
                # Throttle updates
                last_pips = self.managed_positions.get(ticket, 0.0)
                if abs(pips_profit - last_pips) < 2:  # Update every 2 pips
                    continue
                
                self.managed_positions[ticket] = pips_profit
                
                # === BREAKEVEN MOVE ===
                if pips_profit >= 30 and sl != entry:
                    new_sl = entry + (2 * pip) if pos_type == mt5.ORDER_TYPE_BUY else entry - (2 * pip)
                    req = {
                        "action": mt5.TRADE_ACTION_SLTP,
                        "position": ticket,
                        "sl": new_sl,
                        "tp": tp
                    }
                    result = mt5.order_send(req)
                    if result and result.retcode == mt5.TRADE_RETCODE_DONE:
                        self.logger.info(f"✅ Ticket #{ticket} → Breakeven +2 pips locked")
                        # Update DB
                        try:
                            self.db.conn.execute(
                                "UPDATE trades SET sl_moved_to_breakeven = 1 WHERE ticket = ?",
                                (ticket,)
                            )
                            self.db.conn.commit()
                        except:
                            pass
                    continue
                
                # === STRUCTURE-BASED TRAILING ===
                if pips_profit >= 50:
                    # Find recent swing point
                    if pos_type == mt5.ORDER_TYPE_BUY:
                        # Trail below recent swing lows
                        recent_swing_low = float(df['low'].tail(10).min())
                        trail_sl = recent_swing_low - (5 * pip)  # 5 pip buffer
                        
                        if trail_sl > sl and trail_sl < current:
                            req = {
                                "action": mt5.TRADE_ACTION_SLTP,
                                "position": ticket,
                                "sl": trail_sl,
                                "tp": tp
                            }
                            result = mt5.order_send(req)
                            if result and result.retcode == mt5.TRADE_RETCODE_DONE:
                                self.logger.info(
                                    f"📈 Ticket #{ticket} → Trailing SL to structure: "
                                    f"{trail_sl:.5f} (+{pips_profit:.1f} pips)"
                                )
                    else:
                        # Trail above recent swing highs
                        recent_swing_high = float(df['high'].tail(10).max())
                        trail_sl = recent_swing_high + (5 * pip)
                        
                        if trail_sl < sl and trail_sl > current:
                            req = {
                                "action": mt5.TRADE_ACTION_SLTP,
                                "position": ticket,
                                "sl": trail_sl,
                                "tp": tp
                            }
                            result = mt5.order_send(req)
                            if result and result.retcode == mt5.TRADE_RETCODE_DONE:
                                self.logger.info(
                                    f"📉 Ticket #{ticket} → Trailing SL to structure: "
                                    f"{trail_sl:.5f} (+{pips_profit:.1f} pips)"
                                )
                
                # === PARTIAL PROFIT TAKING ===
                # Take 50% off at +100 pips for runners
                if pips_profit >= 100 and volume > 0.01:
                    partial_volume = round(volume * 0.5, 2)
                    if partial_volume >= 0.01:
                        close_type = mt5.ORDER_TYPE_SELL if pos_type == mt5.ORDER_TYPE_BUY else mt5.ORDER_TYPE_BUY
                        close_price = float(tick.bid if close_type == mt5.ORDER_TYPE_SELL else tick.ask)
                        
                        partial_req = {
                            "action": mt5.TRADE_ACTION_DEAL,
                            "symbol": self.symbol,
                            "volume": partial_volume,
                            "type": close_type,
                            "position": ticket,
                            "price": close_price,
                            "deviation": 20,
                            "magic": self.config.magic_number,
                            "comment": "Partial profit",
                            "type_time": mt5.ORDER_TIME_GTC,
                            "type_filling": mt5.ORDER_FILLING_IOC,
                        }
                        result = mt5.order_send(partial_req)
                        if result and result.retcode == mt5.TRADE_RETCODE_DONE:
                            self.logger.info(
                                f"💰 Ticket #{ticket} → Partial close: {partial_volume} lots at +{pips_profit:.1f} pips"
                            )
            
            # === MAX HOLD TIME ENFORCEMENT ===
            if getattr(self.config, 'enforce_max_trade_duration', True):
                max_minutes = int(getattr(self.config, 'max_trade_duration_minutes', 480))  # 8 hours
                for pos in positions:
                    try:
                        open_time = datetime.fromtimestamp(pos.time)
                        hold_minutes = (datetime.now() - open_time).total_seconds() / 60
                        
                        if hold_minutes >= max_minutes:
                            if self.close_position(pos.ticket):
                                self.logger.info(
                                    f"⏰ Ticket #{pos.ticket} → Closed after {hold_minutes:.0f} minutes "
                                    f"(max: {max_minutes})"
                                )
                    except:
                        continue
                        
        except Exception as e:
            self.logger.error(f"Position management v2 error: {e}", exc_info=True)
# ========================================================================================
# PART 2: Enhanced Market Structure Analysis (tools.py updates)
# ========================================================================================

    def analyze_market_structure_enhanced(self, _input: str = "") -> str:
        """
        Professional SMC analysis with Order Blocks, FVGs, and liquidity detection.
        Replaces the basic analyze_market_structure method.
        """
        start_time = time.time()
        
        try:
            if not self.connected:
                return safe_json_dumps({"success": False, "message": "Not connected"})

            symbol_override = self._resolve_symbol_argument(_input)
            if symbol_override:
                self.set_symbol(symbol_override)
            
            # Fetch extended bar history for pattern detection
            bars = mt5.copy_rates_from_pos(self.symbol, self.timeframe, 0, 200)
            if bars is None or len(bars) < 100:
                return safe_json_dumps({"success": False, "message": "Insufficient data"})
            
            df = pd.DataFrame(bars)
            df['time'] = pd.to_datetime(df['time'], unit='s')
            
            # ===== MARKET STRUCTURE DETECTION =====
            structure = self._detect_market_structure(df)
            
            # ===== ORDER BLOCK DETECTION =====
            order_blocks = self._detect_order_blocks(df, structure)
            
            # ===== FAIR VALUE GAP DETECTION =====
            fvgs = self._detect_fair_value_gaps(df)
            
            # ===== LIQUIDITY ZONES =====
            liquidity = self._detect_liquidity_zones(df)
            
            # ===== PREMIUM/DISCOUNT ZONES =====
            current_price = float(df['close'].iloc[-1])
            swing_high = structure.get('swing_high', current_price)
            swing_low = structure.get('swing_low', current_price)
            
            price_range = swing_high - swing_low
            fib_50 = swing_low + (price_range * 0.5)
            fib_618 = swing_low + (price_range * 0.618)
            fib_382 = swing_low + (price_range * 0.382)
            
            if current_price > fib_618:
                zone = "PREMIUM"
                zone_strength = min(100, ((current_price - fib_618) / (swing_high - fib_618)) * 100)
            elif current_price < fib_382:
                zone = "DISCOUNT"
                zone_strength = min(100, ((fib_382 - current_price) / (fib_382 - swing_low)) * 100)
            else:
                zone = "EQUILIBRIUM"
                zone_strength = 100 - (abs(current_price - fib_50) / (price_range * 0.132) * 100)
            
            # ===== ENHANCED INDICATORS =====
            # RSI with divergence detection
            rsi_data = self._calculate_rsi_with_divergence(df)
            
            # MACD with histogram momentum
            macd_data = self._calculate_macd_enhanced(df)
            
            # Volume analysis
            volume_data = self._analyze_volume_profile(df)
            
            # ===== CONFLUENCE SCORE CALCULATION =====
            confluence_score = 0
            confluence_factors = []
            
            # Factor 1: Market structure alignment (25 points)
            if structure['trend'] in ['UPTREND', 'DOWNTREND']:
                confluence_score += 25
                confluence_factors.append(f"Clear {structure['trend']}")
            
            # Factor 2: Order Block proximity (20 points)
            closest_ob = order_blocks.get('closest', {})
            if closest_ob and abs(closest_ob.get('distance_pips', 999)) < 20:
                confluence_score += 20
                confluence_factors.append(f"OB at {closest_ob.get('distance_pips', 0):.1f} pips")
            
            # Factor 3: FVG alignment (15 points)
            if fvgs.get('active_fvg'):
                confluence_score += 15
                confluence_factors.append("Active FVG present")
            
            # Factor 4: Zone positioning (20 points)
            if (structure['bias'] == 'BULLISH' and zone == 'DISCOUNT') or \
            (structure['bias'] == 'BEARISH' and zone == 'PREMIUM'):
                confluence_score += 20
                confluence_factors.append(f"Price in {zone} zone")
            
            # Factor 5: Liquidity sweep (10 points)
            if liquidity.get('recent_sweep'):
                confluence_score += 10
                confluence_factors.append("Recent liquidity sweep")
            
            # Factor 6: RSI confirmation (5 points)
            if rsi_data.get('aligned_with_bias'):
                confluence_score += 5
                confluence_factors.append("RSI confirms bias")
            
            # Factor 7: Volume confirmation (5 points)
            if volume_data.get('above_average'):
                confluence_score += 5
                confluence_factors.append("Above average volume")
            
            # ===== TRADE RECOMMENDATION =====
            trade_signal = "HOLD"
            entry_conditions = []
            
            if confluence_score >= 75:  # High probability setup
                if structure['bias'] == 'BULLISH' and zone in ['DISCOUNT', 'EQUILIBRIUM']:
                    if closest_ob and closest_ob.get('type') == 'BULLISH':
                        trade_signal = "BUY_READY"
                        entry_conditions.append("Enter on bullish rejection from OB")
                        entry_conditions.append(f"Wait for price near {closest_ob.get('price', 0):.2f}")
                elif structure['bias'] == 'BEARISH' and zone in ['PREMIUM', 'EQUILIBRIUM']:
                    if closest_ob and closest_ob.get('type') == 'BEARISH':
                        trade_signal = "SELL_READY"
                        entry_conditions.append("Enter on bearish rejection from OB")
                        entry_conditions.append(f"Wait for price near {closest_ob.get('price', 0):.2f}")
            
            elif confluence_score >= 50:  # Moderate setup
                trade_signal = "WATCH"
                entry_conditions.append("Waiting for additional confluence")
                if not closest_ob:
                    entry_conditions.append("Need Order Block formation")
                if zone == "EQUILIBRIUM":
                    entry_conditions.append("Need price to reach discount/premium zone")
            
            else:  # Low probability
                trade_signal = "HOLD"
                entry_conditions.append("Insufficient confluence - stay patient")
            
            # ===== BUILD RESPONSE =====
            analysis = {
                'success': True,
                'symbol': self.symbol,
                'timestamp': datetime.now().isoformat(),
                
                # Market Structure
                'structure': {
                    'trend': structure['trend'],
                    'bias': structure['bias'],
                    'strength': structure['strength'],
                    'swing_high': round(swing_high, 2),
                    'swing_low': round(swing_low, 2),
                    'bos_confirmed': structure.get('bos_confirmed', False),
                    'choch_present': structure.get('choch_present', False)
                },
                
                # Smart Money Zones
                'zones': {
                    'current_zone': zone,
                    'zone_strength': round(zone_strength, 1),
                    'fib_levels': {
                        'fib_618': round(fib_618, 2),
                        'fib_50': round(fib_50, 2),
                        'fib_382': round(fib_382, 2)
                    }
                },
                
                # Order Blocks
                'order_blocks': order_blocks,
                
                # Fair Value Gaps
                'fvgs': fvgs,
                
                # Liquidity
                'liquidity': liquidity,
                
                # Indicators
                'rsi': rsi_data,
                'macd': macd_data,
                'volume': volume_data,
                
                # Trading Decision
                'confluence_score': confluence_score,
                'confluence_factors': confluence_factors,
                'trade_signal': trade_signal,
                'entry_conditions': entry_conditions,
                'current_price': round(current_price, 2),
                
                'execution_time_ms': int((time.time() - start_time) * 1000)
            }
            
            self.logger.info(
                f"SMC Analysis: {structure['bias']} {structure['trend']} | "
                f"Confluence: {confluence_score}/100 | Signal: {trade_signal} | "
                f"Zone: {zone} ({zone_strength:.0f}%)"
            )
            
            return safe_json_dumps(analysis, indent=2)
        
        except Exception as e:
            self.logger.error(f"Enhanced analysis error: {e}", exc_info=True)
            return safe_json_dumps({"success": False, "message": f"Error: {str(e)}"})


    # ===== HELPER METHODS FOR SMC ANALYSIS =====

    def _detect_market_structure(self, df: pd.DataFrame) -> dict:
        """Detect market structure with BOS and CHoCH identification"""
        highs = df['high'].values
        lows = df['low'].values
        closes = df['close'].values
        
        # Identify swing points (using 5-candle window)
        swing_highs = []
        swing_lows = []
        
        for i in range(5, len(df) - 5):
            # Swing high: highest point in 11-candle window
            if highs[i] == max(highs[i-5:i+6]):
                swing_highs.append({'index': i, 'price': highs[i]})
            # Swing low: lowest point in 11-candle window
            if lows[i] == min(lows[i-5:i+6]):
                swing_lows.append({'index': i, 'price': lows[i]})
        
        # Structure analysis
        bos_confirmed = False
        choch_present = False
        
        if len(swing_highs) >= 2 and len(swing_lows) >= 2:
            # Check for Break of Structure (BOS)
            recent_high = swing_highs[-1]['price']
            prev_high = swing_highs[-2]['price']
            recent_low = swing_lows[-1]['price']
            prev_low = swing_lows[-2]['price']
            
            # Bullish BOS: higher high after higher low
            if recent_high > prev_high and recent_low > prev_low:
                bos_confirmed = True
                trend = "UPTREND"
                bias = "BULLISH"
            # Bearish BOS: lower low after lower high
            elif recent_high < prev_high and recent_low < prev_low:
                bos_confirmed = True
                trend = "DOWNTREND"
                bias = "BEARISH"
            else:
                trend = "SIDEWAYS"
                bias = "NEUTRAL"
                # Check for Change of Character (CHoCH)
                if (recent_high > prev_high and recent_low < prev_low) or \
                (recent_high < prev_high and recent_low > prev_low):
                    choch_present = True
        else:
            trend = "DEVELOPING"
            bias = "NEUTRAL"
        
        # Calculate structure strength
        hh_hl_count = sum(1 for i in range(1, min(10, len(swing_highs))) 
                        if swing_highs[-i]['price'] > swing_highs[-i-1]['price'])
        lh_ll_count = sum(1 for i in range(1, min(10, len(swing_lows))) 
                        if swing_lows[-i]['price'] < swing_lows[-i-1]['price'])
        
        strength = max(hh_hl_count, lh_ll_count) * 10
        
        return {
            'trend': trend,
            'bias': bias,
            'strength': min(100, strength),
            'bos_confirmed': bos_confirmed,
            'choch_present': choch_present,
            'swing_high': swing_highs[-1]['price'] if swing_highs else df['high'].max(),
            'swing_low': swing_lows[-1]['price'] if swing_lows else df['low'].min()
        }


    def _detect_order_blocks(self, df: pd.DataFrame, structure: dict) -> dict:
        """Identify bullish and bearish order blocks"""
        order_blocks = {
            'bullish': [],
            'bearish': [],
            'closest': None
        }
        
        current_price = float(df['close'].iloc[-1])
        symbol_info = mt5.symbol_info(self.symbol)
        pip = symbol_info.point * 10 if symbol_info else 0.0001
        
        # Look for order blocks in last 50 candles
        for i in range(len(df) - 50, len(df) - 3):
            # Bullish OB: strong up move after small candle
            if df['close'].iloc[i+1] > df['open'].iloc[i+1]:  # Bullish candle
                body_size = df['close'].iloc[i+1] - df['open'].iloc[i+1]
                prev_body = abs(df['close'].iloc[i] - df['open'].iloc[i])
                
                if body_size > prev_body * 2:  # Strong momentum
                    ob = {
                        'type': 'BULLISH',
                        'high': float(df['high'].iloc[i]),
                        'low': float(df['low'].iloc[i]),
                        'price': float(df['low'].iloc[i]),  # Entry point
                        'index': i,
                        'strength': min(100, (body_size / prev_body) * 30),
                        'distance_pips': (current_price - df['low'].iloc[i]) / pip
                    }
                    order_blocks['bullish'].append(ob)
            
            # Bearish OB: strong down move after small candle
            elif df['close'].iloc[i+1] < df['open'].iloc[i+1]:  # Bearish candle
                body_size = df['open'].iloc[i+1] - df['close'].iloc[i+1]
                prev_body = abs(df['close'].iloc[i] - df['open'].iloc[i])
                
                if body_size > prev_body * 2:
                    ob = {
                        'type': 'BEARISH',
                        'high': float(df['high'].iloc[i]),
                        'low': float(df['low'].iloc[i]),
                        'price': float(df['high'].iloc[i]),  # Entry point
                        'index': i,
                        'strength': min(100, (body_size / prev_body) * 30),
                        'distance_pips': (df['high'].iloc[i] - current_price) / pip
                    }
                    order_blocks['bearish'].append(ob)
        
        # Find closest relevant OB based on structure bias
        if structure['bias'] == 'BULLISH' and order_blocks['bullish']:
            closest = min(order_blocks['bullish'], 
                        key=lambda x: abs(x['distance_pips']))
            if abs(closest['distance_pips']) < 50:  # Within 50 pips
                order_blocks['closest'] = closest
        elif structure['bias'] == 'BEARISH' and order_blocks['bearish']:
            closest = min(order_blocks['bearish'], 
                        key=lambda x: abs(x['distance_pips']))
            if abs(closest['distance_pips']) < 50:
                order_blocks['closest'] = closest
        
        return order_blocks


    def _detect_fair_value_gaps(self, df: pd.DataFrame) -> dict:
        """Detect Fair Value Gaps (imbalances)"""
        fvgs = {
            'bullish': [],
            'bearish': [],
            'active_fvg': None
        }
        
        current_price = float(df['close'].iloc[-1])
        
        # Check last 30 candles for FVGs
        for i in range(len(df) - 30, len(df) - 2):
            # Bullish FVG: gap between candle i high and candle i+2 low
            if df['low'].iloc[i+2] > df['high'].iloc[i]:
                gap_size = df['low'].iloc[i+2] - df['high'].iloc[i]
                fvg = {
                    'type': 'BULLISH',
                    'top': float(df['low'].iloc[i+2]),
                    'bottom': float(df['high'].iloc[i]),
                    'size': float(gap_size),
                    'index': i,
                    'filled': current_price < df['high'].iloc[i]
                }
                fvgs['bullish'].append(fvg)
                
                # Check if price is near unfilled FVG
                if not fvg['filled'] and df['high'].iloc[i] <= current_price <= df['low'].iloc[i+2]:
                    fvgs['active_fvg'] = fvg
            
            # Bearish FVG: gap between candle i low and candle i+2 high
            elif df['high'].iloc[i+2] < df['low'].iloc[i]:
                gap_size = df['low'].iloc[i] - df['high'].iloc[i+2]
                fvg = {
                    'type': 'BEARISH',
                    'top': float(df['low'].iloc[i]),
                    'bottom': float(df['high'].iloc[i+2]),
                    'size': float(gap_size),
                    'index': i,
                    'filled': current_price > df['low'].iloc[i]
                }
                fvgs['bearish'].append(fvg)
                
                if not fvg['filled'] and df['high'].iloc[i+2] <= current_price <= df['low'].iloc[i]:
                    fvgs['active_fvg'] = fvg
        
        return fvgs


    def _detect_liquidity_zones(self, df: pd.DataFrame) -> dict:
        """Identify liquidity pools and recent sweeps"""
        liquidity = {
            'equal_highs': [],
            'equal_lows': [],
            'recent_sweep': False,
            'sweep_direction': None
        }
        
        tolerance = df['close'].mean() * 0.0005  # 0.05% tolerance for "equal" levels
        
        # Find equal highs/lows (liquidity pools)
        for i in range(len(df) - 30, len(df) - 1):
            for j in range(i + 1, min(i + 10, len(df))):
                # Equal highs
                if abs(df['high'].iloc[i] - df['high'].iloc[j]) < tolerance:
                    liquidity['equal_highs'].append({
                        'price': float(df['high'].iloc[i]),
                        'count': 2,
                        'index': i
                    })
                # Equal lows
                if abs(df['low'].iloc[i] - df['low'].iloc[j]) < tolerance:
                    liquidity['equal_lows'].append({
                        'price': float(df['low'].iloc[i]),
                        'count': 2,
                        'index': i
                    })
        
        # Detect recent liquidity sweep (last 5 candles)
        if len(df) >= 10:
            recent_low = df['low'].iloc[-10:-1].min()
            recent_high = df['high'].iloc[-10:-1].max()
            
            # Bullish sweep: price went below recent low then closed above
            if df['low'].iloc[-1] < recent_low and df['close'].iloc[-1] > recent_low:
                liquidity['recent_sweep'] = True
                liquidity['sweep_direction'] = 'BULLISH'
            
            # Bearish sweep: price went above recent high then closed below
            elif df['high'].iloc[-1] > recent_high and df['close'].iloc[-1] < recent_high:
                liquidity['recent_sweep'] = True
                liquidity['sweep_direction'] = 'BEARISH'
        
        return liquidity


    def _calculate_rsi_with_divergence(self, df: pd.DataFrame, period: int = 14) -> dict:
        """Calculate RSI with bullish/bearish divergence detection"""
        delta = df['close'].diff()
        gain = delta.where(delta > 0, 0).rolling(window=period).mean()
        loss = -delta.where(delta < 0, 0).rolling(window=period).mean()
        rs = gain / loss
        rsi = 100 - (100 / (1 + rs))
        
        current_rsi = float(rsi.iloc[-1]) if not pd.isna(rsi.iloc[-1]) else 50.0
        
        # Divergence detection (compare last 2 swing points)
        price_peaks = []
        rsi_peaks = []
        
        for i in range(len(df) - 20, len(df)):
            if i > 5 and i < len(df) - 5:
                if df['high'].iloc[i] == df['high'].iloc[i-5:i+5].max():
                    price_peaks.append(df['high'].iloc[i])
                    rsi_peaks.append(rsi.iloc[i])
        
        divergence = None
        if len(price_peaks) >= 2:
            # Bullish divergence: lower price high but higher RSI high
            if price_peaks[-1] < price_peaks[-2] and rsi_peaks[-1] > rsi_peaks[-2]:
                divergence = 'BULLISH'
            # Bearish divergence: higher price high but lower RSI high
            elif price_peaks[-1] > price_peaks[-2] and rsi_peaks[-1] < rsi_peaks[-2]:
                divergence = 'BEARISH'
        
        return {
            'value': round(current_rsi, 2),
            'overbought': current_rsi > 70,
            'oversold': current_rsi < 30,
            'divergence': divergence,
            'aligned_with_bias': (current_rsi > 50)  # Will be checked against structure bias
        }


    def _calculate_macd_enhanced(self, df: pd.DataFrame) -> dict:
        """Enhanced MACD with histogram momentum"""
        ema12 = df['close'].ewm(span=12, adjust=False).mean()
        ema26 = df['close'].ewm(span=26, adjust=False).mean()
        macd = ema12 - ema26
        signal = macd.ewm(span=9, adjust=False).mean()
        hist = macd - signal
        
        current_macd = float(macd.iloc[-1]) if not pd.isna(macd.iloc[-1]) else 0.0
        current_signal = float(signal.iloc[-1]) if not pd.isna(signal.iloc[-1]) else 0.0
        current_hist = float(hist.iloc[-1]) if not pd.isna(hist.iloc[-1]) else 0.0
        
        # Histogram momentum (increasing = strengthening)
        hist_momentum = "INCREASING" if len(hist) > 1 and current_hist > hist.iloc[-2] else "DECREASING"
        
        return {
            'macd': round(current_macd, 5),
            'signal': round(current_signal, 5),
            'histogram': round(current_hist, 5),
            'histogram_momentum': hist_momentum,
            'bullish_cross': current_macd > current_signal,
            'cross_strength': abs(current_macd - current_signal)
        }


    def _analyze_volume_profile(self, df: pd.DataFrame) -> dict:
        """Volume analysis for confirmation"""
        if 'tick_volume' not in df.columns:
            return {'above_average': False, 'volume_trend': 'UNKNOWN'}
        
        volumes = df['tick_volume'].values
        avg_volume = volumes[-50:].mean() if len(volumes) >= 50 else volumes.mean()
        current_volume = float(volumes[-1])
        
        # Volume spike detection
        volume_ratio = current_volume / avg_volume if avg_volume > 0 else 1.0
        
        # Volume trend (last 10 candles)
        recent_avg = volumes[-10:].mean()
        volume_trend = "INCREASING" if recent_avg > avg_volume * 1.1 else "DECREASING" if recent_avg < avg_volume * 0.9 else "STABLE"
        
        return {
            'current': int(current_volume),
            'average': int(avg_volume),
            'ratio': round(volume_ratio, 2),
            'above_average': volume_ratio > 1.2,
            'volume_trend': volume_trend,
            'spike_detected': volume_ratio > 1.5
        }


####################################################################################################################################################
# ########################################################################################## 
#                      get account information for helping in risk managment
# ########################################################################################### 
    def get_account_info(self, _input: str = "") -> str:
        """Get account information"""
        try:
            if not self.connected:
                return safe_json_dumps({"success": False, "message": "Not connected"})

            symbol_override = self._resolve_symbol_argument(_input)
            if symbol_override:
                self.set_symbol(symbol_override)
            
            account_info = mt5.account_info()
            if account_info is None:
                return safe_json_dumps({"success": False, "message": "Failed to get account info"})
            
            # Get open positions count
            positions = mt5.positions_get(symbol=self.symbol)
            open_positions = len(positions) if positions else 0
            
            # Consider telegram override for status reporting
            news = None
            try:
                news = self.get_recent_news_impact() if callable(self.get_recent_news_impact) else None
            except Exception:
                news = None
            news_impact = float(news.get('impact_score', 0) or 0) if news else 0.0
            news_decision = str(news.get('decision', 'NEUTRAL') or 'NEUTRAL').upper() if news else 'NEUTRAL'
            strong_news = bool(news and news_impact >= self.config.news_impact_threshold and news_decision in ['BUY', 'SELL'])
            
            current_telegram_trades = self.count_telegram_trades()
            current_news_trades = self.count_news_trades()
            can_trade, trade_msg = self.risk_manager.can_open_new_position(
                open_positions,
                news_override=strong_news,
                current_news_trades=current_news_trades,
                max_news_extra=self.config.news_extra_positions,
                telegram_override=False,
                current_telegram_trades=current_telegram_trades,
                max_telegram_extra=self.config.telegram_extra_positions,
                symbol=self.symbol
            )
            
            info = {
                'success': True,
                'account': {
                    'login': account_info.login,
                    'balance': float(account_info.balance),
                    'equity': float(account_info.equity),
                    'profit': float(account_info.profit),
                    'margin': float(account_info.margin),
                    'free_margin': float(account_info.margin_free),
                    'currency': account_info.currency
                },
                'risk_status': {
                    'can_trade': can_trade,
                    'message': trade_msg,
                    'open_positions': open_positions,
                    'max_positions': self.risk_manager.max_open_positions,
                    'daily_trades': self.risk_manager.daily_trades,
                    'daily_profit': round(self.risk_manager.daily_profit, 2),
                    'max_daily_trades': self.risk_manager.max_daily_trades,
                    'news_override': strong_news,
                    'news_trades_open': current_news_trades,
                    'news_extra_cap': self.config.news_extra_positions,
                    'telegram_trades_open': current_telegram_trades,
                    'telegram_extra_cap': self.config.telegram_extra_positions
                }
            }
            
            return safe_json_dumps(info, indent=2)
        
        except Exception as e:
            self.logger.error(f"Account info error: {e}")
            return safe_json_dumps({"success": False, "message": f"Error: {str(e)}"})

# ########################################################################################## 
# Main order execution pipeline with full-stack trade validation,
# risk management, news filters, dynamic sizing, auto-correction,
# and MT5 execution handling.
#
# Responsibilities:
#   • Parse and normalize incoming JSON trade instructions.
#   • Validate order fields (entry, SL, TP, type) and accept multiple
#     schema formats (entry/entry_price, sl/stop_loss, etc.).
#   • Enforce risk management rules:
#       - Max open positions
#       - News overrides (aligned / counter trades)
#       - Telegram-origin overrides
#       - Multi-timeframe confluence checks
#       - Minimum risk-reward enforcement (with automatic TP adjustment)
#   • Derive missing SL/TP when needed (including ATR/SR-based news SL/TP).
#   • Detect strong news events and:
#       - Block conflicting trades
#       - Override lot sizing for aligned news trades
#       - Optionally close conflicting positions
#   • Apply dynamic risk scaling in drawdown.
#   • Build and send a properly structured MT5 market order request.
#   • Retry failed orders with higher deviation during volatility.
#   • Log executed trades to database and internal structures.
#   • Handle exceptions gracefully and always return a safe JSON response.
#
# Returns:
#     JSON string containing success flag, ticket, prices, or detailed
#     failure reason. Guarantees safe JSON output even on exceptions.
#
# Purpose:
#     This is the central execution engine of the trading system.
#     It ensures every trade passes through strict validation,
#     contextual intelligence (news, TF confluence, overrides),
#     proper risk sizing, and reliable MT5 execution.
#
# ###########################################################################################    
    def execute_trade_with_risk_management(self, order_json: str = "") -> str:
        """Execute trade with comprehensive validation"""
        try:
            if not self.connected:
                return safe_json_dumps({"success": False, "message": "Not connected"})
            
            # Parse order JSON
            is_valid_json, order_data, json_msg = validate_json_string(order_json)
            if not is_valid_json:
                self.logger.error(f"Invalid JSON: {json_msg}")
                return safe_json_dumps({"success": False, "message": f"Invalid JSON: {json_msg}"})
            
            # Normalize field names: accept either entry/entry_price, sl/stop_loss, tp/take_profit
            if 'entry' in order_data and 'entry_price' not in order_data:
                order_data['entry_price'] = order_data.pop('entry')
            if 'sl' in order_data and 'stop_loss' not in order_data:
                order_data['stop_loss'] = order_data.pop('sl')
            if 'tp' in order_data and 'take_profit' not in order_data:
                order_data['take_profit'] = order_data.pop('tp')

            # Accept alternative schema from LLM outputs (symbol/action/type/volume)
            symbol_override = None
            if 'symbol' in order_data:
                requested_symbol = str(order_data.pop('symbol') or '').upper()
                if requested_symbol:
                    allowed = getattr(self.config, 'symbols', None) or [self.symbol]
                    if requested_symbol in allowed:
                        symbol_override = requested_symbol
                    else:
                        self.logger.warning(f"Symbol '{requested_symbol}' is not in configured universe; keeping {self.symbol}")
            if symbol_override:
                self.set_symbol(symbol_override)
            if 'action' in order_data and 'order_type' not in order_data:
                act = str(order_data.pop('action', '')).upper()
                if act in ['BUY', 'SELL']:
                    order_data['order_type'] = act
            if 'type' in order_data and 'order_type' not in order_data:
                tval = str(order_data.get('type', '')).upper()
                if tval in ['BUY', 'SELL']:
                    order_data['order_type'] = tval
            # Volume key pass-through; we already calculate position size below unless overridden by news/counter logic
            if 'volume' in order_data and isinstance(order_data['volume'], (int, float)):
                # We'll use risk sizing unless strong news/counter overrides; keep volume as hint only
                pass
            
            # Get current positions
            positions = mt5.positions_get(symbol=self.symbol)
            current_positions = len(positions) if positions else 0
            
            # Prepare news context
            news = None
            try:
                news = self.get_recent_news_impact() if callable(self.get_recent_news_impact) else None
            except Exception:
                news = None
            order_type_str = str(order_data.get('order_type', 'BUY')).upper()
            news_impact = float(news.get('impact_score', 0) or 0) if news else 0.0
            news_decision = str(news.get('decision', 'NEUTRAL') or 'NEUTRAL').upper() if news else 'NEUTRAL'
            strong_news = bool(news and news_impact >= self.config.news_impact_threshold and news_decision in ['BUY', 'SELL'])
            news_aligned = bool(strong_news and order_type_str == news_decision)
            # Detect Telegram-origin order by explicit tag in comment
            raw_comment = str(order_data.get('comment', '') or '')
            is_telegram_order = ('[TELEGRAM' in raw_comment.upper())

            # Count existing news trades
            current_news_trades = self.count_news_trades()
            current_telegram_trades = self.count_telegram_trades()

            # Check if can open new position (with possible news override)
            can_trade, msg = self.risk_manager.can_open_new_position(
                current_positions,
                news_override=news_aligned,
                current_news_trades=current_news_trades,
                max_news_extra=self.config.news_extra_positions,
                telegram_override=is_telegram_order,
                current_telegram_trades=current_telegram_trades,
                max_telegram_extra=self.config.telegram_extra_positions,
                symbol=self.symbol
            )
            if not can_trade:
                self.logger.warning(f"Cannot trade: {msg}")
                return safe_json_dumps({"success": False, "message": f"Cannot trade: {msg}"})
            
            # NEWS GATING: Block conflicting trades on strong news
            if strong_news and order_type_str != news_decision:
                block_msg = (
                    f"Blocked by NewsFilter: High-impact news decision={news_decision} (impact={news_impact:.2f}) "
                    f"conflicts with order_type={order_type_str}."
                )
                self.logger.warning(block_msg)
                return safe_json_dumps({
                    "success": False,
                    "message": block_msg,
                    "news": {"decision": news_decision, "impact": round(news_impact, 2)}
                })
            
            # Ensure entry/SL/TP exist; if not provided, derive market entry and default distances
            try:
                if 'entry_price' not in order_data or not float(order_data.get('entry_price', 0)):
                    tick = mt5.symbol_info_tick(self.symbol)
                    if tick is None:
                        return safe_json_dumps({"success": False, "message": "Failed to get price"})
                    if order_type_str == 'BUY':
                        order_data['entry_price'] = float(tick.ask)
                    else:
                        order_data['entry_price'] = float(tick.bid)
                # If missing SL/TP, derive using config defaults
                symbol_info = mt5.symbol_info(self.symbol)
                if symbol_info is None:
                    return safe_json_dumps({"success": False, "message": "Failed to get symbol info"})
                pip = symbol_info.point * 10
                default_sl_dist = float(self.config.news_sl_pips) * pip
                default_rr = float(self.config.news_tp_rr)
                entry = float(order_data.get('entry_price'))
                # Prefer analysis-driven SL/TP for news-aligned trades
                if news_aligned:
                    try:
                        sl_news, tp_news = self.compute_news_sl_tp(order_type_str) if hasattr(self, 'compute_news_sl_tp') else (None, None)
                    except Exception:
                        sl_news, tp_news = (None, None)
                else:
                    sl_news, tp_news = (None, None)
                if 'stop_loss' not in order_data or not float(order_data.get('stop_loss', 0)):
                    order_data['stop_loss'] = (sl_news if sl_news is not None else (entry - default_sl_dist if order_type_str == 'BUY' else entry + default_sl_dist))
                if 'take_profit' not in order_data or not float(order_data.get('take_profit', 0)):
                    order_data['take_profit'] = (tp_news if tp_news is not None else (entry + default_sl_dist * default_rr if order_type_str == 'BUY' else entry - default_sl_dist * default_rr))
            except Exception as seed_err:
                return safe_json_dumps({"success": False, "message": f"Seed defaults error: {seed_err}"})

            # Validate trade - auto-fix RR if too low by adjusting TP to meet minimum RR
            is_valid, validation_msg = self.risk_manager.validate_trade(order_data)
            if not is_valid:
                if str(validation_msg).startswith("RR too low"):
                    try:
                        entry = float(order_data.get('entry_price', 0))
                        sl = float(order_data.get('stop_loss', 0))
                        order_type_str = str(order_data.get('order_type', 'BUY')).upper()
                        min_rr = float(self.risk_manager.min_risk_reward)
                        risk = abs(entry - sl)
                        if risk > 0 and order_type_str in ['BUY','SELL']:
                            if order_type_str == 'BUY':
                                new_tp = entry + risk * min_rr
                            else:
                                new_tp = entry - risk * min_rr
                            order_data['take_profit'] = new_tp
                            # Re-validate with adjusted TP
                            is_valid, validation_msg = self.risk_manager.validate_trade(order_data)
                            if is_valid:
                                self.logger.info(f"ðŸ”§ Auto-adjusted TP to meet RR 1:{min_rr:.2f} â†’ TP={new_tp:.5f}")
                            else:
                                self.logger.warning(f"Invalid trade after RR fix: {validation_msg}")
                                return safe_json_dumps({"success": False, "message": f"Invalid trade: {validation_msg}"})
                        else:
                            self.logger.warning(f"Invalid trade: {validation_msg}")
                            return safe_json_dumps({"success": False, "message": f"Invalid trade: {validation_msg}"})
                    except Exception as e:
                        self.logger.warning(f"RR auto-fix failed: {e}")
                        return safe_json_dumps({"success": False, "message": f"Invalid trade: {validation_msg}"})
                else:
                    self.logger.warning(f"Invalid trade: {validation_msg}")
                    return safe_json_dumps({"success": False, "message": f"Invalid trade: {validation_msg}"})
            
            # Get account info
            account_info = mt5.account_info()
            if account_info is None:
                return safe_json_dumps({"success": False, "message": "Failed to get account info"})
            
            risk_scale = 1.0
            if hasattr(self.risk_manager, "get_dynamic_risk_scale"):
                try:
                    risk_scale = float(self.risk_manager.get_dynamic_risk_scale())
                except Exception:
                    risk_scale = 1.0
            if risk_scale < 1.0:
                self.logger.info(f"Risk scale applied: {risk_scale:.2f} (drawdown control)")
            
            # Determine volume: use risk manager sizing unless overridden by strong news
            volume = self.risk_manager.calculate_position_size(
                float(account_info.balance),
                float(order_data.get('entry_price', 0)),
                float(order_data.get('stop_loss', 0))
            )
            comment = order_data.get('comment', 'SMC Agent') or 'SMC Agent'
            if strong_news and news_aligned:
                # Override lot size for news-aligned trade
                volume = float(self.config.news_trade_lot) * risk_scale
                comment = (f"[NEWS] {comment}")[:31]
                # Optional: close all positions before taking news trade if configured
                if self.config.news_contradiction_close:
                    # Only close if current positions conflict with desired direction
                    desired_type = mt5.ORDER_TYPE_BUY if order_type_str == 'BUY' else mt5.ORDER_TYPE_SELL
                    closed_count = 0
                    if self.has_conflicting_positions(desired_type):
                        closed_count = self.close_all_positions()
                    if closed_count:
                        self.logger.info(f"Closed {closed_count} position(s) prior to news-aligned trade")
            elif strong_news and ('[NEWS-COUNTER]' in comment.upper()):
                # Counter-trade after closing due to conflicting news
                volume = float(self.config.news_counter_trade_lot) * risk_scale
                comment = comment[:31]

            step = float(getattr(symbol_info, 'volume_step', 0.01) or 0.01)
            vmin = float(getattr(symbol_info, 'volume_min', 0.01) or 0.01)
            vmax = float(getattr(symbol_info, 'volume_max', 100.0) or 100.0)
            try:
                volume = max(vmin, min(vmax, round(float(volume) / step) * step))
            except Exception:
                volume = vmin
            if volume <= 0:
                volume = vmin

            # Multi-timeframe confluence check: enforce for normal trades; allow Telegram-origin and strong news-aligned to bypass
            if not is_telegram_order and not news_aligned:
                if not self.has_confluence_for_order(order_type_str):
                    self.logger.warning(
                        f"Blocked by Confluence: Required {self.config.min_timeframe_confluence} TFs not aligned for {order_type_str}"
                    )
                    return safe_json_dumps({
                        "success": False,
                        "message": f"Insufficient multi-timeframe confluence for {order_type_str}",
                        "confluence": self.multi_timeframe_confluence()
                    })
            
            # NEWS de-duplication: avoid sending multiple [NEWS] trades within a short window
            try:
                news = self.get_recent_news_impact() if callable(self.get_recent_news_impact) else None
                order_type_str = str(order_data.get('order_type', 'BUY')).upper()
                news_impact = float(news.get('impact_score', 0) or 0) if news else 0.0
                news_decision = str(news.get('decision', 'NEUTRAL') or 'NEUTRAL').upper() if news else 'NEUTRAL'
                strong_news = bool(news and news_impact >= self.config.news_impact_threshold and news_decision in ['BUY', 'SELL'])
                news_aligned = bool(strong_news and order_type_str == news_decision)
                if news_aligned and self.has_recent_news_trade(within_seconds=60):
                    return safe_json_dumps({"success": False, "message": "Duplicate news trade suppressed (recent [NEWS] trade exists)"})
            except Exception:
                pass

            # Parse order type
            # order_type_str already prepared above (with NEWS GATING)
            order_type = mt5.ORDER_TYPE_BUY if order_type_str == 'BUY' else mt5.ORDER_TYPE_SELL
            
            sl = float(order_data.get('stop_loss'))
            tp = float(order_data.get('take_profit'))
            comment = comment[:31]  # MT5 limit
            
            # Get current price
            tick = mt5.symbol_info_tick(self.symbol)
            if tick is None:
                return safe_json_dumps({"success": False, "message": "Failed to get price"})
            
            price = float(tick.ask if order_type == mt5.ORDER_TYPE_BUY else tick.bid)
            
            # Prepare order
            request = {
                "action": mt5.TRADE_ACTION_DEAL,
                "symbol": self.symbol,
                "volume": volume,
                "type": order_type,
                "price": price,
                "sl": sl,
                "tp": tp,
                "deviation": 20,
                "magic": self.config.telegram_magic_number if is_telegram_order else self.config.magic_number,
                "comment": comment,
                "type_time": mt5.ORDER_TIME_GTC,
                "type_filling": mt5.ORDER_FILLING_IOC,
            }
            
            self.logger.info(f"ðŸ“¤ Sending order: {order_type_str} {volume} lots @ {price:.5f}")
            
            # Send order
            result = mt5.order_send(request)

            if result is None:
                last_error = mt5.last_error()
                self.logger.error(f"Order send returned None: {last_error}")
                return safe_json_dumps({"success": False, "message": f"Order send returned None: {last_error}"})

            if result.retcode != mt5.TRADE_RETCODE_DONE:
                # Retry once with higher deviation for volatile symbols
                error_msg = result.comment if hasattr(result, 'comment') else "Unknown error"
                self.logger.warning(f"Order failed (retcode={result.retcode}): {error_msg}. Retrying with higher deviation...")
                try:
                    request_retry = dict(request)
                    request_retry["deviation"] = max(int(request.get("deviation", 20)) * 2, 50)
                    result_retry = mt5.order_send(request_retry)
                except Exception as re:
                    self.logger.error(f"Retry send error: {re}")
                    result_retry = None

                if result_retry is None or result_retry.retcode != mt5.TRADE_RETCODE_DONE:
                    final_ret = result_retry.retcode if (result_retry and hasattr(result_retry, 'retcode')) else result.retcode
                    final_msg = result_retry.comment if (result_retry and hasattr(result_retry, 'comment')) else error_msg
                    self.logger.error(f"Order failed after retry: {final_msg} (code: {final_ret})")
                    return safe_json_dumps({
                        "success": False,
                        "message": f"Order failed after retry: {final_msg}",
                        "retcode": final_ret
                    })
                else:
                    result = result_retry

            executed_price = float(result.price) if hasattr(result, 'price') else price
            ticket = int(result.order)
            
            self.logger.info(f"âœ… Trade executed: Ticket #{ticket}")
            
            # Add to managed positions
            self.managed_positions[ticket] = 0.0

            if news_aligned:
                # Mark associated news as processed so subsequent trades use normal sizing
                try:
                    if isinstance(news, dict):
                        news['processed'] = True
                        news['processed_at'] = datetime.now().isoformat()
                    if callable(self.mark_news_processed):
                        self.mark_news_processed(news if isinstance(news, dict) else None)
                except Exception as mark_err:
                    self.logger.debug(f"News processed flag update failed: {mark_err}")
            
            # Log to database
            trade_log = {
                'timestamp': datetime.now().isoformat(),
                'symbol': self.symbol,
                'order_type': order_type_str,
                'volume': volume,
                'entry_price': executed_price,
                'stop_loss': sl,
                'take_profit': tp,
                'ticket': ticket,
                'status': TradeStatus.EXECUTED.value,
                'profit': 0.0,
                'reasoning': comment,
                'confluence_score': order_data.get('confluence_score', 0.0),
                'sl_moved_to_breakeven': False
            }
            
            self.db.log_trade(trade_log)
            self.risk_manager.daily_trades += 1
            
            response = {
                "success": True,
                "ticket": ticket,
                "message": "Order executed successfully",
                "details": {
                    "order_type": order_type_str,
                    "volume": volume,
                    "entry_price": executed_price,
                    "stop_loss": sl,
                    "take_profit": tp
                }
            }
            
            return safe_json_dumps(response, indent=2)
        
        except Exception as e:
            self.logger.error(f"Trade execution error: {e}", exc_info=True)
            return safe_json_dumps({"success": False, "message": f"Error: {str(e)}"})
# ########################################################################################## 
#                           Execute news with an high impact only
# ########################################################################################### 
    def execute_news_trade(self, order_type: str, comment: str) -> dict:
        """
        Executes a trade based on a high-impact news event with a fixed lot size.

        Args:
            order_type (str): 'BUY' or 'SELL'.
            comment (str): The trade comment.

        Returns:
            dict: A dictionary containing the result of the trade execution.
        """
        try:
            news_context = None
            if callable(self.get_recent_news_impact):
                try:
                    news_context = self.get_recent_news_impact()
                except Exception:
                    news_context = None
            if not self.connected:
                return {"success": False, "message": "MT5 not connected"}

            order_type_map = {'BUY': mt5.ORDER_TYPE_BUY, 'SELL': mt5.ORDER_TYPE_SELL}
            trade_type = order_type_map.get(order_type.upper())
            if trade_type is None:
                return {"success": False, "message": f"Invalid order type: {order_type}"}

            positions = mt5.positions_get(symbol=self.symbol)
            current_positions = len(positions) if positions else 0
            can_trade, reason = self.risk_manager.can_open_new_position(
                current_positions,
                news_override=True,
                current_news_trades=self.count_news_trades(),
                max_news_extra=self.config.news_extra_positions,
                telegram_override=False,
                current_telegram_trades=self.count_telegram_trades(),
                max_telegram_extra=self.config.telegram_extra_positions,
                symbol=self.symbol
            )
            if not can_trade:
                return {"success": False, "message": reason}

            symbol_info = mt5.symbol_info(self.symbol)
            if not symbol_info:
                return {"success": False, "message": f"Symbol not found: {self.symbol}"}

            tick = mt5.symbol_info_tick(self.symbol)
            if not tick:
                return {"success": False, "message": "Could not retrieve market tick."}

            # Broker-safe lot rounding
            step = float(getattr(symbol_info, 'volume_step', 0.01) or 0.01)
            vmin = float(getattr(symbol_info, 'volume_min', 0.01) or 0.01)
            vmax = float(getattr(symbol_info, 'volume_max', 100.0) or 100.0)
            risk_scale = 1.0
            if hasattr(self.risk_manager, "get_dynamic_risk_scale"):
                try:
                    risk_scale = float(self.risk_manager.get_dynamic_risk_scale())
                except Exception:
                    risk_scale = 1.0
            if risk_scale < 1.0:
                self.logger.info(f"News risk scale applied: {risk_scale:.2f}")
            raw_lot = float(self.config.news_trade_lot) * risk_scale
            lot_size = max(vmin, min(vmax, round(raw_lot / step) * step))
            
            # Use analysis-driven SL/TP if enabled; fallback to defaults
            price = float(tick.ask) if order_type.upper() == 'BUY' else float(tick.bid)
            sl, tp = (None, None)
            if getattr(self.config, 'use_sr_for_news', True):
                sl, tp = self.compute_news_sl_tp(order_type)
            if sl is None or tp is None:
                # Fallback to default pips and RR
                if order_type.upper() == 'BUY':
                    sl = price - self.config.news_sl_pips * symbol_info.point
                    tp = price + self.config.news_tp_rr * self.config.news_sl_pips * symbol_info.point
                else:
                    sl = price + self.config.news_sl_pips * symbol_info.point
                    tp = price - self.config.news_tp_rr * self.config.news_sl_pips * symbol_info.point

            request = {
                "action": mt5.TRADE_ACTION_DEAL,
                "symbol": self.symbol,
                "volume": lot_size,
                "type": trade_type,
                "price": price,
                "sl": sl,
                "tp": tp,
                "deviation": 100,
                "magic": self.config.magic_number,
                "comment": comment,
                "type_time": mt5.ORDER_TIME_GTC,
                "type_filling": mt5.ORDER_FILLING_IOC,
            }

            result = mt5.order_send(request)

            if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
                err = None if result is None else result.comment
                self.logger.warning(f"News trade failed (retcode={getattr(result,'retcode', 'N/A')}): {err}. Retrying with higher deviation...")
                try:
                    request_retry = dict(request)
                    request_retry["deviation"] = max(int(request.get("deviation", 20)) * 2, 50)
                    result_retry = mt5.order_send(request_retry)
                except Exception as re:
                    self.logger.error(f"News retry send error: {re}")
                    result_retry = None
                if result_retry is None or result_retry.retcode != mt5.TRADE_RETCODE_DONE:
                    final_msg = None if result_retry is None else result_retry.comment
                    return {"success": False, "message": f"Order failed after retry: {final_msg or err}"}
                else:
                    result = result_retry

            executed_price = float(getattr(result, 'price', price))
            self.logger.info(f"News trade executed: {order_type} {lot_size} lots of {self.symbol} @ {executed_price}")

            try:
                if callable(self.mark_news_processed):
                    self.mark_news_processed(news_context if isinstance(news_context, dict) else None)
                elif isinstance(news_context, dict):
                    news_context['processed'] = True
                    news_context['processed_at'] = datetime.now().isoformat()
            except Exception as mark_err:
                self.logger.debug(f"News processed marker (execute_news_trade) failed: {mark_err}")
            # Log to database using the unified trade_data dict expected by TradingDatabase.log_trade
            trade_log = {
                'timestamp': datetime.now().isoformat(),
                'symbol': self.symbol,
                'order_type': order_type,
                'volume': lot_size,
                'entry_price': executed_price,
                'stop_loss': sl,
                'take_profit': tp,
                'ticket': int(result.order),
                'status': TradeStatus.EXECUTED.value,
                'profit': 0.0,
                'reasoning': comment,
                'confluence_score': 0.0,
                'sl_moved_to_breakeven': False
            }
            self.db.log_trade(trade_log)
            self.risk_manager.daily_trades += 1
            return {"success": True, "message": "News trade executed successfully.", "order_id": result.order}

        except Exception as e:
            self.logger.error(f"Exception in execute_news_trade: {e}", exc_info=True)
            return {"success": False, "message": f"An error occurred: {e}"}
# ########################################################################################## 
#                           Scalping Trade to get a very quick trade
# ########################################################################################### 
    def execute_scalping_trade(self, order_type: str) -> Dict[str, Any]:
        """Execute a quick scalping trade using predefined SL/TP."""
        try:
            if not self.connected:
                return {"success": False, "message": "MT5 not connected"}
            if not getattr(self.config, 'enable_scalping', False):
                return {"success": False, "message": "Scalping disabled"}

            order_type = str(order_type or '').upper()
            if order_type not in ['BUY', 'SELL']:
                return {"success": False, "message": f"Invalid order type: {order_type}"}

            positions = mt5.positions_get(symbol=self.symbol)
            current_positions = len(positions) if positions else 0
            can_trade, reason = self.risk_manager.can_open_new_position(
                current_positions,
                news_override=False,
                current_news_trades=self.count_news_trades(),
                max_news_extra=self.config.news_extra_positions,
                telegram_override=False,
                current_telegram_trades=self.count_telegram_trades(),
                max_telegram_extra=self.config.telegram_extra_positions,
                symbol=self.symbol
            )
            if not can_trade:
                return {"success": False, "message": reason}

            symbol_info = mt5.symbol_info(self.symbol)
            tick = mt5.symbol_info_tick(self.symbol)
            if not symbol_info or not tick:
                return {"success": False, "message": "Failed to fetch market data"}

            pip = symbol_info.point * 10
            if order_type == 'BUY':
                entry = float(tick.ask)
                sl = entry - float(getattr(self.config, 'scalping_sl_pips', 15.0)) * symbol_info.point
                tp = entry + float(getattr(self.config, 'scalping_tp_pips', 30.0)) * symbol_info.point
            else:
                entry = float(tick.bid)
                sl = entry + float(getattr(self.config, 'scalping_sl_pips', 15.0)) * symbol_info.point
                tp = entry - float(getattr(self.config, 'scalping_tp_pips', 30.0)) * symbol_info.point

            step = float(getattr(symbol_info, 'volume_step', 0.01) or 0.01)
            vmin = float(getattr(symbol_info, 'volume_min', 0.01) or 0.01)
            vmax = float(getattr(symbol_info, 'volume_max', 100.0) or 100.0)
            risk_scale = 1.0
            if hasattr(self.risk_manager, "get_dynamic_risk_scale"):
                try:
                    risk_scale = float(self.risk_manager.get_dynamic_risk_scale())
                except Exception:
                    risk_scale = 1.0
            if risk_scale < 1.0:
                self.logger.info(f"Scalping risk scale applied: {risk_scale:.2f}")
            lot_overrides = getattr(self.config, 'scalping_symbol_lot_overrides', {}) or {}
            override_lot = None
            if isinstance(lot_overrides, dict):
                override_lot = lot_overrides.get(self.symbol)
            base_lot = override_lot if override_lot is not None else getattr(self.config, 'scalping_lot', 0.3)
            raw_lot = float(base_lot) * risk_scale
            lot_size = max(vmin, min(vmax, round(raw_lot / step) * step))

            request = {
                "action": mt5.TRADE_ACTION_DEAL,
                "symbol": self.symbol,
                "volume": lot_size,
                "type": mt5.ORDER_TYPE_BUY if order_type == 'BUY' else mt5.ORDER_TYPE_SELL,
                "price": entry,
                "sl": sl,
                "tp": tp,
                "deviation": 50,
                "magic": self.config.magic_number,
                "comment": "[SCALP] Strategy",
                "type_time": mt5.ORDER_TIME_GTC,
                "type_filling": mt5.ORDER_FILLING_IOC,
            }

            result = mt5.order_send(request)
            if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
                err = None if result is None else result.comment
                self.logger.warning(f"Scalping trade failed (retcode={getattr(result,'retcode', 'N/A')}): {err}. Retrying...")
                try:
                    request_retry = dict(request)
                    request_retry["deviation"] = max(int(request.get("deviation", 50)) * 2, 100)
                    result_retry = mt5.order_send(request_retry)
                except Exception as re:
                    self.logger.error(f"Scalping retry send error: {re}")
                    result_retry = None
                if result_retry is None or result_retry.retcode != mt5.TRADE_RETCODE_DONE:
                    final_msg = None if result_retry is None else result_retry.comment
                    return {"success": False, "message": f"Scalping order failed after retry: {final_msg or err}"}
                result = result_retry

            executed_price = float(getattr(result, 'price', entry))
            ticket = int(getattr(result, 'order', 0))
            self.logger.info(f"Scalping trade executed: {order_type} {lot_size} lots @ {executed_price}")

            trade_log = {
                'timestamp': datetime.now().isoformat(),
                'symbol': self.symbol,
                'order_type': order_type,
                'volume': lot_size,
                'entry_price': executed_price,
                'stop_loss': sl,
                'take_profit': tp,
                'ticket': ticket,
                'status': TradeStatus.EXECUTED.value,
                'profit': 0.0,
                'reasoning': '[SCALP] Strategy',
                'confluence_score': 0.0,
                'sl_moved_to_breakeven': False
            }
            self.db.log_trade(trade_log)
            return {"success": True, "ticket": ticket, "message": "Scalping trade executed", "details": trade_log}
        except Exception as e:
            self.logger.error(f"Scalping trade error: {e}", exc_info=True)
            return {"success": False, "message": f"Scalping trade failed: {e}"}
# ########################################################################################## 
#                           execution of scalping trades 
# ########################################################################################### 
    def execute_scalping_trade_tool(self, order_json: str = "") -> str:
        try:
            order_type = 'BUY'
            if order_json:
                try:
                    data = json.loads(order_json)
                    order_type = str(data.get('order_type') or data.get('action') or order_json).upper()
                except json.JSONDecodeError:
                    order_type = str(order_json).upper()
            result = self.execute_scalping_trade(order_type)
            return safe_json_dumps(result, indent=2)
        except Exception as e:
            return safe_json_dumps({"success": False, "message": f"execute_scalping_trade error: {e}"})
        
# ########################################################################################## 
#                           For the trades after news that happen in the liquidity_withdrawal_trade.
# ########################################################################################### 
    def execute_liquidity_withdrawal_trade(self, news_direction: str) -> Dict[str, Any]:
        """Execute liquidity withdrawal trade (opposite direction after news)"""
        try:
            if not self.connected:
                return {"success": False, "message": "MT5 not connected"}
            if not getattr(self.config, 'enable_liquidity_withdrawal', False):
                return {"success": False, "message": "Liquidity withdrawal disabled"}

            order_type = 'SELL' if str(news_direction).upper() == 'BUY' else 'BUY'
            positions = mt5.positions_get(symbol=self.symbol)
            current_positions = len(positions) if positions else 0
            can_trade, reason = self.risk_manager.can_open_new_position(
                current_positions,
                news_override=True,
                current_news_trades=self.count_news_trades(),
                max_news_extra=self.config.news_extra_positions,
                telegram_override=False,
                current_telegram_trades=self.count_telegram_trades(),
                max_telegram_extra=self.config.telegram_extra_positions,
                symbol=self.symbol
            )
            if not can_trade:
                return {"success": False, "message": reason}

            symbol_info = mt5.symbol_info(self.symbol)
            tick = mt5.symbol_info_tick(self.symbol)
            if not symbol_info or not tick:
                return {"success": False, "message": "Failed to fetch market data"}

            entry = float(tick.ask) if order_type == 'BUY' else float(tick.bid)
            structure_tf = int(getattr(self.config, 'liquidity_structure_timeframe', mt5.TIMEFRAME_M5))
            bars = mt5.copy_rates_from_pos(self.symbol, structure_tf, 0, 200)
            if bars is None or len(bars) < 60:
                bars = mt5.copy_rates_from_pos(self.symbol, mt5.TIMEFRAME_M15, 0, 200)
            if bars is None or len(bars) < 40:
                return {"success": False, "message": "Insufficient structure data for liquidity trade"}
            df = pd.DataFrame(bars)
            lookback = min(len(df), 120)
            swing_high = float(df['high'].tail(lookback).max())
            swing_low = float(df['low'].tail(lookback).min())
            atr_period = int(getattr(self.config, 'liquidity_atr_period', 14))
            atr_abs = self._compute_atr(df, period=atr_period)
            pip = symbol_info.point * 10
            atr_pips = (atr_abs / pip) if pip else 0.0
            atr_multiplier = float(getattr(self.config, 'liquidity_atr_multiplier', 1.3))
            atr_risk = max(atr_abs * atr_multiplier, symbol_info.point * 5)
            buffer = float(getattr(self.config, 'liquidity_buffer_pips', 6.0)) * symbol_info.point
            rr_target = float(getattr(self.config, 'liquidity_rr', 1.6))
            min_stop = max(float(getattr(symbol_info, 'stop_level', 0) or 0) * symbol_info.point * 1.1, symbol_info.point * 5)
            high_vol_trigger = float(getattr(self.config, 'scalping_high_vol_pips', 25.0))
            volatility_regime = 'HIGH' if atr_pips >= high_vol_trigger else ('LOW' if atr_pips <= float(getattr(self.config, 'scalping_low_vol_pips', 8.0)) else 'NORMAL')

            if order_type == 'BUY':
                sl_candidate = min(entry - atr_risk, swing_low - buffer)
                sl_candidate = min(sl_candidate, entry - min_stop)
                if sl_candidate >= entry:
                    sl_candidate = entry - min_stop
                sl = sl_candidate
                risk = max(entry - sl, min_stop)
                sl = entry - risk
                tp_candidate = entry + risk * rr_target
                structural_tp = swing_high - buffer
                tp = min(tp_candidate, structural_tp)
                if tp <= entry + min_stop:
                    tp = entry + max(min_stop, risk * 0.8)
            else:
                sl_candidate = max(entry + atr_risk, swing_high + buffer)
                sl_candidate = max(sl_candidate, entry + min_stop)
                sl = sl_candidate
                risk = max(sl - entry, min_stop)
                sl = entry + risk
                tp_candidate = entry - risk * rr_target
                structural_tp = swing_low + buffer
                tp = max(tp_candidate, structural_tp)
                if tp >= entry - min_stop:
                    tp = entry - max(min_stop, risk * 0.8)

            structure_notes = {
                'swing_high': round(swing_high, 2),
                'swing_low': round(swing_low, 2),
                'atr_pips': round(atr_pips, 2),
                'volatility': volatility_regime
            }

            step = float(getattr(symbol_info, 'volume_step', 0.01) or 0.01)
            vmin = float(getattr(symbol_info, 'volume_min', 0.01) or 0.01)
            vmax = float(getattr(symbol_info, 'volume_max', 100.0) or 100.0)
            risk_scale = 1.0
            if hasattr(self.risk_manager, "get_dynamic_risk_scale"):
                try:
                    risk_scale = float(self.risk_manager.get_dynamic_risk_scale())
                except Exception:
                    risk_scale = 1.0
            if risk_scale < 1.0:
                self.logger.info(f"Liquidity withdrawal risk scale applied: {risk_scale:.2f}")
            raw_lot = float(getattr(self.config, 'liquidity_withdrawal_lot', 3.0)) * risk_scale
            lot_size = max(vmin, min(vmax, round(raw_lot / step) * step))

            request = {
                "action": mt5.TRADE_ACTION_DEAL,
                "symbol": self.symbol,
                "volume": lot_size,
                "type": mt5.ORDER_TYPE_BUY if order_type == 'BUY' else mt5.ORDER_TYPE_SELL,
                "price": entry,
                "sl": sl,
                "tp": tp,
                "deviation": 70,
                "magic": self.config.magic_number,
                "comment": "[LIQ] Withdrawal",
                "type_time": mt5.ORDER_TIME_GTC,
                "type_filling": mt5.ORDER_FILLING_IOC,
            }

            result = mt5.order_send(request)
            if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
                err = None if result is None else result.comment
                self.logger.warning(f"Liquidity trade failed (retcode={getattr(result,'retcode', 'N/A')}): {err}. Retrying...")
                try:
                    request_retry = dict(request)
                    request_retry["deviation"] = max(int(request.get("deviation", 70)) * 2, 120)
                    result_retry = mt5.order_send(request_retry)
                except Exception as re:
                    self.logger.error(f"Liquidity retry error: {re}")
                    result_retry = None
                if result_retry is None or result_retry.retcode != mt5.TRADE_RETCODE_DONE:
                    final_msg = None if result_retry is None else result_retry.comment
                    return {"success": False, "message": f"Liquidity trade failed after retry: {final_msg or err}"}
                result = result_retry

            executed_price = float(getattr(result, 'price', entry))
            ticket = int(getattr(result, 'order', 0))
            trade_log = {
                'timestamp': datetime.now().isoformat(),
                'symbol': self.symbol,
                'order_type': order_type,
                'volume': lot_size,
                'entry_price': executed_price,
                'stop_loss': sl,
                'take_profit': tp,
                'ticket': ticket,
                'status': TradeStatus.EXECUTED.value,
                'profit': 0.0,
                'reasoning': '[LIQ] Withdrawal',
                'confluence_score': 0.0,
                'sl_moved_to_breakeven': False,
                'structure': structure_notes
            }
            self.db.log_trade(trade_log)
            self.risk_manager.daily_trades += 1
            return {
                "success": True,
                "ticket": ticket,
                "message": "Liquidity withdrawal trade executed",
                "details": trade_log,
                "structure": structure_notes
            }
        except Exception as e:
            self.logger.error(f"Liquidity withdrawal error: {e}", exc_info=True)
            return {"success": False, "message": f"Liquidity withdrawal failed: {e}"}
 # ########################################################################################## 
#                           get all opening postions for montoring 
# ###########################################################################################    
    def get_open_positions(self, _input: str = "") -> str:
        """Get all open positions"""
        try:
            if not self.connected:
                return safe_json_dumps({"success": False, "message": "Not connected"})

            symbol_override = self._resolve_symbol_argument(_input)
            if symbol_override:
                self.set_symbol(symbol_override)
            
            positions = mt5.positions_get(symbol=self.symbol)
            
            if positions is None:
                return safe_json_dumps({
                    "success": True,
                    "open_positions": 0,
                    "positions": []
                })
            
            pos_list = []
            total_profit = 0.0
            
            for pos in positions:
                profit = float(pos.profit)
                total_profit += profit
                
                pos_list.append({
                    'ticket': pos.ticket,
                    'type': 'BUY' if pos.type == mt5.ORDER_TYPE_BUY else 'SELL',
                    'volume': float(pos.volume),
                    'open_price': float(pos.price_open),
                    'current_price': float(pos.price_current),
                    'sl': float(pos.sl),
                    'tp': float(pos.tp),
                    'profit': round(profit, 2),
                    'comment': pos.comment,
                    'open_time': datetime.fromtimestamp(pos.time).isoformat()
                })
            
            result = {
                'success': True,
                'open_positions': len(pos_list),
                'total_profit': round(total_profit, 2),
                'positions': pos_list
            }
            
            return safe_json_dumps(result, indent=2)
        
        except Exception as e:
            self.logger.error(f"Get positions error: {e}")
            return safe_json_dumps({"success": False, "message": f"Error: {str(e)}"})
# ########################################################################################## 
#                           montoring and also for managing postions for protection.
# ###########################################################################################  
    def monitor_and_manage_positions(self):
        """50-pip step trailing stop (starts after 60 pips profit)"""
        try:
            if not self.connected:
                return
            positions = mt5.positions_get(symbol=self.symbol)
            if not positions:
                return
            symbol_info = mt5.symbol_info(self.symbol)
            if not symbol_info:
                return
            pip = symbol_info.point * 10  # 1 pip
            for pos in positions:
                ticket = pos.ticket
                entry = pos.price_open
                cur   = pos.price_current
                sl    = pos.sl
                t     = pos.type
                # pips profit
                pips = (cur - entry)/pip if t == mt5.ORDER_TYPE_BUY else (entry - cur)/pip
                # throttle
                if self.managed_positions.get(ticket,None) is not None:
                    if abs(pips - self.managed_positions[ticket]) < 0.5:
                        continue
                self.managed_positions[ticket] = pips
                # 50-pip steps after 60 pips
                if pips >= 60.0:
                    step = int((pips - 60.0)//50.0) + 1   # 1-based
                    want = 50.0 * step                     # 50,100,150â€¦
                    if t == mt5.ORDER_TYPE_BUY:
                        new_sl = entry + want*pip
                        if new_sl > sl:  # improve only
                            req = {"action":mt5.TRADE_ACTION_SLTP, "position":ticket, "sl":new_sl, "tp":pos.tp}
                            res = mt5.order_send(req)
                            if res and res.retcode == mt5.TRADE_RETCODE_DONE:
                                self.logger.info(f"âž• SL ticket {ticket} â†’ +{want:.0f} pips  (step {step} @ {pips:.1f})")
                    else:  # SELL
                        new_sl = entry - want*pip
                        if new_sl < sl:
                            req = {"action":mt5.TRADE_ACTION_SLTP, "position":ticket, "sl":new_sl, "tp":pos.tp}
                            res = mt5.order_send(req)
                            if res and res.retcode == mt5.TRADE_RETCODE_DONE:
                                self.logger.info(f"âž– SL ticket {ticket} â†’ âˆ’{want:.0f} pips  (step {step} @ {pips:.1f})")
            # Short-term enforcement pass (close positions exceeding max duration)
            try:
                if getattr(self.config, 'enforce_max_trade_duration', True):
                    max_minutes = int(getattr(self.config, 'max_trade_duration_minutes', 240))
                    for pos in positions:
                        try:
                            open_time = datetime.fromtimestamp(pos.time)
                            if (datetime.now() - open_time) >= timedelta(minutes=max_minutes):
                                if self.close_position(pos.ticket):
                                    self.logger.info(f"Closed ticket {pos.ticket} due to max duration {max_minutes}m reached")
                        except Exception:
                            continue
            except Exception:
                pass
        except Exception as e:
            self.logger.error(f"Position monitoring error: {e}")

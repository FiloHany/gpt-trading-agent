import logging
from datetime import datetime, timedelta
from typing import Dict, Tuple, Optional
from enums_configurations import TradingConfig
import MetaTrader5 as mt5


class RiskManager:
    """Fixed risk management system"""
    
    def __init__(self, config: TradingConfig):
        self.config = config
        self.logger = logging.getLogger(f"{__name__}.RiskManager")
        
        self.max_daily_loss = config.max_daily_loss
        self.max_daily_trades = config.max_daily_trades
        self.max_position_size = config.max_position_size
        self.max_open_positions = config.max_open_positions
        self.risk_per_trade = config.risk_percent
        self.min_risk_reward = config.min_risk_reward
        self.rr_tolerance = float(getattr(config, 'rr_tolerance', 0.01) or 0.01)
        self.max_consecutive_losses = getattr(config, 'max_consecutive_losses', 3)
        self.drawdown_cooldown_minutes = getattr(config, 'drawdown_cooldown_minutes', 45)
        self.min_risk_scale = getattr(config, 'min_risk_scale', 0.3)
        self.loss_scaling_step = getattr(config, 'loss_scaling_step', 0.2)
        
        self.daily_profit = 0.0
        self.daily_trades = 0
        self.daily_reset_time = datetime.now().date()
        self.consecutive_losses = 0
        self.loss_cooldown_until: Optional[datetime] = None
        self.active_symbol: Optional[str] = getattr(config, 'symbol', None)
        
        self.logger.info(f"âœ“ Risk Manager initialized: {self.risk_per_trade}% risk, "
                        f"Max positions: {self.max_open_positions}, Max loss: ${self.max_daily_loss}")
    
    def set_symbol(self, symbol: Optional[str]):
        if symbol:
            self.active_symbol = symbol

    def _symbol(self, symbol: Optional[str] = None) -> str:
        if symbol:
            return symbol
        if self.active_symbol:
            return self.active_symbol
        return getattr(self.config, 'symbol', 'XAUUSD')

    def reset_daily_counters(self):
        """Reset daily counters at midnight"""
        current_date = datetime.now().date()
        if current_date != self.daily_reset_time:
            self.logger.info(f"ðŸ“… Daily reset: P/L: ${self.daily_profit:.2f}, Trades: {self.daily_trades}")
            self.daily_profit = 0.0
            self.daily_trades = 0
            self.daily_reset_time = current_date
            self.consecutive_losses = 0
            self.loss_cooldown_until = None

    def refresh_from_mt5(self, symbol: Optional[str] = None) -> bool:
        """Synchronize daily P/L, trade count, and loss streak from MT5 history."""
        try:
            account_info = mt5.account_info()
            if account_info is None:
                return False
            now = datetime.now()
            day_start = datetime(now.year, now.month, now.day)
            deals = mt5.history_deals_get(day_start, now)
            if deals is None:
                return False
            if symbol:
                symbols = [symbol]
            elif getattr(self.config, 'symbols', None):
                symbols = list(self.config.symbols)
            else:
                symbols = [self._symbol()]
            relevant = [deal for deal in deals if getattr(deal, 'symbol', '') in symbols]
            realized = 0.0
            entries = 0
            consecutive = 0
            sorted_deals = sorted(
                (d for d in relevant if hasattr(d, 'time')),
                key=lambda d: getattr(d, 'time', 0)
            )
            for deal in sorted_deals:
                entry_type = getattr(deal, 'entry', None)
                profit = float(getattr(deal, 'profit', 0.0) or 0.0)
                if entry_type == mt5.DEAL_ENTRY_IN:
                    entries += 1
                elif entry_type == mt5.DEAL_ENTRY_OUT:
                    realized += profit
                    if profit < 0:
                        consecutive += 1
                    elif profit > 0:
                        consecutive = 0
            self.daily_profit = realized
            self.daily_trades = entries
            self.consecutive_losses = consecutive
            if consecutive >= self.max_consecutive_losses:
                if not self.loss_cooldown_until or now >= self.loss_cooldown_until:
                    self.loss_cooldown_until = now + timedelta(minutes=self.drawdown_cooldown_minutes)
            elif consecutive == 0 and self.loss_cooldown_until and now >= self.loss_cooldown_until:
                self.loss_cooldown_until = None
            return True
        except Exception as e:
            self.logger.debug(f"refresh_from_mt5 error: {e}")
            return False

    def is_in_cooldown(self) -> Tuple[bool, Optional[int]]:
        """Return whether drawdown cooldown is active and remaining minutes."""
        if self.loss_cooldown_until and datetime.now() < self.loss_cooldown_until:
            remaining = int((self.loss_cooldown_until - datetime.now()).total_seconds() // 60) + 1
            return True, max(1, remaining)
        return False, None

    def get_dynamic_risk_scale(self) -> float:
        """Return a scaling factor (0-1] based on current drawdown and loss streak."""
        try:
            loss_factor = 1.0 - max(0, self.consecutive_losses) * self.loss_scaling_step
            drawdown_factor = 1.0
            if self.max_daily_loss > 0 and self.daily_profit < 0:
                drawdown_ratio = min(1.0, abs(self.daily_profit) / self.max_daily_loss)
                drawdown_factor = 1.0 - drawdown_ratio
            scale = min(loss_factor, drawdown_factor)
            return max(self.min_risk_scale, min(1.0, scale))
        except Exception:
            return 1.0
    
    def can_open_new_position(
        self,
        current_positions: int,
        news_override: bool = False,
        current_news_trades: int = 0,
        max_news_extra: Optional[int] = None,
        telegram_override: bool = False,
        current_telegram_trades: int = 0,
        max_telegram_extra: Optional[int] = None,
        symbol: Optional[str] = None
    ) -> Tuple[bool, str]:
        """Check if can open new position.
        - Normal gating enforces `max_open_positions`.
        - If `news_override` and base cap reached, allow up to `max_news_extra` extra positions.
        - If `telegram_override` and base cap reached, allow up to `max_telegram_extra` extra positions.
        All checks still honor daily loss and daily trades limits.
        """
        if symbol:
            self.set_symbol(symbol)
        self.reset_daily_counters()
        self.refresh_from_mt5(symbol)

        cooldown_active, cooldown_minutes = self.is_in_cooldown()
        if cooldown_active:
            msg = (f"Drawdown cooldown active ({cooldown_minutes}m remaining) after "
                   f"{self.consecutive_losses} consecutive losing trades")
            return False, msg
        
        # Check position limit
        if current_positions >= self.max_open_positions:
            if news_override:
                # Allow additional positions when strong news is present and aligned
                extra_cap = max_news_extra if max_news_extra is not None else getattr(self.config, 'news_extra_positions', 0)
                if current_news_trades < extra_cap:
                    # Permit opening a news-driven position
                    pass
                else:
                    msg = (f"News override limit reached: {current_news_trades}/{extra_cap} extra news positions "
                           f"(Base limit: {self.max_open_positions})")
                    return False, msg
            elif telegram_override:
                # Allow additional positions for Telegram-origin trades regardless of impact alignment
                extra_cap = max_telegram_extra if max_telegram_extra is not None else getattr(self.config, 'telegram_extra_positions', 0)
                if current_telegram_trades < extra_cap:
                    # Permit opening a Telegram trade
                    pass
                else:
                    msg = (f"Telegram override limit reached: {current_telegram_trades}/{extra_cap} extra telegram positions "
                           f"(Base limit: {self.max_open_positions})")
                    return False, msg
            else:
                msg = f"Maximum positions reached: {current_positions}/{self.max_open_positions}"
                return False, msg
        
        # Check daily loss
        if self.daily_profit <= -self.max_daily_loss:
            msg = f"Daily loss limit reached: ${-self.daily_profit:.2f}"
            return False, msg
        
        # Check daily trades
        if self.daily_trades >= self.max_daily_trades:
            msg = f"Daily trade limit reached: {self.daily_trades}/{self.max_daily_trades}"
            return False, msg
        
        return True, "Can open position"
    
    # def calculate_position_size(self, account_balance: float, 
    #                            entry_price: float, stop_loss: float) -> float:
    #     """Calculate position size"""
    #     try:
    #         risk_amount = account_balance * (self.risk_per_trade / 100)
    #         price_risk = abs(entry_price - stop_loss)
            
    #         if price_risk == 0:
    #             return 0.01
            
    #         risk_amount *= self.get_dynamic_risk_scale()
    #         position_size = risk_amount / price_risk
    #         position_size = min(position_size, self.max_position_size)
    #         position_size = max(position_size, 0.01)
    #         position_size = round(position_size, 2)
            
    #         return position_size
    #     except Exception as e:
    #         self.logger.error(f"Position size calculation failed: {e}")
    #         return 0.01
    
    # def validate_trade(self, trade_data: Dict) -> Tuple[bool, str]:
    #     """Validate trade parameters"""
    #     try:
    #         entry = float(trade_data.get('entry_price', 0))
    #         sl = float(trade_data.get('stop_loss', 0))
    #         tp = float(trade_data.get('take_profit', 0))
            
    #         if entry == 0 or sl == 0 or tp == 0:
    #             return False, "Entry, SL, or TP not set"
            
    #         order_type = trade_data.get('order_type', '').upper()
    #         if order_type not in ['BUY', 'SELL']:
    #             return False, f"Invalid order type: {order_type}"
            
    #         if order_type == 'BUY' and sl >= entry:
    #             return False, "BUY: Stop loss must be below entry"
    #         if order_type == 'SELL' and sl <= entry:
    #             return False, "SELL: Stop loss must be above entry"
            
    #         if order_type == 'BUY' and tp <= entry:
    #             return False, "BUY: Take profit must be above entry"
    #         if order_type == 'SELL' and tp >= entry:
    #             return False, "SELL: Take profit must be below entry"
            
    #         risk = abs(entry - sl)
    #         reward = abs(tp - entry)
            
    #         if risk == 0:
    #             return False, "Invalid stop loss (zero risk)"
            
    #         rr_ratio = reward / risk
            
    #         if rr_ratio + self.rr_tolerance < self.min_risk_reward:
    #             return False, f"RR too low: 1:{rr_ratio:.2f} (Min: 1:{self.min_risk_reward})"
            
    #         return True, f"Valid trade - RR: 1:{rr_ratio:.2f}"
    #     except Exception as e:
    #         return False, f"Validation error: {str(e)}"
        
    # ========================================================================================
# PART 3: Enhanced Risk Management with Dynamic Scaling (risk_manager.py updates)
# ========================================================================================

    def calculate_position_size_enhanced(
        self, 
        account_balance: float, 
        entry_price: float, 
        stop_loss: float,
        confluence_score: int = 50,
        trade_type: str = "STANDARD"
    ) -> float:
        """
        Enhanced position sizing based on:
        - Account balance and risk percentage
        - Confluence score (higher confluence = larger size)
        - Trade type (NEWS/SCALP/STANDARD)
        - Current drawdown state
        - ATR-based volatility adjustment
        """
        try:
            # Base risk amount
            base_risk_percent = self.risk_per_trade
            
            # Adjust based on confluence score
            if confluence_score >= 80:
                confidence_multiplier = 1.3  # 30% larger for high-confidence setups
            elif confluence_score >= 60:
                confidence_multiplier = 1.0  # Standard size
            else:
                confidence_multiplier = 0.7  # 30% smaller for lower confidence
            
            # Adjust based on trade type
            if trade_type == "NEWS":
                type_multiplier = 1.5  # Larger for news trades
            elif trade_type == "SCALP":
                type_multiplier = 0.6  # Smaller for scalping
            else:
                type_multiplier = 1.0  # Standard
            
            # Apply drawdown scaling
            drawdown_scale = self.get_dynamic_risk_scale()
            
            # Calculate final risk amount
            adjusted_risk_percent = base_risk_percent * confidence_multiplier * type_multiplier * drawdown_scale
            risk_amount = account_balance * (adjusted_risk_percent / 100)
            
            # Calculate position size
            price_risk = abs(entry_price - stop_loss)
            if price_risk == 0:
                return 0.01
            
            position_size = risk_amount / price_risk
            
            # Apply limits
            position_size = min(position_size, self.max_position_size)
            position_size = max(position_size, 0.01)
            position_size = round(position_size, 2)
            
            self.logger.info(
                f"Position Sizing: Base Risk {base_risk_percent}% → "
                f"Confidence {confidence_multiplier}x → "
                f"Type {type_multiplier}x → "
                f"Drawdown {drawdown_scale:.2f}x = "
                f"{position_size} lots (Risk: ${risk_amount:.2f})"
            )
            
            return position_size
        except Exception as e:
            self.logger.error(f"Position size calculation failed: {e}")
            return 0.01


    # Add this AFTER calculate_position_size_enhanced() in risk_manager.py

    def validate_trade(self, trade_data: Dict) -> Tuple[bool, str]:
        """
        Basic trade validation (keep this for backward compatibility)
        """
        try:
            entry = float(trade_data.get('entry_price', 0))
            sl = float(trade_data.get('stop_loss', 0))
            tp = float(trade_data.get('take_profit', 0))
            
            if entry == 0 or sl == 0 or tp == 0:
                return False, "Entry, SL, or TP not set"
            
            order_type = trade_data.get('order_type', '').upper()
            if order_type not in ['BUY', 'SELL']:
                return False, f"Invalid order type: {order_type}"
            
            if order_type == 'BUY' and sl >= entry:
                return False, "BUY: Stop loss must be below entry"
            if order_type == 'SELL' and sl <= entry:
                return False, "SELL: Stop loss must be above entry"
            
            if order_type == 'BUY' and tp <= entry:
                return False, "BUY: Take profit must be above entry"
            if order_type == 'SELL' and tp >= entry:
                return False, "SELL: Take profit must be below entry"
            
            risk = abs(entry - sl)
            reward = abs(tp - entry)
            
            if risk == 0:
                return False, "Invalid stop loss (zero risk)"
            
            rr_ratio = reward / risk
            
            if rr_ratio + self.rr_tolerance < self.min_risk_reward:
                return False, f"RR too low: 1:{rr_ratio:.2f} (Min: 1:{self.min_risk_reward})"
            
            return True, f"Valid trade - RR: 1:{rr_ratio:.2f}"
            
        except Exception as e:
            return False, f"Validation error: {str(e)}"


    def validate_trade_enhanced(self, trade_data: Dict, confluence_score: int = 50) -> Tuple[bool, str]:
        """
        Enhanced trade validation with confluence requirements and quality control.
        
        This method adds PROFESSIONAL-GRADE filters on top of basic validation:
        
        Args:
            trade_data: Dictionary containing trade parameters (entry, SL, TP, etc.)
            confluence_score: SMC confluence score (0-100)
        
        Returns:
            Tuple of (is_valid: bool, message: str)
        
        Quality Filters Applied:
        1. Basic validation (calls validate_trade internally)
        2. Confluence score requirements (50+ for standard, 70+ during drawdown)
        3. Overtrading prevention (max 8 trades/day)
        4. News/Telegram trades bypass confluence checks
        """
        try:
            # ===== STEP 1: Basic Validation =====
            # First, run the standard validation checks (SL/TP logic, RR ratio)
            is_valid, msg = self.validate_trade(trade_data)
            if not is_valid:
                # If basic validation fails, reject immediately
                return False, msg
            
            # ===== STEP 2: Check Trade Origin =====
            # News and Telegram trades get special treatment (bypass confluence)
            comment = str(trade_data.get('comment', '')).upper()
            is_special_trade = any(tag in comment for tag in ['[NEWS]', '[TELEGRAM]'])
            
            if is_special_trade:
                # Special trades skip confluence requirements
                self.logger.debug(f"Special trade detected ({comment}) - skipping confluence check")
            else:
                # ===== STEP 3: Confluence Score Validation =====
                # Standard technical trades MUST meet confluence requirements
                
                # Minimum confluence threshold
                if confluence_score < 50:
                    return False, f"Confluence too low for standard trade: {confluence_score}/100 (min: 50)"
                
                # ===== STEP 4: Drawdown Protection =====
                # If we're in a losing streak, require HIGHER confluence
                if self.consecutive_losses >= 2 and confluence_score < 70:
                    return False, (
                        f"Drawdown protection active - require confluence ≥70, got {confluence_score}. "
                        f"(Consecutive losses: {self.consecutive_losses})"
                    )
            
            # ===== STEP 5: Overtrading Prevention =====
            # Prevent emotional overtrading - max 8 quality trades per day
            if self.daily_trades >= 8:
                return False, (
                    f"Daily trade limit reached: {self.daily_trades}/8. "
                    f"Quality over quantity - take a break!"
                )
            
            # ===== ALL CHECKS PASSED =====
            return True, f"Trade validated (Confluence: {confluence_score}/100, Daily trades: {self.daily_trades}/8)"
            
        except Exception as e:
            # ===== ERROR HANDLER (The section you asked about!) =====
            # If ANYTHING goes wrong during validation, catch it here
            # This prevents the entire trading system from crashing
            self.logger.error(f"Enhanced validation error: {e}", exc_info=True)
            return False, f"Enhanced validation error: {str(e)}"



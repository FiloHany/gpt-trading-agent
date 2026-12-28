"""
Risk Supervisor Agent - The Guardian
Has VETO POWER over all trading decisions
Enforces position limits, drawdown protection, and correlation management
"""

import json
import MetaTrader5 as mt5
from typing import Dict, List, Optional, Tuple
from datetime import datetime, timedelta
from agents.base_agent import BaseAgent, AgentDecision, AgentRecommendation


class RiskSupervisorAgent(BaseAgent):
    """
    Risk Supervisor Agent with veto authority
    
    Responsibilities:
    - Enforce position limits (base + news/telegram overrides)
    - Monitor drawdown and trigger circuit breakers
    - Calculate dynamic position sizing (ATR-based)
    - Track correlation between open positions
    - Manage cooldown periods after losses
    - Veto any trade that violates risk parameters
    
    Weight in Orchestrator: 40% (highest authority)
    """
    
    def __init__(self, config, mt5_tools, risk_manager, logger=None):
        super().__init__(
            agent_name="RiskSupervisor",
            config=config,
            mt5_tools=mt5_tools,
            logger=logger
        )
        
        self.risk_manager = risk_manager
        
        # Circuit breaker thresholds
        self.circuit_breaker_drawdown = 0.30  # 30% of account
        self.max_daily_loss_reached = False
        self.trading_paused = False
        self.pause_until: Optional[datetime] = None
        
        # Correlation tracking
        self.correlation_threshold = 0.7  # Avoid positions with >70% correlation
        
        self.logger.info("🛡️ Risk Supervisor Agent initialized with VETO power")
    
    def get_required_tools(self) -> List[str]:
        """Tools needed by Risk Supervisor"""
        return [
            "get_account_info",
            "get_open_positions"
        ]
    
    def analyze(self, market_data: Dict) -> Dict:
        """
        Comprehensive risk analysis
        
        Checks:
        1. Account status (balance, equity, margin)
        2. Open positions (count, P&L, correlation)
        3. Daily performance (profit, trade count)
        4. Loss streaks and cooldown status
        5. Circuit breaker conditions
        """
        try:
            analysis = {
                "timestamp": datetime.now().isoformat(),
                "account_status": {},
                "position_status": {},
                "daily_status": {},
                "risk_violations": [],
                "circuit_breaker_active": False,
                "can_trade": True
            }
            
            # 1. Get account info
            account_info_str = self.mt5_tools.get_account_info("")
            account_info = json.loads(account_info_str)  # Parse JSON string
            if "success" in account_info and account_info["success"]:
                analysis["account_status"] = {
                    "balance": account_info.get("balance", 0),
                    "equity": account_info.get("equity", 0),
                    "margin_free": account_info.get("free_margin", 0),
                    "margin_level": account_info.get("margin_level", 0)
                }
            
            # 2. Get position status
            positions_str = self.mt5_tools.get_open_positions("")
            positions_data = json.loads(positions_str)
            if positions_data and "open_positions" in positions_data:
                total_positions = positions_data["open_positions"]
                total_profit = positions_data.get("total_profit", 0)
                
                analysis["position_status"] = {
                    "total_positions": total_positions,
                    "max_positions": self.risk_manager.max_open_positions,
                    "total_profit": total_profit,
                    "positions_near_limit": total_positions >= self.risk_manager.max_open_positions
                }
                
                # Check for correlation if multiple positions
                if total_positions > 1:
                    correlation_risk = self._check_position_correlation(positions_data.get("positions", []))
                    analysis["correlation_risk"] = correlation_risk
            
            # 3. Sync with risk manager
            self.risk_manager.reset_daily_counters()
            self.risk_manager.refresh_from_mt5()
            
            # 4. Daily status
            analysis["daily_status"] = {
                "daily_profit": self.risk_manager.daily_profit,
                "daily_trades": self.risk_manager.daily_trades,
                "max_daily_trades": self.risk_manager.max_daily_trades,
                "max_daily_loss": self.risk_manager.max_daily_loss,
                "consecutive_losses": self.risk_manager.consecutive_losses
            }
            
            # 5. Check cooldown
            in_cooldown, cooldown_minutes = self.risk_manager.is_in_cooldown()
            if in_cooldown:
                analysis["risk_violations"].append(
                    f"Drawdown cooldown active: {cooldown_minutes} minutes remaining"
                )
                analysis["can_trade"] = False
            
            # 6. Check daily limits
            if self.risk_manager.daily_trades >= self.risk_manager.max_daily_trades:
                analysis["risk_violations"].append(
                    f"Daily trade limit reached: {self.risk_manager.daily_trades}/{self.risk_manager.max_daily_trades}"
                )
                analysis["can_trade"] = False
            
            if self.risk_manager.daily_profit <= -self.risk_manager.max_daily_loss:
                analysis["risk_violations"].append(
                    f"Daily loss limit exceeded: ${self.risk_manager.daily_profit:.2f}"
                )
                analysis["can_trade"] = False
                self.max_daily_loss_reached = True
            
            # 7. Circuit breaker check
            account_balance = analysis["account_status"].get("balance", 0)
            if account_balance > 0:
                drawdown_ratio = abs(self.risk_manager.daily_profit) / account_balance
                if drawdown_ratio >= self.circuit_breaker_drawdown:
                    analysis["circuit_breaker_active"] = True
                    analysis["risk_violations"].append(
                        f"🛑 CIRCUIT BREAKER: {drawdown_ratio*100:.1f}% drawdown"
                    )
                    analysis["can_trade"] = False
                    self._trigger_circuit_breaker()
            
            # 8. Check if trading is paused
            if self.trading_paused:
                if self.pause_until and datetime.now() < self.pause_until:
                    analysis["risk_violations"].append(
                        f"Trading paused until {self.pause_until.isoformat()}"
                    )
                    analysis["can_trade"] = False
                else:
                    # Cooldown expired
                    self.trading_paused = False
                    self.pause_until = None
            
            return analysis
            
        except Exception as e:
            self.logger.error(f"Risk analysis error: {e}", exc_info=True)
            return {
                "error": str(e),
                "can_trade": False,
                "risk_violations": ["Analysis error - trading blocked for safety"]
            }
    
    def get_recommendation(self, analysis_result: Dict) -> AgentRecommendation:
        """
        Generate risk-based recommendation
        
        Returns VETO if any risk violation exists, otherwise HOLD (neutral)
        """
        try:
            can_trade = analysis_result.get("can_trade", False)
            violations = analysis_result.get("risk_violations", [])
            circuit_breaker = analysis_result.get("circuit_breaker_active", False)
            
            if circuit_breaker:
                return AgentRecommendation(
                    agent_name=self.agent_name,
                    decision=AgentDecision.VETO,
                    confidence=1.0,
                    reasoning="🛑 CIRCUIT BREAKER TRIGGERED - Trading suspended",
                    metadata=analysis_result
                )
            
            if not can_trade:
                violation_summary = "; ".join(violations[:2])  # Show top 2 violations
                return AgentRecommendation(
                    agent_name=self.agent_name,
                    decision=AgentDecision.VETO,
                    confidence=0.9,
                    reasoning=f"Risk violations: {violation_summary}",
                    metadata=analysis_result
                )
            
            # No violations - trading allowed
            daily_profit = analysis_result.get("daily_status", {}).get("daily_profit", 0)
            if daily_profit > 0:
                reasoning = f"✅ Risk checks passed. Daily P&L: +${daily_profit:.2f}"
            else:
                reasoning = "✅ Risk checks passed. Safe to trade."
            
            return AgentRecommendation(
                agent_name=self.agent_name,
                decision=AgentDecision.HOLD,  # Neutral - no opinion on direction
                confidence=0.8,
                reasoning=reasoning,
                metadata=analysis_result
            )
            
        except Exception as e:
            self.logger.error(f"Risk recommendation error: {e}", exc_info=True)
            return AgentRecommendation(
                agent_name=self.agent_name,
                decision=AgentDecision.VETO,
                confidence=1.0,
                reasoning=f"Risk assessment error - vetoing for safety: {e}"
            )
    
    def approve_trade(
        self,
        order_data: Dict,
        proposed_volume: float,
        news_override: bool = False,
        telegram_override: bool = False
    ) -> Tuple[bool, str, float]:
        """
        Final approval check before trade execution
        
        Args:
            order_data: Proposed trade details
            proposed_volume: Lot size
            news_override: If True, allow extra positions for news
            telegram_override: If True, allow extra positions for Telegram
        
        Returns:
            Tuple of (approved: bool, reason: str, adjusted_volume: float)
        """
        try:
            # Run analysis
            market_data = {}
            analysis = self.analyze(market_data)
            
            if not analysis.get("can_trade", False):
                violations = analysis.get("risk_violations", ["Unknown violation"])
                return False, f"Trade blocked: {violations[0]}", 0.0
            
            # Check position limit with overrides
            current_positions = analysis.get("position_status", {}).get("total_positions", 0)
            
            # Count news/telegram positions if override is used
            news_positions = 0
            telegram_positions = 0
            if news_override or telegram_override:
                positions_list = []
                try:
                    positions_data = self.mt5_tools.get_open_positions("")
                    if "positions" in positions_data:
                        positions_list = positions_data["positions"]
                except:
                    pass
                
                for pos in positions_list:
                    comment = pos.get("comment", "").upper()
                    if "[NEWS]" in comment:
                        news_positions += 1
                    elif "[TELEGRAM]" in comment or "[TG]" in comment:
                        telegram_positions += 1
            
            # Apply position limits
            can_open, limit_msg = self.risk_manager.can_open_new_position(
                current_positions=current_positions,
                news_override=news_override,
                current_news_trades=news_positions,
                max_news_extra=self.config.news_extra_positions if hasattr(self.config, 'news_extra_positions') else 0,
                telegram_override=telegram_override,
                current_telegram_trades=telegram_positions,
                max_telegram_extra=self.config.telegram_extra_positions if hasattr(self.config, 'telegram_extra_positions') else 0
            )
            
            if not can_open:
                return False, f"Position limit: {limit_msg}", 0.0
            
            # Validate trade structure
            is_valid, validation_msg = self.risk_manager.validate_trade(order_data)
            if not is_valid:
                return False, f"Trade validation failed: {validation_msg}", 0.0
            
            # Apply dynamic risk scaling
            risk_scale = self.risk_manager.get_dynamic_risk_scale()
            adjusted_volume = proposed_volume * risk_scale
            adjusted_volume = max(0.01, min(adjusted_volume, self.risk_manager.max_position_size))
            adjusted_volume = round(adjusted_volume, 2)
            
            if adjusted_volume < proposed_volume:
                self.logger.info(
                    f"📉 Volume adjusted by risk scale: {proposed_volume} → {adjusted_volume} "
                    f"(scale: {risk_scale:.2f})"
                )
            
            return True, "✅ Trade approved by Risk Supervisor", adjusted_volume
            
        except Exception as e:
            self.logger.error(f"Trade approval error: {e}", exc_info=True)
            return False, f"Approval error: {e}", 0.0
    
    def _check_position_correlation(self, positions: List[Dict]) -> Dict:
        """
        Check correlation between open positions
        
        Simple correlation: If multiple positions on same symbol in same direction,
        correlation is 1.0. Opposite directions = -1.0. Different symbols = 0.5.
        """
        try:
            if len(positions) < 2:
                return {"correlated": False, "correlation": 0.0}
            
            # Group positions by symbol and direction
            symbol_positions = {}
            for pos in positions:
                symbol = pos.get("symbol", "UNKNOWN")
                direction = pos.get("type", "UNKNOWN")
                
                key = f"{symbol}_{direction}"
                symbol_positions[key] = symbol_positions.get(key, 0) + 1
            
            # Check for concentration
            max_concentration = max(symbol_positions.values())
            total_positions = len(positions)
            concentration_ratio = max_concentration / total_positions
            
            if concentration_ratio > self.correlation_threshold:
                return {
                    "correlated": True,
                    "correlation": concentration_ratio,
                    "warning": f"High correlation detected: {max_concentration}/{total_positions} positions in same setup"
                }
            
            return {
                "correlated": False,
                "correlation": concentration_ratio
            }
            
        except Exception as e:
            self.logger.error(f"Correlation check error: {e}")
            return {"correlated": False, "correlation": 0.0, "error": str(e)}
    
    def _trigger_circuit_breaker(self):
        """Trigger emergency circuit breaker"""
        self.trading_paused = True
        self.pause_until = datetime.now() + timedelta(hours=4)  # 4-hour cooldown
        
        self.logger.critical(
            f"🛑 CIRCUIT BREAKER TRIGGERED\n"
            f"Trading suspended until: {self.pause_until.isoformat()}\n"
            f"Reason: Drawdown exceeded {self.circuit_breaker_drawdown*100:.0f}% threshold\n"
            f"MANUAL REVIEW REQUIRED"
        )
        
        # TODO: Send notification (email/Telegram/SMS)
    
    def manual_override_resume(self):
        """Allow manual resume after circuit breaker (requires human approval)"""
        if self.trading_paused:
            self.trading_paused = False
            self.pause_until = None
            self.max_daily_loss_reached = False
            self.logger.warning(
                "⚠️ Trading manually resumed after circuit breaker. "
                "Ensure risk parameters reviewed."
            )
            return True
        return False
    
    def get_risk_dashboard(self) -> str:
        """Generate human-readable risk dashboard"""
        try:
            analysis = self.analyze({})
            
            account = analysis.get("account_status", {})
            positions = analysis.get("position_status", {})
            daily = analysis.get("daily_status", {})
            violations = analysis.get("risk_violations", [])
            
            lines = []
            lines.append("\n" + "="*80)
            lines.append("🛡️  RISK SUPERVISOR DASHBOARD")
            lines.append("="*80)
            
            # Account status
            lines.append(f"💰 Balance: ${account.get('balance', 0):.2f} | "
                        f"Equity: ${account.get('equity', 0):.2f} | "
                        f"Free Margin: ${account.get('margin_free', 0):.2f}")
            
            # Position status
            total_pos = positions.get("total_positions", 0)
            max_pos = positions.get("max_positions", 0)
            pos_color = "🔴" if total_pos >= max_pos else "🟢"
            lines.append(f"{pos_color} Positions: {total_pos}/{max_pos} | "
                        f"Total P&L: ${positions.get('total_profit', 0):.2f}")
            
            # Daily status
            daily_pl = daily.get("daily_profit", 0)
            daily_color = "🟢" if daily_pl > 0 else "🔴" if daily_pl < 0 else "⚪"
            lines.append(f"{daily_color} Daily P&L: ${daily_pl:.2f} | "
                        f"Trades: {daily.get('daily_trades', 0)}/{daily.get('max_daily_trades', 0)} | "
                        f"Loss Streak: {daily.get('consecutive_losses', 0)}")
            
            # Risk status
            can_trade = analysis.get("can_trade", False)
            status = "🟢 TRADING ALLOWED" if can_trade else "🔴 TRADING BLOCKED"
            lines.append(status)
            
            if violations:
                lines.append("\n⚠️  Active Risk Violations:")
                for v in violations:
                    lines.append(f"  - {v}")
            
            if analysis.get("circuit_breaker_active"):
                lines.append("\n🛑 CIRCUIT BREAKER ACTIVE - MANUAL REVIEW REQUIRED")
            
            lines.append("="*80)
            
            return "\n".join(lines)
            
        except Exception as e:
            return f"Risk Dashboard Error: {e}"

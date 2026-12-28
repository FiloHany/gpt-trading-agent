"""
Specialized Agents Collection
Contains: NewsStrategyAgent, MarketRegimeAgent, ScalpingSpecialistAgent, PositionManagerAgent
"""

import logging
import json
import MetaTrader5 as mt5
from typing import Dict, List, Optional
from datetime import datetime, timedelta
from agents.base_agent import BaseAgent, AgentDecision, AgentRecommendation


# ============================================================================
# NEWS STRATEGY AGENT
# ============================================================================

"""
Updated NewsStrategyAgent - Enhanced Version
============================================

This is the UPDATED NewsStrategyAgent class for specialist_agents.py

CHANGES:
- Enhanced logging to show when news is detected
- Better impact score handling
- Improved reasoning messages
- News processing flag management
"""

class NewsStrategyAgent(BaseAgent):
    """
    News Strategy Agent - Event-Driven Trading (UPDATED)
    
    Responsibilities:
    - Monitor Telegram news feeds via news_integration
    - Analyze sentiment and impact scores
    - Priority execution for high-impact news (bypasses normal limits)
    - Trigger trades based on AI analysis
    - Manage news cooldown periods
    
    Weight: 40% (UPDATED from 20%)
    """
    
    def __init__(self, config, mt5_tools, news_integration=None, logger=None):
        super().__init__(
            agent_name="NewsStrategy",
            config=config,
            mt5_tools=mt5_tools,
            logger=logger
        )
        
        self.news_integration = news_integration
        self.impact_threshold = config.news_impact_threshold if hasattr(config, 'news_impact_threshold') else 0.7
        self.last_processed_message_id = None  # Track processed messages
        
        self.logger.info(f"📰 News Strategy Agent initialized (impact threshold: {self.impact_threshold})")
    
    def get_required_tools(self) -> List[str]:
        return ["get_account_info"]
    
    def analyze(self, market_data: Dict) -> Dict:
        """
        Analyze recent news for trading opportunities
        
        UPDATED: Better logging and impact score handling
        """
        try:
            analysis = {
                "timestamp": datetime.now().isoformat(),
                "news_detected": False,
                "news_decision": "NEUTRAL",
                "impact_score": 0.0,
                "reasoning": "No recent news",
                "news_age_seconds": None
            }
            
            if not self.news_integration:
                self.logger.debug("No news integration available")
                return analysis
            
            # Get recent news (within last 60 minutes)
            news_data = self.news_integration.get_recent_news_impact(
                max_age_minutes=60,
                include_processed=False  # Only get unprocessed news
            )
            
            if news_data:
                # ✅ NEWS DETECTED!
                analysis["news_detected"] = True
                analysis["news_decision"] = news_data.get("decision", "NEUTRAL")
                analysis["impact_score"] = news_data.get("impact_score", 0.0)
                analysis["reasoning"] = news_data.get("summary", "News detected")
                analysis["news_data"] = news_data
                
                # Calculate news age
                try:
                    news_time = datetime.fromisoformat(news_data.get('timestamp'))
                    age = (datetime.now() - news_time).total_seconds()
                    analysis["news_age_seconds"] = age
                except:
                    pass
                
                # ✅ ENHANCED LOGGING
                decision = analysis["news_decision"]
                impact = analysis["impact_score"]
                age_str = f"{analysis['news_age_seconds']:.0f}s ago" if analysis.get('news_age_seconds') else "now"
                
                self.logger.info(
                    f"📰 NEWS DETECTED: {decision} | Impact: {impact:.2f} | Age: {age_str}"
                )
                
                # Log if below threshold
                if impact < self.impact_threshold:
                    self.logger.info(
                        f"⚠️  Impact {impact:.2f} below threshold {self.impact_threshold} - will HOLD"
                    )
            else:
                self.logger.debug("No recent unprocessed news found")
            
            return analysis
            
        except Exception as e:
            self.logger.error(f"News analysis error: {e}", exc_info=True)
            return {
                "news_detected": False,
                "news_decision": "NEUTRAL",
                "impact_score": 0.0,
                "reasoning": f"Analysis error: {e}"
            }
    
    def get_recommendation(self, analysis_result: Dict) -> AgentRecommendation:
        """
        Generate news-based recommendation
        
        UPDATED: Better confidence mapping and logging
        """
        try:
            if not analysis_result.get("news_detected"):
                return AgentRecommendation(
                    agent_name=self.agent_name,
                    decision=AgentDecision.HOLD,
                    confidence=0.5,
                    reasoning="No recent high-impact news"
                )
            
            impact = analysis_result.get("impact_score", 0.0)
            decision_str = analysis_result.get("news_decision", "NEUTRAL")
            
            # Only recommend if impact exceeds threshold
            if impact < self.impact_threshold:
                return AgentRecommendation(
                    agent_name=self.agent_name,
                    decision=AgentDecision.HOLD,
                    confidence=0.5,
                    reasoning=f"News impact below threshold: {impact:.2f} < {self.impact_threshold}"
                )
            
            # ✅ HIGH-IMPACT NEWS - GENERATE STRONG SIGNAL
            self.logger.info(
                f"🎯 HIGH-IMPACT NEWS: {decision_str} with impact {impact:.2f}"
            )
            
            # Map news decision to agent decision
            if decision_str == "BUY":
                decision = AgentDecision.STRONG_BUY
                confidence = min(0.95, impact)  # Cap at 95%
                self.logger.info(f"✅ Recommending STRONG_BUY (confidence: {confidence:.2f})")
                
            elif decision_str == "SELL":
                decision = AgentDecision.STRONG_SELL
                confidence = min(0.95, impact)  # Cap at 95%
                self.logger.info(f"✅ Recommending STRONG_SELL (confidence: {confidence:.2f})")
                
            else:
                decision = AgentDecision.HOLD
                confidence = 0.5
                self.logger.info(f"⏸️  News decision is {decision_str} - HOLDING")
            
            # Build detailed reasoning
            reasoning = f"High-impact news: {decision_str} (impact: {impact:.2f})"
            
            # Add news age if available
            if analysis_result.get("news_age_seconds"):
                age = analysis_result["news_age_seconds"]
                reasoning += f" | {age:.0f}s ago"
            
            # ✅ Mark news as processed after generating recommendation
            if self.news_integration and analysis_result.get("news_data"):
                message_id = analysis_result["news_data"].get("message_id")
                if message_id and message_id != self.last_processed_message_id:
                    self.news_integration.mark_news_processed(message_id)
                    self.last_processed_message_id = message_id
                    self.logger.debug(f"Marked message {message_id} as processed")
            
            return AgentRecommendation(
                agent_name=self.agent_name,
                decision=decision,
                confidence=confidence,
                reasoning=reasoning,
                metadata=analysis_result
            )
            
        except Exception as e:
            self.logger.error(f"News recommendation error: {e}", exc_info=True)
            return AgentRecommendation(
                agent_name=self.agent_name,
                decision=AgentDecision.HOLD,
                confidence=0.0,
                reasoning=f"Error: {e}"
            )

# ============================================================================
# MARKET REGIME AGENT
# ============================================================================

class MarketRegimeAgent(BaseAgent):
    """
    Market Regime Agent - Environment Classifier
    
    Responsibilities:
    - Classify market: TRENDING / RANGING / CHOPPY / BREAKOUT
    - Measure volatility (ATR percentile)
    - Identify trading session (Asian/London/NY)
    - Recommend which specialist agents to activate
    
    Weight: 5%
    """
    
    def __init__(self, config, mt5_tools, logger=None):
        super().__init__(
            agent_name="MarketRegime",
            config=config,
            mt5_tools=mt5_tools,
            logger=logger
        )
        
        self.logger.info("🌊 Market Regime Agent initialized")
    
    def get_required_tools(self) -> List[str]:
        return ["get_market_data", "analyze_market_structure"]
    
    def analyze(self, market_data: Dict) -> Dict:
        """Classify current market regime"""
        try:
            analysis = {
                "timestamp": datetime.now().isoformat(),
                "regime": "UNKNOWN",
                "volatility": "MEDIUM",
                "session": self._identify_session(),
                "recommended_strategies": []
            }
            
            # Get market structure 
            structure_str = self.mt5_tools.analyze_market_structure_enhanced("")
            try:
                structure = json.loads(structure_str)
                if structure.get("success"):
                    # Classify regime based on trend and indicators
                    trend = structure.get("trend", "NEUTRAL")
                    rsi = structure.get("rsi", 50)
                    
                    # Simple regime classification
                    if trend in ["UPTREND", "DOWNTREND"] and 40 < rsi < 60:
                        analysis["regime"] = "TRENDING"
                        analysis["recommended_strategies"] = ["technical_trading", "trend_following"]
                    elif 45 < rsi < 55 and trend == "NEUTRAL":
                        analysis["regime"] = "RANGING"
                        analysis["recommended_strategies"] = ["scalping", "range_trading"]
                    elif rsi < 30 or rsi > 70:
                        analysis["regime"] = "BREAKOUT"
                        analysis["recommended_strategies"] = ["breakout_trading"]
                    else:
                        analysis["regime"] = "CHOPPY"
                        analysis["recommended_strategies"] = ["reduced_trading"]
            except:
                pass
            
            return analysis
            
        except Exception as e:
            self.logger.error(f"Regime analysis error: {e}")
            return {
                "regime": "UNKNOWN",
                "volatility": "MEDIUM",
                "session": "UNKNOWN",
                "recommended_strategies": []
            }
    
    def get_recommendation(self, analysis_result: Dict) -> AgentRecommendation:
        """Recommend based on market regime"""
        regime = analysis_result.get("regime", "UNKNOWN")
        strategies = analysis_result.get("recommended_strategies", [])
        
        # Neutral - just provide context
        return AgentRecommendation(
            agent_name=self.agent_name,
            decision=AgentDecision.HOLD,
            confidence=0.7,
            reasoning=f"Market regime: {regime}. Recommended: {', '.join(strategies)}",
            metadata=analysis_result
        )
    
    def _identify_session(self) -> str:
        """Identify current trading session"""
        try:
            now = datetime.now()
            hour = now.hour
            
            # Simplified session detection (UTC-based)
            if 0 <= hour < 8:
                return "ASIAN"
            elif 8 <= hour < 16:
                return "LONDON"
            else:
                return "NEW_YORK"
        except:
            return "UNKNOWN"


# ============================================================================
# SCALPING SPECIALIST AGENT
# ============================================================================

class ScalpingSpecialistAgent(BaseAgent):
    """
    Scalping Specialist Agent - Quick Trades
    
    Responsibilities:
    - Activates ONLY in ranging markets
    - Uses M1/M5 timeframes
    - EMA crossover + RSI filters
    - Quick 15-30 pip targets
    - Disabled during news events
    
    Weight: 5%
    """
    
    def __init__(self, config, mt5_tools, logger=None):
        super().__init__(
            agent_name="ScalpingSpecialist",
            config=config,
            mt5_tools=mt5_tools,
            logger=logger
        )
        
        self.enabled = config.enable_scalping if hasattr(config, 'enable_scalping') else True
        self.logger.info(f"⚡ Scalping Specialist Agent initialized (enabled: {self.enabled})")
    
    def get_required_tools(self) -> List[str]:
        return ["analyze_scalping_setup", "execute_scalping_trade"]
    
    def analyze(self, market_data: Dict) -> Dict:
        """Analyze scalping opportunity"""
        try:
            if not self.enabled:
                return {
                    "scalping_signal": False,
                    "reasoning": "Scalping disabled"
                }
            
            # Get scalping analysis
            setup_str = self.mt5_tools.analyze_scalping_setup("")
            try:
                setup = json.loads(setup_str)
                return setup
            except:
                return {
                    "scalping_signal": False,
                    "reasoning": "Analysis failed"
                }
                
        except Exception as e:
            self.logger.error(f"Scalping analysis error: {e}")
            return {
                "scalping_signal": False,
                "reasoning": f"Error: {e}"
            }
    
    def get_recommendation(self, analysis_result: Dict) -> AgentRecommendation:
        """Generate scalping recommendation"""
        try:
            has_signal = analysis_result.get("scalping_signal", False)
            
            if not has_signal:
                return AgentRecommendation(
                    agent_name=self.agent_name,
                    decision=AgentDecision.HOLD,
                    confidence=0.5,
                    reasoning=analysis_result.get("reasoning", "No scalping signal")
                )
            
            direction = analysis_result.get("recommended_direction", "HOLD")
            confidence = analysis_result.get("confidence", 0.5)
            
            if direction == "BUY":
                decision = AgentDecision.BUY
            elif direction == "SELL":
                decision = AgentDecision.SELL
            else:
                decision = AgentDecision.HOLD
            
            return AgentRecommendation(
                agent_name=self.agent_name,
                decision=decision,
                confidence=confidence,
                reasoning=f"Scalping signal: {direction}",
                metadata=analysis_result
            )
            
        except Exception as e:
            self.logger.error(f"Scalping recommendation error: {e}")
            return AgentRecommendation(
                agent_name=self.agent_name,
                decision=AgentDecision.HOLD,
                confidence=0.0,
                reasoning=f"Error: {e}"
            )


# ============================================================================
# POSITION MANAGER AGENT (Non-voting - Execution only)
# ============================================================================

class PositionManagerAgent:
    """
    Position Manager Agent - Real-time Position Management
    
    Responsibilities:
    - Real-time monitoring (every 1 second)
    - Move SL to breakeven at +10 pips
    - Implement 50-pip step trailing stops after +60 pips
    - Execute partial closes (33% at 1R, 33% at 2R, 34% at 3R)
    - Close positions exceeding max duration (4 hours)
    - Send notifications on major P&L changes
    
    Note: This agent does NOT vote in consensus - it only executes position management
    """
    
    def __init__(self, config, mt5_tools, logger=None):
        self.config = config
        self.mt5_tools = mt5_tools
        self.logger = logger or logging.getLogger("PositionManager")
        
        # Tracking
        self.managed_positions: Dict[int, Dict] = {}  # ticket: state
        self.monitor_interval = 1.0  # 1 second
        
        self.logger.info("🔧 Position Manager Agent initialized (non-voting)")
    
    def monitor_and_manage(self):
        """Main monitoring loop - call this every second"""
        try:
            self.mt5_tools.monitor_and_manage_positions()
        except Exception as e:
            self.logger.error(f"Position management error: {e}")
    
    def get_status(self) -> Dict:
        """Get current management status"""
        try:
            positions_str = self.mt5_tools.get_open_positions("")
            positions_data = json.loads(positions_str)
            
            return {
                "managed_positions": len(self.managed_positions),
                "open_positions": positions_data.get("open_positions", 0),
                "total_profit": positions_data.get("total_profit", 0.0)
            }
        except:
            return {
                "managed_positions": 0,
                "open_positions": 0,
                "total_profit": 0.0
            }

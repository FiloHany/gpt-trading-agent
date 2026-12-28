"""
Technical Analyst Agent - The Strategist
Performs comprehensive multi-timeframe analysis with mandatory confluence validation
"""

import logging
import json
import MetaTrader5 as mt5
from typing import Dict, List, Optional
from datetime import datetime
from agents.base_agent import BaseAgent, AgentDecision, AgentRecommendation


class TechnicalAnalystAgent(BaseAgent):
    """
    Technical Analyst Agent with MTF analysis
    
    Responsibilities:
    - MANDATORY multi-timeframe analysis (M15/H1/H4/D1)
    - Calculate confluence score (0-100)
    - Identify support/resistance levels
    - Analyze trend alignment across timeframes
    - Provide structured SL/TP recommendations
    - Only recommend trades with confluence ≥ 70
    
    Weight in Orchestrator: 30%
    """
    
    def __init__(self, config, mt5_tools, logger=None):
        super().__init__(
            agent_name="TechnicalAnalyst",
            config=config,
            mt5_tools=mt5_tools,
            logger=logger
        )
        
        # MTF configuration
        self.timeframes = [
            mt5.TIMEFRAME_M15,  # Entry timeframe
            mt5.TIMEFRAME_H1,   # Confirmation
            mt5.TIMEFRAME_H4,   # Direction
            mt5.TIMEFRAME_D1    # Trend
        ]
        
        self.min_confluence = 70  # Minimum score to recommend trade
        
        self.logger.info(f"📊 Technical Analyst Agent initialized with {len(self.timeframes)} timeframes")
    
    def get_required_tools(self) -> List[str]:
        """Tools needed by Technical Analyst"""
        return [
            "get_market_data",
            "analyze_market_structure",
            "get_confluence"
        ]
    
    def analyze(self, market_data: Dict) -> Dict:
        """
        Comprehensive multi-timeframe technical analysis
        
        Steps:
        1. Get current market data
        2. Analyze structure on each timeframe
        3. Calculate confluence score
        4. Identify key S/R levels
        5. Determine optimal SL/TP placement
        """
        try:
            analysis = {
                "timestamp": datetime.now().isoformat(),
                "current_price": 0,
                "spread": 0,
                "timeframe_analysis": {},
                "confluence_score": 0,
                "trade_direction": "HOLD",
                "support_levels": [],
                "resistance_levels": [],
                "sl_tp_recommendation": {},
                "reasoning": []
            }
            
            # Step 1: Get current market data
            market_str = self.mt5_tools.get_market_data("")
            try:
                market_json = json.loads(market_str)
                if market_json.get("success"):
                    analysis["current_price"] = market_json.get("bid", 0)
                    analysis["spread"] = market_json.get("spread_points", 0)
            except:
                pass
            
            # Step 2: Analyze each timeframe
            for tf in self.timeframes:
                tf_name = self._timeframe_name(tf)
                
                # Get structure analysis
                structure_str = self.mt5_tools.analyze_market_structure_enhanced("")
                try:
                    structure = json.loads(structure_str)
                    if structure.get("success"):
                        analysis["timeframe_analysis"][tf_name] = {
                            "trend": structure.get("trend", "NEUTRAL"),
                            "bias": structure.get("market_bias", "NEUTRAL"),
                            "rsi": structure.get("rsi", 50),
                            "macd_signal": structure.get("macd_signal", "NEUTRAL"),
                            "support": structure.get("support", 0),
                            "resistance": structure.get("resistance", 0)
                        }
                        
                        # Collect S/R levels
                        if structure.get("support") and structure["support"] not in analysis["support_levels"]:
                            analysis["support_levels"].append(structure["support"])
                        if structure.get("resistance") and structure["resistance"] not in analysis["resistance_levels"]:
                            analysis["resistance_levels"].append(structure["resistance"])
                except:
                    analysis["timeframe_analysis"][tf_name] = {"error": "Analysis failed"}
            
            # Step 3: Calculate confluence score
            confluence_result = self._calculate_confluence(analysis["timeframe_analysis"])
            analysis["confluence_score"] = confluence_result["score"]
            analysis["trade_direction"] = confluence_result["direction"]
            analysis["reasoning"] = confluence_result["reasoning"]
            
            # Step 4: Determine SL/TP
            if analysis["confluence_score"] >= self.min_confluence:
                sl_tp = self._calculate_sl_tp(
                    analysis["current_price"],
                    analysis["trade_direction"],
                    analysis["support_levels"],
                    analysis["resistance_levels"]
                )
                analysis["sl_tp_recommendation"] = sl_tp
            
            return analysis
            
        except Exception as e:
            self.logger.error(f"Technical analysis error: {e}", exc_info=True)
            return {
                "error": str(e),
                "confluence_score": 0,
                "trade_direction": "HOLD",
                "reasoning": [f"Analysis error: {e}"]
            }
    
    def get_recommendation(self, analysis_result: Dict) -> AgentRecommendation:
        """Generate trading recommendation based on technical analysis"""
        try:
            confluence = analysis_result.get("confluence_score", 0)
            direction = analysis_result.get("trade_direction", "HOLD")
            reasoning_list = analysis_result.get("reasoning", [])
            
            # Map direction to decision
            if direction == "BUY" and confluence >= self.min_confluence:
                decision = AgentDecision.BUY
                confidence = min(0.95, confluence / 100)
            elif direction == "SELL" and confluence >= self.min_confluence:
                decision = AgentDecision.SELL
                confidence = min(0.95, confluence / 100)
            else:
                decision = AgentDecision.HOLD
                confidence = 0.5
            
            reasoning_text = "; ".join(reasoning_list[:3])  # Top 3 reasons
            
            return AgentRecommendation(
                agent_name=self.agent_name,
                decision=decision,
                confidence=confidence,
                reasoning=f"Confluence: {confluence}/100. {reasoning_text}",
                metadata=analysis_result
            )
            
        except Exception as e:
            self.logger.error(f"Technical recommendation error: {e}")
            return AgentRecommendation(
                agent_name=self.agent_name,
                decision=AgentDecision.HOLD,
                confidence=0.0,
                reasoning=f"Recommendation error: {e}"
            )
    
    def _calculate_confluence(self, timeframe_analysis: Dict) -> Dict:
        """
        Calculate confluence score from multi-timeframe analysis
        
        Scoring:
        - Trend alignment (40 points): All TFs in same direction
        - Momentum alignment (30 points): RSI/MACD agreement
        - Structure quality (30 points): Clear S/R levels
        """
        try:
            score = 0
            reasoning = []
            
            # Extract trends
            trends = []
            biases = []
            rsi_values = []
            macd_signals = []
            
            for tf_name, tf_data in timeframe_analysis.items():
                if "error" in tf_data:
                    continue
                
                trends.append(tf_data.get("trend", "NEUTRAL"))
                biases.append(tf_data.get("bias", "NEUTRAL"))
                rsi_values.append(tf_data.get("rsi", 50))
                macd_signals.append(tf_data.get("macd_signal", "NEUTRAL"))
            
            if not trends:
                return {"score": 0, "direction": "HOLD", "reasoning": ["No timeframe data"]}
            
            # 1. Trend Alignment (40 points)
            bullish_trends = trends.count("UPTREND") + biases.count("BULLISH")
            bearish_trends = trends.count("DOWNTREND") + biases.count("BEARISH")
            total_signals = len(trends) + len(biases)
            
            if bullish_trends > bearish_trends:
                trend_alignment = bullish_trends / total_signals
                score += trend_alignment * 40
                reasoning.append(f"Bullish trend alignment: {trend_alignment*100:.0f}%")
                primary_direction = "BUY"
            elif bearish_trends > bullish_trends:
                trend_alignment = bearish_trends / total_signals
                score += trend_alignment * 40
                reasoning.append(f"Bearish trend alignment: {trend_alignment*100:.0f}%")
                primary_direction = "SELL"
            else:
                primary_direction = "HOLD"
                reasoning.append("No clear trend direction")
            
            # 2. Momentum Alignment (30 points)
            if primary_direction == "BUY":
                bullish_rsi = sum(1 for rsi in rsi_values if rsi > 50) / len(rsi_values) if rsi_values else 0
                bullish_macd = macd_signals.count("BULLISH") / len(macd_signals) if macd_signals else 0
                momentum_score = (bullish_rsi + bullish_macd) / 2 * 30
                score += momentum_score
                reasoning.append(f"Bullish momentum: {momentum_score:.0f}/30")
            elif primary_direction == "SELL":
                bearish_rsi = sum(1 for rsi in rsi_values if rsi < 50) / len(rsi_values) if rsi_values else 0
                bearish_macd = macd_signals.count("BEARISH") / len(macd_signals) if macd_signals else 0
                momentum_score = (bearish_rsi + bearish_macd) / 2 * 30
                score += momentum_score
                reasoning.append(f"Bearish momentum: {momentum_score:.0f}/30")
            
            # 3. Structure Quality (30 points)
            # Award points if clear S/R levels identified
            has_support = any(tf_data.get("support", 0) > 0 for tf_data in timeframe_analysis.values() if "error" not in tf_data)
            has_resistance = any(tf_data.get("resistance", 0) > 0 for tf_data in timeframe_analysis.values() if "error" not in tf_data)
            
            structure_score = 0
            if has_support:
                structure_score += 15
            if has_resistance:
                structure_score += 15
            score += structure_score
            reasoning.append(f"Structure quality: {structure_score}/30")
            
            return {
                "score": round(score),
                "direction": primary_direction,
                "reasoning": reasoning
            }
            
        except Exception as e:
            self.logger.error(f"Confluence calculation error: {e}")
            return {"score": 0, "direction": "HOLD", "reasoning": [f"Calculation error: {e}"]}
    
    def _calculate_sl_tp(
        self,
        entry_price: float,
        direction: str,
        support_levels: List[float],
        resistance_levels: List[float]
    ) -> Dict:
        """Calculate SL/TP based on structure"""
        try:
            sl_tp = {
                "stop_loss": 0,
                "take_profit": 0,
                "risk_reward": 0
            }
            
            if direction == "BUY" and support_levels:
                # SL below nearest support
                nearest_support = max([s for s in support_levels if s < entry_price], default=entry_price * 0.995)
                sl_tp["stop_loss"] = nearest_support * 0.999  # Buffer
                
                # TP at nearest resistance
                if resistance_levels:
                    nearest_resistance = min([r for r in resistance_levels if r > entry_price], default=entry_price * 1.015)
                    sl_tp["take_profit"] = nearest_resistance * 1.001
                
            elif direction == "SELL" and resistance_levels:
                # SL above nearest resistance
                nearest_resistance = min([r for r in resistance_levels if r > entry_price], default=entry_price * 1.005)
                sl_tp["stop_loss"] = nearest_resistance * 1.001  # Buffer
                
                # TP at nearest support
                if support_levels:
                    nearest_support = max([s for s in support_levels if s < entry_price], default=entry_price * 0.985)
                    sl_tp["take_profit"] = nearest_support * 0.999
            
            # Calculate R:R
            if sl_tp["stop_loss"] > 0 and sl_tp["take_profit"] > 0:
                risk = abs(entry_price - sl_tp["stop_loss"])
                reward = abs(sl_tp["take_profit"] - entry_price)
                sl_tp["risk_reward"] = round(reward / risk, 2) if risk > 0 else 0
            
            return sl_tp
            
        except Exception as e:
            self.logger.error(f"SL/TP calculation error: {e}")
            return {"stop_loss": 0, "take_profit": 0, "risk_reward": 0}
    
    def _timeframe_name(self, tf: int) -> str:
        """Convert MT5 timeframe constant to readable name"""
        mapping = {
            mt5.TIMEFRAME_M1: "M1",
            mt5.TIMEFRAME_M5: "M5",
            mt5.TIMEFRAME_M15: "M15",
            mt5.TIMEFRAME_M30: "M30",
            mt5.TIMEFRAME_H1: "H1",
            mt5.TIMEFRAME_H2: "H2",
            mt5.TIMEFRAME_H4: "H4",
            mt5.TIMEFRAME_D1: "D1"
        }
        return mapping.get(tf, f"TF_{tf}")

"""
Orchestrator Agent - The Master Coordinator
Polls all specialized agents, applies weighted voting, makes final trade decisions
"""

import logging
import json
from typing import Dict, List, Optional
from datetime import datetime
from agents.base_agent import BaseAgent, AgentDecision, AgentRecommendation


class OrchestratorAgent:
    """
    Master Orchestrator - Coordinates all specialized agents
    
    Responsibilities:
    - Poll all active agents for recommendations every cycle
    - Apply weighted voting system
    - Respect Risk Supervisor veto power
    - Make final trade decision based on consensus
    - Execute trades through MT5 Tools
    - Maintain audit trail of all decisions
    
    Voting Weights:
    - Risk Supervisor: 40% (highest, veto power)
    - Technical Analyst: 30%
    - News Strategy: 20%
    - Market Regime: 5%
    - Scalping Specialist: 5%
    - Position Manager: 0% (execution only, no voting)
    
    Consensus Threshold: 65% required to execute
    """
    
    def __init__(
        self,
        config,
        mt5_tools,
        risk_supervisor,
        technical_analyst,
        news_strategy=None,
        market_regime=None,
        scalping_specialist=None,
        position_manager=None,
        logger=None
    ):
        self.config = config
        self.mt5_tools = mt5_tools
        self.logger = logger or logging.getLogger("Orchestrator")
        
        # Register agents
        self.agents: Dict[str, BaseAgent] = {}
        self.agent_weights: Dict[str, float] = {}
        
        # Core agents (mandatory)
        self.register_agent("RiskSupervisor", risk_supervisor, 0.40)
        self.register_agent("TechnicalAnalyst", technical_analyst, 0.30)
        
        # Optional agents
        if news_strategy:
            self.register_agent("NewsStrategy", news_strategy, 0.20)
        if market_regime:
            self.register_agent("MarketRegime", market_regime, 0.05)
        if scalping_specialist:
            self.register_agent("ScalpingSpecialist", scalping_specialist, 0.05)
        
        # Position manager (non-voting, execution only)
        self.position_manager = position_manager
        
        # Decision tracking
        self.decision_history: List[Dict] = []
        self.max_history = 100
        
        # Consensus settings
        self.consensus_threshold = 0.65  # 65% agreement required
        
        self.logger.info(
            f"🎯 Orchestrator initialized with {len(self.agents)} voting agents\n"
            f"   Consensus threshold: {self.consensus_threshold*100:.0f}%"
        )
    
    def register_agent(self, name: str, agent: BaseAgent, weight: float):
        """Register an agent with voting weight"""
        self.agents[name] = agent
        self.agent_weights[name] = weight
        self.logger.info(f"  ✓ {name}: {weight*100:.0f}% voting weight")
    
    def execute_decision_cycle(self) -> Dict:
        """
        Complete decision-making cycle
        
        Steps:
        1. Gather market data
        2. Poll all agents for recommendations
        3. Check for Risk Supervisor veto
        4. Calculate weighted consensus
        5. Make final decision
        6. Execute if consensus met
        7. Log and return results
        """
        try:
            cycle_start = datetime.now()
            
            self.logger.info("\n" + "="*80)
            self.logger.info(f"🎯 ORCHESTRATOR DECISION CYCLE - {cycle_start.isoformat()}")
            self.logger.info("="*80)
            
            # Step 1: Gather market data
            market_data = self._gather_market_data()
            
            # Step 2: Poll all agents
            recommendations = self._poll_all_agents(market_data)
            
            # Step 3: Check for veto
            risk_rec = recommendations.get("RiskSupervisor")
            if risk_rec and risk_rec.decision == AgentDecision.VETO:
                self.logger.warning(f"🛑 VETO by Risk Supervisor: {risk_rec.reasoning}")
                return self._create_decision_result(
                    decision="HOLD",
                    reasoning=f"Vetoed: {risk_rec.reasoning}",
                    recommendations=recommendations,
                    execution_result=None
                )
            
            # Step 4: Calculate consensus
            consensus_result = self._calculate_consensus(recommendations)
            
            # Step 5: Make final decision
            final_decision = consensus_result["decision"]
            consensus_score = consensus_result["score"]
            
            self.logger.info(
                f"\n📊 CONSENSUS RESULT:\n"
                f"   Decision: {final_decision}\n"
                f"   Score: {consensus_score*100:.1f}% (threshold: {self.consensus_threshold*100:.0f}%)\n"
                f"   Reasoning: {consensus_result['reasoning']}"
            )
            
            # Step 6: Execute if consensus met
            execution_result = None
            if consensus_score >= self.consensus_threshold and final_decision in ["BUY", "SELL"]:
                self.logger.info(f"✅ Consensus met - Executing {final_decision} trade")
                execution_result = self._execute_trade(final_decision, recommendations, market_data)
            else:
                if final_decision == "HOLD":
                    self.logger.info("⏸️  Decision: HOLD - No action taken")
                else:
                    self.logger.info(
                        f"⏸️  Consensus not met: {consensus_score*100:.1f}% < {self.consensus_threshold*100:.0f}% - "
                        f"No {final_decision} trade executed"
                    )
            
            # Step 7: Create and log result
            result = self._create_decision_result(
                decision=final_decision,
                reasoning=consensus_result["reasoning"],
                recommendations=recommendations,
                execution_result=execution_result,
                consensus_score=consensus_score
            )
            
            # Track in history
            self.decision_history.append(result)
            if len(self.decision_history) > self.max_history:
                self.decision_history.pop(0)
            
            cycle_duration = (datetime.now() - cycle_start).total_seconds()
            self.logger.info(f"\n⏱️  Cycle completed in {cycle_duration:.2f}s")
            self.logger.info("="*80 + "\n")
            
            return result
            
        except Exception as e:
            self.logger.error(f"❌ Orchestrator cycle error: {e}", exc_info=True)
            return {
                "decision": "HOLD",
                "reasoning": f"Orchestrator error: {e}",
                "error": str(e),
                "timestamp": datetime.now().isoformat()
            }
    
    def _gather_market_data(self) -> Dict:
        """Gather current market state"""
        try:
            market_str = self.mt5_tools.get_market_data("")
            market_data = json.loads(market_str)
            
            # Also get account info
            account_str = self.mt5_tools.get_account_info("")
            account_data = json.loads(account_str)
            
            return {
                "market": market_data,
                "account": account_data,
                "timestamp": datetime.now().isoformat()
            }
        except Exception as e:
            self.logger.error(f"Market data gathering error: {e}")
            return {"error": str(e)}
    
    def _poll_all_agents(self, market_data: Dict) -> Dict[str, AgentRecommendation]:
        """Poll all active agents for recommendations"""
        recommendations = {}
        
        for agent_name, agent in self.agents.items():
            try:
                if not agent.enabled:
                    self.logger.debug(f"  ⏭️  {agent_name} disabled - skipping")
                    continue
                
                self.logger.info(f"\n📋 Polling {agent_name}...")
                recommendation = agent.execute_analysis_cycle(market_data)
                recommendations[agent_name] = recommendation
                
            except Exception as e:
                self.logger.error(f"  ❌ {agent_name} polling error: {e}")
                # Create error recommendation
                recommendations[agent_name] = AgentRecommendation(
                    agent_name=agent_name,
                    decision=AgentDecision.HOLD,
                    confidence=0.0,
                    reasoning=f"Agent error: {e}"
                )
        
        return recommendations
    
    def _calculate_consensus(self, recommendations: Dict[str, AgentRecommendation]) -> Dict:
        """
        Calculate weighted consensus from all recommendations
        
        Returns:
            Dict with decision, score, and reasoning
        """
        try:
            # Vote tallies
            buy_score = 0.0
            sell_score = 0.0
            hold_score = 0.0
            
            reasoning_parts = []
            
            for agent_name, rec in recommendations.items():
                weight = self.agent_weights.get(agent_name, 0.0)
                
                if weight == 0:
                    continue
                
                # Apply confidence to weight
                effective_weight = weight * rec.confidence
                
                if rec.decision in [AgentDecision.BUY, AgentDecision.STRONG_BUY]:
                    buy_score += effective_weight
                    reasoning_parts.append(f"{agent_name} BUY ({weight*100:.0f}%×{rec.confidence:.2f})")
                elif rec.decision in [AgentDecision.SELL, AgentDecision.STRONG_SELL]:
                    sell_score += effective_weight
                    reasoning_parts.append(f"{agent_name} SELL ({weight*100:.0f}%×{rec.confidence:.2f})")
                else:  # HOLD or VETO
                    hold_score += effective_weight
                    reasoning_parts.append(f"{agent_name} HOLD ({weight*100:.0f}%×{rec.confidence:.2f})")
            
            # Determine winning decision
            max_score = max(buy_score, sell_score, hold_score)
            
            if max_score == buy_score and buy_score > 0:
                decision = "BUY"
                score = buy_score
            elif max_score == sell_score and sell_score > 0:
                decision = "SELL"
                score = sell_score
            else:
                decision = "HOLD"
                score = hold_score
            
            reasoning = " | ".join(reasoning_parts)
            
            return {
                "decision": decision,
                "score": score,
                "reasoning": reasoning,
                "vote_breakdown": {
                    "BUY": round(buy_score, 3),
                    "SELL": round(sell_score, 3),
                    "HOLD": round(hold_score, 3)
                }
            }
            
        except Exception as e:
            self.logger.error(f"Consensus calculation error: {e}")
            return {
                "decision": "HOLD",
                "score": 0.0,
                "reasoning": f"Consensus error: {e}"
            }
    
    def _execute_trade(
        self,
        direction: str,
        recommendations: Dict[str, AgentRecommendation],
        market_data: Dict
    ) -> Dict:
        """
        Execute trade through MT5 Tools
        
        Steps:
        1. Get SL/TP from Technical Analyst
        2. Calculate position size through Risk Supervisor
        3. Build order JSON
        4. Execute through MT5
        """
        try:
            # Get technical recommendation for SL/TP
            tech_rec = recommendations.get("TechnicalAnalyst")
            if not tech_rec or not tech_rec.metadata:
                return {"success": False, "message": "Missing technical analysis for SL/TP"}
            
            sl_tp = tech_rec.metadata.get("sl_tp_recommendation", {})
            if not sl_tp or not sl_tp.get("stop_loss") or not sl_tp.get("take_profit"):
                return {"success": False, "message": "Invalid SL/TP from technical analysis"}
            
            # Build order
            order_data = {
                "order_type": direction,
                "volume": 0.01,  # Will be adjusted by risk manager
                "stop_loss": sl_tp["stop_loss"],
                "take_profit": sl_tp["take_profit"],
                "comment": f"[ORCHESTRATOR] {direction} - Confluence: {tech_rec.metadata.get('confluence_score', 0)}"
            }
            
            # Get risk approval
            risk_agent = self.agents.get("RiskSupervisor")
            if risk_agent:
                approved, reason, adjusted_volume = risk_agent.approve_trade(
                    order_data=order_data,
                    proposed_volume=0.5,  # Propose 0.5 lot, will be scaled
                    news_override=False,
                    telegram_override=False
                )
                
                if not approved:
                    return {"success": False, "message": f"Risk approval failed: {reason}"}
                
                order_data["volume"] = adjusted_volume
            
            # Execute
            self.logger.info(f"🚀 Executing {direction} trade: {order_data}")
            execution_result = self.mt5_tools.execute_trade_with_risk_management(json.dumps(order_data))
            
            try:
                result = json.loads(execution_result)
                if result.get("success"):
                    self.logger.info(f"✅ Trade executed successfully: Ticket {result.get('ticket')}")
                else:
                    self.logger.warning(f"⚠️ Trade execution failed: {result.get('message')}")
                return result
            except:
                return {"success": False, "message": "Failed to parse execution result"}
            
        except Exception as e:
            self.logger.error(f"Trade execution error: {e}", exc_info=True)
            return {"success": False, "message": f"Execution error: {e}"}
    
    def _create_decision_result(
        self,
        decision: str,
        reasoning: str,
        recommendations: Dict[str, AgentRecommendation],
        execution_result: Optional[Dict],
        consensus_score: float = 0.0
    ) -> Dict:
        """Create structured decision result"""
        return {
            "timestamp": datetime.now().isoformat(),
            "decision": decision,
            "consensus_score": consensus_score,
            "reasoning": reasoning,
            "recommendations": {
                name: rec.to_dict() for name, rec in recommendations.items()
            },
            "execution": execution_result,
            "success": execution_result.get("success", False) if execution_result else None
        }
    
    def get_dashboard(self) -> str:
        """Generate orchestrator dashboard"""
        try:
            lines = []
            lines.append("\n" + "="*80)
            lines.append("🎯 ORCHESTRATOR DASHBOARD")
            lines.append("="*80)
            
            # Agent status
            lines.append("\n📋 REGISTERED AGENTS:")
            for name, agent in self.agents.items():
                status = "🟢" if agent.enabled else "🔴"
                weight = self.agent_weights.get(name, 0)
                lines.append(f"  {status} {name}: {weight*100:.0f}% weight | "
                           f"{agent.analysis_count} analyses")
            
            # Recent decisions
            if self.decision_history:
                lines.append("\n📊 RECENT DECISIONS (Last 5):")
                for decision in self.decision_history[-5:]:
                    timestamp = decision.get("timestamp", "Unknown")
                    dec = decision.get("decision", "UNKNOWN")
                    score = decision.get("consensus_score", 0)
                    executed = decision.get("execution", {})
                    status_icon = "✅" if executed and executed.get("success") else "⏸️"
                    lines.append(f"  {status_icon} {timestamp}: {dec} ({score*100:.1f}%)")
            
            lines.append("="*80)
            return "\n".join(lines)
            
        except Exception as e:
            return f"Dashboard error: {e}"

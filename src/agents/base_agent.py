"""
Base Agent Class for Multi-Agent Trading System
Provides common interface and utilities for all specialized agents
"""

import logging
from abc import ABC, abstractmethod
from typing import Dict, Optional, List, Tuple
from datetime import datetime
from enum import Enum


class AgentDecision(Enum):
    """Standardized agent decision types"""
    STRONG_BUY = "STRONG_BUY"
    BUY = "BUY"
    HOLD = "HOLD"
    SELL = "SELL"
    STRONG_SELL = "STRONG_SELL"
    VETO = "VETO"  # For Risk Supervisor


class AgentRecommendation:
    """Structured agent recommendation"""

    def __init__(
        self,
        agent_name: str,
        decision: AgentDecision,
        confidence: float, # 0.0 -> 1.0
        reasoning: str,
        metadata: Optional[Dict] = None
    ):
        self.agent_name = agent_name
        self.decision = decision
        self.confidence = confidence
        self.reasoning = reasoning
        self.metadata = metadata or {}
        self.timestamp = datetime.now()

    def to_dict(self) -> Dict:
        """Convert to dictionary for logging/serialization"""
        return {
            "agent_name": self.agent_name,
            "decision": self.decision.value,
            "confidence": self.confidence,
            "reasoning": self.reasoning,
            "metadata": self.metadata,
            "timestamp": self.timestamp.isoformat()
        }
    
    def __repr__(self) -> str:
        return (
            f"AgentRecommendation(agent={self.agent_name}, "
            f"decision={self.decision.value}, "
            f"confidence={self.confidence:.2f})"
        )
        

class BaseAgent(ABC):
    """
    Abstract base class for all trading agents
    
    All specialized agents must implement:
    - analyze(): Perform agent-specific analysis
    - get_recommendation(): Return structured recommendation
    - get_required_tools(): List tools this agent needs
    """
    
    
    def __init__(
        self,
        agent_name: str,
        config,
        mt5_tools,
        logger: Optional[logging.Logger] = None
    ):
        self.agent_name = agent_name
        self.config = config
        self.mt5_tools = mt5_tools
        self.logger = logger or logging.getLogger(f"Agent.{agent_name}")

        # Agent state
        self.enabled = True
        self.last_analysis_time: Optional[datetime] = None
        self.last_recommendation: Optional[AgentRecommendation]
        self.analysis_count = 0
        self.success_count = 0
        self.failure_count = 0

        # performance tracking
        self.recommendations_history: List[AgentRecommendation] = []
        self.max_history = 100

        self.logger.info(f"✅ {self.agent_name} initialized")

    @abstractmethod
    def analyze(self, market_data: Dict) -> Dict:
        """
        Perform agent-specific analysis
        
        Args:
            market_data: Current market state from MT5
        
        Returns:
            Dict with analysis results
        """
        pass

    @abstractmethod
    def get_recommendation(self, analysis_result: Dict) -> AgentRecommendation:
        """
        Generate trading recommendation based on analysis
        
        Args:
            analysis_result: Output from analyze()
        
        Returns:
            AgentRecommendation with decision and confidence
        """
        pass

    @abstractmethod
    def get_required_tools(self) -> List[str]:
        """
        Return list of MT5 tool names this agent requires
        
        Returns:
            List of tool names (e.g., ["get_market_data", "analyze_market_structure"])
        """
        pass

    def execute_analysis_cycle(self, market_data: Dict) -> AgentRecommendation:
        """
        Full analysis cycle: analyze → recommend → track
        
        Args:
            market_data: Current market state
        
        Returns:
            AgentRecommendation
        """
        try:
            if not self.enabled:
                return AgentRecommendation(
                    agent_name=self.agent_name,
                    decision=AgentDecision.HOLD,
                    confidence=0.0,
                    reasoning="Agent is disabled"
                )
            
            # Step 1: Analyze
            self.logger.debug(f"Starting analysis cycle for {self.agent_name}")
            analysis_result = self.analyze(market_data)

            # Step 2: Get recommendation
            recommendation = self.get_recommendation(analysis_result)

            # Step 3: Track
            self.last_analysis_time = datetime.now()
            self.last_recommendation = recommendation
            self.analysis_count += 1

            # Store in history
            self.recommendations_history.append(recommendation)
            if len(self.recommendations_history) > self.max_history:
                self.recommendations_history.pop(0)
            
            self.logger.info(
                f"📊 {self.agent_name}: {recommendation.decision.value} "
                f"(confidence: {recommendation.confidence:.2f}) - {recommendation.reasoning[:100]}"
            )
            
            return recommendation
            
        except Exception as e:
            self.logger.error(f"❌ {self.agent_name} analysis failed: {e}", exc_info=True)
            self.failure_count += 1
            
            return AgentRecommendation(
                agent_name=self.agent_name,
                decision=AgentDecision.HOLD,
                confidence=0.0,
                reasoning=f"Analysis error: {str(e)}"
            )
    
    def enable(self):
        """Enable this agent"""
        self.enabled = True
        self.logger.info(f"✅ {self.agent_name} enabled")
    
    def disable(self):
        """Disable this agent"""
        self.enabled = False
        self.logger.info(f"🚫 {self.agent_name} disabled")
    
    def get_performance_stats(self) -> Dict:
        """Get agent performance statistics"""
        total = self.success_count + self.failure_count
        success_rate = (self.success_count / total * 100) if total > 0 else 0
        
        return {
            "agent_name": self.agent_name,
            "enabled": self.enabled,
            "analysis_count": self.analysis_count,
            "success_count": self.success_count,
            "failure_count": self.failure_count,
            "success_rate": round(success_rate, 2),
            "last_analysis": self.last_analysis_time.isoformat() if self.last_analysis_time else None,
            "last_recommendation": self.last_recommendation.to_dict() if self.last_recommendation else None
        }

    def reset_stats(self):
        """Reset performance statistics"""
        self.analysis_count = 0
        self.success_count = 0
        self.failure_count = 0
        self.recommendations_history.clear()
        self.logger.info(f"📊 {self.agent_name} statistics reset")


    def _validate_tools_available(self) -> Tuple[bool, List[str]]:
        """
        Check if all required tools are available in mt5_tools
        
        Returns:
            Tuple of (all_available: bool, missing_tools: List[str])
        """

        required_tools = self.get_required_tools()
        missing_tools = []

        for tool_name in required_tools:
            if not hasattr(self.mt5_tools, tool_name):
                missing_tools.append(tool_name)
        
        return len(missing_tools) == 0, missing_tools


    def validate_setup(self) -> Tuple[bool, str]:
        """
        Validate agent setup and dependencies
        
        Returns:
            Tuple of (is_valid: bool, message: str)
        """
        # Check tools
        tools_ok, missing_tools = self._validate_tools_available()
        if not tools_ok:
            msg = f"{self.agent_name} missing required tools: {missing_tools}"
            self.logger.error(msg)
            return False, msg
        
        # Check MT5 connection
        if not self.mt5_tools.connected:
            msg = f"{self.agent_name} requires active MT5 connection"
            self.logger.warning(msg)
            return False, msg
        
        return True, f"{self.agent_name} validation passed"
    
    
    def __repr__(self) -> str:
        status = "ENABLED" if self.enabled else "DISABLED"
        return f"<{self.agent_name} ({status}) - Analyses: {self.analysis_count}>"

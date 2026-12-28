"""
LLM-Powered Base Agent
======================

Base class for all trading agents with LLM reasoning capabilities.
Each agent gets its own LLM instance for independent decision-making.

Architecture:
- Each agent has an LLM for reasoning
- Each agent has specific tools based on their role
- Agents use LangChain's function calling for tool use
- All agents inherit from this base class
"""

import logging
import json
import asyncio
from typing import Dict, List, Optional, Any
from datetime import datetime

from langchain_openai import ChatOpenAI
from langchain_openai import ChatOpenAI
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain.tools import Tool
from langchain_community.callbacks.manager import get_openai_callback

from enums_configurations import TradingConfig
from enhanced_tools import TradingToolsLibrary, get_tools_for_agent


class BaseLLMAgent:
    """
    Base class for LLM-powered trading agents
    
    Each agent:
    - Has its own LLM instance
    - Gets role-specific tools
    - Can think and reason independently
    - Provides structured recommendations
    """
    
    def __init__(
        self,
        agent_name: str,
        agent_role: str,
        config: TradingConfig,
        tools_library: TradingToolsLibrary,
        temperature: float = 0.1,
        model: Optional[str] = None
    ):
        """
        Initialize LLM-powered agent
        
        Args:
            agent_name: Display name (e.g., "Risk Supervisor")
            agent_role: Role for tool selection (e.g., "RiskSupervisor")
            config: Trading configuration
            tools_library: Shared tools library
            temperature: LLM temperature (0.0-1.0)
            model: OpenAI model to use (default from config)
        """
        self.agent_name = agent_name
        self.agent_role = agent_role
        self.config = config
        self.tools_library = tools_library
        
        self.logger = logging.getLogger(f"{__name__}.{agent_name}")
        
        # Initialize LLM
        self.logger.info(f"Initializing {agent_name} with LLM reasoning...")
        
        self.llm = ChatOpenAI(
            model=model or config.model or "gpt-4o-mini",
            temperature=temperature,
            api_key=config.openai_api_key,
            request_timeout=60,
            max_tokens=2000
        )
        
        # Get role-specific tools
        self.tools = get_tools_for_agent(agent_role, tools_library)
        
        # Create agent prompt
        self.prompt = self._create_prompt()
        
        # No agent/executor API in this version; use LLM directly
        self.agent = self.llm
        
        # Analysis history
        self.analysis_history: List[Dict] = []
        self.last_analysis: Optional[Dict] = None
        
        self.logger.info(f"✅ {agent_name} initialized with {len(self.tools)} tools")
    
    def _create_prompt(self) -> ChatPromptTemplate:
        """
        Create agent-specific prompt
        
        Override this in subclasses for custom prompts
        """
        system_message = f"""You are the {self.agent_name}, a specialized AI trading agent.

ROLE: {self._get_role_description()}

RESPONSIBILITIES: {self._get_responsibilities()}

DECISION FRAMEWORK:
1. Gather relevant data using your tools
2. Analyze the current market situation
3. Consider risks and opportunities
4. Provide clear, actionable recommendations
5. Always explain your reasoning

CURRENT CONTEXT:
- Symbol: {self.config.symbol}
- Timeframe: {self._get_timeframe_name()}
- Risk per trade: {getattr(self.config, 'risk_percent', 'N/A')}%
- Max positions: {getattr(self.config, 'max_open_positions', 'N/A')}

IMPORTANT:
- Be objective and data-driven
- Always check account status before recommendations
- Consider risk management in every decision
- Provide confidence scores (0-1) for recommendations
- Explain your reasoning clearly

OUTPUT FORMAT:
Always provide your analysis as JSON with:
{{
    "decision": "BUY/SELL/HOLD",
    "confidence": 0.0-1.0,
    "reasoning": "Detailed explanation",
    "key_factors": ["factor1", "factor2", ...],
    "risks": ["risk1", "risk2", ...],
    "recommended_action": "Specific action to take"
}}
"""
        
        return ChatPromptTemplate.from_messages([
            ("system", system_message),
            MessagesPlaceholder(variable_name="chat_history", optional=True),
            ("human", "{input}"),
            MessagesPlaceholder(variable_name="agent_scratchpad")
        ])
    
    def _get_role_description(self) -> str:
        """Get role description - override in subclasses"""
        return f"{self.agent_name} agent"
    
    def _get_responsibilities(self) -> str:
        """Get responsibilities - override in subclasses"""
        return "Analyze market and provide recommendations"
    
    def _get_timeframe_name(self) -> str:
        """Convert MT5 timeframe to human-readable name"""
        import MetaTrader5 as mt5
        
        tf_map = {
            mt5.TIMEFRAME_M1: "M1",
            mt5.TIMEFRAME_M5: "M5",
            mt5.TIMEFRAME_M15: "M15",
            mt5.TIMEFRAME_M30: "M30",
            mt5.TIMEFRAME_H1: "H1",
            mt5.TIMEFRAME_H4: "H4",
            mt5.TIMEFRAME_D1: "D1",
            mt5.TIMEFRAME_W1: "W1",
        }
        return tf_map.get(self.config.timeframe, "Unknown")
    
    async def analyze(self, query: Optional[str] = None) -> Dict[str, Any]:
        """
        Main analysis method - runs LLM reasoning
        
        Args:
            query: Optional specific query, otherwise uses default
            
        Returns:
            Analysis result dictionary
        """
        try:
            # Default query if none provided
            if not query:
                query = f"""Analyze current market conditions for {self.config.symbol}.

Check:
1. Current account status
2. Market data and conditions
3. Your specific role responsibilities

Provide your analysis and recommendation."""
            
            # Call LLM directly (synchronous call in async context is OK for short operations)
            # Since LLM.invoke is a pure HTTP call, it doesn't need async handling
            self.logger.info(f"Running {self.agent_name} analysis...")
            result = self.llm.invoke(query)
            output = result.content if hasattr(result, 'content') else str(result)
            self.logger.info(f"{self.agent_name} analysis completed.")
            
            # Try to extract JSON from output
            analysis = self._parse_analysis_output(output)
            
            # Add metadata
            analysis['agent_name'] = self.agent_name
            analysis['agent_role'] = self.agent_role
            analysis['timestamp'] = datetime.now().isoformat()
            analysis['token_usage'] = {
                'total': None,
                'prompt': None,
                'completion': None
            }
            
            # Store in history
            self.last_analysis = analysis
            self.analysis_history.append(analysis)
            
            # Keep only last 10 analyses
            if len(self.analysis_history) > 10:
                self.analysis_history = self.analysis_history[-10:]
            
            return analysis
            
        except Exception as e:
            self.logger.error(f"Analysis error: {e}", exc_info=True)
            return {
                "agent_name": self.agent_name,
                "agent_role": self.agent_role,
                "decision": "HOLD",
                "confidence": 0.0,
                "reasoning": f"Analysis failed: {str(e)}",
                "error": str(e),
                "timestamp": datetime.now().isoformat()
            }
    
    def _parse_analysis_output(self, output: str) -> Dict[str, Any]:
        """
        Parse LLM output into structured format
        
        Tries to extract JSON, falls back to text parsing
        """
        try:
            # Try to find JSON in output
            import re
            
            # Look for JSON block
            json_match = re.search(r'\{[\s\S]*\}', output)
            if json_match:
                json_str = json_match.group(0)
                parsed = json.loads(json_str)
                
                # Validate required fields
                if 'decision' in parsed and 'confidence' in parsed:
                    return parsed
            
            # Fallback: parse text output
            return self._parse_text_output(output)
            
        except Exception as e:
            self.logger.warning(f"Output parsing error: {e}")
            return self._parse_text_output(output)
    
    def _parse_text_output(self, output: str) -> Dict[str, Any]:
        """
        Parse plain text output when JSON extraction fails
        """
        output_lower = output.lower()
        
        # Detect decision
        if 'strong buy' in output_lower or 'strongly recommend buy' in output_lower:
            decision = "STRONG_BUY"
            confidence = 0.9
        elif 'buy' in output_lower:
            decision = "BUY"
            confidence = 0.7
        elif 'strong sell' in output_lower or 'strongly recommend sell' in output_lower:
            decision = "STRONG_SELL"
            confidence = 0.9
        elif 'sell' in output_lower:
            decision = "SELL"
            confidence = 0.7
        else:
            decision = "HOLD"
            confidence = 0.5
        
        return {
            "decision": decision,
            "confidence": confidence,
            "reasoning": output,
            "key_factors": [],
            "risks": [],
            "recommended_action": decision
        }
    
    def get_summary(self) -> str:
        """
        Get human-readable summary of last analysis
        """
        if not self.last_analysis:
            return f"{self.agent_name}: No analysis yet"
        
        decision = self.last_analysis.get('decision', 'UNKNOWN')
        confidence = self.last_analysis.get('confidence', 0.0)
        reasoning = self.last_analysis.get('reasoning', 'No reasoning provided')
        
        # Truncate reasoning if too long
        if len(reasoning) > 150:
            reasoning = reasoning[:150] + "..."
        
        return f"""
{self.agent_name}:
  Decision: {decision} (Confidence: {confidence:.2f})
  Reasoning: {reasoning}
"""
    
    def get_recommendation(self) -> Dict[str, Any]:
        """
        Get structured recommendation for orchestrator
        
        Returns:
            {
                "agent": agent_name,
                "decision": "BUY/SELL/HOLD",
                "confidence": 0.0-1.0,
                "weight": agent_weight,
                "reasoning": "...",
                "vote_power": confidence * weight
            }
        """
        if not self.last_analysis:
            return {
                "agent": self.agent_name,
                "decision": "HOLD",
                "confidence": 0.0,
                "weight": 0.0,
                "reasoning": "No analysis performed",
                "vote_power": 0.0
            }
        
        # Get agent weight from config
        weight = self._get_agent_weight()
        confidence = self.last_analysis.get('confidence', 0.5)
        
        return {
            "agent": self.agent_name,
            "decision": self.last_analysis.get('decision', 'HOLD'),
            "confidence": confidence,
            "weight": weight,
            "reasoning": self.last_analysis.get('reasoning', ''),
            "vote_power": confidence * weight
        }
    
    def _get_agent_weight(self) -> float:
        """Get voting weight for this agent from config"""
        weight_map = {
            "RiskSupervisor": self.config.risk_supervisor_weight,
            "TechnicalAnalyst": self.config.technical_analyst_weight,
            "NewsStrategy": self.config.news_strategy_weight,
            "MarketRegime": self.config.market_regime_weight,
            "ScalpingSpecialist": self.config.scalping_specialist_weight
        }
        return weight_map.get(self.agent_role, 0.0)


# ============================================================================
# SPECIALIZED AGENT CLASSES
# ============================================================================

class RiskSupervisorAgent(BaseLLMAgent):
    """
    Risk Supervisor Agent - Portfolio Guardian
    
    Monitors account health, position limits, daily P/L
    Has veto power over dangerous trades
    """
    
    def __init__(self, config: TradingConfig, tools_library: TradingToolsLibrary):
        super().__init__(
            agent_name="Risk Supervisor",
            agent_role="RiskSupervisor",
            config=config,
            tools_library=tools_library,
            temperature=0.0  # Very conservative
        )
    
    def _get_role_description(self) -> str:
        return """Portfolio guardian and risk manager. You protect the account from excessive losses 
and ensure all trading activities comply with risk management rules."""
    
    def _get_responsibilities(self) -> str:
        return """
- Monitor account health (balance, equity, margin)
- Enforce position limits
- Track daily P/L and enforce loss limits
- Veto dangerous trades
- Close positions when risk limits exceeded
- Provide risk assessment for all decisions
"""


class TechnicalAnalystAgent(BaseLLMAgent):
    """
    Technical Analyst Agent - Chart Expert
    
    Analyzes market structure, trends, support/resistance
    Uses SMC concepts and technical indicators
    """
    
    def __init__(self, config: TradingConfig, tools_library: TradingToolsLibrary):
        super().__init__(
            agent_name="Technical Analyst",
            agent_role="TechnicalAnalyst",
            config=config,
            tools_library=tools_library,
            temperature=0.2
        )
    
    def _get_role_description(self) -> str:
        return """Expert technical analyst specializing in Smart Money Concepts (SMC), 
market structure, and multi-indicator analysis."""
    
    def _get_responsibilities(self) -> str:
        return """
- Analyze market structure (trend, bias, structure breaks)
- Identify order blocks and fair value gaps
- Detect liquidity zones
- Monitor technical indicators (RSI, MACD, EMAs)
- Find high-probability entry points
- Provide technical confirmation for trades
"""


class NewsStrategyAgent(BaseLLMAgent):
    """
    News Strategy Agent - Event-Driven Trader
    
    Monitors news events and reacts to high-impact news
    Can override technical signals with strong news
    """
    
    def __init__(self, config: TradingConfig, tools_library: TradingToolsLibrary):
        super().__init__(
            agent_name="News Strategy",
            agent_role="NewsStrategy",
            config=config,
            tools_library=tools_library,
            temperature=0.3
        )
    
    def _get_role_description(self) -> str:
        return """Event-driven trader focused on high-impact news events. 
You react quickly to major economic announcements and geopolitical events."""
    
    def _get_responsibilities(self) -> str:
        return """
- Monitor recent news events
- Assess news impact on gold/USD
- Provide rapid responses to high-impact news
- Override technical signals when news is strong
- Manage post-news liquidity trades
- Track news cooldown periods
"""


class MarketRegimeAgent(BaseLLMAgent):
    """
    Market Regime Agent - Environment Classifier
    
    Identifies overall market conditions across timeframes
    Provides context for other agents' decisions
    """
    
    def __init__(self, config: TradingConfig, tools_library: TradingToolsLibrary):
        super().__init__(
            agent_name="Market Regime",
            agent_role="MarketRegime",
            config=config,
            tools_library=tools_library,
            temperature=0.1
        )
    
    def _get_role_description(self) -> str:
        return """Market environment classifier. You identify whether markets are 
trending, ranging, volatile, or breaking out across multiple timeframes."""
    
    def _get_responsibilities(self) -> str:
        return """
- Classify market regime (trending/ranging/choppy/breakout)
- Analyze multi-timeframe confluence
- Measure volatility levels
- Identify optimal trading conditions
- Warn about unfavorable market conditions
- Provide context for other agents
"""


class ScalpingSpecialistAgent(BaseLLMAgent):
    """
    Scalping Specialist Agent - Quick Profits Hunter
    
    Identifies short-term scalping opportunities
    Uses fast indicators on lower timeframes
    """
    
    def __init__(self, config: TradingConfig, tools_library: TradingToolsLibrary):
        super().__init__(
            agent_name="Scalping Specialist",
            agent_role="ScalpingSpecialist",
            config=config,
            tools_library=tools_library,
            temperature=0.3
        )
    
    def _get_role_description(self) -> str:
        return """Scalping expert focused on quick, small profits from short-term 
price movements. You operate on M5 timeframes with tight risk control."""
    
    def _get_responsibilities(self) -> str:
        return """
- Identify scalping opportunities on M5
- Monitor fast EMA crossovers
- Use RSI for momentum confirmation
- Find quick entry/exit points
- Ensure tight spreads for scalping
- Provide short-term trade signals
"""


class SupervisorAgent(BaseLLMAgent):
    """
    Supervisor Agent - Final Decision Maker
    
    Coordinates all specialist agents
    Makes final trading decisions based on consensus
    Has access to all tools for execution
    """
    
    def __init__(self, config: TradingConfig, tools_library: TradingToolsLibrary):
        super().__init__(
            agent_name="Supervisor",
            agent_role="Supervisor",
            config=config,
            tools_library=tools_library,
            temperature=0.1
        )
    
    def _get_role_description(self) -> str:
        return """Final decision maker and coordinator. You synthesize recommendations 
from all specialist agents and make final trading decisions."""
    
    def _get_responsibilities(self) -> str:
        return """
- Collect recommendations from all agents
- Calculate consensus and confidence
- Make final trading decisions
- Execute trades when consensus reached
- Override decisions if necessary
- Coordinate overall trading strategy
- Monitor system performance
"""
    
    async def make_final_decision(
        self,
        agent_recommendations: List[Dict]
    ) -> Dict[str, Any]:
        """
        Make final trading decision based on agent recommendations
        
        Args:
            agent_recommendations: List of recommendations from all agents
            
        Returns:
            Final decision dictionary
        """
        try:
            # Build summary of recommendations
            summary = "AGENT RECOMMENDATIONS:\n\n"
            
            for rec in agent_recommendations:
                summary += f"{rec['agent']}:\n"
                summary += f"  Decision: {rec['decision']} (Confidence: {rec['confidence']:.2f})\n"
                summary += f"  Weight: {rec['weight']:.2f} | Vote Power: {rec['vote_power']:.2f}\n"
                summary += f"  Reasoning: {rec['reasoning'][:100]}...\n\n"
            
            # Add question
            query = f"""{summary}

Based on the above recommendations, make the final trading decision.

Consider:
1. Consensus strength (do agents agree?)
2. Confidence levels
3. Risk supervisor's input (veto power)
4. Current account status
5. Market conditions

Provide your final decision with clear reasoning."""
            
            # Get LLM decision
            result = await self.analyze(query)
            
            return result
            
        except Exception as e:
            self.logger.error(f"Final decision error: {e}")
            return {
                "decision": "HOLD",
                "confidence": 0.0,
                "reasoning": f"Error making decision: {str(e)}",
                "error": str(e)
            }


# ============================================================================
# NEW SPECIALIZED AGENTS FOR TOOL-SPECIFIC ANALYSIS
# ============================================================================

class NewsTradeExecutionAgent(BaseLLMAgent):
    """
    News Trade Execution Agent - High-Impact Event Trader
    
    Monitors real-time news events and executes rapid trades
    Manages news-specific position sizing and SL/TP levels
    Integrates with TelegramNewsBot for real-time signals
    """
    
    def __init__(self, config: TradingConfig, tools_library: TradingToolsLibrary):
        super().__init__(
            agent_name="News Trade Executor",
            agent_role="NewsTradeExecution",
            config=config,
            tools_library=tools_library,
            temperature=0.2  # More conservative for high-speed execution
        )
    
    def _get_role_description(self) -> str:
        return """News Trade Execution Specialist
        
Expertise: Real-time news event trading, rapid entry/exit, news impact assessment
Authority: Execute trades based on high-impact news events with minimal lag"""
    
    def _get_responsibilities(self) -> str:
        return """
- Monitor high-impact news events from Telegram
- Calculate news-specific SL/TP levels using ATR
- Count existing news positions to avoid over-exposure
- Execute trades within news event window (high volatility)
- Manage conflicting positions when news direction changes
- Track news trades separately from technical trades
- Provide impact assessment for news signals
"""


class TelegramTradeExecutionAgent(BaseLLMAgent):
    """
    Telegram Trade Execution Agent - Signal-Driven Trader
    
    Receives trading signals from Telegram channels
    Executes based on external signal confidence
    Maintains separate position limits for signals
    """
    
    def __init__(self, config: TradingConfig, tools_library: TradingToolsLibrary):
        super().__init__(
            agent_name="Telegram Signal Executor",
            agent_role="TelegramTradeExecution",
            config=config,
            tools_library=tools_library,
            temperature=0.15  # Very conservative for external signals
        )
    
    def _get_role_description(self) -> str:
        return """Telegram Signal Execution Specialist
        
Expertise: External signal processing, social trading, multi-signal confirmation
Authority: Execute trades from Telegram signals with risk validation"""
    
    def _get_responsibilities(self) -> str:
        return """
- Process incoming Telegram trade signals
- Validate signal sources and credibility
- Count telegram-tagged positions
- Confirm signals against technical analysis
- Execute with separate magic number for tracking
- Manage telegram position limits
- Handle conflicting signals gracefully
"""


class MultiTimeframeAnalysisAgent(BaseLLMAgent):
    """
    Multi-Timeframe Analysis Agent - Context Provider
    
    Analyzes M15, H1, H4, D1 for trend confluence
    Identifies support/resistance across timeframes
    Provides strategic direction for all agents
    """
    
    def __init__(self, config: TradingConfig, tools_library: TradingToolsLibrary):
        super().__init__(
            agent_name="Multi-Timeframe Analyzer",
            agent_role="MultiTimeframeAnalyzer",
            config=config,
            tools_library=tools_library,
            temperature=0.1
        )
    
    def _get_role_description(self) -> str:
        return """Multi-Timeframe Analysis Specialist
        
Expertise: Higher timeframe confluence, structural analysis, long-term bias
Authority: Provide strategic context for all trading decisions"""
    
    def _get_responsibilities(self) -> str:
        return """
- Analyze trend direction on 4 major timeframes
- Calculate confluence score (how many TFs align)
- Identify key support/resistance levels
- Assess overall market bias and structure
- Provide context for scalping and swing opportunities
- Monitor for trend changes across timeframes
- Filter out counter-trend trades
"""


class NewsAnalysisAgent(BaseLLMAgent):
    """
    News Analysis Agent - Real-Time Event Processor
    
    Integrates with TelegramNewsBot for real-time news signals
    Processes news through NewsIntegration for callback support
    Analyzes sentiment and calculates impact scores
    """
    
    def __init__(self, config: TradingConfig, tools_library: TradingToolsLibrary, news_integration=None):
        super().__init__(
            agent_name="News Analysis Specialist",
            agent_role="NewsStrategy",
            config=config,
            tools_library=tools_library,
            temperature=0.15  # Conservative for event-driven trading
        )
        self.news_integration = news_integration
        self.news_callback_registered = False
        self.last_news_data: Optional[Dict] = None
    
    def _get_role_description(self) -> str:
        return """News Analysis & Event Processing Specialist
        
Expertise: Real-time news sentiment analysis, event impact assessment, signal generation
Authority: Process high-impact news events and generate trading signals"""
    
    def _get_responsibilities(self) -> str:
        return """
- Monitor high-impact news events in real-time
- Analyze news sentiment (bullish/bearish)
- Calculate news impact score (0.0-1.0)
- Generate BUY/SELL/HOLD decisions from news
- Track news event processing status
- Integrate with Telegram news feed
- Provide confidence scores for news signals
- Handle news callback notifications
"""
    
    def register_news_callback(self, callback):
        """Register to receive real-time news notifications"""
        if self.news_integration and hasattr(self.news_integration, 'register_news_callback'):
            try:
                async def wrapped_callback(news_data):
                    """Wrapped callback to handle async news processing"""
                    self.logger.info(f"📰 News callback received: {news_data.get('decision', 'N/A')}")
                    # Store news data for later analysis
                    self.last_news_data = news_data
                
                self.news_integration.register_news_callback(wrapped_callback)
                self.news_callback_registered = True
                self.logger.info("✅ News callback registered successfully")
            except Exception as e:
                self.logger.error(f"Failed to register news callback: {e}")
    
    def get_latest_news(self) -> Optional[Dict]:
        """Get the latest news data from integration"""
        if self.news_integration:
            try:
                return self.news_integration.get_recent_news_impact(max_age_minutes=5, include_processed=False)
            except Exception as e:
                self.logger.error(f"Error getting news: {e}")
        return None
    
    def mark_news_processed(self):
        """Mark the current news as processed"""
        if self.news_integration:
            try:
                self.news_integration.mark_news_processed()
                self.logger.debug("News marked as processed")
            except Exception as e:
                self.logger.error(f"Error marking news processed: {e}")


# ============================================================================
# AGENT FACTORY FUNCTIONS
# ============================================================================

def create_all_agents(config: TradingConfig, tools_library: TradingToolsLibrary, news_integration=None) -> Dict[str, BaseLLMAgent]:
    """
    Create all specialist agents
    
    Args:
        config: Trading configuration
        tools_library: Shared tools library
        news_integration: Optional NewsIntegration instance for news callbacks
        
    Returns:
        Dictionary of all agent instances
    """
    agents = {
        'risk_supervisor': RiskSupervisorAgent(config, tools_library),
        'technical_analyst': TechnicalAnalystAgent(config, tools_library),
        'news_strategy': NewsAnalysisAgent(config, tools_library, news_integration),
        'market_regime': MarketRegimeAgent(config, tools_library),
        'scalping_specialist': ScalpingSpecialistAgent(config, tools_library),
        'news_trade_executor': NewsTradeExecutionAgent(config, tools_library),
        'telegram_executor': TelegramTradeExecutionAgent(config, tools_library),
        'mtf_analyzer': MultiTimeframeAnalysisAgent(config, tools_library),
        'supervisor': SupervisorAgent(config, tools_library),
    }
    
    # Register news callback if integration available
    if news_integration and 'news_strategy' in agents:
        agents['news_strategy'].register_news_callback(None)
    
    return agents

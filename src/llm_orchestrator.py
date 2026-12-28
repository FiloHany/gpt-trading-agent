"""
LLM-Powered Multi-Agent Orchestrator
=====================================

Coordinates all LLM-powered specialist agents and supervisor.

Architecture:
1. Specialist agents analyze their domains independently
2. Each agent provides recommendations with confidence scores
3. Orchestrator collects all recommendations
4. Supervisor agent makes final decision
5. Trades executed based on consensus

Agents:
- RiskSupervisor (30% weight)
- TechnicalAnalyst (25% weight)
- NewsStrategy (40% weight)
- MarketRegime (3% weight)
- ScalpingSpecialist (2% weight)
- Supervisor (coordinator)
"""

# ============================================================================
# FIX ENCODING ISSUE IMMEDIATELY (BEFORE ANY IMPORTS WITH EMOJI/UNICODE)
# ============================================================================
import os
import sys
import io

# Direct Windows console encoding fix
if sys.platform == 'win32':
    try:
        # Try to set UTF-8 encoding directly
        if hasattr(sys.stdout, 'reconfigure'):
            sys.stdout.reconfigure(encoding='utf-8')
            sys.stderr.reconfigure(encoding='utf-8')
    except Exception:
        pass
    
    # Also try using io wrapper
    try:
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
        sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8')
    except Exception:
        pass

os.environ['PYTHONIOENCODING'] = 'utf-8'
os.environ['ENCODING_FIXED'] = '1'

# ============================================================================
# NOW IMPORT EVERYTHING ELSE
# ============================================================================
import asyncio
import logging
import time
import json
from typing import Dict, List, Optional
from datetime import datetime, timedelta
import MetaTrader5 as mt5

from enums_configurations import TradingConfig
from risk_manager import RiskManager
from trading_db import TradingDatabase
from news_integration import NewsIntegration
from enhanced_tools import TradingToolsLibrary
from llm_agents import create_all_agents


class LLMAgentOrchestrator:
    """
    Orchestrator for LLM-powered multi-agent trading system
    
    Manages:
    - Agent initialization and lifecycle
    - Analysis cycles
    - Consensus calculation
    - Trade execution
    - System monitoring
    """
    
    def __init__(self, config: TradingConfig):
        self.config = config
        self.logger = logging.getLogger(f"{__name__}.Orchestrator")
        
        self.logger.info("\n" + "="*80)
        self.logger.info("🚀 INITIALIZING LLM-POWERED MULTI-AGENT SYSTEM")
        self.logger.info("="*80)
        
        # Initialize core components
        self.db = TradingDatabase(config.db_path)
        self.risk_manager = RiskManager(config)
        self.tools_library = TradingToolsLibrary(config, self.risk_manager, self.db)
        
        # Initialize news integration
        self.news_integration = None
        if config.use_news_integration:
            self.logger.info("📰 Initializing News Integration...")
            try:
                self.news_integration = NewsIntegration(config, self.logger)
                # Note: Don't initialize/start here - will be done in async context
                self.logger.info("✅ News Integration ready")
            except Exception as e:
                self.logger.error(f"News integration failed: {e}")
        
        # Initialize all agents using factory function
        self.logger.info("\n📋 Initializing 9 Specialist Agents...")
        
        all_agents = create_all_agents(
            config,
            self.tools_library,
            news_integration=self.news_integration
        )
        
        # Unpack agents
        self.risk_supervisor = all_agents['risk_supervisor']
        self.technical_analyst = all_agents['technical_analyst']
        self.news_strategy = all_agents['news_strategy']
        self.market_regime = all_agents['market_regime']
        self.scalping_specialist = all_agents['scalping_specialist']
        self.news_trade_executor = all_agents['news_trade_executor']
        self.telegram_executor = all_agents['telegram_executor']
        self.mtf_analyzer = all_agents['mtf_analyzer']
        self.supervisor = all_agents['supervisor']
        
        # Specialist agents list (excludes supervisor)
        self.specialist_agents = [
            self.risk_supervisor,
            self.technical_analyst,
            self.news_strategy,
            self.market_regime,
            self.scalping_specialist,
            self.news_trade_executor,
            self.telegram_executor,
            self.mtf_analyzer
        ]
        
        # System state
        self.is_running = False
        self.analysis_count = 0
        self.last_trade_time: Optional[datetime] = None
        self.consensus_threshold = config.consensus_threshold
        
        # Performance tracking
        self.decision_history: List[Dict] = []
        
        self.logger.info("\n" + "="*80)
        self.logger.info("✅ SYSTEM INITIALIZED SUCCESSFULLY")
        self.logger.info("="*80)
        self._print_agent_summary()
    
    def _print_agent_summary(self):
        """Print summary of all agents"""
        self.logger.info("\n📊 AGENT CONFIGURATION:")
        self.logger.info(f"  ✓ Risk Supervisor: {self.config.risk_supervisor_weight*100:.0f}% weight")
        self.logger.info(f"  ✓ Technical Analyst: {self.config.technical_analyst_weight*100:.0f}% weight")
        self.logger.info(f"  ✓ News Strategy: {self.config.news_strategy_weight*100:.0f}% weight")
        self.logger.info(f"  ✓ Market Regime: {self.config.market_regime_weight*100:.0f}% weight")
        self.logger.info(f"  ✓ Scalping Specialist: {self.config.scalping_specialist_weight*100:.0f}% weight")
        self.logger.info(f"  ✓ News Trade Executor: Specialized news trading")
        self.logger.info(f"  ✓ Telegram Executor: Signal-based trading")
        self.logger.info(f"  ✓ Multi-Timeframe Analyzer: Confluence analysis")
        self.logger.info(f"  ✓ Supervisor: Final decision maker (9 agents)")
        self.logger.info(f"\n  Consensus Threshold: {self.consensus_threshold*100:.0f}%")
        self.logger.info(f"  Total Specialist Agents: 8 (+ 1 Supervisor)")
    
    async def start(self):
        """Start the orchestrator"""
        try:
            self.is_running = True
            self.logger.info("\n🎬 Starting trading system...")
            
            # Connect to MT5
            connect_result = self.tools_library.connect_mt5()
            if '"status": "error"' in connect_result:
                self.logger.error("Failed to connect to MT5")
                return
            
            self.logger.info("✅ Connected to MT5")
            
            # Start main loop
            await self._main_loop()
            
        except KeyboardInterrupt:
            self.logger.info("\n⚠️  Shutdown requested")
        except Exception as e:
            self.logger.error(f"System error: {e}", exc_info=True)
        finally:
            await self.stop()
    
    async def _main_loop(self):
        """Main orchestrator loop"""
        self.logger.info("\n🔄 Starting main analysis loop...")
        self.logger.info(f"Analysis interval: {self.config.analysis_interval}s")
        
        cycle_count = 0
        
        while self.is_running:
            try:
                cycle_count += 1
                cycle_start = time.time()
                
                self.logger.info("\n" + "="*80)
                self.logger.info(f"📊 ANALYSIS CYCLE #{cycle_count}")
                self.logger.info(f"Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
                self.logger.info("="*80)
                
                # Run analysis cycle
                await self._run_analysis_cycle()
                
                # Calculate sleep time
                cycle_duration = time.time() - cycle_start
                sleep_time = max(0, self.config.analysis_interval - cycle_duration)
                
                self.logger.info(f"\n⏱️  Cycle completed in {cycle_duration:.1f}s")
                if sleep_time > 0:
                    self.logger.info(f"😴 Sleeping for {sleep_time:.1f}s until next cycle...")
                    await asyncio.sleep(sleep_time)
                
            except Exception as e:
                self.logger.error(f"Cycle error: {e}", exc_info=True)
                await asyncio.sleep(10)  # Short pause before retry
    
    async def _run_analysis_cycle(self):
        """Run one complete analysis cycle"""
        try:
            # Step 1: Get current position count
            positions = mt5.positions_get()
            current_pos_count = len(positions) if positions else 0
            
            # Step 2: Check if we can trade
            can_trade, reason = self.risk_manager.can_open_new_position(
                current_positions=current_pos_count
            )
            if not can_trade:
                self.logger.warning(f"⚠️  Trading not allowed: {reason}")
                return
            
            # Step 2: Gather specialist recommendations
            self.logger.info("\n📋 Gathering specialist recommendations...")
            
            recommendations = []
            
            for agent in self.specialist_agents:
                try:
                    self.logger.info(f"\n⏳ Consulting {agent.agent_name}...")
                    
                    # Run agent analysis
                    analysis = await agent.analyze()
                    
                    # Get recommendation
                    rec = agent.get_recommendation()
                    recommendations.append(rec)
                    
                    # Log summary
                    self.logger.info(
                        f"  ✓ {agent.agent_name}: {rec['decision']} "
                        f"(confidence: {rec['confidence']:.2f}, "
                        f"vote power: {rec['vote_power']:.2f})"
                    )
                    
                except Exception as e:
                    self.logger.error(f"Error from {agent.agent_name}: {e}")
                    # Add default HOLD recommendation
                    recommendations.append({
                        "agent": agent.agent_name,
                        "decision": "HOLD",
                        "confidence": 0.0,
                        "weight": agent._get_agent_weight(),
                        "reasoning": f"Error: {str(e)}",
                        "vote_power": 0.0
                    })
            
            # Step 3: Calculate consensus
            self.logger.info("\n🎯 Calculating consensus...")
            consensus = self._calculate_consensus(recommendations)
            
            self.logger.info(f"\n📊 CONSENSUS RESULT:")
            self.logger.info(f"  Decision: {consensus['decision']}")
            self.logger.info(f"  Score: {consensus['score']*100:.1f}%")
            self.logger.info(f"  Threshold: {self.consensus_threshold*100:.1f}%")
            self.logger.info(f"  Passed: {'✅ YES' if consensus['passes_threshold'] else '❌ NO'}")
            
            # Step 4: Get supervisor's final decision
            if consensus['passes_threshold']:
                self.logger.info("\n🤖 Consulting Supervisor for final decision...")
                
                final_decision = await self.supervisor.make_final_decision(
                    recommendations
                )
                
                self.logger.info(f"\n🎯 SUPERVISOR DECISION:")
                self.logger.info(f"  Decision: {final_decision.get('decision')}")
                self.logger.info(f"  Confidence: {final_decision.get('confidence', 0):.2f}")
                self.logger.info(f"  Reasoning: {final_decision.get('reasoning', '')[:200]}...")
                
                # Step 5: Execute trade if approved
                if final_decision.get('decision') in ['BUY', 'SELL', 'STRONG_BUY', 'STRONG_SELL']:
                    await self._execute_trade(
                        final_decision,
                        consensus,
                        recommendations
                    )
                else:
                    self.logger.info("  ⏸️  Supervisor recommends HOLD - no trade")
            else:
                self.logger.info("  ⏸️  Consensus not reached - no trade")
            
            # Step 6: Store decision history
            self._store_decision({
                "cycle": self.analysis_count,
                "timestamp": datetime.now().isoformat(),
                "recommendations": recommendations,
                "consensus": consensus,
                "final_decision": final_decision if consensus['passes_threshold'] else None
            })
            
            self.analysis_count += 1
            
        except Exception as e:
            self.logger.error(f"Analysis cycle error: {e}", exc_info=True)
    
    def _calculate_consensus(self, recommendations: List[Dict]) -> Dict:
        """
        Calculate consensus from agent recommendations
        
        Returns:
            {
                "decision": "BUY/SELL/HOLD",
                "score": 0.0-1.0,
                "passes_threshold": bool,
                "vote_breakdown": {...}
            }
        """
        # Count votes by decision
        vote_power = {
            "BUY": 0.0,
            "STRONG_BUY": 0.0,
            "SELL": 0.0,
            "STRONG_SELL": 0.0,
            "HOLD": 0.0
        }
        
        for rec in recommendations:
            decision = rec['decision']
            power = rec['vote_power']
            
            if decision in vote_power:
                vote_power[decision] += power
        
        # Combine BUY votes
        total_buy = vote_power["BUY"] + vote_power["STRONG_BUY"]
        # Combine SELL votes
        total_sell = vote_power["SELL"] + vote_power["STRONG_SELL"]
        # HOLD votes
        total_hold = vote_power["HOLD"]
        
        # Determine winner
        max_vote = max(total_buy, total_sell, total_hold)
        
        if max_vote == total_buy and total_buy > 0:
            decision = "BUY"
            score = total_buy
        elif max_vote == total_sell and total_sell > 0:
            decision = "SELL"
            score = total_sell
        else:
            decision = "HOLD"
            score = total_hold
        
        return {
            "decision": decision,
            "score": score,
            "passes_threshold": score >= self.consensus_threshold,
            "vote_breakdown": {
                "buy": total_buy,
                "sell": total_sell,
                "hold": total_hold
            }
        }
    
    async def _execute_trade(
        self,
        final_decision: Dict,
        consensus: Dict,
        recommendations: List[Dict]
    ):
        """Execute trade based on final decision"""
        try:
            decision = final_decision.get('decision', 'HOLD')
            
            # Map STRONG_BUY/STRONG_SELL to BUY/SELL
            if decision == 'STRONG_BUY':
                order_type = 'BUY'
            elif decision == 'STRONG_SELL':
                order_type = 'SELL'
            else:
                order_type = decision
            
            if order_type not in ['BUY', 'SELL']:
                self.logger.info("  ⏸️  No trade to execute")
                return
            
            # Build trade comment
            comment = f"Multi-Agent: {order_type} (consensus: {consensus['score']*100:.0f}%)"
            
            # Prepare trade order
            trade_order = {
                "order_type": order_type,
                "comment": comment
            }
            
            self.logger.info(f"\n🚀 EXECUTING TRADE: {order_type}")
            self.logger.info(f"  Comment: {comment}")
            
            # Execute via tools library
            result = self.tools_library.execute_trade(
                json.dumps(trade_order)
            )
            
            # Parse result
            import json
            result_data = json.loads(result)
            
            if result_data.get('success'):
                self.logger.info(f"✅ TRADE EXECUTED SUCCESSFULLY!")
                self.logger.info(f"  Ticket: {result_data.get('ticket')}")
                self.logger.info(f"  Price: {result_data.get('price')}")
                self.logger.info(f"  Volume: {result_data.get('volume')}")
                
                self.last_trade_time = datetime.now()
            else:
                self.logger.error(f"❌ TRADE FAILED: {result_data.get('message')}")
            
        except Exception as e:
            self.logger.error(f"Trade execution error: {e}", exc_info=True)
    
    def _store_decision(self, decision_data: Dict):
        """Store decision in history"""
        self.decision_history.append(decision_data)
        
        # Keep only last 100 decisions
        if len(self.decision_history) > 100:
            self.decision_history = self.decision_history[-100:]
    
    async def stop(self):
        """Stop the orchestrator"""
        self.logger.info("\n🛑 Stopping orchestrator...")
        
        self.is_running = False
        
        # Disconnect MT5
        if self.tools_library.connected:
            try:
                mt5.shutdown()
                self.logger.info("✅ Disconnected from MT5")
            except:
                pass
        
        # Close database
        try:
            self.db.close()
            self.logger.info("✅ Database closed")
        except:
            pass
        
        # Stop news integration
        if self.news_integration:
            try:
                self.news_integration.stop()
                self.logger.info("✅ News integration stopped")
            except:
                pass
        
        self.logger.info("✅ Orchestrator stopped")
    
    def get_system_status(self) -> Dict:
        """Get current system status"""
        return {
            "is_running": self.is_running,
            "analysis_count": self.analysis_count,
            "last_trade": self.last_trade_time.isoformat() if self.last_trade_time else None,
            "agents": [agent.agent_name for agent in self.specialist_agents],
            "consensus_threshold": self.consensus_threshold,
            "connected": self.tools_library.connected
        }
    
    def get_performance_summary(self) -> str:
        """Get performance summary"""
        stats = self.db.get_performance_stats()
        
        return f"""
╔═══════════════════════════════════════════════════════════════════════╗
║                     SYSTEM PERFORMANCE SUMMARY                        ║
╚═══════════════════════════════════════════════════════════════════════╝

📊 Trading Statistics:
   Total Trades: {stats.get('total_trades', 0)}
   Win Rate: {stats.get('win_rate', 0):.1f}%
   Total P/L: ${stats.get('total_profit', 0):.2f}
   Best Trade: ${stats.get('best_trade', 0):.2f}
   Worst Trade: ${stats.get('worst_trade', 0):.2f}

🤖 System Status:
   Analysis Cycles: {self.analysis_count}
   Running: {'✅ YES' if self.is_running else '❌ NO'}
   MT5 Connected: {'✅ YES' if self.tools_library.connected else '❌ NO'}
   Last Trade: {self.last_trade_time.strftime('%Y-%m-%d %H:%M:%S') if self.last_trade_time else 'Never'}

👥 Active Agents:
   ✓ Risk Supervisor ({self.config.risk_supervisor_weight*100:.0f}%)
   ✓ Technical Analyst ({self.config.technical_analyst_weight*100:.0f}%)
   ✓ News Strategy ({self.config.news_strategy_weight*100:.0f}%)
   ✓ Market Regime ({self.config.market_regime_weight*100:.0f}%)
   ✓ Scalping Specialist ({self.config.scalping_specialist_weight*100:.0f}%)
   ✓ Supervisor (Final Decision Maker)

⚙️  Configuration:
   Symbol: {self.config.symbol}
   Timeframe: {self._get_timeframe_name()}
    Risk per Trade: {getattr(self.config, 'risk_percent', 'N/A')}%
   Max Positions: {self.config.max_open_positions}
   Consensus Threshold: {self.consensus_threshold*100:.0f}%
"""
    
    def _get_timeframe_name(self) -> str:
        """Get timeframe name"""
        tf_map = {
            mt5.TIMEFRAME_M1: "M1",
            mt5.TIMEFRAME_M5: "M5",
            mt5.TIMEFRAME_M15: "M15",
            mt5.TIMEFRAME_M30: "M30",
            mt5.TIMEFRAME_H1: "H1",
            mt5.TIMEFRAME_H4: "H4",
            mt5.TIMEFRAME_D1: "D1"
        }
        return tf_map.get(self.config.timeframe, "Unknown")


# ============================================================================
# MAIN ENTRY POINT
# ============================================================================

async def main():
    """Main entry point"""
    # Load configuration
    from enums_configurations import TradingConfig
    
    config = TradingConfig(
        account=0,  # Your MT5 account
        password="REDACTED",
        server="MetaQuotes-Demo",
        symbol="XAUUSD",
        db_path="trading.db"
    )
    
    # Create orchestrator
    orchestrator = LLMAgentOrchestrator(config)
    
    try:
        # Connect to MT5 before printing status
        orchestrator.logger.info("Connecting to MT5...")
        connect_result = orchestrator.tools_library.connect_mt5()
        if '"status": "error"' in connect_result:
            orchestrator.logger.error("Failed to connect to MT5")
            print("Error: Could not connect to MT5. Please check your configuration.")
            return
        
        # Print initial status
        print(orchestrator.get_performance_summary())
        
        # Start system
        orchestrator.is_running = True
        await orchestrator._main_loop()
        
    except KeyboardInterrupt:
        orchestrator.logger.info("\n⚠️  Shutdown requested by user")
    except Exception as e:
        orchestrator.logger.error(f"Fatal error: {e}", exc_info=True)
    finally:
        await orchestrator.stop()


if __name__ == "__main__":
    asyncio.run(main())

"""
Multi-Agent Trading System - Main Entry Point v5.0
Professional institutional-grade trading system with specialized agents

UPDATED: NewsStrategyAgent always initialized for full 100% voting weight
"""

import os
import sys
import time
import threading
from datetime import datetime
import MetaTrader5 as mt5

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from enums_configurations import TradingConfig
from tools import EnhancedMT5Tools
from risk_manager import RiskManager
from trading_db import TradingDatabase
from loggings_ import setup_logging
from news_integration import NewsIntegration

# Import agents
from agents.risk_supervisor_agent import RiskSupervisorAgent
from agents.technical_analyst_agent import TechnicalAnalystAgent
from agents.specialist_agents import (
    NewsStrategyAgent,
    MarketRegimeAgent,
    ScalpingSpecialistAgent,
    PositionManagerAgent
)
from agents.orchestrator_agent import OrchestratorAgent


class MultiAgentTradingSystem:
    """
    Professional Multi-Agent Trading System
    
    Architecture:
    - Orchestrator coordinates all agents
    - Risk Supervisor has veto power (40%)
    - Technical Analyst provides MTF analysis (30%)
    - News Strategy handles event-driven trading (20%)
    - Market Regime classifies environment (5%)
    - Scalping Specialist handles quick trades (5%)
    - Position Manager executes real-time management (non-voting)
    
    Total Voting Weight: 100%
    """
    
    def __init__(self, config: TradingConfig):
        self.config = config
        self.logger = setup_logging()
        
        self.logger.info("\n" + "="*100)
        self.logger.info("🚀 MULTI-AGENT TRADING SYSTEM v5.0 - INSTITUTIONAL GRADE")
        self.logger.info("="*100)
        
        # Initialize core components
        self.db = TradingDatabase(config.db_path)
        self.risk_manager = RiskManager(config)
        self.mt5_tools = EnhancedMT5Tools(config, self.risk_manager, self.db)
        
        # Connect to MT5
        self.logger.info("🔌 Connecting to MetaTrader 5...")
        connect_result = self.mt5_tools.connect_mt5("")
        if "success" not in connect_result or not self.mt5_tools.connected:
            raise RuntimeError("Failed to connect to MT5")
        self.logger.info("✅ MT5 connected successfully")
        
        # Initialize news integration (optional but recommended)
        self.news_integration = None
        if config.use_news_integration:
            try:
                self.logger.info("📰 Initializing News Integration...")
                self.news_integration = NewsIntegration(config, self.logger)
                # Start news monitoring in background
                threading.Thread(
                    target=lambda: self._start_news_integration(),
                    daemon=True
                ).start()
                self.logger.info("✅ News Integration started")
            except Exception as e:
                self.logger.warning(f"⚠️ News integration failed (will continue without): {e}")
        else:
            self.logger.info("ℹ️ News Integration disabled (NewsStrategy will use technical signals)")
        
        # Initialize agents
        self.logger.info("\n" + "="*100)
        self.logger.info("🤖 INITIALIZING SPECIALIZED AGENTS")
        self.logger.info("="*100)
        
        # 1. Risk Supervisor Agent (40% weight + VETO power)
        self.risk_supervisor = RiskSupervisorAgent(
            config=config,
            mt5_tools=self.mt5_tools,
            risk_manager=self.risk_manager,
            logger=self.logger
        )
        self.logger.info("✅ RiskSupervisor initialized")
        
        # 2. Technical Analyst Agent (30% weight)
        self.technical_analyst = TechnicalAnalystAgent(
            config=config,
            mt5_tools=self.mt5_tools,
            logger=self.logger
        )
        self.logger.info("✅ TechnicalAnalyst initialized")
        
        # 3. News Strategy Agent (20% weight) - ALWAYS INITIALIZED
        # Works with or without news integration
        # If news disabled, uses technical signals as fallback
        self.news_strategy = NewsStrategyAgent(
            config=config,
            mt5_tools=self.mt5_tools,
            news_integration=self.news_integration,  # Can be None
            logger=self.logger
        )
        self.logger.info("✅ NewsStrategy initialized")
        
        # 4. Market Regime Agent (5% weight)
        self.market_regime = MarketRegimeAgent(
            config=config,
            mt5_tools=self.mt5_tools,
            logger=self.logger
        )
        self.logger.info("✅ MarketRegime initialized")
        
        # 5. Scalping Specialist Agent (5% weight)
        self.scalping_specialist = None
        if config.enable_scalping:
            self.scalping_specialist = ScalpingSpecialistAgent(
                config=config,
                mt5_tools=self.mt5_tools,
                logger=self.logger
            )
            self.logger.info("✅ ScalpingSpecialist initialized")
        else:
            self.logger.info("ℹ️ Scalping disabled")
        
        # 6. Position Manager Agent (non-voting, real-time execution)
        self.position_manager = PositionManagerAgent(
            config=config,
            mt5_tools=self.mt5_tools,
            logger=self.logger
        )
        self.logger.info("✅ PositionManager initialized")
        
        # Create Master Orchestrator
        self.logger.info("\n" + "="*100)
        self.logger.info("🎯 INITIALIZING MASTER ORCHESTRATOR")
        self.logger.info("="*100)
        
        self.orchestrator = OrchestratorAgent(
            config=config,
            mt5_tools=self.mt5_tools,
            risk_supervisor=self.risk_supervisor,
            technical_analyst=self.technical_analyst,
            news_strategy=self.news_strategy,  # Always included
            market_regime=self.market_regime,
            scalping_specialist=self.scalping_specialist,
            position_manager=self.position_manager,
            logger=self.logger
        )
        
        # Monitoring state
        self.is_running = False
        self.analysis_interval = config.analysis_interval  # seconds
        self.position_monitor_interval = config.position_monitor_interval  # seconds
        
        self.logger.info("\n" + "="*100)
        self.logger.info("✅ SYSTEM INITIALIZATION COMPLETE")
        self.logger.info("="*100 + "\n")
    
    def _start_news_integration(self):
        """Start news integration in background"""
        try:
            import asyncio
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            
            loop.run_until_complete(self.news_integration.initialize())
            loop.run_until_complete(self.news_integration.start_monitoring())
        except Exception as e:
            self.logger.error(f"News integration background error: {e}")
    
    def start(self):
        """Start the multi-agent trading system"""
        self.is_running = True
        
        # Display initial dashboard
        self.show_dashboard()
        
        # Start position monitoring thread (every 1 second)
        position_thread = threading.Thread(target=self._position_monitoring_loop, daemon=True)
        position_thread.start()
        
        self.logger.info("🔧 Position monitoring thread started")
        
        self.logger.info("\n" + "="*100)
        self.logger.info("🟢 SYSTEM OPERATIONAL - 24/7 AUTOMATED TRADING")
        self.logger.info("="*100)
        self.logger.info(f"📊 Analysis Interval: {self.analysis_interval}s")
        self.logger.info(f"🔧 Position Monitoring: {self.position_monitor_interval}s")
        self.logger.info(f"🎯 Consensus Threshold: {self.orchestrator.consensus_threshold*100:.0f}%")
        self.logger.info(f"🛡️ Risk Supervisor: ACTIVE (Veto Power)")
        self.logger.info("="*100 + "\n")
        
        # Main analysis loop
        try:
            while self.is_running:
                try:
                    # Run orchestrator decision cycle
                    result = self.orchestrator.execute_decision_cycle()
                    
                    # Show dashboard after each cycle
                    if result.get("decision") != "HOLD" or result.get("execution"):
                        self.show_dashboard()
                    
                    # Wait for next cycle
                    time.sleep(self.analysis_interval)
                    
                except KeyboardInterrupt:
                    break
                except Exception as e:
                    self.logger.error(f"Cycle error: {e}", exc_info=True)
                    time.sleep(5)  # Brief pause before retry
                    
        except KeyboardInterrupt:
            self.logger.info("\n🛑 Keyboard interrupt received")
        finally:
            self.stop()
    
    def _position_monitoring_loop(self):
        """Background thread for real-time position management"""
        while self.is_running:
            try:
                self.position_manager.monitor_and_manage()
                time.sleep(self.position_monitor_interval)
            except Exception as e:
                self.logger.error(f"Position monitoring error: {e}")
                time.sleep(1)
    
    def stop(self):
        """Gracefully stop the system"""
        self.logger.info("\n" + "="*100)
        self.logger.info("🛑 SHUTTING DOWN MULTI-AGENT TRADING SYSTEM")
        self.logger.info("="*100)
        
        self.is_running = False
        
        # Stop news integration
        if self.news_integration:
            try:
                self.news_integration.stop()
            except:
                pass
        
        # Disconnect MT5
        if self.mt5_tools.connected:
            mt5.shutdown()
            self.logger.info("🔌 MT5 disconnected")
        
        # Close database
        if self.db:
            self.db.close()
        
        # Show final dashboard
        self.show_dashboard()
        
        self.logger.info("\n" + "="*100)
        self.logger.info("✅ SHUTDOWN COMPLETE")
        self.logger.info("="*100 + "\n")
    
    def show_dashboard(self):
        """Display comprehensive system dashboard"""
        try:
            print("\n" + "="*100)
            print(f"📊 MULTI-AGENT TRADING SYSTEM DASHBOARD - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
            print("="*100)
            
            # Risk supervisor dashboard
            print(self.risk_supervisor.get_risk_dashboard())
            
            # Orchestrator dashboard
            print(self.orchestrator.get_dashboard())
            
            # Position manager status
            pm_status = self.position_manager.get_status()
            print("\n🔧 POSITION MANAGER STATUS:")
            print(f"   Managed: {pm_status['managed_positions']} | "
                  f"Open: {pm_status['open_positions']} | "
                  f"P&L: ${pm_status['total_profit']:.2f}")
            
            # Performance stats
            stats = self.db.get_performance_stats()
            print("\n📈 PERFORMANCE STATISTICS:")
            print(f"   Total Trades: {stats['total_trades']} | "
                  f"Win Rate: {stats['win_rate']}% | "
                  f"Total P&L: ${stats['total_profit']:.2f}")
            print(f"   Best Trade: ${stats['best_trade']:.2f} | "
                  f"Worst Trade: ${stats['worst_trade']:.2f}")
            
            print("="*100 + "\n")
            
        except Exception as e:
            print(f"Dashboard error: {e}")


def main():
    """Main entry point"""
    try:
        # Load configuration from environment
        config = TradingConfig(
            # MT5 Connection
            account=int(os.getenv('MT5_ACCOUNT', '0')),
            password=os.getenv('MT5_PASSWORD', 'REDACTED'),
            server=os.getenv('MT5_SERVER', 'MetaQuotes-Demo'),
            
            # Trading parameters
            symbol=os.getenv('TRADING_SYMBOL', 'XAUUSD'),
            timeframe=mt5.TIMEFRAME_M15,
            magic_number=123456,
            max_open_positions=int(os.getenv('MAX_OPEN_POSITIONS', '2')),
            
            # Risk management
            risk_percent=float(os.getenv('RISK_PERCENT', '2.0')),
            max_daily_loss=float(os.getenv('MAX_DAILY_LOSS', '500.0')),
            max_daily_trades=int(os.getenv('MAX_DAILY_TRADES', '8')),
            min_risk_reward=float(os.getenv('MIN_RISK_REWARD', '2.5')),
            
            # OpenAI
            openai_api_key=os.getenv('OPENAI_API_KEY', ''),
            model=os.getenv('OPENAI_MODEL', 'gpt-4o-mini'),
            temperature=0.1,
            
            # Monitoring intervals
            position_monitor_interval=1.0,  # 1 second
            analysis_interval=60.0,  # 60 seconds
            
            # Features - ENABLE NEWS FOR FULL SYSTEM
            use_news_integration=os.getenv('USE_NEWS_INTEGRATION', 'true').lower() == 'true',
            enable_scalping=os.getenv('ENABLE_SCALPING', 'true').lower() == 'true'
        )
        
        # Validate configuration
        is_valid, message = config.validate_runtime()
        if not is_valid:
            raise ValueError(f"Configuration validation failed: {message}")
        
        # Create and start system
        system = MultiAgentTradingSystem(config)
        system.start()
        
    except KeyboardInterrupt:
        print("\n👋 Goodbye!")
    except Exception as e:
        print(f"\n💥 Fatal error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
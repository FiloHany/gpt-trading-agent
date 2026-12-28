#!/usr/bin/env python
"""
Test script for integrated agents system
Tests all new agents and tools
"""

import asyncio
import sys
sys.path.insert(0, 'src')

from llm_agents import create_all_agents, NewsAnalysisAgent
from enums_configurations import TradingConfig
from enhanced_tools import TradingToolsLibrary
from risk_manager import RiskManager
from trading_db import TradingDatabase
from news_integration import NewsIntegration

async def test_agents():
    """Test all agents"""
    print("="*80)
    print("TESTING INTEGRATED AGENTS SYSTEM")
    print("="*80)
    
    # Create config
    config = TradingConfig(
        account=0,
        password="REDACTED",
        server="MetaQuotes-Demo",
        symbol="XAUUSD",
        db_path="trading.db"
    )
    
    # Create dependencies
    rm = RiskManager(config)
    db = TradingDatabase('trading.db')
    tools = TradingToolsLibrary(config, rm, db)
    
    # Create news integration
    try:
        news_int = NewsIntegration(config, None)
        print("✅ News Integration created")
    except Exception as e:
        print(f"⚠️  News Integration failed: {e}")
        news_int = None
    
    # Create all agents with news integration
    print("\n📋 Creating all agents...")
    agents = create_all_agents(config, tools, news_int)
    
    print(f"\n✅ Created {len(agents)} agents:")
    for name, agent in agents.items():
        print(f"  ✓ {agent.agent_name}")
        print(f"    Role: {agent.agent_role}")
        print(f"    Tools: {len(agent.tools)}")
    
    # Test NewsAnalysisAgent specifically
    print("\n" + "="*80)
    print("TESTING NEWS ANALYSIS AGENT")
    print("="*80)
    
    news_agent = agents['news_strategy']
    if isinstance(news_agent, NewsAnalysisAgent):
        print("✅ News agent is NewsAnalysisAgent instance")
        
        # Test news callback registration
        if news_int:
            news_agent.register_news_callback(None)
            print(f"Callback registered: {news_agent.news_callback_registered}")
        
        # Test get_latest_news
        latest_news = news_agent.get_latest_news()
        print(f"Latest news: {latest_news}")
    
    # Test new agents exist
    print("\n" + "="*80)
    print("TESTING NEW SPECIALIZED AGENTS")
    print("="*80)
    
    new_agents = ['news_trade_executor', 'telegram_executor', 'mtf_analyzer']
    for agent_key in new_agents:
        if agent_key in agents:
            agent = agents[agent_key]
            print(f"✅ {agent.agent_name}")
            print(f"   Tools available: {len(agent.tools)}")
        else:
            print(f"❌ {agent_key} not found")
    
    # Test tool availability
    print("\n" + "="*80)
    print("TESTING NEW TOOLS IN TOOLSIBRARY")
    print("="*80)
    
    new_tools = [
        'count_news_trades',
        'has_recent_news_trade',
        'count_telegram_trades',
        'has_conflicting_positions',
        'close_conflicting_positions',
        'close_all_buy_positions',
        'close_all_sell_positions',
        'compute_news_sl_tp',
    ]
    
    for tool_name in new_tools:
        if hasattr(tools, tool_name):
            print(f"✅ {tool_name} - available")
        else:
            print(f"❌ {tool_name} - NOT FOUND")
    
    print("\n" + "="*80)
    print("✅ ALL TESTS COMPLETED")
    print("="*80)

if __name__ == '__main__':
    asyncio.run(test_agents())

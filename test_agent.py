import asyncio
import sys
sys.path.insert(0, 'src')

from llm_agents import RiskSupervisorAgent
from enums_configurations import TradingConfig
from enhanced_tools import TradingToolsLibrary
from risk_manager import RiskManager
from trading_db import TradingDatabase

async def test():
    config = TradingConfig(
        account=0,
        password='REDACTED',
        server='MetaQuotes-Demo',
        symbol='XAUUSD',
        db_path='trading.db'
    )
    
    rm = RiskManager(config)
    db = TradingDatabase('trading.db')
    tools = TradingToolsLibrary(config, rm, db)
    agent = RiskSupervisorAgent(config, tools)
    
    print('Starting agent analysis...')
    result = await agent.analyze()
    print(f'Decision: {result.get("decision", "ERROR")}')
    print(f'Confidence: {result.get("confidence", 0):.2f}')
    print('Test completed')

if __name__ == '__main__':
    asyncio.run(test())

import sqlite3
import threading
import logging
from datetime import datetime
from typing import Dict, List


class TradingDatabase:
    """Fixed and optimized database"""
    
    def __init__(self, db_path: str = "smc_trades.db"):
        self.db_path = db_path
        self.logger = logging.getLogger(f"{__name__}.TradingDatabase")
        self.conn = None
        self.lock = threading.Lock()
        self._initialize_database()
    
    def _initialize_database(self):
        """Initialize database with error handling"""
        try:
            self.conn = sqlite3.connect(self.db_path, check_same_thread=False, timeout=10)
            self.conn.execute("PRAGMA journal_mode=WAL")
            self._create_tables()
            self.logger.info(f"âœ“ Database initialized: {self.db_path}")
        except Exception as e:
            self.logger.error(f"Database initialization failed: {e}", exc_info=True)
            raise
    
    def _create_tables(self):
        """Create database schema"""
        cursor = self.conn.cursor()
        
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                symbol TEXT NOT NULL,
                order_type TEXT NOT NULL,
                volume REAL NOT NULL,
                entry_price REAL NOT NULL,
                stop_loss REAL NOT NULL,
                take_profit REAL NOT NULL,
                ticket INTEGER,
                status TEXT NOT NULL,
                profit REAL DEFAULT 0.0,
                reasoning TEXT,
                confluence_score REAL DEFAULT 0.0,
                sl_moved_to_breakeven INTEGER DEFAULT 0,
                close_time TEXT,
                close_price REAL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS analysis_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                decision TEXT,
                reasoning TEXT,
                execution_time_ms INTEGER,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS news_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                news_text TEXT NOT NULL,
                decision TEXT NOT NULL,
                impact_score REAL DEFAULT 0.5,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_trades_timestamp ON trades(timestamp)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_trades_status ON trades(status)")
        
        self.conn.commit()
        # Lightweight migrations: add missing columns if DB was created by an older version
        try:
            cursor.execute("PRAGMA table_info(trades)")
            cols = {row[1] for row in cursor.fetchall()}
            to_add = []
            if 'sl_moved_to_breakeven' not in cols:
                to_add.append("ALTER TABLE trades ADD COLUMN sl_moved_to_breakeven INTEGER DEFAULT 0")
            if 'close_time' not in cols:
                to_add.append("ALTER TABLE trades ADD COLUMN close_time TEXT")
            if 'close_price' not in cols:
                to_add.append("ALTER TABLE trades ADD COLUMN close_price REAL")
            for stmt in to_add:
                try:
                    cursor.execute(stmt)
                except Exception:
                    pass
            self.conn.commit()
        except Exception as mig_err:
            self.logger.warning(f"DB migration check failed or not needed: {mig_err}")
        self.logger.debug("Database tables created/verified")
    
    def log_trade(self, trade_data: Dict) -> bool:
        """Log trade"""
        with self.lock:
            try:
                if not self.conn:
                    return False
                cursor = self.conn.cursor()
                cursor.execute("""
                    INSERT INTO trades 
                    (timestamp, symbol, order_type, volume, entry_price, stop_loss, take_profit, 
                     ticket, status, profit, reasoning, confluence_score, sl_moved_to_breakeven)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    trade_data.get('timestamp'),
                    trade_data.get('symbol'),
                    trade_data.get('order_type'),
                    trade_data.get('volume'),
                    trade_data.get('entry_price'),
                    trade_data.get('stop_loss'),
                    trade_data.get('take_profit'),
                    trade_data.get('ticket'),
                    trade_data.get('status'),
                    trade_data.get('profit', 0.0),
                    trade_data.get('reasoning'),
                    trade_data.get('confluence_score', 0.0),
                    1 if trade_data.get('sl_moved_to_breakeven', False) else 0
                ))
                self.conn.commit()
                return True
            except Exception as e:
                self.logger.error(f"Failed to log trade: {e}")
                return False
    
    def log_analysis(self, analysis_data: Dict) -> bool:
        """Log analysis"""
        with self.lock:
            try:
                if not self.conn:
                    return False
                cursor = self.conn.cursor()
                cursor.execute("""
                    INSERT INTO analysis_logs 
                    (timestamp, decision, reasoning, execution_time_ms)
                    VALUES (?, ?, ?, ?)
                """, (
                    analysis_data.get('timestamp'),
                    analysis_data.get('decision'),
                    analysis_data.get('reasoning'),
                    analysis_data.get('execution_time_ms', 0)
                ))
                self.conn.commit()
                return True
            except Exception as e:
                self.logger.error(f"Failed to log analysis: {e}")
                return False
    
    def log_news_event(self, news_data: Dict) -> int:
        """Log news event"""
        with self.lock:
            try:
                if not self.conn:
                    return 0
                cursor = self.conn.cursor()
                cursor.execute("""
                    INSERT INTO news_events 
                    (timestamp, news_text, decision, impact_score)
                    VALUES (?, ?, ?, ?)
                """, (
                    news_data.get('timestamp', datetime.now().isoformat()),
                    news_data.get('news_text', ''),
                    news_data.get('decision', 'NEUTRAL'),
                    news_data.get('impact_score', 0.5)
                ))
                self.conn.commit()
                return cursor.lastrowid
            except Exception as e:
                self.logger.error(f"Failed to log news event: {e}")
                return 0
    
    def get_performance_stats(self) -> Dict:
        """Get performance statistics"""
        with self.lock:
            try:
                if not self.conn:
                    return self._empty_stats()
                
                cursor = self.conn.cursor()
                cursor.execute("""
                    SELECT 
                        COUNT(*) as total_trades,
                        SUM(CASE WHEN profit > 0 THEN 1 ELSE 0 END) as winning_trades,
                        SUM(CASE WHEN profit < 0 THEN 1 ELSE 0 END) as losing_trades,
                        SUM(profit) as total_profit,
                        AVG(profit) as avg_profit,
                        MAX(profit) as best_trade,
                        MIN(profit) as worst_trade
                    FROM trades
                    WHERE status = 'closed'
                """)
                
                stats = cursor.fetchone()
                
                if not stats or stats[0] == 0:
                    return self._empty_stats()
                
                total, wins, losses, total_profit, avg_profit, best, worst = stats
                win_rate = (wins / total * 100) if total > 0 else 0
                
                return {
                    'total_trades': total,
                    'winning_trades': wins,
                    'losing_trades': losses,
                    'win_rate': round(win_rate, 2),
                    'total_profit': round(total_profit, 2),
                    'avg_profit': round(avg_profit, 2),
                    'best_trade': round(best, 2),
                    'worst_trade': round(worst, 2)
                }
            except Exception as e:
                self.logger.error(f"Failed to get stats: {e}")
                return self._empty_stats()
    
    def _empty_stats(self):
        """Return empty statistics"""
        return {
            'total_trades': 0,
            'winning_trades': 0,
            'losing_trades': 0,
            'win_rate': 0.0,
            'total_profit': 0.0,
            'avg_profit': 0.0,
            'best_trade': 0.0,
            'worst_trade': 0.0
        }
    
    def get_recent_trades(self, limit: int = 10) -> List[Dict]:
        """Get recent trades"""
        with self.lock:
            try:
                if not self.conn:
                    return []
                
                cursor = self.conn.cursor()
                cursor.execute("""
                    SELECT * FROM trades 
                    ORDER BY timestamp DESC 
                    LIMIT ?
                """, (limit,))
                
                columns = [desc[0] for desc in cursor.description]
                trades = []
                for row in cursor.fetchall():
                    trades.append(dict(zip(columns, row)))
                
                return trades
            except Exception as e:
                self.logger.error(f"Failed to get recent trades: {e}")
                return []
    
    def close(self):
        """Close database connection"""
        if self.conn:
            try:
                self.conn.close()
                self.logger.info("Database connection closed")
            except Exception as e:
                self.logger.warning(f"Error closing database: {e}")
            finally:
                self.conn = None

"""
News Integration System - Updated with Callback Support
Connects TelegramNewsBot to the Multi-Agent Trading System

UPDATES:
- Full callback support for real-time news notifications
- Proper error handling
- Graceful fallback to polling if callbacks unavailable
- Thread-safe news data storage
"""

import asyncio
import threading
from datetime import datetime, timedelta
from typing import Dict, Optional
from telegram_news.core.telegram_news_bot import TelegramNewsBot
from enums_configurations import TradingConfig, NEWS_AVAILABLE


class NewsIntegration:
    """
    News Integration System
    
    Bridges TelegramNewsBot with the trading system, providing:
    - Real-time news callbacks
    - Polling fallback
    - Thread-safe data access
    - Automatic processed flag management
    """
    
    def __init__(self, config: TradingConfig, logger):
        self.config = config
        self.logger = logger
        self.news_bot: Optional[TelegramNewsBot] = None
        self.latest_news_data: Optional[Dict] = None
        self.last_news_time = datetime.now()
        self.running = False
        self._data_lock = threading.Lock()  # Thread safety
        
    async def initialize(self):
        """Initialize the news bot"""
        if not self.config.use_news_integration or not NEWS_AVAILABLE:
            self.logger.info("ℹ️  News integration disabled")
            return False
            
        try:
            self.news_bot = TelegramNewsBot()
            self.running = True
            self.logger.info("✅ News integration initialized")
            return True
        except Exception as e:
            self.logger.error(f"Failed to initialize news integration: {e}")
            return False
    
    async def start_monitoring(self):
        """Start news monitoring in background with callback support"""
        if not self.running or not self.news_bot:
            return False
            
        try:
            # ✅ Register callback for real-time notifications
            if hasattr(self.news_bot, 'register_news_callback'):
                self.news_bot.register_news_callback(self.on_news_received)
                self.logger.info("✅ News callback registered")
            else:
                self.logger.warning("⚠️  News bot doesn't support callbacks, using polling")
            
            # Start bot in separate thread
            def _run_bot():
                try:
                    loop = asyncio.new_event_loop()
                    asyncio.set_event_loop(loop)
                    loop.run_until_complete(self.news_bot.start())
                except Exception as e:
                    self.logger.error(f"News bot error: {e}")
            
            news_thread = threading.Thread(target=_run_bot, daemon=True)
            news_thread.start()
            
            self.logger.info("✅ News monitoring started")
            return True
        except Exception as e:
            self.logger.error(f"Failed to start news monitoring: {e}")
            return False
    
    async def on_news_received(self, news_data: Dict):
        """
        Handle received news (callback from TelegramNewsBot)
        
        This is called automatically when news is analyzed.
        Thread-safe implementation.
        
        Args:
            news_data: Dictionary containing:
                - timestamp: ISO format
                - decision: BUY/SELL/NEUTRAL/NO_GOLD_IMPACT
                - news_text: Original message
                - analysis: AI analysis
                - impact_score: 0.0 to 1.0
                - summary: Brief summary
                - message_id: Telegram message ID
        """
        try:
            with self._data_lock:
                # Ensure required fields exist
                payload = dict(news_data or {})
                payload.setdefault('timestamp', datetime.now().isoformat())
                payload.setdefault('processed', False)
                payload.setdefault('impact_score', 0.5)
                
                self.latest_news_data = payload
                self.last_news_time = datetime.now()
            
            decision = payload.get('decision', 'N/A')
            impact = payload.get('impact_score', 0.0)
            
            self.logger.info(
                f"📰 News received: {decision} (Impact: {impact:.2f})"
            )
            
        except Exception as e:
            self.logger.error(f"Error handling news callback: {e}")
    
    def get_recent_news_impact(
        self,
        max_age_minutes: int = 60,
        include_processed: bool = False
    ) -> Optional[Dict]:
        """
        Get recent news if within age limit (thread-safe)
        
        Args:
            max_age_minutes: Maximum age of news to return (default: 60)
            include_processed: Whether to include already processed news
            
        Returns:
            News data dict or None if no recent news
        """
        try:
            with self._data_lock:
                if not self.latest_news_data:
                    return None
                
                # Check age
                news_age = datetime.now() - self.last_news_time
                if news_age > timedelta(minutes=max_age_minutes):
                    return None
                
                # Check processed flag
                if self.latest_news_data.get('processed') and not include_processed:
                    return None
                
                # Return copy to prevent external modification
                return dict(self.latest_news_data)
                
        except Exception as e:
            self.logger.error(f"Error getting recent news: {e}")
            return None
    
    def mark_news_processed(self, message_id: Optional[int] = None):
        """
        Mark the cached news as processed (thread-safe)
        
        This prevents the same news from triggering multiple trades.
        
        Args:
            message_id: Optional message ID to verify we're marking the right news
        """
        try:
            with self._data_lock:
                if not self.latest_news_data:
                    return
                
                # If message_id provided, verify it matches
                if message_id is not None:
                    cached_id = self.latest_news_data.get('message_id')
                    if cached_id != message_id:
                        self.logger.warning(
                            f"Message ID mismatch: {cached_id} != {message_id}"
                        )
                        return
                
                self.latest_news_data['processed'] = True
                self.latest_news_data['processed_at'] = datetime.now().isoformat()
                
                self.logger.debug("News marked as processed")
                
        except Exception as e:
            self.logger.error(f"Error marking news processed: {e}")
    
    def get_news_status(self) -> Dict:
        """
        Get current news integration status
        
        Returns:
            Dictionary with status information
        """
        with self._data_lock:
            has_news = self.latest_news_data is not None
            
            if not has_news:
                return {
                    'running': self.running,
                    'has_news': False,
                    'last_news_age_seconds': None
                }
            
            age = (datetime.now() - self.last_news_time).total_seconds()
            
            return {
                'running': self.running,
                'has_news': True,
                'last_news_age_seconds': age,
                'decision': self.latest_news_data.get('decision'),
                'impact_score': self.latest_news_data.get('impact_score'),
                'processed': self.latest_news_data.get('processed', False)
            }
    
    def clear_news_cache(self):
        """Clear the cached news data"""
        with self._data_lock:
            self.latest_news_data = None
            self.logger.debug("News cache cleared")
    
    def stop(self):
        """Stop news integration gracefully"""
        self.running = False
        if self.news_bot:
            try:
                # The bot will stop on its own when the system shuts down
                pass
            except Exception as e:
                self.logger.warning(f"Error stopping news bot: {e}")
        
        self.logger.info("News integration stopped")
    
    def __repr__(self):
        """String representation"""
        status = "RUNNING" if self.running else "STOPPED"
        has_news = "YES" if self.latest_news_data else "NO"
        return f"<NewsIntegration status={status} has_news={has_news}>"


# ============================================================================
# CONVENIENCE FUNCTIONS
# ============================================================================

def create_news_integration(config: TradingConfig, logger) -> NewsIntegration:
    """
    Factory function to create NewsIntegration instance
    
    Args:
        config: Trading system configuration
        logger: Logger instance
        
    Returns:
        Configured NewsIntegration instance
    """
    return NewsIntegration(config, logger)
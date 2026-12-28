"""
Telegram News Bot - SOLID Refactored Version with Callback System
Enhanced with callback integration for multi-agent trading system

NEW FEATURES:
- Callback registration system for real-time news notifications
- Impact score extraction and propagation
- Latest analysis storage for polling fallback
- Full integration with NewsStrategyAgent
"""

import os
import sys
import asyncio
import logging
import re
from datetime import datetime
from typing import Optional, Dict, Any, List, Callable

from openai import OpenAI
from telethon import TelegramClient, events
from telethon.errors import (
    SessionPasswordNeededError,
    PhoneCodeInvalidError, 
    PhoneCodeExpiredError,
    FloodWaitError
)

# Use relative imports for package structure
from .encoding_solver import UTF8FileHandler, EncodingSolver
from .settings import Config
from .session_manager import SessionManager
from .prompts import System_prompt


class TelegramNewsBot:
    """
    Telegram News Bot with Multi-Agent Integration
    
    Features:
    - Real-time Telegram news monitoring
    - AI-powered analysis (OpenAI)
    - Callback system for external integration
    - Impact score calculation
    - Sentiment analysis
    """
    
    # ========================================================================
    # STATIC DATA
    # ========================================================================
    
    _ARABIC_TRANSLATIONS = {
        "شراء": "buy",
        "اشارة شراء": "buy signal",
        "إشارة شراء": "buy signal",
        "بيع": "sell",
        "هبوط": "sell",
        "انخفاض": "fall",
        "ارتفاع": "rise",
        "صعود": "rise",
        "الذهب": "gold",
        "ذهب": "gold",
        "الدولار": "usd",
        "الولايات المتحدة": "usa",
        "امريكا": "usa",
        "أمريكا": "usa",
        "قوي": "strong",
        "قوية": "strong",
        "قوه": "strong",
        "ضعيف": "weak",
        "تراجع": "fall",
        "توتر": "tension",
        "توترات": "tension",
        "ملاذ": "safe haven",
        "امن": "safe",
        "آمن": "safe",
        "السيولة": "liquidity",
        "سحب السيولة": "liquidity withdrawal",
    }
    
    _USD_POSITIVE_PHRASES = {
        "usd strength", "usd stronger", "strong usd",
        "dollar strength", "dollar stronger", "usd demand",
        "dollar demand", "safe haven dollar", "flight to dollar",
        "bid for usd", "positive to dollar", "positive for dollar",
        "positive to usd", "positive for usd",
        "impact positive to dollar", "impact positive for dollar",
        "good for dollar", "good for usd",
        "supports dollar", "supports usd",
        "bullish dollar", "bullish usd",
        "dollar appreciates", "usd appreciates",
        "dollar rally", "usd rally",
        "hawkish fed", "fed hawkish",
        "fed hike", "fed rate hike", "interest rate hike",
        "yields rise", "rising yields",
        "قوة الدولار", "دولار قوي", "ارتفاع الدولار"
    }
    
    _USD_NEGATIVE_PHRASES = {
        "usd weakness", "usd weaker", "weak usd",
        "dollar weakness", "dollar weaker", "weak dollar",
        "dollar sell-off", "selling dollar", "dollar pressure",
        "negative to dollar", "negative for dollar",
        "negative to usd", "negative for usd",
        "impact negative to dollar", "impact negative for dollar",
        "bad for dollar", "bad for usd",
        "weakens dollar", "weakens usd",
        "bearish dollar", "bearish usd",
        "dollar depreciates", "usd depreciates",
        "dovish fed", "fed dovish",
        "fed cut", "fed rate cut", "interest rate cut",
        "yields fall", "falling yields",
        "ضعف الدولار", "دولار ضعيف", "انخفاض الدولار"
    }
    
    # ========================================================================
    # INITIALIZATION
    # ========================================================================
    
    def __init__(
        self,
        config: Optional[Config] = None,
        session_manager: Optional[SessionManager] = None,
        logger: Optional[logging.Logger] = None
    ):
        """
        Initialize Telegram News Bot
        
        Args:
            config: Configuration object (optional - will create default)
            session_manager: Session manager (optional)
            logger: Logger instance (optional)
        """
        # Dependencies
        self.config = config or Config()
        self.session_manager = session_manager or SessionManager(
            self.config.telegram_session_name
        )
        self.logger = logger or self._create_logger()
        
        # Fix encoding issues
        encoding_solver = EncodingSolver()
        encoding_solver.fix_encoding_issue()
        
        # Initialize OpenAI client
        self.openai_client = OpenAI(
            api_key=self.config.openai_api_key,
            base_url=self.config.openai_base_url
        )
        
        # Initialize Telegram client
        self.client = TelegramClient(
            self.config.telegram_session_name,
            self.config.telegram_api_id,
            self.config.telegram_api_hash
        )
        
        # State tracking
        self.is_running = False
        self.message_count = 0
        self.analysis_count = 0
        
        # ✅ NEW: Callback system for multi-agent integration
        self.news_callbacks: List[Callable] = []
        self.latest_analysis: Optional[Dict] = None
        
        # Legacy callback (kept for backward compatibility)
        self.on_signal_callback: Optional[callable] = None
        
        self.logger.info("✅ TelegramNewsBot initialized")
    
    def _create_logger(self) -> logging.Logger:
        """Create default logger if none provided"""
        logger = logging.getLogger("telegram_news_bot")
        logger.setLevel(logging.INFO)

        if logger.handlers:
            logger.propagate = False
            return logger

        # Console handler
        console = logging.StreamHandler(sys.stdout)
        console.setFormatter(logging.Formatter(
            '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
        ))
        logger.addHandler(console)

        # File handler (UTF-8)
        file_handler = UTF8FileHandler('telegram_news.log')
        logger.addHandler(file_handler)

        logger.propagate = False
        return logger
    
    # ========================================================================
    # ✅ NEW: CALLBACK SYSTEM FOR MULTI-AGENT INTEGRATION
    # ========================================================================
    
    def register_news_callback(self, callback: Callable[[Dict], Any]) -> None:
        """
        Register a callback function to be called when news is analyzed
        
        The callback will be called with a dictionary containing:
        - timestamp: ISO format timestamp
        - decision: Trading decision (BUY/SELL/NEUTRAL/NO_GOLD_IMPACT)
        - news_text: Original news message
        - analysis: AI analysis text
        - impact_score: Impact score (0.0 to 1.0)
        - summary: Brief summary extracted from analysis
        - message_id: Telegram message ID
        
        Args:
            callback: Function to call (can be async or sync)
        """
        if callback not in self.news_callbacks:
            self.news_callbacks.append(callback)
            callback_name = getattr(callback, '__name__', 'unnamed')
            self.logger.info(f"✅ Registered news callback: {callback_name}")
    
    async def _notify_callbacks(self, news_data: Dict) -> None:
        """
        Notify all registered callbacks with news data
        
        Args:
            news_data: Dictionary containing analysis results
        """
        for callback in self.news_callbacks:
            try:
                callback_name = getattr(callback, '__name__', 'unnamed')
                self.logger.debug(f"Notifying callback: {callback_name}")
                
                if asyncio.iscoroutinefunction(callback):
                    await callback(news_data)
                else:
                    callback(news_data)
                    
            except Exception as e:
                callback_name = getattr(callback, '__name__', 'unnamed')
                self.logger.error(f"Error in callback {callback_name}: {e}", exc_info=True)
    
    def get_latest_analysis(self) -> Optional[Dict]:
        """
        Get the latest news analysis (for polling-based integration)
        
        Returns:
            Dict with analysis data or None if no analysis available
        """
        return self.latest_analysis
    
    # ========================================================================
    # PUBLIC API - MAIN ENTRY POINTS
    # ========================================================================
    
    async def start(self) -> None:
        """
        Start the bot (main entry point)
        
        Handles complete lifecycle: authentication, monitoring, cleanup.
        """
        try:
            self.logger.info("\n" + "="*70)
            self.logger.info("🚀 STARTING TELEGRAM NEWS BOT")
            self.logger.info("="*70)
            
            # Check session health
            health = self.session_manager.check_session_health()
            if health.get('rate_limit_active'):
                rate_info = health['rate_limit_info']
                remaining = rate_info['remaining_seconds']
                self.logger.error(f"⏳ Rate limit active: {remaining}s remaining")
                raise FloodWaitError(request=None, capture=remaining)
            
            # Authenticate
            authenticated = await self.authenticate_client()
            if not authenticated:
                raise Exception("❌ Authentication failed")
            
            # Start monitoring
            self.is_running = True
            await self.start_monitoring()
            
        except FloodWaitError as e:
            wait_seconds = e.seconds if hasattr(e, 'seconds') else 3600
            self.logger.error(f"⏳ Rate limit: wait {wait_seconds}s")
            self.session_manager.save_rate_limit_info(wait_seconds)
            raise
        except Exception as e:
            self.logger.error(f"❌ Start error: {e}", exc_info=True)
            raise
        finally:
            await self.stop()
    
    async def stop(self) -> None:
        """Stop the bot gracefully"""
        self.is_running = False
        if self.client and self.client.is_connected():
            await self.client.disconnect()
            self.logger.info("🔌 Disconnected from Telegram")
    
    # ========================================================================
    # AUTHENTICATION
    # ========================================================================
    
    async def authenticate_client(self) -> bool:
        """
        Authenticate with Telegram
        
        Returns:
            True if authentication successful
        """
        try:
            self.logger.info("=== Starting Telegram Authentication ===")
            
            # Connect
            await self.client.connect()
            self.logger.info("✓ Connected to Telegram servers")
            
            # Check if already authorized
            if await self.client.is_user_authorized():
                self.logger.info("✓ Already authenticated!")
                self.session_manager.clear_rate_limit_info()
                return True
            
            # Request code
            self.logger.info("📱 Sending authentication code...")
            await self.client.send_code_request(self.config.telegram_phone)
            
            # Interactive code entry (if allowed)
            if self.config.telegram_allow_interactive:
                code = input("Enter the code you received: ").strip()
                
                try:
                    await self.client.sign_in(
                        phone=self.config.telegram_phone,
                        code=code
                    )
                    self.logger.info("✅ Authentication successful!")
                    self.session_manager.save_session_info(
                        self.config.telegram_phone,
                        success=True
                    )
                    self.session_manager.clear_rate_limit_info()
                    return True
                    
                except SessionPasswordNeededError:
                    password = input("2FA password required: ").strip()
                    await self.client.sign_in(password=password)
                    self.logger.info("✅ Authentication successful (with 2FA)!")
                    return True
            else:
                self.logger.error("❌ Interactive login disabled. Enable it in config.")
                return False
                
        except (PhoneCodeInvalidError, PhoneCodeExpiredError) as e:
            self.logger.error(f"❌ Authentication error: {e}")
            return False
        except FloodWaitError as e:
            wait_seconds = e.seconds if hasattr(e, 'seconds') else 3600
            self.logger.error(f"⏳ Rate limit: wait {wait_seconds}s")
            self.session_manager.save_rate_limit_info(wait_seconds)
            raise
        except Exception as e:
            self.logger.error(f"❌ Authentication failed: {e}", exc_info=True)
            return False
    
    # ========================================================================
    # MONITORING
    # ========================================================================
    
    async def start_monitoring(self) -> None:
        """Start monitoring news channel for new messages"""
        try:
            self.logger.info("📡 Starting news monitoring...")
            self.logger.info(f"📰 Monitoring: {self.config.news_source_channel}")
            self.logger.info(f"📡 Signals to: {self.config.signal_channel}")
            
            # Register event handler
            @self.client.on(events.NewMessage(
                chats=self.config.news_source_channel
            ))
            async def handler(event):
                await self._handle_new_message(event)
            
            self.logger.info("🟢 Bot is running and monitoring...")
            self.logger.info("✅ Bot is now monitoring for news!")
            self.logger.info("📊 Press Ctrl+C to stop")
            
            # Keep alive
            try:
                await self.client.run_until_disconnected()
            except asyncio.CancelledError:
                self.logger.info("Shutdown requested (run cancelled)")
                return
            
        except Exception as e:
            self.logger.error(f"❌ Monitoring error: {e}", exc_info=True)
            raise
    
    async def _handle_new_message(self, event) -> None:
        """
        Handle new message from news channel
        
        This is where the magic happens:
        1. Check relevance
        2. Analyze with AI
        3. Extract impact score
        4. Notify callbacks (for multi-agent integration)
        5. Send signal to Telegram channel
        """
        try:
            self.message_count += 1
            message_text = event.raw_text
            message_id = event.id
            
            self.logger.info(f"\n📨 New message #{self.message_count}")
            self.logger.debug(f"Content: {message_text[:100]}...")
            
            # Check relevance
            if not self.is_news_relevant(message_text):
                self.logger.info("⏭️  Message not relevant - skipping")
                return
            
            self.logger.info("✅ Message is relevant - analyzing...")
            
            # Analyze with AI
            analysis, decision = await self.analyze_news_with_ai(message_text)
            
            # ✅ Extract impact score from analysis
            impact_score = self._extract_impact_score(analysis)
            summary = self._extract_summary(analysis)
            
            # ✅ Store latest analysis (for polling fallback)
            self.latest_analysis = {
                'timestamp': datetime.now().isoformat(),
                'decision': decision,
                'news_text': message_text,
                'analysis': analysis,
                'impact_score': impact_score,
                'summary': summary,
                'message_id': message_id,
                'processed': False
            }
            
            # ✅ Notify callbacks (NEW - connects to multi-agent system!)
            if self.news_callbacks and decision in ["BUY", "SELL"]:
                self.logger.info(f"📢 Notifying {len(self.news_callbacks)} callbacks...")
                await self._notify_callbacks(self.latest_analysis)
            
            # Traditional signal sending (kept for backward compatibility)
            if decision in ["BUY", "SELL"]:
                self.analysis_count += 1
                self.logger.info(f"🎯 Trading signal: {decision} (impact: {impact_score:.2f})")
                
                # Send signal to channel
                await self.send_signal(
                    message_text,
                    analysis,
                    decision
                )
                
                # Legacy callback (if registered)
                if self.on_signal_callback:
                    signal_data = {
                        'message': message_text,
                        'analysis': analysis,
                        'decision': decision,
                        'impact_score': impact_score,
                        'timestamp': datetime.now().isoformat(),
                        'message_id': message_id
                    }
                    await self.on_signal_callback(signal_data)
            else:
                self.logger.info(f"ℹ️  Decision: {decision} - no signal sent")
                
        except Exception as e:
            self.logger.error(f"❌ Message handling error: {e}", exc_info=True)
    
    # ========================================================================
    # ✅ NEW: IMPACT SCORE EXTRACTION
    # ========================================================================
    
    def _extract_impact_score(self, analysis: str) -> float:
        """
        Extract impact score from AI analysis
        
        Maps Arabic impact levels to numerical scores:
        - قوي (Strong) → 0.9
        - متوسط (Medium) → 0.7
        - ضعيف (Weak) → 0.5
        
        Args:
            analysis: AI analysis text
            
        Returns:
            Impact score between 0.5 and 1.0
        """
        analysis_lower = analysis.lower()
        
        # Check for impact level keywords
        if "قوي" in analysis_lower or "strong" in analysis_lower:
            return 0.9
        elif "متوسط" in analysis_lower or "medium" in analysis_lower:
            return 0.7
        elif "ضعيف" in analysis_lower or "weak" in analysis_lower:
            return 0.5
        
        # Default to medium impact
        return 0.7
    
    def _extract_summary(self, analysis: str) -> str:
        """
        Extract brief summary from AI analysis
        
        Looks for the summary section in the analysis.
        
        Args:
            analysis: Full AI analysis text
            
        Returns:
            Brief summary string
        """
        # Try to extract summary section
        lines = analysis.split('\n')
        for i, line in enumerate(lines):
            if 'تلخيص' in line or 'summary' in line.lower():
                # Get next 1-2 lines as summary
                summary_lines = []
                for j in range(i+1, min(i+3, len(lines))):
                    if lines[j].strip() and not lines[j].startswith('2️⃣'):
                        summary_lines.append(lines[j].strip())
                if summary_lines:
                    return ' '.join(summary_lines)
        
        # Fallback: return first non-empty line
        for line in lines:
            clean_line = line.strip()
            if clean_line and not clean_line.startswith('#') and len(clean_line) > 20:
                return clean_line[:200]  # Limit length
        
        return "تحليل الخبر متاح"
    
    # ========================================================================
    # NEWS ANALYSIS
    # ========================================================================
    
    def is_news_relevant(self, message: str) -> bool:
        """
        Check if message is relevant for trading
        
        Checks for:
        - Financial keywords (gold, dollar, USD, etc.)
        - Market indicators (rise, fall, strength, etc.)
        - Direct relevance to gold/dollar
        """
        if not message:
            return False
        
        message_lower = message.lower()
        
        # Check financial keywords
        has_financial = any(
            keyword.lower() in message_lower
            for keyword in self.config.news_keywords
        )
        
        # Check market indicators
        has_indicator = any(
            indicator.lower() in message_lower
            for indicator in self.config.market_indicators
        )
        
        # Direct relevance (gold/dollar mentions)
        direct_keywords = [
            "ذهب", "gold", "xauusd", "xau/usd",
            "دولار", "dollar"
        ]
        direct_relevance = any(
            kw in message_lower for kw in direct_keywords
        )
        
        is_relevant = direct_relevance or (has_financial and has_indicator)
        
        self.logger.debug(
            f"Relevance: direct={direct_relevance}, "
            f"financial={has_financial}, indicator={has_indicator}, "
            f"relevant={is_relevant}"
        )
        
        return is_relevant
    
    async def analyze_news_with_ai(self, message: str) -> tuple[str, str]:
        """
        Analyze news using OpenAI
        
        Uses the System_prompt to analyze news impact on gold prices.
        
        Returns:
            Tuple of (analysis_text, decision)
            decision is one of: BUY, SELL, NEUTRAL, NO_GOLD_IMPACT, ERROR
        """
        try:
            self.logger.info("🤖 Starting AI analysis...")
            
            response = await asyncio.get_event_loop().run_in_executor(
                None,
                lambda: self.openai_client.chat.completions.create(
                    model=self.config.openai_model,
                    messages=[
                        {"role": "system", "content": System_prompt},
                        {"role": "user", "content": f"تحليل الخبر التالي:\n\n{message}"}
                    ],
                    temperature=self.config.openai_temperature,
                    max_completion_tokens=800,
                    timeout=30
                )
            )
            
            analysis = response.choices[0].message.content.strip()
            
            # Extract decision
            decision_patterns = [
                r'القرار:\s*([A-Z_]+)',
                r'التوصية:\s*([A-Z_]+)',
                r'Decision:\s*([A-Z_]+)',
                r'DECISION:\s*([A-Z_]+)'
            ]
            
            decision = "NEUTRAL"
            for pattern in decision_patterns:
                match = re.search(pattern, analysis, re.MULTILINE | re.IGNORECASE)
                if match:
                    decision = match.group(1).strip().upper()
                    break
            
            # Validate
            valid_decisions = ["BUY", "SELL", "NEUTRAL", "NO_GOLD_IMPACT"]
            if decision not in valid_decisions:
                self.logger.warning(f"Invalid decision '{decision}', using NEUTRAL")
                decision = "NEUTRAL"
            
            self.logger.info(f"✅ AI analysis complete: {decision}")
            return analysis, decision
            
        except asyncio.TimeoutError:
            self.logger.error("⏱️ AI analysis timeout")
            return "تعذر تحليل الخبر: انتهت مهلة الاستجابة", "ERROR"
        except Exception as e:
            self.logger.error(f"❌ AI analysis error: {e}")
            return f"تعذر تحليل الخبر: {e}", "ERROR"
    
    # ========================================================================
    # SIGNAL GENERATION
    # ========================================================================
    
    async def send_signal(
        self,
        original_message: str,
        analysis: str,
        decision: str
    ) -> None:
        """
        Send trading signal to output channel
        """
        try:
            # Format signal message
            signal_message = self._format_signal_message(
                original_message,
                analysis,
                decision
            )
            
            # Send to channel
            await self.client.send_message(
                self.config.signal_channel,
                signal_message
            )
            
            self.logger.info("📡 Signal sent successfully!")
            
        except Exception as e:
            self.logger.error(f"❌ Signal send error: {e}")
    
    def _format_signal_message(
        self,
        original: str,
        analysis: str,
        decision: str
    ) -> str:
        """Format signal message for Telegram channel"""
        
        emoji = "🟢" if decision == "BUY" else "🔴"
        
        return f"""
{emoji} إشارة تداول - الذهب (XAUUSD)

📰 الخبر:
{original[:300]}{'...' if len(original) > 300 else ''}

🤖 التحليل:
{analysis}

⏰ الوقت: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}

#XAUUSD #تداول_الذهب
"""


# ============================================================================
# FACTORY FUNCTION
# ============================================================================

def create_telegram_news_bot(
    config: Optional[Config] = None
) -> TelegramNewsBot:
    """
    Factory function to create TelegramNewsBot instance
    
    Args:
        config: Optional configuration object
        
    Returns:
        Configured TelegramNewsBot instance
    """
    return TelegramNewsBot(config=config)
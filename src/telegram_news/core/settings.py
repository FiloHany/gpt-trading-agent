"""
Configuration Management
Following Singleton Pattern and Dependency Inversion Principle

The Config class is a Singleton that provides centralized configuration.
It implements IConfigProvider interface for loose coupling.
"""
import os
import sys
from typing import Any, List, Union, Optional
from pathlib import Path

sys.path.append(os.path.join(os.path.dirname(__file__),".."))
from .interfaces import IConfigProvider, ConfigurationException

class Config(IConfigProvider):
    """
    Singleton Configuration Manager
    
    Provides centralized, validated configuration following:
    - Singleton Pattern: Only one instance
    - Dependency Inversion: Implements IConfigProvider
    - Single Responsibility: Only handles configuration
    """
    _instance: Optional['Config'] = None
    _initialized: bool = False

    def __new__(cls):
        """Singleton pattern implementation"""
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance
    
    
    def __init__(self):
        """Initialize configurataion (only once)"""
        if Config._initialized:
            return
        
        self._load_environment()
        self._config_data = self._load_configuration()

        # Validate on initialization
        is_valid, message = self.validate()
        if not is_valid :
            self._print_error(message)
            raise ConfigurationException(message)
        
        self._print_summary()
        Config._initialized = True

    # ========================================================================
    # INTERFACE IMPLEMENTATION (IConfigProvider)
    # ========================================================================
   
    def get(self, key: str, default: Any = None) -> Any:
        """
        Get configuration value
        Implements IConfigProvider.get()
        """
        return self._config_data.get(key,default)
    
    def validate(self) -> tuple[bool, str]:
        """
        Validate configuration
        Implements IConfigProvider.validate()
        """
        required_keys = [
            'telegram_api_id',
            'telegram_api_hash',
            'telegram_phone',
            'news_source_channel',
            'signal_channel',
            'openai_api_key'
        ]

        missing = [key for key in required_keys if not self._config_data.get(key)]

        if missing:
            return False, f"Missing required configuration: {', '.join(missing)}"
        
        # Validate types
        if not isinstance(self._config_data.get('telegram_api_id'), int):
            return False, "telegram_api_id must be an integer"
        
        # Validate Phone format
        phone = self._config_data.get('telegram_phone', '')
        if not phone.startswith('+'):
            return False, "telegram_phone must start with + (e.g., REDACTED)"

        return True, "Configuration Valid !!"
    
    # ========================================================================
    # PROPERTY ACCESS (TYPE-SAFE)
    # ========================================================================
    
    @property
    def telegram_api_id(self) -> int:
        """Telegram API ID"""
        return self._config_data['telegram_api_id']

    @property
    def telegram_api_hash(self) -> str:
        """Telegram API Hash"""
        return self._config_data['telegram_api_hash']
    
    @property
    def telegram_phone(self) -> str:
        """Phone number with country code"""
        return self._config_data['telegram_phone']
    
    @property
    def telegram_session_name(self) -> str:
        """Session file name"""
        return self._config_data.get('telegram_session_name', 'trading_bot_session')
    
    @property
    def telegram_allow_interactive(self) -> bool:
        """Allow interactive authentication"""
        return self._config_data.get('telegram_allow_interactive', False)
    
    @property
    def news_source_channel(self) -> Union[int, str]:
        """News source channel"""
        return self._config_data['news_source_channel']
    
    @property
    def signal_channel(self) -> Union[int, str]:
        """Signal output channel"""
        return self._config_data['signal_channel']
    
    @property
    def openai_api_key(self) -> str:
        """OpenAI API key"""
        return self._config_data['openai_api_key']
    
    @property
    def openai_model(self) -> str:
        """OpenAI model"""
        return self._config_data.get('openai_model', 'gpt-4o-mini')
    
    @property
    def openai_temperature(self) -> float:
        """OpenAI temperature"""
        return self._config_data.get('openai_temperature', 0.1)
    
    @property
    def openai_base_url(self) -> str:
        """OpenAI base URL"""
        return self._config_data.get('base_url', 'https://api.openai.com/v1')
    
    @property
    def news_keywords(self) -> List[str]:
        """News filtering keywords"""
        return self._NEWS_KEYWORDS
    
    @property
    def market_indicators(self) -> List[str]:
        """Market movement indicators"""
        return self._MARKET_INDICATORS
    
    # ========================================================================
    # PRIVATE HELPER METHODS
    # ========================================================================

    def _load_environment(self) -> None:
        """Load environment variables from .env file"""
        env_paths = [
            Path.cwd() / '.env',
            Path.cwd().parent / '.env',
            Path(__file__).parent.parent / '.env'
        ]
        
        for env_path in env_paths:
            if env_path.exists():
                self._parse_env_file(env_path)
                break
    
    def _parse_env_file(self, path: Path) -> None:
        """Parse .env file"""
        try:
            with open(path, 'r', encoding='utf-8') as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith('#') or '=' not in line:
                        continue
                    
                    key, value = line.split('=', 1)
                    key = key.strip()
                    value = value.strip().strip('"').strip("'")
                    
                    if key and key not in os.environ:
                        os.environ[key] = value
        except Exception as e:
            print(f"⚠️ Warning loading .env: {e}")
         
    def _load_configuration(self) -> dict:
        """Load configuration from environment"""
        # Helper to clean env values (remove inline comments and whitespace)
        def _clean_env(value: Optional[str], default: str = '') -> str:
            if value is None:
                return default
            v = value.strip()
            # Remove inline comments starting with '#'
            if '#' in v:
                v = v.split('#', 1)[0].strip()
            return v or default

        # Parse API ID
        api_id_str = _clean_env(os.getenv('TELEGRAM_API_ID'), '0')
        try:
            api_id = int(api_id_str)
        except ValueError:
            api_id = 0
        
        # Parse channel (can be int or str)
        def parse_channel(value: str) -> Union[int, str]:
            try:
                return int(value)
            except (ValueError, TypeError):
                return value
        
        # Parse boolean
        def parse_bool(value: str) -> bool:
            return value.lower() in {'1', 'true', 'yes', 'y', 'on'}
        
        # Parse float
        def parse_float(value: str, default: float) -> float:
            try:
                return float(value)
            except (ValueError, TypeError):
                return default
        
        return {
            'telegram_api_id': api_id,
            'telegram_api_hash': _clean_env(os.getenv('TELEGRAM_API_HASH'), ''),
            'telegram_phone': _clean_env(os.getenv('TELEGRAM_PHONE'), ''),
            'telegram_session_name': _clean_env(os.getenv('TELEGRAM_SESSION_NAME'), 'trading_bot_session'),
            'telegram_allow_interactive': parse_bool(_clean_env(os.getenv('TELEGRAM_ALLOW_INTERACTIVE_LOGIN'), 'false')),
            'news_source_channel': parse_channel(_clean_env(os.getenv('NEWS_SOURCE_CHANNEL'), '')),
            'signal_channel': parse_channel(_clean_env(os.getenv('SIGNAL_CHANNEL'), '')),
            'openai_api_key': _clean_env(os.getenv('OPENAI_API_KEY'), ''),
            'openai_model': _clean_env(os.getenv('OPENAI_MODEL'), 'gpt-4o-mini'),
            'openai_temperature': parse_float(_clean_env(os.getenv('OPENAI_TEMPERATURE'), '0.1'), 0.1),
            'base_url': _clean_env(os.getenv('BASE_URL'), 'https://api.openai.com/v1')
        }
    
    def _print_error(self, message: str) -> None:
        """Print configuration error"""
        print("\n" + "="*70)
        print("❌ CONFIGURATION ERROR")
        print("="*70)
        print(f"\n{message}\n")
        print("📝 Example .env file:")
        print("-" * 70)
        print("""
            TELEGRAM_API_ID=12345678
            TELEGRAM_API_HASH=your_api_hash_here
            TELEGRAM_PHONE=REDACTED
            NEWS_SOURCE_CHANNEL=@news_channel
            SIGNAL_CHANNEL=@signal_channel
            OPENAI_API_KEY=sk-your-key-here
            TELEGRAM_ALLOW_INTERACTIVE_LOGIN=true
            """)
        print("-" * 70)
        print("💡 Get Telegram credentials: https://my.telegram.org/auth")
        print("="*70 + "\n")
    
    def _print_summary(self) -> None:
        """Print configuration summary"""
        print("\n" + "="*70)
        print("✅ CONFIGURATION LOADED")
        print("="*70)
        print(f"📱 API ID: ***{str(self.telegram_api_id)[-4:]}")
        print(f"📞 Phone: {self.telegram_phone[:3]}***{self.telegram_phone[-4:]}")
        print(f"📰 News: {self.news_source_channel}")
        print(f"📡 Signal: {self.signal_channel}")
        print(f"🤖 OpenAI: {self.openai_model}")
        print(f"🔐 Session: {self.telegram_session_name}")
        print(f"🔓 Interactive: {'Yes' if self.telegram_allow_interactive else 'No'}")
        print("="*70 + "\n")

    # ========================================================================
    # STATIC DATA (KEYWORDS)
    # ========================================================================
    
    _NEWS_KEYWORDS: List[str] = [
        # Gold
        "ذهب", "gold", "XAUUSD", "XAU/USD", "XAU", "أونصة",
        # Dollar
        "دولار", "dollar", "USD", "DXY", "الدولار",
        # Fed
        "الفيدرالي", "Federal", "Fed", "Powell", "فيدرالي", "باول",
        # Rates
        "rates", "معدلات", "الفائدة", "interest", "فوائد", "معدل",
        # Inflation
        "inflation", "التضخم", "تضخم", "أسعار",
        # Employment
        "NFP", "وظائف", "jobs", "البطالة", "unemployment", "عمل", "توظيف",
        # Markets
        "المعادن", "metals", "معادن", "أسواق", "markets",
        # Bonds
        "treasury", "الخزانة", "bonds", "السندات", "سندات", "خزانة",
        # Economic
        "CPI", "مؤشر", "المستهلك", "اقتصاد", "economy", "اقتصادي", "economic",
        # Banking
        "بنك", "bank", "central", "مركزي", "reserve", "احتياطي", "مصرف"
    ]
    
    _MARKET_INDICATORS: List[str] = [
        # Arabic
        "يسجل", "ارتفاع", "انخفاض", "صعود", "هبوط", "تراجع",
        "يرتفع", "ينخفض", "يصعد", "يهبط", "أعلى", "أدنى",
        "مستوى", "قياسي", "قمة", "قاع",
        # English
        "increase", "decrease", "rises", "falls", "higher", "lower",
        "record", "level", "peak", "bottom", "up", "down", "climb",
        "drop", "surge", "plunge", "rally", "decline", "gain", "loss"
    ]

    def is_relevant_message(self, text: str) -> bool :
        """
        Check if message is relevant
        
        Args:
            text: Message text
            
        Returns:
            True if relevant
        """
        if not text:
            return False
        
        text_lower = text.lower()

        has_keyword = any(kw.lower() in text_lower for kw in self._NEWS_KEYWORDS)
        has_indicator = any(ind.lower() in text_lower for ind in self._MARKET_INDICATORS)
        
        return has_keyword and has_indicator
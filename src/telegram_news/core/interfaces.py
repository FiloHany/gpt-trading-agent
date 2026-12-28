"""
Core Interfaces for Telegram News System
Following Interface Segregation Principle (ISP)

Each interface defines a specific contract without unnecessary methods.
Clients depend on abstractions, not implementations.
"""

from abc import ABC, abstractmethod
from typing import Dict, Any
from dataclasses import dataclass
from enum import Enum


class TradingDecision(Enum):
    """Trading decision enumeration"""
    BUY = "BUY"
    SELL = "SELL"
    NEUTRAL = "NEUTRAL"
    NO_GOLD_IMPACT = "NO_GOLD_IMPACT"


class ImpactLevel(Enum):
    """News impact level"""
    WEAK = "ضعيف"
    MEDIUM = "متوسط"
    STRONG = "قوي"


@dataclass
class AnalysisResult:
    """
    Data Transfer Object for analysis results
    Immutable result object following DTO pattern
    """
    summary: str
    expected_impact: str
    decision: TradingDecision
    reasoning: str
    impact_level: ImpactLevel
    confidence: float  # 0.0 to 1.0
    raw_response: str

    def to_dict(self)->Dict[str,Any]:
        """Convert to dictionary for serialization"""
        return {
            'summary': self.summary,
            'expected_impact': self.expected_impact,
            'decision': self.decision.value,
            'reasoning': self.reasoning,
            'impact_level': self.impact_level.value,
            'confidence': self.confidence,
            'raw_response': self.raw_response
        }
    

@dataclass
class NewsMessage:
    """
    Data Transfer Object for news messages
    """
    message_id: int
    text: str
    sender_id: int
    timestamp: str
    channel_name: str

    def __post_init__(self):
        """Validate required fields"""
        if not self.text:
            raise ValueError("Message text cannot be empty")
        if not self.message_id:
            raise ValueError("Message ID is required")
        

# ============================================================================
# INTERFACE SEGREGATION PRINCIPLE (ISP)
# Small, focused interfaces instead of one large interface
# ============================================================================

class INewsAnalyzer(ABC):
    """
    Interface for news analysis
    Single Responsibility: Analyze news and return decision
    """
    @abstractmethod
    async def analyze(self, message:NewsMessage) -> AnalysisResult:
        """
        Analyze news message and return trading decision
        
        Args:
            message: News message to analyze
            
        Returns:
            AnalysisResult with decision and reasoning
            
        Raises:
            AnalysisException: If analysis fails
        """
        pass


    @abstractmethod
    def is_relevant(self, text: str) -> bool:
        """
        Check if message is relevant for analysis
        
        Args:
            text: Message text
            
        Returns:
            True if relevant, False otherwise
        """
        pass


class IMessageHandler(ABC):
    """
    Interface for handling incoming messages
    Single Responsibility: Process and route messages
    """

    @abstractmethod
    async def handle_message(self, message: NewsMessage) -> None:
        """
        Handle incoming message
        
        Args:
            message: Message to handle
            
        Raises:
            MessageHandlingException: If handling fails
        """
        pass

    @abstractmethod
    async def send_signal(self, analysis: AnalysisResult) -> bool:
        """
        Send trading signal to output channel
        
        Args:
            analysis: Analysis result to send
            
        Returns:
            True if sent successfully, False otherwise
        """
        pass


class ISessionManager(ABC):
    """
    Interface for session management
    Single Responsibility: Manage Telegram sessions and rate limits
    """

    @abstractmethod
    def cleanup_old_sessions(self, force: bool = False) -> int:
        """
        Remove old session files
        
        Args:
            force: Force cleanup ignoring safety checks
            
        Returns:
            Number of files removed
        """
        pass

    @abstractmethod
    def has_active_rate_limit(self) -> bool:
        """
        Check if rate limit is active
        
        Returns:
            True if rate limited, False otherwise
        """
        pass

    @abstractmethod
    def save_rate_limit(self, wait_seconds: int) -> None:
        """
        Save rate limit information
        
        Args:
            wait_seconds: Seconds to wait
        """
        pass
    
    @abstractmethod
    def get_session_health(self) -> Dict[str, Any]:
        """
        Get session health status
        
        Returns:
            Dictionary with health information
        """
        pass 


class IAuthenticationService(ABC):
    """
    Interface for authentication
    Single Responsibility: Handle Telegram authentication
    """

    @abstractmethod
    async def authenticate(self, phone: str, allow_interactive: bool = True) -> bool:
        """
        Authenticate with Telegram
        
        Args:
            phone: Phone number
            allow_interactive: Allow interactive code entry
            
        Returns:
            True if authenticated, False otherwise
        """
        pass

    @abstractmethod
    async def is_authenticated(self) -> bool:
        """
        Check if currently authenticated
        
        Returns:
            True if authenticated, False otherwise
        """
        pass
    

class IConfigProvider(ABC):
    """
    Interface for configuration access
    Single Responsibility: Provide configuration values
    """

    @abstractmethod
    def get(self, key: str, default: Any = None) -> Any:
        """
        Get configuration value
        
        Args:
            key: Configuration key
            default: Default value if not found
            
        Returns:
            Configuration value or default
        """
        pass

    @abstractmethod
    def validate(self) -> tuple[bool, str]:
        """
        Validate configuration
        
        Returns:
            Tuple of (is_valid, error_message)
        """
        pass


class ILogger(ABC):
    """
    Interface for logging
    Single Responsibility: Log messages
    """
    
    @abstractmethod
    def info(self, message: str, **kwargs) -> None:
        """Log info message"""
        pass
    
    @abstractmethod
    def error(self, message: str, exc_info: bool = False, **kwargs) -> None:
        """Log error message"""
        pass
    
    @abstractmethod
    def warning(self, message: str, **kwargs) -> None:
        """Log warning message"""
        pass
    
    @abstractmethod
    def debug(self, message: str, **kwargs) -> None:
        """Log debug message"""
        pass


# ============================================================================
# CUSTOM EXCEPTIONS
# ============================================================================

class TelegramNewsException(Exception):
    """Base exception for all telegram news errors"""
    pass


class AnalysisException(TelegramNewsException):
    """Exception during news analysis"""
    pass


class MessageHandlingException(TelegramNewsException):
    """Exception during message handling"""
    pass


class AuthenticationException(TelegramNewsException):
    """Exception during authentication"""
    pass


class ConfigurationException(TelegramNewsException):
    """Exception in configuration"""
    pass


class RateLimitException(TelegramNewsException):
    """Exception when rate limited"""

    def __init__(self, wait_seconds: int, message: str = "Rate limit exceeded"):
        self.wait_seconds = wait_seconds
        super().__init__(f"{message}. Wait {wait_seconds} seconds.")

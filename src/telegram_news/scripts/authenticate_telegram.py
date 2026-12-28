"""
One-time Telegram Authentication
Run this once to create session file
"""

import asyncio
from telethon import TelegramClient
import os

async def authenticate():
    """Authenticate with Telegram"""
    
    # Get credentials from environment or input
    api_id = os.getenv('TELEGRAM_API_ID') or input('Enter your Telegram API ID: ')
    api_hash = os.getenv('TELEGRAM_API_HASH') or input('Enter your Telegram API Hash: ')
    phone = os.getenv('TELEGRAM_PHONE') or input('Enter your phone number (with country code): ')
    
    print("\n🔐 Connecting to Telegram...")
    
    # Create client
    client = TelegramClient('telegram_session', int(api_id), api_hash)
    
    await client.connect()
    
    if not await client.is_user_authorized():
        print(f"📱 Sending code to {phone}...")
        await client.send_code_request(phone)
        
        code = input('Enter the code you received: ')
        
        try:
            await client.sign_in(phone, code)
            print("✅ Authentication successful!")
            print("✅ Session saved to 'telegram_session.session'")
        except Exception as e:
            print(f"❌ Authentication failed: {e}")
            
            # Check if 2FA is enabled
            if 'password' in str(e).lower():
                password = input('2FA enabled. Enter your password: ')
                await client.sign_in(password=password)
                print("✅ Authentication successful with 2FA!")
    else:
        print("✅ Already authenticated!")
    
    await client.disconnect()
    print("\n✅ Setup complete! You can now run your trading system.")

if __name__ == "__main__":
    asyncio.run(authenticate())
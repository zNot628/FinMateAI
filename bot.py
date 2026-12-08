import asyncio
import logging
import os

from aiogram import Bot, Dispatcher
from dotenv import load_dotenv

load_dotenv()

from handlers import router  # noqa: E402
from services import init_db  # noqa: E402


async def main() -> None:
    """Application entry point: validate config, initialize DB, and start polling."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )

    bot_token = os.getenv("BOT_TOKEN")
    gemini_api_key = os.getenv("GEMINI_API_KEY")

    if not bot_token:
        raise RuntimeError("Не задана переменная окружения BOT_TOKEN в файле .env")
    if not gemini_api_key:
        raise RuntimeError("Не задана переменная окружения GEMINI_API_KEY в файле .env")

    await init_db()

    bot = Bot(token=bot_token)
    dp = Dispatcher()
    dp.include_router(router)

    await bot.delete_webhook(drop_pending_updates=True)
    logging.info("FinMate bot started polling...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())

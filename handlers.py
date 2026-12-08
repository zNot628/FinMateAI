import re

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import KeyboardButton, Message, ReplyKeyboardMarkup, ReplyKeyboardRemove

from llm import generate_finance_reply
from services import (
    add_message,
    clear_chat_history,
    gather_external_context,
    get_chat_history,
    get_user_profile,
    save_user_profile,
)

router = Router()

STRATEGIES = (
    "Классика 50/30/20",
    "Максимальная экономия",
    "Комфортные накопления",
)

STRATEGY_KEYBOARD = ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text=strategy)] for strategy in STRATEGIES],
    resize_keyboard=True,
    one_time_keyboard=True,
)


class ProfileStates(StatesGroup):
    waiting_for_income = State()
    waiting_for_goal = State()
    waiting_for_strategy = State()


def _parse_positive_income(raw_text: str) -> str | None:
    """Validate and format a positive numeric income from user input."""
    cleaned = raw_text.strip().lower()
    cleaned = re.sub(r"(руб\.?|р\.?|₽|\$|€|usd|eur|cny|\s+)", "", cleaned)
    cleaned = cleaned.replace(",", ".")
    if not cleaned or not re.fullmatch(r"\d+(\.\d+)?", cleaned):
        return None
    value = float(cleaned)
    if value <= 0:
        return None
    if value.is_integer():
        return str(int(value))
    return f"{value:.2f}"


async def _send_long_message(message: Message, text: str, chunk_size: int = 4000) -> None:
    """Split replies exceeding Telegram's 4096-character limit."""
    if len(text) <= chunk_size:
        await message.answer(text)
        return

    remaining = text
    while remaining:
        if len(remaining) <= chunk_size:
            await message.answer(remaining)
            break
        split_at = remaining.rfind("\n", 0, chunk_size)
        if split_at <= 0:
            split_at = chunk_size
        await message.answer(remaining[:split_at].strip())
        remaining = remaining[split_at:].strip()


@router.message(Command("start"))
async def cmd_start(message: Message, state: FSMContext) -> None:
    """Greet the user, explain bot features, and start profile onboarding."""
    await state.clear()
    await state.set_state(ProfileStates.waiting_for_income)
    await message.answer(
        "Привет! Я FinMate — твой персональный AI-помощник по личным финансам.\n\n"
        "Что я умею:\n"
        "• Рассчитывать личный бюджет и план накоплений под твой доход;\n"
        "• Отвечать по базе знаний финансовой грамотности (50/30/20, подушка безопасности, защита от мошенников, кредиты);\n"
        "• Подсказывать актуальные официальные курсы валют ЦБ РФ (USD, EUR, CNY).\n\n"
        "Давай сначала настроим твой финансовый профиль (перезапустить можно в любой момент через /profile, а очистить историю диалога — через /clear).\n\n"
        "Шаг 1 из 3: Укажи свой чистый ежемесячный доход в рублях (например: 90 000):",
        reply_markup=ReplyKeyboardRemove(),
    )


@router.message(Command("profile"))
async def cmd_profile(message: Message, state: FSMContext) -> None:
    """Restart the 3-step profile onboarding survey."""
    await state.clear()
    await state.set_state(ProfileStates.waiting_for_income)
    await message.answer(
        "Обновим твой финансовый профиль!\n\n"
        "Шаг 1 из 3: Укажи свой чистый ежемесячный доход в рублях (например: 90 000):",
        reply_markup=ReplyKeyboardRemove(),
    )


@router.message(Command("clear"))
async def cmd_clear(message: Message) -> None:
    """Clear stored conversation history for the user."""
    await clear_chat_history(message.from_user.id)
    await message.answer(
        "Память диалога очищена! Можешь задать новый финансовый вопрос.",
    )


@router.message(ProfileStates.waiting_for_income, F.text)
async def process_income(message: Message, state: FSMContext) -> None:
    """Validate monthly income and move to financial goal step."""
    parsed_income = _parse_positive_income(message.text)
    if parsed_income is None:
        await message.answer(
            "Пожалуйста, введи корректное положительное число — твой ежемесячный доход "
            "(например: 85000 или 85 000 руб.)."
        )
        return

    await state.update_data(income=parsed_income)
    await state.set_state(ProfileStates.waiting_for_goal)
    await message.answer(
        "Отлично! Шаг 2 из 3: Какая у тебя финансовая цель и её примерная сумма?\n"
        "Например: «Ноутбук за 120 000 руб.» или «Подушка безопасности 300 000 руб.»."
    )


@router.message(ProfileStates.waiting_for_goal, F.text)
async def process_goal(message: Message, state: FSMContext) -> None:
    """Save financial goal and prompt user to select a budgeting strategy."""
    goal_text = message.text.strip()
    if not goal_text:
        await message.answer(
            "Пожалуйста, опиши свою финансовую цель текстом (например: «Ноутбук за 120 000 руб.»)."
        )
        return

    await state.update_data(goal=goal_text)
    await state.set_state(ProfileStates.waiting_for_strategy)
    await message.answer(
        "Принято! Шаг 3 из 3: Выбери предпочитаемую стратегию ведения бюджета на клавиатуре ниже:",
        reply_markup=STRATEGY_KEYBOARD,
    )


@router.message(ProfileStates.waiting_for_strategy, F.text)
async def process_strategy(message: Message, state: FSMContext) -> None:
    """Persist completed user profile to SQLite and clear FSM state."""
    strategy = message.text.strip()
    if strategy not in STRATEGIES:
        await message.answer(
            "Пожалуйста, выбери одну из трех стратегий с помощью кнопок ниже:",
            reply_markup=STRATEGY_KEYBOARD,
        )
        return

    data = await state.get_data()
    income = data.get("income", "")
    goal = data.get("goal", "")

    await save_user_profile(
        user_id=message.from_user.id,
        income=income,
        goal=goal,
        strategy=strategy,
    )
    await state.clear()

    await message.answer(
        "Профиль успешно сохранен!\n\n"
        f"• Ежемесячный доход: {income} руб.\n"
        f"• Финансовая цель: {goal}\n"
        f"• Стратегия: {strategy}\n\n"
        "Теперь можешь задать любой вопрос по бюджету, накоплениям, кредитам или курсу валют.",
        reply_markup=ReplyKeyboardRemove(),
    )


@router.message(F.text)
async def handle_text_message(message: Message) -> None:
    """Process regular user text questions with profile, history, RAG, CBR API, and Gemini."""
    user_id = message.from_user.id
    user_text = message.text.strip()
    if not user_text:
        return

    await message.bot.send_chat_action(message.chat.id, "typing")

    profile = await get_user_profile(user_id)
    history = await get_chat_history(user_id)
    retrieved_context = await gather_external_context(user_text)

    reply = await generate_finance_reply(
        user_text=user_text,
        profile=profile,
        history=history,
        retrieved_context=retrieved_context,
    )

    await add_message(user_id, "user", user_text)
    await add_message(user_id, "model", reply)

    await _send_long_message(message, reply)


@router.message()
async def fallback_non_text(message: Message) -> None:
    """Fallback handler for stickers, voice messages, photos, documents, etc."""
    await message.answer(
        "Я пока умею работать только с текстовыми сообщениями. "
        "Пожалуйста, напишите ваш финансовый вопрос текстом!"
    )

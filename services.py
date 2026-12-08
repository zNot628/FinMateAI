from datetime import datetime
import xml.etree.ElementTree as ET
import aiohttp
import aiosqlite

from rag import search_knowledge_base

DB_PATH = "finmate.db"
CBR_DAILY_URL = "https://www.cbr-xml-daily.ru/daily_json.js"
CBR_OFFICIAL_XML_URL = "https://www.cbr.ru/scripts/XML_daily.asp"
TARGET_CURRENCIES = ("USD", "EUR", "CNY")
CURRENCY_ROOTS = ("доллар", "евро", "юан", "курс", "валют", "usd", "eur", "cny")


async def init_db() -> None:
    """Initialize SQLite tables for user profiles and conversation history."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                income TEXT,
                goal TEXT,
                strategy TEXT
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                role TEXT,
                content TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        await db.commit()


async def save_user_profile(user_id: int, income: str, goal: str, strategy: str) -> None:
    """Create or update a user's financial profile."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO users (user_id, income, goal, strategy)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                income = excluded.income,
                goal = excluded.goal,
                strategy = excluded.strategy
            """,
            (user_id, income, goal, strategy),
        )
        await db.commit()


async def get_user_profile(user_id: int) -> dict | None:
    """Fetch a user's financial profile or return None if not found."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT user_id, income, goal, strategy FROM users WHERE user_id = ?",
            (user_id,),
        ) as cursor:
            row = await cursor.fetchone()
            if row is None:
                return None
            return dict(row)


async def add_message(user_id: int, role: str, content: str) -> None:
    """Persist a single chat message to SQLite."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO messages (user_id, role, content) VALUES (?, ?, ?)",
            (user_id, role, content),
        )
        await db.commit()


async def get_chat_history(user_id: int, limit: int = 10) -> list[dict]:
    """Return the latest chat messages for a user in chronological order."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            """
            SELECT role, content
            FROM messages
            WHERE user_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (user_id, limit),
        ) as cursor:
            rows = await cursor.fetchall()
            return [dict(row) for row in reversed(rows)]


async def clear_chat_history(user_id: int) -> None:
    """Delete all stored chat messages for a user."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM messages WHERE user_id = ?", (user_id,))
        await db.commit()


def _format_cbr_output(formatted_date: str, rates: dict[str, float]) -> str:
    """Format extracted CBR currency rates into a readable string."""
    lines = [f"Официальные курсы ЦБ РФ на {formatted_date}:"]
    for code in TARGET_CURRENCIES:
        if code in rates:
            lines.append(f"- 1 {code} = {rates[code]:.4f} руб.")
    return "\n".join(lines)


async def _fetch_cbr_json(session: aiohttp.ClientSession) -> str | None:
    """Fetch rates from cbr-xml-daily.ru JSON mirror."""
    async with session.get(CBR_DAILY_URL) as response:
        if response.status != 200:
            return None
        data = await response.json(content_type=None)

    raw_date = data.get("Date", "")
    formatted_date = raw_date[:10]
    try:
        formatted_date = datetime.fromisoformat(raw_date).strftime("%d.%m.%Y")
    except ValueError:
        pass

    valutes = data.get("Valute", {})
    rates: dict[str, float] = {}
    for code in TARGET_CURRENCIES:
        item = valutes.get(code)
        if item:
            nominal = item.get("Nominal", 1) or 1
            rates[code] = float(item["Value"]) / nominal

    return _format_cbr_output(formatted_date, rates) if rates else None


async def _fetch_cbr_xml(session: aiohttp.ClientSession) -> str | None:
    """Fetch rates from the official cbr.ru XML endpoint."""
    async with session.get(CBR_OFFICIAL_XML_URL) as response:
        if response.status != 200:
            return None
        raw_bytes = await response.read()

    xml_text = raw_bytes.decode("cp1251").replace("windows-1251", "utf-8", 1)
    root = ET.fromstring(xml_text)
    formatted_date = root.attrib.get("Date", "")

    rates: dict[str, float] = {}
    for valute in root.findall("Valute"):
        code = valute.findtext("CharCode")
        if code not in TARGET_CURRENCIES:
            continue
        nominal_text = (valute.findtext("Nominal") or "1").replace(",", ".")
        value_text = (valute.findtext("Value") or "").replace(",", ".")
        if value_text:
            rates[code] = float(value_text) / (float(nominal_text) or 1.0)

    return _format_cbr_output(formatted_date, rates) if rates else None


async def get_cbr_rates() -> str:
    """Fetch official USD, EUR, and CNY exchange rates from the Central Bank of Russia."""
    timeout = aiohttp.ClientTimeout(total=5)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        for fetcher in (_fetch_cbr_json, _fetch_cbr_xml):
            try:
                result = await fetcher(session)
                if result:
                    return result
            except Exception:
                continue
    return "Не удалось получить актуальные курсы ЦБ РФ из-за ошибки сети или таймаута."


async def gather_external_context(user_text: str) -> str:
    """Collect currency rates (by intent) and matching knowledge base sections."""
    context_parts: list[str] = []
    lowered = user_text.lower()

    if any(root in lowered for root in CURRENCY_ROOTS):
        rates_text = await get_cbr_rates()
        if rates_text:
            context_parts.append(f"[АКТУАЛЬНЫЕ КУРСЫ ВАЛЮТ ЦБ РФ]\n{rates_text}")

    kb_text = search_knowledge_base(user_text)
    if kb_text:
        context_parts.append(f"[МАТЕРИАЛЫ ИЗ БАЗЫ ЗНАНИЙ]\n{kb_text}")

    return "\n\n".join(context_parts)

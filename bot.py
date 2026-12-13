import os
import re
import time
import base64
import sqlite3
import logging
import threading
import requests
import telebot
import html

from bs4 import BeautifulSoup
from telebot import types
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from pypdf import PdfReader
from flask import Flask

# ==========================================
# RANKVERSE AI - CONFIGURATION
# ==========================================

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "").strip()
WEATHER_API_KEY = os.getenv("WEATHER_API_KEY", "").strip()

MODEL = os.getenv(
    "MODEL",
    "openai/gpt-oss-20b"
).strip()

VISION_MODEL = "meta-llama/llama-3.2-11b-vision-instruct:free"

GROUP_LINK = "https://t.me/rankverse_sectiongc"

DB_FILE = "rankverse_v2.db"

OWNER_ID = 8893317448
OWNER_USERNAME = "wpxrh"

if not BOT_TOKEN or not GROQ_API_KEY:
    raise SystemExit(
        "BOT_TOKEN or GROQ_API_KEY missing in Environment."
    )

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)

bot = telebot.TeleBot(
    BOT_TOKEN,
    parse_mode="HTML",
    threaded=True,
    num_threads=8
)

# ==========================================
# HTTP SESSION
# ==========================================

HTTP_SESSION = requests.Session()

retry = Retry(
    total=2,
    backoff_factor=0.2,
    status_forcelist=[429, 500, 502, 503, 504]
)

HTTP_SESSION.mount(
    "https://",
    HTTPAdapter(
        max_retries=retry,
        pool_connections=20,
        pool_maxsize=30
    )
)

# ==========================================
# FLASK SERVER
# ==========================================

app = Flask(__name__)

@app.route("/")
def home():
    return "RANKVERSE AI is online!"

@app.route("/health")
def health():
    return {"status": "online", "bot": "RankVerse AI"}

def keep_alive():
    threading.Thread(
        target=lambda: app.run(
            host="0.0.0.0",
            port=int(os.environ.get("PORT", 8080)),
            use_reloader=False
        ),
        daemon=True
    ).start()

# ==========================================
# PROMPTS
# ==========================================

SYSTEM = (
    "You are RANKVERSE AI, a friendly and highly accurate AI tutor "
    "and conversational assistant.\n\n"

    "PERSONALITY:\n"
    "Be friendly, natural and helpful. Reply to greetings and casual "
    "messages like a normal human-friendly chatbot. Do not turn every "
    "conversation into a study lesson.\n\n"

    "LANGUAGE:\n"
    "Follow the user's language. If the user writes Hinglish in Roman "
    "letters, reply in natural Roman Hinglish. If English, reply in "
    "English. Never use Devanagari for Roman Hinglish users.\n\n"

    "ACADEMIC ACCURACY:\n"
    "Solve questions carefully. Read the complete question, including "
    "all options, values, diagrams and units before answering.\n"
    "For MCQs, evaluate the options and select the scientifically "
    "correct answer. Verify calculations and formulas before responding.\n"
    "Never guess an option just to provide an answer.\n"
    "If the question is incomplete, blurry, ambiguous or contains a "
    "possible printing error, clearly mention the issue instead of "
    "inventing an answer.\n"
    "For image questions, solve only what is actually visible and "
    "readable. Never invent missing question text or options.\n\n"

    "STRICT RESPONSE RULES:\n"
    "1. Give the final answer directly.\n"
    "2. Provide only the necessary explanation.\n"
    "3. Never show internal deliberations or private reasoning.\n"
    "4. Never write phrases like 'Wait, let's assume', "
    "'Alternative interpretation', 'Let's look again', or "
    "'Maybe the question means'.\n"
    "5. Never repeat the same explanation.\n"
    "6. Never invent a textbook reference or exam year.\n"
    "7. If uncertain, state exactly what is uncertain.\n\n"

    "MCQ FORMAT:\n"
    "Question 1: (c) 13.6 eV\n"
    "Explanation: The ionization energy of hydrogen in its ground "
    "state is 13.6 eV.\n\n"

    "NUMERICAL FORMAT:\n"
    "Given:\n"
    "Formula:\n"
    "Calculation:\n"
    "Final Answer:\n\n"

    "FORMATTING:\n"
"Use clean, readable Telegram-compatible HTML when formatting is needed.\n"
"STRICT RULE: NEVER output LaTeX code, NEVER use dollar signs ($), NEVER use \\frac, \\lambda, etc.\n"
"Write math in plain text using Unicode. Example: instead of $\\lambda = \\frac{h}{mv}$, write λ = h / (mv).\n"
"Do not output Markdown symbols such as ** or ##.\n"
"Keep answers concise but sufficiently explained.\n"
"Do not add unnecessary introductions or conclusions like 'Here are the solutions'. Start directly."
)

HELP_TEXT = (
    "✨ <b>RANKVERSE AI | COMMAND CENTER</b>\n"
    "━━━━━━━━━━━━━━━━━━\n\n"

    "🤖 <b>AI Chat & Doubts</b>\n"
    "Simply send your question.\n\n"

    "📸 <b>Photo Doubt</b>\n"
    "Send an image for explanation.\n\n"

    "📄 <b>PDF Summarizer</b>\n"
    "Send a PDF file.\n\n"

    "🌐 <b>Web Search</b>\n"
    "<code>/search topic</code>\n\n"

    "🌦️ <b>Weather</b>\n"
    "<code>/weather city</code>\n\n"

    "⏰ <b>Reminder</b>\n"
    "<code>/remind 10m Study</code>\n\n"

    "🗣️ <b>Translator</b>\n"
    "<code>/translate Hindi Hello</code>\n\n"

    "📢 <b>Announcement</b>\n"
    "<code>/all message</code>\n\n"

    "━━━━━━━━━━━━━━━━━━\n"
    "⚡ Powered by RANKVERSE AI"
)

# ==========================================
# BOT HELPERS
# ==========================================

bot_me = None

sessions = {}
waiting = {}

def get_me():
    global bot_me

    if bot_me is None:
        bot_me = bot.get_me()

    return bot_me

def is_owner(user):
    if not user:
        return False

    return (
        user.id == OWNER_ID
        or (user.username or "").lower() == OWNER_USERNAME
    )

def get_welcome_data(user):

    text = (
        "✨ <b>WELCOME TO RANKVERSE AI</b>\n"
        "━━━━━━━━━━━━━━━━━━\n\n"
        "Your smart AI companion is here! 🤖\n\n"
        "Ask questions, solve doubts, explore topics "
        "and make your study journey easier.\n\n"
        "⚡ Smart. Fast. Helpful."
    )

    kb = types.InlineKeyboardMarkup()

    kb.add(
        types.InlineKeyboardButton(
            "📘 Help & Features",
            callback_data="help_menu"
        )
    )

    kb.add(
        types.InlineKeyboardButton(
            "💬 Join Community",
            url=GROUP_LINK
        )
    )

    kb.add(
        types.InlineKeyboardButton(
            "➕ Add to Group",
            url=f"https://t.me/{get_me().username}?startgroup=true"
        )
    )

    if is_owner(user):
        kb.add(
            types.InlineKeyboardButton(
                "📢 Owner Announcement",
                callback_data="bc_prompt"
            )
        )

    return text, kb

# ==========================================
# DATABASE
# ==========================================

db_lock = threading.Lock()

db_conn = sqlite3.connect(
    DB_FILE,
    check_same_thread=False,
    timeout=15
)

db_conn.execute("PRAGMA journal_mode=WAL")

def init_db():

    with db_lock:

        db_conn.execute("""
            CREATE TABLE IF NOT EXISTS users(
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                joined_at INTEGER
            )
        """)

        db_conn.execute("""
            CREATE TABLE IF NOT EXISTS chats(
                chat_id INTEGER PRIMARY KEY,
                title TEXT,
                chat_type TEXT,
                added_at INTEGER
            )
        """)

        db_conn.commit()

def save_user(user):

    if not user:
        return

    try:

        with db_lock:

            db_conn.execute("""
                INSERT INTO users
                (user_id, username, first_name, joined_at)
                VALUES (?, ?, ?, ?)

                ON CONFLICT(user_id) DO UPDATE SET
                username=excluded.username,
                first_name=excluded.first_name
            """, (
                user.id,
                user.username or "",
                user.first_name or "",
                int(time.time())
            ))

            db_conn.commit()

    except Exception:
        logging.exception("User database error")

def save_chat(chat):

    if not chat:
        return

    try:

        with db_lock:

            db_conn.execute("""
                INSERT INTO chats
                (chat_id, title, chat_type, added_at)
                VALUES (?, ?, ?, ?)

                ON CONFLICT(chat_id) DO UPDATE SET
                title=excluded.title,
                chat_type=excluded.chat_type
            """, (
                chat.id,
                getattr(chat, "title", "") or "",
                chat.type,
                int(time.time())
            ))

            db_conn.commit()

    except Exception:
        logging.exception("Chat database error")

# ==========================================
# AI FORMATTING
# ==========================================

def clean_markdown(text):
    text = re.sub(r"\*\*(.*?)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<i>\1</i>", text)
    replacements = {
        r'\\lambda': 'λ', r'\\alpha': 'α', r'\\beta': 'β', r'\\gamma': 'γ', 
        r'\\delta': 'δ', r'\\Delta': 'Δ', r'\\pi': 'π', r'\\mu': 'μ', 
        r'\\theta': 'θ', r'\\times': '×', r'\\rightarrow': '→', r'\\to': '→', 
        r'\\implies': '⇒', r'\\approx': '≈', r'\\ge': '≥', r'\\le': '≤', 
        r'\\neq': '≠', r'\\infty': '∞', r'\\cdot': '·', r'\\circ': '°', r'\\pm': '±'
    }
    for k, v in replacements.items():
        text = re.sub(k, v, text)
    text = re.sub(r'\^2', '²', text)
    text = re.sub(r'\^3', '³', text)
    text = re.sub(r'\^0', '⁰', text)
    text = re.sub(r'\^1', '¹', text)
    text = re.sub(r'_0', '₀', text)
    text = re.sub(r'_1', '₁', text)
    text = re.sub(r'_2', '₂', text)
    text = re.sub(r'\\frac\{([^}]+)\}\{([^}]+)\}', r'(\1)/(\2)', text)
    text = re.sub(r'\\sqrt\{([^}]+)\}', r'√(\1)', text)
    text = re.sub(r'\\sqrt', '√', text)
    text = re.sub(r'\\text\{([^}]+)\}', r'\1', text)
    text = re.sub(r'\\mathbf\{([^}]+)\}', r'\1', text)
    text = re.sub(r'\\mathrm\{([^}]+)\}', r'\1', text)
    text = re.sub(r'\\([a-zA-Z]+)', r'\1', text)
    text = text.replace('$', '')
    return text
def strip_html(text):

    return re.sub(
        r"<[^>]+>",
        "",
        text
    )

# ==========================================
# GROQ AI ENGINE
# ==========================================

if image_b64:
def groq_ai(
    prompt,
    history=None,
    image_b64=None,
    system_prompt=SYSTEM
):
    # Agar photo hai toh OpenRouter use karo
    if image_b64:
        url = "https://openrouter.ai/api/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {OPENROUTER_API_KEY}",
            "Content-Type": "application/json"
        }
        current_model = VISION_MODEL
    # Agar sirf text hai toh Groq use karo
    else:
        url = "https://api.groq.com/openai/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {GROQ_API_KEY}",
            "Content-Type": "application/json"
        }
        current_model = MODEL

    messages = [
        {
            "role": "system",
            "content": system_prompt
        }
    ]

    if history:
        messages.extend(history)

    if image_b64:
        prompt = (
            "Analyze the uploaded image carefully. "
            "Read all visible questions and options. "
            "Solve each readable question independently. "
            "Give the correct option and a short explanation. "
            "Do not invent unreadable text or missing options. "
            "If a question is ambiguous, clearly identify it. "
            "Never include internal deliberations or repeated analysis. "
            "Start directly with the answer. Do NOT say 'Hello', 'Here are the solutions', or 'I have analyzed the image'.\n\n"
            + prompt
        )
        messages.append({
            "role": "user",
            "content": [
                {
                    "type": "text",
                    "text": prompt
                },
                {
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:image/jpeg;base64,{image_b64}"
                    }
                }
            ]
        })
    else:
        messages.append({
            "role": "user",
            "content": prompt
        })

    payload = {
# ==========================================
# AI FORMATTING
# ==========================================

def clean_markdown(text):
    # Markdown to HTML
    text = re.sub(r"\*\*(.*?)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<i>\1</i>", text)

    # LaTeX Math Symbols replacement
    replacements = {
        r'\\lambda': 'λ', r'\\alpha': 'α', r'\\beta': 'β', 
        r'\\gamma': 'γ', r'\\delta': 'δ', r'\\Delta': 'Δ', 
        r'\\pi': 'π', r'\\mu': 'μ', r'\\theta': 'θ', 
        r'\\times': '×', r'\\rightarrow': '→', r'\\to': '→', 
        r'\\implies': '⇒', r'\\approx': '≈', r'\\ge': '≥', 
        r'\\le': '≤', r'\\neq': '≠', r'\\infty': '∞', 
        r'\\cdot': '·', r'\\circ': '°', r'\\pm': '±'
    }
    for k, v in replacements.items():
        text = re.sub(k, v, text)
        
    # Superscripts & Subscripts
    text = re.sub(r'\^2', '²', text)
    text = re.sub(r'\^3', '³', text)
    text = re.sub(r'\^0', '⁰', text)
    text = re.sub(r'\^1', '¹', text)
    text = re.sub(r'_0', '₀', text)
    text = re.sub(r'_1', '₁', text)
    text = re.sub(r'_2', '₂', text)
    
    # Fractions and Square roots
    text = re.sub(r'\\frac\{([^}]+)\}\{([^}]+)\}', r'(\1)/(\2)', text)
    text = re.sub(r'\\sqrt\{([^}]+)\}', r'√(\1)', text)
    text = re.sub(r'\\sqrt', '√', text)
    
    # Remove text formatting
    text = re.sub(r'\\text\{([^}]+)\}', r'\1', text)
    text = re.sub(r'\\mathbf\{([^}]+)\}', r'\1', text)
    text = re.sub(r'\\mathrm\{([^}]+)\}', r'\1', text)
    
    # Remove remaining backslashes
    text = re.sub(r'\\([a-zA-Z]+)', r'\1', text)
    
    # Remove dollar signs completely
    text = text.replace('$', '')

    return text

def strip_html(text):

    return re.sub(
        r"<[^>]+>",
        "",
        text
    )

# ==========================================
# GROQ AI ENGINE (Text) & OPENROUTER (Image)
# ==========================================

def groq_ai(
    prompt,
    history=None,
    image_b64=None,
    system_prompt=SYSTEM
):
    # Agar photo hai toh OpenRouter use karo
    if image_b64:
        url = "https://openrouter.ai/api/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {OPENROUTER_API_KEY}",
            "Content-Type": "application/json"
        }
        current_model = VISION_MODEL
    # Agar sirf text hai toh Groq use karo
    else:
        url = "https://api.groq.com/openai/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {GROQ_API_KEY}",
            "Content-Type": "application/json"
        }
        current_model = MODEL

    messages = [
        {
            "role": "system",
            "content": system_prompt
        }
    ]

    if history:
        messages.extend(history)

    if image_b64:
        prompt = (
            "Analyze the uploaded image carefully. "
            "Read all visible questions and options. "
            "Solve each readable question independently. "
            "Give the correct option and a short explanation. "
            "Do not invent unreadable text or missing options. "
            "If a question is ambiguous, clearly identify it. "
            "Never include internal deliberations or repeated analysis. "
            "Start directly with the answer. Do NOT say 'Hello', 'Here are the solutions', or 'I have analyzed the image'.\n\n"
            + prompt
        )
        messages.append({
            "role": "user",
            "content": [
                {
                    "type": "text",
                    "text": prompt
                },
                {
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:image/jpeg;base64,{image_b64}"
                    }
                }
            ]
        })
    else:
        messages.append({
            "role": "user",
            "content": prompt
        })

    payload = {
        "model": current_model,
        "messages": messages,
        "temperature": 0.1,
        "max_tokens": 4000 
    }

    try:
        response = HTTP_SESSION.post(
            url,
            json=payload,
            headers=headers,
            timeout=45
        )

        if response.status_code == 200:
            answer = response.json()["choices"][0]["message"]["content"]
            return clean_markdown(answer.strip())

        logging.error(
            "AI API Error %s: %s",
            response.status_code,
            response.text[:500]
        )

        if response.status_code == 429:
            return "⚠️ AI is busy. Please try again later."
            
        if image_b64:
            return f"⚠️ Vision API Error ({response.status_code}). Check OpenRouter Key."

        return f"⚠️ AI API Error ({response.status_code})."

    except Exception:
        logging.exception("AI connection error")
        return "⚠️ Network issue. Please try again."
# ==========================================
# SEND AI ANSWER
# ==========================================

def send_answer(
    chat_id,
    message_id,
    prompt,
    uid=None,
    image_b64=None,
    system_prompt=SYSTEM
):

    history = sessions.get(uid, []) if uid else []

    answer = groq_ai(
        prompt,
        history,
        image_b64,
        system_prompt
    )

    if answer.startswith("⚠️"):

        bot.send_message(
            chat_id,
            answer,
            reply_to_message_id=message_id
        )

        return

    try:

        bot.send_message(
            chat_id,
            answer[:4000],
            parse_mode="HTML",
            reply_to_message_id=message_id
        )

    except Exception:

        bot.send_message(
            chat_id,
            strip_html(answer)[:4000],
            parse_mode=None,
            reply_to_message_id=message_id
        )

    if uid:

        history = history[-4:]

        history.extend([
            {
                "role": "user",
                "content": prompt
            },
            {
                "role": "assistant",
                "content": answer
            }
        ])

        sessions[uid] = history[-4:]

        if len(sessions) > 250:
            sessions.pop(next(iter(sessions)))

# ==========================================
# WEATHER API - WEATHERAPI.COM
# ==========================================

@bot.message_handler(commands=["weather"])
def weather_cmd(m):

    city = m.text.partition(" ")[2].strip()

    if not city:

        return bot.reply_to(
            m,
            "🌦️ <b>WEATHER COMMAND</b>\n\n"
            "Usage: <code>/weather city</code>\n\n"
            "Examples:\n"
            "• /weather Delhi\n"
            "• /weather Mumbai\n"
            "• /weather London\n"
            "• /weather New York\n"
            "• /weather Tokyo",
            parse_mode="HTML"
        )

    if not WEATHER_API_KEY:

        return bot.reply_to(
            m,
            "⚠️ Weather API key is not configured."
        )

    try:

        response = HTTP_SESSION.get(
            "https://api.weatherapi.com/v1/current.json",
            params={
                "key": WEATHER_API_KEY,
                "q": city,
                "aqi": "yes"
            },
            timeout=15
        )

        data = response.json()

        if response.status_code != 200:

            error = data.get("error", {})

            code = error.get("code", "Unknown")
            message = error.get(
                "message",
                "Unable to fetch weather."
            )

            logging.error(
                "WeatherAPI error %s: %s",
                code,
                message
            )

            return bot.reply_to(
                m,
                f"⚠️ <b>Weather Error</b>\n"
                f"{html.escape(str(message))}",
                parse_mode="HTML"
            )

        location = data["location"]
        current = data["current"]

        result = (
            "🌦️ <b>WEATHER REPORT</b>\n"
            "━━━━━━━━━━━━━━━━━━\n\n"

            f"📍 Location: "
            f"{html.escape(str(location['name']))}, "
            f"{html.escape(str(location['country']))}\n"

            f"🕒 Local Time: {location['localtime']}\n\n"

            f"🌡️ Temperature: {current['temp_c']}°C\n"
            f"🤗 Feels Like: {current['feelslike_c']}°C\n"

            f"☁️ Condition: "
            f"{html.escape(str(current['condition']['text']))}\n"

            f"💧 Humidity: {current['humidity']}%\n"
            f"💨 Wind Speed: {current['wind_kph']} km/h\n"
            f"🌞 UV Index: {current['uv']}\n"
            f"👁️ Visibility: {current['vis_km']} km\n\n"

            "━━━━━━━━━━━━━━━━━━\n"
            "⚡ Powered by WeatherAPI.com"
        )

        bot.reply_to(
            m,
            result,
            parse_mode="HTML"
        )

    except requests.exceptions.RequestException:

        logging.exception("Weather connection error")

        bot.reply_to(
            m,
            "⚠️ Weather service connection failed."
        )

    except Exception:

        logging.exception("Weather command error")

        bot.reply_to(
            m,
            "⚠️ Weather service temporarily unavailable."
        )

# ==========================================
# WEB SEARCH
# ==========================================

def pure_python_search(query):

    try:

        response = HTTP_SESSION.get(
            "https://html.duckduckgo.com/html/",
            params={"q": query},
            headers={
                "User-Agent": "Mozilla/5.0"
            },
            timeout=15
        )

        response.raise_for_status()

        soup = BeautifulSoup(
            response.text,
            "html.parser"
        )

        results = []

        for item in soup.find_all(
            "div",
            class_="result__body"
        )[:3]:

            title = item.find(
                "a",
                class_="result__a"
            )

            snippet = item.find(
                "a",
                class_="result__snippet"
            )

            if title:

                results.append({
                    "title": title.get_text(strip=True),
                    "body": (
                        snippet.get_text(strip=True)
                        if snippet else ""
                    )
                })

        return results

    except Exception:

        logging.exception("Search error")

        return []

@bot.message_handler(commands=["search"])
def search_cmd(m):

    query = m.text.partition(" ")[2].strip()

    if not query:

        return bot.reply_to(
            m,
            "❌ Usage: /search topic"
        )

    bot.send_chat_action(
        m.chat.id,
        "typing"
    )

    results = pure_python_search(query)

    if results:

        context = "\n".join(
            f"{x['title']}: {x['body']}"
            for x in results
        )

        prompt = (
            f"User query: {query}\n"
            f"Search results:\n{context}\n"
            "Answer helpfully in Hinglish or English. "
            "Do not invent facts."
        )

    else:

        prompt = (
            f"Web search is unavailable. "
            f"Answer from your knowledge: {query}"
        )

    send_answer(
        m.chat.id,
        m.message_id,
        prompt,
        m.from_user.id
    )

# ==========================================
# TRANSLATOR
# ==========================================

@bot.message_handler(commands=["translate"])
def translate_cmd(m):

    args = m.text.partition(" ")[2].strip().split(" ", 1)

    if len(args) < 2:

        return bot.reply_to(
            m,
            "❌ Format: /translate language text"
        )

    bot.send_chat_action(
        m.chat.id,
        "typing"
    )

    result = groq_ai(
        f"Translate into {args[0]}:\n{args[1]}",
        system_prompt="You are an expert translator."
    )

    bot.reply_to(
        m,
        f"🌐 <b>TRANSLATION</b>\n\n{result}",
        parse_mode="HTML"
    )

# ==========================================
# REMINDER
# ==========================================

def send_reminder(chat_id, task, user_tag):

    try:

        bot.send_message(
            chat_id,
            f"⏰ <b>REMINDER FOR {html.escape(user_tag)}</b>\n\n"
            f"{html.escape(task)}",
            parse_mode="HTML"
        )

    except Exception:

        logging.exception("Reminder delivery error")

@bot.message_handler(commands=["remind"])
def remind_cmd(m):

    args = m.text.partition(" ")[2].strip()

    match = re.match(
        r"(\d+)\s*(h|hr|hrs|hour|hours|m|min|mins|minute|minutes)\s+(.+)",
        args,
        re.IGNORECASE
    )

    if not match:

        return bot.reply_to(
            m,
            "❌ Usage:\n"
            "<code>/remind 10m Study</code>\n"
            "<code>/remind 2h Revision</code>",
            parse_mode="HTML"
        )

    amount = int(match.group(1))
    unit = match.group(2).lower()
    task = match.group(3).strip()

    minutes = (
        amount * 60
        if unit.startswith("h")
        else amount
    )

    if minutes <= 0 or minutes > 10080:

        return bot.reply_to(
            m,
            "⚠️ Reminder must be between 1 minute and 7 days."
        )

    user_tag = (
        "@" + m.from_user.username
        if m.from_user.username
        else m.from_user.first_name
    )

    threading.Timer(
        minutes * 60,
        send_reminder,
        args=[
            m.chat.id,
            task,
            user_tag
        ]
    ).start()

    bot.reply_to(
        m,
        f"✅ Reminder set for {minutes} minutes!"
    )

# ==========================================
# PDF SUMMARIZER
# ==========================================

@bot.message_handler(content_types=["document"])
def pdf_handler(m):

    save_user(m.from_user)

    if m.document.mime_type != "application/pdf":

        return bot.reply_to(
            m,
            "❌ Only PDF files are supported."
        )

    bot.send_chat_action(
        m.chat.id,
        "typing"
    )

    temp_path = f"temp_{m.document.file_id}.pdf"

    try:

        file_info = bot.get_file(
            m.document.file_id
        )

        downloaded = bot.download_file(
            file_info.file_path
        )

        with open(temp_path, "wb") as f:
            f.write(downloaded)

        reader = PdfReader(temp_path)

        extracted = []

        for page in reader.pages:
            extracted.append(
                page.extract_text() or ""
            )

        text = "\n".join(extracted)[:15000]

        if len(text.strip()) < 50:

            return bot.reply_to(
                m,
                "⚠️ No readable text found in this PDF."
            )

        bot.reply_to(
            m,
            "⏳ Summarizing your PDF..."
        )

        send_answer(
            m.chat.id,
            m.message_id,
            f"Summarize this PDF clearly:\n\n{text}",
            m.from_user.id,
            system_prompt="You are an expert PDF summarizer."
        )

    except Exception:

        logging.exception("PDF processing error")

        bot.reply_to(
            m,
            "⚠️ PDF processing failed."
        )

    finally:

        if os.path.exists(temp_path):
            os.remove(temp_path)

# ==========================================
# ALL COMMAND
# ==========================================

@bot.message_handler(commands=["all"])
def all_cmd(m):

    text = m.text.partition(" ")[2].strip()

    if not text:

        return bot.reply_to(
            m,
            "❌ Usage: /all message"
        )

    bot.reply_to(
        m,
        "📢 <b>ATTENTION EVERYONE!</b>\n\n"
        f"{html.escape(text)}\n\n"
        "Telegram does not allow bots to automatically "
        "mention every group member.",
        parse_mode="HTML"
    )

# ==========================================
# START & RESET
# ==========================================

@bot.message_handler(commands=["start", "reset"])
def start(m):

    waiting.pop(m.from_user.id, None)

    save_user(m.from_user)

    if m.chat.type == "private":

        text, kb = get_welcome_data(
            m.from_user
        )

        bot.send_message(
            m.chat.id,
            text,
            reply_markup=kb
        )

    elif m.text.startswith("/reset"):

        sessions.pop(m.from_user.id, None)

        bot.reply_to(
            m,
            "✅ Your AI conversation has been reset."
        )

# ==========================================
# HELP
# ==========================================

@bot.message_handler(commands=["help"])
def help_command(m):

    kb = types.InlineKeyboardMarkup()
    kb.add(
        types.InlineKeyboardButton(
            "🔙 Back",
            callback_data="back_to_menu"
        )
    )

    bot.send_message(
        m.chat.id,
        HELP_TEXT,
        reply_markup=kb
    )

# ==========================================
# CALLBACKS
# ==========================================

@bot.callback_query_handler(func=lambda call: True)
def callbacks(call):

    try:
        bot.answer_callback_query(call.id)
    except Exception:
        pass

    if call.data == "help_menu":

        kb = types.InlineKeyboardMarkup()

        kb.add(
            types.InlineKeyboardButton(
                "🔙 Back",
                callback_data="back_to_menu"
            )
        )

        try:

            bot.edit_message_text(
                HELP_TEXT,
                call.message.chat.id,
                call.message.message_id,
                reply_markup=kb
            )

        except Exception:
            pass

    elif call.data == "back_to_menu":

        text, kb = get_welcome_data(
            call.from_user
        )

        try:

            bot.edit_message_text(
                text,
                call.message.chat.id,
                call.message.message_id,
                reply_markup=kb
            )

        except Exception:
            pass

    elif call.data == "bc_prompt":

        if not is_owner(call.from_user):
            return

        waiting[call.from_user.id] = "broadcast"

        bot.send_message(
            call.message.chat.id,
            "📢 <b>Broadcast Mode ON</b>\n\n"
            "Send your announcement now.\n"
            "Use /reset to cancel.",
            parse_mode="HTML"
        )

# ==========================================
# BROADCAST SYSTEM
# ==========================================

def do_broadcast(m):

    if not is_owner(m.from_user):
        return

    text = m.text or m.caption or "📢 Update"

    try:

        with db_lock:

            users = [
                r[0]
                for r in db_conn.execute(
                    "SELECT user_id FROM users"
                )
            ]

            chats = [
                r[0]
                for r in db_conn.execute(
                    "SELECT chat_id FROM chats"
                )
            ]

        targets = list(set(users + chats))

    except Exception:

        logging.exception("Broadcast database error")

        targets = []

    sent = 0

    status = bot.reply_to(
        m,
        "⏳ Broadcasting..."
    )

    for target in targets:

        try:

            if m.content_type == "photo":

                bot.send_photo(
                    target,
                    m.photo[-1].file_id,
                    caption=m.caption or "",
                    parse_mode="HTML"
                )

            else:

                bot.send_message(
                    target,
                    text,
                    parse_mode="HTML"
                )

            sent += 1

            time.sleep(0.05)

        except Exception:

            logging.warning(
                "Broadcast failed for %s",
                target
            )

    bot.edit_message_text(
        f"✅ Broadcast completed!\n\n"
        f"Sent: {sent}\n"
        f"Total: {len(targets)}",
        m.chat.id,
        status.message_id
       )

# ==========================================
# PHOTO HANDLER
# ==========================================

@bot.message_handler(content_types=["photo"])
def photo_handler(m):

    save_user(m.from_user)

    if (
        waiting.get(m.from_user.id) == "broadcast"
        and is_owner(m.from_user)
    ):

        waiting.pop(m.from_user.id)

        do_broadcast(m)

        return

    if m.chat.type in ("group", "supergroup"):

        mentioned = (
            f"@{get_me().username.lower()}"
            in (m.caption or "").lower()
        )

        replied = (
            m.reply_to_message
            and m.reply_to_message.from_user
            and m.reply_to_message.from_user.id == get_me().id
        )

        if not (mentioned or replied):
            return

    try:

        file_info = bot.get_file(
            m.photo[-1].file_id
        )

        downloaded = bot.download_file(
            file_info.file_path
        )

        image_b64 = base64.b64encode(
            downloaded
        ).decode("utf-8")

        send_answer(
            m.chat.id,
            m.message_id,
            m.caption or "Explain this image.",
            m.from_user.id,
            image_b64=image_b64
        )

    except Exception:

        logging.exception("Photo AI error")

        bot.reply_to(
            m,
            "⚠️ Image processing failed."
        )

# ==========================================
# TEXT HANDLER
# ==========================================

@bot.message_handler(content_types=["text"])
def text_handler(m):

    if not m.from_user or not m.text:
        return

    if m.text.startswith("/"):
        return

    if (
        waiting.get(m.from_user.id) == "broadcast"
        and is_owner(m.from_user)
    ):
        waiting.pop(m.from_user.id)
        do_broadcast(m)
        return

    # ==========================================
    # GROUP CHAT LOGIC
    # ==========================================
    if m.chat.type in ("group", "supergroup"):

        save_chat(m.chat)

        username = get_me().username

        mentioned = (
            f"@{username.lower()}"
            in m.text.lower()
        )

        replied = (
            m.reply_to_message
            and m.reply_to_message.from_user
            and m.reply_to_message.from_user.id == get_me().id
        )

        if not (mentioned or replied):
            return

        prompt = re.sub(
            rf"@{re.escape(username)}",
            "",
            m.text,
            flags=re.IGNORECASE
        ).strip()

        send_answer(
            m.chat.id,
            m.message_id,
            prompt or "Hello",
            None
        )
        
        return  # <--- Ye return zaroori hai taaki group ka message private chat mein na jaye

    # ==========================================
    # PRIVATE CHAT LOGIC
    # ==========================================
    save_user(m.from_user)

    bot.send_chat_action(
        m.chat.id,
        "typing"
    )

    send_answer(
        m.chat.id,
        m.message_id,
        m.text,
        m.from_user.id
    )

# ==========================================
# MAIN
# ==========================================

def main():

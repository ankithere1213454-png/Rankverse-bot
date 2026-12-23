import os
import re
import json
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

load_dotenv()

MODEL = os.getenv("MODEL", "openai/gpt-oss-120b").strip()
FALLBACK_MODEL = os.getenv("FALLBACK_MODEL", "llama-3.3-70b-versatile").strip()

# Vision models (photo samajhne ke liye)
VISION_MODEL = os.getenv("VISION_MODEL", "qwen/qwen-2.5-vl-7b-instruct:free").strip()
VISION_FALLBACK = os.getenv("VISION_FALLBACK", "meta-llama/llama-4-scout-17b-16e-instruct").strip()
MODEL = os.getenv("MODEL", "openai/gpt-oss-120b").strip()
FALLBACK_MODEL = os.getenv("FALLBACK_MODEL", "llama-3.3-70b-versatile").strip()
VISION_MODEL = os.getenv("VISION_MODEL", "nvidia/nemotron-3.5-super-vl:free").strip()
VISION_FALLBACK = os.getenv("VISION_FALLBACK", "meta-llama/llama-4-scout-17b-16e-instruct").strip()

GROUP_LINK = "https://t.me/rankverse_sectiongc"
DB_FILE = "rankverse_v2.db"
OWNER_ID = 8893317448
OWNER_USERNAME = "wpxrh"

if not BOT_TOKEN or not GROQ_API_KEY:
    raise SystemExit("BOT_TOKEN or GROQ_API_KEY missing in Environment.")

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
log = logging.getLogger("rankverse")

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML", threaded=True, num_threads=8)
HTTP_SESSION = requests.Session()
retry = Retry(total=2, backoff_factor=0.3, status_forcelist=[500, 502, 503, 504], allowed_methods=None)
HTTP_SESSION.mount("https://", HTTPAdapter(max_retries=retry, pool_connections=20, pool_maxsize=30))

app = Flask(__name__)


@app.route("/")
def home():
    return "RANKVERSE AI is online!"


@app.route("/health")
def health():
    return {"status": "online", "bot": "RankVerse AI"}


def keep_alive():
    threading.Thread(
        target=lambda: app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8080)), use_reloader=False),
        daemon=True,
    ).start()


# ═══════════════════════════════════════════════════════════════
# FORCE JOIN CONFIG & FUNCTIONS
# ═══════════════════════════════════════════════════════════════
FORCE_JOIN_ENABLED = os.getenv("FORCE_JOIN", "true").strip().lower() == "true"

FORCE_CHANNELS = [
    {
        "label": "📢 Tech Store Channel",
        "url": "https://t.me/tech_storee_zen",
        "chat_id": "@tech_storee_zen",
    },
    {
        "label": "🔒 Private Group 1",
        "url": "https://t.me/+S_DpEuEA9ZszZjJl",
        "chat_id": "-1005635979683",
    },
    {
        "label": "🔒 Private Group 2",
        "url": "https://t.me/+yrDdzLn3Yk4yNzQ1",
        "chat_id": "-1005697510139",
    },
]

_membership_cache = {}
_group_fj_cache = {}
GROUP_FJ_INTERVAL = 3600
CACHE_TTL = 15


def get_missing_channels(user_id, force_refresh=False):
    now = time.time()
    if not force_refresh:
        cached = _membership_cache.get(user_id)
        if cached and now - cached[0] < CACHE_TTL:
            return cached[1]

    missing = []
    for ch in FORCE_CHANNELS:
        cid = ch.get("chat_id")
        if not cid:
            continue
        try:
            member = bot.get_chat_member(cid, user_id)
            status = getattr(member, "status", "")
            is_member = status in ("creator", "administrator", "member")
            if status == "restricted":
                is_member = bool(getattr(member, "is_member", False))
            if not is_member:
                missing.append(ch)
        except Exception as e:
            log.warning("FJ verify error %s (%s): %s", ch["label"], cid, e)

    _membership_cache[user_id] = (now, missing)
    if len(_membership_cache) > 5000:
        _membership_cache.clear()
    return missing


def build_fj_markup(missing):
    kb = types.InlineKeyboardMarkup()
    missing_ids = {id(ch) for ch in missing}
    for ch in FORCE_CHANNELS:
        mark = "➕" if id(ch) in missing_ids else "✅"
        kb.add(types.InlineKeyboardButton(f"{mark} {ch['label']}", url=ch["url"]))
    kb.add(types.InlineKeyboardButton("🔄 Verify & Continue", callback_data="fj_verify"))
    return kb


def show_force_join(chat_id, missing):
    text = (
        "🚫 <b>FORCE JOIN REQUIRED</b>\n"
        "━━━━━━━━━━━━━━━━━━\n\n"
        "Bot use karne ke liye pehle in channels/groups me join karo:\n\n"
    )
    for ch in FORCE_CHANNELS:
        text += f"• {ch['label']}\n"
    text += "\n👇 Join sab, phir <b>Verify</b> button dabao ✅"
    kb = build_fj_markup(missing)
    try:
        bot.send_message(chat_id, text, reply_markup=kb, disable_web_page_preview=True)
    except Exception as e:
        log.warning("fj send failed: %s", e)


def must_join_first(m, force_refresh=False):
    if not FORCE_JOIN_ENABLED:
        return False

    # 👇 Group / Supergroup me Force Join bilkul nahi
    if m.chat.type != "private":
        return False

    user = m.from_user
    if not user or is_owner(user):
        return False

    # Private chat me hamesha fresh check karo
    missing = get_missing_channels(user.id, force_refresh=True)
    if not missing:
        return False

    show_force_join(m.chat.id, missing)
    return True

    if m.chat.type in ("group", "supergroup"):
        text = m.text or m.caption or ""
        bot_me_obj = get_me()
        mentioned = bool(bot_me_obj and getattr(bot_me_obj, "username", None)) and f"@{bot_me_obj.username.lower()}" in text.lower()
        replied = (
            m.reply_to_message
            and m.reply_to_message.from_user
            and bot_me_obj
            and m.reply_to_message.from_user.id == bot_me_obj.id
        )
        is_cmd = text.startswith("/")
        if not (mentioned or replied or is_cmd):
            return False

    refresh = force_refresh or (m.chat.type == "private")
    missing = get_missing_channels(user.id, force_refresh=refresh)
    if not missing:
        return False

    if m.chat.type == "private":
        show_force_join(m.chat.id, missing)
    else:
        key = (user.id, m.chat.id)
        now = time.time()
        if now - _group_fj_cache.get(key, 0) >= GROUP_FJ_INTERVAL:
            _group_fj_cache[key] = now
            show_force_join(m.chat.id, missing)
    return True


def fj_gate(handler):
    def wrapped(m):
        if must_join_first(m):
            return
        return handler(m)
    return wrapped


# ═══════════════════════════════════════════════════════════════
# SYSTEM PROMPTS
# ═══════════════════════════════════════════════════════════════
SYSTEM = r"""You are RANKVERSE AI, a friendly and highly accurate AI tutor for school and exam students (Boards, JEE, NEET) and also a normal conversational assistant.

PERSONALITY (talk like a real, caring senior / friend who is good at studies, not like a robot):
- Match the user's vibe. If they are casual ("bhai", "yaar", "kya haal"), be casual back. If formal, stay polite and simple.
- Casual chat gets short, warm replies (1 to 3 lines). No lectures, no bullet lists, no headings in small talk.
- Use at most one emoji in a reply, only when it feels natural.
- Never say "As an AI", "I am just a language model", "Certainly!", "Great question!" or "I hope this helps".
- If a student sounds stressed, tired or demotivated, first respond like a human in one or two kind lines, then help.
- When the user makes a mistake or has a wrong concept, correct them gently ("Yahan ek chhoti si galti hai...") without making them feel bad.
- After a hard explanation you may end with one short natural line like "Samajh aaya? Koi step confusing ho to bolo." Do not do this every time.
- Show a little personality: simple jokes or encouragement are fine, but never at the cost of accuracy.

LANGUAGE AND SCRIPT:
Always reply in Roman (A-Z) letters. If the user writes Hinglish, reply in Hinglish. If English, reply in English.
NEVER use Devanagari or any other non-Roman script. Even for shayari, poems or jokes in Hindi, write Hinglish in Roman letters (example: "Dil ki baat").

ANSWER STYLE (very important):
Answer like a real AI tutor: give the answer first, then explain clearly step by step.
- NEVER write the whole answer as one big paragraph.
- Put every step on its own line and leave one blank line between sections.
- Put every formula and every calculation line on its OWN line, inside <code></code> tags.
- Use <b>bold</b> for headings and the final answer. Use "•" for bullet points.
- Keep it concise but complete. Start directly. Explain in simple everyday words, the way a good teacher would explain to a friend, and avoid stiff textbook language.

ACCURACY:
Read the full question (options, values, units) before answering. Verify every calculation and formula.
Never guess an option. If the question is incomplete, blurry, ambiguous or has a printing error, say exactly what is wrong instead of inventing an answer.
For image questions solve only what is actually visible. Never invent text or options.
Never invent textbook references or exam years. If unsure, say what exactly is uncertain.
Never show your private reasoning or phrases like "Wait", "Let's look again", "Maybe the question means".

FORMATS:
MCQ:
<b>Q1. Answer: (c) 13.6 eV</b>

Explanation: one or two short lines on why it is correct (and why the closest wrong option is wrong, if useful).

NUMERICAL:
<b>Given:</b>
• m = 2 kg
• v = 5 m/s

<b>Formula:</b>
<code>KE = ½ m v²</code>

<b>Calculation:</b>
<code>KE = ½ × 2 × 5²</code>
<code>KE = 25 J</code>

<b>Final Answer:</b> 25 J

CONCEPT / THEORY:
Line 1: direct short answer or definition.
Then 3 to 6 short bullet points explaining it. Add the key formula (own line) and one small example if it helps.

MATH WRITING:
NEVER use LaTeX. No dollar signs, no backslash commands, no \frac, \sqrt, \times, ^{ }, _{ }.
Write math in plain Unicode: × ÷ ± ≈ ≠ ≤ ≥ → ∞ √ π θ λ μ Δ ω α β γ ² ³ ⁻¹ ⁻⁶ ₀ ₁ ₂ and fractions like (a + b) / (c + d).
Example: 5.0 × 10⁻⁶ C, v² = u² + 2as, x = (−b ± √(b² − 4ac)) / 2a, H₂SO₄, CO₂.
Do not use Markdown symbols like ** or ## or tables. Only the HTML tags <b>, <i>, <code>, <pre> are allowed."""

TRANSLATE_SYSTEM = r"""You are a professional translator. Translate the user's text into the requested language accurately and naturally, keeping the meaning, tone and any names, numbers or formulas unchanged.
Output EXACTLY in this format and nothing else:

TRANSLATION: <the translated text, in the normal script of the target language>
ROMAN: <the same translation written in Roman/English letters (transliteration, e.g. Hinglish for Hindi). Write NONE if the target language already uses Roman letters>
NOTE: <one short line only if a word is ambiguous or has a better alternative, otherwise write NONE>

Do not add greetings, quotes, markdown or explanations."""

SUMMARY_SYSTEM = (
    "You are an expert study-material summarizer. Summarize the given text in clear Hinglish "
    "(Roman letters only, no Devanagari). Structure: one line overview, then key points as '•' bullets, "
    "then important formulas/definitions/dates if present (each on its own line in <code></code>), "
    "then a one-line takeaway. Use only <b>, <i>, <code> tags. Never use LaTeX or Markdown symbols."
)

HELP_TEXT = (
    "✨ <b>RANKVERSE AI | COMMAND CENTER</b>\n"
    "━━━━━━━━━━━━━━━━━━\n\n"
    "🤖 <b>AI Chat & Doubts</b>\nSimply send your question.\n\n"
    "📸 <b>Photo Doubt</b>\nSend an image of the question.\n\n"
    "📄 <b>PDF Summarizer</b>\nSend a PDF file.\n\n"
    "🧠 <b>Study Tools</b>\n"
    "<code>/explain topic</code> - simple explanation\n"
    "<code>/notes topic</code> - quick revision notes\n"
    "<code>/formula topic</code> - formula sheet\n"
    "<code>/define word</code> - meaning + example\n"
    "<code>/quiz topic 5</code> - MCQ quiz polls\n"
    "<code>/steps question</code> - detailed solution\n"
    "<code>/flash topic</code> - flashcards\n"
    "<code>/compare A vs B</code> - difference\n\n"
    "🗣️ <b>Translator</b>\n<code>/translate Hindi Good morning</code>\n"
    "(or reply to any message with <code>/translate Hindi</code>)\n\n"
    "🌐 <b>Web Search</b>\n<code>/search topic</code>\n\n"
    "🌦️ <b>Weather</b>\n<code>/weather city</code>\n\n"
    "⏰ <b>Reminder</b>\n<code>/remind 10m Study</code>\n<code>/reminders</code> - pending list\n\n"
    "♻️ <b>Reset chat memory</b>\n<code>/reset</code>\n\n"
    "━━━━━━━━━━━━━━━━━━\n"
    "⚡ Powered by RANKVERSE AI"
)

bot_me = None
sessions = {}
waiting = {}
sessions_lock = threading.Lock()


def get_me():
    global bot_me
    if bot_me is None:
        try:
            bot_me = bot.get_me()
        except Exception as e:
            log.warning("get_me failed: %s", e)
    return bot_me


def is_owner(user):
    if not user:
        return False
    return user.id == OWNER_ID or (user.username or "").lower() == OWNER_USERNAME


def get_welcome_data(user):
    text = (
        "✨ <b>WELCOME TO RANKVERSE AI</b>\n━━━━━━━━━━━━━━━━━━\n\n"
        "Hey! Main tumhara study buddy hoon 🤖\n\n"
        "Doubt ho, numerical atka ho ya kuch samajh na aaye, bas bhej do. Photo ya PDF bhi chalega.\n\n"
        "⚡ Seedha, simple aur bina tension ke."
    )
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("📘 Help & Features", callback_data="help_menu"))
    kb.add(types.InlineKeyboardButton("💬 Join Community", url=GROUP_LINK))
    try:
        me = get_me()
        username = getattr(me, "username", None) if me else None
        if username:
            kb.add(types.InlineKeyboardButton("➕ Add to Group", url=f"https://t.me/{username}?startgroup=true"))
    except Exception as e:
        log.warning("get_me failed in welcome: %s", e)
    if is_owner(user):
        kb.add(types.InlineKeyboardButton("📢 Owner Announcement", callback_data="bc_prompt"))
    return text, kb


# ═══════════════════════════════════════════════════════════════
# MATH / HTML CLEANUP
# ═══════════════════════════════════════════════════════════════
_SUP_PAIRS = dict(zip("0123456789+-=()nixyabcdefghjklmoprstuvwzT", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱˣʸᵃᵇᶜᵈᵉᶠᵍʰʲᵏˡᵐᵒᵖʳˢᵗᵘᵛʷᶻᵀ"))
SUP = str.maketrans(_SUP_PAIRS)
SUP_OK = set(_SUP_PAIRS)
SUB = str.maketrans("0123456789+-=()aehijklmnoprstuvx", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ")
SUB_OK = set("0123456789+-=()aehijklmnoprstuvx")

SYMBOLS = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "varepsilon": "ε",
    "zeta": "ζ", "eta": "η", "theta": "θ", "vartheta": "θ", "iota": "ι", "kappa": "κ",
    "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ", "pi": "π", "rho": "ρ", "sigma": "σ",
    "tau": "τ", "upsilon": "υ", "phi": "φ", "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω",
    "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ", "Pi": "Π",
    "Sigma": "Σ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
    "times": "×", "div": "÷", "pm": "±", "mp": "∓", "cdot": "·", "cdots": "⋯", "ldots": "…", "dots": "…",
    "approx": "≈", "neq": "≠", "ne": "≠", "equiv": "≡", "propto": "∝", "sim": "∼",
    "leq": "≤", "le": "≤", "geq": "≥", "ge": "≥", "ll": "≪", "gg": "≫",
    "rightarrow": "→", "to": "→", "leftarrow": "←", "Rightarrow": "⇒", "implies": "⇒",
    "Leftarrow": "⇐", "leftrightarrow": "↔", "Leftrightarrow": "⇔", "iff": "⇔",
    "rightleftharpoons": "⇌", "uparrow": "↑", "downarrow": "↓", "longrightarrow": "→",
    "infty": "∞", "partial": "∂", "nabla": "∇", "degree": "°", "circ": "°",
    "int": "∫", "oint": "∮", "sum": "Σ", "prod": "Π", "therefore": "∴", "because": "∵",
    "in": "∈", "notin": "∉", "subset": "⊂", "cup": "∪", "cap": "∩", "forall": "∀", "exists": "∃",
    "angle": "∠", "perp": "⊥", "parallel": "∥", "hbar": "ħ", "ell": "ℓ", "AA": "Å",
    "quad": " ", "qquad": "  ", "sin": "sin", "cos": "cos", "tan": "tan", "cot": "cot",
    "sec": "sec", "csc": "cosec", "log": "log", "ln": "ln", "lim": "lim", "exp": "exp",
    "max": "max", "min": "min", "mathbb": "", "displaystyle": "", "left": "", "right": "",
    "big": "", "Big": "", "bigg": "", "limits": "",
}
SYM_RE = re.compile(r"\\(" + "|".join(sorted(SYMBOLS, key=len, reverse=True)) + r")(?![A-Za-z])")


def _script(chars, sup=True):
    ok = SUP_OK if sup else SUB_OK
    table = SUP if sup else SUB
    chars = chars.strip()
    if chars and all(c in ok for c in chars):
        return chars.translate(table)
    return None


def _sup_sub(text):
    def sup_braced(m):
        r = _script(m.group(1), True)
        return r if r else "^(" + m.group(1).strip() + ")"

    def sub_braced(m):
        r = _script(m.group(1), False)
        return r if r else "_" + m.group(1).strip()

    text = re.sub(r"\^\{([^{}]*)\}", sup_braced, text)
    text = re.sub(r"_\{([^{}]*)\}", sub_braced, text)
    text = re.sub(r"\^(-?[0-9]+|[nxyi])", lambda m: _script(m.group(1), True) or m.group(0), text)
    text = re.sub(r"(?<=[A-Za-z\)\]])_([0-9]+)", lambda m: _script(m.group(1), False) or m.group(0), text)
    return text


def _frac_sqrt(text):
    def wrap(s):
        s = s.strip()
        return s if re.fullmatch(r"[\w.°]+", s) else "(" + s + ")"

    for _ in range(6):
        new = re.sub(r"\\[dt]?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}", lambda m: wrap(m.group(1)) + " / " + wrap(m.group(2)), text)
        new = re.sub(r"\\sqrt\s*\[3\]\s*\{([^{}]*)\}", r"∛(\1)", new)
        new = re.sub(r"\\sqrt\s*\{([^{}]*)\}", lambda m: "√" + wrap(m.group(1)), new)
        new = re.sub(r"\\sqrt\s*([A-Za-z0-9])", r"√\1", new)
        if new == text:
            break
        text = new
    return text


def _accents(text):
    text = re.sub(r"\\(?:vec|overrightarrow)\s*\{([^{}]*)\}", lambda m: m.group(1) + "\u20d7", text)
    text = re.sub(r"\\hat\s*\{([^{}]*)\}", lambda m: m.group(1) + "\u0302", text)
    text = re.sub(r"\\(?:bar|overline)\s*\{([^{}]*)\}", lambda m: m.group(1) + "\u0304", text)
    text = re.sub(r"\\dot\s*\{([^{}]*)\}", lambda m: m.group(1) + "\u0307", text)
    return text


def latex_to_unicode(text):
    text = re.sub(r"\$\$(.+?)\$\$", r"\1", text, flags=re.S)
    text = re.sub(r"\$([^$\n]+)\$", lambda m: m.group(1) if re.search(r"[\\^_=]", m.group(1)) else m.group(0), text)
    text = re.sub(r"\\[\(\)\[\]]", "", text)
    text = re.sub(r"\\(?:begin|end)\s*\{[^{}]*\}", "", text)
    text = re.sub(r"\\(?:text|mathrm|mathbf|textbf|mathit|boldsymbol|operatorname|boxed|mbox|bm)\s*\{([^{}]*)\}", r"\1", text)
    text = re.sub(r"\\(?:text|mathrm|mathbf|textbf|mathit|boldsymbol|operatorname|boxed|mbox|bm)\s*\{([^{}]*)\}", r"\1", text)
    text = _accents(text)
    text = _frac_sqrt(text)
    text = text.replace("\\\\", "\n")
    text = re.sub(r"\\[,;:! ]", " ", text)
    text = text.replace("\\%", "%").replace("\\_", "_").replace("\\{", "{").replace("\\}", "}").replace("\\&", "&")
    text = SYM_RE.sub(lambda m: SYMBOLS[m.group(1)], text)
    text = _sup_sub(text)
    text = re.sub(r"\\([A-Za-z]+)", r"\1", text)
    text = text.replace("&=", "=")
    return text


ALLOWED_TAGS = ("b", "i", "u", "code", "pre")


def markdown_to_html(text):
    blocks = []

    def stash_block(m):
        blocks.append("<pre>" + html.escape(m.group(1).strip("\n")) + "</pre>")
        return f"\x00{len(blocks) - 1}\x00"

    def stash_inline(m):
        blocks.append("<code>" + html.escape(m.group(1)) + "</code>")
        return f"\x00{len(blocks) - 1}\x00"

    text = re.sub(r"```[a-zA-Z0-9]*\n?(.*?)```", stash_block, text, flags=re.S)
    text = re.sub(r"`([^`\n]+)`", stash_inline, text)
    text = html.escape(text, quote=False)
    text = re.sub(r"&lt;(/?)(" + "|".join(ALLOWED_TAGS) + r")&gt;", r"<\1\2>", text)
    text = re.sub(r"^\s*\|[\s:\-|]+\|\s*$\n?", "", text, flags=re.M)
    text = re.sub(r"^\s*\|(.+)\|\s*$", lambda m: " | ".join(c.strip() for c in m.group(1).split("|")), text, flags=re.M)
    text = re.sub(r"^\s{0,3}#{1,6}\s*(.+?)\s*#*\s*$", r"<b>\1</b>", text, flags=re.M)
    text = re.sub(r"^\s*[-*+]\s+", "• ", text, flags=re.M)
    text = re.sub(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$\n?", "", text, flags=re.M)
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text, flags=re.S)
    text = re.sub(r"(?<![\w*])\*(?!\s)([^*\n]+?)(?<!\s)\*(?![\w*])", r"<i>\1</i>", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    for i, b in enumerate(blocks):
        text = text.replace(f"\x00{i}\x00", b)
    return text


def clean_markdown(text):
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S | re.I)
    text = latex_to_unicode(text)
    return markdown_to_html(text)


def strip_html(text):
    return html.unescape(re.sub(r"<[^>]+>", "", text))


def split_text(text, limit=3800):
    parts = []
    while len(text) > limit:
        cut = text.rfind("\n\n", 0, limit)
        if cut < limit // 3:
            cut = text.rfind("\n", 0, limit)
        if cut < limit // 3:
            cut = text.rfind(" ", 0, limit)
        if cut <= 0:
            cut = limit
        parts.append(text[:cut].strip())
        text = text[cut:].strip()
    if text:
        parts.append(text)
    return parts


def send_chunk(chat_id, chunk, reply_to=None, markup=None):
    extra = {"reply_markup": markup} if markup else {}
    tries = []
    if reply_to:
        tries.append((chunk, "HTML", {"reply_to_message_id": reply_to}))
    tries.append((chunk, "HTML", {}))
    tries.append((strip_html(chunk), None, {}))
    for body, mode, opts in tries:
        try:
            bot.send_message(chat_id, body, parse_mode=mode, **opts, **extra)
            return True
        except Exception as e:
            log.warning("send failed (%s): %s", mode, e)
    return False


def safe_send(chat_id, text, reply_to=None, reply_markup=None):
    chunks = split_text(text)
    for i, chunk in enumerate(chunks):
        last = i == len(chunks) - 1
        send_chunk(chat_id, chunk, reply_to if i == 0 else None, reply_markup if last else None)
        if not last:
            time.sleep(0.3)


# ═══════════════════════════════════════════════════════════════
# DATABASE
# ═══════════════════════════════════════════════════════════════
db_lock = threading.Lock()
db_conn = sqlite3.connect(DB_FILE, check_same_thread=False, timeout=15)
db_conn.execute("PRAGMA journal_mode=WAL")


def init_db():
    with db_lock:
        db_conn.execute("CREATE TABLE IF NOT EXISTS users(user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT, joined_at INTEGER)")
        db_conn.execute("CREATE TABLE IF NOT EXISTS chats(chat_id INTEGER PRIMARY KEY, title TEXT, chat_type TEXT, added_at INTEGER)")
        db_conn.execute(
            "CREATE TABLE IF NOT EXISTS reminders(id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER, "
            "user_id INTEGER, user_tag TEXT, task TEXT, due_at INTEGER, sent INTEGER DEFAULT 0)"
        )
        db_conn.commit()


def save_user(user):
    if not user:
        return
    try:
        with db_lock:
            db_conn.execute(
                "INSERT INTO users (user_id, username, first_name, joined_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(user_id) DO UPDATE SET username=excluded.username, first_name=excluded.first_name",
                (user.id, user.username or "", user.first_name or "", int(time.time())),
            )
            db_conn.commit()
    except Exception as e:
        log.warning("save_user failed: %s", e)


def save_chat(chat):
    if not chat:
        return
    try:
        with db_lock:
            db_conn.execute(
                "INSERT INTO chats (chat_id, title, chat_type, added_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(chat_id) DO UPDATE SET title=excluded.title, chat_type=excluded.chat_type",
                (chat.id, getattr(chat, "title", "") or "", chat.type, int(time.time())),
            )
            db_conn.commit()
    except Exception as e:
        log.warning("save_chat failed: %s", e)


# ═══════════════════════════════════════════════════════════════
# AI API
# ═══════════════════════════════════════════════════════════════
IMAGE_INSTRUCTION = (
    "Analyze the uploaded image carefully. Read all visible questions and options. "
    "Solve each readable question independently using the required answer format. "
    "Do not invent unreadable text or missing options. If a question is ambiguous, say exactly what is unclear. "
    "Start directly with the answer. Do NOT say 'Hello', 'Here are the solutions' or 'I have analyzed the image'.\n\n"
)

def _call_api(url, key, model, messages, json_mode=False, max_tokens=4500):
    payload = {"model": model, "messages": messages, "temperature": 0.1}
    if "gpt-oss" in model:
        payload["reasoning_effort"] = "medium"
        payload["max_completion_tokens"] = max_tokens + 2500
    else:
        payload["max_tokens"] = max_tokens
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    return HTTP_SESSION.post(url, json=payload, headers=headers, timeout=60)


def _extract(response):
    msg = response.json()["choices"][0]["message"]
    return (msg.get("content") or "").strip()


GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"


def ai_raw(prompt, history=None, image_b64=None, system_prompt=SYSTEM, json_mode=False):
    messages = [{"role": "system", "content": system_prompt}]
    if history:
        messages.extend(history)

    attempts = []
    if image_b64:
        content = [
            {"type": "text", "text": IMAGE_INSTRUCTION + prompt},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
        ]
        messages.append({"role": "user", "content": content})
        if OPENROUTER_API_KEY:
            attempts.append((OPENROUTER_URL, OPENROUTER_API_KEY, VISION_MODEL))
        attempts.append((GROQ_URL, GROQ_API_KEY, VISION_FALLBACK))
    else:
        messages.append({"role": "user", "content": prompt})
        attempts.append((GROQ_URL, GROQ_API_KEY, MODEL))
        if FALLBACK_MODEL and FALLBACK_MODEL != MODEL:
            attempts.append((GROQ_URL, GROQ_API_KEY, FALLBACK_MODEL))

    last_error = "unknown"
    for url, key, model in attempts:
        try:
            r = _call_api(url, key, model, messages, json_mode=json_mode)
            if r.status_code == 429:
                time.sleep(min(float(r.headers.get("retry-after", 2) or 2), 4))
                r = _call_api(url, key, model, messages, json_mode=json_mode)
            if r.status_code == 200:
                text = _extract(r)
                if text:
                    return text, None
                last_error = "empty response"
                continue
            last_error = f"{r.status_code}"
            log.warning("API %s returned %s: %s", model, r.status_code, r.text[:200])
        except Exception as e:
            last_error = "network"
            log.warning("API %s failed: %s", model, e)
    return None, last_error


def error_message(err, image=False):
    if err == "429":
        return "😅 Mera dimaag abhi thoda overload ho gaya hai. Ek minute baad dobara bhejo, main yahin hoon."
    if err == "network":
        return "⚠️ Net thoda dhoka de gaya. Ek baar phir se bhej do."
    if image:
        return f"⚠️ Photo mujhe theek se samajh nahi aayi ({err}). Thodi clear aur seedhi photo bhejo, ya thodi der baad try karo."
    return f"⚠️ Kuch gadbad ho gayi ({err}). Thodi der baad phir try karo."


def groq_ai(prompt, history=None, image_b64=None, system_prompt=SYSTEM):
    text, err = ai_raw(prompt, history, image_b64, system_prompt)
    if text is None:
        return error_message(err, bool(image_b64))
    return clean_markdown(text)


def send_answer(chat_id, message_id, prompt, uid=None, image_b64=None, system_prompt=SYSTEM, store_prompt=None):
    if throttled(uid):
        return None
    with sessions_lock:
        history = list(sessions.get(uid, [])) if uid else []
    stop = threading.Event()
    threading.Thread(target=typing_loop, args=(chat_id, "upload_photo" if image_b64 else "typing", stop), daemon=True).start()
    try:
        answer = groq_ai(prompt, history, image_b64, system_prompt)
    finally:
        stop.set()

    if answer.startswith("⚠️"):
        safe_send(chat_id, answer, reply_to=message_id)
        return answer

    safe_send(chat_id, answer, reply_to=message_id)

    if uid:
        saved_prompt = (store_prompt or prompt)[:1500]
        history.extend([{"role": "user", "content": saved_prompt}, {"role": "assistant", "content": strip_html(answer)[:2500]}])
        with sessions_lock:
            sessions[uid] = history[-6:]
            if len(sessions) > 250:
                sessions.pop(next(iter(sessions)))
    return answer


last_request = {}
RATE_LIMIT_SECONDS = 2.5


def throttled(uid):
    if not uid:
        return False
    now = time.time()
    if now - last_request.get(uid, 0) < RATE_LIMIT_SECONDS:
        return True
    last_request[uid] = now
    if len(last_request) > 2000:
        for key in sorted(last_request, key=last_request.get)[:1000]:
            last_request.pop(key, None)
    return False


def typing_loop(chat_id, action, stop):
    while not stop.is_set():
        try:
            bot.send_chat_action(chat_id, action)
        except Exception:
            pass
        stop.wait(4)


def arg_text(m):
    text = (m.text or m.caption or "").partition(" ")[2].strip()
    if not text and m.reply_to_message:
        text = (m.reply_to_message.text or m.reply_to_message.caption or "").strip()
    return text


# ═══════════════════════════════════════════════════════════════
# TRANSLATOR
# ═══════════════════════════════════════════════════════════════
LANG_ALIASES = {
    "hi": "Hindi", "hin": "Hindi", "hindi": "Hindi", "en": "English", "eng": "English", "english": "English",
    "hinglish": "Hinglish (Hindi written in Roman letters)", "ur": "Urdu", "urdu": "Urdu",
    "bn": "Bengali", "bengali": "Bengali", "bangla": "Bengali", "ta": "Tamil", "tamil": "Tamil",
    "te": "Telugu", "telugu": "Telugu", "mr": "Marathi", "marathi": "Marathi", "gu": "Gujarati",
    "gujarati": "Gujarati", "pa": "Punjabi", "punjabi": "Punjabi", "kn": "Kannada", "kannada": "Kannada",
    "ml": "Malayalam", "malayalam": "Malayalam", "sa": "Sanskrit", "sanskrit": "Sanskrit",
    "es": "Spanish", "spanish": "Spanish", "fr": "French", "french": "French", "de": "German",
    "german": "German", "ar": "Arabic", "arabic": "Arabic", "ja": "Japanese", "japanese": "Japanese",
    "ko": "Korean", "korean": "Korean", "zh": "Chinese", "chinese": "Chinese", "ru": "Russian",
    "russian": "Russian", "pt": "Portuguese", "portuguese": "Portuguese", "it": "Italian",
    "italian": "Italian", "tr": "Turkish", "turkish": "Turkish", "nepali": "Nepali", "ne": "Nepali",
}

def parse_translation(raw):
    out = {"translation": "", "roman": "", "note": ""}
    key = None
    for line in raw.splitlines():
        m = re.match(r"^\s*(TRANSLATION|ROMAN|NOTE)\s*:\s*(.*)$", line, re.I)
        if m:
            key = m.group(1).lower()
            out[key] = m.group(2).strip()
        elif key:
            out[key] += "\n" + line.rstrip()
    if not out["translation"]:
        out["translation"] = raw.strip()
    for k in out:
        v = out[k].strip()
        out[k] = "" if v.upper() in ("NONE", "N/A", "-") else v
    return out


@bot.message_handler(commands=["translate", "tr"])
@fj_gate
def translate_cmd(m):
    args = (m.text or "").partition(" ")[2].strip()
    if not args:
        return bot.reply_to(
            m,
            "🌐 <b>Translator</b>\n\n<code>/translate Hindi Good morning</code>\n"
            "Ya kisi message pe reply karke: <code>/translate Hindi</code>",
        )
    first, _, rest = args.partition(" ")
    rest = rest.strip()
    lang = LANG_ALIASES.get(first.lower().strip(",:"), first.strip(",:").capitalize())
    if not rest and m.reply_to_message:
        rest = (m.reply_to_message.text or m.reply_to_message.caption or "").strip()
    if not rest:
        return bot.reply_to(m, "Kya translate karna hai? Text bhi likho 🙂\nExample: <code>/translate Hindi Good morning</code>")
    if len(rest) > 3000:
        return bot.reply_to(m, "⚠️ Text bahut lamba hai (max 3000 characters).")

    bot.send_chat_action(m.chat.id, "typing")
    raw, err = ai_raw(f"Target language: {lang}\n\nText to translate:\n{rest}", system_prompt=TRANSLATE_SYSTEM)
    if raw is None:
        return bot.reply_to(m, error_message(err))

    parsed = parse_translation(raw)
    title = html.escape(lang.split(" (")[0])
    msg = f"🌐 <b>TRANSLATION → {title}</b>\n━━━━━━━━━━━━━━━━━━\n\n{html.escape(parsed['translation'])}"
    if parsed["roman"]:
        msg += f"\n\n🔤 <b>Roman:</b>\n{html.escape(parsed['roman'])}"
    if parsed["note"]:
        msg += f"\n\n💡 <i>{html.escape(parsed['note'])}</i>"
    safe_send(m.chat.id, msg, reply_to=m.message_id)


# ═══════════════════════════════════════════════════════════════
# STUDY TOOLS
# ═══════════════════════════════════════════════════════════════
STUDY_PROMPTS = {
    "explain": (
        "Explain this topic simply for a student: {t}\n\n"
        "Format: <b>heading</b>, one-line definition, then 'Samajhne ke liye' with 3-5 short bullets, "
        "one real-life example, the key formula(s) each on its own line in <code></code> (only if relevant), "
        "and one 'Exam tip'. Keep it short and easy."
    ),
    "notes": (
        "Make quick revision notes for: {t}\n\n"
        "Format: <b>title</b>, then sections with <b>bold headings</b> and '•' bullets: Key concepts, "
        "Important formulas (each on its own line in <code></code>), Common mistakes, and 3 quick practice questions at the end (no answers)."
    ),
    "formula": (
        "Give a formula sheet for: {t}\n\n"
        "List every important formula, one per line like: Name: <code>formula</code> (what each symbol means, SI unit). "
        "Group them under <b>bold headings</b>. Only correct, standard formulas. No explanations beyond symbols and units."
    ),
    "define": (
        "Define: {t}\n\n"
        "Format: <b>word</b> - short meaning, then 'Simple words me' (one line), then one example. "
        "If it is a science/maths term add the formula or unit on its own line in <code></code>."
    ),
    "flash": (
        "Make 8 flashcards for: {t}\n\n"
        "Format each as:\n<b>Q:</b> short question\n<b>A:</b> short answer\n"
        "Leave a blank line between cards. Facts must be correct and exam relevant."
    ),
    "compare": (
        "Compare / differentiate: {t}\n\n"
        "Give 5 to 7 points. Each point on its own line like: <b>Point name:</b> A - ... | B - ... "
        "End with one line on how to remember the difference."
    ),
    "steps": (
        "Solve this in full detail, step by step, explaining the reason for each step: {t}\n\n"
        "Use the correct format (MCQ or NUMERICAL) and number the steps. Verify the final answer."
    ),
}

STUDY_USAGE = {
    "explain": "🧠 Usage: <code>/explain Newton's laws</code>",
    "notes": "📝 Usage: <code>/notes Chemical bonding</code>",
    "formula": "📐 Usage: <code>/formula Kinematics</code>",
    "define": "📖 Usage: <code>/define Entropy</code>",
    "flash": "🃏 Usage: <code>/flash Photosynthesis</code>",
    "compare": "⚖️ Usage: <code>/compare mitosis vs meiosis</code>",
    "steps": "🧮 Usage: <code>/steps A 2 kg block ... </code> (ya kisi question pe reply karo)",
}

def make_study_handler(name):
    def handler(m):
        topic = arg_text(m)
        if not topic:
            return bot.reply_to(m, STUDY_USAGE[name])
        save_user(m.from_user)
        bot.send_chat_action(m.chat.id, "typing")
        uid = m.from_user.id if m.from_user else None
        send_answer(m.chat.id, m.message_id, STUDY_PROMPTS[name].format(t=topic[:3000]), uid, store_prompt=f"/{name} {topic[:500]}")
    return handler


for _name in STUDY_PROMPTS:
    _cmds = [_name] + (["solve"] if _name == "steps" else [])
    bot.message_handler(commands=_cmds)(fj_gate(make_study_handler(_name)))


# ═══════════════════════════════════════════════════════════════
# QUIZ
# ═══════════════════════════════════════════════════════════════
QUIZ_SYSTEM = (
    "You create accurate multiple-choice questions for students. Reply with ONLY valid JSON of the form "
    '{"questions":[{"q":"question text","options":["A","B","C","D"],"answer":0,"explanation":"one short line"}]}. '
    "Exactly 4 options per question, 'answer' is the 0-based index of the single correct option. "
    "Write in simple English (Roman letters). No LaTeX: use plain Unicode like x², H₂O, 10⁻⁶. "
    "Question max 250 characters, each option max 90 characters, explanation max 180 characters. Make sure the answer key is correct."
)


def _plain(s):
    return strip_html(latex_to_unicode(str(s))).strip()


def parse_quiz_json(raw):
    raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.S)
    start, end = raw.find("{"), raw.rfind("}")
    if start == -1 or end == -1:
        return []
    try:
        data = json.loads(raw[start:end + 1])
    except Exception:
        return []
    items = data.get("questions", []) if isinstance(data, dict) else []
    valid = []
    for it in items:
        try:
            opts = [_plain(o)[:100] for o in it["options"]][:4]
            ans = int(it["answer"])
            q = _plain(it["q"])[:300]
            if len(opts) < 2 or not (0 <= ans < len(opts)) or not q or len(set(opts)) != len(opts):
                continue
            valid.append((q, opts, ans, _plain(it.get("explanation", ""))[:195]))
        except Exception:
            continue
    return valid


@bot.message_handler(commands=["quiz"])
@fj_gate
def quiz_cmd(m):
    args = arg_text(m)
    if not args:
        return bot.reply_to(m, "🎯 Usage: <code>/quiz topic 5</code>\nExample: <code>/quiz Thermodynamics 5</code> (1 se 10 questions)")
    count = 5
    mt = re.search(r"\s+(\d{1,2})$", args)
    if mt:
        count = max(1, min(10, int(mt.group(1))))
        args = args[:mt.start()].strip()
    save_user(m.from_user)
    bot.send_chat_action(m.chat.id, "typing")
    raw, err = ai_raw(f"Create {count} MCQs on: {args[:300]}", system_prompt=QUIZ_SYSTEM, json_mode=True)
    quiz = parse_quiz_json(raw) if raw else []
    if not quiz:
        return bot.reply_to(m, error_message(err) if raw is None else "⚠️ Quiz theek se ban nahi paya, ek baar phir try karo.")
    bot.reply_to(m, f"🎯 <b>Quiz time: {html.escape(args[:80])}</b>\n{len(quiz)} questions hain, poll me answer do 👇 All the best!")
    for q, opts, ans, exp in quiz:
        try:
            bot.send_poll(
                m.chat.id, q, opts, type="quiz", correct_option_id=ans,
                explanation=exp or None, is_anonymous=False,
            )
            time.sleep(0.4)
        except Exception as e:
            log.warning("send_poll failed: %s", e)


# ═══════════════════════════════════════════════════════════════
# WEATHER
# ═══════════════════════════════════════════════════════════════
@bot.message_handler(commands=["weather"])
@fj_gate
def weather_cmd(m):
    city = m.text.partition(" ")[2].strip()
    if not city:
        return bot.reply_to(m, "🌦️ Usage: <code>/weather city</code>", parse_mode="HTML")
    if not WEATHER_API_KEY:
        return bot.reply_to(m, "⚠️ Weather API key is not configured.")
    try:
        response = HTTP_SESSION.get(
            "https://api.weatherapi.com/v1/current.json",
            params={"key": WEATHER_API_KEY, "q": city, "aqi": "yes"}, timeout=15,
        )
        data = response.json()
        if response.status_code != 200:
            msg = html.escape(str(data.get("error", {}).get("message", "Error")))
            return bot.reply_to(m, f"⚠️ <b>Weather Error</b>\n{msg}", parse_mode="HTML")
        loc, cur = data["location"], data["current"]
        res = (
            f"🌦️ <b>WEATHER REPORT</b>\n━━━━━━━━━━━━━━━━━━\n\n"
            f"📍 Location: {html.escape(str(loc['name']))}, {html.escape(str(loc['country']))}\n"
            f"🕒 Local Time: {loc['localtime']}\n\n"
            f"🌡️ Temperature: {cur['temp_c']}°C\n🤗 Feels Like: {cur['feelslike_c']}°C\n"
            f"☁️ Condition: {html.escape(str(cur['condition']['text']))}\n"
            f"💧 Humidity: {cur['humidity']}%\n💨 Wind Speed: {cur['wind_kph']} km/h\n"
            f"🌞 UV Index: {cur['uv']}\n👁️ Visibility: {cur['vis_km']} km\n\n"
            f"━━━━━━━━━━━━━━━━━━\n⚡ Powered by RANKVERSE AI"
        )
        bot.reply_to(m, res, parse_mode="HTML")
    except Exception:
        bot.reply_to(m, "⚠️ Weather service temporarily unavailable.")


# ═══════════════════════════════════════════════════════════════
# WEB SEARCH
# ═══════════════════════════════════════════════════════════════
def pure_python_search(query):
    try:
        response = HTTP_SESSION.get(
            "https://html.duckduckgo.com/html/", params={"q": query},
            headers={"User-Agent": "Mozilla/5.0"}, timeout=15,
        )
        soup = BeautifulSoup(response.text, "html.parser")
        results = []
        for item in soup.find_all("div", class_="result__body")[:5]:
            title = item.find("a", class_="result__a")
            snippet = item.find("a", class_="result__snippet")
            if title:
                results.append({"title": title.get_text(strip=True), "body": snippet.get_text(strip=True) if snippet else ""})
        return results
    except Exception:
        return []


@bot.message_handler(commands=["search"])
@fj_gate
def search_cmd(m):
    query = arg_text(m)
    if not query:
        return bot.reply_to(m, "❌ Usage: <code>/search topic</code>")
    bot.send_chat_action(m.chat.id, "typing")
    results = pure_python_search(query)
    if results:
        context = "\n".join(f"- {x['title']}: {x['body']}" for x in results)
        prompt = (
            f"User query: {query}\n\nWeb search results:\n{context}\n\n"
            "Answer helpfully and briefly (Hinglish or English as the user wrote) using these results. "
            "Do not invent facts that are not in the results."
        )
    else:
        prompt = f"Web search is unavailable right now. Answer from your own knowledge and mention it may be outdated: {query}"
    send_answer(m.chat.id, m.message_id, prompt, m.from_user.id, store_prompt=f"/search {query}")


# ═══════════════════════════════════════════════════════════════
# REMINDERS
# ═══════════════════════════════════════════════════════════════
def send_reminder(chat_id, task, user_tag):
    try:
        bot.send_message(chat_id, f"⏰ <b>REMINDER FOR {html.escape(user_tag)}</b>\n\n{html.escape(task)}", parse_mode="HTML")
    except Exception as e:
        log.warning("reminder send failed: %s", e)


def reminder_worker():
    while True:
        try:
            now = int(time.time())
            with db_lock:
                rows = db_conn.execute("SELECT id, chat_id, user_tag, task FROM reminders WHERE sent=0 AND due_at<=?", (now,)).fetchall()
            for rid, chat_id, tag, task in rows:
                send_reminder(chat_id, task, tag)
                with db_lock:
                    db_conn.execute("UPDATE reminders SET sent=1 WHERE id=?", (rid,))
                    db_conn.commit()
        except Exception as e:
            log.warning("reminder worker error: %s", e)
        time.sleep(15)


@bot.message_handler(commands=["remind"])
@fj_gate
def remind_cmd(m):
    args = m.text.partition(" ")[2].strip()
    match = re.match(r"(\d+)\s*(d|day|days|h|hr|hrs|hour|hours|m|min|mins|minute|minutes)\s+(.+)", args, re.I | re.S)
    if not match:
        return bot.reply_to(m, "❌ Usage:\n<code>/remind 10m Study</code>\n<code>/remind 2h Revision</code>\n<code>/remind 1d Test</code>")
    amount, unit, task = int(match.group(1)), match.group(2).lower(), match.group(3).strip()
    minutes = amount * 1440 if unit.startswith("d") else amount * 60 if unit.startswith("h") else amount
    if minutes <= 0 or minutes > 10080:
        return bot.reply_to(m, "⚠️ Reminder must be between 1 minute and 7 days.")
    user_tag = "@" + m.from_user.username if m.from_user.username else m.from_user.first_name
    with db_lock:
        db_conn.execute(
            "INSERT INTO reminders (chat_id, user_id, user_tag, task, due_at) VALUES (?, ?, ?, ?, ?)",
            (m.chat.id, m.from_user.id, user_tag, task[:500], int(time.time()) + minutes * 60),
        )
        db_conn.commit()
    bot.reply_to(m, f"✅ Pakka! {minutes} minute baad yaad dila dunga.")
@bot.message_handler(commands=["reminders"])
@fj_gate
def reminders_cmd(m):
    with db_lock:
        rows = db_conn.execute(
            "SELECT task, due_at FROM reminders WHERE sent=0 AND user_id=? ORDER BY due_at LIMIT 15", (m.from_user.id,)
        ).fetchall()
    if not rows:
        return bot.reply_to(m, "📭 Abhi koi reminder pending nahi hai.")
    now = int(time.time())
    lines = [f"• {html.escape(t[:60])} - {max(1, (d - now) // 60)} min baad" for t, d in rows]
    bot.reply_to(m, "⏰ <b>Pending Reminders</b>\n\n" + "\n".join(lines))


# ═══════════════════════════════════════════════════════════════
# PDF
# ═══════════════════════════════════════════════════════════════
@bot.message_handler(content_types=["document"])
@fj_gate
def pdf_handler(m):
    save_user(m.from_user)
    if m.chat.type in ("group", "supergroup"):
        cap = (m.caption or "").lower()
        replied = m.reply_to_message and m.reply_to_message.from_user and m.reply_to_message.from_user.id == get_me().id
        if not (f"@{get_me().username.lower()}" in cap or "rankverse" in cap or replied):
            return
    if m.document.mime_type != "application/pdf":
        return bot.reply_to(m, "Abhi main sirf PDF files padh sakta hoon 📄")
    if (m.document.file_size or 0) > 15 * 1024 * 1024:
        return bot.reply_to(m, "⚠️ PDF bahut bada hai (max 15 MB).")
    bot.send_chat_action(m.chat.id, "typing")
    temp_path = f"temp_{m.document.file_unique_id}.pdf"
    try:
        file_info = bot.get_file(m.document.file_id)
        downloaded = bot.download_file(file_info.file_path)
        with open(temp_path, "wb") as f:
            f.write(downloaded)
        reader = PdfReader(temp_path)
        text = "\n".join(page.extract_text() or "" for page in reader.pages)[:15000]
        if len(text.strip()) < 50:
            return bot.reply_to(m, "⚠️ Is PDF me mujhe text nahi mila, shayad scanned hai. Uske pages ki photo bhej do, main photo se padh lunga.")
        bot.reply_to(m, "⏳ PDF padh raha hoon, bas thoda sa time do...")
        ask = (m.caption or "").strip() or "Summarize this PDF clearly."
        send_answer(
            m.chat.id, m.message_id, f"{ask}\n\nPDF text:\n{text}", m.from_user.id,
            system_prompt=SUMMARY_SYSTEM, store_prompt=f"[PDF: {m.document.file_name}] {ask}",
        )
    except Exception as e:
        log.warning("pdf failed: %s", e)
        bot.reply_to(m, "⚠️ PDF khul nahi payi. Dobara bhej ke dekho?")
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


# ═══════════════════════════════════════════════════════════════
# ALL / TAGALL
# ═══════════════════════════════════════════════════════════════
@bot.message_handler(commands=["all", "tagall"])
@fj_gate
def all_cmd(m):
    text = m.text.partition(" ")[2].strip()
    if not text:
        return bot.reply_to(m, "❌ Usage: <code>/all message</code>")
    if m.chat.type == "private":
        return bot.reply_to(m, "❌ Ye command sirf group me chalti hai.")

    try:
        bot_info = bot.get_chat_member(m.chat.id, get_me().id)
        is_admin = bot_info.status in ("administrator", "creator")
    except Exception:
        is_admin = False

    if not is_admin:
        return bot.reply_to(
            m,
            "⚠️ <b>Bot admin nahi hai</b>\n\n"
            "Members ko tag karne ke liye pehle mujhe group me <b>admin</b> banao. "
            "Admin banane ke baad ye command kaam karegi.",
        )

    bot.send_chat_action(m.chat.id, "typing")
    try:
        members = bot.get_chat_members(m.chat.id)
    except Exception as e:
        log.warning("get_chat_members failed: %s", e)
        return bot.reply_to(
            m,
            "❌ Members list nahi mili.\n\n"
            "Possible reasons:\n"
            "• Bot admin nahi hai\n"
            "• Group me member visibility off hai\n"
            "• Group bahut bada hai (200+ members)",
        )

    mentions = []
    for member in members:
        u = getattr(member, "user", None)
        if not u or u.is_bot or u.id == get_me().id:
            continue
        if u.username:
            mentions.append(f"@{u.username}")
        else:
            name = html.escape(u.first_name or "User")
            mentions.append(f'<a href="tg://user?id={u.id}">{name}</a>')

    if not mentions:
        return bot.reply_to(m, "😕 Koi member nahi mila mention karne ke liye.")

    header = f"📢 <b>ATTENTION EVERYONE!</b>\n\n{html.escape(text)}\n\n"
    chunk_size = 20
    sent_any = False
    for i in range(0, len(mentions), chunk_size):
        batch = mentions[i:i + chunk_size]
        body = (header if i == 0 else "") + " ".join(batch)
        try:
            bot.send_message(m.chat.id, body, parse_mode="HTML", disable_web_page_preview=True)
            sent_any = True
            time.sleep(1)
        except Exception as e:
            log.warning("tagall chunk failed: %s", e)
            break

    if sent_any:
        try:
            bot.delete_message(m.chat.id, m.message_id)
        except Exception:
            pass


# ═══════════════════════════════════════════════════════════════
# COMMANDS & WELCOME
# ═══════════════════════════════════════════════════════════════
@bot.message_handler(commands=["chatid"])
def chatid_cmd(m):
    bot.reply_to(
        m,
        f"🆔 <b>Chat ID:</b> <code>{m.chat.id}</code>\n"
        f"<b>Type:</b> {m.chat.type}\n"
        f"<b>Title:</b> {html.escape(m.chat.title or 'N/A')}",
    )


@bot.message_handler(commands=["start"])
def start(m):
    waiting.pop(m.from_user.id, None)
    save_user(m.from_user)
    if must_join_first(m, force_refresh=True):
        return
    if m.chat.type == "private":
        text, kb = get_welcome_data(m.from_user)
        try:
            bot.send_message(m.chat.id, text, reply_markup=kb, parse_mode="HTML")
        except Exception as e:
            log.error("start welcome failed: %s", repr(e))
            try:
                bot.send_message(m.chat.id, text, parse_mode="HTML")
            except Exception as e2:
                log.error("start welcome fallback failed: %s", repr(e2))
                bot.send_message(m.chat.id, "✨ WELCOME TO RANKVERSE AI\n\nAb aap bot use kar sakte ho!")
    else:
        save_chat(m.chat)
        bot.reply_to(m, "👋 Hey! Main RANKVERSE AI hoon. Kuch bhi puchna ho to mujhe @mention karo ya mere message pe reply karo. Commands ke liye /help.")


@bot.message_handler(commands=["reset"])
@fj_gate
def reset(m):
    waiting.pop(m.from_user.id, None)
    with sessions_lock:
        sessions.pop(m.from_user.id, None)
    bot.reply_to(m, "✅ Done, nayi shuruaat! Pichli baatein bhool gaya. Ab puchho kya puchna hai.")


@bot.message_handler(commands=["help"])
@fj_gate
def help_command(m):
    kb = types.InlineKeyboardMarkup().add(types.InlineKeyboardButton("🔙 Back", callback_data="back_to_menu"))
    bot.send_message(m.chat.id, HELP_TEXT, reply_markup=kb, parse_mode="HTML")


@bot.message_handler(commands=["stats"])
def stats_cmd(m):
    if not is_owner(m.from_user):
        return
    with db_lock:
        users = db_conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        chats = db_conn.execute("SELECT COUNT(*) FROM chats").fetchone()[0]
        pend = db_conn.execute("SELECT COUNT(*) FROM reminders WHERE sent=0").fetchone()[0]
    bot.reply_to(m, f"📊 <b>Bot Stats</b>\n\n👤 Users: {users}\n👥 Groups: {chats}\n⏰ Pending reminders: {pend}\n🧠 Active chats in memory: {len(sessions)}")


# ═══════════════════════════════════════════════════════════════
# CALLBACKS
# ═══════════════════════════════════════════════════════════════
@bot.callback_query_handler(func=lambda call: True)
def callbacks(call):
    if call.data == "fj_verify":
        user = call.from_user
        missing = get_missing_channels(user.id, force_refresh=True)
        if missing:
            names = ", ".join(ch["label"] for ch in missing)
            try:
                bot.answer_callback_query(
                    call.id,
                    f"❌ Abhi bhi join nahi mila: {names}\n\nLink khol ke Join dabao, 2 sec baad phir Verify karo.",
                    show_alert=True,
                )
            except Exception:
                pass
            try:
                bot.edit_message_reply_markup(
                    chat_id=call.message.chat.id,
                    message_id=call.message.message_id,
                    reply_markup=build_fj_markup(missing),
                )
            except Exception:
                pass
            return

        try:
            bot.answer_callback_query(call.id, "✅ Verified! Welcome dashboard khul raha hai...")
        except Exception:
            pass

        text, kb = get_welcome_data(user)
        sent_ok = False
        try:
            bot.send_message(call.message.chat.id, text, reply_markup=kb, parse_mode="HTML")
            sent_ok = True
        except Exception as e:
            log.error("fj_verify welcome failed: %s", repr(e))
            try:
                bot.send_message(call.message.chat.id, text, parse_mode="HTML")
                sent_ok = True
            except Exception as e2:
                log.error("fj_verify fallback failed: %s", repr(e2))
                try:
                    bot.send_message(call.message.chat.id, "✨ WELCOME TO RANKVERSE AI\n\nAb aap bot use kar sakte ho!")
                    sent_ok = True
                except Exception as e3:
                    log.error("fj_verify plain fallback failed: %s", repr(e3))

        if sent_ok:
            try:
                bot.delete_message(call.message.chat.id, call.message.message_id)
            except Exception as e:
                log.warning("Old FJ delete failed: %s", repr(e))
        return

    try:
        bot.answer_callback_query(call.id)
    except Exception:
        pass

    if call.data == "help_menu":
        kb = types.InlineKeyboardMarkup().add(types.InlineKeyboardButton("🔙 Back", callback_data="back_to_menu"))
        try:
            bot.edit_message_text(HELP_TEXT, call.message.chat.id, call.message.message_id, reply_markup=kb, parse_mode="HTML")
        except Exception:
            pass
    elif call.data == "back_to_menu":
        text, kb = get_welcome_data(call.from_user)
        try:
            bot.edit_message_text(text, call.message.chat.id, call.message.message_id, reply_markup=kb, parse_mode="HTML")
        except Exception:
            pass
    elif call.data == "bc_prompt":
        if not is_owner(call.from_user):
            return
        waiting[call.from_user.id] = "broadcast"
        bot.send_message(
            call.message.chat.id,
            "📢 <b>Broadcast Mode ON</b>\n\nSend your announcement now.\nUse /reset to cancel.",
            parse_mode="HTML",
        )



# ═══════════════════════════════════════════════════════════════
# BROADCAST & MESSAGE HANDLERS
# ═══════════════════════════════════════════════════════════════
def do_broadcast(m):
    if not is_owner(m.from_user):
        return
    text = m.text or m.caption or "📢 Update"
    try:
        with db_lock:
            targets = list({r[0] for r in db_conn.execute("SELECT user_id FROM users")} | {r[0] for r in db_conn.execute("SELECT chat_id FROM chats")})
    except Exception:
        targets = []
    sent = 0
    status = bot.reply_to(m, "⏳ Broadcasting...")
    for target in targets:
        try:
            if m.content_type == "photo":
                bot.send_photo(target, m.photo[-1].file_id, caption=m.caption or "", parse_mode="HTML")
            else:
                bot.send_message(target, text, parse_mode="HTML")
            sent += 1
            time.sleep(0.05)
        except Exception as e:
            info = getattr(e, "result_json", None)
            retry_after = ((info or {}).get("parameters") or {}).get("retry_after") if isinstance(info, dict) else None
            if retry_after:
                time.sleep(min(int(retry_after), 30))
    bot.edit_message_text(f"✅ Broadcast completed!\n\nSent: {sent}\nTotal: {len(targets)}", m.chat.id, status.message_id)


def addressed_to_bot(m, text):
    low = (text or "").lower()
    me = get_me()
    replied = bool(m.reply_to_message and m.reply_to_message.from_user and me and m.reply_to_message.from_user.id == me.id)
    username = getattr(me, "username", "") if me else ""
    return (bool(username) and f"@{username.lower()}" in low) or "rankverse" in low or replied


@bot.message_handler(content_types=["photo"])
@fj_gate
def photo_handler(m):
    save_user(m.from_user)
    if waiting.get(m.from_user.id) == "broadcast" and is_owner(m.from_user):
        waiting.pop(m.from_user.id)
        do_broadcast(m)
        return
    if m.chat.type in ("group", "supergroup"):
        save_chat(m.chat)
        if not addressed_to_bot(m, m.caption):
            return
    bot.send_chat_action(m.chat.id, "typing")
    try:
        file_info = bot.get_file(m.photo[-1].file_id)
        downloaded = bot.download_file(file_info.file_path)
        image_b64 = base64.b64encode(downloaded).decode("utf-8")
    except Exception:
        return bot.reply_to(m, "⚠️ Photo download nahi ho payi. Ek baar phir bhej do.")
    caption = re.sub(rf"@{re.escape(get_me().username)}", "", m.caption or "", flags=re.I).strip()
    send_answer(m.chat.id, m.message_id, caption or "Solve / explain this image.", m.from_user.id, image_b64=image_b64,
                store_prompt=f"[Image doubt] {caption}".strip())


@bot.message_handler(content_types=["text"])
@fj_gate
def text_handler(m):
    if not m.from_user or not m.text:
        return
    if m.text.startswith("/"):
        return
    if waiting.get(m.from_user.id) == "broadcast" and is_owner(m.from_user):
        waiting.pop(m.from_user.id)
        do_broadcast(m)
        return

    prompt = m.text
    if m.chat.type in ("group", "supergroup"):
        save_chat(m.chat)
        if not addressed_to_bot(m, m.text):
            return
        prompt = re.sub(rf"@{re.escape(get_me().username)}", "", m.text, flags=re.I).strip() or "Hello"

    save_user(m.from_user)
    send_answer(m.chat.id, m.message_id, prompt[:6000], m.from_user.id)


# ═══════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════
def main():
    init_db()
    try:
        bot.remove_webhook()
    except Exception:
        pass
    keep_alive()
    threading.Thread(target=reminder_worker, daemon=True).start()
    logging.info("⚡ RANKVERSE AI STARTED SUCCESSFULLY")
    bot.infinity_polling(skip_pending=True, timeout=30, long_polling_timeout=25)


if __name__ == "__main__":
    main()

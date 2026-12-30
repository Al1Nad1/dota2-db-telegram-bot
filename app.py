"""
تمرین دوم درس پایگاه داده‌ها — دانشگاه شهید بهشتی
ربات تلگرام مدیریت تیم‌ها، بازیکنان و عضویت‌های مسابقات الکترونیک (Dota 2)
تهیه‌کننده: علی نادی (۴۰۳۲۲۲۲۰۵)

ساختار این ربات بر پایه نمونه کلاس (milad-ai/test_cs_bot) پیاده‌سازی شده و
سه جدول مرتبط از پروژه سیستم مدیریت مسابقات Dota 2 را به PostgreSQL متصل می‌کند:
  1. team       (تیم‌ها)
  2. player     (بازیکنان)
  3. membership (عضویت بازیکن در تیم — رابطه چندبه‌چند با تاریخ شروع/پایان و نقش)
"""

from datetime import datetime
from functools import wraps
from html import escape
import os

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

import psycopg2
from psycopg2 import Error
import telebot
from telebot import types


# ---------------------------------------------------------------------------
# تنظیمات محیطی (سازگار با اجرای محلی و سرور Railway)
# ---------------------------------------------------------------------------
BOT_TOKEN = os.environ.get("BOT_TOKEN")
DB_URI = os.environ.get("DB_URI") or os.environ.get("DATABASE_URL")
ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "1234")

VALID_REGIONS = ("WEU", "EEU", "NA", "SA", "SEA", "CN", "MENA")
VALID_ROLES = ("Carry", "Mid", "Offlane", "Soft Support", "Hard Support")

bot = telebot.TeleBot(BOT_TOKEN) if BOT_TOKEN else None

# دیکشنری برای ذخیره وضعیت لاگین کاربران
user_sessions = {}


# ---------------------------------------------------------------------------
# احراز هویت (مطابق ساختار کد نمونه کلاس)
# ---------------------------------------------------------------------------
def check_login(chat_id):
    """بررسی آیا کاربر لاگین کرده است"""
    return user_sessions.get(chat_id, False)


def login_required(func):
    """دکوراتور برای بررسی لاگین"""
    @wraps(func)
    def wrapper(message, *args, **kwargs):
        if not check_login(message.chat.id):
            bot.send_message(message.chat.id, "لطفاً ابتدا وارد سیستم شوید.")
            ask_for_username(message)
            return
        return func(message, *args, **kwargs)
    return wrapper


def is_cancel(message) -> bool:
    """بررسی درخواست انصراف کاربر وسط ورود اطلاعات"""
    text = (message.text or "").strip()
    if text in ("انصراف", "/cancel", "بازگشت به منوی اصلی"):
        bot.send_message(message.chat.id, "عملیات لغو شد.", reply_markup=main_menu())
        return True
    return False


# ---------------------------------------------------------------------------
# اتصال به پایگاه داده و ایجاد جداول پروژه Dota 2
# ---------------------------------------------------------------------------
def get_db_connection():
    try:
        connection = psycopg2.connect(DB_URI)
        return connection
    except Error as e:
        print(f"خطا در اتصال به پایگاه داده: {e}")
        return None


def create_tables():
    """ایجاد سه جدول مرتبط از پروژه مدیریت مسابقات Dota 2"""
    conn = get_db_connection()
    if conn is None:
        return False
    try:
        cur = conn.cursor()

        # جدول ۱: تیم‌ها (team)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS team (
                team_id SERIAL PRIMARY KEY,
                name VARCHAR(100) NOT NULL UNIQUE,
                tag VARCHAR(15) NOT NULL,
                country VARCHAR(80) NOT NULL,
                region VARCHAR(20) NOT NULL
                    CHECK (region IN ('WEU', 'EEU', 'NA', 'SA', 'SEA', 'CN', 'MENA')),
                founded_date DATE NOT NULL DEFAULT CURRENT_DATE
            );
        """)

        # جدول ۲: بازیکنان (player)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS player (
                player_id SERIAL PRIMARY KEY,
                real_name VARCHAR(120) NOT NULL,
                nickname VARCHAR(60) NOT NULL UNIQUE,
                birth_date DATE NOT NULL CHECK (birth_date < CURRENT_DATE),
                nationality VARCHAR(80) NOT NULL,
                primary_role VARCHAR(20) NOT NULL
                    CHECK (primary_role IN ('Carry', 'Mid', 'Offlane', 'Soft Support', 'Hard Support'))
            );
        """)

        # جدول ۳: عضویت بازیکن در تیم (membership — رابطه چندبه‌چند با تاریخ و نقش)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS membership (
                membership_id SERIAL PRIMARY KEY,
                player_id INTEGER NOT NULL REFERENCES player(player_id) ON DELETE CASCADE,
                team_id INTEGER NOT NULL REFERENCES team(team_id) ON DELETE CASCADE,
                start_date DATE NOT NULL DEFAULT CURRENT_DATE,
                end_date DATE,
                role VARCHAR(20) NOT NULL
                    CHECK (role IN ('Carry', 'Mid', 'Offlane', 'Soft Support', 'Hard Support')),
                UNIQUE (player_id, team_id, start_date),
                CHECK (end_date IS NULL OR end_date >= start_date)
            );
        """)

        conn.commit()
        print("جداول پایگاه داده Dota 2 (team, player, membership) با موفقیت ایجاد یا بررسی شدند.")
        cur.close()
        return True
    except Error as e:
        print(f"خطا در ایجاد جداول: {e}")
        return False
    finally:
        if conn:
            conn.close()


def seed_sample_data():
    """درج داده‌های نمونه اولیه Dota 2 در صورت خالی بودن جداول (قابل فراخوانی با دستور /seed)"""
    conn = get_db_connection()
    if conn is None:
        return "خطا در اتصال به پایگاه داده."
    try:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO team (name, tag, country, region, founded_date) VALUES
                ('Team Liquid', 'TL', 'Netherlands', 'WEU', '2000-05-01'),
                ('Team Spirit', 'SPIRIT', 'Serbia', 'EEU', '2015-12-06'),
                ('Team Falcons', 'FLCN', 'Saudi Arabia', 'MENA', '2017-01-01')
            ON CONFLICT (name) DO NOTHING;
        """)
        cur.execute("""
            INSERT INTO player (real_name, nickname, birth_date, nationality, primary_role) VALUES
                ('Michael Vu', 'miCKe', '1999-07-26', 'Sweden', 'Carry'),
                ('Michal Jankowski', 'Nisha', '2000-09-28', 'Poland', 'Mid'),
                ('Aydin Sarkohi', 'iNSaNiA', '1994-06-18', 'Sweden', 'Hard Support'),
                ('Illya Mulyarchuk', 'Yatoro', '2003-03-12', 'Ukraine', 'Carry'),
                ('Magomed Khalilov', 'Collapse', '2002-02-25', 'Russia', 'Offlane')
            ON CONFLICT (nickname) DO NOTHING;
        """)
        cur.execute("""
            INSERT INTO membership (player_id, team_id, start_date, end_date, role)
            SELECT p.player_id, t.team_id, v.start_date::DATE, v.end_date::DATE, v.role
            FROM (VALUES
                ('miCKe',    'Team Liquid', '2019-10-02', NULL, 'Carry'),
                ('Nisha',    'Team Liquid', '2022-12-08', NULL, 'Mid'),
                ('iNSaNiA',  'Team Liquid', '2019-10-02', NULL, 'Hard Support'),
                ('Yatoro',   'Team Spirit', '2020-12-19', NULL, 'Carry'),
                ('Collapse', 'Team Spirit', '2020-12-19', NULL, 'Offlane')
            ) AS v(nickname, team_name, start_date, end_date, role)
            JOIN player p ON p.nickname = v.nickname
            JOIN team t ON t.name = v.team_name
            ON CONFLICT (player_id, team_id, start_date) DO NOTHING;
        """)
        conn.commit()
        cur.close()
        return "داده‌های نمونه Dota 2 با موفقیت در پایگاه داده درج شدند (تیم‌ها، بازیکنان و عضویت‌ها)."
    except Error as e:
        return f"خطا در درج داده‌های نمونه: {e}"
    finally:
        if conn:
            conn.close()


# ---------------------------------------------------------------------------
# منوها (ReplyKeyboards)
# ---------------------------------------------------------------------------
def login_menu():
    """منوی لاگین"""
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=1)
    markup.add(types.KeyboardButton("ورود به سیستم"))
    return markup


def main_menu():
    """منوی اصلی ربات مدیریت مسابقات Dota 2"""
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    markup.add(
        types.KeyboardButton("🏆 نمایش تیم‌ها"),
        types.KeyboardButton("🎮 نمایش بازیکنان"),
        types.KeyboardButton("➕ افزودن تیم"),
        types.KeyboardButton("➕ افزودن بازیکن"),
        types.KeyboardButton("🤝 ثبت عضویت در تیم"),
        types.KeyboardButton("🔚 پایان عضویت بازیکن"),
        types.KeyboardButton("🔍 جستجو و گزارش"),
        types.KeyboardButton("📊 ترکیب‌های فعال"),
        types.KeyboardButton("🚪 خروج از سیستم"),
    )
    return markup


def search_menu():
    """منوی جستجو و کوئری‌های ترکیبی"""
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    markup.add(
        types.KeyboardButton("🔎 جستجوی بازیکن"),
        types.KeyboardButton("🌍 فیلتر تیم با منطقه"),
        types.KeyboardButton("📋 ترکیب یک تیم"),
        types.KeyboardButton("📜 تاریخچه عضویت‌ها"),
        types.KeyboardButton("🔙 بازگشت به منوی اصلی"),
    )
    return markup


def cancel_menu():
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=1)
    markup.add(types.KeyboardButton("انصراف"))
    return markup


def region_menu():
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=4)
    markup.add(*(types.KeyboardButton(r) for r in VALID_REGIONS))
    markup.add(types.KeyboardButton("انصراف"))
    return markup


def role_menu():
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    markup.add(*(types.KeyboardButton(r) for r in VALID_ROLES))
    markup.add(types.KeyboardButton("انصراف"))
    return markup


def register_handlers():
    """ثبت تمامی هندلرهای ربات روی شیء bot"""

    # -----------------------------------------------------------------------
    # ورود / خروج و منوی اصلی
    # -----------------------------------------------------------------------
    @bot.message_handler(commands=["start", "login"])
    def start_command(message):
        chat_id = message.chat.id
        if check_login(chat_id):
            send_welcome(message)
            return

        welcome_text = (
            "به سیستم مدیریت مسابقات الکترونیک <b>Dota 2</b> خوش آمدید!\n"
            "لطفاً برای دسترسی به پایگاه داده ابتدا وارد سیستم شوید.\n"
            "برای ورود دکمه زیر را فشار دهید:"
        )
        bot.send_message(chat_id, welcome_text, parse_mode="HTML", reply_markup=login_menu())

    @bot.message_handler(func=lambda message: message.text == "ورود به سیستم")
    def ask_for_username_handler(message):
        ask_for_username(message)

    @bot.message_handler(func=lambda message: message.text == "🚪 خروج از سیستم")
    @login_required
    def logout_command(message):
        chat_id = message.chat.id
        user_sessions.pop(chat_id, None)
        if "temp_data" in user_sessions:
            user_sessions["temp_data"].pop(chat_id, None)
        bot.send_message(chat_id, "با موفقیت از سیستم خارج شدید.", reply_markup=login_menu())

    @bot.message_handler(commands=["menu", "help"])
    @login_required
    def menu_command(message):
        send_welcome(message)

    @bot.message_handler(commands=["seed"])
    @login_required
    def seed_command(message):
        msg = seed_sample_data()
        bot.send_message(message.chat.id, msg, reply_markup=main_menu())

    @bot.message_handler(func=lambda message: message.text == "🔙 بازگشت به منوی اصلی")
    @login_required
    def back_to_main_menu(message):
        send_welcome(message)

    # -----------------------------------------------------------------------
    # ۱. نمایش تیم‌ها (SELECT + LEFT JOIN COUNT)
    # -----------------------------------------------------------------------
    @bot.message_handler(func=lambda message: message.text == "🏆 نمایش تیم‌ها")
    @login_required
    def show_teams(message):
        conn = get_db_connection()
        if conn is None:
            bot.send_message(message.chat.id, "خطا در اتصال به پایگاه داده.")
            return
        try:
            cur = conn.cursor()
            cur.execute("""
                SELECT t.team_id, t.name, t.tag, t.country, t.region, t.founded_date,
                       COUNT(m.membership_id) FILTER (WHERE m.end_date IS NULL) AS active_players
                FROM team t
                LEFT JOIN membership m ON m.team_id = t.team_id
                GROUP BY t.team_id
                ORDER BY t.team_id;
            """)
            teams = cur.fetchall()
            cur.close()

            if not teams:
                bot.send_message(
                    message.chat.id,
                    "هیچ تیمی ثبت نشده است. می‌توانید از «➕ افزودن تیم» یا دستور /seed استفاده کنید.",
                    reply_markup=main_menu(),
                )
                return

            lines = ["🏆 <b>لیست تیم‌های ثبت‌شده:</b>\n"]
            for t in teams:
                lines.append(
                    f"<b>{escape(t[1])}</b> [<code>{escape(t[2])}</code>]\n"
                    f"کد تیم: <code>{t[0]}</code> | منطقه: {escape(t[4])} | کشور: {escape(t[3])}\n"
                    f"تأسیس: {t[5]} | بازیکنان فعال: <b>{t[6]}</b>\n"
                    + "—" * 18
                )
            bot.send_message(message.chat.id, "\n".join(lines), parse_mode="HTML", reply_markup=main_menu())
        except Error as e:
            bot.send_message(message.chat.id, f"خطا در دریافت لیست تیم‌ها: {e}")
        finally:
            conn.close()

    # -----------------------------------------------------------------------
    # ۲. نمایش بازیکنان (SELECT + محاسبه سن + تیم فعلی با LEFT JOIN)
    # -----------------------------------------------------------------------
    @bot.message_handler(func=lambda message: message.text == "🎮 نمایش بازیکنان")
    @login_required
    def show_players(message):
        conn = get_db_connection()
        if conn is None:
            bot.send_message(message.chat.id, "خطا در اتصال به پایگاه داده.")
            return
        try:
            cur = conn.cursor()
            cur.execute("""
                SELECT p.player_id, p.nickname, p.real_name, p.nationality, p.primary_role,
                       EXTRACT(YEAR FROM AGE(CURRENT_DATE, p.birth_date))::INTEGER AS age,
                       COALESCE(t.name, 'بدون تیم (آزاد)') AS current_team
                FROM player p
                LEFT JOIN membership m ON m.player_id = p.player_id AND m.end_date IS NULL
                LEFT JOIN team t ON t.team_id = m.team_id
                ORDER BY p.player_id;
            """)
            players = cur.fetchall()
            cur.close()

            if not players:
                bot.send_message(
                    message.chat.id,
                    "هیچ بازیکنی ثبت نشده است. از «➕ افزودن بازیکن» یا /seed استفاده کنید.",
                    reply_markup=main_menu(),
                )
                return

            lines = ["🎮 <b>لیست بازیکنان ثبت‌شده:</b>\n"]
            for p in players:
                lines.append(
                    f"<b>{escape(p[1])}</b> ({escape(p[2])})\n"
                    f"کد بازیکن: <code>{p[0]}</code> | نقش: {escape(p[4])} | سن: {p[5]} سال\n"
                    f"ملیت: {escape(p[3])} | تیم فعلی: <b>{escape(p[6])}</b>\n"
                    + "—" * 18
                )
            bot.send_message(message.chat.id, "\n".join(lines), parse_mode="HTML", reply_markup=main_menu())
        except Error as e:
            bot.send_message(message.chat.id, f"خطا در دریافت لیست بازیکنان: {e}")
        finally:
            conn.close()

    # -----------------------------------------------------------------------
    # ۳. افزودن تیم جدید (INSERT INTO team)
    # -----------------------------------------------------------------------
    @bot.message_handler(func=lambda message: message.text == "➕ افزودن تیم")
    @login_required
    def add_team_command(message):
        msg = bot.send_message(
            message.chat.id,
            "لطفاً <b>نام تیم</b> جدید را وارد کنید (مثلاً Team Liquid):",
            parse_mode="HTML",
            reply_markup=cancel_menu(),
        )
        bot.register_next_step_handler(msg, process_team_name)

    def process_team_name(message):
        if is_cancel(message):
            return
        name = (message.text or "").strip()
        if len(name) < 2:
            bot.send_message(message.chat.id, "نام تیم معتبر نیست.", reply_markup=main_menu())
            return
        msg = bot.send_message(message.chat.id, "تگ کوتاه تیم را وارد کنید (مثلاً TL یا SPIRIT):", reply_markup=cancel_menu())
        bot.register_next_step_handler(msg, process_team_tag, name)

    def process_team_tag(message, name):
        if is_cancel(message):
            return
        tag = (message.text or "").strip()
        if not tag or len(tag) > 15:
            bot.send_message(message.chat.id, "تگ تیم باید بین ۱ تا ۱۵ کاراکتر باشد.", reply_markup=main_menu())
            return
        msg = bot.send_message(message.chat.id, "کشور تیم را وارد کنید (مثلاً Netherlands یا Iran):", reply_markup=cancel_menu())
        bot.register_next_step_handler(msg, process_team_country, name, tag)

    def process_team_country(message, name, tag):
        if is_cancel(message):
            return
        country = (message.text or "").strip()
        if len(country) < 2:
            bot.send_message(message.chat.id, "نام کشور معتبر نیست.", reply_markup=main_menu())
            return
        msg = bot.send_message(
            message.chat.id,
            "منطقه رقابتی تیم (Region) را انتخاب کنید:",
            reply_markup=region_menu(),
        )
        bot.register_next_step_handler(msg, process_team_region, name, tag, country)

    def process_team_region(message, name, tag, country):
        if is_cancel(message):
            return
        region = (message.text or "").strip().upper()
        if region not in VALID_REGIONS:
            bot.send_message(
                message.chat.id,
                f"منطقه نامعتبر است. مقادیر مجاز: {', '.join(VALID_REGIONS)}",
                reply_markup=main_menu(),
            )
            return
        msg = bot.send_message(
            message.chat.id,
            "تاریخ تأسیس تیم را با فرمت <code>YYYY-MM-DD</code> وارد کنید (یا عبارت <code>today</code> بزنید):",
            parse_mode="HTML",
            reply_markup=cancel_menu(),
        )
        bot.register_next_step_handler(msg, process_team_founded, name, tag, country, region)

    def process_team_founded(message, name, tag, country, region):
        if is_cancel(message):
            return
        date_text = (message.text or "").strip()
        if date_text.lower() in ("today", "امروز", ""):
            founded_date = datetime.now().strftime("%Y-%m-%d")
        else:
            try:
                datetime.strptime(date_text, "%Y-%m-%d")
                founded_date = date_text
            except ValueError:
                bot.send_message(message.chat.id, "فرمت تاریخ باید YYYY-MM-DD باشد (مثلاً 2020-05-01).", reply_markup=main_menu())
                return

        conn = get_db_connection()
        if conn is None:
            bot.send_message(message.chat.id, "خطا در اتصال به پایگاه داده.", reply_markup=main_menu())
            return
        try:
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO team (name, tag, country, region, founded_date)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING team_id;
            """, (name, tag, country, region, founded_date))
            team_id = cur.fetchone()[0]
            conn.commit()
            cur.close()
            bot.send_message(
                message.chat.id,
                f"✅ تیم <b>{escape(name)}</b> [<code>{escape(tag)}</code>] با موفقیت ثبت شد!\nکد تیم: <code>{team_id}</code>",
                parse_mode="HTML",
                reply_markup=main_menu(),
            )
        except Error as e:
            bot.send_message(message.chat.id, f"خطا در ثبت تیم: {e}", reply_markup=main_menu())
        finally:
            conn.close()

    # -----------------------------------------------------------------------
    # ۴. افزودن بازیکن جدید (INSERT INTO player)
    # -----------------------------------------------------------------------
    @bot.message_handler(func=lambda message: message.text == "➕ افزودن بازیکن")
    @login_required
    def add_player_command(message):
        msg = bot.send_message(
            message.chat.id,
            "لطفاً <b>نام واقعی</b> بازیکن را وارد کنید (مثلاً Illya Mulyarchuk):",
            parse_mode="HTML",
            reply_markup=cancel_menu(),
        )
        bot.register_next_step_handler(msg, process_player_real_name)

    def process_player_real_name(message):
        if is_cancel(message):
            return
        real_name = (message.text or "").strip()
        if len(real_name) < 2:
            bot.send_message(message.chat.id, "نام واقعی معتبر نیست.", reply_markup=main_menu())
            return
        msg = bot.send_message(message.chat.id, "نام مستعار (Nickname) داخل بازی را وارد کنید (مثلاً Yatoro):", reply_markup=cancel_menu())
        bot.register_next_step_handler(msg, process_player_nickname, real_name)

    def process_player_nickname(message, real_name):
        if is_cancel(message):
            return
        nickname = (message.text or "").strip()
        if len(nickname) < 2:
            bot.send_message(message.chat.id, "نام مستعار معتبر نیست.", reply_markup=main_menu())
            return
        msg = bot.send_message(
            message.chat.id,
            "تاریخ تولد بازیکن را با فرمت <code>YYYY-MM-DD</code> وارد کنید (مثلاً 2002-03-15):",
            parse_mode="HTML",
            reply_markup=cancel_menu(),
        )
        bot.register_next_step_handler(msg, process_player_birth, real_name, nickname)

    def process_player_birth(message, real_name, nickname):
        if is_cancel(message):
            return
        birth_str = (message.text or "").strip()
        try:
            bdate = datetime.strptime(birth_str, "%Y-%m-%d").date()
            if bdate >= datetime.now().date():
                raise ValueError()
        except ValueError:
            bot.send_message(message.chat.id, "تاریخ تولد نامعتبر است (باید قبل از امروز و به فرمت YYYY-MM-DD باشد).", reply_markup=main_menu())
            return
        msg = bot.send_message(message.chat.id, "ملیت بازیکن را وارد کنید (مثلاً Iran یا Sweden):", reply_markup=cancel_menu())
        bot.register_next_step_handler(msg, process_player_nationality, real_name, nickname, birth_str)

    def process_player_nationality(message, real_name, nickname, birth_str):
        if is_cancel(message):
            return
        nationality = (message.text or "").strip()
        if len(nationality) < 2:
            bot.send_message(message.chat.id, "ملیت وارد شده معتبر نیست.", reply_markup=main_menu())
            return
        msg = bot.send_message(message.chat.id, "نقش اصلی (Primary Role) بازیکن را انتخاب کنید:", reply_markup=role_menu())
        bot.register_next_step_handler(msg, process_player_role, real_name, nickname, birth_str, nationality)

    def process_player_role(message, real_name, nickname, birth_str, nationality):
        if is_cancel(message):
            return
        role = (message.text or "").strip()
        if role not in VALID_ROLES:
            bot.send_message(message.chat.id, f"نقش نامعتبر است. مقادیر مجاز: {', '.join(VALID_ROLES)}", reply_markup=main_menu())
            return

        conn = get_db_connection()
        if conn is None:
            bot.send_message(message.chat.id, "خطا در اتصال به پایگاه داده.", reply_markup=main_menu())
            return
        try:
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO player (real_name, nickname, birth_date, nationality, primary_role)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING player_id;
            """, (real_name, nickname, birth_str, nationality, role))
            player_id = cur.fetchone()[0]
            conn.commit()
            cur.close()
            bot.send_message(
                message.chat.id,
                f"✅ بازیکن <b>{escape(nickname)}</b> ({escape(real_name)}) با موفقیت ثبت شد!\nکد بازیکن: <code>{player_id}</code>",
                parse_mode="HTML",
                reply_markup=main_menu(),
            )
        except Error as e:
            bot.send_message(message.chat.id, f"خطا در ثبت بازیکن: {e}", reply_markup=main_menu())
        finally:
            conn.close()

    # -----------------------------------------------------------------------
    # ۵. ثبت عضویت بازیکن در تیم (INSERT INTO membership با کنترل قاعده ۸.۱)
    # -----------------------------------------------------------------------
    @bot.message_handler(func=lambda message: message.text == "🤝 ثبت عضویت در تیم")
    @login_required
    def add_membership_command(message):
        msg = bot.send_message(
            message.chat.id,
            "لطفاً <b>کد بازیکن</b> (player_id) را وارد کنید:\n(برای دیدن کدها ابتدا «🎮 نمایش بازیکنان» را بزنید)",
            parse_mode="HTML",
            reply_markup=cancel_menu(),
        )
        bot.register_next_step_handler(msg, process_mem_player_id)

    def process_mem_player_id(message):
        if is_cancel(message):
            return
        pid = (message.text or "").strip()
        if not pid.isdigit():
            bot.send_message(message.chat.id, "کد بازیکن باید عدد باشد.", reply_markup=main_menu())
            return
        msg = bot.send_message(message.chat.id, "لطفاً <b>کد تیم</b> (team_id) را وارد کنید:", parse_mode="HTML", reply_markup=cancel_menu())
        bot.register_next_step_handler(msg, process_mem_team_id, int(pid))

    def process_mem_team_id(message, player_id):
        if is_cancel(message):
            return
        tid = (message.text or "").strip()
        if not tid.isdigit():
            bot.send_message(message.chat.id, "کد تیم باید عدد باشد.", reply_markup=main_menu())
            return
        msg = bot.send_message(message.chat.id, "نقش بازیکن در این تیم را انتخاب کنید:", reply_markup=role_menu())
        bot.register_next_step_handler(msg, process_mem_role, player_id, int(tid))

    def process_mem_role(message, player_id, team_id):
        if is_cancel(message):
            return
        role = (message.text or "").strip()
        if role not in VALID_ROLES:
            bot.send_message(message.chat.id, "نقش انتخاب‌شده معتبر نیست.", reply_markup=main_menu())
            return

        conn = get_db_connection()
        if conn is None:
            bot.send_message(message.chat.id, "خطا در اتصال به پایگاه داده.", reply_markup=main_menu())
            return
        try:
            cur = conn.cursor()

            cur.execute("SELECT nickname FROM player WHERE player_id = %s", (player_id,))
            player_row = cur.fetchone()
            if not player_row:
                bot.send_message(message.chat.id, "بازیکنی با این کد یافت نشد.", reply_markup=main_menu())
                return

            cur.execute("SELECT name FROM team WHERE team_id = %s", (team_id,))
            team_row = cur.fetchone()
            if not team_row:
                bot.send_message(message.chat.id, "تیمی با این کد یافت نشد.", reply_markup=main_menu())
                return

            # کنترل قاعده ۸.۱: هر بازیکن در یک زمان فقط عضو یک تیم است
            cur.execute("""
                SELECT t.name
                FROM membership m
                JOIN team t ON t.team_id = m.team_id
                WHERE m.player_id = %s AND m.end_date IS NULL
                LIMIT 1;
            """, (player_id,))
            active_team = cur.fetchone()
            if active_team:
                bot.send_message(
                    message.chat.id,
                    f"⚠️ بازیکن <b>{escape(player_row[0])}</b> هم‌اکنون عضو فعال تیم <b>{escape(active_team[0])}</b> است.\n"
                    "طبق قاعده سیستم، ابتدا از گزینه «🔚 پایان عضویت بازیکن» عضویت فعلی او را پایان دهید.",
                    parse_mode="HTML",
                    reply_markup=main_menu(),
                )
                return

            cur.execute("""
                INSERT INTO membership (player_id, team_id, start_date, end_date, role)
                VALUES (%s, %s, CURRENT_DATE, NULL, %s)
                RETURNING membership_id, start_date;
            """, (player_id, team_id, role))
            mid, sdate = cur.fetchone()
            conn.commit()
            cur.close()

            bot.send_message(
                message.chat.id,
                f"✅ بازیکن <b>{escape(player_row[0])}</b> با نقش <b>{escape(role)}</b> به تیم <b>{escape(team_row[0])}</b> پیوست!\n"
                f"کد عضویت: <code>{mid}</code> | تاریخ شروع: {sdate}",
                parse_mode="HTML",
                reply_markup=main_menu(),
            )
        except Error as e:
            bot.send_message(message.chat.id, f"خطا در ثبت عضویت: {e}", reply_markup=main_menu())
        finally:
            conn.close()

    # -----------------------------------------------------------------------
    # ۶. پایان عضویت بازیکن (UPDATE membership SET end_date = CURRENT_DATE)
    # -----------------------------------------------------------------------
    @bot.message_handler(func=lambda message: message.text == "🔚 پایان عضویت بازیکن")
    @login_required
    def end_membership_command(message):
        msg = bot.send_message(
            message.chat.id,
            "لطفاً <b>کد بازیکن</b> (player_id) را برای پایان دادن به عضویت فعال او وارد کنید:",
            parse_mode="HTML",
            reply_markup=cancel_menu(),
        )
        bot.register_next_step_handler(msg, process_end_membership)

    def process_end_membership(message):
        if is_cancel(message):
            return
        pid = (message.text or "").strip()
        if not pid.isdigit():
            bot.send_message(message.chat.id, "کد بازیکن باید عدد باشد.", reply_markup=main_menu())
            return

        conn = get_db_connection()
        if conn is None:
            bot.send_message(message.chat.id, "خطا در اتصال به پایگاه داده.", reply_markup=main_menu())
            return
        try:
            cur = conn.cursor()
            cur.execute("""
                SELECT m.membership_id, p.nickname, t.name
                FROM membership m
                JOIN player p ON p.player_id = m.player_id
                JOIN team t ON t.team_id = m.team_id
                WHERE m.player_id = %s AND m.end_date IS NULL
                ORDER BY m.start_date DESC
                LIMIT 1;
            """, (int(pid),))
            active = cur.fetchone()
            if not active:
                bot.send_message(message.chat.id, "هیچ عضویت فعالی برای این بازیکن یافت نشد.", reply_markup=main_menu())
                return

            cur.execute("""
                UPDATE membership
                SET end_date = CURRENT_DATE
                WHERE membership_id = %s
                RETURNING end_date;
            """, (active[0],))
            end_dt = cur.fetchone()[0]
            conn.commit()
            cur.close()

            bot.send_message(
                message.chat.id,
                f"✅ عضویت بازیکن <b>{escape(active[1])}</b> در تیم <b>{escape(active[2])}</b> در تاریخ {end_dt} به پایان رسید.",
                parse_mode="HTML",
                reply_markup=main_menu(),
            )
        except Error as e:
            bot.send_message(message.chat.id, f"خطا در ثبت پایان عضویت: {e}", reply_markup=main_menu())
        finally:
            conn.close()

    # -----------------------------------------------------------------------
    # ۷. منوی جستجو و گزارش‌های ترکیبی (JOIN Queries)
    # -----------------------------------------------------------------------
    @bot.message_handler(func=lambda message: message.text == "🔍 جستجو و گزارش")
    @login_required
    def open_search_menu(message):
        bot.send_message(
            message.chat.id,
            "لطفاً نوع جستجو یا گزارش را انتخاب کنید:",
            reply_markup=search_menu(),
        )

    @bot.message_handler(func=lambda message: message.text == "🔎 جستجوی بازیکن")
    @login_required
    def search_player_command(message):
        msg = bot.send_message(
            message.chat.id,
            "بخشی از <b>نام مستعار</b> یا <b>نام واقعی</b> بازیکن را وارد کنید:",
            parse_mode="HTML",
            reply_markup=cancel_menu(),
        )
        bot.register_next_step_handler(msg, process_search_player)

    def process_search_player(message):
        if is_cancel(message):
            return
        kw = f"%{(message.text or '').strip()}%"
        conn = get_db_connection()
        if conn is None:
            bot.send_message(message.chat.id, "خطا در اتصال به پایگاه داده.", reply_markup=search_menu())
            return
        try:
            cur = conn.cursor()
            cur.execute("""
                SELECT p.player_id, p.nickname, p.real_name, p.primary_role,
                       COALESCE(t.name, 'آزاد') AS team_name
                FROM player p
                LEFT JOIN membership m ON m.player_id = p.player_id AND m.end_date IS NULL
                LEFT JOIN team t ON t.team_id = m.team_id
                WHERE p.nickname ILIKE %s OR p.real_name ILIKE %s
                ORDER BY p.nickname;
            """, (kw, kw))
            rows = cur.fetchall()
            cur.close()

            if not rows:
                bot.send_message(message.chat.id, "بازیکنی با این مشخصات یافت نشد.", reply_markup=search_menu())
                return

            lines = [f"🔎 <b>نتایج جستجو برای «{escape(message.text.strip())}»:</b>\n"]
            for r in rows:
                lines.append(
                    f"<b>{escape(r[1])}</b> ({escape(r[2])})\n"
                    f"کد: <code>{r[0]}</code> | نقش: {escape(r[3])} | تیم فعلی: <b>{escape(r[4])}</b>\n"
                    + "—" * 18
                )
            bot.send_message(message.chat.id, "\n".join(lines), parse_mode="HTML", reply_markup=search_menu())
        except Error as e:
            bot.send_message(message.chat.id, f"خطا در جستجو: {e}", reply_markup=search_menu())
        finally:
            conn.close()

    @bot.message_handler(func=lambda message: message.text == "🌍 فیلتر تیم با منطقه")
    @login_required
    def filter_region_command(message):
        msg = bot.send_message(message.chat.id, "منطقه مورد نظر را انتخاب کنید:", reply_markup=region_menu())
        bot.register_next_step_handler(msg, process_filter_region)

    def process_filter_region(message):
        if is_cancel(message):
            return
        region = (message.text or "").strip().upper()
        if region not in VALID_REGIONS:
            bot.send_message(message.chat.id, "منطقه نامعتبر است.", reply_markup=search_menu())
            return

        conn = get_db_connection()
        if conn is None:
            bot.send_message(message.chat.id, "خطا در اتصال به پایگاه داده.", reply_markup=search_menu())
            return
        try:
            cur = conn.cursor()
            cur.execute("""
                SELECT t.team_id, t.name, t.tag, t.country,
                       COUNT(m.membership_id) FILTER (WHERE m.end_date IS NULL) AS active_count
                FROM team t
                LEFT JOIN membership m ON m.team_id = t.team_id
                WHERE t.region = %s
                GROUP BY t.team_id
                ORDER BY t.name;
            """, (region,))
            rows = cur.fetchall()
            cur.close()

            if not rows:
                bot.send_message(message.chat.id, f"هیچ تیمی در منطقه {region} ثبت نشده است.", reply_markup=search_menu())
                return

            lines = [f"🌍 <b>تیم‌های منطقه {escape(region)}:</b>\n"]
            for r in rows:
                lines.append(
                    f"<b>{escape(r[1])}</b> [<code>{escape(r[2])}</code>] — {escape(r[3])}\n"
                    f"کد تیم: <code>{r[0]}</code> | بازیکنان فعال: <b>{r[4]}</b>\n"
                    + "—" * 18
                )
            bot.send_message(message.chat.id, "\n".join(lines), parse_mode="HTML", reply_markup=search_menu())
        except Error as e:
            bot.send_message(message.chat.id, f"خطا در دریافت داده‌ها: {e}", reply_markup=search_menu())
        finally:
            conn.close()

    @bot.message_handler(func=lambda message: message.text == "📋 ترکیب یک تیم")
    @login_required
    def team_roster_command(message):
        msg = bot.send_message(
            message.chat.id,
            "لطفاً <b>کد تیم</b> (team_id) را برای مشاهده ترکیب فعال آن وارد کنید:",
            parse_mode="HTML",
            reply_markup=cancel_menu(),
        )
        bot.register_next_step_handler(msg, process_team_roster)

    def process_team_roster(message):
        if is_cancel(message):
            return
        tid = (message.text or "").strip()
        if not tid.isdigit():
            bot.send_message(message.chat.id, "کد تیم باید عدد باشد.", reply_markup=search_menu())
            return

        conn = get_db_connection()
        if conn is None:
            bot.send_message(message.chat.id, "خطا در اتصال به پایگاه داده.", reply_markup=search_menu())
            return
        try:
            cur = conn.cursor()
            cur.execute("SELECT name, tag, region FROM team WHERE team_id = %s", (int(tid),))
            team = cur.fetchone()
            if not team:
                bot.send_message(message.chat.id, "تیمی با این کد یافت نشد.", reply_markup=search_menu())
                return

            cur.execute("""
                SELECT p.nickname, p.real_name, m.role, m.start_date
                FROM membership m
                JOIN player p ON p.player_id = m.player_id
                WHERE m.team_id = %s AND m.end_date IS NULL
                ORDER BY m.start_date;
            """, (int(tid),))
            roster = cur.fetchall()
            cur.close()

            if not roster:
                bot.send_message(
                    message.chat.id,
                    f"تیم <b>{escape(team[0])}</b> فعلاً بازیکن فعالی ندارد.",
                    parse_mode="HTML",
                    reply_markup=search_menu(),
                )
                return

            lines = [f"📋 <b>ترکیب فعال {escape(team[0])} [{escape(team[1])}] ({escape(team[2])}):</b>\n"]
            for idx, r in enumerate(roster, 1):
                lines.append(
                    f"{idx}. <b>{escape(r[0])}</b> ({escape(r[1])})\n"
                    f"   نقش: {escape(r[2])} | تاریخ پیوستن: {r[3]}"
                )
            bot.send_message(message.chat.id, "\n".join(lines), parse_mode="HTML", reply_markup=search_menu())
        except Error as e:
            bot.send_message(message.chat.id, f"خطا در دریافت ترکیب: {e}", reply_markup=search_menu())
        finally:
            conn.close()

    @bot.message_handler(func=lambda message: message.text == "📜 تاریخچه عضویت‌ها")
    @login_required
    def membership_history_command(message):
        conn = get_db_connection()
        if conn is None:
            bot.send_message(message.chat.id, "خطا در اتصال به پایگاه داده.", reply_markup=search_menu())
            return
        try:
            cur = conn.cursor()
            cur.execute("""
                SELECT p.nickname, t.name, m.role, m.start_date, m.end_date
                FROM membership m
                JOIN player p ON p.player_id = m.player_id
                JOIN team t ON t.team_id = m.team_id
                ORDER BY m.start_date DESC, m.membership_id DESC
                LIMIT 20;
            """)
            rows = cur.fetchall()
            cur.close()

            if not rows:
                bot.send_message(message.chat.id, "هیچ سابقه عضویتی ثبت نشده است.", reply_markup=search_menu())
                return

            lines = ["📜 <b>تاریخچه عضویت‌ها و نقل‌وانتقالات:</b>\n"]
            for r in rows:
                status = "🟢 فعال" if r[4] is None else f"⚪ پایان: {r[4]}"
                lines.append(
                    f"<b>{escape(r[0])}</b> ← <b>{escape(r[1])}</b> ({escape(r[2])})\n"
                    f"شروع: {r[3]} | {status}\n"
                    + "—" * 18
                )
            bot.send_message(message.chat.id, "\n".join(lines), parse_mode="HTML", reply_markup=search_menu())
        except Error as e:
            bot.send_message(message.chat.id, f"خطا در دریافت تاریخچه: {e}", reply_markup=search_menu())
        finally:
            conn.close()

    # -----------------------------------------------------------------------
    # ۸. آمار و ترکیب‌های فعال کل سیستم (گزارش ۳ جدولی JOIN)
    # -----------------------------------------------------------------------
    @bot.message_handler(func=lambda message: message.text == "📊 ترکیب‌های فعال")
    @login_required
    def active_rosters_overview(message):
        conn = get_db_connection()
        if conn is None:
            bot.send_message(message.chat.id, "خطا در اتصال به پایگاه داده.")
            return
        try:
            cur = conn.cursor()
            cur.execute("""
                SELECT t.name, t.tag, p.nickname, m.role, m.start_date
                FROM membership m
                JOIN team t ON t.team_id = m.team_id
                JOIN player p ON p.player_id = m.player_id
                WHERE m.end_date IS NULL
                ORDER BY t.name, m.start_date;
            """)
            rows = cur.fetchall()

            cur.execute("SELECT COUNT(*) FROM team")
            total_teams = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM player")
            total_players = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM membership WHERE end_date IS NULL")
            active_mems = cur.fetchone()[0]
            cur.close()

            lines = [
                "📊 <b>آمار کلی و ترکیب‌های فعال Dota 2:</b>",
                f"تیم‌ها: <b>{total_teams}</b> | بازیکنان: <b>{total_players}</b> | عضویت‌های فعال: <b>{active_mems}</b>\n",
            ]
            if not rows:
                lines.append("هیچ عضویت فعالی ثبت نشده است.")
            else:
                current_team = None
                for tname, ttag, nick, role, sdate in rows:
                    if tname != current_team:
                        current_team = tname
                        lines.append(f"\n🏆 <b>{escape(tname)} [{escape(ttag)}]</b>")
                    lines.append(f"  • <b>{escape(nick)}</b> — {escape(role)} (از {sdate})")

            bot.send_message(message.chat.id, "\n".join(lines), parse_mode="HTML", reply_markup=main_menu())
        except Error as e:
            bot.send_message(message.chat.id, f"خطا در دریافت آمار: {e}")
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# توابع کمکی احراز هویت (خارج از register_handlers برای دسترسی دکوراتور)
# ---------------------------------------------------------------------------
def ask_for_username(message):
    chat_id = message.chat.id
    msg = bot.send_message(chat_id, "نام کاربری را وارد کنید:", reply_markup=types.ReplyKeyboardRemove())
    bot.register_next_step_handler(msg, process_username)


def process_username(message):
    chat_id = message.chat.id
    username = (message.text or "").strip()
    user_sessions.setdefault("temp_data", {})[chat_id] = {"username": username}
    msg = bot.send_message(chat_id, "رمز عبور را وارد کنید:")
    bot.register_next_step_handler(msg, process_password, username)


def process_password(message, username):
    chat_id = message.chat.id
    password = (message.text or "").strip()
    if username == ADMIN_USERNAME and password == ADMIN_PASSWORD:
        user_sessions[chat_id] = True
        bot.send_message(chat_id, "✅ ورود موفقیت‌آمیز بود!")
        send_welcome(message)
    else:
        bot.send_message(chat_id, "❌ نام کاربری یا رمز عبور اشتباه است.")
        ask_for_username(message)


def send_welcome(message):
    welcome_text = (
        "🎮 <b>سیستم مدیریت مسابقات الکترونیک (Dota 2)</b>\n"
        "لطفاً یکی از گزینه‌های زیر را انتخاب کنید:\n"
        "<i>(برای درج سریع داده‌های نمونه می‌توانید دستور /seed را بفرستید)</i>"
    )
    bot.send_message(message.chat.id, welcome_text, parse_mode="HTML", reply_markup=main_menu())


if __name__ == "__main__":
    if not BOT_TOKEN:
        raise SystemExit("خطا: متغیر محیطی BOT_TOKEN تنظیم نشده است! فایل .env یا تنظیمات سرور را بررسی کنید.")
    if not DB_URI:
        raise SystemExit("خطا: متغیر محیطی DB_URI یا DATABASE_URL تنظیم نشده است!")

    register_handlers()
    if not create_tables():
        raise SystemExit("خطا: امکان اتصال به PostgreSQL و ساخت جداول وجود ندارد.")

    print("Dota 2 Telegram Bot is running...")
    bot.polling(none_stop=True)

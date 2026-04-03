from datetime import datetime
from functools import wraps
import json
import os
import sqlite3
import sys
import uuid

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
except ImportError:
    psycopg2 = None
    RealDictCursor = None

try:
    import stripe
except ImportError:
    stripe = None
from flask import Flask, flash, g, has_request_context, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename


def now_text():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def load_local_env_file():
    env_path = os.path.join(os.path.dirname(__file__), ".env")
    if not os.path.exists(env_path):
        return
    try:
        with open(env_path, "r", encoding="utf-8") as env_file:
            for raw_line in env_file:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip().lstrip("\ufeff")
                value = value.strip().strip('"').strip("'")
                current = (os.environ.get(key) or "").strip()
                if key and (not current or current.startswith("your_")):
                    os.environ[key] = value
    except Exception as exc:
        print(f"[DEBUG] Failed to load .env file: {exc}", file=sys.stderr)


load_local_env_file()


def resolve_stripe_api_key():
    candidates = [
        os.environ.get("STRIPE_SECRET_KEY"),
        os.environ.get("STRIPE_API_KEY"),
        os.environ.get("STRIPE_SECERET_KEY"),
    ]
    for key in candidates:
        value = (key or "").strip()
        if value:
            return value
    return ""


STRIPE_API_KEY = resolve_stripe_api_key()
if stripe is not None:
    stripe.api_key = STRIPE_API_KEY or ""


def stripe_is_configured():
    key = (STRIPE_API_KEY or "").strip()
    return stripe is not None and bool(key) and not key.startswith("your_") and key.startswith("sk_")


app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "your_secret_key")

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip() or None
DATABASE = "data.db"
USER_FILE = "users.json"
ORDER_FILE = "orders.json"

ADMIN_REGISTER_PASSWORD = os.environ.get("ADMIN_REGISTER_PASSWORD", "").strip()
SYSTEM_USERNAME = "__system__"

SERVICE_TYPE_OPTIONS = [
    "陪玩上分",
    "技术陪练",
    "双排开黑",
    "战术复盘",
    "新手指导",
]

ORDER_STATUS_OPTIONS = [
    "待接单",
    "已接单",
    "待确认完成",
    "已完成",
    "已取消",
    "已拒单",
    "已退款",
]

COMPLAINT_STATUS_OPTIONS = [
    "无投诉",
    "待处理",
    "处理中",
    "已解决",
    "已退款",
    "已驳回",
]

RESERVED_USERNAMES = {SYSTEM_USERNAME.lower()}
ALLOWED_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
ROLE_LABELS = {
    "player": "玩家",
    "booster": "陪玩师",
    "merchant": "商家",
    "admin": "管理员",
}
STORE_THEME_OPTIONS = [
    ("graphite", "曜石黑"),
    ("rose", "樱粉"),
    ("sky", "天青"),
    ("violet", "霓夜紫"),
    ("mint", "薄荷绿"),
    ("candy", "蜜糖粉"),
]

DISCOVERY_GAMES = [
    {"name": "英雄联盟", "slug": "英雄联盟", "icon": "⚔", "subtitle": "双排上分 / 陪练复盘"},
    {"name": "无畏契约", "slug": "无畏契约", "icon": "✦", "subtitle": "定位赛 / 枪法教学"},
    {"name": "金铲铲之战", "slug": "金铲铲", "icon": "♜", "subtitle": "阵容教学 / 陪玩娱乐"},
    {"name": "王者荣耀", "slug": "王者荣耀", "icon": "♛", "subtitle": "连麦上分 / 情侣陪玩"},
    {"name": "CS2", "slug": "CS", "icon": "◎", "subtitle": "枪男陪玩 / 战术讲解"},
    {"name": "绝地求生", "slug": "绝地求生", "icon": "▣", "subtitle": "车队开黑 / 压枪训练"},
    {"name": "APEX", "slug": "APEX", "icon": "▲", "subtitle": "配合吃鸡 / 节奏指挥"},
    {"name": "更多游戏", "slug": "", "icon": "…", "subtitle": "小众游戏也能约"},
]

DISCOVERY_FILTER_TAGS = [
    "带妹",
    "娱乐",
    "通宵",
    "海底捞",
    "技术陪练",
    "小情侣",
    "声控",
    "高分车队",
]

SHOWCASE_STORES = [
    {
        "owner_username": "club7_owner",
        "name": "第七竞技俱乐部",
        "slug": "club7",
        "theme": "rose",
        "badge": "品牌店",
        "rating": "4.9",
        "monthly_orders": "2.3k",
        "games": ["英雄联盟", "无畏契约"],
        "headline": "夜间上分专线 + 女队娱乐档",
        "description": "主打峡谷之巅双排、娱乐陪伴和包时段派单，支持急单秒回与多风格筛选。",
        "price_text": "¥69 起",
    },
    {
        "owner_username": "mist_owner",
        "name": "雾岛开黑社",
        "slug": "mist-island",
        "theme": "sky",
        "badge": "人气店",
        "rating": "4.8",
        "monthly_orders": "1.7k",
        "games": ["王者荣耀", "金铲铲之战"],
        "headline": "甜妹语音 + 双人连麦氛围场",
        "description": "更偏轻社交和陪伴体验，适合情侣档、下班娱乐和排位放松局。",
        "price_text": "¥58 起",
    },
    {
        "owner_username": "night_owner",
        "name": "夜航电竞馆",
        "slug": "night-flight",
        "theme": "violet",
        "badge": "枪战专场",
        "rating": "4.9",
        "monthly_orders": "1.2k",
        "games": ["CS2", "APEX", "绝地求生"],
        "headline": "枪男指挥团 / 车队直连",
        "description": "主打 FPS 陪练、车队联动和高分段指挥，适合想赢又想学的用户。",
        "price_text": "¥88 起",
    },
    {
        "owner_username": "star_owner",
        "name": "星屿语音会馆",
        "slug": "star-voice",
        "theme": "mint",
        "badge": "精品馆",
        "rating": "4.9",
        "monthly_orders": "980",
        "games": ["英雄联盟", "金铲铲之战", "王者荣耀"],
        "headline": "高回复率 / 温柔教学 / 氛围陪伴",
        "description": "强调沟通体验和情绪价值，也支持新手入门教学与排位保姆式陪练。",
        "price_text": "¥66 起",
    },
]

SEED_MERCHANTS = [
    {
        "username": "club7_owner",
        "password": "12345678",
        "display_name": "第七俱乐部主理人",
    },
    {
        "username": "mist_owner",
        "password": "12345678",
        "display_name": "雾岛主理人",
    },
    {
        "username": "night_owner",
        "password": "12345678",
        "display_name": "夜航主理人",
    },
    {
        "username": "star_owner",
        "password": "12345678",
        "display_name": "星屿主理人",
    },
]

SEED_BOOSTERS = [
    {
        "username": "Miya软辅",
        "password": "12345678",
        "role": "booster",
        "profile": {
            "games": "英雄联盟 / 金铲铲之战",
            "rank": "峡谷之巅大师",
            "price": "88",
            "available_time": "每天 20:00 - 02:00",
            "play_style": "温柔沟通 / 细节教学 / 连麦陪伴",
            "intro": "擅长辅助位和双排节奏，适合新手跟练、情侣开黑和上分稳定局。",
            "store_name": "星屿语音会馆",
            "managed_by": "star_owner",
            "badge": "认证陪玩师",
            "response_time": "3 分钟内",
            "status_text": "今晚可接单",
            "cover_theme": "mint",
            "persona_tags": "甜妹,教学,双排,稳定上分",
            "display_avg_rating": "4.9",
            "display_completed_orders": "286",
            "display_total_orders": "318",
        },
    },
    {
        "username": "北川野王",
        "password": "12345678",
        "role": "booster",
        "profile": {
            "games": "王者荣耀",
            "rank": "巅峰 2400+",
            "price": "78",
            "available_time": "下午 14:00 - 凌晨 01:00",
            "play_style": "野核带飞 / 节奏指挥 / 娱乐不冷场",
            "intro": "适合想快速上星的用户，也接陪聊娱乐局，车队沟通流畅不摆烂。",
            "store_name": "雾岛开黑社",
            "managed_by": "mist_owner",
            "badge": "热门野王",
            "response_time": "5 分钟内",
            "status_text": "高峰排单中",
            "cover_theme": "rose",
            "persona_tags": "野王,带妹,娱乐,指挥",
            "display_avg_rating": "4.8",
            "display_completed_orders": "412",
            "display_total_orders": "463",
        },
    },
    {
        "username": "Echo教练",
        "password": "12345678",
        "role": "booster",
        "profile": {
            "games": "无畏契约 / CS2",
            "rank": "Immortal 3",
            "price": "128",
            "available_time": "工作日 19:30 - 23:30",
            "play_style": "枪法复盘 / 视角纠正 / 战术陪练",
            "intro": "更偏技术教练型，适合定位赛、枪法提升和小队配合训练。",
            "store_name": "夜航电竞馆",
            "managed_by": "night_owner",
            "badge": "技术教练",
            "response_time": "10 分钟内",
            "status_text": "预约制",
            "cover_theme": "violet",
            "persona_tags": "枪男,教学,复盘,定位赛",
            "display_avg_rating": "5.0",
            "display_completed_orders": "159",
            "display_total_orders": "174",
        },
    },
    {
        "username": "鹿与霓虹",
        "password": "12345678",
        "role": "booster",
        "profile": {
            "games": "英雄联盟",
            "rank": "宗师 AD",
            "price": "98",
            "available_time": "每天 18:00 - 24:00",
            "play_style": "下路双排 / 情绪稳定 / 细节拉满",
            "intro": "偏成熟耐心型，适合下路二人组双排，擅长边打边讲思路。",
            "store_name": "第七竞技俱乐部",
            "managed_by": "club7_owner",
            "badge": "王牌 AD",
            "response_time": "2 分钟内",
            "status_text": "在线接单",
            "cover_theme": "sky",
            "persona_tags": "下路,双排,教学,温柔",
            "display_avg_rating": "4.9",
            "display_completed_orders": "337",
            "display_total_orders": "381",
        },
    },
    {
        "username": "黑糖狙神",
        "password": "12345678",
        "role": "booster",
        "profile": {
            "games": "绝地求生 / APEX",
            "rank": "大师车队位",
            "price": "118",
            "available_time": "周末全天 / 工作日晚间",
            "play_style": "车队协同 / 吃鸡节奏 / 压枪指导",
            "intro": "偏竞技和车队型，适合想体验高质量配合和语音指挥的用户。",
            "store_name": "夜航电竞馆",
            "managed_by": "night_owner",
            "badge": "车队核心",
            "response_time": "8 分钟内",
            "status_text": "今晚有车队",
            "cover_theme": "graphite",
            "persona_tags": "车队,枪男,吃鸡,指挥",
            "display_avg_rating": "4.8",
            "display_completed_orders": "221",
            "display_total_orders": "259",
        },
    },
    {
        "username": "奶糖兔兔",
        "password": "12345678",
        "role": "booster",
        "profile": {
            "games": "金铲铲之战 / 王者荣耀",
            "rank": "大师 / 荣耀王者",
            "price": "66",
            "available_time": "下午 16:00 - 晚上 23:00",
            "play_style": "轻松陪玩 / 情侣开黑 / 上分不高压",
            "intro": "更偏舒服陪伴和松弛感氛围，适合想找固定搭子长期约单的用户。",
            "store_name": "雾岛开黑社",
            "managed_by": "mist_owner",
            "badge": "人气甜妹",
            "response_time": "1 分钟内",
            "status_text": "秒回",
            "cover_theme": "candy",
            "persona_tags": "甜妹,情侣,娱乐,长期搭子",
            "display_avg_rating": "4.9",
            "display_completed_orders": "504",
            "display_total_orders": "566",
        },
    },
]


def is_postgres():
    return bool(DATABASE_URL)


def placeholder():
    return "%s" if is_postgres() else "?"


def safe_float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def safe_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def split_tags(value):
    if not value:
        return []
    text = str(value)
    for sep in ["，", "/", "|", "、", ";", "；"]:
        text = text.replace(sep, ",")
    return [item.strip() for item in text.split(",") if item.strip()]


def role_label(role):
    return ROLE_LABELS.get(role, role or "访客")


def static_upload_dir(*parts):
    return os.path.join(app.root_path, "static", *parts)


def ensure_upload_dirs():
    for subdir in [
        ("uploads",),
        ("uploads", "stores"),
        ("uploads", "stores", "logo"),
        ("uploads", "stores", "cover"),
        ("uploads", "boosters"),
        ("uploads", "boosters", "avatar"),
        ("uploads", "boosters", "cover"),
    ]:
        os.makedirs(static_upload_dir(*subdir), exist_ok=True)


def allowed_image(filename):
    ext = os.path.splitext(filename or "")[1].lower()
    return ext in ALLOWED_IMAGE_EXTENSIONS


def save_uploaded_image(file_storage, *subdir, prefix="img"):
    if not file_storage or not getattr(file_storage, "filename", ""):
        return ""
    if not allowed_image(file_storage.filename):
        raise ValueError("仅支持 png/jpg/jpeg/webp/gif 图片。")
    ensure_upload_dirs()
    ext = os.path.splitext(file_storage.filename)[1].lower()
    filename = secure_filename(f"{prefix}_{uuid.uuid4().hex[:12]}{ext}")
    absolute_dir = static_upload_dir(*subdir)
    absolute_path = os.path.join(absolute_dir, filename)
    file_storage.save(absolute_path)
    return "/".join([*subdir, filename])


def image_url(path):
    if not path:
        return ""
    if has_request_context():
        return url_for("static", filename=path)
    return f"/static/{path}"


def format_price_text(value):
    amount = safe_float(value, default=0)
    if amount <= 0:
        return "价格面议"
    if float(amount).is_integer():
        return f"¥{int(amount)} 起"
    return f"¥{amount:.2f} 起"


def password_is_hashed(value):
    value = value or ""
    return value.startswith(("pbkdf2:", "scrypt:", "argon2:"))


def serialize_profile(profile):
    return json.dumps(profile or {}, ensure_ascii=False)


def parse_profile(raw_value):
    if not raw_value:
        return {}
    if isinstance(raw_value, dict):
        return raw_value
    try:
        return json.loads(raw_value)
    except (TypeError, ValueError):
        return {}


def parse_rating(value):
    rating = safe_float(value, default=0)
    if rating <= 0:
        return None
    return rating


def order_status_class(status):
    mapping = {
        "待接单": "badge-soft-warning",
        "已接单": "badge-soft-info",
        "待确认完成": "badge-soft-primary",
        "已完成": "badge-soft-success",
        "已取消": "badge-soft-muted",
        "已拒单": "badge-soft-danger",
        "已退款": "badge-soft-danger",
    }
    return mapping.get(status, "badge-soft-muted")


def payment_status_class(status):
    mapping = {
        "未支付": "badge-soft-muted",
        "已支付": "badge-soft-success",
        "模拟支付": "badge-soft-info",
        "待退款": "badge-soft-warning",
        "已退款": "badge-soft-danger",
    }
    return mapping.get(status, "badge-soft-muted")


def complaint_status_class(status):
    mapping = {
        "无投诉": "badge-soft-muted",
        "待处理": "badge-soft-warning",
        "处理中": "badge-soft-info",
        "已解决": "badge-soft-success",
        "已退款": "badge-soft-danger",
        "已驳回": "badge-soft-muted",
    }
    return mapping.get(status, "badge-soft-muted")


@app.context_processor
def inject_helpers():
    return {
        "order_status_class": order_status_class,
        "payment_status_class": payment_status_class,
        "complaint_status_class": complaint_status_class,
        "role_label": role_label,
        "format_price_text": format_price_text,
        "store_theme_options": STORE_THEME_OPTIONS,
    }


def dashboard_endpoint_for_role(role):
    mapping = {
        "player": "player_home",
        "booster": "booster_home",
        "merchant": "merchant_home",
        "admin": "admin_home",
    }
    return mapping.get(role, "home")


def redirect_to_dashboard():
    endpoint = dashboard_endpoint_for_role(session.get("role"))
    return redirect(url_for(endpoint))


def role_required(*roles):
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            username = session.get("username")
            role = session.get("role")
            if not username:
                flash("请先登录后再继续。", "warning")
                return redirect(url_for("login"))
            if roles and role not in roles:
                flash("你没有权限访问该页面。", "warning")
                return redirect_to_dashboard()
            user = get_user(username)
            if not user:
                session.clear()
                flash("账号不存在，请重新登录。", "warning")
                return redirect(url_for("login"))
            if user.get("banned"):
                session.clear()
                flash("账号已被封禁。", "danger")
                return redirect(url_for("login"))
            return func(*args, **kwargs)

        return wrapper

    return decorator


def get_db():
    db = getattr(g, "_database", None)
    if db is not None:
        return db
    if is_postgres():
        if psycopg2 is None:
            raise RuntimeError("DATABASE_URL 已配置，但当前环境缺少 psycopg2。")
        db = psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)
    else:
        db = sqlite3.connect(DATABASE)
        db.row_factory = sqlite3.Row
    g._database = db
    return db


@app.teardown_appcontext
def close_connection(exception):
    db = getattr(g, "_database", None)
    if db is not None:
        db.close()
        g._database = None


def execute_query(sql, params=(), fetchone=False, fetchall=False, commit=False):
    db = get_db()
    cursor = db.cursor()
    cursor.execute(sql, params)
    result = None
    if fetchone:
        result = cursor.fetchone()
    elif fetchall:
        result = cursor.fetchall()
    if commit:
        db.commit()
    cursor.close()
    return result


def table_has_column(table_name, column_name):
    db = get_db()
    cursor = db.cursor()
    if is_postgres():
        cursor.execute(
            "SELECT 1 FROM information_schema.columns WHERE table_name = %s AND column_name = %s",
            (table_name, column_name),
        )
        exists = cursor.fetchone() is not None
    else:
        cursor.execute(f"PRAGMA table_info({table_name})")
        rows = cursor.fetchall()
        exists = any((row["name"] if isinstance(row, sqlite3.Row) else row[1]) == column_name for row in rows)
    cursor.close()
    return exists


def ensure_column(table_name, column_name, definition):
    if table_has_column(table_name, column_name):
        return
    sql = f"ALTER TABLE {table_name} ADD COLUMN {column_name} {definition}"
    execute_query(sql, commit=True)


def init_db():
    user_table_sql = """
        CREATE TABLE IF NOT EXISTS users (
            username TEXT PRIMARY KEY,
            password TEXT NOT NULL,
            role TEXT NOT NULL,
            banned INTEGER NOT NULL DEFAULT 0,
            profile TEXT DEFAULT '{}'
        )
    """
    order_table_sql = """
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            player TEXT NOT NULL,
            booster TEXT NOT NULL,
            game TEXT,
            detail TEXT,
            status TEXT,
            price TEXT,
            rating TEXT,
            comment TEXT,
            complaint TEXT,
            service_type TEXT DEFAULT '',
            target_rank TEXT DEFAULT '',
            duration TEXT DEFAULT '',
            preferred_time TEXT DEFAULT '',
            payment_status TEXT DEFAULT '未支付',
            complaint_status TEXT DEFAULT '无投诉',
            complaint_reply TEXT DEFAULT '',
            admin_note TEXT DEFAULT '',
            payment_session_id TEXT DEFAULT '',
            created_at TEXT DEFAULT '',
            FOREIGN KEY(player) REFERENCES users(username),
            FOREIGN KEY(booster) REFERENCES users(username)
        )
    """
    message_table_sql = """
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sender TEXT NOT NULL,
            receiver TEXT NOT NULL,
            message TEXT NOT NULL,
            timestamp TEXT DEFAULT CURRENT_TIMESTAMP,
            type TEXT NOT NULL,
            FOREIGN KEY(sender) REFERENCES users(username),
            FOREIGN KEY(receiver) REFERENCES users(username)
        )
    """
    store_table_sql = """
        CREATE TABLE IF NOT EXISTS stores (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_username TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            slug TEXT DEFAULT '',
            tagline TEXT DEFAULT '',
            description TEXT DEFAULT '',
            games TEXT DEFAULT '',
            city TEXT DEFAULT '',
            min_price TEXT DEFAULT '',
            logo_path TEXT DEFAULT '',
            cover_path TEXT DEFAULT '',
            theme TEXT DEFAULT 'graphite',
            badge TEXT DEFAULT '',
            contact_note TEXT DEFAULT '',
            is_featured INTEGER NOT NULL DEFAULT 0,
            created_at TEXT DEFAULT '',
            updated_at TEXT DEFAULT '',
            FOREIGN KEY(owner_username) REFERENCES users(username)
        )
    """

    if is_postgres():
        order_table_sql = order_table_sql.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "SERIAL PRIMARY KEY")
        message_table_sql = """
            CREATE TABLE IF NOT EXISTS messages (
                id SERIAL PRIMARY KEY,
                sender TEXT NOT NULL,
                receiver TEXT NOT NULL,
                message TEXT NOT NULL,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                type TEXT NOT NULL,
                FOREIGN KEY(sender) REFERENCES users(username),
                FOREIGN KEY(receiver) REFERENCES users(username)
            )
        """
        store_table_sql = store_table_sql.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "SERIAL PRIMARY KEY")

    execute_query(user_table_sql, commit=True)
    execute_query(order_table_sql, commit=True)
    execute_query(message_table_sql, commit=True)
    execute_query(store_table_sql, commit=True)

    for column_name, definition in [
        ("service_type", "TEXT DEFAULT ''"),
        ("target_rank", "TEXT DEFAULT ''"),
        ("duration", "TEXT DEFAULT ''"),
        ("preferred_time", "TEXT DEFAULT ''"),
        ("payment_status", "TEXT DEFAULT '未支付'"),
        ("complaint_status", "TEXT DEFAULT '无投诉'"),
        ("complaint_reply", "TEXT DEFAULT ''"),
        ("admin_note", "TEXT DEFAULT ''"),
        ("payment_session_id", "TEXT DEFAULT ''"),
        ("created_at", "TEXT DEFAULT ''"),
    ]:
        ensure_column("orders", column_name, definition)

    for column_name, definition in [
        ("slug", "TEXT DEFAULT ''"),
        ("tagline", "TEXT DEFAULT ''"),
        ("description", "TEXT DEFAULT ''"),
        ("games", "TEXT DEFAULT ''"),
        ("city", "TEXT DEFAULT ''"),
        ("min_price", "TEXT DEFAULT ''"),
        ("logo_path", "TEXT DEFAULT ''"),
        ("cover_path", "TEXT DEFAULT ''"),
        ("theme", "TEXT DEFAULT 'graphite'"),
        ("badge", "TEXT DEFAULT ''"),
        ("contact_note", "TEXT DEFAULT ''"),
        ("is_featured", "INTEGER NOT NULL DEFAULT 0"),
        ("created_at", "TEXT DEFAULT ''"),
        ("updated_at", "TEXT DEFAULT ''"),
    ]:
        ensure_column("stores", column_name, definition)


def row_to_user(row):
    if row is None:
        return None
    return {
        "username": row["username"],
        "password": row["password"],
        "role": row["role"],
        "banned": bool(row["banned"]),
        "profile": parse_profile(row["profile"]),
    }


def row_to_order(row):
    if row is None:
        return None
    return {
        "id": row["id"],
        "player": row["player"],
        "booster": row["booster"],
        "game": row["game"] or "",
        "detail": row["detail"] or "",
        "status": row["status"] or "",
        "price": row["price"] or "",
        "rating": row["rating"] or "",
        "comment": row["comment"] or "",
        "complaint": row["complaint"] or "",
        "service_type": row["service_type"] or "",
        "target_rank": row["target_rank"] or "",
        "duration": row["duration"] or "",
        "preferred_time": row["preferred_time"] or "",
        "payment_status": row["payment_status"] or "未支付",
        "complaint_status": row["complaint_status"] or "无投诉",
        "complaint_reply": row["complaint_reply"] or "",
        "admin_note": row["admin_note"] or "",
        "payment_session_id": row["payment_session_id"] or "",
        "created_at": row["created_at"] or "",
    }


def row_to_message(row):
    if row is None:
        return None
    return {
        "id": row["id"],
        "sender": row["sender"],
        "receiver": row["receiver"],
        "message": row["message"],
        "timestamp": str(row["timestamp"]),
        "type": row["type"],
    }


def row_to_store(row):
    if row is None:
        return None
    games = split_tags(row["games"] or "")
    return {
        "id": row["id"],
        "owner_username": row["owner_username"],
        "name": row["name"] or "",
        "slug": row["slug"] or "",
        "tagline": row["tagline"] or "",
        "description": row["description"] or "",
        "games": games,
        "games_text": " / ".join(games) if games else "",
        "city": row["city"] or "",
        "min_price": row["min_price"] or "",
        "logo_path": row["logo_path"] or "",
        "cover_path": row["cover_path"] or "",
        "logo_url": image_url(row["logo_path"] or ""),
        "cover_url": image_url(row["cover_path"] or ""),
        "theme": row["theme"] or "graphite",
        "badge": row["badge"] or "",
        "contact_note": row["contact_note"] or "",
        "is_featured": bool(row["is_featured"]),
        "created_at": row["created_at"] or "",
        "updated_at": row["updated_at"] or "",
    }


def hash_password(password):
    return generate_password_hash(password)


def add_user(username, password, role, banned=False, profile=None):
    pwd_value = password if password_is_hashed(password) else hash_password(password)
    sql = (
        f"INSERT INTO users (username, password, role, banned, profile) VALUES ({placeholder()}, {placeholder()}, {placeholder()}, {placeholder()}, {placeholder()})"
        if is_postgres()
        else "INSERT OR REPLACE INTO users (username, password, role, banned, profile) VALUES (?, ?, ?, ?, ?)"
    )
    execute_query(
        sql,
        (username, pwd_value, role, int(bool(banned)), serialize_profile(profile)),
        commit=True,
    )


def get_user(username):
    row = execute_query(
        f"SELECT * FROM users WHERE username = {placeholder()}",
        (username,),
        fetchone=True,
    )
    return row_to_user(row)


def all_users(include_system=False):
    rows = execute_query("SELECT * FROM users ORDER BY role, username", fetchall=True)
    users = [row_to_user(row) for row in rows]
    if not include_system:
        users = [user for user in users if user["username"] != SYSTEM_USERNAME]
    return users


def update_user(username, fields):
    if not fields:
        return
    assignments = []
    values = []
    for key, value in fields.items():
        if key == "profile":
            value = serialize_profile(value)
        if key == "banned":
            value = int(bool(value))
        if key == "password" and not password_is_hashed(value):
            value = hash_password(value)
        assignments.append(f"{key} = {placeholder()}")
        values.append(value)
    values.append(username)
    sql = f"UPDATE users SET {', '.join(assignments)} WHERE username = {placeholder()}"
    execute_query(sql, tuple(values), commit=True)


def delete_user(username):
    user = get_user(username)
    if user and user["role"] == "merchant":
        store = get_store_by_owner(username)
        if store:
            delete_store(store["id"])
        for booster in get_store_boosters(owner_username=username):
            booster_user = get_user(booster["username"])
            if not booster_user:
                continue
            profile = dict(booster_user.get("profile", {}))
            profile["store_id"] = ""
            profile["store_name"] = ""
            profile["managed_by"] = ""
            update_user(booster_user["username"], {"profile": profile})
    execute_query(
        f"DELETE FROM orders WHERE player = {placeholder()} OR booster = {placeholder()}",
        (username, username),
        commit=True,
    )
    execute_query(
        f"DELETE FROM messages WHERE sender = {placeholder()} OR receiver = {placeholder()}",
        (username, username),
        commit=True,
    )
    execute_query(
        f"DELETE FROM users WHERE username = {placeholder()}",
        (username,),
        commit=True,
    )


def slugify(value):
    text = (value or "").strip().lower()
    result = []
    last_dash = False
    for char in text:
        if char.isalnum() or char in {"-", "_"}:
            result.append(char)
            last_dash = False
        elif char in {" ", "/", "|"}:
            if not last_dash:
                result.append("-")
                last_dash = True
    slug = "".join(result).strip("-_")
    return slug or f"store-{uuid.uuid4().hex[:6]}"


def add_store(store_data):
    payload = {
        "owner_username": store_data.get("owner_username", ""),
        "name": store_data.get("name", ""),
        "slug": store_data.get("slug", ""),
        "tagline": store_data.get("tagline", ""),
        "description": store_data.get("description", ""),
        "games": store_data.get("games", ""),
        "city": store_data.get("city", ""),
        "min_price": store_data.get("min_price", ""),
        "logo_path": store_data.get("logo_path", ""),
        "cover_path": store_data.get("cover_path", ""),
        "theme": store_data.get("theme", "graphite"),
        "badge": store_data.get("badge", ""),
        "contact_note": store_data.get("contact_note", ""),
        "is_featured": int(bool(store_data.get("is_featured", False))),
        "created_at": store_data.get("created_at", now_text()),
        "updated_at": store_data.get("updated_at", now_text()),
    }
    params = tuple(payload.values())
    placeholders = ", ".join([placeholder()] * len(payload))
    sql = f"INSERT INTO stores ({', '.join(payload.keys())}) VALUES ({placeholders})"
    execute_query(sql, params, commit=True)


def get_store(store_id):
    row = execute_query(
        f"SELECT * FROM stores WHERE id = {placeholder()}",
        (store_id,),
        fetchone=True,
    )
    return row_to_store(row)


def get_store_by_owner(owner_username):
    row = execute_query(
        f"SELECT * FROM stores WHERE owner_username = {placeholder()}",
        (owner_username,),
        fetchone=True,
    )
    return row_to_store(row)


def get_store_by_slug(store_slug):
    row = execute_query(
        f"SELECT * FROM stores WHERE slug = {placeholder()}",
        (store_slug,),
        fetchone=True,
    )
    return row_to_store(row)


def unique_store_slug(base_value, exclude_store_id=None):
    candidate = slugify(base_value)
    existing = get_store_by_slug(candidate)
    if not existing or str(existing["id"]) == str(exclude_store_id):
        return candidate
    index = 2
    while True:
        next_candidate = f"{candidate}-{index}"
        existing = get_store_by_slug(next_candidate)
        if not existing or str(existing["id"]) == str(exclude_store_id):
            return next_candidate
        index += 1


def update_store(store_id, fields):
    if not fields:
        return
    assignments = []
    values = []
    for key, value in fields.items():
        if key == "is_featured":
            value = int(bool(value))
        assignments.append(f"{key} = {placeholder()}")
        values.append(value)
    values.append(store_id)
    sql = f"UPDATE stores SET {', '.join(assignments)} WHERE id = {placeholder()}"
    execute_query(sql, tuple(values), commit=True)


def delete_store(store_id):
    execute_query(
        f"DELETE FROM stores WHERE id = {placeholder()}",
        (store_id,),
        commit=True,
    )


def get_all_stores(featured_only=False):
    sql = "SELECT * FROM stores"
    params = ()
    if featured_only:
        sql += f" WHERE is_featured = {placeholder()}"
        params = (1,)
    sql += " ORDER BY is_featured DESC, id DESC"
    rows = execute_query(sql, params, fetchall=True)
    return [row_to_store(row) for row in rows]


def add_order(order_data):
    payload = {
        "player": order_data.get("player", ""),
        "booster": order_data.get("booster", ""),
        "game": order_data.get("game", ""),
        "detail": order_data.get("detail", ""),
        "status": order_data.get("status", "待接单"),
        "price": str(order_data.get("price", "")),
        "rating": order_data.get("rating", ""),
        "comment": order_data.get("comment", ""),
        "complaint": order_data.get("complaint", ""),
        "service_type": order_data.get("service_type", ""),
        "target_rank": order_data.get("target_rank", ""),
        "duration": order_data.get("duration", ""),
        "preferred_time": order_data.get("preferred_time", ""),
        "payment_status": order_data.get("payment_status", "未支付"),
        "complaint_status": order_data.get("complaint_status", "无投诉"),
        "complaint_reply": order_data.get("complaint_reply", ""),
        "admin_note": order_data.get("admin_note", ""),
        "payment_session_id": order_data.get("payment_session_id", ""),
        "created_at": order_data.get("created_at", now_text()),
    }
    params = tuple(payload.values())
    placeholders = ", ".join([placeholder()] * len(payload))
    sql = f"""
        INSERT INTO orders ({', '.join(payload.keys())})
        VALUES ({placeholders})
    """
    execute_query(sql, params, commit=True)


def get_order(order_id):
    row = execute_query(
        f"SELECT * FROM orders WHERE id = {placeholder()}",
        (order_id,),
        fetchone=True,
    )
    return row_to_order(row)


def get_order_by_payment_session_id(payment_session_id):
    if not payment_session_id:
        return None
    row = execute_query(
        f"SELECT * FROM orders WHERE payment_session_id = {placeholder()}",
        (payment_session_id,),
        fetchone=True,
    )
    return row_to_order(row)


def update_order(order_id, fields):
    if not fields:
        return
    assignments = []
    values = []
    for key, value in fields.items():
        assignments.append(f"{key} = {placeholder()}")
        values.append(value)
    values.append(order_id)
    sql = f"UPDATE orders SET {', '.join(assignments)} WHERE id = {placeholder()}"
    execute_query(sql, tuple(values), commit=True)


def get_all_orders():
    rows = execute_query("SELECT * FROM orders ORDER BY id DESC", fetchall=True)
    return [row_to_order(row) for row in rows]


def get_orders_for_player(player):
    rows = execute_query(
        f"SELECT * FROM orders WHERE player = {placeholder()} ORDER BY id DESC",
        (player,),
        fetchall=True,
    )
    return [row_to_order(row) for row in rows]


def get_orders_for_booster(booster):
    rows = execute_query(
        f"SELECT * FROM orders WHERE booster = {placeholder()} ORDER BY id DESC",
        (booster,),
        fetchall=True,
    )
    return [row_to_order(row) for row in rows]


def get_store_boosters(store_id=None, owner_username=None):
    boosters = []
    for user in all_users():
        if user["role"] != "booster" or user.get("banned"):
            continue
        profile = user.get("profile", {})
        if store_id and str(profile.get("store_id", "")) != str(store_id):
            continue
        if owner_username and profile.get("managed_by") != owner_username:
            continue
        boosters.append(build_booster_card(user))
    boosters.sort(key=lambda item: (-item["stats"]["recommendation_score"], item["price_value"]))
    return boosters


def get_merchant_orders(owner_username):
    orders = []
    for order in get_all_orders():
        booster_user = get_user(order["booster"])
        profile = booster_user.get("profile", {}) if booster_user else {}
        if profile.get("managed_by") == owner_username:
            orders.append(order)
    return orders


def get_merchant_stats(owner_username):
    store = get_store_by_owner(owner_username)
    store_boosters = get_store_boosters(owner_username=owner_username)
    orders = get_merchant_orders(owner_username)
    completed_orders = [order for order in orders if order["status"] == "已完成"]
    pending_orders = [order for order in orders if order["status"] in {"待接单", "已接单", "待确认完成"}]
    gmv = round(sum(safe_float(order["price"]) for order in completed_orders), 2)
    ratings = [booster["stats"]["avg_rating"] for booster in store_boosters if booster["stats"]["avg_rating"]]
    avg_rating = round(sum(ratings) / len(ratings), 1) if ratings else None
    return {
        "store": store,
        "booster_count": len(store_boosters),
        "orders_count": len(orders),
        "completed_orders": len(completed_orders),
        "pending_orders": len(pending_orders),
        "gmv": gmv,
        "avg_rating": avg_rating,
    }


def get_matching_legacy_order(order_like):
    params = (
        order_like.get("player", ""),
        order_like.get("booster", ""),
        order_like.get("game", ""),
        order_like.get("detail", ""),
        order_like.get("status", ""),
        str(order_like.get("price", "")),
    )
    row = execute_query(
        f"""
        SELECT * FROM orders
        WHERE player = {placeholder()}
          AND booster = {placeholder()}
          AND game = {placeholder()}
          AND detail = {placeholder()}
          AND status = {placeholder()}
          AND price = {placeholder()}
        ORDER BY id DESC
        """,
        params,
        fetchone=True,
    )
    return row_to_order(row)


def add_message(sender, receiver, message, msg_type="chat"):
    execute_query(
        f"""
        INSERT INTO messages (sender, receiver, message, type)
        VALUES ({placeholder()}, {placeholder()}, {placeholder()}, {placeholder()})
        """,
        (sender, receiver, message, msg_type),
        commit=True,
    )


def get_messages_between(user1, user2):
    rows = execute_query(
        f"""
        SELECT * FROM messages
        WHERE (sender = {placeholder()} AND receiver = {placeholder()})
           OR (sender = {placeholder()} AND receiver = {placeholder()})
        ORDER BY id ASC
        """,
        (user1, user2, user2, user1),
        fetchall=True,
    )
    return [row_to_message(row) for row in rows]


def get_notifications_for_user(username, limit=None):
    sql = f"""
        SELECT * FROM messages
        WHERE receiver = {placeholder()} AND type = {placeholder()}
        ORDER BY id DESC
    """
    rows = execute_query(sql, (username, "notification"), fetchall=True)
    notifications = [row_to_message(row) for row in rows]
    return notifications[:limit] if limit else notifications


def ensure_system_user():
    if get_user(SYSTEM_USERNAME):
        return
    add_user(SYSTEM_USERNAME, hash_password("disabled"), "admin", profile={"hidden": True})


def notify_user(receiver, message, sender=None):
    receiver_user = get_user(receiver)
    if not receiver_user or receiver == SYSTEM_USERNAME:
        return
    sender = sender or SYSTEM_USERNAME
    if not get_user(sender):
        sender = SYSTEM_USERNAME
    add_message(sender, receiver, message, "notification")


def notify_admins(message, sender=None):
    for admin in all_users():
        if admin["role"] == "admin":
            notify_user(admin["username"], message, sender=sender or SYSTEM_USERNAME)


def booster_order_stats(username):
    orders = get_orders_for_booster(username)
    completed_orders = [order for order in orders if order["status"] == "已完成"]
    active_orders = [order for order in orders if order["status"] in {"待接单", "已接单", "待确认完成"}]
    ratings = [parse_rating(order["rating"]) for order in completed_orders]
    ratings = [rating for rating in ratings if rating is not None]
    avg_rating = round(sum(ratings) / len(ratings), 1) if ratings else None
    total_income = round(sum(safe_float(order["price"]) for order in completed_orders), 2)
    completion_rate = round((len(completed_orders) / len(orders)) * 100, 1) if orders else 0
    recommendation_score = (avg_rating or 4.0) * 20 + len(completed_orders) * 2 - len(active_orders) * 3
    return {
        "total_orders": len(orders),
        "completed_orders": len(completed_orders),
        "active_orders": len(active_orders),
        "avg_rating": avg_rating,
        "total_income": total_income,
        "completion_rate": completion_rate,
        "recommendation_score": recommendation_score,
    }


def get_store_for_profile(profile):
    store = None
    store_id = str(profile.get("store_id", "")).strip()
    if store_id:
        store = get_store(store_id)
    if not store and profile.get("managed_by"):
        store = get_store_by_owner(profile.get("managed_by"))
    if not store and profile.get("store_name"):
        target_name = str(profile.get("store_name")).strip()
        for candidate in get_all_stores():
            if candidate["name"] == target_name:
                store = candidate
                break
    return store


def build_store_card(store):
    if not store:
        return None
    boosters = get_store_boosters(store_id=store["id"], owner_username=store["owner_username"])
    ratings = [booster["stats"]["avg_rating"] for booster in boosters if booster["stats"]["avg_rating"]]
    avg_rating = round(sum(ratings) / len(ratings), 1) if ratings else None
    completed_orders = sum(safe_int(booster["stats"]["completed_orders"], 0) for booster in boosters)
    active_orders = sum(safe_int(booster["stats"]["active_orders"], 0) for booster in boosters)
    min_prices = [safe_float(booster["profile"].get("price"), 0) for booster in boosters if safe_float(booster["profile"].get("price"), 0) > 0]
    base_min_price = safe_float(store.get("min_price"), 0)
    if base_min_price > 0:
        min_prices.append(base_min_price)
    min_price_value = min(min_prices) if min_prices else 0
    owner_user = get_user(store["owner_username"])
    owner_profile = owner_user.get("profile", {}) if owner_user else {}
    return {
        **store,
        "boosters": boosters,
        "booster_count": len(boosters),
        "avg_rating": avg_rating,
        "completed_orders": completed_orders,
        "active_orders": active_orders,
        "price_text": format_price_text(min_price_value or store.get("min_price")),
        "min_price_value": min_price_value,
        "hero_text": store.get("tagline") or store.get("description") or "多风格陪玩、排班派单、快速响应。",
        "logo_text": (store.get("name") or "店铺")[:2],
        "owner_display_name": owner_profile.get("display_name") or store["owner_username"],
    }


def build_booster_card(user):
    profile = user.get("profile", {})
    linked_store = get_store_for_profile(profile)
    stats = booster_order_stats(user["username"])
    seed_completed_orders = safe_int(profile.get("display_completed_orders"), 0)
    seed_total_orders = safe_int(profile.get("display_total_orders"), seed_completed_orders)
    seed_avg_rating = parse_rating(profile.get("display_avg_rating"))
    display_completed_orders = max(stats["completed_orders"], seed_completed_orders)
    display_total_orders = max(stats["total_orders"], seed_total_orders, display_completed_orders)
    display_avg_rating = stats["avg_rating"] or seed_avg_rating
    display_active_orders = max(stats["active_orders"], safe_int(profile.get("display_active_orders"), 0))
    display_completion_rate = round((display_completed_orders / display_total_orders) * 100, 1) if display_total_orders else 0
    recommendation_score = (display_avg_rating or 4.6) * 20 + display_completed_orders * 2 - display_active_orders * 2
    tags = split_tags(profile.get("persona_tags"))
    price_value = safe_float(profile.get("price"), default=999999)
    return {
        **user,
        "profile": {
            "games": profile.get("games", ""),
            "rank": profile.get("rank", ""),
            "price": profile.get("price", ""),
            "available_time": profile.get("available_time", ""),
            "play_style": profile.get("play_style", ""),
            "intro": profile.get("intro", ""),
            "store_id": profile.get("store_id", linked_store["id"] if linked_store else ""),
            "store_slug": profile.get("store_slug", linked_store["slug"] if linked_store else ""),
            "store_name": profile.get("store_name", linked_store["name"] if linked_store else ""),
            "managed_by": profile.get("managed_by", linked_store["owner_username"] if linked_store else ""),
            "badge": profile.get("badge", "店铺认证陪玩师" if linked_store else ""),
            "response_time": profile.get("response_time", ""),
            "status_text": profile.get("status_text", ""),
            "cover_theme": profile.get("cover_theme", linked_store["theme"] if linked_store else "graphite"),
            "persona_tags": tags,
            "avatar_path": profile.get("avatar_path", ""),
            "avatar_url": image_url(profile.get("avatar_path", "")),
            "cover_path": profile.get("cover_path", ""),
            "cover_url": image_url(profile.get("cover_path", "")),
        },
        "stats": {
            **stats,
            "completed_orders": display_completed_orders,
            "total_orders": display_total_orders,
            "avg_rating": display_avg_rating,
            "active_orders": display_active_orders,
            "completion_rate": display_completion_rate,
            "recommendation_score": recommendation_score,
        },
        "price_value": price_value,
        "avatar_text": user["username"][:1].upper(),
    }


def filter_and_rank_boosters(filters=None, limit=None):
    filters = filters or {}
    boosters = [
        build_booster_card(user)
        for user in all_users()
        if user["role"] == "booster" and not user.get("banned")
    ]

    game = (filters.get("game") or "").strip().lower()
    rank = (filters.get("rank") or "").strip().lower()
    availability = (filters.get("availability") or "").strip().lower()
    max_price = safe_float(filters.get("max_price"), default=0)
    sort_by = filters.get("sort") or "recommended"

    def matched(booster):
        profile = booster["profile"]
        if game and game not in profile.get("games", "").lower():
            return False
        if rank and rank not in profile.get("rank", "").lower():
            return False
        if availability and availability not in profile.get("available_time", "").lower():
            return False
        if max_price and safe_float(profile.get("price"), default=999999) > max_price:
            return False
        return True

    boosters = [booster for booster in boosters if matched(booster)]

    if sort_by == "price_asc":
        boosters.sort(key=lambda item: (item["price_value"], -item["stats"]["completed_orders"]))
    elif sort_by == "rating_desc":
        boosters.sort(key=lambda item: (-(item["stats"]["avg_rating"] or 0), item["price_value"]))
    else:
        boosters.sort(
            key=lambda item: (
                -item["stats"]["recommendation_score"],
                item["price_value"],
                -item["stats"]["completed_orders"],
            )
        )

    return boosters[:limit] if limit else boosters


def get_player_stats(username):
    orders = get_orders_for_player(username)
    completed_orders = [order for order in orders if order["status"] == "已完成"]
    complaint_orders = [order for order in orders if order["complaint_status"] in {"待处理", "处理中"}]
    pending_orders = [order for order in orders if order["status"] in {"待接单", "已接单", "待确认完成"}]
    total_spend = round(sum(safe_float(order["price"]) for order in completed_orders), 2)
    return {
        "total_orders": len(orders),
        "pending_orders": len(pending_orders),
        "completed_orders": len(completed_orders),
        "complaint_orders": len(complaint_orders),
        "total_spend": total_spend,
    }


def get_admin_stats():
    users = all_users()
    orders = get_all_orders()
    boosters = [user for user in users if user["role"] == "booster"]
    players = [user for user in users if user["role"] == "player"]
    merchants = [user for user in users if user["role"] == "merchant"]
    stores = get_all_stores()
    completed_orders = [order for order in orders if order["status"] == "已完成"]
    pending_complaints = [order for order in orders if order["complaint_status"] in {"待处理", "处理中"}]
    ratings = [parse_rating(order["rating"]) for order in completed_orders]
    ratings = [rating for rating in ratings if rating is not None]
    avg_rating = round(sum(ratings) / len(ratings), 1) if ratings else 0
    return {
        "users_count": len(users),
        "players_count": len(players),
        "boosters_count": len(boosters),
        "merchants_count": len(merchants),
        "stores_count": len(stores),
        "orders_count": len(orders),
        "completed_orders_count": len(completed_orders),
        "pending_complaints_count": len(pending_complaints),
        "avg_rating": avg_rating,
        "conversion_rate": round((len(completed_orders) / len(orders)) * 100, 1) if orders else 0,
    }


def recent_complaints(limit=5):
    complaints = [order for order in get_all_orders() if order["complaint"]]
    complaints.sort(key=lambda item: item["id"], reverse=True)
    return complaints[:limit]


def get_top_boosters(limit=5):
    return filter_and_rank_boosters({"sort": "recommended"}, limit=limit)


def get_featured_stores(limit=None):
    stores = get_all_stores(featured_only=True)
    if not stores:
        stores = get_all_stores()
    stores = [build_store_card(store) for store in stores]
    return stores[:limit] if limit else stores


def profile_completion(profile):
    required_keys = ["games", "rank", "price", "available_time", "play_style", "intro"]
    completed = sum(1 for key in required_keys if str(profile.get(key, "")).strip())
    return round((completed / len(required_keys)) * 100)


def has_order_relationship(user_a, user_b):
    if not user_a or not user_b:
        return False
    role_a = user_a["role"]
    role_b = user_b["role"]
    if {role_a, role_b} != {"player", "booster"}:
        return False
    if role_a == "player":
        player_name, booster_name = user_a["username"], user_b["username"]
    else:
        player_name, booster_name = user_b["username"], user_a["username"]
    row = execute_query(
        f"""
        SELECT * FROM orders
        WHERE player = {placeholder()} AND booster = {placeholder()}
        ORDER BY id DESC
        """,
        (player_name, booster_name),
        fetchone=True,
    )
    return row is not None


def build_order_payload(player_username, booster_username, booster_profile, source):
    return {
        "player": player_username,
        "booster": booster_username,
        "game": source.get("game", "").strip(),
        "detail": source.get("detail", "").strip(),
        "service_type": source.get("service_type", "").strip(),
        "target_rank": source.get("target_rank", "").strip(),
        "duration": source.get("duration", "").strip(),
        "preferred_time": source.get("preferred_time", "").strip(),
        "price": str(booster_profile.get("price", "")).strip(),
    }


def create_order_notifications(order, sender=None):
    notify_user(
        order["booster"],
        f"你收到来自 {order['player']} 的新订单，游戏：{order['game']}，请尽快处理。",
        sender=sender or order["player"],
    )
    notify_user(
        order["player"],
        f"订单 #{order['id']} 已创建，当前状态：{order['status']}，你可以在“我的订单”中查看进展。",
        sender=sender or SYSTEM_USERNAME,
    )
    notify_merchant_for_order(
        order,
        f"店铺收到新订单：#{order['id']}，玩家 {order['player']} 下单给 {order['booster']}。",
        sender=sender or order["player"],
    )


def migrate_json_to_db():
    if os.path.exists(USER_FILE):
        try:
            with open(USER_FILE, "r", encoding="utf-8") as file:
                users = json.load(file)
            for username, user in users.items():
                if username.lower() in RESERVED_USERNAMES:
                    continue
                if get_user(username) is None:
                    add_user(
                        username,
                        user.get("password", "123456"),
                        user.get("role", "player"),
                        user.get("banned", False),
                        user.get("profile", {}),
                    )
        except Exception as exc:
            print(f"[DEBUG] Failed to migrate users.json: {exc}", file=sys.stderr)

    if os.path.exists(ORDER_FILE):
        try:
            with open(ORDER_FILE, "r", encoding="utf-8") as file:
                orders = json.load(file)
            for order in orders:
                if get_matching_legacy_order(order):
                    continue
                add_order(
                    {
                        "player": order.get("player", ""),
                        "booster": order.get("booster", ""),
                        "game": order.get("game", ""),
                        "detail": order.get("detail", ""),
                        "status": order.get("status", "已完成"),
                        "price": order.get("price", ""),
                        "rating": order.get("rating", ""),
                        "comment": order.get("comment", ""),
                        "complaint": order.get("complaint", ""),
                        "complaint_status": "待处理" if order.get("complaint") else "无投诉",
                        "payment_status": "模拟支付",
                        "created_at": now_text(),
                    }
                )
        except Exception as exc:
            print(f"[DEBUG] Failed to migrate orders.json: {exc}", file=sys.stderr)


def seed_showcase_boosters():
    for booster in SEED_BOOSTERS:
        username = booster["username"]
        existing_user = get_user(username)
        store = None
        managed_by = booster["profile"].get("managed_by")
        if managed_by:
            store = get_store_by_owner(managed_by)
        if existing_user is None:
            profile = dict(booster["profile"])
            if store:
                profile["store_id"] = store["id"]
                profile["store_name"] = store["name"]
                profile["managed_by"] = store["owner_username"]
                profile["cover_theme"] = profile.get("cover_theme") or store["theme"]
            add_user(username, booster["password"], booster["role"], profile=profile)
            continue
        if existing_user["role"] != "booster":
            continue
        merged_profile = dict(existing_user.get("profile", {}))
        changed = False
        for key, value in booster["profile"].items():
            if not str(merged_profile.get(key, "")).strip():
                merged_profile[key] = value
                changed = True
        if store:
            for key, value in {
                "store_id": store["id"],
                "store_name": store["name"],
                "managed_by": store["owner_username"],
            }.items():
                if str(merged_profile.get(key, "")).strip() != str(value):
                    merged_profile[key] = value
                    changed = True
            if not str(merged_profile.get("cover_theme", "")).strip():
                merged_profile["cover_theme"] = store["theme"]
                changed = True
        if changed:
            update_user(username, {"profile": merged_profile})


def seed_merchants_and_stores():
    for merchant in SEED_MERCHANTS:
        existing_user = get_user(merchant["username"])
        merchant_profile = {"display_name": merchant["display_name"]}
        if existing_user is None:
            add_user(merchant["username"], merchant["password"], "merchant", profile=merchant_profile)
            continue
        if existing_user["role"] != "merchant":
            continue
        merged_profile = dict(existing_user.get("profile", {}))
        changed = False
        for key, value in merchant_profile.items():
            if not str(merged_profile.get(key, "")).strip():
                merged_profile[key] = value
                changed = True
        if changed:
            update_user(merchant["username"], {"profile": merged_profile})

    for store_seed in SHOWCASE_STORES:
        owner_username = store_seed["owner_username"]
        if not get_user(owner_username):
            continue
        payload = {
            "owner_username": owner_username,
            "name": store_seed["name"],
            "slug": unique_store_slug(store_seed.get("slug") or store_seed["name"]),
            "tagline": store_seed.get("headline", ""),
            "description": store_seed.get("description", ""),
            "games": ",".join(store_seed.get("games", [])),
            "city": store_seed.get("city", "线上接单"),
            "min_price": "".join(char for char in str(store_seed.get("price_text", "")) if char.isdigit() or char == "."),
            "theme": store_seed.get("theme", "graphite"),
            "badge": store_seed.get("badge", "认证店铺"),
            "contact_note": store_seed.get("contact_note", "在线客服 / 快速派单"),
            "is_featured": True,
            "updated_at": now_text(),
        }
        existing_store = get_store_by_owner(owner_username)
        if existing_store is None:
            payload["created_at"] = now_text()
            add_store(payload)
            continue
        fields = {"is_featured": True, "updated_at": now_text()}
        for key in [
            "name",
            "slug",
            "tagline",
            "description",
            "games",
            "city",
            "min_price",
            "theme",
            "badge",
            "contact_note",
        ]:
            if not str(existing_store.get(key, "")).strip():
                fields[key] = payload[key]
        if len(fields) > 2:
            update_store(existing_store["id"], fields)


def sync_store_boosters(store):
    if not store:
        return
    for booster in get_store_boosters(owner_username=store["owner_username"]):
        user = get_user(booster["username"])
        if not user:
            continue
        profile = dict(user.get("profile", {}))
        changed = False
        sync_fields = {
            "store_id": store["id"],
            "store_name": store["name"],
            "managed_by": store["owner_username"],
        }
        for key, value in sync_fields.items():
            if str(profile.get(key, "")).strip() != str(value):
                profile[key] = value
                changed = True
        if not str(profile.get("cover_theme", "")).strip():
            profile["cover_theme"] = store["theme"]
            changed = True
        if changed:
            update_user(user["username"], {"profile": profile})


def merchant_owner_for_booster(booster_username):
    booster_user = get_user(booster_username)
    if not booster_user or booster_user["role"] != "booster":
        return ""
    profile = booster_user.get("profile", {})
    owner_username = profile.get("managed_by", "")
    if owner_username:
        owner_user = get_user(owner_username)
        if owner_user and owner_user["role"] == "merchant":
            return owner_username
    linked_store = get_store_for_profile(profile)
    if linked_store:
        owner_user = get_user(linked_store["owner_username"])
        if owner_user and owner_user["role"] == "merchant":
            return linked_store["owner_username"]
    return ""


def notify_merchant_for_booster(booster_username, message, sender=None):
    owner_username = merchant_owner_for_booster(booster_username)
    if owner_username:
        notify_user(owner_username, message, sender=sender)


def notify_merchant_for_order(order, message, sender=None):
    if order:
        notify_merchant_for_booster(order["booster"], message, sender=sender)


@app.route("/")
def home():
    featured_boosters = get_top_boosters(limit=6)
    featured_stores = get_featured_stores(limit=4)
    stats = get_admin_stats()
    return render_template(
        "home.html",
        featured_boosters=featured_boosters,
        showcase_stores=featured_stores,
        discovery_games=DISCOVERY_GAMES,
        discovery_tags=DISCOVERY_FILTER_TAGS,
        stats=stats,
    )


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("pwd", "").strip()
        role = request.form.get("role", "").strip()
        admin_password = request.form.get("admin_register_password", "").strip()

        if not username or not password or role not in {"player", "booster", "merchant", "admin"}:
            flash("请输入有效的用户名、密码和身份。", "warning")
            return redirect(url_for("register"))
        if username.lower() in RESERVED_USERNAMES:
            flash("该用户名已被系统保留，请换一个。", "warning")
            return redirect(url_for("register"))
        if get_user(username):
            flash("用户名已存在。", "warning")
            return redirect(url_for("register"))
        if role == "admin":
            if not ADMIN_REGISTER_PASSWORD:
                flash("当前未启用管理员前台注册。", "warning")
                return redirect(url_for("register"))
            if admin_password != ADMIN_REGISTER_PASSWORD:
                flash("管理员创建口令错误。", "danger")
                return redirect(url_for("register"))

        add_user(username, password, role, profile={"display_name": username} if role == "merchant" else {})
        flash("注册成功，请登录。", "success")
        return redirect(url_for("login"))
    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("pwd", "").strip()
        user = get_user(username)
        if not user:
            flash("用户名或密码错误。", "danger")
            return redirect(url_for("login"))
        stored_password = user.get("password", "")
        password_ok = False
        if password_is_hashed(stored_password):
            password_ok = check_password_hash(stored_password, password)
        else:
            password_ok = stored_password == password
            if password_ok:
                update_user(username, {"password": password})
                user = get_user(username)

        if not password_ok:
            flash("用户名或密码错误。", "danger")
            return redirect(url_for("login"))
        if user.get("banned"):
            flash("账号已被封禁。", "danger")
            return redirect(url_for("login"))

        session["username"] = user["username"]
        session["role"] = user["role"]
        flash("登录成功。", "success")
        return redirect_to_dashboard()
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("你已退出登录。", "info")
    return redirect(url_for("home"))


@app.route("/player")
@role_required("player")
def player_home():
    username = session["username"]
    orders = get_orders_for_player(username)
    stats = get_player_stats(username)
    recommended_boosters = get_top_boosters(limit=3)
    notifications = get_notifications_for_user(username, limit=4)
    return render_template(
        "player_dashboard.html",
        stats=stats,
        orders=orders[:4],
        recommended_boosters=recommended_boosters,
        notifications=notifications,
    )


@app.route("/boosters")
def boosters_list():
    filters = {
        "game": request.args.get("game", ""),
        "rank": request.args.get("rank", ""),
        "max_price": request.args.get("max_price", ""),
        "availability": request.args.get("availability", ""),
        "sort": request.args.get("sort", "recommended"),
    }
    boosters = filter_and_rank_boosters(filters=filters)
    return render_template(
        "boosters_list.html",
        boosters=boosters,
        filters=filters,
        showcase_stores=get_featured_stores(limit=4),
        discovery_games=DISCOVERY_GAMES,
        discovery_tags=DISCOVERY_FILTER_TAGS,
    )


@app.route("/order/<booster>", methods=["GET", "POST"])
@role_required("player")
def create_order(booster):
    player_username = session["username"]
    booster_user = get_user(booster)
    if not booster_user or booster_user["role"] != "booster" or booster_user.get("banned"):
        flash("该陪玩师当前不可下单。", "warning")
        return redirect(url_for("boosters_list"))

    booster_profile = booster_user.get("profile", {})
    if request.method == "POST":
        order_payload = build_order_payload(player_username, booster, booster_profile, request.form)
        if not order_payload["game"] or not order_payload["detail"] or not order_payload["service_type"]:
            flash("请补全游戏、服务类型和需求描述。", "warning")
            return redirect(url_for("create_order", booster=booster))
        if not order_payload["price"]:
            flash("该陪玩师尚未配置价格，暂时不能下单。", "warning")
            return redirect(url_for("create_order", booster=booster))

        if not stripe_is_configured():
            order_payload.update(
                {
                    "status": "待接单",
                    "payment_status": "模拟支付",
                    "created_at": now_text(),
                }
            )
            add_order(order_payload)
            created_order = get_orders_for_player(player_username)[0]
            create_order_notifications(created_order, sender=player_username)
            flash("已使用演示支付创建订单，当前状态为“待接单”。", "success")
            return redirect(url_for("player_orders"))

        try:
            checkout_session = stripe.checkout.Session.create(
                payment_method_types=["card"],
                line_items=[
                    {
                        "price_data": {
                            "currency": "usd",
                            "product_data": {
                                "name": f"GameBuddy - {order_payload['service_type']}",
                            },
                            "unit_amount": int(safe_float(order_payload["price"]) * 100),
                        },
                        "quantity": 1,
                    }
                ],
                mode="payment",
                success_url=url_for("payment_success", _external=True) + "?session_id={CHECKOUT_SESSION_ID}",
                cancel_url=url_for("payment_cancel", booster=booster, _external=True),
                metadata={key: str(value) for key, value in order_payload.items()},
            )
            flash("正在跳转到 Stripe 支付页面。", "info")
            return redirect(checkout_session.url)
        except Exception as exc:
            flash(f"创建支付会话失败：{exc}", "danger")
            return redirect(url_for("create_order", booster=booster))

    return render_template(
        "create_order.html",
        booster=booster,
        profile=booster_profile,
        service_type_options=SERVICE_TYPE_OPTIONS,
    )


@app.route("/player/orders", methods=["GET", "POST"])
@role_required("player")
def player_orders():
    username = session["username"]
    if request.method == "POST":
        order_id = safe_int(request.form.get("order_id"), default=-1)
        action = request.form.get("action", "").strip()
        order = get_order(order_id)
        if not order or order["player"] != username:
            flash("订单不存在或无权操作。", "warning")
            return redirect(url_for("player_orders"))

        if action == "confirm_complete":
            if order["status"] != "待确认完成":
                flash("当前订单还不能确认完成。", "warning")
            else:
                update_order(order_id, {"status": "已完成"})
                notify_user(order["booster"], f"订单 #{order_id} 已由玩家确认完成。", sender=username)
                notify_merchant_for_order(order, f"订单 #{order_id} 已由玩家确认完成，可计入店铺完结订单。", sender=username)
                flash("订单已确认完成。", "success")

        elif action == "rate":
            rating = request.form.get("rating", "").strip()
            comment = request.form.get("comment", "").strip()
            if order["status"] != "已完成":
                flash("只有已完成订单才能评价。", "warning")
            elif order.get("rating"):
                flash("该订单已经评价过了。", "warning")
            elif rating not in {"1", "2", "3", "4", "5"}:
                flash("请选择 1-5 星评分。", "warning")
            else:
                update_order(order_id, {"rating": rating, "comment": comment})
                notify_user(order["booster"], f"订单 #{order_id} 收到新的 {rating} 星评价。", sender=username)
                notify_merchant_for_order(order, f"店内订单 #{order_id} 收到新的 {rating} 星评价。", sender=username)
                flash("评价提交成功。", "success")

        elif action == "complain":
            complaint = request.form.get("complaint", "").strip()
            if not complaint:
                flash("投诉内容不能为空。", "warning")
            elif order.get("complaint"):
                flash("该订单已经提交过投诉。", "warning")
            else:
                update_order(
                    order_id,
                    {
                        "complaint": complaint,
                        "complaint_status": "待处理",
                    },
                )
                notify_user(order["booster"], f"订单 #{order_id} 已被玩家提交投诉，请留意处理结果。", sender=username)
                notify_merchant_for_order(order, f"店内订单 #{order_id} 收到投诉，请尽快介入处理。", sender=username)
                notify_admins(
                    f"新的投诉待处理：订单 #{order_id}，玩家 {order['player']} -> 陪玩师 {order['booster']}。",
                    sender=username,
                )
                flash("投诉已提交，管理员会尽快处理。", "success")

        elif action == "cancel":
            if order["status"] != "待接单":
                flash("只有待接单订单才能取消。", "warning")
            else:
                payment_status = order["payment_status"]
                if payment_status in {"已支付", "模拟支付"}:
                    payment_status = "待退款"
                update_order(order_id, {"status": "已取消", "payment_status": payment_status})
                notify_user(order["booster"], f"订单 #{order_id} 已被玩家取消。", sender=username)
                notify_merchant_for_order(order, f"店内订单 #{order_id} 已被玩家取消。", sender=username)
                flash("订单已取消。", "success")

        return redirect(url_for("player_orders"))

    orders = get_orders_for_player(username)
    return render_template("player_orders.html", orders=orders)


@app.route("/booster")
@role_required("booster")
def booster_home():
    username = session["username"]
    user = get_user(username)
    orders = get_orders_for_booster(username)
    stats = booster_order_stats(username)
    notifications = get_notifications_for_user(username, limit=4)
    return render_template(
        "booster_dashboard.html",
        profile=user.get("profile", {}),
        stats=stats,
        orders=orders[:4],
        completion=profile_completion(user.get("profile", {})),
        notifications=notifications,
    )


@app.route("/booster/orders", methods=["GET", "POST"])
@role_required("booster")
def booster_orders():
    username = session["username"]
    if request.method == "POST":
        order_id = safe_int(request.form.get("order_id"), default=-1)
        action = request.form.get("action", "").strip()
        order = get_order(order_id)
        if not order or order["booster"] != username:
            flash("订单不存在或无权操作。", "warning")
            return redirect(url_for("booster_orders"))

        if action == "accept":
            if order["status"] != "待接单":
                flash("当前订单不能接单。", "warning")
            else:
                update_order(order_id, {"status": "已接单"})
                notify_user(order["player"], f"陪玩师已接单，订单 #{order_id} 正在服务中。", sender=username)
                notify_merchant_for_order(order, f"店内订单 #{order_id} 已被陪玩师接单。", sender=username)
                flash("接单成功。", "success")

        elif action == "reject":
            if order["status"] != "待接单":
                flash("当前订单不能拒单。", "warning")
            else:
                update_order(order_id, {"status": "已拒单", "payment_status": "待退款"})
                notify_user(order["player"], f"订单 #{order_id} 被陪玩师拒绝，已进入退款处理。", sender=username)
                notify_merchant_for_order(order, f"店内订单 #{order_id} 已被陪玩师拒单，请尽快跟进退款。", sender=username)
                flash("订单已拒绝，玩家会看到退款提示。", "info")

        elif action == "finish":
            if order["status"] != "已接单":
                flash("当前订单不能标记完成。", "warning")
            else:
                update_order(order_id, {"status": "待确认完成"})
                notify_user(order["player"], f"订单 #{order_id} 已完成服务，请确认并评价。", sender=username)
                notify_merchant_for_order(order, f"店内订单 #{order_id} 已进入待确认完成状态。", sender=username)
                flash("已通知玩家确认完成。", "success")

        return redirect(url_for("booster_orders"))

    orders = get_orders_for_booster(username)
    return render_template("booster_orders.html", orders=orders)


@app.route("/booster/profile", methods=["GET", "POST"])
@role_required("booster")
def booster_profile():
    username = session["username"]
    user = get_user(username)
    profile = user.get("profile", {}) if user else {}
    if request.method == "POST":
        updated_profile = dict(profile)
        updated_profile.update(
            {
                "games": request.form.get("games", "").strip(),
                "rank": request.form.get("rank", "").strip(),
                "price": request.form.get("price", "").strip(),
                "available_time": request.form.get("available_time", "").strip(),
                "play_style": request.form.get("play_style", "").strip(),
                "intro": request.form.get("intro", "").strip(),
            }
        )
        update_user(username, {"profile": updated_profile})
        flash("资料已保存。", "success")
        return redirect(url_for("booster_profile"))
    return render_template("booster_profile.html", profile=profile, completion=profile_completion(profile))


@app.route("/merchant")
@role_required("merchant")
def merchant_home():
    username = session["username"]
    stats = get_merchant_stats(username)
    store = build_store_card(stats["store"]) if stats["store"] else None
    boosters = get_store_boosters(owner_username=username)
    orders = get_merchant_orders(username)
    notifications = get_notifications_for_user(username, limit=6)
    return render_template(
        "merchant_dashboard.html",
        stats=stats,
        store=store,
        boosters=boosters[:6],
        orders=orders[:6],
        notifications=notifications,
    )


@app.route("/merchant/store", methods=["GET", "POST"])
@role_required("merchant")
def merchant_store():
    username = session["username"]
    store = get_store_by_owner(username)
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        if not name:
            flash("店铺名称不能为空。", "warning")
            return redirect(url_for("merchant_store"))

        try:
            fields = {
                "name": name,
                "slug": unique_store_slug(request.form.get("slug", "").strip() or name, exclude_store_id=store["id"] if store else None),
                "tagline": request.form.get("tagline", "").strip(),
                "description": request.form.get("description", "").strip(),
                "games": request.form.get("games", "").strip(),
                "city": request.form.get("city", "").strip(),
                "min_price": request.form.get("min_price", "").strip(),
                "theme": request.form.get("theme", "graphite").strip() or "graphite",
                "badge": request.form.get("badge", "").strip() or "认证店铺",
                "contact_note": request.form.get("contact_note", "").strip(),
                "updated_at": now_text(),
            }
            logo = request.files.get("logo")
            cover = request.files.get("cover")
            if logo and logo.filename:
                fields["logo_path"] = save_uploaded_image(logo, "uploads", "stores", "logo", prefix=f"store_logo_{username}")
            if cover and cover.filename:
                fields["cover_path"] = save_uploaded_image(cover, "uploads", "stores", "cover", prefix=f"store_cover_{username}")
        except ValueError as exc:
            flash(str(exc), "warning")
            return redirect(url_for("merchant_store"))

        if store is None:
            add_store(
                {
                    "owner_username": username,
                    "created_at": now_text(),
                    "is_featured": False,
                    **fields,
                }
            )
            store = get_store_by_owner(username)
            flash("店铺资料已创建。", "success")
        else:
            update_store(store["id"], fields)
            store = get_store(store["id"])
            flash("店铺资料已更新。", "success")

        sync_store_boosters(store)
        return redirect(url_for("merchant_store"))

    store = build_store_card(store) if store else None
    return render_template("merchant_store.html", store=store, theme_options=STORE_THEME_OPTIONS)


@app.route("/merchant/talents", methods=["GET", "POST"])
@role_required("merchant")
def merchant_talents():
    username = session["username"]
    store = get_store_by_owner(username)
    if not store:
        flash("请先完善店铺资料，再创建店内陪玩师。", "warning")
        return redirect(url_for("merchant_store"))

    edit_username = request.args.get("edit", "").strip()
    editing_user = get_user(edit_username) if edit_username else None
    if editing_user:
        editing_profile = editing_user.get("profile", {})
        if editing_user["role"] != "booster" or editing_profile.get("managed_by") != username:
            editing_user = None

    if request.method == "POST":
        original_username = request.form.get("original_username", "").strip()
        existing_user = get_user(original_username) if original_username else None

        if existing_user:
            if existing_user["role"] != "booster" or existing_user.get("profile", {}).get("managed_by") != username:
                flash("该陪玩师不属于你的店铺。", "warning")
                return redirect(url_for("merchant_talents"))
            target_username = existing_user["username"]
        else:
            target_username = request.form.get("username", "").strip()
            password = request.form.get("password", "").strip()
            if not target_username or not password:
                flash("创建新陪玩师时需要填写用户名和密码。", "warning")
                return redirect(url_for("merchant_talents"))
            if target_username.lower() in RESERVED_USERNAMES:
                flash("该用户名不可用。", "warning")
                return redirect(url_for("merchant_talents"))
            if get_user(target_username):
                flash("用户名已存在，请换一个。", "warning")
                return redirect(url_for("merchant_talents"))
            add_user(target_username, password, "booster", profile={})
            existing_user = get_user(target_username)

        profile = dict(existing_user.get("profile", {}))
        profile.update(
            {
                "games": request.form.get("games", "").strip(),
                "rank": request.form.get("rank", "").strip(),
                "price": request.form.get("price", "").strip(),
                "available_time": request.form.get("available_time", "").strip(),
                "play_style": request.form.get("play_style", "").strip(),
                "intro": request.form.get("intro", "").strip(),
                "badge": request.form.get("badge", "").strip() or "店铺签约陪玩师",
                "response_time": request.form.get("response_time", "").strip(),
                "status_text": request.form.get("status_text", "").strip(),
                "cover_theme": request.form.get("cover_theme", "").strip() or store["theme"] or "graphite",
                "persona_tags": request.form.get("persona_tags", "").strip(),
                "store_id": store["id"],
                "store_name": store["name"],
                "managed_by": username,
            }
        )

        try:
            avatar = request.files.get("avatar")
            cover = request.files.get("cover")
            if avatar and avatar.filename:
                profile["avatar_path"] = save_uploaded_image(avatar, "uploads", "boosters", "avatar", prefix=f"avatar_{target_username}")
            if cover and cover.filename:
                profile["cover_path"] = save_uploaded_image(cover, "uploads", "boosters", "cover", prefix=f"cover_{target_username}")
        except ValueError as exc:
            flash(str(exc), "warning")
            return redirect(url_for("merchant_talents", edit=target_username if original_username else ""))

        update_fields = {"profile": profile}
        updated_password = request.form.get("password", "").strip()
        if original_username and updated_password:
            update_fields["password"] = updated_password
        update_user(target_username, update_fields)
        flash("店内陪玩师资料已保存。", "success")
        return redirect(url_for("merchant_talents", edit=target_username))

    boosters = get_store_boosters(owner_username=username)
    return render_template(
        "merchant_talents.html",
        store=build_store_card(store),
        boosters=boosters,
        editing_user=editing_user,
        editing_profile=editing_user.get("profile", {}) if editing_user else {},
        theme_options=STORE_THEME_OPTIONS,
    )


@app.route("/store/<store_slug>")
def store_detail(store_slug):
    store = get_store_by_slug(store_slug)
    if not store:
        flash("店铺不存在或已下线。", "warning")
        return redirect(url_for("home"))
    store = build_store_card(store)
    recommended_boosters = [
        booster for booster in get_top_boosters(limit=10) if booster["username"] not in {item["username"] for item in store["boosters"]}
    ][:3]
    return render_template("store_detail.html", store=store, boosters=store["boosters"], recommended_boosters=recommended_boosters)


@app.route("/admin")
@role_required("admin")
def admin_home():
    stats = get_admin_stats()
    top_boosters = get_top_boosters(limit=5)
    complaints = recent_complaints(limit=5)
    recent_orders = get_all_orders()[:6]
    return render_template(
        "admin_dashboard.html",
        stats=stats,
        top_boosters=top_boosters,
        complaints=complaints,
        recent_orders=recent_orders,
    )


@app.route("/admin/users", methods=["GET", "POST"])
@role_required("admin")
def admin_users():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        action = request.form.get("action", "").strip()
        user = get_user(username)

        if not user or user["username"] == SYSTEM_USERNAME:
            flash("用户不存在。", "warning")
            return redirect(url_for("admin_users"))
        if user["role"] == "admin":
            flash("不能操作管理员账号。", "warning")
            return redirect(url_for("admin_users"))

        if action == "ban":
            update_user(username, {"banned": True})
            notify_user(username, "你的账号已被管理员封禁，如有疑问请联系平台。", sender=session["username"])
            flash("用户已封禁。", "success")
        elif action == "unban":
            update_user(username, {"banned": False})
            notify_user(username, "你的账号已被管理员解封，可以重新使用平台。", sender=session["username"])
            flash("用户已解封。", "success")
        elif action == "reset_password":
            new_password = request.form.get("new_password", "").strip()
            if not new_password:
                flash("新密码不能为空。", "warning")
            else:
                update_user(username, {"password": new_password})
                notify_user(username, "管理员已为你重置密码，请尽快重新登录并修改。", sender=session["username"])
                flash("密码已重置。", "success")
        elif action == "delete":
            delete_user(username)
            flash("账号及相关订单消息已删除。", "success")
        else:
            flash("无效操作。", "warning")

        return redirect(url_for("admin_users"))

    users = all_users()
    return render_template("admin_users.html", users=users)


@app.route("/admin/orders", methods=["GET", "POST"])
@role_required("admin")
def admin_orders():
    if request.method == "POST":
        order_id = safe_int(request.form.get("order_id"), default=-1)
        action = request.form.get("action", "").strip()
        order = get_order(order_id)
        if not order:
            flash("订单不存在。", "warning")
            return redirect(url_for("admin_orders"))

        if action == "handle_complaint":
            complaint_status = request.form.get("complaint_status", "处理中").strip()
            complaint_reply = request.form.get("complaint_reply", "").strip()
            admin_note = request.form.get("admin_note", "").strip()
            fields = {
                "complaint_status": complaint_status,
                "complaint_reply": complaint_reply,
                "admin_note": admin_note,
            }
            if complaint_status == "已退款":
                fields["status"] = "已退款"
                fields["payment_status"] = "已退款"
            update_order(order_id, fields)
            notify_merchant_for_order(order, f"订单 #{order_id} 的投诉状态已更新为“{complaint_status}”。", sender=session["username"])
            notify_user(
                order["player"],
                f"订单 #{order_id} 的投诉状态已更新为“{complaint_status}”。{complaint_reply}",
                sender=session["username"],
            )
            notify_user(
                order["booster"],
                f"订单 #{order_id} 的投诉状态已更新为“{complaint_status}”。{complaint_reply}",
                sender=session["username"],
            )
            flash("投诉处理结果已更新。", "success")

        elif action == "mark_refunded":
            update_order(order_id, {"status": "已退款", "payment_status": "已退款", "complaint_status": "已退款"})
            notify_merchant_for_order(order, f"店内订单 #{order_id} 已被管理员标记为退款。", sender=session["username"])
            notify_user(order["player"], f"订单 #{order_id} 已由管理员标记为退款。", sender=session["username"])
            notify_user(order["booster"], f"订单 #{order_id} 已由管理员标记为退款。", sender=session["username"])
            flash("订单已标记退款。", "success")

        return redirect(url_for("admin_orders"))

    keyword = request.args.get("keyword", "").strip().lower()
    status_filter = request.args.get("status", "").strip()
    complaint_filter = request.args.get("complaint", "").strip()

    orders = get_all_orders()
    if keyword:
        orders = [
            order
            for order in orders
            if keyword in order["player"].lower()
            or keyword in order["booster"].lower()
            or keyword in order["game"].lower()
        ]
    if status_filter:
        orders = [order for order in orders if order["status"] == status_filter]
    if complaint_filter:
        orders = [order for order in orders if order["complaint_status"] == complaint_filter]

    filters = {"keyword": request.args.get("keyword", ""), "status": status_filter, "complaint": complaint_filter}
    return render_template(
        "admin_orders.html",
        orders=orders,
        filters=filters,
        order_status_options=ORDER_STATUS_OPTIONS,
        complaint_status_options=COMPLAINT_STATUS_OPTIONS,
    )


@app.route("/admin/send_notification", methods=["GET", "POST"])
@role_required("admin")
def admin_send_notification():
    if request.method == "POST":
        receiver = request.form.get("receiver", "").strip()
        message = request.form.get("message", "").strip()
        if not receiver or not message:
            flash("接收者和消息内容不能为空。", "warning")
            return redirect(url_for("admin_send_notification"))
        if not get_user(receiver):
            flash("接收者不存在。", "warning")
            return redirect(url_for("admin_send_notification"))
        notify_user(receiver, message, sender=session["username"])
        flash("通知已发送。", "success")
        return redirect(url_for("admin_send_notification"))
    users = all_users()
    return render_template("admin_send_notification.html", users=users)


def conversation_summaries(username, role):
    if role == "player":
        related_orders = get_orders_for_player(username)
        partner_role = "booster"
        partner_key = "booster"
    else:
        related_orders = get_orders_for_booster(username)
        partner_role = "player"
        partner_key = "player"

    partner_names = []
    for order in related_orders:
        partner_name = order[partner_key]
        if partner_name not in partner_names:
            partner_names.append(partner_name)

    summaries = []
    for partner_name in partner_names:
        messages = get_messages_between(username, partner_name)
        last_message = messages[-1] if messages else None
        partner_user = get_user(partner_name)
        if partner_user and partner_user["role"] == partner_role:
            summaries.append(
                {
                    "partner": partner_name,
                    "last_message": last_message["message"] if last_message else "暂时还没有聊天记录",
                    "timestamp": last_message["timestamp"] if last_message else "未开始会话",
                }
            )
    return summaries


@app.route("/player/chats")
@role_required("player")
def player_chats():
    username = session["username"]
    chats = conversation_summaries(username, "player")
    notifications = get_notifications_for_user(username, limit=8)
    return render_template("player_chats.html", chats=chats, notifications=notifications)


@app.route("/booster/chats")
@role_required("booster")
def booster_chats():
    username = session["username"]
    chats = conversation_summaries(username, "booster")
    notifications = get_notifications_for_user(username, limit=8)
    return render_template("booster_chats.html", chats=chats, notifications=notifications)


@app.route("/chat/<partner>")
@role_required("player", "booster")
def chat(partner):
    username = session["username"]
    role = session["role"]
    current_user = get_user(username)
    partner_user = get_user(partner)
    if not partner_user:
        flash("用户不存在。", "warning")
        return redirect_to_dashboard()
    if not has_order_relationship(current_user, partner_user):
        flash("只有建立订单关系后才能聊天。", "warning")
        return redirect_to_dashboard()

    messages = get_messages_between(username, partner)
    notifications = get_notifications_for_user(username, limit=6)
    chats = conversation_summaries(username, role)
    return render_template("chat.html", partner=partner, messages=messages, notifications=notifications, chats=chats)


@app.route("/send_message", methods=["POST"])
@role_required("player", "booster")
def send_message():
    sender = session["username"]
    receiver = request.form.get("receiver", "").strip()
    message = request.form.get("message", "").strip()
    sender_user = get_user(sender)
    receiver_user = get_user(receiver)
    if not receiver_user:
        flash("接收者不存在。", "warning")
        return redirect_to_dashboard()
    if not message:
        flash("消息不能为空。", "warning")
        return redirect(url_for("chat", partner=receiver))
    if not has_order_relationship(sender_user, receiver_user):
        flash("你们之间还没有可聊天的订单关系。", "warning")
        return redirect_to_dashboard()

    add_message(sender, receiver, message, "chat")
    return redirect(url_for("chat", partner=receiver))


@app.route("/create-checkout-session", methods=["POST"])
@role_required("player")
def create_checkout_session():
    if not stripe_is_configured():
        return {"error": "Stripe 未配置，当前建议直接使用演示支付流程。"}, 400
    try:
        data = request.get_json(force=True)
        checkout_session = stripe.checkout.Session.create(
            payment_method_types=["card"],
            line_items=[
                {
                    "price_data": {
                        "currency": "usd",
                        "product_data": {"name": data["product_name"]},
                        "unit_amount": int(float(data["amount"]) * 100),
                    },
                    "quantity": 1,
                }
            ],
            mode="payment",
            success_url=url_for("payment_success", _external=True) + "?session_id={CHECKOUT_SESSION_ID}",
            cancel_url=url_for("payment_cancel", _external=True),
            metadata=data.get("metadata", {}),
        )
        return {"checkout_url": checkout_session.url}, 200
    except Exception as exc:
        return {"error": str(exc)}, 400


@app.route("/payment-success")
@role_required("player")
def payment_success():
    session_id = request.args.get("session_id", "").strip()
    if not session_id:
        flash("支付会话无效。", "warning")
        return redirect(url_for("player_orders"))

    if get_order_by_payment_session_id(session_id):
        flash("该支付已处理完成。", "info")
        return redirect(url_for("player_orders"))

    try:
        checkout_session = stripe.checkout.Session.retrieve(session_id)
        if checkout_session.get("payment_status") != "paid":
            flash("支付尚未完成。", "warning")
            return redirect(url_for("player_orders"))
        metadata = checkout_session.get("metadata") or {}
        order_payload = {
            "player": metadata.get("player", session["username"]),
            "booster": metadata.get("booster", ""),
            "game": metadata.get("game", ""),
            "detail": metadata.get("detail", ""),
            "service_type": metadata.get("service_type", ""),
            "target_rank": metadata.get("target_rank", ""),
            "duration": metadata.get("duration", ""),
            "preferred_time": metadata.get("preferred_time", ""),
            "price": metadata.get("price", ""),
            "status": "待接单",
            "payment_status": "已支付",
            "payment_session_id": session_id,
            "created_at": now_text(),
        }
        add_order(order_payload)
        created_order = get_order_by_payment_session_id(session_id)
        if created_order:
            create_order_notifications(created_order, sender=created_order["player"])
        flash("支付成功，订单已创建。", "success")
    except Exception as exc:
        flash(f"支付验证失败：{exc}", "danger")

    return redirect(url_for("player_orders"))


@app.route("/payment-cancel")
@role_required("player")
def payment_cancel():
    booster = request.args.get("booster", "").strip()
    flash("支付已取消，你可以继续修改需求后重新下单。", "info")
    if booster:
        return redirect(url_for("create_order", booster=booster))
    return redirect(url_for("boosters_list"))


with app.app_context():
    init_db()
    ensure_upload_dirs()
    ensure_system_user()
    migrate_json_to_db()
    seed_merchants_and_stores()
    seed_showcase_boosters()
    for seeded_store in get_all_stores():
        sync_store_boosters(seeded_store)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)

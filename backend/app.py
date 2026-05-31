"""
Food Ingredient Health Analyzer - Backend API (v2)
Adds: SQLite via Flask-SQLAlchemy, user auth via Flask-Login,
      history tracking, and a daily health score endpoint.
"""

from flask import Flask, request, jsonify, send_from_directory
from flask_sqlalchemy import SQLAlchemy
from flask_login import (
    LoginManager, UserMixin, login_user, logout_user,
    login_required, current_user
)
from werkzeug.security import generate_password_hash, check_password_hash
import pandas as pd
import re
import os
import unicodedata
from datetime import date, datetime
from dotenv import load_dotenv
from gemini_utils import call_gemini, call_gemini_json

load_dotenv()

# ─────────────────────────────────────────────
# App setup
# ─────────────────────────────────────────────
app = Flask(__name__, static_folder="../frontend")
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-change-in-prod")
os.makedirs(app.instance_path, exist_ok=True)
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + os.path.join(app.instance_path, "food_analyzer.db")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_HTTPONLY"] = True

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = "index"


@login_manager.unauthorized_handler
def unauthorized():
    # API routes should return JSON (not HTML redirects) when not authenticated.
    if request.path.startswith("/api/") or request.path.startswith("/history/"):
        return jsonify({"error": "Authentication required."}), 401
    return jsonify({"error": "Authentication required."}), 401

# ─────────────────────────────────────────────
# CORS
# ─────────────────────────────────────────────
@app.after_request
def add_cors(response):
    # If you use `credentials: "include"` in fetch, the browser requires a
    # non-wildcard origin. Reflect the request Origin when present.
    origin = request.headers.get("Origin")
    if origin:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Vary"] = "Origin"
        response.headers["Access-Control-Allow-Credentials"] = "true"
    else:
        response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type"
    response.headers["Access-Control-Allow-Methods"] = "GET,POST,OPTIONS,DELETE"
    return response


# ─────────────────────────────────────────────
# Database Models
# ─────────────────────────────────────────────
class User(UserMixin, db.Model):
    __tablename__ = "users"
    id            = db.Column(db.Integer, primary_key=True)
    username      = db.Column(db.String(80), unique=True, nullable=False)
    email         = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    created_at    = db.Column(db.DateTime, default=datetime.utcnow)
    entries       = db.relationship("FoodEntry", backref="user", lazy=True,
                                    cascade="all, delete-orphan")

    def set_password(self, password: str):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)


class FoodEntry(db.Model):
    __tablename__  = "food_entries"
    id             = db.Column(db.Integer, primary_key=True)
    user_id        = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    ingredients    = db.Column(db.Text, nullable=False)
    health_score   = db.Column(db.Float, nullable=False)
    safe_count     = db.Column(db.Integer, default=0)
    neutral_count  = db.Column(db.Integer, default=0)
    harmful_count  = db.Column(db.Integer, default=0)
    total_count    = db.Column(db.Integer, default=0)
    created_at     = db.Column(db.DateTime, default=datetime.utcnow)
    result_json    = db.Column(db.Text, nullable=True)


@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))


# ─────────────────────────────────────────────
# Mock dataset fallback
# ─────────────────────────────────────────────
MOCK_DATASET = {
    "by_enumber": {
        "e102": {"e_number": "E102", "name": "Tartrazine", "category": "Colorant",
                 "details": "Synthetic yellow azo dye linked to hyperactivity in children.",
                 "found_in": "Soft drinks, candy, chips",
                 "classification": "Unhealthy", "risk_level": "Medium"},
        "e330": {"e_number": "E330", "name": "Citric Acid", "category": "Acidity Regulator",
                 "details": "Naturally occurring acid found in citrus fruits.",
                 "found_in": "Soft drinks, jams, canned goods",
                 "classification": "Neutral", "risk_level": "Low"},
        "e211": {"e_number": "E211", "name": "Sodium Benzoate", "category": "Preservative",
                 "details": "May form benzene (a carcinogen) when combined with Vitamin C.",
                 "found_in": "Fizzy drinks, sauces, pickles",
                 "classification": "Unhealthy", "risk_level": "High"},
        "e951": {"e_number": "E951", "name": "Aspartame", "category": "Sweetener",
                 "details": "Artificial sweetener; subject to ongoing research.",
                 "found_in": "Diet drinks, sugar-free products",
                 "classification": "Unhealthy", "risk_level": "Low"},
        "e300": {"e_number": "E300", "name": "Ascorbic Acid (Vitamin C)", "category": "Antioxidant",
                 "details": "Natural vitamin with antioxidant properties.",
                 "found_in": "Juices, cereals, processed meats",
                 "classification": "Healthy", "risk_level": "Low"},
    },
    "by_name": {
        "sugar":           {"e_number": "", "name": "Sugar", "category": "Sweetener",
                            "details": "Refined sucrose; high consumption linked to obesity and diabetes.",
                            "found_in": "Almost all processed foods",
                            "classification": "Unhealthy", "risk_level": "Medium"},
        "salt":            {"e_number": "", "name": "Salt", "category": "Mineral / Preservative",
                            "details": "Essential in small amounts, harmful in excess.",
                            "found_in": "Most processed and packaged foods",
                            "classification": "Neutral", "risk_level": "Low"},
        "water":           {"e_number": "", "name": "Water", "category": "Solvent",
                            "details": "Essential for life.", "found_in": "All beverages and most foods",
                            "classification": "Healthy", "risk_level": ""},
        "aspartame":       {"e_number": "E951", "name": "Aspartame", "category": "Sweetener",
                            "details": "Artificial sweetener; subject to ongoing research.",
                            "found_in": "Diet drinks, sugar-free products",
                            "classification": "Unhealthy", "risk_level": "Low"},
        "tartrazine":      {"e_number": "E102", "name": "Tartrazine", "category": "Colorant",
                            "details": "Synthetic yellow azo dye linked to hyperactivity in children.",
                            "found_in": "Soft drinks, candy, chips",
                            "classification": "Unhealthy", "risk_level": "Medium"},
        "sodium benzoate": {"e_number": "E211", "name": "Sodium Benzoate", "category": "Preservative",
                            "details": "May form benzene when combined with Vitamin C.",
                            "found_in": "Fizzy drinks, sauces, pickles",
                            "classification": "Unhealthy", "risk_level": "High"},
        "citric acid":     {"e_number": "E330", "name": "Citric Acid", "category": "Acidity Regulator",
                            "details": "Naturally occurring acid found in citrus fruits.",
                            "found_in": "Soft drinks, jams, canned goods",
                            "classification": "Neutral", "risk_level": "Low"},
        "ascorbic acid":   {"e_number": "E300", "name": "Ascorbic Acid (Vitamin C)", "category": "Antioxidant",
                            "details": "Natural vitamin with antioxidant properties.",
                            "found_in": "Juices, cereals, processed meats",
                            "classification": "Healthy", "risk_level": "Low"},
        "vitamin c":       {"e_number": "E300", "name": "Ascorbic Acid (Vitamin C)", "category": "Antioxidant",
                            "details": "Natural vitamin with antioxidant properties.",
                            "found_in": "Juices, cereals, processed meats",
                            "classification": "Healthy", "risk_level": "Low"},
        "palm oil":        {"e_number": "", "name": "Palm Oil", "category": "Fat / Oil",
                            "details": "High in saturated fat; associated with cardiovascular risk.",
                            "found_in": "Biscuits, margarine, processed snacks",
                            "classification": "Unhealthy", "risk_level": "Medium"},
    }
}

# ─────────────────────────────────────────────
# Load dataset
# ─────────────────────────────────────────────
DATASET_PATH = os.path.join(os.path.dirname(__file__), "../dataset/Food_Additives_Dataset_Extended.xlsx")

def load_dataset():
    try:
        if not os.path.exists(DATASET_PATH):
            raise FileNotFoundError(f"Dataset not found at: {DATASET_PATH}")
        df = pd.read_excel(DATASET_PATH, dtype=str)
        df.columns = df.columns.str.strip()
        df = df.fillna("")
        by_enumber, by_name = {}, {}
        for _, row in df.iterrows():
            enum = str(row.get("E-Number", "")).strip().lower()
            name = str(row.get("Additive / Ingredient Name", "")).strip().lower()
            record = {
                "e_number":       str(row.get("E-Number", "")).strip(),
                "name":           str(row.get("Additive / Ingredient Name", "")).strip(),
                "category":       str(row.get("Category", "")).strip(),
                "details":        str(row.get("Preservative / Functional Details", "")).strip(),
                "found_in":       str(row.get("Commonly Found In (Ingredients)", "")).strip(),
                "classification": str(row.get("Health Classification", "")).strip(),
                "risk_level":     str(row.get("Health Risk Level", "")).strip(),
            }
            if enum: by_enumber[enum] = record
            if name: by_name[name] = record
        print(f"[dataset] loaded: {len(by_enumber)} E-numbers, {len(by_name)} names")
        return by_enumber, by_name, df
    except Exception as e:
        print(f"[dataset] not found ({e}). Using mock data.")
        mock_e = MOCK_DATASET["by_enumber"]
        mock_n = MOCK_DATASET["by_name"]
        records = list(mock_e.values()) + [v for v in mock_n.values() if v["e_number"] == ""]
        return mock_e, mock_n, pd.DataFrame(records)

BY_ENUMBER, BY_NAME, DF = load_dataset()

# ─────────────────────────────────────────────
# Matching & scoring helpers
# ─────────────────────────────────────────────
E_NUMBER_PATTERN = re.compile(r'\be\s*\d{3,4}[a-z]?\b', re.IGNORECASE)

def normalise(text: str) -> str:
    text = text.lower().strip()
    text = unicodedata.normalize("NFD", text)
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    return re.sub(r'\s+', ' ', text)

def fuzzy_name_match(query: str):
    q = normalise(query)
    if q in BY_NAME: return BY_NAME[q]
    for known, record in BY_NAME.items():
        if q in known or known in q: return record
    return None

def lookup_ingredient(raw: str):
    raw_strip = raw.strip()
    if not raw_strip: return None, None
    enorm = normalise(raw_strip).replace(" ", "")
    if E_NUMBER_PATTERN.match(enorm):
        record = BY_ENUMBER.get(enorm) or BY_ENUMBER.get(re.sub(r'\s', '', enorm))
        return (record, "e_number") if record else (None, "e_number_not_found")
    record = fuzzy_name_match(raw_strip)
    return (record, "name") if record else (None, "not_found")

SCORE_MAP = {
    ("Healthy", ""):               +2,
    ("Healthy", "Low"):            +2,
    ("Moderately Healthy", ""):    +1,
    ("Moderately Healthy", "Low"): +1,
    ("Neutral", ""):                0,
    ("Neutral", "Low"):             0,
    ("Unhealthy", "Low"):          -1,
    ("Unhealthy", "Medium"):       -2,
    ("Unhealthy", "High"):         -3,
    ("Unhealthy", "Very High"):    -4,
}

def score_delta(clf: str, risk: str) -> float:
    key = (clf, risk)
    if key in SCORE_MAP: return SCORE_MAP[key]
    return {"Healthy": +2, "Moderately Healthy": +1, "Neutral": 0, "Unhealthy": -2}.get(clf, 0)

def normalise_score(raw: float, n: int) -> float:
    if n == 0: return 5.0
    best, worst = n * 2, n * (-4)
    if best == worst: return 5.0
    return round(max(1.0, min(10.0, 1 + 9 * (raw - worst) / (best - worst))), 1)

def tokenise(text: str) -> list:
    return [p.strip() for p in re.split(r'[,;\n|]+', text) if p.strip()]

def safety_label(clf: str, risk: str) -> str:
    if clf in ("Healthy", "Moderately Healthy"): return "Safe"
    if clf == "Neutral":   return "Neutral"
    if clf == "Unhealthy": return "Harmful"
    return "Unknown"

def run_analysis(raw_text: str):
    tokens = tokenise(raw_text)
    if not tokens: return None
    results, total_delta = [], 0
    for token in tokens:
        record, match_type = lookup_ingredient(token)
        if record:
            clf, risk = record["classification"], record["risk_level"]
            delta = score_delta(clf, risk)
            total_delta += delta
            results.append({
                "input": token, "name": record["name"],
                "e_number": record["e_number"] or None,
                "category": record["category"], "classification": clf,
                "risk_level": risk or "—", "safety": safety_label(clf, risk),
                "found_in": record["found_in"], "details": record["details"],
                "match_type": match_type, "score_delta": delta,
            })
        else:
            results.append({
                "input": token, "name": token, "e_number": None,
                "category": "Unknown", "classification": "Unknown",
                "risk_level": "—", "safety": "Unknown",
                "found_in": "", "details": "",
                "match_type": match_type, "score_delta": 0,
            })
    n = len(tokens)
    health_score  = normalise_score(total_delta, n)
    return {
        "health_score":  health_score,
        "total":         n,
        "safe_count":    sum(1 for r in results if r["safety"] == "Safe"),
        "harmful_count": sum(1 for r in results if r["safety"] == "Harmful"),
        "neutral_count": sum(1 for r in results if r["safety"] == "Neutral"),
        "unknown_count": sum(1 for r in results if r["safety"] == "Unknown"),
        "ingredients":   results,
    }


# ─────────────────────────────────────────────
# Auth Endpoints
# ─────────────────────────────────────────────
@app.route("/auth/register", methods=["POST", "OPTIONS"])
def register():
    if request.method == "OPTIONS": return "", 204
    data     = request.get_json(force=True, silent=True) or {}
    username = data.get("username", "").strip()
    email    = data.get("email", "").strip().lower()
    password = data.get("password", "")
    if not username or not email or not password:
        return jsonify({"error": "All fields required."}), 400
    if len(password) < 6:
        return jsonify({"error": "Password must be at least 6 characters."}), 400
    if User.query.filter((User.username == username) | (User.email == email)).first():
        return jsonify({"error": "Username or email already taken."}), 409
    user = User(username=username, email=email)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    login_user(user, remember=True)
    return jsonify({"message": "Registered.", "username": user.username}), 201


@app.route("/auth/login", methods=["POST", "OPTIONS"])
def login():
    if request.method == "OPTIONS": return "", 204
    data     = request.get_json(force=True, silent=True) or {}
    email    = data.get("email", "").strip().lower()
    password = data.get("password", "")
    user = User.query.filter_by(email=email).first()
    if not user or not user.check_password(password):
        return jsonify({"error": "Invalid email or password."}), 401
    login_user(user, remember=True)
    return jsonify({"message": "Logged in.", "username": user.username}), 200


@app.route("/auth/logout", methods=["POST", "OPTIONS"])
def logout():
    if request.method == "OPTIONS": return "", 204
    logout_user()
    return jsonify({"message": "Logged out."}), 200


@app.route("/auth/me", methods=["GET"])
def me():
    if current_user.is_authenticated:
        return jsonify({"logged_in": True, "username": current_user.username})
    return jsonify({"logged_in": False}), 200

@app.route("/register", methods=["POST", "OPTIONS"])
def register_alias():
    return register()

@app.route("/login", methods=["POST", "OPTIONS"])
def login_alias():
    return login()

@app.route("/logout", methods=["POST", "OPTIONS"])
def logout_alias():
    return logout()

@app.route("/me", methods=["GET"])
def me_alias():
    return me()


# ─────────────────────────────────────────────
# /analyze  (persists for logged-in users)
# ─────────────────────────────────────────────
@app.route("/analyze", methods=["POST", "OPTIONS"])
def analyze():
    if request.method == "OPTIONS": return "", 204
    data = request.get_json(force=True, silent=True) or {}
    raw_text = data.get("ingredients", "").strip()
    if not raw_text:
        return jsonify({"error": "No ingredients provided"}), 400
    result = run_analysis(raw_text)
    if not result:
        return jsonify({"error": "Could not parse any ingredients"}), 400

    # --- New: Generate Plain English Summary & Alternatives with Gemini ---
    score = result["health_score"]
    flagged = [ing for ing in result["ingredients"] if ing["safety"] in ["Harmful", "Unknown"]]
    flagged_text = ", ".join([f"{i['name']} ({i['safety']})" for i in flagged]) if flagged else "None"
    
    prompt = f"""
    A user has scanned a food product. It received a health score of {score}/10 (10 is best).
    The following ingredients were flagged as Harmful or Unknown: {flagged_text}.
    
    Please provide:
    1. "health_summary": A plain English summary (2-3 sentences) explaining this score in simple terms based on the ingredients.
    2. "alternatives": If the score is less than 7, suggest 2-3 healthier whole-food alternatives. If the score is 7 or higher, say "This is a good choice, no alternatives needed."
    
    Return a JSON object with keys "health_summary" and "alternatives".
    """
    
    gemini_data = call_gemini_json(prompt)
    result["health_summary"] = gemini_data.get("health_summary", "Summary unavailable.")
    result["alternatives"] = gemini_data.get("alternatives", "No alternatives suggested.")
    # ----------------------------------------------------------------------

    saved_to_history = False
    if current_user.is_authenticated:
        import json
        entry = FoodEntry(
            user_id=current_user.id, ingredients=raw_text,
            health_score=result["health_score"],
            safe_count=result["safe_count"],
            neutral_count=result["neutral_count"],
            harmful_count=result["harmful_count"],
            total_count=result["total"],
            result_json=json.dumps(result["ingredients"]),
        )
        db.session.add(entry)
        db.session.commit()
        result["entry_id"] = entry.id
        saved_to_history = True
    result["saved_to_history"] = saved_to_history
    return jsonify(result)


# ─────────────────────────────────────────────
# History Endpoints
# ─────────────────────────────────────────────
@app.route("/history/today", methods=["GET"])
@login_required
def history_today():
    today_start = datetime.combine(date.today(), datetime.min.time())
    entries = (FoodEntry.query
               .filter(FoodEntry.user_id == current_user.id,
                       FoodEntry.created_at >= today_start)
               .order_by(FoodEntry.created_at.desc()).all())
    if not entries:
        return jsonify({"daily_score": None, "entries": []})
    daily_score = round(sum(e.health_score for e in entries) / len(entries), 1)
    return jsonify({
        "daily_score": daily_score,
        "entries": [{
            "id": e.id, "ingredients": e.ingredients,
            "health_score": e.health_score,
            "safe_count": e.safe_count, "neutral_count": e.neutral_count,
            "harmful_count": e.harmful_count, "total_count": e.total_count,
            "created_at": e.created_at.strftime("%H:%M"),
        } for e in entries]
    })


@app.route("/api/history", methods=["GET"])
@login_required
def api_history_today():
    """
    Returns today's scans for the logged-in user and the mathematical
    average of today's scan scores as the full-day health score.
    """
    today_start = datetime.combine(date.today(), datetime.min.time())
    entries = (FoodEntry.query
               .filter(FoodEntry.user_id == current_user.id,
                       FoodEntry.created_at >= today_start)
               .order_by(FoodEntry.created_at.desc()).all())

    if not entries:
        return jsonify({
            "full_day_health_score": None,
            "today_scans": []
        })

    avg_score = round(sum(e.health_score for e in entries) / len(entries), 1)
    return jsonify({
        "full_day_health_score": avg_score,
        "today_scans": [{
            "id": e.id,
            "ingredients": e.ingredients,
            "health_score": e.health_score,
            "safe_count": e.safe_count,
            "neutral_count": e.neutral_count,
            "harmful_count": e.harmful_count,
            "total_count": e.total_count,
            "created_at": e.created_at.strftime("%H:%M"),
        } for e in entries]
    })


@app.route("/history/entry/<int:entry_id>", methods=["GET"])
@login_required
def history_entry(entry_id):
    import json
    entry = FoodEntry.query.filter_by(id=entry_id, user_id=current_user.id).first_or_404()
    return jsonify({
        "id": entry.id, "ingredients_text": entry.ingredients,
        "health_score": entry.health_score,
        "safe_count": entry.safe_count, "neutral_count": entry.neutral_count,
        "harmful_count": entry.harmful_count, "total_count": entry.total_count,
        "created_at": entry.created_at.strftime("%Y-%m-%d %H:%M"),
        "ingredients": json.loads(entry.result_json) if entry.result_json else [],
    })


@app.route("/history/entry/<int:entry_id>", methods=["DELETE"])
@login_required
def delete_entry(entry_id):
    entry = FoodEntry.query.filter_by(id=entry_id, user_id=current_user.id).first_or_404()
    db.session.delete(entry)
    db.session.commit()
    return jsonify({"message": "Deleted."})


@app.route("/api/weekly_summary", methods=["GET"])
@login_required
def api_weekly_summary():
    from datetime import timedelta
    seven_days_ago = datetime.utcnow() - timedelta(days=7)
    entries = FoodEntry.query.filter(
        FoodEntry.user_id == current_user.id,
        FoodEntry.created_at >= seven_days_ago
    ).order_by(FoodEntry.created_at.asc()).all()
    
    if not entries:
        return jsonify({"summary": "Not enough scan history in the past 7 days to generate a weekly summary. Keep scanning!"})
        
    history_text = "\n".join([f"- Date: {e.created_at.strftime('%Y-%m-%d')}, Score: {e.health_score}/10, Harmful Count: {e.harmful_count}, Ingredients: {e.ingredients[:100]}..." for e in entries])
    
    prompt = f"""
    You are an expert Dietitian analyzing a user's food scanning habits over the past 7 days.
    Here is their scan history:
    {history_text}
    
    Provide a personalized, encouraging weekly health summary (1-2 paragraphs). Mention trends (e.g., if they are scanning highly processed foods or making good choices) and offer one actionable piece of advice. Do not use markdown headers, just plain text.
    """
    
    summary = call_gemini(prompt)
    if not summary:
        summary = "Could not generate weekly summary at this time."
        
    return jsonify({"summary": summary})


@app.route("/api/chat", methods=["POST", "OPTIONS"])
def api_chat():
    if request.method == "OPTIONS": return "", 204
    data = request.get_json(force=True, silent=True) or {}
    message = data.get("message", "").strip()
    context = data.get("context", "")
    
    if not message:
        return jsonify({"error": "Message is required."}), 400
        
    prompt = f"""
    You are an expert Dietitian. The user is asking a question about a food item they just scanned.
    
    Context about the scanned item:
    {context}
    
    User's Question: {message}
    
    Answer the question accurately, kindly, and concisely (2-3 sentences max).
    """
    
    reply = call_gemini(prompt)
    if not reply:
        return jsonify({"error": "Failed to get response from Dietitian."}), 500
        
    return jsonify({"reply": reply.strip()})


# ─────────────────────────────────────────────
# /ocr
# ─────────────────────────────────────────────
@app.route("/ocr", methods=["POST"])
def ocr():
    try:
        import pytesseract
        pytesseract.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'
        from PIL import Image
        import io
        if "image" not in request.files:
            return jsonify({"error": "No image uploaded"}), 400
        file = request.files["image"]
        img  = Image.open(io.BytesIO(file.read()))
        
        raw_text = extract_ingredients_section(pytesseract.image_to_string(img))
        
        prompt = f"""
        You are an expert at fixing OCR text.
        I have OCR'd an ingredients list from a food package, but it might have typos, weird formatting, or line breaks.
        Please fix any typos and convert it to a comma-separated list of ingredients.
        Return ONLY the comma-separated list, nothing else. No intro, no markdown.
        
        RAW OCR TEXT:
        {raw_text}
        """
        gemini_cleaned = call_gemini(prompt)
        final_text = gemini_cleaned.strip() if gemini_cleaned else raw_text
        
        return jsonify({"text": final_text})
    except ImportError:
        return jsonify({"error": "pytesseract not installed."}), 503
    except Exception as e:
        return jsonify({"error": f"OCR failed: {str(e)}"}), 500


def extract_ingredients_section(raw: str) -> str:
    header = re.compile(r'ingredient[s]?\s*[:\.\-]?\s*', re.IGNORECASE)
    stop   = re.compile(
        r'\b(nutrition\s*facts?|allergen|contains|manufactured|may\s*contain'
        r'|best\s*before|use\s*by|storage|keep\s*refrigerated'
        r'|directions|serving\s*size|calories|total\s*fat'
        r'|distributed\s*by|produced\s*by|packed\s*by)\b', re.IGNORECASE)
    m = header.search(raw)
    if m:
        after = raw[m.end():]
        s = stop.search(after)
        block = after[:s.start()] if s else after
        cleaned = _clean_ocr_block(block)
        if len(cleaned) > 5: return cleaned
    return _clean_ocr_block(raw)

def _clean_ocr_block(text: str) -> str:
    text = re.sub(r'[\n\r|]+', ', ', text)
    text = re.sub(r'[^\w\s,;.()\-/%°]', ' ', text)
    text = re.sub(r'\s+', ' ', text)
    text = re.sub(r'(,\s*){2,}', ', ', text)
    return text.strip(', ')


# ─────────────────────────────────────────────
# Serve frontend
# ─────────────────────────────────────────────
@app.route("/")
def index():
    return send_from_directory("../frontend", "index.html")

@app.route("/<path:filename>")
def static_files(filename):
    return send_from_directory("../frontend", filename)


# ─────────────────────────────────────────────
# Entry point — DB auto-created on first run
# ─────────────────────────────────────────────
def _ensure_db_ready():
    with app.app_context():
        db.create_all()

_ensure_db_ready()

if __name__ == "__main__":
    print(f"[db] ready: {os.path.join(app.instance_path, 'food_analyzer.db')}")
    print("[server] http://localhost:5000")
    app.run(debug=True, port=5000)

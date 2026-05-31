# 🥗 Food Ingredient Health Analyzer

An AI-powered web app that analyzes food ingredient lists, identifies E-numbers,
classifies each additive as Safe / Harmful / Neutral, and produces an overall
**Health Score (1–10)** — all backed by a 2 000-row food additives dataset.

---

## 📁 Project Structure

```
food-analyzer/
├── backend/
│   └── app.py              ← Flask API (dataset loading, /analyze, /ocr)
├── frontend/
│   └── index.html          ← Single-page UI (HTML + CSS + JS)
├── dataset/
│   └── Food_Additives_Dataset.xlsx
├── main.py                 ← Entry point
└── requirements.txt
```

---

## ⚙️ Setup & Run

### 1. Install Python dependencies

```bash
pip install -r requirements.txt
```

### 2. (Optional) Install Tesseract for OCR

| Platform | Command |
|----------|---------|
| Ubuntu/Debian | `sudo apt install tesseract-ocr` |
| macOS          | `brew install tesseract` |
| Windows        | Download installer from https://github.com/UB-Mannheim/tesseract/wiki |

### 3. Run the server

```bash
python main.py
```

### 4. Open in browser

```
http://localhost:5000
```

---

## 🔌 API Reference

### `POST /analyze`

**Request body (JSON):**
```json
{
  "ingredients": "Sugar, E102, Salt, E330, Palm Oil"
}
```

**Response:**
```json
{
  "health_score": 5.2,
  "total": 5,
  "safe_count": 2,
  "harmful_count": 2,
  "neutral_count": 1,
  "unknown_count": 0,
  "ingredients": [
    {
      "input": "E102",
      "name": "Tartrazine",
      "e_number": "E102",
      "category": "Colorant",
      "classification": "Unhealthy",
      "risk_level": "Medium",
      "safety": "Harmful",
      "found_in": "Soft drinks, candy, chips",
      "details": "Synthetic yellow azo dye",
      "match_type": "e_number",
      "score_delta": -2
    }
    ...
  ]
}
```

### `POST /ocr`

**Request:** `multipart/form-data` with field `image` (PNG/JPG/WEBP)  
**Response:** `{ "text": "extracted ingredient string" }`

---

## 🧮 Health Score Algorithm

| Classification     | Risk Level  | Score Delta |
|--------------------|-------------|-------------|
| Healthy            | Any         | +2          |
| Moderately Healthy | Any         | +1          |
| Neutral            | Any         |  0          |
| Unhealthy          | Low         | -1          |
| Unhealthy          | Medium      | -2          |
| Unhealthy          | High        | -3          |
| Unhealthy          | Very High   | -4          |

Raw delta is normalised to [1–10] using:

```
score = 1 + 9 × (raw − worst) / (best − worst)
```

where `best = n × 2` and `worst = n × −4`.

---

## 💡 Example Inputs

```
# Soft drink
Carbonated Water, Sugar, E150d, E338, E330, E211, E951, Caffeine, E102, E110

# Healthy mix
Oats, Honey, Almonds, Sunflower Seeds, Coconut Oil, Cinnamon

# Preservative-heavy
E200, E202, E211, E220, E250, E251, Sodium Nitrate, Benzoic Acid
```

---

## 🛠️ Tech Stack

| Layer    | Technology |
|----------|-----------|
| Backend  | Python 3.10+, Flask, pandas |
| Frontend | Vanilla HTML / CSS / JavaScript |
| Dataset  | Excel (.xlsx) via openpyxl |
| OCR      | pytesseract + Pillow (optional) |

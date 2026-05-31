import os
import requests
import json
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/gemini-flash-latest:generateContent"

def call_gemini(prompt: str) -> str:
    """
    Calls the Gemini API with the given prompt and returns the text response.
    Returns an empty string or error message if the call fails.
    """
    if not GEMINI_API_KEY:
        print("[gemini] GEMINI_API_KEY not set in environment.")
        return ""
        
    headers = {
        "Content-Type": "application/json",
        "X-goog-api-key": GEMINI_API_KEY
    }
    
    data = {
        "contents": [
            {
                "parts": [
                    {
                        "text": prompt
                    }
                ]
            }
        ]
    }
    
    try:
        response = requests.post(GEMINI_URL, headers=headers, json=data)
        response.raise_for_status()
        result = response.json()
        
        # Extract text from the response structure
        if "candidates" in result and len(result["candidates"]) > 0:
            content = result["candidates"][0].get("content", {})
            parts = content.get("parts", [])
            if parts and len(parts) > 0:
                return parts[0].get("text", "")
                
        return ""
    except Exception as e:
        print(f"[gemini] Error calling Gemini API: {e}")
        return ""

def call_gemini_json(prompt: str) -> dict:
    """
    Calls the Gemini API and attempts to parse the response as JSON.
    Instructs the model to return ONLY JSON.
    """
    json_prompt = prompt + "\n\nIMPORTANT: Return ONLY a valid JSON object. Do not include markdown formatting like ```json or ```."
    
    text_response = call_gemini(json_prompt)
    if not text_response:
        return {}
        
    try:
        # Sometimes the model still includes markdown formatting
        cleaned_text = text_response.strip()
        if cleaned_text.startswith("```json"):
            cleaned_text = cleaned_text[7:]
        if cleaned_text.startswith("```"):
            cleaned_text = cleaned_text[3:]
        if cleaned_text.endswith("```"):
            cleaned_text = cleaned_text[:-3]
            
        return json.loads(cleaned_text.strip())
    except json.JSONDecodeError as e:
        print(f"[gemini] Failed to parse JSON response: {e}\nResponse was: {text_response}")
        return {}

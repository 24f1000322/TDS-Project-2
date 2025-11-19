import os
from fastapi import FastAPI, Request, HTTPException
from fastapi.background import BackgroundTasks
from fastapi.responses import JSONResponse
from dotenv import load_dotenv
import httpx
import subprocess
import uvicorn
import re

# Load environment variables
load_dotenv()

AIPIPE_TOKEN = os.getenv("AIPIPE_TOKEN")
AIPIPE_URL = "https://aipipe.org/openrouter/v1/chat/completions"
SECRET_KEY = os.getenv("SECRET_KEY")

app = FastAPI()


def extract_pure_python(text: str) -> str:
    """
    Extract ONLY Python code from an LLM response.
    Automatically removes any English explanation.
    """
    lines = text.splitlines()
    code_lines = []

    python_keywords = (
        "import", "from", "def ", "class ", "for ", "while ", "if ",
        "elif ", "else:", "try:", "except ", "with ", "async ", "await ",
        "return", "=", "(", "{", "["
    )

    for line in lines:
        stripped = line.strip()

        # skip empty lines
        if not stripped:
            continue

        # if line looks like code, keep it
        if stripped.startswith(python_keywords):
            code_lines.append(line)
            continue

        # if it's indented, likely code
        if line.startswith("    "):
            code_lines.append(line)
            continue

        # remove obvious English sentences
        if re.match(r"^[A-Za-z].*[.!?]$", stripped):
            continue

    return "\n".join(code_lines)


async def process_request(data):
    """Fetch quiz URL, ask LLM to generate solver script, and run it."""

    if not AIPIPE_TOKEN:
        print("ERROR: AIPIPE_TOKEN not set.")
        return

    try:
        url = data.get("url")
        print(f"Processing URL: {url}")

        # ULTRA STRICT prompt
        prompt = f"""
Generate ONLY Python code. No explanations, no markdown, no comments, no English text.  
The script must:

1. Use httpx to fetch the page at: {url}
2. Parse quiz questions and form submission endpoint.
3. Use OpenRouter API:
   - URL: {AIPIPE_URL}
   - Token: {AIPIPE_TOKEN}
   - Model: openai/gpt-4o
4. Generate answers.
5. Submit answers via POST.
6. Print final server response.

RULES:
- Output MUST be only runnable Python code.
- DO NOT include sentences like "Here is your code".
- DO NOT include markdown backticks.
"""

        print("Calling LLM...")

        llm_response = httpx.post(
            AIPIPE_URL,
            headers={
                "Authorization": f"Bearer {AIPIPE_TOKEN}",
                "Content-Type": "application/json",
            },
            json={
                "model": "openai/gpt-4o",
                "max_tokens": 4000,
                "messages": [{"role": "user", "content": prompt}],
            },
            timeout=120,
        )

        if llm_response.status_code != 200:
            print("LLM ERROR:", llm_response.text)
            return

        response_json = llm_response.json()
        raw_output = response_json["choices"][0]["message"]["content"]

        # Clean ALL non-code text
        generated_code = extract_pure_python(raw_output)

        script_path = "generated_script.py"
        with open(script_path, "w", encoding="utf-8") as f:
            f.write(generated_code)

        print("Generated script saved. Running...")

        proc = subprocess.run(
            ["python", script_path],
            capture_output=True,
            text=True,
            timeout=120
        )
        print("Exit:", proc.returncode)
        print("Output:", proc.stdout)
        print("Errors:", proc.stderr)

    except Exception as e:
        print("Exception:", e)


@app.post("/receive_request")
async def receive_request(request: Request, background_tasks: BackgroundTasks):
    try:
        data = await request.json()
    except:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    if data.get("secret") != SECRET_KEY:
        raise HTTPException(status_code=403, detail="Forbidden")

    if not data.get("url"):
        raise HTTPException(status_code=400, detail="URL required")

    background_tasks.add_task(process_request, data)

    return JSONResponse({"message": "Processing started"})


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)

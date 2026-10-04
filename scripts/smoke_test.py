import os

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

TEST_PROMPT = """
Extract the following information as JSON:

Document type: Passport
Full name: John Doe
Date of birth: 15 January 1990
Passport number: A12345678

Return only JSON.
"""

MODELS = [
    # ----------------------------- NOVITA -----------------------------
    {"name": "Deepseek V3.2", "provider": "novita", "model": "deepseek/deepseek-v3.2"},
    {"name": "Kimi K3", "provider": "novita", "model": "moonshotai/kimi-k3"},
    {"name": "Qwen3.8-2.4T-A95B", "provider": "novita", "model": "qwen/qwen3.8-2.4t-a95b"},
    {"name": "MiniMax M2.1", "provider": "novita", "model": "minimax/minimax-m2.1"},
    {"name": "Zai GLM 5.1", "provider": "novita", "model": "zai-org/glm-5.1"},
    {"name": "Moonshot K2.6", "provider": "novita", "model": "moonshotai/kimi-k2.6"},
    {"name": "Qwen3.6 27B", "provider": "novita", "model": "qwen/qwen3.6-27b"},
    {"name": "Hy4 Preview", "provider": "novita", "model": "tencent/hy4-preview"},
    {"name": "Deepseek V4.1 Flash", "provider": "novita", "model": "deepseek/deepseek-v4.1-flash"},
    {"name": "Zai GLM 5.3 Flash", "provider": "novita", "model": "zai-org/glm-5.3-flash"},
    {"name": "Macaron-V1-Venti", "provider": "novita", "model": "mindai/macaron-v1-venti"},
    {"name": "Gemma-4-26B-A4B-IT", "provider": "novita", "model": "google/gemma-4-26b-a4b-it"},
    {"name": "DeepSeek OCR 2", "provider": "novita", "model": "deepseek/deepseek-ocr-2"},
    # --------------------------- OPENROUTER ---------------------------
    {"name": "Gemma-4-31B", "provider": "openrouter", "model": "google/gemma-4-31b-it"},
    {"name": "NVIDIA Nemotron 3 Super", "provider": "openrouter", "model": "nvidia/nemotron-3-super-120b-a12b"},
    {"name": "Xiaomi MiMo-V2.6-Flash", "provider": "openrouter", "model": "xiaomi/mimo-v2.6-flash"},
    {"name": "Meta Muse Spark 1.2", "provider": "openrouter", "model": "meta/muse-spark-1.2"},
    {"name": "x-ai Grok 4.5", "provider": "openrouter", "model": "x-ai/grok-4.5"},
    {"name": "Gemini 3.8 Flash", "provider": "openrouter", "model": "google/gemini-3.8-flash"},
    {"name": "Minimax M3", "provider": "openrouter", "model": "minimax/minimax-m3"},
    {"name": "Qwen3.8-27B", "provider": "openrouter", "model": "qwen/qwen3.8-27b"},
    {"name": "Step 3.7 Flash", "provider": "openrouter", "model": "stepfun/step-3.7-flash"},
]

CLIENTS = {
    "openrouter": OpenAI(
        base_url="https://openrouter.ai/api/v1",
        api_key=os.environ["OPENROUTER_API_KEY"],
    ),
    "novita": OpenAI(
        base_url="https://api.novita.ai/openai",
        api_key=os.environ["NOVITA_API_KEY"],
    ),
}

for model_config in MODELS:
    print(f"\nTesting: {model_config['name']}")

    try:
        client = CLIENTS[model_config["provider"]]

        response = client.chat.completions.create(
            model=model_config["model"],
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a document intelligence assistant. "
                        "Return only valid JSON."
                    ),
                },
                {
                    "role": "user",
                    "content": TEST_PROMPT,
                },
            ],
            temperature=0,
            max_tokens=200,
        )

        print("STATUS: OK")
        print("OUTPUT:")
        print(response.choices[0].message.content)

    except Exception as error:
        print("STATUS: FAILED")
        print("ERROR:")
        print(error)

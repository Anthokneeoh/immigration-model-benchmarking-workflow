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
    {
        "name": "Qwen3.8-27B-Free",
        "provider": "openrouter",
        "model": "qwen/qwen3.8-27b:free",
    },
    {
        "name": "Qwen3.8-27B-Paid",
        "provider": "openrouter",
        "model": "qwen/qwen3.8-27b",
    },
    {
        "name": "Gemma-4-31B",
        "provider": "openrouter",
        "model": "google/gemma-4-31b-it",
    },
    {
        "name": "Mistral-Small-4",
        "provider": "openrouter",
        "model": "mistralai/mistral-small-2603",
    },
    {
        "name": "Qwen3.8-2.4T-A95B",
        "provider": "novita",
        "model": "qwen/qwen3.8-2.4t-a95b",
    },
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

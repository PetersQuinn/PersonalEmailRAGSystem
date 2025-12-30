import requests

class LLMUnavailable(Exception):
    pass


def ollama_generate(
    ollama_url: str,
    model: str,
    prompt: str,
    temperature: float = 0.2,
    timeout_s: int = 120,
    num_ctx: int = 4096,
) -> str:
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": {
            "num_ctx": num_ctx,
            "temperature": temperature,
            "repeat_penalty": 1.1,
        },
    }

    try:
        r = requests.post(f"{ollama_url}/api/generate", json=payload, timeout=timeout_s)
    except requests.RequestException as e:
        raise LLMUnavailable(f"Ollama request failed: {e}") from e

    if r.status_code != 200:
        raise LLMUnavailable(f"Ollama returned HTTP {r.status_code}: {r.text[:300]}")

    try:
        data = r.json()
    except ValueError as e:
        raise LLMUnavailable(f"Ollama returned non-JSON response: {r.text[:300]}") from e

    resp = (data.get("response") or "").strip()
    if not resp:
        raise LLMUnavailable("Ollama returned empty response")

    # Safe post-cleaning of common tags
    resp = resp.replace("/think", "").strip()
    resp = resp.replace("<think>", "").replace("</think>", "").strip()

    return resp




def ollama_healthcheck(ollama_url: str, timeout_s: float = 0.5) -> bool:
    try:
        r = requests.get(f"{ollama_url}/api/tags", timeout=timeout_s)
        return r.status_code == 200
    except requests.RequestException:
        return False

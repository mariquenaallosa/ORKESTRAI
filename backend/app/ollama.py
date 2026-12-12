import http.client
import json

OLLAMA_MODEL = "llama3.2:3b"


class OllamaError(Exception):
    pass


def generate_draft(
    brief: str,
    *,
    system: str = "You are a copywriter. Return only the requested draft.",
) -> str:
    # A fixed loopback target bypasses proxy settings and cannot follow redirects.
    connection = http.client.HTTPConnection("127.0.0.1", 11434, timeout=90)
    try:
        connection.request(
            "POST",
            "/api/generate",
            body=json.dumps(
                {
                    "model": OLLAMA_MODEL,
                    "system": system,
                    "prompt": brief,
                    "stream": False,
                }
            ),
            headers={"Content-Type": "application/json"},
        )
        response = connection.getresponse()
        if response.status != 200:
            raise OllamaError
        result = json.loads(response.read())
    except (OSError, http.client.HTTPException, ValueError) as exc:
        raise OllamaError from exc
    finally:
        connection.close()

    draft = result.get("response") if isinstance(result, dict) else None
    if not isinstance(draft, str) or not draft.strip():
        raise OllamaError
    return draft.strip()

from fastapi import FastAPI

app = FastAPI(title="ORKESTRAI", version="0.1.0a0")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}

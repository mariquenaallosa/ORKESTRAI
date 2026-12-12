import asyncio

from httpx2 import ASGITransport, AsyncClient

from app.main import app


def test_health_reports_service_is_running() -> None:
    async def check_health() -> None:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            response = await client.get("/health")

        assert response.status_code == 200
        assert response.json() == {"status": "ok"}

    asyncio.run(check_health())

import asyncio

from httpx2 import ASGITransport, AsyncClient

from app.main import app


def test_lists_registered_agents():
    async def request():
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            return await client.get("/agents")

    response = asyncio.run(request())

    assert response.status_code == 200
    assert response.json() == [{"id": "copywriter", "provider": "simulated"}]

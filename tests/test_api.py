from fastapi.testclient import TestClient

from app.main import app, get_airport_service, get_chat_agent_service
from app.models import Airport, ChatResponse
from app.services.airport_service import AirportDataError


class StubAirportService:
    def __init__(self, result: Airport | None = None, error: Exception | None = None):
        self._result = result
        self._error = error

    async def get_airport(self, iata_code: str) -> Airport | None:
        if self._error:
            raise self._error
        return self._result


def make_client(service: StubAirportService) -> TestClient:
    app.dependency_overrides[get_airport_service] = lambda: service
    return TestClient(app)


def test_health() -> None:
    with make_client(StubAirportService()) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    app.dependency_overrides.clear()


def test_airport_lookup_and_error_handling() -> None:
    sfo = Airport(
        iata_code="SFO",
        name="San Francisco International Airport",
        airport_type="large_airport",
        municipality="San Francisco",
        region_code="US-CA",
        country_code="US",
        latitude=37.61899948120117,
        longitude=-122.375,
    )

    with make_client(StubAirportService(result=sfo)) as client:
        response = client.get("/airports/sfo")
    assert response.status_code == 200
    assert response.json()["iata_code"] == "SFO"

    with make_client(StubAirportService(result=None)) as client:
        response = client.get("/airports/zzz")
    assert response.status_code == 404

    error = AirportDataError("The airport data provider is unavailable")
    with make_client(StubAirportService(error=error)) as client:
        response = client.get("/airports/SFO")
    assert response.status_code == 502
    app.dependency_overrides.clear()


class StubChatAgentService:
    async def chat(self, message: str, history: list[object]) -> ChatResponse:
        assert message == "What about its congestion?"
        assert len(history) == 2
        return ChatResponse(
            answer="SFO's delay and taxi-out values are pressure proxies.",
            tools_used=["analyze_airport"],
            assumptions=["Congestion metrics are proxies."],
        )


def test_chat_accepts_client_managed_history() -> None:
    app.dependency_overrides[get_chat_agent_service] = lambda: StubChatAgentService()
    with TestClient(app) as client:
        response = client.post(
            "/chat",
            json={
                "message": "What about its congestion?",
                "history": [
                    {"role": "user", "content": "Analyze SFO"},
                    {"role": "assistant", "content": "SFO has a screening score."},
                ],
            },
        )

    assert response.status_code == 200
    assert response.json()["tools_used"] == ["analyze_airport"]
    app.dependency_overrides.clear()

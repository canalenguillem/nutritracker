from fastapi import APIRouter, Request, status
from pydantic import BaseModel, Field

from app.api.deps import CurrentUserDependency
from app.connector.oauth import ConnectRequestError, NutriTrackOAuthProvider
from app.core.errors import ApiError

router = APIRouter(prefix="/connector", tags=["connector"])


class ConnectRequestResponse(BaseModel):
    client_name: str
    redirect_host: str


class ConnectAnswerRequest(BaseModel):
    request: str = Field(min_length=1, max_length=8000)
    allow: bool


class ConnectAnswerResponse(BaseModel):
    redirect_url: str


def _provider(request: Request) -> NutriTrackOAuthProvider:
    provider = getattr(request.app.state, "connector_provider", None)
    if not isinstance(provider, NutriTrackOAuthProvider):
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="CONNECTOR_DISABLED",
            detail="The assistant connector is not configured.",
        )
    return provider


def _invalid(error: ConnectRequestError) -> ApiError:
    return ApiError(
        status_code=status.HTTP_400_BAD_REQUEST,
        code="INVALID_CONNECT_REQUEST",
        detail=str(error),
    )


@router.get("/request", response_model=ConnectRequestResponse)
async def describe_connect_request(
    request: Request, user: CurrentUserDependency, req: str
) -> ConnectRequestResponse:
    """Who is asking to connect, so the person knows what they are allowing."""
    try:
        described = _provider(request).describe_request(req)
    except ConnectRequestError as error:
        raise _invalid(error) from error
    return ConnectRequestResponse(
        client_name=described.client_name, redirect_host=described.redirect_host
    )


@router.post("/answer", response_model=ConnectAnswerResponse)
async def answer_connect_request(
    payload: ConnectAnswerRequest, request: Request, user: CurrentUserDependency
) -> ConnectAnswerResponse:
    try:
        redirect_url = await _provider(request).answer_request(payload.request, user, payload.allow)
    except ConnectRequestError as error:
        raise _invalid(error) from error
    return ConnectAnswerResponse(redirect_url=redirect_url)

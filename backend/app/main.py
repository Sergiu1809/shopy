import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import (
    addresses,
    admin,
    assistant,
    auth,
    images,
    me,
    orders,
    payment_methods,
    products,
    proposals,
    webauthn,
    webhooks,
)
from app.auth.tokens import jwt_secret
from app.auth.webauthn import relying_party
from app.db import create_engine, create_sessionmaker
from app.errors import install_error_handlers
from app.mail import mail_from_env
from app.payments import provider_from_env


def app_origin() -> str:
    """The one origin CORS allows (C-001, Q15); required (A2)."""
    origin = os.environ.get("APP_ORIGIN")
    if not origin:
        raise RuntimeError("APP_ORIGIN is not set")
    return origin


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    jwt_secret()  # fail fast, before anything else (Q10)
    relying_party()  # WEBAUTHN_RP_ID, _RP_NAME, _ORIGIN: no default (GH-34)
    # Stripe for an sk_test_ key, None otherwise; a live key fails here (GH-33 A4).
    app.state.payments = provider_from_env(os.environ)
    # SMTP for MAIL_PROVIDER=smtp, None otherwise: emails are skipped (GH-37 A5).
    app.state.mail = mail_from_env(os.environ)
    engine = create_engine()
    app.state.sessionmaker = create_sessionmaker(engine)
    # The LLM and embedding providers, or None while unset (GH-26 A24).
    app.state.assistant = assistant.runtime_from_env(os.environ, app.state.sessionmaker)
    try:
        yield
    finally:
        await engine.dispose()


app = FastAPI(title="Shopy API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[app_origin()],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)
install_error_handlers(app)
app.include_router(auth.router)
app.include_router(me.router)
app.include_router(orders.router)
app.include_router(addresses.router)
app.include_router(payment_methods.router)
app.include_router(admin.router)
app.include_router(products.router)
app.include_router(images.router)
app.include_router(assistant.router)
app.include_router(webhooks.router)
app.include_router(webauthn.router)
app.include_router(proposals.router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}

"""`/me/payment-methods` bodies (GH-33 A1; D-016): never a Stripe id out."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, StrictStr, StringConstraints

SetupIntentId = Annotated[
    StrictStr, StringConstraints(pattern=r"^seti_[A-Za-z0-9_]+$", max_length=255)
]


class SetupIntentOut(BaseModel):
    client_secret: str


class SavePaymentMethodBody(BaseModel):
    """The SetupIntent the client confirmed; the card is read from Stripe (A1)."""

    model_config = ConfigDict(extra="forbid")

    setup_intent_id: SetupIntentId


class PaymentMethodOut(BaseModel):
    id: int
    brand: str
    last4: str
    exp_month: int
    exp_year: int
    is_primary: bool

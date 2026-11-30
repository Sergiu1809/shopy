"""Fixed texts the assistant sends verbatim, never through the LLM (PATTERN-005; D-021).

Romanian, as every assistant reply.
"""

# Both caps, per user and global (D-019; GH-20 B1): one neutral text.
LIMIT_REACHED = (
    "Asistentul nu mai poate răspunde astăzi: limita zilnică a fost atinsă."
    " Încearcă din nou mâine."
)

# An off-topic request or an override attempt: the reply sets `refused`, or the API
# stops with `refusal` (brief §10.5; GH-21 B2). Never in the system prompt.
REFUSAL = "Te pot ajuta doar cu cumpărături din magazin. Vrei să cauți ceva?"

# The output guard rejected the reply twice (brief §10.4; PATTERN-004, GH-21 N2).
SAFE_REPLY = "Nu pot confirma informația asta. Vrei să-ți citesc detaliile produsului?"

# The order proposal's summary, filled from DB values only and sent verbatim (brief
# §10.4 point 4, §12.2; GH-35 A4): products and quantities, total, card, address.
# `lines` = "<quantity> bucată|bucăți <product name> (<variant values>)" joined by "; ";
# `total` in lei with a decimal comma ("649,98").
PROPOSAL_SUMMARY = (
    "Comanda ta: {lines}. Total: {total} lei. Plata cu cardul {brand} care se"
    " termină în {last4}. Livrare la {full_name}, {street}, {city}, județul"
    " {county}, {postal_code}. Confirmi comanda?"
)

# The answer to an open proposal (brief §12.3, §12.6; GH-36 A2): the tool's fixed
# reply ends the turn. AMBIGUOUS_PREFIX is followed by the proposal's summary text.
AMBIGUOUS_PREFIX = "Nu am înțeles clar. "
CONFIRM_ON_SCREEN = "Te rog să confirmi comanda pe ecran."
CONFIRM_FACE_ID = "Confirmă cu Face ID pe ecran."
PROPOSAL_CANCELLED = "Am anulat propunerea. Cu ce te mai pot ajuta?"
# `names`: the changed products' names joined by ", ".
PROPOSAL_INVALIDATED = (
    "Între timp s-a schimbat prețul sau stocul pentru: {names}."
    " Vrei o propunere nouă cu valorile actuale?"
)
# The name used in PROPOSAL_INVALIDATED when the chosen card is gone.
CARD_NAME = "cardul ales"
PROPOSAL_EXPIRED = "Propunerea a expirat. Vrei să fac una nouă?"

# The order confirmation email (GH-37 A1, A5, A7; D-021): Romanian plain text, from
# DB values only. `order_id` is shown as "#<id>"; amounts in lei with a decimal
# comma; `lines` one "- <quantity> x <product name>: <unit price> lei" per line.
ORDER_EMAIL_SUBJECT = "Comanda #{order_id} a fost plasată"
ORDER_EMAIL_BODY = (
    "Bună, {full_name}!\n\n"
    "Comanda ta #{order_id} a fost plasată și plata a fost primită.\n\n"
    "Produse:\n{lines}\n\n"
    "Subtotal: {subtotal} lei\n"
    "Livrare: {shipping} lei\n"
    "Total: {total} lei\n\n"
    "Plătit cu cardul {brand} care se termină în {last4}.\n"
    "Livrare la: {full_name}, {street}, {city}, județul {county}, {postal_code}.\n"
    "Livrare estimată: {delivery_estimate}.\n\n"
    "Mulțumim!\nShopy"
)

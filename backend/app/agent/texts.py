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

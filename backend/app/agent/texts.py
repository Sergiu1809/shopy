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

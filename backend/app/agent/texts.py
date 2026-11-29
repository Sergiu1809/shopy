"""Fixed texts the assistant sends verbatim, never through the LLM (PATTERN-005; D-021).

Romanian, as every assistant reply. GH-21 adds its own texts here.
"""

# Both caps, per user and global (D-019; GH-20 B1): one neutral text.
LIMIT_REACHED = (
    "Asistentul nu mai poate răspunde astăzi: limita zilnică a fost atinsă."
    " Încearcă din nou mâine."
)

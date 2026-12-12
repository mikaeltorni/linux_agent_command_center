"""Declarative Codex model choices shared by ACC launcher selectors."""

PERSISTENT_MODEL = "gpt-6.3-astra"
PERSISTENT_EFFORT = "persistent"

# Fields: id, label, help text, aliases, number of supported reasoning tiers.
# The first seven are available to account-backed Codex; the rest are provider choices.
CODEX_MODELS = (
    (PERSISTENT_MODEL, "GPT-6.3 Astra", "default model; medium by default; max fixed reasoning", ("astra",), 5),
    ("gpt-6.2-astra", "GPT-6.2 Astra", "previous flagship; ultra reasoning", ("62astra",), 6),
    ("gpt-6.2-sol", "GPT-6.2 Sol", "medium by default; ultra reasoning", ("sol", "62sol"), 6),
    ("gpt-6-astra", "GPT-6 Astra", "legacy flagship", ("6astra", "6", "gpt-6"), 6),
    ("gpt-6.1-sol", "GPT-6.1 Sol", "legacy Sol; max reasoning", ("61sol", "gpt-6-sol"), 5),
    ("gpt-6-luna", "GPT-6 Luna", "max supported", ("luna", "6luna"), 5),
    ("gpt-6.1-terra", "GPT-6.1 Terra", "visual reasoning and computer use; max supported", ("terra", "61terra"), 5),
    ("gpt-5.5", "GPT-5.5", "recommended", (), 4),
    ("gpt-5.4", "GPT-5.4", "", (), 4),
    ("gpt-5.4-mini", "GPT-5.4 Mini", "", (), 4),
    ("gpt-5.3-codex-spark", "GPT-5.3 Codex Spark", "ChatGPT Pro research preview", (), 4),
)
CODEX_ACCOUNT_MODEL_COUNT = 7

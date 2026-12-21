"""Prompt for the optional LLM pass that suggests claim-bearing sentences."""

from app.prompts import BASE_SYSTEM_PROMPT

SYSTEM_PROMPT = (
    BASE_SYSTEM_PROMPT
    + """

Task: identify sentences in the document excerpt that state a specific financial or operating figure about the company
(revenue, growth, margins, EBITDA, debt, synergies, customer concentration, retention, churn, capex, free cash flow).

Respond with `quotes`: a list of sentences copied VERBATIM from the excerpt, character for character. Do not paraphrase,
merge, correct or complete a sentence, and never include a sentence that is not in the excerpt. Do not output numbers
yourself - only the exact sentences. If no sentence states a figure, return an empty list."""
)


def build_user_message(excerpt: str) -> str:
    return f"DOCUMENT EXCERPT:\n<<<BEGIN UNTRUSTED DOCUMENT EXCERPT>>>\n{excerpt}\n<<<END UNTRUSTED DOCUMENT EXCERPT>>>"

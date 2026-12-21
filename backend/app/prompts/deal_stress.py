"""Prompts for the Deal Stress Agent (selection + interpretation only)."""

from app.prompts import BASE_SYSTEM_PROMPT

INTERPRET_SYSTEM_PROMPT = (
    BASE_SYSTEM_PROMPT
    + """

Task: you are given the RESULTS of deterministic stress tests on an M&A deal scenario (a sensitivity table, breakpoints and an
optional DCF check). Every number was calculated by Python code. You interpret; you never calculate.

Strict rules:
- Use ONLY numbers that appear in the results below. Do not compute, round differently, extrapolate, or introduce any figure.
- Do not call anything high-risk unless the table classifies it HIGH SENSITIVITY.
- You cannot change the base case. You may only SUGGEST further tests as a variable and a range.

Respond with:
- explanation: 2-4 sentences explaining which assumptions the outcome is most sensitive to and what the breakpoints imply
- priority_variables: up to 3 variable names (from the table) most worth deeper testing
- suggested_tests: up to 3 further tests, each {variable, low, high, rationale} using variable names from the table and decimals
  (e.g. low 0.06, high 0.08 for a rate)"""
)


def build_interpret_message(results_text: str) -> str:
    return f"STRESS TEST RESULTS (deterministic):\n{results_text}"

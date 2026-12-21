"""Canonical financial concept -> candidate SEC us-gaap tag mapping.

SEC XBRL tag usage varies by company and by era (e.g. ASC 606 adoption
changed which revenue tag companies use). This mapping was built by
inspecting real Company Facts payloads for the 5 pilot companies (Apple,
Microsoft, Amazon, JPMorgan Chase, Coca-Cola) - see
data/dev-raw-sec-samples/ for the raw payloads used to derive it - not
copied from a generic reference list. Candidate tags are listed in
preference order (most modern/specific first); the parser uses the first
one present in a company's facts.

Every concept here is USD-denominated for this pilot (no per-share,
percentage, or shares-outstanding concepts) - see docs for why those are
out of scope for M2.2A.
"""

from __future__ import annotations

from dataclasses import dataclass

INCOME_STATEMENT = "income_statement"
BALANCE_SHEET = "balance_sheet"
CASH_FLOW = "cash_flow"


@dataclass(frozen=True)
class ConceptDefinition:
    code: str
    name: str
    statement_type: str
    candidate_tags: tuple[str, ...]
    # If True, this concept is required to consider ingestion of that
    # statement type meaningful at all (used to pick statement-level
    # provenance when multiple concepts share a period).
    is_anchor: bool = False


CANONICAL_CONCEPTS: tuple[ConceptDefinition, ...] = (
    # --- Income statement ---
    ConceptDefinition(
        code="revenue",
        name="Revenue",
        statement_type=INCOME_STATEMENT,
        candidate_tags=(
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "RevenueFromContractWithCustomerIncludingAssessedTax",
            "Revenues",
            "SalesRevenueNet",
            "InterestAndDividendIncomeOperating",  # banks (e.g. JPMorgan)
        ),
    ),
    ConceptDefinition(
        code="cost_of_revenue",
        name="Cost of Revenue",
        statement_type=INCOME_STATEMENT,
        candidate_tags=(
            "CostOfRevenue",
            "CostOfGoodsAndServicesSold",
            "CostOfGoodsSold",
        ),
    ),
    ConceptDefinition(
        code="gross_profit",
        name="Gross Profit",
        statement_type=INCOME_STATEMENT,
        candidate_tags=("GrossProfit",),
    ),
    ConceptDefinition(
        code="operating_income",
        name="Operating Income",
        statement_type=INCOME_STATEMENT,
        candidate_tags=("OperatingIncomeLoss",),
    ),
    ConceptDefinition(
        code="costs_and_expenses",
        name="Total Costs and Expenses",
        statement_type=INCOME_STATEMENT,
        candidate_tags=("CostsAndExpenses",),
    ),
    ConceptDefinition(
        code="pretax_income",
        name="Pre-tax Income",
        statement_type=INCOME_STATEMENT,
        candidate_tags=(
            "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
            "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
        ),
    ),
    ConceptDefinition(
        code="interest_expense",
        name="Interest Expense",
        statement_type=INCOME_STATEMENT,
        candidate_tags=("InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt"),
    ),
    ConceptDefinition(
        code="net_income",
        name="Net Income",
        statement_type=INCOME_STATEMENT,
        candidate_tags=("NetIncomeLoss", "ProfitLoss"),
        is_anchor=True,
    ),
    ConceptDefinition(
        code="eps",
        name="Earnings Per Share",
        statement_type=INCOME_STATEMENT,
        candidate_tags=("EarningsPerShareBasic", "EarningsPerShareDiluted"),
    ),
    ConceptDefinition(
        code="diluted_shares",
        name="Diluted Shares",
        statement_type=INCOME_STATEMENT,
        candidate_tags=("WeightedAverageNumberOfDilutedSharesOutstanding", "WeightedAverageNumberOfSharesOutstandingBasic"),
    ),
    # --- Balance sheet (instant facts, no start date) ---
    ConceptDefinition(
        code="cash_and_equivalents",
        name="Cash and Cash Equivalents",
        statement_type=BALANCE_SHEET,
        candidate_tags=(
            "CashAndCashEquivalentsAtCarryingValue",
            "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
        ),
    ),
    ConceptDefinition(
        code="total_assets",
        name="Total Assets",
        statement_type=BALANCE_SHEET,
        candidate_tags=("Assets",),
        is_anchor=True,
    ),
    ConceptDefinition(
        code="total_liabilities",
        name="Total Liabilities",
        statement_type=BALANCE_SHEET,
        candidate_tags=("Liabilities",),
    ),
    ConceptDefinition(
        code="stockholders_equity",
        name="Stockholders' Equity",
        statement_type=BALANCE_SHEET,
        candidate_tags=(
            "StockholdersEquity",
            "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
        ),
    ),
    ConceptDefinition(
        code="current_assets",
        name="Current Assets",
        statement_type=BALANCE_SHEET,
        candidate_tags=("AssetsCurrent",),
    ),
    ConceptDefinition(
        code="current_liabilities",
        name="Current Liabilities",
        statement_type=BALANCE_SHEET,
        candidate_tags=("LiabilitiesCurrent",),
    ),
    ConceptDefinition(
        code="total_debt",
        name="Total Debt",
        statement_type=BALANCE_SHEET,
        candidate_tags=(
            "DebtInstrumentCarryingAmount",
            "LongTermDebtAndCapitalLeaseObligations",
            "DebtAndCapitalLeaseObligations",
            # Explicit short-term + long-term total (e.g. Goldman Sachs, Super Micro).
            "DebtLongtermAndShorttermCombinedAmount",
        ),
    ),
    ConceptDefinition(
        code="current_debt",
        name="Current Debt",
        statement_type=BALANCE_SHEET,
        candidate_tags=(
            "LongTermDebtAndCapitalLeaseObligationsCurrent",
            "DebtCurrent",
            "LongTermDebtCurrent",
            "ShortTermBorrowings",
            # Current-portion tags some issuers use instead of the above (e.g. Illumina).
            "NotesPayableCurrent",
            "ConvertibleNotesPayableCurrent",
        ),
    ),
    ConceptDefinition(
        code="long_term_debt",
        name="Long-term Debt",
        statement_type=BALANCE_SHEET,
        candidate_tags=(
            "LongTermDebt",
            "LongTermDebtNoncurrent",
            # Unambiguous non-current borrowing tags used by issuers that do not use the two above
            # (convertible/senior notes, e.g. Akamai, Datadog, DoorDash, Dexcom, Palo Alto Networks,
            # Illumina, VeriSign, Arch Capital). Lower priority: they only fill periods the tags above
            # do not cover, so no existing figure changes. Deliberately NOT included: SeniorNotes,
            # NotesPayable, SecuredDebt/UnsecuredDebt, CommercialPaper and similar tags that are often
            # only one of several separate instruments - picking one would understate debt, and
            # summing overlapping tags would double-count.
            "LongTermNotesPayable",
            "ConvertibleLongTermNotesPayable",
            "ConvertibleDebtNoncurrent",
            "SeniorLongTermNotes",
        ),
    ),
    ConceptDefinition(
        code="preferred_stock",
        name="Preferred Stock",
        statement_type=BALANCE_SHEET,
        candidate_tags=("PreferredStockValue",),
    ),
    ConceptDefinition(
        code="minority_interest",
        name="Minority Interest",
        statement_type=BALANCE_SHEET,
        candidate_tags=("MinorityInterest",),
    ),
    # --- Cash flow ---
    ConceptDefinition(
        code="operating_cash_flow",
        name="Operating Cash Flow",
        statement_type=CASH_FLOW,
        candidate_tags=(
            "NetCashProvidedByUsedInOperatingActivities",
            "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
        ),
        is_anchor=True,
    ),
    ConceptDefinition(
        code="depreciation_and_amortization",
        name="Depreciation and Amortization",
        statement_type=CASH_FLOW,
        candidate_tags=(
            "DepreciationDepletionAndAmortization",
            "DepreciationAndAmortization",
        ),
    ),
    # Some issuers (e.g. Abbott Laboratories) never tag a single combined
    # D&A concept - only depreciation and intangible amortization
    # separately. These two feed a derived depreciation_and_amortization in
    # financial_data_access.load_values_by_period (same pattern as
    # total_debt from long_term_debt/current_debt).
    ConceptDefinition(
        code="depreciation",
        name="Depreciation",
        statement_type=CASH_FLOW,
        candidate_tags=("Depreciation",),
    ),
    ConceptDefinition(
        code="amortization_of_intangibles",
        name="Amortization of Intangible Assets",
        statement_type=CASH_FLOW,
        candidate_tags=("AmortizationOfIntangibleAssets",),
    ),
    ConceptDefinition(
        code="capital_expenditures",
        name="Capital Expenditures",
        statement_type=CASH_FLOW,
        candidate_tags=(
            "PaymentsToAcquirePropertyPlantAndEquipment",
            "PaymentsForCapitalExpenditures",
            "PaymentsToAcquireProductiveAssets",
            "PaymentsToAcquireOtherPropertyPlantAndEquipment",
            "PaymentsForCapitalImprovements",
            "PaymentsToAcquireOtherProductiveAssets",
        ),
    ),
    ConceptDefinition(
        code="investing_cash_flow",
        name="Investing Cash Flow",
        statement_type=CASH_FLOW,
        candidate_tags=(
            "NetCashProvidedByUsedInInvestingActivities",
            "NetCashProvidedByUsedInInvestingActivitiesContinuingOperations",
        ),
    ),
    ConceptDefinition(
        code="financing_cash_flow",
        name="Financing Cash Flow",
        statement_type=CASH_FLOW,
        candidate_tags=(
            "NetCashProvidedByUsedInFinancingActivities",
            "NetCashProvidedByUsedInFinancingActivitiesContinuingOperations",
        ),
    ),
)

CONCEPTS_BY_CODE: dict[str, ConceptDefinition] = {c.code: c for c in CANONICAL_CONCEPTS}

# Debt aliases that are only safe when the filing is not contradicting them (see
# parser._alias_debt_value_is_trustworthy). The primary tags are never guarded.
GUARDED_DEBT_TAGS: frozenset[str] = frozenset({
    "DebtLongtermAndShorttermCombinedAmount", "NotesPayableCurrent", "ConvertibleNotesPayableCurrent",
    "LongTermNotesPayable", "ConvertibleLongTermNotesPayable", "ConvertibleDebtNoncurrent", "SeniorLongTermNotes",
})

# Individual borrowing instruments DealRoom does NOT sum into total_debt. If one of these is reported for the same
# date alongside a guarded alias, the alias may be only one of several instruments (understating debt) or a total
# that is smaller than one of its own parts - so the alias value is rejected rather than trusted.
COMPETING_BORROWING_TAGS: tuple[str, ...] = (
    "SeniorNotes", "SecuredDebt", "UnsecuredDebt", "NotesPayable", "OtherBorrowings", "OtherShortTermBorrowings",
    "CommercialPaper", "LineOfCredit", "LongTermLineOfCredit", "SubordinatedDebt", "ConvertibleDebt", "ConvertibleNotesPayable",
    "LoansPayable", "SecuredLongTermDebt", "UnsecuredLongTermDebt", "ShortTermBankLoansAndNotesPayable",
    "MortgageLoansOnRealEstate", "BankLoans", "NotesAndLoansPayable",
)

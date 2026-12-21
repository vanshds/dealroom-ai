"""Deterministic financial analysis engine (M3.1).

Computes ratios/margins purely from the existing M2.1 financial tables -
no LLM involvement anywhere in this module, and no new tables or columns.
Every metric is either a Decimal result or an explicit `None` with a
`reason` string - a missing input concept, a zero denominator, or a data
model limitation (e.g. no current/non-current split on the balance sheet)
is never papered over by substituting a different, similarly-named concept.
That would be a subtler form of fabrication than an invented number, but
still fabrication: labeling one thing with another thing's name.

Basis for point-in-time ratios (ROE, ROA): this service uses the single
latest annual period's own ending balance-sheet figures, not an average of
beginning/ending balances. This is a documented simplification - a
two-period average is more precise but requires an extra period lookup and
isn't what most users mean by a "quick" ROE/ROA; if precision matters more
than simplicity for a given use case, that's a follow-up, not a defect here.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from app.schemas.financial_analysis import CompanyFinancialMetrics, MetricResult, PeriodRef
from app.services.financial_data_access import Period, load_values_by_period, explain_missing_net_debt_inputs
from app.services.market_data_service import get_latest_market_snapshot

# Concepts this service needs, by canonical code (matches
# app.integrations.sec.mapping.CANONICAL_CONCEPTS - not imported directly to
# avoid coupling this general-purpose analysis layer to the SEC adapter;
# any future non-SEC ingestion path landing in the same tables works too).
REVENUE = "revenue"
GROSS_PROFIT = "gross_profit"
OPERATING_INCOME = "operating_income"
NET_INCOME = "net_income"
TOTAL_ASSETS = "total_assets"
STOCKHOLDERS_EQUITY = "stockholders_equity"
OPERATING_CASH_FLOW = "operating_cash_flow"
CAPITAL_EXPENDITURES = "capital_expenditures"

# Concepts that were previously missing but are now mapped.
DEPRECIATION_AND_AMORTIZATION = "depreciation_and_amortization"
CURRENT_ASSETS = "current_assets"
CURRENT_LIABILITIES = "current_liabilities"
TOTAL_DEBT = "total_debt"
PREFERRED_STOCK = "preferred_stock"
MINORITY_INTEREST = "minority_interest"
CASH_AND_EQUIVALENTS = "cash_and_equivalents"

# Backward-compat reason strings — existing tests import these by name.
NO_CURRENT_ASSETS_LIABILITIES = "missing concept(s) for this period: current_assets, current_liabilities"
NO_DEPRECIATION_AMORTIZATION = "missing concept(s) for this period: depreciation_and_amortization"
NO_TOTAL_DEBT = "missing concept(s) for this period: total_debt"

def _period_ref(period: Period) -> PeriodRef:
    return PeriodRef(
        fiscal_year=period.fiscal_year,
        fiscal_period=period.fiscal_period,
        period_type=period.period_type,
        period_end=period.period_end,
    )


def _safe_div(numerator: Decimal | None, denominator: Decimal | None, denominator_name: str, as_of_date: datetime.date | None = None, source: str | None = None) -> MetricResult:
    if numerator is None or denominator is None:
        return MetricResult(value=None, reason="one or more required concepts are missing for this period", as_of_date=as_of_date, source=source)
    if denominator == 0:
        return MetricResult(value=None, reason=f"{denominator_name} is zero for this period", as_of_date=as_of_date, source=source)
    return MetricResult(value=numerator / denominator, as_of_date=as_of_date, source=source)


def _missing(concept_codes: tuple[str, ...], values: dict[str, Decimal]) -> str | None:
    missing = [c for c in concept_codes if c not in values]
    if not missing:
        return None
    return f"missing concept(s) for this period: {', '.join(missing)}"


def compute_company_metrics(db: Session, company_id: int) -> CompanyFinancialMetrics:
    by_period = load_values_by_period(db, company_id)

    annual_periods = sorted(
        (p for p in by_period if p.period_type == "annual"), key=lambda p: p.period_end, reverse=True
    )

    if not annual_periods:
        reason = "no annual financial period available for this company"
        empty = MetricResult(value=None, reason=reason)
        return CompanyFinancialMetrics(
            company_id=company_id,
            latest_period=None,
            prior_period=None,
            revenue_growth=empty,
            gross_profit_margin=empty,
            operating_margin=empty,
            net_margin=empty,
            ebitda_margin=empty,
            roe=empty,
            roa=empty,
            current_ratio=empty,
            debt_to_equity=empty,
            free_cash_flow=empty,
        )

    latest = annual_periods[0]
    prior = annual_periods[1] if len(annual_periods) >= 2 else None
    latest_values = by_period[latest]
    prior_values = by_period.get(prior) if prior else None

    # total_debt is derived (long_term_debt + current_debt, when the issuer
    # never tags a single total-debt concept) once, shared by every caller -
    # see financial_data_access.load_values_by_period's _resolve_total_debt.

    # Revenue growth: requires revenue in both the latest AND the prior
    # annual period - a single period can't show growth.
    fundamental_as_of = latest.period_end
    
    if prior_values is None:
        revenue_growth = MetricResult(
            value=None, reason="no prior annual period available for a growth comparison", as_of_date=fundamental_as_of
        )
    elif REVENUE not in latest_values or REVENUE not in prior_values:
        revenue_growth = MetricResult(
            value=None, reason=_missing((REVENUE,), latest_values if REVENUE not in latest_values else prior_values), as_of_date=fundamental_as_of
        )
    elif prior_values[REVENUE] == 0:
        revenue_growth = MetricResult(value=None, reason="prior-period revenue is zero", as_of_date=fundamental_as_of)
    else:
        revenue_growth = MetricResult(
            value=(latest_values[REVENUE] - prior_values[REVENUE]) / prior_values[REVENUE], as_of_date=fundamental_as_of
        )

    gross_profit_margin = (
        MetricResult(value=None, reason=_missing((GROSS_PROFIT, REVENUE), latest_values), as_of_date=fundamental_as_of)
        if _missing((GROSS_PROFIT, REVENUE), latest_values)
        else _safe_div(latest_values[GROSS_PROFIT], latest_values[REVENUE], "revenue", as_of_date=fundamental_as_of)
    )
    operating_margin = (
        MetricResult(value=None, reason=_missing((OPERATING_INCOME, REVENUE), latest_values), as_of_date=fundamental_as_of)
        if _missing((OPERATING_INCOME, REVENUE), latest_values)
        else _safe_div(latest_values[OPERATING_INCOME], latest_values[REVENUE], "revenue", as_of_date=fundamental_as_of)
    )
    net_margin = (
        MetricResult(value=None, reason=_missing((NET_INCOME, REVENUE), latest_values), as_of_date=fundamental_as_of)
        if _missing((NET_INCOME, REVENUE), latest_values)
        else _safe_div(latest_values[NET_INCOME], latest_values[REVENUE], "revenue", as_of_date=fundamental_as_of)
    )
    roe = (
        MetricResult(value=None, reason=_missing((NET_INCOME, STOCKHOLDERS_EQUITY), latest_values), as_of_date=fundamental_as_of)
        if _missing((NET_INCOME, STOCKHOLDERS_EQUITY), latest_values)
        else _safe_div(latest_values[NET_INCOME], latest_values[STOCKHOLDERS_EQUITY], "stockholders_equity", as_of_date=fundamental_as_of)
    )
    roa = (
        MetricResult(value=None, reason=_missing((NET_INCOME, TOTAL_ASSETS), latest_values), as_of_date=fundamental_as_of)
        if _missing((NET_INCOME, TOTAL_ASSETS), latest_values)
        else _safe_div(latest_values[NET_INCOME], latest_values[TOTAL_ASSETS], "total_assets", as_of_date=fundamental_as_of)
    )

    if _missing((OPERATING_CASH_FLOW, CAPITAL_EXPENDITURES), latest_values):
        free_cash_flow = MetricResult(
            value=None, reason=_missing((OPERATING_CASH_FLOW, CAPITAL_EXPENDITURES), latest_values), as_of_date=fundamental_as_of
        )
    else:
        free_cash_flow = MetricResult(
            value=latest_values[OPERATING_CASH_FLOW] - latest_values[CAPITAL_EXPENDITURES], as_of_date=fundamental_as_of
        )

    ebitda_val = None
    if not _missing((OPERATING_INCOME, DEPRECIATION_AND_AMORTIZATION), latest_values):
        ebitda_val = latest_values[OPERATING_INCOME] + latest_values[DEPRECIATION_AND_AMORTIZATION]
        ebitda = MetricResult(value=ebitda_val, as_of_date=fundamental_as_of, source="SEC derived")
    else:
        ebitda = MetricResult(value=None, reason=_missing((OPERATING_INCOME, DEPRECIATION_AND_AMORTIZATION), latest_values), as_of_date=fundamental_as_of)

    ebitda_margin = (
        MetricResult(value=None, reason=_missing((REVENUE,), latest_values), as_of_date=fundamental_as_of)
        if _missing((REVENUE,), latest_values)
        else (
            MetricResult(value=None, reason=ebitda.reason, as_of_date=fundamental_as_of)
            if ebitda_val is None
            else _safe_div(ebitda_val, latest_values[REVENUE], "revenue", as_of_date=fundamental_as_of)
        )
    )
    
    current_ratio = (
        MetricResult(value=None, reason=_missing((CURRENT_ASSETS, CURRENT_LIABILITIES), latest_values), as_of_date=fundamental_as_of)
        if _missing((CURRENT_ASSETS, CURRENT_LIABILITIES), latest_values)
        else _safe_div(latest_values[CURRENT_ASSETS], latest_values[CURRENT_LIABILITIES], "current_liabilities", as_of_date=fundamental_as_of)
    )
    
    debt_to_equity = (
        MetricResult(value=None, reason=_missing((TOTAL_DEBT, STOCKHOLDERS_EQUITY), latest_values), as_of_date=fundamental_as_of)
        if _missing((TOTAL_DEBT, STOCKHOLDERS_EQUITY), latest_values)
        else _safe_div(latest_values[TOTAL_DEBT], latest_values[STOCKHOLDERS_EQUITY], "stockholders_equity", as_of_date=fundamental_as_of)
    )

    # ---------------------------------------------------------
    # Valuation Metrics (Market Snapshot)
    # ---------------------------------------------------------
    snapshot = get_latest_market_snapshot(db, company_id)
    if snapshot and snapshot.market_cap is not None:
        val_date = snapshot.as_of_date
        val_source = snapshot.source_provider
        market_cap = snapshot.market_cap
        
        # P/E
        pe_reason = _missing((NET_INCOME,), latest_values) if not latest_values.get(NET_INCOME) else None
        pe_ratio = (
            MetricResult(value=None, reason=pe_reason or "one or more required concepts are missing for this period", as_of_date=val_date, source=val_source)
            if not latest_values.get(NET_INCOME)
            else _safe_div(market_cap, latest_values.get(NET_INCOME), "net_income", as_of_date=val_date, source=val_source)
        )

        # P/B
        pb_reason = _missing((STOCKHOLDERS_EQUITY,), latest_values) if not latest_values.get(STOCKHOLDERS_EQUITY) else None
        price_to_book = (
            MetricResult(value=None, reason=pb_reason or "one or more required concepts are missing for this period", as_of_date=val_date, source=val_source)
            if not latest_values.get(STOCKHOLDERS_EQUITY)
            else _safe_div(market_cap, latest_values.get(STOCKHOLDERS_EQUITY), "stockholders_equity", as_of_date=val_date, source=val_source)
        )

        # Net Debt
        if not _missing((TOTAL_DEBT, CASH_AND_EQUIVALENTS), latest_values):
            nd_val = latest_values[TOTAL_DEBT] - latest_values[CASH_AND_EQUIVALENTS]
            net_debt = MetricResult(value=nd_val, as_of_date=fundamental_as_of, source="SEC derived")
        else:
            nd_val = None
            net_debt = MetricResult(
                value=None, reason=explain_missing_net_debt_inputs(db, company_id, latest, latest_values), as_of_date=fundamental_as_of
            )

        # Enterprise Value
        #
        # preferred_stock and minority_interest are OPTIONAL balance-sheet
        # line items: an issuer with no preferred stock or no
        # non-controlling interest simply never tags that XBRL concept at
        # all - there is no "reported $0" fact to find, the same way a
        # balance sheet has no explicit "$0 preferred stock" line when none
        # exists. Treating their absence as "unavailable" would make EV
        # (and everything derived from it) unavailable for the large
        # majority of real companies, which is a worse fabrication-adjacent
        # outcome than the alternative: default each to $0 only when the
        # concept is absent from this period entirely. This is a
        # deliberate, documented exception to "never assume 0" - it does
        # not apply to total_debt/cash_and_equivalents/revenue/net_income,
        # which every operating company reports and where absence really
        # does mean "unavailable", never zero.
        preferred_stock_val = latest_values.get(PREFERRED_STOCK, Decimal(0))
        minority_interest_val = latest_values.get(MINORITY_INTEREST, Decimal(0))

        ev_val = market_cap + nd_val + preferred_stock_val + minority_interest_val if nd_val is not None else None

        if ev_val is not None:
            ev_to_revenue = (
                MetricResult(value=None, reason=_missing((REVENUE,), latest_values), as_of_date=val_date, source=val_source)
                if not latest_values.get(REVENUE)
                else _safe_div(ev_val, latest_values.get(REVENUE), "revenue", as_of_date=val_date, source=val_source)
            )

            ev_to_ebitda = (
                MetricResult(value=None, reason="ebitda missing", as_of_date=val_date, source=val_source)
                if ebitda_val is None
                else _safe_div(ev_val, ebitda_val, "ebitda", as_of_date=val_date, source=val_source)
            )

            equity_value = MetricResult(
                value=ev_val - latest_values[TOTAL_DEBT] - preferred_stock_val - minority_interest_val + latest_values[CASH_AND_EQUIVALENTS],
                as_of_date=val_date, source=val_source
            )
        else:
            reason = explain_missing_net_debt_inputs(db, company_id, latest, latest_values) or "Missing inputs for EV"
            ev_to_revenue = MetricResult(value=None, reason=reason, as_of_date=val_date, source=val_source)
            ev_to_ebitda = MetricResult(value=None, reason=reason, as_of_date=val_date, source=val_source)
            equity_value = MetricResult(value=None, reason=reason, as_of_date=val_date, source=val_source)
    else:
        empty_val = MetricResult(value=None, reason="No market snapshot or market cap available")
        pe_ratio = empty_val
        ev_to_revenue = empty_val
        ev_to_ebitda = empty_val
        price_to_book = empty_val
        net_debt = empty_val
        equity_value = empty_val

    return CompanyFinancialMetrics(
        company_id=company_id,
        latest_period=_period_ref(latest),
        prior_period=_period_ref(prior) if prior else None,
        revenue_growth=revenue_growth,
        gross_profit_margin=gross_profit_margin,
        operating_margin=operating_margin,
        net_margin=net_margin,
        ebitda=ebitda,
        ebitda_margin=ebitda_margin,
        roe=roe,
        roa=roa,
        current_ratio=current_ratio,
        debt_to_equity=debt_to_equity,
        free_cash_flow=free_cash_flow,
        pe_ratio=pe_ratio,
        ev_to_revenue=ev_to_revenue,
        ev_to_ebitda=ev_to_ebitda,
        price_to_book=price_to_book,
        net_debt=net_debt,
        equity_value=equity_value,
    )

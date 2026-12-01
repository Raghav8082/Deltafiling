from pathlib import Path

from .extraction import get_flow, get_flow_prior, get_instant, load_facts
from .math import (
    debt_to_equity,
    free_cash_flow,
    gross_margin,
    operating_margin,
    receivables_to_revenue,
    revenue_growth,
)


REVENUE = [
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "Revenues",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
    "SalesRevenueNet",
]
COST_OF_REVENUE = [
    "CostOfRevenue",
    "CostOfGoodsAndServicesSold",
    "CostOfGoodsSold",
    "CostOfServices",
]
OPERATING_INCOME = ["OperatingIncomeLoss"]
NET_INCOME       = ["NetIncomeLoss", "ProfitLoss"]
OP_CASH_FLOW     = ["NetCashProvidedByUsedInOperatingActivities"]
CAPEX            = ["PaymentsToAcquirePropertyPlantAndEquipment",
                    "PaymentsToAcquireProductiveAssets"]
RECEIVABLES      = ["AccountsReceivableNetCurrent", "ReceivablesNetCurrent"]
LONG_TERM_DEBT   = ["LongTermDebtNoncurrent", "LongTermDebt"]
SHORT_TERM_DEBT  = ["DebtCurrent", "LongTermDebtCurrent", "ShortTermBorrowings"]
EQUITY           = ["StockholdersEquity"]


def gather_inputs(facts, accn, end):
    return {
        "revenue":          get_flow(facts, REVENUE, accn, end, 350, 380),
        "prior_revenue":    get_flow_prior(facts, REVENUE, accn, end, 350, 380),
        "cost_of_revenue":  get_flow(facts, COST_OF_REVENUE, accn, end, 350, 380),
        "operating_income": get_flow(facts, OPERATING_INCOME, accn, end, 350, 380),
        "op_cash_flow":     get_flow(facts, OP_CASH_FLOW, accn, end, 350, 380),
        "capex":            get_flow(facts, CAPEX, accn, end, 350, 380),
        "receivables":      get_instant(facts, RECEIVABLES, accn, end),
        "long_term_debt":   get_instant(facts, LONG_TERM_DEBT, accn, end),
        "short_term_debt":  get_instant(facts, SHORT_TERM_DEBT, accn, end),
        "equity":           get_instant(facts, EQUITY, accn, end),
    }
def _debt_to_equity(i):
    if i["equity"] is None or i["equity"] <= 0:
        return None                       # negative equity makes the ratio meaningless
    total_debt = i["long_term_debt"] + i["short_term_debt"]
    return total_debt / i["equity"]

METRICS = {
    "gross_margin": {
        "formula": "(revenue - cost_of_revenue) / revenue",
        "required": ["revenue", "cost_of_revenue"],
        "optional": [],
        "fn": lambda i: gross_margin(i["revenue"], i["cost_of_revenue"]),
    },
    "operating_margin": {
        "formula": "operating_income / revenue",
        "required": ["operating_income", "revenue"],
        "optional": [],
        "fn": lambda i: operating_margin(i["operating_income"], i["revenue"]),
    },
    "revenue_growth": {
        "formula": "(revenue - prior_revenue) / prior_revenue",
        "required": ["revenue", "prior_revenue"],
        "optional": [],
        "fn": lambda i: revenue_growth(i["revenue"], i["prior_revenue"]),
    },
    "free_cash_flow": {
        "formula": "op_cash_flow - capex",
        "required": ["op_cash_flow", "capex"],
        "optional": [],
        "fn": lambda i: free_cash_flow(i["op_cash_flow"], i["capex"]),
    },
    "debt_to_equity": {
        "formula": "(long_term_debt + short_term_debt) / equity",
        "required": ["long_term_debt", "short_term_debt", "equity"],
        "optional": [],
        "fn": _debt_to_equity,
    },
    "receivables_to_revenue": {
        "formula": "receivables / revenue",
        "required": ["receivables", "revenue"],
        "optional": [],
        "fn": lambda i: receivables_to_revenue(i["receivables"], i["revenue"]),
    },
}

if __name__ == "__main__":
    facts_path = Path(__file__).resolve().parents[1] / "data" / "facts" / "0000320193.json"
    facts = load_facts(facts_path)
    print(compute_annual(facts, "0000320193-23-000106", "2023-09-30"))
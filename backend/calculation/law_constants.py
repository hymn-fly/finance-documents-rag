"""Rates fixed by law, not by any retrieved document.

Answers that use them must say so; calculators flag it through CalculationResult.uses_law_constants.
"""

# 이자소득세: 소득세 14% + 지방소득세(소득세의 10%).
INTEREST_INCOME_TAX_TOTAL_RATE = 0.154
INTEREST_INCOME_TAX_RATE = 0.14
LOCAL_INCOME_TAX_SHARE_OF_INCOME_TAX = 0.10

# 연체가산이자율 상한(%p)과 법정최고금리(%).
DELINQUENCY_ADD_ON_RATE_PCT = 3.0
LEGAL_MAX_INTEREST_RATE_PCT = 20.0

# rules.py

def cmda_rules(road_width_ft):

    if road_width_ft < 24:
        return {
            "cmda_approved": False,
            "reason": "Minimum 24 ft road required.",
            "max_floors_allowed": 0
        }

    elif 24 <= road_width_ft < 30:
        return {
            "cmda_approved": True,
            "max_floors": "G+1",
            "max_floors_allowed": 2,
            "building_type_allowed": "Individual House"
        }

    elif 30 <= road_width_ft < 40:
        return {
            "cmda_approved": True,
            "max_floors": "G+2",
            "max_floors_allowed": 3,
            "building_type_allowed": "Small Residential"
        }

    elif 40 <= road_width_ft < 60:
        return {
            "cmda_approved": True,
            "max_floors": "G+3/G+4",
            "max_floors_allowed": 5,
            "building_type_allowed": "Apartment"
        }

    else:
        return {
            "cmda_approved": True,
            "max_floors": "High-rise possible",
            "max_floors_allowed": None,  # ✅ unlimited
            "building_type_allowed": "Large Apartment/Commercial"
        }

def rera_rules(plot_size_sqm, total_units):
    if plot_size_sqm > 500 or total_units > 8:
        return {
            "rera_required": True,
            "escrow_70_percent_rule": True
        }
    else:
        return {
            "rera_required": False,
            "escrow_70_percent_rule": False
        }


def combined_compliance_engine(road_width_ft, plot_size_sqm, total_units):
    cmda_result = cmda_rules(road_width_ft)

    if not cmda_result.get("cmda_approved"):
        return {
            "final_status": "Construction Rejected",
            "reason": cmda_result.get("reason")
        }

    rera_result = rera_rules(plot_size_sqm, total_units)

    return {
        "final_status": "CMDA Eligible",
        "cmda_details": cmda_result,
        "rera_details": rera_result
    }
# ==========================================================
# TAX ENGINE — NEW REGIME (REPLACES OLD TAX COMPLIANCE AGENT)
# ==========================================================


# -------------------------------
# INCOME TAX (NEW REGIME)
# -------------------------------
def calculate_tax_new_regime(total_income: float) -> float:
    tax = 0

    if total_income > 1500000:
        tax += (total_income - 1500000) * 0.30
        total_income = 1500000

    if total_income > 1200000:
        tax += (total_income - 1200000) * 0.20
        total_income = 1200000

    if total_income > 900000:
        tax += (total_income - 900000) * 0.15
        total_income = 900000

    if total_income > 600000:
        tax += (total_income - 600000) * 0.10
        total_income = 600000

    if total_income > 300000:
        tax += (total_income - 300000) * 0.05

    # 4% Health & Education cess
    return tax * 1.04


# -------------------------------
# CAPITAL GAIN TAX
# -------------------------------
def calculate_capital_gain_tax(
    sale_value: float,
    purchase_cost: float,
    holding_period_months: int,
    other_income: float = 0
) -> float:

    profit = sale_value - purchase_cost

    if profit <= 0:
        return 0

    # LONG TERM CAPITAL GAIN (>= 24 months)
    if holding_period_months >= 24:
        tax = profit * 0.20
        return tax * 1.04  # cess

    # SHORT TERM CAPITAL GAIN
    total_income = other_income + profit
    return calculate_tax_new_regime(total_income)


# -------------------------------
# GST CALCULATION (REAL ESTATE)
# -------------------------------
def calculate_gst_payable(revenue: float) -> dict:
    """
    Residential construction assumed @ 5%
    (no ITC simplified model)
    """

    gst_output = revenue * 0.05
    input_credit = 0  # simplified assumption

    net_gst = max(gst_output - input_credit, 0)

    return {
        "gst_output": gst_output,
        "input_credit": input_credit,
        "net_gst_payable": net_gst
    }


# ==========================================================
# MASTER TAX WRAPPER (USED BY app.py ROUTE)
# ==========================================================
def calculate_tax_projection(owner_revenue: float,
                             builder_revenue: float):

    owner_income_tax = calculate_tax_new_regime(owner_revenue)
    builder_income_tax = calculate_tax_new_regime(builder_revenue)

    owner_gst = calculate_gst_payable(owner_revenue)
    builder_gst = calculate_gst_payable(builder_revenue)

    return {
        "owner": {
            "Tax_Payable": {
                "Income_Tax": owner_income_tax,
                "GST": owner_gst
            }
        },
        "builder": {
            "Tax_Payable": {
                "Income_Tax": builder_income_tax,
                "GST": builder_gst
            }
        }
    }
# core/county_registry.py

# Single source of truth for the Eastern Kenya counties covered by the early
# warning system. Import this everywhere instead of redefining the list.
COVERED_COUNTIES = [
    "Kitui", "Machakos", "Makueni", "Marsabit",
    "Isiolo", "Meru", "Embu", "Tharaka-Nithi",
]

HAZARD_BLUEPRINTS = {
    "Flooding & Landslides": {
        "cascading_effects": [
            "Farmland near rivers can be destroyed, causing food shortages.",
            "Malaria and waterborne diseases can spread quickly in standing water.",
            "Community wells and water sources can be contaminated, causing stomach illnesses.",
            "Mud and flash floods can block roads and cut off emergency help."
        ],
        "proactive_solutions": [
            "Build and reinforce sandbag dykes along riverbanks at risk of flooding.",
            "Give out insecticide-treated bed nets and spray homes to keep mosquitoes away.",
            "Build raised toilets and seal water wells in flood-prone areas to stop sewage leaking into them.",
            "Use terracing and plant deep-rooted grass on steep slopes to stop the ground from washing away."
        ]
    },
    "Severe Drought": {
        "cascading_effects": [
            "Crops that depend on rain can fail, leading to food shortages.",
            "Grazing land dries up, forcing livestock to move far and sometimes causing conflict.",
            "Children and families in rural areas are at higher risk of malnutrition.",
            "Households face water shortages and must walk long distances to unsafe water points."
        ],
        "proactive_solutions": [
            "Send farmers text-message advice on switching to crops that survive drought.",
            "Provide subsidized animal feed and vaccines before livestock become weak.",
            "Track underground water reserves and place water tankers at key drying points.",
            "Pay out livestock insurance and give emergency cash to affected families."
        ]
    },
    "Health & Vector Outbreak": {
        "cascading_effects": [
            "Rapid transmission of waterborne and vector-borne illnesses across rural wards.",
            "Increased pressure on local dispensaries and county referral clinics.",
            "Contamination of shallow wells and communal water pans.",
            "Reduced household productivity and school attendance during active outbreaks."
        ],
        "proactive_solutions": [
            "Deploy water-chlorination tablets and mobile water-quality testing teams.",
            "Distribute insecticide-treated nets and conduct targeted vector control.",
            "Activate community health promoters for early symptom screening and referral.",
            "Issue public hygiene and safe water-boiling advisories via SMS and local radio."
        ]
    },
    "Space Weather & Telemetry": {
        "cascading_effects": [
            "Temporary degradation of HF radio and satellite navigation accuracy.",
            "Intermittent delays in automated remote weather-station transmissions.",
            "Minor power-grid voltage fluctuations on long-distance transmission lines."
        ],
        "proactive_solutions": [
            "Verify redundant cellular/SMS alert gateways for field responders.",
            "Cache local telemetry readings on edge gateways until satellite links stabilize.",
            "Monitor geomagnetic storm bulletins for prolonged Kp >= 5 activity."
        ]
    },
    "Baseline Surveillance": {
        "cascading_effects": [
            "No acute environmental or epidemiological disruptions projected under current indicators.",
            "Routine seasonal soil-moisture and water-table drawdowns remain within normal bounds."
        ],
        "proactive_solutions": [
            "Continue routine satellite, climate, and community health surveillance.",
            "Maintain seasonal water-harvesting structures and soil-conservation terraces.",
            "Keep household emergency contacts updated for automated SMS alerts."
        ]
    }
}

# County-specific river basins used only when active flooding is detected in data
_COUNTY_RIVER_BASINS = {
    "Kitui": "the Ewaso Ng'iro and Tana tributary channels",
    "Isiolo": "the Ewaso Ng'iro River channels",
    "Makueni": "the Athi River sub-basin tracks",
    "Machakos": "the Athi and Tana watershed drainage lines",
    "Meru": "the Kathita and Thingithu river slopes",
    "Embu": "the Rupingazi and Thuci river valleys",
    "Tharaka-Nithi": "the Mutonga and Nithi river basins",
    "Marsabit": "seasonal lagga drainage channels",
}

def build_dynamic_threat_report(county: str, risk_level: str = "Low", explanation: dict = None) -> dict:
    """
    Synthesizes threat category, short board threat, full calamity label,
    plain-language causes, and mitigation actions from live feature deviations
    with domain-accurate physical thresholds.
    """
    explanation = explanation or {}
    drivers = explanation.get("drivers", {})
    dom = explanation.get("dominant_feature", "none")
    direction = explanation.get("direction", "stable")

    # Ignore sub-storm geomagnetic activity (NOAA G1 storm starts at Kp >= 5.0)
    kp_current = float((drivers.get("max_kp") or {}).get("current", 0.0))
    if dom == "max_kp" and kp_current < 5.0:
        non_space = {k: v for k, v in drivers.items() if k != "max_kp"}
        if non_space:
            dom = max(non_space, key=lambda k: abs(non_space[k]["z_score"]))
            dom_z = non_space[dom]["z_score"]
            direction = "spike" if dom_z >= 0.75 else "drop" if dom_z <= -0.75 else "stable"
        else:
            dom, direction = "none", "stable"

    d = drivers.get(dom, {})

    # 1. Heavy Rainfall / Flood Surge driven by live precipitation spike
    if dom == "rain" and direction == "spike":
        blueprint_key = "Flooding & Landslides"
        category = "climate"
        short_threat = "Heavy Rainfall & Flood Risk"
        full_calamity = "Flash Floods, Landslides & Water Contamination"
        main_causes = (
            f"Rainfall jumped {abs(d.get('pct_change', 0))}% above the 30-day average "
            f"({d.get('current', 0)} mm vs. {d.get('baseline_avg', 0)} mm), saturating soil and drainage paths."
        )

    # 2. Health / Outbreak Surge driven by live case-count spike
    elif dom == "total_cases" and direction == "spike":
        blueprint_key = "Health & Vector Outbreak"
        category = "health"
        short_threat = "Rising Waterborne & Mosquito Illnesses"
        full_calamity = "Rising Waterborne & Mosquito-Borne Illnesses"
        main_causes = (
            f"Reported clinic cases rose {abs(d.get('pct_change', 0))}% above the 30-day average "
            f"({int(d.get('current', 0))} cases vs. {int(d.get('baseline_avg', 0))} normal)."
        )

    # 3. Solar / Signal Disturbance (only when NOAA G1 storm Kp >= 5.0 is reached)
    elif dom == "max_kp" and direction == "spike" and kp_current >= 5.0:
        blueprint_key = "Space Weather & Telemetry"
        category = "space"
        short_threat = "Solar Activity & Signal Disruption"
        full_calamity = "Solar Storm & Communication Signal Interference"
        main_causes = (
            f"Solar storm activity reached G1+ level Kp {d.get('current', 0)} "
            f"(30-day average: {d.get('baseline_avg', 0)}), which may briefly disrupt radio and satellite links."
        )

    # 4. Rainfall Deficit / Heat Stress driven by live dry/heat shift
    elif (dom == "rain" and direction == "drop") or (dom in ("temp_max", "evapo") and direction == "spike"):
        blueprint_key = "Severe Drought"
        category = "climate"
        short_threat = "Low Rainfall & Dry Soil"
        full_calamity = (
            "Severe Dry Spell & Crop Moisture Shortage"
            if risk_level in ("Medium", "High")
            else "Low Rainfall & Dry Soil"
        )
        metric_label = {
            "rain": "rainfall",
            "temp_max": "daytime heat",
            "evapo": "soil moisture loss",
        }.get(dom, dom)
        main_causes = (
            f"Driven by {metric_label} shifting {d.get('pct_change', 0)}% from the 30-day average "
            f"({d.get('current', 0)} vs. {d.get('baseline_avg', 0)}), drying out topsoil faster than normal."
        )

    # 5. Stable / Normal Seasonal Conditions (or compound elevation without single-variable spike)
    else:
        rain_info = drivers.get("rain", {})
        temp_info = drivers.get("temp_max", {})
        cases_info = drivers.get("total_cases", {})
        if risk_level == "High":
            blueprint_key = "Health & Vector Outbreak"
            category = "health"
            short_threat = "Combined Weather & Health Alert"
            full_calamity = "Elevated Weather & Community Health Risk"
        elif risk_level == "Medium":
            blueprint_key = "Severe Drought"
            category = "climate"
            short_threat = "Moderate Dryness & Heat Watch"
            full_calamity = "Moderate Dryness & Heat Watch"
        else:
            blueprint_key = "Baseline Surveillance"
            category = "climate"
            short_threat = "Normal Seasonal Conditions"
            full_calamity = "Normal Seasonal Conditions — Routine Monitoring"

        if drivers:
            main_causes = (
                f"Monitored readings are tracking current seasonal patterns "
                f"(Rainfall: {rain_info.get('current', 0)} mm vs. {rain_info.get('baseline_avg', 0)} mm avg; "
                f"Max Temp: {temp_info.get('current', 0)}°C; Health cases: {int(cases_info.get('current', 0))})."
            )
        else:
            main_causes = (
                "Recent weather and community health readings remain within normal seasonal ranges "
                "with no sudden spikes detected."
            )

    base_blueprint = HAZARD_BLUEPRINTS[blueprint_key]
    river_asset = _COUNTY_RIVER_BASINS.get(county, "local seasonal river beds")
    localized_solutions = [
        f"Build and reinforce sandbag dykes along vulnerable bends of {river_asset}."
        if "sandbag dykes" in sol else sol
        for sol in base_blueprint["proactive_solutions"]
    ]

    return {
        "threat_category": category,
        "short_threat": short_threat,
        "primary_calamity": full_calamity,
        "vulnerability_drivers": main_causes,
        "main_causes": main_causes,
        "cascading_effects": list(base_blueprint["cascading_effects"]),
        "proactive_solutions": localized_solutions,
    }
    
def threat_category_for(county: str, risk_level: str = "Low", explanation: dict = None) -> tuple:
    """
    Returns (threat_category, primary_threat) from live anomaly drivers.
    Compatible with legacy callers passing only (county, risk_level).
    """
    report = build_dynamic_threat_report(county, risk_level, explanation)
    return report["threat_category"], report["short_threat"]


def calamity_for(county: str, risk_level: str = "Low", explanation: dict = None) -> str:
    """
    Returns the primary calamity label generated from live anomaly drivers.
    Compatible with legacy callers passing only (county, risk_level).
    """
    report = build_dynamic_threat_report(county, risk_level, explanation)
    return report["primary_calamity"]


def proactive_actions_for_risk(county: str, risk_level: str = "Low", explanation: dict = None) -> list:
    """
    Returns proactive mitigation actions derived from live anomaly drivers.
    """
    report = build_dynamic_threat_report(county, risk_level, explanation)
    return report.get("proactive_solutions", [])


def get_county_advisory(county_name: str, calculated_calamity: str = "", explanation: dict = None, risk_level: str = "Low") -> dict:
    """
    Generates actionable blueprints and cascading risks dynamically from live
    feature attribution while preserving the exact dictionary keys expected by templates.
    """
    report = build_dynamic_threat_report(county_name, risk_level, explanation)
    if calculated_calamity and not explanation:
        # Preserve caller-supplied historical calamity title when replaying old DB rows
        report["primary_calamity"] = calculated_calamity
    return report

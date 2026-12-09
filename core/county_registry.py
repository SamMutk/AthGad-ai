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
    data-driven main causes, and mitigation actions strictly from live feature
    deviations (Z-scores & deltas) produced by AthGadAnalyticsEngine.
    """
    explanation = explanation or {}
    dom = explanation.get("dominant_feature", "none")
    direction = explanation.get("direction", "stable")
    drivers = explanation.get("drivers", {})
    d = drivers.get(dom, {})

    # 1. Heavy Rainfall / Flood Surge driven by live precipitation spike
    if dom == "rain" and direction == "spike":
        blueprint_key = "Flooding & Landslides"
        category = "climate"
        short_threat = "Heavy Rainfall & Flood Surge"
        full_calamity = "Flash Floods, Severe Landslides & Waterborne Outbreaks"
        main_causes = (
            f"{county} County: Precipitation surged {abs(d.get('pct_change', 0))}% above the 30-day average "
            f"({d.get('current', 0)} mm vs. {d.get('baseline_avg', 0)} mm), increasing runoff and slope saturation."
        )

    # 2. Health / Outbreak Surge driven by live case-count spike
    elif dom == "total_cases" and direction == "spike":
        blueprint_key = "Health & Vector Outbreak"
        category = "health"
        short_threat = "Water Contamination & Vector Outbreak"
        full_calamity = "Waterborne & Vector-Borne Outbreak Escalation"
        main_causes = (
            f"{county} County: Reported health cases rose {abs(d.get('pct_change', 0))}% above the 30-day baseline "
            f"({int(d.get('current', 0))} cases vs. {int(d.get('baseline_avg', 0))} avg)."
        )

    # 3. Geomagnetic / Space-Weather Disturbance driven by live Kp spike
    elif dom == "max_kp" and direction == "spike":
        blueprint_key = "Space Weather & Telemetry"
        category = "space"
        short_threat = "Geomagnetic & Telemetry Disturbance"
        full_calamity = "Geomagnetic Storm & Satellite Telemetry Interference"
        main_causes = (
            f"{county} County: Geomagnetic Kp index spiked to {d.get('current', 0)} "
            f"(30-day avg: {d.get('baseline_avg', 0)}), elevating telemetry interference risk."
        )

    # 4. Rainfall Deficit / Heat / Evapotranspiration Stress driven by live dry/heat shift
    elif (dom == "rain" and direction == "drop") or (dom in ("temp_max", "evapo") and direction == "spike"):
        blueprint_key = "Severe Drought"
        category = "climate"
        short_threat = "Rainfall Deficit & Soil Moisture Loss"
        full_calamity = (
            "Severe Multi-Season Drought & Agricultural Deficits"
            if risk_level in ("Medium", "High")
            else "Rainfall Deficit & Soil Moisture Loss"
        )
        metric_label = {
            "rain": "rainfall",
            "temp_max": "maximum temperature",
            "evapo": "evapotranspiration",
        }.get(dom, dom)
        main_causes = (
            f"{county} County: Driven by {metric_label} shifting {d.get('pct_change', 0)}% "
            f"({d.get('current', 0)} vs. {d.get('baseline_avg', 0)} 30-day avg), accelerating surface drying."
        )

    # 5. Stable / Baseline Conditions (no anomalous feature deviation in data)
    else:
        rain_info = drivers.get("rain", {})
        temp_info = drivers.get("temp_max", {})
        cases_info = drivers.get("total_cases", {})
        if risk_level == "High":
            blueprint_key = "Health & Vector Outbreak"
            category = "health"
            short_threat = "Multi-Factor Elevated Risk Alert"
            full_calamity = "Compound Climate & Public Health Escalation"
        elif risk_level == "Medium":
            blueprint_key = "Severe Drought"
            category = "climate"
            short_threat = "Moderate Dryness & Thermal Watch"
            full_calamity = "Rainfall Deficit & Soil Moisture Loss"
        else:
            blueprint_key = "Baseline Surveillance"
            category = "climate"
            short_threat = "Normal Seasonal Conditions (Low Anomaly)"
            full_calamity = "Normal Seasonal Conditions — Routine Monitoring"

        if drivers:
            main_causes = (
                f"{county} County: Monitored indicators remain near 30-day baselines "
                f"(Rain: {rain_info.get('current', 0)} mm vs. {rain_info.get('baseline_avg', 0)} mm avg; "
                f"Max Temp: {temp_info.get('current', 0)}°C; Cases: {int(cases_info.get('current', 0))})."
            )
        else:
            main_causes = (
                f"{county} County: Active Isolation Forest telemetry shows {risk_level.lower()} "
                f"composite anomaly levels with no acute single-variable spike."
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

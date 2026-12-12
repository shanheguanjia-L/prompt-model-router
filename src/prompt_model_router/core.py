"""動作閘門、素材隔離與只升不降的保底判定。"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from os import PathLike

from . import __version__
from .i18n import translate
from .registry import _load_registry_fast, legacy_models, load_registry, recommendations, resolve_model, subagent_tier
from .text import detect_language, estimate_tokens, mask_quotes, matches, normalize, pattern, split_material

DOMAINS = ("coding", "writing", "analysis", "business_legal", "product_design", "general")


@dataclass
class Result:
    schema_version: str
    router_version: str
    level: str
    level_name: str
    score: int
    dimensions: dict
    signals: list
    escalations: list
    semantic_check_needed: bool
    thinking_effort: str
    subagent_tier: str
    models: dict
    advice: str
    token_estimate: int
    model_fit: dict
    recommendations: list
    domain: str
    domain_confidence: float
    secondary_domains: list
    intent: str
    input_lang: str
    output_lang: str
    warnings: list
    explicit_routing: bool
    floor_reasons: dict

    def to_dict(self) -> dict:
        return asdict(self)


def _intent(text: str) -> str:
    text = pattern("negated_transform").sub(" ", text)
    risky_action = (any(matches(key, text) for key in ("production", "risk_db", "risk_auth", "risk_money"))
                    and matches("destructive", text))
    # 概念、翻譯或禮貌開場不能吞掉另一個明確的高風險操作子句。
    # 只遮罩子句偵測中的引文；正式環境等強調引號仍可供風險比對。
    outside_quotes = mask_quotes(text)
    if matches("independent_action", outside_quotes) and (risky_action or matches("material_execute", outside_quotes)):
        return "action"
    if matches("chat", text) and not risky_action:
        return "chat"
    if matches("translate", text) and not matches("compound_action", text) and not matches("transform_other_action", text):
        return "translate"
    if matches("summarize", text) and not matches("compound_action", text) and not matches("transform_other_action", text):
        return "summarize"
    if matches("concept", text) and not matches("direct_edit", text):
        return "question"
    if matches("specific_advice", text) or (matches("health_safety", text) and matches("safety_action", text)):
        return "action"
    if matches("passive_question", text) and not matches("direct_edit", text) and not matches("decision", text):
        return "question"
    if risky_action or matches("material_execute", text) or matches("action", text) or matches("decision", text):
        return "action"
    if matches("question", text) or text.endswith(("?", "？")):
        return "question"
    has_risk = any(matches(key, text) for key in ("production", "risk_db", "risk_auth", "risk_money", "health_safety"))
    return "chat" if len(text) < 24 and not has_risk else "question"


def _domain_and_confidence(text: str, intent: str, manual_domain: str) -> tuple[str, list[str], float]:
    """一次掃描同時決定 domain、secondary_domains 與詞彙支持度。"""
    evidence = {d: len({m.group(0) for m in pattern("domain_" + d).finditer(text)})
                for d in DOMAINS[:-1]}
    found = [d for d in DOMAINS[:-1] if evidence[d] > 0]
    comm = matches("communication_task", text)
    pub = matches("public_statement", text)
    light_prod = matches("light_product", text)
    vague = matches("vague_fix", text)

    if comm:
        inferred, secondary = "writing", [d for d in found if d != "writing"]
    elif light_prod:
        inferred, secondary = "product_design", [d for d in found if d != "product_design"]
    elif vague:
        inferred, secondary = "coding", found
    elif pub:
        inferred, secondary = "writing", [d for d in found if d != "writing"]
    elif "business_legal" in found and intent == "translate":
        inferred, secondary = "business_legal", [d for d in found if d != "business_legal"]
    elif intent in ("summarize", "translate") and not found:
        inferred, secondary = "writing", []
    else:
        inferred, secondary = (found[0], found[1:]) if found else ("general", [])

    selected = inferred if manual_domain == "auto" else manual_domain
    if manual_domain != "auto":
        return selected, secondary, 1.0
    if comm or pub:
        evidence["writing"] += 1
    if light_prod:
        evidence["product_design"] += 1
    if vague:
        evidence["coding"] += 1
    return selected, secondary, round(evidence.get(selected, 0) / (1 + sum(evidence.values())), 4)


def evaluate(prompt: str, *, current_model=None, lang="auto", domain="auto", registry=None,
             override_level=None, vendors=None) -> Result:
    if not isinstance(prompt, str):
        raise TypeError("prompt")
    if lang not in ("auto", "en", "zh-TW", "zh-CN", "ja"):
        raise ValueError("lang")
    if domain != "auto" and domain not in DOMAINS:
        raise ValueError("domain")
    # 只分析有上限的資料，避免超大輸入造成不受控工作量。
    raw = prompt[:240000]
    instruction, material = split_material(raw)
    text = normalize(instruction)
    source = normalize(material[:64000])
    input_lang = detect_language(instruction)
    output_lang = (input_lang if input_lang != "und" else "en") if lang == "auto" else lang
    intent = _intent(text)
    explicit = matches("explicit_routing", text)
    selected, secondary, confidence = _domain_and_confidence(text, intent, domain)
    # 編輯、執行素材與對外聲明都會讓素材提供風險證據。
    execute_material = intent == "action" and matches("material_execute", text)
    risk_text = text
    if intent == "action" and (execute_material or matches("material_edit", text) or matches("public_statement", text)):
        risk_text += "\n" + source
    action_text = risk_text if execute_material else text
    floors = []
    # 純寫信只是在描述標的；混合請求中獨立的操作仍需完整風險檢查。
    pure_communication = matches("communication_task", text) and not matches("independent_action", text)
    if intent == "action" and not pure_communication:
        if matches("risk_db", risk_text) and (execute_material or matches("db_action", text)):
            floors.append("db_schema_change")
        if matches("risk_auth", risk_text) and matches("auth_action", text):
            floors.append("auth_security")
        if matches("risk_concurrency", risk_text) and matches("intermittent", risk_text) and matches("debug_action", text):
            floors.append("concurrency_heisenbug")
        if matches("production", risk_text) and matches("destructive", action_text):
            floors.append("prod_destructive")
        if matches("risk_money", risk_text) and matches("money_action", text):
            floors.append("money_logic")
        if matches("public_statement", text) and matches("public_risk", risk_text):
            floors.append("public_liability_statement")
        if matches("financial_data", risk_text) and matches("decision", text):
            floors.append("financial_decision")
        if matches("contract", risk_text) and matches("legal_action", text):
            floors.append("contract_legal_review")
        if matches("tax", risk_text) and matches("tax_action", text):
            floors.append("tax_compliance")
        if matches("flow_design", text) and matches("sensitive", risk_text):
            floors.append("privacy_minors_payment")
        if matches("health_safety", risk_text) and matches("safety_action", text):
            floors.append("health_safety_advice")
        if floors and matches("cross_system", text):
            floors.append("high_stakes_architecture")
        elif matches("cross_system", text) and matches("domain_coding", text) and matches("architecture_design", text):
            floors.append("high_stakes_architecture")
    rank = 1
    if intent == "action":
        rank = 1 if matches("light_task", text) else 2
        if matches("complex_task", text):
            rank = 3
    if intent == "question" and matches("explain_code", text):
        rank = 2
    if matches("formal_proof", text):
        rank = max(rank, 4)
        if domain == "auto" and selected == "general":
            selected = "analysis"
    floor_rank = 4 if any(f in floors for f in ("concurrency_heisenbug", "high_stakes_architecture")) else (3 if floors else 1)
    rank = max(rank, floor_rank)
    warnings = []
    if override_level is not None:
        requested = int(str(override_level).removeprefix("L"))
        if requested not in range(1, 5):
            raise ValueError("override_level")
        if requested < floor_rank:
            warnings.append("floor_override_rejected")
        rank = max(floor_rank, requested)
    tok = estimate_tokens(raw)
    density = min(10, 1 + tok["estimated_tokens"] // 150 + tok["code_blocks"])
    # v2 展示值：task_type、scope、reasoning、verification 依等級映射。
    # stakes 另看保底，density 另看輸入；score 為總和裁切到最終等級區間。
    dimensions = {"task_type": (4, 13, 20, 24)[rank-1], "scope": (2, 8, 13, 19)[rank-1],
                  "reasoning": (3, 8, 16, 25)[rank-1], "stakes": 13 if floors else (1 if rank == 1 else 5),
                  "verification": (1, 3, 7, 10)[rank-1], "density": density}
    score = min((24, 49, 74, 100)[rank-1], max((0, 25, 50, 75)[rank-1], sum(dimensions.values())))
    escalations = list(floors)
    if floors:
        escalations.append("high_stakes_floor")
    if "concurrency_heisenbug" in floors:
        escalations.append("concurrency_heisenbug_trap")
    loaded = _load_registry_fast(registry) if isinstance(registry, (str, PathLike)) or registry is None else registry
    resolved = resolve_model(current_model, loaded)
    tier = resolved["tier"]
    status = "unknown"
    if tier is not None:
        status = "underpowered" if (tier <= rank - 2 or tier < floor_rank) else ("overkill" if tier >= rank + 2 else "matched")
    fit = {"current_model": current_model, "current_tier": f"L{tier}" if tier else None,
           "tier": tier, "status": status, "message": translate(output_lang, "fit_" + status)}
    recs = recommendations(rank, loaded, vendors)
    for rec in recs:
        rec["label"] = translate(output_lang, "local") if rec["local"] else rec["model_id"]
    signals = [translate(output_lang, "intent_" + intent)]
    reasons = {f: translate(output_lang, f) for f in floors}
    signals += list(reasons.values())
    return Result("2.0", __version__, f"L{rank}", translate(output_lang, f"level_{rank}"), score,
                  dimensions, signals, escalations,
                  intent == "action" and rank <= 2 and matches("ambiguous", text),
                  translate(output_lang, f"thinking_{rank}"), subagent_tier(rank), legacy_models(rank, loaded),
                  translate(output_lang, f"advice_{rank}"), tok["estimated_tokens"], fit, recs, selected,
                  confidence, secondary, intent, input_lang, output_lang,
                  warnings, explicit, reasons)


def format_human(result: dict) -> str:
    lang = result["output_lang"]
    lines = [translate(lang, "human_result", **result)]
    lines.extend(f"{key}: {value}" for key, value in result["models"].items())
    lines.append(result["advice"])
    return "\n".join(lines)

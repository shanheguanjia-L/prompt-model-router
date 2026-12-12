"""動作閘門、素材隔離與只升不降的保底判定。"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from os import PathLike
import re

from . import __version__
from .i18n import translate
from .registry import legacy_models, load_registry, recommendations, resolve_model, subagent_tier
from .text import detect_language, estimate_tokens, matches, normalize, pattern, split_material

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
    if matches("chat", text):
        return "chat"
    if matches("translate", text) and not matches("compound_action", text) and not matches("transform_other_action", text):
        return "translate"
    if matches("summarize", text) and not matches("compound_action", text) and not matches("transform_other_action", text):
        return "summarize"
    if matches("concept", text) and not matches("direct_edit", text):
        return "question"
    if matches("specific_advice", text):
        return "action"
    if matches("passive_question", text) and not matches("direct_edit", text) and not matches("decision", text):
        return "question"
    if matches("action", text) or matches("decision", text):
        return "action"
    if matches("question", text) or text.endswith(("?", "？")):
        return "question"
    return "chat" if len(text) < 24 else "question"


def _domain(text: str, intent: str) -> tuple[str, list[str]]:
    found = [d for d in DOMAINS[:-1] if matches("domain_" + d, text)]
    if matches("communication_task", text):
        return "writing", [d for d in found if d != "writing"]
    if matches("light_product", text):
        return "product_design", [d for d in found if d != "product_design"]
    if matches("vague_fix", text):
        return "coding", found
    if matches("public_statement", text):
        return "writing", [d for d in found if d != "writing"]
    if "business_legal" in found and intent == "translate":
        return "business_legal", [d for d in found if d != "business_legal"]
    if intent == "summarize" and not found:
        return "writing", []
    if intent == "translate" and not found:
        return "writing", []
    return (found[0], found[1:]) if found else ("general", [])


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
    inferred, secondary = _domain(text, intent)
    selected = inferred if domain == "auto" else domain
    # 只有編輯素材本身的指示才會引用素材中的風險。
    risk_text = text
    if intent == "action" and (matches("material_edit", text) or matches("public_statement", text)):
        risk_text += "\n" + source
    floors = []
    if intent == "action" and not matches("communication_task", text):
        if matches("risk_db", risk_text) and matches("db_action", text):
            floors.append("db_schema_change")
        if matches("risk_auth", risk_text) and matches("auth_action", text):
            floors.append("auth_security")
        if matches("risk_concurrency", risk_text) and matches("intermittent", risk_text) and matches("debug_action", text):
            floors.append("concurrency_heisenbug")
        if matches("production", risk_text) and matches("destructive", text):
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
    rank = 1
    if intent == "action":
        rank = 1 if matches("light_task", text) else 2
        if matches("complex_task", text):
            rank = 3
    if intent == "question" and matches("explain_code", text):
        rank = 2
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
    dimensions = {"task_type": (4, 13, 20, 24)[rank-1], "scope": (2, 8, 13, 19)[rank-1],
                  "reasoning": (3, 8, 16, 25)[rank-1], "stakes": 13 if floors else (1 if rank == 1 else 5),
                  "verification": (1, 3, 7, 10)[rank-1], "density": density}
    score = min((24, 49, 74, 100)[rank-1], max((0, 25, 50, 75)[rank-1], sum(dimensions.values())))
    escalations = list(floors)
    if floors:
        escalations.append("high_stakes_floor")
    if "concurrency_heisenbug" in floors:
        escalations.append("concurrency_heisenbug_trap")
    loaded = load_registry(registry) if isinstance(registry, (str, PathLike)) or registry is None else registry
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
                  .95 if selected != "general" else .8, secondary, intent, input_lang, output_lang,
                  warnings, explicit, reasons)


def format_human(result: dict) -> str:
    lang = result["output_lang"]
    lines = [translate(lang, "human_result", **result)]
    lines.extend(f"{key}: {value}" for key, value in result["models"].items())
    lines.append(result["advice"])
    return "\n".join(lines)

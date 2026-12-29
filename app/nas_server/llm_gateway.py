"""
NAS Unified LLM Gateway & Smart Experience Distiller.
- All API keys stay strictly on NAS (never exposed to ops .exe clients).
- Supports Google Gemini (google-genai) & OpenAI-compatible endpoints (DeepSeek/Qwen/Claude proxies/etc.).
- Logs token usage per operator & model.
- Experience Distiller: evaluates operator chat feedback / decline reasons and ONLY saves
  genuinely reusable operational rules (skips chit-chat & one-off noise).
"""

import base64
import difflib
import json
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

import httpx

from db import DATA_DIR, get_conn, get_setting

ASSETS_DIR = DATA_DIR / "generated_assets"
ASSETS_DIR.mkdir(parents=True, exist_ok=True)


def _is_transient_llm_error(err: Exception) -> bool:
    s = str(err).lower()
    return any(k in s for k in ("429", "rate limit", "timeout", "timed out", "502", "503", "504", "connection", "temporarily", "overloaded", "unavailable"))


def _make_gemini_client(cfg: dict, timeout_ms: int = 60000):
    from google import genai
    from google.genai import types

    opts = {"timeout": timeout_ms}
    base_url = (cfg.get("base_url") or "").strip()
    if base_url:
        opts["base_url"] = base_url.rstrip("/")
    return genai.Client(api_key=cfg["api_key"], http_options=types.HttpOptions(**opts))


def _get_distill_model_config():
    """Prefer a cheap Flash/Mini/Haiku model for experience distillation instead of expensive Pro."""
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM llm_models WHERE enabled=1 AND api_key != '' AND model_type IN ('vision_fast', 'chat') ORDER BY id ASC"
    ).fetchall()
    conn.close()
    candidates = [dict(r) for r in rows]
    if not candidates:
        return None
    for r in candidates:
        mid = (r.get("model_id") or "").lower()
        if any(k in mid for k in ("flash", "mini", "haiku", "turbo", "lite")):
            return r
    for r in candidates:
        if r.get("model_type") == "vision_fast":
            return r
    return candidates[0]


def get_model_config(model_db_id: Optional[int] = None, model_type: str = "chat"):
    conn = get_conn()
    cur = conn.cursor()
    if model_db_id:
        row = cur.execute("SELECT * FROM llm_models WHERE id=? AND enabled=1", (model_db_id,)).fetchone()
    else:
        row = cur.execute(
            "SELECT * FROM llm_models WHERE model_type=? AND enabled=1 ORDER BY (CASE WHEN api_key != '' THEN 0 ELSE 1 END), is_default DESC, id ASC LIMIT 1",
            (model_type,),
        ).fetchone()
        # Fallback: if vision_fast has no API key configured yet, borrow default chat model if it has a key
        if model_type == "vision_fast" and (not row or not row["api_key"]):
            fallback = cur.execute(
                "SELECT * FROM llm_models WHERE model_type='chat' AND enabled=1 AND api_key != '' ORDER BY is_default DESC, id ASC LIMIT 1"
            ).fetchone()
            if fallback:
                row = fallback
    conn.close()
    return dict(row) if row else None


def log_usage(operator: str, model_cfg: dict, model_type: str, prompt_tokens: int, output_tokens: int):
    pt = int(prompt_tokens or 0)
    ot = int(output_tokens or 0)
    pin = float(model_cfg.get("price_input_per_1m") or 0.0)
    pout = float(model_cfg.get("price_output_per_1m") or 0.0)
    cost_est = round((pt / 1_000_000.0) * pin + (ot / 1_000_000.0) * pout, 6)
    conn = get_conn()
    conn.execute(
        "INSERT INTO token_usage (operator, model_name, model_type, prompt_tokens, output_tokens, cost_est) VALUES (?, ?, ?, ?, ?, ?)",
        (operator, model_cfg["name"], model_type, pt, ot, cost_est),
    )
    conn.commit()
    conn.close()


def get_active_experiences(platform: str, operator: str = "") -> str:
    """Split injected experiences clearly into Company Hard Redlines > Personal Playbooks (zero cross-operator pollution)."""
    conn = get_conn()
    rows = conn.execute(
        """SELECT platform, category, rule_text, COALESCE(scope,'company') AS scope,
                  COALESCE(exp_kind,'soft') AS exp_kind, COALESCE(rule_type,'rule') AS rule_type
           FROM experiences
           WHERE approved=1 AND COALESCE(deleted,0)=0
             AND (platform='ALL' OR UPPER(platform)=UPPER(?))
             AND (COALESCE(scope,'company')='company' OR (? != '' AND source_operator=?))
           ORDER BY CASE WHEN COALESCE(scope,'company')='company' THEN 0 ELSE 1 END,
                    CASE WHEN COALESCE(exp_kind,'soft')='hard' THEN 0 ELSE 1 END,
                    CASE WHEN COALESCE(rule_type,'rule')='anti_pattern' THEN 0 ELSE 1 END,
                    id DESC
           LIMIT 32""",
        (platform, operator or "", operator or ""),
    ).fetchall()
    conn.close()
    if not rows:
        return "（暂无沉淀经验）"

    rt_tag = {"rule": "平台红线", "anti_pattern": "🔴避坑反例", "playbook": "打法手法"}
    comp_lines, pers_lines = [], []
    for r in rows:
        kind_s = "硬经验" if r["exp_kind"] == "hard" else "软经验"
        tag = rt_tag.get(r["rule_type"], r["category"] or "规则")
        line = f"- [{r['platform']}/{tag}/{kind_s}] {r['rule_text']}"
        if r["scope"] == "company":
            comp_lines.append(line)
        else:
            pers_lines.append(line)

    blocks = []
    if comp_lines:
        blocks.append("【公司共享硬红线（最高优先级，严禁违背）】\n" + "\n".join(comp_lines[:20]))
    if pers_lines:
        blocks.append("【本运营个人经验与手法（红线内按本人习惯执行）】\n" + "\n".join(pers_lines[:15]))
    return "\n\n".join(blocks)


def call_chat_llm(
    operator: str,
    platform: str,
    messages: list,
    model_db_id: Optional[int] = None,
    image_b64: Optional[str] = None,
    model_type: str = "chat",
    custom_system_prompt: Optional[str] = None,
    reasoning_effort: Optional[str] = None,
) -> dict:
    cfg = get_model_config(model_db_id, model_type)
    if not cfg:
        return {"ok": False, "reply": "NAS 中控台尚未配置可用的对话模型，请联系老板在「模型与充值管理」中启用。"}

    if not cfg.get("api_key"):
        # Graceful demo fallback when boss hasn't filled API key yet
        last_user = next((m["content"] for m in reversed(messages) if m.get("role") == "user"), "")
        return {
            "ok": True,
            "demo_mode": True,
            "model": cfg["name"],
            "reply": (
                f"【演示模式 — 尚未在 NAS 填入 `{cfg['name']}` 的 API Key】\n"
                f"已收到你的反馈：「{last_user}」\n\n"
                f"当前已加载的 {platform} 经验库（公司共享 + 个人）共 {len([l for l in get_active_experiences(platform, operator).splitlines() if l.startswith('- ')])} 条有效规则。\n"
                f"老板在 NAS 中控台 →「模型网关配置」填入 API Key 后，即可启用真实大模型对话、自动巡检与软经验提炼（`@经验` 硬经验无需 Key 即可直接入库）。"
            ),
        }

    exp_block = get_active_experiences(platform, operator)
    system_prompt = custom_system_prompt or (
        f"你是公司跨境电商资深操盘手 AI 助手（当前平台：{platform}）。\n"
        f"必须严格遵守以下团队已沉淀的业务经验与第一性原理规则：\n{exp_block}\n"
        f"回答务必简洁、给可执行结论；若运营指出漏算或新平台规则，先确认并修正方案。"
    )

    provider = cfg["provider"]
    model_id = cfg["model_id"]

    try:
        last_err = None
        for attempt in range(3):
            try:
                if provider == "gemini":
                    from google.genai import types

                    client = _make_gemini_client(cfg, timeout_ms=60000)
                    contents = []
                    for m in messages:
                        role = "user" if m["role"] == "user" else "model"
                        contents.append(types.Content(role=role, parts=[types.Part.from_text(text=m["content"])]))
                    if image_b64:
                        img_bytes = base64.b64decode(image_b64)
                        contents[-1].parts.append(types.Part.from_bytes(data=img_bytes, mime_type="image/jpeg"))

                    resp = client.models.generate_content(
                        model=model_id,
                        contents=contents,
                        config=types.GenerateContentConfig(system_instruction=system_prompt),
                    )
                    usage = getattr(resp, "usage_metadata", None)
                    log_usage(
                        operator,
                        cfg,
                        model_type,
                        getattr(usage, "prompt_token_count", 0) if usage else 0,
                        getattr(usage, "candidates_token_count", 0) if usage else 0,
                    )
                    return {"ok": True, "model": cfg["name"], "reply": resp.text or ""}

                else:
                    # OpenAI-compatible (DeepSeek, Qwen, Claude relay, GPT, etc.)
                    from openai import OpenAI

                    bu = (cfg.get("base_url") or "").strip().rstrip("/")
                    if bu and not bu.endswith("/v1") and "/v1/" not in bu and not bu.endswith("/openai"):
                        # Bare domain like https://example.com -> auto-append /v1 so relays don't return HTML homepage
                        bu_parts = bu.split("://", 1)
                        if len(bu_parts) == 2 and "/" not in bu_parts[1]:
                            bu = bu + "/v1"

                    client = OpenAI(
                        api_key=cfg["api_key"],
                        base_url=bu or None,
                        timeout=95.0,
                        max_retries=0,
                    )
                    oai_msgs = [{"role": "system", "content": system_prompt}]
                    for m in messages:
                        oai_msgs.append({"role": m["role"], "content": m["content"]})
                    if image_b64:
                        oai_msgs[-1] = {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": messages[-1]["content"]},
                                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
                            ],
                        }
                    create_kw = {"model": model_id, "messages": oai_msgs}
                    if reasoning_effort:
                        re_val = str(reasoning_effort).strip().lower()
                        is_doubao = ("doubao" in model_id.lower()) or ("volces.com" in bu.lower())
                        if is_doubao and re_val in ("disabled", "off", "none", "minimal"):
                            create_kw["extra_body"] = {"thinking": {"type": "disabled"}}
                        elif re_val in ("disabled", "off", "none"):
                            create_kw["extra_body"] = {"reasoning_effort": "low"}
                        else:
                            create_kw["extra_body"] = {"reasoning_effort": re_val}
                    try:
                        resp = client.chat.completions.create(**create_kw)
                    except Exception as re_err:
                        err_l = str(re_err).lower()
                        if reasoning_effort and ("reasoning" in err_l or "thinking" in err_l or "extra" in err_l):
                            create_kw.pop("extra_body", None)
                            resp = client.chat.completions.create(**create_kw)
                        else:
                            raise
                    if isinstance(resp, str):
                        s = resp.strip()
                        if s.startswith("{"):
                            data = json.loads(s)
                            reply_txt = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
                            u = data.get("usage") or {}
                            log_usage(operator, cfg, model_type, u.get("prompt_tokens", 0), u.get("completion_tokens", 0))
                            return {"ok": True, "model": cfg["name"], "reply": reply_txt}
                        if "<html" in s.lower() or "<!doctype" in s.lower():
                            return {"ok": False, "model": cfg["name"], "reply": f"接口返回了网页 HTML（不是 API JSON），请检查 Base URL 是否少了 /v1（当前：{bu or '默认'}）"}
                        return {"ok": False, "model": cfg["name"], "reply": f"接口返回了非标准文本：{s[:180]}"}
                    usage = getattr(resp, "usage", None)
                    log_usage(
                        operator,
                        cfg,
                        model_type,
                        getattr(usage, "prompt_tokens", 0) if usage else 0,
                        getattr(usage, "completion_tokens", 0) if usage else 0,
                    )
                    return {"ok": True, "model": cfg["name"], "reply": resp.choices[0].message.content or ""}
            except Exception as e:
                last_err = e
                if attempt < 2 and _is_transient_llm_error(e):
                    time.sleep(1.5 * (2 ** attempt))
                    continue
                raise
        raise last_err
    except Exception as e:
        return {"ok": False, "model": cfg["name"], "reply": f"模型调用失败：{e}"}


def call_image_llm(operator: str, prompt: str, model_db_id: Optional[int] = None) -> dict:
    cfg = get_model_config(model_db_id, "image")
    if not cfg or not cfg.get("api_key"):
        return {"ok": False, "error": "NAS 尚未配置生图模型 API Key，请先在老板中控台填入。"}
    try:
        if cfg["provider"] == "gemini":
            from google.genai import types

            client = _make_gemini_client(cfg, timeout_ms=90000)
            resp = client.models.generate_content(
                model=cfg["model_id"],
                contents=prompt,
                config=types.GenerateContentConfig(response_modalities=["IMAGE"]),
            )
            for cand in resp.candidates or []:
                for part in cand.content.parts or []:
                    if getattr(part, "inline_data", None):
                        ext = "png" if "png" in (part.inline_data.mime_type or "") else "jpg"
                        fname = f"img_{datetime.now().strftime('%Y%m%d_%H%M%S')}.{ext}"
                        out_path = ASSETS_DIR / fname
                        out_path.write_bytes(part.inline_data.data)
                        log_usage(operator, cfg, "image", 500, 1000)
                        return {"ok": True, "file_path": str(out_path), "url": f"/api/assets/{fname}"}
            return {"ok": False, "error": "Gemini 生图模型未返回图像数据"}
        else:
            # OpenAI-compatible image generation endpoint (supports both b64_json AND url fallback)
            from openai import OpenAI

            client = OpenAI(api_key=cfg["api_key"], base_url=cfg["base_url"] or None, timeout=90.0)
            resp = client.images.generate(model=cfg["model_id"], prompt=prompt, response_format="b64_json", n=1)
            item = resp.data[0] if resp.data else None
            b64_data = getattr(item, "b64_json", None) if item else None
            img_url = getattr(item, "url", None) if item else None
            img_bytes = None
            if b64_data:
                img_bytes = base64.b64decode(b64_data)
            elif img_url:
                with httpx.Client(timeout=30.0, trust_env=False) as hc:
                    dr = hc.get(img_url)
                    if dr.status_code == 200 and dr.content:
                        img_bytes = dr.content
            if img_bytes:
                fname = f"img_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
                out_path = ASSETS_DIR / fname
                out_path.write_bytes(img_bytes)
                log_usage(operator, cfg, "image", 500, 1000)
                return {"ok": True, "file_path": str(out_path), "url": f"/api/assets/{fname}"}
            return {"ok": False, "error": "自定义生图接口未返回图像数据（b64_json/url 均为空）"}
    except Exception as e:
        return {"ok": False, "error": f"生图失败：{e}"}


def save_hard_experience(
    operator: str,
    platform: str,
    rule_text: str,
    scope: str = "personal",
    rule_type: str = "rule",
    category: str = "general",
) -> dict:
    """
    硬经验直通入库（运营输入 @经验 或老板手动录入）：
    不经大模型判断对错，直接生效入库；运营录入默认进本人个人库（不污染他人），老板录入进公司共享库。
    """
    txt = (rule_text or "").strip()
    if not txt:
        return {"ok": False, "error": "经验内容不能为空"}
    return _save_experience(
        platform=platform or "ALL",
        category=category or "general",
        rule_text=txt,
        operator=operator or "老板",
        exp_kind="hard",
        scope=scope if scope in ("company", "personal") else "personal",
        rule_type=rule_type if rule_type in ("rule", "anti_pattern", "playbook") else "rule",
        force_approved=True,
    )


def distill_experience_from_feedback(operator: str, platform: str, user_text: str) -> Optional[dict]:
    """
    软经验智能提炼器（4 条硬标准 + 冲突检测 + 个人库默认隔离）：
    1) 可复用（跨天/跨SKU） 2) 有明确「条件→动作/禁令」 3) 带适用边界 4) 有事实或结果支撑（含避坑反例）。
    - 闲聊、情绪抱怨、瞬时数据、废话鸡汤、未验证猜想一律丢弃 (keep: false)。
    - 默认仅写入该运营的个人库 (scope='personal')，避免不同运营手法互相污染；老板可一键晋升为公司共享。
    """
    text = (user_text or "").strip()
    if len(text) < 10:
        return None

    # Fetch existing active rules for conflict comparison
    existing_ctx = get_active_experiences(platform, operator)
    cfg = _get_distill_model_config()
    if cfg and cfg.get("api_key"):
        prompt = (
            "你是跨境电商「软经验提炼器」。请严格按以下 4 条硬标准判断运营原话是否值得提炼为软经验：\n"
            "1. 可复用性：跨天/跨SKU依然成立，不是一次性偶发事件或临时单量/库存数字；\n"
            "2. 可执行性：能写成「条件 → 动作/禁令（原因/后果）」，严禁收录“做好主图/提升转化”等空泛鸡汤；\n"
            "3. 有适用边界：明确适用平台/仓型/价格段；\n"
            "4. 有事实或结果支撑：平台机制、财务实证、或实操验证过的有效打法/踩坑反例（未验证猜想不收录）。\n\n"
            "若不满足以上标准（闲聊、情绪、个案、瞬时数字、鸡汤、日程提醒），直接返回：{\"keep\": false}\n"
            "若满足，提炼成 1 句精炼规范（格式：条件 + 动作/禁令 + 原因），并对照【已有经验】检查是否与旧规则矛盾，返回严格 JSON：\n"
            "{\"keep\": true, \"platform\": \"当前平台或ALL\", \"category\": \"pricing|inventory|promo|fulfillment|seo\", "
            "\"rule_type\": \"rule(平台硬规则) | anti_pattern(避坑踩雷反例) | playbook(个人手法)\", "
            "\"rule\": \"...\", \"conflict_with\": \"若与已有某条规则矛盾，用一句话写出冲突点，否则留空字符串\"}\n\n"
            f"【已有经验参考】\n{existing_ctx[:2000]}\n\n"
            f"当前平台：{platform}\n运营原话：{text}"
        )
        res = call_chat_llm(operator, platform, [{"role": "user", "content": prompt}], cfg["id"], model_type="distill")
        raw = res.get("reply", "")
        try:
            start = raw.find("{")
            end = raw.rfind("}") + 1
            if start >= 0 and end > start:
                parsed = json.loads(raw[start:end])
                if parsed.get("keep") and parsed.get("rule"):
                    rt = parsed.get("rule_type") or "playbook"
                    if rt not in ("rule", "anti_pattern", "playbook"):
                        rt = "playbook"
                    return _save_experience(
                        parsed.get("platform") or platform,
                        parsed.get("category") or "general",
                        parsed["rule"],
                        operator,
                        exp_kind="soft",
                        scope="personal",
                        rule_type=rt,
                        conflict_note=(parsed.get("conflict_with") or "").strip()[:200],
                    )
        except Exception:
            pass
        return None

    # Heuristic fallback in demo mode (no API key yet)
    keywords = ["补贴", "运费", "虚标", "活动", "红线", "佣金", "扣费", "阶梯", "30天", "最低价", "规则", "不能", "必须", "漏算", "亏本", "踩坑", "严禁"]
    if any(k in text for k in keywords):
        rt = "anti_pattern" if any(k in text for k in ("亏", "踩坑", "严禁", "不能", "不要", "别")) else "playbook"
        return _save_experience(
            platform, "general", f"[待审核软经验] {text[:180]}", operator,
            exp_kind="soft", scope="personal", rule_type=rt,
        )
    return None


def _norm_rule(s: str) -> str:
    return re.sub(r"[\s，。、；：！？,.;:!?\-\[\]()（）\"'“”‘’]+", "", (s or "").lower())


def _save_experience(
    platform: str,
    category: str,
    rule_text: str,
    operator: str,
    exp_kind: str = "soft",
    scope: str = "personal",
    rule_type: str = "rule",
    conflict_note: str = "",
    force_approved: bool = False,
) -> dict:
    need_review = str(get_setting("exp_require_review", 0)) in ("1", "True", "true")
    approved = 1 if (force_approved or exp_kind == "hard" or not need_review) else 0
    conn = get_conn()
    cur = conn.cursor()

    # Deduplicate against active rules in the same scope (or company rules) for same platform/ALL
    norm_new = _norm_rule(rule_text)
    existing = cur.execute(
        """SELECT id, platform, category, rule_text, approved, COALESCE(scope,'company') AS scope,
                  COALESCE(exp_kind,'soft') AS exp_kind, COALESCE(rule_type,'rule') AS rule_type
           FROM experiences
           WHERE COALESCE(deleted,0)=0
             AND (platform='ALL' OR UPPER(platform)=UPPER(?))
             AND (COALESCE(scope,'company')='company' OR source_operator=?)
           ORDER BY id DESC LIMIT 120""",
        (platform, operator),
    ).fetchall()
    for r in existing:
        norm_old = _norm_rule(r["rule_text"])
        if not norm_old:
            continue
        if norm_new == norm_old or (len(norm_new) >= 8 and (norm_new in norm_old or norm_old in norm_new)):
            conn.close()
            return {
                "id": r["id"], "platform": r["platform"], "category": r["category"],
                "rule_text": r["rule_text"], "approved": r["approved"],
                "scope": r["scope"], "exp_kind": r["exp_kind"], "rule_type": r["rule_type"],
                "deduped": True,
            }
        if difflib.SequenceMatcher(None, norm_new, norm_old).ratio() >= 0.72:
            conn.close()
            return {
                "id": r["id"], "platform": r["platform"], "category": r["category"],
                "rule_text": r["rule_text"], "approved": r["approved"],
                "scope": r["scope"], "exp_kind": r["exp_kind"], "rule_type": r["rule_type"],
                "deduped": True,
            }

    cur.execute(
        """INSERT INTO experiences (platform, category, rule_text, source_operator, approved, exp_kind, scope, rule_type, conflict_note, deleted)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)""",
        (platform, category, rule_text, operator, approved, exp_kind, scope, rule_type, conflict_note),
    )
    exp_id = cur.lastrowid
    conn.commit()
    conn.close()
    return {
        "id": exp_id, "platform": platform, "category": category, "rule_text": rule_text,
        "approved": approved, "exp_kind": exp_kind, "scope": scope, "rule_type": rule_type,
        "conflict_note": conflict_note,
    }

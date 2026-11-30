"""OpenAI 兼容接口：补全书目元数据与文件名建议。"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from .catalog import get_book
from .db import Database
from .paths import FORMAT_RANK, leaf_name

_DEFAULT_BASE = "https://api.openai.com/v1"
_DEFAULT_MODEL = "gpt-4o-mini"
_INVISIBLE = re.compile(r"[\u200b-\u200d\uFEFF\u00A0]")


def sanitize_api_key(raw: str | None) -> str:
    """去掉粘贴带来的不可见字符、引号、Bearer 前缀。"""
    key = _INVISIBLE.sub("", str(raw or "")).strip()
    if (key.startswith('"') and key.endswith('"')) or (key.startswith("'") and key.endswith("'")):
        key = key[1:-1].strip()
    if key.lower().startswith("bearer "):
        key = key[7:].strip()
    return key


def read_ai_config(db: Database) -> dict:
    base = (db.setting("ai_base_url") or _DEFAULT_BASE).strip().rstrip("/")
    model = (db.setting("ai_model") or _DEFAULT_MODEL).strip() or _DEFAULT_MODEL
    key = sanitize_api_key(db.setting("ai_api_key"))
    return {
        "ai_base_url": base,
        "ai_model": model,
        "ai_api_key_set": bool(key),
        "ai_enabled": bool(key and base and model),
    }


def _api_key(db: Database) -> str:
    return sanitize_api_key(db.setting("ai_api_key"))


def _chat_url(base: str) -> str:
    root = (base or _DEFAULT_BASE).rstrip("/")
    if root.endswith("/chat/completions"):
        return root
    # DeepSeek 官方示例可用 https://api.deepseek.com 或 …/v1
    return f"{root}/chat/completions"


def _format_ai_http_error(status: int, body: str, base: str) -> str:
    text = (body or "").strip()
    lowered = text.lower()
    if status == 401 or "authentication" in lowered or "invalid" in lowered and "api key" in lowered:
        hint = "请核对 API Key 是否完整、未过期；DeepSeek 需在平台重新复制 Key。"
        if "deepseek" in base.lower():
            hint += " 接口地址填 https://api.deepseek.com 或 https://api.deepseek.com/v1，模型如 deepseek-chat。"
        return f"AI 鉴权失败（{status}）：Key 无效或无权访问。{hint}"
    detail = text[:240] if text else "无响应正文"
    return f"AI 接口错误 {status}：{detail}"


def _safe_json(text: str) -> dict:
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        matched = re.search(r"\{.*\}", raw, re.S)
        if not matched:
            raise ValueError("模型返回的不是 JSON")
        data = json.loads(matched.group(0))
    if not isinstance(data, dict):
        raise ValueError("模型返回的 JSON 不是对象")
    return data


def _current_filename(book: dict) -> str:
    files = book.get("files") or []
    primary = next((item for item in files if item.get("is_primary")), None)
    target = primary or (files[0] if files else None)
    if not target:
        return leaf_name(book.get("relative_path") or "")
    return leaf_name(target.get("relative_path") or "")


def _stem(name: str) -> str:
    text = (name or "").strip()
    if not text:
        return ""
    lower = text.lower()
    for ext in FORMAT_RANK:
        if lower.endswith(ext):
            return text[: -len(ext)]
    if "." in text:
        return text.rsplit(".", 1)[0]
    return text


def build_suggestion_prompt(book: dict) -> list[dict[str, str]]:
    filename = _current_filename(book)
    payload = {
        "title": book.get("title") or "",
        "authors": book.get("authors") or [],
        "tags": book.get("tags") or [],
        "series": book.get("series") or "",
        "series_index": book.get("series_index") or "",
        "publisher": book.get("publisher") or "",
        "isbn": book.get("isbn") or "",
        "description": (book.get("description") or "")[:1200],
        "relative_path": book.get("relative_path") or "",
        "filename": filename,
        "primary_format": book.get("primary_format") or "",
        "metadata_source": book.get("metadata_source") or "",
    }
    system = (
        "你是中文电子书编目助手。根据给定书目与文件路径，补全或修正元数据。"
        "优先输出规范中文书名；若当前是拼音/乱码，尽量还原为汉字。"
        "不要编造无法从信息合理推断的 ISBN。"
        "filename 只给不含扩展名的新文件名，适合 Windows，不要含路径分隔符。"
        "只返回 JSON，字段：title, authors(数组), tags(数组), series, series_index, "
        "publisher, isbn, description, filename。"
    )
    user = "请补全这本书的元数据与文件名：\n" + json.dumps(payload, ensure_ascii=False, indent=2)
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def normalize_suggestion(data: dict, book: dict) -> dict:
    authors = data.get("authors") or []
    if isinstance(authors, str):
        authors = [part.strip() for part in re.split(r"[、,，;/]", authors) if part.strip()]
    tags = data.get("tags") or []
    if isinstance(tags, str):
        tags = [part.strip() for part in re.split(r"[、,，;/]", tags) if part.strip()]
    filename = str(data.get("filename") or "").strip()
    filename = filename.replace("\\", "/").split("/")[-1]
    for ext in list(FORMAT_RANK) + [".txt", ".opf"]:
        if filename.lower().endswith(ext):
            filename = filename[: -len(ext)]
            break
    current = _stem(_current_filename(book))
    return {
        "title": str(data.get("title") or book.get("title") or "").strip(),
        "authors": [str(item).strip() for item in authors if str(item).strip()],
        "tags": [str(item).strip() for item in tags if str(item).strip()],
        "series": str(data.get("series") or "").strip(),
        "series_index": str(data.get("series_index") or "").strip(),
        "publisher": str(data.get("publisher") or "").strip(),
        "isbn": str(data.get("isbn") or "").strip(),
        "description": str(data.get("description") or "").strip(),
        "filename": filename or current,
        "current_filename": current,
    }


def _resolve_credentials(db: Database, overrides: dict | None = None) -> tuple[str, str, str]:
    overrides = overrides or {}
    saved = read_ai_config(db)
    base = str(overrides.get("ai_base_url") or saved["ai_base_url"] or _DEFAULT_BASE).strip().rstrip("/")
    model = str(overrides.get("ai_model") or saved["ai_model"] or _DEFAULT_MODEL).strip() or _DEFAULT_MODEL
    key = sanitize_api_key(overrides.get("ai_api_key")) or _api_key(db)
    if not base:
        raise ValueError("请填写 AI 接口地址")
    if not model:
        raise ValueError("请填写模型名称")
    if not key:
        raise ValueError("请填写 API Key")
    return base, model, key


def _post_chat(base: str, model: str, key: str, messages: list[dict], *, temperature: float = 0.2, json_object: bool = False, timeout: float = 30.0) -> dict[str, Any]:
    key = sanitize_api_key(key)
    body: dict[str, Any] = {
        "model": model,
        "temperature": temperature,
        "messages": messages,
    }
    if json_object:
        body["response_format"] = {"type": "json_object"}
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }
    try:
        with httpx.Client(timeout=timeout) as client:
            response = client.post(_chat_url(base), headers=headers, json=body)
    except httpx.HTTPError as exc:
        raise ValueError(f"调用 AI 失败：{exc}") from exc
    if response.status_code >= 400:
        raise ValueError(_format_ai_http_error(response.status_code, response.text, base))
    try:
        return response.json()
    except ValueError as exc:
        raise ValueError("AI 返回格式无效") from exc


def verify_ai_config(db: Database, overrides: dict | None = None) -> dict:
    """发一条最小请求，确认接口地址、Key、模型可用。"""
    base, model, key = _resolve_credentials(db, overrides)
    payload = _post_chat(
        base,
        model,
        key,
        [
            {"role": "system", "content": "你是连通性检查助手。"},
            {"role": "user", "content": "只回复：ok"},
        ],
        temperature=0,
        json_object=False,
        timeout=25.0,
    )
    try:
        content = str(payload["choices"][0]["message"]["content"] or "").strip()
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError("AI 返回格式无效") from exc
    if not content:
        raise ValueError("AI 返回内容为空")
    return {
        "ok": True,
        "ai_base_url": base,
        "ai_model": model,
        "message": "配置通过",
        "reply": content[:80],
    }


def suggest_book_metadata(db: Database, book_id: int, settings_db: Database | None = None) -> dict:
    # AI 配置只存在主库（book.db）；shelf 等分库只提供书目
    base, model, key = _resolve_credentials(settings_db or db)
    book = get_book(db, book_id)
    messages = build_suggestion_prompt(book)
    payload = _post_chat(base, model, key, messages, temperature=0.2, json_object=True, timeout=60.0)
    try:
        content = payload["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise ValueError("AI 返回格式无效") from exc
    data = _safe_json(content)
    suggestion = normalize_suggestion(data, book)
    suggestion["model"] = model
    return suggestion

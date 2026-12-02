"""OpenAI 兼容接口：补全书目元数据与文件名建议。"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from .catalog import get_book
from .db import Database
from .paths import leaf_name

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


def build_suggestion_prompt(book: dict) -> list[dict[str, str]]:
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
        "filename": _current_filename(book),
        "primary_format": book.get("primary_format") or "",
        "metadata_source": book.get("metadata_source") or "",
    }
    system = (
        "你是中文电子书编目助手。根据给定书目与文件路径，补全或修正元数据。"
        "优先输出规范中文书名；若当前是拼音/乱码，尽量还原为汉字。"
        "不要编造无法从信息合理推断的 ISBN。"
        "不要建议或输出文件名；磁盘文件名不会修改。"
        "只返回 JSON，字段：title, authors(数组), tags(数组), series, series_index, "
        "publisher, isbn, description。"
    )
    user = "请补全这本书的元数据：\n" + json.dumps(payload, ensure_ascii=False, indent=2)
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
    return {
        "title": str(data.get("title") or book.get("title") or "").strip(),
        "authors": [str(item).strip() for item in authors if str(item).strip()],
        "tags": [str(item).strip() for item in tags if str(item).strip()],
        "series": str(data.get("series") or "").strip(),
        "series_index": str(data.get("series_index") or "").strip(),
        "publisher": str(data.get("publisher") or "").strip(),
        "isbn": str(data.get("isbn") or "").strip(),
        "description": str(data.get("description") or "").strip(),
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


_FIELD_LABELS = {
    "title": "书名",
    "authors": "作者",
    "tags": "标签",
    "series": "丛书",
    "series_index": "丛书序号",
    "publisher": "出版社",
    "isbn": "ISBN",
    "description": "简介",
}


def _meta_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return "、".join(str(item).strip() for item in value if str(item).strip())
    return str(value).strip()


def _book_meta_snapshot(book: dict) -> dict:
    return {
        "title": _meta_text(book.get("title")),
        "authors": list(book.get("authors") or []),
        "tags": list(book.get("tags") or []),
        "series": _meta_text(book.get("series")),
        "series_index": _meta_text(book.get("series_index")),
        "publisher": _meta_text(book.get("publisher")),
        "isbn": _meta_text(book.get("isbn")),
        "description": _meta_text(book.get("description")),
    }


def _diff_meta(before: dict, after: dict) -> list[dict]:
    changes: list[dict] = []
    for key, label in _FIELD_LABELS.items():
        old = _meta_text(before.get(key))
        new = _meta_text(after.get(key))
        if old == new:
            continue
        changes.append({"field": key, "label": label, "before": old or "—", "after": new or "—"})
    return changes


def apply_ai_fix_batch(
    db: Database,
    book_ids: list[int],
    settings_db: Database | None = None,
    on_progress=None,
    runner=None,
) -> dict:
    """批量调用 AI 匹配元数据，写入索引并回写主格式/OPF。"""
    from .catalog import update_book

    ids = [int(item) for item in book_ids]
    if not ids:
        raise ValueError("请先选择图书")
    # 提前校验 AI 配置，避免任务一上来就整批失败
    _resolve_credentials(settings_db or db)

    updated = 0
    written = 0
    unchanged = 0
    failed: list[dict] = []
    changes: list[dict] = []
    stopped = False
    total = len(ids)
    last_change: dict | None = None

    def report(done: int) -> None:
        if on_progress:
            on_progress(
                {
                    "phase": "ai_fix",
                    "done": done,
                    "total": total,
                    "updated": updated,
                    "written": written,
                    "failed": len(failed),
                    "unchanged": unchanged,
                    "change": last_change,
                    "changes": changes[-20:],
                }
            )

    report(0)
    for index, book_id in enumerate(ids, start=1):
        if runner is not None and runner.checkpoint() == "cancelled":
            stopped = True
            break
        last_change = None
        try:
            before_book = get_book(db, book_id)
            before = _book_meta_snapshot(before_book)
            suggestion = suggest_book_metadata(db, book_id, settings_db=settings_db)
            payload = {
                "title": suggestion.get("title") or "",
                "authors": list(suggestion.get("authors") or []),
                "tags": list(suggestion.get("tags") or []),
                "series": suggestion.get("series") or "",
                "series_index": suggestion.get("series_index") or "",
                "publisher": suggestion.get("publisher") or "",
                "isbn": suggestion.get("isbn") or "",
                "description": suggestion.get("description") or "",
                "lock_title": True,
                "lock_authors": True,
                "lock_tags": True,
                "lock_series": True,
            }
            result = update_book(db, book_id, payload)
            after = _book_meta_snapshot(result)
            field_changes = _diff_meta(before, after)
        except ValueError as exc:
            failed.append({"id": book_id, "error": str(exc)})
            report(index)
            continue
        except Exception as exc:  # noqa: BLE001 - 单本失败不应中断整批
            failed.append({"id": book_id, "error": str(exc)})
            report(index)
            continue
        if result.get("meta_error"):
            failed.append({"id": book_id, "title": before.get("title") or "", "error": result["meta_error"]})
        elif field_changes:
            updated += 1
            if result.get("meta_written") or result.get("opf_written"):
                if result.get("meta_written"):
                    written += 1
            title_changes = [item for item in field_changes if item["field"] == "title"]
            if title_changes:
                entry = {
                    "id": book_id,
                    "title": after.get("title") or before.get("title") or "未命名",
                    "before_title": before.get("title") or "",
                    "fields": title_changes,
                }
                changes.append(entry)
                last_change = entry
        else:
            unchanged += 1
        report(index)
    return {
        "updated": updated,
        "written": written,
        "unchanged": unchanged,
        "failed": failed,
        "changes": changes,
        "stopped": stopped,
    }

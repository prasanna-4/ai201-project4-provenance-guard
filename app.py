"""Provenance Guard -- Flask API.

Endpoints:
  POST /submit   -- classify a piece of text, return attribution + label
  POST /appeal   -- contest a classification, move it to "under review"
  GET  /log      -- recent structured audit-log entries (for docs / grading)
  GET  /content/<content_id> -- current stored state of one submission
  GET  /health   -- liveness check

See planning.md for the architecture and README.md for design rationale.
"""

import uuid
from datetime import datetime, timezone

from flask import Flask, jsonify, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

from config import SUBMIT_RATE_LIMIT
from detection import classify
from labels import build_label
from storage import (
    add_audit_entry,
    get_content,
    get_log,
    init_db,
    save_content,
    update_status,
)

app = Flask(__name__)

limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[],
    storage_uri="memory://",
)

init_db()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


@app.get("/health")
def health():
    return jsonify({"status": "ok", "service": "provenance-guard"})


@app.post("/submit")
@limiter.limit(SUBMIT_RATE_LIMIT)
def submit():
    body = request.get_json(silent=True) or {}
    text = (body.get("text") or "").strip()
    creator_id = (body.get("creator_id") or "").strip()

    if not text:
        return jsonify({"error": "Field 'text' is required and must be non-empty."}), 400
    if not creator_id:
        return jsonify({"error": "Field 'creator_id' is required."}), 400

    result = classify(text)
    label = build_label(result["attribution"], result["confidence"])

    content_id = str(uuid.uuid4())
    timestamp = _now()
    status = "classified"

    record = {
        "content_id": content_id,
        "creator_id": creator_id,
        "text": text,
        "attribution": result["attribution"],
        "confidence": result["confidence"],
        "llm_score": result["llm_score"],
        "style_score": result["style_score"],
        "status": status,
        "created_at": timestamp,
    }
    save_content(record)

    add_audit_entry({
        "event_type": "classification",
        "content_id": content_id,
        "creator_id": creator_id,
        "timestamp": timestamp,
        "attribution": result["attribution"],
        "confidence": result["confidence"],
        "llm_score": result["llm_score"],
        "style_score": result["style_score"],
        "status": status,
        "details": {
            "ai_probability": result["ai_probability"],
            "disagreement": result["disagreement"],
            "llm_source": result["signals"]["llm"]["source"],
            "stylometry_metrics": result["signals"]["stylometry"]["metrics"],
        },
    })

    return jsonify({
        "content_id": content_id,
        "creator_id": creator_id,
        "attribution": result["attribution"],
        "confidence": result["confidence"],
        "ai_probability": result["ai_probability"],
        "signals": {
            "llm_score": result["llm_score"],
            "style_score": result["style_score"],
            "llm_source": result["signals"]["llm"]["source"],
            "llm_reasoning": result["signals"]["llm"].get("reasoning"),
            "stylometry_metrics": result["signals"]["stylometry"]["metrics"],
        },
        "label": label,
        "status": status,
    })


@app.post("/appeal")
def appeal():
    body = request.get_json(silent=True) or {}
    content_id = (body.get("content_id") or "").strip()
    reasoning = (body.get("creator_reasoning") or "").strip()

    if not content_id:
        return jsonify({"error": "Field 'content_id' is required."}), 400
    if not reasoning:
        return jsonify({"error": "Field 'creator_reasoning' is required."}), 400

    content = get_content(content_id)
    if not content:
        return jsonify({"error": f"No content found with id {content_id}."}), 404

    new_status = "under_review"
    update_status(content_id, new_status)

    timestamp = _now()
    add_audit_entry({
        "event_type": "appeal",
        "content_id": content_id,
        "creator_id": content["creator_id"],
        "timestamp": timestamp,
        # log the appeal ALONGSIDE the original decision for context
        "attribution": content["attribution"],
        "confidence": content["confidence"],
        "llm_score": content["llm_score"],
        "style_score": content["style_score"],
        "status": new_status,
        "appeal_reasoning": reasoning,
        "details": {
            "original_status": content["status"],
            "original_attribution": content["attribution"],
            "original_confidence": content["confidence"],
        },
    })

    return jsonify({
        "content_id": content_id,
        "status": new_status,
        "message": (
            "Your appeal has been received and logged. This content is now "
            "under review by a human moderator."
        ),
        "original_decision": {
            "attribution": content["attribution"],
            "confidence": content["confidence"],
        },
        "appeal_reasoning": reasoning,
    })


@app.get("/log")
def log():
    limit = request.args.get("limit", default=50, type=int)
    return jsonify({"entries": get_log(limit=limit)})


@app.get("/content/<content_id>")
def content_status(content_id):
    content = get_content(content_id)
    if not content:
        return jsonify({"error": "not found"}), 404
    content.pop("text", None)  # don't echo the full text back
    return jsonify(content)


@app.errorhandler(429)
def ratelimit_handler(e):
    return jsonify({
        "error": "rate_limit_exceeded",
        "message": (
            "Too many submissions. This endpoint is limited to "
            f"{SUBMIT_RATE_LIMIT}. Please slow down and try again shortly."
        ),
    }), 429


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)

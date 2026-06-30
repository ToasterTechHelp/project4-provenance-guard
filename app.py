"""Provenance Guard — Flask backend.

Routes:
  POST /submit  {text, creator_id}            -> classify + label + log
  POST /appeal  {content_id, creator_reasoning} -> status -> under_review + log
  GET  /log                                   -> recent audit-log entries
"""

from flask import Flask, jsonify, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

import scoring
import store
from config import SUBMIT_RATE_LIMIT
from signals import llm_signal, stylometry_signal

app = Flask(__name__)
store.init_db()

# In-memory storage is fine for local dev / grading (planning.md, README).
limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[],
    storage_uri="memory://",
)


@app.errorhandler(429)
def ratelimit_handler(e):
    return jsonify({"error": "rate limit exceeded", "detail": str(e.description)}), 429


@app.route("/submit", methods=["POST"])
@limiter.limit(SUBMIT_RATE_LIMIT)
def submit():
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()
    creator_id = data.get("creator_id") or "anonymous"
    if not text:
        return jsonify({"error": "missing 'text'"}), 400

    # Two signals -> combined confidence -> label (planning.md §1-§3).
    llm = llm_signal(text)
    style = stylometry_signal(text)
    p_ai = scoring.combine(llm["p_ai"], style["p_ai"])
    verdict = scoring.label_for(p_ai)

    content_id = store.create_submission(
        creator_id=creator_id,
        text=text,
        attribution=verdict["attribution"],
        confidence=p_ai,
        llm_score=llm["p_ai"],
        style_score=style["p_ai"],
    )

    return jsonify({
        "content_id": content_id,
        "attribution": verdict["attribution"],
        "confidence": p_ai,
        "label": verdict["label"],
        "signals": {
            "llm": llm,
            "stylometry": style,
        },
    })


@app.route("/appeal", methods=["POST"])
def appeal():
    data = request.get_json(silent=True) or {}
    content_id = data.get("content_id")
    reasoning = (data.get("creator_reasoning") or "").strip()
    if not content_id or not reasoning:
        return jsonify({"error": "need 'content_id' and 'creator_reasoning'"}), 400

    if store.get_submission(content_id) is None:
        return jsonify({"error": "unknown content_id"}), 404

    store.set_status(content_id, "under_review")
    store.append_appeal(content_id, reasoning)

    return jsonify({
        "content_id": content_id,
        "status": "under_review",
        "message": "Appeal received. A human reviewer will look at this.",
    })


@app.route("/log", methods=["GET"])
def log():
    return jsonify({"entries": store.recent_log()})


if __name__ == "__main__":
    app.run(port=5000, debug=True)

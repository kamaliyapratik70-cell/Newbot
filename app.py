import os
import json
import time
import base64
import threading
from io import BytesIO
from flask import Flask, request, jsonify
from flask_cors import CORS
import requests

app = Flask(__name__)
CORS(app)

BOT_TOKEN = os.environ.get("BOT_TOKEN", "9055624014:AAF2qeTc6zJ9mK2Tmj2LCTZzcM1iOJmgRi8")
ADMIN_ID = os.environ.get("ADMIN_ID", "5604294587")
CHANNEL_ID = os.environ.get("CHANNEL_ID", "-1006008776895")
PAGE_URL = os.environ.get("PAGE_URL", "https://kamaliyapratik70-cell.github.io/Mypage/")
API = f"https://api.telegram.org/bot{BOT_TOKEN}"

DB_FILE = "members.json"
STATS_FILE = "site_stats.json"
db_lock = threading.Lock()
stats_lock = threading.Lock()


def load_db():
    if not os.path.exists(DB_FILE):
        return {"members": {}, "pending": {}}
    try:
        with open(DB_FILE, "r") as f:
            return json.load(f)
    except Exception:
        return {"members": {}, "pending": {}}


def save_db(data):
    with db_lock:
        with open(DB_FILE, "w") as f:
            json.dump(data, f, indent=2)


def empty_stats():
    return {
        "pageViews": 0,
        "demoStarts": 0,
        "planClicks": 0,
        "qrGen": 0,
        "utrSub": 0,
        "uniqueVisitors": [],
        "plans": {},
        "mediaAccess": {},
        "recentEvents": [],
        "proofSubmissions": [],
    }


def load_site_stats():
    default_stats = empty_stats()
    if not os.path.exists(STATS_FILE):
        return default_stats
    try:
        with open(STATS_FILE, "r") as f:
            data = json.load(f)
        for k, v in default_stats.items():
            if k not in data:
                data[k] = v
        return data
    except Exception:
        return default_stats


def save_site_stats(data):
    with stats_lock:
        with open(STATS_FILE, "w") as f:
            json.dump(data, f, indent=2)


def tg(method, payload=None, files=None):
    return requests.post(f"{API}/{method}", data=payload, files=files, timeout=20).json()


@app.route("/track", methods=["POST", "OPTIONS"])
def track_event():
    if request.method == "OPTIONS":
        return "", 204
    body = request.get_json(silent=True) or {}
    event = (body.get("event") or "").strip()
    plan = (body.get("plan") or "").strip()
    media = (body.get("media") or "").strip()
    visitor_id = (body.get("visitorId") or "anon")[:32]
    meta = (body.get("meta") or "")[:120]

    stats = load_site_stats()

    if visitor_id and visitor_id not in stats["uniqueVisitors"]:
        stats["uniqueVisitors"].append(visitor_id)

    if event in ("pageViews", "demoStarts", "planClicks", "qrGen", "utrSub"):
        stats[event] = stats.get(event, 0) + 1

    if plan:
        stats["plans"][plan] = stats["plans"].get(plan, 0) + 1

    if media:
        stats["mediaAccess"][media] = stats["mediaAccess"].get(media, 0) + 1

    entry = {
        "ts": int(time.time()),
        "visitorId": visitor_id,
        "event": event,
        "detail": plan or media or meta,
    }
    stats["recentEvents"].insert(0, entry)
    stats["recentEvents"] = stats["recentEvents"][:200]

    save_site_stats(stats)
    return jsonify({"ok": True})


@app.route("/stats", methods=["GET"])
def get_stats():
    stats = load_site_stats()
    stats["uniqueVisitorCount"] = len(stats.get("uniqueVisitors", []))
    return jsonify(stats)


@app.route("/reset-stats", methods=["POST", "OPTIONS"])
def reset_stats():
    if request.method == "OPTIONS":
        return "", 204
    save_site_stats(empty_stats())
    return jsonify({"ok": True})


@app.route("/submit-utr", methods=["POST", "OPTIONS"])
def submit_utr():
    if request.method == "OPTIONS":
        return "", 204
    data = request.get_json(silent=True) or {}
    plan = data.get("plan", "Unknown Plan")
    amount = data.get("amount", "0")
    utr = (data.get("utr") or "").strip()
    ss_b64 = data.get("screenshot", "")
    visitor_id = (data.get("visitorId") or "anon")[:32]

    stats = load_site_stats()
    if visitor_id and visitor_id not in stats["uniqueVisitors"]:
        stats["uniqueVisitors"].append(visitor_id)

    stats["utrSub"] = stats.get("utrSub", 0) + 1
    stats["proofSubmissions"].insert(0, {
        "ts": int(time.time()),
        "visitorId": visitor_id,
        "plan": plan,
        "amount": str(amount),
        "utr": utr or "screenshot-only",
        "hasScreenshot": bool(ss_b64),
    })
    stats["proofSubmissions"] = stats["proofSubmissions"][:100]
    save_site_stats(stats)

    caption = (
        f"💰 <b>New Page Payment Proof</b>\n"
        f"📦 Plan: {plan}\n"
        f"💵 Amount: ₹{amount}\n"
        f"🔢 UTR: <code>{utr or 'Not provided (check screenshot)'}</code>\n"
        f"🪪 Visitor: <code>{visitor_id}</code>\n\n"
        f"User ko page par Bot ka link mil chuka hai. Bot mein proof aane par Approve karein."
    )

    if ss_b64 and "," in ss_b64:
        img_bytes = base64.b64decode(ss_b64.split(",", 1)[1])
        tg(
            "sendPhoto",
            {"chat_id": ADMIN_ID, "caption": caption, "parse_mode": "HTML"},
            files={"photo": ("payment.jpg", BytesIO(img_bytes), "image/jpeg")},
        )
    else:
        tg("sendMessage", {"chat_id": ADMIN_ID, "text": caption, "parse_mode": "HTML"})

    return jsonify({"ok": True})


@app.route("/webhook", methods=["POST"])
def webhook():
    upd = request.get_json(silent=True) or {}

    if "callback_query" in upd:
        cq = upd["callback_query"]
        if str(cq["from"]["id"]) != str(ADMIN_ID):
            return "ok"
        action, uid = cq["data"].split(":")
        msg_id = cq["message"]["message_id"]
        db = load_db()

        if action == "reject":
            tg(
                "sendMessage",
                {
                    "chat_id": uid,
                    "text": f"❌ Aapka payment proof reject ho gaya hai. Dobara sahi proof bhejein ya yahan se check karein:\n{PAGE_URL}",
                },
            )
            tg(
                "editMessageReplyMarkup",
                {
                    "chat_id": ADMIN_ID,
                    "message_id": msg_id,
                    "reply_markup": json.dumps({"inline_keyboard": []}),
                },
            )
            tg("answerCallbackQuery", {"callback_query_id": cq["id"], "text": "Rejected"})
            return "ok"

        res = tg("createChatInviteLink", {"chat_id": CHANNEL_ID, "member_limit": 1})
        link = res.get("result", {}).get("invite_link")
        if not link:
            tg(
                "answerCallbackQuery",
                {
                    "callback_query_id": cq["id"],
                    "text": "Error: Bot ko channel admin banayein!",
                },
            )
            return "ok"

        plan_type = "1 Month" if action == "app_1m" else "Lifetime"
        expire_at = int(time.time()) + (30 * 86400) if action == "app_1m" else None

        db["members"][uid] = {
            "plan": plan_type,
            "expire_at": expire_at,
            "reminded_3d": False,
            "reminded_1d": False,
        }
        save_db(db)

        tg(
            "sendMessage",
            {
                "chat_id": uid,
                "text": (
                    f"✅ <b>Payment Approved ({plan_type})!</b>\n\n"
                    f"Ye aapka <b>1-Time Private Channel Link</b> hai (sirf 1 member join kar sakta hai):\n{link}\n\n"
                    f"{'⏳ Validity: 30 Days' if expire_at else '♾️ Validity: Lifetime'}"
                ),
                "parse_mode": "HTML",
            },
        )
        tg(
            "editMessageReplyMarkup",
            {
                "chat_id": ADMIN_ID,
                "message_id": msg_id,
                "reply_markup": json.dumps({"inline_keyboard": []}),
            },
        )
        tg(
            "answerCallbackQuery",
            {"callback_query_id": cq["id"], "text": f"Approved: {plan_type}"},
        )
        return "ok"

    msg = upd.get("message")
    if not msg:
        return "ok"
    uid = str(msg["from"]["id"])
    text = msg.get("text", "")

    if text == "/start":
        tg(
            "sendMessage",
            {
                "chat_id": uid,
                "text": (
                    "👑 <b>Welcome to VIP Verification Bot!</b> ✨\n"
                    "🔐 <b>Last Step Verification</b> — Final step before Private Channel access!\n\n"
                    "📸 Please send your <b>Payment Screenshot</b> or <b>12-digit UTR number</b> here.\n"
                    "📸 कृपया अपना <b>Payment Screenshot</b> या <b>12-digit UTR number</b> यहाँ भेजें।\n\n"
                    "⚡ Verification complete hote hi aapko <b>1-Time Private Channel Link</b> mil jayega! ✅"
                ),
                "parse_mode": "HTML",
            },
        )
        return "ok"

    if "photo" in msg or (text and not text.startswith("/")):
        kb = {
            "inline_keyboard": [
                [
                    {"text": "✅ Approve 1 Month", "callback_data": f"app_1m:{uid}"},
                    {"text": "✅ Approve Lifetime", "callback_data": f"app_life:{uid}"},
                ],
                [{"text": "❌ Reject", "callback_data": f"reject:{uid}"}],
            ]
        }
        user_info = f"👤 User: {msg['from'].get('first_name', '')} (@{msg['from'].get('username', 'none')})\n🆔 ID: <code>{uid}</code>"
        if "photo" in msg:
            file_id = msg["photo"][-1]["file_id"]
            tg(
                "sendPhoto",
                {
                    "chat_id": ADMIN_ID,
                    "photo": file_id,
                    "caption": f"📸 <b>Bot Payment Proof</b>\n{user_info}",
                    "parse_mode": "HTML",
                    "reply_markup": json.dumps(kb),
                },
            )
        else:
            tg(
                "sendMessage",
                {
                    "chat_id": ADMIN_ID,
                    "text": f"🔢 <b>Bot UTR Proof</b>\n{user_info}\nUTR: <code>{text}</code>",
                    "parse_mode": "HTML",
                    "reply_markup": json.dumps(kb),
                },
            )
        tg(
            "sendMessage",
            {
                "chat_id": uid,
                "text": (
                    "⏳ <b>Proof Received — Last Step Verification!</b>\n"
                    "Aapka screenshot/UTR admin ke paas bhej diya gaya hai. Approve hote hi aapko <b>1-Time Private Channel Link</b> mil jayega! ✅"
                ),
                "parse_mode": "HTML",
            },
        )

    return "ok"


def expiry_worker():
    while True:
        time.sleep(3600)
        now = int(time.time())
        db = load_db()
        changed = False
        for uid, info in list(db["members"].items()):
            exp = info.get("expire_at")
            if not exp:
                continue
            left = exp - now
            if left <= 0:
                tg("banChatMember", {"chat_id": CHANNEL_ID, "user_id": int(uid)})
                tg("unbanChatMember", {"chat_id": CHANNEL_ID, "user_id": int(uid)})
                tg(
                    "sendMessage",
                    {
                        "chat_id": uid,
                        "text": f"⏰ Aapka 1 Month ka VIP plan khatam ho gaya hai.\nRenew ya naya plan buy karne ke liye yahan click karein:\n{PAGE_URL}",
                    },
                )
                del db["members"][uid]
                changed = True
            elif left <= 86400 and not info.get("reminded_1d"):
                tg(
                    "sendMessage",
                    {
                        "chat_id": uid,
                        "text": f"⚠️ Aapka plan <b>1 din</b> mein khatam hone wala hai!\nRenew karein: {PAGE_URL}",
                        "parse_mode": "HTML",
                    },
                )
                info["reminded_1d"] = True
                changed = True
            elif left <= 3 * 86400 and not info.get("reminded_3d"):
                tg(
                    "sendMessage",
                    {
                        "chat_id": uid,
                        "text": f"🔔 Aapka plan <b>3 din</b> mein khatam hone wala hai!\nRenew ya naya plan buy karein: {PAGE_URL}",
                        "parse_mode": "HTML",
                    },
                )
                info["reminded_3d"] = True
                changed = True
        if changed:
            save_db(db)


threading.Thread(target=expiry_worker, daemon=True).start()


@app.route("/", methods=["GET"])
def home():
    return "New VIP Bot is Running!"


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))

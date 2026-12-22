import os
import configparser
import json
import time
import urllib.request
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parent


class ApiError(Exception):
    pass


def api(method, **params):
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{TOKEN}/{method}",
        json.dumps(params).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=35) as response:
            data = json.load(response)
    except urllib.error.HTTPError as error:
        data = json.loads(error.read())
    if not data["ok"]:
        raise ApiError(data)
    return data["result"]


def fresh():
    return dict(mode="auto", last=0, recent={}, pending={}, offset=0,
                banned=0, failed=0, retry=0)


def expire(s, now, quiet):
    if s["mode"] == "alarm" and now - s["last"] >= quiet:
        reset(s, "auto")
        return True
    return False


def reset(s, mode):
    s.update(mode=mode, recent={}, pending={}, last=0)


def join(s, uid, when, limit, window, quiet):
    expire(s, when, quiet)
    if s["mode"] == "off":
        return False
    s["last"] = when
    recent = s["recent"]
    recent[str(uid)] = when
    triggered = False
    if s["mode"] == "auto":
        s["recent"] = {k: t for k, t in recent.items() if when-t < window}
        if len(s["recent"]) >= limit:
            s["mode"] = "alarm"
            triggered = True
    if s["mode"] in ("alarm", "manual"):
        s["pending"][str(uid)] = when
        s["recent"].clear()
    return triggered


def notify(message):
    print(message, flush=True)
    try:
        api("sendMessage", chat_id=OWNER, text=message)
    except Exception:
        print("Не удалось отправить уведомление. Откройте личный чат с ботом.")


def handle(s, update):
    event = update.get("chat_member")
    if event and event["chat"]["id"] == CHANNEL:
        old, new = event["old_chat_member"], event["new_chat_member"]
        uid = new["user"]["id"]
        if new["status"] != "member":
            s["pending"].pop(str(uid), None)
        elif old["status"] in ("left", "kicked") and uid != OWNER:
            if time.time() - event["date"] < QUIET and join(s, uid, event["date"], LIMIT, WINDOW, QUIET):
                notify(f"Включена защита. За {WINDOW} с вступили {LIMIT} аккаунтов.")
        return
    msg = update.get("message", {})
    if msg.get("chat", {}).get("id") != OWNER or msg.get("from", {}).get("id") != OWNER:
        return
    cmd = msg.get("text", "").partition(" ")[0].partition("@")[0]
    if cmd in ("/off", "/auto", "/on"):
        reset(s, {"/off":"off", "/auto":"auto", "/on":"manual"}[cmd])
    mode = {"off":"отключена", "auto":"наблюдение", "alarm":"автозащита",
            "manual":"ручная защита"}[s["mode"]]
    notify(f"Канал {CHANNEL}. Режим — {mode}. Порог {LIMIT} за {WINDOW} с.\n"
           f"В очереди {len(s['pending'])}, банов {s['banned']}, ошибок {s['failed']}.\n"
           "/on — блокировать до ручного переключения\n/off — отключить полностью\n"
           "/auto — начать наблюдение заново\n/status — состояние")


def process_queue(s):
    if time.time() < s["retry"]:
        return
    for uid in list(s["pending"])[:5]:
        try:
            api("banChatMember", chat_id=CHANNEL, user_id=int(uid),
                until_date=int(time.time()) + MINUTES*60)
            s["banned"] += 1
        except ApiError as error:
            info = error.args[0]
            if info["error_code"] >= 500 or info["error_code"] == 429:
                s["retry"] = time.time() + info.get("parameters", {}).get("retry_after", 5)
                return
            s["failed"] += 1
            if s["failed"] == 1 or s["failed"] % 50 == 0:
                notify("Ошибка блокировки — " + info["description"])
        del s["pending"][uid]


def main():
    global TOKEN, CHANNEL, OWNER, LIMIT, WINDOW, QUIET, MINUTES
    cfg = configparser.ConfigParser(interpolation=None)
    cfg.read(ROOT / "config.ini", encoding="utf-8-sig")
    TOKEN = os.getenv("BOT_TOKEN", "").strip()
    channel = os.getenv("CHANNEL_ID", "").strip()
    if not TOKEN or not channel:
        raise SystemExit("Set BOT_TOKEN and CHANNEL_ID in hosting settings")
    g = cfg["guard"]
    LIMIT, WINDOW, QUIET, MINUTES = map(g.getint,
        ("threshold", "window_seconds", "quiet_seconds", "ban_minutes"))
    if not (LIMIT >= 1 and QUIET >= WINDOW >= 1 and 2 <= MINUTES <= 525600):
        raise SystemExit("Проверьте параметры защиты в config.ini")
    bot = api("getMe")
    chat = api("getChat", chat_id=channel)
    CHANNEL = chat["id"]
    rights = api("getChatMember", chat_id=CHANNEL, user_id=bot["id"])
    if chat["type"] != "channel" or not rights.get("can_restrict_members"):
        raise SystemExit("Укажите канал и дайте боту право блокировать подписчиков.")
    admins = api("getChatAdministrators", chat_id=CHANNEL)
    OWNER = next(a["user"]["id"] for a in admins if a["status"] == "creator")
    path = ROOT / f"state_{bot['id']}_{CHANNEL}.json"
    s = json.loads(path.read_text()) if path.exists() else fresh()
    print("Бот запущен. Канал", CHANNEL, flush=True)
    while True:
        try:
            busy = bool(s["pending"]) and time.time() >= s["retry"]
            updates = api("getUpdates", offset=s["offset"], timeout=0 if busy else 3,
                          allowed_updates=["message", "chat_member"])
            for u in updates:
                handle(s, u)
                s["offset"] = u["update_id"] + 1
            expired = len(updates) < 100 and expire(s, time.time(), QUIET)
            if expired:
                notify("Вступления прекратились. Снова наблюдаю за каналом.")
            if updates or busy or expired:
                process_queue(s)
                tmp = path.with_suffix(".tmp")
                tmp.write_text(json.dumps(s))
                tmp.replace(path)
        except ApiError as error:
            print(error.args[0]["description"], flush=True)
            time.sleep(error.args[0].get("parameters", {}).get("retry_after", 5))
        except (OSError, ValueError):
            print("Ошибка сети или записи состояния. Повтор через 5 секунд.", flush=True)
            time.sleep(5)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except ApiError as error:
        raise SystemExit(error.args[0]["description"])
    except OSError:
        raise SystemExit("Проверьте подключение к Telegram и доступ к файлам.")



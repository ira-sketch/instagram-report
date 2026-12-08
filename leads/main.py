"""Нові ліди з лід-форм сторінки Facebook → повідомлення в Telegram-групу.

Запуск кожні 5 хвилин (systemd-таймер leads-forwarder@<name>.timer):
    python -m leads.main --mode scheduled   # надіслати нові ліди і запам'ятати їх
    python -m leads.main --mode test        # показати, що було б надіслано; нічого не шле і не запам'ятовує

Налаштування — змінні середовища з /etc/instagram-report/leads-<name>.env (див. deploy/leads-buro.env.example).
Кожен лід надсилається один раз: ID надісланих лідів зберігаються у STATE_FILE.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from report.meta_api import Meta, MetaError
from weekly.telegram import TgError, send_text

log = logging.getLogger("leads")

LEAD_FIELDS = ("id,created_time,field_data,form_id,ad_name,adset_name,campaign_name,"
               "platform,is_organic")
# Як підписувати стандартні поля форми; решту (власні питання) показуємо як є
LABELS = {
    "full_name": "Ім'я", "first_name": "Ім'я", "last_name": "Прізвище",
    "email": "Email", "work_email": "Робочий email", "phone_number": "Телефон",
    "company_name": "Компанія", "job_title": "Посада", "city": "Місто", "state": "Штат",
    "country": "Країна", "zip": "Індекс", "website": "Сайт",
}
ORDER = ["full_name", "first_name", "last_name", "company_name", "job_title", "email", "work_email",
         "phone_number", "website", "city", "state", "country", "zip"]
MAX_SEEN = 3000
ALERT_EVERY = timedelta(hours=12)


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


@dataclass
class LConfig:
    meta_token: str = field(default_factory=lambda: _env("META_TOKEN"))
    graph_version: str = field(default_factory=lambda: _env("GRAPH_VERSION", "v23.0"))
    page_id: str = field(default_factory=lambda: _env("PAGE_ID"))
    # Необов'язково: лише ці форми (ID через кому); порожньо — усі форми сторінки
    form_ids: list[str] = field(default_factory=lambda: [x.strip() for x in _env("FORM_IDS").split(",") if x.strip()])
    tg_bot_token: str = field(default_factory=lambda: _env("TG_BOT_TOKEN"))
    tg_chat_id: str = field(default_factory=lambda: _env("TG_CHAT_ID"))
    tg_thread_id: str = field(default_factory=lambda: _env("TG_THREAD_ID"))
    mention: str = field(default_factory=lambda: _env("TG_MENTION"))
    title: str = field(default_factory=lambda: _env("LEADS_TITLE", "Новий лід з Meta"))
    tz: str = field(default_factory=lambda: _env("TIMEZONE", "Europe/Berlin"))
    state_file: str = field(default_factory=lambda: _env("STATE_FILE", "/var/lib/instagram-report/leads-state.json"))
    # Перший запуск: за скільки годин назад надіслати ліди, що вже є (0 — лише нові)
    initial_hours: int = field(default_factory=lambda: int(_env("INITIAL_LOOKBACK_HOURS", "24") or 0))

    def missing(self, need_send: bool) -> list[str]:
        need = {"META_TOKEN": self.meta_token, "PAGE_ID": self.page_id}
        if need_send:
            need.update({"TG_BOT_TOKEN": self.tg_bot_token, "TG_CHAT_ID": self.tg_chat_id})
        return [k for k, v in need.items() if not v]


# ---------------------------------------------------------------- стан

def load_state(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def save_state(path: str, state: dict) -> None:
    state["seen"] = state.get("seen", [])[-MAX_SEEN:]
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


# ---------------------------------------------------------------- Meta

def parse_time(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S%z")


def page_meta(cfg: LConfig) -> Meta:
    """Ліди читаються з токеном Сторінки; його видає токен системного користувача."""
    user = Meta(cfg.meta_token, cfg.graph_version)
    page = user.get(cfg.page_id, fields="name,access_token")
    if not page.get("access_token"):
        raise MetaError("токен не має доступу до Сторінки (немає access_token)", 200)
    return Meta(page["access_token"], cfg.graph_version)


def forms(meta: Meta, cfg: LConfig) -> dict[str, str]:
    rows = meta.get_all(f"{cfg.page_id}/leadgen_forms", fields="id,name,status", limit=100)
    out = {r["id"]: r.get("name", r["id"]) for r in rows}
    if cfg.form_ids:
        out = {i: out.get(i, i) for i in cfg.form_ids}
    return out


def fetch_new(meta: Meta, form_map: dict[str, str], since: datetime, seen: set[str]) -> list[dict]:
    flt = json.dumps([{"field": "time_created", "operator": "GREATER_THAN",
                       "value": int(since.timestamp())}])
    found = []
    for fid, fname in form_map.items():
        for lead in meta.get_all(f"{fid}/leads", fields=LEAD_FIELDS, filtering=flt, limit=100):
            if lead["id"] in seen:
                continue
            lead["_form_name"] = fname
            found.append(lead)
    found.sort(key=lambda r: r.get("created_time", ""))
    return found


# ---------------------------------------------------------------- повідомлення

def _label(name: str) -> str:
    if name in LABELS:
        return LABELS[name]
    return name.replace("_", " ").strip().capitalize()


def format_lead(lead: dict, cfg: LConfig) -> str:
    fields = {f.get("name", ""): ", ".join(v for v in f.get("values", []) if v)
              for f in lead.get("field_data", [])}
    names = [n for n in ORDER if fields.get(n)] + [n for n in fields if n not in ORDER and fields[n]]
    when = parse_time(lead["created_time"]).astimezone(ZoneInfo(cfg.tz))
    lines = [f"🆕 {cfg.title}", ""]
    lines += [f"{_label(n)}: {fields[n]}" for n in names]
    lines.append("")
    src = lead.get("campaign_name") or ("органічний лід" if lead.get("is_organic") else "")
    if src:
        lines.append(f"Кампанія: {src}")
    if lead.get("ad_name"):
        lines.append(f"Оголошення: {lead['ad_name']}")
    lines.append(f"Форма: {lead.get('_form_name', lead.get('form_id', ''))}")
    if lead.get("platform"):
        lines.append(f"Платформа: {lead['platform']}")
    lines.append(f"Час: {when:%d.%m.%Y %H:%M} ({cfg.tz.split('/')[-1]})")
    if cfg.mention:
        lines += ["", f"{cfg.mention}, новий лід — зв'яжись, будь ласка 🙌"]
    return "\n".join(lines)


# ---------------------------------------------------------------- запуск

def alert(cfg: LConfig, state: dict, text: str, mode: str) -> None:
    """Повідомити групу про збій, але не частіше ніж раз на 12 годин."""
    if mode != "scheduled":
        return
    now = datetime.now(timezone.utc)
    last = state.get("last_alert")
    if last and now - datetime.fromisoformat(last) < ALERT_EVERY:
        return
    try:
        send_text(cfg.tg_bot_token, cfg.tg_chat_id, f"⚠️ Пересилання лідів з Meta не працює: {text}",
                  cfg.tg_thread_id)
        state["last_alert"] = now.isoformat()
        save_state(cfg.state_file, state)
    except Exception as e:  # noqa: BLE001
        log.error("Не вдалося надіслати попередження: %s", e)


def run(cfg: LConfig, mode: str) -> int:
    miss = cfg.missing(need_send=mode == "scheduled")
    if miss:
        log.error("Не заповнено: %s", ", ".join(miss))
        return 2
    state = load_state(cfg.state_file)
    now = datetime.now(timezone.utc)
    seen = set(state.get("seen", []))
    if state.get("last_check"):
        # запас 2 години: ліди інколи з'являються в API із затримкою; дублі відсіює seen
        since = datetime.fromisoformat(state["last_check"]) - timedelta(hours=2)
    else:
        since = now - timedelta(hours=cfg.initial_hours)

    try:
        meta = page_meta(cfg)
        form_map = forms(meta, cfg)
        new = fetch_new(meta, form_map, since, seen)
    except MetaError as e:
        log.error("Meta: %s", e)
        if not e.retryable:
            alert(cfg, state, f"{e}. Перевірте токен і доступ до лідів Сторінки.", mode)
        return 1

    log.info("Форм: %d, нових лідів: %d (з %s)", len(form_map), len(new), since.isoformat())
    if mode == "test":
        for lead in new:
            print(format_lead(lead, cfg), end="\n\n---\n\n")
        if not new:
            print(f"Нових лідів немає (форм на сторінці: {len(form_map)}: {', '.join(form_map.values())})")
        return 0

    for lead in new:
        try:
            send_text(cfg.tg_bot_token, cfg.tg_chat_id, format_lead(lead, cfg), cfg.tg_thread_id)
        except TgError as e:
            log.error("Telegram: %s", e)
            save_state(cfg.state_file, state)  # уже надіслані не повторяться
            return 1
        state.setdefault("seen", []).append(lead["id"])
        save_state(cfg.state_file, state)
        time.sleep(1)  # ліміт Telegram: ~20 повідомлень за хвилину в групу
    state["last_check"] = now.isoformat()
    state.pop("last_alert", None)
    save_state(cfg.state_file, state)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mode", choices=["scheduled", "test"], default="test")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    return run(LConfig(), args.mode)


if __name__ == "__main__":
    sys.exit(main())

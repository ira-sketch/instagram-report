"""Пересилання лідів без доступу до Meta і Telegram: підміняємо відповіді API."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from leads import main as lm
from report import meta_api

PAGE = "1560204217166973"
LEADS = [
    {"id": "L2", "created_time": "2026-12-08T19:10:00+0000", "form_id": "F1", "platform": "ig",
     "campaign_name": "USA | Packaging Design | Leads", "ad_name": "Need packaging?",
     "field_data": [{"name": "email", "values": ["anna@brand.com"]},
                    {"name": "full_name", "values": ["Anna Smith"]},
                    {"name": "what_do_you_need?", "values": ["Packaging for a snack line"]},
                    {"name": "phone_number", "values": ["+15551234567"]}]},
    {"id": "L1", "created_time": "2026-12-08T18:00:00+0000", "form_id": "F1", "platform": "fb",
     "campaign_name": "USA | Packaging Design | Leads",
     "field_data": [{"name": "full_name", "values": ["Bob"]}]},
]


@pytest.fixture
def fake(monkeypatch, tmp_path):
    calls = {"filter": [], "sent": []}

    def req(self, url, params):
        p = params or {}
        if url.endswith(f"/{PAGE}"):
            return {"name": "Red&Ko Buro - En", "access_token": "PAGE_TOKEN"}
        if url.endswith(f"{PAGE}/leadgen_forms"):
            assert p["access_token"] == "PAGE_TOKEN"
            return {"data": [{"id": "F1", "name": "USA packaging form", "status": "ACTIVE"}]}
        if url.endswith("F1/leads"):
            since = json.loads(p["filtering"])[0]["value"]
            calls["filter"].append(since)
            return {"data": [l for l in LEADS
                             if datetime.strptime(l["created_time"], "%Y-%m-%dT%H:%M:%S%z").timestamp() > since]}
        raise AssertionError(url)

    monkeypatch.setattr(meta_api.Meta, "_request", req)
    monkeypatch.setattr(lm, "send_text", lambda tok, chat, text, thread="": calls["sent"].append(text))
    monkeypatch.setattr(lm.time, "sleep", lambda s: None)
    for k, v in {"META_TOKEN": "SYS", "PAGE_ID": PAGE, "TG_BOT_TOKEN": "t", "TG_CHAT_ID": "-1",
                 "TG_MENTION": "@dariaissance", "STATE_FILE": str(tmp_path / "s.json"),
                 "INITIAL_LOOKBACK_HOURS": str(24 * 365 * 5)}.items():
        monkeypatch.setenv(k, v)
    return calls


def test_sends_each_lead_once_oldest_first(fake, tmp_path):
    assert lm.run(lm.LConfig(), "scheduled") == 0
    assert len(fake["sent"]) == 2
    assert "Bob" in fake["sent"][0] and "Anna Smith" in fake["sent"][1]
    # другий запуск: ті самі ліди вже надіслані
    assert lm.run(lm.LConfig(), "scheduled") == 0
    assert len(fake["sent"]) == 2
    st = json.loads((tmp_path / "s.json").read_text())
    assert st["seen"] == ["L1", "L2"] and st["last_check"]


def test_message_format(fake):
    cfg = lm.LConfig()
    lead = dict(LEADS[0], _form_name="USA packaging form")
    text = lm.format_lead(lead, cfg)
    lines = text.splitlines()
    assert lines[2] == "Ім'я: Anna Smith"            # ім'я першим, хоч у формі воно друге
    assert lines.index("Email: anna@brand.com") < lines.index("Телефон: +15551234567")
    assert "What do you need?: Packaging for a snack line" in text
    assert "Кампанія: USA | Packaging Design | Leads" in text
    assert "Час: 08.12.2026 20:10 (Berlin)" in text   # UTC → Берлін
    assert text.endswith("@dariaissance, новий лід — зв'яжись, будь ласка 🙌")


def test_test_mode_sends_and_saves_nothing(fake, tmp_path, capsys):
    assert lm.run(lm.LConfig(), "test") == 0
    assert fake["sent"] == [] and not (tmp_path / "s.json").exists()
    assert "Anna Smith" in capsys.readouterr().out


def test_first_run_lookback_and_overlap(fake, monkeypatch, tmp_path):
    monkeypatch.setenv("INITIAL_LOOKBACK_HOURS", "0")
    before = datetime.now(timezone.utc)
    lm.run(lm.LConfig(), "scheduled")
    assert fake["sent"] == []                       # старі ліди не шлемо
    assert fake["filter"][0] >= int(before.timestamp()) - 1
    lm.run(lm.LConfig(), "scheduled")               # далі — з запасом 2 години
    assert fake["filter"][1] <= int((before - timedelta(hours=2)).timestamp()) + 5


def test_telegram_failure_keeps_unsent_for_next_run(fake, monkeypatch, tmp_path):
    sent = []

    def flaky(tok, chat, text, thread=""):
        if "Anna" in text:
            raise lm.TgError("down")
        sent.append(text)
    monkeypatch.setattr(lm, "send_text", flaky)
    assert lm.run(lm.LConfig(), "scheduled") == 1
    st = json.loads((tmp_path / "s.json").read_text())
    assert st["seen"] == ["L1"] and "last_check" not in st
    monkeypatch.setattr(lm, "send_text", lambda tok, chat, text, thread="": sent.append(text))
    assert lm.run(lm.LConfig(), "scheduled") == 0
    assert [("Bob" in s, "Anna" in s) for s in sent] == [(True, False), (False, True)]


def test_token_problem_alerts_once(fake, monkeypatch, tmp_path):
    def bad(self, url, params):
        raise meta_api.MetaError("Error validating access token (code 190)", 190)
    monkeypatch.setattr(meta_api.Meta, "_request", bad)
    assert lm.run(lm.LConfig(), "scheduled") == 1
    assert lm.run(lm.LConfig(), "scheduled") == 1
    assert len(fake["sent"]) == 1 and fake["sent"][0].startswith("⚠️")


def test_missing_settings(monkeypatch, tmp_path):
    monkeypatch.delenv("META_TOKEN", raising=False)
    monkeypatch.setenv("PAGE_ID", "")
    assert lm.run(lm.LConfig(), "test") == 2

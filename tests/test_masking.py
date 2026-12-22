"""Masking: every common spelling of a credential is hidden, and evidence that only refers to one is kept."""

import json

import pytest

from sentinel.masking import mask
from sentinel.sources import WorldDirSource
from sentinel.tools import HANDLERS

SECRET = "hunter2secretXYZ"


@pytest.mark.parametrize("text", [
    json.dumps({"password": SECRET}), json.dumps(json.dumps({"api_key": SECRET})), "{'client_secret': '%s'}" % SECRET,
    f"DB_PASSWORD={SECRET}", f"db_password: {SECRET}", f"accessToken := '{SECRET}'", f"Authorization: Basic {SECRET}==",
    f'"authorization": "Token {SECRET}"', f"redis://:{SECRET}@cache:6379", f"postgres://app:p@{SECRET}@db/x",
    f"https://api.example.com/v1?key={SECRET}&page=2", f"AIzaSy{SECRET}1234567890", f"GOCSPX-{SECRET}", f"github_pat_{SECRET}1234567890",
    f"-----BEGIN RSA PRIVATE KEY-----\n{SECRET}\n(truncated",
])
def test_credentials_are_masked(text):
    out, counts = mask(text)
    assert SECRET not in out and counts


@pytest.mark.parametrize("text", ["+91 98765 43210", "+919876543210 (on call)", "+44 20 7946 0958", "98765 43210", "call me on 9876543210",
                                  "+1-555-201-3344"])
def test_phone_numbers_are_masked(text):
    assert "[MASKED:phone]" in mask("ph " + text)[0]


@pytest.mark.parametrize("text", [
    'secret_version: "6"', 'secret_id = "trackhub-api-key"', "api_key: projects/p/secrets/trackhub/versions/6",
    'api_key = os.environ["TRACKHUB_API_KEY"]', "password = client.access_secret_version(name)", "token: ${API_TOKEN}",
    "input_tokens=79132", "+2026-12-15 10:00 new row", "2026-12-15T10:00:00+05:30", "job 9876543210 done", "cloudbuild@nw-data-prod",
    "serviceAccount:any-name@p.iam.gserviceaccount.com", "group:finance-analytics@example.com",
])
def test_operational_evidence_is_kept(text):
    assert mask(text) == (text, {})


def test_masking_twice_changes_nothing():
    once, _ = mask(json.dumps({"password": SECRET, "auth": f"Bearer {SECRET}"}))
    assert mask(once)[0] == once


def test_aliased_personal_data_is_masked(tmp_path):
    (tmp_path / "warehouse").mkdir()
    (tmp_path / "alert.json").write_text('{"fired_at": "2026-03-01T10:00:00Z"}')
    (tmp_path / "warehouse" / "crm.users.csv").write_text("full_name,status\nAsha Rao,active\n")
    out = HANDLERS["query_warehouse"](WorldDirSource(tmp_path), {"sql": "SELECT full_name AS n, status, 7 AS k FROM crm.users"})
    assert "Asha" not in out and "active" in out and "7" in out


# public test numbers from the card networks
@pytest.mark.parametrize("card", ["4111111111111111", "4111 1111 1111 1111", "5555-5555-5555-4444", "378282246310005", "3782 822463 10005",
                                  "2223003122003222"])
@pytest.mark.parametrize("around", ["{}", "card {} exp 12/28", "paid with {} 12 30", "2026 {}", '{{"pan": "{}"}}', "No.{}", "{} | {}"])
def test_card_numbers_are_masked(card, around):
    out, counts = mask(around.format(card, card))
    assert card not in out and counts["card"] >= 1


@pytest.mark.parametrize("text", ["avg 0.8929411111111111", "-488.4111111111111111", "27.512345678901234 | 0.4111111111111111", "epoch_ms 1765712460000",
                                  "epoch_us 1765712460000000", "id 4111111111111112", "2026-12-13 09:57:49 | 2026-12-13 10:54:43", "bytes 3096 3463 65 3387"])
def test_long_numbers_that_are_not_cards_are_kept(text):
    assert mask(text) == (text, {})

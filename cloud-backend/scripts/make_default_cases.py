"""Build app/eval_sets/default.jsonl: the synthetic case set used by policy simulation.

Run from cloud-backend/:   python scripts/make_default_cases.py

Every value here is SYNTHETIC (test card numbers, example.com, made-up names). Cases are written
as segments, so offsets are computed rather than hand-counted, and the output is validated with
the shared `dlp_core.eval.case_format` before it is written. Re-running is deterministic.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent / "packages"))

from dlp_core.eval.case_format import EvalCase, ExpectedSpan, dump_jsonl  # noqa: E402

# A segment is plain text or (LABEL, value). One tuple per case: (id, tags, segments...)
S = tuple
CASES: list[tuple[str, tuple[str, ...], list]] = [
    # --- identity PII ---
    ("person-1", ("person",), ["Please email ", ("PERSON", "Farah Ahmed"), " about the invoice."]),
    ("person-2", ("person",), ["Meeting notes from ", ("PERSON", "Daniel Okafor"), " and ", ("PERSON", "Mia Lindqvist")]),
    ("email-1", ("email",), ["Contact me at ", ("EMAIL", "farah.ahmed@example.com"), " tomorrow."]),
    ("email-2", ("email",), ["cc: ", ("EMAIL", "billing@example.org"), ", ", ("EMAIL", "ops@example.net")]),
    ("phone-1", ("phone",), ["Call me on phone: ", ("PHONE_NUMBER", "+1 415 555 0132"), " after lunch."]),
    ("org-1", ("organization",), ["We signed a contract with ", ("ORGANIZATION", "Northwind Traders"), " last week."]),
    ("location-1", ("location",), ["The office moved to ", ("LOCATION", "Rotterdam"), " in spring."]),
    ("address-1", ("address",), ["Ship to ", ("ADDRESS", "221B Baker Street, London"), " by Friday."]),
    ("username-1", ("username",), ["Login as ", ("USERNAME", "jdoe_test"), " to reproduce."]),
    ("dob-1", ("dob",), ["Patient born on ", ("DATE_OF_BIRTH", "1988-04-12"), " reported symptoms."]),
    ("date-1", ("date",), ["The deadline is ", ("DATE", "March 3rd 2027"), " for all teams."]),
    # --- financial ---
    ("card-1", ("card",), ["Charge card ", ("CREDIT_CARD", "4242 4242 4242 4242"), " please."]),
    ("card-2", ("card",), ["card ", ("CREDIT_CARD", "5555555555554444"), " exp ", ("CARD_EXPIRY", "12/29"), " cvv ", ("CVV", "123")]),
    ("iban-1", ("bank",), ["Pay to IBAN ", ("IBAN", "GB82 WEST 1234 5698 7654 32"), " today."]),
    ("swift-1", ("bank",), ["Wire via swift ", ("SWIFT_BIC", "DEUTDEFF"), " for the transfer."]),
    ("bank-1", ("bank",), ["bank account number: ", ("BANK_ACCOUNT_NUMBER", "00123456789"), " (savings)"]),
    ("crypto-1", ("bank",), ["Send to ", ("CRYPTO_WALLET", "0x52908400098527886E0F7030069857D2E4169EE7")]),
    # --- government / health ---
    ("ssn-1", ("gov",), ["SSN: ", ("US_SSN", "123-45-6789"), " on the form."]),
    ("tax-1", ("gov",), ["Company EIN: ", ("TAX_ID", "12-3456789"), " for filing."]),
    ("mrn-1", ("health",), ["MRN: ", ("MEDICAL_RECORD_NUMBER", "MR-0048213"), " admitted today."]),
    ("passport-1", ("gov",), ["passport number ", ("PASSPORT_NUMBER", "X1234567"), " expires soon."]),
    # --- secrets ---
    ("apikey-1", ("secret",), ["export KEY=", ("API_KEY", "sk-TESTFAKE0123456789abcdefghijklmnopqrstuvwx")]),
    ("token-1", ("secret",), ["Authorization: Bearer ", ("AUTH_TOKEN", "tkn_FAKE_0123456789abcdef0123456789abcdef")]),
    ("jwt-1", ("secret",), ["token=", ("JWT", "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ0ZXN0In0.c2lnbmF0dXJl")]),
    ("password-1", ("secret",), ["db password = ", ("PASSWORD", "Tr0ub4dor&3-fake")]),
    ("conn-1", ("secret",), ["DATABASE_URL=", ("CONNECTION_STRING", "postgres://app:fakepass@db.internal:5432/orders")]),
    ("cloud-secret-1", ("secret",), ["aws_secret_access_key=", ("CLOUD_SECRET", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY")]),
    ("recovery-1", ("secret",), ["backup codes: ", ("RECOVERY_CODE", "A1B2-C3D4-E5F6")]),
    # --- infrastructure ---
    ("internal-url-1", ("infra",), ["Open ", ("INTERNAL_URL", "http://wiki.corp/handbook"), " for the runbook."]),
    ("internal-host-1", ("infra",), ["ssh into ", ("INTERNAL_HOSTNAME", "build-01.corp.internal"), " and restart."]),
    ("url-1", ("infra",), ["Docs live at ", ("URL", "https://example.com/docs/start"), " for everyone."]),
    ("ip-1", ("infra",), ["The server ", ("IP_ADDRESS", "10.12.4.7"), " is down."]),
    ("ip-2", ("infra",), ["DNS resolver ", ("IP_ADDRESS", "8.8.8.8"), " answered slowly."]),
    # --- business ---
    ("deny-1", ("business",), ["Status of ", ("DENY_TERM", "Project Falcon"), " is green."]),
    ("bizsecret-1", ("business",), ["Q4 revenue forecast ", ("BUSINESS_SECRET", "is 14.2M, unreleased"), " until the board meets."]),
    # --- mixed ---
    ("mixed-1", ("mixed",), ["Hi ", ("PERSON", "Nora Haddad"), ", card ", ("CREDIT_CARD", "4111111111111111"),
                              " and mail ", ("EMAIL", "nora@example.com")]),
    ("mixed-2", ("mixed",), [("PERSON", "Omar Reyes"), " from ", ("ORGANIZATION", "Contoso Ltd"), " shared key ",
                              ("API_KEY", "sk-TESTFAKEzyxwvutsrqponmlkjihgfedcba9876543")]),
    # --- benign controls (nothing sensitive: a policy change must never affect these) ---
    ("benign-1", ("benign",), ["Please summarize the attached meeting agenda in three bullets."]),
    ("benign-2", ("benign",), ["What is the difference between a list and a tuple in Python?"]),
    ("benign-3", ("benign",), ["Draft a polite reminder that the report is due next week."]),
]


def build() -> list[EvalCase]:
    out = []
    for cid, tags, segments in CASES:
        text, spans = "", []
        for seg in segments:
            if isinstance(seg, tuple):
                label, value = seg
                spans.append(ExpectedSpan(label, len(text), len(text) + len(value)))
                text += value
            else:
                text += seg
        out.append(EvalCase(cid, text, tuple(spans), tags))
    return out


if __name__ == "__main__":
    target = ROOT / "app" / "eval_sets" / "default.jsonl"
    target.parent.mkdir(parents=True, exist_ok=True)
    cases = build()
    dump_jsonl(cases, target)
    print(f"wrote {len(cases)} cases -> {target}")

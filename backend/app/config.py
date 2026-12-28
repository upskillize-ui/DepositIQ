"""Fixed settings and wording used across the web service. No logic lives here."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]            # the project folder that holds backend/ and frontend/
WEB_DIR = ROOT / "frontend" / "public"                # the website files the service hands out
STALE_AFTER_DAYS = 7
DISCLAIMER = "This is general information, not financial advice. Please confirm the rate with the bank."

DEPOSIT_TYPES = {
    "FD": "Fixed deposit", "TaxFD": "Tax-saving fixed deposit", "RD": "Recurring deposit",
    "Savings": "Savings account", "Current": "Current account", "Flexi": "Flexi or sweep-in deposit",
    "NRE": "NRE deposit", "NRO": "NRO deposit",
}
NO_TENURE = {"Savings", "Current"}
BORROW_FD = {"RD", "Flexi", "NRO"}      # shown with the bank's fixed deposit rate as a guide until their own rates are loaded
PROFILES = {
    "individual": ("Individual", "General"), "senior": ("Senior citizen", "Senior"),
    "nri": ("NRI", "NRI"), "minor": ("Minor", "General"), "joint": ("Joint holders", "General"),
    "huf": ("HUF", "General"), "business": ("Business", "General"), "trust": ("Trust", "General"),
}
NOT_LOADED = ["Early-withdrawal penalty", "Partial withdrawal", "Compounding method per bank", "Payout options",
              "Minimum deposit", "Loan against deposit terms", "Online opening", "Branch locations",
              "RBI actions on banks", "Credit-deposit ratio"]

# PIN codes confirmed as Latur district from bank branch addresses. A PIN code not listed here is not matched.
PLACE_PINS = {"Latur": {"413511", "413512", "413515", "413517", "413519", "413520", "413522", "413527", "413531"}}

# Request limits. One copy of the app keeps these counts in its own memory.
RATE_LIMIT, RATE_WINDOW = 120, 60     # requests per visitor per minute, for /api
CHAT_LIMIT = 12                       # assistant messages per visitor per minute; each one costs money
MAX_BODY = 200_000                    # bytes; the largest honest request is far smaller
MAX_TRACKED = 20_000                  # visitors remembered by the limiter before it clears out idle ones
USER_TURN_MAX, ASSISTANT_TURN_MAX = 1500, 8000      # characters in one chat message

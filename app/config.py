"""Runtime settings, all read from environment variables (12-factor style)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _bool(name: str, default: bool = False) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class Settings:
    # Storage
    database_url: str = field(default_factory=lambda: os.getenv("DATABASE_URL", "sqlite:///./ndr.db"))

    # TMS
    tms_base_url: str = field(default_factory=lambda: os.getenv("TMS_BASE_URL", "https://d2fx6o52qv8n2b.cloudfront.net"))
    tms_api_key: str = field(default_factory=lambda: os.getenv("TMS_API_KEY", ""))
    tms_rate_per_minute: int = field(default_factory=lambda: int(os.getenv("TMS_RATE_PER_MINUTE", "28")))
    tms_timeout_s: float = field(default_factory=lambda: float(os.getenv("TMS_TIMEOUT_S", "10")))
    tms_max_attempts: int = field(default_factory=lambda: int(os.getenv("TMS_MAX_ATTEMPTS", "6")))

    # Feature flags
    eval_hooks_enabled: bool = field(default_factory=lambda: _bool("EVAL_HOOKS_ENABLED", False))
    poller_enabled: bool = field(default_factory=lambda: _bool("POLLER_ENABLED", bool(os.getenv("TMS_API_KEY"))))
    poll_max_age_h: int = field(default_factory=lambda: int(os.getenv("POLL_MAX_AGE_H", "48")))
    poll_interval_s: int = field(default_factory=lambda: int(os.getenv("POLL_INTERVAL_S", "120")))
    poll_max_new_per_cycle: int = field(default_factory=lambda: int(os.getenv("POLL_MAX_NEW_PER_CYCLE", "50")))
    scheduler_enabled: bool = field(default_factory=lambda: _bool("SCHEDULER_ENABLED", True))

    # Conversation timing
    reminder_after_s: int = field(default_factory=lambda: int(os.getenv("REMINDER_AFTER_S", "900")))
    handoff_after_s: int = field(default_factory=lambda: int(os.getenv("HANDOFF_AFTER_S", "900")))

    # LLM (optional, the agent works rules-only without it)
    llm_provider: str = field(default_factory=lambda: os.getenv("LLM_PROVIDER", "none").lower())
    llm_api_key: str = field(default_factory=lambda: os.getenv("LLM_API_KEY", ""))
    llm_model: str = field(default_factory=lambda: os.getenv("LLM_MODEL", ""))
    # INR per 1M tokens, for the cost-per-rescue metric
    llm_inr_per_m_input: float = field(default_factory=lambda: float(os.getenv("LLM_INR_PER_M_INPUT", "0")))
    llm_inr_per_m_output: float = field(default_factory=lambda: float(os.getenv("LLM_INR_PER_M_OUTPUT", "0")))
    # INR per outbound message (WhatsApp template cost etc.), for cost-per-rescue
    inr_per_message: float = field(default_factory=lambda: float(os.getenv("INR_PER_MESSAGE", "0.115")))

    # Ops console
    ops_token: str = field(default_factory=lambda: os.getenv("OPS_TOKEN", ""))
    turn_budget_s: float = field(default_factory=lambda: float(os.getenv("TURN_BUDGET_S", "18")))
    ops_contact: str = field(default_factory=lambda: os.getenv("OPS_CONTACT", "1800-123-4567"))
    brands_file: str = field(default_factory=lambda: os.getenv("BRANDS_FILE", "config/brands.yaml"))
    public_base_url: str = field(default_factory=lambda: os.getenv("PUBLIC_BASE_URL", ""))

    # Voice (bonus): a keypad call after the one reminder goes unanswered. Free by default: the call is
    # answered on the in-browser call page. Real phone calls need a Twilio account (paid; see README).
    voice_enabled: bool = field(default_factory=lambda: _bool("VOICE_ENABLED", False))
    voice_speech: bool = field(default_factory=lambda: _bool("VOICE_SPEECH", False))   # off: keypad only, no customer audio to any AI
    twilio_account_sid: str = field(default_factory=lambda: os.getenv("TWILIO_ACCOUNT_SID", ""))
    twilio_auth_token: str = field(default_factory=lambda: os.getenv("TWILIO_AUTH_TOKEN", ""))
    twilio_from: str = field(default_factory=lambda: os.getenv("TWILIO_FROM", ""))
    voice_test_to: str = field(default_factory=lambda: os.getenv("VOICE_TEST_TO", ""))   # trial: call only this verified number


settings = Settings()

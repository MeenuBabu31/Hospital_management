"""Shared chatbot provider error and compatibility helpers."""
from apps.chatbot.prompts import MEDICAL_ADVICE_REPLY, SYSTEM_INSTRUCTIONS, VERIFIED_FAQS


class ProviderUnavailable(Exception):
    """Safe provider failure surfaced as a friendly API error."""

    def __init__(self, message, *, category="provider_error", status_code=None):
        super().__init__(message)
        self.category = category
        self.status_code = status_code


def generate_assistant_reply(message, history=None):
    """Backward-compatible public reply helper; new code uses agent.run_chatbot."""
    from apps.chatbot.agent import run_chatbot

    result = run_chatbot(message=message, history=history or [], patient_mode=False)
    return result.reply, result.provider


__all__ = [
    "MEDICAL_ADVICE_REPLY",
    "ProviderUnavailable",
    "SYSTEM_INSTRUCTIONS",
    "VERIFIED_FAQS",
    "generate_assistant_reply",
]

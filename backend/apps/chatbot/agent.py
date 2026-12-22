
"""LangChain tool-calling agent configuration and execution for MediCare."""
from dataclasses import dataclass
from datetime import timedelta
import logging

from django.conf import settings
from django.utils import timezone
from langchain.agents import create_agent
from langchain_core.messages import AIMessage, HumanMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_groq import ChatGroq
from rest_framework.exceptions import PermissionDenied

from apps.chatbot.booking import (
    serialize_appointment_summary,
    serialize_guest_appointment_summary,
)
from apps.chatbot.prompts import (
    MEDICAL_ADVICE_REPLY,
    PATIENT_SYSTEM_PROMPT,
    PUBLIC_SYSTEM_PROMPT,
    is_clinical_request,
    sanitize_history,
)
from apps.chatbot.services import ProviderUnavailable
from apps.chatbot.tools import (
    ChatToolContext,
    build_patient_tools,
    build_public_tools,
)
from apps.users.models import PrimaryRole


logger = logging.getLogger(__name__)

CHATBOT_HTTP_USER_AGENT = "MediCare-Chatbot/1.0"
AGENT_RECURSION_LIMIT = 12


@dataclass
class AgentReply:
    reply: str
    provider: str
    proposal: dict | None = None
    appointment: dict | None = None
    otp_sent: bool = False


def _secret_value(value) -> str:
    """Extract a secret string without ever logging or serializing it."""
    if value is None:
        return ""
    getter = getattr(value, "get_secret_value", None)
    if callable(getter):
        return getter() or ""
    return str(value)


def _create_gemini_model():
    key = _secret_value(getattr(settings, "GEMINI_API_KEY", ""))
    if not key:
        raise ProviderUnavailable(
            "Gemini API key is not configured.",
            category="missing_api_key",
        )

    return ChatGoogleGenerativeAI(
        model=settings.GEMINI_MODEL,
        api_key=key,
        temperature=0.2,
        max_output_tokens=700,
        request_timeout=settings.CHATBOT_PROVIDER_TIMEOUT_SECONDS,
        retries=1,
    )


def _create_groq_model():
    key = _secret_value(getattr(settings, "GROQ_API_KEY", ""))
    if not key:
        raise ProviderUnavailable(
            "Groq API key is not configured.",
            category="missing_api_key",
        )

    return ChatGroq(
        model=settings.GROQ_MODEL,
        api_key=key,
        temperature=0.2,
        max_tokens=700,
        timeout=settings.CHATBOT_PROVIDER_TIMEOUT_SECONDS,
        max_retries=1,
        default_headers={"User-Agent": CHATBOT_HTTP_USER_AGENT},
    )


def _classify_provider_exception(exc: Exception) -> ProviderUnavailable:
    """Convert provider exceptions into safe, non-leaking error classifications."""
    if isinstance(exc, ProviderUnavailable):
        return exc

    hint = ""
    try:
        hint = str(exc).lower()
    except Exception:  # noqa: BLE001
        hint = ""

    status_code = getattr(exc, "status_code", None)
    if status_code is None:
        status_code = getattr(exc, "code", None)

    if not isinstance(status_code, int):
        response = getattr(exc, "response", None)
        status_code = getattr(response, "status_code", None)

    if not isinstance(status_code, int):
        status_code = None

    type_name = type(exc).__name__.lower()

    if status_code == 401 or any(
        term in hint
        for term in ("invalid api key", "api_key_invalid", "unauthenticated")
    ):
        category, reason = (
            "invalid_api_key",
            "Provider rejected API credentials.",
        )
    elif status_code == 403 and "model" in hint:
        category, reason = (
            "model_access_denied",
            "Provider account is not permitted to use the configured model.",
        )
    elif status_code == 403:
        category, reason = (
            "permission_denied",
            "Provider denied key or account access.",
        )
    elif status_code == 404 and "model" in hint:
        category, reason = (
            "unsupported_model",
            "Provider did not recognize the configured model.",
        )
    elif status_code == 404:
        category, reason = (
            "endpoint_not_found",
            "Provider endpoint was not found.",
        )
    elif status_code == 400 and "model" in hint and any(
        term in hint
        for term in ("not found", "unsupported", "does not exist", "decommissioned")
    ):
        category, reason = (
            "unsupported_model",
            "Provider did not recognize the configured model.",
        )
    elif status_code == 429:
        if any(
            term in hint
            for term in ("quota", "billing", "resource_exhausted")
        ):
            category, reason = (
                "quota_exceeded",
                "Provider quota or billing limit was reached.",
            )
        else:
            category, reason = (
                "rate_limited",
                "Provider rate limit was reached.",
            )
    elif status_code == 400:
        category, reason = (
            "invalid_request",
            "Provider rejected the request format or parameters.",
        )
    elif status_code in (408, 504) or "timeout" in type_name:
        category, reason = (
            "network_timeout",
            "Provider request timed out.",
        )
    elif "connect" in type_name or "network" in type_name:
        category, reason = (
            "network_error",
            "Could not connect to provider.",
        )
    else:
        category, reason = (
            "provider_error",
            "Provider request failed.",
        )

    return ProviderUnavailable(
        reason,
        category=category,
        status_code=status_code,
    )


def _message_text(message) -> str:
    content = getattr(message, "content", "")

    if isinstance(content, str):
        return content.strip()

    if isinstance(content, list):
        parts: list[str] = []

        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                text = block.get("text")
                if isinstance(text, str) and block.get("type") in (
                    None,
                    "text",
                    "text_delta",
                ):
                    parts.append(text)

        return "".join(parts).strip()

    return str(content or "").strip()


def _build_messages(
    message: str,
    history,
    pending_confirmation: bool,
) -> list:
    messages: list = []

    for item in sanitize_history(history):
        if item["role"] == "user":
            messages.append(HumanMessage(content=item["content"]))
        else:
            messages.append(AIMessage(content=item["content"]))

    messages.append(HumanMessage(content=message))
    return messages


def _final_reply(result) -> str:
    messages = result.get("messages", []) if isinstance(result, dict) else []

    for message in reversed(messages):
        if getattr(message, "type", None) == "ai" or isinstance(
            message,
            AIMessage,
        ):
            if getattr(message, "tool_calls", None):
                continue

            text = _message_text(message)
            if text:
                return text

    return ""


def _run_with_provider(
    *,
    provider_name: str,
    model_factory,
    tools,
    system_prompt: str,
    messages: list,
    context: ChatToolContext,
) -> AgentReply:
    model = model_factory()

    agent = create_agent(
        model=model,
        tools=tools,
        system_prompt=system_prompt,
    )

    result = agent.invoke(
        {"messages": list(messages)},
        config={"recursion_limit": AGENT_RECURSION_LIMIT},
    )

    reply = _final_reply(result)

    if not reply:
        raise ProviderUnavailable(
            "Provider returned no usable text.",
            category="malformed_response",
        )

    proposal = None

    if (
        context.proposal_created_this_turn
        and context.last_confirmed_appointment is None
    ):
        proposal = context.last_proposal

    appointment = None
    if context.last_confirmed_appointment is not None:
        appointment = (
            serialize_appointment_summary(context.last_confirmed_appointment)
            if context.patient_mode
            else serialize_guest_appointment_summary(context.last_confirmed_appointment)
        )

    return AgentReply(
        reply=reply,
        provider=provider_name,
        proposal=proposal,
        appointment=appointment,
        otp_sent=context.guest_otp_sent_this_turn,
    )


def run_chatbot(
    *,
    message: str,
    history=None,
    actor=None,
    patient_mode: bool = False,
    pending_proposal_token: str = "",
) -> AgentReply:
    """Execute the LangChain agent with Gemini primary and Groq fallback."""

    if is_clinical_request(message):
        return AgentReply(
            reply=MEDICAL_ADVICE_REPLY,
            provider="safety",
        )

    today = timezone.localdate()
    date_context = (
        f"\n\nToday's local date is {today.isoformat()} ({today.strftime('%A')}). "
        f"Tomorrow is {(today + timedelta(days=1)).isoformat()}."
    )

    if patient_mode:
        if (
            actor is None
            or getattr(actor, "primary_role", None) != PrimaryRole.PATIENT
        ):
            raise PermissionDenied(
                "Only authenticated patient accounts can use the patient assistant."
            )

        context = ChatToolContext(
            actor=actor,
            patient_mode=True,
            pending_proposal_token=(pending_proposal_token or "").strip(),
        )

        tools = build_patient_tools(context)
        system_prompt = PATIENT_SYSTEM_PROMPT + date_context

        if context.pending_proposal_token:
            system_prompt += (
                "\n\nA previous booking proposal is awaiting explicit patient confirmation. "
                "If the patient clearly confirms it in their latest message, call "
                "confirm_appointment_proposal with confirmed=true. Do not confirm unless the "
                "patient explicitly agrees, and never ask for or reveal the proposal token."
            )

    else:
        context = ChatToolContext(
            patient_mode=False,
            pending_proposal_token=(pending_proposal_token or "").strip(),
        )
        tools = build_public_tools(context)

        system_prompt = PUBLIC_SYSTEM_PROMPT + date_context + """

For list requests, provide a direct list instead of asking a follow-up question. If a tool returns no matching record, state that no matching doctors or departments are currently listed. When asked about unsupported hospital information, be transparent that it is not configured in the information available to you. Do not request passwords or patient identifiers.
"""
        if context.pending_proposal_token:
            system_prompt += (
                "\n\nA guest booking proposal is already created and awaiting visitor confirmation or OTP verification. "
                "If the visitor confirms the summary and asks for the verification code, call send_guest_booking_otp. "
                "If the visitor provides a 6-digit OTP to complete the booking, call confirm_guest_booking_proposal with confirmed=true and that otp. "
                "If the visitor cancels, call confirm_guest_booking_proposal with confirmed=false. Never ask for or reveal the proposal token."
            )

    messages = _build_messages(
        message,
        history,
        bool(pending_proposal_token),
    )

    providers = (
        ("gemini", _create_gemini_model),
        ("groq", _create_groq_model),
    )

    for provider_name, model_factory in providers:
        try:
            return _run_with_provider(
                provider_name=provider_name,
                model_factory=model_factory,
                tools=tools,
                system_prompt=system_prompt,
                messages=messages,
                context=context,
            )

        except Exception as exc:  # noqa: BLE001
            safe_error = _classify_provider_exception(exc)

            logger.warning(
                "chatbot_provider_failure provider=%s http_status=%s category=%s message=%s",
                provider_name,
                safe_error.status_code
                if safe_error.status_code is not None
                else "none",
                safe_error.category,
                str(safe_error),
            )

            continue

    raise ProviderUnavailable(
        "The assistant is temporarily unavailable. Please try again shortly."
    )

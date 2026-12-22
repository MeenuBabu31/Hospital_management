"""Tests for the LangChain tool-calling MediCare chatbot."""
from datetime import date, time, timedelta
import json
from unittest.mock import patch

from django.core import mail
from django.core.cache import cache
from django.test import TransactionTestCase
from django.utils import timezone
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field
from rest_framework.test import APIClient

from apps.appointments.models import Appointment, AppointmentStatus
from apps.chatbot.agent import AgentReply, run_chatbot
from apps.chatbot.booking import BookingProposalError
from apps.chatbot.models import GuestBookingOTP, GuestOTPUse
from apps.chatbot.prompts import MEDICAL_ADVICE_REPLY, sanitize_history
from apps.chatbot.services import ProviderUnavailable
from apps.chatbot.tools import ChatToolContext, build_patient_tools, build_public_tools
from apps.departments.models import Department
from apps.doctors.models import (
    DoctorLeave,
    DoctorProfile,
    DoctorSchedule,
    DoctorSlotOverride,
    LeaveStatus,
    LeaveType,
)
from apps.doctors.services import DoctorLeaveService
from apps.patients.models import PatientProfile
from apps.rbac.models import RolePermissionAssignment
from apps.rbac.services import RBACService
from apps.users.models import PrimaryRole, User
from apps.users.services import AuthService


class ScriptedToolChatModel(BaseChatModel):
    """Deterministic LangChain chat model that can emit scripted tool calls."""

    responses: list = Field(default_factory=list)
    call_index: int = 0
    bound_tool_names: list = Field(default_factory=list)
    seen_messages: list = Field(default_factory=list)
    raise_on_generate: bool = False

    @property
    def _llm_type(self):
        return "scripted-tool-chat-model"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        if self.raise_on_generate:
            raise RuntimeError("secret-provider-detail-that-must-not-be-logged")
        self.seen_messages.append(
            [
                {"type": getattr(message, "type", ""), "content": str(getattr(message, "content", ""))}
                for message in messages
            ]
        )
        response = self.responses[min(self.call_index, len(self.responses) - 1)]
        self.call_index += 1
        return ChatResult(generations=[ChatGeneration(message=response)])

    def bind_tools(self, tools, **kwargs):
        self.bound_tool_names = [getattr(item, "name", str(item)) for item in tools]
        return self


def tool_call(name, args, call_id="call_1"):
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": call_id, "type": "tool_call"}],
    )


def invoke_tool(tools, name, **args):
    selected = next(tool for tool in tools if tool.name == name)
    raw = selected.invoke(args)
    return json.loads(raw) if isinstance(raw, str) else raw


class ChatbotTestBase(TransactionTestCase):
    def setUp(self):
        RBACService.seed_default_assignments()
        self.client = APIClient()

        self.department = Department.objects.create(
            name="Cardiology", code="CARD", description="Heart care", floor_location="Floor 2"
        )
        self.inactive_department = Department.objects.create(
            name="Closed Wing", code="CLOSED", is_active=False
        )

        self.doctor_user = User.objects.create_user(
            email="doctor@example.test",
            password="Test-password-123!",
            full_name="Dr. Asha Rao",
            primary_role=PrimaryRole.DOCTOR,
            is_email_verified=True,
        )
        self.doctor = DoctorProfile.objects.create(
            user=self.doctor_user,
            department=self.department,
            specialization="Cardiology",
            qualification="MD",
            license_number="TEST-LICENSE-1",
            bio="Heart specialist",
        )

        self.appointment_date = date.today() + timedelta(days=7)
        self.schedule = DoctorSchedule.objects.create(
            doctor=self.doctor,
            day_of_week=self.appointment_date.weekday(),
            start_time=time(9, 0),
            end_time=time(11, 0),
            slot_duration_minutes=15,
        )

        self.patient = User.objects.create_user(
            email="patient@example.test",
            password="Test-password-123!",
            full_name="Test Patient",
            phone="9876543210",
            primary_role=PrimaryRole.PATIENT,
            is_email_verified=True,
        )
        self.patient_profile = PatientProfile.objects.get(user=self.patient)
        self.other_patient = User.objects.create_user(
            email="other.patient@example.test",
            password="Test-password-123!",
            full_name="Other Patient",
            phone="9123456780",
            primary_role=PrimaryRole.PATIENT,
            is_email_verified=True,
        )
        self.other_patient_profile = PatientProfile.objects.get(user=self.other_patient)

    def _auth_as(self, user):
        tokens = AuthService.issue_tokens(user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")

    def _appointment_for(self, user, *, start=time(9, 0), end=time(9, 15), reference="APT-TEST-0001"):
        from django.db.models import Max

        booking_number = (Appointment.objects.filter(
            doctor=self.doctor, appointment_date=self.appointment_date, start_time=start,
        ).aggregate(value=Max("booking_number"))["value"] or 0) + 1
        return Appointment.objects.create(
            reference_number=reference,
            patient=PatientProfile.objects.get(user=user),
            doctor=self.doctor,
            department=self.department,
            appointment_date=self.appointment_date,
            start_time=start,
            end_time=end,
            booking_number=booking_number,
            status=AppointmentStatus.BOOKED,
        )


class ChatbotApiTests(ChatbotTestBase):
    @patch("apps.chatbot.views.run_chatbot", return_value=AgentReply("Our clinic is open.", "groq"))
    def test_public_chat_api_uses_public_agent(self, run_chatbot_mock):
        response = self.client.post(
            "/api/v1/chatbot/public/message/",
            {"message": "Tell me about the clinic"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["reply"], "Our clinic is open.")
        self.assertEqual(response.data["provider"], "groq")
        self.assertNotIn("proposal", response.data)
        self.assertNotIn("appointment", response.data)
        run_chatbot_mock.assert_called_once_with(
            message="Tell me about the clinic",
            history=[],
            patient_mode=False,
        )

    @patch("apps.chatbot.views.run_chatbot", return_value=AgentReply("Public answer.", "gemini"))
    def test_public_chat_ignores_patient_credentials(self, run_chatbot_mock):
        self._auth_as(self.patient)
        response = self.client.post(
            "/api/v1/chatbot/public/message/",
            {"message": "What departments exist?"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        kwargs = run_chatbot_mock.call_args.kwargs
        self.assertNotIn("actor", kwargs)
        self.assertFalse(kwargs["patient_mode"])

    @patch("apps.chatbot.views.run_chatbot", return_value=AgentReply("Appointments are available.", "gemini"))
    def test_patient_chat_api_uses_jwt_identity_and_pending_token(self, run_chatbot_mock):
        self._auth_as(self.patient)
        response = self.client.post(
            "/api/v1/chatbot/patient/message/",
            {
                "message": "Yes, please confirm.",
                "history": [{"role": "assistant", "content": "Please confirm the proposal."}],
                "pending_proposal_token": "signed-pending-token",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["reply"], "Appointments are available.")
        run_chatbot_mock.assert_called_once()
        kwargs = run_chatbot_mock.call_args.kwargs
        self.assertEqual(kwargs["actor"], self.patient)
        self.assertTrue(kwargs["patient_mode"])
        self.assertEqual(kwargs["pending_proposal_token"], "signed-pending-token")
        self.assertEqual(kwargs["history"], [{"role": "assistant", "content": "Please confirm the proposal."}])

    @patch(
        "apps.chatbot.views.run_chatbot",
        return_value=AgentReply(
            "Please confirm.",
            "gemini",
            proposal={"confirmation_required": True, "proposal_token": "signed-token", "doctor_name": "Dr. Asha Rao"},
        ),
    )
    def test_patient_chat_api_returns_structured_proposal(self, _run_chatbot):
        self._auth_as(self.patient)
        response = self.client.post(
            "/api/v1/chatbot/patient/message/",
            {"message": "Book a cardiologist"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["proposal"]["proposal_token"], "signed-token")

    def test_patient_chat_requires_jwt(self):
        self.client.credentials()
        response = self.client.post(
            "/api/v1/chatbot/patient/message/",
            {"message": "How do I book an appointment?"},
            format="json",
        )
        self.assertEqual(response.status_code, 401)

    def test_non_patient_cannot_use_patient_chat(self):
        self._auth_as(self.doctor_user)
        response = self.client.post(
            "/api/v1/chatbot/patient/message/",
            {"message": "Show my appointments"},
            format="json",
        )
        self.assertEqual(response.status_code, 403)

    @patch("apps.chatbot.views.run_chatbot", return_value=AgentReply("Here are the slots.", "gemini"))
    def test_patient_live_availability_questions_use_langchain_agent(self, run_chatbot_mock):
        self._auth_as(self.patient)
        response = self.client.post(
            "/api/v1/chatbot/patient/message/",
            {"message": "Can Dr. Rao see me next week?"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["provider"], "gemini")
        run_chatbot_mock.assert_called_once()

    def test_proposal_and_confirmation_create_booking_after_explicit_confirmation(self):
        self._auth_as(self.patient)
        proposal = self.client.post(
            "/api/v1/chatbot/patient/proposal/",
            {
                "doctor_id": str(self.doctor.pk),
                "appointment_date": self.appointment_date.isoformat(),
                "start_time": "09:00",
                "reason": "Routine visit",
            },
            format="json",
        )
        self.assertEqual(proposal.status_code, 200)
        self.assertTrue(proposal.data["confirmation_required"])
        self.assertFalse(Appointment.objects.exists())

        cancelled = self.client.post(
            "/api/v1/chatbot/patient/confirm/",
            {"proposal_token": proposal.data["proposal_token"], "confirmed": False},
            format="json",
        )
        self.assertEqual(cancelled.status_code, 200)
        self.assertFalse(Appointment.objects.exists())

        confirmation = self.client.post(
            "/api/v1/chatbot/patient/confirm/",
            {"proposal_token": proposal.data["proposal_token"], "confirmed": True},
            format="json",
        )
        self.assertEqual(confirmation.status_code, 201)
        self.assertEqual(confirmation.data["appointment_date"], self.appointment_date.isoformat())
        appointment = Appointment.objects.get()
        self.assertEqual(appointment.patient.user, self.patient)
        self.assertEqual(appointment.doctor, self.doctor)
        self.assertEqual(appointment.reason, "Routine visit")

    def test_proposal_rejects_unavailable_slot(self):
        self._auth_as(self.patient)
        unavailable_date = self.appointment_date + timedelta(days=1)
        response = self.client.post(
            "/api/v1/chatbot/patient/proposal/",
            {
                "doctor_id": str(self.doctor.pk),
                "appointment_date": unavailable_date.isoformat(),
                "start_time": "09:00",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 409)
        self.assertFalse(Appointment.objects.exists())

    def test_proposal_is_bound_to_authenticated_patient(self):
        self._auth_as(self.patient)
        proposal = self.client.post(
            "/api/v1/chatbot/patient/proposal/",
            {
                "doctor_id": str(self.doctor.pk),
                "appointment_date": self.appointment_date.isoformat(),
                "start_time": "09:00",
            },
            format="json",
        )
        self.assertEqual(proposal.status_code, 200)

        self._auth_as(self.other_patient)
        response = self.client.post(
            "/api/v1/chatbot/patient/confirm/",
            {"proposal_token": proposal.data["proposal_token"], "confirmed": True},
            format="json",
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Appointment.objects.exists())

    def test_provider_unavailable_returns_503_without_leaking_details(self):
        self.client.credentials()
        with patch(
            "apps.chatbot.views.run_chatbot",
            side_effect=ProviderUnavailable("The assistant is temporarily unavailable. Please try again shortly."),
        ):
            response = self.client.post(
                "/api/v1/chatbot/public/message/",
                {"message": "Tell me about cardiology"},
                format="json",
            )
        self.assertEqual(response.status_code, 503)
        self.assertIn("temporarily unavailable", response.data["detail"])


class ChatbotToolTests(ChatbotTestBase):
    def _patient_context(self, user=None, pending_proposal_token=""):
        return ChatToolContext(
            actor=user or self.patient,
            patient_mode=True,
            pending_proposal_token=pending_proposal_token,
        )

    def test_public_tools_only_expose_directory_search(self):
        tools = build_public_tools()
        self.assertEqual(
            [tool.name for tool in tools],
            [
                "search_departments",
                "search_doctors",
                "find_available_doctors_on_date",
                "get_doctor_schedules",
                "get_available_appointment_slots",
                "create_guest_booking_proposal",
                "send_guest_booking_otp",
                "confirm_guest_booking_proposal",
            ],
        )
        self.assertNotIn("get_my_appointments", [tool.name for tool in tools])
        self.assertNotIn("create_appointment_booking_proposal", [tool.name for tool in tools])
        self.assertNotIn("confirm_appointment_proposal", [tool.name for tool in tools])

        public_department = invoke_tool(tools, "search_departments", query="Cardio")
        self.assertTrue(public_department["ok"])
        self.assertEqual([row["code"] for row in public_department["departments"]], ["CARD"])

        all_departments = invoke_tool(tools, "search_departments")
        self.assertNotIn("CLOSED", [row["code"] for row in all_departments["departments"]])

        all_doctors = invoke_tool(tools, "search_doctors")
        self.assertEqual(all_doctors["count"], 1)
        self.assertEqual(all_doctors["doctors"][0]["name"], "Dr. Asha Rao")
        self.assertEqual(all_doctors["doctors"][0]["specialization"], "Cardiology")
        self.assertEqual(all_doctors["doctors"][0]["department"], "Cardiology")
        self.assertEqual(all_doctors["doctors"][0]["qualification"], "MD")
        self.assertTrue(all_doctors["doctors"][0]["available"])

        by_department = invoke_tool(tools, "search_doctors", department="Cardiology")
        self.assertEqual([row["name"] for row in by_department["doctors"]], ["Dr. Asha Rao"])
        available = invoke_tool(tools, "search_doctors", available_only=True)
        self.assertEqual(available["count"], 1)

        doctors = invoke_tool(tools, "search_doctors", query="Asha")
        self.assertTrue(doctors["ok"])
        self.assertEqual(doctors["doctors"][0]["name"], "Dr. Asha Rao")
        self.assertNotIn("email", doctors["doctors"][0])
        self.assertNotIn("phone", doctors["doctors"][0])
        self.assertNotIn("license_number", doctors["doctors"][0])

    def test_patient_tools_expose_expected_tools_without_identity_inputs(self):
        tools = build_patient_tools(self._patient_context())
        self.assertEqual(
            [tool.name for tool in tools],
            [
                "search_departments",
                "search_doctors",
                "get_doctor_schedules",
                "get_available_appointment_slots",
                "create_appointment_booking_proposal",
                "confirm_appointment_proposal",
                "get_my_appointments",
            ],
        )
        forbidden = {"patient_id", "patient", "registration_number", "user_id", "email", "actor"}
        for tool in tools:
            self.assertFalse(forbidden.intersection(tool.args.keys()), tool.name)

    def test_schedule_and_slot_tools_reuse_availability_service(self):
        context = self._patient_context()
        tools = build_patient_tools(context)

        schedules = invoke_tool(tools, "get_doctor_schedules", doctor_id=str(self.doctor.pk))
        self.assertTrue(schedules["ok"])
        self.assertEqual(schedules["weekly_schedule"][0]["day"], self.appointment_date.strftime("%A"))
        self.assertEqual(schedules["weekly_schedule"][0]["start_time"], "09:00")

        with patch(
            "apps.chatbot.tools.DoctorAvailabilityService.get_available_slots",
            wraps=__import__("apps.doctors.services", fromlist=["DoctorAvailabilityService"]).DoctorAvailabilityService.get_available_slots,
        ) as availability:
            slots = invoke_tool(
                tools,
                "get_available_appointment_slots",
                doctor_id=str(self.doctor.pk),
                appointment_date=self.appointment_date.isoformat(),
            )
        availability.assert_called_once_with(self.doctor, self.appointment_date)
        self.assertTrue(slots["ok"])
        self.assertIn("09:00", [item["start_time"] for item in slots["slots"]])

        invalid = invoke_tool(
            tools,
            "get_available_appointment_slots",
            doctor_id="not-a-uuid",
            appointment_date=self.appointment_date.isoformat(),
        )
        self.assertFalse(invalid["ok"])

    def test_patient_context_rejects_non_patient_accounts(self):
        with self.assertRaises(Exception):
            build_patient_tools(ChatToolContext())

        context = ChatToolContext(actor=self.doctor_user, patient_mode=True)
        result = invoke_tool(build_patient_tools(context), "get_my_appointments")
        self.assertFalse(result["ok"])
        self.assertIn("Only authenticated patient", result["error"])

    def test_booking_proposal_tool_requires_separate_explicit_confirmation(self):
        context = self._patient_context()
        tools = build_patient_tools(context)
        proposal_result = invoke_tool(
            tools,
            "create_appointment_booking_proposal",
            doctor_id=str(self.doctor.pk),
            appointment_date=self.appointment_date.isoformat(),
            start_time="09:00",
            reason="Checkup",
        )
        self.assertTrue(proposal_result["ok"])
        self.assertTrue(proposal_result["confirmation_required"])
        self.assertNotIn("proposal_token", proposal_result["proposal"])
        self.assertFalse(Appointment.objects.exists())
        self.assertIn("proposal_token", context.last_proposal)

        not_confirmed = invoke_tool(tools, "confirm_appointment_proposal", confirmed=False)
        self.assertFalse(not_confirmed["ok"])
        self.assertFalse(Appointment.objects.exists())

        same_turn = invoke_tool(tools, "confirm_appointment_proposal", confirmed=True)
        self.assertFalse(same_turn["ok"])
        self.assertFalse(Appointment.objects.exists())

        next_turn = self._patient_context(pending_proposal_token=context.last_proposal["proposal_token"])
        next_tools = build_patient_tools(next_turn)
        confirmed = invoke_tool(next_tools, "confirm_appointment_proposal", confirmed=True)
        self.assertTrue(confirmed["ok"])
        self.assertIn("reference_number", confirmed["appointment"])
        self.assertEqual(Appointment.objects.count(), 1)
        appointment = Appointment.objects.get()
        self.assertEqual(appointment.patient.user, self.patient)

        repeated = invoke_tool(next_tools, "confirm_appointment_proposal", confirmed=True)
        self.assertTrue(repeated["ok"])
        self.assertEqual(
            repeated["appointment"]["reference_number"],
            confirmed["appointment"]["reference_number"],
        )
        self.assertEqual(Appointment.objects.count(), 1)

        other_context = self._patient_context(
            user=self.other_patient,
            pending_proposal_token=context.last_proposal["proposal_token"],
        )
        other_result = invoke_tool(
            build_patient_tools(other_context),
            "confirm_appointment_proposal",
            confirmed=True,
        )
        self.assertFalse(other_result["ok"])
        self.assertEqual(Appointment.objects.count(), 1)

    def test_confirm_tool_rejects_missing_or_invalid_proposals(self):
        missing = invoke_tool(
            build_patient_tools(self._patient_context()),
            "confirm_appointment_proposal",
            confirmed=True,
        )
        self.assertFalse(missing["ok"])

        invalid = invoke_tool(
            build_patient_tools(self._patient_context(pending_proposal_token="invalid-token")),
            "confirm_appointment_proposal",
            confirmed=True,
        )
        self.assertFalse(invalid["ok"])
        self.assertFalse(Appointment.objects.exists())

    def test_own_appointments_tool_is_strictly_scoped_to_authenticated_patient(self):
        own = self._appointment_for(self.patient, start=time(9, 0), end=time(9, 15), reference="APT-OWN-1")
        self._appointment_for(
            self.other_patient, start=time(9, 15), end=time(9, 30), reference="APT-OTHER-1"
        )
        result = invoke_tool(
            build_patient_tools(self._patient_context()),
            "get_my_appointments",
            upcoming_only=True,
        )
        self.assertTrue(result["ok"])
        self.assertEqual([item["reference_number"] for item in result["appointments"]], [own.reference_number])
        self.assertNotIn("APT-OTHER-1", json.dumps(result))

        filtered = invoke_tool(
            build_patient_tools(self._patient_context()),
            "get_my_appointments",
            status_filter="CANCELLED",
        )
        self.assertTrue(filtered["ok"])
        self.assertEqual(filtered["appointments"], [])

        invalid_status = invoke_tool(
            build_patient_tools(self._patient_context()),
            "get_my_appointments",
            status_filter="NOT_A_STATUS",
        )
        self.assertFalse(invalid_status["ok"])

    def test_tool_validation_errors_are_safe_and_logging_is_sanitized(self):
        self._appointment_for(self.patient, reference="APT-LOG-1")
        tools = build_patient_tools(self._patient_context())

        with self.assertLogs("apps.chatbot.tools", level="INFO") as captured:
            result = invoke_tool(
                tools,
                "create_appointment_booking_proposal",
                doctor_id="bad-id",
                appointment_date="not-a-date",
                start_time="09:00",
            )
            appointments = invoke_tool(tools, "get_my_appointments", upcoming_only=True)

        self.assertFalse(result["ok"])
        self.assertTrue(appointments["ok"])
        log_text = "\n".join(captured.output)
        self.assertIn("create_appointment_booking_proposal", log_text)
        self.assertIn("get_my_appointments", log_text)
        self.assertNotIn(self.patient.email, log_text)
        self.assertNotIn(self.patient.registration_number, log_text)
        self.assertNotIn(self.patient.phone, log_text)

    def test_booking_tools_respect_patient_permissions(self):
        RolePermissionAssignment.objects.filter(
            primary_role=PrimaryRole.PATIENT,
            permission__code="appointment.book_own",
        ).delete()
        RBACService.invalidate_cache()
        result = invoke_tool(
            build_patient_tools(self._patient_context()),
            "create_appointment_booking_proposal",
            doctor_id=str(self.doctor.pk),
            appointment_date=self.appointment_date.isoformat(),
            start_time="09:00",
        )
        self.assertFalse(result["ok"])
        self.assertIn("not allowed to book", result["error"])
        self.assertFalse(Appointment.objects.exists())


class ChatbotAgentTests(ChatbotTestBase):
    @patch("apps.chatbot.agent._create_groq_model")
    @patch("apps.chatbot.agent._create_gemini_model")
    def test_agent_uses_gemini_primary_and_binds_public_tools(self, gemini_factory, groq_factory):
        model = ScriptedToolChatModel(responses=[AIMessage(content="Gemini answer")])
        gemini_factory.return_value = model

        result = run_chatbot(message="What departments are available?", history=[])

        self.assertEqual(result.reply, "Gemini answer")
        self.assertEqual(result.provider, "gemini")
        self.assertIsNone(result.proposal)
        self.assertEqual(
            model.bound_tool_names,
            [
                "search_departments",
                "search_doctors",
                "find_available_doctors_on_date",
                "get_doctor_schedules",
                "get_available_appointment_slots",
                "create_guest_booking_proposal",
                "send_guest_booking_otp",
                "confirm_guest_booking_proposal",
            ],
        )
        groq_factory.assert_not_called()

    @patch("apps.chatbot.agent._create_groq_model")
    @patch("apps.chatbot.agent._create_gemini_model")
    def test_agent_falls_back_to_groq_when_gemini_fails(self, gemini_factory, groq_factory):
        gemini_factory.return_value = ScriptedToolChatModel(raise_on_generate=True)
        groq_model = ScriptedToolChatModel(responses=[AIMessage(content="Groq fallback answer")])
        groq_factory.return_value = groq_model

        with self.assertLogs("apps.chatbot.agent", level="WARNING") as captured:
            result = run_chatbot(message="What departments are available?", history=[])

        self.assertEqual((result.reply, result.provider), ("Groq fallback answer", "groq"))
        log_text = "\n".join(captured.output)
        self.assertIn("provider=gemini", log_text)
        self.assertNotIn("secret-provider-detail", log_text)

    @patch("apps.chatbot.agent._create_groq_model")
    @patch("apps.chatbot.agent._create_gemini_model")
    def test_both_provider_failures_return_friendly_error(self, gemini_factory, groq_factory):
        gemini_factory.side_effect = ProviderUnavailable("unavailable", category="provider_error")
        groq_factory.side_effect = ProviderUnavailable("unavailable", category="provider_error")

        with self.assertLogs("apps.chatbot.agent", level="WARNING"):
            with self.assertRaisesMessage(ProviderUnavailable, "The assistant is temporarily unavailable"):
                run_chatbot(message="What departments are available?", history=[])

    @patch("apps.chatbot.agent._create_groq_model")
    @patch("apps.chatbot.agent._create_gemini_model")
    def test_clinical_questions_bypass_both_providers(self, gemini_factory, groq_factory):
        result = run_chatbot(message="What medicine should I take for fever?", history=[])
        self.assertEqual((result.reply, result.provider), (MEDICAL_ADVICE_REPLY, "safety"))
        gemini_factory.assert_not_called()
        groq_factory.assert_not_called()

    @patch("apps.chatbot.agent._create_groq_model")
    @patch("apps.chatbot.agent._create_gemini_model")
    def test_real_langchain_agent_executes_public_tool_call(self, gemini_factory, groq_factory):
        model = ScriptedToolChatModel(
            responses=[
                tool_call("search_departments", {"query": "Cardio"}),
                AIMessage(content="Cardiology is available on Floor 2."),
            ]
        )
        gemini_factory.return_value = model
        with patch(
            "apps.chatbot.tools._search_departments",
            wraps=__import__("apps.chatbot.tools", fromlist=["_search_departments"])._search_departments,
        ) as search:
            result = run_chatbot(message="Tell me about cardiology", history=[])

        self.assertEqual(result.reply, "Cardiology is available on Floor 2.")
        self.assertEqual(result.provider, "gemini")
        search.assert_called_once_with("Cardio")
        groq_factory.assert_not_called()

    @patch("apps.chatbot.agent._create_groq_model")
    @patch("apps.chatbot.agent._create_gemini_model")
    def test_public_all_doctors_request_can_call_unfiltered_directory(self, gemini_factory, groq_factory):
        model = ScriptedToolChatModel(
            responses=[
                tool_call("search_doctors", {}),
                AIMessage(content="Dr. Asha Rao — Cardiology, MD, available."),
            ]
        )
        gemini_factory.return_value = model
        with patch(
            "apps.chatbot.tools._search_public_doctors",
            wraps=__import__("apps.chatbot.tools", fromlist=["_search_public_doctors"])._search_public_doctors,
        ) as lookup:
            result = run_chatbot(message="List all doctors", history=[])
        self.assertIn("Dr. Asha Rao", result.reply)
        lookup.assert_called_once_with("", "", False)
        groq_factory.assert_not_called()

    @patch("apps.chatbot.agent._create_groq_model")
    @patch("apps.chatbot.agent._create_gemini_model")
    def test_real_langchain_patient_agent_creates_proposal_without_booking(self, gemini_factory, groq_factory):
        model = ScriptedToolChatModel(
            responses=[
                tool_call(
                    "create_appointment_booking_proposal",
                    {
                        "doctor_id": str(self.doctor.pk),
                        "appointment_date": self.appointment_date.isoformat(),
                        "start_time": "09:00",
                        "reason": "Routine visit",
                    },
                ),
                AIMessage(content="I found a slot. Please confirm if you want to book it."),
            ]
        )
        gemini_factory.return_value = model

        result = run_chatbot(
            message="Book Dr. Rao next week at 9",
            history=[],
            actor=self.patient,
            patient_mode=True,
        )

        self.assertEqual(result.provider, "gemini")
        self.assertIsNotNone(result.proposal)
        self.assertIn("proposal_token", result.proposal)
        self.assertIsNone(result.appointment)
        self.assertFalse(Appointment.objects.exists())
        self.assertEqual(
            model.bound_tool_names,
            [
                "search_departments",
                "search_doctors",
                "get_doctor_schedules",
                "get_available_appointment_slots",
                "create_appointment_booking_proposal",
                "confirm_appointment_proposal",
                "get_my_appointments",
            ],
        )

    @patch("apps.chatbot.agent._create_groq_model")
    @patch("apps.chatbot.agent._create_gemini_model")
    def test_patient_prompt_and_messages_exclude_private_identity_and_clinical_history(
        self, gemini_factory, groq_factory
    ):
        model = ScriptedToolChatModel(responses=[AIMessage(content="Here to help.")])
        gemini_factory.return_value = model
        history = [
            {"role": "user", "content": "I have a fever, what medicine should I take?"},
            {"role": "assistant", "content": MEDICAL_ADVICE_REPLY},
            {"role": "user", "content": "What are your departments?"},
        ]
        run_chatbot(
            message="Tell me about hospital services.",
            history=history,
            actor=self.patient,
            patient_mode=True,
        )
        sent_text = json.dumps(model.seen_messages)
        self.assertNotIn(self.patient.email, sent_text)
        self.assertNotIn(self.patient.registration_number, sent_text)
        self.assertNotIn(self.patient.phone, sent_text)
        self.assertNotIn("fever", sent_text.lower())
        self.assertNotIn("what medicine", sent_text.lower())
        self.assertEqual(sanitize_history(history), [
            {"role": "assistant", "content": MEDICAL_ADVICE_REPLY},
            {"role": "user", "content": "What are your departments?"},
        ])

    @patch("apps.chatbot.agent._create_groq_model")
    @patch("apps.chatbot.agent._create_gemini_model")
    def test_non_patient_identity_is_rejected_for_patient_agent(self, gemini_factory, groq_factory):
        with self.assertRaises(Exception):
            run_chatbot(
                message="Show my appointments",
                history=[],
                actor=self.doctor_user,
                patient_mode=True,
            )
        gemini_factory.assert_not_called()
        groq_factory.assert_not_called()

    @patch("apps.chatbot.agent._create_groq_model")
    @patch("apps.chatbot.agent._create_gemini_model")
    def test_provider_fallback_preserves_confirmed_appointment_metadata(self, gemini_factory, groq_factory):
        context = ChatToolContext(actor=self.patient, patient_mode=True)
        proposal = invoke_tool(
            build_patient_tools(context),
            "create_appointment_booking_proposal",
            doctor_id=str(self.doctor.pk),
            appointment_date=self.appointment_date.isoformat(),
            start_time="09:00",
        )
        self.assertTrue(proposal["ok"])
        token = context.last_proposal["proposal_token"]

        gemini_factory.return_value = ScriptedToolChatModel(raise_on_generate=True)
        groq_model = ScriptedToolChatModel(
            responses=[
                tool_call("confirm_appointment_proposal", {"confirmed": True}),
                AIMessage(content="Your appointment is booked."),
            ]
        )
        groq_factory.return_value = groq_model

        with self.assertLogs("apps.chatbot.agent", level="WARNING"):
            result = run_chatbot(
                message="Yes, confirm it.",
                history=[],
                actor=self.patient,
                patient_mode=True,
                pending_proposal_token=token,
            )

        self.assertEqual(result.provider, "groq")
        self.assertIsNotNone(result.appointment)
        self.assertIsNone(result.proposal)
        self.assertEqual(Appointment.objects.count(), 1)


class GuestBookingChatbotTests(ChatbotTestBase):
    def setUp(self):
        super().setUp()
        mail.outbox.clear()
        self.inactive_doctor_user = User.objects.create_user(
            email="inactive.doc@example.test",
            password="Test-password-123!",
            full_name="Dr. Inactive",
            primary_role=PrimaryRole.DOCTOR,
            is_email_verified=True,
            is_active=False,
        )
        self.inactive_doctor = DoctorProfile.objects.create(
            user=self.inactive_doctor_user,
            department=self.department,
            specialization="Cardiology",
            qualification="MD",
            license_number="TEST-LICENSE-INACTIVE",
            is_available=False,
        )

    @staticmethod
    def _extract_otp_from_email(message_body: str) -> str:
        import re

        match = re.search(r"verification code is:\s*(\d{6})", message_body)
        assert match, f"No 6-digit OTP found in email body: {message_body}"
        return match.group(1)

    def _create_proposal(self, *, email="guest@example.test", phone="", start_time="09:00"):
        return self.client.post(
            "/api/v1/chatbot/guest/proposal/",
            {
                "doctor_id": str(self.doctor.pk),
                "appointment_date": self.appointment_date.isoformat(),
                "start_time": start_time,
                "guest_name": "Ananya Menon",
                "guest_email": email,
                "guest_phone": phone,
                "reason": "Routine consultation",
            },
            format="json",
        )

    def _create_trackable_guest_appointment(self, *, reference="APT-TRACK-TEST-01", email="guest-track@example.test"):
        return Appointment.objects.create(
            reference_number=reference,
            is_guest=True,
            guest_name="Private Guest",
            guest_email=email,
            doctor=self.doctor,
            department=self.department,
            appointment_date=self.appointment_date,
            start_time=time(10, 0),
            end_time=time(10, 15),
            booking_number=71,
            reason="Private medical reason must not be returned",
            notes="Private consultation notes must not be returned",
        )

    def _request_tracking_otp(self, *, reference="APT-TRACK-TEST-01", contact="guest-track@example.test"):
        return self.client.post(
            "/api/v1/chatbot/guest/tracking/otp/send/",
            {"reference_number": reference, "contact": contact},
            format="json",
        )

    def test_guest_tracking_requires_otp_and_returns_only_verified_appointment_summary(self):
        appointment = self._create_trackable_guest_appointment()
        send = self._request_tracking_otp()
        self.assertEqual(send.status_code, 200)
        self.assertNotIn(appointment.reference_number, json.dumps(send.data))
        self.assertNotIn(self.doctor_user.full_name, json.dumps(send.data))
        self.assertEqual(len(mail.outbox), 1)
        otp = self._extract_otp_from_email(mail.outbox[0].body)
        otp_record = GuestBookingOTP.objects.get(use=GuestOTPUse.APPOINTMENT_TRACKING)
        self.assertNotEqual(otp_record.otp_hash, otp)

        blocked = self.client.post(
            "/api/v1/chatbot/guest/tracking/details/",
            {"tracking_token": send.data["challenge_token"]},
            format="json",
        )
        self.assertEqual(blocked.status_code, 400)
        self.assertNotIn(appointment.reference_number, json.dumps(blocked.data))

        verified = self.client.post(
            "/api/v1/chatbot/guest/tracking/otp/verify/",
            {"challenge_token": send.data["challenge_token"], "otp": otp},
            format="json",
        )
        self.assertEqual(verified.status_code, 200)
        details = self.client.post(
            "/api/v1/chatbot/guest/tracking/details/",
            {"tracking_token": verified.data["tracking_token"]},
            format="json",
        )
        self.assertEqual(details.status_code, 200)
        self.assertEqual(details.data["reference_number"], appointment.reference_number)
        self.assertEqual(details.data["booking_number"], appointment.booking_number)
        self.assertEqual(details.data["doctor_name"], self.doctor_user.full_name)
        self.assertEqual(details.data["department_name"], self.department.name)
        for private_key in ("guest_email", "reason", "notes", "patient"):
            self.assertNotIn(private_key, details.data)

    def test_guest_tracking_rejects_wrong_and_expired_otp(self):
        self._create_trackable_guest_appointment()
        sent = self._request_tracking_otp()
        self.assertEqual(sent.status_code, 200)
        otp_record = GuestBookingOTP.objects.get(use=GuestOTPUse.APPOINTMENT_TRACKING)
        actual = self._extract_otp_from_email(mail.outbox[0].body)
        wrong = "000000" if actual != "000000" else "999999"
        response = self.client.post(
            "/api/v1/chatbot/guest/tracking/otp/verify/",
            {"challenge_token": sent.data["challenge_token"], "otp": wrong},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(GuestBookingOTP.objects.get(pk=otp_record.pk).attempt_count, 1)
        GuestBookingOTP.objects.filter(pk=otp_record.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        expired = self.client.post(
            "/api/v1/chatbot/guest/tracking/otp/verify/",
            {"challenge_token": sent.data["challenge_token"], "otp": actual},
            format="json",
        )
        self.assertEqual(expired.status_code, 400)

    def test_guest_tracking_consumes_code_after_maximum_attempts(self):
        self._create_trackable_guest_appointment()
        sent = self._request_tracking_otp()
        self.assertEqual(sent.status_code, 200)
        actual = self._extract_otp_from_email(mail.outbox[0].body)
        wrong = "000000" if actual != "000000" else "999999"
        for attempt in range(5):
            response = self.client.post(
                "/api/v1/chatbot/guest/tracking/otp/verify/",
                {"challenge_token": sent.data["challenge_token"], "otp": wrong},
                format="json",
            )
            self.assertEqual(response.status_code, 429 if attempt == 4 else 400)
        after_limit = self.client.post(
            "/api/v1/chatbot/guest/tracking/otp/verify/",
            {"challenge_token": sent.data["challenge_token"], "otp": actual},
            format="json",
        )
        self.assertEqual(after_limit.status_code, 400)

    def test_guest_tracking_hides_missing_or_mismatched_appointment_and_throttles_requests(self):
        self._create_trackable_guest_appointment()
        cache.clear()
        try:
            with patch(
                "apps.chatbot.views.ScopedRateThrottle.THROTTLE_RATES",
                {"guest_tracking_send": "1/minute", "guest_tracking_verify": "100/minute"},
            ):
                mismatch = self._request_tracking_otp(contact="someone-else@example.test")
                throttled = self._request_tracking_otp(reference="APT-TRACK-UNKNOWN-01", contact="guest-track@example.test")
            self.assertEqual(mismatch.status_code, 200)
            self.assertEqual(throttled.status_code, 429)

            cache.clear()
            with patch(
                "apps.chatbot.views.ScopedRateThrottle.THROTTLE_RATES",
                {"guest_tracking_send": "100/minute", "guest_tracking_verify": "100/minute"},
            ):
                unknown = self._request_tracking_otp(reference="APT-TRACK-UNKNOWN-01", contact="guest-track@example.test")
            self.assertEqual(unknown.status_code, 200)
            self.assertEqual(
                mismatch.data["message"],
                "If those details match a guest appointment, a verification code will be sent to the contact on file.",
            )
            self.assertEqual(unknown.data["message"], mismatch.data["message"])
            self.assertEqual(len(mail.outbox), 0)
        finally:
            cache.clear()

    def test_guest_doctor_search_and_available_date_lookup(self):
        tools = build_public_tools()
        found = invoke_tool(tools, "search_doctors", query="Cardiology")
        self.assertTrue(found["ok"])
        self.assertEqual([d["name"] for d in found["doctors"]], ["Dr. Asha Rao"])

        on_date = invoke_tool(
            tools,
            "find_available_doctors_on_date",
            appointment_date=self.appointment_date.isoformat(),
            query="Cardiology",
        )
        self.assertTrue(on_date["ok"])
        self.assertEqual(on_date["count"], 1)
        self.assertEqual(on_date["doctors"][0]["name"], "Dr. Asha Rao")
        self.assertIn("09:00", [s["start_time"] for s in on_date["doctors"][0]["available_slots"]])

    def test_invalid_doctor_selection_rejected(self):
        slots_resp = self.client.get(
            "/api/v1/chatbot/guest/slots/",
            {
                "doctor_id": "00000000-0000-0000-0000-000000000000",
                "appointment_date": self.appointment_date.isoformat(),
            },
        )
        self.assertEqual(slots_resp.status_code, 404)

        inactive_resp = self.client.post(
            "/api/v1/chatbot/guest/proposal/",
            {
                "doctor_id": str(self.inactive_doctor.pk),
                "appointment_date": self.appointment_date.isoformat(),
                "start_time": "09:00",
                "guest_name": "Guest One",
                "guest_email": "guest@example.test",
            },
            format="json",
        )
        self.assertEqual(inactive_resp.status_code, 404)

    def test_unavailable_time_slot_and_holiday_override_rejected(self):
        non_schedule_date = self.appointment_date + timedelta(days=1)
        resp = self.client.post(
            "/api/v1/chatbot/guest/proposal/",
            {
                "doctor_id": str(self.doctor.pk),
                "appointment_date": non_schedule_date.isoformat(),
                "start_time": "09:00",
                "guest_name": "Guest One",
                "guest_email": "guest@example.test",
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 409)

        DoctorSlotOverride.objects.create(
            doctor=self.doctor,
            date=self.appointment_date,
            is_available=False,
            reason="Hospital holiday",
        )
        slots_resp = self.client.get(
            "/api/v1/chatbot/guest/slots/",
            {
                "doctor_id": str(self.doctor.pk),
                "appointment_date": self.appointment_date.isoformat(),
            },
        )
        self.assertEqual(slots_resp.status_code, 200)
        self.assertEqual(slots_resp.data["slots"], [])
        self.assertEqual(self._create_proposal().status_code, 409)

    def test_invalid_otp_and_retry_limit_enforced_without_leaking_otp(self):
        proposal = self._create_proposal()
        self.assertEqual(proposal.status_code, 200)
        token = proposal.data["proposal_token"]

        with self.assertLogs("apps.chatbot", level="INFO") as logs:
            send_resp = self.client.post(
                "/api/v1/chatbot/guest/otp/send/",
                {"proposal_token": token},
                format="json",
            )
        self.assertEqual(send_resp.status_code, 200)
        self.assertTrue(send_resp.data["otp_sent"])
        self.assertEqual(len(mail.outbox), 1)
        real_otp = self._extract_otp_from_email(mail.outbox[0].body)
        self.assertNotIn(real_otp, json.dumps(send_resp.data))
        self.assertNotIn(real_otp, "\n".join(logs.output))

        wrong_otp = "000000" if real_otp != "000000" else "999999"
        for attempt in range(4):
            bad_resp = self.client.post(
                "/api/v1/chatbot/guest/confirm/",
                {"proposal_token": token, "otp": wrong_otp, "confirmed": True},
                format="json",
            )
            self.assertEqual(bad_resp.status_code, 400, f"attempt={attempt}")
            self.assertFalse(Appointment.objects.exists())

        # 5th failed attempt consumes the OTP and blocks further tries
        fifth_resp = self.client.post(
            "/api/v1/chatbot/guest/confirm/",
            {"proposal_token": token, "otp": wrong_otp, "confirmed": True},
            format="json",
        )
        self.assertEqual(fifth_resp.status_code, 429)

        # Even the previously valid OTP can no longer succeed
        after_limit = self.client.post(
            "/api/v1/chatbot/guest/confirm/",
            {"proposal_token": token, "otp": real_otp, "confirmed": True},
            format="json",
        )
        self.assertEqual(after_limit.status_code, 400)
        self.assertFalse(Appointment.objects.exists())

    def test_expired_otp_rejected(self):
        proposal = self._create_proposal()
        token = proposal.data["proposal_token"]
        send_resp = self.client.post(
            "/api/v1/chatbot/guest/otp/send/",
            {"proposal_token": token},
            format="json",
        )
        self.assertEqual(send_resp.status_code, 200)
        real_otp = self._extract_otp_from_email(mail.outbox[0].body)

        GuestBookingOTP.objects.update(expires_at=timezone.now() - timedelta(minutes=1))
        confirm_resp = self.client.post(
            "/api/v1/chatbot/guest/confirm/",
            {"proposal_token": token, "otp": real_otp, "confirmed": True},
            format="json",
        )
        self.assertEqual(confirm_resp.status_code, 400)
        self.assertFalse(Appointment.objects.exists())

    def test_otp_resend_cooldown_rate_limited(self):
        proposal = self._create_proposal()
        token = proposal.data["proposal_token"]
        first = self.client.post("/api/v1/chatbot/guest/otp/send/", {"proposal_token": token}, format="json")
        self.assertEqual(first.status_code, 200)
        second = self.client.post("/api/v1/chatbot/guest/otp/send/", {"proposal_token": token}, format="json")
        self.assertEqual(second.status_code, 429)

    @patch(
        "apps.chatbot.views.ScopedRateThrottle.THROTTLE_RATES",
        {
            "chatbot_guest_otp": "1/minute",
            "chatbot_guest_booking": "1000/minute",
            "chatbot_public": "1000/minute",
        },
    )
    def test_guest_otp_endpoint_scoped_throttle_allows_then_rejects_by_ip(self):
        cache.clear()
        try:
            first_proposal = self._create_proposal(email="first.guest@example.test")
            self.assertEqual(first_proposal.status_code, 200)
            first = self.client.post(
                "/api/v1/chatbot/guest/otp/send/",
                {"proposal_token": first_proposal.data["proposal_token"]},
                format="json",
            )
            self.assertEqual(first.status_code, 200)
            self.assertTrue(first.data["otp_sent"])

            second_proposal = self._create_proposal(
                email="second.guest@example.test", start_time="09:15"
            )
            self.assertEqual(second_proposal.status_code, 200)
            second = self.client.post(
                "/api/v1/chatbot/guest/otp/send/",
                {"proposal_token": second_proposal.data["proposal_token"]},
                format="json",
            )
            self.assertEqual(second.status_code, 429)
            self.assertIn("throttled", second.data["detail"].lower())
            self.assertEqual(len(mail.outbox), 1)
        finally:
            cache.clear()

    def test_successful_guest_booking_via_email_and_sms_otp(self):
        user_count_before = User.objects.count()

        slots_resp = self.client.get(
            "/api/v1/chatbot/guest/slots/",
            {"doctor_id": str(self.doctor.pk), "appointment_date": self.appointment_date.isoformat()},
        )
        self.assertEqual(slots_resp.status_code, 200)
        self.assertIn("09:00", [s["start_time"] for s in slots_resp.data["slots"]])

        proposal = self._create_proposal(email="ananya@example.test")
        self.assertEqual(proposal.status_code, 200)
        self.assertEqual(proposal.data["doctor_name"], "Dr. Asha Rao")
        self.assertEqual(proposal.data["department_name"], "Cardiology")
        self.assertEqual(proposal.data["patient_name"], "Ananya Menon")
        self.assertFalse(Appointment.objects.exists())

        token = proposal.data["proposal_token"]
        otp_resp = self.client.post("/api/v1/chatbot/guest/otp/send/", {"proposal_token": token}, format="json")
        self.assertEqual(otp_resp.status_code, 200)
        otp_code = self._extract_otp_from_email(mail.outbox[0].body)

        confirm_resp = self.client.post(
            "/api/v1/chatbot/guest/confirm/",
            {"proposal_token": token, "otp": otp_code, "confirmed": True},
            format="json",
        )
        self.assertEqual(confirm_resp.status_code, 201)
        self.assertTrue(confirm_resp.data["reference_number"].startswith("APT-"))
        self.assertEqual(confirm_resp.data["patient_name"], "Ananya Menon")
        self.assertEqual(Appointment.objects.count(), 1)

        appt = Appointment.objects.get()
        self.assertTrue(appt.is_guest)
        self.assertIsNone(appt.patient)
        self.assertEqual(appt.guest_name, "Ananya Menon")
        self.assertEqual(appt.guest_email, "ananya@example.test")
        self.assertTrue(bool(appt.guest_manage_token_hash))
        self.assertEqual(User.objects.count(), user_count_before)
        self.assertEqual(len(mail.outbox), 2)
        self.assertIn(appt.reference_number, mail.outbox[1].body)

        # Also test SMS-only guest booking using existing SMSService
        with patch("apps.chatbot.booking.SMSService.send_sms", return_value=True) as sms_mock:
            sms_proposal = self._create_proposal(email="", phone="9876500001", start_time="09:15")
            self.assertEqual(sms_proposal.status_code, 200)
            sms_token = sms_proposal.data["proposal_token"]
            sms_send = self.client.post(
                "/api/v1/chatbot/guest/otp/send/",
                {"proposal_token": sms_token, "channel": "SMS"},
                format="json",
            )
            self.assertEqual(sms_send.status_code, 200)
            self.assertEqual(sms_send.data["channel"], "SMS")
            sms_otp = self._extract_otp_from_email(sms_mock.call_args.args[1])
            sms_confirm = self.client.post(
                "/api/v1/chatbot/guest/confirm/",
                {"proposal_token": sms_token, "otp": sms_otp, "confirmed": True},
                format="json",
            )
            self.assertEqual(sms_confirm.status_code, 201)
            self.assertEqual(Appointment.objects.count(), 2)

    @patch("apps.chatbot.agent._create_groq_model")
    @patch("apps.chatbot.agent._create_gemini_model")
    def test_guest_booking_conversational_agent_workflow_with_fallback(self, gemini_factory, groq_factory):
        # Turn 1: Gemini creates guest proposal without booking
        gemini_factory.return_value = ScriptedToolChatModel(
            responses=[
                tool_call(
                    "create_guest_booking_proposal",
                    {
                        "doctor_id": str(self.doctor.pk),
                        "appointment_date": self.appointment_date.isoformat(),
                        "start_time": "09:30",
                        "guest_name": "Kiran Das",
                        "guest_email": "kiran@example.test",
                    },
                ),
                AIMessage(content="Please confirm these booking details to send your OTP."),
            ]
        )
        turn1 = run_chatbot(
            message="Book Dr. Asha Rao at 09:30 for Kiran Das, email kiran@example.test",
            history=[],
            patient_mode=False,
        )
        self.assertEqual(turn1.provider, "gemini")
        self.assertIsNotNone(turn1.proposal)
        self.assertIsNone(turn1.appointment)
        token = turn1.proposal["proposal_token"]

        # Turn 2: Visitor confirms summary -> agent sends OTP
        gemini_factory.return_value = ScriptedToolChatModel(
            responses=[
                tool_call("send_guest_booking_otp", {}),
                AIMessage(content="Verification code sent. Please enter the 6-digit OTP."),
            ]
        )
        turn2 = run_chatbot(
            message="Yes, confirmed. Send the OTP.",
            history=[{"role": "assistant", "content": turn1.reply}],
            patient_mode=False,
            pending_proposal_token=token,
        )
        self.assertTrue(turn2.otp_sent)
        self.assertEqual(len(mail.outbox), 1)
        otp_code = self._extract_otp_from_email(mail.outbox[0].body)

        # Turn 3: Gemini fails -> Groq fallback verifies OTP and books appointment
        gemini_factory.return_value = ScriptedToolChatModel(raise_on_generate=True)
        groq_factory.return_value = ScriptedToolChatModel(
            responses=[
                tool_call("confirm_guest_booking_proposal", {"confirmed": True, "otp": otp_code}),
                AIMessage(content="Your guest appointment is confirmed."),
            ]
        )
        with self.assertLogs("apps.chatbot.agent", level="WARNING"):
            turn3 = run_chatbot(
                message=f"My OTP is {otp_code}",
                history=[],
                patient_mode=False,
                pending_proposal_token=token,
            )
        self.assertEqual(turn3.provider, "groq")
        self.assertIsNotNone(turn3.appointment)
        self.assertEqual(Appointment.objects.count(), 1)
        self.assertEqual(Appointment.objects.get().guest_name, "Kiran Das")

    def test_duplicate_booking_and_otp_replay_prevented(self):
        proposal = self._create_proposal(email="dup@example.test", start_time="09:00")
        token = proposal.data["proposal_token"]
        self.client.post("/api/v1/chatbot/guest/otp/send/", {"proposal_token": token}, format="json")
        otp_code = self._extract_otp_from_email(mail.outbox[0].body)

        first = self.client.post(
            "/api/v1/chatbot/guest/confirm/",
            {"proposal_token": token, "otp": otp_code, "confirmed": True},
            format="json",
        )
        self.assertEqual(first.status_code, 201)
        self.assertEqual(first.data["booking_number"], 1)

        # Replaying the exact same OTP/proposal fails
        replay = self.client.post(
            "/api/v1/chatbot/guest/confirm/",
            {"proposal_token": token, "otp": otp_code, "confirmed": True},
            format="json",
        )
        self.assertEqual(replay.status_code, 400)
        self.assertEqual(Appointment.objects.count(), 1)

        # Another guest can book the same available time.
        second_proposal = self._create_proposal(email="other.guest@example.test", start_time="09:00")
        self.assertEqual(second_proposal.status_code, 200)

        # Logged-in patients can book that time through the same service too.
        self._auth_as(self.patient)
        patient_proposal = self.client.post(
            "/api/v1/chatbot/patient/proposal/",
            {
                "doctor_id": str(self.doctor.pk),
                "appointment_date": self.appointment_date.isoformat(),
                "start_time": "09:00",
            },
            format="json",
        )
        self.assertEqual(patient_proposal.status_code, 200)

    def test_guest_unauthorized_access_to_patient_records_and_cross_token_blocked(self):
        self.client.credentials()
        for url in (
            "/api/v1/chatbot/patient/message/",
            "/api/v1/chatbot/patient/proposal/",
            "/api/v1/chatbot/patient/confirm/",
            "/api/v1/appointments/",
            "/api/v1/patients/",
            "/api/v1/prescriptions/",
        ):
            method = self.client.post if "chatbot" in url else self.client.get
            resp = method(url, {"message": "test"}, format="json") if "chatbot" in url else method(url)
            self.assertEqual(resp.status_code, 401, url)

        # Guest proposal token cannot be accepted on patient confirm endpoint
        guest_prop = self._create_proposal(email="cross@example.test")
        self._auth_as(self.patient)
        cross_resp = self.client.post(
            "/api/v1/chatbot/patient/confirm/",
            {"proposal_token": guest_prop.data["proposal_token"], "confirmed": True},
            format="json",
        )
        self.assertEqual(cross_resp.status_code, 400)

    def test_guest_booking_during_doctor_leave_rejected_and_leave_cascade_notifies_guest(self):
        # Approved leave blocks slots and proposal creation
        DoctorLeave.objects.create(
            doctor=self.doctor,
            leave_type=LeaveType.NORMAL,
            start_date=self.appointment_date,
            end_date=self.appointment_date,
            reason="Conference",
            status=LeaveStatus.APPROVED,
        )
        slots_resp = self.client.get(
            "/api/v1/chatbot/guest/slots/",
            {"doctor_id": str(self.doctor.pk), "appointment_date": self.appointment_date.isoformat()},
        )
        self.assertEqual(slots_resp.status_code, 200)
        self.assertEqual(slots_resp.data["slots"], [])
        self.assertEqual(self._create_proposal().status_code, 409)

        # Also verify emergency leave after a guest booking flags appointment & emails guest safely
        DoctorLeave.objects.all().delete()
        proposal = self._create_proposal(email="leave.guest@example.test", start_time="10:00")
        self.assertEqual(proposal.status_code, 200)
        token = proposal.data["proposal_token"]
        self.client.post("/api/v1/chatbot/guest/otp/send/", {"proposal_token": token}, format="json")
        otp_code = self._extract_otp_from_email(mail.outbox[0].body)
        confirm = self.client.post(
            "/api/v1/chatbot/guest/confirm/",
            {"proposal_token": token, "otp": otp_code, "confirmed": True},
            format="json",
        )
        self.assertEqual(confirm.status_code, 201)
        mail.outbox.clear()

        _, affected = DoctorLeaveService.apply_leave(
            doctor=self.doctor,
            leave_type=LeaveType.EMERGENCY,
            start_date=self.appointment_date,
            end_date=self.appointment_date,
            reason="Medical emergency",
        )
        self.assertEqual(affected, 1)
        appt = Appointment.objects.get()
        self.assertEqual(appt.status, AppointmentStatus.AFFECTED_BY_LEAVE)
        self.assertTrue(any("affected by doctor leave" in m.body.lower() for m in mail.outbox))

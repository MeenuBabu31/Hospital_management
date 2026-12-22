from rest_framework import serializers


class ChatBookingAppointmentSerializer(serializers.Serializer):
    reference_number = serializers.CharField()
    booking_number = serializers.IntegerField()
    patient_name = serializers.CharField(required=False, allow_blank=True)
    doctor_name = serializers.CharField()
    department_name = serializers.CharField()
    appointment_date = serializers.DateField()
    start_time = serializers.CharField()
    end_time = serializers.CharField()
    status = serializers.CharField()


class ChatMessageResponseSerializer(serializers.Serializer):
    reply = serializers.CharField()
    provider = serializers.CharField()
    proposal = serializers.DictField(required=False, allow_null=True)
    appointment = ChatBookingAppointmentSerializer(required=False, allow_null=True)
    otp_sent = serializers.BooleanField(required=False)


class BookingProposalResponseSerializer(serializers.Serializer):
    confirmation_required = serializers.BooleanField()
    proposal_token = serializers.CharField()
    doctor_name = serializers.CharField()
    department_name = serializers.CharField()
    appointment_date = serializers.DateField()
    start_time = serializers.TimeField()
    end_time = serializers.TimeField()


class BookingCancelledResponseSerializer(serializers.Serializer):
    message = serializers.CharField()


class ChatMessageSerializer(serializers.Serializer):
    message = serializers.CharField(max_length=1200, trim_whitespace=True)
    history = serializers.ListField(
        child=serializers.DictField(), required=False, allow_empty=True, max_length=8
    )
    pending_proposal_token = serializers.CharField(
        required=False, allow_blank=True, max_length=4096, trim_whitespace=True
    )

    def validate_history(self, history):
        clean = []
        for item in history:
            role = item.get("role")
            content = item.get("content")
            if role not in ("user", "assistant") or not isinstance(content, str):
                raise serializers.ValidationError("History entries need a user or assistant role and text content.")
            content = content.strip()
            if content:
                clean.append({"role": role, "content": content[:1200]})
        return clean


class BookingProposalSerializer(serializers.Serializer):
    doctor_id = serializers.UUIDField()
    appointment_date = serializers.DateField()
    start_time = serializers.TimeField()
    reason = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class BookingConfirmationSerializer(serializers.Serializer):
    proposal_token = serializers.CharField(max_length=4096)
    confirmed = serializers.BooleanField()


class GuestSlotQuerySerializer(serializers.Serializer):
    doctor_id = serializers.UUIDField()
    appointment_date = serializers.DateField()


class GuestSlotItemSerializer(serializers.Serializer):
    start_time = serializers.CharField()
    end_time = serializers.CharField()


class GuestSlotsResponseSerializer(serializers.Serializer):
    doctor_id = serializers.UUIDField()
    doctor_name = serializers.CharField()
    department_name = serializers.CharField()
    appointment_date = serializers.DateField()
    slots = GuestSlotItemSerializer(many=True)


class GuestBookingProposalSerializer(serializers.Serializer):
    doctor_id = serializers.UUIDField()
    appointment_date = serializers.DateField()
    start_time = serializers.TimeField()
    guest_name = serializers.CharField(min_length=2, max_length=150, trim_whitespace=True)
    guest_email = serializers.EmailField(required=False, allow_blank=True, default="")
    guest_phone = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    reason = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")

    def validate(self, attrs):
        email = (attrs.get("guest_email") or "").strip().lower()
        phone = (attrs.get("guest_phone") or "").strip()
        if not email and not phone:
            raise serializers.ValidationError("Provide an email address or mobile number.")
        attrs["guest_email"] = email
        attrs["guest_phone"] = phone
        return attrs


class GuestBookingProposalResponseSerializer(serializers.Serializer):
    confirmation_required = serializers.BooleanField()
    otp_required = serializers.BooleanField()
    is_guest = serializers.BooleanField()
    proposal_token = serializers.CharField()
    doctor_id = serializers.UUIDField()
    doctor_name = serializers.CharField()
    department_name = serializers.CharField()
    appointment_date = serializers.DateField()
    start_time = serializers.CharField()
    end_time = serializers.CharField()
    patient_name = serializers.CharField()
    guest_name = serializers.CharField()
    guest_email = serializers.CharField(allow_blank=True)
    guest_phone = serializers.CharField(allow_blank=True)
    available_channels = serializers.ListField(child=serializers.CharField())
    reason = serializers.CharField(allow_blank=True)


class GuestOTPSendSerializer(serializers.Serializer):
    proposal_token = serializers.CharField(max_length=4096)
    channel = serializers.ChoiceField(choices=["", "EMAIL", "SMS"], required=False, default="")


class GuestOTPSendResponseSerializer(serializers.Serializer):
    otp_sent = serializers.BooleanField()
    channel = serializers.CharField()
    masked_destination = serializers.CharField()
    expires_in_minutes = serializers.IntegerField()


class GuestBookingConfirmSerializer(serializers.Serializer):
    proposal_token = serializers.CharField(max_length=4096)
    confirmed = serializers.BooleanField()
    otp = serializers.CharField(max_length=6, required=False, allow_blank=True, default="")


class GuestAppointmentTrackingRequestSerializer(serializers.Serializer):
    reference_number = serializers.CharField(max_length=32, trim_whitespace=True)
    contact = serializers.CharField(max_length=254, trim_whitespace=True)


class GuestAppointmentTrackingChallengeResponseSerializer(serializers.Serializer):
    message = serializers.CharField()
    challenge_token = serializers.CharField()


class GuestAppointmentTrackingVerifySerializer(serializers.Serializer):
    challenge_token = serializers.CharField(max_length=4096)
    otp = serializers.CharField(max_length=6, trim_whitespace=True)


class GuestAppointmentTrackingTokenResponseSerializer(serializers.Serializer):
    tracking_token = serializers.CharField()
    expires_in_seconds = serializers.IntegerField()


class GuestAppointmentTrackingDetailsRequestSerializer(serializers.Serializer):
    tracking_token = serializers.CharField(max_length=4096)


class GuestAppointmentTrackingDetailsSerializer(serializers.Serializer):
    reference_number = serializers.CharField()
    booking_number = serializers.IntegerField()
    doctor_name = serializers.CharField()
    department_name = serializers.CharField()
    appointment_date = serializers.DateField()
    start_time = serializers.CharField()
    end_time = serializers.CharField()
    status = serializers.CharField()
    confirmation_message = serializers.CharField()

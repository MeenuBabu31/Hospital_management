"""Build printable documents from persisted consultation records."""
from io import BytesIO
from xml.sax.saxutils import escape

from django.conf import settings
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def _paragraph(value, style):
    return Paragraph(escape(str(value or "—")).replace("\n", "<br/>"), style)


def _document(story):
    output = BytesIO()
    doc = SimpleDocTemplate(output, pagesize=A4, rightMargin=18 * mm, leftMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm)
    doc.build(story)
    return output.getvalue()


def build_prescription_pdf(prescription) -> bytes:
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="Hospital", parent=styles["Title"], alignment=TA_CENTER, textColor=colors.HexColor("#173b57")))
    styles.add(ParagraphStyle(name="Section", parent=styles["Heading2"], textColor=colors.HexColor("#173b57"), spaceBefore=8))
    styles.add(ParagraphStyle(name="SmallCell", parent=styles["BodyText"], fontSize=8, leading=10))
    appointment = prescription.appointment
    patient = prescription.patient
    visit_at = appointment.visited_at or prescription.consultation_at or prescription.created_at
    story = [
        _paragraph(getattr(settings, "HOSPITAL_NAME", "MediCare Hospital"), styles["Hospital"]),
        _paragraph("PRESCRIPTION", styles["Heading1"]),
        _paragraph(f"Reference: {prescription.appointment.reference_number} · Issued: {timezone.localtime(prescription.created_at).strftime('%d %b %Y, %I:%M %p')}", styles["BodyText"]),
    ]
    address = getattr(settings, "HOSPITAL_ADDRESS", "")
    phone = getattr(settings, "HOSPITAL_PHONE", "")
    if address or phone:
        story.append(_paragraph(" · ".join(item for item in (address, phone) if item), styles["BodyText"]))
    story.extend([Spacer(1, 6), _paragraph("Patient information", styles["Section"])])
    details = [
        ["Patient", patient.user.full_name, "Registration number", patient.user.registration_number or "—"],
        ["Age", _age(patient.date_of_birth), "Gender", patient.get_gender_display()],
        ["Phone", patient.user.phone or "—", "Visit date/time", timezone.localtime(visit_at).strftime("%d %b %Y, %I:%M %p")],
        ["Appointment reference", appointment.reference_number, "Doctor", appointment.doctor.user.full_name],
        ["Booking number", appointment.booking_number, "Department", appointment.department.name],
        ["Document reference", str(prescription.id), "Consultation date", timezone.localtime(visit_at).strftime("%d %b %Y")],
    ]
    story.append(Table(details, colWidths=[32 * mm, 53 * mm, 35 * mm, 53 * mm], style=TableStyle([
        ("GRID", (0, 0), (-1, -1), .3, colors.HexColor("#ccd5dc")),
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f0f4f7")),
        ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#f0f4f7")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ])))
    for title, value in (
        ("Reason for visit", prescription.reason_for_visit),
        ("Diagnosis", prescription.diagnosis_summary),
        ("Clinical observations", prescription.clinical_observations),
        ("Known allergies", patient.allergies or "Not recorded"),
        ("Vital signs", "Not recorded"),
    ):
        story.extend([_paragraph(title, styles["Section"]), _paragraph(value, styles["BodyText"])])

    story.append(_paragraph("Prescribed medicines", styles["Section"]))
    items = list(prescription.items.all())
    if items:
        data = [["Medicine", "Strength", "Dosage", "Frequency", "Duration", "Qty", "Route / food / instructions"]]
        for item in items:
            instructions = "; ".join(part for part in (item.route, item.food_instruction, item.instructions) if part)
            data.append([_paragraph(item.medicine_name, styles["SmallCell"]), "Not recorded", _paragraph(item.dosage or "Not recorded", styles["SmallCell"]), _paragraph(item.frequency or "Not recorded", styles["SmallCell"]), f"{item.duration_days} days" if item.duration_days else "Not recorded", str(item.quantity) if item.quantity else "Not recorded", _paragraph(instructions or "Not recorded", styles["SmallCell"])])
        table = Table(data, repeatRows=1, splitByRow=1, colWidths=[27 * mm, 17 * mm, 22 * mm, 22 * mm, 18 * mm, 12 * mm, 45 * mm])
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e7eef3")),
            ("GRID", (0, 0), (-1, -1), .3, colors.HexColor("#ccd5dc")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
        ]))
        story.append(table)
    else:
        story.append(_paragraph("No medicines prescribed.", styles["BodyText"]))

    story.append(_paragraph("Laboratory investigations", styles["Section"]))
    lab_tests = list(prescription.lab_tests.all())
    if lab_tests:
        data = [["Test", "Reason", "Instructions", "Recommended date", "Status"]]
        data.extend([
            [test.name, _paragraph(test.reason, styles["SmallCell"]), _paragraph(test.instructions, styles["SmallCell"]), str(test.recommended_date or "—"), test.get_status_display()]
            for test in lab_tests
        ])
        table = Table(data, repeatRows=1, colWidths=[34 * mm, 38 * mm, 55 * mm, 30 * mm, 16 * mm])
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e7eef3")),
            ("GRID", (0, 0), (-1, -1), .3, colors.HexColor("#ccd5dc")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
        ]))
        story.append(table)
    else:
        story.append(_paragraph("No laboratory tests prescribed.", styles["BodyText"]))

    story.extend([
        _paragraph("Doctor's advice", styles["Section"]),
        _paragraph(prescription.doctor_advice, styles["BodyText"]),
        _paragraph("Follow-up", styles["Section"]),
        _paragraph(f"Date: {prescription.follow_up_date or 'Not scheduled'} · {prescription.follow_up_instructions or 'Not recorded'}", styles["BodyText"]),
        Spacer(1, 28 * mm),
        _paragraph("Doctor signature: ____________________________________", styles["BodyText"]),
        _paragraph(f"Prescription created {timezone.localtime(prescription.created_at).strftime('%d %b %Y, %I:%M %p')}", styles["SmallCell"]),
    ])
    return _document(story)


def build_visit_summary_pdf(appointment, *, prescription=None) -> bytes:
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="Hospital", parent=styles["Title"], alignment=TA_CENTER, textColor=colors.HexColor("#173b57")))
    visit_at = appointment.visited_at or appointment.consultation_started_at
    patient_name = appointment.display_patient_name
    story = [
        _paragraph(getattr(settings, "HOSPITAL_NAME", "MediCare Hospital"), styles["Hospital"]),
        _paragraph("VISIT SUMMARY", styles["Heading1"]),
        _paragraph(f"Patient: {patient_name} · Registration number: {appointment.patient.user.registration_number if appointment.patient_id else 'Guest'}", styles["BodyText"]),
        _paragraph(f"Visit date/time: {timezone.localtime(visit_at).strftime('%d %b %Y, %I:%M %p') if visit_at else 'Not recorded'}", styles["BodyText"]),
        _paragraph(f"Doctor: {appointment.doctor.user.full_name} · Department: {appointment.department.name}", styles["BodyText"]),
        _paragraph(f"Booking number: {appointment.booking_number} · Appointment reference: {appointment.reference_number} · Status: {appointment.get_status_display()}", styles["BodyText"]),
    ]
    completed_visits = 0
    if appointment.patient_id:
        from apps.appointments.models import AppointmentStatus
        completed_visits = appointment.patient.appointments.filter(status=AppointmentStatus.COMPLETED, appointment_date__lte=appointment.appointment_date).count()
    story.append(_paragraph(f"Completed visit number: {completed_visits or 1}", styles["BodyText"]))
    if prescription:
        for heading, value in (
            ("Consultation summary", prescription.diagnosis_summary),
            ("Doctor's advice", prescription.doctor_advice),
            ("Follow-up", f"{prescription.follow_up_date or 'Not scheduled'} · {prescription.follow_up_instructions}"),
        ):
            story.extend([Spacer(1, 8), _paragraph(heading, styles["Heading2"]), _paragraph(value, styles["BodyText"])])
    return _document(story)


def _age(birth_date):
    if not birth_date:
        return "Not recorded"
    today = timezone.localdate()
    return today.year - birth_date.year - ((today.month, today.day) < (birth_date.month, birth_date.day))

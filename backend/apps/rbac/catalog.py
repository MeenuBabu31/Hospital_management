"""Developer-defined immutable permission catalogue for MediCare Hybrid RBAC.

Developers maintain this catalogue in code. Administrators may only assign or revoke
existing permissions from this catalogue—never create, rename, or delete permission codes.
"""
from dataclasses import dataclass

from apps.users.models import PrimaryRole, StaffSubtype

ALL_CLINICAL_AND_SUPPORT_SUBTYPES = (
    StaffSubtype.NURSE,
    StaffSubtype.LAB_TECH,
    StaffSubtype.PHARMACIST,
    StaffSubtype.RECEPTIONIST,
    StaffSubtype.CLEANING,
    StaffSubtype.MAINTENANCE,
    StaffSubtype.SECURITY,
    StaffSubtype.OTHER,
)


@dataclass(frozen=True)
class PermissionDefinition:
    """Developer-owned permission metadata and role/subtype eligibility."""

    code: str
    name: str
    description: str
    module: str
    allowed_roles: tuple[str, ...]
    allowed_subtypes: tuple[str, ...] = ()

    def is_target_allowed(self, primary_role: str, staff_subtype: str) -> bool:
        """Check whether this permission can be assigned to the target role/subtype."""
        if primary_role not in self.allowed_roles:
            return False
        if primary_role != PrimaryRole.STAFF:
            return staff_subtype == StaffSubtype.NONE
        if not self.allowed_subtypes:
            return staff_subtype == StaffSubtype.NONE or staff_subtype in ALL_CLINICAL_AND_SUPPORT_SUBTYPES
        return staff_subtype in self.allowed_subtypes


PERMISSION_CATALOG: tuple[PermissionDefinition, ...] = (
    # User Management
    PermissionDefinition(
        code="user.view",
        name="View User Accounts",
        description="View registered hospital user accounts for administration.",
        module="users",
        allowed_roles=(PrimaryRole.ADMIN,),
    ),
    PermissionDefinition(
        code="user.manage",
        name="Manage User Accounts",
        description="Create, update, activate, deactivate, and safely delete user accounts.",
        module="users",
        allowed_roles=(PrimaryRole.ADMIN,),
    ),
    # RBAC & Audit
    PermissionDefinition(
        code="rbac.view_catalog",
        name="View Permission Catalogue",
        description="View developer-defined system permissions.",
        module="rbac",
        allowed_roles=(PrimaryRole.ADMIN,),
    ),
    PermissionDefinition(
        code="rbac.view_assignments",
        name="View Role Permission Assignments",
        description="View permissions assigned to primary roles and staff subtypes.",
        module="rbac",
        allowed_roles=(PrimaryRole.ADMIN,),
    ),
    PermissionDefinition(
        code="rbac.assign_permission",
        name="Assign Permission",
        description="Assign predefined permissions to eligible roles or staff subtypes.",
        module="rbac",
        allowed_roles=(PrimaryRole.ADMIN,),
    ),
    PermissionDefinition(
        code="rbac.revoke_permission",
        name="Revoke Permission",
        description="Revoke assigned permissions from roles or staff subtypes.",
        module="rbac",
        allowed_roles=(PrimaryRole.ADMIN,),
    ),
    PermissionDefinition(
        code="rbac.view_audit_logs",
        name="View RBAC Audit Logs",
        description="Inspect permission-change and denied-escalation audit records.",
        module="rbac",
        allowed_roles=(PrimaryRole.ADMIN,),
    ),
    PermissionDefinition(
        code="audit.view_activity",
        name="View System Activity Logs",
        description="Review important hospital system activity records.",
        module="audit",
        allowed_roles=(PrimaryRole.ADMIN,),
    ),
    # Departments
    PermissionDefinition(
        code="department.view",
        name="View Departments",
        description="View hospital departments and metadata.",
        module="departments",
        allowed_roles=(PrimaryRole.ADMIN, PrimaryRole.DOCTOR, PrimaryRole.PATIENT, PrimaryRole.STAFF),
    ),
    PermissionDefinition(
        code="department.manage",
        name="Manage Departments",
        description="Create, update, and deactivate hospital departments.",
        module="departments",
        allowed_roles=(PrimaryRole.ADMIN,),
    ),
    # Doctors & Schedules / Leave
    PermissionDefinition(
        code="doctor.view",
        name="View Doctors",
        description="Browse doctor profiles and department assignments.",
        module="doctors",
        allowed_roles=(PrimaryRole.ADMIN, PrimaryRole.DOCTOR, PrimaryRole.PATIENT, PrimaryRole.STAFF),
    ),
    PermissionDefinition(
        code="doctor.manage",
        name="Manage Doctor Accounts",
        description="Create, update, assign departments, and deactivate doctor accounts.",
        module="doctors",
        allowed_roles=(PrimaryRole.ADMIN,),
    ),
    PermissionDefinition(
        code="doctor.availability.view",
        name="View Doctor Availability",
        description="View doctor consulting days, slots, and leave status.",
        module="doctors",
        allowed_roles=(PrimaryRole.ADMIN, PrimaryRole.DOCTOR, PrimaryRole.PATIENT, PrimaryRole.STAFF),
    ),
    PermissionDefinition(
        code="doctor.availability.manage_all",
        name="Manage All Doctor Availability",
        description="Administer consulting schedules and availability across all doctors.",
        module="doctors",
        allowed_roles=(PrimaryRole.ADMIN,),
    ),
    PermissionDefinition(
        code="doctor.schedule.manage_own",
        name="Manage Own Consulting Schedule",
        description="Set own consulting days, duration, slots, and unavailable holidays.",
        module="doctors",
        allowed_roles=(PrimaryRole.DOCTOR,),
    ),
    PermissionDefinition(
        code="doctor.rounds.manage_own",
        name="Manage Own Doctor Rounds",
        description="View and manage own recurring rounds times independently of appointment availability.",
        module="doctors",
        allowed_roles=(PrimaryRole.DOCTOR,),
    ),
    PermissionDefinition(
        code="doctor.rounds.manage_all",
        name="Manage Doctor Rounds",
        description="View and manage recurring rounds schedules for all doctors.",
        module="doctors",
        allowed_roles=(PrimaryRole.ADMIN,),
    ),
    PermissionDefinition(
        code="doctor.leave.apply",
        name="Apply for Doctor Leave",
        description="Submit normal or emergency leave requests.",
        module="doctors",
        allowed_roles=(PrimaryRole.DOCTOR,),
    ),
    PermissionDefinition(
        code="doctor.leave.review",
        name="Review Doctor Leave",
        description="View and review normal and emergency doctor leave requests.",
        module="doctors",
        allowed_roles=(PrimaryRole.ADMIN,),
    ),
    # Patients
    PermissionDefinition(
        code="patient.view_own",
        name="View Own Patient Profile",
        description="View own registration number and patient profile details.",
        module="patients",
        allowed_roles=(PrimaryRole.PATIENT,),
    ),
    PermissionDefinition(
        code="patient.update_own",
        name="Update Own Patient Profile",
        description="Update allowed personal details on own patient profile.",
        module="patients",
        allowed_roles=(PrimaryRole.PATIENT,),
    ),
    PermissionDefinition(
        code="patient.view_assigned",
        name="View Assigned Patient Details",
        description="View patient details limited to appointments assigned to the doctor or nurse.",
        module="patients",
        allowed_roles=(PrimaryRole.DOCTOR, PrimaryRole.STAFF),
        allowed_subtypes=(StaffSubtype.NURSE, StaffSubtype.RECEPTIONIST, StaffSubtype.LAB_TECH),
    ),
    PermissionDefinition(
        code="patient.view_all",
        name="View All Patient Records",
        description="View hospital-wide patient records.",
        module="patients",
        allowed_roles=(PrimaryRole.ADMIN, PrimaryRole.STAFF),
        allowed_subtypes=(StaffSubtype.RECEPTIONIST,),
    ),
    PermissionDefinition(
        code="patient.manage",
        name="Manage Patient Records",
        description="Create or update patient administrative records.",
        module="patients",
        allowed_roles=(PrimaryRole.ADMIN, PrimaryRole.STAFF),
        allowed_subtypes=(StaffSubtype.RECEPTIONIST,),
    ),
    # Appointments
    PermissionDefinition(
        code="appointment.book_own",
        name="Book Own Appointment",
        description="Book an appointment for own patient account.",
        module="appointments",
        allowed_roles=(PrimaryRole.PATIENT,),
    ),
    PermissionDefinition(
        code="appointment.view_own",
        name="View Own Appointments",
        description="View upcoming and historical appointments for own patient account.",
        module="appointments",
        allowed_roles=(PrimaryRole.PATIENT,),
    ),
    PermissionDefinition(
        code="appointment.cancel_own",
        name="Cancel Own Appointment",
        description="Request cancellation for own appointment.",
        module="appointments",
        allowed_roles=(PrimaryRole.PATIENT,),
    ),
    PermissionDefinition(
        code="appointment.reschedule_own",
        name="Reschedule Own Appointment",
        description="Reschedule own appointment or rebook after doctor emergency leave.",
        module="appointments",
        allowed_roles=(PrimaryRole.PATIENT,),
    ),
    PermissionDefinition(
        code="appointment.view_assigned",
        name="View Assigned Appointments",
        description="View appointments assigned to the doctor or clinical support staff.",
        module="appointments",
        allowed_roles=(PrimaryRole.DOCTOR, PrimaryRole.STAFF),
        allowed_subtypes=(StaffSubtype.NURSE, StaffSubtype.RECEPTIONIST),
    ),
    PermissionDefinition(
        code="appointment.update_status_assigned",
        name="Update Assigned Appointment Status",
        description="Update status on appointments assigned to the doctor.",
        module="appointments",
        allowed_roles=(PrimaryRole.DOCTOR, PrimaryRole.STAFF),
        allowed_subtypes=(StaffSubtype.RECEPTIONIST,),
    ),
    PermissionDefinition(
        code="appointment.view_all",
        name="View All Appointments",
        description="View and filter all hospital appointments including leave-affected ones.",
        module="appointments",
        allowed_roles=(PrimaryRole.ADMIN, PrimaryRole.STAFF),
        allowed_subtypes=(StaffSubtype.RECEPTIONIST,),
    ),
    PermissionDefinition(
        code="appointment.manage_all",
        name="Manage All Appointments",
        description="Administratively manage hospital appointments.",
        module="appointments",
        allowed_roles=(PrimaryRole.ADMIN, PrimaryRole.STAFF),
        allowed_subtypes=(StaffSubtype.RECEPTIONIST,),
    ),
    # Prescriptions
    PermissionDefinition(
        code="prescription.view_own",
        name="View Own Prescriptions",
        description="View prescriptions issued for own appointments.",
        module="prescriptions",
        allowed_roles=(PrimaryRole.PATIENT,),
    ),
    PermissionDefinition(
        code="prescription.create_assigned",
        name="Create Prescription for Assigned Appointment",
        description="Create prescriptions for patients on assigned appointments.",
        module="prescriptions",
        allowed_roles=(PrimaryRole.DOCTOR,),
    ),
    PermissionDefinition(
        code="prescription.update_assigned",
        name="Update Assigned Prescription",
        description="Update prescriptions created for assigned appointments.",
        module="prescriptions",
        allowed_roles=(PrimaryRole.DOCTOR,),
    ),
    PermissionDefinition(
        code="prescription.view_all",
        name="View All Prescriptions",
        description="View hospital prescriptions for pharmacy fulfillment or administration.",
        module="prescriptions",
        allowed_roles=(PrimaryRole.ADMIN, PrimaryRole.STAFF),
        allowed_subtypes=(StaffSubtype.PHARMACIST,),
    ),
    # Staff & Tasks
    PermissionDefinition(
        code="staff.view_all",
        name="View All Staff Accounts",
        description="View hospital staff accounts and their subtypes.",
        module="staff",
        allowed_roles=(PrimaryRole.ADMIN,),
    ),
    PermissionDefinition(
        code="staff.manage",
        name="Manage Staff Accounts",
        description="Create, update, and deactivate hospital staff accounts.",
        module="staff",
        allowed_roles=(PrimaryRole.ADMIN,),
    ),
    PermissionDefinition(
        code="staff.task.view_own",
        name="View Own Assigned Tasks",
        description="View work tasks assigned to the staff member.",
        module="staff",
        allowed_roles=(PrimaryRole.STAFF,),
    ),
    PermissionDefinition(
        code="staff.task.update_own",
        name="Update Own Assigned Tasks",
        description="Update status on own assigned hospital tasks.",
        module="staff",
        allowed_roles=(PrimaryRole.STAFF,),
    ),
    PermissionDefinition(
        code="staff.task.assign",
        name="Assign Staff Tasks",
        description="Create and assign tasks to hospital staff.",
        module="staff",
        allowed_roles=(PrimaryRole.ADMIN,),
    ),
    # Pharmacy
    PermissionDefinition(
        code="pharmacy.dashboard.view",
        name="View Pharmacy Dashboard",
        description="Access the pharmacy operations dashboard.",
        module="pharmacy",
        allowed_roles=(PrimaryRole.ADMIN, PrimaryRole.STAFF),
        allowed_subtypes=(StaffSubtype.PHARMACIST,),
    ),
    PermissionDefinition(
        code="pharmacy.medicine.manage",
        name="Manage Medicines & Categories",
        description="Create and update medicine catalogue entries and categories.",
        module="pharmacy",
        allowed_roles=(PrimaryRole.ADMIN, PrimaryRole.STAFF),
        allowed_subtypes=(StaffSubtype.PHARMACIST,),
    ),
    PermissionDefinition(
        code="pharmacy.stock.manage",
        name="Manage Medicine Stock & Purchases",
        description="Record medicine purchases, stock quantities, and expiry dates.",
        module="pharmacy",
        allowed_roles=(PrimaryRole.ADMIN, PrimaryRole.STAFF),
        allowed_subtypes=(StaffSubtype.PHARMACIST,),
    ),
    PermissionDefinition(
        code="pharmacy.dispense",
        name="Dispense Prescriptions",
        description="Record medicines dispensed to patients against prescriptions.",
        module="pharmacy",
        allowed_roles=(PrimaryRole.ADMIN, PrimaryRole.STAFF),
        allowed_subtypes=(StaffSubtype.PHARMACIST,),
    ),
    PermissionDefinition(
        code="pharmacy.alerts.view",
        name="View Low-Stock & Expiry Alerts",
        description="Monitor low-stock and near-expiry medicine alerts.",
        module="pharmacy",
        allowed_roles=(PrimaryRole.ADMIN, PrimaryRole.STAFF),
        allowed_subtypes=(StaffSubtype.PHARMACIST,),
    ),
    # Notifications & Reports
    PermissionDefinition(
        code="notification.view_own",
        name="View Own Notifications",
        description="View in-app appointment and emergency leave notifications.",
        module="notifications",
        allowed_roles=(PrimaryRole.ADMIN, PrimaryRole.DOCTOR, PrimaryRole.PATIENT, PrimaryRole.STAFF),
    ),
    PermissionDefinition(
        code="report.view_daily",
        name="View Daily Hospital Reports",
        description="View daily doctor-wise and department-wise hospital summary reports.",
        module="reports",
        allowed_roles=(PrimaryRole.ADMIN,),
    ),
    PermissionDefinition(
        code="report.export",
        name="Export Reports (PDF & Excel)",
        description="Download hospital reports in PDF and Excel formats.",
        module="reports",
        allowed_roles=(PrimaryRole.ADMIN,),
    ),
    # AI Chatbot
    PermissionDefinition(
        code="chatbot.patient_assistant.use",
        name="Use Patient Appointment Assistant",
        description="Use the authenticated AI appointment booking assistant.",
        module="chatbot",
        allowed_roles=(PrimaryRole.PATIENT,),
    ),
    PermissionDefinition(
        code="chatbot.knowledge.manage",
        name="Manage Chatbot Knowledge Documents",
        description="Upload and index approved hospital documents and FAQs for RAG.",
        module="chatbot",
        allowed_roles=(PrimaryRole.ADMIN,),
    ),
)

CATALOG_BY_CODE: dict[str, PermissionDefinition] = {item.code: item for item in PERMISSION_CATALOG}

# Baseline role/subtype defaults seeded by `manage.py sync_rbac --seed-defaults`
DEFAULT_ROLE_PERMISSIONS: dict[tuple[str, str], tuple[str, ...]] = {
    (PrimaryRole.ADMIN, StaffSubtype.NONE): tuple(
        item.code for item in PERMISSION_CATALOG if PrimaryRole.ADMIN in item.allowed_roles
    ),
    (PrimaryRole.DOCTOR, StaffSubtype.NONE): (
        "department.view",
        "doctor.view",
        "doctor.availability.view",
        "doctor.schedule.manage_own",
        "doctor.rounds.manage_own",
        "doctor.leave.apply",
        "patient.view_assigned",
        "appointment.view_assigned",
        "appointment.update_status_assigned",
        "prescription.create_assigned",
        "prescription.update_assigned",
        "notification.view_own",
    ),
    (PrimaryRole.PATIENT, StaffSubtype.NONE): (
        "department.view",
        "doctor.view",
        "doctor.availability.view",
        "patient.view_own",
        "patient.update_own",
        "appointment.book_own",
        "appointment.view_own",
        "appointment.cancel_own",
        "appointment.reschedule_own",
        "prescription.view_own",
        "notification.view_own",
        "chatbot.patient_assistant.use",
    ),
    (PrimaryRole.STAFF, StaffSubtype.NONE): (
        "department.view",
        "doctor.view",
        "staff.task.view_own",
        "staff.task.update_own",
        "notification.view_own",
    ),
    (PrimaryRole.STAFF, StaffSubtype.PHARMACIST): (
        "prescription.view_all",
        "pharmacy.dashboard.view",
        "pharmacy.medicine.manage",
        "pharmacy.stock.manage",
        "pharmacy.dispense",
        "pharmacy.alerts.view",
    ),
    (PrimaryRole.STAFF, StaffSubtype.RECEPTIONIST): (
        "doctor.availability.view",
        "patient.view_assigned",
        "patient.view_all",
        "patient.manage",
        "appointment.view_assigned",
        "appointment.update_status_assigned",
        "appointment.view_all",
        "appointment.manage_all",
    ),
    (PrimaryRole.STAFF, StaffSubtype.NURSE): (
        "doctor.availability.view",
        "patient.view_assigned",
        "appointment.view_assigned",
    ),
    (PrimaryRole.STAFF, StaffSubtype.LAB_TECH): (
        "patient.view_assigned",
    ),
}

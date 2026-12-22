"""Signals to automatically create PatientProfile for PATIENT accounts."""
from django.db.models.signals import post_save
from django.dispatch import receiver

from apps.patients.models import PatientProfile
from apps.patients.op_services import OPService
from apps.users.models import PrimaryRole, User


@receiver(post_save, sender=User)
def ensure_patient_profile(sender, instance: User, created: bool, **kwargs):
    if instance.primary_role == PrimaryRole.PATIENT:
        profile, profile_created = PatientProfile.objects.get_or_create(user=instance)
        if profile_created:
            OPService.ensure_initial_payment(profile)

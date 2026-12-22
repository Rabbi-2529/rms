from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from .hosts import forget_domains
from .models import Website


@receiver(post_save, sender=Website)
@receiver(post_delete, sender=Website)
def _domains_changed(sender, **kwargs):
    forget_domains()

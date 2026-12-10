from celery import shared_task
from django.utils import timezone


@shared_task
def process_due_dealings():
    """Hourly: run dealings that are due, enforce loss limits, expire old votes."""
    from pools.models import Pool
    from pools.services import check_loss_limit, expire_votes, process_dealing

    dealt = 0
    for pool in Pool.objects.exclude(status=Pool.Status.WOUND_UP):
        if pool.next_dealing_at and pool.next_dealing_at <= timezone.now():
            process_dealing(pool)
            dealt += 1
        else:
            check_loss_limit(pool)
    return {"dealt": dealt, "expired_votes": expire_votes()}

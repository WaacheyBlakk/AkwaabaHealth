from django.db import models
from accounts.models import StaffUser


class StaffSchedule(models.Model):
    staff = models.ForeignKey(StaffUser, on_delete=models.CASCADE, related_name="schedules")
    shift_date = models.DateField()
    shift_start = models.TimeField()
    shift_end = models.TimeField()
    is_on_duty = models.BooleanField(default=True)
    notes = models.TextField(blank=True)

    class Meta:
        db_table = "staff_schedules"
        unique_together = [["staff", "shift_date"]]
        ordering = ["shift_date", "shift_start"]

    def __str__(self):
        return f"{self.staff.full_name} — {self.shift_date}"


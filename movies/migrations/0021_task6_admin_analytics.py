from decimal import Decimal
from django.conf import settings
from django.db import migrations, models


def add_user_date_joined_index(apps, schema_editor):
    app_label, model_name = settings.AUTH_USER_MODEL.split(".")
    User = apps.get_model(app_label, model_name)
    if not any(field.name == "date_joined" for field in User._meta.fields):
        return
    index_name = "cine_user_joined_idx"
    with schema_editor.connection.cursor() as cursor:
        constraints = schema_editor.connection.introspection.get_constraints(cursor, User._meta.db_table)
    if index_name not in constraints:
        schema_editor.add_index(User, models.Index(fields=["date_joined"], name=index_name))


def remove_user_date_joined_index(apps, schema_editor):
    app_label, model_name = settings.AUTH_USER_MODEL.split(".")
    User = apps.get_model(app_label, model_name)
    if not any(field.name == "date_joined" for field in User._meta.fields):
        return
    schema_editor.remove_index(User, models.Index(fields=["date_joined"], name="cine_user_joined_idx"))


class Migration(migrations.Migration):
    dependencies = [
        ("movies", "0020_merge_20261127_1334"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="booking",
            options={
                "ordering": ["-created_at"],
                "permissions": [("view_business_analytics", "Can view CINEBOOK business analytics")],
            },
        ),
        migrations.AddField(
            model_name="paymenttransaction",
            name="refund_status",
            field=models.CharField(
                choices=[("none", "No refund"), ("pending", "Refund pending"), ("processed", "Refund processed"), ("failed", "Refund failed")],
                db_index=True,
                default="none",
                max_length=12,
            ),
        ),
        migrations.AddField(
            model_name="paymenttransaction",
            name="refund_amount",
            field=models.DecimalField(decimal_places=2, default=Decimal("0.00"), max_digits=10),
        ),
        migrations.AddField(
            model_name="paymenttransaction",
            name="refund_reference",
            field=models.CharField(blank=True, max_length=100),
        ),
        migrations.AddField(
            model_name="paymenttransaction",
            name="refunded_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddIndex(
            model_name="booking",
            index=models.Index(fields=["created_at", "status"], name="book_created_status_idx"),
        ),
        migrations.AddIndex(
            model_name="paymenttransaction",
            index=models.Index(fields=["status", "captured_at"], name="pay_capture_status_idx"),
        ),
        migrations.AddIndex(
            model_name="paymenttransaction",
            index=models.Index(fields=["refund_status", "captured_at"], name="pay_refund_capture_idx"),
        ),
        migrations.AddIndex(
            model_name="paymenttransaction",
            index=models.Index(fields=["refund_status", "refunded_at"], name="pay_refund_date_idx"),
        ),
        migrations.AddIndex(
            model_name="showtime",
            index=models.Index(fields=["show_date", "theater"], name="show_date_theater_idx"),
        ),
        migrations.RunPython(add_user_date_joined_index, remove_user_date_joined_index),
    ]

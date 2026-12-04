from django.db import migrations


def ensure_failure_release_at_column(apps, schema_editor):
    """Repair databases where migration 0014 was recorded before its final edit.

    Migration 0014 in some distributed copies was marked applied while the
    payment table did not yet contain this field. This migration checks the
    physical table and adds the nullable column only when it is missing.
    Databases that already have the column are left unchanged.
    """
    PaymentTransaction = apps.get_model("movies", "PaymentTransaction")
    table_name = PaymentTransaction._meta.db_table
    field = PaymentTransaction._meta.get_field("failure_release_at")

    with schema_editor.connection.cursor() as cursor:
        existing_columns = {
            column.name
            for column in schema_editor.connection.introspection.get_table_description(
                cursor, table_name
            )
        }

    if field.column not in existing_columns:
        schema_editor.add_field(PaymentTransaction, field)


class Migration(migrations.Migration):
    dependencies = [
        ("movies", "0014_task4_razorpay_payment_workflow"),
    ]

    operations = [
        migrations.RunPython(
            ensure_failure_release_at_column,
            migrations.RunPython.noop,
        ),
    ]

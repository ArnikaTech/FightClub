from django.db import migrations, models
import django.db.models.deletion
from django.db.models import OuterRef, Subquery


def assign_existing_payments_to_student_club(apps, schema_editor):
    Payment = apps.get_model('finance', 'Payment')
    Student = apps.get_model('students', 'Student')
    database = schema_editor.connection.alias
    student_club = Student.objects.using(database).filter(
        pk=OuterRef('student_id')
    ).values('club_id')[:1]
    Payment.objects.using(database).filter(club_id__isnull=True).update(
        club_id=Subquery(student_club)
    )


class Migration(migrations.Migration):
    dependencies = [
        ('finance', '0003_alter_feedue_month'),
        ('clubs', '0001_initial'),
        ('students', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='payment',
            name='club',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name='payments',
                to='clubs.club',
                verbose_name='شعبه',
            ),
        ),
        migrations.RunPython(
            assign_existing_payments_to_student_club,
            migrations.RunPython.noop,
        ),
    ]

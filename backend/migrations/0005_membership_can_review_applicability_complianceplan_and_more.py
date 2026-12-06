import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('backend', '0004_accountsession'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='membership',
            name='can_review_applicability',
            field=models.BooleanField(default=False),
        ),
        migrations.CreateModel(
            name='CompliancePlan',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('created_by', models.TextField()),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('organisation', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='backend.organisation')),
            ],
        ),
        migrations.CreateModel(
            name='PlannedControl',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('control', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='backend.control')),
                ('plan', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='items', to='backend.complianceplan')),
            ],
        ),
        migrations.CreateModel(
            name='PlannedControlRevision',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('revision', models.PositiveIntegerField()),
                ('control_snapshot', models.JSONField()),
                ('source_snapshots', models.JSONField(default=list)),
                ('cadence', models.CharField(max_length=30)),
                ('cadence_basis', models.TextField()),
                ('due_date', models.DateField(null=True)),
                ('evidence_requests', models.JSONField(default=list)),
                ('created_by', models.TextField()),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('item', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='revisions', to='backend.plannedcontrol')),
                ('owner', models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.CreateModel(
            name='PlanRevision',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('revision', models.PositiveIntegerField()),
                ('name', models.CharField(max_length=200)),
                ('activity', models.TextField()),
                ('application', models.CharField(max_length=300)),
                ('environment', models.CharField(max_length=300)),
                ('start', models.DateField()),
                ('end', models.DateField()),
                ('company_snapshot', models.JSONField()),
                ('licence_snapshots', models.JSONField(default=list)),
                ('created_by', models.TextField()),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('plan', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='revisions', to='backend.complianceplan')),
            ],
        ),
        migrations.CreateModel(
            name='ApplicabilityDecision',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('outcome', models.CharField(choices=[('applies', 'Applies'), ('excluded', 'Excluded'), ('unresolved', 'Unresolved')], max_length=24)),
                ('rationale', models.TextField()),
                ('reviewer_qualification', models.TextField()),
                ('reviewed_by', models.TextField()),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('item_revision', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='backend.plannedcontrolrevision')),
                ('plan_revision', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='backend.planrevision')),
            ],
        ),
        migrations.AddConstraint(
            model_name='plannedcontrol',
            constraint=models.UniqueConstraint(fields=('plan', 'control'), name='unique_plan_control'),
        ),
        migrations.AddConstraint(
            model_name='plannedcontrolrevision',
            constraint=models.UniqueConstraint(fields=('item', 'revision'), name='planned_control_revision'),
        ),
        migrations.AddConstraint(
            model_name='planrevision',
            constraint=models.UniqueConstraint(fields=('plan', 'revision'), name='plan_revision'),
        ),
        migrations.AddConstraint(
            model_name='applicabilitydecision',
            constraint=models.UniqueConstraint(fields=('plan_revision', 'item_revision'), name='applicability_review_revision'),
        ),
    ]

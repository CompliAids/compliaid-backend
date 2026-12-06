import django.db.models.deletion
import uuid
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('backend', '0001_initial'),
    ]

    operations = [
        migrations.CreateModel(
            name='LicenceRecord',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('created_by', models.TextField()),
                ('created_at', models.DateTimeField(auto_now_add=True)),
            ],
        ),
        migrations.CreateModel(
            name='Organisation',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('workspace', models.TextField(db_index=True)),
                ('created_by', models.TextField()),
                ('created_at', models.DateTimeField(auto_now_add=True)),
            ],
        ),
        migrations.CreateModel(
            name='LicenceVersion',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('revision', models.PositiveIntegerField()),
                ('issuer', models.CharField(max_length=300)),
                ('licence_class', models.CharField(max_length=300)),
                ('identifier', models.CharField(max_length=160)),
                ('activities', models.TextField()),
                ('valid_from', models.DateField()),
                ('valid_until', models.DateField(blank=True, null=True)),
                ('submitted_at', models.DateTimeField(null=True)),
                ('created_by', models.TextField()),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('licence', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='versions', to='backend.licencerecord')),
            ],
        ),
        migrations.AddField(
            model_name='licencerecord',
            name='organisation',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='licences', to='backend.organisation'),
        ),
        migrations.CreateModel(
            name='CompanyProfile',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('revision', models.PositiveIntegerField()),
                ('legal_name', models.CharField(max_length=300)),
                ('registration_number', models.CharField(max_length=120)),
                ('country', models.CharField(max_length=120)),
                ('registered_address', models.TextField()),
                ('business_activities', models.TextField()),
                ('contact_name', models.CharField(max_length=300)),
                ('contact_email', models.EmailField(max_length=254)),
                ('representative_authority', models.TextField()),
                ('submitted_at', models.DateTimeField(null=True)),
                ('created_by', models.TextField()),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('organisation', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='profiles', to='backend.organisation')),
            ],
        ),
        migrations.CreateModel(
            name='VerificationDecision',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('outcome', models.CharField(choices=[('verified', 'Verified'), ('returned', 'Returned'), ('rejected', 'Rejected')], max_length=24)),
                ('reason', models.TextField()),
                ('sources', models.JSONField(default=list)),
                ('reviewer', models.TextField()),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('licence_version', models.OneToOneField(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='verification', to='backend.licenceversion')),
                ('profile', models.OneToOneField(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='verification', to='backend.companyprofile')),
            ],
        ),
        migrations.AddConstraint(
            model_name='licenceversion',
            constraint=models.UniqueConstraint(fields=('licence', 'revision'), name='licence_version_revision'),
        ),
        migrations.AddConstraint(
            model_name='companyprofile',
            constraint=models.UniqueConstraint(fields=('organisation', 'revision'), name='company_profile_revision'),
        ),
        migrations.AddConstraint(
            model_name='verificationdecision',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('licence_version__isnull', True), ('profile__isnull', False)), models.Q(('licence_version__isnull', False), ('profile__isnull', True)), _connector='OR'), name='verification_exactly_one_target'),
        ),
    ]

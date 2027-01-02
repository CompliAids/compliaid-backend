"""Retain the exact-one-target invariant for integration collection alerts."""
from django.db import migrations,models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies=[('backend','0046_domain_monitoring_scope')]
    operations=[
        migrations.RemoveConstraint(model_name='notification',name='notification_one_target'),
        migrations.AddField(model_name='notification',name='provider_run',field=models.ForeignKey(null=True,on_delete=django.db.models.deletion.PROTECT,related_name='notifications',to='backend.providercollectionrun')),
        migrations.AddConstraint(model_name='notification',constraint=models.CheckConstraint(
            condition=(models.Q(task__isnull=False,operational_record__isnull=True,auditor_engagement__isnull=True,provider_run__isnull=True)|
                       models.Q(task__isnull=True,operational_record__isnull=False,auditor_engagement__isnull=True,provider_run__isnull=True)|
                       models.Q(task__isnull=True,operational_record__isnull=True,auditor_engagement__isnull=False,provider_run__isnull=True)|
                       models.Q(task__isnull=True,operational_record__isnull=True,auditor_engagement__isnull=True,provider_run__isnull=False)),name='notification_one_target')),
    ]

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("backend", "0029_audit_signatures_dpco_handoffs")]
    operations = [migrations.AddField(model_name="privateblob", name="storage_backend",
        field=models.CharField(default="local", editable=False, max_length=64))]

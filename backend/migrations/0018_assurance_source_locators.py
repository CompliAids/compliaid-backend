from django.db import migrations


def seed(apps, schema_editor):
    from backend.library import seed_assurance_passages
    from backend.db import queries
    seed_assurance_passages(queries)


class Migration(migrations.Migration):
    dependencies = [("backend", "0017_iam_source_locators")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]

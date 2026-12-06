from django.db import migrations


def seed(apps, schema_editor):
    from backend.library import seed_iam_passages
    from backend.db import queries
    seed_iam_passages(queries)


class Migration(migrations.Migration):
    dependencies = [("backend", "0016_delegated_access")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]

import django.db.models.deletion
import django.db.models.functions.datetime
from django.db import migrations, models


from django.db.migrations.exceptions import IrreversibleError


class AdoptPrototype(migrations.SeparateDatabaseAndState):
    """Create the initial models, or register an intact pre-Django archive in place."""

    def database_forwards(self, app_label, schema_editor, from_state, to_state):
        tables = set(schema_editor.connection.introspection.table_names())
        models_to_adopt = list(to_state.apps.get_app_config(app_label).get_models())
        expected = {model._meta.db_table for model in models_to_adopt}
        if not tables.intersection(expected):
            return super().database_forwards(app_label, schema_editor, from_state, to_state)
        if not expected.issubset(tables) or "search" not in tables:
            raise RuntimeError("Incomplete compliance database. Restore the complete archive before migrating.")
        with schema_editor.connection.cursor() as cursor:
            for model in models_to_adopt:
                table = model._meta.db_table
                cursor.execute("PRAGMA table_info(%s)" % schema_editor.quote_name(table))
                info = cursor.fetchall()
                columns = {row[1] for row in info}
                fields = {field.column for field in model._meta.local_concrete_fields}
                primary_key = [row[1] for row in sorted(info, key=lambda row: row[5]) if row[5]]
                if columns != fields or primary_key != [field.column for field in model._meta.pk_fields]:
                    raise RuntimeError(f"Cannot adopt unexpected schema for {table}")

    def database_backwards(self, app_label, schema_editor, from_state, to_state):
        raise IrreversibleError("The baseline contains the source archive and assessment history.")


class Migration(migrations.Migration):

    initial = True

    dependencies = [
    ]

    model_operations = [
        migrations.CreateModel(
            name='AccessEvent',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('workspace', models.TextField()),
                ('actor', models.TextField()),
                ('case_id', models.TextField(null=True)),
                ('resource', models.TextField()),
                ('operation', models.TextField()),
                ('created', models.TextField(db_default=django.db.models.functions.datetime.Now())),
            ],
            options={
                'db_table': 'access_event',
            },
        ),
        migrations.CreateModel(
            name='Assessment',
            fields=[
                ('id', models.TextField(primary_key=True, serialize=False)),
                ('workspace', models.TextField()),
                ('entity', models.TextField()),
                ('application', models.TextField()),
                ('environment', models.TextField()),
                ('start', models.TextField()),
                ('end', models.TextField()),
                ('control', models.TextField()),
            ],
            options={
                'db_table': 'assessment',
            },
        ),
        migrations.CreateModel(
            name='Control',
            fields=[
                ('id', models.TextField(primary_key=True, serialize=False)),
                ('title', models.TextField()),
                ('mapping', models.TextField()),
                ('owner_evidence', models.TextField()),
                ('procedure', models.TextField()),
            ],
            options={
                'db_table': 'control',
            },
        ),
        migrations.CreateModel(
            name='Run',
            fields=[
                ('id', models.TextField(primary_key=True, serialize=False)),
                ('fingerprint', models.TextField()),
                ('snapshot', models.TextField()),
                ('actor', models.TextField()),
                ('created', models.TextField(db_default=django.db.models.functions.datetime.Now())),
                ('case', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='backend.assessment')),
            ],
            options={
                'db_table': 'run',
                'unique_together': {('case', 'fingerprint')},
            },
        ),
        migrations.CreateModel(
            name='Edition',
            fields=[
                ('hash', models.TextField(primary_key=True, serialize=False)),
                ('title', models.TextField()),
                ('ids', models.TextField()),
                ('format', models.TextField()),
                ('quality', models.TextField()),
                ('original', models.BinaryField()),
            ],
            options={
                'db_table': 'edition',
            },
        ),
        migrations.CreateModel(
            name='Retrieval',
            fields=[
                ('pk', models.CompositePrimaryKey('url', 'date', blank=True, editable=False, primary_key=True, serialize=False)),
                ('url', models.TextField()),
                ('date', models.TextField()),
                ('resolved', models.TextField(null=True)),
                ('filename', models.TextField(null=True)),
                ('hash', models.TextField(null=True)),
                ('issue', models.TextField(null=True)),
            ],
            options={
                'db_table': 'retrieval',
            },
        ),
        migrations.CreateModel(
            name='WorkspaceToken',
            fields=[
                ('digest', models.TextField(primary_key=True, serialize=False)),
                ('workspace', models.TextField()),
                ('actor', models.TextField()),
                ('role', models.TextField()),
            ],
            options={
                'db_table': 'token',
            },
        ),
        migrations.CreateModel(
            name='Confirmation',
            fields=[
                ('pk', models.CompositePrimaryKey('case_id', 'rev', blank=True, editable=False, primary_key=True, serialize=False)),
                ('rev', models.IntegerField()),
                ('facts', models.TextField()),
                ('versions', models.TextField()),
                ('actor', models.TextField()),
                ('created', models.TextField(db_default=django.db.models.functions.datetime.Now())),
                ('case', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='backend.assessment')),
            ],
            options={
                'db_table': 'confirmation',
            },
        ),
        migrations.CreateModel(
            name='Decision',
            fields=[
                ('run', models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, primary_key=True, serialize=False, to='backend.run')),
                ('outcome', models.TextField()),
                ('reason', models.TextField()),
                ('actor', models.TextField()),
                ('created', models.TextField(db_default=django.db.models.functions.datetime.Now())),
            ],
            options={
                'db_table': 'decision',
            },
        ),
        migrations.CreateModel(
            name='Evidence',
            fields=[
                ('id', models.TextField(primary_key=True, serialize=False)),
                ('filename', models.TextField()),
                ('seq', models.IntegerField()),
                ('digest', models.TextField()),
                ('original', models.BinaryField()),
                ('status', models.TextField()),
                ('issue', models.TextField(null=True)),
                ('actor', models.TextField()),
                ('created', models.TextField(db_default=django.db.models.functions.datetime.Now())),
                ('case', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='backend.assessment')),
            ],
            options={
                'db_table': 'evidence',
            },
        ),
        migrations.CreateModel(
            name='Exhibit',
            fields=[
                ('pk', models.CompositePrimaryKey('version_id', 'locator', blank=True, editable=False, primary_key=True, serialize=False)),
                ('locator', models.TextField()),
                ('body', models.TextField()),
                ('version', models.ForeignKey(db_column='version', on_delete=django.db.models.deletion.PROTECT, to='backend.evidence')),
            ],
            options={
                'db_table': 'exhibit',
            },
        ),
        migrations.CreateModel(
            name='Passage',
            fields=[
                ('id', models.TextField(primary_key=True, serialize=False)),
                ('page', models.IntegerField(null=True)),
                ('locator', models.TextField()),
                ('text', models.TextField()),
                ('quality', models.TextField()),
                ('edition', models.ForeignKey(db_column='edition', on_delete=django.db.models.deletion.PROTECT, to='backend.edition')),
            ],
            options={
                'db_table': 'passage',
            },
        ),
        migrations.CreateModel(
            name='ProvisionHistory',
            fields=[
                ('pk', models.CompositePrimaryKey('series', 'start_date', blank=True, editable=False, primary_key=True, serialize=False)),
                ('series', models.TextField()),
                ('start_date', models.TextField()),
                ('recorded_by', models.TextField()),
                ('rationale', models.TextField()),
                ('date_basis', models.ForeignKey(db_column='date_basis', on_delete=django.db.models.deletion.PROTECT, related_name='+', to='backend.passage')),
                ('passage', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='backend.passage')),
            ],
            options={
                'db_table': 'provision_history',
            },
        ),
        migrations.AddIndex(
            model_name='evidence',
            index=models.Index(fields=['case', 'filename', 'seq'], name='evidence_case'),
        ),
        migrations.AlterUniqueTogether(
            name='evidence',
            unique_together={('case', 'filename', 'seq')},
        ),
    ]

    operations = [
        AdoptPrototype(database_operations=model_operations, state_operations=model_operations),
        migrations.RunSQL("CREATE VIRTUAL TABLE IF NOT EXISTS search USING fts5(id UNINDEXED,title,body)"),
    ]

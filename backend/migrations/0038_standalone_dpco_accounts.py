from django.db import migrations, models


def classify_existing_reviewers(apps, schema_editor):
    Profile=apps.get_model('backend','AccountProfile')
    Membership=apps.get_model('backend','Membership')
    Handoff=apps.get_model('backend','DPCOHandoff')
    alias=schema_editor.connection.alias
    # Only previously accepted report engagements establish a legacy reviewer identity.
    # An unsolicited/pending email invitation must never change someone's account type.
    ids=Handoff.objects.using(alias).filter(grant__accepted_at__isnull=False).values_list('grant__grantee_id',flat=True)
    Profile.objects.using(alias).filter(user_id__in=ids,
        user__is_staff=False,user__is_superuser=False).exclude(
        user_id__in=Membership.objects.using(alias).values_list('user_id',flat=True)
    ).update(account_type='external_dpco')


class Migration(migrations.Migration):
    dependencies=[('backend','0037_cycle_preparation')]
    operations=[
        migrations.AddField(model_name='accountprofile',name='account_type',field=models.CharField(
            max_length=24,default='organisation',choices=[('organisation','Organisation'),('external_dpco','External DPCO')])),
        migrations.RunPython(classify_existing_reviewers,migrations.RunPython.noop),
    ]

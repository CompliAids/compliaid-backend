"""Explicit bounded sweep; deployment scheduling is configured separately."""
import json
from uuid import UUID
from django.core.management.base import BaseCommand
from backend import models, regulatory_monitor, service


class Command(BaseCommand):
    help='Check watched official NDPC/CBN URLs; create human-review work for changed hashes.'

    def add_arguments(self,parser):
        parser.add_argument('--workspace',type=UUID)
        parser.add_argument('--limit',type=int,default=20)

    def handle(self,**options):
        from django.core.management.base import CommandError
        if not 1<=options['limit']<=100: raise CommandError('Use limit 1..100')
        qs=models.RegulatoryWatch.objects.filter(active=True,workspace__state='active')
        if options['workspace']: qs=qs.filter(workspace_id=options['workspace'])
        counts={}
        for pk in qs.order_by('checked_at','pk').values_list('pk',flat=True)[:options['limit']]:
            try: outcome=regulatory_monitor.check_watch(pk)
            except service.Conflict: outcome='skipped'
            counts[outcome]=counts.get(outcome,0)+1
        self.stdout.write(json.dumps(counts))

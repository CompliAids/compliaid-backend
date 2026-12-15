import json
from uuid import UUID
from django.core.management.base import BaseCommand,CommandError
from backend.signatures import dispatch_invitations


class Command(BaseCommand):
    help='Deliver explicitly created DPCO invitation outbox entries; no report content is emailed.'

    def add_arguments(self,parser):
        parser.add_argument('--workspace',type=UUID)
        parser.add_argument('--limit',type=int,default=100)

    def handle(self,**options):
        if not 1<=options['limit']<=100: raise CommandError('Use limit 1..100')
        result=dispatch_invitations(options['limit'],options['workspace'])
        from backend.email_engagements import dispatch
        remaining=max(0,options['limit']-sum(result.values()))
        result['email_first']=dispatch(remaining,options['workspace'])
        self.stdout.write(json.dumps(result))

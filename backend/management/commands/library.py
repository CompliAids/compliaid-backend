"""Archive maintenance using the database configured for this Django project."""
import json
from contextlib import closing
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from backend import library, service


class Command(BaseCommand):
    help = "Import, search or maintain the regulatory library and local workspace grants."
    requires_migrations_checks = True

    def add_arguments(self, parser):
        commands = parser.add_subparsers(dest="action", required=True)
        commands.add_parser("import")
        commands.add_parser("ocr")
        commands.add_parser("search").add_argument("query")
        commands.add_parser("record-revision").add_argument("entry", type=Path)
        grant = commands.add_parser("grant")
        grant.add_argument("workspace")
        grant.add_argument("actor")
        grant.add_argument("role", choices=["contributor", "reviewer"])
        revoke = commands.add_parser("revoke")
        revoke.add_argument("workspace")
        revoke.add_argument("actor")

    def handle(self, *args, **opts):
        # The archive importer commits one verified edition at a time.
        with closing(service.connect(connection.settings_dict["NAME"])) as db, db:
            action = opts["action"]
            if action == "import":
                output = library.import_library(db)
            elif action == "ocr":
                output = library.ocr_library(db)
            elif action == "search":
                output = library.search(db, opts["query"])
            elif action == "record-revision":
                try:
                    library.record_revision(db, json.loads(opts["entry"].read_text(encoding="utf-8-sig")))
                except (OSError, ValueError) as exc:
                    raise CommandError(str(exc)) from exc
                return
            elif action == "grant":
                return service.issue(db, opts["workspace"], opts["actor"], opts["role"])
            else:
                db.execute("DELETE FROM token WHERE workspace=? AND actor=?", (opts["workspace"],opts["actor"]))
                return
            self.stdout.write(json.dumps(output, indent=2))

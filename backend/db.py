"""Run the existing SQLite queries on Django's current transactional connection."""
import sqlite3

from django.db import connection


class RowQueries:
    def cursor(self):
        connection.ensure_connection()
        cursor = connection.connection.cursor()
        cursor.row_factory = sqlite3.Row
        return cursor

    def execute(self, statement, params=()):
        return self.cursor().execute(statement, params)

    def executemany(self, statement, params):
        return self.cursor().executemany(statement, params)


queries = RowQueries()

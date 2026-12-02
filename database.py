import json
import os
from datetime import datetime, timezone
from decimal import Decimal

import psycopg
from psycopg.rows import dict_row


SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS activities (
    id BIGSERIAL PRIMARY KEY,
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ended_at TIMESTAMPTZ,
    description TEXT NOT NULL DEFAULT '',
    observations TEXT NOT NULL DEFAULT '',
    contractor_name TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT activity_times_valid CHECK (ended_at IS NULL OR ended_at >= started_at)
    )
    """,
    """
    ALTER TABLE activities
        ADD COLUMN IF NOT EXISTS contractor_name TEXT NOT NULL DEFAULT ''
    """,
    """
    DROP INDEX IF EXISTS one_open_activity
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS one_open_activity_per_contractor
        ON activities (LOWER(BTRIM(contractor_name)))
        WHERE ended_at IS NULL
    """,
    """
    CREATE TABLE IF NOT EXISTS activity_audit (
    id BIGSERIAL PRIMARY KEY,
    activity_id BIGINT NOT NULL REFERENCES activities(id),
    changed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    changed_by TEXT NOT NULL DEFAULT 'Aplicativo',
    before_data JSONB NOT NULL,
    after_data JSONB NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS app_settings (
    setting_key TEXT PRIMARY KEY,
    setting_value TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS contractor_settings (
        contractor_name TEXT PRIMARY KEY,
        hourly_rate NUMERIC(12, 2) NOT NULL DEFAULT 0
            CHECK (hourly_rate >= 0),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )
    """,
)

ACTIVITY_FIELDS = (
    "started_at",
    "ended_at",
    "description",
    "observations",
    "contractor_name",
)
REPORT_PROFILE_FIELDS = {
    "provider_name": "prestador",
    "provider_document": "cpf_cnpj_prestador",
    "company_name": "empresa_contratante",
    "company_document": "cnpj_contratante",
    "collaborator_name": "colaborador",
}


class Database:
    def __init__(self):
        self.conninfo = self._connection_string()

    @staticmethod
    def _connection_string():
        database_url = os.getenv("DATABASE_URL")
        if database_url:
            return database_url

        required = ("PGHOST", "PGDATABASE", "PGUSER")
        missing = [key for key in required if not os.getenv(key)]
        if missing:
            raise RuntimeError(
                "Configure DATABASE_URL ou PGHOST, PGDATABASE e PGUSER no arquivo .env."
            )

        settings = {
            "host": os.environ["PGHOST"],
            "dbname": os.environ["PGDATABASE"],
            "user": os.environ["PGUSER"],
            "connect_timeout": 5,
        }
        for env_key, conn_key in (("PGPORT", "port"), ("PGPASSWORD", "password")):
            if os.getenv(env_key):
                settings[conn_key] = os.environ[env_key]
        return " ".join(
            f"{key}={_quote_conn_value(str(value))}" for key, value in settings.items()
        )

    def connect(self):
        return psycopg.connect(self.conninfo, row_factory=dict_row)

    def initialize(self):
        with self.connect() as conn:
            for statement in SCHEMA:
                conn.execute(statement)
            conn.execute(
                """
                INSERT INTO app_settings (setting_key, setting_value)
                VALUES ('hourly_rate', '0')
                ON CONFLICT (setting_key) DO NOTHING
                """
            )
            conn.execute(
                """
                UPDATE activities AS activity
                SET contractor_name = setting.setting_value
                FROM app_settings AS setting
                WHERE setting.setting_key = 'report_empresa_contratante'
                  AND setting.setting_value <> ''
                  AND activity.contractor_name = ''
                """
            )
            conn.execute(
                """
                INSERT INTO contractor_settings (contractor_name, hourly_rate)
                SELECT contractors.contractor_name,
                       COALESCE(
                           (
                               SELECT setting_value::numeric
                               FROM app_settings
                               WHERE setting_key = 'hourly_rate'
                           ),
                           0
                       )
                FROM (
                    SELECT DISTINCT BTRIM(contractor_name) AS contractor_name
                    FROM activities
                    WHERE BTRIM(contractor_name) <> ''
                    UNION
                    SELECT BTRIM(setting_value) AS contractor_name
                    FROM app_settings
                    WHERE setting_key = 'report_empresa_contratante'
                      AND BTRIM(setting_value) <> ''
                ) AS contractors
                ON CONFLICT (contractor_name) DO NOTHING
                """
            )

    def get_active_activity(self, contractor_name=None):
        query = "SELECT * FROM activities WHERE ended_at IS NULL"
        params = ()
        if contractor_name is not None:
            query += " AND LOWER(BTRIM(contractor_name)) = LOWER(BTRIM(%s))"
            params = (contractor_name,)
        query += " ORDER BY started_at DESC LIMIT 1"
        with self.connect() as conn:
            return conn.execute(query, params).fetchone()

    def start_activity(self, description, observations, contractor_name):
        contractor_name = contractor_name.strip()
        if not contractor_name:
            raise ValueError("Informe o nome do contratante.")
        with self.connect() as conn:
            contractor_name = self._canonical_contractor_name(conn, contractor_name)
            conn.execute(
                """
                INSERT INTO contractor_settings (contractor_name)
                VALUES (%s)
                ON CONFLICT (contractor_name) DO NOTHING
                """,
                (contractor_name,),
            )
            return conn.execute(
                """
                INSERT INTO activities (description, observations, contractor_name)
                VALUES (%s, %s, %s)
                RETURNING *
                """,
                (description.strip(), observations.strip(), contractor_name),
            ).fetchone()

    def finish_activity(self, contractor_name):
        contractor_name = contractor_name.strip()
        if not contractor_name:
            raise ValueError("Selecione o contratante da atividade em andamento.")
        with self.connect() as conn:
            return conn.execute(
                """
                UPDATE activities
                SET ended_at = NOW()
                WHERE ended_at IS NULL
                  AND LOWER(BTRIM(contractor_name)) = LOWER(BTRIM(%s))
                RETURNING *
                """,
                (contractor_name,),
            ).fetchone()

    def list_activities(self):
        with self.connect() as conn:
            return conn.execute(
                "SELECT * FROM activities ORDER BY started_at DESC, id DESC"
            ).fetchall()

    def list_contractors(self):
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT MIN(contractor_name) AS contractor_name
                FROM (
                    SELECT DISTINCT BTRIM(contractor_name) AS contractor_name
                    FROM activities
                    WHERE BTRIM(contractor_name) <> ''
                    UNION
                    SELECT BTRIM(setting_value) AS contractor_name
                    FROM app_settings
                    WHERE setting_key = 'report_empresa_contratante'
                      AND BTRIM(setting_value) <> ''
                    UNION
                    SELECT BTRIM(contractor_name) AS contractor_name
                    FROM contractor_settings
                    WHERE BTRIM(contractor_name) <> ''
                ) AS contractors
                GROUP BY LOWER(BTRIM(contractor_name))
                ORDER BY MIN(contractor_name)
                """
            ).fetchall()
            return [row["contractor_name"] for row in rows]

    @staticmethod
    def _canonical_contractor_name(conn, contractor_name):
        row = conn.execute(
            """
            SELECT MIN(contractor_name) AS contractor_name
            FROM (
                SELECT contractor_name FROM activities
                UNION
                SELECT contractor_name FROM contractor_settings
                UNION
                SELECT setting_value AS contractor_name
                FROM app_settings
                WHERE setting_key = 'report_empresa_contratante'
            ) AS contractors
            WHERE BTRIM(contractor_name) <> ''
              AND LOWER(BTRIM(contractor_name)) = LOWER(BTRIM(%s))
            """,
            (contractor_name,),
        ).fetchone()
        return row["contractor_name"] if row and row["contractor_name"] else contractor_name

    def get_activity(self, activity_id):
        with self.connect() as conn:
            return conn.execute(
                "SELECT * FROM activities WHERE id = %s", (activity_id,)
            ).fetchone()

    def update_activity(
        self,
        activity_id,
        started_at,
        ended_at,
        description,
        observations,
        contractor_name,
    ):
        if ended_at is not None and ended_at < started_at:
            raise ValueError("A hora de término não pode ser anterior ao início.")
        contractor_name = contractor_name.strip()
        if not contractor_name:
            raise ValueError("Informe o nome do contratante.")

        with self.connect() as conn:
            contractor_name = self._canonical_contractor_name(conn, contractor_name)
            previous = conn.execute(
                "SELECT * FROM activities WHERE id = %s FOR UPDATE", (activity_id,)
            ).fetchone()
            if previous is None:
                raise ValueError("Este registro não foi encontrado.")

            updated = conn.execute(
                """
                UPDATE activities
                SET started_at = %s, ended_at = %s,
                    description = %s, observations = %s, contractor_name = %s
                WHERE id = %s
                RETURNING *
                """,
                (
                    started_at,
                    ended_at,
                    description.strip(),
                    observations.strip(),
                    contractor_name,
                    activity_id,
                ),
            ).fetchone()
            conn.execute(
                """
                INSERT INTO activity_audit (activity_id, before_data, after_data)
                VALUES (%s, %s::jsonb, %s::jsonb)
                """,
                (
                    activity_id,
                    json.dumps(_serialize_activity(previous)),
                    json.dumps(_serialize_activity(updated)),
                ),
            )
            return updated

    def get_activity_audit(self, activity_id):
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT changed_at, changed_by, before_data, after_data
                FROM activity_audit
                WHERE activity_id = %s
                ORDER BY changed_at DESC, id DESC
                """,
                (activity_id,),
            ).fetchall()

    def get_hourly_rate(self):
        with self.connect() as conn:
            row = conn.execute(
                "SELECT setting_value FROM app_settings WHERE setting_key = 'hourly_rate'"
            ).fetchone()
            return Decimal(row["setting_value"])

    def set_hourly_rate(self, rate):
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO app_settings (setting_key, setting_value)
                VALUES ('hourly_rate', %s)
                ON CONFLICT (setting_key)
                DO UPDATE SET setting_value = EXCLUDED.setting_value
                """,
                (str(rate),),
            )

    def get_contractor_rate(self, contractor_name):
        contractor_name = contractor_name.strip()
        if not contractor_name:
            raise ValueError("Selecione um contratante para consultar a tarifa.")
        with self.connect() as conn:
            contractor_name = self._canonical_contractor_name(conn, contractor_name)
            row = conn.execute(
                """
                SELECT hourly_rate
                FROM contractor_settings
                WHERE contractor_name = %s
                """,
                (contractor_name,),
            ).fetchone()
            if row:
                return Decimal(row["hourly_rate"])
            return Decimal("0")

    def set_contractor_rate(self, contractor_name, rate):
        contractor_name = contractor_name.strip()
        if not contractor_name:
            raise ValueError("Selecione um contratante para configurar a tarifa.")
        rate = Decimal(rate)
        if rate < 0:
            raise ValueError("A tarifa não pode ser negativa.")
        with self.connect() as conn:
            contractor_name = self._canonical_contractor_name(conn, contractor_name)
            conn.execute(
                """
                INSERT INTO contractor_settings (contractor_name, hourly_rate, updated_at)
                VALUES (%s, %s, NOW())
                ON CONFLICT (contractor_name)
                DO UPDATE SET hourly_rate = EXCLUDED.hourly_rate,
                              updated_at = NOW()
                """,
                (contractor_name, rate),
            )

    def get_report_profile(self):
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT setting_key, setting_value
                FROM app_settings
                WHERE setting_key LIKE 'report_%'
                """
            ).fetchall()
        return {
            field: next(
                (row["setting_value"] for row in rows if row["setting_key"] == f"report_{key}"),
                "",
            )
            for field, key in REPORT_PROFILE_FIELDS.items()
        }

    def set_report_profile(self, profile):
        with self.connect() as conn:
            for field, key in REPORT_PROFILE_FIELDS.items():
                conn.execute(
                    """
                    INSERT INTO app_settings (setting_key, setting_value)
                    VALUES (%s, %s)
                    ON CONFLICT (setting_key)
                    DO UPDATE SET setting_value = EXCLUDED.setting_value
                    """,
                    (f"report_{key}", profile[field].strip()),
                )

    def monthly_activities(self, year, month, contractor_name=None):
        month_start = datetime(year, month, 1).astimezone(timezone.utc)
        if month == 12:
            month_end = datetime(year + 1, 1, 1).astimezone(timezone.utc)
        else:
            month_end = datetime(year, month + 1, 1).astimezone(timezone.utc)

        query = """
                SELECT *
                FROM activities
                WHERE started_at < %s AND COALESCE(ended_at, NOW()) > %s
        """
        params = [month_end, month_start]
        if contractor_name is not None:
            query += " AND LOWER(BTRIM(contractor_name)) = LOWER(BTRIM(%s))"
            params.append(contractor_name)
        query += " ORDER BY started_at, id"
        with self.connect() as conn:
            activities = conn.execute(query, params).fetchall()

        now = datetime.now(timezone.utc)
        result = []
        for activity in activities:
            start = max(activity["started_at"].astimezone(timezone.utc), month_start)
            end = min(
                (activity["ended_at"] or now).astimezone(timezone.utc), month_end
            )
            if end <= start:
                continue
            result.append(
                {
                    **activity,
                    "report_started_at": start,
                    "report_ended_at": end,
                    "worked_seconds": int((end - start).total_seconds()),
                }
            )
        return result


def _serialize_activity(activity):
    return {
        key: value.isoformat() if isinstance(value, datetime) else value
        for key, value in activity.items()
        if key in ACTIVITY_FIELDS
    }


def _quote_conn_value(value):
    if any(char.isspace() or char in "'\\" for char in value):
        return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"
    return value

"""Phase 2: analysis jobs and their artifact kinds.

Revision ID: 0002
Revises: 0001
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_KINDS = "kind in ('musicxml','midi','analysis_json','pdf','audio')"
NEW_KINDS = "kind in ('musicxml','midi','analysis_json','pdf','audio','stem','ir','transcription_midi')"


def upgrade() -> None:
    with op.batch_alter_table("artifacts") as b:
        b.drop_constraint("ck_kind_enum", type_="check")
        b.create_check_constraint("ck_kind_enum", NEW_KINDS)
    with op.batch_alter_table("jobs") as b:
        b.create_check_constraint("ck_type_enum", "type in ('pipeline','analysis')")
    op.create_index("ix_jobs_project_type_created", "jobs", ["project_id", "type", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_jobs_project_type_created", table_name="jobs")
    op.execute("DELETE FROM artifacts WHERE kind IN ('stem','ir','transcription_midi')")
    op.execute("DELETE FROM jobs WHERE type = 'analysis'")
    with op.batch_alter_table("jobs") as b:
        b.drop_constraint("ck_type_enum", type_="check")
    with op.batch_alter_table("artifacts") as b:
        b.drop_constraint("ck_kind_enum", type_="check")
        b.create_check_constraint("ck_kind_enum", OLD_KINDS)

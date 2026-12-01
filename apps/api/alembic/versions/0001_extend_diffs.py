"""extend diffs table for section, word_diff, noise filter, and index

Revision ID: 0001_extend_diffs
Revises:
Create Date: 2026-12-02 01:15:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0001_extend_diffs"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("diffs", sa.Column("section_name", sa.String(), nullable=False))
    op.add_column("diffs", sa.Column("filtered_reason", sa.String(), nullable=True))
    op.add_column(
        "diffs",
        sa.Column("word_diff", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.alter_column(
        "diffs",
        "old_paragraph_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=True,
    )
    op.alter_column(
        "diffs",
        "new_paragraph_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=True,
    )
    op.alter_column(
        "diffs",
        "similarity",
        existing_type=sa.Float(),
        nullable=True,
    )
    op.create_index(
        "ix_diffs_filing_section_change",
        "diffs",
        ["filing_id", "section_name", "change_type"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_diffs_filing_section_change", table_name="diffs")
    op.alter_column(
        "diffs",
        "similarity",
        existing_type=sa.Float(),
        nullable=False,
    )
    op.drop_column("diffs", "word_diff")
    op.drop_column("diffs", "filtered_reason")
    op.drop_column("diffs", "section_name")

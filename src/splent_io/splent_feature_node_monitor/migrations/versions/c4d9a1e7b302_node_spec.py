"""node_spec: each machine's technical sheet

Revision ID: c4d9a1e7b302
Revises: 6ceffe28e5d7
Create Date: 2026-11-25 20:30:00.000000

"""

from alembic import op
import sqlalchemy as sa


revision = "c4d9a1e7b302"
down_revision = "6ceffe28e5d7"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "node_spec",
        sa.Column("node", sa.Integer(), nullable=False),
        sa.Column("specs", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("node"),
    )


def downgrade():
    op.drop_table("node_spec")

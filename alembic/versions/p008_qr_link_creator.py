"""Track the creator of revocable public card QR links.

Revision ID: p008_qr_link_creator
Revises: p008_studio_app_identity_oauth
"""
from alembic import op
import sqlalchemy as sa

revision = "p008_qr_link_creator"
down_revision = "p008_studio_app_identity_oauth"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "card_public_qr_links",
        sa.Column("created_by", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_card_public_qr_links_created_by_users",
        "card_public_qr_links",
        "users",
        ["created_by"],
        ["user_pk"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_card_public_qr_links_created_by",
        "card_public_qr_links",
        ["created_by"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_card_public_qr_links_created_by", table_name="card_public_qr_links")
    op.drop_constraint(
        "fk_card_public_qr_links_created_by_users",
        "card_public_qr_links",
        type_="foreignkey",
    )
    op.drop_column("card_public_qr_links", "created_by")

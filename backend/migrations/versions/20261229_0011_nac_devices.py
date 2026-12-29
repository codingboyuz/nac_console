"""NAC devices: candidates, per-switch settings, automatic rules, switch groups

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-29 16:43:16.714099
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:

    op.create_table(
        "nac_rules",
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("mac_pattern", sa.String(length=32), nullable=True),
        sa.Column("vendor", sa.String(length=64), nullable=True),
        sa.Column("os", sa.String(length=64), nullable=True),
        sa.Column("vlan", sa.Integer(), nullable=False),
        sa.Column("endpoint_group", sa.String(length=64), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_nac_rules")),
        sa.UniqueConstraint("name", name=op.f("uq_nac_rules_name")),
    )
    op.create_table(
        "switch_groups",
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_switch_groups")),
        sa.UniqueConstraint("name", name=op.f("uq_switch_groups_name")),
    )
    op.create_table(
        "nac_candidates",
        sa.Column("mac", sa.String(length=17), nullable=False),
        sa.Column("device_id", sa.Uuid(), nullable=False),
        sa.Column("interface", sa.String(length=128), nullable=False),
        sa.Column("vlan", sa.Integer(), nullable=True),
        sa.Column(
            "ip", sa.String(length=45).with_variant(postgresql.INET(), "postgresql"), nullable=True
        ),
        sa.Column("hostname", sa.String(length=128), nullable=True),
        sa.Column("vendor", sa.String(length=64), nullable=True),
        sa.Column("device_type", sa.String(length=64), nullable=True),
        sa.Column("os", sa.String(length=64), nullable=True),
        sa.Column(
            "profile_reasons",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column("enforce_state", sa.String(length=32), nullable=True),
        sa.Column("enforce_message", sa.String(length=255), nullable=True),
        sa.Column("first_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["device_id"],
            ["devices.id"],
            name=op.f("fk_nac_candidates_device_id_devices"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_nac_candidates")),
        sa.UniqueConstraint("mac", name=op.f("uq_nac_candidates_mac")),
    )
    with op.batch_alter_table("nac_candidates", schema=None) as batch_op:
        batch_op.create_index("ix_nac_candidates_device_id", ["device_id"], unique=False)

    op.create_table(
        "nac_switches",
        sa.Column("device_id", sa.Uuid(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("isolation_vlan", sa.Integer(), nullable=True),
        sa.Column("isolation_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "excluded_ports",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column("bounce_port", sa.Boolean(), nullable=False),
        sa.Column("create_vlans", sa.Boolean(), nullable=False),
        sa.Column("identify", sa.Boolean(), nullable=False),
        sa.Column("last_sync", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(length=255), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["device_id"],
            ["devices.id"],
            name=op.f("fk_nac_switches_device_id_devices"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("device_id", name=op.f("pk_nac_switches")),
    )
    op.create_table(
        "switch_group_members",
        sa.Column("group_id", sa.Uuid(), nullable=False),
        sa.Column("device_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["device_id"],
            ["devices.id"],
            name=op.f("fk_switch_group_members_device_id_devices"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["group_id"],
            ["switch_groups.id"],
            name=op.f("fk_switch_group_members_group_id_switch_groups"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("group_id", "device_id", name=op.f("pk_switch_group_members")),
    )
    with op.batch_alter_table("switch_group_members", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_switch_group_members_device_id"), ["device_id"], unique=False
        )

    with op.batch_alter_table("endpoints", schema=None) as batch_op:
        batch_op.add_column(sa.Column("assigned_vlan", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column("connected", sa.Boolean(), server_default=sa.false(), nullable=False)
        )
        batch_op.add_column(
            sa.Column("identity_manual", sa.Boolean(), server_default=sa.false(), nullable=False)
        )
        batch_op.add_column(sa.Column("enforce_state", sa.String(length=32), nullable=True))
        batch_op.add_column(sa.Column("enforce_message", sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column("enforced_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:

    with op.batch_alter_table("endpoints", schema=None) as batch_op:
        batch_op.drop_column("enforced_at")
        batch_op.drop_column("enforce_message")
        batch_op.drop_column("enforce_state")
        batch_op.drop_column("identity_manual")
        batch_op.drop_column("connected")
        batch_op.drop_column("assigned_vlan")

    with op.batch_alter_table("switch_group_members", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_switch_group_members_device_id"))

    op.drop_table("switch_group_members")
    op.drop_table("nac_switches")
    with op.batch_alter_table("nac_candidates", schema=None) as batch_op:
        batch_op.drop_index("ix_nac_candidates_device_id")

    op.drop_table("nac_candidates")
    op.drop_table("switch_groups")
    op.drop_table("nac_rules")

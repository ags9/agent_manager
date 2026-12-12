"""workspaces: the organization becomes a workspace, people become members of workspaces

What was the instance's one organization becomes a workspace, and everything it owned stays with it. Each person
keeps their role as a membership of that workspace; the first admin becomes its owner. Nothing is deleted.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None

OWNED = ['model_connections', 'agents', 'workflows', 'runs', 'approvals', 'autonomy_policies', 'events', 'notifications']


def upgrade() -> None:
    op.rename_table('organizations', 'workspaces')
    op.execute('ALTER INDEX organizations_pkey RENAME TO workspaces_pkey')
    op.add_column('workspaces', sa.Column('description', sa.Text(), nullable=False, server_default=''))
    op.add_column('workspaces', sa.Column('policy', postgresql.JSONB(), nullable=False, server_default='{}'))
    op.add_column('workspaces', sa.Column('archived_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('workspaces', sa.Column('created_by', sa.UUID(), nullable=True))
    op.create_foreign_key('workspaces_created_by_fkey', 'workspaces', 'users', ['created_by'], ['id'], ondelete='SET NULL')
    op.alter_column('workspaces', 'description', server_default=None)
    op.alter_column('workspaces', 'policy', server_default=None)

    for t in OWNED:
        op.alter_column(t, 'org_id', new_column_name='workspace_id')
        op.execute(f'ALTER INDEX ix_{t}_org_id RENAME TO ix_{t}_workspace_id')
        op.execute(f'ALTER TABLE {t} RENAME CONSTRAINT {t}_org_id_fkey TO {t}_workspace_id_fkey')
    op.execute('ALTER TABLE agents RENAME CONSTRAINT agents_org_id_slug_key TO agents_workspace_id_slug_key')

    op.create_table('memberships',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('workspace_id', sa.UUID(), nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('role', sa.String(length=20), nullable=False),
        sa.Column('added_by', sa.UUID(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['added_by'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('workspace_id', 'user_id'),
    )
    op.create_index(op.f('ix_memberships_workspace_id'), 'memberships', ['workspace_id'], unique=False)
    op.create_index(op.f('ix_memberships_user_id'), 'memberships', ['user_id'], unique=False)
    # each person's role moves to a membership; the first admin of the old organization becomes the workspace's owner
    op.execute("""
        INSERT INTO memberships (id, workspace_id, user_id, role, created_at)
        SELECT gen_random_uuid(), u.org_id, u.id,
               CASE WHEN u.id = (SELECT f.id FROM users f WHERE f.org_id = u.org_id ORDER BY (f.role = 'admin') DESC, f.created_at ASC LIMIT 1) THEN 'owner' ELSE u.role END,
               u.created_at
        FROM users u
    """)
    op.execute("UPDATE workspaces w SET created_by = (SELECT m.user_id FROM memberships m WHERE m.workspace_id = w.id AND m.role = 'owner' LIMIT 1)")

    op.drop_index('ix_users_org_id', table_name='users')
    op.drop_constraint('users_org_id_fkey', 'users', type_='foreignkey')
    op.drop_column('users', 'org_id')
    op.drop_column('users', 'role')
    op.alter_column('users', 'password_hash', existing_type=sa.String(length=300), nullable=True)
    op.add_column('users', sa.Column('last_seen_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    raise RuntimeError("There is no way back from workspaces: a person may now belong to several, and the old shape held exactly one organization.")

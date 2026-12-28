"""SQL emitted by historical RBAC revisions in online and offline mode."""

import sqlalchemy as sa
from alembic import op


def seed_permission(
    code: str,
    resource: str,
    action: str,
    description: str,
    role_codes: tuple[str, ...],
    *,
    implemented: bool = True,
) -> None:
    op.execute(
        sa.text(
            """
            INSERT INTO permissions
                (id, code, resource, action, description, is_implemented, created_at, updated_at)
            VALUES
                (gen_random_uuid(), :code, :resource, :action, :description, :implemented, now(), now())
            ON CONFLICT (code) DO NOTHING
            """
        ).bindparams(
            code=code,
            resource=resource,
            action=action,
            description=description,
            implemented=implemented,
        )
    )
    for role_code in role_codes:
        op.execute(
            sa.text(
                """
                INSERT INTO role_permissions (role_id, permission_id, created_at)
                SELECT roles.id, permissions.id, now()
                FROM roles CROSS JOIN permissions
                WHERE roles.code = :role_code AND permissions.code = :code
                ON CONFLICT (role_id, permission_id) DO NOTHING
                """
            ).bindparams(role_code=role_code, code=code)
        )

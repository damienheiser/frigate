"""Peewee migrations -- 037_create_persistent_identity_tables.py.

This migration creates the PersistentIdentity and IdentitySighting tables
for tracking recurring visitors across detection sessions.

Some examples (model - class or model_name)::

    > Model = migrator.orm['model_name']            # Return model in current state by name
    > migrator.sql(sql)                             # Run custom SQL
    > migrator.run(func, *args, **kwargs)           # Run python code
    > migrator.create_model(Model)                  # Create a model (could be used as decorator)
    > migrator.remove_model(model, cascade=True)    # Remove a model
    > migrator.add_fields(model, **fields)          # Add fields to a model
    > migrator.change_fields(model, **fields)       # Change fields
    > migrator.remove_fields(model, *field_names, cascade=True)
    > migrator.rename_field(model, old_field_name, new_field_name)
    > migrator.rename_table(model, new_table_name)
    > migrator.add_index(model, *col_names, unique=False)
    > migrator.drop_index(model, *col_names)
    > migrator.add_not_null(model, *field_names)
    > migrator.drop_not_null(model, *field_names)
    > migrator.add_default(model, field_name, default)

"""

import peewee as pw

SQL = pw.SQL


def migrate(migrator, database, fake=False, **kwargs):
    # Create PersistentIdentity table
    migrator.sql(
        """
        CREATE TABLE IF NOT EXISTS "persistentidentity" (
            "id" VARCHAR(50) NOT NULL PRIMARY KEY,
            "label" VARCHAR(20) NOT NULL,
            "display_name" VARCHAR(100),
            "created_at" DATETIME NOT NULL,
            "last_seen" DATETIME NOT NULL,
            "first_camera" VARCHAR(20) NOT NULL,
            "sighting_count" INTEGER NOT NULL DEFAULT 1,
            "confidence" REAL NOT NULL DEFAULT 0.5,
            "embedding" BLOB,
            "data" TEXT NOT NULL DEFAULT '{}',
            "is_known" INTEGER NOT NULL DEFAULT 0,
            "merged_into" VARCHAR(50)
        )
        """
    )

    # Add indexes for PersistentIdentity
    migrator.sql(
        'CREATE INDEX IF NOT EXISTS "persistentidentity_label" ON "persistentidentity" ("label")'
    )
    migrator.sql(
        'CREATE INDEX IF NOT EXISTS "persistentidentity_last_seen" ON "persistentidentity" ("last_seen")'
    )

    # Create IdentitySighting table
    migrator.sql(
        """
        CREATE TABLE IF NOT EXISTS "identitysighting" (
            "id" INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
            "identity_id" VARCHAR(50) NOT NULL,
            "event_id" VARCHAR(30) NOT NULL,
            "camera" VARCHAR(20) NOT NULL,
            "timestamp" DATETIME NOT NULL,
            "confidence" REAL NOT NULL,
            "embedding_distance" REAL,
            FOREIGN KEY ("identity_id") REFERENCES "persistentidentity" ("id") ON DELETE CASCADE
        )
        """
    )

    # Add indexes for IdentitySighting
    migrator.sql(
        'CREATE INDEX IF NOT EXISTS "identitysighting_event_id" ON "identitysighting" ("event_id")'
    )
    migrator.sql(
        'CREATE INDEX IF NOT EXISTS "identitysighting_camera" ON "identitysighting" ("camera")'
    )
    migrator.sql(
        'CREATE INDEX IF NOT EXISTS "identitysighting_timestamp" ON "identitysighting" ("timestamp")'
    )
    # Unique constraint on (identity_id, event_id)
    migrator.sql(
        'CREATE UNIQUE INDEX IF NOT EXISTS "identitysighting_identity_event" ON "identitysighting" ("identity_id", "event_id")'
    )


def rollback(migrator, database, fake=False, **kwargs):
    migrator.sql('DROP TABLE IF EXISTS "identitysighting"')
    migrator.sql('DROP TABLE IF EXISTS "persistentidentity"')

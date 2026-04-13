"""Peewee migrations -- 036_create_telegram_tables.py.

This migration creates tables for Telegram cloud storage integration:
- telegram_sync: Tracks media uploaded to Telegram
- telegram_cache: Tracks local cache metadata for Telegram files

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
    # Create telegram_sync table to track uploaded media
    migrator.sql(
        """
        CREATE TABLE IF NOT EXISTS telegram_sync (
            id VARCHAR(50) NOT NULL,
            media_type VARCHAR(20) NOT NULL,
            telegram_message_id INTEGER NOT NULL,
            telegram_file_id VARCHAR(100) NOT NULL,
            uploaded_at DATETIME NOT NULL,
            file_size INTEGER NOT NULL,
            camera VARCHAR(20) NOT NULL,
            PRIMARY KEY (id, media_type)
        )
        """
    )

    # Create index on camera for efficient queries
    migrator.sql(
        "CREATE INDEX IF NOT EXISTS telegram_sync_camera ON telegram_sync (camera)"
    )

    # Create index on uploaded_at for cleanup queries
    migrator.sql(
        "CREATE INDEX IF NOT EXISTS telegram_sync_uploaded_at ON telegram_sync (uploaded_at)"
    )

    # Create telegram_cache table to track local cache
    migrator.sql(
        """
        CREATE TABLE IF NOT EXISTS telegram_cache (
            telegram_file_id VARCHAR(100) NOT NULL PRIMARY KEY,
            local_path VARCHAR(255) NOT NULL UNIQUE,
            last_accessed DATETIME NOT NULL,
            file_size INTEGER NOT NULL,
            prefetched INTEGER NOT NULL DEFAULT 0
        )
        """
    )

    # Create index on last_accessed for LRU eviction
    migrator.sql(
        "CREATE INDEX IF NOT EXISTS telegram_cache_last_accessed ON telegram_cache (last_accessed)"
    )


def rollback(migrator, database, fake=False, **kwargs):
    migrator.sql("DROP TABLE IF EXISTS telegram_sync")
    migrator.sql("DROP TABLE IF EXISTS telegram_cache")

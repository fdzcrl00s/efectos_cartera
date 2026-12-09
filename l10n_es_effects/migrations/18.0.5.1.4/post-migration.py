"""Normalize effect and portfolio numbers from six to five digits.

The migration removes exactly one leading padding zero from values that are
exactly six numeric characters long and start with zero. It does not change
record IDs, numeric values, accounting moves, or sequence counters.
"""

from psycopg2 import sql


def _table_exists(cr, table):
    cr.execute("SELECT to_regclass(%s)", [table])
    return bool(cr.fetchone()[0])


def _column_exists(cr, table, column):
    cr.execute(
        """SELECT 1
             FROM information_schema.columns
            WHERE table_schema = current_schema()
              AND table_name = %s
              AND column_name = %s""",
        [table, column],
    )
    return bool(cr.fetchone())


def _normalize_column(cr, table, column):
    """Remove one leading zero from six-digit values in an existing column."""
    if not _table_exists(cr, table) or not _column_exists(cr, table, column):
        return
    query = sql.SQL(
        'UPDATE {table} SET {column} = substring({column} FROM 2) '
        'WHERE {column} ~ %s'
    ).format(
        table=sql.Identifier(table),
        column=sql.Identifier(column),
    )
    cr.execute(query, (r'^0[0-9]{5}$',))


def migrate(cr, version):
    if not _table_exists(cr, 'account_effect'):
        return

    # Preserve the old reference only when it was mirroring the effect number.
    if _column_exists(cr, 'account_effect', 'reference'):
        cr.execute("""
            UPDATE account_effect
               SET reference = substring(name FROM 2)
             WHERE name ~ '^0[0-9]{5}$'
               AND reference = name
        """)

    # Effect numbers and their stored numeric ordering key.
    if _column_exists(cr, 'account_effect', 'effect_number_sort'):
        cr.execute("""
            UPDATE account_effect
               SET name = substring(name FROM 2),
                   effect_number_sort = substring(name FROM 2)::integer
             WHERE name ~ '^0[0-9]{5}$'
        """)
    else:
        _normalize_column(cr, 'account_effect', 'name')

    # Portfolio numbers are shared by grouping and remittance records and are
    # copied onto effect rows. Normalize all copies using the same exact rule.
    for table in ('account_effect_group', 'account_effect_remittance', 'account_effect'):
        _normalize_column(cr, table, 'cartera_number')

    # These are stored computed labels. Keep their visible numbers aligned with
    # the normalized source fields because this migration uses SQL directly.
    if _column_exists(cr, 'account_effect_group', 'name'):
        cr.execute(r"""
            UPDATE account_effect_group
               SET name = regexp_replace(name, '0([0-9]{5})$', '\1')
             WHERE name ~ '0[0-9]{5}$'
        """)
    if _column_exists(cr, 'account_effect_remittance', 'name'):
        cr.execute(r"""
            UPDATE account_effect_remittance
               SET name = regexp_replace(name, '0([0-9]{5})$', '\1')
             WHERE name ~ '0[0-9]{5}$'
        """)
    for column in ('display_label', 'display_situation'):
        if _column_exists(cr, 'account_effect', column):
            query = sql.SQL(
                "UPDATE account_effect "
                "SET {column} = regexp_replace({column}, "
                "'0([0-9]{5})([^0-9]|$)', '\\1\\2', 'g') "
                "WHERE {column} ~ %s"
            ).format(column=sql.Identifier(column))
            cr.execute(query, (r'0[0-9]{5}([^0-9]|$)',))

    # New effect and portfolio numbers are generated with five visible digits.
    cr.execute("""
        UPDATE ir_sequence
           SET padding = 5
         WHERE code IN ('account.effect', 'account.effect.cartera')
           AND padding <> 5
    """)

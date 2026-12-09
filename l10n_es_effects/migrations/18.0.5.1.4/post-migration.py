"""Normalize effect and portfolio numbers from six to five digits.

Only values matching ^0[0-9]{5}$ lose exactly their first padding zero.
Record IDs, accounting moves, and sequence counters are preserved. Before
changing data, abort if the normalization would create duplicate effect or
portfolio numbers.
"""

from psycopg2 import sql
from odoo import SUPERUSER_ID, api


_NUMBER_PATTERN = r'^0[0-9]{5}$'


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
    # Compose identifiers separately. Do not pass SQL containing regex
    # quantifiers such as {5} through a formatting operation.
    query = (
        sql.SQL('UPDATE ') + sql.Identifier(table)
        + sql.SQL(' SET ') + sql.Identifier(column)
        + sql.SQL(' = substring(') + sql.Identifier(column)
        + sql.SQL(' FROM 2) WHERE ') + sql.Identifier(column)
        + sql.SQL(' ~ %s')
    )
    cr.execute(query, (_NUMBER_PATTERN,))


def _repair_duplicate_effect_numbers(cr):
    """Keep the oldest duplicate number and allocate fresh global numbers to the rest.

    This repairs legacy duplicates created when older versions maintained a
    separate counter per effect subtype. Allocation goes through the model's
    current sequence method, which locks and aligns the global sequence against
    every number already issued. ORM writes refresh stored computed fields.
    """
    cr.execute("""
        SELECT name
          FROM account_effect
         WHERE name ~ %s
         GROUP BY name
        HAVING COUNT(*) > 1
         ORDER BY name
    """, (_NUMBER_PATTERN,))
    duplicate_names = [row[0] for row in cr.fetchall()]
    if not duplicate_names:
        return

    env = api.Environment(cr, SUPERUSER_ID, {})
    Effect = env['account.effect'].sudo()
    for old_name in duplicate_names:
        duplicates = Effect.search([('name', '=', old_name)], order='id asc')
        # Preserve the number on the oldest record; only later duplicates move.
        for effect in duplicates[1:]:
            new_name = Effect._next_effect_number()
            vals = {'name': new_name}
            # Some invoice-origin effects mirror Nº Efecto in reference.
            # Keep unrelated user references untouched.
            if effect.reference == old_name:
                vals['reference'] = new_name
            effect.write(vals)


def _check_effect_number_collisions(cr):
    cr.execute("""
        WITH candidates AS (
            SELECT id, substring(name FROM 2) AS new_name
              FROM account_effect
             WHERE name ~ '^0[0-9]{5}$'
        ), collisions AS (
            SELECT new_name
              FROM candidates
             GROUP BY new_name
            HAVING COUNT(*) > 1
            UNION
            SELECT c.new_name
              FROM candidates c
              JOIN account_effect other
                ON other.name = c.new_name
               AND other.id <> c.id
               AND other.name !~ '^0[0-9]{5}$'
        )
        SELECT COUNT(*) FROM collisions
    """)
    if cr.fetchone()[0]:
        raise RuntimeError(
            "No se puede normalizar la numeración de efectos: se producirían "
            "colisiones con números existentes. No se ha modificado ningún dato."
        )


def _check_cartera_number_collisions(cr):
    # The portfolio sequence is shared by group and remittance records. Effect
    # rows merely mirror their container's number and are intentionally not
    # treated as independent portfolio records here.
    if not (_table_exists(cr, 'account_effect_group')
            and _table_exists(cr, 'account_effect_remittance')
            and _column_exists(cr, 'account_effect_group', 'cartera_number')
            and _column_exists(cr, 'account_effect_remittance', 'cartera_number')):
        return
    cr.execute("""
        WITH candidates AS (
            SELECT id, substring(cartera_number FROM 2) AS new_number
              FROM account_effect_group
             WHERE cartera_number ~ '^0[0-9]{5}$'
            UNION ALL
            SELECT id, substring(cartera_number FROM 2) AS new_number
              FROM account_effect_remittance
             WHERE cartera_number ~ '^0[0-9]{5}$'
        ), existing AS (
            SELECT cartera_number AS number
              FROM account_effect_group
             WHERE cartera_number !~ '^0[0-9]{5}$'
            UNION ALL
            SELECT cartera_number AS number
              FROM account_effect_remittance
             WHERE cartera_number !~ '^0[0-9]{5}$'
        ), collisions AS (
            SELECT new_number
              FROM candidates
             GROUP BY new_number
            HAVING COUNT(*) > 1
            UNION
            SELECT c.new_number
              FROM candidates c
              JOIN existing e ON e.number = c.new_number
        )
        SELECT COUNT(*) FROM collisions
    """)
    if cr.fetchone()[0]:
        raise RuntimeError(
            "No se puede normalizar la numeración de carteras: se producirían "
            "colisiones entre agrupaciones/remesas. No se ha modificado ningún dato."
        )


def migrate(cr, version):
    if not _table_exists(cr, 'account_effect'):
        return

    # Repair known legacy duplicates before normalization. The oldest record
    # retains its number; later duplicates receive fresh numbers from the global
    # sequence. All operations remain inside Odoo's migration transaction.
    _repair_duplicate_effect_numbers(cr)

    # Check remaining collisions before the bulk normalization.
    _check_effect_number_collisions(cr)
    _check_cartera_number_collisions(cr)

    # Preserve the old reference only when it was mirroring the effect number.
    if _column_exists(cr, 'account_effect', 'reference'):
        cr.execute("""
            UPDATE account_effect
               SET reference = substring(name FROM 2)
             WHERE name ~ '^0[0-9]{5}$'
               AND reference = name
        """)

    # Update the stored numeric ordering key using the old name value.
    if _column_exists(cr, 'account_effect', 'effect_number_sort'):
        cr.execute("""
            UPDATE account_effect
               SET effect_number_sort = substring(name FROM 2)::integer,
                   name = substring(name FROM 2)
             WHERE name ~ '^0[0-9]{5}$'
        """)
    else:
        _normalize_column(cr, 'account_effect', 'name')

    # Portfolio numbers are shared by grouping and remittance records and are
    # copied onto effect rows. Normalize all copies using the same exact rule.
    for table in ('account_effect_group', 'account_effect_remittance', 'account_effect'):
        _normalize_column(cr, table, 'cartera_number')

    # Keep stored computed labels aligned with their normalized source fields.
    for table in ('account_effect_group', 'account_effect_remittance'):
        if _column_exists(cr, table, 'name'):
            query = (
                sql.SQL('UPDATE ') + sql.Identifier(table)
                + sql.SQL(" SET name = regexp_replace(name, '0([0-9]{5})$', '\\1')")
                + sql.SQL(" WHERE name ~ '0[0-9]{5}$'")
            )
            cr.execute(query)

    for column in ('display_label', 'display_situation'):
        if _column_exists(cr, 'account_effect', column):
            query = (
                sql.SQL('UPDATE account_effect SET ') + sql.Identifier(column)
                + sql.SQL(' = regexp_replace(') + sql.Identifier(column)
                + sql.SQL(r", '0([0-9]{5})([^0-9]|$)', '\1\2', 'g') WHERE ")
                + sql.Identifier(column) + sql.SQL(' ~ %s')
            )
            cr.execute(query, (r'0[0-9]{5}([^0-9]|$)',))

    # Change display padding only. Do not reset or advance either counter.
    cr.execute("""
        UPDATE ir_sequence
           SET padding = 5
         WHERE code IN ('account.effect', 'account.effect.cartera')
           AND padding <> 5
    """)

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


def _repair_effect_number_collisions(cr):
    """Resolve every collision caused by converting six-digit numbers.

    A collision can be either two legacy six-digit records that normalize to
    the same five-digit number, or a legacy six-digit record whose normalized
    value is already in use by a five-digit record. Preserve an existing
    five-digit record in preference to a legacy six-digit one. If there is no
    five-digit record, preserve the oldest six-digit record. Allocate a fresh
    global number to every other affected record.
    """
    cr.execute("""
        SELECT id, name
          FROM account_effect
         WHERE name ~ %s OR name ~ %s
         ORDER BY id
    """, (r'^[0-9]{5}$', _NUMBER_PATTERN))
    rows = cr.fetchall()

    # Group by the number each record would have after normalization.
    # The five-digit values are already canonical; six-digit values lose
    # exactly one leading padding zero.
    by_target = {}
    for record_id, current_name in rows:
        if not isinstance(current_name, str):
            continue
        if len(current_name) == 6 and current_name.startswith('0') and current_name.isdigit():
            target = current_name[1:]
            is_legacy_six_digit = True
        elif len(current_name) == 5 and current_name.isdigit():
            target = current_name
            is_legacy_six_digit = False
        else:
            continue
        by_target.setdefault(target, []).append(
            (record_id, current_name, is_legacy_six_digit)
        )

    to_reassign = []
    for target, records in by_target.items():
        legacy = [item for item in records if item[2]]
        canonical = [item for item in records if not item[2]]
        if not legacy:
            continue
        if canonical:
            # Never displace a number that was already five digits.
            to_reassign.extend(legacy)
        elif len(legacy) > 1:
            # No canonical record exists: keep the oldest legacy record.
            to_reassign.extend(legacy[1:])

    if not to_reassign:
        return

    env = api.Environment(cr, SUPERUSER_ID, {})
    Effect = env['account.effect'].sudo()
    for record_id, old_name, _legacy in sorted(to_reassign, key=lambda item: item[0]):
        effect = Effect.browse(record_id).exists()
        if not effect:
            continue
        new_name = Effect._next_effect_number()
        if not new_name or new_name == '/':
            raise RuntimeError(
                'No se ha podido obtener un nuevo número global para el efecto %s.'
                % old_name
            )
        vals = {'name': new_name}
        # Preserve a reference only when it was merely a copy of Nº Efecto.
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
    _repair_effect_number_collisions(cr)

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

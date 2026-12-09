"""Safely normalize effect and portfolio numbers from six to five digits.

Effect numbers are unique across every account.effect row. Legacy duplicates
are repaired deterministically before normalization, without calling the ORM
sequence allocator during migration. Portfolio numbers are shared identifiers:
their copies on effect rows are expected to repeat and are only normalized.
"""

import re

from odoo import SUPERUSER_ID, api


LEGACY_SIX_DIGIT_RE = re.compile(r'^0[0-9]{5}$')
NUMERIC_RE = re.compile(r'^[0-9]+$')


def _table_exists(cr, table):
    cr.execute('SELECT to_regclass(%s)', [table])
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


def _normalized_number(value):
    if isinstance(value, str) and LEGACY_SIX_DIGIT_RE.fullmatch(value):
        return value[1:]
    return value


def _build_effect_number_plan(rows, current_next):
    """Return deterministic renumbering plan and next sequence value.

    rows: iterable of (id, name, reference). A canonical five-digit value wins
    over its six-digit legacy equivalent. Otherwise the lowest record ID wins.
    Any other duplicate numeric name is repaired too.
    """
    numeric_rows = []
    by_target = {}
    max_existing = 0

    for record_id, name, reference in rows:
        if not isinstance(name, str) or not NUMERIC_RE.fullmatch(name):
            continue
        target = _normalized_number(name)
        numeric_value = int(name)
        max_existing = max(max_existing, numeric_value)
        is_legacy = bool(LEGACY_SIX_DIGIT_RE.fullmatch(name))
        item = (record_id, name, reference, target, is_legacy)
        numeric_rows.append(item)
        by_target.setdefault(target, []).append(item)

    to_reassign = []
    for _target, records in by_target.items():
        if len(records) < 2:
            continue
        # Keep an already-five-digit number in preference to a value that
        # changes during normalization; otherwise keep the lowest record ID.
        canonical = [item for item in records if not item[4]]
        keeper = min(canonical or records, key=lambda item: item[0])
        to_reassign.extend(item for item in records if item[0] != keeper[0])

    used = {item[3] for item in numeric_rows}
    next_value = max(int(current_next or 1), max_existing + 1, 1)
    replacements = {}
    for item in sorted(to_reassign, key=lambda row: row[0]):
        while str(next_value).zfill(5) in used:
            next_value += 1
        replacements[item[0]] = str(next_value).zfill(5)
        used.add(replacements[item[0]])
        next_value += 1

    final_names = {}
    for record_id, _name, _reference, target, _legacy in numeric_rows:
        final_names[record_id] = replacements.get(record_id, target)

    # Defensive invariant: the complete resulting numeric namespace is unique.
    resulting = list(final_names.values())
    if len(resulting) != len(set(resulting)):
        raise RuntimeError('La planificación de numeración de efectos no ha conseguido números únicos.')

    return numeric_rows, final_names, next_value


def _repair_and_normalize_effect_numbers(cr):
    if not _table_exists(cr, 'account_effect') or not _column_exists(cr, 'account_effect', 'name'):
        return

    has_reference = _column_exists(cr, 'account_effect', 'reference')
    has_sort = _column_exists(cr, 'account_effect', 'effect_number_sort')
    has_display_reference = _column_exists(cr, 'account_effect', 'display_reference')

    # Lock the global sequence before reading its counter. The migration does
    # not call next_by_id(), avoiding sequence padding/counter races mid-upgrade.
    cr.execute(
        """SELECT id, number_next
             FROM ir_sequence
            WHERE code = %s AND company_id IS NULL
            ORDER BY id
            LIMIT 1
            FOR UPDATE""",
        ('account.effect',),
    )
    sequence = cr.fetchone()
    if not sequence:
        cr.execute(
            """SELECT id, number_next
                 FROM ir_sequence
                WHERE code = %s
                ORDER BY id
                LIMIT 1
                FOR UPDATE""",
            ('account.effect',),
        )
        sequence = cr.fetchone()

    if not sequence:
        raise RuntimeError('No se encuentra la secuencia global Nº Efecto (account.effect).')

    sequence_id, current_next = sequence
    if has_reference:
        cr.execute('SELECT id, name, reference FROM account_effect ORDER BY id')
    else:
        cr.execute('SELECT id, name, NULL::varchar FROM account_effect ORDER BY id')
    rows = cr.fetchall()
    numeric_rows, final_names, next_value = _build_effect_number_plan(rows, current_next)

    # Update only numeric effect names. Record IDs and all accounting links stay
    # untouched. Update the stored numeric sort key in the same statement.
    for record_id, old_name, old_reference, _target, _legacy in numeric_rows:
        new_name = final_names[record_id]
        if new_name == old_name:
            continue
        assignments = ['name = %s']
        params = [new_name]
        if has_sort:
            assignments.append('effect_number_sort = %s')
            params.append(int(new_name))
        if has_reference:
            assignments.append('reference = CASE WHEN reference = %s THEN %s ELSE reference END')
            params.extend([old_name, new_name])
        if has_display_reference:
            assignments.append('display_reference = CASE WHEN display_reference = %s THEN %s ELSE display_reference END')
            params.extend([old_name, new_name])
        params.append(record_id)
        cr.execute(
            'UPDATE account_effect SET ' + ', '.join(assignments) + ' WHERE id = %s',
            params,
        )

    # Normalize remaining legacy six-digit effect numbers and their sort key.
    cr.execute(
        """UPDATE account_effect
              SET name = substring(name FROM 2),
                  effect_number_sort = substring(name FROM 2)::integer
            WHERE name ~ %s""" if has_sort else
        "UPDATE account_effect SET name = substring(name FROM 2) WHERE name ~ %s",
        (r'^0[0-9]{5}$',),
    )


    # The next allocation must be beyond every old or newly assigned number.
    cr.execute(
        """UPDATE ir_sequence
              SET number_next = GREATEST(number_next, %s),
                  padding = 5
            WHERE id = %s""",
        (next_value, sequence_id),
    )

    # Check all numeric names, not merely names that matched the old pattern.
    cr.execute(
        """SELECT name
             FROM account_effect
            WHERE name ~ '^[0-9]+$'
            GROUP BY name
           HAVING COUNT(*) > 1
            LIMIT 1"""
    )
    duplicate = cr.fetchone()
    if duplicate:
        raise RuntimeError(
            'No se ha podido garantizar la unicidad del Nº Efecto. '
            'Se ha detectado el número duplicado %s.' % duplicate[0]
        )


def _normalize_column(cr, table, column):
    if not _table_exists(cr, table) or not _column_exists(cr, table, column):
        return
    # Table/column names are fixed constants from this migration, not user input.
    cr.execute(
        'UPDATE "%s" SET "%s" = substring("%s" FROM 2) WHERE "%s" ~ %%s'
        % (table, column, column, column),
        (r'^0[0-9]{5}$',),
    )


def _normalize_portfolio_numbers(cr):
    # cartera_number is a container identifier copied to every member effect.
    # Repetition in account_effect is intentional; never perform uniqueness
    # checks or allocate replacement numbers for those copies.
    for table in ('account_effect_group', 'account_effect_remittance', 'account_effect'):
        _normalize_column(cr, table, 'cartera_number')

    # Keep the shared cartera sequence at five-digit display padding and ensure
    # its next value is beyond every real group/remittance portfolio number.
    cr.execute("""
        SELECT COALESCE(MAX(number_value), 0) + 1
          FROM (
                SELECT cartera_number::bigint AS number_value
                  FROM account_effect_group
                 WHERE cartera_number ~ '^[0-9]+$'
                UNION ALL
                SELECT cartera_number::bigint AS number_value
                  FROM account_effect_remittance
                 WHERE cartera_number ~ '^[0-9]+$'
          ) AS portfolio_numbers
    """)
    minimum_next = cr.fetchone()[0]
    cr.execute(
        """UPDATE ir_sequence
              SET number_next = GREATEST(number_next, %s),
                  padding = 5
            WHERE code = 'account.effect.cartera'""",
        (minimum_next,),
    )


def _refresh_stored_labels(cr):
    """Recompute stored labels from their authoritative number fields."""
    env = api.Environment(cr, SUPERUSER_ID, {})

    groups = env['account.effect.group'].sudo().search([])
    if groups:
        groups.invalidate_recordset(['cartera_number', 'name'])
        groups._compute_name()

    remittances = env['account.effect.remittance'].sudo().search([])
    if remittances:
        remittances.invalidate_recordset(['cartera_number', 'name'])
        remittances._compute_name()

    effects = env['account.effect'].sudo().search([])
    if effects:
        effects.invalidate_recordset([
            'name', 'reference', 'cartera_number', 'effect_number_sort',
            'display_label', 'display_reference', 'display_situation',
        ])
        effects._compute_effect_number_sort()
        effects._compute_display_labels()

    env.flush_all()


def migrate(cr, version):
    if not _table_exists(cr, 'account_effect'):
        return

    _repair_and_normalize_effect_numbers(cr)
    _normalize_portfolio_numbers(cr)
    _refresh_stored_labels(cr)

"""Normalize effect numbers to five visible digits without renumbering them.

Only values that are exactly six digits and start with one padding zero are
changed (for example 000123 -> 00123). The numeric value and record IDs remain
unchanged. If stripping the zero would collide with another existing name, the
migration aborts before updating any effect.
"""


def migrate(cr, version):
    cr.execute("SELECT to_regclass('account_effect')")
    if not cr.fetchone()[0]:
        return

    cr.execute("""
        WITH candidates AS (
            SELECT id, name, substring(name FROM 2) AS new_name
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
    collisions = cr.fetchone()[0]
    if collisions:
        raise RuntimeError(
            "No se puede normalizar la numeración de efectos: "
            "se producirían colisiones. No se ha modificado ningún efecto."
        )

    cr.execute("""
        UPDATE account_effect
           SET reference = CASE WHEN reference = name
                                THEN substring(name FROM 2)
                                ELSE reference END,
               name = substring(name FROM 2)
         WHERE name ~ '^0[0-9]{5}$'
    """)

    # Keep the stored numeric sort key aligned with the normalized names.
    cr.execute("""
        SELECT 1 FROM information_schema.columns
         WHERE table_name = 'account_effect' AND column_name = 'effect_number_sort'
    """)
    if cr.fetchone():
        cr.execute("""
            UPDATE account_effect
               SET effect_number_sort = CASE
                   WHEN name ~ '^[0-9]+$' THEN name::bigint
                   ELSE 0
               END
        """)

    # The sequence's next numeric value is preserved; only its display padding changes.
    cr.execute("""
        UPDATE ir_sequence
           SET padding = 5
         WHERE code = 'account.effect'
           AND (company_id IS NULL OR company_id = 0)
    """)

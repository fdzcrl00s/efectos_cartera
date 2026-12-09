# -*- coding: utf-8 -*-
"""Refresh legacy cartera projections after the total-allocation fix.

The totals are computed from current real effects and posted operation history.
The synthetic container effects store a projection of those totals, so old
records must be synchronized once during upgrade as well as on future writes.
No posted accounting move or payment is modified by this migration.
"""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})

    remittances = env['account.effect.remittance'].with_context(active_test=False).search([])
    for remittance in remittances:
        remittance.invalidate_recordset([
            'effect_ids', 'amount_total', 'amount_paid', 'amount_pending', 'effect_count',
        ])
        remittance._compute_totals()
        remittance._sync_container_effect()

    groups = env['account.effect.group'].with_context(active_test=False).search([])
    for group in groups:
        group.invalidate_recordset([
            'effect_ids', 'amount_total', 'amount_pending', 'effect_count',
        ])
        group._compute_totals()
        group._sync_container_effect()


from datetime import date, timedelta
from odoo import api, fields, models, _
from odoo.exceptions import UserError


def _default_cartera_bank_journal(env, company=None):
    company = company or env.company
    journals = env['account.journal'].search([
        ('company_id', '=', company.id),
        ('type', '=', 'bank'),
        ('default_account_id', '!=', False),
    ], order='sequence, id')
    return journals[:1].id


def _default_company_partner_bank(env, company=None):
    """Return the first bank account owned by the Odoo company partner."""
    company = company or env.company
    if not company.partner_id:
        return False
    bank = env['res.partner.bank'].search(
        [('partner_id', '=', company.partner_id.id)], order='id', limit=1
    )
    return bank.id or False


class AccountEffectRemittance(models.Model):
    _name = 'account.effect.remittance'
    _description = 'Remesa de efectos'
    _order = 'date desc, id desc'

    name = fields.Char(string='Nombre', compute='_compute_name', store=True)
    cartera_number = fields.Char(string='Nº Cartera', required=True, readonly=True, copy=False)
    company_id = fields.Many2one('res.company', string='Empresa', required=True, readonly=True, default=lambda self: self.env.company)
    company_partner_id = fields.Many2one('res.partner', related='company_id.partner_id', readonly=True)
    company_type = fields.Selection(
        [('customer', 'Cliente'), ('supplier', 'Proveedor')],
        string='Tipo'
    )
    currency_id = fields.Many2one('res.currency', string='Moneda', readonly=True, default=lambda self: self.env.company.currency_id)
    date = fields.Date(string='Fecha', required=True, default=fields.Date.context_today)
    effect_ids = fields.One2many('account.effect', 'remittance_id', string='Efectos')
    effect_count = fields.Integer(compute='_compute_totals', string='Nº efectos')
    amount_total = fields.Monetary(compute='_compute_totals', string='Total', currency_field='currency_id')
    amount_paid = fields.Monetary(compute='_compute_totals', string='Saldado', currency_field='currency_id')
    amount_pending = fields.Monetary(compute='_compute_totals', string='Pendiente', currency_field='currency_id')
    state = fields.Selection(
        [('draft', 'Pendiente'), ('partial', 'Saldada parcialmente'),
         ('paid', 'Saldada'), ('cancelled', 'Cancelada')],
        string='Estado', default='draft', required=True
    )
    bank_journal_id = fields.Many2one(
        'account.journal', string='Banco', domain="[('type', '=', 'bank')]",
        default=lambda self: _default_cartera_bank_journal(self.env),
    )
    initial_move_id = fields.Many2one(
        'account.move', string='Asiento inicial de remesa', readonly=True,
        copy=False, ondelete='restrict',
    )
    partner_bank_id = fields.Many2one(
        'res.partner.bank', string='Cuenta bancaria',
        domain="[('partner_id', '=', company_partner_id)]",
        default=lambda self: _default_company_partner_bank(self.env),
    )
    payment_direction = fields.Selection([('receive', 'Recibir dinero'), ('send', 'Enviar dinero')],
                                         string='Tipo de pago')
    due_date = fields.Date(string='Vencimiento')
    reference = fields.Char(string='Circular / Concepto')
    notes = fields.Text(string='Notas')
    paid_date = fields.Date(string='Fecha de saldado', readonly=True, copy=False)
    container_effect_id = fields.Many2one('account.effect', string='Efecto de cartera', readonly=True, copy=False, ondelete='set null')
    portfolio_effect_ids = fields.One2many('account.effect', 'container_remittance_id', string='Efectos de la misma Cartera', )
    payment_history_ids = fields.One2many('account.effect.container.payment.history', 'remittance_id', string='Histórico Pagos', readonly=True)
    has_active_payments = fields.Boolean(string='Tiene pagos activos', compute='_compute_has_active_payments', store=False)
    has_returnable_effects = fields.Boolean(string='Tiene efectos saldados para devolver', compute='_compute_has_returnable_effects', store=False)
    has_valid_initial_move = fields.Boolean(string='Asiento inicial válido', compute='_compute_has_valid_initial_move', store=False)

    @api.constrains('company_id', 'partner_bank_id')
    def _check_company_partner_bank(self):
        for remittance in self:
            if remittance.partner_bank_id and remittance.partner_bank_id.partner_id != remittance.company_id.partner_id:
                raise UserError(_('La cuenta bancaria de una remesa debe pertenecer a la empresa propia configurada en Odoo.'))

    @api.depends('cartera_number')
    def _compute_name(self):
        for record in self:
            record.name = _('Remesa nº %s') % record.cartera_number

    def _assign_cartera_number(self):
        for remittance in self:
            if not remittance.cartera_number or remittance.cartera_number == '/':
                number = self.env['account.effect']._next_cartera_number()
                remittance.with_context(cartera_skip_container_sync=True).write({'cartera_number': number})
        return True

    def _ensure_journal_entry_number_sequence(self, journal):
        """Reuse the company's configured shared OCA entry sequence.

        Some OCA versions do not expose a journal recompute method. If the
        selected bank/cash journal has an empty sequence while the company's
        other journals already use the shared sequence, copy that exact
        sequence onto this journal before posting the remittance entry.
        """
        journal.ensure_one()
        if 'entry_number_sequence_id' not in journal._fields:
            return True  # Optional OCA addon is not installed.

        # Work with elevated access only for this technical configuration field:
        # ordinary accountants may post payments but cannot edit journal setup.
        journal = journal.sudo().with_company(journal.company_id)
        sequence = journal.entry_number_sequence_id
        if not sequence:
            configured_journals = self.env['account.journal'].sudo().with_company(
                journal.company_id
            ).search([
                ('company_id', '=', journal.company_id.id),
                ('id', '!=', journal.id),
                ('entry_number_sequence_id', '!=', False),
            ], order='sequence, id', limit=1)
            sequence = configured_journals[:1].entry_number_sequence_id
            if sequence:
                # Reuse the exact sequence already used by other journals of
                # the same company; do not create a separate journal sequence.
                journal.write({'entry_number_sequence_id': sequence.id})
                journal.flush_recordset(['entry_number_sequence_id'])
                journal.invalidate_recordset(['entry_number_sequence_id'])
                sequence = journal.entry_number_sequence_id

        if not sequence:
            # OCA's standard compute method retrieves or creates the shared
            # default sequence (code account_journal_general_sequence.default)
            # once per company. Calling it on the selected journal gives the
            # payment journal the same default used by invoice journals.
            compute_default = getattr(journal, '_compute_entry_number_sequence', None)
            if compute_default:
                compute_default()
                journal.flush_recordset(['entry_number_sequence_id'])
                journal.invalidate_recordset(['entry_number_sequence_id'])
                sequence = journal.entry_number_sequence_id

        if not sequence:
            raise UserError(_(
                'No se ha podido recuperar la secuencia de numeración de asientos '
                'para el diario "%s". No se ha creado ni contabilizado la remesa. '
                'Comprueba que otro diario de la empresa tenga configurado '
                '"Account entry number sequence".'
            ) % journal.display_name)

        if sequence.company_id and sequence.company_id != journal.company_id:
            raise UserError(_(
                'La secuencia compartida del diario "%s" pertenece a otra empresa (%s).'
            ) % (journal.display_name, sequence.company_id.display_name))
        return True

    def _initial_move_is_valid(self):
        """Validate the remittance transfer entry by matching each effect's source/target legs.

        A grouped effect can enter a remittance with a residual lower than its
        original face value. Comparing the move to amount_total would then
        incorrectly hide settlement controls even though the transfer is sound.
        """
        self.ensure_one()
        move = self.initial_move_id
        effects = self.effect_ids.filtered(lambda effect: not effect.is_container and not effect.is_portfolio_effect)
        if not move or move.state != 'posted' or not effects:
            return False
        lines = move.line_ids.filtered(lambda line: line.effect_remittance_effect_id)
        # Aggregate both legs in one pass. The former implementation filtered
        # the complete move lines twice for every effect (O(effects × lines)),
        # which became a major form-opening and settlement bottleneck.
        source_totals = {}
        target_totals = {}
        source_ids = set()
        target_ids = set()
        for line in lines:
            effect_id = line.effect_remittance_effect_id.id
            if line.effect_remittance_line_type == 'source':
                source_ids.add(effect_id)
                source_totals[effect_id] = source_totals.get(effect_id, 0.0) + abs(line.amount_currency)
            elif line.effect_remittance_line_type == 'target':
                target_ids.add(effect_id)
                target_totals[effect_id] = target_totals.get(effect_id, 0.0) + abs(line.amount_currency)
        expected_ids = set(effects.ids)
        if target_ids != expected_ids or source_ids != expected_ids:
            return False
        for effect in effects:
            source_total = source_totals.get(effect.id, 0.0)
            target_total = target_totals.get(effect.id, 0.0)
            if effect.currency_id.compare_amounts(source_total, target_total) != 0:
                return False
            if effect.currency_id.is_zero(target_total):
                return False
        company_balance = sum(move.line_ids.mapped('debit')) - sum(move.line_ids.mapped('credit'))
        return self.company_id.currency_id.is_zero(company_balance)

    @api.depends('initial_move_id.state', 'effect_ids.amount', 'effect_ids.state', 'amount_total')
    def _compute_has_valid_initial_move(self):
        for remittance in self:
            remittance.has_valid_initial_move = remittance._initial_move_is_valid()

    def _effect_returnable_amount(self, effect):
        """Return the amount of this effect paid through this remittance and not returned yet."""
        self.ensure_one()
        lines = self.env['account.effect.container.payment.line'].search([
            ('effect_id', '=', effect.id),
            ('history_id.remittance_id', '=', self.id),
        ])
        paid = sum(lines.filtered(lambda line: line.history_id.type == 'paid').mapped('amount'))
        returned = sum(lines.filtered(lambda line: line.history_id.type == 'returned').mapped('amount'))
        available = effect.currency_id.round(paid - returned)
        if effect.currency_id.is_zero(available) and effect.state == 'paid':
            # Compatibility with settled effects created before per-effect
            # allocation lines were introduced.
            legacy_paid = self.payment_history_ids.filtered(
                lambda history: history.type == 'paid' and effect in history.effect_ids
                and not history.allocation_line_ids
            )
            if legacy_paid:
                available = abs(effect.amount)
        return max(0.0, available)

    @api.depends(
        'effect_ids.state', 'effect_ids.active', 'effect_ids.amount', 'effect_ids.is_container',
        'payment_history_ids.type', 'payment_history_ids.effect_ids',
        'payment_history_ids.move_id.state',
        'payment_history_ids.allocation_line_ids.amount',
        'payment_history_ids.allocation_line_ids.effect_id',
        'payment_history_ids.allocation_line_ids.history_id.type',
    )
    def _compute_has_returnable_effects(self):
        Allocation = self.env['account.effect.container.payment.line']
        History = self.env['account.effect.container.payment.history']
        for record in self:
            effects = record.effect_ids.filtered(lambda item: not item.is_container)
            if not effects:
                record.has_returnable_effects = False
                continue

            # Fetch all allocations for this remittance in one query instead of
            # issuing one search per effect while opening the remittance form.
            allocations = Allocation.search([
                ('effect_id', 'in', effects.ids),
                ('history_id.remittance_id', '=', record.id),
                ('history_id.type', 'in', ('paid', 'returned')),
            ])
            paid_by_effect = {}
            returned_by_effect = {}
            for line in allocations:
                target = paid_by_effect if line.history_id.type == 'paid' else returned_by_effect
                target[line.effect_id.id] = target.get(line.effect_id.id, 0.0) + line.amount

            # Legacy histories have no allocation rows. Preserve the previous
            # compatibility rule, but resolve those effects in one query.
            legacy_paid = History.search([
                ('remittance_id', '=', record.id),
                ('type', '=', 'paid'),
                ('allocation_line_ids', '=', False),
                ('effect_ids', 'in', effects.ids),
            ])
            legacy_effect_ids = set(legacy_paid.mapped('effect_ids').ids)

            has_returnable = False
            for effect in effects:
                available = effect.currency_id.round(
                    paid_by_effect.get(effect.id, 0.0)
                    - returned_by_effect.get(effect.id, 0.0)
                )
                if effect.currency_id.is_zero(available) and effect.state == 'paid' and effect.id in legacy_effect_ids:
                    available = abs(effect.amount)
                if effect.currency_id.compare_amounts(available, 0.0) > 0:
                    has_returnable = True
                    break
            record.has_returnable_effects = has_returnable

    @api.depends(
        'payment_history_ids.payment_id.state', 'payment_history_ids.payment_ids.state',
        'payment_history_ids.move_id.state', 'payment_history_ids.type',
        'effect_ids.payment_id.state', 'effect_ids.payment_id.move_id.state',
        'effect_ids.payment_id.cartera_container_history_id',
        'effect_ids.payment_id.cartera_consolidated',
    )
    def _compute_has_active_payments(self):
        for record in self:
            record.has_active_payments = record._has_active_payments()

    @api.depends(
        'effect_ids.amount', 'effect_ids.active', 'effect_ids.is_container',
        'effect_ids.is_portfolio_effect', 'effect_ids.state', 'effect_ids.currency_id',
        'payment_history_ids.type', 'payment_history_ids.move_id.state',
        'payment_history_ids.allocation_line_ids.amount',
        'payment_history_ids.allocation_line_ids.effect_id',
    )
    def _compute_totals(self):
        for record in self:
            # Only active, real effects currently attached to this remittance
            # contribute to its totals. Container/portfolio projections and
            # archived effects must never leave a residual amount behind.
            effects = record.effect_ids.filtered(
                lambda effect: effect.active and not effect.is_container
                and not effect.is_portfolio_effect
            )
            record.effect_count = len(effects)
            total = sum(abs(effect.amount) for effect in effects)

            # The operational definition is Total - net settled. Return
            # allocations reopen the corresponding principal; cancelled
            # histories are excluded entirely. This is intentionally based on
            # per-effect allocations, not stale stored container balances.
            allocations = record.payment_history_ids.filtered(
                lambda history: history.type in ('paid', 'returned')
                and history.move_id and history.move_id.state == 'posted'
            ).mapped('allocation_line_ids').filtered(lambda line: line.effect_id in effects)
            paid = sum(
                line.amount for line in allocations
                if line.history_id.type == 'paid'
            )
            returned = sum(
                line.amount for line in allocations
                if line.history_id.type == 'returned'
            )
            # Compatibility with legacy operations that predate allocation
            # lines: their history amount is already the operation total.
            legacy = record.payment_history_ids.filtered(
                lambda history: history.type in ('paid', 'returned')
                and history.move_id and history.move_id.state == 'posted'
                and not history.allocation_line_ids
            )
            for history in legacy:
                # Older histories have no per-effect allocation. Attribute
                # their total proportionally only to effects that still belong
                # to this remittance; removing an effect must remove its share
                # from both total and settled amounts.
                historical_effects = history.effect_ids.filtered(
                    lambda effect: not effect.is_container and not effect.is_portfolio_effect
                )
                historical_total = sum(abs(effect.amount) for effect in historical_effects)
                current_total = sum(
                    abs(effect.amount) for effect in (historical_effects & effects)
                )
                if not historical_total or not current_total:
                    continue
                attributed = min(
                    history.amount,
                    history.amount * current_total / historical_total,
                )
                if history.type == 'paid':
                    paid += attributed
                else:
                    returned += attributed
            pending = total - paid + returned
            record.amount_total = total
            record.amount_pending = max(0.0, min(total, record.currency_id.round(pending)))
            record.amount_paid = record.currency_id.round(total - record.amount_pending)

    @api.model_create_multi
    def create(self, vals_list):
        # A remittance belongs to the active Odoo company. It is a bank batch,
        # not a single customer/supplier operation. Keep the original creation
        # lifecycle (number, projection and initial entry) in this same method.
        active_company_id = self.env.company.id
        for vals in vals_list:
            vals['company_id'] = active_company_id
            vals.pop('partner_id', None)
            if not vals.get('cartera_number'):
                vals['cartera_number'] = '/'
        records = super().create(vals_list)
        for record in records:
            # A remittance is a cartera in its own right and gets its number
            # immediately, even when it is created before adding any effects.
            record._assign_cartera_number()
            record._sync_container_effect()
        if any('effect_ids' in vals for vals in vals_list):
            records._ensure_initial_move()
        return records

    def write(self, vals):
        vals = dict(vals)
        # Enforce the user-facing edit contract at model level as well as in
        # the form. Internal accounting lifecycle writes remain unaffected.
        if self.env.context.get('cartera_edit_mode'):
            allowed_by_state = {
                'draft': {'bank_journal_id', 'due_date', 'reference'},
                'partial': {'bank_journal_id', 'due_date', 'reference'},
                'paid': set(),
                'cancelled': set(),
            }
            for remittance in self:
                allowed = allowed_by_state.get(remittance.state, set())
                forbidden = set(vals) - allowed
                if forbidden:
                    raise UserError(_(
                        'En una remesa %s solo se pueden modificar: Banco, Fecha de vencimiento y Circular.'
                    ) % dict(self._fields['state'].selection).get(remittance.state, remittance.state))
                if remittance.state == 'paid':
                    raise UserError(_('Una remesa totalmente saldada no se puede editar.'))
                if remittance.state == 'cancelled':
                    raise UserError(_('Una remesa cancelada no se puede editar.'))
        # Serialize every structural remittance update before touching its row.
        # The lock is transaction-scoped and re-entrant for nested calls from
        # add/remove/settlement actions.
        if not self.env.context.get('cartera_skip_remittance_lock'):
            for remittance in self.sorted('id'):
                self.env.cr.execute(
                    "SELECT pg_advisory_xact_lock(hashtext(%s), %s)",
                    ('l10n_es_effects.remittance', remittance.id),
                )
        if 'company_id' in vals and any(record.company_id.id != self.env.company.id for record in self):
            raise UserError(_('La compañía de una remesa no se puede modificar.'))
        if 'company_id' in vals and vals['company_id'] != self.env.company.id:
            raise UserError(_('La compañía de la remesa debe ser la compañía activa.'))
        vals.pop('partner_id', None)
        result = super().write(vals)
        if not self.env.context.get('cartera_skip_container_sync'):
            for remittance in self:
                # Reference/company type are metadata: synchronise the
                # projection, but never rebuild/post/reconcile the opening
                # transfer merely because one of these labels changed.
                if 'reference' in vals and remittance.initial_move_id and remittance.initial_move_id.state == 'posted':
                    remittance.initial_move_id.write({
                        'ref': _('Remesa nº %s') % remittance.cartera_number
                        + ((' · ' + remittance.reference) if remittance.reference else '')
                    })
                sync_fields = {'reference', 'due_date', 'bank_journal_id', 'partner_bank_id',
                               'company_type', 'date', 'effect_ids'}
                if set(vals) == {'reference'}:
                    # Circular/concept is descriptive metadata. Updating it
                    # must not recompute totals or rescan all effects/payments.
                    if remittance.container_effect_id:
                        remittance.container_effect_id.with_context(
                            cartera_sync_container=True
                        ).write({'reference': vals['reference']})
                elif sync_fields.intersection(vals):
                    remittance._compute_totals()
                    remittance._sync_container_effect()
                rebuild_fields = {'due_date', 'bank_journal_id', 'date', 'effect_ids'}
                if (rebuild_fields.intersection(vals)
                        and remittance.state == 'draft'
                        and not self.env.context.get('cartera_defer_initial_move')):
                    remittance._ensure_initial_move()
        return result

    def _sync_container_effect(self):
        self.ensure_one()
        real_effects = self.effect_ids.filtered(lambda item: not item.is_container)
        directions = set(real_effects.mapped('payment_direction'))
        if len(directions) > 1:
            raise UserError(_('No se pueden incluir en una misma remesa efectos que impliquen cobros y pagos en direcciones distintas.'))
        if directions and self.payment_direction != next(iter(directions)):
            self.with_context(cartera_skip_container_sync=True).write({'payment_direction': next(iter(directions))})
        if not self.company_type and real_effects:
            company_types = set(real_effects.mapped('company_type'))
            if len(company_types) == 1:
                self.company_type = next(iter(company_types))
        effect = self.container_effect_id
        if not effect:
            effect = self.env['account.effect'].search([
                ('effect_type', '=', 'remittance'),
                ('remittance_id', '=', self.id),
            ], limit=1)
            if effect:
                self.container_effect_id = effect.id
        state = 'paid' if self.state == 'paid' else ('returned' if self.state == 'cancelled' else 'pending')
        linked_payment_effects = real_effects.filtered(lambda item: item.payment_id)
        vals = {
            'company_id': self.company_id.id,
            'company_type': self.company_type or 'customer',
            'partner_id': False,
            'due_date': self.due_date or self.date or fields.Date.context_today(self),
            'reference': self.reference or False,
            'bank_journal_id': self.bank_journal_id.id if self.bank_journal_id else False,
            'partner_bank_id': self.partner_bank_id.id if self.partner_bank_id else False,
            'amount': self.amount_total if self.payment_direction == 'receive' else -self.amount_total,
            'currency_id': self.currency_id.id,
            'payment_direction': self.payment_direction or ('receive' if self.company_type == 'customer' else 'send'),
            'effect_type': 'remittance',
            'is_container': True,
            'container_remittance_id': self.id,
            'state': state,
            'paid_date': self.paid_date,
            'cartera_number': self.cartera_number,
            'active': True,
            'is_portfolio_effect': False,
            'payment_id': linked_payment_effects.sorted(
                key=lambda item: (item.paid_date or date.min, item.id), reverse=True
            )[:1].payment_id.id if linked_payment_effects else False,
        }
        if effect:
            effect.with_context(cartera_sync_container=True).write(dict(vals, group_id=False, remittance_id=False))
        else:
            effect = self.env['account.effect'].create(vals)
            self.container_effect_id = effect.id
        return effect

    def _update_payment_state_from_effects(self, payment_date=False):
        self.ensure_one()
        effects = self.effect_ids.filtered(lambda e: not e.is_container)
        payment_date = payment_date or fields.Date.context_today(self)
        self._compute_totals()
        if not effects:
            self.write({'state': 'draft', 'paid_date': False})
        elif self.currency_id.is_zero(self.amount_pending):
            self.write({'state': 'paid', 'paid_date': payment_date})
        elif self.currency_id.compare_amounts(self.amount_pending, self.amount_total) < 0:
            self.write({'state': 'partial', 'paid_date': payment_date})
        else:
            self.write({'state': 'draft', 'paid_date': False})
        groups = effects.mapped('group_id')
        for group in groups:
            group._update_payment_state_from_effects(payment_date)
        self._compute_totals()
        self._sync_container_effect()
        return True

    def _payment_register_action(self, effects, title):
        effects = effects.filtered(lambda e: e.active and not e.is_container and e.state in ('pending', 'grouped', 'remitted'))
        effects = effects.filtered(lambda e: not e.currency_id.is_zero(e.amount_pending))
        if not effects:
            raise UserError(_('No hay efectos con saldo pendiente en esta remesa.'))
        directions = set(effects.mapped('payment_direction'))
        if len(directions) != 1:
            raise UserError(_('No se pueden saldar en una misma remesa efectos que impliquen cobros y pagos en direcciones distintas.'))
        currencies = effects.mapped('currency_id')
        if len(currencies) > 1:
            raise UserError(_('No se pueden saldar efectos de distintas monedas en una misma remesa.'))
        if self.state == 'draft' and (
            not self.initial_move_id
            or self.initial_move_id.state != 'posted'
            or not self._initial_move_is_valid()
        ):
            self._ensure_initial_move()
        accounting_lines = self.env['account.move.line']
        if not self._initial_move_is_valid():
            raise UserError(_('No se puede saldar: el asiento inicial de la remesa debe estar publicado y cuadrado con el importe de los efectos.'))
        if self.initial_move_id and self.initial_move_id.state == 'posted':
            accounting_lines |= self.initial_move_id.line_ids.filtered(
                lambda line: line.effect_remittance_line_type == 'target'
                and line.effect_remittance_effect_id in effects
                and not line.reconciled
            )
        if not self.initial_move_id:
            for effect in effects:
                if effect.group_id and effect.group_id.grouping_move_id:
                    grouping = effect.group_id
                    accounting_lines |= grouping._get_grouping_lines().filtered(
                        lambda line: line.account_id == grouping.grouping_account_id
                        and line.partner_id == grouping.partner_id
                        and not line.reconciled
                    )
                else:
                    root = effect.portfolio_chain_id or effect
                    if root.move_line_id and not root.move_line_id.reconciled:
                        accounting_lines |= root.move_line_id
        if not accounting_lines:
            raise UserError(_('No hay apuntes contables abiertos para liquidar los efectos seleccionados.'))
        return {
            'name': title,
            'type': 'ir.actions.act_window',
            'res_model': 'account.payment.register',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'active_model': 'account.move.line',
                'active_ids': accounting_lines.ids,
                'remittance_id': self.id,
                'cartera_effect_ids': effects.ids,
                'cartera_amount_editable': False,
                'cartera_use_journal_liquidity_account': True,
            },
        }

    def _ensure_initial_move(self):
        """Create or refresh the single opening transfer entry for a draft remittance.

        The entry moves each selected effect from its original receivable/payable
        line (or grouping balance) to a remittance-specific open line. When the
        selection changes, the same move is rebuilt after releasing its prior
        reconciliations; no second opening entry is accumulated.
        """
        Move = self.env['account.move']
        MoveLine = self.env['account.move.line']
        for remittance in self.sorted('id'):
            # Serialize rebuilds of the same remittance. This protects the
            # opening move and source effects from overlapping add/remove actions.
            self.env.cr.execute(
                "SELECT pg_advisory_xact_lock(hashtext(%s), %s)",
                ('l10n_es_effects.remittance', remittance.id),
            )
            company_currency = remittance.company_id.currency_id
            if remittance.state != 'draft':
                continue
            effects = remittance.effect_ids.filtered(
                lambda effect: not effect.is_container and not effect.is_portfolio_effect
                and effect.state in ('pending', 'grouped', 'remitted')
            ).sorted(key=lambda item: (item.due_date or fields.Date.today(), item.id))
            if not effects:
                # A draft remittance may become empty after an effect is removed.
                # Release the original source reconciliations and cancel the
                # now obsolete opening entry instead of leaving it posted.
                empty_move = remittance.initial_move_id
                if empty_move and empty_move.state == 'posted':
                    source_transfers = empty_move.line_ids.filtered(
                        lambda line: line.effect_remittance_line_type == 'source'
                    )
                    if source_transfers.filtered('reconciled'):
                        source_transfers.remove_move_reconcile()
                    empty_move.button_draft()
                elif empty_move and empty_move.state == 'cancel':
                    empty_move.button_draft()
                if empty_move and empty_move.state == 'draft':
                    empty_move.button_cancel()
                continue

            remittance._assign_cartera_number()
            journal = remittance.bank_journal_id
            if not journal:
                candidates = self.env['account.journal'].search([
                    ('company_id', '=', remittance.company_id.id),
                    ('type', 'in', ('bank', 'cash')),
                    ('default_account_id', '!=', False),
                ], order='sequence, id')
                journal = candidates[:1]
                if journal:
                    remittance.with_context(cartera_skip_container_sync=True).write({'bank_journal_id': journal.id})
            if not journal or journal.company_id != remittance.company_id or journal.type not in ('bank', 'cash') or not journal.default_account_id:
                raise UserError(_('Selecciona un diario bancario o de caja con cuenta de liquidez para la remesa.'))

            # The optional OCA general-sequence addon expects every journal to
            # have an entry-number sequence. Repair the missing default before
            # the opening remittance move is created/posted.
            remittance._ensure_journal_entry_number_sequence(journal)

            move = remittance.initial_move_id
            # A draft remittance has no payment history. Rebuilding the same move
            # is safe after undoing only the reconciliations created by its source lines.
            if move and move.state == 'posted':
                source_transfers = move.line_ids.filtered(
                    lambda line: line.effect_remittance_line_type == 'source'
                )
                if source_transfers.filtered('reconciled'):
                    source_transfers.remove_move_reconcile()
                move.button_draft()
            elif move and move.state == 'cancel':
                # Reuse a previously cancelled opening entry if effects are added
                # again while the remittance is still unpaid.
                move.button_draft()

            # Track how much of each open source line has already been allocated
            # in this rebuild. Several effects may share one grouping balance.
            line_values = []
            origin_line_ids = set()
            capacity = {}
            # Reuse the grouping balance lines during this rebuild. A remittance
            # can contain many effects from the same grouping; searching the
            # identical lines once per effect was an avoidable N+1 query pattern.
            grouping_lines_cache = {}
            for effect in effects:
                root = effect.portfolio_chain_id or effect
                origin = root.move_line_id
                if effect.group_id and effect.group_id.grouping_move_id and effect.group_id.grouping_move_id.state == 'posted':
                    grouping = effect.group_id
                    if not grouping.grouping_account_id or not grouping.partner_id:
                        raise UserError(_('La agrupación %s necesita una cuenta y un cliente/proveedor de destino antes de remesarse.') % grouping.display_name)
                    if grouping.id not in grouping_lines_cache:
                        grouping_lines_cache[grouping.id] = grouping._get_grouping_lines()
                    candidates = grouping_lines_cache[grouping.id].filtered(
                        lambda line: line.account_id == grouping.grouping_account_id
                        and line.partner_id == grouping.partner_id
                        and line.currency_id == effect.currency_id
                        and not line.reconciled
                    )
                else:
                    candidates = origin.filtered(lambda line: not line.reconciled) if origin else MoveLine

                pending = effect._cartera_pending_amount()
                if not candidates and not (effect.group_id and effect.group_id.grouping_move_id and effect.group_id.grouping_move_id.state == 'posted'):
                    if not origin and not effect.move_id and effect.manual_account_id:
                        raise UserError(_(
                            'El efecto manual %s debe incorporarse primero a una agrupación para poder remesarse. '
                            'La agrupación generará el traspaso contable desde su cuenta destino.'
                        ) % effect.display_name)
                if effect.currency_id.is_zero(pending):
                    continue
                if not candidates:
                    raise UserError(_('El efecto %s no tiene un apunte contable abierto para incorporarlo a la remesa.') % effect.display_name)

                remaining = pending
                for source in candidates:
                    if effect.currency_id.is_zero(remaining):
                        break
                    source_currency = source.currency_id or remittance.company_id.currency_id
                    if source_currency != effect.currency_id:
                        raise UserError(_('La moneda del efecto %s no coincide con la de su apunte contable.') % effect.display_name)
                    residual_currency = abs(
                        source.amount_residual_currency
                        if source.currency_id and source.currency_id != remittance.company_id.currency_id
                        else source.amount_residual
                    )
                    if source.id not in capacity:
                        capacity[source.id] = residual_currency
                    available = min(remaining, capacity[source.id])
                    if effect.currency_id.is_zero(available):
                        continue
                    company_residual = abs(source.amount_residual)
                    # Allocate the company-currency balance in the same
                    # proportion as the effect's foreign-currency residual.
                    # This also avoids repeating the full grouped balance when
                    # several effects draw from one consolidated group line.
                    company_amount = (
                        company_residual * available / residual_currency
                        if residual_currency else 0.0
                    )
                    company_amount = remittance.company_id.currency_id.round(company_amount)
                    source_sign = 1 if source.amount_residual > 0 else -1
                    currency_sign = 1 if (source.amount_residual_currency or source.amount_residual) > 0 else -1
                    partner = source.partner_id or effect.partner_id
                    if not partner or not source.account_id.reconcile:
                        raise UserError(_('El efecto %s necesita un cliente/proveedor y una cuenta conciliable.') % effect.display_name)
                    common = {
                        'account_id': source.account_id.id,
                        'partner_id': partner.id,
                        'currency_id': source_currency.id,
                        'date_maturity': remittance.due_date or remittance.date,
                        'effect_remittance_effect_id': effect.id,
                    }
                    line_values.append((0, 0, dict(common, **{
                        'name': _('Traspaso origen · %s') % effect.name,
                        'amount_currency': -currency_sign * available,
                        'debit': company_amount if source_sign < 0 else 0.0,
                        'credit': company_amount if source_sign > 0 else 0.0,
                        'effect_remittance_line_type': 'source',
                        'effect_remittance_origin_line_id': source.id,
                    })))
                    line_values.append((0, 0, dict(common, **{
                        'name': _('Remesa nº %s · %s') % (remittance.cartera_number, effect.name),
                        'amount_currency': currency_sign * available,
                        'debit': company_amount if source_sign > 0 else 0.0,
                        'credit': company_amount if source_sign < 0 else 0.0,
                        'effect_remittance_line_type': 'target',
                        'effect_remittance_origin_line_id': False,
                        'effect_ids': [(6, 0, [effect.id])],
                    })))
                    origin_line_ids.add(source.id)
                    capacity[source.id] = remittance.currency_id.round(capacity[source.id] - available)
                    remaining = remittance.currency_id.round(remaining - available)
                if not effect.currency_id.is_zero(remaining):
                    raise UserError(_('No se ha podido trasladar el saldo completo del efecto %s a la remesa.') % effect.display_name)

            if not line_values:
                # If all effects were removed from an unpaid draft remittance,
                # release the former source reconciliations and cancel its now
                # obsolete opening move. Keep the move linked for audit/reuse.
                if move and move.state == 'draft':
                    move.button_cancel()
                continue
            label = _('Remesa nº %s') % remittance.cartera_number
            if remittance.reference:
                label += ' · ' + remittance.reference.strip()
            move_vals = {
                'move_type': 'entry',
                'date': remittance.date,
                'journal_id': journal.id,
                'ref': label,
                'effect_remittance_id': remittance.id,
            }
            if move:
                move.write({
                    'line_ids': [(5, 0, 0)] + line_values,
                    'date': remittance.date,
                    'journal_id': journal.id,
                    'ref': label,
                })
            else:
                move = Move.create(dict(move_vals, line_ids=line_values))
                remittance.initial_move_id = move.id
            move.action_post()

            # Reconcile the complete batch in one ORM call. Odoo partitions
            # the reconciliation plan by account/partner/currency internally,
            # so unrelated customers and accounts remain isolated while large
            # remittances avoid one reconcile RPC per source maturity.
            origins = MoveLine.browse(sorted(origin_line_ids)).exists()
            already_reconciled = origins.filtered('reconciled')
            if already_reconciled:
                raise UserError(_(
                    'Uno o varios apuntes contables de origen ya están conciliados (%s). '
                    'No se ha conciliado el traspaso para evitar cruzar movimientos.'
                ) % ', '.join(already_reconciled.mapped('display_name')[:8]))
            transfers = move.line_ids.filtered(
                lambda line: line.effect_remittance_line_type == 'source'
                and line.effect_remittance_origin_line_id in origins
                and not line.reconciled
            )
            to_reconcile = origins | transfers
            if transfers and len(to_reconcile) >= 2:
                to_reconcile.reconcile()
        return True

    def action_open_effect(self):
        """Open the actual remesa record, avoiding synthetic effect routes."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Remesa %s') % self.cartera_number,
            'res_model': 'account.effect.remittance',
            'view_mode': 'form',
            'views': [(self.env.ref('l10n_es_effects.view_account_effect_remittance_form').id, 'form')],
            'res_id': self.id,
            'target': 'current',
        }

    def get_formview_action(self, access_uid=None, **kwargs):
        self.ensure_one()
        return self.action_open_effect()

    def action_edit_container(self):
        self.ensure_one()
        if self.state not in ('draft', 'partial'):
            raise UserError(_('Solo se pueden editar remesas pendientes o saldadas parcialmente.'))
        if self._has_active_payments() and self.state == 'draft':
            raise UserError(_('No se puede editar una remesa pendiente con pagos activos.'))
        return {
            'type': 'ir.actions.act_window',
            'name': _('Remesa %s') % self.cartera_number,
            'res_model': 'account.effect.remittance',
            'view_mode': 'form',
            'views': [(self.env.ref('l10n_es_effects.view_account_effect_remittance_form').id, 'form')],
            'res_id': self.id,
            'target': 'current',
            'context': dict(self.env.context, cartera_edit_mode=True),
        }

    def action_finish_container_edit(self):
        self.ensure_one()
        if self.state not in ('draft', 'partial'):
            raise UserError(_('La edición solo está disponible para remesas pendientes o parcialmente saldadas.'))
        return {
            'type': 'ir.actions.act_window',
            'name': _('Remesa %s') % self.cartera_number,
            'res_model': 'account.effect.remittance',
            'view_mode': 'form',
            'views': [(self.env.ref('l10n_es_effects.view_account_effect_remittance_form').id, 'form')],
            'res_id': self.id,
            'target': 'current',
            'context': dict(self.env.context, cartera_edit_mode=False),
        }

    def action_open_accounting_entries(self):
        self.ensure_one()
        move_ids = set(self.payment_history_ids.mapped('move_id').ids)
        move_ids.update(self.payment_history_ids.mapped('reversal_move_id').ids)
        move_ids.update(self.effect_ids.mapped('payment_move_id').ids)
        move_ids.update(self.effect_ids.mapped('adjustment_move_id').ids)
        move_ids.update(self.effect_ids.mapped('group_id.grouping_move_id').ids)
        move_ids.update(self.effect_ids.mapped('group_id.grouping_move_ids').ids)
        move_ids.update(self.env['account.move'].search([('effect_remittance_id', '=', self.id)]).ids)
        move_ids.update(self.initial_move_id.ids)
        if not move_ids:
            raise UserError(_('No hay asientos contables asociados a esta remesa.'))
        return {
            'type': 'ir.actions.act_window',
            'name': _('Asientos contables'),
            'res_model': 'account.move',
            'view_mode': 'list,form',
            'domain': [('id', 'in', list(move_ids))],
            'context': {'create': False},
        }

    def action_devolver_efectos(self):
        self.ensure_one()
        effects = self.env['account.effect'].browse([
            effect.id for effect in self.effect_ids.filtered(lambda item: not item.is_container)
            if self.currency_id.compare_amounts(self._effect_returnable_amount(effect), 0.0) > 0
        ])
        if not effects:
            raise UserError(_('No hay efectos con importes cobrados pendientes de devolución en esta remesa.'))
        return {
            'name': _('Seleccionar efectos para devolver'),
            'type': 'ir.actions.act_window',
            'res_model': 'account.effect.remittance.return.selection.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_remittance_id': self.id,
            },
        }

    def _return_selected_effects(
        self, effects, journal=None, impute_expenses=False,
        effect_expenses=0.0, expense_account=None,
        effect_commissions=0.0, commission_account=None,
        create_new_effect=False, payment_date=False, communication=False,
        group_bank_entries=False, payment_document_id=False,
        return_amount=None,
    ): 
        """Post a remittance return with independent fee and replacement-effect options."""
        self.ensure_one()
        effects = effects.filtered(
            lambda effect: not effect.is_container
            and self.currency_id.compare_amounts(self._effect_returnable_amount(effect), 0.0) > 0
        )
        if not effects:
            raise UserError(_('No hay efectos con importes cobrados pendientes de devolución en esta remesa.'))
        if any(effect.company_id != self.company_id for effect in effects):
            raise UserError(_('Todos los efectos devueltos deben pertenecer a la misma compañía.'))
        currencies = effects.mapped('currency_id')
        if len(currencies) != 1:
            raise UserError(_('No se pueden devolver efectos de distintas monedas en una misma operación.'))
        company_types = set(effects.mapped('company_type'))
        if len(company_types) != 1:
            raise UserError(_('No se pueden mezclar clientes y proveedores en una misma devolución.'))

        company_type = next(iter(company_types))
        currency = currencies[0]
        document = self.env['account.effect.payment.document'].browse(payment_document_id).exists() if payment_document_id else self.env['account.effect.payment.document']
        if not document or not document.active or not document.remesable:
            raise UserError(_('Selecciona un documento de pago activo marcado como remesable.'))
        today = payment_date or fields.Date.context_today(self)
        effect_creation_date = fields.Date.context_today(self)
        circular_reference = (communication or '').strip()
        if circular_reference:
            # Keep the circular entered in the return wizard on every effect
            # included in this operation; it is independent of invoice number.
            effects.write({'reference': circular_reference})
        journals = effects.mapped('payment_id.journal_id').filtered(lambda item: item)
        if journal:
            journal = journal.exists()
        if not journal and len(journals) > 1:
            raise UserError(_('Los efectos seleccionados proceden de diarios bancarios distintos. Devuélvelos por separado.'))
        journal = journal or journals[:1] or self.bank_journal_id or effects.mapped('bank_journal_id')[:1]
        if not journal or journal.type not in ('bank', 'cash') or not journal.default_account_id:
            raise UserError(_('Selecciona un diario bancario con cuenta de liquidez para registrar la devolución.'))

        bank_account = journal.default_account_id
        company_currency = self.company_id.currency_id
        if effect_expenses < 0 or effect_commissions < 0:
            raise UserError(_('Los gastos y comisiones no pueden ser negativos.'))
        # Entered expenses and commissions always belong to the return journal entry.
        # `impute_expenses` only decides whether those fees are added to a newly
        # created replacement effect; it must not suppress their accounting lines.
        expenses = currency.round(effect_expenses)
        commissions = currency.round(effect_commissions)
        if expenses and (not expense_account or expense_account.deprecated):
            raise UserError(_('Selecciona una cuenta contable activa para los gastos.'))
        if commissions and (not commission_account or commission_account.deprecated):
            raise UserError(_('Selecciona una cuenta contable activa para las comisiones.'))
        for fee_account in (
            expense_account if expenses else self.env['account.account'],
            commission_account if commissions else self.env['account.account'],
        ):
            if fee_account and fee_account.company_ids and self.company_id not in fee_account.company_ids:
                raise UserError(_('Las cuentas de gastos y comisiones deben pertenecer a la compañía de la remesa.'))

        fee_total_currency = currency.round(expenses + commissions)
        fee_company = 0.0
        fee_lines = []
        for fee_amount, fee_account, label in (
            (expenses, expense_account, _('Gastos de devolución')),
            (commissions, commission_account, _('Comisiones de devolución')),
        ):
            if not fee_amount:
                continue
            fee_company_amount = currency._convert(
                fee_amount, company_currency, self.company_id, today, round=True,
            ) if currency != company_currency else fee_amount
            fee_company += fee_company_amount
            fee_lines.append((0, 0, {
                'name': '%s · %s' % (circular_reference, label),
                'account_id': fee_account.id,
                'debit': fee_company_amount,
                'credit': 0.0,
            }))

        directions = set(effects.mapped('payment_direction'))
        if len(directions) != 1:
            raise UserError(_('No se pueden devolver conjuntamente efectos con direcciones de pago distintas.'))
        is_inbound = next(iter(directions)) == 'receive'
        line_values = []
        return_data = []
        created_effects = self.env['account.effect']
        total_company = 0.0
        total_currency = 0.0
        fee_currency_assigned = 0.0
        fee_company_assigned = 0.0
        ordered_effects = effects.sorted(key=lambda item: (item.due_date or date.max, item.id))
        returnable_amounts = {
            effect.id: currency.round(self._effect_returnable_amount(effect))
            for effect in ordered_effects
        }
        # Preserve the amount available before allocating this return. The
        # original effect stays paid after a partial return; only a fully
        # returned effect changes to the returned state.
        available_before_return = dict(returnable_amounts)
        principal_total = sum(returnable_amounts.values())
        requested_total = currency.round(principal_total if return_amount is None else return_amount)
        # A partial return necessarily creates a new pending effect for the
        # returned portion. Keep the checkbox as an optional control for full
        # returns, but never let it suppress the residual effect on a partial return.
        create_replacement_effect = bool(create_new_effect or currency.compare_amounts(requested_total, principal_total) < 0)
        if currency.compare_amounts(requested_total, 0.0) <= 0:
            raise UserError(_('El total a devolver debe ser mayor que cero.'))
        if currency.compare_amounts(requested_total, principal_total) > 0:
            raise UserError(_('El total a devolver no puede superar el importe disponible de los efectos seleccionados (%s).') % principal_total)
        # Allocate a reduced return amount by maturity date, oldest first.
        # The last selected effect may therefore be returned partially.
        remaining_to_return = requested_total
        allocated_effects = self.env['account.effect']
        for effect in ordered_effects:
            available = returnable_amounts[effect.id]
            applied = min(available, remaining_to_return)
            applied = currency.round(applied)
            returnable_amounts[effect.id] = applied
            if not currency.is_zero(applied):
                allocated_effects |= effect
                remaining_to_return = currency.round(remaining_to_return - applied)
            if currency.is_zero(remaining_to_return):
                break
        ordered_effects = ordered_effects.filtered(lambda effect: not currency.is_zero(returnable_amounts[effect.id]))
        principal_total = sum(returnable_amounts[effect.id] for effect in ordered_effects)
        if currency.compare_amounts(principal_total, requested_total) != 0:
            raise UserError(_('No se ha podido distribuir el total indicado entre los efectos seleccionados.'))

        for index, effect in enumerate(ordered_effects):
            source = effect.move_line_id
            if not source and effect.portfolio_chain_id:
                source = effect.portfolio_chain_id.move_line_id
            # A returned ordinary customer receipt reopens the customer's
            # receivable (430), not the temporary/grouping account (e.g. 4315).
            # Supplier returns analogously reopen the payable account. The
            # original effect and grouping remain linked through history.
            partner = (source.partner_id if source else False) or effect.partner_id
            if not partner and effect.group_id:
                partner = effect.group_id.partner_id
            if partner:
                partner = partner.with_company(self.company_id)
                account = (
                    partner.property_account_receivable_id if company_type == 'customer'
                    else partner.property_account_payable_id
                )
            else:
                account = False
            if not partner:
                raise UserError(_('El efecto %s no tiene un cliente o proveedor asociado.') % effect.display_name)
            if not account or not account.reconcile:
                raise UserError(_('El efecto %s no tiene una cuenta conciliable para registrar la devolución.') % effect.display_name)

            amount = returnable_amounts[effect.id]
            if currency.is_zero(amount):
                continue
            company_amount = currency._convert(
                amount, company_currency, self.company_id, today, round=True,
            ) if currency != company_currency else amount

            # Allocate imputed fees proportionally so each optional replacement
            # effect receives its own principal + fee share. The last line takes
            # the rounding residue, keeping the total exact.
            if fee_total_currency and principal_total:
                if index == len(ordered_effects) - 1:
                    fee_share = currency.round(fee_total_currency - fee_currency_assigned)
                else:
                    fee_share = currency.round(fee_total_currency * amount / principal_total)
                fee_currency_assigned += fee_share
                if index == len(ordered_effects) - 1:
                    fee_company_share = company_currency.round(fee_company - fee_company_assigned)
                else:
                    fee_company_share = currency._convert(
                        fee_share, company_currency, self.company_id, today, round=True,
                    ) if currency != company_currency else fee_share
                fee_company_assigned += fee_company_share
            else:
                fee_share = 0.0
                fee_company_share = 0.0

            new_effect = self.env['account.effect']
            replacement_magnitude = currency.round(amount + fee_share) if (create_replacement_effect and impute_expenses) else amount
            replacement_amount = replacement_magnitude if effect.payment_direction == 'receive' else -replacement_magnitude
            if create_replacement_effect:
                # The wizard is opened from a remittance and therefore carries
                # default_remittance_id in its context. Explicit False values
                # prevent the replacement effect from being re-attached to the
                # remittance. portfolio_chain_id keeps the relationship with
                # the returned effect and makes it visible in the effects list.
                new_effect = self.env['account.effect'].with_context(
                    cartera_skip_manual_opening=True,
                    default_remittance_id=False, remittance_id=False,
                    default_group_id=False, group_id=False,
                ).create({
                    'company_id': effect.company_id.id,
                    'company_type': effect.company_type,
                    'partner_id': partner.id,
                    'manual_account_id': account.id,
                    'manual_nature': effect.manual_nature or 'ordinary',
                    'reference': circular_reference or effect.reference or False,
                    'invoice_reference': effect.invoice_reference,
                    'origin_invoice_id': (effect.origin_invoice_id or effect.move_id).id if (effect.origin_invoice_id or effect.move_id) else False,
                    'portfolio_chain_id': effect.id,
                    'returned_from_effect_id': effect.id,
                    'remittance_id': False,
                    'group_id': False,
                    'cartera_number': False,
                    'due_date': effect_creation_date,
                    'effect_type': 'effect',
                    'bank_journal_id': journal.id,
                    'partner_bank_id': effect.partner_bank_id.id if effect.partner_bank_id else False,
                    'payment_direction': effect.payment_direction,
                    'amount': replacement_amount,
                    'currency_id': currency.id,
                    'state': 'pending',
                    'paid_date': False,
                    'payment_id': False,
                })
                created_effects |= new_effect

            receivable_debit = is_inbound
            line_values.append((0, 0, {
                'name': _('Devolución de %s') % effect.name,
                'account_id': account.id,
                'partner_id': partner.id,
                'currency_id': currency.id,
                'amount_currency': amount if receivable_debit else -amount,
                'debit': company_amount if receivable_debit else 0.0,
                'credit': company_amount if not receivable_debit else 0.0,
                'date_maturity': today,
            }))
            # The replacement effect is deliberately not linked to the return
            # move line: manual effects must not acquire an origin journal entry.
            return_data.append((effect, new_effect, amount, replacement_amount, company_amount, fee_company_share))
            total_company += company_amount
            total_currency += amount

        if not is_inbound and fee_company > total_company + company_currency.rounding:
            raise UserError(_('Los gastos y comisiones no pueden superar el importe devuelto por el proveedor.'))

        line_values.extend(fee_lines)
        # Unless the operator asks to group bank entries, keep the principal
        # liquidity lines and the bank counterpart of each fee separate.
        # This applies to both customer returns and supplier payment returns.
        if group_bank_entries:
            bank_amount = total_company + fee_company if is_inbound else total_company - fee_company
            if bank_amount < -company_currency.rounding:
                raise UserError(_('El importe neto bancario no puede ser negativo.'))
            bank_amount = max(0.0, bank_amount)
            bank_debit = not is_inbound
            line_values.append((0, 0, {
                'name': circular_reference or _('Devolución de remesa nº %s') % self.cartera_number,
                'account_id': bank_account.id,
                'debit': bank_amount if bank_debit else 0.0,
                'credit': bank_amount if not bank_debit else 0.0,
            }))
        else:
            for effect, _new_effect, _amount, _replacement, company_amount, _fee_share in return_data:
                line_values.append((0, 0, {
                    'name': ('%s · %s' % (circular_reference, effect.name)) if circular_reference else effect.name,
                    'account_id': bank_account.id,
                    'debit': company_amount if not is_inbound else 0.0,
                    'credit': company_amount if is_inbound else 0.0,
                }))
            for fee_code, fee_amount in (
                (_('Gastos de devolución'), expenses),
                (_('Comisiones de devolución'), commissions),
            ):
                if not fee_amount:
                    continue
                fee_bank_amount = currency._convert(
                    fee_amount, company_currency, self.company_id, today, round=True,
                ) if currency != company_currency else fee_amount
                line_values.append((0, 0, {
                    'name': '%s · %s' % (circular_reference, fee_code) if circular_reference else fee_code,
                    'account_id': bank_account.id,
                    # For a customer receipt return the fees are also paid out
                    # of the bank; for a supplier return they reduce the cash
                    # received, hence a credit to the bank account.
                    'debit': 0.0,
                    'credit': fee_bank_amount,
                }))

        move = self.env['account.move'].create({
            'move_type': 'entry',
            'date': today,
            'journal_id': journal.id,
            'ref': (_('%s Devuelto') % circular_reference) if circular_reference else (_('Devolución de remesa nº %s') % self.cartera_number),
            'effect_remittance_id': self.id,
            'line_ids': line_values,
        })
        move.action_post()

        # Give each replacement effect the newly reopened receivable/payable line
        # from this return entry. The original invoice maturity is normally still
        # reconciled by the original payment and is therefore not a valid source.
        for effect, returned_effect, amount, replacement_amount, _company_amount, _fee_share in return_data:
            if not returned_effect:
                continue
            expected_type = 'asset_receivable' if effect.company_type == 'customer' else 'liability_payable'
            candidates = move.line_ids.filtered(lambda line:
                line.account_id.account_type == expected_type
                and line.partner_id == effect.partner_id
                and line.name == (_('Devolución de %s') % effect.name)
                and not line.reconciled
                and not line.effect_returned_effect_id
            )
            exact = candidates.filtered(lambda line:
                currency.compare_amounts(
                    abs(line.amount_residual_currency if line.currency_id and line.currency_id != company_currency else line.amount_residual),
                    amount,
                ) == 0
            )
            already_linked = self.env['account.effect'].search_count([('move_line_id', 'in', exact.ids)]) if exact else 0
            if len(exact) == 1 and not already_linked:
                returned_effect.with_context(cartera_internal_effect_line=True).write({'move_line_id': exact.id})
                exact.write({'effect_returned_effect_id': returned_effect.id})

        for effect, returned_effect, amount, replacement_amount, _company_amount, _fee_share in return_data:
            # account.effect.create() already registers the new manual effect in
            # the situation history; avoid writing a duplicate pending event.
            was_fully_returned = currency.compare_amounts(
                amount, available_before_return.get(effect.id, amount)
            ) >= 0
            if was_fully_returned:
                effect.write({'state': 'returned', 'paid_date': today, 'payment_id': False})
                effect._log_situation('returned', _('Efecto devuelto mediante asiento %s') % move.name)
            self.env['account.effect.payment.history'].create({
                'effect_id': effect.id,
                'date': today,
                'move_id': move.id,
                'journal_id': journal.id,
                'amount': amount,
                'operation_type': 'returned',
                'payment_document_id': document.id,
                'note': _('Devolución contabilizada en %s') % move.name,
            })

        self.env['account.effect.container.payment.history'].create({
            'remittance_id': self.id,
            'reference': move.name or move.ref,
            'move_id': move.id,
            'date': today,
            'effect_ids': [(6, 0, effects.ids)],
            'amount': currency.round(total_currency),
            'currency_id': currency.id,
            'payment_document_id': document.id,
            'group_ids': [(6, 0, effects.mapped('group_id').ids)],
            'allocation_line_ids': [(0, 0, {'effect_id': effect.id, 'amount': amount}) for effect, _new_effect, amount, _replacement, _company_amount, _fee_share in return_data],
            'portfolio_effect_ids': [(6, 0, created_effects.ids)],
            'type': 'returned',
        })
        for group in effects.mapped('group_id'):
            group._compute_totals()
            group._sync_container_effect()
        self._compute_totals()
        self._sync_container_effect()
        return {'type': 'ir.actions.client', 'tag': 'reload'}

    def action_add_pending_effects(self):
        self.ensure_one()
        if self.state != 'draft' or not self.env.context.get('cartera_edit_mode'):
            raise UserError(_('Solo se pueden añadir efectos desde la edición de una remesa pendiente.'))
        list_view = self.env.ref('l10n_es_effects.view_account_effect_list')
        return {
            'type': 'ir.actions.act_window',
            'name': _('Añadir: Agrupar Efectos'),
            'res_model': 'account.effect',
            'view_mode': 'list,form',
            'views': [(list_view.id, 'list'), (False, 'form')],
            'target': 'new',
            'domain': [
                ('company_id', '=', self.company_id.id),
                ('remittance_id', '=', False),
                ('is_portfolio_effect', '=', False),
                '|',
                '&', ('is_container', '=', False), ('state', '=', 'pending'),
                '&', ('is_container', '=', True), ('effect_type', '=', 'group'), ('state', '=', 'pending'),
            ],
            'context': {'remittance_id': self.id, 'create': False},
        }



    def _get_draft_joint_settlement(self):
        """Find a draft joint settlement even after effects were ungrouped.

        The remittance history is the primary source of truth. Effect/payment
        links and the remittance/container effects are secondary discovery
        paths for databases where an earlier interrupted operation left
        incomplete relations.
        """
        self.ensure_one()
        History = self.env['account.effect.container.payment.history'].sudo()
        Payment = self.env['account.payment'].sudo()

        # Keep history-linked effects in scope even when they have already
        # been detached from remittance_id by an earlier manual operation.
        histories = History.search([
            ('remittance_id', '=', self.id),
            ('type', '=', 'paid'),
            ('move_id.state', '=', 'draft'),
        ], order='create_date desc, id desc')
        # Fetch only real effects linked to this remittance in one indexed
        # query; reading the complete one2many and filtering it in Python is
        # expensive for remittances with several thousand effects.
        related_effects = self.env['account.effect'].search([
            '|', ('remittance_id', '=', self.id), ('container_remittance_id', '=', self.id),
            ('is_container', '=', False),
        ]) | self.container_effect_id
        if histories:
            related_effects |= histories.mapped('effect_ids')
            related_effects |= histories.mapped('allocation_line_ids.effect_id')

        histories = histories.filtered(
            lambda history: history.type == 'paid'
            and history.move_id and history.move_id.state == 'draft'
        )
        if related_effects:
            histories |= History.search([
                ('type', '=', 'paid'),
                ('move_id.state', '=', 'draft'),
                ('effect_ids', 'in', related_effects.ids),
            ])

        payments = (
            histories.mapped('payment_ids')
            | histories.mapped('payment_id')
            | related_effects.mapped('payment_id')
        )
        if histories:
            payments |= Payment.search([
                ('cartera_container_history_id', 'in', histories.ids),
                ('cartera_consolidated', '=', True),
                ('move_id.state', '=', 'draft'),
                ('state', '!=', 'canceled'),
            ])
        if related_effects:
            payments |= Payment.search([
                ('company_id', '=', self.company_id.id),
                ('cartera_consolidated', '=', True),
                ('cartera_effect_ids', 'in', related_effects.ids),
                ('move_id.state', '=', 'draft'),
                ('state', '!=', 'canceled'),
            ])

        linked_histories = payments.mapped('cartera_container_history_id')
        if payments:
            linked_histories |= History.search([
                ('payment_ids', 'in', payments.ids),
                ('type', '=', 'paid'),
                ('move_id.state', '=', 'draft'),
            ])
        histories |= linked_histories.filtered(
            lambda history: history.type == 'paid'
            and history.move_id and history.move_id.state == 'draft'
        )
        return histories, payments

    def _has_active_payments(self):
        self.ensure_one()
        payments = (
            self.payment_history_ids.mapped('payment_ids')
            | self.payment_history_ids.mapped('payment_id')
            | self.effect_ids.mapped('payment_id')
        )
        if any(payment.state not in ('draft', 'canceled') for payment in payments if payment):
            return True
        # A draft joint move is still an unresolved cartera operation. Search
        # both the direct remittance history and the shadow payments because a
        # legacy/incomplete transaction may not be linked through remittance_id.
        draft_histories, draft_payments = self._get_draft_joint_settlement()
        return bool(draft_histories or draft_payments)

    def action_enable_payment_history_edit(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Remesa %s') % self.cartera_number,
            'res_model': 'account.effect.remittance',
            'view_mode': 'form',
            'views': [(self.env.ref('l10n_es_effects.view_account_effect_remittance_form').id, 'form')],
            'res_id': self.id,
            'target': 'current',
            'context': dict(self.env.context, form_view_initial_mode='edit', cartera_payment_history_edit=True),
        }

    def action_anular_saldado(self):
        self.ensure_one()

        # Recovery path for an interrupted joint settlement. A draft move has
        # not affected the ledger yet, so cancel its auxiliary payments and
        # restore the portfolio records without creating a reversal entry.
        draft_histories, discovered_payments = self._get_draft_joint_settlement()
        draft_histories = draft_histories.sorted(
            key=lambda history: (history.create_date or fields.Datetime.now(), history.id)
        )
        if len(draft_histories) > 1:
            raise UserError(_(
                'Se han encontrado varias operaciones conjuntas en borrador vinculadas a esta remesa. '
                'No se ha modificado nada para evitar cancelar la operación equivocada. Contacta con soporte.'
            ))
        if draft_histories:
            history = draft_histories[0]
            later_operations = self.payment_history_ids.filtered(
                lambda item: item.type in ('paid', 'returned')
                and item.id != history.id and item.create_date and history.create_date
                and item.create_date > history.create_date
                and item.move_id and item.move_id.state == 'posted'
            )
            if later_operations:
                raise UserError(_(
                    'No se puede recuperar este saldado en borrador porque existe una operación posterior publicada. '
                    'Debe resolverse primero la operación posterior desde la remesa.'
                ))
            linked_payments = (
                history.payment_ids | history.payment_id
                | discovered_payments.filtered(
                    lambda payment: payment.cartera_container_history_id == history
                    or history in payment.cartera_container_history_id
                )
                | self.env['account.payment'].sudo().search([
                    ('cartera_container_history_id', '=', history.id),
                    ('cartera_consolidated', '=', True),
                ])
            ).exists()
            move = history.move_id
            payment_moves = linked_payments.mapped('move_id').exists()
            if not move and len(payment_moves) == 1:
                move = payment_moves
                history.write({'move_id': move.id})
            if len(payment_moves) > 1 or (move and payment_moves and any(item != move for item in payment_moves)):
                raise UserError(_(
                    'La operación conjunta está vinculada a más de un asiento. '
                    'No se ha cancelado nada para evitar afectar a otros movimientos.'
                ))
            if not move:
                raise UserError(_(
                    'Se ha localizado el histórico de cartera, pero no su asiento contable. '
                    'No se ha modificado ningún pago. Revisa el histórico antes de continuar.'
                ))
            if move.state != 'draft':
                raise UserError(_(
                    'El asiento de esta operación ya no está en borrador. '
                    'Utiliza la anulación contable de la operación publicada.'
                ))
            # Bypass the individual-payment guard only for this controlled,
            # remittance-level operation. Never cancel one shadow payment alone.
            if linked_payments:
                linked_payments.with_context(cartera_internal_state_update=True).action_cancel()
            move.button_cancel()
            history.write({'type': 'cancelled'})
            related_effects = (
                history.effect_ids
                | history.allocation_line_ids.mapped('effect_id')
                | linked_payments.mapped('cartera_effect_ids')
            ).filtered(lambda effect: not effect.is_container)
            for effect in related_effects:
                restored_state = (
                    'remitted' if effect.remittance_id
                    else ('grouped' if effect.group_id else 'pending')
                )
                effect.write({
                    'state': restored_state,
                    'paid_date': False,
                    'payment_id': False,
                    'adjustment_move_id': False,
                })
                effect._compute_amount_pending()
                effect._compute_payment_state()
                effect._log_situation(restored_state, _('Saldado conjunto en borrador recuperado desde la remesa'))
            for group in history.group_ids | related_effects.mapped('group_id'):
                group._unreconcile_original_effects()
                group._compute_totals()
                group._update_payment_state_from_effects()
            self._compute_totals()
            self._update_payment_state_from_effects()
            return {'type': 'ir.actions.client', 'tag': 'reload'}

        # Paid settlements and returns share one chronological operation stream.
        # The most recent posted operation must always be annulled first.
        History = self.env['account.effect.container.payment.history'].sudo()
        # Do not materialize and sort the complete payment history in Python.
        # Large remittances can have thousands of operations; PostgreSQL can
        # identify the latest effective operation with an indexed ordered read.
        latest = History.search([
            ('remittance_id', '=', self.id),
            ('type', 'in', ('paid', 'returned')),
            ('move_id.state', '=', 'posted'),
        ], order='create_date desc, id desc', limit=1)

        if latest and latest.type == 'returned':
            history = latest[0]
            generated_effects = history.portfolio_effect_ids
            # Recover replacement effects created by earlier 4.5 builds which
            # did not reliably persist portfolio_effect_ids. Search by their
            # exact parent effect, return date/reference and creation window;
            # do not restrict the search to remittance.effect_ids because the
            # correct replacement effect must live outside the remittance.
            if not generated_effects and history.allocation_line_ids:
                return_reference = (history.move_id.ref or '').removesuffix(' Devuelto').strip()
                window_start = history.create_date - timedelta(minutes=5) if history.create_date else False
                window_end = history.create_date + timedelta(minutes=5) if history.create_date else False
                Effect = self.env['account.effect'].sudo()
                for allocation in history.allocation_line_ids:
                    source_effect = allocation.effect_id
                    domain = [
                        ('portfolio_chain_id', '=', source_effect.id),
                        ('is_container', '=', False),
                        ('is_portfolio_effect', '=', False),
                        ('due_date', '=', history.date),
                        ('reference', '=', return_reference),
                        ('partner_id', '=', source_effect.partner_id.id),
                        ('origin_invoice_id', '=', source_effect.origin_invoice_id.id or False),
                        ('manual_account_id', '=', source_effect.manual_account_id.id or False),
                        ('state', 'in', ('pending', 'paid', 'returned')),
                    ]
                    if window_start and window_end:
                        domain += [('create_date', '>=', window_start), ('create_date', '<=', window_end)]
                    candidates = Effect.search(domain)
                    if len(candidates) == 1:
                        generated_effects |= candidates
                if generated_effects:
                    history.write({'portfolio_effect_ids': [(6, 0, generated_effects.ids)]})
            downstream_operations = generated_effects.filtered(
                lambda effect: effect.payment_history_ids.filtered(
                    lambda item: item.move_id and item.move_id.state == 'posted'
                    and item.operation_type == 'paid' and not item.is_reversed
                )
            )
            if downstream_operations:
                raise UserError(_(
                    'No se puede anular esta devolución porque alguno de los nuevos efectos ya tiene pagos posteriores. '
                    'Anula primero esos pagos y vuelve a intentarlo.'
                ))
            later_chain_effects = self.env['account.effect'].search([
                ('portfolio_chain_id', 'in', generated_effects.ids),
            ]) if generated_effects else self.env['account.effect']
            if later_chain_effects:
                raise UserError(_(
                    'No se puede eliminar esta devolución porque alguno de los efectos creados tiene efectos derivados posteriores. '
                    'Anula primero las operaciones posteriores.'
                ))

            reversal = history.move_id._reverse_cartera_payment_entry(
                note=_('Anulación de devolución de remesa')
            )
            history.write({'reversal_move_id': reversal.id})
            self.env['account.effect.payment.history'].search([
                ('move_id', '=', history.move_id.id),
                ('operation_type', '=', 'returned'),
                ('effect_id', 'in', history.effect_ids.ids),
                ('is_reversed', '=', False),
            ]).write({
                'is_reversed': True,
                'reversal_move_id': reversal.id,
                'note': _('Devolución anulada mediante %s') % reversal.name,
            })
            # Keep the generated effect cards as an audit record, but archive
            # them so they no longer contribute to active cartera balances.
            # The cancelled history keeps its portfolio_effect_ids relation and
            # points to the posted reversal entry.
            if generated_effects:
                generated_effects.write({
                    'active': False,
                    'payment_id': False,
                    'return_cancelled': True,
                })

            # Mark this return cancelled before recalculating whether earlier
            # returns still remain active for the same original effects.
            history.write({'type': 'cancelled', 'reversal_move_id': reversal.id})
            returned_effects = history.allocation_line_ids.mapped('effect_id').filtered(lambda item: not item.is_container)
            for effect in returned_effects:
                paid_histories = self.payment_history_ids.filtered(
                    lambda item: item.type == 'paid' and item.move_id
                    and item.move_id.state == 'posted'
                    and (effect in item.effect_ids or effect in item.allocation_line_ids.mapped('effect_id'))
                ).sorted(key=lambda item: (item.create_date or fields.Datetime.now(), item.id))
                previous_returned = sum(
                    line.amount
                    for prior_history in self.payment_history_ids.filtered(
                        lambda item: item.type == 'returned' and item.move_id and item.move_id.state == 'posted'
                    )
                    for line in prior_history.allocation_line_ids.filtered(lambda item: item.effect_id == effect)
                )
                if paid_histories:
                    last_paid = paid_histories[-1]
                    restore_state = 'returned' if not effect.currency_id.is_zero(previous_returned) else 'paid'
                    restore_date = last_paid.date
                else:
                    restore_state = 'returned' if not effect.currency_id.is_zero(previous_returned) else (
                        'remitted' if effect.remittance_id else ('grouped' if effect.group_id else 'pending')
                    )
                    restore_date = False
                old_state = effect.state
                effect.write({
                    'state': restore_state,
                    'paid_date': restore_date,
                    'payment_id': False,
                })
                effect._compute_amount_pending()
                effect._compute_payment_state()
                if old_state != restore_state:
                    effect._log_situation(restore_state, _('Devolución anulada mediante %s') % reversal.name)

            for group in history.group_ids | history.effect_ids.mapped('group_id'):
                group._compute_totals()
                group._update_payment_state_from_effects()
            self._compute_totals()
            self._update_payment_state_from_effects()
            return {'type': 'ir.actions.client', 'tag': 'reload'}

        custom_history = latest.filtered(lambda history: history.type == 'paid')
        if custom_history:
            history = custom_history[0]
            reversal = history.move_id._reverse_cartera_payment_entry(note=_('Anulación del pago de remesa'))
            linked_payments = history.payment_ids | history.payment_id
            if linked_payments:
                linked_payments.with_context(cartera_internal_state_update=True).write({'state': 'canceled'})
            history.portfolio_effect_ids.write({'active': False, 'payment_id': False})
            history.write({'type': 'cancelled', 'reversal_move_id': reversal.id})
            groups = history.group_ids | history.effect_ids.mapped('group_id')
            for group in groups:
                group._unreconcile_original_effects()
            related = history.effect_ids.filtered(lambda effect: not effect.is_container and effect.state != 'returned')
            for effect in related:
                restored_state = 'remitted' if effect.remittance_id else ('grouped' if effect.group_id else 'pending')
                effect.write({'state': restored_state, 'paid_date': False, 'payment_id': False})
                effect._log_situation(restored_state, _('Pago de remesa anulado'))
            for group in groups:
                group._update_payment_state_from_effects()
            self._update_payment_state_from_effects()
            return True

        # Compatibility path for native account.payment records from older versions.
        history_model = self.env['account.effect.container.payment.history']
        histories = self.payment_history_ids.filtered(lambda history: history.type == 'paid' and history.payment_id)
        payments = histories.mapped('payment_id') | self.effect_ids.mapped('payment_id')
        payments = payments.exists().sorted(key=lambda payment: (payment.date or date.min, payment.id))[-1:]
        if not payments:
            raise UserError(_('No se han encontrado pagos o devoluciones publicados de la remesa.'))
        related = self.env['account.effect']
        for payment in payments:
            related |= histories.filtered(lambda history: history.payment_id == payment).mapped('effect_ids')
            related |= self.effect_ids.filtered(lambda effect: effect.payment_id == payment and not effect.is_container)
            if payment.state not in ('draft', 'canceled'):
                payment.action_cancel()
            history_model.search([('payment_id', '=', payment.id), ('type', '=', 'paid')]).write({'type': 'cancelled'})
        related.filtered(lambda effect: effect.state != 'returned').write({
            'state': 'remitted', 'paid_date': False, 'payment_id': False, 'adjustment_move_id': False,
        })
        for effect in related:
            effect._compute_amount_pending()
            effect._compute_payment_state()
        for group in related.mapped('group_id'):
            group._unreconcile_original_effects()
            group._update_payment_state_from_effects()
        self._update_payment_state_from_effects()
        return True


    def action_desagrupar_y_eliminar(self):
        """Deshacer una remesa heredada y eliminar su ficha sin borrar auditoría contable.

        Las operaciones de pago se revierten en orden inverso. Los asientos
        publicados se conservan y reciben su asiento de reversión; los
        borradores se cancelan. Los históricos se conservan desligados de la
        remesa para no perder trazabilidad.
        """
        History = self.env['account.effect.container.payment.history'].sudo()
        Payment = self.env['account.payment'].sudo()
        for remittance in self.sorted('id'):
            self.env.cr.execute(
                "SELECT pg_advisory_xact_lock(hashtext(%s), %s)",
                ('l10n_es_effects.remittance', remittance.id),
            )
            effects = remittance.effect_ids.filtered(lambda effect: not effect.is_container)
            related_ids = effects.ids

            # Recover every known operation, including legacy histories whose
            # remittance_id was lost but which still reference one of its effects.
            domain = [('remittance_id', '=', remittance.id)]
            if related_ids:
                domain = ['|', '|',
                          ('remittance_id', '=', remittance.id),
                          ('effect_ids', 'in', related_ids),
                          ('allocation_line_ids.effect_id', 'in', related_ids)]
            histories = History.search(domain)
            orphaned = histories.filtered(lambda history: not history.remittance_id)
            if orphaned:
                orphaned.write({'remittance_id': remittance.id})

            # Reuse the normal joint cancellation/reversal engine, newest first.
            # This preserves its checks for returns, partial payments and
            # replacement effects instead of inventing a second accounting path.
            for _iteration in range(100):
                remittance.invalidate_recordset(['payment_history_ids', 'effect_ids'])
                active_histories = remittance.payment_history_ids.filtered(
                    lambda history: history.type in ('paid', 'returned')
                    and history.move_id and history.move_id.state in ('draft', 'posted')
                ).sorted(key=lambda history: (history.create_date or fields.Datetime.now(), history.id))
                if not active_histories:
                    break
                before = (active_histories[-1].id, active_histories[-1].type, active_histories[-1].move_id.state)
                remittance.action_anular_saldado()
                remittance.invalidate_recordset(['payment_history_ids'])
                after_histories = remittance.payment_history_ids.filtered(
                    lambda history: history.type in ('paid', 'returned')
                    and history.move_id and history.move_id.state in ('draft', 'posted')
                ).sorted(key=lambda history: (history.create_date or fields.Datetime.now(), history.id))
                after = (after_histories[-1].id, after_histories[-1].type, after_histories[-1].move_id.state) if after_histories else None
                if after == before:
                    raise UserError(_(
                        'No se ha podido avanzar en la recuperación de la remesa. '
                        'No se ha eliminado ningún registro.'
                    ))
            else:
                raise UserError(_('La remesa contiene demasiadas operaciones para recuperarlas automáticamente.'))

            # Handle legacy consolidated payments that have no history row.
            linked_payments = (
                remittance.payment_history_ids.mapped('payment_ids')
                | remittance.payment_history_ids.mapped('payment_id')
                | effects.mapped('payment_id')
            ).exists()
            active_payments = linked_payments.filtered(lambda payment: payment.state not in ('draft', 'canceled'))
            for payment in active_payments:
                if payment.cartera_consolidated:
                    if payment.move_id and payment.move_id.state == 'posted':
                        payment.move_id._reverse_cartera_payment_entry(
                            note=_('Anulación por limpieza de remesa')
                        )
                        payment.with_context(cartera_internal_state_update=True).write({'state': 'canceled'})
                    elif payment.move_id and payment.move_id.state == 'draft':
                        payment.with_context(cartera_internal_state_update=True).action_cancel()
                    else:
                        raise UserError(_(
                            'El pago conjunto %s no tiene un asiento publicado o en borrador que pueda recuperarse.'
                        ) % payment.display_name)
                else:
                    payment.with_context(cartera_internal_state_update=True).action_cancel()

            # The opening transfer is not a customer payment. Cancel a draft
            # entry; for a posted entry, reverse it and retain both journal items.
            opening_move = remittance.initial_move_id
            if opening_move and opening_move.state == 'draft':
                opening_move.button_cancel()
            elif opening_move and opening_move.state == 'posted':
                source_lines = opening_move.line_ids.filtered(
                    lambda line: line.effect_remittance_line_type == 'source'
                )
                if source_lines.filtered('reconciled'):
                    source_lines.remove_move_reconcile()
                opening_move._reverse_moves(default_values_list=[{
                    'date': fields.Date.context_today(remittance),
                    'ref': (opening_move.ref or opening_move.name or _('Asiento inicial de remesa'))
                          + ' - ' + _('Anulación por eliminación de remesa'),
                }], cancel=True)

            # Never silently turn a still-paid effect back into a pending one.
            # A paid effect without a recoverable payment/history needs manual
            # accounting review; aborting keeps the whole transaction unchanged.
            unreconciled_paid = effects.filtered(lambda effect: effect.state == 'paid')
            if unreconciled_paid:
                raise UserError(_(
                    'No se puede eliminar la remesa automáticamente porque siguen existiendo efectos marcados como saldados '
                    'sin una operación recuperable: %s'
                ) % ', '.join(unreconciled_paid.mapped('display_name')[:10]))

            # Restore children to their original standalone/grouped state.
            grouped = effects.filtered('group_id')
            standalone = effects - grouped
            for effect in grouped:
                effect.with_context(cartera_sync_container=True).write({
                    'remittance_id': False,
                    'cartera_number': effect.group_id.cartera_number,
                    'state': 'grouped',
                    'payment_id': False,
                    'paid_date': False,
                })
            for effect in standalone:
                effect.with_context(cartera_sync_container=True).write({
                    'remittance_id': False,
                    'cartera_number': False,
                    'state': 'returned' if effect.state == 'returned' else 'pending',
                    'payment_id': False,
                    'paid_date': False,
                })
            for group in effects.mapped('group_id'):
                if group.remittance_id == remittance:
                    group.write({'remittance_id': False})
                group._compute_totals()
                group._update_payment_state_from_effects()

            # Keep payment history as an audit trail, but detach it before
            # deleting the remittance. The field uses ondelete=set null.
            remittance.payment_history_ids.write({'remittance_id': False})
            remittance.with_context(cartera_skip_container_sync=True).write({
                'initial_move_id': False,
                'container_effect_id': False,
                'state': 'cancelled',
            })
            remittance.unlink()

        return {'type': 'ir.actions.client', 'tag': 'reload'}

    def unlink(self):
        for remittance in self:
            effects = remittance.effect_ids.filtered(lambda effect: not effect.is_container)
            if effects or remittance._has_active_payments() or remittance.payment_history_ids:
                raise UserError(_('Solo se puede eliminar una remesa vacía y sin pagos.'))
            move = remittance.initial_move_id
            if move and move.state == 'posted' and move.line_ids:
                raise UserError(_('No se puede eliminar una remesa con un asiento inicial publicado.'))
            if move and move.state == 'draft':
                move.button_cancel()
            remittance.with_context(cartera_skip_container_sync=True).write({'initial_move_id': False})
        return super().unlink()

    def action_update_changes(self):
        for remittance in self:
            remittance._compute_totals()
            remittance._update_payment_state_from_effects()
        return True

    def action_ungroup_selected(self):
        if any(remittance.state != 'draft' for remittance in self):
            raise UserError(_('La desagrupación solo está disponible en remesas pendientes.'))
        if not self.env.context.get('cartera_edit_mode'):
            raise UserError(_('Activa la edición de la remesa antes de desagrupar efectos.'))
        for remittance in self.sorted('id'):
            self.env.cr.execute(
                "SELECT pg_advisory_xact_lock(hashtext(%s), %s)",
                ('l10n_es_effects.remittance', remittance.id),
            )
            if remittance._has_active_payments():
                raise UserError(_('No se pueden quitar efectos de una remesa que tiene pagos activos. Anula primero los pagos asociados a la remesa.'))
            effects = remittance.effect_ids.filtered(lambda e: e.state != 'paid')
            grouped = effects.filtered(lambda e: e.group_id)
            standalone = effects - grouped
            if grouped:
                touched_groups = grouped.mapped('group_id')
                for effect in grouped:
                    effect.write({'remittance_id': False, 'cartera_number': effect.group_id.cartera_number, 'state': 'grouped'})
                for group in touched_groups:
                    if not group.effect_ids.filtered(lambda e: e.remittance_id == remittance):
                        group.write({'remittance_id': False})
                        group._update_payment_state_from_effects()

            standalone.write({'remittance_id': False, 'cartera_number': False, 'state': 'pending'})
            remittance._compute_totals()
            remittance._update_payment_state_from_effects()
            if remittance.state == 'draft' and not remittance._has_active_payments():
                remittance._ensure_initial_move()
        return self.action_open_effect() if len(self) == 1 else {'type': 'ir.actions.client', 'tag': 'reload'}


    def action_saldar_entero(self):
        self.ensure_one()
        if self.state != 'draft':
            raise UserError(_('El saldado íntegro solo está disponible antes del primer saldado. Para continuar una remesa parcial, utiliza Saldar parcialmente.'))
        effects = self.effect_ids.filtered(
            lambda e: not e.is_container and e.state in ('pending', 'grouped', 'remitted')
            and not e.currency_id.is_zero(e.amount_pending)
        )
        if not effects:
            raise UserError(_('No hay efectos pendientes que se puedan saldar en esta remesa.'))
        return self._payment_register_action(effects, _('Saldar remesa'))

    def action_saldar_parcial(self):
        self.ensure_one()
        # Abrimos el listado nativo de efectos para reutilizar exactamente su
        # selector de cabecera y su buscador. El dominio queda limitado a esta
        # remesa; el método de acción vuelve a validar la pertenencia y el saldo.
        effects = self.effect_ids.filtered(
            lambda e: e.active and not e.is_container
            and e.state in ('pending', 'grouped', 'remitted')
            and not e.currency_id.is_zero(e.amount_pending)
        )
        if not effects:
            raise UserError(_('No hay efectos asociados disponibles para saldar parcialmente.'))
        return {
            'name': _('Seleccionar efectos para saldar parcialmente'),
            'type': 'ir.actions.act_window',
            'res_model': 'account.effect',
            'view_mode': 'list,form',
            'views': [(self.env.ref('l10n_es_effects.view_account_effect_partial_settlement_list').id, 'list'), (False, 'form')],
            'domain': [('id', 'in', effects.ids), ('remittance_id', '=', self.id)],
            'context': {
                'remittance_id': self.id,
                'cartera_partial_settlement_selection': True,
                'cartera_amount_editable': False,
                'cartera_use_journal_liquidity_account': True,
                'search_default_pending': 0,
            },
            'target': 'current',
        }

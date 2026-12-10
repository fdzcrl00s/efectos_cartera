from datetime import date

from odoo import api, fields, models, _
from odoo.exceptions import UserError


class AccountEffectRemittancePartialLine(models.TransientModel):
    _name = 'account.effect.remittance.partial.line'
    _description = 'Línea de saldado parcial de remesa'
    _order = 'due_date, id'

    wizard_id = fields.Many2one('account.effect.remittance.partial.wizard', required=True, ondelete='cascade')
    effect_id = fields.Many2one('account.effect', string='Efecto', readonly=True, ondelete='restrict')
    selected = fields.Boolean(string='Saldar', default=False)
    name = fields.Char(related='effect_id.name', string='Nº Efecto', readonly=True)
    reference = fields.Char(related='effect_id.reference', string='Concepto', readonly=True)
    due_date = fields.Date(related='effect_id.due_date', string='Vencimiento', readonly=True)
    partner_id = fields.Many2one(related='effect_id.partner_id', string='Empresa', readonly=True, store=True)
    amount = fields.Monetary(related='effect_id.amount', string='Total', readonly=True, currency_field='currency_id')
    amount_pending = fields.Monetary(string='Total pendiente', compute='_compute_amount_pending', currency_field='currency_id', readonly=True)
    settlement_amount = fields.Monetary(string='Importe a saldar', compute='_compute_amount_pending', currency_field='currency_id', readonly=True)
    currency_id = fields.Many2one(related='effect_id.currency_id', readonly=True)
    payment_state = fields.Selection(related='effect_id.payment_state', string='Estado del pago', readonly=True)

    @api.depends(
        'effect_id', 'effect_id.amount', 'effect_id.amount_pending', 'effect_id.state', 'effect_id.active',
        'effect_id.remittance_id.initial_move_id.state',
        'effect_id.move_line_id.amount_residual', 'effect_id.move_line_id.amount_residual_currency',
        'effect_id.move_line_id.reconciled', 'effect_id.group_id.grouping_move_id.state',
        'effect_id.group_id.payment_history_ids.type',
        'effect_id.group_id.payment_history_ids.allocation_line_ids.amount',
        'effect_id.group_id.payment_history_ids.allocation_line_ids.effect_id',
        'effect_id.remittance_id.payment_history_ids.type',
        'effect_id.remittance_id.payment_history_ids.allocation_line_ids.amount',
    )
    def _compute_amount_pending(self):
        for line in self:
            effect = line.effect_id
            if not effect:
                amount = 0.0
            elif (effect.remittance_id and effect.remittance_id.initial_move_id
                  and effect.remittance_id.initial_move_id.state == 'posted'):
                # The stored field already reflects the residual of the
                # remittance target line. Recomputing it through the helper for
                # every transient row rescanned the same opening move 170 times.
                amount = effect.amount_pending
            else:
                amount = effect._cartera_pending_amount()
            line.amount_pending = amount
            line.settlement_amount = amount


class AccountEffectRemittancePartialWizard(models.TransientModel):
    _name = 'account.effect.remittance.partial.wizard'
    _description = 'Saldado parcial de remesa'

    remittance_id = fields.Many2one('account.effect.remittance', readonly=True)
    group_id = fields.Many2one('account.effect.group', readonly=True)
    line_ids = fields.One2many('account.effect.remittance.partial.line', 'wizard_id', string='Efectos')
    search_term = fields.Char(string='Buscar efectos')
    visible_line_ids = fields.Many2many('account.effect.remittance.partial.line', compute='_compute_visible_line_ids', string='Efectos filtrados')
    selected_total = fields.Monetary(string='Total seleccionado', compute='_compute_selected_total', currency_field='currency_id', readonly=True)
    currency_id = fields.Many2one(related='remittance_id.currency_id', readonly=True)

    @api.depends('line_ids', 'search_term', 'line_ids.name', 'line_ids.reference', 'line_ids.partner_id')
    def _compute_visible_line_ids(self):
        for wizard in self:
            term = (wizard.search_term or '').strip().casefold()
            if not term:
                wizard.visible_line_ids = wizard.line_ids
                continue
            wizard.visible_line_ids = wizard.line_ids.filtered(lambda line: term in ' '.join(filter(None, [line.name or '', line.reference or '', line.partner_id.display_name or ''])).casefold())

    @api.depends('line_ids.selected', 'line_ids.effect_id', 'line_ids.effect_id.amount', 'line_ids.effect_id.state', 'line_ids.amount_pending')
    def _compute_selected_total(self):
        for wizard in self:
            # amount_pending is already computed for every visible wizard line.
            # Recalling _cartera_pending_amount() here repeated accounting-line
            # filtering for each selected effect whenever the selection changed.
            wizard.selected_total = sum(
                line.amount_pending for line in wizard.line_ids.filtered(lambda item: item.selected and item.effect_id)
            )

    @api.model
    def default_get(self, fields_list):
        vals = super().default_get(fields_list)
        remittance_id = self.env.context.get('default_remittance_id') or self.env.context.get('remittance_id')
        group_id = self.env.context.get('default_group_id') or self.env.context.get('group_id')
        effects = self.env['account.effect']
        if remittance_id:
            remittance = self.env['account.effect.remittance'].browse(remittance_id).exists()
            if remittance:
                vals['remittance_id'] = remittance.id
                effects = remittance.effect_ids.filtered(
                    lambda e: e.active and not e.is_container
                    and e.state in ('pending', 'grouped', 'remitted')
                    and not e.currency_id.is_zero(e.amount_pending)
                )
        elif group_id:
            group = self.env['account.effect.group'].browse(group_id).exists()
            if group:
                vals['group_id'] = group.id
                effects = group.effect_ids.filtered(
                    lambda e: e.active and not e.is_container
                    and e.state in ('grouped', 'pending', 'remitted')
                    and not e.currency_id.is_zero(e._cartera_pending_amount())
                )
        if 'line_ids' in fields_list:
            vals['line_ids'] = [(0, 0, {'effect_id': effect.id, 'selected': False}) for effect in effects]
        return vals

    def action_select_all(self):
        self.ensure_one()
        self.line_ids.filtered(lambda line: line.effect_id and line.effect_id.active).write({'selected': True})
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': self.id, 'view_mode': 'form', 'target': 'new'}

    def action_deselect_all(self):
        self.ensure_one()
        self.line_ids.write({'selected': False})
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': self.id, 'view_mode': 'form', 'target': 'new'}

    def action_saldar(self):
        self.ensure_one()
        # The checkbox is persisted on the transient line before this button is
        # evaluated; only valid, still-pending effects can be selected.
        selected = self.line_ids.filtered(lambda line: line.selected and line.effect_id).mapped('effect_id').filtered(
            lambda e: e.active and e.state in ('pending', 'grouped', 'remitted') and not e.currency_id.is_zero(e.amount_pending)
        )
        if not selected:
            raise UserError(_('Selecciona al menos un efecto asociado pendiente de saldar.'))
        if self.remittance_id:
            return self.remittance_id._payment_register_action(selected, _('Saldar seleccionados'))
        if self.group_id:
            return self.group_id._payment_register_action(selected, _('Saldar seleccionados'))
        raise UserError(_('No se ha encontrado la remesa o agrupación de destino.'))


class AccountEffectRemittanceReturnSelectionLine(models.TransientModel):
    _name = 'account.effect.remittance.return.selection.line'
    _description = 'Selección de efectos para devolución'
    _order = 'paid_date, id'

    wizard_id = fields.Many2one('account.effect.remittance.return.selection.wizard', required=True, ondelete='cascade')
    effect_id = fields.Many2one('account.effect', string='Efecto', readonly=True, required=False, ondelete='restrict')
    selected = fields.Boolean(string='Devolver', default=False)
    name = fields.Char(related='effect_id.name', string='Nº Efecto', readonly=True)
    display_label = fields.Char(related='effect_id.display_label', string='Nombre', readonly=True)
    partner_id = fields.Many2one(related='effect_id.partner_id', string='Empresa', readonly=True, store=True)
    paid_date = fields.Date(related='effect_id.paid_date', string='Fecha de saldado', readonly=True)
    amount = fields.Monetary(string='Importe disponible para devolver', compute='_compute_amount', currency_field='currency_id', readonly=True)
    currency_id = fields.Many2one(related='effect_id.currency_id', readonly=True)

    @api.depends('effect_id', 'wizard_id.remittance_id', 'wizard_id.remittance_id.payment_history_ids',
                 'wizard_id.remittance_id.payment_history_ids.allocation_line_ids.amount')
    def _compute_amount(self):
        for line in self:
            remittance = line.wizard_id.remittance_id
            line.amount = remittance._effect_returnable_amount(line.effect_id) if remittance and line.effect_id else 0.0


class AccountEffectRemittanceReturnSelectionWizard(models.TransientModel):
    _name = 'account.effect.remittance.return.selection.wizard'
    _description = 'Seleccionar efectos para devolver'

    remittance_id = fields.Many2one('account.effect.remittance', required=True, readonly=True)
    line_ids = fields.One2many('account.effect.remittance.return.selection.line', 'wizard_id', string='Efectos')
    selected_total = fields.Monetary(string='Total seleccionado', compute='_compute_selected_total', currency_field='currency_id', readonly=True)
    currency_id = fields.Many2one(related='remittance_id.currency_id', readonly=True)

    @api.depends('line_ids.selected', 'line_ids.amount')
    def _compute_selected_total(self):
        for wizard in self:
            wizard.selected_total = sum(wizard.line_ids.filtered('selected').mapped('amount'))

    def action_select_all(self):
        self.ensure_one()
        eligible = self.line_ids.filtered(
            lambda line: line.effect_id and self.remittance_id.currency_id.compare_amounts(line.amount, 0.0) > 0
        )
        eligible.write({'selected': True})
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': self.id, 'view_mode': 'form', 'target': 'new'}

    def action_deselect_all(self):
        self.ensure_one()
        self.line_ids.write({'selected': False})
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': self.id, 'view_mode': 'form', 'target': 'new'}

    @api.model
    def default_get(self, fields_list):
        vals = super().default_get(fields_list)
        remittance_id = self.env.context.get('default_remittance_id') or self.env.context.get('remittance_id')
        remittance = self.env['account.effect.remittance'].browse(remittance_id).exists() if remittance_id else self.env['account.effect.remittance']
        if remittance:
            vals['remittance_id'] = remittance.id
            effects = remittance.effect_ids.filtered(
                lambda effect: not effect.is_container
                and remittance.currency_id.compare_amounts(remittance._effect_returnable_amount(effect), 0.0) > 0
            )
            if 'line_ids' in fields_list:
                vals['line_ids'] = [(0, 0, {'effect_id': effect.id, 'selected': False}) for effect in effects]
        return vals

    def action_configure_return(self):
        self.ensure_one()
        selected = self.line_ids.filtered(lambda line: line.selected and line.effect_id).mapped('effect_id').filtered(
            lambda effect: self.remittance_id.currency_id.compare_amounts(
                self.remittance_id._effect_returnable_amount(effect), 0.0
            ) > 0
        )
        if not selected:
            raise UserError(_('Selecciona al menos un efecto saldado, total o parcialmente, para devolver.'))
        return {
            'name': _('Datos de devolución'),
            'type': 'ir.actions.act_window',
            'res_model': 'account.effect.remittance.return.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_remittance_id': self.remittance_id.id,
                'default_selected_effect_ids': [(6, 0, selected.ids)],
            },
        }


class AccountEffectRemittanceReturnLine(models.TransientModel):
    _name = 'account.effect.remittance.return.line'
    _description = 'Línea de devolución de remesa'
    _order = 'paid_date, id'

    wizard_id = fields.Many2one('account.effect.remittance.return.wizard', required=True, ondelete='cascade')
    effect_id = fields.Many2one('account.effect', string='Efecto', readonly=True, ondelete='restrict')
    selected = fields.Boolean(string='Devolver', default=False)
    name = fields.Char(related='effect_id.name', string='Nº Efecto', readonly=True)
    display_label = fields.Char(related='effect_id.display_label', string='Nombre', readonly=True)
    partner_id = fields.Many2one(related='effect_id.partner_id', string='Empresa', readonly=True, store=True)
    amount = fields.Monetary(compute='_compute_amount_returnable', string='Importe disponible para devolver', readonly=True, currency_field='currency_id')
    paid_date = fields.Date(related='effect_id.paid_date', string='Fecha de saldado', readonly=True)

    @api.depends('effect_id', 'wizard_id.remittance_id.payment_history_ids.type',
                 'wizard_id.remittance_id.payment_history_ids.allocation_line_ids.amount')
    def _compute_amount_returnable(self):
        for line in self:
            remittance = line.wizard_id.remittance_id
            line.amount = remittance._effect_returnable_amount(line.effect_id) if remittance and line.effect_id else 0.0
    currency_id = fields.Many2one(related='effect_id.currency_id', readonly=True)


class AccountEffectRemittanceReturnWizard(models.TransientModel):
    _name = 'account.effect.remittance.return.wizard'
    _description = 'Devolver efectos de remesa'

    remittance_id = fields.Many2one('account.effect.remittance', required=True, readonly=True)
    selected_effect_ids = fields.Many2many('account.effect', string='Efectos seleccionados', readonly=True)
    company_id = fields.Many2one(related='remittance_id.company_id', readonly=True)
    currency_id = fields.Many2one(related='remittance_id.currency_id', readonly=True)
    journal_id = fields.Many2one(
        'account.journal', string='Diario', required=True,
        domain="[('company_id', '=', company_id), ('type', 'in', ('bank', 'cash')), ('default_account_id', '!=', False)]",
    )
    payment_document_id = fields.Many2one('account.effect.payment.document', string='Documento de pago', required=True)
    available_payment_document_ids = fields.Many2many('account.effect.payment.document', compute='_compute_available_payment_documents')
    payment_date = fields.Date(string='Fecha de pago', required=True, default=fields.Date.context_today)
    communication = fields.Char(string='Circular / Concepto')
    total_effect = fields.Monetary(
        string='Total efecto', currency_field='currency_id',
        default=0.0,
    )
    effect_balance = fields.Boolean(string='Cuadre del efecto', default=False)
    effect_expenses = fields.Monetary(string='Gastos', currency_field='currency_id', default=0.0)
    expense_account_id = fields.Many2one(
        'account.account', string='Cuenta de gastos',
        domain="[('company_ids', 'in', company_id), ('deprecated', '=', False)]",
        check_company=True,
    )
    effect_commissions = fields.Monetary(string='Comisiones', currency_field='currency_id', default=0.0)
    commission_account_id = fields.Many2one(
        'account.account', string='Cuenta de comisiones',
        domain="[('company_ids', 'in', company_id), ('deprecated', '=', False)]",
        check_company=True,
    )
    group_bank_entries = fields.Boolean(string='Agrupar apuntes en banco', default=False)
    # These are the only two additional return options; they are independent.
    impute_expenses = fields.Boolean(string='Imputar gastos', default=False)
    create_new_effect = fields.Boolean(string='Crear nuevo efecto', default=False)

    @api.depends('remittance_id')
    def _compute_available_payment_documents(self):
        Document = self.env['account.effect.payment.document']
        for wizard in self:
            wizard.available_payment_document_ids = Document.search([
                ('active', '=', True), ('remesable', '=', True),
            ], order='code, id')

    @api.model
    def _find_account_by_code(self, company, code):
        return self.env['account.account'].search([
            ('code', '=like', code + '%'),
            ('company_ids', 'in', company.id),
            ('deprecated', '=', False),
        ], order='code, id', limit=1)

    @api.onchange('effect_balance')
    def _onchange_effect_balance(self):
        for wizard in self:
            code = '769' if wizard.effect_balance else '626'
            account = wizard._find_account_by_code(wizard.company_id or self.env.company, code)
            if account:
                wizard.expense_account_id = account

    @api.model
    def default_get(self, fields_list):
        vals = super().default_get(fields_list)
        vals.setdefault('payment_date', fields.Date.context_today(self))
        remittance_id = self.env.context.get('default_remittance_id') or self.env.context.get('remittance_id')
        remittance = self.env['account.effect.remittance'].browse(remittance_id).exists() if remittance_id else self.env['account.effect.remittance']
        if remittance:
            vals['remittance_id'] = remittance.id
            selected_ids = self.env.context.get('default_selected_effect_ids') or self.env.context.get('selected_effect_ids')
            if selected_ids:
                # Context may provide the standard [(6, 0, ids)] command.
                if isinstance(selected_ids, list) and selected_ids and isinstance(selected_ids[0], (list, tuple)):
                    selected_ids = selected_ids[-1][2] if selected_ids[-1][0] == 6 else []
                vals['selected_effect_ids'] = [(6, 0, selected_ids)]
                selected_effects = self.env['account.effect'].browse(selected_ids).exists().filtered(
                    lambda effect: not effect.is_container
                    and effect.remittance_id == remittance
                )
                vals['total_effect'] = remittance.currency_id.round(sum(
                    remittance._effect_returnable_amount(effect) for effect in selected_effects
                ))
            # A return is a new bank operation: start with an empty circular.
            # The operator may enter one explicitly and it will be copied to
            # the selected effects by _return_selected_effects().
            vals['communication'] = False
            journal = remittance.bank_journal_id.filtered(lambda item: item.default_account_id)
            if not journal:
                posted_histories = remittance.payment_history_ids.filtered(
                    lambda history: history.type == 'paid' and history.move_id.state == 'posted'
                ).sorted(key=lambda history: (history.date or date.min, history.id), reverse=True)
                for history in posted_histories:
                    journal = (history.payment_ids | history.payment_id).mapped('journal_id').filtered(
                        lambda item: item.company_id == remittance.company_id and item.default_account_id
                    )[:1]
                    if journal:
                        break
            if not journal:
                journal = self.env['account.journal'].search([
                    ('company_id', '=', remittance.company_id.id),
                    ('type', 'in', ('bank', 'cash')),
                    ('default_account_id', '!=', False),
                ], order='type, sequence, id', limit=1)
            if journal:
                vals['journal_id'] = journal.id
            documents = self.env['account.effect.payment.document'].search([
                ('active', '=', True), ('remesable', '=', True),
            ], order='code, id')
            preferred = documents.filtered(lambda item: item.code == 'TR')[:1] or documents[:1]
            if preferred:
                vals['payment_document_id'] = preferred.id
            account_626 = self._find_account_by_code(remittance.company_id, '626')
            if account_626:
                vals.setdefault('expense_account_id', account_626.id)
                vals.setdefault('commission_account_id', account_626.id)
        return vals

    def action_devolver(self):
        self.ensure_one()
        remittance = self.remittance_id
        effects = self.selected_effect_ids.filtered(
            lambda effect: not effect.is_container
            and effect.remittance_id == remittance
            and remittance.currency_id.compare_amounts(remittance._effect_returnable_amount(effect), 0.0) > 0
        )
        if not effects:
            raise UserError(_('Selecciona al menos un efecto saldado, total o parcialmente, para devolver.'))
        return remittance._return_selected_effects(
            effects,
            journal=self.journal_id,
            impute_expenses=self.impute_expenses,
            effect_expenses=self.effect_expenses,
            expense_account=self.expense_account_id,
            effect_commissions=self.effect_commissions,
            commission_account=self.commission_account_id,
            create_new_effect=self.create_new_effect,
            payment_date=self.payment_date,
            communication=self.communication,
            group_bank_entries=self.group_bank_entries,
            payment_document_id=self.payment_document_id.id,
            return_amount=self.total_effect,
        )


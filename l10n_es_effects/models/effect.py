from datetime import date
from odoo import api, fields, models, _
from odoo.tools.misc import format_date
from odoo.exceptions import UserError


def _default_effect_bank_journal(env):
    journals = env['account.journal'].search([
        ('company_id', '=', env.company.id), ('type', '=', 'bank'),
        ('default_account_id', '!=', False),
    ], order='sequence, id')
    return journals[:1].id


def _default_effect_opening_journal(env):
    return env['account.journal'].search([
        ('company_id', '=', env.company.id), ('type', '=', 'general'),
    ], order='sequence, id', limit=1).id


class AccountEffect(models.Model):
    _name = 'account.effect'
    _description = 'Efecto de cartera'
    _rec_name = 'display_label'
    _order = 'effect_number_sort desc, id desc'

    name = fields.Char(string='Nº Efecto', required=True, readonly=True, copy=False, default='/')
    effect_number_sort = fields.Integer(
        string='Orden numérico del efecto', compute='_compute_effect_number_sort',
        store=True, index=True, readonly=True,
    )
    cartera_number = fields.Char(string='Nº Cartera', readonly=True, copy=False, index=True)
    display_label = fields.Char(string='Nombre', compute='_compute_display_labels', store=True)
    display_reference = fields.Char(string='Referencia', compute='_compute_display_labels', store=True)
    display_situation = fields.Char(string='Situación', compute='_compute_display_labels', store=True)
    situation_state = fields.Selection([('pending', 'Pendiente'), ('paid', 'Saldado'), ('returned', 'Devuelto')], string='Situación', compute='_compute_situation_state', store=True)
    container_status_state = fields.Selection([('pending', 'Pendiente'), ('partial', 'Saldada parcialmente'), ('paid', 'Saldada'), ('returned', 'Devuelto')], string='Estado de cartera', compute='_compute_container_status_state', store=False)
    container_editable = fields.Boolean(string='Contenedor editable', compute='_compute_container_controls')
    has_accounting_entries = fields.Boolean(string='Tiene asientos contables', compute='_compute_container_controls')
    has_container_payments = fields.Boolean(string='Tiene pagos de cartera', compute='_compute_container_controls')
    has_manual_payments = fields.Boolean(string='Tiene saldados manuales', compute='_compute_container_controls')
    has_initial_grouping_move = fields.Boolean(string='Tiene asiento inicial', compute='_compute_container_controls')
    has_returnable_effects = fields.Boolean(string='Tiene efectos saldados para devolver', compute='_compute_container_controls')
    situation_ref = fields.Reference(
        selection=[('account.effect.group', 'Agrupación'), ('account.effect.remittance', 'Remesa')],
        string='Situación', compute='_compute_situation_ref', store=False
    )
    invoice_reference = fields.Char(string='Referencia factura', readonly=True)
    company_id = fields.Many2one('res.company', string='Empresa', required=True, readonly=True, default=lambda self: self.env.company)
    partner_id = fields.Many2one('res.partner', string='Empresa')
    display_partner_id = fields.Many2one(
        'res.partner', string='Empresa', compute='_compute_display_partner_id', store=True,
    )
    origin_invoice_id = fields.Many2one(
        'account.move', string='Factura de origen', readonly=True, copy=False, index=True,
        ondelete='set null', check_company=True,
    )
    grouping_account_id = fields.Many2one(
        'account.account', related='container_group_id.grouping_account_id',
        string='Cuenta de agrupación', readonly=False,
        domain="[('deprecated', '=', False), ('reconcile', '=', True), ('company_ids', 'in', company_id)]",
    )
    manual_category = fields.Selection([('employee_tax', 'Empleados y tributos')], string='Categoría manual', index=True, copy=False)
    manual_account_id = fields.Many2one(
        'account.account', string='Cuenta destino',
        domain="[('deprecated', '=', False), ('reconcile', '=', True), ('company_ids', 'in', company_id)]",
        check_company=True, copy=False,
        help='Cuenta contable conciliable que se utilizará al agrupar o saldar este efecto manual.'
    )
    manual_nature = fields.Selection(
        [('ordinary', 'Ordinaria'), ('exceptional', 'Excepcional')],
        string='Naturaleza del efecto manual', default='ordinary', copy=False,
    )
    beneficiary_name = fields.Char(string='Beneficiario / organismo')
    opening_journal_id = fields.Many2one(
        'account.journal', string='Diario de origen',
        domain="[('company_id', '=', company_id), ('type', '=', 'general')]",
        default=lambda self: _default_effect_opening_journal(self.env),
        copy=False,
    )
    opening_move_id = fields.Many2one(
        'account.move', string='Asiento de origen', readonly=True, copy=False,
        ondelete='restrict',
    )
    company_type = fields.Selection([('customer', 'Cliente'), ('supplier', 'Proveedor')], string='Tipo de empresa', required=True, readonly=True, default=lambda self: 'customer' if self.env.context.get('default_company_type') != 'supplier' else 'supplier')
    move_id = fields.Many2one('account.move', string='Factura', readonly=True, index=True)
    move_line_id = fields.Many2one('account.move.line', string='Apunte contable de origen', ondelete='restrict', index=True, check_company=True)
    reference = fields.Char(string='Concepto')
    invoice_name = fields.Char(string='Nombre factura', related='move_id.name', readonly=True)
    due_date = fields.Date(string='Fecha de vencimiento', required=True, index=True)
    effect_type = fields.Selection([
        ('effect', 'Efecto'),
        ('group', 'Agrupación'),
        ('remittance', 'Remesa'),
    ], string='Tipo de efecto', required=True, default='effect')
    bank_journal_id = fields.Many2one(
        'account.journal', string='Diario bancario', domain="[('type', '=', 'bank'), ('company_id', '=', company_id), ('default_account_id', '!=', False)]",
        default=lambda self: _default_effect_bank_journal(self.env),
    )
    partner_bank_id = fields.Many2one('res.partner.bank', string='Cuenta bancaria del diario', readonly=True)
    payment_direction = fields.Selection([('receive', 'Recibir dinero'), ('send', 'Enviar dinero')], string='Tipo de pago', required=True, default=lambda self: 'receive' if self.env.context.get('default_company_type') != 'supplier' else 'send')
    amount = fields.Monetary(string='Total', required=True)
    currency_id = fields.Many2one('res.currency', required=True, default=lambda self: self.env.company.currency_id)
    amount_pending = fields.Monetary(string='Total pendiente', compute='_compute_amount_pending', currency_field='currency_id', store=True)
    payment_state = fields.Selection([('pending', 'Pendiente'), ('partial', 'Parcial'), ('paid', 'Saldado')], string='Estado del pago', compute='_compute_payment_state', store=True)
    paid_date = fields.Date(string='Fecha de saldado', readonly=True, copy=False)
    display_payment_state = fields.Char(string='Estado del pago', compute='_compute_display_payment_state', store=True)
    state = fields.Selection([('pending', 'Pendiente'), ('grouped', 'Agrupado'), ('remitted', 'Remesado'), ('paid', 'Saldado'), ('returned', 'Devuelto'), ('uncollectible', 'Incobrable')], string='Situación', required=True, default='pending', index=True)
    group_id = fields.Many2one('account.effect.group', string='Agrupación', readonly=True, ondelete='set null')
    remittance_id = fields.Many2one('account.effect.remittance', string='Remesa', readonly=True, ondelete='set null')
    adjustment_move_id = fields.Many2one('account.move', string='Asiento de gastos/comisiones', readonly=True, copy=False)
    payment_id = fields.Many2one('account.payment', string='Pago', readonly=True, copy=False)
    payment_move_id = fields.Many2one('account.move', string='Asiento de pago', related='payment_id.move_id', readonly=True)
    payment_history_ids = fields.One2many('account.effect.payment.history', 'effect_id', string='Histórico pagos', readonly=True)
    situation_history_ids = fields.One2many('account.effect.situation.history', 'effect_id', string='Histórico situaciones', readonly=True)
    portfolio_effect_ids = fields.Many2many('account.effect', compute='_compute_portfolio_effects', string='Efectos de la misma Cartera')
    associated_effect_ids = fields.Many2many('account.effect', compute='_compute_associated_effects', string='Efectos agrupados')
    container_payment_history_ids = fields.Many2many('account.effect.container.payment.history', compute='_compute_container_payment_history', string='Histórico Pagos')
    notes = fields.Text(string='Notas')
    active = fields.Boolean(default=True)
    is_container = fields.Boolean(
        string='Registro de cartera',
        default=False,
        readonly=True,
        copy=False,
        index=True,
    )
    is_portfolio_effect = fields.Boolean(
        string='Efecto de la misma cartera',
        default=False,
        readonly=True,
        copy=False,
        index=True,
    )
    return_cancelled = fields.Boolean(string='Devolución anulada', readonly=True, copy=False, default=False, index=True)
    returned_from_effect_id = fields.Many2one(
        'account.effect', string='Devuelto de efecto', readonly=True, copy=False, index=True, ondelete='set null'
    )
    portfolio_chain_id = fields.Many2one(
        'account.effect',
        string='Cartera origen',
        readonly=True,
        copy=False,
        ondelete='cascade',
        index=True,
    )
    container_group_id = fields.Many2one(
        'account.effect.group',
        string='Agrupación representada',
        readonly=True,
        copy=False,
        ondelete='cascade',
    )
    container_remittance_id = fields.Many2one(
        'account.effect.remittance',
        string='Remesa representada',
        readonly=True,
        copy=False,
        ondelete='cascade',
    )

    _sql_constraints = [('move_line_unique', 'unique(move_line_id)', 'Solo puede existir un efecto por vencimiento contable.')]


    @api.depends('partner_id', 'effect_type', 'company_id.partner_id', 'container_remittance_id')
    def _compute_display_partner_id(self):
        for effect in self:
            if effect.effect_type == 'remittance' or effect.container_remittance_id:
                effect.display_partner_id = effect.company_id.partner_id
            else:
                effect.display_partner_id = effect.partner_id

    @api.depends(
        'is_container', 'move_line_id', 'move_line_id.move_id', 'move_line_id.move_id.state',
        'container_group_id', 'container_group_id.state',
        'container_group_id.grouping_move_id', 'container_group_id.grouping_move_ids.state',
        'container_group_id.effect_ids.state', 'container_remittance_id',
        'container_remittance_id.state', 'container_remittance_id.effect_ids.state',
        'container_remittance_id.payment_history_ids.type',
        'container_remittance_id.payment_history_ids.allocation_line_ids.amount',
        'container_remittance_id.payment_history_ids.allocation_line_ids.effect_id',
        'group_id', 'group_id.state', 'group_id.grouping_move_id', 'group_id.grouping_move_ids.state',
        'remittance_id', 'remittance_id.state', 'remittance_id.effect_ids.state',
        'payment_id', 'payment_id.move_id.state', 'payment_history_ids.move_id.state',
        'payment_history_ids.operation_type', 'payment_history_ids.is_reversed',
        'container_payment_history_ids.type', 'container_payment_history_ids.move_id.state',
        'adjustment_move_id.state', 'payment_move_id.state',
        'remittance_id.has_returnable_effects', 'container_remittance_id.has_returnable_effects',
    )
    def _compute_container_controls(self):
        for effect in self:
            group = effect.container_group_id or effect.group_id
            remittance = effect.container_remittance_id or effect.remittance_id
            effect.container_editable = bool(
                (effect.is_container and (
                    (group and group.state == 'draft')
                    or (remittance and remittance.state == 'draft')
                ))
                or (not effect.is_container and effect.state == 'pending'
                    and not effect.group_id and not effect.remittance_id
                    and not effect.payment_id)
            )
            effect.has_initial_grouping_move = bool(
                (group and group._grouping_move_is_valid())
                or (remittance and remittance._initial_move_is_valid())
            )
            histories = effect.container_payment_history_ids
            if remittance:
                histories |= remittance.payment_history_ids
            if group:
                histories |= group.all_payment_history_ids
            moves = effect.payment_move_id | effect.adjustment_move_id | effect.opening_move_id
            if effect.move_line_id:
                moves |= effect.move_line_id.move_id
            moves |= effect.payment_history_ids.mapped('move_id')
            moves |= histories.mapped('move_id')
            if group:
                moves |= group.grouping_move_id | group.grouping_move_ids
            if remittance:
                moves |= remittance.effect_ids.mapped('group_id.grouping_move_id')
                moves |= remittance.effect_ids.mapped('group_id.grouping_move_ids')
                moves |= self.env['account.move'].search([('effect_remittance_id', '=', remittance.id)])
            # Keep the accounting smart button available for audit even when
            # an original move has been cancelled and replaced by a reversal.
            effect.has_accounting_entries = bool(moves)
            paid_histories = histories.filtered(lambda history: history.type == 'paid')
            effect.has_container_payments = bool(
                paid_histories.filtered(lambda history: history.move_id and history.move_id.state == 'posted')
                or (effect.payment_id and effect.payment_id.state not in ('draft', 'canceled'))
            )
            effect.has_manual_payments = bool(effect.payment_history_ids.filtered(
                lambda history: history.operation_type == 'paid'
                and history.move_id and history.move_id.state == 'posted' and not history.is_reversed
            ))
            effect.has_returnable_effects = bool(remittance and remittance.has_returnable_effects)

    @api.depends('name')
    def _compute_effect_number_sort(self):
        for effect in self:
            try:
                effect.effect_number_sort = int(effect.name)
            except (TypeError, ValueError):
                effect.effect_number_sort = 0

    @api.model
    def _next_effect_number(self):
        """Allocate a globally unique, monotonic Nº Efecto.

        Repair a sequence counter that was reset or left behind by an upgrade
        before allocating the next value. The sequence row lock serializes
        concurrent allocations across users and workers.
        """
        Sequence = self.env['ir.sequence'].sudo()
        sequence = Sequence.search([
            ('code', '=', 'account.effect'), ('company_id', '=', False),
        ], limit=1) or Sequence.search([('code', '=', 'account.effect')], limit=1)
        if not sequence:
            raise UserError(_('No está configurada la secuencia Nº Efecto. Actualiza los datos del módulo.'))

        self.env.cr.execute(
            'SELECT id FROM ir_sequence WHERE id = %s FOR UPDATE',
            [sequence.id],
        )
        # All individual effects and synthetic group/remittance records are
        # account.effect rows, so this maximum covers the complete namespace.
        self.env.cr.execute("""
            SELECT MAX(name::bigint)
              FROM account_effect
             WHERE name ~ '^[0-9]+$'
        """)
        max_existing = self.env.cr.fetchone()[0] or 0
        sequence.invalidate_recordset(['number_next', 'number_next_actual'])
        current_next = int(sequence.number_next_actual or sequence.number_next or 1)
        minimum_next = int(max_existing) + 1
        if current_next < minimum_next:
            sequence.number_next_actual = minimum_next
        return sequence.next_by_id() or '/'

    def _next_cartera_number(self):
        """Allocate a shared, monotonic Nº Cartera for groups and remittances.

        Nº Efecto itself is allocated by the account.effect sequence for every
        individual effect and every synthetic group/remittance ficha. Before asking
        ir.sequence for the next number, align it with the highest number that
        already exists in the database (important when upgrading older builds).
        """
        Sequence = self.env['ir.sequence'].sudo()
        sequence = Sequence.search([
            ('code', '=', 'account.effect.cartera'), ('company_id', '=', False),
        ], limit=1) or Sequence.search([('code', '=', 'account.effect.cartera')], limit=1)
        if not sequence:
            raise UserError(_('No está configurada la secuencia Nº Cartera. Actualiza los datos del módulo.'))
        # This sequence is owned by the cartera module and is global across
        # groups and remittances. Use sudo so ordinary accounting users can
        # allocate it without needing administration rights on ir.sequence.
        # Lock it before reading the records so concurrent creates serialize.
        self.env.cr.execute('SELECT id FROM ir_sequence WHERE id = %s FOR UPDATE', [sequence.id])
        existing_values = (
            self.env['account.effect.group'].sudo().search([('cartera_number', 'not in', (False, '/', ''))]).mapped('cartera_number')
            + self.env['account.effect.remittance'].sudo().search([('cartera_number', 'not in', (False, '/', ''))]).mapped('cartera_number')
        )
        numeric_values = []
        for value in existing_values:
            try:
                numeric_values.append(int(value))
            except (TypeError, ValueError):
                continue
        # Keep the sequence monotonic. Never move it backwards: deleted or
        # cancelled containers must not cause an already-issued number to be
        # reused. Also repair the counter if an older build left it behind.
        minimum_next = max(numeric_values or [0]) + 1
        sequence.invalidate_recordset(['number_next', 'number_next_actual'])
        current_next = int(sequence.number_next_actual or sequence.number_next or 1)
        if current_next < minimum_next:
            sequence.number_next_actual = minimum_next
        return sequence.next_by_id() or '/'

    @api.onchange('bank_journal_id')
    def _onchange_bank_journal_id(self):
        for effect in self:
            effect.partner_bank_id = effect.bank_journal_id.bank_account_id if effect.bank_journal_id else False

    @api.onchange('effect_type')
    def _onchange_effect_type(self):
        for effect in self:
            if effect.effect_type != 'effect':
                effect.move_id = False
                effect.partner_id = False if effect.effect_type == 'remittance' else effect.partner_id
                effect.amount = 0.0
                effect.invoice_reference = False
                effect.reference = False
            if effect.effect_type == 'effect' and not effect.due_date:
                effect.due_date = fields.Date.context_today(self)

    @api.onchange('move_line_id')
    def _onchange_move_line_id(self):
        for effect in self:
            line = effect.move_line_id
            if not line or effect.is_container or effect.is_portfolio_effect:
                continue
            if line.company_id:
                effect.company_id = line.company_id
            effect.manual_account_id = line.account_id
            effect.partner_id = line.partner_id or effect.partner_id
            effect.currency_id = line.currency_id or line.company_id.currency_id
            residual = line.amount_residual_currency if line.currency_id and line.currency_id != line.company_id.currency_id else line.amount_residual
            effect.amount = residual
            effect.company_type = 'customer' if line.account_type == 'asset_receivable' else 'supplier'
            effect.payment_direction = 'receive' if residual > 0 else 'send'
            effect.due_date = line.date_maturity or line.move_id.invoice_date_due or line.move_id.date
            if not effect.reference:
                effect.reference = line.move_id.ref or line.name or line.move_id.name


    @api.model
    def _reclaim_effect_sequence_tail(self, removed_names):
        """Reuse only a just-deleted, contiguous tail of effect numbers.

        This avoids gaps caused by cancelling the latest temporary effects,
        while never renumbering existing effects or reusing a number when a
        later effect has already been issued.
        """
        numbers = []
        for value in removed_names or []:
            try:
                numbers.append(int(value))
            except (TypeError, ValueError):
                continue
        numbers = sorted(set(numbers))
        if not numbers or numbers != list(range(numbers[0], numbers[-1] + 1)):
            return False
        Sequence = self.env['ir.sequence'].sudo()
        sequence = Sequence.search([
            ('code', '=', 'account.effect'), ('company_id', '=', False),
        ], limit=1) or Sequence.search([('code', '=', 'account.effect')], limit=1)
        if not sequence:
            return False
        # Serialize allocation/reclamation against concurrent effect creation.
        self.env.cr.execute('SELECT id FROM ir_sequence WHERE id = %s FOR UPDATE', [sequence.id])
        sequence.invalidate_recordset(['number_next'])
        current_next = int(sequence.number_next or 1)
        if current_next != numbers[-1] + 1:
            return False
        remaining_names = self.sudo().search([
            ('name', 'not in', ('/', False)),
        ]).mapped('name')
        remaining_numbers = []
        for value in remaining_names:
            try:
                remaining_numbers.append(int(value))
            except (TypeError, ValueError):
                continue
        if remaining_numbers and max(remaining_numbers) >= numbers[0]:
            return False
        sequence.write({'number_next': numbers[0]})
        return True

    @api.model_create_multi
    def create(self, vals_list):
        records = self.browse()
        effect_vals = []
        for vals in vals_list:
            if vals.get('move_id') and not vals.get('origin_invoice_id'):
                linked_move = self.env['account.move'].browse(vals['move_id']).exists()
                if linked_move and linked_move.move_type in ('out_invoice', 'in_invoice', 'out_refund', 'in_refund', 'out_receipt', 'in_receipt'):
                    vals['origin_invoice_id'] = linked_move.id
            effect_type = vals.get('effect_type', 'effect')
            is_container = bool(vals.get('is_container'))
            if effect_type != 'effect' and not is_container:
                container_vals = {
                    'company_id': vals.get('company_id') or self.env.company.id,
                    'company_type': vals.get('company_type') or 'customer',
                    'currency_id': vals.get('currency_id') or self.env.company.currency_id.id,
                    'date': vals.get('due_date') or fields.Date.context_today(self),
                    'due_date': vals.get('due_date') or fields.Date.context_today(self),
                    'payment_direction': vals.get('payment_direction') or ('receive' if (vals.get('company_type') or 'customer') == 'customer' else 'send'),
                    'reference': vals.get('reference') or False,
                    'notes': vals.get('notes') or False,
                    'partner_id': vals.get('partner_id') or False,
                }
                # Preserve the group/remittance model default when the user did
                # not specify a bank; an explicit False would defeat its default.
                if vals.get('bank_journal_id'):
                    container_vals['bank_journal_id'] = vals['bank_journal_id']
                if vals.get('partner_bank_id'):
                    container_vals['partner_bank_id'] = vals['partner_bank_id']
                if effect_type == 'group':
                    container = self.env['account.effect.group'].create(container_vals)
                else:
                    container_vals.pop('partner_id', None)
                    container_vals['company_type'] = vals.get('company_type') or False
                    container = self.env['account.effect.remittance'].create(container_vals)
                records |= container.container_effect_id
                continue
            if not is_container and not vals.get('partner_id') and not vals.get('manual_category'):
                raise UserError(_('Indica el cliente o proveedor.'))
            if vals.get('manual_category') == 'employee_tax':
                vals.setdefault('company_type', 'supplier')
                vals.setdefault('payment_direction', 'send')
                vals.setdefault('reference', vals.get('beneficiary_name') or _('Pago manual'))

            # Manual effects can exist independently from an accounting
            # move line. They store the third party, amount, maturity and
            # conciliable balance account, but do not post an opening or
            # counterpart entry when created.
            if (
                not is_container
                and (vals.get('effect_type') or 'effect') == 'effect'
                and not vals.get('move_id')
                and not vals.get('is_portfolio_effect')
                and not vals.get('portfolio_chain_id')
                and not self.env.context.get('cartera_skip_manual_opening')
            ):
                company_id = vals.get('company_id') or self.env.company.id
                vals.setdefault('company_id', company_id)
                source_id = vals.get('move_line_id')
                if source_id:
                    source = self.env['account.move.line'].browse(source_id).exists()
                    if not source or source.move_id.state != 'posted' or source.company_id.id != company_id:
                        raise UserError(_('El apunte contable de origen debe estar publicado y pertenecer a la compañía del efecto.'))
                    if source.reconciled or not source.account_id.reconcile or source.account_id.deprecated:
                        raise UserError(_('El apunte de origen debe estar abierto y pertenecer a una cuenta que permita conciliación.'))
                    if source.partner_id and vals.get('partner_id') and source.partner_id.id != vals.get('partner_id'):
                        raise UserError(_('El tercero del efecto no coincide con el apunte contable de origen.'))
                    if source.partner_id and not vals.get('partner_id'):
                        vals['partner_id'] = source.partner_id.id
                    source_currency = source.currency_id or source.company_id.currency_id
                    effect_currency = self.env['res.currency'].browse(vals.get('currency_id')) if vals.get('currency_id') else source_currency
                    vals.setdefault('currency_id', source_currency.id)
                    residual = source.amount_residual_currency if source.currency_id and source.currency_id != source.company_id.currency_id else source.amount_residual
                    if effect_currency != source_currency:
                        raise UserError(_('La moneda del efecto debe coincidir con la moneda del apunte contable.'))
                    amount = vals.get('amount') or 0.0
                    if source_currency.compare_amounts(abs(residual), 0.0) <= 0:
                        raise UserError(_('El apunte contable seleccionado no tiene saldo pendiente.'))
                    if source_currency.compare_amounts(abs(amount), abs(residual)) != 0:
                        raise UserError(_('El importe del efecto debe coincidir con el saldo pendiente completo del apunte contable. Los pagos parciales se registrarán al saldar el efecto.'))
                    duplicate = self.search([('move_line_id', '=', source.id)], limit=1)
                    if duplicate:
                        raise UserError(_('El apunte contable ya está vinculado al efecto %s.') % duplicate.display_name)
                    vals['manual_account_id'] = source.account_id.id
                    vals['company_type'] = 'customer' if source.account_type == 'asset_receivable' else 'supplier'
                    vals['payment_direction'] = 'receive' if residual > 0 else 'send'
                else:
                    account = self.env['account.account'].browse(vals.get('manual_account_id')).exists()
                    if not account:
                        raise UserError(_('Selecciona la cuenta destino del efecto manual.'))
                    if account.deprecated or not account.reconcile:
                        raise UserError(_('La cuenta destino debe estar activa y permitir conciliación.'))
                    if account.company_ids and self.env['res.company'].browse(company_id) not in account.company_ids:
                        raise UserError(_('La cuenta destino no pertenece a la compañía del efecto.'))
                    if (vals.get('amount') or 0.0) <= 0:
                        raise UserError(_('El total del efecto debe ser superior a cero.'))
                    company_type = vals.get('company_type') or 'customer'
                    vals['company_type'] = company_type
                    vals.setdefault('payment_direction', 'receive' if company_type == 'customer' else 'send')

            if vals.get('name', '/') == '/':
                vals['name'] = self._next_effect_number()

            # For an invoice-linked effect, the circular/reference is the
            # unique Nº Efecto allocated above. Keep the invoice number in its
            # dedicated invoice fields; never use payment_reference as circular.
            if vals.get('move_id'):
                linked_move = self.env['account.move'].browse(vals['move_id']).exists()
                if linked_move:
                    vals['reference'] = vals['name']
                    if not vals.get('invoice_reference'):
                        vals['invoice_reference'] = (
                            linked_move.name or linked_move.ref or linked_move.display_name
                        )
            records |= super(AccountEffect, self).create(vals)
        # Invoice effects resolve their invoice maturity line. Manual effects
        # already point to an existing account.move.line; no opening move is
        # generated when they are created.
        # A continuation created after a partial settlement deliberately has
        # no move_line_id: its accounting maturity remains the original line,
        # already linked to the first effect in the chain.  Do not resolve the
        # invoice line again for these dependent effects, or the unique
        # move_line_id constraint will reject the continuation as a duplicate.
        for effect in records.filtered(
            lambda item: not item.is_container
            and not item.is_portfolio_effect
            and not item.portfolio_chain_id
            and not item.move_line_id
        ):
            if effect.move_id:
                effect._resolve_invoice_source_line()
        bank_synced_effects = records.filtered(
            lambda effect: not effect.is_container and not effect.is_portfolio_effect
            and effect.effect_type == 'effect' and effect.bank_journal_id
        )
        for effect in bank_synced_effects:
            bank_id = effect.bank_journal_id.bank_account_id.id or False
            if effect.partner_bank_id.id != bank_id:
                super(AccountEffect, effect).write({'partner_bank_id': bank_id})

        for effect in records:
            effect._log_situation(effect.state, _('Efecto creado'))
        return records

    def _resolve_invoice_source_line(self, force=False):
        """Find and attach the open receivable/payable line for an invoice effect.

        ``force`` is used by grouping when an older effect points to a line that
        has since been reconciled or replaced. It re-evaluates the invoice's
        currently open payment-term lines rather than trusting that stale link.
        """
        self.ensure_one()
        current = self.move_line_id
        if current and not force and not current.reconciled:
            residual = abs(current.amount_residual_currency if current.currency_id and current.currency_id != self.company_id.currency_id else current.amount_residual)
            if not self.currency_id.is_zero(residual):
                return current
        if not self.move_id:
            return current if current and not current.reconciled else self.env['account.move.line']

        account_type = 'asset_receivable' if self.company_type == 'customer' else 'liability_payable'
        candidates = self.move_id.line_ids.filtered(lambda line:
            line.account_id.account_type == account_type
            and not line.reconciled
            and (not self.partner_id or line.partner_id == self.partner_id)
            and not self.company_id.currency_id.is_zero(line.amount_residual)
        )
        if self.due_date:
            due_matches = candidates.filtered(lambda line:
                (line.date_maturity or self.move_id.invoice_date_due or self.move_id.invoice_date) == self.due_date
            )
            if due_matches:
                candidates = due_matches

        expected = self._settlement_pending_amount() or abs(self.amount)
        exact = candidates.filtered(lambda line:
            self.currency_id.compare_amounts(
                abs(line.amount_residual_currency if line.currency_id and line.currency_id != self.company_id.currency_id else line.amount_residual),
                expected,
            ) == 0
        )
        if len(exact) == 1:
            source = exact
        elif len(candidates) == 1:
            source = candidates
        else:
            raise UserError(_(
                'El efecto %(effect)s no tiene un vencimiento contable abierto y único en la factura %(invoice)s. '
                'Revisa la fecha, el importe y los vencimientos sin conciliar.'
            ) % {'invoice': self.move_id.display_name, 'effect': self.display_name})

        existing = self.search([('move_line_id', '=', source.id), ('id', '!=', self.id)], limit=1)
        if existing:
            raise UserError(_(
                'El vencimiento %(line)s de la factura %(invoice)s ya está asociado al efecto %(effect)s.'
            ) % {'line': source.display_name, 'invoice': self.move_id.display_name, 'effect': existing.display_name})
        self.with_context(cartera_internal_effect_line=True).write({'move_line_id': source.id})
        return source

    def _ensure_manual_open_item_line(self):
        """Recover the receivable/payable line from an existing manual opening move.

        Older/manual records may retain their opening move while their move_line_id
        relation is empty. Re-link that line before grouping instead of asking the
        user to recreate the effect or posting a duplicate opening entry.
        """
        self.ensure_one()
        if (
            self.move_line_id
            and not self.move_line_id.reconciled
            and self.move_line_id.move_id.state == 'posted'
        ):
            return self.move_line_id
        move = self.opening_move_id
        if not move or move.state != 'posted':
            return self.env['account.move.line']
        candidates = move.line_ids.filtered(lambda line:
            line.effect_id == self
            and not line.reconciled
            and line.account_id.reconcile
            and (not self.partner_id or line.partner_id == self.partner_id)
        )
        if len(candidates) == 1:
            self.with_context(cartera_internal_effect_line=True).write({'move_line_id': candidates.id})
            return candidates
        return self.env['account.move.line']

    def _manual_offset_account(self):
        """Legacy helper used only to maintain opening moves from older versions."""
        self.ensure_one()
        if self.company_type == 'customer':
            code = '778' if self.manual_nature == 'exceptional' else '769'
        else:
            code = '678' if self.manual_nature == 'exceptional' else '669'
        Account = self.env['account.account']
        accounts = Account.search([
            ('code', '=like', code + '%'),
            ('deprecated', '=', False),
            ('company_ids', 'in', self.company_id.id),
        ], order='code, id')
        exact = accounts.filtered(lambda account: account.code == code)[:1]
        account = exact or accounts[:1]
        if not account:
            raise UserError(_(
                'No existe la cuenta %(code)s en el plan contable de %(company)s. '
                'Configura esa cuenta antes de crear el efecto manual.'
            ) % {'code': code, 'company': self.company_id.display_name})
        if account.deprecated:
            raise UserError(_('La cuenta automática %s está obsoleta.') % account.display_name)
        return account

    def _create_manual_opening_move(self, force_rebuild=False):
        """Maintain legacy opening moves; new manual effects use an existing item."""
        self.ensure_one()
        if self.is_container or self.is_portfolio_effect or self.move_id:
            return self.opening_move_id
        # A manually selected source line is an existing accounting origin,
        # not a line generated by this effect. Never replace it or manufacture
        # a new 669/769/678/778 entry if that source later changes status.
        if self.move_line_id and self.move_line_id.move_id != self.opening_move_id:
            if self.move_line_id.move_id.state != 'posted' or self.move_line_id.reconciled:
                raise UserError(_('El apunte contable de origen ya no está abierto. No se generará un asiento sustitutorio.'))
            if self.manual_account_id and self.move_line_id.account_id != self.manual_account_id:
                raise UserError(_('La cuenta del efecto ya no coincide con su apunte contable de origen.'))
            return self.opening_move_id

        existing_move = self.opening_move_id
        if not existing_move:
            raise UserError(_('El módulo no genera asientos de origen para efectos manuales. Vincula el efecto a un apunte contable existente y publicado.'))
        if force_rebuild and existing_move:
            if existing_move.state == 'posted':
                if existing_move.line_ids.filtered('reconciled'):
                    raise UserError(_('No se puede modificar el asiento de origen porque ya tiene apuntes conciliados. Anula primero los saldados.'))
                existing_move.button_draft()
            elif existing_move.state == 'cancel':
                existing_move.button_draft()
            elif existing_move.state != 'draft':
                raise UserError(_('El asiento de origen del efecto no se puede actualizar en su estado actual.'))
            self.with_context(cartera_internal_effect_line=True).write({'move_line_id': False})
        else:
            if self.move_line_id and not self.move_line_id.reconciled and self.move_line_id.move_id.state == 'posted':
                return self.opening_move_id
            if self.move_line_id and self.move_line_id.move_id.state != 'posted':
                self.with_context(cartera_internal_effect_line=True).write({'move_line_id': False})
            if self.opening_move_id:
                recovered_line = self._ensure_manual_open_item_line()
                if recovered_line:
                    return self.opening_move_id
                if self.opening_move_id.state == 'posted':
                    raise UserError(_('El asiento de origen del efecto %s existe, pero no contiene una línea abierta recuperable.') % self.display_name)
                if self.opening_move_id.state != 'cancel':
                    raise UserError(_('El asiento de origen del efecto %s no está publicado.') % self.display_name)
                self.with_context(cartera_internal_effect_line=True).write({'opening_move_id': False})
                existing_move = self.env['account.move']

        account = self.manual_account_id
        if not account:
            # Compatibility for legacy records: the open item identifies the
            # balance account, even though the old counterpart field is gone.
            if self.move_line_id:
                account = self.move_line_id.account_id
            elif existing_move:
                candidates = existing_move.line_ids.filtered(
                    lambda line: line.effect_id == self and line.account_id.reconcile
                )
                account = candidates[:1].account_id if len(candidates) == 1 else self.env['account.account']
        if not account:
            raise UserError(_('Selecciona la cuenta de balance del efecto manual.'))
        if account.deprecated or not account.reconcile:
            raise UserError(_('La cuenta %s debe estar activa y permitir conciliación.') % account.display_name)
        if account.company_ids and self.company_id not in account.company_ids:
            raise UserError(_('La cuenta %s no pertenece a la compañía %s.') % (account.display_name, self.company_id.display_name))

        offset = self._manual_offset_account()
        if offset == account:
            raise UserError(_('La cuenta automática %s no puede ser la misma que la cuenta del efecto.') % offset.display_name)
        journal = self.opening_journal_id or self.env['account.journal'].search([
            ('company_id', '=', self.company_id.id), ('type', '=', 'general'),
        ], order='sequence, id', limit=1)
        if not journal or journal.company_id != self.company_id or journal.type != 'general':
            raise UserError(_('Configura un diario de operaciones varias de la misma compañía para el asiento original.'))

        company_currency = self.company_id.currency_id
        accounting_date = existing_move.date if existing_move else fields.Date.context_today(self)
        amount_company = self.currency_id._convert(
            self.amount, company_currency, self.company_id, accounting_date, round=True,
        ) if self.currency_id != company_currency else self.amount
        is_receivable = self.company_type == 'customer'
        # Customer right: debit the selected balance account / credit income.
        # Supplier obligation: debit expense / credit the selected balance account.
        balance_debit = amount_company if is_receivable else 0.0
        balance_credit = 0.0 if is_receivable else amount_company
        balance_currency = self.amount if is_receivable else -self.amount
        offset_debit = 0.0 if is_receivable else amount_company
        offset_credit = amount_company if is_receivable else 0.0
        offset_currency = -self.amount if is_receivable else self.amount
        line_values = [
            (0, 0, {
                'name': self.reference or _('Efecto manual nº %s') % self.name,
                'account_id': account.id,
                'partner_id': self.partner_id.id if self.partner_id else False,
                'currency_id': self.currency_id.id,
                'amount_currency': balance_currency,
                'debit': balance_debit,
                'credit': balance_credit,
                'date_maturity': self.due_date,
                'effect_id': self.id,
            }),
            (0, 0, {
                'name': self.reference or _('Cuenta PGC automática %s') % offset.code,
                'account_id': offset.id,
                'partner_id': self.partner_id.id if self.partner_id else False,
                'currency_id': self.currency_id.id,
                'amount_currency': offset_currency,
                'debit': offset_debit,
                'credit': offset_credit,
            }),
        ]
        move_vals = {
            'move_type': 'entry',
            'date': accounting_date,
            'journal_id': journal.id,
            'ref': _('Efecto manual nº %s') % self.name,
        }
        if existing_move:
            existing_move.write(dict(move_vals, line_ids=[(5, 0, 0)] + line_values))
            move = existing_move
        else:
            move = self.env['account.move'].create(dict(move_vals, line_ids=line_values))
        move.action_post()
        source = move.line_ids.filtered(lambda line: line.effect_id == self)[:1]
        if not source or source.reconciled:
            raise UserError(_('No se ha podido crear un vencimiento contable abierto para el efecto manual.'))
        self.with_context(cartera_internal_effect_line=True).write({
            'opening_move_id': move.id,
            'move_line_id': source.id,
            'manual_account_id': account.id,
        })
        return move

    def write(self, vals):
        if self.env.context.get('cartera_internal_effect_line'):
            return super().write(vals)
        # Internal synchronization updates the portfolio projection, not the
        # grouping/remittance itself. User edits are always propagated while a
        # container is pending; no special edit-mode action/context is needed.
        if self.env.context.get('cartera_sync_container'):
            return super().write(vals)

        vals = dict(vals)
        if 'bank_journal_id' in vals and 'partner_bank_id' not in vals:
            journal = self.env['account.journal'].browse(vals.get('bank_journal_id')).exists()
            vals['partner_bank_id'] = journal.bank_account_id.id if journal and journal.bank_account_id else False
        external_manual_sources = self.filtered(
            lambda effect: not effect.move_id and effect.move_line_id
            and effect.move_line_id.move_id != effect.opening_move_id
            and not effect.is_container and not effect.is_portfolio_effect
        )
        if external_manual_sources:
            if 'move_line_id' in vals:
                raise UserError(_('El apunte contable de origen de un efecto manual no se puede sustituir.'))
            for effect in external_manual_sources:
                source = effect.move_line_id
                if 'manual_account_id' in vals and vals['manual_account_id'] != source.account_id.id:
                    raise UserError(_('La cuenta del efecto debe seguir siendo la cuenta del apunte contable de origen.'))
                if 'partner_id' in vals and source.partner_id and vals['partner_id'] != source.partner_id.id:
                    raise UserError(_('El tercero no puede cambiarse porque el apunte contable de origen ya tiene otro tercero.'))
                if 'company_type' in vals:
                    residual = source.amount_residual_currency if source.currency_id and source.currency_id != source.company_id.currency_id else source.amount_residual
                    expected_type = 'customer' if residual > 0 else 'supplier'
                    if vals['company_type'] != expected_type:
                        raise UserError(_('El tipo de efecto viene determinado por el signo del saldo contable de origen.'))
        manual_source_fields = {
            'manual_account_id', 'manual_nature', 'amount', 'due_date', 'partner_id',
            'company_type', 'currency_id', 'reference', 'opening_journal_id',
        }
        rebuild_manual = bool(manual_source_fields.intersection(vals))
        manual_records = self.filtered(lambda effect: not effect.is_container and not effect.is_portfolio_effect and not effect.move_id and effect.manual_account_id)
        if rebuild_manual:
            if 'manual_account_id' in vals and not vals['manual_account_id'] and manual_records:
                raise UserError(_('Un efecto manual debe conservar una cuenta de balance seleccionada.'))
            for effect in manual_records:
                active_histories = effect.payment_history_ids.filtered(
                    lambda history: history.move_id and history.move_id.state == 'posted' and not history.is_reversed
                )
                if effect.group_id or effect.remittance_id or effect.state != 'pending' or active_histories:
                    raise UserError(_('No se puede cambiar la cuenta, el importe o los datos contables de un efecto manual después de agruparlo, remesarlo o saldarlo.'))
        previous_groups = self.mapped('group_id') if 'group_id' in vals else self.env['account.effect.group']
        for effect in self.filtered('is_container'):
            container_vals = {}
            for field_name in ('due_date', 'reference', 'bank_journal_id', 'partner_bank_id', 'company_type', 'partner_id', 'grouping_account_id'):
                if field_name in vals and (field_name != 'grouping_account_id' or effect.container_group_id):
                    container_vals[field_name] = vals[field_name]
            if not container_vals:
                continue
            if effect.container_group_id:
                group = effect.container_group_id
                if group.state not in ('draft', 'partial'):
                    raise UserError(_('Solo se pueden modificar los datos de una agrupación pendiente o parcialmente saldada.'))
                group.write(container_vals)
            elif effect.container_remittance_id:
                remittance = effect.container_remittance_id
                if remittance.state != 'draft':
                    raise UserError(_('Solo se pueden modificar los datos de una remesa pendiente.'))
                # The partner of a remittance is the company, never a single customer.
                remittance.write({key: value for key, value in container_vals.items() if key != 'partner_id'})
                remittance._compute_totals()
                remittance._sync_container_effect()

            # The container record is a projection of the real business object;
            # its fields are refreshed by _sync_container_effect().
            for field_name in ('due_date', 'reference', 'bank_journal_id', 'partner_bank_id', 'company_type', 'partner_id', 'grouping_account_id'):
                vals.pop(field_name, None)

        result = super().write(vals)

        # New manual effects never create an opening/counterpart move on save.
        # _create_manual_opening_move remains only as a compatibility helper
        # for historical records that already have an opening_move_id.

        # Adding or moving effects into a draft grouping triggers the initial
        # accounting entry automatically when a bank/cash journal is available.
        if 'group_id' in vals:
            new_groups = self.mapped('group_id').filtered(lambda group: group and group.state in ('draft', 'partial', 'remitted'))
            affected_groups = (previous_groups | new_groups).filtered(lambda group: group and group.state in ('draft', 'partial', 'remitted'))
            affected_groups._ensure_grouping_move()
            for group in affected_groups:
                group._compute_totals()
                group._sync_container_effect()
        return result

    @api.depends('portfolio_chain_id', 'portfolio_chain_id.amount', 'portfolio_chain_id.state', 'active', 'container_group_id', 'container_remittance_id')
    def _compute_portfolio_effects(self):
        for effect in self:
            if effect.portfolio_chain_id:
                root = effect.portfolio_chain_id
                effects = (root | self.search([('portfolio_chain_id', '=', root.id), ('active', '=', True)])).exists()
            elif effect.is_container and effect.container_remittance_id:
                effects = effect
            elif effect.is_container and effect.container_group_id:
                effects = self.search([
                    ('container_group_id', '=', effect.container_group_id.id),
                    ('active', '=', True),
                ])
            elif effect.remittance_id:
                effects = effect.remittance_id.container_effect_id or self.browse()
            elif effect.group_id:
                effects = self.search([
                    ('container_group_id', '=', effect.group_id.id),
                    ('active', '=', True),
                ])
            else:
                effects = self.browse()
            effect.portfolio_effect_ids = effects

    def _compute_container_payment_history(self):
        history_model = self.env['account.effect.container.payment.history']
        for effect in self:
            history = history_model
            if effect.is_container and effect.container_remittance_id:
                history |= effect.container_remittance_id.payment_history_ids
            elif effect.is_container and effect.container_group_id:
                history |= effect.container_group_id.all_payment_history_ids
            else:
                if effect.remittance_id:
                    history |= effect.remittance_id.payment_history_ids.filtered(
                        lambda item: effect in item.effect_ids
                    )
                if effect.group_id:
                    history |= effect.group_id.all_payment_history_ids.filtered(
                        lambda item: effect in item.effect_ids
                    )
            effect.container_payment_history_ids = history

    def _compute_associated_effects(self):
        for effect in self:
            if effect.is_container and effect.container_remittance_id:
                effects = effect.container_remittance_id.effect_ids.filtered(lambda e: not e.is_container)
            elif effect.is_container and effect.container_group_id:
                effects = effect.container_group_id.effect_ids.filtered(lambda e: not e.is_container)
            elif effect.remittance_id:
                effects = effect.remittance_id.effect_ids.filtered(lambda e: not e.is_container)
            elif effect.group_id:
                effects = effect.group_id.effect_ids.filtered(lambda e: not e.is_container)
            else:
                effects = self.browse()
            effect.associated_effect_ids = effects

    @api.depends(
        'is_container', 'is_portfolio_effect',
        'group_id', 'group_id.cartera_number',
        'remittance_id', 'remittance_id.cartera_number',
    )
    def _compute_situation_ref(self):
        """Show the parent link only on genuine child effects.

        Synthetic portfolio rows represent a group/remittance themselves; they
        must never say that they belong to the same container they represent.
        """
        for effect in self:
            situation = False
            if not effect.is_container and not effect.is_portfolio_effect:
                if effect.remittance_id:
                    situation = 'account.effect.remittance,%s' % effect.remittance_id.id
                elif effect.group_id:
                    situation = 'account.effect.group,%s' % effect.group_id.id
            effect.situation_ref = situation

    @api.depends('state', 'is_container', 'group_id', 'group_id.cartera_number', 'group_id.date', 'remittance_id', 'remittance_id.cartera_number', 'remittance_id.date', 'container_group_id.state', 'container_group_id.cartera_number', 'container_remittance_id.state', 'container_remittance_id.cartera_number')
    def _compute_situation_state(self):
        for effect in self:
            if effect.is_container and effect.container_remittance_id:
                effect.situation_state = 'paid' if effect.container_remittance_id.state == 'paid' else 'pending'
            elif effect.is_container and effect.container_group_id:
                effect.situation_state = 'paid' if effect.container_group_id.state == 'paid' else 'pending'
            elif effect.state == 'paid':
                effect.situation_state = 'paid'
            elif effect.state == 'returned':
                effect.situation_state = 'returned'
            else:
                effect.situation_state = 'pending'

    def _compute_container_status_state(self):
        for effect in self:
            if effect.is_container and effect.container_remittance_id:
                state = effect.container_remittance_id.state
                effect.container_status_state = {
                    'draft': 'pending',
                    'partial': 'partial',
                    'paid': 'paid',
                    'cancelled': 'returned',
                }.get(state, 'pending')
            elif effect.is_container and effect.container_group_id:
                state = effect.container_group_id.state
                effect.container_status_state = (
                    'paid' if state == 'paid'
                    else ('partial' if state == 'partial' else ('returned' if state == 'cancelled' else 'pending'))
                )
            else:
                effect.container_status_state = 'paid' if effect.state == 'paid' else ('returned' if effect.state == 'returned' else 'pending')

    @api.depends(
        'reference', 'invoice_reference', 'name', 'group_id.cartera_number', 'group_id.date',
        'remittance_id.cartera_number', 'remittance_id.date', 'remittance_id.state',
        'container_group_id.cartera_number', 'container_group_id.date', 'container_group_id.state',
        'container_group_id.paid_date', 'container_remittance_id.cartera_number',
        'container_remittance_id.date', 'container_remittance_id.state', 'container_remittance_id.paid_date',
        'cartera_number', 'effect_type', 'state', 'paid_date',
        'returned_from_effect_id', 'returned_from_effect_id.name'
    )
    def _compute_display_labels(self):
        for effect in self:
            # Circular is the effect's own sequence/reference. The invoice
            # number remains available separately as invoice_reference.
            effect.display_reference = (effect.reference or effect.invoice_reference or '') if (not effect.is_container and not effect.group_id and not effect.remittance_id and (effect.move_id or effect.move_line_id)) else ''
            if effect.is_container and effect.container_remittance_id:
                remittance = effect.container_remittance_id
                effect.display_label = _('Remesa nº %s') % remittance.cartera_number
                if remittance.state == 'paid':
                    effect.display_situation = _('Cobrado - %s') % (format_date(self.env, remittance.paid_date or remittance.date, date_format='dd/MM/yyyy') if (remittance.paid_date or remittance.date) else '')
                elif remittance.state == 'partial':
                    effect.display_situation = _('Saldado parcialmente - %s') % (format_date(self.env, remittance.paid_date or remittance.date, date_format='dd/MM/yyyy') if (remittance.paid_date or remittance.date) else '')
                else:
                    effect.display_situation = _('Pendiente')
            elif effect.is_container and effect.container_group_id:
                group = effect.container_group_id
                effect.display_label = _('Agrupación nº %s') % group.cartera_number
                situation_date = format_date(self.env, group.paid_date or group.date, date_format='dd/MM/yyyy') if (group.paid_date or group.date) else ''
                if group.state == 'paid':
                    effect.display_situation = _('Saldado - %s') % situation_date
                elif group.state == 'partial':
                    effect.display_situation = _('Saldado parcialmente - %s') % situation_date
                else:
                    effect.display_situation = _('Pendiente')
            else:
                if effect.returned_from_effect_id:
                    effect.display_label = _('Devuelto de efecto %s') % effect.returned_from_effect_id.name
                elif effect.invoice_reference:
                    effect.display_label = _('Efecto de %s') % effect.invoice_reference
                else:
                    effect.display_label = _('Efecto nº %s') % effect.name
                if effect.state == 'grouped' and effect.group_id:
                    effect.display_situation = _('Agrupado en nº %s - %s') % (effect.group_id.cartera_number, format_date(self.env, effect.group_id.date, date_format='dd/MM/yyyy') if effect.group_id.date else '')
                elif effect.state == 'remitted' and effect.remittance_id:
                    effect.display_situation = _('Remesado en nº %s - %s') % (effect.remittance_id.cartera_number, format_date(self.env, effect.remittance_id.date, date_format='dd/MM/yyyy') if effect.remittance_id.date else '')
                elif effect.state == 'paid':
                    if effect.remittance_id:
                        effect.display_situation = _('Saldado desde remesa - %s') % (format_date(self.env, effect.paid_date, date_format='dd/MM/yyyy') if effect.paid_date else '')
                    else:
                        effect.display_situation = _('Saldado - %s') % (format_date(self.env, effect.paid_date, date_format='dd/MM/yyyy') if effect.paid_date else '')
                elif effect.state == 'returned':
                    effect.display_situation = _('Devuelto')
                else:
                    effect.display_situation = _('Pendiente')

    @api.depends(
        'amount', 'move_line_id.amount_residual', 'move_line_id.amount_residual_currency',
        'move_line_id.currency_id', 'move_line_id.reconciled', 'state', 'is_container',
        'payment_history_ids.amount', 'payment_history_ids.operation_type',
        'payment_history_ids.move_id.state', 'payment_history_ids.is_reversed',
        'group_id.amount_pending', 'group_id.state', 'group_id.grouping_move_id.state',
        'group_id.payment_history_ids.type',
        'group_id.payment_history_ids.allocation_line_ids.amount',
        'group_id.payment_history_ids.allocation_line_ids.effect_id',
        'remittance_id.amount_pending', 'remittance_id.initial_move_id.state',
        'remittance_id.initial_move_id.line_ids.amount_residual',
        'remittance_id.initial_move_id.line_ids.amount_residual_currency',
        'container_group_id.amount_pending', 'container_remittance_id.amount_pending',
    )
    def _compute_amount_pending(self):
        for effect in self:
            if effect.is_container and effect.container_remittance_id:
                effect.amount_pending = effect.container_remittance_id.amount_pending
            elif effect.is_container and effect.container_group_id:
                effect.amount_pending = effect.container_group_id.amount_pending
            elif effect.state in ('paid', 'returned', 'uncollectible'):
                effect.amount_pending = 0.0
            elif effect.remittance_id and effect.remittance_id.initial_move_id and effect.remittance_id.initial_move_id.state == 'posted':
                effect.amount_pending = effect._settlement_pending_amount()
            elif effect.group_id and effect.group_id.grouping_move_id and effect.group_id.grouping_move_id.state == 'posted':
                # A grouped receivable is settled as one portfolio item. Keep the
                # original invoice/effect amount visible; the grouping itself,
                # its paid tranches and its pending continuation show settlement.
                effect.amount_pending = abs(effect.amount) if effect.group_id.state == 'partial' else effect.group_id._get_effect_pending_amount(effect)
            elif effect.move_line_id and not effect.move_line_id.reconciled:
                effect.amount_pending = abs(effect.move_line_id.amount_residual_currency if effect.move_line_id.currency_id and effect.move_line_id.currency_id != effect.company_id.currency_id else effect.move_line_id.amount_residual)
            elif not effect.move_id and effect.manual_account_id and not effect.group_id and not effect.remittance_id:
                effect.amount_pending = effect._settlement_pending_amount()
            else:
                effect.amount_pending = abs(effect.amount) if effect.active else 0.0

    def _settlement_pending_amount(self):
        self.ensure_one()
        if self.state in ('paid', 'returned', 'uncollectible'):
            return 0.0
        # Once an effect is transferred into a remittance, its original
        # invoice/source line is reconciled by the opening transfer.  The real
        # outstanding balance is therefore the residual of the remittance's
        # TARGET line, not the residual of move_line_id (which is expected to
        # be zero after the transfer).  This is the key to allowing subsequent
        # partial settlements from a remittance.
        if self.remittance_id and self.remittance_id.initial_move_id:
            move = self.remittance_id.initial_move_id
            target_lines = move.line_ids.filtered(
                lambda line: line.effect_remittance_line_type == 'target'
                and line.effect_remittance_effect_id == self
            )
            if target_lines:
                return sum(abs(
                    line.amount_residual_currency
                    if line.currency_id and line.currency_id != line.company_currency_id
                    else line.amount_residual
                ) for line in target_lines if not line.reconciled)
        if self.group_id and self.group_id.grouping_move_id and self.group_id.grouping_move_id.state == 'posted':
            return self.group_id._get_effect_pending_amount(self)
        if self.move_line_id:
            if not self.move_line_id.reconciled:
                return abs(self.move_line_id.amount_residual_currency if self.move_line_id.currency_id and self.move_line_id.currency_id != self.company_id.currency_id else self.move_line_id.amount_residual)
            return 0.0
        # Standalone manual effects deliberately have no opening accounting
        # item. Their remaining amount is therefore tracked from posted,
        # non-reversed payment history rather than from a move-line residual.
        if not self.move_id and self.manual_account_id and not self.group_id and not self.remittance_id:
            histories = self.payment_history_ids.filtered(
                lambda history: history.move_id and history.move_id.state == 'posted' and not history.is_reversed
            )
            paid = sum(histories.filtered(lambda history: history.operation_type == 'paid').mapped('amount'))
            returned = sum(histories.filtered(lambda history: history.operation_type == 'returned').mapped('amount'))
            return max(0.0, abs(self.amount) - paid + returned)
        # Continuation effects and legacy records can have no direct move line.
        if self.active and self.state in ('pending', 'grouped', 'remitted'):
            return abs(self.amount)
        return 0.0

    def _cartera_pending_amount(self):
        """Return only the real outstanding balance, never the nominal amount."""
        self.ensure_one()
        return self._settlement_pending_amount()

    @api.depends('move_line_id.reconciled', 'move_line_id.amount_residual', 'move_line_id.amount_residual_currency', 'state', 'amount_pending', 'is_container')
    def _compute_payment_state(self):
        for effect in self:
            if effect.is_container:
                effect.payment_state = 'paid' if effect.state == 'paid' or effect.amount_pending <= 0 else 'pending'
            elif effect.state == 'paid':
                effect.payment_state = 'paid'
            elif effect.state in ('grouped', 'remitted') and effect.currency_id.compare_amounts(effect.amount_pending, abs(effect.amount)) >= 0:
                effect.payment_state = 'pending'
            elif effect.currency_id.is_zero(effect.amount_pending):
                effect.payment_state = 'paid'
            elif effect.currency_id.compare_amounts(effect.amount_pending, abs(effect.amount)) < 0:
                effect.payment_state = 'partial'
            else:
                effect.payment_state = 'pending'

    @api.depends(
        'payment_state', 'paid_date', 'state',
        'container_group_id.state', 'container_remittance_id.state',
    )
    def _compute_display_payment_state(self):
        for effect in self:
            if effect.is_container:
                if effect.container_remittance_id:
                    r = effect.container_remittance_id
                    effect.display_payment_state = _('Saldado') if r.state == 'paid' else (_('Saldado parcial') if r.state == 'partial' else _('Pendiente'))
                elif effect.container_group_id:
                    group_state = effect.container_group_id.state
                    effect.display_payment_state = (
                        _('Saldado') if group_state == 'paid'
                        else (_('Saldado parcial') if group_state == 'partial' else _('Pendiente'))
                    )
                else:
                    effect.display_payment_state = _('Saldado') if effect.state == 'paid' else _('Pendiente')
            elif effect.state == 'grouped':
                effect.display_payment_state = _('Agrupado')
            elif effect.state == 'remitted':
                effect.display_payment_state = _('Remesado')
            elif effect.state == 'paid':
                effect.display_payment_state = _('Saldado')
            elif effect.state == 'returned':
                effect.display_payment_state = _('Devuelto')
            else:
                effect.display_payment_state = _('Pendiente')

    def _log_situation(self, state, note=None):
        normalized = 'paid' if state == 'paid' else ('returned' if state == 'returned' else 'pending')
        self.env['account.effect.situation.history'].create([{'effect_id': e.id, 'state': normalized, 'note': note} for e in self])

    def _set_state(self, state, note=None):
        self.write({'state': state})
        self._log_situation(state, note)

    def _ensure_same_currency(self, effects):
        if len(effects.mapped('currency_id')) > 1:
            raise UserError(_('No se pueden mezclar efectos de distintas monedas en una misma agrupación o remesa.'))

    def _validate_selection(self, effects, allowed_states):
        effects = effects.filtered(lambda e: not e.is_container and e.state in allowed_states and not e.remittance_id and not e.is_portfolio_effect)
        if not effects:
            raise UserError(_('Selecciona efectos válidos para esta operación.'))
        companies = effects.mapped('company_id')
        types = set(effects.mapped('company_type'))
        if len(companies) > 1 or len(types) > 1:
            raise UserError(_('No se pueden mezclar compañías o tipos de empresa distintos.'))
        self._ensure_same_currency(effects)
        return effects

    def action_group_selected(self):
        effects = self._validate_selection(self, ('pending',))
        company = effects.mapped('company_id')[:1]
        company_type = next(iter(set(effects.mapped('company_type'))))
        partners = effects.mapped('partner_id')
        currency = effects.mapped('currency_id')[:1]
        journals = effects.mapped('bank_journal_id')
        group_vals = {
            'company_id': company.id,
            'company_type': company_type,
            'partner_id': partners.id if len(partners) == 1 else False,
            'currency_id': currency.id,
        }
        if len(journals) == 1:
            group_vals['bank_journal_id'] = journals.id
        # Prefer the actual source balance account when all selected effects
        # use the same one. Otherwise use a shared partner property as a
        # default; if there is no unambiguous account, the group form lets the
        # user select it from the installed chart of accounts.
        source_accounts = effects.mapped('move_line_id.account_id')
        if len(source_accounts) == 1:
            group_vals['grouping_account_id'] = source_accounts.id
        else:
            partner_account = self.env['account.effect.group']._partner_grouping_account(
                partners, company, company_type
            )
            if partner_account:
                group_vals['grouping_account_id'] = partner_account.id
        group = self.env['account.effect.group'].create(group_vals)
        group._assign_cartera_number()
        effects.write({'group_id': group.id, 'cartera_number': group.cartera_number})
        group._compute_totals()
        group._sync_container_effect()
        effects._set_state('grouped', _('Agrupación %s') % group.name)
        if group.grouping_account_id and group.partner_id:
            group._ensure_grouping_move()
        if group.grouping_account_id and group.partner_id and not group._grouping_move_is_valid():
            raise UserError(_(
                'No se ha podido crear el asiento inicial de la agrupación. '
                'Comprueba que todos los efectos conservan un vencimiento contable abierto, '
                'que hay un diario bancario/caja válido y que el asiento cuadra con el total.'
            ))
        # Use the same portfolio projection as the menu/list actions to avoid
        # mixing two forms and creating duplicate breadcrumbs.
        return group.action_open_effect()

    def action_reassociate_returned_effects_to_invoices(self):
        """Temporary repair action for replacement effects created by older builds.

        It restores the source-invoice relation and the exact open receivable/payable
        line created by the return entry. Ambiguous matches are deliberately skipped.
        """
        if not self:
            raise UserError(_('Selecciona uno o varios efectos antes de ejecutar la reasociación.'))
        effects = self.filtered(lambda item: not item.is_container and not item.is_portfolio_effect)
        repaired = 0
        skipped = len(self - effects)
        History = self.env['account.effect.container.payment.history'].sudo().with_context(active_test=False)
        MoveLine = self.env['account.move.line'].sudo()

        for effect in effects:
            parent = effect.returned_from_effect_id or effect.portfolio_chain_id
            if not parent:
                skipped += 1
                continue

            history_candidates = History.search([
                ('type', '=', 'returned'),
                ('move_id.state', '=', 'posted'),
                ('allocation_line_ids.effect_id', '=', parent.id),
            ])
            directly_linked = history_candidates.filtered(lambda item: effect in item.portfolio_effect_ids)
            nearby = history_candidates.filtered(
                lambda item: item.create_date and effect.create_date
                and abs((item.create_date - effect.create_date).total_seconds()) <= 600
                and item.date == effect.due_date
                and effect.reference == (item.move_id.ref or '').removesuffix(' Devuelto').strip()
            )
            if directly_linked:
                history_candidates = directly_linked
            elif nearby:
                history_candidates = nearby
            elif not effect.returned_from_effect_id:
                # portfolio_chain_id is also used by partial-settlement effects;
                # without a returned_from link or a matching return history we
                # must not treat every chain child as a returned effect.
                skipped += 1
                continue

            history = history_candidates[:1] if len(history_candidates) == 1 else History
            vals = {}
            changed = False
            if not effect.returned_from_effect_id:
                vals['returned_from_effect_id'] = parent.id
            if not effect.portfolio_chain_id:
                vals['portfolio_chain_id'] = parent.id

            invoice = parent.origin_invoice_id or parent.move_id
            if invoice and invoice.move_type in ('out_invoice', 'in_invoice', 'out_refund', 'in_refund', 'out_receipt', 'in_receipt') and not effect.origin_invoice_id:
                vals['origin_invoice_id'] = invoice.id

            # If an earlier repair already attached the return entry line, use
            # that precise link rather than attempting another heuristic match.
            expected_return_line_name = _('Devolución de %s') % parent.name
            linked_line = effect.move_line_id
            if linked_line and linked_line.effect_returned_effect_id != effect and linked_line.name != expected_return_line_name:
                linked_line = self.env['account.move.line']
            if not linked_line:
                linked_line = MoveLine.search([('effect_returned_effect_id', '=', effect.id)], limit=2)
                if len(linked_line) != 1:
                    linked_line = self.env['account.move.line']

            if not linked_line and history:
                allocation = history.allocation_line_ids.filtered(lambda item: item.effect_id == parent)
                source_line = parent.move_line_id or (parent.portfolio_chain_id.move_line_id if parent.portfolio_chain_id else self.env['account.move.line'])
                if parent.group_id and parent.group_id.grouping_move_id:
                    expected_account = parent.group_id.grouping_account_id
                    expected_partner = parent.group_id.partner_id
                else:
                    expected_account = source_line.account_id if source_line else parent.manual_account_id
                    expected_partner = (source_line.partner_id if source_line else parent.partner_id) or parent.partner_id

                expected_type = 'asset_receivable' if parent.company_type == 'customer' else 'liability_payable'
                candidates = history.move_id.line_ids.filtered(lambda line:
                    line.account_id.account_type == expected_type
                    and (not expected_account or line.account_id == expected_account)
                    and (not expected_partner or line.partner_id == expected_partner)
                    and line.name == expected_return_line_name
                    and not line.reconciled
                    and not line.effect_returned_effect_id
                )
                if len(allocation) == 1:
                    amount = allocation.amount
                    exact = candidates.filtered(lambda line:
                        effect.currency_id.compare_amounts(
                            abs(line.amount_residual_currency if line.currency_id == effect.currency_id else line.amount_residual),
                            amount if line.currency_id == effect.currency_id else effect.currency_id._convert(
                                amount, line.company_id.currency_id, line.company_id, history.date, round=True,
                            ),
                        ) == 0
                    )
                    if len(exact) == 1:
                        linked_line = exact

            if linked_line:
                if linked_line.effect_returned_effect_id and linked_line.effect_returned_effect_id != effect:
                    linked_line = self.env['account.move.line']
                else:
                    if effect.move_line_id != linked_line:
                        vals['move_line_id'] = linked_line.id
                    if not effect.manual_account_id or effect.manual_account_id != linked_line.account_id:
                        vals['manual_account_id'] = linked_line.account_id.id
                    if not effect.partner_id and linked_line.partner_id:
                        vals['partner_id'] = linked_line.partner_id.id
                    if not linked_line.effect_returned_effect_id:
                        linked_line.write({'effect_returned_effect_id': effect.id})
                        changed = True
                    if history and effect not in history.portfolio_effect_ids:
                        history.write({'portfolio_effect_ids': [(4, effect.id)]})
                        changed = True

            if vals:
                effect.with_context(cartera_internal_effect_line=True).write(vals)
                changed = True
            if changed:
                repaired += 1
            else:
                skipped += 1

        message = _('Se han actualizado %s efectos. Registros omitidos o sin coincidencia inequívoca: %s.') % (repaired, skipped)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {'title': _('Reasociación de efectos devueltos'), 'message': message, 'type': 'success', 'sticky': False},
        }

    def action_create_remittance_selected(self):
        effects = self._validate_selection(self, ('pending', 'grouped'))
        company = effects.mapped('company_id')[:1]
        if company != self.env.company:
            raise UserError(_('Activa primero la compañía de los efectos para crear la remesa. La compañía de la remesa será siempre la compañía activa.'))
        company_type = next(iter(set(effects.mapped('company_type'))))
        currency = effects.mapped('currency_id')[:1]
        journals = effects.mapped('bank_journal_id')
        remittance_vals = {
            'company_id': company.id,
            'company_type': company_type,
            'currency_id': currency.id,
        }
        if len(journals) == 1:
            remittance_vals['bank_journal_id'] = journals.id
        remittance = self.env['account.effect.remittance'].create(remittance_vals)
        remittance._assign_cartera_number()
        groups = effects.mapped('group_id')
        if groups:
            for group in groups:
                group._compute_totals()
                group_state = 'partial' if group.currency_id.compare_amounts(group.amount_pending, group.amount_total) < 0 else 'remitted'
                group.write({'remittance_id': remittance.id, 'state': group_state})
                group._sync_container_effect()
        effects.write({'remittance_id': remittance.id, 'cartera_number': remittance.cartera_number})
        effects._set_state('remitted', _('Remesa %s') % remittance.name)
        remittance._compute_totals()
        container_effect = remittance._sync_container_effect()
        # Create the initial remittance transfer entry at the same time the
        # remittance is saved; subsequent draft changes rebuild this same move.
        remittance._ensure_initial_move()
        if not remittance._initial_move_is_valid():
            raise UserError(_('No se han podido añadir los efectos: el asiento inicial de la remesa no está publicado y cuadrado. Comprueba el diario y los vencimientos contables.'))
        return {
            'type': 'ir.actions.act_window',
            'name': _('Remesa %s') % remittance.cartera_number,
            'res_model': 'account.effect',
            'view_mode': 'form',
            'res_id': container_effect.id,
        }

    def action_generate_grouping_move(self):
        self.ensure_one()
        if not self.is_container or not self.container_group_id:
            raise UserError(_('Este registro no representa una agrupación.'))
        return self.container_group_id.action_generate_grouping_move()

    def action_add_pending_effects(self):
        self.ensure_one()
        if self.container_remittance_id:
            return self.container_remittance_id.action_add_pending_effects()
        if self.container_group_id:
            return self.container_group_id.action_add_pending_effects()
        raise UserError(_('Este registro no representa una agrupación o remesa.'))

    def action_saldar_entero(self):
        self.ensure_one()
        if self.container_remittance_id:
            return self.container_remittance_id.action_saldar_entero()
        if self.container_group_id:
            return self.container_group_id.action_saldar()
        return self.action_saldar()

    def action_saldar_seleccionados_remesa(self):
        """Saldar solo los efectos seleccionados desde el listado de una remesa."""
        remittance_id = self.env.context.get('remittance_id')
        remittance = self.env['account.effect.remittance'].browse(remittance_id).exists() if remittance_id else self.env['account.effect.remittance']
        if not remittance:
            raise UserError(_('No se ha identificado la remesa desde la que se realiza el saldado.'))
        selected = self.exists().filtered(
            lambda effect: effect.active and not effect.is_container
            and effect.remittance_id == remittance
            and effect in remittance.effect_ids
            and effect.state in ('pending', 'grouped', 'remitted')
            and not effect.currency_id.is_zero(effect.amount_pending)
        )
        if not selected:
            raise UserError(_('Selecciona al menos un efecto pendiente de esta remesa.'))
        return remittance._payment_register_action(selected, _('Saldar efectos seleccionados'))

    def action_saldar_parcial(self):
        self.ensure_one()
        if self.container_remittance_id:
            return self.container_remittance_id.action_saldar_parcial()
        if self.container_group_id:
            raise UserError(_('Las agrupaciones se saldan desde Saldar (entero), modificando el importe si es necesario.'))
        raise UserError(_('Este efecto no pertenece a una agrupación o remesa.'))

    def action_devolver_efectos(self):
        self.ensure_one()
        if self.container_remittance_id:
            return self.container_remittance_id.action_devolver_efectos()
        raise UserError(_('La devolución de varios efectos solo está disponible desde una remesa.'))

    def action_saldar(self):
        """Open the same payment-register form used by groups and remittances."""
        self.ensure_one()
        if self.is_container:
            if self.container_group_id:
                return self.container_group_id.action_saldar()
            if self.container_remittance_id:
                return self.container_remittance_id.action_saldar_entero()
            raise UserError(_('Este registro de cartera no tiene un contenedor asociado.'))
        if self.group_id:
            return self.group_id.action_saldar()
        if self.remittance_id:
            return self.remittance_id.action_saldar_parcial()
        if self.state in ('returned', 'uncollectible', 'paid'):
            raise UserError(_('Este efecto no tiene un vencimiento contable pendiente de pago.'))
        return self._payment_register_effect_action()

    def _payment_register_effect_action(self):
        """Open the shared Odoo payment-register wizard for one effect.

        The effect can be invoice-backed, linked to an existing manual journal
        item, or be a continuation of a partially settled effect. In all cases
        the wizard receives the actual open receivable/payable line so Odoo's
        native payment and reconciliation flow remains in use.
        """
        self.ensure_one()
        root = self.portfolio_chain_id or self
        source = self.move_line_id or root.move_line_id

        if not source and root.move_id:
            source = root._resolve_invoice_source_line()
        if not source and root.opening_move_id:
            source = root._ensure_manual_open_item_line()

        if not source:
            raise UserError(_(
                'No se ha encontrado un apunte contable de origen para este efecto. '
                'Para saldarlo individualmente, vincula al crearlo el apunte publicado y abierto de la cuenta destino. '
                'Si no existe un apunte de origen, podrás saldarlo dentro de una agrupación o remesa.'
            ))
        if source.move_id.state != 'posted' or source.reconciled:
            raise UserError(_('El apunte contable de origen ya no tiene saldo pendiente para saldar este efecto.'))
        if not source.account_id.reconcile:
            raise UserError(_('La cuenta %s del apunte de origen no permite conciliación.') % source.account_id.display_name)
        if self.manual_account_id and source.account_id != self.manual_account_id:
            raise UserError(_('La cuenta del efecto ya no coincide con su apunte contable de origen.'))
        if source.partner_id and self.partner_id and source.partner_id != self.partner_id:
            raise UserError(_('El apunte contable de origen pertenece a un tercero distinto del efecto.'))

        context = {
            'active_model': 'account.move.line',
            'active_ids': source.ids,
            'effect_id': self.id,
            'cartera_effect_ids': [self.id],
            'cartera_amount_editable': True,
            'cartera_use_journal_liquidity_account': True,
            # The native payment register only accepts receivable/payable lines
            # by default. Manual effects may use any reconciliable PGC account.
            'cartera_payment_account_type': source.account_id.account_type,
        }
        if root != self:
            context['cartera_portfolio_child_id'] = self.id
        return {
            'name': _('Saldar efecto'),
            'type': 'ir.actions.act_window',
            'res_model': 'account.payment.register',
            'view_mode': 'form',
            'target': 'new',
            'context': context,
        }

    # Compatibility for older buttons or integrations still calling this method.
    def _manual_payment_wizard_action(self):
        return self._payment_register_effect_action()

    def action_register_payment(self):
        return self.action_saldar()

    def get_formview_action(self, access_uid=None):
        self.ensure_one()
        # A real effect attached to a remittance/group and every synthetic
        # portfolio tranche must navigate to the single owning container ficha.
        # This prevents one partial payment row from looking like a new group.
        if self.remittance_id:
            return self.remittance_id.action_open_effect()
        if self.group_id:
            return self.group_id.action_open_effect()
        if self.container_remittance_id:
            return self.container_remittance_id.action_open_effect()
        if self.container_group_id:
            return self.container_group_id.action_open_effect()
        return super().get_formview_action(access_uid=access_uid)

    def action_open_container(self):
        self.ensure_one()
        # A paid/remaining tranche created by a partial group settlement is a
        # child of the grouping. Open the grouping portfolio itself, not the
        # synthetic tranche as a standalone effect.
        if self.is_portfolio_effect and self.container_group_id:
            return self.container_group_id.action_open_effect()
        if self.container_remittance_id:
            # Always open the remittance's portfolio effect. This keeps the
            # same effect-centric form regardless of where the remittance is
            # opened from (main list, grouped effect, or remittance action).
            return {
                'type': 'ir.actions.act_window',
                'name': _('Remesa %s') % self.container_remittance_id.cartera_number,
                'res_model': 'account.effect',
                'view_mode': 'form',
                'res_id': self.id,
            }
        if self.container_group_id:
            effect = self.container_group_id._sync_container_effect()
            return {
                'type': 'ir.actions.act_window',
                'name': _('Agrupación %s') % self.container_group_id.cartera_number,
                'res_model': 'account.effect',
                'view_mode': 'form',
                'views': [(self.env.ref('l10n_es_effects.view_account_effect_form').id, 'form')],
                'res_id': effect.id,
            }
        return False

    @api.model
    def _sync_container_effects(self):
        # Recompute stored portfolio balances so records created by older V3
        # test versions are normalized when the main cartera is opened.
        effects = self.search([])
        effects._compute_amount_pending()
        effects._compute_payment_state()
        effects.flush_recordset(['amount_pending', 'payment_state'])
        groups = self.env['account.effect.group'].search([])
        remittances = self.env['account.effect.remittance'].search([])
        for group in groups:
            group._compute_totals()
            group._sync_container_effect()
        for remittance in remittances:
            remittance._compute_totals()
            remittance._sync_container_effect()
        return True

    @api.model
    def action_open_manual_effects(self):
        # Stored computes are updated by ORM dependencies on writes. Avoid a full
        # cartera scan/recompute every time users open the list view.
        return {
            'type': 'ir.actions.act_window',
            'name': _('Efectos de empleados y tributos'),
            'res_model': 'account.effect',
            'view_mode': 'list,form',
            'views': [(self.env.ref('l10n_es_effects.view_account_effect_list').id, 'list'), (False, 'form')],
            'domain': [('manual_category', '=', 'employee_tax')],
            'context': {'default_company_type': 'supplier', 'default_effect_type': 'effect', 'default_manual_category': 'employee_tax', 'default_payment_direction': 'send', 'cartera_new_mode': True, 'menu_id': self.env.ref('l10n_es_effects.menu_effects_employee_tax').id},
        }

    def action_open_effects(self, company_type):
        # Opening the list must not force a recomputation across the entire
        # effects/groups/remittances dataset; ORM dependencies maintain stored fields.
        return {
            'type': 'ir.actions.act_window',
            'name': _('Efectos de clientes') if company_type == 'customer' else _('Efectos de proveedores'),
            'res_model': 'account.effect',
            'view_mode': 'list,form',
            'views': [
                (self.env.ref('l10n_es_effects.view_account_effect_list').id, 'list'),
                (False, 'form'),
            ],
            'domain': [('company_type', '=', company_type)],
            'context': {
                'default_company_type': company_type, 'default_effect_type': 'effect',
                'menu_id': self.env.ref('l10n_es_effects.menu_effects_customer' if company_type == 'customer' else 'l10n_es_effects.menu_effects_supplier').id,
            },
        }

    def action_open_invoice(self):
        self.ensure_one()
        invoice = self.move_id or self.origin_invoice_id
        if not invoice:
            raise UserError(_('Este efecto no está asociado a una factura.'))
        menu_xmlid = 'l10n_es_effects.menu_effects_customer' if self.company_type == 'customer' else 'l10n_es_effects.menu_effects_supplier'
        return {
            'type': 'ir.actions.act_window', 'name': _('Factura'),
            'res_model': 'account.move', 'view_mode': 'form', 'res_id': invoice.id,
            'context': {'menu_id': self.env.ref(menu_xmlid).id},
        }


    def action_open_payment(self):
        self.ensure_one()
        if not self.payment_id:
            raise UserError(_('Este efecto no tiene un pago de Odoo asociado.'))
        return self.payment_id.action_open_business_doc()

    def action_open_accounting_entries(self):
        self.ensure_one()
        move_ids = set(self.payment_move_id.ids)
        move_ids.update(self.opening_move_id.ids)
        if self.move_line_id:
            move_ids.add(self.move_line_id.move_id.id)
        move_ids.update(self.payment_history_ids.mapped('payment_id.move_id').ids)
        move_ids.update(self.payment_history_ids.mapped('move_id').ids)
        move_ids.update(self.payment_history_ids.mapped('reversal_move_id').ids)
        move_ids.update(self.container_payment_history_ids.mapped('move_id').ids)
        move_ids.update(self.container_payment_history_ids.mapped('reversal_move_id').ids)
        move_ids.update(self.container_group_id.grouping_move_id.ids)
        move_ids.update(self.container_group_id.grouping_move_ids.ids)
        move_ids.update(self.group_id.grouping_move_id.ids)
        move_ids.update(self.group_id.grouping_move_ids.ids)
        move_ids.update(self.container_remittance_id.effect_ids.mapped('group_id.grouping_move_ids').ids)
        if self.adjustment_move_id:
            move_ids.add(self.adjustment_move_id.id)
        if not move_ids:
            raise UserError(_('No hay asientos contables asociados a este efecto.'))
        return {
            'type': 'ir.actions.act_window',
            'name': _('Asientos contables'),
            'res_model': 'account.move',
            'view_mode': 'list,form',
            'domain': [('id', 'in', list(move_ids))],
            'context': {'create': False},
        }

    def _latest_payment_for_effects(self, effects):
        payments = effects.mapped('payment_id').filtered(lambda p: p)
        return payments.sorted(key=lambda p: (p.date or date.min, p.id), reverse=True)[:1]

    def action_anular_saldado(self):
        self.ensure_one()
        if self.is_container:
            if self.container_group_id:
                return self.container_group_id.action_anular_saldado()
            if self.container_remittance_id:
                return self.container_remittance_id.action_anular_saldado()
        if self.is_portfolio_effect and self.container_group_id:
            history = self.env['account.effect.container.payment.history'].search([
                ('portfolio_effect_ids', 'in', self.id), ('type', '=', 'paid'),
                ('move_id.state', '=', 'posted'),
            ], order='create_date desc, id desc', limit=1)
            if history and history.remittance_id:
                latest = history.remittance_id.payment_history_ids.filtered(
                    lambda item: item.type == 'paid' and item.move_id and item.move_id.state == 'posted'
                ).sorted(key=lambda item: (item.create_date or fields.Datetime.now(), item.id))[-1:]
                if not latest or latest[0] != history:
                    raise UserError(_('Solo se puede anular el último saldado de la remesa. Anula primero los pagos posteriores.'))
                return history.remittance_id.action_anular_saldado()
            if history and history.group_id:
                latest = history.group_id.all_payment_history_ids.filtered(
                    lambda item: item.type == 'paid' and item.move_id and item.move_id.state == 'posted'
                ).sorted(key=lambda item: (item.create_date or fields.Datetime.now(), item.id))[-1:]
                if not latest or latest[0] != history:
                    raise UserError(_('Solo se puede anular el último saldado de la agrupación. Anula primero los pagos posteriores.'))
                return history.group_id.action_anular_saldado()
        if self.payment_id and self.payment_id.cartera_consolidated:
            history = self.payment_id.cartera_container_history_id
            if history and history.remittance_id:
                return history.remittance_id.action_anular_saldado()
            if history and history.group_id:
                return history.group_id.action_anular_saldado()
        # Consolidated cartera settlements are represented by a journal entry,
        # not by one account.payment per individual effect. Delegate annulment
        # to the container so the entire shared bank operation is reversed.
        if not self.payment_id and self.remittance_id:
            return self.remittance_id.action_anular_saldado()
        if not self.payment_id and self.group_id:
            return self.group_id.action_anular_saldado()
        if self.state != 'paid' and not self.has_manual_payments:
            raise UserError(_('Solo se puede anular un efecto saldado.'))
        if not self.payment_id:
            histories = self.payment_history_ids.filtered(
                lambda history: history.operation_type == 'paid'
                and history.move_id and history.move_id.state == 'posted' and not history.is_reversed
            ).sorted(key=lambda history: history.id, reverse=True)
            if histories:
                history = histories[0]
                reversal = history.move_id._reverse_cartera_payment_entry(
                    reversal_date=fields.Date.context_today(self), note=_('Anulación de saldado manual')
                )
                history.write({'is_reversed': True, 'reversal_move_id': reversal.id, 'note': _('Saldado anulado mediante %s') % reversal.name})
                restore_state = 'remitted' if self.remittance_id else ('grouped' if self.group_id else 'pending')
                self.write({'state': restore_state, 'paid_date': False})
                self._log_situation(restore_state, _('Saldado manual anulado · %s') % reversal.name)
                return {'type': 'ir.actions.client', 'tag': 'reload'}
            raise UserError(_('No se ha encontrado un asiento de saldado manual pendiente de anulación.'))
        payment = self._latest_payment_for_effects(self)
        if not payment:
            raise UserError(_('No se ha encontrado el pago de Odoo asociado al efecto.'))
        related = self.search([('payment_id', '=', payment.id), ('is_container', '=', False)])
        chain_children = self.search([('portfolio_chain_id', 'in', related.ids), ('active', '=', True)]) if related else self.browse()
        downstream_paid = chain_children.filtered(
            lambda child: child.payment_id and child.payment_id.state not in ('draft', 'canceled')
        )
        if downstream_paid:
            raise UserError(_(
                'Este efecto tiene pagos posteriores aplicados a un efecto residual. '
                'Anula primero el último pago de la cadena y después vuelve a intentarlo.'
            ))
        if payment.state not in ('draft', 'canceled'):
            payment.action_cancel()
        if chain_children:
            chain_children.write({'active': False})
        for effect in related:
            restore_state = 'remitted' if effect.remittance_id else ('grouped' if effect.group_id else 'pending')
            # Individual partial payments split the original amount between
            # the settled record and one active continuation. Recombine them
            # when the payment is annulled, otherwise the original amount is
            # permanently truncated in the portfolio.
            restored_amount = effect.amount + sum(
                child.amount for child in chain_children.filtered(lambda item: item.portfolio_chain_id == effect)
            )
            effect.write({
                'amount': restored_amount,
                'state': restore_state,
                'paid_date': False,
                'payment_id': False,
            })
            effect.move_line_id.invalidate_recordset(['amount_residual', 'amount_residual_currency', 'reconciled']) if effect.move_line_id else None
            effect._compute_amount_pending()
            effect._compute_payment_state()
            effect._log_situation(restore_state, _('Saldado anulado · Pago %s') % payment.display_name)
        for child in chain_children:
            child.write({'active': False, 'payment_id': False})
        for group in related.mapped('group_id'):
            group._update_payment_state_from_effects()
        for remittance in related.mapped('remittance_id'):
            remittance._update_payment_state_from_effects()
        return True

    def action_devolver(self):
        self.ensure_one()
        if self.is_portfolio_effect and self.container_group_id:
            return self.container_group_id.action_devolver_portfolio_effect(self)
        if self.is_container:
            raise UserError(_('La devolución debe realizarse desde un efecto individual.'))
        if self.state != 'paid':
            raise UserError(_('Solo se puede devolver un efecto saldado.'))
        today = fields.Date.context_today(self)
        original_payment = self.payment_id
        original_move_line = self.move_line_id
        if not original_payment:
            joint_history = self.env['account.effect.container.payment.history'].search([
                ('effect_ids', 'in', self.id),
                ('type', '=', 'paid'),
                ('move_id.state', '=', 'posted'),
            ], order='create_date desc, id desc', limit=1)
            if joint_history:
                raise UserError(_(
                    'Este efecto se liquidó dentro de un asiento conjunto de agrupación o remesa. '
                    'No puede devolverse de forma aislada porque afectaría al saldo compartido. '
                    'Anula primero el último pago desde la agrupación o remesa.'
                ))
        # A returned effect must put the accounting due line back in an unpaid
        # state before the new pending effect takes ownership of it.
        if original_payment and original_payment.state not in ('draft', 'canceled'):
            original_payment.action_cancel()
        vals = {
            'company_id': self.company_id.id,
            'company_type': self.company_type,
            'partner_id': self.partner_id.id,
            'manual_account_id': self.manual_account_id.id if self.manual_account_id else False,
            'manual_nature': self.manual_nature or 'ordinary',
            'move_id': self.move_id.id if self.move_id else False,
            'origin_invoice_id': (self.origin_invoice_id or self.move_id).id if (self.origin_invoice_id or self.move_id) else False,
            'move_line_id': original_move_line.id if original_move_line else False,
            'reference': _('Devuelto de efecto %s') % self.name,
            'returned_from_effect_id': self.id,
            'invoice_reference': self.invoice_reference,
            'due_date': today,
            'effect_type': 'effect',
            'bank_journal_id': self.bank_journal_id.id if self.bank_journal_id else False,
            'partner_bank_id': self.partner_bank_id.id if self.partner_bank_id else False,
            'payment_direction': self.payment_direction,
            'amount': self.amount,
            'currency_id': self.currency_id.id,
            'state': 'pending',
            'active': True,
        }
        # The original effect remains as historical returned evidence; the new
        # pending effect becomes the sole owner of the accounting due line.
        self.with_context(cartera_internal_effect_line=True).write({
            'state': 'returned', 'payment_id': False, 'move_line_id': False,
        })
        returned = self.env['account.effect'].create(vals)
        self._log_situation('returned', _('Efecto devuelto'))
        returned._log_situation('pending', _('Nuevo efecto pendiente tras devolución de %s') % self.name)
        if original_payment:
            history_vals = {
                'effect_id': self.id,
                'date': today,
                'payment_id': original_payment.id,
                'journal_id': original_payment.journal_id.id,
                'amount': self.amount,
                'operation_type': 'returned',
                'note': _('Devolución de efecto'),
            }
            self.env['account.effect.payment.history'].create(history_vals)
            if self.group_id:
                self.env['account.effect.container.payment.history'].create({
                    'group_id': self.group_id.id,
                    'payment_id': original_payment.id,
                    'reference': original_payment.name or self.name,
                    'move_id': original_payment.move_id.id if original_payment.move_id else False,
                    'date': today,
                    'effect_ids': [(6, 0, [self.id])],
                    'amount': self.amount,
                    'currency_id': self.currency_id.id,
                    'type': 'returned',
                })
            if self.remittance_id:
                self.env['account.effect.container.payment.history'].create({
                    'remittance_id': self.remittance_id.id,
                    'payment_id': original_payment.id,
                    'reference': original_payment.name or self.name,
                    'move_id': original_payment.move_id.id if original_payment.move_id else False,
                    'date': today,
                    'effect_ids': [(6, 0, [self.id])],
                    'amount': self.amount,
                    'currency_id': self.currency_id.id,
                    'type': 'returned',
                })
        if self.group_id:
            self.group_id._update_payment_state_from_effects(today)
        if self.remittance_id:
            self.remittance_id._update_payment_state_from_effects(today)
        return {
            'type': 'ir.actions.act_window',
            'name': _('Efecto devuelto'),
            'res_model': 'account.effect',
            'view_mode': 'form',
            'res_id': returned.id,
            'context': {'menu_id': self.env.ref('l10n_es_effects.menu_effects_customer' if self.company_type == 'customer' else 'l10n_es_effects.menu_effects_supplier').id},
        }

    def action_edit_container(self):
        self.ensure_one()
        if not self.is_container:
            raise UserError(_('Solo se puede editar una agrupación o remesa desde su efecto de cartera.'))
        if self.container_remittance_id:
            if self.container_remittance_id.state != 'draft':
                raise UserError(_('Solo se puede editar una remesa pendiente.'))
        elif self.container_group_id:
            if self.container_group_id.state not in ('draft', 'partial'):
                raise UserError(_('Solo se puede editar una agrupación pendiente o parcialmente saldada.'))
        else:
            raise UserError(_('Este efecto no está vinculado a una agrupación o remesa.'))
        action = {
            'type': 'ir.actions.act_window',
            'name': self.display_label,
            'res_model': 'account.effect',
            'view_mode': 'form',
            'views': [(self.env.ref('l10n_es_effects.view_account_effect_form').id, 'form')],
            'res_id': self.id,
            'target': 'current',
            'context': dict(self.env.context, cartera_edit_mode=False),
        }
        return action

    def action_finish_container_edit(self):
        # Kept for compatibility with databases that still have the old button
        # cached in the client. It no longer opens the same form a second time.
        self.ensure_one()
        return {'type': 'ir.actions.client', 'tag': 'reload'}

    def action_add_selected_to_group(self):
        group_id = self.env.context.get('group_id')
        if not group_id:
            raise UserError(_('No se ha indicado la agrupación de destino.'))
        group = self.env['account.effect.group'].browse(group_id).exists()
        if not group:
            raise UserError(_('No se ha encontrado la agrupación.'))
        if group.state != 'draft' or group._has_active_payments():
            raise UserError(_('Solo se puede editar una agrupación pendiente.'))
        selected = self.filtered(lambda e: not e.is_container and not e.is_portfolio_effect and e.state == 'pending' and not e.group_id and not e.remittance_id)
        if not selected:
            raise UserError(_('Selecciona al menos un efecto pendiente.'))
        if any(e.company_id != group.company_id for e in selected):
            raise UserError(_('No se pueden mezclar compañías.'))
        if any(e.currency_id != group.currency_id for e in selected):
            raise UserError(_('No se pueden mezclar monedas.'))
        if any(e.company_type != group.company_type for e in selected):
            raise UserError(_('No se pueden mezclar clientes y proveedores en una misma agrupación.'))
        group._assign_cartera_number()
        selected.write({
            'group_id': group.id,
            'remittance_id': False,
            'cartera_number': group.cartera_number,
            'state': 'grouped',
        })
        group._compute_totals()
        group._sync_container_effect()
        if not group.partner_id:
            unique_partners = group.effect_ids.filtered(lambda item: not item.is_container).mapped('partner_id')
            if len(unique_partners) == 1:
                group.write({'partner_id': unique_partners.id})
        if group.partner_id:
            group._ensure_grouping_move()
            # If neither the source account nor the partner property gives an
            # unambiguous grouping account, leave the effects attached so the
            # user can choose the account on the grouping form.
            if group.grouping_account_id and not group._grouping_move_is_valid():
                raise UserError(_('No se han podido agrupar los efectos: el asiento inicial no está publicado y cuadrado. Comprueba el cliente/proveedor de destino, la cuenta de agrupación, el diario y los vencimientos contables abiertos.'))
        return {'type': 'ir.actions.client', 'tag': 'reload'}

    def action_add_selected_to_remittance(self):
        # The partial-settlement list shares the remittance context so that its
        # selected effects can be validated against the same container. It must
        # never execute the add-to-remittance action from that list.
        if self.env.context.get('cartera_partial_settlement_selection'):
            raise UserError(_('En esta selección debes utilizar «Saldar seleccionados», no «Añadir seleccionados».'))
        remittance_id = self.env.context.get('remittance_id')
        if not remittance_id:
            raise UserError(_('No se ha indicado la remesa de destino.'))
        # Acquire the remittance lock before reading or changing its effects.
        # A transaction-level advisory lock is released automatically on commit/rollback.
        self.env.cr.execute(
            "SELECT pg_advisory_xact_lock(hashtext(%s), %s)",
            ('l10n_es_effects.remittance', int(remittance_id)),
        )
        remittance = self.env['account.effect.remittance'].browse(remittance_id).exists()
        if not remittance:
            raise UserError(_('No se ha encontrado la remesa.'))
        if remittance.company_id != self.env.company:
            raise UserError(_('Activa la compañía de la remesa antes de añadir efectos.'))
        if remittance.state != 'draft' or remittance._has_active_payments():
            raise UserError(_('Solo se pueden añadir efectos a una remesa pendiente y sin pagos.'))

        selected = self.filtered(lambda e: not e.remittance_id and (
            (not e.is_container and not e.is_portfolio_effect and e.state == 'pending')
            or (e.is_container and e.effect_type == 'group' and e.container_group_id and e.container_group_id.state == 'draft')
        ))
        if not selected:
            raise UserError(_('Selecciona al menos un efecto pendiente o una agrupación pendiente.'))

        direct_effects = selected.filtered(lambda e: not e.is_container)
        group_containers = selected.filtered(lambda e: e.is_container and e.container_group_id)
        group_effects = group_containers.mapped('container_group_id.effect_ids').filtered(
            lambda e: not e.is_container and e.state in ('pending', 'grouped') and not e.remittance_id
            and not e.currency_id.is_zero(e._settlement_pending_amount())
        )
        effects = (direct_effects | group_effects).exists()
        if not effects:
            raise UserError(_('No hay efectos pendientes disponibles para añadir a la remesa.'))
        if any(e.company_id != remittance.company_id for e in effects):
            raise UserError(_('No se pueden mezclar compañías.'))
        if len(effects.mapped('currency_id')) > 1 or any(e.currency_id != remittance.currency_id for e in effects):
            raise UserError(_('No se pueden mezclar monedas.'))
        types = set(effects.mapped('company_type'))
        if remittance.company_type and types and types != {remittance.company_type}:
            raise UserError(_('No se pueden mezclar clientes y proveedores en una misma remesa.'))
        if types:
            remittance.with_context(cartera_defer_initial_move=True, cartera_skip_container_sync=True).write({'company_type': next(iter(types))})

        effects.write({
            'remittance_id': remittance.id,
            'cartera_number': remittance.cartera_number,
            'state': 'remitted',
        })
        groups = effects.mapped('group_id') | group_containers.mapped('container_group_id')
        candidate_journals = effects.mapped('bank_journal_id') | groups.mapped('bank_journal_id')
        if not remittance.bank_journal_id and len(candidate_journals) == 1:
            remittance.bank_journal_id = candidate_journals.id
        for group in groups:
            values = {'remittance_id': remittance.id, 'state': 'remitted'}
            if not group.bank_journal_id and remittance.bank_journal_id:
                values['bank_journal_id'] = remittance.bank_journal_id.id
            group.write(values)
            group._ensure_grouping_move()
            if group.effect_ids.filtered(lambda child: not child.is_container) and not group.grouping_move_id:
                raise UserError(_(
                    'No se puede añadir la agrupación %(group)s a la remesa porque todavía no tiene '
                    'asiento inicial. Abre la agrupación, selecciona su diario bancario y guarda.'
                ) % {'group': group.display_name})
            group._sync_container_effect()
        remittance._compute_totals()
        remittance._sync_container_effect()
        remittance._ensure_initial_move()
        if effects and not remittance._initial_move_is_valid():
            raise UserError(_('No se han podido añadir los efectos: el asiento inicial de la remesa no está publicado y cuadrado. Comprueba el diario y los vencimientos contables.'))
        # Return to the owning remittance instead of reloading the selection
        # modal. This preserves the user's navigation context and breadcrumb.
        return remittance.action_open_effect()

    def action_create_from_menu(self):
        return {
            'type': 'ir.actions.act_window',
            'name': _('Crear efecto'),
            'res_model': 'account.effect',
            'view_mode': 'form',
            'views': [(self.env.ref('l10n_es_effects.view_account_effect_form').id, 'form')],
            'target': 'current',
            'context': {
                'default_company_type': self.env.context.get('default_company_type', 'customer'),
                'default_effect_type': 'effect',
                'default_due_date': fields.Date.context_today(self),
                'default_manual_category': self.env.context.get('default_manual_category'),
                'cartera_new_mode': True,
            },
        }

    def action_new_effect(self):
        return {'type': 'ir.actions.act_window', 'name': _('Crear efecto'), 'res_model': 'account.effect', 'view_mode': 'form', 'target': 'current', 'context': dict(self.env.context)}

    def action_ungroup_selected(self):
        """Desvincula los efectos de agrupaciones/remesas sin marcar devolución."""
        original_remittances = self.mapped('remittance_id')
        if original_remittances:
            if not self.env.context.get('cartera_edit_mode'):
                raise UserError(_('Activa la edición de la remesa antes de quitar efectos.'))
            if any(remittance.state != 'draft' for remittance in original_remittances):
                raise UserError(_('Solo se pueden quitar efectos individualmente de remesas pendientes.'))
        original_groups = self.mapped('group_id')
        containers = self.filtered('is_container')
        for container in containers:
            if container.container_remittance_id:
                if container.container_remittance_id._has_active_payments():
                    raise UserError(_('No se pueden quitar efectos de una remesa que tiene pagos activos. Anula primero los pagos asociados a la remesa.'))
                return container.container_remittance_id.action_ungroup_selected()
            if container.container_group_id:
                return container.container_group_id.action_ungroup_selected()
        for effect in self:
            if effect.state == 'paid':
                continue
            group = effect.group_id
            remittance = effect.remittance_id
            if remittance and group:
                # Quitar un efecto de una remesa no deshace su agrupación.
                effect.write({
                    'remittance_id': False,
                    'state': 'grouped',
                    'cartera_number': group.cartera_number,
                })
                effect._log_situation('grouped', _('Efecto retirado de la remesa'))
            else:
                effect.write({
                    'group_id': False,
                    'remittance_id': False,
                    'state': 'pending',
                    'cartera_number': False,
                })
                effect._log_situation('pending', _('Efecto desagrupado/desremesado'))
            if group:
                group._compute_totals()
            if remittance:
                remittance._compute_totals()
        if len(original_remittances) == 1:
            return original_remittances.action_open_effect()
        if len(original_groups) == 1 and not original_remittances:
            return original_groups.action_open_effect()
        return {'type': 'ir.actions.client', 'tag': 'reload'}

    def _get_reconciled_payment(self):
        self.ensure_one()
        if not self.move_line_id:
            return self.env['account.payment']
        if self.move_line_id.payment_id:
            return self.move_line_id.payment_id
        counterpart_lines = (
            self.move_line_id.matched_debit_ids.mapped('debit_move_id')
            | self.move_line_id.matched_credit_ids.mapped('credit_move_id')
        )
        payments = counterpart_lines.mapped('payment_id')
        return payments[:1]

    def _mark_paid_from_payment(self, payment_date=False):
        effects = self.filtered(lambda e: not e.is_container and e.move_line_id and e.move_line_id.reconciled)
        if effects:
            paid_date = payment_date or fields.Date.context_today(self)
            paid_vals = {'state': 'paid', 'paid_date': paid_date}
            effects.write(paid_vals)
            for effect in effects:
                payment = effect._get_reconciled_payment()
                if payment:
                    effect.payment_id = payment.id
            effects._log_situation('paid', _('Efecto saldado'))
            groups = effects.mapped('group_id')
            remittances = effects.mapped('remittance_id')
            for group in groups:
                group._update_payment_state_from_effects(paid_date)
            for remittance in remittances:
                remittance._update_payment_state_from_effects(paid_date)
        return effects

    def action_refresh_payment_state(self):
        """Refresh the payment status of the selected effects."""
        self._compute_payment_state()
        return True

    def action_update_changes(self):
        """Refresh payment status and portfolio relationships."""
        self._compute_payment_state()
        self._compute_display_labels()
        return True

    def action_mark_returned(self):
        effects = self.filtered(lambda e: e.state not in ('paid', 'uncollectible'))
        effects._set_state('returned', _('Marcado como devuelto'))

    def action_mark_uncollectible(self):
        effects = self.filtered(lambda e: e.state != 'paid')
        effects._set_state('uncollectible', _('Marcado como incobrable'))

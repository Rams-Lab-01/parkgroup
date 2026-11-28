# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""Project Costing overlay on ``project.cost.milestone``.

The milestone is the *time* axis of project costing. This overlay adds the things
a milestone needs to be manageable rather than just a list of numbers:

* **a cost category**, so a cost milestone can be tied to the WBS cost axis and
  compared against that category's budget line;
* **a status**, derived from the dates and amounts, so "overdue" is visible
  without the reader doing date arithmetic in their head;
* **mail.thread + activity**, so the chatter on the milestone form records who
  moved a date or re-forecast an amount and why.

A note on ``state`` and the passage of time
-------------------------------------------
``state`` is stored, and one of its inputs is "is ``planned_date`` in the past
relative to today". A stored compute cannot see the calendar turn over: without
intervention a milestone planned for tomorrow would still read ``planned`` a week
later, because nothing wrote to the row overnight.

The module therefore ships a daily cron (``cron_refresh_milestone_state``) that
marks every non-completed milestone as modified, which re-fires ``_compute_state``
and flushes it. ``_compute_state`` itself is written so that calling it directly
always produces the right answer for *today* -- the cron is a nudge, not a
second source of truth.
"""

from odoo import api, fields, models


class ProjectCostMilestone(models.Model):
    """Cost / collection milestone tied to a property.project."""

    _name = 'project.cost.milestone'
    _description = 'Project Cost Milestone / Collection Timeline'
    # mail.thread is not decoration: the ``tracking=True`` fields below are dead
    # parameters on a model that does not inherit it (Odoo only whitelists
    # ``tracking`` through mail.thread's _valid_field_parameter), and "who moved
    # this date, and when" is the first question anyone asks about a forecast.
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'planned_date, id'

    project_id = fields.Many2one(
        'property.project', string='Project', required=True, ondelete='cascade',
        help='Project this milestone belongs to.',
    )
    currency_id = fields.Many2one(
        'res.currency',
        string='Currency',
        related='project_id.currency_id',
        store=True,
        readonly=True,
    )
    name = fields.Char(
        string='Milestone', required=True, tracking=True,
        help='Short name / description of the milestone.',
    )
    milestone_type = fields.Selection([
        ('cost', 'Cost Milestone'),
        ('collection', 'Collection Milestone'),
    ], default='cost', required=True, tracking=True,
        help='Whether this is a planned cost outflow or a collection inflow.')
    project_cost_category_id = fields.Many2one(
        'project.cost.category',
        string='Cost Category',
        ondelete='restrict',
        index=True,
        tracking=True,
        help='Optional WBS cost category. A cost milestone tied to a category '
             'can be compared directly with that category\'s budget line.',
    )
    planned_date = fields.Date(
        string='Planned Date', required=True, tracking=True,
        help='The date this milestone was planned for.',
    )
    actual_date = fields.Date(
        string='Actual Date', tracking=True,
        help='Date the milestone actually occurred (empty if pending).',
    )
    planned_amount = fields.Monetary(
        string='Planned Amount', currency_field='currency_id', tracking=True,
        help='Planned amount for this milestone.',
    )
    actual_amount = fields.Monetary(
        string='Actual Amount', currency_field='currency_id', tracking=True,
        help='Actual amount collected or spent.',
    )
    variance = fields.Monetary(
        string='Variance', currency_field='currency_id',
        compute='_compute_variance', store=True,
        help='Actual - Planned; negative = under, positive = over.',
    )
    variance_pct = fields.Float(
        string='Variance %',
        compute='_compute_variance',
        store=True,
        help='Variance as a percentage of the planned amount.',
    )
    is_completed = fields.Boolean(
        string='Completed', default=False, tracking=True,
        help='Tick once the actual date and amount are recorded.',
    )
    state = fields.Selection(
        [
            ('planned', 'Planned'),
            ('in_progress', 'In Progress'),
            ('completed', 'Completed'),
            ('overdue', 'Overdue'),
        ],
        string='Status',
        compute='_compute_state',
        store=True,
        tracking=True,
        help='Derived from the dates and amounts: completed once ticked, '
             'overdue once the planned date has passed with no actual date, '
             'in progress once an actual date is set, otherwise planned.',
    )
    days_variance = fields.Integer(
        string='Days Variance',
        compute='_compute_days_variance',
        store=True,
        help='Actual date minus planned date, in days. Positive = late.',
    )
    notes = fields.Text(
        string='Notes', tracking=True,
        help='Additional context / reason for variance.',
    )

    # ------------------------------------------------------------------
    # Computes
    # ------------------------------------------------------------------
    @api.depends('actual_amount', 'planned_amount')
    def _compute_variance(self):
        for milestone in self:
            planned = milestone.planned_amount or 0.0
            actual = milestone.actual_amount or 0.0
            milestone.variance = actual - planned
            milestone.variance_pct = (
                (milestone.variance / planned * 100.0) if planned else 0.0
            )

    @api.depends('is_completed', 'actual_date', 'planned_date')
    def _compute_state(self):
        """Status as of *today*.

        Written so a direct call is always correct, independent of when the
        stored column was last flushed. ``context_today`` is used rather than
        ``fields.Date.today()`` so the user's timezone decides what "today" is.
        """
        today = fields.Date.context_today(self)
        for milestone in self:
            if milestone.is_completed:
                milestone.state = 'completed'
            elif milestone.actual_date:
                milestone.state = 'in_progress'
            elif milestone.planned_date and milestone.planned_date < today:
                milestone.state = 'overdue'
            else:
                milestone.state = 'planned'

    @api.depends('planned_date', 'actual_date')
    def _compute_days_variance(self):
        for milestone in self:
            if milestone.planned_date and milestone.actual_date:
                milestone.days_variance = (
                    milestone.actual_date - milestone.planned_date).days
            else:
                milestone.days_variance = 0

    # ------------------------------------------------------------------
    # Scheduled refresh
    # ------------------------------------------------------------------
    @api.model
    def _cron_refresh_states(self):
        """Re-evaluate ``state`` for every milestone that is not completed.

        A stored compute cannot observe the date changing, so the daily cron
        marks the non-completed milestones as modified and flushes them. This
        is what turns "planned for yesterday" into "overdue" on the morning
        after, without anyone touching the record.

        Returns the number of milestones refreshed so the cron log says
        something useful.
        """
        milestones = self.search([('is_completed', '=', False)])
        if not milestones:
            return 0
        # ``modified`` + ``flush_recordset`` is the supported way to force a
        # stored compute to re-run; a bare write of the same value would not
        # reliably mark the row dirty for the recompute queue.
        milestones.modified(['planned_date'])
        milestones.flush_recordset(['state'])
        return len(milestones)
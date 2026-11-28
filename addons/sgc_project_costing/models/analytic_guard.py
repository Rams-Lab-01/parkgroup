# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""Shared analytic-distribution enforcement for development cost.

Every document that can carry development cost -- vendor bills, vendor credit notes,
manual journals, purchase orders and the intercompany bills this module generates --
calls :func:`check_analytic_distribution` before it is allowed to post.

The rule
--------
A line whose account is flagged ``is_project_cost_account`` must carry an analytic
distribution that includes

* the **project** column (the project's analytic account), and
* the **cost-category** column (the analytic account of the category the GL account
  belongs to).

The building column is optional. A distribution that only covers the project column
is not enough: without the category, the spend cannot be analysed by cost type, and
without the project column it is not attributable to a development.

Enforcement mode
----------------
``ir.config_parameter`` ``sgc_project_costing.analytic_enforcement``:

``off``
    no check (used only for the pre-cleanup data migration window).
``warn``
    the document is accepted, a banner is raised and the account owner is notified.
    Default in staging.
``strict``
    the document is refused with a ``ValidationError`` naming every offending line.
    Default at go-live.

Note on messages
----------------
The texts below are plain strings rather than ``_()`` translations. This helper is a
module-level function, not a model method, so the translation machinery cannot
resolve a language for the calling frame and logs a warning on every call. The
messages are English-only on purpose; the *reason* strings passed in by the model
methods are translated.
"""

from odoo.exceptions import ValidationError

ANALYTIC_ENFORCEMENT_PARAM = 'sgc_project_costing.analytic_enforcement'

VALID_MODES = ('off', 'warn', 'strict')


def enforcement_mode(env):
    """Current enforcement mode, normalised."""
    value = env['ir.config_parameter'].sudo().get_param(
        ANALYTIC_ENFORCEMENT_PARAM, 'warn')
    value = (value or 'warn').strip().lower()
    return value if value in VALID_MODES else 'warn'


def check_analytic_distribution(env, lines, document_label='', reasons=None):
    """Validate the analytic distribution of development cost lines.

    :param lines: an ``account.move.line`` or ``purchase.order.line`` recordset.
    :param document_label: optional label used in the error message.
    :param reasons: optional mapping ``{line_id: human reason}`` for the lines that
        are already known to be incomplete (used by the purchase-order guard, which
        works on lines that carry no GL account).
    :raises ValidationError: in ``strict`` mode when a line is incomplete.
    """
    mode = enforcement_mode(env)
    if mode == 'off' or not lines:
        return True

    AnalyticAccount = env['account.analytic.account']
    reasons = reasons or {}
    offenders = []

    for line in lines:
        # Purchase order lines carry no GL account, hence the defensive lookup.
        account = getattr(line, 'account_id', None)
        is_cost_account = bool(account and account.sudo().is_project_cost_account)
        if not is_cost_account and line.id not in reasons:
            continue

        distribution = line.analytic_distribution or {}
        if not distribution:
            offenders.append((line, reasons.get(line.id) or 'no analytic distribution'))
            continue

        dimensions = AnalyticAccount._dimension_ids_in_distribution(distribution)
        missing = []
        if 'project' not in dimensions:
            missing.append('project')
        if 'category' not in dimensions:
            missing.append('cost category')
        if missing:
            offenders.append((
                line,
                reasons.get(line.id) or ('%s dimension missing' % ', '.join(missing)),
            ))

    if not offenders:
        return True

    header = 'Development cost lines without a complete analytic distribution:'
    if document_label:
        header = '%s\n%s' % (header, document_label)
    body = "\n".join(
        "- %s - %s (%s)" % (
            getattr(line, 'display_name', ''),
            line.account_id.display_name if getattr(line, 'account_id', None) else '-',
            reason,
        )
        for line, reason in offenders
    )
    message = "%s\n%s\n\n%s" % (
        header,
        body,
        "The project column and the cost category column are both mandatory on "
        "development cost. Open the line and use the 'Analytic Distribution' "
        "widget to add them.",
    )

    if mode == 'strict':
        raise ValidationError(message)

    _notify_analytic_gap(env, lines, message)
    return False


def _notify_analytic_gap(env, lines, message):
    """Raise a soft alert for the warn mode.

    Best-effort: a notification failure must never block a legitimate posting, so
    every channel is wrapped.
    """
    try:
        env.user.notify(message, title='Project cost: analytic distribution missing')
    except Exception:  # noqa: BLE001 - notification is advisory only
        pass
    try:
        move = lines.mapped('move_id')[:1]
        if move:
            move.message_post(body=message)
    except Exception:  # noqa: BLE001
        pass
    return True

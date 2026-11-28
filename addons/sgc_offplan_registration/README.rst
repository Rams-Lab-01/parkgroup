.. _sgc_offplan_registration:

==========================
SGC - Off-Plan Registration
==========================

Tracks the land-authority registration of an off-plan unit sale on the SPA
(``sale.contract``), per emirate.

Models
======

``offplan.registration.rule``
    One active row per UAE emirate. Holds the local registration name
    (Oqood / DARI / SRERD), authority, system, deadline in days from the SPA
    date, fee percentage and legal reference. Manager-only edit.

``offplan.registration.share.log``
    Internal log of certificate sharing events (staff "Share Certificate" and
    portal "Request Certificate").

``sale.contract`` (extended)
    All fields prefixed ``offplan_reg_``: flags, emirate/rule resolution, status
    workflow, dates/deadline, certificate, fees and portal visibility. The module
    never changes the contract state machine; it only observes ``state``.

Workflow
========

``not_required`` -> ``pending`` -> ``submitted`` -> ``issued`` -> ``converted``,
with ``rejected`` / ``cancelled`` branches and a manager-only ``Reset``. Steps
cannot be skipped. Issuing requires a certificate number, issue date and file;
reject/cancel require a reason; converting requires the unit title deed number.

Deadlines
=========

The base date is the SPA signed date, falling back to the contract date. The
deadline is base + the rule deadline, and only exists for a **verified** rule
with a deadline. Otherwise the form shows "Deadline not configured" and a
manager activity is created. A daily cron recomputes days-left/overdue, creates
reminders at T-30/14/7/1, escalates overdue daily to the manager group and flags
submissions older than 30 days.

Portal
======

The contract detail page shows a download link when the registration is issued
and marked visible; otherwise a "Request Certificate" button that logs the
request and raises an officer activity. Access respects the contract ownership
(buyer or joint buyer) and the existing "Portal: Own Purchase" rule.

Deployment
==========

Install/upgrade the module and run its tests on a rehearsal database first:

.. code-block:: bash

    docker exec sgc_rent_mt odoo -d sgc_mt_rehearsal -i sgc_offplan_registration \
        --test-enable --stop-after-init

Then, after a ``pg_dump`` backup, upgrade on production.

License
=======
OPL-1. Copyright 2026 SGC TECH AI.

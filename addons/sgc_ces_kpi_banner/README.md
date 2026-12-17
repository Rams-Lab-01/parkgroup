# SGC - Salesperson KPI & Gates (`sgc_ces_kpi_banner`)

Odoo 19. One scorecard per salesperson (RM): a monthly target per KPI, the
results of every closed month, and a short list of gates. A floating banner
shows a logged-in salesperson their own month.

The technical name stays `sgc_ces_kpi_banner` (other modules install it by
that name); everything users see says Salesperson KPI.

## How it works

1. **CRM > Salesperson KPIs > Scorecards > New**, pick the RM. The scorecard
   starts with a target for every KPI and three gates (1, 3 and 6 months on
   target). Change the numbers per RM.
2. Work is counted on the CRM leads where the RM is the **Salesperson**,
   whoever keys it. Log meetings, site visits and brokerage presentations as
   activities on the lead and **mark them done**: the done activity counts.
3. A daily job freezes each finished month (finished = 2 days after it ends,
   so a lead given on the last evening keeps its 24h for first contact).
   A missed run catches up; **Close Finished Months** on the scorecard does it
   at once. A closed month is never re-measured, so a payment matched or a
   contract date back-filled later does not change it.
4. A gate is **ready** when every KPI was met for its number of closed months
   in a row. The manager gets a To-Do and presses **Pass** or **Fail**.

## KPIs

| KPI | Measured as |
|---|---|
| First contact within 24h | % of the leads given to the RM in the month (assignment date, else creation) that got a done activity or a sent message within 24h (n/a when no new lead) |
| Meetings held | Done *Meeting* activities on the RM's leads |
| Site visits | Done *Site Visit* activities |
| Presentations to the brokerage | Done *Brokerage Presentation* activities |
| Brokers onboarded | Broker applications registered in the month (agreement start) with the RM as onboarding salesperson; 0 without the broker registration module |
| EOIs | `sale.contract` on the RM's lead with an EOI amount, by `eoi_date` (that date defaults to the creation day, so the amount is required); cancelled excluded, refunded EOIs still count |
| Reservations / SPAs signed | Same contracts by `booking_date` / `spa_signed_date`; cancelled and refunded excluded |
| SPAs signed through brokers | Won CRM deals closed in the month with *Deal source* = Broker (set automatically when a Broker is picked on the deal) |
| SPAs signed from referrals | Won CRM deals closed in the month with *Deal source* = Referral (set automatically from *Referred By* or a Source containing "Referral") |
| Weighted pipeline | Expected revenue x probability of open opportunities, on the day measured |
| Stale leads | Open leads with no stage move and nothing logged for N days (Settings, default 14); the target is a ceiling |
| Collections | Money settled in the month on the price invoices of the RM's contracts by a payment or a bank statement line; fee invoices (DLD, Oqood, admin) and journal entries are left out |

A month is on target when no KPI is missed and at least one is met. Weighted
pipeline and stale leads are the state on the day measured; a month closed more
than 7 days after it ended scores them n/a. Month boundaries follow the RM's
time zone (else the company's).

## Security

* **Salesperson: own scorecard**: reads their own scorecard and banner.
* **Sales manager: all scorecards**: edits targets and gates, closes months, passes or fails gates.
  Only a member of this group can be set as a scorecard's manager. Manager notes are hidden from the RM.

## Upgrade from 19.0.1.x (CES gate framework)

`migrations/19.0.2.0.0` moves the old Administrator group's members to
Manager, removes the old crons, settings and seed plan, renames the review
activity type, and drops the `sgc_ces_*` tables. Before this version nothing
was configured on prod (0 targets, 0 assignments), so no data is lost.

## Test

```bash
odoo -d <db> -u sgc_ces_kpi_banner --test-enable --test-tags /sgc_ces_kpi_banner --stop-after-init
```

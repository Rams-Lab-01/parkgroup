#!/bin/sh
# Read-only probe of sgc_mt_parkgroup multi-company state. Run on vps-root: sh sgc_probe.sh > out dir
DBC=sgc_rent_mt_db; U=$(docker exec $DBC printenv POSTGRES_USER)
q(){ docker exec $DBC psql -U $U -d sgc_mt_parkgroup --csv -c "$1"; }
# 1. customer invoices booked outside the company that owns the project (PGRE owner map)
q "with owner(proj,co) as (values ('Park Beach Residence I',65),('Park Beach Residence II',66),('Park Golf Views',67),('Park Residency',1))
select m.id, m.name, m.company_id, o.co owner_co, pr.name project, m.partner_id, m.invoice_date, m.amount_total, m.amount_residual, m.payment_state,
 (b.id is not null) pgre_bound, m.sgc_sale_contract_id, m.sold_id
from account_move m join property_project pr on pr.id=m.project_id join owner o on o.proj=pr.name
left join pgre_sync_binding b on b.model='account.move' and b.vps_id=m.id
where m.move_type='out_invoice' and m.state='posted' and m.company_id<>o.co order by m.company_id, pr.name, m.invoice_date" > wrong_company_invoices.csv
# 2. the posted agency receipts and their lines
q "select d.name doc, m.id move_id, m.name move, m.company_id, m.date, a.name->>'en_US' account, l.partner_id, l.debit, l.credit
from intercompany_document d join account_move m on m.id in (d.origin_move_id, d.counterpart_move_id)
join account_move_line l on l.move_id=m.id join account_account a on a.id=l.account_id order by d.name, m.id" > ic_posted_agency_moves.csv
# 3. intercompany documents by state
q "select company_id, counterpart_company_id, agreement_state, difference_reason, count(*), round(sum(amount_total),2) from intercompany_document group by 1,2,3,4" > ic_documents_by_state.csv
# 4. master data company placement
q "select pr.name project, pr.company_id project_co, count(distinct p.id) units, count(distinct c.id) contracts from property_project pr left join property_details p on p.project_id=pr.id left join sale_contract c on c.property_id=p.id group by 1,2" > project_company_placement.csv

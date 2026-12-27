# run_desk_status_sync (CRM schedule, daily about 6am Sydney)

24 Dec 2026: a ticket on hold for 7+ days is no longer auto-closed if a Filing Obligation has its ID in Desk_Ticket_ID.
Undo: replace the `linked` block and `if(days >= 7 && (linked == null || linked.size() == 0))` with `if(days >= 7)`.
27 Dec 2026: added `info standalone.portal_sync("live");` as the last line. To switch the portal sync off, remove that line.

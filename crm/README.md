# CRM side of the portal link

The CRM calls `POST /api/crm/sync` on the portal. The portal never calls the CRM.
`portal_sync.deluge` is the CRM function. It is kept here so changes have a history; edits must be pasted into the CRM by hand.

Changes needed in the CRM (status recorded in the project notes):
1. Filing Obligations fields: Portal_Stage (text), Waiting_On (text), Calculation_Approved_On (date), Receipt_Received (checkbox), Portal_Checked_On (date).
2. Org variable `portal_sync_key`, the same value as `CRM_SYNC_KEY` on the portal's host.
3. Function `portal_sync`. Run with mode "trial" first.
4. `run_desk_status_sync`: do not auto-close tickets that belong to a filing; run `portal_sync("live")` last.

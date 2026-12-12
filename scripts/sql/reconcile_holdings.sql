-- Quick reconciliation of holdings against transactions. Read-only.
--
-- For each account, compares the current holdings snapshot with the net share
-- quantity of its stored transactions, per ISIN. A holding or transaction
-- without an ISIN uses the ISIN of its resolved instrument (spec 010), since
-- stored rows are never changed.
--
-- Run:  psql -d <database.name> -f scripts/sql/reconcile_holdings.sql
--
-- Replaced by `status`, whose `Positions and reconciliation` section rebuilds the
-- ledger and reconciles it (spec 015, FR-052). This script stays as a cross-check
-- for the maintainer: it is not the ledger rebuild, does not adjust for splits and
-- does not pair cancelled trades. Shares counted: buy, sell,
-- transfer_in, transfer_out, split and corporate_action rows that are not
-- cancelled; a corporate_action row that carries cash (such as a redemption
-- payout) counts no shares. Only rows that do not match are listed.

WITH current_snapshot AS (            -- the latest snapshot per account, as the app picks it
  SELECT DISTINCT ON (account_id) id, account_id
  FROM portfolio_snapshots
  ORDER BY account_id, as_of DESC, id DESC
),
held AS (
  SELECT s.account_id,
         coalesce(nullif(h.isin, ''), i.isin) AS isin,
         max(h.name) AS name,
         max(h.currency) AS currency,
         sum(h.quantity) AS held_qty,
         count(*) AS holding_rows
  FROM current_snapshot s
  JOIN snapshot_holdings h ON h.snapshot_id = s.id
  LEFT JOIN instrument_links l
    ON l.snapshot_id = h.snapshot_id AND l.row_number = h.row_number
  LEFT JOIN instruments i ON i.id = l.instrument_id
  GROUP BY 1, 2
),
traded AS (
  SELECT t.account_id,
         coalesce(nullif(t.isin, ''), i.isin) AS isin,
         max(coalesce(t.name, t.ticker)) AS name,
         sum(CASE WHEN t.type = 'corporate_action' AND coalesce(t.amount, 0) <> 0
                  THEN 0 ELSE coalesce(t.quantity, 0) END) AS txn_qty,
         count(*) AS txn_rows,
         string_agg(DISTINCT t.type, ', ') AS types,
         max(t.trade_date) AS last_trade
  FROM transactions t
  LEFT JOIN instrument_links l ON l.transaction_id = t.id
  LEFT JOIN instruments i ON i.id = l.instrument_id
  WHERE t.type IN ('buy', 'sell', 'transfer_in', 'transfer_out', 'split', 'corporate_action')
    AND t.cancelled_on IS NULL        -- a cancelled purchase and its partner both carry it
  GROUP BY 1, 2
)
SELECT a.broker,
       coalesce(h.isin, t.isin) AS isin,
       coalesce(h.name, t.name) AS name,
       h.currency,
       h.held_qty,
       t.txn_qty,
       coalesce(h.held_qty, 0) - coalesce(t.txn_qty, 0) AS difference,
       h.holding_rows,
       t.txn_rows,
       t.types,
       t.last_trade,
       CASE
         WHEN coalesce(h.isin, t.isin) IS NULL THEN 'no ISIN: match by hand'
         WHEN h.isin IS NULL THEN 'traded, not held now'
         WHEN t.isin IS NULL THEN 'held, no transactions (bought before the export starts?)'
         ELSE 'mismatch'
       END AS status
FROM held h
FULL OUTER JOIN traded t
  ON t.account_id = h.account_id AND t.isin IS NOT DISTINCT FROM h.isin
JOIN accounts a ON a.id = coalesce(h.account_id, t.account_id)
WHERE coalesce(h.held_qty, 0) <> coalesce(t.txn_qty, 0)
ORDER BY a.broker, name;

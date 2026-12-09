-- Donations-table integrity audit — the standing DB-sanity check.
-- Run after any import, merge, or deploy. Queries A, B, D, E must return ZERO rows;
-- query C is informational (drives the "did the match CSV get imported?" follow-up).
--
--   sqlite3 data/local/crm.sqlite < scripts/audit_donations.sql
--
-- Wired into tests/test_donations_integrity.py as a regression guard.

.headers on
.mode column

-- A: Benevity matched donations missing their Workplace-Match leg.
--    A match recorded on the Individual row but no child WM row => employer
--    uncredited and the individual -> donation -> match chain is broken.
SELECT 'A_missing_wm_leg' AS check_name, date, donor_name, company,
       printf('%.0f', amount) AS amount, printf('%.0f', match_amount) AS match_amount,
       entity, donation_id
FROM donations p
WHERE platform LIKE 'Benevity%' AND tag_type = 'Individual'
  AND amount > 0 AND match_amount > 0
  AND NOT EXISTS (SELECT 1 FROM donations w
                  WHERE w.tag_type = 'Workplace-Match'
                    AND w.parent_donation_id = p.donation_id);

-- B: Orphan Workplace-Match legs. A match leg is "orphan" when its
--    parent_donation_id is set but dangling (real corruption), OR it is
--    parentless on a platform that pairs match-to-donation in the same row
--    (Bonterra/Chase). Benevity match-only rows are intentionally parentless
--    (the employer match is disbursed separately from the employee gift, and we
--    link it to the individual + their institution, not to a parent donation), so
--    a blank parent on Benevity is NOT an orphan.
SELECT 'B_orphan_wm' AS check_name, date, donor_name, company,
       printf('%.0f', amount) AS amount, platform, donation_id, parent_donation_id
FROM donations w
WHERE w.tag_type = 'Workplace-Match'
  AND (
    (COALESCE(w.parent_donation_id, '') <> ''
       AND NOT EXISTS (SELECT 1 FROM donations p WHERE p.donation_id = w.parent_donation_id))
    OR
    (COALESCE(w.parent_donation_id, '') = '' AND w.platform NOT LIKE 'Benevity%')
  );

-- C: Unmatched giving-season donations (INFO — match may simply be undisbursed).
SELECT 'C_unmatched_info' AS check_name, company, substr(date, 1, 7) AS month,
       COUNT(*) AS n,
       SUM(CASE WHEN match_amount = 0 THEN 1 ELSE 0 END) AS unmatched
FROM donations
WHERE platform LIKE 'Benevity%' AND tag_type = 'Individual'
GROUP BY company, substr(date, 1, 7)
HAVING unmatched > 0
ORDER BY n DESC
LIMIT 20;

-- D: Dangling account_id — donation tagged to an account that no longer exists.
--    (e.g. a merge/rename that cascaded account_name refs but not donation account_id.)
SELECT 'D_dangling_account' AS check_name, d.account_id,
       COUNT(*) AS n, printf('%.0f', SUM(d.amount)) AS total
FROM donations d
WHERE COALESCE(d.account_id, '') <> ''
  AND NOT EXISTS (SELECT 1 FROM accounts a WHERE a.account_id = d.account_id)
GROUP BY d.account_id;

-- E: Duplicate donation_ids + blank source (both must be zero).
SELECT 'E_dup_ids' AS check_name, COUNT(*) AS v
FROM (SELECT donation_id FROM donations GROUP BY donation_id HAVING COUNT(*) > 1)
UNION ALL
SELECT 'E_blank_source', COUNT(*) FROM donations WHERE COALESCE(source, '') = '';

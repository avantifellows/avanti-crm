"""Expected flag output, captured from the PRE-ENGINE code. Do not edit by hand.

Captured from `origin/main` at 30f7255 (21 Dec 2026), before any rule moved into flag_engine,
by running compliance.flags / compliance.decorate and grant_budget_flags.flags over the fake
grants in tests/flag_fixtures.py under its three contexts. Keyed "<context>/<grant_id>".
tests/test_flag_engine_parity.py holds the adapters to it. A rule that is meant to change
regenerates this file in its own PR, with the diff explained.
"""
# flake8: noqa
EXPECTED = {'budget_unreadable/G-0': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'budget_unreadable/G-1': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'budget_unreadable/G-2': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'budget_unreadable/G-3': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'budget_unreadable/G-4': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'budget_unreadable/G-5': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'budget_unreadable/G-6': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'budget_unreadable/G-7': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'budget_unreadable/G-8': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'budget_unreadable/G-9': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'budget_unreadable/G-ACME-1': {'budget_flags': [],
                                'flags': [{'detail': 'Due 2026-08-01, still open (account-level — not tied '
                                                     'to a grant).',
                                           'family': 'reporting',
                                           'label': 'UC overdue',
                                           'rank': 2,
                                           'severity': 'amber'},
                                          {'detail': 'Due 2026-09-25 (account-level — not tied to a grant).',
                                           'family': 'reporting',
                                           'label': 'Audit due in 3d',
                                           'rank': 2,
                                           'severity': 'amber'},
                                          {'detail': 'Committed grant with no signed agreement on file.',
                                           'family': 'docs',
                                           'label': 'No MoU',
                                           'rank': 2,
                                           'severity': 'amber'},
                                          {'detail': "FR: check the Budget app's line budgets (₹12.5L) "
                                                     "against the MoU or grant document, in the grant page's "
                                                     'Budget section.',
                                           'family': 'budget',
                                           'label': 'Line budget not checked',
                                           'rank': 1,
                                           'severity': 'info'}],
                                'health': 'red',
                                'why': 'UC is overdue; Audit is due in 3 days; no signed MoU on file.'},
 'budget_unreadable/G-ACME-2': {'budget_flags': [],
                                'flags': [{'detail': 'Due 2026-08-01, still open (account-level — not tied '
                                                     'to a grant).',
                                           'family': 'reporting',
                                           'label': 'UC overdue',
                                           'rank': 2,
                                           'severity': 'amber'},
                                          {'detail': 'Due 2026-09-25 (account-level — not tied to a grant).',
                                           'family': 'reporting',
                                           'label': 'Audit due in 3d',
                                           'rank': 2,
                                           'severity': 'amber'},
                                          {'detail': 'Committed grant with no signed agreement on file.',
                                           'family': 'docs',
                                           'label': 'No MoU',
                                           'rank': 2,
                                           'severity': 'amber'},
                                          {'detail': 'Committed grant with no budget DOCUMENT linked. '
                                                     "(Different from 'No budget', which means the Budget "
                                                     'app has no line items.)',
                                           'family': 'docs',
                                           'label': 'No budget doc',
                                           'rank': 2,
                                           'severity': 'amber'},
                                          {'detail': 'Ends 2026-12-31 and no renewal is linked to it. Start '
                                                     'the renewal on the grant page, link the renewal you '
                                                     'already made, or mark it Not renewing.',
                                           'family': 'renewal',
                                           'label': 'Renewal not started',
                                           'rank': 2,
                                           'severity': 'amber'}],
                                'health': 'red',
                                'why': 'UC is overdue; Audit is due in 3 days; no signed MoU on file; no '
                                       'budget document linked; Renewal not started.'},
 'budget_unreadable/G-ARCH': {'budget_flags': [],
                              'flags': [{'detail': 'Smaller pledge this year. (as of 2026-09-20) — an AI '
                                                   "read of the donor's channel and email (the account's AI "
                                                   'summary), not a CRM field. Once it is handled, mark it '
                                                   'done on Tasks (Concern tab) or resolve it on the account '
                                                   'page, and it stops showing.',
                                         'family': 'concern',
                                         'label': 'Giving down',
                                         'rank': 2,
                                         'severity': 'amber'},
                                        {'detail': 'Committed grant with no signed agreement on file.',
                                         'family': 'docs',
                                         'label': 'No MoU',
                                         'rank': 2,
                                         'severity': 'amber'},
                                        {'detail': 'Committed grant with no budget DOCUMENT linked. '
                                                   "(Different from 'No budget', which means the Budget app "
                                                   'has no line items.)',
                                         'family': 'docs',
                                         'label': 'No budget doc',
                                         'rank': 2,
                                         'severity': 'amber'},
                                        {'detail': 'Grant says it reports Monthly, but nothing is scheduled.',
                                         'family': 'reporting',
                                         'label': 'No reporting dates',
                                         'rank': 1,
                                         'severity': 'info'}],
                              'health': 'amber',
                              'why': 'No signed MoU on file; no budget document linked. From the channel: '
                                     'Smaller pledge this year. (as of 2026-09-20)'},
 'budget_unreadable/G-BARE': {'budget_flags': [],
                              'flags': [{'detail': 'Committed grant with no signed agreement on file.',
                                         'family': 'docs',
                                         'label': 'No MoU',
                                         'rank': 2,
                                         'severity': 'amber'},
                                        {'detail': 'Committed grant with no budget DOCUMENT linked. '
                                                   "(Different from 'No budget', which means the Budget app "
                                                   'has no line items.)',
                                         'family': 'docs',
                                         'label': 'No budget doc',
                                         'rank': 2,
                                         'severity': 'amber'}],
                              'health': 'amber',
                              'why': 'No signed MoU on file; no budget document linked.'},
 'budget_unreadable/G-FLEX': {'budget_flags': [],
                              'flags': [{'detail': 'The funder asked for an audit first. (as of 2026-09-01) '
                                                   "— an AI read of the donor's channel and email (the "
                                                   "account's AI summary), not a CRM field. Once it is "
                                                   'handled, mark it done on Tasks (Concern tab) or resolve '
                                                   'it on the account page, and it stops showing.',
                                         'family': 'concern',
                                         'label': 'Tranche held',
                                         'rank': 3,
                                         'severity': 'red'}],
                              'health': 'red',
                              'why': 'The funder asked for an audit first. (as of 2026-09-01)'},
 'budget_unreadable/G-LATER': {'budget_flags': [],
                               'flags': [{'detail': 'Smaller pledge this year. (as of 2026-09-20) — an AI '
                                                    "read of the donor's channel and email (the account's AI "
                                                    'summary), not a CRM field. Once it is handled, mark it '
                                                    'done on Tasks (Concern tab) or resolve it on the '
                                                    'account page, and it stops showing.',
                                          'family': 'concern',
                                          'label': 'Giving down',
                                          'rank': 2,
                                          'severity': 'amber'}],
                               'health': 'amber',
                               'why': 'Smaller pledge this year. (as of 2026-09-20)'},
 'budget_unreadable/G-NORENEW': {'budget_flags': [],
                                 'flags': [{'detail': 'Smaller pledge this year. (as of 2026-09-20) — an AI '
                                                      "read of the donor's channel and email (the account's "
                                                      'AI summary), not a CRM field. Once it is handled, '
                                                      'mark it done on Tasks (Concern tab) or resolve it on '
                                                      'the account page, and it stops showing.',
                                            'family': 'concern',
                                            'label': 'Giving down',
                                            'rank': 2,
                                            'severity': 'amber'},
                                           {'detail': 'Committed grant with no budget DOCUMENT linked. '
                                                      "(Different from 'No budget', which means the Budget "
                                                      'app has no line items.)',
                                            'family': 'docs',
                                            'label': 'No budget doc',
                                            'rank': 2,
                                            'severity': 'amber'}],
                                 'health': 'amber',
                                 'why': 'No budget document linked. From the channel: Smaller pledge this '
                                        'year. (as of 2026-09-20)'},
 'budget_unreadable/G-OVERDUE': {'budget_flags': [],
                                 'flags': [{'detail': 'Due 2026-06-30, still open.',
                                            'family': 'reporting',
                                            'label': 'Quarterly Report 1 overdue',
                                            'rank': 3,
                                            'severity': 'red'},
                                           {'detail': 'Due 2026-09-30.',
                                            'family': 'reporting',
                                            'label': 'Q2 due in 8d',
                                            'rank': 2,
                                            'severity': 'amber'},
                                           {'detail': 'Smaller pledge this year. (as of 2026-09-20) — an AI '
                                                      "read of the donor's channel and email (the account's "
                                                      'AI summary), not a CRM field. Once it is handled, '
                                                      'mark it done on Tasks (Concern tab) or resolve it on '
                                                      'the account page, and it stops showing.',
                                            'family': 'concern',
                                            'label': 'Giving down',
                                            'rank': 2,
                                            'severity': 'amber'}],
                                 'health': 'red',
                                 'why': 'Quarterly Report 1 is overdue; Q2 is due in 8 days. From the '
                                        'channel: Smaller pledge this year. (as of 2026-09-20)'},
 'budget_unreadable/G-PIPE': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'budget_unreadable/G-RENEWED': {'budget_flags': [],
                                 'flags': [{'detail': 'Smaller pledge this year. (as of 2026-09-20) — an AI '
                                                      "read of the donor's channel and email (the account's "
                                                      'AI summary), not a CRM field. Once it is handled, '
                                                      'mark it done on Tasks (Concern tab) or resolve it on '
                                                      'the account page, and it stops showing.',
                                            'family': 'concern',
                                            'label': 'Giving down',
                                            'rank': 2,
                                            'severity': 'amber'}],
                                 'health': 'amber',
                                 'why': 'Smaller pledge this year. (as of 2026-09-20)'},
 'budget_unreadable/G-SAMPLE': {'budget_flags': [],
                                'flags': [{'detail': 'The funder asked for an audit first. (as of '
                                                     "2026-09-01) — an AI read of the donor's channel and "
                                                     "email (the account's AI summary), not a CRM field. "
                                                     'Once it is handled, mark it done on Tasks (Concern '
                                                     'tab) or resolve it on the account page, and it stops '
                                                     'showing.',
                                           'family': 'concern',
                                           'label': 'Tranche held',
                                           'rank': 3,
                                           'severity': 'red'},
                                          {'detail': 'Checked by fr@example.org on 2026-08-15 at ₹6.5L; the '
                                                     'Budget app now holds ₹7.0L. Check it against the '
                                                     'document again.',
                                           'family': 'budget',
                                           'label': 'Line budget changed since FR check',
                                           'rank': 2,
                                           'severity': 'amber'}],
                                'health': 'red',
                                'why': 'The funder asked for an audit first. (as of 2026-09-01) Paperwork: '
                                       'Line budget changed since FR check.'},
 'budget_unreadable/G-SOON': {'budget_flags': [],
                              'flags': [{'detail': 'Due 2026-10-06.',
                                         'family': 'reporting',
                                         'label': 'Report due in 14d',
                                         'rank': 2,
                                         'severity': 'amber'},
                                        {'detail': 'Smaller pledge this year. (as of 2026-09-20) — an AI '
                                                   "read of the donor's channel and email (the account's AI "
                                                   'summary), not a CRM field. Once it is handled, mark it '
                                                   'done on Tasks (Concern tab) or resolve it on the account '
                                                   'page, and it stops showing.',
                                         'family': 'concern',
                                         'label': 'Giving down',
                                         'rank': 2,
                                         'severity': 'amber'}],
                              'health': 'amber',
                              'why': 'Report is due in 14 days. From the channel: Smaller pledge this year. '
                                     '(as of 2026-09-20)'},
 'budget_unreadable/G-TD-1': {'budget_flags': [],
                              'flags': [{'detail': "Two emails unanswered. — an AI read of the donor's "
                                                   "channel and email (the account's AI summary), not a CRM "
                                                   'field. Once it is handled, mark it done on Tasks '
                                                   '(Concern tab) or resolve it on the account page, and it '
                                                   'stops showing.',
                                         'family': 'concern',
                                         'label': 'Slow replies',
                                         'rank': 2,
                                         'severity': 'amber'},
                                        {'detail': 'MoU says Rs 60,000 for scholarships (FR, fr@example.org, '
                                                   '2026-09-10).',
                                         'family': 'budget',
                                         'label': 'Line budget differs from MoU',
                                         'rank': 2,
                                         'severity': 'amber'},
                                        {'detail': 'Grant says it reports Quarterly, but nothing is '
                                                   'scheduled.',
                                         'family': 'reporting',
                                         'label': 'No reporting dates',
                                         'rank': 1,
                                         'severity': 'info'}],
                              'health': 'amber',
                              'why': 'Line budget differs from MoU. From the channel: Two emails '
                                     'unanswered.'},
 'budget_unreadable/G-TD-2': {'budget_flags': [],
                              'flags': [{'detail': 'Ends 2026-03-31 and no renewal is linked to it. Start '
                                                   'the renewal on the grant page, link the renewal you '
                                                   'already made, or mark it Not renewing.',
                                         'family': 'renewal',
                                         'label': 'Renewal not started',
                                         'rank': 2,
                                         'severity': 'amber'},
                                        {'detail': 'Grant says it reports Quarterly + Annual, but nothing is '
                                                   'scheduled.',
                                         'family': 'reporting',
                                         'label': 'No reporting dates',
                                         'rank': 1,
                                         'severity': 'info'}],
                              'health': 'amber',
                              'why': 'Renewal not started.'},
 'full/G-0': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'full/G-1': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'full/G-2': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'full/G-3': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'full/G-4': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'full/G-5': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'full/G-6': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'full/G-7': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'full/G-8': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'full/G-9': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'full/G-ACME-1': {'budget_flags': [{'code': 'mismatch',
                                     'delta': 250000.0,
                                     'detail': 'Budget mismatch: the Budget app commits ₹2.5L MORE than this '
                                               'grant has funds for. The CRM is the record of what the donor '
                                               "promised, so this is the Budget app's to fix -- check its "
                                               'line items for a duplicate: a lump sum entered beside its '
                                               'own breakdown, or the same line twice under slightly '
                                               'different names.',
                                     'direction': 'over',
                                     'label': 'Budget mismatch · ₹2.5L over'}],
                   'flags': [{'detail': 'Budget mismatch: the Budget app commits ₹2.5L MORE than this grant '
                                        'has funds for. The CRM is the record of what the donor promised, so '
                                        "this is the Budget app's to fix -- check its line items for a "
                                        'duplicate: a lump sum entered beside its own breakdown, or the same '
                                        'line twice under slightly different names.',
                              'family': 'budget',
                              'label': 'Budget mismatch · ₹2.5L over',
                              'rank': 3,
                              'severity': 'red'},
                             {'detail': 'Due 2026-08-01, still open (account-level — not tied to a grant).',
                              'family': 'reporting',
                              'label': 'UC overdue',
                              'rank': 2,
                              'severity': 'amber'},
                             {'detail': 'Due 2026-09-25 (account-level — not tied to a grant).',
                              'family': 'reporting',
                              'label': 'Audit due in 3d',
                              'rank': 2,
                              'severity': 'amber'},
                             {'detail': 'Committed grant with no signed agreement on file.',
                              'family': 'docs',
                              'label': 'No MoU',
                              'rank': 2,
                              'severity': 'amber'},
                             {'detail': "FR: check the Budget app's line budgets (₹12.5L) against the MoU or "
                                        "grant document, in the grant page's Budget section.",
                              'family': 'budget',
                              'label': 'Line budget not checked',
                              'rank': 1,
                              'severity': 'info'}],
                   'health': 'red',
                   'why': 'Budget mismatch: the Budget app commits ₹2.5L more than the grant holds; UC is '
                          'overdue; Audit is due in 3 days; no signed MoU on file.'},
 'full/G-ACME-2': {'budget_flags': [],
                   'flags': [{'detail': 'Due 2026-08-01, still open (account-level — not tied to a grant).',
                              'family': 'reporting',
                              'label': 'UC overdue',
                              'rank': 2,
                              'severity': 'amber'},
                             {'detail': 'Due 2026-09-25 (account-level — not tied to a grant).',
                              'family': 'reporting',
                              'label': 'Audit due in 3d',
                              'rank': 2,
                              'severity': 'amber'},
                             {'detail': 'Committed grant with no signed agreement on file.',
                              'family': 'docs',
                              'label': 'No MoU',
                              'rank': 2,
                              'severity': 'amber'},
                             {'detail': "Committed grant with no budget DOCUMENT linked. (Different from 'No "
                                        "budget', which means the Budget app has no line items.)",
                              'family': 'docs',
                              'label': 'No budget doc',
                              'rank': 2,
                              'severity': 'amber'},
                             {'detail': 'Ends 2026-12-31 and no renewal is linked to it. Start the renewal '
                                        'on the grant page, link the renewal you already made, or mark it '
                                        'Not renewing.',
                              'family': 'renewal',
                              'label': 'Renewal not started',
                              'rank': 2,
                              'severity': 'amber'}],
                   'health': 'red',
                   'why': 'UC is overdue; Audit is due in 3 days; no signed MoU on file; no budget document '
                          'linked; Renewal not started.'},
 'full/G-ARCH': {'budget_flags': [],
                 'flags': [{'detail': 'Smaller pledge this year. (as of 2026-09-20) — an AI read of the '
                                      "donor's channel and email (the account's AI summary), not a CRM "
                                      'field. Once it is handled, mark it done on Tasks (Concern tab) or '
                                      'resolve it on the account page, and it stops showing.',
                            'family': 'concern',
                            'label': 'Giving down',
                            'rank': 2,
                            'severity': 'amber'},
                           {'detail': 'Committed grant with no signed agreement on file.',
                            'family': 'docs',
                            'label': 'No MoU',
                            'rank': 2,
                            'severity': 'amber'},
                           {'detail': "Committed grant with no budget DOCUMENT linked. (Different from 'No "
                                      "budget', which means the Budget app has no line items.)",
                            'family': 'docs',
                            'label': 'No budget doc',
                            'rank': 2,
                            'severity': 'amber'},
                           {'detail': 'Grant says it reports Monthly, but nothing is scheduled.',
                            'family': 'reporting',
                            'label': 'No reporting dates',
                            'rank': 1,
                            'severity': 'info'}],
                 'health': 'amber',
                 'why': 'No signed MoU on file; no budget document linked. From the channel: Smaller pledge '
                        'this year. (as of 2026-09-20)'},
 'full/G-BARE': {'budget_flags': [{'code': 'no_budget',
                                   'delta': 0.0,
                                   'detail': 'This grant is committed but the Budget app holds no line items '
                                             'against its code. Budget it in the Budget app.',
                                   'direction': '',
                                   'label': 'No budget'}],
                 'flags': [{'detail': 'This grant is committed but the Budget app holds no line items '
                                      'against its code. Budget it in the Budget app.',
                            'family': 'budget',
                            'label': 'No budget',
                            'rank': 3,
                            'severity': 'red'},
                           {'detail': 'Committed grant with no signed agreement on file.',
                            'family': 'docs',
                            'label': 'No MoU',
                            'rank': 2,
                            'severity': 'amber'},
                           {'detail': "Committed grant with no budget DOCUMENT linked. (Different from 'No "
                                      "budget', which means the Budget app has no line items.)",
                            'family': 'docs',
                            'label': 'No budget doc',
                            'rank': 2,
                            'severity': 'amber'}],
                 'health': 'red',
                 'why': 'The Budget app has no line items for this grant; no signed MoU on file; no budget '
                        'document linked.'},
 'full/G-FLEX': {'budget_flags': [{'code': 'no_budget',
                                   'delta': 0.0,
                                   'detail': 'This grant is committed but the Budget app holds no line items '
                                             'against its code. Budget it in the Budget app. It is flexible, '
                                             'so ONE line — “General Funds” — is enough; unrestricted money '
                                             'still needs something to report against.',
                                   'direction': '',
                                   'label': 'No budget'}],
                 'flags': [{'detail': 'The funder asked for an audit first. (as of 2026-09-01) — an AI read '
                                      "of the donor's channel and email (the account's AI summary), not a "
                                      'CRM field. Once it is handled, mark it done on Tasks (Concern tab) or '
                                      'resolve it on the account page, and it stops showing.',
                            'family': 'concern',
                            'label': 'Tranche held',
                            'rank': 3,
                            'severity': 'red'},
                           {'detail': 'This grant is committed but the Budget app holds no line items '
                                      'against its code. Budget it in the Budget app. It is flexible, so ONE '
                                      'line — “General Funds” — is enough; unrestricted money still needs '
                                      'something to report against.',
                            'family': 'budget',
                            'label': 'No budget',
                            'rank': 3,
                            'severity': 'red'}],
                 'health': 'red',
                 'why': 'The funder asked for an audit first. (as of 2026-09-01) Paperwork: The Budget app '
                        'has no line items for this grant.'},
 'full/G-LATER': {'budget_flags': [],
                  'flags': [{'detail': 'Smaller pledge this year. (as of 2026-09-20) — an AI read of the '
                                       "donor's channel and email (the account's AI summary), not a CRM "
                                       'field. Once it is handled, mark it done on Tasks (Concern tab) or '
                                       'resolve it on the account page, and it stops showing.',
                             'family': 'concern',
                             'label': 'Giving down',
                             'rank': 2,
                             'severity': 'amber'}],
                  'health': 'amber',
                  'why': 'Smaller pledge this year. (as of 2026-09-20)'},
 'full/G-NORENEW': {'budget_flags': [],
                    'flags': [{'detail': 'Smaller pledge this year. (as of 2026-09-20) — an AI read of the '
                                         "donor's channel and email (the account's AI summary), not a CRM "
                                         'field. Once it is handled, mark it done on Tasks (Concern tab) or '
                                         'resolve it on the account page, and it stops showing.',
                               'family': 'concern',
                               'label': 'Giving down',
                               'rank': 2,
                               'severity': 'amber'},
                              {'detail': 'Committed grant with no budget DOCUMENT linked. (Different from '
                                         "'No budget', which means the Budget app has no line items.)",
                               'family': 'docs',
                               'label': 'No budget doc',
                               'rank': 2,
                               'severity': 'amber'}],
                    'health': 'amber',
                    'why': 'No budget document linked. From the channel: Smaller pledge this year. (as of '
                           '2026-09-20)'},
 'full/G-OVERDUE': {'budget_flags': [],
                    'flags': [{'detail': 'Due 2026-06-30, still open.',
                               'family': 'reporting',
                               'label': 'Quarterly Report 1 overdue',
                               'rank': 3,
                               'severity': 'red'},
                              {'detail': 'Due 2026-09-30.',
                               'family': 'reporting',
                               'label': 'Q2 due in 8d',
                               'rank': 2,
                               'severity': 'amber'},
                              {'detail': 'Smaller pledge this year. (as of 2026-09-20) — an AI read of the '
                                         "donor's channel and email (the account's AI summary), not a CRM "
                                         'field. Once it is handled, mark it done on Tasks (Concern tab) or '
                                         'resolve it on the account page, and it stops showing.',
                               'family': 'concern',
                               'label': 'Giving down',
                               'rank': 2,
                               'severity': 'amber'}],
                    'health': 'red',
                    'why': 'Quarterly Report 1 is overdue; Q2 is due in 8 days. From the channel: Smaller '
                           'pledge this year. (as of 2026-09-20)'},
 'full/G-PIPE': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'full/G-RENEWED': {'budget_flags': [],
                    'flags': [{'detail': 'Smaller pledge this year. (as of 2026-09-20) — an AI read of the '
                                         "donor's channel and email (the account's AI summary), not a CRM "
                                         'field. Once it is handled, mark it done on Tasks (Concern tab) or '
                                         'resolve it on the account page, and it stops showing.',
                               'family': 'concern',
                               'label': 'Giving down',
                               'rank': 2,
                               'severity': 'amber'}],
                    'health': 'amber',
                    'why': 'Smaller pledge this year. (as of 2026-09-20)'},
 'full/G-SAMPLE': {'budget_flags': [{'code': 'no_budget',
                                     'delta': 0.0,
                                     'detail': 'This grant is committed but the Budget app holds no line '
                                               'items against its code. Budget it in the Budget app.',
                                     'direction': '',
                                     'label': 'No budget'}],
                   'flags': [{'detail': 'The funder asked for an audit first. (as of 2026-09-01) — an AI '
                                        "read of the donor's channel and email (the account's AI summary), "
                                        'not a CRM field. Once it is handled, mark it done on Tasks (Concern '
                                        'tab) or resolve it on the account page, and it stops showing.',
                              'family': 'concern',
                              'label': 'Tranche held',
                              'rank': 3,
                              'severity': 'red'},
                             {'detail': 'This grant is committed but the Budget app holds no line items '
                                        'against its code. Budget it in the Budget app.',
                              'family': 'budget',
                              'label': 'No budget',
                              'rank': 3,
                              'severity': 'red'},
                             {'detail': 'Checked by fr@example.org on 2026-08-15 at ₹6.5L; the Budget app '
                                        'now holds ₹7.0L. Check it against the document again.',
                              'family': 'budget',
                              'label': 'Line budget changed since FR check',
                              'rank': 2,
                              'severity': 'amber'}],
                   'health': 'red',
                   'why': 'The funder asked for an audit first. (as of 2026-09-01) Paperwork: The Budget app '
                          'has no line items for this grant; line budget changed since FR check.'},
 'full/G-SOON': {'budget_flags': [],
                 'flags': [{'detail': 'Due 2026-10-06.',
                            'family': 'reporting',
                            'label': 'Report due in 14d',
                            'rank': 2,
                            'severity': 'amber'},
                           {'detail': 'Smaller pledge this year. (as of 2026-09-20) — an AI read of the '
                                      "donor's channel and email (the account's AI summary), not a CRM "
                                      'field. Once it is handled, mark it done on Tasks (Concern tab) or '
                                      'resolve it on the account page, and it stops showing.',
                            'family': 'concern',
                            'label': 'Giving down',
                            'rank': 2,
                            'severity': 'amber'}],
                 'health': 'amber',
                 'why': 'Report is due in 14 days. From the channel: Smaller pledge this year. (as of '
                        '2026-09-20)'},
 'full/G-TD-1': {'budget_flags': [{'code': 'mismatch',
                                   'delta': -100000.0,
                                   'detail': 'Under-allocated: the Budget app has allocated ₹1.0L LESS than '
                                             'this grant holds. The money is real; that part of it has no '
                                             'plan against it yet -- allocate it in the Budget app.',
                                   'direction': 'under',
                                   'label': 'Under-allocated · ₹1.0L'}],
                 'flags': [{'detail': "Two emails unanswered. — an AI read of the donor's channel and email "
                                      "(the account's AI summary), not a CRM field. Once it is handled, mark "
                                      'it done on Tasks (Concern tab) or resolve it on the account page, and '
                                      'it stops showing.',
                            'family': 'concern',
                            'label': 'Slow replies',
                            'rank': 2,
                            'severity': 'amber'},
                           {'detail': 'Under-allocated: the Budget app has allocated ₹1.0L LESS than this '
                                      'grant holds. The money is real; that part of it has no plan against '
                                      'it yet -- allocate it in the Budget app.',
                            'family': 'budget',
                            'label': 'Under-allocated · ₹1.0L',
                            'rank': 2,
                            'severity': 'amber'},
                           {'detail': 'MoU says Rs 60,000 for scholarships (FR, fr@example.org, 2026-09-10).',
                            'family': 'budget',
                            'label': 'Line budget differs from MoU',
                            'rank': 2,
                            'severity': 'amber'},
                           {'detail': 'Grant says it reports Quarterly, but nothing is scheduled.',
                            'family': 'reporting',
                            'label': 'No reporting dates',
                            'rank': 1,
                            'severity': 'info'}],
                 'health': 'amber',
                 'why': 'Under-allocated: ₹1.0L of the grant is not yet allocated in the Budget app; line '
                        'budget differs from MoU. From the channel: Two emails unanswered.'},
 'full/G-TD-2': {'budget_flags': [],
                 'flags': [{'detail': 'Ends 2026-03-31 and no renewal is linked to it. Start the renewal on '
                                      'the grant page, link the renewal you already made, or mark it Not '
                                      'renewing.',
                            'family': 'renewal',
                            'label': 'Renewal not started',
                            'rank': 2,
                            'severity': 'amber'},
                           {'detail': 'Grant says it reports Quarterly + Annual, but nothing is scheduled.',
                            'family': 'reporting',
                            'label': 'No reporting dates',
                            'rank': 1,
                            'severity': 'info'}],
                 'health': 'amber',
                 'why': 'Renewal not started.'},
 'minimal/G-0': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'minimal/G-1': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'minimal/G-2': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'minimal/G-3': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'minimal/G-4': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'minimal/G-5': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'minimal/G-6': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'minimal/G-7': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'minimal/G-8': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'minimal/G-9': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'minimal/G-ACME-1': {'budget_flags': [{'code': 'mismatch',
                                        'delta': 250000.0,
                                        'detail': 'Budget mismatch: the Budget app commits ₹2.5L MORE than '
                                                  'this grant has funds for. The CRM is the record of what '
                                                  "the donor promised, so this is the Budget app's to fix -- "
                                                  'check its line items for a duplicate: a lump sum entered '
                                                  'beside its own breakdown, or the same line twice under '
                                                  'slightly different names.',
                                        'direction': 'over',
                                        'label': 'Budget mismatch · ₹2.5L over'}],
                      'flags': [{'detail': 'Budget mismatch: the Budget app commits ₹2.5L MORE than this '
                                           'grant has funds for. The CRM is the record of what the donor '
                                           "promised, so this is the Budget app's to fix -- check its line "
                                           'items for a duplicate: a lump sum entered beside its own '
                                           'breakdown, or the same line twice under slightly different '
                                           'names.',
                                 'family': 'budget',
                                 'label': 'Budget mismatch · ₹2.5L over',
                                 'rank': 3,
                                 'severity': 'red'},
                                {'detail': 'Due 2026-08-01, still open (account-level — not tied to a '
                                           'grant).',
                                 'family': 'reporting',
                                 'label': 'UC overdue',
                                 'rank': 2,
                                 'severity': 'amber'},
                                {'detail': 'Due 2026-09-25 (account-level — not tied to a grant).',
                                 'family': 'reporting',
                                 'label': 'Audit due in 3d',
                                 'rank': 2,
                                 'severity': 'amber'},
                                {'detail': 'Committed grant with no signed agreement on file.',
                                 'family': 'docs',
                                 'label': 'No MoU',
                                 'rank': 2,
                                 'severity': 'amber'}],
                      'health': 'red',
                      'why': 'Budget mismatch: the Budget app commits ₹2.5L more than the grant holds; UC is '
                             'overdue; Audit is due in 3 days; no signed MoU on file.'},
 'minimal/G-ACME-2': {'budget_flags': [],
                      'flags': [{'detail': 'Due 2026-08-01, still open (account-level — not tied to a '
                                           'grant).',
                                 'family': 'reporting',
                                 'label': 'UC overdue',
                                 'rank': 2,
                                 'severity': 'amber'},
                                {'detail': 'Due 2026-09-25 (account-level — not tied to a grant).',
                                 'family': 'reporting',
                                 'label': 'Audit due in 3d',
                                 'rank': 2,
                                 'severity': 'amber'},
                                {'detail': 'Committed grant with no signed agreement on file.',
                                 'family': 'docs',
                                 'label': 'No MoU',
                                 'rank': 2,
                                 'severity': 'amber'},
                                {'detail': 'Committed grant with no budget DOCUMENT linked. (Different from '
                                           "'No budget', which means the Budget app has no line items.)",
                                 'family': 'docs',
                                 'label': 'No budget doc',
                                 'rank': 2,
                                 'severity': 'amber'}],
                      'health': 'red',
                      'why': 'UC is overdue; Audit is due in 3 days; no signed MoU on file; no budget '
                             'document linked.'},
 'minimal/G-ARCH': {'budget_flags': [],
                    'flags': [{'detail': 'Committed grant with no signed agreement on file.',
                               'family': 'docs',
                               'label': 'No MoU',
                               'rank': 2,
                               'severity': 'amber'},
                              {'detail': 'Committed grant with no budget DOCUMENT linked. (Different from '
                                         "'No budget', which means the Budget app has no line items.)",
                               'family': 'docs',
                               'label': 'No budget doc',
                               'rank': 2,
                               'severity': 'amber'},
                              {'detail': 'Grant says it reports Monthly, but nothing is scheduled.',
                               'family': 'reporting',
                               'label': 'No reporting dates',
                               'rank': 1,
                               'severity': 'info'}],
                    'health': 'amber',
                    'why': 'No signed MoU on file; no budget document linked.'},
 'minimal/G-BARE': {'budget_flags': [{'code': 'no_budget',
                                      'delta': 0.0,
                                      'detail': 'This grant is committed but the Budget app holds no line '
                                                'items against its code. Budget it in the Budget app.',
                                      'direction': '',
                                      'label': 'No budget'}],
                    'flags': [{'detail': 'This grant is committed but the Budget app holds no line items '
                                         'against its code. Budget it in the Budget app.',
                               'family': 'budget',
                               'label': 'No budget',
                               'rank': 3,
                               'severity': 'red'},
                              {'detail': 'Committed grant with no signed agreement on file.',
                               'family': 'docs',
                               'label': 'No MoU',
                               'rank': 2,
                               'severity': 'amber'},
                              {'detail': 'Committed grant with no budget DOCUMENT linked. (Different from '
                                         "'No budget', which means the Budget app has no line items.)",
                               'family': 'docs',
                               'label': 'No budget doc',
                               'rank': 2,
                               'severity': 'amber'}],
                    'health': 'red',
                    'why': 'The Budget app has no line items for this grant; no signed MoU on file; no '
                           'budget document linked.'},
 'minimal/G-FLEX': {'budget_flags': [{'code': 'no_budget',
                                      'delta': 0.0,
                                      'detail': 'This grant is committed but the Budget app holds no line '
                                                'items against its code. Budget it in the Budget app. It is '
                                                'flexible, so ONE line — “General Funds” — is enough; '
                                                'unrestricted money still needs something to report against.',
                                      'direction': '',
                                      'label': 'No budget'}],
                    'flags': [{'detail': 'This grant is committed but the Budget app holds no line items '
                                         'against its code. Budget it in the Budget app. It is flexible, so '
                                         'ONE line — “General Funds” — is enough; unrestricted money still '
                                         'needs something to report against.',
                               'family': 'budget',
                               'label': 'No budget',
                               'rank': 3,
                               'severity': 'red'}],
                    'health': 'amber',
                    'why': 'The Budget app has no line items for this grant.'},
 'minimal/G-LATER': {'budget_flags': [], 'flags': [], 'health': 'ok', 'why': ''},
 'minimal/G-NORENEW': {'budget_flags': [],
                       'flags': [{'detail': 'Committed grant with no budget DOCUMENT linked. (Different from '
                                            "'No budget', which means the Budget app has no line items.)",
                                  'family': 'docs',
                                  'label': 'No budget doc',
                                  'rank': 2,
                                  'severity': 'amber'}],
                       'health': 'amber',
                       'why': 'No budget document linked.'},
 'minimal/G-OVERDUE': {'budget_flags': [],
                       'flags': [{'detail': 'Due 2026-06-30, still open.',
                                  'family': 'reporting',
                                  'label': 'Quarterly Report 1 overdue',
                                  'rank': 3,
                                  'severity': 'red'},
                                 {'detail': 'Due 2026-09-30.',
                                  'family': 'reporting',
                                  'label': 'Q2 due in 8d',
                                  'rank': 2,
                                  'severity': 'amber'}],
                       'health': 'red',
                       'why': 'Quarterly Report 1 is overdue; Q2 is due in 8 days.'},
 'minimal/G-PIPE': {'budget_flags': [], 'flags': [], 'health': '', 'why': ''},
 'minimal/G-RENEWED': {'budget_flags': [], 'flags': [], 'health': 'ok', 'why': ''},
 'minimal/G-SAMPLE': {'budget_flags': [{'code': 'no_budget',
                                        'delta': 0.0,
                                        'detail': 'This grant is committed but the Budget app holds no line '
                                                  'items against its code. Budget it in the Budget app.',
                                        'direction': '',
                                        'label': 'No budget'}],
                      'flags': [{'detail': 'This grant is committed but the Budget app holds no line items '
                                           'against its code. Budget it in the Budget app.',
                                 'family': 'budget',
                                 'label': 'No budget',
                                 'rank': 3,
                                 'severity': 'red'}],
                      'health': 'amber',
                      'why': 'The Budget app has no line items for this grant.'},
 'minimal/G-SOON': {'budget_flags': [],
                    'flags': [{'detail': 'Due 2026-10-06.',
                               'family': 'reporting',
                               'label': 'Report due in 14d',
                               'rank': 2,
                               'severity': 'amber'}],
                    'health': 'amber',
                    'why': 'Report is due in 14 days.'},
 'minimal/G-TD-1': {'budget_flags': [{'code': 'mismatch',
                                      'delta': -100000.0,
                                      'detail': 'Under-allocated: the Budget app has allocated ₹1.0L LESS '
                                                'than this grant holds. The money is real; that part of it '
                                                'has no plan against it yet -- allocate it in the Budget '
                                                'app.',
                                      'direction': 'under',
                                      'label': 'Under-allocated · ₹1.0L'}],
                    'flags': [{'detail': 'Under-allocated: the Budget app has allocated ₹1.0L LESS than this '
                                         'grant holds. The money is real; that part of it has no plan '
                                         'against it yet -- allocate it in the Budget app.',
                               'family': 'budget',
                               'label': 'Under-allocated · ₹1.0L',
                               'rank': 2,
                               'severity': 'amber'},
                              {'detail': 'Grant says it reports Quarterly, but nothing is scheduled.',
                               'family': 'reporting',
                               'label': 'No reporting dates',
                               'rank': 1,
                               'severity': 'info'}],
                    'health': 'amber',
                    'why': 'Under-allocated: ₹1.0L of the grant is not yet allocated in the Budget app.'},
 'minimal/G-TD-2': {'budget_flags': [],
                    'flags': [{'detail': 'Grant says it reports Quarterly + Annual, but nothing is '
                                         'scheduled.',
                               'family': 'reporting',
                               'label': 'No reporting dates',
                               'rank': 1,
                               'severity': 'info'}],
                    'health': 'ok',
                    'why': ''}}

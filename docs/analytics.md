# Site analytics

`/cms/analytics` is an additional authenticated CMS view. Existing content, review, submissions and team-video administration remain unchanged. The public dashboard calls the video Worker's authenticated analytics API directly, independent of the local CMS relay. The local dashboard can select public or local data.

## Recorded data and meanings

- Page views, browser-scoped random visitor IDs (90-day lifetime), sessions (30-minute inactivity), canonical route, viewport class, referrer hostname, allowlisted action and target.
- Search words, prompts, input contents, complete external URLs, credentials, raw IPs and full user agents are never stored in analytics. Route query parameters are allowlisted independently on client and server. Admin routes are excluded from visitor statistics. DNT opts out of browser collection.
- Native detail/reader video starts and completions are observed once per element. External players record opens only, not real playback. Download counts measure clicks, not completed transfers. Browser request errors only cover pages on which JavaScript loaded.
- Successful API mutations produce separate audit records containing action, safe content ID, role, source and time. Shared admin credentials identify an administrator role, not an individual person's identity. Operations outside these APIs (manual file edits or CLI imports) are not inferred.
- Timestamps are grouped in Asia/Shanghai. Counts begin at integration; no historical visits are fabricated. Data is retained for 90 days. Anonymous metrics are estimates, not security evidence or billing-grade counts.

## Storage and delivery

Public data uses a separate SQLite `SiteAnalytics` Durable Object (`ANALYTICS`) in account `3965f240830d69b74732b49919490c94`, video-service migration v2. Existing VideoLibrary and R2 bindings are preserved. Local data uses ignored `data/analytics.sqlite3`.

Browser batches contain at most 20 events / 16 KiB. A per-tab queue holds at most 100 events, drops records older than 24 hours and backs off up to 60 seconds. Event UUIDs deduplicate delivery retries. Rate limits are 2,000 events per client per day, with a public aggregate cap of 50,000/day. These are application bounds, not Cloudflare billing caps. Public Origin checks and limits reduce abuse but are not authentication: anonymous event totals can be spoofed.

The Worker enforces an authenticated admin session (or server master credential) for GET `/admin/analytics`. Only the server master credential can POST `/admin/analytics/audit`; browser admin sessions cannot forge audit entries. Public POST `/events` cannot select audit actions. Credentials never enter static assets. Analytics responses use `Cache-Control: no-store`.

Cloud video operations persist an audit outbox, deliver asynchronously and retry via alarms. Local successful CMS operations persist an outbox and retry every 30 seconds while the local service is running, using the existing private video-service credential. UUIDs make both outboxes idempotent. Analytics failure does not intentionally fail a business operation. The local source keeps local audit records; the public source includes synchronized local and cloud operations. Local page views are never synced to public totals.

CSV includes the current aggregates, daily counts, top pages/actions/devices/referrers and **the currently displayed audit page**, not the full audit log. Aggregate tables are bounded (30 pages, 50 action/target combinations, 15 referrers); totals cover the full chosen time range. Use audit pagination for additional records.

## Verification and deployment

Run `python3 -m unittest discover -s tests -p 'test_analytics*.py'`. Cloud contract tests require an explicitly local Worker and disposable test credentials via `VISION_VIDEO_TEST_URL`, `VISION_VIDEO_TEST_ADMIN_KEY` and `VISION_VIDEO_TEST_ADMIN_PASSWORD`. Never run mutation tests against production. Run shared browser routes and cloud-admin tests with disposable stores.

Deploy video-service using credentials for the configured account, retaining existing secrets and migrations. Verify anonymous stats access is denied and authorized summaries work before publishing the frontend. Build versions local JS dependencies and the analytics/CMS shell styles to avoid mixed old/new modules after Pages deployment. Keep `analytics-contract.json` and frontend event/route allowlists aligned when adding events.

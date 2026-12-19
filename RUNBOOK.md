# Support AI judging guide

Use the existing D drive checkout and virtual environment. First restore free space on the Windows system drive so Docker Desktop can write its own logs. Start Docker Desktop in Linux container mode. Keep this demo on a trusted local machine. Chaos controls are unauthenticated.

## PowerShell

Open PowerShell and run one line at a time. Stop at any failure.

~~~powershell
Set-Location 'D:\PROJECT\ap sha hacjthon'
$env:TEMP=$PWD.Path
$env:TMP=$PWD.Path
$env:SUPPORT_EXPORT='0'
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe verify.py
Remove-Item Env:SUPPORT_EXPORT
docker info
docker compose --profile triage config -q
docker compose up -d --build
docker compose ps
docker compose logs --tail 100 otel-lgtm
Invoke-RestMethod http://localhost:8000/health
Invoke-RestMethod http://localhost:3000/api/health
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\install-dashboard.ps1
.\.venv\Scripts\python.exe verify.py baseline 60
~~~

Sign in at http://localhost:3000 with your existing local Grafana account. A fresh stock instance commonly uses admin/admin. Never reset an existing password for this procedure. Open Dashboards and search for Support AI | Operations or visit http://localhost:3000/d/support-ai . If the installer lists other dashboards and stops, identify your support dashboard in Grafana, export a JSON backup and rerun the installer with -ExistingUid YOUR_UID to append missing panels to that dashboard. Existing titles are skipped. Use the original URL in that case. Set Last 15 minutes and 10s refresh. Check Alerting > Alert rules > Support AI. No external notification destination is set.

## Incident controls

Run each command separately. Each starts healthy, injects a fault, prints trace IDs, clears the global profile in a finally block and sends a recovery probe. Never run two profiles simultaneously. Give rolling alert windows at least two minutes to clear. Repeat a burst if counters are new and need their first sample.

~~~powershell
.\.venv\Scripts\python.exe verify.py slow_rag 15
.\.venv\Scripts\python.exe verify.py poor_retrieval 30
.\.venv\Scripts\python.exe verify.py rate_limit 30
.\.venv\Scripts\python.exe verify.py mcp_retry_loop 30
.\.venv\Scripts\python.exe verify.py silent_bad 30
.\.venv\Scripts\python.exe verify.py v2_regression 30
~~~

If interrupted, recover any scenario with these commands.

~~~powershell
Invoke-RestMethod -Method Post -Uri http://localhost:8000/admin/chaos -ContentType application/json -Body '{"profile":null}'
Invoke-RestMethod http://localhost:8000/health
.\.venv\Scripts\python.exe verify.py baseline 20
~~~

| Profile | Evidence | Production action to discuss |
|---|---|---|
| slow_rag | retrieve takes at least 2.1 seconds | Check index latency and enforce retrieval deadlines |
| poor_retrieval | One irrelevant document, retrieval outcome | Reject weak matches and abstain |
| rate_limit | 429 before inference | Throttle callers and respect Retry-After |
| mcp_retry_loop | Three client and server pairs | Stop on success and deduplicate ticket writes |
| silent_bad | HTTP 200 with empty outcome | Validate final output before delivery |
| v2_regression | v2, 360 ms simulated TTFT, generic reply and increased cost | Roll back prompt and gate releases on quality |

## Grafana MCP

In Grafana Administration > Users and access > Service accounts, create a local Viewer token with query permission. Keep it out of files and screenshots.

~~~powershell
$secret = Read-Host 'Viewer token' -AsSecureString
$env:GRAFANA_SERVICE_ACCOUNT_TOKEN = [Net.NetworkCredential]::new('', $secret).Password
docker compose --profile triage up -d grafana-mcp
docker compose logs --tail 50 grafana-mcp
Remove-Item Env:GRAFANA_SERVICE_ACCOUNT_TOKEN
~~~

Connect a streamable HTTP MCP client to http://localhost:8001/mcp . List available tools and data sources first. Ask it to find the largest change in support outcomes over five minutes, query support logs, cite a matching trace ID and identify the longest child span. If Tempo tools are unavailable use Explore > Tempo with the printed ID. Verify the answer against these Explore queries.

* Prometheus — `sum by(route,outcome,prompt_version)(increase(support_requests_total[5m]))`
* Loki — `{service_name="customer-support-demo"} |= "outcome="`
* Tempo — `{ resource.service.name = "customer-support-demo" && span.retain = true }`

Look for the synthetic canaries in verify.py in Loki and the raw Tempo trace JSON. Inspect exemplars on a fault histogram. Routine healthy exemplars may point to discarded traces. Compare increases of otelcol_receiver_accepted_spans_total and otelcol_exporter_sent_spans_total over an isolated stable 10-minute interval. Check collector export failures and queue backlog first. Report 100 times (received minus sent) divided by received only for positive received counts. Measure actual bytes separately before claiming storage savings. Confirm metric names in Explore as image versions may change suffixes.

## Five-minute presentation

* 0:00–0:45 Show healthy traffic and p95. Explain why HTTP success alone misses an unusable answer.
* 0:45–1:30 Have the judge inject a mystery profile or run silent_bad. Watch quality counts and alert state. Avoid reading the profile from health.
* 1:30–2:30 Ask MCP for the outcome breakdown and affected prompt version. Compare the time window with Loki.
* 2:30–3:30 Open the incident trace. Locate retrieval, prompt, inference and tool attempts. Explain which stage accounts for the symptom using the evidence table.
* 3:30–4:15 Show the cleared profile and new successful requests. Distinguish recovery from the delayed alert reset.
* 4:15–5:00 Show privacy checks and collector counts. Explain why failures are retained and only 10 percent of routine traces are targeted.

## Submission gates

- [x] Starter tests passed and all six mock profiles exercised offline with recovery.
- [x] Compose configuration parsed. Original .env preserved.
- [ ] Recheck final histogram configuration, run containers and confirm all exporters healthy.
- [ ] Verify single dashboard, panel data, exemplars, trace links and PII searches live.
- [ ] Capture alert firing and recovery, MCP transcript and measured sampling savings.
- [ ] Exclude .env, test-run.log, virtual environments and tokens from submission.

The mock cost model uses illustrative USD 0.15 and 0.60 per million input and output tokens and INR 85 per USD. Mock usage is estimated. Quality detection covers known failure patterns and does not validate arbitrary factual claims. The agent calls inference before tools in the starter. Tool results remain separate from model output. Preserve the deliberate fault paths for judging.

Stop without deleting the containers using `docker compose --profile triage stop`.

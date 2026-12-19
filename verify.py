"""Standalone offline integration check or live incident driver."""
import sys
import os
import time
import httpx

profiles = {"slow_rag":"ok","poor_retrieval":"retrieval","silent_bad":"empty",
            "v2_regression":"ungrounded","mcp_retry_loop":"retry","rate_limit":"limited"}
offline = len(sys.argv)==1
if offline:
    os.environ["SUPPORT_EXPORT"]="0"
    from demo import server, signals
    from fastapi.testclient import TestClient
    from opentelemetry import trace, metrics
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import InMemoryMetricReader
    from opentelemetry.sdk._logs.export import SimpleLogRecordProcessor, InMemoryLogRecordExporter
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    reader = InMemoryMetricReader()
    metrics.set_meter_provider(MeterProvider(metric_readers=[reader]))
    logs = InMemoryLogRecordExporter()
    lp = signals.LoggerProvider()
    lp.add_log_record_processor(SimpleLogRecordProcessor(logs))
    signals.logger = lp.get_logger("check")
    original = httpx.AsyncClient
    httpx.AsyncClient = lambda **kw: original(transport=httpx.ASGITransport(app=server.app),**kw)
    client = TestClient(server.app)
else:
    client = httpx.Client(base_url="http://localhost:8000",timeout=15)

def chaos(profile):
    client.post("/admin/chaos",json={"profile":profile}).raise_for_status()

private = "canary@example.org ABCDE1234F 9876543210"
def request(profile=None):
    start=time.monotonic()
    response=client.post("/agent",json={"question":"refund policy "+private})
    assert response.status_code==(429 if profile=="rate_limit" else 200)
    body=response.json()
    if profile=="slow_rag": assert time.monotonic()-start>=2
    if not profile:
        assert body["answer"] and body["prompt_version"]=="v1" and body["mcp_calls"]==1
    if offline:
        root=next(s for s in reversed(exporter.get_finished_spans()) if s.name=="/agent")
        assert root.attributes["outcome"]==profiles.get(profile,"ok"),root.attributes
        assert logs.get_finished_logs()[-1].log_record.trace_id==root.context.trace_id
        if profile=="mcp_retry_loop":
            group=[s for s in exporter.get_finished_spans() if s.context.trace_id==root.context.trace_id]
            parents={s.context.span_id for s in group if s.name=="execute_mcp_tool"}
            assert len(parents)==3 and {s.parent.span_id for s in group if s.name=="/mcp/tools"}==parents
    print(profile or "baseline",response.status_code,response.headers["x-trace-id"])

for profile in (profiles if offline else sys.argv[1:2]):
    assert profile in profiles or profile=="baseline"
    chaos(None)
    request()
    try:
        chaos(None if profile=="baseline" else profile)
        for _ in range(1 if offline else int(sys.argv[2]) if len(sys.argv)>2 else 12):
            request(None if profile=="baseline" else profile)
            if not offline: time.sleep(1)
    finally:
        chaos(None)
    request()
if offline:
    snapshot=reader.get_metrics_data().to_json()
    assert "support_requests" in snapshot and "support_cost" in snapshot
    evidence=snapshot+str([s.to_json() for s in exporter.get_finished_spans()])+str([l.log_record.body for l in logs.get_finished_logs()])
    assert all(value not in evidence for value in private.split())
    print("PASS",len(exporter.get_finished_spans()),"spans",len(logs.get_finished_logs()),"logs")


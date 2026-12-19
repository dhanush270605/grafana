"""Only fixed vocabulary and numeric measurements leave the request boundary."""
from opentelemetry._logs import get_logger
import time
from contextvars import ContextVar
from functools import wraps
from opentelemetry import metrics, trace
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.view import View, ExplicitBucketHistogramAggregation
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk._logs import LoggerProvider
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
from opentelemetry.exporter.otlp.proto.grpc._log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter

state = ContextVar("observations", default=None)
wire = TraceContextTextMapPropagator()
tracer = trace.get_tracer("support")
meter = metrics.get_meter("support")
logger = get_logger("support.audit")


duration = meter.create_histogram("support_duration_seconds")
stage_time = meter.create_histogram("support_stage_seconds")
ttft = meter.create_histogram("support_ttft_seconds")
requests = meter.create_counter("support_requests")
tokens = meter.create_counter("support_tokens")
cost = meter.create_counter("support_cost")
spans = meter.create_counter("support_spans")


def setup(endpoint):
    resource = Resource.create({"service.name": "customer-support-demo"})
    reader = PeriodicExportingMetricReader(
        OTLPMetricExporter(endpoint=endpoint, insecure=True), export_interval_millis=5000)
    latency = View(instrument_name="support_*_seconds",
                   aggregation=ExplicitBucketHistogramAggregation(
                       boundaries=[0.005,0.025,0.05,0.1,0.15,0.25,0.4,0.5,0.75,1,1.5,2,2.5,3,5,10,30,60]))
    metrics.set_meter_provider(MeterProvider(resource=resource, metric_readers=[reader], views=[latency]))
    provider = LoggerProvider(resource=resource)
    provider.add_log_record_processor(BatchLogRecordProcessor(
        OTLPLogExporter(endpoint=endpoint, insecure=True)))
    global logger
    logger = provider.get_logger("support.audit")


def headers():
    carrier = {}
    wire.inject(carrier)
    return carrier


def observe(name):
    return tracer.start_as_current_span(name, record_exception=False)


def stage(fn):
    @wraps(fn)
    async def run(*args, **kwargs):
        data = state.get()
        if data is None:
            return await fn(*args, **kwargs)
        name = fn.__name__
        start = time.monotonic()
        with observe(name) as span:
            span.set_attribute("gen_ai.operation.name", {"infer":"chat","execute_mcp_tool":"execute_tool"}.get(name,name))
            if name == "execute_mcp_tool":
                data["calls"] += 1
                span.set_attribute("gen_ai.tool.name", args[0])
                span.set_attribute("attempt", data["calls"])
            try:
                result = await fn(*args, **kwargs)
            finally:
                stage_time.record(time.monotonic()-start, {"stage":name})
                spans.add(1)
            if name == "retrieve":
                data["docs"] = len(result)
                data["poor"] = not result or result[0]["id"] == "irrelevant-document"
                span.set_attribute("documents", len(result))
                span.set_attribute("poor", data["poor"])
            if name == "infer":
                version = args[1] if args[1] in ("v1","v2") else "other"
                data["version"] = version
                labels = {"prompt_version":version}
                model = result.get("model","mock")
                span.set_attribute("gen_ai.request.model", model)
                span.set_attribute("prompt.version", version)
                if model == "mock" and "ttft_ms" in result:
                    ttft.record(result["ttft_ms"]/1000, labels)
                total = result.get("tokens",0)
                output = result.get("output_tokens", min(total,len(result["answer"].split())*(3 if version=="v2" else 1)))
                for direction, count in (("input",total-output),("output",output)):
                    tokens.add(count, dict(labels,direction=direction))
                    span.set_attribute(f"gen_ai.usage.{direction}_tokens",count)
                usd = ((total-output)*0.15 + output*0.60)/1e6
                data["usd"] = usd
                span.set_attribute("cost.usd",usd)
                for currency, amount in (("USD",usd),("INR",usd*85)):
                    cost.add(amount, dict(labels,currency=currency))
            return result
    return run


def quality(answer):
    data = state.get()
    if data is not None:
        data["quality"] = ("empty" if not answer.strip() else
                           "retrieval" if data.get("poor") else
                           "ungrounded" if answer.startswith(("Your request has been processed","I could not find")) else "ok")


async def audit(request, call_next):
    path = request.url.path
    tool = path.startswith("/mcp/tools/")
    if not tool and path not in ("/ask","/rag","/agent"):
        return await call_next(request)
    route = "/mcp/tools" if tool else path
    data = {"calls":0}
    token = state.set(data)
    start = time.monotonic()
    code = 500
    with tracer.start_as_current_span(route, context=wire.extract(request.headers),
            kind=trace.SpanKind.SERVER, record_exception=False) as span:
        try:
            response = await call_next(request)
            code = response.status_code
            response.headers["X-Trace-Id"] = format(span.get_span_context().trace_id,"032x")
            return response
        finally:
            state.reset(token)
            elapsed = time.monotonic()-start
            outcome = ("limited" if code==429 else "error" if code>=400 else
                       "retry" if data["calls"]>1 else data.get("quality","ok"))
            labels = dict(route=route,prompt_version=data.get("version","none"))
            if code>=400:
                span.set_status(trace.StatusCode.ERROR)
            span.set_attributes({**data,**labels,"http.response.status_code":code,
                                 "outcome":outcome,"retain":outcome!="ok" or data.get("usd",0)>=0.000025})
            spans.add(1)
            if not tool:
                duration.record(elapsed,labels)
                requests.add(1,dict(labels,outcome=outcome))
                logger.emit(body="route=%s status=%s outcome=%s version=%s calls=%s docs=%s duration_ms=%.1f" % (
                            route,code,outcome,labels["prompt_version"],data["calls"],data.get("docs",0),elapsed*1000))


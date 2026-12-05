"""Serial orchestration, admitted only with simulated adapters in this phase.

No Docker, subprocess, HTTP, database or product imports. The orchestration
is reusable; a native adapter and its admission gate require a later review.
"""
from __future__ import annotations
import asyncio
from collections import Counter
from dataclasses import asdict, dataclass, field
import math
from typing import Protocol

SCHEDULE = ('A', 'B', 'B', 'A', 'B', 'A', 'A', 'B')
BASELINE = '750cfa17b8283daa6be2d9af8a80da998269803c'
CANDIDATE = '962b0d3981020c08e75c28747a10aa0fe12e1b80'

class InvalidRun(RuntimeError): pass

@dataclass(frozen=True)
class Plan:
    schedule: tuple[str, ...] = SCHEDULE
    samples_per_leg: int = 25
    warmups_per_leg: int = 4
    gap_seconds: float = 2.2
    deadline_seconds: float = 1800
    startup_timeout_seconds: float = 100
    request_timeout_seconds: float = 25
    cleanup_timeout_seconds: float = 35
    page_size: int = 20
    warmup_status: str = 'PROPOSED_NOT_APPROVED'
    memory_status: str = 'PROPOSED_NOT_CALIBRATED'
    app_memory_mib: int = 1024
    required_budget_mib: int = 2240

    def validate(self):
        if self.schedule != SCHEDULE or self.samples_per_leg != 25:
            raise InvalidRun('The proposed cross-order must retain 100 measured requests per variant')
        if type(self.warmups_per_leg) is not int or self.warmups_per_leg < 0:
            raise InvalidRun('Warmup count must be an explicit nonnegative proposal')
        if self.gap_seconds != 2.2 or self.deadline_seconds != 1800:
            raise InvalidRun('Do not change the 2.2-second gap or 30-minute deadline')
        if (self.startup_timeout_seconds,self.request_timeout_seconds,self.cleanup_timeout_seconds)!=(100,25,35):
            raise InvalidRun('Changed stage deadlines require a separate review')
        if self.page_size != 20 or self.app_memory_mib != 1024 or self.required_budget_mib != 2240:
            raise InvalidRun('Changed inputs or resource proposal require a separate review')
        if self.warmup_status != 'PROPOSED_NOT_APPROVED' or self.memory_status != 'PROPOSED_NOT_CALIBRATED':
            raise InvalidRun('This harness may not turn proposals into approvals')

@dataclass(frozen=True)
class Target:
    owner: str
    leg: int
    variant: str
    source: str
    @property
    def key(self): return f'{self.owner}-leg-{self.leg}-{self.variant.lower()}'

@dataclass(frozen=True)
class Response:
    status: int
    source: str
    headers_ms: float
    body_bytes: int
    raw_body_sha256: str
    business_sha256: str
    sql_count: int | None
    server_timing: str

class Clock(Protocol):
    def now(self) -> float: ...
    async def sleep(self, seconds: float): ...

class Processes(Protocol):
    simulated: bool
    async def owned_live(self, owner: str) -> tuple[str, ...]: ...
    async def start(self, target: Target): ...
    async def ready(self, target: Target) -> str: ...
    async def stop(self, target: Target): ...
    async def cleanup(self, owner: str, targets: tuple[Target, ...]) -> tuple[str, ...]: ...

class Transport(Protocol):
    simulated: bool
    async def open(self, target: Target): ...
    async def request(self, target: Target) -> Response: ...
    async def close_target(self, target: Target): ...
    async def close(self): ...

class Verifier(Protocol):
    simulated: bool
    async def snapshot(self, phase: str) -> str: ...
    async def close(self): ...

class Control(Protocol):
    def check(self): ...

@dataclass
class Result:
    status: str = 'RUNNING_DRY_SIMULATION'
    simulated: bool = True
    aggregation_allowed: bool = False
    samples: list[dict] = field(default_factory=list)
    warmups: list[dict] = field(default_factory=list)
    discarded_leg_samples: list[dict] = field(default_factory=list)
    legs: list[dict] = field(default_factory=list)
    stages: list[dict] = field(default_factory=list)
    cleanup: dict = field(default_factory=dict)
    error: dict | None = None
    plan: dict = field(default_factory=dict)
    elapsed_virtual_seconds: float = 0
    cancelled_during_cleanup: bool = False

    def json(self): return asdict(self)

class SerialRunner:
    def __init__(self, plan: Plan, clock: Clock, processes: Processes,
                 transport: Transport, verifier: Verifier, control: Control,
                 owner='dry-g1-serial-20261205'):
        self.plan=plan;self.clock=clock;self.processes=processes
        self.transport=transport;self.verifier=verifier;self.control=control;self.owner=owner
        self.result=Result(plan=asdict(plan));self.targets=[]
        self.start_time=0.;self.deadline=0.;self.last_request_end=None
        self.reference=None;self._used=False

    def check(self):
        self.control.check()
        if self.clock.now() >= self.deadline: raise InvalidRun('SLOT_TIME_LIMIT_30_MINUTES')

    async def bounded(self, fn, phase, timeout=None):
        self.check();started=self.clock.now()
        budget=min(self.deadline-started, timeout or self.plan.deadline_seconds)
        try:
            value=await asyncio.wait_for(fn(), timeout=budget)
            self.check()
            if self.clock.now()-started > budget+1e-9: raise InvalidRun('STAGE_TIMEOUT: '+phase)
            return value
        finally:
            self.result.stages.append(dict(stage=phase,start=started-self.start_time,
                end=self.clock.now()-self.start_time,measured_http=False))

    async def inventory(self, expected=()):
        live=await self.bounded(lambda:self.processes.owned_live(self.owner),'owned_inventory',5)
        if tuple(live) != tuple(expected): raise InvalidRun('UNEXPECTED_OWNED_APP_INVENTORY')

    async def one(self, target, measured, index):
        # Retain the old driver's conservative gap from prior body completion,
        # which also guarantees at least 2.2 seconds between request starts.
        if self.last_request_end is not None:
            wait=self.last_request_end+self.plan.gap_seconds-self.clock.now()
            if wait>0: await self.bounded(lambda:self.clock.sleep(wait),'spacing')
        await self.inventory((target.key,));self.check()
        separated = callable(getattr(self.transport, 'receive', None))
        async def timed_http():
            started=self.clock.now()
            response=await (self.transport.receive(target) if separated else self.transport.request(target))
            return response,started,self.clock.now()
        response,started,ended=await self.bounded(timed_http,'http_request',self.plan.request_timeout_seconds)
        self.last_request_end=ended
        if separated:
            # Hashing/parsing is deliberately excluded from body-complete HTTP.
            raw=response
            response=await self.bounded(lambda:self.transport.decode(target,raw),'payload_validation',5)
        elapsed=(ended-started)*1000
        if type(response.body_bytes) is not int or response.body_bytes<1:
            raise InvalidRun('EMPTY_OR_INVALID_HTTP_BODY')
        if response.status!=200 or response.source!=target.source:
            raise InvalidRun('HTTP_STATUS_OR_SOURCE_MISMATCH')
        if type(response.sql_count) is not int or response.sql_count<0 or not response.server_timing:
            raise InvalidRun('MISSING_NATIVE_SQL_INSTRUMENTATION')
        if not math.isfinite(response.headers_ms) or not 0<=response.headers_ms<=elapsed+1e-6:
            raise InvalidRun('INVALID_HEADERS_TIMING')
        for digest in [response.raw_body_sha256,response.business_sha256]:
            if len(digest)!=64 or any(c not in '0123456789abcdef' for c in digest):
                raise InvalidRun('MISSING_PAYLOAD_FINGERPRINT')
        if self.reference is None:self.reference=response.business_sha256
        if self.reference!=response.business_sha256:raise InvalidRun('BUSINESS_PARITY_FAILED')
        row=dict(leg=target.leg,variant=target.variant,source=target.source,index=index,
            start=started-self.start_time,end=ended-self.start_time,http_ms=elapsed,
            headers_ms=response.headers_ms,body_bytes=response.body_bytes,
            raw_body_sha256=response.raw_body_sha256,business_sha256=response.business_sha256,
            sql_count=response.sql_count,server_timing=response.server_timing,simulated=True)
        (self.result.samples if measured else self.result.warmups).append(row)

    async def cleanup(self):
        errors=[]
        # Cleanup is outside the measurement deadline but has its own hard
        # bound. It may act only on this run's predeclared targets, including
        # a launch which failed before returning readiness.
        async def remove():
            try:await self.transport.close()
            except BaseException as e:errors.append(type(e).__name__+': transport close')
            try:await self.verifier.close()
            except BaseException as e:errors.append(type(e).__name__+': verifier close')
            remaining=await self.processes.cleanup(self.owner,tuple(self.targets))
            if remaining:errors.append('OWNED_APPS_REMAIN')
            return tuple(remaining)
        started=self.clock.now();remaining=None
        try:
            remaining=await asyncio.wait_for(remove(),timeout=self.plan.cleanup_timeout_seconds)
            if self.clock.now()-started>self.plan.cleanup_timeout_seconds+1e-9:errors.append('CLEANUP_TIMEOUT')
        except BaseException as e:errors.append(type(e).__name__+': cleanup')
        self.result.cleanup=dict(verified=not errors,remaining_owned=remaining,errors=errors,
            elapsed_seconds=self.clock.now()-started,owned_targets_only=True)

    async def run(self):
        if self._used:raise InvalidRun('Runner instances are single-use')
        self._used=True;self.plan.validate()
        if not all(getattr(x,'simulated',False) is True for x in [self.processes,self.transport,self.verifier]):
            raise InvalidRun('NATIVE_EXECUTION_NOT_ADMITTED_IN_THIS_CHECKPOINT')
        self.start_time=self.clock.now();self.deadline=self.start_time+self.plan.deadline_seconds
        leg_offset=0;leg_started=False
        try:
            await self.inventory()
            before=await self.bounded(lambda:self.verifier.snapshot('before'),'verification_before')
            if not before:raise InvalidRun('MISSING_BEFORE_FINGERPRINT')
            for leg,label in enumerate(self.plan.schedule,1):
                await self.inventory();self.check()
                target=Target(self.owner,leg,label,BASELINE if label=='A' else CANDIDATE)
                # Record ownership before launch so partial-start failures can
                # always be swept by the same, narrowly owned cleanup adapter.
                self.targets.append(target);leg_offset=len(self.result.samples);leg_started=True
                await self.bounded(lambda:self.processes.start(target),'startup',self.plan.startup_timeout_seconds)
                source=await self.bounded(lambda:self.processes.ready(target),'readiness',self.plan.startup_timeout_seconds)
                if source!=target.source:raise InvalidRun('HEALTH_SOURCE_MISMATCH')
                await self.inventory((target.key,))
                await self.bounded(lambda:self.transport.open(target),'transport_open',5)
                for i in range(self.plan.warmups_per_leg):await self.one(target,False,i)
                for i in range(self.plan.samples_per_leg):await self.one(target,True,i)
                await self.bounded(lambda:self.transport.close_target(target),'transport_close',5)
                await self.bounded(lambda:self.processes.stop(target),'stop',self.plan.cleanup_timeout_seconds)
                await self.inventory()
                self.result.legs.append(dict(leg=leg,variant=label,measured=self.plan.samples_per_leg,
                    warmups=self.plan.warmups_per_leg,app_stopped=True))
                leg_started=False
            await self.inventory()
            after=await self.bounded(lambda:self.verifier.snapshot('after'),'verification_after')
            if before!=after:raise InvalidRun('POST_RUN_FIXTURE_DRIFT')
            if Counter(r['variant'] for r in self.result.samples)!=Counter(A=100,B=100):
                raise InvalidRun('INCOMPLETE_SAMPLE_COUNTS')
            self.result.status='DRY_RUN_COMPLETE_NOT_A_B_RESULT'
        except BaseException as e:
            if leg_started:
                self.result.discarded_leg_samples=self.result.samples[leg_offset:]
                self.result.samples=self.result.samples[:leg_offset]
            self.result.status='CANCELLED_INVALID' if isinstance(e,asyncio.CancelledError) else 'INVALID_NO_AGGREGATE'
            self.result.error=dict(type=type(e).__name__,message=str(e))
        finally:
            cleanup=asyncio.create_task(self.cleanup())
            while True:
                try:
                    await asyncio.shield(cleanup)
                    break
                except asyncio.CancelledError:
                    # Honor cancellation by ending the run, but finish the
                    # separately bounded owned cleanup even on a second cancel.
                    self.result.cancelled_during_cleanup=True
                    self.result.status='CANCELLED_INVALID'
            if not self.result.cleanup.get('verified'):self.result.status='CLEANUP_UNCERTAIN'
            self.result.elapsed_virtual_seconds=self.clock.now()-self.start_time
        return self.result

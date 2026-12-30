"""Durable webhook delivery (audit F-09).

Deliveries are an outbox: ``log_audit_entry`` commits pending rows together with the
audit event, and a single worker thread claims due rows under a database lease,
attempts each once, and reschedules failures via ``next_attempt_at``. Retries
therefore survive process restarts, and replicas never race the same row.

Targets are refused when they resolve to a non-public address (SSRF guard) and
response bodies are read from the network up to a fixed cap. The resolve-then-check
leaves a DNS-rebinding window (a hostile resolver could answer differently on the
delivery connection); closing it needs a pinned-address transport, deliberately out
of scope here.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import logging
import socket
import threading
from collections.abc import Callable, Iterator
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from time import monotonic
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

import httpx

from app.backend.app.constants import WEBHOOK_RESPONSE_PREVIEW_CHARS
from app.backend.app.errors import ApiError
from app.backend.app.slack.blocks import escape_slack_text

if TYPE_CHECKING:
    from app.backend.app.repository import ProjectRepository

logger = logging.getLogger(__name__)


def _default_resolver(host: str) -> list[str]:
    infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    return [str(info[4][0]) for info in infos]


def parse_webhook_target_url(url: str) -> tuple[str, str]:
    """Validate before saving or sending, including subscriptions created by older versions."""
    try:
        parsed = urlparse(url)
        host = parsed.hostname
        # Accessing .port checks numeric syntax and the upper bound. HTTPX
        # also validates the request URL, including international hostnames.
        if host and parsed.port != 0 and not any(char.isspace() for char in host):
            httpx.URL(url)
            return parsed.scheme, host
    except (ValueError, httpx.InvalidURL):
        pass  # Parser errors can include part of a private delivery URL.
    raise ValueError("Webhook target_url must have a valid host and port")


class _PreviewStream(httpx.SyncByteStream):
    """Bound the raw stream even when the decoder has no text to yield yet."""

    def __init__(self, response: httpx.Response, timeout: float) -> None:
        assert isinstance(response.stream, httpx.SyncByteStream)
        self._stream = response.stream
        self._deadline = monotonic() + timeout
        self._timer: threading.Timer | None = None
        # HTTPX's read timeout restarts on every socket read. Interrupt a
        # pending read too, but never shut down a multiplexed connection.
        network = response.extensions.get("network_stream")
        if network is not None and response.http_version in {"HTTP/1.0", "HTTP/1.1"}:
            sock = network.get_extra_info("socket")
            if isinstance(sock, socket.socket):
                self._timer = threading.Timer(timeout, self._interrupt, args=(sock,))
                self._timer.start()

    @staticmethod
    def _interrupt(sock: socket.socket) -> None:
        with suppress(OSError):
            sock.shutdown(socket.SHUT_RDWR)

    def __iter__(self) -> Iterator[bytes]:
        for chunk in self._stream:
            if monotonic() >= self._deadline:
                raise httpx.ReadTimeout("Webhook response preview timed out")
            yield chunk
        # With no Content-Length, a timeout can look like a clean EOF.
        if monotonic() >= self._deadline:
            raise httpx.ReadTimeout("Webhook response preview timed out")

    def close(self) -> None:
        # Disarm the timer before HTTPX returns the connection to its pool.
        if self._timer is not None:
            self._timer.cancel()
            self._timer.join()
        self._stream.close()


class WebhookService:
    retry_schedule_seconds = (1, 5, 30, 300, 1800)
    max_attempts = 5
    response_body_cap_bytes = 65536
    response_body_timeout_seconds = 10.0
    lease_seconds = 60.0
    poll_interval_seconds = 1.0
    claim_batch_size = 10

    def __init__(
        self,
        repository: ProjectRepository,
        *,
        environment: str,
        client: httpx.Client | None = None,
        clock: Callable[[], datetime] | None = None,
        resolver: Callable[[str], list[str]] | None = None,
    ) -> None:
        self.repository = repository
        self.environment = environment
        self.clock = clock or (lambda: datetime.now(UTC))
        self.resolver = resolver or _default_resolver
        self.client = client or httpx.Client(timeout=10.0, follow_redirects=False)
        self._owns_client = client is None
        self._closed = False
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._worker: threading.Thread | None = None

    # -- worker lifecycle ---------------------------------------------------

    def start_worker(self) -> None:
        """Start the outbox worker; also drains rows left over from a previous run."""
        if self._worker is not None or self._closed:
            return
        self._worker = threading.Thread(target=self._worker_loop, name="webhook-outbox", daemon=True)
        self._worker.start()

    def notify_enqueued(self) -> None:
        """Called after an enqueue commits; wakes the worker without polling delay."""
        self._wake.set()

    def shutdown(self, *, wait: bool = True) -> None:
        self._closed = True
        self._stop.set()
        self._wake.set()
        if self._worker is not None and wait:
            self._worker.join(timeout=30.0)
        self._worker = None
        if self._owns_client:
            self.client.close()

    def _worker_loop(self) -> None:
        while not self._stop.is_set():
            try:
                processed = self.run_due_deliveries()
            except Exception:
                logger.exception("webhooks: worker pass failed")
                processed = 0
            if processed and not self._stop.is_set():
                continue
            self._wake.wait(timeout=self.poll_interval_seconds)
            self._wake.clear()

    # -- delivery -----------------------------------------------------------

    def run_due_deliveries(self, *, limit: int | None = None) -> int:
        """Claim due outbox rows and attempt each once. Returns rows processed.

        The worker loop calls this repeatedly; tests call it directly with an
        injected clock, so retry schedules are asserted without real sleeps.
        """
        # Keep the due cutoff fixed so a retry cannot re-enter this pass.
        started_at = self.clock()
        lease = timedelta(seconds=self.lease_seconds)
        batch_size = self.claim_batch_size if limit is None else max(1, int(limit))
        processed = 0
        while processed < batch_size and not self._stop.is_set():
            now = self.clock()
            if now >= started_at + lease:
                break
            # Only reserve work we can start now. Earlier requests must not
            # consume the next delivery's lease or block another worker.
            expires_at = now + lease
            claimed = self.repository.claim_due_webhook_deliveries(
                now=started_at.isoformat(),
                lease_expires_at=expires_at.isoformat(),
                limit=1,
            )
            if not claimed or self.clock() >= expires_at:
                break
            self._attempt_claimed_delivery(claimed[0])
            processed += 1
        return processed

    def _attempt_claimed_delivery(self, delivery: dict[str, Any]) -> None:
        # Share one connection for both reads and release it before network I/O.
        with self.repository.read_snapshot():
            subscription = self.repository.get_webhook_subscription(
                str(delivery["subscription_id"]), include_secret=True
            )
            if subscription is not None and not subscription.get("enabled", True):
                subscription = None
            event = self.repository.get_audit_entry(int(delivery["event_id"])) if subscription is not None else None
        if subscription is None:
            self._record_outcome(
                delivery,
                final=True,
                error_message="Webhook subscription missing or disabled",
            )
            return
        if event is None:
            self._record_outcome(delivery, final=True, error_message="Audit event no longer exists")
            return
        self._attempt_once(subscription, event, delivery, final=False)

    def _attempt_once(
        self,
        subscription: dict[str, Any],
        audit_event: dict[str, Any],
        delivery: dict[str, Any],
        *,
        final: bool,
    ) -> None:
        """One HTTP attempt; records the outcome. ``final`` forbids rescheduling."""
        target_url = str(subscription["target_url"])
        blocked_reason = self._target_blocked_reason(target_url)
        if blocked_reason is not None:
            # A private target does not become public by waiting: fail, no retry.
            self._record_outcome(delivery, final=True, error_message=blocked_reason)
            return

        body = self._build_body(subscription, audit_event)
        headers = self._build_headers(subscription, body)
        try:
            request = self.client.build_request("POST", target_url, content=body, headers=headers)
            # Subscription reads and DNS resolution can outlast a worker's
            # lease. Manual test deliveries have no lease.
            expires_at = delivery["lease_expires_at"]
            if expires_at is not None and self.clock() >= datetime.fromisoformat(expires_at):
                return
            response = self.client.send(request, stream=True)
        except httpx.HTTPError as exc:
            self._record_outcome(delivery, final=final, error_message=str(exc))
            return

        try:
            # Commit the receiver's decision before a slow body can outlive
            # the lease. A retry can finish while we read this preview.
            code = response.status_code
            delivered = 200 <= code < 300
            attempt = self._record_outcome(
                delivery,
                delivered=delivered,
                final=final or code < 500,
                response_code=code,
                error_message=None if delivered else f"HTTP {code}",
            )
            if attempt is None:
                return  # Another worker already owns this delivery.
            preview = self._response_preview(response)
        finally:
            with suppress(httpx.HTTPError):
                response.close()

        if preview:
            self.repository.update_webhook_response_body(
                str(delivery["id"]), attempt_count=attempt, response_body=preview,
            )

    def _response_preview(self, response: httpx.Response) -> str:
        """Limit the network read before applying the history's text limit."""
        if not response.is_closed:
            response.stream = _PreviewStream(response, self.response_body_timeout_seconds)
        raw = bytearray()
        suffix = ""
        try:
            for chunk in response.iter_bytes():
                remaining = self.response_body_cap_bytes - len(raw)
                raw.extend(chunk[:remaining])
                if len(chunk) > remaining:
                    suffix = f" …[truncated at {self.response_body_cap_bytes} bytes]"
                    break
        except httpx.HTTPError:
            suffix = " …[incomplete response]"
        # A binary response can contain NUL, which PostgreSQL rejects in TEXT.
        text = raw.decode("utf-8", errors="replace").replace("\x00", "\ufffd")
        if not suffix and len(text) > WEBHOOK_RESPONSE_PREVIEW_CHARS:
            suffix = " …[truncated]"
        return text[: WEBHOOK_RESPONSE_PREVIEW_CHARS - len(suffix)] + suffix

    def _record_outcome(
        self,
        delivery: dict[str, Any],
        *,
        delivered: bool = False,
        final: bool = False,
        response_code: int | None = None,
        error_message: str | None = None,
    ) -> int | None:
        """Return the committed attempt number, or None if the claim was lost."""
        attempt_number = int(delivery["attempt_count"]) + 1
        if delivered:
            status = "delivered"
            next_attempt_at = None
        elif final or attempt_number >= self.max_attempts:
            status = "failed"
            next_attempt_at = None
        else:
            status = "retrying"
            delay = self.retry_schedule_seconds[min(attempt_number - 1, len(self.retry_schedule_seconds) - 1)]
            next_attempt_at = (self.clock() + timedelta(seconds=delay)).isoformat()
        outcome = self.repository.update_webhook_delivery(
            str(delivery["id"]),
            subscription_id=str(delivery["subscription_id"]),
            status=status,
            response_code=response_code,
            error_message=error_message,
            next_attempt_at=next_attempt_at,
            expected_lease_expires_at=delivery["lease_expires_at"],
        )
        return int(outcome["attempt_count"]) if outcome is not None else None

    # -- SSRF guard -----------------------------------------------------------

    def _target_blocked_reason(self, url: str) -> str | None:
        """Non-None means the target must never be contacted (resolves non-public).

        AB_ENV=local is exempt: developers deliver to local receivers, and the
        create-time rule already restricts non-HTTPS targets to localhost there.
        DNS failures return None — the HTTP attempt fails and retries normally.
        """
        try:
            _, host = parse_webhook_target_url(url)
        except ValueError as exc:
            return str(exc)
        if self.environment == "local":
            return None
        addresses: list[ipaddress.IPv4Address | ipaddress.IPv6Address]
        try:
            addresses = [ipaddress.ip_address(host)]
        except ValueError:
            try:
                addresses = [ipaddress.ip_address(item) for item in self.resolver(host)]
            except (OSError, ValueError):
                return None
        for address in addresses:
            if not address.is_global:
                return f"Webhook target resolves to a non-public address ({address}); delivery refused"
        return None

    # -- test event -----------------------------------------------------------

    def send_test_event(
        self,
        subscription_id: str,
        *,
        actor: str,
        request_id: str | None,
        ip_address: str | None,
    ) -> dict[str, Any]:
        with self.repository.audited_write():
            subscription = self.repository.get_webhook_subscription(
                subscription_id, include_secret=True, for_delivery=True,
            )
            if subscription is None:
                raise ApiError("Webhook subscription not found", error_code="webhook_not_found", status_code=404)

            audit_event = self.repository.log_audit_entry(
                action="webhook.test",
                key_id=subscription.get("api_key_id"),
                actor=actor,
                request_id=request_id,
                ip_address=ip_address,
                dispatch_webhooks=False,
            )
            delivery = self.repository.create_webhook_delivery(
                subscription_id=str(subscription["id"]),
                event_id=int(audit_event["id"]),
                enqueue=False,
            )
        # The synchronous request owns the single attempt. Never hold a DB lock over HTTP.
        self._attempt_once(subscription, audit_event, delivery, final=True)
        refreshed = self.repository.get_webhook_delivery(str(delivery["id"]))
        if refreshed is None:
            raise ApiError("Webhook delivery not found", error_code="webhook_delivery_not_found", status_code=404)
        return {
            "delivery_id": refreshed["id"],
            "status": refreshed["status"],
            "response_code": refreshed["response_code"],
            "last_attempt_at": refreshed["last_attempt_at"],
        }

    # -- payload building -----------------------------------------------------

    def _build_headers(self, subscription: dict[str, Any], body: str) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "AB-Test-Research-Designer-Webhooks/1.0",
        }
        if subscription["format"] == "generic" and subscription["secret"]:
            signature = hmac.new(
                str(subscription["secret"]).encode("utf-8"),
                body.encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()
            headers["X-AB-Signature"] = f"sha256={signature}"
        return headers

    def _build_body(self, subscription: dict[str, Any], audit_event: dict[str, Any]) -> str:
        if subscription["format"] == "slack":
            return json.dumps(self._build_slack_body(audit_event), separators=(",", ":"))
        return json.dumps(self._build_generic_body(audit_event), separators=(",", ":"))

    def _build_generic_body(self, audit_event: dict[str, Any]) -> dict[str, Any]:
        return {
            "event_type": audit_event["action"],
            "event_id": str(audit_event["id"]),
            "timestamp": audit_event["ts"],
            "actor": audit_event["actor"],
            "payload": {
                "project_id": audit_event.get("project_id"),
                "project_name": audit_event.get("project_name"),
                "key_id": audit_event.get("key_id"),
                "request_id": audit_event.get("request_id"),
                "ip_address": audit_event.get("ip_address"),
                "payload_diff": audit_event.get("payload_diff"),
            },
        }

    def _build_slack_body(self, audit_event: dict[str, Any]) -> dict[str, Any]:
        summary = self._build_slack_summary(audit_event)
        return {
            "text": summary,
            "blocks": [
                {
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": summary,
                    },
                },
                {
                    "type": "section",
                    "fields": [
                        {
                            "type": "mrkdwn",
                            "text": f"*Event*\n{audit_event['action']}",
                        },
                        {
                            "type": "mrkdwn",
                            "text": f"*Actor*\n{audit_event.get('actor') or 'unknown'}",
                        },
                    ],
                },
            ],
        }

    def _build_slack_summary(self, audit_event: dict[str, Any]) -> str:
        project_name = audit_event.get("project_name")
        key_id = audit_event.get("key_id")
        if project_name:
            return f"Audit event `{audit_event['action']}` for project *{escape_slack_text(project_name)}*."
        if key_id:
            return f"Audit event `{audit_event['action']}` for key `{key_id}`."
        return f"Audit event `{audit_event['action']}` was recorded."

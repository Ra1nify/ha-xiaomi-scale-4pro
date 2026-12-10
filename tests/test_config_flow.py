"""Tests for the Xiaomi Cloud QR authorization flow.

Regression guard for "select region -> generate request -> nothing is displayed":
a progress step only renders a spinner, so the QR code and the login link have to
be shown on a regular form step.
"""

from __future__ import annotations

import asyncio

import ha_stubs
from conftest import load_module

ha_stubs.install()
config_flow = load_module("config_flow")
cloud = load_module("cloud")

MAC = "24:64:77:AA:BB:CC"


class _Entry:
    entry_id = "entry_1"
    unique_id = MAC

    def __init__(self) -> None:
        self.data = {"mac": MAC}
        self.options: dict = {}
        self.subentries: dict = {}


class _FakeQrBackend:
    """Stands in for the two Xiaomi account endpoints."""

    def __init__(self) -> None:
        self.generated = 0
        self.creds: cloud.CloudCredentials | None = None
        self._gate = asyncio.Event()

    def confirm(self) -> None:
        self.creds = cloud.CloudCredentials(
            user_id="u", service_token="t", ssecurity="s"
        )
        self._gate.set()

    def expire(self) -> None:
        self.creds = None
        self._gate.set()

    async def start_qr_login(self, session):
        self.generated += 1
        index = self.generated
        return {
            "qr": f"https://qr.example/{index}.png",
            "lp": f"https://lp.example/{index}",
            "login_url": f"https://login.example/{index}",
        }

    async def poll_qr_login(self, session, lp_url, timeout):
        await self._gate.wait()
        return self.creds


class _Flow(config_flow.Scale4ProOptionsFlow):
    """Options flow with recorded UI calls and a no-op final step."""

    def __init__(self, hass, entry) -> None:
        super().__init__()
        self.hass = hass
        self.config_entry = entry
        self.ui: list[tuple[str, dict]] = []

    def async_show_form(self, **kwargs):
        self.ui.append(("form", kwargs))
        return {"type": "form", **kwargs}

    def async_show_progress(self, **kwargs):
        self.ui.append(("progress", kwargs))
        return {"type": "progress", **kwargs}

    def async_show_progress_done(self, *, next_step_id):
        self.ui.append(("progress_done", {"next_step_id": next_step_id}))
        return {"type": "progress_done", "next_step_id": next_step_id}

    def async_abort(self, reason):
        self.ui.append(("abort", {"reason": reason}))
        return {"type": "abort", "reason": reason}

    async def async_step_cloud_finish(self, user_input=None):
        return {"type": "finish", "step_id": "cloud_finish"}


def _make_flow(monkeypatch):
    backend = _FakeQrBackend()
    monkeypatch.setattr(config_flow, "start_qr_login", backend.start_qr_login)
    monkeypatch.setattr(config_flow, "poll_qr_login", backend.poll_qr_login)
    return _Flow(ha_stubs.FakeHass(), _Entry()), backend


def test_region_step_displays_the_qr_code_and_login_link(monkeypatch):
    """The step after region selection must be a form, never a bare spinner."""
    flow, _backend = _make_flow(monkeypatch)

    async def scenario():
        result = await flow.async_step_cloud_auth({"cloud_region": "cn"})

        assert result["type"] == "form"
        assert result["step_id"] == "cloud_qr"
        assert result["description_placeholders"] == {
            "qr_url": "https://qr.example/1.png",
            "login_url": "https://login.example/1",
        }
        # A form shows a submit button; a progress step has no schema at all.
        assert result["data_schema"] is not None
        assert flow._qr_poll_task is not None
        await flow.hass.async_drain()

    asyncio.run(scenario())


def test_submitting_the_qr_form_waits_on_the_long_poll(monkeypatch):
    flow, _backend = _make_flow(monkeypatch)

    async def scenario():
        await flow.async_step_cloud_auth({"cloud_region": "cn"})
        result = await flow.async_step_cloud_qr({})

        assert result["type"] == "progress"
        assert result["step_id"] == "cloud_qr_wait"
        assert result["progress_action"] == "wait_qr"
        assert result["progress_task"] is flow._qr_poll_task
        await flow.hass.async_drain()

    asyncio.run(scenario())


def test_confirmed_login_advances_to_the_finish_step(monkeypatch):
    flow, backend = _make_flow(monkeypatch)

    async def scenario():
        await flow.async_step_cloud_auth({"cloud_region": "cn"})
        backend.confirm()
        await flow._qr_poll_task

        assert flow._qr_creds is not None
        assert await flow.async_step_cloud_qr_wait() == {
            "type": "progress_done",
            "next_step_id": "cloud_finish",
        }
        assert (await flow.async_step_cloud_qr({}))["type"] == "finish"
        await flow.hass.async_drain()

    asyncio.run(scenario())


def test_expired_qr_is_regenerated_instead_of_aborting(monkeypatch):
    flow, backend = _make_flow(monkeypatch)

    async def scenario():
        await flow.async_step_cloud_auth({"cloud_region": "cn"})
        backend.expire()
        await flow._qr_poll_task  # polling budget ran out, no credentials

        assert await flow.async_step_cloud_qr_wait() == {
            "type": "progress_done",
            "next_step_id": "cloud_qr",
        }
        assert backend.generated == 2

        form = await flow.async_step_cloud_qr()
        assert form["type"] == "form"
        assert form["errors"] == {"base": "cloud_qr_expired"}
        assert form["description_placeholders"]["qr_url"] == "https://qr.example/2.png"
        assert form["description_placeholders"]["login_url"] == "https://login.example/2"
        await flow.hass.async_drain()

    asyncio.run(scenario())


def test_qr_generation_failure_keeps_the_region_form(monkeypatch):
    async def boom(session):
        raise cloud.CloudAuthError("no network")

    monkeypatch.setattr(config_flow, "start_qr_login", boom)
    flow = _Flow(ha_stubs.FakeHass(), _Entry())

    async def scenario():
        result = await flow.async_step_cloud_auth({"cloud_region": "cn"})

        assert result["type"] == "form"
        assert result["step_id"] == "cloud_auth"
        assert result["errors"] == {"base": "cloud_auth_failed"}
        await flow.hass.async_drain()

    asyncio.run(scenario())

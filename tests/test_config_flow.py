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
    cloud_flow = load_module("config_flow_cloud")
    monkeypatch.setattr(config_flow, "start_qr_login", backend.start_qr_login, raising=False)
    monkeypatch.setattr(config_flow, "poll_qr_login", backend.poll_qr_login, raising=False)
    monkeypatch.setattr(cloud_flow, "start_qr_login", backend.start_qr_login)
    monkeypatch.setattr(cloud_flow, "poll_qr_login", backend.poll_qr_login)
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

    monkeypatch.setattr(config_flow, "start_qr_login", boom, raising=False)
    monkeypatch.setattr(load_module("config_flow_cloud"), "start_qr_login", boom)
    flow = _Flow(ha_stubs.FakeHass(), _Entry())

    async def scenario():
        result = await flow.async_step_cloud_auth({"cloud_region": "cn"})

        assert result["type"] == "form"
        assert result["step_id"] == "cloud_auth"
        assert result["errors"] == {"base": "cloud_auth_failed"}
        await flow.hass.async_drain()

    asyncio.run(scenario())


def test_member_schema_uses_birthdate_and_text_boxes():
    schema = config_flow._member_schema({"name": "Alice"})
    keys = {getattr(k, "schema", k) for k in schema}
    assert "birthdate" in keys
    assert "age" not in keys

    # Numeric fields must be plain text-box selectors, never sliders;
    # profile_id is a slot dropdown instead of a number box.
    for marker, selector in schema.items():
        key = getattr(marker, "schema", None)
        if key == "height":
            assert getattr(selector.args[0], "mode", None) == "box"
        elif key == "profile_id":
            config = selector.args[0]
            assert getattr(config, "mode", None) == "dropdown"
            assert len(config.options) == 17


def test_make_member_dict_stores_birthdate():
    from datetime import date

    made = config_flow._make_member_dict(
        {
            "name": "Alice",
            "height": 165,
            "birthdate": date(1990, 6, 15),
            "sex": "female",
            "profile_id": 1,
            "reference_weight": 0,
            "reference_impedance": 0,
        }
    )
    assert made["birthdate"] == "1990-06-15"
    assert "age" not in made
    assert made["reference_weight"] is None

    # Missing birthdate falls back to the default-age Jan 1 birthday.
    defaulted = config_flow._make_member_dict(
        {"name": "Bob", "height": 180, "sex": "male"}
    )
    assert defaulted["birthdate"] == f"{date.today().year - 30}-01-01"
    assert "age" not in defaulted


def test_member_schema_slot_options_label_occupancy():
    schema = config_flow._member_schema(
        {},
        occupied={1: "Alice"},
        current_slot=2,
        current_name="Bob",
    )
    selector = None
    for marker, value in schema.items():
        if getattr(marker, "schema", None) == "profile_id":
            selector = value
    assert selector is not None
    options = selector.args[0].options
    labels = [opt.label for opt in options]
    assert labels[0] == "0 · Automatic"
    assert labels[1] == "1 · Alice (taken)"
    assert labels[2] == "2 · Bob (current)"
    assert labels[3] == "3 · (available)"
    assert [opt.value for opt in options] == [str(i) for i in range(17)]


def test_cloud_credentials_step_fetches_masks_and_applies(monkeypatch):
    applied: dict = {}

    async def fake_fetch():
        return {"token": "a" * 24, "beaconkey": "b" * 32, "did": "blt.3.abc"}

    async def fake_apply(token=None, beaconkey=None):
        applied["token"] = token
        applied["beaconkey"] = beaconkey
        return {"applied": []}

    from types import SimpleNamespace

    fake_coordinator = SimpleNamespace(
        async_fetch_scale_credentials=fake_fetch,
        async_apply_scale_credentials=fake_apply,
    )
    flow, _backend = _make_flow(monkeypatch)
    flow.hass.data = {config_flow.DOMAIN: {flow.config_entry.entry_id: fake_coordinator}}
    flow.async_create_entry = lambda **kw: {"type": "create_entry", **kw}

    async def scenario():
        form = await flow.async_step_cloud_credentials()
        assert form["step_id"] == "cloud_credentials"
        hints = form["description_placeholders"]
        assert hints["token_hint"] == "aaaa…aaaa"
        assert "a" * 24 not in hints["token_hint"]

        result = await flow.async_step_cloud_credentials(
            {"use_token": True, "use_beaconkey": False}
        )
        assert result["type"] == "create_entry"
        assert applied == {"token": "a" * 24, "beaconkey": None}
        await flow.hass.async_drain()

    asyncio.run(scenario())


def test_pin_settings_step_stores_only_digest(monkeypatch):
    flow, _backend = _make_flow(monkeypatch)
    flow.async_create_entry = lambda **kw: {"type": "create_entry", **kw}
    security = load_module("security")

    async def scenario():
        form = await flow.async_step_pin_settings()
        assert form["step_id"] == "pin_settings"

        # Enabling without an existing PIN requires typing one.
        bad = await flow.async_step_pin_settings({"pin_enabled": True, "pin": ""})
        assert bad["errors"] == {"pin": "pin_required"}

        created = await flow.async_step_pin_settings(
            {"pin_enabled": True, "pin": "1234"}
        )
        data = created["data"]
        assert data["pin_enabled"] is True
        assert data["pin_hash"] != "1234"
        assert security.verify_pin_record(
            "1234", data["pin_salt"], data["pin_hash"]
        )

        # Disabling clears the stored digest.
        cleared = await flow.async_step_pin_settings(
            {"pin_enabled": False, "pin": ""}
        )
        assert cleared["data"]["pin_enabled"] is False
        assert cleared["data"]["pin_hash"] == ""
        await flow.hass.async_drain()

    asyncio.run(scenario())


class _SetupFlow(config_flow.Scale4ProConfigFlow):
    """Config (add-device) flow with recorded UI calls."""

    def __init__(self, hass) -> None:
        super().__init__()
        self.hass = hass
        self.ui: list[tuple[str, dict]] = []
        self.unique_id: str | None = None

    async def async_set_unique_id(self, unique_id):
        self.unique_id = unique_id

    def _abort_if_unique_id_configured(self):
        return None

    def _async_current_entries(self):
        return []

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

    def async_create_entry(self, title=None, data=None, **kwargs):
        return {"type": "create_entry", "title": title, "data": data, **kwargs}


class _FakeSetupCloudClient:
    """Stands in for XiaomiScaleCloudClient during setup credential fetch."""

    def __init__(self, session, creds) -> None:
        self.creds = creds

    async def fetch_scale_credentials(self, mac):
        return {"did": "did-1", "token": "A" * 24, "beaconkey": "B" * 32}

    async def get_user_list(self):
        from datetime import datetime, timezone

        birth_ms = int(
            datetime(1990, 6, 15, tzinfo=timezone.utc).timestamp() * 1000
        )
        return [
            cloud.CloudMember(
                account_id="acc1",
                account_code=1,
                name="Alice",
                height=170,
                age=35,
                sex="female",
                birth_ms=birth_ms,
            )
        ]


def _make_setup_flow(monkeypatch):
    backend = _FakeQrBackend()
    cloud_flow = load_module("config_flow_cloud")
    monkeypatch.setattr(cloud_flow, "start_qr_login", backend.start_qr_login)
    monkeypatch.setattr(cloud_flow, "poll_qr_login", backend.poll_qr_login)
    monkeypatch.setattr(
        config_flow, "XiaomiScaleCloudClient", _FakeSetupCloudClient
    )
    flow = _SetupFlow(ha_stubs.FakeHass())
    flow._discovered_mac = MAC
    return flow, backend


def test_setup_cloud_qr_fetches_keys_and_imports_member(monkeypatch):
    flow, backend = _make_setup_flow(monkeypatch)

    async def scenario():
        # Choosing the cloud method on the credentials form goes to QR region.
        region = await flow.async_step_bluetooth_confirm(
            {"credential_method": "cloud"}
        )
        assert region["step_id"] == "cloud_auth"
        assert flow._setup_mac == MAC
        assert flow.unique_id == MAC

        qr = await flow.async_step_cloud_auth({"cloud_region": "cn"})
        assert qr["step_id"] == "cloud_qr"

        backend.confirm()
        await flow._qr_poll_task

        done = await flow.async_step_cloud_finish()
        assert done == {"type": "progress_done", "next_step_id": "setup_credentials"}
        assert flow._fetched_setup_credentials == {
            "token": "a" * 24,
            "beaconkey": "b" * 32,
            "did": "did-1",
        }

        form = await flow.async_step_setup_credentials()
        assert form["step_id"] == "setup_credentials"
        assert form["description_placeholders"]["token_hint"] == "aaaa…aaaa"
        assert form["description_placeholders"]["beaconkey_hint"] == "bbbb…bbbb"
        assert form["description_placeholders"]["cloud_members"] == "Alice"
        schema_keys = {
            getattr(k, "schema", k) for k in form["data_schema"].schema
        }
        assert "import_cloud_members" in schema_keys

        created = await flow.async_step_setup_credentials(
            {
                "bindkey": "B" * 32,
                "ble_token": "A" * 24,
                "enable_gatt": True,
                "import_cloud_members": True,
            }
        )
        data = created["data"]
        assert data["mac"] == MAC
        assert data["bindkey"] == "b" * 32
        assert data["ble_token"] == "a" * 24
        assert data["cloud_enabled"] is True
        assert data["cloud_did"] == "did-1"
        assert "members" not in data
        subentries = created.get("subentries") or []
        assert len(subentries) == 1
        assert subentries[0]["subentry_type"] == "member"
        assert subentries[0]["title"] == "Alice"
        member = subentries[0]["data"]
        assert member["name"] == "Alice"
        assert member["sex"] == "female"
        assert member["profile_id"] == 1
        assert member["birthdate"] == "1990-06-15"
        await flow.hass.async_drain()

    asyncio.run(scenario())


def test_setup_manual_path_still_creates_entry(monkeypatch):
    flow, _backend = _make_setup_flow(monkeypatch)

    async def scenario():
        bad = await flow.async_step_bluetooth_confirm({})
        assert bad["errors"] == {"bindkey": "invalid_bindkey"}

        created = await flow.async_step_bluetooth_confirm(
            {"bindkey": "C" * 32, "ble_token": "", "enable_gatt": True}
        )
        assert created["type"] == "create_entry"
        assert created["data"]["bindkey"] == "c" * 32
        assert "members" not in created["data"]
        await flow.hass.async_drain()

    asyncio.run(scenario())

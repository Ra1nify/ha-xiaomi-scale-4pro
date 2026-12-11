"""Xiaomi Cloud steps for the options flow (mixin for Scale4ProOptionsFlow)."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .cloud import (
    CloudAuthError,
    CloudCredentials,
    CloudSlotLimitError,
    XiaomiScaleCloudClient,
    build_sync_pairs,
    poll_qr_login,
    start_qr_login,
)
from .const import (
    CONF_CLOUD_BINDINGS,
    CONF_CLOUD_DID,
    CONF_CLOUD_ENABLED,
    CONF_CLOUD_REGION,
    CONF_CLOUD_SERVICE_TOKEN,
    CONF_CLOUD_SSECURITY,
    CONF_CLOUD_USER_ID,
    CONF_MAC,
    DOMAIN,
    MAX_MEMBERS,
)
from .texts import language_of, region_labels

# Xiaomi QR login: every lp long-poll may block for up to this long, and a single
# QR code stays usable for the whole polling budget (~3 minutes).
QR_POLL_ATTEMPTS = 6
QR_POLL_TIMEOUT = 30.0


def _mask_secret(value: str | None) -> str:
    """Mask a credential for display, keeping only first/last 4 chars."""
    if not value:
        return "—"
    return f"{value[:4]}…{value[-4:]}"


class CloudQrMixin:
    """Shared Xiaomi Cloud QR login steps (setup flow and options flow)."""

    async def _poll_qr_background(
        self, session: Any, lp_url: str
    ) -> CloudCredentials | None:
        """Keep the Xiaomi lp long-poll active from second 0 to avoid 70036 errors."""
        for _ in range(QR_POLL_ATTEMPTS):
            try:
                creds = await poll_qr_login(session, lp_url, timeout=QR_POLL_TIMEOUT)
            except CloudAuthError:
                return None
            if creds is not None:
                self._qr_creds = creds
                return creds
        return None

    async def _async_start_qr_session(self) -> None:
        """Generate a fresh QR code and start long-polling it in the background."""
        session = async_get_clientsession(self.hass)
        qr_info = await start_qr_login(session)
        self._qr_creds = None
        self._qr_expired_notice = False
        self._qr_image_url = str(qr_info.get("qr") or "")
        self._qr_login_url = str(qr_info.get("login_url") or "")
        self._qr_lp_url = str(qr_info.get("lp") or "")
        self._qr_poll_task = self.hass.async_create_task(
            self._poll_qr_background(session, self._qr_lp_url)
        )

    @callback
    def _async_show_qr_form(self, errors: dict[str, str]) -> FlowResult:
        """Render the QR code + login link (a progress step cannot show an image)."""
        return self.async_show_form(
            step_id="cloud_qr",
            data_schema=vol.Schema({}),
            errors=errors,
            description_placeholders={
                "qr_url": self._qr_image_url or "",
                "login_url": self._qr_login_url or "",
            },
        )

    async def async_step_cloud_auth(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Step 1: choose Xiaomi Cloud region before generating QR login."""
        errors: dict[str, str] = {}
        # The setup (add-device) flow has no config_entry yet; only the
        # options flow can pre-fill the previously chosen region.
        entry = getattr(self, "config_entry", None)
        current = (
            {**entry.data, **entry.options} if entry is not None else {}
        )

        if user_input is not None:
            self._cloud_region = user_input.get(CONF_CLOUD_REGION, "cn")
            try:
                await self._async_start_qr_session()
            except CloudAuthError:
                errors["base"] = "cloud_auth_failed"
            else:
                return await self.async_step_cloud_qr()

        labels = region_labels(language_of(self.hass))
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_CLOUD_REGION,
                    default=current.get(CONF_CLOUD_REGION, self._cloud_region),
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            SelectOptionDict(value=code, label=label)
                            for code, label in labels.items()
                        ],
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
            }
        )
        return self.async_show_form(
            step_id="cloud_auth", data_schema=schema, errors=errors
        )

    async def async_step_cloud_qr(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Step 2: display the QR code + login link and wait for the phone scan.

        A progress step renders only a spinner, so the QR has to be shown on a
        regular form.  Submitting the form (after scanning) switches to
        ``cloud_qr_wait``, which spins until the long-poll confirms the login.
        """
        errors: dict[str, str] = {}
        if user_input is not None:
            if self._qr_creds is not None:
                return await self.async_step_cloud_finish()
            return await self.async_step_cloud_qr_wait()
        if self._qr_expired_notice:
            self._qr_expired_notice = False
            errors["base"] = "cloud_qr_expired"
        return self._async_show_qr_form(errors)

    async def async_step_cloud_qr_wait(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Step 3: spinner while the phone confirmation is in flight."""
        if self._qr_creds is not None:
            return self.async_show_progress_done(next_step_id="cloud_finish")

        task = self._qr_poll_task
        if task is not None and not task.done():
            return self.async_show_progress(
                step_id="cloud_qr_wait",
                progress_action="wait_qr",
                progress_task=task,
            )

        # The polling budget ran out without a confirmation: hand out a fresh QR
        # instead of aborting the flow.
        try:
            await self._async_start_qr_session()
        except CloudAuthError:
            return self.async_abort(reason="cloud_qr_timeout")
        self._qr_expired_notice = True
        return self.async_show_progress_done(next_step_id="cloud_qr")


class CloudOptionsMixin(CloudQrMixin):
    """Cloud slot/bind/sync/credential steps for the options (Configure) flow."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Show options menu: local BLE settings or optional Xiaomi Cloud sync."""
        current = {**self.config_entry.data, **self.config_entry.options}
        menu_options = ["settings", "pin_settings"]
        if current.get(CONF_CLOUD_ENABLED):
            menu_options.extend(
                [
                    "cloud_bind",
                    "cloud_sync_menu",
                    "cloud_credentials",
                    "cloud_auth",
                    "cloud_disable",
                ]
            )
        else:
            menu_options.append("cloud_auth")
        return self.async_show_menu(step_id="init", menu_options=menu_options)

    async def async_step_cloud_finish(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Step 3: persist Xiaomi Cloud credentials after QR confirmation."""
        creds = self._qr_creds
        if creds is None:
            return self.async_abort(reason="cloud_qr_timeout")

        session = async_get_clientsession(self.hass)
        creds.region = self._cloud_region
        mac = str(self.config_entry.data.get(CONF_MAC, ""))
        did = ""
        try:
            client = XiaomiScaleCloudClient(session, creds)
            did = await client.find_scale_did(mac) or ""
        except CloudAuthError:
            did = ""

        return self._async_save_options(
            {
                CONF_CLOUD_ENABLED: True,
                CONF_CLOUD_USER_ID: creds.user_id,
                CONF_CLOUD_SERVICE_TOKEN: creds.service_token,
                CONF_CLOUD_SSECURITY: creds.ssecurity,
                CONF_CLOUD_DID: did,
                CONF_CLOUD_REGION: self._cloud_region,
            }
        )

    async def async_step_cloud_bind(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Bind each HAOS household member to a Mi Home cloud slot (1-to-1)."""
        coordinator = self.hass.data.get(DOMAIN, {}).get(self.config_entry.entry_id)
        if coordinator is None:
            return self.async_abort(reason="not_loaded")

        errors: dict[str, str] = {}
        try:
            mi_users = await coordinator.async_fetch_cloud_slots()
        except Exception:  # noqa: BLE001
            mi_users = list(coordinator._cached_cloud_members)
            errors["base"] = "cloud_sync_failed"

        mi_choices: dict[str, str] = {"": "/"}
        for u in mi_users:
            mi_choices[u.account_id] = f"{u.name} (#{u.account_code})"

        current_bindings = coordinator.get_cloud_bindings()
        key_to_member = {
            f"{m.name} (ID {m.profile_id}, #{m.member_id[:4]})": m
            for m in coordinator.members
        }
        if user_input is not None:
            new_bindings: dict[str, str] = {}
            seen_mi: set[str] = set()
            conflict = False
            for field_key, m in key_to_member.items():
                chosen_mi = str(user_input.get(field_key, "") or "")
                if not chosen_mi:
                    continue
                if chosen_mi in seen_mi:
                    conflict = True
                    break
                seen_mi.add(chosen_mi)
                new_bindings[m.member_id] = chosen_mi
            if conflict:
                errors["base"] = "cloud_bind_conflict"
            else:
                return self._async_save_options(
                    {CONF_CLOUD_BINDINGS: new_bindings}
                )

        schema_dict: dict[Any, Any] = {}
        for field_key, m in key_to_member.items():
            cur = current_bindings.get(m.member_id, "")
            default_val = cur if cur in mi_choices else ""
            schema_dict[vol.Optional(field_key, default=default_val)] = vol.In(
                mi_choices
            )

        return self.async_show_form(
            step_id="cloud_bind",
            data_schema=vol.Schema(schema_dict),
            errors=errors,
            description_placeholders={
                "ha_count": str(len(coordinator.members)),
                "mi_count": str(len(mi_users)),
            },
        )

    async def async_step_cloud_sync_menu(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Choose sync direction: Mi Home -> HAOS or HAOS -> Mi Home."""
        return self.async_show_menu(
            step_id="cloud_sync_menu",
            menu_options=["cloud_sync_mi_to_ha", "cloud_sync_ha_to_mi"],
        )

    async def async_step_cloud_sync_mi_to_ha(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Sync selected paired rows from Mi Home Cloud -> HAOS."""
        return await self._async_step_cloud_sync_direction("mi_to_ha", user_input)

    async def async_step_cloud_sync_ha_to_mi(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Sync selected paired rows from HAOS -> Mi Home Cloud."""
        return await self._async_step_cloud_sync_direction("ha_to_mi", user_input)

    async def _async_step_cloud_sync_direction(
        self, direction: str, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Step 1 of cloud sync: select which paired rows to sync.

        Submitting advances to the overwrite step, which only offers the
        rows selected here (overwrite can never apply to an unsynced row).
        """
        coordinator = self.hass.data.get(DOMAIN, {}).get(self.config_entry.entry_id)
        if coordinator is None:
            return self.async_abort(reason="not_loaded")

        errors: dict[str, str] = {}
        try:
            mi_users = await coordinator.async_fetch_cloud_slots()
        except Exception:  # noqa: BLE001
            mi_users = list(coordinator._cached_cloud_members)
            errors["base"] = "cloud_sync_failed"

        pairs = build_sync_pairs(
            coordinator.members, mi_users, coordinator.get_cloud_bindings()
        )
        step_id = (
            "cloud_sync_mi_to_ha"
            if direction == "mi_to_ha"
            else "cloud_sync_ha_to_mi"
        )

        if user_input is not None and not errors:
            self._pending_sync_direction = direction
            self._pending_sync_keys = list(user_input.get("sync_pairs") or [])
            return await self.async_step_cloud_sync_overwrite()

        # Filter rows relevant to this direction
        relevant = [
            p
            for p in pairs
            if (direction == "mi_to_ha" and p.mi_account_id is not None)
            or (direction == "ha_to_mi" and p.ha_member_id is not None)
        ]
        options = [
            SelectOptionDict(value=p.pair_key, label=p.label) for p in relevant
        ]
        default_sync = [
            p.pair_key
            for p in relevant
            if p.ha_member_id is not None and p.mi_account_id is not None
        ]
        selector = SelectSelector(
            SelectSelectorConfig(
                options=options,
                multiple=True,
                mode=SelectSelectorMode.LIST,
            )
        )
        schema = vol.Schema(
            {
                vol.Required("sync_pairs", default=default_sync): selector,
            }
        )
        return self.async_show_form(
            step_id=step_id,
            data_schema=schema,
            errors=errors,
            description_placeholders={
                "ha_used": str(len(coordinator.members)),
                "ha_max": str(MAX_MEMBERS),
                "mi_used": str(len(mi_users)),
                "mi_max": str(6),
            },
        )

    async def async_step_cloud_sync_overwrite(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Step 2 of cloud sync: pick overwrite rows among the synced ones."""
        direction = getattr(self, "_pending_sync_direction", None)
        selected = getattr(self, "_pending_sync_keys", None)
        if direction is None or selected is None:
            return await self.async_step_cloud_sync_menu()

        coordinator = self.hass.data.get(DOMAIN, {}).get(self.config_entry.entry_id)
        if coordinator is None:
            return self.async_abort(reason="not_loaded")

        errors: dict[str, str] = {}
        if user_input is not None:
            # Overwrite is restricted to rows selected for sync in step 1;
            # anything else is dropped rather than widening the selection.
            overwrite_keys = [
                key
                for key in list(user_input.get("overwrite_pairs") or [])
                if key in selected
            ]
            try:
                await coordinator.async_cloud_sync_pairs(
                    direction=direction,
                    selected_keys=list(selected),
                    overwrite_keys=overwrite_keys,
                )
                return self.async_create_entry(
                    title="", data=dict(self.config_entry.options)
                )
            except CloudSlotLimitError:
                errors["base"] = "cloud_slot_limit"
            except CloudAuthError:
                errors["base"] = "cloud_slot_stale"
            except ValueError:
                errors["base"] = "cloud_no_selection"
            except Exception:  # noqa: BLE001
                errors["base"] = "cloud_sync_failed"

        # Labels for the selected rows only (best-effort refetch).
        labels: dict[str, str] = {}
        mi_users: list = []
        try:
            mi_users = await coordinator.async_fetch_cloud_slots()
        except Exception:  # noqa: BLE001
            mi_users = list(getattr(coordinator, "_cached_cloud_members", []))
            errors.setdefault("base", "cloud_sync_failed")
        pairs = build_sync_pairs(
            coordinator.members, mi_users, coordinator.get_cloud_bindings()
        )
        for pair in pairs:
            if pair.pair_key in selected:
                labels[pair.pair_key] = pair.label
        options = [
            SelectOptionDict(value=key, label=labels.get(key, key))
            for key in selected
        ]
        selector = SelectSelector(
            SelectSelectorConfig(
                options=options,
                multiple=True,
                mode=SelectSelectorMode.LIST,
            )
        )
        return self.async_show_form(
            step_id="cloud_sync_overwrite",
            data_schema=vol.Schema(
                {vol.Optional("overwrite_pairs", default=[]): selector}
            ),
            errors=errors,
            description_placeholders={
                "ha_used": str(len(coordinator.members)),
                "ha_max": str(MAX_MEMBERS),
                "mi_used": str(len(mi_users)),
                "mi_max": str(6),
                "selected_count": str(len(selected)),
            },
        )

    async def async_step_cloud_disable(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Disable Xiaomi Cloud sync and return to 100% local BLE."""
        return self._async_save_options(
            removals=(
                CONF_CLOUD_ENABLED,
                CONF_CLOUD_USER_ID,
                CONF_CLOUD_SERVICE_TOKEN,
                CONF_CLOUD_SSECURITY,
                CONF_CLOUD_DID,
            )
        )

    async def async_step_cloud_credentials(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Fetch BLE token/bindkey from Xiaomi Cloud and apply on confirm.

        Reuses the QR-authorized cloud session: the device list provides
        the GATT token (when present) and the blt_get_beaconkey endpoint
        provides the bindkey.  Values are shown masked and only written
        after the user confirms which ones to save.
        """
        coordinator = self.hass.data.get(DOMAIN, {}).get(self.config_entry.entry_id)
        if coordinator is None:
            return self.async_abort(reason="not_loaded")

        errors: dict[str, str] = {}
        fetched = getattr(self, "_fetched_credentials", None)
        if user_input is None:
            try:
                fetched = await coordinator.async_fetch_scale_credentials()
            except CloudAuthError:
                errors["base"] = "cloud_auth_failed"
                fetched = {}
            except Exception:  # noqa: BLE001
                errors["base"] = "credentials_not_found"
                fetched = {}
            else:
                if not fetched.get("token") and not fetched.get("beaconkey"):
                    errors["base"] = "credentials_not_found"
            self._fetched_credentials = fetched or {}
        else:
            fetched = fetched or {}
            try:
                await coordinator.async_apply_scale_credentials(
                    token=fetched.get("token")
                    if user_input.get("use_token")
                    else None,
                    beaconkey=fetched.get("beaconkey")
                    if user_input.get("use_beaconkey")
                    else None,
                )
            except ValueError:
                errors["base"] = "credentials_not_found"
            else:
                return self.async_create_entry(
                    title="", data=dict(self.config_entry.options)
                )

        schema = vol.Schema(
            {
                vol.Required(
                    "use_token", default=bool(fetched.get("token"))
                ): bool,
                vol.Required(
                    "use_beaconkey", default=bool(fetched.get("beaconkey"))
                ): bool,
            }
        )
        return self.async_show_form(
            step_id="cloud_credentials",
            data_schema=schema,
            errors=errors,
            description_placeholders={
                "token_hint": _mask_secret(fetched.get("token")),
                "beaconkey_hint": _mask_secret(fetched.get("beaconkey")),
            },
        )


"""Security regression tests against real Home Assistant integration objects."""
from __future__ import annotations

import asyncio
import json
import time
import base64
from pathlib import Path

import pytest
from homeassistant.core import Context, Event
from homeassistant.helpers.network import NoURLAvailableError

from custom_components.family_locator import access
from custom_components.family_locator.crypto import decrypt_payload, encrypt_payload, new_key
from custom_components.family_locator.const import DOMAIN, STORAGE_KEY, CONF_EXTERNAL_SERVICES
from custom_components.family_locator import hub as hub_module
from custom_components.family_locator.safety import ACTION_OK, ACTION_ACK
from custom_components.family_locator.validation import valid_point
from tests.test_encrypted_reply import _setup, _Req
from tests.test_findmy import apple, _sign_up, APPLE_PW, Req
from custom_components.family_locator import findmy as fm
from custom_components.family_locator.findmy_service import PENDING_SECONDS


def location(**changes):
    return {"_type": "location", "lat": 46.05, "lon": 14.5, "tst": int(time.time()), **changes}


def envelope(key, body):
    return {"_type": "encrypted", "data": encrypt_payload(key, json.dumps(body))}


async def phone(hass):
    fl = await _setup(hass)
    for mid in ("secure", "other"):
        await hass.async_add_executor_job(fl.db.delete_member, mid)
    m = await fl.async_add_member("Secure")
    inv = await fl.async_create_invite(m["id"])
    return fl, m, inv


@pytest.mark.parametrize("body", [[], {}, None, [17], [{"_type": "location", "lat": 46, "lon": 14}], [{"_type": "encrypted", "data": "invalid"}]])
async def test_bad_first_request_has_no_side_effects(hass, body):
    fl, m, inv = await phone(hass)
    fl._pending[m["id"]] = [{"_type": "cmd", "action": "reportLocation"}]
    r = await fl._handle_location_hook(hass, m["webhook_id"], _Req(body))
    assert r.status == 400
    assert json.loads(r.text) == []
    assert not m["connected"] and not m["enc_on"]
    assert inv["token"] in fl.data["invites"]
    assert fl._pending[m["id"]]
    assert m["id"] not in fl.last


async def test_real_webhook_requires_encryption(hass, hass_client):
    fl, m, inv = await phone(hass)
    client = await hass_client()
    r = await client.post('/api/webhook/' + m['webhook_id'], json=[])
    assert r.status == 400
    assert inv['token'] in fl.data['invites']
    r = await client.post('/api/webhook/' + m['webhook_id'], json=envelope(m['enc_key'], location()))
    assert r.status == 200 and m['connected']
    assert inv['token'] not in fl.data['invites']


async def test_wrong_key_and_mixed_batches_are_atomic(hass):
    fl, m, inv = await phone(hass)
    for body in (envelope(new_key(), location()), [envelope(m['enc_key'], location()), location()]):
        r = await fl._handle_location_hook(hass, m['webhook_id'], _Req(body))
        assert r.status == 400
        assert not m['connected'] and m['id'] not in fl.last
        assert inv['token'] in fl.data['invites']


async def test_replay_does_not_consume_new_commands(hass):
    fl, m, inv = await phone(hass)
    body = envelope(m['enc_key'], location())
    assert (await fl._handle_location_hook(hass, m['webhook_id'], _Req(body))).status == 200
    fl._pending[m['id']] = [{'_type': 'cmd', 'action': 'reportLocation'}]
    r = await fl._handle_location_hook(hass, m['webhook_id'], _Req(body))
    assert r.status == 409 and fl._pending[m['id']]


async def test_replay_fingerprint_uses_ciphertext_bytes(hass):
    fl, m, _ = await phone(hass)
    body = envelope(m['enc_key'], {'_type': 'status'})
    encoded = body['data']
    alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/'
    padding = len(encoded) - len(encoded.rstrip('='))
    assert padding in (1, 2)
    last = alphabet.index(encoded[-padding - 1])
    altered = encoded[:-padding - 1] + alphabet[last | 1] + ('=' * padding)
    assert base64.b64decode(altered, validate=True) == base64.b64decode(encoded, validate=True)

    assert (await fl._handle_location_hook(hass, m['webhook_id'], _Req(body))).status == 200
    replay = {'_type': 'encrypted', 'data': altered}
    assert (await fl._handle_location_hook(hass, m['webhook_id'], _Req(replay))).status == 409


async def test_plaintext_is_rejected_after_connecting(hass):
    fl, m, _ = await phone(hass)
    await fl._handle_location_hook(hass, m['webhook_id'], _Req(envelope(m['enc_key'], location())))
    fl._pending[m['id']] = [{'_type': 'cmd', 'action': 'reportLocation'}]
    r = await fl._handle_location_hook(hass, m['webhook_id'], _Req(location(tst=int(time.time()) + 1)))
    assert r.status == 400 and fl._pending[m['id']]


async def test_expired_invite_and_copied_credentials_cannot_connect(hass):
    fl, m, inv = await phone(hass)
    fl.data['invites'][inv['token']]['expires'] = time.time() - 1
    r = await fl._handle_location_hook(hass, m['webhook_id'], _Req(envelope(m['enc_key'], location())))
    assert r.status == 403 and not m['connected']


async def test_reinvite_and_revoke_rotate_even_unconnected_phones(hass):
    fl, m, inv = await phone(hass)
    old_invite = inv["token"]
    old_hook, old_key = m['webhook_id'], m['enc_key']
    inv = await fl.async_create_invite(m['id'])
    assert inv["token"] != old_invite and f"fljoin_{inv['token']}" in inv["url"]
    assert old_hook != m['webhook_id'] and old_key != m['enc_key']
    old_hook, old_key = m['webhook_id'], m['enc_key']
    await fl.async_revoke_invites(m['id'])
    assert old_hook != m['webhook_id'] and old_key != m['enc_key']
    assert inv['token'] not in fl.data['invites']


async def test_failed_cloudhook_deletion_is_reported_after_revocation_is_persisted(hass, monkeypatch):
    import sys
    from types import SimpleNamespace

    fl, member, invite = await phone(hass)
    old_webhook = member['webhook_id']
    old_key = member['enc_key']
    hass.config.components.add('cloud')

    async def fail_delete(*_args):
        raise OSError('cloudhook deletion failed')

    cloud = SimpleNamespace(async_is_logged_in=lambda _hass: True, async_delete_cloudhook=fail_delete)
    monkeypatch.setitem(sys.modules, 'homeassistant.components.cloud', cloud)
    monkeypatch.setattr('homeassistant.components.cloud', cloud, raising=False)
    with pytest.raises(ExceptionGroup) as caught:
        await fl.async_revoke_invites(member['id'])

    assert len(caught.value.exceptions) == 2
    assert all(isinstance(err, OSError) and str(err) == "cloudhook deletion failed"
               for err in caught.value.exceptions)
    assert member['webhook_id'] != old_webhook and member['enc_key'] != old_key
    assert invite['token'] not in fl.data['invites']
    stored = await fl._store.async_load()
    assert invite['token'] not in stored['invites']
    assert stored['members'][member['id']]['webhook_id'] == member['webhook_id']


async def test_revocation_attempts_every_cloudhook_after_a_delete_failure(hass, monkeypatch):
    import sys
    from types import SimpleNamespace

    fl, member, _ = await phone(hass)
    invite = await fl.async_create_invite(member["id"], findmy_backup=True)
    phone_hook = member["webhook_id"]
    invite_hook = "fljoin_" + invite["token"]
    findmy_hook = "flfm_" + fl.data["invites"][invite["token"]]["fm"]
    hooks = {phone_hook, invite_hook, findmy_hook}
    fl.data["known_cloudhooks"] = list(hooks)
    await fl.async_save()

    async def delete(_hass, hook):
        if hook == phone_hook:
            raise OSError("cloud delete failed")
        hooks.discard(hook)

    cloud = SimpleNamespace(async_is_logged_in=lambda _hass: True, async_delete_cloudhook=delete)
    hass.config.components.add("cloud")
    monkeypatch.setitem(sys.modules, "homeassistant.components.cloud", cloud)
    monkeypatch.setattr("homeassistant.components.cloud", cloud, raising=False)
    with pytest.raises(OSError, match="cloud delete failed"):
        await fl.async_revoke_invites(member["id"])
    assert hooks == {phone_hook}
    assert (await fl._store.async_load())["pending_cloudhook_deletions"] == [phone_hook]
    assert invite["token"] not in fl.data["invites"]


async def test_housekeeping_serializes_expired_invite_cleanup_with_reissue(hass, monkeypatch):
    fl, member, invite = await phone(hass)
    fl.data["invites"][invite["token"]]["expires"] = time.time() - 1
    started, release = asyncio.Event(), asyncio.Event()
    original_drop = fl._drop_invite

    async def slow_drop(token):
        if token == invite["token"] and not started.is_set():
            started.set()
            await release.wait()
        await original_drop(token)

    monkeypatch.setattr(fl, "_drop_invite", slow_drop)
    cleanup = asyncio.create_task(fl.async_housekeeping())
    await started.wait()
    reissue = asyncio.create_task(fl.async_create_invite(member["id"]))
    await asyncio.sleep(0)
    assert not reissue.done()

    release.set()
    await cleanup
    new_invite = await reissue
    assert new_invite["token"] in fl.data["invites"]


async def test_phone_reply_uses_current_login_permissions(hass, hass_admin_user):
    fl, m, _ = await phone(hass)
    await fl.async_add_member('Other')
    await fl._add_point('other', location())
    fl._pending[m['id']] = [{'_type': 'cmd', 'action': 'reportLocation'}]
    r = await fl._handle_location_hook(hass, m['webhook_id'], _Req(envelope(m['enc_key'], location())))
    assert all(v['_type'] != 'location' for v in json.loads(decrypt_payload(m['enc_key'], json.loads(r.text)['data'])))
    user = await hass.auth.async_create_user('Secure', group_ids=['system-users'])
    hass.states.async_set('person.secure', 'home', {'user_id': user.id})
    m['person'] = 'person.secure'
    fl.data['access'][user.id] = {'see': ['device_tracker.family_locator_other'], 'history': 'none', 'live': False}
    r = await fl._handle_location_hook(hass, m['webhook_id'], _Req(envelope(m['enc_key'], {'_type': 'status'})))
    decoded = json.loads(decrypt_payload(m['enc_key'], json.loads(r.text)['data']))
    assert any(v['_type'] == 'location' for v in decoded)
    fl.data['access'][user.id]['see'] = []
    r = await fl._handle_location_hook(hass, m['webhook_id'], _Req(envelope(m['enc_key'], {'_type': 'status'})))
    reply = json.loads(r.text)
    decoded = json.loads(decrypt_payload(m['enc_key'], reply['data'])) if isinstance(reply, dict) else reply
    assert all(v['_type'] not in ('location', 'card') for v in decoded)


@pytest.mark.parametrize('changes', [
    {'lat': 91}, {'lon': -181}, {'lat': float('nan')}, {'lon': float('inf')},
    {'tst': int(time.time()) + 3600}, {'tst': 0}, {'tst': time.time()}, {'lat': True}, {'vel': -1},
    {'acc': float('inf')}, {'batt': 101}, {'conn': {}}, {'tst': 'bad'},
])
async def test_invalid_points_never_reach_storage(hass, changes):
    fl, m, _ = await phone(hass)
    assert not await fl._add_point(m['id'], location(**changes))
    assert m['id'] not in fl.last
    r = await fl._handle_location_hook(hass, m['webhook_id'], _Req(envelope(m['enc_key'], location(**changes))))
    assert r.status == 400 and not m['connected']


def test_valid_offline_history_is_supported():
    assert valid_point(location(tst=int(time.time()) - 86400), 90)
    assert not valid_point(location(tst=int(time.time()) - 86400 * 91), 90)


async def test_setup_headers_and_key_not_embedded_in_html(hass):
    fl, m, inv = await phone(hass)
    r = await fl._handle_invite_hook(hass, 'fljoin_' + inv['token'], Req('GET'))
    assert r.headers['Cache-Control'] == 'no-store'
    assert r.headers['Referrer-Policy'] == 'no-referrer'
    assert r.headers['X-Frame-Options'] == 'DENY'
    assert m['enc_key'] not in r.text
    assert 'id="go" href=' not in r.text


async def test_setup_page_rechecks_invite_after_public_url_lookup(hass, monkeypatch):
    fl, member, invite = await phone(hass)
    entered, release = asyncio.Event(), asyncio.Event()
    rendered_members = []
    original_render = hub_module.render_page

    async def slow_public_url(webhook_id):
        entered.set()
        await release.wait()
        return "https://example.test/webhook"

    def record_render(rendered_member, *args, **kwargs):
        rendered_members.append(rendered_member)
        return original_render(rendered_member, *args, **kwargs)

    monkeypatch.setattr(fl, "async_public_url", slow_public_url)
    monkeypatch.setattr(hub_module, "render_page", record_render)
    page = asyncio.create_task(fl._handle_invite_hook(hass, "fljoin_" + invite["token"], Req("GET")))
    await entered.wait()
    old_webhook = member["webhook_id"]
    await fl.async_revoke_invites(member["id"])
    assert member["webhook_id"] != old_webhook

    release.set()
    await page
    assert rendered_members[-1] is None


@pytest.mark.parametrize("lookup", ["phone", "findmy"])
@pytest.mark.parametrize("offline_after_revoke", [False, True])
@pytest.mark.parametrize("cancel_page", [False, True])
async def test_setup_lookup_cleans_cloudhook_created_after_revocation(
    hass, monkeypatch, lookup, offline_after_revoke, cancel_page,
):
    import sys
    from types import SimpleNamespace

    fl, member, _ = await phone(hass)
    invite = await fl.async_create_invite(member["id"], findmy_backup=True)
    phone_hook = member["webhook_id"]
    findmy_hook = "flfm_" + fl.data["invites"][invite["token"]]["fm"]
    delayed_hook = phone_hook if lookup == "phone" else findmy_hook
    entered, release = asyncio.Event(), asyncio.Event()
    hooks = set()
    state = {"online": True}
    rendered_members = []
    original_render = hub_module.render_page

    async def create(_hass, hook):
        if hook == delayed_hook:
            entered.set()
            await release.wait()
        hooks.add(hook)
        return "https://example.test/" + hook

    async def delete(_hass, hook):
        hooks.discard(hook)

    def render(rendered_member, *args, **kwargs):
        rendered_members.append(rendered_member)
        return original_render(rendered_member, *args, **kwargs)

    cloud = SimpleNamespace(
        async_is_logged_in=lambda _hass: state["online"],
        async_active_subscription=lambda _hass: state["online"],
        async_get_or_create_cloudhook=create, async_delete_cloudhook=delete,
    )
    hass.config.components.add("cloud")
    monkeypatch.setitem(sys.modules, "homeassistant.components.cloud", cloud)
    monkeypatch.setattr("homeassistant.components.cloud", cloud, raising=False)
    monkeypatch.setattr(hub_module, "render_page", render)
    page = asyncio.create_task(fl._handle_invite_hook(hass, "fljoin_" + invite["token"], Req("GET")))
    await entered.wait()
    if cancel_page:
        page.cancel()
    await fl.async_revoke_invites(member["id"])
    if offline_after_revoke:
        state["online"] = False
    release.set()
    try:
        await page
    except asyncio.CancelledError:
        pass
    assert rendered_members[-1] is None
    if offline_after_revoke:
        assert hooks == {delayed_hook}
        assert set((await fl._store.async_load())["pending_cloudhook_deletions"]) == hooks
        state["online"] = True
        await fl.async_housekeeping()
    assert not hooks
    assert not fl.data.get("pending_cloudhook_deletions")
    assert delayed_hook not in fl.data.get("known_cloudhooks", [])


async def test_expired_setup_lookup_preserves_active_phone_cloudhook(hass, monkeypatch):
    import sys
    from types import SimpleNamespace

    fl, member, invite = await phone(hass)
    entered, release = asyncio.Event(), asyncio.Event()
    hooks = set()

    async def create(_hass, hook):
        entered.set()
        await release.wait()
        hooks.add(hook)
        return "https://example.test/" + hook

    async def delete(_hass, hook):
        hooks.discard(hook)

    cloud = SimpleNamespace(async_is_logged_in=lambda _hass: True,
                            async_active_subscription=lambda _hass: True,
                            async_get_or_create_cloudhook=create, async_delete_cloudhook=delete)
    hass.config.components.add("cloud")
    monkeypatch.setitem(sys.modules, "homeassistant.components.cloud", cloud)
    monkeypatch.setattr("homeassistant.components.cloud", cloud, raising=False)
    page = asyncio.create_task(fl._handle_invite_hook(hass, "fljoin_" + invite["token"], Req("GET")))
    await entered.wait()
    fl.data["invites"][invite["token"]]["expires"] = time.time() - 1
    release.set()
    await page
    assert hooks == {member["webhook_id"]}
    assert not fl.data.get("pending_cloudhook_deletions")


async def test_first_location_succeeds_when_invite_cloudhook_cleanup_is_deferred(
    hass, hass_client, monkeypatch,
):
    import sys
    from types import SimpleNamespace

    fl, member, invite = await phone(hass)
    hook = "fljoin_" + invite["token"]
    fl.data["known_cloudhooks"] = [hook]
    await fl.async_save()
    hooks = {hook}
    online = False

    async def delete(_hass, hook_id):
        hooks.discard(hook_id)

    cloud = SimpleNamespace(async_is_logged_in=lambda _hass: online, async_delete_cloudhook=delete)
    hass.config.components.add("cloud")
    monkeypatch.setitem(sys.modules, "homeassistant.components.cloud", cloud)
    monkeypatch.setattr("homeassistant.components.cloud", cloud, raising=False)
    failures = []
    original_handler = fl._handle_location_locked

    async def observe_handler(*args):
        try:
            return await original_handler(*args)
        except Exception as err:
            failures.append(err)
            raise

    monkeypatch.setattr(fl, "_handle_location_locked", observe_handler)
    client = await hass_client()
    body = envelope(member["enc_key"], location())
    response = await client.post("/api/webhook/" + member["webhook_id"], json=body)
    assert response.status == 200 and not failures and member["connected"] and member["id"] in fl.last
    assert invite["token"] not in fl.data["invites"]
    assert (await fl._store.async_load())["pending_cloudhook_deletions"] == [hook]
    assert (await client.post("/api/webhook/" + member["webhook_id"], json=body)).status == 409
    online = True
    await fl.async_housekeeping()
    assert not hooks and not fl.data.get("pending_cloudhook_deletions")


async def test_first_location_replies_when_cloud_cleanup_fails(hass, hass_client, monkeypatch, caplog):
    import sys
    from types import SimpleNamespace

    fl, member, invite = await phone(hass)
    hook = "fljoin_" + invite["token"]
    fl.data["known_cloudhooks"] = [hook]
    fl._pending[member["id"]] = [{"_type": "cmd", "action": "reportLocation"}]
    await fl.async_save()
    failing = True

    async def fail_delete(_hass, _hook):
        if failing:
            raise OSError("cloud deletion failed")

    cloud = SimpleNamespace(async_is_logged_in=lambda _hass: True, async_delete_cloudhook=fail_delete)
    hass.config.components.add("cloud")
    monkeypatch.setitem(sys.modules, "homeassistant.components.cloud", cloud)
    monkeypatch.setattr("homeassistant.components.cloud", cloud, raising=False)
    client = await hass_client()
    body = envelope(member["enc_key"], location())
    response = await client.post("/api/webhook/" + member["webhook_id"], json=body)
    assert response.status == 200
    result = await response.json()
    assert result["_type"] == "encrypted"
    commands = json.loads(decrypt_payload(member["enc_key"], result["data"]))
    assert {"_type": "cmd", "action": "reportLocation"} in commands
    cleanup_logs = [r.getMessage() for r in caplog.records
                    if r.name == hub_module.__name__ and "Cloudhook cleanup failed" in r.getMessage()]
    assert cleanup_logs and "OSError" in cleanup_logs[-1] and hook not in cleanup_logs[-1]
    assert (await fl._store.async_load())["pending_cloudhook_deletions"] == [hook]
    assert (await client.post("/api/webhook/" + member["webhook_id"], json=body)).status == 409
    failing = False
    await fl.async_housekeeping()
    assert not fl.data.get("pending_cloudhook_deletions")


async def test_first_location_does_not_hide_retry_storage_failure(hass, monkeypatch, caplog):
    import sys
    from types import SimpleNamespace

    fl, member, invite = await phone(hass)
    hook = "fljoin_" + invite["token"]
    fl.data["known_cloudhooks"] = [hook]
    await fl.async_save()
    original_save = fl._save
    failed_delete = False

    async def fail_delete(_hass, _hook):
        nonlocal failed_delete
        failed_delete = True
        raise OSError("cloud deletion failed")

    async def fail_retry_save():
        if failed_delete:
            raise RuntimeError("retry storage failed")
        await original_save()

    cloud = SimpleNamespace(async_is_logged_in=lambda _hass: True, async_delete_cloudhook=fail_delete)
    hass.config.components.add("cloud")
    monkeypatch.setitem(sys.modules, "homeassistant.components.cloud", cloud)
    monkeypatch.setattr("homeassistant.components.cloud", cloud, raising=False)
    monkeypatch.setattr(fl, "_save", fail_retry_save)
    with pytest.raises(RuntimeError, match="retry storage failed"):
        await fl._handle_location_hook(hass, member["webhook_id"], _Req(envelope(member["enc_key"], location())))
    assert "Cloudhook cleanup retry persistence failed: RuntimeError" in caplog.text


async def test_findmy_completion_survives_deferred_cloudhook_cleanup(hass, apple, monkeypatch):
    import sys
    from types import SimpleNamespace

    fl, member, _ = await phone(hass)
    link, post, _ = await _sign_up(fl, member["id"])
    hook = "flfm_" + link["token"]
    fl.data["known_cloudhooks"] = [hook]
    await fl.async_save()
    cloud = SimpleNamespace(async_is_logged_in=lambda _hass: False)
    hass.config.components.add("cloud")
    monkeypatch.setitem(sys.modules, "homeassistant.components.cloud", cloud)
    monkeypatch.setattr("homeassistant.components.cloud", cloud, raising=False)

    assert (await post(step="signin", apple_id="example@example.invalid", password=APPLE_PW))["state"] == "code"
    assert (await post(step="code", code="123456"))["state"] == "pick"
    assert (await post(step="pick", device="dev-iphone"))["state"] == "done"
    assert member["findmy"]["device"] == "dev-iphone"
    assert link["token"] not in fl.findmy.links
    assert (await fl._store.async_load())["pending_cloudhook_deletions"] == [hook]


async def test_findmy_completion_survives_cloud_deletion_failure(hass, apple, monkeypatch, caplog):
    import sys
    from types import SimpleNamespace

    fl, member, _ = await phone(hass)
    link, post, _ = await _sign_up(fl, member["id"])
    hook = "flfm_" + link["token"]
    fl.data["known_cloudhooks"] = [hook]
    await fl.async_save()

    async def fail_delete(_hass, _hook):
        raise OSError("cloud deletion failed")

    cloud = SimpleNamespace(async_is_logged_in=lambda _hass: True, async_delete_cloudhook=fail_delete)
    hass.config.components.add("cloud")
    monkeypatch.setitem(sys.modules, "homeassistant.components.cloud", cloud)
    monkeypatch.setattr("homeassistant.components.cloud", cloud, raising=False)

    assert (await post(step="signin", apple_id="example@example.invalid", password=APPLE_PW))["state"] == "code"
    assert (await post(step="code", code="123456"))["state"] == "pick"
    assert (await post(step="pick", device="dev-iphone"))["state"] == "done"
    assert member["findmy"]["device"] == "dev-iphone"
    assert (await fl._store.async_load())["pending_cloudhook_deletions"] == [hook]
    cleanup_logs = [r.getMessage() for r in caplog.records
                    if r.name == hub_module.__name__ and "Cloudhook cleanup failed" in r.getMessage()]
    assert cleanup_logs and "OSError" in cleanup_logs[-1] and hook not in cleanup_logs[-1]


async def test_findmy_does_not_hide_retry_storage_failure(hass, apple, monkeypatch, caplog):
    import sys
    from types import SimpleNamespace

    fl, member, _ = await phone(hass)
    link, post, _ = await _sign_up(fl, member["id"])
    hook = "flfm_" + link["token"]
    fl.data["known_cloudhooks"] = [hook]
    await fl.async_save()
    original_save = fl._save
    failed_delete = False

    async def fail_delete(_hass, _hook):
        nonlocal failed_delete
        failed_delete = True
        raise OSError("cloud deletion failed")

    async def fail_retry_save():
        if failed_delete:
            raise RuntimeError("retry storage failed")
        await original_save()

    cloud = SimpleNamespace(async_is_logged_in=lambda _hass: True, async_delete_cloudhook=fail_delete)
    hass.config.components.add("cloud")
    monkeypatch.setitem(sys.modules, "homeassistant.components.cloud", cloud)
    monkeypatch.setattr("homeassistant.components.cloud", cloud, raising=False)
    assert (await post(step="signin", apple_id="example@example.invalid", password=APPLE_PW))["state"] == "code"
    assert (await post(step="code", code="123456"))["state"] == "pick"
    monkeypatch.setattr(fl, "_save", fail_retry_save)
    assert (await post(step="pick", device="dev-iphone"))["state"] == "error"
    assert failed_delete
    assert "Cloudhook cleanup retry persistence failed: RuntimeError" in caplog.text


async def test_expired_cloudhooks_are_queued_at_startup(hass, monkeypatch):
    import sys
    from types import SimpleNamespace

    fl, member, invite = await phone(hass)
    link = await fl.findmy.async_create_link(member["id"], "backup")
    hooks = {"fljoin_" + invite["token"], "flfm_" + link["token"]}
    fl.data["known_cloudhooks"] = list(hooks)
    fl.data["invites"][invite["token"]]["expires"] = time.time() - 1
    fl.findmy.links[link["token"]]["expires"] = time.time() - 1
    fl.data["invites"]["external-only"] = dict(fl.data["invites"][invite["token"]])
    fl.findmy.links["external-only"] = dict(fl.findmy.links[link["token"]])
    await fl.async_save()
    cloud = SimpleNamespace(async_is_logged_in=lambda _hass: False)
    hass.config.components.add("cloud")
    monkeypatch.setitem(sys.modules, "homeassistant.components.cloud", cloud)
    monkeypatch.setattr("homeassistant.components.cloud", cloud, raising=False)

    await hass.config_entries.async_unload(fl.entry.entry_id)
    assert await hass.config_entries.async_setup(fl.entry.entry_id)
    restored = hass.data[DOMAIN]
    assert set((await restored._store.async_load())["pending_cloudhook_deletions"]) == hooks
    assert invite["token"] not in restored.data["invites"] and link["token"] not in restored.findmy.links
    await restored.async_housekeeping()
    assert set(restored.data["pending_cloudhook_deletions"]) == hooks


async def test_https_is_required_when_generating_urls(hass):
    fl = await _setup(hass)
    await hass.config.async_update(external_url='http://family.example.com')
    with pytest.raises(NoURLAvailableError):
        await fl.async_public_url('test')


@pytest.mark.parametrize("source,backup,fail_at", [
    ("owntracks", False, 1), ("owntracks", True, 2), ("findmy", False, 1),
])
async def test_add_with_unavailable_public_url_has_no_side_effects(
    hass, hass_ws_client, hass_admin_user, monkeypatch, source, backup, fail_at,
):
    fl, member, invite = await phone(hass)
    original_data = json.loads(json.dumps(fl.data))
    await hass.async_add_executor_job(fl.db.delete_member, "new")
    await hass.async_add_executor_job(fl.db.add, "new", {**location(), "received": int(time.time()), "backfilled": 0})
    rows = await hass.async_add_executor_job(fl.db.track, "new", 0, int(time.time()) + 60)
    calls = 0

    async def public_url(_hook):
        nonlocal calls
        calls += 1
        if calls == fail_at:
            raise NoURLAvailableError
        return "https://example.com/hook"

    monkeypatch.setattr(fl, "async_public_url", public_url)
    refresh = await hass.auth.async_create_refresh_token(hass_admin_user, "https://example.com/app")
    ws = await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))
    await ws.send_json_auto_id({"type": "family_locator/add", "name": "New", "source": source, "findmy_backup": backup})
    result = await ws.receive_json()
    assert not result["success"]
    assert fl.data == original_data and member["id"] in fl.members and invite["token"] in fl.data["invites"]
    assert await hass.async_add_executor_job(fl.db.track, "new", 0, int(time.time()) + 60) == rows


@pytest.mark.parametrize("operation", ["invite", "invite_backup", "findmy"])
async def test_reissue_with_unavailable_public_url_preserves_existing_links(hass, monkeypatch, operation):
    fl, member, invite = await phone(hass)
    link = await fl.findmy.async_create_link(member["id"], "backup")
    original_data = json.loads(json.dumps(fl.data))
    calls = 0

    async def public_url(_hook):
        nonlocal calls
        calls += 1
        if operation != "invite_backup" or calls == 2:
            raise NoURLAvailableError
        return "https://example.com/hook"

    monkeypatch.setattr(fl, "async_public_url", public_url)
    with pytest.raises(NoURLAvailableError):
        if operation == "findmy":
            await fl.findmy.async_create_link(member["id"], "backup")
        else:
            await fl.async_create_invite(member["id"], findmy_backup=operation == "invite_backup")
    assert fl.data == original_data
    assert invite["token"] in fl.data["invites"] and link["token"] in fl.findmy.links


@pytest.mark.parametrize("operation", ["invite", "findmy"])
async def test_cancelled_reissue_during_failed_url_lookup_preserves_existing_links(hass, monkeypatch, operation):
    fl, member, invite = await phone(hass)
    link = await fl.findmy.async_create_link(member["id"], "backup")
    original_data = json.loads(json.dumps(fl.data))
    entered, release = asyncio.Event(), asyncio.Event()

    async def unavailable(_hook):
        entered.set()
        await release.wait()
        raise NoURLAvailableError

    monkeypatch.setattr(fl, "async_public_url", unavailable)
    work = (fl.async_create_invite(member["id"]) if operation == "invite"
            else fl.findmy.async_create_link(member["id"], "backup"))
    task = asyncio.create_task(work)
    await entered.wait()
    task.cancel()
    release.set()
    with pytest.raises(NoURLAvailableError):
        await task
    assert fl.data == original_data
    assert invite["token"] in fl.data["invites"] and link["token"] in fl.findmy.links


@pytest.mark.parametrize("failure", ["none", "rotation", "add_save"])
async def test_cloud_add_handles_missing_hook_and_rolls_back_preflight(
    hass, hass_ws_client, hass_admin_user, monkeypatch, failure,
):
    import sys
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from hass_nabucasa.cloudhooks import Cloudhooks

    fl = await _setup(hass)
    await fl.async_add_member("Existing")
    original_data = json.loads(json.dumps(fl.data))
    await hass.async_add_executor_job(fl.db.delete_member, "new")
    await hass.async_add_executor_job(fl.db.add, "new", {**location(), "received": int(time.time()), "backfilled": 0})
    rows = await hass.async_add_executor_job(fl.db.track, "new", 0, int(time.time()) + 60)
    session_file = Path(fl.findmy.base) / "new" / "keep"
    session_file.parent.mkdir(parents=True, exist_ok=True)
    session_file.write_text("existing session")

    client = SimpleNamespace(cloudhooks={})

    async def update(hooks):
        client.cloudhooks = hooks

    client.async_cloudhooks_update = update
    cloud_state = SimpleNamespace(client=client, events=SimpleNamespace(publish=AsyncMock()))
    hooks = Cloudhooks.__new__(Cloudhooks)
    hooks._cloud = cloud_state
    hooks.async_publish_cloudhooks = AsyncMock()
    deleted = []

    async def delete(_hass, webhook_id):
        deleted.append(webhook_id)
        await hooks.async_delete(webhook_id)

    async def create(_hass, webhook_id):
        client.cloudhooks[webhook_id] = {"cloudhook_url": "https://example.com/" + webhook_id}
        return client.cloudhooks[webhook_id]["cloudhook_url"]

    cloud = SimpleNamespace(DATA_CLOUD="test_cloud", async_is_logged_in=lambda _hass: True,
                            async_active_subscription=lambda _hass: True,
                            async_get_or_create_cloudhook=create, async_delete_cloudhook=delete)
    hass.data["test_cloud"] = cloud_state
    hass.config.components.add("cloud")
    monkeypatch.setitem(sys.modules, "homeassistant.components.cloud", cloud)
    monkeypatch.setattr("homeassistant.components.cloud", cloud, raising=False)
    if failure == "rotation":
        async def fail_rotation(_mid):
            raise OSError("rotation failed")
        monkeypatch.setattr(fl, "_rotate_phone_locked", fail_rotation)
    if failure == "add_save":
        original_save = fl._save
        failed = False

        async def fail_once():
            nonlocal failed
            if "new" in fl.members and not failed:
                failed = True
                raise OSError("member save failed")
            await original_save()

        monkeypatch.setattr(fl, "_save", fail_once)

    refresh = await hass.auth.async_create_refresh_token(hass_admin_user, "https://example.com/app")
    ws = await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))
    await ws.send_json_auto_id({"type": "family_locator/add", "name": "New"})
    result = await ws.receive_json()
    if failure != "none":
        assert not result["success"]
        assert fl.data == original_data and not client.cloudhooks
        assert await hass.async_add_executor_job(fl.db.track, "new", 0, int(time.time()) + 60) == rows
        assert session_file.read_text() == "existing session"
    else:
        assert result["success"]
        assert any(not hook.startswith("fljoin_") for hook in deleted)
        hook = "fljoin_" + result["result"]["invite"]["token"]
        assert hook in client.cloudhooks and hook in fl.data["known_cloudhooks"]
        await fl.async_housekeeping()
        assert hook in client.cloudhooks and not fl.data.get("pending_cloudhook_deletions")


@pytest.mark.parametrize("message", ["unrelated failure", "Hook is not enabled for the cloud."])
async def test_cloud_delete_does_not_hide_unrelated_value_errors(hass, monkeypatch, message):
    import sys
    from types import SimpleNamespace

    fl = await _setup(hass)
    hass.config.components.add("cloud")

    async def fail(_hass, _webhook_id):
        raise ValueError(message)

    cloud = SimpleNamespace(DATA_CLOUD="test_cloud", async_is_logged_in=lambda _hass: True,
                            async_delete_cloudhook=fail)
    hass.data["test_cloud"] = SimpleNamespace(client=SimpleNamespace(cloudhooks={"existing": {}}))
    monkeypatch.setitem(sys.modules, "homeassistant.components.cloud", cloud)
    monkeypatch.setattr("homeassistant.components.cloud", cloud, raising=False)
    with pytest.raises(ValueError, match=message):
        await fl._delete_cloudhook("existing")


async def test_failed_add_rolls_back_locally_and_retries_failed_cloud_cleanup(hass, hass_ws_client, hass_admin_user, monkeypatch):
    import sys
    from types import SimpleNamespace

    fl = await _setup(hass)
    hooks = set()
    fail_deletion = True
    failed_save = False
    original_save = fl._save

    async def create(_hass, hook):
        hooks.add(hook)
        return "https://example.com/" + hook

    async def delete(_hass, hook):
        if hook.startswith("fljoin_") and fail_deletion:
            raise OSError("cloud unavailable")
        hooks.discard(hook)

    async def save_once():
        nonlocal failed_save
        if fl.data["invites"] and not failed_save:
            failed_save = True
            raise OSError("invitation save failed")
        await original_save()

    cloud = SimpleNamespace(async_is_logged_in=lambda _hass: True, async_active_subscription=lambda _hass: True,
                            async_get_or_create_cloudhook=create, async_delete_cloudhook=delete)
    hass.config.components.add("cloud")
    monkeypatch.setitem(sys.modules, "homeassistant.components.cloud", cloud)
    monkeypatch.setattr("homeassistant.components.cloud", cloud, raising=False)
    monkeypatch.setattr(fl, "_save", save_once)
    refresh = await hass.auth.async_create_refresh_token(hass_admin_user, "https://example.com/app")
    ws = await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))
    await ws.send_json_auto_id({"type": "family_locator/add", "name": "New"})
    assert not (await ws.receive_json())["success"]
    assert "new" not in fl.members and not fl.data["invites"]
    assert len(hooks) == 1
    assert set(fl.data["pending_cloudhook_deletions"]) == hooks
    stored = await fl._store.async_load()
    assert "new" not in stored["members"] and set(stored["pending_cloudhook_deletions"]) == hooks

    fail_deletion = False
    await hass.config_entries.async_unload(fl.entry.entry_id)
    assert await hass.config_entries.async_setup(fl.entry.entry_id)
    restored = hass.data[DOMAIN]
    assert set(restored.data["pending_cloudhook_deletions"]) == hooks
    cloud.async_is_logged_in = lambda _hass: False
    await restored.async_housekeeping()
    assert set(restored.data["pending_cloudhook_deletions"]) == hooks
    cloud.async_is_logged_in = lambda _hass: True
    await restored.async_housekeeping()
    assert not hooks and not restored.data.get("pending_cloudhook_deletions")
    assert not (await restored._store.async_load()).get("pending_cloudhook_deletions")


@pytest.mark.parametrize("disconnect", ["logout", "unloaded"])
async def test_created_cloudhook_queued_if_cloud_becomes_unavailable(
    hass, hass_ws_client, hass_admin_user, monkeypatch, disconnect,
):
    import sys
    from types import SimpleNamespace

    fl = await _setup(hass)
    state = {"logged_in": True, "failed_save": False}
    hooks = set()
    original_save = fl._save

    async def create(_hass, hook):
        hooks.add(hook)
        return "https://example.com/" + hook

    async def delete(_hass, hook):
        hooks.discard(hook)

    async def fail_after_preflight():
        if fl.data["invites"] and not state["failed_save"]:
            state["failed_save"] = True
            if disconnect == "logout":
                state["logged_in"] = False
            else:
                hass.config.components.remove("cloud")
            raise OSError("invitation save failed")
        await original_save()

    cloud = SimpleNamespace(async_is_logged_in=lambda _hass: state["logged_in"],
                            async_active_subscription=lambda _hass: state["logged_in"],
                            async_get_or_create_cloudhook=create, async_delete_cloudhook=delete)
    hass.config.components.add("cloud")
    monkeypatch.setitem(sys.modules, "homeassistant.components.cloud", cloud)
    monkeypatch.setattr("homeassistant.components.cloud", cloud, raising=False)
    monkeypatch.setattr(fl, "_save", fail_after_preflight)
    refresh = await hass.auth.async_create_refresh_token(hass_admin_user, "https://example.com/app")
    ws = await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))
    await ws.send_json_auto_id({"type": "family_locator/add", "name": "New"})
    assert not (await ws.receive_json())["success"]
    assert "new" not in fl.members and not fl.data["invites"] and len(hooks) == 1
    assert set(fl.data["pending_cloudhook_deletions"]) == hooks
    assert set((await fl._store.async_load())["pending_cloudhook_deletions"]) == hooks

    await hass.config_entries.async_unload(fl.entry.entry_id)
    assert await hass.config_entries.async_setup(fl.entry.entry_id)
    restored = hass.data[DOMAIN]
    await restored.async_housekeeping()
    assert set(restored.data["pending_cloudhook_deletions"]) == hooks
    state["logged_in"] = True
    hass.config.components.add("cloud")
    await restored.async_housekeeping()
    assert not hooks and not restored.data.get("pending_cloudhook_deletions")
    assert not restored.data.get("known_cloudhooks")


@pytest.mark.parametrize("cloud_configured", [False, True])
async def test_external_only_url_does_not_queue_cloudhook_cleanup(
    hass, hass_ws_client, hass_admin_user, monkeypatch, cloud_configured,
):
    import sys
    from types import SimpleNamespace

    fl = await _setup(hass)
    original_save = fl._save
    failed = False

    async def fail_after_preflight():
        nonlocal failed
        if fl.data["invites"] and not failed:
            failed = True
            raise OSError("invitation save failed")
        await original_save()

    if cloud_configured:
        cloud = SimpleNamespace(async_is_logged_in=lambda _hass: False,
                                async_active_subscription=lambda _hass: False)
        hass.config.components.add("cloud")
        monkeypatch.setitem(sys.modules, "homeassistant.components.cloud", cloud)
        monkeypatch.setattr("homeassistant.components.cloud", cloud, raising=False)
    monkeypatch.setattr(fl, "_save", fail_after_preflight)
    refresh = await hass.auth.async_create_refresh_token(hass_admin_user, "https://example.com/app")
    ws = await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))
    await ws.send_json_auto_id({"type": "family_locator/add", "name": "New"})
    assert not (await ws.receive_json())["success"]
    assert "new" not in fl.members and not fl.data["invites"]
    assert not fl.data.get("known_cloudhooks") and not fl.data.get("pending_cloudhook_deletions")


@pytest.mark.parametrize("source", ["owntracks", "findmy"])
async def test_failed_cloudhook_tracking_save_cleans_preflight(
    hass, hass_ws_client, hass_admin_user, monkeypatch, source,
):
    import sys
    from types import SimpleNamespace

    fl = await _setup(hass)
    hooks = set()
    failed = False
    original_save = fl._save

    async def create(_hass, hook):
        hooks.add(hook)
        return "https://example.com/" + hook

    async def delete(_hass, hook):
        hooks.discard(hook)

    async def fail_once():
        nonlocal failed
        if fl.data.get("known_cloudhooks") and not failed:
            failed = True
            raise OSError("cloudhook tracking save failed")
        await original_save()

    cloud = SimpleNamespace(async_is_logged_in=lambda _hass: True, async_active_subscription=lambda _hass: True,
                            async_get_or_create_cloudhook=create, async_delete_cloudhook=delete)
    hass.config.components.add("cloud")
    monkeypatch.setitem(sys.modules, "homeassistant.components.cloud", cloud)
    monkeypatch.setattr("homeassistant.components.cloud", cloud, raising=False)
    monkeypatch.setattr(fl, "_save", fail_once)
    refresh = await hass.auth.async_create_refresh_token(hass_admin_user, "https://example.com/app")
    ws = await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))
    await ws.send_json_auto_id({"type": "family_locator/add", "name": "New", "source": source})
    assert not (await ws.receive_json())["success"]
    assert failed and "new" not in fl.members and not hooks
    assert not fl.data.get("known_cloudhooks") and not fl.data.get("pending_cloudhook_deletions")


@pytest.mark.parametrize("operation", ["invite", "invite_backup", "findmy"])
@pytest.mark.parametrize("fail_new_cleanup", [False, True])
async def test_failed_reissue_cleans_or_queues_prepared_cloudhooks(hass, monkeypatch, operation, fail_new_cleanup):
    import sys
    from types import SimpleNamespace

    fl, member, invite = await phone(hass)
    link = await fl.findmy.async_create_link(member["id"], "backup")
    old_hook = ("flfm_" + link["token"] if operation == "findmy" else "fljoin_" + invite["token"])
    hooks = {old_hook}
    prepared = set()
    failing = True

    async def public_url(hook):
        hooks.add(hook)
        prepared.add(hook)
        return "https://example.com/" + hook

    async def delete(_hass, hook):
        if failing and (hook == old_hook or (fail_new_cleanup and hook in prepared)):
            raise OSError("cloud unavailable")
        hooks.discard(hook)

    cloud = SimpleNamespace(async_is_logged_in=lambda _hass: True, async_delete_cloudhook=delete)
    hass.config.components.add("cloud")
    monkeypatch.setitem(sys.modules, "homeassistant.components.cloud", cloud)
    monkeypatch.setattr("homeassistant.components.cloud", cloud, raising=False)
    monkeypatch.setattr(fl, "async_public_url", public_url)
    with pytest.raises((OSError, ExceptionGroup)) as caught:
        if operation == "findmy":
            await fl.findmy.async_create_link(member["id"], "backup")
        else:
            await fl.async_create_invite(member["id"], findmy_backup=operation == "invite_backup")
    expected = {old_hook} | (prepared if fail_new_cleanup else set())
    if fail_new_cleanup:
        import traceback

        assert "".join(traceback.format_exception(caught.value)).count("cloud unavailable") >= 2
    assert hooks == expected
    assert set(fl.data["pending_cloudhook_deletions"]) == expected
    assert set((await fl._store.async_load())["pending_cloudhook_deletions"]) == expected
    assert member["id"] in fl.members

    failing = False
    await fl.async_housekeeping()
    assert not hooks and not fl.data.get("pending_cloudhook_deletions")


async def test_resource_limits_preserve_pending_commands(hass):
    fl, m, _ = await phone(hass)
    req = _Req(envelope(m['enc_key'], location()))
    req.content_length = 300_000
    assert (await fl._handle_location_hook(hass, m['webhook_id'], req)).status == 413
    req.content_length = 100
    fl._hook_requests[m['id']].extend([time.time()] * 120)
    assert (await fl._handle_location_hook(hass, m['webhook_id'], req)).status == 429
    assert not m['connected']


async def test_external_routing_is_opt_in(hass):
    fl = await _setup(hass)
    m = await fl.async_add_member('Secure')
    fl.last[m['id']] = location()
    hass.states.async_set('zone.home', '0', {'latitude': 45, 'longitude': 13, 'radius': 100})
    assert not fl.external_services
    fl._maybe_drive_home(m['id'], time.time())
    assert not fl._driving_q
    hass.config_entries.async_update_entry(fl.entry, options={CONF_EXTERNAL_SERVICES: True})
    assert fl.external_services
    await hass.async_block_till_done()


async def test_missing_user_never_gets_admin_permissions(hass):
    fl = await _setup(hass)
    assert access.perms_for(fl, None) == {'see': [], 'history': 'none', 'live': False}


async def test_forged_and_stale_crash_actions_cannot_suppress_alerts(hass):
    fl = await _setup(hass)
    m = await fl.async_add_member('Secure')
    fl.safety.cases[m['id']] = {'stage': 'asked', 'action_token': 'current', 'test': True}
    for suffix in ('secure', 'secure:old'):
        fl.safety._on_action(Event('mobile_app_notification_action', {'action': ACTION_OK + suffix}))
        assert fl.safety.cases[m['id']]['stage'] == 'asked'
    fl.safety._on_action(Event('mobile_app_notification_action', {'action': ACTION_ACK + 'unknown:old'}))
    fl.safety._on_action(Event('mobile_app_notification_action', {'action': ACTION_OK + 'secure:current'}))
    assert fl.safety.cases[m['id']]['stage'] == 'done'


async def test_apple_pending_files_deleted_on_expiry_and_stop(hass, apple):
    fl = await _setup(hass)
    await fl.async_add_member('Secure')
    link, post, _ = await _sign_up(fl, 'secure')
    await post(step='signin', apple_id='a@icloud.com', password=APPLE_PW)
    pend = fl.findmy._pending[link['token']]
    assert pend['member'] == 'secure'
    folder = Path(pend['folder'])
    (folder / 'session').write_text('sensitive session')
    pend['t'] = time.time() - PENDING_SECONDS - 1
    assert (await post(step='pick', device='dev-iphone'))['state'] == 'signin'
    assert not folder.exists()
    await post(step='signin', apple_id='a@icloud.com', password=APPLE_PW)
    folder = Path(fl.findmy._pending[link['token']]['folder'])
    await fl.findmy.async_stop('secure')
    assert not folder.exists() and not fl.findmy._pending


async def test_apple_failed_login_and_orphans_are_cleaned(hass, apple, monkeypatch):
    fl = await _setup(hass)
    await fl.async_add_member('Secure')
    link, post, _ = await _sign_up(fl, 'secure')
    def fail(apple_id, password, folder):
        (Path(folder) / 'session').write_text('partial session')
        raise fm.SignInFailed('Wrong password')
    monkeypatch.setattr(fm, 'sign_in', fail)
    await post(step='signin', apple_id='a@icloud.com', password='wrong')
    assert not (Path(fl.findmy.base) / ('pending_' + link['token'])).exists()
    orphan = Path(fm.folder_for(fl.findmy.base, 'pending_legacy'))
    (orphan / 'session').write_text('session')
    await fl.findmy.async_cleanup_startup()
    assert not orphan.exists()


async def test_findmy_links_survive_restart(hass, hass_storage):
    fl, m, _ = await phone(hass)
    link = await fl.findmy.async_create_link(m['id'], 'backup')
    await hass.config_entries.async_unload(fl.entry.entry_id)
    assert await hass.config_entries.async_setup(fl.entry.entry_id)
    restored = hass.data[DOMAIN]
    assert link['token'] in restored.findmy.links


async def test_database_permissions_and_invalid_legacy_pruning(hass):
    fl = await _setup(hass)
    p = location(tst=int(time.time()) + 365 * 86400)
    p.update(received=int(time.time()), backfilled=0)
    await hass.async_add_executor_job(fl.db.add, 'legacy', p)
    assert await hass.async_add_executor_job(fl.db.prune, 90) == 1
    path = Path(fl.db._path)
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.parent.stat().st_mode & 0o777 == 0o700


async def test_chunked_request_cannot_bypass_size_limit(hass, hass_client):
    fl, m, inv = await phone(hass)
    client = await hass_client()
    async def chunks():
        for _ in range(20):
            yield b' ' * 16384
    r = await client.post('/api/webhook/' + m['webhook_id'], data=chunks(), headers={'Content-Type': 'application/json'})
    assert r.status == 413 and not m['connected']
    assert inv['token'] in fl.data['invites']


async def test_valid_offline_encrypted_batch_is_accepted(hass):
    fl, m, _ = await phone(hass)
    points = [location(tst=int(time.time()) - 86400), location()]
    r = await fl._handle_location_hook(hass, m['webhook_id'], _Req(envelope(m['enc_key'], points)))
    assert r.status == 200 and m['connected']
    rows = await hass.async_add_executor_job(fl.db.track, m['id'], 0, int(time.time()) + 300)
    assert len(rows) == 2


async def test_apple_resend_and_simultaneous_steps_are_limited(hass, apple):
    fl = await _setup(hass)
    await fl.async_add_member('Secure')
    link, post, _ = await _sign_up(fl, 'secure')
    await post(step='signin', apple_id='a@icloud.com', password=APPLE_PW)
    r = await fl.findmy._handle(hass, 'flfm_' + link['token'], Req('POST', {'step': 'resend'}))
    assert r.status == 429
    fl.findmy._signing.add(link['token'])
    r = await fl.findmy._handle(hass, 'flfm_' + link['token'], Req('POST', {'step': 'code', 'code': '123456'}))
    assert r.status == 429
    fl.findmy._signing.clear()


async def test_stop_during_apple_signin_does_not_restore_pending_session(hass, apple, monkeypatch):
    import asyncio
    import threading
    fl = await _setup(hass)
    await fl.async_add_member('Secure')
    link, post, _ = await _sign_up(fl, 'secure')
    entered, finish = threading.Event(), threading.Event()
    original = fm.sign_in
    def slow(*args):
        entered.set()
        assert finish.wait(5)
        return original(*args)
    monkeypatch.setattr(fm, 'sign_in', slow)
    task = asyncio.create_task(post(step='signin', apple_id='a@icloud.com', password=APPLE_PW))
    assert await hass.async_add_executor_job(entered.wait, 5)
    stop_task = asyncio.create_task(fl.findmy.async_stop('secure'))
    await asyncio.sleep(0)
    finish.set()
    result = await task
    await stop_task
    assert result['state'] in ('code', 'pick') and not fl.findmy._pending
    assert not (Path(fl.findmy.base) / ('pending_' + link['token'])).exists()


async def test_failed_findmy_cleanup_stops_polling_and_preserves_owner(hass, apple, monkeypatch):
    fl = await _setup(hass)
    await fl.async_add_member('Secure')
    link, post, _ = await _sign_up(fl, 'secure')
    await post(step='signin', apple_id='a@icloud.com', password=APPLE_PW)
    pending = fl.findmy._pending[link['token']]
    assert pending['member'] == 'secure'
    fl.members['secure']['findmy'] = {'state': 'ok', 'apple_id': 'a@icloud.com', 'device': 'dev-iphone'}

    def fail_delete(*_args):
        raise OSError("session cleanup failed")

    monkeypatch.setattr(fm, 'forget', fail_delete)
    with pytest.raises(OSError, match="session cleanup failed"):
        await fl.findmy.async_stop('secure')

    assert fl.members['secure']['findmy']['state'] == 'stopping'
    assert fl.findmy._pending[link['token']]['member'] == 'secure'
    assert link['token'] not in fl.findmy.links
    fl.findmy.tick(time.time() + 3600)
    assert 'secure' not in fl.findmy._busy

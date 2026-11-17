"""A voice turn orphaned by a dead server is released; anything live, unknown or with audio pending is not."""
import fcntl
import os
import subprocess
import sys
import types

import pytest

from api import voice_owner_liveness as alive
from api.voice_managed_authority import Journal

A = "a" * 32
B = "b" * 32


def _identity(instance, transport="physical_pedal"):
    key = "physical_close_sha256" if transport == "physical_pedal" else "browser_close_sha256"
    return {"session_id": "s1", "lease_sha256": "1" * 64, "owner_instance": instance, "transport": transport, key: "2" * 64}


@pytest.fixture
def world(tmp_path, monkeypatch):
    home = tmp_path / "voice"
    home.mkdir(mode=0o700)
    path = home / "shared-audio.sqlite3"
    Journal.initialize(path, schema=4)
    store = Journal(path, schema=4)
    owner = types.SimpleNamespace(shared_owner_instance=B, managed_audio=types.SimpleNamespace(store=store), _shared_audio_startup_state="ready")
    monkeypatch.setattr(alive, "_HELD", {})
    yield types.SimpleNamespace(store=store, owner=owner, path=path)
    for fd in alive._HELD.values():
        os.close(fd)


def _claim(store, identity):
    with store.transaction():
        store.claim_shared_turn(identity, exposure="published")


def _slot(store):
    with store.transaction():
        return store.shared_turn()


def _dead_registration(path, instance):
    """Register an owner in a child process that then exits, as a killed server would."""
    code = ("import sys; sys.path.insert(0, %r); from api import voice_owner_liveness as a; "
            "assert a.hold(%r, %r)" % (os.getcwd(), str(path), instance))
    subprocess.run([sys.executable, "-c", code], check=True, timeout=30)


def test_turn_of_a_server_that_died_is_released_and_voice_can_be_claimed_again(world):
    _dead_registration(world.path, A)
    _claim(world.store, _identity(A))
    assert alive.release_orphaned_turn(world.owner) is True
    assert _slot(world.store) is None
    _claim(world.store, _identity(B))                       # the new server can take a turn
    assert _slot(world.store)["identity"]["owner_instance"] == B


def test_browser_turn_of_a_dead_server_is_released_too(world):
    _dead_registration(world.path, A)
    _claim(world.store, _identity(A, "browser"))
    assert alive.release_orphaned_turn(world.owner) is True


def test_turn_of_a_live_server_is_left_alone(world):
    directory = world.path.parent / "owner-alive"
    directory.mkdir(mode=0o700)
    fd = os.open(directory / (A + ".lock"), os.O_CREAT | os.O_RDWR, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX)                           # another live process still holds it
    try:
        _claim(world.store, _identity(A))
        assert alive.release_orphaned_turn(world.owner) is False
        assert _slot(world.store) is not None
    finally:
        os.close(fd)


def test_owner_that_never_registered_is_unknown_not_dead(world):
    _claim(world.store, _identity(A))
    assert alive.release_orphaned_turn(world.owner) is False
    assert _slot(world.store) is not None


def test_own_turn_is_never_released(world):
    assert alive.hold(world.path, B)
    _claim(world.store, _identity(B))
    assert alive.release_orphaned_turn(world.owner) is False


def test_dead_owner_with_audio_still_active_stays_held(world):
    _dead_registration(world.path, A)
    _claim(world.store, _identity(A))
    with world.store.transaction():
        world.store._db().execute("UPDATE audio_state SET active='{}' WHERE id=1")
    assert alive.release_orphaned_turn(world.owner) is False
    assert _slot(world.store) is not None


def test_dead_owner_with_unsettled_output_stays_held(world):
    _dead_registration(world.path, A)
    _claim(world.store, _identity(A))
    with world.store.transaction():
        world.store._db().execute("INSERT INTO output_progress VALUES ('s1','r1',?,10,0,'running','physical_turn_output')", ("3" * 64,))
    assert alive.release_orphaned_turn(world.owner) is False


def test_pedal_and_sidecar_legacy_claims_are_not_touched(world):
    with world.store.transaction():
        world.store.claim_legacy_pedal({"transport": "legacy_pedal", "pedal_instance": A, "operation_id": "123e4567-e89b-42d3-a456-426614174000", "close_sha256": "4" * 64})
    _dead_registration(world.path, A)
    assert alive.release_orphaned_turn(world.owner) is False
    assert _slot(world.store) is not None


def test_start_registers_releases_the_orphan_and_clears_old_registrations(world):
    _dead_registration(world.path, A)
    _dead_registration(world.path, "c" * 32)
    _claim(world.store, _identity(A))
    alive.start(world.owner)
    assert _slot(world.store) is None
    names = sorted(p.stem for p in (world.path.parent / "owner-alive").iterdir())
    assert names == [B]                                      # only the live server stays registered
    assert alive.owner_ended(world.path, B) is False


def test_start_does_nothing_when_shared_voice_is_unavailable(world):
    world.owner._shared_audio_startup_state = "unavailable"
    alive.start(world.owner)
    assert not (world.path.parent / "owner-alive").exists()

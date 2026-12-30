"""Site APIs -- declarations, credentials, search translation, the fetcher.

The fetcher runs for real against :mod:`tests.fake_api`, a loopback server answering in
the shapes e621, Danbooru and Gelbooru were measured to use. Every post is invented and
SFW.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import polars as pl
import pytest

from boorulab import Query, Workspace
from boorulab.api import fetch, sync, translate
from boorulab.api.client import ApiClient
from boorulab.api.mapping import (
    error_in,
    get_path,
    items_at,
    json_text,
    lookup_batches,
    posts_page,
)
from boorulab.api.search import page_filter
from boorulab.credentials import (
    Credentials,
    Redactor,
    clear_credentials,
    config_dir,
    credential_status,
    find_credentials,
    save_credentials,
)
from boorulab.db.from_export import build_from_export
from boorulab.errors import ApiError, AuthError, ConfigError, SearchTooLongError
from boorulab.events import CollectingReporter
from boorulab.exchange import read_manifest
from boorulab.sites import DANBOORU, E621, GELBOORU, SAFEBOORU, Site, get_site

from .fake_api import (
    ApiServer,
    FakeApi,
    local_site,
    make_posts,
    safebooru_file,
    WEB_POST_INFO,
    web_file_address,
    web_request_by_offset,
    web_site,
)

FAST = {"backoff_base": 0.01, "backoff_max": 0.05}


@pytest.fixture
def server():
    with ApiServer(FakeApi()) as api:
        yield api


def creds_for(api: FakeApi, site: str = "e621") -> Credentials:
    if site == "gelbooru":
        return Credentials(str(api.user_id), api.api_key)
    return Credentials(api.login, api.api_key)


def sites(api: FakeApi):
    return {
        "e621": local_site(E621, api.base),
        "danbooru": local_site(DANBOORU, api.base + "/d"),
        "gelbooru": local_site(GELBOORU, api.base + "/g"),
        "safebooru": local_site(SAFEBOORU, api.base + "/sb"),
    }


@pytest.fixture(autouse=True)
def no_stored_credentials(tmp_path, monkeypatch):
    """No test reads the developer's own keys: a private config folder, no env vars."""
    monkeypatch.setenv("BOORULAB_CONFIG_DIR", str(tmp_path / "config"))
    for name in list(os.environ):
        if name.startswith("BOORULAB_") and name.endswith(("_LOGIN", "_API_KEY")):
            monkeypatch.delenv(name)
    import boorulab.credentials as credentials

    monkeypatch.setattr(credentials, "_keyring", lambda: None)


# ------------------------------------------------------------------- declarations


def test_the_three_sites_declare_their_apis():
    assert {s.name for s in (E621, DANBOORU, GELBOORU)} == {"e621", "danbooru", "gelbooru"}
    assert E621.exports is not None and E621.api is not None
    assert DANBOORU.exports is None and GELBOORU.exports is None
    assert GELBOORU.api.auth == "query" and GELBOORU.api.requires_auth
    assert DANBOORU.api.search.max_terms == 2 and "rating" in DANBOORU.api.search.free
    # What an API supplies is what a database built from it holds.
    assert set(GELBOORU.absent("posts")) == {
        "fav_count",
        "file_size",
        "up_score",
        "down_score",
        "duration",
    }
    assert DANBOORU.absent("posts") == ()
    assert E621.has_table("pools") and not DANBOORU.has_table("pools")
    assert DANBOORU.has_table("tag_aliases") and not GELBOORU.has_table("tag_aliases")


def test_api_sites_round_trip_through_json():
    for site in (E621, DANBOORU, GELBOORU):
        assert Site.from_json(site.to_json()) == site


def test_an_api_mapping_is_checked_when_the_site_is_defined():
    data = json.loads(DANBOORU.to_json())
    data["api"]["posts"]["columns"]["scor"] = {"path": "score", "parse": "int"}
    with pytest.raises(ValueError, match="not a canonical posts column"):
        Site.model_validate(data)
    data = json.loads(DANBOORU.to_json())
    data["api"]["posts"]["columns"]["score"] = {"path": "score", "parse": "text"}
    with pytest.raises(ValueError, match="produces text"):
        Site.model_validate(data)
    data = json.loads(DANBOORU.to_json())
    del data["api"]["posts"]["columns"]["md5"]
    with pytest.raises(ValueError, match="must map md5"):
        Site.model_validate(data)


def test_a_key_never_goes_over_plain_http_and_a_profile_holds_no_credentials():
    data = json.loads(DANBOORU.to_json())
    data["api"]["base_url"] = "http://danbooru.example"
    with pytest.raises(ValueError, match="https"):
        Site.model_validate(data)
    # Plain http only to this machine, its host compared whole.
    for other_machine in (
        "http://localhost.example.com",
        "http://127.0.0.1.example.com",
        "http://localhost@example.com",
        "https://user:pass@danbooru.example",  # secret-scan: allow
    ):
        data["api"]["base_url"] = other_machine
        with pytest.raises(ValueError, match="https|login or password"):
            Site.model_validate(data)
    for this_machine in ("http://127.0.0.1:8080/d", "http://localhost:8080", "http://[::1]:8080"):
        data["api"]["base_url"] = this_machine
        assert Site.model_validate(data).api.base_url == this_machine
    data = json.loads(GELBOORU.to_json())
    data["cdn"]["headers"] = {"Authorization": "Basic abc"}
    with pytest.raises(ValueError, match="may not set"):
        Site.model_validate(data)


def test_a_site_needs_exports_or_an_api():
    data = json.loads(DANBOORU.to_json())
    data["api"] = None
    with pytest.raises(ValueError, match="exports, an api, or both"):
        Site.model_validate(data)


def test_an_api_only_site_cannot_be_built_from_csv(tmp_path):
    from boorulab.db import build_database

    with pytest.raises(ConfigError, match="publishes no exports"):
        build_database(tmp_path, site="danbooru")


# -------------------------------------------------------------------- credentials


def test_credentials_never_show_their_key():
    creds = Credentials("someone", "secret-key-123")
    for text in (repr(creds), str(creds), f"{creds}"):
        assert "secret-key-123" not in text and "someone" not in text


def test_credentials_are_found_in_order(monkeypatch, tmp_path):
    assert find_credentials("e621") is None
    save_credentials("e621", "from_file", "file-key-0001", store="file")
    assert find_credentials("e621").source == "file"
    monkeypatch.setenv("BOORULAB_E621_LOGIN", "from_env")
    monkeypatch.setenv("BOORULAB_E621_API_KEY", "env-key-0002")
    found = find_credentials("e621")
    assert (found.login, found.source) == ("from_env", "environment")
    given = Credentials("given", "given-key-0003")
    assert find_credentials("e621", given) is given


def fake_keychain(monkeypatch, *, fail_delete: bool = False) -> dict:
    """A keychain in a dict, in place of the system's; ``fail_delete`` makes removing
    an entry fail, as a locked keychain does."""
    import boorulab.credentials as credentials

    store: dict = {}

    class FakeKeyring:
        @staticmethod
        def get_keyring():
            return FakeKeyring

        @staticmethod
        def get_password(service, name):
            return store.get((service, name))

        @staticmethod
        def set_password(service, name, value):
            store[(service, name)] = value

        @staticmethod
        def delete_password(service, name):
            if fail_delete:
                raise RuntimeError("the keychain is locked")
            store.pop((service, name), None)

    monkeypatch.setattr(credentials, "_keyring", lambda: FakeKeyring)
    return store


def test_the_keychain_comes_before_the_file(monkeypatch):
    fake_keychain(monkeypatch)
    save_credentials("danbooru", "file_user", "file-key-0004", store="file")
    where = save_credentials("danbooru", "chain_user", "chain-key-0005")
    assert "keychain" in where
    assert find_credentials("danbooru").source == "keychain"
    removed = clear_credentials("danbooru")
    assert removed == ["the system keychain (boorulab:danbooru)"]
    assert find_credentials("danbooru") is None


def test_saving_to_the_keychain_removes_the_plain_text_copy(monkeypatch):
    from boorulab.credentials import credentials_file

    fake_keychain(monkeypatch)
    save_credentials("danbooru", "someone", "old-file-key-1111", store="file")
    save_credentials("e621", "someone", "other-site-key-2222", store="file")
    save_credentials("danbooru", "someone", "new-chain-key-3333", store="keyring")
    text = credentials_file().read_text(encoding="utf-8")
    assert "old-file-key-1111" not in text and '["danbooru"]' not in text
    assert "other-site-key-2222" in text  # another site's entry is left alone
    assert find_credentials("danbooru").api_key == "new-chain-key-3333"


def test_saving_to_the_file_removes_the_keychains_older_key(monkeypatch):
    store = fake_keychain(monkeypatch)
    save_credentials("danbooru", "someone", "old-chain-key-4444", store="keyring")
    where = save_credentials("danbooru", "someone", "new-file-key-5555", store="file")
    assert where.endswith(".toml")
    found = find_credentials("danbooru")
    assert (found.source, found.api_key) == ("file", "new-file-key-5555")
    assert not any(service == "boorulab:danbooru" for service, _ in store)


def test_a_keychain_that_keeps_the_older_key_stops_the_save(monkeypatch):
    from boorulab.credentials import credentials_file

    fake_keychain(monkeypatch, fail_delete=True)
    save_credentials("danbooru", "someone", "old-chain-key-6666", store="keyring")
    with pytest.raises(ConfigError, match="older key for danbooru") as caught:
        save_credentials("danbooru", "someone", "new-file-key-7777", store="file")
    assert "7777" not in str(caught.value)
    assert not credentials_file().exists()
    assert find_credentials("danbooru").api_key == "old-chain-key-6666"


#: What a site's keychain entries may hold before a key is stored there.
HELD = {
    "a key": {
        "login": "old_user",
        "api_key": "old-key-1111",
        "api_host": "https://old.example",
    },
    "a key without its address": {"login": "old_user", "api_key": "old-key-1111"},
    "nothing": {},
}
STORED = {"login": "new_user", "api_key": "new-key-2222", "api_host": "https://new.example"}


class Ended(BaseException):
    """The program ended: no ``except Exception`` sees it."""


class FailingKeychain:
    """A keychain that fails the ``at``-th time it is used, or never (0): that one time, or
    from then on (``stays``), as one that locks does. ``late``: once the change was made, as
    Windows' can, which removes an entry from two places. ``then``: what it raises from then
    on, such as one more Ctrl+C at its next question."""

    def __init__(
        self, entries, at=0, *, stays=True, late=False, error=RuntimeError, then=RuntimeError
    ):
        self.entries, self.at, self.stays, self.error = dict(entries), at, stays, error
        self.late, self.then = late, then
        self.uses = 0

    def get_keyring(self):
        return self

    def _use(self, change) -> object:
        self.uses += 1
        locked = self.stays and self.at and self.uses > self.at
        now = self.uses == self.at
        done = None if locked or (now and not self.late) else change()
        if now:
            raise self.error("the keychain is locked")
        if locked:
            raise self.then("the keychain is still locked")
        return done

    def get_password(self, service, name):
        return self._use(lambda: self.entries.get(name))

    def set_password(self, service, name, value):
        self._use(lambda: self.entries.__setitem__(name, value))

    def delete_password(self, service, name):
        self._use(lambda: self.entries.__delitem__(name))  # refuses what isn't there, as keyring


def keychain_failing_at_each_use(monkeypatch, entries: dict, act, **how):
    """Run ``act`` with a keychain that fails at its first use, then at its second, and so
    on until it is not used often enough to fail: ``(keychain, what act raised)`` each time."""
    import boorulab.credentials as credentials

    for at in range(1, 50):
        keychain = FailingKeychain(entries, at, **how)
        monkeypatch.setattr(credentials, "_keyring", lambda keychain=keychain: keychain)
        raised: BaseException | None = None
        try:
            act()
        except (Exception, Ended) as error:  # noqa: BLE001 -- told apart by the test
            raised = error
        yield keychain, raised
        if keychain.uses < at:
            return
    raise AssertionError("the keychain never stopped being used")


@pytest.mark.parametrize("late", [False, True], ids=["before", "after the change"])
@pytest.mark.parametrize("stays", [False, True], ids=["fails once", "stays locked"])
@pytest.mark.parametrize("held", HELD.values(), ids=HELD)
def test_a_keychain_that_fails_part_way_never_mixes_two_keys(monkeypatch, held, stays, late):
    """A login beside another account's key is refused by the site, and a key beside another
    address is sent to it. So whichever use of the keychain fails, it holds the older key
    whole or none, and the error says which."""

    def store():
        save_credentials("testbooru", "new_user", "new-key-2222", host="https://new.example")

    failures = 0
    how = {"stays": stays, "late": late}
    for keychain, raised in keychain_failing_at_each_use(monkeypatch, held, store, **how):
        if raised is None:
            assert keychain.entries == STORED
            continue
        failures += 1
        assert isinstance(raised, ConfigError) and raised.field_path == ("store",)
        assert "2222" not in str(raised) and "1111" not in str(raised)
        if "unchanged" in str(raised):
            assert keychain.entries == held
        else:  # it can't be read any more, so nobody can tell which
            assert stays and "may be gone" in str(raised)
            assert "api_key" not in keychain.entries or keychain.entries in (held, STORED)
    assert failures >= 5


@pytest.mark.parametrize("held", HELD.values(), ids=HELD)
def test_a_program_that_ends_while_storing_a_key_leaves_no_mixed_one(monkeypatch, caplog, held):
    def store():
        save_credentials("testbooru", "new_user", "new-key-2222", host="https://new.example")

    for keychain, raised in keychain_failing_at_each_use(monkeypatch, held, store, error=Ended):
        assert "api_key" not in keychain.entries or keychain.entries in (held, STORED)
        # It only said "cancelled", whatever became of the key it held.
        lost = raised and "api_key" in held and "api_key" not in keychain.entries
        assert not lost or "may be gone" in caplog.text
        assert "api_key" in held or not caplog.text
        caplog.clear()


@pytest.mark.parametrize("late", [False, True], ids=["before", "after the change"])
@pytest.mark.parametrize("stays", [False, True], ids=["fails once", "stays locked"])
@pytest.mark.parametrize("held", HELD.values(), ids=HELD)
def test_a_key_moved_to_the_file_is_never_lost_on_the_way(monkeypatch, caplog, held, stays, late):
    """The keychain's older key is taken out first, as it would be used before the file's.
    Whichever use of the keychain fails, the new key is in the file, or it was refused and
    the older one is where it was. One that locked in between lost the older key, stored no
    new one, and was said to hold the older one still."""
    from boorulab.credentials import credentials_file

    def store():
        save_credentials("testbooru", "new_user", "new-key-2222", store="file")

    how = {"stays": stays, "late": late}
    for keychain, raised in keychain_failing_at_each_use(monkeypatch, held, store, **how):
        in_file = credentials_file().is_file()
        keychain.at = 0  # it opens again
        older = keychain.entries.get("login") and keychain.entries.get("api_key")
        if raised is None:
            assert in_file
            # An older key that will be used first again was said to be there, perhaps.
            assert not older or "used first once the keychain opens" in caplog.text
        else:
            assert isinstance(raised, ConfigError) and "holds an older key" in str(raised)
            assert not in_file and keychain.entries == held
        credentials_file().unlink(missing_ok=True)
        caplog.clear()


@pytest.mark.parametrize("held", HELD.values(), ids=HELD)
def test_a_stop_while_a_key_moves_to_the_file_puts_the_older_one_back(monkeypatch, held):
    """Ctrl+C at the keychain's own question, say."""
    from boorulab.credentials import credentials_file

    def store():
        save_credentials("testbooru", "new_user", "new-key-2222", store="file")

    how = {"stays": False, "error": Ended}
    for keychain, raised in keychain_failing_at_each_use(monkeypatch, held, store, **how):
        if raised is not None:
            assert isinstance(raised, Ended) and keychain.entries == held
            assert not credentials_file().exists()
        credentials_file().unlink(missing_ok=True)


@pytest.mark.parametrize("store", ["auto", "file"])
@pytest.mark.parametrize("error", [RuntimeError, Ended], ids=["locks", "is stopped"])
def test_a_stop_while_the_older_key_goes_back_is_said(monkeypatch, caplog, store, error):
    """Ctrl+C once more, say, at the keychain's next question. The older key was gone by
    then, and all that was said was "cancelled"."""
    from boorulab.credentials import credentials_file

    def save():
        save_credentials("testbooru", "new_user", "new-key-2222", store=store)

    held, lost = HELD["a key"], 0
    how = {"error": error, "then": Ended}
    for keychain, raised in keychain_failing_at_each_use(monkeypatch, held, save, **how):
        if raised is not None and keychain.entries != held:
            lost += 1
            assert "may be gone" in f"{raised} {caplog.text}"
        credentials_file().unlink(missing_ok=True)
        caplog.clear()
    assert lost  # or this tried nothing


class TwoKeychains:
    """Two at once, as keyring has them on a desktop with KWallet beside the Secret Service:
    its chainer reads an entry from the first that has it, and writes and deletes in the
    first only."""

    def __init__(self, first: dict, second: dict) -> None:
        self.backends = [FailingKeychain(first), FailingKeychain(second)]

    def get_keyring(self):
        return self

    def get_password(self, service, name):
        found = (chain.get_password(service, name) for chain in self.backends)
        return next((value for value in found if value is not None), None)

    def set_password(self, service, name, value):
        self.backends[0].set_password(service, name, value)

    def delete_password(self, service, name):
        self.backends[0].delete_password(service, name)


def two_keychains(monkeypatch, first: dict, second: dict) -> TwoKeychains:
    keychains = TwoKeychains(first, second)
    monkeypatch.setattr("boorulab.credentials._keyring", lambda: keychains)
    return keychains


#: What the first of two keychains may hold; the second has ``HELD["a key"]``.
FIRST = {"login": "first_user", "api_key": "first-key-3333", "api_host": "https://first.example"}


@pytest.mark.parametrize("first", [{}, FIRST], ids=["in the second", "in both"])
def test_a_key_in_the_second_of_two_keychains_is_replaced_or_removed(monkeypatch, first):
    """A key could not be stored any more: the older one was read from the second keychain
    and could not be deleted from the first."""
    held = HELD["a key"]

    two_keychains(monkeypatch, first, held)
    save_credentials("testbooru", "new_user", "new-key-2222", host="https://new.example")
    found = find_credentials("testbooru")
    assert (found.source, found.login, found.api_key) == ("keychain", "new_user", "new-key-2222")
    assert len(clear_credentials("testbooru")) == 1
    assert find_credentials("testbooru") is None

    keychains = two_keychains(monkeypatch, first, held)
    save_credentials("testbooru", "new_user", "new-key-2222", store="file")
    assert find_credentials("testbooru").source == "file"
    assert [keychain.entries for keychain in keychains.backends] == [{}, {}]


@pytest.mark.parametrize("error", [RuntimeError, Ended], ids=["fails", "stopped"])
@pytest.mark.parametrize("stays", [False, True], ids=["once", "stays locked"])
@pytest.mark.parametrize("which", [0, 1], ids=["the first", "the second"])
@pytest.mark.parametrize("act", ["set", "set in the file", "clear"])
def test_two_keychains_never_mix_two_accounts(monkeypatch, caplog, act, which, stays, error):
    """Each entry was looked up by itself, wherever it was. So once one of them failed
    part-way, the first keychain's login came back beside the second's key."""
    from boorulab.credentials import credentials_file

    accounts = {None: None}
    for held in (FIRST, HELD["a key"], STORED):
        accounts[held["login"]] = (held["api_key"], held["api_host"])

    def run(first: dict, second: dict, at: int) -> bool:
        """Whether the keychain was used often enough to fail."""
        failing = two_keychains(monkeypatch, first, second).backends[which]
        failing.at, failing.stays, failing.error = at, stays, error
        raised: BaseException | None = None
        try:
            if act == "clear":
                clear_credentials("testbooru")
            else:
                store = "file" if "file" in act else "auto"
                host = STORED["api_host"]
                save_credentials("testbooru", "new_user", "new-key-2222", store=store, host=host)
        except (ConfigError, Ended) as exc:
            raised = exc
        failed = failing.uses >= at
        failing.at = 0  # it opens again

        found = find_credentials("testbooru")
        login = found and found.login
        assert (found and (found.api_key, found.host)) == accounts[login]
        said = f"{raised} {caplog.text}"
        if raised is None:
            wanted = None if act == "clear" else "new_user"
            assert login == wanted or "used first once the keychain opens" in said
        elif act != "clear":
            assert login == (first or second).get("login") or "may be gone" in said
        credentials_file().unlink(missing_ok=True)
        caplog.clear()
        return failed

    for first in ({}, FIRST):
        for second in ({}, HELD["a key"]):
            assert any(not run(first, second, at) for at in range(1, 50))


def test_the_second_keychain_is_left_alone_while_the_first_takes_the_key(monkeypatch):
    """One that is locked, and empty at that, cost the first its key: it was asked once the
    older key had been deleted, and from then on nothing could be put back."""
    keychains = two_keychains(monkeypatch, FIRST, {})
    keychains.backends[1].at = 1
    save_credentials("testbooru", "new_user", "new-key-2222", host="https://new.example")
    assert [keychain.entries for keychain in keychains.backends] == [STORED, {}]
    assert keychains.backends[1].uses == 0


def test_each_keychain_gets_its_key_back_whatever_happens_to_the_other(monkeypatch, caplog):
    """A key moves to the file. Ctrl+C at the second keychain's question, and once more while
    the first one's key goes back, left the second without its own."""
    from boorulab.credentials import credentials_file

    for at in range(1, 16):
        for once_more in range(1, 16):
            keychains = two_keychains(monkeypatch, FIRST, HELD["a key"])
            first, second = keychains.backends
            for keychain, use in ((first, once_more), (second, at)):
                keychain.at, keychain.stays, keychain.error = use, False, Ended
            stopped = False
            try:
                save_credentials("testbooru", "new_user", "new-key-2222", store="file")
            except Ended:
                stopped = True
            if stopped:
                assert second.entries == HELD["a key"]
                assert first.entries == FIRST or "may be gone" in caplog.text
            credentials_file().unlink(missing_ok=True)
            caplog.clear()


def test_a_keychain_that_only_reads_is_passed_over(monkeypatch):
    """keyring has such ones, for a company's package index say, and passes over them too."""

    def refuse(service, name, value):
        raise NotImplementedError

    keychains = two_keychains(monkeypatch, {}, HELD["a key"])
    monkeypatch.setattr(keychains.backends[0], "set_password", refuse)
    save_credentials("testbooru", "new_user", "new-key-2222", host="https://new.example")
    assert keychains.backends[1].entries == STORED

    keychains = two_keychains(monkeypatch, {}, {})
    for keychain in keychains.backends:
        monkeypatch.setattr(keychain, "set_password", refuse)
    with pytest.raises(ConfigError, match="could not store .* is unchanged"):
        save_credentials("testbooru", "new_user", "new-key-2222")


@pytest.mark.parametrize("stays", [False, True], ids=["fails once", "stays locked"])
def test_removing_a_key_from_a_locked_keychain_is_never_said_to_be_done(monkeypatch, stays):
    """It said "nothing stored" while the keychain still held the key."""
    from boorulab.credentials import credentials_file

    held = HELD["a key"]

    def remove():
        assert clear_credentials("testbooru") == ["the system keychain (boorulab:testbooru)"]

    for keychain, raised in keychain_failing_at_each_use(monkeypatch, held, remove, stays=stays):
        if raised is None:
            assert keychain.entries == {}
            continue
        assert isinstance(raised, ConfigError) and "unlock the keychain" in str(raised)

    # The plain-text copy goes all the same, and the error says that it did.
    monkeypatch.setattr("boorulab.credentials._keyring", lambda: None)
    save_credentials("testbooru", "file_user", "file-key-3333", store="file")
    monkeypatch.setattr("boorulab.credentials._keyring", lambda: FailingKeychain(held, 1))
    with pytest.raises(ConfigError, match="was removed from .*credentials.toml.* unlock"):
        clear_credentials("testbooru")
    assert "file-key-3333" not in credentials_file().read_text(encoding="utf-8")


def test_a_locked_keychain_is_said_wherever_keys_are_shown_or_stored(monkeypatch, capsys):
    from boorulab.__main__ import main
    from boorulab.service import Service, ServiceError

    keychain = FailingKeychain(HELD["a key"], 1)
    monkeypatch.setattr("boorulab.credentials._keyring", lambda: keychain)
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "typed-key-4444")

    assert main(["auth", "set", "e621", "--login", "someone"]) == 2
    said = capsys.readouterr()
    assert "error: the system keychain could not store the key for e621" in said.err
    assert "stored for" not in said.out and "4444" not in said.out + said.err
    assert main(["auth", "clear", "e621"]) == 2
    said = capsys.readouterr()
    assert "error:" in said.err and "nothing stored" not in said.out
    assert main(["auth", "show", "e621"]) == 0
    assert "boorulab:e621 (unreadable: RuntimeError)" in capsys.readouterr().out

    # The file is there for whoever has no keychain that opens. An older key the
    # keychain may hold comes first again once it opens, so that is said.
    assert main(["auth", "set", "e621", "--login", "someone", "--store", "file"]) == 0
    assert "auth clear e621" in capsys.readouterr().err
    assert find_credentials("e621").api_key == "typed-key-4444"
    assert main(["auth", "show", "e621"]) == 0
    assert "if the keychain holds an older key" in capsys.readouterr().out

    svc = Service(config_dir=config_dir())
    try:
        row = next(s for s in svc.call("sites", {}) if s["name"] == "e621")
        assert [a["source"] for a in row["accounts"] if a["unreadable"]] == ["keychain"]
        for name, args in (
            ("account_set", {"site": "e621", "login": "someone", "api_key": "app-key-5555"}),
            ("account_clear", {"site": "e621"}),
        ):
            with pytest.raises(ServiceError, match="unlock the keychain"):
                svc.call(name, args)
    finally:
        svc.close()


def test_a_credentials_file_that_cannot_be_written_is_said_not_raised_raw(monkeypatch, capsys):
    from boorulab import paths
    from boorulab.__main__ import main

    save_credentials("e621", "someone", "file-key-6666", store="file")

    def full_disk(src, dst):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(paths.os, "replace", full_disk)
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "typed-key-7777")
    assert main(["auth", "set", "e621", "--login", "someone", "--store", "file"]) == 2
    assert "No space left on device" in capsys.readouterr().err
    assert main(["auth", "clear", "e621"]) == 2
    assert "No space left on device" in capsys.readouterr().err
    assert find_credentials("e621").api_key == "file-key-6666"

    # A key on its way from the keychain to that file goes back to the keychain.
    keychain = FailingKeychain(HELD["a key"])
    monkeypatch.setattr("boorulab.credentials._keyring", lambda: keychain)
    assert main(["auth", "set", "danbooru", "--login", "someone", "--store", "file"]) == 2
    assert "No space left on device" in capsys.readouterr().err
    assert keychain.entries == HELD["a key"]


@pytest.mark.parametrize("command", ["show", "clear", "test", "set"])
def test_an_unknown_site_is_said_by_every_auth_command(command, capsys):
    from boorulab.__main__ import main

    assert main(["auth", command, "nosuchbooru"]) == 2
    assert "error: no site named 'nosuchbooru'" in capsys.readouterr().err


def test_a_stored_key_records_the_api_address_it_is_for(monkeypatch):
    from boorulab.credentials import credentials_file

    store = fake_keychain(monkeypatch)
    save_credentials("e621", "someone", "chain-key-0008", store="keyring", host="https://E621.net/")
    assert store[("boorulab:e621", "api_host")] == "https://e621.net"
    assert find_credentials("e621").host == "https://e621.net"
    save_credentials("gelbooru", "12345", "file-key-0009", store="file", host=GELBOORU.api.base_url)
    assert 'api_host = "https://gelbooru.com"' in credentials_file().read_text(encoding="utf-8")
    assert find_credentials("gelbooru").host == "https://gelbooru.com"
    # The app stores the site's address with the key, as `auth set` does.
    from boorulab.service import Service

    svc = Service(config_dir=credentials_file().parent)
    try:
        svc.call("account_set", {"site": "danbooru", "login": "someone", "api_key": "app-key-0019"})
    finally:
        svc.close()
    assert find_credentials("danbooru").host == "https://danbooru.donmai.us"


def test_a_key_stored_before_addresses_were_recorded_keeps_its_site(monkeypatch):
    """A built-in site's key from an older file, or the environment, is for the
    built-in's own address; another site's is for whatever address it has."""
    from boorulab.credentials import credentials_file

    path = credentials_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        'format = 1\n\n["e621"]\nlogin = "someone"\napi_key = "old-key-0010"\n\n'
        '["mybooru"]\nlogin = "someone"\napi_key = "old-key-0011"\n',
        encoding="utf-8",
    )
    from boorulab.api.client import key_host

    assert find_credentials("e621").host is None  # as stored: nothing recorded
    assert key_host("e621", find_credentials("e621")) == "https://e621.net"
    assert key_host("mybooru", find_credentials("mybooru")) is None
    monkeypatch.setenv("BOORULAB_DANBOORU_LOGIN", "someone")
    monkeypatch.setenv("BOORULAB_DANBOORU_API_KEY", "env-key-0012")
    assert key_host("danbooru", find_credentials("danbooru")) == "https://danbooru.donmai.us"
    # Credentials given in code go where the caller sends them.
    assert key_host("e621", Credentials("someone", "given-key-0018")) is None


def test_a_site_file_that_moves_a_sites_api_is_not_sent_its_key(monkeypatch, capsys):
    """Someone's e621.json in the sites folder replaces e621: the key stored for e621 is
    not sent to the address it names, wherever the key came from."""
    from boorulab.sites import load_site_folder, register_site, sites_dir

    data = json.loads(E621.to_json())
    data["api"]["base_url"] = "https://elsewhere.example"
    sites_dir().mkdir(parents=True, exist_ok=True)
    (sites_dir() / "e621.json").write_text(json.dumps(data), encoding="utf-8")
    save_credentials("e621", "someone", "stored-key-0013", store="file")
    try:
        assert load_site_folder()[0]["error"] is None
        moved = get_site("e621")
        assert moved.api.base_url == "https://elsewhere.example"
        with pytest.raises(AuthError, match="stored for https://e621.net") as caught:
            ApiClient(moved, find_credentials("e621"))
        assert "stored-key-0013" not in str(caught.value) and "someone" not in str(caught.value)
        monkeypatch.setenv("BOORULAB_E621_LOGIN", "someone")
        monkeypatch.setenv("BOORULAB_E621_API_KEY", "env-key-0014")
        with pytest.raises(AuthError, match="not sent there"):
            ApiClient(moved, find_credentials("e621"))
        # Stored again while the file is in place: for its address, on purpose, and
        # `auth set` says loudly that the site is not the built-in.
        monkeypatch.delenv("BOORULAB_E621_API_KEY")
        from boorulab.__main__ import main

        monkeypatch.setattr("getpass.getpass", lambda prompt="": "meant-key-0015")
        assert main(["auth", "set", "e621", "--login", "someone", "--store", "file"]) == 0
        said = capsys.readouterr().out
        assert "sent to https://elsewhere.example only" in said
        assert "warning: e621 is not the built-in site" in said and "e621.json" in said
        assert ApiClient(moved, find_credentials("e621")).credentials.host == (
            "https://elsewhere.example"
        )
        # The built-in itself refuses that key now, for the same reason.
        with pytest.raises(AuthError, match="not sent there"):
            ApiClient(E621, find_credentials("e621"))
    finally:
        register_site(E621, replace=True)
    # Credentials given in code are the caller's choice of site.
    assert ApiClient(moved, Credentials("someone", "given-key-0016")).credentials is not None


def test_auth_show_says_when_the_key_in_use_is_not_sent(capsys):
    """A key held to another address than the site's API is found, but never sent:
    `auth show` says so beside the place it is found in, and so does its JSON."""
    from boorulab.__main__ import main
    from boorulab.sites import load_site_folder, register_site, sites_dir

    save_credentials("e621", "someone", "stored-key-0020", store="file", host=E621.api.base_url)
    assert main(["auth", "show", "e621"]) == 0
    assert "not sent" not in capsys.readouterr().out
    data = json.loads(E621.to_json())
    data["api"]["base_url"] = "https://elsewhere.example"
    sites_dir().mkdir(parents=True, exist_ok=True)
    (sites_dir() / "e621.json").write_text(json.dumps(data), encoding="utf-8")
    try:
        load_site_folder()
        assert main(["auth", "show", "e621"]) == 0
        shown = capsys.readouterr().out
        assert "using the file" in shown and "not sent" in shown
        assert "stored for https://e621.net" in shown and "https://elsewhere.example" in shown
        assert "stored-key-0020" not in shown
        assert main(["auth", "show", "e621", "--json"]) == 0
        rows = json.loads(capsys.readouterr().out)["e621"]
        used = next(r for r in rows if r["used"])
        assert "stored for https://e621.net" in used["not_sent"]
        assert all(r["not_sent"] == "" for r in rows if not r["used"])
    finally:
        register_site(E621, replace=True)


def test_a_key_address_that_is_not_one_is_said_not_a_crash(capsys):
    """A hand-edited `api_host` that is no whole address: a ConfigError naming the
    site, the file and the value, never a bare ValueError, and never "no address"
    (which would let another site's key go anywhere)."""
    from boorulab.__main__ import main
    from boorulab.api.client import key_host
    from boorulab.credentials import api_host, credentials_file

    path = credentials_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        'format = 1\n\n["e621"]\nlogin = "someone"\napi_key = "hand-key-0021"\n'
        'api_host = "e621.net"\n\n["mybooru"]\nlogin = "someone"\napi_key = "hand-key-0022"\n'
        'api_host = "//mybooru.example"\n',
        encoding="utf-8",
    )
    for site in ("e621", "mybooru"):
        with pytest.raises(ConfigError) as caught:
            key_host(site, find_credentials(site))
        said = str(caught.value)
        assert site in said and str(path) in said and "hand-key" not in said
    assert "'e621.net'" in str(
        pytest.raises(ConfigError, ApiClient, E621, find_credentials("e621")).value
    )
    for not_one in ("e621.net", "", "//e621.net", "ftp://e621.net", "https://"):
        with pytest.raises(ConfigError):
            api_host(not_one)
    with pytest.raises(ConfigError):
        save_credentials("danbooru", "someone", "never-kept-0023", store="file", host="danbooru")
    assert "never-kept-0023" not in path.read_text(encoding="utf-8")
    assert main(["auth", "test", "e621"]) == 2
    assert "'e621.net'" in capsys.readouterr().err
    assert main(["auth", "show", "e621"]) == 0
    shown = capsys.readouterr().out
    assert "not sent" in shown and "'e621.net'" in shown


@pytest.mark.skipif(os.name != "posix", reason="Windows keeps no POSIX mode bits")
def test_the_credentials_file_is_owner_only_from_the_start(tmp_path):
    from boorulab.paths import atomic_write

    path = Path(save_credentials("gelbooru", "12345", "key-0001", store="file"))
    assert path.stat().st_mode & 0o777 == 0o600
    # Created with the mode, not narrowed after: the temporary file is never wider.
    seen = []
    with atomic_write(tmp_path / "x", "w", permissions=0o600) as handle:
        seen.append(os.fstat(handle.fileno()).st_mode & 0o777)
    assert seen == [0o600] and (tmp_path / "x").stat().st_mode & 0o777 == 0o600


def test_the_credentials_file_is_outside_the_workspace_and_cleared(tmp_path):
    from boorulab.credentials import credentials_file

    path = save_credentials("gelbooru", "12345", 'odd"key\\0006', store="file")
    assert Path(path) == credentials_file()
    assert str(tmp_path / "config") in path
    assert find_credentials("gelbooru").api_key == 'odd"key\\0006'
    status = credential_status("gelbooru")
    assert any(r["set"] and r["used"] for r in status)
    assert "0006" not in json.dumps(status)
    assert clear_credentials("gelbooru") == [path]
    assert find_credentials("gelbooru") is None


def test_an_unreadable_credentials_file_is_shown_not_hidden(caplog):
    from boorulab.credentials import credentials_file

    path = credentials_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('[gelbooru]\nlogin = "12345\napi_key = "key-0001"\n', encoding="utf-8")

    with caplog.at_level("WARNING", logger="boorulab.credentials"):
        row = next(r for r in credential_status("gelbooru") if r["source"] == "file")

    assert row["set"] is False
    assert "unreadable" in row["where"] and "cannot read" in caplog.text
    assert "key-0001" not in row["where"] + caplog.text


def test_redaction_removes_every_spelling_of_a_secret():
    redact = Redactor("k3y/with+plus", "user name")
    text = (
        "https://x.invalid/?api_key=k3y%2Fwith%2Bplus&login=user+name "
        "and k3y/with+plus and user%20name"
    )
    cleaned = redact(text)
    for secret in ("k3y", "user name", "user+name", "user%20name"):
        assert secret not in cleaned


# -------------------------------------------------------------- search translation


def test_a_search_is_cut_to_the_term_limit_rarest_first():
    query = Query(require="forest, tree, sky", ratings={"general"}, min_score=10)
    plan = translate(DANBOORU, query)
    assert plan.search == "forest tree rating:g"
    assert any("sky" in c for c in plan.checked_here)
    ranked = translate(DANBOORU, query, counts={"forest": 50, "tree": 900, "sky": 3})
    assert ranked.search == "sky forest rating:g"
    # A logged-in account's own limit replaces the ordinary one.
    roomy = translate(DANBOORU, query, term_limit=6)
    assert roomy.search == "forest tree sky rating:g score:>=10"


def test_each_site_says_a_query_its_own_way():
    query = Query(
        require="forest",
        ratings={"safe"},
        min_date="2020",
        max_date="2021-06",
        exclude="night | rain",
    )
    assert translate(E621, query).search == (
        "forest rating:s -night -rain date:>=2020-01-01 date:<=2021-06-30"
    )
    gel = translate(GELBOORU, Query(require="forest", ratings={"general"}, min_date="2020"))
    assert gel.search == "forest rating:general"
    assert "from 2020" in gel.checked_here
    two = translate(E621, Query(ratings={"safe", "questionable"}))
    assert two.search == "-rating:e"


def test_a_raw_search_over_the_limit_is_refused_before_any_request():
    with pytest.raises(ConfigError, match="allows 2"):
        translate(DANBOORU, None, "forest tree sky")


def test_what_the_site_applied_is_not_checked_again():
    """A search for an old name finds the new one's posts: checking them here for the
    old name would throw every one away."""
    query = Query(require="woods, sky", exclude="cat")
    plan = translate(DANBOORU, query, term_limit=1)
    check = page_filter(DANBOORU, query, plan)
    page = pl.DataFrame(
        {
            "tags": [["forest", "sky"], ["forest"], ["forest", "sky", "cat"]],
            "rating": ["g", "g", "g"],
            "file_ext": ["png"] * 3,
        },
        schema_overrides={"tags": pl.List(pl.String)},
    )
    kept = page.filter(check)
    assert kept["tags"].to_list() == [["forest", "sky"]]


# ------------------------------------------------------------------------ mapping


def test_json_values_become_export_text():
    assert json_text(True) == "t" and json_text(False) == "f"
    assert json_text(3) == "3" and json_text(1.5) == "1.5"
    assert json_text(["a", "b"]) == "a\nb" and json_text(None) is None
    assert get_path({"a": [{"b": 1}]}, "a.0.b") == 1
    assert get_path({"a": {}}, "a.b.c") is None
    assert items_at({"tags": []}, "") == []
    assert items_at({"@attributes": {}}, "post") == []
    # A site that answers in another shape is said, not read as an empty page: e621's
    # search became a bare list, and every live search of it then found nothing.
    with pytest.raises(ConfigError, match="got a list"):
        items_at([{"id": 1}], "posts")


def test_an_error_in_place_of_the_list_is_read_as_one():
    # An empty page says nothing went wrong, with the list or without it.
    assert error_in({"@attributes": {"count": 0}}, "post") is None
    assert error_in({"tags": []}, "") is None and error_in([], "") is None
    # A page of posts is a page, whatever else the object holds.
    assert error_in({"post": [{"id": 1}], "message": "hello"}, "post") is None
    assert error_in({"error": "No request was read"}, "post") == "No request was read"
    assert error_in({"success": False, "reason": "Not now"}, "") == "Not now"
    assert error_in({"error": True, "message": "Not now"}, "post") == "Not now"
    assert error_in({"error": {"code": 7}}, "post") == '{"code": 7}'
    assert error_in({"success": False}, "") == "" and error_in({"error": True}, "post") == ""
    # An XML answer keeps its root's attributes under @attributes.
    assert error_in({"@attributes": {"success": "false", "reason": "Not now"}}, "post") == "Not now"


def test_a_page_maps_columns_tags_and_categories(server):
    from .fake_api import danbooru_post

    posts = make_posts(3)
    posts[1]["hidden"] = True
    page = posts_page([danbooru_post(p) for p in posts], local_site(DANBOORU, "https://x.invalid"))
    assert page.hidden == 1 and page.frame.height == 2
    assert page.categories["painter_b"] == 1 and page.categories["highres"] == 5
    assert page.min_id == posts[0]["id"]
    row = page.frame.row(0, named=True)
    assert row["rating"] == "g" and isinstance(row["tags"], list)


def test_lookups_are_cut_by_count_and_url_length():
    names = [f"tag_{i:03d}" for i in range(50)]
    batches = lookup_batches(names, limit=20, sep=",", max_chars=10_000)
    assert [len(b) for b in batches] == [20, 20, 10]
    short = lookup_batches(names, limit=1000, sep=",", max_chars=80)
    assert all(sum(len(n) + 3 for n in b) <= 80 + 10 for b in short)
    assert sum(short, []) == names


# ------------------------------------------------------------------------ fetching


def test_e621_fetch_writes_an_export_that_builds(server, tmp_path):
    site = sites(server)["e621"]
    report = fetch(
        site,
        tmp_path / "exp",
        query=Query(require="forest"),
        credentials=creds_for(server),
        aliases=True,
        client_options=FAST,
    )
    assert report.posts == 10 and report.stopped == "end"
    assert report.pools == 1 and report.aliases == 2 and report.tag_counts == "site"
    manifest = read_manifest(tmp_path / "exp")
    assert manifest.site == "e621" and manifest.source["kind"] == "api"
    assert manifest.site_posts_estimated and manifest.site_posts == manifest.max_id
    build_from_export(tmp_path / "ws", tmp_path / "exp")
    ws = Workspace(tmp_path / "ws").load_db()
    assert ws.count(Query(require="forest")) == 10
    # Site-wide counts and the site's size, not the slice's.
    assert ws.vocab.post_count_of("forest") == 100
    assert ws.site_post_total() == manifest.max_id
    # Pool 7 lists one post the slice does not hold.
    assert len(ws.pools) == 1
    with pytest.warns(Warning, match="old name"):
        assert ws.count(Query(require="woods")) == 10
    status = ws.db_status()
    assert status.source and status.ready


def test_a_lookup_answering_one_key_with_many_rows_is_read_to_the_end(server, tmp_path):
    """A popular tag has dozens of aliases: 230 names can match more than a page holds.
    Measured on e621 before this was paged: 3,897 aliases found, and not 'woods'."""
    server.aliases += [(100 + i, f"forest_{i}", "forest", "active") for i in range(700)]
    report = fetch(
        sites(server)["e621"],
        tmp_path / "exp",
        query=Query(require="forest"),
        aliases=True,
        pools=False,
        credentials=creds_for(server),
        client_options=FAST,
    )
    assert report.aliases == 702  # trees, woods and the 700
    calls = [q for s, p, q, h in server.requests if p == "/tag_aliases.json"]
    assert len(calls) == 3 and calls[1]["page"].startswith("b")


def test_paging_continues_below_the_lowest_id(server, tmp_path):
    server.posts = make_posts(700)
    site = sites(server)["e621"]
    report = fetch(
        site,
        tmp_path / "exp",
        limit=650,
        credentials=creds_for(server),
        pools=False,
        client_options=FAST,
    )
    pages = [q for s, p, q, h in server.requests if p == "/posts.json"]
    assert report.posts == 650 and report.stopped == "limit"
    assert "page" not in pages[0] and pages[1]["page"].startswith("b")
    ids = pl.read_parquet(tmp_path / "exp" / "posts" / "*.parquet")["id"]
    assert ids.n_unique() == 650 and ids.max() == 1699


@pytest.mark.parametrize("name", ["e621", "danbooru", "gelbooru"])
def test_a_fetch_can_start_from_the_oldest_posts(server, tmp_path, name):
    """Oldest first steps above the highest id seen: page=a<id> on e621 and Danbooru
    (each page answered newest first, as they do), id:>N with sort:id:asc on
    Gelbooru. A limit keeps the oldest posts."""
    server.posts = make_posts(450)
    site = sites(server)[name]
    report = fetch(
        site,
        tmp_path / "exp",
        limit=430,
        order="oldest",
        pools=False,
        credentials=creds_for(server, name),
        tag_counts="local",
        client_options=FAST,
    )
    assert report.posts == 430 and report.stopped == "limit" and report.order == "oldest"
    ids = pl.read_parquet(tmp_path / "exp" / "posts" / "*.parquet")["id"]
    assert ids.min() == 1000 and ids.max() == 1429 and ids.n_unique() == 430
    asked = [
        q
        for s, p, q, h in server.requests
        if s == name and (p.endswith("posts.json") or q.get("s") == "post")
    ]
    if name == "gelbooru":
        assert all("sort:id:asc" in q["tags"] for q in asked) and "id:>" in asked[1]["tags"]
    else:
        assert asked[0]["page"] == "a0" and asked[1]["page"].startswith("a")


@pytest.mark.parametrize("name", ["e621", "danbooru", "gelbooru"])
def test_the_posts_newer_than_one_are_read_upward_from_it(server, tmp_path, name):
    """Newer posts are asked for from the one given upward, whatever the order asked: a
    fetch that stops early has the posts just above it, and none further up without
    those between."""
    server.posts = make_posts(900, start_id=1000)
    report = fetch(
        sites(server)[name],
        tmp_path / "exp",
        newer_than=1099,
        max_requests=2,  # one of them may be spent asking the account its limits
        pools=False,
        credentials=creds_for(server, name),
        tag_counts="local",
        client_options=FAST,
    )
    assert report.stopped == "max requests" and report.order == "oldest"
    assert any("update again for the rest" in note for note in report.notes)
    ids = pl.read_parquet(tmp_path / "exp" / "posts" / "*.parquet")["id"]
    assert ids.min() == 1100 and ids.max() == 1099 + report.posts == 1099 + ids.n_unique()
    asked = [
        q
        for s, p, q, h in server.requests
        if s == name and (p.endswith("posts.json") or q.get("s") == "post")
    ]
    if name == "gelbooru":
        assert "sort:id:asc" in asked[0]["tags"] and "id:>1099" in asked[0]["tags"]
    else:
        assert asked[0]["page"] == "a1099"


def test_a_small_fetch_asks_for_a_small_page(server, tmp_path):
    fetch(
        sites(server)["e621"],
        tmp_path / "exp",
        limit=5,
        pools=False,
        credentials=creds_for(server),
        client_options=FAST,
    )
    first = next(q for s, p, q, h in server.requests if p == "/posts.json")
    assert first["limit"] == "5"


def test_danbooru_fetch_uses_the_account(server, tmp_path):
    site = sites(server)["danbooru"]
    server.posts[0]["hidden"] = True  # a forest post, general-rated
    query = Query(require="forest, tree, highres", ratings={"general"})
    report = fetch(
        site, tmp_path / "exp", query=query, credentials=creds_for(server), client_options=FAST
    )
    searches = [q["tags"] for s, p, q, h in server.requests if p == "/d/posts.json"]
    # Two tags sent (the account's limit, from its profile), the third checked here.
    assert all(len([t for t in s.split() if not t.startswith("rating:")]) <= 2 for s in searches)
    assert any("highres" in c for c in report.checked_here)
    agents = {h["User-Agent"] for s, p, q, h in server.requests if s == "danbooru"}
    assert any(f"user #{server.user_id}" in a for a in agents)
    assert report.hidden == 1
    assert read_manifest(tmp_path / "exp").site_posts == 5000
    build_from_export(tmp_path / "ws", tmp_path / "exp")
    ws = Workspace(tmp_path / "ws").load_db()
    assert ws.count(query) == report.posts


def test_danbooru_refuses_a_long_search(server, tmp_path):
    site = sites(server)["danbooru"]
    server.term_limit = 1
    with pytest.raises(SearchTooLongError, match="more than 1"):
        fetch(site, tmp_path / "exp", search="forest tree", anonymous=True, client_options=FAST)


def test_gelbooru_needs_an_account_before_any_request(server, tmp_path):
    with pytest.raises(AuthError, match="auth set gelbooru"):
        fetch(sites(server)["gelbooru"], tmp_path / "exp", search="forest")
    assert server.requests == []


def test_gelbooru_fetch_reads_its_shapes(server, tmp_path):
    site = sites(server)["gelbooru"]
    report = fetch(
        site,
        tmp_path / "exp",
        query=Query(require="sky"),
        credentials=creds_for(server, "gelbooru"),
        client_options=FAST,
    )
    assert report.posts == 10
    calls = [q for s, p, q, h in server.requests if s == "gelbooru"]
    assert all(q["user_id"] == str(server.user_id) for q in calls)
    pages = [q["tags"] for q in calls if q.get("s") == "post" and q.get("limit") != "0"]
    assert any("id:<" in t for t in pages[1:])
    build_from_export(tmp_path / "ws", tmp_path / "exp")
    ws = Workspace(tmp_path / "ws").load_db()
    # The apostrophe arrives HTML-escaped in both the posts and the tag lookup.
    assert ws.vocab.post_count_of("farmer's_market") == 50
    assert ws.vocab.category_of("painter_a") == 1
    frame = ws.scan().collect()
    assert frame["parent_id"].null_count() == frame.height
    assert frame["created_at"].null_count() == 0
    assert set(frame["rating"].unique().to_list()) <= {"g", "s", "q", "e"}


def test_safebooru_needs_no_account_and_keeps_where_each_file_is(server, tmp_path):
    from boorulab.download.urls import CdnLayout, post_urls

    site = sites(server)["safebooru"]
    report = fetch(site, tmp_path / "exp", query=Query(require="sky"), client_options=FAST)
    assert report.posts == 10
    calls = [q for s, p, q, h in server.requests if s == "safebooru"]
    assert not any("api_key" in q or "user_id" in q for q in calls)
    # The total comes from the XML answer: the one request without json=1.
    assert any(q.get("limit") == "0" and "json" not in q for q in calls)
    assert report.site_posts == len(server.posts)  # the site's whole total, from the XML
    pages = [q["tags"] for q in calls if q.get("s") == "post" and q.get("limit") != "0"]
    assert any("id:<" in t for t in pages[1:]) or len(pages) == 1
    build_from_export(tmp_path / "ws", tmp_path / "exp")
    ws = Workspace(tmp_path / "ws").load_db()
    assert ws.site.name == "safebooru"
    frame = ws.scan().collect()
    assert frame.height == 10 and frame["file_path"].null_count() == 0
    assert set(frame["rating"].unique().to_list()) <= {"g", "s", "q"}
    assert frame["score"].null_count() == frame.height
    # The address is the site's, not one built from the md5.
    by_id = {p["id"]: p for p in server.posts}
    want = [
        "https://safebooru.org/images/{0}/{1}.".format(*safebooru_file(by_id[i])) + by_id[i]["ext"]
        for i in frame["id"].to_list()
    ]
    assert post_urls(frame, CdnLayout(), site=ws.site).to_list() == want
    thumbs = post_urls(frame, CdnLayout(variant="preview"), site=ws.site).to_list()
    assert all("/thumbnails/" in u and "/thumbnail_" in u and u.endswith(".jpg") for u in thumbs)
    assert ws.count(Query(ratings={"general"})) == frame.filter(pl.col("rating") == "g").height


def test_a_site_that_takes_no_key_is_never_sent_one(server, tmp_path):
    from boorulab.service import Service, ServiceError

    site = sites(server)["safebooru"]
    assert not site.api.keys and SAFEBOORU.api.describe()["keys"] is False
    fetch(
        site,
        tmp_path / "exp",
        search="sky",
        credentials=Credentials("someone", "k" * 24),
        client_options=FAST,
    )
    for _site, _path, q, headers in server.requests:
        assert "Authorization" not in headers and "api_key" not in q and "login" not in q
    svc = Service({}, config_dir=tmp_path / "config")
    try:
        with pytest.raises(ServiceError) as refused:
            svc.call("account_set", {"site": "safebooru", "login": "x", "api_key": "y" * 24})
        assert "takes no key" in refused.value.payload["message"]
        row = next(r for r in svc.call("sites") if r["name"] == "safebooru")
        assert row["keys"] is False and row["requires_auth"] is False
    finally:
        svc.close()
    with pytest.raises(ValueError, match="must take keys"):
        SAFEBOORU.api.model_validate({**SAFEBOORU.api.model_dump(), "requires_auth": True})


def test_a_search_that_finds_nothing_is_an_empty_page(server, tmp_path):
    report = fetch(
        sites(server)["safebooru"],
        tmp_path / "exp",
        query=Query(require="no_such_tag"),
        client_options=FAST,
    )
    assert report.posts == 0


def test_an_empty_answer_is_no_posts_only_where_the_site_says_so():
    """Safebooru answers a search that found nothing with no body; anywhere else an
    empty answer is a fault, and a fetch must not end quietly as if the site were done."""
    assert ApiClient(SAFEBOORU)._decode(b"", "application/json", "/index.php", 200) == []
    with pytest.raises(ApiError, match="something other than JSON"):
        ApiClient(E621)._decode(b"  ", "application/json", "/posts.json", 200)


def test_xml_is_read_as_data_and_never_with_a_doctype():
    from boorulab.api.client import xml_answer

    answer = xml_answer('<?xml version="1.0"?><posts count="7" offset="0"><post id="1"/></posts>')
    assert answer == {"@attributes": {"count": "7", "offset": "0"}, "post": [{"id": "1"}]}
    bomb = '<?xml version="1.0"?><!DOCTYPE p [<!ENTITY a "aaaa">]><posts count="&a;"/>'
    assert xml_answer(bomb) is None
    assert xml_answer("<posts><unclosed></posts>") is None
    with pytest.raises(ApiError):
        ApiClient(SAFEBOORU)._decode(bomb.encode(), "text/xml", "/index.php", 200)


@pytest.mark.parametrize(
    "file_url",
    [
        "https://safebooru.org/images/4444/../../index.php?x=1.jpg",
        "https://safebooru.org/images/4444/a b.jpg",
        "https://safebooru.org/images/abc/def.jpg",
        "https://safebooru.org/thumbnails/4444/x.jpg",
    ],
)
def test_a_file_url_of_another_shape_gives_no_file_path(file_url):
    """What is read into file_path goes into the file's address: only a numbered
    folder and a plain name are taken, and anything else leaves the post without one."""
    post = {
        "id": 1,
        "hash": "a" * 32,
        "image": "x.jpg",
        "rating": "general",
        "tags": "a",
        "file_url": file_url,
        "score": None,
        "width": 1,
        "height": 1,
        "parent_id": 0,
    }
    frame = posts_page([post], SAFEBOORU).frame
    assert frame["file_path"].to_list() == [None]


def test_a_site_added_as_a_file_is_used_like_a_built_in_one(server, tmp_path):
    """Adding a site is a file in the sites folder: Safebooru's profile, renamed and
    pointed at the fake server, works with no code."""
    from boorulab.sites import SITES, load_site_folder

    data = json.loads(local_site(SAFEBOORU, server.base + "/sb").to_json())
    data.update(name="mybooru", title="My Booru")
    folder = tmp_path / "config" / "sites"
    folder.mkdir(parents=True)
    (folder / "mybooru.json").write_text(json.dumps(data), encoding="utf-8")
    try:
        load_site_folder(folder)
        report = fetch(get_site("mybooru"), tmp_path / "exp", search="cat", client_options=FAST)
        assert report.posts == 5
        build_from_export(tmp_path / "ws", tmp_path / "exp")
        ws = Workspace(tmp_path / "ws").load_db()
        assert ws.site.name == "mybooru" and ws.total_posts() == 5
    finally:
        SITES.discard("mybooru")


def test_local_tag_counts_cost_no_lookups(server, tmp_path):
    report = fetch(
        sites(server)["e621"],
        tmp_path / "exp",
        query=Query(require="cat"),
        tag_counts="local",
        pools=False,
        credentials=creds_for(server),
        client_options=FAST,
    )
    assert not any(p == "/tags.json" for s, p, q, h in server.requests)
    manifest = read_manifest(tmp_path / "exp")
    assert manifest.tag_counts == "local" and manifest.site_posts is None
    tags = pl.read_parquet(tmp_path / "exp" / "tags.parquet")
    assert tags.filter(pl.col("name") == "cat")["post_count"][0] == report.posts


def test_the_site_rate_is_a_ceiling(server):
    with pytest.raises(ConfigError, match="at most 10"):
        ApiClient(sites(server)["e621"], rate=20)


def test_busy_answers_are_waited_out(server, tmp_path):
    server.fail_next = [503, 429]
    server.retry_after = "0"
    reporter = CollectingReporter()
    report = fetch(
        sites(server)["e621"],
        tmp_path / "exp",
        limit=3,
        pools=False,
        credentials=creds_for(server),
        reporter=reporter,
        client_options=FAST,
    )
    assert report.posts == 3
    assert any("waiting" in getattr(e, "message", "") for e in reporter.events)


def test_a_web_page_where_json_was_expected_is_an_error(server, tmp_path):
    site = sites(server)["gelbooru"]
    client_site = site.replace(
        api={
            **site.api.model_dump(),
            "posts": {**site.api.posts.model_dump(), "path": "/g/index.php?page=dapi&s=odd"},
        }
    )
    with pytest.raises(ApiError, match="web page"):
        fetch(
            client_site,
            tmp_path / "exp",
            credentials=creds_for(server, "gelbooru"),
            client_options=FAST,
        )


def test_an_error_answered_as_a_success_is_an_error_not_an_empty_page(server, tmp_path):
    """A site may say an error with a 200 and no list. That read as "the search found
    no posts"; it is now what the site said, with the key taken out of it."""
    said = {"error": f"No request was read (api_key={server.api_key})"}
    for name, answer, expected in (
        ("gelbooru", said, "answered with an error: No request was read"),
        ("e621", {"success": False, "reason": "Not now"}, "answered with an error: Not now"),
        ("e621", {"success": False}, "without saying why"),
    ):
        server.answer_next = [answer]
        with pytest.raises(ApiError, match=expected) as caught:
            fetch(
                sites(server)[name],
                tmp_path / name,
                credentials=creds_for(server, name),
                client_options=FAST,
            )
        assert caught.value.status == 200 and caught.value.site == name
        assert server.api_key not in str(caught.value)
        assert not list((tmp_path / name).glob("posts/*.parquet"))


# ------------------------------------------------------- a site asked another way


def test_a_site_listed_on_web_pages_is_fetched_through_its_hook(server, tmp_path):
    """No API that searches: a web page lists the posts and a POST looks them up. The
    profile says the rest, and paging, mapping and the build are the library's."""
    site = web_site(server.base)
    assert site.hooks() == ["api_request"]
    report = fetch(site, tmp_path / "exp", client_options=FAST)
    assert report.posts == len(server.posts) == 30 and report.stopped == "end"
    # Three pages of ten, each a page read and a lookup, and the empty page that ends it.
    asked = list(zip(server.methods, (path for s, path, q, h in server.requests), strict=True))
    assert asked == [("GET", "/web/list"), ("POST", "/web/lookup")] * 3 + [("GET", "/web/list")]
    assert [len(body["ids"]) for body in server.posted] == [10, 10, 10]
    assert [q.get("page") for s, path, q, h in server.requests if path == "/web/list"] == [
        None,
        "b1020",
        "b1010",
        "b1000",
    ]
    from boorulab.sites import SITES, register_site

    register_site(site)  # as its module would: the database names its site
    try:
        build_from_export(tmp_path / "ws", tmp_path / "exp")
        ws = Workspace(tmp_path / "ws").load_db()
        assert ws.site.name == "webbooru" and ws.count(Query()) == 30
        cats = sum("cat" in p["tags"] for p in server.posts)
        assert ws.count(Query(require="cat")) == cats
    finally:
        SITES.discard("webbooru")

    # A search is the site's: the page lists only what matched.
    found = fetch(site, tmp_path / "cats", query=Query(require="cat"), client_options=FAST)
    assert found.posts == cats


def test_a_hooks_requests_count_towards_the_fetchs_limit(server, tmp_path):
    report = fetch(web_site(server.base), tmp_path / "exp", max_requests=3, client_options=FAST)
    # A page is two requests here: the second page takes the count past three.
    assert report.stopped == "max requests" and report.posts == 20
    assert len(server.requests) == 4


def test_a_live_search_goes_through_the_hook_too(server):
    import asyncio

    from boorulab.api.live import live_page_async

    page = asyncio.run(
        live_page_async(web_site(server.base), search="forest", size=4, client_options=FAST)
    )
    assert page.posts.height == 4
    assert all("forest" in tags for tags in page.posts["tags"].to_list())
    assert server.posted and server.requests[0][2]["tags"] == "forest"


def test_what_a_hook_returns_is_read_as_any_answer_is(server, tmp_path):
    async def unasked(client, endpoint, params):
        return await client.request(endpoint.path)  # a GET: the stand-in reads no request

    with pytest.raises(ApiError, match="answered with an error: No request was read"):
        fetch(web_site(server.base, unasked), tmp_path / "a", client_options=FAST)

    async def bare(client, endpoint, params):
        return [{"id": 1}]  # a list, where the profile says an object holds it

    with pytest.raises(ApiError, match="unexpected response"):
        fetch(web_site(server.base, bare), tmp_path / "b", client_options=FAST)


def test_a_hook_that_fails_is_named_as_the_sites_own_code(server, tmp_path):
    async def broken(client, endpoint, params):
        return {"posts": [params["no such parameter"]]}

    with pytest.raises(ApiError, match=r"webbooru's own code \(api_request\) failed") as caught:
        fetch(web_site(server.base, broken), tmp_path / "exp", client_options=FAST)
    assert "KeyError" in str(caught.value) and caught.value.site == "webbooru"
    assert not server.requests


def test_a_site_with_the_hook_is_code_and_needs_an_api(server):
    site = web_site(server.base)
    with pytest.raises(ConfigError, match="api_request") as caught:
        site.to_json()
    assert caught.value.field_path == ("api_request",)
    assert site.replace(title="Another").api_request is site.api_request
    assert "api_request" not in Site.model_json_schema()["properties"]
    with pytest.raises(ValueError, match="declares none"):
        E621.replace(api=None, api_request=site.api_request)


def test_the_clients_request_keeps_the_key_to_the_apis_own_host(server):
    """A hook may read the site's pages on another host than its API. The login and key
    go to the API's host only, as a header or in the address."""
    import asyncio

    async def ask(site, creds, other):
        async with ApiClient(site, creds, **FAST) as client:
            await client.request(other.base + "/web/list", text=True)
            await client.request(site.api.base_url + "/web/list", text=True)
            with pytest.raises(ConfigError, match="https"):
                await client.request("http://pages.example/list", text=True)
            with pytest.raises(ConfigError, match="GET, or with POST"):
                await client.request("/web/list", method="DELETE")
            with pytest.raises(ConfigError, match="GET, or with POST"):
                await client.request("/web/list", body={"ids": [1]})
            return client.requests

    with ApiServer(FakeApi()) as other:
        assert asyncio.run(ask(sites(server)["e621"], creds_for(server), other)) == 2
        (elsewhere,) = other.requests
        assert "Authorization" not in elsewhere[3] and "boorulab/" in elsewhere[3]["User-Agent"]
        assert "Authorization" in server.requests[-1][3]

        gelbooru = sites(server)["gelbooru"]
        asyncio.run(ask(gelbooru, creds_for(server, "gelbooru"), other))
        assert "api_key" not in other.requests[-1][2]
        assert server.requests[-1][2]["api_key"] == server.api_key


def _paged_by_a_term_alone(server) -> Site:
    """A site paged by an ``id:`` search term whose profile names no term that orders
    its list oldest first: asked for the posts above an id, it answers with its newest."""
    site = sites(server)["gelbooru"]
    api = site.api.model_dump()
    api["posts"]["paging"]["ascending"] = ""
    return site.replace(api=api)


def test_a_profile_says_whether_its_site_lists_upward(server):
    """Upward from an id: by the paging parameter, or by a term that orders the list so."""
    from boorulab.sites.api import Paging

    for site in (E621, DANBOORU, GELBOORU, SAFEBOORU):
        assert site.api_spec().posts.paging.upward, site.name
    assert not _paged_by_a_term_alone(server).api_spec().posts.paging.upward
    assert not Paging(kind="cursor", param="offset", next="next").upward


def test_a_site_that_cannot_list_upward_is_brought_up_to_date_newest_first(server, tmp_path):
    """Read upward, such a site would answer with its newest page, and the posts between
    that page and those held would never be asked for. It is read from its newest post
    down to the newest held, as any fetch of it is."""
    site = _paged_by_a_term_alone(server)
    creds = creds_for(server, "gelbooru")
    server.posts = make_posts(50, start_id=1000)
    fetch(site, tmp_path / "exp", credentials=creds, tag_counts="local", client_options=FAST)
    server.posts += make_posts(300, start_id=5000)

    report = sync(tmp_path / "exp", site=site, credentials=creds, client_options=FAST)
    assert report.posts == 300 and report.stopped == "end" and report.order == "newest"
    ids = pl.read_parquet(tmp_path / "exp" / "posts" / "*.parquet")["id"]
    assert ids.n_unique() == 350 and ids.filter(ids >= 5000).min() == 5000
    asked = [
        q["tags"] for s, p, q, h in server.requests if s == "gelbooru" and q.get("s") == "post"
    ]
    assert not any("id:>" in tags for tags in asked[-4:])
    again = sync(tmp_path / "exp", site=site, credentials=creds, client_options=FAST)
    assert again.posts == 0 and again.stopped == "end"

    # Stopped at the limit, it has the newest pages and not what lies between them and
    # the posts held: it says so, and does not say that updating again brings the rest.
    cut = fetch(
        site,
        tmp_path / "cut",
        newer_than=1049,
        max_requests=2,
        pools=False,
        credentials=creds,
        tag_counts="local",
        client_options=FAST,
    )
    assert cut.stopped == "max requests" and cut.order == "newest" and 0 < cut.posts < 300
    note = " ".join(cut.notes)
    assert "before reaching the posts held" in note and "update again for the rest" not in note


def test_oldest_first_is_refused_where_a_site_cannot_list_upward(server, tmp_path):
    """Asked oldest first, such a site would give its newest page and stop there."""
    import asyncio

    from boorulab.api.live import live_page_async

    site = _paged_by_a_term_alone(server)
    creds = creds_for(server, "gelbooru")
    with pytest.raises(ConfigError, match="oldest first") as refused:
        fetch(site, tmp_path / "exp", order="oldest", credentials=creds, client_options=FAST)
    assert "ascending" in str(refused.value) and refused.value.field_path == ("order",)
    assert not (tmp_path / "exp" / "manifest.json").exists()
    with pytest.raises(ConfigError, match="oldest first"):
        asyncio.run(live_page_async(site, order="oldest", credentials=creds, client_options=FAST))


def _each_kind_of_paging(server) -> dict[str, tuple[Site, Credentials | None]]:
    """A stand-in site of every kind of paging a profile can declare."""
    from boorulab.sites.api import Paging

    named = sites(server)
    own = Paging(kind="cursor", param="offset", next="next", more="more")
    return {
        "parameter (e621)": (named["e621"], creds_for(server)),
        "parameter (danbooru)": (named["danbooru"], creds_for(server, "danbooru")),
        "term, with ascending": (named["gelbooru"], creds_for(server, "gelbooru")),
        "term alone": (_paged_by_a_term_alone(server), creds_for(server, "gelbooru")),
        "own cursor": (web_site(server.base, web_request_by_offset, own), None),
    }


@pytest.mark.parametrize(
    "kind",
    [
        "parameter (e621)",
        "parameter (danbooru)",
        "term, with ascending",
        "term alone",
        "own cursor",
    ],
)
@pytest.mark.parametrize("budget", [None, 2], ids=["to the end", "stopped at the limit"])
def test_bringing_up_to_date_holds_for_every_kind_of_paging(server, tmp_path, kind, budget):
    """However a site pages: what is brought up to date either has every newer post, or
    has them from the posts held upward with no gap and gets the rest next time, or says
    that posts may have been passed over. It never ends as done with posts missing and
    nothing said. Each way of failing this was found on one kind of site while another
    was being mended; they are tried together."""
    site, creds = _each_kind_of_paging(server)[kind]
    server.posts = make_posts(50, start_id=1000)
    export = tmp_path / "exp"
    options = {"site": site, "credentials": creds, "client_options": FAST}
    fetch(site, export, credentials=creds, tag_counts="local", pools=False, client_options=FAST)
    # Pages of 10 on the site paged its own way: fewer posts, so that a run with no
    # limit of its own reaches the end within the default one.
    count = 100 if kind == "own cursor" else 1000
    server.posts += make_posts(count, start_id=5000)
    new = list(range(5000, 5000 + count))

    def held() -> list[int]:
        ids = pl.read_parquet(export / "posts" / "*.parquet")["id"]
        assert ids.n_unique() == ids.len(), "a post is held twice"
        return sorted(ids.filter(ids >= 5000).to_list())

    first = sync(export, max_requests=budget, **options)
    if first.stopped == "end":
        assert held() == new
    else:
        assert budget is not None and first.stopped == "max requests"
        said = " ".join(first.notes)
        if first.order == "oldest":
            # Upward from the posts held: a run with no gap, and the rest comes next time.
            assert held() and held() == new[: len(held())]
            assert "update again for the rest" in said
            second = sync(export, **options)
            assert second.stopped == "end" and held() == new
        else:
            # Not read upward: what was not reached is not come back for, and it says so.
            assert "does not go back for them" in said
            assert "update again for the rest" not in said
            assert sync(export, **options).stopped == "end"
    done = sync(export, **options)
    assert done.posts == 0 and done.stopped == "end"


def test_a_site_paged_by_its_own_cursor_is_read_to_the_end(server, tmp_path):
    """A site that pages by an offset, in an order that is not its ids': the answer says
    where the next page starts. Continuing below the lowest id would end at the first
    page that brought none lower."""
    from boorulab.api.live import live_page_async
    from boorulab.sites.api import Paging

    own = Paging(kind="cursor", param="offset", next="next", more="more")
    site = web_site(server.base, web_request_by_offset, own)
    report = fetch(site, tmp_path / "exp", client_options=FAST)
    # Three full pages, and the empty one that ends it.
    assert report.posts == 30 and report.pages == 4 and report.stopped == "end"
    offsets = [q.get("offset") for s, path, q, h in server.requests if path == "/web/list"]
    assert offsets == ["0", "10", "20", "30"]
    listed = pl.read_parquet(tmp_path / "exp" / "posts" / "*.parquet")["id"].to_list()
    by_md5 = [p["id"] for p in sorted(server.posts, key=lambda p: p["md5"])]
    assert listed == by_md5 and listed != sorted(listed, reverse=True)  # the site's order

    # A limit keeps the site's first posts, and a top-up reads on past posts it holds.
    assert fetch(site, tmp_path / "few", limit=12, client_options=FAST).posts == 12
    newer = fetch(site, tmp_path / "new", newer_than=1014, client_options=FAST)
    assert newer.posts == 15 and newer.stopped == "end"
    # Stopped at the limit, it has read part of the site's own order: posts newer than
    # those held may lie further on, and nothing promises the next update finds them.
    cut = fetch(site, tmp_path / "cut", newer_than=1014, max_requests=1, client_options=FAST)
    assert cut.stopped == "max requests" and cut.order == "newest"
    note = " ".join(cut.notes)
    assert "order of its own" in note and "update again for the rest" not in note

    import asyncio

    async def live():
        first = await live_page_async(site, size=10, client_options=FAST)
        second = await live_page_async(site, size=10, cursor=first.cursor, client_options=FAST)
        return first, second

    first, second = asyncio.run(live())
    assert first.cursor == "10" and second.cursor == "20"
    assert first.posts["id"].to_list() + second.posts["id"].to_list() == by_md5[:20]

    with pytest.raises(ConfigError, match="no oldest first"):
        fetch(site, tmp_path / "old", order="oldest", client_options=FAST)
    with pytest.raises(ValueError, match="needs next"):
        Paging(kind="cursor", param="offset")
    with pytest.raises(ValueError, match="needs next"):
        Paging(next="next")


def test_a_file_whose_address_the_site_gives_is_asked_for_as_it_is_saved(server, tmp_path):
    """A site with no address to build: each file's is asked for with a token and works
    once, by a name for the post that no column holds, and no hash is published. The
    name, a title and an author are kept in an extra table read from the fetch's posts."""
    from boorulab.download import download
    from boorulab.sites import SITES, register_site
    from boorulab.sites.tables import EXTRA_TABLES, register_extra_table

    site = web_site(server.base, file_address=web_file_address)
    register_site(site, replace=True)
    register_extra_table("webbooru", "post_info", WEB_POST_INFO)
    try:
        report = fetch(site, tmp_path / "exp", query=Query(require="sky"), client_options=FAST)
        assert report.posts == 10 and report.extra == {"post_info": 10}
        build_from_export(tmp_path / "ws", tmp_path / "exp")
        ws = Workspace(tmp_path / "ws").load_db()
        info = ws.table("post_info").sort("id")
        posts = ws.collect(Query())
        assert info["id"].to_list() == sorted(posts.df["id"].to_list())
        assert info["title"][0] == f"Picture {info['id'][0]}"
        assert set(info["author"].to_list()) <= {"painter_a", "painter_b"}

        # A top-up adds the new posts' rows to those held.
        server.posts.extend(make_posts(6, start_id=2000))
        more = sync(tmp_path / "exp", client_options=FAST)
        assert more.extra == {"post_info": 10 + more.posts} and more.posts == 2
        server.posts[:] = server.posts[:30]

        del server.requests[:]
        saved = download(posts, tmp_path / "files")
        assert saved.ok.height == 10 and saved.failed.is_empty(), saved.failed.to_dicts()
        asked = [(p, q, h) for s, p, q, h in server.requests if p == "/web/address"]
        assert len(asked) == 10 and {q["key"] for p, q, h in asked} == set(info["key"].to_list())
        assert all(h["Authorization"].startswith("Bearer ") for p, q, h in asked)
        assert sum(p == "/web/token" for s, p, q, h in server.requests) == 1
        for path in saved.ok["path"].to_list():
            assert Path(path).read_bytes().startswith(b"web-original-")

        # A second save asks the site nothing: every file is there.
        del server.requests[:]
        again = download(posts, tmp_path / "files")
        assert len(again.ids("skipped")) == 10 and not server.requests

        # Another variant is asked for by its name; the thumbnail cache goes the same way.
        thumbs = ws.fetch_thumbnails(posts.df.head(2), tmp_path / "thumbs")
        assert thumbs.ok.height == 2
        assert [q.get("size") for s, p, q, h in server.requests if p == "/web/address"] == [
            "small",
            "small",
        ]

        # The hook's own failure, and an address that is no web address, are that post's.
        async def broken(client, ask):
            raise KeyError("src")

        async def not_a_link(client, ask):
            return "file:///etc/hosts"

        for hook, said in ((broken, "file_address) failed"), (not_a_link, "no web address")):
            other = web_site(server.base, file_address=hook)
            failed = download(posts.df.head(1), tmp_path / said[:4], vocab=other)
            assert failed.ok.is_empty() and said in failed.failed["reason"][0]
    finally:
        SITES.discard("webbooru")
        EXTRA_TABLES.discard("post_info", "webbooru")

    with pytest.raises(ValueError, match="names columns the table does not have"):
        register_extra_table(
            "webbooru", "t", {"columns": {"a": {"sources": ["a"]}}, "posts": {"b": "b"}}
        )


def test_a_hook_can_ask_for_a_token_and_send_it(server):
    """An API that takes a token: asked for with a form and the login and key, then
    sent as a header in their place, and kept out of messages as they are."""
    import asyncio

    async def ask(site, creds):
        async with ApiClient(site, creds, **FAST) as client:
            answer = await client.request(
                site.api.base_url + "/web/token",
                method="POST",
                form={"grant_type": "client_credentials"},
            )
            token = answer["access_token"]
            client.keep_secret(token)
            bearer = {"Authorization": f"Bearer {token}", "User-Agent": "someone else"}
            await client.request("/web/list", headers=bearer, text=True)
            with pytest.raises(ConfigError, match="GET, or with POST"):
                await client.request("/web/list", method="POST", body={}, form={})
            with pytest.raises(ConfigError, match="GET, or with POST"):
                await client.request("/web/list", form={"a": "b"})
            return token, client.redact(f"refused {token} for {creds.api_key}")

    token, message = asyncio.run(ask(sites(server)["e621"], creds_for(server)))
    asked_token, asked_list = server.requests[-2][3], server.requests[-1][3]
    assert server.posted == [{"grant_type": "client_credentials"}]
    assert asked_token["Authorization"].startswith("Basic ")
    assert asked_list["Authorization"] == f"Bearer {token}"
    assert asked_list["User-Agent"].startswith("boorulab/")
    assert message == "refused <redacted> for <redacted>"

    # A site that takes its key in the address: a token stands in for that too.
    gelbooru = sites(server)["gelbooru"]

    async def with_token():
        async with ApiClient(gelbooru, creds_for(server, "gelbooru"), **FAST) as client:
            await client.request(
                server.base + "/web/list", headers={"authorization": "Bearer t"}, text=True
            )

    asyncio.run(with_token())
    assert "api_key" not in server.requests[-1][2]


def test_a_site_module_with_the_hook_runs_from_the_command_line(server, tmp_path):
    """What a user does: a module in a file, named for every command, then a fetch
    that builds a database of it."""
    import subprocess
    import sys

    module = tmp_path / "webbooru.py"
    module.write_text(
        "from boorulab.sites import register_site\n"
        "from tests.fake_api import web_site\n"
        f"register_site(web_site({server.base!r}), replace=True)\n",
        encoding="utf-8",
    )
    root = Path(__file__).resolve().parent.parent

    def run(*args):
        return subprocess.run(  # noqa: S603 -- this interpreter, on this repository
            [sys.executable, "-m", "boorulab", *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=root,
            env={
                **os.environ,
                "POLARS_MAX_THREADS": "2",
                "BOORULAB_CONFIG_DIR": str(tmp_path / "config"),
                "BOORULAB_SITE_MODULES": str(module),
            },
            timeout=120,
        )

    shown = run("site", "webbooru")
    assert shown.returncode == 0, shown.stderr
    assert "hooks: api_request" in shown.stdout
    fetched = run(
        "api", "fetch", "--site", "webbooru", "--require", "forest", "--root", str(tmp_path / "ws")
    )
    assert fetched.returncode == 0, fetched.stderr
    forests = sum("forest" in p["tags"] for p in server.posts)
    assert server.posted and sum(len(body["ids"]) for body in server.posted) == forests
    from boorulab.sites import SITES, register_site

    register_site(web_site(server.base))
    try:
        ws = Workspace(tmp_path / "ws").load_db()
        assert ws.site.name == "webbooru" and ws.count(Query()) == forests
    finally:
        SITES.discard("webbooru")


def test_a_wrong_key_is_named_without_being_shown(server, tmp_path):
    wrong = Credentials(server.login, "wrong-key-9999")
    with pytest.raises(AuthError) as caught:
        fetch(sites(server)["e621"], tmp_path / "exp", credentials=wrong, client_options=FAST)
    assert "refused the login" in str(caught.value)
    assert "wrong-key-9999" not in str(caught.value)


def test_no_secret_reaches_anything_written(server, tmp_path):
    """Gelbooru's key travels in the URL; nothing the library keeps may hold it."""
    reporter = CollectingReporter()
    creds = creds_for(server, "gelbooru")
    fetch(
        sites(server)["gelbooru"],
        tmp_path / "exp",
        query=Query(require="sky"),
        credentials=creds,
        reporter=reporter,
        client_options=FAST,
    )
    build_from_export(tmp_path / "ws", tmp_path / "exp")
    written = [p for p in tmp_path.rglob("*") if p.is_file()]
    for path in written:
        data = path.read_bytes()
        assert server.api_key.encode() not in data, path
    events = repr(reporter.events)
    assert server.api_key not in events
    # And a failure's message, which names the request, is scrubbed too.
    server.fail_next = [500] * 10
    with pytest.raises(ApiError) as caught:
        fetch(
            sites(server)["gelbooru"],
            tmp_path / "exp2",
            credentials=creds,
            client_options={**FAST, "max_retries": 1},
        )
    assert server.api_key not in str(caught.value)


def test_sync_adds_only_what_is_new(server, tmp_path):
    site = sites(server)["e621"]
    fetch(
        site,
        tmp_path / "exp",
        query=Query(require="forest"),
        credentials=creds_for(server),
        client_options=FAST,
    )
    before = read_manifest(tmp_path / "exp")
    server.posts += make_posts(12, start_id=5000)
    report = sync(tmp_path / "exp", site=site, credentials=creds_for(server), client_options=FAST)
    after = read_manifest(tmp_path / "exp")
    assert report.posts == 4 and report.stopped == "end" and report.order == "oldest"
    assert after.rows("posts") == before.rows("posts") + 4
    assert after.max_id > before.max_id
    build_from_export(tmp_path / "ws", tmp_path / "exp")
    assert Workspace(tmp_path / "ws").load_db().total_posts() == after.rows("posts")


def test_an_export_without_a_manifest_is_refused(tmp_path):
    from boorulab.errors import MalformedExportError

    (tmp_path / "exp" / "posts").mkdir(parents=True)
    with pytest.raises(MalformedExportError, match="did not finish"):
        build_from_export(tmp_path / "ws", tmp_path / "exp")


# ---------------------------------------------------------------------------- CLI


@pytest.fixture
def testbooru(server):
    """A registered site named testbooru, reached at the fake server's e621 routes."""
    from boorulab.sites import SITES, register_site

    site = local_site(E621, server.base).replace(name="testbooru", title="Testbooru")
    register_site(site, replace=True)
    yield site
    SITES.discard("testbooru")


def test_cli_fetch_builds_a_database(server, testbooru, tmp_path, monkeypatch, capsys):
    from boorulab.__main__ import main

    monkeypatch.setenv("BOORULAB_TESTBOORU_LOGIN", server.login)
    monkeypatch.setenv("BOORULAB_TESTBOORU_API_KEY", server.api_key)
    code = main(
        [
            "api",
            "fetch",
            "--site",
            "testbooru",
            "--root",
            str(tmp_path / "ws"),
            "--require",
            "river",
            "--limit",
            "4",
            "--plain",
        ]
    )
    out = capsys.readouterr()
    assert code == 0, out.err
    assert "4 posts from testbooru" in out.out
    assert server.api_key not in out.out + out.err
    ws = Workspace(tmp_path / "ws").load_db()
    assert ws.total_posts() == 4 and ws.site.name == "testbooru"


def _fetched_by_the_command(server, tmp_path, monkeypatch) -> tuple[Path, Path]:
    """A database fetched and built by the command: ``(workspace, its export)``."""
    from boorulab.__main__ import main

    monkeypatch.setenv("BOORULAB_TESTBOORU_LOGIN", server.login)
    monkeypatch.setenv("BOORULAB_TESTBOORU_API_KEY", server.api_key)
    ws = tmp_path / "ws"
    args = ["api", "fetch", "--site", "testbooru", "--root", str(ws), "--require", "forest"]
    assert main([*args, "--plain"]) == 0
    return ws, ws / "exports" / "testbooru-api"


def test_cli_sync_builds_what_an_earlier_sync_fetched_and_did_not_build(
    server, testbooru, tmp_path, monkeypatch, capsys
):
    from boorulab.__main__ import main

    ws, export = _fetched_by_the_command(server, tmp_path, monkeypatch)
    held = Workspace(ws).load_db().total_posts()
    server.posts += make_posts(12, start_id=5000)
    assert main(["api", "sync", "--root", str(ws), "--no-build", "--plain"]) == 0
    assert Workspace(ws).load_db().total_posts() == held  # fetched, and not built
    capsys.readouterr()
    assert main(["api", "sync", "--root", str(ws), "--plain"]) == 0
    assert "0 posts from testbooru" in capsys.readouterr().out
    assert Workspace(ws).load_db().total_posts() == held + 4


@pytest.mark.parametrize("extra", [[], ["--no-build"]])
def test_cli_sync_of_an_export_needs_no_database(
    server, testbooru, tmp_path, monkeypatch, capsys, extra
):
    """An export can be synced from a folder that holds no database, with nothing new
    on the site: there is nothing to compare it with, and nothing is built."""
    from boorulab.__main__ import main

    _, export = _fetched_by_the_command(server, tmp_path, monkeypatch)
    (tmp_path / "empty").mkdir()
    args = ["api", "sync", "--root", str(tmp_path / "empty"), "--export", str(export)]
    assert main([*args, "--plain", *extra]) == 0
    assert not (tmp_path / "empty" / "db").exists()


def test_cli_sync_leaves_a_database_built_from_something_else(
    server, testbooru, tmp_path, monkeypatch, capsys
):
    """Nothing new on the site, and the workspace named holds a database built from the
    site's own export files, not from the export synced: it is not built over."""
    from boorulab.__main__ import main
    from boorulab.api.update import export_is_ahead
    from boorulab.db import build_database

    from . import fixtures

    _, export = _fetched_by_the_command(server, tmp_path, monkeypatch)
    other = tmp_path / "other"
    fixtures.write_all(other)
    build_database(other, site="testbooru")
    held = Workspace(other).load_db().total_posts()
    assert not export_is_ahead(other, export) and not export_is_ahead(tmp_path / "none", export)
    assert main(["api", "sync", "--root", str(other), "--export", str(export), "--plain"]) == 0
    assert Workspace(other).load_db().total_posts() == held


def test_cli_auth_set_show_clear(monkeypatch, capsys):
    from boorulab.__main__ import main

    monkeypatch.setattr("getpass.getpass", lambda prompt="": "typed-key-7777")
    assert main(["auth", "set", "e621", "--login", "someone", "--store", "file"]) == 0
    assert find_credentials("e621").api_key == "typed-key-7777"
    said = capsys.readouterr().out
    assert "sent to https://e621.net only" in said and "warning" not in said
    monkeypatch.setenv("BOORULAB_E621_LOGIN", "someone")
    monkeypatch.setenv("BOORULAB_E621_API_KEY", "env-key-8888")
    assert main(["auth", "set", "e621", "--login", "someone", "--store", "file"]) == 0
    assert "BOORULAB_E621_API_KEY are set" in capsys.readouterr().out
    monkeypatch.delenv("BOORULAB_E621_API_KEY")
    assert main(["auth", "show", "e621"]) == 0
    shown = capsys.readouterr().out
    assert "file" in shown and "typed-key-7777" not in shown
    assert main(["auth", "clear", "e621"]) == 0
    assert find_credentials("e621") is None


def test_sites_list_says_which_have_apis(capsys):
    from boorulab.__main__ import main

    assert main(["sites", "--json"]) == 0
    rows = {r["name"]: r for r in json.loads(capsys.readouterr().out)}
    assert rows["danbooru"]["api"] and not rows["danbooru"]["exports"]
    assert rows["e621"]["exports"] and rows["e621"]["api"]
    assert get_site("gelbooru").describe()["cdn"]["headers"] == ["Referer"]


def test_a_save_stopped_while_the_site_is_asked_for_an_address_is_stopped_not_failed(
    server, tmp_path
):
    """A stop that came while ``file_address`` was asking the site: the posts were
    reported failed ("Cancelled: operation cancelled"), all ten of ten in the check of
    2026-12-17, where a stop while a file comes says stopped."""
    from boorulab.download import download

    async def stops(client, ask):
        client.cancel.cancel()  # the save is stopped as the site is asked
        return await client.request("/address", {"key": "w-1"})

    from boorulab.sites import SITES, register_site

    site = web_site(server.base, file_address=stops)
    register_site(site, replace=True)
    try:
        fetch(site, tmp_path / "exp", query=Query(require="sky"), client_options=FAST)
        build_from_export(tmp_path / "ws", tmp_path / "exp")
        posts = Workspace(tmp_path / "ws").load_db().collect(Query())
        report = download(posts.df, tmp_path / "files", vocab=site)
    finally:
        SITES.discard("webbooru")
    assert report.failed.is_empty(), report.failed["reason"].to_list()
    assert report.ok.is_empty() and len(report.ids("cancelled")) == posts.df.height == 10
    assert not any(p == "/web/address" for s, p, q, h in server.requests)


def test_a_lookup_paged_by_the_sites_own_cursor_follows_it(server):
    """A lookup's ``paging`` took ``kind="cursor"`` and was then read as a step below an
    id: ``offset=b898`` was sent, where the answer had said where the next page starts."""
    import asyncio

    from boorulab.api.fetch import _lookup_batch
    from boorulab.events import NEVER_CANCELLED
    from boorulab.sites.api import LookupEndpoint, Paging

    endpoint = LookupEndpoint(
        path="/tags",
        by="names",
        sep=" ",
        limit=3,
        items="tags",
        columns={"name": "name"},
        paging=Paging(kind="cursor", param="offset", next="next", more="more"),
    )
    names = sorted(server.counts())
    assert len(names) > 6  # three pages at least

    async def ask():
        # The site's own GET: its api_request hook answers for its posts only.
        async with ApiClient(web_site(server.base, request=None), None, **FAST) as client:
            params = {"names": " ".join(names), "limit": 3}
            return await _lookup_batch(client, endpoint, params, cancel=NEVER_CANCELLED)

    found = asyncio.run(ask())
    assert [row["name"] for row in found] == names
    offsets = [q.get("offset") for s, p, q, h in server.requests if p == "/web/tags"]
    pages = -(-len(names) // 3)
    assert offsets == [None, *(str(3 * n) for n in range(1, pages))]


def test_a_page_is_read_in_the_character_set_it_is_written_in(server):
    """``request(text=True)`` read every page as UTF-8, so an older site's page in
    Windows-1252 or Shift_JIS lost each letter outside ASCII."""
    import asyncio

    from boorulab.api.client import page_text

    async def ask():
        async with ApiClient(web_site(server.base), None, **FAST) as client:
            named = await client.request("/encoded", text=True)
            declared = await client.request("/encoded", {"declared": 1}, text=True)
            return named, declared

    named, declared = asyncio.run(ask())
    assert "<title>Café au lait</title>" in named
    assert "<title>森の写真</title>" in declared
    # A name Python does not know, and none at all, are read as UTF-8.
    assert page_text("Café".encode(), "text/html; charset=x-unknown") == "Café"
    assert page_text("Café".encode()) == "Café"

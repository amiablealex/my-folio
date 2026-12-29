import re
from pathlib import Path

import pytest

from my_folio.home_assistant import SUPERVISOR
from my_folio.version import VERSION

HERE = "/api/hassio_ingress/a-Token_1"
ADDON = Path(__file__).parent.parent / "addon"


@pytest.fixture
def visit(make_app):
    client = make_app(HOME_ASSISTANT=True).test_client()

    def go(path, sender=SUPERVISOR, way="get", prefix=HERE, proto="https", **more):
        headers = {
            "X-Ingress-Path": prefix,
            "X-Forwarded-For": "192.168.1.20, 172.30.32.1",
            "X-Forwarded-Proto": proto,
            "X-Forwarded-Host": "home.example",
        } | more.pop("headers", {})
        return getattr(client, way)(
            path, headers=headers, environ_base={"REMOTE_ADDR": sender}, **more
        )

    return go


def test_only_home_assistant_is_answered(visit):
    assert visit("/sign-in").status_code in (200, 302, 303)
    assert visit("/sign-in", sender="172.30.33.5").status_code == 403
    assert visit("/sign-in", sender="127.0.0.1").status_code == 403
    assert visit("/healthz", sender="127.0.0.1").status_code == 200
    for wrong in (
        "",
        "/",
        "//evil.example",
        HERE + "/../x",
        HERE + "\u0661",
        "https://evil.example",
    ):
        assert visit("/sign-in", prefix=wrong).status_code == 403, wrong


def test_every_link_stays_inside_home_assistant(visit):
    moved = visit("/")
    assert moved.location.startswith(HERE + "/")
    page = visit("/new-login").text
    links = re.findall(r'(?:href|src|action|data-ping|data-signin)="(/[^"]*)"', page)
    assert links and all(link.startswith(HERE + "/") for link in links)


def test_plain_http_is_pointed_out(visit):
    assert "encrypted, so others" in visit("/new-login", proto="http").text
    assert "encrypted, so others" not in visit("/new-login").text


def test_the_path_is_ignored_outside_home_assistant(make_app):
    moved = make_app().test_client().get("/", headers={"X-Ingress-Path": HERE})
    assert "hassio" not in moved.location


def test_the_versions_match():
    config = (ADDON / "config.yaml").read_text()
    assert f'version: "{VERSION}"' in config
    assert f"## {VERSION}\n" in (ADDON / "CHANGELOG.md").read_text()
    assert "\nports:" not in config

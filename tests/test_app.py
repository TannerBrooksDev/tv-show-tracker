from datetime import date
import sqlite3

import pytest
from sqlalchemy import inspect

from app import Show, User, create_app, db


@pytest.fixture
def app(tmp_path):
    database_path = (tmp_path / "test.db").as_posix()
    test_app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-secret",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{database_path}",
        }
    )
    yield test_app
    with test_app.app_context():
        db.session.remove()
        db.drop_all()


def register(client, username="tester", email="tester@example.com"):
    return client.post(
        "/register",
        data={
            "username": username,
            "email": email,
            "password": "correct-horse-battery",
        },
        follow_redirects=True,
    )


def add_show(client, title="Example Show", status="Watching", **extra):
    return client.post(
        "/add",
        data={
            "title": title,
            "status": status,
            "rating": extra.get("rating", ""),
            "next_release": extra.get("next_release", ""),
            "season_notes": extra.get("season_notes", ""),
        },
        follow_redirects=True,
    )


def test_register_login_and_logout(app):
    client = app.test_client()
    response = register(client)
    assert response.status_code == 200
    assert b"Your account is ready" in response.data

    with app.app_context():
        user = User.query.filter_by(username="tester").one()
        assert user.password_hash != "correct-horse-battery"
        assert user.check_password("correct-horse-battery")

    client.post("/logout", follow_redirects=True)
    response = client.post(
        "/login",
        data={"identity": "tester@example.com", "password": "correct-horse-battery"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Welcome back, tester" in response.data

    response = client.post("/logout", follow_redirects=True)
    assert b"You have been logged out" in response.data
    assert client.get("/").status_code == 302


def test_view_add_edit_and_user_isolation(app):
    client = app.test_client()
    register(client)
    response = add_show(
        client,
        title="The Example",
        status="Watching",
        rating="4",
        season_notes="Season 2 announced",
    )
    assert b"The Example" in response.data

    with app.app_context():
        show = Show.query.filter_by(title="The Example").one()
        show_id = show.id
        assert show.user_id == User.query.filter_by(username="tester").one().id

    response = client.post(
        f"/edit/{show_id}",
        data={
            "title": "The Example Updated",
            "status": "Completed",
            "rating": "5",
            "next_release": "2030-01-02",
            "season_notes": "Final season confirmed",
        },
        follow_redirects=True,
    )
    assert b"The Example Updated" in response.data
    assert b"Final season confirmed" in response.data

    other_client = app.test_client()
    register(other_client, "another", "another@example.com")
    assert other_client.get(f"/edit/{show_id}").status_code == 404
    assert other_client.post(f"/delete/{show_id}").status_code == 404
    assert b"The Example Updated" not in other_client.get("/").data


def test_status_and_search_filters_are_scoped_to_user(app):
    client = app.test_client()
    register(client)
    add_show(client, "Alpha Drama", status="Watching")
    add_show(client, "Beta Comedy", status="Completed")

    response = client.get("/?status=Watching")
    assert b"Alpha Drama" in response.data
    assert b"Beta Comedy" not in response.data

    response = client.get("/?q=beta")
    assert b"Beta Comedy" in response.data
    assert b"Alpha Drama" not in response.data

    response = client.get("/?q=no-such-show")
    assert b"No shows match those filters" in response.data


def test_delete_show(app):
    client = app.test_client()
    register(client)
    add_show(client, "Remove Me")
    with app.app_context():
        show_id = Show.query.filter_by(title="Remove Me").one().id

    response = client.post(f"/delete/{show_id}", follow_redirects=True)
    assert response.status_code == 200
    assert b"Remove Me</h2>" not in response.data
    assert b"Remove Me was removed from your tracker." in response.data
    with app.app_context():
        assert db.session.get(Show, show_id) is None


def test_recommendations_and_season_updates_work_without_external_api(app):
    client = app.test_client()
    register(client)
    add_show(
        client,
        "Recommended Series",
        status="Want to Watch",
        rating="5",
        next_release=date.today().isoformat(),
    )
    response = client.get("/recommendations")
    assert response.status_code == 200
    assert b"Recommended Series" in response.data
    assert b"your rating: 5/5" in response.data
    assert b"tracked release date is today" in response.data

    empty_client = app.test_client()
    register(empty_client, "newviewer", "newviewer@example.com")
    response = empty_client.get("/recommendations")
    assert response.status_code == 200
    assert b"Add a few shows" in response.data
    assert b"No season updates yet" in response.data


def test_registration_rejects_duplicate_accounts(app):
    client = app.test_client()
    register(client)
    client.post("/logout")
    response = register(client, "tester", "other@example.com")
    assert b"already registered" in response.data


def test_startup_upgrades_existing_single_user_database(tmp_path):
    database_path = (tmp_path / "legacy.db").as_posix()
    connection = sqlite3.connect(database_path)
    connection.execute(
        'CREATE TABLE "show" ('
        "id INTEGER PRIMARY KEY, title VARCHAR(200) NOT NULL, "
        "status VARCHAR(50) NOT NULL, next_release VARCHAR(20), rating INTEGER)"
    )
    connection.execute(
        'INSERT INTO "show" (title, status) VALUES (?, ?)',
        ("Unowned legacy show", "Watching"),
    )
    connection.commit()
    connection.close()

    legacy_app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-secret",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{database_path}",
        }
    )
    with legacy_app.app_context():
        columns = {column["name"] for column in inspect(db.engine).get_columns("show")}
        assert {"user_id", "season_notes"} <= columns

    client = legacy_app.test_client()
    register(client, "legacyuser", "legacy@example.com")
    response = client.get("/")
    assert b"Unowned legacy show" not in response.data

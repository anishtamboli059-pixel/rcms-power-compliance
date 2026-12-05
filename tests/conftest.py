import pytest

from app import create_app
from config import TestConfig
from extensions import db
from seed import seed_demo


@pytest.fixture()
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        seed_demo()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


def login(client, email, password):
    return client.post("/login", data={"username": email, "password": password}, follow_redirects=True)

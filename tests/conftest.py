import pytest
from app import create_app
from config import TestConfig
from database import create_admin_user, init_db, seed_demo_data


@pytest.fixture()
def app(tmp_path):
    db_file = tmp_path / "test_placera.db"
    upload_dir = tmp_path / "resumes"
    upload_dir.mkdir(parents=True, exist_ok=True)

    class LocalTestConfig(TestConfig):
        DATABASE_PATH = str(db_file)
        UPLOAD_FOLDER = str(upload_dir)

    application = create_app(LocalTestConfig)
    init_db(
        db_path=str(db_file),
        schema_path=application.config["SCHEMA_PATH"],
        seed_path=application.config["SEED_PATH"],
    )
    create_admin_user("admin@placera.edu", "TestAdmin#2026", db_path=str(db_file))
    seed_demo_data("TestDemo#2026", upload_folder=str(upload_dir), db_path=str(db_file))
    return application


@pytest.fixture()
def client(app):
    return app.test_client()


def login_as(client, email: str, password: str = "TestDemo#2026"):
    return client.post(
        "/auth/login",
        data={"email": email, "password": password},
        follow_redirects=False,
    )

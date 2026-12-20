import pytest
from pydantic import ValidationError

from app.config import Settings


@pytest.mark.parametrize(
    "query", ["", "?sslmode=require", "?sslmode=verify-full&sslmode=disable"]
)
def test_hosted_database_requires_unambiguous_verified_tls(query):
    with pytest.raises(ValidationError, match="sslmode=verify-full"):
        Settings(
            database_url="postgresql+psycopg://localhost/twiggy" + query,
            environment="production",
            trusted_hosts=["twiggy.example.org"],
        )


def test_configuration_rejects_wildcard_origins():
    with pytest.raises(ValidationError, match="exact allowed origins"):
        Settings(
            database_url="postgresql+psycopg://localhost/twiggy", allowed_origins=["*"]
        )

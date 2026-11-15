"""The S3 file store, against moto: a stand-in for Amazon S3 that runs inside the test, with no AWS account,
network or cost."""
import boto3
import pytest
from moto import mock_aws

from app.storage import S3FileStore

BUCKET = "jobagents-test-files"


@pytest.fixture
def s3(monkeypatch):
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        monkeypatch.setenv(name, "testing")      # fake credentials: moto never contacts AWS
    with mock_aws():
        client = boto3.client("s3", region_name="us-west-2")
        client.create_bucket(Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": "us-west-2"})
        yield client


def test_save_read_delete(s3):
    store = S3FileStore(BUCKET, client=s3)
    key = store.save(7, b"resume bytes", "docx")
    assert key.startswith("u7/") and key.endswith(".docx")
    assert store.read(key) == b"resume bytes"
    head = s3.head_object(Bucket=BUCKET, Key=key)
    assert head["ServerSideEncryption"] == "AES256"          # encrypted at rest
    store.delete(key)
    with pytest.raises(s3.exceptions.NoSuchKey):
        store.read(key)


def test_delete_user_removes_only_their_files(s3):
    store = S3FileStore(BUCKET, client=s3)
    mine = [store.save(7, b"x", "pdf") for _ in range(3)]
    other = store.save(70, b"y", "pdf")                      # "u70/" must not match "u7/"
    store.delete_user(7)
    keys = [o["Key"] for o in s3.list_objects_v2(Bucket=BUCKET).get("Contents", [])]
    assert keys == [other] and not set(mine) & set(keys)


def test_only_real_keys_are_accepted(s3):
    store = S3FileStore(BUCKET, client=s3)
    for bad in ("../secrets", "u1/../../x.pdf", "u1/abc.pdf", "", "u1/" + "a" * 32 + ".pdf/extra"):
        with pytest.raises(ValueError):
            store.read(bad)

"""建立／刪除 AWS 資源。python -m app.resources create | destroy"""
import json
import sys

from botocore.exceptions import ClientError

from app.core import DLQ, PREFIX, QUEUE, TABLE, dynamo, s3, sqs

BUCKET = f"{PREFIX}-receipts"  # 固定用正確名稱建立，才能模擬「服務設錯 bucket」


def create() -> None:
    try:
        dynamo.create_table(TableName=TABLE, BillingMode="PAY_PER_REQUEST",
                            KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}],
                            AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}])
    except dynamo.exceptions.ResourceInUseException:
        pass
    dynamo.get_waiter("table_exists").wait(TableName=TABLE)

    dlq_url = sqs.create_queue(QueueName=DLQ)["QueueUrl"]
    dlq_arn = sqs.get_queue_attributes(QueueUrl=dlq_url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
    sqs.create_queue(QueueName=QUEUE, Attributes={
        "VisibilityTimeout": "2",  # lab 用很短的值，正式環境要大於最長處理時間
        "RedrivePolicy": json.dumps({"deadLetterTargetArn": dlq_arn, "maxReceiveCount": 3})})

    region = s3.meta.region_name
    extra = {} if region == "us-east-1" else {"CreateBucketConfiguration": {"LocationConstraint": region}}
    try:
        s3.create_bucket(Bucket=BUCKET, **extra)
    except s3.exceptions.BucketAlreadyOwnedByYou:
        pass
    print("resources ready")


def destroy() -> None:
    """只刪這個 lab 前綴的資源。"""
    steps = [
        lambda: dynamo.delete_table(TableName=TABLE),
        lambda: sqs.delete_queue(QueueUrl=sqs.get_queue_url(QueueName=QUEUE)["QueueUrl"]),
        lambda: sqs.delete_queue(QueueUrl=sqs.get_queue_url(QueueName=DLQ)["QueueUrl"]),
        _drop_bucket,
    ]
    failed = False
    for step in steps:
        try:
            step()
        except ClientError as exc:
            failed = True
            print("skip:", exc)
    print("destroy finished with skips, please check the console" if failed else "all lab resources deleted")


def _drop_bucket() -> None:
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET):
        for obj in page.get("Contents", []):
            s3.delete_object(Bucket=BUCKET, Key=obj["Key"])
    s3.delete_bucket(Bucket=BUCKET)


if __name__ == "__main__":
    {"create": create, "destroy": destroy}[sys.argv[1]]()

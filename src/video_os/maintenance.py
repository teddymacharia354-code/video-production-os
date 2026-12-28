"""Ship verified PostgreSQL dumps and record coordinator health."""

import base64
from hashlib import file_digest
import logging
import os
from pathlib import Path
from time import sleep

import boto3
from botocore.config import Config

from video_os.core.resources import snapshot


def backup(s3, bucket, folder):
    for dump in sorted(folder.glob("video-os-*.dump")):
        key = f"backups/{dump.name}"
        with dump.open("rb") as handle:
            checksum = base64.b64encode(file_digest(handle, "sha256").digest()).decode()
            handle.seek(0)
            s3.put_object(Bucket=bucket, Key=key, Body=handle, ChecksumSHA256=checksum)
        verified = s3.head_object(Bucket=bucket, Key=key, ChecksumMode="ENABLED")
        if verified.get("ChecksumSHA256") != checksum or verified["ContentLength"] != dump.stat().st_size:
            raise RuntimeError("Backup checksum did not verify")
        logging.info("Uploaded and verified %s", key)
        dump.unlink()


def metrics(cloudwatch, instance_id, folder):
    resources = snapshot(folder)
    memory = resources["memory_bytes"]
    values = [
        ("MemoryAvailable", memory["MemAvailable"], "Bytes"),
        ("SwapAvailable", memory["SwapFree"], "Bytes"),
        ("DiskAvailable", resources["disk_free_bytes"], "Bytes"),
        ("WorkspaceInodesAvailable", resources["inodes_free"], "Count"),
        ("LoadAverage1Minute", resources["cpu_load"][0], "Count"),
    ]
    cloudwatch.put_metric_data(Namespace="VideoProductionOS", MetricData=[
        {"MetricName": name, "Dimensions": [{"Name": "InstanceId", "Value": instance_id}],
         "Value": amount, "Unit": unit} for name, amount, unit in values
    ])


def main():
    logging.basicConfig(level=logging.INFO)
    config = Config(connect_timeout=5, read_timeout=20, retries={"max_attempts": 2})
    region = os.environ["AWS_REGION"]
    s3 = boto3.client("s3", region_name=region, config=config)
    cloudwatch = boto3.client("cloudwatch", region_name=region, config=config)
    folder = Path(os.environ["VIDEO_OS_HOME"]) / "backups"
    while True:
        try:
            backup(s3, os.environ["S3_BUCKET"], folder)
        except Exception as error:
            logging.error("Backup upload failed (%s); will retry.", type(error).__name__)
        try:
            metrics(cloudwatch, os.environ["AWS_COORDINATOR_INSTANCE_ID"], folder)
        except Exception as error:
            logging.error("Coordinator metrics failed (%s); will retry.", type(error).__name__)
        sleep(300)


if __name__ == "__main__":
    main()

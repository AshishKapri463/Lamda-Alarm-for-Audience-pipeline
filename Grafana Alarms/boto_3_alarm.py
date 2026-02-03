import time
import argparse
import boto3
from botocore.exceptions import ClientError

ERROR_REGEX = r"(?i)\b(error|exception|traceback|failed|failure|timeout|oom|out of memory)\b"

def get_logs_client(region: str, role_arn: str = None, session_name: str = "logs-session"):
    """
    Returns a boto3 CloudWatch Logs client.
    If role_arn is provided, assumes the role first.
    Otherwise, uses default credentials.
    """
    if role_arn:
        sts = boto3.client("sts", region_name=region)
        try:
            resp = sts.assume_role(
                RoleArn=role_arn,
                RoleSessionName=session_name
            )
        except ClientError as e:
            raise RuntimeError(f"AssumeRole failed: {e}")

        creds = resp["Credentials"]
        return boto3.client(
            "logs",
            region_name=region,
            aws_access_key_id=creds["AccessKeyId"],
            aws_secret_access_key=creds["SecretAccessKey"],
            aws_session_token=creds["SessionToken"],
        )
    else:
        return boto3.client("logs", region_name=region)

def build_query(regex):
    return f"""
fields @timestamp, @logStream, @message
| filter @message like /{regex}/
| sort @timestamp desc
| limit 200
""".strip()

def wait_for_query_to_finish(logs_client, query_id):
    while True:
        response = logs_client.get_query_results(queryId=query_id)
        status = response["status"]

        if status == "Complete":
            return response["results"]

        if status in ("Failed", "Cancelled", "Timeout"):
            print("Query failed with status:", status)
            return None

        time.sleep(1)

def main():
    parser = argparse.ArgumentParser(
        description="Scan a CloudWatch log group for error-like messages using Logs Insights."
    )

    parser.add_argument("--log-group", required=True, help="CloudWatch log group name")
    parser.add_argument("--role-arn", required=False, help="Role ARN to assume in target account (optional)")
    parser.add_argument("--region", default="eu-west-1", help="AWS region of the log group")
    parser.add_argument("--since-minutes", type=int, default=60, help="How far back to scan")
    parser.add_argument("--session-name", default="cwlogs-session", help="STS session name")

    args = parser.parse_args()

    logs = get_logs_client(
        args.region,
        args.role_arn,
        args.session_name
    )

    end_time = int(time.time())
    start_time = end_time - (args.since_minutes * 60)

    query = build_query(ERROR_REGEX)

    start_response = logs.start_query(
        logGroupName=args.log_group,
        startTime=start_time,
        endTime=end_time,
        queryString=query,
    )

    query_id = start_response["queryId"]
    results = wait_for_query_to_finish(logs, query_id)

    if results is None:
        return 1

    print(f"\nMatches found: {len(results)} (last {args.since_minutes} minutes)\n")

    for row in results:
        row_dict = {cell["field"]: cell.get("value", "") for cell in row}
        timestamp = row_dict.get("@timestamp", "-")
        stream = row_dict.get("@logStream", "-")
        message = row_dict.get("@message", "").replace("\n", "\\n")
        print(f"{timestamp} | {stream} | {message}")

    return 2 if results else 0

if __name__ == "__main__":
    raise SystemExit(main())

"""Run using : 
python boto_3_alarm.py \
  --role-arn arn:aws:iam::025202179519:role/AllowDevToReadBatchLogs \
  --region eu-west-1 \
  --log-group "/aws/batch/job" \
  --since-minutes 120

"""

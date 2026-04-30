import boto3
import os
import json
import time
from dotenv import load_dotenv
import structlog

load_dotenv(dotenv_path="../.creds", override=True)

log = structlog.get_logger(__name__)


class AWSClient:
    def __init__(self, region_name="eu-west-1"):
        self.emulate = os.getenv("emulate", "").upper()
        self.parameter_cache = {}
        self.secret_cache = {}
        self.session = self._create_session(region_name)
        self._ssm = None
        self._secrets_manager = None
        self._s3_manager = None

    @property
    def ssm(self):
        if self._ssm is None:
            self._ssm = self.session.client("ssm")
        return self._ssm

    @property
    def secrets_manager(self):
        if self._secrets_manager is None:
            self._secrets_manager = self.session.client("secretsmanager")
        return self._secrets_manager

    @property
    def s3_manager(self):
        if self._s3_manager is None:
            self._s3_manager = self.session.client("s3")
            log.info("Initialized S3 client")
        return self._s3_manager

    def _create_session(self, region_name):
        if self.emulate in ["DEV", "TEST", "PROD"]:
            log.info("Creating AWS session with profile", profile=self.emulate, region=region_name)
            return boto3.Session(profile_name=self.emulate, region_name=region_name)
        else:
            log.info("Creating default AWS session", region=region_name)
            return boto3.Session(region_name=region_name)

    def get_parameter(self, name: str) -> str:
        if name not in self.parameter_cache:
            log.info("Fetching SSM parameter", parameter_name=name)
            start_time = time.perf_counter()
            try:
                response = self.ssm.get_parameter(Name=name, WithDecryption=True)
                self.parameter_cache[name] = response["Parameter"]["Value"]
                duration_ms = (time.perf_counter() - start_time) * 1000
                log.info(
                    "Successfully fetched SSM parameter",
                    parameter_name=name,
                    duration_ms=round(duration_ms, 2)
                )
            except Exception as e:
                log.error(
                    "Failed to fetch SSM parameter",
                    parameter_name=name,
                    error_type=type(e).__name__,
                    error=str(e),
                    exc_info=True
                )
                raise  # Re-raise the exception

        return self.parameter_cache[name]

    def get_secret(self, secret_id: str) -> str:
        if secret_id not in self.secret_cache:
            log.info("Fetching secret from Secrets Manager", secret_id=secret_id)
            start_time = time.perf_counter()
            try:
                secret_value_response = self.secrets_manager.get_secret_value(
                    SecretId=secret_id
                )
                secret_value = secret_value_response["SecretString"]
                # Assuming the secret is a JSON string containing a "password" key
                self.secret_cache[secret_id] = json.loads(secret_value).get("password")
                duration_ms = (time.perf_counter() - start_time) * 1000
                log.info(
                    "Successfully fetched secret",
                    secret_id=secret_id,
                    duration_ms=round(duration_ms, 2)
                )
            except self.secrets_manager.exceptions.ResourceNotFoundException as e:
                log.error(
                    "Secret not found in Secrets Manager",
                    secret_id=secret_id,
                    error=str(e),
                    exc_info=True
                )
                raise
            except Exception as e:
                log.error(
                    "Failed to fetch secret from Secrets Manager",
                    secret_id=secret_id,
                    error_type=type(e).__name__,
                    error=str(e),
                    exc_info=True
                )
                raise
        return self.secret_cache[secret_id]

import os
from typing import Optional, Generator

import structlog
from sqlalchemy import Connection, create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.pool import QueuePool, NullPool
from dotenv import load_dotenv

from aws import AWSClient
from config.payip_logging.config import init_logging

# Load environment variables
load_dotenv(dotenv_path="../.creds", override=True)
env_value = os.getenv("env", "").upper()

# Initialize structured logging if not already initialized
init_logging()
log = structlog.get_logger(__name__)

# Global variables
ENGINE: Optional[Engine] = None
SessionLocal = None


def is_lambda_environment() -> bool:
    """Detect if running in AWS Lambda environment"""
    return (
        os.getenv("AWS_LAMBDA_FUNCTION_NAME") is not None or
        os.getenv("AWS_EXECUTION_ENV") is not None or
        os.getenv("LAMBDA_RUNTIME_DIR") is not None
    )


def get_environment_config() -> dict:
    """Get database configuration optimized for current environment

    Note: Snowflake SQLAlchemy dialect doesn't support pool_size, max_overflow, and
    pool_timeout parameters when using NullPool (Lambda environment)"""
    if is_lambda_environment():
        # Lambda-optimized settings
        return {
            "pool_size": 1,  # Single connection per Lambda instance
            "max_overflow": 0,  # No overflow connections
            "pool_timeout": 5,  # Quick timeout for Lambda cold starts
            "pool_recycle": -1,  # Disable connection recycling
            "poolclass": NullPool,  # No connection pooling in Lambda
            "connect_args": {
                "client_session_keep_alive": False,
                "application": "PayIP Customer API Lambda",
                "network_timeout": 30,
                "authenticator": "snowflake",
                "connection_timeout": 30,
                "query_timeout": 100,
                "statement_timeout_in_seconds": 100,
            },
            "query_timeout": 100,
        }
    else:
        # Local development optimized settings
        return {
            "pool_size": 5,  # Smaller pool for local development
            "max_overflow": 10,  # Reasonable overflow
            "pool_timeout": 30,  # Standard timeout
            "pool_recycle": 3600,  # 1 hour recycle
            "poolclass": QueuePool,  # Use connection pooling
            "connect_args": {
                "client_session_keep_alive": True,  # Keep connections alive locally
                "application": "PayIP Customer API Local",
                "network_timeout": 30,  # Longer timeout for development
                "authenticator": "snowflake",
                "connection_timeout": 15,
                "query_timeout": 600,  # 10 minutes for development queries
            },
            "query_timeout": 60,  # Default query timeout for local dev
        }


def configure_snowflake_logging():
    # Still using standard logging for external libraries
    import logging
    snowflake_logger = logging.getLogger("snowflake.connector")
    snowflake_logger.setLevel(logging.WARNING)


def create_database_connection():
    global ENGINE, SessionLocal
    if ENGINE is None:
        try:
            configure_snowflake_logging()
            snowflake_url = DatabaseConfig.get_db_url()
            config = get_environment_config()

            env_type = "Lambda" if is_lambda_environment() else "Local"
            log.info("Creating database engine", environment=env_type)

            # Create engine with proper Snowflake dialect configuration
            if is_lambda_environment():
                # Lambda environment - Snowflake dialect doesn't support these pool parameters with NullPool
                _engine = create_engine(
                    snowflake_url,
                    connect_args=config["connect_args"],
                    poolclass=config["poolclass"],
                )
            else:
                # Local environment - Use full connection pooling configuration
                _engine = create_engine(
                    snowflake_url,
                    pool_size=config["pool_size"],
                    max_overflow=config["max_overflow"],
                    pool_timeout=config["pool_timeout"],
                    pool_recycle=config["pool_recycle"],
                    connect_args=config["connect_args"],
                    poolclass=config["poolclass"],
                )
            ENGINE = _engine
            SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=ENGINE)
        except Exception as e:
            log.error(
                "Error creating database engine",
                error=str(e),
                exc_info=e
            )
            raise
    log.info("Creating DB engine complete")
    return ENGINE


def get_db_session() -> Generator[Session, None, None]:
    """
    Dependency that yields a SQLAlchemy session.
    """
    # Ensure engine/session is created
    if ENGINE is None or SessionLocal is None:
        create_database_connection()

    if SessionLocal is None:
        raise RuntimeError("SessionLocal is None - database connection not initialized")
    db = SessionLocal()

    try:
        yield db
    finally:
        db.close()
        # In Lambda, explicitly dispose connections to prevent hanging
        if is_lambda_environment() and ENGINE:
            ENGINE.dispose()


def get_db_connection() -> Generator[Connection, None, None]:
    """
    Dependency that yields a SQLAlchemy connection.
    """
    global ENGINE

    # Ensure engine is created
    if ENGINE is None:
        create_database_connection()

    # Double-check that ENGINE is properly initialized
    if ENGINE is None:
        raise RuntimeError("Failed to initialize database engine")

    connection = ENGINE.connect()
    try:
        yield connection
    finally:
        connection.close()
        # In Lambda, explicitly dispose connections to prevent hanging
        if is_lambda_environment() and ENGINE:
            ENGINE.dispose()


class DatabaseConfig:
    def __init__(self, aws_client_arg: Optional[AWSClient] = None):
        self.aws_client = aws_client_arg
        self.params = {
            "PASSWORD": "",
            "ACCOUNT": "",
            "USER": "",
            "DATABASE": "PAYIP",  # Default value
            "SCHEMA": "",
            "WAREHOUSE": "COMPUTE_WH",  # Default value
            "ROLE": "",
        }

    def _get_local_parameters(self) -> bool:
        """Attempt to load parameters from environment variables.
        Returns True if all required parameters were found locally."""
        # Handle password separately to preserve case
        password = os.getenv("PASSWORD", "")

        # Convert other parameters to upper case
        local_params = {
            key: os.getenv(key, "").upper()
            for key in self.params.keys()
            if key != "PASSWORD"
        }
        local_params["PASSWORD"] = password

        # Check if any required non-default parameters are empty
        required_params = [
            k for k in local_params.keys() if k not in ["DATABASE", "WAREHOUSE"]
        ]
        has_all_required = all(local_params[k] for k in required_params)

        if has_all_required:
            self.params.update(local_params)
        return has_all_required

    def _get_cloud_parameters(self):
        """Retrieve parameters from AWS Parameter Store / Secrets Manager"""
        self.aws_client = AWSClient()
        param_mappings = {
            "PASSWORD": (
                "CUSTOMER_DATABASE_PASSWORD",
                "/api/DATABASE_PASSWORD/GENERIC",
                True,
            ),
            "ACCOUNT": ("/api/CUSTOMER_DATABASE_SERVER", "/api/DATABASE_SERVER", False),
            "USER": (
                "/api/CUSTOMER_DATABASE_USER",
                "/api/DATABASE_USER/GENERIC",
                False,
            ),
            "SCHEMA": ("/api/CUSTOMER_DATABASE_SCHEMA", "/api/DATABASE_SCHEMA", False),
            "ROLE": ("/api/CUSTOMER_DATABASE_ROLE", "/api/DATABASE_ROLE/ETL", False),
        }

        for param_key, (dev_path, prod_path, is_secret) in param_mappings.items():
            path = dev_path if env_value in ["DEV", "TEST", "CUSTOMER"] else prod_path
            self.params[param_key] = (
                self.aws_client.get_secret(path)
                if is_secret and path != "/api/DATABASE_PASSWORD/GENERIC"
                else self.aws_client.get_parameter(path)
            )

    def get_parameters(self):
        """Get database parameters from local environment or cloud services"""
        if not self._get_local_parameters():
            self._get_cloud_parameters()
        return self.params

    @staticmethod
    def get_db_url() -> str:
        """Generate Snowflake connection URL using database parameters"""
        config = DatabaseConfig()
        db_params = config.get_parameters()
        return (
            f"snowflake://{db_params['USER']}:{db_params['PASSWORD']}"
            f"@{db_params['ACCOUNT']}/{db_params['DATABASE']}/{db_params['SCHEMA']}"
            f"?warehouse={db_params['WAREHOUSE']}&role={db_params['ROLE']}"
        )

from datetime import datetime
import os
from typing import List, Dict, Any, Optional, Tuple

from pydantic import BaseModel, Field
from sqlalchemy import Connection, text, Result
import structlog
from DateClient import DateClient
from query_helpers import build_all_filter_clauses
from aws import AWSClient

log = structlog.get_logger(__name__)

# Default column definitions for Visa invoice data
VISA_INVOICE_COLUMNS = [
    "BILLING_CURRENCY", "BILLING_LINE", "BILLING_PERIOD", "CURRENT_OR_PREVIOUS", "DESCRIPTION",
    "ENTITY_NAME", "ENTITY_TYPE", "FOREIGN_EXCHANGE_RATE", "FUTURE_USE", "INVOICE_ACCOUNT",
    "INVOICE_DATE", "INVOICE_ID", "MAPPING", "NTWK", "NAME", "RATE", "RATE_CUR", "RATE_TYPE",
    "SETTLEMENT_ID", "SUB_INVOICE", "TAX", "TAX_TAX_CURRENCY", "TAX_CURRENCY", "TAX_RATE",
    "TAX_TYPE", "TAXABLE_AMOUNT_TAX_CURRENCY", "TOTAL", "TYPE", "UNITS", "ENTITY_ID",
    "FEE_CATEGORY", "FEE_GROUP"
]

# Default column definitions for Mastercard invoice data
MASTERCARD_INVOICE_COLUMNS = [
    "ACTIVITY_ICA", "AFFILIATE", "BILLABLE_ICA", "BILLING_CYCLE_DATE", "CHARGE",
    "COLLECTION_METHOD", "CURRENCY", "DOCUMENT_TYPE", "EVENT_DESCRIPTION", "EVENT_ID",
    "INVOICE_ICA", "INVOICE_NUMBER", "ORIGINAL_INVOICE_NUMBER", "PERIOD_END_DATE", 
    "PERIOD_START_DATE", "QUANTITY_AMOUNT", "RATE", "SBF_EXPLANATORY_TEXT",
    "SERVICE_CODE", "SERVICE_CODE_DESCRIPTION", "TAX_CHARGE", "TOTAL_CHARGE", "UOM",
    "VAT_CHARGE", "VAT_CURRENCY", "VAT_RATE", "VAT_CODE"
]


class TableDownload(BaseModel):
    table_name: str
    date_column: str
    exclude_columns: Optional[List[str]] = Field(default_factory=list)
    date_range: Optional[DateClient] = None
    columns: Optional[List[str]] = None
    customer_name: Optional[str] = None

    def get_unique_values_queries(
        self, filters: Dict[str, List[str]]
    ) -> Dict[str, Tuple[str, Dict[str, Any]]]:
        queries = {}

        for column in self.columns if self.columns else []:
            filter_clauses, params = self._build_filter_clauses(column, filters)
            where_clause = " AND ".join(filter_clauses) if filter_clauses else ""

            # Apply date range filter if provided
            where_clause, params = self._apply_date_range_filter(where_clause, params)

            # Build the query for this column
            queries[column] = self._build_column_query(column, where_clause, params)

        return queries

    def _build_filter_clauses(
        self, column: str, filters: Dict[str, List[str]]
    ) -> Tuple[List[str], Dict[str, Any]]:
        """Build filter clauses for all columns except the current one.

        For example:
        If column = "COL_A" and filters = {"COL_A": ["val1"], "COL_B": ["val2", "val3"], "COL_C": []},
        this method will return:
        (["COL_B IN (:COL_B_0, :COL_B_1)"], {"COL_B_0": "val2", "COL_B_1": "val3"})
        """
        filter_clauses = []
        params = {}

        for filter_column, values in filters.items():
            if filter_column != column and len(values) > 0:  # Exclude the column itself
                placeholders = []
                for i, value in enumerate(values):
                    param_name = f"{filter_column}_{i}"
                    placeholders.append(f":{param_name}")
                    params[param_name] = value
                filter_clauses.append(f"{filter_column} IN ({', '.join(placeholders)})")

        # Add the consistent customer name filter if self.customer_name is set
        if self.customer_name is not None:
            # The user-specified placeholder is :customer_name for self.customer_name's value.
            # PAYIP_CUSTOMER_NAME is the database column to compare against.
            # The key "customer_name" in params corresponds to the :customer_name placeholder.
            customer_filter_clause = "(UPPER(:customer_name) = 'ALL' OR :customer_name IS NULL OR PAYIP_CUSTOMER_NAME = :customer_name)"
            filter_clauses.append(customer_filter_clause)
            params["customer_name"] = self.customer_name

        return filter_clauses, params

    def _apply_date_range_filter(
        self, where_clause: str, params: Dict[str, Any]
    ) -> Tuple[str, Dict[str, Any]]:
        """Apply date range filter if provided"""
        if self.date_range:
            if where_clause:
                where_clause = f"{where_clause} AND {self.date_column} BETWEEN :start_date AND :end_date"
            else:
                where_clause = f"{self.date_column} BETWEEN :start_date AND :end_date"
            params["start_date"] = (
                self.date_range.start_date.strftime("%Y-%m-%d")
                if self.date_range.start_date
                else None
            )
            params["end_date"] = (
                self.date_range.end_date.strftime("%Y-%m-%d")
                if self.date_range.end_date
                else None
            )

        return where_clause, params

    def _build_column_query(
        self, column: str, where_clause: str, params: Dict[str, Any]
    ) -> Tuple[str, Dict[str, Any]]:
        """Build the query for a specific column"""
        base_query = f'SELECT DISTINCT "{column}" FROM {self.table_name}'

        # Even for excluded columns, apply the date range filter if provided
        if self.exclude_columns and column in self.exclude_columns:
            if self.date_range:
                query = f"{base_query} WHERE {self.date_column} BETWEEN :start_date AND :end_date"
            else:
                query = base_query
        elif where_clause:
            query = f"{base_query} WHERE {where_clause}"
        else:
            query = base_query

        return query, params

    def get_data_query(
        self, filters: Dict[str, List[str]], custom_columns: Optional[List[str]] = None
    ) -> Tuple[str, Dict[str, Any], str, str]:
        """Generate query to export data to S3 with applied filters or a custom query

        Args:
            filters: Dictionary of column filters
            custom_query: Optional custom SELECT query
            custom_columns: Optional list of specific columns to select

        Returns:
            Tuple of (query, params, s3_path, file_name)
        """

        inner_query: str
        params: Dict[str, Any]

        filter_clauses, params = build_all_filter_clauses(filters)
        where_clause = " AND ".join(filter_clauses) if filter_clauses else "1=1"

        # Apply date range filter if provided
        where_clause, params = self._apply_date_range_filter(where_clause, params)

        # Use custom columns if provided, otherwise default to all columns
        if custom_columns:
            select_columns = ", ".join(custom_columns)
            inner_query = f"""
                SELECT {select_columns}
                FROM {self.table_name}
                WHERE {where_clause}
            """
        else:
            inner_query = f"""
                SELECT *
                FROM {self.table_name}
                WHERE {where_clause}
            """
        aws_account_id = os.getenv("AWS_ACCOUNT_ID")

        # Generate timestamp-based filename for export
        timestamp = datetime.now().strftime("%Y-%m-%dT%H-%M-%S")
        file_name = f"data_export_{self.table_name}_{timestamp}.csv"
        s3_path = f"s3://payip-customer-unload-{aws_account_id}/{file_name}"

        # Build the final COPY INTO query
        customer_env = os.getenv("CUSTOMER_NAME")
        stage_name = f"customer_unload_stage_{aws_account_id}"

        query = f"""
            COPY INTO @payip.{customer_env}.{stage_name}/{file_name}
            FROM (
                {inner_query}
            )
            FILE_FORMAT = (TYPE = CSV COMPRESSION = NONE FIELD_OPTIONALLY_ENCLOSED_BY = '"')
            OVERWRITE = TRUE
            HEADER=TRUE
            SINGLE=TRUE
            MAX_FILE_SIZE=4900000000
        """
        return query, params, s3_path, file_name

    def execute_data_export(
        self, connection: Connection, filters: Dict[str, List[str]],
        custom_columns: Optional[List[str]] = None
    ) -> Tuple[bool, str, str, Result]:
        """Execute data export to S3 and return result information

        Args:
            connection: Database connection
            filters: Dictionary of column filters
            custom_columns: Optional list of specific columns to select

        Returns:
            Tuple of (success, file_name, s3_path, query_result)

        Raises:
            Exception: If the COPY INTO operation fails
        """
        try:
            query, params, s3_path, file_name = self.get_data_query(
                filters, custom_columns=custom_columns
            )

            log.info("Executing data export query",
                    table_name=self.table_name,
                    file_name=file_name)

            # Execute the COPY INTO query and capture result
            result: Result = connection.execute(text(query), params)

            # Validate that the query executed successfully
            if result is None:
                raise Exception("COPY INTO query returned no result")

            log.info("Data export completed successfully",
                    file_name=file_name,
                    s3_path=s3_path)

            return True, file_name, s3_path, result

        except Exception as e:
            log.error("Data export failed",
                     error=str(e),
                     table_name=self.table_name,
                     exc_info=True)
            raise Exception(f"Data export failed: {str(e)}")

    def generate_download_url(self, file_name: str, expires_in: int = 3600) -> str:
        """Generate a presigned URL for downloading the exported file
        
        Args:
            file_name: Name of the file to generate URL for
            expires_in: URL expiration time in seconds (default: 1 hour)
            
        Returns:
            Presigned URL for downloading the file
            
        Raises:
            Exception: If file_name is invalid or URL generation fails
        """
        try:
            if not file_name:
                raise Exception("File name cannot be empty")
            
            aws_account_id = os.getenv("AWS_ACCOUNT_ID")
            if not aws_account_id:
                raise Exception("AWS_ACCOUNT_ID environment variable not set")
            
            aws_client = AWSClient()
            presigned_url = aws_client.s3_manager.generate_presigned_url(
                "get_object",
                Params={
                    "Bucket": f"payip-customer-unload-{aws_account_id}",
                    "Key": file_name,
                },
                ExpiresIn=expires_in,
            )
            
            log.info("Generated presigned URL successfully", 
                    file_name=file_name,
                    expires_in=expires_in)
            
            return presigned_url
            
        except Exception as e:
            log.error("Failed to generate presigned URL",
                     error=str(e),
                     file_name=file_name,
                     exc_info=True)
            raise Exception(f"Failed to generate download URL: {str(e)}")
